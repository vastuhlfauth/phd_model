import duckdb
import pytest
from landgrid.jobs.outputs import aggregate_jobs


def _connection() -> duckdb.DuckDBPyConnection:
    connection = duckdb.connect()
    connection.execute("""
        CREATE TABLE parts(cell_id BIGINT, sector VARCHAR, jobs DOUBLE);
        INSERT INTO parts VALUES
            (100001, 'AZ', 12.5), (100001, 'BE', 30),
            (100002, 'AZ', 7.5), (600001, 'BE', 50);
        CREATE TABLE controls(epci VARCHAR, sector VARCHAR, jobs DOUBLE);
        INSERT INTO controls VALUES
            ('a', 'AZ', 20), ('a', 'BE', 30), ('b', 'BE', 50)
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
    con.execute("INSERT INTO parts VALUES (100001, 'OTHER', 1)")
    with pytest.raises(ValueError, match="sector"):
        aggregate_jobs(con, ["AZ", "BE"], 200, 1000, 1e-9)
