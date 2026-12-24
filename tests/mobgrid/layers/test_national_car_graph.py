import shutil
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from mobgrid.graph.csr import load_graph
from mobgrid.graph.dijkstra import SearchWorkspace, search
from mobgrid.layers import national_car_graph
from mobgrid.layers.gridgraph import write_point_checkpoint
from mobgrid.layers.national_car_graph import (
    build_national_car_graph,
    filter_pilot_core,
    validate_unique_keys,
)
from shapely.geometry import box


def _costs(table, times):
    return table.append_column("time_ff_s", pa.array(times)).append_column(
        "time_am_school_term_weekday_s", pa.array(times)
    ).append_column("distance_m", pa.array(times))


def test_combines_grid_transit_trunk_connectors_and_bridges():
    points = pa.table({"cell_id": pa.array([11, 12], type=pa.int64())})
    transit = pa.table({"cell_id": pa.array([13], type=pa.int64())})
    nodes = pa.table({"node_id": pa.array([21, 22, 23], type=pa.int64())})
    grid = _costs(pa.table({"from_cell": [11], "to_cell": [13]}), [2.0])
    links = _costs(pa.table({"from_node_id": [21], "to_node_id": [22]}), [3.0])
    bridges = _costs(pa.table({"from_node_id": [22], "to_node_id": [23]}), [4.0])
    connectors = _costs(pa.table({
        "cell_id": [13, 12], "node_id": [21, 23],
        "direction": ["entry", "exit"],
    }), [1.0, 5.0])
    graph, mapping = build_national_car_graph(
        points, transit, nodes, grid, links, connectors, bridges,
        periods=("am_school_term_weekday",),
        reference_mass_kg=74, bike_mass_kg=11,
    )
    assert "energy_kj" not in graph.weights
    assert mapping.column("cell_id").to_pylist()[:3] == [11, 12, 13]
    workspace = SearchWorkspace(graph, ())
    result = search(
        graph, workspace, np.array([0], dtype=np.int32),
        np.array([0.0]), 100,
    )
    assert result.time_s[1] == 15
    duplicate_transit = pa.table({"cell_id": pa.array([11], type=pa.int64())})
    with pytest.raises(ValueError, match="duplicate"):
        build_national_car_graph(
            points, duplicate_transit, nodes, grid, links, connectors, bridges,
            periods=("am_school_term_weekday",),
            reference_mass_kg=74, bike_mass_kg=11,
        )
    invalid_grid = grid.set_column(
        grid.schema.get_field_index("to_cell"), "to_cell", pa.array([99])
    )
    with pytest.raises(ValueError, match="unknown graph node"):
        build_national_car_graph(
            points, transit, nodes, invalid_grid, links, connectors, bridges,
            periods=("am_school_term_weekday",),
            reference_mass_kg=74, bike_mass_kg=11,
        )


def test_assembly_rejects_duplicate_core_edges_and_connectors():
    with pytest.raises(ValueError, match="duplicate"):
        validate_unique_keys(
            pa.table({"from_cell": [1, 1], "to_cell": [2, 2]}),
            ("from_cell", "to_cell"),
        )
    with pytest.raises(ValueError, match="null"):
        validate_unique_keys(
            pa.table({"cell_id": [1], "node_id": [None], "direction": ["entry"]}),
            ("cell_id", "node_id", "direction"),
        )


def test_pilot_core_filters_grid_by_cell_and_connectors_by_ramp(tmp_path):
    boundary = tmp_path / "boundary.parquet"
    pq.write_table(pa.table({"geometry_wkb": [box(0, 0, 2000, 2000).wkb]}), boundary)
    grid = pa.table({"from_cell": [0, 2], "to_cell": [2, 0]})
    connectors = pa.table({"node_id": [10, 20], "cell_id": [2, 0]})
    bridges = pa.table({"from_node_id": [10, 20], "to_node_id": [20, 10]})
    nodes = pa.table({
        "node_id": [10, 20], "x": [500.0, 2500.0], "y": [500.0, 500.0]
    })
    filtered = filter_pilot_core(grid, connectors, bridges, nodes, boundary, 1000)
    assert filtered[0]["from_cell"].to_pylist() == [0]
    assert filtered[1]["node_id"].to_pylist() == [10]
    assert filtered[2]["from_node_id"].to_pylist() == [10]

