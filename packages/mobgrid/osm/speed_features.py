"""Build directed car-edge predictors using the radar fit definitions (8.1)."""

from __future__ import annotations

import argparse
import hashlib
import logging
import time
from datetime import date
from pathlib import Path

import duckdb
import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq
from common.config import load_pilot_config
from common.duckdb_io import open_connection

from mobgrid.osm import radar_speeds, speed_fit, speeds
from mobgrid.osm.config import NetworkConfig, load_network_config
from mobgrid.osm.costs import _checkpoint_matches, _file_signature, _save_checkpoint

logger = logging.getLogger(__name__)
_HEADING = "## All car-edge features"
_FEATURES = (
    "group_name",
    "road_class",
    "model_speed_limit_class",
    "link_indicator",
    "context",
    "lanes_value",
    "lanes_missing",
    "one_way",
    "dual_carriageway",
    "intersection_spacing_m",
    "intersection_density_400m",
    "activity_density_400m_log",
    "activity_density_4km_log",
    "mean_grade",
    "model_limit_kmh",
    "tile_id",
    "curvature",
)
_NUMERIC = set(_FEATURES) - {
    "group_name",
    "road_class",
    "model_speed_limit_class",
    "context",
    "tile_id",
}


def compute_batch(
    con: duckdb.DuckDBPyConnection,
    edges: Path,
    nodes: Path,
    origins: Path,
    jobs: Path,
    segments: pa.Table,
    network: NetworkConfig,
    targets_path: Path,
    batch: pa.Table | None = None,
) -> pa.Table:
    """Compute fit predictors for physical segments; distances are metres (8.1)."""
    chosen = segments if batch is None else batch
    targets = pa.table(
        {
            "segment": chosen["segment"],
            "mesure": pa.array(np.ones(len(chosen), dtype=np.int32)),
            "limite": chosen["model_limit_kmh"],
        }
    )
    try:
        pq.write_table(targets, targets_path)
        result = speed_fit._build_fit_features(
            con, edges, nodes, origins, jobs, [targets_path], segments, network
        )
    finally:
        targets_path.unlink(missing_ok=True)
    if len(result) != len(chosen):
        raise ValueError("some car segments could not be assigned fit features")
    return result.select(["segment", *_FEATURES])


def compare_matched(
    con: duckdb.DuckDBPyConnection,
    features: pa.Table,
    fit: pa.Table,
    tolerance: float,
) -> int:
    """Check all common model predictors against matched fit segments (8.1)."""
    con.register("_edge_batch_check", features)
    con.register("_fit_check", fit)
    checks = []
    for column in _FEATURES:
        if column in _NUMERIC:
            checks.append(
                f"""(a.{column} IS NULL) != (b.{column} IS NULL)
                OR (a.{column} IS NOT NULL AND b.{column} IS NOT NULL
                    AND (NOT isfinite(a.{column}::DOUBLE)
                         OR NOT isfinite(b.{column}::DOUBLE)
                         OR abs(a.{column}::DOUBLE - b.{column}::DOUBLE)
                            > {tolerance!r} * greatest(
                                1.0, abs(b.{column}::DOUBLE))))"""
            )
        else:
            checks.append(f"a.{column} IS DISTINCT FROM b.{column}")
    count, mismatches = con.execute(
        f"""SELECT count(*), count(*) FILTER (WHERE {" OR ".join(checks)})
        FROM _edge_batch_check a JOIN _fit_check b USING (segment)"""
    ).fetchone()
    if mismatches:
        raise ValueError(f"fit-feature mismatch on {mismatches} matched segments")
    return count


