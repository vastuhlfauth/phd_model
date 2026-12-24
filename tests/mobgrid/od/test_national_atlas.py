import shutil
from pathlib import Path

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from mobgrid.layers.gridgraph import write_point_checkpoint
from mobgrid.od import national_atlas
from mobgrid.od.config import load_od_config
from mobgrid.od.density import _rooted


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


@pytest.mark.parametrize(
    ("mode", "resolution", "population", "node_column"),
    [
        ("walk", 200, "ind", "node_id"),
        ("bike", 1000, "individuals", "bike_node_id"),
    ],
)
def test_partial_area_atlas_is_scoped_but_production_stays_national(
    tmp_path, monkeypatch, mode, resolution, population, node_column
):
    source = Path(__file__).resolve().parents[3]
    input_root = tmp_path / "input"
    output_root = tmp_path / "output"
    config_dir = input_root / "config"
    config_dir.mkdir(parents=True)
    for name in ("pilot.yaml", "network.yaml", "od.yaml"):
        shutil.copyfile(source / "config" / name, config_dir / name)
    monkeypatch.setattr(national_atlas, "metropolitan_departments", lambda: ("33",))
    monkeypatch.setattr(national_atlas, "resolve_area", lambda area, root: area)
    monkeypatch.setattr(
        national_atlas, "area_root", lambda area, root: root / "area"
    )
    network = national_atlas.load_network_config(config_dir / "network.yaml")
    national = input_root / "data" / "base" / "national" / "2021"
    national.mkdir(parents=True)
    origins_file = national / (
        "origins_200m.parquet" if resolution == 200 else "origins_1km.parquet"
    )
    points_file = (
        network.gridgraph.points_200m_pattern
        if resolution == 200 else network.gridgraph.points_1000m_pattern
    )
    pq.write_table(
        pa.table({
            "cell_id": [10, 20, 30],
            population: [3, 5, 7],
        }),
        origins_file,
    )
    pq.write_table(
        pa.table({
            "cell_id": [10, 20, 30],
            node_column: pa.array([0, 1, 2], type=pa.int64()),
        }),
        national / points_file,
    )
    area_points = (
        input_root / "area" / "data" / "base" / "network" / "2021"
        / "national" / points_file
    )
    area_points.parent.mkdir(parents=True)
    pq.write_table(
        pa.table({
            "cell_id": [10, 20],
            node_column: pa.array([0, 1], type=pa.int64()),
            "core": [True, True],
            "residents": [True, True],
        }),
        area_points,
    )
    area_output = (
        output_root / "data" / "results" / "atlas" / "state=2021"
        / "scenario=baseline" / f"mode={mode}" / "area=d33" / "atlas.parquet"
    )
    area_output.parent.mkdir(parents=True)
    pq.write_table(
        pa.table({
            "origin_cell": [10, 20],
            "individuals": pa.array([3, 5], type=pa.float32()),
        }),
        area_output,
    )

    output = national_atlas.assemble_area_atlas(
        2021, mode, root=output_root, input_root=input_root,
        departments=("33",), partial_rehearsal=True,
    )
    assert pq.ParquetFile(output).read()["origin_cell"].to_pylist() == [10, 20]
    assert output.is_relative_to(output_root)
    assert not (input_root / "data" / "results").exists()
    try:
        national_atlas.assemble_area_atlas(
            2021, mode, root=output_root, input_root=input_root
        )
    except ValueError as exc:
        assert "coverage differs" in str(exc)
    else:
        raise AssertionError("production assembly must retain national coverage")


def test_prepare_writes_generated_layers_and_checkpoint_to_output_root(
    tmp_path, monkeypatch
):
    repo = Path(__file__).resolve().parents[3]
    input_root = tmp_path / "input"
    output_root = tmp_path / "output"
    config_dir = input_root / "config"
    config_dir.mkdir(parents=True)
    for name in (
        "pilot.yaml", "network.yaml", "od.yaml", "destinations.yaml",
        "nature.yaml",
    ):
        shutil.copyfile(repo / "config" / name, config_dir / name)
    pilot = national_atlas.load_pilot_config(config_dir / "pilot.yaml")
    network = national_atlas.load_network_config(config_dir / "network.yaml")
    od = load_od_config(config_dir / "od.yaml")
    national = (
        input_root / pilot.paths["base"] / "national" / "2021"
    )
    national.mkdir(parents=True)
    point_outputs = [
        national / network.gridgraph.points_200m_pattern,
        national / network.gridgraph.points_1000m_pattern,
        national / network.gridgraph.points_200m_dropped_pattern,
        national / network.gridgraph.points_1000m_dropped_pattern,
    ]
    for path in point_outputs:
        pq.write_table(pa.table({"cell_id": pa.array([], type=pa.int64())}), path)
    write_point_checkpoint(
        national / ".national_points.checkpoint.json", "points", point_outputs
    )
    nature = national_atlas.load_nature_config(config_dir / "nature.yaml")
    polygons = input_root / nature.polygons_pattern.format(year=2021)
    polygons.parent.mkdir(parents=True, exist_ok=True)
    polygons.touch()
    density_output = _rooted(
        output_root, od.national_cell_density_output_pattern.format(state=2021)
    )

    def build_density(state, *, root, input_root):
        assert root == output_root
        assert input_root == input_root_for_test
        density_output.parent.mkdir(parents=True, exist_ok=True)
        density_output.touch()
        return density_output

    input_root_for_test = input_root.resolve()

    def build_site_map(
        connection, point_path, polygon_path, output, resolution, classes
    ):
        assert point_path.is_relative_to(input_root)
        assert polygon_path.is_relative_to(input_root)
        assert output.is_relative_to(output_root)
        output.parent.mkdir(parents=True, exist_ok=True)
        pq.write_table(pa.table({"cell_id": pa.array([], type=pa.int64())}), output)

    monkeypatch.setattr(
        national_atlas, "build_national_cell_density", build_density
    )
    monkeypatch.setattr(national_atlas, "_build_site_map", build_site_map)

    result = national_atlas.prepare(
        2021, root=output_root, input_root=input_root
    )
    assert all(path.is_relative_to(output_root) for path in result.values())
    marker = (
        output_root / pilot.paths["base"] / "national" / "2021"
        / ".atlas_nature_sites.checkpoint.json"
    )
    assert marker.is_file()
    assert not (input_root / pilot.paths["base"] / "national" / "2021"
                / ".atlas_nature_sites.checkpoint.json").exists()
