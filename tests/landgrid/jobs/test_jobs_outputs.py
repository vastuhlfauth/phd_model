import duckdb
import pytest
from landgrid.jobs.controls import load_jobs_config
from landgrid.jobs.outputs import (
    _build_benchmark_forecasts,
    _render_validation_report,
    aggregate_jobs,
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
