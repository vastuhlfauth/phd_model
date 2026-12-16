from pathlib import Path

import duckdb
import pytest
import yaml
from common.area_compare import compare_files
from common.areas import (
    metropolitan_departments,
    prepare_area,
    resolve_area,
)


def test_metropolitan_departments_has_96_with_corsica():
    codes = metropolitan_departments()
    assert len(codes) == 96 == len(set(codes))
    assert "2A" in codes and "2B" in codes and "20" not in codes
    assert codes[0] == "01" and codes[-1] == "95"


def test_resolve_pilot_and_department(tmp_path):
    pilot = resolve_area("pilot", tmp_path)
    assert (pilot.department, pilot.halo_km, pilot.is_pilot) == ("33", 50.0, True)
    area = resolve_area("d2a", tmp_path, halo_km=20)
    assert (area.name, area.department, area.halo_km) == ("d2A", "2A", 20.0)
    with pytest.raises(ValueError):
        resolve_area("d97", tmp_path)


def test_halo_from_config(tmp_path):
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "areas.yaml").write_text(
        "halo_km: 40\nhalo_km_by_department: {'75': 10}\n", encoding="utf-8"
    )
    assert resolve_area("d01", tmp_path).halo_km == 40
    assert resolve_area("d75", tmp_path).halo_km == 10


def test_prepare_area_generates_config_and_links_raw(tmp_path):
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "pilot.yaml").write_text(
        yaml.safe_dump(
            {
                "department": "33",
                "halo_km": 50,
                "years": [2021, 2023],
                "paths": {
                    k: f"data/{k}"
                    for k in ("raw", "interim", "base", "derived", "results")
                },
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / "config" / "jobs.yaml").write_text("a: 1\n", encoding="utf-8")
    (tmp_path / "data" / "raw").mkdir(parents=True)
    (tmp_path / "data" / "raw" / "x.txt").write_text("x", encoding="utf-8")
    seed = tmp_path / "data/interim/landgrid/jobs_market_key_choice.json"
    seed.parent.mkdir(parents=True)
    seed.write_text("{}", encoding="utf-8")

    root = prepare_area(resolve_area("d90", tmp_path), tmp_path)
    prepare_area(resolve_area("d90", tmp_path), tmp_path)

    generated = yaml.safe_load((root / "config" / "pilot.yaml").read_text("utf-8"))
    assert generated["department"] == "90"
    assert (root / "config" / "jobs.yaml").exists()
    assert (root / "data" / "raw" / "x.txt").read_text("utf-8") == "x"
    assert (root / "data/interim/landgrid/jobs_market_key_choice.json").exists()
    assert prepare_area(resolve_area("pilot", tmp_path), tmp_path) == tmp_path


def _write(path: Path, sql: str) -> None:
    duckdb.connect().execute(f"COPY ({sql}) TO '{path.as_posix()}' (FORMAT parquet)")


def test_compare_files_maps_renamed_column_and_detects_difference(tmp_path):
    _write(tmp_path / "a.parquet", "SELECT 1 AS id, true AS inside_gironde")
    _write(tmp_path / "b.parquet", "SELECT 1 AS id, true AS inside_core")
    _write(tmp_path / "c.parquet", "SELECT 1 AS id, false AS inside_core")
    assert compare_files(tmp_path / "a.parquet", tmp_path / "b.parquet") == (1, 0, 0)
    assert compare_files(tmp_path / "a.parquet", tmp_path / "c.parquet") == (1, 1, 1)
