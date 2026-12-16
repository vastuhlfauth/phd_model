from __future__ import annotations

import json
from pathlib import Path

import duckdb
import pytest
from landgrid.nature.config import load_nature_config
from landgrid.nature.pipeline import _build_outputs, _extract_features
from landgrid.nature.polygons import build_polygons

ROOT = Path(__file__).resolve().parents[3]


def test_polygon_parts_threshold_coastline_and_crs(tmp_path: Path) -> None:
    config = load_nature_config(ROOT / "config" / "nature.yaml")
    connection = duckdb.connect()
    connection.execute("LOAD spatial")
    connection.execute("""
        CREATE TEMP TABLE pilot_halo AS
        SELECT ST_MakeEnvelope(-100, -100, 3000, 3000) AS geom;
        CREATE TEMP TABLE pilot_department AS
        SELECT ST_MakeEnvelope(-100, -100, 3000, 3000) AS geom;
        CREATE TEMP TABLE nature_features (
            osm_kind VARCHAR, osm_id BIGINT, tags MAP(VARCHAR, VARCHAR),
            geom GEOMETRY
        );
        INSERT INTO nature_features VALUES
        ('relation', 1, map {'natural':'wood'},
         ST_GeomFromText('GEOMETRYCOLLECTION (POLYGON ((0 0, 60 0, 60 50,
         0 50, 0 0)), LINESTRING (0 0, -10 -10))')),
        ('way', 2, map {'landuse':'forest'},
         ST_MakeEnvelope(60, 0, 120, 50)),
        ('way', 3, map {'landuse':'forest'},
         ST_MakeEnvelope(200, 0, 249, 100)),
        ('way', 8, map {'landuse':'forest'},
         ST_MakeEnvelope(2990, 0, 3100, 100)),
        ('way', 4, map {'natural':'coastline'},
         ST_MakeEnvelope(500, 500, 2500, 2500)),
        ('way', 5, map {'natural':'beach','name':'Pond'},
         ST_MakeEnvelope(1400, 1400, 1410, 1410)),
        ('way', 6, map {'natural':'beach','name':'Sea'},
         ST_MakeEnvelope(510, 1000, 520, 1010)),
        ('relation', 7, map {'boundary':'protected_area'},
         ST_MakeEnvelope(0, 200, 100, 300))
    """)
    features = tmp_path / "features.parquet"
    polygons = tmp_path / "polygons.parquet"
    report = tmp_path / "report.json"
    connection.execute("COPY nature_features TO ? (FORMAT PARQUET)", [str(features)])

    _build_outputs(
        connection, features_path=features, polygons_path=polygons,
        report_data_path=report, config=config, year=2023,
    )

    rows = connection.execute(
        "SELECT class, area_m2 FROM read_parquet(?) ORDER BY class", [str(polygons)]
    ).fetchall()
    assert rows == [("forest", 6000.0), ("sea_beach", 100.0)]
    assert connection.execute(
        "SELECT source_osm_ids FROM read_parquet(?) WHERE class = 'forest'",
        [str(polygons)],
    ).fetchone()[0] == ["relation/1", "way/2"]
    schema = dict(
        (row[0], row[1])
        for row in connection.execute(
            "DESCRIBE SELECT * FROM read_parquet(?)", [str(polygons)]
        ).fetchall()
    )
    assert schema["geom"] == "GEOMETRY('EPSG:3035')"
    assert "protect_class" not in schema
    data = json.loads(report.read_text(encoding="utf-8"))
    assert any(
        row["class"] == "forest" and row["geometry_type"] == "GEOMETRYCOLLECTION"
        and row["polygon_area_ha"] == pytest.approx(0.3)
        for row in data["geometry_types"]
    )
    assert any(
        row["scope"] == "halo" and row["before_count"] == 3
        and row["after_count"] == 1
        for row in data["forest_minimum"]
    )
    assert connection.execute(
        "SELECT distance_m, retained FROM beach_audit WHERE name = 'Pond'"
    ).fetchone() == (900.0, False)


