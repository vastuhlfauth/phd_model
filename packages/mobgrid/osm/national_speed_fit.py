"""Pool area radar features and fit national free-flow speeds (section 8.1)."""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import math
import time as clock
from datetime import date, time
from pathlib import Path
from typing import Any

import duckdb
import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq
import shapely
from common.areas import area_name, metropolitan_departments
from common.duckdb_io import open_connection
from common.fileio import replace_with_retry

from mobgrid.osm import radar_speeds, speed_fit
from mobgrid.osm.config import NetworkConfig, RadarFitConfig, load_network_config
from mobgrid.osm.costs import _checkpoint_matches, _file_signature, _save_checkpoint
from mobgrid.osm.speeds import _sql_text

logger = logging.getLogger(__name__)


def discover_fit_inputs(
    connection: duckdb.DuckDBPyConnection,
    directory: Path,
    *,
    owners: Path,
    state: int,
    network: NetworkConfig,
    departments: tuple[str, ...],
) -> tuple[dict[str, Path], list[Path]]:
    """Validate every area's checkpointed section 8.1 match and feature inputs."""
    if not owners.is_file():
        raise FileNotFoundError(owners)
    if not departments or len(set(departments)) != len(departments):
        raise ValueError("distinct departments are required")
    feature_paths: dict[str, Path] = {}
    match_paths: list[Path] = []
    activity_inputs: list[dict[str, Any]] | None = None
    for department in departments:
        area = directory / area_name(department)
        matches = area / "matches.parquet"
        marker = matches.with_suffix(".checkpoint.json")
        if not matches.is_file() or not marker.is_file():
            raise FileNotFoundError(f"missing radar matches or checkpoint: {matches}")
        signature = json.loads(marker.read_text(encoding="utf-8"))["signature"]
        if (
            not _checkpoint_matches(marker, signature, matches)
            or signature.get("department") != department
            or signature.get("state") != state
            or signature.get("network") != network.model_dump(mode="json")
            or len(signature.get("inputs", [])) != 7
            or signature["inputs"][0] != _file_signature(owners)
        ):
            raise ValueError(f"stale area radar checkpoint: {marker}")
        for item in signature["inputs"]:
            path = Path(item["path"])
            if not path.is_file() or _file_signature(path) != item:
                raise ValueError(f"stale area radar input: {path}")
        if activity_inputs is None:
            activity_inputs = signature["inputs"][-2:]
        elif signature["inputs"][-2:] != activity_inputs:
            raise ValueError("area radar inputs use different national activity tables")
        eligible = connection.execute("""
            SELECT count(*) FROM (
                SELECT segment FROM read_parquet(?) WHERE segment IS NOT NULL
                GROUP BY segment HAVING median(mesure) > 0
            )
        """, [str(matches)]).fetchone()[0]
        if eligible:
            features = area / "features.parquet"
            feature_marker = features.with_suffix(".checkpoint.json")
            expected = {**signature, "matches": _file_signature(matches)}
            if not _checkpoint_matches(feature_marker, expected, features):
                raise ValueError(f"missing or stale area radar features: {features}")
            feature_paths[department] = features
        match_paths.append(matches)
    if activity_inputs is None:
        raise ValueError("no national activity inputs")
    for item in activity_inputs:
        rows = connection.execute(
            "SELECT DISTINCT department FROM read_parquet(?)", [item["path"]]
        ).fetchall()
        if {row[0] for row in rows} != set(departments):
            raise ValueError(f"national activity department coverage is incomplete: "
                             f"{item['path']}")
    return feature_paths, match_paths


def prepare_radar_csv(
    connection: duckdb.DuckDBPyConnection,
    csv: Path,
    output: Path,
    *,
    source_id: str,
    delimiter: str,
    periods: tuple[tuple[time, time], ...],
    bounds: tuple[float, float, float, float],
) -> int:
    """Stream pilot-filtered radar observations to EPSG:3035 Parquet (8.1)."""
    if not csv.is_file():
        raise FileNotFoundError(csv)
    if output.exists():
        raise FileExistsError(output)
    query, params = radar_speeds._measurement_query(
        connection, csv, delimiter, periods, bounds
    )
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_suffix(".tmp.parquet")
    if temporary.exists():
        raise FileExistsError(temporary)
    try:
        connection.execute(f"""
            COPY (
                SELECT {_sql_text(source_id)} AS source_id,
                       point_id, year, mesure, limite,
                       ST_X(p) AS x, ST_Y(p) AS y
                FROM (
                    SELECT *, ST_Transform(ST_Point(lon, lat),
                        'EPSG:4326', 'EPSG:3035', always_xy := true) AS p
                    FROM ({query})
                )
            ) TO {_sql_text(str(temporary))} (FORMAT PARQUET, COMPRESSION ZSTD)
        """, params)
        count = connection.execute(
            "SELECT count(*) FROM read_parquet(?)", [str(temporary)]
        ).fetchone()[0]
        replace_with_retry(temporary, output)
    finally:
        temporary.unlink(missing_ok=True)
    return int(count)


