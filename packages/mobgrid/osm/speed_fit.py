"""Fit the 2021 pilot free-flow car speed model (sections 8.1 and 12)."""

from __future__ import annotations

import hashlib
import json
import logging
import math
from pathlib import Path
from typing import Any

import duckdb
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import shapely
from common.fileio import replace_with_retry

from mobgrid.osm.config import NetworkConfig, RadarFitConfig
from mobgrid.osm.costs import (
    _checkpoint_matches,
    _file_signature,
    _save_checkpoint,
)
from mobgrid.osm.speed_context import build_intersection_density
from mobgrid.osm.speeds import _sql_path, _sql_text

logger = logging.getLogger(__name__)

_CATEGORICAL_FEATURES = ("speed_limit_class", "road_class", "context")
_NUMERIC_FEATURES = (
    "link_indicator",
    "lanes",
    "one_way",
    "dual_carriageway",
    "intersection_spacing_log",
    "intersection_density_400m",
    "activity_density_400m_log",
    "activity_density_4km_log",
    "curvature",
    "mean_grade",
)
_CANDIDATES = (*_CATEGORICAL_FEATURES, *_NUMERIC_FEATURES)


def _weighted_median(values: np.ndarray, weights: np.ndarray) -> float:
    """Return measurement-weighted median error percentage (section 8.1)."""
    valid = np.isfinite(values) & np.isfinite(weights) & (weights > 0)
    if not valid.any():
        raise ValueError("weighted median requires finite values and positive weights")
    values, weights = values[valid], weights[valid]
    order = np.argsort(values, kind="stable")
    values, weights = values[order], weights[order]
    index = np.searchsorted(np.cumsum(weights), weights.sum() / 2, side="left")
    return float(values[min(index, len(values) - 1)])


def _numeric_columns(
    name: str,
    data: dict[str, np.ndarray],
    train: np.ndarray,
    predict: np.ndarray,
    weights: np.ndarray,
) -> tuple[np.ndarray, np.ndarray, list[dict[str, Any]]]:
    """Impute, clip and standardize predictors using training rows (section 8.1)."""
    names = [name]
    if name == "lanes":
        names = ["lanes_value", "lanes_missing"]
    train_columns: list[np.ndarray] = []
    predict_columns: list[np.ndarray] = []
    parameters: list[dict[str, Any]] = []
    for column in names:
        train_raw = np.asarray(data[column][train], dtype=np.float64)
        predict_raw = np.asarray(data[column][predict], dtype=np.float64)
        finite = np.isfinite(train_raw)
        fill = float(np.median(train_raw[finite])) if finite.any() else 0.0
        train_values = np.where(finite, train_raw, fill)
        predict_values = np.where(np.isfinite(predict_raw), predict_raw, fill)
        predict_values = np.clip(
            predict_values, np.min(train_values), np.max(train_values)
        )
        if column == "lanes_missing":
            mean, scale = 0.0, 1.0
        else:
            mean = float(np.average(train_values, weights=weights[train]))
            variance = float(
                np.average((train_values - mean) ** 2, weights=weights[train])
            )
            scale = float(np.sqrt(variance))
            if not np.isfinite(scale) or scale < 1e-12:
                scale = 1.0
        train_column = (train_values - mean) / scale
        if float(np.std(train_column)) >= 1e-12:
            train_columns.append(train_column)
            predict_columns.append((predict_values - mean) / scale)
            parameters.append(
                {
                    "term": column,
                    "impute": fill,
                    "mean": mean,
                    "scale": scale,
                }
            )
    if not train_columns:
        return (
            np.empty((len(train), 0), dtype=np.float64),
            np.empty((len(predict), 0), dtype=np.float64),
            [],
        )
    train_matrix = np.column_stack(train_columns)
    predict_matrix = np.column_stack(predict_columns)
    return train_matrix, predict_matrix, parameters


def _feature_matrix(
    features: tuple[str, ...],
    data: dict[str, np.ndarray],
    train: np.ndarray,
    predict: np.ndarray,
    weights: np.ndarray,
    prediction_data: dict[str, np.ndarray] | None = None,
) -> tuple[np.ndarray, np.ndarray, list[dict[str, Any]]] | None:
    """Encode categorical and continuous predictors for the 8.1 speed fit."""
    training: list[np.ndarray] = []
    prediction: list[np.ndarray] = []
    terms: list[dict[str, Any]] = []
    for feature in features:
        if feature in _CATEGORICAL_FEATURES:
            train_values = np.asarray(data[feature][train], dtype=object)
            predict_values = np.asarray(
                (prediction_data or data)[feature][predict], dtype=object
            )
            train_values = np.asarray(
                [
                    str(value) if value is not None else "(missing)"
                    for value in train_values
                ]
            )
            predict_values = np.asarray(
                [
                    str(value) if value is not None else "(missing)"
                    for value in predict_values
                ]
            )
            levels = sorted(set(train_values))
            if len(levels) < 2:
                return None
            for level in levels[1:]:
                training.append((train_values == level).astype(np.float64))
                prediction.append((predict_values == level).astype(np.float64))
                terms.append(
                    {
                        "term": feature,
                        "level": level,
                        "baseline": levels[0],
                    }
                )
        else:
            train_matrix, predict_matrix, parameters = _numeric_columns(
                feature, data, train, predict, weights
            )
            if not train_matrix.shape[1]:
                return None
            training.extend(train_matrix.T)
            prediction.extend(predict_matrix.T)
            terms.extend(parameters)
    if not training:
        return (
            np.ones((len(train), 1), dtype=np.float64),
            np.ones((len(predict), 1), dtype=np.float64),
            [],
        )
    return (
        np.column_stack([np.ones(len(train)), *training]),
        np.column_stack([np.ones(len(predict)), *prediction]),
        terms,
    )


