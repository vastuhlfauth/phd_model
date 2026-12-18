"""National combined-car component and pair checks (section 8.5)."""

from __future__ import annotations

from dataclasses import replace

import numpy as np
import pyarrow as pa

from mobgrid.graph.csr import CSRGraph
from mobgrid.graph.dijkstra import SearchWorkspace, search
from mobgrid.osm.edges import _strongly_connected_components


def _ordered_nodes(graph: CSRGraph, nodes: pa.Table) -> pa.Table:
    """Validate the combined-graph index map and return it in CSR order."""
    if not {"index", "kind", "cell_id"}.issubset(nodes.column_names):
        raise ValueError("combined node map requires index, kind and cell_id")
    index = nodes.column("index")
    if index.null_count or not pa.types.is_integer(index.type):
        raise ValueError("combined node indices must be non-null integers")
    values = np.asarray(index.to_numpy(), dtype=np.int64)
    if not np.array_equal(np.sort(values), np.arange(len(graph.node_ids))):
        raise ValueError("combined node map must cover each graph index exactly once")
    return nodes.take(pa.array(np.argsort(values), type=pa.int64()))


def component_membership(graph: CSRGraph, nodes: pa.Table) -> pa.Table:
    """Label every graph node by strongly connected component (section 8.5)."""
    ordered = _ordered_nodes(graph, nodes)
    labels, sizes, count = _strongly_connected_components(
        graph.indptr, graph.indices.astype(np.int64), graph.reverse_indptr,
        graph.reverse_indices.astype(np.int64),
    )
    if not count:
        raise ValueError("combined graph has no components")
    return ordered.append_column(
        "component", pa.array(labels, type=pa.int64())
    ).append_column("component_size", pa.array(sizes[labels], type=pa.int64()))


def _cell_indices(graph: CSRGraph, nodes: pa.Table, cells: np.ndarray) -> np.ndarray:
    ordered = _ordered_nodes(graph, nodes)
    cell_rows = ordered.filter(
        pa.compute.equal(ordered.column("kind"), "cell")
    )
    ids = cell_rows.column("cell_id")
    if ids.null_count or not pa.types.is_integer(ids.type):
        raise ValueError("cell node IDs must be non-null integers")
    cell_ids = np.asarray(ids.to_numpy(), dtype=np.int64)
    order = np.argsort(cell_ids)
    cell_ids = cell_ids[order]
    if len(cell_ids) != len(np.unique(cell_ids)):
        raise ValueError("combined graph contains duplicate cell IDs")
    positions = np.searchsorted(cell_ids, cells)
    valid = positions < len(cell_ids)
    if np.any(~valid) or np.any(cell_ids[positions[valid]] != cells[valid]):
        raise ValueError("pair refers to a cell absent from the combined graph")
    indices = np.asarray(cell_rows.column("index").to_numpy(), dtype=np.int64)[order]
    return indices[positions].astype(np.int32)


def _time_graph(graph: CSRGraph, weight: str) -> CSRGraph:
    if weight not in graph.weights:
        raise ValueError(f"combined graph has no {weight!r} time weight")
    times = graph.weights[weight]
    if not np.isfinite(times).all() or np.any(times < 0):
        raise ValueError(f"combined graph contains invalid {weight!r} times")
    return replace(graph, weights={"time_s": times})


def compare_pairs(
    pilot: CSRGraph,
    pilot_nodes: pa.Table,
    national: CSRGraph,
    national_nodes: pa.Table,
    pairs: pa.Table,
    *,
    weight: str = "time_s",
) -> pa.Table:
    """Compare explicit origin/destination cell pairs using exact times in seconds."""
    if not {"origin_cell", "destination_cell"}.issubset(pairs.column_names):
        raise ValueError("pairs require origin_cell and destination_cell")
    columns = [pairs.column(name) for name in ("origin_cell", "destination_cell")]
    if any(
        column.null_count or not pa.types.is_integer(column.type) for column in columns
    ):
        raise ValueError("pair cell IDs must be non-null integers")
    origins, destinations = [
        np.asarray(column.to_numpy(), dtype=np.int64) for column in columns
    ]
    graphs = (_time_graph(pilot, weight), _time_graph(national, weight))
    maps = (
        (_cell_indices(graphs[0], pilot_nodes, origins),
         _cell_indices(graphs[0], pilot_nodes, destinations)),
        (_cell_indices(graphs[1], national_nodes, origins),
         _cell_indices(graphs[1], national_nodes, destinations)),
    )
    results = []
    for graph, (source_nodes, target_nodes) in zip(graphs, maps, strict=True):
        cutoff = np.finfo(np.float64).max
        workspace = SearchWorkspace(graph, ())
        times = np.full(len(origins), np.inf, dtype=np.float64)
        order = np.argsort(source_nodes, kind="stable")
        unique, offsets = np.unique(source_nodes[order], return_index=True)
        ends = np.append(offsets[1:], len(order))
        for source, start, end in zip(unique, offsets, ends, strict=True):
            positions = order[start:end]
            targets = target_nodes[positions]
            result = search(
                graph, workspace, np.asarray([source], dtype=np.int32),
                np.zeros(1, dtype=np.float64), cutoff, target_nodes=targets,
            )
            reached = workspace.settled_stamps[targets] == result.generation
            times[positions[reached]] = workspace.times[targets[reached]]
        results.append(times)
    reference, candidate = results
    status = np.full(len(origins), "ok", dtype=object)
    status[~np.isfinite(reference)] = "pilot_unreachable"
    status[np.isfinite(reference) & ~np.isfinite(candidate)] = "unreachable"
    slower = np.isfinite(reference) & np.isfinite(candidate) & (candidate > reference)
    status[slower] = "slower"
    return pairs.append_column(
        "pilot_time_s", pa.array(reference, mask=~np.isfinite(reference))
    ).append_column(
        "national_time_s", pa.array(candidate, mask=~np.isfinite(candidate))
    ).append_column("status", pa.array(status, type=pa.string()))
