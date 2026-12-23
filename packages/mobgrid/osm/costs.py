"""Resumable directed-edge costs and diagnostics for section 8.1."""

from __future__ import annotations

import argparse
import hashlib
import inspect
import json
import logging
import sys
import tempfile
import time
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from statistics import mean, median
from typing import TYPE_CHECKING, TypedDict

import duckdb
import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq
import shapely
import yaml
from common.config import load_pilot_config
from common.duckdb_io import open_connection, write_parquet
from common.fileio import replace_with_retry
from pydantic import BaseModel, ConfigDict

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
_NATIONAL_CAR_PERIODS = {
    "am_school_term_weekday": ("AM peak", "school-term-weekday"),
    "am_school_holiday_weekday": ("AM peak", "school-holiday-weekday"),
    "interpeak_school_term_weekday": ("interpeak", "school-term-weekday"),
    "interpeak_school_holiday_weekday": ("interpeak", "school-holiday-weekday"),
    "pm_school_term_weekday": ("PM peak", "school-term-weekday"),
    "pm_school_holiday_weekday": ("PM peak", "school-holiday-weekday"),
}


class NationalCostsConfig(BaseModel):
    """Configured national speed and peak models for per-area costs (8.1, 12)."""

    model_config = ConfigDict(extra="forbid")
    speed_fit_models: dict[int, Path]
    peak_model: Path


@dataclass(frozen=True)
class NationalCostPaths:
    """Area network and national activity inputs for section 8.1 costs."""

    edges: Path
    nodes: Path
    origins: Path
    jobs: Path
    output: Path
    cache: Path
    unfitted: Path


def _national_models(
    root: Path, state: int, network: NetworkConfig, settings: NationalCostsConfig,
) -> tuple[Path, Path, bool]:
    """Resolve the required state fit and national or provisional peak model."""
    from mobgrid.osm.national_avatar import select_peak_model

    if state not in settings.speed_fit_models:
        raise ValueError(f"no national speed-fit model configured for state {state}")
    fit = root / settings.speed_fit_models[state]
    if not fit.is_file():
        raise FileNotFoundError(
            f"national speed fit missing: {fit}; run "
            f"python -m mobgrid.osm.national_speed_fit --state {state} "
            "(see docs/data/step06_speed_fit_national.md for required inputs)"
        )
    if network.avatar is None or network.avatar.peak_factors is None:
        raise ValueError("avatar.peak_factors configuration is required")
    peak, provisional = select_peak_model(
        root / settings.peak_model,
        root / network.avatar.peak_factors.peak_model_path,
    )
    return fit, peak, provisional


def _validate_national_fit(fit: Path, state: int, network: NetworkConfig) -> None:
    """Reject missing, stale or wrong-state national fit provenance (8.1)."""
    checkpoint = fit.with_suffix(".checkpoint.json")
    if not checkpoint.is_file():
        raise ValueError(f"national speed-fit checkpoint missing: {checkpoint}")
    metadata = json.loads(checkpoint.read_text(encoding="utf-8"))
    signature = metadata.get("signature")
    if not isinstance(signature, dict) or not _checkpoint_matches(
        checkpoint, signature, fit
    ) or signature.get("state") != state:
        raise ValueError(f"national speed fit is stale or for another state: {fit}")
    source = signature.get("network")
    if not isinstance(source, dict) or not isinstance(source.get("path"), str):
        raise ValueError(f"national speed fit lacks network provenance: {fit}")
    config = Path(source["path"])
    if (
        not config.is_file()
        or _file_signature(config) != source
        or load_network_config(config).model_dump(mode="json")
        != network.model_dump(mode="json")
    ):
        raise ValueError(f"national speed fit uses a different network config: {fit}")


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


