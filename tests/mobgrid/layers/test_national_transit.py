import shutil
from pathlib import Path
from types import SimpleNamespace

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from mobgrid.layers import national_transit
from mobgrid.layers.gridgraph import write_point_checkpoint


def _inputs(root: Path, ids: tuple[int, int]) -> Path:
    config = root / "config"
    config.mkdir()
    for name in ("pilot.yaml", "network.yaml", "national_network.yaml"):
        shutil.copyfile(Path("config") / name, config / name)
    for department, cell in zip(("01", "02"), ids, strict=True):
        area = root / "data" / "areas" / f"d{department}" / "data" / "base"
        area = area / "network" / "2021" / "national" / "core"
        area.mkdir(parents=True)
        path = area / "transit_points_1000m.parquet"
        pq.write_table(pa.table({"cell_id": [cell], "core": [True]}), path)
        write_point_checkpoint(area / ".transit_points.checkpoint.json", "x", [path])
    national = root / "data" / "base" / "national" / "2021"
    national.mkdir(parents=True)
    outputs = []
    for resolution in (200, 1000):
        for suffix in ("", "_dropped"):
            path = national / f"points_{resolution}m{suffix}.parquet"
            pq.write_table(pa.table({"cell_id": [100], "core": [True]}), path)
            outputs.append(path)
    write_point_checkpoint(national / ".national_points.checkpoint.json", "x", outputs)
    return root


def test_union_transit_rejects_duplicate_and_activity_cells(tmp_path):
    root = _inputs(tmp_path, (1, 2))
    result = national_transit.assemble(2021, root=root, departments=("01", "02"))
    assert result["count"] == 2
    output = root / "data" / "base" / "national" / "2021"
    assert pq.read_table(output / "transit_points_1000m.parquet")[
        "cell_id"
    ].to_pylist() == [1, 2]
    assert (
        national_transit.assemble(2021, root=root, departments=("01", "02"))["status"]
        == "skipped"
    )
    area = root / "data" / "areas" / "d02" / "data" / "base"
    area = area / "network" / "2021" / "national" / "core"
    transit = area / "transit_points_1000m.parquet"
    for cell, message in ((1, "duplicate"), (100, "occupied")):
        pq.write_table(pa.table({"cell_id": [cell], "core": [True]}), transit)
        write_point_checkpoint(area / ".transit_points.checkpoint.json", "y", [transit])
        with pytest.raises(ValueError, match=message):
            national_transit.assemble(2021, root=root, departments=("01", "02"))


def test_area_transit_excludes_point_and_dropped_cells(tmp_path, monkeypatch):
    root = _inputs(tmp_path, (1, 2))
    for name in ("sources.yaml", "nature.yaml"):
        (root / "config" / name).write_text("{}", encoding="utf-8")
    (root / "contours.parquet").touch()
    base = root / "data" / "base" / "network" / "2021" / "national"
    core = base / "core"
    core.mkdir(parents=True)
    paths = []
    for res in (200, 1000):
        for suffix, cell in (("", 1), ("_dropped", 2)):
            path = core / f"points_{res}m{suffix}.parquet"
            pq.write_table(pa.table({"cell_id": [cell], "core": [True]}), path)
            paths.append(path)
    write_point_checkpoint(core / ".gridgraph_points.checkpoint.json", "x", paths)
    for name in ("edges.parquet", "nodes.parquet"):
        (base / name).touch()
    monkeypatch.setattr(national_transit, "load_manifest", lambda _: None)
    monkeypatch.setattr(
        national_transit, "load_nature_config", lambda _: SimpleNamespace(
            contours_source="contours"
        ),
    )
    monkeypatch.setattr(
        national_transit, "_find_source",
        lambda *_: SimpleNamespace(local_path="contours.parquet"),
    )
    monkeypatch.setattr(national_transit, "_create_boundary", lambda *_: None)
    calls = []

    def build(connection, edges, nodes, occupied, output, resolution, classes):
        calls.append(pq.read_table(occupied)["cell_id"].to_pylist())
        pq.write_table(pa.table({"cell_id": [3], "core": [True]}), output)

    monkeypatch.setattr(national_transit.national_graphs, "_build_core_transit", build)
    assert national_transit.area(2021, root=root, repo_root=root)["status"] == "written"
    assert len(calls) == 1 and set(calls[0]) == {1, 2, 100}
    assert national_transit.area(2021, root=root, repo_root=root)["status"] == "skipped"
