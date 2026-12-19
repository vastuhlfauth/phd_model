import shutil
from pathlib import Path

import duckdb
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from common.config import load_pilot_config
from landgrid.destinations import input_paths, load_config
from landgrid.services.code_list import load_config as load_services_config
from mobgrid.energy.legs import driving_rate_kj_per_min
from mobgrid.energy.rates import (
    activity_rate_kj_per_min,
    load_energy_config,
    sedentary_energy_kj,
)
from mobgrid.graph.csr import csr_from_indexed_edges
from mobgrid.graph.dijkstra import SearchWorkspace, search
from mobgrid.od.compute import (
    IntraCellEdgeMedians,
    IntraCellTrip,
    ProductInputs,
    RunPaths,
    SearchInputs,
    TerminalValues,
    _atlas_origin_attributes,
    _atlas_site_arrays,
    _density_classes_by_node,
    _fingerprint,
    _intra_cell_trip,
    _load_intra_edge_medians,
    _load_origins,
    _parser,
    _period_graph,
    _product_rows,
    _read_product_tables,
    _run_atlas,
    _set_intra_bike_components,
    _terminal_values,
    _tile_names,
    _write_run_summary,
    build_product_inputs,
    resolve_run_paths,
    run_od,
)
from mobgrid.od.config import load_od_config
from mobgrid.od.products import AtlasProducts, SearchProducts
from mobgrid.osm.config import load_network_config


def test_cap45_atlas_checks_layer_completion_before_loading_inputs(
    tmp_path, monkeypatch
):
    from mobgrid.layers import cap45_pipeline

    def reject(root, state, area):
        raise ValueError("cap45 layers stale")

    monkeypatch.setattr(cap45_pipeline, "validate_cap45_layers", reject)
    with pytest.raises(ValueError, match="cap45 layers stale"):
        run_od(2021, "pilot", "car", output_products="atlas", scenario="cap45",
               root=tmp_path)


@pytest.mark.parametrize(
    ("mode", "scenario"),
    [("walk", None), ("bike", None), ("car", None), ("car", "cap45")],
)
def test_atlas_writes_fractional_job_totals_as_rounded_float32(
    tmp_path, monkeypatch, mode, scenario
):
    root = Path(__file__).resolve().parents[3]
    od = load_od_config(root / "config" / "od.yaml")
    if scenario:
        od = od.model_copy(update={"origin_batch_size": 1})
    destinations = load_config(root / "config" / "destinations.yaml")
    services = load_services_config(root / "config" / "services.yaml")
    energy = load_energy_config(root / "config" / "energy.yaml")
    cells = np.array([10, 20, 30], dtype=np.int64)
    graph = csr_from_indexed_edges(
        mode, cells, np.array([0, 0]), np.array([1, 2]),
        {
            "time_s": np.array([60, 1000], dtype=np.float32),
            "time_ff_s": np.array([60, 1000], dtype=np.float32),
            f"time_{od.atlas_car_period}_s": np.array([60, 1000], dtype=np.float32),
        },
        reference_mass_kg=74, bike_mass_kg=15,
    )
    counts = np.zeros((3, len(od.od_counted_types)), dtype=np.float64)
    counts[:, od.od_counted_types.index("jobs")] = [0.26, 10676.26, 0.21]
    sizes = np.zeros((3, len(destinations.service_groups)), dtype=np.int64)
    sizes[1, 0] = 2
    inputs = SearchInputs(
        graph, cells,
        ProductInputs(
            cells, np.ones(3, dtype=bool), np.zeros(3, dtype=bool),
            counts, sizes > 0, sizes, tuple(destinations.service_groups),
            np.ones(sizes.shape[1], dtype=np.int64), np.zeros(3, dtype=np.int8),
        ),
        cells[:2] if scenario else cells[:1],
        np.array([0, 1] if scenario else [0], dtype=np.int32),
    )
    polygon = tmp_path / "nature.parquet"
    polygon.touch()
    paths = RunPaths(*(tmp_path for _ in range(14)), nature_polygons=polygon)
    monkeypatch.setattr(
        "mobgrid.od.compute._atlas_site_arrays",
        lambda *args: (np.array([0, 1, 1, 1]), np.array([0]), np.array([0])),
    )
    monkeypatch.setattr(
        "mobgrid.od.compute._atlas_origin_attributes",
        lambda *args: (
            np.ones(2 if scenario else 1), [100.0] * (2 if scenario else 1)
        ),
    )

    def checked_products(*args, **kwargs):
        assert kwargs["stop_when_complete"] is (mode == "car")
        return AtlasProducts(*args, **kwargs)

    monkeypatch.setattr("mobgrid.od.compute.AtlasProducts", checked_products)
    with duckdb.connect() as connection:
        result = _run_atlas(
            connection, inputs, paths, root=tmp_path, state=2021, area="pilot",
            mode=mode, resolution_m=200, od_config=od,
            destination_config=destinations, service_config=services,
            energy_config=energy, period=None, scenario=scenario,
            atlas_fingerprint="fixture" if scenario else None,
        )
    assert f"scenario={scenario or od.od_scenario}" in result["output"].parts
    assert result["scenario"] == (scenario or od.od_scenario)
    table = pq.ParquetFile(result["output"]).read()
    assert table.schema.field("jobs_within_15min").type == pa.float32()
    assert table.schema.field("jobs_within_30min").type == pa.float32()
    assert table["jobs_within_15min"][0].as_py() == pytest.approx(10676.5)
    assert table["jobs_within_30min"][0].as_py() == pytest.approx(10676.7)
    if mode == "walk":
        assert table["jobs_nearest_time_10s"][0].as_py() == 6
    assert table.schema.field(
        f"{destinations.service_groups[0]}_within_15min"
    ).type == pa.int64()
    assert table["nature_forest_sites_15min"][0].as_py() == 1
    if scenario:
        batch_directory = (
            tmp_path / od.interim_directory / "state=2021" / "scenario=cap45"
            / "mode=car" / "area=pilot" / f"period={od.atlas_car_period}" / "atlas"
        )
        (batch_directory / "batch_1_2.json").unlink()
        calls = []

        def count_searches(*args, **kwargs):
            calls.append(1)
            return search(*args, **kwargs)

        monkeypatch.setattr("mobgrid.od.compute.search", count_searches)
        with duckdb.connect() as connection:
            resumed = _run_atlas(
                connection, inputs, paths, root=tmp_path, state=2021, area="pilot",
                mode=mode, resolution_m=200, od_config=od,
                destination_config=destinations, service_config=services,
                energy_config=energy, period=None, scenario=scenario,
                atlas_fingerprint="fixture",
            )
        assert calls == [1]
        assert pq.ParquetFile(resumed["output"]).read().equals(table)

        def unexpected_search(*args, **kwargs):
            raise AssertionError("completed batch should be resumed")

        monkeypatch.setattr("mobgrid.od.compute.search", unexpected_search)
        with duckdb.connect() as connection:
            resumed = _run_atlas(
                connection, inputs, paths, root=tmp_path, state=2021, area="pilot",
                mode=mode, resolution_m=200, od_config=od,
                destination_config=destinations, service_config=services,
                energy_config=energy, period=None, scenario=scenario,
                atlas_fingerprint="fixture",
            )
        assert pq.ParquetFile(resumed["output"]).read().equals(table)


