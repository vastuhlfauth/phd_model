"""Rebuild cap45 car layers from prepared underlying costs."""

from __future__ import annotations

import argparse
import inspect
import json
import math
import time
from datetime import date
from pathlib import Path

from common.config import load_pilot_config

from mobgrid.graph.csr import GRAPH_MODES, csr_from_indexed_edges
from mobgrid.layers import trunk
from mobgrid.layers.cap45 import _load_cap45_config, _write_json_atomic, prepare_cap45
from mobgrid.layers.cap45_roundoff import correct_checkpoint_roundoff
from mobgrid.layers.grid_parts import (
    cleanup_grid_parts,
    cleanup_national_split_inputs,
)
from mobgrid.layers.gridgraph import (
    checkpoint_matches,
    point_fingerprint,
    run_car_edges,
)
from mobgrid.layers.trunk import (
    run_combined_car,
    run_trunk_connectors,
    run_trunk_links,
)
from mobgrid.od.atlas_compare import check_reduced_speeds
from mobgrid.osm.config import (
    GridGraphConfig,
    car_period_files,
    load_network_config,
)

_LAYER_MARKER = ".cap45_layers.checkpoint.json"


def _prepare_national_trunk_parts(root: Path, state: int) -> None:
    """Persist both scenario trunk inputs before national split cleanup."""
    from mobgrid.layers.national_car_trunk import prepare_area_part

    pilot = load_pilot_config(root / "config" / "pilot.yaml")
    department = str(pilot.department)
    for scenario in ("baseline", "cap45"):
        prepare_area_part(root, state, department, scenario=scenario)


def _stage_files(
    base: Path, interim: Path, settings: GridGraphConfig
) -> dict[str, tuple[Path, ...]]:
    return {
        "trunk": (
            base / settings.trunk_checkpoint_pattern,
            base / settings.trunk_links_pattern,
            base / settings.trunk_nodes_pattern,
        ),
        "grid": (
            interim / settings.car_grid_checkpoint_pattern,
            base / settings.car_grid_edges_pattern,
            base / settings.car_grid_splits_pattern,
            base / settings.car_grid_unreached_pattern,
        ),
        "bike_grid": (
            interim / settings.bike_grid_checkpoint_pattern,
            base / settings.bike_grid_edges_pattern,
            base / settings.bike_grid_unreached_pattern,
        ),
        "own": (
            interim / settings.trunk_connector_checkpoint_pattern,
            base / settings.trunk_connectors_pattern,
            base / settings.trunk_connector_unreached_pattern,
            base / settings.trunk_bridges_pattern,
        ),
        "transit": (
            interim / settings.trunk_connector_checkpoint_block5_transit_pattern,
            base / settings.trunk_connectors_block5_transit_pattern,
            base / settings.trunk_connector_unreached_block5_transit_pattern,
        ),
        "combined": (
            interim / settings.combined_car_checkpoint_block5_transit_pattern,
            base / "graph" / settings.combined_car_graph_block5_transit_pattern,
            base / settings.combined_car_nodes_block5_transit_pattern,
            base / settings.combined_car_outside_block5_transit_pattern,
            base / settings.combined_car_before_bridges_outside_block5_transit_pattern,
        ),
    }


def _baseline_stage_files(
    base: Path, interim: Path, settings: GridGraphConfig
) -> dict[str, tuple[Path, ...]]:
    """Return durable baseline checkpoints required by a cleaned cap45 area."""
    return {
        "graphs": (
            base / "graph" / ".national_graphs.checkpoint.json",
            base / settings.points_200m_pattern,
            base / settings.points_1000m_pattern,
            *(base / "graph" / f"{mode}.npz" for mode in GRAPH_MODES),
        ),
        "grid": (
            interim / settings.car_grid_checkpoint_pattern,
            base / settings.car_grid_edges_pattern,
            base / settings.car_grid_splits_pattern,
            base / settings.car_grid_unreached_pattern,
        ),
        "trunk": (
            base / settings.trunk_checkpoint_pattern,
            base / settings.trunk_links_pattern,
            base / settings.trunk_nodes_pattern,
        ),
        "own": (
            interim / settings.trunk_connector_checkpoint_pattern,
            base / settings.trunk_connectors_pattern,
            base / settings.trunk_connector_unreached_pattern,
            base / settings.trunk_bridges_pattern,
        ),
        "transit": (
            interim / settings.trunk_connector_checkpoint_block5_transit_pattern,
            base / settings.trunk_connectors_block5_transit_pattern,
            base / settings.trunk_connector_unreached_block5_transit_pattern,
        ),
    }


