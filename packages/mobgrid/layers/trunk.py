"""Build and report the directed car-trunk layer (section 8.5)."""

from __future__ import annotations

import argparse
import inspect
import json
import tempfile
import time
from dataclasses import dataclass, replace
from datetime import date
from pathlib import Path
from typing import Literal, Mapping

import duckdb
import numpy as np
import numpy.typing as npt
import pyarrow as pa
import pyarrow.parquet as pq
from acquire.manifest import load_manifest
from common.config import load_pilot_config
from common.fileio import replace_with_retry
from common.grid import _CELL_ID_BASE
from landgrid.destinations import _create_boundary
from landgrid.nature.config import load_nature_config
from landgrid.nature.pipeline import _find_source
from landgrid.origins.fichiers_fonciers import load_origins_config
from numba import njit

from mobgrid.energy.rates import activity_rate_kj_per_min, load_energy_config
from mobgrid.graph.csr import (
    CAR_LOCAL_EDGE_PREDICATE_SQL,
    CAR_TRUNK_EDGE_PREDICATE_SQL,
    CSRGraph,
    build_csr_graph,
    csr_from_indexed_edges,
    graph_memory_bytes,
    load_graph,
    save_graph,
    validate_edge_cost_join,
)
from mobgrid.graph.dijkstra import SearchWorkspace, search
from mobgrid.layers.gridgraph import (
    _capacity_sql,
    _validate_lane_tags,
    checkpoint_matches,
    lanes_per_direction_sql,
    point_fingerprint,
    write_point_checkpoint,
)
from mobgrid.osm.config import (
    GridGraphConfig,
    NetworkConfig,
    car_period_files,
    load_network_config,
)
from mobgrid.osm.edges import _strongly_connected_components

_REQUIRED_PERIODS = {
    "am_school_term_weekday",
    "am_school_holiday_weekday",
    "interpeak_school_term_weekday",
    "interpeak_school_holiday_weekday",
    "pm_school_term_weekday",
    "pm_school_holiday_weekday",
}
_TRUNK_CAPACITY_CLASSES = (
    "motorway",
    "motorway_link",
    "motorroad_trunk",
    "motorroad_primary",
    "trunk_link",
)
ConnectorVariant = Literal["own_cell", "block5", "block5_transit"]


def _connector_variant(
    settings: GridGraphConfig, variant: ConnectorVariant | None
) -> ConnectorVariant:
    """Resolve the configured default and reject unsupported connector variants."""
    selected = variant or getattr(settings, "trunk_connector_neighbourhood", "own_cell")
    if selected not in ("own_cell", "block5", "block5_transit"):
        raise ValueError(f"unsupported trunk connector variant: {selected!r}")
    return selected


def _connector_patterns(
    settings: GridGraphConfig, variant: ConnectorVariant
) -> tuple[str, str, str]:
    if variant == "own_cell":
        return (
            settings.trunk_connectors_pattern,
            settings.trunk_connector_unreached_pattern,
            settings.trunk_connector_checkpoint_pattern,
        )
    if variant == "block5":
        return (
            settings.trunk_connectors_block5_pattern,
            settings.trunk_connector_unreached_block5_pattern,
            settings.trunk_connector_checkpoint_block5_pattern,
        )
    return (
        settings.trunk_connectors_block5_transit_pattern,
        settings.trunk_connector_unreached_block5_transit_pattern,
        settings.trunk_connector_checkpoint_block5_transit_pattern,
    )


def _combined_patterns(
    settings: GridGraphConfig, variant: ConnectorVariant
) -> tuple[str, str, str, str, str]:
    if variant == "own_cell":
        return (
            settings.combined_car_graph_pattern,
            settings.combined_car_nodes_pattern,
            settings.combined_car_outside_pattern,
            settings.combined_car_before_bridges_outside_pattern,
            settings.combined_car_checkpoint_pattern,
        )
    if variant == "block5":
        return (
            settings.combined_car_graph_block5_pattern,
            settings.combined_car_nodes_block5_pattern,
            settings.combined_car_outside_block5_pattern,
            settings.combined_car_before_bridges_outside_block5_pattern,
            settings.combined_car_checkpoint_block5_pattern,
        )
    return (
        settings.combined_car_graph_block5_transit_pattern,
        settings.combined_car_nodes_block5_transit_pattern,
        settings.combined_car_outside_block5_transit_pattern,
        settings.combined_car_before_bridges_outside_block5_transit_pattern,
        settings.combined_car_checkpoint_block5_transit_pattern,
    )


def _load_bridge_capacities(
    connection: duckdb.DuckDBPyConnection,
    graph: CSRGraph,
    split_edges: Path,
    source_edges: Path,
    original_costs: Path,
    capacities: Mapping[str, Mapping[str, float]],
) -> npt.NDArray[np.float64]:
    """Load directed local-edge capacities in vehicles/hour (sections 8.5, 12)."""
    if not np.all(np.diff(graph.member_offsets) == 1):
        raise ValueError("bridge searches require an uncontracted graph")
    _validate_lane_tags(connection, source_edges)
    members = graph.member_edge_rows
    connection.register("_bridge_members", pa.table({
        "position": np.arange(len(members), dtype=np.int64), "row_id": members,
    }))
    capacity = _capacity_sql(
        "d.highway", "d.lanes", "d.directions", "d.lanes_bus", "d.lanes_psv",
        "o.is_urban", capacities,
    )
    try:
        table = connection.execute(f"""
            WITH edges AS (
                SELECT row_number() OVER () - 1 AS row_id, edge_key
                FROM read_parquet('{_sql_path(split_edges)}')
            ),
            directions AS (
                SELECT *, count(*) OVER (
                    PARTITION BY regexp_replace(edge_key, ':car:[fr]$', '')
                ) AS directions
                FROM read_parquet('{_sql_path(source_edges)}') WHERE mode = 'car'
            )
            SELECT m.position, d.edge_key AS source_key, o.is_urban,
                   {capacity} AS capacity_vph
            FROM _bridge_members m
            LEFT JOIN edges e USING (row_id)
            LEFT JOIN directions d ON d.edge_key = split_part(e.edge_key, '#', 1)
            LEFT JOIN read_parquet('{_sql_path(original_costs)}') o
                ON o.edge_key = d.edge_key
            ORDER BY m.position
        """).to_arrow_table()
    finally:
        connection.unregister("_bridge_members")
    if (
        len(table) != len(members)
        or table.column("source_key").null_count
        or table.column("is_urban").null_count
        or not np.array_equal(
            table.column("position").to_numpy(), np.arange(len(members))
        )
    ):
        raise ValueError("bridge capacity joins are incomplete or duplicated")
    values = np.asarray(table.column("capacity_vph").to_numpy(), dtype=np.float64)
    if np.any(~np.isfinite(values) & ~np.isnan(values)) or np.any(values < 0):
        raise ValueError("invalid bridge edge capacities")
    return values


def _make_bridge_links(
    graph: CSRGraph,
    nodes: pa.Table,
    missing: pa.Table,
    period_edges: npt.NDArray[np.floating],
    capacity_vph: npt.NDArray[np.floating],
    cutoff_s: float,
    *,
    period_names: tuple[str, ...] | None = None,
) -> pa.Table:
    """Find exit-to-entry local bridge paths within cutoff seconds (section 8.5)."""
    periods = period_names or tuple(sorted(_REQUIRED_PERIODS))
    if (
        graph.mode != "car_local"
        or period_edges.shape != (len(graph.indices), len(periods))
        or capacity_vph.shape != (len(graph.indices),)
        or not np.isfinite(period_edges).all()
        or np.any(period_edges < 0)
        or np.any(~np.isfinite(capacity_vph) & ~np.isnan(capacity_vph))
        or np.any(capacity_vph < 0)
    ):
        raise ValueError("invalid bridge graph, periods or edge capacities")
    weights = dict(graph.weights)
    weights.update({
        f"time_{name}_s": period_edges[:, index]
        for index, name in enumerate(periods)
    })
    graph = replace(graph, weights=weights)
    names = ("distance_m", "energy_kj", *(f"time_{name}_s" for name in periods))
    workspace = SearchWorkspace(graph, names)
    boundaries = [row for row in nodes.to_pylist() if row["is_boundary"]]
    kinds = {int(row["node_id"]): row["kind"] for row in boundaries}
    if len(kinds) != len(boundaries) or any(
        kind not in ("entry", "exit", "both") for kind in kinds.values()
    ):
        raise ValueError("invalid or duplicate bridge boundary nodes")
    targets: dict[str, np.ndarray] = {}
    for direction, kind in (("exit", "entry"), ("entry", "exit")):
        ids = np.asarray(sorted(
            node_id for node_id, value in kinds.items() if value in (kind, "both")
        ), dtype=np.int64)
        positions = np.searchsorted(graph.node_ids, ids)
        valid = positions < len(graph.node_ids)
        valid[valid] &= graph.node_ids[positions[valid]] == ids[valid]
        targets[direction] = positions[valid]
    found: dict[tuple[int, int], dict[str, object]] = {}
    for item in missing.to_pylist():
        node_id, direction = int(item["node_id"]), item["direction"]
        if direction not in ("entry", "exit") or kinds.get(node_id) not in (
            direction, "both"
        ):
            raise ValueError(
                "missing connector direction disagrees with boundary nodes"
            )
        index = int(np.searchsorted(graph.node_ids, node_id))
        if (
            index >= len(graph.node_ids) or graph.node_ids[index] != node_id
            or not len(targets[direction])
        ):
            continue
        result = search(
            graph, workspace, np.array([index]), np.array([0.0]), cutoff_s,
            reverse=direction == "entry", target_nodes=targets[direction],
        )
        for target in targets[direction]:
            if target == index or workspace.settled_stamps[target] != result.generation:
                continue
            target_id = int(graph.node_ids[target])
            pair = (node_id, target_id) if direction == "exit" else (target_id, node_id)
            path = []
            cursor = int(target)
            while workspace.predecessor_node[cursor] >= 0:
                path.append(int(workspace.predecessor_edge[cursor]))
                cursor = int(workspace.predecessor_node[cursor])
            if not path:
                continue
            caps = capacity_vph[path]
            row: dict[str, object] = {
                "from_node_id": pair[0], "to_node_id": pair[1],
                "time_ff_s": float(workspace.times[target]),
                "capacity_vph": None if np.isnan(caps).any() else float(np.min(caps)),
                "classes": sorted({graph.road_classes[graph.road_class_ids[e]]
                                   for e in path}),
            }
            row.update({
                name: float(workspace.secondary[target, i])
                for i, name in enumerate(names)
            })
            previous = found.get(pair)
            if previous is None or float(row["time_ff_s"]) < float(
                previous["time_ff_s"]
            ):
                found[pair] = row
    schema = pa.schema([
        ("from_node_id", pa.int64()), ("to_node_id", pa.int64()),
        ("time_ff_s", pa.float32()),
        *((name, pa.float32()) for name in names),
        ("capacity_vph", pa.float32()), ("classes", pa.list_(pa.string())),
    ])
    return pa.Table.from_pylist([found[pair] for pair in sorted(found)], schema=schema)


