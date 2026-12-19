from __future__ import annotations

import json
import sys
from pathlib import Path

import duckdb
import pytest
from landgrid.nature.__main__ import main as nature_cli_main
from landgrid.nature.config import load_nature_config
from landgrid.nature.pipeline import (
    _build_outputs,
    _cells_outputs,
    _clear_extract_pass_checkpoints,
    _create_services_geometry,
    _fingerprint,
    _run_stage,
)
from landgrid.nature.report import write_report
from landgrid.services.shared import _build_geometry

ROOT = Path(__file__).resolve().parents[3]


def _extract_v1() -> None:
    return None


def _build_v1() -> None:
    return None


def _build_v2() -> None:
    return None


def _cells_v1() -> None:
    return None


def _cells_v2() -> None:
    return None


def test_cell_code_change_reuses_upstream_stages(tmp_path: Path) -> None:
    counts = {"extract": 0, "build": 0, "cells": 0}
    outputs = {stage: tmp_path / f"{stage}.parquet" for stage in counts}
    markers = {stage: tmp_path / f"{stage}.json" for stage in counts}

    def produce(stage: str) -> None:
        counts[stage] += 1
        outputs[stage].write_text(stage, encoding="utf-8")

    for cell_function in (_cells_v1, _cells_v2):
        for stage, function in (
            ("extract", _extract_v1), ("build", _build_v1), ("cells", cell_function)
        ):
            _run_stage(
                [outputs[stage]], markers[stage], _fingerprint((function,), {}, {}),
                lambda stage=stage: produce(stage),
            )
    assert counts == {"extract": 1, "build": 1, "cells": 2}


def test_cell_stage_writes_both_outputs_and_clip_losses(tmp_path: Path) -> None:
    config = load_nature_config(ROOT / "config" / "nature.yaml")
    connection = duckdb.connect()
    connection.execute("LOAD spatial")
    connection.execute("""
        CREATE TABLE pilot_halo AS
        SELECT ST_MakeEnvelope(0, 0, 2000, 2000) AS geom;
        CREATE TABLE polygons AS
        SELECT 'forest' AS class, ST_MakeEnvelope(0, 0, 2000, 2000) AS geom
    """)
    polygons = tmp_path / "polygons.parquet"
    child = tmp_path / "200.parquet"
    parent = tmp_path / "1000.parquet"
    report = tmp_path / "cells.json"
    connection.execute("COPY polygons TO ? (FORMAT PARQUET)", [str(polygons)])
    _cells_outputs(
        connection, polygons_path=polygons, child_path=child, parent_path=parent,
        report_path=report, config=config, year=2021, scenario="baseline",
        resolution_m=200, parent_resolution_m=1000,
    )
    assert [
        row[0] for row in connection.execute(
            "DESCRIBE SELECT * FROM read_parquet(?)", [str(child)]
        ).fetchall()
    ] == ["year", "scenario", "cell_id", "class", "access_points", "boundary_m"]
    assert connection.execute(
        "SELECT count(*) FROM read_parquet(?)", [str(parent)]
    ).fetchone()[0] == 0
    data = json.loads(report.read_text(encoding="utf-8"))
    assert data["clip_line_lost"]["forest"] > 0
    connection.close()


def test_nature_halo_matches_services_halo(tmp_path: Path) -> None:
    contours = tmp_path / "communes.geojson"
    contours.write_text(json.dumps({
        "type": "FeatureCollection",
        "features": [{
            "type": "Feature",
            "properties": {"departement": "33"},
            "geometry": {
                "type": "Polygon",
                "coordinates": [[[-0.5, 44], [-0.4, 44], [-0.4, 44.1],
                                 [-0.5, 44.1], [-0.5, 44]]],
            },
        }],
    }), encoding="utf-8")
    nature = duckdb.connect()
    services = duckdb.connect()
    nature.execute("LOAD spatial")
    services.execute("LOAD spatial")
    _create_services_geometry(nature, contours, "33", 50)
    _build_geometry(services, {"2025": {"contours": contours}}, "33", 50)
    nature_halo = nature.execute("SELECT ST_AsWKB(geom) FROM pilot_halo").fetchone()[0]
    services_halo = services.execute(
        "SELECT ST_AsWKB(geom) FROM pilot_halo"
    ).fetchone()[0]
    assert nature_halo == services_halo


def test_nature_config_has_required_states_classes_and_bands() -> None:
    config = load_nature_config(ROOT / "config" / "nature.yaml")

    assert config.snapshots == {2021: "osm-2022", 2023: "osm-2024"}
    assert config.area == "services_halo"
    assert config.contours_source == "contours-2026"
    assert config.park_min_area_m2 == 2500
    assert config.forest_min_area_m2 == 5000
    assert config.beach_distance_m == 500
    assert config.beach_distance_bands_m == [100, 500, 2000]
    assert config.size_bands_ha == [0.25, 1, 5, 25]
    assert set(config.class_tags) == {
        "forest",
        "park",
        "sea_beach",
        "river",
    }


