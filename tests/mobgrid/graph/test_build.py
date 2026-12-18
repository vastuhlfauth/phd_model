from types import SimpleNamespace
from typing import TypedDict

import duckdb
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from mobgrid.graph import build as graph_build
from mobgrid.graph.build import build_graphs, main, write_graph_report
from mobgrid.graph.csr import load_graph


class GraphWeights(TypedDict):
    reference_mass_kg: float
    bike_mass_kg: float
    car_energy_kj_per_s: float


def _pilot_inputs(tmp_path):
    edges = []
    costs = []
    edge_number = 0
    for mode in ("car", "bike", "foot"):
        for source, target in ((1, 2), (2, 1), (2, 3), (3, 2), (3, 4), (4, 3)):
            edge_number += 1
            edge_key = f"{mode}-{edge_number}"
            edges.append(
                {
                    "edge_key": edge_key,
                    "mode": mode,
                    "from_node_id": source,
                    "to_node_id": target,
                    "way_id": 1,
                    "highway": "residential",
                    "motorroad": False,
                    "length_m": 10.0,
                    "climb_m": 1.0,
                }
            )
            costs.append(
                {
                    "edge_key": edge_key,
                    "length_m": 10.0,
                    "car_time_s": 1.0,
                    "walk_time_s": 2.0,
                    "walk_energy_kj": 3.0,
                    "bike_time_s": 1.5,
                    "bike_energy_kj": 1.39,
                    "bike_energy_per_kg_kj_per_kg": 0.01,
                    "bike_energy_drag_kj": 0.2,
                    "bike_pedalling_energy_kj": 0.3,
                    "climb_m": 1.0,
                    "separated_length_m": 4.0,
                    "is_urban": True,
                    "speed_limit_bucket": "30-50",
                }
            )
    edges_path = tmp_path / "edges.parquet"
    costs_path = tmp_path / "edge_costs.parquet"
    nodes_path = tmp_path / "nodes.parquet"
    pq.write_table(pa.Table.from_pylist(edges), edges_path)
    pq.write_table(pa.Table.from_pylist(costs), costs_path)
    pq.write_table(
        pa.table(
            {
                "node_id": pa.array([1, 2, 3, 4], type=pa.int64()),
                "tags": pa.array(
                    [[], [], [("highway", "traffic_signals")], []],
                    type=pa.map_(pa.string(), pa.string()),
                ),
            }
        ),
        nodes_path,
    )
    return edges_path, costs_path, nodes_path


def test_build_graphs_saves_each_mode_and_kept_nodes(tmp_path):
    edges_path, costs_path, nodes_path = _pilot_inputs(tmp_path)
    output = tmp_path / "graph"
    with duckdb.connect() as connection:
        result = build_graphs(
            connection,
            edges_path,
            costs_path,
            nodes_path,
            output,
            reference_mass_kg=74.0,
            bike_mass_kg=15.0,
            car_energy_kj_per_s=0.1,
        )

    assert [summary.mode for summary in result.modes] == [
        "car", "bike", "foot", "car_local"
    ]
    for summary in result.modes:
        assert (output / f"{summary.mode}.npz").is_file()
        assert (summary.nodes_before_contraction, summary.edges_before_contraction) == (
            4,
            6,
        )
        assert (summary.nodes_after_contraction, summary.edges_after_contraction) == (
            3,
            4,
        )
        graph = load_graph(output / f"{summary.mode}.npz")
        np.testing.assert_array_equal(graph.node_ids, [1, 3, 4])
        assert graph.indices.dtype == np.int32
        assert graph.indptr.dtype == np.int64

    bike = load_graph(output / "bike.npz")
    np.testing.assert_allclose(bike.weights["time_s"], [3.0, 3.0, 1.5, 1.5])
    np.testing.assert_allclose(bike.weights["energy_kj"], [2.78, 2.78, 1.39, 1.39])
    assert bike.weights["separated_length_m"].sum() == 24.0
    np.testing.assert_allclose(
        bike.weights["bike_energy_per_kg_kj_per_kg"].sum(),
        0.06,
    )
    car = load_graph(output / "car.npz")
    assert set(car.road_classes) == {"residential"}
    assert set(car.speed_buckets) == {"30-50"}
    assert car.weights["time_s"].sum() == 6.0


