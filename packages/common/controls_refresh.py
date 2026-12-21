"""Refresh national employment controls and compare them with prior outputs."""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Callable, Sequence

import duckdb

from common.areas import (
    AreaSpec,
    metropolitan_departments,
    prepare_area,
    resolve_area,
)
from common.national import _run_command
from common.resources import load_resources

RefreshRunner = Callable[[Sequence[str], Path, Path], int]
RefreshJob = tuple[AreaSpec, Path, Sequence[int], Path, RefreshRunner, float]


@dataclass(frozen=True)
class ParquetComparison:
    """Row-level comparison for one control output."""

    changed: bool
    before_rows: int | None
    after_rows: int | None
    before_only: int | None
    after_only: int | None


@dataclass
class AreaRefresh:
    """Control and dependent farm-land outcomes for one area."""

    area: str
    controls: dict[int, dict[str, ParquetComparison]] = field(default_factory=dict)
    control_status: dict[int, str] = field(default_factory=dict)
    rules_by_state: dict[int, tuple[str, ...]] = field(default_factory=dict)
    farm_status: dict[int, str] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)
    snapshot_files: list[Path] = field(default_factory=list, repr=False)

    def changed_states(self) -> set[int]:
        """Return states whose existing commune or EPCI controls changed."""
        return {
            year
            for year, products in self.controls.items()
            if any(
                products[name].changed
                for name in ("commune", "epci")
                if name in products
            )
        }


def compare_parquet_rows(
    before: Path, after: Path, relative_tolerance: float
) -> ParquetComparison:
    """Compare control rows, allowing configured relative float summation noise."""
    if not before.is_file() or not after.is_file():
        return ParquetComparison(
            changed=before.is_file() != after.is_file(),
            before_rows=None,
            after_rows=None,
            before_only=None,
            after_only=None,
        )
    with duckdb.connect(":memory:") as connection:
        before_schema = connection.execute(
            "DESCRIBE SELECT * FROM read_parquet(?)", [str(before)]
        ).fetchall()
        after_schema = connection.execute(
            "DESCRIBE SELECT * FROM read_parquet(?)", [str(after)]
        ).fetchall()
        if before_schema != after_schema:
            return ParquetComparison(True, None, None, None, None)
        before_rows = int(connection.execute(
            "SELECT count(*) FROM read_parquet(?)", [str(before)]
        ).fetchone()[0])
        after_rows = int(connection.execute(
            "SELECT count(*) FROM read_parquet(?)", [str(after)]
        ).fetchone()[0])
        numeric_types = (
            "TINYINT", "SMALLINT", "INTEGER", "BIGINT", "HUGEINT",
            "UTINYINT", "USMALLINT", "UINTEGER", "UBIGINT", "FLOAT",
            "REAL", "DOUBLE", "DECIMAL",
        )
        columns = [(row[0], row[1]) for row in before_schema]
        numeric_columns = [
            name for name, kind in columns
            if kind.startswith(numeric_types)
        ]
        key_columns = [
            name for name, kind in columns
            if not kind.startswith(numeric_types)
        ]
        if not key_columns or not numeric_columns:
            before_only = int(connection.execute(
                "SELECT count(*) FROM (SELECT * FROM read_parquet(?) "
                "EXCEPT ALL SELECT * FROM read_parquet(?))",
                [str(before), str(after)],
            ).fetchone()[0])
            after_only = int(connection.execute(
                "SELECT count(*) FROM (SELECT * FROM read_parquet(?) "
                "EXCEPT ALL SELECT * FROM read_parquet(?))",
                [str(after), str(before)],
            ).fetchone()[0])
        else:
            quoted_keys = ", ".join(f'"{name}"' for name in key_columns)
            duplicates = connection.execute(
                "SELECT count(*) FROM (SELECT " + quoted_keys
                + " FROM read_parquet(?) GROUP BY " + quoted_keys
                + " HAVING count(*) > 1)",
                [str(before)],
            ).fetchone()[0]
            duplicates += connection.execute(
                "SELECT count(*) FROM (SELECT " + quoted_keys
                + " FROM read_parquet(?) GROUP BY " + quoted_keys
                + " HAVING count(*) > 1)",
                [str(after)],
            ).fetchone()[0]
            if duplicates:
                before_only = int(connection.execute(
                    "SELECT count(*) FROM (SELECT * FROM read_parquet(?) "
                    "EXCEPT ALL SELECT * FROM read_parquet(?))",
                    [str(before), str(after)],
                ).fetchone()[0])
                after_only = int(connection.execute(
                    "SELECT count(*) FROM (SELECT * FROM read_parquet(?) "
                    "EXCEPT ALL SELECT * FROM read_parquet(?))",
                    [str(after), str(before)],
                ).fetchone()[0])
            else:
                join = " AND ".join(
                    f'p."{name}" IS NOT DISTINCT FROM n."{name}"'
                    for name in key_columns
                )
                numeric_difference = " OR ".join(
                    f'(p."{name}" IS DISTINCT FROM n."{name}" AND '
                    f'(p."{name}" IS NULL OR n."{name}" IS NULL OR '
                    f'abs(p."{name}" - n."{name}") > ? * greatest('
                    f'abs(p."{name}"), abs(n."{name}"))))'
                    for name in numeric_columns
                )
                before_only, after_only = connection.execute(
                    f"""
                    WITH previous AS (
                        SELECT *, TRUE AS present FROM read_parquet(?)
                    ), newer AS (
                        SELECT *, TRUE AS present FROM read_parquet(?)
                    )
                    SELECT
                        count(*) FILTER (
                            WHERE p.present IS NOT NULL AND
                            (n.present IS NULL OR {numeric_difference})
                        ) AS before_only,
                        count(*) FILTER (
                            WHERE n.present IS NOT NULL AND
                            (p.present IS NULL OR {numeric_difference})
                        ) AS after_only
                    FROM previous p FULL OUTER JOIN newer n ON {join}
                    """,
                    [
                        str(before),
                        str(after),
                        *([relative_tolerance] * len(numeric_columns)),
                        *([relative_tolerance] * len(numeric_columns)),
                    ],
                ).fetchone()
                before_only, after_only = int(before_only), int(after_only)
    return ParquetComparison(
        before_only > 0 or after_only > 0,
        before_rows,
        after_rows,
        before_only,
        after_only,
    )


