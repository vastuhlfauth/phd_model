"""Compare saved and rebuilt 2021 pilot costs and downstream products."""

from __future__ import annotations

import argparse
import math
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import TypedDict

import duckdb
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
from common.config import load_pilot_config
from common.fileio import replace_with_retry

from mobgrid.energy.rates import load_energy_config
from mobgrid.od.config import OdConfig, load_od_config
from mobgrid.osm.config import NetworkConfig, load_network_config

_PERIODS = (
    ("AM peak", "am"),
    ("PM peak", "pm"),
    ("interpeak", "interpeak"),
)
_DAY_TYPES = ("school-term-weekday", "school-holiday-weekday")
_MIN_VISIBLE_COUNT = 50
_REPORT_PATH = Path("docs/data/step06_12_rerun_check.md")


class RouteResult(TypedDict):
    pair_id: str
    model_time_s: float | None
    model_distance_m: float | None


@dataclass(frozen=True)
class CostComparison:
    label: str
    changed_edges: int
    edge_count: int
    max_abs_change_s: float
    rounding_epsilon: float
    total: dict[str, object]
    groups: list[dict[str, object]]

    @property
    def changed(self) -> bool:
        return self.changed_edges > 0


@dataclass(frozen=True)
class ProductComparison:
    label: str
    status: str
    file_count: int
    changed_rows: int
    row_count: int
    details: list[dict[str, object]]


@dataclass(frozen=True)
class DensityComparison:
    status: str
    changes: list[tuple[int, str | None, str | None]]


def _sql_path(path: Path) -> str:
    return str(path.resolve()).replace("\\", "/").replace("'", "''")


def _time_epsilon(paths: tuple[Path, Path]) -> float:
    epsilon = 0.0
    for path in paths:
        schema = pq.read_schema(path)
        if "time_s" not in schema.names:
            raise ValueError(f"{path} has no time_s column")
        kind = schema.field("time_s").type
        if pa.types.is_float32(kind):
            epsilon = max(epsilon, float(np.finfo(np.float32).eps))
        elif pa.types.is_float64(kind):
            epsilon = max(epsilon, float(np.finfo(np.float64).eps))
        else:
            raise TypeError(f"{path} time_s must be float32 or float64, got {kind}")
    return epsilon