def test_car_local_build_keeps_points_without_changing_other_graph_bytes(
    tmp_path, monkeypatch
):
    edges, costs, nodes = _pilot_inputs(tmp_path)
    points = tmp_path / "points_1000m.parquet"
    pq.write_table(pa.table({"node_id": [2], "bike_node_id": [1]}), points)
    kwargs: GraphWeights = {
        "reference_mass_kg": 74.0,
        "bike_mass_kg": 15.0,
        "car_energy_kj_per_s": 0.1,
    }
    with duckdb.connect() as connection:
        original_modes = graph_build.GRAPH_MODES
        monkeypatch.setattr(graph_build, "GRAPH_MODES", ("car", "bike", "foot"))
        build_graphs(connection, edges, costs, nodes, tmp_path / "before",
                     points_1000m=points, **kwargs)
        monkeypatch.setattr(graph_build, "GRAPH_MODES", original_modes)
        build_graphs(connection, edges, costs, nodes, tmp_path / "after",
                     points_1000m=points, **kwargs)
    for mode in ("car", "bike", "foot"):
        assert (tmp_path / "before" / f"{mode}.npz").read_bytes() == (
            tmp_path / "after" / f"{mode}.npz"
        ).read_bytes()
    local = load_graph(tmp_path / "after" / "car_local.npz")
    assert 2 in local.node_ids


def test_car_local_keeps_boundary_nodes_and_lists_nodes_outside_scc(tmp_path):
    edges, costs, nodes = _pilot_inputs(tmp_path)
    trunk_nodes = tmp_path / "trunk_nodes.parquet"
    pq.write_table(
        pa.table({
            "node_id": pa.array([2, 999, 1], type=pa.int64()),
            "is_boundary": [True, True, False],
        }),
        trunk_nodes,
    )
    kwargs: GraphWeights = {
        "reference_mass_kg": 74.0,
        "bike_mass_kg": 15.0,
        "car_energy_kj_per_s": 0.1,
    }
    with duckdb.connect() as connection:
        build_graphs(connection, edges, costs, nodes, tmp_path / "default", **kwargs)
        result = build_graphs(
            connection, edges, costs, nodes, tmp_path / "trunk",
            trunk_nodes=trunk_nodes, **kwargs,
        )
    assert 2 not in load_graph(tmp_path / "default" / "car_local.npz").node_ids
    assert 2 in load_graph(tmp_path / "trunk" / "car_local.npz").node_ids
    assert result.trunk_nodes_outside_scc == (999,)
    report = tmp_path / "report.md"
    report.write_text("# Report\n", encoding="utf-8")
    write_graph_report(report, result, state=2021, area="pilot")
    assert "999" in report.read_text(encoding="utf-8")
    for mode in ("car", "bike", "foot"):
        assert (tmp_path / "default" / f"{mode}.npz").read_bytes() == (
            tmp_path / "trunk" / f"{mode}.npz"
        ).read_bytes()


def test_car_local_rejects_points_outside_its_largest_component(tmp_path):
    edges, costs, nodes = _pilot_inputs(tmp_path)
    rows = pq.read_table(edges).to_pylist()
    for row in rows:
        if row["mode"] == "car" and 2 in (row["from_node_id"], row["to_node_id"]):
            row["motorroad"] = True
    pq.write_table(pa.Table.from_pylist(rows), edges)
    points = tmp_path / "points_1000m.parquet"
    pq.write_table(pa.table({"node_id": [2], "bike_node_id": [1]}), points)
    with duckdb.connect() as connection:
        with pytest.raises(ValueError, match="car_local graph is missing"):
            build_graphs(
                connection, edges, costs, nodes, tmp_path / "graph",
                reference_mass_kg=74.0, bike_mass_kg=15.0,
                car_energy_kj_per_s=0.1, points_1000m=points,
            )
    assert not list((tmp_path / "graph").glob("*.npz"))


