import json
import os
import shutil
from dataclasses import replace
from types import SimpleNamespace

import duckdb
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import shapely
from landgrid.jobs.controls import load_jobs_config
from mobgrid.graph.csr import (
    bike_energy_for_mass,
    csr_from_indexed_edges,
    save_graph,
)
from mobgrid.graph.dijkstra import SearchWorkspace, search
from mobgrid.layers import gridgraph, gridgraph_compare
from mobgrid.layers.gridgraph import (
    check_graph_freshness,
    check_point_graph_membership,
    checkpoint_matches,
    choose_weight_source,
    foot_candidates,
    local_car_candidates,
    main,
    nearest_bike_nodes,
    point_fingerprint,
    prepare_premises_weights,
    reconcile_premises,
    select_representative_point,
    write_point_checkpoint,
)
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import dijkstra


def test_grid_car_rings_cover_all_24_offsets():
    rings = [
        gridgraph.grid_edge_ring(north, east)
        for north in range(-2, 3)
        for east in range(-2, 3)
        if (north, east) != (0, 0)
    ]
    assert {ring: rings.count(ring) for ring in set(rings)} == {
        "adjacent": 8, "knight": 8, "outer": 8,
    }
    with pytest.raises(ValueError):
        gridgraph.grid_edge_ring(0, 0)
    with pytest.raises(ValueError):
        gridgraph.grid_edge_ring(3, 0)


def test_configured_bike_cutoff_reaches_longer_detour():
    settings = gridgraph.load_network_config("config/network.yaml").gridgraph
    zeros = np.zeros(2)
    graph = csr_from_indexed_edges(
        "bike",
        np.array([10, 11, 12], dtype=np.int64),
        np.array([0, 0]), np.array([1, 2]),
        {
            "time_s": np.array([1000.0, 2401.0]),
            "distance_m": np.array([3500.0, 7000.0]),
            "energy_kj": zeros, "climb_m": zeros, "separated_length_m": zeros,
            "bike_energy_per_kg_kj_per_kg": zeros,
            "bike_energy_drag_kj": zeros, "bike_pedalling_energy_kj": zeros,
            "bike_energy_step_kj": zeros,
        },
        reference_mass_kg=74, bike_mass_kg=15,
    )
    points = pa.table({
        "cell_id": pa.array([0, 1, 2], type=pa.int64()),
        "bike_node_id": pa.array([10, 11, 12], type=pa.int64()),
        "x": [500.0, 1500.0, 2500.0],
        "y": [500.0, 500.0, 500.0],
    })
    origin = next(gridgraph.iter_bike_grid_paths(
        graph, points, settings.bike_grid_cutoff_s,
    ))
    assert settings.car_grid_cutoff_s == 2700
    assert settings.car_grid_stray_threshold is None
    assert settings.bike_grid_cutoff_s == 2400
    assert [row["to_cell"] for row in origin.edges] == [1]
    assert [row["to_cell"] for row in origin.unreached] == [2]


def test_transit_points_cover_empty_cells_and_allow_bike_only_rows(tmp_path):
    from shapely import to_wkb
    from shapely.geometry import LineString

    nodes = tmp_path / "nodes.parquet"
    existing_points = tmp_path / "existing_points.parquet"
    pq.write_table(
        pa.table({
            "node_id": pa.array([1, 2, 3, 4], type=pa.int64()),
            "x": [500.0, 4500.0, 500.0, 4500.0],
            "y": [500.0, 500.0, 1500.0, 1500.0],
        }),
        nodes,
    )
    pq.write_table(
        pa.table({
            "cell_id": pa.array([0, 4, 100000, 100004], type=pa.int64())
        }),
        existing_points,
    )
    edges = pa.Table.from_pylist([
        {
            "edge_key": "1:car:f",
            "way_id": 1,
            "segment_index": 0,
            "is_forward": True,
            "from_node_id": 1,
            "to_node_id": 2,
            "node_ids": [1, 2],
            "geometry_wkb": to_wkb(LineString([(500, 500), (4500, 500)])),
        },
        {
            "edge_key": "2:bike:f",
            "way_id": 2,
            "segment_index": 0,
            "is_forward": True,
            "from_node_id": 3,
            "to_node_id": 4,
            "node_ids": [3, 4],
            "geometry_wkb": to_wkb(LineString([(500, 1500), (4500, 1500)])),
        },
    ])
    with duckdb.connect() as connection:
        connection.execute("LOAD spatial")
        connection.register("_candidate_edges_car", edges.slice(0, 1))
        connection.register("_candidate_edges_bike", edges.slice(1, 1))
        transit = gridgraph._candidate_transit_points(
            connection,
            nodes,
            1000,
            existing_points,
        )

    rows = {row["cell_id"]: row for row in transit.to_pylist()}
    assert set(rows) == {1, 2, 3, 100001, 100002, 100003}
    assert [rows[cell]["node_id"] for cell in (1, 2, 3)] == [-2, -3, -4]
    assert [rows[cell]["node_id"] for cell in (100001, 100002, 100003)] == [
        None, None, None,
    ]
    assert [rows[cell]["bike_node_id"] for cell in (100001, 100002, 100003)] == [
        -100002, -100003, -100004,
    ]
    assert all(row["role"] == "transit" for row in rows.values())


@pytest.mark.parametrize("bike_one_way", [True, False])
@pytest.mark.parametrize("car_vertex", [True, False])
def test_transit_bike_reuses_car_road_split_metadata(
    tmp_path, bike_one_way, car_vertex
):
    """Section 4.2: nullable split fields belong to the selected bike road."""
    nodes = tmp_path / "nodes.parquet"
    existing_points = tmp_path / "existing_points.parquet"
    pq.write_table(pa.table({
        "node_id": [1, 2, 3, 4, 5, 6],
        "x": [500.0, 1600.0, 4500.0, 500.0, 1500.0, 4500.0],
        "y": [500.0, 500.0, 500.0, 600.0, 600.0, 600.0],
    }), nodes)
    pq.write_table(pa.table({"cell_id": [0, 2, 3, 4]}), existing_points)
    car_nodes = [1, 2, 3] if car_vertex else [1, 3]
    car_coordinates = (
        [(500, 500), (1600, 500), (4500, 500)]
        if car_vertex else [(500, 500), (4500, 500)]
    )
    car = {
        "edge_key": "2:0:car:f", "way_id": 2, "segment_index": 0,
        "is_forward": True, "from_node_id": 1, "to_node_id": 3,
        "node_ids": car_nodes,
        "geometry_wkb": shapely.to_wkb(shapely.LineString(car_coordinates)),
    }
    bike_on_car = dict(car, edge_key="2:0:bike:f")
    other_bike = {
        "edge_key": "1:0:bike:f", "way_id": 1, "segment_index": 0,
        "is_forward": True, "from_node_id": 4, "to_node_id": 6,
        "node_ids": [4, 5, 6],
        "geometry_wkb": shapely.to_wkb(
            shapely.LineString([(500, 600), (1500, 600), (4500, 600)])
        ),
    }
    reverse = dict(
        other_bike, edge_key="1:0:bike:r", is_forward=False,
        from_node_id=6, to_node_id=4, node_ids=[6, 5, 4],
        geometry_wkb=shapely.to_wkb(
            shapely.LineString([(4500, 600), (1500, 600), (500, 600)])
        ),
    )
    bike_edges = [bike_on_car, other_bike, reverse]
    if not bike_one_way:
        bike_edges.append(dict(
            bike_on_car, edge_key="2:0:bike:r", is_forward=False,
            from_node_id=3, to_node_id=1, node_ids=list(reversed(car_nodes)),
            geometry_wkb=shapely.to_wkb(
                shapely.LineString(list(reversed(car_coordinates)))
            ),
        ))
    with duckdb.connect() as connection:
        connection.execute("LOAD spatial")
        connection.register("_candidate_edges_car", pa.Table.from_pylist([car]))
        connection.register("_candidate_edges_bike", pa.Table.from_pylist(bike_edges))
        transit = gridgraph._candidate_transit_points(
            connection, nodes, 1000, existing_points,
        )

    [point] = transit.to_pylist()
    assert point["cell_id"] == 1
    assert point["bike_split_edge_key"] == "2:0:bike:f"
    assert point["bike_split_reverse_edge_key"] == (
        None if bike_one_way else "2:0:bike:r"
    )
    assert point["bike_split_vertex_index"] == (1 if car_vertex else None)
    assert point["bike_split_fraction"] == pytest.approx(point["split_fraction"])
    assert (point["bike_x"], point["bike_y"]) == (point["x"], point["y"])


def test_grid_comparison_pairs_exclude_transit_cells():
    origin, destination, transit = 100001, 100002, 100003
    result = gridgraph_compare.GridSearchResult(
        cells=np.asarray([destination, transit], dtype=np.int64),
        time_s=np.asarray([60.0, 20.0]),
        distance_m=np.asarray([1000.0, 500.0]),
        grid_edges=np.asarray([1.0, 1.0]),
        settled_nodes=3,
        search_seconds=0.01,
        graph_edges=2,
        graph_memory_bytes=128,
    )

    pairs = gridgraph_compare._comparison_pair_table(
        "car",
        gridgraph_compare.GridVariant(24, "keep_all"),
        origin,
        "sparse",
        np.asarray([destination], dtype=np.int64),
        np.asarray([60.0]),
        result,
        np.asarray([origin, destination], dtype=np.int64),
        np.asarray([500.0, 1500.0]),
        np.asarray([500.0, 500.0]),
    )

    assert pairs.column("destination_cell").to_pylist() == [destination]


def test_combined_comparison_pairs_exclude_transit_cells():
    origin, destination, transit = 100001, 100002, 100003
    result = gridgraph_compare._combined_pair_table(
        period="free_flow",
        graph_name="combined_car",
        origin_cell=origin,
        density_third="sparse",
        reference=gridgraph_compare.ReferenceSearchResult(
            np.asarray([destination, transit], dtype=np.int64),
            np.asarray([60.0, 20.0]),
            3,
            0.01,
        ),
        comparison=gridgraph_compare.ReferenceSearchResult(
            np.asarray([destination, transit], dtype=np.int64),
            np.asarray([70.0, 30.0]),
            3,
            0.01,
        ),
        point_cells=np.asarray([origin, destination], dtype=np.int64),
        point_x=np.asarray([500.0, 1500.0]),
        point_y=np.asarray([500.0, 500.0]),
        outside_cells=np.asarray([], dtype=np.int64),
    )

    assert result.column("destination_cell").to_pylist() == [destination]


def test_comparison_requires_grid_edges_to_cover_reference_cutoffs():
    settings = gridgraph.load_network_config("config/network.yaml").gridgraph
    gridgraph_compare._validate_edge_cutoffs(settings)
    with pytest.raises(ValueError, match="car grid-edge cutoff"):
        gridgraph_compare._validate_edge_cutoffs(
            settings.model_copy(update={"car_grid_cutoff_s": 600})
        )


def test_previous_grid_sizes_read_the_saved_keep_all_rows(tmp_path):
    report = tmp_path / "grid-report.md"
    report.write_text(
    "### Car runtime, graph size and overall error\n"
    "| Variant | Mean grid ms | Mean ref ms | Ratio | Settled | Ref | "
    "Grid edges | Grid memory |\n"
    "|---|---:|---:|---:|---:|---:|---:|---:|\n"
    "| n24_keep_all | 1 | 2 | 0.5 | 3 | 4 | 510882 | 21.040 |\n"
    "### Bike runtime, graph size and overall error\n"
    "| Variant | Mean grid ms | Mean ref ms | Ratio | Settled | Ref | "
    "Grid edges | Grid memory |\n"
    "|---|---:|---:|---:|---:|---:|---:|---:|\n"
    "| n24_keep_all | 1 | 2 | 0.5 | 3 | 4 | 504620 | 20.789 |\n",
    encoding="utf-8",
    )

    assert gridgraph_compare._previous_grid_graph_sizes(report) == {
        "car": (510882, 21.040),
        "bike": (504620, 20.789),
    }


def test_transit_point_counts_split_mode_and_gironde_scope(tmp_path):
    points = tmp_path / "points.parquet"
    boundary = tmp_path / "gironde.parquet"
    pq.write_table(pa.table({
        "cell_id": pa.array([0, 1, 100000, 100001, 2], type=pa.int64()),
        "node_id": pa.array([10, None, 12, 13, 14], type=pa.int64()),
        "bike_node_id": pa.array([None, 21, 22, None, 24], type=pa.int64()),
        "role": ["transit", "transit", "transit", "transit", "destination"],
    }), points)
    pq.write_table(pa.table({
        "geometry_wkb": [shapely.to_wkb(shapely.box(0, 0, 2000, 1000))],
    }), boundary)

    assert gridgraph_compare._transit_point_counts(
        points, boundary, 1000
    ) == {
        ("Gironde", "car-only"): 1,
        ("Gironde", "bike-only"): 1,
        ("halo", "car-only"): 1,
        ("halo", "both"): 1,
    }


def test_comparison_rejects_grid_edges_without_current_checkpoint(tmp_path):
    settings = gridgraph.load_network_config("config/network.yaml").gridgraph
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "pilot.yaml").write_text("pilot", encoding="utf-8")
    (tmp_path / "config" / "network.yaml").write_text("network", encoding="utf-8")
    base = tmp_path / "data" / "base" / "network" / "2021" / "pilot"
    for path in [
        base / "graph" / "car_local.npz",
        base / settings.points_1000m_pattern,
        base / "_split" / "edges.parquet",
        base / "_split" / "edge_costs.parquet",
        base / "edges.parquet",
        base / "edge_costs.parquet",
        *(base / name for name in settings.car_grid_period_files.values()),
    ]:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"input")
    pilot = SimpleNamespace(
        paths={"base": str(tmp_path / "data" / "base"),
               "interim": str(tmp_path / "data" / "interim")}
    )
    with pytest.raises(ValueError, match="car grid-edge outputs are stale"):
        gridgraph_compare._validate_edge_checkpoint(
            tmp_path, pilot, settings, 2021, "pilot", "car"
        )


@pytest.mark.parametrize(
    ("highway", "lanes", "one_way", "bus", "psv", "expected"),
    [
        ("residential", "4", True, None, None, 4),
        ("residential", "4", False, None, None, 2),
        ("residential", "3", False, None, None, 1),
        ("residential", None, False, None, None, 1),
        ("trunk", None, True, None, None, 2),
        ("primary", None, True, None, None, 2),
        ("secondary", None, True, None, None, 1),
        ("primary", "4", True, "1", "1", 2),
        ("primary", "2", True, "1", "1", 1),
    ],
)
def test_lanes_per_direction(
    highway, lanes, one_way, bus, psv, expected
):
    assert gridgraph.lanes_per_direction(
        highway, lanes, one_way, bus, psv
    ) == expected


def test_capacity_lookup_maps_links_and_urban_context():
    capacities = {
        "primary": {"urban": 900.0, "rural": 1600.0},
    }
    assert gridgraph.capacity_per_lane_vph(
        "primary_link", True, capacities
    ) == 900
    assert gridgraph.capacity_per_lane_vph(
        "primary", False, capacities
    ) == 1600
    assert gridgraph.edge_capacity_vph(
        "primary_link", "4", False, True, capacities
    ) == 1800
    with pytest.raises(ValueError, match="no configured capacity class"):
        gridgraph.capacity_per_lane_vph("motorway", True, capacities)


def test_stray_share_uses_edge_geometry_and_supercover():
    segment = shapely.LineString([(500, 500), (1500, 500)])
    direct = shapely.LineString([(500, 500), (1500, 500)])
    bridge_detour = shapely.LineString(
        [(500, 500), (500, 4500), (1500, 4500), (1500, 500)]
    )
    assert gridgraph.grid_stray_share(segment, [direct], [1000.0], 1000) == 0
    assert gridgraph.grid_stray_share(segment, [bridge_detour], [9000.0], 1000) \
        == pytest.approx(8 / 9)
    assert gridgraph.grid_stray_share(segment, [], [], 1000) == 0


def test_stray_supercover_includes_cells_touching_a_corner():
    segment = shapely.LineString([(500, 500), (1500, 1500)])
    path = shapely.LineString([(1100, 900), (1900, 900)])
    assert gridgraph.grid_stray_share(segment, [path], [800.0], 1000) == 0


def test_stray_threshold_is_strict_and_invalid_geometry_is_rejected():
    segment = shapely.LineString([(500, 500), (1500, 500)])
    boundary_path = shapely.LineString([(500, 500), (500, 1500)])
    assert gridgraph.grid_stray_share(segment, [boundary_path], [1000], 1000) == 0.5
    with pytest.raises(ValueError, match="geometry"):
        gridgraph.grid_stray_share(segment, [None], [1000], 1000)


def _comparison_fixture():
    points = pa.table({"cell_id": [0, 1, 2, 3]})
    edges = pa.table({
        "from_cell": [0, 0, 1, 1, 2],
        "to_cell": [1, 2, 2, 3, 3],
        "ring": ["adjacent", "outer", "adjacent", "outer", "adjacent"],
        "stray_share": [0.7, 0.5001, 0.1, 0.8, 0.5],
        "time_ff_s": [4.0, 8.0, 4.0, 8.0, 4.0],
        "time_s": [4.0, 8.0, 4.0, 8.0, 4.0],
        "distance_m": [1000.0, 2000.0, 1000.0, 2000.0, 1000.0],
    })
    return points, edges


def test_24_neighbour_grid_matches_neighbor_reference_and_overestimates_beyond():
    points, edges = _comparison_fixture()
    full_graph = csr_from_indexed_edges(
        "bike",
        np.array([10, 11, 12, 13], dtype=np.int64),
        np.array([0, 1, 2, 0]),
        np.array([1, 2, 3, 3]),
        {
            "time_s": np.array([4.0, 4.0, 4.0, 5.0]),
            "distance_m": np.full(4, 1000.0),
            "energy_kj": np.zeros(4),
            "climb_m": np.zeros(4),
            "separated_length_m": np.zeros(4),
            "bike_energy_per_kg_kj_per_kg": np.zeros(4),
            "bike_energy_drag_kj": np.zeros(4),
            "bike_pedalling_energy_kj": np.zeros(4),
            "bike_energy_step_kj": np.zeros(4),
        },
        reference_mass_kg=74,
        bike_mass_kg=15,
    )
    full_result = search(
        full_graph,
        SearchWorkspace(full_graph, ()),
        np.array([0]),
        np.array([0.0]),
        60,
        queue="heap",
    )
    grid_graph = gridgraph_compare.build_grid_graph(
        points,
        edges,
        "bike",
        gridgraph_compare.GridVariant(24, "keep_all"),
        reference_mass_kg=74,
        bike_mass_kg=15,
    )
    grid_result = gridgraph_compare.search_grid_graph(
        grid_graph,
        SearchWorkspace(grid_graph, ("distance_m", "grid_edges")),
        0,
        60,
    )
    grid_times = dict(zip(grid_result.cells, grid_result.time_s, strict=True))
    assert grid_times[1] == full_result.time_s[1]
    assert grid_times[2] == full_result.time_s[2]
    assert grid_times[3] > full_result.time_s[3]
    assert grid_result.grid_edges[grid_result.cells == 3][0] == 2