def test_density_classes_align_to_graph_cells_and_terminal_values_are_local(tmp_path):
    root = Path(__file__).resolve().parents[3]
    energy = load_energy_config(root / "config" / "energy.yaml")
    node_to_cell = np.array([20, -1, 10], dtype=np.int64)
    path = tmp_path / "cell-density.parquet"
    pq.write_table(
        pa.table(
            {
                "cell_id": [10, 20],
                "density_class": ["dense", "intermediate"],
            }
        ),
        path,
    )
    with duckdb.connect() as connection:
        density_ids = _density_classes_by_node(connection, path, node_to_cell)
    np.testing.assert_array_equal(density_ids, [1, -1, 0])

    car = _terminal_values("car", np.arange(4, dtype=np.int8), energy)
    np.testing.assert_array_equal(car.source_time_s, [51, 33, 36, 36])
    np.testing.assert_array_equal(car.destination_time_s, [351, 153, 66, 36])
    driving_rate = activity_rate_kj_per_min(
        energy.activity_rates["driving_free_flow"],
        energy.rate_set,
        energy.reference_mass_kg,
    )
    expected_parking_energy = np.array(
        [
            sedentary_energy_kj(driving_rate, minutes * 60)
            for minutes in (5, 2, 0.5, 0)
        ]
    )
    np.testing.assert_allclose(
        car.destination_energy_kj - car.source_energy_kj,
        expected_parking_energy,
    )
    sensitivity_car = energy.car.model_copy(
        update={
            "parking_search_sensitivity": (
                energy.car.parking_search_sensitivity.model_copy(
                    update={"emp_conditional_lower_bound": 7.0}
                )
            )
        }
    )
    sensitivity = _terminal_values(
        "car", np.arange(4, dtype=np.int8), energy.model_copy(
            update={"car": sensitivity_car}
        )
    )
    np.testing.assert_array_equal(
        sensitivity.destination_time_s, car.destination_time_s
    )

    bike = _terminal_values("bike", np.arange(4, dtype=np.int8), energy)
    np.testing.assert_array_equal(bike.source_time_s, [60, 60, 60, 60])
    np.testing.assert_array_equal(bike.destination_time_s, [60, 60, 60, 60])
    np.testing.assert_allclose(bike.source_energy_kj, bike.destination_energy_kj)


