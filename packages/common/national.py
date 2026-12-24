"""National runner: landgrid stages for every metropolitan département.

``python -m common.national run --states 2021 2023 --stages origins,services,
nature,social,jobs,destinations --workers 4`` prepares one working folder per
area (``common.areas``), runs the stages of each area as subprocesses in that
folder, and writes a table of areas x stages.

Resumable per (area, state, stage) through ``logs/_runner/*.done`` markers in
the area folder; a failing area is recorded and its dependent stages skipped
while the other areas continue.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Generator, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from threading import Condition
from typing import Annotated

import yaml
from pydantic import BaseModel, ConfigDict, Field

from common.areas import (
    AreaSpec,
    metropolitan_departments,
    prepare_area,
    resolve_area,
)
from common.resources import (
    DuckDBLimits,
    ResourceConfig,
    load_resources,
    resource_environment,
)

LANDGRID_STAGES = ("origins", "services", "nature", "social", "jobs", "destinations")
STAGES = (
    *LANDGRID_STAGES, "road_clip", "road_edges", "elevation", "radar", "costs",
    "points", "transit_points", "graphs", "grids", "trunk", "connectors",
    "cap45", "jobs_compare",
)
NETWORK_STAGES = (
    "costs", "graphs", "points", "transit_points", "grids", "trunk", "connectors",
    "national_car_graph", "cap45", "atlas",
)
_DEPENDS = {
    "origins": (),
    "services": ("origins",),
    "nature": ("origins",),
    "social": ("origins",),
    "jobs": ("origins",),
    "jobs_compare": (),
    "destinations": ("origins", "services", "nature", "social", "jobs"),
    "road_clip": (),
    "road_edges": ("road_clip",),
    "elevation": ("road_edges",),
    "radar": ("elevation",),
    "costs": ("radar",),
    "points": ("destinations", "road_edges"),
    "transit_points": ("points",),
    "graphs": ("costs", "points", "transit_points"),
    "grids": ("graphs",),
    "trunk": ("graphs",),
    "connectors": ("trunk",),
    "atlas": ("graphs", "grids"),
    "cap45": ("costs", "graphs", "grids", "trunk", "connectors"),
}
_JOBS_GROUPS = ("BE,FZ,GZ,HZ,IZ,JZ-NZ,RZ-UZ", "OZ,PZ,QA,QB", "AZ")
# State -> OSM snapshot year and Fichiers fonciers vintage (config/jobs.yaml).
_OSM_YEAR = {2021: 2022, 2023: 2024}
_FF_VINTAGE = {2021: 2022, 2023: 2024}
NATIONAL_SUBDIR = Path("data") / "interim" / "landgrid" / "national"

Command = list[str]
logger = logging.getLogger(__name__)


class NetworkStageResources(BaseModel):
    """Network-stage memory overrides; null inherits the runner default."""

    model_config = ConfigDict(extra="forbid")

    stage_memory_gb: dict[str, Annotated[int, Field(gt=0)] | None] = Field(
        min_length=1
    )


def _stage_limits(
    resources: ResourceConfig, root: Path, stage: str | None,
) -> DuckDBLimits:
    """Resolve network-stage memory without changing existing stage limits."""
    if stage not in NETWORK_STAGES:
        return resources.runner.for_stage(stage)
    path = root / "config" / "resources_network.yaml"
    network = NetworkStageResources.model_validate(
        yaml.safe_load(path.read_text(encoding="utf-8"))
    )
    unknown = set(network.stage_memory_gb) - set(NETWORK_STAGES)
    if unknown:
        raise ValueError(f"unknown network resource stages: {sorted(unknown)}")
    if any(
        value is not None and value > resources.runner.budget_gb
        for value in network.stage_memory_gb.values()
    ):
        raise ValueError("network stage memory exceeds runner budget")
    if stage not in network.stage_memory_gb:
        raise ValueError(f"missing network resource stage: {stage}")
    memory = network.stage_memory_gb[stage]
    if memory is None:
        memory = resources.runner.memory_gb
    if memory > resources.runner.budget_gb:
        raise ValueError(f"{stage}: stage memory exceeds runner budget")
    return DuckDBLimits(memory_gb=memory, threads=resources.runner.threads)


class StageMemoryBudget:
    """Reserve configured stage memory in GB across all area threads."""

    def __init__(self, budget_gb: int) -> None:
        self.budget_gb = budget_gb
        self.used = 0
        self.waiting = 0
        self.condition = Condition()

    @contextmanager
    def reserve(
        self, memory_gb: int, log: Path, label: str,
    ) -> Generator[None, None, None]:
        if memory_gb <= 0 or memory_gb > self.budget_gb:
            raise ValueError(f"{label}: stage memory exceeds runner budget")
        with self.condition:
            if self.used + memory_gb > self.budget_gb:
                message = (
                    f"{label}: waiting for memory ({self.used} GB running + "
                    f"{memory_gb} GB requested; budget {self.budget_gb} GB)"
                )
                logger.warning(message)
                with log.open("a", encoding="utf-8") as stream:
                    stream.write(message + "\n")
                self.waiting += 1
                self.condition.notify_all()
                try:
                    self.condition.wait_for(
                        lambda: self.used + memory_gb <= self.budget_gb
                    )
                finally:
                    self.waiting -= 1
            self.used += memory_gb
        try:
            yield
        finally:
            with self.condition:
                self.used -= memory_gb
                self.condition.notify_all()


@dataclass(frozen=True)
class Step:
    """One (stage, state) unit: an ordered list of commands run in the area."""

    stage: str
    state: int
    commands: tuple[tuple[str, ...], ...]

    @property
    def key(self) -> str:
        """Marker file stem."""
        return f"{self.stage}_{self.state}"


@dataclass
class StepResult:
    """Outcome of one step."""

    status: str  # done, reused, failed, skipped
    seconds: float = 0.0
    detail: str = ""


@dataclass
class AreaResult:
    """Outcomes of all steps of one area."""

    area: str
    steps: dict[str, StepResult] = field(default_factory=dict)


def _module(name: str, *args: str | int) -> tuple[str, ...]:
    return (sys.executable, "-m", name, *(str(arg) for arg in args))


def _origins_commands(state: int) -> tuple[tuple[str, ...], ...]:
    ff = _module("landgrid.origins.fichiers_fonciers", "--vintage", _FF_VINTAGE[state])
    outputs = _module("landgrid.origins.outputs", "--year", state)
    if state == 2021:
        return (
            ff,
            _module("landgrid.origins.downscale", "--year", 2021),
            _module("landgrid.origins.composition", "--year", 2021),
            outputs,
        )
    return (
        ff,
        _module("landgrid.origins.temporal", "--base", 2021, "--target", state),
        outputs,
    )


def _jobs_commands(
    state: int, national_dir: Path | None, national_controls: Path | None = None,
) -> tuple[tuple[str, ...], ...]:
    osm = list(
        _module(
            "landgrid.jobs.osm_public", "--year", _OSM_YEAR[state],
            "--manifest", "config/sources.yaml", "--pilot-config", "config/pilot.yaml",
        )
    )
    if national_dir is not None:
        osm += ["--national-dir", str(national_dir)]
    year = ("--year", state)
    allocations = [
        list(_module("landgrid.jobs.allocate", *year, "--groups", groups))
        for groups in _JOBS_GROUPS
    ]
    if national_controls is not None:
        for command in allocations:
            command.extend(("--national-controls", str(national_controls)))
    output = list(_module("landgrid.jobs.outputs", *year))
    if national_controls is not None:
        output.extend(("--national-controls", str(national_controls)))
    return (
        tuple(osm),
        _module("landgrid.jobs.controls", *year),
        _module("landgrid.jobs.ff_premises", *year),
        _module("landgrid.jobs.agriculture", *year),
        _module("landgrid.jobs.public_sites", *year, *(
            ("--national-dir", str(national_dir)) if national_dir is not None else ()
        )),
        *(tuple(command) for command in allocations),
        tuple(output),
    )


def _jobs_comparison_commands(
    state: int, national_dir: Path | None = None,
) -> tuple[tuple[str, ...], ...]:
    """Run missing key prerequisites, then export raw core commune evidence."""
    year = ("--year", state)
    return _jobs_commands(state, national_dir)[:5] + (
        _module("landgrid.jobs.national_keys", *year),
    )


def build_steps(
    states: Sequence[int],
    stages: Sequence[str],
    national_dir: Path | None,
    national_controls: Path | None = None,
) -> list[Step]:
    """Return the ordered steps of one area for the requested states and stages."""
    wanted = set(stages)
    unknown = wanted - set(_DEPENDS)
    if unknown:
        raise ValueError(f"unknown stages: {sorted(unknown)}")
    nature_dir = ("--national-dir", str(national_dir)) if national_dir else ()
    steps = []
    for state in sorted(states):
        if "origins" in wanted:
            steps.append(Step("origins", state, _origins_commands(state)))
    for state in sorted(states):
        if "services" in wanted:
            command = _module("landgrid.services", "--year", state)
            steps.append(Step("services", state, (command,)))
        if "nature" in wanted:
            commands = [
                _module("landgrid.nature", "polygons", "--year", state, *nature_dir)
            ]
            if state == max(states) and len(states) == 2:
                commands.append(_module("landgrid.nature", "report"))
            steps.append(Step("nature", state, tuple(commands)))
        if "jobs" in wanted:
            steps.append(
                Step(
                    "jobs", state,
                    _jobs_commands(state, national_dir, national_controls),
                )
            )
        if "jobs_compare" in wanted:
            steps.append(
                Step(
                    "jobs_compare", state,
                    _jobs_comparison_commands(state, national_dir),
                )
            )
        if "social" in wanted:
            command = _module("landgrid.destinations", "social", "--year", state)
            steps.append(Step("social", state, (command,)))
    for state in sorted(states):
        if "destinations" in wanted:
            steps.append(
                Step("destinations", state,
                     (_module("landgrid.destinations", "--year", state),))
            )
        if "road_clip" in wanted:
            steps.append(Step("road_clip", state, (_module(
                "mobgrid.osm.national_roads", "clip", "--state", state,
                "--area", "{area}", "--root", "{repo_root}", "--worker",
            ),)))
        if "road_edges" in wanted:
            steps.append(Step("road_edges", state, (_module(
                "mobgrid.osm.edges", "--state", state, "--area", "national",
                "--input-area", "national_roads", "--network-margin",
            ),)))
        if "elevation" in wanted:
            steps.append(Step("elevation", state, (
                _module("mobgrid.osm.unpack_bdalti"),
                _module(
                    "mobgrid.osm.elevation", "--state", state, "--area", "national",
                    "--ways-area", "national_roads",
                ),
            )))
        if "radar" in wanted:
            steps.append(Step("radar", state, (_module(
                "mobgrid.osm.national_radar_area", "--state", state,
                "--area", "{area}", "--repo-root", "{repo_root}",
            ),)))
        if "costs" in wanted:
            steps.append(Step("costs", state, (_module(
                "mobgrid.osm.costs", "--state", state,
                "--department-area", "{area}", "--repo-root", "{repo_root}",
            ),)))
        if "points" in wanted:
            steps.append(Step("points", state, (_module(
                "mobgrid.layers.gridgraph", "points", "--state", state,
                "--area", "national", "--core-only", "--repo-root", "{repo_root}",
            ),)))
        if "transit_points" in wanted:
            steps.append(Step("transit_points", state, (_module(
                "mobgrid.layers.national_transit", "area", "--state", state,
                "--repo-root", "{repo_root}",
            ),)))
        if "graphs" in wanted:
            steps.append(Step("graphs", state, (_module(
                "mobgrid.layers.national_graphs", "--state", state,
                "--repo-root", "{repo_root}",
            ),)))
        if "grids" in wanted:
            grid_commands = []
            for command, mode in (("car-edges", "car"), ("bike-edges", "bike")):
                grid_commands.extend((
                    _module(
                        "mobgrid.layers.gridgraph", command, "--state", state,
                        "--area", "national", "--core-only",
                    ),
                    _module(
                        "mobgrid.layers.grid_parts", "--state", state,
                        "--area", "national", "--mode", mode,
                    ),
                ))
            steps.append(Step("grids", state, tuple(grid_commands)))
        if "trunk" in wanted:
            steps.append(Step("trunk", state, (_module(
                "mobgrid.layers.trunk", "links", "--state", state,
                "--area", "national", "--core-only",
            ),)))
        if "connectors" in wanted:
            steps.append(Step("connectors", state, tuple(
                _module(
                    "mobgrid.layers.trunk", "connectors", "--state", state,
                    "--area", "national", "--variant", variant, "--core-only",
                )
                for variant in ("own_cell", "block5")
            )))
        if "atlas" in wanted:
            steps.append(Step("atlas", state, tuple(
                _module(
                    "mobgrid.od.national_atlas", "area", "--state", state,
                    "--department", "{area}", "--mode", mode,
                    "--root", "{repo_root}",
                )
                for mode in ("walk", "bike")
            )))
        if "cap45" in wanted:
            steps.append(Step("cap45", state, (_module(
                "mobgrid.layers.cap45_pipeline",
                "--state", state,
                "--area", "national",
            ),)))
    return steps


def _run_command(
    command: Sequence[str], cwd: Path, log: Path, *, stage: str | None = None,
    limits: DuckDBLimits | None = None,
) -> int:
    resources = load_resources(cwd / "config" / "resources.yaml")
    spill = resources.spill_root(cwd)
    spill.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="worker_", dir=spill) as directory, \
            log.open("a", encoding="utf-8") as stream:
        stream.write(f"\n$ {' '.join(command)}\n")
        stream.flush()
        env = os.environ.copy()
        env.update(resource_environment(
            limits or _stage_limits(resources, cwd, stage), Path(directory),
        ))
        return subprocess.run(
            list(command), cwd=cwd, stdout=stream, stderr=subprocess.STDOUT, env=env
        ).returncode


def _marker(root: Path, step: Step) -> Path:
    return root / "logs" / "_runner" / f"{step.key}.done.json"


def _radar_marker_current(repo_root: Path, spec: AreaSpec, state: int) -> bool:
    from mobgrid.osm.national_radar_area import area_checkpoint_current

    return area_checkpoint_current(repo_root, spec, state)


def _cap45_layer_snapshot_current(root: Path, state: int) -> bool:
    """Check whether cap45 proves the area's scenario layers complete."""
    if not all(
        (root / "config" / name).is_file()
        for name in ("pilot.yaml", "network.yaml", "cap45.yaml")
    ):
        return False
    from mobgrid.layers.cap45_pipeline import validate_cap45_layers

    try:
        validate_cap45_layers(root, state, area="national")
    except ValueError:
        return False
    return True


