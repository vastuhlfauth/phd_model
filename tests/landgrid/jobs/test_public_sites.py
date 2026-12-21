import json
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from landgrid.jobs import public_sites
from landgrid.jobs.controls import (
    _file_signatures,
    _jobs_config_signature,
    load_jobs_config,
)
from landgrid.jobs.public_sites import (
    _check_department_coverage,
    _public_report,
    classify_public_features,
    exclude_covered_premises,
    match_public_buildings,
    stage_public_cells,
)
from landgrid.origins.job import JobSummary, logged_job


@pytest.mark.parametrize(
    ("national", "expected"),
    [
        (False, [("90001", "E1", "90"), ("90002", None, "90")]),
        (True, [("25001", None, "25"), ("90001", "E1", "90"), ("90002", None, "90")]),
    ],
)
def test_site_contours_reuses_shared_national_table(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
    national: bool, expected: list[tuple[str, str | None, str]],
) -> None:
    con = duckdb.connect()
    con.execute("LOAD spatial")
    con.execute("""
        CREATE TABLE members AS SELECT '90001' AS commune, 'E1' AS epci;
        CREATE TABLE shared_contours AS
        SELECT '90001' AS code, '90' AS departement,
               ST_MakeEnvelope(6, 47, 6.01, 47.01) AS geom
        UNION ALL
        SELECT '90002', '90', ST_MakeEnvelope(6.01, 47, 6.02, 47.01)
        UNION ALL
        SELECT '25001', '25', ST_MakeEnvelope(6.02, 47, 6.03, 47.01)
        UNION ALL
        SELECT '97101', '971', ST_MakeEnvelope(-61, 16, -60, 17)
    """)
    called = []

    def shared(connection: duckdb.DuckDBPyConnection, path: Path) -> str:
        called.append(path)
        return "shared_contours"

    monkeypatch.setattr(public_sites, "contours_table", shared)
    source = tmp_path / "contours.geojson"
    public_sites._stage_contours(con, source, national=national)

    assert called == [source]
    assert "Staged shared commune contours in" in caplog.text
    assert con.sql(
        "SELECT commune, epci, department FROM site_contours ORDER BY commune"
    ).fetchall() == expected


@pytest.mark.parametrize(
    ("key", "value", "group"),
    [
        ("amenity", "townhall", "OZ"),
        ("amenity", "courthouse", "OZ"),
        ("amenity", "police", "OZ"),
        ("amenity", "fire_station", "OZ"),
        ("amenity", "prison", "OZ"),
        ("amenity", "ranger_station", "OZ"),
        ("office", "government", "OZ"),
        ("building", "government", "OZ"),
        ("building", "civic", "OZ"),
        ("building", "public", "OZ"),
        ("building", "fire_station", "OZ"),
        ("amenity", "school", "PZ"),
        ("amenity", "college", "PZ"),
        ("amenity", "university", "PZ"),
        ("building", "school", "PZ"),
        ("building", "college", "PZ"),
        ("building", "university", "PZ"),
        ("building", "kindergarten", "PZ"),
        ("amenity", "hospital", "QA"),
        ("amenity", "clinic", "QA"),
        ("building", "hospital", "QA"),
        ("amenity", "social_facility", "QB"),
        ("amenity", "social_centre", "QB"),
        ("amenity", "baby_hatch", "QB"),
        ("amenity", "post_office", None),
        ("amenity", "post_depot", None),
        ("building", "train_station", None),
        ("amenity", "library", None),
        ("amenity", "arts_centre", None),
        ("building", "museum", None),
        ("amenity", "research_institute", None),
        ("amenity", "community_centre", None),
        ("amenity", "animal_shelter", None),
    ],
)
def test_configured_tag_groups(key: str, value: str, group: str | None) -> None:
    con = duckdb.connect()
    con.execute("""
        CREATE TABLE osm_features AS
        SELECT 'node' AS osm_kind, 1 AS osm_id, map([?], [?]) AS tags
    """, [key, value])
    classify_public_features(con, load_jobs_config().public_sites)
    rows = con.sql("SELECT job_group FROM public_tagged").fetchall()
    assert rows == ([(group,)] if group is not None else [])


def test_public_tags_classify_by_activity_and_use_takes_precedence() -> None:
    con = duckdb.connect()
    con.execute("""
        CREATE TABLE osm_features AS
        SELECT 'node' AS osm_kind, id AS osm_id, tags
        FROM (VALUES
            (1, map {'amenity': 'kindergarten', 'school:FR': 'maternelle'}),
            (2, map {'amenity': 'kindergarten', 'building': 'kindergarten'}),
            (3, map {'building': 'kindergarten'}),
            (4, map {'amenity': 'townhall'}),
            (5, map {'office': 'government'}),
            (6, map {'amenity': 'clinic'}),
            (7, map {'amenity': 'post_office'}),
            (8, map {'building': 'museum'}),
            (9, map {'amenity': 'research_institute'}),
            (10, map {'amenity': 'community_centre'}),
            (11, map {'amenity': 'post_office', 'building': 'public'}),
            (12, map {'amenity': 'kindergarten', 'school:FR': 'other'})
        ) v(id, tags)
    """)
    classify_public_features(con, load_jobs_config().public_sites)
    assert con.sql("""
        SELECT osm_id, job_group FROM public_tagged ORDER BY osm_id
    """).fetchall() == [
        (1, "PZ"), (2, "QB"), (3, "PZ"), (4, "OZ"), (5, "OZ"), (6, "QA"),
        (12, "QB")
    ]


