from __future__ import annotations

from pathlib import Path

import duckdb
import pytest
from landgrid.nature.polygons import build_polygons, report_aggregates
from landgrid.osm.extract import assemble_features

_CLASS_TAGS = {
    "forest": [{"landuse": "forest"}, {"natural": "wood"}],
    "park": [{"leisure": "park"}],
    "sea_beach": [{"natural": "beach"}],
    "river": [{"water": "river"}],
}


def _connection() -> duckdb.DuckDBPyConnection:
    connection = duckdb.connect()
    connection.execute("LOAD spatial")
    connection.execute("""
        CREATE TEMP TABLE nature_features (
            osm_kind VARCHAR, osm_id BIGINT, tags MAP(VARCHAR, VARCHAR),
            geom GEOMETRY
        );
        CREATE TEMP TABLE pilot_halo AS
        SELECT ST_GeomFromText('POLYGON ((-100 -100, 1000 -100, 1000 1000,
            -100 1000, -100 -100))') AS geom;
        CREATE TEMP TABLE pilot_department AS
        SELECT ST_GeomFromText('POLYGON ((-50 -50, 500 -50, 500 500,
            -50 500, -50 -50))') AS geom
    """)
    return connection


@pytest.mark.parametrize("national_coast_intersects", [False, True])
def test_missing_local_coastline_requires_national_coast_check(
    national_coast_intersects: bool,
) -> None:
    connection = _connection()
    connection.execute("""
        INSERT INTO nature_features VALUES
        ('way', 1, map {'natural':'beach'},
         ST_MakeEnvelope(0, 0, 10, 10)),
        ('way', 2, map {'natural':'wood'},
         ST_MakeEnvelope(20, 20, 120, 120))
    """)
    kwargs = dict(
        class_tags=_CLASS_TAGS, park_min_area_m2=2500, forest_min_area_m2=5000,
        beach_distance_m=200, beach_audit_distance_m=2000,
        national_coast_intersects=national_coast_intersects,
    )
    if national_coast_intersects:
        with pytest.raises(ValueError, match="no coastline"):
            build_polygons(connection, **kwargs)
    else:
        build_polygons(connection, **kwargs)
        assert connection.sql(
            "SELECT class FROM nature_polygons ORDER BY class"
        ).fetchall() == [("forest",)]


def test_classes_dissolve_parks_and_beaches() -> None:
    connection = _connection()
    connection.execute("""
        INSERT INTO nature_features VALUES
        ('way', 1, map {'landuse':'forest'},
         ST_GeomFromText('POLYGON ((0 0, 100 0, 100 100, 0 100, 0 0))')),
        ('way', 2, map {'natural':'wood'},
         ST_GeomFromText('POLYGON ((100 0, 200 0, 200 100, 100 100, 100 0))')),
        ('way', 3, map {'leisure':'park'},
         ST_GeomFromText('POLYGON ((0 200, 50 200, 50 250, 0 250, 0 200))')),
        ('way', 4, map {'leisure':'park'},
         ST_GeomFromText('POLYGON ((0 300, 49 300, 49 350, 0 350, 0 300))')),
        ('relation', 5, map {'boundary':'protected_area','protect_class':'5'},
         ST_GeomFromText('POLYGON ((550 0, 650 0, 650 100, 550 100, 550 0))')),
        ('way', 6, map {'natural':'coastline'},
         ST_GeomFromText('LINESTRING (0 400, 1000 400)')),
        ('way', 7, map {'natural':'beach','name':'Near'},
         ST_GeomFromText('POLYGON ((0 410, 10 410, 10 420, 0 420, 0 410))')),
        ('way', 8, map {'natural':'beach','name':'Far'},
         ST_GeomFromText('POLYGON ((300 700, 310 700, 310 710, 300 710, 300 700))')),
        ('way', 9, map {'water':'river'},
         ST_GeomFromText('POLYGON ((700 0, 710 0, 710 50, 700 50, 700 0))')),
        ('way', 10, map {'natural':'water'},
         ST_GeomFromText('POLYGON ((300 0, 310 0, 310 50, 300 50, 300 0))')),
        ('way', 12, map {'natural':'beach','name':'Outside land'},
         ST_GeomFromText('POLYGON ((700 410, 710 410, 710 420, 700 420, 700 410))'))
    """)

    build_polygons(
        connection,
        class_tags=_CLASS_TAGS,
        park_min_area_m2=2500,
        forest_min_area_m2=5000,
        beach_distance_m=200,
        beach_audit_distance_m=2000,
    )

    rows = connection.execute(
        'SELECT class, area_m2 FROM nature_polygons ORDER BY class'
    ).fetchall()
    assert rows == [
        ("forest", 20000.0),
        ("park", 2500.0),
        ("river", 500.0),
        ("sea_beach", 100.0),
        ("sea_beach", 100.0),
    ]
    assert connection.execute(
        "SELECT list_sort(source_osm_ids) FROM nature_polygons WHERE class='forest'"
    ).fetchone()[0] == ["way/1", "way/2"]
    assert connection.execute(
        "SELECT name, retained FROM beach_audit ORDER BY osm_id"
    ).fetchall() == [
        ("Near", True),
        ("Far", False),
        ("Outside land", True),
    ]


