from pathlib import Path

import duckdb
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from mobgrid.graph.build import build_graphs
from mobgrid.graph.csr import load_graph, validate_edge_cost_join
from mobgrid.graph.split import _split_rows, split_graph_inputs
from mobgrid.layers.gridgraph import check_point_graph_membership
from shapely import from_wkb, to_wkb
from shapely.geometry import LineString

ADDITIVE_COSTS = (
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
CONTROL_COUNTS = (
    "signal_count",
    "stop_count",
    "give_way_count",
    "crossing_count",
    "mini_roundabout_count",
)


def _input_rows():
    edges = []
    costs = []
    for mode in ("car", "bike", "foot"):
        for is_forward in (True, False):
            edge_key = f"{mode}:{'f' if is_forward else 'r'}"
            node_ids = [1, 2, 3] if is_forward else [3, 2, 1]
            elevations = [0.0, 10.0, 20.0] if is_forward else [20.0, 10.0, 0.0]
            coordinates = [(0.0, 0.0), (5.0, 0.0), (10.0, 0.0)]
            if not is_forward:
                coordinates.reverse()
            edges.append(
                {
                    "edge_key": edge_key,
                    "way_id": 1,
                    "mode": mode,
                    "is_forward": is_forward,
                    "from_node_id": node_ids[0],
                    "to_node_id": node_ids[-1],
                    "node_ids": node_ids,
                    "node_elevations_m": elevations,
                    "length_m": 10.0,
                    "highway": "residential",
                    "motorroad": False,
                    "climb_m": 20.0 if is_forward else 0.0,
                    "descent_m": 0.0 if is_forward else 20.0,
                    "mean_grade": 2.0 if is_forward else -2.0,
                    "signal_count": 1,
                    "stop_count": 2,
                    "give_way_count": 3,
                    "crossing_count": 4,
                    "mini_roundabout_count": 5,
                    "geometry_wkb": to_wkb(LineString(coordinates)),
                }
            )
            costs.append(
                {
                    "edge_key": edge_key,
                    **{field: 10.0 for field in ADDITIVE_COSTS},
                    "climb_m": 20.0 if is_forward else 0.0,
                    "bike_zero_speed_segments": 6,
                    "is_urban": True,
                    "speed_limit_bucket": "30-50",
                }
            )
    return edges, costs


def _write_inputs(directory: Path):
    directory.mkdir(parents=True, exist_ok=True)
    edges, costs = _input_rows()
    edges_path = directory / "edges.parquet"
    costs_path = directory / "edge_costs.parquet"
    nodes_path = directory / "nodes.parquet"
    pq.write_table(pa.Table.from_pylist(edges), edges_path)
    pq.write_table(pa.Table.from_pylist(costs), costs_path)
    pq.write_table(
        pa.table(
            {
                "node_id": pa.array([1, 2, 3], type=pa.int64()),
                "x": pa.array([0.0, 5.0, 10.0], type=pa.float64()),
                "y": pa.array([0.0, 0.0, 0.0], type=pa.float64()),
                "tags": pa.array(
                    [[], [("highway", "traffic_signals")], []],
                    type=pa.map_(pa.string(), pa.string()),
                ),
                "graph_node": pa.array([True, True, True], type=pa.bool_()),
            }
        ),
        nodes_path,
    )
    points_200m = directory / "points_200m.parquet"
    pq.write_table(
        pa.table(
            {
                "node_id": pa.array([-100], type=pa.int64()),
                "x": pa.array([5.0], type=pa.float64()),
                "y": pa.array([0.0], type=pa.float64()),
                "split_edge_key": pa.array(["foot:f"], type=pa.string()),
                "split_reverse_edge_key": pa.array(["foot:r"], type=pa.string()),
                "split_fraction": pa.array([0.5], type=pa.float64()),
                "split_vertex_index": pa.array([1], type=pa.int32()),
            }
        ),
        points_200m,
    )
    points_1000m = directory / "points_1000m.parquet"
    pq.write_table(
        pa.table(
            {
                "node_id": pa.array([-200, 3], type=pa.int64()),
                "bike_node_id": pa.array([-301, -302], type=pa.int64()),
                "x": pa.array([2.5, 7.5], type=pa.float64()),
                "y": pa.array([0.0, 0.0], type=pa.float64()),
                "split_edge_key": pa.array(["car:f", None], type=pa.string()),
                "split_reverse_edge_key": pa.array(
                    ["car:r", None], type=pa.string()
                ),
                "split_fraction": pa.array([0.25, None], type=pa.float64()),
                "split_vertex_index": pa.array([None, None], type=pa.int32()),
                "bike_split_edge_key": pa.array(
                    ["bike:f", "bike:f"], type=pa.string()
                ),
                "bike_split_reverse_edge_key": pa.array(
                    ["bike:r", "bike:r"], type=pa.string()
                ),
                "bike_split_fraction": pa.array([0.25, 0.75], type=pa.float64()),
                "bike_split_vertex_index": pa.array(
                    [None, None], type=pa.int32()
                ),
            }
        ),
        points_1000m,
    )
    return edges_path, costs_path, nodes_path, points_200m, points_1000m


def _keyed(path: Path):
    return {row["edge_key"]: row for row in pq.read_table(path).to_pylist()}


def test_split_one_way_car_and_bike_without_creating_reverse_edges(tmp_path):
    edges, costs, nodes, points_200m, points_1000m = _write_inputs(tmp_path)
    for path in (edges, costs):
        table = pq.read_table(path)
        rows = [
            row for row in table.to_pylist()
            if row["edge_key"] not in {"car:r", "bike:r"}
        ]
        pq.write_table(pa.Table.from_pylist(rows, schema=table.schema), path)

    table = pq.read_table(points_1000m)
    rows = table.to_pylist()
    for row in rows:
        row["split_reverse_edge_key"] = None
        row["bike_split_reverse_edge_key"] = None
    pq.write_table(pa.Table.from_pylist(rows, schema=table.schema), points_1000m)

    with duckdb.connect() as connection:
        split = split_graph_inputs(
            connection, edges, costs, nodes,
            points_200m=points_200m, points_1000m=points_1000m,
        )
        validate_edge_cost_join(connection, split.edges_path, split.edge_costs_path)

    split_edges = _keyed(split.edges_path)
    split_costs = _keyed(split.edge_costs_path)
    assert not any(key.startswith(("car:r", "bike:r")) for key in split_edges)
    for mode, node_ids in (
        ("car", [1, -200, 3]),
        ("bike", [1, -301, -302, 3]),
    ):
        parts = [
            split_edges[f"{mode}:f#{index}"]
            for index in range(1, len(node_ids))
        ]
        assert [part["from_node_id"] for part in parts] == node_ids[:-1]
        assert [part["to_node_id"] for part in parts] == node_ids[1:]
        assert sum(part["climb_m"] for part in parts) == pytest.approx(20)
        for field in ADDITIVE_COSTS:
            assert sum(split_costs[part["edge_key"]][field] for part in parts) \
                == pytest.approx(10)


def test_split_rejects_nonexistent_explicit_reverse_edge(tmp_path):
    edges, costs, nodes, points_200m, points_1000m = _write_inputs(tmp_path)
    table = pq.read_table(points_1000m)
    rows = table.to_pylist()
    rows[0]["split_reverse_edge_key"] = "car:missing"
    pq.write_table(pa.Table.from_pylist(rows, schema=table.schema), points_1000m)
    with duckdb.connect() as connection:
        with pytest.raises(ValueError, match="matching reverse edge"):
            split_graph_inputs(
                connection, edges, costs, nodes,
                points_200m=points_200m, points_1000m=points_1000m,
            )


def test_split_accepts_vertex_point_at_edge_endpoint(tmp_path):
    edges, costs, nodes, points_200m, points_1000m = _write_inputs(tmp_path)
    table = pq.read_table(points_1000m)
    rows = table.to_pylist()
    rows[0]["x"] = 0.0
    rows[0]["split_fraction"] = 0.0
    rows[0]["split_vertex_index"] = 0
    pq.write_table(pa.Table.from_pylist(rows, schema=table.schema), points_1000m)

    with duckdb.connect() as connection:
        split = split_graph_inputs(
            connection, edges, costs, nodes,
            points_200m=points_200m, points_1000m=points_1000m,
        )

    car_parts = {
        row["edge_key"]: row
        for row in pq.read_table(split.edges_path).to_pylist()
        if row["edge_key"].startswith("car:f#")
    }
    assert car_parts["car:f#1"]["from_node_id"] == 1
    assert car_parts["car:f#1"]["to_node_id"] == -200


@pytest.mark.parametrize("end_y", [0.1, 1.5])
@pytest.mark.parametrize("endpoint", [0, 1])
def test_diagonal_endpoint_splits_preserve_order_and_zero_costs(end_y, endpoint):
    """Section 4.2: endpoint splits share the geometry's distance scale."""
    edges, costs = _input_rows()
    edges = [row for row in edges if row["mode"] == "bike"]
    costs = [row for row in costs if row["edge_key"].startswith("bike:")]
    for edge in edges:
        coordinates = [(0.0, 0.0), (0.05, end_y / 2), (0.1, end_y)]
        if not edge["is_forward"]:
            coordinates.reverse()
        edge["geometry_wkb"] = to_wkb(LineString(coordinates))
    events = [
        {
            "mode": "bike", "edge_key": key, "reverse_edge_key": reverse,
            "fraction": 1 - fraction if is_reverse else fraction,
            "vertex_index": vertex_index, "node_id": node_id,
            "is_reverse": is_reverse,
        }
        for key, reverse, is_reverse in (
            ("bike:f", "bike:r", False), ("bike:r", "bike:f", True),
        )
        for fraction, vertex_index, node_id in (
            (float(endpoint), endpoint * 2, -300), (0.5, None, -301),
        )
    ]
    split_edges, split_costs = _split_rows(
        edges, costs, events, {},
        pa.Table.from_pylist(edges).schema, pa.Table.from_pylist(costs).schema,
    )
    edge_rows = split_edges.to_pylist()
    cost_rows = {row["edge_key"]: row for row in split_costs.to_pylist()}
    for key in ("bike:f", "bike:r"):
        parts = [row for row in edge_rows if row["edge_key"].startswith(key)]
        assert len(parts) == 3
        assert [row["to_node_id"] for row in parts[:-1]] == [
            row["from_node_id"] for row in parts[1:]
        ]
        zero_parts = [row for row in parts if row["length_m"] == 0]
        assert len(zero_parts) == 1
        zero = zero_parts[0]
        assert -300 in (zero["from_node_id"], zero["to_node_id"])
        assert isinstance(from_wkb(zero["geometry_wkb"]), LineString)
        assert from_wkb(zero["geometry_wkb"]).length == 0
        assert all(cost_rows[zero["edge_key"]][field] == 0 for field in ADDITIVE_COSTS)
        for field in ADDITIVE_COSTS:
            assert all(cost_rows[row["edge_key"]][field] >= 0 for row in parts)
            assert sum(cost_rows[row["edge_key"]][field] for row in parts) \
                == pytest.approx(10.0)


@pytest.mark.parametrize("one_way", [False, True])
def test_coincident_split_points_are_distinct_zero_cost_nodes(tmp_path, one_way):
    edges, costs, nodes, points_200m, points_1000m = _write_inputs(tmp_path)
    if one_way:
        for path in (edges, costs):
            table = pq.read_table(path)
            rows = table.to_pylist()
            detour = next(row for row in rows if row["edge_key"] == "foot:r")
            detour["edge_key"] = "foot:detour"
            if path == edges:
                detour["way_id"] = 2
                detour["node_ids"] = [3, 1]
                detour["node_elevations_m"] = [20.0, 0.0]
                detour["geometry_wkb"] = to_wkb(
                    LineString([(10.0, 0.0), (0.0, 0.0)])
                )
            pq.write_table(pa.Table.from_pylist(rows, schema=table.schema), path)
    table = pq.read_table(points_200m)
    first = table.to_pylist()[0]
    if one_way:
        first["split_reverse_edge_key"] = None
    second = dict(first, node_id=-101)
    pq.write_table(
        pa.Table.from_pylist([first, second], schema=table.schema), points_200m
    )

    with duckdb.connect() as connection:
        split = split_graph_inputs(
            connection, edges, costs, nodes,
            points_200m=points_200m, points_1000m=points_1000m,
        )
        validate_edge_cost_join(connection, split.edges_path, split.edge_costs_path)
        build_graphs(
            connection, edges, costs, nodes, tmp_path / "graph",
            reference_mass_kg=74.0, bike_mass_kg=15.0,
            car_energy_kj_per_s=0.1,
            points_200m=points_200m, points_1000m=points_1000m,
        )

    edge_rows = _keyed(split.edges_path)
    cost_rows = _keyed(split.edge_costs_path)
    zero_edges = [
        row for key, row in edge_rows.items()
        if key.startswith("foot:") and row["length_m"] == 0
    ]
    assert {(row["from_node_id"], row["to_node_id"]) for row in zero_edges} == {
        (-100, -101), (-101, -100)
    }
    for row in zero_edges:
        assert row["climb_m"] == 0
        assert all(row[field] == 0 for field in CONTROL_COUNTS)
        assert cost_rows[row["edge_key"]]["bike_zero_speed_segments"] == 0
        assert all(cost_rows[row["edge_key"]][field] == 0 for field in ADDITIVE_COSTS)
        assert from_wkb(row["geometry_wkb"]).length == 0
    assert check_point_graph_membership(
        points_200m, points_1000m, tmp_path / "graph"
    )["foot"] == 2


def test_split_edges_preserves_costs_counts_and_profile_on_two_way_edges(tmp_path):
    edges_path, costs_path, nodes_path, points_200m, points_1000m = _write_inputs(
        tmp_path
    )
    with duckdb.connect() as connection:
        split = split_graph_inputs(
            connection,
            edges_path,
            costs_path,
            nodes_path,
            points_200m=points_200m,
            points_1000m=points_1000m,
        )
        validate_edge_cost_join(
            connection, split.edges_path, split.edge_costs_path
        )

    original_edges, original_costs = _input_rows()
    output_edges = _keyed(split.edges_path)
    output_costs = _keyed(split.edge_costs_path)
    for original in original_edges:
        parts = [
            row for key, row in output_edges.items()
            if key.startswith(f"{original['edge_key']}#")
        ]
        assert len(parts) == {"foot:f": 2, "foot:r": 2, "car:f": 2,
                              "car:r": 2, "bike:f": 3, "bike:r": 3}[
            original["edge_key"]
        ]
        assert sum(part["length_m"] for part in parts) == pytest.approx(
            original["length_m"]
        )
        for field in ("climb_m", "descent_m", *CONTROL_COUNTS):
            assert sum(part[field] for part in parts) == pytest.approx(
                original[field]
            )
        cost_parts = [
            row for key, row in output_costs.items()
            if key.startswith(f"{original['edge_key']}#")
        ]
        original_cost = next(
            row for row in original_costs if row["edge_key"] == original["edge_key"]
        )
        for field in (*ADDITIVE_COSTS, "climb_m", "bike_zero_speed_segments"):
            assert sum(part[field] for part in cost_parts) == pytest.approx(
                original_cost[field]
            )
        assert [edge["edge_key"] for edge in parts] == [
            f"{original['edge_key']}#{index}"
            for index in range(1, len(parts) + 1)
        ]

    foot_first = output_edges["foot:f#1"]
    foot_second = output_edges["foot:f#2"]
    assert foot_first["node_ids"] == [1, -100]
    assert foot_second["node_ids"] == [-100, 3]
    assert foot_first["signal_count"] == 1
    assert foot_second["stop_count"] == 2
    assert output_costs["bike:f#2"]["bike_zero_speed_segments"] == 6
    np.testing.assert_allclose(
        output_edges["car:f#1"]["node_elevations_m"], [0.0, 5.0]
    )
    np.testing.assert_allclose(
        output_edges["car:f#2"]["node_elevations_m"], [5.0, 10.0, 20.0]
    )
    assert output_edges["bike:f#1"]["to_node_id"] == -301
    assert output_edges["bike:f#2"]["from_node_id"] == -301
    assert output_edges["bike:f#2"]["to_node_id"] == -302
    assert output_edges["bike:f#3"]["from_node_id"] == -302
    car_first_geometry = from_wkb(output_edges["car:f#1"]["geometry_wkb"])
    assert car_first_geometry.coords[-1] == pytest.approx((2.5, 0.0))
    assert output_edges["car:f#1"]["mean_grade"] == pytest.approx(2.0)
    split_nodes = pq.read_table(
        split.nodes_by_mode["foot"], columns=["node_id", "x", "y"]
    ).to_pylist()
    assert {"node_id": -100, "x": 5.0, "y": 0.0} in split_nodes


def test_split_nodes_survive_contraction_and_existing_point_check(tmp_path):
    edges_path, costs_path, nodes_path, points_200m, points_1000m = _write_inputs(
        tmp_path
    )
    with duckdb.connect() as connection:
        build_graphs(
            connection,
            edges_path,
            costs_path,
            nodes_path,
            tmp_path / "graph",
            reference_mass_kg=74.0,
            bike_mass_kg=15.0,
            car_energy_kj_per_s=0.1,
            points_200m=points_200m,
            points_1000m=points_1000m,
        )

    counts = check_point_graph_membership(
        points_200m, points_1000m, tmp_path / "graph"
    )
    assert counts == {"car": 2, "bike": 2, "foot": 1, "car_local": 2}
    for mode, expected in (
        ("car", {-200}),
        ("bike", {-301, -302}),
        ("foot", {-100}),
    ):
        graph = load_graph(tmp_path / "graph" / f"{mode}.npz")
        assert expected.issubset(set(graph.node_ids))
