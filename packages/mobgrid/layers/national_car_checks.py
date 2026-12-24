"""National combined-car component and pair checks (section 8.5)."""

from __future__ import annotations

import argparse
import time
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import date
from pathlib import Path

import duckdb
import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq
from common.areas import area_root, metropolitan_departments, resolve_area
from common.config import load_pilot_config
from common.duckdb_io import open_connection
from common.grid import _CELL_ID_BASE
from numba import njit

from mobgrid.graph.csr import CSRGraph, load_graph
from mobgrid.graph.dijkstra import SearchWorkspace, search
from mobgrid.layers.national_car_trunk import load_config
from mobgrid.layers.national_transit import _check_marker
from mobgrid.od.config import load_od_config
from mobgrid.osm.config import car_period_files, load_network_config
from mobgrid.osm.edges import _strongly_connected_components


@dataclass(frozen=True)
class AreaComparison:
    """Pair-level counts comparing a full graph with an area-halo subgraph."""

    pairs: int
    area_reachable: int
    national_reachable: int
    same_time: int
    faster_outside_area: int
    slower: int
    lost_reachability: int
    different_time_inside_area: int
    largest_slowdown_s: float
    failures: tuple[str, ...]


@njit(cache=True)
def _mark_local_paths(
    settled: np.ndarray,
    predecessor: np.ndarray,
    in_area: np.ndarray,
    source: int,
    generation: int,
    stamps: np.ndarray,
) -> None:
    """Mark settled shortest paths that stay in the area node set."""
    for offset in range(settled.size):
        node = settled[offset]
        if not in_area[node]:
            continue
        if node == source:
            stamps[node] = generation
            continue
        parent = predecessor[node]
        if parent >= 0 and stamps[parent] == generation:
            stamps[node] = generation


def _bool_column(table: pa.Table, name: str) -> np.ndarray:
    if name not in table.column_names:
        raise ValueError(f"missing graph field: {name}")
    column = table.column(name)
    if column.null_count or not pa.types.is_boolean(column.type):
        raise ValueError(f"{name} must contain non-null booleans")
    return np.asarray(column.to_numpy(), dtype=np.bool_)


