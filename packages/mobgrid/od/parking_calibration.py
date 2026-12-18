"""Fit the section 9.6 dense parking time from stored O-D and EMP data."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import time
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from datetime import date
from pathlib import Path

import duckdb
from common.fileio import replace_with_retry

from mobgrid.energy.rates import EnergyConfig, load_energy_config
from mobgrid.od.config import SurveyDistanceBand, load_od_config
from mobgrid.od.store import _parquet_sources, checkpoint_matches, write_checkpoint
from mobgrid.od.survey_check import (
    _build_survey_rows,
    _distance_band_sql,
    _model_period_for_survey,
    _period_od_files,
    _sql_literal,
)

_TIME_UNIT_S = 10.0
_MINUTE_S = 60.0


@dataclass(frozen=True)
class ModelSummary:
    """Baseline time means in minutes and dense-destination weight shares."""

    unweighted_mean_min: float
    weighted_mean_min: float
    unweighted_dense_share: float
    weighted_dense_share: float
    max_reconstruction_error_s: float
    pairs: int


@dataclass(frozen=True)
class CalibrationObservation:
    """One survey period/band target and corresponding model summaries."""

    period: str
    band: str
    survey_mean_min: float
    unweighted_mean_min: float
    weighted_mean_min: float
    unweighted_dense_share: float
    weighted_dense_share: float


@dataclass(frozen=True)
class ObjectivePoint:
    """Sum of squared mean-duration errors in squared minutes."""

    search_min: float
    unweighted: float
    weighted: float


@dataclass(frozen=True)
class CalibrationFit:
    """Grid objectives and optima in minutes, constrained and unconstrained."""

    curve: tuple[ObjectivePoint, ...]
    unweighted_unconstrained: float
    weighted_unconstrained: float
    unweighted_constrained: float
    weighted_constrained: float


def summarize_survey_inputs(
    connection: duckdb.DuckDBPyConnection, commune_code: str
) -> dict[tuple[str, str], float]:
    """Return EMP-weighted mean minutes for the target survey commune class."""
    rows = connection.execute(
        """
        SELECT period, distance_band, sum(duration_min * weight) / sum(weight)
        FROM survey_check_rows
        WHERE region_scope = 'france_excluding_idf'
          AND commune_density_code = ?
          AND weight > 0
        GROUP BY period, distance_band
        """,
        [commune_code],
    ).fetchall()
    return {(period, band): float(mean) for period, band, mean in rows}


def summarize_model_inputs(
    connection: duckdb.DuckDBPyConnection,
    od_files: Sequence[Path],
    origins_path: Path,
    jobs_path: Path,
    density_path: Path,
    bands: Sequence[SurveyDistanceBand],
    energy: EnergyConfig,
) -> dict[str, ModelSummary]:
    """Summarize dense-origin pairs and verify stored terminal legs (section 9.6)."""
    if not od_files or not bands:
        raise ValueError("calibration requires O-D files and distance bands")
    od_source = _parquet_sources(tuple(od_files))
    origin_source = _parquet_sources((origins_path,))
    jobs_source = _parquet_sources((jobs_path,))
    density_source = _parquet_sources((density_path,))
    walk = energy.car.walk_to_car.total_min_by_density
    parking = energy.car.parking_search_min_by_density
    origin_walk = walk["dense"] / 2
    destination_legs = "CASE dest.density_class " + " ".join(
        f"WHEN {_sql_literal(name)} THEN {walk[name] / 2 + parking[name]}"
        for name in walk
    ) + " ELSE NULL END"
    band_expression = _distance_band_sql("od.distance_10m * 0.01", bands)
    rows = connection.execute(f"""
        WITH pairs AS (
            SELECT {band_expression} AS band,
                od.time_10s::DOUBLE * {_TIME_UNIT_S / _MINUTE_S} AS stored_min,
                od.network_time_10s::DOUBLE * {_TIME_UNIT_S / _MINUTE_S}
                    + {origin_walk} + ({destination_legs}) AS reconstructed_min,
                dest.density_class = 'dense' AS destination_dense,
                o.individuals::DOUBLE * coalesce(j.jobs, 0)::DOUBLE AS weight,
                dest.density_class AS destination_class,
                o.individuals::DOUBLE AS origin_residents,
                coalesce(j.jobs, 0)::DOUBLE AS destination_jobs
            FROM read_parquet({od_source}) od
            JOIN read_parquet({density_source}) origin
                ON origin.cell_id = od.origin_cell AND origin.density_class = 'dense'
            LEFT JOIN read_parquet({density_source}) dest
                ON dest.cell_id = od.destination_cell
            LEFT JOIN read_parquet({origin_source}) o
                ON o.cell_id = od.origin_cell
            LEFT JOIN read_parquet({jobs_source}) j
                ON j.cell_id = od.destination_cell
            WHERE od.distance_10m * 0.01 >= {bands[0].lower_km}
              AND od.distance_10m * 0.01 < {bands[-1].upper_km}
        )
        SELECT band, count(*), avg(stored_min),
            sum(stored_min * weight) / nullif(sum(weight), 0),
            avg(CAST(destination_dense AS DOUBLE)),
            sum(CAST(destination_dense AS DOUBLE) * weight) / nullif(sum(weight), 0),
            max(abs(stored_min - reconstructed_min) * {_MINUTE_S}),
            count(*) FILTER (
                WHERE destination_class IS NULL OR reconstructed_min IS NULL
                   OR weight IS NULL OR NOT isfinite(weight) OR weight < 0
                   OR origin_residents IS NULL OR NOT isfinite(origin_residents)
                   OR origin_residents < 0 OR NOT isfinite(destination_jobs)
                   OR destination_jobs < 0
                   OR stored_min <= 0
            )
        FROM pairs
        WHERE band IS NOT NULL
        GROUP BY band
    """).fetchall()
    result: dict[str, ModelSummary] = {}
    for band, count, mean, weighted, share, weighted_share, error_s, invalid in rows:
        if invalid or weighted is None or weighted_share is None or error_s is None:
            raise ValueError(f"invalid model calibration inputs for band {band}")
        if error_s > _TIME_UNIT_S + 1e-6:
            raise ValueError(
                f"stored totals disagree with configured legs in band {band}: "
                f"maximum error {error_s:.3f} seconds"
            )
        result[band] = ModelSummary(
            float(mean), float(weighted), float(share), float(weighted_share),
            float(error_s), int(count),
        )
    return result


def fit_parking(
    observations: Sequence[CalibrationObservation],
    *,
    candidates: Sequence[float],
    baseline_min: float,
    floor_min: float,
) -> CalibrationFit:
    """Minimize six mean-duration errors over the candidate grid (section 9.6)."""
    if not observations or not candidates:
        raise ValueError("calibration observations and candidate grid are required")
    if (
        not math.isfinite(baseline_min)
        or not math.isfinite(floor_min)
        or baseline_min < 0
        or floor_min < 0
        or not all(math.isfinite(value) and value >= 0 for value in candidates)
        or list(candidates) != sorted(set(candidates))
    ):
        raise ValueError("invalid calibration grid or baseline")
    for row in observations:
        values = (
            row.survey_mean_min, row.unweighted_mean_min, row.weighted_mean_min,
            row.unweighted_dense_share, row.weighted_dense_share,
        )
        if not all(math.isfinite(value) for value in values) or not (
            row.survey_mean_min > 0
            and row.unweighted_mean_min > 0
            and row.weighted_mean_min > 0
            and 0 <= row.unweighted_dense_share <= 1
            and 0 <= row.weighted_dense_share <= 1
        ):
            raise ValueError(f"invalid calibration observation {row.period}/{row.band}")
    if not any(row.weighted_dense_share > 0 for row in observations):
        raise ValueError("weighted calibration has no dense destinations")
    if len({(row.period, row.band) for row in observations}) != len(observations):
        raise ValueError("calibration observations must have distinct period/band keys")
    curve = tuple(
        ObjectivePoint(
            candidate,
            sum(
                (
                    row.unweighted_mean_min
                    + row.unweighted_dense_share * (candidate - baseline_min)
                    - row.survey_mean_min
                ) ** 2
                for row in observations
            ),
            sum(
                (
                    row.weighted_mean_min
                    + row.weighted_dense_share * (candidate - baseline_min)
                    - row.survey_mean_min
                ) ** 2
                for row in observations
            ),
        )
        for candidate in candidates
    )
    constrained = tuple(point for point in curve if point.search_min >= floor_min)
    if not constrained:
        raise ValueError("no parking candidates satisfy the density floor")
    return CalibrationFit(
        curve,
        min(curve, key=lambda point: point.unweighted).search_min,
        min(curve, key=lambda point: point.weighted).search_min,
        min(constrained, key=lambda point: point.unweighted).search_min,
        min(constrained, key=lambda point: point.weighted).search_min,
    )


def _input_fingerprint(paths: Sequence[Path]) -> str:
    signatures = [
        (str(path.resolve()), path.stat().st_size, path.stat().st_mtime_ns)
        for path in sorted(set(paths))
    ]
    return hashlib.sha256(json.dumps(signatures).encode("utf-8")).hexdigest()


def _write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(value, indent=2), encoding="utf-8")
    replace_with_retry(temporary, path)


def _calibration_section(
    artifact: dict[str, object], figure_reference: str
) -> str:
    fit = artifact["fit"]
    observations = artifact["observations"]
    if not isinstance(fit, dict) or not isinstance(observations, list):
        raise ValueError("invalid calibration result")
    baseline = float(artifact["baseline_min"])
    chosen = float(fit["weighted_constrained"])
    lines = [
        "## S10d. Conditional dense parking fit",
        "",
        "The EMP comparison is affected by mode and destination selection; "
        "this conditional fit is not a calibration. Survey comparison and "
        "terminal-leg calibration are deferred until after the mobility model "
        "(section 10.4), using simulated chosen trips.",
        "",
        "France excluding Île-de-France; EMP commune class 1 is a survey target "
        "only. Model origins and destinations use local density classes.",
        "The candidate changes only dense-destination parking. Independently "
        "rounded 10-second network and total times can differ by up to 10 seconds "
        "when legs are reconstructed; the stored total anchors each candidate.",
        "",
        f"Baseline: {baseline:g} min. Weighted constrained sensitivity fit: "
        f"**{chosen:g} min**.",
        "",
        "| Model weights | Unconstrained (min) | Constrained (min) |",
        "|---|---:|---:|",
        f"| Unweighted | {fit['unweighted_unconstrained']:g} | "
        f"{fit['unweighted_constrained']:g} |",
        f"| Residents × destination jobs | {fit['weighted_unconstrained']:g} | "
        f"{fit['weighted_constrained']:g} |",
        "",
        f"![Dense parking objective curve]({figure_reference})",
        "",
        "| Search (min) | Unweighted objective (min²) | Weighted objective (min²) |",
        "|---:|---:|---:|",
    ]
    for point in fit["curve"]:
        lines.append(
            f"| {point['search_min']:.2f} | {point['unweighted']:.4f} | "
            f"{point['weighted']:.4f} |"
        )
    lines.extend([
        "",
        "| Period | Band (km) | Weighting | Survey mean (min) | "
        "Before gap (min) | Fitted gap (min) |",
        "|---|---|---|---:|---:|---:|",
    ])
    for row in observations:
        for label, weight in (
            ("unweighted", "unweighted"), ("residents × jobs", "weighted")
        ):
            target = row["survey_mean_min"]
            before = row[f"{weight}_mean_min"] - target
            after = before + row[f"{weight}_dense_share"] * (chosen - baseline)
            lines.append(
                f"| {row['period']} | {row['band']} | {label} | {target:.2f} | "
                f"{before:+.2f} | {after:+.2f} |"
            )
    lines.extend([
        "",
        "Declared durations are rounded upwards for short trips, so survey "
        "means are slightly high. Selection effects also limit interpretation "
        "of the fitted value.",
        "",
    ])
    return "\n".join(lines)


def attach_calibration_report(
    report_path: Path, result_path: Path, figure_path: Path
) -> None:
    """Insert the persisted calibration into the generated survey report."""
    artifact = json.loads(result_path.read_text(encoding="utf-8"))
    report = report_path.read_text(encoding="utf-8")
    section_start = report.find("## S10d.")
    if section_start >= 0:
        next_heading = report.find("\n## ", section_start + 1)
        if next_heading < 0:
            raise ValueError("calibration section has no following report heading")
        report = report[:section_start] + report[next_heading + 1:]
    first_table = report.find("## 1.")
    if first_table < 0:
        raise ValueError("survey report has no section 1 insertion point")
    figure_reference = os.path.relpath(figure_path, report_path.parent).replace(
        "\\", "/"
    )
    section = _calibration_section(artifact, figure_reference)
    report_path.write_text(
        report[:first_table] + section + "\n" + report[first_table:],
        encoding="utf-8",
    )


def _write_figure(path: Path, fit: CalibrationFit, floor_min: float) -> None:
    import matplotlib.pyplot as plt

    figure, axis = plt.subplots(figsize=(8, 5))
    axis.plot(
        [point.search_min for point in fit.curve],
        [point.unweighted for point in fit.curve],
        label="Unweighted",
    )
    axis.plot(
        [point.search_min for point in fit.curve],
        [point.weighted for point in fit.curve],
        label="Residents × jobs",
    )
    axis.axvline(floor_min, color="grey", linestyle="--", label="Density floor")
    axis.axvline(
        fit.weighted_constrained, color="black", linestyle=":", label="Constrained fit"
    )
    axis.set(xlabel="Dense parking search (min)", ylabel="Squared error (min²)")
    axis.legend()
    figure.tight_layout()
    path.parent.mkdir(parents=True, exist_ok=True)
    figure.savefig(path, dpi=150)
    plt.close(figure)


def calibrate_parking(state: int, area: str, *, root: Path = Path(".")) -> Path:
    """Fit stored O-D outputs to EMP and write a resumable calibration report."""
    from mobgrid.budget.emp2019 import extract_tables, register_views
    from mobgrid.od.compute import _append_log, resolve_run_paths

    start = time.monotonic()
    root = root.resolve()
    od_path = root / "config" / "od.yaml"
    energy_path = root / "config" / "energy.yaml"
    od = load_od_config(od_path)
    energy = load_energy_config(energy_path)
    config = od.survey_check
    calibration = config.parking_calibration
    if state not in od.od_states or area != "pilot":
        raise ValueError(f"unsupported calibration scope: {state}/{area}")
    paths = resolve_run_paths(root, state, area, "car", od.od_resolution_m)
    periods = tuple(config.departure_period_bounds_minutes)
    model_periods = tuple(_model_period_for_survey(period) for period in periods)
    output_base = (
        root / od.results_directory / f"state={state}" / f"area={area}"
        / f"scenario={od.od_scenario}" / "mode=car"
    )
    model_files = _period_od_files(output_base, model_periods)
    tile_sets = [
        {path.parent.name for path in files} for files in model_files.values()
    ]
    if any(tiles != tile_sets[0] for tiles in tile_sets[1:]):
        raise ValueError("calibration periods do not contain the same O-D tiles")
    report_path = root / config.report_path
    if not report_path.is_file():
        raise FileNotFoundError(f"missing baseline survey report: {report_path}")
    csv_paths = extract_tables(
        root / config.emp_data_path, root / config.emp_csv_directory
    )
    bands = [
        band for band in config.distance_bands_km
        if band.label in calibration.distance_band_labels
    ]
    checkpoint_dir = (
        root / calibration.checkpoint_directory / f"state={state}" / f"area={area}"
    )
    result_path = root / calibration.result_path
    figure_path = root / calibration.figure_path
    day = date.today().isoformat()
    log_path = root / od.log_directory / f"{day}_od_parking_calibration.log"
    summary_path = root / od.log_directory / f"{day}_od_parking_calibration_summary.md"
    _append_log(log_path, f"Started calibration for {state}/{area}")
    summary_path.parent.mkdir(parents=True, exist_ok=True)
    summary_path.write_text(
        "# Parking calibration\n\nStatus: running\n", encoding="utf-8"
    )
    observations: list[CalibrationObservation] = []
    model_summaries: dict[str, dict[str, ModelSummary]] = {}
    try:
        with duckdb.connect() as connection:
            register_views(connection, csv_paths)
            _build_survey_rows(connection, config)
            survey = summarize_survey_inputs(
                connection, calibration.survey_commune_code
            )
            for period, model_period in zip(periods, model_periods, strict=True):
                files = model_files[model_period]
                cache_path = checkpoint_dir / f"{model_period}.json"
                marker = checkpoint_dir / f"{model_period}.checkpoint.json"
                fingerprint = _input_fingerprint((
                    *files, paths.origins, paths.jobs, paths.cell_density,
                    od_path, energy_path, Path(__file__),
                ))
                if checkpoint_matches(marker, fingerprint, (cache_path,)):
                    summaries = {
                        key: ModelSummary(**value)
                        for key, value in json.loads(
                            cache_path.read_text(encoding="utf-8")
                        ).items()
                    }
                    _append_log(log_path, f"Reused {model_period}")
                else:
                    summaries = summarize_model_inputs(
                        connection, files, paths.origins, paths.jobs,
                        paths.cell_density, bands, energy,
                    )
                    _write_json(cache_path, {
                        key: asdict(value) for key, value in summaries.items()
                    })
                    write_checkpoint(marker, fingerprint, (cache_path,))
                    _append_log(log_path, f"Completed {model_period}")
                model_summaries[period] = summaries
                for band in bands:
                    key = (period, band.label)
                    if key not in survey or band.label not in summaries:
                        raise ValueError(f"missing survey or model group: {key}")
                    model = summaries[band.label]
                    observations.append(CalibrationObservation(
                        period, band.label, survey[key],
                        model.unweighted_mean_min, model.weighted_mean_min,
                        model.unweighted_dense_share, model.weighted_dense_share,
                    ))
        steps = round(
            (calibration.max_search_min - calibration.min_search_min)
            / calibration.step_min
        )
        candidates = [
            calibration.min_search_min + index * calibration.step_min
            for index in range(steps + 1)
        ]
        baseline = energy.car.parking_search_min_by_density["dense"]
        floor = energy.car.parking_search_min_by_density["intermediate"]
        fit = fit_parking(
            observations, candidates=candidates, baseline_min=baseline, floor_min=floor
        )
        artifact = {
            "state": state, "area": area, "baseline_min": baseline, "floor_min": floor,
            "fit": asdict(fit), "observations": [asdict(row) for row in observations],
            "model_summaries": {
                period: {band: asdict(value) for band, value in summaries.items()}
                for period, summaries in model_summaries.items()
            },
        }
        _write_json(result_path, artifact)
        _write_figure(figure_path, fit, floor)
        attach_calibration_report(report_path, result_path, figure_path)
        elapsed = time.monotonic() - start
        pair_count = sum(
            summary.pairs
            for summaries in model_summaries.values()
            for summary in summaries.values()
        )
        max_error_s = max(
            summary.max_reconstruction_error_s
            for summaries in model_summaries.values()
            for summary in summaries.values()
        )
        gap_lines = []
        for row in observations:
            for label, mean, share in (
                ("unweighted", row.unweighted_mean_min, row.unweighted_dense_share),
                ("weighted", row.weighted_mean_min, row.weighted_dense_share),
            ):
                before = mean - row.survey_mean_min
                after = before + share * (fit.weighted_constrained - baseline)
                gap_lines.append(
                    f"| {row.period} | {row.band} | {label} | "
                    f"{before:+.2f} | {after:+.2f} |"
                )
        summary_path.write_text(
            f"# Parking calibration\n\nStatus: complete\n\n"
            f"- Inputs: {output_base}, {paths.origins}, {paths.jobs}, "
            f"{paths.cell_density}, {config.emp_data_path}\n"
            f"- Groups: {len(observations)}; pairs: {pair_count:,}; "
            f"elapsed: {elapsed:.1f} s\n"
            f"- Maximum leg reconstruction difference: {max_error_s:.2f} s\n"
            f"- Warnings: independent 10-second rounding; survey duration rounding\n"
            f"- Outputs: {result_path}, {figure_path}, {report_path}\n"
            f"- Baseline: {baseline:g} min; floor: {floor:g} min\n"
            f"- Unweighted optimum: {fit.unweighted_unconstrained:g} min "
            f"unconstrained, {fit.unweighted_constrained:g} min constrained\n"
            f"- Weighted optimum: {fit.weighted_unconstrained:g} min "
            f"unconstrained, {fit.weighted_constrained:g} min constrained "
            "(conditional sensitivity)\n"
            "\n| Period | Band (km) | Weighting | Before gap (min) | "
            "Fitted gap (min) |\n"
            "|---|---|---|---:|---:|\n"
            + "\n".join(gap_lines) + "\n",
            encoding="utf-8",
        )
        _append_log(
            log_path, f"Completed in {elapsed:.1f} seconds; result: {result_path}"
        )
        return result_path
    except Exception as error:
        _append_log(log_path, f"FAILED: {type(error).__name__}: {error}")
        summary_path.write_text(
            f"# Parking calibration\n\nStatus: failed\n\n"
            f"- Error: {type(error).__name__}: {error}\n"
            f"- Elapsed: {time.monotonic() - start:.1f} s\n"
            f"- Completed checkpoints: {checkpoint_dir}\n",
            encoding="utf-8",
        )
        raise


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Calibrate dense parking on EMP 2019.")
    parser.add_argument("--state", type=int, required=True)
    parser.add_argument("--area", choices=("pilot",), required=True)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    args = parser.parse_args(argv)
    result = calibrate_parking(args.state, args.area, root=args.root)
    print(f"Wrote parking calibration: {result}")
    return 0
