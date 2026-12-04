"""Match radar-car spot speeds to pilot car segments (sections 8.1 and 12)."""

from __future__ import annotations

import argparse
import hashlib
import logging
import time as clock
from datetime import date, time
from pathlib import Path

import duckdb
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import shapely
from acquire.manifest import load_manifest
from common.config import load_pilot_config
from common.duckdb_io import open_connection
from shapely import STRtree

from mobgrid.osm import speeds
from mobgrid.osm.config import NetworkConfig, load_network_config
from mobgrid.osm.costs import (
    _CAR_BUILD_VERSION,
    _checkpoint_matches,
    _file_signature,
    _save_checkpoint,
)
from mobgrid.osm.speeds import (
    _default_speed_expression,
    _realism_factor_expression,
    _sql_path,
    _sql_text,
)

logger = logging.getLogger(__name__)


def match_points(
    edges: np.ndarray, points: np.ndarray, max_distance: float
) -> np.ndarray:
    """Find nearest segment in metres, breaking ties by sorted edge key (8.1)."""
    result = np.full(len(points), -1, dtype=np.int64)
    if not len(points) or not len(edges):
        return result
    pairs, distances = STRtree(edges).query_nearest(
        points, max_distance=max_distance, return_distance=True, all_matches=True
    )
    order = np.lexsort((pairs[1], distances, pairs[0]))
    pairs = pairs[:, order]
    _, first = np.unique(pairs[0], return_index=True)
    result[pairs[0, first]] = pairs[1, first]
    return result


def read_measurements(
    con: duckdb.DuckDBPyConnection,
    csv: Path,
    delimiter: str,
    periods: tuple[tuple[time, time], ...],
    bounds: tuple[float, float, float, float] | None = None,
) -> pa.Table:
    """Read off-peak radar observations in WGS84 and km/h (8.1)."""
    con.execute(
        f"""CREATE OR REPLACE TEMP VIEW radar_csv AS
        SELECT try_cast(replace(date, 'T', ' ') AS TIMESTAMP) AS stamp,
               try_cast(split_part(position, ' ', 1) AS DOUBLE) AS lat,
               try_cast(split_part(position, ' ', 2) AS DOUBLE) AS lon,
               try_cast(mesure AS INTEGER) AS mesure,
               try_cast(limite AS INTEGER) AS limite
        FROM read_csv('{_sql_path(csv)}', delim = {_sql_text(delimiter)},
                      all_varchar = true)""",
    )
    invalid, invalid_coordinates = con.execute(
        """SELECT count(*) FILTER (
                   WHERE stamp IS NULL OR mesure IS NULL OR limite IS NULL
                      OR mesure < 0 OR limite <= 0),
                  count(*) FILTER (
                   WHERE lat IS NULL OR lon IS NULL
                      OR NOT isfinite(lat) OR NOT isfinite(lon))
        FROM radar_csv"""
    ).fetchone()
    if invalid:
        raise ValueError(f"{csv}: {invalid} invalid timestamps or speeds")
    if invalid_coordinates:
        logger.warning("%s: excluded %s invalid coordinates", csv, invalid_coordinates)
    peak_sql = " OR ".join(
        f"(cast(stamp AS TIME) >= TIME '{start.isoformat()}' AND "
        f"cast(stamp AS TIME) < TIME '{end.isoformat()}')"
        for start, end in periods
    )
    bbox = ""
    params: list[float] = []
    if bounds is not None:
        minx, miny, maxx, maxy = bounds
        bbox = "AND lon BETWEEN ? AND ? AND lat BETWEEN ? AND ?"
        params = [minx, maxx, miny, maxy]
    return con.execute(
        f"""SELECT year(stamp)::INTEGER AS year, lat, lon, mesure, limite
        FROM radar_csv
        WHERE NOT (dayofweek(stamp) BETWEEN 1 AND 5 AND ({peak_sql}))
          AND isfinite(lat) AND isfinite(lon) {bbox}""",
        params,
    ).to_arrow_table()