def test_shared_assembly_keeps_multipolygon_holes(tmp_path: Path) -> None:
    connection = duckdb.connect()
    connection.execute("LOAD spatial")
    connection.execute("""
        CREATE TABLE candidates (
            kind VARCHAR, id BIGINT, tags MAP(VARCHAR, VARCHAR), refs BIGINT[],
            lat DOUBLE, lon DOUBLE, ref_types VARCHAR[], ref_roles VARCHAR[]
        );
        INSERT INTO candidates VALUES
        ('node',1,map(),NULL,44.0,-0.5,NULL,NULL),
        ('node',2,map(),NULL,44.0,-0.49,NULL,NULL),
        ('node',3,map(),NULL,44.01,-0.49,NULL,NULL),
        ('node',4,map(),NULL,44.01,-0.5,NULL,NULL),
        ('node',5,map(),NULL,44.002,-0.498,NULL,NULL),
        ('node',6,map(),NULL,44.002,-0.492,NULL,NULL),
        ('node',7,map(),NULL,44.008,-0.492,NULL,NULL),
        ('node',8,map(),NULL,44.008,-0.498,NULL,NULL),
        ('way',10,map(),[1,2,3,4,1],NULL,NULL,NULL,NULL),
        ('way',11,map(),[5,6,7,8,5],NULL,NULL,NULL,NULL),
        ('relation',20,map {'natural':'wood'},[10,11],NULL,NULL,
         ['way','way'],['outer','inner'])
    """)
    candidates = tmp_path / "candidates.parquet"
    connection.execute("COPY candidates TO ? (FORMAT PARQUET)", [str(candidates)])
    assemble_features(connection, candidates, "false", "false")
    assert connection.execute(
        "SELECT ST_NumInteriorRings(geom) FROM osm_assembled "
        "WHERE osm_kind='relation' AND osm_id=20"
    ).fetchone()[0] == 1
    assemble_features(connection, candidates, "false", "false", node_relations=True)
    assert connection.execute(
        "SELECT ST_NumInteriorRings(geom) FROM osm_assembled "
        "WHERE osm_kind='relation' AND osm_id=20"
    ).fetchone()[0] == 1


def test_nature_relation_nodes_self_crossing_rings(tmp_path: Path) -> None:
    connection = duckdb.connect()
    connection.execute("LOAD spatial")
    connection.execute("""
        CREATE TABLE candidates (
            kind VARCHAR, id BIGINT, tags MAP(VARCHAR, VARCHAR), refs BIGINT[],
            lat DOUBLE, lon DOUBLE, ref_types VARCHAR[], ref_roles VARCHAR[]
        );
        INSERT INTO candidates VALUES
        ('node',1,map(),NULL,44.0,-0.5,NULL,NULL),
        ('node',2,map(),NULL,44.01,-0.49,NULL,NULL),
        ('node',3,map(),NULL,44.01,-0.5,NULL,NULL),
        ('node',4,map(),NULL,44.0,-0.49,NULL,NULL),
        ('way',10,map(),[1,2,3,4,1],NULL,NULL,NULL,NULL),
        ('relation',20,map {'natural':'wood'},[10],NULL,NULL,['way'],['outer'])
    """)
    candidates = tmp_path / "candidates.parquet"
    connection.execute("COPY candidates TO ? (FORMAT PARQUET)", [str(candidates)])
    assemble_features(connection, candidates, "false", "false", node_relations=True)
    valid, empty, area = connection.execute(
        "SELECT ST_IsValid(geom), ST_IsEmpty(geom), ST_Area(geom) "
        "FROM osm_assembled WHERE osm_kind='relation' AND osm_id=20"
    ).fetchone()
    assert valid and not empty and area > 0