def test_period_car_graph_retains_free_flow_time_and_drops_edge_energy():
    graph = csr_from_indexed_edges(
        "car",
        np.arange(2, dtype=np.int64),
        np.array([0]),
        np.array([1]),
        {
            "time_s": np.array([2], dtype=np.float32),
            "time_ff_s": np.array([1], dtype=np.float32),
            "time_am_school_term_weekday_s": np.array([3], dtype=np.float32),
            "distance_m": np.array([100], dtype=np.float32),
            "energy_kj": np.array([7], dtype=np.float32),
        },
        reference_mass_kg=74,
        bike_mass_kg=15,
    )

    period = _period_graph(graph, "am_school_term_weekday")

    np.testing.assert_array_equal(period.weights["time_s"], [3])
    np.testing.assert_array_equal(period.weights["time_ff_s"], [1])
    np.testing.assert_array_equal(period.weights["energy_kj"], [0])


def test_od_fingerprint_ignores_period_and_survey_check_settings(tmp_path):
    root = Path(__file__).resolve().parents[3]
    config = load_od_config(root / "config" / "od.yaml")
    source = tmp_path / "input.parquet"
    source.write_bytes(b"input")
    od_yaml = tmp_path / "od.yaml"
    od_yaml.write_text("od_car_periods: [free_flow]", encoding="utf-8")
    paths = (source, od_yaml)

    original = _fingerprint(
        paths,
        state=2021,
        area="pilot",
        mode="car",
        period="free_flow",
        cutoff_s=config.cutoff_s_by_mode["car"],
        config=config,
    )
    extended = config.model_copy(
        update={
            "od_car_periods": [
                *config.od_car_periods,
                "am_school_holiday_weekday",
            ]
        }
    )
    survey_changed = extended.model_copy(
        update={
            "survey_check": config.survey_check.model_copy(
                update={"max_car_speed_kmh": 120}
            )
        }
    )
    od_yaml.write_text(
        "od_car_periods: [free_flow, am_school_holiday_weekday]",
        encoding="utf-8",
    )

    assert _fingerprint(
        paths,
        state=2021,
        area="pilot",
        mode="car",
        period="free_flow",
        cutoff_s=extended.cutoff_s_by_mode["car"],
        config=extended,
    ) == original
    assert _fingerprint(
        paths,
        state=2021,
        area="pilot",
        mode="car",
        period="free_flow",
        cutoff_s=survey_changed.cutoff_s_by_mode["car"],
        config=survey_changed,
    ) == original
    assert _fingerprint(
        paths,
        state=2021,
        area="pilot",
        mode="car",
        period="am_school_term_weekday",
        cutoff_s=extended.cutoff_s_by_mode["car"],
        config=extended,
    ) != original


def test_od_fingerprint_changes_when_energy_config_changes(tmp_path):
    root = Path(__file__).resolve().parents[3]
    config = load_od_config(root / "config" / "od.yaml")
    energy = tmp_path / "energy.yaml"
    energy.write_text("dense: 5.0", encoding="utf-8")
    def fingerprint():
        return _fingerprint(
            (energy,), state=2021, area="pilot", mode="car",
            period="free_flow", cutoff_s=config.cutoff_s_by_mode["car"],
            config=config,
        )

    original = fingerprint()
    energy.write_text("dense: 2.0 # calibrated", encoding="utf-8")
    assert fingerprint() != original


def test_intra_edge_medians_filter_to_outgoing_adjacent_edges(tmp_path):
    root = Path(__file__).resolve().parents[3]
    energy = load_energy_config(root / "config" / "energy.yaml")
    path = tmp_path / "car-grid.parquet"
    pq.write_table(
        pa.table(
            {
                "from_cell": [10, 10, 10, 10],
                "ring": ["adjacent", "adjacent", "adjacent", "knight"],
                "distance_m": [110.0, 130.0, 120.0, 1000.0],
                "straight_m": [100.0, 100.0, 100.0, 100.0],
                "time_ff_s": [10.0, 10.0, 10.0, 1.0],
                "time_am_school_term_weekday_s": [11.0, 10.0, 12.0, 1.0],
            }
        ),
        path,
    )
    with duckdb.connect() as connection:
        medians = _load_intra_edge_medians(
            connection,
            path,
            "car",
            "am_school_term_weekday",
            np.array([10]),
            energy,
        )
    assert medians[10].detour_ratio == pytest.approx(1.2)
    assert medians[10].speed_m_s == pytest.approx(10.0)
    assert medians[10].free_flow_speed_m_s == pytest.approx(12.0)

    bike_path = tmp_path / "bike-grid.parquet"
    pq.write_table(
        pa.table(
            {
                "from_cell": [10, 10],
                "ring": ["adjacent", "adjacent"],
                "distance_m": [100.0, 100.0],
                "straight_m": [80.0, 80.0],
                "time_s": [20.0, 20.0],
                "energy_per_kg_kj_per_kg": [0.02, 0.04],
                "pedalling_energy_kj": [0.5, 0.5],
                "energy_step_kj": [0.1, 0.1],
                "energy_drag_kj": [0.2, 0.2],
            }
        ),
        bike_path,
    )
    with duckdb.connect() as connection:
        bike_medians = _load_intra_edge_medians(
            connection,
            bike_path,
            "bike",
            "free_flow",
            np.array([10]),
            energy,
        )
    assert bike_medians[10].detour_ratio == pytest.approx(1.25)
    assert bike_medians[10].speed_m_s == pytest.approx(5.0)
    assert bike_medians[10].body_energy_kj_per_m == pytest.approx(0.0282)
    assert bike_medians[10].fixed_energy_kj_per_m == pytest.approx(0.0065)