def aggregate_segments(
    con: duckdb.DuckDBPyConnection, matched: list[Path], edges: pa.Table
) -> pa.Table:
    """Aggregate matched spot speeds per physical segment and calendar year (8.1)."""
    con.register("radar_edges", edges)
    return con.execute(
        """WITH grouped AS (
            SELECT segment, year, count(*)::BIGINT AS measurements,
                   quantile_cont(mesure, 0.15)::FLOAT AS p15_kmh,
                   quantile_cont(mesure, 0.5)::FLOAT AS median_kmh,
                   quantile_cont(mesure, 0.85)::FLOAT AS p85_kmh,
                   mode(limite ORDER BY limite)::INTEGER AS radar_limit_kmh,
                   avg((limite = model_limit_kmh)::INTEGER)::FLOAT
                       AS limit_agreement_share
            FROM read_parquet(?) JOIN radar_edges USING (segment)
            GROUP BY segment, year
        )
        SELECT e.*, g.* EXCLUDE (segment)
        FROM grouped g JOIN radar_edges e USING (segment)
        ORDER BY e.segment, g.year""",
        [[str(path) for path in matched]],
    ).to_arrow_table()


def load_segments(
    con: duckdb.DuckDBPyConnection, edges: Path, costs: Path, network: NetworkConfig
) -> tuple[pa.Table, np.ndarray]:
    """Resolve directional limits and sorted physical geometries (8.1)."""
    con.execute(
        f"""CREATE OR REPLACE TEMP TABLE radar_directions AS
        WITH classified AS (
            SELECT e.edge_key, e.way_id, e.highway, e.length_m, e.geometry_wkb,
                   e.maxspeed_kmh, e.oneway, e.speed_context, c.is_urban,
                CASE WHEN e.speed_context IN ('urban', 'rural', 'zone30', 'motorway')
                     THEN e.speed_context
                     WHEN c.is_urban THEN 'urban' ELSE 'rural' END AS resolved_context
            FROM read_parquet('{_sql_path(edges)}') e
            JOIN read_parquet('{_sql_path(costs)}') c USING (edge_key)
            WHERE e.mode = 'car'
        )
        SELECT edge_key, way_id, split_part(edge_key, ':', 2) AS segment_index,
               highway, length_m, is_urban, geometry_wkb,
               maxspeed_kmh IS NULL AS untagged,
               coalesce(maxspeed_kmh, {_default_speed_expression(network.car_speed)})
                   AS model_limit_kmh,
               {_realism_factor_expression(network.car_speed)} AS factor
        FROM classified"""
    )
    missing, extra = con.execute(
        """SELECT
          (SELECT count(*) FROM read_parquet(?) WHERE mode='car') -
          (SELECT count(*) FROM radar_directions),
          (SELECT count(*) - count(DISTINCT edge_key) FROM radar_directions)""",
        [str(edges)],
    ).fetchone()
    if missing or extra:
        raise ValueError("car edges and cost keys are missing or duplicated")
    invalid = con.execute(
        """SELECT count(*) FROM (
            SELECT way_id, segment_index
            FROM radar_directions GROUP BY 1, 2
            HAVING count(DISTINCT model_limit_kmh) != 1
                OR count(DISTINCT coalesce(highway, '')) != 1
                OR count(DISTINCT is_urban) != 1 OR count(*) > 2
        )"""
    ).fetchone()[0]
    if invalid:
        raise ValueError(f"{invalid} physical segments have inconsistent directions")
    table = con.execute(
        """WITH physical AS (
            SELECT min(edge_key) AS first_key, list(edge_key ORDER BY edge_key)
                       AS edge_keys,
                   first(highway ORDER BY edge_key) AS highway,
                   first(is_urban ORDER BY edge_key) AS is_urban,
                   first(length_m ORDER BY edge_key)::FLOAT AS length_m,
                   first(model_limit_kmh ORDER BY edge_key)::FLOAT AS model_limit_kmh,
                   first(model_limit_kmh * factor ORDER BY edge_key)::FLOAT
                       AS cruising_kmh,
                   bool_and(untagged) AS untagged,
                   first(geometry_wkb ORDER BY edge_key) AS geometry_wkb
            FROM radar_directions GROUP BY way_id, segment_index
        )
        SELECT (row_number() OVER (ORDER BY first_key) - 1)::BIGINT AS segment,
               * EXCLUDE (first_key, geometry_wkb),
               geometry_wkb AS geom
        FROM physical ORDER BY first_key"""
    ).to_arrow_table()
    if not len(table):
        raise ValueError("no car segments")
    geometry = shapely.from_wkb(table["geom"].to_pylist())
    return table.drop(["geom"]), geometry


