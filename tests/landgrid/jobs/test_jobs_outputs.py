import json
from pathlib import Path
from types import SimpleNamespace

import duckdb
import pytest
from landgrid.jobs import outputs
from landgrid.jobs.controls import _file_signatures, load_jobs_config
from landgrid.jobs.outputs import (
    _build_benchmark_forecasts,
    _render_validation_report,
    aggregate_jobs,
)


@pytest.mark.parametrize("with_national_controls", [False, True])
def test_outputs_reuse_legacy_checkpoint_after_report_change(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, with_national_controls: bool
) -> None:
    root = tmp_path / "area"
    config = load_jobs_config()
    public = outputs._public_config(Path.cwd(), config)
    farm = outputs._allocation_config(Path.cwd())
    origins = SimpleNamespace(
        report=SimpleNamespace(
            output_directory=config.report.output_directory,
            ff_cell_communes_pattern="residences_{vintage}.parquet",
            metadata_pattern="metadata_{vintage}.json",
        ),
        downscale=SimpleNamespace(
            output_pattern="origins_{year}.parquet", cell_resolution_m=200
        ),
        validation=SimpleNamespace(eurostat_resolution_m=1000),
    )
    directory = root / config.report.output_directory
    directory.mkdir(parents=True)
    year = 2021
    products = [
        directory / pattern.format(year=year)
        for pattern in (
            config.market.output_pattern, public.output_pattern, farm.output_pattern,
            config.market.checkpoint_pattern, public.checkpoint_pattern,
            farm.checkpoint_pattern, config.report.commune_pattern,
            config.report.epci_pattern, config.premises.all_output_pattern,
            origins.downscale.output_pattern,
        )
    ]
    products += [
        directory / origins.report.ff_cell_communes_pattern.format(vintage=2022),
        directory / origins.report.metadata_pattern.format(vintage=2022),
        root / "passage.zip",
        root / "contours.geojson",
    ]
    for path in products:
        path.write_text("synthetic", encoding="utf-8")
    choice = directory / config.market.choice_file
    choice.write_text(
        json.dumps({"chosen_methods": dict.fromkeys(config.job_groups, "synthetic")}),
        encoding="utf-8",
    )
    inputs = products[:3] + products[3:6] + products[6:8] + [choice] + products[8:]
    national_controls = None
    if with_national_controls:
        national_controls = tmp_path / "national"
        national_controls.mkdir()
        for pattern in (
            config.report.commune_pattern, config.report.epci_pattern,
            config.report.allocation_targets_pattern,
        ):
            path = national_controls / pattern.format(year=year)
            path.write_text("synthetic", encoding="utf-8")
            inputs.append(path)
    output_200m = directory / config.outputs.output_200m_pattern.format(year=year)
    output_1km = directory / config.outputs.output_1km_pattern.format(year=year)
    report = directory / config.outputs.validation_pattern.format(year=year)
    checkpoint = directory / config.outputs.checkpoint_pattern.format(year=year)
    for path in (output_200m, output_1km, report):
        path.write_text("synthetic", encoding="utf-8")
    signature = {
        "version": 2,
        "inputs": _file_signatures(inputs, root),
        "configuration": {
            "groups": config.job_groups,
            "na5": config.na5,
            "size_classes": [
                item.model_dump(mode="json") for item in config.noise_size_classes_jobs
            ],
            "outputs": config.outputs.model_dump(mode="json"),
            "tolerance": config.report.conservation_relative_tolerance,
            "small_count_threshold": config.report.small_count_threshold,
            "resolutions": [200, 1000],
        },
    }
    checkpoint.write_text(json.dumps({
        "signature": signature,
        "outputs": _file_signatures([output_200m, output_1km, report], root),
    }), encoding="utf-8")
    report.write_text("changed report", encoding="utf-8")
    monkeypatch.setattr(outputs, "load_jobs_config", lambda _: config)
    monkeypatch.setattr(outputs, "load_origins_config", lambda _: origins)
    monkeypatch.setattr(outputs, "_public_config", lambda *_: public)
    monkeypatch.setattr(outputs, "_allocation_config", lambda _: farm)
    monkeypatch.setattr(outputs, "_check_allocation_checkpoint", lambda *_: None)
    monkeypatch.setattr(outputs, "load_manifest", lambda _: [])
    monkeypatch.setattr(outputs, "_source_path", lambda _, source: Path(
        "passage.zip"
        if source == config.geography.passage_source else "contours.geojson"
    ))
    monkeypatch.setattr(
        outputs, "open_restricted_connection",
        lambda *_: pytest.fail("the data checkpoint should be reused"),
    )
    assert outputs.build_jobs_outputs(
        year, root, national_controls=national_controls
    ) == report
    saved = json.loads(checkpoint.read_text(encoding="utf-8"))["outputs"]
    output_1km.write_text("changed data", encoding="utf-8")
    assert not outputs._data_outputs_match(
        saved, [output_200m, output_1km], report, root
    )


