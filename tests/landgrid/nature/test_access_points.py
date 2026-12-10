from __future__ import annotations

import duckdb
import pytest
from common.grid import cell_id, cell_origin_m
from landgrid.nature.access_points import build_cells


@pytest.fixture
def connection() -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()
    con.execute("LOAD spatial")
    con.execute("""
        CREATE TEMP TABLE pilot_halo AS
        SELECT ST_MakeEnvelope(0, 0, 2000, 2000) AS geom;
        CREATE TEMP TABLE nature_polygons (class VARCHAR, geom GEOMETRY);
    """)
    yield con
    con.close()


def _build(con: duckdb.DuckDBPyConnection) -> None:
    build_cells(
        con, year=2021, scenario="baseline", resolution_m=200,
        parent_resolution_m=1000, access_spacing_m=50, clip_tolerance_m=1,
    )


def test_square_and_length_ceiling(connection: duckdb.DuckDBPyConnection) -> None:
    connection.execute("""
        INSERT INTO nature_polygons VALUES
        ('park', ST_MakeEnvelope(250, 250, 450, 450))
    """)
    _build(connection)
    rows = connection.execute(
        "SELECT cell_id, access_points, boundary_m "
        "FROM nature_cells_200 ORDER BY cell_id"
    ).fetchall()
    assert rows == [
        (cell_id(250, 250, 200), 6, 300.0),
        (cell_id(250, 450, 200), 4, 200.0),
        (cell_id(450, 250, 200), 4, 200.0),
        (cell_id(450, 450, 200), 2, 100.0),
    ]


def test_corner_cut_and_hole(connection: duckdb.DuckDBPyConnection) -> None:
    connection.execute("""
        INSERT INTO nature_polygons VALUES
        ('forest', ST_GeomFromText('POLYGON ((210 210, 990 210, 990 990,
          210 990, 210 210), (590 590, 610 590, 610 610, 590 610, 590 590))')),
        ('park', ST_GeomFromText('POLYGON ((380 392, 416 400, 400 412, 380 392))'))
    """)
    _build(connection)
    points, length = connection.execute(
        "SELECT access_points, boundary_m FROM nature_cells_200 "
        "WHERE class='park' AND cell_id=?",
        [cell_id(400, 400, 200)],
    ).fetchone()
    assert points == 1
    assert length == pytest.approx(20)
    assert connection.execute(
        "SELECT boundary_m FROM nature_cells_200 WHERE class='forest' AND cell_id=?",
        [cell_id(600, 600, 200)],
    ).fetchone()[0] == pytest.approx(20)


def test_clip_edge_is_removed_and_parent_sums(
    connection: duckdb.DuckDBPyConnection,
) -> None:
    connection.execute("""
        INSERT INTO nature_polygons VALUES
        ('park', ST_MakeEnvelope(0, 300, 450, 650))
    """)
    _build(connection)
    assert connection.execute(
        "SELECT sum(boundary_m) FROM nature_cells_200"
    ).fetchone()[0] == pytest.approx(1248)
    child_sum = connection.execute(
        "SELECT sum(access_points), sum(boundary_m) FROM nature_cells_200"
    ).fetchone()
    parent_sum = connection.execute(
        "SELECT sum(access_points), sum(boundary_m) FROM nature_cells_1000"
    ).fetchone()
    assert parent_sum == pytest.approx(child_sum)


def test_clip_line_alone_has_no_destinations(
    connection: duckdb.DuckDBPyConnection,
) -> None:
    connection.execute("""
        INSERT INTO nature_polygons VALUES
        ('park', ST_MakeEnvelope(0, 0, 2000, 2000))
    """)
    _build(connection)
    assert connection.execute(
        "SELECT count(*) FROM nature_cells_200"
    ).fetchone()[0] == 0


def test_each_parent_sums_only_its_children(
    connection: duckdb.DuckDBPyConnection,
) -> None:
    connection.execute("""
        INSERT INTO nature_polygons VALUES
        ('park', ST_MakeEnvelope(850, 850, 1150, 1150))
    """)
    _build(connection)
    children = connection.execute(
        "SELECT cell_id, access_points, boundary_m FROM nature_cells_200"
    ).fetchall()
    parents = connection.execute(
        "SELECT cell_id, access_points, boundary_m FROM nature_cells_1000"
    ).fetchall()
    assert len(parents) == 4
    for parent, points, length in parents:
        subset = [
            row for row in children
            if cell_id(*cell_origin_m(row[0], 200), 1000) == parent
        ]
        assert points == sum(row[1] for row in subset)
        assert length == pytest.approx(sum(row[2] for row in subset))