def _cleaned_national_layers_current(root: Path, state: int) -> bool:
    """Check cap45, both durable trunk parts, and completed split cleanup."""
    if not _cap45_layer_snapshot_current(root, state):
        return False
    from mobgrid.layers.cap45 import _load_cap45_config
    from mobgrid.layers.national_car_trunk import (
        StaleCleanedTrunkPartError,
        prepare_area_part,
    )

    from common.config import load_pilot_config

    pilot = load_pilot_config(root / "config" / "pilot.yaml")
    cap45 = _load_cap45_config(root / "config" / "cap45.yaml")
    state_root = root / pilot.paths["base"] / "network" / str(state)
    split_names = (
        cap45.files.split_edges,
        cap45.files.split_edge_costs,
        "_split/nodes_car.parquet",
        "_split/nodes_bike.parquet",
        "_split/nodes_foot.parquet",
    )
    if any(
        (state_root / area / name).exists()
        for area in ("national", "scenario=cap45")
        for name in split_names
    ):
        return False
    try:
        for scenario in ("baseline", "cap45"):
            prepare_area_part(
                root, state, str(pilot.department), scenario=scenario
            )
    except StaleCleanedTrunkPartError:
        raise
    except (FileNotFoundError, ValueError):
        return False
    return True


def _graph_checkpoint_current(root: Path, repo_root: Path, state: int) -> bool:
    """Validate current graph inputs as well as persistent outputs."""
    from mobgrid.layers import national_graphs

    try:
        return national_graphs.run(
            state, root=root, repo_root=repo_root, check_only=True
        )["status"] == "current"
    except (OSError, ValueError):
        return False