def test_shared_building_is_counted_once_and_use_overrides_building() -> None:
    con = duckdb.connect()
    con.execute("LOAD spatial")
    con.execute("""
        CREATE TABLE osm_features AS
        SELECT 'way' AS osm_kind, id AS osm_id, tags,
               ST_GeomFromText(wkt) AS geom
        FROM (VALUES
            (1, map {'building': 'school', 'building:levels': '2'},
             'POLYGON ((0 0,10 0,10 10,0 10,0 0))'),
            (2, map {'amenity': 'school'}, 'POINT (2 2)'),
            (3, map {'amenity': 'townhall'}, 'POINT (5 5)'),
            (4, map {'amenity': 'school'}, 'POINT (100 100)')
        ) v(id, tags, wkt)
    """)
    classify_public_features(con, load_jobs_config().public_sites)
    match_public_buildings(con, load_jobs_config().public_sites)
    assert con.sql("""
        SELECT site_id, job_group, area_m2, floor_area_m2
        FROM public_building_shares ORDER BY site_id
    """).fetchall() == [(2, "PZ", 50, 100), (3, "OZ", 50, 100)]
    assert con.sql("""
        SELECT site_id FROM public_unmatched_sites ORDER BY site_id
    """).fetchall() == [(4,)]


def test_public_collection_uses_polygon_for_buildings_and_sites() -> None:
    con = duckdb.connect()
    con.execute("LOAD spatial")
    con.execute("""
        CREATE TABLE osm_features AS
        SELECT 'relation' AS osm_kind, id AS osm_id, tags,
               ST_GeomFromText(wkt) AS geom
        FROM (VALUES
            (1, map {'amenity': 'school'},
             'GEOMETRYCOLLECTION (POLYGON ((0 0,20 0,20 20,0 20,0 0)), '
             || 'LINESTRING (0 0,100 100))'),
            (2, map {'building': 'school'},
             'GEOMETRYCOLLECTION (POLYGON ((2 2,12 2,12 12,2 12,2 2)), '
             || 'LINESTRING (0 0,100 100))'),
            (3, map {'building': 'school'},
             'GEOMETRYCOLLECTION (LINESTRING (0 0,100 100))')
        ) v(id, tags, wkt)
    """)
    classify_public_features(con, load_jobs_config().public_sites)
    match_public_buildings(con, load_jobs_config().public_sites)
    assert con.sql("""
        SELECT site_id, building_id, area_m2 FROM public_building_shares
    """).fetchall() == [(1, 2, 100.0)]
    assert con.sql("SELECT count(*) FROM public_candidate_buildings").fetchone()[0] == 1


def test_covered_ff_premises_are_excluded_from_combined_key() -> None:
    con = duckdb.connect()
    con.execute("LOAD spatial")
    con.execute("""
        CREATE TABLE public_building_shares AS
        SELECT 'node' AS site_kind, 1 AS site_id,
               ST_GeomFromText('POLYGON ((0 0,10 0,10 10,0 10,0 0))') AS geom;
        CREATE TABLE public_site_locations AS
        SELECT 'node' AS site_kind, 1 AS site_id
    """)
    con.execute("""
        CREATE TABLE premises_scoped AS
        SELECT * FROM (VALUES (1, 5.0, 5.0, 20.0), (2, 20.0, 5.0, 30.0))
        p(premise_id, x, y, footprint_weight)
    """)
    exclude_covered_premises(con)
    assert con.sql("""
        SELECT premise_id, footprint_weight FROM public_uncovered_premises
    """).fetchall() == [(2, 30.0)]


def test_dropped_public_sites_do_not_exclude_ff_premises() -> None:
    con = duckdb.connect()
    con.execute("LOAD spatial")
    con.execute("""
        CREATE TABLE public_building_shares AS
        SELECT 'node' AS site_kind, 1 AS site_id, ST_MakeEnvelope(0, 0, 10, 10) geom
        UNION ALL SELECT 'node', 2, ST_MakeEnvelope(20, 0, 30, 10);
        CREATE TABLE public_site_locations AS
        SELECT 'node' AS site_kind, 1 AS site_id;
        CREATE TABLE premises_scoped AS
        SELECT * FROM (VALUES (1, 5.0, 5.0, 20.0), (2, 25.0, 5.0, 30.0))
        p(premise_id, x, y, footprint_weight)
    """)
    exclude_covered_premises(con)
    assert con.sql("""
        SELECT premise_id FROM public_uncovered_premises ORDER BY premise_id
    """).fetchall() == [(2,)]


