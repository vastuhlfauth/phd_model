import numpy as np
import pytest
from mobgrid.graph.csr import csr_from_indexed_edges
from mobgrid.graph.dijkstra import SearchWorkspace, search
from mobgrid.od.compute import ProductInputs
from mobgrid.od.validation import _compare_origin


def _plain_fixture():
    graph = csr_from_indexed_edges(
        "bike",
        np.arange(4, dtype=np.int64),
        np.array([0, 0, 1, 2]),
        np.array([1, 2, 3, 3]),
        {
            "time_s": np.array([30, 60, 30, 10], dtype=np.float32),
            "distance_m": np.array([100, 150, 100, 50], dtype=np.float32),
            "energy_kj": np.array([4, 5, 2, 1], dtype=np.float32),
            "energy_body_kj": np.array([3, 4, 1, 1], dtype=np.float32),
            "energy_fixed_kj": np.array([1, 1, 1, 0], dtype=np.float32),
        },
        reference_mass_kg=74,
        bike_mass_kg=15,
    )
    product_inputs = ProductInputs(
        node_to_cell=np.array([100, 200, 300, 400]),
        recordable=np.ones(4, dtype=np.bool_),
        od_flags=np.array([False, True, False, True]),
        counts=np.array([[0, 1], [2, 0], [3, 1], [4, 1]], dtype=np.float64),
        nearest_flags=np.array([[False], [False], [True], [True]]),
        nearest_sizes=np.array([[0], [0], [2], [2]], dtype=np.int64),
        nearest_types=("A",),
        required=np.array([1], dtype=np.int64),
    )
    result = search(
        graph,
        SearchWorkspace(
            graph,
            ("distance_m", "energy_kj", "energy_body_kj", "energy_fixed_kj"),
        ),
        np.array([0]),
        np.array([0.0]),
        120,
    )
    od_rows = [
        {
            "origin_cell": 100,
            "destination_cell": 200,
            "level": 1000,
            "time_10s": 3,
            "distance_10m": 10,
            "energy_100j": 40,
            "energy_body_100j": 30,
            "energy_fixed_100j": 10,
        },
        {
            "origin_cell": 100,
            "destination_cell": 400,
            "level": 1000,
            "time_10s": 6,
            "distance_10m": 20,
            "energy_100j": 60,
            "energy_body_100j": 40,
            "energy_fixed_100j": 20,
        },
    ]
    curve_rows = [
        {"origin_cell": 100, "metric": "time", "type": "jobs", "bin": 0, "count": 2},
        {"origin_cell": 100, "metric": "time", "type": "jobs", "bin": 1, "count": 7},
        {
            "origin_cell": 100,
            "metric": "time",
            "type": "population",
            "bin": 0,
            "count": 1,
        },
        {
            "origin_cell": 100,
            "metric": "time",
            "type": "population",
            "bin": 1,
            "count": 2,
        },
        {
            "origin_cell": 100,
            "metric": "distance",
            "type": "jobs",
            "bin": 0,
            "count": 9,
        },
        {
            "origin_cell": 100,
            "metric": "distance",
            "type": "population",
            "bin": 0,
            "count": 3,
        },
        {
            "origin_cell": 100,
            "metric": "energy",
            "type": "jobs",
            "bin": 0,
            "count": 9,
        },
        {
            "origin_cell": 100,
            "metric": "energy",
            "type": "population",
            "bin": 0,
            "count": 3,
        },
    ]
    nearest_rows = [
        {
            "origin_cell": 100,
            "type": "A",
            "rank": 1,
            "destination_cell": 300,
            "time_10s": 6,
            "distance_10m": 15,
            "energy_100j": 50,
            "count": 2,
        },
        {
            "origin_cell": 100,
            "type": "A",
            "rank": 3,
            "destination_cell": 400,
            "time_10s": 6,
            "distance_10m": 20,
            "energy_100j": 60,
            "count": 2,
        },
    ]
    return result, product_inputs, od_rows, curve_rows, nearest_rows


def test_stored_products_match_plain_search_and_equipment_count_ranks():
    result, inputs, od, curves, nearest = _plain_fixture()

    totals = _compare_origin(
        100,
        result,
        inputs.node_to_cell,
        inputs,
        ("jobs", "population"),
        (60, 250, 10),
        1000,
        0.1,
        od,
        curves,
        nearest,
    )

    assert totals == {"od_rows": 2, "curve_rows": 8, "nearest_rows": 2}


def test_validation_fails_on_a_curve_mismatch():
    result, inputs, od, curves, nearest = _plain_fixture()
    curves[0]["count"] = 1

    with pytest.raises(AssertionError, match="curve mismatch"):
        _compare_origin(
            100,
            result,
            inputs.node_to_cell,
            inputs,
            ("jobs", "population"),
            (60, 250, 10),
            1000,
            0.1,
            od,
            curves,
            nearest,
        )


def test_validation_fails_on_an_od_cost_mismatch():
    result, inputs, od, curves, nearest = _plain_fixture()
    od[0]["time_10s"] = 5

    with pytest.raises(AssertionError, match="time O-D cost mismatch"):
        _compare_origin(
            100,
            result,
            inputs.node_to_cell,
            inputs,
            ("jobs", "population"),
            (60, 250, 10),
            1000,
            0.1,
            od,
            curves,
            nearest,
        )


def test_validation_fails_on_a_nearest_rank_mismatch():
    result, inputs, od, curves, nearest = _plain_fixture()
    nearest[0]["rank"] = 2

    with pytest.raises(AssertionError, match="nearest ranking mismatch"):
        _compare_origin(
            100,
            result,
            inputs.node_to_cell,
            inputs,
            ("jobs", "population"),
            (60, 250, 10),
            1000,
            0.1,
            od,
            curves,
            nearest,
        )