def _out_of_memory(code: int, log: Path, offset: int) -> bool:
    """Recognise explicit memory failures from this command, not older log lines."""
    if code & 0xFFFFFFFF == 0xC0000017:
        return True
    if not log.is_file():
        return False
    with log.open("rb") as stream:
        stream.seek(offset)
        output = stream.read().decode("utf-8", errors="replace").casefold()
    return any(message in output for message in (
        "out of memory error", "outofmemoryexception", "memoryerror",
        "std::bad_alloc", "cannot allocate memory",
    ))


def run_area(
    spec: AreaSpec,
    repo_root: Path,
    steps: Sequence[Step],
    *,
    runner: Callable[[Sequence[str], Path, Path], int] = _run_command,
    force: bool = False,
    memory_budget: StageMemoryBudget | None = None,
) -> AreaResult:
    """Reuse success markers unless forced; retry unmarked steps in order.

    Nonzero exits (including native crashes) never create success markers.
    Failures skip dependent stages only within the current invocation.
    """
    result = AreaResult(spec.name)
    root = prepare_area(spec, repo_root)
    resources = load_resources(repo_root / "config" / "resources.yaml")
    budget = memory_budget or StageMemoryBudget(resources.runner.budget_gb)
    (root / "logs" / "_runner").mkdir(parents=True, exist_ok=True)
    log = root / "logs" / f"{date.today().isoformat()}_national_{spec.name}.log"
    failed: set[tuple[str, int]] = set()
    cap45_snapshots: dict[int, bool] = {}
    cleaned_layers: dict[int, bool] = {}
    for step in steps:
        blockers = [
            dep for dep in _DEPENDS[step.stage] if (dep, step.state) in failed
        ]
        if blockers:
            if step.stage in (
                "costs", "points", "transit_points", "graphs", "grids",
                "trunk", "connectors", "atlas", "cap45"
            ):
                _marker(root, step).unlink(missing_ok=True)
            result.steps[step.key] = StepResult("skipped", detail=f"after {blockers}")
            failed.add((step.stage, step.state))
            continue
        cap45_snapshot_was_current = False
        if step.stage in ("graphs", "grids", "trunk", "connectors", "cap45") \
                and not force:
            if step.state not in cap45_snapshots:
                snapshot_current = _cap45_layer_snapshot_current(
                    root, step.state
                )
                if snapshot_current and not _graph_checkpoint_current(
                    root, repo_root, step.state
                ):
                    raise ValueError(
                        f"area {spec.name} state {step.state}: completed cap45 "
                        "snapshot has stale or unavailable graph inputs; restore "
                        "matching inputs or rebuild in a separate area tree. "
                        "Existing products were preserved."
                    )
                cap45_snapshots[step.state] = snapshot_current
            cap45_snapshot_was_current = cap45_snapshots[step.state]
            if step.stage == "cap45":
                if cap45_snapshot_was_current and step.state not in cleaned_layers:
                    cleaned_layers[step.state] = _cleaned_national_layers_current(
                        root, step.state
                    )
                if cap45_snapshot_was_current and cleaned_layers[step.state]:
                    result.steps[step.key] = StepResult("reused")
                    continue
            elif cap45_snapshot_was_current:
                result.steps[step.key] = StepResult(
                    "reused",
                    detail="validated complete cap45 layer snapshot",
                )
                continue
        marker = _marker(root, step)
        if marker.exists() and not force and step.stage not in (
            "costs", "points", "transit_points", "graphs", "grids", "trunk",
            "connectors", "atlas", "cap45", "jobs_compare", "jobs"
        ) and (
            step.stage != "radar" or _radar_marker_current(repo_root, spec, step.state)
        ):
            result.steps[step.key] = StepResult("reused")
            continue
        if step.stage == "radar":
            marker.unlink(missing_ok=True)
        if step.stage in (
            "costs", "points", "transit_points", "graphs", "grids", "trunk",
            "connectors", "atlas", "cap45", "jobs_compare", "jobs"
        ):
            marker.unlink(missing_ok=True)
        if force:
            marker.unlink(missing_ok=True)
        started = time.perf_counter()
        status = "done"
        detail = ""
        limits = _stage_limits(resources, repo_root, step.stage)
        retry_memory = resources.runner.retry_memory_gb.get(step.stage)
        while True:
            failure_code = 0
            failure_offset = 0
            with budget.reserve(limits.memory_gb, log, f"{spec.name} {step.key}"):
                for command in step.commands:
                    resolved = tuple(
                        spec.name if value == "{area}" else
                        str(repo_root.resolve()) if value == "{repo_root}" else value
                        for value in command
                    )
                    failure_offset = log.stat().st_size if log.exists() else 0
                    code = (
                        _run_command(
                            resolved, root, log, stage=step.stage, limits=limits
                        )
                        if runner is _run_command else runner(resolved, root, log)
                    )
                    if code != 0:
                        failure_code = code
                        detail = f"exit {code}: {' '.join(command[2:5])}"
                        break
            if not failure_code:
                status = (
                    "reused"
                    if step.stage == "cap45" and cap45_snapshot_was_current
                    else "done"
                )
                detail = (
                    "reused cap45 layers; finalized trunk parts and split cleanup"
                    if status == "reused" and step.stage == "cap45"
                    else ""
                )
                break
            if retry_memory is None or not _out_of_memory(
                failure_code, log, failure_offset
            ):
                status = "failed"
                break
            with log.open("a", encoding="utf-8") as stream:
                stream.write(
                    f"{spec.name} {step.key}: out of memory at {limits.memory_gb} GB; "
                    f"retrying at {retry_memory} GB\n"
                )
            limits = DuckDBLimits(memory_gb=retry_memory, threads=limits.threads)
            retry_memory = None
        seconds = time.perf_counter() - started
        result.steps[step.key] = StepResult(status, seconds, detail)
        if status == "failed":
            failed.add((step.stage, step.state))
        else:
            marker.write_text(json.dumps({"seconds": seconds}), encoding="utf-8")
    return result