def _fit_coefficients(
    matrix: np.ndarray, response: np.ndarray, weights: np.ndarray
) -> np.ndarray:
    """Fit weighted log-speed-ratio coefficients (dimensionless; section 8.1)."""
    root_weights = np.sqrt(weights)
    coefficients, _, _, _ = np.linalg.lstsq(
        matrix * root_weights[:, None],
        response * root_weights,
        rcond=None,
    )
    if not np.isfinite(coefficients).all():
        raise ValueError("speed model produced non-finite coefficients")
    return coefficients


def _predict_cv(
    features: tuple[str, ...],
    data: dict[str, np.ndarray],
    response: np.ndarray,
    limits: np.ndarray,
    observed: np.ndarray,
    weights: np.ndarray,
    folds: np.ndarray,
    prediction_data: dict[str, np.ndarray] | None = None,
) -> tuple[float | None, np.ndarray]:
    """Validate predictions in km/h and return weighted error percent (8.1)."""
    predictions = np.full(len(response), np.nan, dtype=np.float64)
    for fold in np.unique(folds):
        test = np.flatnonzero(folds == fold)
        train = np.flatnonzero(folds != fold)
        if not len(test) or not len(train):
            continue
        matrices = _feature_matrix(
            features, data, train, test, weights, prediction_data
        )
        if matrices is None:
            return None, predictions
        train_matrix, test_matrix, _ = matrices
        coefficients = _fit_coefficients(train_matrix, response[train], weights[train])
        predictions[test] = limits[test] * np.exp(test_matrix @ coefficients)
    valid = np.isfinite(predictions) & (observed > 0)
    if not valid.any():
        return None, predictions
    error = 100 * np.abs(predictions[valid] - observed[valid]) / observed[valid]
    return _weighted_median(error, weights[valid]), predictions


def _forward_select(
    data: dict[str, np.ndarray],
    fit_config: RadarFitConfig,
    folds: np.ndarray | None = None,
) -> dict[str, Any]:
    """Select predictors by grouped tile CV; speeds are in km/h (section 8.1)."""
    observed = np.asarray(data["observed_kmh"], dtype=np.float64)
    limits = np.asarray(data["recorded_limit_kmh"], dtype=np.float64)
    counts = np.asarray(data["measurement_count"], dtype=np.float64)
    weights = np.minimum(counts, fit_config.measurement_weight_cap)
    response = np.log(observed / limits)
    tile_values = np.asarray(data["tile_id"], dtype=np.int64)
    unique_tiles = np.unique(tile_values)
    if len(unique_tiles) < fit_config.cv_folds:
        raise ValueError(
            f"cross-validation needs at least {fit_config.cv_folds} "
            f"10 km tiles; found {len(unique_tiles)}"
        )
    if folds is None:
        tile_folds = {
            int(tile): index % fit_config.cv_folds
            for index, tile in enumerate(unique_tiles)
        }
        folds = np.asarray([tile_folds[int(tile)] for tile in tile_values])
    selected: list[str] = []
    remaining = list(_CANDIDATES)
    baseline_error, _ = _predict_cv(
        (), data, response, limits, observed, weights, folds
    )
    if baseline_error is None:
        raise ValueError("the intercept-only speed model could not be cross-validated")
    steps: list[dict[str, Any]] = []
    current_error = baseline_error
    while remaining:
        trials: list[dict[str, Any]] = []
        for candidate in remaining:
            trial_error, _ = _predict_cv(
                tuple([*selected, candidate]),
                data,
                response,
                limits,
                observed,
                weights,
                folds,
            )
            trials.append(
                {
                    "candidate": candidate,
                    "heldout_error_percent": trial_error,
                    "reduction_percentage_points": (
                        None if trial_error is None else current_error - trial_error
                    ),
                }
            )
        valid_trials = [
            item for item in trials if item["heldout_error_percent"] is not None
        ]
        if not valid_trials:
            steps.append(
                {
                    "step": len(steps) + 1,
                    "current_error_percent": current_error,
                    "selected": None,
                    "stop_reason": "no estimable candidates",
                    "trials": trials,
                }
            )
            break
        best = min(
            valid_trials,
            key=lambda item: (
                item["heldout_error_percent"],
                _CANDIDATES.index(item["candidate"]),
            ),
        )
        reduction = current_error - best["heldout_error_percent"]
        record = {
            "step": len(steps) + 1,
            "current_error_percent": current_error,
            "selected": None,
            "stop_reason": None,
            "trials": trials,
        }
        if reduction < fit_config.min_error_reduction_percentage_points:
            record["stop_reason"] = "best reduction below configured tolerance"
            steps.append(record)
            break
        selected.append(best["candidate"])
        remaining.remove(best["candidate"])
        record["selected"] = best["candidate"]
        record["selected_error_percent"] = best["heldout_error_percent"]
        steps.append(record)
        current_error = float(best["heldout_error_percent"])

    all_rows = np.arange(len(observed))
    matrices = _feature_matrix(tuple(selected), data, all_rows, all_rows, weights)
    if matrices is None:
        raise ValueError("final speed model contains an unestimable feature")
    train_matrix, _, terms = matrices
    coefficients = _fit_coefficients(train_matrix, response, weights)
    _, recorded_predictions = _predict_cv(
        tuple(selected), data, response, limits, observed, weights, folds
    )
    model_data = {**data, "speed_limit_class": data["model_speed_limit_class"]}
    model_error, model_predictions = _predict_cv(
        tuple(selected),
        data,
        response,
        data["model_limit_kmh"],
        observed,
        weights,
        folds,
        model_data,
    )
    breakdowns: dict[str, list[dict[str, Any]]] = {}
    for dimension in ("road_class", "context", "speed_limit_class"):
        breakdowns[dimension] = []
        for value in sorted(set(data[dimension])):
            mask = (data[dimension] == value) & np.isfinite(recorded_predictions)
            if not mask.any():
                continue
            breakdowns[dimension].append(
                {
                    "value": str(value),
                    "segments": int(mask.sum()),
                    "recorded_error_percent": _weighted_median(
                        100
                        * np.abs(recorded_predictions[mask] - observed[mask])
                        / observed[mask],
                        weights[mask],
                    ),
                    "model_error_percent": _weighted_median(
                        100
                        * np.abs(model_predictions[mask] - observed[mask])
                        / observed[mask],
                        weights[mask],
                    ),
                }
            )
    final_terms = []
    for index, term in enumerate(terms):
        fitted_term = {
            **term,
            "coefficient": float(coefficients[index + 1]),
        }
        if "level" not in term:
            values = np.asarray(data[term["term"]], dtype=np.float64)
            values = np.where(np.isfinite(values), values, term["impute"])
            if not len(values):
                raise ValueError(f"no training values for {term['term']}")
            fitted_term["training_min"] = float(np.min(values))
            fitted_term["training_max"] = float(np.max(values))
        final_terms.append(fitted_term)
    return {
        "status": "fitted",
        "segments": int(len(observed)),
        "tiles": int(len(unique_tiles)),
        "baseline_cv_error_percent": baseline_error,
        "final_cv_error_percent": current_error,
        "model_limit_cv_error_percent": model_error,
        "heldout_breakdowns": breakdowns,
        "selected_features": selected,
        "steps": steps,
        "intercept": float(coefficients[0]),
        "coefficients": final_terms,
        "weight_cap": fit_config.measurement_weight_cap,
        "cv_folds": fit_config.cv_folds,
        "cv_tile_size_m": fit_config.cv_tile_size_m,
        "metric": "measurement-weighted median absolute relative speed error (%)",
    }