def _national_activity_and_features(
    connection: duckdb.DuckDBPyConnection,
    *,
    paths: NationalCostPaths,
    unfitted: Path,
    fit: Path,
    peak: Path,
    network: NetworkConfig,
    margin_m: int,
) -> tuple[Path, Path, Path]:
    """Build halo-aware 200 m activity subsets and all-edge features (8.1, 12)."""
    from mobgrid.osm import national_speed_fit, radar_speeds, speed_features, speed_fit

    radius = network.radar_speeds.fit.activity_density_radii_m[1]
    if margin_m < radius:
        raise ValueError("national activity margin is smaller than the fit radius")
    signature = {
        "inputs": [_file_signature(path) for path in (
            paths.edges, paths.nodes, unfitted, paths.origins, paths.jobs, fit, peak,
        )],
        "models_sha256": {
            str(path.resolve()): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in (fit, peak)
        },
        "network": network.model_dump(mode="json"),
        "margin_m": margin_m,
        "logic": {
            module.__name__: hashlib.sha256(
                Path(module.__file__).read_bytes()
            ).hexdigest()
            for module in (national_speed_fit, radar_speeds, speed_features, speed_fit)
        },
        "orchestration": hashlib.sha256(
            inspect.getsource(_national_activity_and_features).encode("utf-8")
        ).hexdigest(),
    }
    origins = paths.cache / "activity_origins.parquet"
    jobs = paths.cache / "activity_jobs.parquet"
    output = paths.cache / "edge_features.parquet"
    segments: pa.Table | None = None
    geometries: np.ndarray | None = None

    def load_segments() -> tuple[pa.Table, np.ndarray]:
        nonlocal segments, geometries
        if segments is None or geometries is None:
            segments, geometries = radar_speeds.load_segments(
                connection, paths.edges, unfitted, network
            )
            if not len(segments):
                raise ValueError(f"area has no car segments: {paths.edges}")
        return segments, geometries

    if not all(
        _checkpoint_matches(path.with_suffix(".json"), signature, path)
        for path in (origins, jobs)
    ):
        _, lines = load_segments()
        bounds = tuple(float(value) for value in shapely.total_bounds(lines))
        with tempfile.TemporaryDirectory(prefix="activity_", dir=paths.cache) as temp:
            subset = national_speed_fit.write_activity_subset(
                connection, paths.origins, paths.jobs, Path(temp), bounds=bounds,
                radius_m=margin_m,
                cell_resolution_m=network.radar_speeds.fit.activity_grid_cell_m,
            )
            for source, target in zip(subset, (origins, jobs), strict=True):
                replace_with_retry(source, target)
                _save_checkpoint(target.with_suffix(".json"), signature, target)
    if _checkpoint_matches(output.with_suffix(".json"), signature, output):
        return origins, jobs, output

    table, _ = load_segments()
    activity = speed_fit.build_activity_cells(
        connection, origins_path=origins, jobs_path=jobs, network=network,
        table_name="_national_cost_activity",
    )
    requirements = speed_features.model_feature_requirements(
        json.loads(fit.read_text(encoding="utf-8")),
        json.loads(peak.read_text(encoding="utf-8")),
        tuple("|".join(_NATIONAL_CAR_PERIODS[name])
              for name in network.national_car_periods),
    )
    connection.register("_national_cost_limits", table.select(["segment", "edge_keys"]))
    try:
        precise_limits = connection.execute(
            """SELECT s.segment,
                      first(d.model_limit_kmh ORDER BY d.edge_key)::DOUBLE
                          AS model_limit
               FROM _national_cost_limits s
               CROSS JOIN UNNEST(s.edge_keys) u(edge_key)
               JOIN radar_directions d ON d.edge_key = u.edge_key
               GROUP BY s.segment ORDER BY s.segment"""
        ).to_arrow_table()
    finally:
        connection.unregister("_national_cost_limits")
    if not precise_limits["segment"].equals(table["segment"]):
        raise ValueError("car segments have missing or duplicate model speed limits")
    model_limits = precise_limits["model_limit"].to_numpy()
    if not np.isfinite(model_limits).all():
        raise ValueError("car segments have invalid model speed limits")
    activity_index = speed_features.ActivityDiscIndex(activity)
    junction_tree = (
        speed_features.build_junction_index(connection, paths.edges, paths.nodes)
        if any("intersection_density_400m" in requirements[group]
               for group in ("A", "B50", "B70+"))
        else None
    )
    parts = paths.cache / "feature_parts"
    parts.mkdir(parents=True, exist_ok=True)
    size = network.speed_features.batch_segments
    part_paths: list[str] = []
    for start in range(0, len(table), size):
        part = parts / f"{start:012d}.parquet"
        part_signature = {
            **signature, "start": start, "count": min(size, len(table) - start),
        }
        if not _checkpoint_matches(part.with_suffix(".json"), part_signature, part):
            batch = speed_features.compute_selected_features(
                connection, paths.edges, paths.nodes, table.slice(start, size),
                network, requirements, activity,
                activity_index=activity_index, junction_tree=junction_tree,
                model_limits=model_limits[start:start + size],
            )
            temporary = part.with_suffix(".tmp.parquet")
            try:
                pq.write_table(batch, temporary)
                replace_with_retry(temporary, part)
            finally:
                temporary.unlink(missing_ok=True)
            _save_checkpoint(part.with_suffix(".json"), part_signature, part)
        part_paths.append(str(part))
    connection.register("_national_cost_segments", table.select(
        ["segment", "edge_keys", "untagged"]
    ))
    temporary = output.with_suffix(".tmp.parquet")
    try:
        connection.execute(
            f"""COPY (
                SELECT unnest(s.edge_keys) AS edge_key, s.untagged,
                       f.* EXCLUDE (segment),
                       exp(f.activity_density_400m_log) - 1 AS activity_density_400m,
                       exp(f.activity_density_4km_log) - 1 AS activity_density_4km
                FROM read_parquet(?) f
                JOIN _national_cost_segments s USING (segment)
            ) TO '{_sql_path(temporary)}' (FORMAT PARQUET, COMPRESSION ZSTD)""",
            [part_paths],
        )
        expected = pc.sum(pc.list_value_length(table["edge_keys"])).as_py()
        actual, unique = connection.execute(
            "SELECT count(*), count(DISTINCT edge_key) FROM read_parquet(?)",
            [str(temporary)],
        ).fetchone()
        if actual != expected or unique != expected:
            raise ValueError("area features have missing or duplicate directed edges")
        replace_with_retry(temporary, output)
    finally:
        connection.unregister("_national_cost_segments")
        temporary.unlink(missing_ok=True)
    _save_checkpoint(output.with_suffix(".json"), signature, output)
    return origins, jobs, output


