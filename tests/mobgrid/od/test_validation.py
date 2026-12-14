import numpy as np
import pytest
from mobgrid.graph.csr import csr_from_indexed_edges
from mobgrid.graph.dijkstra import SearchWorkspace, search
from mobgrid.od.compute import ProductInputs, TerminalValues
from mobgrid.od.validation import IntraCellReference, _compare_origin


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
        density_class_ids=np.full(4, 3, dtype=np.int8),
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
            "network_time_10s": 3,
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
            "network_time_10s": 6,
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


def test_validation_checks_terminal_legs_against_network_costs_and_brute_order():
    graph = csr_from_indexed_edges(
        "car",
        np.arange(3, dtype=np.int64),
        np.array([0, 0]),
        np.array([1, 2]),
        {
            "time_s": np.array([10, 30], dtype=np.float32),
            "time_ff_s": np.array([5, 90], dtype=np.float32),
            "distance_m": np.array([100, 300], dtype=np.float32),
            "energy_kj": np.zeros(2, dtype=np.float32),
        },
        reference_mass_kg=74,
        bike_mass_kg=15,
    )
    inputs = ProductInputs(
        node_to_cell=np.array([100, 200, 300]),
        recordable=np.ones(3, dtype=np.bool_),
        od_flags=np.array([False, True, True]),
        counts=np.array([[0], [1], [2]], dtype=np.float64),
        nearest_flags=np.array([[False], [True], [True]]),
        nearest_sizes=np.array([[0], [1], [1]], dtype=np.int64),
        nearest_types=("A",),
        required=np.array([1], dtype=np.int64),
        density_class_ids=np.full(3, 3, dtype=np.int8),
    )
    source_offset_s = 20.0
    result = search(
        graph,
        SearchWorkspace(graph, ("distance_m", "energy_kj", "time_ff_s")),
        np.array([0]),
        np.array([source_offset_s]),
        130.0,
        source_secondary=np.array([[0.0, 1.0, 0.0]]),
    )
    terminal = TerminalValues(
        source_time_s=np.array([20.0, 20.0, 20.0]),
        destination_time_s=np.array([0.0, 90.0, 0.0]),
        source_energy_kj=np.array([1.0, 1.0, 1.0]),
        destination_energy_kj=np.array([0.0, 5.0, 0.0]),
    )
    od_rows = [
        {
            "origin_cell": 100,
            "destination_cell": 200,
            "level": 1000,
            "time_10s": 12,
            "network_time_10s": 1,
            "distance_10m": 10,
            "energy_100j": 73,
        },
        {
            "origin_cell": 100,
            "destination_cell": 300,
            "level": 1000,
            "time_10s": 5,
            "network_time_10s": 3,
            "distance_10m": 30,
            "energy_100j": 31,
        },
    ]
    curves = [
        {"origin_cell": 100, "metric": "time", "type": "jobs", "bin": 0, "count": 2},
        {"origin_cell": 100, "metric": "time", "type": "jobs", "bin": 2, "count": 1},
        {
            "origin_cell": 100,
            "metric": "distance",
            "type": "jobs",
            "bin": 0,
            "count": 1,
        },
        {
            "origin_cell": 100,
            "metric": "distance",
            "type": "jobs",
            "bin": 1,
            "count": 2,
        },
        {
            "origin_cell": 100,
            "metric": "energy",
            "type": "jobs",
            "bin": 0,
            "count": 3,
        },
    ]
    nearest = [
        {
            "origin_cell": 100,
            "type": "A",
            "rank": 1,
            "destination_cell": 300,
            "time_10s": 5,
            "distance_10m": 30,
            "energy_100j": 31,
            "count": 1,
        },
        {
            "origin_cell": 100,
            "type": "A",
            "rank": 2,
            "destination_cell": 200,
            "time_10s": 12,
            "distance_10m": 10,
            "energy_100j": 73,
            "count": 1,
        },
    ]

    totals = _compare_origin(
        100,
        result,
        inputs.node_to_cell,
        inputs,
        ("jobs",),
        (60, 250, 10),
        1000,
        0.1,
        od_rows,
        curves,
        nearest,
        terminal=terminal,
        cutoff_s=130.0,
        source_offset_s=source_offset_s,
        driving_energy_params=(4.2, 8.0, 2.0),
    )
    assert totals == {"od_rows": 2, "curve_rows": 5, "nearest_rows": 2}


