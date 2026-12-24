"""Run a partial national-network and accessibility rehearsal on an isolated root."""

from __future__ import annotations

import argparse
import os
from collections.abc import Sequence
from datetime import date
from pathlib import Path

from common.areas import area_root, metropolitan_departments, resolve_area
from common.config import load_pilot_config

from mobgrid.layers import (
    national_bridges,
    national_car_checks,
    national_car_graph,
    national_car_trunk,
    national_graphs,
)
from mobgrid.od import national_atlas, national_atlas_report
from mobgrid.od.config import load_od_config
from mobgrid.osm.config import load_network_config


def _inside(path: Path, parent: Path) -> bool:
    return path == parent or parent in path.parents


def _is_link(path: Path) -> bool:
    junction_check = getattr(path, "is_junction", None)
    return path.is_symlink() or bool(
        junction_check is not None and junction_check()
    )


def _assert_output_root_isolated(output_root: Path, input_root: Path) -> None:
    if (
        output_root == input_root
        or _inside(output_root, input_root)
        or _inside(input_root, output_root)
    ):
        raise ValueError("input and output roots must be separate sibling trees")
    current = output_root
    while current != current.parent:
        if _is_link(current):
            raise ValueError(f"output path contains a link: {current}")
        current = current.parent
    output_root.mkdir(parents=True, exist_ok=True)
    for directory, names, files in os.walk(output_root, followlinks=False):
        for name in (*names, *files):
            path = Path(directory) / name
            if _is_link(path):
                raise ValueError(f"output tree contains a link: {path}")


def _require_relative_output(value: str | Path, name: str) -> None:
    path = Path(value)
    if path.is_absolute() or ".." in path.parts:
        raise ValueError(f"{name} must stay under the rehearsal output root")


def _validate_scope(
    input_root: Path,
    output_root: Path,
    states: Sequence[int],
    departments: Sequence[str],
    scenarios: Sequence[str],
) -> tuple[tuple[int, ...], tuple[str, ...], tuple[str, ...]]:
    input_root = Path(os.path.abspath(input_root))
    output_root = Path(os.path.abspath(output_root))
    _assert_output_root_isolated(output_root, input_root)
    input_root = input_root.resolve()
    output_root = output_root.resolve()
    if (
        output_root == input_root
        or _inside(output_root, input_root)
        or _inside(input_root, output_root)
    ):
        raise ValueError("resolved input and output roots are not isolated")
    pilot = load_pilot_config(input_root / "config" / "pilot.yaml")
    network = load_network_config(input_root / "config" / "network.yaml")
    od = load_od_config(input_root / "config" / "od.yaml")
    if not states or len(states) != len(set(states)):
        raise ValueError("rehearsal states must be nonempty and unique")
    if set(states) != set(pilot.years) or set(states) != set(network.states):
        raise ValueError("rehearsal must include all configured network states")
    codes = tuple(code.removeprefix("d") for code in departments)
    all_codes = tuple(metropolitan_departments())
    if (
        not codes
        or len(codes) != len(set(codes))
        or not set(codes).issubset(all_codes)
        or set(codes) == set(all_codes)
    ):
        raise ValueError("rehearsal departments must be a unique strict subset")
    if (
        len(scenarios) != 2
        or set(scenarios) != {"baseline", "cap45"}
    ):
        raise ValueError("rehearsal scenarios must include baseline and cap45")
    for name, value in pilot.paths.items():
        _require_relative_output(value, f"pilot.paths.{name}")
    for name, value in network.gridgraph.model_dump().items():
        if isinstance(value, (str, Path)) and any(
            token in name for token in ("pattern", "directory", "path", "file")
        ):
            _require_relative_output(value, f"network.gridgraph.{name}")
        elif isinstance(value, dict) and "file" in name:
            for key, item in value.items():
                _require_relative_output(
                    item, f"network.gridgraph.{name}.{key}"
                )
    for name in (
        "results_directory",
        "atlas_results_directory",
        "atlas_national_check_report_path",
        "national_cell_density_output_pattern",
        "atlas_nature_sites_output_pattern",
        "interim_directory",
        "log_directory",
        "report_path",
        "walk_report_path",
    ):
        _require_relative_output(getattr(od, name), name)
    return tuple(states), codes, tuple(scenarios)


def _write_report(
    path: Path,
    *,
    status: str,
    input_root: Path,
    output_root: Path,
    states: Sequence[int],
    departments: Sequence[str],
    scenarios: Sequence[str],
    entries: Sequence[str],
    failure: str | None = None,
) -> None:
    lines = [
        "# Partial national-network rehearsal",
        "",
        f"- Status: {status}",
        f"- Date: {date.today().isoformat()}",
        f"- Scope: {', '.join(f'd{code}' for code in departments)}",
        f"- States: {', '.join(map(str, states))}",
        f"- Scenarios: {', '.join(scenarios)}",
        f"- Input root (read-only): `{input_root}`",
        f"- Output root: `{output_root}`",
        "",
        "## Stages",
        "",
        *(f"- {entry}" for entry in entries),
    ]
    if failure is not None:
        lines.extend(["", "## Failure", "", failure])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _record(name: str, result: object) -> str:
    if isinstance(result, dict):
        status = result.get("status", "complete")
        output = result.get("summary", result.get("output", result.get("graph", "")))
        return f"{name}: {status}; {output}"
    return f"{name}: complete; {result}"


