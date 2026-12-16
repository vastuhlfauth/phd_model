from pathlib import Path

import pytest
from common.duckdb_io import open_connection
from landgrid.nature.pipeline import _clip_national_features
from landgrid.osm import national


def _square(x0: float, y0: float, x1: float, y1: float) -> str:
    return f"ST_MakeEnvelope({x0}, {y0}, {x1}, {y1})"


@pytest.fixture
def national_dir(tmp_path: Path) -> Path:
    connection = open_connection()
    connection.execute("LOAD spatial")
    directory = tmp_path / "national"
    directory.mkdir()
    # Three 100 km départements in a row, and D 600 km away.
    connection.execute(
        f"""
        COPY (
            SELECT 'A' AS departement,
                   ST_AsWKB({_square(0, 0, 100000, 100000)}) AS geom_wkb
            UNION ALL SELECT 'B', ST_AsWKB({_square(100000, 0, 200000, 100000)})
            UNION ALL SELECT 'C', ST_AsWKB({_square(200000, 0, 300000, 100000)})
            UNION ALL SELECT 'D', ST_AsWKB({_square(900000, 0, 1000000, 100000)})
        ) TO '{directory.as_posix()}/departments.parquet' (FORMAT PARQUET)
        """
    )
    # A river from the far west of A to the far east of C (centroid in B), a
    # small pond in A, a feature in the sea 5 km from D, and an unlocated relation.
    connection.execute(
        f"""
        COPY (
            SELECT 'way' AS osm_kind, 1::BIGINT AS osm_id,
                   MAP {{'waterway': 'river'}} AS tags,
                   ST_GeomFromText('LINESTRING(1000 50000, 299000 50000)') AS geom
            UNION ALL SELECT 'way', 2, MAP {{'natural': 'water'}},
                   {_square(10000, 10000, 11000, 11000)}
            UNION ALL SELECT 'way', 3, MAP {{'natural': 'water'}},
                   {_square(895000, 50000, 897000, 52000)}
            UNION ALL SELECT 'relation', 4, MAP {{'natural': 'water'}}, NULL
        ) TO '{directory.as_posix()}/all.parquet' (FORMAT PARQUET)
        """
    )
    written = national.partition_by_extent(
        connection, directory / "all.parquet", directory, "nature_features_2021"
    )
    assert written == 3
    connection.close()
    return directory


def _partitions(directory: Path) -> dict[str, set[int]]:
    connection = open_connection()
    rows = connection.execute(
        f"""
        SELECT dept, osm_id FROM read_parquet(
            '{directory.as_posix()}/nature_features_2021/*/*.parquet',
            hive_partitioning=true)
        """
    ).fetchall()
    result: dict[str, set[int]] = {}
    for dept, osm_id in rows:
        result.setdefault(dept, set()).add(osm_id)
    return result


def test_river_is_written_to_every_crossed_department(national_dir):
    parts = _partitions(national_dir)
    assert {code for code, ids in parts.items() if 1 in ids} == {"A", "B", "C"}
    assert parts["A"] >= {1, 2}
    assert parts["D"] == {3}
    assert all(4 not in ids for ids in parts.values())


@pytest.mark.parametrize(
    ("box", "expected"),
    [
        ((250000, 0, 299000, 100000), {1}),
        ((0, 0, 20000, 100000), {1, 2}),
    ],
)
def test_each_crossed_area_sees_the_river_once(national_dir, box, expected):
    connection = open_connection()
    connection.execute("LOAD spatial")
    connection.execute(
        f"CREATE TEMP TABLE pilot_halo AS SELECT {_square(*box)} AS geom"
    )
    output = national_dir / "area.parquet"
    _clip_national_features(connection, national_dir, 2021, output)
    ids = [
        row[0]
        for row in connection.execute(
            f"SELECT osm_id FROM read_parquet('{output.as_posix()}')"
        ).fetchall()
    ]
    assert sorted(ids) == sorted(expected)
