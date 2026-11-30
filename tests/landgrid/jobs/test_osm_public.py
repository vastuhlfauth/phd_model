from __future__ import annotations

from pathlib import Path

import duckdb
import pytest
from landgrid.jobs.osm_public import (
    AreaGeometry,
    _candidate_stage_query,
    _feature_tag_filter,
    _node_tag_filter,
    _write_features,
    build_pilot_area,
)


def _area(
    connection: duckdb.DuckDBPyConnection,
    polygon: str = (
        "POLYGON ((-0.51 43.99, -0.49 43.99, -0.49 44.01, "
        "-0.51 44.01, -0.51 43.99))"
    ),
) -> AreaGeometry:
    wkb = connection.execute(
        "SELECT ST_AsWKB(ST_Transform(ST_GeomFromText(?), "
        "'EPSG:4326', 'EPSG:3035', true))",
        [polygon],
    ).fetchone()[0]
    return AreaGeometry(bytes(wkb), 1)


def _candidate_features(connection: duckdb.DuckDBPyConnection) -> None:
    connection.execute("""
        CREATE TABLE osm_candidates (
            kind VARCHAR,
            id BIGINT,
            tags MAP(VARCHAR, VARCHAR),
            refs BIGINT[],
            lat DOUBLE,
            lon DOUBLE,
            ref_types VARCHAR[],
            ref_roles VARCHAR[]
        );
        INSERT INTO osm_candidates VALUES
            ('node', 13, map {'amenity':'school'}, NULL, 44.0004, -0.5004,
             NULL, NULL),
            ('node', 14, map {'office':'government'}, NULL, 44.0004, -0.5003,
             NULL, NULL),
            ('node', 1, map(), NULL, 44.0000, -0.5000, NULL, NULL),
            ('node', 2, map(), NULL, 44.0000, -0.4998, NULL, NULL),
            ('node', 3, map(), NULL, 44.0002, -0.4998, NULL, NULL),
            ('node', 4, map(), NULL, 44.0002, -0.5000, NULL, NULL),
            ('node', 5, map(), NULL, 44.0010, -0.5010, NULL, NULL),
            ('node', 6, map(), NULL, 44.0010, -0.4990, NULL, NULL),
            ('node', 7, map(), NULL, 43.9990, -0.4990, NULL, NULL),
            ('node', 8, map(), NULL, 43.9990, -0.5010, NULL, NULL),
            ('node', 9, map(), NULL, 44.0005, -0.5005, NULL, NULL),
            ('node', 10, map(), NULL, 44.0005, -0.4995, NULL, NULL),
            ('node', 11, map(), NULL, 43.9995, -0.4995, NULL, NULL),
            ('node', 12, map(), NULL, 43.9995, -0.5005, NULL, NULL),
            ('way', 100, map {'building':'school', 'building:levels':'3'},
             [1, 2, 3, 4, 1], NULL, NULL, NULL, NULL),
            ('way', 101, map(), [5, 6, 7, 8, 5], NULL, NULL, NULL, NULL),
            ('way', 102, map(), [9, 10, 11, 12, 9], NULL, NULL, NULL, NULL),
            ('way', 103, map {'landuse':'farmland'}, [5, 6, 7, 8, 5],
             NULL, NULL, NULL, NULL),
            ('way', 104, map {'highway':'construction'}, [1, 3],
             NULL, NULL, NULL, NULL),
            ('way', 105, map {'building':'barn'}, [1, 2, 3, 4, 1],
             NULL, NULL, NULL, NULL),
            ('relation', 200, map {'type':'multipolygon', 'amenity':'university'},
             [101, 102], NULL, NULL, ['way', 'way'], ['outer', 'inner']);
    """)


def test_synthetic_features_keep_tags_and_assemble_multipolygon(
    tmp_path: Path,
) -> None:
    connection = duckdb.connect()
    connection.execute("LOAD spatial")
    area = _area(connection)
    _candidate_features(connection)
    candidates = tmp_path / "candidates.parquet"
    connection.execute(
        "COPY osm_candidates TO ? (FORMAT PARQUET)", [str(candidates)]
    )
    output = tmp_path / "osm_jobs.parquet"

    _write_features(connection, candidates, output, area, year=2022)

    assert connection.execute(
        """
        SELECT osm_kind, osm_id, is_building, is_public_amenity,
               is_public_office, is_agricultural_land, is_farm_building,
               is_construction
        FROM read_parquet(?) ORDER BY osm_kind, osm_id
        """,
        [str(output)],
    ).fetchall() == [
        ("node", 13, False, True, False, False, False, False),
        ("node", 14, False, False, True, False, False, False),
        ("relation", 200, False, True, False, False, False, False),
        ("way", 100, True, False, False, False, False, False),
        ("way", 103, False, False, False, True, False, False),
        ("way", 104, False, False, False, False, False, True),
        ("way", 105, True, False, False, False, True, False),
    ]
    building = connection.execute(
        """
        SELECT tags['building:levels'], geometry_type,
               ST_Area(ST_GeomFromWKB(geometry_wkb))
        FROM read_parquet(?) WHERE osm_kind = 'way' AND osm_id = 100
        """,
        [str(output)],
    ).fetchone()
    assert building[0] == "3"
    assert building[1] == "POLYGON"
    assert building[2] > 0
    relation = connection.execute(
        """
        SELECT geometry_type,
               ST_NumInteriorRings(ST_GeomFromWKB(geometry_wkb))
        FROM read_parquet(?) WHERE osm_kind = 'relation' AND osm_id = 200
        """,
        [str(output)],
    ).fetchone()
    assert relation == ("POLYGON", 1)


