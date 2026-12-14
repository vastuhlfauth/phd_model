"""Aggregate O-D pilot run outputs into the section 10 report."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import duckdb
import numpy as np
import pyarrow as pa
from common.config import load_pilot_config
from common.grid import _CELL_ID_BASE
from landgrid.destinations import load_config as load_destinations_config
from landgrid.services.code_list import load_config as load_services_config

from mobgrid.graph.config import load_search_config
from mobgrid.od.compute import (
    _column,
    _load_origins,
    resolve_run_paths,
)
from mobgrid.od.config import OdConfig, load_od_config
from mobgrid.od.store import _parquet_sources

_DENSITY_LABELS = ("sparse", "intermediate", "dense")
_LOCAL_DENSITY_CLASSES = ("dense", "intermediate", "sparse", "very_sparse")


def _latest_json(directory: Path, pattern: str) -> tuple[Path, dict[str, Any]]:
    files = sorted(directory.glob(pattern))
    if not files:
        raise FileNotFoundError(f"no report input matches {pattern} in {directory}")
    path = files[-1]
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"invalid JSON report input: {path}")
    return path, value


def _partition_files(directory: Path, name: str) -> tuple[Path, ...]:
    files = tuple(sorted(directory.glob(f"tile=*/{name}.parquet")))
    if not files:
        raise FileNotFoundError(f"no {name} partitions found in {directory}")
    return files


def _resident_tertiles(origins: pa.Table) -> pa.Table:
    """Label equal-sized resident-ranked thirds, as used for G9d samples."""
    cells = _column(origins, "cell_id", np.int64)
    population = _column(origins, "population", np.float64)
    ranked = np.lexsort((cells, population))
    labels = np.empty(len(cells), dtype=object)
    for label, positions in zip(
        _DENSITY_LABELS, np.array_split(ranked, 3), strict=True
    ):
        labels[positions] = label
    return pa.table(
        {
            "cell_id": pa.array(cells, type=pa.int64()),
            "population": pa.array(population, type=pa.float64()),
            "density_tertile": pa.array(labels, type=pa.string()),
        }
    )


def _accessibility(
    connection: duckdb.DuckDBPyConnection,
    curve_files: tuple[Path, ...],
    thresholds_min: tuple[int, ...],
    time_bin_s: float,
) -> list[dict[str, object]]:
    source = _parquet_sources(curve_files)
    result: list[dict[str, object]] = []
    for threshold in thresholds_min:
        threshold_s = threshold * 60
        bin_limit = threshold_s / time_bin_s
        if not bin_limit.is_integer():
            raise ValueError(
                "accessibility thresholds must align with configured time bins"
            )
        bin_limit = int(bin_limit)
        rows = connection.execute(
            f"""
            WITH jobs AS (
                SELECT origin_cell, sum(count)::DOUBLE AS count
                FROM read_parquet({source})
                WHERE metric = 'time' AND type = 'jobs' AND bin < ?
                GROUP BY origin_cell
            )
            SELECT o.density_tertile, coalesce(j.count, 0)
            FROM _od_report_origins o
            LEFT JOIN jobs j ON o.cell_id = j.origin_cell
            ORDER BY o.density_tertile, o.cell_id
            """,
            [bin_limit],
        ).fetchall()
        by_tertile: dict[str, list[float]] = {
            label: [] for label in _DENSITY_LABELS
        }
        for label, count in rows:
            by_tertile[str(label)].append(float(count))
        for label in _DENSITY_LABELS:
            values = np.asarray(by_tertile[label], dtype=np.float64)
            if not len(values):
                raise ValueError(f"empty residents tertile: {label}")
            p10, median, p90 = np.percentile(values, [10, 50, 90])
            result.append(
                {
                    "minutes": threshold,
                    "density_tertile": label,
                    "origins": len(values),
                    "p10": float(p10),
                    "median": float(median),
                    "p90": float(p90),
                }
            )
    return result


def _nearest_statistics(
    connection: duckdb.DuckDBPyConnection,
    nearest_files: tuple[Path, ...],
    types: tuple[str, ...],
) -> list[dict[str, object]]:
    source = _parquet_sources(nearest_files)
    actual = {
        str(kind): (int(count), float(median_s) / 60)
        for kind, count, median_s in connection.execute(f"""
            SELECT type, count(*), median(time_10s * 10)
            FROM read_parquet({source})
            WHERE rank = 1
            GROUP BY type
        """).fetchall()
    }
    return [
        {
            "type": name,
            "reachable_origins": actual.get(name, (0, None))[0],
            "median_minutes": actual.get(name, (0, None))[1],
        }
        for name in types
    ]


def _local_density_shares(
    connection: duckdb.DuckDBPyConnection,
    density_path: Path,
    origins_path: Path,
    boundary_path: Path,
    resolution_m: int,
) -> list[dict[str, object]]:
    """Summarize local classes by Gironde cell count and resident population."""
    for path in (density_path, origins_path, boundary_path):
        if not path.is_file():
            raise FileNotFoundError(f"density report input is missing: {path}")
    connection.execute("LOAD spatial")
    rows = connection.execute(
        f"""
        WITH boundary AS (
            SELECT ST_Union_Agg(ST_GeomFromWKB(geometry_wkb)) AS geom
            FROM read_parquet(?)
        ), by_class AS (
            SELECT d.density_class, count(*)::BIGINT AS cells,
                   sum(coalesce(o.individuals, 0))::DOUBLE AS residents
            FROM read_parquet(?) d
            LEFT JOIN read_parquet(?) o USING (cell_id)
            CROSS JOIN boundary b
            WHERE ST_Covers(
                b.geom,
                ST_Point(
                    ((d.cell_id % {_CELL_ID_BASE}) + 0.5) * {resolution_m},
                    ((d.cell_id // {_CELL_ID_BASE}) + 0.5) * {resolution_m}
                )
            )
            GROUP BY d.density_class
        )
        SELECT density_class, cells, residents FROM by_class
        """,
        [str(boundary_path), str(density_path), str(origins_path)],
    ).fetchall()
    if not rows:
        raise ValueError("no local-density cells fall inside the Gironde boundary")
    by_class = {
        str(kind): (int(cells), float(residents)) for kind, cells, residents in rows
    }
    unexpected = set(by_class) - set(_LOCAL_DENSITY_CLASSES)
    if unexpected:
        raise ValueError(f"unknown local density classes: {sorted(unexpected)}")
    total_cells = sum(cells for cells, _ in by_class.values())
    total_residents = sum(residents for _, residents in by_class.values())
    if total_cells <= 0 or total_residents <= 0:
        raise ValueError("Gironde density report has no cells or residents")
    return [
        {
            "density_class": kind,
            "cells": by_class.get(kind, (0, 0.0))[0],
            "cell_share": by_class.get(kind, (0, 0.0))[0] / total_cells,
            "residents": by_class.get(kind, (0, 0.0))[1],
            "resident_share": by_class.get(kind, (0, 0.0))[1] / total_residents,
        }
        for kind in _LOCAL_DENSITY_CLASSES
    ]


def _validate_validation_input(
    validation: dict[str, Any], modes_periods: set[tuple[str, str]]
) -> None:
    results = validation.get("results")
    if not isinstance(results, list):
        raise ValueError("validation summary lacks a results table")
    recorded = {
        (str(row.get("mode")), str(row.get("period"))): str(row.get("status"))
        for row in results
        if isinstance(row, dict)
    }
    if recorded != {key: "passed" for key in modes_periods}:
        raise ValueError("latest O-D validation does not cover every run period")


def _format_minutes(value: float) -> str:
    return f"{value:.2f}"


def _format_nearest_row(row: dict[str, object]) -> str:
    median = row["median_minutes"]
    median_text = "n/a" if median is None else _format_minutes(float(median))
    return (
        f"| {row['mode']} | {row['period']} | {row['type']} | "
        f"{row['reachable_origins']:,} | {median_text} |"
    )


def generate_report(
    state: int,
    area: str,
    *,
    root: Path = Path("."),
) -> Path:
    """Write aggregate timings, sizes and accessibility for completed pilot runs."""
    root = root.resolve()
    od_config: OdConfig = load_od_config(root / "config" / "od.yaml")
    search_config = load_search_config(root / "config" / "search.yaml")
    pilot = load_pilot_config(root / "config" / "pilot.yaml")
    destinations = load_destinations_config(root / "config" / "destinations.yaml")
    services = load_services_config(root / "config" / "services.yaml")
    if state not in od_config.od_states or state not in pilot.years:
        raise ValueError(f"unsupported O-D state: {state}")
    if destinations.scenario != od_config.od_scenario:
        raise ValueError("O-D scenario differs from the configured pilot scenario")
    if tuple(destinations.service_groups) != tuple(services.groups):
        raise ValueError("service and destination bit orders disagree")

    log_directory = root / od_config.log_directory
    validation_path, validation = _latest_json(
        log_directory, f"*_od_{state}_{area}_validation.json"
    )
    if validation.get("state") != state or validation.get("area") != area:
        raise ValueError("validation summary has mismatched scope")
    if (
        validation.get("seed") != od_config.od_validation_seed
        or validation.get("sample_size") != od_config.od_validation_sample_size
    ):
        raise ValueError("validation summary uses a different sample configuration")
    run_summaries: dict[str, dict[str, Any]] = {}
    periods_by_mode: dict[str, tuple[str, ...]] = {}
    for mode in ("car", "bike"):
        summary_path, summary = _latest_json(
            log_directory, f"*_od_{state}_{area}_{mode}_summary.json"
        )
        if validation_path.stat().st_mtime_ns < summary_path.stat().st_mtime_ns:
            raise ValueError(
                f"validate after the latest {mode} run before generating the report"
            )
        if summary.get("state") != state or summary.get("area") != area:
            raise ValueError(f"run summary has mismatched scope for {mode}")
        if summary.get("mode") != mode:
            raise ValueError(f"run summary has mismatched mode for {mode}")
        periods = summary.get("periods")
        if not isinstance(periods, dict) or not periods:
            raise ValueError(f"run summary has no periods for {mode}")
        run_summaries[mode] = summary
        periods_by_mode[mode] = tuple(str(period) for period in periods)
    expected_periods = {
        ("car", period) for period in od_config.od_car_periods
    } | {("bike", "free_flow")}
    actual_periods = {
        (mode, period)
        for mode, periods in periods_by_mode.items()
        for period in periods
    }
    if actual_periods != expected_periods:
        raise ValueError("run summaries do not cover the configured periods")
    _validate_validation_input(validation, expected_periods)

    national_cells = od_config.od_national_cell_estimate
    output_base = (
        root
        / od_config.results_directory
        / f"state={state}"
        / f"area={area}"
        / f"scenario={od_config.od_scenario}"
    )
    density_path = Path(od_config.cell_density_output_pattern.format(state=state))
    if not density_path.is_absolute():
        density_path = root / density_path
    car_paths = resolve_run_paths(
        root, state, area, "car", od_config.od_resolution_m
    )
    with duckdb.connect() as connection:
        density_rows = _local_density_shares(
            connection,
            density_path,
            car_paths.origins,
            car_paths.boundary,
            od_config.od_resolution_m,
        )
    time_rows: list[dict[str, object]] = []
    output_rows: list[dict[str, object]] = []
    access_rows: list[dict[str, object]] = []
    nearest_rows: list[dict[str, object]] = []
    service_and_nature_types = (
        *destinations.service_groups,
        *destinations.nature_classes,
    )

    for mode in ("car", "bike"):
        paths = resolve_run_paths(
            root, state, area, mode, od_config.od_resolution_m
        )
        with duckdb.connect() as connection:
            origins = _load_origins(
                connection, paths, mode, od_config.od_resolution_m
            )
            connection.register("_od_report_origins", _resident_tertiles(origins))
            for period in periods_by_mode[mode]:
                stats = run_summaries[mode]["periods"][period]
                searches = int(stats["searches"])
                origin_count = int(stats["origins"])
                if searches <= 0 or origin_count <= 0:
                    raise ValueError(f"invalid run counts for {mode}/{period}")
                elapsed = float(stats["elapsed_s"])
                time_rows.append(
                    {
                        "mode": mode,
                        "period": period,
                        "ms_per_origin": elapsed * 1000 / searches,
                        "total_seconds": elapsed,
                        "cutoff_share": int(stats["cutoff_hits"]) / searches,
                        "national_hours": (
                            elapsed / searches * national_cells / 3600
                        ),
                        "energy_unit_kj": float(stats["energy_unit_kj"]),
                        "overflow_rows": int(stats["overflow_rows_at_100j"]),
                    }
                )
                period_directory = (
                    output_base / f"mode={mode}" / f"period={period}"
                )
                curves = _partition_files(period_directory, "curves")
                nearest = _partition_files(period_directory, "nearest")
                access_rows.extend(
                    {
                        "mode": mode,
                        "period": period,
                        **item,
                    }
                    for item in _accessibility(
                        connection,
                        curves,
                        tuple(od_config.od_accessibility_minutes),
                        search_config.time_bin_s,
                    )
                )
                nearest_rows.extend(
                    {
                        "mode": mode,
                        "period": period,
                        **item,
                    }
                    for item in _nearest_statistics(
                        connection, nearest, service_and_nature_types
                    )
                )
                for product, info in stats["outputs"].items():
                    pilot_bytes = int(info["bytes"])
                    output_rows.append(
                        {
                            "mode": mode,
                            "period": period,
                            "product": product.removesuffix(".parquet"),
                            "rows": int(info["rows"]),
                            "pilot_mb": pilot_bytes / 1_000_000,
                            "national_mb": (
                                pilot_bytes / origin_count * national_cells / 1_000_000
                            ),
                            "overflow_rows": int(stats["overflow_rows_at_100j"]),
                            "maximum_bins": stats["maximum_bins"],
                        }
                    )

    lines = [
        f"# Step 10 O-D pilot: {state} / {area}",
        "",
        f"- Scenario / resolution: {od_config.od_scenario} / "
        f"{od_config.od_resolution_m} m",
        f"- National estimate: {national_cells:,} 1 km cells, scaled linearly "
        "from pilot rates.",
        "- Jobs within a time threshold sum complete 1-minute bins below that "
        "threshold; origins with no jobs in those bins count as zero.",
        "",
        "## Local 4 km activity-density classes",
        "",
        "| Class | Gironde cells | Share of cells | Residents | Share of residents |",
        "|---|---:|---:|---:|---:|",
    ]
    lines.extend(
        f"| {row['density_class']} | {row['cells']:,} | "
        f"{100 * row['cell_share']:.1f}% | {row['residents']:,.0f} | "
        f"{100 * row['resident_share']:.1f}% |"
        for row in density_rows
    )
    lines.extend(
        [
            "",
            "## Run time and energy storage",
            "",
            "| Mode | Period | ms/origin | Pilot search time (s) | Cutoff-hit share | "
            "National estimate (h) | Energy unit (kJ) | Rows overflowing 0.1 kJ |",
            "|---|---|---:|---:|---:|---:|---:|---:|",
        ]
    )
    lines.extend(
        f"| {row['mode']} | {row['period']} | {row['ms_per_origin']:.3f} | "
        f"{row['total_seconds']:.1f} | {100 * row['cutoff_share']:.1f}% | "
        f"{row['national_hours']:.1f} | {row['energy_unit_kj']:g} | "
        f"{row['overflow_rows']:,} |"
        for row in time_rows
    )
    lines.extend(
        [
            "",
            "## Output sizes and national estimates",
            "",
            "| Mode | Period | Product | Pilot rows | Pilot MB | "
            "Estimated national MB | Maximum curve-bin indices |",
            "|---|---|---|---:|---:|---:|---|",
        ]
    )
    lines.extend(
        f"| {row['mode']} | {row['period']} | {row['product']} | {row['rows']:,} | "
        f"{row['pilot_mb']:.3f} | {row['national_mb']:.1f} | "
        f"{row['maximum_bins']} |"
        for row in output_rows
    )
    lines.extend(
        [
            "",
            "## Jobs accessibility by residents tertile",
            "",
            "| Mode | Period | Minutes | Residents tertile | Origins | P10 jobs | "
            "Median jobs | P90 jobs |",
            "|---|---|---:|---|---:|---:|---:|---:|",
        ]
    )
    lines.extend(
        f"| {row['mode']} | {row['period']} | {row['minutes']} | "
        f"{row['density_tertile']} | {row['origins']:,} | {row['p10']:.1f} | "
        f"{row['median']:.1f} | {row['p90']:.1f} |"
        for row in access_rows
    )
    lines.extend(
        [
            "",
            "## Median time to nearest service or nature class",
            "",
            "| Mode | Period | Type | Reachable origins | Median minutes |",
            "|---|---|---|---:|---:|",
        ]
    )
    lines.extend(_format_nearest_row(row) for row in nearest_rows)
    lines.extend(
        [
            "",
            "## Product validation",
            "",
            f"- Fixed seed: {validation['seed']}; origins per mode/period: "
            f"{validation['sample_size']}.",
            "",
            "| Mode | Period | Origins | O-D rows | Curve rows | "
            "Nearest rows | Status |",
            "|---|---|---:|---:|---:|---:|---|",
        ]
    )
    lines.extend(
        f"| {item['mode']} | {item['period']} | {item['origins']} | "
        f"{item['od_rows']} | {item['curve_rows']} | {item['nearest_rows']} | "
        f"{item['status']} |"
        for item in validation["results"]
    )
    report_path = (
        od_config.report_path
        if od_config.report_path.is_absolute()
        else root / od_config.report_path
    )
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return report_path