def _control_paths(root: Path, years: Sequence[int]) -> dict[int, dict[str, Path]]:
    from landgrid.jobs.controls import load_jobs_config

    config = load_jobs_config(root / "config" / "jobs.yaml")
    directory = root / config.report.output_directory
    outputs = {
        year: {
            "commune": directory / config.report.commune_pattern.format(year=year),
            "epci": directory / config.report.epci_pattern.format(year=year),
            "members": directory
            / config.report.commune_members_pattern.format(year=year),
        }
        for year in years
    }
    return outputs


def _run_area_controls(
    spec: AreaSpec,
    repo_root: Path,
    states: Sequence[int],
    snapshots: Path,
    runner: RefreshRunner,
    relative_tolerance: float,
) -> AreaRefresh:
    """Rerun one area's controls, compare old outputs, then refresh dependent keys."""
    root = prepare_area(spec, repo_root)
    outputs = _control_paths(root, states)
    result = AreaRefresh(spec.name)
    area_snapshot = snapshots / spec.name
    log = root / "logs" / f"{date.today().isoformat()}_controls_refresh.log"
    log.parent.mkdir(parents=True, exist_ok=True)

    for year in states:
        previous: dict[str, Path | None] = {}
        for name, output in outputs[year].items():
            saved = area_snapshot / str(year) / output.name
            if output.is_file():
                saved.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(output, saved)
                result.snapshot_files.append(saved)
                previous[name] = saved
            else:
                previous[name] = None

        command = (
            sys.executable,
            "-m",
            "landgrid.jobs.controls",
            "--year",
            str(year),
            "--force",
        )
        try:
            code = runner(command, root, log)
        except Exception as error:  # noqa: BLE001 - record area failures and continue
            result.control_status[year] = "failed"
            result.errors.append(f"{year} controls: {error!r}")
            code = -1
        if code != 0:
            result.control_status[year] = f"failed (exit {code})"
            continue
        missing_outputs = [
            str(path) for path in outputs[year].values() if not path.is_file()
        ]
        if missing_outputs:
            result.control_status[year] = "failed (missing output)"
            result.errors.append(
                f"{year} controls outputs missing: {missing_outputs}"
            )
            continue
        result.control_status[year] = "done"
        from landgrid.jobs.controls import load_jobs_config

        config = load_jobs_config(root / "config" / "jobs.yaml")
        summary_path = (
            root / config.report.output_directory
            / config.report.summary_pattern.format(year=year)
        )
        summary = json.loads(summary_path.read_text(encoding="utf-8"))
        result.rules_by_state[year] = tuple(
            f"{item['rule']}:{item['source']}->"
            f"{item.get('control_commune', ','.join(item['successors']))}"
            for item in summary.get("commune_mapping_rules", [])
        )
        comparisons = {
            name: compare_parquet_rows(
                saved, outputs[year][name], relative_tolerance
            )
            if saved is not None
            else ParquetComparison(
                outputs[year][name].is_file(), None, None, None, None
            )
            for name, saved in previous.items()
        }
        result.controls[year] = comparisons
        from landgrid.jobs.controls import _file_signatures

        for name, comparison in comparisons.items():
            saved = previous[name]
            if saved is not None and not comparison.changed:
                shutil.copy2(saved, outputs[year][name])
        summary["output_signatures"] = _file_signatures(
            list(outputs[year].values()), root
        )
        summary_path.write_text(
            json.dumps(summary, indent=2) + "\n", encoding="utf-8"
        )
        if not any(
            comparisons[name].changed for name in ("commune", "epci")
        ):
            result.farm_status[year] = "not needed"
            continue
        farm_command = (
            sys.executable,
            "-m",
            "landgrid.jobs.agriculture",
            "--year",
            str(year),
        )
        try:
            farm_code = runner(farm_command, root, log)
        except Exception as error:  # noqa: BLE001 - record area failures and continue
            result.farm_status[year] = "failed"
            result.errors.append(f"{year} farm land: {error!r}")
            continue
        result.farm_status[year] = (
            "done" if farm_code == 0 else f"failed (exit {farm_code})"
        )
    return result


