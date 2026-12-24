"""Section 10 O-D searches and three-product pilot computation."""

from __future__ import annotations

import argparse
import hashlib
import inspect
import json
import logging
import time
from dataclasses import dataclass, replace
from datetime import date
from pathlib import Path
from typing import Literal

import duckdb
import numpy as np
import numpy.typing as npt
import pyarrow as pa
import pyarrow.parquet as pq
from common.config import load_pilot_config
from common.grid import _CELL_ID_BASE
from landgrid.destinations import (
    DestinationsConfig,
)
from landgrid.destinations import (
    input_paths as destination_input_paths,
)
from landgrid.destinations import (
    load_config as load_destinations_config,
)
from landgrid.nature.config import load_nature_config
from landgrid.origins.fichiers_fonciers import load_origins_config
from landgrid.services.code_list import (
    ServicesConfig,
)
from landgrid.services.code_list import (
    load_config as load_services_config,
)

from mobgrid.energy.legs import driving_rate_kj_per_min
from mobgrid.energy.rates import (
    EnergyConfig,
    activity_rate_kj_per_min,
    load_energy_config,
    sedentary_energy_kj,
)
from mobgrid.energy.walk import walking_time_and_energy
from mobgrid.graph.config import load_search_config
from mobgrid.graph.csr import CSRGraph, csr_from_indexed_edges, load_graph
from mobgrid.graph.dijkstra import SearchResult, SearchWorkspace, search
from mobgrid.od.config import OdConfig, load_od_config
from mobgrid.od.products import AtlasProducts
from mobgrid.od.products import SearchProducts as Products
from mobgrid.od.store import (
    FinalizedRun,
    RawTileWriter,
    checkpoint_matches,
    curve_schema,
    finalize_run,
    raw_nearest_schema,
    raw_od_schema,
    read_checkpoint,
    write_checkpoint,
)
from mobgrid.od.walk import (
    FootGraph,
    alias_foot_graph,
    neighbour_detours,
    read_detours,
    resolve_detours,
    walk_self_trip,
    write_detours,
)
from mobgrid.osm.config import load_network_config

Mode = Literal["car", "bike", "walk"]
_LOGGER = logging.getLogger(__name__)
_SERVICE_BITS_START = 1
_NATURE_BITS_START = 18
_SOCIAL_BIT = 22
_DENSITY_CLASSES = ("dense", "intermediate", "sparse", "very_sparse")


@dataclass(frozen=True)
class ProductInputs:
    """Node-aligned destination products and the cell associated with each node."""

    node_to_cell: np.ndarray
    recordable: np.ndarray
    od_flags: np.ndarray
    counts: np.ndarray
    nearest_flags: np.ndarray
    nearest_sizes: np.ndarray
    nearest_types: tuple[str, ...]
    required: np.ndarray
    density_class_ids: np.ndarray


@dataclass(frozen=True)
class RunPaths:
    """Resolved source, checkpoint, result and report paths."""

    base: Path
    bike_edges: Path
    bike_graph: Path
    car_graph: Path
    car_grid_edges: Path
    car_nodes: Path
    points: Path
    boundary: Path
    jobs: Path
    origins: Path
    destinations: Path
    services: Path
    nature: Path
    cell_density: Path
    foot_graph: Path | None = None
    nature_polygons: Path | None = None
    nature_sites: Path | None = None
    origin_filter: Path | None = None


@dataclass(frozen=True)
class SearchInputs:
    """Loaded graph, products and resident origins shared by run and validation."""

    graph: CSRGraph
    node_to_cell: np.ndarray
    product_inputs: ProductInputs
    origin_cells: np.ndarray
    origin_nodes: np.ndarray
    foot: FootGraph | None = None
    points: pa.Table | None = None
    origin_counts: dict[str, int] | None = None


@dataclass(frozen=True)
class TerminalValues:
    """Source/destination legs indexed by graph node; times are seconds."""

    source_time_s: np.ndarray
    destination_time_s: np.ndarray
    source_energy_kj: np.ndarray
    destination_energy_kj: np.ndarray


@dataclass(frozen=True)
class IntraCellEdgeMedians:
    """Adjacent directed-edge medians for one origin cell."""

    detour_ratio: float
    speed_m_s: float
    free_flow_speed_m_s: float
    body_energy_kj_per_m: float
    fixed_energy_kj_per_m: float


@dataclass(frozen=True)
class IntraCellTrip:
    """One estimated intra-cell trip; network time excludes terminal legs."""

    distance_m: float
    network_time_s: float
    time_s: float
    energy_kj: float
    energy_body_kj: float | None = None
    energy_fixed_kj: float | None = None


def _column(table: pa.Table, name: str, dtype: npt.DTypeLike) -> np.ndarray:
    column = table.column(name)
    if column.null_count:
        raise ValueError(f"{name} contains {column.null_count} null values")
    values = np.asarray(column.to_numpy(zero_copy_only=False), dtype=dtype)
    if np.issubdtype(values.dtype, np.floating) and not np.isfinite(values).all():
        raise ValueError(f"{name} contains non-finite values")
    return values


def _assert_unique(values: np.ndarray, name: str) -> None:
    if len(np.unique(values)) != len(values):
        raise ValueError(f"{name} contains duplicate cell IDs")