def test_levels_parsing_and_untagged_fallback() -> None:
    con = duckdb.connect()
    con.execute("LOAD spatial")
    con.execute("""
        CREATE TABLE osm_features AS
        SELECT 'way' AS osm_kind, id AS osm_id,
               map {'building': 'school', 'building:levels': levels} AS tags,
               ST_MakeEnvelope(id * 20, 0, id * 20 + 10, 10) AS geom
        FROM (VALUES
            (1, '1,2'), (2, '2-3'), (3, 'R+2'), (4, 'abc'), (5, '0'),
            (6, '2.5'), (7, '1;2;3'), (8, 'R'), (9, '61'),
            (10, '0,2'), (11, 'R+60'), (12, '1-100'), (13, NULL),
            (14, '  '), (15, '60'), (16, 'NaN'),
            (17, '1.5,2.5'), (18, 'r + .5'), (19, '1., 2.'),
            (20, '1,,2'), (21, 'abc')
        ) v(id, levels)
    """)
    con.execute("""
        CREATE TABLE site_contours AS
        SELECT '33001' AS commune, 'E' AS epci,
               ST_MakeEnvelope(0, -10, 500, 20) AS geom
    """)
    con.execute("""
        CREATE TABLE premises_scoped (
            premise_id INTEGER, commune VARCHAR, epci VARCHAR, x DOUBLE, y DOUBLE,
            job_group VARCHAR, footprint_weight DOUBLE
        )
    """)
    config = load_jobs_config()
    stage_public_cells(con, config.public_sites, 200)
    assert con.sql("""
        SELECT building_id, floor_area_m2, levels_case
        FROM public_building_shares ORDER BY building_id
    """).fetchall() == [
        (1, 150, "list_range"), (2, 250, "list_range"), (3, 300, "r_plus"),
        (4, 100, "untagged"), (5, 100, "untagged"), (6, 250, "direct"),
        (7, 200, "list_range"), (8, 100, "r_plus"), (9, 100, "untagged"),
        (10, 100, "untagged"), (11, 100, "untagged"),
        (12, 100, "untagged"), (13, 100, "untagged"),
        (14, 100, "untagged"), (15, 6000, "direct"), (16, 100, "untagged"),
        (17, 200, "list_range"), (18, 150, "r_plus"),
        (19, 150, "list_range"), (20, 100, "untagged"), (21, 100, "untagged"),
    ]
    assert con.sql("""
        SELECT sum(osm_surface), sum(sites) FROM public_cells
    """).fetchone() == (8850, 21)
    assert con.sql("""
        SELECT count(*) FILTER (WHERE has_levels) FROM public_site_values
    """).fetchone() == (10,)
    config.report.small_count_threshold = 1
    report = _public_report(con, config, {})
    assert "| Direct | 2 |" in report
    assert "| List or range | 5 |" in report
    assert "| R+n | 3 |" in report
    assert "| Untagged | 11 |" in report
    assert '| "abc" | 2 |' in report
    assert '| "0" | 1 |' in report
    assert "| (missing) | 1 |" in report
    assert report.index('| "abc" | 2 |') < report.index('| "0" | 1 |')
    config.report.small_count_threshold = 50
    assert '| "abc" | <50 |' in _public_report(con, config, {})


def test_default_median_requires_full_department_in_extract() -> None:
    con = duckdb.connect()
    con.execute("LOAD spatial")
    con.execute("""
        CREATE TABLE site_contours AS
        SELECT '33' AS department, epci, ST_GeomFromText(wkt) AS geom
        FROM (VALUES
            ('E', 'POLYGON ((0 0,10 0,10 10,0 10,0 0))'),
            (NULL, 'POLYGON ((10000 0,10010 0,10010 10,10000 10,10000 0))')
        ) v(epci, wkt)
    """)
    con.execute("""
        CREATE TABLE public_site_values AS
        SELECT '33' AS department, 'E' AS epci, 'type' AS default_level
    """)
    with pytest.raises(ValueError, match="does not cover departments"):
        _check_department_coverage(con, 1)


def test_public_cells_end_to_end() -> None:
    con = duckdb.connect()
    con.execute("LOAD spatial")
    con.execute("""
        CREATE TABLE osm_features AS
        SELECT 'way' AS osm_kind, id AS osm_id, tags,
               ST_GeomFromText(wkt) AS geom
        FROM (VALUES
            (1, map {'building': 'school', 'building:levels': '2'},
             'POLYGON ((1000 2000,1010 2000,1010 2010,1000 2010,1000 2000))'),
            (2, map {'amenity': 'school'}, 'POINT (1002 2002)'),
            (3, map {'amenity': 'townhall'}, 'POINT (1005 2005)'),
            (4, map {'amenity': 'school'}, 'POINT (1050 2050)'),
            (5, map {'amenity': 'clinic'}, 'POINT (1060 2060)'),
            (6, map {'amenity': 'police'}, 'POINT (1070 2070)')
        ) v(id, tags, wkt)
    """)
    con.execute("""
        CREATE TABLE site_contours AS
        SELECT '33001' AS commune, 'E' AS epci,
               ST_GeomFromText(
                   'POLYGON ((900 1900,1200 1900,1200 2200,900 2200,900 1900))'
               ) AS geom
    """)
    con.execute("""
        CREATE TABLE premises_scoped AS
        SELECT * FROM (VALUES
            (1, '33001', 'E', 1005.0, 2005.0, 'OZ', 20.0),
            (2, '33001', 'E', 1100.0, 2100.0, 'OZ', 30.0)
        ) p(premise_id, commune, epci, x, y, job_group, footprint_weight)
    """)
    config = load_jobs_config()
    stage_public_cells(con, config.public_sites, 200)
    assert con.sql("""
        SELECT cell_id, commune, job_group, osm_surface, ff_surface, sites, premises
        FROM public_cells ORDER BY job_group
    """).fetchall() == [
        (1000005, "33001", "OZ", 150.0, 30.0, 2, 1),
        (1000005, "33001", "PZ", 150.0, 0.0, 2, 0),
        (1000005, "33001", "QA", 50.0, 0.0, 1, 0),
    ]
    assert con.sql("""
        SELECT site_id, default_level FROM public_site_values ORDER BY site_id
    """).fetchall() == [
        (2, "none"), (3, "none"), (4, "type"), (5, "all"), (6, "group")
    ]
    report = _public_report(con, config, {"33281": "243300316"})
    assert "Base aérienne 106" in report
    assert "243300316" in report
    assert "<50" in report
    assert "military" in report.lower()
    config.report.small_count_threshold = 1
    report = _public_report(con, config, {"33281": "243300316"})
    assert "| OZ | 2 | 150.00 | 50.0% | <1 | 1 | <1 | 1 | 1 | 1 | <1 |" in report
    assert "| Direct | 1 |" in report
    assert "| List or range | <1 |" in report
    assert "| R+n | <1 |" in report
    assert "| Untagged | <1 |" in report


