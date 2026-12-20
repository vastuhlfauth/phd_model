from pathlib import Path
from types import SimpleNamespace

import duckdb
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
from mobgrid.graph.csr import csr_from_indexed_edges, load_graph, save_graph
from mobgrid.graph.dijkstra import SearchWorkspace, search
from mobgrid.layers import trunk
from mobgrid.layers.trunk import (
    _REQUIRED_PERIODS,
    TrunkInputs,
    _format_partition_row,
    _load_bridge_capacities,
    _load_connector_periods,
    _make_bridge_links,
    _make_combined_graph,
    _make_connectors,
    _make_links,
    _prepare_car_edges,
    _render_combined_report,
    _weak_component_stats,
)

_CAPACITIES = {
    "motorway": {"rural": 2000, "urban": 1800},
    "motorway_link": {"rural": 1500, "urban": 1200},
    "motorroad_trunk": {"rural": 1900, "urban": 1700},
    "motorroad_primary": {"rural": 1900, "urban": 1700},
    "trunk_link": {"rural": 1400, "urban": 1200},
}
_PERIODS = tuple(sorted(_REQUIRED_PERIODS))


def test_core_ramps_use_node_coordinates_not_cell_membership():
    nodes = pa.table({
        "node_id": [1, 2, 3], "x": [500.0, 1000.0, 1200.0],
        "y": [500.0, 500.0, 500.0], "is_boundary": [True, True, True],
    })
    with duckdb.connect() as connection:
        connection.execute("LOAD spatial")
        connection.execute("""
            CREATE TEMP TABLE department_boundary AS
            SELECT ST_GeomFromText(
                'POLYGON ((0 0, 1000 0, 1000 1000, 0 1000, 0 0))'
            ) AS geom
        """)
        selected = trunk._core_boundary_nodes(connection, nodes)
    assert selected.column("node_id").to_pylist() == [1, 2]


def test_bridge_links_cover_motorroad_gap_and_service_loop():
    graph = csr_from_indexed_edges(
        "car_local", np.array([1, 2, 3, 4, 5, 6, 7], dtype=np.int64),
        np.array([0, 1, 3, 4, 3]), np.array([1, 2, 4, 5, 6]),
        {"time_s": np.array([10, 20, 15, 25, 400]),
         "distance_m": np.array([100, 200, 150, 250, 4000]),
         "energy_kj": np.array([1, 2, 1.5, 2.5, 40])},
        reference_mass_kg=74, bike_mass_kg=15,
        road_classes=("trunk", "service"),
        road_class_ids=np.array([0, 0, 1, 1, 1]),
    )
    nodes = pa.table({
        "node_id": [1, 3, 4, 6, 7], "kind": ["exit", "entry", "exit", "entry", "entry"],
        "is_boundary": [True] * 5,
    })
    missing = pa.table({
        "node_id": [1, 3, 4, 6, 7],
        "direction": ["exit", "entry", "exit", "entry", "entry"],
    })
    periods = np.tile(graph.weights["time_s"][:, None] * 2, (1, 6))
    capacities = np.array([1200, 800, 400, 900, 700], dtype=float)
    bridges = _make_bridge_links(graph, nodes, missing, periods, capacities, 300)
    rows = {(r["from_node_id"], r["to_node_id"]): r for r in bridges.to_pylist()}
    assert set(rows) == {(1, 3), (4, 6)}
    assert rows[(1, 3)]["classes"] == ["trunk"]
    assert rows[(1, 3)]["time_ff_s"] == 30
    assert rows[(1, 3)]["capacity_vph"] == 800
    assert rows[(1, 3)][f"time_{_PERIODS[0]}_s"] == 60
    assert rows[(4, 6)]["classes"] == ["service"]
    assert rows[(4, 6)]["capacity_vph"] == 400


def test_bridge_capacities_use_existing_lane_rules(tmp_path):
    source = tmp_path / "source.parquet"
    split = tmp_path / "split.parquet"
    costs = tmp_path / "costs.parquet"
    pq.write_table(pa.Table.from_pylist([
        {"edge_key": "1:car:f", "mode": "car", "highway": "trunk",
         "lanes": None, "lanes_bus": None, "lanes_psv": None},
        {"edge_key": "2:car:f", "mode": "car", "highway": "service",
         "lanes": "1", "lanes_bus": None, "lanes_psv": None},
    ]), source)
    pq.write_table(pa.table({"edge_key": ["1:car:f#1", "2:car:f"]}), split)
    pq.write_table(pa.table({
        "edge_key": ["1:car:f", "2:car:f"], "is_urban": [False, True],
    }), costs)
    graph = csr_from_indexed_edges(
        "car_local", np.array([1, 2, 3], dtype=np.int64),
        np.array([0, 1]), np.array([1, 2]), {"time_s": np.array([1, 1])},
        reference_mass_kg=74, bike_mass_kg=15,
    )
    capacities = {"trunk": {"rural": 1000, "urban": 800},
                  "service": {"rural": 500, "urban": 300}}
    with duckdb.connect() as connection:
        actual = _load_bridge_capacities(
            connection, graph, split, source, costs, capacities
        )
    np.testing.assert_array_equal(actual, [2000, 300])


def test_connector_direction_neighbours_both_and_cutoff():
    graph = csr_from_indexed_edges(
        "car_local", np.array([10, 11, 12, 13, 14], dtype=np.int64),
        np.array([0, 1, 1, 2, 0, 4]),
        np.array([1, 0, 2, 1, 3, 0]),
        {"time_s": np.array([2, 4, 3, 5, 700, 7]),
         "distance_m": np.array([20, 40, 30, 50, 7000, 70]),
         "energy_kj": np.array([1, 2, 3, 4, 7, 5])},
        reference_mass_kg=74, bike_mass_kg=15,
    )
    points = pa.table({"cell_id": [100001, 100003], "node_id": [10, 12]})
    nodes = pa.table({
        "node_id": [11, 12, 13, 14], "cell_1km_id": [100002, 100003, 100001, 100001],
        "kind": ["both", "exit", "entry", "exit"],
        "is_boundary": [True, True, True, True],
    })
    periods = np.tile(graph.weights["time_s"][:, None] * 2, (1, 6))
    connectors, missing = _make_connectors(graph, points, nodes, periods, 600)
    rows = connectors.to_pylist()
    both = [r for r in rows if r["node_id"] == 11]
    assert {(r["direction"], r["cell_id"], r["time_ff_s"]) for r in both} == {
        ("entry", 100001, 2.0), ("exit", 100003, 3.0),
    }
    assert all(r["attach_method"] == "neighbour_cell" for r in both)
    assert all(r[f"time_{_PERIODS[0]}_s"] == 2 * r["time_ff_s"] for r in both)
    assert any(r["node_id"] == 12 and r["attach_method"] == "own_cell" for r in rows)
    assert any(r["node_id"] == 14 and r["time_ff_s"] == 7 for r in rows)
    assert missing.to_pylist() == [
        {"node_id": 13, "direction": "entry", "reason": "unreached_within_cutoff"}
    ]
    selected_periods = ("am_school_term_weekday",)
    selected_times = np.tile(graph.weights["time_s"][:, None] * 2, (1, 1))
    selected_connectors, selected_missing = _make_connectors(
        graph, points, nodes, selected_times, 600,
        period_names=selected_periods,
    )
    assert "time_am_school_term_weekday_s" in selected_connectors.column_names
    assert "time_pm_school_term_weekday_s" not in selected_connectors.column_names
    bridges = _make_bridge_links(
        graph,
        nodes,
        selected_missing,
        selected_times,
        np.full(len(graph.indices), 1000.0),
        600,
        period_names=selected_periods,
    )
    assert "time_am_school_term_weekday_s" in bridges.column_names
    assert "time_pm_school_term_weekday_s" not in bridges.column_names


