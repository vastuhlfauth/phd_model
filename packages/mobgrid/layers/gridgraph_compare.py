"""Pilot comparison of 1 km grid graphs with their full routing networks."""

from __future__ import annotations

import inspect
import json
import os
import time
from dataclasses import dataclass, replace
from datetime import date, datetime
from pathlib import Path
from typing import Literal

import duckdb
import numpy as np
import numpy.typing as npt
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq
from common.config import PilotConfig, load_pilot_config
from common.grid import _CELL_ID_BASE
from landgrid.origins.fichiers_fonciers import load_origins_config

from mobgrid.energy.rates import load_energy_config
from mobgrid.graph.csr import (
    CSRGraph,
    csr_from_indexed_edges,
    graph_memory_bytes,
    load_graph,
)
from mobgrid.graph.dijkstra import SearchWorkspace, search
from mobgrid.layers import gridgraph
from mobgrid.osm.config import GridGraphConfig, load_network_config

ComparisonMode = Literal["car", "bike"]
StrayRule = Literal["keep_all", "drop_threshold"]
CombinedCarVariant = Literal["own_cell", "block5", "block5_transit"]

_RING_ORDER = {"adjacent": 1, "knight": 2, "outer": 3}
_TIME_COLUMN = {"car": "time_ff_s", "bike": "time_s"}
_GRAPH_MODE = {"car": "car_local", "bike": "bike"}

_REFERENCE_SCHEMA = pa.schema([
    ("origin_cell", pa.int64()),
    ("destination_cell", pa.int64()),
    ("reference_time_s", pa.float64()),
    ("straight_m", pa.float64()),
    ("density_third", pa.string()),
])
_REFERENCE_ORIGIN_SCHEMA = pa.schema([
    ("origin_cell", pa.int64()),
    ("density_third", pa.string()),
    ("reference_search_s", pa.float64()),
    ("reference_settled_nodes", pa.int64()),
])
_PAIR_SCHEMA = pa.schema([
    ("mode", pa.string()),
    ("variant", pa.string()),
    ("neighbours", pa.int8()),
    ("stray_rule", pa.string()),
    ("origin_cell", pa.int64()),
    ("destination_cell", pa.int64()),
    ("density_third", pa.string()),
    ("straight_m", pa.float64()),
    ("reference_time_s", pa.float64()),
    ("grid_time_s", pa.float64()),
    ("grid_distance_m", pa.float64()),
    ("grid_edges", pa.float64()),
    ("reference_reached", pa.bool_()),
    ("grid_reached", pa.bool_()),
])
_ORIGIN_STATS_SCHEMA = pa.schema([
    ("mode", pa.string()),
    ("variant", pa.string()),
    ("origin_cell", pa.int64()),
    ("density_third", pa.string()),
    ("reference_search_s", pa.float64()),
    ("reference_settled_nodes", pa.int64()),
    ("grid_search_s", pa.float64()),
    ("grid_settled_nodes", pa.int64()),
    ("grid_graph_edges", pa.int64()),
    ("grid_graph_memory_bytes", pa.int64()),
])
_COMBINED_REFERENCE_SCHEMA = pa.schema([
    ("period", pa.string()),
    ("origin_cell", pa.int64()),
    ("destination_cell", pa.int64()),
    ("density_third", pa.string()),
    ("straight_m", pa.float64()),
    ("reference_time_s", pa.float64()),
])
_COMBINED_PAIR_SCHEMA = pa.schema([
    ("period", pa.string()),
    ("graph", pa.string()),
    ("origin_cell", pa.int64()),
    ("destination_cell", pa.int64()),
    ("density_third", pa.string()),
    ("straight_m", pa.float64()),
    ("reference_time_s", pa.float64()),
    ("comparison_time_s", pa.float64()),
    ("reference_reached", pa.bool_()),
    ("comparison_reached", pa.bool_()),
    ("origin_outside_scc", pa.bool_()),
    ("destination_outside_scc", pa.bool_()),
])
_COMBINED_ORIGIN_SCHEMA = pa.schema([
    ("period", pa.string()),
    ("graph", pa.string()),
    ("origin_cell", pa.int64()),
    ("density_third", pa.string()),
    ("search_s", pa.float64()),
    ("settled_nodes", pa.int64()),
    ("graph_nodes", pa.int64()),
    ("graph_edges", pa.int64()),
    ("graph_memory_bytes", pa.int64()),
])


@dataclass(frozen=True)
class GridVariant:
    """Neighbourhood and stray-edge filter for one comparison graph."""

    neighbours: int
    stray_rule: StrayRule
    stray_threshold: float | None = None

    @property
    def name(self) -> str:
        if self.stray_rule == "keep_all":
            stray = "keep_all"
        elif self.stray_threshold is not None:
            stray = f"drop_gt_{self.stray_threshold:g}"
        else:
            raise ValueError("drop-threshold variant has no threshold")
        return f"n{self.neighbours}_{stray}"


@dataclass(frozen=True)
class GridSearchResult:
    """Settled cell labels and exact search diagnostics."""

    cells: npt.NDArray[np.int64]
    time_s: npt.NDArray[np.float64]
    distance_m: npt.NDArray[np.float64]
    grid_edges: npt.NDArray[np.float64]
    settled_nodes: int
    search_seconds: float
    graph_edges: int
    graph_memory_bytes: int


@dataclass(frozen=True)
class ReferenceSearchResult:
    """Full-network point-cell labels and exact search diagnostics."""

    cells: npt.NDArray[np.int64]
    time_s: npt.NDArray[np.float64]
    settled_nodes: int
    search_seconds: float


@dataclass(frozen=True)
class CombinedGraphSearch:
    """A graph, its cell-point indices and reusable exact-search workspace."""

    name: str
    graph: CSRGraph
    point_indices: npt.NDArray[np.int32]
    workspace: SearchWorkspace


@dataclass(frozen=True)
class PairMetrics:
    """Time-error and reach metrics for one distance band."""

    reference_pairs: int
    grid_reached_pairs: int
    common_pairs: int
    bias: float | None
    median_abs_relative_error: float | None
    median_abs_error_min: float | None
    within_tolerance_share: dict[float, float | None]
    reference_missed_share: float | None
    grid_extra_share: float | None
    calibration_factor: float | None
    calibrated_median_abs_relative_error: float | None


def pair_metrics(
    reference_time_s: npt.NDArray[np.float64],
    grid_time_s: npt.NDArray[np.float64],
    *,
    time_tolerances_min: tuple[float, ...],
    calibration_factor: float | None = None,
) -> PairMetrics:
    """Compute time errors and reach shares from union-pair time arrays."""
    reference = np.asarray(reference_time_s, dtype=np.float64)
    grid = np.asarray(grid_time_s, dtype=np.float64)
    if (
        reference.ndim != 1
        or grid.shape != reference.shape
        or np.any(np.isinf(reference))
        or np.any(np.isinf(grid))
        or np.any(reference[np.isfinite(reference)] < 0)
        or np.any(grid[np.isfinite(grid)] < 0)
        or any(not np.isfinite(value) or value <= 0
               for value in time_tolerances_min)
        or (calibration_factor is not None
            and (not np.isfinite(calibration_factor) or calibration_factor <= 0))
    ):
        raise ValueError("invalid pair times, tolerances or calibration factor")
    reference_reached = np.isfinite(reference)
    grid_reached = np.isfinite(grid)
    common = reference_reached & grid_reached
    positive_reference = common & (reference > 0)
    reference_pairs = int(np.count_nonzero(reference_reached))
    grid_reached_pairs = int(np.count_nonzero(grid_reached))
    common_pairs = int(np.count_nonzero(common))
    reference_missed = reference_reached & ~grid_reached
    grid_extra = grid_reached & ~reference_reached
    absolute_error_min = np.abs(grid[common] - reference[common]) / 60.0
    ratios = grid[positive_reference] / reference[positive_reference]
    factor = (
        float(np.mean(ratios)) if len(ratios) and calibration_factor is None
        else calibration_factor
    )
    if factor is None or not len(ratios):
        calibrated_error = None
    else:
        calibrated_error = float(np.median(np.abs(ratios / factor - 1.0)))
    return PairMetrics(
        reference_pairs=reference_pairs,
        grid_reached_pairs=grid_reached_pairs,
        common_pairs=common_pairs,
        bias=float(np.mean(ratios - 1.0)) if len(ratios) else None,
        median_abs_relative_error=(
            float(np.median(np.abs(ratios - 1.0))) if len(ratios) else None
        ),
        median_abs_error_min=(
            float(np.median(absolute_error_min))
            if len(absolute_error_min) else None
        ),
        within_tolerance_share={
            tolerance: (
                float(np.mean(absolute_error_min <= tolerance))
                if len(absolute_error_min) else None
            )
            for tolerance in time_tolerances_min
        },
        reference_missed_share=(
            float(np.count_nonzero(reference_missed) / reference_pairs)
            if reference_pairs else None
        ),
        grid_extra_share=(
            float(np.count_nonzero(grid_extra) / grid_reached_pairs)
            if grid_reached_pairs else None
        ),
        calibration_factor=factor,
        calibrated_median_abs_relative_error=calibrated_error,
    )


def distance_band_mask(
    straight_distance_m: npt.NDArray[np.float64],
    lower_km: float,
    upper_km: float | None,
) -> npt.NDArray[np.bool_]:
    """Select a half-open straight-distance band in km (section 13)."""
    distance = np.asarray(straight_distance_m, dtype=np.float64)
    if (
        distance.ndim != 1
        or np.any(~np.isfinite(distance))
        or np.any(distance < 0)
        or not np.isfinite(lower_km)
        or lower_km < 0
        or (
            upper_km is not None
            and (not np.isfinite(upper_km) or upper_km <= lower_km)
        )
    ):
        raise ValueError("invalid straight distances or band limits")
    selected = distance >= lower_km * 1000
    if upper_km is not None:
        selected &= distance < upper_km * 1000
    return selected


def _with_time_weight(graph: CSRGraph, weight_name: str) -> CSRGraph:
    """Search with an aligned edge-time weight in seconds (sections 8.5, 13)."""
    if weight_name not in graph.weights:
        raise ValueError(f"{graph.mode} graph has no {weight_name!r} time weight")
    values = np.asarray(graph.weights[weight_name], dtype=np.float64)
    if (
        values.shape != (len(graph.indices),)
        or np.any(~np.isfinite(values))
        or np.any(values < 0)
    ):
        raise ValueError(f"{graph.mode} graph has invalid {weight_name!r} costs")
    return replace(
        graph, weights={**graph.weights, "time_s": graph.weights[weight_name]}
    )


def _load_contracted_period_times(
    connection: duckdb.DuckDBPyConnection,
    graph: CSRGraph,
    split_edges_path: Path,
    split_costs_path: Path,
    original_costs_path: Path,
    period_costs_path: Path,
) -> npt.NDArray[np.float64]:
    """Align period seconds with a contracted full car graph (sections 8.5, 13)."""
    if graph.mode != "car" or not len(graph.member_edge_rows):
        raise ValueError("period alignment requires a nonempty full car graph")
    members = np.unique(graph.member_edge_rows)
    connection.register("_compare_car_members", pa.table({
        "row_id": members,
    }))
    try:
        table = connection.execute(f"""
            WITH numbered AS (
                SELECT row_number() OVER () - 1 AS row_id, edge_key
                FROM read_parquet('{gridgraph._sql_path(split_edges_path)}')
            )
            SELECT m.row_id, c.car_time_s AS split_time,
                   c.length_m AS split_length, o.car_time_s AS original_time,
                   o.length_m AS original_length, p.time_s AS period_time
            FROM _compare_car_members m
            LEFT JOIN numbered e USING (row_id)
            LEFT JOIN read_parquet('{gridgraph._sql_path(split_costs_path)}') c
                ON c.edge_key = e.edge_key
            LEFT JOIN read_parquet('{gridgraph._sql_path(original_costs_path)}') o
                ON o.edge_key = split_part(e.edge_key, '#', 1)
            LEFT JOIN read_parquet('{gridgraph._sql_path(period_costs_path)}') p
                ON p.edge_key = split_part(e.edge_key, '#', 1)
            ORDER BY m.row_id
        """).to_arrow_table()
    finally:
        connection.unregister("_compare_car_members")
    if (
        len(table) != len(members)
        or any(table.column(name).null_count for name in table.column_names)
        or not np.array_equal(
            table.column("row_id").to_numpy(), members
        )
    ):
        raise ValueError("full car period edge joins are incomplete or duplicated")
    split_time = table.column("split_time").to_numpy()
    split_length = table.column("split_length").to_numpy()
    original_time = table.column("original_time").to_numpy()
    original_length = table.column("original_length").to_numpy()
    period_time = table.column("period_time").to_numpy()
    if any(
        not np.isfinite(values).all() or np.any(values < 0)
        for values in (
            split_time, split_length, original_time, original_length, period_time
        )
    ):
        raise ValueError("full car period edge costs are invalid")
    fraction = np.zeros(len(members), dtype=np.float64)
    has_time = original_time > 0
    fraction[has_time] = split_time[has_time] / original_time[has_time]
    has_length = ~has_time & (original_length > 0)
    fraction[has_length] = split_length[has_length] / original_length[has_length]
    ambiguous = ~has_time & ~has_length
    if np.any(ambiguous & ((split_time != 0) | (period_time != 0))):
        raise ValueError("cannot apportion costs to a zero-length full car edge")
    positions = np.searchsorted(members, graph.member_edge_rows)
    aligned_free_flow = np.add.reduceat(
        split_time[positions], graph.member_offsets[:-1]
    )
    if not np.allclose(
        aligned_free_flow, graph.weights["time_s"], rtol=1e-6, atol=1e-4
    ):
        raise ValueError("full graph costs are misaligned with split car edges")
    return np.add.reduceat(
        (period_time * fraction)[positions], graph.member_offsets[:-1]
    )


def sample_origin_cells(
    candidates: pa.Table,
    *,
    sample_per_third: int,
    seed: int,
) -> pa.Table:
    """Select a reproducible equal sample from population-ranked thirds."""
    required = ("cell_id", "individuals")
    missing = set(required).difference(candidates.column_names)
    if missing:
        raise ValueError(f"origin candidates are missing columns: {sorted(missing)}")
    if any(candidates.column(name).null_count for name in required):
        raise ValueError("origin candidates contain null IDs or population")
    if sample_per_third <= 0 or seed < 0:
        raise ValueError("sample size must be positive and seed nonnegative")
    cell_ids = np.asarray(
        candidates.column("cell_id").to_numpy(zero_copy_only=False), dtype=np.int64
    )
    population = np.asarray(
        candidates.column("individuals").to_numpy(zero_copy_only=False),
        dtype=np.float64,
    )
    if (
        len(cell_ids) == 0
        or len(np.unique(cell_ids)) != len(cell_ids)
        or np.any(~np.isfinite(population))
        or np.any(population <= 0)
    ):
        raise ValueError("origin candidates need unique cells with positive population")
    ranked = np.lexsort((cell_ids, population))
    strata = np.array_split(ranked, 3)
    if any(len(stratum) < sample_per_third for stratum in strata):
        raise ValueError("each population third must contain enough origin cells")
    rng = np.random.default_rng(seed)
    selections: list[np.ndarray] = []
    labels: list[str] = []
    for label, stratum in zip(
        ("sparse", "intermediate", "dense"), strata, strict=True
    ):
        chosen = np.sort(rng.choice(stratum, sample_per_third, replace=False))
        selections.append(chosen)
        labels.extend([label] * len(chosen))
    selected = np.concatenate(selections)
    order = np.lexsort((cell_ids[selected], np.asarray(labels)))
    selected = selected[order]
    labels_array = np.asarray(labels, dtype=object)[order]
    return pa.table({
        "cell_id": pa.array(cell_ids[selected], type=pa.int64()),
        "individuals": pa.array(population[selected], type=pa.float64()),
        "density_third": pa.array(labels_array, type=pa.string()),
    })


