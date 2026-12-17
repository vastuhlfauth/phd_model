import json
from pathlib import Path

import duckdb
import pyarrow.parquet as pq
import pytest
import yaml
from landgrid.osm import national
from mobgrid.osm import national_roads
from mobgrid.osm.config import load_network_config
from mobgrid.osm.edges import build_directed_edges
from mobgrid.osm.extract import AreaGeometry, _build_ways_candidates_query
from mobgrid.osm.national_edge_check import compare_edges

ROOT = Path(__file__).parents[3]


def test_shared_departments_are_required(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError, match="departments.parquet"):
        national_roads.shared_departments(tmp_path, Path("interim"))
    expected = tmp_path / "interim" / "landgrid" / "national" / "departments.parquet"
    expected.parent.mkdir(parents=True)
    expected.touch()
    assert national_roads.shared_departments(tmp_path, Path("interim")) == expected


def test_scan_reuses_verified_candidates(tmp_path: Path) -> None:
    pbf = tmp_path / "input.pbf"
    pbf.write_bytes(b"synthetic PBF")
    candidates = tmp_path / "candidates.parquet"
    candidates.write_bytes(b"previously scanned")
    (tmp_path / "candidates.json").write_text(json.dumps({
        "signature": {"input": national._file_identity(pbf), "version": 1},
        "file": national._file_identity(candidates),
    }), encoding="utf-8")
    with duckdb.connect() as con:
        assert national_roads.scan_candidates(con, pbf, tmp_path) == candidates
    assert candidates.read_bytes() == b"previously scanned"


def test_road_resource_settings_use_snapshot_year() -> None:
    settings = national_roads.RoadResourceSettings.model_validate(
        yaml.safe_load(
            (ROOT / "config" / "national_roads.yaml").read_text(encoding="utf-8")
        )
    )
    assert (settings.memory_gb, settings.threads, settings.headroom_gb) == (8, 4, 2)
    assert settings.lock_name.format(year=2022) == "roads_2022"
    assert settings.lock_name.format(year=2024) == "roads_2024"


def test_batches_clip_complete_ways_and_shared_nodes(tmp_path: Path) -> None:
    config = load_network_config(ROOT / "config" / "network.yaml")
    with duckdb.connect() as con:
        con.execute("LOAD spatial")
        candidates = tmp_path / "candidates.parquet"
        departments = tmp_path / "departments.parquet"
        con.execute("""
            CREATE TABLE osm (kind VARCHAR, id BIGINT, tags MAP(VARCHAR, VARCHAR),
                lat DOUBLE, lon DOUBLE, refs BIGINT[], ref_types VARCHAR[]);
            INSERT INTO osm VALUES
            ('node', 1, map(), 44, -1, NULL, NULL),
            ('node', 2, map(), 44, 0, NULL, NULL),
            ('node', 3, map(), 44.001, 0, NULL, NULL),
            ('node', 4, map {'highway':'traffic_signals'}, 44, 0.001, NULL, NULL),
            ('way', 10, map {'highway':'residential'}, NULL, NULL, [1,2], NULL),
            ('way', 11, map {'highway':'residential'}, NULL, NULL, [2,3], NULL);
        """)
        con.execute("COPY osm TO ? (FORMAT PARQUET)", [str(candidates)])
        con.execute("""
            COPY (SELECT department AS departement,
                  ST_AsWKB(ST_Buffer(ST_Transform(ST_Point(lon, 44),
                      'EPSG:4326', 'EPSG:3035', true), 20000)) geom_wkb
                  FROM (VALUES ('25', -1.0), ('33', 0.0)) t(department, lon))
            TO ? (FORMAT PARQUET)
        """, [str(departments)])
        national_roads.build_batches(
            con, candidates, departments, tmp_path / "batch",
            config=config, cells_per_degree=20, hash_buckets=2,
        )
        national_roads.build_batches(
            con, candidates, departments, tmp_path / "foreign",
            config=config, cells_per_degree=20, hash_buckets=2,
        )
        national_roads.build_batches(
            con, candidates, departments, tmp_path / "batch",
            config=config, cells_per_degree=20, hash_buckets=2,
        )
        area = con.execute("""
            SELECT ST_AsWKB(ST_Buffer(ST_Transform(ST_Point(0, 44),
                'EPSG:4326', 'EPSG:3035', true), 200))
        """).fetchone()[0]
        selected = national_roads.clip_area(
            con, [tmp_path / "batch", tmp_path / "foreign"],
            AreaGeometry(bytes(area), -0.01, 43.99, 0.01, 44.01),
            tmp_path / "area", config=config,
        )
        assert national_roads.clip_area(
            con, [tmp_path / "batch", tmp_path / "foreign"],
            AreaGeometry(bytes(area), -0.01, 43.99, 0.01, 44.01),
            tmp_path / "area", config=config,
        ) == selected
        con.execute(
            "CREATE TEMP TABLE pilot_ways AS "
            + _build_ways_candidates_query("osm", config)
        )
        con.execute(
            "COPY pilot_ways TO ? (FORMAT PARQUET)",
            [str(tmp_path / "pilot_ways.parquet")],
        )
        con.execute("""
            COPY (SELECT id node_id, tags, lat, lon FROM osm WHERE kind = 'node')
            TO ? (FORMAT PARQUET)
        """, [str(tmp_path / "pilot_nodes.parquet")])
        pilot = build_directed_edges(
            con, tmp_path / "pilot_ways.parquet", tmp_path / "pilot_nodes.parquet",
            tmp_path / "pilot_edges", config=config,
        )
        extracted = build_directed_edges(
            con, *selected, tmp_path / "national_edges", config=config,
        )
        compared = compare_edges(
            con, Path(pilot.edges_path), Path(extracted.edges_path)
        )
        assert compared["missing"] == compared["extra"] == 0
        assert compared["different_lengths"] == 0
        conflict = tmp_path / "conflicting.parquet"
        con.execute("""
            COPY (SELECT kind, id,
                  CASE WHEN kind = 'node' AND id = 2
                       THEN map {'highway':'crossing'} ELSE tags END AS tags,
                  lat, lon, refs, ref_types FROM osm) TO ? (FORMAT PARQUET)
        """, [str(conflict)])
        national_roads.build_batches(
            con, conflict, departments, tmp_path / "conflict",
            config=config, cells_per_degree=20, hash_buckets=2,
        )
        with pytest.raises(ValueError, match="conflicting duplicate"):
            national_roads.clip_area(
                con, [tmp_path / "batch", tmp_path / "conflict"],
                AreaGeometry(bytes(area), -0.01, 43.99, 0.01, 44.01),
                tmp_path / "bad", config=config,
            )
        (tmp_path / "batch" / "dept=25" / "complete.json").unlink()
        with pytest.raises(FileNotFoundError):
            national_roads.clip_area(
                con, [tmp_path / "batch"],
                AreaGeometry(bytes(area), -0.01, 43.99, 0.01, 44.01),
                tmp_path / "another", config=config,
            )
    assert sorted(pq.read_table(selected[0])["way_id"].to_pylist()) == [10, 11]
    assert sorted(pq.read_table(selected[1])["node_id"].to_pylist()) == [1, 2, 3, 4]
