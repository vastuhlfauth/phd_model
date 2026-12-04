import json
from datetime import time
from types import SimpleNamespace

import duckdb
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import shapely
from mobgrid.osm import radar_speeds
from mobgrid.osm.config import load_network_config
from mobgrid.osm.costs import _CAR_BUILD_VERSION, _file_signature, _save_checkpoint
from mobgrid.osm.radar_speeds import (
    aggregate_segments,
    load_segments,
    match_file,
    match_points,
    read_measurements,
    write_report,
)
from mobgrid.osm.speed_fit import (
    _fallback_error,
    _fit_all_groups,
    _forward_select,
    _predict_cv,
)
from shapely import LineString, Point


@pytest.mark.parametrize(
    ("delimiter", "stamp"),
    [(";", "2021-01-04T07:00"), (";", "2023-01-02 07:00"), (",", "2024-01-01 07:00")],
)
def test_formats_peak_boundaries_and_weekends(tmp_path, delimiter, stamp):
    csv = tmp_path / "radar.csv"
    rows = [
        (stamp, 1),
        ("2023-01-02 06:59", 2),
        ("2023-01-02 09:30", 3),
        ("2023-01-02 09:29", 8),
        ("2023-01-02 16:30", 4),
        ("2023-01-02 18:59", 9),
        ("2023-01-02 19:00", 5),
        ("2023-01-07 08:00", 6),
        ("2023-01-08 17:00", 7),
    ]
    csv.write_text(
        delimiter.join(["date", "position", "mesure", "limite"])
        + "\n"
        + "".join(
            delimiter.join([date, "45 0", str(speed), "80"]) + "\n"
            for date, speed in rows
        ),
        encoding="utf-8",
    )
    con = duckdb.connect()
    peaks = ((time(7), time(9, 30)), (time(16, 30), time(19)))
    result = read_measurements(con, csv, delimiter, peaks)
    assert result["mesure"].to_pylist() == [2, 3, 5, 6, 7]


def test_nearest_tie_and_max_distance():
    edges = np.array(
        [LineString([(0, 0), (100, 0)]), LineString([(0, 20), (100, 20)])],
        dtype=object,
    )
    indices = match_points(edges, np.array([Point(50, 10), Point(50, 41)]), 20)
    assert indices.tolist() == [0, -1]


def test_prefer_higher_road_class_over_nearer_service_road():
    edges = np.array(
        [
            LineString([(0, 0), (100, 0)]),
            LineString([(0, 10), (100, 10)]),
        ],
        dtype=object,
    )
    indices = match_points(
        edges,
        np.array([Point(50, 1)]),
        20,
        highways=np.array(["service", "primary"]),
        prefer_if_nearest=("service",),
        preferred_classes=("primary",),
    )
    assert indices.tolist() == [1]


def test_keep_residential_match_when_no_higher_class_is_nearby():
    edges = np.array([LineString([(0, 0), (100, 0)])], dtype=object)
    indices = match_points(
        edges,
        np.array([Point(50, 1)]),
        20,
        highways=np.array(["residential"]),
        prefer_if_nearest=("residential",),
        preferred_classes=("primary",),
    )
    assert indices.tolist() == [0]


def test_segment_year_aggregation_and_limit_agreement(tmp_path):
    measurements = tmp_path / "matched.parquet"
    pq.write_table(
        pa.table(
            {
                "segment": [0, 0, 0, 0, 0],
                "year": [2021, 2021, 2021, 2021, 2023],
                "mesure": [40, 60, 80, 100, 30],
                "limite": [50, 50, 70, 70, 70],
            }
        ),
        measurements,
    )
    edges = pa.table(
        {
            "segment": [0],
            "edge_keys": [["1:0:car:f", "1:0:car:r"]],
            "model_limit_kmh": [50.0],
            "highway": ["trunk"],
            "is_urban": [True],
            "length_m": [1000.0],
            "cruising_kmh": [45.0],
            "untagged": [True],
        }
    )
    con = duckdb.connect()
    result = aggregate_segments(con, [measurements], edges)
    rows = result.to_pylist()
    assert len(rows) == 2
    assert rows[0]["edge_keys"] == ["1:0:car:f", "1:0:car:r"]
    assert rows[0]["measurements"] == 4
    assert rows[0]["median_kmh"] == 70
    assert rows[0]["p15_kmh"] == pytest.approx(49)
    assert rows[0]["p85_kmh"] == pytest.approx(91)
    assert rows[0]["radar_limit_kmh"] == 50
    assert rows[0]["limit_agreement_share"] == 0.5
    assert rows[1]["limit_agreement_share"] == 0