def test_public_defaults_use_national_department_medians() -> None:
    con = duckdb.connect()
    con.execute("LOAD spatial")
    con.execute("""
        CREATE TABLE osm_features AS
        SELECT 'way' AS osm_kind, id AS osm_id, tags, ST_GeomFromText(wkt) AS geom
        FROM (VALUES
            (1, map {'building':'school'},
             'POLYGON ((1000 2000,1010 2000,1010 2010,1000 2010,1000 2000))'),
            (2, map {'amenity':'school'}, 'POINT (1050 2050)'),
            (3, map {'amenity':'clinic'}, 'POINT (1060 2060)')
        ) v(id, tags, wkt);
        CREATE TABLE site_contours AS
        SELECT '33001' AS commune, 'E' AS epci,
               ST_MakeEnvelope(900, 1900, 1200, 2200) AS geom;
        CREATE TABLE premises_scoped (
            premise_id INTEGER, commune VARCHAR, epci VARCHAR, x DOUBLE, y DOUBLE,
            job_group VARCHAR, footprint_weight DOUBLE
        );
        CREATE TABLE national_public_medians AS
        SELECT * FROM (VALUES
            ('33', 'PZ', 'amenity=school', 'type', 250.0),
            ('33', 'QA', NULL, 'group', 300.0),
            ('33', NULL, NULL, 'all', 400.0)
        ) v(department, job_group, site_type, median_level, area)
    """)
    stage_public_cells(con, load_jobs_config().public_sites, 200, national_medians=True)
    assert con.sql("""
        SELECT site_id, surface, default_level
        FROM public_site_values ORDER BY site_id
    """).fetchall() == [(1, 100.0, "none"), (2, 250.0, "type"), (3, 300.0, "group")]


def test_public_locations_resolve_borders_and_overlaps(
    caplog: pytest.LogCaptureFixture,
) -> None:
    con = duckdb.connect()
    con.execute("LOAD spatial")
    con.execute("""
        CREATE TABLE site_contours AS
        SELECT * FROM (VALUES
            ('33002', 'E2', ST_MakeEnvelope(10, 0, 20, 10)),
            ('33003', 'E3', ST_MakeEnvelope(8, 4, 12, 6)),
            ('33001', 'E1', ST_MakeEnvelope(0, 0, 10, 10))
        ) v(commune, epci, geom);
        CREATE TABLE public_sites AS
        SELECT 'node' AS site_kind, id AS site_id, ST_Point(x, y) AS geom,
               'PZ' AS job_group
        FROM (VALUES (1, 10, 2), (2, 10, 5), (3, 9, 5), (4, 5, 8)) v(id, x, y);
        CREATE TABLE public_tagged AS
        SELECT site_kind AS osm_kind, site_id AS osm_id,
               'PZ' AS amenity_group, NULL::VARCHAR AS office_group,
               map {'amenity': 'school'} AS tags
        FROM public_sites
    """)
    public_sites._stage_public_locations(con, load_jobs_config().public_sites.location)
    assert con.sql("""
        SELECT site_id, commune FROM public_site_locations ORDER BY site_id
    """).fetchall() == [(1, "33001"), (2, "33003"), (3, "33001"), (4, "33001")]
    assert "3 ambiguous" in caplog.text