def _report(
    con: duckdb.DuckDBPyConnection, output: Path, report: Path, cutoff: int
) -> None:
    """Write aggregate feature quantiles and missing shares only (8.1)."""
    columns = (
        "model_limit_kmh",
        "untagged",
        "link_indicator",
        "lanes_value",
        "lanes_missing",
        "one_way",
        "dual_carriageway",
        "intersection_spacing_m",
        "intersection_density_400m",
        "activity_density_400m",
        "activity_density_4km",
        "activity_density_400m_log",
        "activity_density_4km_log",
        "curvature",
        "mean_grade",
        "urban",
    )
    con.execute(
        "CREATE OR REPLACE TEMP VIEW _report_features AS SELECT *, "
        "(context = 'urban')::INTEGER AS urban "
        f"FROM read_parquet('{speeds._sql_path(output)}')"
    )
    parts = []
    for column in columns:
        parts.append(
            f"""SELECT group_name, '{column}' AS variable, count(*) AS n,
            count(*) FILTER (WHERE {column} IS NULL) AS missing,
            quantile_cont({column}::DOUBLE, [0.0, 0.25, 0.5, 0.75, 1.0]) AS q
            FROM _report_features GROUP BY group_name"""
        )
    rows = con.execute(
        " UNION ALL ".join(parts) + " ORDER BY group_name, variable"
    ).fetchall()
    lines = [
        _HEADING,
        "",
        "Directed edges; fit definitions and centroid-based radii. Activity densities "
        "are residents plus jobs per km²; curvature is radians/km, spacing metres, "
        "grade absolute. Quantiles are min, P25, median, P75 and max. "
        f"Counts below {cutoff} are shown as <{cutoff}. "
        "Activity reflects the available pilot grids, including their coverage limits.",
        "",
        "| Group | Variable | Edges | Missing | Min | P25 | Median | P75 | Max |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for group, variable, count, missing, quantiles in rows:
        n = f"<{cutoff}" if count < cutoff else f"{count:,}"
        values = ["—"] * 5 if quantiles is None else [f"{v:.3g}" for v in quantiles]
        lines.append(
            f"| {group} | {variable} | {n} | {missing / count:.1%} | "
            + " | ".join(values)
            + " |"
        )
    lines.extend(["", "| Group | Variable | Value | Edges |", "|---|---|---|---:|"])
    for column in ("road_class", "model_speed_limit_class", "context"):
        categories = con.execute(
            f"""SELECT group_name, {column}, count(*) FROM _report_features
            GROUP BY group_name, {column} ORDER BY group_name, {column}"""
        ).fetchall()
        for group, value, count in categories:
            n = f"<{cutoff}" if count < cutoff else f"{count:,}"
            lines.append(f"| {group} | {column} | {value} | {n} |")
    existing = report.read_text(encoding="utf-8")
    before, marker, after = existing.partition(_HEADING)
    if marker:
        _, separator, tail = after.partition("\n## ")
        after = "\n## " + tail if separator else ""
    else:
        after = ""
    report.write_text(
        before.rstrip() + "\n\n" + "\n".join(lines) + "\n" + after, encoding="utf-8"
    )


def main(argv: list[str] | None = None) -> int:
    """Run resumable pilot edge-feature batches without refitting (sections 8.1, 12)."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=int, required=True)
    parser.add_argument(
        "--network-config", type=Path, default=Path("config/network.yaml")
    )
    parser.add_argument("--pilot-config", type=Path, default=Path("config/pilot.yaml"))
    args = parser.parse_args(argv)
    network = load_network_config(args.network_config)
    pilot = load_pilot_config(args.pilot_config)
    cfg = network.radar_speeds
    if (
        args.state != cfg.state
        or args.state not in pilot.years
        or cfg.department != pilot.department
    ):
        raise ValueError(
            "edge features require the configured radar pilot state and department"
        )
    root = args.pilot_config.resolve().parent.parent
    base = root / pilot.paths["base"] / "network" / str(args.state) / "pilot"
    edges, nodes, costs = (
        base / "edges.parquet",
        base / "nodes.parquet",
        base / "car_costs.parquet",
    )
    land = root / pilot.paths["interim"] / "landgrid"
    origins = land / f"origins_{args.state}_200m_composition.parquet"
    jobs = land / f"jobs_{args.state}_200m.parquet"
    out = root / cfg.output_directory
    out.mkdir(parents=True, exist_ok=True)
    fit_path = out / f"radar_fit_features_{args.state}.parquet"
    matched = [out / f"{item.source_id}_matched.parquet" for item in cfg.files]
    log_dir = root / cfg.log_directory
    log_dir.mkdir(parents=True, exist_ok=True)
    task = f"speed_features_{args.state}"
    log = log_dir / f"{date.today()}_{task}.log"
    summary = log_dir / f"{date.today()}_{task}_summary.md"
    handler = logging.FileHandler(log, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    started = time.monotonic()
    con = open_connection()
    try:
        fit_signature = {
            "edges": _file_signature(edges),
            "nodes": _file_signature(nodes),
            "costs": _file_signature(costs),
            "origins": _file_signature(origins),
            "jobs": _file_signature(jobs),
            "matched": [_file_signature(p) for p in matched],
            "logic_sha256": hashlib.sha256(
                Path(speed_fit.__file__).read_bytes()
            ).hexdigest(),
            "fit_config": cfg.fit.model_dump(mode="json"),
            "car_config": network.car_speed.model_dump(mode="json"),
            "oneway_yes": list(network.oneway_yes),
            "oneway_reverse": list(network.oneway_reverse),
        }
        if not _checkpoint_matches(
            out / f"radar_fit_features_{args.state}.json", fit_signature, fit_path
        ):
            raise ValueError(
                "existing radar fit features are missing or stale; no fit was run"
            )
        con.execute("LOAD spatial")
        segments, _ = radar_speeds.load_segments(con, edges, costs, network)
        fit = pq.read_table(fit_path)
        if len(set(fit["segment"].to_pylist())) != len(fit):
            raise ValueError("duplicate segments in radar fit features")
        signature = {
            "fit": _file_signature(fit_path),
            "inputs": fit_signature,
            "load_segments_sha256": hashlib.sha256(
                Path(radar_speeds.__file__).read_bytes()
            ).hexdigest(),
            "speeds_sha256": hashlib.sha256(
                Path(speeds.__file__).read_bytes()
            ).hexdigest(),
            "logic_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            "settings": network.speed_features.model_dump(mode="json"),
        }
        parts_dir = out / f"edge_features_{args.state}_parts"
        parts_dir.mkdir(parents=True, exist_ok=True)
        paths = []
        matched_count = 0
        size = network.speed_features.batch_segments
        for start in range(0, len(segments), size):
            part = parts_dir / f"{start:012d}.parquet"
            checkpoint = part.with_suffix(".json")
            part_signature = {
                **signature,
                "start": start,
                "count": min(size, len(segments) - start),
            }
            if _checkpoint_matches(checkpoint, part_signature, part):
                result = pq.read_table(part)
                logger.info("reusing batch %s", start)
            else:
                logger.info("computing batch %s", start)
                result = compute_batch(
                    con,
                    edges,
                    nodes,
                    origins,
                    jobs,
                    segments,
                    network,
                    parts_dir / f"{start:012d}.targets.tmp.parquet",
                    segments.slice(start, size),
                )
                temporary = part.with_suffix(".tmp.parquet")
                try:
                    pq.write_table(result, temporary)
                    temporary.replace(part)
                finally:
                    temporary.unlink(missing_ok=True)
                _save_checkpoint(checkpoint, part_signature, part)
            matched_count += compare_matched(
                con, result, fit, network.speed_features.comparison_tolerance
            )
            paths.append(str(part))
        if matched_count != len(fit):
            raise ValueError(
                "not all radar fit segments were checked against edge features"
            )
        con.register(
            "_all_physical_segments",
            segments.select(["segment", "edge_keys", "untagged"]),
        )
        output = out / f"edge_features_{args.state}.parquet"
        temporary = output.with_suffix(".tmp.parquet")
        try:
            con.execute(
                f"""COPY (
                    SELECT unnest(s.edge_keys) AS edge_key, s.untagged,
                           f.* EXCLUDE (segment),
                           exp(f.activity_density_400m_log) - 1
                               AS activity_density_400m,
                           exp(f.activity_density_4km_log) - 1 AS activity_density_4km
                    FROM read_parquet(?) f JOIN _all_physical_segments s USING (segment)
                ) TO '{speeds._sql_path(temporary)}'
                (FORMAT PARQUET, COMPRESSION ZSTD)""",
                [paths],
            )
            expected = pc.sum(pc.list_value_length(segments["edge_keys"])).as_py()
            actual, unique = con.execute(
                "SELECT count(*), count(DISTINCT edge_key) FROM read_parquet(?)",
                [str(temporary)],
            ).fetchone()
            if actual != expected or unique != expected:
                raise ValueError(
                    "edge feature output has missing or duplicate directed edges"
                )
            temporary.replace(output)
        finally:
            temporary.unlink(missing_ok=True)
        _save_checkpoint(output.with_suffix(".json"), signature, output)
        _report(con, output, root / cfg.report_path, cfg.report_suppression_count)
        summary.write_text(
            f"# Edge features run summary\n\nInputs: {edges}, {costs}, {nodes}, "
            f"{origins}, {jobs}, {fit_path}\n\n"
            f"- Directed edges: {actual:,}\n"
            f"- Matched segments checked: {matched_count:,}\n"
            f"- Elapsed: {time.monotonic() - started:.1f} s\n"
            "- Warnings: activity uses restricted inputs; fit definitions "
            "are provisional.\n"
            f"- Outputs: {output}, {root / cfg.report_path}\n",
            encoding="utf-8",
        )
        logger.info("completed %s", output)
    except Exception:
        logger.exception("edge feature construction failed")
        summary.write_text(
            f"# Edge features run summary\n\nFailed; see {log}.\n", encoding="utf-8"
        )
        raise
    finally:
        con.close()
        logger.removeHandler(handler)
        handler.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
