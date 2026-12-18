"""National OSM passes read once per snapshot and clipped per area (section 7.2).

The 4 GB France PBF is scanned once per snapshot and tag family (jobs, nature).
The assembled national table is partitioned by département of the feature
centroid. An area then reads the partitions of the départements within
``MARGIN_KM`` of its geometry and clips them, instead of scanning the PBF.
Jobs are keyed on the centroid; nature features are written to every
département their bounding box meets (``partition_by_extent``) and read back
deduplicated, because rivers and large polygons cross several départements.

Known difference from the per-area scan, for jobs: a feature whose centroid lies
more than ``MARGIN_KM`` outside the area but whose geometry reaches into it is
not seen.
"""

from __future__ import annotations

import argparse
import hashlib
import inspect
import json
import logging
import os
import shutil
import tempfile
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import duckdb
import yaml
from common.fileio import rename_with_retry
from common.resources import load_resources, national_resources
from pydantic import BaseModel, ConfigDict, Field

from landgrid.contours import contours_table
from landgrid.osm import extract

logger = logging.getLogger(__name__)

MARGIN_KM = 60.0
EXTENT_TOLERANCE_M = 1000.0
DEPARTMENTS_FILE = "departments.parquet"
_SIMPLIFY_M = 500.0


class NationalOSMSettings(BaseModel):
    """Limits and partition sizes for the national OSM assembly."""

    model_config = ConfigDict(extra="forbid", strict=True)
    spill_limit_gb: int = Field(gt=0)
    grid_cells_per_degree: int = Field(gt=0)
    hash_buckets: int = Field(gt=0)
    spill_sample_interval_s: float = Field(gt=0, allow_inf_nan=False)


def configure_spill_limit(
    connection: duckdb.DuckDBPyConnection, root: Path
) -> NationalOSMSettings:
    """Limit DuckDB-managed temporary spill for a national OSM pass."""
    path = root / "config" / "national_osm.yaml"
    settings = NationalOSMSettings.model_validate(
        yaml.safe_load(path.read_text(encoding="utf-8"))
    )
    connection.execute(
        "SET max_temp_directory_size = ?", [f"{settings.spill_limit_gb}GB"]
    )
    return settings


def _file_identity(path: Path) -> dict[str, int | str]:
    stat = path.stat()
    return {
        "path": str(path.resolve()), "size": stat.st_size, "mtime": stat.st_mtime_ns,
    }


def candidate_counts(
    connection: duckdb.DuckDBPyConnection, path: Path
) -> tuple[int, int, int]:
    """Count candidate nodes, ways and relations without loading the table."""
    row = connection.execute(
        "SELECT count(*) FILTER (WHERE kind = 'node'), "
        "count(*) FILTER (WHERE kind = 'way'), "
        "count(*) FILTER (WHERE kind = 'relation') "
        "FROM read_parquet(?)", [str(path)]
    ).fetchone()
    if row is None:
        raise ValueError(f"could not count candidates in {path}")
    return int(row[0]), int(row[1]), int(row[2])


@dataclass
class SpillObservation:
    """Observed maximum DuckDB temporary-file size in bytes."""

    peak_bytes: int = 0
    error: OSError | None = None


@contextmanager
def observe_spill(directory: Path, interval_s: float) -> Iterator[SpillObservation]:
    """Sample a private DuckDB spill directory until the pass finishes."""
    observation = SpillObservation()
    stop = threading.Event()

    def sample() -> None:
        try:
            def raise_error(error: OSError) -> None:
                raise error

            total = 0
            for root, _, files in os.walk(directory, onerror=raise_error):
                for name in files:
                    try:
                        total += (Path(root) / name).stat().st_size
                    except FileNotFoundError:
                        continue
            observation.peak_bytes = max(observation.peak_bytes, total)
        except OSError as error:
            observation.error = error
            stop.set()

    def worker() -> None:
        while not stop.wait(interval_s):
            sample()

    sample()
    thread = threading.Thread(target=worker, name="national-spill-observer")
    thread.start()
    try:
        yield observation
    finally:
        stop.set()
        thread.join()
        sample()
        if observation.error is not None:
            raise observation.error