@pytest.mark.parametrize(
    ("neighbours", "expected_edges"),
    [(8, 3), (16, 3), (24, 5)],
)
def test_grid_neighbourhood_selects_configured_rings(neighbours, expected_edges):
    points, edges = _comparison_fixture()
    graph = gridgraph_compare.build_grid_graph(
        points,
        edges,
        "car",
        gridgraph_compare.GridVariant(neighbours, "keep_all"),
        reference_mass_kg=74,
        bike_mass_kg=15,
    )
    assert len(graph.indices) == expected_edges


def test_grid_stray_rules_drop_only_shares_above_their_threshold():
    points, edges = _comparison_fixture()
    variants = {
        "keep_all": gridgraph_compare.GridVariant(24, "keep_all"),
        "drop_gt_0.7": gridgraph_compare.GridVariant(24, "drop_threshold", 0.7),
        "drop_gt_0.5": gridgraph_compare.GridVariant(24, "drop_threshold", 0.5),
    }
    edge_counts = {
        name: len(
            gridgraph_compare.build_grid_graph(
                points,
                edges,
                "car",
                variant,
                reference_mass_kg=74,
                bike_mass_kg=15,
            ).indices
        )
        for name, variant in variants.items()
    }
    assert edge_counts == {"keep_all": 5, "drop_gt_0.7": 4, "drop_gt_0.5": 2}


def test_origin_sample_is_reproducible_and_balanced_by_population_third():
    candidates = pa.table({
        "cell_id": np.arange(12, dtype=np.int64),
        "individuals": np.arange(1, 13, dtype=np.float64),
    })
    first = gridgraph_compare.sample_origin_cells(
        candidates, sample_per_third=2, seed=17
    )
    second = gridgraph_compare.sample_origin_cells(
        candidates, sample_per_third=2, seed=17
    )
    assert first.equals(second)
    rows = first.to_pylist()
    populations = {
        label: [row["individuals"] for row in rows
                if row["density_third"] == label]
        for label in ("low", "middle", "high")
    }
    assert {label: len(values) for label, values in populations.items()} == {
        "low": 2, "middle": 2, "high": 2,
    }
    assert max(populations["low"]) <= 4
    assert min(populations["middle"]) >= 5
    assert max(populations["middle"]) <= 8
    assert min(populations["high"]) >= 9


def test_full_reference_search_returns_only_reached_point_cells():
    full_graph = csr_from_indexed_edges(
        "bike",
        np.array([10, 11, 12, 13], dtype=np.int64),
        np.array([0, 1, 2, 0]),
        np.array([1, 2, 3, 3]),
        {
            "time_s": np.array([4.0, 4.0, 4.0, 5.0]),
            "distance_m": np.ones(4),
            "energy_kj": np.zeros(4),
            "climb_m": np.zeros(4),
            "separated_length_m": np.zeros(4),
            "bike_energy_per_kg_kj_per_kg": np.zeros(4),
            "bike_energy_drag_kj": np.zeros(4),
            "bike_pedalling_energy_kj": np.zeros(4),
            "bike_energy_step_kj": np.zeros(4),
        },
        reference_mass_kg=74,
        bike_mass_kg=15,
    )
    result = gridgraph_compare.search_full_network(
        full_graph,
        SearchWorkspace(full_graph, ()),
        origin_cell=0,
        origin_node_index=0,
        point_cells=np.array([0, 1, 2, 3], dtype=np.int64),
        point_node_indices=np.array([0, 1, 2, 3], dtype=np.int32),
        cutoff_s=5,
    )
    assert result.cells.tolist() == [1, 3]
    assert result.time_s.tolist() == [4, 5]
    assert result.settled_nodes == 3


def test_comparison_metrics_match_hand_calculated_pairs():
    metrics = gridgraph_compare.pair_metrics(
        np.array([100.0, 200.0, 300.0, 400.0, np.nan]),
        np.array([110.0, np.nan, 450.0, 400.0, 50.0]),
        time_tolerances_min=(2.0, 5.0),
    )
    assert metrics.reference_pairs == 4
    assert metrics.grid_reached_pairs == 4
    assert metrics.common_pairs == 3
    assert metrics.bias == pytest.approx(0.2)
    assert metrics.median_abs_relative_error == pytest.approx(0.1)
    assert metrics.median_abs_error_min == pytest.approx(10 / 60)
    assert metrics.within_tolerance_share == {2.0: pytest.approx(2 / 3), 5.0: 1.0}
    assert metrics.reference_missed_share == pytest.approx(0.25)
    assert metrics.grid_extra_share == pytest.approx(0.25)
    assert metrics.calibration_factor == pytest.approx(1.2)
    assert metrics.calibrated_median_abs_relative_error == pytest.approx(1 / 6)


def test_straight_distance_bands_use_half_open_boundaries():
    distances = np.array([1000.0, 1999.9, 2000.0, 5000.0, 40000.0, 40000.1])
    assert gridgraph_compare.distance_band_mask(distances, 1, 2).tolist() == [
        True, True, False, False, False, False,
    ]
    assert gridgraph_compare.distance_band_mask(distances, 2, 5).tolist() == [
        False, False, True, False, False, False,
    ]
    assert gridgraph_compare.distance_band_mask(distances, 20, 40).tolist() == [
        False, False, False, False, False, False,
    ]
    assert gridgraph_compare.distance_band_mask(
        np.array([79999.9, 80000.0, 120000.0]), 80, None
    ).tolist() == [False, True, True]


def test_period_weight_is_used_for_graph_search():
    graph = csr_from_indexed_edges(
        "car",
        np.array([10, 11, 12, 13], dtype=np.int64),
        np.array([0, 1, 0, 2]),
        np.array([1, 3, 2, 3]),
        {
            "time_s": np.array([5.0, 5.0, 8.0, 8.0]),
            "time_am_school_term_weekday_s": np.array([15.0, 15.0, 2.0, 2.0]),
        },
        reference_mass_kg=74,
        bike_mass_kg=15,
    )
    period_graph = gridgraph_compare._with_time_weight(
        graph, "time_am_school_term_weekday_s"
    )
    result = search(
        period_graph,
        SearchWorkspace(period_graph, ()),
        np.array([0]),
        np.array([0.0]),
        60,
    )
    assert result.time_s[3] == 4.0
    assert search(
        graph, SearchWorkspace(graph, ()), np.array([0]), np.array([0.0]), 60
    ).time_s[3] == 10.0


def test_contracted_full_car_period_costs_follow_split_edge_alignment(tmp_path):
    split_edges = tmp_path / "split_edges.parquet"
    split_costs = tmp_path / "split_costs.parquet"
    original_costs = tmp_path / "original_costs.parquet"
    period_costs = tmp_path / "period_costs.parquet"
    pq.write_table(pa.table({"edge_key": ["a#1", "a#2", "b"]}), split_edges)
    pq.write_table(pa.table({
        "edge_key": ["a#1", "a#2", "b"],
        "car_time_s": [3.0, 7.0, 4.0],
        "length_m": [30.0, 70.0, 40.0],
    }), split_costs)
    pq.write_table(pa.table({
        "edge_key": ["a", "b"],
        "car_time_s": [10.0, 4.0],
        "length_m": [100.0, 40.0],
    }), original_costs)
    pq.write_table(pa.table({
        "edge_key": ["a", "b"], "time_s": [40.0, 8.0],
    }), period_costs)
    graph = csr_from_indexed_edges(
        "car",
        np.array([10, 11, 12], dtype=np.int64),
        np.array([0, 1]),
        np.array([1, 2]),
        {"time_s": np.array([10.0, 4.0])},
        reference_mass_kg=74,
        bike_mass_kg=15,
        member_offsets=np.array([0, 2, 3], dtype=np.int64),
        member_edge_rows=np.array([0, 1, 2], dtype=np.int64),
    )

    with duckdb.connect() as connection:
        aligned = gridgraph_compare._load_contracted_period_times(
            connection,
            graph,
            split_edges,
            split_costs,
            original_costs,
            period_costs,
        )

    np.testing.assert_allclose(aligned, [40.0, 8.0])


def test_combined_car_compare_writes_both_periods_and_three_graph_timings(
    tmp_path, monkeypatch
):
    settings = gridgraph.load_network_config("config/network.yaml").gridgraph
    boundary_path = tmp_path / "gironde.parquet"
    interim = tmp_path / "data" / "interim" / "gridgraph"
    settings = settings.model_copy(update={
        "compare_sample_per_tertile": 1,
        "compare_batch_size": 2,
        "compare_interim_directory": interim,
        "compare_log_directory": tmp_path / "logs",
        "car_grid_gironde_boundary_path": str(boundary_path),
    })
    base = tmp_path / "data" / "base" / "network" / "2021" / "pilot"
    graph_directory = base / "graph"
    graph_directory.mkdir(parents=True)
    cells = np.array([100001, 100002, 100003], dtype=np.int64)
    points = pa.table({
        "cell_id": cells,
        "node_id": np.array([101, 102, 103], dtype=np.int64),
        "x": np.array([500.0, 1500.0, 2500.0]),
        "y": np.array([500.0, 500.0, 500.0]),
        "role": ["destination", "destination", "destination"],
        "residents": np.array([True, True, True]),
    })
    pq.write_table(points, base / settings.points_1000m_pattern)
    population_directory = tmp_path / "data" / "interim" / "landgrid"
    population_directory.mkdir(parents=True)
    population_path = population_directory / "origins_2021_1km.parquet"
    pq.write_table(
        pa.table({"cell_id": cells, "individuals": [1.0, 10.0, 100.0]}),
        population_path,
    )
    boundary_path.touch()

    sources = np.array([0, 1, 1, 2, 0, 2], dtype=np.int64)
    targets = np.array([1, 0, 2, 1, 2, 0], dtype=np.int64)
    free_times = np.array([10.0, 10.0, 10.0, 10.0, 20.0, 20.0])
    period_times = free_times * 1.5
    full_graph = csr_from_indexed_edges(
        "car",
        np.array([101, 102, 103], dtype=np.int64),
        sources,
        targets,
        {"time_s": free_times},
        reference_mass_kg=74,
        bike_mass_kg=15,
    )
    save_graph(full_graph, graph_directory / "car.npz")
    combined_graph = csr_from_indexed_edges(
        "combined_car",
        np.arange(3, dtype=np.int64),
        sources,
        targets,
        {
            "time_s": free_times,
            "time_ff_s": free_times,
            "time_am_school_term_weekday_s": period_times,
        },
        reference_mass_kg=74,
        bike_mass_kg=15,
    )
    save_graph(
        combined_graph, graph_directory / settings.combined_car_graph_pattern
    )
    pq.write_table(pa.table({
        "index": np.arange(3, dtype=np.int64),
        "kind": ["cell", "cell", "cell"],
        "cell_id": cells,
    }), base / settings.combined_car_nodes_pattern)
    pq.write_table(pa.table({
        "kind": pa.array([], type=pa.string()),
        "cell_id": pa.array([], type=pa.int64()),
    }), base / settings.combined_car_outside_pattern)

    edge_keys = [f"edge-{i}" for i in range(len(sources))]
    split_directory = base / "_split"
    split_directory.mkdir()
    pq.write_table(pa.table({"edge_key": edge_keys}), split_directory / "edges.parquet")
    pq.write_table(pa.table({
        "edge_key": edge_keys,
        "car_time_s": free_times,
        "length_m": free_times * 10,
    }), split_directory / "edge_costs.parquet")
    pq.write_table(pa.table({
        "edge_key": edge_keys,
        "car_time_s": free_times,
        "length_m": free_times * 10,
    }), base / "edge_costs.parquet")
    pq.write_table(pa.table({"edge_key": edge_keys}), base / "edges.parquet")
    period_path = base / settings.car_grid_period_files[
        settings.combined_compare_period
    ]
    pq.write_table(pa.table({
        "edge_key": edge_keys, "time_s": period_times,
    }), period_path)

    grid_rows = []
    for source, target in zip(sources, targets, strict=True):
        grid_rows.append({
            "from_cell": int(cells[source]),
            "to_cell": int(cells[target]),
            "ring": "adjacent",
            "stray_share": 0.0,
            "time_ff_s": float(free_times[len(grid_rows)]),
            "time_am_school_term_weekday_s": float(
                period_times[len(grid_rows)]
            ),
            "distance_m": float(free_times[len(grid_rows)] * 10),
        })
    pq.write_table(
        pa.Table.from_pylist(grid_rows), base / settings.car_grid_edges_pattern
    )
    config_directory = tmp_path / "config"
    config_directory.mkdir()
    for name in ("pilot.yaml", "network.yaml", "origins.yaml", "energy.yaml"):
        (config_directory / name).write_text("test: true\n", encoding="utf-8")
    pilot = SimpleNamespace(
        years=(2021,),
        paths={"base": str(tmp_path / "data" / "base")},
    )
    origins = SimpleNamespace(
        report=SimpleNamespace(output_directory=str(population_directory)),
        downscale=SimpleNamespace(output_1km_pattern="origins_{year}_1km.parquet"),
    )
    monkeypatch.setattr(gridgraph_compare, "load_pilot_config", lambda _path: pilot)
    monkeypatch.setattr(
        gridgraph_compare,
        "load_network_config",
        lambda _path: SimpleNamespace(gridgraph=settings, states={2021: "osm"}),
    )
    monkeypatch.setattr(
        gridgraph_compare, "load_origins_config", lambda _path: origins
    )
    monkeypatch.setattr(
        gridgraph_compare,
        "load_energy_config",
        lambda _path: SimpleNamespace(
            reference_mass_kg=74,
            bike=SimpleNamespace(bike_mass_kg=15),
        ),
    )
    monkeypatch.setattr(
        gridgraph_compare, "_validate_edge_checkpoint", lambda *_args: None
    )
    monkeypatch.setattr(
        gridgraph_compare, "_validate_combined_car_checkpoint",
        lambda *_args: None,
    )
    monkeypatch.setattr(
        gridgraph_compare.gridgraph, "check_graph_freshness", lambda *_args: None
    )
    monkeypatch.setattr(
        gridgraph_compare,
        "_density_candidates",
        lambda *_args: pa.table({
            "cell_id": cells, "individuals": [1.0, 10.0, 100.0],
        }),
    )

    result = gridgraph_compare.run_combined_car_compare(
        2021, "pilot", variant="own_cell", root=tmp_path
    )

    assert result["status"] == "complete"
    pairs = pq.read_table(interim / settings.combined_compare_output_pattern)
    assert set(pairs.column("period").to_pylist()) == {
        "free_flow", settings.combined_compare_period,
    }
    assert set(pairs.column("graph").to_pylist()) == {
        "combined_car", "local_grid",
    }
    pair_rows = {
        (row["period"], row["graph"], row["origin_cell"], row["destination_cell"]):
        row["comparison_time_s"]
        for row in pairs.to_pylist()
    }
    assert pair_rows[("free_flow", "combined_car", 100001, 100002)] == 10.0
    assert pair_rows[(
        settings.combined_compare_period, "combined_car", 100001, 100002
    )] == 15.0
    stats = pq.read_table(interim / settings.combined_compare_origin_stats_pattern)
    assert stats.num_rows == 18
    assert set(stats.column("graph").to_pylist()) == {
        "full_network", "combined_car", "local_grid",
    }
    checkpoint = json.loads(
        (interim / settings.combined_compare_checkpoint_pattern).read_text(
            encoding="utf-8"
        )
    )
    assert checkpoint["complete"] is True
    reference_rows = pq.read_table(
        interim / settings.combined_compare_reference_pattern
    ).to_pylist()
    save_graph(
        combined_graph,
        graph_directory / settings.combined_car_graph_block5_pattern,
    )
    pq.write_table(
        pq.read_table(base / settings.combined_car_nodes_pattern),
        base / settings.combined_car_nodes_block5_pattern,
    )
    pq.write_table(
        pq.read_table(base / settings.combined_car_outside_pattern),
        base / settings.combined_car_outside_block5_pattern,
    )
    searched_graphs = []
    search_full_network = gridgraph_compare.search_full_network

    def record_search(graph, *args):
        searched_graphs.append(graph.mode)
        return search_full_network(graph, *args)

    monkeypatch.setattr(
        gridgraph_compare, "search_full_network", record_search
    )
    block5_result = gridgraph_compare.run_combined_car_compare(
        2021, "pilot", variant="block5", root=tmp_path
    )
    assert block5_result["status"] == "complete"
    assert searched_graphs == ["combined_car"] * 6
    assert pq.read_table(
        interim / settings.combined_compare_reference_pattern
    ).to_pylist() == reference_rows
    block5_pairs = pq.read_table(
        interim / settings.combined_compare_output_block5_pattern
    )
    assert set(block5_pairs.column("graph").to_pylist()) == {"combined_car"}
    block5_stats = pq.read_table(
        interim / settings.combined_compare_origin_stats_block5_pattern
    )
    assert block5_stats.num_rows == 18
    save_graph(
        combined_graph,
        graph_directory / settings.combined_car_graph_block5_transit_pattern,
    )
    pq.write_table(
        pq.read_table(base / settings.combined_car_nodes_pattern),
        base / settings.combined_car_nodes_block5_transit_pattern,
    )
    pq.write_table(
        pq.read_table(base / settings.combined_car_outside_pattern),
        base / settings.combined_car_outside_block5_transit_pattern,
    )
    transit_result = gridgraph_compare.run_combined_car_compare(
        2021, "pilot", variant="block5_transit", root=tmp_path
    )
    assert transit_result["status"] == "complete"
    assert searched_graphs == ["combined_car"] * 12
    assert pq.read_table(
        interim / settings.combined_compare_reference_pattern
    ).to_pylist() == reference_rows
    transit_pairs = pq.read_table(
        interim / settings.combined_compare_output_block5_transit_pattern
    )
    assert set(transit_pairs.column("graph").to_pylist()) == {"combined_car"}
    assert set(transit_pairs.column("destination_cell").to_pylist()) == set(
        block5_pairs.column("destination_cell").to_pylist()
    )


