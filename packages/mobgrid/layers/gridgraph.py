"""Grid graph construction for sections 4.2 and 8.3.

Cells with role ``transit`` are routing-only: step 10 searches may settle them,
but they must not be recorded as origins or destinations.
"""

from __future__ import annotations

import argparse
import hashlib
import inspect
import json
import tempfile
import time
from collections.abc import Callable, Iterator
from contextlib import ExitStack
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Collection, Literal, Mapping, TypeVar

import duckdb
import numpy as np
import numpy.typing as npt
import pyarrow as pa
import pyarrow.parquet as pq
import shapely
from acquire.manifest import SourceFile, load_manifest
from common.areas import network_halo_km
from common.config import load_pilot_config
from common.fileio import replace_with_retry
from common.grid import _CELL_ID_BASE, NEIGHBOUR_OFFSETS
from landgrid.destinations import _create_boundary
from landgrid.destinations import load_config as load_destinations_config
from landgrid.jobs.controls import (
    PremisesConfig,
    _read_epci_members,
    _read_passage,
    load_jobs_config,
)
from landgrid.jobs.ff_premises import stage_premises
from landgrid.nature.config import load_nature_config
from landgrid.nature.pipeline import _find_source
from landgrid.origins.fichiers_fonciers import (
    OriginsConfig,
    classify_dwelling,
    load_origins_config,
)
from landgrid.origins.job import open_restricted_connection
from landgrid.services.code_list import load_config as load_services_config
from numba import njit
from scipy.spatial import cKDTree

from mobgrid.graph.build import _read_point_nodes
from mobgrid.graph.csr import GRAPH_BUILD_VERSION, CSRGraph, _sql_path, load_graph
from mobgrid.graph.dijkstra import SearchWorkspace, path_time_splits, search
from mobgrid.osm.config import car_period_files, load_network_config
from mobgrid.osm.edges import _strongly_connected_components


@dataclass(frozen=True)
class RepresentativePoint:
    """Selected network node and diagnostics; distances are metres (4.2)."""

    node_id: int
    in_cell: bool
    n_candidates: int
    total_weight: float
    distance_to_weighted_centre_m: float


@dataclass(frozen=True)
class CandidatePointData:
    """Uncontracted candidate nodes and nearest bike-node mappings."""

    car_ids: npt.NDArray[np.int64]
    car_xy: npt.NDArray[np.float64]
    foot_ids: npt.NDArray[np.int64]
    foot_xy: npt.NDArray[np.float64]
    bike_ids: npt.NDArray[np.int64]
    bike_xy: npt.NDArray[np.float64]
    bike_for_car: npt.NDArray[np.int64]
    car_tree: cKDTree
    foot_tree: cKDTree
    bike_tree: cKDTree


@dataclass(frozen=True)
class GridOrigin:
    """One origin's reached edges, optional splits and unreached targets."""

    edges: list[dict[str, object]]
    splits: list[dict[str, object]]
    unreached: list[dict[str, object]]


@dataclass(frozen=True)
class CarGridAttributes:
    """Path costs and member attributes for directed car edges (8.4)."""

    period_time_s: np.ndarray
    member_geometries: np.ndarray
    member_lengths_m: np.ndarray
    member_capacity_vph: np.ndarray
    member_classes: np.ndarray
    screenline_capacity_vph: Mapping[tuple[int, int], float | None]
    resolution_m: int
    stray_threshold: float | None
    period_names: tuple[str, ...] = field(default_factory=lambda: _CAR_GRID_PERIODS)


@dataclass(frozen=True)
class BikeGridAttributes:
    """Bike source-edge geometry and zero-speed counts for grid paths (8.3)."""

    member_geometries: np.ndarray
    member_lengths_m: np.ndarray
    member_zero_speed_segments: np.ndarray
    resolution_m: int
    stray_threshold: float | None


_CAR_GRID_PERIODS = (
    "am_school_term_weekday", "am_school_holiday_weekday",
    "interpeak_school_term_weekday", "interpeak_school_holiday_weekday",
    "pm_school_term_weekday", "pm_school_holiday_weekday",
)
_CAPACITY_CLASSES = {
    "trunk", "primary", "secondary", "tertiary", "unclassified",
    "road", "residential", "living_street", "service", "track",
}


def _capacity_class(highway: str) -> str:
    """Map a road link to its parent class (section 12)."""
    road_class = highway.lower()
    if road_class.endswith("_link"):
        road_class = road_class[:-5]
    if road_class not in _CAPACITY_CLASSES:
        raise ValueError(f"no configured capacity class for highway {highway!r}")
    return road_class