def _peak_memory_bytes() -> int:
    """Return the process high-water resident memory in bytes."""
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        class Counters(ctypes.Structure):
            _fields_ = [
                ("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t),
            ]

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.GetCurrentProcess.restype = wintypes.HANDLE
        api = ctypes.WinDLL("psapi", use_last_error=True)
        api.GetProcessMemoryInfo.argtypes = (
            wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD,
        )
        api.GetProcessMemoryInfo.restype = wintypes.BOOL
        counters = Counters()
        counters.cb = ctypes.sizeof(counters)
        if not api.GetProcessMemoryInfo(
            kernel.GetCurrentProcess(), ctypes.byref(counters), counters.cb
        ):
            raise ctypes.WinError(ctypes.get_last_error())
        return int(counters.PeakWorkingSetSize)
    import resource
    import sys

    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return int(peak if sys.platform == "darwin" else peak * 1024)


def build_node_grid_index(
    connection: duckdb.DuckDBPyConnection,
    candidates: Path,
    departments: Path,
    output: Path,
    *,
    cells_per_degree: int,
    node_filter: str = "true",
) -> None:
    """Assign nodes to assembly batches using a small WGS84 grid (section 7)."""
    if (
        isinstance(cells_per_degree, bool)
        or not isinstance(cells_per_degree, int)
        or cells_per_degree <= 0
    ):
        raise ValueError("cells_per_degree must be positive")
    candidate = extract._sql_path(candidates)
    boundary = extract._sql_path(departments)
    connection.execute("LOAD spatial")
    valid_boundaries = connection.execute(f"""
        SELECT count(*) > 0 AND count(*) = count(departement)
               AND count(*) = count(geom_wkb)
        FROM read_parquet('{boundary}')
    """).fetchone()
    if valid_boundaries is None or not valid_boundaries[0]:
        raise ValueError("department geometries are empty or incomplete")
    connection.execute(f"""
        CREATE OR REPLACE TEMP TABLE _node_grid_cells AS
        SELECT DISTINCT floor(lon * {cells_per_degree})::BIGINT AS gx,
               floor(lat * {cells_per_degree})::BIGINT AS gy
        FROM read_parquet('{candidate}')
        WHERE kind = 'node' AND isfinite(lon) AND isfinite(lat)
          AND lon BETWEEN -180 AND 180 AND lat BETWEEN -90 AND 90
    """)
    connection.execute(f"""
        CREATE OR REPLACE TEMP TABLE _node_grid_lookup AS
        WITH grid AS (
            SELECT gx, gy, ST_Transform(
                ST_Point(least(180, (gx + 0.5) / {cells_per_degree}),
                         least(90, (gy + 0.5) / {cells_per_degree})),
                'EPSG:4326', 'EPSG:3035', true
            ) AS geom
            FROM _node_grid_cells
        ), boundaries AS (
            SELECT departement, ST_GeomFromWKB(geom_wkb) AS geom
            FROM read_parquet('{boundary}')
        )
        SELECT gx, gy, arg_min(
            departement,
            struct_pack(distance := ST_Distance(g.geom, b.geom),
                        department := departement)
        ) AS batch
        FROM grid g CROSS JOIN boundaries b
        GROUP BY gx, gy
    """)
    extract._write_parquet_stage(connection, f"""
        SELECT n.id, coalesce(g.batch, 'XX') AS batch,
               coalesce(({node_filter}), false) AS is_target
        FROM read_parquet('{candidate}') n
        LEFT JOIN _node_grid_lookup g
          ON floor(n.lon * {cells_per_degree}) = g.gx
         AND floor(n.lat * {cells_per_degree}) = g.gy
        WHERE n.kind = 'node'
    """, output)
    connection.execute("DROP TABLE _node_grid_lookup")
    connection.execute("DROP TABLE _node_grid_cells")


def _batch_index(
    connection: duckdb.DuckDBPyConnection,
    candidates: Path,
    departments: Path,
    output: Path,
    way_filter: str,
    node_filter: str,
    *,
    cells_per_degree: int,
    hash_buckets: int,
) -> None:
    """Assign features to batches with hash-partitioned anchor lookups."""
    if isinstance(hash_buckets, bool) or not isinstance(hash_buckets, int):
        raise ValueError("hash_buckets must be a positive integer")
    if hash_buckets <= 0:
        raise ValueError("hash_buckets must be a positive integer")
    candidate = extract._sql_path(candidates)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="anchor_", dir=output.parent) as temp:
        work = Path(temp)
        node_index = work / "nodes.parquet"
        build_node_grid_index(
            connection, candidates, departments, node_index,
            cells_per_degree=cells_per_degree, node_filter=node_filter,
        )

        def partition(query: str, target: Path) -> None:
            connection.execute(
                f"COPY ({query}) TO '{extract._sql_path(target)}' "
                "(FORMAT PARQUET, COMPRESSION ZSTD, PARTITION_BY (bucket))"
            )

        def bucket_source(directory: Path, bucket: int, empty: str) -> str:
            part = directory / f"bucket={bucket}"
            if not part.is_dir():
                return f"({empty})"
            return f"read_parquet('{extract._sql_path(part / '*.parquet')}')"

        nodes = work / "node_buckets"
        ways = work / "way_buckets"
        relations = work / "relation_buckets"
        partition(
            f"SELECT id, batch, hash(id) % {hash_buckets} AS bucket "
            f"FROM read_parquet('{extract._sql_path(node_index)}')", nodes,
        )
        partition(f"""
            SELECT w.id, list_extract(w.refs, 1) AS node_id,
                   coalesce(({way_filter}), false) AS is_target,
                   hash(list_extract(w.refs, 1)) % {hash_buckets} AS bucket
            FROM read_parquet('{candidate}') w WHERE w.kind = 'way'
        """, ways)
        partition(f"""
            SELECT r.id,
                   list_extract(r.refs, list_position(r.ref_types, 'way')) AS way_id,
                   hash(list_extract(r.refs, list_position(r.ref_types, 'way')))
                       % {hash_buckets} AS bucket
            FROM read_parquet('{candidate}') r WHERE r.kind = 'relation'
        """, relations)
        anchors = work / "way_anchors"
        anchors.mkdir()
        for bucket in range(hash_buckets):
            way_part = ways / f"bucket={bucket}"
            if not way_part.is_dir():
                continue
            node_source = bucket_source(
                nodes, bucket, "SELECT NULL::BIGINT id, NULL::VARCHAR batch WHERE false"
            )
            extract._write_parquet_stage(connection, f"""
                SELECT w.id, coalesce(n.batch, 'XX') AS batch, w.is_target
                FROM read_parquet('{extract._sql_path(way_part / '*.parquet')}') w
                LEFT JOIN {node_source} n ON n.id = w.node_id
            """, anchors / f"{bucket}.parquet")
        way_files = sorted(anchors.glob("*.parquet"))
        way_index = work / "way_index"
        if way_files:
            partition(
                f"SELECT *, hash(id) % {hash_buckets} AS bucket FROM "
                f"read_parquet('{extract._sql_path(anchors / '*.parquet')}')",
                way_index,
            )
        rel_anchors = work / "relation_anchors"
        rel_anchors.mkdir()
        for bucket in range(hash_buckets):
            rel_part = relations / f"bucket={bucket}"
            if not rel_part.is_dir():
                continue
            way_source = bucket_source(
                way_index, bucket,
                "SELECT NULL::BIGINT id, NULL::VARCHAR batch WHERE false",
            )
            extract._write_parquet_stage(connection, f"""
                SELECT r.id, coalesce(w.batch, 'XX') AS batch
                FROM read_parquet('{extract._sql_path(rel_part / '*.parquet')}') r
                LEFT JOIN {way_source} w ON w.id = r.way_id
            """, rel_anchors / f"{bucket}.parquet")
        pieces = [
            f"SELECT 'node' AS kind, id, batch FROM "
            f"read_parquet('{extract._sql_path(node_index)}') WHERE is_target"
        ]
        if way_files:
            pieces.append(
                f"SELECT 'way' AS kind, id, batch FROM "
                f"read_parquet('{extract._sql_path(anchors / '*.parquet')}') "
                "WHERE is_target"
            )
        if list(rel_anchors.glob("*.parquet")):
            pieces.append(
                f"SELECT 'relation' AS kind, id, batch FROM "
                f"read_parquet('{extract._sql_path(rel_anchors / '*.parquet')}')"
            )
        extract._write_parquet_stage(connection, " UNION ALL ".join(pieces), output)


