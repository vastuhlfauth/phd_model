"""Match radar-car spot speeds to pilot car segments (sections 8.1 and 12)."""

from __future__ import annotations

import argparse
import hashlib
import inspect
import json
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
from common.fileio import replace_with_retry
from shapely import STRtree

from mobgrid.osm import speed_fit, speeds
from mobgrid.osm.config import NetworkConfig, load_network_config
from mobgrid.osm.costs import (
    _CAR_BUILD_VERSION,
    _checkpoint_matches,
    _file_signature,
    _save_checkpoint,
    _validate_unfitted_costs,
)
from mobgrid.osm.speeds import (
    _default_speed_expression,
    _realism_factor_expression,
    _sql_path,
    _sql_text,
    _valid_maxspeed_sql,
)

logger = logging.getLogger(__name__)

# The matching implementation in db79217; later edits only affect fit/report.
_PREVIOUS_MATCHING_SHA256 = (
    "0609dcef5f8b4e8294e5749a7e694a588aa16700918c982440eeaeef662ade29"
)
# The context-refresh run before the final report-only wording edit (3189621).
_CONTEXT_REFRESH_MATCHING_SHA256 = (
    "01e5e0b37dff2d26e3ee20abab179ade512afcb2f410d87a945257efd1469b3b"
)
_PRE_STREAMING_MATCHING_SHA256 = (
    "f0c2f3e693c1d611f31c16e4d2ab994b3ac2ddfa4f109ad6a67b02d51928874a"
)


def match_points(
    edges: np.ndarray,
    points: np.ndarray,
    max_distance: float,
    *,
    highways: np.ndarray | None = None,
    prefer_if_nearest: tuple[str, ...] = (),
    preferred_classes: tuple[str, ...] = (),
) -> np.ndarray:
    """Find nearest segments, preferring higher roads after a low-class snap (8.1)."""
    result = np.full(len(points), -1, dtype=np.int64)
    if not len(points) or not len(edges):
        return result

    def nearest(
        candidate_edges: np.ndarray,
        candidate_indices: np.ndarray,
        candidate_points: np.ndarray,
        point_indices: np.ndarray,
    ) -> None:
        pairs, distances = STRtree(candidate_edges).query_nearest(
            candidate_points,
            max_distance=max_distance,
            return_distance=True,
            all_matches=True,
        )
        order = np.lexsort(
            (candidate_indices[pairs[1]], distances, point_indices[pairs[0]])
        )
        pairs = pairs[:, order]
        _, first = np.unique(point_indices[pairs[0]], return_index=True)
        result[point_indices[pairs[0, first]]] = candidate_indices[pairs[1, first]]

    nearest(
        edges,
        np.arange(len(edges), dtype=np.int64),
        points,
        np.arange(len(points), dtype=np.int64),
    )
    if highways is None:
        return result
    if len(highways) != len(edges):
        raise ValueError("one highway class is required per edge geometry")
    if not prefer_if_nearest or not preferred_classes:
        return result
    classes = np.asarray(highways, dtype=object)
    preferred_indices = np.flatnonzero(
        np.isin(classes, np.asarray(preferred_classes, dtype=object))
    )
    if not len(preferred_indices):
        return result
    needs_preference = np.flatnonzero(
        (result >= 0)
        & np.isin(classes[np.maximum(result, 0)], np.asarray(prefer_if_nearest))
    )
    if not len(needs_preference):
        return result
    nearest(
        edges[preferred_indices],
        preferred_indices,
        points[needs_preference],
        needs_preference,
    )
    return result


