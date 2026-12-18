"""Compare fitted urban/rural context rules on the 2021 pilot (section 8.1)."""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import time
from datetime import date
from pathlib import Path
from typing import Any

import duckdb
import numpy as np
import pyarrow as pa
from acquire.manifest import load_manifest
from common.config import load_pilot_config
from common.duckdb_io import open_connection
from common.fileio import replace_with_retry

from mobgrid.osm import radar_speeds, speed_features, speed_fit, speeds
from mobgrid.osm.config import NetworkConfig, load_network_config
from mobgrid.osm.costs import _checkpoint_matches, _file_signature, _save_checkpoint
from mobgrid.osm.edges import _strongly_connected_components

logger = logging.getLogger(__name__)
_HEADING = "## Urban/rural context-rule comparison"
_NEIGHBOURS = ((1, 0), (0, 1), (1, 1), (-1, 1))
_RULES = ("a", "b", "c")


def _connected_cell_areas(
    cell_ids: np.ndarray, cell_size_m: int
) -> tuple[np.ndarray, np.ndarray]:
    """Return sorted occupied cell ids and their 8-connected area in km²."""
    cells = np.unique(np.asarray(cell_ids, dtype=np.int64))
    if cell_size_m <= 0:
        raise ValueError("cell size must be positive")
    if not len(cells):
        return cells, np.empty(0, dtype=np.float64)

    rows = cells // 100_000
    columns = cells % 100_000
    source_parts: list[np.ndarray] = []
    target_parts: list[np.ndarray] = []
    for dx, dy in _NEIGHBOURS:
        neighbour_x = columns + dx
        neighbour_y = rows + dy
        valid = (neighbour_x >= 0) & (neighbour_x < 100_000)
        neighbour_ids = neighbour_y * 100_000 + neighbour_x
        positions = np.searchsorted(cells, neighbour_ids)
        in_range = positions < len(cells)
        valid &= in_range
        valid &= cells[np.minimum(positions, len(cells) - 1)] == neighbour_ids
        source = np.flatnonzero(valid)
        target = positions[valid]
        source_parts.extend((source, target))
        target_parts.extend((target, source))

    sources = np.concatenate(source_parts)
    targets = np.concatenate(target_parts)
    degree = np.bincount(sources, minlength=len(cells))
    indptr = np.empty(len(cells) + 1, dtype=np.int64)
    indptr[0] = 0
    np.cumsum(degree, out=indptr[1:])
    order = np.argsort(sources, kind="stable")
    indices = targets[order].astype(np.int64, copy=False)
    labels, component_sizes, _ = _strongly_connected_components(
        indptr, indices, indptr, indices
    )
    area_per_cell = (
        component_sizes[labels].astype(np.float64) * cell_size_m**2 / 1_000_000
    )
    return cells, area_per_cell