def summary_table(results: Sequence[AreaResult], steps: Sequence[Step]) -> str:
    """Render areas x steps as a Markdown table with status and elapsed time."""
    keys = [step.key for step in steps]
    lines = [
        "| area | " + " | ".join(keys) + " |",
        "|---|" + "---|" * len(keys),
    ]
    for item in results:
        cells = []
        for key in keys:
            step = item.steps.get(key)
            if step is None:
                cells.append("")
            elif step.status in ("done", "failed"):
                cells.append(f"{step.status} {step.seconds:.0f}s")
            else:
                cells.append(step.status)
        lines.append(f"| {item.area} | " + " | ".join(cells) + " |")
    failures = [
        f"- {item.area} {key}: {step.detail}"
        for item in results
        for key, step in item.steps.items()
        if step.status == "failed"
    ]
    return "\n".join(lines + ([""] + ["Failures:"] + failures if failures else []))


def run_all(
    areas: Sequence[str],
    states: Sequence[int],
    stages: Sequence[str],
    *,
    repo_root: Path,
    workers: int,
    national_dir: Path | None,
    national_controls: Path | None = None,
    force: bool = False,
    runner: Callable[[Sequence[str], Path, Path], int] = _run_command,
) -> tuple[list[AreaResult], list[Step]]:
    """Run every area (in parallel) and return results in the requested order."""
    steps = build_steps(states, stages, national_dir, national_controls)
    resources = load_resources(repo_root / "config" / "resources.yaml")
    resources.validate_workers(workers)
    budget = StageMemoryBudget(resources.runner.budget_gb)

    def work(name: str) -> AreaResult:
        spec = resolve_area(name, repo_root)
        try:
            return run_area(
                spec, repo_root, steps, runner=runner, force=force,
                memory_budget=budget,
            )
        except Exception as error:  # noqa: BLE001 - recorded, other areas go on
            failed = AreaResult(spec.name)
            failed.steps[steps[0].key] = StepResult("failed", detail=repr(error))
            return failed

    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        return list(pool.map(work, areas)), steps


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="common.national")
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run", help="run landgrid stages for many areas")
    run.add_argument("--states", type=int, nargs="+", default=[2021, 2023])
    run.add_argument("--stages", default=",".join(LANDGRID_STAGES))
    run.add_argument("--workers", type=int)
    run.add_argument(
        "--areas", nargs="+", help="dXX codes (default: all 96 départements)"
    )
    run.add_argument("--repo-root", type=Path, default=Path.cwd())
    run.add_argument(
        "--local-osm", action="store_true",
        help="scan the PBF per area instead of clipping the national pass (slow)",
    )
    run.add_argument("--force", action="store_true")
    choose = sub.add_parser(
        "choose-jobs", help="compare national core keys and build commune controls"
    )
    choose.add_argument("--states", type=int, nargs="+", default=[2021, 2023])
    choose.add_argument("--workers", type=int)
    choose.add_argument("--repo-root", type=Path, default=Path.cwd())
    return parser