def test_intra_edge_medians_use_zero_cost_neighbour(tmp_path, caplog):
    root = Path(__file__).resolve().parents[3]
    energy = load_energy_config(root / "config" / "energy.yaml")
    path = tmp_path / "car-grid.parquet"
    pq.write_table(
        pa.table(
            {
                "from_cell": [10, 20, 20],
                "to_cell": [20, 10, 30],
                "ring": ["adjacent"] * 3,
                "distance_m": [0.0, 0.0, 120.0],
                "straight_m": [10.0, 10.0, 100.0],
                "time_ff_s": [0.0, 0.0, 10.0],
            }
        ),
        path,
    )
    with duckdb.connect() as connection:
        medians = _load_intra_edge_medians(
            connection, path, "car", "free_flow", np.array([10]), energy
        )
    assert medians[10].detour_ratio == pytest.approx(1.2)
    assert medians[10].speed_m_s == pytest.approx(12.0)
    assert "zero-cost" in caplog.text


def test_intra_cell_distance_time_and_path_energy_use_adjacent_edge_medians():
    root = Path(__file__).resolve().parents[3]
    energy = load_energy_config(root / "config" / "energy.yaml")
    od_config = load_od_config(root / "config" / "od.yaml")
    density_ids = np.array([0], dtype=np.int8)

    car_terminal = _terminal_values("car", density_ids, energy)
    car_medians = IntraCellEdgeMedians(
        detour_ratio=1.2,
        speed_m_s=12.0,
        free_flow_speed_m_s=15.0,
        body_energy_kj_per_m=0.0,
        fixed_energy_kj_per_m=0.0,
    )
    car_trip = _intra_cell_trip(
        "car",
        car_medians,
        0,
        car_terminal,
        energy,
        od_config.intra_cell_mean_distance_m,
    )
    expected_distance = od_config.intra_cell_mean_distance_m * 1.2
    expected_network_time = expected_distance / 12.0
    expected_free_flow_time = expected_distance / 15.0
    rho = expected_network_time / expected_free_flow_time
    free, congested, rho_max = (
        activity_rate_kj_per_min(
            energy.activity_rates["driving_free_flow"],
            energy.rate_set,
            energy.reference_mass_kg,
        ),
        energy.car.r_congested_cap_kj_per_min,
        energy.car.congestion_rho_max,
    )
    rate = driving_rate_kj_per_min(rho, rho_max, free, congested)
    expected_drive_energy = rate * expected_network_time / 60.0
    assert car_trip.distance_m == pytest.approx(expected_distance)
    assert car_trip.network_time_s == pytest.approx(expected_network_time)
    assert car_trip.time_s == pytest.approx(
        expected_network_time
        + car_terminal.source_time_s[0]
        + car_terminal.destination_time_s[0]
    )
    assert car_trip.energy_kj == pytest.approx(
        expected_drive_energy
        + car_terminal.source_energy_kj[0]
        + car_terminal.destination_energy_kj[0]
    )

    bike_terminal = _terminal_values("bike", density_ids, energy)
    bike_trip = _intra_cell_trip(
        "bike",
        IntraCellEdgeMedians(1.2, 5.0, 0.0, 0.01, 0.002),
        0,
        bike_terminal,
        energy,
        od_config.intra_cell_mean_distance_m,
    )
    assert bike_trip.distance_m == pytest.approx(expected_distance)
    assert bike_trip.time_s == pytest.approx(expected_distance / 5 + 120)
    assert bike_trip.energy_body_kj == pytest.approx(expected_distance * 0.01)
    assert bike_trip.energy_fixed_kj == pytest.approx(
        expected_distance * 0.002
        + bike_terminal.source_energy_kj[0]
        + bike_terminal.destination_energy_kj[0]
    )