def test_block5_connectors_preserve_own_cell_and_remove_corner_ramp_detour():
    graph = csr_from_indexed_edges(
        "car_local",
        np.array([10, 20, 30, 31, 40], dtype=np.int64),
        np.array([0, 1, 1, 3]),
        np.array([2, 2, 0, 4]),
        {"time_s": np.array([20.0, 4.0, 10.0, 5.0]),
         "distance_m": np.array([200.0, 40.0, 100.0, 50.0]),
         "energy_kj": np.array([2.0, 0.4, 1.0, 0.5])},
        reference_mass_kg=74,
        bike_mass_kg=15,
    )
    points = pa.table({
        "cell_id": [100001, 100002, 100003],
        "node_id": [10, 20, 40],
    })
    nodes = pa.table({
        "node_id": [30, 31],
        "cell_1km_id": [100001, 100003],
        "kind": ["entry", "exit"],
        "is_boundary": [True, True],
    })
    periods = np.tile(graph.weights["time_s"][:, None], (1, 6))
    own_connectors, own_missing = _make_connectors(
        graph, points, nodes, periods, 600
    )
    explicit_own, explicit_missing = _make_connectors(
        graph, points, nodes, periods, 600, neighbourhood="own_cell"
    )
    block5, block5_missing = _make_connectors(
        graph, points, nodes, periods, 600, neighbourhood="block5"
    )

    assert own_connectors.schema.equals(explicit_own.schema)
    assert own_connectors.to_pylist() == explicit_own.to_pylist()
    assert own_missing.to_pylist() == explicit_missing.to_pylist()
    assert "d_north" not in own_connectors.column_names
    assert "d_north" in block5.column_names
    assert own_missing.num_rows == block5_missing.num_rows == 0
    block_rows = block5.to_pylist()
    assert {
        node_id: sum(row["node_id"] == node_id for row in block_rows)
        for node_id in (30, 31)
    } == {30: 2, 31: 1}
    entry = {
        row["cell_id"]: row for row in block_rows
        if row["node_id"] == 30
    }
    assert entry[100002]["time_ff_s"] == 4
    assert (entry[100002]["d_north"], entry[100002]["d_east"]) == (0, 1)

    def costs(time):
        return {
            "time_ff_s": time,
            "distance_m": time * 10,
            "energy_kj": time / 10,
            **{f"time_{name}_s": time * 2 for name in _PERIODS},
        }

    combined_inputs = (
        points.select(["cell_id"]),
        nodes.select(["node_id"]),
        pa.Table.from_pylist([
            {"from_cell": 100002, "to_cell": 100001, **costs(10)}
        ]).drop(["energy_kj"]),
        pa.Table.from_pylist([
            {"from_node_id": 30, "to_node_id": 31, **costs(3)}
        ]),
    )
    options = {
        "energy_kj_per_s": 0.1,
        "reference_mass_kg": 74,
        "bike_mass_kg": 15,
    }
    own_graph, _, _ = _make_combined_graph(
        *combined_inputs, own_connectors, **options
    )
    block_graph, _, _ = _make_combined_graph(
        *combined_inputs, block5, **options
    )
    full_graph = csr_from_indexed_edges(
        "car",
        np.array([10, 20, 30, 31, 40], dtype=np.int64),
        np.array([0, 1, 1, 2, 3]),
        np.array([2, 2, 0, 3, 4]),
        {"time_s": np.array([20.0, 4.0, 10.0, 3.0, 5.0])},
        reference_mass_kg=74,
        bike_mass_kg=15,
    )

    def route_time(route_graph, origin, destination):
        result = search(
            route_graph,
            SearchWorkspace(route_graph, ()),
            np.array([origin]),
            np.array([0.0]),
            100,
        )
        return result.time_s[destination]

    own_time = route_time(own_graph, 1, 2)
    block5_time = route_time(block_graph, 1, 2)
    full_time = route_time(full_graph, 1, 4)
    assert own_time == 38
    assert block5_time == full_time == 12


def test_connector_periods_are_apportioned_to_split_edges(tmp_path):
    edges = tmp_path / "edges.parquet"
    split_costs = tmp_path / "split.parquet"
    originals = tmp_path / "original.parquet"
    pq.write_table(pa.table({"edge_key": ["a#1", "b"]}), edges)
    pq.write_table(pa.table({
        "edge_key": ["a#1", "b"], "car_time_s": [4.0, 3.0],
        "length_m": [40.0, 30.0],
    }), split_costs)
    pq.write_table(pa.table({
        "edge_key": ["a", "b"], "car_time_s": [10.0, 3.0],
        "length_m": [100.0, 30.0],
    }), originals)
    period_paths = {}
    for name in _PERIODS:
        path = tmp_path / f"{name}.parquet"
        pq.write_table(pa.table({"edge_key": ["a", "b"], "time_s": [20.0, 9.0]}), path)
        period_paths[name] = path
    graph = csr_from_indexed_edges(
        "car_local", np.array([1, 2, 3], dtype=np.int64),
        np.array([0, 1]), np.array([1, 2]), {"time_s": np.array([4.0, 3.0])},
        reference_mass_kg=74, bike_mass_kg=15,
    )
    with duckdb.connect() as connection:
        periods = _load_connector_periods(
            connection, graph, edges, split_costs, originals, period_paths
        )
    np.testing.assert_allclose(periods, [[8.0] * 6, [9.0] * 6])


def test_connector_run_keeps_one_way_nodes_and_resumes(tmp_path, monkeypatch):
    rows = [_edge(1, 10, 11, "residential", time=2),
            _edge(2, 12, 10, "residential", time=3),
            _edge(3, 11, 12, "motorway", time=4),
            _edge(4, 14, 15, "service", time=2),
            _edge(5, 15, 16, "service", time=3),
            _edge(6, 16, 14, "motorway", time=4)]
    inputs = _write_inputs(tmp_path, rows)
    edge_table = pq.read_table(inputs.split_edges)
    edge_table = edge_table.append_column("climb_m", pa.array([0.0] * len(rows)))
    pq.write_table(edge_table, inputs.split_edges)
    pq.write_table(edge_table, tmp_path / "edges.parquet")
    costs = pq.read_table(inputs.split_costs)
    costs = costs.append_column("speed_limit_bucket", pa.array(["30-50"] * len(rows)))
    costs = costs.append_column("is_urban", pa.array([False] * len(rows)))
    pq.write_table(costs, inputs.split_costs)
    pq.write_table(costs, tmp_path / "edge_costs.parquet")
    pq.write_table(pa.table({"cell_id": [100001], "node_id": [10]}),
                   tmp_path / "points.parquet")
    pq.write_table(pa.table({
        "node_id": [11, 12, 14, 16],
        "cell_1km_id": [100001, 100001, 100001, 100001],
        "kind": ["entry", "exit", "exit", "entry"], "is_boundary": [True] * 4,
    }), inputs.trunk_nodes)
    config = tmp_path / "config"
    config.mkdir()
    for name in ("pilot.yaml", "network.yaml", "energy.yaml"):
        (config / name).write_text("{}", encoding="utf-8")
    settings = SimpleNamespace(
        points_1000m_pattern="points.parquet",
        trunk_connectors_pattern="connectors.parquet",
        trunk_connector_unreached_pattern="unreached.parquet",
        trunk_connector_checkpoint_pattern=".connectors.json",
        trunk_connector_parts_directory="parts",
        trunk_connector_batch_size=1, trunk_connector_cutoff_s=600,
        trunk_bridge_cutoff_s=300, trunk_bridges_pattern="bridges.parquet",
        capacity_per_lane_vph={"residential": {"rural": 600, "urban": 500},
                               "service": {"rural": 400, "urban": 300}},
        car_grid_log_directory="logs",
    )
    monkeypatch.setattr(trunk, "_inputs", lambda *args: (
        inputs, SimpleNamespace(gridgraph=settings)
    ))
    monkeypatch.setattr(trunk, "load_pilot_config", lambda *args: SimpleNamespace(
        paths={"interim": "interim"}
    ))
    monkeypatch.setattr(trunk, "load_energy_config", lambda *args: SimpleNamespace(
        activity_rates={"driving_free_flow": 1}, rate_set="test",
        reference_mass_kg=74, bike=SimpleNamespace(bike_mass_kg=15),
    ))
    monkeypatch.setattr(trunk, "activity_rate_kj_per_min", lambda *args: 6.0)
    status, _ = trunk.run_trunk_connectors(2021, "pilot", root=tmp_path)
    assert status == "written"
    output = pq.read_table(tmp_path / "connectors.parquet").to_pylist()
    assert {(row["node_id"], row["time_ff_s"]) for row in output} == {
        (11, 2.0), (12, 3.0),
    }
    assert pq.read_table(tmp_path / "unreached.parquet").num_rows == 2
    bridges = pq.read_table(tmp_path / "bridges.parquet").to_pylist()
    assert [(row["from_node_id"], row["to_node_id"]) for row in bridges] == [(14, 16)]
    assert bridges[0]["classes"] == ["service"]
    status, _ = trunk.run_trunk_connectors(2021, "pilot", root=tmp_path)
    assert status == "skipped"

    nodes = pq.read_table(inputs.trunk_nodes)
    nodes = nodes.append_column("x", pa.array([1.0, 2.0, 3.0, 4.0]))
    nodes = nodes.append_column("y", pa.array([1.0, 2.0, 3.0, 4.0]))
    pq.write_table(nodes, inputs.trunk_nodes)
    for name in ("sources.yaml", "nature.yaml"):
        (config / name).write_text("{}", encoding="utf-8")
    (tmp_path / "contours.parquet").touch()
    monkeypatch.setattr(trunk, "load_pilot_config", lambda *args: SimpleNamespace(
        paths={"interim": "interim"}, department="33"
    ))
    monkeypatch.setattr(trunk, "load_manifest", lambda *args: None)
    monkeypatch.setattr(trunk, "load_nature_config", lambda *args: SimpleNamespace(
        contours_source="contours"
    ))
    monkeypatch.setattr(trunk, "_find_source", lambda *args: SimpleNamespace(
        local_path="contours.parquet"
    ))
    monkeypatch.setattr(trunk, "_create_boundary", lambda *args: None)
    monkeypatch.setattr(trunk, "_core_boundary_nodes", lambda _, n: n.slice(2, 1))
    trunk.run_trunk_connectors(2021, "pilot", root=tmp_path, core_only=True)
    assert pq.read_table(tmp_path / "connectors.parquet").num_rows == 0
    bridges = pq.read_table(tmp_path / "bridges.parquet").to_pylist()
    assert [(row["from_node_id"], row["to_node_id"]) for row in bridges] == [(14, 16)]

    monkeypatch.setattr(trunk, "_core_boundary_nodes", lambda _, n: n.slice(0, 0))
    trunk.run_trunk_connectors(
        2021, "pilot", root=tmp_path, core_only=True, force=True
    )
    assert pq.read_table(tmp_path / "connectors.parquet").num_rows == 0
    assert pq.read_table(tmp_path / "bridges.parquet").num_rows == 0


