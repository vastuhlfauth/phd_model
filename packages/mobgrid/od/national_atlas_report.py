"""Summarize national atlas outputs by département (section 10)."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Literal, Sequence

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq
from common.areas import area_root, resolve_area
from common.config import PilotConfig, load_pilot_config
from common.fileio import replace_with_retry

from mobgrid.od.config import load_od_config
from mobgrid.osm.config import NetworkConfig, load_network_config


def _rooted(root: Path, configured: str | Path) -> Path:
    path = Path(configured)
    return path if path.is_absolute() else root / path


def _sql_path(path: Path) -> str:
    return path.resolve().as_posix().replace("'", "''")


def _format(value: float | None, *, count: bool) -> str:
    if value is None:
        return "—"
    if count and 0 < value < 50:
        return "<50"
    return f"{value:,.1f}"


def _summarize_product(
    connection: duckdb.DuckDBPyConnection,
    atlas_path: Path,
    origins_path: Path,
    population_column: str,
) -> tuple[
    int,
    dict[str, int],
    dict[str, list[tuple[str, float | None, float | None, float | None]]],
]:
    """Return origins, null-nearest counts and department metric quantiles."""
    atlas_literal = _sql_path(atlas_path)
    origins_literal = _sql_path(origins_path)
    schema = pq.ParquetFile(atlas_path).schema_arrow
    fields = [
        field.name for field in schema
        if field.name != "origin_cell"
        and (pa.types.is_integer(field.type) or pa.types.is_floating(field.type))
    ]
    if not fields:
        raise ValueError(f"atlas has no numeric metrics: {atlas_path}")
    connection.execute(f"""
        CREATE OR REPLACE TEMP VIEW _atlas_report_joined AS
        SELECT a.*, o.department
        FROM read_parquet('{atlas_literal}') a
        JOIN read_parquet('{origins_literal}') o
          ON o.cell_id = a.origin_cell
    """)
    invalid = connection.execute(f"""
        SELECT
            (SELECT count(*) FROM (
                SELECT origin_cell FROM read_parquet('{atlas_literal}')
                GROUP BY origin_cell HAVING count(*) > 1
            )),
            (SELECT count(*) FROM read_parquet('{atlas_literal}') a
             LEFT JOIN read_parquet('{origins_literal}') o
               ON o.cell_id = a.origin_cell
             WHERE o.cell_id IS NULL OR o.department IS NULL),
            (SELECT count(*) FROM read_parquet('{origins_literal}') o
             LEFT JOIN read_parquet('{atlas_literal}') a
               ON a.origin_cell = o.cell_id
             WHERE o."{population_column}" > 0 AND a.origin_cell IS NULL)
    """).fetchone()
    if any(invalid):
        raise ValueError(
            f"atlas/origin coverage invalid for {atlas_path}: "
            f"duplicates={invalid[0]}, unmapped={invalid[1]}, "
            f"missing_inhabited={invalid[2]}"
        )
    origin_count = connection.execute(
        "SELECT count(*) FROM _atlas_report_joined"
    ).fetchone()[0]
    null_counts = {}
    for name in fields:
        if name.endswith("_nearest_time_10s"):
            quoted = '"' + name.replace('"', '""') + '"'
            null_counts[name] = int(connection.execute(
                f"SELECT count(*) FROM _atlas_report_joined "
                f"WHERE {quoted} IS NULL"
            ).fetchone()[0])
    selects = " UNION ALL ".join(
        f"SELECT department, '{name.replace(chr(39), chr(39) * 2)}' AS metric, "
        f'"{name.replace(chr(34), chr(34) * 2)}"::DOUBLE AS value '
        "FROM _atlas_report_joined"
        for name in fields
    )
    rows = connection.execute(f"""
        SELECT department, metric,
               quantile_cont(value, [0.1, 0.5, 0.9]) AS quantiles
        FROM ({selects})
        GROUP BY department, metric
        ORDER BY department, metric
    """).fetchall()
    by_metric: dict[
        str, list[tuple[str, float | None, float | None, float | None]]
    ] = {}
    for department, metric, quantiles in rows:
        by_metric.setdefault(metric, []).append(
            (
                str(department),
                *(
                    None if value is None else float(value)
                    for value in (quantiles or (None, None, None))
                ),
            )
        )
    return int(origin_count), null_counts, by_metric


def _partial_origins(
    root: Path,
    input_root: Path,
    state: int,
    mode: Literal["walk", "bike", "car", "car_nature"],
    departments: Sequence[str],
    pilot: PilotConfig,
    network: NetworkConfig,
) -> Path:
    resolution = 200 if mode == "walk" else 1000
    points_pattern = (
        network.gridgraph.points_200m_pattern
        if resolution == 200 else network.gridgraph.points_1000m_pattern
    )
    point_paths = [
        (
            area_root(resolve_area(f"d{code}", input_root), input_root)
            / pilot.paths["base"] / "network" / str(state) / "national"
            / points_pattern
        )
        for code in departments
    ]
    missing = [path for path in point_paths if not path.is_file()]
    if missing:
        raise FileNotFoundError(f"partial report point input missing: {missing[0]}")
    source_origins = (
        input_root / pilot.paths["base"] / "national" / str(state)
        / ("origins_200m.parquet" if resolution == 200 else "origins_1km.parquet")
    )
    if not source_origins.is_file():
        raise FileNotFoundError(
            f"partial report origin input missing: {source_origins}"
        )
    selected = "\nUNION ALL\n".join(
        f"SELECT '{code}' AS department, cell_id "
        f"FROM read_parquet('{_sql_path(path)}') "
        "WHERE core AND residents"
        + (
            " AND role = 'destination'"
            if mode in ("car", "car_nature") else ""
        )
        for code, path in zip(departments, point_paths, strict=True)
    )
    output = (
        root / pilot.paths["interim"] / "national_rehearsal" / str(state)
        / f"report_origins_{resolution}m.parquet"
    )
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(f".{output.name}.tmp")
    population = "ind" if resolution == 200 else "individuals"
    try:
        with duckdb.connect() as connection:
            duplicates = connection.execute(
                f"SELECT count(*) FROM (SELECT cell_id FROM ({selected}) "
                "GROUP BY cell_id HAVING count(*) > 1)"
            ).fetchone()[0]
            if duplicates:
                raise ValueError(
                    "partial report point inputs contain "
                    f"{duplicates} duplicate cells"
                )
            connection.execute(f"""
                COPY (
                    SELECT o.cell_id, s.department, o."{population}"
                    FROM ({selected}) s
                    JOIN read_parquet('{_sql_path(source_origins)}') o USING (cell_id)
                    ORDER BY o.cell_id
                ) TO '{_sql_path(temporary)}'
                (FORMAT PARQUET, COMPRESSION ZSTD)
            """)
        replace_with_retry(temporary, output)
    finally:
        temporary.unlink(missing_ok=True)
    return output


def generate_report(
    states: Sequence[int] = (2021, 2023),
    scenarios: Sequence[str] = ("baseline",),
    *,
    root: Path = Path("."),
    input_root: Path | None = None,
    partial_departments: Sequence[str] | None = None,
) -> Path:
    """Write all requested per-département atlas quantiles and null counts."""
    root = root.resolve()
    input_root = (input_root or root).resolve()
    pilot = load_pilot_config(input_root / "config" / "pilot.yaml")
    od = load_od_config(input_root / "config" / "od.yaml")
    if not states or len(set(states)) != len(states):
        raise ValueError("atlas report states must be nonempty and unique")
    if not scenarios or len(set(scenarios)) != len(scenarios):
        raise ValueError("atlas report scenarios must be nonempty and unique")
    if any(state not in pilot.years for state in states):
        raise ValueError("atlas report contains an unsupported state")
    if any(scenario not in ("baseline", "cap45") for scenario in scenarios):
        raise ValueError("atlas report scenario must be baseline or cap45")
    network = load_network_config(input_root / "config" / "network.yaml")
    if partial_departments is not None and (
        not partial_departments
        or len(partial_departments) != len(set(partial_departments))
    ):
        raise ValueError("partial report departments must be nonempty and unique")
    lines = ["# National accessibility atlas checks", ""]
    if partial_departments is not None:
        lines.extend([
            "- Scope: partial rehearsal ("
            + ", ".join(f"d{code}" for code in partial_departments)
            + ").",
            "",
        ])
    for state in states:
        national = input_root / pilot.paths["base"] / "national" / str(state)
        for scenario in scenarios:
            modes = (
                ("walk", "bike", "car", "car_nature")
                if scenario == "baseline"
                else ("car",)
            )
            for mode in modes:
                resolution = 200 if mode == "walk" else 1000
                origin_path = national / (
                    "origins_200m.parquet" if resolution == 200
                    else "origins_1km.parquet"
                )
                if partial_departments is not None:
                    origin_path = _partial_origins(
                        root, input_root, state, mode, partial_departments,
                        pilot, network,
                    )
                atlas_path = (
                    root / od.atlas_results_directory
                    / f"state={state}" / f"scenario={scenario}"
                    / f"mode={mode}" / "atlas.parquet"
                )
                for path in (origin_path, atlas_path):
                    if not path.is_file():
                        raise FileNotFoundError(
                            f"atlas report input missing: {path}"
                        )
                with duckdb.connect() as connection:
                    origins, nulls, metrics = _summarize_product(
                        connection,
                        atlas_path,
                        origin_path,
                        "ind" if resolution == 200 else "individuals",
                    )
                lines.extend([
                    f"## {state} / {scenario} / {mode}",
                    "",
                    f"- Origins: {origins:,}",
                    f"- Input: `{atlas_path}`",
                    "",
                    "### Null nearest times",
                    "",
                    "| Metric | Null origins |",
                    "|---|---:|",
                ])
                for metric, count in sorted(nulls.items()):
                    lines.append(f"| {metric} | {count:,} |")
                if not nulls:
                    lines.append("| None | 0 |")
                lines.extend(["", "### By département", ""])
                for metric, rows in sorted(metrics.items()):
                    count_metric = (
                        metric == "individuals"
                        or "_within_" in metric
                        or "_sites_" in metric
                    )
                    lines.extend([
                        f"#### {metric}",
                        "",
                        "| Département | P10 | Median | P90 |",
                        "|---|---:|---:|---:|",
                    ])
                    for department, p10, median, p90 in rows:
                        lines.append(
                            f"| {department} | "
                            f"{_format(p10, count=count_metric)} "
                            f"| {_format(median, count=count_metric)} "
                            f"| {_format(p90, count=count_metric)} |"
                        )
                    lines.append("")
    output = _rooted(root, od.atlas_national_check_report_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(f".{output.name}.tmp")
    try:
        temporary.write_text("\n".join(lines) + "\n", encoding="utf-8")
        replace_with_retry(temporary, output)
    finally:
        temporary.unlink(missing_ok=True)
    return output


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--states", nargs="+", type=int, default=[2021, 2023])
    parser.add_argument(
        "--scenarios", nargs="+", choices=("baseline", "cap45"),
        default=["baseline"],
    )
    parser.add_argument("--root", type=Path, default=Path.cwd())
    args = parser.parse_args(argv)
    output = generate_report(args.states, args.scenarios, root=args.root)
    print(f"Wrote national atlas report: {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