def _batch_candidates(
    connection: duckdb.DuckDBPyConnection,
    candidates: Path,
    index: Path,
    batch: str,
    output: Path,
) -> None:
    """Copy the batch features plus all member ways and their nodes."""
    candidate = extract._sql_path(candidates)
    lookup = extract._sql_path(index)
    if not batch.isascii() or not batch.isalnum():
        raise ValueError(f"invalid département batch {batch!r}")
    query = f"""
        WITH target AS MATERIALIZED (
            SELECT kind, id FROM read_parquet('{lookup}') WHERE batch = '{batch}'
        ), relations AS MATERIALIZED (
            SELECT r.* FROM read_parquet('{candidate}') r
            SEMI JOIN target t ON t.kind = 'relation' AND t.id = r.id
            WHERE r.kind = 'relation'
        ), needed_ways AS (
            SELECT id FROM target WHERE kind = 'way'
            UNION
            SELECT list_extract(r.refs, m.i)
            FROM relations r CROSS JOIN UNNEST(generate_series(1, len(r.refs))) m(i)
            WHERE list_extract(r.ref_types, m.i) = 'way'
        ), ways AS MATERIALIZED (
            SELECT w.* FROM read_parquet('{candidate}') w
            SEMI JOIN needed_ways needed ON needed.id = w.id WHERE w.kind = 'way'
        ), needed_nodes AS (
            SELECT id FROM target WHERE kind = 'node'
            UNION
            SELECT ref.id FROM ways w CROSS JOIN UNNEST(w.refs) ref(id)
        )
        SELECT n.* FROM read_parquet('{candidate}') n
        SEMI JOIN needed_nodes needed ON needed.id = n.id WHERE n.kind = 'node'
        UNION ALL SELECT * FROM ways
        UNION ALL SELECT * FROM relations
    """
    extract._write_parquet_stage(connection, query, output)


