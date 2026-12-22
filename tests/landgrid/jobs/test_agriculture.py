import hashlib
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
from landgrid.jobs.controls import (
    _file_signatures,
    _jobs_config_signature,
    load_jobs_config,
)


def test_farm_collection_retains_only_polygon_area(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    con = duckdb.connect()
    con.execute("LOAD spatial")
    con.execute("""
        CREATE TABLE site_contours AS
        SELECT '33001' AS commune, '33' AS department, 'E' AS epci,
               ST_MakeEnvelope(0, 0, 200, 200) AS geom;
        CREATE TABLE source AS
        SELECT 'relation' AS osm_kind, id AS osm_id,
               map {'landuse': 'farmland'} AS tags,
               true AS is_agricultural_land, false AS is_farm_building,
               'GEOMETRYCOLLECTION' AS geometry_type,
               ST_AsWKB(ST_GeomFromText(wkt)) AS geometry_wkb
        FROM (VALUES
            (1, 'GEOMETRYCOLLECTION (POLYGON ((10 10,110 10,110 110,10 110,10 10)), '
                || 'LINESTRING (0 0,200 200))'),
            (2, 'GEOMETRYCOLLECTION (LINESTRING (0 0,200 200))')
        ) v(id, wkt)
    """)
    osm = tmp_path / "osm.parquet"
    con.table("source").write_parquet(str(osm))

    agriculture._stage_farm_features(con, osm, 200, load_jobs_config())

    assert "Staged farm OSM features in" in caplog.text
    assert "Clipped farms to communes in" in caplog.text
    assert "Clipped farms to cells in" in caplog.text
    assert "Merged farm pieces in" in caplog.text
    assert "Aggregated farm cells in" in caplog.text
    assert con.sql(
        "SELECT sum(farmland_m2) FROM farm_land_cells"
    ).fetchone()[0] == 10000
    assert con.sql("SELECT count(*) FROM farm_osm_features").fetchone()[0] == 1


def test_farm_key_excludes_land_outside_french_contours(tmp_path: Path) -> None:
    con = duckdb.connect()
    con.execute("LOAD spatial")
    con.execute("""
        CREATE TABLE site_contours AS
        SELECT '01001' AS commune, '01' AS department, 'E' AS epci,
               ST_MakeEnvelope(0, 0, 200, 200) AS geom;
        CREATE TABLE source AS
        SELECT 'way' AS osm_kind, id AS osm_id, map {'landuse': 'farmland'} AS tags,
               true AS is_agricultural_land, false AS is_farm_building,
               'POLYGON' AS geometry_type, ST_AsWKB(geom) AS geometry_wkb
        FROM (VALUES
            (1, ST_MakeEnvelope(180, 20, 250, 80)),
            (2, ST_MakeEnvelope(500, 20, 600, 80))
        ) v(id, geom)
    """)
    osm = tmp_path / "farm.parquet"
    con.table("source").write_parquet(str(osm))
    agriculture._stage_farm_features(con, osm, 200, load_jobs_config())
    assert con.sql(
        "SELECT cell_id, commune, farmland_m2 FROM farm_land_cells"
    ).fetchall() == [(0, "01001", 1200.0)]


def test_farm_change_report_compares_nested_cells(tmp_path: Path) -> None:
    from landgrid.jobs.agriculture_audit import compare_year

    con = duckdb.connect()
    before_land = tmp_path / "before_land.parquet"
    after_land = tmp_path / "after_land.parquet"
    before_jobs = tmp_path / "before_jobs.parquet"
    after_jobs = tmp_path / "after_jobs.parquet"
    for path, farmland in ((before_land, 10000), (after_land, 20000)):
        con.sql(f"""
            SELECT '33001' AS commune, 0.0 AS horticulture_m2, 0.0 AS orchard_m2,
                   0.0 AS vineyard_m2, {farmland}.0 AS farmland_m2,
                   0.0 AS meadow_m2, 0.0 AS farmyard_m2, 0.0 AS farm_building_m2
        """).write_parquet(str(path))
    for path, cell in ((before_jobs, 0), (after_jobs, 1)):
        con.sql(f"SELECT {cell} AS cell_id, 10.0 AS jobs").write_parquet(str(path))

    areas, shares = compare_year(
        con, before_land, after_land, before_jobs, after_jobs, "33", 200, 1000, 1e-9
    )
    assert areas["farmland"] == pytest.approx((1, 2))
    assert shares == pytest.approx((1, 0))
    con.sql("SELECT 1 AS cell_id, 11.0 AS jobs").write_parquet(str(after_jobs))
    with pytest.raises(ValueError, match="totals differ"):
        compare_year(
            con, before_land, after_land, before_jobs, after_jobs,
            "33", 200, 1000, 1e-9,
        )


def test_farm_audit_captures_before_rebuild_and_reports_after(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from landgrid.jobs import agriculture_audit
    from landgrid.jobs.controls import _file_signatures

    directory = tmp_path / "products"
    directory.mkdir()
    land = directory / "land_2021.parquet"
    jobs = directory / "jobs_2021.parquet"
    land_checkpoint = directory / "land_2021.json"
    jobs_checkpoint = directory / "jobs_2021.json"
    config = SimpleNamespace(
        report=SimpleNamespace(
            output_directory="products", conservation_relative_tolerance=1e-9
        ),
        premises=SimpleNamespace(vintages={2021: 2022}),
        agriculture=SimpleNamespace(
            output_pattern="land_{year}.parquet",
            checkpoint_pattern="land_{year}.json",
        ),
    )
    settings = SimpleNamespace(
        output_pattern="jobs_{year}.parquet", checkpoint_pattern="jobs_{year}.json",
        validation_pattern="validation_{year}.md",
    )
    monkeypatch.setattr(agriculture_audit, "load_jobs_config", lambda _: config)
    monkeypatch.setattr(agriculture_audit, "_allocation_config", lambda _: settings)
    monkeypatch.setattr(agriculture_audit, "_check_farm_source", lambda *_: None)
    monkeypatch.setattr(
        agriculture_audit, "load_origins_config",
        lambda _: SimpleNamespace(
            downscale=SimpleNamespace(cell_resolution_m=200),
            validation=SimpleNamespace(eurostat_resolution_m=1000),
        ),
    )
    monkeypatch.setattr(
        agriculture_audit, "load_pilot_config",
        lambda _: SimpleNamespace(department="33"),
    )
    con = duckdb.connect()

    def write_products(area: int, cell: int, revision: bool) -> None:
        con.sql(f"""
            SELECT '33001' AS commune, 0.0 AS horticulture_m2, 0.0 AS orchard_m2,
                   0.0 AS vineyard_m2, {area}.0 AS farmland_m2,
                   0.0 AS meadow_m2, 0.0 AS farmyard_m2, 0.0 AS farm_building_m2
        """).write_parquet(str(land))
        con.sql(f"SELECT {cell} AS cell_id, 10.0 AS jobs").write_parquet(str(jobs))
        land_checkpoint.write_text(json.dumps({
            "signature": {"config": {"polygon_collection_revision": 1} if revision
                          else {}},
            "outputs": _file_signatures([land], tmp_path),
        }))
        jobs_checkpoint.write_text(json.dumps({
            "signature": {
                "inputs": _file_signatures([land, land_checkpoint], tmp_path)
            },
            "choice_provenance": {"applied": True},
            "outputs": _file_signatures([jobs], tmp_path),
        }))

    write_products(10000, 0, False)
    arguments = ["--root", str(tmp_path), "--baseline-dir", "baseline"]
    assert agriculture_audit.main([*arguments, "--capture"]) == 0
    with pytest.raises(FileExistsError):
        agriculture_audit.main([*arguments, "--capture"])
    write_products(20000, 1, True)
    assert agriculture_audit.main([*arguments, "--report", "comparison.md"]) == 0
    report = (tmp_path / "comparison.md").read_text(encoding="utf-8")
    assert "| farmland | 1.00 | 2.00 |" in report
    assert "Moved jobs, 200 m: 100.00%" in report
    assert "Moved jobs, 1000 m: 0.00%" in report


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


def test_fit_includes_individuals_as_an_extra_regressor() -> None:
    features = np.array([
        [1.0, 0.0, 1.0],
        [0.0, 1.0, 1.0],
        [1.0, 1.0, 0.0],
        [2.0, 0.0, 0.0],
    ])
    jobs = np.array([6.0, 7.0, 5.0, 4.0])
    epcis = np.array(["a", "b", "c", "d"])

    fits, full = fit_farm_weights(features, jobs, epcis)

    np.testing.assert_allclose(full, [2.0, 3.0, 4.0])
    for coefficients in fits.values():
        np.testing.assert_allclose(coefficients, full)


def test_agriculture_comparison_and_final_fit_conserve_controls() -> None:
    con = duckdb.connect()
    con.execute("""
        CREATE TABLE controls AS SELECT * FROM (VALUES
            ('E1', 'AZ', 100.0), ('E2', 'AZ', 200.0), ('E3', 'AZ', 300.0)
        ) v(epci, sector, jobs);
        CREATE TABLE commune_controls AS SELECT * FROM (VALUES
            ('A', 'E1', 'group', 'AZ', 100.0),
            ('B', 'E2', 'group', 'AZ', 200.0),
            ('C', 'E3', 'group', 'AZ', 300.0)
        ) v(commune, epci, classification, sector, jobs);
        CREATE TABLE farm_land AS SELECT * FROM (VALUES
            (1, 'A', 'E1', 10000.0, 0.0, 0.0, 0.0, 0.0, 5.0, 5.0),
            (2, 'B', 'E2', 0.0, 10000.0, 0.0, 0.0, 0.0, 0.0, 0.0),
            (3, 'C', 'E3', 10000.0, 10000.0, 0.0, 0.0, 0.0, 0.0, 0.0)
        ) v(cell_id, commune, epci, horticulture_m2, orchard_m2, vineyard_m2,
            farmland_m2, meadow_m2, farmyard_m2, farm_building_m2);
        CREATE TABLE premises AS SELECT 1 cell_id, 'A' commune, 'E1' epci,
            'AZ' job_group, 1.0 weight;
        CREATE TABLE premises_all AS SELECT * FROM (VALUES
            (1, 'A', 'E1', 1.0), (2, 'B', 'E2', 1.0)
        ) v(cell_id, commune, epci, weight);
        CREATE TABLE population AS SELECT * FROM (VALUES
            (1, 'A', 'E1', 1.0), (2, 'B', 'E2', 1.0),
            (3, 'C', 'E3', 1.0)
        ) v(cell_id, commune, epci, individuals)
    """)
    fits = agriculture.allocate_farm_keys(con, 1e-9, cross_validate=True)
    np.testing.assert_allclose(fits.land, [100, 200, 0, 0, 0], atol=1e-9)
    np.testing.assert_allclose(fits.land_by_epci["E3"], [100, 200, 0, 0, 0], atol=1e-9)
    assert con.sql("""
        SELECT method, epci, fallback FROM allocation_fallbacks
        WHERE method IN ('farmyard', 'ff_group') AND epci IN ('E2', 'E3')
        ORDER BY method, epci
    """).fetchall() == [
        ("farmyard", "E2", "all premises"),
        ("farmyard", "E3", "individuals"),
        ("ff_group", "E2", "all premises"),
        ("ff_group", "E3", "individuals"),
    ]
    assert con.sql("""
        SELECT count(*) FROM allocation_fallbacks
        WHERE method='fitted_land_individuals'
    """).fetchone()[0] == 3
    assert con.sql("""
        SELECT count(*) FROM (
            SELECT method, epci, sum(jobs) jobs FROM allocated GROUP BY ALL
        ) a JOIN controls c USING (epci)
        WHERE abs(a.jobs-c.jobs)>1e-9
    """).fetchone()[0] == 0


def test_land_individual_key_uses_population_only_cells_and_conserves() -> None:
    con = duckdb.connect()
    con.execute("""
        CREATE TABLE controls AS SELECT * FROM (VALUES
            ('E1', 'AZ', 40.0), ('E2', 'AZ', 50.0), ('E3', 'AZ', 60.0),
            ('E4', 'AZ', 70.0), ('E5', 'AZ', 80.0), ('E6', 'AZ', 60.0)
        ) v(epci, sector, jobs);
        CREATE TABLE commune_controls AS SELECT * FROM (VALUES
            ('C1', 'E1', 'group', 'AZ', 40.0),
            ('C2', 'E2', 'group', 'AZ', 50.0),
            ('C3', 'E3', 'group', 'AZ', 60.0),
            ('C4', 'E4', 'group', 'AZ', 70.0),
            ('C5', 'E5', 'group', 'AZ', 80.0),
            ('C6', 'E6', 'group', 'AZ', 60.0)
        ) v(commune, epci, classification, sector, jobs);
        CREATE TABLE farm_land AS SELECT * FROM (VALUES
            (1, 'C1', 'E1', 10000.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0),
            (2, 'C2', 'E2', 0.0, 10000.0, 0.0, 0.0, 0.0, 0.0, 0.0),
            (3, 'C3', 'E3', 0.0, 0.0, 10000.0, 0.0, 0.0, 0.0, 0.0),
            (4, 'C4', 'E4', 0.0, 0.0, 0.0, 10000.0, 0.0, 0.0, 0.0),
            (5, 'C5', 'E5', 0.0, 0.0, 0.0, 0.0, 10000.0, 0.0, 0.0)
        ) v(cell_id, commune, epci, horticulture_m2, orchard_m2, vineyard_m2,
            farmland_m2, meadow_m2, farmyard_m2, farm_building_m2);
        CREATE TABLE premises AS SELECT cell_id, commune, epci, 'AZ' job_group,
            1.0 weight FROM farm_land;
        CREATE TABLE premises_all AS SELECT cell_id, commune, epci, 1.0 weight
            FROM farm_land
            UNION ALL SELECT 6, 'C6', 'E6', 1.0;
        CREATE TABLE population AS SELECT * FROM (VALUES
            (1, 'C1', 'E1', 1.0), (2, 'C2', 'E2', 1.0),
            (3, 'C3', 'E3', 1.0), (4, 'C4', 'E4', 1.0),
            (5, 'C5', 'E5', 1.0), (6, 'C6', 'E6', 2.0)
        ) v(cell_id, commune, epci, individuals)
    """)

    fits = agriculture.allocate_farm_keys(con, 1e-9, cross_validate=False)

    np.testing.assert_allclose(
        fits.land_individuals, [10, 20, 30, 40, 50, 30], atol=1e-9
    )
    assert con.sql("""
        SELECT weight FROM farm_weights
        WHERE method='fitted_land_individuals' AND cell_id=6
    """).fetchone()[0] == pytest.approx(60.0)
    assert con.sql("""
        SELECT sum(jobs) FROM allocated
        WHERE method='fitted_land_individuals' AND epci='E6'
    """).fetchone()[0] == pytest.approx(60.0)


def test_agriculture_choice_and_cli_dispatch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from landgrid.jobs import allocate

    scores = {
        "AZ": {
            method: ([0.1, 0.3] if method == "fitted_land" else [0.4, 0.4])
            for method in agriculture.FARM_METHODS
        }
    }
    choice = allocate._choice_payload(scores, agriculture.FARM_METHODS)
    assert choice["chosen_methods"] == {"AZ": "fitted_land"}
    calls = []

    def build(
        year: int, root: Path, *, use_choice: bool,
        national_controls: Path | None = None,
    ) -> Path:
        calls.append((year, use_choice))
        return root

    monkeypatch.setattr(agriculture, "build_farm_allocation", build)
    monkeypatch.setattr(agriculture, "build_farm_choice", lambda root: root)
    monkeypatch.setattr(allocate, "load_jobs_config", lambda _: load_jobs_config())
    assert allocate.main([
        "--root", str(tmp_path), "--year", "2021", "--groups", "AZ", "--ignore-choice"
    ]) == 0
    assert allocate.main([
        "--root", str(tmp_path), "--year", "2023", "--groups", "AZ"
    ]) == 0
    assert allocate.main(["--root", str(tmp_path), "--choose", "--groups", "AZ"]) == 0
    assert calls == [(2021, False), (2023, True)]


def test_two_year_farm_workflow_and_full_fit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import shutil

    import pyarrow as pa
    import pyarrow.parquet as pq
    from landgrid.jobs import allocate

    config = load_jobs_config()
    directory = tmp_path / config.report.output_directory
    directory.mkdir(parents=True)
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    shutil.copyfile(
        Path("config") / "jobs_agriculture.yaml", config_dir / "jobs_agriculture.yaml"
    )
    for name in ("contours.geojson", "passage.zip"):
        (tmp_path / name).write_bytes(b"synthetic")

    def parquet(name: str, rows: list[dict]) -> None:
        pq.write_table(pa.Table.from_pylist(rows), directory / name)

    members = [(f"C{i}", f"E{(i - 1) // 2 + 1}") for i in range(1, 7)]
    jobs = [100.0, 0.0, 0.0, 100.0, 70.0, 30.0]
    land = [{
        "cell_id": i, "commune": commune,
        "horticulture_m2": 10000.0 if i % 2 else 0.0,
        "orchard_m2": 10000.0 if i % 2 == 0 else 0.0,
        "vineyard_m2": 0.0, "farmland_m2": 0.0, "meadow_m2": 0.0,
        "farmyard_m2": 0.0, "farm_building_m2": 0.0,
    } for i, (commune, _) in enumerate(members, 1)]
    land.append({**land[0], "cell_id": 99, "commune": "outside"})
    for year, vintage in ((2021, 2022), (2023, 2024)):
        parquet(f"origins_{year}_200m.parquet", [
            {"cell_id": i, "ind": 100.0} for i in range(1, 7)
        ])
        parquet(f"ff_cell_communes_{vintage}.parquet", [
            {"cell_id": i, "idcom": commune, "main_residences": 1}
            for i, (commune, _) in enumerate(members, 1)
        ])
        (directory / f"ff_cells_{vintage}.json").write_text(
            json.dumps({"cog": {"source_year": vintage}}), encoding="utf-8"
        )
        parquet(f"jobs_farm_land_{year}.parquet", land)
        parquet(f"jobs_ff_premises_{year}.parquet", [
            {"cell_id": i, "commune": commune, "job_group": "AZ", "weight": 1.0}
            for i, (commune, _) in enumerate(members, 1)
        ])
        parquet(f"jobs_ff_premises_{year}_all.parquet", [
            {"cell_id": i, "commune": commune, "weight": 1.0}
            for i, (commune, _) in enumerate(members, 1)
        ])
        refs = [
            {"commune": commune, "epci": epci, "classification": classification,
             "sector": sector, "jobs": jobs[i - 1]}
            for i, (commune, epci) in enumerate(members, 1)
            for classification, sector in (("group", "AZ"), ("NA5", "NA5:AZ"))
        ]
        parquet(f"jobs_controls_{year}_commune.parquet", refs)
        parquet(f"jobs_controls_{year}_epci.parquet", [
            {"epci": epci, "sector": "AZ", "classification": "group", "jobs": 100.0}
            for epci in ("E1", "E2", "E3")
        ])
        for name in (
            f"jobs_ff_premises_{year}_summary.json",
            f"jobs_farm_land_{year}_checkpoint.json",
        ):
            (directory / name).write_text("{}", encoding="utf-8")
    choice_path = directory / config.market.choice_file
    choice_path.write_text(json.dumps({
        "years": [2021, 2023],
        "chosen_methods": dict.fromkeys(config.market.groups, "market"),
        "dissimilarity": {}, "mean_dissimilarity": {}, "margin_to_next": {},
    }), encoding="utf-8")
    monkeypatch.setattr(agriculture, "load_jobs_config", lambda _: config)
    monkeypatch.setattr(agriculture, "load_manifest", lambda _: [])
    monkeypatch.setattr(agriculture, "_check_premises_source", lambda *_: None)
    monkeypatch.setattr(agriculture, "_check_farm_source", lambda *_: None)
    monkeypatch.setattr(agriculture, "load_origins_config", lambda _: SimpleNamespace(
        cog_arrondissements={},
        report=SimpleNamespace(
            output_directory=config.report.output_directory,
            ff_cell_communes_pattern="ff_cell_communes_{vintage}.parquet",
            metadata_pattern="ff_cells_{vintage}.json",
        ),
        downscale=SimpleNamespace(
            output_pattern="origins_{year}_200m.parquet", cell_resolution_m=200,
        ),
    ))
    monkeypatch.setattr(agriculture, "_source_path", lambda _, source: Path(
        "contours.geojson" if source == config.market.contours_source else "passage.zip"
    ))
    def stage_population(con, *_):
        con.execute("CREATE TABLE passage(native VARCHAR, commune VARCHAR)")
        con.executemany(
            "INSERT INTO passage VALUES (?, ?)",
            [(commune, commune) for commune, _ in members],
        )
        con.execute("CREATE TABLE centres(cell_id BIGINT, commune VARCHAR)")
        allocate.split_population(con, config.report.conservation_relative_tolerance)

    monkeypatch.setattr(
        "landgrid.jobs.national_keys._stage_population_geography", stage_population
    )
    monkeypatch.setattr(
        "landgrid.jobs.controls._stage_config_signature", lambda *_: {"synthetic": True}
    )
    monkeypatch.setattr(
        agriculture, "_stage_config_signature", lambda *_: {"synthetic": True}
    )
    for year in (2021, 2023):
        agriculture.build_farm_allocation(year, tmp_path, use_choice=False)
    scores = json.loads(
        (directory / "jobs_2021_agriculture_scores.json").read_text(encoding="utf-8")
    )
    assert scores["scores"]["AZ"]["fitted_land"] == pytest.approx(170 / 300)
    assert "fitted_land_individuals" in scores["scores"]["AZ"]
    assert scores["scores"]["AZ"]["equal_land"] == pytest.approx(120 / 300)
    assert "Farm-land rows outside selected EPCI: <50" in (
        directory / "jobs_2021_agriculture_validation.md"
    ).read_text(encoding="utf-8")
    agriculture.build_farm_choice(tmp_path)
    assert "Choice AZ:" in capsys.readouterr().out
    choice = json.loads(choice_path.read_text(encoding="utf-8"))
    assert choice["chosen_methods"]["AZ"] == "equal_land"
    assert all(
        choice["chosen_methods"][group] == "market" for group in config.market.groups
    )
    legacy_choice = dict(choice)
    legacy_choice.pop("agriculture_config_signatures")
    choice_path.write_text(json.dumps(legacy_choice), encoding="utf-8")
    with pytest.raises(ValueError, match="agriculture choice is missing or invalid"):
        agriculture.build_farm_allocation(2021, tmp_path)
    choice["chosen_methods"]["AZ"] = "fitted_land"
    choice_path.write_text(json.dumps(choice), encoding="utf-8")
    before = (directory / "jobs_2021_agriculture_scores.json").read_bytes()
    result = agriculture.build_farm_allocation(2021, tmp_path)
    allocation_report = directory / "jobs_2021_agriculture_validation.md"
    allocation_checkpoint = directory / "jobs_2021_agriculture_checkpoint.json"
    original_allocation_report = allocation_report.read_text(encoding="utf-8")
    legacy_allocation = json.loads(allocation_checkpoint.read_text(encoding="utf-8"))
    legacy_allocation["outputs"].update(_file_signatures([allocation_report], tmp_path))
    allocation_checkpoint.write_text(json.dumps(legacy_allocation), encoding="utf-8")
    allocation_report.write_text("changed allocation report", encoding="utf-8")
    allocation_time = result.stat().st_mtime_ns
    agriculture.build_farm_allocation(2021, tmp_path)
    assert result.stat().st_mtime_ns == allocation_time
    allocation_report.write_text(original_allocation_report, encoding="utf-8")
    farm_checkpoint = json.loads(
        (directory / "jobs_2021_agriculture_checkpoint.json").read_text(
            encoding="utf-8"
        )
    )
    farm_provenance = farm_checkpoint["choice_provenance"]
    assert farm_provenance["methods_by_group"] == {"AZ": "fitted_land"}
    assert farm_provenance["sha256"] == hashlib.sha256(
        choice_path.read_bytes()
    ).hexdigest()
    values = duckdb.connect().execute(
        "SELECT cell_id, sum(jobs) FROM read_parquet(?) GROUP BY cell_id "
        "ORDER BY cell_id",
        [str(result)],
    ).fetchall()
    assert dict(values)[1] == pytest.approx(170 / 300 * 100)
    assert dict(values)[2] == pytest.approx(130 / 300 * 100)
    assert 99 not in dict(values)
    assert (directory / "jobs_2021_agriculture_scores.json").read_bytes() == before
    assert "Final all-EPCI fit validation" in (
        directory / "jobs_2021_agriculture_validation.md"
    ).read_text(encoding="utf-8")
    choice["chosen_methods"]["AZ"] = "fitted_land_individuals"
    choice_path.write_text(json.dumps(choice), encoding="utf-8")
    result = agriculture.build_farm_allocation(2021, tmp_path)
    allocations = duckdb.connect().execute(
        "SELECT cell_id, jobs FROM read_parquet(?)", [str(result)]
    ).fetchall()
    assert allocations
    assert "Fitted land and individuals weights" in (
        directory / "jobs_2021_agriculture_validation.md"
    ).read_text(encoding="utf-8")
    assert sum(jobs for _, jobs in allocations) == pytest.approx(300.0)
    timestamp = result.stat().st_mtime_ns
    choice["chosen_methods"]["OZ"] = "all premises"
    choice_path.write_text(json.dumps(choice), encoding="utf-8")
    agriculture.build_farm_allocation(2021, tmp_path)
    assert result.stat().st_mtime_ns == timestamp
    score = directory / "jobs_2023_agriculture_scores.json"
    score.write_bytes(score.read_bytes() + b" ")
    with pytest.raises(ValueError, match="scores changed"):
        agriculture.build_farm_allocation(2021, tmp_path)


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
        }, {
            "type": "Feature",
            "properties": {"code": "33002", "departement": "33"},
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
        agriculture, "_stage_config_signature",
        lambda _root, cfg, stage, _year: {"jobs": _jobs_config_signature(cfg, stage)},
    )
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
    agriculture._check_farm_source(tmp_path, config, 2021)
    config.public_sites.levels_max -= 1
    config.construction.population_threshold += 1
    (config_dir / "jobs.yaml").write_text("unrelated configuration change")
    agriculture._check_farm_source(tmp_path, config, 2021)
    timestamp = output.stat().st_mtime_ns
    checkpoint = directory / config.agriculture.checkpoint_pattern.format(year=2021)
    legacy = json.loads(checkpoint.read_text(encoding="utf-8"))
    legacy["outputs"].update(_file_signatures([report], tmp_path))
    checkpoint.write_text(json.dumps(legacy), encoding="utf-8")
    report.write_text("changed report", encoding="utf-8")
    agriculture._check_farm_source(tmp_path, config, 2021)
    agriculture.build_farm_land(2021, tmp_path)
    assert output.stat().st_mtime_ns == timestamp
    checkpoint = directory / config.agriculture.checkpoint_pattern.format(year=2021)
    saved = json.loads(checkpoint.read_text(encoding="utf-8"))
    saved["signature"] = "legacy whole-file hash"
    checkpoint.write_text(json.dumps(saved), encoding="utf-8")
    with pytest.raises(ValueError, match="farm land.*stale"):
        agriculture._check_farm_source(tmp_path, config, 2021)
    agriculture.build_farm_land(2021, tmp_path)
    osm_path.write_bytes(osm_path.read_bytes() + b"changed")
    with pytest.raises(ValueError, match="farm land.*stale"):
        agriculture._check_farm_source(tmp_path, config, 2021)
