"""Resumable directed-edge costs and diagnostics for section 8.1."""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import sys
import time
from datetime import date
from pathlib import Path
from statistics import mean, median
from typing import TYPE_CHECKING, TypedDict

import duckdb
import numpy as np
import pyarrow.parquet as pq
from common.config import load_pilot_config
from common.duckdb_io import open_connection, write_parquet
from common.fileio import replace_with_retry

from mobgrid.energy.rates import (
    EnergyConfig,
    activity_rate_kj_per_min,
    load_energy_config,
)
from mobgrid.osm import active_costs, elevation, speeds
from mobgrid.osm.active_costs import enrich_active_edge_costs
from mobgrid.osm.config import NetworkConfig, load_network_config

if TYPE_CHECKING:
    from mobgrid.graph.csr import CSRGraph

logger = logging.getLogger(__name__)
_BUILD_VERSION = 4
_CAR_BUILD_VERSION = 4
_REPORT_HEADING = "## Edge costs"


class _RouteResult(TypedDict):
    pair_id: str
    model_time_s: float | None
    model_distance_m: float | None


class _FileSignature(TypedDict):
    path: str
    size: int
    mtime_ns: int


class _SpeedFitBaseline(TypedDict):
    version: int
    edges: _FileSignature
    nodes: _FileSignature
    car_costs: _FileSignature
    graph: _FileSignature
    routing_graph: dict[str, int | str]
    sample: _FileSignature
    search_config: _FileSignature
    car_speed_config: dict[str, object]
    speed_rows: list[tuple[str, bool, int, float]]
    routes: list[_RouteResult]


def _file_signature(path: Path) -> _FileSignature:
    stat = path.stat()
    return {
        "path": str(path.resolve()),
        "size": stat.st_size,
        "mtime_ns": stat.st_mtime_ns,
    }


def _sql_path(path: Path) -> str:
    return str(path.resolve()).replace("\\", "/").replace("'", "''")


def _unfitted_car_speed_config(config: dict[str, object]) -> dict[str, object]:
    """Return speed settings with fit/report paths omitted from the baseline."""
    fit_fields = {"fit_file", "edge_features_file", "fit_report_path"}
    return {key: value for key, value in config.items() if key not in fit_fields}


def _unfitted_car_config(config: NetworkConfig) -> NetworkConfig:
    """Return network settings with the fitted model excluded (8.1)."""
    return config.model_copy(
        update={
            "car_speed": config.car_speed.model_copy(
                update={
                    "fit_file": None,
                    "edge_features_file": None,
                    "fit_report_path": None,
                }
            )
        }
    )


def _unfitted_cost_signature(edges: Path, config: NetworkConfig) -> dict:
    unfitted = _unfitted_car_config(config)
    return {
        "version": _CAR_BUILD_VERSION,
        "edges": _file_signature(edges),
        "config": unfitted.car_speed.model_dump(mode="json"),
    }


def _checkpoint_matches(checkpoint: Path, signature: dict, output: Path) -> bool:
    if not checkpoint.is_file() or not output.is_file():
        return False
    metadata = json.loads(checkpoint.read_text(encoding="utf-8"))
    return metadata == {"signature": signature, "output": _file_signature(output)}


def _validate_speed_fit_features(
    network: NetworkConfig, edges: Path, nodes: Path
) -> None:
    """Reject stale fitted models or edge predictors before computing costs (8.1)."""
    paths = speeds.speed_fit_inputs(network)
    if paths is None:
        return
    fit, features = paths
    model = json.loads(fit.read_text(encoding="utf-8"))
    boundary = model.get("group_b_regime_boundary_kmh")
    if boundary != network.radar_speeds.fit.group_b_regime_boundary_kmh:
        raise ValueError("speed-fit regime boundary is missing or stale; refit")
    groups = model.get("groups")
    if not isinstance(groups, dict):
        raise ValueError("speed-fit groups are missing; refit")
    speeds._fit_log_speed_expression(groups, boundary)
    fit_checkpoint = fit.with_suffix(".checkpoint.json")
    feature_checkpoint = features.with_suffix(".json")
    if not fit_checkpoint.is_file() or not feature_checkpoint.is_file():
        raise ValueError(
            "speed fit or edge-feature checkpoint missing; rebuild features"
        )
    fit_meta = json.loads(fit_checkpoint.read_text(encoding="utf-8"))
    feature_meta = json.loads(feature_checkpoint.read_text(encoding="utf-8"))
    fit_inputs = fit_meta.get("signature", {})
    feature_signature = feature_meta.get("signature", {})
    feature_inputs = feature_signature.get("inputs", {})
    training = fit_inputs.get("features")
    training_path = (
        Path(training["path"])
        if isinstance(training, dict) and isinstance(training.get("path"), str)
        else None
    )
    if (
        fit_meta.get("output") != _file_signature(fit)
        or feature_meta.get("output") != _file_signature(features)
        or training is None
        or training != feature_signature.get("fit")
        or training_path is None
        or not training_path.is_file()
        or training != _file_signature(training_path)
        or fit_inputs.get("fit_config")
        != network.radar_speeds.fit.model_dump(mode="json")
        or feature_inputs.get("edges") != _file_signature(edges)
        or feature_inputs.get("nodes") != _file_signature(nodes)
    ):
        raise ValueError(
            "speed fit or edge features are stale; refit and rebuild features"
        )


def _save_checkpoint(checkpoint: Path, signature: dict, output: Path) -> None:
    checkpoint.parent.mkdir(parents=True, exist_ok=True)
    temporary = checkpoint.with_suffix(".tmp.json")
    try:
        temporary.write_text(
            json.dumps(
                {
                    "signature": signature,
                    "output": _file_signature(output),
                },
                indent=2,
                sort_keys=True,
            ),
            encoding="utf-8",
        )
        replace_with_retry(temporary, checkpoint)
    finally:
        temporary.unlink(missing_ok=True)


