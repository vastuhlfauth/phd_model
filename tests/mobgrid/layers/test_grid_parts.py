from types import SimpleNamespace

import pytest
from mobgrid.layers import grid_parts
from mobgrid.layers.gridgraph import write_point_checkpoint


@pytest.mark.parametrize("mode", ["car", "bike"])
def test_cleanup_removes_parts_only_for_a_current_checkpoint(
    tmp_path, monkeypatch, mode
):
    settings = SimpleNamespace(
        car_grid_checkpoint_pattern=".car.json",
        car_grid_edges_pattern="car.parquet",
        car_grid_splits_pattern="car_splits.parquet",
        car_grid_unreached_pattern="car_unreached.parquet",
        car_grid_parts_directory="car.parts",
        bike_grid_checkpoint_pattern=".bike.json",
        bike_grid_edges_pattern="bike.parquet",
        bike_grid_unreached_pattern="bike_unreached.parquet",
        bike_grid_parts_directory="bike.parts",
    )
    monkeypatch.setattr(
        grid_parts,
        "load_pilot_config",
        lambda _: SimpleNamespace(
            years=(2021,), paths={"base": "data/base", "interim": "data/interim"}
        ),
    )
    monkeypatch.setattr(
        grid_parts,
        "load_network_config",
        lambda _: SimpleNamespace(states={2021: "state"}, gridgraph=settings),
    )
    base = tmp_path / "data" / "base" / "network" / "2021" / "national"
    interim = tmp_path / "data" / "interim" / "network" / "2021" / "national"
    base.mkdir(parents=True)
    interim.mkdir(parents=True)
    if mode == "car":
        outputs = (
            base / settings.car_grid_edges_pattern,
            base / settings.car_grid_splits_pattern,
            base / settings.car_grid_unreached_pattern,
        )
        marker = interim / settings.car_grid_checkpoint_pattern
        parts = interim / settings.car_grid_parts_directory
    else:
        outputs = (
            base / settings.bike_grid_edges_pattern,
            base / settings.bike_grid_unreached_pattern,
        )
        marker = interim / settings.bike_grid_checkpoint_pattern
        parts = interim / settings.bike_grid_parts_directory
    for output in outputs:
        output.write_bytes(b"complete")
    parts.mkdir()
    (parts / "batch.parquet").write_bytes(b"partial")
    write_point_checkpoint(marker, "current", outputs)

    grid_parts.cleanup_grid_parts(2021, "national", mode, root=tmp_path)
    assert not parts.exists()

    parts.mkdir()
    (parts / "batch.parquet").write_bytes(b"partial")
    write_point_checkpoint(marker, "stale", outputs)
    outputs[0].write_bytes(b"changed")
    with pytest.raises(ValueError, match="checkpoint is stale"):
        grid_parts.cleanup_grid_parts(2021, "national", mode, root=tmp_path)
    assert parts.is_dir()


def test_cleanup_split_inputs_only_removes_consumed_network_tables(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(
        grid_parts,
        "load_pilot_config",
        lambda _: SimpleNamespace(
            paths={"base": "data/base", "interim": "data/interim"}
        ),
    )
    from mobgrid.layers import cap45_pipeline

    validated = []
    monkeypatch.setattr(
        cap45_pipeline,
        "validate_cap45_layers",
        lambda root, state, *, area: validated.append((state, area)),
    )
    state_root = tmp_path / "data" / "base" / "network" / "2021"
    split_names = (
        "edges.parquet", "edge_costs.parquet", "nodes_car.parquet",
        "nodes_bike.parquet", "nodes_foot.parquet",
    )
    directories = [
        state_root / area / "_split"
        for area in ("national", "scenario=cap45", "pilot")
    ]
    for directory in directories:
        directory.mkdir(parents=True)
        for name in split_names:
            (directory / name).write_bytes(b"split")
        (directory / "comparison.parquet").write_bytes(b"retain")

    grid_parts.cleanup_national_split_inputs(2021, root=tmp_path)

    assert validated == [(2021, "national")]
    for directory in directories[:2]:
        assert [path.name for path in directory.iterdir()] == [
            "comparison.parquet"
        ]
    assert len(list(directories[2].iterdir())) == len(split_names) + 1