def compare_area_graphs(
    area_graph: CSRGraph,
    area_nodes: pa.Table,
    national_graph: CSRGraph,
    national_nodes: pa.Table,
    origins: np.ndarray,
    destinations: np.ndarray,
    *,
    weight: str,
    national_area_mask: np.ndarray,
) -> AreaComparison:
    """Compare every destination from each origin and enforce graph invariants."""
    origins = np.asarray(origins, dtype=np.int64)
    destinations = np.asarray(destinations, dtype=np.int64)
    if not len(origins) or not len(destinations):
        raise ValueError("area comparison requires origins and destinations")
    if len(origins) != len(np.unique(origins)):
        raise ValueError("area comparison origins must be unique")
    if len(destinations) != len(np.unique(destinations)):
        raise ValueError("area comparison destinations must be unique")
    graphs = (
        _time_graph(area_graph, weight),
        _time_graph(national_graph, weight),
    )
    area_sources = _cell_indices(graphs[0], area_nodes, origins)
    national_sources = _cell_indices(graphs[1], national_nodes, origins)
    area_targets, area_destination_mask = _optional_cell_indices(
        graphs[0], area_nodes, destinations
    )
    national_targets = _cell_indices(graphs[1], national_nodes, destinations)
    area_target_indices = area_targets[area_destination_mask]
    if not np.all(
        _optional_cell_indices(
            graphs[1], national_nodes, destinations[area_destination_mask]
        )[1]
    ):
        raise ValueError("an area destination cell is absent from the national graph")
    area_workspace = SearchWorkspace(graphs[0], ())
    national_workspace = SearchWorkspace(graphs[1], ())
    national_area_mask = np.asarray(national_area_mask, dtype=np.bool_)
    if len(national_area_mask) != len(national_graph.node_ids):
        raise ValueError("area node mask does not match national graph")
    path_stamps = np.zeros(len(national_graph.node_ids), dtype=np.int64)
    area_destination_positions = np.flatnonzero(area_destination_mask)
    cutoff = np.finfo(np.float64).max
    area_reachable = national_reachable = same_time = 0
    faster_outside = slower = lost = inside_mismatch = 0
    largest_slowdown = 0.0
    failures: list[str] = []
    for offset, origin in enumerate(origins):
        area_source = area_sources[offset:offset + 1]
        national_source = national_sources[offset:offset + 1]
        area_result = search(
            graphs[0], area_workspace, area_source,
            np.zeros(1, dtype=np.float64), cutoff,
            target_nodes=area_target_indices,
        )
        area_times = np.full(len(destinations), np.inf, dtype=np.float64)
        area_hit = (
            area_workspace.settled_stamps[area_target_indices]
            == area_result.generation
        )
        area_times[area_destination_positions[area_hit]] = (
            area_workspace.times[area_target_indices[area_hit]]
        )
        national_result = search(
            graphs[1], national_workspace, national_source,
            np.zeros(1, dtype=np.float64), cutoff, target_nodes=national_targets,
        )
        national_times = np.full(len(destinations), np.inf, dtype=np.float64)
        national_hit = (
            national_workspace.settled_stamps[national_targets]
            == national_result.generation
        )
        national_times[national_hit] = (
            national_workspace.times[national_targets[national_hit]]
        )
        _mark_local_paths(
            national_result.settled,
            national_workspace.predecessor_node,
            national_area_mask,
            int(national_source[0]),
            national_result.generation,
            path_stamps,
        )
        local_finite = np.isfinite(area_times)
        national_finite = np.isfinite(national_times)
        area_reachable += int(np.count_nonzero(local_finite))
        national_reachable += int(np.count_nonzero(national_finite))
        lost_mask = local_finite & ~national_finite
        slow_mask = local_finite & national_finite & (national_times > area_times)
        differs = local_finite & national_finite & (national_times != area_times)
        inside_mask = (
            differs
            & (path_stamps[national_targets] == national_result.generation)
        )
        faster_external_mask = (
            local_finite
            & national_finite
            & (national_times < area_times)
            & (path_stamps[national_targets] != national_result.generation)
        )
        same_time += int(np.count_nonzero(local_finite & national_finite & ~differs))
        faster_outside += int(np.count_nonzero(faster_external_mask))
        lost += int(np.count_nonzero(lost_mask))
        slower += int(np.count_nonzero(slow_mask))
        inside_mismatch += int(np.count_nonzero(inside_mask))
        if np.any(slow_mask):
            largest_slowdown = max(
                largest_slowdown,
                float(np.max(national_times[slow_mask] - area_times[slow_mask])),
            )
        for mask, label in (
            (lost_mask, "lost"),
            (slow_mask, "slower"),
            (inside_mask, "different_inside_area"),
        ):
            for index in np.flatnonzero(mask)[:5]:
                if len(failures) >= 100:
                    break
                failures.append(
                    f"{label}: {int(origin)}->{int(destinations[index])}, "
                    f"area={area_times[index]:.9g}, "
                    f"national={national_times[index]:.9g}"
                )
    return AreaComparison(
        pairs=len(origins) * len(destinations),
        area_reachable=area_reachable,
        national_reachable=national_reachable,
        same_time=same_time,
        faster_outside_area=faster_outside,
        slower=slower,
        lost_reachability=lost,
        different_time_inside_area=inside_mismatch,
        largest_slowdown_s=largest_slowdown,
        failures=tuple(failures),
    )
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