def _create_activity_cells(
    con: duckdb.DuckDBPyConnection,
    *,
    origins_path: Path,
    jobs_path: Path,
    network: NetworkConfig,
    table_name: str,
) -> None:
    """Create the 200 m activity grid in DuckDB (sections 8.1 and 12)."""
    if not table_name.isidentifier():
        raise ValueError("activity table name must be a simple identifier")
    fit = network.radar_speeds.fit
    grid_cell_m = fit.activity_grid_cell_m
    spatial_cell_m = fit.spatial_index_cell_m
    con.execute(
        f"""CREATE OR REPLACE TEMP TABLE {table_name} AS
        SELECT cell_id,
               (cell_id % 100000)::BIGINT * {grid_cell_m}
                   + {grid_cell_m / 2} AS x,
               (cell_id // 100000)::BIGINT * {grid_cell_m}
                   + {grid_cell_m / 2} AS y,
               floor(((cell_id % 100000)::BIGINT * {grid_cell_m}
                      + {grid_cell_m / 2}) / {spatial_cell_m})
                   ::BIGINT AS gx,
               floor(((cell_id // 100000)::BIGINT * {grid_cell_m}
                      + {grid_cell_m / 2}) / {spatial_cell_m})
                   ::BIGINT AS gy,
               coalesce(ind, 0)::DOUBLE + coalesce(jobs, 0)::DOUBLE AS activity
        FROM read_parquet('{_sql_path(origins_path)}') o
        FULL OUTER JOIN read_parquet('{_sql_path(jobs_path)}') j USING (cell_id)"""
    )
def build_activity_cells(
    con: duckdb.DuckDBPyConnection,
    *,
    origins_path: Path,
    jobs_path: Path,
    network: NetworkConfig,
    table_name: str = "_fit_activity_cells",
) -> pa.Table:
    """Build the 200 m activity grid used by fitted network densities (section 12)."""
    _create_activity_cells(
        con, origins_path=origins_path, jobs_path=jobs_path,
        network=network, table_name=table_name,
    )
    return con.execute(
        f"SELECT x, y, gx, gy, activity FROM {table_name}"
    ).fetch_arrow_table()


def build_activity_density_4km(
    con: duckdb.DuckDBPyConnection,
    *,
    targets_table: str,
    activity_table: str,
    output_table: str,
    target_id: str,
    radius_m: int,
    spatial_cell_m: int,
) -> None:
    """Apply step 6's 4 km residents-plus-jobs density at target points."""
    identifiers = (targets_table, activity_table, output_table, target_id)
    if any(not identifier.isidentifier() for identifier in identifiers):
        raise ValueError("activity-density SQL identifiers must be simple names")
    if radius_m <= 0 or spatial_cell_m <= 0:
        raise ValueError("activity-density radius and grid size must be positive")
    spatial_cells = math.ceil(radius_m / spatial_cell_m)
    con.execute(
        f"""CREATE OR REPLACE TEMP TABLE {output_table} AS
        SELECT t.{target_id},
               ln(1 + greatest(
                   coalesce(sum(c.activity) FILTER (
                       WHERE (c.x - t.x) * (c.x - t.x)
                           + (c.y - t.y) * (c.y - t.y)
                             <= {radius_m} * {radius_m}
                   ), 0) / (pi() * ({radius_m} / 1000.0)
                             * ({radius_m} / 1000.0)),
                   0
               )) AS activity_density_4km_log
        FROM {targets_table} t
        LEFT JOIN {activity_table} c
          ON c.gx BETWEEN t.gx - {spatial_cells} AND t.gx + {spatial_cells}
         AND c.gy BETWEEN t.gy - {spatial_cells} AND t.gy + {spatial_cells}
        GROUP BY t.{target_id}"""
    )


