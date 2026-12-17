"""Batch national OSM road ways and clip complete area extracts (section 8.1)."""

from __future__ import annotations

import argparse
import hashlib
import inspect
import json
import logging
import os
import time
from contextlib import nullcontext
from datetime import date
from pathlib import Path

import duckdb
import yaml
from acquire.manifest import load_manifest
from common.areas import area_root, resolve_area
from common.config import load_pilot_config
from common.duckdb_io import open_connection
from common.resources import DuckDBLimits, load_resources, national_resources
from landgrid.osm import extract as osm_extract
from landgrid.osm import national
from pydantic import BaseModel, ConfigDict, Field

from mobgrid.osm.config import NetworkConfig, load_network_config
from mobgrid.osm.edges import _input_signature, build_directed_edges
from mobgrid.osm.extract import (
    AreaGeometry,
    _build_ways_candidates_query,
    _prepare_area_polygon,
    _sql_path,
    _sql_string_list,
    build_area,
)
from mobgrid.osm.national_edge_check import compare_edges

logger = logging.getLogger(__name__)


class RoadResourceSettings(BaseModel):
    """National road scan limits and free-memory headroom in GB."""

    model_config = ConfigDict(extra="forbid", strict=True)
    memory_gb: int = Field(gt=0)
    threads: int = Field(gt=0)
    headroom_gb: int = Field(ge=0)
    lock_name: str = Field(pattern=r"^[A-Za-z0-9_-]+\{year\}$")


def shared_departments(root: Path, interim: Path) -> Path:
    """Use the same département batching table as jobs and nature (8.1)."""
    path = root / interim / "landgrid" / "national" / national.DEPARTMENTS_FILE
    if not path.is_file():
        raise FileNotFoundError(f"shared national department table missing: {path}")
    return path


def scan_candidates(
    connection: duckdb.DuckDBPyConnection, pbf: Path, output: Path
) -> Path:
    """Scan one snapshot extract once and checkpoint road ways and nodes (8.1)."""
    if not pbf.is_file():
        raise FileNotFoundError(pbf)
    output.mkdir(parents=True, exist_ok=True)
    target, marker = output / "candidates.parquet", output / "candidates.json"
    pending = output / "candidates.pending.json"
    signature = {"input": national._file_identity(pbf), "version": 1}
    if marker.is_file():
        state = json.loads(marker.read_text(encoding="utf-8"))
        if (
            state.get("signature") != signature or not target.is_file()
            or state.get("file") != national._file_identity(target)
        ):
            raise ValueError(f"stale road scan: {target}")
        return target
    if pending.exists():
        if json.loads(pending.read_text(encoding="utf-8")) != signature:
            raise ValueError(f"stale pending road scan: {pending}")
        target.unlink(missing_ok=True)
    elif target.exists():
        raise FileExistsError(f"unverified road scan: {target}")
    else:
        osm_extract._write_json(pending, signature)
    connection.execute("LOAD spatial")
    logger.warning("scanning %s once", pbf)
    osm_extract._write_parquet_stage(connection, f"""
        SELECT kind, id, tags, lat, lon, refs, ref_types
        FROM ST_ReadOSM('{_sql_path(pbf)}')
        WHERE kind = 'node' OR (kind = 'way' AND (
            tags['highway'] IS NOT NULL OR tags['railway'] = 'platform'
            OR tags['public_transport'] = 'platform'))
    """, target)
    osm_extract._write_json(marker, {
        "signature": signature, "file": national._file_identity(target),
    })
    pending.unlink(missing_ok=True)
    return target


