import json
import shutil
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import duckdb
import pytest
import yaml
from common.areas import _link_directory
from common.grid import cell_id
from landgrid.services.bpe import (
    _build_tiles,
    _covers,
    _create_populated_communes,
    _load_selected,
    _service_membership,
    aggregate_services,
    place_services,
    reconcile_counts,
    run,
)
from landgrid.services.code_list import ServiceGroups, load_config
from landgrid.services.shared import load_data


def test_tiled_membership_equals_polygon_covers() -> None:
    con = duckdb.connect()
    con.execute("LOAD spatial")
    # Concave polygon with a hole, spanning several 10 km tiles.
    con.execute("""
        CREATE TABLE area AS SELECT ST_GeomFromText(
            'POLYGON((0 0, 35000 0, 35000 12000, 15000 12000, 15000 31000,
                      0 31000, 0 0),
                     (3000 3000, 9000 3000, 9000 9000, 3000 9000, 3000 3000))') AS geom
    """)
    _build_tiles(con, "t", "area")
    con.execute("""
        CREATE TABLE pts AS
        SELECT i, (hash(i) % 40000) - 2000.0 AS x,
               (hash(i * 7919) % 36000) - 2000.0 AS y FROM range(5000) r(i)
        UNION ALL SELECT 1000000 + k, k * 5000.0, 10000.0 FROM range(8) r(k)
    """)
    differences = con.execute(f"""
        SELECT count(*) FROM pts, area
        WHERE {_covers("t", "x", "y")} <> ST_Covers(geom, ST_Point(x, y))
    """).fetchone()[0]
    inside = con.execute(f"SELECT count(*) FROM pts WHERE {_covers('t', 'x', 'y')}")
    assert differences == 0
    assert 0 < inside.fetchone()[0] < 5008


