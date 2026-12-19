from pathlib import Path

import duckdb
import numpy as np
import pytest
from landgrid.jobs.construction import (
    construction_features,
    fit_construction,
    materialize_fitted_key,
    stage_construction_sites,
)


def test_construction_sites_union_overlaps_and_clip_to_member_cells(
    tmp_path: Path,
) -> None:
    con = duckdb.connect()
    con.execute("LOAD spatial")
    con.execute("""
        CREATE TABLE site_contours AS
        SELECT commune, epci, ST_GeomFromText(wkt) AS geom FROM (VALUES
            ('A', 'E1', 'POLYGON ((0 0,200 0,200 200,0 200,0 0))'),
            ('B', 'E2', 'POLYGON ((200 0,400 0,400 200,200 200,200 0))'),
            ('C', NULL, 'POLYGON ((400 0,600 0,600 200,400 200,400 0))')
        ) v(commune, epci, wkt);
        CREATE TABLE source AS
        SELECT tags, geometry_type, ST_AsWKB(ST_GeomFromText(wkt)) AS geometry_wkb
        FROM (VALUES
            (map {'building': 'construction'}, 'POLYGON',
             'POLYGON ((100 0,300 0,300 100,100 100,100 0))'),
            (map {'landuse': 'construction'}, 'POLYGON',
             'POLYGON ((150 0,450 0,450 100,150 100,150 0))'),
            (map {'highway': 'construction'}, 'POLYGON',
             'POLYGON ((0 0,100 0,100 100,0 100,0 0))'),
            (map {'landuse': 'construction'}, 'LINESTRING',
             'LINESTRING (0 0,400 0)'),
            (map {'landuse': 'construction'}, 'GEOMETRYCOLLECTION',
             'GEOMETRYCOLLECTION (POLYGON ((0 100,50 100,50 200,0 200,0 100)), '
             || 'LINESTRING (0 0,400 0))')
        ) v(tags, geometry_type, wkt)
    """)
    osm = tmp_path / "osm.parquet"
    con.table("source").write_parquet(str(osm))

    stage_construction_sites(con, osm, 200, [("building", "construction"),
                                              ("landuse", "construction")])

    assert con.sql("""
        SELECT cell_id, commune, area_m2 FROM construction_sites ORDER BY commune
    """).fetchall() == [(0, "A", 15000.0), (1, "B", 20000.0)]


def test_population_threshold_uses_whole_cell_before_commune_split() -> None:
    con = duckdb.connect()
    con.execute("""
        CREATE TABLE origins AS SELECT * FROM (VALUES
            (1, 200.0), (2, 200.01), (3, 199.0)
        ) t(cell_id, ind);
        CREATE TABLE population AS SELECT * FROM (VALUES
            (1, 'A', 'E1', 200.0), (2, 'A', 'E1', 100.005),
            (2, 'B', 'E2', 100.005), (3, 'B', 'E2', 199.0)
        ) t(cell_id, commune, epci, individuals);
        CREATE TABLE typeact_key_weights(
            method VARCHAR, epci VARCHAR, sector VARCHAR, cell_id BIGINT,
            commune VARCHAR, weight DOUBLE
        );
        CREATE TABLE premises_all(
            cell_id BIGINT, commune VARCHAR, epci VARCHAR, weight DOUBLE
        );
    """)
    construction_features(con, 200)
    rows = con.sql("""
        SELECT cell_id, commune, weight FROM construction_dense_population
        ORDER BY cell_id, commune
    """).fetchall()
    assert [(cell, commune) for cell, commune, _ in rows] == [(2, "A"), (2, "B")]
    assert [float(weight) for _, _, weight in rows] == pytest.approx([100.005] * 2)


def test_construction_key_excludes_land_outside_french_contours(tmp_path: Path) -> None:
    con = duckdb.connect()
    con.execute("LOAD spatial")
    con.execute("""
        CREATE TABLE site_contours AS
        SELECT '01001' AS commune, 'E' AS epci,
               ST_MakeEnvelope(0, 0, 200, 200) AS geom;
        CREATE TABLE source AS
        SELECT map {'landuse': 'construction'} AS tags, 'POLYGON' AS geometry_type,
               ST_AsWKB(geom) AS geometry_wkb FROM (VALUES
            (ST_MakeEnvelope(180, 20, 250, 80)),
            (ST_MakeEnvelope(500, 20, 600, 80))
        ) v(geom)
    """)
    osm = tmp_path / "construction.parquet"
    con.table("source").write_parquet(str(osm))
    stage_construction_sites(con, osm, 200, [("landuse", "construction")])
    assert con.sql(
        "SELECT cell_id, commune, area_m2 FROM construction_sites"
    ).fetchall() == [(0, "01001", 1200.0)]