_LEGACY_JOBS_ASSEMBLY_HASH = (
    "548cf9dfc10b37a41e55561896d9c51b5c2b06abab509c81347dcae26598f0ff"
)
_PRE_RETRY_ASSEMBLY_HASH = (
    "602295cf3fc6705c848a413bab49b8d53584eeaf131df78232c1b8759ee66293"
)


def _completed_assembly_counts(
    directory: Path, work: Path, signatures: set[str],
) -> dict[str, int] | None:
    """Verify completed files against their input and batch checkpoints."""
    completion = directory / "_assembly_complete.json"
    if not completion.is_file():
        return None
    completed = json.loads(completion.read_text("utf-8"))
    signature = completed.get("signature")
    index = work / "index.parquet"
    marker = work / "index.json"
    index_state = json.loads(marker.read_text("utf-8")) if marker.is_file() else {}
    if (
        signature not in signatures
        or index_state.get("signature") != signature
        or not index.is_file()
        or index_state.get("output") != _file_identity(index)
    ):
        raise FileExistsError(f"unverified completed national output: {directory}")
    expected = {}
    totals = {
        "features": 0, "unlocated_relations": 0, "unlocated_other": 0,
        "skipped_geometry": 0,
    }
    for batch_marker in work.glob("batch_*.json"):
        state = json.loads(batch_marker.read_text("utf-8"))
        if state.get("signature") != signature:
            continue
        batch = batch_marker.stem.removeprefix("batch_")
        for key in totals:
            totals[key] += state["counts"].get(key, 0)
        for fragment in state["files"]:
            source = Path(fragment["path"])
            if not source.is_file() or _file_identity(source) != fragment:
                raise FileExistsError(f"unverified assembly fragment: {source}")
            expected[
                directory / source.parent.name / f"batch_{batch}_{source.name}"
            ] = (fragment["size"], fragment["mtime"])
    actual = {
        path: (path.stat().st_size, path.stat().st_mtime_ns)
        for path in directory.glob("dept=*/*.parquet")
    }
    if actual != expected or totals != completed.get("counts"):
        raise FileExistsError(f"incomplete national output: {directory}")
    return totals


def _assembly_code_hash() -> str:
    from landgrid.jobs import osm_public

    return hashlib.sha256("\n".join(inspect.getsource(function) for function in (
        assemble_partitioned, _batch_index, build_node_grid_index, _batch_candidates,
        extract.assemble_features, osm_public._write_features,
        partition_by_department, partition_by_extent,
    )).encode()).hexdigest()