@pytest.mark.parametrize("variant", ["own_cell", "block5", "block5_transit"])
@pytest.mark.parametrize("fresh", [True, False])
def test_combined_car_checkpoint_uses_build_output_locations(
    tmp_path, monkeypatch, variant, fresh
):
    """Section 8.5: comparison validates the combined build's actual paths."""
    settings = gridgraph.load_network_config("config/network.yaml").gridgraph
    base = tmp_path / "data" / "base" / "network" / "2021" / "pilot"
    interim = tmp_path / "data" / "interim"
    monkeypatch.setattr(
        gridgraph_compare, "load_pilot_config",
        lambda _path: SimpleNamespace(paths={"interim": str(interim)}),
    )
    suffix = "" if variant == "own_cell" else f"_{variant}"
    connectors = base / getattr(settings, f"trunk_connectors{suffix}_pattern")

    def fingerprint(sources, logic):
        assert connectors in sources
        assert logic == (
            b"combined:2021:pilot" if variant == "own_cell"
            else f"combined:2021:pilot:{variant}".encode()
        )
        return "current"

    monkeypatch.setattr(gridgraph_compare.gridgraph, "point_fingerprint", fingerprint)
    expected_marker = (
        interim / "network" / "2021" / "pilot"
        / getattr(settings, f"combined_car_checkpoint{suffix}_pattern")
    )
    expected_outputs = (
        base / "graph" / getattr(settings, f"combined_car_graph{suffix}_pattern"),
        base / getattr(settings, f"combined_car_nodes{suffix}_pattern"),
        base / getattr(settings, f"combined_car_outside{suffix}_pattern"),
        base / getattr(
            settings, f"combined_car_before_bridges_outside{suffix}_pattern"
        ),
    )

    def matches(marker, fingerprint, outputs):
        assert marker == expected_marker
        assert fingerprint == "current"
        assert outputs == expected_outputs
        return fresh

    monkeypatch.setattr(gridgraph_compare.gridgraph, "checkpoint_matches", matches)
    if fresh:
        gridgraph_compare._validate_combined_car_checkpoint(
            tmp_path, base, settings, 2021, "pilot", variant
        )
    else:
        with pytest.raises(ValueError, match="stale or incomplete"):
            gridgraph_compare._validate_combined_car_checkpoint(
                tmp_path, base, settings, 2021, "pilot", variant
            )


def test_combined_car_report_includes_open_band_and_scc_diagnostics(
    tmp_path, monkeypatch
):
    settings = gridgraph.load_network_config("config/network.yaml").gridgraph
    interim = tmp_path / "interim"
    settings = settings.model_copy(update={
        "compare_interim_directory": interim,
        "combined_compare_report_path": "docs/data/test_combined_car.md",
    })
    interim.mkdir()
    (interim / settings.combined_compare_checkpoint_pattern).write_text(
        json.dumps({"state": 2021, "area": "pilot", "complete": True}),
        encoding="utf-8",
    )
    monkeypatch.setattr(
        gridgraph_compare,
        "load_network_config",
        lambda _path: SimpleNamespace(gridgraph=settings),
    )
    monkeypatch.setattr(
        gridgraph_compare,
        "_combined_graph_size_rows",
        lambda *_args: [
            ("own_cell", 4, 3, 6, 1024),
            ("block5", 8, 3, 8, 2048),
            ("block5_transit", 9, 6, 12, 4096),
        ],
    )
    monkeypatch.setattr(
        gridgraph_compare,
        "load_pilot_config",
        lambda _path: SimpleNamespace(paths={"base": "data/base"}),
    )
    monkeypatch.setattr(
        gridgraph_compare,
        "_transit_point_counts",
        lambda *_args: {
            ("Gironde", "car-only"): 2,
            ("Gironde", "bike-only"): 3,
            ("Gironde", "both"): 4,
            ("halo", "car-only"): 5,
            ("halo", "bike-only"): 6,
            ("halo", "both"): 7,
        },
    )
    monkeypatch.setattr(
        gridgraph_compare,
        "_previous_grid_graph_sizes",
        lambda *_args: {"car": (10, 1.0), "bike": (20, 2.0)},
    )
    monkeypatch.setattr(
        gridgraph_compare,
        "_current_grid_graph_sizes",
        lambda *_args: {"car": (12, 1.25), "bike": (25, 2.5)},
    )
    monkeypatch.setattr(
        gridgraph_compare,
        "_slow_combined_pair_count",
        lambda path: 0 if "transit" in path.name else 3,
    )
    gridgraph_compare._write_arrow_table(
        gridgraph_compare._arrow_from_arrays(
            gridgraph_compare._COMBINED_PAIR_SCHEMA,
            {
                "period": np.array([
                    "free_flow", "free_flow", "free_flow",
                    "am_school_term_weekday", "free_flow",
                ]),
                "graph": np.array([
                    "combined_car", "combined_car", "combined_car",
                    "combined_car", "local_grid",
                ]),
                "origin_cell": np.array([10, 10, 11, 10, 10], dtype=np.int64),
                "destination_cell": np.array([11, 12, 12, 11, 11], dtype=np.int64),
                "density_third": np.array([
                    "sparse", "dense", "dense", "sparse", "sparse",
                ]),
                "straight_m": np.array([1500, 80000, 100000, 1500, 1500]),
                "reference_time_s": np.array([100, 1000, np.nan, 120, 100]),
                "comparison_time_s": np.array([90, np.nan, 1200, 130, 105]),
                "reference_reached": np.array([True, True, False, True, True]),
                "comparison_reached": np.array([True, False, True, True, True]),
                "origin_outside_scc": np.array(
                    [False, False, False, False, False]
                ),
                "destination_outside_scc": np.array(
                    [False, True, True, False, False]
                ),
            },
        ),
        interim / settings.combined_compare_output_pattern,
    )
    gridgraph_compare._write_arrow_table(
        pa.Table.from_pylist([], schema=gridgraph_compare._COMBINED_REFERENCE_SCHEMA),
        interim / settings.combined_compare_reference_pattern,
    )
    gridgraph_compare._write_arrow_table(
        pa.Table.from_pylist([
            {
                "period": period,
                "graph": graph,
                "origin_cell": 10,
                "density_third": "sparse",
                "search_s": 0.01,
                "settled_nodes": 3,
                "graph_nodes": 3,
                "graph_edges": 6,
                "graph_memory_bytes": 1024,
            }
            for period in ("free_flow", "am_school_term_weekday")
            for graph in ("full_network", "combined_car", "local_grid")
        ], schema=gridgraph_compare._COMBINED_ORIGIN_SCHEMA),
        interim / settings.combined_compare_origin_stats_pattern,
    )
    for path in (
        interim / settings.combined_compare_output_block5_pattern,
        interim / settings.combined_compare_origin_stats_block5_pattern,
    ):
        source = (
            interim / settings.combined_compare_output_pattern
            if path.name == settings.combined_compare_output_block5_pattern
            else interim / settings.combined_compare_origin_stats_pattern
        )
        pq.write_table(pq.read_table(source), path)
    (interim / settings.combined_compare_checkpoint_block5_pattern).write_text(
        json.dumps({"state": 2021, "area": "pilot", "complete": True}),
        encoding="utf-8",
    )
    for path in (
        interim / settings.combined_compare_output_block5_transit_pattern,
        interim / settings.combined_compare_origin_stats_block5_transit_pattern,
    ):
        source = (
            interim / settings.combined_compare_output_pattern
            if path.name == settings.combined_compare_output_block5_transit_pattern
            else interim / settings.combined_compare_origin_stats_pattern
        )
        pq.write_table(pq.read_table(source), path)
    (interim / settings.combined_compare_checkpoint_block5_transit_pattern).write_text(
        json.dumps({"state": 2021, "area": "pilot", "complete": True}),
        encoding="utf-8",
    )

    report_path = gridgraph_compare.run_combined_car_compare_report(root=tmp_path)

    report = report_path.read_text(encoding="utf-8")
    assert "80+ km" in report
    assert "Combined-graph error by residents tertile" in report
    assert "Twenty largest shared-reach time differences at free flow" in report
    assert (
        "| own_cell | 10 | 11 | 1.67 | 1.50 | 1.50 | no | no |" in report
    )
    assert (
        "| block5 | 10 | 11 | 1.67 | 1.50 | 1.50 | no | no |" in report
    )
    assert "| block5_transit | 10 | 11 |" in report
    assert "| Gironde | 2 | 3 | 4 |" in report
    assert "| halo | 5 | 6 | 7 |" in report
    assert "| car | 10 | 12 | +2 | 1.000 | 1.250 | +0.250 |" in report
    assert "| block5 | 3 |" in report
    assert "| block5_transit | 0 |" in report
    assert "| own_cell | 10 | 12 |" not in report


def test_compare_commands_route_to_comparison_runner(tmp_path, monkeypatch, capsys):
    calls = []

    def fake_compare(state, area, *, force, root):
        calls.append(("compare", state, area, force, root))
        return {"status": "complete", "summary": "summary.md"}

    def fake_report(*, root):
        calls.append(("report", root))
        return tmp_path / "report.md"

    monkeypatch.setattr(gridgraph_compare, "run_compare", fake_compare)
    monkeypatch.setattr(gridgraph_compare, "run_compare_report", fake_report)
    assert main(
        ["compare", "--state", "2021", "--area", "pilot", "--force"],
        root=tmp_path,
    ) == 0
    assert main(["compare-report"], root=tmp_path) == 0
    assert calls == [
        ("compare", 2021, "pilot", True, tmp_path),
        ("report", tmp_path),
    ]
    assert "compare: complete" in capsys.readouterr().out


def test_compare_report_renders_metrics_and_density_tables(tmp_path, monkeypatch):
    settings = gridgraph.load_network_config("config/network.yaml").gridgraph
    interim = tmp_path / "interim"
    settings = settings.model_copy(update={
        "compare_interim_directory": interim,
        "compare_report_path": "docs/data/test_grid_comparison_pilot.md",
    })
    interim.mkdir()
    monkeypatch.setattr(
        gridgraph_compare,
        "load_network_config",
        lambda _path: SimpleNamespace(gridgraph=settings),
    )
    for mode in ("car", "bike"):
        (interim / settings.compare_checkpoint_pattern.format(mode=mode)).write_text(
            json.dumps({
                "state": 2021, "area": "pilot", "complete": True,
            }),
            encoding="utf-8",
        )
        pair_path = interim / settings.compare_output_pattern.format(mode=mode)
        gridgraph_compare._write_arrow_table(
            gridgraph_compare._arrow_from_arrays(
                gridgraph_compare._PAIR_SCHEMA,
                {
                    "mode": np.repeat(mode, 4),
                    "variant": np.repeat("n16_keep_all", 4),
                    "neighbours": np.full(4, 16, dtype=np.int8),
                    "stray_rule": np.repeat("keep_all", 4),
                    "origin_cell": np.ones(4, dtype=np.int64),
                    "destination_cell": np.arange(2, 6, dtype=np.int64),
                    "density_third": np.array(
                        ["sparse", "intermediate", "dense", "dense"]
                    ),
                    "straight_m": np.array([1500, 3000, 6000, 7000]),
                    "reference_time_s": np.array([100, 200, 300, np.nan]),
                    "grid_time_s": np.array([110, np.nan, 450, 50]),
                    "grid_distance_m": np.array([100, np.nan, 300, 50]),
                    "grid_edges": np.array([1, np.nan, 2, 1]),
                    "reference_reached": np.array([True, True, True, False]),
                    "grid_reached": np.array([True, False, True, True]),
                },
            ),
            pair_path,
        )
        origin_path = interim / settings.compare_origin_stats_pattern.format(
            mode=mode
        )
        gridgraph_compare._write_arrow_table(
            gridgraph_compare._arrow_from_arrays(
                gridgraph_compare._ORIGIN_STATS_SCHEMA,
                {
                    "mode": np.array([mode]),
                    "variant": np.array(["n16_keep_all"]),
                    "origin_cell": np.array([1], dtype=np.int64),
                    "density_third": np.array(["sparse"]),
                    "reference_search_s": np.array([0.1]),
                    "reference_settled_nodes": np.array([10], dtype=np.int64),
                    "grid_search_s": np.array([0.01]),
                    "grid_settled_nodes": np.array([3], dtype=np.int64),
                    "grid_graph_edges": np.array([25], dtype=np.int64),
                    "grid_graph_memory_bytes": np.array([1024], dtype=np.int64),
                },
            ),
            origin_path,
        )

    report_path = gridgraph_compare.run_compare_report(root=tmp_path)
    report = report_path.read_text(encoding="utf-8")
    assert "local roads only" in report
    assert "n16_keep_all" in report
    assert "1-2 km" in report
    assert "Mean ratio factor" in report
    assert "error by density third" in report
    assert "24 neighbours, all edges kept, no correction factor" in report
    assert "user's choice" in report


def test_compare_command_writes_reference_variant_pairs_and_checkpoints(
    tmp_path, monkeypatch
):
    settings = gridgraph.load_network_config("config/network.yaml").gridgraph
    boundary_path = tmp_path / "gironde.parquet"
    interim = tmp_path / "data" / "interim" / "gridgraph"
    settings = settings.model_copy(update={
        "compare_sample_per_tertile": 1,
        "compare_batch_size": 2,
        "compare_interim_directory": interim,
        "car_grid_gironde_boundary_path": str(boundary_path),
    })
    base = tmp_path / "data" / "base"
    network_dir = base / "network" / "2021" / "pilot"
    graph_directory = network_dir / "graph"
    graph_directory.mkdir(parents=True)
    points = pa.table({
        "cell_id": np.array([200001, 200002, 200003], dtype=np.int64),
        "node_id": np.array([101, 102, 103], dtype=np.int64),
        "bike_node_id": np.array([201, 202, 203], dtype=np.int64),
        "x": np.array([1500.0, 2500.0, 3500.0]),
        "y": np.array([2500.0, 2500.0, 2500.0]),
        "bike_x": np.array([1500.0, 2500.0, 3500.0]),
        "bike_y": np.array([2500.0, 2500.0, 2500.0]),
        "role": ["destination", "destination", "destination"],
        "residents": np.array([True, True, True]),
    })
    points_path = network_dir / settings.points_1000m_pattern
    network_dir.mkdir(parents=True, exist_ok=True)
    pq.write_table(points, points_path)
    population_directory = tmp_path / "data" / "interim" / "landgrid"
    population_directory.mkdir(parents=True)
    pq.write_table(
        pa.table({
            "cell_id": [200001, 200002, 200003],
            "individuals": [1.0, 10.0, 100.0],
        }),
        population_directory / "origins_2021_1km.parquet",
    )
    pq.write_table(
        pa.table({
            "geometry_wkb": [shapely.to_wkb(
                shapely.Polygon([
                    (0, 0), (5000, 0), (5000, 5000), (0, 5000), (0, 0),
                ])
            )],
        }),
        boundary_path,
    )
    source = np.array([0, 1, 1, 2, 0, 2], dtype=np.int64)
    target = np.array([1, 0, 2, 1, 2, 0], dtype=np.int64)
    full_edges = pa.table({
        "from_cell": [200001, 200002, 200002, 200003, 200001, 200003],
        "to_cell": [200002, 200001, 200003, 200002, 200003, 200001],
        "ring": ["adjacent", "adjacent", "adjacent", "adjacent", "outer", "outer"],
        "stray_share": [0.1, 0.1, 0.6, 0.1, 0.1, 0.1],
        "time_ff_s": [10.0, 10.0, 10.0, 10.0, 20.0, 20.0],
        "time_s": [10.0, 10.0, 10.0, 10.0, 20.0, 20.0],
        "distance_m": [1000.0, 1000.0, 1000.0, 1000.0, 2000.0, 2000.0],
    })
    pq.write_table(full_edges, network_dir / settings.car_grid_edges_pattern)
    pq.write_table(full_edges, network_dir / settings.bike_grid_edges_pattern)
    for mode, node_ids in (
        ("car_local", np.array([101, 102, 103], dtype=np.int64)),
        ("bike", np.array([201, 202, 203], dtype=np.int64)),
    ):
        graph = csr_from_indexed_edges(
            mode,
            node_ids,
            source,
            target,
            {
                "time_s": np.array([10.0, 10.0, 10.0, 10.0, 20.0, 20.0]),
                "distance_m": np.array(
                    [1000.0, 1000.0, 1000.0, 1000.0, 2000.0, 2000.0]
                ),
            },
            reference_mass_kg=74,
            bike_mass_kg=15,
        )
        save_graph(graph, graph_directory / f"{mode}.npz")

    config_directory = tmp_path / "config"
    config_directory.mkdir()
    for name in ("pilot.yaml", "network.yaml", "origins.yaml"):
        (config_directory / name).write_text("test: true\n", encoding="utf-8")
    pilot = SimpleNamespace(
        years=(2021,),
        paths={"base": str(base), "interim": str(tmp_path / "data" / "interim")},
    )
    network = SimpleNamespace(gridgraph=settings, states={2021: "osm"})
    origins = SimpleNamespace(
        report=SimpleNamespace(output_directory=str(population_directory)),
        downscale=SimpleNamespace(output_1km_pattern="origins_{year}_1km.parquet"),
    )
    monkeypatch.setattr(gridgraph_compare, "load_pilot_config", lambda _path: pilot)
    monkeypatch.setattr(
        gridgraph_compare, "load_network_config", lambda _path: network
    )
    monkeypatch.setattr(
        gridgraph_compare, "load_origins_config", lambda _path: origins
    )
    monkeypatch.setattr(
        gridgraph_compare, "_validate_edge_checkpoint", lambda *_args: None
    )

    result = gridgraph_compare.run_compare(2021, "pilot", root=tmp_path)
    assert result["status"] == "complete"
    for mode in ("car", "bike"):
        assert pq.read_table(result["samples"][mode]).num_rows == 3
        output = pq.read_table(interim / settings.compare_output_pattern.format(
            mode=mode
        ))
        assert len(set(output.column("variant").to_pylist())) == 9
        assert (interim / settings.compare_reference_pattern.format(
            mode=mode
        )).is_file()
        checkpoint = json.loads(
            (interim / settings.compare_checkpoint_pattern.format(
                mode=mode
            )).read_text(encoding="utf-8")
        )
        assert checkpoint["complete"] is True


