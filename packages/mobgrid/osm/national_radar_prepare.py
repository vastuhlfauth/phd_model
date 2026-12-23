"""Prepare checkpointed national radar ownership inputs (section 8.1)."""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import re
import time as clock
from collections.abc import Callable
from datetime import date, time
from pathlib import Path

import duckdb
from acquire.manifest import load_manifest
from common.areas import metropolitan_departments
from common.duckdb_io import open_connection
from common.fileio import replace_with_retry

from mobgrid.osm import national_speed_fit, radar_speeds
from mobgrid.osm.config import load_network_config
from mobgrid.osm.costs import _checkpoint_matches, _file_signature, _save_checkpoint
from mobgrid.osm.speeds import _sql_text

logger = logging.getLogger(__name__)


def _stage(output: Path, signature: dict, build: Callable[[], None]) -> None:
    """Reuse verified outputs or rebuild stale/interrupted stages safely."""
    checkpoint = output.with_suffix(".checkpoint.json")
    pending = output.with_suffix(".pending.json")
    previous = output.with_suffix(".previous.parquet")
    if _checkpoint_matches(checkpoint, signature, output):
        pending.unlink(missing_ok=True)
        previous.unlink(missing_ok=True)
        logger.info("reusing %s", output)
        return
    if checkpoint.exists():
        old = json.loads(checkpoint.read_text(encoding="utf-8"))
        logger.warning(
            "rebuilding stale checkpoint %s: old=%s new=%s",
            checkpoint, json.dumps(old.get("signature"), sort_keys=True),
            json.dumps(signature, sort_keys=True),
        )
    if pending.exists():
        old = json.loads(pending.read_text(encoding="utf-8"))
        if old != signature:
            logger.warning(
                "rebuilding stale pending stage %s: old=%s new=%s",
                pending, json.dumps(old, sort_keys=True),
                json.dumps(signature, sort_keys=True),
            )
    elif output.exists() and not checkpoint.exists():
        raise FileExistsError(f"unverified stage output: {output}")
    temporary = pending.with_suffix(".tmp.json")
    try:
        temporary.write_text(json.dumps(signature, sort_keys=True), encoding="utf-8")
        replace_with_retry(temporary, pending)
    finally:
        temporary.unlink(missing_ok=True)
    if output.exists():
        if previous.exists():
            output.unlink()
        else:
            replace_with_retry(output, previous)
    output.with_suffix(".tmp.parquet").unlink(missing_ok=True)
    logger.info("building %s", output)
    complete = False
    try:
        build()
        _save_checkpoint(checkpoint, signature, output)
        complete = True
    finally:
        if not complete and previous.exists():
            output.unlink(missing_ok=True)
            replace_with_retry(previous, output)
    pending.unlink()
    previous.unlink(missing_ok=True)


def _write_cores(
    connection: duckdb.DuckDBPyConnection,
    contours: Path,
    output: Path,
    departments: tuple[str, ...],
) -> None:
    """Union unsimplified 2026 communes into EPSG:3035 cores (8.1)."""
    connection.execute(
        f"CREATE OR REPLACE TEMP VIEW _radar_communes AS "
        f"SELECT * FROM ST_Read({_sql_text(str(contours))})"
    )
    invalid = connection.execute(
        "SELECT count(*) FROM _radar_communes WHERE departement IS NULL"
    ).fetchone()[0]
    if invalid:
        raise ValueError(f"{contours}: {invalid} null departement codes")
    codes = ", ".join(_sql_text(code) for code in departments)
    counts = connection.execute(f"""
        SELECT count(DISTINCT departement),
               count(*) FILTER (WHERE geom IS NULL OR ST_IsEmpty(geom))
        FROM _radar_communes WHERE departement IN ({codes})
    """).fetchone()
    if counts[0] != len(departments) or counts[1]:
        raise ValueError("missing departments or empty commune geometries")
    temporary = output.with_suffix(".tmp.parquet")
    try:
        connection.execute(f"""
            COPY (
                SELECT departement AS department,
                       ST_AsWKB(ST_Union_Agg(ST_Transform(
                           ST_MakeValid(geom), 'EPSG:4326', 'EPSG:3035', true
                       ))) AS geometry_wkb,
                       min(ST_XMin(geom)) AS minx, min(ST_YMin(geom)) AS miny,
                       max(ST_XMax(geom)) AS maxx, max(ST_YMax(geom)) AS maxy
                FROM _radar_communes
                WHERE departement IN ({codes})
                GROUP BY departement
            ) TO {_sql_text(str(temporary))} (FORMAT PARQUET, COMPRESSION ZSTD)
        """)
        replace_with_retry(temporary, output)
    finally:
        temporary.unlink(missing_ok=True)


