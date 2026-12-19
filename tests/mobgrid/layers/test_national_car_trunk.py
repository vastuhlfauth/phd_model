import json
import shutil
from pathlib import Path
from types import SimpleNamespace

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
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
    configs = tmp_path / "config"
    configs.mkdir()
    for name in ("pilot.yaml", "network.yaml", "national_car.yaml"):
        shutil.copyfile(repo / "config" / name, configs / name)
    network = national_car_trunk.load_network_config(configs / "network.yaml")
    periods = tuple(sorted(network.gridgraph.car_grid_period_files))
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
        root = tmp_path / area
        (root / "config").mkdir(parents=True)
        shutil.copyfile(configs / "network.yaml", root / "config" / "network.yaml")
        base = root / "data" / "base"
        base.mkdir(parents=True)
        names = ["split_edges", "split_costs", "split_nodes", "nodes", "car_costs"]
        paths = {name: base / name for name in names}
        period_paths = {name: base / name for name in periods}
        for path in [*paths.values(), *period_paths.values(), base / "graph_marker"]:
            path.touch()
        (base / "car_peak_model.json").write_text(json.dumps({
            "status": "complete", "speed_fit": {"path": "fit"},
            "peak_model": {"path": "peak"}, "provisional": True,
        }), encoding="utf-8")
        source = SimpleNamespace(base=base, period_costs=period_paths, **paths)
        sources[root] = source
    monkeypatch.setattr(
        national_car_trunk, "_inputs",
        lambda root, state, area: (sources[root], network),
    )
    if scenario == "cap45":
        from mobgrid.layers import cap45_pipeline

        for area in ("d33", "d34"):
            marker = (
                tmp_path / area / "data" / "interim" / "network" / "2021"
                / "scenario=cap45" / ".cap45_layers.checkpoint.json"
            )
            marker.parent.mkdir(parents=True, exist_ok=True)
            marker.write_text("complete", encoding="utf-8")
        monkeypatch.setattr(
            cap45_pipeline, "validate_cap45_layers", lambda *args: None
        )
    first = national_car_trunk.produce(
        2021, root=tmp_path, scenario=scenario
    )
    assert first["status"] == "written"
    assert pq.ParquetFile(first["links"]).read()["time_ff_s"].to_pylist() == [5.0]
    assert national_car_trunk.produce(
        2021, root=tmp_path, scenario=scenario
    )["status"] == "skipped"
    metadata = tmp_path / "d34" / "data" / "base" / "car_peak_model.json"
    changed = json.loads(metadata.read_text(encoding="utf-8"))
    changed["provisional"] = False
    metadata.write_text(json.dumps(changed), encoding="utf-8")
    with pytest.raises(ValueError, match="model"):
        national_car_trunk.produce(2021, root=tmp_path)