def test_public_locations_use_nearest_and_report_distance_bands(tmp_path: Path) -> None:
    con = duckdb.connect()
    con.execute("LOAD spatial")
    con.execute("""
        CREATE TABLE site_contours AS
        SELECT '33001' AS commune, 'E' AS epci, ST_MakeEnvelope(0, 0, 10, 10) AS geom
        UNION ALL SELECT '24001', 'F', ST_MakeEnvelope(4000, 0, 4010, 10);
        CREATE TABLE public_sites AS
        SELECT 'node' AS site_kind, id AS site_id, ST_Point(x, 5) AS geom,
               'PZ' AS job_group FROM (
            SELECT i AS id, 5.0 AS x FROM generate_series(1, 1000) t(i)
            UNION ALL SELECT * FROM (VALUES
                (1001, 110.0), (1002, 110.1), (1003, 1010.0),
                (1004, 1010.1), (1005, 3990.0), (1006, 2005.0)
            )
        );
        CREATE TABLE public_tagged AS
        SELECT site_kind AS osm_kind, site_id AS osm_id, 'PZ' AS amenity_group,
               NULL::VARCHAR AS office_group, map {'amenity': 'school'} AS tags
        FROM public_sites
    """)
    with logged_job(tmp_path, "locations", [], 1) as summary:
        public_sites._stage_public_locations(
            con, load_jobs_config().public_sites.location, summary,
            enforce_drop_limit=True,
        )
    assert con.sql("""
        SELECT site_id, commune FROM public_site_locations
        WHERE site_id > 1000 ORDER BY site_id
    """).fetchall() == [(1001, "33001"), (1005, "24001")]
    assert summary.counts["location_outside_kept"] == 2
    assert summary.counts["location_dropped"] == 4
    assert summary.counts["location_kept_nearest_dept_24"] == 1
    assert summary.counts["location_kept_nearest_dept_33"] == 1
    assert summary.counts["location_dropped_nearest_dept_24"] == 1
    assert summary.counts["location_dropped_nearest_dept_33"] == 3
    report = next(tmp_path.glob("*_locations_summary.md")).read_text(encoding="utf-8")
    assert "- location_outside_kept: 2" in report
    assert "- location_dropped: 4" in report
    assert "- location_affected_nearest_dept_33: 4" in report


def test_public_locations_choose_geometry_distance_not_bounding_box() -> None:
    con = duckdb.connect()
    con.execute("LOAD spatial")
    con.execute("""
        CREATE TABLE site_contours AS
        SELECT '33001' AS commune, 'E' AS epci,
               ST_GeomFromText('POLYGON ((0 0,100 0,100 1,1 1,1 100,0 100,0 0))')
                   AS geom
        UNION ALL SELECT '24001', 'F', ST_MakeEnvelope(60, 40, 70, 60);
        CREATE TABLE public_sites AS
        SELECT 'node' AS site_kind, 1 AS site_id, ST_Point(50, 50) AS geom,
               'PZ' AS job_group;
        CREATE TABLE public_tagged AS
        SELECT 'node' AS osm_kind, 1 AS osm_id, 'PZ' AS amenity_group,
               NULL::VARCHAR AS office_group, map {'amenity': 'school'} AS tags
    """)
    public_sites._stage_public_locations(con, load_jobs_config().public_sites.location)
    assert con.sql("SELECT commune FROM public_site_locations").fetchone() == ("24001",)


@pytest.mark.parametrize(("total", "fails"), [(200, False), (199, True)])
def test_public_locations_drop_fraction_threshold(total: int, fails: bool) -> None:
    con = duckdb.connect()
    con.execute("LOAD spatial")
    con.execute(f"""
        CREATE TABLE site_contours AS
        SELECT '33001' AS commune, 'E' AS epci,
               ST_MakeEnvelope(0, 0, 10, 10) AS geom;
        CREATE TABLE public_sites AS
        SELECT 'node' AS site_kind, i AS site_id,
               ST_Point(CASE WHEN i = 1 THEN 2000 ELSE 5 END, 5) AS geom,
               'PZ' AS job_group FROM generate_series(1, {total}) t(i);
        CREATE TABLE public_tagged AS
        SELECT site_kind AS osm_kind, site_id AS osm_id, 'PZ' AS amenity_group,
               NULL::VARCHAR AS office_group, map {{'amenity': 'school'}} AS tags
        FROM public_sites
    """)
    summary = JobSummary()
    if fails:
        with pytest.raises(ValueError, match="dropped.*exceeds"):
            public_sites._stage_public_locations(
                con, load_jobs_config().public_sites.location, summary,
                enforce_drop_limit=True,
            )
    else:
        public_sites._stage_public_locations(
            con, load_jobs_config().public_sites.location, summary,
            enforce_drop_limit=True,
        )
    assert summary.counts["location_dropped"] == 1


def test_area_public_locations_allow_foreign_halo_sites() -> None:
    con = duckdb.connect()
    con.execute("LOAD spatial")
    con.execute("""
        CREATE TABLE site_contours AS
        SELECT '01001' AS commune, 'E' AS epci,
               ST_MakeEnvelope(0, 0, 10, 10) AS geom;
        CREATE TABLE public_sites AS
        SELECT 'node' AS site_kind, i AS site_id,
               ST_Point(CASE WHEN i = 1 THEN 2000 ELSE 5 END, 5) AS geom,
               'PZ' AS job_group FROM generate_series(1, 10) t(i);
        CREATE TABLE public_tagged AS
        SELECT site_kind AS osm_kind, site_id AS osm_id, 'PZ' AS amenity_group,
               NULL::VARCHAR AS office_group, map {'amenity': 'school'} AS tags
        FROM public_sites
    """)
    summary = JobSummary()
    public_sites._stage_public_locations(
        con, load_jobs_config().public_sites.location, summary
    )
    assert summary.counts["location_dropped"] == 1
    assert con.sql("SELECT count(*) FROM public_site_locations").fetchone()[0] == 9