def test_combined_car_uses_ramps_and_round_trips_csr(tmp_path):
    def costs(time, distance, energy):
        return {
            "time_ff_s": time, "distance_m": distance, "energy_kj": energy,
            **{f"time_{name}_s": time * 2 for name in _PERIODS},
        }

    points = pa.table({"cell_id": [100001, 100002]})
    nodes = pa.table({"node_id": [11, 12, 13]})
    grid = pa.Table.from_pylist([
        {"from_cell": 100001, "to_cell": 100002, **costs(20, 200, 2)},
        {"from_cell": 100002, "to_cell": 100001, **costs(20, 200, 2)},
    ]).drop(["energy_kj"])
    links = pa.Table.from_pylist([
        {"from_node_id": 11, "to_node_id": 12, **costs(4, 40, 0.4)}
    ])
    connectors = pa.Table.from_pylist([
        {"cell_id": 100001, "node_id": 11, "direction": "entry",
         **costs(2, 20, 0.2)},
        {"cell_id": 100002, "node_id": 12, "direction": "exit",
         **costs(3, 30, 0.3)},
    ])
    graph, table, outside = _make_combined_graph(
        points, nodes, grid, links, connectors,
        energy_kj_per_s=0.1, reference_mass_kg=74, bike_mass_kg=15,
    )
    path = tmp_path / "combined.npz"
    save_graph(graph, path)
    graph = load_graph(path)
    result = search(graph, SearchWorkspace(graph, ("distance_m", "energy_kj")),
                    np.array([0]), np.array([0.0]), 100)
    full_graph = csr_from_indexed_edges(
        "car", np.arange(4, dtype=np.int64),
        np.array([0, 1, 2, 0]), np.array([1, 2, 3, 3]),
        {"time_s": np.array([2, 4, 3, 20])},
        reference_mass_kg=74, bike_mass_kg=15,
    )
    full_result = search(full_graph, SearchWorkspace(full_graph, ()),
                         np.array([0]), np.array([0.0]), 100)
    assert result.time_s[1] == full_result.time_s[3] == 9
    assert result.secondary[1, 0] == 90
    assert table.column("kind").to_pylist() == [
        "cell", "cell", "trunk", "trunk", "trunk"
    ]
    assert outside.column("node_id").to_pylist() == [13]


def test_combined_car_matches_full_motorway_route_between_cell_points():
    def costs(time):
        return {
            "time_ff_s": time,
            "distance_m": time * 10,
            "energy_kj": time / 10,
            **{f"time_{name}_s": time * 2 for name in _PERIODS},
        }

    points = pa.table({"cell_id": [100001, 100002]})
    nodes = pa.table({"node_id": [101, 102]})
    grid = pa.Table.from_pylist([
        {"from_cell": 100001, "to_cell": 100002, **costs(80.0)},
    ]).drop(["energy_kj"])
    links = pa.Table.from_pylist([
        {"from_node_id": 101, "to_node_id": 102, **costs(10.0)},
    ])
    connectors = pa.Table.from_pylist([
        {"cell_id": 100001, "node_id": 101, "direction": "entry",
         **costs(2.0)},
        {"cell_id": 100002, "node_id": 102, "direction": "exit",
         **costs(3.0)},
    ])
    combined, _, _ = _make_combined_graph(
        points,
        nodes,
        grid,
        links,
        connectors,
        energy_kj_per_s=0.1,
        reference_mass_kg=74,
        bike_mass_kg=15,
    )
    full = csr_from_indexed_edges(
        "car",
        np.array([100, 101, 102, 200], dtype=np.int64),
        np.array([0, 1, 2, 0]),
        np.array([1, 2, 3, 3]),
        {"time_s": np.array([2.0, 10.0, 3.0, 80.0])},
        reference_mass_kg=74,
        bike_mass_kg=15,
    )

    combined_result = search(
        combined, SearchWorkspace(combined, ()), np.array([0]), np.array([0.0]), 3600
    )
    full_result = search(
        full, SearchWorkspace(full, ()), np.array([0]), np.array([0.0]), 3600
    )

    assert combined_result.time_s[1] == full_result.time_s[3] == 15.0