def _measurement_query(
    con: duckdb.DuckDBPyConnection,
    csv: Path,
    delimiter: str,
    periods: tuple[tuple[time, time], ...],
    bounds: tuple[float, float, float, float] | None = None,
) -> tuple[str, list[float]]:
    """Prepare the pilot's filtered observations without materializing them (8.1)."""
    con.execute(
        f"""CREATE OR REPLACE TEMP VIEW radar_csv AS
        SELECT ordinality::BIGINT AS point_id,
               try_cast(replace(date, 'T', ' ') AS TIMESTAMP) AS stamp,
               try_cast(split_part(position, ' ', 1) AS DOUBLE) AS lat,
               try_cast(split_part(position, ' ', 2) AS DOUBLE) AS lon,
               try_cast(mesure AS INTEGER) AS mesure,
               try_cast(limite AS INTEGER) AS limite
        FROM read_csv('{_sql_path(csv)}', delim = {_sql_text(delimiter)},
                      all_varchar = true) WITH ORDINALITY""",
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
    query = f"""SELECT point_id, year(stamp)::INTEGER AS year, lat, lon, mesure, limite
        FROM radar_csv
        WHERE NOT (dayofweek(stamp) BETWEEN 1 AND 5 AND ({peak_sql}))
          AND isfinite(lat) AND isfinite(lon) {bbox}"""
    return query, params


def read_measurements(
    con: duckdb.DuckDBPyConnection,
    csv: Path,
    delimiter: str,
    periods: tuple[tuple[time, time], ...],
    bounds: tuple[float, float, float, float] | None = None,
) -> pa.Table:
    """Read off-peak radar observations in WGS84 and km/h (8.1)."""
    query, params = _measurement_query(con, csv, delimiter, periods, bounds)
    return con.execute(query, params).to_arrow_table().drop(["point_id"])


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
            SELECT e.edge_key, e.way_id,
                   try_cast(split_part(e.edge_key, ':', 2) AS BIGINT)
                       AS segment_index,
                   e.highway, e.length_m, e.geometry_wkb, e.is_forward,
                   e.from_node_id, e.to_node_id, e.to_degree, e.lanes,
                   e.oneway, e.motorroad, e.mean_grade,
                   {_valid_maxspeed_sql("e.maxspeed_kmh")} AS maxspeed_kmh,
                   e.speed_context, c.is_urban,
                CASE WHEN e.speed_context IN ('urban', 'rural', 'zone30', 'motorway')
                     THEN e.speed_context
                     WHEN c.is_urban THEN 'urban' ELSE 'rural' END AS resolved_context
            FROM read_parquet('{_sql_path(edges)}') e
            JOIN read_parquet('{_sql_path(costs)}') c USING (edge_key)
            WHERE e.mode = 'car'
        )
        SELECT edge_key, way_id, segment_index, highway, length_m, is_urban,
               geometry_wkb, is_forward, from_node_id, to_node_id, to_degree,
               lanes, oneway, motorroad, mean_grade,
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
                   first(way_id ORDER BY edge_key) AS way_id,
                   first(segment_index ORDER BY edge_key)::BIGINT AS segment_index,
                   first(highway ORDER BY edge_key) AS highway,
                   first(is_urban ORDER BY edge_key) AS is_urban,
                   first(length_m ORDER BY edge_key)::FLOAT AS length_m,
                   first(from_node_id ORDER BY is_forward DESC)::BIGINT
                       AS from_node_id,
                   first(to_node_id ORDER BY is_forward DESC)::BIGINT AS to_node_id,
                   max(to_degree)::BIGINT AS to_degree,
                   first(lanes ORDER BY edge_key) AS lanes,
                   first(oneway ORDER BY edge_key) AS oneway,
                   bool_or(motorroad) AS motorroad,
                   abs(first(mean_grade ORDER BY is_forward DESC))::FLOAT
                       AS abs_mean_grade,
                   first(model_limit_kmh ORDER BY edge_key)::FLOAT AS model_limit_kmh,
                   first(model_limit_kmh * factor ORDER BY edge_key)::FLOAT
                       AS cruising_kmh,
                   bool_and(untagged) AS untagged,
                   first(
                       CASE WHEN is_forward THEN geometry_wkb
                            ELSE ST_AsWKB(ST_Reverse(ST_GeomFromWKB(geometry_wkb)))
                       END ORDER BY edge_key
                   ) AS geometry_wkb
            FROM radar_directions GROUP BY way_id, segment_index
        )
        SELECT (row_number() OVER (ORDER BY first_key) - 1)::BIGINT AS segment,
               * EXCLUDE (first_key),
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
    *,
    highways: np.ndarray | None = None,
    prefer_if_nearest: tuple[str, ...] = (),
    preferred_classes: tuple[str, ...] = (),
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
    points_3035 = shapely.points(xy.column(0).to_numpy(), xy.column(1).to_numpy())
    original_indices = match_points(
        geometries,
        points_3035,
        distance_m,
    )
    indices = match_points(
        geometries,
        points_3035,
        distance_m,
        highways=highways,
        prefer_if_nearest=prefer_if_nearest,
        preferred_classes=preferred_classes,
    )
    found = indices >= 0
    moved = found & (indices != original_indices)
    if highways is None:
        moved_from = np.full(len(points), None, dtype=object)
    else:
        moved_from = np.full(len(points), None, dtype=object)
        moved_from[moved] = np.asarray(highways, dtype=object)[original_indices[moved]]
    selected = points.filter(pa.array(found)).select(["year", "mesure", "limite"])
    selected = selected.append_column("segment", pa.array(indices[found]))
    selected = selected.append_column(
        "moved_from_highway", pa.array(moved_from[found], type=pa.string())
    )
    temporary = output.with_name(output.stem + ".tmp.parquet")
    try:
        pq.write_table(selected, temporary)
        replace_with_retry(temporary, output)
    finally:
        temporary.unlink(missing_ok=True)
    if moved.any():
        logger.info("moved %s measurements to higher-class roads", int(moved.sum()))
    return len(points), int(found.sum())


