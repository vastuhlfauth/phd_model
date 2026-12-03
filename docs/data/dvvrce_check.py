"""Inspect radar measurements and match pilot points to physical car edges.

Distances are in metres in Lambert-93. The input edge geometry is EPSG:3035
as documented in osm_edges.md (section 8.1).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import time
from datetime import date
from pathlib import Path

import duckdb
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import shapely
from shapely import STRtree


def match_points(
    edges: np.ndarray, points: np.ndarray, max_distance: float
) -> tuple[np.ndarray, np.ndarray]:
    """Return deterministic nearest physical edge indices and distances in metres."""
    indices = np.full(len(points), -1, dtype=np.int64)
    distances = np.full(len(points), np.inf)
    if not len(points) or not len(edges):
        return indices, distances
    pairs, found_distances = STRtree(edges).query_nearest(
        points, max_distance=max_distance, return_distance=True, all_matches=True
    )
    order = np.lexsort((pairs[1], pairs[0], found_distances))
    pairs, found_distances = pairs[:, order], found_distances[order]
    _, first = np.unique(pairs[0], return_index=True)
    indices[pairs[0, first]] = pairs[1, first]
    distances[pairs[0, first]] = found_distances[first]
    return indices, distances


def connection() -> duckdb.DuckDBPyConnection:
    """Open DuckDB with the locally installed spatial extension."""
    con = duckdb.connect()
    con.execute("SET enable_progress_bar = false")
    con.execute("LOAD spatial")
    return con


def count_outside(
    tree: STRtree, lon: np.ndarray, lat: np.ndarray
) -> tuple[int, int, int]:
    """Count valid, invalid and outside points against WGS84 commune polygons."""
    valid = np.isfinite(lon) & np.isfinite(lat)
    points = shapely.points(lon[valid], lat[valid])
    pairs = tree.query(points, predicate="covered_by")
    inside = len(np.unique(pairs[0]))
    count = int(valid.sum())
    return count, len(valid) - count, count - inside


def fingerprint(path: Path) -> dict[str, int | str]:
    """Identify a local input for resumable report checkpoints."""
    stat = path.stat()
    return {
        "path": str(path.resolve()),
        "size": stat.st_size,
        "mtime_ns": stat.st_mtime_ns,
    }


def write_json(path: Path, value: object) -> None:
    """Atomically persist one completed checkpoint."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, indent=2), encoding="utf-8")
    temporary.replace(path)


def france(
    csv: Path,
    contours: Path,
    boundary_cache: Path,
    checkpoint_dir: Path,
    batch_size: int,
) -> dict[str, object]:
    """Count points outside France using the supplied WGS84 commune contours."""
    if batch_size <= 0:
        raise ValueError("Batch size must be positive")
    con = connection()
    boundary_meta = boundary_cache.with_suffix(".json")
    boundary_signature = fingerprint(contours)
    if boundary_cache.exists():
        if not boundary_meta.exists() or json.loads(
            boundary_meta.read_text(encoding="utf-8")
        ) != boundary_signature:
            raise ValueError("Boundary cache signature does not match the input")
        logging.info("Reusing boundary cache %s", boundary_cache)
    else:
        boundary_cache.parent.mkdir(parents=True, exist_ok=True)
        temporary = boundary_cache.with_suffix(".tmp.parquet")
        logging.info("Reading commune contours from %s", contours)
        con.execute(
            """COPY (SELECT ST_AsWKB(geom) AS geom FROM ST_Read(?))
               TO ? (FORMAT PARQUET)""",
            [str(temporary), str(contours)],
        )
        temporary.replace(boundary_cache)
        write_json(boundary_meta, boundary_signature)
    geometry = con.execute(
        "SELECT geom FROM read_parquet(?)", [str(boundary_cache)]
    ).to_arrow_table()
    tree = STRtree(shapely.from_wkb(geometry["geom"].to_pylist()))
    signature = {
        "csv": fingerprint(csv),
        "contours": boundary_signature,
        "script_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "batch_size": batch_size,
    }
    checkpoint_dir.mkdir(parents=True, exist_ok=True)
    signature_file = checkpoint_dir / "inputs.json"
    if signature_file.exists():
        if json.loads(signature_file.read_text(encoding="utf-8")) != signature:
            raise ValueError("Checkpoint signature does not match inputs")
    else:
        write_json(signature_file, signature)
    reader = con.execute(
        """SELECT try_cast(split_part(position, ' ', 1) AS DOUBLE) AS lat,
                  try_cast(split_part(position, ' ', 2) AS DOUBLE) AS lon,
                  position IS NULL AS position_null
           FROM read_csv(?)""",
        [str(csv)],
    ).to_arrow_reader(batch_size)
    totals = {"rows": 0, "position_null": 0, "invalid": 0, "valid": 0, "outside": 0}
    for number, batch in enumerate(reader):
        part = checkpoint_dir / f"part-{number:06d}.json"
        if part.exists():
            counts = json.loads(part.read_text(encoding="utf-8"))
        else:
            valid, invalid, outside = count_outside(
                tree,
                batch.column(1).to_numpy(zero_copy_only=False),
                batch.column(0).to_numpy(zero_copy_only=False),
            )
            counts = {
                "rows": batch.num_rows,
                "position_null": int(
                    batch.column(2).to_numpy(zero_copy_only=False).sum()
                ),
                "valid": valid,
                "invalid": invalid,
                "outside": outside,
            }
            write_json(part, counts)
            logging.info("Completed batch %d: %s", number, counts)
        if counts["rows"] != batch.num_rows:
            raise ValueError(f"Checkpoint batch {number} has a different size")
        for key in totals:
            totals[key] += counts[key]
    if not totals["rows"] or not totals["valid"]:
        raise ValueError("No rows or no valid coordinate pairs")
    result: dict[str, object] = {
        "input": str(csv),
        **totals,
        "position_null_percent": 100 * totals["position_null"] / totals["rows"],
        "invalid_percent": 100 * totals["invalid"] / totals["rows"],
        "outside_percent_of_valid": 100 * totals["outside"] / totals["valid"],
    }
    write_json(checkpoint_dir / "summary.json", result)
    return result