def test_car_grid_searches_are_directed_exact_and_handle_shared_and_unreached(tmp_path):
    graph = csr_from_indexed_edges(
        "car_local",
        np.array([10, 11, 12], dtype=np.int64),
        np.array([0, 1, 1, 2]),
        np.array([1, 0, 2, 1]),
        {"time_s": np.array([2.5, 4.0, 700.0, 700.0]),
         "distance_m": np.array([10.0, 12.0, 900.0, 900.0])},
        reference_mass_kg=74, bike_mass_kg=15,
        road_classes=("residential",), speed_buckets=("30",),
    )
    points = pa.table({
        "cell_id": pa.array([0, 1, 2, 100000], type=pa.int64()),
        "node_id": pa.array([10, 11, 11, 12], type=pa.int64()),
        "x": [500.0, 1500.0, 1500.0, 500.0],
        "y": [500.0, 500.0, 500.0, 1500.0],
    })
    results = list(gridgraph.iter_car_grid_paths(
        graph, points, 600, np.array([2.5, 0.0, 700.0, 700.0])
    ))
    edges = [row for result in results for row in result.edges]
    missing = [row for result in results for row in result.unreached]
    splits = [row for result in results for row in result.splits]
    by_pair = {(row["from_cell"], row["to_cell"]): row for row in edges}
    assert by_pair[(0, 1)]["time_ff_s"] == 2.5
    assert by_pair[(1, 0)]["time_ff_s"] == 4.0
    assert by_pair[(1, 2)]["time_ff_s"] == 0
    assert by_pair[(1, 2)]["shared_node"] is True
    assert by_pair[(0, 1)]["n_edges"] == 1
    assert (0, 100000) not in by_pair
    assert any(row["from_cell"] == 0 and row["to_cell"] == 100000
               and row["reason"] == "unreached" for row in missing)
    for pair, row in by_pair.items():
        for kind in ("road_class", "speed_limit_bucket", "urban_rural"):
            assert sum(s["time_s"] for s in splits if (
                s["from_cell"], s["to_cell"]
            ) == pair and s["kind"] == kind) == row["time_ff_s"]
    output = tmp_path / "edges.parquet"
    split_output = tmp_path / "splits.parquet"
    unreached_output = tmp_path / "unreached.parquet"
    attributes = gridgraph.CarGridAttributes(
        period_time_s=np.tile(graph.weights["time_s"][:, None], (1, 6)),
        member_geometries=np.array([
            shapely.LineString([(500, 500), (1500, 500)]),
            shapely.LineString([(1500, 500), (500, 500)]),
            shapely.LineString([(1500, 500), (500, 1500)]),
            shapely.LineString([(500, 1500), (1500, 500)]),
        ], dtype=object),
        member_lengths_m=np.array([10.0, 12.0, 900.0, 900.0]),
        member_capacity_vph=np.array([500.0, 600.0, 700.0, 800.0]),
        member_classes=np.array(["residential"] * 4, dtype=object),
        screenline_capacity_vph={(0, 1): 1200.0, (1, 0): 1300.0},
        resolution_m=1000,
        stray_threshold=0.5,
    )
    gridgraph.write_car_grid_paths(
        graph, points, 600, np.array([2.5, 0.0, 700.0, 700.0]),
        output, split_output, unreached_output, batch_origins=2,
        attributes=attributes,
    )
    saved = pq.read_table(output)
    assert saved.num_rows == len(edges)
    saved_by_pair = {
        (row["from_cell"], row["to_cell"]): row
        for row in saved.to_pylist()
    }
    assert saved_by_pair[(0, 1)]["capacity_bottleneck_vph"] == 500
    assert saved_by_pair[(0, 1)]["bottleneck_class"] == "residential"
    assert saved_by_pair[(0, 1)]["capacity_group"] == "residential_urban"
    assert saved_by_pair[(0, 1)]["capacity_screenline_vph"] == 1200
    assert saved_by_pair[(1, 0)]["capacity_screenline_vph"] == 1300
    assert saved_by_pair[(1, 2)]["capacity_bottleneck_vph"] is None
    assert saved.column("stray_share").null_count == 0
    assert saved.column("time_am_school_term_weekday_s").null_count == 0
    assert pq.read_table(split_output).num_rows == len(splits)
    assert pq.read_table(unreached_output).num_rows == len(missing)


def test_car_grid_path_attributes_use_period_costs_and_detour_geometry():
    graph = csr_from_indexed_edges(
        "car_local", np.array([10, 11], dtype=np.int64),
        np.array([0, 1]), np.array([1, 0]),
        {"time_s": np.array([20.0, 30.0]), "distance_m": np.array([9000, 1000])},
        reference_mass_kg=74, bike_mass_kg=15,
        road_classes=("residential", "primary"),
        road_class_ids=np.array([0, 1]),
    )
    points = pa.table({
        "cell_id": pa.array([0, 1], type=pa.int64()),
        "node_id": pa.array([10, 11], type=pa.int64()),
        "x": [500.0, 1500.0], "y": [500.0, 500.0],
    })
    periods = np.array([[22, 24, 26, 28, 30, 32], [31, 32, 33, 34, 35, 36]])
    geometries = np.array([
        shapely.LineString([(500, 500), (500, 4500), (1500, 4500), (1500, 500)]),
        shapely.LineString([(1500, 500), (500, 500)]),
    ], dtype=object)
    attributes = gridgraph.CarGridAttributes(
        periods, geometries, np.array([9000.0, 1000.0]),
        np.array([300.0, 200.0]),
        np.array(["residential", "primary"], dtype=object),
        {(0, 1): 1000.0, (1, 0): 900.0},
        1000, 0.5,
    )
    results = list(gridgraph.iter_car_grid_paths(
        graph, points, 600, np.array([20.0, 0.0]), attributes=attributes,
    ))
    forward, reverse = results[0].edges[0], results[1].edges[0]
    assert [forward[f"time_{period}_s"] for period in gridgraph._CAR_GRID_PERIODS] \
        == [22, 24, 26, 28, 30, 32]
    assert reverse["time_am_school_term_weekday_s"] == 31
    assert forward["stray_share"] == pytest.approx(8 / 9)
    assert forward["stray_flag"] is True
    assert reverse["stray_share"] == 0
    assert reverse["stray_flag"] is False
    assert forward["capacity_bottleneck_vph"] == 300
    assert forward["bottleneck_class"] == "residential"
    assert forward["capacity_group"] == "residential_urban"
    assert reverse["capacity_bottleneck_vph"] == 200
    assert reverse["capacity_group"] == "primary_rural"
    unfiltered = list(gridgraph.iter_car_grid_paths(
        graph, points, 600, np.array([20.0, 0.0]),
        attributes=replace(attributes, stray_threshold=None),
    ))
    kept = unfiltered[0].edges[0]
    assert kept["stray_share"] == pytest.approx(8 / 9)
    assert kept["stray_flag"] is False
    assert kept["time_ff_s"] == forward["time_ff_s"]


def test_bottleneck_capacity_uses_minimum_on_known_path():
    graph = csr_from_indexed_edges(
        "car_local", np.array([10, 11, 12], dtype=np.int64),
        np.array([0, 1]), np.array([1, 2]),
        {"time_s": np.array([5.0, 5.0]), "distance_m": np.array([1000.0, 1200.0])},
        reference_mass_kg=74, bike_mass_kg=15,
        road_classes=("residential", "primary"),
        road_class_ids=np.array([0, 1]),
    )
    points = pa.table({
        "cell_id": pa.array([0, 1, 100000], type=pa.int64()),
        "node_id": pa.array([10, 11, 12], type=pa.int64()),
        "x": [500.0, 1500.0, 500.0],
        "y": [500.0, 500.0, 1500.0],
    })
    attributes = gridgraph.CarGridAttributes(
        period_time_s=np.full((2, 6), 5.0),
        member_geometries=np.array([
            shapely.LineString([(500, 500), (1500, 500)]),
            shapely.LineString([(1500, 500), (500, 1500)]),
        ], dtype=object),
        member_lengths_m=np.array([1000.0, 1200.0]),
        member_capacity_vph=np.array([700.0, 300.0]),
        member_classes=np.array(["residential", "primary"], dtype=object),
        screenline_capacity_vph={},
        resolution_m=1000,
        stray_threshold=0.5,
    )
    origins = list(gridgraph.iter_car_grid_paths(
        graph, points, 600, np.array([0.0, 0.0]), attributes=attributes,
        origin_indices=np.array([0]),
    ))
    row = next(edge for edge in origins[0].edges if edge["to_cell"] == 100000)
    assert row["capacity_bottleneck_vph"] == 300
    assert row["bottleneck_class"] == "primary"


def test_car_grid_matches_plain_dijkstra_for_all_pairs_and_one_way_detour():
    graph = csr_from_indexed_edges(
        "car_local", np.array([10, 11, 12, 13], dtype=np.int64),
        np.array([0, 1, 2, 0, 3, 3]),
        np.array([1, 2, 0, 3, 0, 2]),
        {"time_s": np.array([2.0, 1.0, 6.0, 5.0, 5.0, 4.0]),
         "distance_m": np.array([20, 10, 60, 50, 50, 40])},
        reference_mass_kg=74, bike_mass_kg=15,
        road_classes=("residential", "primary"),
        road_class_ids=np.array([0, 1, 1, 0, 0, 1]),
        speed_buckets=("30", "80"),
        speed_bucket_ids=np.array([0, 1, 1, 0, 0, 1]),
    )
    cells = [100001, 100002, 200002, 200001]
    points = pa.table({
        "cell_id": pa.array(cells, type=pa.int64()),
        "node_id": pa.array([10, 11, 12, 13], type=pa.int64()),
        "x": [1500.0, 2500.0, 2500.0, 1500.0],
        "y": [1500.0, 1500.0, 2500.0, 2500.0],
    })
    urban = np.where(graph.road_class_ids == 0, graph.weights["time_s"], 0)
    origins = list(gridgraph.iter_car_grid_paths(graph, points, 600, urban))
    rows = {(row["from_cell"], row["to_cell"]): row
            for origin in origins for row in origin.edges}
    reference = dijkstra(csr_matrix((
        graph.weights["time_s"].astype(np.float64),
        graph.indices, graph.indptr.astype(np.int32),
    )), directed=True)
    for source, source_cell in enumerate(cells):
        for target, target_cell in enumerate(cells):
            if source != target:
                assert rows[(source_cell, target_cell)]["time_ff_s"] == \
                    pytest.approx(reference[source, target], abs=1e-12)
    assert rows[(cells[0], cells[1])]["time_ff_s"] == 2
    assert rows[(cells[1], cells[0])]["time_ff_s"] == 7
    split = [row for row in origins[0].splits if row["to_cell"] == cells[2]]
    for kind in ("road_class", "speed_limit_bucket", "urban_rural"):
        assert sum(row["time_s"] for row in split if row["kind"] == kind) == 3
    assert {row["value"] for row in split if row["kind"] == "road_class"} == {
        "residential", "primary",
    }
    coordinates = [
        (1500, 1500), (2500, 1500), (2500, 2500), (1500, 2500)
    ]
    member_geometries = np.array([
        shapely.LineString([coordinates[start], coordinates[end]])
        for start, end in ((0, 1), (1, 2), (2, 0), (0, 3), (3, 0), (3, 2))
    ], dtype=object)
    periods = np.tile(np.array([100, 1, 200, 7, 3, 1])[:, None], (1, 6))
    attributes = gridgraph.CarGridAttributes(
        periods, member_geometries, np.array([20, 10, 60, 50, 50, 40]),
        np.array([400, 300, 200, 100, 500, 600], dtype=np.float64),
        np.array([
            "residential", "primary", "primary", "residential", "residential",
            "primary",
        ], dtype=object),
        {}, 1000, 0.5,
    )
    timed = next(gridgraph.iter_car_grid_paths(
        graph, points, 600, urban, attributes=attributes,
        origin_indices=np.array([0]),
    ))
    pair = next(row for row in timed.edges if row["to_cell"] == cells[2])
    assert pair["time_ff_s"] == 3
    assert pair["time_am_school_term_weekday_s"] == 300
    assert pair["dominant_class"] == "residential"
    assert pair["urban"] is True
    assert pair["capacity_group"] == "residential_urban"


def test_bike_grid_uses_bike_split_nodes_and_matches_dijkstra_with_path_parts(
    tmp_path,
):
    per_kg = np.array([0.01, 0.02, 0.03, 0.04], dtype=np.float32)
    drag = np.array([0.2, 0.4, 0.1, 0.3], dtype=np.float32)
    pedalling = np.array([0.3, 0.2, 0.4, 0.5], dtype=np.float32)
    step = np.array([0.0, 0.0, 0.5, 0.0], dtype=np.float32)
    energy = per_kg * 89 + drag + pedalling + step
    graph = csr_from_indexed_edges(
        "bike",
        np.array([10, 11, 12, 13], dtype=np.int64),
        np.array([0, 1, 2, 0]),
        np.array([1, 2, 3, 3]),
        {
            "time_s": np.array([10, 15, 20, 50]),
            "distance_m": np.array([500, 1000, 500, 2000]),
            "energy_kj": energy,
            "climb_m": np.array([5, 0, 3, 10]),
            "separated_length_m": np.array([0, 100, 250, 0]),
            "bike_energy_per_kg_kj_per_kg": per_kg,
            "bike_energy_drag_kj": drag,
            "bike_pedalling_energy_kj": pedalling,
            "bike_energy_step_kj": step,
        },
        reference_mass_kg=74, bike_mass_kg=15,
    )
    cells = [0, 2, 100000]
    points = pa.table({
        "cell_id": pa.array(cells, type=pa.int64()),
        "node_id": pa.array([90, 93, 94], type=pa.int64()),
        "bike_node_id": pa.array([10, 13, 10], type=pa.int64()),
        "x": [500.0, 2500.0, 500.0],
        "y": [500.0, 500.0, 500.0],
    })
    attributes = gridgraph.BikeGridAttributes(
        np.array([
            shapely.LineString([(500, 500), (1000, 500)]),
            shapely.LineString([(1000, 500), (2000, 500)]),
            shapely.LineString([(2000, 500), (2500, 500)]),
            shapely.LineString([(500, 500), (2500, 500)]),
        ], dtype=object),
        np.array([500.0, 1000.0, 500.0, 2000.0]),
        np.array([1, 2, 3, 4], dtype=np.int64),
        1000,
        0.5,
    )
    origins = list(gridgraph.iter_bike_grid_paths(
        graph, points, 900, attributes=attributes,
    ))
    rows = {
        (row["from_cell"], row["to_cell"]): row
        for origin in origins for row in origin.edges
    }
    reference = dijkstra(csr_matrix((
        graph.weights["time_s"].astype(np.float64),
        graph.indices, graph.indptr.astype(np.int32),
    )), directed=True)
    path = rows[(0, 2)]
    assert path["time_s"] == pytest.approx(reference[0, 3], abs=1e-12) == 45
    assert path["distance_m"] == 2000
    assert path["climb_m"] == 8
    assert path["separated_length_m"] == 350
    assert path["energy_per_kg_kj_per_kg"] == pytest.approx(per_kg[:3].sum())
    assert path["energy_drag_kj"] == pytest.approx(drag[:3].sum())
    assert path["pedalling_energy_kj"] == pytest.approx(pedalling[:3].sum())
    assert path["energy_step_kj"] == pytest.approx(step[:3].sum())
    assert path["energy_kj"] == pytest.approx(
        path["energy_per_kg_kj_per_kg"] * 89
        + path["energy_drag_kj"]
        + path["pedalling_energy_kj"]
        + path["energy_step_kj"]
    )
    assert bike_energy_for_mass(graph, 74)[0] == pytest.approx(energy[0])
    assert bike_energy_for_mass(graph, 84)[0] > bike_energy_for_mass(graph, 74)[0]
    assert path["n_edges"] == 3
    assert path["shared_node"] is False
    assert path["zero_speed_segments"] == 6
    assert path["stray_share"] == 0
    detours = np.array([
        shapely.LineString([(500, 500), (500, 4500), (1000, 500)]),
        shapely.LineString([(1000, 500), (1000, 4500), (2000, 500)]),
        shapely.LineString([(2000, 500), (2000, 4500), (2500, 500)]),
        attributes.member_geometries[3],
    ], dtype=object)
    unfiltered = list(gridgraph.iter_bike_grid_paths(
        graph, points, 900,
        attributes=replace(attributes, member_geometries=detours, stray_threshold=None),
    ))
    kept = next(row for row in unfiltered[0].edges if row["to_cell"] == 2)
    assert kept["time_s"] == path["time_s"]
    assert kept["stray_share"] > 0.5
    assert kept["stray_flag"] is False
    shared = rows[(0, 100000)]
    assert shared["shared_node"] is True
    assert shared["time_s"] == 0
    assert shared["n_edges"] == 0
    output = tmp_path / "bike-edges.parquet"
    unreached = tmp_path / "bike-unreached.parquet"
    counts = gridgraph.write_bike_grid_paths(
        graph, points, 900, output, unreached, batch_origins=2,
        attributes=attributes,
    )
    assert pq.read_table(output).num_rows == counts[0]
    missing = pq.read_table(unreached).to_pylist()
    assert len(missing) == counts[1]
    assert any(
        row["from_cell"] == 2 and row["to_cell"] == 0
        and row["reason"] == "unreached"
        for row in missing
    )