def assemble_partitioned(
    connection: duckdb.DuckDBPyConnection,
    candidates: Path,
    national_dir: Path,
    checkpoint: Path,
    name: str,
    family: str,
    year: int,
    way_filter: str,
    node_filter: str,
    feature_filter: str,
    *,
    cells_per_degree: int,
    hash_buckets: int,
    resume_legacy_jobs: bool = False,
    resume_completed: bool = False,
) -> dict[str, int]:
    """Assemble complete features one département at a time (sections 7.2–7.4)."""
    from landgrid.jobs import osm_public

    if family not in ("jobs", "nature"):
        raise ValueError(f"unknown OSM family: {family}")
    work = checkpoint / "assembly"
    work.mkdir(parents=True, exist_ok=True)
    index = work / "index.parquet"
    index_marker = work / "index.json"
    identity_inputs = {
        "candidate": _file_identity(candidates),
        "departments": _file_identity(national_dir / DEPARTMENTS_FILE),
        "way_filter": way_filter, "node_filter": node_filter,
        "feature_filter": feature_filter, "family": family, "year": year,
        "cells_per_degree": cells_per_degree, "hash_buckets": hash_buckets,
        "code": _assembly_code_hash(),
    }
    identity = hashlib.sha256(
        json.dumps(identity_inputs, sort_keys=True).encode()
    ).hexdigest()
    signatures = {identity}
    if resume_completed or (resume_legacy_jobs and family == "jobs"):
        for code in (_PRE_RETRY_ASSEMBLY_HASH, _LEGACY_JOBS_ASSEMBLY_HASH):
            signatures.add(hashlib.sha256(json.dumps(
                {**identity_inputs, "code": code}, sort_keys=True,
            ).encode()).hexdigest())
    target = national_dir / name
    pending = national_dir / f".{name}.pending"
    for directory in (target, pending):
        completed_counts = _completed_assembly_counts(directory, work, signatures)
        if completed_counts is not None:
            if directory == pending:
                logger.warning("finishing completed national output rename: %s", name)
                rename_with_retry(pending, target)
            else:
                logger.warning("reusing completed national output %s", target)
            return completed_counts
    connection.execute("LOAD spatial")
    index_state = (
        json.loads(index_marker.read_text("utf-8")) if index_marker.is_file() else {}
    )
    if resume_legacy_jobs and family == "jobs" and index.is_file():
        for code in (_LEGACY_JOBS_ASSEMBLY_HASH, _PRE_RETRY_ASSEMBLY_HASH):
            legacy_inputs = {**identity_inputs, "code": code}
            legacy_identity = hashlib.sha256(
                json.dumps(legacy_inputs, sort_keys=True).encode()
            ).hexdigest()
            if (
                index_state.get("signature") == legacy_identity
                and index_state.get("output") == _file_identity(index)
            ):
                identity = legacy_identity
                logger.warning("resuming verified legacy jobs assembly: %s", name)
                break
    if (
        not index.is_file()
        or index_state.get("signature") != identity
        or index_state.get("output") != _file_identity(index)
    ):
        logger.warning("indexing candidate feature anchors for %s", name)
        index_started = time.monotonic()
        _batch_index(connection, candidates, national_dir / DEPARTMENTS_FILE,
                     index, way_filter, node_filter,
                     cells_per_degree=cells_per_degree, hash_buckets=hash_buckets)
        logger.warning(
            "indexed candidate feature anchors for %s in %.1f s",
            name, time.monotonic() - index_started,
        )
        extract._write_json(index_marker, {
            "signature": identity, "output": _file_identity(index),
        })
    completion = target / "_assembly_complete.json"
    if target.exists():
        completed = (
            json.loads(completion.read_text("utf-8")) if completion.is_file() else {}
        )
        if completed.get("signature") == identity:
            logger.warning("reusing completed national output %s", target)
            return completed["counts"]
        raise FileExistsError(
            f"refusing to overwrite existing national output {target}"
        )
    batches = connection.execute(
        "SELECT DISTINCT batch FROM read_parquet(?) ORDER BY batch", [str(index)]
    ).fetchall()
    totals = {
        "features": 0, "unlocated_relations": 0, "unlocated_other": 0,
        "skipped_geometry": 0,
    }
    for (batch,) in batches:
        marker = work / f"batch_{batch}.json"
        batch_dir = work / f"batch_{batch}"
        fragments = batch_dir / "partitions"
        state = json.loads(marker.read_text("utf-8")) if marker.is_file() else {}
        current = [
            _file_identity(path)
            for path in sorted(fragments.glob("dept=*/*.parquet"))
        ]
        if state.get("signature") == identity and state.get("files") == current:
            for key in totals:
                totals[key] += state["counts"].get(key, 0)
            logger.warning("reusing %s batch %s", name, batch)
            continue
        started = time.monotonic()
        batch_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(national_dir / DEPARTMENTS_FILE, batch_dir / DEPARTMENTS_FILE)
        subset, raw, selected = (batch_dir / f"{stem}.parquet"
                                 for stem in ("candidates", "raw", "selected"))
        _batch_candidates(connection, candidates, index, batch, subset)
        if family == "jobs":
            osm_public._write_features(
                connection, subset, raw, None, year=year, clip=False
            )
        else:
            extract.assemble_features(
                connection, subset, way_filter, node_filter, node_relations=True
            )
            extract._write_parquet_stage(
                connection,
                f"SELECT osm_kind, osm_id, tags, "
                f"ST_SetCRS(geom, 'EPSG:3035') AS geom FROM osm_assembled "
                f"WHERE {feature_filter}", raw,
            )
        extract._write_parquet_stage(connection, f"""
            SELECT f.* FROM read_parquet('{extract._sql_path(raw)}') f
            SEMI JOIN read_parquet('{extract._sql_path(index)}') i
              ON f.osm_kind = i.kind AND f.osm_id = i.id AND i.batch = '{batch}'
        """, selected)
        unlocated = (
            "geometry_wkb IS NULL" if family == "jobs"
            else "(geom IS NULL OR ST_IsEmpty(geom::GEOMETRY))"
        )
        counts = connection.execute(
            f"SELECT count(*), count(*) FILTER (WHERE osm_kind = 'relation' "
            f"AND {unlocated}), count(*) FILTER (WHERE osm_kind <> 'relation' "
            f"AND {unlocated}) FROM read_parquet(?)", [str(selected)]
        ).fetchone()
        batch_counts = {
            "features": int(counts[0]), "unlocated_relations": int(counts[1]),
            "unlocated_other": int(counts[2]),
        }
        batch_counts["skipped_geometry"] = int(connection.execute("""
            SELECT count(*) FROM _osm_failed_features f
            SEMI JOIN read_parquet(?) i
                ON f.osm_kind = i.kind AND f.osm_id = i.id AND i.batch = ?
        """, [str(index), batch]).fetchone()[0])
        if family == "jobs":
            partition_by_department(
                connection, selected, batch_dir, "partitions",
                "ST_GeomFromWKB(geometry_wkb)",
            )
        else:
            partition_by_extent(connection, selected, batch_dir, "partitions")
        for path in (subset, raw, selected):
            path.unlink(missing_ok=True)
        fragments = [_file_identity(path) for path in sorted(
            (batch_dir / "partitions").glob("dept=*/*.parquet")
        )]
        extract._write_json(marker, {
            "signature": identity, "files": fragments, "counts": batch_counts,
        })
        for key in totals:
            totals[key] += batch_counts[key]
        for table in ("osm_assembled", "_osm_jobs_way_lines", "_national_features",
                      "_national_keys", "_national_departments", "_extent_features",
                      "_extent_keys", "_extent_departments"):
            connection.execute(f"DROP TABLE IF EXISTS {table}")
        logger.warning(
            "assembled %s batch %s in %.1f s; skipped geometry %d; "
            "peak memory %.2f GB",
            name, batch, time.monotonic() - started, batch_counts["skipped_geometry"],
            _peak_memory_bytes() / 1e9,
        )
    progress = pending / "_assembly_in_progress.json"
    if pending.exists():
        if not progress.is_file() or json.loads(progress.read_text("utf-8")).get(
            "signature"
        ) != identity:
            raise FileExistsError(f"unverified pending national output: {pending}")
    else:
        pending.mkdir(parents=True)
        extract._write_json(progress, {"signature": identity})
    for (batch,) in batches:
        for source in (work / f"batch_{batch}" / "partitions").glob("dept=*/*.parquet"):
            directory = pending / source.parent.name
            directory.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, directory / f"batch_{batch}_{source.name}")
    extract._write_json(pending / "_assembly_complete.json", {
        "signature": identity, "counts": totals,
    })
    rename_with_retry(pending, target)
    return totals


