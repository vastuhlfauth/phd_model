"""Compare paired atlas opportunity counts by origin (section 10)."""

from __future__ import annotations

import argparse
import math
from dataclasses import dataclass
from pathlib import Path

import duckdb
import pyarrow.parquet as pq
from common.fileio import replace_with_retry

from mobgrid.od.config import load_od_config


@dataclass(frozen=True)
class CountComparison:
    """Totals across origins and relative decrease in reachable opportunities."""

    metric: str
    baseline_total: float
    scenario_total: float
    decrease_percent: float | None
    increased_origins: int


@dataclass(frozen=True)
class GridComparison:
    """Matched changed edges and edges absent from either grid."""

    retained: int
    changed: int
    removed: int
    added: int


def _literal_path(path: Path) -> str:
    return "'" + str(path.resolve()).replace("'", "''") + "'"


def _identifier(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def compare_atlases(
    baseline: Path, scenario: Path, minutes: tuple[int, ...]
) -> list[CountComparison]:
    """Compare equal origin populations and count columns at configured minutes."""
    baseline_schema = pq.ParquetFile(baseline).schema_arrow
    scenario_schema = pq.ParquetFile(scenario).schema_arrow
    if not baseline_schema.equals(scenario_schema, check_metadata=True):
        raise ValueError("atlas schemas differ")
    if "origin_cell" not in baseline_schema.names:
        raise ValueError("atlas is missing origin identifiers")
    metrics = [
        name for name in baseline_schema.names
        if any(
            name.endswith(f"_within_{minute}min")
            or name.endswith(f"_sites_{minute}min")
            for minute in minutes
        )
    ]
    if not metrics or any(
        not any(name.endswith(f"_{minute}min") for name in metrics)
        for minute in minutes
    ):
        raise ValueError("atlas count metrics do not cover the configured thresholds")

    with duckdb.connect() as connection:
        connection.execute(
            "CREATE TEMP VIEW baseline AS SELECT * FROM "
            f"read_parquet({_literal_path(baseline)})"
        )
        connection.execute(
            "CREATE TEMP VIEW scenario AS SELECT * FROM "
            f"read_parquet({_literal_path(scenario)})"
        )
        for name in ("baseline", "scenario"):
            total, nonnull, unique = connection.execute(
                f"SELECT count(*), count(origin_cell), count(DISTINCT origin_cell) "
                f"FROM {name}"
            ).fetchone()
            if not total or total != nonnull or total != unique:
                raise ValueError(f"{name} atlas has invalid or duplicate origins")
        unmatched = connection.execute("""
            SELECT count(*) FROM baseline b FULL JOIN scenario s USING (origin_cell)
            WHERE b.origin_cell IS NULL OR s.origin_cell IS NULL
        """).fetchone()[0]
        if unmatched:
            raise ValueError(f"atlas origin sets differ in {unmatched} cells")
        results = []
        for metric in metrics:
            column = _identifier(metric)
            row = connection.execute(f"""
                SELECT sum(b.{column}::DOUBLE), sum(s.{column}::DOUBLE),
                       count(*) FILTER (WHERE s.{column} > b.{column}),
                       count(*) FILTER (
                           WHERE b.{column} IS NULL OR s.{column} IS NULL
                              OR NOT isfinite(b.{column}::DOUBLE)
                              OR NOT isfinite(s.{column}::DOUBLE)
                              OR b.{column} < 0 OR s.{column} < 0
                       )
                FROM baseline b JOIN scenario s USING (origin_cell)
            """).fetchone()
            base_total, scenario_total, increased, invalid = row
            if invalid:
                raise ValueError(f"invalid counts for {metric}: {invalid} origins")
            decrease = (
                100.0 * (base_total - scenario_total) / base_total
                if base_total else None
            )
            results.append(CountComparison(
                metric, base_total, scenario_total, decrease, increased
            ))
    return results


def compare_grid_edges(baseline: Path, scenario: Path) -> GridComparison:
    """Compare car-grid time fields by directed cell pair (seconds, section 8.4)."""
    baseline_schema = pq.ParquetFile(baseline).schema_arrow
    scenario_schema = pq.ParquetFile(scenario).schema_arrow
    if not baseline_schema.equals(scenario_schema, check_metadata=True):
        raise ValueError("car grid schemas differ")
    names = baseline_schema.names
    time_columns = [name for name in names if name.startswith("time_") and
                    name.endswith("_s")]
    if not time_columns or not {"from_cell", "to_cell"} <= set(names):
        raise ValueError("car grid lacks time columns or directed cell keys")
    with duckdb.connect() as connection:
        for name, path in (("baseline", baseline), ("scenario", scenario)):
            connection.execute(
                f"CREATE TEMP VIEW {name} AS SELECT * FROM "
                f"read_parquet({_literal_path(path)})"
            )
            total, nonnull, unique = connection.execute(f"""
                SELECT count(*), count(*) FILTER (
                    WHERE from_cell IS NOT NULL AND to_cell IS NOT NULL
                ), count(DISTINCT (from_cell, to_cell))
                FROM {name}
            """).fetchone()
            if not total or total != nonnull or total != unique:
                raise ValueError(f"{name} grid has invalid or duplicate edges")
            invalid = " OR ".join(
                f'{_identifier(column)} IS NULL '
                f'OR NOT isfinite({_identifier(column)}::DOUBLE) '
                f'OR {_identifier(column)} < 0'
                for column in time_columns
            )
            if connection.execute(
                f"SELECT count(*) FROM {name} WHERE {invalid}"
            ).fetchone()[0]:
                raise ValueError(f"{name} grid has invalid travel times")
        differences = " OR ".join(
            f'b.{_identifier(column)} IS DISTINCT FROM s.{_identifier(column)}'
            for column in time_columns
        )
        retained, changed, removed, added = connection.execute(f"""
            SELECT count(*) FILTER (WHERE b.from_cell IS NOT NULL
                                      AND s.from_cell IS NOT NULL),
                   count(*) FILTER (WHERE b.from_cell IS NOT NULL
                                      AND s.from_cell IS NOT NULL
                                      AND ({differences})),
                   count(*) FILTER (WHERE s.from_cell IS NULL),
                   count(*) FILTER (WHERE b.from_cell IS NULL)
            FROM baseline b FULL JOIN scenario s USING (from_cell, to_cell)
        """).fetchone()
    return GridComparison(retained, changed, removed, added)


def check_reduced_speeds(
    path: Path, speed_kmh: float, *, periods: tuple[str, ...] = ()
) -> int:
    """Reject invalid edges or times faster than the cap in any stored period."""
    if not math.isfinite(speed_kmh) or speed_kmh <= 0:
        raise ValueError("speed cap must be finite and positive")
    names = pq.ParquetFile(path).schema_arrow.names
    columns = [name for name in names if name.startswith("time_") and
               name.endswith("_s")]
    if "distance_m" not in names or "time_ff_s" not in columns:
        raise ValueError(f"{path}: missing distance or free-flow time")
    missing = {f"time_{name}_s" for name in periods} - set(columns)
    if missing:
        raise ValueError(f"{path}: missing period times: {sorted(missing)}")
    with duckdb.connect() as connection:
        source = f"read_parquet({_literal_path(path)})"
        count, invalid = connection.execute(f"""
            SELECT count(*), count(*) FILTER (
                WHERE distance_m IS NULL OR NOT isfinite(distance_m::DOUBLE)
                   OR distance_m < 0
            ) FROM {source}
        """).fetchone()
        if invalid:
            raise ValueError(f"{path}: {invalid} invalid distances")
        for column in columns:
            quoted = _identifier(column)
            invalid, too_fast = connection.execute(f"""
                SELECT count(*) FILTER (
                           WHERE {quoted} IS NULL OR NOT isfinite({quoted}::DOUBLE)
                              OR {quoted} < 0
                       ),
                       count(*) FILTER (
                           WHERE {quoted}::DOUBLE < distance_m::DOUBLE / ?
                       )
                FROM {source}
            """, [speed_kmh / 3.6]).fetchone()
            if invalid or too_fast:
                raise ValueError(
                    f"{path}: {column}: {invalid} invalid, {too_fast} above speed cap"
                )
    return count


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--scenario", type=Path, required=True)
    parser.add_argument("--baseline-grid", type=Path, required=True)
    parser.add_argument("--scenario-grid", type=Path, required=True)
    parser.add_argument("--od-config", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    minutes = tuple(load_od_config(args.od_config).atlas_accessibility_minutes)
    results = compare_atlases(args.baseline, args.scenario, minutes)
    grid = compare_grid_edges(args.baseline_grid, args.scenario_grid)
    lines = [
        "# Car atlas scenario comparison", "",
        f"- Baseline: `{args.baseline}`",
        f"- Scenario: `{args.scenario}`",
        f"- Matched origins: {pq.ParquetFile(args.baseline).metadata.num_rows:,}",
        "- Totals sum reachable opportunities across origins; negative decrease "
        "means an increase.", "",
        "| Metric | Baseline total | Scenario total | Decrease | Decrease % "
        "| Origins increased |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for row in results:
        percent = (
            "n/a" if row.decrease_percent is None else f"{row.decrease_percent:.3f}"
        )
        lines.append(
            f"| {row.metric} | {row.baseline_total:.1f} | {row.scenario_total:.1f} "
            f"| {row.baseline_total - row.scenario_total:.1f} | {percent} "
            f"| {row.increased_origins} |"
        )
    share = 100.0 * grid.changed / grid.retained if grid.retained else None
    lines.extend([
        "", "## Car grid", "",
        f"- Retained directed edges: {grid.retained}",
        f"- Retained edges with a changed time: {grid.changed} "
        + ("(n/a)" if share is None else f"({share:.3f}%)"),
        f"- Removed edges: {grid.removed}",
        f"- Added edges: {grid.added}",
    ])
    args.output.parent.mkdir(parents=True, exist_ok=True)
    temporary = args.output.with_suffix(args.output.suffix + ".tmp")
    try:
        temporary.write_text("\n".join(lines) + "\n", encoding="utf-8")
        replace_with_retry(temporary, args.output)
    finally:
        temporary.unlink(missing_ok=True)
    print(f"Comparison written: {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
