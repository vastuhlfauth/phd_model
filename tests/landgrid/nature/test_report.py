from __future__ import annotations

import json
from pathlib import Path

import duckdb
import pytest
from common.grid import cell_id
from landgrid.nature.config import load_nature_config
from landgrid.nature.report import (
    _create_core_origins,
    _destination_section,
    _file_signature,
    _population_statistics,
)

ROOT = Path(__file__).resolve().parents[3]


def test_population_statistics_uses_cell_centres_and_population_weights() -> None:
    con = duckdb.connect()
    con.execute("LOAD spatial")
    con.execute("CREATE TABLE origins (cell_id BIGINT, ind DOUBLE)")
    con.executemany(
        "INSERT INTO origins VALUES (?, ?)",
        [(cell_id(200, 200, 200), 10), (cell_id(200, 400, 200), 30),
         (cell_id(200, 1000, 200), 10)],
    )
    con.execute("CREATE TABLE destinations (cell_id BIGINT, class VARCHAR)")
    con.execute(
        "INSERT INTO destinations VALUES (?, 'forest')", [cell_id(200, 200, 200)]
    )
    con.execute("""
        CREATE TABLE _nature_department_communes AS
        SELECT ST_MakeEnvelope(0, 0, 2000, 2000) AS geom
    """)

    _create_core_origins(con, 200)
    stats = _population_statistics(con, "forest", 200, [500, 1000, 2000, 5000])

    assert stats["own"] == pytest.approx(0.2)
    assert stats["median_m"] == pytest.approx(200)
    assert stats["p75_m"] == pytest.approx(200)
    assert stats["p90_m"] == pytest.approx(800)
    assert stats["within"] == pytest.approx([0.8, 1, 1, 1])
    con.close()


def test_destination_report_reconciles_scopes_and_checks_checkpoint(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    config_directory = tmp_path / "config"
    config_directory.mkdir()
    for name in ("pilot.yaml", "services.yaml"):
        (config_directory / name).write_bytes((ROOT / "config" / name).read_bytes())
    config = load_nature_config(ROOT / "config" / "nature.yaml")
    contours = tmp_path / "contours.geojson"
    contours.touch()
    monkeypatch.setattr("acquire.manifest.load_manifest", lambda _: [])
    monkeypatch.setattr("landgrid.nature.pipeline._find_source", lambda *_: None)
    monkeypatch.setattr("landgrid.nature.pipeline._source_path", lambda *_: contours)

    def create_geometry(con: duckdb.DuckDBPyConnection, *_: object) -> None:
        con.execute("""
            CREATE TEMP TABLE _nature_department_communes AS
            SELECT ST_MakeEnvelope(0, 0, 1000, 1000) AS geom
        """)

    monkeypatch.setattr(
        "landgrid.nature.pipeline._create_services_geometry", create_geometry
    )
    con = duckdb.connect()
    for year in config.snapshots:
        child = tmp_path / config.cells_pattern.format(year=year, resolution=200)
        parent = tmp_path / config.cells_pattern.format(year=year, resolution=1000)
        report_data = tmp_path / config.cells_report_data_pattern.format(year=year)
        origin = tmp_path / f"data/interim/landgrid/origins_{year}_200m.parquet"
        child.parent.mkdir(parents=True, exist_ok=True)
        con.execute(
            "CREATE OR REPLACE TEMP TABLE cells (cell_id BIGINT, class VARCHAR)"
        )
        con.executemany(
            "INSERT INTO cells VALUES (?, ?)",
            [(cell_id(200, 200, 200), name) for name in config.class_tags
             if name != "sea_beach"]
            + [(cell_id(1200, 1200, 200), "forest")],
        )
        con.execute("COPY cells TO ? (FORMAT PARQUET)", [str(child)])
        con.execute(
            "CREATE OR REPLACE TEMP TABLE cells1 (cell_id BIGINT, class VARCHAR)"
        )
        con.executemany(
            "INSERT INTO cells1 VALUES (?, ?)",
            [(cell_id(200, 200, 1000), name) for name in config.class_tags
             if name != "sea_beach"]
            + [(cell_id(1200, 1200, 1000), "forest")],
        )
        con.execute("COPY cells1 TO ? (FORMAT PARQUET)", [str(parent)])
        con.execute("CREATE OR REPLACE TEMP TABLE origins (cell_id BIGINT, ind DOUBLE)")
        con.execute("INSERT INTO origins VALUES (?, 10)", [cell_id(200, 200, 200)])
        con.execute("COPY origins TO ? (FORMAT PARQUET)", [str(origin)])
        report_data.write_text(
            json.dumps({"year": year, "clip_line_lost": {"forest": 2}}),
            encoding="utf-8",
        )
        child.with_suffix(".json").write_text(json.dumps({
            "outputs": [_file_signature(path) for path in (child, parent, report_data)]
        }), encoding="utf-8")
    con.close()
    section = "\n".join(_destination_section(tmp_path, config))
    assert "| 2021 | 200 | core | forest | 1 |" in section
    assert "| 2021 | 200 | halo | forest | 2 |" in section
    assert "| 2023 | forest | 100.0% | 0 |" in section
    assert "| 2021 | 200 | halo | sea_beach | 0 |" in section
    assert "| 2023 | sea_beach | 0.0% | n/a | n/a | n/a |" in section
    assert "| 2021 | forest | 2 |" in section
    child.write_bytes(b"stale")
    with pytest.raises(ValueError, match="checkpoint is stale"):
        _destination_section(tmp_path, config)