def build_grid_graph(
    points: pa.Table,
    edges: pa.Table,
    mode: ComparisonMode,
    variant: GridVariant,
    *,
    reference_mass_kg: float,
    bike_mass_kg: float,
) -> CSRGraph:
    """Build an in-memory CSR graph from directed 1 km edge rows."""
    if mode not in _TIME_COLUMN:
        raise ValueError(f"unsupported comparison mode: {mode}")
    if variant.neighbours not in (8, 16, 24):
        raise ValueError("neighbours must be 8, 16 or 24")
    if variant.stray_rule not in ("keep_all", "drop_threshold"):
        raise ValueError(f"unsupported stray rule: {variant.stray_rule}")
    if variant.stray_rule == "keep_all" and variant.stray_threshold is not None:
        raise ValueError("keep-all stray rule must not define a threshold")
    if variant.stray_rule == "drop_threshold" and (
        variant.stray_threshold is None
        or not np.isfinite(variant.stray_threshold)
        or not 0 <= variant.stray_threshold <= 1
    ):
        raise ValueError("drop-threshold stray rule needs a probability")
    if points.column("cell_id").null_count:
        raise ValueError("grid points contain null cell IDs")
    cell_ids = np.asarray(
        points.column("cell_id").to_numpy(zero_copy_only=False), dtype=np.int64
    )
    if len(cell_ids) == 0 or len(np.unique(cell_ids)) != len(cell_ids):
        raise ValueError("grid points must have unique cell IDs")
    order = np.argsort(cell_ids, kind="stable")
    cell_ids = cell_ids[order]

    required = ("from_cell", "to_cell", "ring", "stray_share",
                _TIME_COLUMN[mode], "distance_m")
    missing = set(required).difference(edges.column_names)
    if missing:
        raise ValueError(f"grid edge table is missing columns: {sorted(missing)}")
    if any(edges.column(name).null_count for name in required):
        raise ValueError("grid edges contain null routing values")
    ring = edges.column("ring").to_pylist()
    try:
        ring_order = np.fromiter(
            (_RING_ORDER[value] for value in ring), dtype=np.int8, count=len(ring)
        )
    except KeyError as exc:
        raise ValueError(f"unknown grid edge ring: {exc.args[0]}") from exc
    keep = ring_order <= {8: 1, 16: 2, 24: 3}[variant.neighbours]
    stray_share = np.asarray(
        edges.column("stray_share").to_numpy(zero_copy_only=False), dtype=np.float64
    )
    if np.any(~np.isfinite(stray_share)) or np.any(
        (stray_share < 0) | (stray_share > 1)
    ):
        raise ValueError("grid edge stray shares must be finite probabilities")
    if variant.stray_rule == "drop_threshold":
        keep &= stray_share <= variant.stray_threshold

    from_cells = np.asarray(
        edges.column("from_cell").to_numpy(zero_copy_only=False), dtype=np.int64
    )[keep]
    to_cells = np.asarray(
        edges.column("to_cell").to_numpy(zero_copy_only=False), dtype=np.int64
    )[keep]
    sources = np.searchsorted(cell_ids, from_cells)
    targets = np.searchsorted(cell_ids, to_cells)
    if (
        np.any(sources >= len(cell_ids))
        or np.any(targets >= len(cell_ids))
        or not np.array_equal(cell_ids[sources], from_cells)
        or not np.array_equal(cell_ids[targets], to_cells)
    ):
        raise ValueError("grid edges must connect cells with representative points")
    times = np.asarray(
        edges.column(_TIME_COLUMN[mode]).to_numpy(zero_copy_only=False),
        dtype=np.float64,
    )[keep]
    distances = np.asarray(
        edges.column("distance_m").to_numpy(zero_copy_only=False), dtype=np.float64
    )[keep]
    if (
        np.any(~np.isfinite(times)) or np.any(times < 0)
        or np.any(~np.isfinite(distances)) or np.any(distances < 0)
    ):
        raise ValueError("grid edge times and distances must be finite and nonnegative")

    return csr_from_indexed_edges(
        _GRAPH_MODE[mode],
        cell_ids,
        sources,
        targets,
        {
            "time_s": times,
            "distance_m": distances,
            "grid_edges": np.ones(len(times), dtype=np.float32),
        },
        reference_mass_kg=reference_mass_kg,
        bike_mass_kg=bike_mass_kg,
    )


def search_grid_graph(
    graph: CSRGraph,
    workspace: SearchWorkspace,
    source_cell: int,
    cutoff_s: float,
) -> GridSearchResult:
    """Run exact heap Dijkstra and return time, distance and edge-count sums."""
    if graph is not workspace.graph:
        raise ValueError("workspace belongs to a different grid graph")
    source = int(np.searchsorted(graph.node_ids, source_cell))
    if source >= len(graph.node_ids) or graph.node_ids[source] != source_cell:
        raise ValueError(f"source cell {source_cell} has no representative point")
    started = time.perf_counter()
    result = search(
        graph,
        workspace,
        np.asarray([source], dtype=np.int32),
        np.zeros(1, dtype=np.float64),
        cutoff_s,
        queue="heap",
    )
    elapsed = time.perf_counter() - started
    settled = result.settled.copy()
    secondary = workspace.secondary[settled].copy()
    return GridSearchResult(
        cells=graph.node_ids[settled].copy(),
        time_s=(workspace.times[settled] * result.scale).copy(),
        distance_m=secondary[:, 0].copy(),
        grid_edges=secondary[:, 1].copy(),
        settled_nodes=result.count,
        search_seconds=elapsed,
        graph_edges=len(graph.indices),
        graph_memory_bytes=graph_memory_bytes(graph),
    )


def search_full_network(
    graph: CSRGraph,
    workspace: SearchWorkspace,
    origin_cell: int,
    origin_node_index: int,
    point_cells: npt.NDArray[np.int64],
    point_node_indices: npt.NDArray[np.int32],
    cutoff_s: float,
) -> ReferenceSearchResult:
    """Search the exact full network to every representative point cell."""
    if graph is not workspace.graph:
        raise ValueError("workspace belongs to a different full graph")
    if (
        point_cells.ndim != 1
        or point_node_indices.shape != point_cells.shape
        or not len(point_cells)
        or np.any(point_node_indices < 0)
        or np.any(point_node_indices >= len(graph.node_ids))
        or not np.isfinite(cutoff_s)
        or cutoff_s <= 0
    ):
        raise ValueError("invalid point cells, graph nodes or cutoff")
    if origin_node_index < 0 or origin_node_index >= len(graph.node_ids):
        raise ValueError("origin node is outside the full graph")
    started = time.perf_counter()
    result = search(
        graph,
        workspace,
        np.asarray([origin_node_index], dtype=np.int32),
        np.zeros(1, dtype=np.float64),
        cutoff_s,
        queue="heap",
        target_nodes=np.unique(point_node_indices),
    )
    elapsed = time.perf_counter() - started
    target_settled = (
        workspace.settled_stamps[point_node_indices] == result.generation
    )
    target_times = np.full(len(point_cells), np.inf, dtype=np.float64)
    target_times[target_settled] = workspace.times[
        point_node_indices[target_settled]
    ]
    reached = np.isfinite(target_times) & (point_cells != origin_cell)
    return ReferenceSearchResult(
        cells=point_cells[reached].copy(),
        time_s=target_times[reached].copy(),
        settled_nodes=result.count,
        search_seconds=elapsed,
    )


def _arrow_from_arrays(
    schema: pa.Schema, columns: dict[str, npt.ArrayLike]
) -> pa.Table:
    return pa.Table.from_arrays(
        [
            pa.array(columns[field.name], type=field.type)
            for field in schema
        ],
        schema=schema,
    )