def test_report_groups_measurements_moved_by_source_and_destination_class(tmp_path):
    con = duckdb.connect()
    segments = pa.table(
        {
            "segment": [0],
            "highway": ["primary"],
            "is_urban": [False],
            "length_m": [100.0],
            "cruising_kmh": [70.0],
            "model_limit_kmh": [80.0],
            "untagged": [True],
        }
    )
    matched = tmp_path / "matched.parquet"
    pq.write_table(
        pa.table(
            {
                "segment": [0] * 60,
                "year": [2021] * 60,
                "mesure": [75] * 60,
                "limite": [80] * 60,
                "moved_from_highway": ["service"] * 60,
            }
        ),
        matched,
    )
    report = tmp_path / "report.md"

    write_report(
        con,
        [matched],
        segments,
        report,
        50,
        ((time(7), time(9, 30)),),
        20,
    )

    assert "| service | primary | 60 |" in report.read_text(encoding="utf-8")


def test_synthetic_spatial_join_and_report(tmp_path, monkeypatch):
    con = duckdb.connect()
    con.execute("LOAD spatial")
    geom = con.execute(
        """SELECT ST_AsWKB(ST_Transform(
            ST_GeomFromText('LINESTRING (0 45, 0.01 45)'),
            'EPSG:4326', 'EPSG:3035', always_xy := true))"""
    ).fetchone()[0]
    edge_path = tmp_path / "edges.parquet"
    cost_path = tmp_path / "costs.parquet"
    keys = ["1:0:car:f", "1:0:car:r"]
    pq.write_table(
        pa.table(
            {
                "edge_key": keys,
                "way_id": [1, 1],
                "is_forward": [True, False],
                "from_node_id": [1, 2],
                "to_node_id": [2, 1],
                "mode": ["car", "car"],
                "highway": ["trunk", "trunk"],
                "length_m": [800.0, 800.0],
                "geometry_wkb": [geom, geom],
                "oneway": [None, None],
                "lanes": [None, None],
                "motorroad": [False, False],
                "to_degree": [2, 2],
                "mean_grade": [0.0, 0.0],
                "speed_context": ["urban", "urban"],
                "maxspeed_kmh": [None, None],
            }
        ),
        edge_path,
    )
    pq.write_table(pa.table({"edge_key": keys, "is_urban": [True, True]}), cost_path)
    network = load_network_config("config/network.yaml")
    segments, geoms = load_segments(con, edge_path, cost_path, network)
    assert segments["model_limit_kmh"].to_pylist() == [90.0]
    assert segments["edge_keys"].to_pylist() == [keys]
    csv = tmp_path / "radar.csv"
    csv.write_text(
        "date;position;mesure;limite\n"
        "2021-01-04T10:00;45 0.005;75;90\n"
        "2021-01-04T08:00;45 0.005;75;90\n"
        "2021-01-04T10:00;46 0.005;75;90\n",
        encoding="utf-8",
    )
    polygon = shapely.box(-0.1, 44.9, 0.1, 45.1)
    output = tmp_path / "match.parquet"
    assert match_file(
        con, csv, ";", network.radar_speeds.peak_periods, polygon, geoms, 20, output
    ) == (1, 1)
    report = tmp_path / "report.md"
    write_report(
        con,
        [output],
        segments,
        report,
        50,
        network.radar_speeds.peak_periods,
        network.radar_speeds.match_distance_m,
    )
    text = report.read_text(encoding="utf-8")
    assert "| trunk | urban | <50 | 0.80 | <50 | 75.0 | 90.0 | 100.0% |" in text
    assert "| trunk | 0.80 | <50 | 0.0% | 0.0% | 100.0% | 0.0% |" in text
    assert "## Recorded limits by model context" in text
    assert "## Matching preference" in text
    assert "Section 8.1 specifies a 50 km/h urban" in text

    root = tmp_path / "workspace"
    base = root / "data" / "base" / "network" / "2021" / "pilot"
    base.mkdir(parents=True)
    pq.write_table(pq.read_table(edge_path), base / "edges.parquet")
    pq.write_table(pq.read_table(cost_path), base / "car_costs.parquet")
    boundary = root / "boundary.parquet"
    boundary_geom = con.execute(
        """SELECT ST_AsWKB(ST_Transform(
            ST_GeomFromText('POLYGON ((-0.1 44.9, 0.1 44.9, 0.1 45.1,
                                     -0.1 45.1, -0.1 44.9))'),
            'EPSG:4326', 'EPSG:3035', always_xy := true))"""
    ).fetchone()[0]
    pq.write_table(pa.table({"geometry_wkb": [boundary_geom]}), boundary)
    checkpoint = (
        root / "data" / "interim" / "osm" / "2021" / "pilot" / "costs" / "car.json"
    )
    _save_checkpoint(
        checkpoint,
        {
            "version": _CAR_BUILD_VERSION,
            "edges": _file_signature(base / "edges.parquet"),
            "config": network.car_speed.model_dump(mode="json"),
        },
        base / "car_costs.parquet",
    )
    cfg = network.radar_speeds.model_copy(
        update={
            "files": network.radar_speeds.files[:1],
            "boundary_path": "boundary.parquet",
            "output_directory": "output",
            "report_path": "report.md",
            "log_directory": "logs",
        }
    )
    network = network.model_copy(update={"radar_speeds": cfg})
    monkeypatch.setattr(radar_speeds, "load_network_config", lambda _: network)
    monkeypatch.setattr(
        radar_speeds,
        "load_pilot_config",
        lambda _: SimpleNamespace(
            years=(2021,),
            department="33",
            paths={"base": "data/base", "interim": "data/interim"},
        ),
    )
    monkeypatch.setattr(
        radar_speeds,
        "load_manifest",
        lambda _: [SimpleNamespace(id=cfg.files[0].source_id, local_path=str(csv))],
    )
    monkeypatch.setattr(
        radar_speeds.speed_fit,
        "run_fit",
        lambda *args, **kwargs: {"groups": {}},
    )
    args = ["--state", "2021", "--pilot-config", str(root / "config" / "pilot.yaml")]
    assert radar_speeds.main(args) == 0
    part = root / "output" / "dvvrce-2021_matched.parquet"
    modified = part.stat().st_mtime_ns
    assert radar_speeds.main(args) == 0
    assert part.stat().st_mtime_ns == modified
    metadata_path = root / "output" / "dvvrce-2021_matched.json"
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    metadata["signature"]["logic_sha256"] = radar_speeds._PREVIOUS_MATCHING_SHA256
    metadata["signature"]["radar_config"]["fit"].pop("min_recorded_limit_share")
    metadata_path.write_text(json.dumps(metadata), encoding="utf-8")
    with monkeypatch.context() as patch:
        patch.setattr(
            radar_speeds,
            "match_file",
            lambda *args, **kwargs: pytest.fail("fit-only must not match"),
        )
        assert radar_speeds.main([*args, "--fit-only"]) == 0
    assert pq.read_table(root / "output" / "radar_segments_2021.parquet").num_rows == 1
    assert (root / "report.md").is_file()
    with csv.open("a", encoding="utf-8") as stream:
        stream.write("2021-01-04T10:01;45 0.005;80;90\n")
    with pytest.raises(ValueError, match="matching checkpoint is missing or stale"):
        radar_speeds.main([*args, "--fit-only"])
    assert radar_speeds.main(args) == 0
    result = pq.read_table(root / "output" / "radar_segments_2021.parquet")
    assert result["measurements"].to_pylist() == [2]


