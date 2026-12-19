"""Preserve an underlying car speed cap through reduced-edge rounding."""

from __future__ import annotations

import json
import math
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
from common.fileio import replace_with_retry

from mobgrid.graph.csr import load_graph, save_graph
from mobgrid.layers.gridgraph import checkpoint_matches, write_point_checkpoint


def correct_speed_roundoff(table: pa.Table, speed_kmh: float) -> pa.Table:
    """Correct representational rounding only; metres, seconds, km/h (8.4–8.5)."""
    if not math.isfinite(speed_kmh) or speed_kmh <= 0:
        raise ValueError("speed cap must be finite and positive")
    if "distance_m" not in table.column_names:
        raise ValueError("edge table has no distance_m")
    distance_column = table.column("distance_m")
    if distance_column.null_count:
        raise ValueError("edge distances contain nulls")
    distance = distance_column.combine_chunks().to_numpy(zero_copy_only=False)
    if not np.isfinite(distance).all() or np.any(distance < 0):
        raise ValueError("edge distances must be finite and non-negative")
    minimum = np.asarray(distance, dtype=np.float64) / (speed_kmh / 3.6)
    if "n_edges" in table.column_names:
        counts = table.column("n_edges")
        if counts.null_count or not pa.types.is_integer(counts.type):
            raise ValueError("n_edges must contain non-negative integers")
        edge_counts = counts.combine_chunks().to_numpy(zero_copy_only=False)
        if np.any(edge_counts < 0):
            raise ValueError("n_edges must contain non-negative integers")
    else:
        edge_counts = np.zeros(len(table), dtype=np.int64)
    names = [
        name for name in table.column_names
        if name.startswith("time_") and name.endswith("_s")
    ]
    if "time_ff_s" not in names:
        raise ValueError("edge table has no free-flow time")
    for name in names:
        index = table.schema.get_field_index(name)
        field = table.schema.field(index)
        if not (pa.types.is_float32(field.type) or pa.types.is_float64(field.type)):
            raise ValueError(f"{name}: expected floating-point seconds")
        column = table.column(index)
        if column.null_count:
            raise ValueError(f"{name}: null times")
        values = column.combine_chunks().to_numpy(zero_copy_only=False)
        if not np.isfinite(values).all() or np.any(values < 0):
            raise ValueError(f"{name}: invalid times")
        too_fast = values.astype(np.float64) < minimum
        if not np.any(too_fast):
            continue
        ceiling = minimum.astype(values.dtype)
        if not np.isfinite(ceiling).all():
            raise ValueError(f"{name}: speed-cap time exceeds storage range")
        below = ceiling.astype(np.float64) < minimum
        ceiling[below] = np.nextafter(ceiling[below], np.inf)
        # Grid outputs can be float64 but inherit float32 graph weights.
        upstream_ceiling = minimum.astype(np.float32)
        if not np.isfinite(upstream_ceiling).all():
            raise ValueError(f"{name}: speed-cap time exceeds graph range")
        below_upstream = upstream_ceiling.astype(np.float64) < minimum
        upstream_ceiling[below_upstream] = np.nextafter(
            upstream_ceiling[below_upstream], np.float32(np.inf)
        )
        # Path sums inherit float32 edge times plus rounding of the derived
        # period and stored distance. Bound these by (n_edges + 2) cap-time ulps.
        ulp = (
            np.nextafter(upstream_ceiling, np.float32(np.inf)).astype(np.float64)
            - upstream_ceiling.astype(np.float64)
        )
        lower = minimum - (edge_counts.astype(np.float64) + 2.0) * ulp
        if np.any(too_fast & (values < lower)):
            raise ValueError(f"{name}: speed violation exceeds rounding error")
        fixed = values.copy()
        fixed[too_fast] = ceiling[too_fast]
        table = table.set_column(index, field, pa.array(fixed, type=field.type))
    return table


def correct_parquet_roundoff(path: Path, speed_kmh: float) -> bool:
    """Atomically correct reduced-edge float roundoff; retain unchanged files."""
    source = pq.ParquetFile(path)
    temporary = path.with_suffix(".roundoff.tmp.parquet")
    changed = False
    try:
        with pq.ParquetWriter(
            temporary, source.schema_arrow, compression="zstd"
        ) as out:
            for batch in source.iter_batches():
                table = pa.Table.from_batches([batch], schema=source.schema_arrow)
                corrected = correct_speed_roundoff(table, speed_kmh)
                changed |= corrected is not table
                out.write_table(corrected)
        source.close()
        if changed:
            replace_with_retry(temporary, path)
    finally:
        source.close()
        temporary.unlink(missing_ok=True)
    return changed


def correct_graph_roundoff(path: Path, speed_kmh: float) -> bool:
    """Correct combined-graph roundoff, preserving all other weights."""
    graph = load_graph(path)
    if graph.mode != "combined_car":
        raise ValueError(f"{path}: expected a combined car graph")
    columns = {
        name: values for name, values in graph.weights.items()
        if name == "distance_m" or (name.startswith("time_") and name.endswith("_s"))
    }
    table = pa.table(columns)
    corrected = correct_speed_roundoff(table, speed_kmh)
    if corrected is table:
        return False
    weights = dict(graph.weights)
    for name in columns:
        weights[name] = corrected.column(name).combine_chunks().to_numpy(
            zero_copy_only=False
        ).copy()
    save_graph(replace(graph, weights=weights), path)
    return True


def correct_checkpoint_roundoff(
    marker: Path,
    outputs: Sequence[Path],
    parquet_paths: Sequence[Path],
    graph_paths: Sequence[Path],
    speed_kmh: float,
) -> bool:
    """Correct a validated stage and update its checkpoint atomically."""
    data = json.loads(marker.read_text(encoding="utf-8"))
    fingerprint = data.get("fingerprint")
    if not isinstance(fingerprint, str) or not checkpoint_matches(
        marker, fingerprint, outputs
    ):
        raise ValueError(f"{marker}: stage checkpoint does not match its outputs")
    selected = [*parquet_paths, *graph_paths]
    if len(set(selected)) != len(selected) or not set(selected) <= set(outputs):
        raise ValueError("roundoff targets must be distinct checkpoint outputs")
    changed = False
    for path in parquet_paths:
        changed |= correct_parquet_roundoff(path, speed_kmh)
    for path in graph_paths:
        changed |= correct_graph_roundoff(path, speed_kmh)
    if changed:
        write_point_checkpoint(marker, fingerprint, outputs)
    return changed