def build_batches(
    connection: duckdb.DuckDBPyConnection,
    candidates: Path,
    departments: Path,
    output: Path,
    *,
    config: NetworkConfig,
    cells_per_degree: int,
    hash_buckets: int,
) -> None:
    """Checkpoint ways by anchor département, including every referenced node."""
    output.mkdir(parents=True, exist_ok=True)
    identity = hashlib.sha256(json.dumps({
        "candidates": national._file_identity(candidates),
        "departments": national._file_identity(departments),
        "controls": config.control_highways,
        "grid": cells_per_degree,
        "buckets": hash_buckets,
        "version": 1,
        "logic": hashlib.sha256("\n".join(
            inspect.getsource(function) for function in (
                build_batches, national.build_node_grid_index, national._batch_index,
                national._batch_candidates,
            )
        ).encode()).hexdigest(),
    }, sort_keys=True).encode()).hexdigest()
    marker = output / "index.json"
    index = output / "index.parquet"
    pending = output / "index.pending.json"
    if marker.is_file():
        state = json.loads(marker.read_text(encoding="utf-8"))
        if (
            state.get("signature") != identity or not index.is_file()
            or state.get("file") != national._file_identity(index)
        ):
            raise ValueError(f"stale national road index: {output}")
    else:
        if pending.exists():
            if json.loads(pending.read_text(encoding="utf-8")) != {
                "signature": identity
            }:
                raise ValueError(f"stale pending road index: {pending}")
            index.unlink(missing_ok=True)
        elif index.exists():
            raise FileExistsError(f"unverified national road index: {index}")
        else:
            osm_extract._write_json(pending, {"signature": identity})
        national._batch_index(
            connection, candidates, departments, index, "true",
            f"list_contains({_sql_string_list(config.control_highways)}, "
            "n.tags['highway'])",
            cells_per_degree=cells_per_degree, hash_buckets=hash_buckets,
        )
        osm_extract._write_json(marker, {
            "signature": identity, "file": national._file_identity(index),
        })
        pending.unlink(missing_ok=True)
    batches = connection.execute(
        "SELECT DISTINCT batch FROM read_parquet(?) ORDER BY batch", [str(index)]
    ).fetchall()
    if not batches:
        raise ValueError("national road index has no batches")
    for (batch,) in batches:
        directory = output / f"dept={batch}"
        path = directory / "candidates.parquet"
        state_path = directory / "complete.json"
        pending_batch = directory / "pending.json"
        if state_path.is_file():
            state = json.loads(state_path.read_text(encoding="utf-8"))
            if (
                state.get("signature") != identity or not path.is_file()
                or state.get("file") != national._file_identity(path)
            ):
                raise ValueError(f"stale national road batch: {directory}")
            continue
        directory.mkdir(parents=True, exist_ok=True)
        if pending_batch.exists():
            if json.loads(pending_batch.read_text(encoding="utf-8")) != {
                "signature": identity
            }:
                raise ValueError(f"stale pending road batch: {pending_batch}")
            path.unlink(missing_ok=True)
        elif path.exists():
            raise FileExistsError(f"unverified national road batch: {path}")
        else:
            osm_extract._write_json(pending_batch, {"signature": identity})
        logger.warning("assembling road batch %s", batch)
        national._batch_candidates(connection, candidates, index, batch, path)
        bounds = connection.execute(
            "SELECT min(lon), min(lat), max(lon), max(lat), "
            "count(*) FILTER (WHERE kind = 'way'), "
            "count(*) FILTER (WHERE kind = 'node') FROM read_parquet(?)",
            [str(path)]
        ).fetchone()
        if bounds is None or any(value is None for value in bounds[:4]):
            raise ValueError(f"batch has no located nodes: {batch}")
        osm_extract._write_json(state_path, {
            "signature": identity, "file": national._file_identity(path),
            "bounds": bounds[:4], "ways": bounds[4], "nodes": bounds[5],
        })
        pending_batch.unlink(missing_ok=True)
    osm_extract._write_json(output / "complete.json", {
        "signature": identity, "batches": [batch for (batch,) in batches],
    })


