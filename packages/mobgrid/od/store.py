"""Checkpointed Parquet storage and section 10 unit conversion."""

from __future__ import annotations

import json
import math
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import duckdb
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
from common.fileio import replace_with_retry

Mode = Literal["car", "bike", "walk"]
_UINT16_MAX = np.iinfo(np.uint16).max
_INT16_MIN = np.iinfo(np.int16).min
_INT16_MAX = np.iinfo(np.int16).max
_BASE_ENERGY_UNIT_KJ = 0.1


def raw_od_schema(mode: Mode) -> pa.Schema:
    """Unquantized O-D path costs, retained until a run-wide energy unit is known."""
    fields = [
        ("origin_cell", pa.int64()),
        ("destination_cell", pa.int64()),
        ("level", pa.uint16()),
        ("time_s", pa.float64()),
        ("network_time_s", pa.float64()),
        ("distance_m", pa.float64()),
        ("energy_kj", pa.float64()),
    ]
    if mode == "bike":
        fields.extend(
            [
                ("energy_body_kj", pa.float64()),
                ("energy_fixed_kj", pa.float64()),
            ]
        )
    return pa.schema(fields)


def curve_schema(*, raw: bool) -> pa.Schema:
    """Long-form non-cumulative opportunity curves."""
    return pa.schema(
        [
            ("origin_cell", pa.int64()),
            ("metric", pa.string()),
            ("type", pa.string()),
            ("bin", pa.uint32()),
            ("count", pa.float64() if raw else pa.float32()),
        ]
    )


def raw_nearest_schema() -> pa.Schema:
    """Unquantized nearest destination costs and equipment counts."""
    return pa.schema(
        [
            ("origin_cell", pa.int64()),
            ("type", pa.string()),
            ("rank", pa.uint32()),
            ("destination_cell", pa.int64()),
            ("time_s", pa.float64()),
            ("distance_m", pa.float64()),
            ("energy_kj", pa.float64()),
            ("count", pa.uint32()),
        ]
    )


def output_od_schema(mode: Mode) -> pa.Schema:
    """Section 10.3 costs; bike parts are signed for section 9.7 downhill work."""
    fields = [
        ("origin_cell", pa.int64()),
        ("destination_cell", pa.int64()),
        ("level", pa.uint16()),
        ("time_10s", pa.uint16()),
        ("network_time_10s", pa.uint16()),
        ("distance_10m", pa.uint16()),
        ("energy_100j", pa.uint16()),
    ]
    if mode == "bike":
        fields.extend(
            [
                ("energy_body_100j", pa.int16()),
                ("energy_fixed_100j", pa.int16()),
            ]
        )
    return pa.schema(fields)


def output_curve_schema() -> pa.Schema:
    return curve_schema(raw=False)


def output_nearest_schema() -> pa.Schema:
    return pa.schema(
        [
            ("origin_cell", pa.int64()),
            ("type", pa.string()),
            ("rank", pa.uint32()),
            ("destination_cell", pa.int64()),
            ("time_10s", pa.uint16()),
            ("distance_10m", pa.uint16()),
            ("energy_100j", pa.uint16()),
            ("count", pa.uint32()),
        ]
    )


def quantize_uint16(values: np.ndarray, unit: float) -> np.ndarray:
    """Round non-negative SI values to a declared unit, rejecting uint16 overflow."""
    return _quantize_integer(values, unit, np.uint16)


def quantize_int16(values: np.ndarray, unit: float) -> np.ndarray:
    """Round signed section 9.7 bike energy parts, rejecting int16 overflow."""
    return _quantize_integer(values, unit, np.int16)


def _quantize_integer(
    values: np.ndarray, unit: float, dtype: type[np.uint16] | type[np.int16]
) -> np.ndarray:
    """Convert finite costs to integer units without wrapping or clipping."""
    values = np.asarray(values, dtype=np.float64)
    if (
        not np.isfinite(unit)
        or unit <= 0
        or not np.isfinite(values).all()
    ):
        raise ValueError("values must be finite and storage unit finite and positive")
    if dtype is np.uint16 and np.any(values < 0):
        raise ValueError("unsigned values must be non-negative")
    quantized = np.rint(values / unit)
    limits = np.iinfo(dtype)
    if np.any(quantized < limits.min) or np.any(quantized > limits.max):
        raise OverflowError(
            f"quantized value exceeds {np.dtype(dtype).name} storage range"
        )
    return quantized.astype(dtype)


