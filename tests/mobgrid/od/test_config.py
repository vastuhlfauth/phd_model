from pathlib import Path

import pytest
from mobgrid.od.config import OdConfig, load_od_config


def test_pilot_config_has_requested_periods_counts_and_todo_cutoffs():
    config = load_od_config(Path("config/od.yaml"))

    assert config.od_scenario == "baseline"
    assert config.od_resolution_m == 1000
    assert config.intra_cell_mean_distance_m == 521.4
    assert config.od_states == [2021]
    assert config.od_car_periods == [
        "free_flow",
        "am_school_term_weekday",
        "interpeak_school_term_weekday",
        "pm_school_term_weekday",
    ]
    assert len(config.od_counted_types) == 14
    assert config.od_counted_types[0] == "jobs"
    assert config.od_counted_types[-1] == "population"
    assert config.od_validation_seed == 2021
    assert config.od_validation_sample_size == 50
    assert config.od_accessibility_minutes == [15, 30, 45]
    assert config.od_national_cell_estimate == 544000
    assert config.cutoff_s_by_mode == {"car": 7200, "bike": 3600}
    assert config.origin_batch_size == 16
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
        "cutoff_s_by_mode": {"car": 7200, "bike": 3600},
        "origin_batch_size": 16,
        "results_directory": "data/results/od",
        "cell_density_output_pattern": (
            "data/results/od/state={state}/cell_density_1km.parquet"
        ),
        "interim_directory": "data/interim/od",
        "report_path": "docs/data/step10_od_pilot.md",
        "log_directory": "logs",
    }

    raw["od_states"] = [2021, 2021]
    with pytest.raises(ValueError, match="unique"):
        OdConfig.model_validate(raw)
    raw["od_states"] = [2021]
    with pytest.raises(ValueError, match="unique"):
        OdConfig.model_validate(raw)
    raw["od_car_periods"] = ["free_flow"]
    raw["cutoff_s_by_mode"] = {"car": 7200}
    with pytest.raises(ValueError, match="car and bike"):
        OdConfig.model_validate(raw)