def clip_area(
    connection: duckdb.DuckDBPyConnection,
    batch_roots: list[Path],
    area: AreaGeometry,
    output: Path,
    *,
    config: NetworkConfig,
) -> tuple[Path, Path]:
    """Clip by pilot node-in-halo semantics; retain complete ways and nodes (8.1)."""
    paths: list[str] = []
    for root in batch_roots:
        marker = root / "index.json"
        if not marker.is_file():
            raise FileNotFoundError(marker)
        signature = json.loads(marker.read_text(encoding="utf-8"))["signature"]
        completion = root / "complete.json"
        if not completion.is_file():
            raise FileNotFoundError(completion)
        completed = json.loads(completion.read_text(encoding="utf-8"))
        if completed["signature"] != signature:
            raise ValueError(f"stale road completion marker: {completion}")
        for batch in completed["batches"]:
            state_path = root / f"dept={batch}" / "complete.json"
            if not state_path.is_file():
                raise FileNotFoundError(state_path)
            state = json.loads(state_path.read_text(encoding="utf-8"))
            path = state_path.parent / "candidates.parquet"
            if (
                state["signature"] != signature or not path.is_file()
                or state["file"] != national._file_identity(path)
            ):
                raise ValueError(f"stale road batch: {path}")
            west, south, east, north = state["bounds"]
            if east >= area.west and west <= area.east and (
                north >= area.south and south <= area.north
            ):
                paths.append(str(path))
    if not paths:
        raise ValueError("no national road batches intersect the area")
    output.mkdir(parents=True, exist_ok=True)
    ways, nodes = output / "ways.parquet", output / "nodes.parquet"
    marker, pending = output / "complete.json", output / "pending.json"
    signature = hashlib.sha256(json.dumps({
        "batches": [national._file_identity(Path(path)) for path in paths],
        "area": hashlib.sha256(area.geometry_wkb).hexdigest(),
        "bounds": [area.west, area.south, area.east, area.north],
        "tags": config.kept_tags, "controls": config.control_highways,
        "tolerance": config.area_simplify_tolerance_m, "version": 1,
        "logic": hashlib.sha256("\n".join(
            inspect.getsource(function) for function in (
                clip_area, _prepare_area_polygon, _build_ways_candidates_query,
            )
        ).encode()).hexdigest(),
    }, sort_keys=True).encode()).hexdigest()
    if marker.is_file():
        state = json.loads(marker.read_text(encoding="utf-8"))
        if (
            state.get("signature") != signature
            or not ways.is_file() or not nodes.is_file()
            or state.get("files") != [
                national._file_identity(ways), national._file_identity(nodes)
            ]
        ):
            raise ValueError(f"stale area road extract: {output}")
        return ways, nodes
    if pending.exists():
        if json.loads(pending.read_text(encoding="utf-8")) != {"signature": signature}:
            raise ValueError(f"stale pending area extract: {output}")
        ways.unlink(missing_ok=True)
        nodes.unlink(missing_ok=True)
    elif ways.exists() or nodes.exists():
        raise FileExistsError(f"unverified area extract: {output}")
    else:
        osm_extract._write_json(pending, {"signature": signature})
    connection.execute("LOAD spatial")
    _prepare_area_polygon(connection, area, config.area_simplify_tolerance_m)
    connection.execute("""
        CREATE OR REPLACE TEMP TABLE _roads_source AS
        SELECT DISTINCT kind, id, tags, lat, lon, refs
        FROM read_parquet(?)
    """, [paths])
    conflicts = connection.execute("""
        SELECT count(*) FROM (
            SELECT kind, id FROM _roads_source
            GROUP BY kind, id HAVING count(*) > 1
        )
    """).fetchone()[0]
    if conflicts:
        raise ValueError(f"{conflicts} conflicting duplicate OSM objects")
    connection.execute("""
        CREATE OR REPLACE TEMP TABLE _osm_area_node_ids AS
        SELECT id AS node_id FROM _roads_source n CROSS JOIN _osm_area a
        WHERE n.kind = 'node' AND n.lon BETWEEN ? AND ? AND n.lat BETWEEN ? AND ?
          AND ST_Covers(a.geom, ST_Transform(ST_Point(n.lon, n.lat),
              'EPSG:4326', 'EPSG:3035', true))
    """, [area.west, area.east, area.south, area.north])
    connection.execute(
        "CREATE OR REPLACE TEMP TABLE _roads_ways AS "
        + _build_ways_candidates_query("_roads_source", config)
    )
    connection.execute(f"""
        CREATE OR REPLACE TEMP TABLE _roads_nodes AS
        SELECT n.id AS node_id, n.tags, n.lat, n.lon
        FROM _roads_source n
        WHERE n.kind = 'node' AND (
            n.id IN (SELECT unnest(refs) FROM _roads_ways)
            OR (n.id IN (SELECT node_id FROM _osm_area_node_ids)
                AND list_contains({_sql_string_list(config.control_highways)},
                                  n.tags['highway']))
        )
    """)
    missing = connection.execute("""
        SELECT count(*) FROM (
            SELECT DISTINCT unnest(refs) node_id FROM _roads_ways
        ) r ANTI JOIN _roads_nodes n USING (node_id)
    """).fetchone()[0]
    if missing:
        raise ValueError(f"{missing} selected way nodes are missing")
    if not connection.execute("SELECT count(*) FROM _roads_ways").fetchone()[0]:
        raise ValueError("area road extract contains no ways")
    for table, path in (("_roads_ways", ways), ("_roads_nodes", nodes)):
        osm_extract._write_parquet_stage(connection, f"SELECT * FROM {table}", path)
    osm_extract._write_json(marker, {
        "signature": signature,
        "files": [national._file_identity(ways), national._file_identity(nodes)],
    })
    pending.unlink(missing_ok=True)
    return ways, nodes