def _validate_unfitted_baseline_costs(
    edges: Path, costs: Path, checkpoint: Path, network: NetworkConfig
) -> Path:
    """Reject missing or stale no-fit costs before radar matching (8.1)."""
    return _validate_unfitted_costs(edges, costs, checkpoint, network)


def _matching_logic_sha256() -> str:
    """Fingerprint point assignment, not fitting/reporting code (section 8.1)."""
    source = "\n".join(
        inspect.getsource(function)
        for function in (
            match_points,
            _measurement_query,
            read_measurements,
            load_segments,
            match_file,
            _sql_path,
            _sql_text,
        )
    )
    return hashlib.sha256(source.encode("utf-8")).hexdigest()


def _matching_checkpoint_matches_fit_only(
    checkpoint: Path,
    output: Path,
    signature: dict[str, object],
) -> bool:
    """Validate a match cache using only inputs that affect point assignment."""
    if not checkpoint.is_file() or not output.is_file():
        return False
    metadata = json.loads(checkpoint.read_text(encoding="utf-8"))
    actual = metadata.get("signature", {})
    if metadata.get("output") != _file_signature(output):
        return False
    if actual.get("logic_sha256") not in (
        signature.get("logic_sha256"),
        _PREVIOUS_MATCHING_SHA256,
        _CONTEXT_REFRESH_MATCHING_SHA256,
        _PRE_STREAMING_MATCHING_SHA256,
    ):
        return False
    if any(
        actual.get(key) != signature.get(key)
        for key in ("edges", "boundary", "csv")
    ):
        return False
    match_settings = (
        "peak_periods",
        "match_distance_m",
        "match_preference_classes",
        "match_preferred_classes",
    )
    old_config = actual.get("radar_config", {})
    current_config = signature.get("radar_config", {})
    if any(old_config.get(key) != current_config.get(key) for key in match_settings):
        return False
    return {
        "year",
        "mesure",
        "limite",
        "segment",
        "moved_from_highway",
    }.issubset(pq.read_schema(output).names)