def _make_combined_graph(
    points: pa.Table,
    nodes: pa.Table,
    grid: pa.Table,
    links: pa.Table,
    connectors: pa.Table,
    *,
    bridges: pa.Table | None = None,
    period_names: tuple[str, ...] | None = None,
    energy_kj_per_s: float,
    reference_mass_kg: float,
    bike_mass_kg: float,
) -> tuple[CSRGraph, pa.Table, pa.Table]:
    """Combine section 8.5 edges and identify nodes outside the largest SCC."""
    cells = np.sort(points.column("cell_id").to_numpy())
    trunk_ids = np.sort(nodes.column("node_id").to_numpy())
    if (
        not len(cells)
        or cells.dtype != np.int64
        or trunk_ids.dtype != np.int64
        or len(np.unique(cells)) != len(cells)
        or len(np.unique(trunk_ids)) != len(trunk_ids)
    ):
        raise ValueError("combined graph requires unique int64 cell and trunk IDs")

    def indices(
        table: pa.Table, column: str, keys: np.ndarray, offset: int
    ) -> np.ndarray:
        values = table.column(column)
        if values.null_count:
            raise ValueError(f"{column} contains null node IDs")
        raw = values.to_numpy()
        positions = np.searchsorted(keys, raw)
        if np.any(positions >= len(keys)) or np.any(keys[positions] != raw):
            raise ValueError(f"{column} contains unknown node IDs")
        return positions + offset

    count = len(cells)
    if bridges is None:
        bridges = links.slice(0, 0)
    grid_from = indices(grid, "from_cell", cells, 0)
    grid_to = indices(grid, "to_cell", cells, 0)
    link_from = indices(links, "from_node_id", trunk_ids, count)
    link_to = indices(links, "to_node_id", trunk_ids, count)
    bridge_from = indices(bridges, "from_node_id", trunk_ids, count)
    bridge_to = indices(bridges, "to_node_id", trunk_ids, count)
    cell_index = indices(connectors, "cell_id", cells, 0)
    node_index = indices(connectors, "node_id", trunk_ids, count)
    directions = np.asarray(connectors.column("direction").to_pylist())
    if np.any(~np.isin(directions, ("entry", "exit"))):
        raise ValueError("connector directions must be entry or exit")
    sources = np.concatenate((
        grid_from, link_from, np.where(directions == "entry", cell_index, node_index),
        bridge_from,
    ))
    targets = np.concatenate((
        grid_to, link_to, np.where(directions == "entry", node_index, cell_index),
        bridge_to,
    ))
    periods = period_names or tuple(sorted(_REQUIRED_PERIODS))
    weight_names = (
        "time_ff_s", "distance_m", "energy_kj",
        *(f"time_{name}_s" for name in periods),
    )
    weights: dict[str, np.ndarray] = {}
    for name in weight_names:
        arrays = []
        for table in (grid, links, connectors, bridges):
            if name == "energy_kj" and table is grid:
                array = table.column("time_ff_s").to_numpy() * energy_kj_per_s
            else:
                column = table.column(name)
                if column.null_count:
                    raise ValueError(f"combined {name} has null costs")
                array = column.to_numpy()
            if not np.isfinite(array).all() or np.any(array < 0):
                raise ValueError(f"combined {name} has invalid costs")
            arrays.append(array)
        weights[name] = np.concatenate(arrays)
    weights["time_s"] = weights["time_ff_s"]
    total = count + len(trunk_ids)
    graph = csr_from_indexed_edges(
        "combined_car", np.arange(total, dtype=np.int64), sources, targets, weights,
        reference_mass_kg=reference_mass_kg, bike_mass_kg=bike_mass_kg,
    )
    labels, sizes, components = _strongly_connected_components(
        graph.indptr, graph.indices.astype(np.int64), graph.reverse_indptr,
        graph.reverse_indices.astype(np.int64),
    )
    if not components:
        raise ValueError("combined graph has no strongly connected components")
    largest = int(np.argmax(sizes[:components]))
    table = pa.table({
        "index": pa.array(np.arange(total, dtype=np.int64)),
        "kind": pa.chunked_array([
            pa.array(["cell"] * count, type=pa.string()),
            pa.array(["trunk"] * len(trunk_ids), type=pa.string()),
        ]),
        "cell_id": pa.chunked_array([
            pa.array(cells), pa.nulls(len(trunk_ids), type=pa.int64()),
        ]),
        "node_id": pa.chunked_array([
            pa.nulls(count, type=pa.int64()), pa.array(trunk_ids),
        ]),
    })
    return graph, table, table.filter(pa.array(labels != largest))


def _load_connector_periods(
    connection: duckdb.DuckDBPyConnection,
    graph: CSRGraph,
    split_edges: Path,
    split_costs: Path,
    original_costs: Path,
    period_paths: Mapping[str, Path],
) -> npt.NDArray[np.float64]:
    """Apportion period seconds to each uncontracted local edge (section 8.5)."""
    periods = _validate_period_inputs(period_paths)
    if not np.all(np.diff(graph.member_offsets) == 1):
        raise ValueError("connector searches require an uncontracted graph")
    members = graph.member_edge_rows
    connection.register("_connector_members", pa.table({
        "position": np.arange(len(members), dtype=np.int64), "row_id": members,
    }))
    joins = "\n".join(
        f"LEFT JOIN read_parquet('{_sql_path(period_paths[name])}') p{i} "
        f"ON p{i}.edge_key = split_part(e.edge_key, '#', 1)"
        for i, name in enumerate(periods)
    )
    columns = ", ".join(f"p{i}.time_s AS p{i}" for i in range(len(periods)))
    try:
        table = connection.execute(f"""
            WITH edges AS (
                SELECT row_number() OVER () - 1 AS row_id, edge_key
                FROM read_parquet('{_sql_path(split_edges)}')
            )
            SELECT m.position, c.car_time_s AS split_time, c.length_m AS split_length,
                   o.car_time_s AS original_time, o.length_m AS original_length,
                   {columns}
            FROM _connector_members m
            LEFT JOIN edges e USING (row_id)
            LEFT JOIN read_parquet('{_sql_path(split_costs)}') c USING (edge_key)
            LEFT JOIN read_parquet('{_sql_path(original_costs)}') o
                ON o.edge_key = split_part(e.edge_key, '#', 1)
            {joins}
            ORDER BY m.position
        """).to_arrow_table()
    finally:
        connection.unregister("_connector_members")
    if (
        len(table) != len(members)
        or any(table.column(name).null_count for name in table.column_names)
        or not np.array_equal(
            table.column("position").to_numpy(), np.arange(len(members))
        )
    ):
        raise ValueError("connector period joins are incomplete or duplicated")
    split_time = table.column("split_time").to_numpy()
    split_length = table.column("split_length").to_numpy()
    original_time = table.column("original_time").to_numpy()
    original_length = table.column("original_length").to_numpy()
    values = np.column_stack([
        table.column(f"p{i}").to_numpy() for i in range(len(periods))
    ])
    if any(
        not np.isfinite(a).all() or np.any(a < 0)
        for a in (split_time, split_length, original_time, original_length, values)
    ):
        raise ValueError("connector period inputs contain invalid costs")
    if not np.allclose(split_time, graph.weights["time_s"], rtol=1e-6, atol=1e-5):
        raise ValueError("connector graph costs are misaligned with split edges")
    fraction = np.zeros(len(members), dtype=np.float64)
    timed = original_time > 0
    fraction[timed] = split_time[timed] / original_time[timed]
    measured = ~timed & (original_length > 0)
    fraction[measured] = split_length[measured] / original_length[measured]
    if np.any(~timed & ~measured & (
        (split_time != 0) | np.any(values != 0, axis=1)
    )):
        raise ValueError("cannot apportion period time to a zero-length edge")
    return values * fraction[:, None]


def _make_connectors(
    graph: CSRGraph,
    points: pa.Table,
    nodes: pa.Table,
    period_edges: npt.NDArray[np.floating],
    cutoff_s: float,
    *,
    neighbourhood: ConnectorVariant = "own_cell",
    period_names: tuple[str, ...] | None = None,
) -> tuple[pa.Table, pa.Table]:
    """Search local connector paths, minimising free-flow seconds (section 8.5)."""
    periods = period_names or tuple(sorted(_REQUIRED_PERIODS))
    if neighbourhood not in ("own_cell", "block5", "block5_transit"):
        raise ValueError(f"unsupported connector neighbourhood: {neighbourhood!r}")
    if (
        graph.mode != "car_local"
        or period_edges.shape != (len(graph.indices), len(periods))
    ):
        raise ValueError("car-local graph and aligned period weights required")
    if not np.isfinite(period_edges).all() or np.any(period_edges < 0):
        raise ValueError("period weights must be finite and non-negative")
    weights = dict(graph.weights)
    weights.update({
        f"time_{name}_s": period_edges[:, index]
        for index, name in enumerate(periods)
    })
    graph = replace(graph, weights=weights)
    names = ("distance_m", "energy_kj", *(f"time_{name}_s" for name in periods))
    workspace = SearchWorkspace(graph, names)
    points = points.filter(points.column("node_id").is_valid())
    point_cells = points.column("cell_id").to_numpy()
    point_nodes = points.column("node_id").to_numpy()
    if len(np.unique(point_cells)) != len(point_cells):
        raise ValueError("point cells must be unique")
    positions = np.searchsorted(graph.node_ids, point_nodes)
    if (
        np.any(positions >= len(graph.node_ids))
        or np.any(graph.node_ids[positions] != point_nodes)
    ):
        raise ValueError("car-local graph is missing point nodes")
    by_cell = {int(cell): index for index, cell in enumerate(point_cells)}
    rows: list[dict[str, object]] = []
    missing: list[dict[str, object]] = []
    for node in nodes.to_pylist():
        if not node["is_boundary"]:
            continue
        node_id = node["node_id"]
        kind = node["kind"]
        if kind not in ("entry", "exit", "both"):
            raise ValueError(f"boundary node {node_id} has invalid direction")
        directions = ("entry", "exit") if kind == "both" else (kind,)
        index = int(np.searchsorted(graph.node_ids, node_id))
        present = index < len(graph.node_ids) and graph.node_ids[index] == node_id
        cell = int(node["cell_1km_id"])
        north, east = divmod(cell, _CELL_ID_BASE)
        if neighbourhood == "own_cell" and cell in by_cell:
            candidates = [by_cell[cell]]
            method = "own_cell"
        else:
            radius = 1 if neighbourhood == "own_cell" else 2
            candidates = [
                by_cell[candidate]
                for dn in range(-radius, radius + 1)
                for de in range(-radius, radius + 1)
                if north + dn >= 0 and 0 <= east + de < _CELL_ID_BASE
                if (candidate := (north + dn) * _CELL_ID_BASE + east + de) in by_cell
            ]
            method = (
                "neighbour_cell" if neighbourhood == "own_cell" else "block5"
            )
        for direction in directions:
            reason = None
            if not present:
                reason = "missing_local_node"
            elif not candidates:
                reason = "no_point_in_neighbourhood"
            if reason:
                missing.append({
                    "node_id": node_id, "direction": direction, "reason": reason,
                })
                continue
            result = search(
                graph, workspace, np.array([index]), np.array([0.0]), cutoff_s,
                reverse=direction == "entry", target_nodes=positions[candidates],
            )
            reached = [
                candidate for candidate in candidates
                if workspace.settled_stamps[positions[candidate]] == result.generation
            ]
            if not reached:
                missing.append({
                    "node_id": node_id, "direction": direction,
                    "reason": "unreached_within_cutoff",
                })
                continue
            selected = (
                [min(reached, key=lambda item: (
                    workspace.times[positions[item]], point_cells[item]
                ))]
                if neighbourhood == "own_cell"
                else reached
            )
            for chosen in selected:
                target = positions[chosen]
                row: dict[str, object] = {
                    "cell_id": int(point_cells[chosen]), "node_id": node_id,
                    "direction": direction, "attach_method": method,
                    "time_ff_s": float(workspace.times[target]),
                }
                row.update({
                    name: float(workspace.secondary[target, i])
                    for i, name in enumerate(names)
                })
                if neighbourhood in ("block5", "block5_transit"):
                    target_north, target_east = divmod(
                        int(point_cells[chosen]), _CELL_ID_BASE
                    )
                    row["d_north"] = target_north - north
                    row["d_east"] = target_east - east
                rows.append(row)
    schema_fields = [
        ("cell_id", pa.int64()), ("node_id", pa.int64()),
        ("direction", pa.string()), ("attach_method", pa.string()),
        ("time_ff_s", pa.float32()),
        *((name, pa.float32()) for name in names),
    ]
    if neighbourhood in ("block5", "block5_transit"):
        schema_fields.extend((("d_north", pa.int8()), ("d_east", pa.int8())))
    schema = pa.schema(schema_fields)
    missing_schema = pa.schema([
        ("node_id", pa.int64()), ("direction", pa.string()), ("reason", pa.string())
    ])
    return pa.Table.from_pylist(rows, schema=schema), pa.Table.from_pylist(
        missing, schema=missing_schema
    )


@dataclass(frozen=True)
class TrunkInputs:
    """Resolved paths and settings for one state and area."""

    base: Path
    split_edges: Path
    split_costs: Path
    split_nodes: Path
    nodes: Path
    car_costs: Path
    period_costs: Mapping[str, Path]
    links: Path
    trunk_nodes: Path
    checkpoint: Path


@dataclass(frozen=True)
class TrunkBuildResult:
    """Output counts, partition check, timings and summary path."""

    status: str
    car_edge_count: int
    local_edge_count: int
    trunk_edge_count: int
    car_length_m: float
    local_length_m: float
    trunk_length_m: float
    link_count: int
    node_count: int
    boundary_count: int
    stage_seconds: tuple[tuple[str, float], ...]
    summary_path: Path


def _sql_path(path: str | Path) -> str:
    return str(Path(path).resolve()).replace("\\", "/").replace("'", "''")


