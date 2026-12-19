import shutil
from pathlib import Path

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq
from mobgrid.od import national_atlas


def test_persistent_nature_site_map_uses_half_open_cell_rule(tmp_path):
    points = tmp_path / "points.parquet"
    polygons = tmp_path / "polygons.parquet"
    output = tmp_path / "nature_sites.parquet"
    pq.write_table(
        pa.table({"cell_id": [0, 1, 100000, 100001]}),
        points,
    )
    polygon_sql = polygons.as_posix().replace("'", "''")
    with duckdb.connect() as connection:
        connection.execute("LOAD spatial")
        connection.execute(
            "COPY (SELECT 'park' AS class, 7::BIGINT AS polygon_id, "
            "ST_GeomFromText('POLYGON ((1000 0, 2000 0, 2000 1000, "
            "1000 1000, 1000 0))') AS geom) "
            f"TO '{polygon_sql}' (FORMAT PARQUET)"
        )
        national_atlas._build_site_map(
            connection, points, polygons, output, 1000, ("park",)
        )
    result = pq.ParquetFile(output).read().to_pydict()
    assert result == {
        "cell_id": [1, 100001],
        "class": ["park", "park"],
        "polygon_id": [7, 7],
    }


def test_area_atlas_assembly_requires_exact_inhabited_cell_coverage(
    tmp_path, monkeypatch
):
    source = Path(__file__).resolve().parents[3]
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    for name in ("pilot.yaml", "network.yaml", "od.yaml"):
        shutil.copyfile(source / "config" / name, config_dir / name)
    monkeypatch.setattr(national_atlas, "metropolitan_departments", lambda: ("33",))
    national = tmp_path / "data" / "base" / "national" / "2021"
    national.mkdir(parents=True)
    pq.write_table(
        pa.table({"cell_id": [10, 20], "ind": [3, 5]}),
        national / "origins_200m.parquet",
    )
    pq.write_table(
        pa.table({
            "cell_id": [10, 20],
            "node_id": pa.array([0, 1], type=pa.int64()),
        }),
        national / "points_200m.parquet",
    )
    area_output = (
        tmp_path / "data" / "results" / "atlas" / "state=2021"
        / "scenario=baseline" / "mode=walk" / "area=d33" / "atlas.parquet"
    )
    area_output.parent.mkdir(parents=True)
    pq.write_table(
        pa.table({
            "origin_cell": [20, 10],
            "individuals": pa.array([5, 3], type=pa.float32()),
        }),
        area_output,
    )

    output = national_atlas.assemble_area_atlas(
        2021, "walk", root=tmp_path
    )
    assert pq.ParquetFile(output).read()["origin_cell"].to_pylist() == [10, 20]

    pq.write_table(
        pa.table({
            "origin_cell": [10, 20, 20],
            "individuals": pa.array([3, 5, 5], type=pa.float32()),
        }),
        area_output,
    )
    try:
        national_atlas.assemble_area_atlas(2021, "walk", root=tmp_path)
    except ValueError as exc:
        assert "duplicate origins" in str(exc)
    else:
        raise AssertionError("duplicate origin rows must fail assembly")