def assign_measurement_owners(
    connection: duckdb.DuckDBPyConnection,
    points: Path,
    cores: Path,
    output: Path,
) -> dict[str, int]:
    """Assign EPSG:3035 measurement points to exact département cores (8.1).

    Source and point IDs identify observations. Points outside all cores remain
    in the output with a null department; shared boundaries use the first code.
    """
    for path in (points, cores):
        if not path.is_file():
            raise FileNotFoundError(path)
    if output.exists():
        raise FileExistsError(output)
    invalid, duplicates = connection.execute("""
        SELECT count(*) FILTER (
                   WHERE source_id IS NULL OR point_id IS NULL OR x IS NULL OR y IS NULL
                      OR NOT isfinite(x) OR NOT isfinite(y)),
               count(*) - count(DISTINCT (source_id, point_id))
        FROM read_parquet(?)
    """, [str(points)]).fetchone()
    if invalid or duplicates:
        raise ValueError(
            "invalid or duplicate radar measurement identifiers or coordinates"
        )
    invalid_cores = connection.execute("""
        SELECT count(*) - count(DISTINCT department)
             + count(*) FILTER (WHERE department IS NULL OR geometry_wkb IS NULL)
        FROM read_parquet(?)
    """, [str(cores)]).fetchone()[0]
    if invalid_cores:
        raise ValueError("invalid or duplicate department cores")
    connection.execute("""
        CREATE OR REPLACE TEMP TABLE _radar_owner_cores AS
        SELECT department, ST_GeomFromWKB(geometry_wkb) AS geom
        FROM read_parquet(?)
    """, [str(cores)])
    if not connection.execute("SELECT count(*) FROM _radar_owner_cores").fetchone()[0]:
        raise ValueError("no department cores")
    connection.execute("""
        CREATE OR REPLACE TEMP TABLE _radar_owners AS
        SELECT p.*, c.department
        FROM read_parquet(?) p
        LEFT JOIN _radar_owner_cores c
            ON ST_Covers(c.geom, ST_Point(p.x, p.y))
        QUALIFY row_number() OVER (
            PARTITION BY p.source_id, p.point_id ORDER BY c.department
        ) = 1
    """, [str(points)])
    counts = connection.execute("""
        SELECT count(*) FILTER (WHERE department IS NOT NULL),
               count(*) FILTER (WHERE department IS NULL)
        FROM _radar_owners
    """).fetchone()
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_suffix(".tmp.parquet")
    if temporary.exists():
        raise FileExistsError(temporary)
    try:
        connection.execute(
            "COPY _radar_owners TO ? (FORMAT PARQUET, COMPRESSION ZSTD)",
            [str(temporary)],
        )
        replace_with_retry(temporary, output)
    finally:
        temporary.unlink(missing_ok=True)
    return {"owned": int(counts[0]), "outside": int(counts[1])}


