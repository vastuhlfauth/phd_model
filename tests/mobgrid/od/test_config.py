from pathlib import Path

import pytest
from mobgrid.od.config import OdConfig, load_od_config


def test_pilot_config_has_requested_periods_counts_and_todo_cutoffs():
    config = load_od_config(Path("config/od.yaml"))

    assert config.od_scenario == "baseline"
    assert config.od_resolution_m == 1000
    assert config.intra_cell_mean_distance_m == 521.4
    assert config.od_states == [2021, 2023]
    assert config.od_car_periods == [
        "free_flow",
        "am_school_term_weekday",
        "interpeak_school_term_weekday",
        "pm_school_term_weekday",
    ]
    assert config.survey_check.max_car_speed_kmh == 130
    assert config.survey_check.emp_csv_directory == Path(
        "data/interim/emp2019/csv"
    )
    assert config.survey_check.departure_period_bounds_minutes == {
        "am": (420, 570),
        "interpeak": (570, 990),
        "pm": (990, 1140),
    }
    bands = config.survey_check.distance_bands_km
    assert [(band.lower_km, band.upper_km) for band in bands] == [
        (1, 2),
        (2, 5),
        (5, 10),
        (10, 20),
        (20, 40),
        (40, 80),
    ]
    assert len(config.od_counted_types) == 14
    assert config.od_counted_types[0] == "jobs"
    assert config.od_counted_types[-1] == "population"
    assert config.od_validation_seed == 2021
    assert config.od_validation_sample_size == 50
    assert config.od_accessibility_minutes == [15, 30, 45]
    assert config.od_national_cell_estimate == 544000
    assert config.cutoff_s_by_mode == {"car": 7200, "bike": 3600, "walk": 2700}
    assert config.walk_resolution_m == 200
    assert config.cell_density_output_pattern.endswith(
        "state={state}/cell_density_1km.parquet"
    )


def test_od_config_rejects_duplicate_or_missing_mode_values():
    raw = {
        "od_scenario": "baseline",
        "od_resolution_m": 1000,
        "intra_cell_mean_distance_m": 521.4,
        "od_states": [2021],
        "od_car_periods": ["free_flow", "free_flow"],
        "od_counted_types": ["jobs"],
        "od_validation_seed": 2021,
        "od_validation_sample_size": 50,
        "od_accessibility_minutes": [15, 30, 45],
        "od_national_cell_estimate": 544000,
        "cutoff_s_by_mode": {"car": 7200, "bike": 3600, "walk": 2700},
        "walk_resolution_m": 200,
        "walk_intra_cell_mean_distance_m": 104.3,
        "walk_report_path": "docs/data/step10_walk_pilot.md",
        "walk_national_origin_estimate": 2300000,
        "origin_batch_size": 16,
        "results_directory": "data/results/od",
        "cell_density_output_pattern": (
            "data/results/od/state={state}/cell_density_1km.parquet"
        ),
        "interim_directory": "data/interim/od",
        "report_path": "docs/data/step10_od_pilot.md",
        "log_directory": "logs",
        "survey_check": load_od_config(Path("config/od.yaml"))
        .survey_check.model_dump(mode="json"),
    }

    raw["od_states"] = [2021, 2021]
    with pytest.raises(ValueError, match="unique"):
        OdConfig.model_validate(raw)
    raw["od_states"] = [2021]
    with pytest.raises(ValueError, match="unique"):
        OdConfig.model_validate(raw)
    raw["od_car_periods"] = ["free_flow"]
    raw["cutoff_s_by_mode"] = {"car": 7200}
    with pytest.raises(ValueError, match="car, bike and walk"):
        OdConfig.model_validate(raw)


def test_survey_check_config_rejects_gaps_between_bands():
    raw = load_od_config(Path("config/od.yaml")).model_dump(mode="json")
    raw["survey_check"]["distance_bands_km"][1]["lower_km"] = 2.5

    with pytest.raises(ValueError, match="contiguous"):
        OdConfig.model_validate(raw)


def test_survey_check_rejects_interpretation_breaks_inside_bands():
    raw = load_od_config(Path("config/od.yaml")).model_dump(mode="json")
    raw["survey_check"]["interpretation_breaks_km"] = [12, 40]

    with pytest.raises(ValueError, match="align with distance bands"):
        OdConfig.model_validate(raw)