def _connection() -> duckdb.DuckDBPyConnection:
    connection = duckdb.connect()
    connection.execute("""
        CREATE TABLE parts(
            cell_id BIGINT, commune VARCHAR, epci VARCHAR, sector VARCHAR,
            jobs DOUBLE
        );
        INSERT INTO parts VALUES
            (100001, 'c1', 'a', 'AZ', 12.5), (100001, 'c1', 'a', 'BE', 30),
            (100002, 'c2', 'a', 'AZ', 7.5), (600001, 'c3', 'b', 'BE', 50);
        CREATE TABLE controls(epci VARCHAR, sector VARCHAR, jobs DOUBLE);
        INSERT INTO controls VALUES
            ('a', 'AZ', 20), ('a', 'BE', 30),
            ('b', 'AZ', 0), ('b', 'BE', 50)
    """)
    return connection


def test_group_and_nested_cell_sums() -> None:
    con = _connection()
    aggregate_jobs(con, ["AZ", "BE"], 200, 1000, 1e-9)
    assert con.sql(
        "SELECT cell_id, jobs, jobs_az, jobs_be FROM jobs_200m ORDER BY cell_id"
    ).fetchall() == [
        (100001, 42.5, 12.5, 30),
        (100002, 7.5, 7.5, 0),
        (600001, 50, 0, 50),
    ]
    assert con.sql(
        "SELECT cell_id, jobs, jobs_az, jobs_be FROM jobs_1km ORDER BY cell_id"
    ).fetchall() == [(0, 50, 20, 30), (100000, 50, 0, 50)]


def test_aggregate_jobs_conserves_core_commune_targets_with_partial_epci() -> None:
    con = _connection()
    con.execute("DELETE FROM parts WHERE commune <> 'c1'")
    con.execute("""
        CREATE TABLE local_allocation_targets(
            commune VARCHAR, epci VARCHAR, sector VARCHAR, method VARCHAR,
            jobs DOUBLE
        )
    """)
    con.execute("""
        INSERT INTO local_allocation_targets VALUES
        ('c1', 'a', 'AZ', 'market', 12.5),
        ('c1', 'a', 'BE', 'market', 30)
    """)

    aggregate_jobs(
        con, ["AZ", "BE"], 200, 1000, 1e-9,
        target_relation="local_allocation_targets",
    )

    assert con.sql("SELECT jobs FROM jobs_200m").fetchall() == [(42.5,)]

    bad = _connection()
    bad.execute("DELETE FROM parts WHERE commune <> 'c1'")
    bad.execute("""
        CREATE TABLE local_allocation_targets(
            commune VARCHAR, epci VARCHAR, sector VARCHAR, method VARCHAR,
            jobs DOUBLE
        )
    """)
    bad.execute("""
        INSERT INTO local_allocation_targets VALUES
        ('c1', 'a', 'AZ', 'market', 13),
        ('c1', 'a', 'BE', 'market', 30)
    """)
    with pytest.raises(ValueError, match="commune targets"):
        aggregate_jobs(bad, ["AZ", "BE"], 200, 1000, 1e-9,
                       target_relation="local_allocation_targets")


def test_premises_use_control_units_before_membership_check() -> None:
    con = duckdb.connect()
    con.execute("""
        CREATE TABLE premises_input AS
        SELECT 1 AS cell_id, '60694' AS commune, 3.0 AS weight;
        CREATE TABLE passage AS SELECT '60694' AS native, '60054' AS commune;
        CREATE TABLE members AS SELECT '60054' AS commune, 'E' AS epci
    """)
    outputs._stage_premises_for_controls(con)
    assert con.sql("SELECT commune, weight FROM premises_mapped").fetchall() == [
        ("60054", 3.0)
    ]
    con.execute("INSERT INTO premises_input VALUES (2, 'unknown', 1.0)")
    with pytest.raises(ValueError, match="outside controls"):
        outputs._stage_premises_for_controls(con)


def test_rejects_bad_input_or_control_totals() -> None:
    con = _connection()
    con.execute("UPDATE controls SET jobs = 21 WHERE sector = 'AZ'")
    with pytest.raises(ValueError, match="control"):
        aggregate_jobs(con, ["AZ", "BE"], 200, 1000, 1e-9)

    con = _connection()
    con.execute("INSERT INTO parts VALUES (100001, 'c1', 'a', 'OTHER', 1)")
    with pytest.raises(ValueError, match="sector"):
        aggregate_jobs(con, ["AZ", "BE"], 200, 1000, 1e-9)