def test_build_code_change_reuses_extract_stage(tmp_path: Path) -> None:
    feature = tmp_path / "features.parquet"
    feature_marker = tmp_path / "features.json"
    polygons = tmp_path / "polygons.parquet"
    report_data = tmp_path / "report.json"
    build_marker = tmp_path / "polygons.json"
    counts = {"extract": 0, "build": 0}

    def extract() -> None:
        counts["extract"] += 1
        feature.write_bytes(b"features")

    def build() -> None:
        counts["build"] += 1
        polygons.write_bytes(b"polygons")
        report_data.write_bytes(b"{}")

    settings = {"year": 2021}
    extract_signature = _fingerprint((_extract_v1,), settings, {})
    build_signature_v1 = _fingerprint((_build_v1,), settings, {})
    build_signature_v2 = _fingerprint((_build_v2,), settings, {})

    _run_stage([feature], feature_marker, extract_signature, extract)
    _run_stage([polygons, report_data], build_marker, build_signature_v1, build)
    _run_stage([feature], feature_marker, extract_signature, extract)
    _run_stage([polygons, report_data], build_marker, build_signature_v2, build)

    assert counts == {"extract": 1, "build": 2}

    _run_stage(
        [feature], feature_marker, extract_signature, extract, force=True
    )
    _run_stage(
        [polygons, report_data], build_marker, build_signature_v2, build,
        force=True,
    )
    assert counts == {"extract": 2, "build": 3}


def test_force_clears_pass_and_selection_checkpoints(tmp_path: Path) -> None:
    checkpoint_directory = tmp_path / "extract"
    checkpoint_directory.mkdir()
    for name in ("pass1_seed", "pass2_ways", "selection", "pass3_nodes"):
        (checkpoint_directory / f"{name}.parquet").write_bytes(b"stage")
        (checkpoint_directory / f"{name}.json").write_text("{}", encoding="utf-8")
    candidate = checkpoint_directory / "candidates.parquet"
    candidate.write_bytes(b"candidate")

    _clear_extract_pass_checkpoints(checkpoint_directory)

    assert not list(checkpoint_directory.glob("pass*.parquet"))
    assert not list(checkpoint_directory.glob("pass*.json"))
    assert candidate.is_file()


def test_report_fails_clearly_when_a_state_is_missing(tmp_path: Path) -> None:
    config = load_nature_config(ROOT / "config" / "nature.yaml")

    with pytest.raises(FileNotFoundError, match="2021"):
        write_report(tmp_path, config)


def test_report_cli_exits_clearly_when_a_state_is_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    config_directory = tmp_path / "config"
    config_directory.mkdir()
    for name in ("nature.yaml", "services.yaml"):
        (config_directory / name).write_bytes((ROOT / "config" / name).read_bytes())
    monkeypatch.setattr(
        sys,
        "argv",
        ["landgrid.nature", "report", "--root", str(tmp_path)],
    )

    with pytest.raises(SystemExit) as error:
        nature_cli_main()

    assert error.value.code == 2
    assert "Missing nature outputs for state 2021" in capsys.readouterr().err


