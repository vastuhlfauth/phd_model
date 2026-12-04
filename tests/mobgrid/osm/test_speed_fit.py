from pathlib import Path

import numpy as np
from mobgrid.osm.config import load_network_config
from mobgrid.osm.speed_fit import _forward_select

ROOT = Path(__file__).parents[3]


def test_fitted_numeric_terms_store_training_ranges():
    count = 25
    intersection_density = np.linspace(2.0, 8.0, count)
    limits = np.full(count, 80.0)
    data = {
        "observed_kmh": limits * np.exp(0.01 * intersection_density),
        "recorded_limit_kmh": limits,
        "model_limit_kmh": limits,
        "measurement_count": np.ones(count),
        "tile_id": np.repeat(np.arange(5), 5),
        "speed_limit_class": np.full(count, "80-90", dtype=object),
        "model_speed_limit_class": np.full(count, "80-90", dtype=object),
        "road_class": np.full(count, "primary", dtype=object),
        "context": np.full(count, "rural", dtype=object),
        "lanes_value": np.ones(count),
        "lanes_missing": np.zeros(count),
        "link_indicator": np.zeros(count),
        "one_way": np.zeros(count),
        "dual_carriageway": np.zeros(count),
        "intersection_spacing_log": np.zeros(count),
        "intersection_density_400m": intersection_density,
        "activity_density_400m_log": np.zeros(count),
        "activity_density_4km_log": np.zeros(count),
        "curvature": np.zeros(count),
        "mean_grade": np.zeros(count),
    }
    config = load_network_config(ROOT / "config" / "network.yaml")

    model = _forward_select(data, config.radar_speeds.fit)

    assert model["selected_features"] == ["intersection_density_400m"]
    term = model["coefficients"][0]
    assert term["training_min"] == 2.0
    assert term["training_max"] == 8.0
