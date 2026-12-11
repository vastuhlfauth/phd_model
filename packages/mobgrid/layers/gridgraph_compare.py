"""Pilot comparison of 1 km grid graphs with their full routing networks."""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Literal

import numpy as np
import numpy.typing as npt
import pyarrow as pa

from mobgrid.graph.csr import CSRGraph, csr_from_indexed_edges, graph_memory_bytes
from mobgrid.graph.dijkstra import SearchWorkspace, search

ComparisonMode = Literal["car", "bike"]
StrayRule = Literal["keep_all", "drop_threshold"]

_RING_ORDER = {"adjacent": 1, "knight": 2, "outer": 3}
_TIME_COLUMN = {"car": "time_ff_s", "bike": "time_s"}
_GRAPH_MODE = {"car": "car_local", "bike": "bike"}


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
    upper_km: float,
) -> npt.NDArray[np.bool_]:
    """Select a half-open straight-distance band in kilometres."""
    distance = np.asarray(straight_distance_m, dtype=np.float64)
    if (
        distance.ndim != 1
        or np.any(~np.isfinite(distance))
        or np.any(distance < 0)
        or not np.isfinite(lower_km)
        or not np.isfinite(upper_km)
        or lower_km < 0
        or upper_km <= lower_km
    ):
        raise ValueError("invalid straight distances or band limits")
    return (distance >= lower_km * 1000) & (distance < upper_km * 1000)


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
    result = search(
        graph,
        workspace,
        np.asarray([source], dtype=np.int32),
        np.zeros(1, dtype=np.float64),
        cutoff_s,
        queue="heap",
    )
    settled = result.settled.copy()
    secondary = result.secondary[settled]
    return GridSearchResult(
        cells=graph.node_ids[settled].copy(),
        time_s=result.time_s[settled].copy(),
        distance_m=secondary[:, 0].copy(),
        grid_edges=secondary[:, 1].copy(),
        settled_nodes=result.count,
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
    target_times = result.time_s[point_node_indices]
    reached = np.isfinite(target_times) & (point_cells != origin_cell)
    return ReferenceSearchResult(
        cells=point_cells[reached].copy(),
        time_s=target_times[reached].copy(),
        settled_nodes=result.count,
        search_seconds=elapsed,
    )