def test_feature_extraction_output_is_labelled_3035(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from landgrid.osm import extract

    connection = duckdb.connect()
    connection.execute("LOAD spatial")
    connection.execute("""
        CREATE TEMP TABLE osm_assembled AS
        SELECT 'way' AS osm_kind, 1::BIGINT AS osm_id,
               map {'natural': 'wood'} AS tags,
               ST_MakeEnvelope(0, 0, 10, 10) AS geom
    """)
    def write_candidate(*args):
        args[3].write_bytes(b"synthetic candidate")

    monkeypatch.setattr(extract, "_write_candidate_stage", write_candidate)
    monkeypatch.setattr(extract, "assemble_features", lambda *args, **kwargs: None)
    output = tmp_path / "features.parquet"
    (tmp_path / "input.pbf").write_bytes(b"synthetic")
    _extract_features(
        connection, pbf_path=tmp_path / "input.pbf",
        checkpoint_directory=tmp_path / "checkpoints", output_path=output,
        signature="test", class_tags={"forest": [{"natural": "wood"}]},
        force=False,
    )
    schema = connection.execute(
        "DESCRIBE SELECT geom FROM read_parquet(?)", [str(output)]
    ).fetchone()
    assert schema[1] == "GEOMETRY('EPSG:3035')"


def test_failed_nature_assembly_reuses_verified_candidates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from landgrid.osm import extract

    connection = duckdb.connect()
    calls = []

    def write_candidate(*args):
        calls.append("scan")
        args[3].write_bytes(b"synthetic candidate")

    def fail_assembly(*args, **kwargs):
        raise RuntimeError("assembly failed")

    monkeypatch.setattr(extract, "_write_candidate_stage", write_candidate)
    monkeypatch.setattr(extract, "assemble_features", fail_assembly)
    (tmp_path / "input.pbf").write_bytes(b"synthetic")
    for _ in range(2):
        with pytest.raises(RuntimeError, match="assembly failed"):
            _extract_features(
                connection, pbf_path=tmp_path / "input.pbf",
                checkpoint_directory=tmp_path / "checkpoints",
                output_path=tmp_path / "features.parquet", signature="test",
                class_tags={"forest": [{"natural": "wood"}]}, force=False,
            )
    assert calls == ["scan"]
    (tmp_path / "input.pbf").write_bytes(b"changed input")
    with pytest.raises(RuntimeError, match="assembly failed"):
        _extract_features(
            connection, pbf_path=tmp_path / "input.pbf",
            checkpoint_directory=tmp_path / "checkpoints",
            output_path=tmp_path / "features.parquet", signature="test",
            class_tags={"forest": [{"natural": "wood"}]}, force=False,
        )
    assert calls == ["scan", "scan"]


def test_collection_relation_preserves_separate_polygon_parts() -> None:
    config = load_nature_config(ROOT / "config" / "nature.yaml")
    connection = duckdb.connect()
    connection.execute("LOAD spatial")
    connection.execute("""
        CREATE TEMP TABLE pilot_halo AS
        SELECT ST_MakeEnvelope(-100, -100, 1000, 1000) AS geom;
        CREATE TEMP TABLE pilot_department AS SELECT geom FROM pilot_halo;
        CREATE TEMP TABLE nature_features (
            osm_kind VARCHAR, osm_id BIGINT, tags MAP(VARCHAR, VARCHAR),
            geom GEOMETRY
        );
        INSERT INTO nature_features VALUES
        ('relation', 1, map {'natural':'wood'},
         ST_GeomFromText('GEOMETRYCOLLECTION (
            POLYGON ((0 0, 100 0, 100 50, 0 50, 0 0)),
            POLYGON ((200 0, 300 0, 300 50, 200 50, 200 0)),
            LINESTRING (0 0, -10 -10))')),
        ('way', 2, map {'natural':'coastline'},
         ST_GeomFromText('LINESTRING (0 800, 1000 800)'))
    """)
    build_polygons(
        connection, class_tags=config.class_tags,
        park_min_area_m2=config.park_min_area_m2,
        forest_min_area_m2=config.forest_min_area_m2,
        beach_distance_m=config.beach_distance_m,
        beach_audit_distance_m=config.beach_distance_bands_m[-1],
    )
    assert connection.execute(
        "SELECT area_m2, source_osm_ids FROM nature_polygons ORDER BY polygon_id"
    ).fetchall() == [(5000.0, ["relation/1"]), (5000.0, ["relation/1"])]
