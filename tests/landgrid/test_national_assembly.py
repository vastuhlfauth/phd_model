"""National assembly keeps core cells once and checks totals (synthetic)."""

from __future__ import annotations

from pathlib import Path

import duckdb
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
    assert "| 01 | 2 | 1 | 1 |" in report
    assert "| 02 | 1 | 2 | -1 |" in report
