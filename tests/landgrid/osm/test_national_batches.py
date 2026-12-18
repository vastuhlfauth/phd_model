import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import duckdb
import pytest
from common.resources import load_resources, national_resources
from landgrid.osm import extract, national


def test_write_departments_rejects_null_codes_before_writing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    con = duckdb.connect()
    con.execute("LOAD spatial")
    con.execute("""
        CREATE TABLE contours AS
        SELECT '33'::VARCHAR departement, ST_MakeEnvelope(0, 0, 1, 1) geom
        UNION ALL
        SELECT NULL::VARCHAR, ST_MakeEnvelope(1, 0, 2, 1)
    """)
    monkeypatch.setattr(national, "contours_table", lambda *_: "contours")
    with pytest.raises(ValueError, match="null.*departement"):
        national.write_departments(con, tmp_path / "contours", tmp_path / "output")
    assert not (tmp_path / "output" / national.DEPARTMENTS_FILE).exists()
    con.close()


def test_write_departments_rejects_cached_null_codes(tmp_path: Path) -> None:
    con = duckdb.connect()
    target = tmp_path / national.DEPARTMENTS_FILE
    con.execute(
        "COPY (SELECT NULL::VARCHAR departement, 'geometry'::BLOB geom_wkb) TO ?",
        [str(target)],
    )
    with pytest.raises(ValueError, match="null.*departement"):
        national.write_departments(con, tmp_path / "unused", tmp_path)
    con.close()


def test_national_spill_limit_is_configured(tmp_path: Path) -> None:
    config = tmp_path / "config"
    config.mkdir()
    (config / "national_osm.yaml").write_text(
        "spill_limit_gb: 3\ngrid_cells_per_degree: 20\nhash_buckets: 4\n"
        "spill_sample_interval_s: 0.5\n", "utf-8"
    )
    con = duckdb.connect()
    try:
        national.configure_spill_limit(con, tmp_path)
        limit = con.execute(
            "SELECT current_setting('max_temp_directory_size')"
        ).fetchone()[0]
        assert limit == "2.7 GiB"
    finally:
        con.close()


@pytest.mark.parametrize("value", ["0", "-1", "true", "'invalid'"])
def test_national_spill_limit_rejects_invalid_values(
    tmp_path: Path, value: str
) -> None:
    config = tmp_path / "config"
    config.mkdir()
    (config / "national_osm.yaml").write_text(
        f"spill_limit_gb: {value}\ngrid_cells_per_degree: 20\nhash_buckets: 4\n"
        "spill_sample_interval_s: 0.5\n",
        "utf-8",
    )
    con = duckdb.connect()
    try:
        with pytest.raises(ValueError, match="spill_limit_gb"):
            national.configure_spill_limit(con, tmp_path)
    finally:
        con.close()


def test_national_spill_is_cleaned_after_failure(tmp_path: Path) -> None:
    root = Path(__file__).resolve().parents[3]
    resources = load_resources(root / "config" / "resources.yaml")
    with pytest.raises(RuntimeError, match="failure"):
        with national_resources(resources, tmp_path):
            directories = list(resources.spill_root(tmp_path).glob("national_*"))
            assert len(directories) == 1
            (directories[0] / "spill.tmp").write_bytes(b"synthetic spill")
            raise RuntimeError("failure")
    assert not list(resources.spill_root(tmp_path).glob("national_*"))


def test_node_grid_indexes_all_nodes_without_losing_outside_points(
    tmp_path: Path,
) -> None:
    con = duckdb.connect()
    con.execute("LOAD spatial")
    candidates = tmp_path / "candidates.parquet"
    departments = tmp_path / "departments.parquet"
    output = tmp_path / "node_index.parquet"
    con.execute("""
        COPY (
            SELECT * FROM (VALUES
                ('node', 1, -0.65, 44.05),
                ('node', 2, -0.35, 44.05),
                ('node', 3,  0.20, 44.05),
                ('node', 4, NULL, NULL),
                ('way', 10, NULL, NULL)
            ) t(kind, id, lon, lat)
        ) TO ? (FORMAT PARQUET)
    """, [str(candidates)])
    con.execute("""
        COPY (
            SELECT 'A' departement, ST_AsWKB(ST_Transform(
                ST_MakeEnvelope(-0.7,43.9,-0.5,44.2),
                'EPSG:4326','EPSG:3035',true)) geom_wkb
            UNION ALL
            SELECT 'B', ST_AsWKB(ST_Transform(
                ST_MakeEnvelope(-0.5,43.9,-0.3,44.2),
                'EPSG:4326','EPSG:3035',true))
        ) TO ? (FORMAT PARQUET)
    """, [str(departments)])
    national.build_node_grid_index(
        con, candidates, departments, output, cells_per_degree=20
    )
    rows = con.execute(
        "SELECT id, batch FROM read_parquet(?) ORDER BY id", [str(output)]
    ).fetchall()
    assert rows == [(1, "A"), (2, "B"), (3, "B"), (4, "XX")]
    con.close()


