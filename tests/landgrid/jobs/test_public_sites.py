import duckdb
import pytest
from landgrid.jobs.controls import load_jobs_config
from landgrid.jobs.public_sites import (
    classify_public_features,
    exclude_covered_premises,
    match_public_buildings,
)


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
    match_public_buildings(con)
    assert con.sql("""
        SELECT site_id, job_group, area_m2, floor_area_m2
        FROM public_building_shares ORDER BY site_id
    """).fetchall() == [(2, "PZ", 50, 100), (3, "OZ", 50, 100)]
    assert con.sql("""
        SELECT site_id FROM public_unmatched_sites ORDER BY site_id
    """).fetchall() == [(4,)]


def test_covered_ff_premises_are_excluded_from_combined_key() -> None:
    con = duckdb.connect()
    con.execute("LOAD spatial")
    con.execute("""
        CREATE TABLE public_building_shares AS
        SELECT ST_GeomFromText('POLYGON ((0 0,10 0,10 10,0 10,0 0))') AS geom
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
