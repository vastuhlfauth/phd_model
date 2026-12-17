from pathlib import Path

import duckdb
import numpy as np
import pyarrow as pa
import pytest
from mobgrid.osm import speed_fit
from mobgrid.osm.config import load_network_config
from mobgrid.osm.speed_fit import _fit_all_groups, _forward_select

ROOT = Path(__file__).parents[3]


def test_cv_clips_heldout_values_to_each_training_fold() -> None:
    data = {"curvature": np.array([0.0, 1.0, 100.0])}
    response = np.array([0.0, 1.0, 100.0])
    weights = np.ones(3)
    _, predicted = speed_fit._predict_cv(
        ("curvature",), data, response, np.ones(3), np.ones(3), weights,
        np.array([0, 1, 2]),
    )
    assert predicted[0] == pytest.approx(np.exp(1.0))
    assert predicted[2] == pytest.approx(np.exp(1.0))


def test_numeric_cv_imputes_before_clipping_to_training_range() -> None:
    data = {"curvature": np.array([1.0, 3.0, np.nan, -10.0, 20.0])}
    train, predict, _ = speed_fit._numeric_columns(
        "curvature", data, np.array([0, 1]), np.array([2, 3, 4]),
        np.ones(5),
    )
    np.testing.assert_allclose(train[:, 0], [-1, 1])
    np.testing.assert_allclose(predict[:, 0], [0, -1, 1])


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


def test_regimes_use_recorded_limits_and_small_models_do_not_borrow():
    limits = np.array([50.0] * 199 + [60.0] + [70.0] * 200 + [80.0] * 199)
    count = len(limits)
    table = pa.table(
        {
            "group_name": ["B"] * 400 + ["A"] * 199,
            "observed_kmh": limits * np.array([0.9] * 200 + [0.8] * 200 + [0.9] * 199),
            "model_limit_kmh": np.full(count, 80.0),
            "recorded_limit_kmh": limits,
            "recorded_limit_share": np.ones(count),
            "measurement_count": np.ones(count),
            "tile_id": np.arange(count) % 5,
            "speed_limit_class": ["other"] * count,
            "model_speed_limit_class": ["80-90"] * count,
            "road_class": ["primary"] * 400 + ["trunk"] * 199,
            "context": ["urban"] * 200 + ["rural"] * 399,
            "lanes_value": np.ones(count),
            "lanes_missing": np.zeros(count),
            "link_indicator": np.zeros(count),
            "one_way": np.zeros(count),
            "dual_carriageway": np.zeros(count),
            "intersection_spacing_m": np.ones(count),
            "intersection_density_400m": np.zeros(count),
            "activity_density_400m_log": np.zeros(count),
            "activity_density_4km_log": np.zeros(count),
            "curvature": np.zeros(count),
            "mean_grade": np.zeros(count),
        }
    )
    fit = load_network_config(ROOT / "config" / "network.yaml").radar_speeds.fit
    result = _fit_all_groups(table, fit)

    assert result["groups"]["B50"]["segments"] == 200
    assert result["groups"]["B50"]["status"] == "fitted"
    assert result["groups"]["B70+"]["segments"] == 200
    assert result["groups"]["B70+"]["status"] == "fitted"
    assert result["groups"]["A"]["status"] == "factor_one"
    assert result["groups"]["A"]["segments"] == 199
    row = next(
        row for row in result["group_b_comparison"]
        if row["basis"] == "model" and row["regime"] == "B70+"
        and row["dimension"] == "context" and row["value"] == "urban"
    )
    assert row["segments"] == 200
    # Prediction uses the 70+ model even though the recorded limits were lower.
    np.testing.assert_allclose(row["regime_error_percent"], 100 * (64 - 45) / 45)


def test_fit_reuses_unchanged_feature_checkpoint(tmp_path, monkeypatch):
    network = load_network_config(ROOT / "config" / "network.yaml")
    inputs = [
        tmp_path / name
        for name in ("edges", "nodes", "costs", "origins", "jobs", "match")
    ]
    for path in inputs:
        path.write_text("input", encoding="utf-8")
    calls = []

    def build(*args):
        calls.append(True)
        return pa.table({"segment": [0]})

    monkeypatch.setattr(speed_fit, "_build_fit_features", build)
    monkeypatch.setattr(speed_fit, "_fit_all_groups", lambda *args: {"groups": {}})
    kwargs = dict(
        edges_path=inputs[0], nodes_path=inputs[1], costs_path=inputs[2],
        origins_path=inputs[3], jobs_path=inputs[4], matched_paths=[inputs[5]],
        segments=pa.table({"segment": [0]}), network=network,
        output_directory=tmp_path / "output",
    )
    con = duckdb.connect()
    try:
        speed_fit.run_fit(con, **kwargs)
        speed_fit.run_fit(con, **kwargs)
    finally:
        con.close()
    assert len(calls) == 1