def write_report(
    con: duckdb.DuckDBPyConnection,
    matched: list[Path],
    segments: pa.Table,
    output: Path,
    threshold: int,
    periods: tuple[tuple[time, time], ...],
    match_distance_m: float,
    fit_result: dict[str, object] | None = None,
    previous_fit_result: dict[str, object] | None = None,
) -> None:
    """Write aggregate matching, recorded-limit and speed-fit diagnostics (8.1)."""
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
    moves = con.execute(
        """SELECT moved_from_highway, highway, count(*) AS measurements
        FROM radar_matched
        WHERE moved_from_highway IS NOT NULL
        GROUP BY moved_from_highway, highway
        ORDER BY moved_from_highway, highway"""
    ).fetchall()
    lines.extend(
        [
            "",
            "## Matching preference",
            "",
            "When the nearest segment is service, track, path, footway, cycleway, "
            "living_street or residential, it is replaced by the nearest "
            f"unclassified-or-higher road within the same {match_distance_m:g} m "
            "when one exists. "
            "Otherwise the original match is retained.",
            "",
            "| Nearest class before preference | Matched class after preference "
            "| Measurements moved |",
            "|---|---|---:|",
        ]
    )
    if moves:
        for source, destination, count_value in moves:
            lines.append(f"| {source} | {destination} | {count(count_value)} |")
    else:
        lines.append("| — | — | 0 |")
    lines.extend(
        [
            "",
            "## Recorded limits by model context",
            "",
            "Only measurements on edges without an OSM `maxspeed` are included. "
            "Context is the model's urban/rural classification; each share uses "
            "all recorded limits in its class/context as the denominator.",
            "",
            "| Class | Model context | Measurements | ≤50 km/h | 70 km/h "
            "| 80 km/h | 90 km/h | 110 km/h | 130 km/h |",
            "|---|---|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    limit_rows = con.execute(
        """SELECT coalesce(highway, '(unknown)') AS class,
                  CASE WHEN is_urban THEN 'urban' ELSE 'rural' END AS context,
                  count(*) AS measurements,
                  avg((limite <= 50)::INTEGER) AS le_50,
                  avg((limite = 70)::INTEGER) AS s70,
                  avg((limite = 80)::INTEGER) AS s80,
                  avg((limite = 90)::INTEGER) AS s90,
                  avg((limite = 110)::INTEGER) AS s110,
                  avg((limite = 130)::INTEGER) AS s130
        FROM radar_matched
        WHERE untagged
        GROUP BY 1, 2 ORDER BY 1, 2"""
    ).fetchall()
    for road, context, n, *shares in limit_rows:
        lines.append(
            f"| {road} | {context} | {count(n)} | "
            + " | ".join(f"{share:.1%}" for share in shares)
            + " |"
        )
    lines.extend(
        [
            "",
            "",
            "## Untagged urban trunk defaults",
            "",
            "The existing 90 km/h trunk and 80 km/h trunk-link defaults are "
            "unchanged. Section 8.1 specifies a 50 km/h urban default except for "
            "motorways and their links; the untagged urban trunk length in this "
            "pilot is only 0.02 km.",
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
    if fit_result is not None:
        if previous_fit_result is not None:
            lines.extend(
                [
                    "",
                    "### Fit comparison with the previous run",
                    "",
                    "The previous fit is retained here for comparison.",
                    "",
                    "| Context rule | Group | Selected variables | Coefficients | "
                    "Held-out error (%) | Model-limit error (%) |",
                    "|---|---|---|---|---:|---:|",
                ]
            )
            for label, result in (
                ("Previous", previous_fit_result),
                ("Current", fit_result),
            ):
                previous_groups = result.get("groups", {})
                for group in ("A", "B", "C"):
                    model = previous_groups.get(group)
                    if model is None:
                        continue
                    selected = model.get("selected_features")
                    selected_text = (
                        ", ".join(selected) or "intercept only"
                        if selected is not None
                        else "diagnostic only"
                    )
                    coefficients = []
                    intercept = model.get("intercept")
                    if intercept is not None:
                        coefficients.append(f"intercept={intercept:.6g}")
                    for term in model.get("coefficients", []):
                        name = term["term"]
                        if term.get("level") is not None:
                            name += f"[{term['level']}"
                            if term.get("baseline") is not None:
                                name += f"; baseline {term['baseline']}"
                            name += "]"
                        coefficients.append(
                            f"{name}={term['coefficient']:.6g}"
                        )
                    heldout = model.get("final_cv_error_percent")
                    model_limit = model.get("model_limit_cv_error_percent")
                    lines.append(
                        f"| {label} | {group} | {selected_text} | "
                        f"{'; '.join(coefficients) or '—'} | "
                        f"{'n/a' if heldout is None else f'{heldout:.2f}'} | "
                        f"{'n/a' if model_limit is None else f'{model_limit:.2f}'} |"
                    )
            lines.extend(
                [
                    "",
                    "#### Single Group B model-limit error by context",
                    "",
                    "| Context | Previous (%) | Current (%) |",
                    "|---|---:|---:|",
                ]
            )
            context_errors: dict[str, dict[str, float]] = {}
            for label, result in (
                ("Previous", previous_fit_result),
                ("Current", fit_result),
            ):
                model = result.get("groups", {}).get("B", {})
                for row in model.get("heldout_breakdowns", {}).get("context", []):
                    context_errors.setdefault(row["value"], {})[label] = row[
                        "model_error_percent"
                    ]
            for context in sorted(context_errors):
                previous_error = context_errors[context].get("Previous")
                refreshed_error = context_errors[context].get("Current")
                lines.append(
                    f"| {context} | "
                    f"{'n/a' if previous_error is None else f'{previous_error:.2f}'} | "
                    f"{'n/a' if refreshed_error is None else f'{refreshed_error:.2f}'} "
                    "|"
                )
            lines.append("")
        lines.extend(
            [
                "",
                "## Free-flow speed fit",
                "",
                "The 2021, 2023 and 2024 off-peak radar observations are pooled by "
                "physical segment. The target is the segment median speed; "
                "weighted least squares fits log(observed speed / modal recorded "
                "limit) on segments whose modal limit covers at least the "
                "configured share of measurements. Validation uses the recorded "
                "limit and its class; network predictions use the model limit "
                "and its class. Validation holds out whole "
                "spatial tiles; the reported error is the measurement-weighted "
                "median absolute "
                "relative speed error. The fitted factors apply to car cruising "
                "speeds; control delays are unchanged. Mean grade uses "
                "its absolute value because the radar records do not identify "
                "travel direction. Dual carriageways are identified from nearby "
                "oppositely directed one-way segments; the configured matching "
                "radius remains provisional.",
                "",
            ]
        )
        class_groups = fit_result.get("class_groups")
        if isinstance(class_groups, dict):
            lines.append(
                "Road-class groups: "
                + "; ".join(
                    f"{group}: {', '.join(classes)}"
                    for group, classes in class_groups.items()
                )
                + ". A and both B regimes use factor 1 below the training "
                "minimum; no model is borrowed. Group C is diagnostic only and "
                "keeps configured speeds "
                "until survey-based calibration."
            )
            lines.append("")
        validation = fit_result.get("validation")
        if isinstance(validation, dict):
            lines.extend(
                [
                    f"Validation: {validation['cv_folds']}-fold, "
                    f"{validation['cv_tile_size_m'] / 1000:g} km tile groups; "
                    f"measurement weights capped at "
                    f"{validation['measurement_weight_cap']}; stop forward "
                    f"selection below "
                    f"{validation['min_error_reduction_percentage_points']:.2f} "
                    "percentage-point improvement.",
                    f"Minimum modal recorded-limit share: "
                    f"{validation['min_recorded_limit_share']:.0%}.",
                    "",
                ]
            )
        lines.extend(
            [
                "### Segments excluded by recorded-limit consistency",
                "",
                "| Group | Class | Context | Segments | Measurements |",
                "|---|---|---|---:|---:|",
            ]
        )
        for row in fit_result.get("consistency_exclusions", []):
            lines.append(
                f"| {row['group']} | {row['road_class']} | {row['context']} | "
                f"{count(row['segments'])} | {count(row['measurements'])} |"
            )
        lines.append("")
        groups = fit_result.get("groups", {})
        for group in ("A", "B", "B50", "B70+", "C"):
            model = groups.get(group)
            if model is None:
                continue
            lines.extend(
                [
                    f"### Group {group}",
                    "",
                ]
            )
            status = model["status"]
            segment_label = (
                "consistent segments" if status == "diagnostic_only"
                else "training segments"
            )
            lines.append(
                f"- Status: {status}; {segment_label}: {count(model['segments'])}."
            )
            lines.append(
                "- Segments excluded by limit consistency: "
                f"{count(model['excluded_inconsistent_segments'])}."
            )
            if status == "diagnostic_only":
                lines.extend(
                    [
                        "- Not fitted or borrowed: the matched observations are "
                        "diagnostic only; configured speeds remain unchanged.",
                        "",
                    ]
                )
                continue
            if status == "factor_one":
                lines.extend([
                    "- Below the training minimum: cruising speed equals the limit.",
                    "",
                ])
                continue
            lines.extend(
                [
                    f"- 10 km tiles: {count(model['tiles'])}",
                    f"- Intercept-only held-out error: "
                    f"{model['baseline_cv_error_percent']:.2f}%",
                    f"- Final held-out error: {model['final_cv_error_percent']:.2f}%",
                    f"- Model-limit held-out error (within training group): "
                    f"{model['model_limit_cv_error_percent']:.2f}%",
                    f"- Selected features: "
                    f"{', '.join(model['selected_features']) or 'intercept only'}",
                    "",
                ]
            )
            for dimension, rows in model["heldout_breakdowns"].items():
                lines.extend(
                    [
                        f"#### Held-out error by {dimension.replace('_', ' ')}",
                        "",
                        "| Category | Segments | Recorded limit (%) | "
                        "Model limit (%) |",
                        "|---|---:|---:|---:|",
                    ]
                )
                for row in rows:
                    lines.append(
                        f"| {row['value']} | {count(row['segments'])} | "
                        f"{row['recorded_error_percent']:.2f} | "
                        f"{row['model_error_percent']:.2f} |"
                    )
                lines.append("")
            for step in model["steps"]:
                lines.extend(
                    [
                        f"#### Forward-selection step {step['step']}",
                        "",
                        "| Candidate tried | Held-out error (%) | "
                        "Reduction (percentage points) |",
                        "|---|---:|---:|",
                    ]
                )
                for trial in step["trials"]:
                    error = trial["heldout_error_percent"]
                    reduction = trial["reduction_percentage_points"]
                    lines.append(
                        f"| {trial['candidate']} | "
                        f"{'n/a' if error is None else f'{error:.2f}'} | "
                        f"{'n/a' if reduction is None else f'{reduction:.2f}'} |"
                    )
                if step["selected"] is not None:
                    lines.append(f"\nSelected: `{step['selected']}`.")
                elif step["stop_reason"]:
                    lines.append(f"\nStopped: {step['stop_reason']}.")
                lines.append("")
            lines.extend(
                [
                    "Final coefficients (standardized continuous predictors):",
                    "",
                    "| Term | Level / baseline | Coefficient |",
                    "|---|---|---:|",
                    f"| intercept | — | {model['intercept']:.6g} |",
                ]
            )
            for term in model["coefficients"]:
                level = term.get("level", "—")
                baseline = term.get("baseline")
                if baseline is not None:
                    level = f"{level} / baseline {baseline}"
                lines.append(
                    f"| {term['term']} | {level} | {term['coefficient']:.6g} |"
                )
            lines.append("")
        comparison = fit_result.get("group_b_comparison", [])
        if comparison:
            lines.extend(
                [
                    "### Group B regimes versus single model",
                    "",
                    f"B50 uses recorded limits below "
                    f"{fit_result['group_b_regime_boundary_kmh']:g} km/h; B70+ uses "
                    "limits at or above it. At prediction the model limit selects "
                    "the regime. Recorded-limit errors use the recorded regime; "
                    "model-limit errors route by model limit, training on the "
                    "recorded regime. Both models use identical held-out tile folds.",
                    "",
                    "| Limit | Regime | Dimension | Category | Segments | "
                    "Single B (%) | Regime (%) |",
                    "|---|---|---|---|---:|---:|---:|",
                ]
            )
            for row in comparison:
                lines.append(
                    f"| {row['basis']} | {row['regime']} | {row['dimension']} | "
                    f"{row['value']} | "
                    f"{count(row['segments'])} | {row['single_error_percent']:.2f} | "
                    f"{row['regime_error_percent']:.2f} |"
                )
            lines.append("")
    lines.extend(
        [
            "## Output",
            "",
            "The segment Parquet contains one row per physical segment and actual "
            "measurement year, both available directional edge keys, measurement "
            "count, P15, median and P85 speeds, the modal radar limit and its "
            "measurement-level agreement share with the model limit. Tied modal "
            "limits use the lower value. It also retains class, context, length, "
            "model limit and cruising speed. Per-file matching checkpoints support "
            "resumption. Fit features, the restricted-grid-derived activity "
            "densities and aggregate coefficients are cached under "
            "`data/interim/speeds/`; no cell-level jobs values are written to "
            "this report.",
        ]
    )
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_suffix(".tmp.md")
    try:
        temporary.write_text("\n".join(lines) + "\n", encoding="utf-8")
        replace_with_retry(temporary, output)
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
    parser.add_argument(
        "--baseline-costs",
        type=Path,
        help="use checkpointed unfitted costs instead of production car costs",
    )
    parser.add_argument(
        "--fit-only",
        action="store_true",
        help="reuse validated matching checkpoints; never run radar matching",
    )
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
    edges = base / "edges.parquet"
    costs = (
        base / "car_costs.parquet"
        if args.baseline_costs is None
        else (
            args.baseline_costs
            if args.baseline_costs.is_absolute()
            else root / args.baseline_costs
        ).resolve()
    )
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
    speed_fit.logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    speed_fit.logger.setLevel(logging.INFO)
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
        if args.baseline_costs is None:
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
            if car_checkpoint.is_file():
                saved = json.loads(car_checkpoint.read_text(encoding="utf-8"))
                previous_signature = saved.get("signature", {})
                if "speed_fit" in previous_signature:
                    car_signature["speed_fit"] = previous_signature["speed_fit"]
            if not _checkpoint_matches(car_checkpoint, car_signature, costs):
                raise ValueError(
                    "car costs checkpoint does not match edges and configuration"
                )
        else:
            _validate_unfitted_baseline_costs(
                edges, costs, costs.parent / "car.json", network
            )
        polygon = shapely.from_wkb(boundary_rows[0][0])
        shapely.prepare(polygon)
        segments, geometries = load_segments(con, edges, costs, network)
        matched: list[Path] = []
        counts: list[str] = []
        signature_base = {
            "logic_sha256": _matching_logic_sha256(),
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
            elif args.fit_only:
                # db79217 checkpoints predate the fit-only configuration change.
                legacy_config = cfg.model_dump(mode="json")
                legacy_config["fit"].pop("min_recorded_limit_share")
                legacy_signature = {
                    **signature,
                    "logic_sha256": _PREVIOUS_MATCHING_SHA256,
                    "radar_config": legacy_config,
                }
                if _checkpoint_matches(checkpoint, legacy_signature, part):
                    matched_count = pq.read_metadata(part).num_rows
                    counts.append(
                        f"{file.source_id}: {matched_count:,} matched (reused)"
                    )
                    logger.info("reused verified db79217 checkpoint %s", part)
                elif _matching_checkpoint_matches_fit_only(
                    checkpoint, part, signature
                ):
                    _save_checkpoint(checkpoint, signature, part)
                    matched_count = pq.read_metadata(part).num_rows
                    counts.append(
                        f"{file.source_id}: {matched_count:,} matched (reused)"
                    )
                    logger.info(
                        "reused %s; refreshed checkpoint for unchanged matching "
                        "inputs",
                        part,
                    )
                else:
                    raise ValueError(f"matching checkpoint is missing or stale: {part}")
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
                    highways=np.asarray(segments["highway"].to_pylist(), dtype=object),
                    prefer_if_nearest=cfg.match_preference_classes,
                    preferred_classes=cfg.match_preferred_classes,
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
        previous_fit_path = output_dir / f"free_flow_fit_{args.state}.json"
        previous_fit_result = (
            json.loads(previous_fit_path.read_text(encoding="utf-8"))
            if previous_fit_path.is_file()
            else None
        )
        fit_result = speed_fit.run_fit(
            con,
            edges_path=edges,
            nodes_path=base / "nodes.parquet",
            costs_path=costs,
            origins_path=(
                root
                / pilot.paths["interim"]
                / "landgrid"
                / f"origins_{args.state}_200m_composition.parquet"
            ),
            jobs_path=(
                root
                / pilot.paths["interim"]
                / "landgrid"
                / f"jobs_{args.state}_200m.parquet"
            ),
            matched_paths=matched,
            segments=segments,
            network=network,
            output_directory=output_dir,
        )
        result = aggregate_segments(con, matched, segments)
        output = output_dir / f"radar_segments_{args.state}.parquet"
        temporary = output.with_name(output.stem + ".tmp.parquet")
        try:
            pq.write_table(result, temporary)
            replace_with_retry(temporary, output)
        finally:
            temporary.unlink(missing_ok=True)
        write_report(
            con,
            matched,
            segments,
            report,
            cfg.report_suppression_count,
            cfg.peak_periods,
            cfg.match_distance_m,
            fit_result,
            previous_fit_result,
        )
        summary.write_text(
            "# Radar speeds run summary\n\n"
            f"Inputs: {edges}, {costs}, {boundary}, "
            + ", ".join(sources[f.source_id].local_path for f in cfg.files)
            + "\n\n"
            + "\n".join(f"- {item}" for item in counts)
            + f"\n- Segment-year rows: {len(result):,}"
            + f"\n- Fitted model: {output_dir / f'free_flow_fit_{args.state}.json'}"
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
        speed_fit.logger.removeHandler(handler)
        handler.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