def _quoted_identifier(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _assert_unique_edges(
    connection: duckdb.DuckDBPyConnection, path: Path, label: str
) -> None:
    duplicates, null_keys = connection.execute(
        f"""
        SELECT count(*) - count(DISTINCT edge_key),
               count(*) FILTER (WHERE edge_key IS NULL)
        FROM read_parquet('{_sql_path(path)}')
        """
    ).fetchone()
    if duplicates or null_keys:
        raise ValueError(
            f"{label} must have one non-null row per directed edge "
            f"({duplicates} duplicates, {null_keys} null keys): {path}"
        )


def _assert_matching_edges(
    connection: duckdb.DuckDBPyConnection,
    edges: Path,
    before_costs: Path,
    after_costs: Path,
) -> None:
    edges_sql = _sql_path(edges)
    before_sql = _sql_path(before_costs)
    after_sql = _sql_path(after_costs)
    missing, extra = connection.execute(
        f"""
        WITH car_edges AS (
            SELECT edge_key FROM read_parquet('{edges_sql}') WHERE mode = 'car'
        ),
        before_costs AS (SELECT edge_key FROM read_parquet('{before_sql}')),
        after_costs AS (SELECT edge_key FROM read_parquet('{after_sql}'))
        SELECT
            (SELECT count(*) FROM car_edges e
             LEFT JOIN before_costs b USING (edge_key)
             LEFT JOIN after_costs a USING (edge_key)
             WHERE b.edge_key IS NULL OR a.edge_key IS NULL),
            (SELECT count(*) FROM before_costs b
             ANTI JOIN car_edges e USING (edge_key))
            + (SELECT count(*) FROM after_costs a
               ANTI JOIN car_edges e USING (edge_key))
        """
    ).fetchone()
    if missing or extra:
        raise ValueError(
            "saved and rebuilt costs must contain exactly the directed car "
            f"edges ({missing} missing matches, {extra} non-car/unknown rows)"
        )


def _assert_unique_factors(
    connection: duckdb.DuckDBPyConnection, path: Path
) -> None:
    duplicates = connection.execute(
        f"""
        SELECT count(*) FROM (
            SELECT edge_key, day_type, period
            FROM read_parquet('{_sql_path(path)}')
            GROUP BY edge_key, day_type, period
            HAVING count(*) > 1
        )
        """
    ).fetchone()[0]
    if duplicates:
        raise ValueError(f"peak factors contain duplicate edge-period rows: {path}")


def _read_metric_rows(
    connection: duckdb.DuckDBPyConnection,
) -> list[dict[str, object]]:
    names = [item[0] for item in connection.description]
    return [dict(zip(names, row, strict=True)) for row in connection.fetchall()]


def _unique_key(
    connection: duckdb.DuckDBPyConnection,
    path: Path,
    columns: list[str],
) -> tuple[str, ...] | None:
    schema = pq.read_schema(path)
    names = set(schema.names)
    candidates = (
        ("origin_cell", "destination_cell", "level"),
        ("origin_cell", "destination_cell"),
        ("from_cell", "to_cell", "ring"),
        ("from_cell", "to_cell"),
        ("from_node_id", "to_node_id"),
        ("edge_key",),
        ("cell_id",),
        ("node_id",),
    )
    for candidate in candidates:
        if not set(candidate).issubset(names) or not set(candidate).issubset(columns):
            continue
        fields = ", ".join(_quoted_identifier(name) for name in candidate)
        duplicates = connection.execute(
            f"""
            SELECT count(*) FROM (
                SELECT {fields} FROM read_parquet('{_sql_path(path)}')
                GROUP BY {fields} HAVING count(*) > 1
            )
            """
        ).fetchone()[0]
        if not duplicates:
            return candidate
    return None


def _parquet_product_pair(
    connection: duckdb.DuckDBPyConnection,
    before: Path,
    after: Path,
    *,
    summarize: bool,
    distance_bands_km: tuple[float, ...],
) -> tuple[int, int, list[dict[str, object]]]:
    before_schema = pq.read_schema(before)
    after_schema = pq.read_schema(after)
    if before_schema != after_schema:
        return 1, 1, [
            {
                "metric": "schema",
                "changed_rows": 1,
                "row_count": 1,
                "mean_delta": None,
                "median_delta": None,
                "bands": [],
            }
        ]

    before_sql, after_sql = _sql_path(before), _sql_path(after)
    before_count, after_count = connection.execute(
        f"""
        SELECT (SELECT count(*) FROM read_parquet('{before_sql}')),
               (SELECT count(*) FROM read_parquet('{after_sql}'))
        """
    ).fetchone()
    before_only, after_only = connection.execute(
        f"""
        SELECT
            (SELECT count(*) FROM (
                SELECT * FROM read_parquet('{before_sql}')
                EXCEPT ALL
                SELECT * FROM read_parquet('{after_sql}')
            )),
            (SELECT count(*) FROM (
                SELECT * FROM read_parquet('{after_sql}')
                EXCEPT ALL
                SELECT * FROM read_parquet('{before_sql}')
            ))
        """
    ).fetchone()
    changed_rows = max(int(before_only), int(after_only))
    row_count = max(int(before_count), int(after_count))
    if not summarize or row_count == 0:
        details = []
        if changed_rows:
            details.append(
                {
                    "metric": "row content",
                    "changed_rows": changed_rows,
                    "row_count": row_count,
                    "mean_delta": None,
                    "median_delta": None,
                    "bands": [],
                }
            )
        return changed_rows, row_count, details

    common = set(before_schema.names) & set(after_schema.names)
    key = _unique_key(connection, before, sorted(common))
    if key is not None and _unique_key(connection, after, list(key)) != key:
        key = None
    if key is None:
        return changed_rows, row_count, [
            {
                "metric": "row content",
                "changed_rows": changed_rows,
                "row_count": row_count,
                "mean_delta": None,
                "median_delta": None,
                "bands": [],
            }
        ]

    numeric = [
        field.name
        for field in before_schema
        if field.name not in key
        and field.name in common
        and (pa.types.is_integer(field.type) or pa.types.is_floating(field.type))
        and ("time" in field.name or "distance" in field.name)
    ]
    if not numeric:
        return changed_rows, row_count, []

    join = " AND ".join(
        f"b.{_quoted_identifier(name)} = a.{_quoted_identifier(name)}"
        for name in key
    )
    details: list[dict[str, object]] = []
    distance_name = next(
        (name for name in numeric if name in {"distance_m", "distance_10m"}),
        None,
    )
    for name in numeric:
        before_name = f"b.{_quoted_identifier(name)}"
        after_name = f"a.{_quoted_identifier(name)}"
        unit_scale = 10.0 if name.endswith(("_10s", "_10m")) else 1.0
        delta = (
            f"({after_name}::DOUBLE - {before_name}::DOUBLE) * {unit_scale!r}"
        )
        row = connection.execute(
            f"""
            SELECT count(*) FILTER (
                       WHERE {before_name} IS DISTINCT FROM {after_name}
                   ),
                   count(*),
                   avg({delta}) FILTER (
                       WHERE {before_name} IS DISTINCT FROM {after_name}
                   ),
                   median({delta}) FILTER (
                       WHERE {before_name} IS DISTINCT FROM {after_name}
                   )
            FROM read_parquet('{before_sql}') b
            JOIN read_parquet('{after_sql}') a ON {join}
            """
        ).fetchone()
        bands: list[dict[str, object]] = []
        if distance_name is not None and name != distance_name:
            distance_expr = f"b.{_quoted_identifier(distance_name)}"
            scale = 10.0 if distance_name == "distance_10m" else 1.0
            lower = 0.0
            for upper in (*distance_bands_km, math.inf):
                if math.isinf(upper):
                    where = f"{distance_expr} * {scale} >= {lower * 1000.0}"
                    label = f">={lower:g} km"
                else:
                    where = (
                        f"{distance_expr} * {scale} >= {lower * 1000.0} "
                        f"AND {distance_expr} * {scale} < {upper * 1000.0}"
                    )
                    label = f"{lower:g}-{upper:g} km"
                band = connection.execute(
                    f"""
                    SELECT count(*) FILTER (
                               WHERE {before_name} IS DISTINCT FROM {after_name}
                           ),
                           count(*),
                           avg({delta}) FILTER (
                               WHERE {before_name} IS DISTINCT FROM {after_name}
                           ),
                           median({delta}) FILTER (
                               WHERE {before_name} IS DISTINCT FROM {after_name}
                           )
                    FROM read_parquet('{before_sql}') b
                    JOIN read_parquet('{after_sql}') a ON {join}
                    WHERE {where}
                    """
                ).fetchone()
                if int(band[1]):
                    bands.append(
                        {
                            "band": label,
                            "changed_rows": int(band[0]),
                            "row_count": int(band[1]),
                            "mean_delta": band[2],
                            "median_delta": band[3],
                        }
                    )
                lower = upper
        details.append(
            {
                "metric": (
                    name.replace("_10s", "_s").replace("_10m", "_m")
                ),
                "changed_rows": int(row[0]),
                "row_count": int(row[1]),
                "mean_delta": row[2],
                "median_delta": row[3],
                "bands": bands,
            }
        )
    return changed_rows, row_count, details


def _npz_product_pair(
    before: Path, after: Path, *, summarize: bool
) -> tuple[int, int, list[dict[str, object]]]:
    with np.load(before, allow_pickle=False) as before_archive:
        before_arrays = {name: before_archive[name] for name in before_archive.files}
    with np.load(after, allow_pickle=False) as after_archive:
        after_arrays = {name: after_archive[name] for name in after_archive.files}
    if summarize and "indices" in before_arrays and "indices" in after_arrays:
        before_indices = before_arrays["indices"]
        after_indices = after_arrays["indices"]
        edge_count = max(before_indices.size, after_indices.size)
        edge_changed = np.zeros(edge_count, dtype=bool)
        structural_change = False
        details: list[dict[str, object]] = []
        before_weight_names = [
            str(value) for value in before_arrays.get("weight_names", [])
        ]
        weight_labels = {
            f"weight_{index}": name
            for index, name in enumerate(before_weight_names)
        }
        all_names = set(before_arrays) | set(after_arrays)
        for name in all_names:
            left, right = before_arrays.get(name), after_arrays.get(name)
            if (
                left is None
                or right is None
                or left.shape != right.shape
                or left.dtype != right.dtype
            ):
                structural_change = True
                continue
            equal = np.equal(left, right)
            if np.issubdtype(left.dtype, np.floating):
                equal |= np.isnan(left) & np.isnan(right)
            diff = ~equal
            if not np.any(diff):
                continue
            if name in {"indices", "reverse_indices", "reverse_edge_indices"}:
                if left.size == edge_count:
                    edge_changed |= diff.reshape(-1)
                else:
                    structural_change = True
            elif name.startswith("weight_") and left.size == edge_count:
                edge_changed |= diff.reshape(-1)
                label = weight_labels.get(name, name)
                if (
                    ("time" in label or "distance" in label)
                    and np.issubdtype(left.dtype, np.number)
                ):
                    delta = right.astype(np.float64) - left.astype(np.float64)
                    changed_values = delta[diff]
                    details.append(
                        {
                            "metric": label,
                            "changed_rows": int(np.count_nonzero(diff)),
                            "row_count": int(edge_count),
                            "mean_delta": float(np.mean(changed_values)),
                            "median_delta": float(np.median(changed_values)),
                            "bands": [],
                        }
                    )
            elif name in {"indptr", "node_ids"}:
                structural_change = True
            else:
                structural_change = True
        changed_count = int(np.count_nonzero(edge_changed))
        if structural_change and changed_count == 0:
            changed_count = max(1, edge_count)
            details.append(
                {
                    "metric": "graph structure",
                    "changed_rows": changed_count,
                    "row_count": max(1, edge_count),
                    "mean_delta": None,
                    "median_delta": None,
                    "bands": [],
                }
            )
        return changed_count, max(1, edge_count), details

    names = set(before_arrays) | set(after_arrays)
    changed = 0
    total = 0
    details: list[dict[str, object]] = []
    for name in sorted(names):
        left, right = before_arrays.get(name), after_arrays.get(name)
        if (
            left is None
            or right is None
            or left.shape != right.shape
            or left.dtype != right.dtype
        ):
            mismatch_count = max(
                1,
                0 if left is None else left.size,
                0 if right is None else right.size,
            )
            changed += mismatch_count
            total += mismatch_count
            details.append(
                {
                    "metric": name,
                    "changed_rows": mismatch_count,
                    "row_count": mismatch_count,
                    "mean_delta": None,
                    "median_delta": None,
                    "bands": [],
                }
            )
            continue
        total += left.size
        equal = np.equal(left, right)
        if np.issubdtype(left.dtype, np.floating):
            equal |= np.isnan(left) & np.isnan(right)
        changed_count = int(left.size - np.count_nonzero(equal))
        changed += changed_count
        if changed_count and summarize and np.issubdtype(left.dtype, np.number):
            delta = right.astype(np.float64) - left.astype(np.float64)
            changed_values = delta[~equal]
            details.append(
                {
                    "metric": name,
                    "changed_rows": changed_count,
                    "row_count": int(left.size),
                    "mean_delta": float(np.mean(changed_values)),
                    "median_delta": float(np.median(changed_values)),
                    "bands": [],
                }
            )
    return changed, total, details


def _compare_product(
    connection: duckdb.DuckDBPyConnection,
    *,
    label: str,
    before_files: dict[str, Path],
    after_files: dict[str, Path],
    exact: bool,
    distance_bands_km: tuple[float, ...],
) -> ProductComparison:
    if not before_files and not after_files:
        return ProductComparison(label, "not compared", 0, 0, 0, [])
    if not before_files:
        return ProductComparison(label, "not compared", 0, 0, 0, [])
    changed_rows = 0
    row_count = 0
    details: list[dict[str, object]] = []
    all_names = sorted(set(before_files) | set(after_files))
    for name in all_names:
        before, after = before_files.get(name), after_files.get(name)
        if (
            before is None
            or after is None
            or not before.is_file()
            or not after.is_file()
        ):
            changed_rows += 1
            row_count += 1
            details.append(
                {
                    "file": name,
                    "metric": "file presence",
                    "changed_rows": 1,
                    "row_count": 1,
                    "mean_delta": None,
                    "median_delta": None,
                    "bands": [],
                }
            )
            continue
        if before.suffix == ".npz" and after.suffix == ".npz":
            changed, total, metrics = _npz_product_pair(
                before, after, summarize=not exact
            )
        elif before.suffix == ".parquet" and after.suffix == ".parquet":
            changed, total, metrics = _parquet_product_pair(
                connection,
                before,
                after,
                summarize=not exact,
                distance_bands_km=distance_bands_km,
            )
        else:
            raise ValueError(f"unsupported rerun product pair: {before}, {after}")
        if changed and not metrics:
            metrics = [
                {
                    "metric": "row content",
                    "changed_rows": changed,
                    "row_count": total,
                    "mean_delta": None,
                    "median_delta": None,
                    "bands": [],
                }
            ]
        changed_rows += changed
        row_count += total
        details.extend({"file": name, **metric} for metric in metrics)
    status = "identical" if changed_rows == 0 else "changed"
    return ProductComparison(
        label, status, len(all_names), changed_rows, row_count, details
    )


def _compare_costs(
    connection: duckdb.DuckDBPyConnection,
    *,
    label: str,
    edges: Path,
    before_costs: Path,
    after_costs: Path,
    before_factors: Path | None = None,
    after_factors: Path | None = None,
    period: str | None = None,
    day_type: str | None = None,
) -> CostComparison:
    """Compare one free-flow or peak period, with times and speeds in SI units."""
    for path, name in (
        (before_costs, f"{label} saved costs"),
        (after_costs, f"{label} rebuilt costs"),
    ):
        _assert_unique_edges(connection, path, name)
    _assert_matching_edges(connection, edges, before_costs, after_costs)
    epsilon = _time_epsilon((before_costs, after_costs))

    factors = before_factors is not None or after_factors is not None
    if factors != (before_factors is not None and after_factors is not None):
        raise ValueError("both before and after peak-factor files are required")
    if factors and (period is None or day_type is None):
        raise ValueError("period and day type are required when comparing factors")
    before_join = after_join = ""
    factor_columns = "NULL::DOUBLE AS before_factor, NULL::DOUBLE AS after_factor"
    if factors:
        assert before_factors is not None and after_factors is not None
        _assert_unique_factors(connection, before_factors)
        _assert_unique_factors(connection, after_factors)
        before_join = (
            f"LEFT JOIN read_parquet('{_sql_path(before_factors)}') bf "
            f"ON bf.edge_key = e.edge_key AND bf.period = '{period}' "
            f"AND bf.day_type = '{day_type}'"
        )
        after_join = (
            f"LEFT JOIN read_parquet('{_sql_path(after_factors)}') af "
            f"ON af.edge_key = e.edge_key AND af.period = '{period}' "
            f"AND af.day_type = '{day_type}'"
        )
        factor_columns = (
            "coalesce(bf.F, 1.0) AS before_factor, "
            "coalesce(af.F, 1.0) AS after_factor"
        )
    connection.execute("DROP VIEW IF EXISTS _rerun_cost_pair")
    connection.execute(
        f"""
        CREATE TEMP VIEW _rerun_cost_pair AS
        SELECT e.edge_key, e.length_m,
               coalesce(b.road_class, a.road_class, '(no highway)') AS road_class,
               coalesce(b.is_urban, a.is_urban) AS is_urban,
               b.road_class AS b_road_class, a.road_class AS a_road_class,
               b.is_urban AS b_is_urban, a.is_urban AS a_is_urban,
               b.time_s AS before_s, a.time_s AS after_s,
               {factor_columns}
        FROM read_parquet('{_sql_path(edges)}') e
        JOIN read_parquet('{_sql_path(before_costs)}') b USING (edge_key)
        JOIN read_parquet('{_sql_path(after_costs)}') a USING (edge_key)
        {before_join}
        {after_join}
        WHERE e.mode = 'car'
        """
    )
    invalid = connection.execute(
        """
        SELECT count(*) FILTER (
                   WHERE before_s IS NULL OR after_s IS NULL
                      OR NOT isfinite(before_s) OR NOT isfinite(after_s)
                      OR before_s <= 0 OR after_s <= 0
               ),
               count(*) FILTER (WHERE length_m IS NULL OR length_m <= 0),
               count(*) FILTER (WHERE is_urban IS NULL),
               count(*) FILTER (
                   WHERE b_road_class IS DISTINCT FROM a_road_class
                      OR b_is_urban IS DISTINCT FROM a_is_urban
               )
        FROM _rerun_cost_pair
        """
    ).fetchone()
    if any(invalid[:3]):
        raise ValueError(
            f"{label} has invalid time, length or urban-context values: {invalid}"
        )
    if invalid[3]:
        raise ValueError(
            f"{label} saved/rebuilt costs disagree on road class or context "
            f"for {invalid[3]} directed edges"
        )

    changed_expression = (
        "abs(after_s - before_s) > "
        f"{epsilon!r} * greatest(1.0, abs(before_s), abs(after_s))"
    )
    connection.execute(
        f"""
        SELECT count(*) AS edge_count,
               count(*) FILTER (WHERE {changed_expression}) AS changed_edges,
               max(abs(after_s - before_s)) AS max_abs_change_s,
               3.6 * sum(length_m) / sum(before_s) AS speed_before_kmh,
               3.6 * sum(length_m) / sum(after_s) AS speed_after_kmh,
               sum(length_m * before_factor) / sum(length_m) AS factor_before,
               sum(length_m * after_factor) / sum(length_m) AS factor_after
        FROM _rerun_cost_pair
        """
    )
    total = _read_metric_rows(connection)[0]
    if total["edge_count"] == 0:
        raise ValueError(f"{label} comparison has no car edges")

    connection.execute(
        f"""
        SELECT coalesce(road_class, '(no highway)') AS road_class,
               CASE WHEN is_urban THEN 'urban' ELSE 'rural' END AS context,
               count(*) AS edge_count,
               count(*) FILTER (WHERE {changed_expression}) AS changed_edges,
               max(abs(after_s - before_s)) AS max_abs_change_s,
               3.6 * sum(length_m) / sum(before_s) AS speed_before_kmh,
               3.6 * sum(length_m) / sum(after_s) AS speed_after_kmh,
               sum(length_m * before_factor) / sum(length_m) AS factor_before,
               sum(length_m * after_factor) / sum(length_m) AS factor_after
        FROM _rerun_cost_pair
        GROUP BY road_class, context
        ORDER BY road_class, context
        """
    )
    groups = _read_metric_rows(connection)
    return CostComparison(
        label=label,
        changed_edges=int(total["changed_edges"]),
        edge_count=int(total["edge_count"]),
        max_abs_change_s=float(total["max_abs_change_s"]),
        rounding_epsilon=epsilon,
        total=total,
        groups=groups,
    )


def _distance_band(distance_m: float, bounds_km: tuple[float, ...]) -> str:
    lower = 0.0
    distance_km = distance_m / 1000.0
    for upper in (*bounds_km, math.inf):
        if lower <= distance_km < upper:
            if math.isinf(upper):
                return f">={lower:g} km"
            return f"{lower:g}-{upper:g} km"
        lower = upper
    raise ValueError(f"negative or non-finite route distance: {distance_m}")


def _route_band_summaries(
    *,
    case: str,
    pair_ids: list[str],
    before_routes: dict[str, RouteResult],
    after_routes: dict[str, RouteResult],
    before_free: dict[str, RouteResult],
    after_free: dict[str, RouteResult],
    bounds_km: tuple[float, ...],
) -> list[dict[str, object]]:
    buckets: dict[str, dict[str, list[float]]] = {}
    for pair_id in pair_ids:
        baseline = before_free.get(pair_id)
        if baseline is None or baseline["model_distance_m"] is None:
            continue
        band = _distance_band(float(baseline["model_distance_m"]), bounds_km)
        bucket = buckets.setdefault(
            band,
            {
                "before_s": [],
                "after_s": [],
                "rerun_delta_s": [],
                "before_peak_delta_s": [],
                "after_peak_delta_s": [],
            },
        )
        before = before_routes.get(pair_id)
        after = after_routes.get(pair_id)
        before_time = None if before is None else before["model_time_s"]
        after_time = None if after is None else after["model_time_s"]
        if before_time is not None:
            bucket["before_s"].append(float(before_time))
        if after_time is not None:
            bucket["after_s"].append(float(after_time))
        if before_time is not None and after_time is not None:
            bucket["rerun_delta_s"].append(float(after_time) - float(before_time))
        if case != "free flow":
            before_free_time = baseline["model_time_s"]
            after_baseline = after_free.get(pair_id)
            after_free_time = (
                None if after_baseline is None else after_baseline["model_time_s"]
            )
            if before_time is not None and before_free_time is not None:
                bucket["before_peak_delta_s"].append(
                    float(before_time) - float(before_free_time)
                )
            if after_time is not None and after_free_time is not None:
                bucket["after_peak_delta_s"].append(
                    float(after_time) - float(after_free_time)
                )

    output = []
    for band, values in buckets.items():
        counts = {
            "before_count": len(values["before_s"]),
            "after_count": len(values["after_s"]),
            "paired_count": len(values["rerun_delta_s"]),
        }
        output.append(
            {
                "case": case,
                "band": band,
                **counts,
                "before_mean_s": _mean(values["before_s"]),
                "before_median_s": _median(values["before_s"]),
                "after_mean_s": _mean(values["after_s"]),
                "after_median_s": _median(values["after_s"]),
                "rerun_mean_delta_s": _mean(values["rerun_delta_s"]),
                "rerun_median_delta_s": _median(values["rerun_delta_s"]),
                "before_peak_mean_delta_s": _mean(values["before_peak_delta_s"]),
                "before_peak_median_delta_s": _median(values["before_peak_delta_s"]),
                "before_peak_count": len(values["before_peak_delta_s"]),
                "after_peak_mean_delta_s": _mean(values["after_peak_delta_s"]),
                "after_peak_median_delta_s": _median(values["after_peak_delta_s"]),
                "after_peak_count": len(values["after_peak_delta_s"]),
            }
        )
    return output


def _mean(values: list[float]) -> float | None:
    return float(np.mean(values)) if values else None


def _median(values: list[float]) -> float | None:
    return float(np.median(values)) if values else None


def _route_results_by_id(rows: list[RouteResult]) -> dict[str, RouteResult]:
    result = {row["pair_id"]: row for row in rows}
    if len(result) != len(rows):
        raise ValueError("OSRM sample produced duplicate route pair IDs")
    return result


def _route_results(
    connection: duckdb.DuckDBPyConnection,
    *,
    edges: Path,
    nodes: Path,
    costs: Path,
    pairs: list[dict[str, object]],
    search_config: Path,
    reference_mass_kg: float,
    bike_mass_kg: float,
) -> dict[str, RouteResult]:
    from mobgrid.osm.costs import _build_car_routing_graph, _sampled_car_routes

    with tempfile.TemporaryDirectory(prefix="mobgrid-rerun-routes-") as directory:
        routing_costs = Path(directory) / "routing_costs.parquet"
        connection.execute(
            f"""
            COPY (
                SELECT e.edge_key, e.length_m, c.time_s AS car_time_s,
                       c.speed_limit_bucket
                FROM read_parquet('{_sql_path(edges)}') e
                JOIN read_parquet('{_sql_path(costs)}') c USING (edge_key)
                WHERE e.mode = 'car'
            ) TO '{_sql_path(routing_costs)}' (FORMAT PARQUET)
            """
        )
        graph = _build_car_routing_graph(
            connection,
            edges=edges,
            costs=routing_costs,
            nodes=nodes,
            pairs=pairs,
            reference_mass_kg=reference_mass_kg,
            bike_mass_kg=bike_mass_kg,
            car_energy_kj_per_s=0.0,
        )
        return _route_results_by_id(
            _sampled_car_routes(graph, pairs, search_config)
        )


def _route_comparisons(
    *,
    connection: duckdb.DuckDBPyConnection,
    edges: Path,
    nodes: Path,
    base: Path,
    before_base: Path,
    sample_path: Path,
    search_config: Path,
    reference_mass_kg: float,
    bike_mass_kg: float,
    bounds_km: tuple[float, ...],
) -> list[dict[str, object]]:
    pairs = pq.read_table(sample_path, filters=[("mode", "=", "car")]).to_pylist()
    if len(pairs) != 1500:
        raise ValueError(
            f"expected 1,500 OSRM car sample pairs, found {len(pairs)} in {sample_path}"
        )
    pair_ids = [str(pair["pair_id"]) for pair in pairs]
    if len(set(pair_ids)) != len(pair_ids):
        raise ValueError(f"OSRM sample has duplicate car pair IDs: {sample_path}")

    before_free = _route_results(
        connection,
        edges=edges,
        nodes=nodes,
        costs=before_base / "car_costs.parquet",
        pairs=pairs,
        search_config=search_config,
        reference_mass_kg=reference_mass_kg,
        bike_mass_kg=bike_mass_kg,
    )
    after_free = _route_results(
        connection,
        edges=edges,
        nodes=nodes,
        costs=base / "car_costs.parquet",
        pairs=pairs,
        search_config=search_config,
        reference_mass_kg=reference_mass_kg,
        bike_mass_kg=bike_mass_kg,
    )
    output = _route_band_summaries(
        case="free flow",
        pair_ids=pair_ids,
        before_routes=before_free,
        after_routes=after_free,
        before_free=before_free,
        after_free=after_free,
        bounds_km=bounds_km,
    )
    for period, slug in _PERIODS:
        case = f"{period} school-term-weekday"
        before_routes = _route_results(
            connection,
            edges=edges,
            nodes=nodes,
            costs=before_base / f"car_costs_{slug}_school-term-weekday.parquet",
            pairs=pairs,
            search_config=search_config,
            reference_mass_kg=reference_mass_kg,
            bike_mass_kg=bike_mass_kg,
        )
        after_routes = _route_results(
            connection,
            edges=edges,
            nodes=nodes,
            costs=base / f"car_costs_{slug}_school-term-weekday.parquet",
            pairs=pairs,
            search_config=search_config,
            reference_mass_kg=reference_mass_kg,
            bike_mass_kg=bike_mass_kg,
        )
        output.extend(
            _route_band_summaries(
                case=case,
                pair_ids=pair_ids,
                before_routes=before_routes,
                after_routes=after_routes,
                before_free=before_free,
                after_free=after_free,
                bounds_km=bounds_km,
            )
        )
    return output


def _relative_file_map(root: Path, paths: list[Path]) -> dict[str, Path]:
    return {
        str(path.relative_to(root)): path
        for path in paths
        if path.is_relative_to(root)
    }


def _before_file_map(
    before_root: Path, relative_names: set[str], *, prefer_current: bool = True
) -> dict[str, Path]:
    result: dict[str, Path] = {}
    for relative in relative_names:
        candidates = []
        if prefer_current:
            candidates.append(before_root / "current_before_rebuild" / relative)
        candidates.append(before_root / relative)
        if not prefer_current:
            candidates.append(before_root / "current_before_rebuild" / relative)
        for candidate in candidates:
            if candidate.is_file():
                result[relative] = candidate
                break
    return result


def _compare_density_classes(
    connection: duckdb.DuckDBPyConnection, before: Path, after: Path
) -> DensityComparison:
    """Compare density classes by 1 km cell (section 9.6)."""
    if not before.is_file() or not after.is_file():
        return DensityComparison("not compared", [])
    for path in (before, after):
        source = _sql_path(path)
        total, unique, nulls = connection.execute(
            f"""
            SELECT count(*), count(DISTINCT cell_id),
                   count(*) FILTER (WHERE cell_id IS NULL OR density_class IS NULL)
            FROM read_parquet('{source}')
            """
        ).fetchone()
        if not total or total != unique or nulls:
            raise ValueError(f"density classes require unique non-null cells: {path}")
    rows = connection.execute(
        f"""
        SELECT coalesce(b.cell_id, a.cell_id), b.density_class, a.density_class
        FROM read_parquet('{_sql_path(before)}') b
        FULL OUTER JOIN read_parquet('{_sql_path(after)}') a USING (cell_id)
        WHERE b.density_class IS DISTINCT FROM a.density_class
        ORDER BY 1
        """
    ).fetchall()
    return DensityComparison("changed" if rows else "identical", rows)


def _density_class_table(comparison: DensityComparison) -> list[str]:
    lines = ["## Cell density classes", "", f"Status: {comparison.status}", ""]
    if comparison.changes:
        lines.extend(
            [
                "Changed, added and removed cells are listed individually.",
                "",
                "| Cell ID | Before | After |",
                "|---|---|---|",
            ]
        )
        lines.extend(
            f"| {cell} | {before if before is not None else 'missing'} | "
            f"{after if after is not None else 'missing'} |"
            for cell, before, after in comparison.changes
        )
        lines.append("")
    return lines


def _product_comparisons(
    *,
    connection: duckdb.DuckDBPyConnection,
    root: Path,
    before_root: Path,
    base_relative: Path,
    network: NetworkConfig,
    od_config: OdConfig,
    state: int,
    area: str,
    distance_bands_km: tuple[float, ...],
) -> list[ProductComparison]:
    settings = network.gridgraph
    base = root / base_relative
    groups: list[tuple[str, list[Path], bool, bool]] = [
        ("Active costs", [base / "active_costs.parquet"], True, True),
        ("Foot graph", [base / "graph" / "foot.npz"], True, True),
        ("Bike graph", [base / "graph" / "bike.npz"], True, True),
        (
            "Representative points",
            [
                base / pattern
                for pattern in (
                    settings.points_200m_pattern,
                    settings.points_1000m_pattern,
                    settings.points_200m_dropped_pattern,
                    settings.points_1000m_dropped_pattern,
                )
            ],
            True,
            True,
        ),
        (
            "Bike grid",
            [
                base / settings.bike_grid_edges_pattern,
                base / settings.bike_grid_unreached_pattern,
            ],
            True,
            True,
        ),
        (
            "Car grid",
            [
                base / settings.car_grid_edges_pattern,
                base / settings.car_grid_splits_pattern,
                base / settings.car_grid_unreached_pattern,
            ],
            False,
            True,
        ),
        (
            "Trunk",
            [
                base / settings.trunk_links_pattern,
                base / settings.trunk_nodes_pattern,
                base / settings.trunk_bridges_pattern,
                base / settings.trunk_connectors_block5_transit_pattern,
                base / settings.trunk_connector_unreached_block5_transit_pattern,
            ],
            False,
            True,
        ),
        (
            "Combined graph",
            [
                base / "graph" / settings.combined_car_graph_block5_transit_pattern,
                base / settings.combined_car_nodes_block5_transit_pattern,
                base / settings.combined_car_outside_block5_transit_pattern,
                base
                / settings.combined_car_before_bridges_outside_block5_transit_pattern,
            ],
            False,
            True,
        ),
    ]
    for mode in ("bike", "car"):
        mode_root = (
            root
            / od_config.results_directory
            / f"state={state}"
            / f"area={area}"
            / f"scenario={od_config.od_scenario}"
            / f"mode={mode}"
        )
        periods = ("free_flow",) if mode == "bike" else tuple(od_config.od_car_periods)
        for period in periods:
            paths = list((mode_root / f"period={period}").rglob("od.parquet"))
            groups.append(
                (
                    f"{mode.title()} O-D {period}",
                    paths,
                    mode == "bike",
                    True,
                )
            )

    reports = []
    for label, paths, exact, prefer_current in groups:
        after_files = _relative_file_map(root, paths)
        before_files = _before_file_map(
            before_root,
            set(after_files),
            prefer_current=prefer_current,
        )
        reports.append(
            _compare_product(
                connection,
                label=label,
                before_files=before_files,
                after_files=after_files,
                exact=exact,
                distance_bands_km=distance_bands_km,
            )
        )
    return reports


def _count(value: object) -> str:
    count = int(value)
    return f"{count:,}" if count >= _MIN_VISIBLE_COUNT else "suppressed"


def _number(value: object, digits: int = 2) -> str:
    if value is None:
        return "—"
    return f"{float(value):.{digits}f}"


def _cost_table(comparisons: list[CostComparison], *, factors: bool) -> list[str]:
    headers = [
        "Case",
        "Road class",
        "Context",
        "Edges",
        "Changed",
        "Changed (%)",
        "Max |Δt| (s)",
        "Speed before (km/h)",
        "Speed after (km/h)",
    ]
    if factors:
        headers.extend(["Peak factor before", "Peak factor after"])
    lines = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join(["---"] * len(headers)) + " |",
    ]
    for comparison in comparisons:
        rows = [
            {
                "road_class": "ALL",
                "context": "all",
                **comparison.total,
            },
            *(
                row
                for row in comparison.groups
                if int(row["edge_count"]) >= _MIN_VISIBLE_COUNT
            ),
        ]
        for row in rows:
            edge_count = int(row["edge_count"])
            changed_count = int(row["changed_edges"])
            values = [
                comparison.label,
                str(row["road_class"]),
                str(row["context"]),
                _count(edge_count),
                _count(changed_count),
                f"{changed_count / edge_count * 100:.3f}",
                _number(row["max_abs_change_s"], 6),
                _number(row["speed_before_kmh"]),
                _number(row["speed_after_kmh"]),
            ]
            if factors:
                values.extend(
                    [
                        _number(row["factor_before"], 6),
                        _number(row["factor_after"], 6),
                    ]
                )
            lines.append("| " + " | ".join(values) + " |")
    return lines


