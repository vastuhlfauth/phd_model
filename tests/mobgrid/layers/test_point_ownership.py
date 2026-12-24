from pathlib import Path

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from mobgrid.layers import gridgraph


def _national(root: Path, department: str = "01") -> None:
    for year in (2021, 2023):
        base = root / str(year)
        base.mkdir(parents=True)
        pq.write_table(
            pa.table({
                "res": [200, 200], "cell_id": [0, 1],
                "department": ["01", department],
                "flags": [1, 2], "scenario": ["baseline", "baseline"],
            }),
            base / "destinations.parquet",
        )
        pq.write_table(
            pa.table({
                "cell_id": [0, 1], "department": ["01", department],
                "ind": [3.0, 5.0],
            }),
            base / "origins_200m.parquet",
        )
        pq.write_table(
            pa.table({
                "cell_id": [0], "department": ["01"], "jobs": [2.0],
            }),
            base / "jobs_200m.parquet",
        )


def _cells(connection: duckdb.DuckDBPyConnection) -> None:
    connection.execute("LOAD spatial")
    connection.execute("""
        CREATE TEMP TABLE department_boundary AS
        SELECT ST_GeomFromText(
            'POLYGON ((0 0,200 0,200 200,0 200,0 0))'
        ) geom
    """)
    connection.execute("""
        CREATE TEMP TABLE _point_cells_200 AS
        SELECT 0::BIGINT cell_id, true residents, true jobs_ge1,
               false jobs_lt1_only, false services, false nature,
               2021::INTEGER source_year, 0.0::DOUBLE lower_x,
               0.0::DOUBLE lower_y
    """)


def test_assembled_owner_adds_outside_cell_and_preserves_inside(tmp_path):
    _national(tmp_path)
    with duckdb.connect() as connection:
        _cells(connection)
        original = connection.execute("SELECT * FROM _point_cells_200").fetchone()
        gridgraph._apply_national_point_ownership(
            connection, tmp_path, (2021, 2023), 200, "01", "baseline",
            jobs_mask=1, service_mask=2, nature_mask=4,
        )
        rows = connection.execute(
            "SELECT * FROM _point_cells_200 ORDER BY cell_id"
        ).fetchall()
        assert rows[0] == original
        assert rows[1][0:6] == (1, True, False, False, True, False)


def test_assembled_owner_rejects_conflicting_state_assignments(tmp_path):
    _national(tmp_path)
    destination = tmp_path / "2023" / "destinations.parquet"
    pq.write_table(
        pa.table({
            "res": [200], "cell_id": [1], "department": ["02"],
            "flags": [2], "scenario": ["baseline"],
        }),
        destination,
    )
    with duckdb.connect() as connection:
        _cells(connection)
        with pytest.raises(ValueError, match="conflicting"):
            gridgraph._apply_national_point_ownership(
                connection, tmp_path, (2021, 2023), 200, "01", "baseline",
                jobs_mask=1, service_mask=2, nature_mask=4,
            )


def test_unaffected_area_keeps_its_inside_cells_only(tmp_path):
    _national(tmp_path, department="02")
    with duckdb.connect() as connection:
        _cells(connection)
        original = connection.execute("SELECT * FROM _point_cells_200").fetchall()
        connection.execute("""
            INSERT INTO _point_cells_200
            VALUES (1, TRUE, FALSE, FALSE, TRUE, FALSE, 2021, 200, 0)
        """)
        gridgraph._apply_national_point_ownership(
            connection, tmp_path, (2021, 2023), 200, "01", "baseline",
            jobs_mask=1, service_mask=2, nature_mask=4,
        )
        assert connection.execute(
            "SELECT * FROM _point_cells_200"
        ).fetchall() == original