def test_bike_edges_cli_loads_edge_attributes_and_resumes(tmp_path, monkeypatch):
    root = tmp_path
    config = root / "config"
    config.mkdir()
    (config / "pilot.yaml").write_text("synthetic: true", encoding="utf-8")
    (config / "network.yaml").write_text("synthetic: true", encoding="utf-8")
    base = root / "data" / "base" / "network" / "2021" / "pilot"
    split = base / "_split"
    graph_dir = base / "graph"
    split.mkdir(parents=True)
    graph_dir.mkdir()
    pq.write_table(pa.table({
        "edge_key": ["a", "b"],
        "geometry_wkb": [
            shapely.to_wkb(shapely.LineString([(500, 500), (1500, 500)])),
            shapely.to_wkb(shapely.LineString([(1500, 500), (500, 500)])),
        ],
    }), split / "edges.parquet")
    pq.write_table(pa.table({
        "edge_key": ["a", "b"],
        "length_m": [1000.0, 1000.0],
        "bike_zero_speed_segments": [2, 3],
    }), split / "edge_costs.parquet")
    points = pa.table({
        "cell_id": pa.array([0, 1], type=pa.int64()),
        "node_id": pa.array([99, 98], type=pa.int64()),
        "bike_node_id": pa.array([10, 11], type=pa.int64()),
        "x": [500.0, 1500.0], "y": [500.0, 500.0],
    })
    pq.write_table(points, base / "points_1000m.parquet")
    edge_energy = np.array([1.0, 2.0], dtype=np.float32)
    graph = csr_from_indexed_edges(
        "bike", np.array([10, 11], dtype=np.int64),
        np.array([0, 1]), np.array([1, 0]),
        {
            "time_s": np.array([10, 20]), "distance_m": np.array([1000, 1000]),
            "energy_kj": edge_energy, "climb_m": np.array([4, 0]),
            "separated_length_m": np.array([250, 100]),
            "bike_energy_per_kg_kj_per_kg": np.zeros(2),
            "bike_energy_drag_kj": edge_energy,
            "bike_pedalling_energy_kj": np.zeros(2),
            "bike_energy_step_kj": np.zeros(2),
        },
        reference_mass_kg=74, bike_mass_kg=15,
    )
    graph_path = graph_dir / "bike.npz"
    save_graph(graph, graph_path)
    pilot = SimpleNamespace(
        years=(2021,), paths={"base": "data/base", "interim": "data/interim"},
    )
    settings = SimpleNamespace(
        points_1000m_pattern="points_1000m.parquet",
        bike_grid_edges_pattern="grid_bike_1000m.parquet",
        bike_grid_unreached_pattern="grid_bike_1000m_unreached.parquet",
        bike_grid_checkpoint_pattern=".grid_bike_1000m.checkpoint.json",
        bike_grid_parts_directory="grid_bike_1000m.parts",
        bike_grid_cutoff_s=900.0,
        car_grid_resolution_m=1000,
        car_grid_stray_threshold=0.5,
        car_grid_log_directory="logs",
        cell_block_size=1,
    )
    monkeypatch.setattr(gridgraph, "load_pilot_config", lambda _: pilot)
    monkeypatch.setattr(gridgraph, "load_network_config", lambda _: SimpleNamespace(
        states={2021: "osm-2022"}, gridgraph=settings,
    ))
    args = ["bike-edges", "--state", "2021", "--area", "pilot"]
    assert main(args, root=root) == 0
    output = base / settings.bike_grid_edges_pattern
    result = pq.read_table(output).to_pylist()
    assert {(row["from_cell"], row["to_cell"]) for row in result} == {
        (0, 1), (1, 0),
    }
    assert next(row for row in result if row["from_cell"] == 0)[
        "zero_speed_segments"
    ] == 2
    first_write = output.stat().st_mtime_ns
    assert main(args, root=root) == 0
    assert output.stat().st_mtime_ns == first_write
    assert list((root / "logs").glob("*_grid_bike_edges_summary.md"))


def test_bike_grid_batches_resume_only_completed_parts(tmp_path, monkeypatch):
    graph = csr_from_indexed_edges(
        "bike",
        np.array([10, 11], dtype=np.int64),
        np.array([0, 1]),
        np.array([1, 0]),
        {
            "time_s": np.array([10, 20]),
            "distance_m": np.array([1000, 1000]),
            "energy_kj": np.array([1, 2]),
            "climb_m": np.array([3, 0]),
            "separated_length_m": np.array([250, 0]),
            "bike_energy_per_kg_kj_per_kg": np.zeros(2),
            "bike_energy_drag_kj": np.array([1, 2]),
            "bike_pedalling_energy_kj": np.zeros(2),
            "bike_energy_step_kj": np.zeros(2),
        },
        reference_mass_kg=74, bike_mass_kg=15,
    )
    points = pa.table({
        "cell_id": pa.array([0, 1], type=pa.int64()),
        "bike_node_id": pa.array([10, 11], type=pa.int64()),
        "x": [500.0, 1500.0], "y": [500.0, 500.0],
    })
    attributes = gridgraph.BikeGridAttributes(
        np.array([
            shapely.LineString([(500, 500), (1500, 500)]),
            shapely.LineString([(1500, 500), (500, 500)]),
        ], dtype=object),
        np.array([1000.0, 1000.0]),
        np.array([0, 0], dtype=np.int64),
        1000,
        0.5,
    )
    outputs = (tmp_path / "edges.parquet", tmp_path / "unreached.parquet")
    parts = tmp_path / "parts"
    original = gridgraph.write_bike_grid_paths
    calls = []

    def fail_second(*args, **kwargs):
        calls.append(tuple(kwargs["origin_indices"]))
        if len(calls) == 2:
            raise RuntimeError("interrupted")
        return original(*args, **kwargs)

    monkeypatch.setattr(gridgraph, "write_bike_grid_paths", fail_second)
    with pytest.raises(RuntimeError, match="interrupted"):
        gridgraph.write_bike_grid_batches(
            graph, points, 900, attributes, outputs, parts, "fingerprint", 1,
            tmp_path / "run.log",
        )
    calls.clear()
    monkeypatch.setattr(
        gridgraph,
        "write_bike_grid_paths",
        lambda *args, **kwargs: (
            calls.append(tuple(kwargs["origin_indices"]))
            or original(*args, **kwargs)
        ),
    )
    counts = gridgraph.write_bike_grid_batches(
        graph, points, 900, attributes, outputs, parts, "fingerprint", 1,
        tmp_path / "run.log",
    )
    assert calls == [(1,)]
    assert counts == (2, 0)
    calls.clear()
    core_points = points.append_column("core", pa.array([True, False]))
    counts = gridgraph.write_bike_grid_batches(
        graph, core_points, 900, attributes, outputs, parts, "core-fingerprint", 1,
        tmp_path / "run.log", core_only=True,
    )
    assert counts == (1, 0)
    edges = pq.read_table(outputs[0]).to_pylist()
    assert [(row["from_cell"], row["to_cell"]) for row in edges] == [(0, 1)]


def test_car_grid_attribute_loader_apportions_split_edges(tmp_path):
    graph = csr_from_indexed_edges(
        "car_local", np.array([10, 11], dtype=np.int64),
        np.array([0]), np.array([1]),
        {"time_s": np.array([10.0]), "distance_m": np.array([100.0])},
        reference_mass_kg=74, bike_mass_kg=15,
        member_offsets=np.array([0, 2], dtype=np.int64),
        member_edge_rows=np.array([0, 1], dtype=np.int64),
    )
    edge_file = tmp_path / "split-edges.parquet"
    split_cost_file = tmp_path / "split-costs.parquet"
    source_edge_file = tmp_path / "source-edges.parquet"
    source_cost_file = tmp_path / "costs.parquet"
    pq.write_table(pa.table({
        "edge_key": ["a#1", "a#2"],
        "geometry_wkb": [
            shapely.to_wkb(shapely.LineString([(0, 0), (40, 0)])),
            shapely.to_wkb(shapely.LineString([(40, 0), (100, 0)])),
        ],
    }), edge_file)
    pq.write_table(pa.table({
        "edge_key": ["a"], "mode": ["car"], "highway": ["primary_link"],
        "lanes": ["4"], "lanes_bus": ["1"], "lanes_psv": ["1"],
        "motorroad": [False],
        "geometry_wkb": [shapely.to_wkb(
            shapely.LineString([(500, 500), (1500, 500)])
        )],
    }), source_edge_file)
    pq.write_table(pa.table({
        "edge_key": ["a#1", "a#2"], "car_time_s": [4.0, 6.0],
        "length_m": [40.0, 60.0], "is_urban": [True, False],
    }), split_cost_file)
    pq.write_table(pa.table({
        "edge_key": ["a"], "car_time_s": [10.0], "length_m": [100.0],
        "is_urban": [True],
    }), source_cost_file)
    points = pa.table({
        "cell_id": pa.array([0, 1], type=pa.int64()),
        "node_id": pa.array([10, 11], type=pa.int64()),
        "x": [500.0, 1500.0], "y": [500.0, 500.0],
    })
    periods = {}
    for index, name in enumerate(gridgraph._CAR_GRID_PERIODS):
        periods[name] = tmp_path / f"{name}.parquet"
        pq.write_table(pa.table({
            "edge_key": ["a"], "time_s": [20.0 + index],
        }), periods[name])
    with duckdb.connect() as connection:
        urban, attributes = gridgraph.load_car_grid_attributes(
            connection, graph, edge_file, split_cost_file, source_edge_file,
            source_cost_file, periods, points,
            resolution_m=1000, stray_threshold=0.5,
            capacity_per_lane={
                "primary": {"urban": 900.0, "rural": 1600.0},
            },
        )
    np.testing.assert_allclose(urban, [4.0])
    np.testing.assert_allclose(attributes.period_time_s[0], np.arange(20, 26))
    np.testing.assert_allclose(attributes.member_lengths_m, [40, 60])
    np.testing.assert_allclose(attributes.member_capacity_vph, [1800, 1800])
    assert attributes.member_classes.tolist() == ["primary_link", "primary_link"]
    assert attributes.screenline_capacity_vph[(0, 1)] == 1800
    pq.write_table(pa.table({
        "edge_key": ["other"], "time_s": [20.0],
    }), periods["am_school_term_weekday"])
    with duckdb.connect() as connection:
        with pytest.raises(ValueError, match="complete cost joins"):
            gridgraph.load_car_grid_attributes(
                connection, graph, edge_file, split_cost_file, source_edge_file,
                source_cost_file, periods, points,
                resolution_m=1000, stray_threshold=0.5,
                capacity_per_lane={
                    "primary": {"urban": 900.0, "rural": 1600.0},
                },
            )


def test_screenline_counts_directed_edges_once_per_boundary_pair(tmp_path):
    source_edges = tmp_path / "source-edges.parquet"
    source_costs = tmp_path / "source-costs.parquet"
    geometries = [
        shapely.LineString([(900, 400), (1100, 400)]),
        shapely.LineString([(1100, 500), (900, 500)]),
        shapely.LineString([(100, 600), (900, 600)]),
        shapely.LineString([
            (900, 700), (1100, 700), (900, 800), (1100, 800),
        ]),
    ]
    edge_keys = [
        "1:0:car:f", "1:0:car:r", "2:0:car:f", "3:0:car:f",
    ]
    pq.write_table(pa.table({
        "edge_key": edge_keys,
        "mode": ["car"] * 4,
        "highway": ["residential"] * 4,
        "lanes": [None] * 4,
        "lanes_bus": [None] * 4,
        "lanes_psv": [None] * 4,
        "motorroad": [False] * 4,
        "geometry_wkb": [shapely.to_wkb(geom) for geom in geometries],
    }), source_edges)
    pq.write_table(pa.table({
        "edge_key": edge_keys, "is_urban": [True] * 4,
    }), source_costs)
    points = pa.table({
        "cell_id": pa.array([0, 1], type=pa.int64()),
    })
    with duckdb.connect() as connection:
        connection.execute("LOAD spatial")
        capacities = gridgraph.compute_screenline_capacities(
            connection, points, source_edges, source_costs,
            resolution_m=1000,
            capacities={"residential": {"urban": 400.0, "rural": 600.0}},
        )
    assert capacities[(0, 1)] == 800
    assert capacities[(1, 0)] == 800


def test_car_report_subcommand_writes_scope_and_ring_aggregates(
    tmp_path, monkeypatch, capsys
):
    root = tmp_path
    base = root / "data" / "base" / "network" / "2021" / "pilot"
    base.mkdir(parents=True)
    points = pa.table({
        "cell_id": pa.array(
            [0, 1, 100000, 100001, 200000, 200001], type=pa.int64()
        ),
        "node_id": pa.array([10, 11, 12, 13, 14, 15], type=pa.int64()),
        "x": [500.0, 1500.0, 500.0, 2500.0, 500.0, 1500.0],
        "y": [500.0, 500.0, 1500.0, 2500.0, 2500.0, 1500.0],
    })
    pq.write_table(points, base / "points_1000m.parquet")
    edge_rows = []
    for from_cell, to_cell, d_north, d_east, time_s, distance_m, urban in (
        (0, 1, 0, 1, 10.0, 1200.0, True),
        (1, 0, 0, -1, 20.0, 1300.0, False),
        (200000, 200001, 0, 1, 10.0, 1400.0, True),
    ):
        row = {
            "from_cell": from_cell,
            "to_cell": to_cell,
            "d_north": d_north,
            "d_east": d_east,
            "ring": "adjacent",
            "time_ff_s": time_s,
            "distance_m": distance_m,
            "straight_m": 1000.0,
            "n_edges": 1,
            "shared_node": False,
            "dominant_class": "residential",
            "urban": urban,
            "capacity_group": f"residential_{'urban' if urban else 'rural'}",
            "bottleneck_class": "residential",
            "stray_share": 0.6,
            "stray_flag": True,
            "capacity_bottleneck_vph": 500.0,
            "capacity_screenline_vph": 1000.0,
        }
        row.update({
            f"time_{period}_s": time_s * (1.1 if urban else 1.0)
            for period in gridgraph._CAR_GRID_PERIODS
        })
        edge_rows.append(row)
    pq.write_table(
        pa.Table.from_pylist(edge_rows, schema=gridgraph.car_grid_edge_schema()),
        base / "grid_car_1000m.parquet",
    )
    pq.write_table(pa.table({
        "from_cell": [0, 0, 1, 1, 200000, 200000],
        "to_cell": [1, 1, 0, 0, 200001, 200001],
        "kind": [
            "road_class", "urban_rural", "road_class", "urban_rural",
            "road_class", "urban_rural",
        ],
        "value": [
            "residential", "urban", "residential", "rural",
            "residential", "urban",
        ],
        "time_s": [10.0, 10.0, 20.0, 20.0, 10.0, 10.0],
    }), base / "grid_car_1000m_splits.parquet")
    pq.write_table(pa.table({
        "from_cell": [0, 200000],
        "to_cell": [100001, 200001],
        "reason": ["unreached", "unreached"],
    }), base / "grid_car_1000m_unreached.parquet")
    boundary = root / "data" / "interim" / "landgrid" / \
        "osm_jobs_gironde_2026_boundary.parquet"
    boundary.parent.mkdir(parents=True)
    pq.write_table(pa.table({
        "geometry_wkb": [shapely.to_wkb(shapely.box(0, 0, 2000, 2000))],
    }), boundary)
    logs = root / "logs"
    logs.mkdir()
    (logs / "2026-12-11_grid_car_edges_summary.md").write_text(
        "# Car edges\n\n- State / area: 2021 / pilot\n- Status: written\n\n"
        "## Stage timings (seconds)\n\n- search and write: 2.000\n",
        encoding="utf-8",
    )
    settings = SimpleNamespace(
        car_grid_edges_pattern="grid_car_1000m.parquet",
        car_grid_splits_pattern="grid_car_1000m_splits.parquet",
        car_grid_unreached_pattern="grid_car_1000m_unreached.parquet",
        points_1000m_pattern="points_1000m.parquet",
        car_grid_resolution_m=1000,
        car_grid_report_path="docs/data/step09_grid_car_pilot.md",
        car_grid_gironde_boundary_path=(
            "data/interim/landgrid/osm_jobs_gironde_2026_boundary.parquet"
        ),
        car_grid_log_directory="logs",
        car_grid_period_files={
            name: f"{name}.parquet" for name in gridgraph._CAR_GRID_PERIODS
        },
    )
    pilot = SimpleNamespace(years=(2021,), paths={"base": "data/base"})
    monkeypatch.setattr(gridgraph, "load_pilot_config", lambda _: pilot)
    monkeypatch.setattr(gridgraph, "load_network_config", lambda _: SimpleNamespace(
        states={2021: "osm-2022"}, gridgraph=settings,
    ))
    assert main(
        ["car-report", "--state", "2021", "--area", "pilot"], root=root
    ) == 0
    report = root / settings.car_grid_report_path
    content = report.read_text(encoding="utf-8")
    assert "Gironde | adjacent | 4 | 32 | 2 | 0 | 1 | 6.2% | 2.1%" in content
    assert "Halo | adjacent | 2 | 16 | 1 | 0 | 1 | 6.2% | 2.1%" in content
    assert "Screenline / bottleneck ratio on orthogonal edges" in content
    assert "`car-edges` total stage time: 2.000 s" in content
    assert "car-report: " in capsys.readouterr().out


