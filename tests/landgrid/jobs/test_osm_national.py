import os
from pathlib import Path

import duckdb
import pytest
from common.duckdb_io import open_connection
from landgrid.jobs import osm_public
from landgrid.jobs.osm_public import AreaGeometry, clip_national_jobs
from landgrid.osm import national


def _square(x0: float, y0: float, x1: float, y1: float) -> str:
    return f"ST_MakeEnvelope({x0}, {y0}, {x1}, {y1})"


def _feature(osm_id: int, box: tuple[float, float, float, float]) -> str:
    return (
        f"SELECT 2022::INTEGER AS year, 'way' AS osm_kind, {osm_id}::BIGINT AS osm_id,"
        " MAP {'building': 'yes'} AS tags, true AS is_building,"
        " false AS is_public_amenity, false AS is_public_office,"
        " false AS is_agricultural_land, false AS is_farm_building,"
        " false AS is_construction,"
        f" 'POLYGON' AS geometry_type, ST_AsWKB({_square(*box)}) AS geometry_wkb"
    )


@pytest.fixture
def national_dir(tmp_path: Path) -> Path:
    connection = open_connection()
    connection.execute("LOAD spatial")
    directory = tmp_path / "national"
    directory.mkdir()
    # Departments A and B side by side (100 km squares); C is far away.
    connection.execute(
        f"""
        COPY (
            SELECT 'A' AS departement,
                   ST_AsWKB({_square(0, 0, 100000, 100000)}) AS geom_wkb
            UNION ALL SELECT 'B', ST_AsWKB({_square(100000, 0, 200000, 100000)})
            UNION ALL SELECT 'C', ST_AsWKB({_square(900000, 0, 1000000, 100000)})
        ) TO '{directory.as_posix()}/departments.parquet' (FORMAT PARQUET)
        """
    )
    features = " UNION ALL ".join(
        [
            _feature(1, (10000, 10000, 20000, 20000)),
            _feature(2, (150000, 10000, 160000, 20000)),
            _feature(3, (950000, 10000, 960000, 20000)),
            _feature(4, (300000, 10000, 310000, 20000)),
        ]
    )
    connection.execute(
        f"COPY ({features}) TO '{directory.as_posix()}/all.parquet' (FORMAT PARQUET)"
    )
    national.partition_by_department(
        connection, directory / "all.parquet", directory, "osm_jobs_2022",
        "ST_GeomFromWKB(geometry_wkb)",
    )
    connection.close()
    return directory


def test_partition_assigns_centroid_department_or_nearest(national_dir):
    rows = duckdb.connect().execute(
        f"""
        SELECT osm_id, dept FROM read_parquet(
            '{national_dir.as_posix()}/osm_jobs_2022/*/*.parquet',
            hive_partitioning=true
        ) ORDER BY osm_id
        """
    ).fetchall()
    assert rows == [(1, "A"), (2, "B"), (3, "C"), (4, "B")]


def test_clip_reads_nearby_departments_and_clips_geometry(
    national_dir, tmp_path, caplog, monkeypatch
):
    connection = open_connection()
    connection.execute("LOAD spatial")
    area = connection.execute(
        f"SELECT ST_AsWKB({_square(0, 0, 15000, 100000)})"
    ).fetchone()[0]
    output = tmp_path / "area.parquet"
    count = clip_national_jobs(
        connection, national_dir, output, AreaGeometry(bytes(area), 1), year=2022
    )
    rows = connection.execute(
        "SELECT osm_id, geometry_type, ST_Area(ST_GeomFromWKB(geometry_wkb)) "
        f"FROM read_parquet('{output.as_posix()}')"
    ).fetchall()
    assert count == 1
    assert "Clipped national OSM jobs partitions in" in caplog.text
    assert "Compared and published OSM jobs clip in" in caplog.text
    assert rows == [(1, "POLYGON", 5000.0 * 10000.0)]

    before = output.stat().st_mtime_ns
    with monkeypatch.context() as patch:
        def unexpected(*_args, **_kwargs):
            pytest.fail("valid clipped output should be reused without comparison")

        patch.setattr(osm_public, "_same_clip", unexpected)
        assert clip_national_jobs(
            connection, national_dir, output, AreaGeometry(bytes(area), 1), year=2022
        ) == 1
    assert output.stat().st_mtime_ns == before

    source = next((national_dir / "osm_jobs_2022" / "dept=A").glob("*.parquet"))
    stat = source.stat()
    os.utime(source, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000_000))
    compared = []
    same = osm_public._same_clip

    def tracked(*args):
        compared.append(True)
        return same(*args)

    with monkeypatch.context() as patch:
        patch.setattr(osm_public, "_same_clip", tracked)
        clip_national_jobs(
            connection, national_dir, output, AreaGeometry(bytes(area), 1), year=2022
        )
    assert compared
    assert output.stat().st_mtime_ns == before

    stat = output.stat()
    os.utime(output, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000_000))
    compared.clear()
    with monkeypatch.context() as patch:
        patch.setattr(osm_public, "_same_clip", tracked)
        clip_national_jobs(
            connection, national_dir, output, AreaGeometry(bytes(area), 1), year=2022
        )
    assert compared

    bigger = connection.execute(
        f"SELECT ST_AsWKB({_square(0, 0, 18000, 100000)})"
    ).fetchone()[0]
    clip_national_jobs(
        connection, national_dir, output, AreaGeometry(bytes(bigger), 1), year=2022
    )
    assert connection.execute(
        "SELECT ST_Area(ST_GeomFromWKB(geometry_wkb)) FROM read_parquet(?)",
        [str(output)],
    ).fetchone()[0] == 8000.0 * 10000.0