def _sql_text(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _inputs(
    root: Path,
    state: int,
    area: str,
) -> tuple[TrunkInputs, NetworkConfig]:
    pilot = load_pilot_config(root / "config" / "pilot.yaml")
    network = load_network_config(root / "config" / "network.yaml")
    if state not in pilot.years or state not in network.states:
        raise ValueError(f"unsupported network state: {state}")
    if Path(area).name != area or area in {"", ".", ".."}:
        raise ValueError(f"invalid network area: {area!r}")

    settings = network.gridgraph
    base = root / pilot.paths["base"] / "network" / str(state) / area
    period_costs = {
        name: base / filename
        for name, filename in car_period_files(network, area).items()
    }
    inputs = TrunkInputs(
        base=base,
        split_edges=base / "_split" / "edges.parquet",
        split_costs=base / "_split" / "edge_costs.parquet",
        split_nodes=base / "_split" / "nodes_car.parquet",
        nodes=base / "nodes.parquet",
        car_costs=base / "car_costs.parquet",
        period_costs=period_costs,
        links=base / settings.trunk_links_pattern,
        trunk_nodes=base / settings.trunk_nodes_pattern,
        checkpoint=base / settings.trunk_checkpoint_pattern,
    )
    return inputs, network


def _validate_period_inputs(period_costs: Mapping[str, Path]) -> tuple[str, ...]:
    if not period_costs or not set(period_costs).issubset(_REQUIRED_PERIODS):
        raise ValueError(
            "trunk links require a nonempty configured subset of weekday periods"
        )
    if len(set(period_costs.values())) != len(period_costs):
        raise ValueError("car-cost period files must be distinct")
    return tuple(sorted(period_costs))


def _capacity_class_sql() -> str:
    return """CASE
        WHEN lower(e.highway) = 'motorway' THEN 'motorway'
        WHEN lower(e.highway) = 'motorway_link' THEN 'motorway_link'
        WHEN lower(e.highway) = 'trunk_link' THEN 'trunk_link'
        WHEN coalesce(e.motorroad, false)
             AND lower(e.highway) IN ('trunk', 'trunk_link')
            THEN 'motorroad_trunk'
        WHEN coalesce(e.motorroad, false)
             AND lower(e.highway) IN ('primary', 'primary_link')
            THEN 'motorroad_primary'
        ELSE NULL
    END"""


def _prepare_car_edges(
    connection: duckdb.DuckDBPyConnection,
    inputs: TrunkInputs,
    *,
    period_names: tuple[str, ...],
    capacities: Mapping[str, Mapping[str, float]],
    resolution_m: int,
    allow_empty: bool = False,
) -> tuple[tuple[int, float, int, float, int, float], pa.Table, pa.Table]:
    """Select the section 8.5 complement and attach SI edge costs and capacities."""
    missing_capacities = set(_TRUNK_CAPACITY_CLASSES) - set(capacities)
    if missing_capacities:
        raise ValueError(
            "trunk capacity settings are missing "
            f"{sorted(missing_capacities)}"
        )
    validate_edge_cost_join(
        connection, inputs.split_edges, inputs.split_costs
    )
    edges = _sql_path(inputs.split_edges)
    costs = _sql_path(inputs.split_costs)
    car_costs = _sql_path(inputs.car_costs)
    connection.execute(f"""
        CREATE OR REPLACE TEMP TABLE _trunk_car_edges AS
        SELECT e.edge_key, e.way_id, e.from_node_id, e.to_node_id,
               e.highway, e.motorroad, e.lanes, e.lanes_bus, e.lanes_psv,
               e.cell_1km_id, c.length_m AS distance_m
        FROM read_parquet('{edges}') e
        JOIN read_parquet('{costs}') c USING (edge_key)
        WHERE e.mode = 'car'
    """)
    duplicates = connection.execute("""
        SELECT count(*) - count(DISTINCT edge_key) FROM _trunk_car_edges
    """).fetchone()[0]
    if duplicates:
        raise ValueError(f"{duplicates} duplicate directed car edges in split input")

    stats = connection.execute(f"""
        SELECT count(*) AS car_count, sum(distance_m) AS car_length_m,
               count(*) FILTER (
                   WHERE {CAR_LOCAL_EDGE_PREDICATE_SQL}
               ) AS local_count,
               coalesce(sum(distance_m) FILTER (
                   WHERE {CAR_LOCAL_EDGE_PREDICATE_SQL}
               ), 0) AS local_length_m,
               count(*) FILTER (
                   WHERE {CAR_TRUNK_EDGE_PREDICATE_SQL}
               ) AS trunk_count,
               coalesce(sum(distance_m) FILTER (
                   WHERE {CAR_TRUNK_EDGE_PREDICATE_SQL}
               ), 0) AS trunk_length_m
        FROM _trunk_car_edges e
    """).fetchone()
    car_count, car_length, local_count, local_length, trunk_count, trunk_length = stats
    if car_count != local_count + trunk_count:
        raise ValueError("car-local and trunk edge counts do not partition car")
    if not np.isclose(
        car_length, local_length + trunk_length, rtol=1e-10, atol=1e-6
    ):
        raise ValueError("car-local and trunk lengths do not partition car")
    if not trunk_count and not allow_empty:
        raise ValueError("no directed trunk edges selected for this state and area")

    invalid_lanes = connection.execute(f"""
        SELECT count(*)
        FROM _trunk_car_edges e
        WHERE {CAR_TRUNK_EDGE_PREDICATE_SQL}
          AND (
            (e.lanes IS NOT NULL AND (
                try_cast(e.lanes AS DOUBLE) IS NULL
                OR NOT isfinite(try_cast(e.lanes AS DOUBLE))
                OR try_cast(e.lanes AS DOUBLE) < 0
            ))
            OR (e.lanes_bus IS NOT NULL AND (
                try_cast(e.lanes_bus AS DOUBLE) IS NULL
                OR NOT isfinite(try_cast(e.lanes_bus AS DOUBLE))
                OR try_cast(e.lanes_bus AS DOUBLE) < 0
            ))
            OR (e.lanes_psv IS NOT NULL AND (
                try_cast(e.lanes_psv AS DOUBLE) IS NULL
                OR NOT isfinite(try_cast(e.lanes_psv AS DOUBLE))
                OR try_cast(e.lanes_psv AS DOUBLE) < 0
            ))
          )
    """).fetchone()[0]
    if invalid_lanes:
        raise ValueError(f"{invalid_lanes} trunk edges have invalid lane tags")

    capacity_cases = " ".join(
        "WHEN "
        + _sql_text(name)
        + " THEN CASE WHEN e.is_urban "
        + f"THEN {float(values['urban'])} ELSE {float(values['rural'])} END"
        for name, values in sorted(capacities.items())
        if name in _TRUNK_CAPACITY_CLASSES
    )
    lane_sql = lanes_per_direction_sql(
        "e.highway", "e.direction_count", "e.lanes", "e.lanes_bus", "e.lanes_psv"
    )
    cap_class_sql = _capacity_class_sql()
    period_joins = "\n".join(
        f"LEFT JOIN read_parquet('{_sql_path(inputs.period_costs[name])}') p{i} "
        f"ON p{i}.edge_key = e.edge_key"
        for i, name in enumerate(period_names)
    )
    period_selects = ",\n".join(
        f"p{i}.time_s AS time_{name}_s" for i, name in enumerate(period_names)
    )
    connection.execute(f"""
        CREATE OR REPLACE TEMP TABLE _trunk_selected AS
        WITH directed AS (
            SELECT e.*,
                   count(*) OVER (
                       PARTITION BY regexp_replace(e.edge_key, ':car:[fr]$', '')
                   ) AS direction_count
            FROM _trunk_car_edges e
            WHERE {CAR_TRUNK_EDGE_PREDICATE_SQL}
        )
        SELECT row_number() OVER (ORDER BY e.edge_key) - 1 AS edge_row,
               e.edge_key, e.way_id, e.from_node_id, e.to_node_id,
               e.highway, e.motorroad, e.lanes, e.lanes_bus, e.lanes_psv,
               e.distance_m, c.car_time_s AS graph_time_s,
               cc.time_s AS time_ff_s, cc.is_urban,
               CAST({lane_sql} AS INTEGER) AS lanes_per_direction,
               ({cap_class_sql}) AS capacity_class,
               {period_selects}
        FROM directed e
        JOIN read_parquet('{costs}') c USING (edge_key)
        JOIN read_parquet('{car_costs}') cc USING (edge_key)
        {period_joins}
    """)
    missing_costs = connection.execute(f"""
        SELECT count(*)
        FROM _trunk_selected e
        WHERE e.time_ff_s IS NULL OR e.graph_time_s IS NULL
           OR e.distance_m IS NULL OR e.is_urban IS NULL
           OR { " OR ".join(f"e.time_{name}_s IS NULL" for name in period_names) }
    """).fetchone()[0]
    if missing_costs:
        raise ValueError(
            f"{missing_costs} selected trunk edges have missing costs or context"
        )
    selected_count = connection.execute(
        "SELECT count(*) FROM _trunk_selected"
    ).fetchone()[0]
    if selected_count != trunk_count:
        raise ValueError(
            "trunk cost joins changed the selected edge count: "
            f"{selected_count} rows for {trunk_count} selected edges"
        )
    invalid_costs = connection.execute(f"""
        SELECT count(*)
        FROM _trunk_selected e
        WHERE NOT isfinite(e.time_ff_s) OR e.time_ff_s < 0
           OR NOT isfinite(e.graph_time_s) OR e.graph_time_s < 0
           OR NOT isfinite(e.distance_m) OR e.distance_m < 0
           OR abs(e.time_ff_s - e.graph_time_s) > 1e-4
           OR {" OR ".join(
               f"NOT isfinite(e.time_{name}_s) OR e.time_{name}_s < 0"
               for name in period_names
           )}
    """).fetchone()[0]
    if invalid_costs:
        raise ValueError(
            f"{invalid_costs} selected trunk edges have invalid or stale costs"
        )
    unknown_capacity = connection.execute("""
        SELECT count(*) FROM _trunk_selected
        WHERE capacity_class IS NOT NULL AND capacity_class NOT IN (
            SELECT unnest(?)
        )
    """, [list(capacities)]).fetchone()[0]
    if unknown_capacity:
        raise ValueError(f"{unknown_capacity} trunk edges have unknown capacity class")

    table = connection.execute("""
        SELECT e.*,
               CAST(e.lanes_per_direction * CASE e.capacity_class
                   """ + capacity_cases + """
                   ELSE NULL END AS DOUBLE) AS capacity_vph
        FROM _trunk_selected e
        ORDER BY e.edge_row
    """).to_arrow_table()
    node_stats = _node_stats(connection, inputs, resolution_m=resolution_m)
    return (
        (
            int(car_count),
            float(car_length),
            int(local_count),
            float(local_length),
            int(trunk_count),
            float(trunk_length),
        ),
        table,
        node_stats,
    )


def _node_stats(
    connection: duckdb.DuckDBPyConnection,
    inputs: TrunkInputs,
    *,
    resolution_m: int,
) -> pa.Table:
    """Classify trunk nodes and assign their containing EPSG:3035 1 km cell."""
    nodes = _sql_path(inputs.nodes)
    split_nodes = _sql_path(inputs.split_nodes)
    connection.execute(f"""
        CREATE OR REPLACE TEMP TABLE _trunk_nodes_input AS
        SELECT node_id, x, y, tags FROM read_parquet('{nodes}')
        UNION ALL BY NAME
        SELECT node_id, x, y, tags FROM read_parquet('{split_nodes}')
    """)
    duplicate_nodes = connection.execute("""
        SELECT count(*) FROM (
            SELECT node_id FROM _trunk_nodes_input
            GROUP BY node_id HAVING count(*) > 1
        )
    """).fetchone()[0]
    if duplicate_nodes:
        raise ValueError(f"{duplicate_nodes} duplicate node IDs in trunk node inputs")
    missing_nodes = connection.execute("""
        SELECT count(*) FROM (
            SELECT from_node_id AS node_id FROM _trunk_selected
            UNION
            SELECT to_node_id AS node_id FROM _trunk_selected
        ) e
        LEFT JOIN _trunk_nodes_input n USING (node_id)
        WHERE n.node_id IS NULL OR n.x IS NULL OR n.y IS NULL
    """).fetchone()[0]
    if missing_nodes:
        raise ValueError(f"{missing_nodes} trunk nodes have no coordinates")

    connection.execute(f"""
        CREATE OR REPLACE TEMP TABLE _trunk_node_stats AS
        WITH trunk_node_ids AS (
            SELECT from_node_id AS node_id FROM _trunk_selected
            UNION
            SELECT to_node_id AS node_id FROM _trunk_selected
        ),
        trunk_degrees AS (
            SELECT from_node_id AS node_id, count(*) AS out_degree,
                   0::BIGINT AS in_degree
            FROM _trunk_selected GROUP BY from_node_id
            UNION ALL
            SELECT to_node_id AS node_id, 0::BIGINT AS out_degree,
                   count(*) AS in_degree
            FROM _trunk_selected GROUP BY to_node_id
        ),
        trunk_degree_totals AS (
            SELECT node_id, sum(out_degree)::BIGINT AS out_degree,
                   sum(in_degree)::BIGINT AS in_degree
            FROM trunk_degrees GROUP BY node_id
        ),
        local_directions AS (
            SELECT e.from_node_id AS node_id, TRUE AS local_out, FALSE AS local_in
            FROM _trunk_car_edges e
            WHERE {CAR_LOCAL_EDGE_PREDICATE_SQL}
            UNION ALL
            SELECT e.to_node_id AS node_id, FALSE AS local_out, TRUE AS local_in
            FROM _trunk_car_edges e
            WHERE {CAR_LOCAL_EDGE_PREDICATE_SQL}
        ),
        local_flags AS (
            SELECT node_id, bool_or(local_out) AS local_out,
                   bool_or(local_in) AS local_in
            FROM local_directions GROUP BY node_id
        ),
        annotated AS (
            SELECT i.node_id, n.x::DOUBLE AS x, n.y::DOUBLE AS y,
                   coalesce(d.in_degree, 0)::BIGINT AS in_degree,
                   coalesce(d.out_degree, 0)::BIGINT AS out_degree,
                   coalesce(l.local_in, FALSE) AS local_in,
                   coalesce(l.local_out, FALSE) AS local_out,
                   lower(coalesce(n.tags['highway'], '')) = 'traffic_signals'
                    OR (lower(coalesce(n.tags['highway'], '')) = 'crossing'
                        AND lower(coalesce(n.tags['crossing'], ''))
                            = 'traffic_signals') AS is_signal
            FROM trunk_node_ids i
            JOIN _trunk_nodes_input n USING (node_id)
            LEFT JOIN trunk_degree_totals d USING (node_id)
            LEFT JOIN local_flags l USING (node_id)
        )
        SELECT node_id, x, y, in_degree, out_degree,
               local_in, local_out, is_signal,
               local_in OR local_out AS is_boundary,
               CASE
                   WHEN local_in AND out_degree > 0
                        AND local_out AND in_degree > 0 THEN 'both'
                   WHEN local_in AND out_degree > 0 THEN 'entry'
                   WHEN local_out AND in_degree > 0 THEN 'exit'
                   ELSE NULL
               END AS kind,
               (floor(y / {resolution_m})::BIGINT * {_CELL_ID_BASE}
                    + floor(x / {resolution_m})::BIGINT) AS cell_1km_id
        FROM annotated
    """)
    impossible_boundary = connection.execute("""
        SELECT count(*) FROM _trunk_node_stats
        WHERE is_boundary AND kind IS NULL
    """).fetchone()[0]
    if impossible_boundary:
        raise ValueError(
            f"{impossible_boundary} boundary nodes have no directed entry or exit"
        )
    return connection.execute("""
        SELECT node_id, x, y, in_degree, out_degree, local_in, local_out,
               is_signal, is_boundary, kind, cell_1km_id
        FROM _trunk_node_stats
        ORDER BY node_id
    """).to_arrow_table()


@njit(cache=True)
def _promote_cycle_roots(
    indptr: npt.NDArray[np.int64],
    indices: npt.NDArray[np.int64],
    kept: npt.NDArray[np.bool_],
) -> bool:
    node_count = len(kept)
    for start in range(node_count):
        if kept[start]:
            continue
        current = start
        for _ in range(node_count + 1):
            if kept[current]:
                break
            if indptr[current + 1] - indptr[current] != 1:
                return False
            current = indices[indptr[current]]
            if current == start:
                kept[start] = True
                break
    return True


@njit(cache=True)
def _contract_directed_chains(
    indptr: npt.NDArray[np.int64],
    indices: npt.NDArray[np.int64],
    kept: npt.NDArray[np.bool_],
) -> tuple[
    npt.NDArray[np.int64],
    npt.NDArray[np.int64],
    npt.NDArray[np.int64],
    npt.NDArray[np.int64],
    int,
    bool,
]:
    edge_count = len(indices)
    node_count = len(indptr) - 1
    sources = np.empty(edge_count, dtype=np.int64)
    targets = np.empty(edge_count, dtype=np.int64)
    member_offsets = np.empty(edge_count + 1, dtype=np.int64)
    members = np.empty(edge_count, dtype=np.int64)
    link_count = 0
    member_count = 0
    for source in range(node_count):
        if not kept[source]:
            continue
        for first_edge in range(indptr[source], indptr[source + 1]):
            member_offsets[link_count] = member_count
            members[member_count] = first_edge
            member_count += 1
            target = indices[first_edge]
            traversed = 0
            while not kept[target]:
                if indptr[target + 1] - indptr[target] != 1:
                    return sources, targets, member_offsets, members, link_count, False
                next_edge = indptr[target]
                members[member_count] = next_edge
                member_count += 1
                target = indices[next_edge]
                traversed += 1
                if traversed > node_count:
                    return sources, targets, member_offsets, members, link_count, False
            sources[link_count] = source
            targets[link_count] = target
            link_count += 1
    member_offsets[link_count] = member_count
    return (
        sources,
        targets,
        member_offsets,
        members,
        link_count,
        member_count == edge_count,
    )


def _make_links(
    edge_table: pa.Table,
    node_table: pa.Table,
    *,
    period_names: tuple[str, ...],
    energy_kj_per_s: float,
) -> tuple[pa.Table, pa.Table]:
    """Contract directed chains, summing seconds, metres and kJ (section 8.5)."""
    edge_rows = np.asarray(
        edge_table.column("edge_row").to_numpy(zero_copy_only=False),
        dtype=np.int64,
    )
    from_ids = np.asarray(
        edge_table.column("from_node_id").to_numpy(zero_copy_only=False),
        dtype=np.int64,
    )
    to_ids = np.asarray(
        edge_table.column("to_node_id").to_numpy(zero_copy_only=False),
        dtype=np.int64,
    )
    node_ids = np.asarray(
        node_table.column("node_id").to_numpy(zero_copy_only=False),
        dtype=np.int64,
    )
    if not np.array_equal(edge_rows, np.arange(len(edge_rows), dtype=np.int64)):
        raise ValueError("trunk edge rows are not contiguous and ordered")
    source_indices = np.searchsorted(node_ids, from_ids)
    target_indices = np.searchsorted(node_ids, to_ids)
    if (
        np.any(source_indices >= len(node_ids))
        or np.any(target_indices >= len(node_ids))
        or not np.array_equal(node_ids[source_indices], from_ids)
        or not np.array_equal(node_ids[target_indices], to_ids)
    ):
        raise ValueError("trunk edges reference an unknown node")
    edge_order = np.lexsort((edge_rows, target_indices, source_indices))
    sorted_sources = source_indices[edge_order]
    sorted_targets = target_indices[edge_order]
    indptr = np.empty(len(node_ids) + 1, dtype=np.int64)
    indptr[0] = 0
    np.cumsum(
        np.bincount(sorted_sources, minlength=len(node_ids)),
        dtype=np.int64,
        out=indptr[1:],
    )
    incoming = np.bincount(sorted_targets, minlength=len(node_ids))
    outgoing = np.diff(indptr)
    boundary = np.asarray(
        node_table.column("is_boundary").to_numpy(zero_copy_only=False),
        dtype=np.bool_,
    )
    signals = np.asarray(
        node_table.column("is_signal").to_numpy(zero_copy_only=False),
        dtype=np.bool_,
    )
    kept = boundary | signals | (incoming != 1) | (outgoing != 1)
    if not _promote_cycle_roots(indptr, sorted_targets, kept):
        raise RuntimeError("an unkept trunk node has no unique outgoing edge")
    (
        link_sources,
        link_targets,
        member_offsets,
        members,
        link_count,
        complete,
    ) = _contract_directed_chains(indptr, sorted_targets, kept)
    if not complete:
        raise RuntimeError("directed trunk contraction did not account for every edge")

    member_rows = edge_rows[edge_order[members[: member_offsets[link_count]]]]
    member_counts = np.diff(member_offsets[: link_count + 1])
    connection = duckdb.connect()
    try:
        connection.register("_trunk_selected", edge_table)
        connection.register(
            "_trunk_members",
            pa.table(
                {
                    "link_id": pa.array(
                        np.repeat(np.arange(link_count, dtype=np.int64), member_counts)
                    ),
                    "edge_row": pa.array(member_rows, type=pa.int64()),
                }
            ),
        )
        endpoints = pa.table(
            {
                "link_id": pa.array(np.arange(link_count, dtype=np.int64)),
                "from_node_id": pa.array(node_ids[link_sources[:link_count]]),
                "to_node_id": pa.array(node_ids[link_targets[:link_count]]),
            }
        )
        connection.register("_trunk_endpoints", endpoints)
        period_sums = ",\n".join(
            f"sum(time_{name}_s)::FLOAT AS time_{name}_s"
            for name in period_names
        )
        capacity_case = (
            "CASE WHEN count(capacity_vph) = count(*) "
            "THEN min(capacity_vph)::FLOAT ELSE NULL END AS capacity_vph"
        )
        period_link_selects = ", ".join(
            f"v.time_{name}_s" for name in period_names
        )
        grouped = connection.execute(f"""
            WITH member_costs AS (
                SELECT m.link_id, e.*
                FROM _trunk_members m
                    JOIN _trunk_selected e USING (edge_row)
            ),
            link_values AS (
                SELECT link_id, count(*)::INTEGER AS n_edges,
                       sum(distance_m)::FLOAT AS distance_m,
                       sum(time_ff_s)::FLOAT AS time_ff_s,
                       sum(graph_time_s * {energy_kj_per_s!r})::FLOAT AS energy_kj,
                       {period_sums},
                       list(DISTINCT coalesce(highway, '(no highway)')
                            ORDER BY coalesce(highway, '(no highway)')) AS classes,
                       min(lanes_per_direction)::INTEGER AS lanes_min,
                       max(lanes_per_direction)::INTEGER AS lanes_max,
                       {capacity_case}
                FROM member_costs
                GROUP BY link_id
            ),
            class_times AS (
                SELECT link_id, coalesce(highway, '(no highway)') AS main_class,
                       sum(time_ff_s) AS class_time_s,
                       row_number() OVER (
                           PARTITION BY link_id
                           ORDER BY sum(time_ff_s) DESC,
                                    coalesce(highway, '(no highway)')
                       ) AS rank
                FROM member_costs
                GROUP BY link_id, coalesce(highway, '(no highway)')
            )
            SELECT p.link_id, p.from_node_id, p.to_node_id, v.n_edges,
                   v.distance_m, v.time_ff_s, v.energy_kj,
                   {period_link_selects},
                   v.classes, c.main_class, v.lanes_min, v.lanes_max,
                   v.capacity_vph
            FROM _trunk_endpoints p
            JOIN link_values v USING (link_id)
            JOIN class_times c USING (link_id)
            WHERE c.rank = 1
            ORDER BY p.link_id
        """).to_arrow_table()
    finally:
        connection.close()

    link_schema = pa.schema(
        [
            ("link_id", pa.int64()),
            ("from_node_id", pa.int64()),
            ("to_node_id", pa.int64()),
            ("n_edges", pa.int32()),
            ("distance_m", pa.float32()),
            ("time_ff_s", pa.float32()),
            ("energy_kj", pa.float32()),
            *[(f"time_{name}_s", pa.float32()) for name in period_names],
            ("classes", pa.list_(pa.string())),
            ("main_class", pa.string()),
            ("lanes_min", pa.int32()),
            ("lanes_max", pa.int32()),
            ("capacity_vph", pa.float32()),
        ]
    )
    links = grouped.cast(link_schema)
    kept_kinds = [
        kind
        for kind, keep in zip(node_table.column("kind").to_pylist(), kept)
        if keep
    ]
    node_output = pa.table(
        {
            "node_id": node_ids[kept],
            "x": node_table.column("x").to_numpy(zero_copy_only=False)[kept],
            "y": node_table.column("y").to_numpy(zero_copy_only=False)[kept],
            "kind": pa.array(kept_kinds, type=pa.string()),
            "is_boundary": boundary[kept],
            "cell_1km_id": node_table.column("cell_1km_id").to_numpy(
                zero_copy_only=False
            )[kept],
        }
    )
    return links, node_output


def _append_log(path: Path, line: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as stream:
        stream.write(line.rstrip() + "\n")


def _write_summary(
    path: Path,
    result: TrunkBuildResult,
    *,
    state: int,
    area: str,
) -> None:
    lines = [
        f"# Trunk links build: {state} / {area}",
        "",
        f"- Status: {result.status}",
        f"- Car edges: {result.car_edge_count:,}",
        f"- Local edges: {result.local_edge_count:,}",
        f"- Trunk edges: {result.trunk_edge_count:,}",
        f"- Car directed length: {result.car_length_m / 1000:.3f} km",
        f"- Local directed length: {result.local_length_m / 1000:.3f} km",
        f"- Trunk directed length: {result.trunk_length_m / 1000:.3f} km",
        f"- Trunk links: {result.link_count:,}",
        f"- Trunk nodes after contraction: {result.node_count:,}",
        f"- Boundary nodes: {result.boundary_count:,}",
        "",
        "## Timings",
        "",
        *(f"- {name}: {seconds:.3f} s" for name, seconds in result.stage_seconds),
        "",
    ]
    path.write_text("\n".join(lines), encoding="utf-8")


def _core_boundary_nodes(
    connection: duckdb.DuckDBPyConnection, nodes: pa.Table,
) -> pa.Table:
    """Select ramp nodes covered by the department boundary in EPSG:3035."""
    connection.register("_core_ramp_candidates", nodes)
    try:
        return connection.execute("""
            SELECT n.*
            FROM _core_ramp_candidates n
            WHERE n.is_boundary AND EXISTS (
                SELECT 1 FROM department_boundary d
                WHERE ST_Covers(d.geom, ST_Point(n.x, n.y))
            )
            ORDER BY n.node_id
        """).to_arrow_table()
    finally:
        connection.unregister("_core_ramp_candidates")


def run_trunk_connectors(
    state: int,
    area: str,
    *,
    variant: ConnectorVariant | None = None,
    core_only: bool = False,
    force: bool = False,
    root: Path = Path("."),
) -> tuple[str, Path]:
    """Build resumable directed local connectors in seconds, metres and kJ (8.5)."""
    started = time.perf_counter()
    root = root.resolve()
    inputs, network = _inputs(root, state, area)
    settings = network.gridgraph
    variant = _connector_variant(settings, variant)
    pilot = load_pilot_config(root / "config" / "pilot.yaml")
    points_path = inputs.base / settings.points_1000m_pattern
    original_costs = inputs.base / "edge_costs.parquet"
    source_edges = inputs.base / "edges.parquet"
    connectors_name, unreached_name, checkpoint_name = _connector_patterns(
        settings, variant
    )
    connectors_path = inputs.base / connectors_name
    unreached_path = inputs.base / unreached_name
    bridges_path = inputs.base / settings.trunk_bridges_pattern
    outputs = (connectors_path, unreached_path) + (
        (bridges_path,) if variant == "own_cell" else ()
    )
    interim = root / pilot.paths["interim"] / "network" / str(state) / area
    marker = interim / checkpoint_name
    source_paths = [
        inputs.split_edges, inputs.split_costs, original_costs, source_edges,
        inputs.trunk_nodes,
        points_path, *inputs.period_costs.values(),
        root / "config" / "network.yaml", root / "config" / "energy.yaml",
        root / "config" / "pilot.yaml",
    ]
    contours = None
    if core_only:
        manifest_path = root / "config" / "sources.yaml"
        nature_path = root / "config" / "nature.yaml"
        manifest = load_manifest(manifest_path)
        nature = load_nature_config(nature_path)
        contours = root / _find_source(manifest, nature.contours_source).local_path
        source_paths.extend((manifest_path, nature_path, contours))
    missing = [path for path in source_paths if not path.is_file()]
    if missing:
        raise FileNotFoundError(f"connector input is missing: {missing[0]}")
    fingerprint = point_fingerprint(
        [*source_paths, Path(__file__), Path(inspect.getfile(search)),
         Path(inspect.getfile(build_csr_graph))],
        ((
            f"connectors:{state}:{area}"
            if variant == "own_cell"
            else f"connectors:{state}:{area}:{variant}"
        ) + (":core" if core_only else "")).encode(),
    )
    log_dir = root / settings.car_grid_log_directory
    log_dir.mkdir(parents=True, exist_ok=True)
    suffix = "" if variant == "own_cell" else f"_{variant}"
    log = log_dir / f"{date.today()}_trunk_connectors_{state}_{area}{suffix}.log"
    summary = log_dir / (
        f"{date.today()}_trunk_connectors_{state}_{area}{suffix}_summary.md"
    )
    _append_log(
        log, f"Started {variant} connectors {state} {area} force={force}"
    )
    status = "failed"
    counts = (0, 0, 0)
    unknown_capacity = 0
    try:
        if not force and checkpoint_matches(marker, fingerprint, outputs):
            status = "skipped"
        else:
            energy = load_energy_config(root / "config" / "energy.yaml")
            rate = activity_rate_kj_per_min(
                energy.activity_rates["driving_free_flow"],
                energy.rate_set, energy.reference_mass_kg,
            ) / 60.0
            period_names = _validate_period_inputs(inputs.period_costs)
            with duckdb.connect() as connection:
                validate_edge_cost_join(
                    connection, inputs.split_edges, inputs.split_costs
                )
                graph = build_csr_graph(
                    connection, inputs.split_edges, inputs.split_costs, "car_local",
                    reference_mass_kg=energy.reference_mass_kg,
                    bike_mass_kg=energy.bike.bike_mass_kg,
                    car_energy_kj_per_s=rate,
                )
                period_edges = _load_connector_periods(
                    connection, graph, inputs.split_edges, inputs.split_costs,
                    original_costs, inputs.period_costs,
                )
                capacities = (
                    _load_bridge_capacities(
                        connection, graph, inputs.split_edges, source_edges,
                        original_costs, settings.capacity_per_lane_vph,
                    )
                    if variant == "own_cell"
                    else None
                )
            points = pq.read_table(points_path, columns=["cell_id", "node_id"])
            columns = ["node_id", "kind", "is_boundary", "cell_1km_id"]
            if core_only:
                columns.extend(("x", "y"))
            nodes = pq.read_table(inputs.trunk_nodes, columns=columns)
            if any(nodes.column(name).null_count for name in (
                "node_id", "is_boundary", "cell_1km_id"
            )):
                raise ValueError("trunk boundary metadata contains nulls")
            nodes = nodes.filter(nodes.column("is_boundary"))
            if not len(nodes) and not core_only:
                raise ValueError("no trunk boundary nodes")
            search_nodes = nodes
            if core_only:
                if contours is None:
                    raise ValueError("core boundary input is missing")
                with duckdb.connect() as connection:
                    connection.execute("LOAD spatial")
                    _create_boundary(connection, contours, pilot.department)
                    search_nodes = _core_boundary_nodes(connection, nodes)
            parts_dir = interim / settings.trunk_connector_parts_directory / fingerprint
            parts_dir.mkdir(parents=True, exist_ok=True)
            connector_parts: list[pa.Table] = []
            missing_parts: list[pa.Table] = []
            for start in range(
                0, max(1, len(search_nodes)), settings.trunk_connector_batch_size
            ):
                part = (
                    parts_dir / f"{start}_connectors.parquet",
                    parts_dir / f"{start}_unreached.parquet",
                )
                part_marker = parts_dir / f"{start}.json"
                part_fingerprint = f"{fingerprint}:{start}"
                if force or not checkpoint_matches(part_marker, part_fingerprint, part):
                    built = _make_connectors(
                        graph, points,
                        search_nodes.slice(start, settings.trunk_connector_batch_size),
                        period_edges, settings.trunk_connector_cutoff_s,
                        neighbourhood=variant,
                        period_names=period_names,
                    )
                    for table, path in zip(built, part, strict=True):
                        temporary = path.with_suffix(".tmp")
                        pq.write_table(table, temporary, compression="zstd")
                        replace_with_retry(temporary, path)
                    write_point_checkpoint(part_marker, part_fingerprint, part)
                    _append_log(log, f"Completed boundary batch starting {start}")
                connector_parts.append(pq.read_table(part[0]))
                missing_parts.append(pq.read_table(part[1]))
            missing_table = pa.concat_tables(missing_parts)
            bridge_table = None
            if variant == "own_cell":
                if capacities is None:
                    raise ValueError("own-cell bridges require local edge capacities")
                bridge_parts: list[pa.Table] = []
                starts = range(0, max(1, len(missing_table)),
                               settings.trunk_connector_batch_size)
                for start in starts:
                    part = parts_dir / f"{start}_bridges.parquet"
                    part_marker = parts_dir / f"{start}_bridges.json"
                    part_fingerprint = f"{fingerprint}:bridges:{start}"
                    if force or not checkpoint_matches(
                        part_marker, part_fingerprint, (part,)
                    ):
                        bridges = _make_bridge_links(
                            graph, nodes,
                            missing_table.slice(
                                start, settings.trunk_connector_batch_size
                            ),
                            period_edges, capacities, settings.trunk_bridge_cutoff_s,
                            period_names=period_names,
                        )
                        temporary = part.with_suffix(".tmp")
                        pq.write_table(bridges, temporary, compression="zstd")
                        replace_with_retry(temporary, part)
                        write_point_checkpoint(
                            part_marker, part_fingerprint, (part,)
                        )
                        _append_log(log, f"Completed boundary bridge batch {start}")
                    bridge_parts.append(pq.read_table(part))
                with duckdb.connect() as connection:
                    connection.register(
                        "_bridge_parts", pa.concat_tables(bridge_parts)
                    )
                    bridge_table = connection.execute("""
                        SELECT * EXCLUDE (rank)
                        FROM (
                            SELECT *, row_number() OVER (
                                PARTITION BY from_node_id, to_node_id
                                ORDER BY time_ff_s, distance_m, energy_kj, classes,
                                         capacity_vph NULLS LAST
                            ) AS rank
                            FROM _bridge_parts
                        )
                        WHERE rank = 1 ORDER BY from_node_id, to_node_id
                    """).to_arrow_table()
            with tempfile.TemporaryDirectory(
                prefix=".connectors-", dir=inputs.base
            ) as tmp:
                output_tables = [pa.concat_tables(connector_parts), missing_table]
                if bridge_table is not None:
                    output_tables.append(bridge_table)
                for tables, path in zip(output_tables, outputs, strict=True):
                    temporary = Path(tmp) / path.name
                    pq.write_table(
                        tables, temporary, compression="zstd"
                    )
                    replace_with_retry(temporary, path)
            write_point_checkpoint(marker, fingerprint, outputs)
            status = "written"
        connector_count = pq.ParquetFile(connectors_path).metadata.num_rows
        missing_count = pq.ParquetFile(unreached_path).metadata.num_rows
        bridge_count = (
            pq.ParquetFile(bridges_path).metadata.num_rows
            if bridges_path.is_file()
            else 0
        )
        counts = (connector_count, missing_count, bridge_count)
        if variant == "own_cell":
            unknown_capacity = pq.read_table(
                bridges_path, columns=["capacity_vph"]
            ).column("capacity_vph").null_count
        _append_log(log, f"{status}: {counts[0]} connectors; {counts[1]} missing; "
                    f"{counts[2]} shared bridges")
        if unknown_capacity:
            _append_log(
                log, f"WARNING: {unknown_capacity} bridges have unknown capacity"
            )
    except Exception as exc:
        status = "failed"
        _append_log(log, f"ERROR {type(exc).__name__}: {exc}")
        raise
    finally:
        summary.write_text(
            f"# Trunk connectors ({variant}): {state} / {area}\n\n"
            f"- Status: {status}\n"
            f"- Neighbourhood: {variant}\n"
            f"- Connectors: {counts[0]}\n- Missing directions: {counts[1]}\n"
            f"- Shared bridges: {counts[2]}\n"
            f"- Bridges with unknown capacity: {unknown_capacity}\n"
            f"- Total: {time.perf_counter() - started:.3f} s\n"
            f"- Inputs: {', '.join(str(path) for path in source_paths)}\n"
            f"- Warnings: see {log}\n"
            f"- Outputs: {', '.join(str(path) for path in outputs)}\n",
            encoding="utf-8",
        )
    return status, summary


def run_combined_car(
    state: int,
    area: str,
    *,
    variant: ConnectorVariant | None = None,
    force: bool = False,
    root: Path = Path("."),
) -> tuple[str, Path]:
    """Write the combined car CSR and nodes outside its largest SCC (section 8.5)."""
    started = time.perf_counter()
    root = root.resolve()
    inputs, network = _inputs(root, state, area)
    settings = network.gridgraph
    variant = _connector_variant(settings, variant)
    pilot = load_pilot_config(root / "config" / "pilot.yaml")
    points = inputs.base / settings.points_1000m_pattern
    grid = inputs.base / settings.car_grid_edges_pattern
    connectors_name = (
        settings.trunk_connectors_pattern
        if variant == "own_cell"
        else settings.trunk_connectors_block5_pattern
        if variant == "block5"
        else settings.trunk_connectors_block5_transit_pattern
    )
    connectors = inputs.base / connectors_name
    bridges = inputs.base / settings.trunk_bridges_pattern
    (
        graph_name, nodes_name, outside_name, before_name, checkpoint_name,
    ) = _combined_patterns(settings, variant)
    outputs = (
        inputs.base / "graph" / graph_name,
        inputs.base / nodes_name,
        inputs.base / outside_name,
        inputs.base / before_name,
    )
    interim = root / pilot.paths["interim"] / "network" / str(state) / area
    marker = interim / checkpoint_name
    source_paths = [
        points, inputs.trunk_nodes, grid, inputs.links, connectors, bridges,
        root / "config" / "network.yaml", root / "config" / "energy.yaml",
        root / "config" / "pilot.yaml",
    ]
    missing = [path for path in source_paths if not path.is_file()]
    if missing:
        raise FileNotFoundError(f"combined car input is missing: {missing[0]}")
    fingerprint = point_fingerprint(
        [*source_paths, Path(__file__), Path(inspect.getfile(csr_from_indexed_edges))],
        (
            f"combined:{state}:{area}"
            if variant == "own_cell"
            else f"combined:{state}:{area}:{variant}"
        ).encode(),
    )
    log_dir = root / settings.car_grid_log_directory
    log_dir.mkdir(parents=True, exist_ok=True)
    suffix = "" if variant == "own_cell" else f"_{variant}"
    log = log_dir / f"{date.today()}_trunk_combined_{state}_{area}{suffix}.log"
    summary = log_dir / (
        f"{date.today()}_trunk_combined_{state}_{area}{suffix}_summary.md"
    )
    _append_log(
        log, f"Started combined car ({variant}) {state} {area} force={force}"
    )
    status = "failed"
    detail = ""
    try:
        if not force and checkpoint_matches(marker, fingerprint, outputs):
            status = "skipped"
            graph = load_graph(outputs[0])
            node_table = pq.read_table(outputs[1])
            outside = pq.read_table(outputs[2])
        else:
            energy = load_energy_config(root / "config" / "energy.yaml")
            rate = activity_rate_kj_per_min(
                energy.activity_rates["driving_free_flow"],
                energy.rate_set, energy.reference_mass_kg,
            ) / 60.0
            point_table = pq.read_table(
                points, columns=["cell_id", "node_id"]
            )
            point_table = point_table.filter(
                point_table.column("node_id").is_valid()
            ).select(["cell_id"])
            tables = (
                point_table,
                pq.read_table(inputs.trunk_nodes, columns=["node_id"]),
                pq.read_table(grid), pq.read_table(inputs.links),
                pq.read_table(connectors),
            )
            options = dict(
                period_names=_validate_period_inputs(inputs.period_costs),
                energy_kj_per_s=rate, reference_mass_kg=energy.reference_mass_kg,
                bike_mass_kg=energy.bike.bike_mass_kg,
            )
            baseline, _, before_outside = _make_combined_graph(*tables, **options)
            del baseline
            graph, node_table, outside = _make_combined_graph(
                *tables, bridges=pq.read_table(bridges), **options
            )
            outputs[0].parent.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(
                prefix=".combined-", dir=inputs.base
            ) as tmp:
                temporary_graph = Path(tmp) / outputs[0].name
                save_graph(graph, temporary_graph)
                temporary_nodes = Path(tmp) / outputs[1].name
                temporary_outside = Path(tmp) / outputs[2].name
                temporary_before = Path(tmp) / outputs[3].name
                pq.write_table(node_table, temporary_nodes, compression="zstd")
                pq.write_table(outside, temporary_outside, compression="zstd")
                pq.write_table(before_outside, temporary_before, compression="zstd")
                for source, target in zip(
                    (temporary_graph, temporary_nodes, temporary_outside,
                     temporary_before),
                    outputs, strict=True,
                ):
                    replace_with_retry(source, target)
            write_point_checkpoint(marker, fingerprint, outputs)
            status = "written"
        outside_cells = outside.num_rows - outside.column("cell_id").null_count
        cell_count = node_table.num_rows - node_table.column("cell_id").null_count
        coverage = (cell_count - outside_cells) / cell_count
        detail = (
            f"- Nodes: {len(graph.node_ids)}\n- Edges: {len(graph.indices)}\n"
            f"- Memory: {graph_memory_bytes(graph)} bytes\n"
            f"- Cell SCC coverage: {coverage:.6%}\n"
            f"- Cells outside SCC: {outside_cells}\n"
            f"- Trunk nodes outside SCC: {outside.num_rows - outside_cells}\n"
        )
        _append_log(log, f"{status}: {len(graph.node_ids)} nodes, "
                    f"{len(graph.indices)} edges; cell coverage {coverage:.6%}")
    except Exception as exc:
        status = "failed"
        _append_log(log, f"ERROR {type(exc).__name__}: {exc}")
        raise
    finally:
        summary.write_text(
            f"# Combined car graph ({variant}): {state} / {area}\n\n"
            f"- Status: {status}\n- Connector variant: {variant}\n"
            + (detail if status != "failed" else "")
            + f"- Total: {time.perf_counter() - started:.3f} s\n"
            + f"- Inputs: {', '.join(str(path) for path in source_paths)}\n"
            + f"- Warnings: see {log}\n"
            + f"- Outputs: {', '.join(str(path) for path in outputs)}\n",
            encoding="utf-8",
        )
    return status, summary


def run_trunk_links(
    state: int,
    area: str,
    *,
    force: bool = False,
    core_only: bool = False,
    root: Path = Path("."),
) -> TrunkBuildResult:
    """Write checkpointed directed trunk links and kept nodes (sections 8.5, 12)."""
    started = time.perf_counter()
    root = root.resolve()
    inputs, network = _inputs(root, state, area)
    settings = network.gridgraph
    energy = load_energy_config(root / "config" / "energy.yaml")
    paths = (
        inputs.split_edges,
        inputs.split_costs,
        inputs.split_nodes,
        inputs.nodes,
        inputs.car_costs,
        *inputs.period_costs.values(),
    )
    missing = [path for path in paths if not path.is_file()]
    if missing:
        raise FileNotFoundError(f"trunk input is missing: {missing[0]}")

    car_rate = activity_rate_kj_per_min(
        energy.activity_rates["driving_free_flow"],
        energy.rate_set,
        energy.reference_mass_kg,
    ) / 60.0
    period_names = _validate_period_inputs(inputs.period_costs)
    code = [
        Path(__file__),
        Path(inspect.getfile(build_csr_graph)),
        Path(inspect.getfile(lanes_per_direction_sql)),
        Path(inspect.getfile(load_network_config)),
    ]
    signature = json.dumps(
        {
            "state": state,
            "area": area,
            "resolution_m": settings.car_grid_resolution_m,
            "periods": period_names,
            "capacity_per_lane_vph": settings.capacity_per_lane_vph,
            "energy_kj_per_s": car_rate,
            **({"core_only": True} if core_only else {}),
        },
        sort_keys=True,
    ).encode("utf-8")
    fingerprint = point_fingerprint(
        [
            *paths,
            root / "config" / "network.yaml",
            root / "config" / "energy.yaml",
            *code,
        ],
        signature,
    )
    log_dir = root / settings.car_grid_log_directory
    log_path = log_dir / f"{date.today()}_trunk_{state}_{area}.log"
    summary_path = log_dir / f"{date.today()}_trunk_{state}_{area}_summary.md"
    timings: list[tuple[str, float]] = [("preflight", time.perf_counter() - started)]
    _append_log(log_path, f"Started trunk links {state} {area} force={force}")

    if not force and checkpoint_matches(
        inputs.checkpoint,
        fingerprint,
        (inputs.links, inputs.trunk_nodes),
    ):
        link_count = pq.ParquetFile(inputs.links).metadata.num_rows
        node_table = pq.read_table(
            inputs.trunk_nodes, columns=["is_boundary"]
        )
        boundary_count = int(
            np.asarray(
                node_table.column("is_boundary").to_numpy(zero_copy_only=False),
                dtype=np.bool_,
            ).sum()
        )
        previous_summaries = sorted(
            log_dir.glob(f"*_trunk_{state}_{area}_summary.md"),
            key=lambda path: path.stat().st_mtime_ns,
        )
        if previous_summaries:
            summary_path = previous_summaries[-1]
        result = TrunkBuildResult(
            "skipped",
            0,
            0,
            0,
            0.0,
            0.0,
            0.0,
            link_count,
            node_table.num_rows,
            boundary_count,
            tuple(timings + [("total", time.perf_counter() - started)]),
            summary_path,
        )
        _append_log(log_path, "Checkpoint matched; skipped build.")
        return result

    stage_started = time.perf_counter()
    with duckdb.connect() as connection:
        car_stats, edge_table, node_table = _prepare_car_edges(
            connection,
            inputs,
            period_names=period_names,
            capacities=settings.capacity_per_lane_vph,
            resolution_m=settings.car_grid_resolution_m,
            allow_empty=core_only,
        )
        timings.append(("filter and inputs", time.perf_counter() - stage_started))
        stage_started = time.perf_counter()
        links, kept_nodes = _make_links(
            edge_table,
            node_table,
            period_names=period_names,
            energy_kj_per_s=car_rate,
        )
        timings.append(("directed contraction and aggregation",
                        time.perf_counter() - stage_started))
        boundary_count = int(
            np.asarray(
                kept_nodes.column("is_boundary").to_numpy(zero_copy_only=False),
                dtype=np.bool_,
            ).sum()
        )
    stage_started = time.perf_counter()
    inputs.base.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".trunk-", dir=inputs.base) as temp_dir:
        temporary = Path(temp_dir)
        temporary_links = temporary / inputs.links.name
        temporary_nodes = temporary / inputs.trunk_nodes.name
        pq.write_table(links, temporary_links, compression="zstd")
        pq.write_table(kept_nodes, temporary_nodes, compression="zstd")
        replace_with_retry(temporary_links, inputs.links)
        replace_with_retry(temporary_nodes, inputs.trunk_nodes)
    write_point_checkpoint(
        inputs.checkpoint,
        fingerprint,
        (inputs.links, inputs.trunk_nodes),
    )
    timings.append(("write and checkpoint", time.perf_counter() - stage_started))
    timings.append(("total", time.perf_counter() - started))
    (
        car_count,
        car_length,
        local_count,
        local_length,
        trunk_count,
        trunk_length,
    ) = car_stats
    result = TrunkBuildResult(
        "written",
        car_count,
        local_count,
        trunk_count,
        car_length,
        local_length,
        trunk_length,
        links.num_rows,
        kept_nodes.num_rows,
        boundary_count,
        tuple(timings),
        summary_path,
    )
    _write_summary(summary_path, result, state=state, area=area)
    _append_log(
        log_path,
        f"Wrote {links.num_rows} links and {kept_nodes.num_rows} nodes; "
        f"partition counts {local_count}+{trunk_count}={car_count}.",
    )
    return result


def _scope_case(cell_id: str, resolution_m: int) -> str:
    return (
        "CASE WHEN ST_Covers(b.geom, ST_Point("
        f"(({cell_id} % {_CELL_ID_BASE}) + 0.5) * {resolution_m}, "
        f"(({cell_id} // {_CELL_ID_BASE}) + 0.5) * {resolution_m}"
        ")) THEN 'Gironde' ELSE 'Halo' END"
    )


def _report_scope(
    connection: duckdb.DuckDBPyConnection,
    inputs: TrunkInputs,
    boundary_path: Path,
    resolution_m: int,
) -> None:
    boundary = _sql_path(boundary_path)
    edges = _sql_path(inputs.split_edges)
    costs = _sql_path(inputs.split_costs)
    trunk_nodes = _sql_path(inputs.trunk_nodes)
    scope_edge = _scope_case("e.cell_1km_id", resolution_m)
    connection.execute("LOAD spatial")
    connection.execute(f"""
        CREATE TEMP TABLE _trunk_boundary AS
        SELECT ST_Union_Agg(ST_GeomFromWKB(geometry_wkb)) AS geom
        FROM read_parquet('{boundary}')
    """)
    if connection.execute(
        "SELECT count(*) FROM _trunk_boundary WHERE geom IS NOT NULL"
    ).fetchone()[0] != 1:
        raise ValueError("Gironde boundary file has no usable geometry")
    connection.execute(f"""
        CREATE TEMP TABLE _report_car_edges AS
        SELECT e.edge_key, coalesce(e.highway, '(no highway)') AS highway,
               c.length_m,
               CASE WHEN {CAR_TRUNK_EDGE_PREDICATE_SQL}
                    THEN 'trunk' ELSE 'car_local' END AS layer,
               {scope_edge} AS scope
        FROM read_parquet('{edges}') e
        JOIN read_parquet('{costs}') c USING (edge_key)
        CROSS JOIN _trunk_boundary b
        WHERE e.mode = 'car'
    """)
    node_scope = _scope_case("cell_1km_id", resolution_m)
    connection.execute(f"""
        CREATE TEMP TABLE _report_trunk_nodes AS
        SELECT n.*, {node_scope} AS scope
        FROM read_parquet('{trunk_nodes}') n
        CROSS JOIN _trunk_boundary b
    """)
    connection.execute("""
        CREATE TEMP TABLE _report_links AS
        SELECT l.*, f.scope AS from_scope, t.scope AS to_scope
        FROM read_parquet(?) l
        JOIN _report_trunk_nodes f ON l.from_node_id = f.node_id
        JOIN _report_trunk_nodes t ON l.to_node_id = t.node_id
        WHERE f.scope = t.scope
    """, [str(inputs.links)])


def _weak_component_stats(
    from_node_ids: npt.NDArray[np.int64],
    to_node_ids: npt.NDArray[np.int64],
    lengths_m: npt.NDArray[np.float64],
) -> tuple[int, float]:
    """Return weak-component count and largest component length in km."""
    if not len(from_node_ids):
        return 0, 0.0
    nodes, inverse = np.unique(
        np.concatenate((from_node_ids, to_node_ids)), return_inverse=True
    )
    left = inverse[: len(from_node_ids)].astype(np.int64, copy=False)
    right = inverse[len(from_node_ids) :].astype(np.int64, copy=False)
    parents = np.arange(len(nodes), dtype=np.int64)
    return _union_component_lengths(left, right, lengths_m, parents)


def _format_partition_row(
    row: tuple[str, str, int, float, int, float, int, float],
) -> str:
    """Render local and trunk counts and directed metres for one class."""
    scope, road, car_n, car_m, local_n, local_m, trunk_n, trunk_m = row
    valid = car_n == trunk_n + local_n and np.isclose(
        car_m, trunk_m + local_m, rtol=1e-10, atol=1e-6
    )
    return (
        f"| {scope} | {road} | {car_n:,} | {car_m / 1000:.3f} | "
        f"{local_n:,} | {local_m / 1000:.3f} | {trunk_n:,} | "
        f"{trunk_m / 1000:.3f} | {'PASS' if valid else 'FAIL'} |"
    )


@njit(cache=True)
def _union_component_lengths(
    left: npt.NDArray[np.int64],
    right: npt.NDArray[np.int64],
    lengths_m: npt.NDArray[np.float64],
    parents: npt.NDArray[np.int64],
) -> tuple[int, float]:
    def find(parent_array: npt.NDArray[np.int64], node: int) -> int:
        while parent_array[node] != node:
            parent_array[node] = parent_array[parent_array[node]]
            node = parent_array[node]
        return node

    for index in range(len(left)):
        first = find(parents, left[index])
        second = find(parents, right[index])
        if first != second:
            parents[second] = first
    component_lengths = np.zeros(len(parents), dtype=np.float64)
    for index in range(len(left)):
        root = find(parents, left[index])
        component_lengths[root] += lengths_m[index]
    count = 0
    largest = 0.0
    for index in range(len(parents)):
        if parents[index] == index:
            count += 1
            if component_lengths[index] > largest:
                largest = component_lengths[index]
    return count, largest / 1000.0


def _render_combined_report(
    connectors: pa.Table,
    missing: pa.Table,
    graph: CSRGraph,
    nodes: pa.Table,
    outside: pa.Table,
) -> list[str]:
    """Render connector seconds and combined-graph SCC coverage (section 8.5)."""
    if graph.mode != "combined_car" or len(graph.node_ids) != len(nodes):
        raise ValueError("combined graph and node table are inconsistent")
    cell_count = nodes.num_rows - nodes.column("cell_id").null_count
    trunk_count = nodes.num_rows - cell_count
    outside_cells = outside.num_rows - outside.column("cell_id").null_count
    outside_trunk = outside.num_rows - outside_cells
    if not cell_count or outside_cells > cell_count or outside_trunk > trunk_count:
        raise ValueError("combined graph SCC counts are inconsistent")
    with duckdb.connect() as connection:
        connection.register("_connectors_report", connectors)
        grouped = connection.execute("""
            SELECT direction, attach_method, count(*)
            FROM _connectors_report GROUP BY direction, attach_method
            ORDER BY direction, attach_method
        """).fetchall()
    lines = [
        "## Connectors and combined car graph",
        "",
        "| Direction | Attachment | Connectors |",
        "|---|---|---:|",
    ]
    for direction, method, count in grouped:
        lines.append(f"| {direction} | {method} | {count:,} |")
    lines.extend(["", "| P10 s | Median s | P90 s |", "|---:|---:|---:|"])
    if len(connectors):
        times = connectors.column("time_ff_s")
        if times.null_count:
            raise ValueError("connector times contain nulls")
        values = np.asarray(times.to_numpy(), dtype=np.float64)
        if not np.isfinite(values).all() or np.any(values < 0):
            raise ValueError("connector times are invalid")
        p10, median, p90 = np.quantile(values, [0.1, 0.5, 0.9])
        lines.append(f"| {p10:.1f} | {median:.1f} | {p90:.1f} |")
    else:
        lines.append("| n/a | n/a | n/a |")
    lines.extend([
        "",
        "### Boundary directions without a connector",
        "",
        "| Node ID | Direction | Reason |",
        "|---:|---|---|",
    ])
    for row in missing.to_pylist():
        lines.append(f"| {row['node_id']} | {row['direction']} | {row['reason']} |")
    if not len(missing):
        lines.append("| None | - | - |")
    lines.extend([
        "",
        f"- Combined nodes: {len(graph.node_ids):,}; edges: {len(graph.indices):,}.",
        f"- CSR memory: {graph_memory_bytes(graph) / (1024 * 1024):.1f} MiB.",
        f"- Cell nodes in largest SCC: {cell_count - outside_cells:,} / "
        f"{cell_count:,} ({100 * (cell_count - outside_cells) / cell_count:.1f}%).",
        f"- Cell nodes outside largest SCC: {outside_cells:,}.",
        f"- Trunk nodes outside largest SCC: {outside_trunk:,} / {trunk_count:,}.",
    ])
    return lines


def _outside_population(
    connection: duckdb.DuckDBPyConnection,
    before: pa.Table,
    after: pa.Table,
    population: Path,
    resolution_m: int,
) -> list[tuple[str, str, int, float | None, int]]:
    """Count outside cells and known residents by cell-centre scope (section 8.5)."""
    connection.register("_before_outside", before)
    connection.register("_after_outside", after)
    duplicate = connection.execute("""
        WITH outside AS (
            SELECT cell_id FROM _before_outside WHERE cell_id IS NOT NULL
            UNION SELECT cell_id FROM _after_outside WHERE cell_id IS NOT NULL
        )
        SELECT p.cell_id FROM read_parquet(?) p JOIN outside o USING (cell_id)
        GROUP BY p.cell_id HAVING count(*) > 1 LIMIT 1
    """, [str(population)]).fetchone()
    if duplicate is not None:
        raise ValueError(f"duplicate population cell ID: {duplicate[0]}")
    return connection.execute(f"""
        WITH outside AS (
            SELECT 'Before' AS stage, cell_id FROM _before_outside
            WHERE cell_id IS NOT NULL
            UNION ALL
            SELECT 'After' AS stage, cell_id FROM _after_outside
            WHERE cell_id IS NOT NULL
        ), scoped AS (
            SELECT o.stage, o.cell_id, p.individuals,
                   {_scope_case("o.cell_id", resolution_m)} AS scope
            FROM outside o LEFT JOIN read_parquet(?) p USING (cell_id)
            CROSS JOIN _trunk_boundary b
        ), totals AS (
            SELECT stage, scope, count(*) AS cells, sum(individuals) AS residents,
                   count(*) FILTER (WHERE individuals IS NULL) AS missing
            FROM scoped GROUP BY stage, scope
        )
        SELECT stages.stage, scopes.scope, coalesce(t.cells, 0),
               CASE WHEN t.cells IS NULL THEN 0 ELSE t.residents END,
               coalesce(t.missing, 0)
        FROM (VALUES ('Before'), ('After')) AS stages(stage)
        CROSS JOIN (VALUES ('Gironde'), ('Halo')) AS scopes(scope)
        LEFT JOIN totals t USING (stage, scope)
        ORDER BY stages.stage DESC, scopes.scope
    """, [str(population)]).fetchall()


def _render_bridge_report(
    bridges: pa.Table,
    connectors: pa.Table,
    missing: pa.Table,
    boundaries: pa.Table,
    nodes: pa.Table,
    before: pa.Table,
    after: pa.Table,
    population: list[tuple[str, str, int, float | None, int]],
) -> list[str]:
    """Render bridge paths and before/after SCC diagnostics (section 8.5)."""
    rows = bridges.to_pylist()
    counts = {"service": 0, "trunk": 0, "other": 0}
    for row in rows:
        classes = set(row["classes"])
        counts["service"] += "service" in classes
        counts["trunk"] += bool(classes & {"trunk", "trunk_link"})
        counts["other"] += bool(classes - {"service", "trunk", "trunk_link"})
    lines = [
        "### Local bridge links", "",
        "Counts overlap when a path crosses more than one class group.", "",
        "| Class crossed | Bridges |", "|---|---:|",
        *(f"| {name} | {count:,} |" for name, count in counts.items()), "",
        "| P10 s | Median s | P90 s |", "|---:|---:|---:|",
    ]
    if rows:
        values = np.asarray([row["time_ff_s"] for row in rows], dtype=np.float64)
        if not np.isfinite(values).all() or np.any(values < 0):
            raise ValueError("bridge times are invalid")
        p10, median, p90 = np.quantile(values, [0.1, 0.5, 0.9])
        lines.append(f"| {p10:.1f} | {median:.1f} | {p90:.1f} |")
    else:
        lines.append("| n/a | n/a | n/a |")
    from_ids = {row["from_node_id"] for row in rows}
    to_ids = {row["to_node_id"] for row in rows}
    linked = from_ids | to_ids | set(connectors.column("node_id").to_pylist())
    unlinked = sorted(
        row["node_id"] for row in boundaries.to_pylist()
        if row["is_boundary"] and row["node_id"] not in linked
    )
    lines.extend([
        "",
        "### Boundary directions without a connector or bridge", "",
        "| Node ID | Direction | Reason |", "|---:|---|---|",
    ])
    remaining = [
        row for row in missing.to_pylist()
        if row["node_id"] not in (from_ids if row["direction"] == "exit" else to_ids)
    ]
    for row in remaining:
        lines.append(f"| {row['node_id']} | {row['direction']} | {row['reason']} |")
    if not remaining:
        lines.append("| None | - | - |")
    lines.extend([
        "",
        "Boundary nodes without any connector or bridge: "
        + (", ".join(str(node) for node in unlinked) if unlinked else "None"),
        "",
        "### Largest SCC before and after bridges", "",
        "| Stage | Cell nodes in SCC | Trunk nodes in SCC |",
        "|---|---:|---:|",
    ])
    cells = nodes.num_rows - nodes.column("cell_id").null_count
    trunks = nodes.num_rows - cells
    for stage, outside in (("Before", before), ("After", after)):
        outside_cells = outside.num_rows - outside.column("cell_id").null_count
        outside_trunks = outside.num_rows - outside_cells
        cell_share = 100 * (cells - outside_cells) / cells
        trunk_share = 100 * (trunks - outside_trunks) / trunks if trunks else 0
        lines.append(
            f"| {stage} | {cells - outside_cells:,} / {cells:,} ({cell_share:.1f}%) | "
            f"{trunks - outside_trunks:,} / {trunks:,} ({trunk_share:.1f}%) |"
        )
    lines.extend([
        "", "Residents sum known values only; missing population is not zero.", "",
        "| Stage | Scope | Outside cells | Known residents | "
        "Missing population cells |",
        "|---|---|---:|---:|---:|",
    ])
    for stage, scope, count, residents, missing_count in population:
        value = f"{residents:,.1f}" if residents is not None else "n/a"
        lines.append(f"| {stage} | {scope} | {count:,} | {value} | {missing_count:,} |")
    if not population:
        lines.append("| - | - | 0 | n/a | 0 |")
    return lines


def run_trunk_report(
    state: int,
    area: str,
    *,
    root: Path = Path("."),
) -> Path:
    """Write aggregate Gironde/halo diagnostics for the trunk layer."""
    started = time.perf_counter()
    root = root.resolve()
    inputs, network = _inputs(root, state, area)
    settings = network.gridgraph
    boundary_path = root / settings.car_grid_gironde_boundary_path
    connector_path = inputs.base / settings.trunk_connectors_pattern
    missing_path = inputs.base / settings.trunk_connector_unreached_pattern
    bridges_path = inputs.base / settings.trunk_bridges_pattern
    combined_path = inputs.base / "graph" / settings.combined_car_graph_pattern
    combined_nodes_path = inputs.base / settings.combined_car_nodes_pattern
    outside_path = inputs.base / settings.combined_car_outside_pattern
    before_path = inputs.base / settings.combined_car_before_bridges_outside_pattern
    origins = load_origins_config(root / "config" / "origins.yaml")
    population_path = (
        root / origins.report.output_directory
        / origins.downscale.output_1km_pattern.format(year=state)
    )
    required = (
        inputs.split_edges,
        inputs.split_costs,
        inputs.links,
        inputs.trunk_nodes,
        boundary_path,
        connector_path,
        missing_path,
        bridges_path,
        combined_path,
        combined_nodes_path,
        outside_path,
        before_path,
        population_path,
    )
    missing = [path for path in required if not path.is_file()]
    if missing:
        raise FileNotFoundError(f"trunk-report input is missing: {missing[0]}")
    report_path = root / settings.trunk_report_path
    summary_candidates = sorted(
        (root / settings.car_grid_log_directory).glob(
            f"*_trunk_{state}_{area}_summary.md"
        ),
        key=lambda path: path.stat().st_mtime_ns,
    )
    if not summary_candidates:
        raise FileNotFoundError("trunk links timing summary is missing")
    summary_path = summary_candidates[-1]
    build_timings = []
    for line in summary_path.read_text(encoding="utf-8").splitlines():
        if line.startswith("- ") and line.endswith(" s"):
            name, seconds = line[2:-2].rsplit(": ", 1)
            build_timings.append((name, float(seconds)))

    connection = duckdb.connect()
    try:
        _report_scope(
            connection,
            inputs,
            boundary_path,
            settings.car_grid_resolution_m,
        )
        partition_rows = connection.execute("""
            SELECT scope, highway,
                   count(*) AS car_edges,
                   sum(length_m) AS car_length_m,
                   count(*) FILTER (WHERE layer = 'car_local') AS local_edges,
                   coalesce(sum(length_m) FILTER (WHERE layer = 'car_local'), 0)
                       AS local_length_m,
                   count(*) FILTER (WHERE layer = 'trunk') AS trunk_edges,
                   coalesce(sum(length_m) FILTER (WHERE layer = 'trunk'), 0)
                       AS trunk_length_m
            FROM _report_car_edges
            GROUP BY scope, highway
            ORDER BY scope, highway
        """).fetchall()
        node_rows = connection.execute("""
            SELECT scope, count(*) AS after_count,
                   count(*) FILTER (WHERE is_boundary) AS boundary_count,
                   count(*) FILTER (WHERE kind = 'entry') AS entry_count,
                   count(*) FILTER (WHERE kind = 'exit') AS exit_count,
                   count(*) FILTER (WHERE kind = 'both') AS both_count
            FROM _report_trunk_nodes
            GROUP BY scope ORDER BY scope
        """).fetchall()
        node_before_rows = connection.execute(f"""
            WITH node_ids AS (
                SELECT from_node_id AS node_id
                FROM read_parquet('{_sql_path(inputs.split_edges)}') e
                WHERE e.mode = 'car' AND {CAR_TRUNK_EDGE_PREDICATE_SQL}
                UNION
                SELECT to_node_id AS node_id
                FROM read_parquet('{_sql_path(inputs.split_edges)}') e
                WHERE e.mode = 'car' AND {CAR_TRUNK_EDGE_PREDICATE_SQL}
            ),
            source_nodes AS (
                SELECT node_id, x, y,
                       (floor(y / {settings.car_grid_resolution_m})::BIGINT
                           * {_CELL_ID_BASE}
                        + floor(x / {settings.car_grid_resolution_m})::BIGINT)
                           AS cell_1km_id
                FROM read_parquet('{_sql_path(inputs.nodes)}')
                UNION ALL BY NAME
                SELECT node_id, x, y,
                       (floor(y / {settings.car_grid_resolution_m})::BIGINT
                           * {_CELL_ID_BASE}
                        + floor(x / {settings.car_grid_resolution_m})::BIGINT)
                           AS cell_1km_id
                FROM read_parquet('{_sql_path(inputs.split_nodes)}')
            )
            SELECT { _scope_case("n.cell_1km_id", settings.car_grid_resolution_m) }
                       AS scope,
                   count(DISTINCT n.node_id) AS before_count
            FROM node_ids i
            JOIN source_nodes n USING (node_id)
            CROSS JOIN _trunk_boundary b
            GROUP BY scope ORDER BY scope
        """).fetchall()
        link_rows = connection.execute("""
            SELECT from_scope, count(*) AS links,
                   sum(distance_m) / 1000.0 AS total_km,
                   quantile_cont(distance_m, 0.10) AS p10_m,
                   quantile_cont(distance_m, 0.50) AS median_m,
                   quantile_cont(distance_m, 0.90) AS p90_m,
                   max(distance_m) AS max_m
            FROM _report_links
            GROUP BY from_scope ORDER BY from_scope
        """).fetchall()
        lane_rows = connection.execute("""
            SELECT from_scope, main_class, count(*) AS links,
                   median(lanes_min) AS median_lanes_min,
                   median(lanes_max) AS median_lanes_max,
                   median(capacity_vph) AS median_capacity_vph,
                   count(*) FILTER (WHERE capacity_vph IS NULL) AS unknown_capacity
            FROM _report_links
            GROUP BY from_scope, main_class
            ORDER BY from_scope, main_class
        """).fetchall()
        peak_rows = []
        period_names = _validate_period_inputs(inputs.period_costs)
        for name in period_names:
            peak_rows.extend(
                (name, *row)
                for row in connection.execute(f"""
                    SELECT from_scope, count(*) AS links,
                           main_class,
                           count(*) FILTER (
                               WHERE time_{name}_s / nullif(time_ff_s, 0) > 1.01
                           )::DOUBLE / nullif(count(*), 0) AS share_above_1_01,
                           avg(time_{name}_s / nullif(time_ff_s, 0)) AS mean_ratio
                    FROM _report_links
                    WHERE time_ff_s > 0
                    GROUP BY from_scope, main_class
                    ORDER BY from_scope, main_class
                """).fetchall()
            )
        component_rows = []
        for scope in ("Gironde", "Halo"):
            table = connection.execute("""
                SELECT from_node_id, to_node_id, distance_m
                FROM _report_links WHERE from_scope = ?
            """, [scope]).to_arrow_table()
            components, largest_km = _weak_component_stats(
                np.asarray(table.column("from_node_id").to_numpy(), dtype=np.int64),
                np.asarray(table.column("to_node_id").to_numpy(), dtype=np.int64),
                np.asarray(table.column("distance_m").to_numpy(), dtype=np.float64),
            )
            component_rows.append((scope, components, largest_km))
        car_totals = connection.execute("""
            SELECT scope, sum(car_edges), sum(car_length_m),
                   sum(local_edges), sum(local_length_m),
                   sum(trunk_edges), sum(trunk_length_m)
            FROM (
                SELECT scope, highway, count(*) AS car_edges,
                       sum(length_m) AS car_length_m,
                       count(*) FILTER (WHERE layer = 'car_local') AS local_edges,
                       coalesce(sum(length_m) FILTER (WHERE layer = 'car_local'), 0)
                           AS local_length_m,
                       count(*) FILTER (WHERE layer = 'trunk') AS trunk_edges,
                       coalesce(sum(length_m) FILTER (WHERE layer = 'trunk'), 0)
                           AS trunk_length_m
                FROM _report_car_edges GROUP BY scope, highway
            )
            GROUP BY scope ORDER BY scope
        """).fetchall()
        before_outside = pq.read_table(before_path)
        outside = pq.read_table(outside_path)
        population = _outside_population(
            connection, before_outside, outside, population_path,
            settings.car_grid_resolution_m,
        )
    finally:
        connection.close()

    report_seconds = time.perf_counter() - started
    lines = [
        "# Car trunk layer: Gironde and halo",
        "",
        f"- State / area: {state} / {area}",
        "- All lengths are directed kilometres; source-edge classes use the "
        "edge-geometry centroid cell.",
        "- Node and link scopes use 1 km cell centres; cross-scope links are "
        "excluded from scope-specific link diagnostics.",
        "",
        "## Directed kilometres by highway class",
        "",
        "| Scope | Class | Car edges | Car km | Local edges | Local km | "
        "Trunk edges | Trunk km | Partition |",
        "|---|---|---:|---:|---:|---:|---:|---:|---|",
    ]
    for row in partition_rows:
        lines.append(_format_partition_row(row))
    lines.extend(
        [
            "",
            "## Nodes and contraction",
            "",
            "| Scope | Before | After | Boundary | Entry | Exit | Both |",
            "|---|---:|---:|---:|---:|---:|---:|",
        ]
    )
    before_by_scope = {str(scope): int(count) for scope, count in node_before_rows}
    for row in node_rows:
        scope, after, boundary, entry, exit_count, both = row
        lines.append(
            f"| {scope} | {before_by_scope.get(str(scope), 0):,} | {after:,} | "
            f"{boundary:,} | {entry:,} | {exit_count:,} | {both:,} |"
        )
    lines.extend(
        [
            "",
            "## Trunk link lengths",
            "",
            "| Scope | Links | km | p10 m | Median m | p90 m | Max m |",
            "|---|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for scope, count, km, p10, median, p90, maximum in link_rows:
        lines.append(
            f"| {scope} | {count:,} | {km:.3f} | {p10:.1f} | {median:.1f} | "
            f"{p90:.1f} | {maximum:.1f} |"
        )
    lines.extend(
        [
            "",
            "## Lanes and capacity by main class",
            "",
            "| Scope | Main class | Links | Median lanes min | Median lanes max | "
            "Median capacity vph | Unknown capacity |",
            "|---|---|---:|---:|---:|---:|---:|",
        ]
    )
    for scope, road, count, lanes_min, lanes_max, capacity, unknown in lane_rows:
        lines.append(
            f"| {scope} | {road} | {count:,} | {lanes_min} | {lanes_max} | "
            f"{capacity if capacity is not None else 'n/a'} | {unknown:,} |"
        )
    lines.extend(
        [
            "",
            "## AVATAR period ratios",
            "",
            "| Period | Scope | Main class | Links | Share above 1.01 | Mean ratio |",
            "|---|---|---:|---:|---:|",
        ]
    )
    for period, scope, count, road, share, ratio in peak_rows:
        lines.append(
            f"| {period} | {scope} | {road} | {count:,} | "
            f"{share:.1%} | {ratio:.3f} |"
        )
    lines.extend([
        "",
        "AVATAR factors apply only where `avatar_factors apply` set them; "
        "unaffected halo edges remain at 1.0. Links may include affected edges "
        "across the boundary.",
    ])
    lines.extend(
        [
            "",
            "## Weak components",
            "",
            "| Scope | Components | Largest component km |",
            "|---|---:|---:|",
        ]
    )
    for scope, count, largest_km in component_rows:
        lines.append(f"| {scope} | {count:,} | {largest_km:.3f} |")
    lines.extend(
        [
            "",
            "## Partition check",
            "",
            "| Scope | Car edges | Local + trunk | Car km | Local + trunk km |",
            "|---|---:|---:|---:|---:|",
        ]
    )
    for scope, car_n, car_km, local_n, local_km, trunk_n, trunk_km in car_totals:
        lines.append(
            f"| {scope} | {car_n:,} | {local_n + trunk_n:,} | "
            f"{car_km / 1000:.3f} | {(local_km + trunk_km) / 1000:.3f} |"
        )
    lines.extend(["", *_render_combined_report(
        pq.read_table(connector_path), pq.read_table(missing_path),
        load_graph(combined_path), pq.read_table(combined_nodes_path),
        pq.read_table(outside_path),
    )])
    lines.extend(["", *_render_bridge_report(
        pq.read_table(bridges_path), pq.read_table(connector_path),
        pq.read_table(missing_path), pq.read_table(inputs.trunk_nodes),
        pq.read_table(combined_nodes_path), before_outside, outside, population,
    )])
    lines.append(f"- Outside-SCC node list: `{outside_path.relative_to(root)}`.")
    lines.extend(
        [
            "",
            "## Timings",
            "",
            f"- Layer summary: `{summary_path.relative_to(root)}`",
            "",
            "| Stage | Seconds |",
            "|---|---:|",
            *(f"| {name} | {seconds:.3f} |" for name, seconds in build_timings),
            f"| Report aggregation and rendering | {report_seconds:.3f} |",
            "",
        ]
    )
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text("\n".join(lines), encoding="utf-8")
    return report_path


def main(argv: list[str] | None = None, *, root: Path | None = None) -> int:
    """Build, compare and report the car-trunk layer (section 8.5)."""
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    links = commands.add_parser("links", help="build directed trunk links")
    links.add_argument("--state", type=int, required=True)
    links.add_argument("--area", required=True)
    links.add_argument("--force", action="store_true")
    links.add_argument("--core-only", action="store_true")
    connectors = commands.add_parser("connectors", help="build local ramp connectors")
    connectors.add_argument("--state", type=int, required=True)
    connectors.add_argument("--area", required=True)
    connectors.add_argument(
        "--variant", choices=("own_cell", "block5", "block5_transit")
    )
    connectors.add_argument("--force", action="store_true")
    connectors.add_argument("--core-only", action="store_true")
    combined = commands.add_parser("combined", help="build the combined car graph")
    combined.add_argument("--state", type=int, required=True)
    combined.add_argument("--area", required=True)
    combined.add_argument(
        "--variant", choices=("own_cell", "block5", "block5_transit")
    )
    combined.add_argument("--force", action="store_true")
    compare = commands.add_parser(
        "compare", help="compare combined and local-grid car with the full graph"
    )
    compare.add_argument("--state", type=int, required=True)
    compare.add_argument("--area", required=True)
    compare.add_argument(
        "--variant", choices=("own_cell", "block5", "block5_transit")
    )
    compare.add_argument("--force", action="store_true")
    report = commands.add_parser("report", help="write the Gironde/halo report")
    report.add_argument("--state", type=int, required=True)
    report.add_argument("--area", required=True)
    commands.add_parser(
        "compare-report", help="write the combined car comparison report"
    )
    args = parser.parse_args(argv)
    workspace = root or Path.cwd()
    if args.command == "links":
        result = run_trunk_links(
            args.state, args.area, force=args.force, core_only=args.core_only,
            root=workspace
        )
        if result.status == "skipped":
            print(
                f"trunk links: skipped; links={result.link_count:,}; "
                f"nodes={result.node_count:,}"
            )
        else:
            print(
                f"trunk links: written; car={result.car_edge_count:,}; "
                f"local={result.local_edge_count:,}; "
                f"trunk={result.trunk_edge_count:,}; "
                f"links={result.link_count:,}; nodes={result.node_count:,}"
            )
        for name, seconds in result.stage_seconds:
            print(f"{name}: {seconds:.3f} s")
        print(f"summary: {result.summary_path}")
    elif args.command == "connectors":
        options = {"core_only": True} if args.core_only else {}
        status, summary = run_trunk_connectors(
            args.state, args.area, variant=args.variant,
            force=args.force, root=workspace, **options
        )
        print(f"trunk connectors: {status}; summary: {summary}")
    elif args.command == "combined":
        status, summary = run_combined_car(
            args.state, args.area, variant=args.variant,
            force=args.force, root=workspace
        )
        print(f"combined car: {status}; summary: {summary}")
    elif args.command == "compare":
        from mobgrid.layers.gridgraph_compare import run_combined_car_compare

        result = run_combined_car_compare(
            args.state, args.area, variant=args.variant,
            force=args.force, root=workspace
        )
        print(
            f"trunk compare: {result['status']}; "
            f"output: {result['outputs'][1]}; reference: {result['outputs'][0]}; "
            f"summary: {result['summary']}"
        )
    elif args.command == "compare-report":
        from mobgrid.layers.gridgraph_compare import run_combined_car_compare_report

        report_path = run_combined_car_compare_report(root=workspace)
        print(f"trunk compare report: {report_path}")
    else:
        report_path = run_trunk_report(
            args.state, args.area, root=workspace
        )
        print(f"trunk report: {report_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
