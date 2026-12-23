"""Build directed car-edge predictors using the radar fit definitions (8.1)."""

from __future__ import annotations

import argparse
import hashlib
import logging
import math
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date
from pathlib import Path
from typing import Any

import duckdb
import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq
import shapely
from common.config import load_pilot_config
from common.duckdb_io import open_connection
from common.fileio import replace_with_retry
from numba import njit
from scipy.spatial import cKDTree

from mobgrid.osm import radar_speeds, speed_fit, speeds
from mobgrid.osm.config import NetworkConfig, load_network_config
from mobgrid.osm.costs import (
    _CAR_BUILD_VERSION,
    _checkpoint_matches,
    _file_signature,
    _save_checkpoint,
    _validate_unfitted_costs,
)

logger = logging.getLogger(__name__)
_HEADING = "## All car-edge features"
_FEATURES = (
    "group_name",
    "road_class",
    "model_speed_limit_class",
    "link_indicator",
    "context",
    "urban",
    "lanes_value",
    "lanes_missing",
    "one_way",
    "dual_carriageway",
    "intersection_spacing_m",
    "intersection_density_400m",
    "activity_density_400m_log",
    "activity_density_4km_log",
    "mean_grade",
    "model_limit_kmh",
    "tile_id",
    "curvature",
)
_NUMERIC = set(_FEATURES) - {
    "group_name",
    "road_class",
    "model_speed_limit_class",
    "context",
    "tile_id",
}


@njit(cache=True)
def _activity_disc_sums(
    row_y: np.ndarray,
    offsets: np.ndarray,
    cell_x: np.ndarray,
    prefix: np.ndarray,
    x: np.ndarray,
    y: np.ndarray,
    radius: float,
) -> np.ndarray:
    totals = np.zeros(len(x), dtype=np.float64)
    for i in range(len(x)):
        first = np.searchsorted(
            row_y, np.nextafter(y[i] - radius, -np.inf), side="left"
        )
        last = np.searchsorted(
            row_y, np.nextafter(y[i] + radius, np.inf), side="right"
        )
        for row in range(first, last):
            dy = row_y[row] - y[i]
            remaining = radius * radius - dy * dy
            if remaining < 0:
                continue
            width = np.sqrt(remaining)
            start = offsets[row]
            end = offsets[row + 1]
            left = start + np.searchsorted(
                cell_x[start:end], np.nextafter(x[i] - width, -np.inf), side="left"
            )
            right = start + np.searchsorted(
                cell_x[start:end], np.nextafter(x[i] + width, np.inf), side="right"
            )
            while left < right:
                dx = cell_x[left] - x[i]
                if dx * dx + dy * dy <= radius * radius:
                    break
                left += 1
            while left < right:
                dx = cell_x[right - 1] - x[i]
                if dx * dx + dy * dy <= radius * radius:
                    break
                right -= 1
            if left < right:
                value = prefix[right - 1]
                if left > start:
                    value -= prefix[left - 1]
                totals[i] += value
    return totals


class ActivityDiscIndex:
    """Exact centroid-centred activity disc sums in EPSG:3035 metres (8.1, 12)."""

    def __init__(self, cells: pa.Table) -> None:
        x = (
            cells["x"].combine_chunks().to_numpy(zero_copy_only=False)
            .astype(np.float64)
        )
        y = (
            cells["y"].combine_chunks().to_numpy(zero_copy_only=False)
            .astype(np.float64)
        )
        values = (
            cells["activity"].combine_chunks().to_numpy(zero_copy_only=False)
            .astype(np.float64)
        )
        if not (np.isfinite(x).all() and np.isfinite(y).all()
                and np.isfinite(values).all()):
            raise ValueError("activity cells must have finite coordinates and values")
        order = np.lexsort((x, y))
        self.x = x[order]
        ordered_y = y[order]
        values = values[order]
        self.y, starts = np.unique(ordered_y, return_index=True)
        self.offsets = np.append(starts, len(values)).astype(np.int64)
        self.prefix = np.empty_like(values)
        for start, end in zip(self.offsets[:-1], self.offsets[1:], strict=True):
            self.prefix[start:end] = np.cumsum(values[start:end])

    def disc_sums(self, x: np.ndarray, y: np.ndarray, radius: float) -> np.ndarray:
        """Return activity sums in exact inclusive discs of radius metres."""
        x = np.asarray(x, dtype=np.float64)
        y = np.asarray(y, dtype=np.float64)
        if (x.ndim != 1 or x.shape != y.shape or radius <= 0
                or not np.isfinite(radius) or not np.isfinite(x).all()
                or not np.isfinite(y).all()):
            raise ValueError("disc centres and radius must be finite and valid")
        return _activity_disc_sums(
            self.y, self.offsets, self.x, self.prefix, x, y, radius
        )