def test_contraction_stops_at_class_and_bucket_changes(tmp_path):
    edges_path, costs_path, nodes_path = _pilot_inputs(tmp_path)
    edges = pq.read_table(edges_path).to_pylist()
    costs = pq.read_table(costs_path).to_pylist()
    for edge, cost in zip(edges, costs, strict=True):
        if edge["mode"] == "car" and 3 in (edge["from_node_id"], edge["to_node_id"]):
            edge["highway"] = "primary"
        if edge["mode"] == "car" and 4 in (edge["from_node_id"], edge["to_node_id"]):
            cost["speed_limit_bucket"] = "50-80"
    pq.write_table(pa.Table.from_pylist(edges), edges_path)
    pq.write_table(pa.Table.from_pylist(costs), costs_path)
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
        )
    graph = load_graph(tmp_path / "graph" / "car.npz")
    for edge_index in range(len(graph.indices)):
        start, end = graph.member_offsets[edge_index : edge_index + 2]
        members = graph.member_edge_rows[start:end]
        source = np.searchsorted(graph.indptr, edge_index, side="right") - 1
        current = graph.node_ids[source]
        for member in members:
            assert current == edges[member]["from_node_id"]
            current = edges[member]["to_node_id"]
        assert current == graph.node_ids[graph.indices[edge_index]]
        assert graph.weights["time_s"][edge_index] == np.float32(
            sum(costs[member]["car_time_s"] for member in members)
        )
        assert {edges[i]["highway"] for i in members} == {
            graph.road_classes[graph.road_class_ids[edge_index]]
        }
        assert {costs[i]["speed_limit_bucket"] for i in members} == {
            graph.speed_buckets[graph.speed_bucket_ids[edge_index]]
        }


def test_graph_report_replaces_previous_graph_section(tmp_path):
    edges_path, costs_path, nodes_path = _pilot_inputs(tmp_path)
    report = tmp_path / "step06_osm_pilot.md"
    report.write_text("# Pilot\n\n## Existing section\n\nKeep me.\n", encoding="utf-8")
    with duckdb.connect() as connection:
        result = build_graphs(
            connection,
            edges_path,
            costs_path,
            nodes_path,
            tmp_path / "graph",
            reference_mass_kg=74.0,
            bike_mass_kg=15.0,
            car_energy_kj_per_s=0.1,
        )

    write_graph_report(report, result, state=2021, area="pilot")
    write_graph_report(report, result, state=2021, area="pilot")

    text = report.read_text(encoding="utf-8")
    assert "Keep me." in text
    assert text.count("## Graph build") == 1
    assert "| car | 4 | 6 | 3 | 4 |" in text
    assert "Memory" in text
    assert "contraction" in text


def test_build_cli_can_skip_report_for_area_graphs(tmp_path, monkeypatch):
    config = tmp_path / "config"
    config.mkdir()
    pilot_config = config / "pilot.yaml"
    energy_config = config / "energy.yaml"
    pilot_config.write_text("synthetic: true\n", encoding="utf-8")
    energy_config.write_text("synthetic: true\n", encoding="utf-8")
    monkeypatch.setattr(
        graph_build, "load_pilot_config",
        lambda _: SimpleNamespace(years=(2021,), paths={"base": "data/base"}),
    )
    monkeypatch.setattr(
        graph_build, "load_energy_config",
        lambda _: SimpleNamespace(
            reference_mass_kg=74.0,
            bike=SimpleNamespace(bike_mass_kg=15.0),
            rate_set="compendium",
            activity_rates={
                "driving_free_flow": SimpleNamespace(compendium_net_met=1.0)
            },
        ),
    )
    base = tmp_path / "data" / "base" / "network" / "2021" / "national"
    base.mkdir(parents=True)
    _pilot_inputs(base)
    assert main([
        "--state", "2021", "--area", "national", "--no-report",
        "--pilot-config", str(pilot_config), "--energy-config", str(energy_config),
    ]) == 0
    assert (base / "graph" / "car_local.npz").is_file()
    assert not (tmp_path / "docs").exists()