def test_national_medians_use_summed_shared_footprints() -> None:
    con = duckdb.connect()
    con.execute("""
        CREATE TABLE public_site_locations AS
        SELECT * FROM (VALUES
            ('way', 1, '33', 'PZ', 'amenity=school'),
            ('way', 2, '33', 'PZ', 'amenity=school'),
            ('way', 3, '33', 'OZ', 'amenity=townhall'),
            ('way', 4, '33', 'QA', 'amenity=clinic')
        ) v(site_kind, site_id, department, job_group, site_type);
        CREATE TABLE public_building_shares AS
        SELECT * FROM (VALUES
            ('way', 1, 10.0), ('way', 1, 30.0), ('way', 2, 100.0),
            ('way', 3, 20.0)
        ) v(site_kind, site_id, area_m2)
    """)
    public_sites._materialize_national_footprints(con)
    public_sites._materialize_national_medians(con)
    assert con.sql("""
        SELECT median_level, job_group, site_type, area
        FROM national_public_medians ORDER BY median_level, job_group, site_type
    """).fetchall() == [
        ("all", None, None, 40.0),
        ("group", "OZ", None, 20.0),
        ("group", "PZ", None, 70.0),
        ("type", "OZ", "amenity=townhall", 20.0),
        ("type", "PZ", "amenity=school", 70.0),
    ]


def test_matched_checkpoint_preserves_site_locations_and_footprint_sums(
    tmp_path: Path,
) -> None:
    con = duckdb.connect()
    con.execute("LOAD spatial")
    con.execute("""
        CREATE TABLE public_sites AS
        SELECT 'node' AS site_kind, id AS site_id, ST_Point(x, 5) AS geom,
               'PZ' AS job_group FROM (VALUES (1, 5), (2, 15)) v(id, x);
        CREATE TABLE public_tagged AS
        SELECT site_kind AS osm_kind, site_id AS osm_id,
               map {'amenity': 'school'} AS tags, 'PZ' AS amenity_group,
               NULL::VARCHAR AS office_group FROM public_sites;
        CREATE TABLE public_building_shares AS
        SELECT * FROM (VALUES ('node', 1, 10.0), ('node', 1, 20.0))
        v(site_kind, site_id, area_m2);
        CREATE TABLE site_contours AS
        SELECT '33001' AS commune, 'E' AS epci,
               ST_MakeEnvelope(0, 0, 20, 10) AS geom
    """)
    public_sites._stage_public_locations(con, load_jobs_config().public_sites.location)
    public_sites._materialize_national_footprints(con)
    expected_locations = con.sql("""
        SELECT site_id, commune, site_type FROM public_site_locations ORDER BY site_id
    """).fetchall()
    expected_footprints = con.sql(
        "SELECT * FROM national_public_footprints"
    ).fetchall()
    public_sites._materialize_national_matches(con)
    checkpoint = tmp_path / "matches.parquet"
    con.execute("COPY national_public_matches TO ? (FORMAT PARQUET)", [str(checkpoint)])
    restored = duckdb.connect()
    restored.execute("LOAD spatial")
    restored.execute("""
        CREATE TABLE site_contours AS
        SELECT '33001' AS commune, 'E' AS epci,
               ST_MakeEnvelope(0, 0, 20, 10) AS geom
    """)
    public_sites._restore_national_matches(restored, checkpoint)
    public_sites._stage_public_locations(
        restored, load_jobs_config().public_sites.location
    )
    public_sites._materialize_national_footprints(restored)
    assert restored.sql("""
        SELECT site_id, commune, site_type FROM public_site_locations ORDER BY site_id
    """).fetchall() == expected_locations
    assert restored.sql(
        "SELECT * FROM national_public_footprints"
    ).fetchall() == expected_footprints


