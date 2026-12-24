import shutil
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from mobgrid.layers import national_bridges
from mobgrid.layers.gridgraph import write_point_checkpoint


def _area(
    root: Path, code: str, rows: list[dict], area_name: str = "national"
) -> None:
    root = root / "data" / "areas" / f"d{code}"
    base = root / "data" / "base" / "network" / "2021" / area_name
    base.mkdir(parents=True)
    paths = [
        base / "trunk_connectors.parquet",
        base / "trunk_connector_unreached.parquet",
        base / "trunk_bridges.parquet",
    ]
    pq.write_table(pa.table({"node_id": [1]}), paths[0])
    pq.write_table(
        pa.table({"node_id": []}, schema=pa.schema([("node_id", pa.int64())])), paths[1]
    )
    schema = pa.schema(
        [
            ("from_node_id", pa.int64()),
            ("to_node_id", pa.int64()),
            ("time_ff_s", pa.float32()),
            ("distance_m", pa.float32()),
            ("energy_kj", pa.float32()),
            ("capacity_vph", pa.float32()),
            ("classes", pa.list_(pa.string())),
        ]
    )
    pq.write_table(pa.Table.from_pylist(rows, schema=schema), paths[2])
    marker = root / "data" / "interim" / "network" / "2021" / area_name
    if area_name == "national":
        write_point_checkpoint(marker / ".trunk_connectors.checkpoint.json", "x", paths)
    else:
        marker.mkdir(parents=True, exist_ok=True)
        (marker / ".cap45_layers.checkpoint.json").write_text(
            "complete", encoding="utf-8"
        )


def _bridge(source: int, target: int, time: float) -> dict:
    return {
        "from_node_id": source,
        "to_node_id": target,
        "time_ff_s": time,
        "distance_m": time * 10,
        "energy_kj": time,
        "capacity_vph": 1000,
        "classes": ["service"],
    }


@pytest.mark.parametrize("scenario", ["baseline", "cap45"])
def test_bridge_union_deduplicates_by_directed_key(tmp_path, monkeypatch, scenario):
    input_root = tmp_path / "input"
    output_root = tmp_path / "output"
    config = input_root / "config"
    config.mkdir(parents=True)
    for name in ("pilot.yaml", "network.yaml", "national_network.yaml"):
        shutil.copyfile(Path("config") / name, config / name)
    area_name = "national" if scenario == "baseline" else "scenario=cap45"
    _area(input_root, "01", [_bridge(1, 2, 20), _bridge(3, 4, 10)], area_name)
    _area(input_root, "02", [_bridge(1, 2, 15), _bridge(2, 1, 5)], area_name)
    if scenario == "cap45":
        from mobgrid.layers import cap45_pipeline

        monkeypatch.setattr(
            cap45_pipeline, "validate_cap45_layers", lambda *args: None
        )
    result = national_bridges.assemble(
        2021, root=output_root, input_root=input_root,
        departments=("01", "02"), scenario=scenario
    )
    assert result["count"] == 3
    assert result["duplicates"] == 1
    target = output_root / "data" / "base" / "national" / "2021"
    if scenario == "cap45":
        target = target / "scenario=cap45"
    output = target / "trunk_bridges.parquet"
    rows = pq.read_table(output).to_pylist()
    assert output.is_relative_to(output_root)
    assert not (input_root / "data" / "base" / "national").exists()
    assert [(r["from_node_id"], r["to_node_id"], r["time_ff_s"]) for r in rows] == [
        (1, 2, 15),
        (2, 1, 5),
        (3, 4, 10),
    ]
    assert (
        national_bridges.assemble(
            2021, root=output_root, input_root=input_root,
            departments=("01", "02"), scenario=scenario
        )["status"]
        == "skipped"
    )
    if scenario == "cap45":
        return
    marker = (
        input_root / "data" / "areas" / "d02" / "data" / "interim" / "network"
    )
    (marker / "2021" / "national" / ".trunk_connectors.checkpoint.json").unlink()
    with pytest.raises(FileNotFoundError, match="checkpoint"):
        national_bridges.assemble(
            2021, root=output_root, input_root=input_root,
            departments=("01", "02")
        )