def indexed_inbound(
    geometries: np.ndarray,
    activity: ActivityDiscIndex,
    half_window_m: float,
    radius_m: float,
) -> np.ndarray:
    """Evaluate the directional peak predictor at line midpoints (section 12)."""
    from mobgrid.osm.avatar_factors import _INBOUND_SHIFT_M

    midpoint = shapely.line_interpolate_point(geometries, 0.5, normalized=True)
    position = shapely.line_locate_point(geometries, midpoint)
    lengths = shapely.length(geometries)
    start = shapely.line_interpolate_point(
        geometries, np.maximum(position - half_window_m, 0.0),
    )
    end = shapely.line_interpolate_point(
        geometries, np.minimum(position + half_window_m, lengths),
    )
    dx = shapely.get_x(end) - shapely.get_x(start)
    dy = shapely.get_y(end) - shapely.get_y(start)
    x = shapely.get_x(midpoint)
    y = shapely.get_y(midpoint)
    valid = (lengths > 0) & np.isfinite(x) & np.isfinite(y) & ((dx != 0) | (dy != 0))
    result = np.zeros(len(geometries), dtype=np.float64)
    if not valid.any():
        return result
    bearing = np.deg2rad(np.degrees(np.arctan2(dx[valid], dy[valid])) % 360.0)
    sx = np.sin(bearing) * _INBOUND_SHIFT_M
    sy = np.cos(bearing) * _INBOUND_SHIFT_M
    area = math.pi * (radius_m / 1000.0) ** 2
    ahead = activity.disc_sums(x[valid] + sx, y[valid] + sy, radius_m) / area
    behind = activity.disc_sums(x[valid] - sx, y[valid] - sy, radius_m) / area
    result[valid] = np.log1p(np.maximum(ahead, 0)) - np.log1p(np.maximum(behind, 0))
    return result


def model_feature_requirements(
    speed_model: dict[str, Any],
    peak_model: dict[str, Any],
    periods: tuple[str, ...],
) -> dict[str, set[str]]:
    """Validate selected speed and peak terms; density taper is always required."""
    groups = speed_model["groups"]
    models = peak_model["models"]
    result: dict[str, set[str]] = {}
    speed_supported = {
        "intersection_density_400m", "context", "activity_density_400m_log",
    }
    for group in ("A", "B50", "B70+"):
        if groups[group].get("status") == "factor_one":
            result[group] = set()
            continue
        coefficients = groups[group]["coefficients"]
        result[group] = {term["term"] for term in coefficients}
        unknown = result[group] - speed_supported
        if unknown:
            raise ValueError(
                f"unsupported selected model feature(s): {sorted(unknown)}"
            )
    result["peak"] = {"activity_density_4km_log"}
    for period in periods:
        result["peak"].update(term["term"] for term in models[period]["coefficients"])
    unknown = result["peak"] - {"inbound", "activity_density_4km_log"}
    if unknown:
        raise ValueError(f"unsupported selected model feature(s): {sorted(unknown)}")
    return result