def test_intra_cell_replaces_self_curve_od_and_nearest_costs():
    graph = csr_from_indexed_edges(
        "car",
        np.arange(2, dtype=np.int64),
        np.array([0]),
        np.array([1]),
        {
            "time_s": np.array([10], dtype=np.float32),
            "distance_m": np.array([10], dtype=np.float32),
            "energy_kj": np.array([0], dtype=np.float32),
        },
        reference_mass_kg=74,
        bike_mass_kg=15,
    )
    products = SearchProducts(
        np.array([False, True]),
        np.array([[1], [0]]),
        np.array([[True], [True]]),
        np.array([1]),
        nearest_extra=1,
        nearest_sizes=np.array([[1], [1]]),
        bin_widths=(60.0, 250.0, 10.0),
        bin_counts=(4, 2, 2),
    )
    workspace = SearchWorkspace(graph, ("distance_m", "energy_kj"))
    products.set_intra_cell(0, 100.0, 100.0, 100.0, 3.0)
    search(
        graph,
        workspace,
        np.array([0]),
        np.array([0.0]),
        200.0,
        products=products,
    )
    assert products.od_nodes[: products.od_count].tolist() == [0, 1]
    np.testing.assert_array_equal(products.od_costs[0], [100.0, 100.0, 3.0, 100.0])
    np.testing.assert_array_equal(products.curves[0][0], [0.0, 1.0, 0.0, 0.0])
    np.testing.assert_array_equal(products.nearest_nodes[0, :2], [1, 0])
    np.testing.assert_array_equal(
        products.nearest_costs[0, :2, 0], [10.0, 100.0]
    )


def test_intra_bike_row_keeps_body_and_fixed_energy_components():
    graph = csr_from_indexed_edges(
        "bike",
        np.array([0], dtype=np.int64),
        np.array([], dtype=np.int32),
        np.array([], dtype=np.int32),
        {
            "time_s": np.array([], dtype=np.float32),
            "distance_m": np.array([], dtype=np.float32),
            "energy_kj": np.array([], dtype=np.float32),
            "energy_body_kj": np.array([], dtype=np.float32),
            "energy_fixed_kj": np.array([], dtype=np.float32),
        },
        reference_mass_kg=74,
        bike_mass_kg=15,
    )
    products = SearchProducts(
        np.array([False]),
        np.zeros((1, 0)),
        np.zeros((1, 0), dtype=np.bool_),
        np.zeros(0, dtype=np.int64),
        nearest_extra=0,
        destination_energy_kj=np.array([2.0]),
        bin_widths=(60.0, 250.0, 10.0),
        bin_counts=(4, 2, 2),
    )
    trip = IntraCellTrip(100.0, 30.0, 150.0, 7.0, 4.0, 3.0)
    products.set_intra_cell(0, trip.time_s, trip.network_time_s,
                            trip.distance_m, trip.energy_kj)
    result = search(
        graph,
        SearchWorkspace(
            graph, ("distance_m", "energy_kj", "energy_body_kj", "energy_fixed_kj")
        ),
        np.array([0]),
        np.array([0.0]),
        200.0,
        products=products,
    )
    terminal = TerminalValues(
        np.zeros(1), np.zeros(1), np.zeros(1), np.array([2.0])
    )
    _set_intra_bike_components(result, 0, trip, terminal)
    rows, _, _ = _product_rows(
        10, products, result, np.array([10]), (), (), "bike", 1000
    )
    assert rows[0]["energy_body_kj"] == 4.0
    assert rows[0]["energy_fixed_kj"] == 3.0
    assert rows[0]["energy_kj"] == 7.0


