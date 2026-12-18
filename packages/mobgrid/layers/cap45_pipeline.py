"""Rebuild the pilot cap45 car layers from prepared underlying costs."""

from __future__ import annotations

import argparse
import math
import time
from datetime import date
from pathlib import Path

from common.config import load_pilot_config

from mobgrid.layers.cap45 import _load_cap45_config, prepare_cap45
from mobgrid.layers.cap45_roundoff import correct_checkpoint_roundoff
from mobgrid.layers.gridgraph import run_car_edges
from mobgrid.layers.trunk import (
    run_combined_car,
    run_trunk_connectors,
    run_trunk_links,
)
from mobgrid.od.atlas_compare import check_reduced_speeds
from mobgrid.osm.config import load_network_config


def run_pilot_layers(
    state: int, *, root: Path, scenario: str, speed_kmh: float
) -> dict[str, object]:
    """Rebuild and verify pilot car layers using seconds and metres (8.4–8.5)."""
    if scenario != "cap45" or not math.isfinite(speed_kmh) or speed_kmh <= 0:
        raise ValueError("pilot layer rebuilding requires a valid cap45 scenario")
    root = root.resolve()
    pilot = load_pilot_config(root / "config" / "pilot.yaml")
    network = load_network_config(root / "config" / "network.yaml")
    if state not in pilot.years or state not in network.states:
        raise ValueError(f"unsupported network state: {state}")
    settings = network.gridgraph
    area = f"scenario={scenario}"
    base = root / pilot.paths["base"] / "network" / str(state) / area
    interim = root / pilot.paths["interim"] / "network" / str(state) / area
    log_dir = root / settings.car_grid_log_directory
    log_dir.mkdir(parents=True, exist_ok=True)
    prefix = f"{date.today().isoformat()}_cap45_layers_{state}"
    log = log_dir / f"{prefix}.log"
    summary = log_dir / f"{prefix}_summary.md"
    periods = tuple(settings.car_grid_period_files)
    details: list[str] = []
    started = time.perf_counter()
    status = "failed"
    warning = ""

    def finish_stage(
        name: str,
        stage_status: str,
        marker: Path,
        outputs: tuple[Path, ...],
        parquet_paths: tuple[Path, ...],
        graph_paths: tuple[Path, ...],
        stage_started: float,
    ) -> None:
        corrected = correct_checkpoint_roundoff(
            marker, outputs, parquet_paths, graph_paths, speed_kmh
        )
        counts = [
            f"{path.name}: {check_reduced_speeds(path, speed_kmh, periods=periods)}"
            for path in parquet_paths
        ]
        elapsed = time.perf_counter() - stage_started
        detail = (
            f"- {name}: {stage_status}; {elapsed:.3f} s; "
            f"roundoff corrected={corrected}; edges={', '.join(counts) or 'graph'}"
        )
        details.append(detail)
        with log.open("a", encoding="utf-8") as stream:
            stream.write(detail + "\n")

    try:
        with log.open("a", encoding="utf-8") as stream:
            stream.write(f"Started {scenario} layers for {state}\n")
        stage = time.perf_counter()
        links = run_trunk_links(state, area, root=root)
        link_paths = (
            base / settings.trunk_links_pattern, base / settings.trunk_nodes_pattern
        )
        finish_stage(
            "trunk links", links.status, base / settings.trunk_checkpoint_pattern,
            link_paths, link_paths[:1], (), stage,
        )

        stage = time.perf_counter()
        grid = run_car_edges(state, area, root=root)
        grid_paths = (
            base / settings.car_grid_edges_pattern,
            base / settings.car_grid_splits_pattern,
            base / settings.car_grid_unreached_pattern,
        )
        finish_stage(
            "car grid", str(grid["status"]),
            interim / settings.car_grid_checkpoint_pattern, grid_paths,
            grid_paths[:1], (), stage,
        )

        stage = time.perf_counter()
        own_status, _ = run_trunk_connectors(state, area, variant="own_cell", root=root)
        own_paths = (
            base / settings.trunk_connectors_pattern,
            base / settings.trunk_connector_unreached_pattern,
            base / settings.trunk_bridges_pattern,
        )
        finish_stage(
            "own-cell connectors and bridges", own_status,
            interim / settings.trunk_connector_checkpoint_pattern,
            own_paths, (own_paths[0], own_paths[2]), (), stage,
        )

        stage = time.perf_counter()
        transit_status, _ = run_trunk_connectors(
            state, area, variant="block5_transit", root=root
        )
        transit_paths = (
            base / settings.trunk_connectors_block5_transit_pattern,
            base / settings.trunk_connector_unreached_block5_transit_pattern,
        )
        finish_stage(
            "transit connectors", transit_status,
            interim / settings.trunk_connector_checkpoint_block5_transit_pattern,
            transit_paths, transit_paths[:1], (), stage,
        )

        stage = time.perf_counter()
        combined_status, _ = run_combined_car(
            state, area, variant="block5_transit", root=root
        )
        combined_paths = (
            base / "graph" / settings.combined_car_graph_block5_transit_pattern,
            base / settings.combined_car_nodes_block5_transit_pattern,
            base / settings.combined_car_outside_block5_transit_pattern,
            base / settings.combined_car_before_bridges_outside_block5_transit_pattern,
        )
        finish_stage(
            "combined graph", combined_status,
            interim / settings.combined_car_checkpoint_block5_transit_pattern,
            combined_paths, (), combined_paths[:1], stage,
        )
        status = "complete"
    except Exception as exc:
        warning = f"{type(exc).__name__}: {exc}"
        with log.open("a", encoding="utf-8") as stream:
            stream.write(f"ERROR: {warning}\n")
        raise
    finally:
        summary.write_text(
            "\n".join([
                f"# {scenario} pilot layers: {state}", "",
                f"- Status: {status}",
                f"- Input and output directory: `{base}`",
                f"- Speed limit: {speed_kmh} km/h",
                f"- Total: {time.perf_counter() - started:.3f} s",
                f"- Warning: {warning or 'none'}", "", *details,
            ]) + "\n",
            encoding="utf-8",
        )
    return {"status": status, "summary": summary}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=int, required=True)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    args = parser.parse_args(argv)
    root = args.root.resolve()
    config = _load_cap45_config(root / "config" / "cap45.yaml")
    if config.scenario_area != "scenario=cap45":
        raise ValueError("pilot pipeline requires scenario_area=scenario=cap45")
    prepare_cap45(args.state, root=root)
    result = run_pilot_layers(
        args.state, root=root, scenario="cap45", speed_kmh=config.speed_kmh
    )
    print(f"cap45 pilot layers {result['status']}: {result['summary']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