def test_bike_report_compares_same_pairs_and_reports_bike_distributions(
    tmp_path, monkeypatch, capsys,
):
    root = tmp_path
    base = root / "data" / "base" / "network" / "2021" / "pilot"
    base.mkdir(parents=True)
    zeros = np.zeros(1)
    bike_graph = csr_from_indexed_edges(
        "bike", np.array([20, 21], dtype=np.int64),
        np.array([0]), np.array([1]),
        {
            "time_s": np.array([10.0]), "distance_m": np.array([1000.0]),
            "energy_kj": zeros, "climb_m": zeros, "separated_length_m": zeros,
            "bike_energy_per_kg_kj_per_kg": zeros,
            "bike_energy_drag_kj": zeros, "bike_pedalling_energy_kj": zeros,
            "bike_energy_step_kj": zeros,
        },
        reference_mass_kg=74, bike_mass_kg=15,
    )
    car_graph = csr_from_indexed_edges(
        "car_local", np.array([10, 11, 12], dtype=np.int64),
        np.array([0, 2]), np.array([2, 1]),
        {"time_s": np.array([4.0, 4.0]), "distance_m": np.array([750.0, 750.0])},
        reference_mass_kg=74, bike_mass_kg=15,
    )
    route_points = pa.table({
        "cell_id": pa.array([0, 1], type=pa.int64()),
        "node_id": pa.array([10, 11], type=pa.int64()),
        "bike_node_id": pa.array([20, 21], type=pa.int64()),
        "x": [500.0, 1500.0], "y": [500.0, 500.0],
    })
    bike_shortcut = next(gridgraph.iter_bike_grid_paths(bike_graph, route_points, 100))
    car_detour = next(gridgraph.iter_car_grid_paths(
        car_graph, route_points, 100, np.zeros(2),
    ))
    bike_path, car_path = bike_shortcut.edges[0], car_detour.edges[0]
    assert bike_path["distance_m"] == 1000
    assert car_path["distance_m"] == 1500
    assert bike_path["time_s"] > car_path["time_ff_s"]
    pq.write_table(pa.table({
        "cell_id": pa.array([0, 1, 2, 3, 200000, 200001], type=pa.int64()),
    }), base / "points_1000m.parquet")
    edge_rows = []
    for from_cell, to_cell, d_east, time_s, energy, stray in (
        (0, 1, 1, 10.0, 4.0, 0.6),
        (200000, 200001, 1, 30.0, 6.0, 0.1),
    ):
        edge_rows.append({
            "from_cell": from_cell,
            "to_cell": to_cell,
            "d_north": 0,
            "d_east": d_east,
            "ring": "adjacent",
            "time_s": time_s,
            "distance_m": bike_path["distance_m"],
            "straight_m": 900.0,
            "n_edges": 2,
            "shared_node": False,
            "energy_kj": energy,
            "energy_per_kg_kj_per_kg": 0.01,
            "energy_drag_kj": 1.0,
            "pedalling_energy_kj": 1.0,
            "energy_step_kj": 0.0,
            "climb_m": 10.0,
            "separated_length_m": 250.0,
            "zero_speed_segments": 1,
            "stray_share": stray,
            "stray_flag": stray > 0.5,
        })
    for from_cell, to_cell, distance, shared in (
        (1, 0, 1600.0, False),
        (1, 2, 1000.0, False),
        (2, 1, 1000.0, False),
        (2, 3, 0.0, True),
        (3, 2, 1000.0, False),
    ):
        edge_rows.append({
            **edge_rows[0], "from_cell": from_cell, "to_cell": to_cell,
            "distance_m": distance, "shared_node": shared,
        })
    pq.write_table(
        pa.Table.from_pylist(edge_rows, schema=gridgraph.bike_grid_edge_schema()),
        base / "grid_bike_1000m.parquet",
    )
    pq.write_table(pa.table({
        "from_cell": [0, 200001],
        "to_cell": [2, 200000],
        "reason": ["unreached", "unreached"],
    }), base / "grid_bike_1000m_unreached.parquet")
    pq.write_table(pa.table({
        "from_cell": [0, 1, 1, 2, 2, 3, 200000, 0],
        "to_cell": [1, 0, 2, 1, 3, 2, 200001, 2],
        "time_ff_s": [car_path["time_ff_s"], 20.0, 20.0, 20.0, 20.0, 20.0, 25.0, 10.0],
        "distance_m": [
            car_path["distance_m"], 1200.0, 1001.0, 999.0,
            500.0, 0.0, 1200.0, 3000.0,
        ],
        "shared_node": [False, False, False, False, False, True, False, False],
    }), base / "grid_car_1000m.parquet")
    boundary = root / "data" / "interim" / "landgrid" / \
        "osm_jobs_gironde_2026_boundary.parquet"
    boundary.parent.mkdir(parents=True)
    pq.write_table(pa.table({
        "geometry_wkb": [shapely.to_wkb(shapely.box(0, 0, 4000, 2000))],
    }), boundary)
    logs = root / "logs"
    logs.mkdir()
    (logs / "2026-12-11_grid_bike_edges_summary.md").write_text(
        "# Bike edges\n\n- State / area: 2021 / pilot\n- Status: written\n\n"
        "## Stage timings (seconds)\n\n- search and write: 3.000\n",
        encoding="utf-8",
    )
    settings = SimpleNamespace(
        bike_grid_edges_pattern="grid_bike_1000m.parquet",
        bike_grid_unreached_pattern="grid_bike_1000m_unreached.parquet",
        bike_grid_report_path="docs/data/step09_grid_bike_pilot.md",
        bike_report_distance_tolerance_m=1.0,
        car_grid_edges_pattern="grid_car_1000m.parquet",
        points_1000m_pattern="points_1000m.parquet",
        car_grid_resolution_m=1000,
        car_grid_gironde_boundary_path=(
            "data/interim/landgrid/osm_jobs_gironde_2026_boundary.parquet"
        ),
        car_grid_log_directory="logs",
    )
    pilot = SimpleNamespace(years=(2021,), paths={"base": "data/base"})
    monkeypatch.setattr(gridgraph, "load_pilot_config", lambda _: pilot)
    monkeypatch.setattr(gridgraph, "load_network_config", lambda _: SimpleNamespace(
        states={2021: "osm-2022"}, gridgraph=settings,
    ))
    assert main(
        ["bike-report", "--state", "2021", "--area", "pilot"], root=root
    ) == 0
    content = (root / settings.bike_grid_report_path).read_text(encoding="utf-8")
    assert "# Bike grid pilot report" in content
    assert "Gironde | adjacent | 4 | 32 | 6 | 1 | 0" in content
    assert "Gironde | outer | 4 | 32 | 0 | 0 | 1" in content
    assert "Halo | adjacent | 2 | 16 | 1 | 0 | 1" in content
    assert "Bike against car on the same pairs" in content
    assert "| Gironde | adjacent | 6 | 0.50 | 0.50 | 0.88 |" in content
    assert "| Gironde | adjacent | 4 | 25.0% | 25.0% | 1.00 |" in content
    assert "Climb, separated infrastructure and energy" in content
    assert "`bike-edges` total stage time: 3.000 s" in content
    assert "bike-report: " in capsys.readouterr().out


@pytest.mark.parametrize("area", ["pilot", "scenario=cap45"])
def test_car_edges_cli_checkpoints_and_rebuilds_on_period_change(
    tmp_path, monkeypatch, area
):
    root = tmp_path
    config_dir = root / "config"
    config_dir.mkdir()
    (config_dir / "pilot.yaml").write_text("synthetic: true", encoding="utf-8")
    (config_dir / "network.yaml").write_text("synthetic: true", encoding="utf-8")
    base = root / "data" / "base" / "network" / "2021" / area
    split = base / "_split"
    graph_dir = base / "graph"
    split.mkdir(parents=True)
    graph_dir.mkdir()
    pq.write_table(pa.table({
        "edge_key": ["a", "b"],
        "geometry_wkb": [
            shapely.to_wkb(shapely.LineString([(500, 500), (1500, 500)])),
            shapely.to_wkb(shapely.LineString([(1500, 500), (500, 500)])),
        ],
    }), split / "edges.parquet")
    pq.write_table(pa.table({
        "edge_key": ["a", "b"], "mode": ["car", "car"],
        "highway": ["primary", "primary"], "lanes": ["2", "2"],
        "lanes_bus": [None, None], "lanes_psv": [None, None],
        "motorroad": [False, False],
        "geometry_wkb": [
            shapely.to_wkb(shapely.LineString([(500, 500), (1500, 500)])),
            shapely.to_wkb(shapely.LineString([(1500, 500), (500, 500)])),
        ],
    }), base / "edges.parquet")
    costs = pa.table({
        "edge_key": ["a", "b"], "car_time_s": [10.0, 20.0],
        "length_m": [1000.0, 1000.0], "is_urban": [True, False],
    })
    pq.write_table(costs, split / "edge_costs.parquet")
    pq.write_table(costs, base / "edge_costs.parquet")
    points = pa.table({
        "cell_id": pa.array([0, 1], type=pa.int64()),
        "node_id": pa.array([10, 11], type=pa.int64()),
        "x": [500.0, 1500.0], "y": [500.0, 500.0],
    })
    pq.write_table(points, base / "points_1000m.parquet")
    period_files = {}
    for period in gridgraph._CAR_GRID_PERIODS:
        period_files[period] = f"{period}.parquet"
        pq.write_table(pa.table({
            "edge_key": ["a", "b"], "time_s": [12.0, 24.0],
        }), base / period_files[period])
    graph = csr_from_indexed_edges(
        "car_local", np.array([10, 11], dtype=np.int64),
        np.array([0, 1]), np.array([1, 0]),
        {"time_s": np.array([10, 20]), "distance_m": np.array([1000, 1000])},
        reference_mass_kg=74, bike_mass_kg=15,
    )
    save_graph(graph, graph_dir / "car_local.npz")
    pilot = SimpleNamespace(years=(2021,), paths={
        "base": "data/base", "interim": "data/interim",
    })
    settings = SimpleNamespace(
        points_1000m_pattern="points_1000m.parquet",
        car_grid_edges_pattern="grid_car_1000m.parquet",
        car_grid_splits_pattern="grid_car_1000m_splits.parquet",
        car_grid_unreached_pattern="grid_car_1000m_unreached.parquet",
        car_grid_checkpoint_pattern=".grid_car_1000m.checkpoint.json",
        car_grid_period_files=period_files,
        car_grid_cutoff_s=600.0, car_grid_resolution_m=1000,
        car_grid_stray_threshold=0.5, car_grid_log_directory="logs",
        cell_block_size=1, car_grid_parts_directory="grid_car_1000m.parts",
        capacity_per_lane_vph={
            "primary": {"urban": 900.0, "rural": 1600.0},
        },
    )
    monkeypatch.setattr(gridgraph, "load_pilot_config", lambda _: pilot)
    monkeypatch.setattr(gridgraph, "load_network_config", lambda _: SimpleNamespace(
        states={2021: "osm-2022"}, gridgraph=settings,
        national_car_periods=("am_school_term_weekday",),
    ))
    args = ["car-edges", "--state", "2021", "--area", area]
    assert main(args, root=root) == 0
    output = base / settings.car_grid_edges_pattern
    assert pq.read_table(output).column("time_am_school_term_weekday_s").to_pylist() \
        == [12.0, 24.0]
    if area == "scenario=cap45":
        assert "time_pm_school_term_weekday_s" not in pq.read_schema(output).names
    else:
        assert "time_pm_school_term_weekday_s" in pq.read_schema(output).names
    checkpoint = root / "data" / "interim" / "network" / "2021" / area / \
        settings.car_grid_checkpoint_pattern
    assert checkpoint.is_file()
    first = output.stat().st_mtime_ns
    assert main(args, root=root) == 0
    assert output.stat().st_mtime_ns == first
    pq.write_table(pa.table({
        "edge_key": ["a", "b"], "time_s": [13.0, 26.0],
    }), base / period_files["am_school_term_weekday"])
    assert main(args, root=root) == 0
    assert pq.read_table(output).column("time_am_school_term_weekday_s").to_pylist() \
        == [13.0, 26.0]
    writes = []
    writer = gridgraph.write_car_grid_paths

    def count_write(*args, **kwargs):
        writes.append(1)
        return writer(*args, **kwargs)

    monkeypatch.setattr(gridgraph, "write_car_grid_paths", count_write)
    assert main([*args, "--force"], root=root) == 0
    assert len(writes) == 2
    suffix = "_2021_scenario=cap45" if area == "scenario=cap45" else ""
    assert list((root / "logs").glob(f"*_grid_car_edges{suffix}_summary.md"))


def test_car_grid_batches_resume_only_completed_parts(tmp_path, monkeypatch):
    graph = csr_from_indexed_edges(
        "car_local", np.array([10, 11], dtype=np.int64),
        np.array([0, 1]), np.array([1, 0]),
        {"time_s": np.array([10, 20]), "distance_m": np.array([1000, 1000])},
        reference_mass_kg=74, bike_mass_kg=15,
    )
    points = pa.table({
        "cell_id": pa.array([0, 1], type=pa.int64()),
        "node_id": pa.array([10, 11], type=pa.int64()),
        "x": [500.0, 1500.0], "y": [500.0, 500.0],
    })
    attributes = gridgraph.CarGridAttributes(
        period_time_s=np.tile(graph.weights["time_s"][:, None], (1, 6)),
        member_geometries=np.array([
            shapely.LineString([(500, 500), (1500, 500)]),
            shapely.LineString([(1500, 500), (500, 500)]),
        ], dtype=object),
        member_lengths_m=np.array([1000.0, 1000.0]),
        member_capacity_vph=np.array([400.0, 400.0]),
        member_classes=np.array(["residential", "residential"], dtype=object),
        screenline_capacity_vph={},
        resolution_m=1000,
        stray_threshold=0.5,
    )
    outputs = tuple(tmp_path / name for name in ("edges", "splits", "unreached"))
    build = gridgraph.write_car_grid_paths
    calls = []

    def fail_second(*args, **kwargs):
        calls.append(tuple(kwargs["origin_indices"]))
        if len(calls) == 2:
            raise RuntimeError("interrupted")
        return build(*args, **kwargs)

    monkeypatch.setattr(gridgraph, "write_car_grid_paths", fail_second)
    with pytest.raises(RuntimeError, match="interrupted"):
        gridgraph.write_car_grid_batches(
            graph, points, 600, np.array([10.0, 0.0]), attributes, outputs,
            tmp_path / "parts", "fingerprint", 1, tmp_path / "run.log",
        )
    calls.clear()
    monkeypatch.setattr(gridgraph, "write_car_grid_paths", lambda *args, **kwargs: (
        calls.append(tuple(kwargs["origin_indices"])) or build(*args, **kwargs)
    ))
    counts = gridgraph.write_car_grid_batches(
        graph, points, 600, np.array([10.0, 0.0]), attributes, outputs,
        tmp_path / "parts", "fingerprint", 1, tmp_path / "run.log",
    )
    assert calls == [(1,)]
    assert counts[0] == 2
    assert pq.read_table(outputs[0]).num_rows == 2
    core_points = points.append_column("core", pa.array([True, False]))
    counts = gridgraph.write_car_grid_batches(
        graph, core_points, 600, np.array([10.0, 0.0]), attributes, outputs,
        tmp_path / "parts", "core-fingerprint", 1, tmp_path / "run.log",
        core_only=True,
    )
    assert counts[0] == 1
    edges = pq.read_table(outputs[0]).to_pylist()
    assert [(row["from_cell"], row["to_cell"]) for row in edges] == [(0, 1)]


def test_core_grid_requires_valid_core_flags():
    with pytest.raises(ValueError, match="requires a core flag"):
        gridgraph._core_origin_mask(pa.table({"cell_id": [1]}), True)
    with pytest.raises(ValueError, match="non-null booleans"):
        gridgraph._core_origin_mask(pa.table({"core": [True, None]}), True)


def test_weighted_median_is_not_cell_centre_snap():
    result = select_representative_point(
        node_ids=np.array([1, 2]),
        node_xy=np.array([[20.0, 100.0], [100.0, 100.0]]),
        weights_xy=np.array([[10.0, 100.0], [180.0, 100.0]]),
        weights=np.array([9.0, 1.0]),
        lower_xy=np.array([0.0, 0.0]),
        resolution=200,
    )
    assert result.node_id == 1
    assert result.in_cell
    assert result.n_candidates == 2
    assert result.total_weight == 10


def test_report_nature_boundary_reachability():
    polygons = pa.table({
        "class": ["forest", "forest", "park"],
        "inside_core": [True, False, True],
        "area_m2": [10000.0, 40000.0, 2500.0],
        "geom": [
            shapely.to_wkb(shapely.box(10, 10, 90, 90)),
            shapely.to_wkb(shapely.box(210, 10, 290, 90)),
            shapely.to_wkb(shapely.box(410, 10, 490, 90)),
        ],
    })
    rows = gridgraph._nature_reachability(
        polygons, np.array([0, 2], dtype=np.int64), 200, 20.0
    )
    assert rows[("forest", True)] == (1, 0, 0.0, 0.0)
    assert rows[("forest", False)] == (1, 1, 4.0, 4.0)
    assert rows[("park", True)] == (1, 0, 0.0, 0.0)


def test_report_dwelling_gain_uses_all_cells_and_different_nodes():
    points = pa.table({
        "cell_id": [0, 1],
        "node_id": [1, 3],
        "x": [20.0, 300.0],
        "y": [100.0, 100.0],
        "inside_core": [True, True],
        "total_weight": [10.0, 10.0],
    })
    dwellings = pa.table({
        "cell_id": [0, 0, 1],
        "x": [10.0, 180.0, 300.0],
        "y": [100.0, 100.0, 100.0],
        "weight": [9.0, 1.0, 10.0],
    })
    rows = gridgraph._dwelling_gain(
        points, dwellings, np.array([1, 2, 3]),
        np.array([[20.0, 100.0], [100.0, 100.0], [300.0, 100.0]]),
        200,
    )
    count, different, median, p90, weighted = rows[True]
    assert (count, different) == (2, 1)
    assert median == pytest.approx(64.0)
    assert p90 == pytest.approx(64.0)
    assert weighted == pytest.approx(32.0)
    mismatched = points.set_column(
        points.schema.get_field_index("total_weight"), "total_weight",
        pa.array([9.0, 10.0]),
    )
    with pytest.raises(ValueError, match="restaged dwelling totals"):
        gridgraph._dwelling_gain(
            mismatched, dwellings, np.array([1, 2, 3]),
            np.array([[20.0, 100.0], [100.0, 100.0], [300.0, 100.0]]),
            200,
        )


def test_empty_cell_uses_candidate_nearest_weighted_centre():
    result = select_representative_point(
        node_ids=np.array([4, 5]),
        node_xy=np.array([[210.0, 100.0], [400.0, 100.0]]),
        weights_xy=np.array([[190.0, 100.0]]),
        weights=np.array([1.0]),
        lower_xy=np.array([0.0, 0.0]),
        resolution=200,
    )
    assert result.node_id == 4
    assert not result.in_cell
    assert result.n_candidates == 0
    assert result.distance_to_weighted_centre_m == pytest.approx(20.0)


def test_equal_objective_breaks_ties_by_node_id():
    result = select_representative_point(
        node_ids=np.array([9, 3]),
        node_xy=np.array([[90.0, 100.0], [110.0, 100.0]]),
        weights_xy=np.array([[100.0, 100.0]]),
        weights=np.array([1.0]),
        lower_xy=np.array([0.0, 0.0]),
        resolution=200,
    )
    assert result.node_id == 3