def test_node_grid_requires_department_geometries(tmp_path: Path) -> None:
    con = duckdb.connect()
    con.execute("LOAD spatial")
    candidates = tmp_path / "candidates.parquet"
    departments = tmp_path / "departments.parquet"
    con.execute(
        "COPY (SELECT 'node' kind, 1 id, 0.0 lon, 44.0 lat) TO ?",
        [str(candidates)],
    )
    con.execute(
        "COPY (SELECT NULL::VARCHAR departement, NULL::BLOB geom_wkb WHERE false) "
        "TO ?",
        [str(departments)],
    )
    with pytest.raises(ValueError, match="department"):
        national.build_node_grid_index(
            con, candidates, departments, tmp_path / "nodes.parquet",
            cells_per_degree=20,
        )
    con.close()


def test_batch_index_uses_node_and_way_partitions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    con = duckdb.connect()
    con.execute("LOAD spatial")
    candidates = tmp_path / "candidates.parquet"
    departments = tmp_path / "departments.parquet"
    output = tmp_path / "index.parquet"
    con.execute("""
        COPY (SELECT * FROM (VALUES
            ('node',1,map(),NULL::BIGINT[],44.0,-0.6,NULL::VARCHAR[]),
            ('node',2,map {'amenity':'school'},NULL,44.0,-0.4,NULL),
            ('way',10,map {'building':'school'},[1,2],NULL,NULL,NULL),
            ('way',11,map(),[2,1],NULL,NULL,NULL),
            ('relation',20,map {'building':'school'},[11],NULL,NULL,['way']),
            ('relation',21,map {'building':'school'},[999],NULL,NULL,['way'])
        ) t(kind,id,tags,refs,lat,lon,ref_types)) TO ? (FORMAT PARQUET)
    """, [str(candidates)])
    con.execute("""
        COPY (
            SELECT 'A' departement, ST_AsWKB(ST_Transform(
                ST_MakeEnvelope(-0.7,43.9,-0.5,44.2),
                'EPSG:4326','EPSG:3035',true)) geom_wkb
            UNION ALL
            SELECT 'B', ST_AsWKB(ST_Transform(
                ST_MakeEnvelope(-0.5,43.9,-0.3,44.2),
                'EPSG:4326','EPSG:3035',true))
        ) TO ? (FORMAT PARQUET)
    """, [str(departments)])
    write_stage = extract._write_parquet_stage

    def interrupt(connection, query, path):
        if path.parent.name == "way_anchors":
            raise OSError("synthetic write failure")
        write_stage(connection, query, path)

    monkeypatch.setattr(extract, "_write_parquet_stage", interrupt)
    with pytest.raises(OSError, match="synthetic write failure"):
        national._batch_index(
            con, candidates, departments, output,
            "w.tags['building'] IS NOT NULL", "n.tags['amenity'] IS NOT NULL",
            cells_per_degree=20, hash_buckets=4,
        )
    assert not list(tmp_path.glob("anchor_*"))
    assert not output.exists()
    monkeypatch.setattr(extract, "_write_parquet_stage", write_stage)
    national._batch_index(
        con, candidates, departments, output,
        "w.tags['building'] IS NOT NULL", "n.tags['amenity'] IS NOT NULL",
        cells_per_degree=20, hash_buckets=4,
    )
    rows = con.execute(
        "SELECT kind, id, batch FROM read_parquet(?) ORDER BY kind, id",
        [str(output)],
    ).fetchall()
    assert rows == [
        ("node", 2, "B"), ("relation", 20, "B"), ("relation", 21, "XX"),
        ("way", 10, "A"),
    ]
    con.close()