def test_rejects_epci_shortfall_even_when_group_total_is_conserved() -> None:
    con = _connection()
    con.execute(
        "UPDATE parts SET jobs = jobs - 1 "
        "WHERE epci = 'a' AND sector = 'AZ' AND cell_id = 100001"
    )
    con.execute(
        "INSERT INTO parts VALUES (600001, 'c3', 'b', 'AZ', 1)"
    )
    with pytest.raises(ValueError, match="EPCI"):
        aggregate_jobs(con, ["AZ", "BE"], 200, 1000, 1e-9)


def test_validation_report_includes_commune_metrics_benchmarks_and_choice() -> None:
    config = load_jobs_config()
    con = duckdb.connect()
    con.execute("""
        CREATE TABLE commune_controls(
            commune VARCHAR, classification VARCHAR, sector VARCHAR, jobs DOUBLE
        );
        CREATE TABLE parts(
            cell_id BIGINT, commune VARCHAR, epci VARCHAR, sector VARCHAR,
            jobs DOUBLE
        );
        CREATE TABLE benchmark_forecasts(
            method VARCHAR, epci VARCHAR, commune VARCHAR, jobs DOUBLE
        )
    """)
    group_rows = []
    allocated_rows = []
    benchmark_rows = []
    for commune, epci, jobs in (("c1", "e1", 1.0), ("c2", "e2", 2.0)):
        for group in config.job_groups:
            group_rows.append((commune, "group", group, jobs))
            allocated_rows.append((100001, commune, epci, group, jobs))
        for na5, groups in config.na5.items():
            group_rows.append(
                (commune, "NA5", f"NA5:{na5}", jobs * len(groups))
            )
        total_jobs = jobs * len(config.job_groups)
        benchmark_rows.extend(
            [
                ("all premises benchmark", epci, commune, total_jobs + 1),
                ("individuals benchmark", epci, commune, total_jobs - 0.25),
            ]
        )
    con.executemany("INSERT INTO commune_controls VALUES (?, ?, ?, ?)", group_rows)
    con.executemany("INSERT INTO parts VALUES (?, ?, ?, ?, ?)", allocated_rows)
    con.executemany(
        "INSERT INTO benchmark_forecasts VALUES (?, ?, ?, ?)", benchmark_rows
    )
    choice = {
        "chosen_methods": {
            group: "selected" for group in config.job_groups
        },
        "mean_dissimilarity": {
            group: {"selected": 0.1, "runner-up": 0.3}
            for group in config.job_groups
        },
        "margin_to_next": {group: 0.2 for group in config.job_groups},
    }

    report = _render_validation_report(con, config, choice, 2021)

    assert "| NA5:GU | overall | selected keys |" in report
    assert "| all jobs | overall | all premises benchmark |" in report
    assert "| all jobs | overall | individuals benchmark |" in report
    assert "| AZ | selected | 10.00% | runner-up | 30.00% | 20.00% |" in report


def test_all_jobs_benchmarks_conserve_epci_and_fallback_per_epci() -> None:
    con = duckdb.connect()
    con.execute("""
        CREATE TABLE controls(epci VARCHAR, sector VARCHAR, jobs DOUBLE);
        INSERT INTO controls VALUES ('e1', 'AZ', 100), ('e2', 'AZ', 100);
        CREATE TABLE premises_all(
            cell_id BIGINT, commune VARCHAR, epci VARCHAR, weight DOUBLE
        );
        INSERT INTO premises_all VALUES
            (100001, 'c1', 'e1', 3), (100002, 'c2', 'e1', 1);
        CREATE TABLE population(
            cell_id BIGINT, commune VARCHAR, epci VARCHAR, individuals DOUBLE
        );
        INSERT INTO population VALUES
            (100001, 'c1', 'e1', 1), (100002, 'c2', 'e1', 3),
            (200001, 'c3', 'e2', 2), (200002, 'c4', 'e2', 2)
    """)

    _build_benchmark_forecasts(con, 1e-9)

    assert con.sql("""
        SELECT method, epci, commune, jobs FROM benchmark_forecasts
        ORDER BY method, epci, commune
    """).fetchall() == [
        ("all premises benchmark", "e1", "c1", 75.0),
        ("all premises benchmark", "e1", "c2", 25.0),
        ("all premises benchmark", "e2", "c3", 50.0),
        ("all premises benchmark", "e2", "c4", 50.0),
        ("individuals benchmark", "e1", "c1", 25.0),
        ("individuals benchmark", "e1", "c2", 75.0),
        ("individuals benchmark", "e2", "c3", 50.0),
        ("individuals benchmark", "e2", "c4", 50.0),
    ]