def _write_costs(
    connection: duckdb.DuckDBPyConnection,
    edges: Path,
    car: Path,
    active: Path,
    output: Path,
) -> None:
    """Join one cost row per directed edge; units are seconds, metres and kJ (8.1)."""
    sources = {"edges": edges, "car": car, "active": active}
    for name, path in sources.items():
        invalid = connection.execute(f"""
            SELECT count(*) - count(DISTINCT edge_key)
            FROM read_parquet('{_sql_path(path)}')
        """).fetchone()[0]
        if invalid:
            raise ValueError(f"{name} contains {invalid} null or duplicate edge keys")
    edge_source, car_source, active_source = (
        _sql_path(path) for path in (edges, car, active)
    )
    invalid = connection.execute(f"""
        SELECT count(*) FROM (
            SELECT edge_key, mode FROM read_parquet('{edge_source}')
            EXCEPT
            SELECT edge_key, 'car' FROM read_parquet('{car_source}')
            EXCEPT
            SELECT a.edge_key, e.mode FROM read_parquet('{active_source}') a
            JOIN read_parquet('{edge_source}') e USING (edge_key)
            WHERE e.mode IN ('foot', 'bike')
        )
    """).fetchone()[0]
    extra = connection.execute(f"""
        SELECT count(*) FROM (
            SELECT edge_key FROM read_parquet('{car_source}')
            EXCEPT SELECT edge_key FROM read_parquet('{edge_source}') WHERE mode = 'car'
            UNION ALL
            (SELECT edge_key FROM read_parquet('{active_source}')
             EXCEPT SELECT edge_key FROM read_parquet('{edge_source}')
                    WHERE mode IN ('foot', 'bike'))
        )
    """).fetchone()[0]
    if invalid or extra:
        raise ValueError(
            f"cost keys do not match edges: {invalid} missing, {extra} extra"
        )
    temporary = output.with_name(output.stem + ".tmp.parquet")
    try:
        write_parquet(
            connection,
            f"""
            SELECT e.edge_key, CAST(e.length_m AS FLOAT) AS length_m,
                   CAST(c.time_s AS FLOAT) AS car_time_s,
                   CAST(a.walk_time_s AS FLOAT) AS walk_time_s,
                   CAST(a.walk_energy_kj AS FLOAT) AS walk_energy_kj,
                   CAST(a.bike_time_s AS FLOAT) AS bike_time_s,
                   CAST(a.bike_energy_kj AS FLOAT) AS bike_energy_kj,
                   CAST(a.bike_energy_per_kg_kj_per_kg AS FLOAT)
                       AS bike_energy_per_kg_kj_per_kg,
                   CAST(a.bike_energy_drag_kj AS FLOAT) AS bike_energy_drag_kj,
                   CAST(a.bike_pedalling_energy_kj AS FLOAT)
                       AS bike_pedalling_energy_kj,
                   CAST(a.climb_m AS FLOAT) AS climb_m,
                   CAST(a.separated_length_m AS FLOAT) AS separated_length_m,
                   a.bike_zero_speed_segments,
                   c.is_urban, c.speed_limit_bucket
            FROM read_parquet('{edge_source}') e
            LEFT JOIN read_parquet('{car_source}') c USING (edge_key)
            LEFT JOIN read_parquet('{active_source}') a USING (edge_key)
        """,
            temporary,
        )
        replace_with_retry(temporary, output)
    finally:
        temporary.unlink(missing_ok=True)


def _write_report(
    connection: duckdb.DuckDBPyConnection, edges: Path, costs: Path, report: Path
) -> None:
    """Update the step 6 report with directed-edge cost diagnostics (8.1)."""
    if not report.is_file():
        raise FileNotFoundError(f"build the step 6 report first: {report}")
    edge_source, cost_source = _sql_path(edges), _sql_path(costs)
    total, missing = connection.execute(f"""
        SELECT count(*), count(*) FILTER (WHERE climb_m IS NULL)
        FROM read_parquet('{edge_source}')
    """).fetchone()
    zero_speed = connection.execute(f"""
        SELECT coalesce(sum(bike_zero_speed_segments), 0)
        FROM read_parquet('{cost_source}')
    """).fetchone()[0]
    rows = connection.execute(f"""
        SELECT coalesce(e.highway, '(no highway)') AS class,
               3.6 * sum(e.length_m) FILTER (WHERE c.car_time_s > 0)
                   / nullif(sum(c.car_time_s) FILTER (WHERE c.car_time_s > 0), 0),
               3.6 * sum(e.length_m) FILTER (WHERE c.walk_time_s > 0)
                   / nullif(sum(c.walk_time_s) FILTER (WHERE c.walk_time_s > 0), 0),
               3.6 * sum(e.length_m) FILTER (WHERE c.bike_time_s > 0)
                   / nullif(sum(c.bike_time_s) FILTER (WHERE c.bike_time_s > 0), 0),
               sum(e.length_m) FILTER (WHERE e.mode = 'car' AND c.is_urban)
                   / nullif(sum(e.length_m) FILTER (WHERE e.mode = 'car'), 0)
        FROM read_parquet('{edge_source}') e
        JOIN read_parquet('{cost_source}') c USING (edge_key)
        GROUP BY class ORDER BY class
    """).fetchall()
    lines = [
        _REPORT_HEADING,
        "",
        f"- Directed edges with null elevation profiles: {missing:,} of {total:,}",
        f"- Zero-speed bike segments (errors): {zero_speed:,}; "
        "see `active_costs.grades.md` "
        "for highway, bike class, surface, grade and cap.",
        "- Mean speeds are total directed length divided by total time, "
        "including delays.",
        "- Urban length share uses directed car edges.",
        "",
        "| Highway class | Car (km/h) | Walk (km/h) | Bike (km/h) | "
        "Urban length share |",
        "|---|---:|---:|---:|---:|",
    ]
    for road_class, car_speed, walk_speed, bike_speed, urban in rows:
        values = [
            "n/a" if value is None else f"{value:.2f}"
            for value in (car_speed, walk_speed, bike_speed)
        ]
        share = "n/a" if urban is None else f"{urban:.1%}"
        lines.append(f"| {road_class} | {' | '.join(values)} | {share} |")
    old = report.read_text(encoding="utf-8")
    marker = "\n" + _REPORT_HEADING + "\n"
    if marker in old:
        start = old.index(marker)
        end = old.find("\n## ", start + len(marker))
        old = old[:start] + (old[end:] if end != -1 else "")
    temporary = report.with_suffix(".tmp.md")
    try:
        temporary.write_text(
            old.rstrip() + "\n\n" + "\n".join(lines) + "\n", encoding="utf-8"
        )
        replace_with_retry(temporary, report)
    finally:
        temporary.unlink(missing_ok=True)