def _build_fit_features(
    con: duckdb.DuckDBPyConnection,
    edges_path: Path,
    nodes_path: Path,
    origins_path: Path,
    jobs_path: Path,
    matched_paths: list[Path],
    segments: pa.Table,
    network: NetworkConfig,
    *,
    activity_table: str | None = None,
) -> pa.Table:
    """Build segment predictors; lengths/radii are metres and speeds km/h (8.1)."""
    fit = network.radar_speeds.fit
    oneway_yes_sql = ", ".join(_sql_text(value.lower()) for value in network.oneway_yes)
    reverse_sql = ", ".join(
        _sql_text(value.lower()) for value in network.oneway_reverse
    )
    spatial_cell_m = fit.spatial_index_cell_m
    near_radius_m, wide_radius_m = fit.activity_density_radii_m
    intersection_radius_m = fit.intersection_density_radius_m

    def limit_classes(column: str) -> str:
        return " ".join(
            "WHEN "
            + (
                f"{column} <= {upper!r}"
                if lower is None
                else f"{column} BETWEEN {lower!r} AND {upper!r}"
            )
            + f" THEN {_sql_text(label)}"
            for label, (lower, upper) in fit.speed_limit_classes_kmh.items()
        )

    activity_cells = math.ceil(near_radius_m / spatial_cell_m)
    parallel_cells = math.ceil(fit.dual_carriageway_match_distance_m / spatial_cell_m)
    fit_segments = segments.append_column("geom", segments["geometry_wkb"])
    con.register("fit_segments", fit_segments)
    con.execute(
        """CREATE OR REPLACE TEMP TABLE _fit_targets AS
        WITH measurements AS (SELECT * FROM read_parquet(?)),
        grouped AS (
            SELECT segment, count(*)::BIGINT AS measurement_count,
                   median(mesure)::DOUBLE AS observed_kmh,
                   mode(limite ORDER BY limite)::DOUBLE AS recorded_limit_kmh
            FROM measurements GROUP BY segment
        )
        SELECT g.*, avg((m.limite = g.recorded_limit_kmh)::INTEGER)::DOUBLE
                    AS recorded_limit_share
        FROM grouped g JOIN measurements m USING (segment)
        GROUP BY ALL""",
        [[str(path) for path in matched_paths]],
    )
    con.execute(
        """CREATE OR REPLACE TEMP TABLE _fit_base AS
        WITH matched AS (
            SELECT s.*, t.measurement_count, t.observed_kmh,
                   t.recorded_limit_kmh, t.recorded_limit_share,
                   ST_GeomFromWKB(s.geom) AS line,
                   ST_Centroid(ST_GeomFromWKB(s.geom)) AS center
            FROM _fit_targets t JOIN fit_segments s USING (segment)
            WHERE t.observed_kmh > 0 AND s.model_limit_kmh > 0
        ), located AS (
            SELECT *, ST_X(center) AS x, ST_Y(center) AS y
            FROM matched
        )
        SELECT *,
               floor(x / {spatial_cell_m})::BIGINT AS gx,
               floor(y / {spatial_cell_m})::BIGINT AS gy,
               floor(y / {tile_m})::BIGINT * 100000
                 + floor(x / {tile_m})::BIGINT AS tile_id,
               CASE {recorded_classes} ELSE 'other' END AS speed_limit_class,
               CASE {model_classes} ELSE 'other' END AS model_speed_limit_class,
               CASE WHEN ends_with(lower(coalesce(highway, '')), '_link')
                    THEN 1.0 ELSE 0.0 END AS link_indicator,
               try_cast(lanes AS DOUBLE) AS lanes_value,
               CASE WHEN try_cast(lanes AS DOUBLE) IS NULL
                    THEN 1.0 ELSE 0.0 END AS lanes_missing,
               CASE WHEN lower(trim(coalesce(CAST(oneway AS VARCHAR), '')))
                           IN ({oneway_values})
                       OR lower(trim(coalesce(CAST(oneway AS VARCHAR), '')))
                           IN ({reverse_values})
                    THEN 1.0 ELSE 0.0 END AS one_way,
               CASE WHEN is_urban THEN 'urban' ELSE 'rural' END AS context,
               CASE WHEN highway IN ({group_a}) THEN 'A'
                    WHEN highway IN ({group_b}) THEN 'B'
                    ELSE 'C' END AS group_name
        FROM located""".format(
            tile_m=fit.cv_tile_size_m,
            spatial_cell_m=spatial_cell_m,
            recorded_classes=limit_classes("recorded_limit_kmh"),
            model_classes=limit_classes("model_limit_kmh"),
            oneway_values=oneway_yes_sql,
            reverse_values=reverse_sql,
            group_a=", ".join(_sql_text(value) for value in fit.class_groups["A"]),
            group_b=", ".join(_sql_text(value) for value in fit.class_groups["B"]),
        )
    )
    con.execute(
        f"""CREATE OR REPLACE TEMP TABLE _fit_node_degrees AS
        SELECT to_node_id AS node_id, max(to_degree)::BIGINT AS degree
        FROM read_parquet('{_sql_path(edges_path)}')
        WHERE mode = 'car'
        GROUP BY to_node_id"""
    )
    con.execute(
        f"""CREATE OR REPLACE TEMP TABLE _fit_junctions AS
        SELECT n.node_id, n.x, n.y,
               floor(n.x / {spatial_cell_m})::BIGINT AS gx,
               floor(n.y / {spatial_cell_m})::BIGINT AS gy
        FROM read_parquet('{_sql_path(nodes_path)}') n
        JOIN _fit_node_degrees d USING (node_id)
        WHERE d.degree >= 3"""
    )
    build_intersection_density(
        con,
        targets_table="_fit_base",
        junctions_table="_fit_junctions",
        output_table="_fit_intersection_density",
        target_id="segment",
        radius_m=intersection_radius_m,
        grid_cell_m=spatial_cell_m,
    )
    if activity_table is None:
        activity_table = "_fit_activity_cells"
        _create_activity_cells(
            con, origins_path=origins_path, jobs_path=jobs_path,
            network=network, table_name=activity_table,
        )
    if not activity_table.isidentifier():
        raise ValueError("activity table name must be a simple identifier")
    build_activity_density_4km(
        con,
        targets_table="_fit_base",
        activity_table=activity_table,
        output_table="_fit_activity_density_4km",
        target_id="segment",
        radius_m=wide_radius_m,
        spatial_cell_m=spatial_cell_m,
    )
    con.execute(
        f"""CREATE OR REPLACE TEMP TABLE _fit_activity_density AS
        SELECT e.segment,
               coalesce(sum(c.activity) FILTER (
                   WHERE (c.x - e.x) * (c.x - e.x)
                       + (c.y - e.y) * (c.y - e.y)
                         <= {near_radius_m} * {near_radius_m}
               ), 0) / (pi() * ({near_radius_m} / 1000.0)
                         * ({near_radius_m} / 1000.0))
                   AS activity_density_400m,
               d.activity_density_4km_log
        FROM _fit_base e
        LEFT JOIN {activity_table} c
          ON c.gx BETWEEN e.gx - {activity_cells}
                       AND e.gx + {activity_cells}
         AND c.gy BETWEEN e.gy - {activity_cells}
                       AND e.gy + {activity_cells}
        LEFT JOIN _fit_activity_density_4km d USING (segment)
        GROUP BY e.segment, d.activity_density_4km_log"""
    )
    con.execute(
        """CREATE OR REPLACE TEMP TABLE _fit_way_positions AS
        SELECT way_id, segment_index, from_node_id, to_node_id, length_m,
               sum(length_m) OVER (
                   PARTITION BY way_id ORDER BY segment_index
                   ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
               ) AS end_m
        FROM fit_segments"""
    )
    con.execute(
        """CREATE OR REPLACE TEMP TABLE _fit_junction_positions AS
        SELECT way_id, end_m - length_m AS position_m
        FROM _fit_way_positions s
        JOIN _fit_node_degrees d ON d.node_id = s.from_node_id
        WHERE d.degree >= 3
        UNION
        SELECT way_id, end_m AS position_m
        FROM _fit_way_positions s
        JOIN _fit_node_degrees d ON d.node_id = s.to_node_id
        WHERE d.degree >= 3"""
    )
    con.execute(
        """CREATE OR REPLACE TEMP TABLE _fit_intersection_spacing AS
        SELECT e.segment,
               min(p.position_m) FILTER (
                   WHERE p.position_m > s.end_m - s.length_m / 2
               ) - max(p.position_m) FILTER (
                   WHERE p.position_m <= s.end_m - s.length_m / 2
               ) AS intersection_spacing_m
        FROM _fit_base e
        JOIN _fit_way_positions s
          ON s.way_id = e.way_id AND s.segment_index = e.segment_index
        LEFT JOIN _fit_junction_positions p ON p.way_id = s.way_id
        GROUP BY e.segment, s.end_m, s.length_m"""
    )
    oneway_values = ", ".join(
        _sql_text(value.lower())
        for value in (*network.oneway_yes, *network.oneway_reverse)
    )
    con.execute(
        f"""CREATE OR REPLACE TEMP TABLE _fit_oneway_segments AS
        WITH coordinates AS (
            SELECT segment, way_id,
                   lower(trim(CAST(oneway AS VARCHAR))) AS oneway,
                   ST_X(ST_Centroid(ST_GeomFromWKB(geom))) AS x,
                   ST_Y(ST_Centroid(ST_GeomFromWKB(geom))) AS y,
                   ST_X(ST_EndPoint(ST_GeomFromWKB(geom)))
                     - ST_X(ST_StartPoint(ST_GeomFromWKB(geom))) AS dx,
                   ST_Y(ST_EndPoint(ST_GeomFromWKB(geom)))
                     - ST_Y(ST_StartPoint(ST_GeomFromWKB(geom))) AS dy,
                   ST_Length(ST_GeomFromWKB(geom)) AS length_m
            FROM fit_segments
            WHERE lower(trim(coalesce(CAST(oneway AS VARCHAR), '')))
                  IN ({oneway_values})
        )
        SELECT *, floor(x / {spatial_cell_m})::BIGINT AS gx,
                  floor(y / {spatial_cell_m})::BIGINT AS gy,
                  CASE WHEN oneway IN ({reverse_sql})
                       THEN -dx / nullif(length_m, 0)
                       ELSE dx / nullif(length_m, 0) END AS ux,
                  CASE WHEN oneway IN ({reverse_sql})
                       THEN -dy / nullif(length_m, 0)
                       ELSE dy / nullif(length_m, 0) END AS uy
        FROM coordinates"""
    )
    con.execute(
        f"""CREATE OR REPLACE TEMP TABLE _fit_dual_carriageway AS
        SELECT e.segment,
               EXISTS (
                   SELECT 1 FROM _fit_oneway_segments p
                   WHERE p.way_id != e.way_id
                     AND p.gx BETWEEN e.gx - {parallel_cells}
                                   AND e.gx + {parallel_cells}
                     AND p.gy BETWEEN e.gy - {parallel_cells}
                                   AND e.gy + {parallel_cells}
                     AND (p.x - e.x) * (p.x - e.x)
                         + (p.y - e.y) * (p.y - e.y)
                           <= {fit.dual_carriageway_match_distance_m!r}
                              * {fit.dual_carriageway_match_distance_m!r}
                     AND p.ux * e.ux + p.uy * e.uy
                         <= {fit.dual_carriageway_parallel_cosine_threshold!r}
               ) AS dual_carriageway
        FROM _fit_oneway_segments e"""
    )
    result = con.execute(
        """SELECT b.segment, b.group_name,
                  coalesce(b.highway, '(unknown)') AS road_class,
                  b.speed_limit_class, b.model_speed_limit_class,
                  b.link_indicator, b.context, b.is_urban AS urban,
                  b.lanes_value, b.lanes_missing, b.one_way,
                  coalesce(d.dual_carriageway, false) AS dual_carriageway,
                  s.intersection_spacing_m,
                  coalesce(i.intersection_density_400m, 0)
                      AS intersection_density_400m,
                  ln(1 + greatest(a.activity_density_400m, 0))
                      AS activity_density_400m_log,
                  a.activity_density_4km_log,
                  abs(b.abs_mean_grade) AS mean_grade,
                  b.model_limit_kmh, b.recorded_limit_kmh, b.recorded_limit_share,
                  b.observed_kmh, b.measurement_count,
                  b.tile_id, b.geom
        FROM _fit_base b
        LEFT JOIN _fit_intersection_density i USING (segment)
        LEFT JOIN _fit_activity_density a USING (segment)
        LEFT JOIN _fit_intersection_spacing s USING (segment)
        LEFT JOIN _fit_dual_carriageway d USING (segment)
        ORDER BY b.segment"""
    ).to_arrow_table()
    if not len(result):
        raise ValueError("no radar-matched segments remain for speed fitting")
    geometries = shapely.from_wkb(result["geom"].to_pylist())
    coordinates, geometry_index = shapely.get_coordinates(geometries, return_index=True)
    curvature = np.zeros(len(result), dtype=np.float64)
    if len(coordinates) >= 3:
        same_line = (geometry_index[:-2] == geometry_index[1:-1]) & (
            geometry_index[1:-1] == geometry_index[2:]
        )
        dx = np.diff(coordinates[:, 0])
        dy = np.diff(coordinates[:, 1])
        cross = dx[:-1] * dy[1:] - dy[:-1] * dx[1:]
        dot = dx[:-1] * dx[1:] + dy[:-1] * dy[1:]
        angles = np.abs(np.arctan2(cross[same_line], dot[same_line]))
        np.add.at(curvature, geometry_index[1:-1][same_line], angles)
    lengths = np.asarray(
        con.execute(
            """SELECT s.length_m FROM fit_segments s
            JOIN _fit_targets t USING (segment)
            WHERE t.observed_kmh > 0 AND s.model_limit_kmh > 0
            ORDER BY s.segment"""
        )
        .to_arrow_table()["length_m"]
        .to_numpy()
    )
    if len(lengths) != len(curvature):
        raise ValueError("curvature and fit-feature rows are misaligned")
    curvature = curvature / np.maximum(lengths / 1000, 1e-12)
    result = result.drop(["geom"]).append_column("curvature", pa.array(curvature))
    return result