def compute_selected_features(
    con: duckdb.DuckDBPyConnection,
    edges: Path,
    nodes: Path,
    segments: pa.Table,
    network: NetworkConfig,
    requirements: dict[str, set[str]],
    activity: pa.Table,
    *,
    activity_index: ActivityDiscIndex | None = None,
    junction_tree: cKDTree | None = None,
    model_limits: np.ndarray | None = None,
) -> pa.Table:
    """Compute selected segment predictors at EPSG:3035 centroids (8.1, 12)."""
    from mobgrid.osm.avatar_factors import _NATIONAL_PEAK_HIGHWAYS

    fit = network.radar_speeds.fit
    classes = segments["highway"]
    limits = (
        segments["model_limit_kmh"].combine_chunks().to_numpy()
        if model_limits is None else np.asarray(model_limits, dtype=np.float64)
    )
    if limits.shape != (len(segments),) or not np.isfinite(limits).all():
        raise ValueError("car segments have invalid model speed limits")
    urban = segments["is_urban"].combine_chunks().to_numpy(zero_copy_only=False)
    group_a = pc.is_in(classes, value_set=pa.array(fit.class_groups["A"])).to_numpy()
    group_b = pc.is_in(classes, value_set=pa.array(fit.class_groups["B"])).to_numpy()
    masks = {
        "A": group_a,
        "B50": group_b & (limits < fit.group_b_regime_boundary_kmh),
        "B70+": group_b & (limits >= fit.group_b_regime_boundary_kmh),
    }
    peak = pc.is_in(classes, value_set=pa.array(_NATIONAL_PEAK_HIGHWAYS)).to_numpy()
    lines = shapely.from_wkb(segments["geometry_wkb"].to_numpy())
    centers = shapely.centroid(lines)
    x = shapely.get_x(centers)
    y = shapely.get_y(centers)
    if not np.isfinite(x).all() or not np.isfinite(y).all():
        raise ValueError("car segments have invalid geometry centroids")

    fields: dict[str, pa.Array | pa.ChunkedArray] = {
        "segment": segments["segment"],
        "group_name": pa.array(np.where(group_a, "A", np.where(group_b, "B", "C"))),
        "road_class": pc.fill_null(classes, "(unknown)"),
        "context": pa.array(np.where(urban, "urban", "rural")),
        "urban": segments["is_urban"],
        "model_limit_kmh": segments["model_limit_kmh"],
    }
    for name in _FEATURES:
        if name not in fields:
            kind = (
                pa.string() if name == "model_speed_limit_class"
                else pa.int64() if name == "tile_id"
                else pa.bool_() if name == "dual_carriageway"
                else pa.float64()
            )
            fields[name] = pa.nulls(len(segments), type=kind)
    for feature in ("intersection_density_400m", "activity_density_400m_log"):
        mask = np.zeros(len(segments), dtype=bool)
        for group, group_mask in masks.items():
            if feature in requirements[group]:
                mask |= group_mask
        if not mask.any():
            continue
        radius = (
            fit.intersection_density_radius_m
            if feature == "intersection_density_400m"
            else fit.activity_density_radii_m[0]
        )
        if feature == "intersection_density_400m":
            if junction_tree is None:
                junction_tree = build_junction_index(con, edges, nodes)
            values = junction_tree.query_ball_point(
                np.column_stack((x[mask], y[mask])), radius, return_length=True,
            ) / (math.pi * (radius / 1000.0) ** 2)
        else:
            if activity_index is None:
                activity_index = ActivityDiscIndex(activity)
            sums = activity_index.disc_sums(x[mask], y[mask], radius)
            values = np.log1p(np.maximum(
                sums / (math.pi * (radius / 1000.0) ** 2), 0.0,
            ))
        result = np.zeros(len(segments), dtype=np.float64)
        result[mask] = values
        fields[feature] = pa.array(result, mask=~mask)
    if peak.any():
        radius = fit.activity_density_radii_m[1]
        if activity_index is None:
            activity_index = ActivityDiscIndex(activity)
        sums = activity_index.disc_sums(x[peak], y[peak], radius)
        result = np.zeros(len(segments), dtype=np.float64)
        result[peak] = np.log1p(np.maximum(
            sums / (math.pi * (radius / 1000.0) ** 2), 0.0,
        ))
        fields["activity_density_4km_log"] = pa.array(result, mask=~peak)
    return pa.table({name: fields[name] for name in ("segment", *_FEATURES)})


def build_junction_index(
    con: duckdb.DuckDBPyConnection, edges: Path, nodes: Path,
) -> cKDTree:
    """Index car junctions of degree at least three, in metres (section 8.1)."""
    junctions = con.execute(
        """SELECT n.x, n.y FROM read_parquet(?) n JOIN (
            SELECT to_node_id AS node_id, max(to_degree) AS degree
            FROM read_parquet(?) WHERE mode = 'car' GROUP BY to_node_id
        ) d USING (node_id) WHERE d.degree >= 3""",
        [str(nodes), str(edges)],
    ).to_arrow_table()
    coordinates = np.column_stack((
        junctions["x"].combine_chunks().to_numpy(zero_copy_only=False),
        junctions["y"].combine_chunks().to_numpy(zero_copy_only=False),
    ))
    return cKDTree(coordinates)


def compute_batch(
    con: duckdb.DuckDBPyConnection,
    edges: Path,
    nodes: Path,
    origins: Path,
    jobs: Path,
    segments: pa.Table,
    network: NetworkConfig,
    targets_path: Path,
    batch: pa.Table | None = None,
    *,
    activity_table: str | None = None,
) -> pa.Table:
    """Compute fit predictors for physical segments; distances are metres (8.1)."""
    chosen = segments if batch is None else batch
    targets = pa.table(
        {
            "segment": chosen["segment"],
            "mesure": pa.array(np.ones(len(chosen), dtype=np.int32)),
            "limite": chosen["model_limit_kmh"],
        }
    )
    try:
        pq.write_table(targets, targets_path)
        result = speed_fit._build_fit_features(
            con, edges, nodes, origins, jobs, [targets_path], segments, network,
            activity_table=activity_table,
        )
    finally:
        targets_path.unlink(missing_ok=True)
    if len(result) != len(chosen):
        raise ValueError("some car segments could not be assigned fit features")
    return result.select(["segment", *_FEATURES])


