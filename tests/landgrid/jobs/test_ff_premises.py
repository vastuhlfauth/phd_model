import json
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from landgrid.jobs import ff_premises
from landgrid.jobs.controls import (
    _file_signatures,
    _jobs_config_signature,
    load_jobs_config,
)
from landgrid.jobs.ff_premises import stage_premises


def test_national_typeact_pool_counts_each_raw_partition_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    config = load_jobs_config()
    monkeypatch.setattr(ff_premises, "load_jobs_config", lambda _: config)
    monkeypatch.setattr("common.areas.metropolitan_departments", lambda: ["01", "02"])
    monkeypatch.setattr(ff_premises, "load_origins_config", lambda _: SimpleNamespace(
        vintages={2022: SimpleNamespace(parquet_pattern="ff_{department}.parquet")}
    ))
    for dept in ("01", "02"):
        pq.write_table(pa.table({
            "dteloc": ["4", "4", "1"], "typeact": ["BUR", "BUR", "BUR"],
            "cconac": ["10", "41", "10"],
        }), tmp_path / f"ff_{dept}.parquet")
    with duckdb.connect() as con:
        target = ff_premises.national_typeact_samples(con, tmp_path, 2021)
        assert con.execute(
            "SELECT job_group, premises FROM read_parquet(?) ORDER BY job_group",
            [str(target)],
        ).fetchall() == [("BE", 2), ("FZ", 2)]
        stamp = target.stat().st_mtime_ns
        assert ff_premises.national_typeact_samples(con, tmp_path, 2021) == target
        assert target.stat().st_mtime_ns == stamp


def test_footprint_fallback_contains_nearest_and_shared() -> None:
    con = duckdb.connect()
    con.execute("LOAD spatial")
    con.execute("""
        CREATE TABLE premises_scoped AS
        SELECT '33001' AS commune, * FROM (VALUES
            (1, 5.0, 5.0, 0.0), (2, 6.0, 5.0, 0.0),
            (3, 25.0, 5.0, 0.0), (4, 100.0, 5.0, 0.0),
            (5, 5.0, 5.0, 9.0)
        ) t(premise_id, x, y, weight);
        CREATE TABLE footprint_contours AS
        SELECT ST_MakeEnvelope(-10, -10, 20, 20) AS geom
    """)
    con.execute("""
        CREATE TABLE buildings AS SELECT 'way' AS osm_kind, 1 AS osm_id,
            ST_GeomFromText('POLYGON ((0 0, 10 0, 10 10, 0 10, 0 0))') AS geom
    """)
    ff_premises._apply_footprint_fallback(con, 20.0, 100.0)
    assert con.sql("""
        SELECT premise_id, footprint_weight FROM premises_scoped ORDER BY premise_id
    """).fetchall() == [(1, 100 / 3), (2, 100 / 3), (3, 100 / 3), (4, 0), (5, 9)]


def test_footprint_fallback_drops_foreign_building_point() -> None:
    con = duckdb.connect()
    con.execute("LOAD spatial")
    con.execute("""
        CREATE TABLE premises_scoped AS
        SELECT '01001' AS commune, * FROM (VALUES
            (1, 195.0, 5.0, 0.0), (2, 195.0, 25.0, 0.0),
            (3, 315.0, 45.0, 0.0)
        ) t(premise_id, x, y, weight);
        CREATE TABLE buildings AS
        SELECT 'way' AS osm_kind, 1 AS osm_id, ST_MakeEnvelope(210, 0, 500, 10) geom
        UNION ALL SELECT 'way', 2, ST_MakeEnvelope(210, 20, 220, 30)
        UNION ALL SELECT 'way', 3, ST_MakeEnvelope(290, 40, 310, 50);
        CREATE TABLE footprint_contours AS
        SELECT ST_MakeEnvelope(0, 0, 200, 200) AS geom
    """)
    from landgrid.origins.job import JobSummary

    job = JobSummary()
    ff_premises._apply_footprint_fallback(con, 20.0, 100.0, job)
    assert con.sql("""
        SELECT premise_id, footprint_weight FROM premises_scoped ORDER BY premise_id
    """).fetchall() == [(1, 0.0), (2, 100.0), (3, 0.0)]
    assert job.counts["footprint_kept_source_dept_01"] == 1
    assert job.counts["footprint_dropped_source_dept_01"] == 2


