from pathlib import Path

import duckdb
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from mobgrid.osm.config import load_network_config
from mobgrid.osm.national_speed_fit import (
    fit_national_features,
    render_report,
    write_activity_subset,
)

ROOT = Path(__file__).parents[3]


def test_activity_subset_uses_n1_cells_across_department_boundary(
    tmp_path: Path,
) -> None:
    origins = tmp_path / "origins_200m.parquet"
    jobs = tmp_path / "jobs_200m.parquet"
    pq.write_table(pa.table({
        "department": ["25", "39", "39"],
        "cell_id": [0, 1, 4], "ind": [1.0, 2.0, 3.0],
    }), origins)
    pq.write_table(pa.table({
        "department": ["39", "39"], "cell_id": [1, 4], "jobs": [5.0, 6.0],
    }), jobs)
    with duckdb.connect() as connection:
        output_origins, output_jobs = write_activity_subset(
            connection, origins, jobs, tmp_path / "subset",
            bounds=(100.0, 100.0, 100.0, 100.0), radius_m=200,
            cell_resolution_m=200,
        )
    assert pq.read_table(output_origins)["cell_id"].to_pylist() == [0, 1]
    assert pq.read_table(output_jobs)["cell_id"].to_pylist() == [1]


def test_activity_subset_rejects_duplicate_cells_before_writing(tmp_path: Path) -> None:
    origins = tmp_path / "origins_200m.parquet"
    jobs = tmp_path / "jobs_200m.parquet"
    pq.write_table(pa.table({"cell_id": [0], "ind": [1.0]}), origins)
    pq.write_table(pa.table({"cell_id": [0, 0], "jobs": [1.0, 2.0]}), jobs)
    with duckdb.connect() as connection:
        with pytest.raises(ValueError, match="duplicated"):
            write_activity_subset(
                connection, origins, jobs, tmp_path / "subset",
                bounds=(100.0, 100.0, 100.0, 100.0), radius_m=200,
                cell_resolution_m=200,
            )
    assert not list((tmp_path / "subset").glob("*.parquet"))


def _features(first: int, count: int, department: str) -> pa.Table:
    limit = np.full(count, 80.0)
    return pa.table({
        "segment": np.arange(first, first + count),
        "group_name": ["B"] * count,
        "observed_kmh": np.full(count, 72.0),
        "model_limit_kmh": limit,
        "recorded_limit_kmh": limit,
        "recorded_limit_share": np.ones(count),
        "measurement_count": np.ones(count),
        "tile_id": np.arange(count) % 5,
        "speed_limit_class": ["80-90"] * count,
        "model_speed_limit_class": ["80-90"] * count,
        "road_class": ["primary"] * count,
        "context": ["rural"] * count,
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
    })


def test_national_fit_pools_local_segment_ids_and_scores_gironde_oof() -> None:
    network = load_network_config(ROOT / "config" / "network.yaml")
    fit = network.radar_speeds.fit.model_copy(update={"min_training_segments": 5})
    result = fit_national_features({
        "33": _features(0, 10, "33"),
        "25": _features(0, 10, "25"),
    }, fit, comparison_department=network.radar_speeds.department)

    assert result["model"]["groups"]["B70+"]["segments"] == 20
    score = result["gironde_oof"]["B70+"]
    assert score["segments"] == 10
    assert score["recorded_error_percent"] == pytest.approx(0.0, abs=1e-10)
    assert score["model_error_percent"] == pytest.approx(0.0, abs=1e-10)


def test_national_fit_rejects_duplicate_area_segments() -> None:
    fit = load_network_config(ROOT / "config" / "network.yaml").radar_speeds.fit
    table = pa.concat_tables([_features(0, 1, "33"), _features(0, 1, "33")])
    with pytest.raises(ValueError, match="duplicate"):
        fit_national_features({"33": table}, fit, comparison_department="33")


def test_gironde_model_error_uses_applied_not_recorded_regime() -> None:
    network = load_network_config(ROOT / "config" / "network.yaml")
    fit = network.radar_speeds.fit.model_copy(update={"min_training_segments": 5})
    low = _features(0, 10, "33").set_column(
        4, "recorded_limit_kmh", pa.array(np.full(10, 50.0))
    ).set_column(2, "observed_kmh", pa.array(np.full(10, 45.0)))
    high = _features(10, 5, "33")
    result = fit_national_features(
        {"33": pa.concat_tables([low, high])}, fit, comparison_department="33"
    )
    assert result["gironde_oof"]["B50"]["segments"] == 10
    assert result["gironde_oof"]["B50"]["model_segments"] == 0
    assert result["gironde_oof"]["B70+"]["model_segments"] == 15
    assert result["gironde_oof"]["B70+"]["model_error_percent"] == pytest.approx(60.0)


def test_report_suppresses_small_counts_and_labels_pending_comparisons() -> None:
    network = load_network_config(ROOT / "config" / "network.yaml")
    result = fit_national_features(
        {"33": _features(0, 10, "33")}, network.radar_speeds.fit,
        comparison_department=network.radar_speeds.department,
    )
    report = render_report(result, None, threshold=50)
    assert "<50" in report
    assert "Gironde fit unavailable" in report
    assert "factor_one" in report