def _car_speed_rows(
    connection: duckdb.DuckDBPyConnection, edges: Path, car_costs: Path
) -> list[tuple[str, bool, int, float]]:
    """Aggregate directed-edge counts and length-weighted km/h speeds (8.1)."""
    rows = connection.execute(f"""
        SELECT coalesce(e.highway, '(no highway)'), c.is_urban, count(*),
               3.6 * sum(e.length_m) / nullif(sum(c.time_s), 0),
               count(*) FILTER (
                   WHERE c.is_urban IS NULL OR c.time_s IS NULL OR c.time_s <= 0
               )
        FROM read_parquet('{_sql_path(edges)}') e
        JOIN read_parquet('{_sql_path(car_costs)}') c USING (edge_key)
        GROUP BY 1, 2 ORDER BY 1, 2
    """).fetchall()
    invalid = sum(int(row[4]) for row in rows)
    if invalid:
        raise ValueError(f"{invalid} car edges have invalid context or time costs")
    return [
        (str(road_class), bool(is_urban), int(count), float(speed))
        for road_class, is_urban, count, speed, _ in rows
    ]


def _sampled_car_routes(
    graph: CSRGraph,
    pairs: list[dict],
    search_config: Path,
) -> list[_RouteResult]:
    """Route sampled pairs; returned durations are seconds (8.1, 13)."""
    from mobgrid.graph.config import load_search_config
    from mobgrid.validation.osrm_report import route_pairs

    settings = load_search_config(search_config)
    cutoff = settings.cutoff_s_by_mode["car"]
    if cutoff is None:
        raise ValueError("OSRM check requires a configured car search cutoff")
    started = time.perf_counter()
    logger.info("routing %s sampled car pairs", len(pairs))
    result = route_pairs(graph, pairs, cutoff, settings.dial_resolution_s)
    logger.info(
        "sampled car routing completed in %.2f s", time.perf_counter() - started
    )
    return result


def _capture_speed_fit_baseline(
    connection: duckdb.DuckDBPyConnection,
    *,
    edges: Path,
    nodes: Path,
    car_costs: Path,
    graph_path: Path,
    sample_path: Path,
    search_config: Path,
    car_speed_config: dict[str, object],
    reference_mass_kg: float,
    bike_mass_kg: float,
    car_energy_kj_per_s: float,
) -> _SpeedFitBaseline:
    """Capture validated pre-fit speeds and sampled route times (8.1)."""
    pairs = pq.read_table(sample_path, filters=[("mode", "=", "car")]).to_pylist()
    if not pairs:
        raise ValueError(f"OSRM sample has no car pairs: {sample_path}")
    routing_costs = car_costs.with_name("routing_costs.parquet")
    temporary = routing_costs.with_suffix(".tmp.parquet")
    try:
        write_parquet(
            connection,
            f"""
            SELECT e.edge_key, e.length_m, c.time_s AS car_time_s,
                   c.speed_limit_bucket
            FROM read_parquet('{_sql_path(edges)}') e
            JOIN read_parquet('{_sql_path(car_costs)}') c USING (edge_key)
            WHERE e.mode = 'car'
            """,
            temporary,
        )
        replace_with_retry(temporary, routing_costs)
    finally:
        temporary.unlink(missing_ok=True)
    graph = _build_car_routing_graph(
        connection,
        edges=edges,
        costs=routing_costs,
        nodes=nodes,
        pairs=pairs,
        reference_mass_kg=reference_mass_kg,
        bike_mass_kg=bike_mass_kg,
        car_energy_kj_per_s=car_energy_kj_per_s,
    )
    return {
        "version": 4,
        "edges": _file_signature(edges),
        "nodes": _file_signature(nodes),
        "car_costs": _file_signature(car_costs),
        "graph": _file_signature(graph_path),
        "routing_graph": _routing_graph_signature(graph),
        "sample": _file_signature(sample_path),
        "search_config": _file_signature(search_config),
        "car_speed_config": _unfitted_car_speed_config(car_speed_config),
        "speed_rows": _car_speed_rows(connection, edges, car_costs),
        "routes": _sampled_car_routes(graph, pairs, search_config),
    }