def _fit_threshold(
    values: np.ndarray,
    urban_labels: np.ndarray,
    length_weights: np.ndarray,
    *,
    allow_zero: bool = True,
) -> tuple[float, float]:
    """Fit the length-weighted separator on tagged edges; urban is >= threshold."""
    values = np.asarray(values, dtype=np.float64)
    labels = np.asarray(urban_labels, dtype=np.bool_)
    weights = np.asarray(length_weights, dtype=np.float64)
    if values.ndim != 1 or labels.ndim != 1 or weights.ndim != 1:
        raise ValueError("threshold inputs must be one-dimensional")
    if not (len(values) == len(labels) == len(weights)):
        raise ValueError("threshold inputs must have equal lengths")
    valid = np.isfinite(values) & np.isfinite(weights) & (weights > 0)
    values, labels, weights = values[valid], labels[valid], weights[valid]
    if not len(values) or not labels.any() or labels.all():
        raise ValueError("threshold fit requires positive lengths in both classes")

    order = np.argsort(values, kind="stable")
    values, labels, weights = values[order], labels[order], weights[order]
    starts = np.concatenate(
        ([0], np.flatnonzero(values[1:] != values[:-1]) + 1)
    )
    urban_by_value = np.add.reduceat(weights * labels, starts)
    rural_by_value = np.add.reduceat(weights * ~labels, starts)
    urban_total = float(urban_by_value.sum())
    rural_total = float(rural_by_value.sum())
    urban_below = np.concatenate(([0.0], np.cumsum(urban_by_value)[:-1]))
    rural_below = np.concatenate(([0.0], np.cumsum(rural_by_value)[:-1]))
    candidates = values[starts]
    correct = urban_total - urban_below + rural_below
    if not allow_zero:
        positive = candidates > 0
        candidates, correct = candidates[positive], correct[positive]
    all_rural_threshold = float(np.nextafter(values[-1], np.inf))
    candidates = np.append(candidates, all_rural_threshold)
    correct = np.append(correct, rural_total)
    best = int(np.argmax(correct))
    return float(candidates[best]), float(correct[best] / (urban_total + rural_total))


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _validate_cached_inputs(
    root: Path,
    network: NetworkConfig,
    edges: Path,
    nodes: Path,
    costs: Path,
    origins: Path,
    jobs: Path,
    matched: list[Path],
    density: Path,
    features: Path,
) -> dict[str, Any]:
    """Require current fit, edge-feature and road-density checkpoints."""
    cfg = network.radar_speeds
    output = root / cfg.output_directory
    fit_features = output / f"radar_fit_features_{cfg.state}.parquet"
    fit_signature = {
        "edges": _file_signature(edges),
        "nodes": _file_signature(nodes),
        "costs": _file_signature(costs),
        "origins": _file_signature(origins),
        "jobs": _file_signature(jobs),
        "matched": [_file_signature(path) for path in matched],
        "logic_sha256": _sha256(Path(speed_fit.__file__)),
        "fit_config": cfg.fit.model_dump(mode="json"),
        "car_config": network.car_speed.model_dump(mode="json"),
        "oneway_yes": list(network.oneway_yes),
        "oneway_reverse": list(network.oneway_reverse),
    }
    if not _checkpoint_matches(
        output / f"radar_fit_features_{cfg.state}.json",
        fit_signature,
        fit_features,
    ):
        raise ValueError("radar fit-feature checkpoint is missing or stale")

    edge_signature = {
        "fit": _file_signature(fit_features),
        "inputs": fit_signature,
        "load_segments_sha256": _sha256(Path(radar_speeds.__file__)),
        "speeds_sha256": _sha256(Path(speeds.__file__)),
        "logic_sha256": _sha256(Path(speed_features.__file__)),
        "settings": network.speed_features.model_dump(mode="json"),
    }
    if not _checkpoint_matches(
        features.with_suffix(".json"), edge_signature, features
    ):
        raise ValueError("all-edge feature checkpoint is missing or stale")

    density_signature = {
        "version": 1,
        "edges": _file_signature(edges),
        "cell_m": network.car_speed.urban_density.grid_cell_m,
        "radius_m": network.car_speed.urban_density.radius_m,
    }
    density_metadata = density.with_suffix(".json")
    if not density_metadata.is_file() or not density.is_file():
        raise ValueError(f"road-density checkpoint is missing: {density}")
    if json.loads(density_metadata.read_text(encoding="utf-8")) != {
        "signature": density_signature,
        "output": _file_signature(density),
    }:
        raise ValueError("road-density checkpoint is stale")
    return {
        "edges": _file_signature(edges),
        "nodes": _file_signature(nodes),
        "costs": _file_signature(costs),
        "origins": _file_signature(origins),
        "jobs": _file_signature(jobs),
        "matched": [_file_signature(path) for path in matched],
        "density": _file_signature(density),
        "features": _file_signature(features),
        "fit_config": cfg.fit.model_dump(mode="json"),
        "car_config": network.car_speed.model_dump(mode="json"),
        "logic_sha256": _sha256(Path(__file__)),
    }