def test_forward_selection_chooses_context_when_it_reduces_heldout_error():
    fit_config = load_network_config("config/network.yaml").radar_speeds.fit
    context = np.asarray(["urban", "rural"] * 25, dtype=object)
    data = {
        "observed_kmh": np.where(context == "urban", 40.0, 70.0),
        "model_limit_kmh": np.full(50, 50.0),
        "recorded_limit_kmh": np.full(50, 50.0),
        "model_speed_limit_class": np.full(50, "50", dtype=object),
        "measurement_count": np.full(50, 20.0),
        "tile_id": np.repeat(np.arange(10), 5),
        "speed_limit_class": np.full(50, "50", dtype=object),
        "road_class": np.full(50, "primary", dtype=object),
        "context": context,
        "lanes_value": np.ones(50),
        "lanes_missing": np.zeros(50),
    }
    for name in (
        "link_indicator",
        "one_way",
        "dual_carriageway",
        "intersection_spacing_log",
        "intersection_density_400m",
        "activity_density_400m_log",
        "activity_density_4km_log",
        "curvature",
        "mean_grade",
    ):
        data[name] = np.zeros(50)

    result = _forward_select(data, fit_config)

    assert result["selected_features"][0] == "context"
    assert result["final_cv_error_percent"] < 1e-10