def test_national_median_cache_build_and_early_validation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    config = load_jobs_config()
    national_dir = tmp_path / "national"
    jobs = national_dir / "osm_jobs_2022"
    jobs.mkdir(parents=True)
    (jobs / "_assembly_complete.json").write_text("{}", encoding="utf-8")
    contours = tmp_path / "contours.parquet"
    con = duckdb.connect()
    con.execute("LOAD spatial")
    con.execute("""
        COPY (
            SELECT code, departement, ST_MakeEnvelope(lon, 44, lon + 0.1, 44.1) geom
            FROM (VALUES ('33001','33', -0.5), ('24001','24', 0.5))
            v(code, departement, lon)
        ) TO ? (FORMAT PARQUET)
    """, [str(contours)])
    for code, lon in (("33", -0.5), ("24", 0.5)):
        directory = jobs / f"dept={code}"
        directory.mkdir()
        con.execute("""
            CREATE OR REPLACE TEMP TABLE fixture_features AS
            SELECT 'way' osm_kind, ?::BIGINT osm_id,
                       map {'building':'school'} tags,
                       ST_AsWKB(ST_Transform(
                           ST_MakeEnvelope(? + 0.01, 44.01, ? + 0.02, 44.02),
                           'EPSG:4326', 'EPSG:3035', true)) geometry_wkb,
                       true is_building, false is_public_amenity,
                       false is_public_office
        """, [int(code), lon, lon])
        con.execute(
            "COPY fixture_features TO ? (FORMAT PARQUET)",
            [str(directory / "part.parquet")],
        )
    monkeypatch.setattr(public_sites, "metropolitan_departments", lambda: ("24", "33"))
    monkeypatch.setattr(public_sites, "load_jobs_config", lambda _: config)
    monkeypatch.setattr(public_sites, "load_manifest", lambda _: [])
    monkeypatch.setattr(public_sites, "_source_path", lambda *_: contours)
    monkeypatch.setattr(public_sites, "load_resources", lambda _: None)
    national_config = public_sites.NationalPublicSitesConfig(
        medians_pattern="medians_{year}.parquet",
        footprints_pattern="footprints_{year}.parquet",
        matched_pattern="matched_{year}.parquet",
    )
    monkeypatch.setattr(
        public_sites, "_load_national_config", lambda _: national_config
    )
    monkeypatch.setattr(public_sites, "national_resources", lambda *_: nullcontext())
    monkeypatch.setattr(
        public_sites, "contours_table",
        lambda *_: f"read_parquet('{contours.as_posix()}')",
    )
    with pytest.raises(ValueError, match="missing or stale"):
        public_sites._validate_national_medians(
            config, national_config, 2021, national_dir, contours
        )
    match = public_sites.match_public_buildings
    locate = public_sites._stage_public_locations
    match_calls = []
    location_calls = []

    def tracked_match(*args):
        match_calls.append(True)
        match(*args)

    def interrupted_location(*args, **kwargs):
        location_calls.append(True)
        if len(location_calls) == 1:
            raise ValueError("simulated location failure")
        locate(*args, **kwargs)

    monkeypatch.setattr(public_sites, "match_public_buildings", tracked_match)
    monkeypatch.setattr(public_sites, "_stage_public_locations", interrupted_location)
    with pytest.raises(ValueError, match="simulated location failure"):
        public_sites.build_national_medians(2021, tmp_path, national_dir)
    assert (national_dir / "matched_2021.parquet").is_file()
    monkeypatch.setattr(public_sites, "_stage_public_locations", locate)
    output = public_sites.build_national_medians(2021, tmp_path, national_dir)
    assert len(match_calls) == 1
    assert {
        row[0] for row in con.execute("""
            SELECT department FROM read_parquet(?) WHERE median_level = 'all'
        """, [str(output)]).fetchall()
    } == {"24", "33"}
    stamp = output.stat().st_mtime_ns
    assert public_sites.build_national_medians(2021, tmp_path, national_dir) == output
    assert output.stat().st_mtime_ns == stamp
    config.public_sites.location.max_distance_m += 1
    with pytest.raises(ValueError, match="missing or stale"):
        public_sites._validate_national_medians(
            config, national_config, 2021, national_dir, contours
        )
    public_sites.build_national_medians(2021, tmp_path, national_dir)
    assert len(match_calls) == 1
    (jobs / "_assembly_complete.json").write_text('{"changed": true}', encoding="utf-8")
    with pytest.raises(ValueError, match="missing or stale"):
        public_sites._validate_national_medians(
            config, national_config, 2021, national_dir, contours
        )
    public_sites.build_national_medians(2021, tmp_path, national_dir)
    assert len(match_calls) == 2


@pytest.mark.parametrize(
    ("native", "commune"), [("75101", "75056"), ("69381", "69123"), ("13201", "13055")]
)
def test_osm_contours_map_municipal_arrondissements(
    monkeypatch: pytest.MonkeyPatch, native: str, commune: str,
) -> None:
    with duckdb.connect() as con:
        con.execute("LOAD spatial")
        con.execute("""
            CREATE TABLE contours AS SELECT ? code,? departement,
                ST_MakeEnvelope(0,0,1,1) geom;
        """, [native, native[:2]])
        con.execute("CREATE TABLE members(commune VARCHAR,epci VARCHAR)")
        con.execute("INSERT INTO members VALUES (?, 'E')", [commune])
        monkeypatch.setattr(public_sites, "contours_table", lambda *_: "contours")
        public_sites._stage_contours(con, Path("unused"))
        assert con.sql("SELECT commune,epci FROM site_contours").fetchall() == [
            (commune, "E")
        ]