@pytest.mark.pilot
def test_monaco_pbf_extracts_and_checkpoints_public_features(
    tmp_path: Path,
) -> None:
    from landgrid.jobs.osm_public import extract_osm_pbf

    pbf = Path("data/raw/osm/220101/monaco-220101.osm.pbf")
    if not pbf.is_file():
        pytest.skip("Monaco OSM extract is not available")

    connection = duckdb.connect()
    connection.execute("LOAD spatial")
    area = _area(
        connection,
        "POLYGON ((7.40 43.72, 7.46 43.72, 7.46 43.77, "
        "7.40 43.77, 7.40 43.72))",
    )
    checkpoint = tmp_path / "checkpoint"
    output = tmp_path / "osm_jobs_2022.parquet"

    first = extract_osm_pbf(
        connection, pbf, checkpoint, output, area, year=2022
    )
    stage = checkpoint / "candidates.parquet"
    stage_mtime = stage.stat().st_mtime_ns
    second = extract_osm_pbf(
        connection, pbf, checkpoint, output, area, year=2022
    )

    assert first.feature_count > 0
    assert second.feature_count == first.feature_count
    assert stage.stat().st_mtime_ns == stage_mtime
    assert connection.execute(
        """
        SELECT count(*) FROM read_parquet(?)
        WHERE is_building AND geometry_type IN ('POLYGON', 'MULTIPOLYGON')
        """,
        [str(output)],
    ).fetchone()[0] > 0


def test_candidate_query_reads_the_pbf_once() -> None:
    query = _candidate_stage_query("fixture.pbf")

    assert query.count("ST_ReadOSM(") == 1


def test_filters_keep_public_building_nodes_and_construction_landuse() -> None:
    connection = duckdb.connect()
    connection.execute("""
        CREATE TABLE tagged_features (
            kind VARCHAR,
            id INTEGER,
            tags MAP(VARCHAR, VARCHAR)
        );
        INSERT INTO tagged_features VALUES
            ('node', 1, map {'building':'school'}),
            ('node', 2, map {'landuse':'construction'}),
            ('way', 3, map {'landuse':'construction'}),
            ('way', 4, map {'landuse':'education'}),
            ('relation', 5, map {'landuse':'construction'});
    """)
    node_filter = _node_tag_filter("tags")
    feature_filter = _feature_tag_filter("tags")

    selected = connection.execute(
        f"""
        SELECT id FROM tagged_features
        WHERE (kind = 'node' AND {node_filter})
           OR (kind IN ('way', 'relation') AND {feature_filter})
        ORDER BY id
        """
    ).fetchall()

    assert selected == [(1,), (2,), (3,), (5,)]


def test_pilot_area_includes_full_pilot_epcis_and_margin(
    tmp_path: Path,
) -> None:
    contours = tmp_path / "communes.geojson"
    contours.write_text(
        """
        {"type":"FeatureCollection","features":[
          {"type":"Feature","properties":{"departement":"33","epci":"EPCI-A"},
           "geometry":{"type":"Polygon","coordinates":[[
             [-0.51,43.99],[-0.50,43.99],[-0.50,44.00],
             [-0.51,44.00],[-0.51,43.99]]]}},
          {"type":"Feature","properties":{"departement":"24","epci":"EPCI-A"},
           "geometry":{"type":"Polygon","coordinates":[[
             [-0.49,43.99],[-0.48,43.99],[-0.48,44.00],
             [-0.49,44.00],[-0.49,43.99]]]}},
          {"type":"Feature","properties":{"departement":"24","epci":"EPCI-B"},
           "geometry":{"type":"Polygon","coordinates":[[
             [0.0,43.99],[0.01,43.99],[0.01,44.00],
             [0.0,44.00],[0.0,43.99]]]}}
        ]}
        """,
        encoding="utf-8",
    )
    connection = duckdb.connect()
    area = build_pilot_area(
        connection, contours, department="33", halo_km=0.1
    )
    connection.execute(
        "CREATE TEMP TABLE area AS SELECT ST_GeomFromWKB(?) AS geom",
        [area.geometry_wkb],
    )

    selected_epci_member = connection.execute(
        """
        SELECT ST_Covers(
            area.geom,
            ST_Transform(ST_Point(-0.485, 43.995),
                         'EPSG:4326', 'EPSG:3035', true)
        )
        FROM area
        """
    ).fetchone()[0]
    unrelated_epci = connection.execute(
        """
        SELECT ST_Covers(
            area.geom,
            ST_Transform(ST_Point(0.005, 43.995),
                         'EPSG:4326', 'EPSG:3035', true)
        )
        FROM area
        """
    ).fetchone()[0]

    assert area.epci_count == 1
    assert selected_epci_member
    assert not unrelated_epci