def test_fit_uses_recorded_limit_not_wrong_model_limit():
    fit_config = load_network_config("config/network.yaml").radar_speeds.fit
    data = {
        "observed_kmh": np.full(50, 72.0),
        "recorded_limit_kmh": np.full(50, 80.0),
        "model_limit_kmh": np.full(50, 50.0),
        "measurement_count": np.ones(50),
        "tile_id": np.repeat(np.arange(10), 5),
        "speed_limit_class": np.full(50, "80-90", dtype=object),
        "model_speed_limit_class": np.full(50, "50", dtype=object),
        "road_class": np.full(50, "primary", dtype=object),
        "context": np.full(50, "urban", dtype=object),
        "lanes_value": np.ones(50),
        "lanes_missing": np.zeros(50),
    }
    for name in (
        "link_indicator",
        "one_way",
        "dual_carriageway",
        "intersection_spacing_log",
        "intersection_density_400m",
        "activity_density_400m_log",
        "activity_density_4km_log",
        "curvature",
        "mean_grade",
    ):
        data[name] = np.zeros(50)

    result = _forward_select(data, fit_config)

    assert result["intercept"] == pytest.approx(np.log(0.9))
    assert result["final_cv_error_percent"] == pytest.approx(0, abs=1e-10)
    assert result["model_limit_cv_error_percent"] == pytest.approx(37.5)


def test_model_limit_prediction_uses_model_limit_class():
    data = {
        "speed_limit_class": np.array(["50", "80-90"] * 10),
        "model_speed_limit_class": np.array(["50"] * 20),
    }
    recorded = np.array([50.0, 80.0] * 10)
    observed = np.array([25.0, 80.0] * 10)
    weights = np.ones(20)
    folds = np.repeat(np.arange(5), 4)
    _, predictions = _predict_cv(
        ("speed_limit_class",),
        data,
        np.log(observed / recorded),
        np.full(20, 50.0),
        observed,
        weights,
        folds,
        {**data, "speed_limit_class": data["model_speed_limit_class"]},
    )
    assert predictions == pytest.approx(np.full(20, 25.0))