def _cell_node_index(node_to_cell: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    node_indices = np.flatnonzero(node_to_cell >= 0)
    cells = node_to_cell[node_indices]
    order = np.argsort(cells, kind="stable")
    cells = cells[order]
    node_indices = node_indices[order]
    _assert_unique(cells, "graph cell mapping")
    return cells, node_indices


def _find_graph_nodes(
    cell_index: tuple[np.ndarray, np.ndarray], cell_ids: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    cells, node_indices = cell_index
    positions = np.searchsorted(cells, cell_ids)
    valid = positions < len(cells)
    valid_positions = np.flatnonzero(valid)
    valid[valid_positions] &= cells[positions[valid_positions]] == cell_ids[
        valid_positions
    ]
    return node_indices[positions[valid]], valid


def _assign(
    output: np.ndarray,
    cell_index: tuple[np.ndarray, np.ndarray],
    cell_ids: np.ndarray,
    values: np.ndarray,
    column: int | None = None,
) -> None:
    nodes, valid = _find_graph_nodes(cell_index, cell_ids)
    if column is None:
        output[nodes] = values[valid]
    else:
        output[nodes, column] = values[valid]


def build_product_inputs(
    node_to_cell: np.ndarray,
    recordable: np.ndarray,
    destinations: pa.Table,
    jobs: pa.Table,
    origins: pa.Table,
    services: pa.Table,
    nature: pa.Table,
    *,
    counted_types: tuple[str, ...],
    service_groups: tuple[str, ...],
    nature_classes: tuple[str, ...],
    service_k: tuple[int, ...],
    density_class_ids: np.ndarray | None = None,
) -> ProductInputs:
    """Align flags and opportunity sizes to graph nodes (sections 7.3, 7.6)."""
    node_to_cell = np.asarray(node_to_cell, dtype=np.int64)
    recordable = np.asarray(recordable)
    if (
        node_to_cell.ndim != 1
        or recordable.shape != node_to_cell.shape
        or recordable.dtype != np.bool_
        or len(service_groups) != len(service_k)
        or len(counted_types) != len(set(counted_types))
    ):
        raise ValueError("invalid graph mapping or configured product types")
    nodes = len(node_to_cell)
    if density_class_ids is None:
        density_class_ids = np.full(nodes, len(_DENSITY_CLASSES) - 1, dtype=np.int8)
    else:
        density_class_ids = np.asarray(density_class_ids, dtype=np.int8)
    if (
        density_class_ids.shape != (nodes,)
        or np.any(density_class_ids[node_to_cell >= 0] < 0)
        or np.any(density_class_ids[node_to_cell >= 0] >= len(_DENSITY_CLASSES))
    ):
        raise ValueError("density classes must cover every graph cell")
    cell_index = _cell_node_index(node_to_cell)
    destinations_cells = _column(destinations, "cell_id", np.int64)
    destinations_flags = _column(destinations, "flags", np.int64)
    _assert_unique(destinations_cells, "destination flags")
    jobs_cells = _column(jobs, "cell_id", np.int64)
    _assert_unique(jobs_cells, "jobs")
    origins_cells = _column(origins, "cell_id", np.int64)
    _assert_unique(origins_cells, "origins")

    od_flags_by_node = np.zeros(nodes, dtype=np.bool_)
    flags_by_node = np.zeros(nodes, dtype=np.int64)
    _assign(flags_by_node, cell_index, destinations_cells, destinations_flags)
    od_flags_by_node = (
        (flags_by_node & 1) != 0
    ) | ((flags_by_node & (1 << _SOCIAL_BIT)) != 0)

    counts = np.zeros((nodes, len(counted_types)), dtype=np.float64)
    for column, kind in enumerate(counted_types):
        table = origins if kind == "population" else jobs
        field = "ind" if kind == "population" else kind
        cells = origins_cells if kind == "population" else jobs_cells
        values = _column(table, field, np.float64)
        if np.any(values < 0):
            raise ValueError(f"{kind} counts must be non-negative")
        _assign(counts, cell_index, cells, values, column)

    nearest_types = (*service_groups, *nature_classes)
    nearest_flags = np.zeros((nodes, len(nearest_types)), dtype=np.bool_)
    nearest_sizes = np.zeros((nodes, len(nearest_types)), dtype=np.int64)
    for index, name in enumerate(service_groups):
        bit = _SERVICE_BITS_START + index
        nearest_flags[:, index] = (flags_by_node & (1 << bit)) != 0
    for index, name in enumerate(nature_classes):
        bit = _NATURE_BITS_START + index
        nearest_flags[:, len(service_groups) + index] = (
            flags_by_node & (1 << bit)
        ) != 0

    service_cells = _column(services, "cell_id", np.int64)
    service_names = np.asarray(services.column("group").to_pylist(), dtype=str)
    service_values = _column(services, "count", np.float64)
    if np.any(service_values < 0) or np.any(service_values != np.floor(service_values)):
        raise ValueError("service equipment counts must be non-negative integers")
    for index, name in enumerate(service_groups):
        selected = service_names == name
        _assign(
            nearest_sizes[:, : len(service_groups)],
            cell_index,
            service_cells[selected],
            service_values[selected].astype(np.int64),
            index,
        )

    nature_cells = _column(nature, "cell_id", np.int64)
    nature_names = np.asarray(nature.column("class").to_pylist(), dtype=str)
    nature_values = _column(nature, "access_points", np.float64)
    if np.any(nature_values < 0) or np.any(nature_values != np.floor(nature_values)):
        raise ValueError("nature access-point counts must be non-negative integers")
    for index, name in enumerate(nature_classes):
        selected = nature_names == name
        _assign(
            nearest_sizes[:, len(service_groups) :],
            cell_index,
            nature_cells[selected],
            nature_values[selected].astype(np.int64),
            index,
        )
    if not np.array_equal(nearest_flags, nearest_sizes > 0):
        raise ValueError("nearest destination flags and counts disagree")

    od_flags_by_node &= recordable
    counts[~recordable] = 0.0
    nearest_flags[~recordable] = False
    nearest_sizes[~recordable] = 0
    required = np.asarray((*service_k, *(1 for _ in nature_classes)), dtype=np.int64)
    return ProductInputs(
        node_to_cell,
        recordable,
        od_flags_by_node,
        counts,
        nearest_flags,
        nearest_sizes,
        tuple(nearest_types),
        required,
        density_class_ids,
    )


def _rooted(root: Path, configured: str | Path) -> Path:
    path = Path(configured)
    return path if path.is_absolute() else root / path


def resolve_run_paths(
    root: Path,
    state: int,
    area: str,
    mode: Mode,
    resolution_m: int,
    *,
    include_nature_polygons: bool = False,
    scenario: str | None = None,
) -> RunPaths:
    """Resolve and verify all section 10 source files from project config."""
    root = root.resolve()
    pilot = load_pilot_config(root / "config" / "pilot.yaml")
    network = load_network_config(root / "config" / "network.yaml")
    destinations = load_destinations_config(root / "config" / "destinations.yaml")
    destination_sources = destination_input_paths(root, destinations, state)
    origins = load_origins_config(root / "config" / "origins.yaml")
    settings = network.gridgraph
    nature_polygons = None
    if include_nature_polygons:
        nature_config = load_nature_config(root / "config" / "nature.yaml")
        nature_polygons = _rooted(
            root, nature_config.polygons_pattern.format(year=state)
        )
    base = _rooted(root, pilot.paths["base"]) / "network" / str(state) / area
    if scenario is not None and (scenario != "cap45" or mode != "car"):
        raise ValueError("the cap45 network is available for car only")
    car_base = base.parent / f"scenario={scenario}" if scenario else base
    destination_directory = root / origins.report.output_directory
    walk = mode == "walk"
    paths = RunPaths(
        base=base,
        bike_edges=base / settings.bike_grid_edges_pattern,
        bike_graph=base / "graph" / "bike.npz",
        car_graph=(
            car_base / "graph" / settings.combined_car_graph_block5_transit_pattern
        ),
        car_grid_edges=car_base / settings.car_grid_edges_pattern,
        car_nodes=car_base / settings.combined_car_nodes_block5_transit_pattern,
        points=base
        / (settings.points_200m_pattern if walk else settings.points_1000m_pattern),
        boundary=root / settings.car_grid_gironde_boundary_path,
        jobs=destination_sources[f"jobs_{resolution_m}"],
        origins=destination_sources[f"origins_{resolution_m}"]
        if walk
        else destination_directory
        / origins.downscale.output_1km_pattern.format(year=state),
        destinations=root / destinations.destinations_pattern.format(year=state),
        services=destination_sources[f"services_{resolution_m}"],
        nature=destination_sources[f"nature_{resolution_m}"],
        nature_polygons=nature_polygons,
        cell_density=_rooted(
            root, load_od_config(root / "config" / "od.yaml")
            .cell_density_output_pattern.format(state=state)
        ),
        foot_graph=base / "graph" / "foot.npz" if walk else None,
    )
    required_paths = (
        paths.points,
        paths.boundary,
        paths.jobs,
        paths.origins,
        paths.destinations,
        paths.services,
        paths.nature,
        *((paths.nature_polygons,) if paths.nature_polygons is not None else ()),
        *(() if walk else (paths.cell_density,)),
        *((paths.foot_graph,) if walk else ()),
        *((paths.bike_edges, paths.bike_graph) if mode == "bike" else ()),
        *(
            (paths.car_graph, paths.car_nodes, paths.car_grid_edges)
            if mode == "car"
            else ()
        ),
    )
    missing = [path for path in required_paths if not path.is_file()]
    if missing:
        raise FileNotFoundError(f"O-D input is missing: {missing[0]}")
    if state not in pilot.years or state not in network.states:
        raise ValueError(f"unsupported O-D state: {state}")
    if area != "pilot" or Path(area).name != area:
        raise ValueError(f"unsupported O-D area: {area!r}")
    return paths


def _read_product_tables(
    connection: duckdb.DuckDBPyConnection,
    paths: RunPaths,
    state: int,
    scenario: str,
    counted_types: tuple[str, ...],
    graph_cells: np.ndarray,
    resolution_m: int,
) -> tuple[pa.Table, pa.Table, pa.Table, pa.Table, pa.Table]:
    jobs_fields = tuple(kind for kind in counted_types if kind != "population")
    if not jobs_fields or "jobs" not in jobs_fields:
        raise ValueError("counted types must include total jobs and population")
    connection.register(
        "_od_graph_cells",
        pa.table({"cell_id": np.unique(np.asarray(graph_cells, dtype=np.int64))}),
    )
    jobs = connection.execute(
        f"""
        SELECT j.cell_id, {", ".join(f'j."{name}"' for name in jobs_fields)}
        FROM read_parquet(?) j
        INNER JOIN _od_graph_cells c USING (cell_id)
        """,
        [str(paths.jobs)],
    ).to_arrow_table()
    origins = connection.execute(
        f"""
        SELECT o.cell_id, o.{"ind" if resolution_m == 200 else "individuals"} AS ind
        FROM read_parquet(?) o
        INNER JOIN _od_graph_cells c USING (cell_id)
        """,
        [str(paths.origins)],
    ).to_arrow_table()
    destinations = connection.execute(
        """
        SELECT d.cell_id, d.flags
        FROM read_parquet(?) d
        INNER JOIN _od_graph_cells c USING (cell_id)
        WHERE d.year = ? AND d.scenario = ? AND d.res = ?
        """,
        [str(paths.destinations), state, scenario, resolution_m],
    ).to_arrow_table()
    services = connection.execute(
        """
        SELECT s.cell_id, s."group", s."count"
        FROM read_parquet(?) s
        INNER JOIN _od_graph_cells c USING (cell_id)
        """,
        [str(paths.services)],
    ).to_arrow_table()
    nature = connection.execute(
        """
        SELECT n.cell_id, n."class", n.access_points
        FROM read_parquet(?) n
        INNER JOIN _od_graph_cells c USING (cell_id)
        """,
        [str(paths.nature)],
    ).to_arrow_table()
    return destinations, jobs, origins, services, nature


def _point_roles(points: pa.Table, mode: Mode) -> tuple[np.ndarray, np.ndarray]:
    if "role" not in points.column_names:
        raise ValueError("1 km point table lacks the routing-only role field")
    node_column = "node_id" if mode == "car" else "bike_node_id"
    if node_column not in points.column_names:
        raise ValueError(f"1 km point table lacks {node_column}")
    cells = _column(points, "cell_id", np.int64)
    roles = np.asarray(points.column("role").to_pylist(), dtype=str)
    valid_nodes = points.column(node_column).is_valid().to_numpy()
    if np.any(~np.isin(roles, ("destination", "transit"))):
        raise ValueError("1 km point table has an unknown role")
    return cells[(roles == "destination") & valid_nodes], cells[valid_nodes]


def _load_origins(
    connection: duckdb.DuckDBPyConnection,
    paths: RunPaths,
    mode: Mode,
    resolution_m: int,
    *,
    core_only: bool = False,
) -> pa.Table:
    node_column = "node_id" if mode in ("car", "walk") else "bike_node_id"
    population_column = "ind" if mode == "walk" else "individuals"
    role_filter = "" if mode == "walk" else "AND p.role = 'destination'"
    if core_only:
        points_schema = pq.ParquetFile(paths.points).schema_arrow
        missing = {"core", "residents"} - set(points_schema.names)
        if missing:
            raise ValueError(
                "national point table lacks core-origin fields: "
                + ", ".join(sorted(missing))
            )
        scope_join = (
            "JOIN read_parquet(?) scope USING (cell_id)"
            if paths.origin_filter is not None else ""
        )
        query_paths = [str(paths.origins), str(paths.points)]
        if paths.origin_filter is not None:
            query_paths.append(str(paths.origin_filter))
        return connection.execute(f"""
            SELECT o.cell_id, o.{population_column} AS population
            FROM read_parquet(?) o
            JOIN read_parquet(?) p USING (cell_id)
            {scope_join}
            WHERE o.{population_column} > 0
              AND p.core AND p.residents
              {role_filter}
              AND p.{node_column} IS NOT NULL
            ORDER BY o.cell_id
        """, query_paths).to_arrow_table()
    connection.execute("LOAD spatial")
    connection.execute(
        """
        CREATE OR REPLACE TEMP TABLE _od_boundary AS
        SELECT ST_Union_Agg(ST_GeomFromWKB(geometry_wkb)) AS geom
        FROM read_parquet(?)
        """,
        [str(paths.boundary)],
    )
    boundary_count = connection.execute(
        "SELECT count(*) FROM _od_boundary WHERE geom IS NOT NULL AND "
        "NOT ST_IsEmpty(geom)"
    ).fetchone()[0]
    if boundary_count != 1:
        raise ValueError("Gironde boundary file has no usable geometry")
    result = connection.execute(f"""
        SELECT o.cell_id, o.{population_column} AS population
        FROM read_parquet(?) o
        JOIN read_parquet(?) p USING (cell_id)
        CROSS JOIN _od_boundary b
        WHERE o.{population_column} > 0
          {role_filter}
          AND p.{node_column} IS NOT NULL
          AND ST_Covers(
              b.geom,
              ST_Point(
                  ((o.cell_id % {_CELL_ID_BASE}) + 0.5) * {resolution_m},
                  ((o.cell_id // {_CELL_ID_BASE}) + 0.5) * {resolution_m}
              )
          )
        ORDER BY o.cell_id
    """, [str(paths.origins), str(paths.points)]).to_arrow_table()
    if not len(result):
        raise ValueError(f"no resident {mode} origins found inside Gironde")
    if np.any(_column(result, "population", np.float64) <= 0):
        raise ValueError("origin population must be positive")
    return result


def _build_bike_graph(
    connection: duckdb.DuckDBPyConnection,
    paths: RunPaths,
    *,
    time_only: bool = False,
) -> CSRGraph:
    source_graph = load_graph(paths.bike_graph)
    if time_only:
        edges = connection.execute(
            """
            SELECT from_cell, to_cell, time_s
            FROM read_parquet(?)
            ORDER BY from_cell, to_cell
            """,
            [str(paths.bike_edges)],
        ).to_arrow_table()
        from_cells = _column(edges, "from_cell", np.int64)
        to_cells = _column(edges, "to_cell", np.int64)
        node_ids = np.unique(
            np.concatenate(
                (_column(
                    connection.execute(
                        """
                        SELECT cell_id FROM read_parquet(?)
                        WHERE bike_node_id IS NOT NULL
                        """,
                        [str(paths.points)],
                    ).to_arrow_table(),
                    "cell_id",
                    np.int64,
                ), from_cells, to_cells)
            )
        )
        return csr_from_indexed_edges(
            "bike",
            node_ids,
            np.searchsorted(node_ids, from_cells),
            np.searchsorted(node_ids, to_cells),
            {"time_s": _column(edges, "time_s", np.float32)},
            reference_mass_kg=source_graph.reference_mass_kg,
            bike_mass_kg=source_graph.bike_mass_kg,
        )
    edges = connection.execute(
        """
        SELECT from_cell, to_cell, time_s, distance_m, energy_kj,
               energy_per_kg_kj_per_kg, energy_drag_kj,
               pedalling_energy_kj, energy_step_kj
        FROM read_parquet(?)
        ORDER BY from_cell, to_cell
        """,
        [str(paths.bike_edges)],
    ).to_arrow_table()
    from_cells = _column(edges, "from_cell", np.int64)
    to_cells = _column(edges, "to_cell", np.int64)
    energy_per_kg = _column(edges, "energy_per_kg_kj_per_kg", np.float64)
    energy_drag = _column(edges, "energy_drag_kj", np.float64)
    pedalling = _column(edges, "pedalling_energy_kj", np.float64)
    step = _column(edges, "energy_step_kj", np.float64)
    energy_body = (
        energy_per_kg * source_graph.reference_mass_kg + pedalling + step
    )
    energy_fixed = energy_per_kg * source_graph.bike_mass_kg + energy_drag
    energy = _column(edges, "energy_kj", np.float64)
    if not np.allclose(energy_body + energy_fixed, energy, rtol=2e-5, atol=1e-4):
        raise ValueError("bike-grid energy parts do not sum to total energy")
    points = connection.execute(
        """
        SELECT cell_id
        FROM read_parquet(?)
        WHERE bike_node_id IS NOT NULL
        """,
        [str(paths.points)],
    ).to_arrow_table()
    point_cells = _column(points, "cell_id", np.int64)
    _assert_unique(point_cells, "bike grid points")
    node_ids = np.unique(np.concatenate((point_cells, from_cells, to_cells)))
    source_indices = np.searchsorted(node_ids, from_cells)
    target_indices = np.searchsorted(node_ids, to_cells)
    weights = {
        "time_s": _column(edges, "time_s", np.float32),
        "distance_m": _column(edges, "distance_m", np.float32),
        "energy_kj": energy.astype(np.float32),
        "energy_body_kj": energy_body.astype(np.float32),
        "energy_fixed_kj": energy_fixed.astype(np.float32),
    }
    return csr_from_indexed_edges(
        "bike",
        node_ids,
        source_indices,
        target_indices,
        weights,
        reference_mass_kg=source_graph.reference_mass_kg,
        bike_mass_kg=source_graph.bike_mass_kg,
    )


def _load_graph(
    connection: duckdb.DuckDBPyConnection,
    paths: RunPaths,
    mode: Mode,
    points: pa.Table,
    *,
    time_only: bool = False,
) -> tuple[CSRGraph, np.ndarray, np.ndarray]:
    if mode == "bike":
        graph = _build_bike_graph(connection, paths, time_only=time_only)
        node_to_cell = graph.node_ids.copy()
    else:
        graph = load_graph(paths.car_graph)
        nodes = pq.read_table(paths.car_nodes, columns=["index", "cell_id"])
        indices = _column(nodes, "index", np.int64)
        if not np.array_equal(indices, graph.node_ids):
            raise ValueError("combined car node table is not aligned with its graph")
        cell_column = nodes.column("cell_id")
        valid = cell_column.is_valid().to_numpy()
        cell_values = np.full(len(nodes), -1, dtype=np.int64)
        cell_values[valid] = _column(
            pa.table({"cell_id": cell_column.filter(pa.array(valid))}),
            "cell_id",
            np.int64,
        )
        node_to_cell = cell_values
    recordable_cells, _ = _point_roles(points, mode)
    recordable = np.isin(node_to_cell, recordable_cells) & (node_to_cell >= 0)
    return graph, node_to_cell, recordable


def _density_classes_by_node(
    connection: duckdb.DuckDBPyConnection,
    path: Path,
    node_to_cell: np.ndarray,
) -> np.ndarray:
    """Align the state's configured local density classes with graph cells."""
    graph_cells = np.unique(node_to_cell[node_to_cell >= 0])
    connection.register("_od_density_graph_cells", pa.table({"cell_id": graph_cells}))
    table = connection.execute(
        """
        SELECT c.cell_id, d.density_class
        FROM _od_density_graph_cells c
        LEFT JOIN read_parquet(?) d USING (cell_id)
        ORDER BY c.cell_id
        """,
        [str(path)],
    ).to_arrow_table()
    cells = _column(table, "cell_id", np.int64)
    _assert_unique(cells, "cell density output")
    if table.column("density_class").null_count:
        raise ValueError("cell density output lacks graph cells")
    labels = np.asarray(table.column("density_class").to_pylist(), dtype=str)
    if np.any(~np.isin(labels, _DENSITY_CLASSES)):
        raise ValueError("cell density output has an unknown local class")
    values = np.asarray(
        [_DENSITY_CLASSES.index(label) for label in labels], dtype=np.int8
    )
    output = np.full(len(node_to_cell), -1, dtype=np.int8)
    _assign(output, _cell_node_index(node_to_cell), cells, values)
    return output


def _load_walk_inputs(
    connection: duckdb.DuckDBPyConnection,
    paths: RunPaths,
    state: int,
    od_config: OdConfig,
    destination_config: DestinationsConfig,
    service_config: ServicesConfig,
    scenario: str,
    resolution_m: int,
    points: pa.Table,
    *,
    core_only: bool = False,
) -> SearchInputs:
    """Load the 200 m foot graph, products and Gironde resident origins."""
    if paths.foot_graph is None:
        raise ValueError("walk runs need the foot graph path")
    foot = alias_foot_graph(
        load_graph(paths.foot_graph),
        _column(points, "cell_id", np.int64),
        _column(points, "node_id", np.int64),
    )
    node_to_cell = foot.node_to_cell
    recordable = node_to_cell >= 0
    product_tables = _read_product_tables(
        connection,
        paths,
        state,
        scenario,
        tuple(od_config.od_counted_types),
        node_to_cell[recordable],
        resolution_m,
    )
    product_inputs = build_product_inputs(
        node_to_cell,
        recordable,
        *product_tables,
        counted_types=tuple(od_config.od_counted_types),
        service_groups=tuple(destination_config.service_groups),
        nature_classes=tuple(destination_config.nature_classes),
        service_k=tuple(
            service_config.groups[name].k
            for name in destination_config.service_groups
        ),
    )
    # Section 10.1 records 200 m pairs in full: every point cell, flagged or not.
    product_inputs = replace(product_inputs, od_flags=recordable.copy())
    origin_table = _load_origins(
        connection, paths, "walk", resolution_m, core_only=core_only
    )
    origin_cells = _column(origin_table, "cell_id", np.int64)
    origin_nodes, found = _find_graph_nodes(
        _cell_node_index(node_to_cell), origin_cells
    )
    if not np.all(found):
        raise ValueError(
            f"{np.count_nonzero(~found)} pilot origins are absent from the walk graph"
        )
    counts = {
        "resident_points_flagged": int(
            connection.execute(
                "SELECT count(*) FROM read_parquet(?) WHERE residents",
                [str(paths.points)],
            ).fetchone()[0]
        ),
        "gironde_origins": len(origin_cells),
        "shared_node_cells": foot.shared_node_cells,
    }
    return SearchInputs(
        foot.graph,
        node_to_cell,
        product_inputs,
        origin_cells,
        origin_nodes,
        foot,
        points,
        counts,
    )


def _load_search_inputs(
    connection: duckdb.DuckDBPyConnection,
    paths: RunPaths,
    state: int,
    mode: Mode,
    od_config: OdConfig,
    destination_config: DestinationsConfig,
    service_config: ServicesConfig,
    scenario: str,
    resolution_m: int,
    *,
    time_only: bool = False,
    core_only: bool = False,
) -> SearchInputs:
    points = pq.read_table(paths.points)
    if mode == "walk":
        return _load_walk_inputs(
            connection,
            paths,
            state,
            od_config,
            destination_config,
            service_config,
            scenario,
            resolution_m,
            points,
            core_only=core_only,
        )
    graph, node_to_cell, recordable = _load_graph(
        connection, paths, mode, points, time_only=time_only
    )
    density_class_ids = _density_classes_by_node(
        connection, paths.cell_density, node_to_cell
    )
    product_tables = _read_product_tables(
        connection,
        paths,
        state,
        scenario,
        tuple(od_config.od_counted_types),
        node_to_cell[node_to_cell >= 0],
        resolution_m,
    )
    product_inputs = build_product_inputs(
        node_to_cell,
        recordable,
        *product_tables,
        counted_types=tuple(od_config.od_counted_types),
        service_groups=tuple(destination_config.service_groups),
        nature_classes=tuple(destination_config.nature_classes),
        service_k=tuple(
            service_config.groups[name].k
            for name in destination_config.service_groups
        ),
        density_class_ids=density_class_ids,
    )
    origin_table = _load_origins(
        connection, paths, mode, resolution_m, core_only=core_only
    )
    origin_cells = _column(origin_table, "cell_id", np.int64)
    origin_nodes, found = _find_graph_nodes(
        _cell_node_index(node_to_cell), origin_cells
    )
    if not np.all(found):
        raise ValueError(
            f"{np.count_nonzero(~found)} pilot origins are absent from "
            f"the {mode} graph"
        )
    return SearchInputs(
        graph, node_to_cell, product_inputs, origin_cells, origin_nodes
    )


def _atlas_site_arrays(
    connection: duckdb.DuckDBPyConnection,
    polygon_path: Path,
    node_to_cell: np.ndarray,
    nature_classes: tuple[str, ...],
    resolution_m: int,
    site_map_path: Path | None = None,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Map graph cells to nature polygons whose boundary crosses the cell."""
    if not nature_classes or len(set(nature_classes)) != len(nature_classes):
        raise ValueError("atlas nature classes must be non-empty and unique")
    cell_nodes = np.flatnonzero(node_to_cell >= 0).astype(np.int64)
    cell_ids = node_to_cell[cell_nodes]
    _assert_unique(cell_ids, "atlas graph cell mapping")
    connection.register(
        "_atlas_cells",
        pa.table(
            {
                "node": cell_nodes,
                "cell_id": cell_ids,
                "x": cell_ids % _CELL_ID_BASE,
                "y": cell_ids // _CELL_ID_BASE,
            }
        ),
    )
    class_params = ", ".join("?" for _ in nature_classes)
    if site_map_path is not None:
        if not site_map_path.is_file():
            raise FileNotFoundError(site_map_path)
        connection.execute(
            f"""
            CREATE OR REPLACE TEMP TABLE _atlas_site_map AS
            SELECT DISTINCT c.node, p.class, p.polygon_id
            FROM _atlas_cells c
            JOIN read_parquet(?) p USING (cell_id)
            WHERE p.class IN ({class_params})
            """,
            [str(site_map_path), *nature_classes],
        )
    else:
        connection.execute("LOAD spatial")
        connection.execute(
            f"""
            CREATE OR REPLACE TEMP TABLE _atlas_boundaries AS
            SELECT class, polygon_id, ST_Boundary(geom) AS geom
            FROM read_parquet(?)
            WHERE class IN ({class_params})
            """,
            [str(polygon_path), *nature_classes],
        )
        invalid_polygons = connection.execute(
            """
            SELECT count(*) FROM _atlas_boundaries
            WHERE polygon_id IS NULL OR class IS NULL OR geom IS NULL
               OR ST_IsEmpty(geom)
            """
        ).fetchone()[0]
        if invalid_polygons:
            raise ValueError(f"{invalid_polygons} atlas nature polygons are invalid")
        connection.execute(
            f"""
            CREATE OR REPLACE TEMP TABLE _atlas_site_map AS
            WITH intersections AS (
                SELECT c.node, c.x, c.y, p.class, p.polygon_id,
                       ST_Intersection(
                           p.geom,
                           ST_MakeEnvelope(
                               c.x * {resolution_m}, c.y * {resolution_m},
                               (c.x + 1) * {resolution_m},
                               (c.y + 1) * {resolution_m}
                           )
                       ) AS geom
                FROM _atlas_cells c
                JOIN _atlas_boundaries p
                  ON ST_Intersects(
                      p.geom,
                      ST_MakeEnvelope(
                          c.x * {resolution_m}, c.y * {resolution_m},
                          (c.x + 1) * {resolution_m},
                          (c.y + 1) * {resolution_m}
                      )
                  )
            )
            SELECT DISTINCT node, class, polygon_id
            FROM intersections
            WHERE ST_Length(geom) > 0
              AND ST_XMin(geom) <> (x + 1) * {resolution_m}
              AND ST_YMin(geom) <> (y + 1) * {resolution_m}
            """
        )
    connection.execute(
        """
        CREATE OR REPLACE TEMP TABLE _atlas_sites AS
        SELECT row_number() OVER (ORDER BY class, polygon_id) - 1 AS site_index,
               class, polygon_id
        FROM (SELECT DISTINCT class, polygon_id FROM _atlas_site_map)
        """
    )
    mapped = connection.execute(
        """
        SELECT m.node, s.site_index
        FROM _atlas_site_map m
        JOIN _atlas_sites s USING (class, polygon_id)
        ORDER BY m.node, s.site_index
        """
    ).to_arrow_table()
    class_cases = " ".join("WHEN ? THEN ?" for _ in nature_classes)
    class_parameters = tuple(
        value
        for index, name in enumerate(nature_classes)
        for value in (name, index)
    )
    sites = connection.execute(
        f"""
        SELECT site_index,
               CASE class {class_cases} ELSE -1 END AS class_id
        FROM _atlas_sites
        ORDER BY site_index
        """,
        class_parameters,
    ).to_arrow_table()
    mapped_nodes = _column(mapped, "node", np.int64)
    mapped_sites = _column(mapped, "site_index", np.int64)
    site_count_by_node = np.bincount(mapped_nodes, minlength=len(node_to_cell))
    site_indptr = np.empty(len(node_to_cell) + 1, dtype=np.int64)
    site_indptr[0] = 0
    np.cumsum(site_count_by_node, out=site_indptr[1:])
    site_classes = _column(sites, "class_id", np.int64)
    if np.any(site_classes < 0):
        raise ValueError("atlas nature polygons include an unknown class")
    return site_indptr, mapped_sites, site_classes


def _atlas_origin_attributes(
    connection: duckdb.DuckDBPyConnection,
    path: Path,
    origin_cells: np.ndarray,
    resolution_m: int,
) -> tuple[np.ndarray, list[float | None]]:
    """Read resident totals and mean income from the configured origin product."""
    cells = np.asarray(origin_cells, dtype=np.int64)
    connection.register("_atlas_origins", pa.table({"cell_id": cells}))
    if resolution_m == 200:
        population_name = "ind"
        income_expression = (
            "CASE WHEN o.ind > 0 THEN o.ind_snv / o.ind END"
        )
    elif resolution_m == 1000:
        population_name = "individuals"
        income_expression = "o.income_snv_mean"
    else:
        raise ValueError(f"unsupported atlas origin resolution: {resolution_m}")
    table = connection.execute(
        f"""
        SELECT a.cell_id, o.{population_name} AS individuals,
               {income_expression} AS income_snv_mean
        FROM _atlas_origins a
        LEFT JOIN read_parquet(?) o USING (cell_id)
        ORDER BY a.cell_id
        """,
        [str(path)],
    ).to_arrow_table()
    if table.column("individuals").null_count:
        raise ValueError("atlas origins lack resident counts")
    individuals = _column(table, "individuals", np.float64)
    if np.any(individuals <= 0):
        raise ValueError("atlas origins must have positive resident counts")
    income = table.column("income_snv_mean").to_pylist()
    if len(income) != len(cells):
        raise ValueError("atlas origin attributes do not align with origin cells")
    return individuals, income


def _atlas_schema(
    service_groups: tuple[str, ...],
    nature_classes: tuple[str, ...],
    accessibility_minutes: tuple[int, int],
    *,
    include_opportunities: bool = True,
) -> pa.Schema:
    fields = [
        ("origin_cell", pa.int64()),
        ("individuals", pa.float32()),
        ("income_snv_mean", pa.float32()),
    ]
    if include_opportunities:
        for kind in ("jobs", *service_groups):
            fields.extend(
                [
                    *(
                        (
                            f"{kind}_within_{minutes}min",
                            pa.float32() if kind == "jobs" else pa.int64(),
                        )
                        for minutes in accessibility_minutes
                    ),
                    (f"{kind}_nearest_time_10s", pa.uint16()),
                ]
            )
    for kind in (*nature_classes, "all"):
        fields.extend(
            [
                *(
                    (f"nature_{kind}_sites_{minutes}min", pa.int64())
                    for minutes in accessibility_minutes
                ),
                (f"nature_{kind}_nearest_time_10s", pa.uint16()),
            ]
        )
    return pa.schema(fields)


def _atlas_rows(
    origin_cell: int,
    individuals: float,
    income_snv_mean: float | None,
    products: AtlasProducts,
    service_groups: tuple[str, ...],
    nature_classes: tuple[str, ...],
    accessibility_minutes: tuple[int, int],
) -> dict[str, object]:
    row: dict[str, object] = {
        "origin_cell": origin_cell,
        "individuals": individuals,
        "income_snv_mean": income_snv_mean,
    }
    if products.counts_by_threshold.shape[0]:
        for index, kind in enumerate(("jobs", *service_groups)):
            for threshold, minutes in enumerate(accessibility_minutes):
                count = products.counts_by_threshold[index, threshold]
                row[f"{kind}_within_{minutes}min"] = (
                    round(float(count), 1) if kind == "jobs" else int(count)
                )
            nearest = products.nearest_times_s[index]
            row[f"{kind}_nearest_time_10s"] = (
                None if not np.isfinite(nearest) else int(np.rint(nearest / 10.0))
            )
    for index, kind in enumerate((*nature_classes, "all")):
        for threshold, minutes in enumerate(accessibility_minutes):
            row[f"nature_{kind}_sites_{minutes}min"] = int(
                products.nature_counts_by_threshold[index, threshold]
            )
        nearest = products.nature_nearest_times_s[index]
        row[f"nature_{kind}_nearest_time_10s"] = (
            None if not np.isfinite(nearest) else int(np.rint(nearest / 10.0))
        )
    return row


def _run_atlas(
    connection: duckdb.DuckDBPyConnection,
    inputs: SearchInputs,
    paths: RunPaths,
    *,
    root: Path,
    state: int,
    area: str,
    mode: Mode,
    resolution_m: int,
    od_config: OdConfig,
    destination_config: DestinationsConfig,
    service_config: ServicesConfig,
    energy_config: EnergyConfig,
    period: str | None,
    scenario: str | None = None,
    atlas_fingerprint: str | None = None,
    output_directory: Path | None = None,
    output_mode: str | None = None,
    nature_classes: tuple[str, ...] | None = None,
    include_opportunities: bool = True,
    force: bool = False,
) -> dict[str, object]:
    if paths.nature_polygons is None:
        raise ValueError("atlas runs need the national nature polygon path")
    if not paths.nature_polygons.is_file():
        raise FileNotFoundError(paths.nature_polygons)
    if tuple(destination_config.service_groups) != tuple(service_config.groups):
        raise ValueError("service and destination bit orders disagree")
    service_groups = tuple(destination_config.service_groups)
    nature_classes = (
        tuple(destination_config.nature_classes)
        if nature_classes is None else tuple(nature_classes)
    )
    if not nature_classes or any(
        name not in destination_config.nature_classes for name in nature_classes
    ) or len(nature_classes) != len(set(nature_classes)):
        raise ValueError("atlas nature classes must be a nonempty configured subset")
    minutes = tuple(od_config.atlas_accessibility_minutes)
    thresholds_s = tuple(float(value * 60) for value in minutes)
    product_inputs = inputs.product_inputs
    service_groups = (
        tuple(destination_config.service_groups) if include_opportunities else ()
    )
    if include_opportunities:
        try:
            jobs_index = tuple(od_config.od_counted_types).index("jobs")
        except ValueError as exc:
            raise ValueError(
                "atlas O-D counted types must include total jobs"
            ) from exc
        opportunity_counts = np.empty(
            (len(inputs.node_to_cell), len(service_groups) + 1), dtype=np.float64
        )
        job_counts = product_inputs.counts[:, jobs_index]
        service_counts = product_inputs.nearest_sizes[:, : len(service_groups)]
        if not np.isfinite(job_counts).all() or np.any(job_counts < 0):
            raise ValueError("atlas jobs must be finite and non-negative")
        if (
            not np.isfinite(service_counts).all()
            or np.any(service_counts < 0)
            or np.any(service_counts != np.floor(service_counts))
        ):
            raise ValueError("atlas service counts must be non-negative integers")
        opportunity_counts[:, 0] = job_counts
        opportunity_counts[:, 1:] = service_counts
    else:
        opportunity_counts = np.empty((len(inputs.node_to_cell), 0), dtype=np.float64)
    nearest_flags = opportunity_counts > 0
    if include_opportunities:
        nearest_flags[:, 0] = job_counts >= destination_config.jobs_minimum
    terminal = _terminal_values(
        mode,
        product_inputs.density_class_ids,
        energy_config,
        time_only=True,
    )
    site_indptr, site_indices, site_classes = _atlas_site_arrays(
        connection,
        paths.nature_polygons,
        inputs.node_to_cell,
        nature_classes,
        resolution_m,
        paths.nature_sites,
    )
    products = AtlasProducts(
        opportunity_counts,
        nearest_flags,
        site_indptr,
        site_indices,
        site_classes,
        nature_class_count=len(nature_classes),
        destination_time_s=terminal.destination_time_s,
        thresholds_s=thresholds_s,
        stop_when_complete=mode == "car",
    )
    attributes = _atlas_origin_attributes(
        connection, paths.origins, inputs.origin_cells, resolution_m
    )
    if mode == "car":
        period = period or od_config.atlas_car_period
        if period not in od_config.od_car_periods:
            raise ValueError(f"unconfigured atlas car period: {period}")
    else:
        if period not in (None, "free_flow"):
            raise ValueError(f"{mode} atlas runs only support free flow")
        period = "free_flow"
    period_graph = (
        _period_graph(inputs.graph, period, time_only=True)
        if mode == "car"
        else inputs.graph
    )
    workspace = SearchWorkspace(period_graph, ())
    if output_directory is None:
        output_directory = (
            root
            / od_config.atlas_results_directory
            / f"state={state}"
            / f"scenario={scenario or od_config.od_scenario}"
            / f"mode={output_mode or mode}"
            / f"area={area}"
        )
        if mode == "car" and period != od_config.atlas_car_period:
            output_directory /= f"period={period}"
    output_directory.mkdir(parents=True, exist_ok=True)
    output_path = output_directory / "atlas.parquet"
    temporary_path = output_path.with_suffix(".tmp.parquet")
    schema = _atlas_schema(
        service_groups,
        nature_classes,
        minutes,
        include_opportunities=include_opportunities,
    )
    batch_size = od_config.origin_batch_size
    elapsed_s = 0.0
    null_nearest = np.zeros(
        len(service_groups) + 1 if include_opportunities else 0,
        dtype=np.int64,
    )
    null_nature_nearest = np.zeros(len(nature_classes) + 1, dtype=np.int64)
    batch_directory = (
        root / od_config.interim_directory / f"state={state}"
        / f"scenario={scenario or od_config.od_scenario}"
        / f"mode={output_mode or mode}" / f"area={area}"
        / f"period={period}" / "atlas"
        if atlas_fingerprint is not None else None
    )
    try:
        with pq.ParquetWriter(temporary_path, schema, compression="zstd") as writer:
            for start in range(0, len(inputs.origin_cells), batch_size):
                end = min(start + batch_size, len(inputs.origin_cells))
                part = (
                    batch_directory / f"batch_{start}_{end}.parquet"
                    if batch_directory is not None else None
                )
                marker = part.with_suffix(".json") if part is not None else None
                if (
                    part is not None and marker is not None
                    and atlas_fingerprint is not None and not force
                    and checkpoint_matches(marker, atlas_fingerprint, (part,))
                ):
                    metadata = read_checkpoint(marker)
                    if metadata is None or not isinstance(metadata.get("stats"), dict):
                        raise ValueError(
                            f"atlas batch checkpoint lacks statistics: {marker}"
                        )
                    batch_elapsed = metadata["stats"].get("search_elapsed_s")
                    if not isinstance(batch_elapsed, (int, float)):
                        raise ValueError(
                            f"atlas batch checkpoint lacks timing: {marker}"
                        )
                    table = pq.ParquetFile(part).read()
                    if table.schema != schema or len(table) != end - start:
                        raise ValueError(f"invalid atlas batch: {part}")
                else:
                    buffered: list[dict[str, object]] = []
                    batch_elapsed = 0.0
                    for index in range(start, end):
                        source_node = int(inputs.origin_nodes[index])
                        products.set_origin(source_node)
                        started = time.perf_counter()
                        search(
                            period_graph,
                            workspace,
                            np.asarray([source_node], dtype=np.int32),
                            np.asarray(
                                [terminal.source_time_s[source_node]], dtype=np.float64
                            ),
                            od_config.cutoff_s_by_mode[mode],
                            products=products,
                        )
                        batch_elapsed += time.perf_counter() - started
                        buffered.append(
                            _atlas_rows(
                                int(inputs.origin_cells[index]),
                                float(attributes[0][index]),
                                attributes[1][index],
                                products,
                                service_groups,
                                nature_classes,
                                minutes,
                            )
                        )
                    table = pa.Table.from_pylist(buffered, schema=schema)
                    if (
                        part is not None and marker is not None
                        and atlas_fingerprint is not None
                    ):
                        from common.fileio import replace_with_retry

                        part.parent.mkdir(parents=True, exist_ok=True)
                        part_temporary = part.with_suffix(".tmp.parquet")
                        try:
                            pq.write_table(table, part_temporary, compression="zstd")
                            replace_with_retry(part_temporary, part)
                        finally:
                            part_temporary.unlink(missing_ok=True)
                        write_checkpoint(
                            marker, atlas_fingerprint, (part,),
                            stats={"search_elapsed_s": batch_elapsed},
                        )
                elapsed_s += batch_elapsed
                if include_opportunities:
                    for index, kind in enumerate(("jobs", *service_groups)):
                        null_nearest[index] += table[
                            f"{kind}_nearest_time_10s"
                        ].null_count
                for index, kind in enumerate((*nature_classes, "all")):
                    null_nature_nearest[index] += table[
                        f"nature_{kind}_nearest_time_10s"
                    ].null_count
                writer.write_table(table)
        from common.fileio import replace_with_retry

        replace_with_retry(temporary_path, output_path)
    except Exception:
        if temporary_path.exists():
            temporary_path.unlink()
        raise
    return {
        "status": "complete",
        "output": output_path,
        "scenario": scenario or od_config.od_scenario,
        "origins": len(inputs.origin_cells),
        "period": period,
        "search_elapsed_s": elapsed_s,
        "search_ms_per_origin": (
            1000.0 * elapsed_s / len(inputs.origin_cells)
            if len(inputs.origin_cells)
            else 0.0
        ),
        "null_nearest": (
            {
                name: int(count)
                for name, count in zip(
                    ("jobs", *service_groups), null_nearest, strict=True
                )
            }
            if include_opportunities else {}
        ),
        "null_nature_nearest": {
            name: int(count)
            for name, count in zip(
                (*nature_classes, "all"), null_nature_nearest, strict=True
            )
        },
    }


def _period_graph(
    graph: CSRGraph, period: str, *, time_only: bool = False
) -> CSRGraph:
    if period == "free_flow":
        time_name = "time_ff_s"
    else:
        time_name = f"time_{period}_s"
    if time_name not in graph.weights:
        raise ValueError(f"combined car graph has no {period} period weight")
    if "time_ff_s" not in graph.weights:
        raise ValueError("combined car graph has no free-flow time weight")
    if time_only:
        return replace(graph, weights={"time_s": graph.weights[time_name]})
    return replace(
        graph,
        weights={
            **graph.weights,
            "time_s": graph.weights[time_name],
            "energy_kj": np.zeros_like(graph.weights["energy_kj"]),
        },
    )


def _driving_energy_params(config: EnergyConfig) -> tuple[float, float, float]:
    """Return free/congested kJ/min and rho cap from section 9.6 config."""
    free_flow = activity_rate_kj_per_min(
        config.activity_rates["driving_free_flow"],
        config.rate_set,
        config.reference_mass_kg,
    )
    congested = config.car.r_congested_cap_kj_per_min
    if congested < free_flow:
        raise ValueError("congested driving rate must not be below free-flow rate")
    return free_flow, congested, config.car.congestion_rho_max


def _load_intra_edge_medians(
    connection: duckdb.DuckDBPyConnection,
    path: Path,
    mode: Mode,
    period: str,
    origin_cells: np.ndarray,
    energy: EnergyConfig,
) -> dict[int, IntraCellEdgeMedians]:
    """Get medians of outgoing adjacent grid edges for each origin cell."""
    origin_cells = np.unique(np.asarray(origin_cells, dtype=np.int64))
    connection.register("_od_intra_origins", pa.table({"cell_id": origin_cells}))
    connection.execute(
        "CREATE OR REPLACE TEMP TABLE _od_intra_sources AS "
        "SELECT cell_id, cell_id AS from_cell FROM _od_intra_origins"
    )
    if mode == "bike":
        query = """
            SELECT o.cell_id,
                   median(e.distance_m / e.straight_m) AS detour_ratio,
                   median(e.distance_m / e.time_s) AS speed_m_s,
                   0.0::DOUBLE AS free_flow_speed_m_s,
                   median((e.energy_per_kg_kj_per_kg * ? + e.pedalling_energy_kj
                       + e.energy_step_kj) / e.distance_m)
                       AS body_energy_kj_per_m,
                   median((e.energy_per_kg_kj_per_kg * ? + e.energy_drag_kj)
                       / e.distance_m) AS fixed_energy_kj_per_m
            FROM _od_intra_sources o
            JOIN read_parquet(?) e ON e.from_cell = o.from_cell
            WHERE e.ring = 'adjacent' AND e.distance_m > 0
              AND e.straight_m > 0 AND e.time_s > 0
            GROUP BY o.cell_id ORDER BY o.cell_id
            """
        parameters = [
            energy.reference_mass_kg,
            energy.bike.bike_mass_kg,
            str(path),
        ]
    else:
        period_time = (
            "time_ff_s" if period == "free_flow" else f"time_{period}_s"
        )
        query = f"""
            SELECT o.cell_id,
                   median(e.distance_m / e.straight_m) AS detour_ratio,
                   median(e.distance_m / e."{period_time}") AS speed_m_s,
                   median(e.distance_m / e.time_ff_s) AS free_flow_speed_m_s,
                   0.0::DOUBLE AS body_energy_kj_per_m,
                   0.0::DOUBLE AS fixed_energy_kj_per_m
            FROM _od_intra_sources o
            JOIN read_parquet(?) e ON e.from_cell = o.from_cell
            WHERE e.ring = 'adjacent' AND e.distance_m > 0
              AND e.straight_m > 0 AND e."{period_time}" > 0
              AND e.time_ff_s > 0
            GROUP BY o.cell_id ORDER BY o.cell_id
            """
        parameters = [str(path)]
    rows = connection.execute(query, parameters).to_arrow_table()
    cells = _column(rows, "cell_id", np.int64)
    if len(cells) != len(origin_cells):
        missing = np.setdiff1d(origin_cells, cells)
        connection.register("_od_intra_missing", pa.table({"cell_id": missing}))
        time_name = "time_s" if mode == "bike" else (
            "time_ff_s" if period == "free_flow" else f"time_{period}_s"
        )
        connection.execute(
            f"""INSERT INTO _od_intra_sources
            SELECT DISTINCT m.cell_id, e.to_cell
            FROM _od_intra_missing m
            JOIN read_parquet(?) e ON e.from_cell = m.cell_id
            WHERE e.ring = 'adjacent' AND e.distance_m = 0
              AND e."{time_name}" = 0""",
            [str(path)],
        )
        rows = connection.execute(query, parameters).to_arrow_table()
        cells = _column(rows, "cell_id", np.int64)
        recovered = np.intersect1d(missing, cells)
        if len(recovered):
            _LOGGER.warning(
                "Using adjacent edges of zero-cost connected neighbours for "
                "%d intra-cell origins (examples: %s)",
                len(recovered),
                recovered[:5].tolist(),
            )
    if len(cells) != len(origin_cells) or not np.array_equal(cells, origin_cells):
        missing = np.setdiff1d(origin_cells, cells)
        raise ValueError(
            "origin cells lack usable adjacent grid edges: "
            f"{missing[:5].tolist()}"
        )
    values = tuple(
        _column(rows, name, np.float64)
        for name in (
            "detour_ratio",
            "speed_m_s",
            "free_flow_speed_m_s",
            "body_energy_kj_per_m",
            "fixed_energy_kj_per_m",
        )
    )
    if any(not np.isfinite(column).all() for column in values):
        raise ValueError("intra-cell edge medians must be finite")
    return {
        int(cell): IntraCellEdgeMedians(
            float(detour),
            float(speed),
            float(free_speed),
            float(body_rate),
            float(fixed_rate),
        )
        for cell, detour, speed, free_speed, body_rate, fixed_rate in zip(
            cells, *values, strict=True
        )
    }


def _intra_cell_trip(
    mode: Mode,
    medians: IntraCellEdgeMedians,
    origin_node: int,
    terminal: TerminalValues,
    energy: EnergyConfig,
    mean_distance_m: float,
) -> IntraCellTrip:
    """Estimate a 1 km cell's trip from adjacent-edge medians (section 10.3)."""
    if (
        not np.isfinite(mean_distance_m)
        or mean_distance_m <= 0
        or not np.isfinite(medians.detour_ratio)
        or medians.detour_ratio <= 0
        or not np.isfinite(medians.speed_m_s)
        or medians.speed_m_s <= 0
        or not 0 <= origin_node < len(terminal.source_time_s)
    ):
        raise ValueError("intra-cell distance, edge medians or origin are invalid")
    distance_m = mean_distance_m * medians.detour_ratio
    network_time_s = distance_m / medians.speed_m_s
    time_s = (
        network_time_s
        + terminal.source_time_s[origin_node]
        + terminal.destination_time_s[origin_node]
    )
    source_energy = terminal.source_energy_kj[origin_node]
    destination_energy = terminal.destination_energy_kj[origin_node]
    if mode == "car":
        if (
            not np.isfinite(medians.free_flow_speed_m_s)
            or medians.free_flow_speed_m_s <= 0
        ):
            raise ValueError("car intra-cell edges need a positive free-flow speed")
        free_flow_time_s = distance_m / medians.free_flow_speed_m_s
        rho = network_time_s / free_flow_time_s
        free_rate, congested_rate, rho_max = _driving_energy_params(energy)
        rate = driving_rate_kj_per_min(
            rho, rho_max, free_rate, congested_rate
        )
        network_energy = rate * network_time_s / 60.0
        return IntraCellTrip(
            distance_m,
            network_time_s,
            time_s,
            network_energy + source_energy + destination_energy,
        )
    if not np.isfinite(
        (medians.body_energy_kj_per_m, medians.fixed_energy_kj_per_m)
    ).all():
        raise ValueError("bike intra-cell edge energy rates must be finite")
    body_energy = distance_m * medians.body_energy_kj_per_m
    fixed_energy = (
        distance_m * medians.fixed_energy_kj_per_m
        + source_energy
        + destination_energy
    )
    if body_energy + fixed_energy < 0:
        raise ValueError("bike intra-cell total energy must be non-negative")
    return IntraCellTrip(
        distance_m,
        network_time_s,
        time_s,
        body_energy + fixed_energy,
        body_energy,
        fixed_energy,
    )


def _max_accumulated(
    edge_values: np.ndarray,
    edge_times: np.ndarray,
    cutoff_s: float,
    node_count: int,
) -> float:
    zero_time = edge_times == 0
    positive_time = ~zero_time
    rate = (
        float(np.max(edge_values[positive_time] / edge_times[positive_time]))
        if np.any(positive_time)
        else 0.0
    )
    zero_bound = (
        float(np.max(edge_values[zero_time])) * max(node_count - 1, 0)
        if np.any(zero_time)
        else 0.0
    )
    return rate * cutoff_s + zero_bound


def _terminal_values(
    mode: Mode,
    density_class_ids: np.ndarray,
    config: EnergyConfig,
    *,
    time_only: bool = False,
) -> TerminalValues:
    """Build configured section 9.6/9.7 end legs for each local class."""
    density_class_ids = np.asarray(density_class_ids, dtype=np.int8)
    if density_class_ids.ndim != 1:
        raise ValueError("density class IDs must be one-dimensional")
    valid = density_class_ids >= 0
    if np.any(density_class_ids[valid] >= len(_DENSITY_CLASSES)):
        raise ValueError("density class ID is outside the configured classes")
    source_time = np.zeros(len(density_class_ids), dtype=np.float64)
    destination_time = np.zeros_like(source_time)
    source_energy = np.zeros_like(source_time)
    destination_energy = np.zeros_like(source_time)

    if mode == "walk":
        return TerminalValues(
            source_time, destination_time, source_energy, destination_energy
        )

    if mode == "bike":
        duration_s = config.bike.get_park_min * 60.0
        if not time_only:
            energy_kj = sedentary_energy_kj(
                activity_rate_kj_per_min(
                    config.activity_rates["standing_relaxed"],
                    config.rate_set,
                    config.reference_mass_kg,
                ),
                duration_s,
            ),
            source_energy[valid] = energy_kj
            destination_energy[valid] = energy_kj
        source_time[valid] = duration_s
        destination_time[valid] = duration_s
        return TerminalValues(
            source_time, destination_time, source_energy, destination_energy
        )

    walk_rate_set = config.rate_set
    v0_m_per_s = config.walking.v0_kmh * 1000.0 / 3600.0

    def flat_walk_energy(duration_s: float) -> float:
        _, energy_kj = walking_time_and_energy(
            [(duration_s * v0_m_per_s, 0.0)],
            config.reference_mass_kg,
            config.walking.v0_kmh,
            config.walking.c0_j_per_kg_m[walk_rate_set],
            config.walking.gradient_polynomial_j_per_kg_m,
        )
        return energy_kj

    driving_rate = 0.0
    if not time_only:
        driving_rate = activity_rate_kj_per_min(
            config.activity_rates["driving_free_flow"],
            config.rate_set,
            config.reference_mass_kg,
        )
    for class_id, name in enumerate(_DENSITY_CLASSES):
        selected = density_class_ids == class_id
        if not np.any(selected):
            continue
        walk_half_s = config.car.walk_to_car.total_min_by_density[name] * 30.0
        parking_s = config.car.parking_search_min_by_density[name] * 60.0
        source_time[selected] = walk_half_s
        destination_time[selected] = walk_half_s + parking_s
        if not time_only:
            source_energy[selected] = flat_walk_energy(walk_half_s)
            destination_energy[selected] = (
                flat_walk_energy(walk_half_s)
                + sedentary_energy_kj(driving_rate, parking_s)
            )
    return TerminalValues(
        source_time, destination_time, source_energy, destination_energy
    )


def _source_secondary(
    mode: Mode, names: tuple[str, ...], source_energy_kj: float
) -> np.ndarray:
    """Place origin terminal energy in search totals and bike fixed energy."""
    values = np.zeros((1, len(names)), dtype=np.float64)
    values[0, names.index("energy_kj")] = source_energy_kj
    if mode == "bike":
        values[0, names.index("energy_fixed_kj")] = source_energy_kj
    return values


def _bin_counts(
    graph: CSRGraph,
    cutoff_s: float,
    time_width_s: float,
    distance_width_m: float,
    energy_width_kj: float,
    terminal_energy_kj: float = 0.0,
    maximum_driving_energy_kj: float = 0.0,
    maximum_intra_distance_m: float = 0.0,
    maximum_intra_energy_kj: float = 0.0,
) -> tuple[int, int, int]:
    time_bins = int(np.floor(cutoff_s / time_width_s)) + 1
    distance_max = _max_accumulated(
        graph.weights["distance_m"],
        graph.weights["time_s"],
        cutoff_s,
        len(graph.node_ids),
    ) + maximum_intra_distance_m
    energy_max = _max_accumulated(
        graph.weights["energy_kj"],
        graph.weights["time_s"],
        cutoff_s,
        len(graph.node_ids),
    ) + terminal_energy_kj + maximum_driving_energy_kj + maximum_intra_energy_kj
    return (
        time_bins,
        int(np.floor(distance_max / distance_width_m)) + 1,
        int(np.floor(energy_max / energy_width_kj)) + 1,
    )


def _curves_to_rows(
    origin_cell: int,
    products: Products,
    counted_types: tuple[str, ...],
    metric_names: tuple[str, str, str],
) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for metric_index, metric in enumerate(metric_names):
        type_indices, bins = np.nonzero(products.curves[metric_index])
        values = products.curves[metric_index][type_indices, bins]
        rows.extend(
            {
                "origin_cell": origin_cell,
                "metric": metric,
                "type": counted_types[int(type_index)],
                "bin": int(bin_index),
                "count": float(value),
            }
            for type_index, bin_index, value in zip(
                type_indices, bins, values, strict=True
            )
        )
    return rows


def _product_rows(
    origin_cell: int,
    products: Products,
    result: SearchResult,
    node_to_cell: np.ndarray,
    counted_types: tuple[str, ...],
    nearest_types: tuple[str, ...],
    mode: Mode,
    resolution_m: int,
) -> tuple[list[dict[str, object]], list[dict[str, object]], list[dict[str, object]]]:
    od_nodes = products.od_nodes[: products.od_count]
    od_cells = node_to_cell[od_nodes]
    if np.any(od_cells < 0):
        raise ValueError("O-D product contains a non-cell graph node")
    od_costs = products.od_costs[: products.od_count]
    od_rows: list[dict[str, object]] = []
    if mode == "bike":
        secondary = result.workspace.secondary[od_nodes]
        body_index = result.workspace.secondary_names.index("energy_body_kj")
        fixed_index = result.workspace.secondary_names.index("energy_fixed_kj")
        for index, destination_cell in enumerate(od_cells):
            od_rows.append(
                {
                    "origin_cell": origin_cell,
                    "destination_cell": int(destination_cell),
                    "level": resolution_m,
                    "time_s": float(od_costs[index, 0]),
                    "network_time_s": float(od_costs[index, 3]),
                    "distance_m": float(od_costs[index, 1]),
                    "energy_kj": float(od_costs[index, 2]),
                    "energy_body_kj": float(secondary[index, body_index]),
                    "energy_fixed_kj": float(
                        secondary[index, fixed_index]
                        + products.destination_energy_kj[od_nodes[index]]
                    ),
                }
            )
    else:
        od_rows.extend(
            {
                "origin_cell": origin_cell,
                "destination_cell": int(destination_cell),
                "level": resolution_m,
                "time_s": float(od_costs[index, 0]),
                "network_time_s": float(od_costs[index, 3]),
                "distance_m": float(od_costs[index, 1]),
                "energy_kj": float(od_costs[index, 2]),
            }
            for index, destination_cell in enumerate(od_cells)
        )

    curves = _curves_to_rows(
        origin_cell, products, counted_types, ("time", "distance", "energy")
    )
    nearest_rows: list[dict[str, object]] = []
    for kind, name in enumerate(nearest_types):
        count = int(products.nearest_counts[kind])
        if count == 0:
            continue
        nodes = products.nearest_nodes[kind, :count]
        cells = node_to_cell[nodes]
        if np.any(cells < 0):
            raise ValueError("nearest product contains a non-cell graph node")
        sizes = products.nearest_values[kind, :count]
        ranks = np.cumsum(sizes, dtype=np.int64) - sizes + 1
        costs = products.nearest_costs[kind, :count]
        nearest_rows.extend(
            {
                "origin_cell": origin_cell,
                "type": name,
                "rank": int(rank),
                "destination_cell": int(destination_cell),
                "time_s": float(cost[0]),
                "distance_m": float(cost[1]),
                "energy_kj": float(cost[2]),
                "count": int(size),
            }
            for rank, destination_cell, cost, size in zip(
                ranks, cells, costs, sizes, strict=True
            )
        )
    return od_rows, curves, nearest_rows


def _set_intra_bike_components(
    result: SearchResult,
    origin_node: int,
    trip: IntraCellTrip,
    terminal: TerminalValues,
) -> None:
    """Set bike self-trip energy components for O-D serialization, in kJ."""
    if trip.energy_body_kj is None or trip.energy_fixed_kj is None:
        raise ValueError("bike intra-cell trip lacks energy components")
    body_index = result.workspace.secondary_names.index("energy_body_kj")
    fixed_index = result.workspace.secondary_names.index("energy_fixed_kj")
    result.workspace.secondary[origin_node, body_index] = trip.energy_body_kj
    result.workspace.secondary[origin_node, fixed_index] = (
        trip.energy_fixed_kj - terminal.destination_energy_kj[origin_node]
    )


def _table(rows: list[dict[str, object]], schema: pa.Schema) -> pa.Table:
    return pa.Table.from_pylist(rows, schema=schema)


def _tile_names(
    origin_cells: np.ndarray, tile_size_m: int, resolution_m: int
) -> np.ndarray:
    northing_m = (origin_cells // _CELL_ID_BASE) * resolution_m
    easting_m = (origin_cells % _CELL_ID_BASE) * resolution_m
    northing_tile = (northing_m // tile_size_m) * tile_size_m
    easting_tile = (easting_m // tile_size_m) * tile_size_m
    northing_text = northing_tile.astype(str)
    easting_text = easting_tile.astype(str)
    return np.char.add(
        np.char.add(np.char.add("N", northing_text), "E"), easting_text
    )


def _fingerprint(
    paths: tuple[Path, ...],
    *,
    state: int,
    area: str,
    mode: Mode,
    period: str,
    cutoff_s: float,
    config: OdConfig,
) -> str:
    signatures = []
    for path in sorted(set(paths)):
        if path.name == "od.yaml":
            continue
        stat = path.stat()
        signatures.append((str(path.resolve()), stat.st_size, stat.st_mtime_ns))
    config_values = config.model_dump(mode="json")
    config_values.pop("od_car_periods")
    config_values.pop("survey_check")
    payload = {
        "inputs": signatures,
        "state": state,
        "area": area,
        "mode": mode,
        "period": period,
        "cutoff_s": cutoff_s,
        "config": config_values,
    }
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, default=str).encode()
    ).hexdigest()


def _append_log(path: Path, message: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as stream:
        stream.write(message + "\n")


def _write_run_summary(
    path: Path,
    state: int,
    area: str,
    mode: Mode,
    period_stats: dict[str, dict[str, object]],
    extra: dict[str, object] | None = None,
) -> None:
    lines = [
        f"# O-D pilot run: {state} / {area} / {mode}",
        "",
        "- Status: complete",
        f"- Origins per period: {next(iter(period_stats.values()))['origins']:,}",
        *(f"- {key}: {value}" for key, value in (extra or {}).items()),
        "",
        "| Period | ms/origin | Searches | Cutoff hits | Energy unit (kJ) |",
        "|---|---:|---:|---:|---:|",
    ]
    for period, stats in period_stats.items():
        searches = int(stats["searches"])
        hits = int(stats["cutoff_hits"])
        elapsed = float(stats["elapsed_s"])
        lines.append(
            f"| {period} | {elapsed * 1000 / searches:.3f} | {searches:,} | "
            f"{hits:,} ({100 * hits / searches:.1f}%) | "
            f"{float(stats['energy_unit_kj']):g} |"
        )
    for period, stats in period_stats.items():
        elapsed = float(stats["elapsed_s"])
        lines.extend(
            [
                "",
                f"## {period}",
                "",
                f"- Search time: {elapsed:.3f} s",
                f"- Energy overflow rows at 0.1 kJ: {stats['overflow_rows_at_100j']:,}",
                f"- Maximum curve bins: {stats['maximum_bins']}",
                "- Outputs:",
            ]
        )
        for name, info in stats["outputs"].items():
            lines.append(
                f"  - {name}: {info['rows']:,} rows, {info['bytes'] / 1_000_000:.3f} MB"
            )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _walk_detour_path(
    root: Path, od_config: OdConfig, state: int, area: str, scenario: str
) -> Path:
    return (
        root
        / od_config.interim_directory
        / f"state={state}"
        / f"area={area}"
        / f"scenario={scenario}"
        / "mode=walk"
        / "walk_intra_detour.parquet"
    )


def _walk_intra_trips(
    inputs: SearchInputs,
    workspace: SearchWorkspace,
    od_config: OdConfig,
    energy: EnergyConfig,
    cutoff_s: float,
    detour_path: Path,
    fingerprint: str,
    log_path: Path,
) -> tuple[dict[int, IntraCellTrip], dict[str, object]]:
    """Self-pair trips of 200 m origins from their median neighbour detour.

    Distance is the configured mean distance times the origin's median detour
    (network over straight-line distance to its reached adjacent cells); origins
    with none use the pilot median and are logged as a warning.
    """
    cached = read_detours(detour_path, fingerprint)
    if cached is None:
        points = inputs.points
        if points is None:
            raise ValueError("walk inputs lack the 200 m point table")
        point_cells = _column(points, "cell_id", np.int64)
        point_nodes, found = _find_graph_nodes(
            _cell_node_index(inputs.node_to_cell), point_cells
        )
        if not np.all(found):
            raise ValueError("200 m points are absent from the walk graph")
        ratios, counts = neighbour_detours(
            inputs.graph,
            workspace,
            cutoff_s,
            inputs.origin_cells,
            inputs.origin_nodes,
            point_cells,
            point_nodes,
            _column(points, "x", np.float64),
            _column(points, "y", np.float64),
        )
        detours, fallback, pilot_median = resolve_detours(ratios, counts)
        write_detours(
            detour_path,
            fingerprint,
            inputs.origin_cells,
            detours,
            counts,
            fallback,
            pilot_median,
        )
    else:
        _, detours, counts, fallback, pilot_median = cached
    if np.any(fallback):
        listed = inputs.origin_cells[fallback]
        message = (
            f"{len(listed)} walk origins have no reached adjacent 200 m cell and "
            f"use the pilot median detour {pilot_median:.4f}; first 10: "
            f"{listed[:10].tolist()} (full list in {detour_path})"
        )
        _LOGGER.warning(message)
        _append_log(log_path, "WARNING " + message)
    trips = {}
    for cell, detour in zip(inputs.origin_cells, detours, strict=True):
        distance_m, time_s, energy_kj = walk_self_trip(
            od_config.walk_intra_cell_mean_distance_m, float(detour), energy
        )
        trips[int(cell)] = IntraCellTrip(distance_m, time_s, time_s, energy_kj)
    summary = {
        "pilot_median_detour": pilot_median,
        "fallback_origins": int(np.count_nonzero(fallback)),
        "detour_path": str(detour_path),
        "reference_mass_kg": energy.reference_mass_kg,
    }
    return trips, summary


def run_od(
    state: int,
    area: str,
    mode: Mode,
    *,
    force: bool = False,
    output_products: Literal["full", "atlas"] = "full",
    period: str | None = None,
    scenario: str | None = None,
    root: Path = Path("."),
) -> dict[str, object]:
    """Run exact heap searches and checkpoint long-form section 10 products."""
    if output_products not in ("full", "atlas"):
        raise ValueError(f"unknown O-D products option: {output_products}")
    if scenario is not None and (
        scenario != "cap45" or mode != "car" or output_products != "atlas"
    ):
        raise ValueError("cap45 is supported only for car atlas products")
    root = root.resolve()
    if scenario == "cap45":
        from mobgrid.layers.cap45_pipeline import validate_cap45_layers

        validate_cap45_layers(root, state, area)
    od_path = root / "config" / "od.yaml"
    search_path = root / "config" / "search.yaml"
    network_path = root / "config" / "network.yaml"
    energy_path = root / "config" / "energy.yaml"
    destinations_config_path = root / "config" / "destinations.yaml"
    services_config_path = root / "config" / "services.yaml"
    origins_config_path = root / "config" / "origins.yaml"
    pilot_config_path = root / "config" / "pilot.yaml"
    od_config = load_od_config(od_path)
    search_config = load_search_config(search_path)
    network = load_network_config(network_path)
    energy_config = load_energy_config(energy_path)
    pilot = load_pilot_config(pilot_config_path)
    destination_config = load_destinations_config(destinations_config_path)
    service_config = load_services_config(services_config_path)
    if state not in od_config.od_states or state not in pilot.years:
        raise ValueError(f"unsupported O-D state: {state}")
    if period is not None and (
        (mode == "car" and period not in od_config.od_car_periods)
        or (mode != "car" and period != "free_flow")
    ):
        raise ValueError(f"unsupported {mode} O-D period: {period}")
    if destination_config.scenario != od_config.od_scenario:
        raise ValueError("O-D scenario differs from the configured pilot scenario")
    if tuple(destination_config.service_groups) != tuple(service_config.groups):
        raise ValueError("service and destination bit orders disagree")
    if tuple(destination_config.nature_classes) != (
        "forest",
        "park",
        "sea_beach",
        "river",
    ):
        raise ValueError("nature destination order does not match section 7.4")
    resolution_m = (
        od_config.walk_resolution_m if mode == "walk" else od_config.od_resolution_m
    )
    paths = resolve_run_paths(
        root,
        state,
        area,
        mode,
        resolution_m,
        include_nature_polygons=output_products == "atlas",
        scenario=scenario,
    )
    config_values = tuple(
        path
        for path in (
            search_path,
            network_path,
            energy_path,
            destinations_config_path,
            services_config_path,
            origins_config_path,
            pilot_config_path,
        )
    )
    code_values = (
        Path(__file__),
        Path(inspect.getfile(RawTileWriter)),
        Path(inspect.getfile(Products)),
        Path(inspect.getfile(SearchResult)),
        Path(inspect.getfile(load_graph)),
    )
    graph_inputs = (
        (paths.bike_edges, paths.bike_graph)
        if mode == "bike"
        else (paths.foot_graph,)
        if mode == "walk"
        else (paths.car_graph, paths.car_nodes)
    )
    input_paths = (
        *graph_inputs,
        paths.points,
        paths.boundary,
        paths.jobs,
        paths.origins,
        paths.destinations,
        paths.services,
        paths.nature,
        *((paths.nature_polygons,) if paths.nature_polygons is not None else ()),
        *(() if mode == "walk" else (paths.cell_density,)),
        *config_values,
        *code_values,
        *((paths.car_grid_edges,) if mode == "car" else ()),
    )
    day = date.today().isoformat()
    product_suffix = "_atlas" if output_products == "atlas" else ""
    if scenario is not None:
        product_suffix += f"_{scenario}"
    if period is not None:
        product_suffix += f"_{period}"
    log_path = (
        root
        / od_config.log_directory
        / f"{day}_od_{state}_{area}_{mode}{product_suffix}.log"
    )
    summary_path = (
        root
        / od_config.log_directory
        / f"{day}_od_{state}_{area}_{mode}{product_suffix}_summary.md"
    )
    summary_json_path = summary_path.with_suffix(".json")
    _append_log(log_path, f"Started {mode} {state} {area} force={force}")
    period_stats: dict[str, dict[str, object]] = {}
    walk_summary: dict[str, object] = {}
    try:
        with duckdb.connect() as connection:
            inputs = _load_search_inputs(
                connection,
                paths,
                state,
                mode,
                od_config,
                destination_config,
                service_config,
                od_config.od_scenario,
                resolution_m,
                time_only=output_products == "atlas",
            )
            if output_products == "atlas":
                atlas_fingerprint = (
                    _fingerprint(
                        input_paths, state=state, area=f"{area}:{scenario}",
                        mode=mode, period=period or od_config.atlas_car_period,
                        cutoff_s=od_config.cutoff_s_by_mode[mode], config=od_config,
                    )
                    if scenario is not None else None
                )
                result = _run_atlas(
                    connection,
                    inputs,
                    paths,
                    root=root,
                    state=state,
                    area=area,
                    mode=mode,
                    resolution_m=resolution_m,
                    od_config=od_config,
                    destination_config=destination_config,
                    service_config=service_config,
                    energy_config=energy_config,
                    period=period,
                    scenario=scenario,
                    atlas_fingerprint=atlas_fingerprint,
                    force=force,
                )
                result["summary"] = summary_path
                origin_count = int(result["origins"])
                search_ms_per_origin = float(result["search_ms_per_origin"])
                search_elapsed_s = float(result["search_elapsed_s"])
                output_path = str(result["output"])
                _append_log(
                    log_path,
                    f"Atlas complete: {origin_count} origins; "
                    f"{search_ms_per_origin:.3f} ms/search/origin; "
                    f"output {output_path}",
                )
                summary_path.write_text(
                    "\n".join(
                        [
                            f"# Atlas O-D summary: {state} {area} {mode}",
                            "",
                            f"- Scenario: {result['scenario']}",
                            f"- Origins: {origin_count:,}",
                            f"- Search time: {search_elapsed_s:.3f} s",
                            f"- Search time per origin: "
                            f"{search_ms_per_origin:.3f} ms",
                            f"- Output: `{output_path}`",
                            f"- Null nearest by type: `{result['null_nearest']}`",
                            "- Null nearest nature: "
                            f"`{result['null_nature_nearest']}`",
                        ]
                    )
                    + "\n",
                    encoding="utf-8",
                )
                summary_json_path.write_text(
                    json.dumps(
                        {
                            key: str(value) if isinstance(value, Path) else value
                            for key, value in result.items()
                        },
                        indent=2,
                    )
                    + "\n",
                    encoding="utf-8",
                )
                return result
            graph = inputs.graph
            product_inputs = inputs.product_inputs
            terminal = _terminal_values(
                mode, product_inputs.density_class_ids, energy_config
            )
            origin_cells = inputs.origin_cells
            origin_nodes = inputs.origin_nodes
            tile_size = network.tile_size_m
            origin_tiles = _tile_names(origin_cells, tile_size, resolution_m)
            tile_keys = np.unique(origin_tiles)
            search_modes = (
                (period,)
                if period is not None
                else tuple(od_config.od_car_periods)
                if mode == "car"
                else ("free_flow",)
            )
            raw_base = (
                root
                / od_config.interim_directory
                / f"state={state}"
                / f"area={area}"
                / f"scenario={destination_config.scenario}"
                / f"mode={mode}"
            )
            output_base = (
                root
                / od_config.results_directory
                / f"state={state}"
                / f"area={area}"
                / f"scenario={od_config.od_scenario}"
                / f"mode={mode}"
            )
            for period in search_modes:
                period_graph = (
                    graph if mode in ("bike", "walk") else _period_graph(graph, period)
                )
                period_label = period
                workspace_names = (
                    ("distance_m", "energy_kj", "energy_body_kj", "energy_fixed_kj")
                    if mode == "bike"
                    else ("distance_m", "energy_kj")
                    if mode == "walk"
                    else ("distance_m", "energy_kj", "time_ff_s")
                )
                workspace = SearchWorkspace(period_graph, workspace_names)
                cutoff_s = od_config.cutoff_s_by_mode[mode]
                if mode == "walk":
                    intra_trips, walk_summary = _walk_intra_trips(
                        inputs,
                        workspace,
                        od_config,
                        energy_config,
                        cutoff_s,
                        _walk_detour_path(
                            root, od_config, state, area, destination_config.scenario
                        ),
                        _fingerprint(
                            input_paths,
                            state=state,
                            area=area,
                            mode=mode,
                            period="intra_detour",
                            cutoff_s=cutoff_s,
                            config=od_config,
                        ),
                        log_path,
                    )
                    walk_summary.update(inputs.origin_counts or {})
                else:
                    intra_medians = _load_intra_edge_medians(
                        connection,
                        paths.bike_edges if mode == "bike" else paths.car_grid_edges,
                        mode,
                        period,
                        origin_cells,
                        energy_config,
                    )
                    intra_trips = {
                        int(cell): _intra_cell_trip(
                            mode,
                            intra_medians[int(cell)],
                            int(node),
                            terminal,
                            energy_config,
                            od_config.intra_cell_mean_distance_m,
                        )
                        for cell, node in zip(origin_cells, origin_nodes, strict=True)
                    }
                driving_energy_params = (
                    _driving_energy_params(energy_config)
                    if mode == "car"
                    else None
                )
                maximum_driving_energy_kj = (
                    max(driving_energy_params[:2]) * cutoff_s / 60.0
                    if driving_energy_params is not None
                    else 0.0
                )
                bin_counts = _bin_counts(
                    period_graph,
                    cutoff_s,
                    search_config.time_bin_s,
                    search_config.distance_bin_m,
                    search_config.energy_bin_kj,
                    float(
                        terminal.source_energy_kj.max(initial=0.0)
                        + terminal.destination_energy_kj.max(initial=0.0)
                    ),
                    maximum_driving_energy_kj,
                    max(trip.distance_m for trip in intra_trips.values()),
                    max(trip.energy_kj for trip in intra_trips.values()),
                )
                products = Products(
                    product_inputs.od_flags,
                    product_inputs.counts,
                    product_inputs.nearest_flags,
                    product_inputs.required,
                    nearest_extra=search_config.nearest_extra,
                    nearest_sizes=product_inputs.nearest_sizes,
                    destination_time_s=terminal.destination_time_s,
                    destination_energy_kj=terminal.destination_energy_kj,
                    driving_energy_params=driving_energy_params,
                    bin_widths=(
                        search_config.time_bin_s,
                        search_config.distance_bin_m,
                        search_config.energy_bin_kj,
                    ),
                    bin_counts=bin_counts,
                )
                raw_tiles: list[tuple[str, Path]] = []
                period_elapsed = 0.0
                cutoff_hits = 0
                search_count = 0
                for tile in tile_keys:
                    tile_mask = origin_tiles == tile
                    tile_cells = origin_cells[tile_mask]
                    tile_nodes = origin_nodes[tile_mask]
                    order = np.argsort(tile_cells, kind="stable")
                    tile_cells, tile_nodes = tile_cells[order], tile_nodes[order]
                    raw_directory = raw_base / f"period={period_label}" / f"tile={tile}"
                    raw_outputs = tuple(
                        raw_directory / name
                        for name in (
                            "od_raw.parquet",
                            "curves_raw.parquet",
                            "nearest_raw.parquet",
                        )
                    )
                    checkpoint = (
                        root
                        / od_config.interim_directory
                        / "_checkpoints"
                        / f"state={state}"
                        / f"area={area}"
                        / f"scenario={destination_config.scenario}"
                        / f"mode={mode}"
                        / f"period={period_label}"
                        / f"tile={tile}.json"
                    )
                    fingerprint = _fingerprint(
                        input_paths,
                        state=state,
                        area=area,
                        mode=mode,
                        period=period_label,
                        cutoff_s=cutoff_s,
                        config=od_config,
                    )
                    if (
                        not force
                        and checkpoint_matches(checkpoint, fingerprint, raw_outputs)
                    ):
                        metadata = read_checkpoint(checkpoint) or {}
                        stats = metadata.get("stats", {})
                        if not isinstance(stats, dict):
                            raise ValueError(f"invalid tile stats in {checkpoint}")
                        elapsed = float(stats.get("elapsed_s", 0.0))
                        hits = int(stats.get("cutoff_hits", 0))
                        count = int(stats.get("searches", len(tile_cells)))
                        period_elapsed += elapsed
                        cutoff_hits += hits
                        search_count += count
                        raw_tiles.append((str(tile), raw_directory))
                        _append_log(
                            log_path,
                            f"tile {tile}: skipped checkpoint; "
                            f"{elapsed:.3f} s saved search time",
                        )
                        continue

                    started = time.perf_counter()
                    tile_hits = 0
                    writer = RawTileWriter(raw_directory, mode)
                    od_buffer: list[dict[str, object]] = []
                    curve_buffer: list[dict[str, object]] = []
                    nearest_buffer: list[dict[str, object]] = []
                    try:
                        for index, (cell, source) in enumerate(
                            zip(tile_cells, tile_nodes, strict=True), start=1
                        ):
                            trip = intra_trips[int(cell)]
                            products.set_intra_cell(
                                int(source),
                                trip.time_s,
                                trip.network_time_s,
                                trip.distance_m,
                                trip.energy_kj,
                            )
                            result = search(
                                period_graph,
                                workspace,
                                np.asarray([source], dtype=np.int32),
                                np.asarray(
                                    [terminal.source_time_s[source]],
                                    dtype=np.float64,
                                ),
                                cutoff_s,
                                queue="heap",
                                source_secondary=_source_secondary(
                                    mode,
                                    workspace_names,
                                    terminal.source_energy_kj[source],
                                ),
                                products=products,
                            )
                            tile_hits += int(result.cutoff_hit)
                            cutoff_hits += int(result.cutoff_hit)
                            search_count += 1
                            if mode == "bike":
                                _set_intra_bike_components(
                                    result, int(source), trip, terminal
                                )
                            od_rows, curve_rows, nearest_rows = _product_rows(
                                int(cell),
                                products,
                                result,
                                product_inputs.node_to_cell,
                                tuple(od_config.od_counted_types),
                                product_inputs.nearest_types,
                                mode,
                                resolution_m,
                            )
                            od_buffer.extend(od_rows)
                            curve_buffer.extend(curve_rows)
                            nearest_buffer.extend(nearest_rows)
                            if index % od_config.origin_batch_size == 0:
                                writer.append(
                                    _table(od_buffer, raw_od_schema(mode)),
                                    _table(curve_buffer, curve_schema(raw=True)),
                                    _table(nearest_buffer, raw_nearest_schema()),
                                )
                                od_buffer.clear()
                                curve_buffer.clear()
                                nearest_buffer.clear()
                        writer.append(
                            _table(od_buffer, raw_od_schema(mode)),
                            _table(curve_buffer, curve_schema(raw=True)),
                            _table(nearest_buffer, raw_nearest_schema()),
                        )
                        raw_outputs = writer.commit()
                    except Exception:
                        writer.abort()
                        raise
                    elapsed = time.perf_counter() - started
                    period_elapsed += elapsed
                    _append_log(
                        log_path,
                        f"tile {tile}: {len(tile_cells)} origins in "
                        f"{elapsed:.3f} s; cutoff hits {tile_hits:,}",
                    )
                    write_checkpoint(
                        checkpoint,
                        fingerprint,
                        raw_outputs,
                        stats={
                            "elapsed_s": elapsed,
                            "cutoff_hits": tile_hits,
                            "searches": len(tile_cells),
                        },
                    )
                    raw_tiles.append((str(tile), raw_directory))
                finalized: FinalizedRun = finalize_run(
                    connection,
                    tuple(raw_tiles),
                    output_base / f"period={period_label}",
                    mode,
                    energy_metadata=(
                        {
                            "bike_reference_mass_kg": (
                                f"{graph.reference_mass_kg:.12g}"
                            ),
                            "bike_mass_kg": f"{graph.bike_mass_kg:.12g}",
                            "energy_body_definition": (
                                "energy_per_kg * reference_mass + pedalling + step"
                            ),
                            "energy_fixed_definition": (
                                "energy_per_kg * bike_mass + drag"
                            ),
                        }
                        if mode == "bike"
                        else None
                    ),
                )
                period_stats[period_label] = {
                    "origins": len(origin_cells),
                    "searches": search_count,
                    "cutoff_hits": cutoff_hits,
                    "elapsed_s": period_elapsed,
                    "energy_unit_kj": finalized.energy_unit_kj,
                    "overflow_rows_at_100j": finalized.overflow_rows_at_100j,
                    "maximum_bins": finalized.maximum_bins,
                    "outputs": {
                        product: {
                            "rows": sum(tile.rows[product] for tile in finalized.tiles),
                            "bytes": sum(
                                tile.bytes[product] for tile in finalized.tiles
                            ),
                        }
                        for product in (
                            "od.parquet",
                            "curves.parquet",
                            "nearest.parquet",
                        )
                    },
                }
                _append_log(
                    log_path,
                    f"period {period_label}: {search_count} searches; "
                    f"energy unit {finalized.energy_unit_kj:g} kJ",
                )
        _write_run_summary(
            summary_path, state, area, mode, period_stats, walk_summary or None
        )
        summary_json_path.write_text(
            json.dumps(
                {
                    "state": state,
                    "area": area,
                    "mode": mode,
                    "periods": period_stats,
                    **({"walk": walk_summary} if mode == "walk" else {}),
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
    except Exception as exc:
        _append_log(log_path, f"ERROR {type(exc).__name__}: {exc}")
        raise
    return {
        "status": "complete",
        "log": log_path,
        "summary": summary_path,
        "summary_json": summary_json_path,
        "periods": period_stats,
    }


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="mobgrid.od")
    commands = parser.add_subparsers(dest="command", required=True)
    density_parser = commands.add_parser(
        "density", help="build local 1 km activity-density classes"
    )
    density_parser.add_argument("--state", type=int, required=True)
    density_parser.add_argument("--root", type=Path, default=Path.cwd())
    run_parser = commands.add_parser("run", help="run bounded O-D searches")
    run_parser.add_argument("--state", type=int, required=True)
    run_parser.add_argument("--area", choices=("pilot",), required=True)
    run_parser.add_argument("--mode", choices=("car", "bike", "walk"), required=True)
    run_parser.add_argument(
        "--products",
        choices=("full", "atlas"),
        default="full",
        help="full O-D outputs or the time-only accessibility atlas",
    )
    run_parser.add_argument(
        "--period",
        help="optional car period, or free_flow for walk and bike",
    )
    run_parser.add_argument("--force", action="store_true")
    run_parser.add_argument(
        "--scenario",
        choices=("cap45",),
        help="use the cap45 car network for the atlas, with baseline opportunities",
    )
    run_parser.add_argument("--root", type=Path, default=Path.cwd())
    validate_parser = commands.add_parser(
        "validate", help="validate stored products against plain searches"
    )
    validate_parser.add_argument("--state", type=int, required=True)
    validate_parser.add_argument("--area", choices=("pilot",), required=True)
    validate_parser.add_argument("--root", type=Path, default=Path.cwd())
    report_parser = commands.add_parser(
        "report", help="aggregate pilot timings, sizes and accessibility"
    )
    report_parser.add_argument("--state", type=int, required=True)
    report_parser.add_argument("--area", choices=("pilot",), required=True)
    report_parser.add_argument("--root", type=Path, default=Path.cwd())
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.command == "density":
        from mobgrid.od.density import build_cell_density

        output = build_cell_density(args.state, root=args.root)
        print(f"Wrote 1 km density classes: {output}")
        return 0
    if args.command == "run":
        result = run_od(
            args.state,
            args.area,
            args.mode,
            force=args.force,
            output_products=args.products,
            period=args.period,
            scenario=args.scenario,
            root=args.root,
        )
        print(f"Completed O-D run. Summary: {result['summary']}")
        return 0
    if args.command == "validate":
        from mobgrid.od.validation import validate_od

        result = validate_od(args.state, args.area, root=args.root)
        print(f"Validated O-D products. Summary: {result['summary']}")
        return 0
    if args.command == "report":
        from mobgrid.od.report import generate_reports

        for report_path in generate_reports(args.state, args.area, root=args.root):
            print(f"Wrote O-D pilot report: {report_path}")
        return 0
    raise ValueError(f"unknown O-D command: {args.command}")