def lanes_per_direction(
    highway: str,
    lanes: str | None,
    one_way: bool,
    lanes_bus: str | None = None,
    lanes_psv: str | None = None,
) -> int:
    """Return usable lanes in this directed edge's direction (section 12)."""
    road_class = _capacity_class(highway)

    def parse(value: str | None, label: str) -> int | None:
        if value is None or not value.strip():
            return None
        try:
            count = float(value)
        except ValueError as exc:
            raise ValueError(f"invalid {label} lane count: {value!r}") from exc
        if not np.isfinite(count) or count < 0:
            raise ValueError(f"invalid {label} lane count: {value!r}")
        return int(np.floor(count))

    total = parse(lanes, "total")
    if total is None:
        directional = 2 if one_way and road_class in {"trunk", "primary"} else 1
    elif one_way:
        directional = max(1, total)
    else:
        directional = max(1, total // 2)
    reserved = sum(
        count or 0
        for count in (parse(lanes_bus, "bus"), parse(lanes_psv, "PSV"))
    )
    return max(1, directional - reserved)


def capacity_per_lane_vph(
    highway: str,
    is_urban: bool,
    capacities: Mapping[str, Mapping[str, float]],
) -> float:
    """Look up configured capacity in vehicles per hour (section 12)."""
    road_class = _capacity_class(highway)
    try:
        return float(capacities[road_class]["urban" if is_urban else "rural"])
    except KeyError as exc:
        raise ValueError(
            f"missing capacity configuration for {road_class!r}"
        ) from exc


def _normalized_capacity_class_sql(highway: str) -> str:
    class_cases = " ".join(
        f"WHEN '{name}_link' THEN '{name}'"
        for name in sorted(_CAPACITY_CLASSES)
        if name in {"trunk", "primary", "secondary", "tertiary"}
    )
    return f"CASE lower({highway}) {class_cases} ELSE lower({highway}) END"


def lanes_per_direction_sql(
    highway: str,
    direction_count: str,
    lanes: str,
    lanes_bus: str,
    lanes_psv: str,
) -> str:
    """Build the G9b2 usable lanes-per-direction expression (section 12)."""
    normalized_class = _normalized_capacity_class_sql(highway)
    one_way_lanes = (
        f"CASE WHEN {direction_count} = 1 "
        f"AND {normalized_class} IN ('trunk', 'primary') THEN 2 ELSE 1 END"
    )
    total_lanes = f"try_cast({lanes} AS DOUBLE)"
    directional_lanes = (
        f"CASE WHEN {total_lanes} IS NULL THEN {one_way_lanes} "
        f"WHEN {direction_count} = 1 "
        f"THEN greatest(1, floor({total_lanes})) "
        f"ELSE greatest(1, floor(floor({total_lanes}) / 2)) END"
    )
    bus_lanes = f"coalesce(floor(try_cast({lanes_bus} AS DOUBLE)), 0)"
    psv_lanes = f"coalesce(floor(try_cast({lanes_psv} AS DOUBLE)), 0)"
    return f"greatest(1, {directional_lanes} - {bus_lanes} - {psv_lanes})"


def edge_capacity_vph(
    highway: str,
    lanes: str | None,
    one_way: bool,
    is_urban: bool,
    capacities: Mapping[str, Mapping[str, float]],
    lanes_bus: str | None = None,
    lanes_psv: str | None = None,
) -> float:
    """Compute directed edge capacity in vehicles per hour (section 12)."""
    return lanes_per_direction(
        highway, lanes, one_way, lanes_bus, lanes_psv
    ) * capacity_per_lane_vph(highway, is_urban, capacities)


def _capacity_sql(
    highway: str,
    lanes: str,
    direction_count: str,
    lanes_bus: str,
    lanes_psv: str,
    is_urban: str,
    capacities: Mapping[str, Mapping[str, float]],
) -> str:
    """Build the DuckDB expression matching the section 12 capacity rules."""
    normalized_class = _normalized_capacity_class_sql(highway)
    usable_lanes = lanes_per_direction_sql(
        highway, direction_count, lanes, lanes_bus, lanes_psv
    )
    lane_capacity_cases = " ".join(
        f"WHEN '{name}' THEN CASE WHEN {is_urban} "
        f"THEN {float(values['urban'])} ELSE {float(values['rural'])} END"
        for name, values in sorted(capacities.items())
    )
    capacity_per_lane = (
        f"CASE {normalized_class} {lane_capacity_cases} ELSE NULL END"
    )
    return f"({usable_lanes}) * ({capacity_per_lane})"


def _validate_lane_tags(
    connection: duckdb.DuckDBPyConnection,
    source_edges_path: Path,
) -> None:
    """Reject nonnumeric lane tags rather than silently inventing capacities."""
    invalid = connection.execute(f"""
        SELECT count(*)
        FROM read_parquet('{_sql_path(source_edges_path)}')
        WHERE mode = 'car' AND (
            (lanes IS NOT NULL AND (
                try_cast(lanes AS DOUBLE) IS NULL
                OR NOT isfinite(try_cast(lanes AS DOUBLE))
                OR try_cast(lanes AS DOUBLE) < 0
            ))
            OR (lanes_bus IS NOT NULL AND (
                try_cast(lanes_bus AS DOUBLE) IS NULL
                OR NOT isfinite(try_cast(lanes_bus AS DOUBLE))
                OR try_cast(lanes_bus AS DOUBLE) < 0
            ))
            OR (lanes_psv IS NOT NULL AND (
                try_cast(lanes_psv AS DOUBLE) IS NULL
                OR NOT isfinite(try_cast(lanes_psv AS DOUBLE))
                OR try_cast(lanes_psv AS DOUBLE) < 0
            ))
        )
    """).fetchone()[0]
    if invalid:
        raise ValueError(f"{invalid} car edges have nonnumeric lane tags")


def compute_screenline_capacities(
    connection: duckdb.DuckDBPyConnection,
    points: pa.Table,
    source_edges_path: Path,
    original_costs_path: Path,
    *,
    resolution_m: int,
    capacities: Mapping[str, Mapping[str, float]],
) -> dict[tuple[int, int], float | None]:
    """Sum directed local-road capacities crossing orthogonal cell boundaries."""
    connection.execute("LOAD spatial")
    _validate_lane_tags(connection, source_edges_path)
    cell_ids = points.column("cell_id").to_numpy(zero_copy_only=False)
    if cell_ids.dtype != np.int64 or len(np.unique(cell_ids)) != len(cell_ids):
        raise ValueError("screenline cells must be distinct int64 ids")
    connection.register("_screenline_cells", pa.table({
        "cell_id": cell_ids,
        "north": cell_ids // _CELL_ID_BASE,
        "east": cell_ids % _CELL_ID_BASE,
    }))
    capacity = _capacity_sql(
        "e.highway", "e.lanes", "e.directions", "e.lanes_bus", "e.lanes_psv",
        "c.is_urban", capacities,
    )
    source = _sql_path(source_edges_path)
    costs = _sql_path(original_costs_path)
    try:
        return {
            (int(from_cell), int(to_cell)): (
                None if capacity_vph is None else float(capacity_vph)
            )
            for from_cell, to_cell, capacity_vph in connection.execute(f"""
                WITH offsets(d_north, d_east) AS (
                    VALUES (-1, 0), (1, 0), (0, -1), (0, 1)
                ),
                pairs AS (
                    SELECT a.cell_id AS from_cell, b.cell_id AS to_cell,
                           a.north AS from_north, a.east AS from_east,
                           b.north AS to_north, b.east AS to_east
                    FROM _screenline_cells a
                    CROSS JOIN offsets o
                    JOIN _screenline_cells b
                      ON b.north = a.north + o.d_north
                     AND b.east = a.east + o.d_east
                ),
                directed AS (
                    SELECT e.*,
                           count(*) OVER (
                               PARTITION BY regexp_replace(e.edge_key, ':car:[fr]$', '')
                           ) AS directions
                    FROM read_parquet('{source}') e
                    WHERE e.mode = 'car'
                      AND lower(coalesce(e.highway, '')) NOT IN
                          ('motorway', 'motorway_link', 'trunk_link')
                      AND NOT coalesce(e.motorroad, false)
                ),
                edges AS (
                    SELECT e.edge_key, ST_GeomFromWKB(e.geometry_wkb) AS geom,
                           {capacity} AS capacity_vph
                    FROM directed e
                    JOIN read_parquet('{costs}') c USING (edge_key)
                ),
                points AS (
                    SELECT e.edge_key, e.geom, e.capacity_vph, i AS point_index,
                           ST_X(ST_PointN(e.geom, i::INTEGER)) AS x,
                           ST_Y(ST_PointN(e.geom, i::INTEGER)) AS y
                    FROM edges e,
                         unnest(range(1, ST_NPoints(e.geom) + 1)) AS p(i)
                ),
                segments AS (
                    SELECT *,
                           lead(x) OVER (
                               PARTITION BY edge_key ORDER BY point_index
                           ) AS next_x,
                           lead(y) OVER (
                               PARTITION BY edge_key ORDER BY point_index
                           ) AS next_y
                    FROM points
                ),
                vertical AS (
                    SELECT segments.*,
                           boundary_index * {resolution_m} AS boundary_x
                    FROM segments
                    CROSS JOIN UNNEST(range(
                        floor(least(x, next_x) / {resolution_m})::BIGINT + 1,
                        ceil(greatest(x, next_x) / {resolution_m})::BIGINT
                    )) AS boundaries(boundary_index)
                    WHERE next_x IS NOT NULL AND next_x != x
                ),
                vertical_crossings AS (
                    SELECT edge_key, capacity_vph,
                           floor((y + (next_y - y)
                               * ((boundary_x - x) / (next_x - x)))
                               / {resolution_m})::BIGINT AS north,
                           CASE WHEN next_x > x
                                THEN floor(x / {resolution_m})::BIGINT
                                ELSE floor(x / {resolution_m})::BIGINT
                           END AS from_east,
                           CASE WHEN next_x > x
                                THEN floor(x / {resolution_m})::BIGINT + 1
                                ELSE floor(x / {resolution_m})::BIGINT - 1
                           END AS to_east
                    FROM vertical
                    WHERE boundary_x > least(x, next_x)
                      AND boundary_x < greatest(x, next_x)
                ),
                horizontal AS (
                    SELECT segments.*,
                           boundary_index * {resolution_m} AS boundary_y
                    FROM segments
                    CROSS JOIN UNNEST(range(
                        floor(least(y, next_y) / {resolution_m})::BIGINT + 1,
                        ceil(greatest(y, next_y) / {resolution_m})::BIGINT
                    )) AS boundaries(boundary_index)
                    WHERE next_y IS NOT NULL AND next_y != y
                ),
                horizontal_crossings AS (
                    SELECT edge_key, capacity_vph,
                           CASE WHEN next_y > y
                                THEN floor(y / {resolution_m})::BIGINT
                                ELSE floor(y / {resolution_m})::BIGINT
                           END AS from_north,
                           CASE WHEN next_y > y
                                THEN floor(y / {resolution_m})::BIGINT + 1
                                ELSE floor(y / {resolution_m})::BIGINT - 1
                           END AS to_north,
                           floor((x + (next_x - x)
                               * ((boundary_y - y) / (next_y - y)))
                               / {resolution_m})::BIGINT AS east
                    FROM horizontal
                    WHERE boundary_y > least(y, next_y)
                      AND boundary_y < greatest(y, next_y)
                ),
                crossings AS (
                    SELECT edge_key, capacity_vph, north AS from_north,
                           north AS to_north, from_east, to_east
                    FROM vertical_crossings
                    UNION ALL
                    SELECT edge_key, capacity_vph, from_north, to_north,
                           east AS from_east, east AS to_east
                    FROM horizontal_crossings
                ),
                pair_crossings AS (
                    SELECT DISTINCT p.from_cell, p.to_cell, x.edge_key,
                                    x.capacity_vph
                    FROM crossings x
                    JOIN pairs p
                      ON p.from_north = x.from_north
                     AND p.to_north = x.to_north
                     AND p.from_east = x.from_east
                     AND p.to_east = x.to_east
                ),
                totals AS (
                    SELECT from_cell, to_cell,
                           count(*) FILTER (
                               WHERE capacity_vph IS NULL
                           ) AS missing_capacity_count,
                           sum(capacity_vph) AS capacity_vph
                    FROM pair_crossings
                    GROUP BY from_cell, to_cell
                )
                SELECT from_cell, to_cell,
                       CASE WHEN coalesce(t.missing_capacity_count, 0) > 0
                            THEN NULL
                            ELSE coalesce(t.capacity_vph, 0)
                       END
                FROM pairs p
                LEFT JOIN totals t USING (from_cell, to_cell)
            """).fetchall()
        }
    finally:
        connection.unregister("_screenline_cells")


def car_grid_edge_schema(
    periods: tuple[str, ...] = _CAR_GRID_PERIODS,
) -> pa.Schema:
    """Grid-edge costs in seconds/metres; capacities are vehicles per hour (8.4)."""
    return pa.schema([
        ("from_cell", pa.int64()), ("to_cell", pa.int64()),
        ("d_north", pa.int8()), ("d_east", pa.int8()), ("ring", pa.string()),
        ("time_ff_s", pa.float64()), ("distance_m", pa.float64()),
        ("straight_m", pa.float64()), ("n_edges", pa.int32()),
        ("shared_node", pa.bool_()),
        ("dominant_class", pa.string()), ("urban", pa.bool_()),
        ("capacity_group", pa.string()), ("bottleneck_class", pa.string()),
        *((f"time_{period}_s", pa.float64()) for period in periods),
        ("stray_share", pa.float64()), ("stray_flag", pa.bool_()),
        pa.field("capacity_bottleneck_vph", pa.float64(),
                 metadata={b"unit": b"vehicles per hour"}),
        pa.field("capacity_screenline_vph", pa.float64(),
                 metadata={b"unit": b"vehicles per hour"}),
    ])


def car_grid_split_schema() -> pa.Schema:
    """Long-form grid-edge path-time components in seconds (8.4)."""
    return pa.schema([
        ("from_cell", pa.int64()), ("to_cell", pa.int64()),
        ("kind", pa.string()), ("value", pa.string()), ("time_s", pa.float64()),
    ])


def car_grid_unreached_schema() -> pa.Schema:
    """Directed 1 km pairs without a settled path within the cutoff (8.3)."""
    return pa.schema([
        ("from_cell", pa.int64()), ("to_cell", pa.int64()), ("reason", pa.string()),
    ])


def bike_grid_edge_schema() -> pa.Schema:
    """Bike-grid path costs and attributes in seconds, metres and kJ (8.3)."""
    return pa.schema([
        ("from_cell", pa.int64()), ("to_cell", pa.int64()),
        ("d_north", pa.int8()), ("d_east", pa.int8()), ("ring", pa.string()),
        ("time_s", pa.float64()), ("distance_m", pa.float64()),
        ("straight_m", pa.float64()), ("n_edges", pa.int32()),
        ("shared_node", pa.bool_()), ("energy_kj", pa.float64()),
        ("energy_per_kg_kj_per_kg", pa.float64()),
        ("energy_drag_kj", pa.float64()),
        ("pedalling_energy_kj", pa.float64()),
        ("energy_step_kj", pa.float64()),
        ("climb_m", pa.float64()), ("separated_length_m", pa.float64()),
        ("zero_speed_segments", pa.int64()),
        ("stray_share", pa.float64()), ("stray_flag", pa.bool_()),
    ])


def bike_grid_unreached_schema() -> pa.Schema:
    """Directed 1 km bike pairs without a path within the cutoff (8.3)."""
    return car_grid_unreached_schema()


def load_car_grid_attributes(
    connection: duckdb.DuckDBPyConnection,
    graph: CSRGraph,
    split_edges_path: Path,
    split_costs_path: Path,
    source_edges_path: Path,
    original_costs_path: Path,
    period_paths: Mapping[str, Path],
    points: pa.Table,
    *,
    resolution_m: int,
    stray_threshold: float | None,
    capacity_per_lane: Mapping[str, Mapping[str, float]],
) -> tuple[np.ndarray, CarGridAttributes]:
    """Load path attributes and capacities from OSM edges (8.4, section 12)."""
    if graph.mode != "car_local" or not len(graph.indices):
        raise ValueError("a nonempty car_local graph is required")
    period_names = tuple(period_paths)
    if (
        not period_names
        or len(set(period_names)) != len(period_names)
        or not set(period_names).issubset(_CAR_GRID_PERIODS)
    ):
        raise ValueError("car-cost periods must be a nonempty configured subset")
    members = np.unique(graph.member_edge_rows)
    connection.register("_grid_car_members", pa.table({"row_id": members}))
    try:
        period_columns = ", ".join(
            f"p{i}.time_s AS period_{i}" for i in range(len(period_names))
        )
        joins = "\n".join(
            f"LEFT JOIN read_parquet('{_sql_path(period_paths[name])}') p{i} "
            f"ON p{i}.edge_key = split_part(e.edge_key, '#', 1)"
            for i, name in enumerate(period_names)
        )
        capacity = _capacity_sql(
            "d.highway", "d.lanes", "d.directions", "d.lanes_bus",
            "d.lanes_psv", "o.is_urban", capacity_per_lane,
        )
        table = connection.execute(f"""
            WITH directions AS (
                SELECT *,
                       count(*) OVER (
                           PARTITION BY regexp_replace(edge_key, ':car:[fr]$', '')
                       ) AS directions
                FROM read_parquet('{_sql_path(source_edges_path)}')
                WHERE mode = 'car'
            ),
            numbered AS (
                SELECT row_number() OVER () - 1 AS row_id, edge_key, geometry_wkb
                FROM read_parquet('{_sql_path(split_edges_path)}')
            )
            SELECT m.row_id, e.geometry_wkb, c.car_time_s AS split_time_s,
                   c.length_m AS split_length_m, c.is_urban,
                   o.car_time_s AS original_time_s, o.length_m AS original_length_m,
                   d.highway, {capacity} AS capacity_vph,
                   {period_columns}
            FROM _grid_car_members m
            LEFT JOIN numbered e USING (row_id)
            LEFT JOIN read_parquet('{_sql_path(split_costs_path)}') c
                ON c.edge_key = e.edge_key
            LEFT JOIN read_parquet('{_sql_path(original_costs_path)}') o
                ON o.edge_key = split_part(e.edge_key, '#', 1)
            LEFT JOIN directions d
                ON d.edge_key = split_part(e.edge_key, '#', 1)
            {joins}
            ORDER BY m.row_id
        """).to_arrow_table()
    finally:
        connection.unregister("_grid_car_members")
    if len(table) != len(members) or any(
        table.column(name).null_count for name in table.column_names
        if name != "capacity_vph"
    ):
        raise ValueError("graph member edges must have unique complete cost joins")
    row_ids = table.column("row_id").to_numpy(zero_copy_only=False)
    if not np.array_equal(row_ids, members):
        raise ValueError("graph member edge rows are duplicated or missing")
    split_time = table.column("split_time_s").to_numpy(zero_copy_only=False)
    split_length = table.column("split_length_m").to_numpy(zero_copy_only=False)
    original_time = table.column("original_time_s").to_numpy(zero_copy_only=False)
    original_length = table.column("original_length_m").to_numpy(zero_copy_only=False)
    periods = np.column_stack([
        table.column(f"period_{index}").to_numpy(zero_copy_only=False)
        for index in range(len(period_names))
    ])
    capacities = table.column("capacity_vph").to_numpy(zero_copy_only=False)
    if not np.isfinite(capacities[~np.isnan(capacities)]).all():
        raise ValueError("graph member capacities must be finite")
    if (
        not all(np.isfinite(values).all() for values in (
            split_time, split_length, original_time, original_length, periods
        ))
        or any(np.any(values < 0) for values in (
            split_time, split_length, original_time, original_length, periods
        ))
    ):
        raise ValueError(
            "graph member times and lengths must be finite and non-negative"
        )
    fraction = np.zeros(len(members), dtype=np.float64)
    has_time = original_time > 0
    fraction[has_time] = split_time[has_time] / original_time[has_time]
    has_length = ~has_time & (original_length > 0)
    fraction[has_length] = split_length[has_length] / original_length[has_length]
    ambiguous = ~has_time & ~has_length
    if np.any(ambiguous & ((split_time != 0) | np.any(periods != 0, axis=1))):
        raise ValueError("cannot apportion period time to a zero-length edge")
    positions = np.searchsorted(members, graph.member_edge_rows)
    member_times = split_time[positions]
    total = np.add.reduceat(member_times, graph.member_offsets[:-1])
    urban_flags = table.column("is_urban").to_numpy(zero_copy_only=False)
    urban = np.add.reduceat(
        member_times * urban_flags[positions], graph.member_offsets[:-1]
    )
    urban = np.divide(
        urban * graph.weights["time_s"], total,
        out=np.zeros_like(urban, dtype=np.float64), where=total > 0,
    )
    period_edges = np.add.reduceat(
        (periods * fraction[:, None])[positions], graph.member_offsets[:-1], axis=0
    )
    geometry = np.empty(int(members[-1]) + 1, dtype=object)
    geometry[:] = None
    geometry[members] = shapely.from_wkb(
        table.column("geometry_wkb").to_numpy(zero_copy_only=False)
    )
    lengths = np.zeros(len(geometry), dtype=np.float64)
    lengths[members] = split_length
    member_capacity = np.full(len(geometry), np.nan, dtype=np.float64)
    member_capacity[members] = capacities
    member_classes = np.empty(len(geometry), dtype=object)
    member_classes[:] = None
    member_classes[members] = table.column("highway").to_pylist()
    screenline_capacities = compute_screenline_capacities(
        connection, points, source_edges_path, original_costs_path,
        resolution_m=resolution_m, capacities=capacity_per_lane,
    )
    return urban, CarGridAttributes(
        period_edges, geometry, lengths, member_capacity, member_classes,
        screenline_capacities, resolution_m, stray_threshold, period_names,
    )


def load_bike_grid_attributes(
    connection: duckdb.DuckDBPyConnection,
    graph: CSRGraph,
    split_edges_path: Path,
    split_costs_path: Path,
    *,
    resolution_m: int,
    stray_threshold: float | None,
) -> BikeGridAttributes:
    """Load split bike geometry and zero-speed counts for grid paths (8.3)."""
    if graph.mode != "bike" or not len(graph.indices):
        raise ValueError("a nonempty bike graph is required")
    if resolution_m <= 0 or (
        stray_threshold is not None and not 0 <= stray_threshold <= 1
    ):
        raise ValueError("invalid bike-grid resolution or stray threshold")
    members = np.unique(graph.member_edge_rows)
    connection.register("_grid_bike_members", pa.table({"row_id": members}))
    try:
        table = connection.execute(f"""
            WITH numbered AS (
                SELECT row_number() OVER () - 1 AS row_id, edge_key, geometry_wkb
                FROM read_parquet('{_sql_path(split_edges_path)}')
            )
            SELECT m.row_id, e.geometry_wkb, c.length_m,
                   c.bike_zero_speed_segments
            FROM _grid_bike_members m
            LEFT JOIN numbered e USING (row_id)
            LEFT JOIN read_parquet('{_sql_path(split_costs_path)}') c
                ON c.edge_key = e.edge_key
            ORDER BY m.row_id
        """).to_arrow_table()
    finally:
        connection.unregister("_grid_bike_members")
    if len(table) != len(members) or any(
        table.column(name).null_count
        for name in ("row_id", "geometry_wkb", "length_m", "bike_zero_speed_segments")
    ):
        raise ValueError("bike graph member edges must have complete cost joins")
    row_ids = table.column("row_id").to_numpy(zero_copy_only=False)
    lengths_values = table.column("length_m").to_numpy(zero_copy_only=False)
    zero_speed_values = table.column(
        "bike_zero_speed_segments"
    ).to_numpy(zero_copy_only=False)
    if (
        not np.array_equal(row_ids, members)
        or np.any(~np.isfinite(lengths_values))
        or np.any(lengths_values < 0)
        or np.any(zero_speed_values < 0)
    ):
        raise ValueError("bike graph member costs are invalid or misaligned")
    geometry = np.empty(int(members[-1]) + 1, dtype=object)
    geometry[:] = None
    geometry[members] = shapely.from_wkb(
        table.column("geometry_wkb").to_numpy(zero_copy_only=False)
    )
    lengths = np.zeros(len(geometry), dtype=np.float64)
    lengths[members] = lengths_values
    zero_speed = np.zeros(len(geometry), dtype=np.int64)
    zero_speed[members] = zero_speed_values.astype(np.int64)
    return BikeGridAttributes(
        geometry, lengths, zero_speed, resolution_m, stray_threshold
    )


_StageResult = TypeVar("_StageResult")


def grid_edge_ring(d_north: int, d_east: int) -> str:
    """Classify a 1 km cell offset into the section 8.3 neighbourhood rings."""
    north, east = abs(d_north), abs(d_east)
    if max(north, east) > 2 or (north == 0 and east == 0):
        raise ValueError("grid offset must be one of the 24 neighbouring cells")
    if max(north, east) == 1:
        return "adjacent"
    if min(north, east) == 1:
        return "knight"
    return "outer"


def iter_grid_paths(
    graph: CSRGraph,
    points: pa.Table,
    cutoff_s: float,
    *,
    mode: Literal["car_local", "bike"],
    urban_time_s: npt.NDArray[np.floating] | None = None,
    attributes: CarGridAttributes | BikeGridAttributes | None = None,
    origin_indices: npt.NDArray[np.integer] | None = None,
) -> Iterator[GridOrigin]:
    """Search directed 1 km neighbours by exact heap time (sections 8.3–8.4)."""
    if graph.mode != mode:
        raise ValueError(f"{mode} grid searches require a {mode} graph")
    if not np.isfinite(cutoff_s) or cutoff_s <= 0:
        raise ValueError("search cutoff must be finite and positive")
    if mode == "car_local":
        if urban_time_s is None:
            raise ValueError("car grid searches require urban edge seconds")
        urban = np.asarray(urban_time_s, dtype=np.float64)
        if (
            urban.shape != (len(graph.indices),)
            or np.any(~np.isfinite(urban))
            or np.any(urban < 0)
            or np.any(urban > graph.weights["time_s"] + 1e-5)
        ):
            raise ValueError("invalid urban edge seconds")
    else:
        if urban_time_s is not None:
            raise ValueError("bike grid searches do not use urban edge seconds")
        urban = None
    if isinstance(attributes, CarGridAttributes):
        if (
            mode != "car_local" or attributes.period_time_s.shape
            != (len(graph.indices), len(attributes.period_names))
            or not np.isfinite(attributes.period_time_s).all()
            or np.any(attributes.period_time_s < 0)
            or len(attributes.member_geometries) != len(attributes.member_lengths_m)
            or len(attributes.member_geometries) != len(attributes.member_capacity_vph)
            or len(attributes.member_geometries) != len(attributes.member_classes)
            or (len(graph.member_edge_rows) and (
                np.max(graph.member_edge_rows) >= len(attributes.member_geometries)
            ))
            or not np.isfinite(attributes.member_lengths_m).all()
            or np.any(attributes.member_lengths_m < 0)
            or attributes.resolution_m <= 0
            or (attributes.stray_threshold is not None
                and not 0 <= attributes.stray_threshold <= 1)
        ):
            raise ValueError("invalid period costs or original-edge geometry")
    elif isinstance(attributes, BikeGridAttributes):
        if (
            mode != "bike"
            or len(attributes.member_geometries) != len(attributes.member_lengths_m)
            or len(attributes.member_geometries)
            != len(attributes.member_zero_speed_segments)
            or (len(graph.member_edge_rows) and (
                np.max(graph.member_edge_rows) >= len(attributes.member_geometries)
            ))
            or not np.isfinite(attributes.member_lengths_m).all()
            or np.any(attributes.member_lengths_m < 0)
            or np.any(attributes.member_zero_speed_segments < 0)
            or attributes.resolution_m <= 0
            or (attributes.stray_threshold is not None
                and not 0 <= attributes.stray_threshold <= 1)
        ):
            raise ValueError("invalid bike path geometry or edge counts")
    elif attributes is not None:
        raise ValueError("grid path attributes do not match the search mode")
    node_column = "bike_node_id" if mode == "bike" else "node_id"
    if node_column not in points.column_names:
        raise ValueError(f"point column {node_column} must be present")
    points = points.filter(points.column(node_column).is_valid())
    x_column, y_column = (
        ("bike_x", "bike_y")
        if mode == "bike" and {"bike_x", "bike_y"}.issubset(points.column_names)
        else ("x", "y")
    )
    for column in ("cell_id", node_column, x_column, y_column):
        if column not in points.column_names or points.column(column).null_count:
            raise ValueError(f"point column {column} must be present and non-null")
    cells = points.column("cell_id").to_numpy(zero_copy_only=False)
    nodes = points.column(node_column).to_numpy(zero_copy_only=False)
    x = points.column(x_column).to_numpy(zero_copy_only=False)
    y = points.column(y_column).to_numpy(zero_copy_only=False)
    if (
        cells.dtype != np.int64
        or nodes.dtype != np.int64
        or len(np.unique(cells)) != len(cells)
        or np.any(cells < 0)
        or not np.isfinite(x).all()
        or not np.isfinite(y).all()
    ):
        raise ValueError("invalid point cell ids, node ids or coordinates")
    positions = np.searchsorted(graph.node_ids, nodes)
    if (len(nodes) and not len(graph.node_ids)) or np.any(
        positions >= len(graph.node_ids)
    ) or np.any(
        graph.node_ids[np.minimum(positions, len(graph.node_ids) - 1)] != nodes
    ):
        raise ValueError(f"{mode} graph is missing point nodes")
    by_cell = {int(cell): index for index, cell in enumerate(cells)}
    if origin_indices is None:
        origin_indices = np.arange(len(cells), dtype=np.int64)
    else:
        origin_indices = np.asarray(origin_indices)
        if (
            origin_indices.ndim != 1
            or not np.issubdtype(origin_indices.dtype, np.integer)
            or np.any(origin_indices < 0)
            or np.any(origin_indices >= len(cells))
            or len(np.unique(origin_indices)) != len(origin_indices)
        ):
            raise ValueError("invalid origin indices")
    secondary_names = (
        ("distance_m",)
        if mode == "car_local"
        else (
            "distance_m", "energy_kj", "bike_energy_per_kg_kj_per_kg",
            "bike_energy_drag_kj", "bike_pedalling_energy_kj",
            "bike_energy_step_kj", "climb_m", "separated_length_m",
        )
    )
    workspace = SearchWorkspace(graph, secondary_names)
    for origin in origin_indices:
        cell_value = cells[origin]
        north, east = divmod(int(cell_value), _CELL_ID_BASE)
        targets = []
        for dn, de in NEIGHBOUR_OFFSETS:
            if north + dn < 0 or not 0 <= east + de < _CELL_ID_BASE:
                continue
            target = by_cell.get((north + dn) * _CELL_ID_BASE + east + de)
            if target is not None:
                targets.append((target, dn, de))
        if not targets:
            yield GridOrigin([], [], [])
            continue
        result = search(
            graph, workspace, np.array([positions[origin]]), np.array([0.0]),
            cutoff_s, queue="heap",
            target_nodes=np.array([positions[target] for target, _, _ in targets]),
        )
        reached = [
            item for item in targets
            if workspace.settled_stamps[positions[item[0]]] == result.generation
        ]
        if mode == "car_local":
            destinations = np.array(
                [positions[item[0]] for item in reached], dtype=np.int64
            )
            class_times, bucket_times = path_time_splits(
                graph, result, destinations
            )
        else:
            class_times = bucket_times = np.empty((len(reached), 0))
        rows: list[dict[str, object]] = []
        splits: list[dict[str, object]] = []
        unreached: list[dict[str, object]] = []
        for target, dn, de in targets:
            if workspace.settled_stamps[positions[target]] != result.generation:
                unreached.append({
                    "from_cell": int(cell_value), "to_cell": int(cells[target]),
                    "reason": "unreached",
                })
        for index, (target, dn, de) in enumerate(reached):
            node = int(positions[target])
            path = []
            while workspace.predecessor_node[node] >= 0:
                path.append(int(workspace.predecessor_edge[node]))
                node = int(workspace.predecessor_node[node])
            path.reverse()
            time_s = float(workspace.times[positions[target]])
            distance_m = float(workspace.secondary[positions[target], 0])
            straight_m = float(
                np.hypot(x[target] - x[origin], y[target] - y[origin])
            )
            row: dict[str, object] = {
                "from_cell": int(cell_value),
                "to_cell": int(cells[target]),
                "d_north": dn, "d_east": de, "ring": grid_edge_ring(dn, de),
                "distance_m": distance_m, "straight_m": straight_m,
                "n_edges": sum(int(graph.member_offsets[edge + 1]
                                   - graph.member_offsets[edge]) for edge in path),
                "shared_node": bool(positions[target] == positions[origin]),
            }
            if mode == "car_local":
                urban_s = sum(float(urban[edge]) for edge in path)
                row.update({
                    "time_ff_s": time_s,
                    "dominant_class": None, "urban": None,
                    "capacity_group": None, "bottleneck_class": None,
                    "capacity_bottleneck_vph": None,
                    "capacity_screenline_vph": None,
                    "_path_edges": path,
                })
            else:
                secondary = workspace.secondary[positions[target]]
                row.update({
                    "time_s": time_s,
                    "energy_kj": float(secondary[1]),
                    "energy_per_kg_kj_per_kg": float(secondary[2]),
                    "energy_drag_kj": float(secondary[3]),
                    "pedalling_energy_kj": float(secondary[4]),
                    "energy_step_kj": float(secondary[5]),
                    "climb_m": float(secondary[6]),
                    "separated_length_m": float(secondary[7]),
                })
            if isinstance(attributes, CarGridAttributes):
                dominant_index = int(np.argmax(class_times[index]))
                dominant_class = graph.road_classes[dominant_index]
                urban_share = urban_s / time_s if time_s > 0 else 0.0
                is_urban = urban_share > 0.5
                row["dominant_class"] = dominant_class
                row["urban"] = is_urban
                row["capacity_group"] = (
                    f"{dominant_class}_{'urban' if is_urban else 'rural'}"
                )
                member_rows = np.concatenate([
                    graph.member_edge_rows[
                        graph.member_offsets[edge]:graph.member_offsets[edge + 1]
                    ]
                    for edge in path
                ]) if path else np.array([], dtype=np.int64)
                bottleneck_vph, bottleneck_class = _path_bottleneck_capacity(
                    member_rows, attributes,
                )
                row["capacity_bottleneck_vph"] = bottleneck_vph
                row["bottleneck_class"] = bottleneck_class
                if grid_edge_ring(dn, de) == "adjacent" and (dn == 0 or de == 0):
                    row["capacity_screenline_vph"] = (
                        attributes.screenline_capacity_vph.get(
                            (int(cell_value), int(cells[target])), 0.0
                        )
                    )
                period_times = np.sum(attributes.period_time_s[path], axis=0)
                for period, value in zip(
                    attributes.period_names, period_times, strict=True
                ):
                    row[f"time_{period}_s"] = float(value)
                segment = shapely.LineString([
                    (float(x[origin]), float(y[origin])),
                    (float(x[target]), float(y[target])),
                ])
                stray = grid_stray_share(
                    segment, attributes.member_geometries[member_rows],
                    attributes.member_lengths_m[member_rows], attributes.resolution_m,
                )
                row["stray_share"] = stray
                row["stray_flag"] = (
                    attributes.stray_threshold is not None
                    and stray > attributes.stray_threshold
                )
            elif isinstance(attributes, BikeGridAttributes):
                member_rows = np.concatenate([
                    graph.member_edge_rows[
                        graph.member_offsets[edge]:graph.member_offsets[edge + 1]
                    ]
                    for edge in path
                ]) if path else np.array([], dtype=np.int64)
                segment = shapely.LineString([
                    (float(x[origin]), float(y[origin])),
                    (float(x[target]), float(y[target])),
                ])
                row["zero_speed_segments"] = int(
                    attributes.member_zero_speed_segments[member_rows].sum()
                )
                stray = grid_stray_share(
                    segment, attributes.member_geometries[member_rows],
                    attributes.member_lengths_m[member_rows],
                    attributes.resolution_m,
                )
                row["stray_share"] = stray
                row["stray_flag"] = (
                    attributes.stray_threshold is not None
                    and stray > attributes.stray_threshold
                )
            rows.append(row)
            if mode == "car_local":
                for kind, labels, values in (
                    ("road_class", graph.road_classes, class_times[index]),
                    ("speed_limit_bucket", graph.speed_buckets, bucket_times[index]),
                    ("urban_rural", ("urban", "rural"),
                     (urban_s, time_s - urban_s)),
                ):
                    entries = [
                        (label, float(value))
                        for label, value in zip(labels, values)
                        if value != 0
                    ]
                    if not entries:
                        entries = [(labels[0], 0.0)]
                    previous = sum(value for _, value in entries[:-1])
                    entries[-1] = (entries[-1][0], time_s - previous)
                    for label, value in entries:
                        splits.append({
                            "from_cell": int(cell_value),
                            "to_cell": int(cells[target]),
                            "kind": kind, "value": label, "time_s": value,
                        })
        yield GridOrigin(rows, splits, unreached)


def iter_car_grid_paths(
    graph: CSRGraph,
    points: pa.Table,
    cutoff_s: float,
    urban_time_s: npt.NDArray[np.floating],
    *,
    attributes: CarGridAttributes | None = None,
    origin_indices: npt.NDArray[np.integer] | None = None,
) -> Iterator[GridOrigin]:
    """Search directed car-local grid neighbours on exact heap paths (8.4)."""
    yield from iter_grid_paths(
        graph, points, cutoff_s, mode="car_local", urban_time_s=urban_time_s,
        attributes=attributes, origin_indices=origin_indices,
    )


def iter_bike_grid_paths(
    graph: CSRGraph,
    points: pa.Table,
    cutoff_s: float,
    *,
    attributes: BikeGridAttributes | None = None,
    origin_indices: npt.NDArray[np.integer] | None = None,
) -> Iterator[GridOrigin]:
    """Search directed bike-grid neighbours on exact fastest-time paths (8.3)."""
    yield from iter_grid_paths(
        graph, points, cutoff_s, mode="bike", attributes=attributes,
        origin_indices=origin_indices,
    )


def _path_bottleneck_capacity(
    member_rows: npt.NDArray[np.integer],
    attributes: CarGridAttributes,
) -> tuple[float | None, str | None]:
    """Find the minimum source-edge capacity along a known free-flow path."""
    if not len(member_rows):
        return None, None
    capacities = attributes.member_capacity_vph[member_rows]
    if not np.isfinite(capacities).all():
        return None, None
    position = int(np.argmin(capacities))
    road_class = attributes.member_classes[int(member_rows[position])]
    return float(capacities[position]), str(road_class)


def write_car_grid_paths(
    graph: CSRGraph,
    points: pa.Table,
    cutoff_s: float,
    urban_time_s: npt.NDArray[np.floating],
    edges_path: Path,
    splits_path: Path,
    unreached_path: Path,
    *,
    batch_origins: int,
    attributes: CarGridAttributes,
    origin_indices: npt.NDArray[np.integer] | None = None,
) -> tuple[int, int, int]:
    """Stream directed grid paths and seconds to three Parquet files (8.3–8.4)."""
    if batch_origins <= 0:
        raise ValueError("batch_origins must be positive")
    outputs = (edges_path, splits_path, unreached_path)
    if len(set(outputs)) != len(outputs) or len({p.parent for p in outputs}) != 1:
        raise ValueError("grid outputs must be distinct files in one directory")
    output_directory = edges_path.parent
    output_directory.mkdir(parents=True, exist_ok=True)
    schemas = (
        car_grid_edge_schema(attributes.period_names),
        car_grid_split_schema(), car_grid_unreached_schema()
    )
    counts = [0, 0, 0]
    with tempfile.TemporaryDirectory(prefix=".grid-car-", dir=output_directory) as tmp:
        staged = [Path(tmp) / path.name for path in outputs]
        with ExitStack() as stack:
            writers = [
                stack.enter_context(pq.ParquetWriter(path, schema))
                for path, schema in zip(staged, schemas, strict=True)
            ]
            batches: tuple[list[dict[str, object]], ...] = ([], [], [])
            for index, origin in enumerate(
                iter_car_grid_paths(
                    graph, points, cutoff_s, urban_time_s, attributes=attributes,
                    origin_indices=origin_indices,
                ),
                start=1,
            ):
                for batch, rows in zip(
                    batches, (origin.edges, origin.splits, origin.unreached),
                    strict=True,
                ):
                    batch.extend(rows)
                if index % batch_origins == 0:
                    for writer, schema, batch, position in zip(
                        writers, schemas, batches, range(3), strict=True
                    ):
                        if batch:
                            writer.write_table(
                                pa.Table.from_pylist(batch, schema=schema)
                            )
                            counts[position] += len(batch)
                            batch.clear()
            for writer, schema, batch, position in zip(
                writers, schemas, batches, range(3), strict=True
            ):
                if batch:
                    writer.write_table(pa.Table.from_pylist(batch, schema=schema))
                    counts[position] += len(batch)
        for source, destination in zip(staged, outputs, strict=True):
            replace_with_retry(source, destination)
    return counts[0], counts[1], counts[2]


def _core_origin_mask(
    points: pa.Table, core_only: bool
) -> npt.NDArray[np.bool_] | None:
    if not core_only:
        return None
    if "core" not in points.column_names:
        raise ValueError("core-only grid construction requires a core flag")
    core = points.column("core")
    if not pa.types.is_boolean(core.type) or core.null_count:
        raise ValueError("core flags must be non-null booleans")
    return np.asarray(core.to_numpy(zero_copy_only=False), dtype=np.bool_)


def write_car_grid_batches(
    graph: CSRGraph,
    points: pa.Table,
    cutoff_s: float,
    urban_time_s: npt.NDArray[np.floating],
    attributes: CarGridAttributes,
    outputs: tuple[Path, Path, Path],
    parts_directory: Path,
    fingerprint: str,
    batch_origins: int,
    log_path: Path,
    *,
    force: bool = False,
    core_only: bool = False,
) -> tuple[int, int, int]:
    """Resume fingerprinted origin batches and merge their Parquet outputs (8.4)."""
    if batch_origins <= 0 or len({p.parent for p in outputs}) != 1:
        raise ValueError("invalid grid batch size or output directories")
    parts_directory.mkdir(parents=True, exist_ok=True)
    core_mask = _core_origin_mask(points, core_only)
    parts: list[tuple[Path, Path, Path]] = []
    for start in range(0, len(points), batch_origins):
        end = min(start + batch_origins, len(points))
        names = tuple(
            parts_directory / f"{start:09d}_{end:09d}_{kind}.parquet"
            for kind in ("edges", "splits", "unreached")
        )
        part = (names[0], names[1], names[2])
        marker = parts_directory / f"{start:09d}_{end:09d}.json"
        part_fingerprint = f"{fingerprint}:{start}:{end}"
        if core_only:
            part_fingerprint += ":core"
        if not force and checkpoint_matches(marker, part_fingerprint, part):
            _append_point_stage_log(
                log_path, f"origins {start}:{end}: checkpoint skipped"
            )
        else:
            started = time.perf_counter()
            origins = np.arange(start, end, dtype=np.int64)
            if core_mask is not None:
                origins = origins[core_mask[start:end]]
            write_car_grid_paths(
                graph, points, cutoff_s, urban_time_s, *part,
                batch_origins=batch_origins, attributes=attributes,
                origin_indices=origins,
            )
            write_point_checkpoint(marker, part_fingerprint, part)
            elapsed = time.perf_counter() - started
            _append_point_stage_log(log_path, f"origins {start}:{end}: {elapsed:.3f} s")
        parts.append(part)
    schemas = (
        car_grid_edge_schema(attributes.period_names),
        car_grid_split_schema(), car_grid_unreached_schema()
    )
    counts = [0, 0, 0]
    outputs[0].parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(
        prefix=".grid-car-merge-", dir=outputs[0].parent
    ) as tmp:
        staged = [Path(tmp) / path.name for path in outputs]
        for index, (destination, schema) in enumerate(
            zip(staged, schemas, strict=True)
        ):
            with pq.ParquetWriter(destination, schema) as writer:
                for part in parts:
                    source = pq.ParquetFile(part[index])
                    counts[index] += source.metadata.num_rows
                    for batch in source.iter_batches():
                        writer.write_batch(batch)
        for source, destination in zip(staged, outputs, strict=True):
            replace_with_retry(source, destination)
    return counts[0], counts[1], counts[2]


def write_bike_grid_paths(
    graph: CSRGraph,
    points: pa.Table,
    cutoff_s: float,
    edges_path: Path,
    unreached_path: Path,
    *,
    batch_origins: int,
    attributes: BikeGridAttributes,
    origin_indices: npt.NDArray[np.integer] | None = None,
) -> tuple[int, int]:
    """Stream directed bike-grid paths and unreached pairs to Parquet (8.3)."""
    if batch_origins <= 0:
        raise ValueError("batch_origins must be positive")
    outputs = (edges_path, unreached_path)
    if len(set(outputs)) != len(outputs) or len({p.parent for p in outputs}) != 1:
        raise ValueError("bike-grid outputs must be distinct files in one directory")
    output_directory = edges_path.parent
    output_directory.mkdir(parents=True, exist_ok=True)
    schemas = (bike_grid_edge_schema(), bike_grid_unreached_schema())
    counts = [0, 0]
    with tempfile.TemporaryDirectory(
        prefix=".grid-bike-", dir=output_directory
    ) as tmp:
        staged = [Path(tmp) / path.name for path in outputs]
        with ExitStack() as stack:
            writers = [
                stack.enter_context(pq.ParquetWriter(path, schema))
                for path, schema in zip(staged, schemas, strict=True)
            ]
            batches: tuple[list[dict[str, object]], ...] = ([], [])
            for index, origin in enumerate(
                iter_bike_grid_paths(
                    graph, points, cutoff_s, attributes=attributes,
                    origin_indices=origin_indices,
                ),
                start=1,
            ):
                batches[0].extend(origin.edges)
                batches[1].extend(origin.unreached)
                if index % batch_origins == 0:
                    for writer, schema, batch, position in zip(
                        writers, schemas, batches, range(2), strict=True
                    ):
                        if batch:
                            writer.write_table(
                                pa.Table.from_pylist(batch, schema=schema)
                            )
                            counts[position] += len(batch)
                            batch.clear()
            for writer, schema, batch, position in zip(
                writers, schemas, batches, range(2), strict=True
            ):
                if batch:
                    writer.write_table(pa.Table.from_pylist(batch, schema=schema))
                    counts[position] += len(batch)
        for source, destination in zip(staged, outputs, strict=True):
            replace_with_retry(source, destination)
    return counts[0], counts[1]


def write_bike_grid_batches(
    graph: CSRGraph,
    points: pa.Table,
    cutoff_s: float,
    attributes: BikeGridAttributes,
    outputs: tuple[Path, Path],
    parts_directory: Path,
    fingerprint: str,
    batch_origins: int,
    log_path: Path,
    *,
    force: bool = False,
    core_only: bool = False,
) -> tuple[int, int]:
    """Resume fingerprinted bike-origin batches and merge their Parquet files."""
    if batch_origins <= 0 or len({p.parent for p in outputs}) != 1:
        raise ValueError("invalid bike-grid batch size or output directories")
    parts_directory.mkdir(parents=True, exist_ok=True)
    core_mask = _core_origin_mask(points, core_only)
    parts: list[tuple[Path, Path]] = []
    for start in range(0, len(points), batch_origins):
        end = min(start + batch_origins, len(points))
        names = tuple(
            parts_directory / f"{start:09d}_{end:09d}_{kind}.parquet"
            for kind in ("edges", "unreached")
        )
        part = (names[0], names[1])
        marker = parts_directory / f"{start:09d}_{end:09d}.json"
        part_fingerprint = f"{fingerprint}:{start}:{end}"
        if core_only:
            part_fingerprint += ":core"
        if not force and checkpoint_matches(marker, part_fingerprint, part):
            _append_point_stage_log(
                log_path, f"origins {start}:{end}: checkpoint skipped"
            )
        else:
            started = time.perf_counter()
            origins = np.arange(start, end, dtype=np.int64)
            if core_mask is not None:
                origins = origins[core_mask[start:end]]
            write_bike_grid_paths(
                graph, points, cutoff_s, *part, batch_origins=batch_origins,
                attributes=attributes,
                origin_indices=origins,
            )
            write_point_checkpoint(marker, part_fingerprint, part)
            elapsed = time.perf_counter() - started
            _append_point_stage_log(
                log_path, f"origins {start}:{end}: {elapsed:.3f} s"
            )
        parts.append(part)
    schemas = (bike_grid_edge_schema(), bike_grid_unreached_schema())
    counts = [0, 0]
    outputs[0].parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(
        prefix=".grid-bike-merge-", dir=outputs[0].parent
    ) as tmp:
        staged = [Path(tmp) / path.name for path in outputs]
        for index, (destination, schema) in enumerate(
            zip(staged, schemas, strict=True)
        ):
            with pq.ParquetWriter(destination, schema) as writer:
                for part in parts:
                    source = pq.ParquetFile(part[index])
                    counts[index] += source.metadata.num_rows
                    for batch in source.iter_batches():
                        writer.write_batch(batch)
        for source, destination in zip(staged, outputs, strict=True):
            replace_with_retry(source, destination)
    return counts[0], counts[1]


def grid_stray_share(
    segment: shapely.LineString,
    path: Collection[shapely.LineString],
    lengths_m: Collection[float],
    resolution_m: int,
) -> float:
    """Return path-length share outside the segment's grid supercover (8.3)."""
    if resolution_m <= 0 or segment.is_empty or segment.geom_type != "LineString":
        raise ValueError("a non-empty line and positive resolution are required")
    geometries = np.asarray(list(path), dtype=object)
    lengths = np.asarray(list(lengths_m), dtype=np.float64)
    if len(geometries) != len(lengths) or np.any(~np.isfinite(lengths)):
        raise ValueError("path geometry and finite lengths must be aligned")
    if np.any(lengths < 0):
        raise ValueError("path lengths must be non-negative")
    if np.any(shapely.is_missing(geometries)):
        raise ValueError("path geometry must not be missing")
    total = float(lengths.sum())
    if total == 0:
        return 0.0
    bounds = segment.bounds
    east_min = max(0, int(np.floor(bounds[0] / resolution_m)) - 1)
    north_min = max(0, int(np.floor(bounds[1] / resolution_m)) - 1)
    east_max = int(np.floor(bounds[2] / resolution_m))
    north_max = int(np.floor(bounds[3] / resolution_m))
    east, north = np.meshgrid(
        np.arange(east_min, east_max + 1), np.arange(north_min, north_max + 1)
    )
    cells = shapely.box(
        east.ravel() * resolution_m,
        north.ravel() * resolution_m,
        (east.ravel() + 1) * resolution_m,
        (north.ravel() + 1) * resolution_m,
    )
    cover = shapely.union_all(cells[shapely.intersects(cells, segment)])
    geometry_lengths = shapely.length(geometries)
    if np.any(~np.isfinite(geometry_lengths)) or np.any(
        (geometry_lengths <= 0) & (lengths > 0)
    ):
        raise ValueError("positive-length path edges need non-empty geometry")
    covered = shapely.length(shapely.intersection(geometries, cover))
    fractions = np.divide(
        covered, geometry_lengths, out=np.zeros_like(covered),
        where=geometry_lengths > 0,
    )
    return float(np.clip(1 - np.dot(lengths, fractions) / total, 0, 1))


def check_graph_freshness(graphs: Collection[Path], inputs: Collection[Path]) -> None:
    """Reject graphs older than their network inputs (section 4.2)."""
    if not graphs or not inputs:
        raise ValueError("graph freshness requires graphs and inputs")
    latest = max(path.stat().st_mtime_ns for path in inputs)
    stale = [str(path) for path in graphs if path.stat().st_mtime_ns < latest]
    if stale:
        raise ValueError(f"stale graph(s); rebuild required: {stale}")


def point_fingerprint(inputs: Collection[Path], logic: bytes) -> str:
    """Fingerprint input file identities and point-building logic (section 4.2)."""
    signatures = []
    for path in sorted(inputs):
        stat = path.stat()
        signatures.append((str(path.resolve()), stat.st_size, stat.st_mtime_ns))
    digest = hashlib.sha256(logic)
    digest.update(json.dumps(signatures, ensure_ascii=True).encode("utf-8"))
    return digest.hexdigest()


def checkpoint_matches(
    marker: Path, fingerprint: str, outputs: Collection[Path]
) -> bool:
    """Check that the inputs and every output match a completed checkpoint (4.2)."""
    if not outputs:
        raise ValueError("point checkpoint requires outputs")
    if not marker.is_file() or not all(path.is_file() for path in outputs):
        return False
    data = json.loads(marker.read_text(encoding="utf-8"))
    return data == {
        "fingerprint": fingerprint,
        "outputs": point_fingerprint(outputs, b""),
    }


def write_point_checkpoint(
    marker: Path, fingerprint: str, outputs: Collection[Path]
) -> None:
    """Atomically record the completed point outputs and their fingerprint (4.2)."""
    if not outputs:
        raise ValueError("point checkpoint requires outputs")
    data = {
        "fingerprint": fingerprint,
        "outputs": point_fingerprint(outputs, b""),
    }
    marker.parent.mkdir(parents=True, exist_ok=True)
    temporary = marker.with_name(marker.name + ".tmp")
    try:
        temporary.write_text(json.dumps(data, sort_keys=True), encoding="utf-8")
        replace_with_retry(temporary, marker)
    finally:
        temporary.unlink(missing_ok=True)


def reconcile_premises(connection: duckdb.DuckDBPyConnection, expected: Path) -> None:
    """Require staged and saved sector surface totals to match in m² (4.2)."""
    duplicate_count = connection.execute(
        """
        SELECT count(*) FROM (
            SELECT cell_id, commune, job_group
            FROM read_parquet(?)
            GROUP BY ALL HAVING count(*) > 1
        )
        """,
        [str(expected)],
    ).fetchone()
    if duplicate_count is None or duplicate_count[0]:
        raise ValueError(f"duplicate premises aggregates in {expected}")
    mismatch = connection.execute(
        """
        SELECT count(*)
        FROM premises_aggregated s
        FULL OUTER JOIN read_parquet(?) p USING (cell_id, commune, job_group)
        WHERE s.cell_id IS NULL OR p.cell_id IS NULL
           OR s.weight IS DISTINCT FROM p.weight
        """,
        [str(expected)],
    ).fetchone()
    if mismatch is None or mismatch[0]:
        raise ValueError(f"premises surface totals do not match {expected}: {mismatch}")


def prepare_premises_weights(
    connection: duckdb.DuckDBPyConnection,
    paths: list[Path],
    passage: dict[str, str],
    members: dict[str, str],
    config: PremisesConfig,
    resolution: int,
    expected: Path,
) -> None:
    """Stage FF premises and reconcile their surface weights in m² (4.2)."""
    stage_premises(connection, paths, passage, members, config, resolution)
    reconcile_premises(connection, expected)


def choose_weight_source(weights: Mapping[str, np.ndarray]) -> str:
    """Choose the first nonempty positive weight source (section 4.2)."""
    for source in ("dwellings", "premises", "services", "nature"):
        values = weights.get(source)
        if values is not None:
            if not np.isfinite(values).all() or np.any(values < 0):
                raise ValueError(f"{source} weights must be finite and nonnegative")
            if np.any(values > 0):
                return source
    return "centre"


@njit(cache=True)
def _weighted_distances(
    candidates: np.ndarray, points: np.ndarray, weights: np.ndarray
) -> np.ndarray:
    scores = np.zeros(len(candidates), dtype=np.float64)
    for i in range(len(candidates)):
        for j in range(len(points)):
            dx = candidates[i, 0] - points[j, 0]
            dy = candidates[i, 1] - points[j, 1]
            scores[i] += weights[j] * np.sqrt(dx * dx + dy * dy)
    return scores


@njit(cache=True)
def _select_weighted_medians(
    cell_ids: np.ndarray,
    candidate_cell_ids: np.ndarray,
    candidate_ids: np.ndarray,
    candidate_xy: np.ndarray,
    weight_cell_ids: np.ndarray,
    weight_xy: np.ndarray,
    weight_values: np.ndarray,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    selected = np.full(len(cell_ids), -1, dtype=np.int64)
    candidate_counts = np.zeros(len(cell_ids), dtype=np.int32)
    totals = np.zeros(len(cell_ids), dtype=np.float64)
    centres = np.zeros((len(cell_ids), 2), dtype=np.float64)
    distances = np.zeros(len(cell_ids), dtype=np.float64)
    for cell_index in range(len(cell_ids)):
        cell_id = cell_ids[cell_index]
        candidate_start = np.searchsorted(candidate_cell_ids, cell_id)
        candidate_end = np.searchsorted(
            candidate_cell_ids, cell_id, side="right"
        )
        weight_start = np.searchsorted(weight_cell_ids, cell_id)
        weight_end = np.searchsorted(weight_cell_ids, cell_id, side="right")
        total = 0.0
        centre_x = 0.0
        centre_y = 0.0
        for weight_index in range(weight_start, weight_end):
            weight = weight_values[weight_index]
            total += weight
            centre_x += weight * weight_xy[weight_index, 0]
            centre_y += weight * weight_xy[weight_index, 1]
        if total <= 0.0:
            raise ValueError("point cell has no positive selected weights")
        centre_x /= total
        centre_y /= total
        totals[cell_index] = total
        centres[cell_index, 0] = centre_x
        centres[cell_index, 1] = centre_y
        candidate_counts[cell_index] = candidate_end - candidate_start
        best_score = np.inf
        best_id = np.iinfo(np.int64).max
        best_index = -1
        for candidate_index in range(candidate_start, candidate_end):
            score = 0.0
            for weight_index in range(weight_start, weight_end):
                dx = candidate_xy[candidate_index, 0] - weight_xy[weight_index, 0]
                dy = candidate_xy[candidate_index, 1] - weight_xy[weight_index, 1]
                score += weight_values[weight_index] * np.sqrt(dx * dx + dy * dy)
            candidate_id = candidate_ids[candidate_index]
            if score < best_score or (score == best_score and candidate_id < best_id):
                best_score = score
                best_id = candidate_id
                best_index = candidate_index
        selected[cell_index] = best_index
        if best_index >= 0:
            dx = candidate_xy[best_index, 0] - centre_x
            dy = candidate_xy[best_index, 1] - centre_y
            distances[cell_index] = np.sqrt(dx * dx + dy * dy)
    return selected, candidate_counts, totals, centres, distances


def select_representative_point(
    *,
    node_ids: npt.NDArray[np.int64],
    node_xy: npt.NDArray[np.float64],
    weights_xy: npt.NDArray[np.float64],
    weights: npt.NDArray[np.float64],
    lower_xy: npt.NDArray[np.float64],
    resolution: int,
) -> RepresentativePoint:
    """Select a weighted 1-median node; coordinates and distances are metres (4.2)."""
    if (
        len(node_ids) == 0
        or node_xy.shape != (len(node_ids), 2)
        or weights_xy.shape != (len(weights), 2)
        or lower_xy.shape != (2,)
        or resolution <= 0
        or not np.isfinite(node_xy).all()
        or not np.isfinite(weights_xy).all()
        or not np.isfinite(weights).all()
        or not np.isfinite(lower_xy).all()
        or np.any(weights < 0)
        or weights.sum() <= 0
    ):
        raise ValueError("invalid nodes, cell or weights for representative point")
    centre = np.average(weights_xy, axis=0, weights=weights)
    inside = np.all((node_xy >= lower_xy) & (node_xy < lower_xy + resolution), axis=1)
    indices = np.flatnonzero(inside)
    n_candidates = len(indices)
    if n_candidates:
        scores = _weighted_distances(node_xy[indices], weights_xy, weights)
    else:
        indices = np.arange(len(node_ids))
        scores = np.hypot(node_xy[:, 0] - centre[0], node_xy[:, 1] - centre[1])
    index = indices[np.lexsort((node_ids[indices], scores))[0]]
    distance = np.hypot(*(node_xy[index] - centre))
    return RepresentativePoint(
        int(node_ids[index]),
        bool(n_candidates),
        n_candidates,
        float(weights.sum()),
        float(distance),
    )


def _csr_adjacency(
    source: np.ndarray, target: np.ndarray, node_count: int
) -> tuple[np.ndarray, np.ndarray]:
    order = np.argsort(source, kind="stable")
    indptr = np.empty(node_count + 1, dtype=np.int64)
    indptr[0] = 0
    np.cumsum(np.bincount(source, minlength=node_count), out=indptr[1:])
    return indptr, target[order]


def _largest_component(
    from_ids: npt.NDArray[np.int64],
    to_ids: npt.NDArray[np.int64],
    *,
    weak: bool,
) -> npt.NDArray[np.int64]:
    if len(from_ids) != len(to_ids) or not len(from_ids):
        raise ValueError("network must contain aligned nonempty edge arrays")
    node_ids = np.unique(np.concatenate((from_ids, to_ids)))
    source = np.searchsorted(node_ids, from_ids)
    target = np.searchsorted(node_ids, to_ids)
    if weak:
        source, target = np.concatenate((source, target)), np.concatenate(
            (target, source)
        )
    indptr, indices = _csr_adjacency(source, target, len(node_ids))
    reverse_indptr, reverse_indices = _csr_adjacency(target, source, len(node_ids))
    labels, sizes, count = _strongly_connected_components(
        indptr, indices, reverse_indptr, reverse_indices
    )
    if count == 0:
        raise ValueError("network has no connected component")
    return node_ids[labels == np.argmax(sizes[:count])]


def local_car_candidates(
    from_ids: npt.NDArray[np.int64],
    to_ids: npt.NDArray[np.int64],
    highways: np.ndarray,
    motorroad: npt.NDArray[np.bool_],
    *,
    allowed_classes: Collection[str],
) -> npt.NDArray[np.int64]:
    """Return uncontracted nodes in the largest local-road SCC (section 4.2)."""
    if not (len(from_ids) == len(to_ids) == len(highways) == len(motorroad)):
        raise ValueError("local car edge arrays must have equal lengths")
    keep = np.isin(highways, list(allowed_classes)) & ~motorroad
    return _largest_component(from_ids[keep], to_ids[keep], weak=False)


def foot_candidates(
    from_ids: npt.NDArray[np.int64], to_ids: npt.NDArray[np.int64]
) -> npt.NDArray[np.int64]:
    """Return nodes in the largest uncontracted foot SCC (section 4.2)."""
    return _largest_component(from_ids, to_ids, weak=False)


def nearest_bike_nodes(
    car_node_ids: npt.NDArray[np.int64],
    car_xy: npt.NDArray[np.float64],
    bike_node_ids: npt.NDArray[np.int64],
    bike_xy: npt.NDArray[np.float64],
) -> npt.NDArray[np.int64]:
    """Map car nodes to bike-network nodes using EPSG:3035 metres (section 4.2)."""
    if (
        car_xy.shape != (len(car_node_ids), 2)
        or bike_xy.shape != (len(bike_node_ids), 2)
        or len(bike_node_ids) == 0
        or len(np.unique(bike_node_ids)) != len(bike_node_ids)
        or not np.isfinite(car_xy).all()
        or not np.isfinite(bike_xy).all()
    ):
        raise ValueError("invalid car or bike node coordinates")
    result = car_node_ids.copy()
    missing = np.flatnonzero(~np.isin(car_node_ids, bike_node_ids))
    if len(missing):
        tree = cKDTree(bike_xy)
        _, indices = _nearest_candidate_indices(
            tree, bike_node_ids, car_xy[missing]
        )
        result[missing] = bike_node_ids[indices]
    return result


def check_point_graph_membership(
    points_200m: Path, points_1000m: Path, graph_directory: Path
) -> dict[str, int]:
    """Verify point node IDs in their rebuilt mode graphs (section 4.2)."""
    paths = {
        "car": (points_1000m, "node_id", True),
        "bike": (points_1000m, "bike_node_id", True),
        "foot": (points_200m, "node_id", False),
        "car_local": (points_1000m, "node_id", True),
    }
    for mode, (points, _, _) in paths.items():
        check_graph_freshness([graph_directory / f"{mode}.npz"], [points])
    counts: dict[str, int] = {}
    for mode, (points, column, allow_null) in paths.items():
        selected = _read_point_nodes(points, column, allow_null=allow_null)
        with np.load(graph_directory / f"{mode}.npz", allow_pickle=False) as archive:
            if (
                "build_version" not in archive
                or int(archive["build_version"]) != GRAPH_BUILD_VERSION
            ):
                raise ValueError(f"{mode} graph build version is obsolete")
            if "mode" not in archive or str(archive["mode"].item()) != mode:
                raise ValueError(f"{mode} graph has an incorrect mode")
            ids = archive["node_ids"]
            if (
                ids.dtype != np.int64
                or ids.ndim != 1
                or len(np.unique(ids)) != len(ids)
            ):
                raise ValueError(f"{mode} graph has invalid node IDs")
            missing = np.setdiff1d(selected, ids, assume_unique=True)
        if len(missing):
            raise ValueError(f"{mode} graph is missing {len(missing)} point node(s)")
        counts[mode] = len(selected)
    return counts


def _rooted_path(root: Path, path: str | Path) -> Path:
    value = Path(path)
    return value if value.is_absolute() else root / value


def _manifest_path(
    root: Path, sources: list[SourceFile], source_id: str
) -> Path:
    source = _find_source(sources, source_id)
    return _rooted_path(root, source.local_path)


def _point_cell_inputs(
    root: Path, years: tuple[int, ...], child_resolution: int,
    parent_resolution: int,
) -> dict[int, dict[int, dict[str, Path]]]:
    origins = load_origins_config(root / "config" / "origins.yaml")
    jobs = load_jobs_config(root / "config" / "jobs.yaml")
    services = load_services_config(root / "config" / "services.yaml")
    nature = load_nature_config(root / "config" / "nature.yaml")
    result: dict[int, dict[int, dict[str, Path]]] = {}
    for year in years:
        result[year] = {}
        for resolution in (child_resolution, parent_resolution):
            origins_pattern = (
                origins.downscale.output_pattern
                if resolution == child_resolution
                else origins.downscale.output_1km_pattern
            )
            jobs_pattern = (
                jobs.outputs.output_200m_pattern
                if resolution == child_resolution
                else jobs.outputs.output_1km_pattern
            )
            result[year][resolution] = {
                "origins": _rooted_path(
                    root, origins.report.output_directory
                ) / origins_pattern.format(year=year),
                "jobs": _rooted_path(
                    root, jobs.report.output_directory
                ) / jobs_pattern.format(year=year),
                "services": _rooted_path(
                    root,
                    services.cells_pattern.format(
                        year=year, resolution=resolution
                    ),
                ),
                "nature": _rooted_path(
                    root,
                    nature.cells_pattern.format(
                        year=year, resolution=resolution
                    ),
                ),
            }
    return result


def _national_point_inputs(
    national: Path, years: tuple[int, ...], resolution: int
) -> dict[int, dict[str, Path]]:
    """Return the assembled landgrid files defining national cell ownership."""
    from landgrid.national_assembly import LAYERS

    layers = {
        kind: next(
            name for name, (_, size) in LAYERS.items()
            if name.startswith(f"{kind}_") and size == resolution
        )
        for kind in ("origins", "jobs")
    }
    layers["destinations"] = "destinations"
    return {
        year: {kind: national / str(year) / f"{name}.parquet"
               for kind, name in layers.items()}
        for year in years
    }


def _apply_national_point_ownership(
    connection: duckdb.DuckDBPyConnection,
    national: Path,
    years: tuple[int, ...],
    resolution: int,
    department: str,
    scenario: str,
    *,
    jobs_mask: int,
    service_mask: int,
    nature_mask: int,
) -> None:
    """Use assembled owners for core points, including outside cells (7.6)."""
    paths = _national_point_inputs(national, years, resolution)
    residents_column = "ind" if resolution == 200 else "individuals"
    rows = []
    for year in years:
        origins = _sql_path(paths[year]["origins"])
        jobs = _sql_path(paths[year]["jobs"])
        destinations = _sql_path(paths[year]["destinations"])
        safe_scenario = scenario.replace("'", "''")
        rows.extend((
            f"""SELECT cell_id, department, {year} AS year, TRUE residents,
                       FALSE jobs_ge1, FALSE jobs_lt1, FALSE services, FALSE nature
                FROM read_parquet('{origins}')
                WHERE coalesce({residents_column}, 0) > 0""",
            f"""SELECT cell_id, department, {year} AS year, FALSE residents,
                       jobs >= 1 jobs_ge1, jobs < 1 jobs_lt1,
                       FALSE services, FALSE nature
                FROM read_parquet('{jobs}') WHERE jobs > 0""",
            f"""SELECT cell_id, department, {year} AS year, FALSE residents,
                       (flags & {jobs_mask}) != 0 jobs_ge1, FALSE jobs_lt1,
                       (flags & {service_mask}) != 0 services,
                       (flags & {nature_mask}) != 0 nature
                FROM read_parquet('{destinations}')
                WHERE res = {resolution} AND scenario = '{safe_scenario}'
                    AND flags != 0""",
        ))
    connection.execute(
        "CREATE OR REPLACE TEMP VIEW _national_point_rows AS "
        + " UNION ALL ".join(rows)
    )
    connection.execute(f"""
        CREATE OR REPLACE TEMP TABLE _point_owners AS
        SELECT cell_id, min(department) department,
               count(DISTINCT department) owner_count,
               count(*) FILTER (WHERE department IS NULL) missing_owners
        FROM _national_point_rows
        WHERE cell_id IN (SELECT cell_id FROM _point_cells_{resolution})
           OR cell_id IN (
               SELECT cell_id FROM _national_point_rows WHERE department = ?
           )
        GROUP BY cell_id
    """, [department])
    invalid = connection.execute(
        "SELECT count(*) FROM _point_owners "
        "WHERE owner_count != 1 OR missing_owners != 0"
    ).fetchone()[0]
    if invalid:
        raise ValueError(f"{invalid} cells have conflicting or missing national owners")
    connection.execute(f"""
        CREATE OR REPLACE TEMP TABLE _point_cells_{resolution} AS
        SELECT cell_id, bool_or(residents) residents, bool_or(jobs_ge1) jobs_ge1,
               bool_or(jobs_lt1) AND NOT bool_or(jobs_ge1) jobs_lt1_only,
               bool_or(services) services, bool_or(nature) nature,
               min(source_year)::INTEGER source_year,
               (cell_id % {_CELL_ID_BASE}) * {resolution}::DOUBLE lower_x,
               (cell_id // {_CELL_ID_BASE}) * {resolution}::DOUBLE lower_y
        FROM (
            SELECT c.cell_id, residents, jobs_ge1, jobs_lt1_only jobs_lt1,
                   services, nature, source_year
            FROM _point_cells_{resolution} c
            LEFT JOIN _point_owners o USING (cell_id)
            WHERE coalesce(o.department = ?, EXISTS (
                SELECT 1 FROM department_boundary d
                WHERE ST_Covers(d.geom, ST_Point(
                    c.lower_x + {resolution} / 2.0,
                    c.lower_y + {resolution} / 2.0
                ))
            ))
            UNION ALL
            SELECT r.cell_id, r.residents, r.jobs_ge1, r.jobs_lt1,
                   r.services, r.nature, r.year
            FROM _national_point_rows r
            JOIN _point_owners o USING (cell_id)
            WHERE o.department = ? AND NOT EXISTS (
                SELECT 1 FROM department_boundary d
                WHERE ST_Covers(d.geom, ST_Point(
                    ((r.cell_id % {_CELL_ID_BASE}) + 0.5) * {resolution},
                    ((r.cell_id // {_CELL_ID_BASE}) + 0.5) * {resolution}
                ))
            )
        )
        GROUP BY cell_id
        HAVING bool_or(residents) OR bool_or(jobs_ge1) OR bool_or(jobs_lt1)
            OR bool_or(services) OR bool_or(nature)
    """, [department, department])
    connection.execute(f"""
        CREATE OR REPLACE TEMP TABLE _point_cells_geom_{resolution} AS
        SELECT *, ST_MakeEnvelope(
            lower_x, lower_y, lower_x + {resolution}, lower_y + {resolution}
        ) geom FROM _point_cells_{resolution}
    """)


def _build_point_cell_universe(
    connection: duckdb.DuckDBPyConnection,
    years: tuple[int, ...],
    resolutions: tuple[int, int],
    inputs: dict[int, dict[int, dict[str, Path]]],
    scenario: str,
) -> None:
    """Create sorted union cells and flags from the 2021/2023 landgrid (4.2)."""
    for resolution in resolutions:
        rows: list[str] = []
        parameters: list[object] = []
        for year in years:
            source = inputs[year][resolution]
            residents_column = "ind" if resolution == resolutions[0] else "individuals"
            rows.extend(
                [
                    f"""
                    SELECT cell_id, {year}::INTEGER AS year,
                           TRUE AS residents, FALSE AS jobs_ge1,
                           FALSE AS jobs_lt1, FALSE AS services,
                           FALSE AS nature
                    FROM read_parquet(?)
                    WHERE coalesce({residents_column}, 0) > 0
                    """,
                    f"""
                    SELECT cell_id, {year}::INTEGER AS year,
                           FALSE AS residents, coalesce(jobs, 0) >= 1 AS jobs_ge1,
                           coalesce(jobs, 0) > 0 AND coalesce(jobs, 0) < 1
                               AS jobs_lt1,
                           FALSE AS services, FALSE AS nature
                    FROM read_parquet(?) WHERE coalesce(jobs, 0) > 0
                    """,
                    f"""
                    SELECT cell_id, {year}::INTEGER AS year,
                           FALSE AS residents, FALSE AS jobs_ge1,
                           FALSE AS jobs_lt1, coalesce(count, 0) > 0 AS services,
                           FALSE AS nature
                    FROM read_parquet(?)
                    WHERE scenario = ? AND coalesce(count, 0) > 0
                    """,
                    f"""
                    SELECT cell_id, {year}::INTEGER AS year,
                           FALSE AS residents, FALSE AS jobs_ge1,
                           FALSE AS jobs_lt1, FALSE AS services,
                           coalesce(access_points, 0) > 0 AS nature
                    FROM read_parquet(?) WHERE coalesce(access_points, 0) > 0
                    """,
                ]
            )
            parameters.extend(
                [
                    str(source["origins"]),
                    str(source["jobs"]),
                    str(source["services"]),
                    scenario,
                    str(source["nature"]),
                ]
            )
        rows = [row for row in rows if row]
        connection.execute(
            f"""
            CREATE OR REPLACE TEMP TABLE _point_rows_{resolution} AS
            {" UNION ALL ".join(rows)}
            """,
            parameters,
        )
        connection.execute(
            f"""
            CREATE OR REPLACE TEMP TABLE _point_cells_{resolution} AS
            SELECT cell_id,
                   bool_or(residents) AS residents,
                   bool_or(jobs_ge1) AS jobs_ge1,
                   bool_or(jobs_lt1) AND NOT bool_or(jobs_ge1)
                       AS jobs_lt1_only,
                   bool_or(services) AS services,
                   bool_or(nature) AS nature,
                   min(year)::INTEGER AS source_year,
                   (cell_id % {_CELL_ID_BASE}) * {resolution}::DOUBLE
                       AS lower_x,
                   (cell_id // {_CELL_ID_BASE}) * {resolution}::DOUBLE
                       AS lower_y
            FROM _point_rows_{resolution}
            GROUP BY cell_id
            HAVING bool_or(residents) OR bool_or(jobs_ge1)
                OR bool_or(jobs_lt1) OR bool_or(services) OR bool_or(nature)
            """
        )
        connection.execute(
            f"""
            CREATE OR REPLACE TEMP TABLE _point_cells_geom_{resolution} AS
            SELECT *, ST_MakeEnvelope(
                lower_x, lower_y, lower_x + {resolution}, lower_y + {resolution}
            ) AS geom
            FROM _point_cells_{resolution}
            """
        )
        count = connection.execute(
            f"SELECT count(*) FROM _point_cells_{resolution}"
        ).fetchone()
        if count is None or count[0] == 0:
            raise ValueError(f"no landgrid cells found at {resolution} m")


def _edge_arrays(
    connection: duckdb.DuckDBPyConnection,
    edges_path: Path,
    mode: str,
    allowed_classes: tuple[str, ...] = (),
) -> tuple[np.ndarray, np.ndarray, np.ndarray | None, np.ndarray | None]:
    fields = "from_node_id, to_node_id"
    parameters: list[object] = [str(edges_path), mode]
    where = "mode = ?"
    if mode == "car":
        fields += ", highway, motorroad"
        where += " AND highway IN (" + ", ".join("?" for _ in allowed_classes) + ")"
        parameters.extend(allowed_classes)
    table = connection.execute(
        f"SELECT {fields} FROM read_parquet(?) WHERE {where}", parameters
    ).to_arrow_table()
    from_ids = np.asarray(
        table.column("from_node_id").to_numpy(zero_copy_only=False),
        dtype=np.int64,
    )
    to_ids = np.asarray(
        table.column("to_node_id").to_numpy(zero_copy_only=False),
        dtype=np.int64,
    )
    if mode != "car":
        return from_ids, to_ids, None, None
    highways = np.asarray(table.column("highway").to_pylist(), dtype=str)
    motorroad = np.asarray(
        table.column("motorroad").fill_null(False).to_numpy(zero_copy_only=False),
        dtype=np.bool_,
    )
    return from_ids, to_ids, highways, motorroad


def _register_candidate_nodes(
    connection: duckdb.DuckDBPyConnection, mode: str, node_ids: np.ndarray
) -> None:
    connection.register(
        "_candidate_node_transfer",
        pa.table({"node_id": pa.array(node_ids, type=pa.int64())}),
    )
    try:
        connection.execute(
            f"""
            CREATE OR REPLACE TEMP TABLE _candidate_nodes_{mode} AS
            SELECT node_id FROM _candidate_node_transfer
            """
        )
    finally:
        connection.unregister("_candidate_node_transfer")


def _candidate_coordinates(
    connection: duckdb.DuckDBPyConnection,
    nodes_path: Path,
    mode: str,
    node_ids: np.ndarray,
) -> np.ndarray:
    table = connection.execute(
        f"""
        SELECT n.node_id, n.x::DOUBLE AS x, n.y::DOUBLE AS y
        FROM read_parquet(?) n
        JOIN _candidate_nodes_{mode} c USING (node_id)
        ORDER BY n.node_id
        """,
        [str(nodes_path)],
    ).to_arrow_table()
    ordered_ids = np.asarray(
        table.column("node_id").to_numpy(zero_copy_only=False), dtype=np.int64
    )
    xy = np.column_stack(
        (
            table.column("x").to_numpy(zero_copy_only=False),
            table.column("y").to_numpy(zero_copy_only=False),
        )
    ).astype(np.float64, copy=False)
    if (
        not np.array_equal(ordered_ids, node_ids)
        or not np.isfinite(xy).all()
    ):
        raise ValueError(f"{mode} candidate nodes are missing finite coordinates")
    return xy


def _create_candidate_edge_lines(
    connection: duckdb.DuckDBPyConnection,
    edges_path: Path,
    nodes_path: Path,
    mode: str,
    allowed_classes: tuple[str, ...] = (),
) -> None:
    filters = "e.mode = ?"
    parameters: list[object] = [str(edges_path), mode]
    if mode == "car":
        filters += " AND e.highway IN (" + ", ".join(
            "?" for _ in allowed_classes
        ) + ") AND NOT e.motorroad"
        parameters.extend(allowed_classes)
    connection.execute(
        f"""
        CREATE OR REPLACE TEMP TABLE _candidate_edges_{mode} AS
        SELECT DISTINCT e.edge_key, e.way_id,
               try_cast(split_part(e.edge_key, ':', 2) AS BIGINT)
                   AS segment_index,
               e.is_forward, e.from_node_id, e.to_node_id,
               e.node_ids, e.geometry_wkb
        FROM read_parquet(?) e
        JOIN _candidate_nodes_{mode} src ON e.from_node_id = src.node_id
        JOIN _candidate_nodes_{mode} dst ON e.to_node_id = dst.node_id
        WHERE {filters}
          AND e.geometry_wkb IS NOT NULL
        """,
        parameters,
    )


def _candidate_edge_crossings(
    connection: duckdb.DuckDBPyConnection,
    nodes_path: Path,
    resolution: int,
    mode: str,
) -> set[int]:
    connection.execute(
        f"""
        CREATE OR REPLACE TEMP TABLE _candidate_crossings_{resolution} AS
        WITH edges AS (
            SELECT e.*,
                   ST_GeomFromWKB(e.geometry_wkb) AS geom,
                   (floor(a.y / {resolution})::BIGINT * {_CELL_ID_BASE}
                        + floor(a.x / {resolution})::BIGINT) AS from_cell_id,
                   (floor(b.y / {resolution})::BIGINT * {_CELL_ID_BASE}
                        + floor(b.x / {resolution})::BIGINT) AS to_cell_id
            FROM _candidate_edges_{mode} e
            JOIN read_parquet(?) a ON e.from_node_id = a.node_id
            JOIN read_parquet(?) b ON e.to_node_id = b.node_id
        ), intersections AS (
            SELECT e.*, c.cell_id,
                   ST_Intersection(e.geom, c.geom) AS clipped_geom
            FROM edges e
            JOIN _point_cells_geom_{resolution} c
              ON ST_Intersects(e.geom, c.geom)
            WHERE (e.from_cell_id <> c.cell_id OR e.to_cell_id <> c.cell_id)
        )
        SELECT i.cell_id, i.edge_key, i.way_id, i.segment_index,
               i.is_forward, i.node_ids, i.geometry_wkb,
               ST_AsWKB(i.clipped_geom) AS clipped_wkb,
               r.edge_key AS reverse_edge_key,
               b.edge_key AS bike_edge_key,
               br.edge_key AS bike_reverse_edge_key
        FROM intersections i
        LEFT JOIN _candidate_edges_{mode} r
          ON r.way_id = i.way_id AND r.segment_index = i.segment_index
         AND r.is_forward <> i.is_forward
        LEFT JOIN _candidate_edges_bike b
          ON b.way_id = i.way_id AND b.segment_index = i.segment_index
         AND b.is_forward = i.is_forward
        LEFT JOIN _candidate_edges_bike br
          ON br.way_id = i.way_id AND br.segment_index = i.segment_index
         AND br.is_forward <> i.is_forward
        WHERE ST_Length(i.clipped_geom) > 0
        """,
        [str(nodes_path), str(nodes_path)],
    )
    rows = connection.execute(
        f"SELECT DISTINCT cell_id FROM _candidate_crossings_{resolution}"
    ).fetchall()
    return {int(row[0]) for row in rows}


def _create_candidate_vertex_crossings(
    connection: duckdb.DuckDBPyConnection,
    nodes_path: Path,
    resolution: int,
) -> None:
    connection.execute(
        f"""
        CREATE OR REPLACE TEMP TABLE _candidate_vertices_{resolution} AS
        SELECT c.cell_id, n.node_id, n.x::DOUBLE AS x, n.y::DOUBLE AS y,
               (v.vertex_index - 1)::INTEGER AS vertex_index,
               c.edge_key, c.reverse_edge_key, c.bike_edge_key,
               c.bike_reverse_edge_key, c.geometry_wkb
        FROM _candidate_crossings_{resolution} c
        CROSS JOIN UNNEST(c.node_ids) WITH ORDINALITY
            AS v(node_id, vertex_index)
        JOIN read_parquet(?) n USING (node_id)
        WHERE (floor(n.y / {resolution})::BIGINT * {_CELL_ID_BASE}
                   + floor(n.x / {resolution})::BIGINT) = c.cell_id
        QUALIFY row_number() OVER (
            PARTITION BY c.cell_id, n.node_id
            ORDER BY c.edge_key
        ) = 1
        """,
        [str(nodes_path)],
    )


def _candidate_transit_points(
    connection: duckdb.DuckDBPyConnection,
    nodes_path: Path,
    resolution: int,
    existing_points_path: Path,
) -> pa.Table:
    """Place EPSG:3035 routing-only through points in empty cells (section 4.2)."""
    if resolution <= 0:
        raise ValueError("transit-point resolution must be positive")
    connection.execute(f"""
        CREATE OR REPLACE TEMP TABLE _transit_segments_{resolution} AS
        WITH directed AS (
            SELECT 'car' AS mode, e.edge_key, r.edge_key AS reverse_edge_key,
                   e.way_id, e.segment_index, e.is_forward, e.from_node_id,
                   e.to_node_id, e.node_ids, e.geometry_wkb
            FROM _candidate_edges_car e
            LEFT JOIN _candidate_edges_car r
              ON r.way_id = e.way_id
             AND r.segment_index = e.segment_index
             AND r.is_forward <> e.is_forward
            QUALIFY row_number() OVER (
                PARTITION BY e.way_id, e.segment_index
                ORDER BY e.edge_key
            ) = 1
            UNION ALL
            SELECT 'bike' AS mode, e.edge_key, r.edge_key AS reverse_edge_key,
                   e.way_id, e.segment_index, e.is_forward, e.from_node_id,
                   e.to_node_id, e.node_ids, e.geometry_wkb
            FROM _candidate_edges_bike e
            LEFT JOIN _candidate_edges_bike r
              ON r.way_id = e.way_id
             AND r.segment_index = e.segment_index
             AND r.is_forward <> e.is_forward
            QUALIFY row_number() OVER (
                PARTITION BY e.way_id, e.segment_index
                ORDER BY e.edge_key
            ) = 1
        )
        SELECT *, ST_GeomFromWKB(geometry_wkb) AS geom
        FROM directed
    """)
    connection.execute(f"""
        CREATE OR REPLACE TEMP TABLE _transit_crossings_{resolution} AS
        WITH bounds AS (
            SELECT *,
                   floor(ST_XMin(geom) / {resolution})::BIGINT AS min_x,
                   floor(ST_XMax(geom) / {resolution})::BIGINT AS max_x,
                   floor(ST_YMin(geom) / {resolution})::BIGINT AS min_y,
                   floor(ST_YMax(geom) / {resolution})::BIGINT AS max_y
            FROM _transit_segments_{resolution}
        ), cells AS (
            SELECT e.mode, e.edge_key, e.reverse_edge_key, e.way_id,
                   e.segment_index, e.node_ids, e.geometry_wkb, e.geom,
                   (ys.y * {_CELL_ID_BASE} + xs.x)::BIGINT AS cell_id,
                   xs.x * {resolution}::DOUBLE AS lower_x,
                   ys.y * {resolution}::DOUBLE AS lower_y
            FROM bounds e
            CROSS JOIN LATERAL generate_series(e.min_x, e.max_x) AS xs(x)
            CROSS JOIN LATERAL generate_series(e.min_y, e.max_y) AS ys(y)
        ), intersections AS (
            SELECT c.*,
                   ST_Intersection(
                       c.geom,
                       ST_MakeEnvelope(
                           c.lower_x, c.lower_y,
                           c.lower_x + {resolution}, c.lower_y + {resolution}
                       )
                   ) AS clipped_geom
            FROM cells c
            WHERE NOT EXISTS (
                SELECT 1
                FROM read_parquet(?) p
                WHERE p.cell_id = c.cell_id
            )
        )
        SELECT * FROM intersections
        WHERE ST_Length(clipped_geom) > 0
    """, [str(existing_points_path)])
    connection.execute(f"""
        CREATE OR REPLACE TEMP TABLE _transit_mode_points_{resolution} AS
        WITH road_lengths AS (
            SELECT mode, cell_id, way_id, sum(ST_Length(clipped_geom)) AS length_m
            FROM _transit_crossings_{resolution}
            GROUP BY mode, cell_id, way_id
        ), main_roads AS (
            SELECT mode, cell_id, way_id
            FROM road_lengths
            QUALIFY row_number() OVER (
                PARTITION BY mode, cell_id
                ORDER BY length_m DESC, way_id
            ) = 1
        ), road_segments AS (
            SELECT c.*
            FROM _transit_crossings_{resolution} c
            JOIN main_roads r USING (mode, cell_id, way_id)
        ), vertex_candidates AS (
            SELECT s.mode, s.cell_id, s.way_id, s.edge_key,
                   s.reverse_edge_key, s.geometry_wkb,
                   n.node_id AS osm_node_id, n.x::DOUBLE AS x, n.y::DOUBLE AS y,
                   (v.vertex_index - 1)::INTEGER AS vertex_index,
                   s.lower_x, s.lower_y,
                   row_number() OVER (
                       PARTITION BY s.mode, s.cell_id
                       ORDER BY ST_Distance(
                           ST_Point(n.x, n.y),
                           ST_Point(s.lower_x + {resolution} / 2.0,
                                    s.lower_y + {resolution} / 2.0)
                       ), n.node_id, s.edge_key
                   ) AS rank
            FROM road_segments s
            CROSS JOIN UNNEST(s.node_ids) WITH ORDINALITY
                AS v(node_id, vertex_index)
            JOIN read_parquet(?) n ON n.node_id = v.node_id
            WHERE floor(n.x / {resolution})::BIGINT
                      = floor(s.lower_x / {resolution})::BIGINT
              AND floor(n.y / {resolution})::BIGINT
                      = floor(s.lower_y / {resolution})::BIGINT
        ), chosen_vertices AS (
            SELECT * EXCLUDE (rank)
            FROM vertex_candidates
            WHERE rank = 1
        ), projection_candidates AS (
            SELECT s.mode, s.cell_id, s.way_id, s.edge_key,
                   s.reverse_edge_key, s.geometry_wkb,
                   NULL::BIGINT AS osm_node_id,
                   ST_X(ST_ClosestPoint(
                       s.clipped_geom,
                       ST_Point(s.lower_x + {resolution} / 2.0,
                                s.lower_y + {resolution} / 2.0)
                   ))::DOUBLE AS x,
                   ST_Y(ST_ClosestPoint(
                       s.clipped_geom,
                       ST_Point(s.lower_x + {resolution} / 2.0,
                                s.lower_y + {resolution} / 2.0)
                   ))::DOUBLE AS y,
                   NULL::INTEGER AS vertex_index,
                   s.lower_x, s.lower_y,
                   row_number() OVER (
                       PARTITION BY s.mode, s.cell_id
                       ORDER BY ST_Distance(
                           s.clipped_geom,
                           ST_Point(s.lower_x + {resolution} / 2.0,
                                    s.lower_y + {resolution} / 2.0)
                       ), s.edge_key
                   ) AS rank
            FROM road_segments s
            WHERE NOT EXISTS (
                SELECT 1 FROM chosen_vertices v
                WHERE v.mode = s.mode AND v.cell_id = s.cell_id
            )
        ), chosen_projections AS (
            SELECT * EXCLUDE (rank)
            FROM projection_candidates
            WHERE rank = 1
        ), selected AS (
            SELECT * FROM chosen_vertices
            UNION ALL
            SELECT * FROM chosen_projections
        )
        SELECT mode, cell_id, way_id, edge_key, reverse_edge_key,
               osm_node_id, x, y, vertex_index,
               ST_LineLocatePoint(
                   ST_GeomFromWKB(geometry_wkb), ST_Point(x, y)
               )::DOUBLE AS fraction
        FROM selected
    """, [str(nodes_path)])
    connection.execute(f"""
        CREATE OR REPLACE TEMP TABLE _transit_bike_on_car_{resolution} AS
        SELECT c.cell_id, b.edge_key, b.reverse_edge_key,
               c.x::DOUBLE AS x, c.y::DOUBLE AS y,
               ST_LineLocatePoint(
                   b.geom, ST_Point(c.x, c.y)
               )::DOUBLE AS fraction,
               v.vertex_index::INTEGER AS vertex_index
        FROM _transit_mode_points_{resolution} c
        JOIN _transit_crossings_{resolution} b
          ON b.mode = 'bike'
         AND b.cell_id = c.cell_id
         AND b.way_id = c.way_id
         AND ST_Distance(b.geom, ST_Point(c.x, c.y)) < 1e-7
        LEFT JOIN LATERAL (
            SELECT (u.vertex_index - 1)::INTEGER AS vertex_index
            FROM UNNEST(b.node_ids) WITH ORDINALITY
                AS u(node_id, vertex_index)
            JOIN read_parquet(?) n ON n.node_id = u.node_id
            WHERE c.osm_node_id IS NOT NULL
              AND n.node_id = c.osm_node_id
            ORDER BY u.vertex_index
            LIMIT 1
        ) v ON TRUE
        WHERE c.mode = 'car'
        QUALIFY row_number() OVER (
            PARTITION BY c.cell_id ORDER BY b.edge_key
        ) = 1
    """, [str(nodes_path)])
    return connection.execute(f"""
        WITH car AS (
            SELECT * FROM _transit_mode_points_{resolution}
            WHERE mode = 'car'
        ), bike AS (
            SELECT b.cell_id, b.edge_key, b.reverse_edge_key,
                   b.x, b.y, b.fraction, b.vertex_index
            FROM _transit_mode_points_{resolution} b
            WHERE b.mode = 'bike'
        ), bike_choice AS (
            SELECT coalesce(c.cell_id, b.cell_id) AS cell_id,
                   coalesce(on_car.edge_key, b.edge_key) AS edge_key,
                   CASE WHEN on_car.edge_key IS NOT NULL
                        THEN on_car.reverse_edge_key
                        ELSE b.reverse_edge_key END AS reverse_edge_key,
                   coalesce(on_car.x, b.x) AS x,
                   coalesce(on_car.y, b.y) AS y,
                   coalesce(on_car.fraction, b.fraction) AS fraction,
                   CASE WHEN on_car.edge_key IS NOT NULL
                        THEN on_car.vertex_index
                        ELSE b.vertex_index END AS vertex_index
            FROM car c
            FULL OUTER JOIN bike b USING (cell_id)
            LEFT JOIN _transit_bike_on_car_{resolution} on_car
              ON on_car.cell_id = c.cell_id
        )
        SELECT coalesce(c.cell_id, b.cell_id)::BIGINT AS cell_id,
               CASE WHEN c.cell_id IS NULL THEN NULL
                    ELSE -(c.cell_id + 1)::BIGINT END AS node_id,
               CASE WHEN b.edge_key IS NULL THEN NULL
                    ELSE -(b.cell_id + 1)::BIGINT END AS bike_node_id,
               coalesce(c.x, b.x)::DOUBLE AS x,
               coalesce(c.y, b.y)::DOUBLE AS y,
               b.x::DOUBLE AS bike_x,
               b.y::DOUBLE AS bike_y,
               'transit'::VARCHAR AS role,
               'transit'::VARCHAR AS weight_source,
               CASE WHEN c.cell_id IS NULL THEN 'transit_bike'
                    WHEN b.edge_key IS NULL THEN 'transit_car'
                    ELSE 'transit' END::VARCHAR AS method,
               TRUE AS in_cell,
               0::INTEGER AS n_candidates,
               0.0::DOUBLE AS total_weight,
               0.0::DOUBLE AS distance_to_weighted_centre_m,
               TRUE AS crossed_by_candidate_edge,
               c.edge_key::VARCHAR AS split_edge_key,
               c.reverse_edge_key::VARCHAR AS split_reverse_edge_key,
               c.fraction::DOUBLE AS split_fraction,
               c.vertex_index::INTEGER AS split_vertex_index,
               b.edge_key::VARCHAR AS bike_split_edge_key,
               b.reverse_edge_key::VARCHAR AS bike_split_reverse_edge_key,
               b.fraction::DOUBLE AS bike_split_fraction,
               b.vertex_index::INTEGER AS bike_split_vertex_index,
               FALSE AS residents,
               FALSE AS jobs_ge1,
               FALSE AS jobs_lt1_only,
               FALSE AS services,
               FALSE AS nature
        FROM car c
        FULL OUTER JOIN bike_choice b USING (cell_id)
        ORDER BY cell_id
    """).to_arrow_table()


def _build_point_pilot_halo(
    connection: duckdb.DuckDBPyConnection,
    contours_path: Path,
    department: str,
    halo_km: float,
) -> None:
    """Build the shared EPSG:3035 pilot halo from one contour scan."""
    connection.execute("""
        CREATE OR REPLACE TEMP TABLE _point_department_communes AS
        SELECT ST_Transform(ST_MakeValid(geom), 'EPSG:4326', 'EPSG:3035',
                            always_xy := true) AS geom
        FROM ST_Read(?)
        WHERE departement = ?
    """, [str(contours_path), department])
    connection.execute(
        """
        CREATE OR REPLACE TEMP TABLE pilot_halo AS
        SELECT ST_Buffer(ST_Union_Agg(geom), ?) AS geom
        FROM _point_department_communes
        """,
        [halo_km * 1000],
    )
    row = connection.execute(
        "SELECT geom IS NOT NULL AND NOT ST_IsEmpty(geom) FROM pilot_halo"
    ).fetchone()
    if row is None or not row[0]:
        raise ValueError(f"no commune contours found for department {department!r}")


def _pilot_halo_fingerprint(
    contours_path: Path, department: str, halo_km: float
) -> str:
    logic = inspect.getsource(_build_point_pilot_halo).encode("utf-8")
    logic += json.dumps([department, halo_km], ensure_ascii=True).encode("utf-8")
    return point_fingerprint([contours_path], logic)


def _load_or_build_point_pilot_halo(
    connection: duckdb.DuckDBPyConnection,
    contours_path: Path,
    department: str,
    halo_km: float,
    cache_path: Path,
) -> None:
    """Reuse the pilot halo cache, rebuilding it when inputs or logic change."""
    fingerprint = _pilot_halo_fingerprint(contours_path, department, halo_km)
    marker = cache_path.with_suffix(".json")
    if cache_path.is_file() and marker.is_file():
        cached = json.loads(marker.read_text(encoding="utf-8"))
        if cached.get("fingerprint") == fingerprint:
            connection.execute(
                """
                CREATE OR REPLACE TEMP TABLE pilot_halo AS
                SELECT ST_GeomFromWKB(geometry_wkb) AS geom
                FROM read_parquet(?)
                """,
                [str(cache_path)],
            )
            row = connection.execute(
                "SELECT geom IS NOT NULL AND NOT ST_IsEmpty(geom) FROM pilot_halo"
            ).fetchone()
            if row is None or not row[0]:
                raise ValueError(f"invalid pilot halo cache: {cache_path}")
            return

    _build_point_pilot_halo(connection, contours_path, department, halo_km)
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    temporary = cache_path.with_name(cache_path.name + ".tmp")
    marker_temporary = marker.with_name(marker.name + ".tmp")
    try:
        connection.execute(
            """
            COPY (
                SELECT ST_AsWKB(geom) AS geometry_wkb FROM pilot_halo
            ) TO ? (FORMAT PARQUET)
            """,
            [str(temporary)],
        )
        replace_with_retry(temporary, cache_path)
        marker_temporary.write_text(
            json.dumps({"fingerprint": fingerprint}, sort_keys=True),
            encoding="utf-8",
        )
        replace_with_retry(marker_temporary, marker)
    finally:
        temporary.unlink(missing_ok=True)
        marker_temporary.unlink(missing_ok=True)


def _load_nature_boundaries(
    connection: duckdb.DuckDBPyConnection,
    years: tuple[int, ...],
    nature_paths: dict[int, Path],
    contours_path: Path,
    department: str,
    halo_km: float,
    clip_tolerance_m: float,
    halo_cache_path: Path,
) -> None:
    connection.execute("LOAD spatial")
    _load_or_build_point_pilot_halo(
        connection, contours_path, department, halo_km, halo_cache_path
    )
    parts = []
    parameters: list[object] = []
    for year in years:
        parts.append(
            f"SELECT {year}::INTEGER AS year, class, geom "
            "FROM read_parquet(?)"
        )
        parameters.append(str(nature_paths[year]))
    connection.execute(
        f"""
        CREATE OR REPLACE TEMP TABLE _point_nature_polygons AS
        {" UNION ALL ".join(parts)}
        """,
        parameters,
    )
    connection.execute(
        """
        CREATE OR REPLACE TEMP TABLE _point_nature_boundaries AS
        SELECT p.year, p.class,
               ST_Difference(
                   ST_Boundary(p.geom),
                   ST_Buffer(ST_Boundary(h.geom), ?)
               ) AS geom
        FROM _point_nature_polygons p CROSS JOIN pilot_halo h
        """,
        [clip_tolerance_m],
    )


def _append_nature_weights(
    connection: duckdb.DuckDBPyConnection,
    resolution: int,
    spacing_m: float,
) -> None:
    """Append midpoint samples on clipped nature boundaries (metres; section 4.2)."""
    connection.execute(
        f"""
        INSERT INTO _point_weights_{resolution}
        WITH boundary_parts AS (
            SELECT year, class, unnest(ST_Dump(geom)) AS part
            FROM _point_nature_boundaries
        ), boundary_rings AS (
            SELECT row_number() OVER () AS ring_id, year, class,
                   part.geom AS line
            FROM boundary_parts
            WHERE ST_Length(part.geom) > 0
        ), vertices AS (
            SELECT ring_id, year, class,
                   vertex.path[1] AS ordinal, vertex.geom AS point
            FROM (
                SELECT ring_id, year, class,
                       unnest(ST_Dump(ST_Points(line))) AS vertex
                FROM boundary_rings
            )
        ), ordered_vertices AS (
            SELECT ring_id, year, class, ordinal, point,
                   lag(point) OVER (
                       PARTITION BY ring_id ORDER BY ordinal
                   ) AS previous
            FROM vertices
        ), segments AS (
            SELECT ring_id, year, class,
                   ST_MakeLine(previous, point) AS line
            FROM ordered_vertices
            WHERE previous IS NOT NULL AND NOT ST_Equals(previous, point)
        ), segment_bounds AS (
            SELECT ring_id, year, class, line,
                   floor(ST_XMin(line) / {resolution})::BIGINT AS min_x,
                   floor(ST_XMax(line) / {resolution})::BIGINT AS max_x,
                   floor(ST_YMin(line) / {resolution})::BIGINT AS min_y,
                   floor(ST_YMax(line) / {resolution})::BIGINT AS max_y
            FROM segments
        ), eligible_cells AS (
            SELECT c.cell_id, c.source_year
            FROM _point_cells_{resolution} c
            WHERE c.nature
              AND NOT EXISTS (
                  SELECT 1 FROM _point_weights_{resolution} w
                  WHERE w.cell_id = c.cell_id AND w.weight > 0
                    AND w.source IN ('dwellings', 'premises', 'services')
              )
        ), candidate_cells AS (
            SELECT DISTINCT s.ring_id, s.year, s.class, cells.cell_id,
                   xs.x * {resolution}::DOUBLE AS lower_x,
                   ys.y * {resolution}::DOUBLE AS lower_y
            FROM segment_bounds s
            CROSS JOIN LATERAL generate_series(s.min_x, s.max_x) AS xs(x)
            CROSS JOIN LATERAL generate_series(s.min_y, s.max_y) AS ys(y)
            JOIN eligible_cells cells
              ON cells.cell_id = (ys.y * {_CELL_ID_BASE} + xs.x)::BIGINT
             AND cells.source_year = s.year
        ), intersections AS (
            SELECT c.cell_id, c.year, c.class, c.ring_id,
                   c.lower_x, c.lower_y,
                   ST_Intersection(
                       r.line,
                       ST_MakeEnvelope(
                           c.lower_x, c.lower_y,
                           c.lower_x + {resolution},
                           c.lower_y + {resolution}
                       )
                   ) AS geom
            FROM candidate_cells c
            JOIN boundary_rings r USING (ring_id)
        ), parts AS (
            SELECT cell_id, year AS source_year, class, ring_id,
                   lower_x, lower_y,
                   unnest(ST_Dump(geom)) AS part
            FROM intersections
        ), cell_lines AS (
            SELECT cell_id, source_year, class, lower_x, lower_y,
                   part.geom AS line,
                   ST_Length(part.geom)::DOUBLE AS length_m
            FROM parts
            WHERE ST_Length(part.geom) > 0
              AND ST_XMin(part.geom) <> lower_x + {resolution}
              AND ST_YMin(part.geom) <> lower_y + {resolution}
        ), samples AS (
            SELECT cell_id, ST_LineInterpolatePoint(
                line,
                (i * ? + least(?, length_m - i * ?) / 2.0) / length_m
            ) AS point
            FROM cell_lines
            CROSS JOIN LATERAL generate_series(
                0, ceil(length_m / ?)::BIGINT - 1
            ) AS steps(i)
        )
        SELECT cell_id, 'nature', ST_X(point), ST_Y(point), 1.0
        FROM samples
        """,
        [spacing_m, spacing_m, spacing_m, spacing_m],
    )


def _stage_premises_weights(
    temporary_directory: Path,
    year: int,
    paths: list[Path],
    passage: dict[str, str],
    members: dict[str, str],
    config: PremisesConfig,
    expected: Path,
    resolution: int,
) -> Path:
    output = temporary_directory / f"premises_{year}.parquet"
    connection, spill = open_restricted_connection(temporary_directory)
    try:
        prepare_premises_weights(
            connection, paths, passage, members, config, resolution, expected
        )
        connection.execute(
            """
            COPY (
                SELECT x::DOUBLE AS x, y::DOUBLE AS y, weight::DOUBLE AS weight
                FROM premises_scoped
                WHERE x IS NOT NULL AND y IS NOT NULL
                  AND isfinite(x) AND isfinite(y) AND x >= 0 AND y >= 0
                  AND weight > 0
            ) TO ? (FORMAT PARQUET)
            """,
            [str(output)],
        )
    finally:
        connection.close()
        spill.cleanup()
    return output


def _stage_occupied_dwelling_locations(
    connection: duckdb.DuckDBPyConnection,
    paths_2022: list[Path],
    paths_2024: list[Path],
    origins_config: OriginsConfig,
    vintage: int,
    resolutions: tuple[int, int],
) -> None:
    vintage_config = origins_config.vintages[vintage]
    second_home_column = vintage_config.second_home_column
    source_paths = [str(path) for path in paths_2022]
    later_paths = [str(path) for path in paths_2024]
    duplicate_later_ids = connection.execute(
        """
        SELECT count(*) FROM (
            SELECT idlocal FROM read_parquet(?)
            WHERE idlocal IS NOT NULL GROUP BY idlocal HAVING count(*) > 1
        )
        """,
        [later_paths],
    ).fetchone()
    if duplicate_later_ids is None or duplicate_later_ids[0]:
        raise ValueError("duplicate 2024 FF idlocal values in point inputs")
    effective_second_home = (
        "CASE WHEN ? = 'hybrid_2024' "
        "AND later.rppo_rs IN ('RS', 'RPPO') "
        f"THEN later.rppo_rs ELSE f.{second_home_column} END"
    )
    connection.execute(
        f"""
        CREATE OR REPLACE TEMP TABLE _point_dwelling_locations AS
        SELECT try_cast(f.X AS DOUBLE) AS x, try_cast(f.Y AS DOUBLE) AS y
        FROM read_parquet(?) f
        LEFT JOIN read_parquet(?) later ON f.idlocal = later.idlocal
        WHERE f.logh = ? AND f.ccthp IS DISTINCT FROM ?
          AND {effective_second_home} IS DISTINCT FROM ?
          AND f.X IS NOT NULL AND f.Y IS NOT NULL
          AND isfinite(try_cast(f.X AS DOUBLE))
          AND isfinite(try_cast(f.Y AS DOUBLE))
          AND try_cast(f.X AS DOUBLE) >= 0 AND try_cast(f.Y AS DOUBLE) >= 0
          AND (
              (try_cast(floor(try_cast(f.Y AS DOUBLE) / {resolutions[0]})
                        AS BIGINT) * {_CELL_ID_BASE}
               + try_cast(floor(try_cast(f.X AS DOUBLE) / {resolutions[0]})
                          AS BIGINT))
                  IN (SELECT cell_id FROM _point_cells_{resolutions[0]})
              OR
              (try_cast(floor(try_cast(f.Y AS DOUBLE) / {resolutions[1]})
                        AS BIGINT) * {_CELL_ID_BASE}
               + try_cast(floor(try_cast(f.X AS DOUBLE) / {resolutions[1]})
                          AS BIGINT))
                  IN (SELECT cell_id FROM _point_cells_{resolutions[1]})
          )
        """,
        [
            source_paths,
            later_paths,
            origins_config.logh,
            origins_config.vacant_code,
            vintage_config.second_home_source,
            vintage_config.second_home_code,
        ],
    )


def _build_point_weights(
    connection: duckdb.DuckDBPyConnection,
    years: tuple[int, ...],
    resolutions: tuple[int, int],
    services_paths: dict[int, Path],
    premises_paths: dict[int, Path],
) -> None:
    for resolution in resolutions:
        connection.execute(
            f"""
            CREATE OR REPLACE TEMP TABLE _point_weights_{resolution} (
                cell_id BIGINT, source VARCHAR, x DOUBLE, y DOUBLE, weight DOUBLE
            )
            """
        )
        connection.execute(
            f"""
            INSERT INTO _point_weights_{resolution}
            SELECT c.cell_id, 'dwellings', d.x, d.y, 1.0
            FROM _point_dwelling_locations d
            JOIN _point_cells_{resolution} c
              ON c.cell_id = (floor(d.y / {resolution})::BIGINT
                                  * {_CELL_ID_BASE}
                               + floor(d.x / {resolution})::BIGINT)
            """
        )
        for year in years:
            connection.execute(
                f"""
                INSERT INTO _point_weights_{resolution}
                SELECT c.cell_id, 'premises', p.x, p.y, p.weight
                FROM read_parquet(?) p
                JOIN _point_cells_{resolution} c
                  ON c.source_year = ? AND c.cell_id =
                     (floor(p.y / {resolution})::BIGINT * {_CELL_ID_BASE}
                      + floor(p.x / {resolution})::BIGINT)
                """,
                [str(premises_paths[year]), year],
            )
            cell_column = (
                "cell_id_200m"
                if resolution == resolutions[0]
                else "cell_id_1km"
            )
            connection.execute(
                f"""
                INSERT INTO _point_weights_{resolution}
                SELECT c.cell_id, 'services', p.x::DOUBLE, p.y::DOUBLE, 1.0
                FROM read_parquet(?) p
                JOIN _point_cells_{resolution} c
                  ON c.cell_id = p.{cell_column} AND c.source_year = ?
                WHERE p.x IS NOT NULL AND p.y IS NOT NULL
                  AND isfinite(p.x) AND isfinite(p.y)
                """,
                [str(services_paths[year]), year],
            )
        connection.execute(
            f"""
            INSERT INTO _point_weights_{resolution}
            SELECT cell_id, 'centre',
                   lower_x + {resolution} / 2.0,
                   lower_y + {resolution} / 2.0, 1.0
            FROM _point_cells_{resolution}
            """
        )


def _append_point_stage_log(log_path: Path, message: str) -> None:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("a", encoding="utf-8") as stream:
        stream.write(message + "\n")


def _run_point_stage(
    log_path: Path, name: str, action: Callable[[], _StageResult]
) -> tuple[_StageResult, float]:
    started = time.perf_counter()
    result = action()
    elapsed = time.perf_counter() - started
    _append_point_stage_log(log_path, f"{name}: {elapsed:.3f} s")
    return result, elapsed


def _point_output_schema(include_bike: bool) -> pa.Schema:
    columns = [
        ("cell_id", pa.int64()),
        ("node_id", pa.int64()),
    ]
    if include_bike:
        columns.extend(
            [
                ("bike_node_id", pa.int64()),
                ("bike_x", pa.float64()),
                ("bike_y", pa.float64()),
            ]
        )
    columns.extend(
        [
            ("x", pa.float64()),
            ("y", pa.float64()),
            *([("role", pa.string())] if include_bike else []),
            ("weight_source", pa.string()),
            ("method", pa.string()),
            ("in_cell", pa.bool_()),
            ("n_candidates", pa.int32()),
            ("total_weight", pa.float64()),
            ("distance_to_weighted_centre_m", pa.float64()),
            ("crossed_by_candidate_edge", pa.bool_()),
            ("split_edge_key", pa.string()),
            ("split_reverse_edge_key", pa.string()),
            ("split_fraction", pa.float64()),
            ("split_vertex_index", pa.int32()),
            *(
                [
                    ("bike_split_edge_key", pa.string()),
                    ("bike_split_reverse_edge_key", pa.string()),
                    ("bike_split_fraction", pa.float64()),
                    ("bike_split_vertex_index", pa.int32()),
                ]
                if include_bike
                else []
            ),
            ("residents", pa.bool_()),
            ("jobs_ge1", pa.bool_()),
            ("jobs_lt1_only", pa.bool_()),
            ("services", pa.bool_()),
            ("nature", pa.bool_()),
        ]
    )
    return pa.schema(columns)


def _dropped_point_schema() -> pa.Schema:
    return pa.schema(
        [
            ("cell_id", pa.int64()),
            ("reason", pa.string()),
            ("residents", pa.bool_()),
            ("jobs_ge1", pa.bool_()),
            ("jobs_lt1_only", pa.bool_()),
            ("services", pa.bool_()),
            ("nature", pa.bool_()),
        ]
    )


def _candidate_cell_groups(
    candidate_ids: np.ndarray, candidate_xy: np.ndarray, resolution: int
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    cell_ids = (
        np.floor(candidate_xy[:, 1] / resolution).astype(np.int64)
        * _CELL_ID_BASE
        + np.floor(candidate_xy[:, 0] / resolution).astype(np.int64)
    )
    order = np.lexsort((candidate_ids, cell_ids))
    return cell_ids[order], candidate_ids[order], candidate_xy[order]


def _nearest_candidate_indices(
    tree: cKDTree,
    candidate_ids: np.ndarray,
    points_xy: np.ndarray,
) -> tuple[np.ndarray, np.ndarray]:
    distances, indices = tree.query(points_xy, k=1)
    distances = np.asarray(distances, dtype=np.float64)
    indices = np.asarray(indices, dtype=np.int64)
    if len(candidate_ids) > 1 and len(indices):
        second_distances = np.asarray(
            tree.query(points_xy, k=2)[0][:, 1], dtype=np.float64
        )
        tied = np.flatnonzero(
            np.isclose(distances, second_distances, rtol=0.0, atol=1e-9)
        )
        for position in tied:
            matches = tree.query_ball_point(
                points_xy[position], distances[position] + 1e-9
            )
            indices[position] = min(matches, key=lambda index: candidate_ids[index])
            distances[position] = np.hypot(
                *(points_xy[position] - tree.data[indices[position]])
            )
    return distances, indices


def _selected_weights(
    connection: duckdb.DuckDBPyConnection,
    resolution: int,
    cell_ids: np.ndarray,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    connection.register(
        "_point_block_transfer",
        pa.table({"cell_id": pa.array(cell_ids, type=pa.int64())}),
    )
    try:
        table = connection.execute(
            f"""
            WITH totals AS (
                SELECT w.cell_id, w.source, sum(w.weight) AS total_weight
                FROM _point_weights_{resolution} w
                JOIN _point_block_transfer b USING (cell_id)
                GROUP BY w.cell_id, w.source
                HAVING sum(w.weight) > 0
            ), choices AS (
                SELECT cell_id, source
                FROM (
                    SELECT cell_id, source,
                           row_number() OVER (
                               PARTITION BY cell_id
                               ORDER BY CASE source
                                   WHEN 'dwellings' THEN 1
                                   WHEN 'premises' THEN 2
                                   WHEN 'services' THEN 3
                                   WHEN 'nature' THEN 4
                                   ELSE 5
                               END
                           ) AS priority
                    FROM totals
                )
                WHERE priority = 1
            )
            SELECT w.cell_id, w.source, w.x, w.y, w.weight
            FROM _point_weights_{resolution} w
            JOIN choices c USING (cell_id, source)
            ORDER BY w.cell_id, w.x, w.y
            """
        ).to_arrow_table()
    finally:
        connection.unregister("_point_block_transfer")
    weight_cell_ids = np.asarray(
        table.column("cell_id").to_numpy(zero_copy_only=False), dtype=np.int64
    )
    weight_xy = np.column_stack(
        (
            table.column("x").to_numpy(zero_copy_only=False),
            table.column("y").to_numpy(zero_copy_only=False),
        )
    ).astype(np.float64, copy=False)
    weight_values = np.asarray(
        table.column("weight").to_numpy(zero_copy_only=False), dtype=np.float64
    )
    source_by_cell = np.full(len(cell_ids), "centre", dtype=object)
    if len(weight_cell_ids):
        starts = np.r_[True, weight_cell_ids[1:] != weight_cell_ids[:-1]]
        first_rows = np.flatnonzero(starts)
        source_by_cell[np.searchsorted(cell_ids, weight_cell_ids[starts])] = (
            np.asarray(
                table.column("source")
                .take(pa.array(first_rows, type=pa.int64()))
                .to_pylist(),
                dtype=object,
            )
        )
    return weight_cell_ids, weight_xy, weight_values, source_by_cell


def _point_projection_rows(
    connection: duckdb.DuckDBPyConnection,
    resolution: int,
    cell_ids: np.ndarray,
    centres: np.ndarray,
) -> pa.Table:
    if not len(cell_ids):
        return pa.table(
            {
                "cell_id": pa.array([], type=pa.int64()),
                "edge_key": pa.array([], type=pa.string()),
                "reverse_edge_key": pa.array([], type=pa.string()),
                "bike_edge_key": pa.array([], type=pa.string()),
                "bike_reverse_edge_key": pa.array([], type=pa.string()),
                "x": pa.array([], type=pa.float64()),
                "y": pa.array([], type=pa.float64()),
                "fraction": pa.array([], type=pa.float64()),
            }
        )
    connection.register(
        "_point_projection_transfer",
        pa.table(
            {
                "cell_id": pa.array(cell_ids, type=pa.int64()),
                "x": pa.array(centres[:, 0], type=pa.float64()),
                "y": pa.array(centres[:, 1], type=pa.float64()),
            }
        ),
    )
    try:
        return connection.execute(
            f"""
            WITH projected AS (
                SELECT c.cell_id, c.edge_key, c.reverse_edge_key,
                       c.bike_edge_key, c.bike_reverse_edge_key,
                       ST_GeomFromWKB(c.clipped_wkb) AS clipped_geom,
                       ST_GeomFromWKB(c.geometry_wkb) AS edge_geom,
                       ST_Point(p.x, p.y) AS weighted_centre,
                       ST_ClosestPoint(
                           ST_GeomFromWKB(c.clipped_wkb),
                           ST_Point(p.x, p.y)
                       ) AS point
                FROM _candidate_crossings_{resolution} c
                JOIN _point_projection_transfer p USING (cell_id)
            ), ranked AS (
                SELECT *, row_number() OVER (
                    PARTITION BY cell_id
                    ORDER BY ST_Distance(weighted_centre, point), edge_key
                ) AS rank
                FROM projected
            )
            SELECT cell_id, edge_key, reverse_edge_key,
                   bike_edge_key, bike_reverse_edge_key,
                   ST_X(point) AS x, ST_Y(point) AS y,
                   ST_LineLocatePoint(edge_geom, point) AS fraction
            FROM ranked
            WHERE rank = 1
            """
        ).to_arrow_table()
    finally:
        connection.unregister("_point_projection_transfer")


def _write_point_resolution(
    connection: duckdb.DuckDBPyConnection,
    *,
    resolution: int,
    block_size: int,
    candidates: np.ndarray,
    candidate_xy: np.ndarray,
    candidate_tree: cKDTree,
    crossed_cells: set[int],
    output_path: Path,
    dropped_path: Path,
    nearest_node_max_distance_m: float,
    candidate_bike_node_ids: np.ndarray | None = None,
    bike_node_ids: np.ndarray | None = None,
    bike_xy: np.ndarray | None = None,
    bike_tree: cKDTree | None = None,
) -> tuple[int, int, int]:
    include_bike = candidate_bike_node_ids is not None
    if include_bike != (bike_node_ids is not None and bike_tree is not None):
        raise ValueError("car and bike candidate arrays must be supplied together")
    schema = _point_output_schema(include_bike)
    writer = pq.ParquetWriter(output_path, schema, compression="zstd")
    dropped_writer = pq.ParquetWriter(
        dropped_path, _dropped_point_schema(), compression="zstd"
    )
    candidate_cell_ids, grouped_ids, grouped_xy = _candidate_cell_groups(
        candidates, candidate_xy, resolution
    )
    crossed_sorted = np.asarray(sorted(crossed_cells), dtype=np.int64)
    row_count = 0
    out_of_cell_count = 0
    dropped_count = 0
    last_cell_id = -1
    try:
        while True:
            cell_table = connection.execute(
                f"""
                SELECT cell_id, residents, jobs_ge1, jobs_lt1_only,
                       services, nature
                FROM _point_cells_{resolution}
                WHERE cell_id > ? ORDER BY cell_id LIMIT ?
                """,
                [last_cell_id, block_size],
            ).to_arrow_table()
            if not cell_table.num_rows:
                break
            cell_ids = np.asarray(
                cell_table.column("cell_id").to_numpy(zero_copy_only=False),
                dtype=np.int64,
            )
            (
                weight_cell_ids,
                weight_xy,
                weight_values,
                weight_sources,
            ) = _selected_weights(connection, resolution, cell_ids)
            (
                selected_indices,
                candidate_counts,
                total_weights,
                centres,
                _,
            ) = _select_weighted_medians(
                cell_ids,
                candidate_cell_ids,
                grouped_ids,
                grouped_xy,
                weight_cell_ids,
                weight_xy,
                weight_values,
            )
            crossed_positions = np.searchsorted(crossed_sorted, cell_ids)
            crossed = crossed_positions < len(crossed_sorted)
            crossed[crossed] &= (
                crossed_sorted[crossed_positions[crossed]]
                == cell_ids[crossed]
            )
            has_node = selected_indices >= 0
            split_cells = cell_ids[(~has_node) & crossed]
            if len(split_cells):
                connection.register(
                    "_point_vertex_transfer",
                    pa.table(
                        {"cell_id": pa.array(split_cells, type=pa.int64())}
                    ),
                )
                try:
                    vertex_table = connection.execute(
                        f"""
                        SELECT v.cell_id, v.node_id, v.x, v.y,
                               v.vertex_index, v.edge_key, v.reverse_edge_key,
                               v.bike_edge_key, v.bike_reverse_edge_key,
                               v.geometry_wkb
                        FROM _candidate_vertices_{resolution} v
                        JOIN _point_vertex_transfer b USING (cell_id)
                        ORDER BY v.cell_id, v.node_id, v.edge_key
                        """
                    ).to_arrow_table()
                finally:
                    connection.unregister("_point_vertex_transfer")
            else:
                vertex_table = pa.table(
                    {
                        "cell_id": pa.array([], type=pa.int64()),
                        "node_id": pa.array([], type=pa.int64()),
                        "x": pa.array([], type=pa.float64()),
                        "y": pa.array([], type=pa.float64()),
                        "vertex_index": pa.array([], type=pa.int32()),
                        "edge_key": pa.array([], type=pa.string()),
                        "reverse_edge_key": pa.array([], type=pa.string()),
                        "bike_edge_key": pa.array([], type=pa.string()),
                        "bike_reverse_edge_key": pa.array([], type=pa.string()),
                        "geometry_wkb": pa.array([], type=pa.binary()),
                    }
                )
            vertex_cell_ids = np.asarray(
                vertex_table.column("cell_id").to_numpy(zero_copy_only=False),
                dtype=np.int64,
            )
            vertex_node_ids = np.asarray(
                vertex_table.column("node_id").to_numpy(zero_copy_only=False),
                dtype=np.int64,
            )
            vertex_xy = np.column_stack(
                (
                    vertex_table.column("x").to_numpy(zero_copy_only=False),
                    vertex_table.column("y").to_numpy(zero_copy_only=False),
                )
            ).astype(np.float64, copy=False)
            if len(vertex_cell_ids):
                vertex_order = np.lexsort((vertex_node_ids, vertex_cell_ids))
                vertex_cell_ids = vertex_cell_ids[vertex_order]
                vertex_node_ids = vertex_node_ids[vertex_order]
                vertex_xy = vertex_xy[vertex_order]
                vertex_table = vertex_table.take(
                    pa.array(vertex_order, type=pa.int64())
                )
                split_cell_ids = np.unique(vertex_cell_ids)
                (
                    split_indices,
                    split_candidate_counts,
                    _,
                    _,
                    _,
                ) = _select_weighted_medians(
                    split_cell_ids,
                    vertex_cell_ids,
                    vertex_node_ids,
                    vertex_xy,
                    weight_cell_ids,
                    weight_xy,
                    weight_values,
                )
                split_cell_positions = np.searchsorted(cell_ids, split_cell_ids)
                selected_indices[split_cell_positions] = -2 - split_indices
                candidate_counts[split_cell_positions] = split_candidate_counts

            methods = np.full(len(cell_ids), "nearest_node", dtype=object)
            methods[has_node] = "node_in_cell"
            is_vertex_split = selected_indices <= -2
            methods[is_vertex_split] = "split_vertex"
            no_candidate_crossing = (~has_node) & crossed & ~is_vertex_split
            is_split = is_vertex_split | no_candidate_crossing
            methods[no_candidate_crossing] = "split_projection"

            point_ids = np.empty(len(cell_ids), dtype=np.int64)
            point_xy = np.empty((len(cell_ids), 2), dtype=np.float64)
            point_distances = np.empty(len(cell_ids), dtype=np.float64)
            point_ids[has_node] = grouped_ids[selected_indices[has_node]]
            point_xy[has_node] = grouped_xy[selected_indices[has_node]]
            point_distances[has_node] = np.hypot(
                point_xy[has_node, 0] - centres[has_node, 0],
                point_xy[has_node, 1] - centres[has_node, 1],
            )
            in_cell = has_node.copy()
            split_edge_keys = np.full(len(cell_ids), None, dtype=object)
            split_reverse_keys = np.full(len(cell_ids), None, dtype=object)
            split_bike_keys = np.full(len(cell_ids), None, dtype=object)
            split_bike_reverse_keys = np.full(len(cell_ids), None, dtype=object)
            has_bike_split_edge = np.zeros(len(cell_ids), dtype=np.bool_)
            split_fractions = np.full(len(cell_ids), np.nan, dtype=np.float64)
            split_vertex_indices = np.full(len(cell_ids), -1, dtype=np.int32)
            split_bike_fractions = np.full(len(cell_ids), np.nan, dtype=np.float64)
            split_bike_vertex_indices = np.full(len(cell_ids), -1, dtype=np.int32)

            vertex_positions = np.flatnonzero(is_vertex_split)
            selected_vertex_indices = -2 - selected_indices[vertex_positions]
            point_ids[vertex_positions] = -(cell_ids[vertex_positions] + 1)
            point_xy[vertex_positions] = vertex_xy[selected_vertex_indices]
            in_cell[vertex_positions] = True
            point_distances[vertex_positions] = np.hypot(
                point_xy[vertex_positions, 0] - centres[vertex_positions, 0],
                point_xy[vertex_positions, 1] - centres[vertex_positions, 1],
            )
            for column, target in (
                ("edge_key", split_edge_keys),
                ("reverse_edge_key", split_reverse_keys),
                ("bike_edge_key", split_bike_keys),
                ("bike_reverse_edge_key", split_bike_reverse_keys),
            ):
                target[vertex_positions] = np.asarray(
                    vertex_table.column(column).to_pylist(), dtype=object
                )[selected_vertex_indices]
            split_vertex_indices[vertex_positions] = np.asarray(
                vertex_table.column("vertex_index").to_numpy(
                    zero_copy_only=False
                ),
                dtype=np.int32,
            )[selected_vertex_indices]
            split_bike_vertex_indices[vertex_positions] = split_vertex_indices[
                vertex_positions
            ]
            has_bike_split_edge[vertex_positions] = vertex_table.column(
                "bike_edge_key"
            ).is_valid().to_numpy(zero_copy_only=False)[selected_vertex_indices]
            if len(vertex_positions):
                vertex_geometries = shapely.from_wkb(
                    np.asarray(
                        vertex_table.column("geometry_wkb").to_pylist(),
                        dtype=object,
                    )[selected_vertex_indices]
                )
                vertex_points = shapely.points(
                    point_xy[vertex_positions, 0], point_xy[vertex_positions, 1]
                )
                split_fractions[vertex_positions] = (
                    shapely.line_locate_point(vertex_geometries, vertex_points)
                    / shapely.length(vertex_geometries)
                )
                split_bike_fractions[vertex_positions] = split_fractions[
                    vertex_positions
                ]

            projection_positions = np.flatnonzero(no_candidate_crossing)
            projection_rows = _point_projection_rows(
                connection,
                resolution,
                cell_ids[projection_positions],
                centres[projection_positions],
            )
            projection_cell_ids = np.asarray(
                projection_rows.column("cell_id").to_numpy(zero_copy_only=False),
                dtype=np.int64,
            )
            projection_index = np.searchsorted(cell_ids, projection_cell_ids)
            if len(projection_index) != len(projection_positions):
                raise ValueError("candidate crossing has no in-cell projection")
            point_ids[projection_index] = -(projection_cell_ids + 1)
            point_xy[projection_index, 0] = projection_rows.column(
                "x"
            ).to_numpy(zero_copy_only=False)
            point_xy[projection_index, 1] = projection_rows.column(
                "y"
            ).to_numpy(zero_copy_only=False)
            point_distances[projection_index] = np.hypot(
                point_xy[projection_index, 0] - centres[projection_index, 0],
                point_xy[projection_index, 1] - centres[projection_index, 1],
            )
            in_cell[projection_index] = True
            for column, target in (
                ("edge_key", split_edge_keys),
                ("reverse_edge_key", split_reverse_keys),
                ("bike_edge_key", split_bike_keys),
                ("bike_reverse_edge_key", split_bike_reverse_keys),
            ):
                target[projection_index] = np.asarray(
                    projection_rows.column(column).to_pylist(), dtype=object
                )
            split_fractions[projection_index] = projection_rows.column(
                "fraction"
            ).to_numpy(zero_copy_only=False)
            split_bike_fractions[projection_index] = split_fractions[
                projection_index
            ]
            has_bike_split_edge[projection_index] = projection_rows.column(
                "bike_edge_key"
            ).is_valid().to_numpy(zero_copy_only=False)

            nearest_positions = np.flatnonzero(~has_node & ~crossed)
            if len(nearest_positions):
                nearest_distances, nearest_indices = _nearest_candidate_indices(
                    candidate_tree, candidates, centres[nearest_positions]
                )
                point_ids[nearest_positions] = candidates[nearest_indices]
                point_xy[nearest_positions] = candidate_xy[nearest_indices]
                point_distances[nearest_positions] = nearest_distances
            in_cell[has_node] = True
            too_far = (~has_node) & (~crossed) & (
                point_distances > nearest_node_max_distance_m
            )
            nature_only = (
                ~has_node
                & ~crossed
                & cell_table.column("nature").to_numpy(zero_copy_only=False)
                & ~cell_table.column("residents").to_numpy(zero_copy_only=False)
                & ~cell_table.column("jobs_ge1").to_numpy(zero_copy_only=False)
                & ~cell_table.column("jobs_lt1_only").to_numpy(zero_copy_only=False)
                & ~cell_table.column("services").to_numpy(zero_copy_only=False)
            )
            dropped = nature_only | too_far
            kept = ~dropped
            methods[nature_only] = "dropped_nature"
            methods[too_far] = "dropped_far"
            if np.any(kept):
                selected_points = {
                    "cell_id": cell_ids[kept],
                    "node_id": point_ids[kept],
                    "x": point_xy[kept, 0],
                    "y": point_xy[kept, 1],
                    "weight_source": weight_sources[kept],
                    "method": methods[kept],
                    "in_cell": in_cell[kept],
                    "n_candidates": candidate_counts[kept],
                    "total_weight": total_weights[kept],
                    "distance_to_weighted_centre_m": point_distances[kept],
                    "crossed_by_candidate_edge": crossed[kept],
                    "split_edge_key": split_edge_keys[kept],
                    "split_reverse_edge_key": split_reverse_keys[kept],
                    "split_fraction": split_fractions[kept],
                    "split_vertex_index": np.where(
                        split_vertex_indices[kept] < 0,
                        None,
                        split_vertex_indices[kept],
                    ),
                    "residents": cell_table.column("residents").to_numpy(
                        zero_copy_only=False
                    )[kept],
                    "jobs_ge1": cell_table.column("jobs_ge1").to_numpy(
                        zero_copy_only=False
                    )[kept],
                    "jobs_lt1_only": cell_table.column("jobs_lt1_only").to_numpy(
                        zero_copy_only=False
                    )[kept],
                    "services": cell_table.column("services").to_numpy(
                        zero_copy_only=False
                    )[kept],
                    "nature": cell_table.column("nature").to_numpy(
                        zero_copy_only=False
                    )[kept],
                }
                if resolution == 1000:
                    selected_points["role"] = np.full(
                        np.count_nonzero(kept), "destination"
                    )
                if include_bike:
                    if bike_xy is None or bike_tree is None or bike_node_ids is None:
                        raise ValueError("bike candidates are missing")
                    bike_point_ids = np.empty(len(cell_ids), dtype=np.int64)
                    regular_positions = np.flatnonzero(~is_split)
                    car_indices = np.searchsorted(
                        candidates, point_ids[regular_positions]
                    )
                    bike_point_ids[regular_positions] = candidate_bike_node_ids[
                        car_indices
                    ]
                    shared_bike_positions = np.flatnonzero(
                        is_split & has_bike_split_edge
                    )
                    bike_point_ids[shared_bike_positions] = point_ids[
                        shared_bike_positions
                    ]
                    fallback_bike_positions = np.flatnonzero(
                        is_split & ~has_bike_split_edge
                    )
                    if len(fallback_bike_positions):
                        _, bike_indices = _nearest_candidate_indices(
                            bike_tree, bike_node_ids, point_xy[fallback_bike_positions]
                        )
                        bike_point_ids[fallback_bike_positions] = bike_node_ids[
                            bike_indices
                        ]
                    selected_points.update(
                        {
                            "bike_node_id": bike_point_ids[kept],
                            "bike_x": point_xy[kept, 0],
                            "bike_y": point_xy[kept, 1],
                            "bike_split_edge_key": split_bike_keys[kept],
                            "bike_split_reverse_edge_key":
                                split_bike_reverse_keys[kept],
                            "bike_split_fraction": split_bike_fractions[kept],
                            "bike_split_vertex_index": np.where(
                                split_bike_vertex_indices[kept] < 0,
                                None,
                                split_bike_vertex_indices[kept],
                            ),
                        }
                    )
                writer.write_table(
                    pa.Table.from_pydict(selected_points, schema=schema)
                )
                row_count += int(np.count_nonzero(kept))
                out_of_cell_count += int(np.count_nonzero(kept & ~in_cell))
            if np.any(dropped):
                reasons = np.where(
                    nature_only, "dropped_nature", "dropped_far"
                )
                dropped_rows = {
                    "cell_id": cell_ids[dropped],
                    "reason": reasons[dropped],
                    "residents": cell_table.column("residents").to_numpy(
                        zero_copy_only=False
                    )[dropped],
                    "jobs_ge1": cell_table.column("jobs_ge1").to_numpy(
                        zero_copy_only=False
                    )[dropped],
                    "jobs_lt1_only": cell_table.column("jobs_lt1_only").to_numpy(
                        zero_copy_only=False
                    )[dropped],
                    "services": cell_table.column("services").to_numpy(
                        zero_copy_only=False
                    )[dropped],
                    "nature": cell_table.column("nature").to_numpy(
                        zero_copy_only=False
                    )[dropped],
                }
                dropped_writer.write_table(
                    pa.Table.from_pydict(
                        dropped_rows, schema=_dropped_point_schema()
                    )
                )
                dropped_count += int(np.count_nonzero(dropped))
            last_cell_id = int(cell_ids[-1])
    finally:
        writer.close()
        dropped_writer.close()
    return row_count, out_of_cell_count, dropped_count


def _write_points_summary(
    path: Path,
    *,
    state: int,
    area: str,
    fingerprint: str,
    status: str,
    counts: dict[int, tuple[int, int, int]],
    timings: dict[str, float],
) -> None:
    lines = [
        "# Gridgraph points run",
        "",
        f"- State: {state}",
        f"- Area: {area}",
        f"- Status: {status}",
        f"- Fingerprint: `{fingerprint}`",
        "",
        "| Resolution | Points | `in_cell = false` | Dropped |",
        "|---:|---:|---:|---:|",
    ]
    for resolution, (total, out_of_cell, dropped) in sorted(counts.items()):
        lines.append(
            f"| {resolution} m | {total} | {out_of_cell} | {dropped} |"
        )
    lines.extend(["", "## Stage timings", ""])
    lines.extend(
        f"- {name}: {elapsed:.3f} s" for name, elapsed in timings.items()
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _read_point_counts(
    outputs: dict[int, Path], dropped_outputs: dict[int, Path]
) -> dict[int, tuple[int, int, int]]:
    result: dict[int, tuple[int, int, int]] = {}
    with duckdb.connect() as connection:
        for resolution, path in outputs.items():
            row = connection.execute(
                """
                SELECT count(*), count(*) FILTER (WHERE NOT in_cell)
                FROM read_parquet(?)
                """,
                [str(path)],
            ).fetchone()
            if row is None:
                raise ValueError(f"cannot count output point rows in {path}")
            dropped_row = connection.execute(
                "SELECT count(*) FROM read_parquet(?)",
                [str(dropped_outputs[resolution])],
            ).fetchone()
            if dropped_row is None:
                raise ValueError(
                    "cannot count dropped output rows in "
                    f"{dropped_outputs[resolution]}"
                )
            result[resolution] = (
                int(row[0]),
                int(row[1]),
                int(dropped_row[0]),
            )
    return result


def run_points(
    state: int,
    area: str,
    *,
    force: bool = False,
    root: Path = Path("."),
    core_only: bool = False,
    repo_root: Path | None = None,
) -> dict[str, object]:
    """Build EPSG:3035 representative points in bounded cell blocks (4.2)."""
    root = root.resolve()
    if Path(area).name != area or area in {"", ".", ".."}:
        raise ValueError(f"invalid network area: {area!r}")
    pilot = load_pilot_config(root / "config" / "pilot.yaml")
    network_halo = (
        network_halo_km(root / "config" / "areas.yaml", clip_halo_km=pilot.halo_km)
        if core_only else pilot.halo_km
    )
    if state not in pilot.years:
        raise ValueError(f"unsupported point state: {state}")
    network = load_network_config(root / "config" / "network.yaml")
    if state not in network.states:
        raise ValueError(f"unsupported network state: {state}")
    origins = load_origins_config(root / "config" / "origins.yaml")
    jobs = load_jobs_config(root / "config" / "jobs.yaml")
    services = load_services_config(root / "config" / "services.yaml")
    nature = load_nature_config(root / "config" / "nature.yaml")
    years = tuple(sorted(pilot.years))
    child_resolution, parent_resolution = services.resolutions_m
    resolutions = (child_resolution, parent_resolution)
    landgrid_inputs = _point_cell_inputs(
        root, years, child_resolution, parent_resolution
    )
    service_points = {
        year: _rooted_path(
            root, services.points_pattern.format(year=year)
        )
        for year in years
    }
    nature_polygons = {
        year: _rooted_path(root, nature.polygons_pattern.format(year=year))
        for year in years
    }
    manifest = load_manifest(root / "config" / "sources.yaml")
    epci_path = _manifest_path(root, manifest, jobs.geography.epci_source)
    passage_path = _manifest_path(root, manifest, jobs.geography.passage_source)
    contours_source = _find_source(manifest, nature.contours_source)
    contours_path = _rooted_path(root, contours_source.local_path)
    members = _read_epci_members(epci_path, pilot.department, jobs.geography)
    departments = sorted({commune[:2] for commune in members})
    passages = {
        year: _read_passage(
            passage_path,
            jobs.premises.vintages[year],
            jobs.geography,
            selected_communes=set(members),
            epci_by_commune=members,
        )
        for year in years
    }
    for passage in passages.values():
        passage.update({
            native: passage.get(commune, commune)
            for native, commune in origins.cog_arrondissements.items()
        })
    premise_sources = {
        year: [
            _rooted_path(
                root,
                origins.vintages[jobs.premises.vintages[year]]
                .parquet_pattern.format(department=department),
            )
            for department in departments
        ]
        for year in years
    }
    premise_expected = {
        year: _rooted_path(
            root, jobs.report.output_directory
        ) / jobs.premises.output_pattern.format(year=year)
        for year in years
    }
    dwelling_vintage = origins.downscale.ff_vintage
    dwelling_paths = [
        _rooted_path(
            root,
            origins.vintages[dwelling_vintage]
            .parquet_pattern.format(department=department),
        )
        for department in departments
    ]
    hybrid_paths = [
        _rooted_path(
            root,
            origins.vintages[2024]
            .parquet_pattern.format(department=department),
        )
        for department in departments
    ]
    network_directory = (
        root / pilot.paths["base"] / "network" / str(state) / area
    )
    edges_path = network_directory / "edges.parquet"
    nodes_path = network_directory / "nodes.parquet"
    output_directory = network_directory / "core" if core_only else network_directory
    outputs = {
        child_resolution: output_directory
        / network.gridgraph.points_200m_pattern,
        parent_resolution: output_directory
        / network.gridgraph.points_1000m_pattern,
    }
    dropped_outputs = {
        child_resolution: output_directory
        / network.gridgraph.points_200m_dropped_pattern,
        parent_resolution: output_directory
        / network.gridgraph.points_1000m_dropped_pattern,
    }
    marker = output_directory / network.gridgraph.checkpoint_pattern
    config_paths = [
        root / "config" / name
        for name in (
            "network.yaml",
            "pilot.yaml",
            "origins.yaml",
            "jobs.yaml",
            "services.yaml",
            "nature.yaml",
            "sources.yaml",
        )
    ]
    if core_only:
        config_paths.append(root / "config" / "areas.yaml")
        config_paths.append(root / "config" / "destinations.yaml")
        if repo_root is None:
            raise ValueError("core-only points require --repo-root")
        national = repo_root.resolve() / pilot.paths["base"] / "national"
        destination_config = load_destinations_config(
            root / "config" / "destinations.yaml"
        )
        names = destination_config.bit_names()
        jobs_mask = 1 << names.index("jobs")
        service_mask = sum(
            1 << names.index(name) for name in destination_config.service_groups
        )
        nature_mask = sum(
            1 << names.index(name) for name in destination_config.nature_classes
        )
    fingerprint_inputs = [
        *config_paths,
        epci_path,
        passage_path,
        contours_path,
        edges_path,
        nodes_path,
        *dwelling_paths,
        *hybrid_paths,
        *(path for year in years for path in premise_sources[year]),
        *premise_expected.values(),
        *service_points.values(),
        *nature_polygons.values(),
        *(
            path
            for year in years
            for resolution in resolutions
            for path in landgrid_inputs[year][resolution].values()
        ),
    ]
    if core_only:
        fingerprint_inputs.extend(
            path
            for resolution in resolutions
            for sources in _national_point_inputs(national, years, resolution).values()
            for path in sources.values()
        )
    fingerprint_inputs = sorted(set(fingerprint_inputs))
    missing = [path for path in fingerprint_inputs if not path.is_file()]
    if missing:
        raise FileNotFoundError(f"missing point input(s): {missing}")
    logic_functions = (
        choose_weight_source,
        select_representative_point,
        local_car_candidates,
        foot_candidates,
        nearest_bike_nodes,
        classify_dwelling,
        prepare_premises_weights,
        stage_premises,
        reconcile_premises,
        _build_point_cell_universe,
        _point_cell_inputs,
        _edge_arrays,
        _candidate_coordinates,
        _create_candidate_edge_lines,
        _candidate_edge_crossings,
        _create_candidate_vertex_crossings,
        _candidate_cell_groups,
        _nearest_candidate_indices,
        _select_weighted_medians,
        _selected_weights,
        _point_projection_rows,
        _candidate_transit_points,
        _build_point_pilot_halo,
        _pilot_halo_fingerprint,
        _load_or_build_point_pilot_halo,
        _append_nature_weights,
        _load_nature_boundaries,
        _stage_premises_weights,
        _stage_occupied_dwelling_locations,
        _build_point_weights,
        _point_output_schema,
        _dropped_point_schema,
        _write_point_resolution,
        _write_points_summary,
        run_points,
    )
    logic = b"\n".join(
        inspect.getsource(function).encode("utf-8")
        for function in logic_functions
    )
    if core_only:
        logic += b"\ncore-only\n" + b"\n".join(
            inspect.getsource(function).encode("utf-8")
            for function in (
                _create_boundary, _national_point_inputs,
                _apply_national_point_ownership,
            )
        )
    fingerprint = point_fingerprint(fingerprint_inputs, logic)
    log_directory = _rooted_path(root, jobs.report.logs_directory)
    run_date = date.today().isoformat()
    log_path = log_directory / f"{run_date}_gridgraph_points.log"
    summary_path = log_directory / f"{run_date}_gridgraph_points_summary.md"
    _append_point_stage_log(
        log_path, f"Started points state={state} area={area} force={force}"
    )
    all_outputs = [*outputs.values(), *dropped_outputs.values()]
    if not force and checkpoint_matches(marker, fingerprint, all_outputs):
        counts = _read_point_counts(outputs, dropped_outputs)
        _append_point_stage_log(log_path, "Checkpoint matched; skipped")
        _write_points_summary(
            summary_path,
            state=state,
            area=area,
            fingerprint=fingerprint,
            status="skipped",
            counts=counts,
            timings={},
        )
        return {
            "skipped": True,
            "outputs": outputs,
            "dropped_outputs": dropped_outputs,
            "counts": counts,
            "fingerprint": fingerprint,
            "summary": summary_path,
        }

    marker.unlink(missing_ok=True)
    interim_directory = _rooted_path(root, pilot.paths["interim"])
    interim_directory.mkdir(parents=True, exist_ok=True)
    output_directory.mkdir(parents=True, exist_ok=True)
    timings: dict[str, float] = {}
    counts: dict[int, tuple[int, int, int]] = {}
    with tempfile.TemporaryDirectory(
        prefix="gridgraph_points_", dir=interim_directory
    ) as working_directory:
        working = Path(working_directory)
        connection = duckdb.connect()
        try:
            connection.execute("SET temp_directory = ?", [str(working)])
            connection.execute("LOAD spatial")
            _, elapsed = _run_point_stage(
                log_path,
                "cell universe",
                lambda: _build_point_cell_universe(
                    connection,
                    years,
                    resolutions,
                    landgrid_inputs,
                    services.scenario,
                ),
            )
            timings["cell universe"] = elapsed
            if core_only:
                def apply_core_ownership() -> None:
                    _create_boundary(connection, contours_path, pilot.department)
                    for resolution in resolutions:
                        _apply_national_point_ownership(
                            connection, national, years, resolution, pilot.department,
                            services.scenario, jobs_mask=jobs_mask,
                            service_mask=service_mask, nature_mask=nature_mask,
                        )

                _, elapsed = _run_point_stage(
                    log_path, "national core ownership", apply_core_ownership
                )
                timings["national core ownership"] = elapsed

            def build_candidates() -> CandidatePointData:
                car_from, car_to, highways, motorroad = _edge_arrays(
                    connection,
                    edges_path,
                    "car",
                    network.gridgraph.local_car_candidate_classes,
                )
                if highways is None or motorroad is None:
                    raise ValueError("car candidate edge columns are missing")
                car_nodes = local_car_candidates(
                    car_from,
                    car_to,
                    highways,
                    motorroad,
                    allowed_classes=network.gridgraph.local_car_candidate_classes,
                )
                foot_from, foot_to, _, _ = _edge_arrays(
                    connection, edges_path, "foot"
                )
                foot_nodes = foot_candidates(foot_from, foot_to)
                bike_from, bike_to, _, _ = _edge_arrays(
                    connection, edges_path, "bike"
                )
                bike_nodes = _largest_component(
                    bike_from, bike_to, weak=False
                )
                for mode, node_ids in (
                    ("car", car_nodes),
                    ("foot", foot_nodes),
                    ("bike", bike_nodes),
                ):
                    _register_candidate_nodes(connection, mode, node_ids)
                car_xy = _candidate_coordinates(
                    connection, nodes_path, "car", car_nodes
                )
                foot_xy = _candidate_coordinates(
                    connection, nodes_path, "foot", foot_nodes
                )
                bike_xy = _candidate_coordinates(
                    connection, nodes_path, "bike", bike_nodes
                )
                _create_candidate_edge_lines(
                    connection,
                    edges_path,
                    nodes_path,
                    "car",
                    network.gridgraph.local_car_candidate_classes,
                )
                _create_candidate_edge_lines(
                    connection, edges_path, nodes_path, "foot"
                )
                _create_candidate_edge_lines(
                    connection, edges_path, nodes_path, "bike"
                )
                bike_for_car = nearest_bike_nodes(
                    car_nodes, car_xy, bike_nodes, bike_xy
                )
                return CandidatePointData(
                    car_ids=car_nodes,
                    car_xy=car_xy,
                    foot_ids=foot_nodes,
                    foot_xy=foot_xy,
                    bike_ids=bike_nodes,
                    bike_xy=bike_xy,
                    bike_for_car=bike_for_car,
                    car_tree=cKDTree(car_xy),
                    foot_tree=cKDTree(foot_xy),
                    bike_tree=cKDTree(bike_xy),
                )

            candidates, elapsed = _run_point_stage(
                log_path, "candidate components and coordinates", build_candidates
            )
            timings["candidate components and coordinates"] = elapsed
            candidate_data = candidates

            def prepare_weights() -> None:
                staged_premises = {}
                for year in years:
                    staged_premises[year], premise_elapsed = _run_point_stage(
                        log_path,
                        f"premises weights {year}",
                        lambda year=year: _stage_premises_weights(
                            working,
                            year,
                            premise_sources[year],
                            passages[year],
                            members,
                            jobs.premises,
                            premise_expected[year],
                            child_resolution,
                        ),
                    )
                    timings[f"premises weights {year}"] = premise_elapsed
                _, dwellings_elapsed = _run_point_stage(
                    log_path,
                    "occupied dwelling locations",
                    lambda: _stage_occupied_dwelling_locations(
                        connection,
                        dwelling_paths,
                        hybrid_paths,
                        origins,
                        dwelling_vintage,
                        resolutions,
                    ),
                )
                timings["occupied dwelling locations"] = dwellings_elapsed
                _, weights_elapsed = _run_point_stage(
                    log_path,
                    "cell-assigned dwelling, premises and service weights",
                    lambda: _build_point_weights(
                        connection,
                        years,
                        resolutions,
                        service_points,
                        staged_premises,
                    ),
                )
                timings["cell-assigned dwelling, premises and service weights"] = (
                    weights_elapsed
                )
                _, nature_elapsed = _run_point_stage(
                    log_path,
                    "nature boundary preparation",
                    lambda: _load_nature_boundaries(
                        connection,
                        years,
                        nature_polygons,
                        contours_path,
                        pilot.department,
                        network_halo,
                        nature.clip_tolerance_m,
                        interim_directory
                        / network.gridgraph.pilot_halo_cache_pattern,
                    ),
                )
                timings["nature boundary preparation"] = nature_elapsed
                for resolution in resolutions:
                    _, nature_samples_elapsed = _run_point_stage(
                        log_path,
                        f"nature samples {resolution}",
                        lambda resolution=resolution: _append_nature_weights(
                            connection, resolution, nature.access_spacing_m
                        ),
                    )
                    timings[f"nature samples {resolution}"] = (
                        nature_samples_elapsed
                    )

            _, elapsed = _run_point_stage(
                log_path, "dwellings, premises and service weights", prepare_weights
            )
            timings["dwellings, premises and service weights"] = elapsed

            def write_outputs() -> None:
                crossed = {}
                for resolution, mode in (
                    (child_resolution, "foot"),
                    (parent_resolution, "car"),
                ):
                    crossed[resolution] = _candidate_edge_crossings(
                        connection, nodes_path, resolution, mode
                    )
                    _create_candidate_vertex_crossings(
                        connection, nodes_path, resolution
                    )
                temporary_outputs = {
                    resolution: working / outputs[resolution].name
                    for resolution in resolutions
                }
                temporary_dropped = {
                    resolution: working / dropped_outputs[resolution].name
                    for resolution in resolutions
                }
                counts[child_resolution] = _write_point_resolution(
                    connection,
                    resolution=child_resolution,
                    block_size=network.gridgraph.cell_block_size,
                    candidates=candidate_data.foot_ids,
                    candidate_xy=candidate_data.foot_xy,
                    candidate_tree=candidate_data.foot_tree,
                    crossed_cells=crossed[child_resolution],
                    output_path=temporary_outputs[child_resolution],
                    dropped_path=temporary_dropped[child_resolution],
                    nearest_node_max_distance_m=(
                        network.gridgraph.nearest_node_max_distance_200m_m
                    ),
                )
                counts[parent_resolution] = _write_point_resolution(
                    connection,
                    resolution=parent_resolution,
                    block_size=network.gridgraph.cell_block_size,
                    candidates=candidate_data.car_ids,
                    candidate_xy=candidate_data.car_xy,
                    candidate_tree=candidate_data.car_tree,
                    crossed_cells=crossed[parent_resolution],
                    output_path=temporary_outputs[parent_resolution],
                    dropped_path=temporary_dropped[parent_resolution],
                    nearest_node_max_distance_m=(
                        network.gridgraph.nearest_node_max_distance_1000m_m
                    ),
                    candidate_bike_node_ids=candidate_data.bike_for_car,
                    bike_node_ids=candidate_data.bike_ids,
                    bike_xy=candidate_data.bike_xy,
                    bike_tree=candidate_data.bike_tree,
                )
                if not core_only:
                    transit = _candidate_transit_points(
                        connection,
                        nodes_path,
                        parent_resolution,
                        temporary_outputs[parent_resolution],
                    )
                    merged_output = working / (
                        f"{temporary_outputs[parent_resolution].stem}_with_transit.parquet"
                    )
                    connection.register("_transit_point_rows", transit)
                    try:
                        connection.execute(f"""
                            COPY (
                                SELECT * FROM read_parquet(
                                    '{_sql_path(temporary_outputs[parent_resolution])}'
                                )
                                UNION ALL BY NAME
                                SELECT * FROM _transit_point_rows
                                ORDER BY cell_id
                            ) TO '{_sql_path(merged_output)}'
                            (FORMAT PARQUET, COMPRESSION ZSTD)
                        """)
                    finally:
                        connection.unregister("_transit_point_rows")
                    replace_with_retry(
                        merged_output, temporary_outputs[parent_resolution]
                    )
                else:
                    all_temporary = (
                        *temporary_outputs.values(), *temporary_dropped.values()
                    )
                    for path in all_temporary:
                        flagged = path.with_name(f"{path.stem}_core.parquet")
                        connection.execute(f"""
                            COPY (
                                SELECT *, TRUE AS core
                                FROM read_parquet('{_sql_path(path)}')
                            ) TO '{_sql_path(flagged)}'
                            (FORMAT PARQUET, COMPRESSION ZSTD)
                        """)
                        replace_with_retry(flagged, path)
                if point_fingerprint(fingerprint_inputs, logic) != fingerprint:
                    raise ValueError("point inputs changed during construction")
                for resolution in resolutions:
                    replace_with_retry(
                        temporary_outputs[resolution], outputs[resolution],
                    )
                    replace_with_retry(
                        temporary_dropped[resolution], dropped_outputs[resolution],
                    )

            _, elapsed = _run_point_stage(
                log_path, "point selection and writes", write_outputs
            )
            timings["point selection and writes"] = elapsed
        finally:
            connection.close()
    _, elapsed = _run_point_stage(
        log_path,
        "checkpoint",
        lambda: write_point_checkpoint(marker, fingerprint, all_outputs),
    )
    timings["checkpoint"] = elapsed
    _write_points_summary(
        summary_path,
        state=state,
        area=area,
        fingerprint=fingerprint,
        status="written",
        counts=counts,
        timings=timings,
    )
    return {
        "skipped": False,
        "outputs": outputs,
        "counts": counts,
        "fingerprint": fingerprint,
        "timings": timings,
        "summary": summary_path,
    }


def _nature_reachability(
    polygons: pa.Table, point_cells: np.ndarray, resolution: int, spacing_m: float
) -> dict[tuple[str, bool], tuple[int, int, float, float]]:
    """Summarise unreachable polygon areas in hectares (section 4.2)."""
    geometry = shapely.from_wkb(polygons["geom"].to_numpy())
    if np.any(shapely.is_missing(geometry)) or np.any(shapely.is_empty(geometry)):
        raise ValueError("nature polygons contain missing or empty geometry")
    samples, polygon_index = shapely.get_coordinates(
        shapely.segmentize(shapely.boundary(geometry), spacing_m),
        return_index=True,
    )
    cells = (
        np.floor(samples[:, 1] / resolution).astype(np.int64) * _CELL_ID_BASE
        + np.floor(samples[:, 0] / resolution).astype(np.int64)
    )
    reachable = np.zeros(len(geometry), dtype=np.bool_)
    np.logical_or.at(reachable, polygon_index, np.isin(cells, point_cells))
    classes = np.asarray(polygons["class"].to_pylist())
    inside = np.asarray(polygons["inside_core"].to_pylist(), dtype=np.bool_)
    areas = np.asarray(polygons["area_m2"].to_pylist(), dtype=np.float64) / 10000
    result = {}
    for name in sorted(set(classes)):
        for flag in (True, False):
            group = (classes == name) & (inside == flag)
            if not np.any(group):
                continue
            missing = areas[group & ~reachable]
            result[(str(name), flag)] = (
                int(group.sum()), len(missing), float(missing.sum()),
                float(missing.max()) if len(missing) else 0.0,
            )
    return result


@njit(cache=True)
def _dwelling_cell_gains(
    cell_ids: np.ndarray, selected_ids: np.ndarray, selected_xy: np.ndarray,
    candidate_cells: np.ndarray, candidate_ids: np.ndarray,
    candidate_xy: np.ndarray, weight_cells: np.ndarray, weight_xy: np.ndarray,
    weight_values: np.ndarray, resolution: int,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    gains = np.zeros(len(cell_ids))
    totals = np.zeros(len(cell_ids))
    different = np.zeros(len(cell_ids), dtype=np.bool_)
    for i in range(len(cell_ids)):
        cell = cell_ids[i]
        start = np.searchsorted(candidate_cells, cell)
        end = np.searchsorted(candidate_cells, cell, side="right")
        if start == end:
            raise ValueError("selected cell has no candidate nodes")
        cx = (cell % _CELL_ID_BASE + 0.5) * resolution
        cy = (cell // _CELL_ID_BASE + 0.5) * resolution
        best = start
        best_distance = np.inf
        selected_found = False
        for j in range(start, end):
            d = (candidate_xy[j, 0] - cx) ** 2 + (candidate_xy[j, 1] - cy) ** 2
            if d < best_distance or (
                d == best_distance and candidate_ids[j] < candidate_ids[best]
            ):
                best, best_distance = j, d
            if candidate_ids[j] == selected_ids[i]:
                selected_found = True
        if not selected_found:
            raise ValueError("selected node is not a candidate in its cell")
        different[i] = candidate_ids[best] != selected_ids[i]
        start_w = np.searchsorted(weight_cells, cell)
        end_w = np.searchsorted(weight_cells, cell, side="right")
        for j in range(start_w, end_w):
            w = weight_values[j]
            totals[i] += w
            dx = weight_xy[j, 0] - candidate_xy[best, 0]
            dy = weight_xy[j, 1] - candidate_xy[best, 1]
            sx = weight_xy[j, 0] - selected_xy[i, 0]
            sy = weight_xy[j, 1] - selected_xy[i, 1]
            gains[i] += w * (np.sqrt(dx * dx + dy * dy) - np.sqrt(sx * sx + sy * sy))
        if totals[i] <= 0:
            raise ValueError("selected dwelling cell has no dwelling weights")
        gains[i] /= totals[i]
    return gains, totals, different


def _dwelling_gain(
    points: pa.Table, dwellings: pa.Table, candidate_ids: np.ndarray,
    candidate_xy: np.ndarray, resolution: int,
) -> dict[bool, tuple[int, int, float, float, float]]:
    """Compare dwelling-weighted mean distances in metres (section 4.2)."""
    def array(table: pa.Table, name: str) -> np.ndarray:
        return table[name].to_numpy(zero_copy_only=False)

    cells = array(points, "cell_id")
    order = np.argsort(array(dwellings, "cell_id"), kind="stable")
    candidate_cells, ids, xy = _candidate_cell_groups(
        candidate_ids, candidate_xy, resolution
    )
    gains, totals, different = _dwelling_cell_gains(
        cells, array(points, "node_id"),
        np.column_stack((array(points, "x"), array(points, "y"))),
        candidate_cells, ids, xy, array(dwellings, "cell_id")[order],
        np.column_stack((array(dwellings, "x"), array(dwellings, "y")))[order],
        array(dwellings, "weight")[order], resolution,
    )
    if not np.allclose(totals, array(points, "total_weight"), rtol=0, atol=1e-8):
        raise ValueError("restaged dwelling totals do not match point weights")
    flags = array(points, "inside_core")
    result = {}
    for flag in (True, False):
        group = flags == flag
        if not np.any(group):
            continue
        changed = gains[group & different]
        result[flag] = (
            int(group.sum()), len(changed),
            float(np.median(changed)) if len(changed) else float("nan"),
            float(np.percentile(changed, 90)) if len(changed) else float("nan"),
            float(np.average(gains[group], weights=totals[group])),
        )
    return result


def run_report(state: int, area: str, *, root: Path = Path(".")) -> Path:
    """Write the polygon and dwelling comparison report (section 4.2)."""
    root = root.resolve()
    if Path(area).name != area or area in {"", ".", ".."}:
        raise ValueError(f"invalid network area: {area!r}")
    pilot = load_pilot_config(root / "config" / "pilot.yaml")
    network = load_network_config(root / "config" / "network.yaml")
    origins = load_origins_config(root / "config" / "origins.yaml")
    jobs = load_jobs_config(root / "config" / "jobs.yaml")
    services = load_services_config(root / "config" / "services.yaml")
    nature = load_nature_config(root / "config" / "nature.yaml")
    if state not in pilot.years or state not in network.states:
        raise ValueError(f"unsupported point state: {state}")
    manifest = load_manifest(root / "config" / "sources.yaml")
    members = _read_epci_members(
        _manifest_path(root, manifest, jobs.geography.epci_source),
        pilot.department, jobs.geography,
    )
    departments = sorted({commune[:2] for commune in members})
    vintage = origins.downscale.ff_vintage
    def paths(year: int) -> list[Path]:
        return [
            _rooted_path(
                root, origins.vintages[year].parquet_pattern.format(department=d)
            )
            for d in departments
        ]
    network_dir = root / pilot.paths["base"] / "network" / str(state) / area
    resolutions = tuple(services.resolutions_m)
    point_paths = {
        resolutions[0]: network_dir / network.gridgraph.points_200m_pattern,
        resolutions[1]: network_dir / network.gridgraph.points_1000m_pattern,
    }
    contours = _manifest_path(root, manifest, nature.contours_source)
    connection = duckdb.connect()
    try:
        connection.execute("SET temp_directory = ''")
        connection.execute("LOAD spatial")
        connection.execute("""
            CREATE TEMP TABLE report_department AS
            SELECT ST_Union_Agg(ST_Transform(ST_MakeValid(geom),
                'EPSG:4326', 'EPSG:3035', always_xy := true)) AS geom
            FROM ST_Read(?) WHERE departement = ?
        """, [str(contours), pilot.department])
        department = connection.execute(
            "SELECT geom IS NOT NULL AND NOT ST_IsEmpty(geom) FROM report_department"
        ).fetchone()
        if department is None or not department[0]:
            raise ValueError("pilot department geometry is missing")
        point_tables = {}
        for resolution, path in point_paths.items():
            connection.execute(f"""
                CREATE TEMP TABLE _point_cells_{resolution} AS
                SELECT cell_id FROM read_parquet(?)
                WHERE method = 'node_in_cell' AND weight_source = 'dwellings'
            """, [str(path)])
            point_tables[resolution] = connection.execute(f"""
                SELECT p.cell_id, p.node_id, p.x, p.y, p.total_weight,
                       ST_Contains(d.geom, ST_Point(
                           ((p.cell_id % {_CELL_ID_BASE}) + 0.5) * {resolution},
                           ((p.cell_id // {_CELL_ID_BASE}) + 0.5) * {resolution}
                       )) AS inside_core
                FROM read_parquet(?) p CROSS JOIN report_department d
                WHERE p.method = 'node_in_cell' AND p.weight_source = 'dwellings'
            """, [str(path)]).to_arrow_table()
        _stage_occupied_dwelling_locations(
            connection,
            paths(vintage),
            paths(network.gridgraph.dwelling_hybrid_vintage),
            origins,
            vintage,
            resolutions,
        )
        lines = [
            "<!-- gridgraph-report-start -->",
            "## Nature polygons without a reachable cell", "",
            f"Boundary samples every {network.gridgraph.nature_report_spacing_m:g} m; "
            "area is the full polygon area. Halo excludes Gironde polygons. "
            f"Both polygon states use the {state} {area} point files.", "",
            "| State | Resolution | Area | Class | Polygons | Unreachable | "
            "Unreachable area (ha) | Largest (ha) |",
            "|---:|---:|---|---|---:|---:|---:|---:|",
        ]
        for year in sorted(pilot.years):
            polygons = connection.execute("""
                SELECT class, COLUMNS('^inside_(core|gironde)$') AS inside_core,
                       area_m2, ST_AsWKB(geom) AS geom
                FROM read_parquet(?)
            """, [str(_rooted_path(root, nature.polygons_pattern.format(year=year)))]
            ).to_arrow_table()
            for resolution, path in point_paths.items():
                ids = connection.execute(
                    "SELECT cell_id FROM read_parquet(?)", [str(path)]
                ).fetchnumpy()["cell_id"]
                rows = _nature_reachability(
                    polygons, ids, resolution, network.gridgraph.nature_report_spacing_m
                )
                for (name, inside), (count, missing, total, maximum) in rows.items():
                    scope = "Gironde" if inside else "Halo"
                    lines.append(
                        f"| {year} | {resolution} m | {scope} | {name} | {count} | "
                        f"{missing} | {total:.1f} | {maximum:.1f} |"
                    )
        lines.extend([
            "", "## Dwelling-weighted 1-median versus centre-snapped node", "",
            "In-cell dwelling-weighted points only. Gironde membership uses the "
            "cell centre. Gain is centroid-snap distance minus 1-median distance; "
            "median and P90 cover different nodes, the mean is weighted by "
            "dwellings across all eligible cells.", "",
            "| Resolution | Area | Cells | Different nodes | Share | Median gain (m) | "
            "P90 gain (m) | Dwelling-weighted mean gain (m) |",
            "|---:|---|---:|---:|---:|---:|---:|---:|",
        ])
        for resolution, mode in zip(resolutions, ("foot", "car"), strict=True):
            from_ids, to_ids, highways, motorroad = _edge_arrays(
                connection, network_dir / "edges.parquet", mode,
                network.gridgraph.local_car_candidate_classes if mode == "car" else (),
            )
            if mode == "car":
                if highways is None or motorroad is None:
                    raise ValueError("car candidate edge columns are missing")
                ids = local_car_candidates(
                    from_ids, to_ids, highways, motorroad,
                    allowed_classes=network.gridgraph.local_car_candidate_classes,
                )
            else:
                ids = foot_candidates(from_ids, to_ids)
            _register_candidate_nodes(connection, mode, ids)
            xy = _candidate_coordinates(
                connection, network_dir / "nodes.parquet", mode, ids
            )
            dwellings = connection.execute(f"""
                SELECT c.cell_id, d.x, d.y, 1.0::DOUBLE AS weight
                FROM _point_dwelling_locations d
                JOIN _point_cells_{resolution} c ON c.cell_id =
                    floor(d.y / {resolution})::BIGINT * {_CELL_ID_BASE}
                    + floor(d.x / {resolution})::BIGINT
            """).to_arrow_table()
            rows = _dwelling_gain(
                point_tables[resolution], dwellings, ids, xy, resolution
            )
            for inside, (count, changed, median, p90, mean) in rows.items():
                scope = "Gironde" if inside else "Halo"
                median_text = f"{median:.1f}" if changed else "-"
                p90_text = f"{p90:.1f}" if changed else "-"
                lines.append(
                    f"| {resolution} m | {scope} | {count} | {changed} | "
                    f"{100 * changed / count:.1f}% | {median_text} | "
                    f"{p90_text} | {mean:.1f} |"
                )
        lines.extend(["", "<!-- gridgraph-report-end -->"])
    finally:
        connection.close()
    report_path = _rooted_path(root, network.gridgraph.points_report_path)
    content = (
        report_path.read_text(encoding="utf-8")
        if report_path.exists() else "# Points report\n"
    )
    start, end = "<!-- gridgraph-report-start -->", "<!-- gridgraph-report-end -->"
    if (start in content) != (end in content):
        raise ValueError("incomplete gridgraph report markers")
    if start in content:
        prefix, rest = content.split(start, 1)
        _, suffix = rest.split(end, 1)
        content = prefix + "\n".join(lines) + suffix
    else:
        content = content.rstrip() + "\n\n" + "\n".join(lines) + "\n"
    report_path.write_text(content, encoding="utf-8")
    return report_path


def run_car_edges(
    state: int, area: str, *, force: bool = False, root: Path = Path("."),
    core_only: bool = False,
) -> dict[str, object]:
    """Write checkpointed 1 km car-local grid costs in seconds/metres (8.3–8.4)."""
    root = root.resolve()
    if Path(area).name != area or area in {"", ".", ".."}:
        raise ValueError(f"invalid network area: {area!r}")
    pilot_config = root / "config" / "pilot.yaml"
    network_config = root / "config" / "network.yaml"
    pilot = load_pilot_config(pilot_config)
    network = load_network_config(network_config)
    if state not in pilot.years or state not in network.states:
        raise ValueError(f"unsupported network state: {state}")
    settings = network.gridgraph
    base = _rooted_path(root, pilot.paths["base"]) / "network" / str(state) / area
    interim = _rooted_path(root, pilot.paths["interim"]) / "network" / str(state) / area
    graph_path = base / "graph" / "car_local.npz"
    points_path = base / settings.points_1000m_pattern
    split_edges = base / "_split" / "edges.parquet"
    split_costs = base / "_split" / "edge_costs.parquet"
    source_edges = base / "edges.parquet"
    original_costs = base / "edge_costs.parquet"
    periods = {
        name: base / filename
        for name, filename in car_period_files(network, area).items()
    }
    outputs = (
        base / settings.car_grid_edges_pattern,
        base / settings.car_grid_splits_pattern,
        base / settings.car_grid_unreached_pattern,
    )
    marker = interim / settings.car_grid_checkpoint_pattern
    log_dir = _rooted_path(root, settings.car_grid_log_directory)
    run_date = date.today().isoformat()
    suffix = f"_{state}_{area}" if area.startswith("scenario=") else ""
    log_path = log_dir / f"{run_date}_grid_car_edges{suffix}.log"
    summary_path = log_dir / f"{run_date}_grid_car_edges{suffix}_summary.md"
    inputs = [
        pilot_config, network_config, graph_path, points_path, split_edges,
        split_costs, source_edges, original_costs, *periods.values(),
    ]
    code = [
        Path(__file__), Path(inspect.getfile(search)), Path(inspect.getfile(CSRGraph))
    ]
    timings: dict[str, float] = {}
    counts: tuple[int, int, int] | None = None
    status = "failed"
    warning = ""
    _append_point_stage_log(log_path, f"Started car-edges {state} {area} force={force}")
    try:
        started = time.perf_counter()
        check_graph_freshness(
            [graph_path], [points_path, split_edges, split_costs, source_edges]
        )
        signature = b"car-grid-edges:core" if core_only else b"car-grid-edges"
        fingerprint = point_fingerprint([*inputs, *code], signature)
        timings["preflight"] = time.perf_counter() - started
        _append_point_stage_log(log_path, f"preflight: {timings['preflight']:.3f} s")
        if not force and checkpoint_matches(marker, fingerprint, outputs):
            counts = tuple(pq.ParquetFile(path).metadata.num_rows for path in outputs)
            status = "skipped"
            _append_point_stage_log(log_path, "Checkpoint matched; skipped")
        else:
            started = time.perf_counter()
            graph = load_graph(graph_path)
            point_columns = ["cell_id", "node_id", "x", "y"]
            if core_only:
                point_columns.append("core")
            points = pq.read_table(points_path, columns=point_columns)
            points = points.filter(points.column("node_id").is_valid())
            timings["load graph and points"] = time.perf_counter() - started
            elapsed = timings["load graph and points"]
            _append_point_stage_log(log_path, f"load graph and points: {elapsed:.3f} s")
            started = time.perf_counter()
            with duckdb.connect() as connection:
                urban, attributes = load_car_grid_attributes(
                    connection, graph, split_edges, split_costs,
                    source_edges, original_costs, periods, points,
                    resolution_m=settings.car_grid_resolution_m,
                    stray_threshold=settings.car_grid_stray_threshold,
                    capacity_per_lane=settings.capacity_per_lane_vph,
                )
            timings["load edge attributes"] = time.perf_counter() - started
            elapsed = timings["load edge attributes"]
            _append_point_stage_log(log_path, f"load edge attributes: {elapsed:.3f} s")
            started = time.perf_counter()
            counts = write_car_grid_batches(
                graph, points, settings.car_grid_cutoff_s, urban, attributes, outputs,
                interim / settings.car_grid_parts_directory / fingerprint[:12],
                fingerprint, settings.cell_block_size, log_path, force=force,
                core_only=core_only,
            )
            timings["search and write"] = time.perf_counter() - started
            _append_point_stage_log(
                log_path, f"search and write: {timings['search and write']:.3f} s"
            )
            write_point_checkpoint(marker, fingerprint, outputs)
            status = "written"
    except Exception as exc:
        warning = f"{type(exc).__name__}: {exc}"
        _append_point_stage_log(log_path, f"ERROR: {warning}")
        raise
    finally:
        lines = [
            "# Car-local grid edges", "",
            f"- State / area: {state} / {area}",
            f"- Status: {status}",
            f"- Cutoff: {settings.car_grid_cutoff_s} s",
            "- Period costs use the free-flow path; scale factors are not applied.",
            f"- Counts (edges / splits / unreached): {counts}",
            f"- Warning: {warning or 'none'}",
            "", "## Inputs", "",
            *(f"- `{path}`" for path in inputs),
            "", "## Outputs", "",
            *(f"- `{path}`" for path in outputs),
            "", "## Stage timings (seconds)", "",
            *(f"- {name}: {seconds:.3f}" for name, seconds in timings.items()),
        ]
        summary_path.parent.mkdir(parents=True, exist_ok=True)
        summary_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {"status": status, "counts": counts, "summary": summary_path}


def run_bike_edges(
    state: int, area: str, *, force: bool = False, root: Path = Path("."),
    core_only: bool = False,
) -> dict[str, object]:
    """Write checkpointed 1 km bike-grid costs in seconds/metres/kJ (8.3)."""
    root = root.resolve()
    if Path(area).name != area or area in {"", ".", ".."}:
        raise ValueError(f"invalid network area: {area!r}")
    pilot = load_pilot_config(root / "config" / "pilot.yaml")
    network = load_network_config(root / "config" / "network.yaml")
    if state not in pilot.years or state not in network.states:
        raise ValueError(f"unsupported network state: {state}")
    settings = network.gridgraph
    base = _rooted_path(root, pilot.paths["base"]) / "network" / str(state) / area
    interim = _rooted_path(root, pilot.paths["interim"]) / "network" / str(state) / area
    graph_path = base / "graph" / "bike.npz"
    points_path = base / settings.points_1000m_pattern
    split_edges = base / "_split" / "edges.parquet"
    split_costs = base / "_split" / "edge_costs.parquet"
    outputs = (
        base / settings.bike_grid_edges_pattern,
        base / settings.bike_grid_unreached_pattern,
    )
    marker = interim / settings.bike_grid_checkpoint_pattern
    log_dir = _rooted_path(root, settings.car_grid_log_directory)
    run_date = date.today().isoformat()
    log_path = log_dir / f"{run_date}_grid_bike_edges.log"
    summary_path = log_dir / f"{run_date}_grid_bike_edges_summary.md"
    inputs = [
        root / "config" / "pilot.yaml", root / "config" / "network.yaml",
        graph_path, points_path, split_edges, split_costs,
    ]
    code = [
        Path(__file__), Path(inspect.getfile(search)),
        Path(inspect.getfile(CSRGraph)),
    ]
    timings: dict[str, float] = {}
    counts: tuple[int, int] | None = None
    status = "failed"
    warning = ""
    _append_point_stage_log(
        log_path, f"Started bike-edges {state} {area} force={force}"
    )
    try:
        started = time.perf_counter()
        check_graph_freshness(
            [graph_path], [points_path, split_edges, split_costs]
        )
        signature = b"bike-grid-edges:core" if core_only else b"bike-grid-edges"
        fingerprint = point_fingerprint([*inputs, *code], signature)
        timings["preflight"] = time.perf_counter() - started
        _append_point_stage_log(log_path, f"preflight: {timings['preflight']:.3f} s")
        if not force and checkpoint_matches(marker, fingerprint, outputs):
            counts = tuple(pq.ParquetFile(path).metadata.num_rows for path in outputs)
            status = "skipped"
            _append_point_stage_log(log_path, "Checkpoint matched; skipped")
        else:
            started = time.perf_counter()
            graph = load_graph(graph_path)
            point_columns = set(pq.read_schema(points_path).names)
            bike_coordinates = (
                ["bike_x", "bike_y"]
                if {"bike_x", "bike_y"}.issubset(point_columns)
                else ["x", "y"]
            )
            columns = ["cell_id", "bike_node_id", *bike_coordinates]
            if core_only:
                columns.append("core")
            points = pq.read_table(points_path, columns=columns)
            points = points.filter(points.column("bike_node_id").is_valid())
            timings["load graph and points"] = time.perf_counter() - started
            _append_point_stage_log(
                log_path,
                f"load graph and points: {timings['load graph and points']:.3f} s",
            )
            started = time.perf_counter()
            with duckdb.connect() as connection:
                attributes = load_bike_grid_attributes(
                    connection, graph, split_edges, split_costs,
                    resolution_m=settings.car_grid_resolution_m,
                    stray_threshold=settings.car_grid_stray_threshold,
                )
            timings["load edge attributes"] = time.perf_counter() - started
            _append_point_stage_log(
                log_path,
                f"load edge attributes: {timings['load edge attributes']:.3f} s",
            )
            started = time.perf_counter()
            counts = write_bike_grid_batches(
                graph, points, settings.bike_grid_cutoff_s, attributes, outputs,
                interim / settings.bike_grid_parts_directory / fingerprint[:12],
                fingerprint, settings.cell_block_size, log_path, force=force,
                core_only=core_only,
            )
            timings["search and write"] = time.perf_counter() - started
            _append_point_stage_log(
                log_path, f"search and write: {timings['search and write']:.3f} s"
            )
            write_point_checkpoint(marker, fingerprint, outputs)
            status = "written"
    except Exception as exc:
        warning = f"{type(exc).__name__}: {exc}"
        _append_point_stage_log(log_path, f"ERROR: {warning}")
        raise
    finally:
        lines = [
            "# Bike grid edges", "",
            f"- State / area: {state} / {area}",
            f"- Status: {status}",
            f"- Cutoff: {settings.bike_grid_cutoff_s} s",
            "- Search: exact heap Dijkstra by bike time.",
            f"- Counts (edges / unreached): {counts}",
            f"- Warning: {warning or 'none'}",
            "", "## Inputs", "",
            *(f"- `{path}`" for path in inputs),
            "", "## Outputs", "",
            *(f"- `{path}`" for path in outputs),
            "", "## Stage timings (seconds)", "",
            *(f"- {name}: {seconds:.3f}" for name, seconds in timings.items()),
        ]
        summary_path.parent.mkdir(parents=True, exist_ok=True)
        summary_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {"status": status, "counts": counts, "summary": summary_path}


def _car_edges_timing_summary(
    log_directory: Path, state: int, area: str
) -> tuple[Path, dict[str, float]]:
    """Read the latest successful car-edges stage timings for this network."""
    for path in sorted(
        log_directory.glob("*_grid_car_edges_summary.md"),
        key=lambda item: item.stat().st_mtime_ns,
        reverse=True,
    ):
        content = path.read_text(encoding="utf-8")
        if f"- State / area: {state} / {area}" not in content:
            continue
        if "- Status: failed" in content:
            raise ValueError(f"latest car-edges run failed: {path}")
        if "## Stage timings (seconds)" not in content:
            raise ValueError(f"car-edges summary has no stage timings: {path}")
        stage_section = content.split("## Stage timings (seconds)", 1)[1]
        timings: dict[str, float] = {}
        for line in stage_section.splitlines():
            if not line.startswith("- ") or ": " not in line:
                continue
            name, value = line[2:].rsplit(": ", 1)
            try:
                timings[name] = float(value.removesuffix(" s"))
            except ValueError:
                continue
        if not timings:
            raise ValueError(f"car-edges summary has no parseable timings: {path}")
        return path, timings
    raise FileNotFoundError(
        f"no car-edges timing summary for state={state}, area={area}"
    )


def _report_number(value: object, digits: int = 2) -> str:
    if value is None:
        return "n/a"
    return f"{float(value):,.{digits}f}"


def _report_percent(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.1%}"


def _bike_edges_timing_summary(
    log_directory: Path, state: int, area: str
) -> tuple[Path, dict[str, float]]:
    """Read the latest successful bike-edges stage timings."""
    for path in sorted(
        log_directory.glob("*_grid_bike_edges_summary.md"),
        key=lambda item: item.stat().st_mtime_ns,
        reverse=True,
    ):
        content = path.read_text(encoding="utf-8")
        if f"- State / area: {state} / {area}" not in content:
            continue
        if "- Status: failed" in content:
            raise ValueError(f"latest bike-edges run failed: {path}")
        if "## Stage timings (seconds)" not in content:
            raise ValueError(f"bike-edges summary has no stage timings: {path}")
        section = content.split("## Stage timings (seconds)", 1)[1]
        timings: dict[str, float] = {}
        for line in section.splitlines():
            if not line.startswith("- ") or ": " not in line:
                continue
            name, value = line[2:].rsplit(": ", 1)
            try:
                timings[name] = float(value.removesuffix(" s"))
            except ValueError:
                continue
        if not timings:
            raise ValueError(f"bike-edges summary has no parseable timings: {path}")
        return path, timings
    raise FileNotFoundError(
        f"no bike-edges timing summary for state={state}, area={area}"
    )


def run_bike_report(
    state: int, area: str, *, root: Path = Path(".")
) -> Path:
    """Write Gironde/halo bike-grid diagnostics and car comparisons (8.3)."""
    started = time.perf_counter()
    root = root.resolve()
    if Path(area).name != area or area in {"", ".", ".."}:
        raise ValueError(f"invalid network area: {area!r}")
    pilot = load_pilot_config(root / "config" / "pilot.yaml")
    network = load_network_config(root / "config" / "network.yaml")
    if state not in pilot.years or state not in network.states:
        raise ValueError(f"unsupported network state: {state}")
    settings = network.gridgraph
    base = _rooted_path(root, pilot.paths["base"]) / "network" / str(state) / area
    bike_edges = base / settings.bike_grid_edges_pattern
    bike_unreached = base / settings.bike_grid_unreached_pattern
    car_edges = base / settings.car_grid_edges_pattern
    points_path = base / settings.points_1000m_pattern
    boundary_path = _rooted_path(root, settings.car_grid_gironde_boundary_path)
    required = (bike_edges, bike_unreached, car_edges, points_path, boundary_path)
    missing = [path for path in required if not path.is_file()]
    if missing:
        raise FileNotFoundError(f"bike-report input is missing: {missing[0]}")
    required_columns = {
        "from_cell", "to_cell", "d_north", "d_east", "ring", "time_s",
        "distance_m", "straight_m", "shared_node", "energy_kj", "climb_m",
        "separated_length_m", "stray_share", "stray_flag",
    }
    missing_columns = required_columns - set(pq.read_schema(bike_edges).names)
    if missing_columns:
        raise ValueError(
            "grid bike edges predate G9c; rerun bike-edges --force "
            f"(missing {', '.join(sorted(missing_columns))})"
        )
    required_unreached = {"from_cell", "to_cell", "reason"}
    missing_unreached = required_unreached - set(
        pq.read_schema(bike_unreached).names
    )
    if missing_unreached:
        raise ValueError(
            "grid bike unreached file is missing columns: "
            f"{', '.join(sorted(missing_unreached))}"
        )
    required_car = {"from_cell", "to_cell", "time_ff_s", "distance_m", "shared_node"}
    missing_car = required_car - set(pq.read_schema(car_edges).names)
    if missing_car:
        raise ValueError(
            "grid car edges are missing comparison columns: "
            f"{', '.join(sorted(missing_car))}"
        )
    bike_summary_path, edge_timings = _bike_edges_timing_summary(
        root / settings.car_grid_log_directory, state, area
    )
    connection = duckdb.connect()
    try:
        connection.execute("LOAD spatial")
        connection.execute(f"""
            CREATE TEMP TABLE _gironde_boundary AS
            SELECT ST_Union_Agg(ST_GeomFromWKB(geometry_wkb)) AS geom
            FROM read_parquet('{_sql_path(boundary_path)}')
        """)
        boundary_count = connection.execute(
            "SELECT count(*) FROM _gironde_boundary WHERE geom IS NOT NULL"
        ).fetchone()[0]
        if boundary_count != 1:
            raise ValueError("Gironde boundary file has no usable geometry")
        connection.execute(f"""
            CREATE TEMP TABLE _bike_report_cells AS
            SELECT p.cell_id,
                   CASE WHEN ST_Covers(
                            b.geom,
                            ST_Point(
                                ((p.cell_id % {_CELL_ID_BASE}) + 0.5)
                                    * {settings.car_grid_resolution_m},
                                ((p.cell_id // {_CELL_ID_BASE}) + 0.5)
                                    * {settings.car_grid_resolution_m}
                            )
                        )
                        THEN 'Gironde' ELSE 'Halo' END AS scope
            FROM read_parquet('{_sql_path(points_path)}') p
            CROSS JOIN _gironde_boundary b
        """)
        connection.execute(f"""
            CREATE TEMP TABLE _bike_report_edges AS
            SELECT e.*, f.scope
            FROM read_parquet('{_sql_path(bike_edges)}') e
            JOIN _bike_report_cells f ON f.cell_id = e.from_cell
            JOIN _bike_report_cells t ON t.cell_id = e.to_cell
            WHERE f.scope = t.scope
        """)
        connection.execute(f"""
            CREATE TEMP TABLE _bike_report_unreached AS
            SELECT u.from_cell, u.to_cell, u.reason,
                   CASE
                     WHEN greatest(
                         abs((u.from_cell // {_CELL_ID_BASE})
                             - (u.to_cell // {_CELL_ID_BASE})),
                         abs((u.from_cell % {_CELL_ID_BASE})
                             - (u.to_cell % {_CELL_ID_BASE}))
                     ) = 1 THEN 'adjacent'
                     WHEN least(
                         abs((u.from_cell // {_CELL_ID_BASE})
                             - (u.to_cell // {_CELL_ID_BASE})),
                         abs((u.from_cell % {_CELL_ID_BASE})
                             - (u.to_cell % {_CELL_ID_BASE}))
                     ) = 1 THEN 'knight'
                     ELSE 'outer'
                   END AS ring,
                   f.scope
            FROM read_parquet('{_sql_path(bike_unreached)}') u
            JOIN _bike_report_cells f ON f.cell_id = u.from_cell
            JOIN _bike_report_cells t ON t.cell_id = u.to_cell
            WHERE f.scope = t.scope
        """)
        scope_counts = dict(connection.execute("""
            SELECT scope, count(*) FROM _bike_report_cells GROUP BY scope
        """).fetchall())
        edge_counts = {
            (scope, ring): (int(count), int(shared or 0))
            for scope, ring, count, shared in connection.execute("""
                SELECT scope, ring, count(*),
                       count(*) FILTER (WHERE shared_node)
                FROM _bike_report_edges
                GROUP BY scope, ring
            """).fetchall()
        }
        unreached_counts = {
            (scope, ring): int(count)
            for scope, ring, count in connection.execute("""
                SELECT scope, ring, count(*)
                FROM _bike_report_unreached
                GROUP BY scope, ring
            """).fetchall()
        }
        reason_counts = connection.execute("""
            SELECT scope, ring, reason, count(*)
            FROM _bike_report_unreached
            GROUP BY scope, ring, reason
            ORDER BY scope, ring, reason
        """).fetchall()
        detour_speed = connection.execute("""
            SELECT scope, ring,
                   quantile_cont(distance_m / NULLIF(straight_m, 0), 0.1),
                   quantile_cont(distance_m / NULLIF(straight_m, 0), 0.5),
                   quantile_cont(distance_m / NULLIF(straight_m, 0), 0.9),
                   quantile_cont(distance_m / NULLIF(time_s, 0), 0.1),
                   quantile_cont(distance_m / NULLIF(time_s, 0), 0.5),
                   quantile_cont(distance_m / NULLIF(time_s, 0), 0.9)
            FROM _bike_report_edges
            GROUP BY scope, ring
            ORDER BY scope, ring
        """).fetchall()
        stray_rows = connection.execute("""
            SELECT scope, ring, count(*),
                   quantile_cont(stray_share, 0.5),
                   quantile_cont(stray_share, 0.9),
                   quantile_cont(stray_share, 0.99),
                   count(*) FILTER (WHERE stray_flag) * 1.0 / count(*),
                   count(*) FILTER (WHERE stray_share > 0.7) * 1.0 / count(*),
                   count(*) FILTER (WHERE stray_share > 0.9) * 1.0 / count(*)
            FROM _bike_report_edges
            GROUP BY scope, ring
            ORDER BY scope, ring
        """).fetchall()
        stray_detour = connection.execute("""
            SELECT scope, ring, detour_class, count(*),
                   count(*) FILTER (WHERE stray_flag),
                   count(*) FILTER (WHERE stray_flag) * 1.0 / count(*)
            FROM (
                SELECT scope, ring, stray_flag,
                       CASE WHEN distance_m / NULLIF(straight_m, 0) < 1.5
                            THEN '<1.5'
                            WHEN distance_m / NULLIF(straight_m, 0) <= 2.0
                            THEN '1.5-2'
                            ELSE '>2'
                       END AS detour_class
                FROM _bike_report_edges
            )
            GROUP BY scope, ring, detour_class
            ORDER BY scope, ring, detour_class
        """).fetchall()
        bike_distributions = connection.execute("""
            SELECT scope, ring,
                   quantile_cont(climb_m * 1000 / NULLIF(distance_m, 0), 0.1),
                   quantile_cont(climb_m * 1000 / NULLIF(distance_m, 0), 0.5),
                   quantile_cont(climb_m * 1000 / NULLIF(distance_m, 0), 0.9),
                   quantile_cont(separated_length_m / NULLIF(distance_m, 0), 0.1),
                   quantile_cont(separated_length_m / NULLIF(distance_m, 0), 0.5),
                   quantile_cont(separated_length_m / NULLIF(distance_m, 0), 0.9),
                   quantile_cont(energy_kj * 1000 / NULLIF(distance_m, 0), 0.1),
                   quantile_cont(energy_kj * 1000 / NULLIF(distance_m, 0), 0.5),
                   quantile_cont(energy_kj * 1000 / NULLIF(distance_m, 0), 0.9)
            FROM _bike_report_edges
            GROUP BY scope, ring
            ORDER BY scope, ring
        """).fetchall()
        car_comparison = connection.execute(f"""
            SELECT b.scope, b.ring,
                   count(*) FILTER (WHERE c.time_ff_s > 0),
                   quantile_cont(b.time_s / NULLIF(c.time_ff_s, 0), 0.1),
                   quantile_cont(b.time_s / NULLIF(c.time_ff_s, 0), 0.5),
                   quantile_cont(b.time_s / NULLIF(c.time_ff_s, 0), 0.9)
            FROM _bike_report_edges b
            JOIN read_parquet('{_sql_path(car_edges)}') c
              USING (from_cell, to_cell)
            GROUP BY b.scope, b.ring
            ORDER BY b.scope, b.ring
        """).fetchall()
        distance_comparison = connection.execute(f"""
            SELECT b.scope, b.ring, count(*),
                   count(*) FILTER (
                       WHERE b.distance_m < c.distance_m
                             - {settings.bike_report_distance_tolerance_m}
                   ) * 1.0 / count(*),
                   count(*) FILTER (
                       WHERE b.distance_m > c.distance_m
                             + {settings.bike_report_distance_tolerance_m}
                   ) * 1.0 / count(*),
                   quantile_cont(b.distance_m / NULLIF(c.distance_m, 0), 0.5)
            FROM _bike_report_edges b
            JOIN read_parquet('{_sql_path(car_edges)}') c
              USING (from_cell, to_cell)
            WHERE NOT b.shared_node AND NOT c.shared_node
            GROUP BY b.scope, b.ring
            ORDER BY b.scope, b.ring
        """).fetchall()
    finally:
        connection.close()

    scopes = ("Gironde", "Halo")
    rings = ("adjacent", "knight", "outer")
    lines = [
        "# Bike grid pilot report",
        "",
        f"- State / area: {state} / {area}",
        f"- Generated: {date.today().isoformat()}",
        "- Gironde and halo pairs require both endpoint centres in their "
        "respective scope; cross-boundary pairs are excluded.",
        "- Reach shares use 8 possible neighbours per origin cell per ring "
        "(24 across all rings); missing target cells count as not reached.",
        "- Bike energy at the graph reference mass includes the separately "
        "stored step-energy component; the output parts permit mass rescaling.",
        "",
        "## Edges and reach",
        "",
        "| Scope | Ring | Origin cells | Possible pairs | Directed edges | "
        "Shared-node edges | Unreached pairs | Ring reach share | "
        "Share of 24 possible |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for scope in scopes:
        origins = int(scope_counts.get(scope, 0))
        for ring in rings:
            reached, shared = edge_counts.get((scope, ring), (0, 0))
            unreached = unreached_counts.get((scope, ring), 0)
            possible_in_ring = origins * 8
            possible_all_rings = origins * 24
            ring_share = reached / possible_in_ring if possible_in_ring else None
            total_share = (
                reached / possible_all_rings if possible_all_rings else None
            )
            lines.append(
                f"| {scope} | {ring} | {origins:,} | {possible_in_ring:,} | "
                f"{reached:,} | {shared:,} | {unreached:,} | "
                f"{_report_percent(ring_share)} | {_report_percent(total_share)} |"
            )
    lines.extend([
        "",
        "### Unreached pairs by reason",
        "",
        "| Scope | Ring | Reason | Pairs |",
        "|---|---|---|---:|",
        *(
            f"| {scope} | {ring} | {reason} | {count:,} |"
            for scope, ring, reason, count in reason_counts
        ),
        "",
        "## Detour and speed",
        "",
        "| Scope | Ring | Detour P10 | Median | P90 | Speed P10 (m/s) | "
        "Median | P90 |",
        "|---|---|---:|---:|---:|---:|---:|---:|",
        *(
            f"| {scope} | {ring} | {_report_number(detour_p10)} | "
            f"{_report_number(detour_median)} | {_report_number(detour_p90)} | "
            f"{_report_number(speed_p10)} | {_report_number(speed_median)} | "
            f"{_report_number(speed_p90)} |"
            for (
                scope, ring, detour_p10, detour_median, detour_p90,
                speed_p10, speed_median, speed_p90,
            ) in detour_speed
        ),
        "",
        "## Stray check",
        "",
        "| Scope | Ring | Median | P90 | P99 | Share flagged | "
        "Share >0.7 | Share >0.9 |",
        "|---|---|---:|---:|---:|---:|---:|---:|",
        *(
            f"| {scope} | {ring} | {_report_number(median)} | "
            f"{_report_number(p90)} | {_report_number(p99)} | "
            f"{_report_percent(flagged)} | {_report_percent(share_07)} | "
            f"{_report_percent(share_09)} |"
            for (
                scope, ring, _, median, p90, p99, flagged,
                share_07, share_09,
            ) in stray_rows
        ),
        "",
        "### Flagged share by detour class",
        "",
        "| Scope | Ring | Detour class | Edges | Flagged | Share flagged |",
        "|---|---|---|---:|---:|---:|",
        *(
            f"| {scope} | {ring} | {detour_class} | {count:,} | "
            f"{flagged:,} | {_report_percent(share)} |"
            for scope, ring, detour_class, count, flagged, share in stray_detour
        ),
        "",
        "## Climb, separated infrastructure and energy",
        "",
        "| Scope | Ring | Climb P10 (m/km) | Median | P90 | "
        "Separated length share P10 | Median | P90 | "
        "Energy P10 (kJ/km) | Median | P90 |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
        *(
            f"| {scope} | {ring} | {_report_number(climb_p10)} | "
            f"{_report_number(climb_median)} | {_report_number(climb_p90)} | "
            f"{_report_percent(separated_p10)} | "
            f"{_report_percent(separated_median)} | "
            f"{_report_percent(separated_p90)} | "
            f"{_report_number(energy_p10)} | {_report_number(energy_median)} | "
            f"{_report_number(energy_p90)} |"
            for (
                scope, ring, climb_p10, climb_median, climb_p90,
                separated_p10, separated_median, separated_p90,
                energy_p10, energy_median, energy_p90,
            ) in bike_distributions
        ),
        "",
        "## Bike against car on the same pairs",
        "",
        "| Scope | Ring | Pairs (car time >0) | Time ratio P10 | Median | P90 |",
        "|---|---|---:|---:|---:|---:|",
        *(
            f"| {scope} | {ring} | {count:,} | {_report_number(p10)} | "
            f"{_report_number(median)} | {_report_number(p90)} |"
            for scope, ring, count, p10, median, p90 in car_comparison
        ),
        "",
        "### Path distance comparison",
        "",
        "- Same directed pairs, excluding shared-node edges for both modes; "
        f"shorter/longer requires a difference greater than "
        f"{settings.bike_report_distance_tolerance_m:g} m. "
        "The median is bike distance / car distance; zero car distances "
        "are excluded from the ratio.",
        "",
        "| Scope | Ring | Pairs | Bike path shorter | Bike path longer | "
        "Median distance ratio |",
        "|---|---|---:|---:|---:|---:|",
        *(
            f"| {scope} | {ring} | {count:,} | {_report_percent(shorter)} | "
            f"{_report_percent(longer)} | {_report_number(median)} |"
            for scope, ring, count, shorter, longer, median in distance_comparison
        ),
    ])
    report_seconds = time.perf_counter() - started
    total_bike_edges_seconds = sum(edge_timings.values())
    lines.extend([
        "",
        "## Timings",
        "",
        f"- `bike-edges` summary: `{bike_summary_path}`",
        *(f"- `bike-edges` {name}: {seconds:.3f} s"
          for name, seconds in edge_timings.items()),
        f"- `bike-edges` total stage time: {total_bike_edges_seconds:.3f} s",
        f"- `bike-report` aggregation and rendering: {report_seconds:.3f} s",
        "",
    ])
    report_path = _rooted_path(root, settings.bike_grid_report_path)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text("\n".join(lines), encoding="utf-8")
    return report_path


def run_car_report(
    state: int, area: str, *, root: Path = Path(".")
) -> Path:
    """Write aggregate Gironde/halo car-grid diagnostics (sections 8.4 and 12)."""
    started = time.perf_counter()
    root = root.resolve()
    if Path(area).name != area or area in {"", ".", ".."}:
        raise ValueError(f"invalid network area: {area!r}")
    pilot = load_pilot_config(root / "config" / "pilot.yaml")
    network = load_network_config(root / "config" / "network.yaml")
    if state not in pilot.years or state not in network.states:
        raise ValueError(f"unsupported network state: {state}")
    settings = network.gridgraph
    base = _rooted_path(root, pilot.paths["base"]) / "network" / str(state) / area
    edge_path = base / settings.car_grid_edges_pattern
    split_path = base / settings.car_grid_splits_pattern
    unreached_path = base / settings.car_grid_unreached_pattern
    points_path = base / settings.points_1000m_pattern
    boundary_path = _rooted_path(root, settings.car_grid_gironde_boundary_path)
    required = (edge_path, split_path, unreached_path, points_path, boundary_path)
    missing = [path for path in required if not path.is_file()]
    if missing:
        raise FileNotFoundError(f"car-report input is missing: {missing[0]}")
    required_edge_columns = {
        "from_cell", "to_cell", "d_north", "d_east", "ring", "time_ff_s",
        "distance_m", "straight_m", "shared_node", "stray_share", "stray_flag",
        "capacity_group", "capacity_bottleneck_vph", "capacity_screenline_vph",
        "bottleneck_class",
    }
    missing_columns = required_edge_columns - set(pq.read_schema(edge_path).names)
    if missing_columns:
        raise ValueError(
            "grid car edges predate G9b2; rerun car-edges --force "
            f"(missing {', '.join(sorted(missing_columns))})"
        )
    edges_summary_path, edge_timings = _car_edges_timing_summary(
        root / settings.car_grid_log_directory, state, area
    )
    connection = duckdb.connect()
    try:
        connection.execute("LOAD spatial")
        connection.execute(f"""
            CREATE TEMP TABLE _gironde_boundary AS
            SELECT ST_Union_Agg(ST_GeomFromWKB(geometry_wkb)) AS geom
            FROM read_parquet('{_sql_path(boundary_path)}')
        """)
        boundary_count = connection.execute(
            "SELECT count(*) FROM _gironde_boundary WHERE geom IS NOT NULL"
        ).fetchone()[0]
        if boundary_count != 1:
            raise ValueError("Gironde boundary file has no usable geometry")
        connection.execute(f"""
            CREATE TEMP TABLE _car_report_cells AS
            SELECT p.cell_id,
                   CASE WHEN ST_Covers(
                            b.geom,
                            ST_Point(
                                ((p.cell_id % {_CELL_ID_BASE}) + 0.5)
                                    * {settings.car_grid_resolution_m},
                                ((p.cell_id // {_CELL_ID_BASE}) + 0.5)
                                    * {settings.car_grid_resolution_m}
                            )
                        )
                        THEN 'Gironde' ELSE 'Halo' END AS scope
            FROM read_parquet('{_sql_path(points_path)}') p
            CROSS JOIN _gironde_boundary b
        """)
        connection.execute(f"""
            CREATE TEMP TABLE _car_report_edges AS
            SELECT e.*,
                   CASE WHEN f.scope = t.scope THEN f.scope END AS scope
            FROM read_parquet('{_sql_path(edge_path)}') e
            JOIN _car_report_cells f ON f.cell_id = e.from_cell
            JOIN _car_report_cells t ON t.cell_id = e.to_cell
            WHERE f.scope = t.scope
        """)
        connection.execute(f"""
            CREATE TEMP TABLE _car_report_unreached AS
            SELECT u.from_cell, u.to_cell, u.reason,
                   CASE
                     WHEN greatest(
                         abs((u.from_cell // {_CELL_ID_BASE})
                             - (u.to_cell // {_CELL_ID_BASE})),
                         abs((u.from_cell % {_CELL_ID_BASE})
                             - (u.to_cell % {_CELL_ID_BASE}))
                     ) = 1 THEN 'adjacent'
                     WHEN least(
                         abs((u.from_cell // {_CELL_ID_BASE})
                             - (u.to_cell // {_CELL_ID_BASE})),
                         abs((u.from_cell % {_CELL_ID_BASE})
                             - (u.to_cell % {_CELL_ID_BASE}))
                     ) = 1 THEN 'knight'
                     ELSE 'outer'
                   END AS ring,
                   f.scope
            FROM read_parquet('{_sql_path(unreached_path)}') u
            JOIN _car_report_cells f ON f.cell_id = u.from_cell
            JOIN _car_report_cells t ON t.cell_id = u.to_cell
            WHERE f.scope = t.scope
        """)
        scope_counts = dict(connection.execute("""
            SELECT scope, count(*) FROM _car_report_cells GROUP BY scope
        """).fetchall())
        edge_counts = {
            (scope, ring): (int(count), int(shared or 0))
            for scope, ring, count, shared in connection.execute("""
                SELECT scope, ring, count(*),
                       count(*) FILTER (WHERE shared_node)
                FROM _car_report_edges
                GROUP BY scope, ring
            """).fetchall()
        }
        unreached_counts = {
            (scope, ring): int(count)
            for scope, ring, count in connection.execute("""
                SELECT scope, ring, count(*)
                FROM _car_report_unreached
                GROUP BY scope, ring
            """).fetchall()
        }
        reason_counts = connection.execute("""
            SELECT scope, ring, reason, count(*)
            FROM _car_report_unreached
            GROUP BY scope, ring, reason
            ORDER BY scope, ring, reason
        """).fetchall()
        detour_speed = connection.execute("""
            SELECT scope, ring,
                   quantile_cont(distance_m / NULLIF(straight_m, 0), 0.5),
                   quantile_cont(distance_m / NULLIF(straight_m, 0), 0.1),
                   quantile_cont(distance_m / NULLIF(straight_m, 0), 0.9),
                   quantile_cont(distance_m / NULLIF(time_ff_s, 0), 0.5),
                   quantile_cont(distance_m / NULLIF(time_ff_s, 0), 0.1),
                   quantile_cont(distance_m / NULLIF(time_ff_s, 0), 0.9)
            FROM _car_report_edges
            GROUP BY scope, ring
            ORDER BY scope, ring
        """).fetchall()
        stray_rows = connection.execute("""
            SELECT scope, ring, count(*),
                   quantile_cont(stray_share, 0.5),
                   quantile_cont(stray_share, 0.9),
                   quantile_cont(stray_share, 0.99),
                   count(*) FILTER (WHERE stray_share > 0.5) * 1.0 / count(*),
                   count(*) FILTER (WHERE stray_share > 0.7) * 1.0 / count(*),
                   count(*) FILTER (WHERE stray_share > 0.9) * 1.0 / count(*)
            FROM _car_report_edges
            GROUP BY scope, ring
            ORDER BY scope, ring
        """).fetchall()
        stray_detour = connection.execute("""
            SELECT scope, ring, detour_class, count(*),
                   count(*) FILTER (WHERE stray_flag),
                   count(*) FILTER (WHERE stray_flag) * 1.0 / count(*)
            FROM (
                SELECT scope, ring, stray_flag,
                       CASE WHEN distance_m / NULLIF(straight_m, 0) < 1.5
                            THEN '<1.5'
                            WHEN distance_m / NULLIF(straight_m, 0) <= 2.0
                            THEN '1.5-2'
                            ELSE '>2'
                       END AS detour_class
                FROM _car_report_edges
            )
            GROUP BY scope, ring, detour_class
            ORDER BY scope, ring, detour_class
        """).fetchall()
        period_union = " UNION ALL ".join(
            f"""
            SELECT scope, ring, '{period}' AS period,
                   {column} / NULLIF(time_ff_s, 0) AS ratio
            FROM _car_report_edges
            """
            for period, column in (
                (name, f"time_{name}_s")
                for name in car_period_files(network, area)
            )
        )
        period_rows = connection.execute(f"""
            SELECT scope, ring, period, count(*),
                   count(*) FILTER (WHERE ratio > 1.01) * 1.0 / count(*),
                   avg(ratio) FILTER (WHERE ratio > 1.01)
            FROM ({period_union})
            WHERE ratio IS NOT NULL
            GROUP BY scope, ring, period
            ORDER BY scope, ring, period
        """).fetchall()
        time_split_rows = connection.execute(f"""
            WITH totals AS (
                SELECT scope, ring, sum(time_ff_s) AS time_s
                FROM _car_report_edges
                GROUP BY scope, ring
            )
            SELECT e.scope, e.ring, s.kind, s.value, sum(s.time_s),
                   sum(s.time_s) / NULLIF(t.time_s, 0)
            FROM read_parquet('{_sql_path(split_path)}') s
            JOIN _car_report_edges e USING (from_cell, to_cell)
            JOIN totals t USING (scope, ring)
            WHERE s.kind IN ('road_class', 'urban_rural')
            GROUP BY e.scope, e.ring, s.kind, s.value, t.time_s
            ORDER BY e.scope, e.ring, s.kind, s.value
        """).fetchall()
        capacity_rows = connection.execute("""
            SELECT scope, ring, capacity_group,
                   count(capacity_bottleneck_vph),
                   quantile_cont(capacity_bottleneck_vph, 0.1),
                   quantile_cont(capacity_bottleneck_vph, 0.5),
                   quantile_cont(capacity_bottleneck_vph, 0.9)
            FROM _car_report_edges
            GROUP BY scope, ring, capacity_group
            ORDER BY scope, ring, capacity_group
        """).fetchall()
        capacity_ratio_rows = connection.execute("""
            SELECT scope, ring, count(*),
                   quantile_cont(capacity_screenline_vph
                       / NULLIF(capacity_bottleneck_vph, 0), 0.5),
                   quantile_cont(capacity_screenline_vph
                       / NULLIF(capacity_bottleneck_vph, 0), 0.9)
            FROM _car_report_edges
            WHERE (d_north = 0 OR d_east = 0)
              AND (d_north != 0 OR d_east != 0)
              AND capacity_screenline_vph IS NOT NULL
              AND capacity_bottleneck_vph IS NOT NULL
            GROUP BY scope, ring
            ORDER BY scope, ring
        """).fetchall()
        capacity_null_rows = connection.execute("""
            SELECT scope, ring, count(*) FILTER (
                WHERE capacity_bottleneck_vph IS NULL
            )
            FROM _car_report_edges
            GROUP BY scope, ring
            ORDER BY scope, ring
        """).fetchall()
    finally:
        connection.close()

    scopes = ("Gironde", "Halo")
    rings = ("adjacent", "knight", "outer")
    lines = [
        "# Car grid pilot report",
        "",
        f"- State / area: {state} / {area}",
        f"- Generated: {date.today().isoformat()}",
        "- Gironde and halo pairs require both endpoint centres in their "
        "respective scope; cross-boundary pairs are excluded.",
        "- Reach shares use 8 possible neighbours per origin cell per ring "
        "(24 across all rings); missing target cells count as not reached.",
        "- Capacity scale factors are placeholders and are not applied.",
        "",
        "## Edges and reach",
        "",
        "| Scope | Ring | Origin cells | Possible pairs | Directed edges | "
        "Shared-node edges | Unreached pairs | Ring reach share | "
        "Share of 24 possible |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for scope in scopes:
        origins = int(scope_counts.get(scope, 0))
        for ring in rings:
            reached, shared = edge_counts.get((scope, ring), (0, 0))
            unreached = unreached_counts.get((scope, ring), 0)
            possible_in_ring = origins * 8
            possible_all_rings = origins * 24
            ring_share = (
                reached / possible_in_ring if possible_in_ring else None
            )
            total_share = (
                reached / possible_all_rings if possible_all_rings else None
            )
            lines.append(
                f"| {scope} | {ring} | {origins:,} | "
                f"{possible_in_ring:,} | "
                f"{reached:,} | {shared:,} | {unreached:,} | "
                f"{_report_percent(ring_share)} | "
                f"{_report_percent(total_share)} |"
            )
    lines.extend([
        "",
        "### Unreached pairs by reason",
        "",
        "| Scope | Ring | Reason | Pairs |",
        "|---|---|---|---:|",
    ])
    lines.extend(
        f"| {scope} | {ring} | {reason} | {count:,} |"
        for scope, ring, reason, count in reason_counts
    )
    lines.extend([
        "",
        "## Detour and speed",
        "",
        "| Scope | Ring | Detour P10 | Median | P90 | Speed P10 (m/s) | "
        "Median | P90 |",
        "|---|---|---:|---:|---:|---:|---:|---:|",
    ])
    lines.extend(
        f"| {scope} | {ring} | {_report_number(detour_p10)} | "
        f"{_report_number(detour_median)} | {_report_number(detour_p90)} | "
        f"{_report_number(speed_p10)} | {_report_number(speed_median)} | "
        f"{_report_number(speed_p90)} |"
        for (
            scope, ring, detour_median, detour_p10, detour_p90,
            speed_median, speed_p10, speed_p90,
        ) in detour_speed
    )
    lines.extend([
        "",
        "## Stray check",
        "",
        "| Scope | Ring | Median | P90 | P99 | Share >0.5 | "
        "Share >0.7 | Share >0.9 |",
        "|---|---|---:|---:|---:|---:|---:|---:|",
    ])
    lines.extend(
        f"| {scope} | {ring} | {_report_number(median)} | "
        f"{_report_number(p90)} | {_report_number(p99)} | "
        f"{_report_percent(share_05)} | {_report_percent(share_07)} | "
        f"{_report_percent(share_09)} |"
        for (
            scope, ring, _count, median, p90, p99,
            share_05, share_07, share_09,
        ) in stray_rows
    )
    lines.extend([
        "",
        "### Flagged share by detour class",
        "",
        "| Scope | Ring | Detour class | Edges | Flagged | Share flagged |",
        "|---|---|---|---:|---:|---:|",
    ])
    lines.extend(
        f"| {scope} | {ring} | {detour_class} | {count:,} | "
        f"{flagged:,} | {_report_percent(share)} |"
        for scope, ring, detour_class, count, flagged, share in stray_detour
    )
    lines.extend([
        "",
        "## Peak periods",
        "",
        "| Scope | Ring | Period | Edges | Share >1.01 | "
        "Mean ratio when >1.01 |",
        "|---|---|---|---:|---:|---:|",
    ])
    lines.extend(
        f"| {scope} | {ring} | {period} | {count:,} | "
        f"{_report_percent(share)} | {_report_number(mean_ratio, 3)} |"
        for scope, ring, period, count, share, mean_ratio in period_rows
    )
    lines.extend([
        "",
        "## Time shares by road class and urban context",
        "",
        "| Scope | Ring | Split | Class / context | Time (s) | Share |",
        "|---|---|---|---|---:|---:|",
    ])
    lines.extend(
        f"| {scope} | {ring} | {kind} | {value} | {_report_number(seconds)} | "
        f"{_report_percent(share)} |"
        for scope, ring, kind, value, seconds, share in time_split_rows
    )
    lines.extend([
        "",
        "## Capacities",
        "",
        "| Scope | Ring | Capacity group | Edges with (a) | P10 (veh/h) | "
        "Median (veh/h) | P90 (veh/h) |",
        "|---|---|---|---:|---:|---:|---:|",
    ])
    lines.extend(
        f"| {scope} | {ring} | {group or '(null)'} | {count:,} | "
        f"{_report_number(p10)} | {_report_number(median)} | "
        f"{_report_number(p90)} |"
        for scope, ring, group, count, p10, median, p90 in capacity_rows
    )
    lines.extend([
        "",
        "### Screenline / bottleneck ratio on orthogonal edges",
        "",
        "| Scope | Ring | Edges | Median ratio | P90 ratio |",
        "|---|---|---:|---:|---:|",
    ])
    lines.extend(
        f"| {scope} | {ring} | {count:,} | {_report_number(median)} | "
        f"{_report_number(p90)} |"
        for scope, ring, count, median, p90 in capacity_ratio_rows
    )
    lines.extend([
        "",
        "### Null bottleneck capacity (a)",
        "",
        "| Scope | Ring | Edges with null (a) |",
        "|---|---|---:|",
    ])
    lines.extend(
        f"| {scope} | {ring} | {count:,} |"
        for scope, ring, count in capacity_null_rows
    )
    report_seconds = time.perf_counter() - started
    total_car_edges_seconds = sum(edge_timings.values())
    lines.extend([
        "",
        "## Timings",
        "",
        f"- `car-edges` summary: `{edges_summary_path}`",
        *(f"- `car-edges` {name}: {seconds:.3f} s"
          for name, seconds in edge_timings.items()),
        f"- `car-edges` total stage time: {total_car_edges_seconds:.3f} s",
        f"- `car-report` aggregation and rendering: {report_seconds:.3f} s",
        "",
    ])
    report_path = _rooted_path(root, settings.car_grid_report_path)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text("\n".join(lines), encoding="utf-8")
    return report_path


def main(argv: list[str] | None = None, *, root: Path | None = None) -> int:
    """Build section 4.2 point files or check their graph membership."""
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("check", help="check point nodes in rebuilt graphs")
    check.add_argument("--points-200m", type=Path, required=True)
    check.add_argument("--points-1000m", type=Path, required=True)
    check.add_argument("--graph-directory", type=Path, required=True)
    points = commands.add_parser("points", help="build representative point files")
    points.add_argument("--state", type=int, required=True)
    points.add_argument("--area", required=True)
    points.add_argument("--force", action="store_true")
    points.add_argument("--core-only", action="store_true")
    points.add_argument("--repo-root", type=Path)
    car_edges = commands.add_parser("car-edges", help="build car-local grid edges")
    car_edges.add_argument("--state", type=int, required=True)
    car_edges.add_argument("--area", required=True)
    car_edges.add_argument("--force", action="store_true")
    car_edges.add_argument("--core-only", action="store_true")
    car_report = commands.add_parser(
        "car-report", help="write aggregate car-grid pilot diagnostics"
    )
    car_report.add_argument("--state", type=int, required=True)
    car_report.add_argument("--area", required=True)
    bike_edges = commands.add_parser("bike-edges", help="build bike grid edges")
    bike_edges.add_argument("--state", type=int, required=True)
    bike_edges.add_argument("--area", required=True)
    bike_edges.add_argument("--force", action="store_true")
    bike_edges.add_argument("--core-only", action="store_true")
    bike_report = commands.add_parser(
        "bike-report", help="write aggregate bike-grid pilot diagnostics"
    )
    bike_report.add_argument("--state", type=int, required=True)
    bike_report.add_argument("--area", required=True)
    report = commands.add_parser("report", help="write point comparison tables")
    report.add_argument("--state", type=int, required=True)
    report.add_argument("--area", required=True)
    compare = commands.add_parser(
        "compare", help="compare grid variants with exact full-network searches"
    )
    compare.add_argument("--state", type=int, required=True)
    compare.add_argument("--area", required=True)
    compare.add_argument("--force", action="store_true")
    commands.add_parser(
        "compare-report", help="write grid/full-network comparison tables"
    )
    args = parser.parse_args(argv)
    if args.command == "compare":
        from mobgrid.layers.gridgraph_compare import run_compare

        result = run_compare(
            args.state, args.area, force=args.force, root=root or Path.cwd()
        )
        print(f"compare: {result['status']}; summary: {result['summary']}")
        return 0
    if args.command == "compare-report":
        from mobgrid.layers.gridgraph_compare import run_compare_report

        report_path = run_compare_report(root=root or Path.cwd())
        print(f"compare-report: {report_path}")
        return 0
    if args.command == "car-edges":
        result = run_car_edges(
            args.state, args.area, force=args.force, root=root or Path.cwd(),
            core_only=args.core_only,
        )
        print(f"car-edges: {result['status']}; summary: {result['summary']}")
        return 0
    if args.command == "car-report":
        report_path = run_car_report(
            args.state, args.area, root=root or Path.cwd()
        )
        print(f"car-report: {report_path}")
        return 0
    if args.command == "bike-edges":
        result = run_bike_edges(
            args.state, args.area, force=args.force, root=root or Path.cwd(),
            core_only=args.core_only,
        )
        print(f"bike-edges: {result['status']}; summary: {result['summary']}")
        return 0
    if args.command == "bike-report":
        report_path = run_bike_report(
            args.state, args.area, root=root or Path.cwd()
        )
        print(f"bike-report: {report_path}")
        return 0
    if args.command == "report":
        print(f"report: {run_report(args.state, args.area, root=root or Path.cwd())}")
        return 0
    if args.command == "points":
        result = run_points(
            args.state, args.area, force=args.force, root=root or Path.cwd(),
            core_only=args.core_only, repo_root=args.repo_root,
        )
        status = "skipped" if result["skipped"] else "written"
        for resolution, (count, outside, dropped) in sorted(
            result["counts"].items()
        ):
            print(
                f"{resolution} m: {count} points, "
                f"{outside} with in_cell=false, {dropped} dropped"
            )
        print(f"points: {status}; summary: {result.get('summary', 'checkpoint')}")
        return 0
    counts = check_point_graph_membership(
        args.points_200m, args.points_1000m, args.graph_directory
    )
    for mode, count in counts.items():
        print(f"{mode}: {count} unique point nodes present")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