@pytest.mark.parametrize(
    ("mode", "scenario"), [("bike", None), ("car", None), ("car", "cap45")]
)
def test_run_paths_use_step5_resolution_names(tmp_path, mode, scenario):
    """Section 10.1 reads the existing step 5 1 km products."""
    root = Path(__file__).resolve().parents[3]
    shutil.copytree(root / "config", tmp_path / "config")
    pilot = load_pilot_config(tmp_path / "config" / "pilot.yaml")
    settings = load_network_config(tmp_path / "config" / "network.yaml").gridgraph
    destinations = load_config(tmp_path / "config" / "destinations.yaml")
    od_config = load_od_config(tmp_path / "config" / "od.yaml")
    sources = input_paths(tmp_path, destinations, 2021)
    base = tmp_path / pilot.paths["base"] / "network" / "2021" / "pilot"
    files = [
        *(
            sources[f"{kind}_1000"]
            for kind in ("jobs", "origins", "services", "nature")
        ),
        tmp_path / destinations.destinations_pattern.format(year=2021),
        tmp_path / settings.car_grid_gironde_boundary_path,
        base / settings.points_1000m_pattern,
        base / settings.bike_grid_edges_pattern,
        base / settings.car_grid_edges_pattern,
        base / "graph" / "bike.npz",
        base / "graph" / settings.combined_car_graph_block5_transit_pattern,
        base / settings.combined_car_nodes_block5_transit_pattern,
        tmp_path
        / od_config.cell_density_output_pattern.format(state=2021),
    ]
    scenario_base = base.parent / "scenario=cap45"
    if scenario:
        files.extend([
            scenario_base / settings.car_grid_edges_pattern,
            scenario_base / "graph"
            / settings.combined_car_graph_block5_transit_pattern,
            scenario_base / settings.combined_car_nodes_block5_transit_pattern,
        ])
    for path in files:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()

    paths = resolve_run_paths(tmp_path, 2021, "pilot", mode, 1000, scenario=scenario)

    for kind in ("jobs", "origins", "services", "nature"):
        assert getattr(paths, kind) == sources[f"{kind}_1000"]
    if scenario:
        assert paths.car_graph.parent.parent == scenario_base
        assert paths.car_nodes.parent == scenario_base
        assert paths.car_grid_edges.parent == scenario_base
        assert paths.points.parent == base
        paths.car_graph.unlink()
        with pytest.raises(FileNotFoundError, match="O-D input is missing"):
            resolve_run_paths(tmp_path, 2021, "pilot", mode, 1000, scenario=scenario)


@pytest.mark.parametrize("mode", ["bike", "car"])
def test_resident_origins_read_1km_individuals(tmp_path, mode):
    """Section 10.1 retains resident Gironde destination points only."""
    files = {name: tmp_path / f"{name}.parquet" for name in RunPaths.__annotations__}
    paths = RunPaths(**files)
    cells = [500_004_000 + i for i in range(5)]
    pq.write_table(
        pa.table({"cell_id": cells, "individuals": [3.0, 0.0, 9.0, 10.0, 5.0]}),
        paths.origins,
    )
    pq.write_table(
        pa.table(
            {
                "cell_id": cells,
                "role": [
                    "destination",
                    "destination",
                    "transit",
                    "destination",
                    "destination",
                ],
                "node_id": [1, 2, 3, None, 5],
                "bike_node_id": [1, 2, 3, None, 5],
            }
        ),
        paths.points,
    )
    with duckdb.connect() as connection:
        connection.execute("LOAD spatial")
        boundary = connection.execute(
            "SELECT ST_AsWKB(ST_MakeEnvelope(4000000, 5000000, 4004000, 5001000)) "
            "AS geometry_wkb"
        ).to_arrow_table()
        pq.write_table(boundary, paths.boundary)

        origins = _load_origins(connection, paths, mode, 1000)

    assert origins.to_pydict() == {"cell_id": cells[:1], "population": [3.0]}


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
    origins = pa.table({"cell_id": [100, 200, 300, 400], "ind": [2.0, 3.0, 4.0, 10.0]})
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
            "network_time_s": 10.0,
            "distance_m": 100.0,
            "energy_kj": 5.0,
            "energy_body_kj": 3.0,
            "energy_fixed_kj": 2.0,
        }
    ]
    assert not curve_rows
    assert not nearest_rows


def test_run_summary_lists_the_full_table_before_the_period_sections(tmp_path):
    stats = {
        period: {
            "origins": 3,
            "searches": 3,
            "cutoff_hits": 1,
            "elapsed_s": 0.3,
            "energy_unit_kj": 0.1,
            "overflow_rows_at_100j": 0,
            "maximum_bins": (1, 2, 3),
            "outputs": {"od.parquet": {"rows": 1, "bytes": 10}},
        }
        for period in ("free_flow", "am")
    }
    path = tmp_path / "summary.md"

    _write_run_summary(path, 2021, "pilot", "car", stats)

    lines = path.read_text(encoding="utf-8").splitlines()
    rows = [i for i, line in enumerate(lines) if line.startswith(("| free", "| am"))]
    sections = [i for i, line in enumerate(lines) if line.startswith("## ")]
    assert max(rows) < min(sections)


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
        "origins": pa.table({"cell_id": [10, 20], "individuals": [3.0, 4.0]}),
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
        car_grid_edges=tmp_path / "car-grid-edges",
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
        cell_density=tmp_path / "cell-density.parquet",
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
    assert products[2].column("ind").to_pylist() == [3.0]


def test_run_cli_accepts_atlas_products_and_keeps_full_as_default():
    atlas = _parser().parse_args(
        [
            "run",
            "--state",
            "2021",
            "--area",
            "pilot",
            "--mode",
            "car",
            "--products",
            "atlas",
            "--period",
            "free_flow",
            "--scenario",
            "cap45",
        ]
    )
    full = _parser().parse_args(
        ["run", "--state", "2021", "--area", "pilot", "--mode", "car"]
    )

    assert atlas.products == "atlas"
    assert atlas.period == "free_flow"
    assert atlas.scenario == "cap45"
    assert full.products == "full"


