import json
import shutil
from pathlib import Path
from types import SimpleNamespace

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import yaml
from mobgrid.layers import national_car_trunk
from mobgrid.layers.national_car_trunk import contract_trunk, merge_parts


def _edges(times=(2.0, 3.0)):
    return pa.table({
        "edge_key": ["a", "b"],
        "from_node_id": pa.array([1, 2], type=pa.int64()),
        "to_node_id": pa.array([2, 3], type=pa.int64()),
        "distance_m": [20.0, 30.0],
        "time_ff_s": list(times),
        "time_am_s": [value * 2 for value in times],
        "lanes_per_direction": pa.array([2, 1], type=pa.int32()),
        "capacity_vph": [2000.0, 1000.0],
    })


def _nodes(boundaries=(True, False, True)):
    return pa.table({
        "node_id": pa.array([1, 2, 3], type=pa.int64()),
        "x": [1.0, 2.0, 3.0],
        "y": [4.0, 5.0, 6.0],
        "is_boundary": list(boundaries),
        "is_signal": [False, False, False],
    })


def test_contracts_deduplicated_national_edges_once():
    edges, nodes = merge_parts([_edges(), _edges()], [_nodes(), _nodes()])
    links, kept = contract_trunk(edges, nodes, periods=("am",))
    assert kept["node_id"].to_pylist() == [1, 3]
    assert links["from_node_id"].to_pylist() == [1]
    assert links["to_node_id"].to_pylist() == [3]
    assert links["time_ff_s"].to_pylist() == [5.0]
    assert links["time_am_s"].to_pylist() == [10.0]
    assert links["distance_m"].to_pylist() == [50.0]
    assert links["lanes_min"].to_pylist() == [1]
    assert "energy_kj" not in links.column_names


def test_duplicate_edges_with_conflicting_costs_are_rejected():
    with pytest.raises(ValueError, match="conflicting"):
        merge_parts([_edges(), _edges((4.0, 3.0))], [_nodes(), _nodes()])


def test_boundary_from_either_area_is_preserved():
    edges, nodes = merge_parts([_edges()], [_nodes(), _nodes((True, True, True))])
    links, kept = contract_trunk(edges, nodes, periods=("am",))
    assert kept["node_id"].to_pylist() == [1, 2, 3]
    assert links.num_rows == 2


