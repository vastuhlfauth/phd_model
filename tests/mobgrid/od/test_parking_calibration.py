import json
import shutil
from pathlib import Path
from types import SimpleNamespace

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import yaml
from mobgrid.energy.rates import load_energy_config
from mobgrid.od.config import load_od_config
from mobgrid.od.parking_calibration import (
    CalibrationObservation,
    calibrate_parking,
    fit_parking,
    summarize_model_inputs,
    summarize_survey_inputs,
)


def test_stored_total_and_candidate_use_destination_parking(tmp_path):
    od_path = tmp_path / "od.parquet"
    origins_path = tmp_path / "origins.parquet"
    jobs_path = tmp_path / "jobs.parquet"
    density_path = tmp_path / "density.parquet"
    pq.write_table(
        pa.table({
            "origin_cell": [1, 1, 2, 1],
            "destination_cell": [10, 20, 10, 10],
            "distance_10m": pa.array([120, 120, 120, 300], type=pa.uint16()),
            "network_time_10s": pa.array([36, 36, 36, 69], type=pa.uint16()),
            "time_10s": pa.array([76, 56, 70, 109], type=pa.uint16()),
        }),
        od_path,
    )
    pq.write_table(
        pa.table({"cell_id": [1, 2], "individuals": [100, 50]}), origins_path
    )
    pq.write_table(pa.table({"cell_id": [10, 20], "jobs": [3, 1]}), jobs_path)
    pq.write_table(
        pa.table({
            "cell_id": [1, 2, 10, 20],
            "density_class": ["dense", "intermediate", "dense", "intermediate"],
        }),
        density_path,
    )
    energy = load_energy_config(Path("config") / "energy.yaml")
    energy.car.parking_search_min_by_density["dense"] = 5.0
    bands = load_od_config().survey_check.distance_bands_km[:2]
    with duckdb.connect() as connection:
        rows = summarize_model_inputs(
            connection, (od_path,), origins_path, jobs_path, density_path,
            bands, energy,
        )
    row = rows["1–2"]
    assert row.unweighted_mean_min == pytest.approx((76 + 56) / 12)
    assert row.weighted_mean_min == pytest.approx((76 * 3 + 56) / 24)
    assert row.unweighted_dense_share == pytest.approx(0.5)
    assert row.weighted_dense_share == pytest.approx(0.75)
    assert row.max_reconstruction_error_s <= 10
    assert rows["2–5"].unweighted_mean_min == pytest.approx(109 / 6)
    assert rows["2–5"].max_reconstruction_error_s <= 10
    observation = CalibrationObservation(
        period="am", band="1–2", survey_mean_min=8.0,
        unweighted_mean_min=row.unweighted_mean_min,
        weighted_mean_min=row.weighted_mean_min,
        unweighted_dense_share=row.unweighted_dense_share,
        weighted_dense_share=row.weighted_dense_share,
    )
    result = fit_parking([observation], candidates=[2, 5], baseline_min=5, floor_min=2)
    assert result.curve[0].unweighted == pytest.approx(
        (row.unweighted_mean_min - 1.5 - 8) ** 2
    )
    assert result.curve[0].weighted == pytest.approx(
        (row.weighted_mean_min - 2.25 - 8) ** 2
    )
    pq.write_table(
        pa.table({
            "origin_cell": [1], "destination_cell": [10],
            "distance_10m": [120], "network_time_10s": [36], "time_10s": [100],
        }),
        od_path,
    )
    with duckdb.connect() as connection, pytest.raises(
        ValueError, match="stored totals disagree"
    ):
        summarize_model_inputs(
            connection, (od_path,), origins_path, jobs_path, density_path,
            bands, energy,
        )


def test_survey_target_uses_only_weighted_dense_commune_class():
    with duckdb.connect() as connection:
        connection.register(
            "survey_check_rows",
            pa.table({
                "region_scope": ["france_excluding_idf"] * 3,
                "period": ["am"] * 3,
                "distance_band": ["1–2"] * 3,
                "commune_density_code": ["1", "1", "2"],
                "duration_min": [5.0, 9.0, 100.0],
                "weight": [3.0, 1.0, 100.0],
            }),
        )
        result = summarize_survey_inputs(connection, "1")
    assert result[("am", "1–2")] == pytest.approx(6.0)


