import numpy as np
import pytest
from mobgrid.graph.csr import csr_from_indexed_edges
from mobgrid.graph.dijkstra import SearchWorkspace, search
from mobgrid.od.products import AtlasProducts


@pytest.mark.parametrize(
    "values",
    [[[float("nan"), 1]], [[float("inf"), 1]], [[-0.1, 1]], [[0.5, 1.5]]],
)
def test_atlas_rejects_invalid_jobs_or_fractional_equipment(values):
    counts = np.asarray(values)
    with pytest.raises(ValueError, match="invalid atlas"):
        AtlasProducts(
            counts, counts > 0, np.array([0, 0]), np.array([], dtype=np.int64),
            np.array([], dtype=np.int64), nature_class_count=1,
            destination_time_s=np.zeros(1), thresholds_s=(900.0, 1800.0),
        )


def test_atlas_rejects_fractional_nature_site_ids():
    with pytest.raises(ValueError, match="atlas site"):
        AtlasProducts(
            np.zeros((1, 1)), np.zeros((1, 1), dtype=bool),
            np.array([0, 1]), np.array([0.5]), np.array([0]),
            nature_class_count=1, destination_time_s=np.zeros(1),
            thresholds_s=(900.0, 1800.0),
        )


def test_atlas_accumulates_counts_and_distinct_nature_sites_with_time_only():
    graph = csr_from_indexed_edges(
        "car",
        np.arange(4, dtype=np.int64),
        np.array([0, 0, 1, 2]),
        np.array([1, 2, 2, 3]),
        {"time_s": np.array([300, 900, 600, 900], dtype=np.float32)},
        reference_mass_kg=74,
        bike_mass_kg=15,
    )
    products = AtlasProducts(
        np.array([[2, 0], [3, 0], [0, 4], [0, 0]], dtype=np.int64),
        np.array([[True, False], [True, False], [False, True], [False, False]]),
        np.array([0, 1, 2, 3, 4], dtype=np.int64),
        np.array([0, 0, 1, 2], dtype=np.int64),
        np.array([0, 1, 1], dtype=np.int8),
        nature_class_count=2,
        destination_time_s=np.zeros(4, dtype=np.float64),
        thresholds_s=(900.0, 1800.0),
    )
    products.set_origin(0)
    result = search(
        graph,
        SearchWorkspace(graph, ()),
        np.array([0], dtype=np.int32),
        np.array([0.0]),
        1800.0,
        products=products,
    )

    assert result.count == 4
    assert result.secondary.shape == (4, 0)
    np.testing.assert_array_equal(products.counts_by_threshold, [[5, 5], [0, 4]])
    np.testing.assert_array_equal(products.nearest_times_s, [0.0, 900.0])
    np.testing.assert_array_equal(
        products.nature_counts_by_threshold, [[1, 1], [0, 1], [1, 2]]
    )
    np.testing.assert_array_equal(products.nature_nearest_times_s, [0.0, 900.0, 0.0])
    assert not hasattr(products, "curves")
    assert not hasattr(products, "od_nodes")

    products.set_origin(1)
    search(
        graph,
        SearchWorkspace(graph, ()),
        np.array([1], dtype=np.int32),
        np.array([0.0]),
        1800.0,
        products=products,
    )
    np.testing.assert_array_equal(products.nearest_times_s, [0.0, 600.0])
    np.testing.assert_array_equal(
        products.nature_counts_by_threshold, [[1, 1], [1, 2], [2, 3]]
    )


def test_atlas_rejects_secondary_weights():
    graph = csr_from_indexed_edges(
        "walk",
        np.arange(2, dtype=np.int64),
        np.array([0]),
        np.array([1]),
        {
            "time_s": np.array([60], dtype=np.float32),
            "distance_m": np.array([100], dtype=np.float32),
        },
        reference_mass_kg=74,
        bike_mass_kg=15,
    )
    products = AtlasProducts(
        np.zeros((2, 0)),
        np.zeros((2, 0), dtype=np.bool_),
        np.array([0, 0, 0]),
        np.empty(0, dtype=np.int64),
        np.empty(0, dtype=np.int8),
        nature_class_count=1,
        destination_time_s=np.zeros(2),
        thresholds_s=(900.0, 1800.0),
    )
    products.set_origin(0)
    with pytest.raises(ValueError, match="secondary weights"):
        search(
            graph,
            SearchWorkspace(graph, ("distance_m",)),
            np.array([0], dtype=np.int32),
            np.array([0.0]),
            1800.0,
            products=products,
        )
