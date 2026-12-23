"""AVATAR station peak factors and their Gironde pilot report (section 12)."""

from __future__ import annotations

import argparse
import csv
import hashlib
import inspect
import json
import logging
import math
import time
from collections.abc import Iterable, Sequence
from datetime import date, datetime, timedelta, timezone
from datetime import time as clock_time
from pathlib import Path

import duckdb
import httpx
import numpy as np
import pyarrow as pa
import pyarrow.dataset as pads
import pyarrow.parquet as pq
import shapely
from common.config import load_pilot_config
from common.duckdb_io import open_connection
from common.fileio import replace_with_retry

from mobgrid.energy.rates import load_energy_config
from mobgrid.osm.avatar import (
    MATCHES_FILE,
    MEASURES_FILE,
    STATIONS_FILE,
    bearing_at,
)
from mobgrid.osm.config import (
    PeakFactorsConfig,
    load_network_config,
)
from mobgrid.osm.speed_fit import build_activity_cells

logger = logging.getLogger(__name__)

REFERENCES_FILE = "station_references.parquet"
PEAK_FACTORS_FILE = "peak_factors.parquet"
CALENDAR_FILE = "station_peak_calendar.parquet"
DAY_TYPES = (
    "school-term-weekday",
    "school-holiday-weekday",
    "weekend-or-public-holiday",
)
_APPLIED_DAY_TYPES = ("school-term-weekday", "school-holiday-weekday")
_APPLIED_PERIODS = ("AM peak", "PM peak", "interpeak")
_NATIONAL_PEAK_HIGHWAYS = (
    "motorway",
    "motorway_link",
    "trunk",
    "trunk_link",
)
_APPLY_EDGE_COLUMNS = (
    "edge_key",
    "mode",
    "highway",
    "length_m",
    "geometry_wkb",
)
_APPLY_FEATURE_COLUMNS = (
    "edge_key",
    "road_class",
    "link_indicator",
    "lanes_value",
    "lanes_missing",
    "intersection_spacing_m",
    "intersection_density_400m",
    "activity_density_400m_log",
    "activity_density_4km_log",
)


def _file_signature(path: Path) -> dict[str, object] | None:
    if not path.is_file():
        return None
    stat = path.stat()
    return {
        "path": str(path.resolve()),
        "size": stat.st_size,
        "mtime_ns": stat.st_mtime_ns,
    }


def _checkpoint_signature_matches(
    checkpoint: Path,
    signature: dict[str, object],
    output: Path,
) -> bool:
    if not checkpoint.is_file() or not output.is_file():
        return False
    return json.loads(checkpoint.read_text(encoding="utf-8")) == {
        "signature": signature,
        "output": _file_signature(output),
    }


def _peak_apply_checkpoint_matches(
    checkpoint: Path,
    signature: dict[str, object],
    output: Path,
    periods: Sequence[Path],
) -> bool:
    """Validate peak data products independently of the diagnostic report."""
    if not checkpoint.is_file() or not output.is_file():
        return False
    if not all(path.is_file() for path in periods):
        return False
    saved = json.loads(checkpoint.read_text(encoding="utf-8"))
    return {k: v for k, v in saved.items() if k != "report"} == {
        "signature": signature,
        "output": _file_signature(output),
        "period_outputs": [_file_signature(path) for path in periods],
    }


def _avatar_factors_logic_sha256() -> str:
    """Fingerprint the functions that compute every avatar_factors step."""
    source = "\n".join(
        inspect.getsource(function)
        for function in (
            build_calendar,
            compute_station_references,
            compute_peak_factors,
            compute_sensitivity,
            compute_period_factors,
            build_peak_candidate_features,
            fit_peak_factor_models,
            transfer_peak_factor_tests,
            compute_vehicle_mix,
            write_peak_model_report,
            _oof_factor_metrics,
            _oof_factor_report_lines,
            _radial_check_results,
            write_peak_factor_report,
            _spearman,
            _inbound_feature_arrays,
            density_taper_weight,
            evaluate_peak_model,
            edge_peak_factor,
            _read_application_inputs,
            _read_station_candidate_inputs,
            _validate_apply_smearing,
            build_applied_peak_factors,
            write_period_car_costs,
            _station_check_groups,
        )
    )
    return hashlib.sha256(source.encode("utf-8")).hexdigest()


def _register_measures(
    con: duckdb.DuckDBPyConnection,
    measures: pa.Table | Path,
) -> None:
    """Register an Arrow table or a lazy Parquet source for DuckDB SQL."""
    if isinstance(measures, Path):
        escaped = str(measures.resolve()).replace("\\", "/").replace("'", "''")
        con.execute(
            f"CREATE OR REPLACE TEMP VIEW avatar_measures AS "
            f"SELECT * FROM read_parquet('{escaped}')"
        )
    else:
        con.register("avatar_measures", measures)


def classify_day(
    day: date,
    public_holidays: set[date] | Iterable[date],
    school_holidays: set[date] | Iterable[date],
) -> str:
    """Classify one local date for the P2 weekday factors."""
    public = set(public_holidays)
    school = set(school_holidays)
    if day in public or day.weekday() >= 5:
        return "weekend-or-public-holiday"
    if day in school:
        return "school-holiday-weekday"
    return "school-term-weekday"


def build_calendar(
    first: date,
    last: date,
    *,
    school_holidays: set[date] | Iterable[date],
    public_holidays: set[date] | Iterable[date],
) -> pa.Table:
    """Build the period calendar, inclusive of both endpoints."""
    if last < first:
        raise ValueError("calendar end must not precede its start")
    rows = []
    day = first
    while day <= last:
        rows.append(
            {
                "day": day,
                "day_type": classify_day(day, public_holidays, school_holidays),
            }
        )
        day += timedelta(days=1)
    return pa.table(
        {
            "day": pa.array([row["day"] for row in rows], type=pa.date32()),
            "day_type": pa.array([row["day_type"] for row in rows]),
        }
    )


def parse_public_holiday_json(path: Path) -> set[date]:
    """Read the calendrier.api.gouv.fr metropolitan JSON cache."""
    payload = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(payload, dict):
        values = payload.keys()
    elif isinstance(payload, list):
        values = (
            item["date"]
            for item in payload
            if isinstance(item, dict) and "date" in item
        )
    else:
        values = ()
    return {date.fromisoformat(str(value)[:10]) for value in values}


def parse_school_holiday_csv(
    path: Path, *, zone: str = "Zone A", location: str | None = "Bordeaux",
) -> set[date]:
    """Read school periods; default to the pilot's zone-A Bordeaux calendar."""
    text = path.read_text(encoding="utf-8-sig")
    dialect = csv.Sniffer().sniff(text[:4096], delimiters=";,")
    reader = csv.DictReader(text.splitlines(), dialect=dialect)
    result: set[date] = set()
    for row in reader:
        zones = str(row.get("zones") or "").strip()
        row_location = str(row.get("location") or "").strip()
        population = str(row.get("population") or "").strip()
        if zones != zone:
            continue
        if location is not None and row_location != location:
            continue
        if population not in {"-", "Élèves"}:
            continue
        start = row.get("start_date")
        end = row.get("end_date")
        if not start or not end:
            continue

        def local_date(value: str) -> date:
            timestamp = datetime.fromisoformat(str(value).strip())
            if timestamp.tzinfo is None:
                return timestamp.date()
            utc = timestamp.astimezone(timezone.utc)
            year = utc.year

            def last_sunday(month: int) -> date:
                probe = date(year, month + 1, 1) - timedelta(days=1)
                return probe - timedelta(days=(probe.weekday() + 1) % 7)

            summer_start = last_sunday(3)
            summer_end = last_sunday(10)
            utc_date = utc.date()
            offset = (
                timedelta(hours=2)
                if summer_start <= utc_date < summer_end
                else timedelta(hours=1)
            )
            return (utc + offset).date()

        first = local_date(start)
        resume = local_date(end)
        if resume < first:
            continue
        school_year = (
            (first.year, first.year + 1)
            if first.month >= 7
            else (first.year - 1, first.year)
        )
        if school_year not in {(2023, 2024), (2024, 2025)}:
            continue
        day = first
        while day < resume:
            result.add(day)
            day += timedelta(days=1)
    return result


