"""National assembly keeps core cells once and checks totals (synthetic)."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import duckdb
import pytest
from landgrid import destinations
from landgrid import national_assembly as na

INTERIM = Path("data/interim/landgrid")


def _write(connection: duckdb.DuckDBPyConnection, path: Path, query: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    connection.execute(f"COPY ({query}) TO '{path.as_posix()}' (FORMAT PARQUET)")


def _fixture(root: Path) -> None:
    connection = duckdb.connect()
    for code, core, halo in (("01", 1, 2), ("02", 2, 1)):
        base = root / "data" / "areas" / f"d{code}" / INTERIM
        _write(connection, base / "destinations_2021.parquet", f"""
            SELECT 2021 AS year, 's' AS scenario, 200 AS res, c AS cell_id,
                   c = {core} AS inside_core FROM (VALUES (1), (2)) t(c)""")
        _write(connection, base / "origins_2021_200m.parquet", """
            SELECT c AS cell_id, c AS natural_cell_id, 10.0 AS ind, 4.0 AS men,
                   100.0 AS ind_snv FROM (VALUES (1), (2)) t(c)""")
        _write(connection, base / "filosofi_2021_natural.parquet", """
            SELECT 'a' || c AS idcar_nat, 10.0 AS ind, 4.0 AS men,
                   100.0 AS ind_snv FROM (VALUES (1), (2)) t(c)""")
        _write(connection, base / "jobs_2021_200m.parquet", f"""
            SELECT c AS cell_id, {halo}.0 AS jobs FROM (VALUES (1), (2)) t(c)""")
        _write(connection, base / "jobs_controls_2021_commune.parquet", f"""
            SELECT '{code}001' AS commune, 'NA5' AS classification, 'x' AS sector,
                   {core}.0 AS jobs""")


def test_core_cells_appear_once_and_totals_match(tmp_path: Path) -> None:
    _fixture(tmp_path)
    connection = duckdb.connect()
    out = tmp_path / "out"
    rows = na.assemble_layer(connection, tmp_path, 2021, "origins_200m", out)
    assert rows == 2
    assert na.duplicate_cells(connection, out / "origins_200m.parquet") == 0
    natural = na.area_files(tmp_path, "filosofi_2021_natural", 2021)
    checks = na.origins_totals_check(
        connection, out / "origins_200m.parquet", natural
    )
    assert checks[0][1:] == (20.0, 20.0, 0.0)
    assert na.outside_natural_cells(connection, out / "origins_200m.parquet") == (
        0,
        0.0,
    )


def test_suppress_hides_small_counts() -> None:
    assert na.suppress(49) == "<50"
    assert na.suppress(0) == "0"
    assert na.suppress(1234) == "1,234"


def test_main_writes_report_with_jobs_check(tmp_path: Path) -> None:
    _fixture(tmp_path)
    assert na.main(["--state", "2021", "--root", str(tmp_path)]) == 0
    report = (tmp_path / "docs/data/national_landgrid_check.md").read_text("utf-8")
    assert "| 01 | 3 | 1 | 2 |" in report
    assert "| 02 | 3 | 2 | 1 |" in report
    assert "| National | 6 | 3 | 3 |" in report


@pytest.mark.parametrize("with_one_destination", [False, True])
def test_selected_layers_without_complete_destinations(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, with_one_destination: bool
) -> None:
    con = duckdb.connect()
    con.execute("LOAD spatial")
    con.execute("""
        CREATE TABLE contours AS
        SELECT department AS departement,
               ST_Transform(ST_MakeEnvelope(x, 2999000, x + 1000, 3002000),
                            'EPSG:3035', 'EPSG:4326', always_xy := true) AS geom
        FROM (VALUES ('01', 4000000), ('02', 4001000)) t(department, x)
    """)
    monkeypatch.setattr(destinations, "contours_table", lambda *_: "contours")
    monkeypatch.setattr(na, "open_connection", lambda: con)
    monkeypatch.setattr(
        destinations, "load_config", lambda *_: SimpleNamespace(contours_source="c")
    )
    monkeypatch.setattr(na, "load_manifest", lambda *_: [])
    monkeypatch.setattr(na, "_find_source", lambda *_: object())
    monkeypatch.setattr(na, "_source_path", lambda *_: tmp_path / "contours")
    for code in ("01", "02"):
        base = tmp_path / "data" / "areas" / f"d{code}" / INTERIM
        for suffix, first, second in (
            ("200m", 1500020000, 1500020005),
            ("1km", 300004000, 300004001),
        ):
            _write(con, base / f"origins_2021_{suffix}.parquet", f"""
                SELECT c AS cell_id, c AS natural_cell_id, 10.0 AS ind,
                       4.0 AS men, 100.0 AS ind_snv
                FROM (VALUES ({first}), ({second})) t(c)""")
            social_suffix = "1000m" if suffix == "1km" else suffix
            _write(con, base / f"social_2021_{social_suffix}.parquet", f"""
                SELECT c AS cell_id, 1 AS count
                FROM (VALUES ({first}), ({second})) t(c)""")
        _write(con, base / "filosofi_2021_natural.parquet", """
            SELECT 'a' || c AS idcar_nat, 10.0 AS ind, 4.0 AS men,
                   100.0 AS ind_snv FROM (VALUES (1), (2)) t(c)""")
        if code == "01" and with_one_destination:
            _write(con, base / "destinations_2021.parquet", """
                SELECT res, cell_id, inside_core FROM (VALUES
                    (200, 1500020000, true), (200, 1500020005, false),
                    (1000, 300004000, true), (1000, 300004001, false)
                ) t(res, cell_id, inside_core)""")
    layers = "origins_200m,origins_1km,social_200m,social_1km"
    assert na.main([
        "--state", "2021", "--root", str(tmp_path),
        "--layers", layers,
    ]) == 0
    out = tmp_path / "data" / "base" / "national" / "2021"
    assert {p.stem for p in out.glob("*.parquet")} == set(layers.split(","))
    for name in layers.split(","):
        path = out / f"{name}.parquet"
        assert na.duplicate_cells(con, path) == 0
        assert con.execute(
            "SELECT department, count(*) FROM read_parquet(?) GROUP BY department "
            "ORDER BY department", [str(path)]
        ).fetchall() == [("01", 1), ("02", 1)]
    report = (tmp_path / "docs" / "data" / "national_landgrid_check.md").read_text(
        encoding="utf-8"
    )
    assert "Origins against Filosofi 2021" in report
    assert "| individuals | 20 | 20 | 0 |" in report


def test_selected_layer_missing_in_one_area_fails(tmp_path: Path) -> None:
    _fixture(tmp_path)
    missing = (
        tmp_path / "data" / "areas" / "d02" / INTERIM / "origins_2021_200m.parquet"
    )
    missing.unlink()
    with pytest.raises(ValueError, match="origins_200m.*d02"):
        na.main(["--state", "2021", "--root", str(tmp_path),
                 "--layers", "origins_200m"])


def test_unknown_layer_fails(tmp_path: Path) -> None:
    with pytest.raises(SystemExit) as exc:
        na.main(["--state", "2021", "--root", str(tmp_path), "--layers", "unknown"])
    assert exc.value.code == 2


def test_existing_destinations_do_not_cover_all_origin_cells(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    con = duckdb.connect()
    con.execute("LOAD spatial")
    con.execute("""
        CREATE TABLE contours AS
        SELECT '01' AS departement,
            ST_Transform(ST_MakeEnvelope(4000000, 2999000, 4001000, 3001000),
                         'EPSG:3035', 'EPSG:4326', always_xy := true) AS geom
    """)
    monkeypatch.setattr(destinations, "contours_table", lambda *_: "contours")
    base = tmp_path / "data" / "areas" / "d01" / INTERIM
    _write(con, base / "destinations_2021.parquet", """
        SELECT 200 AS res, 1500020000 AS cell_id, true AS inside_core""")
    _write(con, base / "origins_2021_200m.parquet", """
        SELECT c AS cell_id FROM (VALUES (1500020000), (1500020001)) t(c)""")
    rows = na.assemble_layer(
        con, tmp_path, 2021, "origins_200m", tmp_path / "out", tmp_path / "contours"
    )
    assert rows == 2


@pytest.mark.parametrize(
    ("layer", "cells"),
    [
        ("jobs_200m", (1500020000, 1500020005, 1500020010)),
        ("jobs_1km", (300004000, 300004001, 300004002)),
    ],
)
def test_jobs_sum_area_contributions_and_keep_outside_centres(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, layer: str, cells: tuple[int, ...],
) -> None:
    con = duckdb.connect()
    con.execute("LOAD spatial")
    con.execute("""
        CREATE TABLE contours AS
        SELECT department AS departement,
            ST_Transform(ST_MakeEnvelope(x,2999000,x+1000,3001000),
                         'EPSG:3035','EPSG:4326',true) AS geom
        FROM (VALUES ('01',4000000),('02',4001000)) t(department,x)
    """)
    monkeypatch.setattr(destinations, "contours_table", lambda *_: "contours")
    for code, values in (
        ("01", f"({cells[0]},2.0,1.0),({cells[1]},3.0,2.0),"
               f"({cells[2]},5.0,4.0)"),
        ("02", f"({cells[1]},7.0,6.0),({cells[2]},11.0,10.0)"),
    ):
        base = tmp_path / "data" / "areas" / f"d{code}" / INTERIM
        _write(con, base / f"jobs_2021_{layer.removeprefix('jobs_')}.parquet", f"""
            SELECT * FROM (VALUES {values}) t(cell_id,jobs,jobs_az)""")
    out = tmp_path / "out"
    assert na.assemble_layer(
        con, tmp_path, 2021, layer, out, tmp_path / "contours"
    ) == 3
    assert con.execute(
        "SELECT cell_id,department,jobs,jobs_az FROM read_parquet(?) ORDER BY cell_id",
        [str(out / f"{layer}.parquet")],
    ).fetchall() == [
        (cells[0], "01", 2.0, 1.0),
        (cells[1], "02", 10.0, 8.0),
        (cells[2], "02", 16.0, 14.0),
    ]


def test_outside_services_use_nearest_available_area_per_group(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    con = duckdb.connect()
    con.execute("LOAD spatial")
    con.execute("""
        CREATE TABLE contours AS
        SELECT department AS departement,
            ST_Transform(ST_MakeEnvelope(x,2999000,x+1000,3001000),
                         'EPSG:3035','EPSG:4326',true) AS geom
        FROM (VALUES ('01',4000000),('02',4001000)) t(department,x)
    """)
    monkeypatch.setattr(destinations, "contours_table", lambda *_: "contours")
    for code, values in (
        ("01", "('a',100),('b',200)"),
        ("02", "('a',300)"),
    ):
        base = tmp_path / "data" / "areas" / f"d{code}" / INTERIM
        _write(con, base / "services_2021_200m.parquet", f"""
            SELECT 1500020010 AS cell_id, g AS "group", n AS "count"
            FROM (VALUES {values}) t(g,n)""")
    out = tmp_path / "out"
    assert na.assemble_layer(
        con, tmp_path, 2021, "services_200m", out, tmp_path / "contours"
    ) == 2
    assert con.execute(
        'SELECT "group",department,"count" FROM read_parquet(?) ORDER BY "group"',
        [str(out / "services_200m.parquet")],
    ).fetchall() == [("a", "02", 300), ("b", "01", 200)]
    assert con.sql("SELECT fallback_rows FROM _assembly_stats").fetchone() == (1,)


def test_outside_destinations_use_nearest_area_without_merging(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    con = duckdb.connect()
    con.execute("LOAD spatial")
    con.execute("""
        CREATE TABLE contours AS
        SELECT department AS departement,
            ST_Transform(ST_MakeEnvelope(x,2999000,x+1000,3001000),
                         'EPSG:3035','EPSG:4326',true) AS geom
        FROM (VALUES ('01',4000000),('02',4001000)) t(department,x)
    """)
    monkeypatch.setattr(destinations, "contours_table", lambda *_: "contours")
    for code, flags in (("01", 1), ("02", 2)):
        base = tmp_path / "data" / "areas" / f"d{code}" / INTERIM
        _write(con, base / "destinations_2021.parquet", f"""
            SELECT 2021 AS year, 's' AS scenario, 200 AS res,
                   1500020010 AS cell_id, {flags} AS flags, false AS inside_core""")
    out = tmp_path / "out"
    assert na.assemble_layer(
        con, tmp_path, 2021, "destinations", out, tmp_path / "contours"
    ) == 1
    assert con.execute(
        "SELECT department, flags FROM read_parquet(?)",
        [str(out / "destinations.parquet")],
    ).fetchall() == [("02", 2)]