def test_report_includes_beach_bands_limitation_and_attribution(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("landgrid.nature.report._destination_section", lambda *args: [])
    config = load_nature_config(ROOT / "config" / "nature.yaml")
    for year in config.snapshots:
        polygons = tmp_path / config.polygons_pattern.format(year=year)
        report_data = tmp_path / config.report_data_pattern.format(year=year)
        polygons.parent.mkdir(parents=True, exist_ok=True)
        report_data.parent.mkdir(parents=True, exist_ok=True)
        polygons.write_bytes(b"synthetic parquet checkpoint")
        report_data.write_text(
            json.dumps(
                {
                    "year": year,
                    "classes": [
                        {
                            "scope": "core",
                            "class": class_name,
                            "polygon_count": 1,
                            "area_ha": 1.5,
                        }
                        for class_name in config.class_tags
                    ],
                    "size_bands": [
                        {
                            "scope": "core",
                            "class": "forest",
                            "band": "1-5 ha",
                            "polygon_count": 1,
                        }
                    ],
                    "beach_bands": [
                        {
                            "scope": "core",
                            "band": "100-500 m",
                            "beach_count": 1,
                        },
                        {
                            "scope": "halo",
                            "band": "> 2000 m (excluded)",
                            "beach_count": 1,
                        },
                    ],
                    "core_beaches_over_minimum_m": [
                        {
                            "name": "Lac Test",
                            "distance_m": 625.0,
                            "osm_kind": "way",
                            "osm_id": year,
                        }
                    ],
                    "geometry_types": [
                        {
                            "class": "forest",
                            "geometry_type": "GEOMETRYCOLLECTION",
                            "feature_count": 1,
                            "polygon_area_ha": 1.5,
                        }
                    ],
                    "forest_minimum": [
                        {
                            "scope": "core",
                            "before_count": 2,
                            "before_area_ha": 2.0,
                            "after_count": 1,
                            "after_area_ha": 1.5,
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )
        marker = polygons.with_suffix(".json")
        marker.write_text(
            json.dumps(
                {
                    "outputs": [
                        _signature(polygons),
                        _signature(report_data),
                    ]
                }
            ),
            encoding="utf-8",
        )

    report_path = write_report(tmp_path, config)
    report = report_path.read_text(encoding="utf-8")
    assert "100-500 m" in report
    assert "> 2000 m (excluded)" in report
    assert "Lac Test" in report
    assert "625.0" in report
    assert "GEOMETRYCOLLECTION" in report
    assert "Forest minimum" in report
    assert "Core change" in report
    assert "Protected-area" not in report
    assert "area box with no vertex inside it can be missed" in report
    assert "Open Database License (ODbL) 1.0" in report


def test_build_stage_writes_polygon_parquet_and_report_aggregates(
    tmp_path: Path,
) -> None:
    config = load_nature_config(ROOT / "config" / "nature.yaml")
    connection = duckdb.connect()
    connection.execute("LOAD spatial")
    connection.execute("""
        CREATE TEMP TABLE pilot_halo AS
        SELECT ST_MakeEnvelope(-100, -100, 1000, 1000) AS geom;
        CREATE TEMP TABLE pilot_department AS
        SELECT ST_MakeEnvelope(-50, -50, 500, 500) AS geom;
        CREATE TEMP TABLE nature_features (
            osm_kind VARCHAR, osm_id BIGINT, tags MAP(VARCHAR, VARCHAR),
            geom GEOMETRY
        );
        INSERT INTO nature_features VALUES
        ('way', 1, map {'landuse':'forest'},
         ST_MakeEnvelope(0, 0, 100, 100)),
        ('way', 2, map {'natural':'coastline'},
         ST_GeomFromText('LINESTRING (0 400, 200 400)')),
        ('way', 3, map {'natural':'beach','name':'Near'},
         ST_MakeEnvelope(0, 410, 10, 420))
    """)
    features = tmp_path / "features.parquet"
    polygons = tmp_path / "polygons.parquet"
    report_data = tmp_path / "report.json"
    connection.execute("COPY nature_features TO ? (FORMAT PARQUET)", [str(features)])

    _build_outputs(
        connection,
        features_path=features,
        polygons_path=polygons,
        report_data_path=report_data,
        config=config,
        year=2021,
    )

    schema = {
        row[0]
        for row in connection.execute(
            "DESCRIBE SELECT * FROM read_parquet(?)", [str(polygons)]
        ).fetchall()
    }
    assert {
        "class",
        "polygon_id",
        "area_m2",
        "geom",
        "source_osm_ids",
        "inside_core",
        "beach_distance_m",
    } <= schema
    assert "protect_class" not in schema
    data = json.loads(report_data.read_text(encoding="utf-8"))
    forest = next(
        row
        for row in data["classes"]
        if row["class"] == "forest" and row["scope"] == "core"
    )
    assert forest["polygon_count"] == 1
    assert forest["area_ha"] == 1.0
    assert len(data["beach_bands"]) == 8


def test_missing_local_coast_checks_national_geometry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from landgrid.nature.pipeline import _national_coast_intersects
    from landgrid.osm import national

    connection = duckdb.connect()
    connection.execute("LOAD spatial")
    connection.execute("""
        CREATE TABLE pilot_halo AS SELECT ST_MakeEnvelope(0, 0, 10, 10) AS geom;
        CREATE TABLE coast AS
        SELECT 'way' AS osm_kind, map {'natural':'coastline'} AS tags,
               ST_GeomFromText('LINESTRING (20 20, 30 30)') AS geom
    """)
    path = tmp_path / "coast.parquet"
    connection.execute("COPY coast TO ? (FORMAT PARQUET)", [str(path)])
    monkeypatch.setattr(national, "area_partition_glob", lambda *args: [str(path)])
    assert not _national_coast_intersects(connection, tmp_path, 2021)
    connection.execute(
        "UPDATE coast SET geom = ST_GeomFromText('LINESTRING (0 5, 5 5)')"
    )
    connection.execute("COPY coast TO ? (FORMAT PARQUET)", [str(path)])
    assert _national_coast_intersects(connection, tmp_path, 2021)


def _signature(path: Path) -> dict[str, int | str]:
    stat = path.stat()
    return {
        "path": str(path.resolve()),
        "size": stat.st_size,
        "mtime_ns": stat.st_mtime_ns,
    }