def test_transit_cells_remove_empty_block_detour_from_combined_graph():
    def costs(time):
        return {
            "time_ff_s": time,
            "distance_m": time * 10,
            **{f"time_{name}_s": time * 2 for name in _PERIODS},
        }

    def combined(points, edges):
        grid = pa.Table.from_pylist([
            {"from_cell": source, "to_cell": target, **costs(time)}
            for source, target, time in edges
        ])
        empty_weights = pa.Table.from_pylist([], schema=pa.schema([
            ("time_ff_s", pa.float64()),
            ("distance_m", pa.float64()),
            ("energy_kj", pa.float64()),
            *((f"time_{name}_s", pa.float64()) for name in _PERIODS),
        ]))
        links = empty_weights.append_column(
            "from_node_id", pa.array([], type=pa.int64())
        ).append_column("to_node_id", pa.array([], type=pa.int64()))
        connectors = empty_weights.append_column(
            "cell_id", pa.array([], type=pa.int64())
        ).append_column("node_id", pa.array([], type=pa.int64())).append_column(
            "direction", pa.array([], type=pa.string())
        )
        graph, _, _ = _make_combined_graph(
            pa.table({"cell_id": points}),
            pa.table({"node_id": pa.array([], type=pa.int64())}),
            grid,
            links,
            connectors,
            energy_kj_per_s=0.1,
            reference_mass_kg=74,
            bike_mass_kg=15,
        )
        origin = int(np.searchsorted(graph.node_ids, points[0]))
        return graph, origin

    origin, destination = 0, 4
    detour = combined(
        [origin, destination, 200001, 200003],
        [(origin, 200001, 1000), (200001, 200003, 1000),
         (200003, destination, 1000)],
    )[0]
    with_transit, source = combined(
        [origin, 1, 2, 3, destination],
        [(origin, 1, 90), (1, 2, 90), (2, 3, 90), (3, destination, 90)],
    )
    full = csr_from_indexed_edges(
        "car",
        np.asarray([origin, 1, 2, 3, destination], dtype=np.int64),
        np.asarray([0, 1, 2, 3]),
        np.asarray([1, 2, 3, 4]),
        {"time_s": np.full(4, 90.0)},
        reference_mass_kg=74,
        bike_mass_kg=15,
    )
    detour_result = search(
        detour, SearchWorkspace(detour, ()), np.asarray([0]), np.asarray([0.0]), 3600
    )
    transit_result = search(
        with_transit, SearchWorkspace(with_transit, ()),
        np.asarray([source]), np.asarray([0.0]), 3600,
    )
    full_result = search(
        full, SearchWorkspace(full, ()), np.asarray([0]), np.asarray([0.0]), 3600
    )

    assert detour_result.time_s[1] == 3000
    assert transit_result.time_s[-1] == full_result.time_s[-1] == 360


def test_bridge_restores_combined_scc_and_fastest_path():
    def costs(time):
        return {
            "time_ff_s": time, "distance_m": time * 10, "energy_kj": time / 10,
            **{f"time_{name}_s": time * 2 for name in _PERIODS},
        }

    points = pa.table({"cell_id": [100001, 100002]})
    nodes = pa.table({"node_id": [11, 12, 13, 14]})
    grid = pa.Table.from_pylist([
        {"from_cell": 100002, "to_cell": 100001, **costs(20)}
    ]).drop(["energy_kj"])
    links = pa.Table.from_pylist([
        {"from_node_id": 11, "to_node_id": 12, **costs(4)},
        {"from_node_id": 13, "to_node_id": 14, **costs(5)},
    ])
    connectors = pa.Table.from_pylist([
        {"cell_id": 100001, "node_id": 11, "direction": "entry", **costs(2)},
        {"cell_id": 100002, "node_id": 14, "direction": "exit", **costs(3)},
    ])
    bridges = pa.Table.from_pylist([
        {"from_node_id": 12, "to_node_id": 13, **costs(6)}
    ])
    kwargs = {"energy_kj_per_s": 0.1, "reference_mass_kg": 74, "bike_mass_kg": 15}
    _, _, before = _make_combined_graph(
        points, nodes, grid, links, connectors, bridges=bridges.slice(0, 0), **kwargs
    )
    graph, _, after = _make_combined_graph(
        points, nodes, grid, links, connectors, bridges=bridges, **kwargs
    )
    result = search(
        graph, SearchWorkspace(graph, ()), np.array([0]), np.array([0.]), 100
    )
    assert result.time_s[1] == 20
    assert before.num_rows > 0
    assert after.num_rows == 0


def test_combined_runner_writes_graph_nodes_and_checkpoint(tmp_path, monkeypatch):
    rows = [_edge(1, 1, 2, "motorway")]
    inputs = _write_inputs(tmp_path, rows)
    pq.write_table(
        pa.table({
            "cell_id": [100001, 100002],
            "node_id": pa.array([-100001, 2], type=pa.int64()),
        }),
        tmp_path / "points.parquet",
    )
    pq.write_table(pa.table({"node_id": [1, 2]}), inputs.trunk_nodes)
    periods = {f"time_{name}_s": 2.0 for name in _PERIODS}
    pq.write_table(pa.Table.from_pylist([
        {"from_cell": 100001, "to_cell": 100002, "time_ff_s": 1.0,
         "distance_m": 10.0, **periods}
    ]), tmp_path / "grid.parquet")
    pq.write_table(pa.Table.from_pylist([
        {"from_node_id": 1, "to_node_id": 2, "time_ff_s": 1.0,
         "distance_m": 10.0, "energy_kj": 0.1, **periods}
    ]), inputs.links)
    pq.write_table(
        pq.read_table(inputs.links).slice(0, 0), tmp_path / "bridges.parquet"
    )
    pq.write_table(pa.Table.from_pylist([
        {"cell_id": 100001, "node_id": 1, "direction": "entry",
         "time_ff_s": 1.0, "distance_m": 10.0, "energy_kj": 0.1, **periods}
    ]), tmp_path / "connectors.parquet")
    config = tmp_path / "config"
    config.mkdir()
    for name in ("pilot.yaml", "network.yaml", "energy.yaml"):
        (config / name).write_text("{}", encoding="utf-8")
    settings = SimpleNamespace(
        points_1000m_pattern="points.parquet", car_grid_edges_pattern="grid.parquet",
        trunk_connectors_pattern="connectors.parquet",
        trunk_bridges_pattern="bridges.parquet",
        combined_car_graph_pattern="combined.npz",
        combined_car_nodes_pattern="combined_nodes.parquet",
        combined_car_outside_pattern="outside.parquet",
        combined_car_before_bridges_outside_pattern="before.parquet",
        combined_car_checkpoint_pattern=".combined.json", car_grid_log_directory="logs",
    )
    monkeypatch.setattr(trunk, "_inputs", lambda *args: (
        inputs, SimpleNamespace(gridgraph=settings)
    ))
    monkeypatch.setattr(trunk, "load_pilot_config", lambda *args: SimpleNamespace(
        paths={"interim": "interim"}
    ))
    monkeypatch.setattr(trunk, "load_energy_config", lambda *args: SimpleNamespace(
        activity_rates={"driving_free_flow": 1}, rate_set="test",
        reference_mass_kg=74, bike=SimpleNamespace(bike_mass_kg=15),
    ))
    monkeypatch.setattr(trunk, "activity_rate_kj_per_min", lambda *args: 6.0)
    assert trunk.run_combined_car(2021, "pilot", root=tmp_path)[0] == "written"
    assert load_graph(tmp_path / "graph" / "combined.npz").mode == "combined_car"
    assert pq.read_table(tmp_path / "combined_nodes.parquet").num_rows == 4
    assert (tmp_path / "before.parquet").is_file()
    assert trunk.run_combined_car(2021, "pilot", root=tmp_path)[0] == "skipped"


def test_trunk_cli_dispatches_connectors_and_combined(tmp_path, monkeypatch):
    calls = []

    def run(state, area, *, variant, force, root):
        calls.append((state, area, variant, force, root))
        return "written", tmp_path

    monkeypatch.setattr(trunk, "run_trunk_connectors", run)
    monkeypatch.setattr(trunk, "run_combined_car", run)
    for command in ("connectors", "combined"):
        assert trunk.main(
            [
                command, "--state", "2021", "--area", "pilot", "--variant",
                "block5", "--force",
            ],
            root=tmp_path,
        ) == 0
    assert calls == [(2021, "pilot", "block5", True, tmp_path)] * 2


def test_trunk_cli_dispatches_combined_comparison_and_report(
    tmp_path, monkeypatch, capsys
):
    from mobgrid.layers import gridgraph_compare

    calls = []

    def compare(state, area, *, variant, force, root):
        calls.append(("compare", state, area, variant, force, root))
        return {
            "status": "complete",
            "outputs": (tmp_path / "reference.parquet", tmp_path / "pairs.parquet"),
            "summary": tmp_path / "summary.md",
        }

    def report(*, root):
        calls.append(("report", root))
        return tmp_path / "report.md"

    monkeypatch.setattr(
        gridgraph_compare, "run_combined_car_compare", compare
    )
    monkeypatch.setattr(
        gridgraph_compare, "run_combined_car_compare_report", report
    )

    assert trunk.main(
        [
            "compare", "--state", "2021", "--area", "pilot",
            "--variant", "block5", "--force",
        ],
        root=tmp_path,
    ) == 0
    assert trunk.main(["compare-report"], root=tmp_path) == 0

    assert calls == [
        ("compare", 2021, "pilot", "block5", True, tmp_path),
        ("report", tmp_path),
    ]
    assert "trunk compare: complete" in capsys.readouterr().out