def match_owned_measurements(
    points: pa.Table,
    segments: pa.Table,
    geometries: np.ndarray,
    *,
    department: str,
    distance_m: float,
    prefer_if_nearest: tuple[str, ...],
    preferred_classes: tuple[str, ...],
) -> pa.Table:
    """Match one core's points to its complete halo network in metres (8.1)."""
    if any(value != department for value in points["department"].to_pylist()):
        raise ValueError("radar points include another department")
    if len(segments) != len(geometries):
        raise ValueError("segment and geometry counts differ")
    if distance_m <= 0 or not math.isfinite(distance_m):
        raise ValueError("match distance must be finite and positive")
    if len(segments):
        lengths = pc.list_value_length(segments["edge_keys"])
        if pc.any(pc.fill_null(pc.equal(lengths, 0), True)).as_py():
            raise ValueError("physical segment without edge keys")
    positions = shapely.points(points["x"].to_numpy(), points["y"].to_numpy())
    matched = radar_speeds.match_points(
        geometries, positions, distance_m,
        highways=np.asarray(segments["highway"].to_pylist(), dtype=object),
        prefer_if_nearest=prefer_if_nearest, preferred_classes=preferred_classes,
    )
    found = pa.array(matched >= 0)
    if len(segments):
        indices = pa.array(np.maximum(matched, 0))
        ids = pc.take(segments["segment"], indices)
        keys = pc.list_element(pc.take(segments["edge_keys"], indices), 0)
        ids = pc.if_else(found, ids, pa.scalar(None, type=ids.type))
        keys = pc.if_else(found, keys, pa.scalar(None, type=keys.type))
    else:
        ids = pa.nulls(len(points), type=pa.int64())
        keys = pa.nulls(len(points), type=pa.string())
    return points.append_column("segment", ids).append_column("edge_key", keys)


def summarize_owned_matches(
    connection: duckdb.DuckDBPyConnection, paths: list[Path], owners: Path
) -> list[dict[str, Any]]:
    """Reconcile owned and matched observations and reject duplicates (8.1)."""
    if not paths:
        raise ValueError("no radar match files")
    paths_sql = ", ".join(_sql_text(str(path.resolve())) for path in paths)
    connection.execute(f"""
        CREATE OR REPLACE TEMP VIEW _national_radar_matches AS
        SELECT * FROM read_parquet([{paths_sql}])
    """)
    invalid, duplicates = connection.execute("""
        SELECT count(*) FILTER (
                   WHERE source_id IS NULL OR point_id IS NULL OR department IS NULL
                      OR (segment IS NULL) != (edge_key IS NULL)),
               count(*) - count(DISTINCT (source_id, point_id))
        FROM _national_radar_matches
    """).fetchone()
    if invalid or duplicates:
        raise ValueError(
            f"radar matches contain {invalid} invalid and {duplicates} duplicate points"
        )
    discrepancy = connection.execute("""
        WITH owners AS (
            SELECT source_id, point_id, department FROM read_parquet(?)
            WHERE department IS NOT NULL
        )
        SELECT count(*) FROM owners o
        FULL OUTER JOIN _national_radar_matches m USING (source_id, point_id)
        WHERE o.department IS DISTINCT FROM m.department
    """, [str(owners)]).fetchone()[0]
    if discrepancy:
        raise ValueError(
            f"{discrepancy} missing, extra or incorrectly owned radar matches"
        )
    return [
        {"department": department, "owned": int(owned), "matched": int(matched)}
        for department, owned, matched in connection.execute("""
            SELECT department, count(*), count(edge_key)
            FROM _national_radar_matches GROUP BY department ORDER BY department
        """).fetchall()
    ]


def aggregate_national_targets(
    connection: duckdb.DuckDBPyConnection, paths: list[Path]
) -> pa.Table:
    """Pool observations by directed edge key before computing 8.1 targets."""
    if not paths:
        raise ValueError("no radar match files")
    return connection.execute("""
        WITH matched AS (
            SELECT edge_key, mesure, limite FROM read_parquet(?)
            WHERE edge_key IS NOT NULL
        ), grouped AS (
            SELECT edge_key, count(*)::BIGINT AS measurement_count,
                   median(mesure)::DOUBLE AS observed_kmh,
                   mode(limite ORDER BY limite)::DOUBLE AS recorded_limit_kmh
            FROM matched GROUP BY edge_key
        )
        SELECT g.*, avg((m.limite = g.recorded_limit_kmh)::INTEGER)::DOUBLE
                    AS recorded_limit_share
        FROM grouped g JOIN matched m USING (edge_key)
        GROUP BY ALL ORDER BY edge_key
    """, [[str(path) for path in paths]]).to_arrow_table()