def _build_context_edges(
    con: duckdb.DuckDBPyConnection,
    edges: Path,
    density: Path,
    features: Path,
    grid_cell_m: int,
) -> None:
    """Join directed car edges with physical-segment built-up membership (8.1)."""
    con.execute(f"""
        CREATE OR REPLACE TEMP TABLE _context_edges AS
        WITH ranked AS (
            SELECT e.edge_key, e.way_id,
                   try_cast(split_part(e.edge_key, ':', 2) AS BIGINT)
                       AS segment_index,
                   e.speed_context, e.length_m, e.geometry_wkb,
                   f.road_class, f.tile_id, f.intersection_density_400m,
                   f.untagged, d.road_density_km,
                   min(e.edge_key) OVER (
                       PARTITION BY e.way_id, split_part(e.edge_key, ':', 2)
                   ) AS physical_key,
                   row_number() OVER (
                       PARTITION BY e.way_id,
                                    split_part(e.edge_key, ':', 2)
                       ORDER BY e.edge_key
                   ) AS direction_rank
            FROM read_parquet('{speeds._sql_path(edges)}') e
            JOIN read_parquet('{speeds._sql_path(features)}') f USING (edge_key)
            JOIN read_parquet('{speeds._sql_path(density)}') d USING (edge_key)
            WHERE e.mode = 'car'
        ), physical_cells AS (
            SELECT physical_key,
                   ST_X(ST_Centroid(ST_GeomFromWKB(geometry_wkb))) AS x,
                   ST_Y(ST_Centroid(ST_GeomFromWKB(geometry_wkb))) AS y
            FROM ranked WHERE direction_rank = 1
        )
        SELECT (dense_rank() OVER (ORDER BY r.physical_key) - 1)::BIGINT
                   AS segment,
               r.edge_key, coalesce(r.road_class, '(unknown)') AS road_class,
               r.tile_id, r.speed_context, r.length_m::DOUBLE AS length_m,
               r.untagged, r.road_density_km::DOUBLE AS road_density_km,
               r.intersection_density_400m::DOUBLE
                   AS intersection_density_400m,
               (floor(y / {grid_cell_m!r})::BIGINT * 100000
                   + floor(x / {grid_cell_m!r})::BIGINT) AS cell_id
        FROM ranked r
        JOIN physical_cells p USING (physical_key)
    """)
    count, missing = con.execute("""
        SELECT count(*),
               count(*) FILTER (
                   WHERE road_density_km IS NULL
                      OR intersection_density_400m IS NULL
                      OR length_m IS NULL OR length_m <= 0
               )
        FROM _context_edges
    """).fetchone()
    if not count or missing:
        raise ValueError(f"invalid or incomplete directed edge features: {missing}")


def _thresholds(
    con: duckdb.DuckDBPyConnection,
    network: NetworkConfig,
    edges_path: Path,
    density_path: Path,
) -> dict[str, dict[str, float | str]]:
    """Fit all three cutoffs using tagged directed edges and their lengths."""
    con.execute(f"""
        CREATE OR REPLACE TEMP TABLE _car_edges AS
        SELECT edge_key, speed_context, length_m
        FROM read_parquet('{speeds._sql_path(edges_path)}')
        WHERE mode = 'car'
    """)
    con.execute(f"""
        CREATE OR REPLACE TEMP TABLE _car_edge_densities AS
        SELECT edge_key, road_density_km
        FROM read_parquet('{speeds._sql_path(density_path)}')
    """)
    road_threshold, road_agreement = speeds._fit_density_threshold(
        con, network.car_speed
    )
    if road_agreement is None:
        raise ValueError("road-density threshold requires urban and rural tags")

    tagged = con.execute("""
        SELECT intersection_density_400m, area_km2, length_m,
               speed_context = 'urban' AS is_urban
        FROM _context_edges
        WHERE speed_context IN ('urban', 'rural')
    """).to_arrow_table()
    weights = tagged["length_m"].to_numpy(zero_copy_only=False)
    labels = tagged["is_urban"].to_numpy(zero_copy_only=False)
    intersection_threshold, intersection_agreement = _fit_threshold(
        tagged["intersection_density_400m"].to_numpy(zero_copy_only=False),
        labels,
        weights,
    )
    area_threshold, area_agreement = _fit_threshold(
        tagged["area_km2"].to_numpy(zero_copy_only=False),
        labels,
        weights,
        allow_zero=False,
    )
    return {
        "a": {
            "threshold": road_threshold,
            "agreement": road_agreement,
            "units": "km of road within 500 m",
        },
        "b": {
            "threshold": intersection_threshold,
            "agreement": intersection_agreement,
            "units": "intersections per km² within 400 m",
        },
        "c": {
            "threshold": area_threshold,
            "agreement": area_agreement,
            "units": "km² in the contiguous inhabited-cell area",
        },
    }