def prepare_inputs(
    connection: duckdb.DuckDBPyConnection,
    *,
    contours: Path,
    sources: list[tuple[str, Path, str]],
    output: Path,
    departments: tuple[str, ...],
    periods: tuple[tuple[time, time], ...],
) -> Path:
    """Prepare per-source observations and exact owners in EPSG:3035 (8.1)."""
    if not sources or not departments or len(set(departments)) != len(departments):
        raise ValueError("radar sources and distinct departments are required")
    ids = [source_id for source_id, _, _ in sources]
    if len(set(ids)) != len(ids) or any(
        not re.fullmatch(r"[A-Za-z0-9_-]+", source_id) for source_id in ids
    ):
        raise ValueError("invalid or duplicate radar source identifiers")
    for path in [contours, *(source for _, source, _ in sources)]:
        if not path.is_file():
            raise FileNotFoundError(path)
    output.mkdir(parents=True, exist_ok=True)
    logic = {
        "prepare": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "radar": hashlib.sha256(Path(radar_speeds.__file__).read_bytes()).hexdigest(),
        "ownership": hashlib.sha256(
            Path(national_speed_fit.__file__).read_bytes()
        ).hexdigest(),
    }
    cores = output / "cores.parquet"
    _stage(cores, {
        "logic": logic, "contours": _file_signature(contours),
        "departments": list(departments),
    }, lambda: _write_cores(connection, contours, cores, departments))
    bounds = connection.execute(
        "SELECT min(minx), min(miny), max(maxx), max(maxy) FROM read_parquet(?)",
        [str(cores)],
    ).fetchone()
    if bounds is None or any(value is None for value in bounds):
        raise ValueError("national radar cores have no bounding box")
    owned_paths: list[Path] = []
    for source_id, source, delimiter in sources:
        points = output / f"{source_id}_points.parquet"
        _stage(points, {
            "logic": logic, "source": _file_signature(source),
            "source_id": source_id, "delimiter": delimiter,
            "periods": [[a.isoformat(), b.isoformat()] for a, b in periods],
            "bounds": list(bounds),
        }, lambda: national_speed_fit.prepare_radar_csv(
            connection, source, points, source_id=source_id, delimiter=delimiter,
            periods=periods, bounds=bounds,
        ))
        owners = output / f"{source_id}_owners.parquet"
        _stage(owners, {
            "logic": logic, "points": _file_signature(points),
            "cores": _file_signature(cores),
        }, lambda: national_speed_fit.assign_measurement_owners(
            connection, points, cores, owners
        ))
        owned_paths.append(owners)
    combined = output / "owners.parquet"

    def combine() -> None:
        listing = ", ".join(_sql_text(str(path)) for path in owned_paths)
        temporary = combined.with_suffix(".tmp.parquet")
        try:
            connection.execute(
                f"COPY (SELECT * FROM read_parquet([{listing}])) "
                f"TO {_sql_text(str(temporary))} (FORMAT PARQUET, COMPRESSION ZSTD)"
            )
            replace_with_retry(temporary, combined)
        finally:
            temporary.unlink(missing_ok=True)

    _stage(combined, {
        "logic": logic, "owners": [_file_signature(path) for path in owned_paths],
    }, combine)
    return combined


def main(argv: list[str] | None = None) -> int:
    """Prepare national radar inputs from configured sources and explicit contours."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--contours", type=Path, required=True)
    parser.add_argument("--output-directory", type=Path, required=True)
    parser.add_argument(
        "--network-config", type=Path, default=Path("config/network.yaml")
    )
    parser.add_argument("--manifest", type=Path, default=Path("config/sources.yaml"))
    args = parser.parse_args(argv)
    network = load_network_config(args.network_config)
    root = args.network_config.resolve().parent.parent
    sources = {source.id: source for source in load_manifest(args.manifest)}
    files = [
        (item.source_id, root / sources[item.source_id].local_path, item.delimiter)
        for item in network.radar_speeds.files
    ]
    log_dir = root / network.radar_speeds.log_directory
    log_dir.mkdir(parents=True, exist_ok=True)
    task = "national_radar_prepare"
    log = log_dir / f"{date.today()}_{task}.log"
    summary = log_dir / f"{date.today()}_{task}_summary.md"
    handler = logging.FileHandler(log, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    logger.addHandler(handler)
    radar_speeds.logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    started = clock.monotonic()
    try:
        with open_connection() as connection:
            connection.execute("LOAD spatial")
            owners = prepare_inputs(
                connection, contours=args.contours, sources=files,
                output=args.output_directory, departments=metropolitan_departments(),
                periods=network.radar_speeds.peak_periods,
            )
            owned, outside = connection.execute("""
                SELECT count(*) FILTER (WHERE department IS NOT NULL),
                       count(*) FILTER (WHERE department IS NULL)
                FROM read_parquet(?)
            """, [str(owners)]).fetchone()
        summary.write_text(
            f"# National radar input preparation\n\nInputs: {args.contours}; "
            f"{', '.join(str(path) for _, path, _ in files)}\n\n"
            f"Owned: {owned}; outside cores within bounding box: {outside}\n\n"
            "Warning: coordinates outside the metropolitan bounding box are "
            "excluded before projection and not counted here.\n\n"
            f"Elapsed: {clock.monotonic() - started:.1f} s\n\nOutput: {owners}\n",
            encoding="utf-8",
        )
        return 0
    except Exception:
        logger.exception("national radar input preparation failed")
        summary.write_text(f"# National radar preparation\n\nFailed; see {log}.\n",
                           encoding="utf-8")
        raise
    finally:
        logger.removeHandler(handler)
        radar_speeds.logger.removeHandler(handler)
        handler.close()


if __name__ == "__main__":
    raise SystemExit(main())