def _fit_data(table: pa.Table, group: str) -> dict[str, np.ndarray]:
    """Extract one class group's segment-level predictors and km/h targets (8.1)."""
    selected = table.filter(
        pa.array(np.asarray(table["group_name"].to_pylist()) == group)
    )
    data: dict[str, np.ndarray] = {
        "observed_kmh": np.asarray(
            selected["observed_kmh"].to_numpy(), dtype=np.float64
        ),
        "model_limit_kmh": np.asarray(
            selected["model_limit_kmh"].to_numpy(), dtype=np.float64
        ),
        "recorded_limit_kmh": np.asarray(
            selected["recorded_limit_kmh"].to_numpy(), dtype=np.float64
        ),
        "measurement_count": np.asarray(
            selected["measurement_count"].to_numpy(), dtype=np.float64
        ),
        "tile_id": np.asarray(selected["tile_id"].to_numpy(), dtype=np.int64),
        "speed_limit_class": np.asarray(
            selected["speed_limit_class"].to_pylist(), dtype=object
        ),
        "model_speed_limit_class": np.asarray(
            selected["model_speed_limit_class"].to_pylist(), dtype=object
        ),
        "road_class": np.asarray(selected["road_class"].to_pylist(), dtype=object),
        "context": np.asarray(selected["context"].to_pylist(), dtype=object),
        "lanes_value": np.asarray(
            selected["lanes_value"].to_numpy(zero_copy_only=False),
            dtype=np.float64,
        ),
        "lanes_missing": np.asarray(
            selected["lanes_missing"].to_numpy(zero_copy_only=False),
            dtype=np.float64,
        ),
    }
    for column in _NUMERIC_FEATURES:
        if column in data or column == "lanes":
            continue
        source = (
            "intersection_spacing_m" if column == "intersection_spacing_log" else column
        )
        values = selected[source].to_numpy(zero_copy_only=False)
        if pa.types.is_boolean(selected[source].type):
            values = np.asarray(values, dtype=np.float64)
        else:
            values = np.asarray(values, dtype=np.float64)
        if column == "intersection_spacing_log":
            values = np.log(np.maximum(values, 1e-12))
        data[column] = values
    return data