def test_selected_bpe_is_shared_and_invalidated(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    import landgrid.services.bpe as bpe

    root = tmp_path
    (root / "config").mkdir()
    (root / "packages" / "landgrid" / "services").mkdir(parents=True)
    (root / "config" / "services.yaml").write_text("config", encoding="utf-8")
    (root / "packages" / "landgrid" / "services" / "shared.py").write_text(
        "code", encoding="utf-8"
    )
    source = root / "bpe.csv"
    source.write_text("source", encoding="utf-8")
    config = load_config(Path("config") / "services.yaml")
    calls = []

    def fake_load(connection, files, vintages):
        calls.append(1)
        connection.execute(
            """
            CREATE TEMP TABLE bpe2021 AS
            SELECT * FROM (VALUES ('C101', 42), ('C102', 84)) t(TYPEQU, amount)
            """
        )

    monkeypatch.setattr(bpe, "load_data", fake_load)
    for code, expected in (("C101", 42), ("C102", 84), ("C101", 42)):
        with duckdb.connect() as con:
            con.execute(
                "CREATE TEMP TABLE service_codes AS SELECT ? code, '2021' vintage",
                [code],
            )
            _load_selected(con, root, config, {"2021": {"data": source}}, 2021, "2021")
            assert con.execute("SELECT amount FROM bpe2021").fetchone()[0] == expected
    assert calls == [1, 1]
    assert len(list(
        (root / "data" / "interim" / "landgrid" / "shared").glob("*.parquet")
    )) == 2
    source.write_text("changed source", encoding="utf-8")
    with duckdb.connect() as con:
        con.execute(
            "CREATE TEMP TABLE service_codes AS SELECT 'C101' code, '2021' vintage"
        )
        _load_selected(con, root, config, {"2021": {"data": source}}, 2021, "2021")
    assert calls == [1, 1, 1]


def test_two_areas_serialize_shared_bpe_build(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    import landgrid.services.bpe as bpe

    roots = [tmp_path / "area1", tmp_path / "area2"]
    relative_files = (
        Path("config") / "services.yaml",
        Path("packages") / "landgrid" / "services" / "shared.py",
        Path("bpe.csv"),
    )
    for relative in relative_files:
        target = roots[0] / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("fixture", encoding="utf-8")
        (roots[1] / relative).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(target, roots[1] / relative)
    shared = roots[0] / "data" / "interim" / "landgrid" / "shared"
    shared.mkdir(parents=True)
    _link_directory(roots[1] / "data" / "interim" / "landgrid" / "shared", shared)
    calls = []

    def fake_load(connection, files, vintages):
        calls.append(1)
        time.sleep(0.2)
        connection.execute("CREATE TEMP TABLE bpe2021 AS SELECT 'C101' TYPEQU")

    monkeypatch.setattr(bpe, "load_data", fake_load)
    config = load_config(Path("config") / "services.yaml")

    def worker(root):
        with duckdb.connect() as con:
            con.execute(
                "CREATE TEMP TABLE service_codes AS SELECT 'C101' code, '2021' vintage"
            )
            _load_selected(con, root, config, {"2021": {"data": root / "bpe.csv"}},
                           2021, "2021")
            return con.execute("SELECT count(*) FROM bpe2021").fetchone()[0]

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert list(pool.map(worker, roots)) == [1, 1]
    assert calls == [1]


def _connection() -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()
    con.execute("LOAD spatial")
    return con


def test_populated_communes_uses_boundary_and_tie_breaks() -> None:
    con = _connection()
    con.execute("""
        CREATE TABLE communes AS
        SELECT '33001' AS code, '33' AS departement,
               ST_MakeEnvelope(4000000, 3000000, 4000500, 3000500) AS geom
        UNION ALL
        SELECT '33002', '33',
               ST_MakeEnvelope(4000500, 3000000, 4001000, 3000500)
        UNION ALL
        SELECT '24001', '24',
               ST_MakeEnvelope(4001000, 3000000, 4001500, 3000500);
        CREATE TABLE origins(cell_id BIGINT, ind DOUBLE)
    """)
    boundary = cell_id(3000100, 4000500, 200)
    smaller = cell_id(3000100, 4000100, 200)
    for cell in (boundary, smaller, cell_id(3000100, 4001100, 200)):
        con.execute("INSERT INTO origins VALUES (?, 100)", [cell])

    _create_populated_communes(con, "33", 200)

    assert con.execute(
        "SELECT code, cell_id FROM populated_communes ORDER BY code"
    ).fetchall() == [("33001", smaller), ("33002", boundary)]


def test_populated_communes_rejects_invalid_origins() -> None:
    con = _connection()
    con.execute("""
        CREATE TABLE communes AS
        SELECT '33001' code, '33' departement,
               ST_MakeEnvelope(0, 0, 1000, 1000) geom;
        CREATE TABLE origins(cell_id BIGINT, ind DOUBLE);
        INSERT INTO origins VALUES (-1, 10)
    """)
    with pytest.raises(ValueError, match="invalid origin"):
        _create_populated_communes(con, "33", 200)


def test_service_membership_handles_boundaries_and_missing_points() -> None:
    con = _connection()
    con.execute("""
        CREATE TABLE pilot_halo AS
        SELECT ST_MakeEnvelope(0, 0, 20000, 20000) AS geom;
        CREATE TABLE pilot_department AS
        SELECT ST_MakeEnvelope(0, 0, 10000, 10000) AS geom;
        CREATE TABLE service_placed AS
        SELECT 1 AS source_id, ST_Point(30000, 0) AS original_point,
               ST_Point(10000, 10000) AS final_point
        UNION ALL SELECT 2, ST_Point(20000, 20000), NULL
        UNION ALL SELECT 3, NULL, ST_Point(15000, 15000)
    """)
    _build_tiles(con, "service_halo", "pilot_halo")
    _build_tiles(con, "service_department", "pilot_department")
    _service_membership(con)
    assert con.execute("""
        SELECT source_id, original_halo, final_halo, final_core
        FROM service_membership ORDER BY source_id
    """).fetchall() == [
        (1, False, True, True),
        (2, True, False, False),
        (3, False, True, False),
    ]


@pytest.mark.parametrize("vintage,year", [("2021", 2021), ("2025", 2023)])
def test_synthetic_files_location_and_nesting(
    tmp_path: Path, vintage: str, year: int
) -> None:
    con = _connection()
    con.execute("""
        CREATE TABLE source AS
        SELECT '33' AS DEP, '33001' AS DEPCOM, 'C201' AS TYPEQU,
               4000050.0 AS east, 3000050.0 AS north, 'Bonne' AS quality,
               '< 100' AS precision
        UNION ALL SELECT '33', '33001', 'C201', 4000250, 3000050,
                         'Mauvaise', '>= 500'
        UNION ALL SELECT '33', '33001', 'C201', NULL, NULL,
                         'Non géolocalisé', '_U'
        UNION ALL SELECT '24', '24001', 'C201', 4001250, 3000050,
                         'Mauvaise', '>= 500'
        UNION ALL SELECT '33', '33999', 'C201', NULL, NULL,
                         'Non géolocalisé', '_U'
        UNION ALL SELECT '75', '75056', 'C201', 4200000, 3200000,
                         'Bonne', '< 100'
    """)
    con.execute("""
        CREATE TABLE input2021 AS
        SELECT 2021 AS AN, DEP, DEPCOM, TYPEQU,
               ST_X(p) AS LAMBERT_X, ST_Y(p) AS LAMBERT_Y,
               quality AS QUALITE_XY
        FROM (SELECT *, ST_Transform(ST_Point(east, north), 'EPSG:3035',
                                    'EPSG:2154', always_xy := true) AS p
              FROM source)
    """)
    con.execute("""
        CREATE TABLE input2025 AS
        SELECT '2025' AS AN, DEP, DEPCOM, TYPEQU,
               east AS LAMBERT_X, north AS LAMBERT_Y,
               quality AS QUALITE_XY, '11' AS QUALITE_GEOLOC,
               precision AS TR_DIST_PRECISION,
               CASE WHEN DEP = '75' THEN '2154' ELSE '3035' END AS EPSG
        FROM source
        UNION ALL SELECT '2025', '33', '33001', 'C201', 4000051, 3000051,
                         'M', '11', '< 100', '3035'
        UNION ALL SELECT '2025', '33', '33001', 'C201', 4000052, 3000052,
                         '_U', '_Z', '_Z', '3035'
        UNION ALL SELECT '2025', '33', '33001', 'C201', 4000053, 3000053,
                         '_U', '_U', '_U', '3035'
    """)
    csv = tmp_path / "bpe2021.csv"
    parquet = tmp_path / "bpe2025.parquet"
    con.execute("COPY input2021 TO ? (HEADER, DELIMITER ',')", [str(csv)])
    con.execute("COPY input2025 TO ? (FORMAT PARQUET)", [str(parquet)])
    load_data(con, {"2021": {"data": csv}, "2025": {"data": parquet}})
    con.execute("""
        CREATE TABLE service_codes(vintage VARCHAR, code VARCHAR, group_name VARCHAR);
        INSERT INTO service_codes VALUES
            ('2021', 'C201', 'Lower secondary'),
            ('2025', 'C201', 'Lower secondary');
        CREATE TABLE communes AS
        SELECT '33001' AS code, '33' AS departement,
               ST_MakeEnvelope(4000000, 3000000, 4001000, 3001000) AS geom
        UNION ALL
        SELECT '24001', '24',
               ST_MakeEnvelope(4001000, 3000000, 4002000, 3001000);
        CREATE TABLE pilot_department AS SELECT geom FROM communes WHERE code = '33001';
        CREATE TABLE pilot_halo AS
        SELECT ST_MakeEnvelope(3999000, 2999000, 4003000, 3002000) AS geom;
        CREATE TABLE origins(cell_id BIGINT, ind DOUBLE);
    """)
    populated = cell_id(3000250, 4000450, 200)
    con.execute("INSERT INTO origins VALUES (?, 100)", [populated])
    con.execute("INSERT INTO origins VALUES (?, 200)", [cell_id(3000250, 4001250, 200)])
    place_services(con, vintage, year, "33", 200, 1000)
    rows = con.execute("""
        SELECT DEPCOM, placement_method, cell_id_200m, inside_core
        FROM service_points ORDER BY DEPCOM, placement_method
    """).fetchall()
    expected = 4 if vintage == "2021" else 7
    assert len(rows) == expected
    assert ("33001", "coordinates", cell_id(3000050, 4000050, 200), True) in rows
    assert sum(r[1] == "population" and r[2] == populated for r in rows) == 2
    assert any(r[0] == "24001" and r[1] == "commune" and not r[3] for r in rows)
    assert con.execute(
        "SELECT count(*) FROM service_candidates WHERE DEPCOM = '75056'"
    ).fetchone()[0] == 0
    assert con.execute("SELECT code FROM populated_communes").fetchall() == [
        ("33001",)
    ]
    if vintage == "2025":
        assert sum(r[1] == "source coordinates, precision not given" for r in rows) == 2
        assert sum(r[1] == "coordinates" for r in rows) == 2
    assert con.execute("SELECT count(*) FROM service_dropped").fetchone()[0] == 1
    aggregate_services(con, year, "baseline")
    assert con.execute("SELECT sum(count) FROM services_200m").fetchone()[0] == expected
    assert con.execute("SELECT sum(count) FROM services_1km").fetchone()[0] == expected
    for north, east, parent in con.execute(
        "SELECT y, x, cell_id_1km FROM service_points"
    ).fetchall():
        assert parent == cell_id(north, east, 1000)


def test_reconciliation_separate_terms_balance() -> None:
    con = duckdb.connect()
    con.execute("""
        CREATE TABLE reconciliation_input(
            group_name VARCHAR, area VARCHAR, baseline BOOLEAN, retained BOOLEAN,
            missing_coordinates BOOLEAN, dropped BOOLEAN
        );
        INSERT INTO reconciliation_input VALUES
            ('g', 'core', true, true, false, false),
            ('g', 'core', false, true, true, false),
            ('g', 'core', true, false, false, true),
            ('g', 'core', true, false, false, false),
            ('g', 'core', false, true, false, false)
    """)
    reconcile_counts(con)
    assert con.execute("""
        SELECT baseline, added_unlocated, dropped, moved_in, moved_out, retained
        FROM service_reconciliation
    """).fetchone() == (3, 1, 1, 1, 1, 3)


def test_group_config_rejects_overlap_and_unknown_codes() -> None:
    valid = {
        "school": {"k": 1, "codes": {"2021": ["C201"], "2025": ["C201"]}},
        "sports": {"k": 3, "codes": {"2021": ["F101"], "2025": ["F101"]}},
    }
    labels = {
        "2021": {"C201": "school", "F101": "sport"},
        "2025": {"C201": "school", "F101": "sport"},
    }
    ServiceGroups.model_validate({"groups": valid}).validate_codes(labels)
    overlap = dict(valid)
    overlap["sports"] = {"k": 3, "codes": {"2021": ["C201"], "2025": ["F101"]}}
    with pytest.raises(ValueError, match="overlap"):
        ServiceGroups.model_validate({"groups": overlap})
    labels["2021"].pop("F101")
    with pytest.raises(ValueError, match="nomenclature"):
        ServiceGroups.model_validate({"groups": valid}).validate_codes(labels)


def test_configured_section_73_group_examples() -> None:
    config = load_config(
        Path(__file__).resolve().parents[3] / "config" / "services.yaml"
    )
    assert len(config.groups) == 17
    assert config.groups["Primary school"].codes["2021"] == [
        "C101",
        "C102",
        "C104",
        "C105",
    ]
    assert config.groups["Primary school"].codes["2025"] == ["C107", "C108", "C109"]
    assert config.groups["General practitioner"].codes["2021"] == ["D201"]
    assert config.groups["General practitioner"].codes["2025"] == ["D265"]
    assert config.groups["General practitioner"].k == config.groups["Sports"].k == 3
    assert config.groups["Restaurants"].k == 5
    assert "B103" not in config.groups["Large food stores"].codes["2021"]
    assert "B103" not in config.groups["Large food stores"].codes["2025"]


def test_end_to_end_and_checkpoint_with_synthetic_inputs(tmp_path: Path) -> None:
    config_dir = tmp_path / "config"
    data = tmp_path / "synthetic"
    interim = tmp_path / "interim"
    for path in (config_dir, data, interim):
        path.mkdir()
    package = tmp_path / "packages" / "landgrid" / "services"
    package.mkdir(parents=True)
    for name in ("bpe.py", "shared.py", "code_list.py"):
        (package / name).write_text("fixture", encoding="utf-8")
    config = {
        "states": {2021: "2021", 2023: "2025"},
        "coordinate_system": "EPSG:3035",
        "resolutions_m": [200, 1000],
        "scenario": "baseline",
        "origin_pattern": "interim/origins_{year}.parquet",
        "points_pattern": "interim/points_{year}.parquet",
        "cells_pattern": "interim/cells_{year}_{resolution}.parquet",
        "report": "report.md",
        "reference_counts": "synthetic/counts.csv",
        "checkpoint_pattern": "interim/checkpoint_{year}.json",
        "input_checkpoint_pattern": "interim/input_{year}.parquet",
        "input_checkpoint_metadata_pattern": "interim/input_{year}.json",
        "report_data_pattern": "interim/report_{year}.json",
        "log_directory": "logs",
        "log_suppression_threshold": 0,
        "groups": {"school": {"k": 1, "codes": {"2021": ["C201"], "2025": ["C201"]}}},
    }
    (config_dir / "services.yaml").write_text(yaml.safe_dump(config), encoding="utf-8")
    (config_dir / "pilot.yaml").write_text(
        yaml.safe_dump(
            {"department": "33", "halo_km": 50, "paths": {"interim": "interim"}}
        ),
        encoding="utf-8",
    )
    sources = {
        "bpe-data-2021": "synthetic/2021.csv",
        "bpe-varmod-2021": "synthetic/varmod.csv",
        "contours-2021": "synthetic/communes.geojson",
        "bpe-2025": "synthetic/2025.parquet",
        "bpe-varmod-2025": "synthetic/varmod.csv",
        "bpe-typequ-2025": "synthetic/typequ.csv",
        "contours-2026": "synthetic/communes.geojson",
    }
    (config_dir / "sources.yaml").write_text(
        yaml.safe_dump(
            {
                "sources": [
                    {"id": key, "local_path": value} for key, value in sources.items()
                ]
            }
        ),
        encoding="utf-8",
    )
    (data / "varmod.csv").write_text(
        "COD_VAR,COD_MOD,LIB_MOD\nTYPEQU,C201,school\n", encoding="utf-8"
    )
    (data / "typequ.csv").write_text("TYPEQU,LIB\nC201,school\n", encoding="utf-8")
    (data / "counts.csv").write_text(
        "vintage,area,level,group,equipment_count\n"
        "2021,Gironde,group,school,2\n2021,halo,group,school,1\n"
        "2025,core,group,school,2\n2025,halo_50km,group,school,1\n",
        encoding="utf-8",
    )
    con = _connection()
    geometry = con.execute("""
        SELECT ST_AsGeoJSON(ST_Transform(
            ST_MakeEnvelope(4000000, 3000000, 4001000, 3001000),
            'EPSG:3035', 'EPSG:4326', always_xy := true))
    """).fetchone()[0]
    (data / "communes.geojson").write_text(
        json.dumps(
            {
                "type": "FeatureCollection",
                "features": [
                    {
                        "type": "Feature",
                        "properties": {"code": "33001", "departement": "33"},
                        "geometry": json.loads(geometry),
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    con.execute("""
        CREATE TABLE source AS
        SELECT '33' AS DEP, '33001' AS DEPCOM, 'C201' AS TYPEQU,
               ST_Transform(ST_Point(4000050, 3000050), 'EPSG:3035',
                            'EPSG:2154', always_xy := true) AS p
        UNION ALL SELECT '33', '33001', 'C201', NULL
    """)
    con.execute(
        """
        COPY (SELECT 2021 AS AN, DEP, DEPCOM, TYPEQU, ST_X(p) AS LAMBERT_X,
                     ST_Y(p) AS LAMBERT_Y,
                     CASE WHEN p IS NULL THEN 'Non geolocalise' ELSE 'Bonne' END
                         AS QUALITE_XY FROM source)
        TO ? (HEADER, DELIMITER ',')
    """,
        [str(data / "2021.csv")],
    )
    con.execute(
        """
        COPY (SELECT '2025' AS AN, DEP, DEPCOM, TYPEQU, ST_X(p) AS LAMBERT_X,
                     ST_Y(p) AS LAMBERT_Y, 'B' AS QUALITE_XY,
                     '11' AS QUALITE_GEOLOC,
                     CASE WHEN p IS NULL THEN '_U' ELSE '_Z' END AS TR_DIST_PRECISION,
                     '2154' AS EPSG FROM source)
        TO ? (FORMAT PARQUET)
    """,
        [str(data / "2025.parquet")],
    )
    con.execute("CREATE TABLE origins(cell_id BIGINT, ind DOUBLE)")
    con.execute("INSERT INTO origins VALUES (?, 100)", [cell_id(3000250, 4000450, 200)])
    for year in (2021, 2023):
        con.execute(
            "COPY origins TO ? (FORMAT PARQUET)",
            [str(interim / f"origins_{year}.parquet")],
        )
        run(tmp_path, year)
        log_path = next((tmp_path / "logs").glob(f"*_services_{year}.log"))
        assert "Services stage place-services elapsed" in log_path.read_text(
            encoding="utf-8"
        )
        points = con.execute(
            "SELECT count(*) FROM read_parquet(?)",
            [str(interim / f"points_{year}.parquet")],
        ).fetchone()[0]
        assert points == 2
        point_rows = con.execute(
            'SELECT vintage, "group" FROM read_parquet(?)',
            [str(interim / f"points_{year}.parquet")],
        ).fetchall()
        assert point_rows == [(config["states"][year], "school")] * 2
        result = json.loads(
            (interim / f"report_{year}.json").read_text(encoding="utf-8")
        )
        assert all(
            row[2] + row[3] - row[4] + row[5] - row[6] == row[7]
            for row in result["reconciliation"]
        )
    output = interim / "points_2023.parquet"
    modified = output.stat().st_mtime_ns
    run(tmp_path, 2023)
    assert output.stat().st_mtime_ns == modified
    report = (tmp_path / "report.md").read_text(encoding="utf-8")
    assert "BPE 2021" in report and "BPE 2025" in report
    counts = data / "counts.csv"
    counts.write_text(
        counts.read_text(encoding="utf-8").replace(
            "2025,core,group,school,2", "2025,core,group,school,3"
        ),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="published BPE group counts"):
        run(tmp_path, 2023)
    assert output.stat().st_mtime_ns == modified