def fetch_calendar(
    client: httpx.Client,
    cfg: PeakFactorsConfig,
    cache_dir: Path,
) -> tuple[set[date], set[date]]:
    """Download and cache both calendar sources, or reuse complete caches."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    public_path = cache_dir / "metropole.json"
    school_path = cache_dir / "fr-en-calendrier-scolaire.csv"
    if not public_path.is_file():
        response = client.get(cfg.public_holidays_url)
        response.raise_for_status()
        public_path.write_bytes(response.content)
    if not school_path.is_file():
        response = client.get(cfg.school_holidays_url)
        response.raise_for_status()
        school_path.write_bytes(response.content)
    public = parse_public_holiday_json(public_path)
    school = parse_school_holiday_csv(school_path)
    return school, public


def compute_station_references(
    con: duckdb.DuckDBPyConnection,
    *,
    measures: pa.Table | Path,
    matches: pa.Table,
    stations: pa.Table,
    calendar: pa.Table,
    output: Path,
    cfg: PeakFactorsConfig,
    station_usable_share_min: float | None = None,
) -> pa.Table:
    """Write per-station (a) night, (b) term off-peak and (c) model references."""
    _register_measures(con, measures)
    con.register("avatar_matches", matches)
    con.register("avatar_stations", stations)
    con.register("avatar_calendar", calendar)
    threshold = (
        cfg.min_station_usable_share
        if station_usable_share_min is None
        else station_usable_share_min
    )
    period_rows = con.execute(
        "SELECT min(day), max(day) FROM avatar_calendar"
    ).fetchone()
    first, last = period_rows
    expected = int((last.toordinal() - first.toordinal() + 1) * 24 * 60 / 6)
    con.execute(
        """CREATE OR REPLACE TEMP TABLE avatar_kept AS
        SELECT m.count_point_id
        FROM avatar_matches m
        JOIN avatar_stations s USING (count_point_id)
        LEFT JOIN (
            SELECT count_point_id,
                   count(*) FILTER (WHERE speed_usable) AS usable_count
            FROM avatar_measures GROUP BY count_point_id
        ) u USING (count_point_id)
        WHERE m.match_status IN ('directional', 'positional')
          AND coalesce(m.position_conflict, false) = false
          AND coalesce(m.sibling_conflict, false) = false
          AND coalesce(u.usable_count, 0) >= ? * ?""",
        [threshold, expected],
    )
    table = con.execute(
        """WITH night AS (
           SELECT m.count_point_id,
                  median(m.speed_kmh) AS reference_a,
                  count(*) AS reference_a_count
           FROM avatar_measures m
           JOIN avatar_calendar c
             ON cast(m.measure_start_local AS DATE) = c.day
           JOIN avatar_kept k USING (count_point_id)
           WHERE m.speed_usable
             AND ((extract(hour FROM m.measure_start_local) >= ?
                   OR extract(hour FROM m.measure_start_local) < ?))
           GROUP BY m.count_point_id
         ), offpeak AS (
           SELECT m.count_point_id,
                  median(m.speed_kmh) AS reference_b,
                  count(*) AS reference_b_count
           FROM avatar_measures m
           JOIN avatar_calendar c
             ON cast(m.measure_start_local AS DATE) = c.day
           JOIN avatar_kept k USING (count_point_id)
           WHERE m.speed_usable
             AND c.day_type = 'school-term-weekday'
             AND extract(hour FROM m.measure_start_local) >= ?
             AND extract(hour FROM m.measure_start_local) < ?
           GROUP BY m.count_point_id
         )
         SELECT k.count_point_id,
                n.reference_a, n.reference_a_count,
                o.reference_b, o.reference_b_count,
                m.cruising_kmh AS reference_c,
                1 AS reference_c_count,
                CASE
                  WHEN ? = 'a' THEN
                    coalesce(n.reference_a, o.reference_b, m.cruising_kmh)
                  WHEN ? = 'c' THEN
                    coalesce(m.cruising_kmh, o.reference_b, n.reference_a)
                  ELSE coalesce(o.reference_b, n.reference_a, m.cruising_kmh)
                END AS reference_kmh
         FROM avatar_kept k
         LEFT JOIN night n USING (count_point_id)
         LEFT JOIN offpeak o USING (count_point_id)
         LEFT JOIN avatar_matches m USING (count_point_id)
         ORDER BY k.count_point_id""",
        [
            cfg.night_start_hour,
            cfg.night_end_hour,
            cfg.offpeak_start_hour,
            cfg.offpeak_end_hour,
            cfg.default_reference,
            cfg.default_reference,
        ],
    ).fetch_arrow_table()
    table = table.rename_columns(
        [
            "count_point_id",
            "reference_a_kmh",
            "reference_a_count",
            "reference_b_kmh",
            "reference_b_count",
            "reference_c_kmh",
            "reference_c_count",
            "reference_kmh",
        ]
    )
    output.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(table, output)
    return table


station_references = compute_station_references


def compute_peak_factors(
    con: duckdb.DuckDBPyConnection,
    measures: pa.Table | Path,
    calendar: pa.Table,
    *,
    station_ids: Sequence[int],
    references: dict[int, float],
    minimum_distinct_days: int = 20,
    minimum_intervals_per_hour: int = 5,
    exclude_confidence_d: bool = False,
    output: Path | None = None,
) -> pa.Table:
    """Compute factors for 72 station/day-type/hour cells (section 12)."""
    _register_measures(con, measures)
    con.register("avatar_calendar", calendar)
    ref_rows = [
        {"count_point_id": station_id, "reference_kmh": float(reference)}
        for station_id, reference in references.items()
        if station_id in set(station_ids)
    ]
    con.register(
        "avatar_references",
        pa.Table.from_pylist(ref_rows)
        if ref_rows
        else pa.table(
            {
                "count_point_id": pa.array([], type=pa.int64()),
                "reference_kmh": pa.array([], type=pa.float64()),
            }
        ),
    )
    con.register(
        "avatar_station_ids",
        pa.table({"count_point_id": pa.array(station_ids, type=pa.int64())}),
    )
    usable_confidence_filter = (
        "AND coalesce(m.speed_confidence <> 'D', false)" if exclude_confidence_d else ""
    )
    table = con.execute(
        f"""WITH usable AS (
           SELECT m.count_point_id,
                  cast(m.measure_start_local AS DATE) AS day,
                  extract(hour FROM m.measure_start_local)::INTEGER AS local_hour,
                  m.speed_kmh,
                  coalesce(m.speed_confidence = 'D', false) AS is_d
           FROM avatar_measures m
           JOIN avatar_calendar c
             ON cast(m.measure_start_local AS DATE) = c.day
           WHERE m.speed_usable AND m.speed_kmh > 0
             {usable_confidence_filter}
         ),
         daily AS (
           SELECT u.count_point_id, c.day_type, u.local_hour, u.day,
                  r.reference_kmh * avg(1.0 / u.speed_kmh) AS daily_factor,
                  count(*) AS interval_count,
                  avg(u.is_d::DOUBLE) AS d_interval_share
           FROM usable u
           JOIN avatar_calendar c ON u.day = c.day
           JOIN avatar_references r USING (count_point_id)
           GROUP BY u.count_point_id, c.day_type, u.local_hour, u.day, r.reference_kmh
         ),
         eligible AS (
           SELECT *
           FROM daily
           WHERE interval_count >= ?
         ),
         kept AS (
           SELECT count_point_id, day_type, local_hour,
                  sum(daily_factor * interval_count) / sum(interval_count)
                    AS mean_factor,
                  median(daily_factor) AS daily_median_factor,
                  quantile_cont(daily_factor, 0.15) AS p15_factor,
                  quantile_cont(daily_factor, 0.85) AS p85_factor,
                  count(*) AS distinct_days,
                  sum(interval_count) AS interval_count,
                  sum(interval_count * d_interval_share) / sum(interval_count)
                    AS d_interval_share
           FROM eligible
           GROUP BY count_point_id, day_type, local_hour
           HAVING count(*) >= ?
         ),
         grid AS (
           SELECT s.count_point_id, d.day_type, h.local_hour
           FROM avatar_station_ids s
           CROSS JOIN (SELECT unnest(?::VARCHAR[]) AS day_type) d
           CROSS JOIN (SELECT unnest(range(0,24)) AS local_hour) h
         )
         SELECT g.count_point_id, g.day_type, g.local_hour,
                k.mean_factor,
                k.daily_median_factor,
                k.p15_factor,
                k.p85_factor,
                coalesce(k.distinct_days, 0) AS distinct_days,
                coalesce(k.interval_count, 0) AS interval_count,
                k.d_interval_share
         FROM grid g
         LEFT JOIN kept k USING (count_point_id, day_type, local_hour)
         ORDER BY g.count_point_id, g.day_type, g.local_hour""",
        [
            minimum_intervals_per_hour,
            minimum_distinct_days,
            list(DAY_TYPES),
        ],
    ).fetch_arrow_table()
    table = table.rename_columns(
        [
            "count_point_id",
            "day_type",
            "local_hour",
            "mean_factor",
            "daily_median_factor",
            "p15_factor",
            "p85_factor",
            "distinct_days",
            "interval_count",
            "d_interval_share",
        ]
    )
    if output is not None:
        output.parent.mkdir(parents=True, exist_ok=True)
        pq.write_table(table, output)
    return table


peak_factors = compute_peak_factors


def model_periods(
    periods: Sequence[tuple[clock_time, clock_time]],
) -> tuple[tuple[str, str], ...]:
    """Convert configured peak periods to JSON-safe minute boundaries (section 12)."""
    if any(
        value.second or value.microsecond or value.tzinfo is not None
        for period in periods
        for value in period
    ):
        raise ValueError("peak period boundaries must be local whole minutes")
    return tuple(
        (start.isoformat(timespec="minutes"), end.isoformat(timespec="minutes"))
        for start, end in periods
    )


def _period_bounds(start: str, end: str) -> tuple[int, int, int, int]:
    start_h, start_m = (int(part) for part in start.split(":"))
    end_h, end_m = (int(part) for part in end.split(":"))
    return start_h, start_m, end_h, end_m


def compute_period_factors(
    con: duckdb.DuckDBPyConnection,
    measures: pa.Table | Path,
    calendar: pa.Table,
    *,
    station_ids: Sequence[int],
    references: dict[int, float],
    peak_periods: Sequence[Sequence[str]],
    minimum_distinct_days: int = 20,
    minimum_intervals_per_period: int = 0,
) -> pa.Table:
    """Aggregate exact AM/PM/interpeak factors and floor them at one (section 12)."""
    _register_measures(con, measures)
    con.register("avatar_calendar", calendar)
    ref_rows = [
        {"count_point_id": station_id, "reference_kmh": float(reference)}
        for station_id, reference in references.items()
        if station_id in set(station_ids)
    ]
    con.register(
        "avatar_references",
        pa.Table.from_pylist(ref_rows)
        if ref_rows
        else pa.table(
            {
                "count_point_id": pa.array([], type=pa.int64()),
                "reference_kmh": pa.array([], type=pa.float64()),
            }
        ),
    )
    if len(peak_periods) != 2:
        raise ValueError("peak_periods must contain AM and PM windows")
    am_start_h, am_start_m, am_end_h, am_end_m = _period_bounds(*peak_periods[0])
    pm_start_h, pm_start_m, pm_end_h, pm_end_m = _period_bounds(*peak_periods[1])
    con.execute(
        "CREATE OR REPLACE TEMP TABLE avatar_period_usable AS "
        "SELECT m.count_point_id, CAST(m.measure_start_local AS DATE) AS day, "
        "extract(hour FROM m.measure_start_local)::INTEGER AS hour, "
        "extract(minute FROM m.measure_start_local)::INTEGER AS minute, "
        "m.speed_kmh FROM avatar_measures m "
        "JOIN avatar_calendar c ON CAST(m.measure_start_local AS DATE) = c.day "
        "WHERE m.speed_usable AND m.speed_kmh > 0"
    )
    rows: list[dict[str, object]] = []
    periods = (
        ("AM peak", am_start_h * 60 + am_start_m, am_end_h * 60 + am_end_m),
        ("PM peak", pm_start_h * 60 + pm_start_m, pm_end_h * 60 + pm_end_m),
        (
            "interpeak",
            am_end_h * 60 + am_end_m,
            pm_start_h * 60 + pm_start_m,
        ),
    )
    for station_id in station_ids:
        reference = references.get(station_id)
        if reference is None:
            continue
        con.execute(
            "CREATE OR REPLACE TEMP TABLE avatar_one_station AS "
            "SELECT u.*, c.day_type FROM avatar_period_usable u "
            "JOIN avatar_calendar c ON u.day = c.day "
            "WHERE u.count_point_id = ?",
            [station_id],
        )
        for period, start_minute, end_minute in periods:
            threshold = minimum_intervals_per_period
            if threshold <= 0:
                threshold = max(
                    1,
                    math.ceil((end_minute - start_minute) / 6 / 2),
                )
            data = con.execute(
                "SELECT day_type, day, avg(1.0 / speed_kmh) AS inverse_speed "
                "FROM avatar_one_station "
                "WHERE (hour * 60 + minute) >= ? "
                "AND (hour * 60 + minute) < ? "
                "GROUP BY day_type, day HAVING count(*) >= ?",
                [start_minute, end_minute, threshold],
            ).fetch_arrow_table()
            for day_row in data.to_pylist():
                # Aggregation below is by station-period-day type to avoid
                # unqualified day weighting.
                pass
            data = con.execute(
                "SELECT day_type, avg(inverse_speed) AS inverse_speed, "
                "count(*) AS distinct_days "
                "FROM (SELECT day_type, day, avg(1.0 / speed_kmh) AS inverse_speed "
                "      FROM avatar_one_station "
                "      WHERE (hour * 60 + minute) >= ? "
                "      AND (hour * 60 + minute) < ? "
                "      GROUP BY day_type, day "
                "      HAVING count(*) >= ?) d "
                "GROUP BY day_type",
                [start_minute, end_minute, threshold],
            ).fetch_arrow_table()
            for row in data.to_pylist():
                distinct_days = int(row["distinct_days"])
                if distinct_days < minimum_distinct_days:
                    continue
                before = float(reference) * float(row["inverse_speed"])
                rows.append(
                    {
                        "count_point_id": station_id,
                        "day_type": str(row["day_type"]),
                        "period": period,
                        "factor_before_floor": before,
                        "factor": max(before, 1.0),
                        "distinct_days": distinct_days,
                    }
                )
    if not rows:
        table = pa.table(
            {
                "count_point_id": pa.array([], type=pa.int64()),
                "day_type": pa.array([], type=pa.string()),
                "period": pa.array([], type=pa.string()),
                "factor_before_floor": pa.array([], type=pa.float64()),
                "factor": pa.array([], type=pa.float64()),
                "distinct_days": pa.array([], type=pa.int32()),
            }
        )
    else:
        table = pa.Table.from_pylist(rows)
    below = sum(
        1
        for row in table.to_pylist()
        if row["factor_before_floor"] is not None
        and float(row["factor_before_floor"]) < 1.0
    )
    table = table.append_column(
        "below_one_count",
        pa.array([below] * table.num_rows, type=pa.int64()),
    )
    return table


def compute_inbound_feature(
    *,
    station_x_m: float,
    station_y_m: float,
    bearing_deg: float,
    activity_cells: pa.Table,
    grid_cell_m: int,
    radius_m: int,
) -> float:
    """Log 4 km activity ahead minus behind along the station edge direction."""
    xs, ys, activities = _prepare_activity_arrays(
        activity_cells, grid_cell_m
    )
    return _inbound_feature_arrays(
        station_x_m=station_x_m,
        station_y_m=station_y_m,
        bearing_deg=bearing_deg,
        xs=xs,
        ys=ys,
        activities=activities,
        radius_m=radius_m,
    )


def _prepare_activity_arrays(
    activity_cells: pa.Table,
    grid_cell_m: int,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    rows = activity_cells.to_pylist()
    xs: list[float] = []
    ys: list[float] = []
    activities: list[float] = []
    for row in rows:
        if "x" in row and "y" in row:
            xs.append(float(row["x"]))
            ys.append(float(row["y"]))
        else:
            xs.append(float(row["gx"]) * grid_cell_m)
            ys.append(float(row["gy"]) * grid_cell_m)
        activities.append(float(row["activity"]))
    return (
        np.asarray(xs, dtype=np.float64),
        np.asarray(ys, dtype=np.float64),
        np.asarray(activities, dtype=np.float64),
    )


_INBOUND_SHIFT_M = 2000.0


def _inbound_feature_arrays(
    *,
    station_x_m: float,
    station_y_m: float,
    bearing_deg: float,
    xs: np.ndarray,
    ys: np.ndarray,
    activities: np.ndarray,
    radius_m: int,
) -> float:
    bearing = math.radians(float(bearing_deg))
    dx = math.sin(bearing) * _INBOUND_SHIFT_M
    dy = math.cos(bearing) * _INBOUND_SHIFT_M

    def density(point_x: float, point_y: float) -> float:
        inside = (
            (xs - point_x) ** 2
            + (ys - point_y) ** 2
            <= radius_m**2
        )
        total = float(np.sum(activities[inside], dtype=np.float64))
        return total / (math.pi * (radius_m / 1000.0) ** 2)

    ahead = density(station_x_m + dx, station_y_m + dy)
    behind = density(station_x_m - dx, station_y_m - dy)
    return math.log1p(max(ahead, 0.0)) - math.log1p(max(behind, 0.0))


_PEAK_CANDIDATES = (
    "road_class_group",
    "link_indicator",
    "lanes_value",
    "lanes_missing",
    "intersection_spacing_m",
    "intersection_density_400m",
    "activity_density_400m_log",
    "activity_density_4km_log",
    "inbound",
)


def _road_class_group(value: object) -> str:
    road = str(value or "").lower()
    if road.startswith("motorway"):
        return "motorway"
    if road.startswith("trunk"):
        return "trunk"
    if road.startswith("primary"):
        return "primary"
    return "(other)"


def density_taper_weight(
    *,
    density_log: float,
    density_min_log: float,
    density_p05_log: float,
) -> float:
    """Return the configured linear taper weight for 4 km log activity."""
    if density_p05_log <= density_min_log:
        raise ValueError("density_taper_p05_log must exceed density_taper_min_log")
    if not math.isfinite(density_log):
        return 0.0
    if density_log <= density_min_log:
        return 0.0
    if density_log >= density_p05_log:
        return 1.0
    return (density_log - density_min_log) / (
        density_p05_log - density_min_log
    )


def evaluate_peak_model(
    model: dict[str, object] | None,
    features: dict[str, object],
) -> float:
    """Evaluate one fitted AVATAR log-factor model on edge features."""
    if model is None:
        return 1.0
    intercept = float(model["intercept"])
    coefficients = model["coefficients"]
    coefficient_values = model["coefficient_values"]
    if not isinstance(coefficients, list) or not isinstance(
        coefficient_values, list
    ):
        raise ValueError("invalid peak-factor model coefficients")
    log_factor = intercept
    for index, term in enumerate(coefficients, start=1):
        if not isinstance(term, dict):
            raise ValueError("invalid peak-factor model term")
        name = str(term["term"])
        mean = float(term["mean"])
        scale = float(term["scale"])
        if "level" in term:
            level = str(term["level"])
            baseline = str(term["baseline"])
            value = str(features.get(name) or baseline)
            raw = 1.0 if value == level else 0.0
            standardized = (raw - mean) / scale
        else:
            raw = features.get(name)
            if raw is None:
                raw = float(term["impute"])
            else:
                raw = float(raw)
            if "training_min" in term and "training_max" in term:
                raw = float(np.clip(raw, term["training_min"], term["training_max"]))
            standardized = (raw - mean) / scale
        log_factor += float(coefficient_values[index]) * standardized
    return math.exp(log_factor)


def edge_peak_factor(
    *,
    highway: str,
    model: dict[str, object] | None,
    features: dict[str, object],
    density_log: float,
    density_min_log: float,
    density_p05_log: float,
    smearing_factor: float = 1.0,
) -> dict[str, float]:
    """Apply the tapered AVATAR factor to one national-network edge."""
    if highway not in _NATIONAL_PEAK_HIGHWAYS:
        return {"F_model": 1.0, "w": 0.0, "F": 1.0}
    if not math.isfinite(smearing_factor) or smearing_factor <= 0.0:
        raise ValueError("Duan smearing factor must be finite and positive")
    model_factor = evaluate_peak_model(model, features) * smearing_factor
    weight = density_taper_weight(
        density_log=density_log,
        density_min_log=density_min_log,
        density_p05_log=density_p05_log,
    )
    factor = max(1.0, 1.0 + weight * (model_factor - 1.0))
    return {
        "F_model": float(model_factor),
        "w": float(weight),
        "F": float(factor),
    }


def _oof_factor_metrics(
    candidate_features: pa.Table,
    models: dict[str, object],
) -> list[dict[str, str | int | float]]:
    """Summarize arithmetic station factors and Duan smearing by period."""
    candidate_rows = candidate_features.to_pylist()
    summaries: list[dict[str, str | int | float]] = []
    for model_key, model in sorted(models.items()):
        if not isinstance(model, dict):
            raise ValueError(f"invalid peak model for {model_key}")
        period, day_type = model_key.split("|", 1)
        subset = [
            row
            for row in candidate_rows
            if str(row["period"]) == period
            and str(row["day_type"]) == day_type
        ]
        predictions = model.get("out_of_fold_predictions")
        if not isinstance(predictions, list) or len(predictions) != len(subset):
            raise ValueError(
                f"out-of-fold predictions do not match candidate rows for {model_key}"
            )
        observed_values: list[float] = []
        predicted_values: list[float] = []
        exp_residuals: list[float] = []
        for row, prediction in zip(subset, predictions, strict=True):
            if prediction is None:
                continue
            observed = float(row["factor"])
            predicted = float(prediction)
            if observed <= 0.0 or predicted <= 0.0:
                raise ValueError("observed and predicted factors must be positive")
            observed_values.append(observed)
            predicted_values.append(predicted)
            exp_residuals.append(observed / predicted)
        if not observed_values:
            continue
        mean_observed = float(np.mean(observed_values))
        mean_predicted = float(np.mean(predicted_values))
        summaries.append(
            {
                "period": period,
                "day_type": day_type,
                "station_count": len(observed_values),
                "mean_observed": mean_observed,
                "mean_predicted": mean_predicted,
                "observed_to_predicted_mean_ratio": (
                    mean_observed / mean_predicted
                ),
                "duan_smearing_factor": float(np.mean(exp_residuals)),
            }
        )
    return summaries


def _oof_factor_report_lines(
    candidate_features: pa.Table | None,
    models: dict[str, object],
    *,
    smearing_applied: bool = False,
) -> list[str]:
    """Format arithmetic OOF means and Duan smearing for the pilot report."""
    smearing_status = "applied" if smearing_applied else "not applied"
    lines = [
        "",
        "## Out-of-fold factor level",
        "",
        "The mean ratio is arithmetic observed mean divided by arithmetic "
        "out-of-fold predicted mean. "
        f"Duan smearing is {smearing_status}.",
        "",
        "| Period | Day type | Stations | Mean observed | Mean OOF predicted | "
        "Observed/predicted mean ratio | Duan smearing factor |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    if candidate_features is None:
        lines.append("- Unavailable: matched station features missing.")
        return lines
    for row in _oof_factor_metrics(candidate_features, models):
        mean_ratio = float(row["observed_to_predicted_mean_ratio"])
        lines.append(
            f"| {row['period']} | {row['day_type']} | {row['station_count']} "
            f"| {float(row['mean_observed']):.3f} "
            f"| {float(row['mean_predicted']):.3f} "
            f"| {mean_ratio:.3f} "
            f"| {float(row['duan_smearing_factor']):.3f} |"
        )
    return lines


def _radial_check_results(
    candidate_features: pa.Table,
    *,
    excluded_roads: Sequence[str],
) -> tuple[set[int], list[tuple[int, str, str]]]:
    """Return unique checked stations and direction failures for radial roads."""
    excluded = set(excluded_roads)
    checked: set[int] = set()
    failures: set[tuple[int, str, str]] = set()
    for row in candidate_features.to_pylist():
        road = str(row.get("op_road_name") or "")
        destination = str(row.get("op_destination") or "")
        if (
            road not in {"A62", "A63", "N230", "A631"}
            or road in excluded
            or not destination
        ):
            continue
        station_id = int(row["count_point_id"])
        checked.add(station_id)
        inbound = float(row["inbound"])
        toward_bordeaux = "bordeaux" in destination.lower()
        if (inbound <= 0.0 if toward_bordeaux else inbound >= 0.0):
            failures.add((station_id, road, destination))
    return checked, sorted(failures)


def _station_check_groups(
    station_periods: pa.Table,
    matches: pa.Table,
    factors: pa.Table,
    station_highways: dict[str, str],
) -> dict[tuple[str, str], list[tuple[float, float]]]:
    """Compare observed and applied weekday station factors (section 12)."""
    matches_by_id = {
        int(row["count_point_id"]): str(row["edge_key"])
        for row in matches.to_pylist()
        if row.get("edge_key") is not None
    }
    factor_by_key = {
        (str(row["edge_key"]), str(row["day_type"]), str(row["period"])): float(
            row["F"]
        )
        for row in factors.to_pylist()
    }
    groups: dict[tuple[str, str], list[tuple[float, float]]] = {}
    for row in station_periods.to_pylist():
        day_type = str(row["day_type"])
        if day_type not in _APPLIED_DAY_TYPES or row.get("factor") is None:
            continue
        edge_key = matches_by_id.get(int(row["count_point_id"]))
        if edge_key is None:
            continue
        period = str(row["period"])
        applied = factor_by_key.get((edge_key, day_type, period))
        if applied is None:
            if station_highways.get(edge_key) in _NATIONAL_PEAK_HIGHWAYS:
                raise ValueError(
                    f"national-class station edge {edge_key} lacks an applied "
                    f"factor for {day_type}, {period}"
                )
            applied = 1.0
        groups.setdefault((period, day_type), []).append(
            (applied, float(row["factor"]))
        )
    return groups


def build_peak_candidate_features(
    *,
    period_factors: pa.Table,
    stations: pa.Table,
    matches: pa.Table,
    edge_features: pa.Table,
    edges: pa.Table | None = None,
    activity_cells: pa.Table | None = None,
    grid_cell_m: int = 200,
    radius_m: int = 4000,
    bearing_half_window_m: float = 100.0,
) -> pa.Table:
    """Join station-period targets to matched-edge network and density features."""
    stations_by_id = {row["count_point_id"]: row for row in stations.to_pylist()}
    matches_by_id = {row["count_point_id"]: row for row in matches.to_pylist()}
    edge_by_key = {
        row["edge_key"]: row
        for row in edge_features.to_pylist()
        if row.get("edge_key") is not None
    }
    edge_geometry_by_key = (
        {
            row["edge_key"]: row["geometry_wkb"]
            for row in edges.to_pylist()
            if row.get("edge_key") is not None
            and row.get("geometry_wkb") is not None
        }
        if edges is not None
        else {}
    )
    activity_arrays = (
        _prepare_activity_arrays(activity_cells, grid_cell_m)
        if activity_cells is not None
        else None
    )
    rows: list[dict[str, object]] = []
    for row in period_factors.to_pylist():
        station_id = int(row["count_point_id"])
        station = stations_by_id.get(station_id, {})
        match = matches_by_id.get(station_id, {})
        edge = edge_by_key.get(match.get("edge_key"))
        if edge is None:
            continue
        road = str(station.get("op_road_name") or "")
        if road == "A630":
            road_group = "A630 ring road"
        elif str(match.get("highway") or "") == "motorway":
            road_group = "other motorways"
        elif road == "N230":
            road_group = "N230"
        elif road == "N89":
            road_group = "other trunk roads"
        else:
            road_group = "other roads"
        lane_value = edge.get("lanes_value")
        lane_missing = edge.get("lanes_missing")
        local_bearing = None
        geometry_wkb = edge_geometry_by_key.get(match.get("edge_key"))
        if geometry_wkb is not None:
            try:
                line = shapely.from_wkb(
                    bytes(geometry_wkb)
                    if isinstance(geometry_wkb, (bytes, bytearray, memoryview))
                    else geometry_wkb
                )
                point = shapely.Point(
                    float(station.get("x_3035") or 0.0),
                    float(station.get("y_3035") or 0.0),
                )
                local_bearing = bearing_at(
                    line,
                    point,
                    bearing_half_window_m,
                )
            except (TypeError, ValueError):
                local_bearing = None
        rows.append(
            {
                "count_point_id": station_id,
                "station_name": str(station.get("station_name") or station_id),
                "op_destination": str(station.get("op_destination") or ""),
                "op_road_name": road,
                "road_group": road_group,
                "period": row["period"],
                "day_type": row["day_type"],
                "factor": float(row["factor"]),
                "road_class_group": _road_class_group(edge.get("road_class")),
                "link_indicator": float(edge.get("link_indicator") or 0.0),
                "lanes_value": None if lane_value is None else float(lane_value),
                "lanes_missing": (
                    1.0
                    if lane_missing is None
                    else float(lane_missing)
                ),
                "intersection_spacing_m": edge.get("intersection_spacing_m"),
                "intersection_density_400m": edge.get("intersection_density_400m"),
                "activity_density_400m_log": edge.get(
                    "activity_density_400m_log"
                ),
                "activity_density_4km_log": edge.get(
                    "activity_density_4km_log"
                ),
                "inbound": (
                    _inbound_feature_arrays(
                        station_x_m=float(station.get("x_3035") or 0.0),
                        station_y_m=float(station.get("y_3035") or 0.0),
                        bearing_deg=float(local_bearing)
                        if local_bearing is not None
                        else 0.0,
                        xs=activity_arrays[0],
                        ys=activity_arrays[1],
                        activities=activity_arrays[2],
                        radius_m=radius_m,
                    )
                    if activity_arrays is not None
                    else 0.0
                ),
            }
        )
    return pa.Table.from_pylist(rows) if rows else pa.table(
        {
            name: pa.array([], type=pa.float64())
            for name in (
                "link_indicator",
                "lanes_value",
                "lanes_missing",
                "intersection_spacing_m",
                "intersection_density_400m",
                "activity_density_400m_log",
                "activity_density_4km_log",
                "inbound",
            )
        }
    )


def _numeric_matrix(
    values: np.ndarray,
    train: np.ndarray,
    predict: np.ndarray,
) -> tuple[np.ndarray, np.ndarray, dict[str, float]]:
    train_raw = np.asarray(values[train], dtype=np.float64)
    predict_raw = np.asarray(values[predict], dtype=np.float64)
    finite = np.isfinite(train_raw)
    impute = float(np.median(train_raw[finite])) if finite.any() else 0.0
    train_values = np.where(finite, train_raw, impute)
    predict_values = np.where(
        np.isfinite(predict_raw), predict_raw, impute
    )
    mean = float(np.mean(train_values))
    scale = float(np.std(train_values))
    if not np.isfinite(scale) or scale < 1e-12:
        scale = 1.0
    training_min = float(np.min(train_values))
    training_max = float(np.max(train_values))
    predict_values = np.clip(predict_values, training_min, training_max)
    train_column = (train_values - mean) / scale
    predict_column = (predict_values - mean) / scale
    params = {
        "impute": impute,
        "mean": mean,
        "scale": scale,
        "training_min": training_min,
        "training_max": training_max,
    }
    return train_column[:, None], predict_column[:, None], params


def _relative_error(target: np.ndarray, prediction: np.ndarray) -> float:
    valid = np.isfinite(target) & np.isfinite(prediction) & (target > 0)
    if not valid.any():
        return float("inf")
    return float(
        np.median(np.abs(prediction[valid] - target[valid]) / target[valid])
        * 100.0
    )


def _spearman(values_a: np.ndarray, values_b: np.ndarray) -> float | None:
    if len(values_a) < 2 or np.std(values_a) == 0 or np.std(values_b) == 0:
        return None

    def ranks(values: np.ndarray) -> np.ndarray:
        result = np.empty(len(values), dtype=np.float64)
        order = np.argsort(values, kind="stable")
        start = 0
        while start < len(values):
            end = start + 1
            while end < len(values) and values[order[end]] == values[order[start]]:
                end += 1
            average_rank = (float(start + 1) + float(end)) / 2.0
            result[order[start:end]] = average_rank
            start = end
        return result

    ranks_a = ranks(values_a)
    ranks_b = ranks(values_b)
    return float(np.corrcoef(ranks_a, ranks_b)[0, 1])


def _categorical_values(values: Sequence[object], feature: str) -> np.ndarray:
    if feature == "link_indicator":
        return np.asarray([f"{float(value):.1f}" for value in values], dtype=object)
    return np.asarray([str(value) for value in values], dtype=object)


def _merge_sparse_categorical_levels(
    rows: list[dict[str, object]],
) -> dict[str, dict[str, str]]:
    """Merge categorical levels used by fewer than three station sites."""
    merges: dict[str, dict[str, str]] = {}
    for feature in ("road_class_group", "link_indicator"):
        support: dict[str, set[str]] = {}
        for row in rows:
            if feature == "link_indicator":
                level = f"{float(row[feature]):.1f}"
            else:
                level = str(row[feature])
            support.setdefault(level, set()).add(str(row["station_name"]))
        level_merges: dict[str, str] = {}
        for level in sorted(support):
            if len(support[level]) >= 3:
                continue
            if feature == "road_class_group" and level == "primary":
                target = "trunk"
            elif feature == "link_indicator":
                numeric = float(level)
                targets = [
                    candidate
                    for candidate in support
                    if candidate != level
                ]
                target = min(
                    targets,
                    key=lambda candidate: abs(float(candidate) - numeric),
                ) if targets else level
            else:
                targets = [candidate for candidate in support if candidate != level]
                target = min(
                    targets,
                    key=lambda candidate: (
                        0
                        if candidate == "trunk"
                        else 1
                        if candidate == "(other)"
                        else 2
                        if candidate == "primary"
                        else 3
                    ),
                ) if targets else level
            level_merges[level] = target
        for row in rows:
            if feature == "link_indicator":
                level = f"{float(row[feature]):.1f}"
                if level in level_merges:
                    row[feature] = float(level_merges[level])
            else:
                level = str(row[feature])
                if level in level_merges:
                    row[feature] = level_merges[level]
        if level_merges:
            merges[feature] = level_merges
    return merges


def fit_peak_factor_models(
    table: pa.Table,
    *,
    cv_folds: int = 5,
    stopping_percentage_points: float = 0.5,
) -> dict[str, object]:
    """Fit log-factor forward-selection models with station-grouped CV."""
    rows = table.to_pylist()
    level_merges = _merge_sparse_categorical_levels(rows)
    baselines: dict[str, list[dict[str, object]]] = {
        "intercept_only": [],
        "road_group_mean": [],
    }
    models: dict[str, dict[str, object]] = {}
    for period in sorted(set(str(row["period"]) for row in rows)):
        for day_type in sorted(set(str(row["day_type"]) for row in rows)):
            if day_type not in ("school-term-weekday", "school-holiday-weekday"):
                continue
            subset = [
                row
                for row in rows
                if str(row["period"]) == period
                and str(row["day_type"]) == day_type
            ]
            if not subset:
                continue
            target = np.asarray([float(row["factor"]) for row in subset])
            target_log = np.log(target)
            sites = sorted(set(str(row["station_name"]) for row in subset))
            if len(sites) < cv_folds:
                raise ValueError(
                    f"peak model needs at least {cv_folds} station sites; "
                    f"found {len(sites)}"
                )
            site_folds = {
                site: index % cv_folds
                for index, site in enumerate(sites)
            }
            folds = np.asarray(
                [site_folds[str(row["station_name"])] for row in subset]
            )
            heldout_intercept = np.full(len(subset), np.nan)
            heldout_group = np.full(len(subset), np.nan)
            for fold in range(cv_folds):
                test = np.flatnonzero(folds == fold)
                train = np.flatnonzero(folds != fold)
                if not len(test) or not len(train):
                    continue
                heldout_intercept[test] = np.exp(
                    np.mean(target_log[train])
                )
                for index in test:
                    group = subset[int(index)]["road_group"]
                    group_target = [
                        target_log[j]
                        for j in train
                        if subset[int(j)]["road_group"] == group
                    ]
                    heldout_group[index] = np.exp(
                        np.mean(group_target)
                        if group_target
                        else np.mean(target_log[train])
                    )
            intercept_error = _relative_error(target, heldout_intercept)
            group_error = _relative_error(target, heldout_group)
            baselines["intercept_only"].append(
                {
                    "period": period,
                    "day_type": day_type,
                    "error_percent": intercept_error,
                }
            )
            baselines["road_group_mean"].append(
                {"period": period, "day_type": day_type, "error_percent": group_error}
            )
            selected: list[str] = []
            steps: list[dict[str, object]] = []
            current_error = intercept_error
            remaining = list(_PEAK_CANDIDATES)
            while remaining:
                trials: list[dict[str, object]] = []
                for candidate in remaining:
                    predictions = np.full(len(subset), np.nan)
                    for fold in range(cv_folds):
                        test = np.flatnonzero(folds == fold)
                        train = np.flatnonzero(folds != fold)
                        if not len(test) or not len(train):
                            continue
                        features = [*selected, candidate]
                        train_columns: list[np.ndarray] = [
                            np.ones(len(train))
                        ]
                        test_columns: list[np.ndarray] = [
                            np.ones(len(test))
                        ]
                        estimable = True
                        for feature in features:
                            if feature in ("road_class_group", "link_indicator"):
                                train_values = _categorical_values(
                                    [subset[int(i)][feature] for i in train],
                                    feature,
                                )
                                test_values = _categorical_values(
                                    [subset[int(i)][feature] for i in test],
                                    feature,
                                )
                                levels = sorted(set(train_values.tolist()))
                                if len(levels) < 2:
                                    estimable = False
                                    break
                                for level in levels[1:]:
                                    train_columns.append(
                                        (train_values == level).astype(float)
                                    )
                                    test_columns.append(
                                        (test_values == level).astype(float)
                                    )
                            else:
                                values = np.asarray(
                                    [
                                        subset[int(i)][feature]
                                        for i in range(len(subset))
                                    ],
                                    dtype=np.float64,
                                )
                                train_col, test_col, _ = _numeric_matrix(
                                    values, train, test
                                )
                                train_columns.append(train_col[:, 0])
                                test_columns.append(test_col[:, 0])
                        if not estimable:
                            continue
                        x_train = np.column_stack(train_columns)
                        x_test = np.column_stack(test_columns)
                        coefficients = np.linalg.lstsq(
                            x_train,
                            target_log[train],
                            rcond=None,
                        )[0]
                        predictions[test] = np.exp(x_test @ coefficients)
                    trial_error = _relative_error(target, predictions)
                    trials.append(
                        {
                            "candidate": candidate,
                            "heldout_error_percent": trial_error,
                        }
                    )
                valid = [
                    trial
                    for trial in trials
                    if np.isfinite(trial["heldout_error_percent"])
                ]
                if not valid:
                    break
                best = min(
                    valid,
                    key=lambda trial: (
                        float(trial["heldout_error_percent"]),
                        _PEAK_CANDIDATES.index(str(trial["candidate"])),
                    ),
                )
                reduction = current_error - float(best["heldout_error_percent"])
                if reduction < stopping_percentage_points:
                    steps.append(
                        {
                            "step": len(steps) + 1,
                            "stop_reason": "best reduction below 0.5 percentage points",
                            "trials": trials,
                        }
                    )
                    break
                selected.append(str(best["candidate"]))
                current_error = float(best["heldout_error_percent"])
                steps.append(
                    {
                        "step": len(steps) + 1,
                        "selected": str(best["candidate"]),
                        "heldout_error_percent": current_error,
                        "trials": trials,
                    }
                )
                remaining.remove(str(best["candidate"]))

            all_rows = np.arange(len(subset))
            train_columns: list[np.ndarray] = [np.ones(len(subset))]
            terms: list[dict[str, object]] = []
            for feature in selected:
                if feature in ("road_class_group", "link_indicator"):
                    values = _categorical_values(
                        [row[feature] for row in subset],
                        feature,
                    )
                    levels = sorted(set(values.tolist()))
                    for level in levels[1:]:
                        train_columns.append((values == level).astype(float))
                        indicator = (values == level).astype(float)
                        terms.append(
                            {
                                "term": feature,
                                "level": level,
                                "baseline": levels[0],
                                "mean": float(np.mean(indicator)),
                                "scale": float(np.std(indicator)),
                            }
                        )
                else:
                    values = np.asarray(
                        [
                            subset[int(i)][feature]
                            for i in range(len(subset))
                        ],
                        dtype=np.float64,
                    )
                    col, _, params = _numeric_matrix(values, all_rows, all_rows)
                    train_columns.append(col[:, 0])
                    terms.append({"term": feature, **params})
            x_full = np.column_stack(train_columns)
            coefficients = np.linalg.lstsq(x_full, target_log, rcond=None)[0]
            coefficient_table: list[dict[str, object]] = [
                {
                    "term": "(intercept)",
                    "level": None,
                    "standardised_coefficient": float(coefficients[0]),
                    "own_unit_coefficient": None,
                    "training_mean": None,
                    "training_std": None,
                }
            ]
            coefficient_index = 1
            for term in terms:
                if "level" in term:
                    standardised = float(coefficients[coefficient_index])
                    coefficient_table.append(
                        {
                            "term": str(term["term"]),
                            "level": str(term["level"]),
                            "baseline": str(term["baseline"]),
                            "standardised_coefficient": standardised,
                            "own_unit_coefficient": standardised,
                            "training_mean": float(term["mean"]),
                            "training_std": float(term["scale"]),
                        }
                    )
                else:
                    standardised = float(coefficients[coefficient_index])
                    coefficient_table.append(
                        {
                            "term": str(term["term"]),
                            "level": None,
                            "standardised_coefficient": standardised,
                            "own_unit_coefficient": standardised / float(term["scale"]),
                            "training_mean": float(term["mean"]),
                            "training_std": float(term["scale"]),
                        }
                    )
                coefficient_index += 1
            out_of_fold = np.full(len(subset), np.nan)
            for fold in range(cv_folds):
                test = np.flatnonzero(folds == fold)
                train = np.flatnonzero(folds != fold)
                if not len(test) or not len(train):
                    continue
                fold_train_columns: list[np.ndarray] = [np.ones(len(train))]
                fold_test_columns: list[np.ndarray] = [np.ones(len(test))]
                for feature in selected:
                    if feature in ("road_class_group", "link_indicator"):
                        train_values = _categorical_values(
                            [subset[int(i)][feature] for i in train],
                            feature,
                        )
                        test_values = _categorical_values(
                            [subset[int(i)][feature] for i in test],
                            feature,
                        )
                        levels = sorted(set(train_values.tolist()))
                        if len(levels) < 2:
                            fold_train_columns = []
                            break
                        for level in levels[1:]:
                            fold_train_columns.append(
                                (train_values == level).astype(float)
                            )
                            fold_test_columns.append(
                                (test_values == level).astype(float)
                            )
                    else:
                        values = np.asarray(
                            [subset[int(i)][feature] for i in range(len(subset))],
                            dtype=np.float64,
                        )
                        train_col, test_col, _ = _numeric_matrix(
                            values, train, test
                        )
                        fold_train_columns.append(train_col[:, 0])
                        fold_test_columns.append(test_col[:, 0])
                if not fold_train_columns:
                    continue
                fold_coefficients = np.linalg.lstsq(
                    np.column_stack(fold_train_columns),
                    target_log[train],
                    rcond=None,
                )[0]
                out_of_fold[test] = np.exp(
                    np.column_stack(fold_test_columns) @ fold_coefficients
                )
            valid_oof = (
                np.isfinite(out_of_fold)
                & (out_of_fold > 0.0)
                & np.isfinite(target_log)
            )
            duan_smearing_factor = (
                float(
                    np.mean(
                        np.exp(
                            target_log[valid_oof]
                            - np.log(out_of_fold[valid_oof])
                        )
                    )
                )
                if np.any(valid_oof)
                else 1.0
            )
            factor_at_training_means = float(
                np.exp(np.mean(x_full @ coefficients))
            )
            models[f"{period}|{day_type}"] = {
                "period": period,
                "day_type": day_type,
                "intercept": float(coefficients[0]),
                "exp_intercept": factor_at_training_means,
                "coefficients": terms,
                "coefficient_values": [
                    float(value) for value in coefficients
                ],
                "coefficient_table": coefficient_table,
                "selected_features": selected,
                "heldout_error_percent": current_error,
                "duan_smearing_factor": duan_smearing_factor,
                "selection_steps": steps,
                "out_of_fold_predictions": [
                    None if not np.isfinite(value) else float(value)
                    for value in out_of_fold
                ],
            }
    return {
        "cv_folds": cv_folds,
        "metric": "median absolute relative factor error (%)",
        "baselines": baselines,
        "models": models,
        "candidate_features": list(_PEAK_CANDIDATES),
        "level_merges": level_merges,
    }


def excluded_stations(
    con: duckdb.DuckDBPyConnection,
    *,
    stations: pa.Table,
    matches: pa.Table,
    measures: pa.Table | Path,
    calendar: pa.Table,
    min_station_usable_share: float,
) -> pa.Table:
    """Report every station left out and the reason."""
    con.register("avatar_stations", stations)
    con.register("avatar_matches", matches)
    _register_measures(con, measures)
    con.register("avatar_calendar", calendar)
    first, last = con.execute(
        "SELECT min(day), max(day) FROM avatar_calendar"
    ).fetchone()
    expected = int((last.toordinal() - first.toordinal() + 1) * 240)
    return con.execute(
        """WITH stats AS (
           SELECT s.count_point_id,
                  s.station_name,
                  s.op_road_name,
                  m.match_status,
                  coalesce(m.position_conflict, false) AS position_conflict,
                  coalesce(m.sibling_conflict, false) AS sibling_conflict,
                  coalesce(u.usable_count, 0) AS usable_count
           FROM avatar_stations s
           LEFT JOIN avatar_matches m USING (count_point_id)
           LEFT JOIN (
             SELECT count_point_id, count(*) FILTER (WHERE speed_usable) AS usable_count
             FROM avatar_measures GROUP BY count_point_id
           ) u USING (count_point_id)
        )
        SELECT *,
               CASE
                 WHEN match_status NOT IN ('directional','positional')
                   THEN 'match_status'
                 WHEN position_conflict THEN 'position_conflict'
                 WHEN sibling_conflict THEN 'sibling_conflict'
                 WHEN usable_count < ? * ? THEN 'usable_speed_coverage'
                 ELSE 'kept'
               END AS exclusion_reason,
               usable_count::DOUBLE / ? AS usable_share
        FROM stats
        WHERE match_status NOT IN ('directional','positional')
           OR position_conflict OR sibling_conflict
           OR usable_count < ? * ?
        ORDER BY count_point_id""",
        [
            min_station_usable_share,
            expected,
            expected,
            min_station_usable_share,
            expected,
        ],
    ).fetch_arrow_table()


def summarize_sensitivity(
    sensitivity: pa.Table,
    *,
    stations: pa.Table | None = None,
    matches: pa.Table | None = None,
) -> list[str]:
    """Summarize D/reference sensitivity by road and hour (P2 small fix)."""
    station_rows = (
        {row["count_point_id"]: row for row in stations.to_pylist()}
        if stations is not None
        else {}
    )
    match_rows = (
        {row["count_point_id"]: row for row in matches.to_pylist()}
        if matches is not None
        else {}
    )

    def road_group(row: dict[str, object]) -> str:
        if row.get("road_group") is not None:
            return str(row["road_group"])
        station_id = int(row["count_point_id"])
        road = str(station_rows.get(station_id, {}).get("op_road_name") or "")
        highway = str(match_rows.get(station_id, {}).get("highway") or "")
        if road == "A630":
            return "A630 ring road"
        if highway == "motorway":
            return "other motorways"
        if road == "N230":
            return "N230"
        if road == "N89":
            return "other trunk roads"
        return "other roads"

    lines: list[str] = []
    groups: dict[tuple[str, int], list[dict[str, object]]] = {}
    for row in sensitivity.to_pylist():
        key = (road_group(row), int(row["local_hour"]))
        groups.setdefault(key, []).append(row)
    for (group, hour), rows in sorted(groups.items()):
        for label, column in (
            ("D", "without_d_difference"),
            ("reference a", "reference_a_difference"),
        ):
            values = [
                float(row[column])
                for row in rows
                if row.get(column) is not None
                and np.isfinite(float(row[column]))
            ]
            if not values:
                continue
            ordered = sorted(values)
            median = ordered[len(ordered) // 2]
            absolute = sorted(abs(value) for value in values)
            p90 = absolute[min(len(absolute) - 1, math.ceil(0.9 * len(absolute)) - 1)]
            count = sum(abs(value) > 0.2 for value in values)
            lines.append(
                f"| {group} | {hour:02d}:00 | {label} | "
                f"{median:.3f} | {p90:.3f} | {count} |"
            )
    return lines


def compute_vehicle_mix(
    con: duckdb.DuckDBPyConnection,
    measures: pa.Table | Path,
    *,
    stations: pa.Table,
    matches: pa.Table,
    period_factors: pa.Table,
    peak_periods: Sequence[Sequence[str]],
    hourly_factors: pa.Table | None = None,
) -> dict[str, object]:
    """Describe truck shares and correlations; this does not fit a correction."""
    _register_measures(con, measures)
    con.register("vehicle_stations", stations)
    con.register("vehicle_matches", matches)
    station_rows = {row["count_point_id"]: row for row in stations.to_pylist()}
    match_rows = {row["count_point_id"]: row for row in matches.to_pylist()}

    def road_group(station_id: int) -> str:
        road = str(station_rows.get(station_id, {}).get("op_road_name") or "")
        highway = str(match_rows.get(station_id, {}).get("highway") or "")
        if road == "A630":
            return "A630 ring road"
        if highway == "motorway":
            return "other motorways"
        if road == "N230":
            return "N230"
        if road == "N89":
            return "other trunk roads"
        return "other roads"

    table = con.execute(
        """SELECT m.count_point_id,
                  extract(hour FROM m.measure_start_local)::INTEGER AS local_hour,
                  sum(m.flow_trucks_veh_h)::DOUBLE AS trucks,
                  sum(m.flow_veh_h)::DOUBLE AS flow
           FROM avatar_measures m
           WHERE m.flow_usable
             AND m.flow_trucks_veh_h IS NOT NULL
             AND m.flow_veh_h IS NOT NULL
             AND extract(minute FROM m.measure_start_local)::INTEGER = 0
           GROUP BY m.count_point_id, local_hour"""
    ).fetch_arrow_table()
    hourly: dict[str, list[dict[str, object]]] = {}
    station_night: dict[int, float] = {}
    station_night_flow: dict[int, float] = {}
    station_period_shares: dict[int, dict[str, float]] = {}
    station_period_flows: dict[int, dict[str, float]] = {}
    for row in table.to_pylist():
        station_id = int(row["count_point_id"])
        flow = float(row["flow"] or 0.0)
        share = float(row["trucks"] or 0.0) / flow if flow > 0 else None
        if share is None:
            continue
        group = road_group(station_id)
        hourly.setdefault(group, []).append(
            {"local_hour": int(row["local_hour"]), "share": share}
        )
        hour = int(row["local_hour"])
        if 1 <= hour <= 3:
            station_night.setdefault(station_id, 0.0)
            station_night[station_id] += float(row["trucks"] or 0.0)
            station_night_flow.setdefault(station_id, 0.0)
            station_night_flow[station_id] += flow
        if 7 <= hour < 10:
            period = "AM peak"
        elif 16 <= hour < 19:
            period = "PM peak"
        elif 9 <= hour < 16:
            period = "interpeak"
        else:
            period = ""
        if period:
            station_period_shares.setdefault(station_id, {}).setdefault(period, 0.0)
            station_period_shares[station_id][period] += float(row["trucks"] or 0.0)
            station_period_flows.setdefault(station_id, {}).setdefault(period, 0.0)
            station_period_flows[station_id][period] += flow
    hourly_by_group: list[dict[str, object]] = []
    for group in sorted(hourly):
        by_hour: dict[int, list[float]] = {}
        for row in hourly[group]:
            by_hour.setdefault(int(row["local_hour"]), []).append(float(row["share"]))
        for hour in sorted(by_hour):
            hourly_by_group.append(
                {
                    "road_group": group,
                    "local_hour": hour,
                    "truck_share": float(np.mean(by_hour[hour])),
                }
            )

    night_rows: list[dict[str, float]] = []
    for station_id in sorted(station_night):
        factor = None
        if hourly_factors is not None:
            values = [
                float(row["mean_factor"])
                for row in hourly_factors.to_pylist()
                if int(row["count_point_id"]) == station_id
                and row["day_type"] == "school-term-weekday"
                and 1 <= int(row["local_hour"]) <= 3
                and row["mean_factor"] is not None
            ]
            if values:
                factor = float(np.mean(values))
        if factor is not None:
            flow = station_night_flow.get(station_id, 0.0)
            share = station_night[station_id] / flow if flow > 0 else None
            if share is not None:
                night_rows.append(
                    {
                        "night_factor": factor,
                        "night_truck_share": share,
                    }
                )
    if len(night_rows) >= 2:
        factors = np.asarray([row["night_factor"] for row in night_rows])
        shares = np.asarray([row["night_truck_share"] for row in night_rows])
        correlation = _spearman(factors, shares)
        night_n = len(night_rows)
    else:
        correlation = None
        night_n = len(night_rows)

    peak_vs_interpeak: list[dict[str, object]] = []
    for station_id in sorted(station_period_shares):
        values = station_period_shares[station_id]
        flows = station_period_flows[station_id]
        shares = {
            period: (
                values[period] / flows[period]
                if flows.get(period, 0.0) > 0
                else None
            )
            for period in ("AM peak", "PM peak", "interpeak")
        }
        peak_vs_interpeak.append(
            {
                "count_point_id": station_id,
                "truck_shares": shares,
            }
        )
    return {
        "truck_share_by_hour_road_group": hourly_by_group,
        "night_correlation": correlation,
        "night_correlation_n": night_n,
        "peak_vs_interpeak": peak_vs_interpeak,
    }


def transfer_peak_factor_tests(
    table: pa.Table,
    *,
    cv_folds: int = 5,
    stopping_percentage_points: float = 0.5,
) -> dict[str, object]:
    """Select on one road set, fit it fully, and predict the held-out road set."""
    rows = table.to_pylist()
    _merge_sparse_categorical_levels(rows)
    result: dict[str, object] = {}
    for period in sorted(set(str(row["period"]) for row in rows)):
        for day_type in sorted(set(str(row["day_type"]) for row in rows)):
            if day_type not in ("school-term-weekday", "school-holiday-weekday"):
                continue
            subset = [
                row
                for row in rows
                if str(row["period"]) == period
                and str(row["day_type"]) == day_type
            ]
            if not subset:
                continue
            fits: dict[str, object] = {}
            for key, source_name, target_name in (
                (
                    "A630_to_other",
                    "A630 ring road",
                    "other roads",
                ),
                (
                    "other_to_A630",
                    "other roads",
                    "A630 ring road",
                ),
            ):
                train = [
                    row
                    for row in subset
                    if (
                        row["road_group"] == "A630 ring road"
                        if source_name == "A630 ring road"
                        else row["road_group"] != "A630 ring road"
                    )
                ]
                test = [
                    row
                    for row in subset
                    if (
                        row["road_group"] != "A630 ring road"
                        if target_name == "other roads"
                        else row["road_group"] == "A630 ring road"
                    )
                ]
                if not train or not test:
                    continue
                train_sites = sorted(set(str(row["station_name"]) for row in train))
                if len(train_sites) < 2:
                    continue
                train_folds = {
                    site: index % min(cv_folds, len(train_sites))
                    for index, site in enumerate(train_sites)
                }
                folds = np.asarray(
                    [train_folds[str(row["station_name"])] for row in train]
                )
                target_train = np.asarray(
                    [float(row["factor"]) for row in train]
                )
                target_log = np.log(target_train)
                baseline_error = _relative_error(
                    target_train,
                    np.full(len(train), np.exp(np.mean(target_log))),
                )
                current_error = baseline_error
                selected: list[str] = []
                remaining = list(_PEAK_CANDIDATES)
                for _ in range(len(remaining)):
                    trials: list[tuple[float, str]] = []
                    for candidate in remaining:
                        predictions = np.full(len(train), np.nan)
                        for fold in range(min(cv_folds, len(train_sites))):
                            test_idx = np.flatnonzero(folds == fold)
                            train_idx = np.flatnonzero(folds != fold)
                            if not len(test_idx) or not len(train_idx):
                                continue
                            features = [*selected, candidate]
                            train_columns: list[np.ndarray] = [
                                np.ones(len(train_idx))
                            ]
                            test_columns: list[np.ndarray] = [
                                np.ones(len(test_idx))
                            ]
                            estimable = True
                            for feature in features:
                                if feature in ("road_class_group", "link_indicator"):
                                    train_values = _categorical_values(
                                        [train[int(i)][feature] for i in train_idx],
                                        feature,
                                    )
                                    test_values = _categorical_values(
                                        [train[int(i)][feature] for i in test_idx],
                                        feature,
                                    )
                                    levels = sorted(set(train_values.tolist()))
                                    if len(levels) < 2:
                                        estimable = False
                                        break
                                    for level in levels[1:]:
                                        train_columns.append(
                                            (train_values == level).astype(float)
                                        )
                                        test_columns.append(
                                            (test_values == level).astype(float)
                                        )
                                else:
                                    values = np.asarray(
                                        [row[feature] for row in train],
                                        dtype=np.float64,
                                    )
                                    train_col, test_col, _ = _numeric_matrix(
                                        values,
                                        train_idx,
                                        test_idx,
                                    )
                                    train_columns.append(train_col[:, 0])
                                    test_columns.append(test_col[:, 0])
                            if estimable:
                                coeff = np.linalg.lstsq(
                                    np.column_stack(train_columns),
                                    target_log[train_idx],
                                    rcond=None,
                                )[0]
                                predictions[test_idx] = np.exp(
                                    np.column_stack(test_columns) @ coeff
                                )
                        error = _relative_error(target_train, predictions)
                        if np.isfinite(error):
                            trials.append((error, candidate))
                    if not trials:
                        break
                    error, candidate = min(
                        trials,
                        key=lambda item: (
                            item[0],
                            _PEAK_CANDIDATES.index(item[1]),
                        ),
                    )
                    if current_error - error < stopping_percentage_points:
                        break
                    selected.append(candidate)
                    remaining.remove(candidate)
                    current_error = error

                train_columns = [np.ones(len(train))]
                test_columns = [np.ones(len(test))]
                for feature in selected:
                    if feature in ("road_class_group", "link_indicator"):
                        train_values = _categorical_values(
                            [row[feature] for row in train],
                            feature,
                        )
                        test_values = _categorical_values(
                            [row[feature] for row in test],
                            feature,
                        )
                        levels = sorted(set(train_values.tolist()))
                        for level in levels[1:]:
                            train_columns.append(
                                (train_values == level).astype(float)
                            )
                            test_columns.append(
                                (test_values == level).astype(float)
                            )
                    else:
                        values = np.asarray(
                            [row[feature] for row in train],
                            dtype=np.float64,
                        )
                        full_values = np.asarray(
                            [row[feature] for row in train + test],
                            dtype=np.float64,
                        )
                        train_col, test_col, _ = _numeric_matrix(
                            full_values,
                            np.arange(len(train)),
                            np.arange(len(train), len(train) + len(test)),
                        )
                        train_columns.append(train_col[:, 0])
                        test_columns.append(test_col[:, 0])
                coeff = np.linalg.lstsq(
                    np.column_stack(train_columns),
                    target_log,
                    rcond=None,
                )[0]
                target_values = np.asarray(
                    [float(row["factor"]) for row in test]
                )
                model_predictions = np.exp(
                    np.column_stack(test_columns) @ coeff
                )
                baseline_predictions = np.full(
                    len(test),
                    np.exp(np.mean(target_log)),
                )
                fits[key] = {
                    "selected_features": selected,
                    "heldout_error_percent": _relative_error(
                        target_values,
                        model_predictions,
                    ),
                    "baseline_error_percent": _relative_error(
                        target_values,
                        baseline_predictions,
                    ),
                }
            result[f"{period}|{day_type}"] = fits
    return result


def compute_sensitivity(
    con: duckdb.DuckDBPyConnection,
    measures: pa.Table | Path,
    calendar: pa.Table,
    *,
    station_ids: Sequence[int],
    references_b: dict[int, float],
    references_a: dict[int, float],
    output: Path | None = None,
) -> pa.Table:
    """Compare D-exclusion and reference-(a) variants at 08:00 and 17:00."""
    rows: list[dict[str, object]] = []
    for station_id in station_ids:
        for hour in (8, 17):
            base_table = compute_peak_factors(
                con,
                measures,
                calendar,
                station_ids=[station_id],
                references={station_id: references_b.get(station_id, 0.0)},
                minimum_distinct_days=1,
                minimum_intervals_per_hour=1,
            )
            base = next(
                (
                    row
                    for row in base_table.to_pylist()
                    if row["day_type"] == "school-term-weekday"
                    and row["local_hour"] == hour
                ),
                {},
            )
            no_d_table = compute_peak_factors(
                con,
                measures,
                calendar,
                station_ids=[station_id],
                references={station_id: references_b.get(station_id, 0.0)},
                minimum_distinct_days=1,
                minimum_intervals_per_hour=1,
                exclude_confidence_d=True,
            )
            no_d = next(
                (
                    row
                    for row in no_d_table.to_pylist()
                    if row["day_type"] == "school-term-weekday"
                    and row["local_hour"] == hour
                ),
                {},
            )
            ref_a_table = compute_peak_factors(
                con,
                measures,
                calendar,
                station_ids=[station_id],
                references={station_id: references_a.get(station_id, 0.0)},
                minimum_distinct_days=1,
                minimum_intervals_per_hour=1,
            )
            ref_a = next(
                (
                    row
                    for row in ref_a_table.to_pylist()
                    if row["day_type"] == "school-term-weekday"
                    and row["local_hour"] == hour
                ),
                {},
            )
            base_factor = base.get("mean_factor")
            no_d_factor = no_d.get("mean_factor")
            ref_a_factor = ref_a.get("mean_factor")
            rows.append(
                {
                    "count_point_id": station_id,
                    "local_hour": hour,
                    "base_factor": base_factor,
                    "without_d_factor": no_d_factor,
                    "without_d_difference": (
                        None
                        if base_factor is None or no_d_factor is None
                        else no_d_factor - base_factor
                    ),
                    "reference_a_factor": ref_a_factor,
                    "reference_a_difference": (
                        None
                        if base_factor is None or ref_a_factor is None
                        else ref_a_factor - base_factor
                    ),
                }
            )
    table = pa.Table.from_pylist(rows)
    if output is not None:
        output.parent.mkdir(parents=True, exist_ok=True)
        pq.write_table(table, output)
    return table


def write_peak_factor_report(
    con: duckdb.DuckDBPyConnection,
    *,
    stations: pa.Table,
    matches: pa.Table,
    references: pa.Table,
    factors: pa.Table,
    excluded: pa.Table,
    sensitivity: pa.Table,
    first: date,
    last: date,
    output: Path,
    figure: Path,
    calendar: pa.Table | None = None,
) -> Path:
    """Write aggregate-only P2 report and optional PNG figure."""
    con.register("avatar_stations", stations)
    con.register("avatar_matches", matches)
    con.register("avatar_references", references)
    con.register("avatar_factors", factors)
    kept_count = references.num_rows
    excluded_count = excluded.num_rows

    lines = [
        "# AVATAR station peak factors (Gironde pilot)",
        "",
        f"Generated by `python -m mobgrid.osm.avatar_factors all`; period "
        f"{first.isoformat()} to {last.isoformat()}, Europe/Paris.",
        "Aggregates only: station-by-station Parquet files remain under "
        "`data/interim/avatar`; no six-minute records are written to this report.",
        "",
        "## Stations kept and left out",
        "",
        f"- Kept: {kept_count:,}",
        f"- Left out: {excluded_count:,}",
        "",
    ]
    excluded_rows = excluded.to_pylist()
    reason_counts: dict[str, int] = {}
    for row in excluded_rows:
        reason = str(row["exclusion_reason"])
        reason_counts[reason] = reason_counts.get(reason, 0) + 1
    if reason_counts:
        lines.append("| Reason | Stations |")
        lines.append("| --- | ---: |")
        for reason in sorted(reason_counts):
            lines.append(f"| {reason} | {reason_counts[reason]:,} |")
        lines.append("")
    if calendar is not None:
        counts: dict[str, int] = {}
        for row in calendar.to_pylist():
            day_type = str(row["day_type"])
            counts[day_type] = counts.get(day_type, 0) + 1
        lines += ["## Calendar day counts", "", "| Day type | Days |", "| --- | ---: |"]
        for day_type in DAY_TYPES:
            lines.append(f"| {day_type} | {counts.get(day_type, 0):,} |")
        lines.append("")
    lines += [
        "## References",
        "",
        "Reference (a) is the median usable night speed, (b) the median usable "
        "school-term weekday 10:00–16:00 speed, and (c) the matched edge "
        "cruising speed.",
        "",
        "| Road / edge class | a/b median | b/c median |",
        "| --- | ---: | ---: |",
    ]
    reference_rows = references.to_pylist()
    station_rows = {row["count_point_id"]: row for row in stations.to_pylist()}
    match_rows = {row["count_point_id"]: row for row in matches.to_pylist()}
    reference_groups: dict[str, list[tuple[float, float]]] = {}
    for row in reference_rows:
        station = station_rows.get(row["count_point_id"], {})
        match = match_rows.get(row["count_point_id"], {})
        a = row.get("reference_a_kmh")
        b = row.get("reference_b_kmh")
        c = row.get("reference_c_kmh")
        road = str(station.get("op_road_name") or "-")
        highway = str(match.get("highway") or "-")
        group = road if road != "-" else highway
        pair = (
            float(a / b) if a is not None and b not in (None, 0) else None,
            float(b / c) if b is not None and c not in (None, 0) else None,
        )
        if pair != (None, None):
            reference_groups.setdefault(group, []).append(pair)
    for group in sorted(reference_groups):
        pairs = reference_groups[group]
        ab = [pair[0] for pair in pairs if pair[0] is not None]
        bc = [pair[1] for pair in pairs if pair[1] is not None]
        ab.sort()
        bc.sort()
        ab_text = "-" if not ab else f"{ab[len(ab) // 2]:.3f}"
        bc_text = "-" if not bc else f"{bc[len(bc) // 2]:.3f}"
        lines.append(f"| {group} | {ab_text} | {bc_text} |")
    lines += [
        "",
        "## Weekday factors",
        "",
        "Station-hour factors use inverse-speed interval means and daily "
        "median/P15/P85 distributions; cells with fewer than the configured "
        "day and interval minima are empty.",
        "",
        "| Road group | Day type | Hour | Stations "
        "| Median across stations | P25 | P75 |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    station_rows = {row["count_point_id"]: row for row in stations.to_pylist()}
    match_rows = {row["count_point_id"]: row for row in matches.to_pylist()}

    def road_group(station_id: int) -> str:
        road = str(station_rows.get(station_id, {}).get("op_road_name") or "")
        highway = str(match_rows.get(station_id, {}).get("highway") or "")
        if road == "A630":
            return "A630 ring road"
        if highway == "motorway":
            return "other motorways"
        if road == "N230":
            return "N230"
        if road == "N89":
            return "other trunk roads"
        return "other roads"

    for day_type in ("school-term-weekday", "school-holiday-weekday"):
        for group in ("A630 ring road", "other motorways", "N230", "other trunk roads"):
            for hour in range(24):
                values = [
                    float(row["mean_factor"])
                    for row in factors.to_pylist()
                    if row["day_type"] == day_type
                    and row["local_hour"] == hour
                    and row["mean_factor"] is not None
                    and road_group(row["count_point_id"]) == group
                ]
                if values:
                    values.sort()
                    median = values[len(values) // 2]
                    p25 = values[len(values) // 4]
                    p75 = values[(3 * len(values)) // 4]
                    station_count = len(
                        {
                            row["count_point_id"]
                            for row in factors.to_pylist()
                            if row["day_type"] == day_type
                            and row["local_hour"] == hour
                            and row["mean_factor"] is not None
                            and road_group(row["count_point_id"]) == group
                        }
                    )
                    lines.append(
                        f"| {group} | {day_type} | {hour:02d}:00 "
                        f"| {station_count} | {median:.3f} "
                        f"| {p25:.3f} | {p75:.3f} |"
                    )
    lines += [
        "",
        "## 10 station-hours with the highest school-term factor",
        "",
    ]
    top_rows = sorted(
        (
            row
            for row in factors.to_pylist()
            if row["day_type"] == "school-term-weekday"
            and row["mean_factor"] is not None
        ),
        key=lambda row: float(row["mean_factor"]),
        reverse=True,
    )[:10]
    if top_rows:
        lines += [
            "| Station | Hour | Mean factor | Daily median | P15 | P85 "
            "| Days | Intervals |",
            "| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
        ]
        station_names = {row["count_point_id"]: row for row in stations.to_pylist()}
        for row in top_rows:
            station = station_names.get(row["count_point_id"], {})
            lines.append(
                f"| {station.get('count_point_name', row['count_point_id'])} "
                f"| {row['local_hour']:02d}:00 "
                f"| {row['mean_factor']:.3f} "
                f"| {row['daily_median_factor']:.3f} "
                f"| {row['p15_factor']:.3f} "
                f"| {row['p85_factor']:.3f} "
                f"| {row['distinct_days']} "
                f"| {row['interval_count']} |"
            )
    lines += [
        "",
        "## Sensitivity",
        "",
        "08:00 and 17:00 differences are summarized by road and hour.",
        "",
    ]
    sensitivity_rows = sensitivity.to_pylist()
    if sensitivity_rows:
        lines += [
            "| Road | Hour | Sensitivity | Median difference "
            "| P90 absolute difference | Count above 0.2 |",
            "| --- | ---: | --- | ---: | ---: | ---: |",
        ]
        lines.extend(
            summarize_sensitivity(sensitivity, stations=stations, matches=matches)
        )
    try:
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt

        factor_rows = [
            row
            for row in factors.to_pylist()
            if row["day_type"] == "school-term-weekday"
            and row["mean_factor"] is not None
        ]
        road = matches
        road_by_id = {row["count_point_id"]: row for row in road.to_pylist()}
        station_by_id = {row["count_point_id"]: row for row in stations.to_pylist()}
        groups = (
            ("A630", "A630"),
            ("other motorways", "other_motorways"),
            ("N230", "N230"),
            ("other trunk roads", "other_trunk"),
        )
        figure.parent.mkdir(parents=True, exist_ok=True)
        fig, ax = plt.subplots(figsize=(8, 4.5))
        for label, group in groups:
            by_hour: dict[int, list[float]] = {hour: [] for hour in range(24)}
            for row in factor_rows:
                sid = row["count_point_id"]
                road_name = str(station_by_id.get(sid, {}).get("op_road_name") or "")
                highway = str(road_by_id.get(sid, {}).get("highway") or "")
                belongs = (
                    road_name == "A630"
                    if group == "A630"
                    else highway == "motorway" and road_name != "A630"
                    if group == "other_motorways"
                    else road_name == "N230"
                    if group == "N230"
                    else road_name == "N89"
                )
                if belongs:
                    by_hour[row["local_hour"]].append(float(row["mean_factor"]))
            ys = []
            xs = []
            for hour in range(24):
                values = by_hour[hour]
                if values:
                    values.sort()
                    ys.append(values[len(values) // 2])
                    xs.append(hour)
            ax.plot(xs, ys, marker="o", label=label)
        ax.set_xlabel("Local hour")
        ax.set_ylabel("Mean peak factor")
        ax.legend()
        fig.tight_layout()
        fig.savefig(figure, dpi=150)
        plt.close(fig)
        lines += [f"Figure: [{figure.name}]({figure.name})", ""]
    except ImportError:
        logger.warning("matplotlib not installed; no peak-factor PNG written")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text("\n".join(lines), encoding="utf-8")
    return output


def write_peak_model_report(
    *,
    period_factors: pa.Table,
    candidate_features: pa.Table,
    fit: dict[str, object],
    transfer: dict[str, object],
    vehicle_mix: dict[str, object],
    output: Path,
) -> Path:
    """Write aggregate P3 peak-factor model report (section 12)."""
    lines = [
        "# AVATAR peak-factor model (Gironde pilot)",
        "",
        "Generated by `python -m mobgrid.osm.avatar_factors model`.",
        "Aggregates only; station-period factors and the JSON model remain under "
        "`data/interim/avatar`.",
        "",
        "## Period factors",
        "",
        "| Road group | Day type | Period | Stations | Median factor |",
        "| --- | --- | --- | ---: | ---: |",
    ]
    for row in candidate_features.to_pylist():
        pass
    rows = candidate_features.to_pylist()
    groups: dict[tuple[str, str, str], list[dict[str, object]]] = {}
    for row in rows:
        key = (
            str(row["road_group"]),
            str(row["day_type"]),
            str(row["period"]),
        )
        groups.setdefault(key, []).append(row)
    for (road, day_type, period), group_rows in sorted(groups.items()):
        values = sorted(float(row["factor"]) for row in group_rows)
        median = values[len(values) // 2]
        station_count = len({int(row["count_point_id"]) for row in group_rows})
        lines.append(
            f"| {road} | {day_type} | {period} | {station_count} "
            f"| {median:.3f} |"
        )
    lines += [
        "",
        "## Inbound feature distribution",
        "",
        "| Road group | Destination | Median inbound | Mean inbound |",
        "| --- | --- | ---: | ---: |",
    ]
    inbound_groups: dict[tuple[str, str], list[float]] = {}
    for row in rows:
        inbound_groups.setdefault(
            (str(row["road_group"]), str(row.get("op_destination") or "")),
            [],
        ).append(float(row["inbound"]))
    for (road, destination), values in sorted(inbound_groups.items()):
        ordered = sorted(values)
        median = ordered[len(ordered) // 2]
        lines.append(
            f"| {road} | {destination} | {median:.6f} "
            f"| {float(np.mean(ordered)):.6f} |"
        )
    radial_failures: set[int] = set()
    radial_checked: set[int] = set()
    for row in rows:
        road = str(row.get("op_road_name") or "")
        destination = str(row.get("op_destination") or "")
        if road not in {"A62", "A63", "N230", "A631"} or not destination:
            continue
        station_id = int(row["count_point_id"])
        inbound = float(row["inbound"])
        radial_checked.add(station_id)
        toward_bordeaux = "bordeaux" in destination.lower()
        failed = inbound <= 0.0 if toward_bordeaux else inbound >= 0.0
        if failed:
            radial_failures.add(station_id)
    lines += [
        "",
        "## Radial-road inbound destination check",
        "",
        f"- Checked stations: {len(radial_checked)}",
        f"- Stations failing the Bordeaux/opposite-direction sign check: "
        f"{len(radial_failures)}",
    ]
    lines += [
        "",
        "## Level merges",
        "",
    ]
    merges = fit.get("level_merges", {})
    if merges:
        lines.append("| Feature | Sparse level | Merged into |")
        lines.append("| --- | --- | --- |")
        for feature, feature_merges in sorted(merges.items()):
            for sparse, target in sorted(feature_merges.items()):
                lines.append(f"| {feature} | {sparse} | {target} |")
    else:
        lines.append("- No categorical levels needed merging.")
    lines += [
        "",
        "## Forward selection",
        "",
        "| Model | Step | Selected | Held-out error |",
        "| --- | ---: | --- | ---: |",
    ]
    for key, model in sorted(fit["models"].items()):
        for step in model["selection_steps"]:
            if step.get("selected"):
                lines.append(
                    f"| {key} | {step['step']} | {step['selected']} "
                    f"| {step['heldout_error_percent']:.3f}% |"
                )
    lines += [
        "",
        "## Coefficients",
        "",
        "| Model | Term | Level | Baseline | Standardised coefficient | "
        "Own-unit coefficient | Training mean | Training SD | exp(intercept) |",
        "| --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for key, model in sorted(fit["models"].items()):
        for term in model["coefficient_table"]:
            mean = term["training_mean"]
            std = term["training_std"]
            own = term["own_unit_coefficient"]
            lines.append(
                f"| {key} | {term['term']} "
                f"| {term['level'] if term.get('level') is not None else 'n/a'} "
                f"| {term['baseline'] if term.get('baseline') is not None else 'n/a'} "
                f"| {term['standardised_coefficient']:.6f} "
                f"| {('n/a' if own is None else f'{float(own):.6f}')} "
                f"| {('n/a' if mean is None else f'{float(mean):.6f}')} "
                f"| {('n/a' if std is None else f'{float(std):.6f}')} "
                f"| {model['exp_intercept']:.6f} |"
            )
    lines += ["", "## Inbound coefficient signs", ""]
    for key, model in sorted(fit["models"].items()):
        inbound = next(
            (
                term
                for term in model["coefficient_table"]
                if term["term"] == "inbound"
            ),
            None,
        )
        if inbound is None:
            lines.append(f"- {key}: inbound not selected")
        else:
            lines.append(
                f"- {key}: inbound standardised coefficient "
                f"{inbound['standardised_coefficient']:.6f}"
            )
    lines += [
        "",
        "## Held-out errors",
        "",
        "| Model | Intercept baseline | Road-group baseline | Selected model |",
        "| --- | ---: | ---: | ---: |",
    ]
    intercept = {
        f"{row['period']}|{row['day_type']}": row["error_percent"]
        for row in fit["baselines"]["intercept_only"]
    }
    road_baseline = {
        f"{row['period']}|{row['day_type']}": row["error_percent"]
        for row in fit["baselines"]["road_group_mean"]
    }
    for key, model in sorted(fit["models"].items()):
        lines.append(
            f"| {key} | {intercept.get(key, float('nan')):.3f}% "
            f"| {road_baseline.get(key, float('nan')):.3f}% "
            f"| {model['heldout_error_percent']:.3f}% |"
        )
    lines += [
        "",
        "## Transfer tests",
        "",
        "| Model | A630 to other roads | Other roads to A630 |",
        "| --- | ---: | ---: |",
    ]
    for key, values in sorted(transfer.items()):
        a630 = values.get("A630_to_other", {})
        other = values.get("other_to_A630", {})
        a630_error = a630.get("heldout_error_percent", float("nan"))
        a630_baseline = a630.get("baseline_error_percent", float("nan"))
        a630_features = ", ".join(
            a630.get("selected_features", [])
        ) or "none"
        other_error = other.get("heldout_error_percent", float("nan"))
        other_baseline = other.get("baseline_error_percent", float("nan"))
        other_features = ", ".join(
            other.get("selected_features", [])
        ) or "none"
        lines.append(
            f"| {key} | "
            f"{a630_error:.3f}% "
            f"(baseline {a630_baseline:.3f}%; {a630_features}) | "
            f"{other_error:.3f}% "
            f"(baseline {other_baseline:.3f}%; {other_features}) |"
        )
    lines += [
        "",
        "## Residuals by road",
        "",
        "| Road group | Median absolute relative residual |",
        "| --- | ---: |",
    ]
    residual_groups: dict[str, list[float]] = {}
    largest: list[dict[str, object]] = []
    for key, model in sorted(fit["models"].items()):
        period, day_type = key.split("|", 1)
        subset = [
            row
            for row in rows
            if str(row["period"]) == period
            and str(row["day_type"]) == day_type
        ]
        predictions = model["out_of_fold_predictions"]
        for row, prediction in zip(subset, predictions, strict=True):
            if prediction is None:
                continue
            residual = abs(float(row["factor"]) - float(prediction)) / float(
                row["factor"]
            )
            residual_groups.setdefault(str(row["road_group"]), []).append(residual)
            largest.append(
                {
                    "station_name": str(row["station_name"]),
                    "road": str(row["road_group"]),
                    "destination": str(row.get("op_destination") or ""),
                    "period": str(row["period"]),
                    "observed": float(row["factor"]),
                    "predicted": float(prediction),
                    "residual": residual,
                }
            )
    for road, residuals in sorted(residual_groups.items()):
        values = sorted(residuals)
        lines.append(
            f"| {road} | {values[len(values) // 2] * 100:.3f}% |"
        )
    lines += [
        "",
        "## Largest station residuals",
        "",
        "| Station | Road | Destination | Period | Observed | Predicted | "
        "Relative residual |",
        "| --- | --- | --- | --- | ---: | ---: | ---: |",
    ]
    for row in sorted(largest, key=lambda item: float(item["residual"]), reverse=True)[
        :10
    ]:
        lines.append(
            f"| {row['station_name']} | {row['road']} | {row['destination']} "
            f"| {row['period']} | {row['observed']:.3f} "
            f"| {row['predicted']:.3f} | {row['residual'] * 100:.3f}% |"
        )
    lines += [
        "",
        "## Vehicle mix",
        "",
        "| Road group | Hour | Truck share |",
        "| --- | ---: | ---: |",
    ]
    for row in vehicle_mix["truck_share_by_hour_road_group"]:
        lines.append(
            f"| {row['road_group']} | {row['local_hour']:02d}:00 "
            f"| {row['truck_share']:.3f} |"
        )
    lines += [
        "",
        "## Peak and night truck shares",
        "",
        f"- Night factor vs night truck-share Spearman correlation: "
        f"{vehicle_mix['night_correlation']:.3f}"
        if vehicle_mix["night_correlation"] is not None
        else "- Night factor vs night truck-share Spearman correlation: n/a",
        f"- n: {vehicle_mix['night_correlation_n']}",
        "",
    ]
    peak_rows = vehicle_mix["peak_vs_interpeak"]
    for period in ("AM peak", "PM peak", "interpeak"):
        shares = [
            float(row["truck_shares"][period])
            for row in peak_rows
            if row["truck_shares"].get(period) is not None
        ]
        if shares:
            ordered = sorted(shares)
            median = ordered[len(ordered) // 2]
            lines.append(
                f"- {period} median truck share: {median:.3f} (n={len(shares)})"
            )
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text("\n".join(lines), encoding="utf-8")
    return output


def _read_pilot_boundary(connection: duckdb.DuckDBPyConnection, path: Path):
    """Read the single Gironde 50 km-halo boundary polygon."""
    rows = connection.execute(
        "SELECT geometry_wkb FROM read_parquet(?)",
        [str(path)],
    ).fetchall()
    if len(rows) != 1:
        raise ValueError("pilot boundary must contain exactly one polygon")
    return shapely.from_wkb(bytes(rows[0][0]))


def _read_application_inputs(
    con: duckdb.DuckDBPyConnection,
    *,
    edges_path: Path,
    edge_features_path: Path,
) -> tuple[pa.Table, pa.Table]:
    """Read only national-class car edges and the fields needed to score them."""
    placeholders = ", ".join("?" for _ in _NATIONAL_PEAK_HIGHWAYS)
    rows = con.execute(
        f"""
        SELECT e.edge_key, e.mode, e.highway, e.length_m, e.geometry_wkb,
               f.road_class, f.link_indicator, f.lanes_value, f.lanes_missing,
               f.intersection_spacing_m, f.intersection_density_400m,
               f.activity_density_400m_log, f.activity_density_4km_log
        FROM read_parquet(?) e
        JOIN read_parquet(?) f USING (edge_key)
        WHERE e.mode = 'car'
          AND e.highway IN ({placeholders})
        """,
        [str(edges_path), str(edge_features_path), *_NATIONAL_PEAK_HIGHWAYS],
    ).to_arrow_table()
    return (
        rows.select(_APPLY_EDGE_COLUMNS),
        rows.select(_APPLY_FEATURE_COLUMNS),
    )


def _read_station_candidate_inputs(
    con: duckdb.DuckDBPyConnection,
    *,
    edges_path: Path,
    edge_features_path: Path,
    matches_path: Path,
) -> tuple[pa.Table, pa.Table]:
    """Read matched station edges needed for OOF and radial report checks."""
    rows = con.execute(
        """
        WITH station_edges AS (
            SELECT DISTINCT edge_key
            FROM read_parquet(?)
            WHERE edge_key IS NOT NULL
        )
        SELECT e.edge_key, e.mode, e.highway, e.length_m, e.geometry_wkb,
               f.road_class, f.link_indicator, f.lanes_value, f.lanes_missing,
               f.intersection_spacing_m, f.intersection_density_400m,
               f.activity_density_400m_log, f.activity_density_4km_log
        FROM read_parquet(?) e
        JOIN read_parquet(?) f USING (edge_key)
        JOIN station_edges s USING (edge_key)
        WHERE e.mode = 'car'
        """,
        [str(matches_path), str(edges_path), str(edge_features_path)],
    ).to_arrow_table()
    return (
        rows.select(_APPLY_EDGE_COLUMNS),
        rows.select(_APPLY_FEATURE_COLUMNS),
    )


def _validate_apply_smearing(
    peak_model: dict[str, object], *, enabled: bool
) -> None:
    """Validate OOF smearing factors before applying peak costs (section 12)."""
    if not enabled:
        return
    models = peak_model.get("models")
    if not isinstance(models, dict):
        raise ValueError("peak model has no fitted models")
    for day_type in _APPLIED_DAY_TYPES:
        for period in _APPLIED_PERIODS:
            key = f"{period}|{day_type}"
            model = models.get(key)
            factor = (
                model.get("duan_smearing_factor")
                if isinstance(model, dict)
                else None
            )
            if (
                not isinstance(factor, (float, int))
                or not math.isfinite(factor)
                or factor <= 0
            ):
                raise ValueError(
                    f"peak model {key} lacks a valid Duan smearing factor; "
                    "run python -m mobgrid.osm.avatar_factors model --force "
                    "before applying"
                )


def build_applied_peak_factors(
    *,
    edges: pa.Table,
    edge_features: pa.Table,
    activity_cells: pa.Table,
    peak_model: dict[str, object],
    network,
    cfg: PeakFactorsConfig,
    boundary,
    periods: Sequence[tuple[str, str]] | None = None,
    inbound_values: np.ndarray | None = None,
) -> tuple[pa.Table, dict[str, int | float]]:
    """Build edge-period factors for selected directed national-class edges."""
    if inbound_values is not None and (
        len(inbound_values) != len(edges) or not np.isfinite(inbound_values).all()
    ):
        raise ValueError("invalid indexed inbound features")
    activity_arrays = (
        _prepare_activity_arrays(
            activity_cells, network.radar_speeds.fit.activity_grid_cell_m
        )
        if inbound_values is None else None
    )
    models = peak_model["models"]
    if not isinstance(models, dict):
        raise ValueError("peak model has no fitted models")
    all_periods = {
        (period, day_type)
        for period in _APPLIED_PERIODS
        for day_type in _APPLIED_DAY_TYPES
    }
    selected_periods = list(periods) if periods is not None else sorted(all_periods)
    if (
        not selected_periods
        or len(selected_periods) != len(set(selected_periods))
        or not set(selected_periods).issubset(all_periods)
    ):
        raise ValueError("invalid or duplicate applied peak periods")
    rows: list[dict[str, object]] = []
    halo_edges = 0
    halo_length_m = 0.0
    edge_rows = edges.to_pylist()
    feature_rows = edge_features.to_pylist()
    geometries = shapely.from_wkb(
        [
            bytes(row["geometry_wkb"])
            if isinstance(row.get("geometry_wkb"), (bytes, bytearray, memoryview))
            else row.get("geometry_wkb")
            for row in edge_rows
        ],
        on_invalid="ignore",
    )
    midpoints = shapely.line_interpolate_point(
        geometries,
        0.5,
        normalized=True,
    )
    halo_mask = np.zeros(len(edge_rows), dtype=bool)
    if boundary is not None:
        shapely.prepare(boundary)
        has_midpoint = ~shapely.is_missing(midpoints)
        halo_mask[has_midpoint] = ~np.asarray(
            shapely.intersects(boundary, midpoints[has_midpoint]),
            dtype=bool,
        )
    halo_lengths = np.asarray(
        [float(row.get("length_m") or 0.0) for row in edge_rows],
        dtype=np.float64,
    )
    halo_edges = int(np.count_nonzero(halo_mask))
    halo_length_m = float(np.sum(halo_lengths[halo_mask], dtype=np.float64))
    feature_by_key = {
        str(row["edge_key"]): row
        for row in feature_rows
        if row.get("edge_key") is not None
    }
    for edge_index, edge in enumerate(edge_rows):
        if edge.get("mode") != "car":
            continue
        edge_key = str(edge["edge_key"])
        highway = str(edge.get("highway") or "")
        feature = feature_by_key.get(edge_key)
        if feature is None:
            continue
        density_log = float(feature.get("activity_density_4km_log") or 0.0)
        model_features = {
            "road_class_group": _road_class_group(feature.get("road_class")),
            "link_indicator": float(feature.get("link_indicator") or 0.0),
            "lanes_value": feature.get("lanes_value"),
            "lanes_missing": (
                float(feature.get("lanes_missing"))
                if feature.get("lanes_missing") is not None
                else None
            ),
            "intersection_spacing_m": feature.get("intersection_spacing_m"),
            "intersection_density_400m": feature.get(
                "intersection_density_400m"
            ),
            "activity_density_400m_log": feature.get(
                "activity_density_400m_log"
            ),
            "activity_density_4km_log": density_log,
        }
        geometry_wkb = edge.get("geometry_wkb")
        inbound = (
            float(inbound_values[edge_index]) if inbound_values is not None else 0.0
        )
        if (
            activity_arrays is not None
            and geometry_wkb is not None
            and not shapely.is_missing(midpoints[edge_index])
        ):
            try:
                line = geometries[edge_index]
                midpoint = midpoints[edge_index]
                local_bearing = bearing_at(
                    line,
                    midpoint,
                    network.avatar.bearing_half_window_m,
                )
                inbound = _inbound_feature_arrays(
                    station_x_m=float(shapely.get_x(midpoint)),
                    station_y_m=float(shapely.get_y(midpoint)),
                    bearing_deg=float(local_bearing),
                    xs=activity_arrays[0],
                    ys=activity_arrays[1],
                    activities=activity_arrays[2],
                    radius_m=network.radar_speeds.fit.activity_density_radii_m[1],
                )
            except (TypeError, ValueError):
                inbound = 0.0
        model_features["inbound"] = inbound
        for period, day_type in selected_periods:
            model = models.get(f"{period}|{day_type}")
            smearing_factor = 1.0
            if cfg.apply_duan_smearing:
                if not isinstance(model, dict) or "duan_smearing_factor" not in model:
                    raise ValueError(
                        "peak model lacks a Duan smearing factor; refit it"
                    )
                smearing_factor = float(model["duan_smearing_factor"])
            values = edge_peak_factor(
                highway=highway,
                model=model if isinstance(model, dict) else None,
                features=model_features,
                density_log=density_log,
                density_min_log=cfg.density_taper_min_log,
                density_p05_log=cfg.density_taper_p05_log,
                smearing_factor=smearing_factor,
            )
            rows.append(
                {
                    "edge_key": edge_key,
                    "day_type": day_type,
                    "period": period,
                    "F_model": values["F_model"],
                    "w": values["w"],
                    "F": values["F"],
                }
            )
    table = pa.Table.from_pylist(
        rows,
        schema=pa.schema(
            [
                ("edge_key", pa.string()),
                ("day_type", pa.string()),
                ("period", pa.string()),
                ("F_model", pa.float64()),
                ("w", pa.float64()),
                ("F", pa.float64()),
            ]
        ),
    )
    summary: dict[str, int | float] = {
        "halo_edge_count": halo_edges,
        "halo_length_m": halo_length_m,
    }
    return table, summary


def write_period_car_costs(
    *,
    con: duckdb.DuckDBPyConnection,
    car_costs: Path,
    factors: pa.Table | Path,
    output_directory: Path,
    periods: Sequence[tuple[str, str]] | None = None,
) -> list[Path]:
    """Write selected period-factor copies of the free-flow car costs (section 12)."""
    factor_directory = output_directory
    factor_directory.mkdir(parents=True, exist_ok=True)
    all_periods = [
        (period, day_type)
        for period in _APPLIED_PERIODS
        for day_type in _APPLIED_DAY_TYPES
    ]
    selected = list(periods) if periods is not None else all_periods
    if not selected or len(selected) != len(set(selected)) or any(
        pair not in all_periods for pair in selected
    ):
        raise ValueError("invalid or duplicate peak cost periods")
    factor_data = (
        pads.dataset(factors, format="parquet")
        if isinstance(factors, Path) else factors
    )
    con.register("_avatar_peak_factors", factor_data)
    outputs: list[Path] = []
    source = str(car_costs.resolve()).replace("\\", "/").replace("'", "''")
    try:
        for period, day_type in selected:
            period_slug = {
                "AM peak": "am",
                "PM peak": "pm",
                "interpeak": "interpeak",
            }[period]
            output = factor_directory / (
                f"car_costs_{period_slug}_{day_type}.parquet"
            )
            temporary = output.with_name(output.stem + ".tmp.parquet")
            temporary_sql = str(temporary.resolve()).replace("\\", "/").replace(
                "'", "''"
            )
            try:
                con.execute(
                    f"""
                    COPY (
                        SELECT c.edge_key,
                               CAST(c.time_s * coalesce(f.F, 1.0) AS DOUBLE) AS time_s,
                               c.is_urban,
                               c.road_class,
                               c.speed_limit_bucket
                        FROM read_parquet('{source}') c
                        LEFT JOIN _avatar_peak_factors f
                          ON c.edge_key = f.edge_key
                         AND f.period = '{period}'
                         AND f.day_type = '{day_type}'
                    ) TO '{temporary_sql}' (FORMAT PARQUET)
                    """,
                )
                replace_with_retry(temporary, output)
            finally:
                temporary.unlink(missing_ok=True)
            outputs.append(output)
    finally:
        con.unregister("_avatar_peak_factors")
    return outputs


def main(argv: list[str] | None = None) -> int:
    """Run AVATAR P2 calendar, references, factors and report."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "step",
        choices=(
            "calendar",
            "references",
            "factors",
            "sensitivity",
            "report",
            "model",
            "apply",
            "all",
        ),
    )
    parser.add_argument(
        "--network-config", type=Path, default=Path("config/network.yaml")
    )
    parser.add_argument(
        "--energy-config", type=Path, default=Path("config/energy.yaml")
    )
    parser.add_argument("--pilot-config", type=Path, default=Path("config/pilot.yaml"))
    parser.add_argument(
        "--force",
        action="store_true",
        help="rerun the selected avatar_factors step regardless of checkpoints",
    )
    args = parser.parse_args(argv)
    network = load_network_config(args.network_config)
    cfg = network.avatar
    if cfg is None or cfg.peak_factors is None:
        raise ValueError("config/network.yaml has no avatar.peak_factors section")
    root = args.pilot_config.resolve().parent.parent
    output_dir = root / cfg.output_directory
    output_dir.mkdir(parents=True, exist_ok=True)
    measures_path = output_dir / MEASURES_FILE
    matches_path = output_dir / MATCHES_FILE
    stations_path = output_dir / STATIONS_FILE
    pfcfg = cfg.peak_factors
    calendar_path = output_dir / CALENDAR_FILE
    references_path = output_dir / REFERENCES_FILE
    factors_path = output_dir / PEAK_FACTORS_FILE
    sensitivity_path = output_dir / "peak_factor_sensitivity.parquet"
    report = root / pfcfg.report_path
    figure = root / pfcfg.figure_path
    peak_model_path = root / pfcfg.peak_model_path
    peak_model_report = root / pfcfg.peak_model_report_path
    log_dir = root / cfg.log_directory
    log_dir.mkdir(parents=True, exist_ok=True)
    handler = logging.FileHandler(
        log_dir / f"{date.today()}_avatar_peak_factors_{args.step}.log",
        encoding="utf-8",
    )
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    console = logging.StreamHandler()
    console.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
    logger.addHandler(handler)
    logger.addHandler(console)
    logger.setLevel(logging.INFO)

    def file_signature(path: Path) -> dict[str, object] | None:
        return _file_signature(path)

    def checkpoint_matches(
        name: str, signature: dict[str, object], output: Path
    ) -> bool:
        if args.force:
            return False
        return _checkpoint_signature_matches(
            output_dir / f".{name}.checkpoint.json",
            signature,
            output,
        )

    def save_checkpoint(name: str, signature: dict[str, object], output: Path) -> None:
        checkpoint = output_dir / f".{name}.checkpoint.json"
        checkpoint.write_text(
            json.dumps(
                {"signature": signature, "output": file_signature(output)},
                indent=2,
                sort_keys=True,
            )
            + "\n",
            encoding="utf-8",
        )

    def require_outputs(paths: Sequence[Path]) -> None:
        missing = [str(path) for path in paths if not path.is_file()]
        if missing:
            raise FileNotFoundError(
                "P2 requires previous outputs; missing: " + ", ".join(missing)
            )

    con = open_connection()
    con.execute("LOAD spatial")
    con.execute("SET threads=4")
    steps = (
        ("calendar", "references", "factors", "sensitivity", "report")
        if args.step == "all"
        else (args.step,)
    )
    try:
        for step in steps:
            started = time.perf_counter()
            if step == "calendar":
                cache_dir = root / pfcfg.calendar_cache_directory
                signature = {
                    "period": [
                        cfg.period_start.isoformat(),
                        cfg.period_end.isoformat(),
                    ],
                    "settings": pfcfg.model_dump(mode="json"),
                    "logic_sha256": _avatar_factors_logic_sha256(),
                }
                if checkpoint_matches("calendar", signature, calendar_path):
                    logger.info("calendar: checkpoint valid -> %s", calendar_path)
                else:
                    with httpx.Client(timeout=60.0) as client:
                        school, public = fetch_calendar(client, pfcfg, cache_dir)
                    calendar = build_calendar(
                        cfg.period_start,
                        cfg.period_end,
                        school_holidays=school,
                        public_holidays=public,
                    )
                    pq.write_table(calendar, calendar_path)
                    save_checkpoint("calendar", signature, calendar_path)
                    logger.info(
                        "calendar: %s school-holiday days, %s public-holiday days",
                        len(school),
                        len(public),
                    )
            elif step == "references":
                require_outputs(
                    [stations_path, matches_path, measures_path, calendar_path]
                )
                signature = {
                    "settings": pfcfg.model_dump(mode="json"),
                    "logic_sha256": _avatar_factors_logic_sha256(),
                    "stations": file_signature(stations_path),
                    "matches": file_signature(matches_path),
                    "measures": file_signature(measures_path),
                    "calendar": file_signature(calendar_path),
                }
                if checkpoint_matches("references", signature, references_path):
                    logger.info("references: checkpoint valid -> %s", references_path)
                else:
                    stations = pq.read_table(stations_path)
                    matches = pq.read_table(matches_path)
                    calendar = pq.read_table(calendar_path)
                    compute_station_references(
                        con,
                        measures=measures_path,
                        matches=matches,
                        stations=stations,
                        calendar=calendar,
                        output=references_path,
                        cfg=pfcfg,
                    )
                    save_checkpoint("references", signature, references_path)
            elif step == "factors":
                require_outputs([measures_path, calendar_path, references_path])
                signature = {
                    "settings": pfcfg.model_dump(mode="json"),
                    "logic_sha256": _avatar_factors_logic_sha256(),
                    "measures": file_signature(measures_path),
                    "calendar": file_signature(calendar_path),
                    "references": file_signature(references_path),
                }
                if checkpoint_matches("factors", signature, factors_path):
                    logger.info("factors: checkpoint valid -> %s", factors_path)
                else:
                    calendar = pq.read_table(calendar_path)
                    references = pq.read_table(references_path)
                    kept_ids = [row["count_point_id"] for row in references.to_pylist()]
                    refs_default = {
                        row["count_point_id"]: row["reference_kmh"]
                        for row in references.to_pylist()
                        if row["reference_kmh"] is not None
                    }
                    compute_peak_factors(
                        con,
                        measures_path,
                        calendar,
                        station_ids=kept_ids,
                        references=refs_default,
                        minimum_distinct_days=pfcfg.min_distinct_days,
                        minimum_intervals_per_hour=pfcfg.min_intervals_per_hour,
                        output=factors_path,
                    )
                    save_checkpoint("factors", signature, factors_path)
            elif step == "sensitivity":
                require_outputs([measures_path, calendar_path, references_path])
                signature = {
                    "settings": pfcfg.model_dump(mode="json"),
                    "logic_sha256": _avatar_factors_logic_sha256(),
                    "measures": file_signature(measures_path),
                    "calendar": file_signature(calendar_path),
                    "references": file_signature(references_path),
                }
                if checkpoint_matches("sensitivity", signature, sensitivity_path):
                    logger.info("sensitivity: checkpoint valid -> %s", sensitivity_path)
                else:
                    calendar = pq.read_table(calendar_path)
                    references = pq.read_table(references_path)
                    kept_ids = [row["count_point_id"] for row in references.to_pylist()]
                    refs_b = {
                        row["count_point_id"]: row["reference_b_kmh"]
                        for row in references.to_pylist()
                        if row["reference_b_kmh"] is not None
                    }
                    refs_a = {
                        row["count_point_id"]: row["reference_a_kmh"]
                        for row in references.to_pylist()
                        if row["reference_a_kmh"] is not None
                    }
                    compute_sensitivity(
                        con,
                        measures_path,
                        calendar,
                        station_ids=kept_ids,
                        references_b=refs_b,
                        references_a=refs_a,
                        output=sensitivity_path,
                    )
                    save_checkpoint("sensitivity", signature, sensitivity_path)
            elif step == "report":
                require_outputs(
                    [
                        stations_path,
                        matches_path,
                        references_path,
                        factors_path,
                        sensitivity_path,
                        calendar_path,
                    ]
                )
                signature = {
                    "settings": pfcfg.model_dump(mode="json"),
                    "logic_sha256": _avatar_factors_logic_sha256(),
                    "stations": file_signature(stations_path),
                    "matches": file_signature(matches_path),
                    "references": file_signature(references_path),
                    "factors": file_signature(factors_path),
                    "sensitivity": file_signature(sensitivity_path),
                    "calendar": file_signature(calendar_path),
                }
                if checkpoint_matches("report", signature, report):
                    logger.info("report: checkpoint valid -> %s", report)
                else:
                    stations = pq.read_table(stations_path)
                    matches = pq.read_table(matches_path)
                    references = pq.read_table(references_path)
                    factors = pq.read_table(factors_path)
                    sensitivity = pq.read_table(sensitivity_path)
                    calendar = pq.read_table(calendar_path)
                    excluded = excluded_stations(
                        con,
                        stations=stations,
                        matches=matches,
                        measures=measures_path,
                        calendar=calendar,
                        min_station_usable_share=pfcfg.min_station_usable_share,
                    )
                    write_peak_factor_report(
                        con,
                        stations=stations,
                        matches=matches,
                        references=references,
                        factors=factors,
                        excluded=excluded,
                        sensitivity=sensitivity,
                        first=cfg.period_start,
                        last=cfg.period_end,
                        output=report,
                        figure=figure,
                        calendar=calendar,
                    )
                    save_checkpoint("report", signature, report)
            elif step == "model":
                pilot = load_pilot_config(args.pilot_config)
                peak_periods = model_periods(network.radar_speeds.peak_periods)
                require_outputs(
                    [
                        measures_path,
                        calendar_path,
                        references_path,
                        matches_path,
                        stations_path,
                        factors_path,
                    ]
                )
                state = network.radar_speeds.state
                base_network_dir = (
                    root
                    / pilot.paths["base"]
                    / "network"
                    / str(state)
                    / "pilot"
                )
                edges_path = base_network_dir / "edges.parquet"
                nodes_path = base_network_dir / "nodes.parquet"
                edge_features_path = (
                    root
                    / pilot.paths["interim"]
                    / "speeds"
                    / f"edge_features_{state}.parquet"
                )
                origins_path = (
                    root
                    / pilot.paths["interim"]
                    / "landgrid"
                    / f"origins_{state}_200m_composition.parquet"
                )
                jobs_path = (
                    root
                    / pilot.paths["interim"]
                    / "landgrid"
                    / f"jobs_{state}_200m.parquet"
                )
                require_outputs(
                    [edges_path, edge_features_path, origins_path, jobs_path]
                )
                signature = {
                    "settings": pfcfg.model_dump(mode="json"),
                    "logic_sha256": _avatar_factors_logic_sha256(),
                    "network_fit": network.radar_speeds.fit.model_dump(mode="json"),
                    "measures": file_signature(measures_path),
                    "calendar": file_signature(calendar_path),
                    "references": file_signature(references_path),
                    "matches": file_signature(matches_path),
                    "stations": file_signature(stations_path),
                    "hourly_factors": file_signature(factors_path),
                    "edges": file_signature(edges_path),
                    "edge_features": file_signature(edge_features_path),
                    "origins": file_signature(origins_path),
                    "jobs": file_signature(jobs_path),
                }
                model_checkpoint = output_dir / ".model.checkpoint.json"
                if (
                    not args.force
                    and
                    model_checkpoint.is_file()
                    and peak_model_path.is_file()
                    and json.loads(model_checkpoint.read_text(encoding="utf-8"))
                    == {
                        "signature": signature,
                        "output": file_signature(peak_model_path),
                    }
                ):
                    logger.info("model: checkpoint valid -> %s", peak_model_path)
                else:
                    substep_start = time.perf_counter()
                    calendar = pq.read_table(calendar_path)
                    references = pq.read_table(references_path)
                    stations = pq.read_table(stations_path)
                    matches = pq.read_table(matches_path)
                    logger.info(
                        "model: load inputs %.3fs",
                        time.perf_counter() - substep_start,
                    )
                    kept_ids = [
                        int(row["count_point_id"])
                        for row in references.to_pylist()
                    ]
                    refs_b = {
                        int(row["count_point_id"]): float(row["reference_b_kmh"])
                        for row in references.to_pylist()
                        if row["reference_b_kmh"] is not None
                    }
                    substep_start = time.perf_counter()
                    period_factors = compute_period_factors(
                        con,
                        measures_path,
                        calendar,
                        station_ids=kept_ids,
                        references=refs_b,
                        peak_periods=peak_periods,
                        minimum_distinct_days=pfcfg.min_distinct_days,
                        minimum_intervals_per_period=0,
                    )
                    period_output = output_dir / "peak_period_factors.parquet"
                    pq.write_table(period_factors, period_output)
                    logger.info(
                        "model: period factors %.3fs",
                        time.perf_counter() - substep_start,
                    )
                    substep_start = time.perf_counter()
                    edges = pq.read_table(edges_path)
                    edge_features = pq.read_table(edge_features_path)
                    activity_cells = build_activity_cells(
                        con,
                        origins_path=origins_path,
                        jobs_path=jobs_path,
                        network=network,
                        table_name="_avatar_activity_cells",
                    )
                    logger.info(
                        "model: load edge/activity features %.3fs",
                        time.perf_counter() - substep_start,
                    )
                    substep_start = time.perf_counter()
                    candidates = build_peak_candidate_features(
                        period_factors=period_factors,
                        stations=stations,
                        matches=matches,
                        edge_features=edge_features,
                        edges=edges,
                        activity_cells=activity_cells,
                        grid_cell_m=network.radar_speeds.fit.activity_grid_cell_m,
                        radius_m=network.radar_speeds.fit.activity_density_radii_m[1],
                        bearing_half_window_m=cfg.bearing_half_window_m,
                    )
                    logger.info(
                        "model: build candidate features %.3fs",
                        time.perf_counter() - substep_start,
                    )
                    substep_start = time.perf_counter()
                    fit = fit_peak_factor_models(
                        candidates,
                        cv_folds=network.radar_speeds.fit.cv_folds,
                        stopping_percentage_points=(
                            network.radar_speeds.fit.min_error_reduction_percentage_points
                        ),
                    )
                    logger.info(
                        "model: fit peak models %.3fs",
                        time.perf_counter() - substep_start,
                    )
                    substep_start = time.perf_counter()
                    transfer = transfer_peak_factor_tests(
                        candidates,
                        cv_folds=network.radar_speeds.fit.cv_folds,
                        stopping_percentage_points=(
                            network.radar_speeds.fit.min_error_reduction_percentage_points
                        ),
                    )
                    logger.info(
                        "model: transfer tests %.3fs",
                        time.perf_counter() - substep_start,
                    )
                    substep_start = time.perf_counter()
                    vehicle_mix = compute_vehicle_mix(
                        con,
                        measures_path,
                        stations=stations,
                        matches=matches,
                        period_factors=period_factors,
                        peak_periods=peak_periods,
                        hourly_factors=pq.read_table(factors_path),
                    )
                    logger.info(
                        "model: vehicle mix %.3fs",
                        time.perf_counter() - substep_start,
                    )
                    peak_model_path.parent.mkdir(parents=True, exist_ok=True)
                    payload = {
                        "status": "fitted",
                        "reference": "b",
                        "floor": 1.0,
                        "periods": list(peak_periods),
                        "interpeak": [
                            peak_periods[0][1],
                            peak_periods[1][0],
                        ],
                        "candidate_features": fit["candidate_features"],
                        "cv_folds": fit["cv_folds"],
                        "selection_tolerance_percentage_points": (
                            network.radar_speeds.fit.min_error_reduction_percentage_points
                        ),
                        "models": fit["models"],
                        "baselines": fit["baselines"],
                        "transfer_tests": transfer,
                        "vehicle_mix": vehicle_mix,
                    }
                    peak_model_path.write_text(
                        json.dumps(payload, indent=2, sort_keys=True) + "\n",
                        encoding="utf-8",
                    )
                    substep_start = time.perf_counter()
                    write_peak_model_report(
                        period_factors=period_factors,
                        candidate_features=candidates,
                        fit=fit,
                        transfer=transfer,
                        vehicle_mix=vehicle_mix,
                        output=peak_model_report,
                    )
                    logger.info(
                        "model: write report %.3fs",
                        time.perf_counter() - substep_start,
                    )
                    model_checkpoint.write_text(
                        json.dumps(
                            {
                                "signature": signature,
                                "output": file_signature(peak_model_path),
                            },
                            indent=2,
                            sort_keys=True,
                        )
                        + "\n",
                        encoding="utf-8",
                    )
                    logger.info("model: wrote %s", peak_model_path)
            elif step == "apply":
                pilot = load_pilot_config(args.pilot_config)
                state = network.avatar.state
                base_network_dir = (
                    root
                    / pilot.paths["base"]
                    / "network"
                    / str(state)
                    / "pilot"
                )
                edges_path = base_network_dir / "edges.parquet"
                nodes_path = base_network_dir / "nodes.parquet"
                edge_features_path = (
                    root
                    / pilot.paths["interim"]
                    / "speeds"
                    / f"edge_features_{state}.parquet"
                )
                car_costs_path = base_network_dir / "car_costs.parquet"
                origins_path = (
                    root
                    / pilot.paths["interim"]
                    / "landgrid"
                    / f"origins_{state}_200m_composition.parquet"
                )
                jobs_path = (
                    root
                    / pilot.paths["interim"]
                    / "landgrid"
                    / f"jobs_{state}_200m.parquet"
                )
                require_outputs(
                    [
                        peak_model_path,
                        edges_path,
                        nodes_path,
                        edge_features_path,
                        car_costs_path,
                        origins_path,
                        jobs_path,
                    ]
                )
                factors_output = base_network_dir / "car_peak_factors.parquet"
                report_output = (
                    root / "docs" / "data" / "step12_peak_costs_pilot.md"
                )
                signature = {
                    "settings": pfcfg.model_dump(mode="json"),
                    "logic_sha256": _avatar_factors_logic_sha256(),
                    "model": file_signature(peak_model_path),
                    "edges": file_signature(edges_path),
                    "edge_features": file_signature(edge_features_path),
                    "car_costs": file_signature(car_costs_path),
                    "origins": file_signature(origins_path),
                    "jobs": file_signature(jobs_path),
                }
                apply_checkpoint = base_network_dir / ".car_peak_apply.checkpoint.json"
                period_outputs = [
                    base_network_dir
                    / f"car_costs_{slug}_{day_type}.parquet"
                    for slug in ("am", "pm", "interpeak")
                    for day_type in (
                        "school-term-weekday",
                        "school-holiday-weekday",
                    )
                ]
                valid = _peak_apply_checkpoint_matches(
                    apply_checkpoint, signature, factors_output, period_outputs
                )
                if not args.force and valid:
                    logger.info(
                        "apply: checkpoint valid -> %s",
                        factors_output,
                    )
                    if not report_output.is_file():
                        logger.warning("apply report is missing: %s", report_output)
                else:
                    peak_model = json.loads(
                        peak_model_path.read_text(encoding="utf-8")
                    )
                    _validate_apply_smearing(
                        peak_model, enabled=pfcfg.apply_duan_smearing
                    )
                    features_started = time.perf_counter()
                    edges, edge_features = _read_application_inputs(
                        con,
                        edges_path=edges_path,
                        edge_features_path=edge_features_path,
                    )
                    activity_cells = build_activity_cells(
                        con,
                        origins_path=origins_path,
                        jobs_path=jobs_path,
                        network=network,
                        table_name="_avatar_peak_activity_cells",
                    )
                    boundary = _read_pilot_boundary(
                        con,
                        root / network.radar_speeds.boundary_path,
                    )
                    period_factors_path = output_dir / "peak_period_factors.parquet"
                    candidate_features = None
                    station_highways: dict[str, str] = {}
                    if period_factors_path.is_file():
                        station_edges, station_features = (
                            _read_station_candidate_inputs(
                                con,
                                edges_path=edges_path,
                                edge_features_path=edge_features_path,
                                matches_path=matches_path,
                            )
                        )
                        station_highways = {
                            str(row["edge_key"]): str(row["highway"])
                            for row in station_edges.to_pylist()
                        }
                        candidate_features = build_peak_candidate_features(
                            period_factors=pq.read_table(period_factors_path),
                            stations=pq.read_table(stations_path),
                            matches=pq.read_table(matches_path),
                            edge_features=station_features,
                            edges=station_edges,
                            activity_cells=activity_cells,
                            grid_cell_m=network.radar_speeds.fit.activity_grid_cell_m,
                            radius_m=network.radar_speeds.fit.activity_density_radii_m[1],
                            bearing_half_window_m=(
                                network.avatar.bearing_half_window_m
                            ),
                        )
                    logger.info(
                        "apply: features %.3fs (%s national-class edges)",
                        time.perf_counter() - features_started,
                        len(edges),
                    )
                    factors_started = time.perf_counter()
                    factors, halo = build_applied_peak_factors(
                        edges=edges,
                        edge_features=edge_features,
                        activity_cells=activity_cells,
                        peak_model=peak_model,
                        network=network,
                        cfg=pfcfg,
                        boundary=boundary,
                    )
                    factors_output.parent.mkdir(parents=True, exist_ok=True)
                    pq.write_table(factors, factors_output)
                    logger.info(
                        "apply: factors %.3fs",
                        time.perf_counter() - factors_started,
                    )
                    period_costs_started = time.perf_counter()
                    period_outputs = write_period_car_costs(
                        con=con,
                        car_costs=car_costs_path,
                        factors=factors,
                        output_directory=base_network_dir,
                    )
                    logger.info(
                        "apply: period costs %.3fs",
                        time.perf_counter() - period_costs_started,
                    )

                    con.register("_peak_edges", edges)
                    con.register("_peak_factors", factors)
                    con.register(
                        "_peak_car",
                        pq.read_table(
                            car_costs_path,
                            columns=["edge_key", "is_urban"],
                        ),
                    )
                    lines = [
                        "# Pilot peak car costs (AVATAR section 12)",
                        "",
                        "Generated by `python -m mobgrid.osm.avatar_factors apply`.",
                        "",
                        "Control delays are unchanged on these classes; control "
                        "delay contribution is at most the configured 2 s "
                        "junction delay.",
                        "",
                        "## Factors by class and context",
                        "",
                        "| Road class | Context | Day type | Period | Edge share "
                        "F>1.05 | Length share F>1.05 | Length-weighted mean F |",
                        "| --- | --- | --- | --- | ---: | ---: | ---: |",
                    ]
                    summary_rows = con.execute("""
                        SELECT e.highway,
                               CASE WHEN c.is_urban THEN 'urban' ELSE 'rural' END,
                               f.day_type, f.period,
                               avg((f.F > 1.05)::INT)::DOUBLE AS edge_share,
                               sum(CASE WHEN f.F > 1.05 THEN e.length_m ELSE 0 END)
                                   / nullif(sum(e.length_m), 0) AS length_share,
                               sum(e.length_m * f.F) / nullif(sum(e.length_m), 0)
                                   AS mean_f
                        FROM _peak_edges e
                        JOIN _peak_factors f USING (edge_key)
                        JOIN _peak_car c USING (edge_key)
                        WHERE e.mode = 'car'
                          AND e.highway IN (
                              'motorway', 'motorway_link', 'trunk', 'trunk_link'
                          )
                        GROUP BY 1, 2, 3, 4
                        ORDER BY 1, 2, 3, 4
                    """).fetchall()
                    for row in summary_rows:
                        lines.append(
                            f"| {row[0]} | {row[1]} | {row[2]} | {row[3]} "
                            f"| {float(row[4]):.3f} | {float(row[5]):.3f} "
                            f"| {float(row[6]):.3f} |"
                        )
                    w_rows = con.execute("""
                        SELECT
                            sum(w = 0)::BIGINT,
                            sum(w > 0 AND w < 1)::BIGINT,
                            sum(w = 1)::BIGINT
                        FROM (
                            SELECT edge_key, max(w) AS w
                            FROM _peak_factors
                            GROUP BY edge_key
                        )
                    """).fetchone()
                    lines += [
                        "",
                        "## Distribution",
                        "",
                        f"- w=0 edges: {int(w_rows[0])}",
                        f"- 0<w<1 edges: {int(w_rows[1])}",
                        f"- w=1 edges: {int(w_rows[2])}",
                        f"- Halo edge count: {int(halo['halo_edge_count'])}",
                        f"- Halo length: {float(halo['halo_length_m']) / 1000:.3f} km",
                        f"- Density taper switch: {pfcfg.density_taper_feature}",
                        f"- Density taper minimum: "
                        f"{pfcfg.density_taper_min_log:.6f}",
                        f"- Density taper 5th percentile: "
                        f"{pfcfg.density_taper_p05_log:.6f}",
                        "",
                        "## Station check",
                        "",
                        "These are in-sample predictions at the 145 station edges.",
                        "",
                        "| Period | Day type | Station-period pairs | "
                        "Median applied factor | Median observed factor | "
                        "Median absolute relative error |",
                        "| --- | --- | ---: | ---: | ---: | ---: |",
                    ]
                    if (output_dir / "peak_period_factors.parquet").is_file():
                        station_periods = pq.read_table(
                            output_dir / "peak_period_factors.parquet"
                        )
                        station_groups = _station_check_groups(
                            station_periods,
                            pq.read_table(matches_path),
                            factors,
                            station_highways,
                        )
                        for (period, day_type), values in sorted(
                            station_groups.items()
                        ):
                            applied_values = np.asarray(
                                [value[0] for value in values], dtype=float
                            )
                            observed_values = np.asarray(
                                [value[1] for value in values], dtype=float
                            )
                            relative = (
                                np.abs(applied_values - observed_values)
                                / observed_values
                            )
                            lines.append(
                                f"| {period} | {day_type} | {len(values)} "
                                f"| {float(np.median(applied_values)):.3f} "
                                f"| {float(np.median(observed_values)):.3f} "
                                f"| {float(np.median(relative)):.3f} |"
                            )
                    lines.extend(
                        _oof_factor_report_lines(
                            candidate_features,
                            peak_model["models"],
                            smearing_applied=pfcfg.apply_duan_smearing,
                        )
                    )

                    lines += [
                        "",
                        "## Radial-road inbound destination check",
                        "",
                    ]
                    if candidate_features is not None:
                        excluded_roads = set(pfcfg.radial_check_excluded_roads)
                        checked_stations, failures = _radial_check_results(
                            candidate_features,
                            excluded_roads=pfcfg.radial_check_excluded_roads,
                        )
                        excluded_label = ", ".join(sorted(excluded_roads)) or "none"
                        if "N230" in excluded_roads:
                            lines.append(
                                "- N230 is excluded: it is the right-bank half "
                                "of the Bordeaux ring road, not a radial road."
                            )
                        lines.append(f"- Excluded roads: {excluded_label}")
                        lines.append(
                            f"- Checked stations: {len(checked_stations)}"
                        )
                        lines.append(
                            f"- Remaining failures: {len(set(failures))}"
                        )
                        for station_id, road, destination in failures:
                            lines.append(
                                f"- {station_id}: {road}; {destination}"
                            )
                        if not failures:
                            lines.append("- No failures.")
                    else:
                        lines.append("- Unavailable: matched station features missing.")

                    routes_started = time.perf_counter()
                    lines += [
                        "",
                        "## Routes",
                        "",
                        "Free-flow, AM, PM and interpeak school-term routes "
                        "on the 1,500 OSRM sample pairs.",
                        "",
                        "| Case | Pair count | Mean change (s) | "
                        "Median change (s) | Mean change (%) |",
                        "| --- | ---: | ---: | ---: | ---: |",
                    ]
                    baseline_path = (
                        root
                        / network.radar_speeds.output_directory
                        / f"speed_fit_baseline_{state}_pilot.json"
                    )
                    if baseline_path.is_file():
                        baseline = json.loads(
                            baseline_path.read_text(encoding="utf-8")
                        )
                        sample_path = Path(baseline["sample"]["path"])
                        search_config = Path(baseline["search_config"]["path"])
                        pairs = pq.read_table(
                            sample_path,
                            filters=[("mode", "=", "car")],
                        ).to_pylist()
                        from mobgrid.osm.costs import (
                            _build_car_routing_graph,
                            _sampled_car_routes,
                        )
                        energy = load_energy_config(
                            args.energy_config
                            if args.energy_config.is_absolute()
                            else root / args.energy_config
                        )
                        free_routing = car_costs_path.with_name(
                            "routing_costs_peak_free.tmp.parquet"
                        )
                        edges_sql = str(edges_path).replace("\\", "/").replace(
                            "'", "''"
                        )
                        car_sql = str(car_costs_path).replace("\\", "/").replace(
                            "'", "''"
                        )
                        con.execute(
                            f"""
                            COPY (
                                SELECT e.edge_key, e.length_m,
                                       c.time_s AS car_time_s,
                                       c.speed_limit_bucket
                                FROM read_parquet('{edges_sql}') e
                                JOIN read_parquet('{car_sql}') c
                                  USING (edge_key)
                                WHERE e.mode = 'car'
                            ) TO '{str(free_routing).replace("'", "''")}'
                            (FORMAT PARQUET)
                            """
                        )
                        free_graph = _build_car_routing_graph(
                            con,
                            edges=edges_path,
                            costs=free_routing,
                            nodes=nodes_path,
                            pairs=pairs,
                            reference_mass_kg=energy.reference_mass_kg,
                            bike_mass_kg=energy.bike.bike_mass_kg,
                            car_energy_kj_per_s=0.0,
                        )
                        free_routes = _sampled_car_routes(
                            free_graph,
                            pairs,
                            search_config,
                        )
                        free_routing.unlink(missing_ok=True)
                        free_by_id = {
                            row["pair_id"]: row["model_time_s"]
                            for row in free_routes
                        }
                        for period, slug in (
                            ("AM peak", "am"),
                            ("PM peak", "pm"),
                            ("interpeak", "interpeak"),
                        ):
                            period_cost = base_network_dir / (
                                f"car_costs_{slug}_school-term-weekday.parquet"
                            )
                            routing_cost = period_cost.with_name(
                                f"routing_costs_{slug}.tmp.parquet"
                            )
                            period_sql = str(period_cost).replace(
                                "\\", "/"
                            ).replace("'", "''")
                            con.execute(
                                f"""
                                COPY (
                                    SELECT e.edge_key, e.length_m,
                                           c.time_s AS car_time_s,
                                           c.speed_limit_bucket
                                    FROM read_parquet('{edges_sql}') e
                                    JOIN read_parquet('{period_sql}') c
                                      USING (edge_key)
                                    WHERE e.mode = 'car'
                                ) TO '{str(routing_cost).replace("'", "''")}'
                                (FORMAT PARQUET)
                                """
                            )
                            graph = _build_car_routing_graph(
                                con,
                                edges=edges_path,
                                costs=routing_cost,
                                nodes=nodes_path,
                                pairs=pairs,
                                reference_mass_kg=energy.reference_mass_kg,
                                bike_mass_kg=energy.bike.bike_mass_kg,
                                car_energy_kj_per_s=0.0,
                            )
                            period_routes = _sampled_car_routes(
                                graph,
                                pairs,
                                search_config,
                            )
                            routing_cost.unlink(missing_ok=True)
                            changes = []
                            percent = []
                            band_changes: dict[str, list[tuple[float, float]]] = {}
                            bounds = pfcfg.route_distance_bands_km
                            for pair, row in zip(pairs, period_routes):
                                before = free_by_id.get(row["pair_id"])
                                after = row["model_time_s"]
                                if before is None or after is None:
                                    continue
                                change = after - before
                                changes.append(change)
                                percent.append(change / before * 100.0)
                                if row["model_distance_m"] is not None:
                                    km = row["model_distance_m"] / 1000.0
                                    lower = 0.0
                                    label = ""
                                    for upper in (*bounds, math.inf):
                                        if lower <= km < upper:
                                            label = (
                                                f"{lower:g}-{upper:g} km"
                                                if math.isfinite(upper)
                                                else f">={lower:g} km"
                                            )
                                            break
                                        lower = float(upper)
                                    band_changes.setdefault(label, []).append(
                                        (change, change / before * 100.0)
                                    )
                            changes_np = np.asarray(changes, dtype=float)
                            percent_np = np.asarray(percent, dtype=float)
                            lines.append(
                                f"| {period} | {len(changes_np)} "
                                f"| {float(np.mean(changes_np)):.1f} "
                                f"| {float(np.median(changes_np)):.1f} "
                                f"| {float(np.mean(percent_np)):.1f}% |"
                            )
                            for band_label in sorted(
                                band_changes,
                                key=lambda label: (
                                    float(label.split("-", 1)[0])
                                    if "-" in label
                                    else float(label[2:].split(" ", 1)[0])
                                ),
                            ):
                                band_values = band_changes[band_label]
                                seconds = np.asarray(
                                    [value[0] for value in band_values],
                                    dtype=float,
                                )
                                percent_values = np.asarray(
                                    [value[1] for value in band_values],
                                    dtype=float,
                                )
                                lines.append(
                                    f"| {period} {band_label} | "
                                    f"{len(seconds)} "
                                    f"| {float(np.mean(seconds)):.1f} "
                                    f"| {float(np.median(seconds)):.1f} "
                                    f"| {float(np.mean(percent_values)):.1f}% |"
                                )
                    else:
                        lines.append(
                            "- Route comparison unavailable: saved step 6 "
                            "speed-fit baseline not found."
                        )
                    logger.info(
                        "apply: routes %.3fs",
                        time.perf_counter() - routes_started,
                    )

                    con.unregister("_peak_edges")
                    con.unregister("_peak_factors")
                    con.unregister("_peak_car")
                    report_output.parent.mkdir(parents=True, exist_ok=True)
                    report_output.write_text(
                        "\n".join(lines),
                        encoding="utf-8",
                    )
                    apply_checkpoint.write_text(
                        json.dumps(
                            {
                                "signature": signature,
                                "output": file_signature(factors_output),
                                "period_outputs": [
                                    file_signature(path)
                                    for path in period_outputs
                                ],
                            },
                            indent=2,
                            sort_keys=True,
                        ),
                        encoding="utf-8",
                    )
                    logger.info("apply: wrote %s", factors_output)
            elapsed = time.perf_counter() - started
            logger.info("%s: completed in %.3f s", step, elapsed)
    finally:
        con.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