@pytest.mark.parametrize("scenario", ["baseline", "cap45"])
def test_national_trunk_producer_checkpoints_area_parts(
    tmp_path, monkeypatch, scenario
):
    repo = Path(__file__).resolve().parents[3]
    input_root = tmp_path / "input"
    output_root = tmp_path / "output"
    configs = input_root / "config"
    configs.mkdir(parents=True)
    for name in ("pilot.yaml", "network.yaml", "national_car.yaml"):
        shutil.copyfile(repo / "config" / name, configs / name)
    network = national_car_trunk.load_network_config(configs / "network.yaml")
    periods = tuple(sorted(network.national_car_periods))
    edges = _edges().drop(["time_am_s"])
    for period in periods:
        edges = edges.append_column(f"time_{period}_s", pa.array([4.0, 6.0]))
    monkeypatch.setattr(
        national_car_trunk, "metropolitan_departments", lambda: ("33", "34")
    )
    monkeypatch.setattr(national_car_trunk, "resolve_area", lambda area, root: area)
    monkeypatch.setattr(
        national_car_trunk, "area_root", lambda area, root: root / area
    )
    monkeypatch.setattr(
        national_car_trunk, "_validate_area_graph",
        lambda base, settings: base / "graph_marker",
    )
    monkeypatch.setattr(
        national_car_trunk, "_prepare_car_edges",
        lambda *args, **kwargs: (None, edges, _nodes()),
    )
    sources = {}
    for area in ("d33", "d34"):
        area_root = input_root / area
        (area_root / "config").mkdir(parents=True)
        for name in ("pilot.yaml", "network.yaml", "national_car.yaml"):
            shutil.copyfile(configs / name, area_root / "config" / name)
        for area_name in ("national", "scenario=cap45"):
            base = area_root / "data" / "base" / "network" / "2021" / area_name
            base.mkdir(parents=True)
            paths = {
                "split_edges": base / "_split" / "edges.parquet",
                "split_costs": base / "_split" / "edge_costs.parquet",
                "split_nodes": base / "_split" / "nodes_car.parquet",
                "nodes": base / "nodes.parquet",
                "car_costs": base / "car_costs.parquet",
            }
            for path in paths.values():
                path.parent.mkdir(parents=True, exist_ok=True)
                path.touch()
            period_paths = {name: base / name for name in periods}
            for path in period_paths.values():
                path.touch()
            (base / "graph_marker").touch()
            (base / "car_peak_model.json").write_text(json.dumps({
                "status": "complete", "speed_fit": {"path": "fit"},
                "peak_model": {"path": "peak"}, "provisional": True,
            }), encoding="utf-8")
            sources[(area_root, area_name)] = SimpleNamespace(
                base=base, period_costs=period_paths, **paths
            )
    def area_inputs(root, state, area):
        return (
            sources[(root, area)],
            national_car_trunk.load_network_config(root / "config" / "network.yaml"),
        )

    monkeypatch.setattr(national_car_trunk, "_inputs", area_inputs)
    from mobgrid.layers import cap45_pipeline

    monkeypatch.setattr(
        cap45_pipeline, "validate_cap45_layers", lambda *args: None
    )
    for area in ("d33", "d34"):
        area_root = input_root / area
        for item_scenario, area_name in (
            ("baseline", "national"), ("cap45", "scenario=cap45")
        ):
            if item_scenario == "cap45":
                marker = (
                    area_root / "data" / "interim" / "network" / "2021"
                    / "scenario=cap45" / ".cap45_layers.checkpoint.json"
                )
                marker.parent.mkdir(parents=True, exist_ok=True)
                marker.write_text("complete", encoding="utf-8")
            part = national_car_trunk.prepare_area_part(
                area_root, 2021, area[1:], scenario=item_scenario
            )
            assert part["status"] == "written"
            source = sources[(area_root, area_name)]
            for split_path in (
                source.split_edges, source.split_costs, source.split_nodes
            ):
                split_path.unlink()

    first = national_car_trunk.produce(
        2021, root=output_root, input_root=input_root, scenario=scenario
    )
    assert first["status"] == "written"
    assert first["links"].is_relative_to(output_root)
    assert not (input_root / "data" / "base" / "national").exists()
    assert pq.ParquetFile(first["links"]).read()["time_ff_s"].to_pylist() == [5.0]
    assert national_car_trunk.produce(
        2021, root=output_root, input_root=input_root, scenario=scenario
    )["status"] == "skipped"
    area_name = "national" if scenario == "baseline" else "scenario=cap45"
    metadata = sources[(input_root / "d34", area_name)].base / "car_peak_model.json"
    changed = json.loads(metadata.read_text(encoding="utf-8"))
    changed["provisional"] = False
    metadata.write_text(json.dumps(changed), encoding="utf-8")
    area_root = input_root / "d34"
    area_config = area_root / "config" / "national_car.yaml"
    area_config.write_text(
        area_config.read_text(encoding="utf-8") + "\n", encoding="utf-8"
    )
    assert national_car_trunk.prepare_area_part(
        area_root, 2021, "34", scenario=scenario
    )["status"] == "skipped"
    with pytest.raises(ValueError, match="model"):
        national_car_trunk.produce(
            2021, root=output_root, input_root=input_root, scenario=scenario
        )

    network_path = area_root / "config" / "network.yaml"
    network_config = yaml.safe_load(network_path.read_text(encoding="utf-8"))
    network_config["gridgraph"]["capacity_per_lane_vph"]["motorway"]["rural"] += 1
    network_path.write_text(yaml.safe_dump(network_config), encoding="utf-8")
    with pytest.raises(
        national_car_trunk.StaleCleanedTrunkPartError,
        match="stale after split cleanup",
    ):
        national_car_trunk.prepare_area_part(
            area_root, 2021, "34", scenario=scenario
        )

    baseline_marker = sources[(area_root, "national")].base / "graph_marker"
    cap45_marker = (
        area_root / "data" / "interim" / "network" / "2021"
        / "scenario=cap45" / ".cap45_layers.checkpoint.json"
    )
    assert not baseline_marker.exists()
    assert not cap45_marker.exists()

    baseline_marker.touch()
    cap45_marker.touch()
    source = sources[(area_root, area_name)]
    for split_path in (
        source.split_edges, source.split_costs, source.split_nodes
    ):
        split_path.touch()
    assert national_car_trunk.prepare_area_part(
        area_root, 2021, "34", scenario=scenario
    )["status"] == "written"