def _combined_fingerprint(
    root: Path, state: int, base: Path, settings: GridGraphConfig
) -> str:
    sources = [
        base / settings.points_1000m_pattern,
        base / settings.trunk_nodes_pattern,
        base / settings.car_grid_edges_pattern,
        base / settings.trunk_links_pattern,
        base / settings.trunk_connectors_block5_transit_pattern,
        base / settings.trunk_bridges_pattern,
        *(
            root / "config" / name
            for name in ("network.yaml", "energy.yaml", "pilot.yaml")
        ),
        Path(inspect.getfile(trunk)),
        Path(inspect.getfile(csr_from_indexed_edges)),
    ]
    return point_fingerprint(
        sources, f"combined:{state}:scenario=cap45:block5_transit".encode()
    )


def _national_split_input_fingerprint(
    root: Path, state: int, expected: str | None = None
) -> str:
    """Fingerprint national baseline and cap45 split inputs across cleanup."""
    pilot = load_pilot_config(root / "config" / "pilot.yaml")
    config = _load_cap45_config(root / "config" / "cap45.yaml")
    state_root = root / pilot.paths["base"] / "network" / str(state)
    split_names = (
        config.files.split_edges,
        config.files.split_edge_costs,
        "_split/nodes_car.parquet",
        "_split/nodes_bike.parquet",
        "_split/nodes_foot.parquet",
    )
    paths = [
        state_root / area / name
        for area in ("national", "scenario=cap45")
        for name in split_names
    ]
    present = [path.is_file() for path in paths]
    if all(present):
        current = point_fingerprint(paths, b"national-cap45-split-inputs")
        if expected is not None and current != expected:
            raise ValueError("national cap45 split inputs changed")
        return current
    if not any(present) and expected is not None:
        return expected
    raise ValueError("national cap45 split inputs are incomplete or missing")


def _layer_snapshot(
    root: Path, state: int, base: Path, interim: Path,
    settings: GridGraphConfig, summary: Path, area: str,
    *, split_inputs_fingerprint: str | None = None,
) -> str:
    config = _load_cap45_config(root / "config" / "cap45.yaml")
    network = load_network_config(root / "config" / "network.yaml")
    scope = "pilot" if area == "pilot" else "scenario=cap45"
    stages = _stage_files(base, interim, settings)
    for name, (marker, *outputs) in stages.items():
        data = json.loads(marker.read_text(encoding="utf-8"))
        fingerprint = (
            _combined_fingerprint(root, state, base, settings)
            if name == "combined"
            else data.get("fingerprint")
        )
        if not isinstance(fingerprint, str) or not checkpoint_matches(
            marker, fingerprint, outputs
        ):
            raise ValueError(f"cap45 {name} checkpoint is missing or stale")
    baseline_inputs: list[Path] = []
    if area == "national":
        baseline_base = base.parent / "national"
        baseline_interim = interim.parent / "national"
        baseline_stages = _baseline_stage_files(
            baseline_base, baseline_interim, settings
        )
        for name, (marker, *outputs) in baseline_stages.items():
            data = json.loads(marker.read_text(encoding="utf-8"))
            fingerprint = data.get("fingerprint")
            if not isinstance(fingerprint, str) or not checkpoint_matches(
                marker, fingerprint, outputs
            ):
                raise ValueError(f"baseline {name} checkpoint is missing or stale")
            baseline_inputs.extend((marker, *outputs))
    inputs = [
        base / config.files.checkpoint,
        base / config.files.edges,
        base / config.files.edge_costs,
        base / config.files.car_costs,
        base / config.files.car_local_graph,
        *(
            base / name for name in car_period_files(network, scope).values()
        ),
        base / settings.points_1000m_pattern,
        *(
            root / "config" / name
            for name in ("cap45.yaml", "pilot.yaml", "network.yaml", "energy.yaml")
        ),
        summary,
        *(path for group in stages.values() for path in group),
        *baseline_inputs,
    ]
    logic = f"cap45-layers:{state}".encode()
    if area == "national":
        split_inputs_fingerprint = _national_split_input_fingerprint(
            root, state, split_inputs_fingerprint
        )
        logic += f":split:{split_inputs_fingerprint}".encode()
    else:
        inputs.extend((
            base / config.files.split_edges,
            base / config.files.split_edge_costs,
        ))
    return point_fingerprint(inputs, logic)