def test_block5_comparison_searches_only_against_cached_reference(
    tmp_path, monkeypatch
):
    from mobgrid.layers import gridgraph_compare

    reference_path = tmp_path / "reference.parquet"
    pq.write_table(pa.Table.from_pylist([{
        "period": "free_flow",
        "origin_cell": 100001,
        "destination_cell": 100002,
        "density_third": "sparse",
        "straight_m": 1000.0,
        "reference_time_s": 50.0,
    }], schema=gridgraph_compare._COMBINED_REFERENCE_SCHEMA), reference_path)
    graph_rows = []
    for name in ("full_network", "combined_car", "local_grid"):
        graph = csr_from_indexed_edges(
            name,
            np.array([1, 2], dtype=np.int64),
            np.array([0]),
            np.array([1]),
            {"time_s": np.array([1.0])},
            reference_mass_kg=74,
            bike_mass_kg=15,
        )
        graph_rows.append(gridgraph_compare.CombinedGraphSearch(
            name,
            graph,
            np.array([0, 1], dtype=np.int32),
            SearchWorkspace(graph, ()),
        ))

    searched = []

    def search_combined(graph, *_args):
        searched.append(graph.mode)
        return gridgraph_compare.ReferenceSearchResult(
            np.array([100002], dtype=np.int64),
            np.array([45.0]),
            1,
            0.01,
        )

    monkeypatch.setattr(gridgraph_compare, "search_full_network", search_combined)
    checkpoint = {
        "state": 2021,
        "area": "pilot",
        "fingerprint": "test",
        "complete": False,
        "completed_batches": [],
    }
    parts_directory = tmp_path / "parts"
    parts_directory.mkdir()
    pair_parts, stats_parts = gridgraph_compare._save_combined_variant_batches(
        np.array([100001], dtype=np.int64),
        ["sparse"],
        np.array([100001, 100002], dtype=np.int64),
        np.array([0.0, 1000.0]),
        np.array([0.0, 0.0]),
        np.empty(0, dtype=np.int64),
        {"free_flow": tuple(graph_rows)},
        reference_path,
        SimpleNamespace(compare_batch_size=1, combined_compare_cutoff_s=3600),
        parts_directory,
        checkpoint,
        tmp_path / "compare.json",
        False,
        tmp_path / "compare.log",
    )

    pairs = pq.read_table(pair_parts[0]).to_pylist()
    stats = pq.read_table(stats_parts[0]).to_pylist()
    assert searched == ["combined_car"]
    assert pairs[0]["reference_time_s"] == 50
    assert pairs[0]["comparison_time_s"] == 45
    assert pairs[0]["graph"] == "combined_car"
    assert [row["graph"] for row in stats] == ["combined_car"]


def test_combined_compare_report_includes_both_variants_and_graph_sizes(
    tmp_path, monkeypatch
):
    from mobgrid.layers import gridgraph_compare

    settings = SimpleNamespace(
        compare_interim_directory="interim",
        compare_report_path="grid-report.md",
        compare_origin_stats_pattern="compare_{mode}_origins.parquet",
        combined_compare_checkpoint_pattern=".own.json",
        combined_compare_checkpoint_block5_pattern=".block5.json",
        combined_compare_checkpoint_block5_transit_pattern=".block5_transit.json",
        combined_compare_output_pattern="own.parquet",
        combined_compare_output_block5_pattern="block5.parquet",
        combined_compare_output_block5_transit_pattern="block5_transit.parquet",
        combined_compare_origin_stats_pattern="own_origins.parquet",
        combined_compare_origin_stats_block5_pattern="block5_origins.parquet",
        combined_compare_origin_stats_block5_transit_pattern="block5_transit_origins.parquet",
        combined_compare_reference_pattern="reference.parquet",
        combined_compare_distance_band_edges_km=(1.0, 5.0),
        combined_compare_cutoff_s=3600,
        combined_compare_period="am",
        compare_error_tolerances_min=(2.0, 5.0),
        compare_sample_per_tertile=2,
        compare_seed=1,
        combined_compare_report_path="report.md",
        points_1000m_pattern="points.parquet",
        car_grid_gironde_boundary_path="gironde.parquet",
        car_grid_resolution_m=1000,
        trunk_connectors_pattern="connectors.parquet",
        trunk_connectors_block5_pattern="connectors_block5.parquet",
        trunk_connectors_block5_transit_pattern="connectors_block5_transit.parquet",
        combined_car_graph_pattern="combined_car.npz",
        combined_car_graph_block5_pattern="combined_car_block5.npz",
        combined_car_graph_block5_transit_pattern="combined_car_block5_transit.npz",
    )
    monkeypatch.setattr(
        gridgraph_compare,
        "load_network_config",
        lambda *_args: SimpleNamespace(gridgraph=settings),
    )
    monkeypatch.setattr(
        gridgraph_compare,
        "load_pilot_config",
        lambda *_args: SimpleNamespace(paths={"base": "base"}),
    )
    monkeypatch.setattr(
        gridgraph_compare,
        "_combined_graph_size_rows",
        lambda *_args: [
            ("own_cell", 4, 3, 6, 1024),
            ("block5", 8, 3, 8, 2048),
            ("block5_transit", 9, 6, 12, 4096),
        ],
    )
    monkeypatch.setattr(
        gridgraph_compare, "_transit_point_counts", lambda *_args: {}
    )
    monkeypatch.setattr(
        gridgraph_compare,
        "_previous_grid_graph_sizes",
        lambda *_args: {"car": (10, 1.0), "bike": (20, 2.0)},
    )
    monkeypatch.setattr(
        gridgraph_compare,
        "_current_grid_graph_sizes",
        lambda *_args: {"car": (12, 1.25), "bike": (25, 2.5)},
    )
    monkeypatch.setattr(
        gridgraph_compare, "_slow_combined_pair_count", lambda *_args: 0
    )
    monkeypatch.setattr(
        gridgraph_compare.gridgraph,
        "_rooted_path",
        lambda root, path: (
            Path(path) if Path(path).is_absolute() else Path(root) / path
        ),
    )
    interim = tmp_path / "interim"
    base = tmp_path / "base" / "network" / "2021" / "pilot"
    (base / "graph").mkdir(parents=True)
    interim.mkdir()
    (interim / ".own.json").write_text(
        '{"complete": true, "state": 2021, "area": "pilot"}', encoding="utf-8"
    )
    (interim / ".block5.json").write_text(
        '{"complete": true, "state": 2021, "area": "pilot"}', encoding="utf-8"
    )
    (interim / ".block5_transit.json").write_text(
        '{"complete": true, "state": 2021, "area": "pilot"}', encoding="utf-8"
    )
    (interim / "reference.parquet").touch()
    pair_rows = [{
        "period": "free_flow",
        "graph": "combined_car",
        "origin_cell": 100001,
        "destination_cell": 100002,
        "density_third": "sparse",
        "straight_m": 2000.0,
        "reference_time_s": 600.0,
        "comparison_time_s": 660.0,
        "reference_reached": True,
        "comparison_reached": True,
        "origin_outside_scc": False,
        "destination_outside_scc": False,
    }]
    own_rows = pair_rows + [
        {**pair_rows[0], "graph": "local_grid", "comparison_time_s": 700.0}
    ]
    pq.write_table(pa.Table.from_pylist(own_rows), interim / "own.parquet")
    pq.write_table(pa.Table.from_pylist(pair_rows), interim / "block5.parquet")
    pq.write_table(
        pa.Table.from_pylist(pair_rows), interim / "block5_transit.parquet"
    )
    stats_rows = [
        {
            "period": "free_flow",
            "graph": graph_name,
            "origin_cell": 100001,
            "density_third": "sparse",
            "search_s": 0.01,
            "settled_nodes": 10,
            "graph_nodes": 2,
            "graph_edges": 1,
            "graph_memory_bytes": 100,
        }
        for graph_name in ("full_network", "local_grid", "combined_car")
    ]
    for name in (
        "own_origins.parquet",
        "block5_origins.parquet",
        "block5_transit_origins.parquet",
    ):
        pq.write_table(pa.Table.from_pylist(stats_rows), interim / name)
    connectors = pa.table({"cell_id": [100001], "node_id": [10]})
    for name in ("connectors.parquet", "connectors_block5.parquet"):
        pq.write_table(connectors, base / name)
    graph = csr_from_indexed_edges(
        "combined_car",
        np.array([1, 2], dtype=np.int64),
        np.array([0]),
        np.array([1]),
        {"time_s": np.array([1.0])},
        reference_mass_kg=74,
        bike_mass_kg=15,
    )
    for name in ("combined_car.npz", "combined_car_block5.npz"):
        save_graph(graph, base / "graph" / name)

    report_path = gridgraph_compare.run_combined_car_compare_report(tmp_path)
    report = report_path.read_text(encoding="utf-8")
    assert "| own_cell | combined_car |" in report
    assert "| block5 | combined_car |" in report
    assert "| block5_transit | combined_car |" in report
    assert "Ref missed (n)" in report
    assert "| own_cell | 4 | 3 | 6 |" in report
    assert "| block5 | 8 | 3 | 8 |" in report
    assert "| block5_transit | 9 | 6 | 12 |" in report