def test_staging_includes_fallback_in_group_and_typeact(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    con = duckdb.connect()
    con.execute("LOAD spatial")
    wkb = con.sql("""
        SELECT ST_AsWKB(ST_GeomFromText(
            'GEOMETRYCOLLECTION (POLYGON ((1000 2000, 1010 2000, '
            || '1010 2010, 1000 2010, 1000 2000)), LINESTRING (0 0, 2000 2000))'
        ))
    """).fetchone()[0]
    osm = tmp_path / "osm.parquet"
    pq.write_table(pa.Table.from_pylist([{
        "osm_kind": "way", "osm_id": 1, "is_building": True,
        "geometry_type": "GEOMETRYCOLLECTION", "geometry_wkb": wkb,
    }]), osm)
    source = tmp_path / "source.parquet"
    pq.write_table(pa.Table.from_pylist([
        {
            "idcom": "33001", "X": x, "Y": 2005.0, "dteloc": "4",
            "cconac": code, "cconlc": "UE", "typeact": "BUR1",
            "sprincp": 0, "slocal": 0, "stoth": 0, "catpro2": "X",
        }
        for x, code in ((1005.0, "0510Z"), (1006.0, None))
    ]), source)
    class BulkOnly:
        def __getattr__(self, name: str):
            return getattr(con, name)

        def executemany(self, *_args, **_kwargs):
            pytest.fail("premises mappings must not use row-by-row insertion")

    monkeypatch.setattr(
        ff_premises, "_stage_footprint_contours",
        lambda connection, _: connection.execute(
            "CREATE TEMP TABLE footprint_contours AS "
            "SELECT ST_MakeEnvelope(900, 1900, 1200, 2200) AS geom"
        ),
    )
    stage_premises(
        cast(duckdb.DuckDBPyConnection, BulkOnly()),
        [source], {"33001": "33001"}, {"33001": "E"},
        load_jobs_config().premises, 200, osm,
        contours_path=tmp_path / "contours", border_distance_m=100,
    )
    assert "Staged FF premises in" in caplog.text
    assert "Staged OSM buildings in" in caplog.text
    assert "Matched footprint fallback in" in caplog.text
    assert "Aggregated FF premises in" in caplog.text
    assert con.sql(
        "SELECT weight, footprint_weight FROM premises_aggregated"
    ).fetchone() == (0, 50)
    assert con.sql(
        "SELECT weight, footprint_weight FROM premises_typeact"
    ).fetchone() == (0, 50)


def test_section_7_2_divisions_fallback_and_combined_owners(tmp_path: Path) -> None:
    rows = [
        ("33001", 1000.0, 2000.0, "4", "0510Z", "UE", "BUR1", 5, 6, 7, "X P2"),
        ("33001", 1000.0, 2000.0, "4", "0510Z", "UE", "BUR1", 0, 6, 7, "X"),
        ("24001", 1200.0, 2000.0, "4", "4100A", "UE", "BUR1", 0, 0, 7, "R1 X"),
        ("24001", 1200.0, 2000.0, "4", "9900Z", "UE", "BUR1", 0, 0, 0, "X"),
        ("33001", 1000.0, 2000.0, "4", None, "CB", "BUR1", 1, 0, 0, "X"),
        ("33001", 1000.0, 2000.0, "4", "8300Z", "UE", "BUR1", 1, 0, 0, "X"),
    ]
    columns = [
        "idcom",
        "X",
        "Y",
        "dteloc",
        "cconac",
        "cconlc",
        "typeact",
        "sprincp",
        "slocal",
        "stoth",
        "catpro2",
    ]
    path = tmp_path / "source.parquet"
    pq.write_table(
        pa.Table.from_pylist([dict(zip(columns, row)) for row in rows]), path
    )
    config = load_jobs_config()
    con = duckdb.connect()
    stage_premises(
        con,
        [path],
        {"33001": "33001", "24001": "24001"},
        {"33001": "A", "24001": "A"},
        config.premises,
        200,
    )
    result = con.sql(
        "SELECT commune, job_group, weight, premises, public_weight "
        "FROM premises_aggregated ORDER BY commune, job_group"
    ).fetchall()
    assert result == [
        ("24001", "FZ", 7.0, 1, 7.0),
        ("24001", "RZ-UZ", 0.0, 1, 0.0),
        ("33001", "BE", 11.0, 2, 5.0),
    ]
    assert (
        con.sql(
            "SELECT count(*) FROM premises_scoped WHERE job_group IS NULL"
        ).fetchone()[0]
        == 2
    )
    assert con.sql(
        "SELECT fallback, count(*) FROM premises_scoped WHERE job_group IS NOT NULL "
        "GROUP BY fallback ORDER BY fallback"
    ).fetchall() == [("none", 1), ("slocal", 1), ("sprincp", 1), ("stoth", 1)]
    assert con.sql("""
        SELECT typeact, vacancy_proxy, weight, premises
        FROM premises_typeact
    """).fetchall() == [("BUR1", True, 1.0, 1)]


def test_negative_surface_is_not_silently_counted(tmp_path: Path) -> None:
    path = tmp_path / "source.parquet"
    pq.write_table(
        pa.Table.from_pylist(
            [
                {
                    "idcom": "33001",
                    "X": 1000.0,
                    "Y": 2000.0,
                    "dteloc": "4",
                    "cconac": "4100A",
                    "cconlc": "UE",
                    "typeact": "BUR1",
                    "sprincp": -1,
                    "slocal": 2,
                    "stoth": 3,
                    "catpro2": "P1",
                }
            ]
        ),
        path,
    )
    with pytest.raises(ValueError, match="surface"):
        stage_premises(
            duckdb.connect(),
            [path],
            {"33001": "33001"},
            {"33001": "A"},
            load_jobs_config().premises,
            200,
        )


def test_division_boundaries_and_gaps(tmp_path: Path) -> None:
    config = load_jobs_config().premises
    expected = {
        division: group
        for group, start, end in (
            ("AZ", 1, 3), ("BE", 5, 39), ("FZ", 41, 43), ("GZ", 45, 47),
            ("HZ", 49, 53), ("IZ", 55, 56), ("JZ-NZ", 58, 82), ("OZ", 84, 84),
            ("PZ", 85, 85), ("QA", 86, 86), ("QB", 87, 88), ("RZ-UZ", 90, 99),
        )
        for division in range(start, end + 1)
    }
    rows = [
        {
            "idcom": "33001",
            "X": division * 200.0,
            "Y": 2000.0,
            "dteloc": "4",
            "cconac": f"{division:02d}00Z",
            "cconlc": "UE",
            "typeact": "BUR1",
            "sprincp": 1,
            "slocal": 0,
            "stoth": 0,
            "catpro2": "P1",
        }
        for division in range(1, 100)
    ]
    path = tmp_path / "source.parquet"
    pq.write_table(pa.Table.from_pylist(rows), path)
    con = duckdb.connect()
    stage_premises(con, [path], {"33001": "33001"}, {"33001": "A"}, config, 200)
    actual = dict(
        con.sql(
            "SELECT CAST(x / 200 AS INTEGER), job_group FROM premises_scoped"
        ).fetchall()
    )
    assert actual == {division: expected.get(division) for division in range(1, 100)}


def test_build_and_resume_premises_with_synthetic_inputs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = load_jobs_config()
    for name in ("jobs.yaml", "origins.yaml", "pilot.yaml", "sources.yaml"):
        path = tmp_path / "config" / name
        path.parent.mkdir(exist_ok=True)
        path.write_text("test", encoding="utf-8")
    for name in ("epci.zip", "passage.zip"):
        (tmp_path / name).write_bytes(b"synthetic")
    osm_dir = tmp_path / "data" / "interim" / "landgrid"
    osm_dir.mkdir(parents=True)
    pq.write_table(pa.table({
        "osm_kind": pa.array([], type=pa.string()),
        "osm_id": pa.array([], type=pa.int64()),
        "geometry_wkb": pa.array([], type=pa.binary()),
        "geometry_type": pa.array([], type=pa.string()),
        "is_building": pa.array([], type=pa.bool_()),
    }), osm_dir / "osm_jobs_2022.parquet")
    for department in ("33", "24"):
        path = tmp_path / f"ff_{department}.parquet"
        pq.write_table(
            pa.Table.from_pylist(
                [
                    {
                        "idcom": "33999" if department == "33" else f"{department}001",
                        "X": 1000.0,
                        "Y": 2000.0,
                        "dteloc": "4",
                        "cconac": "4100A",
                        "cconlc": "UE",
                        "typeact": "BUR1",
                        "sprincp": 10,
                        "slocal": 0,
                        "stoth": 0,
                        "catpro2": "X",
                    }
                ]
            ),
            path,
        )
    monkeypatch.setattr(ff_premises, "load_jobs_config", lambda _: config)
    monkeypatch.setattr(
        ff_premises, "_stage_config_signature",
        lambda root, cfg, stage, year: {
            "jobs": _jobs_config_signature(cfg, stage)
        },
    )
    monkeypatch.setattr(
        ff_premises, "load_pilot_config", lambda _: SimpleNamespace(department="33")
    )
    monkeypatch.setattr(ff_premises, "load_manifest", lambda _: [])
    monkeypatch.setattr(
        ff_premises, "_stage_footprint_contours",
        lambda connection, _: connection.execute(
            "CREATE TEMP TABLE footprint_contours AS "
            "SELECT ST_MakeEnvelope(900, 1900, 1200, 2200) AS geom"
        ),
    )
    monkeypatch.setattr(
        ff_premises,
        "_source_path",
        lambda _, source: Path(
            "epci.zip" if source == config.geography.epci_source else "passage.zip"
        ),
    )
    monkeypatch.setattr(
        ff_premises, "_read_epci_members", lambda *_: {"33001": "A", "24001": "A"}
    )
    monkeypatch.setattr(
        ff_premises,
        "_read_passage",
        lambda *_, **__: {"33001": "33001", "24001": "24001"},
    )
    monkeypatch.setattr(
        ff_premises,
        "load_origins_config",
        lambda _: SimpleNamespace(
            cog_arrondissements={"33999": "33001"},
            vintages={2022: SimpleNamespace(parquet_pattern="ff_{department}.parquet")},
            downscale=SimpleNamespace(cell_resolution_m=200),
        ),
    )
    result = ff_premises.build_premises(2021, tmp_path)
    public_checkpoint = result.with_name(
        config.public_sites.ff_checkpoint_pattern.format(year=2021)
    )
    public_metadata = result.with_name(
        config.public_sites.ff_checkpoint_meta_pattern.format(year=2021)
    )
    assert public_checkpoint.is_file()
    public_state = json.loads(public_metadata.read_text(encoding="utf-8"))
    assert public_state["outputs"] == _file_signatures([public_checkpoint], tmp_path)
    assert public_state["signature"]["version"] == 2
    assert duckdb.connect().execute(
        "SELECT count(*) FROM read_parquet(?)", [str(public_checkpoint)]
    ).fetchone() == (2,)
    assert duckdb.connect().execute(
        "SELECT sum(weight), count(*) FROM read_parquet(?)", [str(result)]
    ).fetchone() == (20.0, 2)
    mtime = result.stat().st_mtime_ns
    report_path = result.with_name("jobs_ff_premises_2021_report.md")
    summary = result.with_name(config.premises.summary_pattern.format(year=2021))
    legacy = json.loads(summary.read_text(encoding="utf-8"))
    legacy["outputs"].update(_file_signatures([report_path], tmp_path))
    summary.write_text(json.dumps(legacy), encoding="utf-8")
    original_report = report_path.read_text(encoding="utf-8")
    report_path.write_text("changed report", encoding="utf-8")
    config.public_sites.amenity["OZ"].append("synthetic_change")
    assert ff_premises.build_premises(2021, tmp_path) == result
    assert result.stat().st_mtime_ns == mtime
    report_path.write_text(original_report, encoding="utf-8")
    report = result.with_name("jobs_ff_premises_2021_report.md").read_text(
        encoding="utf-8"
    )
    assert "<50" in report
    assert "all groups" in report
