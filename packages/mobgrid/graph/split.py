"""Split graph edges at representative points from section 4.2."""

from __future__ import annotations

import math
import tempfile
from bisect import bisect_left
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import duckdb
import pyarrow as pa
from common.fileio import replace_with_retry
from shapely import from_wkb, to_wkb
from shapely.geometry import LineString
from shapely.ops import substring

from mobgrid.osm.config import Mode

_ADDITIVE_COST_FIELDS = (
    "length_m",
    "car_time_s",
    "walk_time_s",
    "walk_energy_kj",
    "bike_time_s",
    "bike_energy_kj",
    "bike_energy_per_kg_kj_per_kg",
    "bike_energy_drag_kj",
    "bike_pedalling_energy_kj",
    "separated_length_m",
)
_CONTROL_COUNTS = (
    "signal_count",
    "stop_count",
    "give_way_count",
    "crossing_count",
    "mini_roundabout_count",
)
_COST_COUNTS = ("bike_zero_speed_segments",)
_FRACTION_TOLERANCE = 1e-10


@dataclass(frozen=True)
class SplitGraphInputs:
    """Split edge inputs and node tables used by each graph mode."""

    edges_path: Path
    edge_costs_path: Path
    nodes_by_mode: dict[Mode, Path]


@dataclass(frozen=True)
class _Split:
    fraction: float
    node_id: int
    vertex_index: int | None


def _sql_path(path: str | Path) -> str:
    return str(Path(path).resolve()).replace("\\", "/").replace("'", "''")


