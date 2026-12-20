"""Remove completed grid-search batches after their final outputs are checkpointed."""

from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path

from common.config import load_pilot_config

from mobgrid.layers.gridgraph import checkpoint_matches
from mobgrid.osm.config import load_network_config


def cleanup_grid_parts(
    state: int, area: str, mode: str, *, root: Path = Path(".")
) -> None:
    """Remove car or bike grid batches after validating the stage checkpoint."""
    root = root.resolve()
    if Path(area).name != area or area in {"", ".", ".."}:
        raise ValueError(f"invalid network area: {area!r}")
    if mode not in {"car", "bike"}:
        raise ValueError(f"invalid grid mode: {mode!r}")

    pilot = load_pilot_config(root / "config" / "pilot.yaml")
    network = load_network_config(root / "config" / "network.yaml")
    if state not in pilot.years or state not in network.states:
        raise ValueError(f"unsupported network state: {state}")
    settings = network.gridgraph
    base = root / pilot.paths["base"] / "network" / str(state) / area
    interim = root / pilot.paths["interim"] / "network" / str(state) / area

    if mode == "car":
        marker = interim / settings.car_grid_checkpoint_pattern
        parts_root = interim / settings.car_grid_parts_directory
        outputs = (
            base / settings.car_grid_edges_pattern,
            base / settings.car_grid_splits_pattern,
            base / settings.car_grid_unreached_pattern,
        )
    else:
        marker = interim / settings.bike_grid_checkpoint_pattern
        parts_root = interim / settings.bike_grid_parts_directory
        outputs = (
            base / settings.bike_grid_edges_pattern,
            base / settings.bike_grid_unreached_pattern,
        )

    if not marker.is_file():
        raise FileNotFoundError(f"grid stage checkpoint is missing: {marker}")
    checkpoint = json.loads(marker.read_text(encoding="utf-8"))
    fingerprint = checkpoint.get("fingerprint")
    if not isinstance(fingerprint, str) or not checkpoint_matches(
        marker, fingerprint, outputs
    ):
        raise ValueError(f"grid stage checkpoint is stale: {marker}")
    if parts_root.is_symlink() or parts_root.parent.resolve() != interim.resolve():
        raise ValueError(f"grid parts directory must be a direct child of {interim}")
    if parts_root.exists():
        if not parts_root.is_dir():
            raise ValueError(f"grid parts path is not a directory: {parts_root}")
        shutil.rmtree(parts_root)


def cleanup_national_split_inputs(state: int, *, root: Path = Path(".")) -> None:
    """Drop split tables after the completed national cap45 grid consumed them."""
    from mobgrid.layers.cap45_pipeline import validate_cap45_layers

    root = root.resolve()
    validate_cap45_layers(root, state, area="national")
    pilot = load_pilot_config(root / "config" / "pilot.yaml")
    state_root = root / pilot.paths["base"] / "network" / str(state)
    split_directories = [
        state_root / area / "_split"
        for area in ("national", "scenario=cap45")
    ]
    for directory in split_directories:
        if (
            directory.is_symlink()
            or directory.parent.is_symlink()
            or directory.parent.parent.resolve() != state_root.resolve()
        ):
            raise ValueError(f"invalid split directory: {directory}")
        if directory.exists() and not directory.is_dir():
            raise ValueError(f"split path is not a directory: {directory}")

    inputs = [
        directory / name
        for directory in split_directories
        for name in (
            "edges.parquet",
            "edge_costs.parquet",
            "nodes_car.parquet",
            "nodes_bike.parquet",
            "nodes_foot.parquet",
        )
    ]
    for path in inputs:
        if path.is_symlink():
            raise ValueError(f"refusing to remove linked split input: {path}")
        if path.exists() and not path.is_file():
            raise ValueError(f"split input is not a file: {path}")
    for path in inputs:
        if path.exists():
            path.unlink()
    for directory in split_directories:
        if directory.is_dir() and not any(directory.iterdir()):
            directory.rmdir()


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=int, required=True)
    parser.add_argument("--area", required=True)
    parser.add_argument("--mode", choices=("car", "bike"), required=True)
    parser.add_argument("--root", type=Path, default=Path("."))
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    cleanup_grid_parts(args.state, args.area, args.mode, root=args.root)
    print(f"Removed completed {args.mode} grid parts for {args.state}/{args.area}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