@pytest.mark.parametrize(
    ("mode", "products", "scenario"),
    [("bike", "atlas", "cap45"), ("car", "full", "cap45"),
     ("car", "atlas", "unknown")],
)
def test_scenario_rejects_unsupported_products_before_loading_files(
    tmp_path, mode, products, scenario
):
    with pytest.raises(ValueError, match="only for car atlas"):
        run_od(
            2021, "pilot", mode, output_products=products,
            scenario=scenario, root=tmp_path,
        )


def test_time_only_terminal_values_do_not_evaluate_energy(monkeypatch):
    root = Path(__file__).resolve().parents[3]
    energy = load_energy_config(root / "config" / "energy.yaml")

    def unexpected_energy(*args, **kwargs):
        raise AssertionError(
            f"time-only atlas computed energy with {args!r} and {kwargs!r}"
        )

    monkeypatch.setattr(
        "mobgrid.od.compute.activity_rate_kj_per_min", unexpected_energy
    )
    monkeypatch.setattr("mobgrid.od.compute.walking_time_and_energy", unexpected_energy)
    monkeypatch.setattr("mobgrid.od.compute.sedentary_energy_kj", unexpected_energy)
    terminal = _terminal_values(
        "car", np.array([0, 1, 2, 3], dtype=np.int8), energy, time_only=True
    )

    assert np.all(terminal.source_energy_kj == 0)
    assert np.all(terminal.destination_energy_kj == 0)
    assert np.all(terminal.source_time_s > 0)


def test_period_graph_time_only_drops_secondary_weights():
    graph = csr_from_indexed_edges(
        "car",
        np.arange(2, dtype=np.int64),
        np.array([0]),
        np.array([1]),
        {
            "time_s": np.array([120], dtype=np.float32),
            "time_ff_s": np.array([60], dtype=np.float32),
            "time_am_school_term_weekday_s": np.array([90], dtype=np.float32),
            "distance_m": np.array([500], dtype=np.float32),
            "energy_kj": np.array([20], dtype=np.float32),
        },
        reference_mass_kg=74,
        bike_mass_kg=15,
    )

    period = _period_graph(
        graph, "am_school_term_weekday", time_only=True
    )

    assert tuple(period.weights) == ("time_s",)
    np.testing.assert_array_equal(period.weights["time_s"], [90])


def test_atlas_nature_sites_use_the_half_open_cell_boundary_rule(tmp_path):
    polygon_path = tmp_path / "nature.parquet"
    output = str(polygon_path).replace("\\", "/").replace("'", "''")
    with duckdb.connect() as connection:
        connection.execute("LOAD spatial")
        connection.execute(
            "COPY (SELECT 'park' AS class, 7::BIGINT AS polygon_id, "
            "ST_GeomFromText('POLYGON ((1000 0, 2000 0, 2000 1000, "
            "1000 1000, 1000 0))') AS geom) "
            f"TO '{output}' (FORMAT PARQUET)"
        )
        site_indptr, site_indices, site_classes = _atlas_site_arrays(
            connection,
            polygon_path,
            np.array([0, 1, 100000, 100001], dtype=np.int64),
            ("park",),
            1000,
        )

    np.testing.assert_array_equal(site_indptr, [0, 0, 1, 1, 2])
    np.testing.assert_array_equal(site_indices, [0, 0])
    np.testing.assert_array_equal(site_classes, [0])


def test_atlas_reads_prebuilt_nature_boundary_cell_map(tmp_path):
    site_path = tmp_path / "nature_sites.parquet"
    pq.write_table(
        pa.table({
            "cell_id": [1],
            "class": ["park"],
            "polygon_id": [7],
        }),
        site_path,
    )
    with duckdb.connect() as connection:
        indptr, indices, classes = _atlas_site_arrays(
            connection,
            tmp_path / "unused_polygons.parquet",
            np.array([0, 1, 100000], dtype=np.int64),
            ("park",),
            1000,
            site_path,
        )
    np.testing.assert_array_equal(indptr, [0, 0, 1, 1])
    np.testing.assert_array_equal(indices, [0])
    np.testing.assert_array_equal(classes, [0])