def energy_unit_for(max_energy_kj: float) -> float:
    """Choose the finest decimal-kJ unit that fits the full run in uint16."""
    if not math.isfinite(max_energy_kj) or max_energy_kj < 0:
        raise ValueError("maximum energy must be finite and non-negative")
    unit = _BASE_ENERGY_UNIT_KJ
    while np.rint(max_energy_kj / unit) > _UINT16_MAX:
        unit *= 10
        if not math.isfinite(unit):
            raise OverflowError("energy cannot be represented in uint16")
    return unit


def with_energy_unit(
    schema: pa.Schema,
    unit_kj: float,
    extra_metadata: dict[str, str] | None = None,
) -> pa.Schema:
    """Attach the run-wide energy scale and optional definitions to Parquet metadata."""
    metadata = dict(schema.metadata or {})
    metadata[b"energy_unit_kj"] = format(unit_kj, ".12g").encode()
    if extra_metadata:
        metadata.update(
            {key.encode(): value.encode() for key, value in extra_metadata.items()}
        )
    return schema.with_metadata(metadata)


class RawTileWriter:
    """Atomically stage the three raw product files for one origin tile."""

    def __init__(self, directory: Path, mode: Mode) -> None:
        directory.mkdir(parents=True, exist_ok=True)
        self.directory = directory
        self.schemas = (
            raw_od_schema(mode),
            curve_schema(raw=True),
            raw_nearest_schema(),
        )
        self.names = ("od_raw.parquet", "curves_raw.parquet", "nearest_raw.parquet")
        self.temporary = tempfile.TemporaryDirectory(
            prefix=".od-tile-", dir=directory
        )
        self.staged = tuple(Path(self.temporary.name) / name for name in self.names)
        self.writers = tuple(
            pq.ParquetWriter(path, schema, compression="zstd")
            for path, schema in zip(self.staged, self.schemas, strict=True)
        )
        self.closed = False

    def append(
        self,
        od: pa.Table,
        curves: pa.Table,
        nearest: pa.Table,
    ) -> None:
        if self.closed:
            raise ValueError("tile writer is closed")
        for writer, table in zip(
            self.writers, (od, curves, nearest), strict=True
        ):
            if table.num_rows:
                writer.write_table(table)

    def commit(self) -> tuple[Path, ...]:
        if self.closed:
            raise ValueError("tile writer is closed")
        for writer in self.writers:
            writer.close()
        outputs = tuple(self.directory / name for name in self.names)
        for staged, output in zip(self.staged, outputs, strict=True):
            replace_with_retry(staged, output)
        self.temporary.cleanup()
        self.closed = True
        return outputs

    def abort(self) -> None:
        if self.closed:
            return
        for writer in self.writers:
            writer.close()
        self.temporary.cleanup()
        self.closed = True


def checkpoint_matches(
    marker: Path, fingerprint: str, outputs: tuple[Path, ...]
) -> bool:
    """Return whether a tile marker still describes all its raw Parquet files."""
    metadata = read_checkpoint(marker)
    if metadata is None:
        return False
    if metadata.get("fingerprint") != fingerprint:
        return False
    recorded = metadata.get("outputs")
    if not isinstance(recorded, list) or len(recorded) != len(outputs):
        return False
    for path, item in zip(outputs, recorded, strict=True):
        try:
            stat = path.stat()
        except OSError:
            return False
        if item != {
            "path": str(path),
            "size": stat.st_size,
            "mtime_ns": stat.st_mtime_ns,
        }:
            return False
    return True