@pytest.mark.parametrize("scenario", ["baseline", "cap45"])
def test_national_assembly_reads_core_layers_and_resumes(
    tmp_path, monkeypatch, scenario
):
    repo = Path(__file__).resolve().parents[3]
    input_root = tmp_path / "input"
    output_root = tmp_path / "output"
    configs = input_root / "config"
    configs.mkdir(parents=True)
    for name in (
        "pilot.yaml", "network.yaml", "energy.yaml", "national_car.yaml",
        "national_network.yaml",
    ):
        shutil.copyfile(repo / "config" / name, configs / name)
    monkeypatch.setattr(national_car_graph, "metropolitan_departments", lambda: ("33",))
    monkeypatch.setattr(national_car_graph, "resolve_area", lambda *args: None)
    monkeypatch.setattr(
        national_car_graph, "area_root", lambda *args: input_root / "area"
    )
    network = national_car_graph.load_network_config(configs / "network.yaml")
    settings = network.gridgraph
    files = national_car_graph.load_files(input_root)
    config = national_car_graph.load_config(input_root)
    input_national = input_root / "data" / "base" / "national" / "2021"
    output_national = output_root / "data" / "base" / "national" / "2021"
    target = (
        output_national if scenario == "baseline"
        else output_national / "scenario=cap45"
    )
    area_name = "national" if scenario == "baseline" else "scenario=cap45"
    base = (
        input_root / "area" / "data" / "base" / "network" / "2021" / area_name
    )
    interim = (
        input_root / "area" / "data" / "interim" / "network" / "2021" / area_name
    )
    input_national.mkdir(parents=True, exist_ok=True)
    target.mkdir(parents=True, exist_ok=True)
    base.mkdir(parents=True)
    interim.mkdir(parents=True)
    periods = tuple(sorted(network.national_car_periods))

    def layer(table, values):
        table = table.append_column("distance_m", pa.array(values, type=pa.float32()))
        table = table.append_column("time_ff_s", pa.array(values, type=pa.float32()))
        for period in periods:
            table = table.append_column(
                f"time_{period}_s", pa.array(values, type=pa.float32())
            )
        return table

    def write(path, table):
        pq.write_table(table, path)
        return path

    point_paths = [
        input_national / settings.points_200m_pattern,
        input_national / settings.points_1000m_pattern,
        input_national / settings.points_200m_dropped_pattern,
        input_national / settings.points_1000m_dropped_pattern,
    ]
    for path in point_paths:
        write(path, pa.table({"cell_id": [10], "node_id": [1]}))
    write_point_checkpoint(
        input_national / ".national_points.checkpoint.json", "p", point_paths
    )
    transit = write(input_national / files.transit_points_file, pa.table({
        "cell_id": [20], "node_id": [2],
    }))
    write_point_checkpoint(
        input_national / files.national_transit_checkpoint, "t", [transit]
    )
    bridges = write(target / files.national_bridges_file, layer(pa.table({
        "from_node_id": pa.array([], type=pa.int64()),
        "to_node_id": pa.array([], type=pa.int64()),
    }), []))
    write_point_checkpoint(target / files.national_bridges_checkpoint, "b", [bridges])
    links = write(target / config.trunk_links_file, layer(pa.table({
        "from_node_id": [100], "to_node_id": [101],
    }), [3.0]))
    trunk_nodes = write(target / config.trunk_nodes_file, pa.table({
        "node_id": [100, 101],
    }))
    write_point_checkpoint(
        target / config.trunk_checkpoint, "r", [links, trunk_nodes]
    )
    grid = write(base / settings.car_grid_edges_pattern, layer(pa.table({
        "from_cell": [10], "to_cell": [20],
    }), [2.0]))
    grid_outputs = [grid]
    for name in (settings.car_grid_splits_pattern, settings.car_grid_unreached_pattern):
        grid_outputs.append(write(base / name, pa.table({"dummy": [1]})))
    write_point_checkpoint(
        interim / settings.car_grid_checkpoint_pattern, "g", grid_outputs
    )
    connector = write(base / settings.trunk_connectors_block5_transit_pattern, layer(
        pa.table({"cell_id": [20, 10], "node_id": [100, 101],
                  "direction": ["entry", "exit"]}), [1.0, 4.0],
    ))
    unreachable = write(
        base / settings.trunk_connector_unreached_block5_transit_pattern,
        pa.table({"dummy": [1]}),
    )
    write_point_checkpoint(
        interim / settings.trunk_connector_checkpoint_block5_transit_pattern,
        "c", [connector, unreachable],
    )
    if scenario == "cap45":
        from mobgrid.layers import cap45_pipeline

        marker = interim / ".cap45_layers.checkpoint.json"
        marker.write_text("complete", encoding="utf-8")
        monkeypatch.setattr(
            cap45_pipeline, "validate_cap45_layers", lambda *args: None
        )
    result = national_car_graph.assemble(
        2021, root=output_root, input_root=input_root, scenario=scenario
    )
    assert result["status"] == "written"
    assert result["graph"].is_relative_to(output_root)
    assert not (input_national / config.graph_file).exists()
    graph = load_graph(result["graph"])
    workspace = SearchWorkspace(graph, ())
    found = search(graph, workspace, np.array([0], dtype=np.int32),
                   np.array([0.0]), 100)
    assert found.time_s[1] == 2.0
    assert national_car_graph.assemble(
        2021, root=output_root, input_root=input_root, scenario=scenario
    )["status"] == "skipped"
    if scenario == "cap45":
        national_car_graph.validate_cap45_national_graph(
            output_root, 2021, input_root=input_root
        )
        grid.write_bytes(b"changed")
        with pytest.raises(ValueError, match="stale"):
            national_car_graph.validate_cap45_national_graph(
                output_root, 2021, input_root=input_root
            )
