import json
import math
import subprocess
import sys
from datetime import date, datetime, time
from pathlib import Path

import duckdb
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import shapely
from mobgrid.osm import avatar_factors
from mobgrid.osm.config import load_network_config


def test_day_type_keeps_holiday_bridge_days_apart():
    public = {date(2024, 5, 8)}
    school = {date(2024, 5, 9)}
    assert (
        avatar_factors.classify_day(date(2024, 5, 6), public, school)
        == "school-term-weekday"
    )
    assert (
        avatar_factors.classify_day(date(2024, 5, 9), public, school)
        == "school-holiday-weekday"
    )
    assert (
        avatar_factors.classify_day(date(2024, 5, 8), public, school)
        == "weekend-or-public-holiday"
    )
    assert (
        avatar_factors.classify_day(date(2024, 5, 11), public, school)
        == "weekend-or-public-holiday"
    )


def test_school_holiday_parser_can_select_non_pilot_zone(tmp_path):
    path = tmp_path / "school.csv"
    path.write_text(
        "zones;location;population;start_date;end_date\n"
        "Zone A;Bordeaux;-;2024-02-10;2024-02-12\n"
        "Zone B;Rennes;-;2024-02-17;2024-02-19\n",
        encoding="utf-8",
    )
    assert avatar_factors.parse_school_holiday_csv(
        path, zone="Zone B", location=None,
    ) == {date(2024, 2, 17), date(2024, 2, 18)}


def test_calendar_covers_period_and_public_holiday_takes_precedence():
    table = avatar_factors.build_calendar(
        date(2024, 5, 6),
        date(2024, 5, 11),
        school_holidays={date(2024, 5, 7)},
        public_holidays={date(2024, 5, 7), date(2024, 5, 8)},
    )
    rows = table.to_pylist()
    assert [row["day_type"] for row in rows] == [
        "school-term-weekday",
        "weekend-or-public-holiday",
        "weekend-or-public-holiday",
        "school-term-weekday",
        "school-term-weekday",
        "weekend-or-public-holiday",
    ]


def test_peak_factor_uses_inverse_speed_mean_and_daily_median(tmp_path):
    con = duckdb.connect()
    measures = pa.table(
        {
            "count_point_id": [1] * 10,
            "measure_start_local": pa.array(
                [
                    datetime.fromisoformat(value)
                    for value in [
                        "2024-05-06T08:00:00",
                        "2024-05-06T08:06:00",
                        "2024-05-06T08:12:00",
                        "2024-05-06T08:18:00",
                        "2024-05-06T08:24:00",
                        "2024-05-07T08:00:00",
                        "2024-05-07T08:06:00",
                        "2024-05-07T08:12:00",
                        "2024-05-07T08:18:00",
                        "2024-05-07T08:24:00",
                    ]
                ],
                type=pa.timestamp("s"),
            ),
            "speed_kmh": [40.0, 40.0, 40.0, 20.0, 20.0, 80.0, 80.0, 80.0, 80.0, 80.0],
            "speed_usable": [True] * 10,
            "speed_confidence": ["A", "A", "A", "D", "D", "A", "A", "A", "A", "A"],
        }
    )
    calendar = avatar_factors.build_calendar(
        date(2024, 5, 6),
        date(2024, 5, 7),
        school_holidays=set(),
        public_holidays=set(),
    )
    output = tmp_path / "factors.parquet"
    avatar_factors.compute_peak_factors(
        con,
        measures,
        calendar,
        station_ids=[1],
        references={1: 80.0},
        minimum_distinct_days=2,
        minimum_intervals_per_hour=5,
        output=output,
    )
    rows = pq.read_table(output).to_pylist()
    row = next(
        row
        for row in rows
        if row["day_type"] == "school-term-weekday" and row["local_hour"] == 8
    )
    assert row["mean_factor"] == pytest.approx(1.9)
    assert row["daily_median_factor"] == pytest.approx(1.9)
    assert row["p15_factor"] == pytest.approx(1.27)
    assert row["p85_factor"] == pytest.approx(2.53)
    assert row["distinct_days"] == 2
    assert row["interval_count"] == 10
    assert row["d_interval_share"] == 0.2