def _sql_text(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _point_sources(
    connection: duckdb.DuckDBPyConnection,
    points_200m: str | Path | None,
    points_1000m: str | Path | None,
) -> list[str]:
    sources = []
    if points_200m is not None and _has_split_columns(
        connection,
        points_200m,
        (
            "split_edge_key",
            "split_reverse_edge_key",
            "split_fraction",
            "split_vertex_index",
            "node_id",
            "x",
            "y",
        ),
    ):
        sources.append(f"""
            SELECT 'foot' AS mode, split_edge_key AS edge_key,
                   split_reverse_edge_key AS reverse_edge_key,
                   split_fraction AS fraction,
                   split_vertex_index AS vertex_index,
                   node_id, x, y
            FROM read_parquet('{_sql_path(points_200m)}')
            WHERE split_edge_key IS NOT NULL
        """)
    if points_1000m is not None:
        car_columns = (
            "split_edge_key",
            "split_reverse_edge_key",
            "split_fraction",
            "split_vertex_index",
            "node_id",
            "x",
            "y",
        )
        available = _parquet_columns(connection, points_1000m)
        if ("bike_x" in available) != ("bike_y" in available):
            raise ValueError(f"{points_1000m}: incomplete bike point coordinates")
        bike_x = "bike_x" if "bike_x" in available else "x"
        bike_y = "bike_y" if "bike_y" in available else "y"
        bike_columns = (
            "bike_split_edge_key",
            "bike_split_reverse_edge_key",
            "bike_split_fraction",
            "bike_split_vertex_index",
            "bike_node_id",
            "x",
            "y",
        )
        if _has_split_columns(connection, points_1000m, car_columns):
            sources.append(f"""
                SELECT 'car' AS mode, split_edge_key AS edge_key,
                       split_reverse_edge_key AS reverse_edge_key,
                       split_fraction AS fraction,
                       split_vertex_index AS vertex_index,
                       node_id, x, y
                FROM read_parquet('{_sql_path(points_1000m)}')
                WHERE split_edge_key IS NOT NULL
            """)
        if _has_split_columns(connection, points_1000m, bike_columns):
            sources.append(f"""
                SELECT 'bike' AS mode, bike_split_edge_key AS edge_key,
                       bike_split_reverse_edge_key AS reverse_edge_key,
                       bike_split_fraction AS fraction,
                       bike_split_vertex_index AS vertex_index,
                       bike_node_id AS node_id, {bike_x} AS x, {bike_y} AS y
                FROM read_parquet('{_sql_path(points_1000m)}')
                WHERE bike_split_edge_key IS NOT NULL
            """)
    return sources


def _has_split_columns(
    connection: duckdb.DuckDBPyConnection,
    path: str | Path,
    required: tuple[str, ...],
) -> bool:
    available = _parquet_columns(connection, path)
    key_columns = {
        name for name in required if name.endswith("_edge_key")
    }
    present_keys = key_columns & available
    if not present_keys:
        return False
    missing = set(required) - available
    if missing:
        raise ValueError(f"{path}: split-point table is missing {sorted(missing)}")
    return True


def _parquet_columns(
    connection: duckdb.DuckDBPyConnection, path: str | Path
) -> set[str]:
    source = _sql_path(path)
    return {
        row[0]
        for row in connection.execute(
            f"DESCRIBE SELECT * FROM read_parquet('{source}')"
        ).fetchall()
    }


def _split_points(
    connection: duckdb.DuckDBPyConnection,
    points_200m: str | Path | None,
    points_1000m: str | Path | None,
) -> None:
    sources = _point_sources(connection, points_200m, points_1000m)
    if sources:
        source_sql = " UNION ALL ".join(sources)
        connection.execute(f"""
            CREATE OR REPLACE TEMP TABLE _graph_split_points AS
            {source_sql}
        """)
    else:
        connection.execute("""
            CREATE OR REPLACE TEMP TABLE _graph_split_points (
                mode VARCHAR, edge_key VARCHAR, reverse_edge_key VARCHAR,
                fraction DOUBLE, vertex_index INTEGER, node_id BIGINT,
                x DOUBLE, y DOUBLE
            )
        """)

    invalid = connection.execute("""
        SELECT count(*) FROM _graph_split_points
        WHERE edge_key IS NULL OR node_id IS NULL OR node_id >= 0
           OR fraction IS NULL OR NOT isfinite(fraction)
           OR (vertex_index IS NULL AND (fraction <= 0 OR fraction >= 1))
           OR (vertex_index IS NOT NULL AND (fraction < 0 OR fraction > 1))
           OR x IS NULL OR y IS NULL OR NOT isfinite(x) OR NOT isfinite(y)
           OR (vertex_index IS NOT NULL AND vertex_index < 0)
    """).fetchone()[0]
    if invalid:
        raise ValueError(f"{invalid} point split rows have invalid keys or values")
    duplicate_nodes = connection.execute("""
        SELECT count(*) FROM (
            SELECT mode, node_id
            FROM _graph_split_points
            GROUP BY mode, node_id
            HAVING count(*) > 1
        )
    """).fetchone()[0]
    if duplicate_nodes:
        raise ValueError(f"{duplicate_nodes} point split node keys are duplicated")
    connection.execute("""
        CREATE OR REPLACE TEMP TABLE _graph_split_events AS
        SELECT mode, edge_key, reverse_edge_key, fraction, vertex_index,
               node_id, x, y, FALSE AS is_reverse
        FROM _graph_split_points
        UNION ALL
        SELECT mode, reverse_edge_key AS edge_key, edge_key AS reverse_edge_key,
               1 - fraction AS fraction, vertex_index, node_id, x, y,
               TRUE AS is_reverse
        FROM _graph_split_points
        WHERE reverse_edge_key IS NOT NULL
    """)


def _count_kind(tags: dict[str, str]) -> str | None:
    highway = (tags.get("highway") or "").lower()
    crossing = (tags.get("crossing") or "").lower()
    if highway == "crossing" and crossing == "traffic_signals":
        return "signal_count"
    if highway == "traffic_signals":
        return "signal_count"
    return {
        "stop": "stop_count",
        "give_way": "give_way_count",
        "crossing": "crossing_count",
        "mini_roundabout": "mini_roundabout_count",
    }.get(highway)


def _has_direction(tags: dict[str, str], is_forward: bool | None) -> bool:
    if is_forward is None:
        return True
    kind = _count_kind(tags)
    direction = (
        tags.get("traffic_signals:direction")
        if kind == "signal_count"
        else None
    ) or tags.get("direction")
    direction = (direction or "").strip().lower()
    return direction not in ("forward", "backward") or (
        direction == "forward" and is_forward
    ) or (direction == "backward" and not is_forward)


def _elevation_at(
    distances: list[float],
    elevations: list[float | None],
    distance: float,
    vertex_index: int | None,
) -> float | None:
    if vertex_index is not None:
        return elevations[vertex_index]
    right = min(bisect_left(distances, distance), len(distances) - 1)
    if math.isclose(distances[right], distance, abs_tol=_FRACTION_TOLERANCE):
        return elevations[right]
    left = max(0, right - 1)
    first, second = elevations[left], elevations[right]
    if first is None or second is None or distances[right] == distances[left]:
        return None
    ratio = (distance - distances[left]) / (distances[right] - distances[left])
    return first + ratio * (second - first)


def _part_profiles(
    edge: dict[str, Any],
    splits: list[_Split],
    distances: list[float],
    geometry_length: float,
) -> tuple[list[list[int]], list[list[float | None]], list[float], list[float]]:
    source_nodes = list(edge["node_ids"])
    source_elevations = edge.get("node_elevations_m")
    if source_elevations is None:
        source_elevations_list: list[float | None] = [None] * len(source_nodes)
    else:
        source_elevations_list = list(source_elevations)
        if len(source_elevations_list) != len(source_nodes):
            raise ValueError(f"{edge['edge_key']}: node and elevation lists differ")
    if len(source_nodes) != len(distances):
        raise ValueError(f"{edge['edge_key']}: geometry and node lists differ")

    boundaries: list[tuple[float, int, float | None, int | None]] = [
        (0.0, int(edge["from_node_id"]), source_elevations_list[0], 0)
    ]
    for split in splits:
        distance = split.fraction * geometry_length
        vertex_index = split.vertex_index
        if vertex_index is not None:
            if vertex_index >= len(source_nodes):
                raise ValueError(
                    f"{edge['edge_key']}: split vertex index is out of range"
                )
            distance = distances[vertex_index]
        elevation = _elevation_at(
            distances, source_elevations_list, distance, vertex_index
        )
        boundaries.append((distance, split.node_id, elevation, vertex_index))
    boundaries.append((
        geometry_length,
        int(edge["to_node_id"]),
        source_elevations_list[-1],
        len(source_nodes) - 1,
    ))
    boundaries.sort(key=lambda boundary: boundary[0])

    node_parts: list[list[int]] = []
    elevation_parts: list[list[float | None]] = []
    climb_parts: list[float] = []
    descent_parts: list[float] = []
    for start, end in zip(boundaries, boundaries[1:]):
        start_distance, start_id, start_elevation, _ = start
        end_distance, end_id, end_elevation, _ = end
        if end_distance < start_distance:
            raise ValueError(f"{edge['edge_key']}: split positions are not ordered")
        internal = [
            index
            for index, distance in enumerate(distances)
            if distance > start_distance + _FRACTION_TOLERANCE
            and distance < end_distance - _FRACTION_TOLERANCE
        ]
        part_nodes = [start_id, *(source_nodes[index] for index in internal), end_id]
        part_elevations = [
            start_elevation,
            *(source_elevations_list[index] for index in internal),
            end_elevation,
        ]
        node_parts.append(part_nodes)
        elevation_parts.append(part_elevations)
        deltas = [
            float(right) - float(left)
            for left, right in zip(part_elevations, part_elevations[1:])
            if left is not None and right is not None
        ]
        climb_parts.append(sum(max(delta, 0.0) for delta in deltas))
        descent_parts.append(sum(max(-delta, 0.0) for delta in deltas))
    return node_parts, elevation_parts, climb_parts, descent_parts


def _count_part_allocations(
    edge: dict[str, Any],
    splits: list[_Split],
    distances: list[float],
    geometry_length: float,
    node_tags: dict[int, dict[str, str]],
    count: int | None,
    field: str,
) -> list[int | None]:
    allocation = [0] * (len(splits) + 1)
    if count is None:
        return [None] * len(allocation)
    if count <= 0:
        return allocation
    fallback = _fallback_part(splits)
    if field not in _CONTROL_COUNTS:
        allocation[fallback] = count
        return allocation

    is_forward_value = edge.get("is_forward")
    is_forward = bool(is_forward_value) if is_forward_value is not None else None
    candidates = []
    for index, node_id in enumerate(edge["node_ids"]):
        if index == 0:
            continue
        tags = node_tags.get(int(node_id), {})
        if _count_kind(tags) == field and _has_direction(tags, is_forward):
            candidates.append(index)
    located = min(count, len(candidates))
    cut_fractions = [split.fraction for split in splits]
    for index in candidates[:located]:
        fraction = distances[index] / geometry_length
        allocation[bisect_left(cut_fractions, fraction - _FRACTION_TOLERANCE)] += 1
    remainder = count - located
    allocation[fallback] += remainder
    return allocation


def _fallback_part(splits: list[_Split]) -> int:
    """First nonzero part after the first cut, for unlocated counts."""
    fractions = [0.0, *(split.fraction for split in splits), 1.0]
    internal_part = next(
        (
            index
            for index in range(1, len(fractions) - 1)
            if fractions[index + 1] > fractions[index]
        ),
        None,
    )
    if internal_part is not None:
        return internal_part
    return next(
        index for index in range(len(fractions) - 1)
        if fractions[index + 1] > fractions[index]
    )


def _split_rows(
    edge_rows: list[dict[str, Any]],
    cost_rows: list[dict[str, Any]],
    events: list[dict[str, Any]],
    node_tags: dict[int, dict[str, str]],
    edge_schema: pa.Schema,
    cost_schema: pa.Schema,
) -> tuple[pa.Table, pa.Table]:
    edges_by_key = {str(row["edge_key"]): row for row in edge_rows}
    costs_by_key = {str(row["edge_key"]): row for row in cost_rows}
    events_by_key: dict[str, list[dict[str, Any]]] = {}
    for event in events:
        key = str(event["edge_key"])
        if key not in edges_by_key or key not in costs_by_key:
            raise ValueError(f"split edge {key!r} has no matching edge and cost row")
        edge = edges_by_key[key]
        if edge["mode"] != event["mode"]:
            raise ValueError(f"split edge {key!r} has an incorrect mode")
        reverse_key = event["reverse_edge_key"]
        if reverse_key is not None:
            reverse = edges_by_key.get(str(reverse_key))
            if (
                reverse is None
                or reverse["mode"] != event["mode"]
                or edge["from_node_id"] != reverse["to_node_id"]
                or edge["to_node_id"] != reverse["from_node_id"]
            ):
                raise ValueError(f"split edge {key!r} has no matching reverse edge")
        events_by_key.setdefault(key, []).append(event)

    split_edges: list[dict[str, Any]] = []
    split_costs: list[dict[str, Any]] = []
    for key, edge in edges_by_key.items():
        edge_splits = events_by_key.get(key)
        if not edge_splits:
            continue
        geometry = from_wkb(bytes(edge["geometry_wkb"]))
        if not isinstance(geometry, LineString) or geometry.length <= 0:
            raise ValueError(
                f"{key}: split edge geometry must be a non-empty LineString"
            )
        coordinates = list(geometry.coords)
        segment_lengths = [
            math.hypot(
                float(second[0]) - float(first[0]),
                float(second[1]) - float(first[1]),
            )
            for first, second in zip(coordinates, coordinates[1:])
        ]
        distances = [0.0]
        for segment_length in segment_lengths:
            distances.append(distances[-1] + segment_length)
        if len(distances) != len(edge["node_ids"]):
            raise ValueError(f"{key}: geometry and node sequence lengths differ")
        # Vertex and projected cuts must use the same geometry-length scale.
        geometry_length = geometry.length
        distances = [
            distance / distances[-1] * geometry_length for distance in distances
        ]

        edge_splits.sort(
            key=lambda event: (
                float(event["fraction"]),
                -int(event["node_id"])
                if event["reverse_edge_key"] is not None
                and key > str(event["reverse_edge_key"])
                else int(event["node_id"]),
            )
        )
        resolved_splits = []
        for event in edge_splits:
            vertex_index = event["vertex_index"]
            if vertex_index is not None:
                vertex_index = int(vertex_index)
                if event["is_reverse"]:
                    vertex_index = len(edge["node_ids"]) - 1 - vertex_index
            resolved_splits.append(
                _Split(
                    fraction=float(event["fraction"]),
                    node_id=int(event["node_id"]),
                    vertex_index=vertex_index,
                )
            )
        if len({split.node_id for split in resolved_splits}) != len(resolved_splits):
            raise ValueError(f"{key}: split node IDs are duplicated")

        node_parts, elevation_parts, climb_parts, descent_parts = _part_profiles(
            edge, resolved_splits, distances, geometry.length
        )
        fractions = [0.0, *(split.fraction for split in resolved_splits), 1.0]
        distances_at_cuts = [
            0.0,
            *(
                distances[split.vertex_index]
                if split.vertex_index is not None
                else split.fraction * geometry.length
                for split in resolved_splits
            ),
            geometry.length,
        ]
        if any(
            right < left
            for left, right in zip(distances_at_cuts, distances_at_cuts[1:])
        ):
            raise ValueError(f"{key}: split positions are unordered")
        costs = costs_by_key[key]
        count_allocations = {
            field: _count_part_allocations(
                edge,
                resolved_splits,
                distances,
                geometry.length,
                node_tags,
                (
                    int(edge[field])
                    if edge.get(field) is not None
                    else None
                ),
                field,
            )
            for field in _CONTROL_COUNTS
        }
        cost_count_allocations = {
            field: [
                0 if costs.get(field) is not None else None
                for _ in node_parts
            ]
            for field in _COST_COUNTS
        }
        for field in _COST_COUNTS:
            if costs.get(field) is not None:
                cost_count_allocations[field][_fallback_part(resolved_splits)] = int(
                    costs[field]
                )

        edge_climb_parts = _preserve_total(climb_parts, edge.get("climb_m"))
        edge_descent_parts = _preserve_total(descent_parts, edge.get("descent_m"))
        cost_climb_parts = _preserve_total(climb_parts, costs.get("climb_m"))
        for part_index, (start_fraction, end_fraction) in enumerate(
            zip(fractions, fractions[1:])
        ):
            part_edge = dict(edge)
            part_cost = dict(costs)
            part_edge["edge_key"] = f"{key}#{part_index + 1}"
            part_cost["edge_key"] = part_edge["edge_key"]
            part_edge["from_node_id"] = node_parts[part_index][0]
            part_edge["to_node_id"] = node_parts[part_index][-1]
            part_edge["node_ids"] = node_parts[part_index]
            if "node_elevations_m" in part_edge:
                part_edge["node_elevations_m"] = elevation_parts[part_index]
            part_length = (
                distances_at_cuts[part_index + 1] - distances_at_cuts[part_index]
            )
            if part_length == 0:
                if end_fraction != start_fraction:
                    raise ValueError(
                        f"{key}: coincident positions have unequal fractions"
                    )
                point = geometry.interpolate(distances_at_cuts[part_index])
                part_geometry = LineString([point.coords[0], point.coords[0]])
            else:
                part_geometry = substring(
                    geometry, distances_at_cuts[part_index],
                    distances_at_cuts[part_index + 1],
                )
            part_edge["geometry_wkb"] = to_wkb(part_geometry)
            for field in _ADDITIVE_COST_FIELDS:
                if field in part_edge and part_edge[field] is not None:
                    part_edge[field] *= end_fraction - start_fraction
                if field in part_cost and part_cost[field] is not None:
                    part_cost[field] *= end_fraction - start_fraction
            if "climb_m" in part_edge:
                part_edge["climb_m"] = edge_climb_parts[part_index]
            if "descent_m" in part_edge:
                part_edge["descent_m"] = edge_descent_parts[part_index]
            if "mean_grade" in part_edge:
                start_elevation = elevation_parts[part_index][0]
                end_elevation = elevation_parts[part_index][-1]
                part_edge["mean_grade"] = (
                    (end_elevation - start_elevation)
                    / (
                        distances_at_cuts[part_index + 1]
                        - distances_at_cuts[part_index]
                    )
                    if (
                        edge.get("mean_grade") is not None
                        and part_length > 0
                        and start_elevation is not None
                        and end_elevation is not None
                    )
                    else None
                )
            if "climb_m" in part_cost:
                part_cost["climb_m"] = cost_climb_parts[part_index]
            for field, allocation in count_allocations.items():
                if field in part_edge:
                    part_edge[field] = allocation[part_index]
            for field, allocation in cost_count_allocations.items():
                if field in part_cost:
                    part_cost[field] = allocation[part_index]
            split_edges.append(part_edge)
            split_costs.append(part_cost)
            if part_length == 0 and not edge_splits[0]["reverse_edge_key"]:
                reverse_edge = dict(part_edge)
                reverse_cost = dict(part_cost)
                reverse_key = f"{part_edge['edge_key']}~reverse"
                reverse_edge["edge_key"] = reverse_key
                reverse_cost["edge_key"] = reverse_key
                reverse_edge["from_node_id"] = part_edge["to_node_id"]
                reverse_edge["to_node_id"] = part_edge["from_node_id"]
                reverse_edge["node_ids"] = list(reversed(part_edge["node_ids"]))
                if "node_elevations_m" in reverse_edge:
                    reverse_edge["node_elevations_m"] = list(
                        reversed(part_edge["node_elevations_m"])
                    )
                split_edges.append(reverse_edge)
                split_costs.append(reverse_cost)

    return (
        pa.Table.from_pylist(split_edges, schema=edge_schema),
        pa.Table.from_pylist(split_costs, schema=cost_schema),
    )


def _preserve_total(values: list[float], original: float | None) -> list[float | None]:
    if original is None:
        return [None] * len(values)
    result: list[float | None] = list(values)
    result[-1] = (
        float(result[-1])
        + float(original)
        - sum(float(value) for value in result)
    )
    return result


def _write_copy(
    connection: duckdb.DuckDBPyConnection,
    query: str,
    path: Path,
) -> None:
    connection.execute(
        f"COPY ({query}) TO '{_sql_path(path)}' (FORMAT PARQUET)"
    )


def split_graph_inputs(
    connection: duckdb.DuckDBPyConnection,
    edges_path: str | Path,
    edge_costs_path: str | Path,
    nodes_path: str | Path,
    *,
    points_200m: str | Path | None,
    points_1000m: str | Path | None,
) -> SplitGraphInputs:
    """Write split edge, cost and mode-specific node Parquet files."""
    edges_source = _sql_path(edges_path)
    costs_source = _sql_path(edge_costs_path)
    nodes_source = _sql_path(nodes_path)
    output_directory = Path(edges_path).parent / "_split"
    output_directory.mkdir(parents=True, exist_ok=True)
    _split_points(connection, points_200m, points_1000m)
    event_table = connection.execute("""
        SELECT mode, edge_key, reverse_edge_key, fraction, vertex_index,
               node_id, x, y, is_reverse
        FROM _graph_split_events
        ORDER BY mode, edge_key, fraction, node_id
    """).to_arrow_table()
    events = event_table.to_pylist()
    affected = connection.execute(f"""
        SELECT e.*
        FROM read_parquet('{edges_source}') e
        JOIN (SELECT DISTINCT mode, edge_key FROM _graph_split_events) s
          ON e.mode = s.mode AND e.edge_key = s.edge_key
    """).to_arrow_table()
    costs = connection.execute(f"""
        SELECT c.*
        FROM read_parquet('{costs_source}') c
        JOIN (SELECT DISTINCT edge_key FROM _graph_split_events) s USING (edge_key)
    """).to_arrow_table()

    if events and "node_ids" not in affected.column_names:
        raise ValueError("split edges must have node_ids")
    node_ids = sorted(
        {
            int(node_id)
            for row in affected.column("node_ids").to_pylist()
            for node_id in (row or [])
        }
        if events
        else set()
    )
    connection.register(
        "_graph_split_affected_node_ids",
        pa.table({"node_id": pa.array(node_ids, type=pa.int64())}),
    )
    node_tags = {
        int(row["node_id"]): dict(row["tags"] or {})
        for row in connection.execute(f"""
            SELECT n.node_id, n.tags
            FROM read_parquet('{nodes_source}') n
            JOIN _graph_split_affected_node_ids a USING (node_id)
        """).to_arrow_table().to_pylist()
    }
    connection.unregister("_graph_split_affected_node_ids")
    split_edges, split_costs = _split_rows(
        affected.to_pylist(),
        costs.to_pylist(),
        events,
        node_tags,
        affected.schema,
        costs.schema,
    )
    edge_columns = {
        row[0] for row in connection.execute(
            f"DESCRIBE SELECT * FROM read_parquet('{edges_source}')"
        ).fetchall()
    }
    if "node_elevations_m" in split_edges.column_names:
        split_edges = split_edges.drop(["node_elevations_m"])
    edge_projection = (
        "e.* EXCLUDE (node_elevations_m)"
        if "node_elevations_m" in edge_columns else "e.*"
    )

    edge_name, cost_name = "_graph_split_edges", "_graph_split_costs"
    connection.register(edge_name, split_edges)
    connection.register(cost_name, split_costs)
    output_edges = output_directory / "edges.parquet"
    output_costs = output_directory / "edge_costs.parquet"
    nodes_by_mode = {
        mode: output_directory / f"nodes_{mode}.parquet"
        for mode in ("car", "bike", "foot")
    }
    try:
        with tempfile.TemporaryDirectory(
            prefix=".split-", dir=output_directory
        ) as temporary_directory:
            temporary = Path(temporary_directory)
            temporary_edges = temporary / "edges.parquet"
            temporary_costs = temporary / "edge_costs.parquet"
            _write_copy(
                connection,
                f"""
                    SELECT {edge_projection}
                    FROM read_parquet('{edges_source}') e
                    WHERE NOT EXISTS (
                        SELECT 1 FROM _graph_split_events s
                        WHERE s.mode = e.mode AND s.edge_key = e.edge_key
                    )
                    UNION ALL BY NAME SELECT * FROM {edge_name}
                """,
                temporary_edges,
            )
            _write_copy(
                connection,
                f"""
                    SELECT c.* FROM read_parquet('{costs_source}') c
                    WHERE NOT EXISTS (
                        SELECT 1 FROM _graph_split_events s
                        WHERE s.edge_key = c.edge_key
                    )
                    UNION ALL BY NAME SELECT * FROM {cost_name}
                """,
                temporary_costs,
            )
            temporary_nodes = {}
            for mode, destination in nodes_by_mode.items():
                temporary_node_path = temporary / destination.name
                _write_copy(
                    connection,
                    f"""
                        SELECT DISTINCT p.node_id, p.x, p.y,
                               map()::MAP(VARCHAR, VARCHAR) AS tags,
                               TRUE AS graph_node
                        FROM _graph_split_points p
                        WHERE p.mode = {_sql_text(mode)}
                    """,
                    temporary_node_path,
                )
                temporary_nodes[mode] = temporary_node_path
            replace_with_retry(temporary_edges, output_edges)
            replace_with_retry(temporary_costs, output_costs)
            for mode, destination in nodes_by_mode.items():
                replace_with_retry(temporary_nodes[mode], destination)
    finally:
        connection.unregister(edge_name)
        connection.unregister(cost_name)
    return SplitGraphInputs(output_edges, output_costs, nodes_by_mode)
