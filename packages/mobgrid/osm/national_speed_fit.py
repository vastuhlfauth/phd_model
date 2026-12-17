"""Pool area radar features and fit national free-flow speeds (section 8.1)."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import duckdb
import numpy as np
import pyarrow as pa
import pyarrow.compute as pc

from mobgrid.osm import speed_fit
from mobgrid.osm.config import RadarFitConfig


def write_activity_subset(
    connection: duckdb.DuckDBPyConnection,
    origins: Path,
    jobs: Path,
    output_directory: Path,
    *,
    bounds: tuple[float, float, float, float],
    radius_m: float,
    cell_resolution_m: int,
) -> tuple[Path, Path]:
    """Extract N1 cells within buffered target bounds, EPSG:3035 metres (8.1)."""
    west, south, east, north = bounds
    if (
        not all(math.isfinite(value) for value in (*bounds, radius_m))
        or west > east or south > north or radius_m <= 0 or cell_resolution_m <= 0
    ):
        raise ValueError("invalid activity subset bounds or resolution")
    for path in (origins, jobs):
        if not path.is_file():
            raise FileNotFoundError(path)
    output_directory.mkdir(parents=True, exist_ok=True)
    outputs = (output_directory / "origins.parquet", output_directory / "jobs.parquet")
    if any(path.exists() for path in outputs):
        raise FileExistsError("activity subset outputs already exist")
    for path, value in ((origins, "ind"), (jobs, "jobs")):
        connection.execute(f"""
            CREATE OR REPLACE TEMP TABLE _national_fit_{value} AS
            SELECT cell_id, {value}
            FROM read_parquet(?)
            WHERE ((cell_id % 100000) * ? + ? / 2.0) BETWEEN ? AND ?
              AND ((cell_id // 100000) * ? + ? / 2.0) BETWEEN ? AND ?
        """, [
            str(path), cell_resolution_m, cell_resolution_m,
            west - radius_m, east + radius_m,
            cell_resolution_m, cell_resolution_m,
            south - radius_m, north + radius_m,
        ])
        invalid, duplicates = connection.execute(f"""
            SELECT count(*) FILTER (WHERE cell_id IS NULL OR cell_id < 0
                OR {value} IS NULL OR NOT isfinite({value}) OR {value} < 0),
                count(*) - count(DISTINCT cell_id)
            FROM _national_fit_{value}
        """).fetchone()
        if invalid or duplicates:
            raise ValueError(f"{path}: invalid or duplicated N1 activity cells")
    temporary = tuple(path.with_suffix(".tmp.parquet") for path in outputs)
    if any(path.exists() for path in temporary):
        raise FileExistsError("activity subset temporary outputs already exist")
    try:
        for value, path in zip(("ind", "jobs"), temporary, strict=True):
            connection.execute(
                f"COPY _national_fit_{value} TO ? "
                "(FORMAT PARQUET, COMPRESSION ZSTD)",
                [str(path)],
            )
        for path, output in zip(temporary, outputs, strict=True):
            path.replace(output)
    finally:
        for path in temporary:
            path.unlink(missing_ok=True)
    return outputs


def _gironde_oof(
    table: pa.Table, fit: RadarFitConfig, model: dict[str, Any], department_code: str
) -> dict[str, dict[str, Any]]:
    """Score Gironde rows with national tile-held-out fits, in km/h (8.1)."""
    consistent = np.asarray(table["recorded_limit_share"].to_numpy()) >= (
        fit.min_recorded_limit_share
    )
    table = table.filter(pa.array(consistent))
    result: dict[str, dict[str, Any]] = {}
    for group in ("A", "B50", "B70+"):
        base_group = "B" if group.startswith("B") else group
        group_table = table.filter(pa.array(
            np.asarray(table["group_name"].to_pylist()) == base_group
        ))
        data = speed_fit._fit_data(group_table, base_group)
        department = np.asarray(group_table["department"].to_pylist())
        tiles = np.unique(data["tile_id"])
        folds_by_tile = {int(tile): i % fit.cv_folds for i, tile in enumerate(tiles)}
        folds = np.asarray([folds_by_tile[int(tile)] for tile in data["tile_id"]])
        selected = np.ones(len(department), dtype=bool)
        if group == "B50":
            selected = data["recorded_limit_kmh"] < fit.group_b_regime_boundary_kmh
        elif group == "B70+":
            selected = data["recorded_limit_kmh"] >= fit.group_b_regime_boundary_kmh
        group_data = {key: value[selected] for key, value in data.items()}
        group_folds = folds[selected]
        gironde = department[selected] == department_code
        count = int(gironde.sum())
        entry: dict[str, Any] = {
            "segments": count,
            "model_segments": count,
            "recorded_error_percent": None,
            "model_error_percent": None,
        }
        fitted = model["groups"][group]
        if count:
            observed = group_data["observed_kmh"]
            limits = group_data["recorded_limit_kmh"]
            weights = np.minimum(
                group_data["measurement_count"], fit.measurement_weight_cap
            )
            if fitted["status"] == "factor_one":
                recorded = limits
                predicted = group_data["model_limit_kmh"]
            else:
                response = np.log(observed / limits)
                features = tuple(fitted["selected_features"])
                _, recorded = speed_fit._predict_cv(
                    features, group_data, response, limits, observed, weights,
                    group_folds,
                )
                prediction_data = {
                    **group_data,
                    "speed_limit_class": group_data["model_speed_limit_class"],
                }
                _, predicted = speed_fit._predict_cv(
                    features, group_data, response, group_data["model_limit_kmh"],
                    observed, weights, group_folds, prediction_data,
                )
            for name, values in (("recorded", recorded), ("model", predicted)):
                valid = gironde & np.isfinite(values) & (observed > 0)
                if valid.sum() != count:
                    raise ValueError(f"{group}: missing Gironde held-out predictions")
                entry[f"{name}_error_percent"] = speed_fit._weighted_median(
                    100 * np.abs(values[valid] - observed[valid]) / observed[valid],
                    weights[valid],
                )
        result[group] = entry
    b_table = table.filter(pa.array(
        np.asarray(table["group_name"].to_pylist()) == "B"
    ))
    b = speed_fit._fit_data(b_table, "B")
    departments = np.asarray(b_table["department"].to_pylist())
    tiles = np.unique(b["tile_id"])
    fold_by_tile = {int(tile): i % fit.cv_folds for i, tile in enumerate(tiles)}
    folds = np.asarray([fold_by_tile[int(tile)] for tile in b["tile_id"]])
    weights = np.minimum(b["measurement_count"], fit.measurement_weight_cap)
    for group in ("B50", "B70+"):
        boundary = fit.group_b_regime_boundary_kmh
        if group == "B50":
            training = b["recorded_limit_kmh"] < boundary
            test = b["model_limit_kmh"] < boundary
        else:
            training = b["recorded_limit_kmh"] >= boundary
            test = b["model_limit_kmh"] >= boundary
        target = test & (departments == department_code)
        count = int(target.sum())
        result[group]["model_segments"] = count
        result[group]["model_error_percent"] = None
        if not count:
            continue
        predicted = b["model_limit_kmh"].copy()
        group_model = model["groups"][group]
        if group_model["status"] == "fitted":
            prediction_data = {**b, "speed_limit_class": b["model_speed_limit_class"]}
            for fold in np.unique(folds[target]):
                train_rows = np.flatnonzero(training & (folds != fold))
                test_rows = np.flatnonzero(target & (folds == fold))
                if not len(train_rows):
                    raise ValueError(f"{group}: no training rows in fold {fold}")
                matrices = speed_fit._feature_matrix(
                    tuple(group_model["selected_features"]), b, train_rows,
                    test_rows, weights, prediction_data,
                )
                if matrices is None:
                    raise ValueError(f"{group}: unestimable features in fold {fold}")
                train_matrix, test_matrix, _ = matrices
                response = np.log(
                    b["observed_kmh"][train_rows] / b["recorded_limit_kmh"][train_rows]
                )
                coefficients = speed_fit._fit_coefficients(
                    train_matrix, response, weights[train_rows]
                )
                predicted[test_rows] *= np.exp(test_matrix @ coefficients)
        result[group]["model_error_percent"] = speed_fit._weighted_median(
            100 * np.abs(predicted[target] - b["observed_kmh"][target])
            / b["observed_kmh"][target],
            weights[target],
        )
    return result


def fit_national_features(
    areas: dict[str, pa.Table], fit: RadarFitConfig, *, comparison_department: str
) -> dict[str, Any]:
    """Pool per-area feature rows and fit the unchanged model (section 8.1)."""
    if not areas:
        raise ValueError("no area feature tables")
    if comparison_department not in areas:
        raise ValueError("comparison department feature table is missing")
    tables = []
    for department, table in sorted(areas.items()):
        if "department" in table.column_names:
            raise ValueError("area feature tables must not contain department")
        segments = table["segment"]
        if segments.null_count or pc.count_distinct(segments).as_py() != len(segments):
            raise ValueError(f"{department}: null or duplicate segment identifiers")
        tables.append(table.append_column("department", pa.array(
            [department] * len(table), type=pa.string()
        )))
    pooled = pa.concat_tables(tables)
    if not len(pooled):
        raise ValueError("no national radar feature rows")
    model = speed_fit._fit_all_groups(pooled, fit)
    model["class_groups"] = fit.class_groups
    model["candidate_features"] = list(speed_fit._CANDIDATES)
    model["fit_estimator"] = (
        "measurement-weighted least squares of log(observed speed / recorded limit)"
    )
    model["minimum_training_segments"] = fit.min_training_segments
    model["validation"] = {
        "cv_folds": fit.cv_folds,
        "cv_tile_size_m": fit.cv_tile_size_m,
        "measurement_weight_cap": fit.measurement_weight_cap,
        "min_recorded_limit_share": fit.min_recorded_limit_share,
        "min_error_reduction_percentage_points": (
            fit.min_error_reduction_percentage_points
        ),
    }
    groups = np.asarray(pooled["group_name"].to_pylist(), dtype=object)
    limits = np.asarray(pooled["recorded_limit_kmh"].to_numpy())
    contexts = np.asarray(pooled["context"].to_pylist(), dtype=object)
    consistent = np.asarray(pooled["recorded_limit_share"].to_numpy()) >= (
        fit.min_recorded_limit_share
    )
    counts: dict[str, int] = {}
    for group in ("A", "B50", "B70+", "C"):
        if group == "B50":
            mask = (groups == "B") & (limits < fit.group_b_regime_boundary_kmh)
        elif group == "B70+":
            mask = (groups == "B") & (limits >= fit.group_b_regime_boundary_kmh)
        else:
            mask = groups == group
        values, frequencies = np.unique(contexts[mask & consistent], return_counts=True)
        counts.update({
            f"{group}:{context}": int(value)
            for context, value in zip(values, frequencies, strict=True)
        })
    return {
        "model": model,
        "training_by_group_context": counts,
        "gironde_oof": _gironde_oof(pooled, fit, model, comparison_department),
    }


def render_report(
    result: dict[str, Any], gironde: dict[str, Any] | None, *, threshold: int
) -> str:
    """Render national and Gironde models; suppress small counts (section 8.1)."""
    if threshold <= 0:
        raise ValueError("suppression threshold must be positive")

    def count(value: int) -> str:
        return f"<{threshold}" if 0 < value < threshold else str(value)

    def metric(value: float | None) -> str:
        return "—" if value is None else f"{value:.2f}%"

    lines = [
        "# National free-flow speed fit", "",
        "Section 8.1: separate fits by network vintage; measurements from the",
        "configured radar files, with tile-held-out validation.", "",
        "## Consistent training segments by group and context", "",
        "| Group | Context | Segments |", "|---|---|---:|",
    ]
    for key, value in sorted(result["training_by_group_context"].items()):
        group, context = key.split(":", 1)
        lines.append(f"| {group} | {context} | {count(value)} |")
    lines += ["", "## National and Gironde fits", ""]
    if gironde is None:
        lines += ["Gironde fit unavailable.", ""]
    for group in ("A", "B50", "B70+", "C"):
        lines += [f"### {group}", ""]
        for label, model in (("National", result["model"]), ("Gironde", gironde)):
            if model is None:
                continue
            item = model["groups"][group]
            lines.append(
                f"- {label}: {item['status']}; {count(item['segments'])} segments; "
                f"recorded-limit CV {metric(item.get('final_cv_error_percent'))}; "
                f"model-limit CV {metric(item.get('model_limit_cv_error_percent'))}."
            )
            if item["status"] == "fitted":
                terms = ", ".join(
                    f"{term['term']}"
                    f"{'=' + term['level'] if 'level' in term else ''}: "
                    f"{term['coefficient']:.5f}" for term in item["coefficients"]
                ) or "none"
                lines.append(f"  Intercept {item['intercept']:.5f}; terms: {terms}.")
        if group != "C":
            score = result["gironde_oof"][group]
            lines.append(
                f"- National out-of-fold on Gironde: recorded-limit "
                f"{metric(score['recorded_error_percent'])} "
                f"({count(score['segments'])} segments); model-limit "
                f"{metric(score['model_error_percent'])} "
                f"({count(score['model_segments'])} segments)."
            )
        lines.append("")
    return "\n".join(lines)