def validate_cap45_layers(root: Path, state: int, area: str) -> None:
    """Reject cap45 atlas inputs unless the complete layer build still matches."""
    if area not in ("pilot", "national"):
        raise ValueError("cap45 layer checks require pilot or national area")
    root = root.resolve()
    pilot = load_pilot_config(root / "config" / "pilot.yaml")
    settings = load_network_config(root / "config" / "network.yaml").gridgraph
    base = root / pilot.paths["base"] / "network" / str(state) / "scenario=cap45"
    interim = root / pilot.paths["interim"] / "network" / str(state) / "scenario=cap45"
    marker = interim / _LAYER_MARKER
    try:
        record = json.loads(marker.read_text(encoding="utf-8"))
        summary = root / settings.car_grid_log_directory / record["summary"]
        split_inputs_fingerprint = record.get("split_inputs_fingerprint")
        if area == "national" and not isinstance(split_inputs_fingerprint, str):
            raise ValueError("national cap45 split provenance is missing")
        if (
            record.get("status") != "complete"
            or record.get("state") != state
            or record.get("stages")
            != {name: "complete" for name in _stage_files(base, interim, settings)}
            or record.get("stale_products") != []
            or Path(record["summary"]).name != record["summary"]
            or not record["summary"].endswith(f"_cap45_layers_{state}_summary.md")
            or "- Status: complete\n" not in summary.read_text(encoding="utf-8")
            or record.get("fingerprint")
            != _layer_snapshot(
                root, state, base, interim, settings, summary, area,
                split_inputs_fingerprint=split_inputs_fingerprint,
            )
        ):
            raise ValueError("incomplete or stale cap45 layer build")
    except (OSError, KeyError, TypeError, ValueError) as exc:
        raise ValueError(
            "cap45 layers are incomplete or stale; run "
            f"python -m mobgrid.layers.cap45_pipeline --state {state} "
            f"--area {area}"
        ) from exc