def _write_national_peak_metadata(
    metadata: Path, fit: Path, peak: Path, provisional: bool, *, complete: bool,
) -> None:
    """Atomically mark the selected area models and their completion status."""
    temporary = metadata.with_suffix(".tmp.json")
    try:
        temporary.write_text(
            json.dumps({
                "speed_fit": _file_signature(fit),
                "peak_model": _file_signature(peak),
                "provisional": provisional,
                "status": "complete" if complete else "incomplete",
            }, indent=2) + "\n", encoding="utf-8",
        )
        replace_with_retry(temporary, metadata)
    finally:
        temporary.unlink(missing_ok=True)


def _national_peak_costs(
    connection: duckdb.DuckDBPyConnection,
    *,
    paths: NationalCostPaths,
    features: Path,
    origins: Path,
    jobs: Path,
    fit: Path,
    peak: Path,
    provisional: bool,
    network: NetworkConfig,
) -> None:
    """Apply the selected peak model to area car edges, in seconds (section 12)."""
    from mobgrid.osm import avatar_factors, speed_features, speed_fit

    if network.avatar is None or network.avatar.peak_factors is None:
        raise ValueError("avatar.peak_factors configuration is required")
    cfg = network.avatar.peak_factors
    model = json.loads(peak.read_text(encoding="utf-8"))
    models = model.get("models")
    selected_periods = [
        _NATIONAL_CAR_PERIODS[name] for name in network.national_car_periods
    ]
    if not isinstance(models, dict) or any(
        not isinstance(models.get(f"{period}|{day}"), dict)
        for period, day in selected_periods
    ):
        raise ValueError(
            f"peak model is missing configured national period models: {peak}"
        )
    avatar_factors._validate_apply_smearing(model, enabled=cfg.apply_duan_smearing)
    car = paths.output / "car_costs.parquet"
    factors = paths.output / "car_peak_factors.parquet"
    metadata = paths.output / "car_peak_model.json"
    signature = {
        "inputs": [_file_signature(path) for path in (
            paths.edges, features, origins, jobs, peak,
        )],
        "network": network.model_dump(mode="json"),
        "provisional": provisional,
        "peak_sha256": hashlib.sha256(peak.read_bytes()).hexdigest(),
        "logic": {
            module.__name__: hashlib.sha256(
                Path(module.__file__).read_bytes()
            ).hexdigest()
            for module in (avatar_factors, speed_features)
        },
        "orchestration": hashlib.sha256(
            inspect.getsource(_national_peak_costs).encode("utf-8")
        ).hexdigest(),
    }
    factors_checkpoint = paths.cache / "peak_factors.json"
    if not _checkpoint_matches(factors_checkpoint, signature, factors):
        edges, edge_features = avatar_factors._read_application_inputs(
            connection, edges_path=paths.edges, edge_features_path=features,
        )
        edges = edges.sort_by([("edge_key", "ascending")])
        edge_features = edge_features.sort_by([("edge_key", "ascending")])
        if not edges["edge_key"].equals(edge_features["edge_key"]):
            raise ValueError("peak edges and features do not match")
        activity = speed_fit.build_activity_cells(
            connection, origins_path=origins, jobs_path=jobs, network=network,
            table_name="_national_peak_activity",
        )
        selected_terms = {
            term["term"]
            for period, day in selected_periods
            for term in models[f"{period}|{day}"]["coefficients"]
        }
        activity_index = (
            speed_features.ActivityDiscIndex(activity)
            if "inbound" in selected_terms else None
        )
        parts = paths.cache / "peak_parts"
        parts.mkdir(parents=True, exist_ok=True)
        size = network.speed_features.batch_segments
        part_paths: list[str] = []
        for start in range(0, len(edges), size):
            part = parts / f"{start:012d}.parquet"
            part_signature = {
                **signature, "start": start, "count": min(size, len(edges) - start),
            }
            if not _checkpoint_matches(part.with_suffix(".json"), part_signature, part):
                batch_edges = edges.slice(start, size)
                inbound = (
                    speed_features.indexed_inbound(
                        shapely.from_wkb(batch_edges["geometry_wkb"].to_pylist()),
                        activity_index,
                        network.avatar.bearing_half_window_m,
                        network.radar_speeds.fit.activity_density_radii_m[1],
                    )
                    if activity_index is not None
                    else np.zeros(len(batch_edges), dtype=np.float64)
                )
                result, _ = avatar_factors.build_applied_peak_factors(
                    edges=batch_edges,
                    edge_features=edge_features.slice(start, size),
                    activity_cells=activity, peak_model=model, network=network,
                    cfg=cfg, boundary=None, periods=selected_periods,
                    inbound_values=inbound,
                )
                temporary = part.with_suffix(".tmp.parquet")
                try:
                    pq.write_table(result, temporary)
                    replace_with_retry(temporary, part)
                finally:
                    temporary.unlink(missing_ok=True)
                _save_checkpoint(part.with_suffix(".json"), part_signature, part)
            part_paths.append(str(part))
        temporary = factors.with_suffix(".tmp.parquet")
        try:
            if part_paths:
                connection.execute(
                    f"COPY (SELECT * FROM read_parquet(?)) "
                    f"TO '{_sql_path(temporary)}' (FORMAT PARQUET, COMPRESSION ZSTD)",
                    [part_paths],
                )
            else:
                result, _ = avatar_factors.build_applied_peak_factors(
                    edges=edges, edge_features=edge_features, activity_cells=activity,
                    peak_model=model, network=network, cfg=cfg, boundary=None,
                    periods=selected_periods,
                )
                pq.write_table(result, temporary)
            actual, unique = connection.execute(
                """SELECT count(*), count(DISTINCT (edge_key, period, day_type))
                   FROM read_parquet(?)""",
                [str(temporary)],
            ).fetchone()
            expected = len(edges) * len(selected_periods)
            if actual != expected or unique != expected:
                raise ValueError("peak factors have missing or duplicate edges")
            replace_with_retry(temporary, factors)
        finally:
            temporary.unlink(missing_ok=True)
        _save_checkpoint(factors_checkpoint, signature, factors)
    period_signature = {
        "factors": _file_signature(factors), "car": _file_signature(car),
        "logic": hashlib.sha256(Path(avatar_factors.__file__).read_bytes()).hexdigest(),
    }
    for period, day in selected_periods:
        slug = {
            "AM peak": "am",
            "PM peak": "pm",
            "interpeak": "interpeak",
        }[period]
        output = paths.output / f"car_costs_{slug}_{day}.parquet"
        checkpoint = paths.cache / f"peak_{slug}_{day}.json"
        if not _checkpoint_matches(checkpoint, period_signature, output):
            written = avatar_factors.write_period_car_costs(
                con=connection, car_costs=car, factors=factors,
                output_directory=paths.output, periods=[(period, day)],
            )
            if written != [output]:
                raise ValueError(f"peak application did not write {output}")
            _save_checkpoint(checkpoint, period_signature, output)
    metadata_checkpoint = paths.cache / "peak_model.json"
    metadata_signature = {**signature, "fit": _file_signature(fit)}
    if not _checkpoint_matches(metadata_checkpoint, metadata_signature, metadata):
        _write_national_peak_metadata(metadata, fit, peak, provisional, complete=True)
        _save_checkpoint(metadata_checkpoint, metadata_signature, metadata)