def _score(
    con: duckdb.DuckDBPyConnection,
    thresholds: dict[str, dict[str, float | str]],
    matched: list[Path],
) -> tuple[list[dict[str, Any]], dict[str, dict[str, float]]]:
    """Calculate length-weighted label agreement and changes from rule (a)."""
    predicates = {
        "a": f"road_density_km >= {thresholds['a']['threshold']!r}",
        "b": (
            "intersection_density_400m >= "
            f"{thresholds['b']['threshold']!r}"
        ),
        "c": f"area_km2 >= {thresholds['c']['threshold']!r}",
    }
    con.execute(f"""
        CREATE OR REPLACE TEMP TABLE _context_predictions AS
        SELECT *, {predicates['a']} AS predicted_a,
                  {predicates['b']} AS predicted_b,
                  {predicates['c']} AS predicted_c
        FROM _context_edges
    """)
    radar_paths = ", ".join(
        f"'{speeds._sql_path(path)}'" for path in matched
    )
    con.execute(f"""
        CREATE OR REPLACE TEMP TABLE _radar_context_labels AS
        SELECT segment,
               count(*) FILTER (WHERE limite <= 50)::BIGINT AS urban_records,
               count(*) FILTER (WHERE limite >= 70)::BIGINT AS rural_records
        FROM read_parquet([{radar_paths}])
        GROUP BY segment
        HAVING count(*) FILTER (WHERE limite <= 50 OR limite >= 70) > 0
    """)
    score_parts = []
    for rule in _RULES:
        prediction = f"predicted_{rule}"
        score_parts.extend(
            [
                f"""SELECT '{rule}' AS rule, 'OSM tags' AS labels,
                    road_class, tile_id, length_m,
                    ({prediction} = (speed_context = 'urban'))::DOUBLE AS score
                FROM _context_predictions
                WHERE speed_context IN ('urban', 'rural')""",
                f"""SELECT '{rule}' AS rule, 'Radar limits' AS labels,
                    e.road_class, e.tile_id, e.length_m,
                    CASE WHEN e.{prediction}
                         THEN r.urban_records::DOUBLE
                                  / (r.urban_records + r.rural_records)
                         ELSE r.rural_records::DOUBLE
                                  / (r.urban_records + r.rural_records)
                    END AS score
                FROM _context_predictions e
                JOIN _radar_context_labels r USING (segment)
                WHERE e.untagged""",
            ]
        )
    con.execute(
        "CREATE OR REPLACE TEMP TABLE _context_scores AS "
        + " UNION ALL ".join(score_parts)
    )
    aggregate_rows = con.execute("""
        WITH scoped AS (
            SELECT rule, labels, 'All classes' AS scope, tile_id, length_m, score
            FROM _context_scores
            UNION ALL
            SELECT rule, labels, road_class AS scope, tile_id, length_m, score
            FROM _context_scores
        ), overall AS (
            SELECT rule, labels, scope,
                   sum(length_m * score) / sum(length_m) AS agreement,
                   sum(length_m) / 1000 AS matched_km,
                   count(*) AS edges
            FROM scoped
            GROUP BY rule, labels, scope
        ), by_tile AS (
            SELECT rule, labels, scope, tile_id,
                   sum(length_m * score) / sum(length_m) AS agreement
            FROM scoped
            GROUP BY rule, labels, scope, tile_id
        ), tile_summary AS (
            SELECT rule, labels, scope, count(*) AS tiles,
                   quantile_cont(agreement, [0.1, 0.5, 0.9]) AS quantiles
            FROM by_tile
            GROUP BY rule, labels, scope
        )
        SELECT o.rule, o.labels, o.scope, o.agreement, o.matched_km,
               o.edges, t.tiles, t.quantiles
        FROM overall o JOIN tile_summary t USING (rule, labels, scope)
        ORDER BY o.labels, o.rule, o.scope
    """).fetchall()
    scores = [
        {
            "rule": rule,
            "labels": labels,
            "scope": scope,
            "agreement": float(agreement),
            "matched_km": float(matched_km),
            "edges": int(edges),
            "tiles": int(tiles),
            "tile_quantiles": [float(value) for value in quantiles],
        }
        for rule, labels, scope, agreement, matched_km, edges, tiles, quantiles
        in aggregate_rows
    ]
    change_rows = con.execute("""
        SELECT 'b' AS rule,
               sum(length_m) FILTER (WHERE predicted_a != predicted_b) / 1000,
               sum(length_m) FILTER (WHERE NOT predicted_a AND predicted_b) / 1000,
               sum(length_m) FILTER (WHERE predicted_a AND NOT predicted_b) / 1000
        FROM _context_predictions
        WHERE speed_context IS NULL
        UNION ALL
        SELECT 'c',
               sum(length_m) FILTER (WHERE predicted_a != predicted_c) / 1000,
               sum(length_m) FILTER (WHERE NOT predicted_a AND predicted_c) / 1000,
               sum(length_m) FILTER (WHERE predicted_a AND NOT predicted_c) / 1000
        FROM _context_predictions
        WHERE speed_context IS NULL
    """).fetchall()
    changes = {
        rule: {
            "total_km": float(total or 0),
            "rural_to_urban_km": float(to_urban or 0),
            "urban_to_rural_km": float(to_rural or 0),
        }
        for rule, total, to_urban, to_rural in change_rows
    }
    return scores, changes


