"""Download, clean and match AVATAR road-operator station speeds (section 12).

The public corrected series of AVATAR (Cerema) is public and reusable for
publication (Cerema, 7 December 2026). AVATAR replaces missing and filtered raw
values with reconstructed ones and flags each value: quality codes A-D mark
original values (graded by their deviation from AVATAR's forecast), codes E-I
mark values that were missing or filtered and are therefore reconstructed.
Only original values count as measurements here.

Subcommands, all resumable and idempotent:

- ``stations``: count points of the configured operator inside the pilot
  boundary, with their counted direction;
- ``download``: six-minute corrected measures, one CSV per month and group of
  points, at the public rate limit;
- ``clean``: one Parquet table of six-minute measures with usability flags;
- ``match``: one directed pilot car edge per station;
- ``report``: aggregate coverage and matching diagnostics;
- ``all``: the five steps in order.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import math
import time as clock
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import duckdb
import httpx
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import shapely
from common.config import load_pilot_config
from common.duckdb_io import open_connection
from common.fileio import replace_with_retry
from shapely import STRtree

from mobgrid.osm.config import AvatarConfig, NetworkConfig, load_network_config
from mobgrid.osm.costs import _file_signature
from mobgrid.osm.speeds import _default_speed_expression, _sql_path, _sql_text

logger = logging.getLogger(__name__)

STATIONS_FILE = "stations.parquet"
MEASURES_FILE = "measures.parquet"
MATCHES_FILE = "station_edges.parquet"
REQUIRED_CSV_COLUMNS = (
    "count_point_id",
    "measure_datetime",
    "flow[veh/h]",
    "speed[km/h]",
    "flow_confidence",
    "flow_predicted",
    "speed_confidence",
    "speed_predicted",
)
QUALITY_CODES = ("A", "B", "C", "D", "E", "F", "G", "H", "I")


# ---------------------------------------------------------------------------
# Download planning and rate limiting


@dataclass(frozen=True)
class Window:
    """One calendar month of local time, both ends inclusive (API convention)."""

    label: str
    start: str
    end: str


def month_windows(first: date, last: date) -> list[Window]:
    """Split ``first``..``last`` (inclusive dates) into calendar months."""
    if last < first:
        raise ValueError("period end precedes its start")
    windows = []
    current = first
    while current <= last:
        next_month = (current.replace(day=1) + timedelta(days=32)).replace(day=1)
        window_last = min(last, next_month - timedelta(days=1))
        windows.append(
            Window(
                label=f"{current.year:04d}-{current.month:02d}",
                start=f"{current.isoformat()}T00:00:00",
                end=f"{window_last.isoformat()}T23:59:59",
            )
        )
        current = next_month
    return windows


def chunk_ids(ids: Sequence[int], size: int) -> list[tuple[int, ...]]:
    """Sorted, unique ids in consecutive groups of at most ``size``."""
    if size <= 0:
        raise ValueError("chunk size must be positive")
    ordered = sorted(set(int(value) for value in ids))
    return [tuple(ordered[i : i + size]) for i in range(0, len(ordered), size)]


class RateLimiter:
    """Space request starts by at least ``60 / requests_per_minute`` seconds."""

    def __init__(
        self,
        requests_per_minute: float,
        *,
        margin_s: float = 0.5,
        monotonic: Callable[[], float] = clock.monotonic,
        sleep: Callable[[float], None] = clock.sleep,
    ) -> None:
        self.interval = 60.0 / requests_per_minute + margin_s
        self._monotonic = monotonic
        self._sleep = sleep
        self._last: float | None = None

    def wait(self) -> None:
        now = self._monotonic()
        if self._last is not None:
            delay = self._last + self.interval - now
            if delay > 0:
                self._sleep(delay)
                now += delay
        self._last = now


def request_params(cfg: AvatarConfig, ids: Sequence[int], window: Window) -> dict:
    """Query string of one ``/fixed_measures/download`` request."""
    return {
        "count_point_ids": ",".join(str(value) for value in ids),
        "start_time": window.start,
        "end_time": window.end,
        "time_zone": "Europe/Paris",
        "traffic_vars": ",".join(cfg.traffic_vars),
        "with_quality": "true",
        "limit": str(cfg.row_limit),
    }


def _params_key(params: dict) -> str:
    text = json.dumps(params, sort_keys=True)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def raw_target(raw_dir: Path, ids: Sequence[int], window: Window, params: dict) -> Path:
    """Stable file name for one request; a different request gets another name."""
    return raw_dir / window.label / f"{ids[0]}-{ids[-1]}_{_params_key(params)}.csv"


def _download_complete(target: Path, params: dict) -> bool:
    sidecar = target.with_suffix(".json")
    if not target.is_file() or not sidecar.is_file():
        return False
    try:
        meta = json.loads(sidecar.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        logger.warning("incomplete download metadata, retrying %s", target)
        return False
    return meta.get("params") == params and meta.get("bytes") == target.stat().st_size


def plan_downloads(
    cfg: AvatarConfig,
    station_ids: Sequence[int],
    raw_dir: Path,
    *,
    months: Sequence[str] | None = None,
) -> list[tuple[Window, tuple[int, ...], dict, Path]]:
    """All requests of the period, in month then point order."""
    windows = month_windows(cfg.period_start, cfg.period_end)
    if months:
        unknown = set(months) - {window.label for window in windows}
        if unknown:
            raise ValueError(f"months outside the period: {sorted(unknown)}")
        windows = [window for window in windows if window.label in set(months)]
    plan = []
    for window in windows:
        for ids in chunk_ids(station_ids, cfg.points_per_request):
            params = request_params(cfg, ids, window)
            plan.append((window, ids, params, raw_target(raw_dir, ids, window, params)))
    return plan


def fetch_csv(
    client: httpx.Client,
    url: str,
    params: dict,
    target: Path,
    *,
    limiter: RateLimiter,
    row_limit: int,
    max_retries: int,
    sleep: Callable[[float], None] = clock.sleep,
) -> int:
    """Download one CSV atomically, check its header and that it is not truncated."""
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(target.name + ".part")
    attempt = 0
    while True:
        limiter.wait()
        try:
            with client.stream("GET", url, params=params) as response:
                if response.status_code == 429 or response.status_code >= 500:
                    raise httpx.HTTPStatusError(
                        f"HTTP {response.status_code}",
                        request=response.request,
                        response=response,
                    )
                response.raise_for_status()
                digest = hashlib.sha256()
                with temporary.open("wb") as stream:
                    for chunk in response.iter_bytes():
                        digest.update(chunk)
                        stream.write(chunk)
            break
        except (httpx.TransportError, httpx.HTTPStatusError) as error:
            status = getattr(getattr(error, "response", None), "status_code", None)
            retryable = (
                isinstance(error, httpx.TransportError)
                or status == 429
                or (status is not None and status >= 500)
            )
            temporary.unlink(missing_ok=True)
            if not retryable or attempt >= max_retries:
                raise
            attempt += 1
            wait_s = 65.0 * attempt
            logger.warning("%s; retry %s in %.0f s", error, attempt, wait_s)
            sleep(wait_s)
    try:
        with temporary.open("r", encoding="utf-8", newline="") as stream:
            header = stream.readline().rstrip("\r\n").split(";")
            rows = sum(1 for line in stream if line.strip())
        missing = [column for column in REQUIRED_CSV_COLUMNS if column not in header]
        if missing:
            raise ValueError(f"{target.name}: missing columns {missing}")
        if rows >= row_limit:
            raise ValueError(
                f"{target.name}: {rows} rows reach the row limit; use fewer points "
                "per request"
            )
        replace_with_retry(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)
    meta = {
        "params": params,
        "url": url,
        "rows": rows,
        "bytes": target.stat().st_size,
        "sha256": digest.hexdigest(),
        "downloaded_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    sidecar = target.with_suffix(".json")
    sidecar_temporary = sidecar.with_name(sidecar.name + ".part")
    sidecar_temporary.write_text(
        json.dumps(meta, indent=2) + "\n", encoding="utf-8"
    )
    replace_with_retry(sidecar_temporary, sidecar)
    return rows


def download_measures(
    client: httpx.Client,
    cfg: AvatarConfig,
    station_ids: Sequence[int],
    raw_dir: Path,
    *,
    months: Sequence[str] | None = None,
    limiter: RateLimiter | None = None,
    sleep: Callable[[float], None] = clock.sleep,
) -> dict[str, int]:
    """Run the download plan, skipping requests already complete."""
    plan = plan_downloads(cfg, station_ids, raw_dir, months=months)
    limiter = limiter or RateLimiter(cfg.requests_per_minute)
    url = cfg.api_url.rstrip("/") + "/fixed_measures/download"
    done = skipped = rows = 0
    todo = [item for item in plan if not _download_complete(item[3], item[2])]
    skipped = len(plan) - len(todo)
    if todo:
        minutes = len(todo) * limiter.interval / 60
        logger.info(
            "%s requests to run (%s already complete); at least %.0f min",
            len(todo),
            skipped,
            minutes,
        )
    for index, (window, ids, params, target) in enumerate(todo, start=1):
        count = fetch_csv(
            client,
            url,
            params,
            target,
            limiter=limiter,
            row_limit=cfg.row_limit,
            max_retries=cfg.max_retries,
            sleep=sleep,
        )
        rows += count
        done += 1
        logger.info(
            "%s/%s %s points %s-%s: %s rows",
            index,
            len(todo),
            window.label,
            ids[0],
            ids[-1],
            count,
        )
    return {"planned": len(plan), "downloaded": done, "skipped": skipped, "rows": rows}


# ---------------------------------------------------------------------------
# Stations and directions


def bearing_deg(dx: float, dy: float) -> float | None:
    """Compass bearing of a planar vector (x east, y north), in [0, 360)."""
    if dx == 0 and dy == 0:
        return None
    return math.degrees(math.atan2(dx, dy)) % 360.0


def bearing_at(line: object, point: object, half_window_m: float) -> float | None:
    """Local bearing of ``line`` (in its own orientation) near ``point``."""
    if line is None or point is None or shapely.is_empty(line):
        return None
    length = shapely.length(line)
    if length <= 0:
        return None
    position = shapely.line_locate_point(line, point)
    start = shapely.line_interpolate_point(line, max(position - half_window_m, 0.0))
    end = shapely.line_interpolate_point(line, min(position + half_window_m, length))
    return bearing_deg(
        shapely.get_x(end) - shapely.get_x(start),
        shapely.get_y(end) - shapely.get_y(start),
    )


def angle_difference(first: float | None, second: float | None) -> float | None:
    """Smallest absolute difference of two bearings, in degrees."""
    if first is None or second is None:
        return None
    difference = abs(first - second) % 360.0
    return min(difference, 360.0 - difference)


def _reverse(bearing: float | None) -> float | None:
    return None if bearing is None else (bearing + 180.0) % 360.0


def _to_3035(con: duckdb.DuckDBPyConnection, wkts: Sequence[str | None]) -> list:
    """Transform WGS84 WKT geometries (lon, lat) to EPSG:3035 shapely objects."""
    table = pa.table({"wkt": pa.array(list(wkts), type=pa.string())})
    con.register("avatar_wkt", table)
    try:
        rows = con.execute(
            """SELECT CASE WHEN wkt IS NULL OR wkt = '' THEN NULL ELSE
                   ST_AsWKB(ST_Transform(ST_GeomFromText(wkt), 'EPSG:4326',
                                         'EPSG:3035', always_xy := true))
                   END
               FROM avatar_wkt"""
        ).fetchall()
    finally:
        con.unregister("avatar_wkt")
    return [None if row[0] is None else shapely.from_wkb(bytes(row[0])) for row in rows]


def station_table(
    con: duckdb.DuckDBPyConnection,
    count_points: Sequence[dict],
    boundary: object,
    half_window_m: float,
) -> pa.Table:
    """Count points inside ``boundary`` (EPSG:3035), with their counted direction.

    The counted direction is the road link's digitised direction, reversed when
    ``meas_roadlink_way`` is -1 (AVATAR: "1 : direct. -1 : indirect").
    Without that attribute, the orientation of ``linear_section`` is used: in
    the points checked it follows the counted direction; the report gives the
    agreement of the two wherever both exist.
    """
    points = _to_3035(con, [cp.get("punctual_position") for cp in count_points])
    sections = _to_3035(con, [cp.get("linear_section") for cp in count_points])
    roadlinks = _to_3035(
        con, [(cp.get("meas_roadlink") or {}).get("geometry") for cp in count_points]
    )
    shapely.prepare(boundary)
    rows: dict[str, list] = {name: [] for name in _STATION_COLUMNS}
    for cp, point, section, roadlink in zip(
        count_points, points, sections, roadlinks, strict=True
    ):
        if point is None or not shapely.covers(boundary, point):
            continue
        link = cp.get("meas_roadlink") or {}
        way = cp.get("meas_roadlink_way")
        roadlink_bearing = bearing_at(roadlink, point, half_window_m)
        section_bearing = bearing_at(section, point, half_window_m)
        if way in (1, -1) and roadlink_bearing is not None:
            direction = roadlink_bearing if way == 1 else _reverse(roadlink_bearing)
            source = "roadlink_way"
        elif section_bearing is not None:
            direction, source = section_bearing, "linear_section"
        else:
            direction, source = None, None
        counted_roadlink = (
            None
            if way not in (1, -1) or roadlink_bearing is None
            else (roadlink_bearing if way == 1 else _reverse(roadlink_bearing))
        )
        difference = angle_difference(counted_roadlink, section_bearing)
        lon, lat = _wkt_point(cp.get("punctual_position"))
        values = {
            "count_point_id": int(cp["id"]),
            "count_point_name": cp.get("count_point_name"),
            "station_name": cp.get("station_name"),
            "channel_code": cp.get("channel_code"),
            "op_road_name": cp.get("op_road_name"),
            "op_direction": cp.get("op_direction"),
            "op_destination": cp.get("op_destination"),
            "lane_number": cp.get("lane_number"),
            "meas_roadlink_way": way,
            "roadlink_number": link.get("NUMERO"),
            "roadlink_nature": link.get("NATURE"),
            "roadlink_lanes": link.get("NB_VOIES"),
            "realtime_measure_source_id": cp.get("realtime_measure_source_id"),
            "suppressed": cp.get("suppressed"),
            "with_model": cp.get("with_model"),
            "v95_kmh": cp.get("v95"),
            "lon": lon,
            "lat": lat,
            "x_3035": float(shapely.get_x(point)),
            "y_3035": float(shapely.get_y(point)),
            "direction_bearing_deg": direction,
            "direction_source": source,
            "roadlink_counted_bearing_deg": counted_roadlink,
            "section_bearing_deg": section_bearing,
            "direction_check_deg": difference,
            "meas_sources": json.dumps(cp.get("meas_sources") or [], sort_keys=True),
        }
        for name in _STATION_COLUMNS:
            rows[name].append(values[name])
    return pa.table(
        {
            name: pa.array(rows[name], type=kind)
            for name, kind in _STATION_COLUMNS.items()
        }
    )


_STATION_COLUMNS: dict[str, pa.DataType] = {
    "count_point_id": pa.int64(),
    "count_point_name": pa.string(),
    "station_name": pa.string(),
    "channel_code": pa.string(),
    "op_road_name": pa.string(),
    "op_direction": pa.string(),
    "op_destination": pa.string(),
    "lane_number": pa.int64(),
    "meas_roadlink_way": pa.int64(),
    "roadlink_number": pa.string(),
    "roadlink_nature": pa.string(),
    "roadlink_lanes": pa.int64(),
    "realtime_measure_source_id": pa.int64(),
    "suppressed": pa.bool_(),
    "with_model": pa.bool_(),
    "v95_kmh": pa.float64(),
    "lon": pa.float64(),
    "lat": pa.float64(),
    "x_3035": pa.float64(),
    "y_3035": pa.float64(),
    "direction_bearing_deg": pa.float64(),
    "direction_source": pa.string(),
    "roadlink_counted_bearing_deg": pa.float64(),
    "section_bearing_deg": pa.float64(),
    "direction_check_deg": pa.float64(),
    "meas_sources": pa.string(),
}


def _wkt_point(text: str | None) -> tuple[float | None, float | None]:
    if not text:
        return None, None
    point = shapely.from_wkt(text)
    return float(shapely.get_x(point)), float(shapely.get_y(point))


def fetch_count_points(client: httpx.Client, cfg: AvatarConfig, target: Path) -> list:
    """Operator count points from the API, cached as raw JSON with its date."""
    url = f"{cfg.api_url.rstrip('/')}/operator/{cfg.operator_id}"
    response = client.get(url, params={"include_count_points": "true"})
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, dict) or "count_points" not in payload:
        raise ValueError("unexpected operator response: no count_points")
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(target.name + ".part")
    temporary.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    replace_with_retry(temporary, target)
    target.with_suffix(".meta.json").write_text(
        json.dumps(
            {
                "url": url,
                "operator_id": cfg.operator_id,
                "operator_name": payload.get("name"),
                "count_points": len(payload["count_points"]),
                "downloaded_at": datetime.now(timezone.utc).isoformat(
                    timespec="seconds"
                ),
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    return payload["count_points"]


# ---------------------------------------------------------------------------
# Cleaning


def raw_files(raw_dir: Path) -> list[Path]:
    """Complete downloads: CSVs whose sidecar records the same size."""
    files = []
    for sidecar in sorted(raw_dir.glob("*/*.json")):
        target = sidecar.with_suffix(".csv")
        if not target.is_file():
            continue
        meta = json.loads(sidecar.read_text(encoding="utf-8"))
        if meta.get("bytes") == target.stat().st_size:
            files.append(target)
    return files


def clean_measures(
    con: duckdb.DuckDBPyConnection,
    files: Sequence[Path],
    output: Path,
    *,
    max_speed_kmh: float,
    usable_codes: Sequence[str],
) -> dict[str, int]:
    """Write one row per point and six-minute interval, with usability flags.

    A speed is usable when present, above 0, at most ``max_speed_kmh``, not
    flagged reconstructed and graded with an original-value code (A-D). Flows
    follow the same rule with their own flags. No row is dropped.
    """
    if not files:
        raise ValueError("no complete AVATAR downloads to clean")
    paths = "[" + ", ".join(_sql_text(_sql_path(path)) for path in files) + "]"
    codes = ", ".join(_sql_text(code) for code in usable_codes)
    con.execute(
        f"""CREATE OR REPLACE TEMP VIEW avatar_raw AS
        SELECT * FROM read_csv({paths}, delim = ';', header = true,
                               all_varchar = true, union_by_name = true)"""
    )
    columns = {row[0] for row in con.execute("DESCRIBE avatar_raw").fetchall()}

    def column(name: str) -> str:
        return f'"{name}"' if name in columns else "NULL"

    con.execute(
        f"""CREATE OR REPLACE TEMP VIEW avatar_typed AS
        SELECT try_cast(count_point_id AS BIGINT) AS count_point_id,
               measure_datetime,
               try_cast(measure_datetime AS TIMESTAMPTZ) AS measure_start_utc,
               try_strptime(left(measure_datetime, 19), '%Y-%m-%dT%H:%M:%S')
                   AS measure_start_local,
               try_cast({column("flow[veh/h]")} AS INTEGER) AS flow_veh_h,
               try_cast({column("flow_trucks[veh/h]")} AS INTEGER)
                   AS flow_trucks_veh_h,
               try_cast({column("speed[km/h]")} AS DOUBLE) AS speed_kmh,
               nullif(trim({column("flow_confidence")}), '') AS flow_confidence,
               try_cast({column("flow_predicted")} AS INTEGER) = 1
                   AS flow_predicted,
               nullif(trim({column("flow_trucks_confidence")}), '')
                   AS flow_trucks_confidence,
               try_cast({column("flow_trucks_predicted")} AS INTEGER) = 1
                   AS flow_trucks_predicted,
               nullif(trim({column("speed_confidence")}), '') AS speed_confidence,
               try_cast({column("speed_predicted")} AS INTEGER) = 1
                   AS speed_predicted
        FROM avatar_raw"""
    )
    invalid = con.execute(
        """SELECT count(*) FROM avatar_typed
           WHERE count_point_id IS NULL OR measure_start_utc IS NULL
              OR measure_start_local IS NULL"""
    ).fetchone()[0]
    if invalid:
        raise ValueError(f"{invalid} AVATAR rows lack a point id or a valid timestamp")
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(output.stem + ".tmp.parquet")
    try:
        con.execute(
            f"""COPY (
            WITH flagged AS (
                SELECT count_point_id, measure_start_utc, measure_start_local,
                       (CASE WHEN substr(measure_datetime, 20, 1) = '-'
                             THEN -1 ELSE 1 END
                        * (try_cast(substr(measure_datetime, 21, 2) AS INTEGER) * 60
                           + try_cast(substr(measure_datetime, 24, 2) AS INTEGER))
                       )::SMALLINT AS utc_offset_minutes,
                       flow_veh_h, flow_trucks_veh_h, speed_kmh::FLOAT AS speed_kmh,
                       flow_confidence, flow_predicted,
                       flow_trucks_confidence, flow_trucks_predicted,
                       speed_confidence, speed_predicted,
                       coalesce(speed_kmh > 0 AND speed_kmh <= {max_speed_kmh!r}
                                AND NOT coalesce(speed_predicted, TRUE)
                                AND speed_confidence IN ({codes}), FALSE)
                           AS speed_usable,
                       coalesce(flow_veh_h >= 0 AND NOT coalesce(flow_predicted, TRUE)
                                AND flow_confidence IN ({codes}), FALSE)
                           AS flow_usable
                FROM avatar_typed
            )
            SELECT * FROM flagged
            QUALIFY row_number() OVER (
                PARTITION BY count_point_id, measure_start_utc
                ORDER BY speed_usable DESC, flow_usable DESC
            ) = 1
            ORDER BY count_point_id, measure_start_utc
        ) TO {_sql_text(_sql_path(temporary))} (FORMAT parquet, COMPRESSION zstd)"""
        )
        replace_with_retry(temporary, output)
    finally:
        temporary.unlink(missing_ok=True)
    written = _sql_text(_sql_path(output))
    total, unique = con.execute(
        f"""SELECT (SELECT count(*) FROM avatar_typed),
                   (SELECT count(*) FROM read_parquet({written}))"""
    ).fetchone()
    return {"files": len(files), "rows_read": int(total), "rows_kept": int(unique)}


# ---------------------------------------------------------------------------
# Matching to directed pilot car edges


def load_edges(
    con: duckdb.DuckDBPyConnection,
    edges: Path,
    costs: Path,
    network: NetworkConfig,
    highways: Sequence[str],
) -> tuple[pa.Table, np.ndarray]:
    """Directed car edges of ``highways`` with limit and cruising speed (8.1).

    Cruising speed is recovered from the current costs: the edge time minus the
    control and junction delays of section 8.1, which ``costs`` adds to the
    running time at the fitted cruising speed.
    """
    delays = network.car_speed.delays
    classes = ", ".join(_sql_text(highway) for highway in highways)
    table = con.execute(
        f"""WITH classified AS (
            SELECT e.edge_key, e.highway, e.lanes, e.oneway, e.length_m,
                   e.maxspeed_kmh, e.geometry_wkb, e.signal_count, e.stop_count,
                   e.give_way_count, e.crossing_count, e.mini_roundabout_count,
                   e.to_degree, c.time_s, c.is_urban,
                   CASE WHEN e.speed_context IN ('urban', 'rural', 'zone30', 'motorway')
                        THEN e.speed_context
                        WHEN c.is_urban THEN 'urban' ELSE 'rural' END
                       AS resolved_context
            FROM read_parquet({_sql_text(_sql_path(edges))}) e
            JOIN read_parquet({_sql_text(_sql_path(costs))}) c USING (edge_key)
            WHERE e.mode = 'car' AND e.highway IN ({classes})
        ), timed AS (
            SELECT *,
                   coalesce(maxspeed_kmh,
                            {_default_speed_expression(network.car_speed)})
                       AS model_limit_kmh,
                   coalesce(signal_count, 0) * {delays.signal_s!r}
                   + coalesce(stop_count, 0) * {delays.stop_s!r}
                   + coalesce(give_way_count, 0) * {delays.give_way_s!r}
                   + coalesce(crossing_count, 0) * {delays.crossing_s!r}
                   + coalesce(mini_roundabout_count, 0) * {delays.mini_roundabout_s!r}
                   + CASE WHEN to_degree >= {delays.degree_threshold}
                          THEN {delays.at_to_node_s!r} ELSE 0 END AS delay_s
            FROM classified
        )
        SELECT edge_key, highway, lanes, oneway, length_m::DOUBLE AS length_m,
               is_urban, model_limit_kmh::DOUBLE AS model_limit_kmh,
               CASE WHEN time_s - delay_s > 0
                    THEN 3.6 * length_m / (time_s - delay_s) END::DOUBLE
                   AS cruising_kmh,
               geometry_wkb
        FROM timed ORDER BY edge_key"""
    ).to_arrow_table()
    if not len(table):
        raise ValueError("no car edges of the matching classes")
    geometries = shapely.from_wkb(table["geometry_wkb"].to_pylist())
    return table.drop(["geometry_wkb"]), geometries


def match_stations(
    stations: pa.Table,
    edges: pa.Table,
    geometries: np.ndarray,
    *,
    max_distance_m: float,
    max_bearing_difference_deg: float,
    half_window_m: float,
    positional_max_distance_m: float,
    positional_min_distance_ratio: float,
) -> pa.Table:
    """One directed edge per station.

    Statuses:

    - ``directional``: nearest edge whose local bearing agrees with the counted
      direction;
    - ``positional``: no counted direction, but the point lies on one
      carriageway: the nearest edge is within ``positional_max_distance_m`` and
      the nearest edge running the other way is at least
      ``positional_min_distance_ratio`` times farther (or absent). AVATAR places
      each point on its counted carriageway: the report checks this on points
      whose direction is known (``nearest_agrees``);
    - ``road_only``: no counted direction and no clear carriageway (e.g. both
      directions on one OSM way): nearest edge, direction unknown;
    - ``opposite_only``: edges nearby, none in the counted direction;
    - ``unmatched``: no edge within ``max_distance_m``.

    Among edges in the chosen direction, a link (``*_link``) is preferred for a
    point on a slip road (BD TOPO nature "Bretelle") and a main carriageway
    otherwise; ``link_mismatch`` records when that preference could not hold.
    ``position_conflict`` marks a point whose counted carriageway is missing or
    more than ``positional_max_distance_m`` away while an edge running the
    other way is nearer; ``sibling_conflict`` marks points of one station with
    different destinations matched to the same edge.
    """
    tree = STRtree(geometries)
    highway = np.asarray(edges["highway"].to_pylist(), dtype=object)
    is_link = np.array([str(value).endswith("_link") for value in highway])
    columns: dict[str, list] = {name: [] for name in _MATCH_COLUMNS}
    station_rows = stations.to_pylist()
    for row in station_rows:
        point = shapely.points(row["x_3035"], row["y_3035"])
        candidates = tree.query(point, predicate="dwithin", distance=max_distance_m)
        distances = shapely.distance(geometries[candidates], point)
        direction = row["direction_bearing_deg"]
        bearings = [
            bearing_at(geometries[index], point, half_window_m) for index in candidates
        ]
        chosen = None
        status = "unmatched"
        link_mismatch = nearest_agrees = position_conflict = None
        reference = direction
        if len(candidates):
            nearest = min(
                range(len(candidates)), key=lambda i: (distances[i], candidates[i])
            )
            nearest_bearing = bearings[nearest]
            if direction is not None:
                nearest_agrees = (
                    angle_difference(direction, nearest_bearing)
                    <= max_bearing_difference_deg
                )
            else:
                opposite = [
                    distances[i]
                    for i in range(len(candidates))
                    if (angle_difference(nearest_bearing, bearings[i]) or 0) > 135
                ]
                closest_opposite = min(opposite) if opposite else None
                if (
                    nearest_bearing is not None
                    and distances[nearest] <= positional_max_distance_m
                    and (
                        closest_opposite is None
                        or closest_opposite
                        >= positional_min_distance_ratio * max(distances[nearest], 0.5)
                    )
                ):
                    reference = nearest_bearing
            if reference is None:
                status = "road_only"
                pool = list(range(len(candidates)))
            else:
                gaps = [angle_difference(reference, value) for value in bearings]
                pool = [
                    i
                    for i, gap in enumerate(gaps)
                    if gap is not None and gap <= max_bearing_difference_deg
                ]
                if direction is not None:
                    status = "directional" if pool else "opposite_only"
                else:
                    status = "positional"
            if pool:
                nature = row.get("roadlink_nature")
                wants_link = nature == "Bretelle"
                same_kind = [i for i in pool if is_link[candidates[i]] == wants_link]
                if nature is not None:
                    link_mismatch = not same_kind
                ranked = same_kind or pool
                chosen = min(ranked, key=lambda i: (distances[i], candidates[i]))
        if nearest_agrees is not None:
            position_conflict = not nearest_agrees and (
                chosen is None or distances[chosen] > positional_max_distance_m
            )
        columns["count_point_id"].append(row["count_point_id"])
        columns["match_status"].append(status)
        columns["candidates"].append(int(len(candidates)))
        columns["link_mismatch"].append(link_mismatch)
        columns["nearest_agrees"].append(nearest_agrees)
        columns["position_conflict"].append(position_conflict)
        if chosen is None:
            for name in _EDGE_FIELDS:
                columns[name].append(None)
            columns["distance_m"].append(None)
            columns["bearing_difference_deg"].append(None)
            continue
        index = int(candidates[chosen])
        columns["edge_key"].append(edges["edge_key"][index].as_py())
        columns["highway"].append(highway[index])
        columns["edge_lanes"].append(edges["lanes"][index].as_py())
        columns["model_limit_kmh"].append(edges["model_limit_kmh"][index].as_py())
        columns["cruising_kmh"].append(edges["cruising_kmh"][index].as_py())
        columns["is_urban"].append(edges["is_urban"][index].as_py())
        columns["distance_m"].append(float(distances[chosen]))
        columns["bearing_difference_deg"].append(
            angle_difference(reference, bearings[chosen])
        )
    columns["sibling_conflict"] = _sibling_conflicts(station_rows, columns["edge_key"])
    return pa.table(
        {
            name: pa.array(columns[name], type=kind)
            for name, kind in _MATCH_COLUMNS.items()
        }
    )


def _sibling_conflicts(rows: list[dict], edge_keys: list[str | None]) -> list[bool]:
    """Points of one station with different destinations on the same edge."""
    destinations: dict[tuple[str, str], set[str]] = {}
    for row, key in zip(rows, edge_keys, strict=True):
        station = row.get("station_name")
        target = row.get("op_destination")
        if key is None or station is None or target is None:
            continue
        destinations.setdefault((station, key), set()).add(target)
    return [
        key is not None
        and len(destinations.get((row.get("station_name"), key), ())) > 1
        for row, key in zip(rows, edge_keys, strict=True)
    ]


_EDGE_FIELDS = (
    "edge_key",
    "highway",
    "edge_lanes",
    "model_limit_kmh",
    "cruising_kmh",
    "is_urban",
)
_MATCH_COLUMNS: dict[str, pa.DataType] = {
    "count_point_id": pa.int64(),
    "match_status": pa.string(),
    "edge_key": pa.string(),
    "highway": pa.string(),
    "distance_m": pa.float64(),
    "bearing_difference_deg": pa.float64(),
    "edge_lanes": pa.string(),
    "model_limit_kmh": pa.float64(),
    "cruising_kmh": pa.float64(),
    "is_urban": pa.bool_(),
    "link_mismatch": pa.bool_(),
    "nearest_agrees": pa.bool_(),
    "position_conflict": pa.bool_(),
    "sibling_conflict": pa.bool_(),
    "candidates": pa.int64(),
}


# ---------------------------------------------------------------------------
# Report


def _md_table(headers: Sequence[str], rows: Sequence[Sequence], right: set[int]) -> str:
    align = ["---:" if i in right else "---" for i in range(len(headers))]
    lines = ["| " + " | ".join(headers) + " |", "| " + " | ".join(align) + " |"]
    for row in rows:
        lines.append("| " + " | ".join(_fmt(value) for value in row) + " |")
    return "\n".join(lines)


def _fmt(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, float):
        if math.isnan(value):
            return ""
        return f"{value:,.1f}"
    if isinstance(value, int) and not isinstance(value, bool):
        return f"{value:,}"
    return str(value).replace("|", "/")


def _pct(value: float | None) -> str:
    return "" if value is None else f"{100 * value:.1f}%"


def write_report(
    con: duckdb.DuckDBPyConnection,
    *,
    cfg: AvatarConfig,
    stations: Path,
    measures: Path,
    matches: Path,
    output: Path,
    download_summary: dict | None = None,
) -> None:
    """Aggregate coverage and matching diagnostics; no six-minute values."""
    s, m, e = (_sql_text(_sql_path(path)) for path in (stations, measures, matches))
    con.execute(
        f"""CREATE OR REPLACE TEMP TABLE avatar_period AS
        SELECT ((epoch(timezone('Europe/Paris',
                    TIMESTAMP '{cfg.period_end + timedelta(days=1)} 00:00:00'))
               - epoch(timezone('Europe/Paris',
                    TIMESTAMP '{cfg.period_start} 00:00:00'))) / 360)::BIGINT
               AS expected_intervals"""
    )
    expected = con.execute("SELECT expected_intervals FROM avatar_period").fetchone()[0]
    con.execute(
        f"""CREATE OR REPLACE TEMP TABLE avatar_station_stats AS
        SELECT count_point_id,
               count(*) AS rows,
               count(speed_kmh) AS speed_values,
               count(*) FILTER (WHERE speed_usable) AS speed_usable,
               count(*) FILTER (WHERE speed_predicted) AS speed_reconstructed,
               count(*) FILTER (WHERE flow_usable) AS flow_usable,
               count(DISTINCT strftime(measure_start_local, '%Y-%m'))
                   FILTER (WHERE speed_usable) AS months_with_speed,
               {
            ", ".join(
                f"count(*) FILTER (WHERE speed_confidence = '{code}') AS q_{code}"
                for code in QUALITY_CODES
            )
        }
        FROM read_parquet({m}) GROUP BY count_point_id"""
    )
    quality_columns = ", ".join(
        f"coalesce(a.q_{code}, 0) AS q_{code}" for code in QUALITY_CODES
    )
    con.execute(
        f"""CREATE OR REPLACE TEMP TABLE avatar_all AS
        SELECT s.*, t.match_status, t.edge_key, t.highway, t.distance_m,
               t.bearing_difference_deg, t.edge_lanes, t.model_limit_kmh,
               t.cruising_kmh, t.link_mismatch, t.nearest_agrees,
               t.position_conflict, t.sibling_conflict,
               coalesce(a.rows, 0) AS rows,
               coalesce(a.speed_values, 0) AS speed_values,
               coalesce(a.speed_usable, 0) AS speed_usable,
               coalesce(a.speed_reconstructed, 0) AS speed_reconstructed,
               coalesce(a.flow_usable, 0) AS flow_usable,
               coalesce(a.months_with_speed, 0) AS months_with_speed,
               {quality_columns}
        FROM read_parquet({s}) s
        LEFT JOIN read_parquet({e}) t USING (count_point_id)
        LEFT JOIN avatar_station_stats a USING (count_point_id)"""
    )
    total = con.execute("SELECT count(*) FROM avatar_all").fetchone()[0]
    with_speed = con.execute(
        "SELECT count(*) FROM avatar_all WHERE speed_usable > 0"
    ).fetchone()[0]
    lines = [
        "# AVATAR station speeds (Gironde pilot)",
        "",
        "Generated by `python -m mobgrid.osm.avatar report`. Public corrected "
        "series of AVATAR (Cerema), reusable for publication (Cerema, 7 December "
        "2026); operator DIR Atlantique. Aggregates only: the six-minute series "
        "stay under `data/raw` and `data/interim`.",
        "",
        f"- Period: {cfg.period_start} to {cfg.period_end}, Europe/Paris; "
        f"{expected:,} six-minute intervals per point.",
        f"- Count points of operator {cfg.operator_id} inside the pilot boundary: "
        f"{total:,}; with at least one usable speed: {with_speed:,}.",
        "- A speed is usable when present, above 0 and at most "
        f"{cfg.max_speed_kmh:g} km/h, not flagged reconstructed "
        "(`speed_predicted` = 0) and graded "
        + "/".join(cfg.usable_confidence_codes)
        + ". AVATAR grades original values A to D by their deviation from its "
        "forecast (A below 5% of the sample maximum, B 5-10%, C 10-25%, D above "
        '25%, "exceptional event suspected"); E to I mark values that were '
        "missing (E) or filtered (F zero, G constant, H excessive, I low "
        "cumulative confidence) and are reconstructed.",
    ]
    if download_summary:
        lines.append(
            f"- Last download run: {download_summary.get('planned', 0):,} requests "
            f"planned, {download_summary.get('downloaded', 0):,} downloaded, "
            f"{download_summary.get('skipped', 0):,} already complete."
        )
    lines += ["", "## Direction attributes", ""]
    direction_rows = con.execute(
        """SELECT coalesce(direction_source, 'none') AS source,
                  coalesce(CAST(meas_roadlink_way AS VARCHAR), 'null') AS way,
                  count(*) AS points,
                  count(*) FILTER (WHERE speed_usable > 0) AS with_speed
           FROM avatar_all GROUP BY ALL ORDER BY 1, 2"""
    ).fetchall()
    lines.append(
        "The counted direction comes from the BD TOPO road link carrying the "
        "point, reversed when `meas_roadlink_way` is -1; without it, from the "
        "orientation of the point's `linear_section`."
    )
    lines.append("")
    lines.append(
        _md_table(
            ["Direction source", "meas_roadlink_way", "Points", "With usable speed"],
            direction_rows,
            {2, 3},
        )
    )
    agree = con.execute(
        """SELECT count(direction_check_deg),
                  count(*) FILTER (WHERE direction_check_deg <= 45),
                  quantile_cont(direction_check_deg, 0.5),
                  max(direction_check_deg)
           FROM avatar_all"""
    ).fetchone()
    lines += [
        "",
        f"Where both exist ({agree[0]:,} points), the road-link direction and the "
        f"section orientation agree within 45 degrees for {agree[1]:,}; median "
        f"difference {_fmt(agree[2])} degrees, maximum {_fmt(agree[3])}.",
        "",
        "## Matching to the 2021 pilot network",
        "",
        f"Nearest directed car edge of class {', '.join(cfg.match_highways)} within "
        f"{cfg.match_distance_m:g} m whose local bearing is within "
        f"{cfg.max_bearing_difference_deg:g} degrees of the counted direction "
        "(`directional`); slip-road points prefer link classes, others main "
        "carriageways. Without a counted direction, a point lying on one "
        f"carriageway (nearest edge within {cfg.positional_max_distance_m:g} m, "
        "the nearest edge running the other way at least "
        f"{cfg.positional_min_distance_ratio:g} times farther or absent) takes "
        "that carriageway (`positional`); otherwise the road is known but not "
        "the direction (`road_only`).",
        "",
    ]
    check = con.execute(
        """SELECT count(nearest_agrees), count(*) FILTER (WHERE nearest_agrees),
                  count(nearest_agrees) FILTER (WHERE speed_usable > 0),
                  count(*) FILTER (WHERE nearest_agrees AND speed_usable > 0)
           FROM avatar_all"""
    ).fetchone()
    lines += [
        "Check of the positional rule: on points with a counted direction, the "
        f"nearest edge runs in that direction for {check[1]:,} of {check[0]:,} "
        f"({check[3]:,} of {check[2]:,} among points with usable speeds).",
        "",
    ]
    status_rows = con.execute(
        """SELECT coalesce(op_road_name, '') AS road, match_status,
                  count(*) AS points, count(*) FILTER (WHERE speed_usable > 0),
                  quantile_cont(distance_m, 0.5), max(distance_m),
                  max(bearing_difference_deg),
                  count(*) FILTER (WHERE link_mismatch)
           FROM avatar_all GROUP BY ALL ORDER BY 1, 2"""
    ).fetchall()
    lines.append(
        _md_table(
            [
                "Road",
                "Match status",
                "Points",
                "With usable speed",
                "Median distance (m)",
                "Max distance (m)",
                "Max bearing difference (deg)",
                "Link/carriageway mismatch",
            ],
            status_rows,
            {2, 3, 4, 5, 6, 7},
        )
    )
    conflicts = con.execute(
        """SELECT CAST(count_point_id AS VARCHAR), count_point_name, station_name,
                  coalesce(op_road_name, ''), coalesce(op_destination, ''),
                  match_status, edge_key, distance_m,
                  CASE WHEN position_conflict THEN 'position' ELSE '' END
                  || CASE WHEN position_conflict AND sibling_conflict
                          THEN ', ' ELSE '' END
                  || CASE WHEN sibling_conflict THEN 'sibling' ELSE '' END,
                  speed_usable
           FROM avatar_all WHERE position_conflict OR sibling_conflict
           ORDER BY station_name, count_point_name"""
    ).fetchall()
    lines += [
        "",
        "### Conflicts",
        "",
        "`position`: the counted carriageway is missing or more than "
        f"{cfg.positional_max_distance_m:g} m away while an edge running the other "
        "way is nearer, so the point lies on the other carriageway or its "
        "direction attribute is wrong. "
        "`sibling`: points of one station with different destinations matched to "
        "the same edge. P2 leaves these points out unless resolved.",
        "",
        _md_table(
            [
                "Id",
                "Name",
                "Station",
                "Road",
                "Destination",
                "Match",
                "Edge",
                "Distance (m)",
                "Conflict",
                "Usable speeds",
            ],
            conflicts,
            {7, 9},
        )
        if conflicts
        else "None.",
    ]
    lines += ["", "## Coverage by month (all points with speeds)", ""]
    month_rows = con.execute(
        f"""SELECT strftime(measure_start_local, '%Y-%m') AS month,
                   count(DISTINCT count_point_id) FILTER (WHERE speed_usable)
                       AS points_with_speed,
                   count(*) FILTER (WHERE speed_usable) AS usable,
                   count(speed_kmh) AS speed_values,
                   count(*) FILTER (WHERE speed_predicted) AS reconstructed
            FROM read_parquet({m})
            WHERE count_point_id IN (SELECT count_point_id FROM avatar_all
                                     WHERE speed_usable > 0)
            GROUP BY 1 ORDER BY 1"""
    ).fetchall()
    lines.append(
        _md_table(
            [
                "Month",
                "Points with a usable speed",
                "Usable speeds",
                "Speed values",
                "Share reconstructed",
            ],
            [
                (
                    row[0],
                    row[1],
                    row[2],
                    row[3],
                    _pct(row[4] / row[3] if row[3] else None),
                )
                for row in month_rows
            ],
            {1, 2, 3, 4},
        )
    )
    lines += [
        "",
        "## Points with speeds",
        "",
        "Usable share: usable speeds over the six-minute intervals of the period. "
        "Reconstructed share and quality codes: over the speed values present.",
        "",
    ]
    station_rows = con.execute(
        f"""SELECT CAST(count_point_id AS VARCHAR), count_point_name,
                   coalesce(op_road_name, ''),
                   coalesce(op_destination, ''), match_status, highway,
                   distance_m, model_limit_kmh, months_with_speed,
                   speed_usable / {expected}::DOUBLE,
                   CASE WHEN speed_values > 0
                        THEN speed_reconstructed / speed_values::DOUBLE END,
                   {
            ", ".join(
                f"CASE WHEN speed_values > 0 THEN q_{code} / speed_values::DOUBLE END"
                for code in ("A", "B", "C", "D")
            )
        },
                   CASE WHEN speed_values > 0 THEN
                       ({" + ".join(f"q_{code}" for code in "EFGHI")})
                       / speed_values::DOUBLE END
            FROM avatar_all WHERE speed_values > 0
            ORDER BY op_road_name, count_point_name, count_point_id"""
    ).fetchall()
    lines.append(
        _md_table(
            [
                "Id",
                "Name",
                "Road",
                "Destination",
                "Match",
                "Edge class",
                "Distance (m)",
                "Model limit (km/h)",
                "Months with speed",
                "Usable share",
                "Reconstructed",
                "A",
                "B",
                "C",
                "D",
                "E-I",
            ],
            [(*row[:9], *(_pct(value) for value in row[9:])) for row in station_rows],
            set(range(6, 16)),
        )
    )
    without = con.execute(
        """SELECT coalesce(op_road_name, ''), count(*) FROM avatar_all
           WHERE speed_values = 0 GROUP BY 1 ORDER BY 1"""
    ).fetchall()
    lines += [
        "",
        "## Points without speed values",
        "",
        _md_table(["Road", "Points"], without, {1}),
        "",
        "## Quality codes and reconstruction flags",
        "",
    ]
    cross = con.execute(
        f"""SELECT coalesce(speed_confidence, '(none)'),
                   coalesce(CAST(speed_predicted AS VARCHAR), '(none)'),
                   count(*)
            FROM read_parquet({m}) WHERE speed_kmh IS NOT NULL
            GROUP BY 1, 2 ORDER BY 1, 2"""
    ).fetchall()
    lines.append(
        _md_table(["Speed quality code", "speed_predicted", "Values"], cross, {2})
    )
    lines.append("")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text("\n".join(lines), encoding="utf-8")


# ---------------------------------------------------------------------------
# Command line


@dataclass(frozen=True)
class _Paths:
    root: Path
    edges: Path
    costs: Path
    boundary: Path
    raw_dir: Path
    countpoints: Path
    output_dir: Path
    report: Path
    log_dir: Path


def _paths(args: argparse.Namespace, network: NetworkConfig) -> _Paths:
    cfg = network.avatar
    if cfg is None:
        raise ValueError("config/network.yaml has no avatar section")
    pilot = load_pilot_config(args.pilot_config)
    if cfg.department != pilot.department:
        raise ValueError("AVATAR boundary does not match the pilot department")
    root = args.pilot_config.resolve().parent.parent
    base = root / pilot.paths["base"] / "network" / str(cfg.state) / "pilot"
    raw = root / cfg.raw_directory
    return _Paths(
        root=root,
        edges=base / "edges.parquet",
        costs=base / "car_costs.parquet",
        boundary=root / cfg.boundary_path,
        raw_dir=raw / "fixed_measures",
        countpoints=raw / "countpoints" / f"operator_{cfg.operator_id}.json",
        output_dir=root / cfg.output_directory,
        report=root / cfg.report_path,
        log_dir=root / cfg.log_directory,
    )


def _client(cfg: AvatarConfig) -> httpx.Client:
    return httpx.Client(
        timeout=httpx.Timeout(cfg.request_timeout_s, connect=60.0),
        headers={"User-Agent": "phd_model (ENTPE) AVATAR pilot download"},
        follow_redirects=True,
    )


def _load_boundary(con: duckdb.DuckDBPyConnection, path: Path) -> object:
    rows = con.execute(
        "SELECT geometry_wkb FROM read_parquet(?)", [str(path)]
    ).fetchall()
    if len(rows) != 1:
        raise ValueError("pilot boundary must contain exactly one polygon")
    return shapely.from_wkb(bytes(rows[0][0]))


def run_stations(con, cfg: AvatarConfig, paths: _Paths, *, refresh: bool) -> Path:
    if refresh or not paths.countpoints.is_file():
        with _client(cfg) as client:
            count_points = fetch_count_points(client, cfg, paths.countpoints)
    else:
        count_points = json.loads(paths.countpoints.read_text(encoding="utf-8"))[
            "count_points"
        ]
    boundary = _load_boundary(con, paths.boundary)
    table = station_table(con, count_points, boundary, cfg.bearing_half_window_m)
    if not len(table):
        raise ValueError("no count point inside the pilot boundary")
    output = paths.output_dir / STATIONS_FILE
    output.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(table, output)
    logger.info(
        "%s of %s count points inside the boundary -> %s",
        len(table),
        len(count_points),
        output,
    )
    return output


def run_download(
    cfg: AvatarConfig,
    paths: _Paths,
    *,
    points: Sequence[int] | None,
    months: Sequence[str] | None,
) -> dict[str, int]:
    stations = pq.read_table(
        paths.output_dir / STATIONS_FILE, columns=["count_point_id"]
    )
    ids = stations["count_point_id"].to_pylist()
    if points:
        unknown = set(points) - set(ids)
        if unknown:
            raise ValueError(f"points outside the station table: {sorted(unknown)}")
        ids = list(points)
    with _client(cfg) as client:
        summary = download_measures(client, cfg, ids, paths.raw_dir, months=months)
    (paths.output_dir / "download_summary.json").write_text(
        json.dumps(summary, indent=2) + "\n", encoding="utf-8"
    )
    logger.info("download: %s", summary)
    return summary


def run_clean(con, cfg: AvatarConfig, paths: _Paths) -> dict[str, int]:
    files = raw_files(paths.raw_dir)
    summary = clean_measures(
        con,
        files,
        paths.output_dir / MEASURES_FILE,
        max_speed_kmh=cfg.max_speed_kmh,
        usable_codes=cfg.usable_confidence_codes,
    )
    logger.info("clean: %s", summary)
    return summary


def run_match(con, cfg: AvatarConfig, network: NetworkConfig, paths: _Paths) -> Path:
    stations = pq.read_table(paths.output_dir / STATIONS_FILE)
    edges, geometries = load_edges(
        con, paths.edges, paths.costs, network, cfg.match_highways
    )
    table = match_stations(
        stations,
        edges,
        geometries,
        max_distance_m=cfg.match_distance_m,
        max_bearing_difference_deg=cfg.max_bearing_difference_deg,
        half_window_m=cfg.bearing_half_window_m,
        positional_max_distance_m=cfg.positional_max_distance_m,
        positional_min_distance_ratio=cfg.positional_min_distance_ratio,
    )
    output = paths.output_dir / MATCHES_FILE
    pq.write_table(table, output)
    (paths.output_dir / "station_edges.json").write_text(
        json.dumps(
            {
                "edges": _file_signature(paths.edges),
                "costs": _file_signature(paths.costs),
                "stations": _file_signature(paths.output_dir / STATIONS_FILE),
                "config": cfg.model_dump(mode="json"),
            },
            indent=2,
            default=str,
        )
        + "\n",
        encoding="utf-8",
    )
    counts = {}
    for status in table["match_status"].to_pylist():
        counts[status] = counts.get(status, 0) + 1
    logger.info("match: %s -> %s", counts, output)
    return output


def run_report(con, cfg: AvatarConfig, paths: _Paths) -> Path:
    summary_path = paths.output_dir / "download_summary.json"
    summary = (
        json.loads(summary_path.read_text(encoding="utf-8"))
        if summary_path.is_file()
        else None
    )
    write_report(
        con,
        cfg=cfg,
        stations=paths.output_dir / STATIONS_FILE,
        measures=paths.output_dir / MEASURES_FILE,
        matches=paths.output_dir / MATCHES_FILE,
        output=paths.report,
        download_summary=summary,
    )
    logger.info("report -> %s", paths.report)
    return paths.report


def main(argv: list[str] | None = None) -> int:
    """Run one AVATAR step, or all of them in order (section 12)."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "step", choices=("stations", "download", "clean", "match", "report", "all")
    )
    parser.add_argument(
        "--network-config", type=Path, default=Path("config/network.yaml")
    )
    parser.add_argument("--pilot-config", type=Path, default=Path("config/pilot.yaml"))
    parser.add_argument(
        "--refresh-stations",
        action="store_true",
        help="download the operator's count points again",
    )
    parser.add_argument(
        "--points",
        type=lambda text: [int(value) for value in text.split(",") if value],
        help="download only these count point ids (comma separated)",
    )
    parser.add_argument(
        "--months",
        type=lambda text: [value for value in text.split(",") if value],
        help="download only these months, e.g. 2024-03 (comma separated)",
    )
    args = parser.parse_args(argv)
    network = load_network_config(args.network_config)
    paths = _paths(args, network)
    cfg = network.avatar
    assert cfg is not None
    paths.log_dir.mkdir(parents=True, exist_ok=True)
    paths.output_dir.mkdir(parents=True, exist_ok=True)
    handler = logging.FileHandler(
        paths.log_dir / f"{date.today()}_avatar_{args.step}.log", encoding="utf-8"
    )
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    console = logging.StreamHandler()
    console.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
    logger.addHandler(handler)
    logger.addHandler(console)
    logger.setLevel(logging.INFO)
    con = open_connection()
    try:
        con.execute("LOAD spatial")
        steps = (
            ("stations", "download", "clean", "match", "report")
            if args.step == "all"
            else (args.step,)
        )
        for step in steps:
            if step == "stations":
                run_stations(con, cfg, paths, refresh=args.refresh_stations)
            elif step == "download":
                run_download(cfg, paths, points=args.points, months=args.months)
            elif step == "clean":
                run_clean(con, cfg, paths)
            elif step == "match":
                run_match(con, cfg, network, paths)
            else:
                run_report(con, cfg, paths)
    except Exception:
        logger.exception("AVATAR %s failed", args.step)
        raise
    finally:
        con.close()
        logger.removeHandler(handler)
        logger.removeHandler(console)
        handler.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