def _run_national_area(
    *,
    root: Path,
    area: str,
    state: int,
    network: NetworkConfig,
    energy: EnergyConfig,
) -> int:
    """Build checkpointed costs for a department and its halo (8.1, 12)."""
    from common.areas import area_root, resolve_area

    from mobgrid.osm import national_avatar, national_radar_area

    spec = resolve_area(area, root)
    if spec.is_pilot:
        raise ValueError("national area costs cannot replace the Gironde pilot")
    if state not in network.states:
        raise ValueError(f"unsupported state {state}")
    settings = NationalCostsConfig.model_validate(
        yaml.safe_load((root / "config" / "national_costs.yaml").read_text("utf-8"))
    )
    avatar_settings = national_avatar.NationalAvatarConfig.model_validate(
        yaml.safe_load((root / "config" / "avatar_national.yaml").read_text("utf-8"))
    )
    pilot = load_pilot_config(root / "config" / "pilot.yaml")
    inputs = national_radar_area.discover_area_inputs(
        root, spec, state=state, base_path=Path(pilot.paths["base"]),
        radar_output=Path(network.radar_speeds.output_directory),
    )
    area_dir = area_root(spec, root)
    output = inputs["edges"].parent
    cache = (
        area_dir / pilot.paths["interim"] / "osm" / str(state) / "national" / "costs"
    )
    paths = NationalCostPaths(
        edges=inputs["edges"], nodes=inputs["nodes"], origins=inputs["origins"],
        jobs=inputs["jobs"], output=output, cache=cache,
        unfitted=inputs["output"] / "unfitted",
    )
    log_dir = area_dir / network.radar_speeds.log_directory
    log_dir.mkdir(parents=True, exist_ok=True)
    task = f"national_costs_{state}_{spec.name}"
    log = log_dir / f"{date.today()}_{task}.log"
    summary = log_dir / f"{date.today()}_{task}_summary.md"
    handler = logging.FileHandler(log, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    for target in (logger, speeds.logger, active_costs.logger):
        target.addHandler(handler)
        target.setLevel(logging.INFO)
    started = time.monotonic()
    try:
        fit, peak, provisional = _national_models(root, state, network, settings)
        _validate_national_fit(fit, state, network)
        if provisional:
            logger.warning("using provisional Gironde peak model: %s", peak)
        for path in (paths.edges, paths.nodes, paths.origins, paths.jobs):
            if not path.is_file():
                raise FileNotFoundError(path)
        _write_national_peak_metadata(
            output / "car_peak_model.json", fit, peak, provisional, complete=False,
        )
        paths.cache.mkdir(parents=True, exist_ok=True)
        with open_connection() as connection:
            connection.execute("LOAD spatial")
            unfitted = _prepare_unfitted_costs(
                connection, edges=paths.edges, config=network, cache=paths.unfitted,
            )
            origins, jobs, features = _national_activity_and_features(
                connection, paths=paths, unfitted=unfitted, network=network,
                fit=fit, peak=peak, margin_m=avatar_settings.activity_subset_margin_m,
            )
            fitted = network.model_copy(update={
                "car_speed": network.car_speed.model_copy(update={
                    "fit_file": fit.resolve(), "edge_features_file": features.resolve(),
                    "fit_report_path": None,
                })
            })
            car = output / "car_costs.parquet"
            active = output / "active_costs.parquet"
            combined = output / "edge_costs.parquet"
            car_signature = {
                "edges": _file_signature(paths.edges), "fit": _file_signature(fit),
                "features": _file_signature(features),
                "config": fitted.car_speed.model_dump(mode="json"),
                "logic": hashlib.sha256(Path(speeds.__file__).read_bytes()).hexdigest(),
            }
            if not _checkpoint_matches(cache / "car.json", car_signature, car):
                speeds.build_car_costs(
                    connection, paths.edges, car, config=fitted,
                    cache_directory=cache / "speeds",
                )
                _save_checkpoint(cache / "car.json", car_signature, car)
            active_signature = {
                "edges": _file_signature(paths.edges),
                "nodes": _file_signature(paths.nodes),
                "network": network.model_dump(mode="json"),
                "energy": energy.model_dump(mode="json"),
                "logic": hashlib.sha256(
                    Path(active_costs.__file__).read_bytes()
                ).hexdigest(),
            }
            if not _checkpoint_matches(cache / "active.json", active_signature, active):
                active_summary = enrich_active_edge_costs(
                    connection, paths.edges, paths.nodes, active,
                    energy=energy, network=network,
                )
                logger.info(
                    "%s incomplete profiles, %s unknown surfaces, "
                    "%s zero-speed bike segments",
                    active_summary.incomplete_profile_count,
                    active_summary.unknown_surface_count,
                    active_summary.zero_speed_segment_count,
                )
                if active_summary.zero_speed_segment_count:
                    logger.warning(
                        "%s zero-speed bike segments have null costs",
                        active_summary.zero_speed_segment_count,
                    )
                _save_checkpoint(cache / "active.json", active_signature, active)
            combined_signature = {
                "edges": _file_signature(paths.edges), "car": _file_signature(car),
                "active": _file_signature(active),
                "logic": hashlib.sha256(
                    inspect.getsource(_write_costs).encode("utf-8")
                ).hexdigest(),
            }
            if not _checkpoint_matches(
                cache / "completed.json", combined_signature, combined
            ):
                _write_costs(connection, paths.edges, car, active, combined)
                _save_checkpoint(cache / "completed.json", combined_signature, combined)
            _national_peak_costs(
                connection, paths=paths, features=features, origins=origins, jobs=jobs,
                fit=fit, peak=peak, provisional=provisional, network=network,
            )
            count = connection.execute(
                "SELECT count(*) FROM read_parquet(?)", [str(combined)]
            ).fetchone()[0]
            incomplete, zero_speed = connection.execute(
                """SELECT count(*) FILTER (WHERE climb_m IS NULL),
                          coalesce(sum(bike_zero_speed_segments), 0)
                   FROM read_parquet(?)""",
                [str(active)],
            ).fetchone()
        period_outputs = [
            output / network.gridgraph.car_grid_period_files[name]
            for name in network.national_car_periods
        ]
        summary.write_text(
            f"# National area costs: {spec.name}, {state}\n\n"
            f"- Inputs: {paths.edges}, {paths.nodes}, {paths.origins}, {paths.jobs}\n"
            f"- Speed fit: {fit}\n- Peak model: {peak}\n"
            f"- Provisional peak: {provisional}\n- Directed edges: {count}\n"
            f"- Elapsed: {time.monotonic() - started:.1f} s\n"
            f"- Warnings: {'provisional Gironde peak model; ' if provisional else ''}"
            f"{incomplete} incomplete profiles, {zero_speed} zero-speed bike "
            f"segments; see {log} for active-cost diagnostics.\n"
            f"- Outputs: {combined}, {car}, {active}, {features}, "
            f"{output / 'car_peak_factors.parquet'}, "
            f"{', '.join(str(path) for path in period_outputs)}, "
            f"{output / 'car_peak_model.json'}\n",
            encoding="utf-8",
        )
        return 0
    except Exception:
        logger.exception("national area costs failed")
        summary.write_text(
            f"# National area costs\n\nFailed; see {log}.\n", encoding="utf-8"
        )
        raise
    finally:
        for target in (logger, speeds.logger, active_costs.logger):
            target.removeHandler(handler)
        handler.close()


def main(argv: list[str] | None = None) -> int:
    """Run elevation and B1 costs, with resumable outputs and timing (8.1)."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=int, required=True)
    parser.add_argument("--area", choices=("pilot", "national"), default="pilot")
    parser.add_argument("--department-area")
    parser.add_argument("--repo-root", type=Path)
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
    if args.department_area is not None or args.repo_root is not None:
        if args.department_area is None or args.repo_root is None:
            parser.error("--department-area and --repo-root must be supplied together")
        if args.prepare_fit_baseline:
            parser.error("--prepare-fit-baseline is only available for the pilot")
        return _run_national_area(
            root=args.repo_root.resolve(), area=args.department_area, state=args.state,
            network=network, energy=energy,
        )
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
