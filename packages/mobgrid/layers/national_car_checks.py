"""National combined-car component and pair checks (section 8.5)."""

from __future__ import annotations

import argparse
import time
from dataclasses import replace
from datetime import date
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq
from common.config import load_pilot_config
from common.duckdb_io import open_connection
from common.grid import _CELL_ID_BASE

from mobgrid.graph.csr import CSRGraph, load_graph
from mobgrid.graph.dijkstra import SearchWorkspace, search
from mobgrid.layers.national_car_trunk import load_config
from mobgrid.layers.national_transit import _check_marker
from mobgrid.od.config import load_od_config
from mobgrid.osm.config import load_network_config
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
        pc.equal(ordered.column("kind"), "cell")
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


def sample_pairs(
    pilot_nodes: pa.Table, candidate_nodes: pa.Table, *,
    origins: int, destinations: int, eligible: np.ndarray | None = None,
) -> pa.Table:
    """Choose deterministic common-cell origin/destination pairs."""
    if origins <= 0 or destinations <= 0:
        raise ValueError("sample sizes must be positive")
    cell_sets = []
    for nodes in (pilot_nodes, candidate_nodes):
        cells = nodes.filter(pc.equal(nodes["kind"], "cell"))["cell_id"]
        if cells.null_count:
            raise ValueError("cell node IDs must not be null")
        cell_sets.append(np.asarray(cells.to_numpy(), dtype=np.int64))
    common = np.intersect1d(*cell_sets)
    if eligible is not None:
        common = np.intersect1d(common, eligible)
    if len(common) < max(origins, destinations):
        raise ValueError("not enough shared eligible cells for the configured sample")
    selected_origins = common[np.linspace(0, len(common) - 1, origins, dtype=np.int64)]
    selected_destinations = common[
        np.linspace(0, len(common) - 1, destinations, dtype=np.int64)
    ]
    return pa.table({
        "origin_cell": np.repeat(selected_origins, destinations),
        "destination_cell": np.tile(selected_destinations, origins),
    })


def check_pilot(state: int, *, root: Path = Path(".")) -> Path:
    """Compare Gironde resident-cell pairs against the pilot graph (seconds)."""
    root = root.resolve()
    pilot = load_pilot_config(root / "config" / "pilot.yaml")
    network = load_network_config(root / "config" / "network.yaml")
    config = load_config(root)
    od = load_od_config(root / "config" / "od.yaml")
    if state not in pilot.years or state not in network.states:
        raise ValueError(f"unsupported state: {state}")
    settings = network.gridgraph
    base = root / pilot.paths["base"] / "network" / str(state) / "pilot"
    work = root / pilot.paths["interim"] / config.pilot_directory / str(state)
    candidate_graph = work / config.graph_file
    candidate_nodes = work / config.graph_nodes_file
    _check_marker(work / config.graph_checkpoint, [
        candidate_graph, candidate_nodes, work / config.components_file,
    ])
    original_graph = base / "graph" / settings.combined_car_graph_block5_transit_pattern
    original_nodes = base / settings.combined_car_nodes_block5_transit_pattern
    points = base / settings.points_1000m_pattern
    boundary = root / settings.car_grid_gironde_boundary_path
    logs = root / settings.car_grid_log_directory
    logs.mkdir(parents=True, exist_ok=True)
    prefix = f"{date.today()}_car_graph_pilot_check_{state}"
    log, summary = logs / f"{prefix}.log", logs / f"{prefix}_summary.md"
    started = time.perf_counter()
    status, warning, detail = "failed", "", []
    try:
        with open_connection() as connection:
            connection.execute("LOAD spatial")
            eligible = connection.execute(f"""
                SELECT p.cell_id FROM read_parquet(?) p
                CROSS JOIN (
                    SELECT ST_Union_Agg(ST_GeomFromWKB(geometry_wkb)) AS geom
                    FROM read_parquet(?)
                ) b
                WHERE p.node_id IS NOT NULL AND p.residents > 0
                  AND ST_Covers(b.geom, ST_Point(
                      ((p.cell_id % {_CELL_ID_BASE}) + 0.5)
                          * {settings.car_grid_resolution_m},
                      ((p.cell_id // {_CELL_ID_BASE}) + 0.5)
                          * {settings.car_grid_resolution_m}
                  ))
                ORDER BY p.cell_id
            """, [str(points), str(boundary)]).to_arrow_table()
        original, candidate = load_graph(original_graph), load_graph(candidate_graph)
        original_mapping = pq.ParquetFile(original_nodes).read()
        candidate_mapping = pq.ParquetFile(candidate_nodes).read()
        pairs = sample_pairs(
            original_mapping, candidate_mapping, origins=config.pilot_origins,
            destinations=config.pilot_destinations,
            eligible=np.asarray(eligible["cell_id"].to_numpy(), dtype=np.int64),
        )
        for weight in ("time_ff_s", f"time_{od.atlas_car_period}_s"):
            result = compare_pairs(
                original, original_mapping, candidate, candidate_mapping, pairs,
                weight=weight,
            )
            a = result["pilot_time_s"].to_numpy(zero_copy_only=False)
            b = result["national_time_s"].to_numpy(zero_copy_only=False)
            reachable = np.isfinite(a) & np.isfinite(b)
            different = int(np.count_nonzero(a[reachable] != b[reachable]))
            maximum = float(np.max(np.abs(a[reachable] - b[reachable]), initial=0))
            asymmetric = int(np.count_nonzero(np.isfinite(a) != np.isfinite(b)))
            detail.append(
                f"- {weight}: pairs={len(result)}, "
                f"jointly reachable={int(reachable.sum())}, "
                f"different={different}, max absolute difference={maximum:.9g} s, "
                f"reachability differences={asymmetric}"
            )
            pq.write_table(result, work / f"comparison_{weight}.parquet",
                           compression="zstd")
        status = "complete"
        return summary
    except Exception as exc:
        warning = f"{type(exc).__name__}: {exc}"
        raise
    finally:
        elapsed = time.perf_counter() - started
        with log.open("a", encoding="utf-8") as stream:
            stream.write(f"{status}; {elapsed:.3f}s; {warning}\n")
        summary.write_text(
            f"# Gironde car graph comparison {state}\n\n- Status: {status}\n"
            f"- Sample: {config.pilot_origins} origins, "
            f"{config.pilot_destinations} destinations, Gironde residents\n"
            + "\n".join(detail) + f"\n- Seconds: {elapsed:.3f}\n"
            f"- Warning: {warning or 'none'}\n"
            f"- Inputs: {original_graph}, {candidate_graph}, {points}, {boundary}\n"
            f"- Pair outputs: {work}\n",
            encoding="utf-8",
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=int, required=True)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    args = parser.parse_args(argv)
    print(f"Gironde graph comparison: {check_pilot(args.state, root=args.root)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
