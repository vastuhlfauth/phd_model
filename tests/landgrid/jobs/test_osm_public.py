from __future__ import annotations

from pathlib import Path

import duckdb
import landgrid.jobs.osm_public as osm_public
import pytest
from acquire.manifest import load_manifest
from landgrid.jobs.osm_public import (
    AreaGeometry,
    _feature_tag_filter,
    _node_pass_query,
    _node_tag_filter,
    _seed_pass_query,
    _selection_query,
    _source_for_year,
    _way_pass_query,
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


def test_self_intersecting_relation_is_repaired_before_clip(tmp_path: Path) -> None:
    connection = duckdb.connect()
    connection.execute("LOAD spatial")
    _candidate_features(connection)
    connection.execute("""
        INSERT INTO osm_candidates VALUES
          ('node', 30, map(), NULL, 44.0000, -0.5000, NULL, NULL),
          ('node', 31, map(), NULL, 44.0010, -0.4990, NULL, NULL),
          ('node', 32, map(), NULL, 44.0010, -0.5000, NULL, NULL),
          ('node', 33, map(), NULL, 44.0000, -0.4990, NULL, NULL),
          ('way', 130, map(), [30,31,32,33,30], NULL, NULL, NULL, NULL),
          ('relation', 230, map {'type':'multipolygon','amenity':'school'},
           [130], NULL, NULL, ['way'], ['outer']),
          ('way', 131, map(), [30,31,30], NULL, NULL, NULL, NULL),
          ('relation', 231, map {'type':'multipolygon','amenity':'school'},
           [131], NULL, NULL, ['way'], ['outer'])
    """)
    candidates = tmp_path / "candidates.parquet"
    connection.execute("COPY osm_candidates TO ? (FORMAT PARQUET)", [str(candidates)])
    output = tmp_path / "jobs.parquet"
    _write_features(connection, candidates, output, _area(connection), year=2022)
    row = connection.execute("""
        SELECT ST_IsValid(ST_GeomFromWKB(geometry_wkb)),
               ST_Area(ST_GeomFromWKB(geometry_wkb)) > 0
        FROM read_parquet(?) WHERE osm_kind = 'relation' AND osm_id = 230
    """, [str(output)]).fetchone()
    assert row == (True, True)
    assert connection.execute(
        "SELECT osm_kind, osm_id FROM _osm_failed_features"
    ).fetchall() == [("relation", 231)]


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


def test_each_candidate_pass_reads_the_pbf_once() -> None:
    bbox = (-1.0, 44.0, 0.0, 45.0)
    queries = (
        _seed_pass_query("fixture.pbf", bbox),
        _way_pass_query("fixture.pbf", "seed.parquet"),
        _node_pass_query("fixture.pbf", "ways.parquet", "sel.parquet", bbox),
    )

    assert [query.count("ST_ReadOSM(") for query in queries] == [1, 1, 1]


def test_selection_keeps_bbox_ways_and_whole_relations(tmp_path: Path) -> None:
    connection = duckdb.connect()
    seed = tmp_path / "seed.parquet"
    ways = tmp_path / "ways.parquet"
    connection.execute(
        f"""
        COPY (
            SELECT * FROM (VALUES
                ('node', 1, NULL, NULL, NULL),
                ('node', 2, NULL, NULL, NULL),
                ('relation', 200, map {{'type':'multipolygon'}},
                 [104, 105], ['way', 'way']),
                ('relation', 201, map {{'type':'multipolygon'}},
                 [106], ['way'])
            ) AS t(kind, id, tags, refs, ref_types)
        ) TO '{seed}' (FORMAT PARQUET)
        """
    )
    connection.execute(
        f"""
        COPY (
            SELECT * FROM (VALUES
                (100, [1, 2, 1], true),
                (101, [4, 5, 4], true),
                (102, [2, 7], true),
                (103, [1, 2], false),
                (104, [2, 7], false),
                (105, [4, 6], false),
                (106, [5, 9], false)
            ) AS t(id, refs, is_feature)
        ) TO '{ways}' (FORMAT PARQUET)
        """
    )

    selected = connection.execute(
        f"SELECT kind, id FROM ({_selection_query(seed, ways)}) ORDER BY ALL"
    ).fetchall()

    assert selected == [
        ("relation", 200),
        ("way", 100),
        ("way", 102),
        ("way", 104),
        ("way", 105),
    ]


@pytest.mark.parametrize("year", [2022, 2024])
def test_source_selection_uses_france_not_neighbouring_extracts(year: int) -> None:
    sources = load_manifest(Path("config") / "sources.yaml")

    source = _source_for_year(sources, year)

    assert source.id == f"osm-{year}"
    assert Path(source.local_path).name.startswith("france-")


def test_source_selection_rejects_missing_or_mismatched_france_source() -> None:
    sources = load_manifest(Path("config") / "sources.yaml")
    without_france = [source for source in sources if source.id != "osm-2022"]
    with_wrong_vintage = [
        source.model_copy(update={"vintage": "2024-01-01"})
        if source.id == "osm-2022"
        else source
        for source in sources
    ]

    for invalid_sources in (without_france, with_wrong_vintage):
        with pytest.raises(ValueError, match="2022"):
            _source_for_year(invalid_sources, 2022)


@pytest.mark.parametrize("year", [2022, 2024])
def test_cli_passes_national_source_to_extractor(
    year: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    expected_year = year
    sources = load_manifest(Path("config") / "sources.yaml")
    expected_path = Path(_source_for_year(sources, year).local_path)

    class ExtractionReached(Exception):
        pass

    def stop_before_scan(
        _connection: duckdb.DuckDBPyConnection,
        pbf_path: Path,
        _checkpoint_directory: Path,
        _output_path: Path,
        _area: AreaGeometry,
        *,
        year: int,
    ) -> None:
        assert pbf_path == expected_path
        assert year == expected_year
        raise ExtractionReached

    monkeypatch.setattr(osm_public, "_configure_logging", lambda _path: None)
    monkeypatch.setattr(
        osm_public,
        "_source_path",
        lambda sources, source_id: Path(
            next(source.local_path for source in sources if source.id == source_id)
        ),
    )
    monkeypatch.setattr(
        osm_public, "build_pilot_area", lambda *_args, **_kwargs: AreaGeometry(b"", 1)
    )
    monkeypatch.setattr(osm_public, "extract_osm_pbf", stop_before_scan)

    with pytest.raises(ExtractionReached):
        osm_public.main([
            "--year",
            str(year),
            "--manifest",
            "config/sources.yaml",
            "--pilot-config",
            "config/pilot.yaml",
        ])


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
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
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
    from landgrid.contours import contours_table

    calls = []

    def shared(connection: duckdb.DuckDBPyConnection, path: Path) -> str:
        calls.append(path)
        return contours_table(connection, path, tmp_path / "shared")

    monkeypatch.setattr(osm_public, "contours_table", shared, raising=False)
    connection = duckdb.connect()
    area = build_pilot_area(
        connection, contours, department="33", halo_km=0.1
    )
    assert calls == [contours]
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