def compare_matched(
    con: duckdb.DuckDBPyConnection,
    features: pa.Table,
    fit: pa.Table,
    tolerance: float,
) -> int:
    """Check all common model predictors against matched fit segments (8.1)."""
    con.register("_edge_batch_check", features)
    con.register("_fit_check", fit)
    checks = []
    for column in _FEATURES:
        if column in _NUMERIC:
            checks.append(
                f"""(a.{column} IS NULL) != (b.{column} IS NULL)
                OR (a.{column} IS NOT NULL AND b.{column} IS NOT NULL
                    AND (NOT isfinite(a.{column}::DOUBLE)
                         OR NOT isfinite(b.{column}::DOUBLE)
                         OR abs(a.{column}::DOUBLE - b.{column}::DOUBLE)
                            > {tolerance!r} * greatest(
                                1.0, abs(b.{column}::DOUBLE))))"""
            )
        else:
            checks.append(f"a.{column} IS DISTINCT FROM b.{column}")
    count, mismatches = con.execute(
        f"""SELECT count(*), count(*) FILTER (WHERE {" OR ".join(checks)})
        FROM _edge_batch_check a JOIN _fit_check b USING (segment)"""
    ).fetchone()
    if mismatches:
        raise ValueError(f"fit-feature mismatch on {mismatches} matched segments")
    return count


def compare_feature_files(
    con: duckdb.DuckDBPyConnection, reference: Path, candidate: Path
) -> int:
    """Compare every directed edge feature exactly, ignoring row order (8.1)."""
    reference_schema = pq.read_schema(reference)
    candidate_schema = pq.read_schema(candidate)
    if set(reference_schema.names) != set(candidate_schema.names):
        raise ValueError("feature comparison schemas differ")
    if "edge_key" not in reference_schema.names:
        raise ValueError("feature comparison requires edge_key")
    columns = [name for name in reference_schema.names if name != "edge_key"]
    if any(not name.isidentifier() for name in columns):
        raise ValueError("feature comparison column names must be identifiers")
    for path in (reference, candidate):
        rows, keys = con.execute(
            "SELECT count(*), count(DISTINCT edge_key) FROM read_parquet(?)",
            [str(path)],
        ).fetchone()
        if rows != keys:
            raise ValueError(f"{path} contains null or duplicate edge keys")
    differences = " OR ".join(
        f'a."{name}" IS DISTINCT FROM b."{name}"' for name in columns
    ) or "false"
    matched, missing, extra, changed = con.execute(
        f"""SELECT count(*) FILTER (
                       WHERE a.edge_key IS NOT NULL AND b.edge_key IS NOT NULL),
                   count(*) FILTER (WHERE b.edge_key IS NULL),
                   count(*) FILTER (WHERE a.edge_key IS NULL),
                   count(*) FILTER (WHERE a.edge_key IS NOT NULL
                       AND b.edge_key IS NOT NULL AND ({differences}))
        FROM read_parquet(?) a FULL OUTER JOIN read_parquet(?) b
          ON a.edge_key = b.edge_key""",
        [str(reference), str(candidate)],
    ).fetchone()
    if missing or extra or changed:
        raise ValueError(
            f"feature files differ: {missing} missing, {extra} extra, "
            f"{changed} different rows"
        )
    return int(matched)