def _render_report(results: Sequence[AreaRefresh], states: Sequence[int]) -> str:
    """Render output changes and dependent farm-land refreshes by area."""
    lines = [
        "# National controls refresh",
        "",
        "Existing commune and EPCI Parquet files were compared row-for-row "
        "using the configured relative tolerance for numeric columns. A newly "
        "created control-members crosswalk is reported separately.",
        "",
        "| area | state | controls | changed outputs | new crosswalk | "
        "row differences | COG rules | farm land |",
        "|---|---:|---|---|---|---:|---|---|",
    ]
    for area in sorted(results, key=lambda item: item.area):
        for year in states:
            status = area.control_status.get(year, "not run")
            products = area.controls.get(year, {})
            changed = [
                name for name, comparison in products.items()
                if name in ("commune", "epci") and comparison.changed
            ]
            row_diffs = sum(
                (comparison.before_only or 0) + (comparison.after_only or 0)
                for name, comparison in products.items()
                if name in ("commune", "epci")
            )
            members = products.get("members")
            crosswalk = (
                "yes" if members and members.before_rows is None and members.changed
                else "no"
            )
            lines.append(
                f"| {area.area} | {year} | {status} | "
                f"{', '.join(changed) or 'none'} | {crosswalk} | {row_diffs} | "
                f"{'; '.join(area.rules_by_state.get(year, ())) or 'none'} | "
                f"{area.farm_status.get(year, 'not run')} |"
            )
        lines.extend(f"- {area.area}: {error}" for error in area.errors)
    changes = sorted({
        area.area
        for area in results
        if area.changed_states()
    })
    changed_areas = ", ".join(changes) or "none"
    lines.extend(["", f"Areas with changed existing controls: {changed_areas}."])
    return "\n".join(lines) + "\n"


