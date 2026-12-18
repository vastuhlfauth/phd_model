import numpy as np
import pyarrow as pa
import pytest
from mobgrid.graph.dijkstra import SearchWorkspace, search
from mobgrid.layers.national_car_graph import build_national_car_graph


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