def test_batch_index_handles_no_ways_or_relations(tmp_path: Path) -> None:
    con = duckdb.connect()
    con.execute("LOAD spatial")
    candidates = tmp_path / "candidates.parquet"
    departments = tmp_path / "departments.parquet"
    output = tmp_path / "index.parquet"
    con.execute("""
        COPY (SELECT 'node' kind, 1::BIGINT id, map {'amenity':'school'} tags,
              NULL::BIGINT[] refs, 44.0 lat, 0.0 lon,
              NULL::VARCHAR[] ref_types) TO ? (FORMAT PARQUET)
    """, [str(candidates)])
    con.execute("""
        COPY (SELECT '25' departement, ST_AsWKB(ST_Transform(
              ST_MakeEnvelope(-1,43,1,45), 'EPSG:4326','EPSG:3035',true))
              geom_wkb) TO ? (FORMAT PARQUET)
    """, [str(departments)])
    national._batch_index(
        con, candidates, departments, output,
        "w.tags['building'] IS NOT NULL", "n.tags['amenity'] IS NOT NULL",
        cells_per_degree=20, hash_buckets=4,
    )
    assert con.execute(
        "SELECT kind, id, batch FROM read_parquet(?)", [str(output)]
    ).fetchall() == [("node", 1, "25")]
    con.close()