def test_build_cli_uses_configured_base_and_updates_pilot_report(
    tmp_path,
    monkeypatch,
    capsys,
):
    root = tmp_path
    pilot_config = root / "config" / "pilot.yaml"
    energy_config = root / "config" / "energy.yaml"
    pilot_config.parent.mkdir()
    pilot_config.write_text("synthetic: true\n", encoding="utf-8")
    energy_config.write_text("synthetic: true\n", encoding="utf-8")
    pilot = SimpleNamespace(years=(2021,), paths={"base": "data/base"})
    energy = SimpleNamespace(
        reference_mass_kg=74.0,
        bike=SimpleNamespace(bike_mass_kg=15.0),
        rate_set="compendium",
        activity_rates={"driving_free_flow": SimpleNamespace(compendium_net_met=1.0)},
    )
    monkeypatch.setattr("mobgrid.graph.build.load_pilot_config", lambda _: pilot)
    monkeypatch.setattr("mobgrid.graph.build.load_energy_config", lambda _: energy)
    base = root / "data" / "base" / "network" / "2021" / "pilot"
    base.mkdir(parents=True)
    _pilot_inputs(base)
    report = root / "docs" / "data" / "step06_osm_pilot.md"
    report.parent.mkdir(parents=True)
    report.write_text("# Synthetic pilot\n", encoding="utf-8")

    assert (
        main(
            [
                "--state",
                "2021",
                "--area",
                "pilot",
                "--pilot-config",
                str(pilot_config),
                "--energy-config",
                str(energy_config),
            ]
        )
        == 0
    )

    assert (base / "graph" / "car.npz").is_file()
    assert "## Graph build" in report.read_text(encoding="utf-8")
    assert "Wrote " in capsys.readouterr().out
    points_1000 = tmp_path / "points_1000m.parquet"
    points_200 = tmp_path / "points_200m.parquet"
    trunk_nodes = tmp_path / "trunk_nodes.parquet"
    pq.write_table(pa.table({"node_id": [1], "bike_node_id": [2]}), points_1000)
    pq.write_table(pa.table({"node_id": [2]}), points_200)
    pq.write_table(pa.table({"node_id": [2], "is_boundary": [True]}), trunk_nodes)
    assert main(
        [
            "--state",
            "2021",
            "--area",
            "pilot",
            "--pilot-config",
            str(pilot_config),
            "--energy-config",
            str(energy_config),
            "--points-200m",
            str(points_200),
            "--points-1000m",
            str(points_1000),
            "--trunk-nodes",
            str(trunk_nodes),
        ]
    ) == 0
    assert 2 not in load_graph(base / "graph" / "car.npz").node_ids
    assert 2 in load_graph(base / "graph" / "bike.npz").node_ids
    assert 2 in load_graph(base / "graph" / "foot.npz").node_ids
    assert 2 in load_graph(base / "graph" / "car_local.npz").node_ids