def refresh_controls(
    areas: Sequence[str],
    states: Sequence[int],
    *,
    repo_root: Path,
    workers: int,
    runner: RefreshRunner = _run_command,
) -> tuple[list[AreaRefresh], Path]:
    """Refresh all requested controls and publish comparisons before cleanup."""
    repo_root = repo_root.resolve()
    resources = load_resources(repo_root / "config" / "resources.yaml")
    resources.validate_workers(workers)
    from landgrid.jobs.controls import load_jobs_config

    relative_tolerance = load_jobs_config(
        repo_root / "config" / "jobs.yaml"
    ).report.conservation_relative_tolerance
    run_id = datetime.now().strftime("%Y%m%d_%H%M%S") + "_" + uuid.uuid4().hex[:8]
    snapshots = (
        repo_root / "data" / "interim" / "landgrid"
        / f"_controls_previous_{run_id}"
    )
    args = [
        (
            resolve_area(name, repo_root),
            repo_root,
            states,
            snapshots,
            runner,
            relative_tolerance,
        )
        for name in areas
    ]

    def run_one(values: RefreshJob) -> AreaRefresh:
        spec = values[0]
        try:
            return _run_area_controls(*values)
        except Exception as error:  # noqa: BLE001 - record failures and continue
            result = AreaRefresh(spec.name)
            result.errors.append(repr(error))
            return result

    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = list(pool.map(run_one, args))

    report_name = f"{date.today().isoformat()}_controls_refresh_{run_id}.md"
    report = repo_root / "logs" / report_name
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text(_render_report(results, states), encoding="utf-8")

    saved_files = [
        path
        for result in results
        for path in result.snapshot_files
        if int(path.parent.name) in result.controls
    ]
    for saved in saved_files:
        saved.unlink()
    directories = {
        parent
        for saved in saved_files
        for parent in saved.parents
        if parent == snapshots or snapshots in parent.parents
    }
    for directory in sorted(
        directories, key=lambda path: len(path.parts), reverse=True
    ):
        if directory.is_dir():
            directory.rmdir()
    if snapshots.is_dir():
        snapshots.rmdir()
    return results, report


def main(argv: list[str] | None = None) -> int:
    """Refresh controls for all metropolitan areas unless a test subset is given."""
    parser = argparse.ArgumentParser(prog="common.controls_refresh")
    parser.add_argument("--states", type=int, nargs="+", default=[2021, 2023])
    parser.add_argument("--areas", nargs="+")
    parser.add_argument("--workers", type=int)
    parser.add_argument("--repo-root", type=Path, default=Path.cwd())
    args = parser.parse_args(argv)
    repo_root = args.repo_root.resolve()
    resources = load_resources(repo_root / "config" / "resources.yaml")
    workers = args.workers or resources.runner.workers
    areas = args.areas or [f"d{code}" for code in metropolitan_departments()]
    try:
        resources.validate_workers(workers)
        results, report = refresh_controls(
            areas, args.states, repo_root=repo_root, workers=workers
        )
    except ValueError as error:
        print(str(error), file=sys.stderr)
        return 2
    print(_render_report(results, args.states), end="")
    print(f"report: {report}")
    return 1 if any(
        "failed" in status
        for result in results
        for status in (*result.control_status.values(), *result.farm_status.values())
    ) else 0


if __name__ == "__main__":
    raise SystemExit(main())