def test_combined_worst_pairs_rank_only_common_reach_by_absolute_difference(
    tmp_path,
):
    from mobgrid.layers import gridgraph_compare

    path = tmp_path / "pairs.parquet"
    rows = [
        {
            "period": "free_flow",
            "graph": "combined_car",
            "origin_cell": 100001,
            "destination_cell": 100002,
            "density_third": "sparse",
            "straight_m": 1000.0,
            "reference_time_s": 3590.0,
            "comparison_time_s": float("nan"),
            "reference_reached": True,
            "comparison_reached": False,
            "origin_outside_scc": False,
            "destination_outside_scc": False,
        },
        {
            "period": "free_flow",
            "graph": "combined_car",
            "origin_cell": 100001,
            "destination_cell": 100003,
            "density_third": "sparse",
            "straight_m": 2000.0,
            "reference_time_s": 600.0,
            "comparison_time_s": 1100.0,
            "reference_reached": True,
            "comparison_reached": True,
            "origin_outside_scc": False,
            "destination_outside_scc": False,
        },
        {
            "period": "free_flow",
            "graph": "combined_car",
            "origin_cell": 100001,
            "destination_cell": 100004,
            "density_third": "sparse",
            "straight_m": 3000.0,
            "reference_time_s": 400.0,
            "comparison_time_s": 650.0,
            "reference_reached": True,
            "comparison_reached": True,
            "origin_outside_scc": False,
            "destination_outside_scc": False,
        },
        {
            "period": "free_flow",
            "graph": "combined_car",
            "origin_cell": 100001,
            "destination_cell": 100005,
            "density_third": "sparse",
            "straight_m": 4000.0,
            "reference_time_s": float("nan"),
            "comparison_time_s": 1800.0,
            "reference_reached": False,
            "comparison_reached": True,
            "origin_outside_scc": False,
            "destination_outside_scc": False,
        },
        {
            "period": "am_school_term_weekday",
            "graph": "combined_car",
            "origin_cell": 100001,
            "destination_cell": 100006,
            "density_third": "sparse",
            "straight_m": 5000.0,
            "reference_time_s": 100.0,
            "comparison_time_s": 900.0,
            "reference_reached": True,
            "comparison_reached": True,
            "origin_outside_scc": False,
            "destination_outside_scc": False,
        },
    ]
    pq.write_table(pa.Table.from_pylist(
        rows, schema=gridgraph_compare._COMBINED_PAIR_SCHEMA
    ), path)

    worst = gridgraph_compare._combined_worst_pairs(path)

    assert [row[1] for row in worst] == [100003, 100004]
    assert [row[2:4] for row in worst] == [(600.0, 1100.0), (400.0, 650.0)]


def test_combined_report_counts_missing_and_scc():
    graph = csr_from_indexed_edges(
        "combined_car", np.arange(3, dtype=np.int64),
        np.array([0]), np.array([1]), {"time_s": np.array([1.0])},
        reference_mass_kg=74, bike_mass_kg=15,
    )
    nodes = pa.table({
        "index": [0, 1, 2], "kind": ["cell", "cell", "trunk"],
        "cell_id": pa.array([100001, 100002, None], type=pa.int64()),
        "node_id": pa.array([None, None, 7], type=pa.int64()),
    })
    outside = nodes.slice(1)
    connectors = pa.table({
        "direction": ["entry", "exit"], "attach_method": ["own_cell", "neighbour_cell"],
        "time_ff_s": [10.0, 30.0],
    })
    missing = pa.table({
        "node_id": [123], "direction": ["entry"], "reason": ["unreached_within_cutoff"],
    })
    text = "\n".join(
        _render_combined_report(connectors, missing, graph, nodes, outside)
    )
    assert "| entry | own_cell | 1 |" in text
    assert "| exit | neighbour_cell | 1 |" in text
    assert "| 12.0 | 20.0 | 28.0 |" in text
    assert "| 123 | entry | unreached_within_cutoff |" in text
    assert "50.0%" in text
    assert "Trunk nodes outside" in text


def test_bridge_report_counts_recovered_directions_and_scc():
    bridges = pa.table({
        "from_node_id": [12, 14], "to_node_id": [13, 15],
        "time_ff_s": [10.0, 30.0], "classes": [["trunk"], ["service", "residential"]],
    })
    missing = pa.table({
        "node_id": [12, 13, 16], "direction": ["exit", "entry", "entry"],
        "reason": ["unreached"] * 3,
    })
    connectors = pa.table({"node_id": [11]})
    boundaries = pa.table({
        "node_id": [11, 12, 13, 14, 15, 16], "is_boundary": [True] * 6,
    })
    nodes = pa.table({
        "cell_id": pa.array([1, 2, None, None], type=pa.int64()),
        "node_id": pa.array([None, None, 11, 12], type=pa.int64()),
    })
    before, after = nodes.slice(1, 2), nodes.slice(3, 1)
    population = [
        ("Before", "Gironde", 1, 42.0, 0), ("After", "Halo", 1, None, 1)
    ]
    text = "\n".join(trunk._render_bridge_report(
        bridges, connectors, missing, boundaries, nodes, before, after, population
    ))
    assert "| service | 1 |" in text
    assert "| trunk | 1 |" in text
    assert "| other | 1 |" in text
    assert "| 12.0 | 20.0 | 28.0 |" in text
    assert "| 16 | entry | unreached |" in text
    assert "Boundary nodes without any connector or bridge: 16" in text
    assert "| Before | 1 / 2 (50.0%) | 1 / 2 (50.0%) |" in text
    assert "| After | Halo | 1 | n/a | 1 |" in text


def test_outside_population_counts_missing_and_zero(tmp_path, monkeypatch):
    population = tmp_path / "population.parquet"
    pq.write_table(pa.table({
        "cell_id": [1, 2], "individuals": [0.0, 42.0],
    }), population)
    before = pa.table({"cell_id": pa.array([1, 2, 3, None], type=pa.int64())})
    after = before.slice(2, 1)
    monkeypatch.setattr(trunk, "_scope_case", lambda *args: "'Gironde'")
    with duckdb.connect() as connection:
        connection.execute("CREATE TEMP TABLE _trunk_boundary AS SELECT 1 AS geom")
        result = trunk._outside_population(connection, before, after, population, 1000)
    assert ("Before", "Gironde", 3, 42.0, 1) in result
    assert ("After", "Gironde", 1, None, 1) in result
    assert ("After", "Halo", 0, 0.0, 0) in result