def test_build_keeps_mode_specific_point_nodes_and_default_is_unchanged(tmp_path):
    edges, costs, nodes = _pilot_inputs(tmp_path)
    points_1000 = tmp_path / "points_1000m.parquet"
    points_200 = tmp_path / "points_200m.parquet"
    pq.write_table(pa.table({"node_id": [2], "bike_node_id": [1]}), points_1000)
    pq.write_table(pa.table({"node_id": [2]}), points_200)
    kwargs: GraphWeights = {
        "reference_mass_kg": 74.0,
        "bike_mass_kg": 15.0,
        "car_energy_kj_per_s": 0.1,
    }
    with duckdb.connect() as connection:
        build_graphs(connection, edges, costs, nodes, tmp_path / "default", **kwargs)
        build_graphs(
            connection,
            edges,
            costs,
            nodes,
            tmp_path / "explicit_none",
            points_200m=None,
            points_1000m=None,
            **kwargs,
        )
        build_graphs(
            connection,
            edges,
            costs,
            nodes,
            tmp_path / "points",
            points_200m=points_200,
            points_1000m=points_1000,
            **kwargs,
        )
    for mode in ("car", "bike", "foot"):
        assert (
            (tmp_path / "default" / f"{mode}.npz").read_bytes()
            == (tmp_path / "explicit_none" / f"{mode}.npz").read_bytes()
        )
        with (
            np.load(tmp_path / "default" / f"{mode}.npz") as baseline,
            np.load(tmp_path / "explicit_none" / f"{mode}.npz") as unchanged,
        ):
            assert set(baseline.files) == set(unchanged.files)
            for name in baseline.files:
                np.testing.assert_array_equal(baseline[name], unchanged[name])
    np.testing.assert_array_equal(
        load_graph(tmp_path / "points" / "car.npz").node_ids, [1, 2, 3, 4]
    )
    np.testing.assert_array_equal(
        load_graph(tmp_path / "points" / "bike.npz").node_ids, [1, 3, 4]
    )
    np.testing.assert_array_equal(
        load_graph(tmp_path / "points" / "foot.npz").node_ids, [1, 2, 3, 4]
    )


def test_point_nodes_ignore_null_car_node_for_bike_only_transit(tmp_path):
    points = tmp_path / "points.parquet"
    pq.write_table(
        pa.table({
            "node_id": pa.array([None, -11], type=pa.int64()),
            "bike_node_id": pa.array([-10, -11], type=pa.int64()),
        }),
        points,
    )

    np.testing.assert_array_equal(
        graph_build._read_point_nodes(points, "node_id", allow_null=True), [-11]
    )
    np.testing.assert_array_equal(
        graph_build._read_point_nodes(
            points, "bike_node_id", allow_null=True
        ), [-11, -10]
    )


def test_build_rejects_missing_point_without_replacing_existing_graphs(tmp_path):
    edges, costs, nodes = _pilot_inputs(tmp_path)
    points_1000 = tmp_path / "points_1000m.parquet"
    pq.write_table(pa.table({"node_id": [2], "bike_node_id": [999]}), points_1000)
    output = tmp_path / "graph"
    kwargs: GraphWeights = {
        "reference_mass_kg": 74.0,
        "bike_mass_kg": 15.0,
        "car_energy_kj_per_s": 0.1,
    }
    with duckdb.connect() as connection:
        build_graphs(connection, edges, costs, nodes, output, **kwargs)
        original = {p.name: p.read_bytes() for p in output.glob("*.npz")}
        with pytest.raises(ValueError, match="bike.*missing"):
            build_graphs(
                connection,
                edges,
                costs,
                nodes,
                output,
                points_1000m=points_1000,
                **kwargs,
            )
    assert {p.name: p.read_bytes() for p in output.glob("*.npz")} == original


def test_build_checks_saved_graph_before_replacement(tmp_path, monkeypatch):
    edges, costs, nodes = _pilot_inputs(tmp_path)
    points = tmp_path / "points_1000m.parquet"
    pq.write_table(pa.table({"node_id": [1], "bike_node_id": [2]}), points)
    output = tmp_path / "graph"
    kwargs: GraphWeights = {
        "reference_mass_kg": 74.0,
        "bike_mass_kg": 15.0,
        "car_energy_kj_per_s": 0.1,
    }
    with duckdb.connect() as connection:
        build_graphs(connection, edges, costs, nodes, output, **kwargs)
        original = {p.name: p.read_bytes() for p in output.glob("*.npz")}
        save = graph_build.save_graph

        def save_without_bike_points(graph, path):
            save(graph, path)
            if graph.mode == "bike":
                np.savez(path, node_ids=np.array([1], dtype=np.int64))

        monkeypatch.setattr(graph_build, "save_graph", save_without_bike_points)
        with pytest.raises(ValueError, match="bike.*saved"):
            build_graphs(
                connection, edges, costs, nodes, output, points_1000m=points, **kwargs
            )
    assert {p.name: p.read_bytes() for p in output.glob("*.npz")} == original