def prepare(csv: Path, boundary: Path, output: Path) -> None:
    """Select points covered by the EPSG:3035 department polygon."""
    con = connection()
    geom = con.execute(
        """SELECT ST_AsWKB(ST_Transform(ST_GeomFromWKB(geometry_wkb),
               'EPSG:3035', 'EPSG:4326', always_xy := true))
           FROM read_parquet(?)""",
        [str(boundary)],
    ).fetchall()
    if len(geom) != 1:
        raise ValueError("The boundary must contain exactly one polygon")
    polygon = shapely.from_wkb(geom[0][0])
    shapely.prepare(polygon)
    minx, miny, maxx, maxy = shapely.bounds(polygon)
    rows = con.execute(
        """SELECT date, position, mesure, limite, lat, lon FROM (
             SELECT *, try_cast(split_part(position, ' ', 1) AS DOUBLE) AS lat,
                       try_cast(split_part(position, ' ', 2) AS DOUBLE) AS lon
             FROM read_csv(?)
           ) WHERE lat BETWEEN ? AND ? AND lon BETWEEN ? AND ?""",
        [str(csv), miny, maxy, minx, maxx],
    ).to_arrow_table()
    points = shapely.points(
        rows["lon"].to_numpy(), rows["lat"].to_numpy()
    )
    mask = shapely.covers(polygon, points)
    selected = rows.filter(pa.array(mask))
    output.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(selected, output)
    con.register("pilot", selected)
    print("pilot rows:", len(selected), flush=True)
    for label, sql in [
        ("year_limit", """SELECT year(date), limite, count(*),
            round(100.0 * countif(mesure > limite) / count(*), 2),
            quantile_cont(mesure, [0.15, 0.5, 0.85])
            FROM pilot GROUP BY 1, 2 ORDER BY 1, 2"""),
        ("hour", """SELECT hour(date), count(*) FROM pilot
            GROUP BY 1 ORDER BY 1"""),
        ("weekday", """SELECT dayofweek(date), count(*) FROM pilot
            GROUP BY 1 ORDER BY 1"""),
    ]:
        print(label, con.execute(sql).fetchall(), flush=True)


