"""AVATAR station peak factors and their Gironde pilot report (section 12)."""

from __future__ import annotations

import argparse
import csv
import json
import logging
from collections.abc import Iterable, Sequence
from datetime import date, timedelta
from pathlib import Path

import duckdb
import httpx
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from mobgrid.osm.avatar import (
    MATCHES_FILE,
    MEASURES_FILE,
    STATIONS_FILE,
)
from mobgrid.osm.config import (
    PeakFactorsConfig,
    load_network_config,
)

logger = logging.getLogger(__name__)

REFERENCES_FILE = "station_references.parquet"
PEAK_FACTORS_FILE = "peak_factors.parquet"
DAY_TYPES = (
    "school-term-weekday",
    "school-holiday-weekday",
    "weekend-or-public-holiday",
)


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


def parse_school_holiday_csv(path: Path) -> set[date]:
    """Read zone-A Bordeaux school periods and include listed bridge days."""
    text = path.read_text(encoding="utf-8-sig")
    dialect = csv.Sniffer().sniff(text[:4096], delimiters=";,")
    reader = csv.DictReader(text.splitlines(), dialect=dialect)
    result: set[date] = set()
    for row in reader:
        zone = " ".join(
            str(row.get(key) or "") for key in ("zones", "zone", "Zones", "Zone")
        ).lower()
        academy = " ".join(
            str(row.get(key) or "")
            for key in ("academy", "academie", "Académie", "acadmie")
        ).lower()
        if zone and "zone a" not in zone and "a" != zone.strip():
            continue
        if academy and "bordeaux" not in academy:
            continue
        start = next(
            (
                row.get(key)
                for key in ("date_start", "date_debut", "start_date", "start")
                if row.get(key)
            ),
            None,
        )
        end = next(
            (
                row.get(key)
                for key in ("date_end", "date_fin", "end_date", "end")
                if row.get(key)
            ),
            None,
        )
        if not start or not end:
            continue
        first = date.fromisoformat(str(start)[:10])
        last = date.fromisoformat(str(end)[:10])
        day = first
        while day <= last:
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
    measures: pa.Table,
    matches: pa.Table,
    stations: pa.Table,
    calendar: pa.Table,
    output: Path,
    cfg: PeakFactorsConfig,
    station_usable_share_min: float | None = None,
) -> pa.Table:
    """Write per-station (a) night, (b) term off-peak and (c) model references."""
    con.register("avatar_measures", measures)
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
             AND (extract(hour FROM m.measure_start_local) >= ?
                  OR extract(hour FROM m.measure_start_local) <= ?)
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
             AND extract(hour FROM m.measure_start_local) <= ?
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
    measures: pa.Table,
    calendar: pa.Table,
    *,
    station_ids: Sequence[int],
    references: dict[int, float],
    minimum_distinct_days: int = 20,
    minimum_intervals_per_hour: int = 5,
    output: Path | None = None,
) -> pa.Table:
    """Compute factors for 72 station/day-type/hour cells (section 12)."""
    con.register("avatar_measures", measures)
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
    table = con.execute(
        """WITH usable AS (
           SELECT m.count_point_id,
                  cast(m.measure_start_local AS DATE) AS day,
                  extract(hour FROM m.measure_start_local)::INTEGER AS local_hour,
                  m.speed_kmh,
                  coalesce(m.speed_confidence = 'D', false) AS is_d
           FROM avatar_measures m
           JOIN avatar_calendar c
             ON cast(m.measure_start_local AS DATE) = c.day
           WHERE m.speed_usable AND m.speed_kmh > 0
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
         kept AS (
           SELECT count_point_id, day_type, local_hour,
                  sum(daily_factor * interval_count) / sum(interval_count)
                    AS mean_factor,
                  median(daily_factor) AS daily_median_factor,
                  quantile_cont(daily_factor, 0.15) AS p15_factor,
                  quantile_cont(daily_factor, 0.85) AS p85_factor,
                  count(*) FILTER (WHERE interval_count >= ?) AS distinct_days,
                  sum(interval_count) AS interval_count,
                  sum(interval_count * d_interval_share) / sum(interval_count)
                    AS d_interval_share
           FROM daily
           GROUP BY count_point_id, day_type, local_hour
           HAVING count(*) FILTER (WHERE interval_count >= ?) >= ?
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


def excluded_stations(
    con: duckdb.DuckDBPyConnection,
    *,
    stations: pa.Table,
    matches: pa.Table,
    measures: pa.Table,
    calendar: pa.Table,
    min_station_usable_share: float,
) -> pa.Table:
    """Report every station left out and the reason."""
    con.register("avatar_stations", stations)
    con.register("avatar_matches", matches)
    con.register("avatar_measures", measures)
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


def compute_sensitivity(
    con: duckdb.DuckDBPyConnection,
    measures: pa.Table,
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
            no_d_measures = measures.filter(
                pc.not_equal(measures.column("speed_confidence"), "D")
            )
            no_d_table = compute_peak_factors(
                con,
                no_d_measures,
                calendar,
                station_ids=[station_id],
                references={station_id: references_b.get(station_id, 0.0)},
                minimum_distinct_days=1,
                minimum_intervals_per_hour=1,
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
        "| Road group | Day type | Hour | Median across stations | P25 | P75 |",
        "| --- | --- | ---: | ---: | ---: | ---: |",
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
        if highway == "trunk":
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
                    lines.append(
                        f"| {group} | {day_type} | {hour:02d}:00 "
                        f"| {median:.3f} | {p25:.3f} | {p75:.3f} |"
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
        "08:00 and 17:00 differences are reported station by station for exclusion of "
        "D-coded speeds and use of reference (a) instead of (b).",
        "",
    ]
    sensitivity_rows = sensitivity.to_pylist()
    if sensitivity_rows:
        lines += [
            "| Station | Hour | Base | Without D | D difference "
            "| Reference a | A difference |",
            "| ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
        ]
        for row in sensitivity_rows:

            def fmt(value: object) -> str:
                return "-" if value is None else f"{float(value):.3f}"

            lines.append(
                f"| {row['count_point_id']} | {row['local_hour']:02d}:00 "
                f"| {fmt(row['base_factor'])} | {fmt(row['without_d_factor'])} "
                f"| {fmt(row['without_d_difference'])} "
                f"| {fmt(row['reference_a_factor'])} "
                f"| {fmt(row['reference_a_difference'])} |"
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
                    else highway == "trunk" and road_name != "N230"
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


def main(argv: list[str] | None = None) -> int:
    """Run AVATAR P2 calendar, references, factors and report."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "step",
        choices=("calendar", "references", "factors", "sensitivity", "report", "all"),
    )
    parser.add_argument(
        "--network-config", type=Path, default=Path("config/network.yaml")
    )
    parser.add_argument("--pilot-config", type=Path, default=Path("config/pilot.yaml"))
    args = parser.parse_args(argv)
    raise NotImplementedError(
        "P2 pipeline is not ready for execution: full-data calendar, "
        "sensitivity and reporting remain unvalidated."
    )
    network = load_network_config(args.network_config)
    cfg = network.avatar
    if cfg is None or cfg.peak_factors is None:
        raise ValueError("config/network.yaml has no avatar.peak_factors section")
    root = args.pilot_config.resolve().parent.parent
    output_dir = root / cfg.output_directory
    measures_path = output_dir / MEASURES_FILE
    matches_path = output_dir / MATCHES_FILE
    stations_path = output_dir / STATIONS_FILE
    missing = [
        str(path)
        for path in (measures_path, matches_path, stations_path)
        if not path.is_file()
    ]
    if missing:
        raise FileNotFoundError(
            "P2 requires P1 outputs; missing: " + ", ".join(missing)
        )
    cache_dir = root / cfg.peak_factors.calendar_cache_directory
    with httpx.Client(timeout=60.0) as client:
        school, public = fetch_calendar(client, cfg.peak_factors, cache_dir)
    calendar = build_calendar(
        cfg.period_start,
        cfg.period_end,
        school_holidays=school,
        public_holidays=public,
    )
    con = duckdb.connect()
    stations = pq.read_table(stations_path)
    matches = pq.read_table(matches_path)
    measures = pq.read_table(measures_path)
    pfcfg = cfg.peak_factors
    references_path = output_dir / REFERENCES_FILE
    references = compute_station_references(
        con,
        measures=measures,
        matches=matches,
        stations=stations,
        calendar=calendar,
        output=references_path,
        cfg=pfcfg,
    )
    reference_rows = references.to_pylist()
    kept_ids = [row["count_point_id"] for row in reference_rows]
    refs_b = {
        row["count_point_id"]: row["reference_b_kmh"]
        for row in reference_rows
        if row["reference_b_kmh"] is not None
    }
    refs_a = {
        row["count_point_id"]: row["reference_a_kmh"]
        for row in reference_rows
        if row["reference_a_kmh"] is not None
    }
    refs_default = {
        row["count_point_id"]: row["reference_kmh"]
        for row in reference_rows
        if row["reference_kmh"] is not None
    }
    factors_path = output_dir / PEAK_FACTORS_FILE
    factors = compute_peak_factors(
        con,
        measures,
        calendar,
        station_ids=kept_ids,
        references=refs_default,
        minimum_distinct_days=pfcfg.min_distinct_days,
        minimum_intervals_per_hour=pfcfg.min_intervals_per_hour,
        output=factors_path,
    )
    excluded = excluded_stations(
        con,
        stations=stations,
        matches=matches,
        measures=measures,
        calendar=calendar,
        min_station_usable_share=pfcfg.min_station_usable_share,
    )
    sensitivity = compute_sensitivity(
        con,
        measures,
        calendar,
        station_ids=kept_ids,
        references_b=refs_b,
        references_a=refs_a,
    )
    report = root / pfcfg.report_path
    figure = root / pfcfg.figure_path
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
    )
    logger.info("P2 references -> %s", references_path)
    logger.info("P2 factors -> %s", factors_path)
    logger.info("P2 report -> %s", report)
    con.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