def _choose_jobs(args: argparse.Namespace) -> int:
    """Export raw core keys, then fit and choose over complete national EPCIs."""
    repo_root = args.repo_root.resolve()
    jobs_config = yaml.safe_load(
        (repo_root / "config" / "jobs.yaml").read_text(encoding="utf-8")
    )
    if sorted(args.states) != sorted(jobs_config["premises"]["vintages"]):
        print(
            "national jobs choice requires every configured census year",
            file=sys.stderr,
        )
        return 2
    resources = load_resources(repo_root / "config" / "resources.yaml")
    workers = args.workers or resources.runner.workers
    try:
        resources.validate_workers(workers)
    except ValueError as error:
        print(str(error), file=sys.stderr)
        return 2
    names = [f"d{code}" for code in metropolitan_departments()]
    started = time.perf_counter()
    from landgrid.jobs.ff_premises import national_typeact_samples
    from landgrid.origins.job import open_restricted_connection

    connection, spill = open_restricted_connection(repo_root / "data" / "interim")
    try:
        for state in args.states:
            national_typeact_samples(connection, repo_root, state)
    finally:
        connection.close()
        spill.cleanup()
    results, steps = run_all(
        names,
        args.states,
        ["jobs_compare"],
        repo_root=repo_root,
        workers=workers,
        national_dir=repo_root / NATIONAL_SUBDIR,
    )
    table = summary_table(results, steps)
    summary_path = repo_root / "logs" / (
        f"{date.today().isoformat()}_national_jobs_choice_summary.md"
    )
    summary_path.parent.mkdir(parents=True, exist_ok=True)
    summary_path.write_text(
        f"# National jobs key comparison\n\n"
        f"Elapsed {time.perf_counter() - started:.0f} s, {workers} workers.\n\n"
        f"{table}\n",
        encoding="utf-8",
    )
    if any(
        result.status == "failed"
        for area in results for result in area.steps.values()
    ):
        print(table)
        print(f"summary: {summary_path}")
        return 1
    from landgrid.jobs.national_choice import (
        build_national_allocation_targets,
        build_national_choice,
        build_national_controls,
    )

    controls = build_national_controls(repo_root)
    choice, report = build_national_choice(repo_root)
    targets = build_national_allocation_targets(repo_root)
    print(f"National choice: {choice}")
    print(f"Choice report: {report}")
    print(f"National controls: {controls}")
    print(f"National commune allocation targets: {targets}")
    print(f"summary: {summary_path}")
    return 0


