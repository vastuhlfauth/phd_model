import json
from pathlib import Path

import duckdb
import pytest
import yaml
from common.area_compare import compare_files, compare_roots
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
    corsica = resolve_area("d2B", tmp_path, halo_km=20)
    assert (corsica.name, corsica.department) == ("d2B", "2B")
    with pytest.raises(ValueError):
        resolve_area("d97", tmp_path)


def test_halo_from_config(tmp_path):
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "areas.yaml").write_text(
        "halo_km: 40\nhalo_km_by_department: {'75': 10}\n", encoding="utf-8"
    )
    assert resolve_area("d01", tmp_path).halo_km == 40
    assert resolve_area("d75", tmp_path).halo_km == 10


def test_network_halo_is_validated_separately_from_clip(tmp_path):
    from common.areas import network_halo_km

    path = tmp_path / "areas.yaml"
    path.write_text("halo_km: 50\nnetwork_halo_km: 20\n", encoding="utf-8")
    assert network_halo_km(path, clip_halo_km=50) == 20
    path.write_text("halo_km: 50\nnetwork_halo_km: 51\n", encoding="utf-8")
    with pytest.raises(ValueError, match="network halo"):
        network_halo_km(path, clip_halo_km=50)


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
    seed.write_text(
        '{"national_fit_version": 1, "chosen_methods": {}}', encoding="utf-8"
    )

    root = prepare_area(resolve_area("d90", tmp_path), tmp_path)
    pilot_file = root / "config" / "pilot.yaml"
    before = pilot_file.stat().st_mtime_ns
    local_choice = root / "data/interim/landgrid/jobs_market_key_choice.json"
    choice_before = local_choice.stat().st_mtime_ns
    prepare_area(resolve_area("d90", tmp_path), tmp_path)
    assert pilot_file.stat().st_mtime_ns == before
    assert local_choice.stat().st_mtime_ns == choice_before
    assert json.loads(local_choice.read_text()) == json.loads(seed.read_text())

    generated = yaml.safe_load((root / "config" / "pilot.yaml").read_text("utf-8"))
    assert generated["department"] == "90"
    assert (root / "config" / "jobs.yaml").exists()
    assert (root / "data" / "raw" / "x.txt").read_text("utf-8") == "x"
    assert (root / "data/interim/landgrid/jobs_market_key_choice.json").exists()
    assert prepare_area(resolve_area("pilot", tmp_path), tmp_path) == tmp_path
    (tmp_path / "config" / "jobs.yaml").write_text(
        yaml.safe_dump({
            "report": {"national_directory": "data/interim/landgrid/jobs_national"},
            "market": {"choice_file": "jobs_market_key_choice.json"},
        }), encoding="utf-8",
    )
    national = (tmp_path / "data/interim/landgrid/jobs_national"
                / "jobs_market_key_choice.json")
    national.parent.mkdir(parents=True)
    national.write_text(
        '{"national_fit_version": 1, "chosen_methods": {"BE": "market"}}',
        encoding="utf-8",
    )
    prepare_area(resolve_area("d90", tmp_path), tmp_path)
    assert json.loads(local_choice.read_text()) == json.loads(national.read_text())
    assert json.loads(seed.read_text())["chosen_methods"] == {}


def test_prepare_area_refreshes_national_choice_with_local_score_provenance(tmp_path):
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "pilot.yaml").write_text(
        yaml.safe_dump({
            "department": "33",
            "halo_km": 50,
            "years": [2021, 2023],
            "paths": {
                key: f"data/{key}"
                for key in ("raw", "interim", "base", "derived", "results")
            },
        }),
        encoding="utf-8",
    )
    (tmp_path / "data" / "raw").mkdir(parents=True)
    choice_path = tmp_path / "data/interim/landgrid/jobs_market_key_choice.json"
    choice_path.parent.mkdir(parents=True)
    choice_path.write_text(
        json.dumps({
            "scope": "national_core_communes",
            "area_score_files": {
                "d90": {
                    "market": {"data/interim/landgrid/market.json": "m"},
                    "public": {"data/interim/landgrid/public.json": "p"},
                    "agriculture": {
                        "data/interim/landgrid/agriculture.json": "a"
                    },
                }
            },
            "area_config_signatures": {
                "d90": {"public": {"2021": "p"}, "agriculture": {"2021": "a"}}
            },
            "chosen_methods": {},
        }),
        encoding="utf-8",
    )
    target_choice = (
        tmp_path / "data/areas/d90/data/interim/landgrid/jobs_market_key_choice.json"
    )
    target_choice.parent.mkdir(parents=True)
    target_choice.write_text('{"scope":"old"}', encoding="utf-8")

    prepare_area(resolve_area("d90", tmp_path), tmp_path)

    local = json.loads(target_choice.read_text(encoding="utf-8"))
    assert local["score_sha256"] == {
        "data/interim/landgrid/market.json": "m"
    }
    assert local["public_score_sha256"] == {
        "data/interim/landgrid/public.json": "p"
    }
    assert local["agriculture_score_sha256"] == {
        "data/interim/landgrid/agriculture.json": "a"
    }
    assert local["public_config_signatures"] == {"2021": "p"}


def _write(path: Path, sql: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    duckdb.connect().execute(f"COPY ({sql}) TO '{path.as_posix()}' (FORMAT parquet)")


def test_compare_files_maps_renamed_column_and_detects_difference(tmp_path):
    _write(tmp_path / "a.parquet", "SELECT 1 AS id, true AS inside_gironde")
    _write(tmp_path / "b.parquet", "SELECT 1 AS id, true AS inside_core")
    _write(tmp_path / "c.parquet", "SELECT 1 AS id, false AS inside_core")
    assert compare_files(tmp_path / "a.parquet", tmp_path / "b.parquet") == (
        1, 0, 0, 0.0
    )
    assert compare_files(tmp_path / "a.parquet", tmp_path / "c.parquet") == (
        1, 1, 1, 0.0
    )


def test_compare_files_uses_relative_tolerance_and_reports_max_difference(
    tmp_path: Path,
) -> None:
    _write(tmp_path / "a.parquet", "SELECT 7 AS cell_id, 100.0::DOUBLE AS total")
    _write(
        tmp_path / "b.parquet",
        "SELECT 7 AS cell_id, 100.000000000004::DOUBLE AS total",
    )
    _write(
        tmp_path / "c.parquet",
        "SELECT 7 AS cell_id, 100.001::DOUBLE AS total",
    )

    within_tolerance = compare_files(tmp_path / "a.parquet", tmp_path / "b.parquet")
    assert within_tolerance[:3] == (1, 0, 0)
    assert within_tolerance[3] == pytest.approx(4e-12, abs=1e-14)
    outside_tolerance = compare_files(tmp_path / "a.parquet", tmp_path / "c.parquet")
    assert outside_tolerance[:3] == (1, 1, 1)
    assert outside_tolerance[3] == pytest.approx(1e-3)


def test_compare_roots_accepts_social_1000m_alias(tmp_path: Path) -> None:
    reference = tmp_path / "reference"
    candidate = tmp_path / "candidate"
    subdir = Path("interim") / "landgrid"
    _write(
        reference / subdir / "social_2021_1km.parquet",
        "SELECT 1 AS cell_id, 2.0::DOUBLE AS value",
    )
    _write(
        candidate / subdir / "social_2021_1000m.parquet",
        "SELECT 1 AS cell_id, 2.0::DOUBLE AS value",
    )

    results = compare_roots(reference, candidate, (2021,), subdir.as_posix())
    social = next(status for name, status in results if name == "social_2021_1km")
    assert social == "identical (1 rows; max float abs diff 0)"