def _suppressed_pair(mean: object, median: object, count: int) -> str:
    if count < _MIN_VISIBLE_COUNT:
        return "suppressed"
    return f"{_number(mean)} / {_number(median)}"


def _route_table(rows: list[dict[str, object]]) -> list[str]:
    headers = [
        "Case",
        "Distance band",
        "Before n",
        "Before mean / median (s)",
        "After n",
        "After mean / median (s)",
        "Paired n",
        "Rerun Δ mean / median (s)",
        "Before peak−free mean / median (s)",
        "After peak−free mean / median (s)",
    ]
    lines = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join(["---"] * len(headers)) + " |",
    ]
    for row in rows:
        counts = (
            int(row["before_count"]),
            int(row["after_count"]),
            int(row["paired_count"]),
        )
        if not any(count >= _MIN_VISIBLE_COUNT for count in counts):
            continue
        before_peak = _suppressed_pair(
            row["before_peak_mean_delta_s"],
            row["before_peak_median_delta_s"],
            int(row["before_peak_count"]),
        )
        after_peak = _suppressed_pair(
            row["after_peak_mean_delta_s"],
            row["after_peak_median_delta_s"],
            int(row["after_peak_count"]),
        )
        if row["case"] == "free flow":
            before_peak = after_peak = "—"
        values = [
            str(row["case"]),
            str(row["band"]),
            _count(counts[0]),
            _suppressed_pair(
                row["before_mean_s"],
                row["before_median_s"],
                counts[0],
            ),
            _count(counts[1]),
            _suppressed_pair(
                row["after_mean_s"],
                row["after_median_s"],
                counts[1],
            ),
            _count(counts[2]),
            _suppressed_pair(
                row["rerun_mean_delta_s"],
                row["rerun_median_delta_s"],
                counts[2],
            ),
            before_peak,
            after_peak,
        ]
        lines.append("| " + " | ".join(values) + " |")
    return lines