def _count(value: int, cutoff: int) -> str:
    return f"<{cutoff}" if value < cutoff else f"{value:,}"


def _render_report(
    result: dict[str, Any],
    *,
    cutoff: int,
    grid_cell_m: int,
    road_radius_m: float,
    intersection_radius_m: int,
) -> list[str]:
    """Render aggregate-only comparison results without tile identifiers."""
    lines = [
        _HEADING,
        "",
        "The three cutoffs are fitted by maximum length-weighted agreement on "
        "directed car edges with urban/rural OSM context tags; tagged contexts "
        "are the in-sample labels. Rule (a) reuses the current road-density fit. Rule "
        "(b) uses the all-edge intersection-density feature. Rule (c) uses "
        f"{grid_cell_m} m origin cells with `ind > 0`, joined by edge or corner "
        "contact; an edge is a member when its centroid falls in such a cell. "
        "Its threshold is the minimum contiguous area size. Radar-limit labels "
        "are on untagged matched segments; limits ≤50 km/h are urban, ≥70 km/h "
        "are rural, and other values are excluded. For mixed segment labels, "
        "the directed-edge score is the share of qualifying measurements that "
        "agree. Directed car-edge length weights all scores and context changes. "
        "Counts below "
        f"{cutoff} are shown as <{cutoff}.",
        "",
        "| Rule | Fitted threshold | Tagged agreement |",
        "|---|---:|---:|",
    ]
    for rule in _RULES:
        item = result["thresholds"][rule]
        lines.append(
            f"| {rule} | {item['threshold']:.6g} {item['units']} | "
            f"{item['agreement']:.1%} |"
        )
    lines.extend(
        [
            "",
            "Length-weighted label agreement overall and by road class. The tile "
            "columns summarize per-10 km-tile agreements (P10, median, P90); "
            "tile identifiers are not published.",
            "",
            "| Rule | Labels | Scope | Directed km | Edges | Agreement | "
            "Tile P10 | Tile median | Tile P90 | Tiles |",
            "|---|---|---|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for row in result["scores"]:
        q10, median, q90 = row["tile_quantiles"]
        lines.append(
            f"| {row['rule']} | {row['labels']} | {row['scope']} | "
            f"{row['matched_km']:.2f} | {_count(row['edges'], cutoff)} | "
            f"{row['agreement']:.1%} | {q10:.1%} | {median:.1%} | "
            f"{q90:.1%} | {_count(row['tiles'], cutoff)} |"
        )
    lines.extend(
        [
            "",
            f"Context changes apply only where no OSM context tag overrides the "
            f"fallback rule. They are directed car-edge length; the "
            f"road-density radius is {road_radius_m:g} m and the intersection "
            f"density radius is {intersection_radius_m} m.",
            "",
            "| Alternative vs (a) | Changed km | Rural to urban (km) | "
            "Urban to rural (km) |",
            "|---|---:|---:|---:|",
        ]
    )
    for rule in ("b", "c"):
        row = result["changes"][rule]
        lines.append(
            f"| {rule} | {row['total_km']:.2f} | "
            f"{row['rural_to_urban_km']:.2f} | {row['urban_to_rural_km']:.2f} |"
        )
    lines.extend(
        [
            "",
            "This comparison is diagnostic only; the existing road-density "
            "context rule remains in use.",
        ]
    )
    return lines


def _write_report(path: Path, lines: list[str]) -> None:
    """Replace only this report section and preserve other report content."""
    if not path.is_file():
        raise FileNotFoundError(f"build the radar-speed report first: {path}")
    existing = path.read_text(encoding="utf-8")
    before, marker, after = existing.partition(_HEADING)
    if marker:
        _, separator, tail = after.partition("\n## ")
        after = "\n## " + tail if separator else ""
    else:
        after = ""
    temporary = path.with_suffix(".tmp.md")
    try:
        temporary.write_text(
            before.rstrip() + "\n\n" + "\n".join(lines) + "\n" + after,
            encoding="utf-8",
        )
        replace_with_retry(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _run(
    con: duckdb.DuckDBPyConnection,
    *,
    root: Path,
    network: NetworkConfig,
    edges: Path,
    nodes: Path,
    costs: Path,
    origins: Path,
    jobs: Path,
    matched: list[Path],
    density: Path,
    features: Path,
) -> dict[str, Any]:
    """Fit and score the three context thresholds on pilot inputs (8.1)."""
    con.execute("LOAD spatial")
    con.execute(
        "SELECT cell_id, ind FROM read_parquet(?) LIMIT 0", [str(origins)]
    )
    con.execute("SELECT cell_id, jobs FROM read_parquet(?) LIMIT 0", [str(jobs)])
    input_signatures = _validate_cached_inputs(
        root, network, edges, nodes, costs, origins, jobs, matched, density, features
    )
    _build_context_edges(
        con,
        edges,
        density,
        features,
        network.radar_speeds.fit.activity_grid_cell_m,
    )

    occupied = con.execute(
        "SELECT DISTINCT cell_id FROM read_parquet(?) WHERE ind > 0 ORDER BY cell_id",
        [str(origins)],
    ).to_arrow_table()["cell_id"].to_numpy(zero_copy_only=False)
    if not len(occupied):
        raise ValueError("origins grid has no cells with positive ind")
    cell_ids, area_km2 = _connected_cell_areas(
        occupied, network.radar_speeds.fit.activity_grid_cell_m
    )
    con.register(
        "_built_cell_areas",
        pa.table({"cell_id": cell_ids, "area_km2": area_km2}),
    )
    con.execute("""
        CREATE OR REPLACE TEMP TABLE _context_with_areas AS
        SELECT e.*, coalesce(a.area_km2, 0.0) AS area_km2
        FROM _context_edges e
        LEFT JOIN _built_cell_areas a USING (cell_id)
    """)
    con.execute(
        "CREATE OR REPLACE TEMP TABLE _context_edges AS "
        "SELECT * FROM _context_with_areas"
    )

    thresholds = _thresholds(con, network, edges, density)
    scores, changes = _score(con, thresholds, matched)
    return {
        "thresholds": thresholds,
        "scores": scores,
        "changes": changes,
        "inputs": input_signatures,
    }


def main(argv: list[str] | None = None) -> int:
    """Run the resumable 2021 urban/rural context comparison (8.1)."""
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
    cfg = network.radar_speeds
    if args.state != cfg.state or args.state not in pilot.years:
        raise ValueError("context comparison supports only the configured radar state")
    if cfg.department != pilot.department:
        raise ValueError("radar boundary does not match the configured pilot")

    root = args.pilot_config.resolve().parent.parent
    base = root / pilot.paths["base"] / "network" / str(args.state) / "pilot"
    land = root / pilot.paths["interim"] / "landgrid"
    edges, nodes, costs = (
        base / "edges.parquet",
        base / "nodes.parquet",
        base / "car_costs.parquet",
    )
    origins = land / f"origins_{args.state}_200m_composition.parquet"
    jobs = land / f"jobs_{args.state}_200m.parquet"
    output_dir = root / cfg.output_directory
    matched = [output_dir / f"{item.source_id}_matched.parquet" for item in cfg.files]
    density = (
        root
        / pilot.paths["interim"]
        / "osm"
        / str(args.state)
        / "pilot"
        / "speeds"
        / "density.parquet"
    )
    features = output_dir / f"edge_features_{args.state}.parquet"

    sources = {source.id: source for source in load_manifest(args.manifest)}
    raw_inputs = [
        root / sources[item.source_id].local_path for item in cfg.files
    ]
    input_paths = [
        edges,
        nodes,
        costs,
        origins,
        jobs,
        density,
        features,
        *matched,
        *raw_inputs,
    ]
    for path in input_paths:
        if not path.is_file():
            raise FileNotFoundError(path)
    for raw, cache in zip(raw_inputs, matched, strict=True):
        metadata_path = cache.with_suffix(".json")
        if not metadata_path.is_file():
            raise ValueError(f"radar match checkpoint is missing: {metadata_path}")
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        if (
            metadata.get("signature", {}).get("csv") != _file_signature(raw)
            or metadata.get("output") != _file_signature(cache)
        ):
            raise ValueError(f"radar match checkpoint is stale: {cache}")

    cutoff = cfg.report_suppression_count
    report = root / cfg.report_path
    cache = output_dir / f"context_comparison_{args.state}.json"
    checkpoint = cache.with_suffix(".checkpoint.json")
    log_dir = root / cfg.log_directory
    log_dir.mkdir(parents=True, exist_ok=True)
    task = f"speed_context_comparison_{args.state}"
    log = log_dir / f"{date.today()}_{task}.log"
    summary = log_dir / f"{date.today()}_{task}_summary.md"
    handler = logging.FileHandler(log, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    started = time.monotonic()
    con = open_connection()
    try:
        input_signature = _validate_cached_inputs(
            root,
            network,
            edges,
            nodes,
            costs,
            origins,
            jobs,
            matched,
            density,
            features,
        )
        input_signature["raw_radar"] = [_file_signature(path) for path in raw_inputs]
        input_signature["logic_sha256"] = _sha256(Path(__file__))
        if _checkpoint_matches(checkpoint, input_signature, cache):
            logger.info("reusing context comparison %s", cache)
            result = json.loads(cache.read_text(encoding="utf-8"))
        else:
            result = _run(
                con,
                root=root,
                network=network,
                edges=edges,
                nodes=nodes,
                costs=costs,
                origins=origins,
                jobs=jobs,
                matched=matched,
                density=density,
                features=features,
            )
            result["inputs"]["raw_radar"] = input_signature["raw_radar"]
            result["inputs"]["logic_sha256"] = input_signature["logic_sha256"]
            temporary = cache.with_suffix(".tmp.json")
            try:
                temporary.write_text(
                    json.dumps(result, indent=2, sort_keys=True, allow_nan=False),
                    encoding="utf-8",
                )
                replace_with_retry(temporary, cache)
            finally:
                temporary.unlink(missing_ok=True)
            _save_checkpoint(checkpoint, input_signature, cache)

        report_lines = _render_report(
            result,
            cutoff=cutoff,
            grid_cell_m=network.radar_speeds.fit.activity_grid_cell_m,
            road_radius_m=network.car_speed.urban_density.radius_m,
            intersection_radius_m=network.radar_speeds.fit.intersection_density_radius_m,
        )
        _write_report(report, report_lines)
        summary.write_text(
            "# Urban/rural context comparison\n\n"
            f"- Inputs: {edges}, {costs}, {origins}, {jobs}, {density}, "
            f"{features}, and matched radar outputs from {len(raw_inputs)} files.\n"
            f"- Outputs: {cache}, {report}\n"
            f"- Thresholds: "
            + ", ".join(
                f"{rule}={result['thresholds'][rule]['threshold']:.6g}"
                for rule in _RULES
            )
            + f"\n- Elapsed: {time.monotonic() - started:.1f} s\n"
            "- Warnings: aggregate results only; the current road-density rule "
            "is unchanged.\n",
            encoding="utf-8",
        )
        logger.info(
            "completed context comparison in %.1f s", time.monotonic() - started
        )
    except Exception:
        logger.exception("context comparison failed")
        summary.write_text(
            f"# Urban/rural context comparison\n\nFailed; see {log}.\n",
            encoding="utf-8",
        )
        raise
    finally:
        con.close()
        logger.removeHandler(handler)
        handler.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