def _write_speed_fit_baseline(
    *,
    edges: Path,
    nodes: Path,
    graph_path: Path,
    sample_path: Path,
    search_config: Path,
    baseline_path: Path,
    network: NetworkConfig,
    energy: EnergyConfig,
) -> Path:
    """Rebuild no-fit costs and sampled routes from the current network (8.1)."""
    required = (edges, nodes, graph_path, sample_path, search_config)
    missing = [path for path in required if not path.is_file()]
    if missing:
        raise FileNotFoundError(f"speed-fit baseline input is missing: {missing[0]}")
    baseline_cache = baseline_path.with_suffix("")
    connection = open_connection()
    try:
        unfitted_car = _prepare_unfitted_costs(
            connection, edges=edges, config=network, cache=baseline_cache
        )
        baseline = _capture_speed_fit_baseline(
            connection,
            edges=edges,
            nodes=nodes,
            car_costs=unfitted_car,
            graph_path=graph_path,
            sample_path=sample_path,
            search_config=search_config,
            car_speed_config=network.car_speed.model_dump(mode="json"),
            reference_mass_kg=energy.reference_mass_kg,
            bike_mass_kg=energy.bike.bike_mass_kg,
            car_energy_kj_per_s=activity_rate_kj_per_min(
                energy.activity_rates["driving_free_flow"],
                energy.rate_set,
                energy.reference_mass_kg,
            )
            / 60.0,
        )
    finally:
        connection.close()
    baseline_path.parent.mkdir(parents=True, exist_ok=True)
    temporary = baseline_path.with_suffix(".tmp.json")
    try:
        temporary.write_text(
            json.dumps(baseline, indent=2, sort_keys=True), encoding="utf-8"
        )
        replace_with_retry(temporary, baseline_path)
    finally:
        temporary.unlink(missing_ok=True)
    return baseline_path


def _load_speed_fit_baseline(path: Path) -> _SpeedFitBaseline:
    """Read and validate the persisted aggregate-only baseline (8.1)."""
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or raw.get("version") != 4:
        raise ValueError(f"unsupported speed-fit baseline: {path}")
    try:
        car_speed_config = raw["car_speed_config"]
        if not isinstance(car_speed_config, dict):
            raise TypeError("car-speed config must be an object")
        speed_rows = [
            (str(row[0]), bool(row[1]), int(row[2]), float(row[3]))
            for row in raw["speed_rows"]
        ]
        routes = [
            {
                "pair_id": str(row["pair_id"]),
                "model_time_s": (
                    None if row["model_time_s"] is None else float(row["model_time_s"])
                ),
                "model_distance_m": (
                    None
                    if row["model_distance_m"] is None
                    else float(row["model_distance_m"])
                ),
            }
            for row in raw["routes"]
        ]
        signatures = {
            key: _FileSignature(
                path=str(raw[key]["path"]),
                size=int(raw[key]["size"]),
                mtime_ns=int(raw[key]["mtime_ns"]),
            )
            for key in (
                "edges", "nodes", "car_costs", "graph", "sample", "search_config"
            )
        }
        routing_graph = raw["routing_graph"]
        if (
            not isinstance(routing_graph, dict)
            or not isinstance(routing_graph.get("sha256"), str)
            or not isinstance(routing_graph.get("node_count"), int)
            or not isinstance(routing_graph.get("directed_edge_count"), int)
        ):
            raise TypeError("routing graph signature must be complete")
    except (KeyError, TypeError, ValueError, IndexError) as error:
        raise ValueError(f"invalid speed-fit baseline: {path}") from error
    return {
        "version": 4,
        **signatures,
        "routing_graph": routing_graph,
        "car_speed_config": car_speed_config,
        "speed_rows": speed_rows,
        "routes": routes,
    }


def _prepare_unfitted_costs(
    connection: duckdb.DuckDBPyConnection,
    *,
    edges: Path,
    config: NetworkConfig,
    cache: Path,
) -> Path:
    """Checkpoint no-fit car times in seconds on the current edges (8.1)."""
    cache.mkdir(parents=True, exist_ok=True)
    output = cache / "car_costs.parquet"
    checkpoint = cache / "car.json"
    unfitted = _unfitted_car_config(config)
    signature = _unfitted_cost_signature(edges, config)
    if _checkpoint_matches(checkpoint, signature, output):
        logger.info("reusing unfitted baseline car costs %s", output)
    else:
        logger.info("building unfitted baseline on current edges: %s", output)
        speeds.build_car_costs(
            connection,
            edges,
            output,
            config=unfitted,
            cache_directory=cache / "speeds",
        )
        _save_checkpoint(checkpoint, signature, output)
    return output


def _validate_unfitted_costs(
    edges: Path,
    output: Path,
    checkpoint: Path,
    config: NetworkConfig,
) -> Path:
    """Require unfitted costs and provenance to match the current edge table."""
    if not _checkpoint_matches(
        checkpoint, _unfitted_cost_signature(edges, config), output
    ):
        raise ValueError(f"unfitted baseline costs are missing or stale: {output}")
    return output


def _routing_graph_signature(graph: CSRGraph) -> dict[str, int | str]:
    """Fingerprint every array and routing label in the fitted-cost graph."""
    digest = hashlib.sha256()
    arrays = (
        graph.node_ids,
        graph.indptr,
        graph.indices,
        graph.reverse_indptr,
        graph.reverse_indices,
        graph.reverse_edge_indices,
        graph.road_class_ids,
        graph.speed_bucket_ids,
        graph.member_offsets,
        graph.member_edge_rows,
        *(graph.weights[name] for name in sorted(graph.weights)),
    )
    for array in arrays:
        contiguous = np.ascontiguousarray(array)
        digest.update(str(contiguous.dtype).encode("ascii"))
        digest.update(contiguous.shape.__repr__().encode("ascii"))
        digest.update(contiguous.tobytes())
    digest.update(
        json.dumps(
            {
                "mode": graph.mode,
                "road_classes": graph.road_classes,
                "speed_buckets": graph.speed_buckets,
                "weight_names": sorted(graph.weights),
                "reference_mass_kg": graph.reference_mass_kg,
                "bike_mass_kg": graph.bike_mass_kg,
            },
            sort_keys=True,
        ).encode("utf-8")
    )
    return {
        "sha256": digest.hexdigest(),
        "node_count": len(graph.node_ids),
        "directed_edge_count": len(graph.indices),
    }