def _optional_cell_indices(
    graph: CSRGraph, nodes: pa.Table, cells: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    """Map available cell nodes; absent cells receive index -1."""
    ordered = _ordered_nodes(graph, nodes)
    cell_rows = ordered.filter(pc.equal(ordered.column("kind"), "cell"))
    cell_ids = np.asarray(cell_rows.column("cell_id").to_numpy(), dtype=np.int64)
    order = np.argsort(cell_ids)
    cell_ids = cell_ids[order]
    if len(cell_ids) != len(np.unique(cell_ids)):
        raise ValueError("combined graph contains duplicate cell IDs")
    positions = np.searchsorted(cell_ids, cells)
    valid = positions < len(cell_ids)
    found = valid.copy()
    found[valid] &= cell_ids[positions[valid]] == cells[valid]
    indices = np.full(len(cells), -1, dtype=np.int32)
    node_indices = np.asarray(
        cell_rows.column("index").to_numpy(), dtype=np.int64
    )[order]
    indices[found] = node_indices[positions[found]].astype(np.int32)
    return indices, found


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


def _literal_path(path: Path) -> str:
    return "'" + str(path.resolve()).replace("\\", "/").replace("'", "''") + "'"


def _population_label(population: float) -> str:
    if not np.isfinite(population) or population < 0:
        raise ValueError("component population must be finite and non-negative")
    return "<50" if population < 50 else f"{population:,.1f}"


def _read_area_layer(
    connection: duckdb.DuckDBPyConnection,
    name: str,
    paths: list[Path],
    columns: tuple[str, ...],
    keys: tuple[str, ...],
    value_columns: tuple[str, ...],
    scope: str,
) -> pa.Table:
    """Read, conflict-check and de-duplicate one area-scoped national layer."""
    if not paths or any(not path.is_file() for path in paths):
        raise FileNotFoundError(f"{name} area layer is missing")
    sources = ", ".join(_literal_path(path) for path in paths)
    selected = ", ".join(f'l."{column}"' for column in columns)
    connection.execute(f"""
        CREATE OR REPLACE TEMP TABLE _check_{name} AS
        SELECT {selected}
        FROM read_parquet([{sources}], union_by_name=true) l
        WHERE {scope}
    """)
    key_sql = ", ".join(f'"{column}"' for column in keys)
    values_sql = ", ".join(f'"{column}"' for column in value_columns)
    columns_sql = ", ".join(f'"{column}"' for column in columns)
    conflicts = connection.execute(f"""
        SELECT count(*) FROM (
            SELECT {key_sql}
            FROM _check_{name}
            GROUP BY {key_sql}
            HAVING count(DISTINCT ({values_sql})) > 1
        )
    """).fetchone()[0]
    if conflicts:
        raise ValueError(f"{conflicts} conflicting {name} rows across area outputs")
    return connection.execute(
        f"SELECT DISTINCT {columns_sql} FROM _check_{name}"
    ).to_arrow_table()


def _build_area_graph(
    state: int,
    department: str,
    *,
    root: Path,
    departments: Sequence[str] | None = None,
    area_cells: np.ndarray,
    area_trunk_ids: np.ndarray,
    reference_mass_kg: float,
    bike_mass_kg: float,
) -> tuple[CSRGraph, pa.Table]:
    """Assemble a local graph from independently stored area-owned layers."""
    from mobgrid.layers.national_car_graph import (
        build_national_car_graph,
        validate_unique_keys,
    )

    pilot = load_pilot_config(root / "config" / "pilot.yaml")
    network = load_network_config(root / "config" / "network.yaml")
    settings = network.gridgraph
    weights = (
        "time_ff_s", "distance_m",
        *(
            f"time_{period}_s"
            for period in sorted(car_period_files(network, "national"))
        ),
    )
    grid_paths: list[Path] = []
    connector_paths: list[Path] = []
    bridge_paths: list[Path] = []
    codes = metropolitan_departments() if departments is None else departments
    for code in codes:
        spec = resolve_area(f"d{code}", root)
        area_root_path = area_root(spec, root)
        base = (
            area_root_path / pilot.paths["base"] / "network"
            / str(state) / "national"
        )
        interim = (
            area_root_path / pilot.paths["interim"] / "network"
            / str(state) / "national"
        )
        grid = base / settings.car_grid_edges_pattern
        connector = base / settings.trunk_connectors_block5_transit_pattern
        bridge = base / settings.trunk_bridges_pattern
        _check_marker(interim / settings.car_grid_checkpoint_pattern, [
            grid,
            base / settings.car_grid_splits_pattern,
            base / settings.car_grid_unreached_pattern,
        ])
        _check_marker(
            interim / settings.trunk_connector_checkpoint_block5_transit_pattern,
            [
                connector,
                base / settings.trunk_connector_unreached_block5_transit_pattern,
            ],
        )
        _check_marker(interim / settings.trunk_connector_checkpoint_pattern, [
            base / settings.trunk_connectors_pattern,
            base / settings.trunk_connector_unreached_pattern,
            bridge,
        ])
        grid_paths.append(grid)
        connector_paths.append(connector)
        bridge_paths.append(bridge)
    spec = resolve_area(f"d{department}", root)
    area_base = (
        area_root(spec, root) / pilot.paths["base"] / "network"
        / str(state) / "national"
    )
    links_path = area_base / settings.trunk_links_pattern
    trunk_nodes_path = area_base / settings.trunk_nodes_pattern
    _check_marker(
        area_base / settings.trunk_checkpoint_pattern,
        [links_path, trunk_nodes_path],
    )
    points = pq.ParquetFile(
        area_base / settings.points_1000m_pattern
    ).read(columns=["cell_id", "node_id"])
    points = points.filter(points["node_id"].is_valid()).select(["cell_id"])
    local_cells = pa.table({
        "cell_id": pa.array(np.unique(area_cells), type=pa.int64())
    })
    local_trunks = pa.table({
        "node_id": pa.array(np.unique(area_trunk_ids), type=pa.int64())
    })
    with open_connection() as connection:
        connection.register("_check_cells", local_cells)
        connection.register("_check_trunks", local_trunks)
        grid = _read_area_layer(
            connection, "grid", grid_paths,
            ("from_cell", "to_cell", *weights),
            ("from_cell", "to_cell"), weights,
            "EXISTS (SELECT 1 FROM _check_cells c "
            "WHERE c.cell_id = l.from_cell) AND "
            "EXISTS (SELECT 1 FROM _check_cells c "
            "WHERE c.cell_id = l.to_cell)",
        )
        connectors = _read_area_layer(
            connection, "connectors", connector_paths,
            ("cell_id", "node_id", "direction", *weights),
            ("cell_id", "node_id", "direction"), weights,
            "EXISTS (SELECT 1 FROM _check_cells c "
            "WHERE c.cell_id = l.cell_id) AND "
            "EXISTS (SELECT 1 FROM _check_trunks n "
            "WHERE n.node_id = l.node_id)",
        )
        bridges = _read_area_layer(
            connection, "bridges", bridge_paths,
            ("from_node_id", "to_node_id", *weights),
            ("from_node_id", "to_node_id"), weights,
            "EXISTS (SELECT 1 FROM _check_trunks n "
            "WHERE n.node_id = l.from_node_id) AND "
            "EXISTS (SELECT 1 FROM _check_trunks n "
            "WHERE n.node_id = l.to_node_id)",
        )
    links = pq.ParquetFile(links_path).read(
        columns=["from_node_id", "to_node_id", *weights]
    )
    trunk_nodes = pq.ParquetFile(trunk_nodes_path).read(columns=["node_id"])
    validate_unique_keys(grid, ("from_cell", "to_cell"))
    validate_unique_keys(links, ("from_node_id", "to_node_id"))
    validate_unique_keys(connectors, ("cell_id", "node_id", "direction"))
    validate_unique_keys(bridges, ("from_node_id", "to_node_id"))
    graph, nodes = build_national_car_graph(
        points,
        pa.table({"cell_id": pa.array([], type=pa.int64())}),
        trunk_nodes,
        grid,
        links,
        connectors,
        bridges,
        periods=tuple(sorted(car_period_files(network, "national"))),
        reference_mass_kg=reference_mass_kg,
        bike_mass_kg=bike_mass_kg,
    )
    return graph, nodes


def _area_node_mask(
    graph: CSRGraph,
    nodes: pa.Table,
    area_cells: np.ndarray,
    area_trunk_ids: np.ndarray,
) -> np.ndarray:
    """Mark national graph nodes belonging to the department's 20 km network."""
    ordered = _ordered_nodes(graph, nodes)
    cell_ids = np.asarray(
        pc.fill_null(ordered["cell_id"], -1).to_numpy(), dtype=np.int64
    )
    trunk_ids = np.asarray(
        pc.fill_null(ordered["node_id"], -1).to_numpy(), dtype=np.int64
    )
    kinds = np.asarray(ordered["kind"].to_numpy(), dtype=object)
    return (
        ((kinds == "cell") & np.isin(cell_ids, area_cells))
        | ((kinds == "trunk") & np.isin(trunk_ids, area_trunk_ids))
    )


def check_area(
    state: int,
    department: str,
    *,
    origins: int = 500,
    root: Path = Path("."),
    input_root: Path | None = None,
    partial_departments: Sequence[str] | None = None,
) -> Path:
    """Compare 500 resident origins to every cell in a 20 km area network."""
    if origins < 500:
        raise ValueError("the national graph check requires at least 500 origins")
    root = root.resolve()
    input_root = (input_root or root).resolve()
    pilot = load_pilot_config(input_root / "config" / "pilot.yaml")
    network = load_network_config(input_root / "config" / "network.yaml")
    od = load_od_config(input_root / "config" / "od.yaml")
    config = load_config(input_root)
    if state not in pilot.years or state not in network.states:
        raise ValueError(f"unsupported state: {state}")
    spec = resolve_area(f"d{department}", input_root)
    national = root / pilot.paths["base"] / "national" / str(state)
    area_base = (
        area_root(spec, input_root) / pilot.paths["base"] / "network"
        / str(state) / "national"
    )
    graph_path = national / config.graph_file
    nodes_path = national / config.graph_nodes_file
    marker = national / config.graph_checkpoint
    _check_marker(marker, [
        graph_path, nodes_path, national / config.components_file,
    ])
    graph = load_graph(graph_path)
    graph_nodes = pq.ParquetFile(nodes_path).read()
    point_path = area_base / network.gridgraph.points_1000m_pattern
    trunk_path = area_base / network.gridgraph.trunk_nodes_pattern
    missing = [path for path in (point_path, trunk_path) if not path.is_file()]
    if missing:
        raise FileNotFoundError(
            f"{spec.name} 20 km area graph input missing: {missing[0]}"
        )
    points = pq.ParquetFile(point_path).read(
        columns=["cell_id", "node_id", "core", "residents"]
    )
    valid_node = points["node_id"].is_valid().to_numpy(zero_copy_only=False)
    core = _bool_column(points, "core")
    residents = _bool_column(points, "residents")
    local_points = points.filter(pa.array(valid_node))
    area_cells = np.asarray(
        local_points["cell_id"].to_numpy(), dtype=np.int64
    )
    resident_cells = np.asarray(
        points.filter(pa.array(valid_node & core & residents))["cell_id"].to_numpy(),
        dtype=np.int64,
    )
    if not len(area_cells) or len(area_cells) != len(np.unique(area_cells)):
        raise ValueError("20 km area points must be nonempty and unique")
    if len(resident_cells) < origins:
        raise ValueError(
            f"{spec.name} has {len(resident_cells)} resident origins; "
            f"{origins} are required"
        )
    origin_cells = resident_cells[
        np.linspace(0, len(resident_cells) - 1, origins, dtype=np.int64)
    ]
    national_ordered = _ordered_nodes(graph, graph_nodes)
    destinations = np.asarray(
        national_ordered.filter(pc.equal(national_ordered["kind"], "cell"))[
            "cell_id"
        ].to_numpy(),
        dtype=np.int64,
    )
    destinations = np.unique(destinations)
    if partial_departments is not None:
        if (
            not partial_departments
            or len(partial_departments) != len(set(partial_departments))
        ):
            raise ValueError("partial departments must be nonempty and unique")
        scope_cells = []
        for code in partial_departments:
            scope = resolve_area(f"d{code}", input_root)
            path = (
                area_root(scope, input_root) / pilot.paths["base"] / "network"
                / str(state) / "national" / network.gridgraph.points_1000m_pattern
            )
            if not path.is_file():
                raise FileNotFoundError(f"partial graph point input missing: {path}")
            scoped = pq.ParquetFile(path).read(columns=["cell_id", "node_id"])
            scope_cells.extend(
                scoped.filter(scoped["node_id"].is_valid())["cell_id"].to_pylist()
            )
        destinations = np.intersect1d(
            destinations, np.asarray(scope_cells, dtype=np.int64)
        )
    trunk_table = pq.ParquetFile(trunk_path).read(columns=["node_id"])
    if trunk_table["node_id"].null_count:
        raise ValueError("area trunk node IDs must not be null")
    area_trunk_nodes = np.asarray(trunk_table["node_id"].to_numpy(), dtype=np.int64)
    if len(area_trunk_nodes) != len(np.unique(area_trunk_nodes)):
        raise ValueError("area trunk node IDs must be unique")

    area_graph, area_nodes = _build_area_graph(
        state,
        department,
        root=input_root,
        departments=partial_departments,
        area_cells=area_cells,
        area_trunk_ids=area_trunk_nodes,
        reference_mass_kg=graph.reference_mass_kg,
        bike_mass_kg=graph.bike_mass_kg,
    )
    area_mask = _area_node_mask(
        graph, graph_nodes, area_cells, area_trunk_nodes
    )
    logs = root / network.gridgraph.car_grid_log_directory
    logs.mkdir(parents=True, exist_ok=True)
    summary = logs / (
        f"{date.today()}_car_graph_national_area_check_{department}_{state}_summary.md"
    )
    details: list[str] = []
    failures: list[str] = []
    started = time.perf_counter()
    status = "failed"
    partial_scope = (
        "- Scope: partial rehearsal ("
        f"{', '.join(f'd{code}' for code in partial_departments)}).\n"
        if partial_departments is not None else ""
    )
    try:
        for weight in ("time_ff_s", f"time_{od.atlas_car_period}_s"):
            result = compare_area_graphs(
                area_graph, area_nodes, graph, graph_nodes,
                origin_cells, destinations, weight=weight,
                national_area_mask=area_mask,
            )
            details.extend([
                f"## {weight}",
                f"- Origins x all national destination cells: {len(origin_cells):,} x "
                f"{len(destinations):,} = {result.pairs:,}",
                f"- Reachable area/national pairs: {result.area_reachable:,} / "
                f"{result.national_reachable:,}",
                f"- Identical times: {result.same_time:,}",
                f"- Faster national paths leaving area: "
                f"{result.faster_outside_area:,}",
                f"- Slower national pairs: {result.slower:,}",
                f"- Lost reachability: {result.lost_reachability:,}",
                f"- Different times on national paths inside area: "
                f"{result.different_time_inside_area:,}",
                f"- Largest slowdown: {result.largest_slowdown_s:.9g} s",
                "",
            ])
            failures.extend(result.failures)
            if (
                result.slower
                or result.lost_reachability
                or result.different_time_inside_area
            ):
                failures.append(
                    f"{weight}: pair invariants failed "
                    f"(slower={result.slower}, "
                    f"lost={result.lost_reachability}, "
                    f"inside-area mismatch={result.different_time_inside_area})"
                )
        status = "failed" if failures else "complete"
    finally:
        elapsed = time.perf_counter() - started
        summary.write_text(
            f"# National car graph check: {spec.name}, {state}\n\n"
            f"- Status: {status}\n"
            f"{partial_scope}"
            "- Area reference: independently assembled from the area's trunk links "
            "and all checkpointed area-owned grid, connector and bridge layers "
            "whose endpoints lie in its 20 km network.\n"
            f"- Sample: {len(origin_cells):,} resident core origins x "
            f"{len(destinations):,} area destination cells.\n"
            + "\n".join(details)
            + "\n## Failures\n\n"
            + ("\n".join(f"- {item}" for item in failures) if failures else "- None")
            + f"\n\n- Seconds: {elapsed:.3f}\n",
            encoding="utf-8",
        )
    if failures:
        raise ValueError(f"national car graph check failed; see {summary}")
    return summary


def report_inhabited_components(
    state: int,
    *,
    root: Path = Path("."),
    input_root: Path | None = None,
    departments: Sequence[str] | None = None,
    scenario: str = "baseline",
    output: Path | None = None,
) -> Path:
    """Report each non-largest SCC with inhabited core origins, by department."""
    root = root.resolve()
    input_root = (input_root or root).resolve()
    pilot = load_pilot_config(input_root / "config" / "pilot.yaml")
    network = load_network_config(input_root / "config" / "network.yaml")
    config = load_config(input_root)
    if state not in pilot.years or state not in network.states:
        raise ValueError(f"unsupported state: {state}")
    if scenario not in ("baseline", "cap45"):
        raise ValueError("component-report scenario must be baseline or cap45")
    national = root / pilot.paths["base"] / "national" / str(state)
    if scenario == "cap45":
        national = national / "scenario=cap45"
    component_path = national / config.components_file
    component_marker = national / config.graph_checkpoint
    _check_marker(component_marker, [
        national / config.graph_file, national / config.graph_nodes_file,
        component_path,
    ])
    input_national = (
        input_root / pilot.paths["base"] / "national" / str(state)
    )
    origin_path = input_national / "origins_1km.parquet"
    point_paths = []
    point_selects = []
    codes = tuple(
        metropolitan_departments() if departments is None else departments
    )
    if not codes or len(codes) != len(set(codes)):
        raise ValueError("component-report departments must be nonempty and unique")
    for department in codes:
        spec = resolve_area(f"d{department}", input_root)
        path = (
            area_root(spec, input_root) / pilot.paths["base"] / "network"
            / str(state) / "national" / "core"
            / network.gridgraph.points_1000m_pattern
        )
        point_paths.append(path)
        point_selects.append(
            f"SELECT '{department}' AS department, cell_id "
            f"FROM read_parquet({_literal_path(path)}) "
            "WHERE core AND residents AND node_id IS NOT NULL"
        )
    missing = [
        path for path in (component_path, origin_path, *point_paths)
        if not path.is_file()
    ]
    if missing:
        raise FileNotFoundError(f"component report input missing: {missing[0]}")
    output_path = output or (
        root / network.gridgraph.car_grid_log_directory
        / f"{date.today()}_national_car_components_{scenario}_{state}.md"
    )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    union = "\nUNION ALL\n".join(point_selects)
    with open_connection() as connection:
        connection.execute(f"CREATE TEMP VIEW resident_cells AS {union}")
        duplicate_cells = connection.execute("""
            SELECT count(*) FROM (
                SELECT cell_id FROM resident_cells
                GROUP BY cell_id HAVING count(*) > 1
            )
        """).fetchone()[0]
        if duplicate_cells:
            raise ValueError(f"{duplicate_cells} resident cells have multiple owners")
        invalid_population = connection.execute(f"""
            SELECT count(*) FROM resident_cells p
            LEFT JOIN read_parquet({_literal_path(origin_path)}) o USING (cell_id)
            WHERE o.cell_id IS NULL OR o.individuals IS NULL
               OR NOT isfinite(o.individuals::DOUBLE) OR o.individuals <= 0
        """).fetchone()[0]
        if invalid_population:
            raise ValueError(
                f"{invalid_population} resident cells lack valid population"
            )
        largest = connection.execute(f"""
            SELECT component FROM read_parquet({_literal_path(component_path)})
            GROUP BY component
            ORDER BY max(component_size) DESC, component
            LIMIT 1
        """).fetchone()
        if largest is None:
            raise ValueError("national car graph has no components")
        connection.execute(f"""
            CREATE TEMP VIEW component_population AS
            SELECT p.department, c.component,
                   sum(o.individuals)::DOUBLE AS population
            FROM resident_cells p
            JOIN read_parquet({_literal_path(origin_path)}) o USING (cell_id)
            JOIN read_parquet({_literal_path(component_path)}) c
              ON c.kind = 'cell' AND c.cell_id = p.cell_id
            WHERE o.individuals > 0 AND c.component <> {int(largest[0])}
            GROUP BY p.department, c.component
        """)
        unmatched = connection.execute(f"""
            SELECT count(*) FROM resident_cells p
            LEFT JOIN read_parquet({_literal_path(component_path)}) c
              ON c.kind = 'cell' AND c.cell_id = p.cell_id
            WHERE c.cell_id IS NULL
        """).fetchone()[0]
        if unmatched:
            raise ValueError(
                f"{unmatched} inhabited core cells are absent from component map"
            )
        rows = connection.execute("""
            SELECT department, component, population
            FROM component_population
            WHERE population > 0
            ORDER BY department, population DESC, component
        """).fetchall()
    lines = [
        f"# Inhabited components outside the largest: {scenario}, {state}",
        "",
        *(
            [
                "- Scope: partial rehearsal ("
                f"{', '.join(f'd{code}' for code in codes)}).",
                "",
            ]
            if departments is not None else []
        ),
        f"- Largest component ID: {int(largest[0])}",
        f"- Components reported: {len(rows)} department/component rows",
        "",
        "| Department | Component | Population |",
        "|---|---:|---:|",
    ]
    for department, component, population in rows:
        lines.append(
            f"| {department} | {int(component)} | "
            f"{_population_label(float(population))} |"
        )
    if not rows:
        lines.append("| - | - | - |")
    lines.extend([
        "",
        "Population counts below 50 are suppressed. Every row is a non-largest "
        "strongly connected component containing inhabited core cells.",
        "",
    ])
    output_path.write_text("\n".join(lines), encoding="utf-8")
    return output_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=int, required=True)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument(
        "--department", choices=metropolitan_departments(),
        help="compare national and department-halo car graphs",
    )
    parser.add_argument("--origins", type=int, default=500)
    parser.add_argument(
        "--components", action="store_true",
        help="write inhabited non-largest strong components",
    )
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    if args.components:
        result = report_inhabited_components(
            args.state, root=args.root, output=args.output
        )
        print(f"Component report: {result}")
    elif args.department is not None:
        result = check_area(
            args.state, args.department, origins=args.origins, root=args.root
        )
        print(f"National car area check: {result}")
    else:
        result = check_pilot(args.state, root=args.root)
        print(f"Gironde graph comparison: {result}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