def national_area_wkb(
    connection: duckdb.DuckDBPyConnection, national_dir: Path, halo_km: float
) -> bytes:
    """Return the dissolved d?partements buffered by the halo (EPSG:3035)."""
    connection.execute("LOAD spatial")
    row = connection.execute(
        f"""
        SELECT ST_AsWKB(ST_Buffer(ST_Union_Agg(ST_GeomFromWKB(geom_wkb)), ?))
        FROM read_parquet('{extract._sql_path(national_dir / DEPARTMENTS_FILE)}')
        """,
        [halo_km * 1000],
    ).fetchone()
    return bytes(row[0])


def benchmark_area_wkb(
    connection: duckdb.DuckDBPyConnection,
    departments: Path,
    codes: tuple[str, str],
) -> bytes:
    """Return the WGS84 envelope of two départements, projected to EPSG:3035."""
    if len(set(codes)) != 2:
        raise ValueError("benchmark requires two distinct departments")
    connection.execute("LOAD spatial")
    row = connection.execute(f"""
        SELECT count(DISTINCT departement),
               ST_AsWKB(ST_Transform(ST_Envelope(ST_Union_Agg(
                   ST_Transform(ST_GeomFromWKB(geom_wkb),
                                'EPSG:3035', 'EPSG:4326', true))),
                   'EPSG:4326', 'EPSG:3035', true))
        FROM read_parquet('{extract._sql_path(departments)}')
        WHERE departement IN (?, ?)
    """, list(codes)).fetchone()
    if row is None or row[0] != 2 or row[1] is None:
        raise ValueError("benchmark departments are missing from the boundary table")
    return bytes(row[1])


def write_departments(
    connection: duckdb.DuckDBPyConnection, contours_path: Path, national_dir: Path
) -> Path:
    """Write simplified EPSG:3035 département polygons used as partition keys."""
    connection.execute("LOAD spatial")
    national_dir.mkdir(parents=True, exist_ok=True)
    target = national_dir / DEPARTMENTS_FILE
    if target.exists():
        missing = connection.execute(
            "SELECT count(*) FROM read_parquet(?) WHERE departement IS NULL",
            [str(target)],
        ).fetchone()[0]
        if missing:
            raise ValueError(f"{target}: {missing} null departement codes")
        return target
    source = contours_table(connection, contours_path)
    missing = connection.execute(
        f"SELECT count(*) FROM {source} WHERE departement IS NULL"
    ).fetchone()[0]
    if missing:
        raise ValueError(f"{contours_path}: {missing} null departement codes")
    connection.execute(
        f"""
        COPY (
            SELECT departement, ST_AsWKB(ST_Simplify(ST_Union_Agg(geom), ?)) AS geom_wkb
            FROM (
                SELECT departement,
                       ST_Transform(ST_MakeValid(geom), 'EPSG:4326', 'EPSG:3035',
                                    true) AS geom
                FROM {source}
            )
            GROUP BY departement
        ) TO '{extract._sql_path(target)}' (FORMAT PARQUET)
        """,
        [_SIMPLIFY_M],
    )
    return target