def test_small_group_fallback_uses_group_b_intercept_and_target_edges():
    fit_config = load_network_config("config/network.yaml").radar_speeds.fit
    source = {
        "observed_kmh": np.array([50.0, 100.0]),
        "model_limit_kmh": np.array([50.0, 50.0]),
        "recorded_limit_kmh": np.array([50.0, 50.0]),
        "measurement_count": np.array([10.0, 10.0]),
    }
    target = {
        "observed_kmh": np.array([70.0]),
        "model_limit_kmh": np.array([50.0]),
        "recorded_limit_kmh": np.array([50.0]),
        "measurement_count": np.array([10.0]),
    }

    error = _fallback_error(source, target, {"selected_features": []}, fit_config)

    expected_prediction = 50 * np.sqrt(2)
    assert error == pytest.approx(
        100 * abs(expected_prediction - 70) / 70,
    )
    assert (
        _fallback_error(
            source,
            {name: values[:0] for name, values in target.items()},
            {"selected_features": []},
            fit_config,
        )
        is None
    )


def test_fit_features_use_200m_origin_and_jobs_activity(tmp_path):
    con = duckdb.connect()
    con.execute("LOAD spatial")
    geometry = con.execute(
        """SELECT ST_AsWKB(ST_Transform(
            ST_GeomFromText('LINESTRING (0 45, 0.01 45)'),
            'EPSG:4326', 'EPSG:3035', always_xy := true))"""
    ).fetchone()[0]
    endpoints = con.execute(
        """SELECT ST_X(ST_StartPoint(ST_GeomFromWKB(?))),
                  ST_Y(ST_StartPoint(ST_GeomFromWKB(?))),
                  ST_X(ST_EndPoint(ST_GeomFromWKB(?))),
                  ST_Y(ST_EndPoint(ST_GeomFromWKB(?)))""",
        [geometry] * 4,
    ).fetchone()
    edges = tmp_path / "edges.parquet"
    costs = tmp_path / "costs.parquet"
    keys = ["1:0:car:f", "1:0:car:r"]
    pq.write_table(
        pa.table(
            {
                "edge_key": keys,
                "way_id": [1, 1],
                "from_node_id": [1, 2],
                "to_node_id": [2, 1],
                "is_forward": [True, False],
                "mode": ["car", "car"],
                "highway": ["trunk", "trunk"],
                "length_m": [800.0, 800.0],
                "geometry_wkb": [geometry, geometry],
                "maxspeed_kmh": [None, None],
                "oneway": [None, None],
                "speed_context": ["urban", "urban"],
                "lanes": [None, None],
                "motorroad": [False, False],
                "to_degree": [2, 2],
                "mean_grade": [0.0, 0.0],
            }
        ),
        edges,
    )
    pq.write_table(pa.table({"edge_key": keys, "is_urban": [True, True]}), costs)
    network = load_network_config("config/network.yaml")
    segments, _ = load_segments(con, edges, costs, network)
    nodes = tmp_path / "nodes.parquet"
    pq.write_table(
        pa.table(
            {
                "node_id": [1, 2],
                "x": [endpoints[0], endpoints[2]],
                "y": [endpoints[1], endpoints[3]],
            }
        ),
        nodes,
    )
    x = (endpoints[0] + endpoints[2]) / 2
    y = (endpoints[1] + endpoints[3]) / 2
    cell_id = (int(y // 200) * 100000) + int(x // 200)
    origins = tmp_path / "origins.parquet"
    jobs = tmp_path / "jobs.parquet"
    pq.write_table(pa.table({"cell_id": [cell_id], "ind": [100.0]}), origins)
    pq.write_table(pa.table({"cell_id": [cell_id], "jobs": [20.0]}), jobs)
    matched = tmp_path / "matched.parquet"
    pq.write_table(
        pa.table({"segment": [0] * 5, "mesure": [72] * 5, "limite": [80] * 4 + [50]}),
        matched,
    )

    features = radar_speeds.speed_fit._build_fit_features(
        con,
        edges,
        nodes,
        origins,
        jobs,
        [matched],
        segments,
        network,
    )

    assert features["group_name"].to_pylist() == ["A"]
    assert features["context"].to_pylist() == ["urban"]
    assert features["speed_limit_class"].to_pylist() == ["80-90"]
    assert features["recorded_limit_kmh"].to_pylist() == [80]
    assert features["recorded_limit_share"].to_pylist() == pytest.approx([0.8])
    assert features["model_speed_limit_class"].to_pylist() == ["80-90"]
    assert features["activity_density_400m_log"][0].as_py() > 0
    assert features["curvature"].to_pylist() == [0.0]


def test_consistency_filter_and_group_c_not_fitted(tmp_path):
    network = load_network_config("config/network.yaml")
    fit = network.radar_speeds.fit.model_copy(update={"min_training_segments": 5})
    n = 15
    table = pa.table(
        {
            "group_name": ["B"] * 10 + ["C"] * 5,
            "observed_kmh": [72.0] * n,
            "model_limit_kmh": [50.0] * n,
            "recorded_limit_kmh": [80.0] * n,
            "recorded_limit_share": [0.8] * 5 + [0.79] * 5 + [1.0] * 5,
            "measurement_count": [5] * n,
            "tile_id": list(range(5)) * 3,
            "speed_limit_class": ["80-90"] * n,
            "model_speed_limit_class": ["50"] * n,
            "road_class": ["primary"] * 10 + ["service"] * 5,
            "context": ["urban"] * n,
            "lanes_value": [1.0] * n,
            "lanes_missing": [0.0] * n,
            "link_indicator": [0.0] * n,
            "one_way": [0.0] * n,
            "dual_carriageway": [0.0] * n,
            "intersection_spacing_m": [100.0] * n,
            "intersection_density_400m": [0.0] * n,
            "activity_density_400m_log": [0.0] * n,
            "activity_density_4km_log": [0.0] * n,
            "curvature": [0.0] * n,
            "mean_grade": [0.0] * n,
        }
    )

    result = _fit_all_groups(table, fit)

    assert result["groups"]["B"]["segments"] == 5
    assert result["groups"]["B"]["excluded_inconsistent_segments"] == 5
    assert result["groups"]["C"]["status"] == "diagnostic_only"
    assert "intercept" not in result["groups"]["C"]
    assert "source_group" not in result["groups"]["C"]
    result["validation"] = {
        "cv_folds": fit.cv_folds,
        "cv_tile_size_m": fit.cv_tile_size_m,
        "measurement_weight_cap": fit.measurement_weight_cap,
        "min_recorded_limit_share": fit.min_recorded_limit_share,
        "min_error_reduction_percentage_points": (
            fit.min_error_reduction_percentage_points
        ),
    }
    matched = tmp_path / "matched.parquet"
    pq.write_table(
        pa.table(
            {
                "segment": [0] * 5,
                "year": [2021] * 5,
                "mesure": [72] * 5,
                "limite": [80] * 5,
                "moved_from_highway": [None] * 5,
            }
        ),
        matched,
    )
    segments = pa.table(
        {
            "segment": [0],
            "highway": ["primary"],
            "is_urban": [True],
            "length_m": [100.0],
            "cruising_kmh": [50.0],
            "model_limit_kmh": [50.0],
            "untagged": [True],
        }
    )
    report = tmp_path / "report.md"
    write_report(
        duckdb.connect(),
        [matched],
        segments,
        report,
        50,
        network.radar_speeds.peak_periods,
        20,
        result,
    )
    text = report.read_text(encoding="utf-8")
    assert "| B | primary | urban | <50 | <50 |" in text
    assert "Model-limit held-out error: 37.50%" in text
    assert "| primary | <50 | 0.00 | 37.50 |" in text
    assert "Not fitted or borrowed" in text