def test_validation_checks_intra_cell_self_row_and_recomputed_products():
    graph = csr_from_indexed_edges(
        "car",
        np.arange(2, dtype=np.int64),
        np.array([0]),
        np.array([1]),
        {
            "time_s": np.array([10], dtype=np.float32),
            "time_ff_s": np.array([5], dtype=np.float32),
            "distance_m": np.array([10], dtype=np.float32),
            "energy_kj": np.array([0], dtype=np.float32),
        },
        reference_mass_kg=74,
        bike_mass_kg=15,
    )
    inputs = ProductInputs(
        node_to_cell=np.array([100, 200]),
        recordable=np.ones(2, dtype=np.bool_),
        od_flags=np.array([False, True]),
        counts=np.array([[1], [2]], dtype=np.float64),
        nearest_flags=np.array([[True], [True]]),
        nearest_sizes=np.array([[1], [1]], dtype=np.int64),
        nearest_types=("A",),
        required=np.array([1], dtype=np.int64),
        density_class_ids=np.full(2, 3, dtype=np.int8),
    )
    terminal = TerminalValues(
        source_time_s=np.array([20.0, 20.0]),
        destination_time_s=np.array([30.0, 0.0]),
        source_energy_kj=np.array([1.0, 1.0]),
        destination_energy_kj=np.zeros(2),
    )
    result = search(
        graph,
        SearchWorkspace(graph, ("distance_m", "energy_kj", "time_ff_s")),
        np.array([0]),
        np.array([20.0]),
        130.0,
        source_secondary=np.array([[0.0, 1.0, 0.0]]),
    )
    od = [
        {
            "origin_cell": 100,
            "destination_cell": 200,
            "level": 1000,
            "time_10s": 3,
            "network_time_10s": 1,
            "distance_10m": 1,
            "energy_100j": 20,
        },
        {
            "origin_cell": 100,
            "destination_cell": 100,
            "level": 1000,
            "time_10s": 9,
            "network_time_10s": 4,
            "distance_10m": 10,
            "energy_100j": 50,
        },
    ]
    curves = [
        {"origin_cell": 100, "metric": "time", "type": "jobs", "bin": 0, "count": 2},
        {"origin_cell": 100, "metric": "time", "type": "jobs", "bin": 1, "count": 1},
        {
            "origin_cell": 100,
            "metric": "distance",
            "type": "jobs",
            "bin": 0,
            "count": 3,
        },
        {
            "origin_cell": 100,
            "metric": "energy",
            "type": "jobs",
            "bin": 0,
            "count": 3,
        },
    ]
    nearest = [
        {
            "origin_cell": 100,
            "type": "A",
            "rank": 1,
            "destination_cell": 200,
            "time_10s": 3,
            "distance_10m": 1,
            "energy_100j": 20,
            "count": 1,
        },
        {
            "origin_cell": 100,
            "type": "A",
            "rank": 2,
            "destination_cell": 100,
            "time_10s": 9,
            "distance_10m": 10,
            "energy_100j": 50,
            "count": 1,
        },
    ]

    totals = _compare_origin(
        100,
        result,
        inputs.node_to_cell,
        inputs,
        ("jobs",),
        (60, 250, 10),
        1000,
        0.1,
        od,
        curves,
        nearest,
        terminal=terminal,
        cutoff_s=130.0,
        source_offset_s=20.0,
        driving_energy_params=(6.0, 6.0, 2.0),
        origin_node=0,
        intra_cell=IntraCellReference(100, 40, 90, 5),
    )

    assert totals == {"od_rows": 2, "curve_rows": 4, "nearest_rows": 2}