def partition_by_department(
    connection: duckdb.DuckDBPyConnection,
    source: Path,
    national_dir: Path,
    name: str,
    geometry_expr: str,
) -> Path:
    """Write ``source`` to ``national_dir/name/dept=XX`` keyed on the centroid.

    ``geometry_expr`` is a SQL expression of a source column giving an
    EPSG:3035 geometry (NULL geometries go to ``dept=XX``). Centroids outside
    every département take the nearest one.
    """
    connection.execute("LOAD spatial")
    departments = extract._sql_path(national_dir / DEPARTMENTS_FILE)
    target = national_dir / name
    connection.execute(
        f"""
        CREATE OR REPLACE TEMP TABLE _national_departments AS
        SELECT departement, ST_GeomFromWKB(geom_wkb) AS geom
        FROM read_parquet('{departments}')
        """
    )
    connection.execute(
        f"""
        CREATE OR REPLACE TEMP TABLE _national_features AS
        SELECT row_number() OVER () AS _rid, s.*,
               CASE WHEN {geometry_expr} IS NULL THEN NULL
                    ELSE ST_Centroid({geometry_expr}) END AS _centroid
        FROM read_parquet('{extract._sql_path(source)}') s
        """
    )
    connection.execute(
        """
        CREATE OR REPLACE TEMP TABLE _national_keys AS
        WITH inside AS (
            SELECT f._rid, min(d.departement) AS dept
            FROM _national_features f JOIN _national_departments d
              ON ST_Intersects(d.geom, f._centroid)
            WHERE f._centroid IS NOT NULL
            GROUP BY f._rid
        ),
        outside AS (
            SELECT f._rid, arg_min(d.departement, ST_Distance(d.geom, f._centroid))
                   AS dept
            FROM _national_features f CROSS JOIN _national_departments d
            WHERE f._centroid IS NOT NULL
              AND f._rid NOT IN (SELECT _rid FROM inside)
            GROUP BY f._rid
        )
        SELECT * FROM inside UNION ALL SELECT * FROM outside
        """
    )
    if target.exists():
        for path in target.rglob("*.parquet"):
            path.unlink()
    target.mkdir(parents=True, exist_ok=True)
    connection.execute(
        f"""
        COPY (
            SELECT f.* EXCLUDE (_rid, _centroid),
                   coalesce(k.dept, 'XX') AS dept
            FROM _national_features f LEFT JOIN _national_keys k USING (_rid)
        ) TO '{extract._sql_path(target)}'
        (FORMAT PARQUET, COMPRESSION ZSTD, PARTITION_BY (dept), OVERWRITE_OR_IGNORE)
        """
    )
    return target


def partition_by_extent(
    connection: duckdb.DuckDBPyConnection,
    source: Path,
    national_dir: Path,
    name: str,
) -> int:
    """Write ``source`` to ``national_dir/name/dept=XX`` by geometry extent.

    Each feature (columns ``osm_kind``, ``osm_id``, ``geom`` in EPSG:3035) goes to
    every département whose polygon meets its bounding box (with
    ``EXTENT_TOLERANCE_M`` for the simplified polygons), so a river keeps one
    copy per département it crosses whatever its centroid. A feature whose box
    meets no département takes the nearest one. Rows with a NULL or empty
    geometry are not written. Readers deduplicate on ``(osm_kind, osm_id)``.
    Returns the number of features written (before duplication).
    """
    connection.execute("LOAD spatial")
    departments = extract._sql_path(national_dir / DEPARTMENTS_FILE)
    target = national_dir / name
    connection.execute(
        f"""
        CREATE OR REPLACE TEMP TABLE _extent_departments AS
        SELECT departement, ST_GeomFromWKB(geom_wkb) AS geom,
               ST_Buffer(ST_GeomFromWKB(geom_wkb), {EXTENT_TOLERANCE_M}) AS wide
        FROM read_parquet('{departments}')
        """
    )
    connection.execute(
        f"""
        CREATE OR REPLACE TEMP TABLE _extent_features AS
        SELECT row_number() OVER () AS _rid, s.* EXCLUDE (geom),
               ST_SetCRS(s.geom::GEOMETRY, 'EPSG:3035') AS geom,
               ST_MakeEnvelope(ST_XMin(s.geom::GEOMETRY), ST_YMin(s.geom::GEOMETRY),
                               ST_XMax(s.geom::GEOMETRY),
                               ST_YMax(s.geom::GEOMETRY)) AS _box
        FROM read_parquet('{extract._sql_path(source)}') s
        WHERE s.geom IS NOT NULL AND NOT ST_IsEmpty(s.geom::GEOMETRY)
        """
    )
    connection.execute(
        """
        CREATE OR REPLACE TEMP TABLE _extent_keys AS
        WITH hit AS (
            SELECT f._rid, d.departement AS dept
            FROM _extent_features f JOIN _extent_departments d
              ON ST_Intersects(d.wide, f._box)
        ),
        miss AS (
            SELECT f._rid, arg_min(d.departement, ST_Distance(d.geom, f._box)) AS dept
            FROM _extent_features f CROSS JOIN _extent_departments d
            WHERE f._rid NOT IN (SELECT _rid FROM hit)
            GROUP BY f._rid
        )
        SELECT * FROM hit UNION ALL SELECT * FROM miss
        """
    )
    if target.exists():
        for path in target.rglob("*.parquet"):
            path.unlink()
    target.mkdir(parents=True, exist_ok=True)
    connection.execute(
        f"""
        COPY (
            SELECT f.* EXCLUDE (_rid, _box), k.dept
            FROM _extent_features f JOIN _extent_keys k USING (_rid)
        ) TO '{extract._sql_path(target)}'
        (FORMAT PARQUET, COMPRESSION ZSTD, PARTITION_BY (dept), OVERWRITE_OR_IGNORE)
        """
    )
    count = connection.execute("SELECT count(*) FROM _extent_features").fetchone()
    return int(count[0])


