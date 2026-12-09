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
    _clear_extract_pass_checkpoints,
    _create_land_mask,
    _fingerprint,
    _run_stage,
)
from landgrid.nature.report import write_report

ROOT = Path(__file__).resolve().parents[3]


def _extract_v1() -> None:
    return None


def _build_v1() -> None:
    return None


def _build_v2() -> None:
    return None


def test_land_mask_unions_communes_and_clips_to_halo(tmp_path: Path) -> None:
    contours = tmp_path / "communes.geojson"
    contours.write_text(
        json.dumps(
            {
                "type": "FeatureCollection",
                "features": [
                    {
                        "type": "Feature",
                        "properties": {"departement": department},
                        "geometry": {
                            "type": "Polygon",
                            "coordinates": [[
                                [x, 44], [x + 0.1, 44],
                                [x + 0.1, 44.1], [x, 44.1], [x, 44],
                            ]],
                        },
                    }
                    for x, department in [(-0.5, "33"), (-0.4, "33"),
                                          (0.0, "33"), (-0.3, None)]
                ],
            }
        ),
        encoding="utf-8",
    )
    connection = duckdb.connect()
    connection.execute("LOAD spatial")
    connection.execute("""
        CREATE TEMP TABLE pilot_halo AS
        SELECT ST_Transform(ST_MakeEnvelope(-0.45, 43.99, -0.25, 44.11),
                            'EPSG:4326', 'EPSG:3035', always_xy := true) AS geom
    """)

    _create_land_mask(connection, contours)

    difference, area = connection.execute("""
        SELECT ST_Area(ST_SymDifference(
                   n.geom, ST_Intersection(
                       ST_Union(c1.geom, c2.geom), h.geom))),
               ST_Area(n.geom)
        FROM nature_land n CROSS JOIN pilot_halo h
        CROSS JOIN (
            SELECT geom FROM _nature_communes
            ORDER BY ST_XMin(geom) LIMIT 1
        ) c1
        CROSS JOIN (
            SELECT geom FROM _nature_communes
            ORDER BY ST_XMin(geom) LIMIT 1 OFFSET 1
        ) c2
    """).fetchone()
    assert area > 0
    assert difference == pytest.approx(0, abs=1e-6)

    connection.execute("""
        UPDATE pilot_halo SET geom = ST_MakeEnvelope(0, 0, 1, 1)
    """)
    with pytest.raises(ValueError, match="could not construct the land mask"):
        _create_land_mask(connection, contours)


def test_nature_config_has_required_states_classes_and_bands() -> None:
    config = load_nature_config(ROOT / "config" / "nature.yaml")

    assert config.snapshots == {2021: "osm-2022", 2023: "osm-2024"}
    assert config.area == "services_halo"
    assert config.land_mask.source_id == "contours-2026"
    assert config.land_mask.vintage == "2026"
    assert config.land_clip_audit_name_fragments == ["gironde", "arcachon"]
    assert config.park_min_area_m2 == 2500
    assert config.beach_distance_m == 2000
    assert config.beach_distance_bands_m == [100, 500, 2000]
    assert config.size_bands_ha == [0.25, 1, 5, 25]
    assert set(config.class_tags) == {
        "forest",
        "park",
        "protected_area",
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
    (config_directory / "nature.yaml").write_bytes(
        (ROOT / "config" / "nature.yaml").read_bytes()
    )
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
    tmp_path: Path,
) -> None:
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
                            "scope": "Gironde",
                            "class": "forest",
                            "polygon_count": 1,
                            "area_ha": 1.5,
                        }
                    ],
                    "size_bands": [
                        {
                            "scope": "Gironde",
                            "class": "forest",
                            "band": "1-5 ha",
                            "polygon_count": 1,
                        }
                    ],
                    "beach_bands": [
                        {
                            "scope": "Gironde",
                            "band": "100-500 m",
                            "beach_count": 1,
                        },
                        {
                            "scope": "halo",
                            "band": "> 2000 m (excluded)",
                            "beach_count": 1,
                        },
                    ],
                    "gironde_beaches_over_minimum_m": [
                        {
                            "name": "Lac Test",
                            "distance_m": 125.0,
                            "osm_kind": "way",
                            "osm_id": year,
                        }
                    ],
                    "protected_area_land_clip": [
                        {
                            "scope": "Gironde",
                            "protect_class": "5",
                            "area_before_ha": 0.5,
                            "area_after_ha": 0.3,
                            "area_removed_ha": 0.2,
                        }
                    ],
                    "named_protected_area_land_clip": [
                        {
                            "scope": "Gironde",
                            "name": "Estuaire de la Gironde",
                            "protect_class": "5",
                            "area_before_ha": 0.5,
                            "area_after_ha": 0.3,
                            "area_removed_ha": 0.2,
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
    assert "125.0" in report
    assert "contours-2026" in report
    assert "0.50 | 0.30 | 0.20" in report
    assert "Estuaire de la Gironde" in report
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
        CREATE TEMP TABLE nature_land AS
        SELECT ST_MakeEnvelope(-50, -50, 600, 600) AS geom;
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
        "inside_gironde",
        "protect_class",
        "beach_distance_m",
    } <= schema
    data = json.loads(report_data.read_text(encoding="utf-8"))
    forest = next(
        row
        for row in data["classes"]
        if row["class"] == "forest" and row["scope"] == "Gironde"
    )
    assert forest["polygon_count"] == 1
    assert forest["area_ha"] == 1.0
    assert len(data["beach_bands"]) == 8


def _signature(path: Path) -> dict[str, int | str]:
    stat = path.stat()
    return {
        "path": str(path.resolve()),
        "size": stat.st_size,
        "mtime_ns": stat.st_mtime_ns,
    }