def _fit_all_groups(table: pa.Table, fit_config: RadarFitConfig) -> dict[str, Any]:
    """Fit consistent segments and compare B regimes on shared tiles (8.1)."""
    consistent = np.asarray(table["recorded_limit_share"].to_numpy()) >= (
        fit_config.min_recorded_limit_share
    )
    exclusions: list[dict[str, Any]] = []
    groups = np.asarray(table["group_name"].to_pylist())
    roads = np.asarray(table["road_class"].to_pylist())
    contexts = np.asarray(table["context"].to_pylist())
    measurements = np.asarray(table["measurement_count"].to_numpy())
    recorded = np.asarray(table["recorded_limit_kmh"].to_numpy())
    boundary = fit_config.group_b_regime_boundary_kmh
    regime_exclusions = {
        "B50": int(((groups == "B") & ~consistent & (recorded < boundary)).sum()),
        "B70+": int(((groups == "B") & ~consistent & (recorded >= boundary)).sum()),
    }
    for group in ("A", "B", "C"):
        for road, context in sorted(set(zip(roads, contexts))):
            mask = (
                (groups == group)
                & (roads == road)
                & (contexts == context)
                & ~consistent
            )
            if mask.any():
                exclusions.append(
                    {
                        "group": group,
                        "road_class": road,
                        "context": context,
                        "segments": int(mask.sum()),
                        "measurements": int(measurements[mask].sum()),
                    }
                )
    table = table.filter(pa.array(consistent))
    data_by_group = {group: _fit_data(table, group) for group in ("A", "B", "C")}
    counts = {group: len(data["observed_kmh"]) for group, data in data_by_group.items()}
    fitted: dict[str, Any] = {"groups": {}, "consistency_exclusions": exclusions}
    b_data = data_by_group["B"]
    tiles = np.unique(b_data["tile_id"])
    tile_folds = {int(tile): i % fit_config.cv_folds for i, tile in enumerate(tiles)}
    b_folds = np.asarray([tile_folds[int(tile)] for tile in b_data["tile_id"]])
    masks = {
        "B50": b_data["recorded_limit_kmh"] < boundary,
        "B70+": b_data["recorded_limit_kmh"] >= boundary,
    }
    for group in ("A", "B", "B50", "B70+"):
        if group in masks:
            mask = masks[group]
            data = {name: values[mask] for name, values in b_data.items()}
            folds = b_folds[mask]
        else:
            data = data_by_group[group]
            folds = b_folds if group == "B" else None
        n = len(data["observed_kmh"])
        if n < fit_config.min_training_segments:
            fitted["groups"][group] = {"status": "factor_one", "segments": n}
        else:
            fitted["groups"][group] = _forward_select(data, fit_config, folds)
    fitted["groups"]["C"] = {"status": "diagnostic_only", "segments": counts["C"]}
    for group in ("A", "B", "C"):
        fitted["groups"][group]["excluded_inconsistent_segments"] = sum(
            row["segments"] for row in exclusions if row["group"] == group
        )
    for group in ("B50", "B70+"):
        fitted["groups"][group]["excluded_inconsistent_segments"] = (
            regime_exclusions[group]
        )
    fitted["group_b_regime_boundary_kmh"] = boundary
    fitted["group_b_comparison"] = _compare_b_regimes(
        b_data, b_folds, masks, fitted["groups"], fit_config
    )
    return fitted