def test_trunk_report_includes_combined_section(tmp_path, monkeypatch):
    inputs = _write_inputs(tmp_path, [
        _edge(1, 1, 2, "motorway"), _edge(2, 3, 1, "residential"),
        _edge(3, 2, 4, "residential"),
    ])
    _, _, _, links, nodes = _build(inputs)
    pq.write_table(links, inputs.links)
    pq.write_table(nodes, inputs.trunk_nodes)
    costs = {
        "time_ff_s": 1.0, "distance_m": 10.0, "energy_kj": 0.1,
        **{f"time_{name}_s": 2.0 for name in _PERIODS},
    }
    connectors = pa.Table.from_pylist([
        {"cell_id": 100001, "node_id": 1, "direction": "entry",
         "attach_method": "own_cell", **costs},
        {"cell_id": 100002, "node_id": 2, "direction": "exit",
         "attach_method": "own_cell", **costs},
    ])
    pq.write_table(connectors, tmp_path / "connectors.parquet")
    pq.write_table(pa.table({
        "node_id": pa.array([], type=pa.int64()),
        "direction": pa.array([], type=pa.string()),
        "reason": pa.array([], type=pa.string()),
    }), tmp_path / "unreached.parquet")
    grid = pa.Table.from_pylist([
        {"from_cell": 100002, "to_cell": 100001, **costs}
    ]).drop(["energy_kj"])
    graph, combined_nodes, outside = _make_combined_graph(
        pa.table({"cell_id": [100001, 100002]}), nodes, grid, links, connectors,
        energy_kj_per_s=0.1, reference_mass_kg=74, bike_mass_kg=15,
    )
    save_graph(graph, tmp_path / "graph" / "combined.npz")
    pq.write_table(combined_nodes, tmp_path / "combined_nodes.parquet")
    pq.write_table(outside, tmp_path / "outside.parquet")
    pq.write_table(outside, tmp_path / "before.parquet")
    pq.write_table(pa.table({
        "from_node_id": pa.array([], type=pa.int64()),
        "to_node_id": pa.array([], type=pa.int64()),
        "time_ff_s": pa.array([], type=pa.float32()),
        "classes": pa.array([], type=pa.list_(pa.string())),
    }), tmp_path / "bridges.parquet")
    pq.write_table(pa.table({
        "cell_id": [100001, 100002], "individuals": [10.0, 20.0]
    }), tmp_path / "population_2021.parquet")
    (tmp_path / "boundary.parquet").touch()
    logs = tmp_path / "logs"
    logs.mkdir()
    (logs / "2026-01-01_trunk_2021_pilot_summary.md").write_text(
        "- total: 1.000 s\n", encoding="utf-8"
    )
    settings = SimpleNamespace(
        car_grid_gironde_boundary_path="boundary.parquet",
        trunk_connectors_pattern="connectors.parquet",
        trunk_connector_unreached_pattern="unreached.parquet",
        trunk_bridges_pattern="bridges.parquet",
        combined_car_graph_pattern="combined.npz",
        combined_car_nodes_pattern="combined_nodes.parquet",
        combined_car_outside_pattern="outside.parquet",
        combined_car_before_bridges_outside_pattern="before.parquet",
        trunk_report_path="report.md", car_grid_log_directory="logs",
        car_grid_resolution_m=1000,
    )
    monkeypatch.setattr(trunk, "_inputs", lambda *args: (
        inputs, SimpleNamespace(gridgraph=settings)
    ))
    monkeypatch.setattr(trunk, "_scope_case", lambda *args: "'Gironde'")
    monkeypatch.setattr(trunk, "load_origins_config", lambda *args: SimpleNamespace(
        report=SimpleNamespace(output_directory=str(tmp_path)),
        downscale=SimpleNamespace(output_1km_pattern="population_{year}.parquet"),
    ))

    def report_scope(connection, paths, boundary, resolution):
        connection.execute("CREATE TEMP TABLE _trunk_boundary AS SELECT 1 AS geom")
        connection.execute("""
            CREATE TEMP TABLE _report_car_edges AS
            SELECT e.edge_key, e.highway, c.length_m,
                   CASE WHEN e.highway='motorway' THEN 'trunk'
                        ELSE 'car_local' END AS layer, 'Gironde' AS scope
            FROM read_parquet(?) e JOIN read_parquet(?) c USING (edge_key)
        """, [str(paths.split_edges), str(paths.split_costs)])
        connection.execute("""
            CREATE TEMP TABLE _report_trunk_nodes AS
            SELECT *, 'Gironde' AS scope FROM read_parquet(?)
        """, [str(paths.trunk_nodes)])
        connection.execute("""
            CREATE TEMP TABLE _report_links AS
            SELECT *, 'Gironde' AS from_scope, 'Gironde' AS to_scope
            FROM read_parquet(?)
        """, [str(paths.links)])

    monkeypatch.setattr(trunk, "_report_scope", report_scope)
    path = trunk.run_trunk_report(2021, "pilot", root=tmp_path)
    text = path.read_text(encoding="utf-8")
    assert "## Connectors and combined car graph" in text
    assert "| entry | own_cell | 1 |" in text
    assert "100.0%" in text


def _write_inputs(tmp_path, rows):
    base = tmp_path
    split = base / "_split"
    split.mkdir()
    edge_keys = []
    for index, row in enumerate(rows):
        row.setdefault("edge_key", f"{row['way_id']}:0:car:f")
        row.setdefault("mode", "car")
        row.setdefault("motorroad", False)
        row.setdefault("lanes", None)
        row.setdefault("lanes_bus", None)
        row.setdefault("lanes_psv", None)
        row.setdefault("is_urban", False)
        row.setdefault("length_m", 100.0 + index)
        row.setdefault("time_ff_s", 10.0 + index)
        row.setdefault("cell_1km_id", 0)
        edge_keys.append(row["edge_key"])

    edges = pa.Table.from_pylist(
        [
            {
                key: row[key]
                for key in (
                    "edge_key",
                    "way_id",
                    "from_node_id",
                    "to_node_id",
                    "highway",
                    "motorroad",
                    "lanes",
                    "lanes_bus",
                    "lanes_psv",
                    "cell_1km_id",
                    "mode",
                )
            }
            for row in rows
        ]
    )
    costs = pa.table(
        {
            "edge_key": edge_keys,
            "length_m": [row["length_m"] for row in rows],
            "car_time_s": [row["time_ff_s"] for row in rows],
        }
    )
    pq.write_table(edges, split / "edges.parquet")
    pq.write_table(costs, split / "edge_costs.parquet")

    car_costs = pa.table(
        {
            "edge_key": edge_keys,
            "time_s": [row["time_ff_s"] for row in rows],
            "is_urban": [row["is_urban"] for row in rows],
        }
    )
    pq.write_table(car_costs, base / "car_costs.parquet")
    period_costs = {}
    for name in _PERIODS:
        path = base / f"{name}.parquet"
        factor = {
            period: 1.1 + i / 100
            for i, period in enumerate(_PERIODS)
        }[name]
        pq.write_table(
            pa.table(
                {
                    "edge_key": edge_keys,
                    "time_s": [row["time_ff_s"] * factor for row in rows],
                }
            ),
            path,
        )
        period_costs[name] = path

    node_ids = sorted(
        {
            node_id
            for row in rows
            for node_id in (row["from_node_id"], row["to_node_id"])
        }
    )
    tag_values = []
    for node_id in node_ids:
        tags = {}
        for row in rows:
            if row["from_node_id"] == node_id or row["to_node_id"] == node_id:
                tags.update(row.get("node_tags", {}).get(node_id, {}))
        tag_values.append(list(tags.items()))
    tags_type = pa.map_(pa.string(), pa.string())
    nodes = pa.table(
        {
            "node_id": pa.array(node_ids, type=pa.int64()),
            "x": pa.array([500.0 + i for i in range(len(node_ids))]),
            "y": pa.array([600.0 + i for i in range(len(node_ids))]),
            "tags": pa.array(tag_values, type=tags_type),
        }
    )
    pq.write_table(nodes, base / "nodes.parquet")
    pq.write_table(
        pa.table(
            {
                "node_id": pa.array([], type=pa.int64()),
                "x": pa.array([], type=pa.float64()),
                "y": pa.array([], type=pa.float64()),
                "tags": pa.array([], type=tags_type),
            }
        ),
        split / "nodes_car.parquet",
    )
    return TrunkInputs(
        base=base,
        split_edges=split / "edges.parquet",
        split_costs=split / "edge_costs.parquet",
        split_nodes=split / "nodes_car.parquet",
        nodes=base / "nodes.parquet",
        car_costs=base / "car_costs.parquet",
        period_costs=period_costs,
        links=base / "trunk_links.parquet",
        trunk_nodes=base / "trunk_nodes.parquet",
        checkpoint=base / ".trunk.checkpoint.json",
    )