def test_nonnegative_fit_and_leave_one_epci_out() -> None:
    features = np.array([
        [1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0],
        [1.0, 1.0, 0.0], [0.0, 1.0, 1.0], [1.0, 0.0, 1.0],
    ])
    jobs = np.array([2.0, 3.0, 4.0, 5.0, 7.0, 6.0])
    epcis = np.array(["E1", "E1", "E2", "E2", "E3", "E3"])
    fits, full = fit_construction(features, jobs, epcis)
    assert full == pytest.approx([2.0, 3.0, 4.0])
    for coefficients in fits.values():
        assert coefficients == pytest.approx([2.0, 3.0, 4.0])
    changed = jobs.copy()
    changed[:2] += 100
    changed_fits, changed_full = fit_construction(features, changed, epcis)
    assert changed_fits["E1"] == pytest.approx(fits["E1"])
    assert not np.allclose(changed_full, full)
    assert all(np.all(coefficients >= 0) for coefficients in changed_fits.values())


def test_combination_features_use_typeact_and_all_professional_premises() -> None:
    con = duckdb.connect()
    con.execute("""
        CREATE TABLE origins AS SELECT 1 AS cell_id, 300.0 AS ind;
        CREATE TABLE population AS
            SELECT 1 AS cell_id, 'A' AS commune, 'E1' AS epci, 300.0 AS individuals;
        CREATE TABLE typeact_key_weights AS SELECT * FROM (VALUES
            ('typeact', 'E1', 'FZ', 1, 'A', 12.0),
            ('market', 'E1', 'FZ', 1, 'A', 7.0),
            ('typeact', 'E1', 'BE', 1, 'A', 20.0)
        ) t(method, epci, sector, cell_id, commune, weight);
        CREATE TABLE premises_all AS SELECT * FROM (VALUES
            (1, 'A', 'E1', 18.0), (2, 'B', 'E1', 6.0)
        ) t(cell_id, commune, epci, weight)
    """)
    construction_features(con, 200)
    assert con.sql("""
        SELECT cell_id, fz, premises, individuals
        FROM construction_features ORDER BY cell_id
    """).fetchall() == [(1, 12.0, 18.0, 300.0), (2, 0.0, 6.0, 0.0)]


def test_fitted_key_uses_held_out_coefficients_or_full_fit() -> None:
    con = duckdb.connect()
    con.execute("""
        CREATE TABLE construction_features AS SELECT * FROM (VALUES
            ('E1', 1, 'A', 1.0, 0.0, 0.0),
            ('E1', 2, 'B', 0.0, 1.0, 0.0),
            ('E2', 3, 'C', 0.0, 0.0, 1.0),
            ('E2', 4, 'D', 1.0, 1.0, 0.0),
            ('E3', 5, 'E', 0.0, 1.0, 1.0),
            ('E3', 6, 'F', 1.0, 0.0, 1.0)
        ) t(epci, cell_id, commune, fz, premises, individuals);
        CREATE TABLE commune_controls AS SELECT * FROM (VALUES
            ('E1', 'A', 'group', 'FZ', 102.0),
            ('E1', 'B', 'group', 'FZ', 103.0),
            ('E2', 'C', 'group', 'FZ', 4.0),
            ('E2', 'D', 'group', 'FZ', 5.0),
            ('E3', 'E', 'group', 'FZ', 7.0),
            ('E3', 'F', 'group', 'FZ', 6.0)
        ) t(epci, commune, classification, sector, jobs)
    """)
    folds, full = materialize_fitted_key(con, cross_validate=True)
    rows = con.sql("""
        SELECT cell_id, weight FROM construction_fitted_key ORDER BY cell_id
    """).fetchall()
    assert rows[0][1] == pytest.approx(2)
    assert rows[1][1] == pytest.approx(3)
    assert not np.allclose(folds["E1"], full)
    con.execute("DROP TABLE construction_fitted_key")
    materialize_fitted_key(con, cross_validate=False)
    actual = con.sql("""
        SELECT weight FROM construction_fitted_key WHERE cell_id=1
    """).fetchone()[0]
    assert actual == pytest.approx(full[0])
