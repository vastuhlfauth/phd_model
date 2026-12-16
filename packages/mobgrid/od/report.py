"""Aggregate O-D pilot run outputs into the section 10 report."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import duckdb
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
from common.config import load_pilot_config
from common.grid import _CELL_ID_BASE
from landgrid.destinations import load_config as load_destinations_config
from landgrid.services.code_list import load_config as load_services_config

from mobgrid.energy.rates import (
    activity_rate_kj_per_min,
    load_energy_config,
    sedentary_energy_kj,
)
from mobgrid.graph.config import load_search_config
from mobgrid.od.compute import (
    _column,
    _load_origins,
    _terminal_values,
    resolve_run_paths,
)
from mobgrid.od.config import OdConfig, load_od_config
from mobgrid.od.store import _parquet_sources

_DENSITY_LABELS = ("low", "middle", "high")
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


def _require_current_run(summary_path: Path, density_path: Path, mode: str) -> None:
    if not density_path.is_file():
        raise FileNotFoundError(f"density output is missing: {density_path}")
    if summary_path.stat().st_mtime_ns < density_path.stat().st_mtime_ns:
        raise ValueError(f"rerun {mode} after building the density output")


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


def _accessibility_without_legs(
    connection: duckdb.DuckDBPyConnection,
    od_files: tuple[Path, ...],
    jobs_path: Path,
    thresholds_min: tuple[int, ...],
) -> list[dict[str, object]]:
    """Summarize jobs using stored network-only times."""
    source = _parquet_sources(od_files)
    thresholds_s = tuple(minutes * 60 for minutes in thresholds_min)
    filtered_sums = ", ".join(
        f"sum(j.jobs) FILTER (WHERE od.network_time_10s * 10 < ?) "
        f"AS jobs_{minutes}"
        for minutes in thresholds_min
    )
    selected_sums = ", ".join(
        f"coalesce(a.jobs_{minutes}, 0)" for minutes in thresholds_min
    )
    rows = connection.execute(
        f"""
        WITH by_origin AS (
            SELECT od.origin_cell, {filtered_sums}
            FROM read_parquet({source}) od
            JOIN read_parquet(?) j ON j.cell_id = od.destination_cell
            GROUP BY od.origin_cell
        )
        SELECT o.density_tertile,
               {selected_sums}
        FROM _od_report_origins o
        LEFT JOIN by_origin a ON a.origin_cell = o.cell_id
        ORDER BY o.density_tertile, o.cell_id
        """,
        [*thresholds_s, str(jobs_path)],
    ).fetchall()
    result: list[dict[str, object]] = []
    for index, threshold in enumerate(thresholds_min, start=1):
        by_tertile: dict[str, list[float]] = {
            label: [] for label in _DENSITY_LABELS
        }
        for row in rows:
            by_tertile[str(row[0])].append(float(row[index]))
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


def _terminal_leg_statistics(config: Any) -> list[dict[str, object]]:
    classes = _LOCAL_DENSITY_CLASSES
    ids = np.arange(len(classes), dtype=np.int8)
    car = _terminal_values("car", ids, config)
    bike = _terminal_values("bike", ids, config)
    driving_rate = activity_rate_kj_per_min(
        config.activity_rates["driving_free_flow"],
        config.rate_set,
        config.reference_mass_kg,
    )
    result: list[dict[str, object]] = []
    for class_id, name in enumerate(classes):
        parking_s = (
            config.car.parking_search_min_by_density[name] * 60.0
        )
        parking_energy_kj = sedentary_energy_kj(driving_rate, parking_s)
        car_energy = (
            car.source_energy_kj[class_id] + car.destination_energy_kj[class_id]
        )
        result.append(
            {
                "density_class": name,
                "car_walk_min": config.car.walk_to_car.total_min_by_density[name],
                "car_walk_energy_kj": car_energy - parking_energy_kj,
                "parking_min": parking_s / 60.0,
                "parking_energy_kj": parking_energy_kj,
                "bike_handling_min": (
                    bike.source_time_s[class_id] + bike.destination_time_s[class_id]
                )
                / 60.0,
                "bike_handling_energy_kj": (
                    bike.source_energy_kj[class_id]
                    + bike.destination_energy_kj[class_id]
                ),
            }
        )
    return result


def _car_energy_per_km(
    connection: duckdb.DuckDBPyConnection,
    od_files: tuple[Path, ...],
    energy_unit_kj: float,
) -> tuple[float | None, int]:
    source = _parquet_sources(od_files)
    value, count = connection.execute(
        f"""
        SELECT median(energy_100j * ? / (distance_10m * 0.01)),
               count(*)
        FROM read_parquet({source})
        WHERE distance_10m > 0
        """,
        [energy_unit_kj],
    ).fetchone()
    return (None if value is None else float(value), int(count))


def _intra_cell_statistics(
    connection: duckdb.DuckDBPyConnection,
    od_files: tuple[Path, ...],
    density_path: Path,
) -> list[dict[str, object]]:
    source = _parquet_sources(od_files)
    rows = connection.execute(
        f"""
        SELECT d.density_class, count(*)::BIGINT,
               median(od.time_10s * 10) / 60,
               median(od.distance_10m * 0.01)
        FROM read_parquet({source}) od
        JOIN read_parquet(?) d ON d.cell_id = od.origin_cell
        WHERE od.destination_cell = od.origin_cell
        GROUP BY d.density_class
        """,
        [str(density_path)],
    ).fetchall()
    by_class = {
        str(kind): (int(count), float(minutes), float(distance_km))
        for kind, count, minutes, distance_km in rows
    }
    return [
        {
            "density_class": kind,
            "origins": by_class.get(kind, (0, 0.0, 0.0))[0],
            "median_minutes": (
                None if kind not in by_class else by_class[kind][1]
            ),
            "median_distance_km": (
                None if kind not in by_class else by_class[kind][2]
            ),
        }
        for kind in _LOCAL_DENSITY_CLASSES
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


def _format_optional(value: object, precision: int = 2) -> str:
    return "n/a" if value is None else f"{float(value):.{precision}f}"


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
    energy = load_energy_config(root / "config" / "energy.yaml")
    if state not in od_config.od_states or state not in pilot.years:
        raise ValueError(f"unsupported O-D state: {state}")
    if destinations.scenario != od_config.od_scenario:
        raise ValueError("O-D scenario differs from the configured pilot scenario")
    if tuple(destinations.service_groups) != tuple(services.groups):
        raise ValueError("service and destination bit orders disagree")

    log_directory = root / od_config.log_directory
    density_path = Path(od_config.cell_density_output_pattern.format(state=state))
    if not density_path.is_absolute():
        density_path = root / density_path
    validation_path, validation = _latest_json(
        log_directory, f"*_od_{state}_{area}_validation.json"
    )
    if validation.get("state") != state or validation.get("area") != area:
        raise ValueError("validation summary has mismatched scope")
    if isinstance(validation.get("results"), list):
        validation = {
            **validation,
            "results": [
                row
                for row in validation["results"]
                if isinstance(row, dict) and row.get("mode") in ("car", "bike")
            ],
        }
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
        _require_current_run(summary_path, density_path, mode)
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
    car_energy_rows: list[dict[str, object]] = []
    intra_rows: list[dict[str, object]] = []
    leg_rows = _terminal_leg_statistics(energy)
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
                od_files = _partition_files(period_directory, "od")
                curves = _partition_files(period_directory, "curves")
                nearest = _partition_files(period_directory, "nearest")
                access_rows.extend(
                    {
                        "mode": mode,
                        "period": period,
                        "terminal_legs": "with",
                        **item,
                    }
                    for item in _accessibility(
                        connection,
                        curves,
                        tuple(od_config.od_accessibility_minutes),
                        search_config.time_bin_s,
                    )
                )
                access_rows.extend(
                    {
                        "mode": mode,
                        "period": period,
                        "terminal_legs": "without",
                        **item,
                    }
                    for item in _accessibility_without_legs(
                        connection,
                        od_files,
                        paths.jobs,
                        tuple(od_config.od_accessibility_minutes),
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
                intra_rows.extend(
                    {
                        "mode": mode,
                        "period": period,
                        **item,
                    }
                    for item in _intra_cell_statistics(
                        connection, od_files, density_path
                    )
                )
                if mode == "car":
                    median_kj_per_km, pairs = _car_energy_per_km(
                        connection,
                        od_files,
                        float(stats["energy_unit_kj"]),
                    )
                    car_energy_rows.append(
                        {
                            "period": period,
                            "median_kj_per_km": median_kj_per_km,
                            "pairs": pairs,
                        }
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
        "Classes use residents plus jobs within 4 km at the cell representative "
        "point. Thresholds are activities per km² and remain TODO(confirm).",
        "",
        "| Class | Threshold | Gironde cells | Share of cells | Residents | "
        "Share of residents |",
        "|---|---|---:|---:|---:|---:|",
    ]
    density_thresholds = energy.density_class_thresholds
    thresholds = {
        "dense": f">= {density_thresholds.dense_min_activity_per_km2:g}",
        "intermediate": (
            f"{density_thresholds.intermediate_min_activity_per_km2:g} to <"
            f"{density_thresholds.dense_min_activity_per_km2:g}"
        ),
        "sparse": (
            f"{density_thresholds.sparse_min_activity_per_km2:g} to <"
            f"{density_thresholds.intermediate_min_activity_per_km2:g}"
        ),
        "very_sparse": f"< {density_thresholds.sparse_min_activity_per_km2:g}",
    }
    lines.extend(
        f"| {row['density_class']} | {thresholds[str(row['density_class'])]} | "
        f"{row['cells']:,} | "
        f"{100 * row['cell_share']:.1f}% | {row['residents']:,.0f} | "
        f"{100 * row['resident_share']:.1f}% |"
        for row in density_rows
    )
    lines.extend(
        [
            "",
            "## Terminal-leg times and energies by local class",
            "",
            "Car walking time and energy are totals for both walking ends; "
            "parking is destination-side. Bike handling covers both ends.",
            "The car walking split and class-to-Shoup parking mapping remain "
            "TODO(confirm).",
            "",
            "| Class | Car walking (min) | Car walking energy (kJ) | "
            "Parking (min) | Parking energy (kJ) | Bike handling (min) | "
            "Bike handling energy (kJ) |",
            "|---|---:|---:|---:|---:|---:|---:|",
        ]
    )
    lines.extend(
        f"| {row['density_class']} | {row['car_walk_min']:.2f} | "
        f"{row['car_walk_energy_kj']:.2f} | {row['parking_min']:.2f} | "
        f"{row['parking_energy_kj']:.2f} | {row['bike_handling_min']:.2f} | "
        f"{row['bike_handling_energy_kj']:.2f} |"
        for row in leg_rows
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
            "## Jobs within 15, 30 and 45 minutes by residents tertile",
            "",
            "| Mode | Period | Terminal legs | Minutes | Residents tertile | "
            "Origins | P10 jobs | "
            "Median jobs | P90 jobs |",
            "|---|---|---:|---|---:|---:|---:|---:|---:|",
        ]
    )
    lines.extend(
        f"| {row['mode']} | {row['period']} | {row['terminal_legs']} | "
        f"{row['minutes']} | "
        f"{row['density_tertile']} | {row['origins']:,} | {row['p10']:.1f} | "
        f"{row['median']:.1f} | {row['p90']:.1f} |"
        for row in access_rows
    )
    lines.extend(
        [
            "",
            "## Median time to nearest service or nature class (with legs)",
            "",
            "| Mode | Period | Type | Reachable origins | Median minutes |",
            "|---|---|---|---:|---:|",
        ]
    )
    lines.extend(_format_nearest_row(row) for row in nearest_rows)
    lines.extend(
        [
            "",
            "## Car energy per network kilometre by period",
            "",
            "Median stored total trip energy divided by network distance; terminal "
            "walking and parking energy are included.",
            "",
            "| Period | Median kJ/km | O-D rows |",
            "|---|---:|---:|",
        ]
    )
    lines.extend(
        f"| {row['period']} | {_format_optional(row['median_kj_per_km'])} | "
        f"{row['pairs']:,} |"
        for row in car_energy_rows
    )
    lines.extend(
        [
            "",
            "## Intra-cell trips",
            "",
            "Median door-to-door self-trip time and distance from stored self rows.",
            "",
            "| Mode | Period | Local class | Origins | Median minutes | "
            "Median distance (km) |",
            "|---|---|---|---:|---:|---:|",
        ]
    )
    lines.extend(
        f"| {row['mode']} | {row['period']} | {row['density_class']} | "
        f"{row['origins']:,} | "
        f"{_format_optional(row['median_minutes'])} | "
        f"{_format_optional(row['median_distance_km'])} |"
        for row in intra_rows
    )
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


def _walk_nearest_shares(
    connection: duckdb.DuckDBPyConnection,
    nearest_files: tuple[Path, ...],
    types: tuple[str, ...],
    thresholds_min: tuple[int, ...],
) -> list[dict[str, object]]:
    """Resident share with the nearest equipment within each threshold, by type.

    Origins come from the registered _od_report_origins table (Gironde residents,
    weighted by population); the median is over origins reaching the type.
    """
    source = _parquet_sources(nearest_files)
    shares = ", ".join(
        f"coalesce(sum(o.population) FILTER (WHERE n.time_10s * 10 <= {m * 60}), 0)"
        f" / sum(o.population)"
        for m in thresholds_min
    )
    rows: list[dict[str, object]] = []
    for kind in types:
        values = connection.execute(
            f"""
            SELECT {shares}, median(n.time_10s * 10) / 60.0
            FROM _od_report_origins o
            LEFT JOIN (
                SELECT origin_cell, time_10s
                FROM read_parquet({source})
                WHERE rank = 1 AND type = ?
            ) n ON n.origin_cell = o.cell_id
            """,
            [kind],
        ).fetchone()
        assert values is not None
        rows.append(
            {
                "type": kind,
                "shares": [float(v) for v in values[:-1]],
                "median_minutes": None if values[-1] is None else float(values[-1]),
            }
        )
    return rows


def _walk_stored_maxima(
    connection: duckdb.DuckDBPyConnection,
    od_files: tuple[Path, ...],
    nearest_files: tuple[Path, ...],
    energy_unit_kj: float,
) -> dict[str, float]:
    od_source = _parquet_sources(od_files)
    nearest_source = _parquet_sources(nearest_files)
    result: dict[str, float] = {}
    for name, source in (("od", od_source), ("nearest", nearest_source)):
        distance, energy, time = connection.execute(
            f"""
            SELECT max(distance_10m), max(energy_100j), max(time_10s)
            FROM read_parquet({source})
            """
        ).fetchone()
        result[f"{name}_distance_10m"] = float(distance)
        result[f"{name}_energy_100j"] = float(energy)
        result[f"{name}_time_10s"] = float(time)
    result["energy_unit_kj"] = energy_unit_kj
    return result


def generate_walk_report(
    state: int,
    area: str,
    *,
    root: Path = Path("."),
) -> Path:
    """Write the walk pilot report from the stored walk products and run summary."""
    root = root.resolve()
    od_config: OdConfig = load_od_config(root / "config" / "od.yaml")
    search_config = load_search_config(root / "config" / "search.yaml")
    destinations = load_destinations_config(root / "config" / "destinations.yaml")
    if state not in od_config.od_states:
        raise ValueError(f"unsupported O-D state: {state}")
    log_directory = root / od_config.log_directory
    validation_path, validation = _latest_json(
        log_directory, f"*_od_{state}_{area}_validation.json"
    )
    summary_path, summary = _latest_json(
        log_directory, f"*_od_{state}_{area}_walk_summary.json"
    )
    if validation_path.stat().st_mtime_ns < summary_path.stat().st_mtime_ns:
        raise ValueError("validate after the latest walk run before reporting")
    if summary.get("state") != state or summary.get("area") != area:
        raise ValueError("walk run summary has mismatched scope")
    walk_validation = [
        row
        for row in validation.get("results", [])
        if isinstance(row, dict) and row.get("mode") == "walk"
    ]
    if [str(row.get("period")) for row in walk_validation] != ["free_flow"] or any(
        row.get("status") != "passed" for row in walk_validation
    ):
        raise ValueError("latest O-D validation does not pass for walk")
    stats = summary["periods"]["free_flow"]
    walk_info = summary["walk"]
    searches = int(stats["searches"])
    origin_count = int(stats["origins"])
    resolution = od_config.walk_resolution_m
    paths = resolve_run_paths(root, state, area, "walk", resolution)
    directory = (
        root
        / od_config.results_directory
        / f"state={state}"
        / f"area={area}"
        / f"scenario={od_config.od_scenario}"
        / "mode=walk"
        / "period=free_flow"
    )
    od_files = _partition_files(directory, "od")
    curves = _partition_files(directory, "curves")
    nearest = _partition_files(directory, "nearest")
    types = (*destinations.service_groups, *destinations.nature_classes)
    thresholds = (5, 10, 15)
    with duckdb.connect() as connection:
        origins = _load_origins(connection, paths, "walk", resolution)
        connection.register("_od_report_origins", _resident_tertiles(origins))
        access = _accessibility(
            connection,
            curves,
            tuple(od_config.od_accessibility_minutes),
            search_config.time_bin_s,
        )
        shares = _walk_nearest_shares(connection, nearest, types, thresholds)
        maxima = _walk_stored_maxima(
            connection, od_files, nearest, float(stats["energy_unit_kj"])
        )
    detours = pq.read_table(Path(walk_info["detour_path"])).to_pydict()
    ratios = np.asarray(detours["detour_ratio"], dtype=np.float64)
    fallback = np.asarray(detours["fallback"], dtype=bool)
    fallback_cells = np.asarray(detours["origin_cell"], dtype=np.int64)[fallback]
    measured = ratios[~fallback]
    quantiles = np.percentile(measured, [0, 10, 25, 50, 75, 90, 100])
    mean_distance = od_config.walk_intra_cell_mean_distance_m
    unit_kj = maxima["energy_unit_kj"]
    energy_limit_kj = 65535 * unit_kj
    national = od_config.walk_national_origin_estimate
    elapsed = float(stats["elapsed_s"])
    lines = [
        f"# Step 10 walk pilot: {state} / {area}",
        "",
        f"- Scenario / resolution: {od_config.od_scenario} / {resolution} m, "
        f"free_flow, cutoff {od_config.cutoff_s_by_mode['walk']:g} s.",
        f"- Reference body mass: {walk_info['reference_mass_kg']:g} kg; "
        "door-to-door equals the network (no terminal legs).",
        f"- Origins (Gironde residents' 200 m cells): {origin_count:,}; resident "
        f"points flagged incl. halo: {int(walk_info['resident_points_flagged']):,}; "
        f"cells sharing a foot node: {int(walk_info['shared_node_cells']):,}.",
        f"- National estimate: {national:,} 200 m origins, scaled linearly.",
        "",
        "## Run time",
        "",
        "| ms/origin | Search time (s) | Cutoff-hit share | National estimate (h) |",
        "|---:|---:|---:|---:|",
        f"| {elapsed * 1000 / searches:.3f} | {elapsed:.1f} | "
        f"{100 * int(stats['cutoff_hits']) / searches:.1f}% | "
        f"{elapsed / searches * national / 3600:.1f} |",
        "",
        "## Output sizes and national estimates",
        "",
        "| Product | Pilot rows | Pilot MB | Estimated national MB | "
        "Maximum curve-bin indices |",
        "|---|---:|---:|---:|---|",
    ]
    lines.extend(
        f"| {name.removesuffix('.parquet')} | {int(info['rows']):,} | "
        f"{int(info['bytes']) / 1e6:.3f} | "
        f"{int(info['bytes']) / origin_count * national / 1e6:.1f} | "
        f"{stats['maximum_bins']} |"
        for name, info in stats["outputs"].items()
    )
    lines.extend(
        [
            "",
            "## Overflow check",
            "",
            f"- Rows overflowing {unit_kj:g} kJ in uint16 "
            f"(limit {energy_limit_kj:,.1f} kJ): "
            f"{int(stats['overflow_rows_at_100j']):,}.",
            f"- Maximum stored O-D energy: "
            f"{maxima['od_energy_100j'] * unit_kj:,.1f} kJ; "
            f"nearest: {maxima['nearest_energy_100j'] * unit_kj:,.1f} kJ.",
            f"- Maximum stored O-D distance: {maxima['od_distance_10m'] * 10:,.0f} m "
            f"of {65535 * 10:,} m; nearest: "
            f"{maxima['nearest_distance_10m'] * 10:,.0f} m.",
            f"- Maximum stored O-D time: {maxima['od_time_10s'] * 10:,.0f} s.",
            "",
            "## Jobs within 15, 30 and 45 minutes on foot by residents tertile",
            "",
            "| Minutes | Residents tertile | Origins | P10 jobs | Median jobs | "
            "P90 jobs |",
            "|---:|---|---:|---:|---:|---:|",
        ]
    )
    lines.extend(
        f"| {row['minutes']} | {row['density_tertile']} | {row['origins']:,} | "
        f"{row['p10']:.1f} | {row['median']:.1f} | {row['p90']:.1f} |"
        for row in access
    )
    header = " | ".join(f"Within {m} min" for m in thresholds)
    lines.extend(
        [
            "",
            "## Nearest service or nature class on foot",
            "",
            "Shares are of Gironde residents (200 m cells weighted by population); "
            "the median is over origins reaching the type within the cutoff.",
            "",
            f"| Type | {header} | Median minutes |",
            "|---|---:|---:|---:|---:|",
        ]
    )
    lines.extend(
        f"| {row['type']} | "
        + " | ".join(f"{100 * share:.1f}%" for share in row["shares"])
        + f" | {_format_optional(row['median_minutes'])} |"
        for row in shares
    )
    lines.extend(
        [
            "",
            "## Self-pair detour",
            "",
            f"Self distance is {mean_distance:g} m times the origin's median detour "
            "(network over straight distance to reached adjacent cells); time at "
            "v0 and energy at the flat rate. The mean distance remains TODO(confirm).",
            "",
            "| Min | P10 | P25 | Median | P75 | P90 | Max | Origins |",
            "|---:|---:|---:|---:|---:|---:|---:|---:|",
            "| "
            + " | ".join(f"{value:.3f}" for value in quantiles)
            + f" | {len(measured):,} |",
            "",
            f"- Pilot median detour (fallback value): "
            f"{float(walk_info['pilot_median_detour']):.4f}.",
            f"- Origins on the fallback: {len(fallback_cells):,}"
            + (
                f"; first 10: {fallback_cells[:10].tolist()} (full list in "
                f"`{walk_info['detour_path']}`, column `fallback`)."
                if len(fallback_cells)
                else "."
            ),
            "",
            "## Product validation",
            "",
            f"- Fixed seed: {validation['seed']}; origins: "
            f"{validation['sample_size']}; status: passed.",
        ]
    )
    report_path = (
        od_config.walk_report_path
        if od_config.walk_report_path.is_absolute()
        else root / od_config.walk_report_path
    )
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return report_path


def generate_reports(state: int, area: str, *, root: Path = Path(".")) -> list[Path]:
    """Write the car/bike report and the walk report."""
    return [
        generate_report(state, area, root=root),
        generate_walk_report(state, area, root=root),
    ]