def run_pilot_layers(
    state: int,
    *,
    root: Path,
    scenario: str,
    speed_kmh: float,
    area: str = "pilot",
) -> dict[str, object]:
    """Rebuild and verify cap45 car layers using seconds and metres (8.4–8.5)."""
    if (
        scenario != "cap45"
        or area not in ("pilot", "national")
        or not math.isfinite(speed_kmh)
        or speed_kmh <= 0
    ):
        raise ValueError("layer rebuilding requires a valid cap45 scenario")
    root = root.resolve()
    pilot = load_pilot_config(root / "config" / "pilot.yaml")
    network = load_network_config(root / "config" / "network.yaml")
    if state not in pilot.years or state not in network.states:
        raise ValueError(f"unsupported network state: {state}")
    settings = network.gridgraph
    scenario_area = f"scenario={scenario}"
    base = root / pilot.paths["base"] / "network" / str(state) / scenario_area
    interim = root / pilot.paths["interim"] / "network" / str(state) / scenario_area
    layer_marker = interim / _LAYER_MARKER
    log_dir = root / settings.car_grid_log_directory
    log_dir.mkdir(parents=True, exist_ok=True)
    if area == "national" and layer_marker.is_file():
        existing_layers = json.loads(
            layer_marker.read_text(encoding="utf-8")
        )
        if existing_layers.get("status") == "complete":
            validate_cap45_layers(root, state, area=area)
            cleanup_grid_parts(state, scenario_area, "car", root=root)
            _prepare_national_trunk_parts(root, state)
            cleanup_national_split_inputs(state, root=root)
            return {
                "status": "skipped",
                "summary": log_dir / existing_layers["summary"],
            }
    prefix = f"{date.today().isoformat()}_cap45_layers_{state}"
    log = log_dir / f"{prefix}.log"
    summary = log_dir / f"{prefix}_summary.md"
    periods = tuple(
        car_period_files(
            network, "pilot" if area == "pilot" else scenario_area
        )
    )
    details: list[str] = []
    started = time.perf_counter()
    status = "failed"
    warning = ""
    stage_states = {name: "stale" for name in _stage_files(base, interim, settings)}
    stale_products = {
        path.relative_to(base).as_posix()
        for group in _stage_files(base, interim, settings).values()
        for path in group
        if path.is_relative_to(base)
    }
    _write_json_atomic(
        layer_marker,
        {
            "state": state,
            "status": "building",
            "stages": stage_states,
            "stale_products": sorted(stale_products),
        },
    )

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
        key = {
            "trunk links": "trunk",
            "car grid": "grid",
            "own-cell connectors and bridges": "own",
            "transit connectors": "transit",
            "combined graph": "combined",
        }[name]
        stage_states[key] = "complete"
        for path in (marker, *outputs):
            if path.is_relative_to(base):
                stale_products.discard(path.relative_to(base).as_posix())
        _write_json_atomic(
            layer_marker,
            {
                "state": state,
                "status": "building",
                "stages": stage_states,
                "stale_products": sorted(stale_products),
            },
        )

    try:
        with log.open("a", encoding="utf-8") as stream:
            stream.write(f"Started {scenario} layers for {state}\n")
        stage = time.perf_counter()
        links = run_trunk_links(
            state, scenario_area, core_only=area == "national", root=root
        )
        link_paths = (
            base / settings.trunk_links_pattern,
            base / settings.trunk_nodes_pattern,
        )
        finish_stage(
            "trunk links",
            links.status,
            base / settings.trunk_checkpoint_pattern,
            link_paths,
            link_paths[:1],
            (),
            stage,
        )

        stage = time.perf_counter()
        grid = run_car_edges(
            state, scenario_area, core_only=area == "national", root=root
        )
        cleanup_grid_parts(state, scenario_area, "car", root=root)
        grid_paths = (
            base / settings.car_grid_edges_pattern,
            base / settings.car_grid_splits_pattern,
            base / settings.car_grid_unreached_pattern,
        )
        finish_stage(
            "car grid",
            str(grid["status"]),
            interim / settings.car_grid_checkpoint_pattern,
            grid_paths,
            grid_paths[:1],
            (),
            stage,
        )

        stage = time.perf_counter()
        own_status, _ = run_trunk_connectors(
            state,
            scenario_area,
            variant="own_cell",
            core_only=area == "national",
            root=root,
        )
        own_paths = (
            base / settings.trunk_connectors_pattern,
            base / settings.trunk_connector_unreached_pattern,
            base / settings.trunk_bridges_pattern,
        )
        finish_stage(
            "own-cell connectors and bridges",
            own_status,
            interim / settings.trunk_connector_checkpoint_pattern,
            own_paths,
            (own_paths[0], own_paths[2]),
            (),
            stage,
        )

        stage = time.perf_counter()
        transit_status, _ = run_trunk_connectors(
            state,
            scenario_area,
            variant="block5_transit",
            core_only=area == "national",
            root=root,
        )
        transit_paths = (
            base / settings.trunk_connectors_block5_transit_pattern,
            base / settings.trunk_connector_unreached_block5_transit_pattern,
        )
        finish_stage(
            "transit connectors",
            transit_status,
            interim / settings.trunk_connector_checkpoint_block5_transit_pattern,
            transit_paths,
            transit_paths[:1],
            (),
            stage,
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
            "combined graph",
            combined_status,
            interim / settings.combined_car_checkpoint_block5_transit_pattern,
            combined_paths,
            (),
            combined_paths[:1],
            stage,
        )
        status = "complete"
    except Exception as exc:
        warning = f"{type(exc).__name__}: {exc}"
        with log.open("a", encoding="utf-8") as stream:
            stream.write(f"ERROR: {warning}\n")
        raise
    finally:
        summary.write_text(
            "\n".join(
                [
                    f"# {scenario} layers ({area}): {state}",
                    "",
                    f"- Status: {status}",
                    f"- Input and output directory: `{base}`",
                    f"- Speed limit: {speed_kmh} km/h",
                    f"- Total: {time.perf_counter() - started:.3f} s",
                    f"- Warning: {warning or 'none'}",
                    "",
                    *details,
                ]
            )
            + "\n",
            encoding="utf-8",
        )
    if status == "complete":
        try:
            split_inputs_fingerprint = (
                _national_split_input_fingerprint(root, state)
                if area == "national" else None
            )
            fingerprint = _layer_snapshot(
                root, state, base, interim, settings, summary, area,
                split_inputs_fingerprint=split_inputs_fingerprint,
            )
        except (OSError, ValueError, TypeError, KeyError) as exc:
            summary.write_text(
                summary.read_text(encoding="utf-8").replace(
                    "- Status: complete", "- Status: failed"
                )
                + f"\n- Completion verification failed: {exc}\n",
                encoding="utf-8",
            )
            raise
        _write_json_atomic(
            layer_marker,
            {
                "state": state,
                "status": "complete",
                "stages": stage_states,
                "stale_products": sorted(stale_products),
                "summary": summary.name,
                "fingerprint": fingerprint,
                **(
                    {"split_inputs_fingerprint": split_inputs_fingerprint}
                    if split_inputs_fingerprint is not None else {}
                ),
            },
        )
        if area == "national":
            _prepare_national_trunk_parts(root, state)
            cleanup_national_split_inputs(state, root=root)
    return {"status": status, "summary": summary}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=int, required=True)
    parser.add_argument("--area", choices=("pilot", "national"), default="pilot")
    parser.add_argument("--root", type=Path, default=Path.cwd())
    args = parser.parse_args(argv)
    root = args.root.resolve()
    config = _load_cap45_config(root / "config" / "cap45.yaml")
    if config.scenario_area != "scenario=cap45":
        raise ValueError("cap45 pipeline requires scenario_area=scenario=cap45")
    prepare_cap45(
        args.state,
        root=root,
        source_area="national" if args.area == "national" else None,
    )
    result = run_pilot_layers(
        args.state,
        root=root,
        scenario="cap45",
        speed_kmh=config.speed_kmh,
        area=args.area,
    )
    print(f"cap45 {args.area} layers {result['status']}: {result['summary']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
