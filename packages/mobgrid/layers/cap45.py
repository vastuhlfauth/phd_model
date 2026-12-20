"""Prepare a pilot scenario with a configured maximum car-edge speed."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import string
import time
from datetime import date, datetime, timezone
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any
from uuid import uuid4

import duckdb
import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq
import yaml
from common.config import load_pilot_config
from common.fileio import replace_with_retry
from numba import njit
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from mobgrid.graph.csr import (
    CAR_LOCAL_EDGE_PREDICATE_SQL,
    CSRGraph,
    load_graph,
    save_graph,
    validate_edge_cost_join,
)
from mobgrid.osm.config import GridGraphConfig, load_network_config

_EXPECTED_PERIOD_COUNT = 6


def _relative_path(value: str, *, filename_only: bool = False) -> str:
    normalized = value.replace("\\", "/")
    path = PurePosixPath(normalized)
    windows_path = PureWindowsPath(value)
    if (
        not normalized
        or path.is_absolute()
        or windows_path.is_absolute()
        or windows_path.drive
        or ".." in path.parts
        or (filename_only and len(path.parts) != 1)
    ):
        raise ValueError(f"expected a safe relative path, got {value!r}")
    return value


class Cap45Files(BaseModel):
    """Configured network products read or written by the preparation stage."""

    model_config = ConfigDict(extra="forbid")

    edges: str
    edge_costs: str
    car_costs: str
    split_edges: str
    split_edge_costs: str
    car_local_graph: str
    checkpoint: str

    @field_validator("*")
    @classmethod
    def safe_file_path(cls, value: str, info: Any) -> str:
        return _relative_path(
            value,
            filename_only=info.field_name == "checkpoint",
        )


class Cap45Config(BaseModel):
    """Validated inputs and path conventions for the cap45 pilot scenario."""

    model_config = ConfigDict(extra="forbid")

    source_area: str
    scenario_area: str
    network_directory_template: str
    speed_kmh: float = Field(gt=0, allow_inf_nan=False)
    files: Cap45Files
    log_directory: str
    baseline_grid_logs_backup_directory: str

    @field_validator("source_area", "scenario_area")
    @classmethod
    def area_component(cls, value: str) -> str:
        if not value or Path(value).name != value or value in {".", ".."}:
            raise ValueError(f"area must be one path component: {value!r}")
        return value

    @field_validator("network_directory_template")
    @classmethod
    def safe_template(cls, value: str) -> str:
        formatter = string.Formatter()
        fields = {name for _, name, _, _ in formatter.parse(value) if name}
        if fields != {"base", "state", "area"}:
            raise ValueError(
                "network_directory_template must use {base}, {state}, and {area}"
            )
        without_fields = value
        for field in fields:
            without_fields = without_fields.replace("{" + field + "}", "x")
        _relative_path(without_fields)
        return value

    @field_validator("log_directory")
    @classmethod
    def safe_log_directory(cls, value: str) -> str:
        return _relative_path(value)

    @field_validator("baseline_grid_logs_backup_directory")
    @classmethod
    def safe_baseline_log_backup_directory(cls, value: str) -> str:
        return _relative_path(value)

    @model_validator(mode="after")
    def distinct_areas(self) -> Cap45Config:
        if self.source_area == self.scenario_area:
            raise ValueError("source and scenario areas must differ")
        outputs = [
            self.files.edge_costs,
            self.files.car_costs,
            self.files.split_edge_costs,
            self.files.car_local_graph,
        ]
        if len(outputs) != len(set(outputs)):
            raise ValueError("cap45 output paths must be distinct")
        if self.files.checkpoint in outputs:
            raise ValueError("checkpoint path must not overlap a network product")
        return self


def _load_cap45_config(path: Path) -> Cap45Config:
    return Cap45Config.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))


def _sql_path(path: Path) -> str:
    return str(path.resolve()).replace("\\", "/").replace("'", "''")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _tree_files(directory: Path, *, allow_empty: bool = False) -> dict[str, Path]:
    result: dict[str, Path] = {}
    for path in directory.rglob("*"):
        if path.is_symlink():
            raise ValueError(f"network tree must not contain symlinks: {path}")
        if path.is_file():
            result[path.relative_to(directory).as_posix()] = path
    if not result and not allow_empty:
        raise ValueError(f"baseline network directory is empty: {directory}")
    return result


def _write_json_atomic(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
    try:
        temporary.write_text(
            json.dumps(payload, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        replace_with_retry(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _atomic_copy(source: Path, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(f".{destination.name}.{uuid4().hex}.tmp")
    try:
        shutil.copy2(source, temporary)
        replace_with_retry(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)


def _hardlink(source: Path, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    os.link(source, destination)


def _path_under(root: Path, configured: str) -> Path:
    result = (root / configured).resolve()
    try:
        result.relative_to(root.resolve())
    except ValueError as exc:
        raise ValueError(
            f"configured path escapes repository root: {configured}"
        ) from exc
    return result


def _network_directory(
    root: Path,
    config: Cap45Config,
    base: str,
    state: int,
    area: str,
) -> Path:
    relative = config.network_directory_template.format(
        base=base, state=state, area=area
    )
    return _path_under(root, relative)


def _validate_period_files(period_files: dict[str, str]) -> dict[str, str]:
    if len(period_files) != _EXPECTED_PERIOD_COUNT:
        raise ValueError(
            f"expected six configured car period files, found {len(period_files)}"
        )
    if len(set(period_files.values())) != len(period_files):
        raise ValueError("configured car period paths must be unique")
    for period, filename in period_files.items():
        if not period:
            raise ValueError("configured car period names must not be empty")
        _relative_path(filename, filename_only=True)
    return period_files


def _validate_car_key_join(
    connection: duckdb.DuckDBPyConnection,
    edges: Path,
    costs: Path,
) -> None:
    edge_source, cost_source = _sql_path(edges), _sql_path(costs)
    duplicates = connection.execute(f"""
        SELECT
            (SELECT count(*) - count(DISTINCT edge_key)
             FROM read_parquet('{edge_source}') WHERE mode = 'car'),
            (SELECT count(*) - count(DISTINCT edge_key)
             FROM read_parquet('{cost_source}'))
    """).fetchone()
    missing, extra = connection.execute(f"""
        SELECT
            (SELECT count(*)
             FROM read_parquet('{edge_source}') e
             LEFT JOIN read_parquet('{cost_source}') c USING (edge_key)
             WHERE e.mode = 'car' AND c.edge_key IS NULL),
            (SELECT count(*)
             FROM read_parquet('{cost_source}') c
             LEFT JOIN read_parquet('{edge_source}') e USING (edge_key)
             WHERE e.edge_key IS NULL OR e.mode != 'car')
    """).fetchone()
    if any(duplicates) or missing or extra:
        raise ValueError(
            "car cost join must be one-to-one: "
            f"{duplicates[0]} duplicate car edges, {duplicates[1]} duplicate costs, "
            f"{missing} missing costs, {extra} non-car or unmatched costs"
        )


def _time_arrow_type(path: Path, column: str) -> pa.DataType:
    schema = pq.read_schema(path)
    if column not in schema.names:
        raise ValueError(f"{path}: missing required time column {column!r}")
    arrow_type = schema.field(column).type
    if arrow_type not in (pa.float32(), pa.float64()):
        raise ValueError(f"{path}: {column} must be float32 or float64")
    return arrow_type


def _ceil_stored_value(expression: str, duck_type: str) -> str:
    rounded = f"CAST(({expression}) AS {duck_type})"
    infinity = f"CAST('Infinity' AS {duck_type})"
    return (
        f"CASE WHEN CAST({rounded} AS DOUBLE) < ({expression}) "
        f"THEN nextafter({rounded}, {infinity}) ELSE {rounded} END"
    )


def _validate_car_values(
    connection: duckdb.DuckDBPyConnection,
    edges: Path,
    costs: Path,
    *,
    time_column: str,
    allow_zero_length: bool = False,
) -> None:
    edge_source, cost_source = _sql_path(edges), _sql_path(costs)
    length_comparison = "< 0" if allow_zero_length else "<= 0"
    join = f"""
        SELECT count(*)
        FROM read_parquet('{edge_source}') e
        JOIN read_parquet('{cost_source}') c USING (edge_key)
        WHERE e.mode = 'car'
          AND (c.{time_column} IS NULL OR NOT isfinite(c.{time_column})
               OR c.{time_column} < 0 OR e.length_m IS NULL
               OR NOT isfinite(e.length_m) OR e.length_m {length_comparison})
    """
    invalid = connection.execute(join).fetchone()[0]
    if invalid:
        raise ValueError(
            f"{costs}: {invalid} car rows have invalid time or edge length"
        )


def _cap_cost_file(
    connection: duckdb.DuckDBPyConnection,
    *,
    edges: Path,
    source: Path,
    destination: Path,
    time_column: str,
    speed_m_s: float,
    all_modes: bool,
) -> None:
    """Cap car edge travel time in seconds without changing row order."""
    if all_modes:
        validate_edge_cost_join(connection, edges, source)
    else:
        _validate_car_key_join(connection, edges, source)
    _validate_car_values(
        connection, edges, source, time_column=time_column
    )
    arrow_type = _time_arrow_type(source, time_column)
    duck_type = "FLOAT" if arrow_type == pa.float32() else "DOUBLE"
    edge_source, cost_source = _sql_path(edges), _sql_path(source)
    target_time = (
        f"greatest(CAST(c.{time_column} AS DOUBLE), "
        f"CAST(e.length_m AS DOUBLE) / {speed_m_s!r})"
    )
    expression = (
        f"CASE WHEN e.mode = 'car' "
        f"THEN {_ceil_stored_value(target_time, duck_type)} "
        f"ELSE c.{time_column} END"
    )
    temporary = destination.with_name(f".{destination.name}.{uuid4().hex}.tmp.parquet")
    destination.parent.mkdir(parents=True, exist_ok=True)
    try:
        connection.execute(f"""
            COPY (
                WITH source_rows AS (
                    SELECT *, row_number() OVER () - 1 AS __cap45_row
                    FROM read_parquet('{cost_source}')
                )
                SELECT c.* EXCLUDE (__cap45_row)
                    REPLACE ({expression} AS {time_column})
                FROM source_rows c
                JOIN read_parquet('{edge_source}') e USING (edge_key)
                ORDER BY c.__cap45_row
            ) TO '{_sql_path(temporary)}'
            (FORMAT PARQUET, COMPRESSION ZSTD)
        """)
        expected_schema = pq.read_schema(source)
        actual_schema = pq.read_schema(temporary)
        if not expected_schema.equals(actual_schema, check_metadata=False):
            raise ValueError(f"{source}: cap changed the cost table schema")
        if (
            pq.ParquetFile(source).metadata.num_rows
            != pq.ParquetFile(temporary).metadata.num_rows
        ):
            raise ValueError(f"{source}: cap changed the cost row count")
        replace_with_retry(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)


def _apportion_split_costs(
    connection: duckdb.DuckDBPyConnection,
    *,
    split_edges: Path,
    original_split_costs: Path,
    original_parent_costs: Path,
    capped_parent_costs: Path,
    destination: Path,
) -> None:
    """Scale split free-flow costs by the original per-parent split fractions."""
    validate_edge_cost_join(connection, split_edges, original_split_costs)
    split_edges_sql = _sql_path(split_edges)
    split_costs_sql = _sql_path(original_split_costs)
    parent_costs_sql = _sql_path(original_parent_costs)
    capped_parent_sql = _sql_path(capped_parent_costs)
    _validate_car_values(
        connection,
        split_edges,
        original_split_costs,
        time_column="car_time_s",
        allow_zero_length=True,
    )
    missing_parent = connection.execute(f"""
        SELECT count(*)
        FROM read_parquet('{split_edges_sql}') e
        LEFT JOIN read_parquet('{parent_costs_sql}') p
          ON p.edge_key = split_part(e.edge_key, '#', 1)
        WHERE p.edge_key IS NULL
    """).fetchone()[0]
    invalid_parent = connection.execute(f"""
        SELECT count(*)
        FROM read_parquet('{split_edges_sql}') e
        JOIN read_parquet('{parent_costs_sql}') p
          ON p.edge_key = split_part(e.edge_key, '#', 1)
        JOIN read_parquet('{split_costs_sql}') c ON c.edge_key = e.edge_key
        WHERE e.mode = 'car'
          AND (p.car_time_s IS NULL OR NOT isfinite(p.car_time_s)
               OR p.car_time_s < 0 OR p.length_m IS NULL
               OR NOT isfinite(p.length_m) OR p.length_m <= 0
               OR c.length_m IS NULL OR NOT isfinite(c.length_m)
               OR c.length_m < 0 OR c.car_time_s IS NULL
               OR NOT isfinite(c.car_time_s) OR c.car_time_s < 0)
    """).fetchone()[0]
    if missing_parent or invalid_parent:
        raise ValueError(
            "split-to-parent join is invalid: "
            f"{missing_parent} missing parents, {invalid_parent} invalid car rows"
        )
    arrow_type = _time_arrow_type(original_split_costs, "car_time_s")
    duck_type = "FLOAT" if arrow_type == pa.float32() else "DOUBLE"
    temporary = destination.with_name(f".{destination.name}.{uuid4().hex}.tmp.parquet")
    destination.parent.mkdir(parents=True, exist_ok=True)
    try:
        connection.execute(f"""
            COPY (
                WITH split_rows AS (
                    SELECT *, row_number() OVER () - 1 AS __cap45_row
                    FROM read_parquet('{split_costs_sql}')
                )
                SELECT c.* EXCLUDE (__cap45_row)
                    REPLACE (
                        CASE WHEN e.mode = 'car' THEN
                            {
            _ceil_stored_value(
                "CASE WHEN p.car_time_s > 0 "
                "THEN CAST(c.car_time_s AS DOUBLE) "
                "/ CAST(p.car_time_s AS DOUBLE) "
                "* CAST(capped.car_time_s AS DOUBLE) "
                "ELSE CAST(c.length_m AS DOUBLE) "
                "/ CAST(p.length_m AS DOUBLE) "
                "* CAST(capped.car_time_s AS DOUBLE) END",
                duck_type,
            )
        }
                        ELSE c.car_time_s END AS car_time_s
                    )
                FROM split_rows c
                JOIN read_parquet('{split_edges_sql}') e USING (edge_key)
                JOIN read_parquet('{parent_costs_sql}') p
                  ON p.edge_key = split_part(e.edge_key, '#', 1)
                JOIN read_parquet('{capped_parent_sql}') capped
                  ON capped.edge_key = p.edge_key
                ORDER BY c.__cap45_row
            ) TO '{_sql_path(temporary)}'
            (FORMAT PARQUET, COMPRESSION ZSTD)
        """)
        expected_schema = pq.read_schema(original_split_costs)
        actual_schema = pq.read_schema(temporary)
        if not expected_schema.equals(actual_schema, check_metadata=False):
            raise ValueError(
                f"{original_split_costs}: split apportionment changed the schema"
            )
        if (
            pq.ParquetFile(original_split_costs).metadata.num_rows
            != pq.ParquetFile(temporary).metadata.num_rows
        ):
            raise ValueError(
                f"{original_split_costs}: split apportionment changed row count"
            )
        replace_with_retry(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)


def _member_costs(
    connection: duckdb.DuckDBPyConnection,
    *,
    graph: CSRGraph,
    split_edges: Path,
    split_costs: Path,
) -> np.ndarray:
    members = graph.member_edge_rows
    if (
        graph.member_offsets[0] != 0
        or graph.member_offsets[-1] != len(members)
        or len(graph.member_offsets) != len(graph.indices) + 1
        or np.any(np.diff(graph.member_offsets) <= 0)
        or len(members) != len(np.unique(members))
    ):
        raise ValueError("car_local graph member rows are invalid")
    if len(members) == 0:
        if len(graph.indices):
            raise ValueError("car_local graph has arcs without member edges")
        return np.empty(0, dtype=np.float64)
    member_table = pa.table(
        {
            "member_position": pa.array(np.arange(len(members), dtype=np.int64)),
            "edge_row": pa.array(members, type=pa.int64()),
        }
    )
    connection.register("_cap45_members", member_table)
    split_edge_source, split_cost_source = (
        _sql_path(split_edges),
        _sql_path(split_costs),
    )
    try:
        table = connection.execute(f"""
            WITH ranked_edges AS (
                SELECT row_number() OVER () - 1 AS edge_row, edge_key,
                       mode, highway, motorroad
                FROM read_parquet('{split_edge_source}')
            )
            SELECT m.member_position, m.edge_row, e.mode,
                   ({CAR_LOCAL_EDGE_PREDICATE_SQL}) AS is_local, c.car_time_s
            FROM _cap45_members m
            LEFT JOIN ranked_edges e USING (edge_row)
            LEFT JOIN read_parquet('{split_cost_source}') c USING (edge_key)
            ORDER BY m.member_position
        """).to_arrow_table()
    finally:
        connection.unregister("_cap45_members")
    positions = np.asarray(
        table["member_position"].to_numpy(zero_copy_only=False), dtype=np.int64
    )
    rows = np.asarray(table["edge_row"].to_numpy(zero_copy_only=False), dtype=np.int64)
    if (
        len(table) != len(members)
        or not np.array_equal(positions, np.arange(len(members), dtype=np.int64))
        or not np.array_equal(rows, members)
    ):
        raise ValueError("graph member rows do not map one-to-one to split edge rows")
    modes = table["mode"].to_pylist()
    if any(mode != "car" for mode in modes):
        raise ValueError("car_local graph member row refers to a non-car edge")
    local = np.asarray(table["is_local"].to_numpy(zero_copy_only=False), dtype=bool)
    if not np.all(local):
        raise ValueError("car_local graph member row refers to an excluded trunk edge")
    values = pc.cast(table["car_time_s"], pa.float64())
    if values.null_count:
        raise ValueError("car_local graph member row has no split-edge cost")
    member_times = np.asarray(values.to_numpy(zero_copy_only=False), dtype=np.float64)
    if not np.isfinite(member_times).all() or np.any(member_times < 0):
        raise ValueError("car_local graph member costs must be finite and nonnegative")
    return member_times


@njit(cache=True)
def _sum_member_times(times: np.ndarray, offsets: np.ndarray) -> np.ndarray:
    """Sum member-edge travel times sequentially in float64 (seconds)."""
    sums = np.empty(len(offsets) - 1, dtype=np.float64)
    for arc in range(len(sums)):
        total = 0.0
        for member in range(offsets[arc], offsets[arc + 1]):
            total += times[member]
        sums[arc] = total
    return sums


def _rebuild_graph(
    connection: duckdb.DuckDBPyConnection,
    *,
    source_graph: Path,
    destination_graph: Path,
    split_edges: Path,
    original_split_costs: Path,
    capped_split_costs: Path,
) -> None:
    graph = load_graph(source_graph)
    if graph.mode != "car_local" or "time_s" not in graph.weights:
        raise ValueError("configured graph must be a car_local archive with time_s")
    original_members = _member_costs(
        connection,
        graph=graph,
        split_edges=split_edges,
        split_costs=original_split_costs,
    )
    capped_members = _member_costs(
        connection,
        graph=graph,
        split_edges=split_edges,
        split_costs=capped_split_costs,
    )
    if len(graph.indices):
        original_sums = _sum_member_times(original_members, graph.member_offsets)
        capped_sums = _sum_member_times(capped_members, graph.member_offsets)
        original_arc_times = original_sums.astype(np.float32)
        capped_arc_times = capped_sums.astype(np.float32)
        round_up = capped_arc_times.astype(np.float64) < capped_sums
        capped_arc_times[round_up] = np.nextafter(
            capped_arc_times[round_up], np.float32(np.inf)
        )
    else:
        original_sums = np.empty(0, dtype=np.float64)
        original_arc_times = np.empty(0, dtype=np.float32)
        capped_arc_times = np.empty(0, dtype=np.float32)
    if not np.array_equal(original_arc_times, graph.weights["time_s"]):
        raise ValueError(
            "car_local graph member costs do not reproduce its original arc times"
        )
    if np.any(capped_arc_times < original_arc_times):
        raise ValueError("cap unexpectedly reduced a car_local arc time")
    weights = dict(graph.weights)
    weights["time_s"] = capped_arc_times
    updated = CSRGraph(**{**graph.__dict__, "weights": weights})
    save_graph(updated, destination_graph)


def _checkpoint_fingerprint(
    *,
    state: int,
    config: Cap45Config,
    period_files: dict[str, str],
    input_hashes: dict[str, str],
) -> str:
    document = {
        "state": state,
        "config": config.model_dump(mode="json"),
        "period_files": period_files,
        "input_hashes": input_hashes,
    }
    return hashlib.sha256(
        json.dumps(document, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def _scenario_hashes(destination: Path, names: set[str]) -> dict[str, str]:
    hashes: dict[str, str] = {}
    for relative in sorted(names):
        path = destination / PurePosixPath(relative)
        if not path.is_file() or path.is_symlink():
            raise ValueError(f"prepared scenario input is missing or unsafe: {path}")
        hashes[relative] = _sha256(path)
    return hashes


def _validate_references(
    source: Path,
    destination: Path,
    expected_hashes: dict[str, str],
) -> None:
    for relative, expected_hash in expected_hashes.items():
        baseline = source / PurePosixPath(relative)
        reference = destination / PurePosixPath(relative)
        if (
            not baseline.is_file()
            or not reference.is_file()
            or reference.is_symlink()
            or not os.path.samefile(baseline, reference)
            or _sha256(baseline) != expected_hash
            or _sha256(reference) != expected_hash
        ):
            raise ValueError(
                f"cap45 baseline reference is stale or changed: {relative}"
            )


def _rebuilt_products(settings: GridGraphConfig) -> set[str]:
    """Files that must not be copied as if they were capped car layers."""
    names = {
        "trunk_links_pattern", "trunk_nodes_pattern", "trunk_checkpoint_pattern",
        "car_grid_edges_pattern", "car_grid_splits_pattern",
        "car_grid_unreached_pattern", "trunk_connectors_pattern",
        "trunk_connector_unreached_pattern", "trunk_bridges_pattern",
        "trunk_connectors_block5_pattern", "trunk_connector_unreached_block5_pattern",
        "trunk_connectors_block5_transit_pattern",
        "trunk_connector_unreached_block5_transit_pattern",
    }
    for suffix in ("", "_block5", "_block5_transit"):
        names.update({
            f"combined_car_nodes{suffix}_pattern",
            f"combined_car_outside{suffix}_pattern",
            f"combined_car_before_bridges_outside{suffix}_pattern",
        })
    products = {getattr(settings, name) for name in names}
    for suffix in ("", "_block5", "_block5_transit"):
        graph = getattr(settings, f"combined_car_graph{suffix}_pattern")
        products.add(f"graph/{graph}")
    return products


def _assert_no_extra_files(
    destination: Path, source_names: set[str], checkpoint_name: str
) -> None:
    existing = (
        set(_tree_files(destination, allow_empty=True))
        if destination.exists()
        else set()
    )
    extra = existing - source_names - {checkpoint_name}
    if extra:
        raise ValueError(
            "scenario directory contains files not owned by cap45: "
            + ", ".join(sorted(extra)[:5])
        )


def _append_log(path: Path, message: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as stream:
        stream.write(f"{datetime.now(timezone.utc).isoformat()} {message}\n")


def _write_summary(path: Path, lines: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
    try:
        temporary.write_text("\n".join(lines) + "\n", encoding="utf-8")
        replace_with_retry(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _preserve_baseline_grid_logs(
    root: Path,
    log_directory: str,
    backup_directory: str,
) -> int:
    """Keep shared grid-stage logs before the scenario reuses their filenames."""
    source_directory = _path_under(root, log_directory)
    target_directory = _path_under(root, backup_directory)
    if not source_directory.is_dir():
        return 0
    copied = 0
    for source in sorted(source_directory.iterdir()):
        if (
            not source.is_file()
            or source.suffix not in {".log", ".md"}
            or "_grid_" not in source.name
        ):
            continue
        target = target_directory / source.name
        if target.exists():
            if _sha256(target) != _sha256(source):
                raise ValueError(f"baseline grid-log backup differs: {target}")
            continue
        _atomic_copy(source, target)
        copied += 1
    return copied


def prepare_cap45(
    state: int,
    *,
    root: Path = Path("."),
    source_area: str | None = None,
    scenario_area: str | None = None,
) -> dict[str, object]:
    """Create or safely resume capped network costs and local graph (seconds)."""
    root = root.resolve()
    config_path = root / "config" / "cap45.yaml"
    pilot_path = root / "config" / "pilot.yaml"
    network_path = root / "config" / "network.yaml"
    config = _load_cap45_config(config_path)
    if source_area is not None or scenario_area is not None:
        config = Cap45Config.model_validate({
            **config.model_dump(mode="json"),
            **({"source_area": source_area} if source_area is not None else {}),
            **(
                {"scenario_area": scenario_area}
                if scenario_area is not None else {}
            ),
        })
    pilot = load_pilot_config(pilot_path)
    network = load_network_config(network_path)
    if state not in pilot.years or state not in network.states:
        raise ValueError(f"unsupported cap45 state: {state}")
    period_files = _validate_period_files(network.gridgraph.car_grid_period_files)
    source = _network_directory(
        root, config, pilot.paths["base"], state, config.source_area
    )
    destination = _network_directory(
        root, config, pilot.paths["base"], state, config.scenario_area
    )
    if (
        source == destination
        or source in destination.parents
        or destination in source.parents
    ):
        raise ValueError("scenario directory must not overlap the baseline network")
    if not source.is_dir():
        raise FileNotFoundError(f"baseline network directory is missing: {source}")
    baseline_files = _tree_files(source)
    checkpoint_name = config.files.checkpoint
    if checkpoint_name in baseline_files:
        raise ValueError("baseline contains the configured cap45 checkpoint path")
    required = {
        config.files.edges,
        config.files.edge_costs,
        config.files.car_costs,
        config.files.split_edges,
        config.files.split_edge_costs,
        config.files.car_local_graph,
        *period_files.values(),
    }
    missing = required - baseline_files.keys()
    if missing:
        raise FileNotFoundError(
            "baseline network is missing configured products: "
            + ", ".join(sorted(missing))
        )

    file_hashes = {
        relative: _sha256(path) for relative, path in sorted(baseline_files.items())
    }
    input_hashes = {
        "cap45_config": _sha256(config_path),
        "pilot_config": _sha256(pilot_path),
        "network_config": _sha256(network_path),
        **{f"baseline:{name}": digest for name, digest in file_hashes.items()},
    }
    fingerprint = _checkpoint_fingerprint(
        state=state,
        config=config,
        period_files=period_files,
        input_hashes=input_hashes,
    )
    checkpoint = destination / checkpoint_name
    log_dir = _path_under(root, config.log_directory)
    stamp = date.today().isoformat()
    log_path = log_dir / f"{stamp}_cap45_prepare.log"
    summary_path = log_dir / f"{stamp}_cap45_prepare_summary.md"
    status = "failed"
    warning = ""
    backed_up_logs = 0
    started = time.perf_counter()
    checkpoint_data: dict[str, Any] | None = None
    _append_log(log_path, f"Started state={state} area={config.scenario_area}")
    try:
        if destination.exists():
            if not checkpoint.is_file():
                if any(destination.iterdir()):
                    raise ValueError(
                        "refusing to overwrite unmarked scenario directory: "
                        f"{destination}"
                    )
            else:
                checkpoint_data = json.loads(checkpoint.read_text(encoding="utf-8"))
                if checkpoint_data.get("fingerprint") != fingerprint:
                    raise ValueError(
                        "scenario checkpoint does not match current baseline/config; "
                        "preserving existing scenario"
                    )
                if checkpoint_data.get("status") == "complete":
                    expected_hashes = checkpoint_data.get("output_hashes")
                    reference_hashes = checkpoint_data.get("reference_hashes")
                    if not isinstance(reference_hashes, dict):
                        raise ValueError("cap45 checkpoint has no reference provenance")
                    _validate_references(source, destination, reference_hashes)
                    actual_hashes = _scenario_hashes(
                        destination, required | set(reference_hashes)
                    )
                    if actual_hashes != expected_hashes:
                        raise ValueError(
                            "completed scenario products changed since preparation; "
                            "refusing to overwrite them"
                        )
                    status = "skipped"
                    _append_log(log_path, "Completed checkpoint matched; skipped")
                    return {
                        "status": status,
                        "scenario": destination,
                        "summary": summary_path,
                    }
        else:
            destination.mkdir(parents=True)

        _assert_no_extra_files(destination, set(baseline_files), checkpoint_name)
        backed_up_logs = _preserve_baseline_grid_logs(
            root,
            config.log_directory,
            config.baseline_grid_logs_backup_directory,
        )
        _append_log(log_path, f"Preserved {backed_up_logs} shared baseline grid logs")
        checkpoint_data = {
            "fingerprint": fingerprint,
            "state": state,
            "scenario_area": config.scenario_area,
            "speed_kmh": config.speed_kmh,
            "status": "preparing",
            "referenced_files": [],
        }
        _write_json_atomic(checkpoint, checkpoint_data)
        rebuilt = _rebuilt_products(network.gridgraph) | {
            config.files.edge_costs, config.files.car_costs,
            config.files.split_edge_costs, config.files.car_local_graph,
            *period_files.values(),
        }
        copied_inputs = {
            name: path for name, path in baseline_files.items()
            if name not in rebuilt
        }
        reference_hashes = {
            relative: file_hashes[relative] for relative in copied_inputs
        }
        for index, (relative, source_file) in enumerate(
            sorted(copied_inputs.items()), 1
        ):
            target = destination / PurePosixPath(relative)
            if target.is_symlink():
                raise ValueError(f"scenario path must not be a symlink: {target}")
            if (
                target.is_file()
                and os.path.samefile(source_file, target)
                and _sha256(target) == file_hashes[relative]
            ):
                pass
            else:
                target.unlink(missing_ok=True)
                _hardlink(source_file, target)
            checkpoint_data["referenced_files"] = [
                *checkpoint_data["referenced_files"],
                relative,
            ]
            checkpoint_data["reference_hashes"] = {
                name: digest
                for name, digest in reference_hashes.items()
                if name in checkpoint_data["referenced_files"]
            }
            _write_json_atomic(checkpoint, checkpoint_data)
            if index % 100 == 0:
                _append_log(
                    log_path,
                    f"Referenced {index}/{len(copied_inputs)} baseline files",
                )

        output_files: list[tuple[Path, Path, str, bool]] = [
            (
                source / config.files.edges,
                destination / config.files.edge_costs,
                "car_time_s",
                True,
            ),
            (
                source / config.files.edges,
                destination / config.files.car_costs,
                "time_s",
                False,
            ),
        ]
        output_files.extend(
            (
                source / config.files.edges,
                destination / relative,
                "time_s",
                False,
            )
            for relative in period_files.values()
        )
        connection = duckdb.connect()
        try:
            for edge_path, output_path, time_column, all_modes in output_files:
                original_path = source / output_path.relative_to(destination)
                _cap_cost_file(
                    connection,
                    edges=edge_path,
                    source=original_path,
                    destination=output_path,
                    time_column=time_column,
                    speed_m_s=config.speed_kmh / 3.6,
                    all_modes=all_modes,
                )
            _apportion_split_costs(
                connection,
                split_edges=source / config.files.split_edges,
                original_split_costs=source / config.files.split_edge_costs,
                original_parent_costs=source / config.files.edge_costs,
                capped_parent_costs=destination / config.files.edge_costs,
                destination=destination / config.files.split_edge_costs,
            )
            graph_output = destination / config.files.car_local_graph
            _rebuild_graph(
                connection,
                source_graph=source / config.files.car_local_graph,
                destination_graph=graph_output,
                split_edges=source / config.files.split_edges,
                original_split_costs=source / config.files.split_edge_costs,
                capped_split_costs=destination / config.files.split_edge_costs,
            )
        finally:
            connection.close()

        _validate_references(source, destination, reference_hashes)
        _assert_no_extra_files(destination, set(baseline_files), checkpoint_name)
        output_hashes = _scenario_hashes(
            destination, required | set(reference_hashes)
        )
        checkpoint_data.update(
            {
                "status": "complete",
                "referenced_files": sorted(reference_hashes),
                "reference_hashes": reference_hashes,
                "output_hashes": output_hashes,
                "completed_at_utc": datetime.now(timezone.utc).isoformat(),
            }
        )
        _write_json_atomic(checkpoint, checkpoint_data)
        status = "written"
        _append_log(
            log_path,
            f"Prepared {len(baseline_files)} files at {config.speed_kmh:g} km/h "
            "with baseline references",
        )
        return {
            "status": status,
            "scenario": destination,
            "summary": summary_path,
            "file_count": len(baseline_files),
            "referenced_file_count": len(reference_hashes),
            "period_count": len(period_files),
        }
    except Exception as exc:
        warning = f"{type(exc).__name__}: {exc}"
        if (
            checkpoint_data is not None
            and checkpoint_data.get("fingerprint") == fingerprint
            and checkpoint_data.get("status") != "complete"
        ):
            checkpoint_data.update(
                {
                    "status": "failed",
                    "error": f"{type(exc).__name__}: {exc}",
                }
            )
            _write_json_atomic(checkpoint, checkpoint_data)
        _append_log(log_path, f"ERROR {type(exc).__name__}: {exc}")
        raise
    finally:
        elapsed = time.perf_counter() - started
        _write_summary(
            summary_path,
            [
                "# cap45 COST PREPARATION",
                "",
                f"- State / scenario: {state} / {config.scenario_area}",
                f"- Status: {status}",
                f"- Maximum car-edge speed: {config.speed_kmh:g} km/h",
                f"- Configured period files: {len(period_files)}",
                f"- Baseline grid logs archived: {backed_up_logs}",
                f"- Baseline: `{source}`",
                f"- Scenario: `{destination}`",
                f"- Elapsed: {elapsed:.3f} s",
                f"- Warning: {warning or 'none'}",
                f"- Log: `{log_path}`",
            ],
        )


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    prepare = commands.add_parser("prepare", help="prepare capped pilot costs")
    prepare.add_argument("--state", type=int, required=True)
    prepare.add_argument("--root", type=Path, default=Path.cwd())
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    result = prepare_cap45(args.state, root=args.root)
    print(f"cap45 preparation {result['status']}: {result['scenario']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