def assemble_cross_owner_features(
    connection: duckdb.DuckDBPyConnection,
    areas: dict[str, pa.Table],
    targets: pa.Table,
    fit: RadarFitConfig,
    *,
    comparison_department: str,
    tolerance: float,
    comparison_keys: pa.Array | pa.ChunkedArray | None = None,
) -> dict[str, pa.Table]:
    """Pool targets once per edge after checking shared halo predictors (8.1)."""
    if not areas or not math.isfinite(tolerance) or tolerance < 0:
        raise ValueError("invalid feature areas or comparison tolerance")
    tables = []
    for department, table in sorted(areas.items()):
        if "edge_key" not in table.column_names or "_owner" in table.column_names:
            raise ValueError("area features require edge keys and no _owner column")
        tables.append(table.append_column(
            "_owner", pa.array([department] * len(table), type=pa.string())
        ))
    combined = pa.concat_tables(tables)
    if combined["edge_key"].null_count or targets["edge_key"].null_count:
        raise ValueError("null national edge key")
    if pc.count_distinct(targets["edge_key"]).as_py() != len(targets):
        raise ValueError("duplicate national edge target")
    connection.register("_national_area_features", combined)
    connection.register("_national_targets", targets)
    duplicates = connection.execute("""
        SELECT count(*) - count(DISTINCT (_owner, edge_key))
        FROM _national_area_features
    """).fetchone()[0]
    if duplicates:
        raise ValueError("duplicate area feature edge")
    comparison_sql = "false"
    if comparison_keys is not None:
        if comparison_keys.null_count:
            raise ValueError("null comparison edge key")
        connection.register(
            "_national_comparison_keys", pa.table({"edge_key": comparison_keys})
        )
        comparison_sql = (
            "edge_key IN (SELECT edge_key FROM _national_comparison_keys)"
        )
    connection.execute(f"""
        CREATE OR REPLACE TEMP TABLE _national_feature_representatives AS
        SELECT *, (bool_or(_owner = ?) OVER (PARTITION BY edge_key)
                   OR {comparison_sql}) AS comparison_member
        FROM _national_area_features
        QUALIFY row_number() OVER (PARTITION BY edge_key ORDER BY _owner) = 1
    """, [comparison_department])
    target_columns = {
        "segment", "edge_key", "_owner", "speed_limit_class", "measurement_count",
        "observed_kmh", "recorded_limit_kmh", "recorded_limit_share",
    }
    checks = []
    for field in combined.schema:
        name = field.name
        if name in target_columns:
            continue
        if not name.isidentifier():
            raise ValueError(f"invalid feature column: {name}")
        if pa.types.is_floating(field.type):
            checks.append(
                f"((a.{name} IS NULL) != (b.{name} IS NULL) OR "
                f"(a.{name} IS NOT NULL AND b.{name} IS NOT NULL AND "
                f"(NOT isfinite(a.{name}) OR NOT isfinite(b.{name}) OR "
                f"abs(a.{name} - b.{name}) > {tolerance!r} * "
                f"greatest(1.0, abs(b.{name})))))"
            )
        else:
            checks.append(f"a.{name} IS DISTINCT FROM b.{name}")
    if checks:
        mismatch = connection.execute(f"""
            SELECT count(*) FROM _national_area_features a
            JOIN _national_feature_representatives b USING (edge_key)
            WHERE {" OR ".join(checks)}
        """).fetchone()[0]
        if mismatch:
            raise ValueError(f"{mismatch} cross-owner feature rows disagree")
    missing = connection.execute("""
        SELECT count(*) FROM _national_feature_representatives f
        FULL OUTER JOIN _national_targets t USING (edge_key)
        WHERE (f.edge_key IS NULL AND t.observed_kmh > 0) OR t.edge_key IS NULL
    """).fetchone()[0]
    if missing:
        raise ValueError(f"{missing} national edges lack features or targets")
    classes = " ".join(
        "WHEN "
        + (
            f"t.recorded_limit_kmh <= {upper!r}"
            if lower is None
            else f"t.recorded_limit_kmh BETWEEN {lower!r} AND {upper!r}"
        )
        + f" THEN {_sql_text(label)}"
        for label, (lower, upper) in fit.speed_limit_classes_kmh.items()
    )
    result = connection.execute(f"""
        SELECT f.* EXCLUDE (speed_limit_class, measurement_count, observed_kmh,
                            recorded_limit_kmh, recorded_limit_share),
               CASE {classes} ELSE 'other' END AS speed_limit_class,
               t.measurement_count, t.observed_kmh, t.recorded_limit_kmh,
               t.recorded_limit_share
        FROM _national_feature_representatives f
        JOIN _national_targets t USING (edge_key)
        WHERE t.observed_kmh > 0
    """).to_arrow_table()
    owners = result["_owner"]
    return {
        department: result.filter(pc.equal(owners, department)).drop(["_owner"])
        for department in sorted(areas)
    }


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
            replace_with_retry(path, output)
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
        comparison = (
            np.asarray(group_table["comparison_member"].to_numpy(), dtype=bool)
            if "comparison_member" in group_table.column_names
            else np.asarray(group_table["department"].to_pylist()) == department_code
        )
        tiles = np.unique(data["tile_id"])
        folds_by_tile = {int(tile): i % fit.cv_folds for i, tile in enumerate(tiles)}
        folds = np.asarray([folds_by_tile[int(tile)] for tile in data["tile_id"]])
        selected = np.ones(len(comparison), dtype=bool)
        if group == "B50":
            selected = data["recorded_limit_kmh"] < fit.group_b_regime_boundary_kmh
        elif group == "B70+":
            selected = data["recorded_limit_kmh"] >= fit.group_b_regime_boundary_kmh
        group_data = {key: value[selected] for key, value in data.items()}
        group_folds = folds[selected]
        gironde = comparison[selected]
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
    comparison = (
        np.asarray(b_table["comparison_member"].to_numpy(), dtype=bool)
        if "comparison_member" in b_table.column_names
        else np.asarray(b_table["department"].to_pylist()) == department_code
    )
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
        target = test & comparison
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
    areas: dict[str, pa.Table],
    fit: RadarFitConfig,
    *,
    comparison_department: str,
    comparison_features: pa.Table | None = None,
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
    if "edge_key" not in pooled.column_names:
        raise ValueError("national radar features require edge keys")
    keys = pooled["edge_key"]
    if keys.null_count or pc.count_distinct(keys).as_py() != len(keys):
        raise ValueError("null or duplicate national edge key")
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
        "gironde_model": speed_fit._fit_all_groups(
            areas[comparison_department]
            if comparison_features is None else comparison_features,
            fit,
        ),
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
    if "match_counts" in result:
        lines += [
            "", "## Owned and matched observations", "",
            "| Department | Owned | Matched | Unmatched |",
            "|---|---:|---:|---:|",
        ]
        for row in result["match_counts"]:
            lines.append(
                f"| {row['department']} | {count(row['owned'])} | "
                f"{count(row['matched'])} | {count(row['owned'] - row['matched'])} |"
            )
        lines += ["", "Duplicate source/point identifiers are rejected before fitting."]
    lines += ["", "## National and Gironde fits", ""]
    if gironde is None:
        gironde = result.get("gironde_model")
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