def _write_arrow_table(table: pa.Table, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    try:
        pq.write_table(table, temporary, compression="zstd")
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def _combine_parquet_parts(parts: list[Path], destination: Path) -> None:
    if not parts:
        raise ValueError(f"no comparison parts found for {destination}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(
        f"{destination.name}.{os.getpid()}.tmp"
    )
    temporary.unlink(missing_ok=True)
    sources = "[" + ", ".join(
        "'" + gridgraph._sql_path(path) + "'" for path in parts
    ) + "]"
    try:
        with duckdb.connect() as connection:
            connection.execute(
                f"COPY (SELECT * FROM read_parquet({sources}, union_by_name=true)) "
                f"TO '{gridgraph._sql_path(temporary)}' "
                "(FORMAT PARQUET, COMPRESSION ZSTD)"
            )
        temporary.replace(destination)
    finally:
        temporary.unlink(missing_ok=True)


def _write_compare_checkpoint(path: Path, checkpoint: dict[str, object]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    try:
        temporary.write_text(
            json.dumps(checkpoint, sort_keys=True, indent=2), encoding="utf-8"
        )
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def _append_compare_log(path: Path, message: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().astimezone().isoformat(timespec="seconds")
    with path.open("a", encoding="utf-8") as stream:
        stream.write(f"{stamp} {message}\n")


def _point_indices(
    graph: CSRGraph,
    point_nodes: npt.NDArray[np.int64],
) -> npt.NDArray[np.int32]:
    if np.any(np.diff(graph.node_ids) < 0):
        raise ValueError("full graph node IDs must be sorted")
    indices = np.searchsorted(graph.node_ids, point_nodes)
    if (
        np.any(indices >= len(graph.node_ids))
        or not np.array_equal(graph.node_ids[indices], point_nodes)
    ):
        raise ValueError("full graph is missing representative point nodes")
    return indices.astype(np.int32)


def _align_values(
    source_cells: npt.NDArray[np.int64],
    source_values: npt.NDArray[np.float64],
    target_cells: npt.NDArray[np.int64],
) -> npt.NDArray[np.float64]:
    aligned = np.full(len(target_cells), np.nan, dtype=np.float64)
    if not len(source_cells):
        return aligned
    order = np.argsort(source_cells, kind="stable")
    cells = source_cells[order]
    values = source_values[order]
    positions = np.searchsorted(cells, target_cells)
    valid = positions < len(cells)
    valid_indices = np.flatnonzero(valid)
    valid[valid_indices] &= (
        cells[positions[valid_indices]] == target_cells[valid_indices]
    )
    aligned[valid] = values[positions[valid]]
    return aligned


def _density_candidates(
    points_path: Path,
    population_path: Path,
    boundary_path: Path,
    resolution_m: int,
    node_column: str,
) -> pa.Table:
    if node_column not in {"node_id", "bike_node_id"}:
        raise ValueError(f"unsupported representative-point node column: {node_column}")
    with duckdb.connect() as connection:
        connection.execute("LOAD spatial")
        connection.execute("""
            CREATE TEMP TABLE _compare_boundary AS
            SELECT ST_Union_Agg(ST_GeomFromWKB(geometry_wkb)) AS geom
            FROM read_parquet(?)
        """, [str(boundary_path)])
        boundary_count = connection.execute(
            "SELECT count(*) FROM _compare_boundary WHERE geom IS NOT NULL"
        ).fetchone()
        if boundary_count is None or boundary_count[0] != 1:
            raise ValueError(
                f"Gironde boundary file has no usable geometry: {boundary_path}"
            )
        return connection.execute(f"""
            SELECT p.cell_id, o.individuals
            FROM read_parquet(?) p
            JOIN read_parquet(?) o USING (cell_id)
            CROSS JOIN _compare_boundary b
            WHERE p.residents AND coalesce(o.individuals, 0) > 0
              AND p.role = 'destination'
            AND p.{node_column} IS NOT NULL
              AND ST_Covers(
                  b.geom,
                  ST_Point(
                      ((p.cell_id % {_CELL_ID_BASE}) + 0.5) * {resolution_m},
                      ((p.cell_id // {_CELL_ID_BASE}) + 0.5) * {resolution_m}
                  )
              )
            ORDER BY p.cell_id
        """, [str(points_path), str(population_path)]).to_arrow_table()


def _batch_table(
    schema: pa.Schema,
    arrays: dict[str, list[npt.ArrayLike]],
) -> pa.Table:
    columns = {
        field.name: (
            np.concatenate(arrays[field.name])
            if arrays[field.name]
            else np.empty(0, dtype=np.float64)
        )
        for field in schema
    }
    return _arrow_from_arrays(schema, columns)


def _comparison_pair_table(
    mode: ComparisonMode,
    variant: GridVariant,
    origin_cell: int,
    density_third: str,
    reference_cells: npt.NDArray[np.int64],
    reference_times: npt.NDArray[np.float64],
    grid_result: GridSearchResult,
    point_cells: npt.NDArray[np.int64],
    point_x: npt.NDArray[np.float64],
    point_y: npt.NDArray[np.float64],
) -> pa.Table:
    pair_cells = np.intersect1d(
        np.union1d(reference_cells, grid_result.cells), point_cells
    )
    pair_cells = pair_cells[pair_cells != origin_cell]
    reference_values = _align_values(reference_cells, reference_times, pair_cells)
    grid_times = _align_values(grid_result.cells, grid_result.time_s, pair_cells)
    grid_distances = _align_values(
        grid_result.cells, grid_result.distance_m, pair_cells
    )
    grid_edges = _align_values(grid_result.cells, grid_result.grid_edges, pair_cells)
    origin_index = int(np.searchsorted(point_cells, origin_cell))
    destination_indices = np.searchsorted(point_cells, pair_cells)
    if (
        origin_index >= len(point_cells)
        or point_cells[origin_index] != origin_cell
        or np.any(destination_indices >= len(point_cells))
        or not np.array_equal(point_cells[destination_indices], pair_cells)
    ):
        raise ValueError("comparison pair cells are missing representative points")
    straight = np.hypot(
        point_x[destination_indices] - point_x[origin_index],
        point_y[destination_indices] - point_y[origin_index],
    )
    stray_label = (
        "keep_all"
        if variant.stray_rule == "keep_all"
        else f"drop_gt_{variant.stray_threshold:g}"
    )
    return _arrow_from_arrays(_PAIR_SCHEMA, {
        "mode": np.repeat(mode, len(pair_cells)),
        "variant": np.repeat(variant.name, len(pair_cells)),
        "neighbours": np.full(len(pair_cells), variant.neighbours, dtype=np.int8),
        "stray_rule": np.repeat(stray_label, len(pair_cells)),
        "origin_cell": np.full(len(pair_cells), origin_cell, dtype=np.int64),
        "destination_cell": pair_cells,
        "density_third": np.repeat(density_third, len(pair_cells)),
        "straight_m": straight,
        "reference_time_s": reference_values,
        "grid_time_s": grid_times,
        "grid_distance_m": grid_distances,
        "grid_edges": grid_edges,
        "reference_reached": np.isfinite(reference_values),
        "grid_reached": np.isfinite(grid_times),
    })


def _variants(settings: GridGraphConfig) -> tuple[GridVariant, ...]:
    variants: list[GridVariant] = []
    for neighbours in settings.compare_neighbourhoods:
        variants.append(GridVariant(neighbours, "keep_all"))
        variants.extend(
            GridVariant(neighbours, "drop_threshold", threshold)
            for threshold in settings.compare_stray_thresholds
        )
    return tuple(variants)


def _validate_edge_cutoffs(settings: GridGraphConfig) -> None:
    """Require stored grid edges to cover every comparison reference cutoff."""
    for mode, edge_cutoff_s, reference_cutoff_s in (
        ("car", settings.car_grid_cutoff_s, settings.compare_car_cutoff_s),
        ("bike", settings.bike_grid_cutoff_s, settings.compare_bike_cutoff_s),
    ):
        if edge_cutoff_s < reference_cutoff_s:
            raise ValueError(
                f"{mode} grid-edge cutoff ({edge_cutoff_s:g} s) is below "
                f"the comparison reference cutoff ({reference_cutoff_s:g} s); "
                f"rerun {mode}-edges with the configured cutoff"
            )


def _validate_edge_checkpoint(
    root: Path,
    pilot: PilotConfig,
    settings: GridGraphConfig,
    state: int,
    area: str,
    mode: ComparisonMode,
) -> None:
    """Reject grid-edge outputs not built from the current cutoff/configuration."""
    base = (
        gridgraph._rooted_path(root, pilot.paths["base"])
        / "network" / str(state) / area
    )
    interim = (
        gridgraph._rooted_path(root, pilot.paths["interim"])
        / "network" / str(state) / area
    )
    pilot_path = root / "config" / "pilot.yaml"
    network_path = root / "config" / "network.yaml"
    points_path = base / settings.points_1000m_pattern
    if mode == "car":
        graph_path = base / "graph" / "car_local.npz"
        inputs = [
            pilot_path, network_path, graph_path, points_path,
            base / "_split" / "edges.parquet",
            base / "_split" / "edge_costs.parquet",
            base / "edges.parquet", base / "edge_costs.parquet",
            *(base / name for name in settings.car_grid_period_files.values()),
        ]
        outputs = [
            base / settings.car_grid_edges_pattern,
            base / settings.car_grid_splits_pattern,
            base / settings.car_grid_unreached_pattern,
        ]
        marker = interim / settings.car_grid_checkpoint_pattern
        signature = b"car-grid-edges"
    else:
        graph_path = base / "graph" / "bike.npz"
        inputs = [
            pilot_path, network_path, graph_path, points_path,
            base / "_split" / "edges.parquet",
            base / "_split" / "edge_costs.parquet",
        ]
        outputs = [
            base / settings.bike_grid_edges_pattern,
            base / settings.bike_grid_unreached_pattern,
        ]
        marker = interim / settings.bike_grid_checkpoint_pattern
        signature = b"bike-grid-edges"
    code = [
        Path(inspect.getfile(gridgraph)),
        Path(inspect.getfile(search)),
        Path(inspect.getfile(CSRGraph)),
    ]
    fingerprint = gridgraph.point_fingerprint([*inputs, *code], signature)
    if not gridgraph.checkpoint_matches(marker, fingerprint, outputs):
        raise ValueError(
            f"{mode} grid-edge outputs are stale for the configured comparison; "
            f"rerun `python -m mobgrid.layers.gridgraph {mode}-edges "
            f"--state {state} --area {area} --force`"
        )


def _save_reference_batches(
    graph: CSRGraph,
    point_cells: npt.NDArray[np.int64],
    point_node_indices: npt.NDArray[np.int32],
    point_x: npt.NDArray[np.float64],
    point_y: npt.NDArray[np.float64],
    sample: pa.Table,
    mode: ComparisonMode,
    cutoff_s: float,
    batch_size: int,
    parts_directory: Path,
    checkpoint: dict[str, object],
    checkpoint_path: Path,
    force: bool,
    log_path: Path,
) -> int:
    workspace = SearchWorkspace(graph, ())
    origin_cells = np.asarray(
        sample.column("cell_id").to_numpy(zero_copy_only=False), dtype=np.int64
    )
    density = sample.column("density_third").to_pylist()
    batch_count = (len(origin_cells) + batch_size - 1) // batch_size
    for batch in range(batch_count):
        start = batch * batch_size
        stop = min(start + batch_size, len(origin_cells))
        pair_path = parts_directory / f"reference_pairs_{batch:04d}.parquet"
        origins_path = parts_directory / f"reference_origins_{batch:04d}.parquet"
        if not force and pair_path.is_file() and origins_path.is_file():
            continue
        pair_arrays: dict[str, list[npt.ArrayLike]] = {
            field.name: [] for field in _REFERENCE_SCHEMA
        }
        origin_rows: list[dict[str, object]] = []
        for index in range(start, stop):
            origin_cell = int(origin_cells[index])
            point_index = int(np.searchsorted(point_cells, origin_cell))
            result = search_full_network(
                graph,
                workspace,
                origin_cell,
                int(point_node_indices[point_index]),
                point_cells,
                point_node_indices,
                cutoff_s,
            )
            target_indices = np.searchsorted(point_cells, result.cells)
            straight = np.hypot(
                point_x[target_indices] - point_x[point_index],
                point_y[target_indices] - point_y[point_index],
            )
            count = len(result.cells)
            for name, value in (
                ("origin_cell", np.full(count, origin_cell, dtype=np.int64)),
                ("destination_cell", result.cells),
                ("reference_time_s", result.time_s),
                ("straight_m", straight),
                ("density_third", np.repeat(density[index], count)),
            ):
                pair_arrays[name].append(value)
            origin_rows.append({
                "origin_cell": origin_cell,
                "density_third": density[index],
                "reference_search_s": result.search_seconds,
                "reference_settled_nodes": result.settled_nodes,
            })
        _write_arrow_table(
            _batch_table(_REFERENCE_SCHEMA, pair_arrays), pair_path
        )
        _write_arrow_table(
            pa.Table.from_pylist(origin_rows, schema=_REFERENCE_ORIGIN_SCHEMA),
            origins_path,
        )
        _append_compare_log(
            log_path, f"{mode} reference batch {batch + 1}/{batch_count} complete"
        )
        completed = checkpoint.setdefault("reference_batches", [])
        if batch not in completed:
            completed.append(batch)
        _write_compare_checkpoint(checkpoint_path, checkpoint)
    return batch_count


def _save_variant_batches(
    graph: CSRGraph,
    variant: GridVariant,
    sample: pa.Table,
    point_cells: npt.NDArray[np.int64],
    point_x: npt.NDArray[np.float64],
    point_y: npt.NDArray[np.float64],
    reference_parts: list[Path],
    reference_origin_parts: list[Path],
    mode: ComparisonMode,
    cutoff_s: float,
    batch_size: int,
    parts_directory: Path,
    checkpoint: dict[str, object],
    checkpoint_path: Path,
    force: bool,
    log_path: Path,
) -> tuple[list[Path], list[Path]]:
    workspace = SearchWorkspace(graph, ("distance_m", "grid_edges"))
    origin_cells = np.asarray(
        sample.column("cell_id").to_numpy(zero_copy_only=False), dtype=np.int64
    )
    density = sample.column("density_third").to_pylist()
    batch_count = len(reference_parts)
    safe_name = variant.name.replace(".", "p")
    pair_parts: list[Path] = []
    stats_parts: list[Path] = []
    variant_batches = checkpoint.setdefault("variant_batches", {})
    assert isinstance(variant_batches, dict)
    completed = variant_batches.setdefault(variant.name, [])
    for batch in range(batch_count):
        start = batch * batch_size
        stop = min(start + batch_size, len(origin_cells))
        pair_path = parts_directory / f"pairs_{safe_name}_{batch:04d}.parquet"
        stats_path = parts_directory / f"stats_{safe_name}_{batch:04d}.parquet"
        pair_parts.append(pair_path)
        stats_parts.append(stats_path)
        if not force and pair_path.is_file() and stats_path.is_file():
            continue
        reference = pq.read_table(reference_parts[batch])
        reference_origins = pq.read_table(reference_origin_parts[batch]).to_pylist()
        reference_origin_cells = np.asarray(
            reference.column("origin_cell").to_numpy(zero_copy_only=False),
            dtype=np.int64,
        )
        reference_cells = np.asarray(
            reference.column("destination_cell").to_numpy(zero_copy_only=False),
            dtype=np.int64,
        )
        reference_times = np.asarray(
            reference.column("reference_time_s").to_numpy(zero_copy_only=False),
            dtype=np.float64,
        )
        ref_stats = {int(row["origin_cell"]): row for row in reference_origins}
        pair_tables: list[pa.Table] = []
        stats_rows: list[dict[str, object]] = []
        for index in range(start, stop):
            origin_cell = int(origin_cells[index])
            result = search_grid_graph(graph, workspace, origin_cell, cutoff_s)
            selected = reference_origin_cells == origin_cell
            result_pairs = _comparison_pair_table(
                mode,
                variant,
                origin_cell,
                density[index],
                reference_cells[selected],
                reference_times[selected],
                result,
                point_cells,
                point_x,
                point_y,
            )
            if len(result_pairs):
                pair_tables.append(result_pairs)
            ref_stat = ref_stats[origin_cell]
            stats_rows.append({
                "mode": mode,
                "variant": variant.name,
                "origin_cell": origin_cell,
                "density_third": density[index],
                "reference_search_s": ref_stat["reference_search_s"],
                "reference_settled_nodes": ref_stat["reference_settled_nodes"],
                "grid_search_s": result.search_seconds,
                "grid_settled_nodes": result.settled_nodes,
                "grid_graph_edges": result.graph_edges,
                "grid_graph_memory_bytes": result.graph_memory_bytes,
            })
        pair_table = (
            pa.concat_tables(pair_tables)
            if pair_tables
            else pa.Table.from_pylist([], schema=_PAIR_SCHEMA)
        )
        _write_arrow_table(pair_table, pair_path)
        _write_arrow_table(
            pa.Table.from_pylist(stats_rows, schema=_ORIGIN_STATS_SCHEMA),
            stats_path,
        )
        _append_compare_log(
            log_path,
            f"{mode} {variant.name} batch {batch + 1}/{batch_count} complete",
        )
        if batch not in completed:
            completed.append(batch)
        _write_compare_checkpoint(checkpoint_path, checkpoint)
    return pair_parts, stats_parts


def run_compare(
    state: int,
    area: str,
    *,
    force: bool = False,
    root: Path = Path("."),
) -> dict[str, object]:
    """Write checkpointed car and bike grid/full-network comparisons."""
    root = root.resolve()
    if Path(area).name != area or area in {"", ".", ".."}:
        raise ValueError(f"invalid network area: {area!r}")
    pilot_path = root / "config" / "pilot.yaml"
    network_path = root / "config" / "network.yaml"
    origins_config_path = root / "config" / "origins.yaml"
    pilot = load_pilot_config(pilot_path)
    network = load_network_config(network_path)
    origins_config = load_origins_config(origins_config_path)
    settings = network.gridgraph
    _validate_edge_cutoffs(settings)
    if state not in pilot.years or state not in network.states:
        raise ValueError(f"unsupported network state: {state}")

    base = (
        gridgraph._rooted_path(root, pilot.paths["base"])
        / "network" / str(state) / area
    )
    points_path = base / settings.points_1000m_pattern
    population_path = (
        gridgraph._rooted_path(root, origins_config.report.output_directory)
        / origins_config.downscale.output_1km_pattern.format(year=state)
    )
    boundary_path = gridgraph._rooted_path(
        root, settings.car_grid_gironde_boundary_path
    )
    interim = gridgraph._rooted_path(root, settings.compare_interim_directory)
    log_directory = gridgraph._rooted_path(root, settings.compare_log_directory)
    run_date = date.today().isoformat()
    log_path = log_directory / f"{run_date}_gridgraph_compare.log"
    summary_path = log_directory / f"{run_date}_gridgraph_compare_summary.md"
    sample_base_path = interim / settings.compare_sample_pattern.format(
        state=state, area=area
    )
    required_inputs = [
        pilot_path, network_path, origins_config_path, points_path,
        population_path, boundary_path,
    ]
    missing = [path for path in required_inputs if not path.is_file()]
    if missing:
        raise FileNotFoundError(
            "gridgraph comparison inputs are missing: "
            + ", ".join(str(path) for path in missing)
        )

    timings: dict[str, float] = {}
    outputs: dict[str, str] = {}
    sample_paths: dict[str, Path] = {}
    sample_counts: dict[str, int] = {}
    sample_count = 0
    candidate_count = 0
    status = "failed"
    warning = ""
    _append_compare_log(
        log_path, f"Started compare state={state} area={area} force={force}"
    )
    try:
        started = time.perf_counter()
        points = pq.read_table(
            points_path,
            columns=[
                "cell_id", "node_id", "bike_node_id", "x", "y", "bike_x",
                "bike_y", "role", "residents",
            ],
        ).sort_by("cell_id")
        point_cells_all = np.asarray(
            points.column("cell_id").to_numpy(zero_copy_only=False), dtype=np.int64
        )
        if points.column("cell_id").null_count or len(
            np.unique(point_cells_all)
        ) != len(point_cells_all):
            raise ValueError(
                "representative points have invalid or duplicate cell IDs"
            )
        for mode in ("car", "bike"):
            node_column = "node_id" if mode == "car" else "bike_node_id"
            coordinate_columns = ("x", "y") if mode == "car" else (
                "bike_x", "bike_y"
            )
            mode_points = points.filter(points.column(node_column).is_valid())
            destination_points = mode_points.filter(
                pc.equal(mode_points.column("role"), "destination")
            )
            candidates = _density_candidates(
                points_path,
                population_path,
                boundary_path,
                settings.car_grid_resolution_m,
                node_column,
            )
            candidate_count += len(candidates)
            sample = sample_origin_cells(
                candidates,
                sample_per_third=settings.compare_sample_per_tertile,
                seed=settings.compare_seed,
            )
            sample_count = len(sample)
            sample_counts[mode] = sample_count
            sample_path = sample_base_path.with_name(
                f"{sample_base_path.stem}_{mode}{sample_base_path.suffix}"
            )
            sample_paths[mode] = sample_path
            _write_arrow_table(sample, sample_path)
            timings[f"{mode} sample selection"] = time.perf_counter() - started
            _append_compare_log(
                log_path,
                f"Selected {sample_count} {mode} origins from "
                f"{len(candidates)} Gironde cells",
            )
            point_cells = np.asarray(
                destination_points.column("cell_id").to_numpy(
                    zero_copy_only=False
                ),
                dtype=np.int64,
            )
            point_x = np.asarray(
                destination_points.column(coordinate_columns[0]).to_numpy(
                    zero_copy_only=False
                ),
                dtype=np.float64,
            )
            point_y = np.asarray(
                destination_points.column(coordinate_columns[1]).to_numpy(
                    zero_copy_only=False
                ),
                dtype=np.float64,
            )
            if (
                not len(point_cells)
                or np.any(~np.isfinite(point_x))
                or np.any(~np.isfinite(point_y))
            ):
                raise ValueError(
                    f"{mode} has no destination points with finite coordinates"
                )
            graph_path = base / "graph" / f"{_GRAPH_MODE[mode]}.npz"
            edge_name = (
                settings.car_grid_edges_pattern if mode == "car"
                else settings.bike_grid_edges_pattern
            )
            edge_path = base / edge_name
            if not graph_path.is_file() or not edge_path.is_file():
                raise FileNotFoundError(
                    f"{mode} comparison graph or grid edges are missing: "
                    f"{graph_path}, {edge_path}"
                )
            _validate_edge_checkpoint(root, pilot, settings, state, area, mode)
            gridgraph.check_graph_freshness([graph_path], [points_path])
            reference_output = interim / settings.compare_reference_pattern.format(
                mode=mode
            )
            pair_output = interim / settings.compare_output_pattern.format(
                mode=mode
            )
            origin_output = interim / settings.compare_origin_stats_pattern.format(
                mode=mode
            )
            marker = interim / settings.compare_checkpoint_pattern.format(mode=mode)
            logic = (
                f"gridgraph-compare-v1:{state}:{area}:{mode}:"
                f"{settings.model_dump_json()}"
            ).encode("utf-8")
            code_inputs = [
                Path(__file__),
                Path(inspect.getfile(search)),
                Path(inspect.getfile(CSRGraph)),
            ]
            fingerprint = gridgraph.point_fingerprint(
                [
                    pilot_path, network_path, origins_config_path, points_path,
                    population_path, boundary_path, graph_path, edge_path,
                    *code_inputs,
                ],
                logic,
            )
            previous: dict[str, object] = {}
            if marker.is_file():
                previous = json.loads(marker.read_text(encoding="utf-8"))
            if (
                not force
                and previous.get("fingerprint") == fingerprint
                and previous.get("complete") is True
                and all(
                    path.is_file()
                    for path in (reference_output, pair_output, origin_output)
                )
            ):
                outputs[mode] = str(pair_output)
                _append_compare_log(
                    log_path, f"{mode} comparison checkpoint matched"
                )
                continue

            parts_directory = (
                interim / settings.compare_parts_directory
                / f"{state}_{area}_{mode}_{fingerprint[:16]}"
            )
            parts_directory.mkdir(parents=True, exist_ok=True)
            checkpoint: dict[str, object] = {
                "state": state,
                "area": area,
                "mode": mode,
                "fingerprint": fingerprint,
                "complete": False,
                "reference_batches": [],
                "variant_batches": {},
            }
            if previous.get("fingerprint") == fingerprint and not force:
                checkpoint.update(previous)
                checkpoint["complete"] = False

            mode_started = time.perf_counter()
            full_graph = load_graph(graph_path)
            if full_graph.mode != _GRAPH_MODE[mode]:
                raise ValueError(
                    f"{graph_path} contains {full_graph.mode}, "
                    f"expected {_GRAPH_MODE[mode]}"
                )
            point_node_ids = np.asarray(
                destination_points.column(node_column).to_numpy(
                    zero_copy_only=False
                ),
                dtype=np.int64,
            )
            point_node_indices = _point_indices(full_graph, point_node_ids)
            reference_cutoff = (
                settings.compare_car_cutoff_s if mode == "car"
                else settings.compare_bike_cutoff_s
            )
            batch_count = _save_reference_batches(
                full_graph,
                point_cells,
                point_node_indices,
                point_x,
                point_y,
                sample,
                mode,
                reference_cutoff,
                settings.compare_batch_size,
                parts_directory,
                checkpoint,
                marker,
                force,
                log_path,
            )
            reference_parts = [
                parts_directory / f"reference_pairs_{batch:04d}.parquet"
                for batch in range(batch_count)
            ]
            reference_origin_parts = [
                parts_directory / f"reference_origins_{batch:04d}.parquet"
                for batch in range(batch_count)
            ]
            _combine_parquet_parts(reference_parts, reference_output)

            edge_columns = [
                "from_cell", "to_cell", "ring", "stray_share",
                _TIME_COLUMN[mode], "distance_m",
            ]
            grid_edges = pq.read_table(edge_path, columns=edge_columns)
            all_pair_parts: list[Path] = []
            all_stats_parts: list[Path] = []
            for variant in _variants(settings):
                variant_graph = build_grid_graph(
                    mode_points.select(["cell_id"]),
                    grid_edges,
                    mode,
                    variant,
                    reference_mass_kg=full_graph.reference_mass_kg,
                    bike_mass_kg=full_graph.bike_mass_kg,
                )
                pair_parts, stats_parts = _save_variant_batches(
                    variant_graph,
                    variant,
                    sample,
                    point_cells,
                    point_x,
                    point_y,
                    reference_parts,
                    reference_origin_parts,
                    mode,
                    reference_cutoff,
                    settings.compare_batch_size,
                    parts_directory,
                    checkpoint,
                    marker,
                    force,
                    log_path,
                )
                all_pair_parts.extend(pair_parts)
                all_stats_parts.extend(stats_parts)
            _combine_parquet_parts(all_pair_parts, pair_output)
            _combine_parquet_parts(all_stats_parts, origin_output)
            checkpoint["complete"] = True
            checkpoint["outputs"] = [
                str(reference_output), str(pair_output), str(origin_output)
            ]
            _write_compare_checkpoint(marker, checkpoint)
            outputs[mode] = str(pair_output)
            timings[f"{mode} total"] = time.perf_counter() - mode_started
            _append_compare_log(
                log_path,
                f"{mode} comparison complete in {timings[f'{mode} total']:.3f} s",
            )
        status = "complete"
    except Exception as exc:
        warning = f"{type(exc).__name__}: {exc}"
        _append_compare_log(log_path, f"ERROR: {warning}")
        raise
    finally:
        lines = [
            "# Gridgraph full-network comparison",
            "",
            f"- State / area: {state} / {area}",
            f"- Status: {status}",
            "- Origins: "
            + ", ".join(
                f"{mode}={sample_counts[mode]}"
                for mode in ("car", "bike")
                if mode in sample_counts
            ),
            f"- Candidates across modes: {candidate_count or 'not loaded'}",
            "- Car reference: the car-local graph only; no trunk layer is included.",
            f"- Cutoffs (car-local / bike): "
            f"{settings.compare_car_cutoff_s} / {settings.compare_bike_cutoff_s} s",
            f"- Warning: {warning or 'none'}",
            "",
            "## Outputs",
            "",
            *(f"- {mode}: `{path}`" for mode, path in outputs.items()),
            *(f"- {mode} sample: `{path}`" for mode, path in sample_paths.items()),
            "",
            "## Stage timings (seconds)",
            "",
            *(f"- {name}: {seconds:.3f}" for name, seconds in timings.items()),
        ]
        summary_path.parent.mkdir(parents=True, exist_ok=True)
        summary_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {
        "status": status,
        "outputs": outputs,
        "samples": sample_paths,
        "log": log_path,
        "summary": summary_path,
        "timings": timings,
    }


def _validate_combined_car_checkpoint(
    root: Path,
    base: Path,
    settings: GridGraphConfig,
    state: int,
    area: str,
    variant: CombinedCarVariant = "own_cell",
) -> None:
    """Require the combined graph to match its current section 8.5 inputs."""
    from mobgrid.graph.csr import csr_from_indexed_edges

    trunk_nodes = base / settings.trunk_nodes_pattern
    grid = base / settings.car_grid_edges_pattern
    links = base / settings.trunk_links_pattern
    connectors_name = (
        settings.trunk_connectors_pattern
        if variant == "own_cell"
        else settings.trunk_connectors_block5_pattern
    )
    connectors = base / connectors_name
    bridges = base / settings.trunk_bridges_pattern
    graph_name, nodes_name, outside_name, before_name, checkpoint_name = (
        (
            settings.combined_car_graph_pattern,
            settings.combined_car_nodes_pattern,
            settings.combined_car_outside_pattern,
            settings.combined_car_before_bridges_outside_pattern,
            settings.combined_car_checkpoint_pattern,
        )
        if variant == "own_cell"
        else (
            settings.combined_car_graph_block5_pattern,
            settings.combined_car_nodes_block5_pattern,
            settings.combined_car_outside_block5_pattern,
            settings.combined_car_before_bridges_outside_block5_pattern,
            settings.combined_car_checkpoint_block5_pattern,
        )
    )
    outputs = (
        base / "graph" / graph_name,
        base / nodes_name,
        base / outside_name,
        base / before_name,
    )
    source_paths = [
        base / settings.points_1000m_pattern,
        trunk_nodes,
        grid,
        links,
        connectors,
        bridges,
        root / "config" / "network.yaml",
        root / "config" / "energy.yaml",
        root / "config" / "pilot.yaml",
    ]
    pilot = load_pilot_config(root / "config" / "pilot.yaml")
    marker = (
        gridgraph._rooted_path(root, pilot.paths["interim"])
        / "network" / str(state) / area / checkpoint_name
    )
    fingerprint = gridgraph.point_fingerprint(
        [
            *source_paths,
            Path(__file__).with_name("trunk.py"),
            Path(inspect.getfile(csr_from_indexed_edges)),
        ],
        (
            f"combined:{state}:{area}"
            if variant == "own_cell"
            else f"combined:{state}:{area}:{variant}"
        ).encode(),
    )
    if not gridgraph.checkpoint_matches(marker, fingerprint, outputs):
        raise ValueError(
            "combined car graph is stale or incomplete; rerun "
            f"`python -m mobgrid.layers.trunk combined --state {state} "
            f"--area {area} --variant {variant} --force`"
        )


def _combined_pair_table(
    *,
    period: str,
    graph_name: str,
    origin_cell: int,
    density_third: str,
    reference: ReferenceSearchResult,
    comparison: ReferenceSearchResult,
    point_cells: npt.NDArray[np.int64],
    point_x: npt.NDArray[np.float64],
    point_y: npt.NDArray[np.float64],
    outside_cells: npt.NDArray[np.int64],
) -> pa.Table:
    """Build one graph's cell-pair times in seconds (section 13)."""
    pair_cells = np.intersect1d(
        np.union1d(reference.cells, comparison.cells), point_cells
    )
    pair_cells = pair_cells[pair_cells != origin_cell]
    reference_times = _align_values(reference.cells, reference.time_s, pair_cells)
    comparison_times = _align_values(comparison.cells, comparison.time_s, pair_cells)
    origin_index = int(np.searchsorted(point_cells, origin_cell))
    destination_indices = np.searchsorted(point_cells, pair_cells)
    if (
        origin_index >= len(point_cells)
        or point_cells[origin_index] != origin_cell
        or np.any(destination_indices >= len(point_cells))
        or not np.array_equal(point_cells[destination_indices], pair_cells)
    ):
        raise ValueError("comparison pair cells are missing representative points")
    straight = np.hypot(
        point_x[destination_indices] - point_x[origin_index],
        point_y[destination_indices] - point_y[origin_index],
    )
    outside_flags = np.isin(
        np.concatenate(([origin_cell], pair_cells)), outside_cells
    )
    return _arrow_from_arrays(_COMBINED_PAIR_SCHEMA, {
        "period": np.repeat(period, len(pair_cells)),
        "graph": np.repeat(graph_name, len(pair_cells)),
        "origin_cell": np.full(len(pair_cells), origin_cell, dtype=np.int64),
        "destination_cell": pair_cells,
        "density_third": np.repeat(density_third, len(pair_cells)),
        "straight_m": straight,
        "reference_time_s": reference_times,
        "comparison_time_s": comparison_times,
        "reference_reached": np.isfinite(reference_times),
        "comparison_reached": np.isfinite(comparison_times),
        "origin_outside_scc": np.full(
            len(pair_cells), outside_flags[0], dtype=np.bool_
        ),
        "destination_outside_scc": outside_flags[1:],
    })


def _combined_reference_table(
    result: ReferenceSearchResult,
    period: str,
    origin_cell: int,
    density_third: str,
    point_cells: npt.NDArray[np.int64],
    point_x: npt.NDArray[np.float64],
    point_y: npt.NDArray[np.float64],
) -> pa.Table:
    """Build full-network cell-pair times in seconds (section 13)."""
    origin_index = int(np.searchsorted(point_cells, origin_cell))
    destination_indices = np.searchsorted(point_cells, result.cells)
    return _arrow_from_arrays(_COMBINED_REFERENCE_SCHEMA, {
        "period": np.repeat(period, len(result.cells)),
        "origin_cell": np.full(len(result.cells), origin_cell, dtype=np.int64),
        "destination_cell": result.cells,
        "density_third": np.repeat(density_third, len(result.cells)),
        "straight_m": np.hypot(
            point_x[destination_indices] - point_x[origin_index],
            point_y[destination_indices] - point_y[origin_index],
        ),
        "reference_time_s": result.time_s,
    })


def _combined_graphs_by_period(
    points: pa.Table,
    point_cells: npt.NDArray[np.int64],
    grid_edges: pa.Table,
    full_graph: CSRGraph,
    combined_graph_base: CSRGraph,
    combined_nodes_path: Path,
    outside_path: Path,
    split_edges_path: Path,
    split_costs_path: Path,
    original_costs_path: Path,
    period_costs_path: Path,
    settings: GridGraphConfig,
    *,
    reference_mass_kg: float,
    bike_mass_kg: float,
) -> tuple[dict[str, tuple[CombinedGraphSearch, ...]], npt.NDArray[np.int64]]:
    """Prepare full, combined and local-grid searches for both periods."""
    destination_points = points.filter(
        pc.equal(points.column("role"), "destination")
    )
    full_point_nodes = np.asarray(
        destination_points.column("node_id").to_numpy(zero_copy_only=False),
        dtype=np.int64,
    )
    full_point_indices = _point_indices(full_graph, full_point_nodes)
    combined_nodes = pq.read_table(
        combined_nodes_path, columns=["index", "kind", "cell_id"]
    )
    cell_nodes = combined_nodes.filter(
        pc.equal(combined_nodes.column("kind"), "cell")
    ).sort_by("cell_id")
    combined_cells = np.asarray(
        cell_nodes.column("cell_id").to_numpy(zero_copy_only=False),
        dtype=np.int64,
    )
    destination_positions = np.searchsorted(combined_cells, point_cells)
    if (
        np.any(destination_positions >= len(combined_cells))
        or not np.array_equal(combined_cells[destination_positions], point_cells)
    ):
        raise ValueError("combined graph omits destination representative cells")
    combined_point_indices = np.asarray(
        cell_nodes.column("index").to_numpy(zero_copy_only=False)[
            destination_positions
        ],
        dtype=np.int32,
    )
    outside_table = pq.read_table(outside_path, columns=["kind", "cell_id"])
    outside_cells = np.sort(np.asarray(
        outside_table.filter(
            pc.and_(
                pc.equal(outside_table.column("kind"), "cell"),
                pc.is_valid(outside_table.column("cell_id")),
            )
        ).column("cell_id").to_numpy(zero_copy_only=False),
        dtype=np.int64,
    ))
    with duckdb.connect() as connection:
        period_times = _load_contracted_period_times(
            connection,
            full_graph,
            split_edges_path,
            split_costs_path,
            original_costs_path,
            period_costs_path,
        )
    period_weight = f"time_{settings.combined_compare_period}_s"
    peak_reference_base = replace(
        full_graph,
        weights={**full_graph.weights, period_weight: period_times},
    )
    graph_rows_by_period: dict[str, tuple[CombinedGraphSearch, ...]] = {}
    for period_name, reference_base, weight_name in (
        ("free_flow", full_graph, "time_ff_s"),
        (
            settings.combined_compare_period,
            peak_reference_base,
            period_weight,
        ),
    ):
        reference_graph = (
            reference_base
            if period_name == "free_flow"
            else _with_time_weight(reference_base, weight_name)
        )
        combined_graph = _with_time_weight(combined_graph_base, weight_name)
        selected_column = (
            "time_ff_s" if period_name == "free_flow" else period_weight
        )
        local_edges = grid_edges
        if selected_column != "time_ff_s":
            time_column_index = local_edges.schema.get_field_index("time_ff_s")
            local_edges = local_edges.set_column(
                time_column_index,
                "time_ff_s",
                local_edges.column(selected_column),
            )
        local_graph = build_grid_graph(
            points.select(["cell_id"]),
            local_edges,
            "car",
            GridVariant(24, "keep_all"),
            reference_mass_kg=reference_mass_kg,
            bike_mass_kg=bike_mass_kg,
        )
        graph_rows_by_period[period_name] = (
            CombinedGraphSearch(
                "full_network",
                reference_graph,
                full_point_indices,
                SearchWorkspace(reference_graph, ()),
            ),
            CombinedGraphSearch(
                "combined_car",
                combined_graph,
                combined_point_indices,
                SearchWorkspace(combined_graph, ()),
            ),
            CombinedGraphSearch(
                "local_grid",
                local_graph,
                _point_indices(local_graph, point_cells),
                SearchWorkspace(local_graph, ()),
            ),
        )
    return graph_rows_by_period, outside_cells


def _save_combined_compare_batches(
    origins: npt.NDArray[np.int64],
    density: list[str],
    point_cells: npt.NDArray[np.int64],
    point_x: npt.NDArray[np.float64],
    point_y: npt.NDArray[np.float64],
    outside_cells: npt.NDArray[np.int64],
    graph_rows_by_period: dict[str, tuple[CombinedGraphSearch, ...]],
    settings: GridGraphConfig,
    parts_directory: Path,
    checkpoint: dict[str, object],
    checkpoint_path: Path,
    force: bool,
    log_path: Path,
) -> tuple[list[Path], list[Path], list[Path]]:
    """Write resumable reference, pair and origin-stat batches (section 13)."""
    batch_size = settings.compare_batch_size
    batch_count = (len(origins) + batch_size - 1) // batch_size
    completed = checkpoint["completed_batches"]
    if not isinstance(completed, list):
        raise ValueError("combined comparison checkpoint has invalid batches")
    reference_parts: list[Path] = []
    pair_parts: list[Path] = []
    stats_parts: list[Path] = []
    for batch in range(batch_count):
        reference_part = parts_directory / f"reference_{batch:04d}.parquet"
        pair_part = parts_directory / f"pairs_{batch:04d}.parquet"
        stats_part = parts_directory / f"stats_{batch:04d}.parquet"
        reference_parts.append(reference_part)
        pair_parts.append(pair_part)
        stats_parts.append(stats_part)
        if (
            not force
            and batch in completed
            and all(path.is_file()
                    for path in (reference_part, pair_part, stats_part))
        ):
            continue
        reference_tables: list[pa.Table] = []
        pair_tables: list[pa.Table] = []
        stats_rows: list[dict[str, object]] = []
        batch_start = batch * batch_size
        batch_stop = min(batch_start + batch_size, len(origins))
        for index in range(batch_start, batch_stop):
            origin_cell = int(origins[index])
            origin_point_index = int(np.searchsorted(point_cells, origin_cell))
            for period_name, graph_rows in graph_rows_by_period.items():
                results: dict[str, ReferenceSearchResult] = {}
                for item in graph_rows:
                    result = search_full_network(
                        item.graph,
                        item.workspace,
                        origin_cell,
                        int(item.point_indices[origin_point_index]),
                        point_cells,
                        item.point_indices,
                        settings.combined_compare_cutoff_s,
                    )
                    results[item.name] = result
                    stats_rows.append({
                        "period": period_name,
                        "graph": item.name,
                        "origin_cell": origin_cell,
                        "density_third": density[index],
                        "search_s": result.search_seconds,
                        "settled_nodes": result.settled_nodes,
                        "graph_nodes": len(item.graph.node_ids),
                        "graph_edges": len(item.graph.indices),
                        "graph_memory_bytes": graph_memory_bytes(item.graph),
                    })
                reference = results["full_network"]
                reference_tables.append(_combined_reference_table(
                    reference,
                    period_name,
                    origin_cell,
                    density[index],
                    point_cells,
                    point_x,
                    point_y,
                ))
                for graph_name in ("combined_car", "local_grid"):
                    pair_tables.append(_combined_pair_table(
                        period=period_name,
                        graph_name=graph_name,
                        origin_cell=origin_cell,
                        density_third=density[index],
                        reference=reference,
                        comparison=results[graph_name],
                        point_cells=point_cells,
                        point_x=point_x,
                        point_y=point_y,
                        outside_cells=outside_cells,
                    ))
        _write_arrow_table(
            pa.concat_tables(reference_tables)
            if reference_tables
            else pa.Table.from_pylist([], schema=_COMBINED_REFERENCE_SCHEMA),
            reference_part,
        )
        _write_arrow_table(
            pa.concat_tables(pair_tables)
            if pair_tables
            else pa.Table.from_pylist([], schema=_COMBINED_PAIR_SCHEMA),
            pair_part,
        )
        _write_arrow_table(
            pa.Table.from_pylist(stats_rows, schema=_COMBINED_ORIGIN_SCHEMA),
            stats_part,
        )
        if batch not in completed:
            completed.append(batch)
        _write_compare_checkpoint(checkpoint_path, checkpoint)
        _append_compare_log(
            log_path, f"Comparison batch {batch + 1}/{batch_count} complete"
        )
    return reference_parts, pair_parts, stats_parts


def _load_cached_reference_batch(
    reference_path: Path,
    origins: npt.NDArray[np.int64],
    period_names: tuple[str, ...],
) -> dict[tuple[str, int], ReferenceSearchResult]:
    """Load stored full-network cell times for one origin batch."""
    references = {
        (period, int(origin)): ReferenceSearchResult(
            np.empty(0, dtype=np.int64),
            np.empty(0, dtype=np.float64),
            0,
            0.0,
        )
        for period in period_names
        for origin in origins
    }
    selected = pa.table({"origin_cell": origins})
    with duckdb.connect() as connection:
        connection.register("_selected_origins", selected)
        try:
            table = connection.execute("""
                SELECT r.period, r.origin_cell, r.destination_cell,
                       r.reference_time_s
                FROM read_parquet(?) r
                INNER JOIN _selected_origins o USING (origin_cell)
                ORDER BY r.period, r.origin_cell, r.destination_cell
            """, [str(reference_path)]).to_arrow_table()
        finally:
            connection.unregister("_selected_origins")
    if not table.num_rows:
        return references
    periods = table.column("period").to_numpy(zero_copy_only=False)
    origin_cells = table.column("origin_cell").to_numpy(zero_copy_only=False)
    boundaries = (
        (periods[1:] != periods[:-1])
        | (origin_cells[1:] != origin_cells[:-1])
    )
    starts = np.concatenate((np.array([0], dtype=np.int64),
                             np.flatnonzero(boundaries) + 1))
    stops = np.concatenate((starts[1:], [table.num_rows]))
    destinations = table.column("destination_cell").to_numpy(
        zero_copy_only=False
    )
    times = table.column("reference_time_s").to_numpy(zero_copy_only=False)
    for start, stop in zip(starts, stops, strict=True):
        key = (str(periods[start]), int(origin_cells[start]))
        if key not in references:
            raise ValueError("stored full-network reference has an unknown period")
        references[key] = ReferenceSearchResult(
            np.asarray(destinations[start:stop], dtype=np.int64),
            np.asarray(times[start:stop], dtype=np.float64),
            0,
            0.0,
        )
    return references


def _save_combined_variant_batches(
    origins: npt.NDArray[np.int64],
    density: list[str],
    point_cells: npt.NDArray[np.int64],
    point_x: npt.NDArray[np.float64],
    point_y: npt.NDArray[np.float64],
    outside_cells: npt.NDArray[np.int64],
    graph_rows_by_period: dict[str, tuple[CombinedGraphSearch, ...]],
    reference_path: Path,
    settings: GridGraphConfig,
    parts_directory: Path,
    checkpoint: dict[str, object],
    checkpoint_path: Path,
    force: bool,
    log_path: Path,
) -> tuple[list[Path], list[Path]]:
    """Search only the selected combined graph against a stored reference."""
    batch_size = settings.compare_batch_size
    batch_count = (len(origins) + batch_size - 1) // batch_size
    completed = checkpoint["completed_batches"]
    if not isinstance(completed, list):
        raise ValueError("combined comparison checkpoint has invalid batches")
    pair_parts: list[Path] = []
    stats_parts: list[Path] = []
    for batch in range(batch_count):
        pair_part = parts_directory / f"pairs_{batch:04d}.parquet"
        stats_part = parts_directory / f"stats_{batch:04d}.parquet"
        pair_parts.append(pair_part)
        stats_parts.append(stats_part)
        if (
            not force
            and batch in completed
            and pair_part.is_file()
            and stats_part.is_file()
        ):
            continue
        batch_start = batch * batch_size
        batch_stop = min(batch_start + batch_size, len(origins))
        batch_origins = origins[batch_start:batch_stop]
        batch_references = _load_cached_reference_batch(
            reference_path,
            batch_origins,
            tuple(graph_rows_by_period),
        )
        pair_tables: list[pa.Table] = []
        stats_rows: list[dict[str, object]] = []
        for index in range(batch_start, batch_stop):
            origin_cell = int(origins[index])
            origin_point_index = int(np.searchsorted(point_cells, origin_cell))
            for period_name, graph_rows in graph_rows_by_period.items():
                combined = [item for item in graph_rows if item.name == "combined_car"]
                if len(combined) != 1:
                    raise ValueError("comparison must have one combined-car graph")
                item = combined[0]
                result = search_full_network(
                    item.graph,
                    item.workspace,
                    origin_cell,
                    int(item.point_indices[origin_point_index]),
                    point_cells,
                    item.point_indices,
                    settings.combined_compare_cutoff_s,
                )
                stats_rows.append({
                    "period": period_name,
                    "graph": item.name,
                    "origin_cell": origin_cell,
                    "density_third": density[index],
                    "search_s": result.search_seconds,
                    "settled_nodes": result.settled_nodes,
                    "graph_nodes": len(item.graph.node_ids),
                    "graph_edges": len(item.graph.indices),
                    "graph_memory_bytes": graph_memory_bytes(item.graph),
                })
                reference = batch_references[(period_name, origin_cell)]
                pair_tables.append(_combined_pair_table(
                    period=period_name,
                    graph_name="combined_car",
                    origin_cell=origin_cell,
                    density_third=density[index],
                    reference=reference,
                    comparison=result,
                    point_cells=point_cells,
                    point_x=point_x,
                    point_y=point_y,
                    outside_cells=outside_cells,
                ))
        _write_arrow_table(
            pa.concat_tables(pair_tables)
            if pair_tables
            else pa.Table.from_pylist([], schema=_COMBINED_PAIR_SCHEMA),
            pair_part,
        )
        _write_arrow_table(
            pa.Table.from_pylist(stats_rows, schema=_COMBINED_ORIGIN_SCHEMA),
            stats_part,
        )
        if batch not in completed:
            completed.append(batch)
        _write_compare_checkpoint(checkpoint_path, checkpoint)
        _append_compare_log(
            log_path,
            f"Combined-only comparison batch {batch + 1}/{batch_count} complete",
        )
    return pair_parts, stats_parts


def run_combined_car_compare(
    state: int,
    area: str,
    *,
    variant: CombinedCarVariant | None = None,
    force: bool = False,
    root: Path = Path("."),
) -> dict[str, object]:
    """Compare car graphs in seconds against the full network (sections 8.5, 13)."""
    root = root.resolve()
    if Path(area).name != area or area in {"", ".", ".."}:
        raise ValueError(f"invalid network area: {area!r}")
    pilot_path = root / "config" / "pilot.yaml"
    network_path = root / "config" / "network.yaml"
    origins_config_path = root / "config" / "origins.yaml"
    energy_config_path = root / "config" / "energy.yaml"
    pilot = load_pilot_config(pilot_path)
    network = load_network_config(network_path)
    origins_config = load_origins_config(origins_config_path)
    energy = load_energy_config(energy_config_path)
    settings = network.gridgraph
    if state not in pilot.years or state not in network.states:
        raise ValueError(f"unsupported network state: {state}")
    variant = variant or settings.trunk_connector_neighbourhood
    if variant not in ("own_cell", "block5", "block5_transit"):
        raise ValueError(f"unsupported combined-car variant: {variant!r}")
    if settings.compare_neighbourhoods[-1] != 24:
        raise ValueError("combined-car comparison requires 24-neighbour grid edges")

    base = (
        gridgraph._rooted_path(root, pilot.paths["base"])
        / "network" / str(state) / area
    )
    points_path = base / settings.points_1000m_pattern
    grid_edges_path = base / settings.car_grid_edges_pattern
    period_costs_path = (
        base / settings.car_grid_period_files[settings.combined_compare_period]
    )
    split_edges_path = base / "_split" / "edges.parquet"
    split_costs_path = base / "_split" / "edge_costs.parquet"
    original_costs_path = base / "edge_costs.parquet"
    full_graph_path = base / "graph" / "car.npz"
    if variant == "own_cell":
        graph_name = settings.combined_car_graph_pattern
        nodes_name = settings.combined_car_nodes_pattern
        outside_name = settings.combined_car_outside_pattern
        compare_output_name = settings.combined_compare_output_pattern
        origin_stats_name = settings.combined_compare_origin_stats_pattern
        compare_marker_name = settings.combined_compare_checkpoint_pattern
        parts_name = settings.combined_compare_parts_directory
    elif variant == "block5":
        graph_name = settings.combined_car_graph_block5_pattern
        nodes_name = settings.combined_car_nodes_block5_pattern
        outside_name = settings.combined_car_outside_block5_pattern
        compare_output_name = settings.combined_compare_output_block5_pattern
        origin_stats_name = settings.combined_compare_origin_stats_block5_pattern
        compare_marker_name = settings.combined_compare_checkpoint_block5_pattern
        parts_name = settings.combined_compare_parts_block5_directory
    else:
        graph_name = settings.combined_car_graph_block5_transit_pattern
        nodes_name = settings.combined_car_nodes_block5_transit_pattern
        outside_name = settings.combined_car_outside_block5_transit_pattern
        compare_output_name = (
            settings.combined_compare_output_block5_transit_pattern
        )
        origin_stats_name = (
            settings.combined_compare_origin_stats_block5_transit_pattern
        )
        compare_marker_name = (
            settings.combined_compare_checkpoint_block5_transit_pattern
        )
        parts_name = (
            settings.combined_compare_parts_block5_transit_directory
        )
    combined_graph_path = base / "graph" / graph_name
    combined_nodes_path = base / nodes_name
    outside_path = base / outside_name
    population_path = (
        gridgraph._rooted_path(root, origins_config.report.output_directory)
        / origins_config.downscale.output_1km_pattern.format(year=state)
    )
    boundary_path = gridgraph._rooted_path(
        root, settings.car_grid_gironde_boundary_path
    )
    interim = gridgraph._rooted_path(root, settings.compare_interim_directory)
    sample_path = interim / settings.compare_sample_pattern.format(
        state=state, area=area
    )
    output_path = interim / compare_output_name
    reference_path = interim / settings.combined_compare_reference_pattern
    origin_path = interim / origin_stats_name
    marker = interim / compare_marker_name
    own_pair_path = interim / settings.combined_compare_output_pattern
    own_origin_path = interim / settings.combined_compare_origin_stats_pattern
    own_marker = interim / settings.combined_compare_checkpoint_pattern
    required_inputs = [
        pilot_path,
        network_path,
        origins_config_path,
        energy_config_path,
        points_path,
        grid_edges_path,
        period_costs_path,
        split_edges_path,
        split_costs_path,
        base / "edges.parquet",
        original_costs_path,
        full_graph_path,
        combined_graph_path,
        combined_nodes_path,
        outside_path,
        population_path,
        boundary_path,
    ]
    if variant in ("block5", "block5_transit"):
        baseline_marker = own_marker
        baseline_pair_path = own_pair_path
        baseline_origin_path = own_origin_path
        baseline_name = "own_cell"
        if variant == "block5_transit":
            baseline_marker = (
                interim / settings.combined_compare_checkpoint_block5_pattern
            )
            baseline_pair_path = (
                interim / settings.combined_compare_output_block5_pattern
            )
            baseline_origin_path = (
                interim / settings.combined_compare_origin_stats_block5_pattern
            )
            baseline_name = "block5"
        if not baseline_marker.is_file():
            raise FileNotFoundError(
                f"{variant} comparison requires a completed {baseline_name} "
                f"comparison checkpoint: {baseline_marker}"
            )
        baseline_checkpoint = json.loads(
            baseline_marker.read_text(encoding="utf-8")
        )
        if (
            baseline_checkpoint.get("complete") is not True
            or baseline_checkpoint.get("state") != state
            or baseline_checkpoint.get("area") != area
        ):
            raise ValueError(
                f"{variant} comparison requires a matching {baseline_name} "
                f"comparison: {baseline_marker}"
            )
        required_inputs.extend(
            (reference_path, baseline_pair_path, baseline_origin_path)
        )
        if variant == "block5_transit":
            required_inputs.append(sample_path)
    missing = [path for path in required_inputs if not path.is_file()]
    if missing:
        raise FileNotFoundError(
            "combined-car comparison inputs are missing: "
            + ", ".join(str(path) for path in missing)
        )
    _validate_edge_checkpoint(root, pilot, settings, state, area, "car")
    _validate_combined_car_checkpoint(root, base, settings, state, area, variant)
    gridgraph.check_graph_freshness(
        [full_graph_path],
        [
            points_path,
            split_edges_path,
            split_costs_path,
            base / "edges.parquet",
            original_costs_path,
        ],
    )

    fingerprint = gridgraph.point_fingerprint(
        [
            *required_inputs,
            root / "config" / "network.yaml",
            Path(__file__),
            Path(inspect.getfile(search)),
            Path(inspect.getfile(CSRGraph)),
        ],
        (
            f"combined-car-compare-v1:{state}:{area}:"
            f"{settings.model_dump_json()}"
            + ("" if variant == "own_cell" else f":{variant}")
        ).encode(),
    )
    log_directory = gridgraph._rooted_path(
        root, settings.compare_log_directory
    )
    run_date = date.today().isoformat()
    suffix = "" if variant == "own_cell" else f"_{variant}"
    log_path = log_directory / f"{run_date}_combined_car_compare{suffix}.log"
    summary_path = log_directory / (
        f"{run_date}_combined_car_compare{suffix}_summary.md"
    )
    outputs = (reference_path, output_path, origin_path)
    if (
        not force
        and gridgraph.checkpoint_matches(marker, fingerprint, outputs)
    ):
        _append_compare_log(log_path, "Combined car comparison checkpoint matched")
        return {
            "status": "skipped",
            "outputs": outputs,
            "sample": sample_path,
            "log": log_path,
            "summary": summary_path,
            "timings": {},
        }

    started = time.perf_counter()
    status = "failed"
    sample_count = 0
    warning = ""
    timings: dict[str, float] = {}
    _append_compare_log(
        log_path,
        f"Started combined car comparison ({variant}) "
        f"state={state} area={area} force={force}",
    )
    try:
        points = pq.read_table(
            points_path,
            columns=["cell_id", "node_id", "x", "y", "role", "residents"],
        ).sort_by("cell_id")
        points = points.filter(points.column("node_id").is_valid())
        destination_points = points.filter(
            pc.equal(points.column("role"), "destination")
        )
        point_cells = np.asarray(
            destination_points.column("cell_id").to_numpy(zero_copy_only=False),
            dtype=np.int64,
        )
        point_x = np.asarray(
            destination_points.column("x").to_numpy(zero_copy_only=False),
            dtype=np.float64,
        )
        point_y = np.asarray(
            destination_points.column("y").to_numpy(zero_copy_only=False),
            dtype=np.float64,
        )
        if (
            points.column("cell_id").null_count
            or len(np.unique(point_cells)) != len(point_cells)
            or np.any(~np.isfinite(point_x))
            or np.any(~np.isfinite(point_y))
        ):
            raise ValueError("representative points have invalid cells or coordinates")
        candidates = _density_candidates(
            points_path, population_path, boundary_path,
            settings.car_grid_resolution_m,
            "node_id",
        )
        if variant == "block5_transit":
            if not sample_path.is_file():
                raise FileNotFoundError(
                    "block5_transit comparison requires the stored block5 "
                    f"origin sample: {sample_path}"
                )
            sample = pq.read_table(sample_path)
            sample_cells = np.asarray(
                sample.column("cell_id").to_numpy(zero_copy_only=False),
                dtype=np.int64,
            )
            candidate_cells = np.asarray(
                candidates.column("cell_id").to_numpy(zero_copy_only=False),
                dtype=np.int64,
            )
            if (
                sample.column("cell_id").null_count
                or len(np.unique(sample_cells)) != len(sample_cells)
                or not np.all(np.isin(sample_cells, candidate_cells))
            ):
                raise ValueError(
                    "stored block5 origin sample is not a valid destination sample"
                )
        else:
            sample = sample_origin_cells(
                candidates,
                sample_per_third=settings.compare_sample_per_tertile,
                seed=settings.compare_seed,
            )
        sample_count = len(sample)
        if variant != "block5_transit":
            _write_arrow_table(sample, sample_path)
        density = sample.column("density_third").to_pylist()
        origins = np.asarray(
            sample.column("cell_id").to_numpy(zero_copy_only=False),
            dtype=np.int64,
        )

        full_graph = load_graph(full_graph_path)
        combined_graph_base = load_graph(combined_graph_path)
        if full_graph.mode != "car" or combined_graph_base.mode != "combined_car":
            raise ValueError("comparison graph files contain unexpected graph modes")
        grid_columns = [
            "from_cell", "to_cell", "ring", "stray_share", "time_ff_s",
            f"time_{settings.combined_compare_period}_s", "distance_m",
        ]
        grid_edges = pq.read_table(grid_edges_path, columns=grid_columns)
        graph_rows_by_period, outside_cells = _combined_graphs_by_period(
            points,
            point_cells,
            grid_edges,
            full_graph,
            combined_graph_base,
            combined_nodes_path,
            outside_path,
            split_edges_path,
            split_costs_path,
            original_costs_path,
            period_costs_path,
            settings,
            reference_mass_kg=energy.reference_mass_kg,
            bike_mass_kg=energy.bike.bike_mass_kg,
        )
        parts_directory = interim / parts_name / f"{state}_{area}_{fingerprint[:16]}"
        parts_directory.mkdir(parents=True, exist_ok=True)
        checkpoint: dict[str, object] = {
            "state": state,
            "area": area,
            "fingerprint": fingerprint,
            "complete": False,
            "completed_batches": [],
        }
        if marker.is_file() and not force:
            previous = json.loads(marker.read_text(encoding="utf-8"))
            if previous.get("fingerprint") == fingerprint:
                checkpoint.update(previous)
                checkpoint["complete"] = False
        if variant == "own_cell":
            reference_parts, pair_parts, stats_parts = (
                _save_combined_compare_batches(
                    origins,
                    density,
                    point_cells,
                    point_x,
                    point_y,
                    outside_cells,
                    graph_rows_by_period,
                    settings,
                    parts_directory,
                    checkpoint,
                    marker,
                    force,
                    log_path,
                )
            )
            _combine_parquet_parts(reference_parts, reference_path)
            _combine_parquet_parts(pair_parts, output_path)
            _combine_parquet_parts(stats_parts, origin_path)
        else:
            baseline_origin_path = (
                own_origin_path
                if variant == "block5"
                else interim / settings.combined_compare_origin_stats_block5_pattern
            )
            with duckdb.connect() as connection:
                cached_stats = connection.execute("""
                    SELECT * FROM read_parquet(?)
                    WHERE graph IN ('full_network', 'local_grid')
                """, [str(baseline_origin_path)]).to_arrow_table()
            expected_cached_rows = len(origins) * len(graph_rows_by_period) * 2
            cached_origins = np.unique(
                np.asarray(
                    cached_stats.column("origin_cell").to_numpy(
                        zero_copy_only=False
                    ),
                    dtype=np.int64,
                )
            )
            if (
                cached_stats.num_rows != expected_cached_rows
                or not np.array_equal(cached_origins, np.sort(origins))
            ):
                raise ValueError(
                    f"{baseline_name} comparison lacks complete "
                    "reference/local-grid search statistics"
                )
            pair_parts, stats_parts = _save_combined_variant_batches(
                origins,
                density,
                point_cells,
                point_x,
                point_y,
                outside_cells,
                graph_rows_by_period,
                reference_path,
                settings,
                parts_directory,
                checkpoint,
                marker,
                force,
                log_path,
            )
            _combine_parquet_parts(pair_parts, output_path)
            combined_stats = pa.concat_tables(
                [pq.read_table(path) for path in stats_parts]
            )
            pq.write_table(
                pa.concat_tables([cached_stats, combined_stats]),
                origin_path,
                compression="zstd",
            )
        checkpoint["complete"] = True
        checkpoint["outputs"] = [str(path) for path in outputs]
        _write_compare_checkpoint(marker, checkpoint)
        status = "complete"
        timings["total"] = time.perf_counter() - started
        _append_compare_log(
            log_path, f"Combined car comparison complete in {timings['total']:.3f} s"
        )
    except Exception as exc:
        warning = f"{type(exc).__name__}: {exc}"
        _append_compare_log(log_path, f"ERROR: {warning}")
        raise
    finally:
        summary_path.parent.mkdir(parents=True, exist_ok=True)
        summary_path.write_text(
            f"# Combined car comparison ({variant})\n\n"
            f"- State / area: {state} / {area}\n"
            f"- Status: {status}\n"
            f"- Variant: {variant}\n"
            f"- Origins: {sample_count or 'not selected'}\n"
            f"- Cutoff: {settings.combined_compare_cutoff_s:g} s\n"
            "- Reference: exact full car graph including motorways.\n"
            f"- Warning: {warning or 'none'}\n"
            f"- Outputs: {', '.join(str(path) for path in outputs)}\n"
            f"- Log: {log_path}\n\n"
            "## Stage timings (seconds)\n\n"
            + "\n".join(
                f"- {name}: {seconds:.3f}" for name, seconds in timings.items()
            )
            + "\n",
            encoding="utf-8",
        )
    return {
        "status": status,
        "outputs": outputs,
        "sample": sample_path,
        "log": log_path,
        "summary": summary_path,
        "timings": timings,
    }


def _band_sql(settings: GridGraphConfig) -> str:
    edges = settings.compare_distance_band_edges_km
    bands = [
        f"('{lower:g}-{upper:g} km', {lower * 1000}, {upper * 1000})"
        for lower, upper in zip(edges[:-1], edges[1:], strict=True)
    ]
    bands.append("('all', 0, NULL)")
    return ", ".join(bands)


def _report_metrics(
    pair_path: Path,
    settings: GridGraphConfig,
    *,
    by_density: bool = False,
) -> list[tuple[object, ...]]:
    tolerance_columns = []
    for tolerance in settings.compare_error_tolerances_min:
        seconds = tolerance * 60
        tolerance_columns.append(
            "count(*) FILTER (WHERE p.common AND "
            f"abs(p.grid_time_s - p.reference_time_s) <= {seconds}) * 1.0 "
            "/ NULLIF(count(*) FILTER (WHERE common), 0)"
        )
    tolerances_sql = ",\n".join(
        f"       {expression} AS within_{index}"
        for index, expression in enumerate(tolerance_columns)
    )
    select_density = ", p.density_third" if by_density else ""
    group_density = ", p.density_third" if by_density else ""
    band_cte = (
        "SELECT * FROM (VALUES " + _band_sql(settings)
        + ") AS b(band, lower_m, upper_m)"
    )
    query = f"""
        WITH pairs AS MATERIALIZED (
            SELECT *,
                   isfinite(grid_time_s) AND isfinite(reference_time_s) AS common
            FROM read_parquet(?)
        ),
        factors AS (
            SELECT variant,
                   avg(grid_time_s / reference_time_s) FILTER (
                       WHERE isfinite(grid_time_s)
                         AND isfinite(reference_time_s)
                         AND reference_time_s > 0
                   ) AS factor
            FROM pairs
            GROUP BY variant
        ),
        bands AS ({band_cte})
        SELECT p.variant{select_density}, b.band,
               count(*) FILTER (
                   WHERE isfinite(p.reference_time_s)
               ) AS reference_pairs,
               count(*) FILTER (
                   WHERE isfinite(p.grid_time_s)
               ) AS grid_reached_pairs,
               count(*) FILTER (WHERE p.common) AS common_pairs,
               avg(p.grid_time_s / p.reference_time_s - 1) FILTER (
                   WHERE p.common AND p.reference_time_s > 0
               ) AS bias,
               quantile_cont(
                   abs(p.grid_time_s / p.reference_time_s - 1), 0.5
               ) FILTER (
                   WHERE p.common AND p.reference_time_s > 0
               ) AS median_abs_relative_error,
               quantile_cont(
                   abs(p.grid_time_s - p.reference_time_s) / 60, 0.5
               ) FILTER (WHERE p.common) AS median_abs_error_min,
{tolerances_sql},
               count(*) FILTER (
                   WHERE isfinite(p.reference_time_s)
                     AND NOT isfinite(p.grid_time_s)
               ) * 1.0 / NULLIF(count(*) FILTER (
                   WHERE isfinite(p.reference_time_s)
               ), 0) AS reference_missed_share,
               count(*) FILTER (
                   WHERE isfinite(p.grid_time_s)
                     AND NOT isfinite(p.reference_time_s)
               ) * 1.0 / NULLIF(count(*) FILTER (
                   WHERE isfinite(p.grid_time_s)
               ), 0) AS grid_extra_share,
               f.factor AS calibration_factor,
               quantile_cont(
                   abs((p.grid_time_s / p.reference_time_s) / NULLIF(f.factor, 0) - 1),
                   0.5
               ) FILTER (
                   WHERE p.common AND p.reference_time_s > 0
                     AND NULLIF(f.factor, 0) IS NOT NULL
               ) AS calibrated_median_abs_relative_error
        FROM pairs p
        CROSS JOIN bands b
        LEFT JOIN factors f USING (variant)
        WHERE (b.band = 'all' OR (
                   p.straight_m >= b.lower_m
                   AND p.straight_m < b.upper_m
               ))
          {"AND p.variant = 'n16_keep_all'" if by_density else ""}
          {"AND b.band = 'all'" if by_density else ""}
        GROUP BY p.variant{group_density}, b.band, b.lower_m, f.factor
        ORDER BY p.variant{group_density}, b.lower_m NULLS FIRST, b.band
    """
    with duckdb.connect() as connection:
        return connection.execute(query, [str(pair_path)]).fetchall()


def _report_runtime(origin_path: Path) -> list[tuple[object, ...]]:
    with duckdb.connect() as connection:
        return connection.execute("""
            SELECT variant,
                   count(DISTINCT origin_cell) AS origins,
                   avg(reference_search_s) AS reference_search_s,
                   avg(grid_search_s) AS grid_search_s,
                   avg(reference_settled_nodes) AS reference_settled_nodes,
                   avg(grid_settled_nodes) AS grid_settled_nodes,
                   first(grid_graph_edges) AS grid_graph_edges,
                   first(grid_graph_memory_bytes) AS grid_graph_memory_bytes
            FROM read_parquet(?)
            GROUP BY variant
            ORDER BY variant
        """, [str(origin_path)]).fetchall()


def _format_metric(value: object, *, percent: bool = False) -> str:
    if value is None:
        return "n/a"
    number = float(value)
    if not np.isfinite(number):
        return "n/a"
    return f"{number * 100:.2f}%" if percent else f"{number:.3f}"


def _combined_distance_bands(
    settings: GridGraphConfig,
) -> tuple[tuple[str, float, float | None], ...]:
    edges = settings.combined_compare_distance_band_edges_km
    bands = [
        (f"{lower:g}-{upper:g} km", lower, upper)
        for lower, upper in zip(edges[:-1], edges[1:], strict=True)
    ]
    bands.extend(((f"{edges[-1]:g}+ km", edges[-1], None), ("all", 0.0, None)))
    return tuple(bands)


def _combined_metric_rows(
    pair_path: Path,
    settings: GridGraphConfig,
    *,
    by_density: bool = False,
) -> list[tuple[str, str, str | None, str, PairMetrics]]:
    """Compute section 13 routing metrics by period, graph, band and density."""
    density_column = ", density_third" if by_density else ""
    density_order = ", density_third" if by_density else ""
    graph_filter = "WHERE graph = 'combined_car'" if by_density else ""
    query = f"""
        SELECT period, graph{density_column}, straight_m,
               reference_time_s, comparison_time_s
        FROM read_parquet(?)
        {graph_filter}
        ORDER BY period, graph{density_order}, origin_cell, destination_cell
    """
    rows: list[tuple[str, str, str | None, str, PairMetrics]] = []
    current_key: tuple[str, str, str | None] | None = None
    distances: list[npt.NDArray[np.float64]] = []
    reference_times: list[npt.NDArray[np.float64]] = []
    comparison_times: list[npt.NDArray[np.float64]] = []

    def append_metrics() -> None:
        if current_key is None:
            return
        distance_array = np.concatenate(distances)
        reference_array = np.concatenate(reference_times)
        comparison_array = np.concatenate(comparison_times)
        for band, lower, upper in _combined_distance_bands(settings):
            mask = (
                np.ones(len(distance_array), dtype=np.bool_)
                if band == "all"
                else distance_band_mask(distance_array, lower, upper)
            )
            metrics = pair_metrics(
                reference_array[mask],
                comparison_array[mask],
                time_tolerances_min=settings.compare_error_tolerances_min,
            )
            rows.append((*current_key, band, metrics))

    with duckdb.connect() as connection:
        reader = connection.execute(
            query, [str(pair_path)]
        ).to_arrow_reader(batch_size=65536)
        for batch in reader:
            period_values = batch.column("period").to_numpy(
                zero_copy_only=False
            )
            graph_values = batch.column("graph").to_numpy(
                zero_copy_only=False
            )
            density_values = (
                batch.column("density_third").to_numpy(zero_copy_only=False)
                if by_density
                else None
            )
            distance_values = batch.column("straight_m").to_numpy(
                zero_copy_only=False
            )
            reference_values = batch.column("reference_time_s").to_numpy(
                zero_copy_only=False
            )
            comparison_values = batch.column("comparison_time_s").to_numpy(
                zero_copy_only=False
            )
            boundaries = (
                (period_values[1:] != period_values[:-1])
                | (graph_values[1:] != graph_values[:-1])
            )
            if density_values is not None:
                boundaries |= density_values[1:] != density_values[:-1]
            starts = np.concatenate((
                np.array([0], dtype=np.int64),
                np.flatnonzero(boundaries) + 1,
            ))
            stops = np.concatenate((starts[1:], [len(batch)]))
            for start, stop in zip(starts, stops, strict=True):
                key = (
                    str(period_values[start]),
                    str(graph_values[start]),
                    str(density_values[start]) if density_values is not None else None,
                )
                if current_key is not None and key != current_key:
                    append_metrics()
                    distances.clear()
                    reference_times.clear()
                    comparison_times.clear()
                current_key = key
                distances.append(distance_values[start:stop])
                reference_times.append(reference_values[start:stop])
                comparison_times.append(comparison_values[start:stop])
    append_metrics()
    return rows


def _combined_runtime_rows(origin_path: Path) -> list[tuple[object, ...]]:
    with duckdb.connect() as connection:
        return connection.execute("""
            SELECT period, graph, count(DISTINCT origin_cell) AS origins,
                   avg(search_s) AS mean_search_s,
                   avg(settled_nodes) AS mean_settled_nodes,
                   first(graph_nodes) AS graph_nodes,
                   first(graph_edges) AS graph_edges,
                   first(graph_memory_bytes) AS graph_memory_bytes
            FROM read_parquet(?)
            GROUP BY period, graph
            ORDER BY period, graph
        """, [str(origin_path)]).fetchall()


def _combined_worst_pairs(pair_path: Path) -> list[tuple[object, ...]]:
    with duckdb.connect() as connection:
        return connection.execute("""
            SELECT origin_cell, destination_cell, reference_time_s,
                   comparison_time_s, straight_m, origin_outside_scc,
                   destination_outside_scc
            FROM read_parquet(?)
            WHERE period = 'free_flow'
              AND graph = 'combined_car'
              AND reference_reached
              AND comparison_reached
              AND isfinite(reference_time_s)
              AND isfinite(comparison_time_s)
            ORDER BY abs(comparison_time_s - reference_time_s) DESC,
                     origin_cell, destination_cell
            LIMIT 20
        """, [str(pair_path)]).fetchall()


def _format_seconds_as_minutes(value: object) -> str:
    if value is None or not np.isfinite(float(value)):
        return "n/a"
    return f"{float(value) / 60:.2f}"


def _combined_graph_size_rows(
    root: Path,
    settings: GridGraphConfig,
    state: int,
    area: str,
) -> list[tuple[object, ...]]:
    """Return connector counts and combined-graph sizes for all variants."""
    pilot = load_pilot_config(root / "config" / "pilot.yaml")
    base = (
        gridgraph._rooted_path(root, pilot.paths["base"])
        / "network" / str(state) / area
    )
    rows = []
    for variant, connector_name, graph_name in (
        (
            "own_cell",
            settings.trunk_connectors_pattern,
            settings.combined_car_graph_pattern,
        ),
        (
            "block5",
            settings.trunk_connectors_block5_pattern,
            settings.combined_car_graph_block5_pattern,
        ),
        (
            "block5_transit",
            settings.trunk_connectors_block5_transit_pattern,
            settings.combined_car_graph_block5_transit_pattern,
        ),
    ):
        connector_path = base / connector_name
        graph_path = base / "graph" / graph_name
        missing = [
            path for path in (connector_path, graph_path) if not path.is_file()
        ]
        if missing:
            raise FileNotFoundError(
                f"{variant} graph-size input is missing: {missing[0]}"
            )
        graph = load_graph(graph_path)
        rows.append((
            variant,
            pq.ParquetFile(connector_path).metadata.num_rows,
            len(graph.node_ids),
            len(graph.indices),
            graph_memory_bytes(graph),
        ))
    return rows


def _transit_point_counts(
    points_path: Path, boundary_path: Path, resolution_m: int
) -> dict[tuple[str, str], int]:
    """Count car-only, bike-only and shared transit cells by Gironde/halo."""
    with duckdb.connect() as connection:
        connection.execute("LOAD spatial")
        connection.execute(f"""
            CREATE TEMP TABLE _transit_count_boundary AS
            SELECT ST_Union_Agg(ST_GeomFromWKB(geometry_wkb)) AS geom
            FROM read_parquet('{gridgraph._sql_path(boundary_path)}')
        """)
        boundary_count = connection.execute("""
            SELECT count(*) FROM _transit_count_boundary
            WHERE geom IS NOT NULL AND NOT ST_IsEmpty(geom)
        """).fetchone()
        if boundary_count is None or boundary_count[0] != 1:
            raise ValueError(
                f"Gironde boundary file has no usable geometry: {boundary_path}"
            )
        rows = connection.execute(f"""
            WITH classified AS (
                SELECT CASE WHEN ST_Covers(
                           b.geom,
                           ST_Point(
                               ((p.cell_id % {_CELL_ID_BASE}) + 0.5)
                                   * {resolution_m},
                               ((p.cell_id // {_CELL_ID_BASE}) + 0.5)
                                   * {resolution_m}
                           )
                       ) THEN 'Gironde' ELSE 'halo' END AS scope,
                       CASE
                           WHEN p.node_id IS NOT NULL
                            AND p.bike_node_id IS NOT NULL THEN 'both'
                           WHEN p.node_id IS NOT NULL THEN 'car-only'
                           WHEN p.bike_node_id IS NOT NULL THEN 'bike-only'
                           ELSE NULL
                       END AS mode
                FROM read_parquet('{gridgraph._sql_path(points_path)}') p
                CROSS JOIN _transit_count_boundary b
                WHERE p.role = 'transit'
            )
            SELECT scope, mode, count(*)
            FROM classified
            WHERE mode IS NOT NULL
            GROUP BY scope, mode
        """).fetchall()
    return {(str(scope), str(mode)): int(count) for scope, mode, count in rows}


def _slow_combined_pair_count(path: Path) -> int:
    """Count reached free-flow pairs over 600 seconds slower than reference."""
    with duckdb.connect() as connection:
        result = connection.execute("""
            SELECT count(*)
            FROM read_parquet(?)
            WHERE period = 'free_flow'
              AND graph = 'combined_car'
              AND reference_reached
              AND comparison_reached
              AND comparison_time_s - reference_time_s > 600
        """, [str(path)]).fetchone()
    if result is None:
        raise ValueError(f"no slow-pair count returned for {path}")
    return int(result[0])


def _previous_grid_graph_sizes(report_path: Path) -> dict[str, tuple[int, float]]:
    """Read the pre-transit n24_keep_all sizes from the stored grid report."""
    if not report_path.is_file():
        raise FileNotFoundError(
            f"pre-transit grid comparison report is missing: {report_path}"
        )
    text = report_path.read_text(encoding="utf-8")
    result: dict[str, tuple[int, float]] = {}
    for mode, heading in (
        ("car", "### Car runtime, graph size and overall error"),
        ("bike", "### Bike runtime, graph size and overall error"),
    ):
        try:
            section = text.split(heading, 1)[1].split("\n### ", 1)[0]
            row = next(
                line for line in section.splitlines()
                if line.startswith("| n24_keep_all |")
            )
            fields = [field.strip() for field in row.strip("|").split("|")]
            result[mode] = (int(fields[6]), float(fields[7]))
        except (IndexError, StopIteration, ValueError) as exc:
            raise ValueError(
                f"cannot read the pre-transit {mode} graph size from "
                f"{report_path}"
            ) from exc
    return result


def _current_grid_graph_sizes(
    interim: Path, settings: GridGraphConfig
) -> dict[str, tuple[int, float]]:
    """Read current 24-neighbour keep-all graph sizes from comparison stats."""
    result = {}
    for mode in ("car", "bike"):
        path = interim / settings.compare_origin_stats_pattern.format(mode=mode)
        with duckdb.connect() as connection:
            rows = connection.execute("""
                SELECT DISTINCT grid_graph_edges, grid_graph_memory_bytes
                FROM read_parquet(?)
                WHERE variant = 'n24_keep_all'
            """, [str(path)]).fetchall()
        if len(rows) != 1:
            raise ValueError(
                f"expected one current n24_keep_all size for {mode}, found "
                f"{len(rows)} in {path}"
            )
        result[mode] = (int(rows[0][0]), int(rows[0][1]) / (1024 * 1024))
    return result


def run_combined_car_compare_report(root: Path = Path(".")) -> Path:
    """Write section 13 routing metrics from completed comparison outputs."""
    root = root.resolve()
    settings = load_network_config(root / "config" / "network.yaml").gridgraph
    interim = gridgraph._rooted_path(root, settings.compare_interim_directory)
    variants = (
        (
            "own_cell",
            settings.combined_compare_checkpoint_pattern,
            settings.combined_compare_output_pattern,
            settings.combined_compare_origin_stats_pattern,
        ),
        (
            "block5",
            settings.combined_compare_checkpoint_block5_pattern,
            settings.combined_compare_output_block5_pattern,
            settings.combined_compare_origin_stats_block5_pattern,
        ),
        (
            "block5_transit",
            settings.combined_compare_checkpoint_block5_transit_pattern,
            settings.combined_compare_output_block5_transit_pattern,
            settings.combined_compare_origin_stats_block5_transit_pattern,
        ),
    )
    checkpoints: dict[str, dict[str, object]] = {}
    pair_paths: dict[str, Path] = {}
    origin_paths: dict[str, Path] = {}
    for variant, marker_name, output_name, stats_name in variants:
        marker = interim / marker_name
        if not marker.is_file():
            raise FileNotFoundError(
                f"{variant} comparison checkpoint is missing: {marker}"
            )
        checkpoint = json.loads(marker.read_text(encoding="utf-8"))
        if checkpoint.get("complete") is not True:
            raise ValueError(f"{variant} comparison is incomplete: {marker}")
        checkpoints[variant] = checkpoint
        pair_paths[variant] = interim / output_name
        origin_paths[variant] = interim / stats_name
    reference_path = interim / settings.combined_compare_reference_pattern
    missing = [
        path for path in (
            *pair_paths.values(), reference_path, *origin_paths.values(),
        )
        if not path.is_file()
    ]
    if missing:
        raise FileNotFoundError(
            "combined comparison outputs are missing: "
            + ", ".join(str(path) for path in missing)
        )
    state_areas = {
        (checkpoint.get("state"), checkpoint.get("area"))
        for checkpoint in checkpoints.values()
    }
    if len(state_areas) != 1:
        raise ValueError("combined comparison variants use different inputs")
    state, area = next(iter(state_areas))
    metric_rows: list[tuple[object, ...]] = []
    density_rows: list[tuple[object, ...]] = []
    runtime_rows: list[tuple[object, ...]] = []
    for variant, pair_path in pair_paths.items():
        for row in _combined_metric_rows(pair_path, settings):
            if row[1] == "combined_car":
                metric_rows.append((variant, *row))
            elif variant == "own_cell" and row[1] == "local_grid":
                metric_rows.append(("control", *row))
        density_rows.extend(
            (variant, *row)
            for row in _combined_metric_rows(
                pair_path, settings, by_density=True
            )
        )
    for variant, origin_path in origin_paths.items():
        for row in _combined_runtime_rows(origin_path):
            graph = row[1]
            if graph == "combined_car":
                runtime_rows.append((variant, *row))
            elif variant == "own_cell" and graph == "local_grid":
                runtime_rows.append(("control", *row))
            elif variant == "own_cell" and graph == "full_network":
                runtime_rows.append(("reference", *row))
    graph_size_rows = _combined_graph_size_rows(
        root, settings, int(state), str(area)
    )
    pilot = load_pilot_config(root / "config" / "pilot.yaml")
    network_base = (
        gridgraph._rooted_path(root, pilot.paths["base"])
        / "network" / str(state) / str(area)
    )
    transit_counts = _transit_point_counts(
        network_base / settings.points_1000m_pattern,
        gridgraph._rooted_path(root, settings.car_grid_gironde_boundary_path),
        settings.car_grid_resolution_m,
    )
    previous_grid_sizes = _previous_grid_graph_sizes(
        gridgraph._rooted_path(root, settings.compare_report_path)
    )
    current_grid_sizes = _current_grid_graph_sizes(interim, settings)
    slow_pair_counts = {
        variant: _slow_combined_pair_count(pair_paths[variant])
        for variant in ("block5", "block5_transit")
    }
    worst_rows = [
        (variant, _combined_worst_pairs(pair_path))
        for variant, pair_path in pair_paths.items()
    ]
    tolerances = settings.compare_error_tolerances_min
    lines = [
        "# Trunk connector variants against the full network",
        "",
        f"- State / area: {state} / {area}",
        f"- Origins: {settings.compare_sample_per_tertile} per residents tertile "
        f"(seed {settings.compare_seed}), using the G9d population sample.",
        f"- Cutoff: {settings.combined_compare_cutoff_s / 60:g} minutes.",
        "- Reference: exact heap searches on the full `car.npz` graph, including "
        "motorways, between the same 1 km representative points.",
        "- `block5` and `block5_transit` reuse the stored full-network reference "
        "and local-grid control; only combined-car searches are rerun.",
        f"- Peak period: `{settings.combined_compare_period}`; each graph "
        "minimises its period-specific edge times.",
        "- Distances are straight-line between cell representative points. "
        "Each graph's pair denominator is the union of its reached pairs and "
        "the full-reference reached pairs.",
        "- Bias and relative error use commonly reached pairs with positive "
        "reference time. Search times are measured per origin.",
        "",
        "## Pair metrics by graph, period and distance band",
        "",
        "| Variant | Graph | Period | Band | Reference pairs | Graph reached | "
        "Bias | Median abs. relative error | Median abs. error (min) | "
        + " | ".join(f"±{value:g} min" for value in tolerances)
        + " | Ref missed (n) | Ref missed (%) | Extra (n) | Extra (%) |",
        "|---|---|---|---|---:|---:|---:|---:|---:|"
        + "---:|" * len(tolerances)
        + "---:|---:|---:|---:|",
    ]
    for variant, period, graph, _, band, metrics in metric_rows:
        within = " | ".join(
            _format_metric(metrics.within_tolerance_share[value], percent=True)
            for value in tolerances
        )
        lines.append(
            f"| {variant} | {graph} | {period} | {band} | "
            f"{metrics.reference_pairs} | "
            f"{metrics.grid_reached_pairs} | "
            f"{_format_metric(metrics.bias, percent=True)} | "
            f"{_format_metric(metrics.median_abs_relative_error, percent=True)} | "
            f"{_format_metric(metrics.median_abs_error_min)} | {within} | "
            f"{metrics.reference_pairs - metrics.common_pairs} | "
            f"{_format_metric(metrics.reference_missed_share, percent=True)} | "
            f"{metrics.grid_reached_pairs - metrics.common_pairs} | "
            f"{_format_metric(metrics.grid_extra_share, percent=True)} |"
        )
    lines.extend([
        "",
        "## Combined-graph error by residents tertile",
        "",
        "| Variant | Period | Tertile | Band | Reference pairs | Graph reached | "
        "Bias | "
        "Median abs. relative error | Median abs. error (min) | "
        + " | ".join(f"±{value:g} min" for value in tolerances)
        + " | Ref missed (n) | Ref missed (%) | Extra (n) | Extra (%) |",
        "|---|---|---|---|---:|---:|---:|---:|---:|"
        + "---:|" * len(tolerances)
        + "---:|---:|---:|---:|",
    ])
    for variant, period, _, density, band, metrics in density_rows:
        within = " | ".join(
            _format_metric(metrics.within_tolerance_share[value], percent=True)
            for value in tolerances
        )
        lines.append(
            f"| {variant} | {period} | {density} | {band} | "
            f"{metrics.reference_pairs} | "
            f"{metrics.grid_reached_pairs} | "
            f"{_format_metric(metrics.bias, percent=True)} | "
            f"{_format_metric(metrics.median_abs_relative_error, percent=True)} | "
            f"{_format_metric(metrics.median_abs_error_min)} | {within} | "
            f"{metrics.reference_pairs - metrics.common_pairs} | "
            f"{_format_metric(metrics.reference_missed_share, percent=True)} | "
            f"{metrics.grid_reached_pairs - metrics.common_pairs} | "
            f"{_format_metric(metrics.grid_extra_share, percent=True)} |"
        )
    lines.extend([
        "",
        "## Runtime and settled nodes per origin",
        "",
        "| Variant | Graph | Period | Origins | Mean ms/origin | "
        "Mean settled nodes | "
        "Graph nodes | Directed edges | Graph memory (MiB) |",
        "|---|---|---|---:|---:|---:|---:|---:|---:|",
    ])
    for (
        variant, period, graph, origins, search_s, settled, nodes, edges, memory,
    ) in runtime_rows:
        lines.append(
            f"| {variant} | {graph} | {period} | {origins} | "
            f"{_format_metric(float(search_s) * 1000)} | "
            f"{_format_metric(settled)} | {nodes} | {edges} | "
            f"{_format_metric(float(memory) / (1024 ** 2))} |"
        )
    lines.extend([
        "",
        "## Graph size",
        "",
        "| Variant | Connectors | Nodes | Directed edges | Memory (MiB) |",
        "|---|---:|---:|---:|---:|",
    ])
    for variant, connectors, nodes, edges, memory in graph_size_rows:
        lines.append(
            f"| {variant} | {connectors} | {nodes} | {edges} | "
            f"{_format_metric(float(memory) / (1024 ** 2))} |"
        )
    lines.extend([
        "",
        "## Transit points by mode and geography",
        "",
        "Transit cells are routing-only; Gironde uses cell-centroid membership, "
        "and halo counts are the remaining cells in the pilot network area.",
        "",
        "| Scope | Car only | Bike only | Both |",
        "|---|---:|---:|---:|",
    ])
    for scope in ("Gironde", "halo"):
        counts = [
            transit_counts.get((scope, mode), 0)
            for mode in ("car-only", "bike-only", "both")
        ]
        lines.append(
            f"| {scope} | {counts[0]} | {counts[1]} | {counts[2]} |"
        )
    lines.extend([
        "",
        "## Grid-edge and memory change from transit points",
        "",
        "| Mode | Previous edges | Current edges | Change | Previous memory (MiB) | "
        "Current memory (MiB) | Change (MiB) |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ])
    for mode in ("car", "bike"):
        old_edges, old_memory = previous_grid_sizes[mode]
        new_edges, new_memory = current_grid_sizes[mode]
        lines.append(
            f"| {mode} | {old_edges} | {new_edges} | "
            f"{new_edges - old_edges:+d} | {old_memory:.3f} | {new_memory:.3f} | "
            f"{new_memory - old_memory:+.3f} |"
        )
    lines.extend([
        "",
        "## Pairs more than 10 minutes slower than the full network",
        "",
        "| Variant | Pairs |",
        "|---|---:|",
        *(
            f"| {variant} | {slow_pair_counts[variant]} |"
            for variant in ("block5", "block5_transit")
        ),
    ])
    lines.extend([
        "",
        "## Twenty largest shared-reach time differences at free flow",
        "",
        "Only pairs reached by both the full network and the compared graph are "
        "ranked, by absolute time difference. Misses are counted by band above. "
        "Times are minutes; SCC flags identify cell endpoints outside the "
        "combined largest SCC.",
        "",
        "| Variant | Origin cell | Destination cell | Full-network min | "
        "Combined min | "
        "Straight km | Origin outside SCC | Destination outside SCC |",
        "|---|---:|---:|---:|---:|---:|---|---|",
    ])
    for variant, rows in worst_rows:
        for (
            origin, destination, reference, combined, straight,
            origin_outside, destination_outside,
        ) in rows:
            lines.append(
                f"| {variant} | {origin} | {destination} | "
                f"{_format_seconds_as_minutes(reference)} | "
                f"{_format_seconds_as_minutes(combined)} | "
                f"{float(straight) / 1000:.2f} | "
                f"{'yes' if origin_outside else 'no'} | "
                f"{'yes' if destination_outside else 'no'} |"
            )
    report_path = gridgraph._rooted_path(
        root, settings.combined_compare_report_path
    )
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return report_path


def run_compare_report(root: Path = Path(".")) -> Path:
    """Write metric tables from the completed car and bike comparisons."""
    root = root.resolve()
    network = load_network_config(root / "config" / "network.yaml")
    settings = network.gridgraph
    interim = gridgraph._rooted_path(root, settings.compare_interim_directory)
    modes: tuple[ComparisonMode, ...] = ("car", "bike")
    checkpoints: dict[str, dict[str, object]] = {}
    for mode in modes:
        marker = interim / settings.compare_checkpoint_pattern.format(mode=mode)
        if not marker.is_file():
            raise FileNotFoundError(f"comparison checkpoint is missing: {marker}")
        checkpoint = json.loads(marker.read_text(encoding="utf-8"))
        if checkpoint.get("complete") is not True:
            raise ValueError(f"{mode} comparison is incomplete: {marker}")
        checkpoints[mode] = checkpoint
    state_area = {
        (checkpoint.get("state"), checkpoint.get("area"))
        for checkpoint in checkpoints.values()
    }
    if len(state_area) != 1:
        raise ValueError("car and bike comparison checkpoints use different inputs")
    state, area = next(iter(state_area))
    metric_tables: dict[str, list[tuple[object, ...]]] = {}
    runtime_tables: dict[str, list[tuple[object, ...]]] = {}
    density_tables: dict[str, list[tuple[object, ...]]] = {}
    for mode in modes:
        pair_path = interim / settings.compare_output_pattern.format(mode=mode)
        origin_path = interim / settings.compare_origin_stats_pattern.format(
            mode=mode
        )
        if not pair_path.is_file() or not origin_path.is_file():
            raise FileNotFoundError(
                f"{mode} comparison outputs are missing: {pair_path}, {origin_path}"
            )
        metric_tables[mode] = _report_metrics(pair_path, settings)
        runtime_tables[mode] = _report_runtime(origin_path)
        density_tables[mode] = _report_metrics(
            pair_path, settings, by_density=True
        )

    lines = [
        "# Grid graph against the full network: pilot comparison",
        "",
        f"- State / area: {state} / {area}",
        f"- Origins: fixed-seed sample of "
        f"{settings.compare_sample_per_tertile} cells per sparse, intermediate and "
        f"dense residents tertile inside Gironde (seed {settings.compare_seed}).",
        f"- Cutoffs: car {settings.compare_car_cutoff_s / 60:g} min; "
        f"bike {settings.compare_bike_cutoff_s / 60:g} min.",
        "- Reference: exact heap searches on `car_local.npz` and `bike.npz`, "
        "between the same 1 km representative points.",
        "- Car is local roads only; the trunk layer does not exist yet.",
        "- Error metrics use pairs reached by both graphs; relative errors and "
        "bias exclude zero-time reference pairs. Missed share is relative to "
        "reference-reached pairs; extra share is relative to grid-reached pairs.",
        "- Distance bands are half-open in straight-line point distance; `all` "
        "includes every pair in the union.",
        "",
        "## User's choice (section 8.3)",
        "",
        "The user's choice is 24 neighbours, all edges kept, no correction factor "
        "for now. Each edge carries the exact time of its real path; dropping "
        "stray edges raised error for every variant. Retain `stray_share` for "
        "congestion. A single correction would make short car trips too fast; "
        "reconsider it after the trunk layer is added.",
        "",
        "In the 2021 Gironde pilot, 24 neighbours overstate car time by 4.0% "
        "(3.0% median absolute relative error, 0.9 min, 82% within ±2 min) "
        "and bike time by 1.4% (zero median error, 94% within ±2 min). "
        "Bias is 6.6% / 3.1% for 16 neighbours and 15.4% / 7.8% for 8 "
        "(car / bike). Search times are 1.1 / 0.12 ms on the grid against "
        "12.3 / 4.6 ms on the full network. Near the cutoff, the grid misses "
        "about 10% of reference car pairs at 20–40 km.",
        "",
        "Car grid-edge searches retain the 2700 s cutoff and stop once all "
        "targets settle: the longer cutoff reduced unreached pairs from 7,385 "
        "to 434 and stores the recovered paths' exact long times.",
        "",
    ]
    tolerance_titles = [
        f"±{value:g} min" for value in settings.compare_error_tolerances_min
    ]
    for mode in modes:
        lines.extend([
            f"## {mode.title()} metrics by straight-distance band",
            "",
            "| Variant | Band | Reference pairs | Grid reached | Bias | "
            "Median abs. relative error | Median abs. error (min) | "
            + " | ".join(tolerance_titles)
            + " | Ref missed | Grid extra | Mean ratio factor | "
            "Calibrated median abs. relative error |",
            "|---|---:|---:|---:|---:|---:|---:|"
            + "---:|" * len(tolerance_titles)
            + "---:|---:|---:|---:|",
        ])
        for row in metric_tables[mode]:
            variant, band, ref_count, grid_count, _, bias, mare, mae, *tail = row
            tolerance_shares = tail[:len(tolerance_titles)]
            missed, extra, factor, calibrated = tail[len(tolerance_titles):]
            lines.append(
                f"| {variant} | {band} | {ref_count} | {grid_count} | "
                f"{_format_metric(bias, percent=True)} | "
                f"{_format_metric(mare, percent=True)} | {_format_metric(mae)} | "
                + " | ".join(
                    _format_metric(value, percent=True)
                    for value in tolerance_shares
                )
                + f" | {_format_metric(missed, percent=True)} | "
                f"{_format_metric(extra, percent=True)} | "
                f"{_format_metric(factor)} | "
                f"{_format_metric(calibrated, percent=True)} |"
            )
        lines.extend([
            "",
            f"### {mode.title()} runtime, graph size and overall error",
            "",
            "| Variant | Mean grid ms/origin | Mean reference ms/origin | "
            "Runtime ratio | Settled grid nodes | Settled reference nodes | "
            "Grid edges | Grid memory (MiB) | Overall median abs. relative error | "
            "Median abs. error (min) |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
        ])
        overall = {row[0]: row for row in metric_tables[mode] if row[1] == "all"}
        for runtime in runtime_tables[mode]:
            (
                variant, _, reference_seconds, grid_seconds, reference_settled,
                grid_settled, graph_edges, graph_memory,
            ) = runtime
            metrics = overall.get(variant)
            if metrics is None:
                raise ValueError(f"missing overall metrics for {mode} {variant}")
            mare = metrics[6]
            mae = metrics[7]
            ratio = (
                float(grid_seconds) / float(reference_seconds)
                if reference_seconds else None
            )
            lines.append(
                f"| {variant} | {_format_metric(float(grid_seconds) * 1000)} | "
                f"{_format_metric(float(reference_seconds) * 1000)} | "
                f"{_format_metric(ratio)} | {_format_metric(grid_settled)} | "
                f"{_format_metric(reference_settled)} | {graph_edges} | "
                f"{_format_metric(float(graph_memory) / (1024 ** 2))} | "
                f"{_format_metric(mare, percent=True)} | {_format_metric(mae)} |"
            )
        lines.extend([
            "",
            f"### {mode.title()} error by density third "
            "(16 neighbours, keep all stray edges)",
            "",
            "| Density third | Reference pairs | Bias | Median abs. relative error | "
            "Median abs. error (min) |",
            "|---|---:|---:|---:|---:|",
        ])
        for row in density_tables[mode]:
            _, density, _, ref_count, _, _, bias, mare, mae, *_ = row
            lines.append(
                f"| {density} | {ref_count} | "
                f"{_format_metric(bias, percent=True)} | "
                f"{_format_metric(mare, percent=True)} | {_format_metric(mae)} |"
            )
        lines.append("")

    report_path = gridgraph._rooted_path(root, settings.compare_report_path)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text("\n".join(lines), encoding="utf-8")
    return report_path