def match_file(
    con: duckdb.DuckDBPyConnection,
    csv: Path,
    delimiter: str,
    periods: tuple[tuple[time, time], ...],
    polygon: object,
    geometries: np.ndarray,
    distance_m: float,
    output: Path,
) -> tuple[int, int]:
    """Select the department and match off-peak points in EPSG:3035 metres (8.1)."""
    points = read_measurements(
        con, csv, delimiter, periods, tuple(shapely.bounds(polygon))
    )
    covered = shapely.covers(
        polygon, shapely.points(points["lon"].to_numpy(), points["lat"].to_numpy())
    )
    points = points.filter(pa.array(covered))
    con.register("radar_points", points)
    xy = con.execute(
        """SELECT ST_X(p), ST_Y(p) FROM (
            SELECT ST_Transform(ST_Point(lon, lat), 'EPSG:4326', 'EPSG:3035',
                                always_xy := true) AS p FROM radar_points)"""
    ).to_arrow_table()
    indices = match_points(
        geometries,
        shapely.points(xy.column(0).to_numpy(), xy.column(1).to_numpy()),
        distance_m,
    )
    found = indices >= 0
    selected = points.filter(pa.array(found)).select(["year", "mesure", "limite"])
    selected = selected.append_column("segment", pa.array(indices[found]))
    temporary = output.with_name(output.stem + ".tmp.parquet")
    try:
        pq.write_table(selected, temporary)
        temporary.replace(output)
    finally:
        temporary.unlink(missing_ok=True)
    return len(points), int(found.sum())


