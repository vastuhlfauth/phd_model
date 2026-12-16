"""Walk-mode helpers for the section 10 O-D engine at 200 m (sections 8.2, 10.3).

Distances are in metres, times in seconds and energies in kJ above rest.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
from common.grid import _CELL_ID_BASE

from mobgrid.energy.rates import EnergyConfig
from mobgrid.energy.walk import walking_time_and_energy
from mobgrid.graph.csr import CSRGraph, csr_from_indexed_edges
from mobgrid.graph.dijkstra import SearchWorkspace, search

ALIAS_NODE_BASE = 1 << 62
_NEIGHBOUR_OFFSETS = np.array(
    [
        -_CELL_ID_BASE - 1,
        -_CELL_ID_BASE,
        -_CELL_ID_BASE + 1,
        -1,
        1,
        _CELL_ID_BASE - 1,
        _CELL_ID_BASE,
        _CELL_ID_BASE + 1,
    ],
    dtype=np.int64,
)


@dataclass(frozen=True)
class FootGraph:
    """Search-only foot graph with one node per 200 m point cell."""

    graph: CSRGraph
    node_to_cell: np.ndarray
    cell_nodes: np.ndarray
    shared_node_cells: int


def alias_foot_graph(
    graph: CSRGraph, point_cells: np.ndarray, point_node_ids: np.ndarray
) -> FootGraph:
    """Give every point cell its own node (section 8.2 (a)).

    Several 200 m points can snap to one foot node. The lowest cell id keeps the
    real node; each other cell gets an alias node joined to it by zero-cost edges
    in both directions, so cell-to-cell costs are unchanged.
    """
    point_cells = np.asarray(point_cells, dtype=np.int64)
    point_node_ids = np.asarray(point_node_ids, dtype=np.int64)
    if len(np.unique(point_cells)) != len(point_cells):
        raise ValueError("200 m points contain duplicate cell ids")
    order = np.argsort(point_cells, kind="stable")
    cells = point_cells[order]
    positions = np.searchsorted(graph.node_ids, point_node_ids[order])
    positions = np.minimum(positions, len(graph.node_ids) - 1)
    if np.any(graph.node_ids[positions] != point_node_ids[order]):
        raise ValueError("200 m points reference nodes absent from the foot graph")
    _, first = np.unique(positions, return_index=True)
    primary = np.zeros(len(cells), dtype=np.bool_)
    primary[first] = True
    node_count = len(graph.node_ids)
    alias_cells = cells[~primary]
    alias_targets = positions[~primary]
    alias_indices = node_count + np.arange(len(alias_cells), dtype=np.int64)
    node_ids = np.concatenate(
        (graph.node_ids, ALIAS_NODE_BASE + alias_cells.astype(np.int64))
    )
    sources = np.repeat(
        np.arange(node_count, dtype=np.int64), np.diff(graph.indptr)
    )
    extra_sources = np.concatenate((alias_indices, alias_targets))
    extra_targets = np.concatenate((alias_targets, alias_indices))
    weights = {
        name: np.concatenate(
            (values, np.zeros(len(extra_sources), dtype=values.dtype))
        )
        for name, values in graph.weights.items()
    }
    aliased = csr_from_indexed_edges(
        graph.mode,
        node_ids,
        np.concatenate((sources, extra_sources)),
        np.concatenate((graph.indices.astype(np.int64), extra_targets)),
        weights,
        reference_mass_kg=graph.reference_mass_kg,
        bike_mass_kg=graph.bike_mass_kg,
        road_classes=graph.road_classes,
        road_class_ids=np.concatenate(
            (graph.road_class_ids, np.zeros(len(extra_sources), dtype=np.uint8))
        ),
        speed_buckets=graph.speed_buckets,
        speed_bucket_ids=np.concatenate(
            (graph.speed_bucket_ids, np.zeros(len(extra_sources), dtype=np.uint8))
        ),
    )
    node_to_cell = np.full(len(node_ids), -1, dtype=np.int64)
    node_to_cell[positions[primary]] = cells[primary]
    node_to_cell[alias_indices] = alias_cells
    cell_nodes = np.empty(len(cells), dtype=np.int64)
    cell_nodes[primary] = positions[primary]
    cell_nodes[~primary] = alias_indices
    return FootGraph(aliased, node_to_cell, cell_nodes, int(len(alias_cells)))


def adjacent_cells(cells: np.ndarray) -> np.ndarray:
    """Return the 8 neighbouring cell ids of each cell, shape (n, 8)."""
    return np.asarray(cells, dtype=np.int64)[:, None] + _NEIGHBOUR_OFFSETS


def neighbour_detours(
    graph: CSRGraph,
    workspace: SearchWorkspace,
    cutoff_s: float,
    origin_cells: np.ndarray,
    origin_nodes: np.ndarray,
    point_cells: np.ndarray,
    point_nodes: np.ndarray,
    point_x: np.ndarray,
    point_y: np.ndarray,
) -> tuple[np.ndarray, np.ndarray]:
    """Median network/straight distance to reached adjacent cells per origin.

    Returns (ratio, count); ratio is NaN where no adjacent point cell with a
    positive network and straight distance is reached within the cutoff.
    """
    distance_index = workspace.secondary_names.index("distance_m")
    order = np.argsort(point_cells, kind="stable")
    cells = np.asarray(point_cells)[order]
    nodes = np.asarray(point_nodes)[order]
    xs = np.asarray(point_x, dtype=np.float64)[order]
    ys = np.asarray(point_y, dtype=np.float64)[order]
    neighbours = adjacent_cells(origin_cells)
    positions = np.minimum(np.searchsorted(cells, neighbours), len(cells) - 1)
    present = cells[positions] == neighbours
    origin_positions = np.minimum(np.searchsorted(cells, origin_cells), len(cells) - 1)
    ratios = np.full(len(origin_cells), np.nan)
    counts = np.zeros(len(origin_cells), dtype=np.int64)
    for index in range(len(origin_cells)):
        selected = present[index]
        neighbour_nodes = nodes[positions[index][selected]]
        keep = neighbour_nodes != origin_nodes[index]
        targets = neighbour_nodes[keep]
        if not len(targets):
            continue
        search(
            graph,
            workspace,
            np.asarray([origin_nodes[index]], dtype=np.int32),
            np.zeros(1),
            cutoff_s,
            queue="heap",
            target_nodes=targets,
        )
        reached = workspace.settled_stamps[targets] == workspace.generation
        network = workspace.secondary[targets, distance_index]
        neighbour_positions = positions[index][selected][keep]
        origin_position = origin_positions[index]
        straight = np.hypot(
            xs[neighbour_positions] - xs[origin_position],
            ys[neighbour_positions] - ys[origin_position],
        )
        valid = reached & (network > 0) & (straight > 0)
        if np.any(valid):
            ratios[index] = float(np.median(network[valid] / straight[valid]))
            counts[index] = int(np.count_nonzero(valid))
    return ratios, counts


def resolve_detours(
    ratios: np.ndarray, counts: np.ndarray
) -> tuple[np.ndarray, np.ndarray, float]:
    """Fill origins without a reached neighbour with the pilot median detour."""
    ratios = np.asarray(ratios, dtype=np.float64)
    fallback = counts == 0
    if np.all(fallback):
        raise ValueError("no walk origin reaches an adjacent 200 m cell")
    pilot_median = float(np.median(ratios[~fallback]))
    resolved = np.where(fallback, pilot_median, ratios)
    return resolved, fallback, pilot_median


def walk_self_trip(
    mean_distance_m: float, detour: float, energy: EnergyConfig
) -> tuple[float, float, float]:
    """Return (distance_m, time_s, energy_kj) of an intra-cell walk (flat).

    Time is at the configured v0 and energy at the flat rate for the reference
    mass, with no terminal legs.
    """
    if not (np.isfinite(mean_distance_m) and mean_distance_m > 0):
        raise ValueError("walk intra-cell mean distance must be positive")
    if not (np.isfinite(detour) and detour > 0):
        raise ValueError("walk intra-cell detour must be positive")
    distance_m = mean_distance_m * detour
    time_s, energy_kj = walking_time_and_energy(
        [(distance_m, 0.0)],
        energy.reference_mass_kg,
        energy.walking.v0_kmh,
        energy.walking.c0_j_per_kg_m[energy.rate_set],
        energy.walking.gradient_polynomial_j_per_kg_m,
    )
    return distance_m, float(time_s), float(energy_kj)


def write_detours(
    path: Path,
    fingerprint: str,
    cells: np.ndarray,
    ratios: np.ndarray,
    counts: np.ndarray,
    fallback: np.ndarray,
    pilot_median: float,
) -> None:
    """Persist per-origin detours (ratio is the value used, after fallback)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    table = pa.table(
        {
            "origin_cell": pa.array(cells, type=pa.int64()),
            "detour_ratio": pa.array(ratios, type=pa.float64()),
            "reached_neighbours": pa.array(counts, type=pa.int32()),
            "fallback": pa.array(fallback, type=pa.bool_()),
        }
    )
    pq.write_table(table, path)
    path.with_suffix(".json").write_text(
        json.dumps({"fingerprint": fingerprint, "pilot_median": pilot_median}),
        encoding="utf-8",
    )


def read_detours(
    path: Path, fingerprint: str
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, float] | None:
    """Return cached detours when the fingerprint matches, else None."""
    meta = path.with_suffix(".json")
    if not path.is_file() or not meta.is_file():
        return None
    info = json.loads(meta.read_text(encoding="utf-8"))
    if info.get("fingerprint") != fingerprint:
        return None
    table = pq.read_table(path)
    return (
        table.column("origin_cell").to_numpy(),
        table.column("detour_ratio").to_numpy(),
        table.column("reached_neighbours").to_numpy(),
        table.column("fallback").to_numpy(zero_copy_only=False),
        float(info["pilot_median"]),
    )