def area_partition_glob(
    connection: duckdb.DuckDBPyConnection,
    national_dir: Path,
    name: str,
    area_wkb: bytes,
) -> list[str]:
    """Return the partition files of départements within ``MARGIN_KM`` of the area."""
    connection.execute("LOAD spatial")
    rows = connection.execute(
        f"""
        SELECT departement
        FROM read_parquet('{extract._sql_path(national_dir / DEPARTMENTS_FILE)}')
        WHERE ST_DWithin(ST_GeomFromWKB(geom_wkb), ST_GeomFromWKB(?), ?)
        """,
        [area_wkb, MARGIN_KM * 1000],
    ).fetchall()
    codes = {row[0] for row in rows} | {"XX"}
    files = []
    for code in sorted(codes):
        files.extend(
            path.as_posix()
            for path in (national_dir / name / f"dept={code}").glob("*.parquet")
        )
    if not files:
        raise FileNotFoundError(
            f"no national partitions for {name!r} under {national_dir}"
        )
    return files


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="landgrid.osm.national",
        description="Scan a France PBF once per snapshot and partition by département.",
    )
    sub = parser.add_subparsers(dest="family", required=True)
    counts = sub.add_parser("counts", help="count OSM candidate kinds")
    counts.add_argument("--candidates", type=Path, required=True)
    for family in ("jobs", "nature"):
        item = sub.add_parser(family)
        item.add_argument("--root", type=Path, default=Path("."))
        item.add_argument("--year", type=int, required=True,
                          help="OSM year for jobs; state (2021/2023) for nature")
        item.add_argument("--pbf", type=Path,
                          help="sample run: read this PBF (e.g. Monaco) instead")
        item.add_argument("--output-dir", type=Path,
                          help="national directory (default under data/interim)")
        item.add_argument(
            "--resume-candidates", action="store_true",
            help="reuse existing candidate checkpoints even if run signatures differ",
        )
        if family == "jobs":
            item.add_argument(
                "--benchmark", nargs=2, metavar=("DEPT1", "DEPT2"),
                help="restrict candidate extraction to two departments' bounding box",
            )
    return parser


def main(argv: list[str] | None = None) -> int:
    """Run one national pass; implemented in the family modules."""
    parser = _parser()
    args = parser.parse_args(argv)
    if args.family == "counts":
        with duckdb.connect() as connection:
            nodes, ways, relations = candidate_counts(connection, args.candidates)
        print(f"nodes={nodes} ways={ways} relations={relations}")
        return 0
    root = args.root.resolve()
    if args.family == "jobs" and args.benchmark and args.output_dir is None:
        parser.error("--benchmark requires a separate --output-dir")
    if args.family == "jobs" and args.benchmark and args.resume_candidates:
        parser.error("--benchmark cannot use --resume-candidates")
    resources = load_resources(root / "config" / "resources.yaml")
    with national_resources(resources, root):
        settings = NationalOSMSettings.model_validate(
            yaml.safe_load(
                (root / "config" / "national_osm.yaml").read_text(encoding="utf-8")
            )
        )
        with observe_spill(
            Path(os.environ["PHD_DUCKDB_TEMP_DIRECTORY"]),
            settings.spill_sample_interval_s,
        ) as observation:
            if args.family == "jobs":
                from landgrid.jobs import osm_public

                result = osm_public.run_national(
                    root, args.year, args.pbf, args.output_dir,
                    resume_candidates=args.resume_candidates,
                    benchmark_departments=(
                        (args.benchmark[0], args.benchmark[1])
                        if args.benchmark else None
                    ),
                )
            else:
                from landgrid.nature import pipeline

                result = pipeline.run_national(
                    root, args.year, args.pbf, args.output_dir,
                    resume_candidates=args.resume_candidates,
                )
        task = f"national_osm_{args.family}_{args.year}"
        if args.family == "jobs" and args.benchmark:
            task += f"_benchmark_d{args.benchmark[0]}_d{args.benchmark[1]}"
        summary = root / "logs" / f"{date.today().isoformat()}_{task}_summary.md"
        with summary.open("a", encoding="utf-8") as stream:
            stream.write(
                f"- Peak DuckDB spill (sampled lower bound): "
                f"{observation.peak_bytes / 1e9:.2f} GB\n"
            )
        return result


if __name__ == "__main__":
    raise SystemExit(main())