def write_report(
    con: duckdb.DuckDBPyConnection,
    matched: list[Path],
    segments: pa.Table,
    output: Path,
    threshold: int,
    periods: tuple[tuple[time, time], ...],
) -> None:
    """Write aggregate class/context spot-speed diagnostics in km/h (8.1)."""
    con.register("radar_edges", segments)
    paths = ", ".join(_sql_text(_sql_path(path)) for path in matched)
    con.execute(f"""CREATE OR REPLACE TEMP TABLE radar_matched AS
        SELECT * FROM read_parquet([{paths}]) JOIN radar_edges USING (segment)""")
    rows = con.execute(
        """WITH stats AS (
            SELECT coalesce(highway, '(unknown)') AS class, is_urban,
                   count(*) AS n, count(DISTINCT segment) AS segments,
                   median(mesure) AS speed, median(cruising_kmh) AS cruising,
                   avg((limite = model_limit_kmh)::INTEGER) AS agreement
            FROM radar_matched GROUP BY 1, 2
        ), lengths AS (
            SELECT coalesce(highway, '(unknown)') AS class, is_urban,
                   sum(length_m)/1000 AS km
            FROM (SELECT DISTINCT segment, highway, is_urban, length_m
                  FROM radar_matched) GROUP BY 1, 2
        )
        SELECT * FROM stats JOIN lengths USING (class, is_urban) ORDER BY 1, 2"""
    ).fetchall()
    period_text = ", ".join(f"{a:%H:%M}–{b:%H:%M}" for a, b in periods)
    lines = [
        "# Radar-car speeds: pilot network",
        "",
        "Sections 8.1 and 12. Radar observations mix directions and vehicle types; "
        "the technical margin is unspecified and matching does not prove "
        "road identity.",
        "Positions assume WGS84; matching distances use EPSG:3035. The network "
        "includes its halo and all measurement years use the requested pilot state.",
        f"Weekday peaks excluded: {period_text}, start inclusive and end exclusive; "
        "weekends retained. Peak periods are provisional.",
        "Length counts each complete matched physical segment once. "
        "Medians and limit agreement are measurement-weighted; cruising speed "
        "is limit × realism factor, excluding control delays.",
        f"Counts below {threshold} are shown as <{threshold}.",
        "",
        "| Class | Context | Segments | km | Measurements | Median measured "
        "(km/h) | Median cruising (km/h) | Limit agreement |",
        "|---|---|---:|---:|---:|---:|---:|---:|",
    ]

    def count(value: int) -> str:
        return f"<{threshold}" if value < threshold else f"{value:,}"

    for road, urban, n, segment_count, speed, cruising, agreement, km in rows:
        lines.append(
            f"| {road} | {'urban' if urban else 'rural'} | {count(segment_count)} "
            f"| {km:.2f} | {count(n)} | {speed:.1f} | {cruising:.1f} "
            f"| {agreement:.1%} |"
        )
    lines.extend(
        [
            "",
            "## Untagged urban trunk defaults",
            "",
            "The existing configuration uses 90 km/h for untagged urban trunk roads "
            "and 80 km/h for trunk links. Section 8.1 specifies a 50 km/h urban "
            "default except for motorways and their links. This comparison uses "
            "the existing model, not a correction of either source.",
            "Limit shares are fractions of matched measurements; other limits are "
            "included in the denominator.",
            "",
            "| Class | km | Measurements | 50 km/h | 70 km/h | 90 km/h | 110 km/h |",
            "|---|---:|---:|---:|---:|---:|---:|",
        ]
    )
    details = con.execute(
        """WITH stats AS (
            SELECT highway, count(*) AS n,
                   avg((limite = 50)::INTEGER) AS s50,
                   avg((limite = 70)::INTEGER) AS s70,
                   avg((limite = 90)::INTEGER) AS s90,
                   avg((limite = 110)::INTEGER) AS s110
            FROM radar_matched WHERE is_urban AND untagged
              AND highway IN ('trunk', 'trunk_link') GROUP BY 1
        ), lengths AS (
            SELECT highway, sum(length_m)/1000 AS km FROM (
                SELECT DISTINCT segment, highway, length_m FROM radar_matched
                WHERE is_urban AND untagged AND highway IN ('trunk', 'trunk_link')
            ) GROUP BY 1
        )
        SELECT highway, km, n, s50, s70, s90, s110
        FROM stats JOIN lengths USING (highway) ORDER BY highway"""
    ).fetchall()
    by_road = {row[0]: row[1:] for row in details}
    for road in ("trunk", "trunk_link"):
        if road not in by_road:
            lines.append(f"| {road} | 0.00 | <{threshold} | — | — | — | — |")
        else:
            km, n, *shares = by_road[road]
            lines.append(
                f"| {road} | {km:.2f} | {count(n)} | "
                + " | ".join(f"{share:.1%}" for share in shares)
                + " |"
            )
    lines.extend(
        [
            "",
            "## Output",
            "",
            "The segment Parquet contains one row per physical segment and actual "
            "measurement year, both available directional edge keys, measurement "
            "count, P15, median and P85 speeds, the modal radar limit and its "
            "measurement-level agreement share with the model limit. Tied modal "
            "limits use the lower value. It also retains class, context, length, "
            "model limit and cruising speed. Per-file matching checkpoints support "
            "resumption. The origins and restricted jobs grids are not used in "
            "this matching stage.",
        ]
    )
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_suffix(".tmp.md")
    try:
        temporary.write_text("\n".join(lines) + "\n", encoding="utf-8")
        temporary.replace(output)
    finally:
        temporary.unlink(missing_ok=True)