def _build_car_routing_graph(
    connection: duckdb.DuckDBPyConnection,
    *,
    edges: Path,
    costs: Path,
    nodes: Path,
    pairs: list[dict],
    reference_mass_kg: float,
    bike_mass_kg: float,
    car_energy_kj_per_s: float,
) -> CSRGraph:
    """Build the simplified car graph from costs in SI units (10.2)."""
    from mobgrid.graph.build import _kept_node_mask
    from mobgrid.graph.csr import build_csr_graph
    from mobgrid.graph.simplify import contract_degree_two, largest_strong_component

    started = time.perf_counter()
    logger.info("building comparison car graph from %s", costs)
    graph = build_csr_graph(
        connection,
        edges,
        costs,
        "car",
        reference_mass_kg=reference_mass_kg,
        bike_mass_kg=bike_mass_kg,
        car_energy_kj_per_s=car_energy_kj_per_s,
    )
    component = largest_strong_component(graph)
    logger.info(
        "comparison car component completed in %.2f s",
        time.perf_counter() - started,
    )
    sample_nodes = np.unique(
        np.asarray(
            [
                pair[key]
                for pair in pairs
                for key in ("origin_node_id", "destination_node_id")
            ],
            dtype=np.int64,
        )
    )
    missing = np.setdiff1d(sample_nodes, component.node_ids, assume_unique=True)
    if len(missing):
        raise ValueError(
            f"{len(missing)} sampled car nodes are absent from the current "
            f"network's largest component; examples: {missing[:5].tolist()}"
        )
    kept = _kept_node_mask(connection, edges, nodes, "car", component)
    kept |= np.isin(component.node_ids, sample_nodes)
    result = contract_degree_two(component, kept)
    logger.info(
        "comparison car graph completed in %.2f s; preserved %s sampled nodes",
        time.perf_counter() - started,
        len(sample_nodes),
    )
    return result


def _write_speed_fit_report(
    connection: duckdb.DuckDBPyConnection,
    *,
    edges: Path,
    car_costs: Path,
    edge_costs: Path,
    nodes: Path,
    graph_path: Path,
    sample_path: Path,
    search_config: Path,
    baseline: _SpeedFitBaseline,
    report: Path,
    reference_mass_kg: float,
    bike_mass_kg: float,
    car_energy_kj_per_s: float,
) -> None:
    """Write km/h and seconds comparisons without restricted cell data (8.1)."""
    pairs = pq.read_table(sample_path, filters=[("mode", "=", "car")]).to_pylist()
    if _file_signature(sample_path) != baseline["sample"]:
        raise ValueError("OSRM sample changed since the saved speed baseline")
    if _file_signature(search_config) != baseline["search_config"]:
        raise ValueError("search settings changed since the saved speed baseline")
    if len({pair["pair_id"] for pair in pairs}) != len(pairs):
        raise ValueError("OSRM sample contains duplicate car pair IDs")
    before_routes = baseline["routes"]
    if len({row["pair_id"] for row in before_routes}) != len(before_routes):
        raise ValueError("saved OSRM baseline contains duplicate car pair IDs")
    if {row["pair_id"] for row in before_routes} != {
        pair["pair_id"] for pair in pairs
    }:
        raise ValueError("saved OSRM baseline does not match the sampled car pairs")
    if _file_signature(graph_path) != baseline["graph"]:
        raise ValueError("baseline graph changed since the saved speed baseline")
    if (
        _file_signature(edges) != baseline["edges"]
        or _file_signature(nodes) != baseline["nodes"]
    ):
        raise ValueError("network changed since the saved speed baseline")
    after_graph = _build_car_routing_graph(
        connection,
        edges=edges,
        costs=edge_costs,
        nodes=nodes,
        pairs=pairs,
        reference_mass_kg=reference_mass_kg,
        bike_mass_kg=bike_mass_kg,
        car_energy_kj_per_s=car_energy_kj_per_s,
    )
    after_routes = _sampled_car_routes(after_graph, pairs, search_config)
    before_by_id = {row["pair_id"]: row["model_time_s"] for row in before_routes}
    after_by_id = {row["pair_id"]: row["model_time_s"] for row in after_routes}
    common = [
        (before_by_id[pair_id], after_by_id[pair_id])
        for pair_id in before_by_id.keys() & after_by_id.keys()
        if before_by_id[pair_id] is not None and after_by_id[pair_id] is not None
    ]
    if not common:
        raise ValueError("no sampled car pairs are routable before and after fitting")
    changes = [after - before for before, after in common]
    before_speeds = {
        (road_class, is_urban): (count, speed)
        for road_class, is_urban, count, speed in baseline["speed_rows"]
    }
    after_speeds = {
        (road_class, is_urban): (count, speed)
        for road_class, is_urban, count, speed in _car_speed_rows(
            connection, edges, car_costs
        )
    }
    lines = [
        "# Free-flow car speed fit (2021 pilot)",
        "",
        "The configured radar fit adjusts cruising speed on fitted road groups "
        "using edge features clipped to each term's training range. Control "
        "delays are unchanged. Speeds are length-weighted and include delays: "
        "3.6 × total directed length / total edge time.",
        "",
        "| Road class | Context | Edges | Before (km/h) | After (km/h) | Change (%) |",
        "|---|---|---:|---:|---:|---:|",
    ]
    for key in sorted(before_speeds.keys() | after_speeds.keys()):
        before_count, before_speed = before_speeds.get(key, (0, None))
        after_count, after_speed = after_speeds.get(key, (0, None))
        count_text = (
            "<50"
            if min(before_count, after_count) < 50
            else f"{before_count:,}"
        )
        change = (
            "n/a"
            if before_speed is None or after_speed is None or before_speed == 0
            else f"{100 * (after_speed / before_speed - 1):+.1f}%"
        )
        lines.append(
            f"| {key[0]} | {'urban' if key[1] else 'rural'} | {count_text} | "
            f"{'n/a' if before_speed is None else f'{before_speed:.2f}'} | "
            f"{'n/a' if after_speed is None else f'{after_speed:.2f}'} | "
            f"{change} |"
        )
    reachable_before = sum(value is not None for value in before_by_id.values())
    reachable_after = sum(value is not None for value in after_by_id.values())
    pair_count = "<50" if len(pairs) < 50 else f"{len(pairs):,}"
    common_count = "<50" if len(common) < 50 else f"{len(common):,}"
    lines.extend(
        [
            "",
            "## OSRM sampled-pair car times",
            "",
            "Paired shortest-path times on the car pairs sampled for the OSRM "
            "network check; only pairs reachable both before and after are "
            "included. OSRM remains an independent network check, not a speed "
            "reference.",
            "",
            "| Sampled pairs | Paired routes | Routable before | Routable after | "
            "Paired mean change (s) | Paired median change (s) |",
            "|---:|---:|---:|---:|---:|---:|",
            f"| {pair_count} | {common_count} | "
            f"{'<50' if reachable_before < 50 else f'{reachable_before:,}'} | "
            f"{'<50' if reachable_after < 50 else f'{reachable_after:,}'} | "
            f"{mean(changes):+.1f} | {median(changes):+.1f} |",
            "",
            f"Sample source: `{sample_path}`. OSRM sample graph: `{graph_path}`. "
            "Both comparison graphs use the current edges and context rule. "
            "Restricted origins/jobs cell values are not written.",
        ]
    )
    report.parent.mkdir(parents=True, exist_ok=True)
    temporary = report.with_suffix(".tmp.md")
    try:
        temporary.write_text("\n".join(lines) + "\n", encoding="utf-8")
        replace_with_retry(temporary, report)
    finally:
        temporary.unlink(missing_ok=True)