def main(argv: list[str] | None = None) -> int:
    """Entry point for national area runs and the global jobs-choice phase."""
    args = _parser().parse_args(argv)
    if args.command == "choose-jobs":
        return _choose_jobs(args)
    repo_root = args.repo_root.resolve()
    resources = load_resources(repo_root / "config" / "resources.yaml")
    if args.workers is None:
        args.workers = resources.runner.workers
    try:
        resources.validate_workers(args.workers)
    except ValueError as error:
        print(str(error), file=sys.stderr)
        return 2
    names = args.areas or [f"d{code}" for code in metropolitan_departments()]
    national_dir = None if args.local_osm else repo_root / NATIONAL_SUBDIR
    stages = args.stages.split(",")
    if "jobs_compare" in stages and "jobs" in stages:
        print(
            "jobs_compare and jobs must be separate: run choose-jobs before jobs",
            file=sys.stderr,
        )
        return 2
    national_controls = None
    if "jobs" in stages and names != ["pilot"]:
        jobs_config = yaml.safe_load(
            (repo_root / "config" / "jobs.yaml").read_text(encoding="utf-8")
        )
        choice_path = (
            repo_root / jobs_config["report"]["national_directory"]
            / jobs_config["market"]["choice_file"]
        )
        national_controls = repo_root / jobs_config["report"]["national_directory"]
        control_files = [
            national_controls
            / jobs_config["report"][f"{kind}_pattern"].format(year=state)
            for state in args.states
            for kind in ("commune", "epci")
        ]
        target_files = [
            national_controls
            / jobs_config["report"]["allocation_targets_pattern"].format(year=state)
            for state in args.states
        ]
        if (
            not choice_path.is_file()
            or json.loads(choice_path.read_text(encoding="utf-8")).get("scope")
            != "national_core_communes"
            or not all(path.is_file() for path in (*control_files, *target_files))
        ):
            print(
                "national jobs choice/controls are missing; run "
                "`python -m common.national choose-jobs` first",
                file=sys.stderr,
            )
            return 2
    if (
        national_dir is not None
        and {"jobs", "nature"}.intersection(stages)
        and not (national_dir / "departments.parquet").exists()
    ):
        print(f"missing national OSM passes under {national_dir}; run them first "
              "(python -m landgrid.osm.national jobs|nature) or use --local-osm")
        return 2
    started = time.perf_counter()
    results, steps = run_all(
        names, args.states, stages, repo_root=repo_root,
        workers=args.workers, national_dir=national_dir,
        national_controls=national_controls, force=args.force,
    )
    table = summary_table(results, steps)
    out = repo_root / "logs" / f"{date.today().isoformat()}_national_run_summary.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        f"# National run\n\nElapsed {time.perf_counter() - started:.0f} s, "
        f"{args.workers} workers.\n\n{table}\n",
        encoding="utf-8",
    )
    print(table)
    print(f"summary: {out}")
    return 1 if any(
        s.status == "failed" for r in results for s in r.steps.values()
    ) else 0


if __name__ == "__main__":
    raise SystemExit(main())

