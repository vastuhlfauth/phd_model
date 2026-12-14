import duckdb
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
from mobgrid.graph.csr import csr_from_indexed_edges
from mobgrid.graph.dijkstra import SearchWorkspace, search
from mobgrid.od.compute import (
    RunPaths,
    _product_rows,
    _read_product_tables,
    _tile_names,
    build_product_inputs,
)
from mobgrid.od.products import SearchProducts


def test_product_inputs_include_unflagged_counts_and_exclude_transit_and_trunk():
    node_to_cell = np.array([100, 200, 300, -1], dtype=np.int64)
    recordable = np.array([True, False, True, False])
    destinations = pa.table(
        {
            "cell_id": [100, 200, 300, 400],
            "flags": [
                1 | (1 << 1),
                1 | (1 << 1) | (1 << 22),
                1 << 18,
                1,
            ],
        }
    )
    jobs = pa.table(
        {
            "cell_id": [100, 200, 300, 400],
            "jobs": [1.0, 5.0, 3.0, 10.0],
            "jobs_az": [1.0, 2.0, 0.0, 10.0],
        }
    )
    origins = pa.table(
        {"cell_id": [100, 200, 300, 400], "ind": [2.0, 3.0, 4.0, 10.0]}
    )
    services = pa.table(
        {
            "cell_id": [100, 200, 400],
            "group": ["A", "A", "A"],
            "count": [1, 2, 10],
        }
    )
    nature = pa.table(
        {
            "cell_id": [300, 400],
            "class": ["forest", "forest"],
            "access_points": [4, 10],
        }
    )

    products = build_product_inputs(
        node_to_cell,
        recordable,
        destinations,
        jobs,
        origins,
        services,
        nature,
        counted_types=("jobs", "jobs_az", "population"),
        service_groups=("A",),
        nature_classes=("forest",),
        service_k=(1,),
    )

    np.testing.assert_array_equal(products.od_flags, [True, False, False, False])
    np.testing.assert_array_equal(
        products.counts,
        [[1, 1, 2], [0, 0, 0], [3, 0, 4], [0, 0, 0]],
    )
    np.testing.assert_array_equal(
        products.nearest_flags,
        [[True, False], [False, False], [False, True], [False, False]],
    )
    np.testing.assert_array_equal(
        products.nearest_sizes,
        [[1, 0], [0, 0], [0, 4], [0, 0]],
    )
    np.testing.assert_array_equal(products.required, [1, 1])


def test_bike_od_rows_keep_separate_body_and_fixed_energy():
    graph = csr_from_indexed_edges(
        "bike",
        np.array([0, 1]),
        np.array([0]),
        np.array([1]),
        {
            "time_s": np.array([10], dtype=np.float32),
            "distance_m": np.array([100], dtype=np.float32),
            "energy_kj": np.array([5], dtype=np.float32),
            "energy_body_kj": np.array([3], dtype=np.float32),
            "energy_fixed_kj": np.array([2], dtype=np.float32),
        },
        reference_mass_kg=74,
        bike_mass_kg=15,
    )
    products = SearchProducts(
        np.array([False, True]),
        np.zeros((2, 1)),
        np.zeros((2, 0), dtype=np.bool_),
        np.zeros(0, dtype=np.int64),
        nearest_extra=2,
        bin_widths=(60, 250, 10),
        bin_counts=(1, 1, 1),
    )
    result = search(
        graph,
        SearchWorkspace(
            graph,
            ("distance_m", "energy_kj", "energy_body_kj", "energy_fixed_kj"),
        ),
        np.array([0]),
        np.array([0.0]),
        60,
        products=products,
    )

    od_rows, curve_rows, nearest_rows = _product_rows(
        100,
        products,
        result,
        np.array([100, 200]),
        ("jobs",),
        (),
        "bike",
        1000,
    )

    assert od_rows == [
        {
            "origin_cell": 100,
            "destination_cell": 200,
            "level": 1000,
            "time_s": 10.0,
            "distance_m": 100.0,
            "energy_kj": 5.0,
            "energy_body_kj": 3.0,
            "energy_fixed_kj": 2.0,
        }
    ]
    assert not curve_rows
    assert not nearest_rows


def test_origin_tiles_match_common_grid_tile_bounds():
    cells = np.array([5000 * 100_000 + 100, 5000 * 100_000 + 149])
    np.testing.assert_array_equal(
        _tile_names(cells, 50_000, 1000),
        ["N5000000E100000", "N5000000E100000"],
    )


def test_product_tables_are_filtered_to_graph_cells(tmp_path):
    tables = {
        "jobs": pa.table(
            {"cell_id": [10, 20], "jobs": [1.0, 2.0], "jobs_az": [1.0, 2.0]}
        ),
        "origins": pa.table({"cell_id": [10, 20], "ind": [3.0, 4.0]}),
        "destinations": pa.table(
            {
                "cell_id": [10, 20],
                "year": [2021, 2021],
                "scenario": ["baseline", "baseline"],
                "res": [1000, 1000],
                "flags": [1, 1],
            }
        ),
        "services": pa.table(
            {
                "cell_id": [10, 20],
                "group": ["A", "A"],
                "count": [1, 1],
            }
        ),
        "nature": pa.table(
            {
                "cell_id": [10, 20],
                "class": ["forest", "forest"],
                "access_points": [1, 1],
            }
        ),
    }
    files = {}
    for name, table in tables.items():
        files[name] = tmp_path / f"{name}.parquet"
        pq.write_table(table, files[name])
    paths = RunPaths(
        base=tmp_path,
        bike_edges=tmp_path / "bike-edges",
        bike_graph=tmp_path / "bike-graph",
        car_graph=tmp_path / "car-graph",
        car_nodes=tmp_path / "car-nodes",
        points=tmp_path / "points",
        boundary=tmp_path / "boundary",
        jobs=files["jobs"],
        origins=files["origins"],
        destinations=files["destinations"],
        services=files["services"],
        nature=files["nature"],
    )

    with duckdb.connect() as connection:
        products = _read_product_tables(
            connection,
            paths,
            2021,
            "baseline",
            ("jobs", "jobs_az", "population"),
            np.array([10]),
            1000,
        )

    for table in products:
        assert table.column("cell_id").to_pylist() == [10]