def test_beach_retention_includes_exactly_500_m() -> None:
    connection = _connection()
    connection.execute("""
        INSERT INTO nature_features VALUES
        ('way', 50, map {'natural':'coastline'},
         ST_GeomFromText('LINESTRING (0 0, 1000 0)')),
        ('way', 51, map {'natural':'beach'},
         ST_MakeEnvelope(0, 500, 10, 510)),
        ('way', 52, map {'natural':'beach'},
         ST_MakeEnvelope(100, 500.01, 110, 510))
    """)
    build_polygons(
        connection, class_tags=_CLASS_TAGS, park_min_area_m2=2500,
        forest_min_area_m2=5000, beach_distance_m=500, beach_audit_distance_m=2000,
    )
    assert connection.execute(
        "SELECT osm_id, retained FROM beach_audit ORDER BY osm_id"
    ).fetchall() == [(51, True), (52, False)]


def test_beach_bands_include_exclusions_and_named_distances() -> None:
    connection = _connection()
    connection.execute("""
        UPDATE pilot_halo SET geom = ST_GeomFromText(
            'POLYGON ((-100 -100, 1500 -100, 1500 4000,
                       -100 4000, -100 -100))'
        );
        UPDATE pilot_department SET geom = ST_GeomFromText(
            'POLYGON ((-50 -50, 1000 -50, 1000 3500,
                       -50 3500, -50 -50))'
        );
        INSERT INTO nature_features VALUES
        ('way', 30, map {'natural':'coastline'},
         ST_GeomFromText('LINESTRING (0 400, 1000 400)')),
        ('way', 31, map {'natural':'beach','name':'Near'},
         ST_GeomFromText('POLYGON ((0 420, 10 420, 10 430, 0 430, 0 420))')),
        ('way', 32, map {'natural':'beach','name':'Lake'},
         ST_GeomFromText('POLYGON ((100 700, 110 700, 110 710, 100 710, 100 700))')),
        ('way', 33, map {'natural':'beach','name':'Coast'},
         ST_MakeEnvelope(200, 1200, 210, 1210)),
        ('way', 34, map {'natural':'beach','name':'Distant'},
         ST_MakeEnvelope(300, 3000, 310, 3010))
    """)

    build_polygons(
        connection,
        class_tags=_CLASS_TAGS,
        park_min_area_m2=2500,
        forest_min_area_m2=5000,
        beach_distance_m=500,
        beach_audit_distance_m=2000,
    )
    data = report_aggregates(
        connection,
        year=2021,
        class_names=list(_CLASS_TAGS),
        beach_distance_bands_m=[100, 500, 2000],
        size_bands_ha=[0.25, 1, 5, 25],
        beach_distance_m=500,
        forest_min_area_m2=5000,
    )

    core = {
        row["band"]: row["beach_count"]
        for row in data["beach_bands"]
        if row["scope"] == "core"
    }
    assert core == {
        "0-100 m": 1,
        "100-500 m": 1,
        "500-2000 m": 1,
        "> 2000 m (excluded)": 1,
    }
    assert [
        row["beach_count"]
        for row in data["beach_bands"]
        if row["scope"] == "halo"
    ] == [1, 1, 1, 1]
    assert [
        (row["name"], row["distance_m"])
        for row in data["core_beaches_over_minimum_m"]
    ] == [("Coast", 800.0), ("Distant", 2600.0)]