def _compare_b_regimes(
    data: dict[str, np.ndarray],
    folds: np.ndarray,
    masks: dict[str, np.ndarray],
    models: dict[str, Any],
    fit_config: RadarFitConfig,
) -> list[dict[str, Any]]:
    """Compare recorded and applied predictions on identical B tile folds (8.1)."""
    observed = data["observed_kmh"]
    weights = np.minimum(data["measurement_count"], fit_config.measurement_weight_cap)

    def predictions(subset: dict[str, np.ndarray], subset_folds: np.ndarray,
                    model: dict[str, Any]) -> np.ndarray:
        if model["status"] == "factor_one":
            return subset["recorded_limit_kmh"].copy()
        _, result = _predict_cv(
            tuple(model["selected_features"]),
            subset,
            np.log(subset["observed_kmh"] / subset["recorded_limit_kmh"]),
            subset["recorded_limit_kmh"],
            subset["observed_kmh"],
            np.minimum(subset["measurement_count"], fit_config.measurement_weight_cap),
            subset_folds,
        )
        return result

    if not len(observed):
        return []
    baseline = predictions(data, folds, models["B"])
    split = np.full(len(observed), np.nan)
    for regime, mask in masks.items():
        if mask.any():
            subset = {name: values[mask] for name, values in data.items()}
            split[mask] = predictions(subset, folds[mask], models[regime])
    model_data = {**data, "speed_limit_class": data["model_speed_limit_class"]}
    model_limits = data["model_limit_kmh"]
    if models["B"]["status"] == "factor_one":
        model_baseline = model_limits.copy()
    else:
        _, model_baseline = _predict_cv(
            tuple(models["B"]["selected_features"]), data,
            np.log(observed / data["recorded_limit_kmh"]), model_limits,
            observed, weights, folds, model_data,
        )
    model_split = np.full(len(observed), np.nan)
    boundary = fit_config.group_b_regime_boundary_kmh
    model_masks = {"B50": model_limits < boundary, "B70+": model_limits >= boundary}
    for regime, test_mask in model_masks.items():
        model = models[regime]
        if model["status"] == "factor_one":
            model_split[test_mask] = model_limits[test_mask]
            continue
        for fold in np.unique(folds):
            train = np.flatnonzero(masks[regime] & (folds != fold))
            test = np.flatnonzero(test_mask & (folds == fold))
            if not len(test):
                continue
            if not len(train):
                raise ValueError(f"{regime} has no training data in fold {fold}")
            matrices = _feature_matrix(
                tuple(model["selected_features"]),
                data, train, test, weights, model_data,
            )
            if matrices is None:
                raise ValueError(f"{regime} is not estimable in held-out fold {fold}")
            train_matrix, test_matrix, _ = matrices
            response = np.log(
                observed[train] / data["recorded_limit_kmh"][train]
            )
            coefficients = _fit_coefficients(train_matrix, response, weights[train])
            model_split[test] = model_limits[test] * np.exp(test_matrix @ coefficients)

    if not all(np.isfinite(values).all() for values in (
        baseline, split, model_baseline, model_split
    )):
        raise ValueError("Group B held-out predictions are incomplete")
    rows = []
    for basis, basis_masks, single, regime_predictions in (
        ("recorded", masks, baseline, split),
        ("model", model_masks, model_baseline, model_split),
    ):
        for regime, mask in basis_masks.items():
            for dimension in ("overall", "road_class", "context"):
                values = (
                    ["all"]
                    if dimension == "overall"
                    else sorted(set(data[dimension][mask]))
                )
                for value in values:
                    selected = mask.copy()
                    if dimension != "overall":
                        selected &= data[dimension] == value
                    selected &= np.isfinite(single) & np.isfinite(regime_predictions)
                    if not selected.any():
                        continue
                    rows.append({
                        "basis": basis,
                        "regime": regime,
                        "dimension": dimension,
                        "value": str(value),
                        "segments": int(selected.sum()),
                        "single_error_percent": _weighted_median(
                            100 * np.abs(single[selected] - observed[selected])
                            / observed[selected], weights[selected]
                        ),
                        "regime_error_percent": _weighted_median(
                            100
                            * np.abs(regime_predictions[selected] - observed[selected])
                            / observed[selected], weights[selected]
                        ),
                    })
    return rows