def read_checkpoint(marker: Path) -> dict[str, object] | None:
    """Read checkpoint metadata or return ``None`` for an absent/invalid marker."""
    try:
        metadata = json.loads(marker.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return metadata if isinstance(metadata, dict) else None


def write_checkpoint(
    marker: Path,
    fingerprint: str,
    outputs: tuple[Path, ...],
    *,
    stats: dict[str, int | float] | None = None,
) -> None:
    """Atomically record a completed origin tile."""
    metadata = {
        "fingerprint": fingerprint,
        "outputs": [
            {
                "path": str(path),
                "size": path.stat().st_size,
                "mtime_ns": path.stat().st_mtime_ns,
            }
            for path in outputs
        ],
        "stats": stats or {},
    }
    marker.parent.mkdir(parents=True, exist_ok=True)
    temporary = marker.with_name(marker.name + ".tmp")
    temporary.write_text(json.dumps(metadata, sort_keys=True), encoding="utf-8")
    replace_with_retry(temporary, marker)


@dataclass(frozen=True)
class FinalizedTile:
    """Final Parquet file counts and byte sizes for one tile."""

    tile: str
    rows: dict[str, int]
    bytes: dict[str, int]


@dataclass(frozen=True)
class FinalizedRun:
    """Run-wide scale and rows overflowing total or component storage at 0.1 kJ."""

    energy_unit_kj: float
    overflow_rows_at_100j: int
    tiles: tuple[FinalizedTile, ...]
    maximum_bins: dict[str, int]


def _parquet_sources(paths: tuple[Path, ...]) -> str:
    if not paths:
        raise ValueError("at least one tile file is required")
    literals = [
        "'" + path.resolve().as_posix().replace("'", "''") + "'" for path in paths
    ]
    return "[" + ", ".join(literals) + "]"


def _energy_run_metrics(
    connection: duckdb.DuckDBPyConnection,
    od_paths: tuple[Path, ...],
    nearest_paths: tuple[Path, ...],
    curve_paths: tuple[Path, ...],
    mode: Mode,
) -> tuple[float, int, dict[str, int]]:
    od_source = _parquet_sources(od_paths)
    nearest_source = _parquet_sources(nearest_paths)
    maxima = [
        float(connection.execute(
            f"SELECT coalesce(max(energy_kj), 0) "
            f"FROM read_parquet({source})"
        ).fetchone()[0])
        for source in (od_source, nearest_source)
    ]
    energy_unit_kj = energy_unit_for(max(maxima))
    od_overflow = ""
    if mode == "bike":
        minimum, maximum = connection.execute(f"""
            SELECT coalesce(min(least(energy_body_kj, energy_fixed_kj)), 0),
                   coalesce(max(greatest(energy_body_kj, energy_fixed_kj)), 0)
            FROM read_parquet({od_source})
        """).fetchone()
        if not math.isfinite(minimum) or not math.isfinite(maximum):
            raise ValueError("bike energy components must be finite")
        while (
            np.rint(minimum / energy_unit_kj) < _INT16_MIN
            or np.rint(maximum / energy_unit_kj) > _INT16_MAX
        ):
            energy_unit_kj *= 10
        od_overflow = (
            f" OR round_even(energy_body_kj / {_BASE_ENERGY_UNIT_KJ}, 0)"
            f" NOT BETWEEN {_INT16_MIN} AND {_INT16_MAX}"
            f" OR round_even(energy_fixed_kj / {_BASE_ENERGY_UNIT_KJ}, 0)"
            f" NOT BETWEEN {_INT16_MIN} AND {_INT16_MAX}"
        )
    overflow_counts = [
        int(connection.execute(
            f"SELECT count(*) FROM read_parquet({source}) "
            f"WHERE round_even(energy_kj / {_BASE_ENERGY_UNIT_KJ}, 0) > {_UINT16_MAX}"
            f"{od_overflow if index == 0 else ''}"
        ).fetchone()[0])
        for index, source in enumerate((od_source, nearest_source))
    ]
    curve_source = _parquet_sources(curve_paths)
    maximum_bins = {
        str(metric): int(max_bin)
        for metric, max_bin in connection.execute(f"""
            SELECT metric, coalesce(max(bin), 0)
            FROM read_parquet({curve_source})
            GROUP BY metric
        """).fetchall()
    }
    return (
        energy_unit_kj,
        sum(overflow_counts),
        maximum_bins,
    )


def _write_final_tile(
    raw_directory: Path,
    output_directory: Path,
    mode: Mode,
    energy_unit_kj: float,
    energy_metadata: dict[str, str] | None = None,
) -> FinalizedTile:
    raw_od = pq.read_table(raw_directory / "od_raw.parquet")
    raw_curves = pq.read_table(raw_directory / "curves_raw.parquet")
    raw_nearest = pq.read_table(raw_directory / "nearest_raw.parquet")

    od_columns: dict[str, object] = {
        "origin_cell": raw_od.column("origin_cell"),
        "destination_cell": raw_od.column("destination_cell"),
        "level": raw_od.column("level"),
        "time_10s": quantize_uint16(
            raw_od.column("time_s").to_numpy(), 10.0
        ),
        "network_time_10s": quantize_uint16(
            raw_od.column("network_time_s").to_numpy(), 10.0
        ),
        "distance_10m": quantize_uint16(
            raw_od.column("distance_m").to_numpy(), 10.0
        ),
        "energy_100j": quantize_uint16(
            raw_od.column("energy_kj").to_numpy(), energy_unit_kj
        ),
    }
    if mode == "bike":
        od_columns["energy_body_100j"] = quantize_int16(
            raw_od.column("energy_body_kj").to_numpy(), energy_unit_kj
        )
        od_columns["energy_fixed_100j"] = quantize_int16(
            raw_od.column("energy_fixed_kj").to_numpy(), energy_unit_kj
        )
    od_table = pa.Table.from_pydict(
        od_columns,
        schema=with_energy_unit(
            output_od_schema(mode), energy_unit_kj, energy_metadata
        ),
    )
    curve_table = pa.Table.from_pydict(
        {
            "origin_cell": raw_curves.column("origin_cell"),
            "metric": raw_curves.column("metric"),
            "type": raw_curves.column("type"),
            "bin": raw_curves.column("bin"),
            "count": raw_curves.column("count").cast(pa.float32()),
        },
        schema=output_curve_schema(),
    )
    nearest_table = pa.Table.from_pydict(
        {
            "origin_cell": raw_nearest.column("origin_cell"),
            "type": raw_nearest.column("type"),
            "rank": raw_nearest.column("rank"),
            "destination_cell": raw_nearest.column("destination_cell"),
            "time_10s": quantize_uint16(
                raw_nearest.column("time_s").to_numpy(), 10.0
            ),
            "distance_10m": quantize_uint16(
                raw_nearest.column("distance_m").to_numpy(), 10.0
            ),
            "energy_100j": quantize_uint16(
                raw_nearest.column("energy_kj").to_numpy(), energy_unit_kj
            ),
            "count": raw_nearest.column("count"),
        },
        schema=with_energy_unit(output_nearest_schema(), energy_unit_kj),
    )
    output_directory.mkdir(parents=True, exist_ok=True)
    files = (
        ("od.parquet", od_table),
        ("curves.parquet", curve_table),
        ("nearest.parquet", nearest_table),
    )
    row_counts: dict[str, int] = {}
    byte_counts: dict[str, int] = {}
    for name, table in files:
        destination = output_directory / name
        temporary = destination.with_name(destination.name + ".tmp")
        pq.write_table(table, temporary, compression="zstd")
        replace_with_retry(temporary, destination)
        row_counts[name] = table.num_rows
        byte_counts[name] = destination.stat().st_size
    return FinalizedTile(output_directory.name, row_counts, byte_counts)


def finalize_run(
    connection: duckdb.DuckDBPyConnection,
    raw_tiles: tuple[tuple[str, Path], ...],
    output_root: Path,
    mode: Mode,
    *,
    energy_metadata: dict[str, str] | None = None,
) -> FinalizedRun:
    """Choose one run-wide energy unit and materialize final tile partitions."""
    if not raw_tiles:
        raise ValueError("no completed O-D tiles to finalize")
    od_paths = tuple(path / "od_raw.parquet" for _, path in raw_tiles)
    nearest_paths = tuple(path / "nearest_raw.parquet" for _, path in raw_tiles)
    curve_paths = tuple(path / "curves_raw.parquet" for _, path in raw_tiles)
    energy_unit_kj, overflow, maximum_bins = _energy_run_metrics(
        connection, od_paths, nearest_paths, curve_paths, mode
    )
    tiles = tuple(
        _write_final_tile(
            raw_directory,
            output_root / f"tile={tile}",
            mode,
            energy_unit_kj,
            energy_metadata,
        )
        for tile, raw_directory in raw_tiles
    )
    return FinalizedRun(energy_unit_kj, overflow, tiles, maximum_bins)