def test_candidate_count_command(tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    con = duckdb.connect()
    candidates = tmp_path / "candidates.parquet"
    con.execute("""
        COPY (SELECT * FROM (VALUES ('node'), ('node'), ('way'), ('relation')) t(kind))
        TO ? (FORMAT PARQUET)
    """, [str(candidates)])
    con.close()
    assert national.main(["counts", "--candidates", str(candidates)]) == 0
    assert "nodes=2 ways=1 relations=1" in capsys.readouterr().out


def test_benchmark_area_uses_only_two_requested_departments(tmp_path: Path) -> None:
    con = duckdb.connect()
    con.execute("LOAD spatial")
    departments = tmp_path / "departments.parquet"
    con.execute("""
        COPY (
            SELECT code AS departement, ST_AsWKB(ST_Transform(
                ST_MakeEnvelope(x, 44, x + 0.2, 44.2),
                'EPSG:4326', 'EPSG:3035', true)) AS geom_wkb
            FROM (VALUES ('25', 0.0), ('90', 0.3), ('33', 4.0)) t(code, x)
        ) TO ? (FORMAT PARQUET)
    """, [str(departments)])
    wkb = national.benchmark_area_wkb(con, departments, ("25", "90"))
    minimum, maximum = con.execute("""
        SELECT ST_XMin(g), ST_XMax(g) FROM (
            SELECT ST_Envelope(ST_Transform(ST_GeomFromWKB(?),
                   'EPSG:3035','EPSG:4326',true)) g
        )
    """, [wkb]).fetchone()
    assert minimum == pytest.approx(0.0, abs=0.01)
    assert maximum == pytest.approx(0.5, abs=0.01)
    with pytest.raises(ValueError, match="department"):
        national.benchmark_area_wkb(con, departments, ("25", "99"))
    con.close()


def test_benchmark_requires_separate_output_directory() -> None:
    with pytest.raises(SystemExit):
        national.main(["jobs", "--year", "2022", "--benchmark", "25", "90"])


def test_spill_observer_records_temporary_bytes(tmp_path: Path) -> None:
    (tmp_path / "spill.tmp").write_bytes(b"synthetic spill")
    with national.observe_spill(tmp_path, 0.1) as observation:
        assert observation.peak_bytes == len(b"synthetic spill")


def test_jobs_benchmark_uses_box_and_separate_outputs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from landgrid.jobs import osm_public

    config_dir = tmp_path / "config"
    config_dir.mkdir()
    (config_dir / "national_osm.yaml").write_text(
        "spill_limit_gb: 3\ngrid_cells_per_degree: 20\nhash_buckets: 4\n"
        "spill_sample_interval_s: 0.5\n", "utf-8"
    )
    pbf = tmp_path / "source.pbf"
    pbf.write_bytes(b"synthetic")
    output = tmp_path / "benchmark"
    output.mkdir()
    con = duckdb.connect()
    con.execute("LOAD spatial")
    con.execute("""
        COPY (SELECT code AS departement, ST_AsWKB(ST_Transform(
            ST_MakeEnvelope(x, 44, x + 0.2, 44.2),
            'EPSG:4326', 'EPSG:3035', true)) AS geom_wkb
            FROM (VALUES ('25', 0.0), ('90', 0.3)) t(code, x))
        TO ? (FORMAT PARQUET)
    """, [str(output / "departments.parquet")])
    con.close()
    pilot = SimpleNamespace(halo_km=50, paths={"interim": "interim"})
    monkeypatch.setattr(osm_public, "load_manifest", lambda *args: [])
    monkeypatch.setattr(osm_public, "load_pilot_config", lambda *args: pilot)
    monkeypatch.setattr(osm_public, "_source_path", lambda *args: pbf)
    monkeypatch.setattr(
        osm_public, "_latest_contours_source", lambda *args: SimpleNamespace(id="c")
    )
    monkeypatch.setattr(national, "write_departments", lambda *args: None)
    monkeypatch.setattr(osm_public, "_candidate_stage_is_valid", lambda *args: False)
    monkeypatch.setattr(osm_public, "_feature_counts", lambda *args: (1, 0, 0, 0, 0, 0))
    monkeypatch.setattr(
        national, "assemble_partitioned",
        lambda *args, **kwargs: {
            "features": 1, "unlocated_relations": 0, "unlocated_other": 0,
        },
    )
    areas = []

    def write_candidates(connection, _pbf, _checkpoint, candidate, _signature):
        bounds = connection.execute("""
            SELECT ST_XMax(ST_Envelope(ST_Transform(
                geom, 'EPSG:3035', 'EPSG:4326', true))) FROM _osm_jobs_area
        """).fetchone()[0]
        areas.append(bounds)
        connection.execute(
            "COPY (SELECT 'node' AS kind) TO ? (FORMAT PARQUET)", [str(candidate)]
        )

    monkeypatch.setattr(osm_public, "_write_candidate_stage", write_candidates)
    assert osm_public.run_national(
        tmp_path, 2022, pbf, output, benchmark_departments=("25", "90")
    ) == 0
    assert areas == [pytest.approx(0.5, abs=0.01)]
    summary = next((tmp_path / "logs").glob("*_benchmark_d25_d90_summary.md"))
    assert "Candidate nodes / ways / relations: 1 / 0 / 0" in summary.read_text(
        encoding="utf-8"
    )
    with pytest.raises(ValueError, match="outside national"):
        osm_public.run_national(
            tmp_path, 2022, pbf, None, benchmark_departments=("25", "90")
        )


def test_partitioned_nature_keeps_cross_boundary_relation_and_resumes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    con = duckdb.connect()
    con.execute("LOAD spatial")
    con.execute("""
        CREATE TABLE candidates (
            kind VARCHAR, id BIGINT, tags MAP(VARCHAR, VARCHAR), refs BIGINT[],
            lat DOUBLE, lon DOUBLE, ref_types VARCHAR[], ref_roles VARCHAR[]
        );
        INSERT INTO candidates VALUES
        ('node',1,map(),NULL,44.0,-0.6,NULL,NULL),
        ('node',2,map(),NULL,44.0,-0.4,NULL,NULL),
        ('node',3,map(),NULL,44.1,-0.4,NULL,NULL),
        ('node',4,map(),NULL,44.1,-0.6,NULL,NULL),
        ('way',10,map(),[1,2,3],NULL,NULL,NULL,NULL),
        ('way',11,map(),[3,4,1],NULL,NULL,NULL,NULL),
        ('relation',20,map {'natural':'wood'},[10,11],NULL,NULL,
         ['way','way'],['outer','outer']),
        ('relation',21,map {'natural':'wood'},[999],NULL,NULL,['way'],['outer'])
    """)
    candidates = tmp_path / "candidates.parquet"
    con.execute("COPY candidates TO ? (FORMAT PARQUET)", [str(candidates)])
    con.execute("""
        COPY (
            SELECT 'A' departement, ST_AsWKB(ST_Transform(
                ST_MakeEnvelope(-0.7,43.9,-0.5,44.2),
                'EPSG:4326','EPSG:3035',true)) geom_wkb
            UNION ALL
            SELECT 'B', ST_AsWKB(ST_Transform(
                ST_MakeEnvelope(-0.5,43.9,-0.3,44.2),
                'EPSG:4326','EPSG:3035',true))
        ) TO ? (FORMAT PARQUET)
    """, [str(tmp_path / "departments.parquet")])
    original_hash = national._assembly_code_hash
    monkeypatch.setattr(
        national, "_assembly_code_hash", lambda: national._PRE_RETRY_ASSEMBLY_HASH
    )
    real_rename = Path.rename

    def locked(self, destination):
        if self.name == ".nature_features_2023.pending":
            raise PermissionError("locked")
        return real_rename(self, destination)

    from common import fileio

    monkeypatch.setattr(Path, "rename", locked)
    monkeypatch.setattr(fileio.time, "sleep", lambda delay: None)
    args = (
        con, candidates, tmp_path, tmp_path / "checkpoint",
        "nature_features_2023", "nature", 2023,
        "w.tags['natural'] = 'wood'", "n.tags['natural'] = 'wood'",
        "tags['natural'] = 'wood'",
    )
    with pytest.raises(PermissionError, match="locked"):
        national.assemble_partitioned(*args, cells_per_degree=20, hash_buckets=4)
    markers = sorted((tmp_path / "checkpoint" / "assembly").glob("*.json"))
    before = [p.stat().st_mtime_ns for p in markers]
    monkeypatch.setattr(Path, "rename", real_rename)
    monkeypatch.setattr(national, "_assembly_code_hash", original_hash)

    def no_reassembly(*args, **kwargs):
        raise AssertionError("must only promote completed pending output")

    monkeypatch.setattr(national, "_batch_index", no_reassembly)
    monkeypatch.setattr(national, "_batch_candidates", no_reassembly)
    monkeypatch.setattr(national.shutil, "copy2", no_reassembly)
    con.close()
    counts = national.assemble_partitioned(
        *args, cells_per_degree=20, hash_buckets=4, resume_completed=True,
    )
    assert counts["unlocated_relations"] == 1
    with duckdb.connect() as reader:
        reader.execute("LOAD spatial")
        rows = reader.execute(
            "SELECT dept, osm_id, ST_Area(geom) > 0 FROM read_parquet(?, "
            "hive_partitioning=true) ORDER BY dept",
            [str(tmp_path / "nature_features_2023" / "*" / "*.parquet")],
        ).fetchall()
    assert rows == [("A", 20, True), ("B", 20, True)]
    assert markers
    national.assemble_partitioned(
        *args, cells_per_degree=20, hash_buckets=4, resume_completed=True,
    )
    assert [p.stat().st_mtime_ns for p in markers] == before
    next((tmp_path / "nature_features_2023").glob("dept=*/*.parquet")).unlink()
    with pytest.raises(FileExistsError, match="incomplete national output"):
        national.assemble_partitioned(
            *args, cells_per_degree=20, hash_buckets=4, resume_completed=True,
        )


def test_jobs_resume_batches_and_do_not_clip_to_national_boundary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from landgrid.jobs.osm_public import _feature_counts

    con = duckdb.connect()
    con.execute("LOAD spatial")
    con.execute("""
        CREATE TABLE candidates (
            kind VARCHAR, id BIGINT, tags MAP(VARCHAR, VARCHAR), refs BIGINT[],
            lat DOUBLE, lon DOUBLE, ref_types VARCHAR[], ref_roles VARCHAR[]
        );
        INSERT INTO candidates VALUES
        ('node',1,map(),NULL,44.0,-0.65,NULL,NULL),
        ('node',2,map(),NULL,44.0,-0.2,NULL,NULL),
        ('node',3,map(),NULL,44.1,-0.2,NULL,NULL),
        ('node',4,map(),NULL,44.1,-0.65,NULL,NULL),
        ('node',5,map {'amenity':'school'},NULL,44.05,-0.4,NULL,NULL),
        ('way',10,map {'building':'school'},[1,2,3,4,1],NULL,NULL,NULL,NULL),
        ('way',11,map(),[1,2,1],NULL,NULL,NULL,NULL),
        ('relation',20,map {'building':'school'},[11],NULL,NULL,['way'],['outer'])
    """)
    candidates = tmp_path / "candidates.parquet"
    con.execute("COPY candidates TO ? (FORMAT PARQUET)", [str(candidates)])
    con.execute("""
        COPY (
            SELECT 'A' departement, ST_AsWKB(ST_Transform(
                ST_MakeEnvelope(-0.7,43.9,-0.5,44.2),
                'EPSG:4326','EPSG:3035',true)) geom_wkb
            UNION ALL
            SELECT 'B', ST_AsWKB(ST_Transform(
                ST_MakeEnvelope(-0.5,43.9,-0.3,44.2),
                'EPSG:4326','EPSG:3035',true))
        ) TO ? (FORMAT PARQUET)
    """, [str(tmp_path / "departments.parquet")])
    original = extract._write_parquet_stage

    def interrupt(connection, query, output):
        if output.parent.name == "batch_B" and output.name == "candidates.parquet":
            raise RuntimeError("interrupted")
        original(connection, query, output)

    args = (
        con, candidates, tmp_path, tmp_path / "checkpoint", "osm_jobs_2022",
        "jobs", 2022, "w.tags['building'] IS NOT NULL",
        "n.tags['amenity'] IS NOT NULL", "true",
    )
    real_code_hash = national._assembly_code_hash
    monkeypatch.setattr(
        national, "_assembly_code_hash", lambda: national._LEGACY_JOBS_ASSEMBLY_HASH
    )
    monkeypatch.setattr(extract, "_write_parquet_stage", interrupt)
    with pytest.raises(RuntimeError, match="interrupted"):
        national.assemble_partitioned(*args, cells_per_degree=20, hash_buckets=4)
    marker = tmp_path / "checkpoint" / "assembly" / "batch_A.json"
    stamp = marker.stat().st_mtime_ns
    counts = json.loads(marker.read_text(encoding="utf-8"))["counts"]
    assert counts["skipped_geometry"] == 1
    index = tmp_path / "checkpoint" / "assembly" / "index.parquet"
    index_stamp = index.stat().st_mtime_ns
    monkeypatch.setattr(extract, "_write_parquet_stage", original)
    monkeypatch.setattr(national, "_assembly_code_hash", real_code_hash)
    national.assemble_partitioned(
        *args, cells_per_degree=20, hash_buckets=4, resume_legacy_jobs=True,
    )
    assert marker.stat().st_mtime_ns == stamp
    assert index.stat().st_mtime_ns == index_stamp
    rows = con.execute(
        "SELECT osm_kind, osm_id, geometry_wkb FROM read_parquet(?, "
        "hive_partitioning=true) ORDER BY osm_kind, osm_id",
        [str(tmp_path / "osm_jobs_2022" / "*" / "*.parquet")],
    ).fetchall()
    assert [(row[0], row[1]) for row in rows] == [("node", 5), ("way", 10)]
    assert _feature_counts(
        con, tmp_path / "osm_jobs_2022" / "*" / "*.parquet"
    )[0] == 2
    area = con.execute("SELECT ST_Area(ST_GeomFromWKB(?))", [rows[1][2]]).fetchone()[0]
    reference = con.execute("""
        SELECT ST_Area(ST_MakePolygon(ST_MakeLine(list(
            ST_Transform(ST_Point(lon,lat), 'EPSG:4326','EPSG:3035',true)
            ORDER BY seq))))
        FROM (SELECT * FROM (VALUES
            (1,-0.65,44.0),(2,-0.2,44.0),(3,-0.2,44.1),
            (4,-0.65,44.1),(5,-0.65,44.0)) t(seq,lon,lat))
    """).fetchone()[0]
    assert area == pytest.approx(reference)


@pytest.mark.parametrize("family,year", [("jobs", 2022), ("nature", 2023)])
def test_national_pass_reuses_verified_existing_candidates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, family: str, year: int,
) -> None:
    from landgrid.jobs import osm_public
    from landgrid.nature import pipeline

    config_dir = tmp_path / "config"
    config_dir.mkdir()
    (config_dir / "national_osm.yaml").write_text(
        "spill_limit_gb: 3\ngrid_cells_per_degree: 20\nhash_buckets: 4\n"
        "spill_sample_interval_s: 0.5\n", "utf-8"
    )
    pbf = tmp_path / "source.pbf"
    pbf.write_bytes(b"synthetic")
    directory = tmp_path / "national"
    directory.mkdir()
    con = duckdb.connect()
    con.execute("LOAD spatial")
    con.execute(
        "COPY (SELECT '33' departement, "
        "ST_AsWKB(ST_MakeEnvelope(0,0,100,100)) geom_wkb) TO ? (FORMAT PARQUET)",
        [str(directory / "departments.parquet")],
    )
    area = national.national_area_wkb(con, directory, 50)
    con.close()
    checkpoint = directory / (
        f"osm_jobs_{year}_checkpoint" if family == "jobs"
        else f"nature_{year}_checkpoint"
    )
    checkpoint.mkdir()
    candidate = checkpoint / "candidates.parquet"
    con = duckdb.connect()
    con.execute("""
        COPY (SELECT 'node' kind, 1::BIGINT id, map() tags, NULL::BIGINT[] refs,
        44.0 lat, 0.0 lon, NULL::VARCHAR[] ref_types, NULL::VARCHAR[] ref_roles)
        TO ? (FORMAT PARQUET)
    """, [str(candidate)])
    con.close()
    pilot = SimpleNamespace(halo_km=50, paths={"interim": "interim"})
    monkeypatch.setattr(national, "write_departments", lambda *args: None)
    seen = []
    monkeypatch.setattr(
        national, "assemble_partitioned",
        lambda connection, path, *args, **kwargs: seen.append(path) or {
            "features": 1, "unlocated_relations": 0, "unlocated_other": 0,
        },
    )
    if family == "jobs":
        monkeypatch.setattr(osm_public, "load_manifest", lambda *args: [])
        monkeypatch.setattr(osm_public, "load_pilot_config", lambda *args: pilot)
        monkeypatch.setattr(osm_public, "_source_path", lambda *args: pbf)
        monkeypatch.setattr(
            osm_public, "_source_for_year", lambda *args: SimpleNamespace(id="pbf")
        )
        monkeypatch.setattr(
            osm_public, "_latest_contours_source",
            lambda *args: SimpleNamespace(id="contours"),
        )
        monkeypatch.setattr(
            osm_public, "_feature_counts", lambda *args: (1, 0, 0, 0, 0, 0)
        )
        monkeypatch.setattr(
            osm_public, "_write_candidate_stage",
            lambda *args: pytest.fail("candidate PBF must not be rescanned"),
        )
        signature = osm_public._run_signature(
            pbf, osm_public.AreaGeometry(area, 0), year
        )
        (checkpoint / "candidates.json").write_text(json.dumps({
            "signature": signature, "columns": sorted(osm_public._CANDIDATE_COLUMNS),
        }), encoding="utf-8")
        assert osm_public.run_national(tmp_path, year, pbf, directory) == 0
    else:
        tags = {"forest": [{"natural": "wood"}]}
        config = SimpleNamespace(snapshots={year: "pbf"}, contours_source="contours",
                                 class_tags=tags)
        monkeypatch.setattr(pipeline, "load_nature_config", lambda *args: config)
        monkeypatch.setattr(pipeline, "load_manifest", lambda *args: [])
        monkeypatch.setattr(pipeline, "load_pilot_config", lambda *args: pilot)
        monkeypatch.setattr(pipeline, "_find_source", lambda *args: None)
        monkeypatch.setattr(pipeline, "_source_path", lambda *args: pbf)
        monkeypatch.setattr(
            extract, "_write_candidate_stage",
            lambda *args: pytest.fail("candidate PBF must not be rescanned"),
        )
        rules = pipeline._tag_filter("tags", tags, include_coastline=True)
        original = hashlib.sha256(
            f"{pbf.stat().st_size}:{area.hex()}:unlocated".encode()
        ).hexdigest()
        signature = pipeline._candidate_signature(pbf, original, rules, rules)
        (checkpoint / "candidates.json").write_text(json.dumps({
            "signature": signature, "outputs": pipeline._output_signatures([candidate]),
        }), encoding="utf-8")
        assert pipeline.run_national(tmp_path, year, pbf, directory) == 0
    assert seen == [candidate]
    saved = json.loads((checkpoint / "candidates.json").read_text("utf-8"))
    saved["signature"] = "previous-run-signature"
    (checkpoint / "candidates.json").write_text(json.dumps(saved), encoding="utf-8")
    seen.clear()
    run = osm_public.run_national if family == "jobs" else pipeline.run_national
    with pytest.raises(ValueError, match="unverified"):
        run(tmp_path, year, pbf, directory)
    assert run(tmp_path, year, pbf, directory, resume_candidates=True) == 0
    assert seen == [candidate]