def run_fit(
    con: duckdb.DuckDBPyConnection,
    *,
    edges_path: Path,
    nodes_path: Path,
    costs_path: Path,
    origins_path: Path,
    jobs_path: Path,
    matched_paths: list[Path],
    segments: pa.Table,
    network: NetworkConfig,
    output_directory: Path,
) -> dict[str, Any]:
    """Build cached 8.1 features and fit km/h speeds without exporting rows."""
    output_directory.mkdir(parents=True, exist_ok=True)
    state = network.radar_speeds.state
    features_path = output_directory / f"radar_fit_features_{state}.parquet"
    features_checkpoint = output_directory / f"radar_fit_features_{state}.json"
    fit_path = output_directory / f"free_flow_fit_{state}.json"
    fit_checkpoint = output_directory / f"free_flow_fit_{state}.checkpoint.json"
    logic_digest = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    inputs = {
        "edges": _file_signature(edges_path),
        "nodes": _file_signature(nodes_path),
        "costs": _file_signature(costs_path),
        "origins": _file_signature(origins_path),
        "jobs": _file_signature(jobs_path),
        "matched": [_file_signature(path) for path in matched_paths],
        "logic_sha256": logic_digest,
        "fit_config": network.radar_speeds.fit.model_dump(mode="json"),
        "car_config": network.car_speed.model_dump(mode="json"),
        "oneway_yes": list(network.oneway_yes),
        "oneway_reverse": list(network.oneway_reverse),
    }
    if _checkpoint_matches(features_checkpoint, inputs, features_path):
        logger.info("reusing radar fit features %s", features_path)
        features = pq.read_table(features_path)
    else:
        logger.info("building radar fit features from restricted grids")
        features = _build_fit_features(
            con,
            edges_path,
            nodes_path,
            origins_path,
            jobs_path,
            matched_paths,
            segments,
            network,
        )
        temporary = features_path.with_name(features_path.stem + ".tmp.parquet")
        try:
            pq.write_table(features, temporary)
            replace_with_retry(temporary, features_path)
        finally:
            temporary.unlink(missing_ok=True)
        _save_checkpoint(features_checkpoint, inputs, features_path)
    fit_inputs = {
        "features": _file_signature(features_path),
        "logic_sha256": logic_digest,
        "fit_config": network.radar_speeds.fit.model_dump(mode="json"),
    }
    if _checkpoint_matches(fit_checkpoint, fit_inputs, fit_path):
        logger.info("reusing free-flow fit %s", fit_path)
        return json.loads(fit_path.read_text(encoding="utf-8"))
    fitted = _fit_all_groups(features, network.radar_speeds.fit)
    fitted["class_groups"] = network.radar_speeds.fit.class_groups
    fitted["candidate_features"] = list(_CANDIDATES)
    fitted["fit_estimator"] = (
        "measurement-weighted least squares of log(observed speed / recorded limit)"
    )
    fitted["minimum_training_segments"] = network.radar_speeds.fit.min_training_segments
    fitted["validation"] = {
        "cv_folds": network.radar_speeds.fit.cv_folds,
        "cv_tile_size_m": network.radar_speeds.fit.cv_tile_size_m,
        "measurement_weight_cap": network.radar_speeds.fit.measurement_weight_cap,
        "min_recorded_limit_share": (network.radar_speeds.fit.min_recorded_limit_share),
        "min_error_reduction_percentage_points": (
            network.radar_speeds.fit.min_error_reduction_percentage_points
        ),
    }
    fitted["decision"] = (
        "apply fitted A and B-regime coefficients; undersized models use factor one"
    )
    temporary_json = fit_path.with_suffix(".tmp.json")
    try:
        temporary_json.write_text(
            json.dumps(fitted, indent=2, sort_keys=True, allow_nan=False),
            encoding="utf-8",
        )
        replace_with_retry(temporary_json, fit_path)
    finally:
        temporary_json.unlink(missing_ok=True)
    _save_checkpoint(fit_checkpoint, fit_inputs, fit_path)
    return fitted
