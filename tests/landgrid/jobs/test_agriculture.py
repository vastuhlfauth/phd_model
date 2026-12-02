import json
from pathlib import Path
from types import SimpleNamespace

import duckdb
import landgrid.jobs.agriculture as agriculture
import numpy as np
import pytest
from landgrid.jobs.agriculture import (
    classify_farm_pieces,
    fit_farm_weights,
    merge_farm_pieces,
)
from landgrid.jobs.controls import load_jobs_config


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


def test_build_farm_land_from_osm_features_to_cell_table(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = load_jobs_config()
    directory = tmp_path / config.report.output_directory
    directory.mkdir(parents=True)
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    for name in ("jobs.yaml", "origins.yaml", "pilot.yaml", "sources.yaml"):
        (config_dir / name).write_text("synthetic", encoding="utf-8")
    epci = tmp_path / "epci.zip"
    epci.write_text("synthetic", encoding="utf-8")
    contours_path = tmp_path / "contours.geojson"
    connection = duckdb.connect()
    connection.execute("LOAD spatial")
    contour_wgs84 = json.loads(connection.execute("""
        SELECT ST_AsGeoJSON(ST_Transform(ST_GeomFromText(?),
                                         'EPSG:3035', 'EPSG:4326', true))
    """, [
        "POLYGON ((900 1900,1200 1900,1200 2200,900 2200,900 1900))"
    ]).fetchone()[0])
    contours_path.write_text(json.dumps({
        "type": "FeatureCollection",
        "features": [{
            "type": "Feature",
            "properties": {"code": "33001", "departement": "33"},
            "geometry": contour_wgs84,
        }],
    }), encoding="utf-8")
    osm_path = directory / "osm_jobs_2022.parquet"
    connection.execute("""
        COPY (
            SELECT 'way' AS osm_kind, osm_id, tags,
                   is_agricultural_land, is_farm_building,
                   ST_GeometryType(ST_GeomFromText(wkt)) AS geometry_type,
                   ST_AsWKB(ST_GeomFromText(wkt)) AS geometry_wkb
            FROM (VALUES
              (1, map {'landuse': 'greenhouse_horticulture'},
               'POLYGON ((950 1950,1010 1950,1010 2050,950 2050,950 1950))',
               true, false),
              (2, map {'landuse': 'plant_nursery'},
               'POLYGON ((990 1950,1050 1950,1050 2050,990 2050,990 1950))',
               true, false),
              (3, map {'landuse': 'vineyard'},
               'POLYGON ((1020 1950,1070 1950,1070 2050,1020 2050,1020 1950))',
               true, false),
              (4, map {'landuse': 'farmland'},
               'POLYGON ((1000 1950,1100 1950,1100 2050,1000 2050,1000 1950))',
               true, false),
              (5, map {'landuse': 'farmyard'},
               'POLYGON ((900 1900,950 1900,950 1950,900 1950,900 1900))',
               true, false),
              (6, map {'building': 'barn'},
               'POLYGON ((940 1940,960 1940,960 1960,940 1960,940 1940))',
               false, true)
            ) features(osm_id, tags, wkt, is_agricultural_land, is_farm_building)
        ) TO ? (FORMAT PARQUET)
    """, [str(osm_path)])
    connection.close()

    monkeypatch.setattr(agriculture, "load_jobs_config", lambda _: config)
    monkeypatch.setattr(
        agriculture,
        "load_origins_config",
        lambda _: SimpleNamespace(
            downscale=SimpleNamespace(cell_resolution_m=200)
        ),
    )
    monkeypatch.setattr(
        agriculture,
        "load_pilot_config",
        lambda _: SimpleNamespace(department="33"),
    )
    monkeypatch.setattr(agriculture, "load_manifest", lambda _: [])
    monkeypatch.setattr(
        agriculture,
        "_source_path",
        lambda _sources, source: (
            epci if source == config.geography.epci_source else contours_path
        ),
    )
    monkeypatch.setattr(
        agriculture,
        "_read_epci_members",
        lambda *_args: {"33001": "E"},
    )

    output = agriculture.build_farm_land(2021, tmp_path)
    result = duckdb.connect().execute("""
        SELECT count(*), count(DISTINCT commune),
               sum(horticulture_m2), sum(vineyard_m2), sum(farmland_m2),
               sum(farmyard_m2), sum(farm_building_m2)
        FROM read_parquet(?)
    """, [str(output)]).fetchone()
    assert result[0:2] == (4, 1)
    np.testing.assert_allclose(result[2:], [10000, 2000, 3000, 2500, 400])
    report = directory / config.agriculture.report_pattern.format(year=2021)
    report_text = report.read_text(encoding="utf-8")
    assert "greenhouse_horticulture" in report_text
    assert "plant_nursery" in report_text
    assert "Before merging" in report_text
    assert "farm_building" in report_text
    type_rows = {
        row.split("|")[2].strip(): [
            float(value.strip().replace(",", ""))
            for value in row.split("|")[3:5]
        ]
        for row in report_text.splitlines()
        if row.startswith("| 33 |")
        and row.split("|")[2].strip() in {
            "horticulture", "vineyard", "farmland",
        }
    }
    assert type_rows["horticulture"] == pytest.approx([12000, 10000], abs=0.1)
    assert type_rows["vineyard"] == pytest.approx([5000, 2000], abs=0.1)
    assert type_rows["farmland"] == pytest.approx([10000, 3000], abs=0.1)
    assert "| 33 | `landuse=greenhouse_horticulture` |" in report_text
    assert "| 33 | `landuse=plant_nursery` |" in report_text