def _product_table(products: list[ProductComparison]) -> list[str]:
    lines = [
        "| Product | Status | Files | Changed rows | Rows | Changed (%) |",
        "|---|---|---:|---:|---:|---:|",
    ]
    for product in products:
        if product.status == "not compared":
            lines.append(
                f"| {product.label} | not compared (missing backup or output) "
                "| suppressed | suppressed | suppressed | suppressed |"
            )
            continue
        if product.row_count < _MIN_VISIBLE_COUNT:
            changed, total, share = "suppressed", "suppressed", "suppressed"
        elif product.changed_rows < _MIN_VISIBLE_COUNT:
            changed, total, share = (
                "suppressed",
                f"{product.row_count:,}",
                "suppressed",
            )
        else:
            changed, total = f"{product.changed_rows:,}", f"{product.row_count:,}"
            share = f"{100 * product.changed_rows / product.row_count:.3f}"
        files = (
            f"{product.file_count:,}"
            if product.file_count >= _MIN_VISIBLE_COUNT
            else "suppressed"
        )
        lines.append(
            f"| {product.label} | {product.status} | {files} | {changed} | "
            f"{total} | {share} |"
        )

    detail_rows = [
        (product, detail)
        for product in products
        for detail in product.details
        if detail["changed_rows"]
    ]
    if detail_rows:
        lines.extend(
            [
                "",
                "Changed-product details use after-minus-before; counts below 50 "
                "and their deltas are suppressed.",
                "",
                "| Product / file | Metric | Changed / paired | Mean Δ | Median Δ |",
                "|---|---|---:|---:|---:|",
            ]
        )
        for product, detail in detail_rows:
            changed_count = int(detail["changed_rows"])
            paired_count = int(detail["row_count"])
            if changed_count < _MIN_VISIBLE_COUNT or paired_count < _MIN_VISIBLE_COUNT:
                counts, mean, median = "suppressed", "suppressed", "suppressed"
            else:
                counts = f"{changed_count:,} / {paired_count:,}"
                mean = _number(detail["mean_delta"])
                median = _number(detail["median_delta"])
            name = str(detail.get("file", product.label))
            lines.append(
                f"| {name} | {detail['metric']} | {counts} | {mean} | {median} |"
            )
            for band in detail["bands"]:
                band_changed = int(band["changed_rows"])
                band_count = int(band["row_count"])
                if band_count < _MIN_VISIBLE_COUNT or band_changed < _MIN_VISIBLE_COUNT:
                    band_counts, band_mean, band_median = (
                        "suppressed",
                        "suppressed",
                        "suppressed",
                    )
                else:
                    band_counts = f"{band_changed:,} / {band_count:,}"
                    band_mean = _number(band["mean_delta"])
                    band_median = _number(band["median_delta"])
                lines.append(
                    f"| ↳ {band['band']} | {detail['metric']} | {band_counts} | "
                    f"{band_mean} | {band_median} |"
                )
    return lines


