import duckdb
import numpy as np
import pytest
from landgrid.jobs.agriculture import (
    classify_farm_pieces,
    fit_farm_weights,
    merge_farm_pieces,
)


def test_horticulture_unions_all_three_tags_but_retains_source_areas() -> None:
    con = duckdb.connect()
    con.execute("LOAD spatial")
    con.execute("""
        CREATE TABLE farm_input_pieces AS
        SELECT 1 AS cell_id, 'a' AS commune, tags,
               ST_GeomFromText(wkt) AS geom
        FROM (VALUES
            (map {'landuse': 'greenhouse_horticulture'},
             'POLYGON ((0 0,10 0,10 10,0 10,0 0))'),
            (map {'landuse': 'plant_nursery'},
             'POLYGON ((5 0,15 0,15 10,5 10,5 0))'),
            (map {'building': 'greenhouse'},
             'POLYGON ((5 0,10 0,10 10,5 10,5 0))')
        ) v(tags, wkt)
    """)
    classify_farm_pieces(con, [
        ("landuse", "greenhouse_horticulture", "horticulture", 1),
        ("landuse", "plant_nursery", "horticulture", 1),
        ("building", "greenhouse", "horticulture", 1),
    ])
    merge_farm_pieces(con)
    assert con.sql("""
        SELECT source_tag, sum(ST_Area(geom))
        FROM farm_polygon_pieces GROUP BY source_tag ORDER BY source_tag
    """).fetchall() == [
        ("building=greenhouse", 50.0),
        ("landuse=greenhouse_horticulture", 100.0),
        ("landuse=plant_nursery", 100.0),
    ]
    assert con.sql("""
        SELECT kind, after_m2 FROM farm_merged_areas
    """).fetchall() == [("horticulture", 150.0)]


def test_farm_polygons_are_unioned_and_specific_type_wins() -> None:
    con = duckdb.connect()
    con.execute("LOAD spatial")
    con.execute("""
        CREATE TABLE farm_polygon_pieces AS
        SELECT 1 AS cell_id, 'a' AS commune, kind, priority,
               ST_GeomFromText(wkt) AS geom
        FROM (VALUES
            ('farmland', 2, 'POLYGON ((0 0,10 0,10 10,0 10,0 0))'),
            ('farmland', 2, 'POLYGON ((0 0,10 0,10 10,0 10,0 0))'),
            ('vineyard', 1, 'POLYGON ((5 0,15 0,15 10,5 10,5 0))')
        ) v(kind, priority, wkt)
    """)
    merge_farm_pieces(con)
    assert con.sql("""
        SELECT kind, before_m2, after_m2 FROM farm_merged_areas ORDER BY kind
    """).fetchall() == [("farmland", 200.0, 50.0), ("vineyard", 100.0, 100.0)]


def test_overlapping_equal_priority_types_are_not_silently_assigned() -> None:
    con = duckdb.connect()
    con.execute("LOAD spatial")
    con.execute("""
        CREATE TABLE farm_polygon_pieces AS
        SELECT 1 AS cell_id, 'a' AS commune, kind, 1 AS priority,
               ST_MakeEnvelope(0, 0, 10, 10) AS geom
        FROM (VALUES ('nursery'), ('greenhouse')) v(kind)
    """)
    with pytest.raises(ValueError, match="equal-priority"):
        merge_farm_pieces(con)


def test_leave_one_epci_out_fits_exclude_held_out_communes() -> None:
    areas = np.array([[1.0, 0.0], [0.0, 1.0], [1.0, 1.0]])
    jobs = np.array([2.0, 3.0, 10.0])
    fits, full = fit_farm_weights(areas, jobs, np.array(["a", "b", "c"]))

    np.testing.assert_allclose(fits["a"], [7.0, 3.0])
    np.testing.assert_allclose(fits["b"], [2.0, 8.0])
    np.testing.assert_allclose(fits["c"], [2.0, 3.0])
    np.testing.assert_allclose(full, [11.0 / 3.0, 14.0 / 3.0])


def test_fits_enforce_nonnegative_weights() -> None:
    areas = np.array([[1.0, 0.0], [0.0, 1.0], [1.0, 1.0]])
    jobs = np.array([0.0, 10.0, 0.0])
    fits, full = fit_farm_weights(areas, jobs, np.array(["a", "b", "c"]))

    assert all(np.all(fit >= 0) for fit in fits.values())
    np.testing.assert_allclose(full, [0.0, 5.0])


@pytest.mark.parametrize(
    ("areas", "jobs", "epcis"),
    [
        ([[1.0], [-1.0]], [1.0, 2.0], ["a", "b"]),
        ([[1.0], [2.0]], [1.0, float("nan")], ["a", "b"]),
        ([[1.0], [2.0]], [1.0, 2.0], ["a", "a"]),
    ],
)
def test_fits_reject_invalid_inputs(
    areas: list[list[float]], jobs: list[float], epcis: list[str]
) -> None:
    with pytest.raises(ValueError):
        fit_farm_weights(np.array(areas), np.array(jobs), np.array(epcis))