def main(argv: list[str] | None = None) -> int:
    """Fit one state from prepared area features, owned points and matches (8.1)."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=int, required=True)
    parser.add_argument("--network-config", type=Path, required=True)
    parser.add_argument("--features", nargs="+", metavar="DEPT=PATH")
    parser.add_argument("--matches", nargs="+", type=Path)
    parser.add_argument(
        "--area-directory", type=Path,
        help="discover and validate all department radar outputs under this directory",
    )
    parser.add_argument("--owners", type=Path, required=True)
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--log-directory", type=Path, required=True)
    args = parser.parse_args(argv)
    network = load_network_config(args.network_config)
    if args.state not in network.states:
        raise ValueError(f"unsupported state {args.state}")
    feature_paths: dict[str, Path] = {}
    if args.area_directory is not None:
        if args.features or args.matches:
            parser.error(
                "--area-directory cannot be combined with --features or --matches"
            )
        with open_connection() as connection:
            feature_paths, args.matches = discover_fit_inputs(
                connection, args.area_directory, owners=args.owners, state=args.state,
                network=network, departments=metropolitan_departments(),
            )
    else:
        if not args.features or not args.matches:
            parser.error("provide --area-directory or both --features and --matches")
        for item in args.features:
            department, separator, path = item.partition("=")
            if (
                not separator or not department or not path
                or department in feature_paths
            ):
                raise ValueError(
                    f"invalid or duplicate department feature argument: {item}"
                )
            feature_paths[department] = Path(path)
    comparison = network.radar_speeds.department
    if comparison not in feature_paths:
        raise ValueError("Gironde comparison features are missing")
    inputs = [*feature_paths.values(), *args.matches, args.owners, args.network_config]
    if any(not path.is_file() for path in inputs):
        raise FileNotFoundError("missing national radar input: " + ", ".join(
            str(path) for path in inputs if not path.is_file()
        ))
    if len({args.model.resolve(), args.report.resolve()}) != 2 or any(
        target.resolve() == source.resolve()
        for target in (args.model, args.report) for source in inputs
    ):
        raise ValueError("outputs must be distinct from each other and all inputs")
    signature = {
        "state": args.state,
        "features": {key: _file_signature(path) for key, path in feature_paths.items()},
        "matches": [_file_signature(path) for path in args.matches],
        "owners": _file_signature(args.owners),
        "network": _file_signature(args.network_config),
        "logic": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "fitter": hashlib.sha256(Path(speed_fit.__file__).read_bytes()).hexdigest(),
    }
    args.log_directory.mkdir(parents=True, exist_ok=True)
    task = f"national_radar_fit_{args.state}"
    log_path = args.log_directory / f"{date.today()}_{task}.log"
    summary = args.log_directory / f"{date.today()}_{task}_summary.md"
    handler = logging.FileHandler(log_path, encoding="utf-8")
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    start = clock.monotonic()
    try:
        model_checkpoint = args.model.with_suffix(".checkpoint.json")
        report_checkpoint = args.report.with_suffix(".checkpoint.json")
        if (
            _checkpoint_matches(model_checkpoint, signature, args.model)
            and _checkpoint_matches(report_checkpoint, signature, args.report)
        ):
            status = "reused"
        else:
            with open_connection() as connection:
                areas = {
                    key: pq.read_table(path) for key, path in feature_paths.items()
                }
                counts = summarize_owned_matches(connection, args.matches, args.owners)
                targets = aggregate_national_targets(connection, args.matches)
                comparison_keys = connection.execute("""
                    SELECT DISTINCT edge_key FROM _national_radar_matches
                    WHERE department = ? AND edge_key IS NOT NULL
                """, [comparison]).to_arrow_table()["edge_key"]
                pooled = assemble_cross_owner_features(
                    connection, areas, targets, network.radar_speeds.fit,
                    comparison_department=comparison,
                    tolerance=network.speed_features.comparison_tolerance,
                    comparison_keys=comparison_keys,
                )
                result = fit_national_features(
                    pooled, network.radar_speeds.fit,
                    comparison_department=comparison,
                    comparison_features=areas[comparison],
                )
                result["match_counts"] = counts
                result["model"]["match_summary"] = counts
            text = render_report(
                result, None, threshold=network.radar_speeds.report_suppression_count
            )
            text = text.replace(
                "# National free-flow speed fit",
                f"# National free-flow speed fit: {args.state}", 1,
            )
            for path, content in (
                (args.model, json.dumps(result["model"], indent=2, allow_nan=False)),
                (args.report, text),
            ):
                path.parent.mkdir(parents=True, exist_ok=True)
                temporary = path.with_name(path.name + ".tmp")
                try:
                    temporary.write_text(content, encoding="utf-8")
                    replace_with_retry(temporary, path)
                finally:
                    temporary.unlink(missing_ok=True)
            _save_checkpoint(model_checkpoint, signature, args.model)
            _save_checkpoint(report_checkpoint, signature, args.report)
            status = "completed"
        model = json.loads(args.model.read_text(encoding="utf-8"))
        match_summary = model["match_summary"]
        summary.write_text(
            f"# National radar fit {args.state}\n\nStatus: {status}\n\n"
            f"Inputs: {', '.join(str(path) for path in inputs)}\n\n"
            f"Owned observations: {sum(row['owned'] for row in match_summary)}\n\n"
            f"Matched observations: {sum(row['matched'] for row in match_summary)}\n\n"
            f"Elapsed: {clock.monotonic() - start:.1f} s\n\n"
            "Warnings: unmatched owned observations remain in the report.\n\n"
            f"Outputs: {args.model}, {args.report}\n", encoding="utf-8"
        )
        return 0
    except Exception:
        logger.exception("national radar fit failed")
        summary.write_text(f"# National radar fit\n\nFailed; see {log_path}.\n",
                           encoding="utf-8")
        raise
    finally:
        logger.removeHandler(handler)
        handler.close()


if __name__ == "__main__":
    raise SystemExit(main())