def _render_report(
    *,
    state: int,
    area: str,
    before: Path,
    comparisons: list[CostComparison],
    routes: list[dict[str, object]],
    products: list[ProductComparison] | None = None,
    density: DensityComparison | None = None,
) -> str:
    changed = any(comparison.changed for comparison in comparisons)
    maximum_epsilon = max(comparison.rounding_epsilon for comparison in comparisons)
    lines = [
        f"# Step 6/12 car-cost rerun check ({state}, {area})",
        "",
        f"- Saved baseline: `{before}`",
        "- Changed-edge rounding: one ULP at the stored `time_s` floating-point "
        f"precision (epsilon ≤ {maximum_epsilon:.3g} × max(1, |time|)).",
        "- Counts below 50 are suppressed. Peak factors are length-weighted "
        "applied factors; missing factors use 1.0.",
        "",
        "## Free-flow costs",
        "",
        *_cost_table(comparisons[:1], factors=False),
        "",
        "## Six peak-period costs and applied factors",
        "",
        *_cost_table(comparisons[1:], factors=True),
        "",
        "## OSRM sampled routes",
        "",
        "The same 1,500 car pairs are routed on each saved and rebuilt cost set. "
        "Rerun deltas are after minus before. Peak deltas are period minus "
        "free-flow within the same saved/rebuilt run. Distance bands use the "
        "saved pre-rerun free-flow route distance so each pair stays in one band.",
        "",
        *_route_table(routes),
        "",
        "## Downstream products",
        "",
        "Exact products are compared by array values or unordered Parquet rows. "
        "Changed products are paired by their directed-edge, cell-pair or node "
        "keys when unique; O-D time deltas are also grouped by saved distance "
        "band. Current pre-rebuild snapshots are preferred when present.",
        "",
        *_product_table(products or []),
        "",
        *(_density_class_table(density) if density is not None else []),
        f"Verdict: {'changed' if changed else 'identical'}",
        "",
    ]
    return "\n".join(lines)