def _report(
    con: duckdb.DuckDBPyConnection, output: Path, report: Path, cutoff: int
) -> None:
    """Write aggregate feature quantiles and missing shares only (8.1)."""
    columns = (
        "model_limit_kmh",
        "untagged",
        "link_indicator",
        "lanes_value",
        "lanes_missing",
        "one_way",
        "dual_carriageway",
        "intersection_spacing_m",
        "intersection_density_400m",
        "activity_density_400m",
        "activity_density_4km",
        "activity_density_400m_log",
        "activity_density_4km_log",
        "curvature",
        "mean_grade",
        "urban",
    )
    con.execute(
        "CREATE OR REPLACE TEMP VIEW _report_features AS "
        f"SELECT * FROM read_parquet('{speeds._sql_path(output)}')"
    )
    parts = []
    for column in columns:
        parts.append(
            f"""SELECT group_name, '{column}' AS variable, count(*) AS n,
            count(*) FILTER (WHERE {column} IS NULL) AS missing,
            quantile_cont({column}::DOUBLE, [0.0, 0.25, 0.5, 0.75, 1.0]) AS q
            FROM _report_features GROUP BY group_name"""
        )
    rows = con.execute(
        " UNION ALL ".join(parts) + " ORDER BY group_name, variable"
    ).fetchall()
    lines = [
        _HEADING,
        "",
        "Directed edges; fit definitions and centroid-based radii. Activity densities "
        "are residents plus jobs per km²; curvature is radians/km, spacing metres, "
        "grade absolute. Quantiles are min, P25, median, P75 and max. "
        f"Counts below {cutoff} are shown as <{cutoff}. "
        "Activity reflects the available pilot grids, including their coverage limits.",
        "",
        "| Group | Variable | Edges | Missing | Min | P25 | Median | P75 | Max |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for group, variable, count, missing, quantiles in rows:
        n = f"<{cutoff}" if count < cutoff else f"{count:,}"
        values = ["—"] * 5 if quantiles is None else [f"{v:.3g}" for v in quantiles]
        lines.append(
            f"| {group} | {variable} | {n} | {missing / count:.1%} | "
            + " | ".join(values)
            + " |"
        )
    lines.extend(["", "| Group | Variable | Value | Edges |", "|---|---|---|---:|"])
    for column in ("road_class", "model_speed_limit_class", "context"):
        categories = con.execute(
            f"""SELECT group_name, {column}, count(*) FROM _report_features
            GROUP BY group_name, {column} ORDER BY group_name, {column}"""
        ).fetchall()
        for group, value, count in categories:
            n = f"<{cutoff}" if count < cutoff else f"{count:,}"
            lines.append(f"| {group} | {column} | {value} | {n} |")
    existing = report.read_text(encoding="utf-8")
    before, marker, after = existing.partition(_HEADING)
    if marker:
        _, separator, tail = after.partition("\n## ")
        after = "\n## " + tail if separator else ""
    else:
        after = ""
    report.write_text(
        before.rstrip() + "\n\n" + "\n".join(lines) + "\n" + after, encoding="utf-8"
    )


def _fit_feature_signature(
    edges: Path,
    nodes: Path,
    costs: Path,
    origins: Path,
    jobs: Path,
    matched: list[Path],
    network: NetworkConfig,
) -> dict[str, Any]:
    """Fingerprint the inputs used to build radar fit features (8.1)."""
    return {
        "edges": _file_signature(edges),
        "nodes": _file_signature(nodes),
        "costs": _file_signature(costs),
        "origins": _file_signature(origins),
        "jobs": _file_signature(jobs),
        "matched": [_file_signature(path) for path in matched],
        "logic_sha256": hashlib.sha256(
            Path(speed_fit.__file__).read_bytes()
        ).hexdigest(),
        "fit_config": network.radar_speeds.fit.model_dump(mode="json"),
        "car_config": network.car_speed.model_dump(mode="json"),
        "oneway_yes": list(network.oneway_yes),
        "oneway_reverse": list(network.oneway_reverse),
    }


def _edge_feature_signature(
    fit_path: Path, fit_signature: dict[str, Any], network: NetworkConfig
) -> dict[str, Any]:
    """Fingerprint all-edge features and their fit-feature inputs (8.1)."""
    return {
        "fit": _file_signature(fit_path),
        "inputs": fit_signature,
        "load_segments_sha256": hashlib.sha256(
            Path(radar_speeds.__file__).read_bytes()
        ).hexdigest(),
        "speeds_sha256": hashlib.sha256(Path(speeds.__file__).read_bytes()).hexdigest(),
        "logic_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "settings": network.speed_features.model_dump(mode="json"),
    }


def _refresh_feature_context(
    con: duckdb.DuckDBPyConnection,
    features_path: Path,
    costs_path: Path,
    *,
    segment_edges: pa.Table | None = None,
) -> int:
    """Refresh urban/context using cost rows joined by directed edge key (8.1)."""
    schema = pq.read_schema(features_path)
    if "context" not in schema.names:
        raise ValueError(f"{features_path} has no context column")
    if "edge_key" in schema.names:
        identity = "edge_key"
        context_sql = f"""
            SELECT edge_key, is_urban
            FROM read_parquet('{speeds._sql_path(costs_path)}')
        """
    elif "segment" in schema.names and segment_edges is not None:
        identity = "segment"
        con.register("_urban_segment_edges", segment_edges)
        context_sql = f"""
            SELECT segment, bool_or(c.is_urban) AS is_urban
            FROM (
                SELECT segment, unnest(edge_keys) AS edge_key
                FROM _urban_segment_edges
            ) s
            JOIN read_parquet('{speeds._sql_path(costs_path)}') c USING (edge_key)
            GROUP BY segment
            HAVING count(DISTINCT c.is_urban) = 1
        """
    else:
        raise ValueError(
            f"{features_path} must be keyed by edge_key or mapped segment"
        )

    cost_duplicates = con.execute(
        "SELECT count(*) - count(DISTINCT edge_key) "
        "FROM read_parquet(?)",
        [str(costs_path)],
    ).fetchone()[0]
    if cost_duplicates:
        raise ValueError(f"car costs contain {cost_duplicates} duplicate edge keys")
    feature_rows, feature_keys = con.execute(
        f"SELECT count(*), count(DISTINCT {identity}) "
        f"FROM read_parquet(?)",
        [str(features_path)],
    ).fetchone()
    if feature_rows != feature_keys:
        raise ValueError(f"{features_path} contains duplicate {identity} values")

    con.execute(
        f"CREATE OR REPLACE TEMP VIEW _urban_feature_context AS {context_sql}"
    )
    missing, conflicting = con.execute(
        f"""SELECT count(*) FILTER (WHERE c.is_urban IS NULL),
                   count(*) FILTER (WHERE c.is_urban IS NOT NULL
                       AND f.context IS DISTINCT FROM
                           CASE WHEN c.is_urban THEN 'urban' ELSE 'rural' END)
            FROM read_parquet(?) f
            LEFT JOIN _urban_feature_context c USING ({identity})""",
        [str(features_path)],
    ).fetchone()
    if missing:
        raise ValueError(
            f"{missing} {identity} values in {features_path} have no cost context"
        )

    exclude = "context, urban" if "urban" in schema.names else "context"
    temporary = features_path.with_name(features_path.stem + ".tmp.parquet")
    try:
        con.execute(
            f"""COPY (
                SELECT f.* EXCLUDE ({exclude}),
                       c.is_urban AS urban,
                       CASE WHEN c.is_urban THEN 'urban' ELSE 'rural' END AS context
                FROM read_parquet(?) f
                JOIN _urban_feature_context c USING ({identity})
            ) TO '{speeds._sql_path(temporary)}'
            (FORMAT PARQUET, COMPRESSION ZSTD)""",
            [str(features_path)],
        )
        output_rows, output_keys = con.execute(
            f"SELECT count(*), count(DISTINCT {identity}) "
            f"FROM read_parquet(?)",
            [str(temporary)],
        ).fetchone()
        if output_rows != feature_rows or output_keys != feature_keys:
            raise ValueError(f"urban refresh changed rows in {features_path}")
        replace_with_retry(temporary, features_path)
    finally:
        temporary.unlink(missing_ok=True)
    logger.info(
        "refreshed %s urban flags; %s context labels differed from costs",
        feature_rows,
        conflicting,
    )
    return feature_rows


def refresh_urban_columns(
    con: duckdb.DuckDBPyConnection,
    *,
    costs_path: Path,
    fit_features_path: Path,
    fit_checkpoint: Path,
    edge_features_path: Path,
    edge_checkpoint: Path,
    segment_edges: pa.Table,
    fit_signature: dict[str, Any],
    edge_signature_base: dict[str, Any],
) -> tuple[int, int, dict[str, Any], dict[str, Any]]:
    """Update feature caches and checkpoint signatures without recomputation."""
    fit_count = _refresh_feature_context(
        con, fit_features_path, costs_path, segment_edges=segment_edges
    )
    _save_checkpoint(fit_checkpoint, fit_signature, fit_features_path)
    edge_count = _refresh_feature_context(con, edge_features_path, costs_path)
    edge_signature = {
        **edge_signature_base,
        "fit": _file_signature(fit_features_path),
    }
    _save_checkpoint(edge_checkpoint, edge_signature, edge_features_path)
    return fit_count, edge_count, fit_signature, edge_signature


def main(argv: list[str] | None = None) -> int:
    """Run resumable pilot edge-feature batches without refitting (sections 8.1, 12)."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=int, required=True)
    parser.add_argument("--workers", type=int, help="parallel batches within this area")
    parser.add_argument(
        "--compare-existing", action="store_true",
        help="require exact equality with the existing all-edge features",
    )
    cost_source = parser.add_mutually_exclusive_group()
    cost_source.add_argument(
        "--baseline-costs",
        type=Path,
        help="use the same checkpointed unfitted costs as radar matching and fit",
    )
    cost_source.add_argument(
        "--refresh-urban-only",
        action="store_true",
        help=(
            "refresh urban/context columns from car costs without recomputing "
            "features"
        ),
    )
    parser.add_argument(
        "--network-config", type=Path, default=Path("config/network.yaml")
    )
    parser.add_argument("--pilot-config", type=Path, default=Path("config/pilot.yaml"))
    args = parser.parse_args(argv)
    if args.refresh_urban_only and args.compare_existing:
        raise ValueError("exact comparison requires recomputing edge features")
    network = load_network_config(args.network_config)
    workers = (
        args.workers
        if args.workers is not None else network.speed_features.batch_workers
    )
    if workers < 1:
        raise ValueError("workers must be positive")
    pilot = load_pilot_config(args.pilot_config)
    cfg = network.radar_speeds
    if (
        args.state != cfg.state
        or args.state not in pilot.years
        or cfg.department != pilot.department
    ):
        raise ValueError(
            "edge features require the configured radar pilot state and department"
        )
    root = args.pilot_config.resolve().parent.parent
    base = root / pilot.paths["base"] / "network" / str(args.state) / "pilot"
    edges, nodes, costs = (
        base / "edges.parquet",
        base / "nodes.parquet",
        base / "car_costs.parquet",
    )
    if args.baseline_costs is not None:
        costs = (
            args.baseline_costs
            if args.baseline_costs.is_absolute()
            else root / args.baseline_costs
        )
        _validate_unfitted_costs(edges, costs, costs.parent / "car.json", network)
    land = root / pilot.paths["interim"] / "landgrid"
    origins = land / f"origins_{args.state}_200m_composition.parquet"
    jobs = land / f"jobs_{args.state}_200m.parquet"
    out = root / cfg.output_directory
    out.mkdir(parents=True, exist_ok=True)
    fit_path = out / f"radar_fit_features_{args.state}.parquet"
    matched = [out / f"{item.source_id}_matched.parquet" for item in cfg.files]
    log_dir = root / cfg.log_directory
    log_dir.mkdir(parents=True, exist_ok=True)
    task = (
        f"speed_features_urban_refresh_{args.state}"
        if args.refresh_urban_only
        else f"speed_features_{args.state}"
    )
    log = log_dir / f"{date.today()}_{task}.log"
    summary = log_dir / f"{date.today()}_{task}_summary.md"
    handler = logging.FileHandler(log, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    started = time.monotonic()
    con = open_connection()
    try:
        fit_signature = _fit_feature_signature(
            edges, nodes, costs, origins, jobs, matched, network
        )
        if args.refresh_urban_only:
            con.execute("LOAD spatial")
            segments, _ = radar_speeds.load_segments(con, edges, costs, network)
            car_signature = {
                "version": _CAR_BUILD_VERSION,
                "edges": _file_signature(edges),
                "config": network.car_speed.model_dump(mode="json"),
            }
            car_checkpoint = (
                root
                / pilot.paths["interim"]
                / "osm"
                / str(args.state)
                / "pilot"
                / "costs"
                / "car.json"
            )
            edge_signature_base = _edge_feature_signature(
                fit_path, fit_signature, network
            )
            edge_signature_base.pop("fit")
            fit_count, edge_count, _, _ = refresh_urban_columns(
                con,
                costs_path=costs,
                fit_features_path=fit_path,
                fit_checkpoint=out / f"radar_fit_features_{args.state}.json",
                edge_features_path=out / f"edge_features_{args.state}.parquet",
                edge_checkpoint=out / f"edge_features_{args.state}.json",
                segment_edges=segments.select(["segment", "edge_keys"]),
                fit_signature=fit_signature,
                edge_signature_base=edge_signature_base,
            )
            _save_checkpoint(car_checkpoint, car_signature, costs)
            _report(
                con,
                out / f"edge_features_{args.state}.parquet",
                root / cfg.report_path,
                network.radar_speeds.report_suppression_count,
            )
            summary.write_text(
                "# Urban-context refresh summary\n\n"
                f"Inputs: {costs}, {edges}\n\n"
                f"- Radar fit features refreshed: {fit_count:,}\n"
                f"- All-edge features refreshed: {edge_count:,}\n"
                f"- Signatures: {fit_path.with_suffix('.json')}, "
                f"{(out / f'edge_features_{args.state}.parquet').with_suffix('.json')}"
                "\n"
                f"- Elapsed: {time.monotonic() - started:.1f} s\n"
                "- Warnings: no predictors were recomputed; restricted grid "
                "values were not read or written.\n"
                f"- Car-cost signature: {car_checkpoint}\n",
                encoding="utf-8",
            )
            logger.info("urban/context refresh completed")
            return 0
        if not _checkpoint_matches(
            out / f"radar_fit_features_{args.state}.json", fit_signature, fit_path
        ):
            raise ValueError(
                "existing radar fit features are missing or stale; no fit was run"
            )
        con.execute("LOAD spatial")
        segments, _ = radar_speeds.load_segments(con, edges, costs, network)
        fit = pq.read_table(fit_path)
        if len(set(fit["segment"].to_pylist())) != len(fit):
            raise ValueError("duplicate segments in radar fit features")
        signature = _edge_feature_signature(fit_path, fit_signature, network)
        parts_dir = out / f"edge_features_{args.state}_parts"
        parts_dir.mkdir(parents=True, exist_ok=True)
        size = network.speed_features.batch_segments
        starts = list(range(0, len(segments), size))
        paths = [str(parts_dir / f"{start:012d}.parquet") for start in starts]

        def part_signature(start: int) -> dict[str, Any]:
            return {
                **signature,
                "start": start,
                "count": min(size, len(segments) - start),
            }

        if any(
            not _checkpoint_matches(
                (parts_dir / f"{start:012d}.parquet").with_suffix(".json"),
                part_signature(start),
                parts_dir / f"{start:012d}.parquet",
            )
            for start in starts
        ):
            speed_fit._create_activity_cells(
                con, origins_path=origins, jobs_path=jobs, network=network,
                table_name="_edge_activity_temp",
            )
            con.execute(
                "CREATE TABLE _edge_activity_shared AS "
                "SELECT * FROM _edge_activity_temp"
            )
            con.execute("DROP TABLE _edge_activity_temp")

        def process_batch(start: int) -> int:
            part = parts_dir / f"{start:012d}.parquet"
            checkpoint = part.with_suffix(".json")
            batch_signature = part_signature(start)
            with con.cursor() as batch_con:
                if _checkpoint_matches(checkpoint, batch_signature, part):
                    result = pq.read_table(part)
                    logger.info("reusing batch %s", start)
                else:
                    logger.info("computing batch %s", start)
                    result = compute_batch(
                        batch_con, edges, nodes, origins, jobs, segments, network,
                        parts_dir / f"{start:012d}.targets.tmp.parquet",
                        segments.slice(start, size),
                        activity_table="_edge_activity_shared",
                    )
                    temporary = part.with_suffix(".tmp.parquet")
                    try:
                        pq.write_table(result, temporary)
                        replace_with_retry(temporary, part)
                    finally:
                        temporary.unlink(missing_ok=True)
                    _save_checkpoint(checkpoint, batch_signature, part)
                return compare_matched(
                    batch_con, result, fit, network.speed_features.comparison_tolerance
                )

        matched_count = 0
        with ThreadPoolExecutor(max_workers=workers) as executor:
            futures = [executor.submit(process_batch, start) for start in starts]
            completed = False
            try:
                for future in as_completed(futures):
                    matched_count += future.result()
                completed = True
            finally:
                if not completed:
                    for future in futures:
                        future.cancel()
        if matched_count != len(fit):
            raise ValueError(
                "not all radar fit segments were checked against edge features"
            )
        con.register(
            "_all_physical_segments",
            segments.select(["segment", "edge_keys", "untagged"]),
        )
        output = out / f"edge_features_{args.state}.parquet"
        temporary = output.with_suffix(".tmp.parquet")
        try:
            con.execute(
                f"""COPY (
                    SELECT unnest(s.edge_keys) AS edge_key, s.untagged,
                           f.* EXCLUDE (segment),
                           exp(f.activity_density_400m_log) - 1
                               AS activity_density_400m,
                           exp(f.activity_density_4km_log) - 1 AS activity_density_4km
                    FROM read_parquet(?) f JOIN _all_physical_segments s USING (segment)
                ) TO '{speeds._sql_path(temporary)}'
                (FORMAT PARQUET, COMPRESSION ZSTD)""",
                [paths],
            )
            expected = pc.sum(pc.list_value_length(segments["edge_keys"])).as_py()
            actual, unique = con.execute(
                "SELECT count(*), count(DISTINCT edge_key) FROM read_parquet(?)",
                [str(temporary)],
            ).fetchone()
            if actual != expected or unique != expected:
                raise ValueError(
                    "edge feature output has missing or duplicate directed edges"
                )
            if args.compare_existing:
                checked = compare_feature_files(con, output, temporary)
                logger.info(
                    "exactly compared %s existing directed-edge features", checked
                )
            replace_with_retry(temporary, output)
        finally:
            temporary.unlink(missing_ok=True)
        _save_checkpoint(output.with_suffix(".json"), signature, output)
        _report(con, output, root / cfg.report_path, cfg.report_suppression_count)
        summary.write_text(
            f"# Edge features run summary\n\nInputs: {edges}, {costs}, {nodes}, "
            f"{origins}, {jobs}, {fit_path}\n\n"
            f"- Directed edges: {actual:,}\n"
            f"- Matched segments checked: {matched_count:,}\n"
            f"- Elapsed: {time.monotonic() - started:.1f} s\n"
            f"- Exact comparison with existing output: {args.compare_existing}\n"
            "- Warnings: activity uses restricted inputs; fit definitions "
            "are provisional.\n"
            f"- Outputs: {output}, {root / cfg.report_path}\n",
            encoding="utf-8",
        )
        logger.info("completed %s", output)
    except Exception:
        logger.exception("edge feature construction failed")
        summary.write_text(
            f"# Edge features run summary\n\nFailed; see {log}.\n", encoding="utf-8"
        )
        raise
    finally:
        con.close()
        logger.removeHandler(handler)
        handler.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