def test_constrained_fit_uses_floor_when_optimum_is_below_it():
    observations = [
        CalibrationObservation(
            period="am", band="1–2", survey_mean_min=5.0,
            unweighted_mean_min=10.0, weighted_mean_min=10.0,
            unweighted_dense_share=1.0, weighted_dense_share=1.0,
        )
    ]
    result = fit_parking(
        observations, candidates=[0, 0.25, 1, 2, 3, 5],
        baseline_min=5, floor_min=2,
    )
    assert result.unweighted_unconstrained == 0
    assert result.weighted_unconstrained == 0
    assert result.unweighted_constrained == 2
    assert result.weighted_constrained == 2


def test_synthetic_calibration_writes_report_and_resumes(tmp_path, monkeypatch):
    import mobgrid.budget.emp2019 as emp
    import mobgrid.od.compute as compute
    import mobgrid.od.parking_calibration as calibration

    config_directory = tmp_path / "config"
    config_directory.mkdir()
    for name in ("energy.yaml", "od.yaml"):
        shutil.copyfile(Path("config") / name, config_directory / name)
    energy_path = config_directory / "energy.yaml"
    energy_config = yaml.safe_load(energy_path.read_text(encoding="utf-8"))
    energy_config["car"]["parking_search_min_by_density"]["dense"] = 5.0
    energy_path.write_text(yaml.safe_dump(energy_config), encoding="utf-8")
    origins_path = tmp_path / "origins.parquet"
    jobs_path = tmp_path / "jobs.parquet"
    density_path = tmp_path / "density.parquet"
    pq.write_table(pa.table({"cell_id": [1], "individuals": [100]}), origins_path)
    pq.write_table(pa.table({"cell_id": [10, 20], "jobs": [3, 1]}), jobs_path)
    pq.write_table(pa.table({
        "cell_id": [1, 10, 20],
        "density_class": ["dense", "dense", "intermediate"],
    }), density_path)
    for period in (
        "am_school_term_weekday", "interpeak_school_term_weekday",
        "pm_school_term_weekday",
    ):
        output = (
            tmp_path / "data" / "results" / "od" / "state=2021" / "area=pilot"
            / "scenario=baseline" / "mode=car" / f"period={period}"
            / "tile=synthetic" / "od.parquet"
        )
        output.parent.mkdir(parents=True)
        pq.write_table(pa.table({
            "origin_cell": [1, 1],
            "destination_cell": [10, 20],
            "distance_10m": [150, 300],
            "network_time_10s": [36, 60],
            "time_10s": [76, 80],
        }), output)
    report = tmp_path / "docs" / "data" / "step10_car_survey_check.md"
    report.parent.mkdir(parents=True)
    report.write_text("# Survey\n\n## 1. Baseline\n", encoding="utf-8")
    survey = pa.table({
        "PAYS_ORI": ["FRANCE"] * 6,
        "REG_ORI": ["Nouvelle-Aquitaine"] * 6,
        "MDATE_jour": ["lundi"] * 6,
        "mtp": [3.1] * 6,
        "DUREE": [8.0, 12.0] * 3,
        "MDISTTOT_fin": [1.5, 3.0] * 3,
        "MORIHDEP": ["08:00:00"] * 2 + ["10:00:00"] * 2 + ["17:00:00"] * 2,
        "POND_JOUR": [1.0] * 6,
        "DENSITECOM_ORI": [1] * 6,
    })
    monkeypatch.setattr(emp, "extract_tables", lambda *_: {})
    monkeypatch.setattr(
        emp, "register_views", lambda connection, _: connection.register(
            "survey_all_trips", survey
        )
    )
    monkeypatch.setattr(
        compute, "resolve_run_paths", lambda *_: SimpleNamespace(
            origins=origins_path, jobs=jobs_path, cell_density=density_path
        )
    )
    result_path = calibrate_parking(2021, "pilot", root=tmp_path)
    result = json.loads(result_path.read_text(encoding="utf-8"))
    assert len(result["observations"]) == 6
    assert result["fit"]["weighted_constrained"] >= 2
    report_text = report.read_text(encoding="utf-8")
    assert "Dense parking objective curve" in report_text
    assert "not a calibration" in report_text
    assert "simulated chosen trips" in report_text
    assert "upper bound" not in report_text
    assert (
        tmp_path / "docs" / "data" / "step10_car_parking_calibration.png"
    ).is_file()
    summary = next((tmp_path / "logs").glob("*_summary.md"))
    assert "Weighted optimum:" in summary.read_text(encoding="utf-8")
    assert "Fitted gap" in summary.read_text(encoding="utf-8")

    def fail_if_rescanned(*_args):
        raise AssertionError("completed period was rescanned")

    monkeypatch.setattr(calibration, "summarize_model_inputs", fail_if_rescanned)
    calibrate_parking(2021, "pilot", root=tmp_path)
    assert report.read_text(encoding="utf-8").count("## S10d.") == 1