def _required_file(path: Path) -> Path:
    if not path.is_file():
        raise FileNotFoundError(f"rerun comparison input is missing: {path}")
    return path


def main(argv: list[str] | None = None) -> int:
    """Compare pre/post pilot car times and routes without changing inputs."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=int, required=True)
    parser.add_argument("--area", choices=("pilot",), default="pilot")
    parser.add_argument("--before", type=Path, required=True)
    parser.add_argument(
        "--network-config", type=Path, default=Path("config/network.yaml")
    )
    parser.add_argument(
        "--energy-config", type=Path, default=Path("config/energy.yaml")
    )
    parser.add_argument("--pilot-config", type=Path, default=Path("config/pilot.yaml"))
    parser.add_argument("--osrm-config", type=Path, default=Path("config/osrm.yaml"))
    args = parser.parse_args(argv)

    root = args.pilot_config.resolve().parent.parent
    network = load_network_config(
        args.network_config
        if args.network_config.is_absolute()
        else root / args.network_config
    )
    energy = load_energy_config(
        args.energy_config
        if args.energy_config.is_absolute()
        else root / args.energy_config
    )
    pilot = load_pilot_config(args.pilot_config)
    od_config = load_od_config(root / "config" / "od.yaml")
    if (
        args.state != network.radar_speeds.state
        or args.state not in pilot.years
        or args.state not in network.states
    ):
        raise ValueError(
            f"rerun checks require configured radar state "
            f"{network.radar_speeds.state}"
        )
    avatar = network.avatar
    if avatar is None or avatar.peak_factors is None:
        raise ValueError("network config has no avatar peak-factor settings")

    before_root = args.before if args.before.is_absolute() else root / args.before
    base_relative = (
        Path(pilot.paths["base"]) / "network" / str(args.state) / args.area
    )
    base = root / base_relative
    before_base = before_root / base_relative
    edges = _required_file(base / "edges.parquet")
    nodes = _required_file(base / "nodes.parquet")
    before_free = _required_file(before_base / "car_costs.parquet")
    after_free = _required_file(base / "car_costs.parquet")
    before_factors = _required_file(before_base / "car_peak_factors.parquet")
    after_factors = _required_file(base / "car_peak_factors.parquet")

    con = duckdb.connect()
    try:
        comparisons = [
            _compare_costs(
                con,
                label="Free flow",
                edges=edges,
                before_costs=before_free,
                after_costs=after_free,
            )
        ]
        for period, slug in _PERIODS:
            for day_type in _DAY_TYPES:
                filename = f"car_costs_{slug}_{day_type}.parquet"
                comparisons.append(
                    _compare_costs(
                        con,
                        label=f"{period} {day_type}",
                        edges=edges,
                        before_costs=_required_file(before_base / filename),
                        after_costs=_required_file(base / filename),
                        before_factors=before_factors,
                        after_factors=after_factors,
                        period=period,
                        day_type=day_type,
                    )
                )

        from mobgrid.validation.osrm import load_query_settings

        osrm_config = (
            args.osrm_config
            if args.osrm_config.is_absolute()
            else root / args.osrm_config
        )
        osrm_settings = load_query_settings(osrm_config)
        if osrm_settings.sampling is None:
            raise ValueError("OSRM sampling settings are required for route checks")
        sample_path = (
            osrm_settings.sample_path
            if osrm_settings.sample_path.is_absolute()
            else root / osrm_settings.sample_path
        )
        search_config = (
            osrm_settings.sampling.search_config
            if osrm_settings.sampling.search_config.is_absolute()
            else root / osrm_settings.sampling.search_config
        )
        routes = _route_comparisons(
            connection=con,
            edges=edges,
            nodes=nodes,
            base=base,
            before_base=before_base,
            sample_path=_required_file(sample_path),
            search_config=_required_file(search_config),
            reference_mass_kg=energy.reference_mass_kg,
            bike_mass_kg=energy.bike.bike_mass_kg,
            bounds_km=avatar.peak_factors.route_distance_bands_km,
        )
        products = _product_comparisons(
            connection=con,
            root=root,
            before_root=before_root,
            base_relative=base_relative,
            network=network,
            od_config=od_config,
            state=args.state,
            area=args.area,
            distance_bands_km=avatar.peak_factors.route_distance_bands_km,
        )
        density_path = Path(
            od_config.cell_density_output_pattern.format(state=args.state)
        )
        if not density_path.is_absolute():
            density_path = root / density_path
        density_relative = str(density_path.relative_to(root))
        density_backup = _before_file_map(before_root, {density_relative}).get(
            density_relative, before_root / density_relative
        )
        density = _compare_density_classes(con, density_backup, density_path)
    finally:
        con.close()

    report = root / _REPORT_PATH
    report.parent.mkdir(parents=True, exist_ok=True)
    temporary = report.with_suffix(".tmp.md")
    try:
        temporary.write_text(
            _render_report(
                state=args.state,
                area=args.area,
                before=before_root,
                comparisons=comparisons,
                routes=routes,
                products=products,
                density=density,
            ),
            encoding="utf-8",
        )
        replace_with_retry(temporary, report)
    finally:
        temporary.unlink(missing_ok=True)
    print(f"Wrote {report}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