def _build(inputs, resolution_m=1000, *, allow_empty=False):
    with duckdb.connect() as connection:
        stats, edges, nodes = _prepare_car_edges(
            connection,
            inputs,
            period_names=_PERIODS,
            capacities=_CAPACITIES,
            resolution_m=resolution_m,
            allow_empty=allow_empty,
        )
    links, kept_nodes = _make_links(
        edges,
        nodes,
        period_names=_PERIODS,
        energy_kj_per_s=0.1,
    )
    return stats, edges, nodes, links, kept_nodes


def _edge(
    way_id,
    source,
    target,
    highway,
    *,
    motorroad=False,
    lanes=None,
    is_urban=False,
    length=100.0,
    time=10.0,
):
    return {
        "way_id": way_id,
        "from_node_id": source,
        "to_node_id": target,
        "highway": highway,
        "motorroad": motorroad,
        "lanes": lanes,
        "is_urban": is_urban,
        "length_m": length,
        "time_ff_s": time,
    }


def test_area_without_trunk_produces_empty_typed_layers(tmp_path):
    inputs = _write_inputs(tmp_path, [_edge(1, 1, 2, "residential")])
    stats, _, _, links, nodes = _build(inputs, allow_empty=True)
    assert stats[4] == 0
    assert links.num_rows == 0
    assert nodes.num_rows == 0
    assert links.schema.field("from_node_id").type == pa.int64()


def test_car_local_and_trunk_partition_every_car_edge_and_kilometre(tmp_path):
    rows = [
        _edge(1, 1, 2, "motorway", lanes="2"),
        _edge(2, 3, 4, "motorway_link", lanes="1"),
        _edge(3, 5, 6, "trunk_link", lanes="1"),
        _edge(4, 7, 8, "trunk", motorroad=True, lanes="2"),
        _edge(5, 9, 10, "primary", motorroad=True, lanes="2"),
        _edge(6, 11, 12, "trunk", lanes="2"),
        _edge(7, 13, 14, "primary", lanes="2"),
        _edge(8, 15, 16, "residential", lanes="2"),
    ]
    inputs = _write_inputs(tmp_path, rows)

    stats, edges, _, links, _ = _build(inputs)

    car_count, car_length, local_count, local_length, trunk_count, trunk_length = stats
    assert car_count == 8
    assert local_count == 3
    assert trunk_count == 5
    assert set(edges.column("way_id").to_pylist()) == {1, 2, 3, 4, 5}
    assert local_count + trunk_count == car_count
    np.testing.assert_allclose(local_length + trunk_length, car_length)
    np.testing.assert_allclose(
        sum(links.column("distance_m").to_pylist()),
        sum(row["length_m"] for row in rows if row["highway"] in {
            "motorway", "motorway_link", "trunk_link"
        } or row["motorroad"]),
    )


def test_report_partition_columns_match_layers():
    motorway = ("Gironde", "motorway", 2, 300.0, 0, 0.0, 2, 300.0)
    residential = ("Gironde", "residential", 1, 100.0, 1, 100.0, 0, 0.0)
    assert _format_partition_row(motorway) == (
        "| Gironde | motorway | 2 | 0.300 | 0 | 0.000 | 2 | 0.300 | PASS |"
    )
    assert _format_partition_row(residential) == (
        "| Gironde | residential | 1 | 0.100 | 1 | 0.100 | 0 | 0.000 | PASS |"
    )


def test_two_carriageways_contract_ramps_and_sum_all_costs(tmp_path):
    rows = [
        _edge(1, 1, 2, "motorway", lanes="2", is_urban=True, length=100, time=10),
        _edge(2, 2, 3, "motorway", lanes="3", length=120, time=12),
        _edge(3, 10, 11, "motorway", lanes="2", length=200, time=20),
        _edge(4, 11, 12, "motorway", lanes="3", length=220, time=22),
        _edge(5, 100, 1, "residential", length=30, time=4),
        _edge(6, 3, 101, "residential", length=40, time=5),
        _edge(7, 200, 10, "residential", length=50, time=6),
        _edge(8, 12, 201, "residential", length=60, time=7),
        _edge(9, 30, 32, "motorway", lanes="2"),
        _edge(10, 32, 30, "motorway", lanes="2"),
        _edge(11, 300, 30, "residential", length=70, time=8),
        _edge(12, 30, 301, "residential", length=80, time=9),
    ]
    inputs = _write_inputs(tmp_path, rows)

    stats, _, _, links, nodes = _build(inputs)

    assert stats[0] == 12
    assert stats[2] == 6
    assert stats[4] == 6
    ramp_kinds = {
        int(node): kind
        for node, kind, is_boundary in zip(
            nodes.column("node_id").to_pylist(),
            nodes.column("kind").to_pylist(),
            nodes.column("is_boundary").to_pylist(),
        )
        if is_boundary
    }
    assert ramp_kinds == {
        1: "entry",
        3: "exit",
        10: "entry",
        12: "exit",
        30: "both",
    }
    assert 1 in nodes.column("node_id").to_pylist()
    assert not {2, 11, 32} & set(nodes.column("node_id").to_pylist())

    trunk_rows = [row for row in rows if row["highway"] == "motorway"]
    for name, value in (
        ("distance_m", sum(row["length_m"] for row in trunk_rows)),
        ("time_ff_s", sum(row["time_ff_s"] for row in trunk_rows)),
        ("energy_kj", sum(row["time_ff_s"] * 0.1 for row in trunk_rows)),
    ):
        np.testing.assert_allclose(
            sum(links.column(name).to_pylist()), value, rtol=1e-6
        )
    for index, period in enumerate(_PERIODS):
        np.testing.assert_allclose(
            sum(links.column(f"time_{period}_s").to_pylist()),
            sum(row["time_ff_s"] * (1.1 + index / 100) for row in trunk_rows),
            rtol=1e-6,
        )

    first_link = next(
        index
        for index, (source, target) in enumerate(
            zip(
                links.column("from_node_id").to_pylist(),
                links.column("to_node_id").to_pylist(),
            )
        )
        if source == 1 and target == 3
    )
    assert links.column("n_edges")[first_link].as_py() == 2
    assert links.column("lanes_min")[first_link].as_py() == 2
    assert links.column("lanes_max")[first_link].as_py() == 3
    assert links.column("capacity_vph")[first_link].as_py() == 3600
    assert links.column("classes")[first_link].as_py() == ["motorway"]
    assert links.column("main_class")[first_link].as_py() == "motorway"
    assert nodes.column("cell_1km_id").to_pylist() == [0, 0, 0, 0, 0]


def test_interchange_and_traffic_signal_nodes_are_kept(tmp_path):
    rows = [
        _edge(1, 1, 2, "motorway"),
        _edge(2, 2, 3, "motorway"),
        _edge(3, 2, 4, "motorway_link"),
        _edge(4, 4, 5, "motorway_link"),
    ]
    rows[2]["node_tags"] = {4: {"highway": "traffic_signals"}}
    inputs = _write_inputs(tmp_path, rows)

    _, _, _, links, nodes = _build(inputs)

    kept = set(nodes.column("node_id").to_pylist())
    assert {2, 4}.issubset(kept)
    assert any(
        source == 2 and target == 4 and count == 1
        for source, target, count in zip(
            links.column("from_node_id").to_pylist(),
            links.column("to_node_id").to_pylist(),
            links.column("n_edges").to_pylist(),
        )
    )


def test_weak_component_report_uses_directed_link_lengths():
    count, largest_km = _weak_component_stats(
        np.asarray([1, 2, 8], dtype=np.int64),
        np.asarray([2, 3, 9], dtype=np.int64),
        np.asarray([100.0, 200.0, 300.0], dtype=np.float64),
    )

    assert count == 2
    assert largest_km == 0.3