def main(argv: list[str] | None = None) -> int:
    """Run the national pass or clip a département without modifying pilot outputs."""
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    for action in ("scan", "clip"):
        command = sub.add_parser(action)
        command.add_argument("--state", type=int, required=True)
        command.add_argument("--root", type=Path, default=Path("."))
        if action == "clip":
            command.add_argument("--area", required=True)
            command.add_argument("--compare-pilot", action="store_true")
            command.add_argument(
                "--worker", action="store_true",
                help="use the area runner's resource limits and spill directory",
            )
    args = parser.parse_args(argv)
    root = args.root.resolve()
    network = load_network_config(root / "config" / "network.yaml")
    pilot = load_pilot_config(root / "config" / "pilot.yaml")
    if args.state not in network.states:
        raise ValueError(f"unsupported state: {args.state}")
    manifest = load_manifest(root / "config" / "sources.yaml")
    sources = {source.id: source for source in manifest}
    france = sources[network.states[args.state]]
    inputs = sorted(
        (source for source in manifest
         if source.source == "osm" and source.vintage == france.vintage),
        key=lambda source: source.id,
    )
    if france not in inputs:
        raise ValueError("France PBF is missing from the configured sources")
    if any(not (root / source.local_path).is_file() for source in inputs):
        missing = [source.id for source in inputs
                   if not (root / source.local_path).is_file()]
        raise FileNotFoundError(f"missing OSM snapshot sources: {', '.join(missing)}")
    contours = root / sources[network.contour_source_id].local_path
    national_dir = (
        root / pilot.paths["interim"] / "osm" / str(args.state) / "national_roads"
    )
    departments = shared_departments(root, Path(pilot.paths["interim"]))
    logs = root / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    task = f"national_roads_{args.action}_{args.state}"
    if args.action == "clip":
        task += f"_{args.area}"
    log_path = logs / f"{date.today().isoformat()}_{task}.log"
    summary_path = logs / f"{date.today().isoformat()}_{task}_summary.md"
    handler = logging.FileHandler(log_path, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    logger.addHandler(handler)
    national.logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    national.logger.setLevel(logging.INFO)
    started = time.monotonic()
    details = [
        "Inputs: " + ", ".join(str(root / source.local_path) for source in inputs),
        f"Area contours: {contours}",
        f"Shared partition departments: {departments}",
    ]
    try:
        resources = load_resources(root / "config" / "resources.yaml")
        road_resources = RoadResourceSettings.model_validate(
            yaml.safe_load(
                (root / "config" / "national_roads.yaml").read_text(encoding="utf-8")
            )
        )
        resources = resources.model_copy(update={
            "national": DuckDBLimits(
                memory_gb=road_resources.memory_gb, threads=road_resources.threads
            )
        })
        lock_name = road_resources.lock_name.format(
            year=date.fromisoformat(france.vintage).year
        )
        spill_settings = national.NationalOSMSettings.model_validate(
            yaml.safe_load(
                (root / "config" / "national_osm.yaml").read_text(encoding="utf-8")
            )
        )
        worker = args.action == "clip" and args.worker
        if worker and not all(os.environ.get(key) for key in (
            "PHD_DUCKDB_MEMORY_GB", "PHD_DUCKDB_THREADS",
            "PHD_DUCKDB_TEMP_DIRECTORY",
        )):
            raise RuntimeError("road clip worker requires area runner resource limits")
        reservation = (
            nullcontext() if worker else national_resources(
                resources, root, lock_name=lock_name,
                headroom_gb=road_resources.headroom_gb,
            )
        )
        with (
            reservation,
            national.observe_spill(
                Path(os.environ["PHD_DUCKDB_TEMP_DIRECTORY"]),
                spill_settings.spill_sample_interval_s,
            ) as observation,
            open_connection() as connection,
        ):
            settings = national.configure_spill_limit(connection, root)
            connection.execute("LOAD spatial")
            if args.action == "scan":
                for source in inputs:
                    source_started = time.monotonic()
                    work = national_dir / source.id
                    candidate = scan_candidates(
                        connection, root / source.local_path, work
                    )
                    build_batches(
                        connection, candidate, departments, work / "batches",
                        config=network, cells_per_degree=settings.grid_cells_per_degree,
                        hash_buckets=settings.hash_buckets,
                    )
                    batch_states = [
                        json.loads(path.read_text(encoding="utf-8"))
                        for path in (work / "batches").glob("dept=*\\complete.json")
                    ]
                    details.append(
                        f"Processed {source.id}: {work}; "
                        f"{time.monotonic() - source_started:.1f} s; "
                        f"{len(batch_states)} batches, "
                        f"{sum(item['ways'] for item in batch_states)} ways, "
                        f"{sum(item['nodes'] for item in batch_states)} batch nodes "
                        "(nodes may repeat)"
                    )
            else:
                spec = resolve_area(args.area, root)
                if spec.is_pilot:
                    raise ValueError("clip requires a département area, not pilot")
                if args.compare_pilot and spec.department != pilot.department:
                    raise ValueError("pilot comparison requires the pilot département")
                area = build_area(
                    connection, contours, area="pilot", department=spec.department,
                    halo_km=spec.halo_km,
                )
                output = (
                    area_root(spec, root) / pilot.paths["interim"] / "osm"
                    / str(args.state) / "national_roads"
                )
                ways, nodes = clip_area(
                    connection,
                    [national_dir / source.id / "batches" for source in inputs],
                    area, output, config=network,
                )
                counts = connection.execute(
                    "SELECT (SELECT count(*) FROM read_parquet(?)), "
                    "(SELECT count(*) FROM read_parquet(?))",
                    [str(ways), str(nodes)],
                ).fetchone()
                details.append(
                    f"Area extraction: {ways}, {nodes}; "
                    f"{counts[0]} ways, {counts[1]} nodes"
                )
                if args.compare_pilot:
                    edge_dir = output / "edge_check"
                    if (edge_dir / "edges.parquet").exists():
                        edge_marker = edge_dir / "_edges.json"
                        if (
                            not edge_marker.is_file()
                            or json.loads(edge_marker.read_text(encoding="utf-8")).get(
                                "signature"
                            ) != _input_signature(ways, nodes, network)
                        ):
                            raise ValueError(f"stale check edges: {edge_dir}")
                    built = build_directed_edges(
                        connection, ways, nodes, edge_dir, config=network,
                    )
                    pilot_edges = (
                        root / pilot.paths["base"] / "network" / str(args.state)
                        / "pilot" / "edges.parquet"
                    )
                    counts = compare_edges(
                        connection, pilot_edges, Path(built.edges_path)
                    )
                    details.append(f"Pilot edge comparison: {counts}")
                    if any(
                        counts[key] for key in ("missing", "extra", "different_lengths")
                    ):
                        raise ValueError(f"pilot edge comparison failed: {counts}")
        details.append(
            f"Sampled peak DuckDB spill: {observation.peak_bytes / 1e9:.2f} GB"
        )
        details.append(
            f"Peak process memory: {national._peak_memory_bytes() / 1e9:.2f} GB"
        )
        details.append(
            "Warnings: OSM extraction and cross-border source overlap unverified"
        )
        details.append(f"Elapsed: {time.monotonic() - started:.1f} s")
        summary_path.write_text(
            "# National road pass summary\n\n"
            + "\n".join(f"- {item}" for item in details)
            + f"\n- Log: {log_path}\n", encoding="utf-8",
        )
    except Exception:
        logger.exception("national road pass failed")
        summary_path.write_text(
            "# National road pass summary\n\n"
            + "\n".join(f"- {item}" for item in details)
            + f"\n- Failed; see {log_path}\n", encoding="utf-8",
        )
        raise
    finally:
        logger.removeHandler(handler)
        national.logger.removeHandler(handler)
        handler.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