def test_national_origin_loader_uses_core_resident_points_without_boundary(tmp_path):
    points = tmp_path / "points.parquet"
    origins = tmp_path / "origins.parquet"
    pq.write_table(
        pa.table({
            "cell_id": [10, 20, 30],
            "node_id": pa.array([0, 1, None], type=pa.int64()),
            "role": ["destination", "destination", "destination"],
            "core": [True, False, True],
            "residents": [True, True, True],
        }),
        points,
    )
    pq.write_table(
        pa.table({"cell_id": [10, 20, 30], "individuals": [5, 6, 7]}),
        origins,
    )
    paths = RunPaths(
        base=tmp_path,
        bike_edges=tmp_path,
        bike_graph=tmp_path,
        car_graph=tmp_path,
        car_grid_edges=tmp_path,
        car_nodes=tmp_path,
        points=points,
        boundary=tmp_path / "no_boundary_required.parquet",
        jobs=tmp_path,
        origins=origins,
        destinations=tmp_path,
        services=tmp_path,
        nature=tmp_path,
        cell_density=tmp_path,
    )
    with duckdb.connect() as connection:
        rows = _load_origins(connection, paths, "car", 1000, core_only=True)
    assert rows.to_pydict() == {"cell_id": [10], "population": [5]}


def test_long_distance_atlas_writes_only_selected_nature_metrics(
    tmp_path, monkeypatch
):
    root = Path(__file__).resolve().parents[3]
    od = load_od_config(root / "config" / "od.yaml")
    destinations = load_config(root / "config" / "destinations.yaml")
    services = load_services_config(root / "config" / "services.yaml")
    energy = load_energy_config(root / "config" / "energy.yaml")
    cells = np.array([10, 20], dtype=np.int64)
    graph = csr_from_indexed_edges(
        "car",
        cells,
        np.array([0]),
        np.array([1]),
        {
            "time_s": np.array([300], dtype=np.float32),
            "time_ff_s": np.array([300], dtype=np.float32),
            f"time_{od.atlas_car_period}_s": np.array([300], dtype=np.float32),
        },
        reference_mass_kg=74,
        bike_mass_kg=15,
    )
    sizes = np.zeros((2, len(destinations.service_groups)), dtype=np.int64)
    inputs = SearchInputs(
        graph,
        cells,
        ProductInputs(
            cells,
            np.ones(2, dtype=bool),
            np.zeros(2, dtype=bool),
            np.zeros((2, len(od.od_counted_types))),
            sizes > 0,
            sizes,
            tuple(destinations.service_groups),
            np.ones(sizes.shape[1], dtype=np.int64),
            np.zeros(2, dtype=np.int8),
        ),
        cells[:1],
        np.array([0], dtype=np.int32),
    )
    polygon = tmp_path / "nature.parquet"
    polygon.touch()
    paths = RunPaths(*(tmp_path for _ in range(14)), nature_polygons=polygon)
    monkeypatch.setattr(
        "mobgrid.od.compute._atlas_site_arrays",
        lambda *args: (np.array([0, 1, 1]), np.array([0]), np.array([0])),
    )
    monkeypatch.setattr(
        "mobgrid.od.compute._atlas_origin_attributes",
        lambda *args: (np.array([5.0]), [10.0]),
    )
    output = tmp_path / "car_nature"
    with duckdb.connect() as connection:
        result = _run_atlas(
            connection,
            inputs,
            paths,
            root=tmp_path,
            state=2021,
            area="national",
            mode="car",
            resolution_m=1000,
            od_config=od,
            destination_config=destinations,
            service_config=services,
            energy_config=energy,
            period=od.atlas_car_period,
            output_directory=output,
            output_mode="car_nature",
            nature_classes=("forest", "sea_beach", "park"),
            include_opportunities=False,
        )
    table = pq.ParquetFile(result["output"]).read()
    assert "jobs_within_15min" not in table.column_names
    assert "Primary school_within_15min" not in table.column_names
    assert table["nature_forest_sites_15min"].to_pylist() == [1]
    assert table["nature_forest_nearest_time_10s"].to_pylist() == [0]
    assert table["nature_all_sites_30min"].to_pylist() == [1]
    assert result["null_nearest"] == {}


@pytest.mark.parametrize(
    ("resolution", "origin_table", "expected_individuals", "expected_income"),
    [
        (
            200,
            pa.table(
                {
                    "cell_id": [10],
                    "ind": [20],
                    "ind_snv": [400.0],
                }
            ),
            [20.0],
            [20.0],
        ),
        (
            1000,
            pa.table(
                {
                    "cell_id": [10],
                    "individuals": [20],
                    "income_snv_mean": [30.0],
                }
            ),
            [20.0],
            [30.0],
        ),
    ],
)
def test_atlas_origin_attributes_use_the_n1_income_fields(
    tmp_path, resolution, origin_table, expected_individuals, expected_income
):
    origin_path = tmp_path / "origins.parquet"
    pq.write_table(origin_table, origin_path)
    with duckdb.connect() as connection:
        individuals, income = _atlas_origin_attributes(
            connection, origin_path, np.array([10], dtype=np.int64), resolution
        )

    np.testing.assert_array_equal(individuals, expected_individuals)
    assert income == expected_income