def test_public_build_from_files_and_resume(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from landgrid.contours import contours_table

    monkeypatch.setattr(
        public_sites, "contours_table",
        lambda connection, path: contours_table(connection, path, tmp_path / "shared"),
    )
    config = load_jobs_config()
    directory = tmp_path / config.report.output_directory
    directory.mkdir(parents=True)
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    for name in ("jobs.yaml", "origins.yaml", "sources.yaml", "pilot.yaml"):
        (config_dir / name).write_text("synthetic", encoding="utf-8")
    for name in ("epci.zip", "passage.zip"):
        (tmp_path / name).write_text("synthetic", encoding="utf-8")
    con = duckdb.connect()
    con.execute("LOAD spatial")
    polygon = (
        "POLYGON ((900 1900,1200 1900,1200 2200,900 2200,900 1900))"
    )
    geometry = json.loads(con.execute("""
        SELECT ST_AsGeoJSON(ST_Transform(ST_GeomFromText(?),
                                         'EPSG:3035', 'EPSG:4326', true))
    """, [polygon]).fetchone()[0])
    (tmp_path / "contours.geojson").write_text(json.dumps({
        "type": "FeatureCollection",
        "features": [{
            "type": "Feature",
            "properties": {"code": "33001", "departement": "33", "epci": "E"},
            "geometry": geometry,
        }],
    }), encoding="utf-8")
    con.execute("""
        COPY (
            SELECT 'way' AS osm_kind, id AS osm_id, tags,
                   ST_AsWKB(ST_GeomFromText(wkt)) AS geometry_wkb,
                   ST_GeometryType(ST_GeomFromText(wkt)) AS geometry_type,
                   tags['building'] IS NOT NULL AS is_building,
                   tags['amenity'] IS NOT NULL AS is_public_amenity,
                   false AS is_public_office
            FROM (VALUES
              (1, map {'building': 'school', 'building:levels': '2'},
               'POLYGON ((1000 2000,1010 2000,1010 2010,1000 2010,1000 2000))'),
              (2, map {'amenity': 'school'}, 'POINT (1005 2005)'),
              (3, map {'amenity': 'school'}, 'POINT (1050 2050)')
            ) v(id, tags, wkt)
        ) TO ? (FORMAT PARQUET)
    """, [str(directory / "osm_jobs_2022.parquet")])
    pq.write_table(pa.Table.from_pylist([
        {
            "idcom": "33001", "X": x, "Y": 2005.0, "dteloc": "4",
            "cconac": "8500Z", "cconlc": "UE", "typeact": "BUR1",
            "sprincp": surface, "slocal": 0, "stoth": 0, "catpro2": "P1",
        }
        for x, surface in ((1005.0, 20), (1015.0, 0))
    ]), tmp_path / "ff_33.parquet")
    monkeypatch.setattr(public_sites, "load_jobs_config", lambda _: config)
    monkeypatch.setattr(
        public_sites, "load_origins_config", lambda _: SimpleNamespace(
            cog_arrondissements={},
            vintages={2022: SimpleNamespace(parquet_pattern="ff_{department}.parquet")},
            downscale=SimpleNamespace(cell_resolution_m=200),
        )
    )
    monkeypatch.setattr(
        public_sites, "load_pilot_config",
        lambda _: SimpleNamespace(department="33", halo_km=50),
    )
    monkeypatch.setattr(public_sites, "load_manifest", lambda _: [])
    monkeypatch.setattr(
        public_sites, "_stage_config_signature",
        lambda _root, cfg, stage, _year: {
            "jobs": _jobs_config_signature(cfg, stage)
        },
    )
    monkeypatch.setattr(
        public_sites, "_source_path",
        lambda _, source: Path(
            "epci.zip" if source == config.geography.epci_source
            else "passage.zip" if source == config.geography.passage_source
            else "contours.geojson"
        ),
    )
    monkeypatch.setattr(
        public_sites, "_read_epci_members", lambda *_: {"33001": "E"}
    )
    monkeypatch.setattr(
        public_sites, "_read_passage", lambda *_, **__: {"33001": "33001"}
    )
    from landgrid.jobs import ff_premises

    monkeypatch.setattr(
        ff_premises, "contours_table",
        lambda connection, path: contours_table(connection, path, tmp_path / "shared"),
    )
    for name in (
        "load_jobs_config", "load_origins_config", "load_pilot_config",
        "load_manifest", "_stage_config_signature", "_source_path",
        "_read_epci_members", "_read_passage",
    ):
        monkeypatch.setattr(ff_premises, name, getattr(public_sites, name))
    ff_premises.build_premises(2021, tmp_path)

    def unexpected_rebuild(*_args: object, **_kwargs: object) -> None:
        pytest.fail("the completed FF checkpoint should be reused")

    monkeypatch.setattr(public_sites, "stage_premises", unexpected_rebuild)
    output = public_sites.build_public_sites(2021, tmp_path)
    rows = duckdb.connect().execute("""
        SELECT job_group, osm_surface, ff_surface, sites, premises
        FROM read_parquet(?)
    """, [str(output)]).fetchall()
    assert rows == [("PZ", 300.0, 100.0, 2, 1)]
    report = directory / config.public_sites.report_pattern.format(year=2021)
    assert "<50" in report.read_text(encoding="utf-8")
    timestamp = output.stat().st_mtime_ns
    checkpoint = directory / config.public_sites.checkpoint_pattern.format(year=2021)
    legacy = json.loads(checkpoint.read_text(encoding="utf-8"))
    legacy["outputs"].update(_file_signatures([report], tmp_path))
    checkpoint.write_text(json.dumps(legacy), encoding="utf-8")
    report.write_text("changed report", encoding="utf-8")
    assert public_sites.build_public_sites(2021, tmp_path) == output
    assert output.stat().st_mtime_ns == timestamp
    config.construction.population_threshold += 1
    config.agriculture.farmyard_tag = "unrelated"
    (config_dir / "jobs.yaml").write_text("unrelated configuration change")
    assert public_sites.build_public_sites(2021, tmp_path) == output
    assert output.stat().st_mtime_ns == timestamp
    checkpoint = directory / config.public_sites.checkpoint_pattern.format(year=2021)
    saved = json.loads(checkpoint.read_text(encoding="utf-8"))
    saved["signature"]["version"] = 1
    checkpoint.write_text(json.dumps(saved), encoding="utf-8")

    assert public_sites.build_public_sites(2021, tmp_path) == output
    assert output.is_file()
    rebuilt = json.loads(checkpoint.read_text(encoding="utf-8"))
    assert rebuilt["signature"]["version"] == 3