def main(argv: list[str] | None = None) -> int:
    """Run elevation and B1 costs, with resumable outputs and timing (8.1)."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=int, required=True)
    parser.add_argument("--area", choices=("pilot", "national"), default="pilot")
    parser.add_argument(
        "--network-config", type=Path, default=Path("config/network.yaml")
    )
    parser.add_argument(
        "--energy-config", type=Path, default=Path("config/energy.yaml")
    )
    parser.add_argument("--pilot-config", type=Path, default=Path("config/pilot.yaml"))
    parser.add_argument("--osrm-config", type=Path, default=Path("config/osrm.yaml"))
    parser.add_argument("--report", type=Path)
    parser.add_argument("--log", type=Path)
    parser.add_argument("--summary", type=Path)
    parser.add_argument(
        "--prepare-fit-baseline",
        action="store_true",
        help="rebuild unfitted costs and the sampled routing baseline only",
    )
    args = parser.parse_args(argv)
    network = load_network_config(args.network_config)
    energy = load_energy_config(args.energy_config)
    pilot = load_pilot_config(args.pilot_config)
    if args.state not in network.states:
        raise ValueError(f"unsupported state {args.state}")
    if (
        network.car_speed.fit_file is not None
        and (
            args.state != network.radar_speeds.state or args.area != "pilot"
        )
    ):
        raise ValueError(
            "configured free-flow fit is specific to the "
            f"{network.radar_speeds.state} pilot"
        )
    speed_fit_signature = speeds.speed_fit_input_signature(network)
    if speed_fit_signature is not None and network.car_speed.fit_report_path is None:
        raise ValueError(
            "car_speed.fit_report_path is required when a fit is configured"
        )
    root = args.pilot_config.resolve().parent.parent
    base = root / pilot.paths["base"] / "network" / str(args.state) / args.area
    cache = (
        root / pilot.paths["interim"] / "osm" / str(args.state) / args.area / "costs"
    )
    edges, nodes = base / "edges.parquet", base / "nodes.parquet"
    output, car, active = (
        base / "edge_costs.parquet",
        base / "car_costs.parquet",
        base / "active_costs.parquet",
    )
    report = args.report or root / "docs" / "data" / (
        "step06_osm_pilot.md"
        if args.state == 2021 and args.area == "pilot"
        else f"step06_osm_{args.area}_{args.state}.md"
    )
    fit_report = None
    sample_path = graph_path = search_config = baseline_path = None
    if speed_fit_signature is not None:
        configured_report = network.car_speed.fit_report_path
        fit_report = (
            configured_report
            if configured_report.is_absolute()
            else root / configured_report
        )
        osrm_config_path = (
            args.osrm_config
            if args.osrm_config.is_absolute()
            else root / args.osrm_config
        )
        from mobgrid.validation.osrm import load_query_settings

        osrm_settings = load_query_settings(osrm_config_path)
        if osrm_settings.sampling is None:
            raise ValueError(
                "OSRM sampling settings are required for the speed-fit report"
            )
        sampling = osrm_settings.sampling
        sample_path = (
            osrm_settings.sample_path
            if osrm_settings.sample_path.is_absolute()
            else root / osrm_settings.sample_path
        )
        graph_directory = (
            sampling.graph_directory
            if sampling.graph_directory.is_absolute()
            else root / sampling.graph_directory
        )
        graph_path = graph_directory / "car.npz"
        search_config = (
            sampling.search_config
            if sampling.search_config.is_absolute()
            else root / sampling.search_config
        )
        baseline_path = (
            root
            / network.radar_speeds.output_directory
            / f"speed_fit_baseline_{args.state}_{args.area}.json"
        )
    task = f"osm_costs_{args.state}_{args.area}"
    log = args.log or root / "logs" / f"{date.today().isoformat()}_{task}.log"
    summary = (
        args.summary or root / "logs" / f"{date.today().isoformat()}_{task}_summary.md"
    )
    log.parent.mkdir(parents=True, exist_ok=True)
    handler = logging.FileHandler(log, encoding="utf-8")
    terminal = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    terminal.setFormatter(logging.Formatter("%(levelname)s %(message)s"))
    for target in (logger, speeds.logger, active_costs.logger):
        target.addHandler(handler)
        target.addHandler(terminal)
        target.setLevel(logging.INFO)
    started = time.perf_counter()
    timings: dict[str, float] = {}
    try:
        if args.prepare_fit_baseline:
            if (
                speed_fit_signature is None
                or baseline_path is None
                or sample_path is None
                or graph_path is None
                or search_config is None
            ):
                raise ValueError(
                    "--prepare-fit-baseline requires configured speed-fit inputs"
                )
            _write_speed_fit_baseline(
                edges=edges,
                nodes=nodes,
                graph_path=graph_path,
                sample_path=sample_path,
                search_config=search_config,
                baseline_path=baseline_path,
                network=network,
                energy=energy,
            )
            logger.info(
                "fresh no-fit costs and routing baseline written: %s", baseline_path
            )
            summary.parent.mkdir(parents=True, exist_ok=True)
            summary.write_text(
                "# OSM speed-fit baseline summary\n\n"
                f"- Status: rebuilt from current edges: `{edges}`.\n"
                f"- Baseline: `{baseline_path}`.\n"
                f"- Unfitted car costs: "
                f"`{baseline_path.with_suffix('') / 'car_costs.parquet'}`.\n"
                f"- Routing graph signature: "
                f"`{_load_speed_fit_baseline(baseline_path)['routing_graph']}`.\n"
                f"- Elapsed: {time.perf_counter() - started:.2f} s.\n",
                encoding="utf-8",
            )
            return 0
        if not report.is_file():
            raise FileNotFoundError(f"build the step 6 report first: {report}")
        stage = time.perf_counter()
        elevation.main(
            [
                "--state",
                str(args.state),
                "--area",
                args.area,
                "--pilot-config",
                str(args.pilot_config),
                "--network-config",
                str(args.network_config),
                "--energy-config",
                str(args.energy_config),
            ]
        )
        timings["elevation"] = time.perf_counter() - stage
        logger.info("elevation completed in %.2f s", timings["elevation"])
        _validate_speed_fit_features(network, edges, nodes)
        signature = {
            "version": _BUILD_VERSION,
            "edges": _file_signature(edges),
            "nodes": _file_signature(nodes),
            "network": network.model_dump(mode="json"),
            "energy": energy.model_dump(mode="json"),
            "speed_fit": speed_fit_signature,
        }
        checkpoint = cache / "completed.json"
        reused = _checkpoint_matches(checkpoint, signature, output)
        car_signature = {
            "version": _CAR_BUILD_VERSION,
            "edges": _file_signature(edges),
            "config": network.car_speed.model_dump(mode="json"),
            "speed_fit": speed_fit_signature,
        }
        car_checkpoint = cache / "car.json"
        connection = open_connection()
        try:
            speed_fit_baseline = None
            if speed_fit_signature is not None:
                if (
                    baseline_path is None
                    or sample_path is None
                    or graph_path is None
                    or search_config is None
                ):
                    raise ValueError("speed-fit baseline inputs are incomplete")
                stage = time.perf_counter()
                if baseline_path.is_file():
                    speed_fit_baseline = _load_speed_fit_baseline(baseline_path)
                    if speed_fit_baseline["car_speed_config"] != (
                        _unfitted_car_speed_config(
                            network.car_speed.model_dump(mode="json")
                        )
                    ):
                        raise ValueError(
                            "saved speed-fit baseline uses different car-speed settings"
                        )
                    baseline_costs = (
                        baseline_path.with_suffix("") / "car_costs.parquet"
                    )
                    _validate_unfitted_costs(
                        edges,
                        baseline_costs,
                        baseline_costs.parent / "car.json",
                        network,
                    )
                    if speed_fit_baseline["car_costs"] != _file_signature(
                        baseline_costs
                    ):
                        raise ValueError(
                            "unfitted car costs changed since the saved speed baseline"
                        )
                    for key, saved, path in (
                        ("edges", speed_fit_baseline["edges"], edges),
                        ("nodes", speed_fit_baseline["nodes"], nodes),
                        ("sample", speed_fit_baseline["sample"], sample_path),
                        (
                            "search_config",
                            speed_fit_baseline["search_config"],
                            search_config,
                        ),
                        ("graph", speed_fit_baseline["graph"], graph_path),
                    ):
                        if saved != _file_signature(path):
                            raise ValueError(
                                f"{key} changed since the saved speed baseline: "
                                f"{baseline_path}"
                            )
                else:
                    unfitted_car = _prepare_unfitted_costs(
                        connection,
                        edges=edges,
                        config=network,
                        cache=baseline_path.with_suffix(""),
                    )
                    speed_fit_baseline = _capture_speed_fit_baseline(
                        connection,
                        edges=edges,
                        nodes=nodes,
                        car_costs=unfitted_car,
                        graph_path=graph_path,
                        sample_path=sample_path,
                        search_config=search_config,
                        car_speed_config=network.car_speed.model_dump(mode="json"),
                        reference_mass_kg=energy.reference_mass_kg,
                        bike_mass_kg=energy.bike.bike_mass_kg,
                        car_energy_kj_per_s=activity_rate_kj_per_min(
                            energy.activity_rates["driving_free_flow"],
                            energy.rate_set,
                            energy.reference_mass_kg,
                        )
                        / 60.0,
                    )
                    baseline_path.parent.mkdir(parents=True, exist_ok=True)
                    temporary = baseline_path.with_suffix(".tmp.json")
                    try:
                        temporary.write_text(
                            json.dumps(speed_fit_baseline, indent=2, sort_keys=True),
                            encoding="utf-8",
                        )
                        replace_with_retry(temporary, baseline_path)
                    finally:
                        temporary.unlink(missing_ok=True)
                timings["fit_baseline"] = time.perf_counter() - stage
                logger.info("speed-fit baseline ready at %s", baseline_path)
            if reused:
                logger.info("reusing completed edge costs %s", output)
                for name in ("car", "active", "join"):
                    timings[name] = 0.0
                    logger.info("%s reused in %.2f s", name, timings[name])
            else:
                stage = time.perf_counter()
                if _checkpoint_matches(car_checkpoint, car_signature, car):
                    logger.info("reusing car costs %s", car)
                else:
                    speeds.build_car_costs(
                        connection,
                        edges,
                        car,
                        config=network,
                        cache_directory=cache.parent / "speeds",
                    )
                    _save_checkpoint(car_checkpoint, car_signature, car)
                timings["car"] = time.perf_counter() - stage
                logger.info("car completed in %.2f s", timings["car"])
                stage = time.perf_counter()
                active_signature = {
                    "version": _BUILD_VERSION,
                    "edges": _file_signature(edges),
                    "nodes": _file_signature(nodes),
                    "bike_speed_table": network.bike_speed_table.model_dump(
                        mode="json"
                    ),
                    "bike_edge_costs": network.bike_edge_costs.model_dump(mode="json"),
                    "energy": energy.model_dump(mode="json"),
                }
                active_checkpoint = cache / "active.json"
                if active.with_suffix(".grades.md").is_file() and _checkpoint_matches(
                    active_checkpoint, active_signature, active
                ):
                    logger.info("reusing walk and bike costs %s", active)
                else:
                    active_summary = enrich_active_edge_costs(
                        connection, edges, nodes, active, energy=energy, network=network
                    )
                    logger.info(
                        "%s incomplete profiles, %s unknown surfaces, "
                        "%s zero-speed bike segments",
                        active_summary.incomplete_profile_count,
                        active_summary.unknown_surface_count,
                        active_summary.zero_speed_segment_count,
                    )
                    if active_summary.zero_speed_segment_count:
                        logger.error(
                            "%s zero-speed bike segments have null costs; see %s",
                            active_summary.zero_speed_segment_count,
                            active.with_suffix(".grades.md"),
                        )
                    _save_checkpoint(active_checkpoint, active_signature, active)
                timings["active"] = time.perf_counter() - stage
                logger.info("walk and bike completed in %.2f s", timings["active"])
                stage = time.perf_counter()
                _write_costs(connection, edges, car, active, output)
                timings["join"] = time.perf_counter() - stage
                logger.info("cost join completed in %.2f s", timings["join"])
                _save_checkpoint(checkpoint, signature, output)
            stage = time.perf_counter()
            _write_report(connection, edges, output, report)
            if speed_fit_signature is not None:
                stage = time.perf_counter()
                if (
                    speed_fit_baseline is None
                    or fit_report is None
                    or sample_path is None
                    or graph_path is None
                    or search_config is None
                ):
                    raise ValueError("speed-fit report inputs are incomplete")
                _write_speed_fit_report(
                    connection,
                    edges=edges,
                    car_costs=car,
                    edge_costs=output,
                    nodes=nodes,
                    graph_path=graph_path,
                    sample_path=sample_path,
                    search_config=search_config,
                    baseline=speed_fit_baseline,
                    report=fit_report,
                    reference_mass_kg=energy.reference_mass_kg,
                    bike_mass_kg=energy.bike.bike_mass_kg,
                    car_energy_kj_per_s=activity_rate_kj_per_min(
                        energy.activity_rates["driving_free_flow"],
                        energy.rate_set,
                        energy.reference_mass_kg,
                    )
                    / 60.0,
                )
                timings["speed_fit_report"] = time.perf_counter() - stage
                logger.info(
                    "speed-fit report completed in %.2f s",
                    timings["speed_fit_report"],
                )
            edge_count, incomplete = connection.execute(
                f"SELECT count(*), count(*) FILTER (WHERE climb_m IS NULL) "
                f"FROM read_parquet('{_sql_path(edges)}')"
            ).fetchone()
            timings["report"] = time.perf_counter() - stage
            logger.info("report completed in %.2f s", timings["report"])
        finally:
            connection.close()
        summary.parent.mkdir(parents=True, exist_ok=True)
        summary.write_text(
            "# OSM edge costs run summary\n\n"
            f"- Inputs: `{edges}`, `{nodes}` and elevation grids/ways.\n"
            f"- Outputs: `{output}`, `{report}`"
            + (f", `{fit_report}`" if fit_report is not None else "")
            + ".\n"
            f"- Status: {'reused' if reused else 'built'}.\n"
            f"- Directed edges: {edge_count:,}; incomplete elevation: {incomplete:,}.\n"
            f"- Warnings: {incomplete:,} incomplete profiles; "
            f"see `{log}` for other warnings.\n"
            + "".join(
                f"- {name}: {elapsed:.2f} s\n" for name, elapsed in timings.items()
            )
            + f"- Total: {time.perf_counter() - started:.2f} s\n",
            encoding="utf-8",
        )
        return 0
    finally:
        if sys.exc_info()[0] is not None:
            logger.error("edge cost job failed", exc_info=True)
            summary.parent.mkdir(parents=True, exist_ok=True)
            summary.write_text(
                "# OSM edge costs run summary\n\n"
                f"- Status: failed; see `{log}` for the error.\n"
                f"- Inputs: `{edges}`, `{nodes}`.\n"
                f"- Expected outputs: `{output}`, `{report}`"
                + (f", `{fit_report}`" if fit_report is not None else "")
                + ".\n"
                f"- Elapsed: {time.perf_counter() - started:.2f} s\n",
                encoding="utf-8",
            )
        for target in (logger, speeds.logger, active_costs.logger):
            target.removeHandler(handler)
            target.removeHandler(terminal)
        handler.close()
        terminal.close()


if __name__ == "__main__":
    raise SystemExit(main())