def match(
    pilot: list[Path],
    edges: Path,
    costs: Path,
    output: Path,
    distances: list[float],
    covered_distance: float,
) -> None:
    """Match each point to the nearest undirected car segment in metres."""
    if not distances or covered_distance > max(distances):
        raise ValueError("Covered distance must not exceed the largest distance")
    con = connection()
    sql = """WITH physical AS (
        SELECT e.edge_key, e.highway, e.length_m, c.is_urban, e.geometry_wkb,
            row_number() OVER (
              PARTITION BY split_part(e.edge_key, ':', 1),
                           split_part(e.edge_key, ':', 2)
              ORDER BY e.edge_key
            ) AS direction_rank
        FROM read_parquet(?) e JOIN read_parquet(?) c USING (edge_key)
        WHERE e.mode = 'car'
    )
    SELECT edge_key, highway, length_m, is_urban,
           ST_AsWKB(ST_Transform(ST_GeomFromWKB(geometry_wkb),
                    'EPSG:3035', 'EPSG:2154', always_xy := true)) AS geom
    FROM physical WHERE direction_rank = 1 ORDER BY edge_key"""
    edge_table = con.execute(sql, [str(edges), str(costs)]).to_arrow_table()
    edge_geoms = shapely.from_wkb(edge_table["geom"].to_pylist())
    if not len(edge_geoms):
        raise ValueError("No car edges available")
    point_table = con.execute(
        """SELECT ST_X(p), ST_Y(p) FROM (
             SELECT ST_Transform(ST_Point(lon, lat), 'EPSG:4326',
                 'EPSG:2154', always_xy := true) p FROM read_parquet(?)
           )""",
        [[str(path) for path in pilot]],
    ).to_arrow_table()
    points = shapely.points(
        point_table.column(0).to_numpy(), point_table.column(1).to_numpy()
    )
    nearest, distance = match_points(edge_geoms, points, max(distances))
    result = {
        "measurements": len(points),
        "within_m": {
            str(d): int(np.count_nonzero(distance <= d)) for d in distances
        },
        "covered_distance_m": covered_distance,
    }
    counts = np.bincount(
        nearest[distance <= covered_distance], minlength=len(edge_geoms)
    )
    covered_counts = counts[counts > 0]
    result["covered_edge_count_deciles"] = (
        np.quantile(covered_counts, np.arange(1, 10) / 10).tolist()
        if len(covered_counts)
        else None
    )
    con.register("edges", edge_table.drop(["geom"]))
    con.register(
        "counts", pa.table({"edge_index": np.arange(len(counts)), "n": counts})
    )
    covered = con.execute(
        """WITH numbered AS (
             SELECT *, row_number() OVER () - 1 AS edge_index FROM edges
           )
           SELECT highway, is_urban, count(*) AS edges,
               sum(length_m) AS length_m,
               quantile_cont(n, [0.1, 0.2, 0.3, 0.4, 0.5,
                                 0.6, 0.7, 0.8, 0.9]) AS count_deciles
           FROM numbered JOIN counts USING (edge_index) WHERE n > 0
           GROUP BY 1, 2 ORDER BY 1, 2"""
    ).fetchall()
    result["covered_by_class_urban"] = covered
    output.parent.mkdir(parents=True, exist_ok=True)
    write_json(output, result)
    print(json.dumps(result, indent=2), flush=True)


def main() -> None:
    """Run one explicitly configured input file or matching stage."""
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    prep = sub.add_parser("prepare")
    prep.add_argument("--csv", type=Path, required=True)
    prep.add_argument("--boundary", type=Path, required=True)
    prep.add_argument("--output", type=Path, required=True)
    snap = sub.add_parser("match")
    snap.add_argument("--pilot", type=Path, nargs="+", required=True)
    snap.add_argument("--edges", type=Path, required=True)
    snap.add_argument("--costs", type=Path, required=True)
    snap.add_argument("--output", type=Path, required=True)
    snap.add_argument("--distances", type=float, nargs="+", required=True)
    snap.add_argument("--covered-distance", type=float, required=True)
    country = sub.add_parser("france")
    country.add_argument("--csv", type=Path, required=True)
    country.add_argument("--contours", type=Path, required=True)
    country.add_argument("--boundary-cache", type=Path, required=True)
    country.add_argument("--checkpoint-dir", type=Path, required=True)
    country.add_argument("--batch-size", type=int, required=True)
    country.add_argument("--log-dir", type=Path, required=True)
    args = parser.parse_args()
    started = time.monotonic()
    if args.command == "prepare":
        prepare(args.csv, args.boundary, args.output)
    elif args.command == "match":
        match(
            args.pilot, args.edges, args.costs, args.output,
            args.distances, args.covered_distance,
        )
    else:
        args.log_dir.mkdir(parents=True, exist_ok=True)
        log = args.log_dir / f"{date.today()}_dvvrce_france.log"
        summary = (
            args.log_dir / f"{date.today()}_dvvrce_france_{args.csv.stem}_summary.md"
        )
        logging.basicConfig(
            filename=log, level=logging.INFO, format="%(asctime)s %(message)s"
        )
        try:
            result = france(
                args.csv, args.contours, args.boundary_cache,
                args.checkpoint_dir, args.batch_size,
            )
        except Exception:
            logging.exception("France check failed")
            summary.write_text(
                f"# DVVRCE France check\n\nFailed; see {log}.\n", encoding="utf-8"
            )
            raise
        logging.info("Completed: %s", result)
        summary.write_text(
            f"# DVVRCE France check\n\nInput: {args.csv}\n\n"
            f"Contours: {args.contours}\n\nCounts: {result}\n\n"
            f"Output: {args.checkpoint_dir / 'summary.json'}\n\n"
            f"Elapsed: {time.monotonic() - started:.1f} s\n",
            encoding="utf-8",
        )
        print(json.dumps(result, indent=2), flush=True)
    print(f"elapsed seconds: {time.monotonic() - started:.1f}", flush=True)


if __name__ == "__main__":
    main()