def test_split_projection_chooses_edge_nearest_weighted_centre():
    connection = duckdb.connect()
    try:
        connection.execute("LOAD spatial")
        connection.execute("""
            CREATE TEMP TABLE _candidate_crossings_200 AS
            SELECT 0::BIGINT AS cell_id, 'a' AS edge_key,
                   NULL::VARCHAR AS reverse_edge_key,
                   NULL::VARCHAR AS bike_edge_key,
                   NULL::VARCHAR AS bike_reverse_edge_key,
                   ST_AsWKB(ST_GeomFromText('LINESTRING (10 20, 100 20)'))
                       AS clipped_wkb,
                   ST_AsWKB(ST_GeomFromText('LINESTRING (10 20, 100 20)'))
                       AS geometry_wkb
            UNION ALL
            SELECT 0::BIGINT, 'b', NULL, NULL, NULL,
                   ST_AsWKB(ST_GeomFromText('LINESTRING (50 60, 50 120)')),
                   ST_AsWKB(ST_GeomFromText('LINESTRING (50 60, 50 120)'))
        """)

        rows = gridgraph._point_projection_rows(
            connection,
            200,
            np.array([0], dtype=np.int64),
            np.array([[50.0, 80.0]]),
        )
    finally:
        connection.close()

    assert rows.column("edge_key").to_pylist() == ["b"]
    assert rows.column("x").to_pylist() == pytest.approx([50.0])
    assert rows.column("y").to_pylist() == pytest.approx([80.0])
    assert rows.column("fraction").to_pylist() == pytest.approx([1 / 3])


def test_nature_sampling_discovers_cells_from_boundary_segments():
    connection = duckdb.connect()
    try:
        connection.execute("LOAD spatial")
        connection.execute("""
            CREATE TEMP TABLE _point_weights_200 (
                cell_id BIGINT, source VARCHAR, x DOUBLE, y DOUBLE, weight DOUBLE
            )
        """)
        connection.execute("""
            CREATE TEMP TABLE _point_cells_200 AS
            SELECT cell_id, 2021::INTEGER AS source_year, true AS nature
            FROM (VALUES (0::BIGINT), (1), (100000), (100001)) AS cells(cell_id)
        """)
        connection.execute("""
            CREATE TEMP TABLE _point_nature_boundaries AS
            SELECT 2021::INTEGER AS year, 'park' AS class,
                   ST_GeomFromText(
                       'LINESTRING (50 50, 350 50, 350 350, 50 350, 50 50)'
                   ) AS geom
        """)

        gridgraph._append_nature_weights(connection, 200, 50.0)
        samples = connection.execute("""
            SELECT cell_id, count(*) AS sample_count,
                   max(ST_Distance(ST_Point(x, y), boundary.geom)) AS max_distance
            FROM _point_weights_200
            CROSS JOIN _point_nature_boundaries AS boundary
            GROUP BY cell_id ORDER BY cell_id
        """).fetchall()
    finally:
        connection.close()

    assert samples == [
        (0, 6, pytest.approx(0.0)),
        (1, 6, pytest.approx(0.0)),
        (100000, 6, pytest.approx(0.0)),
        (100001, 6, pytest.approx(0.0)),
    ]

    connection = duckdb.connect()
    try:
        connection.execute("LOAD spatial")
        connection.execute("""
            CREATE TEMP TABLE _point_weights_200 (
                cell_id BIGINT, source VARCHAR, x DOUBLE, y DOUBLE, weight DOUBLE
            )
        """)
        connection.execute("""
            CREATE TEMP TABLE _point_cells_200 AS
            SELECT 0::BIGINT AS cell_id, 2021::INTEGER AS source_year,
                   true AS nature
        """)
        connection.execute("""
            CREATE TEMP TABLE _point_nature_boundaries AS
            SELECT 2021::INTEGER AS year, 'park' AS class,
                   ST_GeomFromText('LINESTRING (10 10, 100 10, 100 60)') AS geom
        """)
        gridgraph._append_nature_weights(connection, 200, 50.0)
        coordinates = connection.execute(
            "SELECT x, y FROM _point_weights_200"
        ).fetchall()
    finally:
        connection.close()

    assert sorted(coordinates) == [
        (35.0, 10.0),
        (85.0, 10.0),
        (100.0, 40.0),
    ]


def test_pilot_halo_cache_is_reused_and_rebuilt_when_stale(tmp_path, monkeypatch):
    contours = tmp_path / "contours.geojson"
    contours.write_text(
        """
        {"type":"FeatureCollection","features":[
          {"type":"Feature","properties":{"departement":"01"},
           "geometry":{"type":"Polygon","coordinates":[[
             [1,46],[1.01,46],[1.01,46.01],[1,46.01],[1,46]
           ]]}}
        ]}
        """,
        encoding="utf-8",
    )
    cache = tmp_path / "pilot_halo.parquet"
    connection = duckdb.connect()
    builder = gridgraph._build_point_pilot_halo
    try:
        connection.execute("LOAD spatial")
        fingerprint = gridgraph._pilot_halo_fingerprint(contours, "01", 0.1)
        gridgraph._load_or_build_point_pilot_halo(
            connection, contours, "01", 0.1, cache
        )
        assert cache.is_file()
        marker = cache.with_suffix(".json")
        assert json.loads(marker.read_text(encoding="utf-8")) == {
            "fingerprint": fingerprint
        }

        def unexpected_rebuild(*_args):
            raise AssertionError("matching halo cache should be reused")

        monkeypatch.setattr(
            gridgraph, "_pilot_halo_fingerprint", lambda *_args: fingerprint
        )
        monkeypatch.setattr(
            gridgraph, "_build_point_pilot_halo", unexpected_rebuild
        )
        gridgraph._load_or_build_point_pilot_halo(
            connection, contours, "01", 0.1, cache
        )

        monkeypatch.setattr(
            gridgraph, "_pilot_halo_fingerprint", lambda *_args: "stale"
        )
        monkeypatch.setattr(gridgraph, "_build_point_pilot_halo", builder)
        gridgraph._load_or_build_point_pilot_halo(
            connection, contours, "01", 0.1, cache
        )
        assert json.loads(marker.read_text(encoding="utf-8")) == {
            "fingerprint": "stale"
        }
    finally:
        connection.close()


def test_weight_fallback_uses_first_nonempty_positive_source():
    candidates = {
        "dwellings": np.array([]),
        "premises": np.array([0.0, 3.0]),
        "services": np.array([1.0]),
        "nature": np.array([1.0]),
    }
    assert choose_weight_source(candidates) == "premises"
    assert choose_weight_source({}) == "centre"


def test_local_candidates_use_uncontracted_filtered_scc():
    sources = np.array([1, 2, 2, 3, 10, 11, 3, 4, 3, 5, 3, 6])
    targets = np.array([2, 1, 3, 2, 11, 10, 4, 3, 5, 3, 6, 3])
    highways = np.array(
        [
            "residential",
            "residential",
            "primary",
            "primary",
            "residential",
            "residential",
            "service",
            "service",
            "trunk",
            "trunk",
            "track",
            "track",
        ]
    )
    motorroad = np.array([False] * 8 + [True, True, False, False])
    result = local_car_candidates(
        sources,
        targets,
        highways,
        motorroad,
        allowed_classes={"residential", "primary", "trunk"},
    )
    np.testing.assert_array_equal(result, [1, 2, 3])


def test_foot_candidates_exclude_nodes_only_weakly_connected():
    result = foot_candidates(
        np.array([1, 2, 3, 3, 5]), np.array([2, 3, 1, 4, 6])
    )
    np.testing.assert_array_equal(result, [1, 2, 3])


def test_bike_points_keep_common_nodes_and_snap_car_only_nodes():
    result = nearest_bike_nodes(
        np.array([10, 20, 30]),
        np.array([[0.0, 0.0], [10.0, 10.0], [5.0, 0.0]]),
        np.array([10, 40, 50]),
        np.array([[0.0, 0.0], [9.0, 10.0], [10.0, 0.0]]),
    )
    np.testing.assert_array_equal(result, [10, 40, 10])


def test_graph_freshness_rejects_graph_older_than_any_input(tmp_path):
    source = tmp_path / "edges"
    graph = tmp_path / "graph"
    source.write_bytes(b"source")
    graph.write_bytes(b"graph")
    os.utime(graph, ns=(1, 1))
    with pytest.raises(ValueError, match="stale"):
        check_graph_freshness([graph], [source])
    os.utime(graph, ns=(source.stat().st_mtime_ns + 1,) * 2)
    check_graph_freshness([graph], [source])


def test_point_fingerprint_changes_with_input_and_logic(tmp_path):
    source = tmp_path / "source"
    source.write_bytes(b"before")
    initial = point_fingerprint([source], b"logic")
    assert point_fingerprint([source], b"logic") == initial
    assert point_fingerprint([source], b"changed") != initial
    source.write_bytes(b"after")
    assert point_fingerprint([source], b"logic") != initial


def test_checkpoint_only_reuses_unchanged_outputs_and_signature(tmp_path):
    marker = tmp_path / "checkpoint.json"
    output = tmp_path / "points.parquet"
    output.write_bytes(b"points")
    assert not checkpoint_matches(marker, "first", [output])
    write_point_checkpoint(marker, "first", [output])
    assert checkpoint_matches(marker, "first", [output])
    assert not checkpoint_matches(marker, "different", [output])
    output.write_bytes(b"changed")
    assert not checkpoint_matches(marker, "first", [output])
    output.unlink()
    assert not checkpoint_matches(marker, "first", [output])
    with pytest.raises(ValueError, match="requires outputs"):
        checkpoint_matches(marker, "first", [])


def test_premises_reconciliation_detects_missing_and_changed_groups(tmp_path):
    with duckdb.connect() as connection:
        connection.execute("""
            CREATE TABLE premises_aggregated AS
            SELECT 1::BIGINT AS cell_id, '33001' AS commune, 'GZ' AS job_group,
                   23.0::DOUBLE AS weight
        """)
        expected = tmp_path / "premises.parquet"
        connection.execute(
            "COPY premises_aggregated TO ? (FORMAT PARQUET)", [str(expected)]
        )
        reconcile_premises(connection, expected)
        connection.execute("UPDATE premises_aggregated SET weight = 24")
        with pytest.raises(ValueError, match="premises"):
            reconcile_premises(connection, expected)
        connection.execute("DELETE FROM premises_aggregated")
        with pytest.raises(ValueError, match="premises"):
            reconcile_premises(connection, expected)


def test_premises_staging_uses_shared_builder_and_checks_saved_totals(tmp_path):
    source = tmp_path / "source.parquet"
    expected = tmp_path / "expected.parquet"
    with duckdb.connect() as connection:
        connection.execute(
            """
            COPY (SELECT '33001' AS idcom, 1000.0 AS X, 2000.0 AS Y,
                '4' AS dteloc, '0510Z' AS cconac, 'UE' AS cconlc,
                'BUR1' AS typeact, 23.0 AS sprincp, 0.0 AS slocal,
                0.0 AS stoth, 'X' AS catpro2)
            TO ? (FORMAT PARQUET)
        """,
            [str(source)],
        )
        connection.execute(
            """
            COPY (SELECT 1000005::BIGINT AS cell_id, '33001' AS commune,
                         'BE' AS job_group, 23.0::DOUBLE AS weight)
            TO ? (FORMAT PARQUET)
        """,
            [str(expected)],
        )
        prepare_premises_weights(
            connection,
            [source],
            {"33001": "33001"},
            {"33001": "epci"},
            load_jobs_config().premises,
            200,
            expected,
        )
        assert connection.sql(
            "SELECT x, y, weight FROM premises_scoped"
        ).fetchone() == (1000.0, 2000.0, 23.0)


def test_point_graph_check_accepts_mode_specific_nodes_and_cli(tmp_path, capsys):
    p200 = tmp_path / "points_200m.parquet"
    p1000 = tmp_path / "points_1000m.parquet"
    pq.write_table(pa.table({"node_id": [3, 3]}), p200)
    pq.write_table(pa.table({"node_id": [1, 2], "bike_node_id": [1, 4]}), p1000)
    for mode, ids in (
        ("car", [1, 2]), ("bike", [1, 4]), ("foot", [3]), ("car_local", [1, 2])
    ):
        np.savez(
            tmp_path / f"{mode}.npz",
            mode=np.array(mode),
            build_version=np.array(2),
            node_ids=np.array(ids, dtype=np.int64),
        )
    counts = check_point_graph_membership(p200, p1000, tmp_path)
    assert counts == {"car": 2, "bike": 2, "foot": 1, "car_local": 2}
    assert main(
        [
            "check",
            "--points-200m",
            str(p200),
            "--points-1000m",
            str(p1000),
            "--graph-directory",
            str(tmp_path),
        ]
    ) == 0
    assert "car" in capsys.readouterr().out


@pytest.mark.parametrize("missing_mode", [None, "car", "bike", "foot", "car_local"])
def test_point_graph_check_includes_split_nodes(tmp_path, missing_mode):
    p200 = tmp_path / "points_200m.parquet"
    p1000 = tmp_path / "points_1000m.parquet"
    pq.write_table(pa.table({"node_id": [-10]}), p200)
    pq.write_table(pa.table({"node_id": [-20], "bike_node_id": [-20]}), p1000)
    for mode, node_id in (
        ("car", -20), ("bike", -20), ("foot", -10), ("car_local", -20)
    ):
        ids = [node_id] if mode != missing_mode else [1]
        np.savez(
            tmp_path / f"{mode}.npz",
            mode=np.array(mode),
            build_version=np.array(2),
            node_ids=np.array(ids, dtype=np.int64),
        )
    if missing_mode is None:
        assert check_point_graph_membership(p200, p1000, tmp_path) == {
            "car": 1,
            "bike": 1,
            "foot": 1,
            "car_local": 1,
        }
    else:
        with pytest.raises(ValueError, match=rf"{missing_mode}.*missing"):
            check_point_graph_membership(p200, p1000, tmp_path)


def test_point_graph_check_rejects_missing_stale_or_wrong_mode(tmp_path):
    p200 = tmp_path / "points_200m.parquet"
    p1000 = tmp_path / "points_1000m.parquet"
    pq.write_table(pa.table({"node_id": [3]}), p200)
    pq.write_table(pa.table({"node_id": [1], "bike_node_id": [2]}), p1000)
    for mode, ids in (
        ("car", [1]), ("bike", [9]), ("foot", [3]), ("car_local", [1])
    ):
        np.savez(
            tmp_path / f"{mode}.npz",
            mode=np.array(mode),
            build_version=np.array(2),
            node_ids=np.array(ids, dtype=np.int64),
        )
    with pytest.raises(ValueError, match="bike.*missing"):
        check_point_graph_membership(p200, p1000, tmp_path)
    np.savez(
        tmp_path / "bike.npz",
        mode=np.array("car"),
        build_version=np.array(2),
        node_ids=np.array([2], dtype=np.int64),
    )
    with pytest.raises(ValueError, match="bike.*mode"):
        check_point_graph_membership(p200, p1000, tmp_path)
    os.utime(tmp_path / "foot.npz", ns=(1, 1))
    with pytest.raises(ValueError, match="stale"):
        check_point_graph_membership(p200, p1000, tmp_path)


@pytest.mark.parametrize("occupied_count", [1, 8193])
def test_dwelling_staging_preserves_read_batches_during_inserts(
    tmp_path, occupied_count
):
    """Sections 4.2/6.3: retain every occupied dwelling across read batches."""
    config = gridgraph.load_origins_config("config/origins.yaml")
    vintage = config.vintages[2022]
    source = tmp_path / "ff2022.parquet"
    later = tmp_path / "ff2024.parquet"
    count = occupied_count + 2
    xs = [100.0 + index / 1000 for index in range(count)]
    pq.write_table(
        pa.table(
            {
                "idlocal": list(range(count)),
                "X": xs,
                "Y": [100.0] * count,
                "logh": [config.logh] * count,
                "ccthp": [config.owner_code] * occupied_count
                + [config.vacant_code, config.owner_code],
                vintage.second_home_column: ["RPPO"] * count,
            }
        ),
        source,
    )
    pq.write_table(
        pa.table(
            {
                "idlocal": list(range(count)),
                "rppo_rs": ["RPPO"] * (count - 1) + [vintage.second_home_code],
            }
        ),
        later,
    )
    with duckdb.connect() as connection:
        for resolution in (200, 1000):
            connection.execute(
                f"CREATE TEMP TABLE _point_cells_{resolution} AS "
                "SELECT 0::BIGINT AS cell_id"
            )
        gridgraph._stage_occupied_dwelling_locations(
            connection, [source], [later], config, 2022, (200, 1000)
        )
        result = connection.execute(
            "SELECT x, y FROM _point_dwelling_locations ORDER BY x"
        ).fetchall()
    assert len(result) == occupied_count
    np.testing.assert_allclose(
        result, np.column_stack((xs[:occupied_count], [100.0] * occupied_count)),
        rtol=0, atol=1e-10,
    )