def test_module_cli_exposes_help():
    result = subprocess.run(
        [sys.executable, "-m", "mobgrid.osm.avatar_factors", "--help"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert "usage:" in result.stdout


def test_density_taper_below_minimum_and_above_p05():
    assert avatar_factors.density_taper_weight(
        density_log=2.0,
        density_min_log=2.9,
        density_p05_log=5.14,
    ) == 0.0
    assert avatar_factors.density_taper_weight(
        density_log=5.14,
        density_min_log=2.9,
        density_p05_log=5.14,
    ) == 1.0
    assert avatar_factors.density_taper_weight(
        density_log=4.02,
        density_min_log=2.9,
        density_p05_log=5.14,
    ) == pytest.approx(0.5)


def test_period_factor_leaves_other_road_classes_at_one():
    factor = avatar_factors.edge_peak_factor(
        highway="residential",
        model=None,
        features={},
        density_log=10.0,
        density_min_log=2.9,
        density_p05_log=5.14,
    )
    assert factor == {
        "F_model": 1.0,
        "w": 0.0,
        "F": 1.0,
    }


def test_optional_duan_smearing_scales_the_modelled_factor():
    factor = avatar_factors.edge_peak_factor(
        highway="motorway",
        model={
            "intercept": math.log(1.5),
            "coefficients": [],
            "coefficient_values": [],
        },
        features={},
        density_log=5.14,
        density_min_log=2.9,
        density_p05_log=5.14,
        smearing_factor=2.0,
    )
    assert factor["F_model"] == pytest.approx(3.0)
    assert factor["F"] == pytest.approx(3.0)


def test_smearing_preflight_rejects_old_model_before_apply():
    old_model = {"models": {"AM peak|school-term-weekday": {}}}
    avatar_factors._validate_apply_smearing(old_model, enabled=False)
    with pytest.raises(ValueError, match=r"model --force"):
        avatar_factors._validate_apply_smearing(old_model, enabled=True)
    complete_model = {
        "models": {
            f"{period}|{day_type}": {"duan_smearing_factor": 1.2}
            for period in ("AM peak", "PM peak", "interpeak")
            for day_type in ("school-term-weekday", "school-holiday-weekday")
        }
    }
    avatar_factors._validate_apply_smearing(complete_model, enabled=True)
    complete_model["models"]["AM peak|school-term-weekday"][
        "duan_smearing_factor"
    ] = 0.0
    with pytest.raises(ValueError, match="AM peak"):
        avatar_factors._validate_apply_smearing(complete_model, enabled=True)


@pytest.mark.parametrize(
    "enabled, expected", [(False, "not applied"), (True, "applied")]
)
def test_oof_report_states_smearing_configuration(enabled, expected):
    lines = avatar_factors._oof_factor_report_lines(
        None, {}, smearing_applied=enabled
    )
    assert f"Duan smearing is {expected}." in " ".join(lines)


def test_oof_factor_metrics_report_arithmetic_means_and_duan_smearing():
    candidates = pa.Table.from_pylist(
        [
            {
                "period": "AM peak",
                "day_type": "school-term-weekday",
                "factor": 2.0,
            },
            {
                "period": "AM peak",
                "day_type": "school-term-weekday",
                "factor": 4.0,
            },
        ]
    )
    metrics = avatar_factors._oof_factor_metrics(
        candidates,
        {
            "AM peak|school-term-weekday": {
                "out_of_fold_predictions": [1.0, 2.0],
            }
        },
    )
    assert metrics == [
        {
            "period": "AM peak",
            "day_type": "school-term-weekday",
            "station_count": 2,
            "mean_observed": 3.0,
            "mean_predicted": 1.5,
            "observed_to_predicted_mean_ratio": 2.0,
            "duan_smearing_factor": 2.0,
        }
    ]
    report_lines = avatar_factors._oof_factor_report_lines(
        candidates,
        {
            "AM peak|school-term-weekday": {
                "out_of_fold_predictions": [1.0, 2.0],
            }
        },
    )
    assert any("Observed/predicted mean ratio" in line for line in report_lines)
    assert any("| 3.000 | 1.500 | 2.000 | 2.000 |" in line for line in report_lines)


def test_radial_check_excludes_configured_roads_only():
    candidates = pa.Table.from_pylist(
        [
            {
                "count_point_id": 1,
                "op_road_name": "N230",
                "op_destination": "Vers Paris",
                "inbound": 1.0,
            },
            {
                "count_point_id": 2,
                "op_road_name": "A63",
                "op_destination": "Vers A10",
                "inbound": 1.0,
            },
            {
                "count_point_id": 3,
                "op_road_name": "A62",
                "op_destination": "Vers Bordeaux",
                "inbound": 1.0,
            },
        ]
    )
    checked, failures = avatar_factors._radial_check_results(
        candidates,
        excluded_roads=("N230",),
    )
    assert checked == {2, 3}
    assert failures == [(2, "A63", "Vers A10")]


def test_station_check_skips_unmodelled_day_types_and_keeps_factor_one():
    periods = pa.Table.from_pylist(
        [
            {"count_point_id": 1, "day_type": "school-term-weekday",
             "period": "AM peak", "factor": 1.4},
            {"count_point_id": 1, "day_type": "weekend-or-public-holiday",
             "period": "AM peak", "factor": 1.2},
            {"count_point_id": 2, "day_type": "school-term-weekday",
             "period": "AM peak", "factor": 1.1},
        ]
    )
    matches = pa.Table.from_pylist(
        [
            {"count_point_id": 1, "edge_key": "national"},
            {"count_point_id": 2, "edge_key": "primary"},
        ]
    )
    factors = pa.Table.from_pylist(
        [
            {"edge_key": "national", "day_type": "school-term-weekday",
             "period": "AM peak", "F": 1.5},
        ]
    )
    highways = {"national": "motorway", "primary": "primary"}
    groups = avatar_factors._station_check_groups(
        periods, matches, factors, highways
    )
    assert groups == {("AM peak", "school-term-weekday"): [(1.5, 1.4), (1.0, 1.1)]}

    with pytest.raises(ValueError, match="national.*school-term-weekday.*AM peak"):
        avatar_factors._station_check_groups(
            periods, matches, factors.slice(0, 0), highways
        )


def test_apply_costs_match_slow_reference_on_synthetic_network(tmp_path):
    edge_rows = [
        {
            "edge_key": "motorway-1",
            "mode": "car",
            "highway": "motorway",
            "length_m": 1000.0,
            "geometry_wkb": shapely.to_wkb(
                shapely.LineString([(0.0, 0.0), (1.0, 0.0)])
            ),
        },
        {
            "edge_key": "trunk-link-1",
            "mode": "car",
            "highway": "trunk_link",
            "length_m": 1200.0,
            "geometry_wkb": shapely.to_wkb(
                shapely.LineString([(2.0, 0.0), (3.0, 0.0)])
            ),
        },
        {
            "edge_key": "primary-1",
            "mode": "car",
            "highway": "primary",
            "length_m": 800.0,
            "geometry_wkb": shapely.to_wkb(
                shapely.LineString([(4.0, 0.0), (5.0, 0.0)])
            ),
        },
        {
            "edge_key": "bike-1",
            "mode": "bike",
            "highway": "cycleway",
            "length_m": 500.0,
            "geometry_wkb": shapely.to_wkb(
                shapely.LineString([(6.0, 0.0), (7.0, 0.0)])
            ),
        },
    ]
    feature_rows = [
        {
            "edge_key": edge["edge_key"],
            "road_class": edge["highway"],
            "link_indicator": 0.0,
            "lanes_value": 2.0,
            "lanes_missing": 0.0,
            "intersection_spacing_m": 500.0,
            "intersection_density_400m": 1.0,
            "activity_density_400m_log": 2.0,
            "activity_density_4km_log": 5.14,
        }
        for edge in edge_rows
    ]
    edges_path = tmp_path / "edges.parquet"
    features_path = tmp_path / "features.parquet"
    costs_path = tmp_path / "car_costs.parquet"
    pq.write_table(pa.Table.from_pylist(edge_rows), edges_path)
    pq.write_table(pa.Table.from_pylist(feature_rows), features_path)
    pq.write_table(
        pa.table(
            {
                "edge_key": ["motorway-1", "trunk-link-1", "primary-1"],
                "time_s": [10.0, 20.0, 30.0],
                "is_urban": [False, True, False],
                "road_class": ["motorway", "trunk_link", "primary"],
                "speed_limit_bucket": ["motorway", "trunk", "primary"],
            }
        ),
        costs_path,
    )
    network_config = load_network_config("config/network.yaml")
    assert network_config.avatar is not None
    assert network_config.avatar.peak_factors is not None
    cfg = network_config.avatar.peak_factors.model_copy(
        update={"apply_duan_smearing": False}
    )
    models = {
        f"{period}|{day_type}": {
            "intercept": math.log(1.5),
            "coefficients": [],
            "coefficient_values": [],
        }
        for period in ("AM peak", "PM peak", "interpeak")
        for day_type in (
            "school-term-weekday",
            "school-holiday-weekday",
        )
    }

    con = duckdb.connect()
    try:
        edges, features = avatar_factors._read_application_inputs(
            con,
            edges_path=edges_path,
            edge_features_path=features_path,
        )
        assert {row["edge_key"] for row in edges.to_pylist()} == {
            "motorway-1",
            "trunk-link-1",
        }
        factors, summary = avatar_factors.build_applied_peak_factors(
            edges=edges,
            edge_features=features,
            activity_cells=pa.Table.from_pylist([]),
            peak_model={"models": models},
            network=network_config,
            cfg=cfg,
            boundary=shapely.box(-0.1, -0.1, 0.6, 0.1),
        )
        assert len(factors) == 12
        assert set(factors["F"].to_pylist()) == {1.5}
        assert summary == {"halo_edge_count": 1, "halo_length_m": 1200.0}

        indexed, indexed_summary = avatar_factors.build_applied_peak_factors(
            edges=edges,
            edge_features=features,
            activity_cells=pa.Table.from_pylist([]),
            peak_model={"models": models},
            network=network_config,
            cfg=cfg,
            boundary=shapely.box(-0.1, -0.1, 0.6, 0.1),
            inbound_values=np.zeros(len(edges)),
        )
        assert indexed.equals(factors)
        assert indexed_summary == summary

        from mobgrid.osm.speed_features import ActivityDiscIndex, indexed_inbound

        model = models["AM peak|school-term-weekday"]
        model["coefficients"] = [{
            "term": "inbound", "mean": 0.0, "scale": 1.0, "impute": 0.0,
            "training_min": -10.0, "training_max": 10.0,
        }]
        model["coefficient_values"] = [model["intercept"], 0.1]
        activity = pa.table({
            "x": [-4500.0, 4500.0], "y": [0.0, 0.0],
            "activity": [10.0, 100000.0],
        })
        geometry = shapely.from_wkb(edges["geometry_wkb"].to_numpy())
        inbound = indexed_inbound(
            geometry, ActivityDiscIndex(activity),
            network_config.avatar.bearing_half_window_m,
            network_config.radar_speeds.fit.activity_density_radii_m[1],
        )
        kwargs = dict(
            edges=edges, edge_features=features, activity_cells=activity,
            peak_model={"models": models}, network=network_config, cfg=cfg,
            boundary=None, periods=[("AM peak", "school-term-weekday")],
        )
        slow, _ = avatar_factors.build_applied_peak_factors(**kwargs)
        fast, _ = avatar_factors.build_applied_peak_factors(
            **kwargs, inbound_values=inbound,
        )
        assert fast["F"].to_pylist() == pytest.approx(slow["F"].to_pylist())
        assert any(value > 1.5 for value in slow["F"].to_pylist())
        model["coefficients"] = []
        model["coefficient_values"] = []

        for model in models.values():
            model["duan_smearing_factor"] = 2.0
        smeared, _ = avatar_factors.build_applied_peak_factors(
            edges=edges,
            edge_features=features,
            activity_cells=pa.Table.from_pylist([]),
            peak_model={"models": models},
            network=network_config,
            cfg=cfg.model_copy(update={"apply_duan_smearing": True}),
            boundary=None,
        )
        assert set(smeared["F"].to_pylist()) == {3.0}

        outputs = avatar_factors.write_period_car_costs(
            con=con,
            car_costs=costs_path,
            factors=factors,
            output_directory=tmp_path / "period_costs",
        )
        assert len(outputs) == 6
        for output in outputs:
            times = {
                row["edge_key"]: row["time_s"]
                for row in pq.read_table(output).to_pylist()
            }
            assert times == {
                "motorway-1": 15.0,
                "trunk-link-1": 30.0,
                "primary-1": 30.0,
            }
        factor_file = tmp_path / "factors.parquet"
        pq.write_table(factors, factor_file)
        selected = avatar_factors.write_period_car_costs(
            con=con, car_costs=costs_path, factors=factor_file,
            output_directory=tmp_path / "selected",
            periods=[("AM peak", "school-term-weekday")],
        )
        assert len(selected) == 1
        assert pq.read_table(selected[0]).to_pylist() == (
            pq.read_table(outputs[0]).to_pylist()
        )
    finally:
        con.close()


def test_daily_percentiles_are_not_weighted_by_interval_count():
    con = duckdb.connect()
    moments = [
        datetime(2024, 5, day, 8, minute * 6)
        for day, count in [(6, 5), (7, 10), (8, 4)]
        for minute in range(count)
    ]
    measures = pa.table(
        {
            "count_point_id": [1] * 19,
            "measure_start_local": moments,
            "speed_kmh": [40.0] * 5 + [80.0] * 10 + [20.0] * 4,
            "speed_usable": [True] * 19,
            "speed_confidence": ["A"] * 19,
        }
    )
    calendar = avatar_factors.build_calendar(
        date(2024, 5, 6),
        date(2024, 5, 8),
        school_holidays=set(),
        public_holidays=set(),
    )
    factors = avatar_factors.compute_peak_factors(
        con,
        measures,
        calendar,
        station_ids=[1],
        references={1: 80.0},
        minimum_distinct_days=2,
        minimum_intervals_per_hour=5,
    )
    row = next(
        row
        for row in factors.to_pylist()
        if row["day_type"] == "school-term-weekday" and row["local_hour"] == 8
    )
    assert row["mean_factor"] == pytest.approx(20 / 15)
    assert row["daily_median_factor"] == pytest.approx(1.5)
    assert row["distinct_days"] == 2
    assert row["interval_count"] == 15
    too_few = avatar_factors.compute_peak_factors(
        con,
        measures,
        calendar,
        station_ids=[1],
        references={1: 80.0},
        minimum_distinct_days=3,
        minimum_intervals_per_hour=5,
    )
    row = next(
        row
        for row in too_few.to_pylist()
        if row["day_type"] == "school-term-weekday" and row["local_hour"] == 8
    )
    assert row["mean_factor"] is None


def test_reference_windows_are_end_exclusive(tmp_path):
    con = duckdb.connect()
    moments = [
        datetime(2024, 5, 6, 4, 30),
        datetime(2024, 5, 6, 5, 30),
        datetime(2024, 5, 6, 10, 30),
        datetime(2024, 5, 6, 15, 30),
        datetime(2024, 5, 6, 16, 30),
    ]
    measures = pa.table(
        {
            "count_point_id": [1] * 5,
            "measure_start_local": moments,
            "speed_kmh": [80.0, 20.0, 60.0, 60.0, 20.0],
            "speed_usable": [True] * 5,
        }
    )
    stations = pa.table(
        {"count_point_id": [1], "station_name": ["Test"], "op_road_name": ["A630"]}
    )
    matches = pa.table(
        {
            "count_point_id": [1],
            "match_status": ["directional"],
            "position_conflict": [False],
            "sibling_conflict": [False],
            "cruising_kmh": [80.0],
        }
    )
    calendar = avatar_factors.build_calendar(
        date(2024, 5, 6),
        date(2024, 5, 6),
        school_holidays=set(),
        public_holidays=set(),
    )
    cfg = load_network_config("config/network.yaml").avatar.peak_factors
    references = avatar_factors.compute_station_references(
        con,
        measures=measures,
        matches=matches,
        stations=stations,
        calendar=calendar,
        output=tmp_path / "references.parquet",
        cfg=cfg,
        station_usable_share_min=0.0,
    )
    row = references.to_pylist()[0]
    assert row["reference_a_kmh"] == pytest.approx(80.0)
    assert row["reference_b_kmh"] == pytest.approx(60.0)


def test_school_calendar_real_field_names_and_paris_timestamps(tmp_path):
    path = tmp_path / "school.csv"
    path.write_text(
        "zones;location;population;start_date;end_date;description\n"
        "Zone A;Bordeaux;Élèves;2023-10-22T22:00:00Z;2023-11-05T23:00:00Z;Toussaint\n"
        "Zone B;Bordeaux;Élèves;2023-10-21T22:00:00Z;2023-11-06T23:00:00Z;Wrong zone\n"
        "Zone A;Lyon;Élèves;2023-10-21T22:00:00Z;2023-11-06T23:00:00Z;Wrong location\n"
        "Zone A;Bordeaux;Personnel;"
        "2023-10-21T22:00:00Z;2023-11-06T23:00:00Z;Teachers\n",
        encoding="utf-8",
    )
    school = avatar_factors.parse_school_holiday_csv(path)
    assert date(2023, 10, 23) in school
    assert date(2023, 11, 5) in school
    assert date(2023, 11, 6) not in school


def test_network_config_loads_peak_factors():
    config = load_network_config("config/network.yaml")
    assert config.avatar is not None
    assert config.avatar.peak_factors is not None
    assert config.avatar.peak_factors.default_reference == "b"
    assert config.avatar.peak_factors.radial_check_excluded_roads == ("N230",)


def test_cli_all_runs_synthetic_cached_pipeline(tmp_path):
    network_text = Path("config/network.yaml").read_text(encoding="utf-8")
    output_dir = tmp_path / "avatar"
    calendar_dir = tmp_path / "calendar"
    report = tmp_path / "peak_report.md"
    figure = tmp_path / "peak_report.png"
    network_text = network_text.replace(
        "  output_directory: data/interim/avatar",
        f"  output_directory: {output_dir.as_posix()}",
    )
    network_text = network_text.replace(
        "    calendar_cache_directory: data/raw/calendar",
        f"    calendar_cache_directory: {calendar_dir.as_posix()}",
    )
    network_text = network_text.replace(
        "    report_path: docs/data/step12_avatar_peak_factors.md",
        f"    report_path: {report.as_posix()}",
    )
    network_text = network_text.replace(
        "    figure_path: docs/data/step12_avatar_peak_factors.png",
        f"    figure_path: {figure.as_posix()}",
    )
    network_text = network_text.replace(
        "  period_start: 2023-10-25",
        "  period_start: 2024-05-06",
    )
    network_text = network_text.replace(
        "  period_end: 2024-10-31",
        "  period_end: 2024-05-07",
    )
    network_text = network_text.replace(
        "    min_station_usable_share: 0.5",
        "    min_station_usable_share: 0.0",
    )
    network_text = network_text.replace(
        "    min_distinct_days: 20",
        "    min_distinct_days: 1",
    )
    network_text = network_text.replace(
        "    min_intervals_per_hour: 5",
        "    min_intervals_per_hour: 1",
    )
    network_path = tmp_path / "network.yaml"
    network_path.write_text(network_text, encoding="utf-8")

    calendar_dir.mkdir()
    (calendar_dir / "metropole.json").write_text(
        json.dumps({"2024-05-08": "Fête nationale"}), encoding="utf-8"
    )
    (calendar_dir / "fr-en-calendrier-scolaire.csv").write_text(
        "zones;location;population;start_date;end_date\n"
        "Zone A;Bordeaux;Élèves;"
        "2024-04-28T22:00:00Z;2024-05-13T22:00:00Z\n",
        encoding="utf-8",
    )

    output_dir.mkdir()
    pq.write_table(
        pa.table(
            {
                "count_point_id": [1],
                "station_name": ["Test"],
                "count_point_name": ["Test"],
                "op_road_name": ["A630"],
            }
        ),
        output_dir / "stations.parquet",
    )
    pq.write_table(
        pa.table(
            {
                "count_point_id": [1],
                "match_status": ["directional"],
                "position_conflict": [False],
                "sibling_conflict": [False],
                "cruising_kmh": [80.0],
                "highway": ["motorway"],
            }
        ),
        output_dir / "station_edges.parquet",
    )
    moments = [
        datetime(2024, 5, day, hour, minute)
        for day in (6, 7)
        for hour in (8, 17)
        for minute in (0, 6, 12)
    ]
    pq.write_table(
        pa.table(
            {
                "count_point_id": [1] * len(moments),
                "measure_start_local": pa.array(moments, type=pa.timestamp("us")),
                "speed_kmh": [40.0] * len(moments),
                "speed_usable": [True] * len(moments),
                "speed_confidence": ["A"] * len(moments),
            }
        ),
        output_dir / "measures.parquet",
    )

    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "mobgrid.osm.avatar_factors",
            "all",
            "--network-config",
            str(network_path),
            "--pilot-config",
            str(tmp_path / "config" / "pilot.yaml"),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert (tmp_path / "peak_report.md").is_file()


def test_compute_period_factors_uses_exact_peaks_and_floors():
    con = duckdb.connect()
    moments = [
        datetime(2024, 5, day, hour, minute)
        for day in (6, 7)
        for hour in (7, 8, 9, 16, 17, 18)
        for minute in (0, 6)
    ]
    measures = pa.table(
        {
            "count_point_id": [1] * len(moments),
            "measure_start_local": pa.array(moments, type=pa.timestamp("us")),
            "speed_kmh": [40.0] * len(moments),
            "speed_usable": [True] * len(moments),
            "speed_confidence": ["A"] * len(moments),
            "flow_veh_h": [100] * len(moments),
            "flow_trucks_veh_h": [10] * len(moments),
        }
    )
    calendar = avatar_factors.build_calendar(
        date(2024, 5, 6),
        date(2024, 5, 7),
        school_holidays=set(),
        public_holidays=set(),
    )
    table = avatar_factors.compute_period_factors(
        con,
        measures,
        calendar,
        station_ids=[1],
        references={1: 80.0},
        peak_periods=(("07:00", "09:30"), ("16:30", "19:00")),
        minimum_distinct_days=2,
        minimum_intervals_per_period=6,
    )
    row = next(
        row
        for row in table.to_pylist()
        if row["period"] == "AM peak"
        and row["day_type"] == "school-term-weekday"
    )
    assert row["factor"] == pytest.approx(2.0)
    assert row["factor_before_floor"] == pytest.approx(2.0)

    below = avatar_factors.compute_period_factors(
        con,
        measures,
        calendar,
        station_ids=[1],
        references={1: 40.0},
        peak_periods=(("07:00", "09:30"), ("16:30", "19:00")),
        minimum_distinct_days=2,
        minimum_intervals_per_period=6,
    )
    row = next(
        row
        for row in below.to_pylist()
        if row["period"] == "AM peak"
        and row["day_type"] == "school-term-weekday"
    )
    assert row["factor"] == 1.0
    assert row["factor_before_floor"] == pytest.approx(1.0)


def test_model_periods_use_validated_configuration_and_are_json_serializable():
    config = load_network_config("config/network.yaml")
    periods = avatar_factors.model_periods(config.radar_speeds.peak_periods)

    assert periods == (("07:00", "09:30"), ("16:30", "19:00"))
    assert json.loads(json.dumps({"periods": periods}))["periods"] == [
        ["07:00", "09:30"],
        ["16:30", "19:00"],
    ]

    con = duckdb.connect()
    measures = pa.table(
        {
            "count_point_id": [1, 1, 1],
            "measure_start_local": [
                datetime(2024, 5, 6, 9, 24),
                datetime(2024, 5, 6, 9, 30),
                datetime(2024, 5, 6, 16, 30),
            ],
            "speed_kmh": [40.0, 80.0, 20.0],
            "speed_usable": [True, True, True],
        }
    )
    calendar = avatar_factors.build_calendar(
        date(2024, 5, 6),
        date(2024, 5, 6),
        school_holidays=set(),
        public_holidays=set(),
    )
    factors = avatar_factors.compute_period_factors(
        con,
        measures,
        calendar,
        station_ids=[1],
        references={1: 80.0},
        peak_periods=periods,
        minimum_distinct_days=1,
        minimum_intervals_per_period=1,
    )
    assert {
        row["period"]: row["factor"]
        for row in factors.to_pylist()
    } == pytest.approx({"AM peak": 2.0, "interpeak": 1.0, "PM peak": 4.0})


def test_model_periods_reject_subminute_boundaries():
    with pytest.raises(ValueError, match="whole minutes"):
        avatar_factors.model_periods(((time(7, 0, 1), time(9, 30)),))


def test_inbound_activity_feature_is_forward_minus_backward():
    activity = pa.table(
        {
            "gx": [0, 20, -20],
            "gy": [0, 0, 0],
            "activity": [100.0, 100.0, 100.0],
        }
    )
    value = avatar_factors.compute_inbound_feature(
        station_x_m=0.0,
        station_y_m=0.0,
        bearing_deg=0.0,
        activity_cells=activity,
        grid_cell_m=200,
        radius_m=4000,
    )
    assert value == pytest.approx(0.0)

    ahead = pa.table(
        {"gx": [10], "gy": [10], "activity": [100.0]}
    )
    slow = math.log1p(100.0 / (math.pi * 16.0)) - math.log1p(0.0)
    fast = avatar_factors.compute_inbound_feature(
        station_x_m=0.0,
        station_y_m=0.0,
        bearing_deg=0.0,
        activity_cells=ahead,
        grid_cell_m=200,
        radius_m=4000,
    )
    assert fast == pytest.approx(slow)


def test_positional_station_inbound_uses_matched_edge_bearing():
    stations = pa.table(
        {
            "count_point_id": [1],
            "station_name": ["positional-site"],
            "op_road_name": ["A62"],
            "op_destination": ["Vers Toulouse"],
            "x_3035": [0.0],
            "y_3035": [0.0],
        }
    )
    matches = pa.table(
        {"count_point_id": [1], "match_status": ["positional"], "edge_key": ["edge-1"]}
    )
    edge_features = pa.table(
        {
            "edge_key": ["edge-1"],
            "road_class": ["primary"],
            "link_indicator": [0.0],
            "lanes_value": [2.0],
        }
    )
    edges = pa.table(
        {
            "edge_key": ["edge-1"],
            "geometry_wkb": [
                shapely.to_wkb(
                    shapely.LineString([(-200.0, -2000.0), (200.0, 2000.0)])
                )
            ],
        }
    )
    activity = pa.table(
        {"gx": [10], "gy": [10], "activity": [100.0]}
    )
    period_factors = pa.table(
        {
            "count_point_id": [1],
            "station_name": ["positional-site"],
            "period": ["AM peak"],
            "day_type": ["school-term-weekday"],
            "factor": [1.0],
        }
    )
    candidates = avatar_factors.build_peak_candidate_features(
        period_factors=period_factors,
        stations=stations,
        matches=matches,
        edge_features=edge_features,
        edges=edges,
        activity_cells=activity,
        grid_cell_m=200,
        radius_m=4000,
        bearing_half_window_m=100.0,
    )
    assert candidates["inbound"][0].as_py() > 0.0


def test_spearman_average_ranks_and_negative_correlation():
    tied = avatar_factors._spearman(
        np.asarray([1.0, 2.0, 2.0, 3.0]),
        np.asarray([1.0, 2.0, 2.0, 4.0]),
    )
    negative = avatar_factors._spearman(
        np.asarray([1.0, 2.0, 3.0, 4.0]),
        np.asarray([4.0, 3.0, 2.0, 1.0]),
    )
    assert tied == pytest.approx(1.0)
    assert negative == pytest.approx(-1.0)


def test_sparse_categorical_primary_merges_to_trunk():
    rows = []
    for site in range(10):
        rows.append(
            {
                "station_name": f"site-{site}",
                "road_group": "A630" if site < 5 else "A62",
                "period": "AM peak",
                "day_type": "school-term-weekday",
                "factor": 1.2,
                "road_class_group": "primary" if site < 2 else "trunk",
                "link_indicator": 1.0 if site == 0 else 0.0,
                "lanes_value": 2.0,
                "lanes_missing": 0.0,
                "intersection_spacing_m": 500.0,
                "intersection_density_400m": 1.0,
                "activity_density_400m_log": 2.0,
                "activity_density_4km_log": 3.0,
                "inbound": 0.0,
            }
        )
    result = avatar_factors.fit_peak_factor_models(
        pa.Table.from_pylist(rows),
        cv_folds=5,
        stopping_percentage_points=0.5,
    )
    merges = result["level_merges"]
    assert merges["road_class_group"]["primary"] == "trunk"
    assert merges["link_indicator"]["1.0"] == "0.0"


def test_peak_apply_ignores_legacy_report_signature(tmp_path):
    output = tmp_path / "factors.parquet"
    period = tmp_path / "period.parquet"
    report = tmp_path / "report.md"
    checkpoint = tmp_path / "apply.json"
    for path in (output, period, report):
        path.write_text("before", encoding="utf-8")
    signature = {"input": "unchanged"}
    checkpoint.write_text(
        json.dumps(
            {
                "signature": signature,
                "output": avatar_factors._file_signature(output),
                "period_outputs": [avatar_factors._file_signature(period)],
                "report": avatar_factors._file_signature(report),
            }
        ),
        encoding="utf-8",
    )
    report.write_text("edited report", encoding="utf-8")
    assert avatar_factors._peak_apply_checkpoint_matches(
        checkpoint, signature, output, [period]
    )
    period.write_text("changed period", encoding="utf-8")
    assert not avatar_factors._peak_apply_checkpoint_matches(
        checkpoint, signature, output, [period]
    )


def test_changed_logic_fingerprint_invalidates_checkpoint(tmp_path):
    output = tmp_path / "model.json"
    output.write_text("{}", encoding="utf-8")
    checkpoint = tmp_path / "model.checkpoint.json"
    old_signature = {"logic_sha256": "old"}
    checkpoint.write_text(
        json.dumps(
            {
                "signature": old_signature,
                "output": avatar_factors._file_signature(output),
            }
        ),
        encoding="utf-8",
    )
    assert not avatar_factors._checkpoint_signature_matches(
        checkpoint,
        {"logic_sha256": "new"},
        output,
    )


def test_fit_period_models_has_grouped_cv_and_transfer_tests():
    rows = []
    for site in range(10):
        for period in ("AM peak", "PM peak"):
            for day_type in ("school-term-weekday", "school-holiday-weekday"):
                road = "A630" if site < 5 else "A62"
                rows.append(
                    {
                        "station_name": f"site-{site}",
                        "road_group": road,
                        "period": period,
                        "day_type": day_type,
                        "factor": 1.0 + (0.2 if road == "A630" else 0.1),
                        "road_class_group": "motorway",
                        "link_indicator": 0.0,
                        "lanes_value": 3.0,
                        "lanes_missing": 0.0,
                        "intersection_spacing_m": 500.0,
                        "intersection_density_400m": 1.0,
                        "activity_density_400m_log": 2.0,
                        "activity_density_4km_log": 3.0,
                        "inbound": 0.0,
                    }
                )
    rows.append(
        {
            "station_name": "site-0",
            "road_group": "A630",
            "period": "AM peak",
            "day_type": "weekend-or-public-holiday",
            "factor": 1.1,
            "road_class_group": "motorway",
            "link_indicator": 0.0,
            "lanes_value": 3.0,
            "lanes_missing": 0.0,
            "intersection_spacing_m": 500.0,
            "intersection_density_400m": 1.0,
            "activity_density_400m_log": 2.0,
            "activity_density_4km_log": 3.0,
            "inbound": 0.0,
        }
    )
    table = pa.Table.from_pylist(rows)
    result = avatar_factors.fit_peak_factor_models(
        table,
        cv_folds=5,
        stopping_percentage_points=0.5,
    )
    assert result["cv_folds"] == 5
    assert "intercept_only" in result["baselines"]
    assert "road_group_mean" in result["baselines"]
    assert set(result["models"]) == {
        "AM peak|school-term-weekday",
        "AM peak|school-holiday-weekday",
        "PM peak|school-term-weekday",
        "PM peak|school-holiday-weekday",
    }
    assert all("weekend" not in key for key in result["models"])
    for model in result["models"].values():
        assert "coefficient_table" in model
        assert "out_of_fold_predictions" in model
        assert model["duan_smearing_factor"] > 0.0


def test_transfer_fit_selects_features_and_reports_intercept_baseline():
    rows = []
    for site in range(12):
        road = "A630 ring road" if site < 6 else "A62"
        rows.append(
            {
                "station_name": f"site-{site}",
                "road_group": road,
                "period": "AM peak",
                "day_type": "school-term-weekday",
                "factor": 1.2 if road == "A630 ring road" else 1.1,
                "road_class_group": "motorway",
                "link_indicator": 0.0,
                "lanes_value": 3.0,
                "lanes_missing": 0.0,
                "intersection_spacing_m": 500.0,
                "intersection_density_400m": 1.0,
                "activity_density_400m_log": 2.0,
                "activity_density_4km_log": 3.0,
                "inbound": 0.0,
            }
        )
    result = avatar_factors.transfer_peak_factor_tests(
        pa.Table.from_pylist(rows),
        cv_folds=3,
        stopping_percentage_points=0.5,
    )
    values = result["AM peak|school-term-weekday"]
    assert "A630_to_other" in values
    assert "other_to_A630" in values
    assert "selected_features" in values["A630_to_other"]
    assert "baseline_error_percent" in values["A630_to_other"]


def test_vehicle_mix_uses_hourly_truck_rows_only():
    con = duckdb.connect()
    measures = pa.table(
        {
            "count_point_id": [1, 1, 1, 1, 1, 1, 1],
            "measure_start_local": [
                datetime(2024, 5, 6, 8, 0),
                datetime(2024, 5, 6, 8, 6),
                datetime(2024, 5, 6, 8, 12),
                datetime(2024, 5, 6, 8, 18),
                datetime(2024, 5, 6, 8, 24),
                datetime(2024, 5, 6, 8, 30),
                datetime(2024, 5, 6, 8, 36),
            ],
            "flow_veh_h": [100, 100, 100, 100, 100, 100, 100],
            "flow_trucks_veh_h": [10, None, None, None, None, None, None],
            "flow_usable": [True] * 7,
        }
    )
    stations = pa.table(
        {"count_point_id": [1], "station_name": ["Test"], "op_road_name": ["A630"]}
    )
    matches = pa.table(
        {
            "count_point_id": [1],
            "match_status": ["directional"],
            "highway": ["motorway"],
        }
    )
    period_factors = pa.table(
        {
            "count_point_id": pa.array([1], type=pa.int64()),
            "factor": pa.array([1.0]),
        }
    )
    result = avatar_factors.compute_vehicle_mix(
        con,
        measures,
        stations=stations,
        matches=matches,
        period_factors=period_factors,
        peak_periods=(("07:00", "09:30"), ("16:30", "19:00")),
    )
    row = next(
        row
        for row in result["truck_share_by_hour_road_group"]
        if row["local_hour"] == 8
    )
    assert row["truck_share"] == pytest.approx(0.1)


def test_peak_report_summarizes_sensitivity_by_road_and_hour():
    sensitivity = pa.table(
        {
            "road_group": ["A630 ring road"] * 3,
            "local_hour": [8, 8, 8],
            "without_d_difference": [0.1, 0.3, 0.25],
        }
    )
    lines = avatar_factors.summarize_sensitivity(sensitivity)
    assert any(line.startswith("| A630 ring road | 08:00 |") for line in lines)
    assert any("0.250" in line for line in lines)
