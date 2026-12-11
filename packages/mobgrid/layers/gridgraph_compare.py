"""Pilot comparison of 1 km grid graphs with their full routing networks."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

import numpy as np
import numpy.typing as npt
import pyarrow as pa

from mobgrid.graph.csr import CSRGraph, csr_from_indexed_edges, graph_memory_bytes
from mobgrid.graph.dijkstra import SearchWorkspace, search

ComparisonMode = Literal["car", "bike"]
StrayRule = Literal["keep_all", "drop_gt_0.7", "drop_gt_0.5"]

_RING_ORDER = {"adjacent": 1, "knight": 2, "outer": 3}
_TIME_COLUMN = {"car": "time_ff_s", "bike": "time_s"}
_GRAPH_MODE = {"car": "car_local", "bike": "bike"}


@dataclass(frozen=True)
class GridVariant:
    """Neighbourhood and stray-edge filter for one comparison graph."""

    neighbours: int
    stray_rule: StrayRule

    @property
    def name(self) -> str:
        return f"n{self.neighbours}_{self.stray_rule}"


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
    if variant.stray_rule not in ("keep_all", "drop_gt_0.7", "drop_gt_0.5"):
        raise ValueError(f"unsupported stray rule: {variant.stray_rule}")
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
    if variant.stray_rule == "drop_gt_0.7":
        keep &= stray_share <= 0.7
    elif variant.stray_rule == "drop_gt_0.5":
        keep &= stray_share <= 0.5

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