def run_rehearsal(
    input_root: Path,
    output_root: Path,
    *,
    states: Sequence[int],
    departments: Sequence[str],
    scenarios: Sequence[str],
) -> Path:
    """Run selected national consumers without writing into the source root."""
    input_root = Path(os.path.abspath(input_root))
    output_root = Path(os.path.abspath(output_root))
    states, departments, scenarios = _validate_scope(
        input_root, output_root, states, departments, scenarios
    )
    input_root = input_root.resolve()
    output_root = output_root.resolve()
    report = output_root / "logs" / "national_rehearsal_summary.md"
    entries: list[str] = []
    scope = ", ".join(f"d{code}" for code in departments)

    def record(name: str, result: object) -> None:
        entries.append(_record(name, result))
        _write_report(
            report, status="running", input_root=input_root,
            output_root=output_root, states=states, departments=departments,
            scenarios=scenarios, entries=entries,
        )

    try:
        for state in states:
            for department in departments:
                area = area_root(resolve_area(f"d{department}", input_root), input_root)
                graph = national_graphs.run(
                    state, root=area, repo_root=input_root, check_only=True
                )
                if graph["status"] != "current":
                    raise ValueError(
                        f"area d{department} state {state} graph is stale; "
                        "rehearsal inputs were left unchanged"
                    )
        for state in states:
            for scenario in scenarios:
                bridge = national_bridges.assemble(
                    state, root=output_root, input_root=input_root,
                    departments=departments, scenario=scenario,
                )
                record(f"{state} {scenario} bridges ({scope})", bridge)
                trunk = national_car_trunk.produce(
                    state, root=output_root, input_root=input_root,
                    scenario=scenario, departments=departments,
                    read_only_area_parts=True,
                )
                record(f"{state} {scenario} trunk ({scope})", trunk)
                graph = national_car_graph.assemble(
                    state, root=output_root, input_root=input_root,
                    scenario=scenario, departments=departments,
                )
                record(f"{state} {scenario} graph ({scope})", graph)

            prepared = national_atlas.prepare(
                state, root=output_root, input_root=input_root
            )
            record(f"{state} atlas prepare", prepared)
            for scenario in scenarios:
                modes = ("car", "car_nature") if scenario == "baseline" else ("car",)
                for mode in modes:
                    result = national_atlas.run_national(
                        state, mode, root=output_root, input_root=input_root,
                        departments=departments, partial_rehearsal=True,
                        scenario=scenario,
                    )
                    record(f"{state} {scenario} {mode} atlas", result)

            for department in departments:
                for mode in ("walk", "bike"):
                    result = national_atlas.run_area(
                        state, department, mode,
                        root=output_root, input_root=input_root,
                        departments=departments, partial_rehearsal=True,
                    )
                    record(f"{state} d{department} {mode} atlas", result)
            for mode in ("walk", "bike"):
                result = national_atlas.assemble_area_atlas(
                    state, mode, root=output_root, input_root=input_root,
                    departments=departments, partial_rehearsal=True,
                )
                record(f"{state} {mode} atlas assembly", result)

            check = national_car_checks.check_area(
                state, "90", root=output_root, input_root=input_root,
                partial_departments=departments,
            )
            record(f"{state} d90 baseline graph check", check)
            for scenario in scenarios:
                result = national_car_checks.report_inhabited_components(
                    state, root=output_root, input_root=input_root,
                    departments=departments, scenario=scenario,
                )
                record(f"{state} {scenario} component report", result)

        report_output = national_atlas_report.generate_report(
            states, scenarios, root=output_root, input_root=input_root,
            partial_departments=departments,
        )
        record("national atlas report", report_output)
    except Exception as error:
        _write_report(
            report, status="failed", input_root=input_root,
            output_root=output_root, states=states, departments=departments,
            scenarios=scenarios, entries=entries,
            failure=f"{type(error).__name__}: {error}",
        )
        raise
    _write_report(
        report, status="complete", input_root=input_root,
        output_root=output_root, states=states, departments=departments,
        scenarios=scenarios, entries=entries,
    )
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-root", type=Path, required=True)
    parser.add_argument("--output-root", type=Path, required=True)
    parser.add_argument("--states", type=int, nargs="+", required=True)
    parser.add_argument("--departments", nargs="+", required=True)
    parser.add_argument(
        "--scenarios", choices=("baseline", "cap45"), nargs="+", required=True
    )
    args = parser.parse_args(argv)
    report = run_rehearsal(
        args.input_root,
        args.output_root,
        states=args.states,
        departments=args.departments,
        scenarios=args.scenarios,
    )
    print(f"Partial rehearsal complete; report: {report}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