@pytest.mark.parametrize("bike_accessible", [True, False])
def test_points_command_builds_outputs_and_honours_checkpoint(
    tmp_path, monkeypatch, capsys, bike_accessible
):
    root = tmp_path

    def write_parquet(relative, table):
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        pq.write_table(table, path)
        return path

    for name in (
        "network.yaml",
        "pilot.yaml",
        "origins.yaml",
        "jobs.yaml",
        "services.yaml",
        "nature.yaml",
        "sources.yaml",
    ):
        (root / "config").mkdir(exist_ok=True)
        (root / "config" / name).write_text("synthetic\n", encoding="utf-8")
    (root / "config" / "areas.yaml").write_text(
        "network_halo_km: 0.05\n", encoding="utf-8"
    )

    inputs = {}
    for year in (2021, 2023):
        inputs[year] = {}
        for resolution in (200, 1000):
            def ids(index):
                return (index * 1000) // resolution

            is_200m = resolution == 200
            origins_rows = [(ids(0), 100.0)] if year == 2021 else []
            jobs_rows = (
                [
                    (ids(1), 0.5),
                    (ids(4), 2.0),
                    (ids(5), 1.0),
                    (ids(7), 2.0),
                    (ids(10), 2.0),
                ]
                if year == 2021
                else []
            )
            services_rows = (
                [(ids(2), 1.0, "baseline"), (2, 1.0, "baseline")]
                if year == 2021
                else [(ids(6), 1.0, "baseline")]
            )
            nature_rows = (
                [(ids(3), 1.0), (ids(60), 1.0)] if year == 2021 else []
            )
            origins_name = "ind" if is_200m else "individuals"
            inputs[year][resolution] = {
                "origins": write_parquet(
                    f"inputs/{year}_{resolution}_origins.parquet",
                    pa.table(
                        {
                            "cell_id": pa.array(
                                [row[0] for row in origins_rows], type=pa.int64()
                            ),
                            origins_name: pa.array(
                                [row[1] for row in origins_rows],
                                type=pa.float64(),
                            ),
                        }
                    ),
                ),
                "jobs": write_parquet(
                    f"inputs/{year}_{resolution}_jobs.parquet",
                    pa.table(
                        {
                            "cell_id": pa.array(
                                [row[0] for row in jobs_rows], type=pa.int64()
                            ),
                            "jobs": pa.array(
                                [row[1] for row in jobs_rows], type=pa.float64()
                            ),
                        }
                    ),
                ),
                "services": write_parquet(
                    f"inputs/{year}_{resolution}_services.parquet",
                    pa.table(
                        {
                            "cell_id": pa.array(
                                [row[0] for row in services_rows], type=pa.int64()
                            ),
                            "count": pa.array(
                                [row[1] for row in services_rows],
                                type=pa.float64(),
                            ),
                            "scenario": [row[2] for row in services_rows],
                        }
                    ),
                ),
                "nature": write_parquet(
                    f"inputs/{year}_{resolution}_nature.parquet",
                    pa.table(
                        {
                            "cell_id": pa.array(
                                [row[0] for row in nature_rows], type=pa.int64()
                            ),
                            "access_points": pa.array(
                                [row[1] for row in nature_rows],
                                type=pa.float64(),
                            ),
                        }
                    ),
                ),
            }

    service_points = {
        2021: write_parquet(
            "data/interim/services/2021_points.parquet",
            pa.table(
                {
                    "x": [500.0, 2100.0],
                    "y": [100.0, 100.0],
                    "cell_id_200m": [2, 10],
                    "cell_id_1km": [0, 2],
                }
            ),
        ),
        2023: write_parquet(
            "data/interim/services/2023_points.parquet",
            pa.table(
                {
                    "x": [6100.0],
                    "y": [100.0],
                    "cell_id_200m": [30],
                    "cell_id_1km": [6],
                }
            ),
        ),
    }
    nature_paths = {
        year: write_parquet(
            f"data/interim/nature/{year}_polygons.parquet",
            pa.table({"class": pa.array([], type=pa.string())}),
        )
        for year in (2021, 2023)
    }
    for relative in (
        "data/interim/epci.parquet",
        "data/interim/passage.parquet",
        "data/interim/contours.parquet",
        "data/interim/ff/2022_01.parquet",
        "data/interim/ff/2024_01.parquet",
        "data/interim/jobs/2021.parquet",
        "data/interim/jobs/2023.parquet",
    ):
        write_parquet(relative, pa.table({"placeholder": pa.array([], pa.int8())}))

    car_positions = [100.0, 1100.0, 2100.0, 3100.0, 4100.0, 6100.0]
    nodes = []
    edges = []
    for mode, start_id, offset in (
        ("car", 1, 0.0),
        ("foot", 101, 0.0),
        ("bike", 201, 10.0),
    ):
        node_ids = [start_id + index for index in range(len(car_positions))]
        middle_id = start_id + 1000
        nodes.append(
            {
                "node_id": middle_id,
                "x": 500.0 + offset,
                "y": 100.0,
            }
        )
        nodes.extend(
            {
                "node_id": node_id,
                "x": x + offset,
                "y": 100.0,
            }
            for node_id, x in zip(node_ids, car_positions, strict=True)
        )
        for segment, (source, target) in enumerate(
            zip(node_ids, node_ids[1:], strict=False)
        ):
            if mode == "bike" and segment == 4 and not bike_accessible:
                continue
            way_id = 1000 + segment
            segment_ids = (
                [source, middle_id, target] if segment == 0 else [source, target]
            )
            segment_x = (
                [car_positions[segment] + offset, 500.0 + offset,
                 car_positions[segment + 1] + offset]
                if segment == 0
                else [
                    car_positions[segment] + offset,
                    car_positions[segment + 1] + offset,
                ]
            )
            for is_forward, ordered_ids, ordered_x, direction in (
                (True, segment_ids, segment_x, "f"),
                (False, list(reversed(segment_ids)), list(reversed(segment_x)), "r"),
            ):
                start = ordered_ids[0]
                end = ordered_ids[-1]
                edges.append(
                    {
                        "edge_key": f"{way_id}:0:{mode}:{direction}",
                        "way_id": way_id,
                        "from_node_id": start,
                        "to_node_id": end,
                        "is_forward": is_forward,
                        "mode": mode,
                        "node_ids": ordered_ids,
                        "length_m": abs(ordered_x[-1] - ordered_x[0]),
                        "geometry_wkb": shapely.to_wkb(
                            shapely.LineString(
                                [
                                    (x, 100.0)
                                    for x in ordered_x
                                ]
                            )
                        ),
                        "highway": "residential" if mode == "car" else None,
                        "motorroad": False if mode == "car" else None,
                    }
                )
    edges_path = write_parquet(
        "data/base/network/2021/pilot/edges.parquet",
        pa.Table.from_pylist(edges),
    )
    nodes_path = write_parquet(
        "data/base/network/2021/pilot/nodes.parquet",
        pa.Table.from_pylist(nodes),
    )
    assert edges_path.is_file() and nodes_path.is_file()

    origins = SimpleNamespace(
        vintages={
            year: SimpleNamespace(
                parquet_pattern=f"data/interim/ff/{year}_{{department}}.parquet"
            )
            for year in (2022, 2024)
        },
        downscale=SimpleNamespace(ff_vintage=2022),
        cog_arrondissements={"75101": "75056"},
    )
    jobs = SimpleNamespace(
        geography=SimpleNamespace(epci_source="epci", passage_source="passage"),
        premises=SimpleNamespace(
            vintages={2021: 2022, 2023: 2024}, output_pattern="{year}.parquet"
        ),
        report=SimpleNamespace(
            output_directory="data/interim/jobs", logs_directory="logs"
        ),
    )
    services = SimpleNamespace(
        resolutions_m=(200, 1000),
        points_pattern="data/interim/services/{year}_points.parquet",
        scenario="baseline",
    )
    nature = SimpleNamespace(
        polygons_pattern="data/interim/nature/{year}_polygons.parquet",
        contours_source="contours",
        access_spacing_m=50.0,
        clip_tolerance_m=1.0,
    )
    pilot = SimpleNamespace(
        years=(2021, 2023),
        paths={"base": "data/base", "interim": "data/interim"},
        department="01",
        halo_km=0.1,
    )
    network = SimpleNamespace(
        states={2021: "osm-2022"},
        gridgraph=SimpleNamespace(
            local_car_candidate_classes=("residential",),
            cell_block_size=2,
            points_200m_pattern="points_200m.parquet",
            points_1000m_pattern="points_1000m.parquet",
            points_200m_dropped_pattern="points_200m_dropped.parquet",
            points_1000m_dropped_pattern="points_1000m_dropped.parquet",
            nearest_node_max_distance_200m_m=1000.0,
            nearest_node_max_distance_1000m_m=2000.0,
            checkpoint_pattern=".gridgraph_points.checkpoint.json",
            pilot_halo_cache_pattern="gridgraph_points_pilot_halo.parquet",
        ),
    )
    monkeypatch.setattr(gridgraph, "load_pilot_config", lambda _: pilot)
    monkeypatch.setattr(gridgraph, "load_network_config", lambda _: network)
    monkeypatch.setattr(gridgraph, "load_origins_config", lambda _: origins)
    monkeypatch.setattr(gridgraph, "load_jobs_config", lambda _: jobs)
    monkeypatch.setattr(gridgraph, "load_services_config", lambda _: services)
    monkeypatch.setattr(gridgraph, "load_nature_config", lambda _: nature)
    monkeypatch.setattr(gridgraph, "load_manifest", lambda _: [])
    monkeypatch.setattr(
        gridgraph,
        "_find_source",
        lambda *_: SimpleNamespace(local_path="data/interim/contours.parquet"),
    )
    monkeypatch.setattr(
        gridgraph,
        "_manifest_path",
        lambda root, _manifest, source: root / "data/interim" / f"{source}.parquet",
    )
    monkeypatch.setattr(
        gridgraph,
        "_read_epci_members",
        lambda *_: {"01001": "01001"},
    )
    def read_passage(*_args, **kwargs):
        assert kwargs["selected_communes"] == {"01001"}
        assert kwargs["epci_by_commune"] == {"01001": "01001"}
        return {"75056": "75055"}

    monkeypatch.setattr(gridgraph, "_read_passage", read_passage)
    monkeypatch.setattr(
        gridgraph,
        "_point_cell_inputs",
        lambda *_: inputs,
    )

    def stage_premises(temporary_directory, year, *_args):
        assert _args[1]["75101"] == "75055"
        path = temporary_directory / f"premises_{year}.parquet"
        x_values = [1100.0] if year == 2021 else []
        pq.write_table(
            pa.table(
                {
                    "x": pa.array(x_values, type=pa.float64()),
                    "y": pa.array([100.0] if x_values else [], type=pa.float64()),
                    "weight": pa.array([25.0] if x_values else [], type=pa.float64()),
                }
            ),
            path,
        )
        return path

    premise_calls = []

    def counted_stage_premises(*args):
        premise_calls.append(args[1])
        return stage_premises(*args)

    monkeypatch.setattr(gridgraph, "_stage_premises_weights", counted_stage_premises)

    def stage_dwellings(connection, *_args):
        connection.execute(
            """
            CREATE OR REPLACE TEMP TABLE _point_dwelling_locations AS
            SELECT 100.0::DOUBLE AS x, 100.0::DOUBLE AS y
            """
        )

    monkeypatch.setattr(
        gridgraph, "_stage_occupied_dwelling_locations", stage_dwellings
    )

    nature_halos = []

    def stage_nature(connection, *_args):
        nature_halos.append(_args[4])
        connection.execute(
            """
            CREATE OR REPLACE TEMP TABLE _point_nature_boundaries AS
            SELECT 2021::INTEGER AS year, 'park' AS class,
                   ST_GeomFromText('LINESTRING (3000 100, 3200 100)') AS geom
            """
        )

    monkeypatch.setattr(gridgraph, "_load_nature_boundaries", stage_nature)

    assert main(["points", "--state", "2021", "--area", "pilot"], root=root) == 0
    capsys.readouterr()

    output_200 = pq.read_table(
        root / "data/base/network/2021/pilot/points_200m.parquet"
    ).to_pydict()
    output_1000 = pq.read_table(
        root / "data/base/network/2021/pilot/points_1000m.parquet"
    ).to_pydict()
    assert set(output_200) == {
        "cell_id",
        "node_id",
        "x",
        "y",
        "weight_source",
        "method",
        "in_cell",
        "n_candidates",
        "total_weight",
        "distance_to_weighted_centre_m",
        "crossed_by_candidate_edge",
        "split_edge_key",
        "split_reverse_edge_key",
        "split_fraction",
        "split_vertex_index",
        "residents",
        "jobs_ge1",
        "jobs_lt1_only",
        "services",
        "nature",
    }
    assert set(output_1000) == set(output_200) | {
        "bike_node_id",
        "bike_x",
        "bike_y",
        "role",
        "bike_split_edge_key",
        "bike_split_reverse_edge_key",
        "bike_split_fraction",
        "bike_split_vertex_index",
    }
    row_200 = dict(zip(output_200["cell_id"], range(len(output_200["cell_id"]))))
    assert output_200["weight_source"][row_200[0]] == "dwellings"
    assert output_200["weight_source"][row_200[5]] == "premises"
    assert output_200["weight_source"][row_200[10]] == "services"
    assert output_200["weight_source"][row_200[15]] == "nature"
    assert output_200["weight_source"][row_200[20]] == "centre"
    assert output_200["residents"][row_200[0]]
    assert output_200["services"][row_200[10]]
    assert output_200["nature"][row_200[15]]
    assert output_200["jobs_ge1"][row_200[20]]
    assert output_200["jobs_lt1_only"][row_200[5]]
    assert output_200["total_weight"][row_200[5]] == 25.0
    split_vertex = row_200[2]
    assert output_200["method"][split_vertex] == "split_vertex"
    assert output_200["node_id"][split_vertex] < 0
    assert output_200["split_edge_key"][split_vertex] == "1000:0:foot:f"
    assert output_200["split_reverse_edge_key"][split_vertex] == "1000:0:foot:r"
    assert output_200["split_vertex_index"][split_vertex] == 1
    assert output_200["split_fraction"][split_vertex] == pytest.approx(0.4)
    fallback = row_200[25]
    assert output_200["in_cell"][fallback]
    assert output_200["method"][fallback] == "split_projection"
    assert output_200["node_id"][fallback] < 0
    assert output_200["n_candidates"][fallback] == 0
    assert output_200["crossed_by_candidate_edge"][fallback]
    assert output_200["method"][row_200[35]] == "nearest_node"
    assert not output_200["in_cell"][row_200[35]]
    row_1000 = dict(
        zip(output_1000["cell_id"], range(len(output_1000["cell_id"])))
    )
    new_cell = row_1000[6]
    assert output_1000["weight_source"][new_cell] == "services"
    if bike_accessible:
        assert output_1000["bike_node_id"][new_cell] == 206
        assert output_1000["bike_node_id"][new_cell] != output_1000["node_id"][new_cell]
    else:
        assert output_1000["bike_node_id"][new_cell] == 205

    split_projection = row_1000[5]
    assert output_1000["method"][split_projection] == "split_projection"
    assert output_1000["split_edge_key"][split_projection] == "1004:0:car:f"
    assert output_1000["split_reverse_edge_key"][split_projection] == "1004:0:car:r"
    assert output_1000["split_fraction"][split_projection] == pytest.approx(0.7)
    if bike_accessible:
        assert output_1000["bike_node_id"][split_projection] < 0
        assert output_1000["bike_split_edge_key"][split_projection] == (
            "1004:0:bike:f"
        )
    else:
        assert output_1000["bike_node_id"][split_projection] == 205
    assert output_1000["method"][row_1000[7]] == "nearest_node"
    assert not output_1000["in_cell"][row_1000[7]]

    dropped_200 = pq.read_table(
        root / "data/base/network/2021/pilot/points_200m_dropped.parquet"
    ).to_pydict()
    dropped_1000 = pq.read_table(
        root / "data/base/network/2021/pilot/points_1000m_dropped.parquet"
    ).to_pydict()
    assert "dropped_nature" in dropped_200["reason"]
    assert "dropped_nature" in dropped_1000["reason"]
    assert "dropped_far" in dropped_200["reason"]
    assert "dropped_far" in dropped_1000["reason"]

    assert main(["points", "--state", "2021", "--area", "pilot"], root=root) == 0
    assert "skipped" in capsys.readouterr().out
    assert len(premise_calls) == 2
    assert main(
        ["points", "--state", "2021", "--area", "pilot", "--force"], root=root
    ) == 0
    capsys.readouterr()
    assert len(premise_calls) == 4
    assert all(path.is_file() for path in service_points.values())
    assert all(path.is_file() for path in nature_paths.values())

    def create_core(connection, _contours, _department):
        connection.execute("""
            CREATE OR REPLACE TEMP TABLE department_boundary AS
            SELECT ST_GeomFromText(
                'POLYGON ((0 0, 2600 0, 2600 2000, 0 2000, 0 0))'
            ) AS geom
        """)

    monkeypatch.setattr(gridgraph, "_create_boundary", create_core)
    shutil.copyfile("config/destinations.yaml", root / "config" / "destinations.yaml")
    for year in (2021, 2023):
        national = root / "data" / "base" / "national" / str(year)
        national.mkdir(parents=True)
        for resolution, suffix in ((200, "200m"), (1000, "1km")):
            for kind in ("origins", "jobs"):
                table = pq.read_table(inputs[year][resolution][kind])
                owners = [
                    "01" if (cell % 100000 + 0.5) * resolution <= 2600 else "02"
                    for cell in table["cell_id"].to_pylist()
                ]
                table = table.append_column(
                    "department", pa.array(owners, type=pa.string())
                )
                if year == 2021 and kind == "origins":
                    outside = 3000 // resolution
                    table = pa.concat_tables([
                        table,
                        pa.table({
                            "cell_id": pa.array([outside], type=pa.int64()),
                            "ind" if resolution == 200 else "individuals": [1.0],
                            "department": ["01"],
                        }),
                    ])
                pq.write_table(
                    table,
                    national / f"{kind}_{suffix}.parquet",
                )
        pq.write_table(
            pa.table({
                "res": pa.array([], type=pa.int32()),
                "cell_id": pa.array([], type=pa.int64()),
                "department": pa.array([], type=pa.string()),
                "flags": pa.array([], type=pa.int64()),
                "scenario": pa.array([], type=pa.string()),
            }),
            national / "destinations.parquet",
        )
    assert main(
        ["points", "--state", "2021", "--area", "pilot", "--core-only",
         "--repo-root", str(root)], root=root
    ) == 0
    assert nature_halos[-1] == 0.05
    capsys.readouterr()
    for resolution, pilot_points in ((200, output_200), (1000, output_1000)):
        core = pq.read_table(
            root / f"data/base/network/2021/pilot/core/points_{resolution}m.parquet"
        ).to_pydict()
        assert all(core["core"])
        assert all(
            (cell % 100000) * resolution + resolution / 2 <= 2600
            or cell == 3000 // resolution
            for cell in core["cell_id"]
        )
        if resolution == 1000:
            assert "transit" not in core["role"]
        for cell, node in zip(core["cell_id"], core["node_id"], strict=True):
            if cell != 3000 // resolution:
                assert node == pilot_points["node_id"][
                    pilot_points["cell_id"].index(cell)
                ]
        dropped = pq.read_table(
            root
            / f"data/base/network/2021/pilot/core/points_{resolution}m_dropped.parquet"
        ).to_pydict()
        assert all(dropped["core"])
        assert all(
            (cell % 100000) * resolution + resolution / 2 <= 2600
            or cell == 3000 // resolution
            for cell in dropped["cell_id"]
        )
        assert 3000 // resolution in core["cell_id"] + dropped["cell_id"]
