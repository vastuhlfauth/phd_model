import json
import shutil
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from mobgrid.layers import national_points
from mobgrid.layers.gridgraph import point_fingerprint


@pytest.fixture
def inputs(tmp_path: Path) -> Path:
    config = tmp_path / "config"
    config.mkdir()
    for name in ("network.yaml", "pilot.yaml"):
        shutil.copyfile(Path("config") / name, config / name)
    for department, point_id, dropped_id in (("01", 1, 2), ("02", 3, 4)):
        base = (
            tmp_path
            / "data"
            / "areas"
            / f"d{department}"
            / "data"
            / "base"
            / "network"
            / "2021"
            / "national"
            / "core"
        )
        base.mkdir(parents=True)
        paths = []
        for resolution in (200, 1000):
            point = base / f"points_{resolution}m.parquet"
            dropped = base / f"points_{resolution}m_dropped.parquet"
            pq.write_table(pa.table({"cell_id": [point_id], "core": [True]}), point)
            pq.write_table(
                pa.table({"cell_id": [dropped_id], "core": [True], "reason": ["far"]}),
                dropped,
            )
            paths.extend((point, dropped))
        (base / ".gridgraph_points.checkpoint.json").write_text(
            json.dumps(
                {"fingerprint": "synthetic", "outputs": point_fingerprint(paths, b"")}
            ),
            encoding="utf-8",
        )
    national = tmp_path / "data" / "base" / "national" / "2021"
    national.mkdir(parents=True)
    pq.write_table(
        pa.table({"cell_id": [1, 2], "ind": [1.0, 1.0]}),
        national / "origins_200m.parquet",
    )
    pq.write_table(
        pa.table({"cell_id": [1], "individuals": [1.0]}),
        national / "origins_1km.parquet",
    )
    pq.write_table(
        pa.table({"res": [200, 1000], "cell_id": [3, 4], "flags": [1, 1]}),
        national / "destinations.parquet",
    )
    return tmp_path


def test_union_core_points_and_audit_dropped(inputs):
    result = national_points.assemble(2021, root=inputs, departments=("01", "02"))
    assert result["status"] == "written"
    output = inputs / "data" / "base" / "national" / "2021"
    for resolution in (200, 1000):
        assert pq.read_table(output / f"points_{resolution}m.parquet")[
            "cell_id"
        ].to_pylist() == [1, 3]
        assert pq.read_table(output / f"points_{resolution}m_dropped.parquet")[
            "cell_id"
        ].to_pylist() == [2, 4]
    assert (
        national_points.assemble(2021, root=inputs, departments=("01", "02"))["status"]
        == "skipped"
    )


def test_union_rejects_missing_coverage(inputs):
    national = inputs / "data" / "base" / "national" / "2021"
    pq.write_table(
        pa.table({"cell_id": [99], "ind": [1.0]}), national / "origins_200m.parquet"
    )
    with pytest.raises(ValueError, match="missing"):
        national_points.assemble(2021, root=inputs, departments=("01", "02"))
    assert not (national / "points_200m.parquet").exists()


def test_union_rejects_uncompleted_area(inputs):
    marker = (
        inputs
        / "data"
        / "areas"
        / "d02"
        / "data"
        / "base"
        / "network"
        / "2021"
        / "national"
        / "core"
        / ".gridgraph_points.checkpoint.json"
    )
    marker.unlink()
    with pytest.raises(FileNotFoundError, match="checkpoint"):
        national_points.assemble(2021, root=inputs, departments=("01", "02"))


def test_union_rejects_duplicate_core_ownership(inputs):
    base = (
        inputs
        / "data"
        / "areas"
        / "d02"
        / "data"
        / "base"
        / "network"
        / "2021"
        / "national"
        / "core"
    )
    pq.write_table(
        pa.table({"cell_id": [1], "core": [True]}), base / "points_200m.parquet"
    )
    outputs = [
        base / f"points_{resolution}m{suffix}.parquet"
        for resolution in (200, 1000)
        for suffix in ("", "_dropped")
    ]
    (base / ".gridgraph_points.checkpoint.json").write_text(
        json.dumps(
            {"fingerprint": "synthetic", "outputs": point_fingerprint(outputs, b"")}
        ),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="duplicate"):
        national_points.assemble(2021, root=inputs, departments=("01", "02"))