def main(argv: list[str] | None = None) -> int:
    """Run the resumable 2021 pilot radar matching stage (8.1 and 12)."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=int, required=True)
    parser.add_argument(
        "--network-config", type=Path, default=Path("config/network.yaml")
    )
    parser.add_argument("--pilot-config", type=Path, default=Path("config/pilot.yaml"))
    parser.add_argument("--manifest", type=Path, default=Path("config/sources.yaml"))
    args = parser.parse_args(argv)
    network = load_network_config(args.network_config)
    pilot = load_pilot_config(args.pilot_config)
    if args.state != network.radar_speeds.state or args.state not in pilot.years:
        raise ValueError("radar matching supports only the configured pilot state")
    root = args.pilot_config.resolve().parent.parent
    cfg = network.radar_speeds
    if cfg.department != pilot.department:
        raise ValueError(
            "radar boundary does not match the configured pilot department"
        )
    base = root / pilot.paths["base"] / "network" / str(args.state) / "pilot"
    edges, costs = base / "edges.parquet", base / "car_costs.parquet"
    boundary = root / cfg.boundary_path
    output_dir = root / cfg.output_directory
    report = root / cfg.report_path
    sources = {source.id: source for source in load_manifest(args.manifest)}
    log_dir = root / cfg.log_directory
    log_dir.mkdir(parents=True, exist_ok=True)
    task = f"radar_speeds_{args.state}"
    log = log_dir / f"{date.today()}_{task}.log"
    summary = log_dir / f"{date.today()}_{task}_summary.md"
    handler = logging.FileHandler(log, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    started = clock.monotonic()
    con = open_connection()
    output_dir.mkdir(parents=True, exist_ok=True)
    try:
        con.execute("LOAD spatial")
        boundary_rows = con.execute(
            """SELECT ST_AsWKB(ST_Transform(ST_GeomFromWKB(geometry_wkb),
                'EPSG:3035', 'EPSG:4326', always_xy := true))
                FROM read_parquet(?)""",
            [str(boundary)],
        ).fetchall()
        if len(boundary_rows) != 1:
            raise ValueError("pilot boundary must contain exactly one polygon")
        car_checkpoint = (
            root
            / pilot.paths["interim"]
            / "osm"
            / str(args.state)
            / "pilot"
            / "costs"
            / "car.json"
        )
        car_signature = {
            "version": _CAR_BUILD_VERSION,
            "edges": _file_signature(edges),
            "config": network.car_speed.model_dump(mode="json"),
        }
        if not _checkpoint_matches(car_checkpoint, car_signature, costs):
            raise ValueError(
                "car costs checkpoint does not match edges and configuration"
            )
        polygon = shapely.from_wkb(boundary_rows[0][0])
        shapely.prepare(polygon)
        segments, geometries = load_segments(con, edges, costs, network)
        matched: list[Path] = []
        counts: list[str] = []
        signature_base = {
            "logic_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            "speeds_sha256": hashlib.sha256(
                Path(speeds.__file__).read_bytes()
            ).hexdigest(),
            "edges": _file_signature(edges),
            "costs": _file_signature(costs),
            "boundary": _file_signature(boundary),
            "car_config": network.car_speed.model_dump(mode="json"),
            "radar_config": cfg.model_dump(mode="json"),
        }
        for file in cfg.files:
            csv = root / sources[file.source_id].local_path
            part = output_dir / f"{file.source_id}_matched.parquet"
            checkpoint = output_dir / f"{file.source_id}_matched.json"
            signature = {**signature_base, "csv": _file_signature(csv)}
            if _checkpoint_matches(checkpoint, signature, part):
                matched_count = pq.read_metadata(part).num_rows
                counts.append(f"{file.source_id}: {matched_count:,} matched (reused)")
                logger.info("reused %s", part)
            else:
                total, matched_count = match_file(
                    con,
                    csv,
                    file.delimiter,
                    cfg.peak_periods,
                    polygon,
                    geometries,
                    cfg.match_distance_m,
                    part,
                )
                _save_checkpoint(checkpoint, signature, part)
                counts.append(
                    f"{file.source_id}: {matched_count:,} matched of "
                    f"{total:,} off-peak department observations"
                )
                logger.info(counts[-1])
            matched.append(part)
        if not sum(pq.read_metadata(path).num_rows for path in matched):
            raise ValueError("no off-peak radar observations matched a car segment")
        result = aggregate_segments(con, matched, segments)
        output = output_dir / f"radar_segments_{args.state}.parquet"
        temporary = output.with_name(output.stem + ".tmp.parquet")
        try:
            pq.write_table(result, temporary)
            temporary.replace(output)
        finally:
            temporary.unlink(missing_ok=True)
        write_report(
            con,
            matched,
            segments,
            report,
            cfg.report_suppression_count,
            cfg.peak_periods,
        )
        summary.write_text(
            "# Radar speeds run summary\n\n"
            f"Inputs: {edges}, {costs}, {boundary}, "
            + ", ".join(sources[f.source_id].local_path for f in cfg.files)
            + "\n\n"
            + "\n".join(f"- {item}" for item in counts)
            + f"\n- Segment-year rows: {len(result):,}"
            + f"\n- Elapsed: {clock.monotonic() - started:.1f} s"
            + "\n- Warnings: approximate matching; assumed WGS84; provisional peaks. "
            "See log for invalid coordinates and other warnings."
            + f"\n- Outputs: {output}, {report}\n",
            encoding="utf-8",
        )
        logger.info("completed: %s", output)
    except Exception:
        logger.exception("radar speed matching failed")
        summary.write_text(
            f"# Radar speeds run summary\n\nFailed; see {log}.\n", encoding="utf-8"
        )
        raise
    finally:
        con.close()
        logger.removeHandler(handler)
        handler.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
