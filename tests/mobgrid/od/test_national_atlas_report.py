import shutil
from pathlib import Path

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq
from common.config import load_pilot_config
from mobgrid.od import national_atlas_report
from mobgrid.od.national_atlas_report import _format, _summarize_product
from mobgrid.osm.config import load_network_config


def test_report_summarizes_metrics_and_null_nearest_by_department(tmp_path):
    atlas = tmp_path / "atlas.parquet"
    origins = tmp_path / "origins.parquet"
    pq.write_table(
        pa.table({
            "origin_cell": [1, 2],
            "individuals": pa.array([30, 60], type=pa.float32()),
            "jobs_within_15min": pa.array([10, 100], type=pa.float32()),
            "jobs_nearest_time_10s": pa.array(
                [None, 20], type=pa.uint16()
            ),
        }),
        atlas,
    )
    pq.write_table(
        pa.table({
            "cell_id": [1, 2],
            "department": ["01", "02"],
            "individuals": [30, 60],
            "ind": [30, 60],
        }),
        origins,
    )
    with duckdb.connect() as connection:
        count, nulls, metrics = _summarize_product(
            connection, atlas, origins, "ind"
        )
    assert count == 2
    assert nulls == {"jobs_nearest_time_10s": 1}
    assert metrics["jobs_within_15min"][0][0] == "01"
    assert metrics["jobs_within_15min"][0][1:] == (10.0, 10.0, 10.0)
    assert metrics["jobs_nearest_time_10s"][0] == ("01", None, None, None)
    assert _format(49, count=True) == "<50"
    assert _format(0, count=True) == "0.0"


def test_partial_report_origins_are_written_only_to_output_root(
    tmp_path, monkeypatch
):
    repo = Path(__file__).resolve().parents[3]
    input_root = tmp_path / "input"
    output_root = tmp_path / "output"
    config = input_root / "config"
    config.mkdir(parents=True)
    for name in ("pilot.yaml", "network.yaml"):
        shutil.copyfile(repo / "config" / name, config / name)
    pilot = load_pilot_config(config / "pilot.yaml")
    network = load_network_config(config / "network.yaml")
    monkeypatch.setattr(
        national_atlas_report, "resolve_area", lambda area, root: area
    )
    monkeypatch.setattr(
        national_atlas_report, "area_root", lambda area, root: root / area
    )
    origins = input_root / "data" / "base" / "national" / "2021"
    origins.mkdir(parents=True)
    pq.write_table(
        pa.table({
            "cell_id": [10, 20, 30],
            "individuals": [100, 200, 300],
            "ind": [100, 200, 300],
        }),
        origins / "origins_1km.parquet",
    )
    for department, cell in (("90", 10), ("70", 20)):
        points = (
            input_root / f"d{department}" / "data" / "base" / "network" / "2021"
            / "national" / network.gridgraph.points_1000m_pattern
        )
        points.parent.mkdir(parents=True)
        pq.write_table(
            pa.table({
                "cell_id": [cell],
                "node_id": [cell],
                "core": [True],
                "residents": [True],
                "role": ["destination"],
            }),
            points,
        )

    partial = national_atlas_report._partial_origins(
        output_root, input_root, 2021, "car", ("90", "70"), pilot, network
    )
    assert partial.is_relative_to(output_root)
    assert pq.ParquetFile(partial).read()["cell_id"].to_pylist() == [10, 20]
    assert pq.ParquetFile(partial).read()["department"].to_pylist() == ["90", "70"]
    assert not (input_root / "data" / "interim").exists()
