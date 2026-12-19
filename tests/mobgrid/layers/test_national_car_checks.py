import subprocess
import sys

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from mobgrid.graph.csr import csr_from_indexed_edges
from mobgrid.layers.national_car_checks import (
    _population_label,
    _read_area_layer,
    compare_area_graphs,
    compare_pairs,
    component_membership,
    sample_pairs,
)


def _graph(sources, targets, times, node_count=4):
    return csr_from_indexed_edges(
        "combined_car",
        np.arange(node_count, dtype=np.int64),
        np.array(sources),
        np.array(targets),
        {"time_s": np.array(times, dtype=np.float32)},
        reference_mass_kg=74,
        bike_mass_kg=0,
    )


def _nodes(count=4):
    return pa.table({
        "index": pa.array(np.arange(count), type=pa.int64()),
        "kind": ["cell"] * count,
        "cell_id": pa.array(np.arange(11, 11 + count), type=pa.int64()),
        "node_id": pa.nulls(count, type=pa.int64()),
    })


def test_components_preserve_isolated_and_directed_nodes():
    graph = _graph([0, 1, 2], [1, 0, 1], [1, 1, 1])
    members = component_membership(graph, _nodes()).to_pydict()
    components = members["component"]
    assert components[0] == components[1]
    assert len({components[0], components[2], components[3]}) == 3
    assert members["component_size"][0] == 2


def test_pair_comparison_flags_slower_and_missing_paths():
    pilot = _graph([0, 0, 0], [1, 2, 3], [10, 10, 10])
    national = _graph([0, 0], [1, 2], [9, 11])
    pairs = pa.table({
        "origin_cell": [11, 11, 11, 12], "destination_cell": [12, 13, 14, 11]
    })
    result = compare_pairs(pilot, _nodes(), national, _nodes(), pairs).to_pydict()
    assert result["pilot_time_s"] == [10, 10, 10, None]
    assert result["national_time_s"] == [9, 11, None, None]
    assert result["status"] == ["ok", "slower", "unreachable", "pilot_unreachable"]


def test_area_comparison_allows_only_shortcuts_that_leave_the_area():
    national = _graph(
        [0, 1, 0, 3], [1, 2, 3, 2], [5, 5, 1, 1]
    )
    nodes = _nodes()
    area = _graph([0, 1], [1, 2], [5, 5], node_count=3)
    area_nodes = _nodes(3)
    result = compare_area_graphs(
        area, area_nodes, national, nodes,
        np.array([11]), np.array([12, 13, 14]),
        weight="time_s",
        national_area_mask=np.array([True, True, True, False]),
    )
    assert result.pairs == 3
    assert result.area_reachable == 2
    assert result.national_reachable == 3
    assert result.same_time == 1
    assert result.faster_outside_area == 1
    assert result.slower == result.lost_reachability == 0
    assert result.different_time_inside_area == 0
    assert not result.failures


def test_area_comparison_detects_slower_and_unreachable_national_pairs():
    nodes = _nodes()
    slower = _graph([0], [1], [6])
    area = _graph([0], [1], [5], node_count=2)
    area_nodes = _nodes(2)
    result = compare_area_graphs(
        area, area_nodes, slower, nodes,
        np.array([11]), np.array([12]),
        weight="time_s",
        national_area_mask=np.array([True, True, False, False]),
    )
    assert result.slower == 1
    assert result.largest_slowdown_s == 1
    unreachable = _graph([], [], [])
    result = compare_area_graphs(
        area, area_nodes, unreachable, nodes,
        np.array([11]), np.array([12]),
        weight="time_s",
        national_area_mask=np.array([True, True, False, False]),
    )
    assert result.lost_reachability == 1


def test_area_layer_union_deduplicates_matching_overlap_and_rejects_conflicts(
    tmp_path,
):
    import duckdb

    left = tmp_path / "left.parquet"
    right = tmp_path / "right.parquet"
    schema = pa.schema([
        ("from_cell", pa.int64()),
        ("to_cell", pa.int64()),
        ("time_ff_s", pa.float32()),
        ("distance_m", pa.float32()),
    ])
    row = pa.Table.from_pylist(
        [{"from_cell": 11, "to_cell": 12, "time_ff_s": 5, "distance_m": 10}],
        schema=schema,
    )
    pq.write_table(row, left)
    pq.write_table(row, right)
    with duckdb.connect() as connection:
        result = _read_area_layer(
            connection, "grid", [left, right],
            ("from_cell", "to_cell", "time_ff_s", "distance_m"),
            ("from_cell", "to_cell"), ("time_ff_s", "distance_m"), "TRUE",
        )
    assert result.num_rows == 1
    pq.write_table(row.set_column(
        2, "time_ff_s", pa.array([6], type=pa.float32())
    ), right)
    with duckdb.connect() as connection, pytest.raises(ValueError, match="conflicting"):
        _read_area_layer(
            connection, "grid", [left, right],
            ("from_cell", "to_cell", "time_ff_s", "distance_m"),
            ("from_cell", "to_cell"), ("time_ff_s", "distance_m"), "TRUE",
        )


def test_component_population_suppression_boundary():
    assert _population_label(49.9) == "<50"
    assert _population_label(50) == "50.0"
    with pytest.raises(ValueError, match="finite"):
        _population_label(float("nan"))


def test_sample_pairs_are_reproducible_unique_and_restricted_to_shared_cells():
    pilot = _nodes()
    candidate = _nodes().slice(1)
    pairs = sample_pairs(pilot, candidate, origins=2, destinations=3).to_pydict()
    assert pairs["origin_cell"] == [12, 12, 12, 14, 14, 14]
    assert pairs["destination_cell"] == [12, 13, 14, 12, 13, 14]


def test_sample_pairs_runs_in_fresh_process():
    code = (
        "import pyarrow as pa; "
        "from mobgrid.layers.national_car_checks import sample_pairs; "
        "n=pa.table({'kind':['cell'],'cell_id':pa.array([1],type=pa.int64())}); "
        "assert len(sample_pairs(n,n,origins=1,destinations=1)) == 1"
    )
    subprocess.run([sys.executable, "-c", code], check=True)
