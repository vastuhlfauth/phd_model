"""Prepare radar matches and speed-fit predictors for one area (section 8.1)."""

from __future__ import annotations

import argparse
import hashlib
import inspect
import json
import logging
import tempfile
import time as clock
from datetime import date
from pathlib import Path

import duckdb
import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq
import shapely
from common.areas import AreaSpec, area_root, metropolitan_departments, resolve_area
from common.config import load_pilot_config
from common.duckdb_io import open_connection
from common.fileio import replace_with_retry

from mobgrid.osm import (
    national_radar_prepare,
    national_speed_fit,
    radar_speeds,
    speed_fit,
)
from mobgrid.osm.config import NetworkConfig, load_network_config
from mobgrid.osm.costs import (
    _checkpoint_matches,
    _file_signature,
    _prepare_unfitted_costs,
    _save_checkpoint,
)
from mobgrid.osm.speeds import _valid_maxspeed_sql

logger = logging.getLogger(__name__)

# The pre-9318a65 matcher differs only in its handling of invalid limits.
_PRE_MAXSPEED_RADAR_SHA256 = (
    "0a396ac5b1482abad5239ca7b956067fbff527958610027af6307ad147b282ee"
)
_MAXSPEED_RADAR_SHA256 = (
    "cf9a80aa62754e8634ab74c26ad984c302f940e60c54c7b63492303cdee5da81"
)
_LEGACY_LOGIC_PAIRS = {
    (
        "ee7e4b6915988424895f2fbb38dd01ded5ed9e726d463a04ff8d8298a15c24d6",
        "02c91f370318ecd1e79a245806b90e34dc08ae5a4af7cb67db4a2dc2d3e77d80",
    ),
    (
        "f25706c3504ded2f8e0ca1a1cdca2d654b3606c01eb20168bf814a15faf8f1d2",
        "02c91f370318ecd1e79a245806b90e34dc08ae5a4af7cb67db4a2dc2d3e77d80",
    ),
    (
        "5163f1eff87f03102462bf16d8823ce9986b5afa09832266aaeaf2f4d46d8ae9",
        "97b4b08fbf9bbbd08cf787e8344499ba90e1b56e5318289640bd031f5a8d90a4",
    ),
}
_LEGACY_COMPATIBLE_AREA_FUNCTION = (
    "fc9b978c09a6ad9de6ce4f205c85a87027e09f4dd7669f84453b5018f1f55817"
)
_LEGACY_COMPATIBLE_STAGE_FUNCTION = (
    "e5e325de867d9f9a1d999e400fe1b2796e79ab8cfd90b2d63c6d9cfc076783f7"
)


def count_invalid_maxspeeds(
    connection: duckdb.DuckDBPyConnection, edges: Path, ways: Path
) -> int:
    """Count directed car edges with a present but invalid maxspeed tag (8.1)."""
    missing, invalid = connection.execute(
        f"""
        SELECT count(*) FILTER (WHERE w.way_id IS NULL),
               count(*) FILTER (
                   WHERE w.tags['maxspeed'] IS NOT NULL
                     AND {_valid_maxspeed_sql("e.maxspeed_kmh")} IS NULL
               )
        FROM read_parquet(?) e LEFT JOIN read_parquet(?) w USING (way_id)
        WHERE e.mode = 'car'
        """,
        [str(edges), str(ways)],
    ).fetchone()
    if missing:
        raise ValueError(f"{missing} car edges have no source way in {ways}")
    return int(invalid)


def discover_area_inputs(
    repo_root: Path,
    spec: AreaSpec,
    *,
    state: int,
    base_path: Path,
    radar_output: Path,
) -> dict[str, Path]:
    """Resolve N1 core-cell tables and one area's halo network (section 8.1)."""
    if spec.is_pilot:
        raise ValueError("national radar discovery requires a department area")
    network_dir = (
        area_root(spec, repo_root) / base_path / "network" / str(state) / "national"
    )
    national = repo_root / base_path / "national" / str(state)
    radar = repo_root / radar_output / "national"
    return {
        "owners": radar / "inputs" / "owners.parquet",
        "edges": network_dir / "edges.parquet",
        "nodes": network_dir / "nodes.parquet",
        "origins": national / "origins_200m.parquet",
        "jobs": national / "jobs_200m.parquet",
        "output": radar / str(state) / spec.name,
    }


def _write_table(table: pa.Table, output: Path) -> None:
    temporary = output.with_suffix(".tmp.parquet")
    try:
        pq.write_table(table, temporary)
        replace_with_retry(temporary, output)
    finally:
        temporary.unlink(missing_ok=True)


def _logic_signature() -> dict[str, str]:
    logic = {
        module.__name__: hashlib.sha256(Path(module.__file__).read_bytes()).hexdigest()
        for module in (
            national_radar_prepare, national_speed_fit, radar_speeds, speed_fit
        )
    }
    logic["area"] = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    return logic


def _legacy_logic_compatible(old: dict, new: dict) -> bool:
    """Recognize only the pre-split matcher and the maxspeed repair."""
    digest = lambda function: hashlib.sha256(  # noqa: E731
        inspect.getsource(function).encode("utf-8")
    ).hexdigest()
    return (
        (old.get("area"), old.get("mobgrid.osm.national_radar_prepare"))
        in _LEGACY_LOGIC_PAIRS
        and old.get("mobgrid.osm.radar_speeds")
        in (_PRE_MAXSPEED_RADAR_SHA256, _MAXSPEED_RADAR_SHA256)
        and new.get("mobgrid.osm.radar_speeds") == _MAXSPEED_RADAR_SHA256
        and all(
            old.get(key) == new.get(key)
            for key in ("mobgrid.osm.national_speed_fit", "mobgrid.osm.speed_fit")
        )
        and digest(prepare_area) == _LEGACY_COMPATIBLE_AREA_FUNCTION
        and digest(national_radar_prepare._stage) == _LEGACY_COMPATIBLE_STAGE_FUNCTION
    )


def _retain_matches_for_activity_change(
    connection: duckdb.DuckDBPyConnection,
    matches: Path,
    signature: dict,
    edges: Path,
) -> None:
    """Keep verified matching when only feature activity inputs changed (8.1)."""
    marker = matches.with_suffix(".checkpoint.json")
    if not marker.is_file() or matches.with_suffix(".pending.json").exists():
        return
    old = json.loads(marker.read_text(encoding="utf-8"))["signature"]
    if (
        not _checkpoint_matches(marker, old, matches)
        or any(old.get(k) != signature[k] for k in ("department", "state", "network"))
        or len(old.get("inputs", [])) != 7
        or old["inputs"][:5] != signature["inputs"][:5]
        or old["inputs"][-2:] == signature["inputs"][-2:]
    ):
        return
    old_logic, new_logic = old.get("logic", {}), signature["logic"]
    for key in ("mobgrid.osm.national_speed_fit", "mobgrid.osm.speed_fit"):
        if old_logic.get(key) != new_logic[key]:
            return
    if old_logic != new_logic:
        if not _legacy_logic_compatible(old_logic, new_logic):
            return
        old_radar = old_logic.get("mobgrid.osm.radar_speeds")
        if old_radar != new_logic["mobgrid.osm.radar_speeds"]:
            if (
                old_radar != _PRE_MAXSPEED_RADAR_SHA256
                or new_logic["mobgrid.osm.radar_speeds"] != _MAXSPEED_RADAR_SHA256
            ):
                return
            invalid = connection.execute(
                f"SELECT count(*) FROM read_parquet(?) WHERE mode = 'car' "
                f"AND maxspeed_kmh IS NOT NULL "
                f"AND {_valid_maxspeed_sql('maxspeed_kmh')} IS NULL",
                [str(edges)],
            ).fetchone()[0]
            if invalid:
                return
    logger.info("retaining matches %s; only activity inputs changed", matches)
    _save_checkpoint(marker, signature, matches)


def area_checkpoint_current(repo_root: Path, spec: AreaSpec, state: int) -> bool:
    """Verify the saved radar inputs and outputs before reusing a runner marker."""
    network = load_network_config(repo_root / "config" / "network.yaml")
    pilot = load_pilot_config(repo_root / "config" / "pilot.yaml")
    paths = discover_area_inputs(
        repo_root, spec, state=state, base_path=Path(pilot.paths["base"]),
        radar_output=Path(network.radar_speeds.output_directory),
    )
    matches = paths["output"] / "matches.parquet"
    marker = matches.with_suffix(".checkpoint.json")
    if not marker.is_file() or matches.with_suffix(".pending.json").exists():
        return False
    metadata = json.loads(marker.read_text(encoding="utf-8"))
    signature = metadata["signature"]
    costs = paths["output"] / "unfitted" / "car_costs.parquet"
    inputs = [
        paths["owners"], paths["edges"], paths["nodes"], costs,
        costs.parent / "car.json", paths["origins"], paths["jobs"],
    ]
    current_logic = _logic_signature()
    if (
        not _checkpoint_matches(marker, signature, matches)
        or signature.get("department") != spec.department
        or signature.get("state") != state
        or signature.get("network") != network.model_dump(mode="json")
        or (
            signature.get("logic") != current_logic
            and not _legacy_logic_compatible(signature.get("logic", {}), current_logic)
        )
        or not all(path.is_file() for path in inputs)
        or signature.get("inputs") != [_file_signature(path) for path in inputs]
    ):
        return False
    features = paths["output"] / "features.parquet"
    feature_marker = features.with_suffix(".checkpoint.json")
    if features.with_suffix(".pending.json").exists():
        return False
    if features.exists() or feature_marker.exists():
        return _checkpoint_matches(
            feature_marker, {**signature, "matches": _file_signature(matches)}, features
        )
    with duckdb.connect() as connection:
        eligible = connection.execute(
            """SELECT count(*) FROM (
                SELECT segment FROM read_parquet(?) WHERE segment IS NOT NULL
                GROUP BY segment HAVING median(mesure) > 0
            )""",
            [str(matches)],
        ).fetchone()[0]
    return not eligible


def prepare_area(
    connection: duckdb.DuckDBPyConnection,
    *,
    department: str,
    state: int,
    owners: Path,
    edges: Path,
    nodes: Path,
    costs: Path | None,
    origins: Path,
    jobs: Path,
    output: Path,
    network: NetworkConfig,
) -> tuple[Path, Path | None]:
    """Match owned points to the area's halo and build N1 predictors (8.1)."""
    if department not in metropolitan_departments() or state not in network.states:
        raise ValueError("unsupported radar department or state")
    for path in (owners, edges, nodes, origins, jobs):
        if not path.is_file():
            raise FileNotFoundError(path)
    if costs is None:
        logger.info("preparing unfitted car costs for %s", department)
        costs = _prepare_unfitted_costs(
            connection, edges=edges, config=network, cache=output / "unfitted",
        )
    checkpoint = costs.parent / "car.json"
    inputs = (owners, edges, nodes, costs, checkpoint, origins, jobs)
    for path in (costs, checkpoint):
        if not path.is_file():
            raise FileNotFoundError(path)
    radar_speeds._validate_unfitted_baseline_costs(edges, costs, checkpoint, network)
    output.mkdir(parents=True, exist_ok=True)
    signature = {
        "department": department, "state": state, "logic": _logic_signature(),
        "network": network.model_dump(mode="json"),
        "inputs": [_file_signature(path) for path in inputs],
    }
    loaded: tuple[pa.Table, np.ndarray] | None = None

    def segments() -> tuple[pa.Table, np.ndarray]:
        nonlocal loaded
        if loaded is None:
            loaded = radar_speeds.load_segments(connection, edges, costs, network)
        return loaded

    matches = output / "matches.parquet"

    def build_matches() -> None:
        points = connection.execute(
            "SELECT * FROM read_parquet(?) WHERE department = ?",
            [str(owners), department],
        ).to_arrow_table()
        table, geometries = segments()
        matched = national_speed_fit.match_owned_measurements(
            points, table, geometries, department=department,
            distance_m=network.radar_speeds.match_distance_m,
            prefer_if_nearest=network.radar_speeds.match_preference_classes,
            preferred_classes=network.radar_speeds.match_preferred_classes,
        )
        _write_table(matched, matches)

    _retain_matches_for_activity_change(connection, matches, signature, edges)
    national_radar_prepare._stage(matches, signature, build_matches)
    matched_count = connection.execute(
        "SELECT count(*) FROM read_parquet(?) WHERE edge_key IS NOT NULL",
        [str(matches)],
    ).fetchone()[0]
    if not matched_count:
        return matches, None
    eligible = connection.execute("""
        SELECT count(*) FROM (
            SELECT segment FROM read_parquet(?) WHERE segment IS NOT NULL
            GROUP BY segment HAVING median(mesure) > 0
        )
    """, [str(matches)]).fetchone()[0]
    if not eligible:
        return matches, None
    features = output / "features.parquet"

    def build_features() -> None:
        table, geometries = segments()
        matched = pq.read_table(matches, columns=["segment", "edge_key"])
        matched = matched.filter(pc.is_valid(matched["segment"]))
        indices = pc.index_in(pc.unique(matched["segment"]), value_set=table["segment"])
        if indices.null_count:
            raise ValueError("matched radar segment is absent from the area network")
        selected = geometries[indices.to_numpy()]
        bounds = shapely.total_bounds(selected)
        if not np.isfinite(bounds).all():
            raise ValueError("matched radar geometries have invalid bounds")
        with tempfile.TemporaryDirectory(prefix="radar_activity_", dir=output) as temp:
            subset_origins, subset_jobs = national_speed_fit.write_activity_subset(
                connection, origins, jobs, Path(temp), bounds=tuple(bounds),
                radius_m=network.radar_speeds.fit.activity_density_radii_m[1],
                cell_resolution_m=network.radar_speeds.fit.activity_grid_cell_m,
            )
            result = speed_fit._build_fit_features(
                connection, edges, nodes, subset_origins, subset_jobs, [matches],
                table, network,
            )
        index = pc.index_in(result["segment"], value_set=table["segment"])
        if index.null_count:
            raise ValueError("feature segment is absent from the area network")
        keys = pc.list_element(pc.take(table["edge_keys"], index), 0)
        _write_table(result.append_column("edge_key", keys), features)

    national_radar_prepare._stage(features, {
        **signature, "matches": _file_signature(matches),
    }, build_features)
    return matches, features


def main(argv: list[str] | None = None) -> int:
    """Prepare one area's radar inputs from explicit network and N1 tables."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--department")
    parser.add_argument("--state", type=int, required=True)
    parser.add_argument("--area")
    parser.add_argument("--repo-root", type=Path)
    for name in ("owners", "edges", "nodes", "origins", "jobs"):
        parser.add_argument(f"--{name}", type=Path)
    parser.add_argument(
        "--costs", type=Path,
        help="verified unfitted costs; omit to build them in the output directory",
    )
    parser.add_argument("--ways", type=Path, help="source ways for invalid-tag counts")
    parser.add_argument("--output-directory", type=Path)
    parser.add_argument(
        "--network-config", type=Path, default=Path("config/network.yaml")
    )
    args = parser.parse_args(argv)
    network = load_network_config(args.network_config)
    if args.area:
        if args.repo_root is None or any(
            getattr(args, key) is not None
            for key in ("department", "owners", "edges", "nodes", "origins",
                        "jobs", "output_directory")
        ):
            parser.error("--area requires --repo-root and no explicit area inputs")
        repo_root = args.repo_root.resolve()
        spec = resolve_area(args.area, repo_root)
        pilot = load_pilot_config(repo_root / "config" / "pilot.yaml")
        paths = discover_area_inputs(
            repo_root, spec, state=args.state, base_path=Path(pilot.paths["base"]),
            radar_output=Path(network.radar_speeds.output_directory),
        )
        args.department = spec.department
        for key in ("owners", "edges", "nodes", "origins", "jobs"):
            setattr(args, key, paths[key])
        args.output_directory = paths["output"]
        if args.ways is None:
            args.ways = (
                area_root(spec, repo_root) / pilot.paths["interim"] / "osm"
                / str(args.state) / "national_roads" / "ways.parquet"
            )
    elif args.repo_root is not None or any(
        getattr(args, key) is None
        for key in ("department", "owners", "edges", "nodes", "origins", "jobs",
                    "output_directory")
    ):
        parser.error("supply --area and --repo-root, or all explicit area inputs")
    root = args.network_config.resolve().parent.parent
    logs = root / network.radar_speeds.log_directory
    logs.mkdir(parents=True, exist_ok=True)
    task = f"national_radar_area_{args.state}_{args.department}"
    log = logs / f"{date.today()}_{task}.log"
    summary = logs / f"{date.today()}_{task}_summary.md"
    handler = logging.FileHandler(log, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    logger.addHandler(handler)
    national_radar_prepare.logger.addHandler(handler)
    radar_speeds.logger.addHandler(handler)
    speed_fit.logger.addHandler(handler)
    national_radar_prepare.logger.setLevel(logging.INFO)
    logger.setLevel(logging.INFO)
    started = clock.monotonic()
    try:
        with open_connection() as connection:
            connection.execute("LOAD spatial")
            matches, features = prepare_area(
                connection, department=args.department, state=args.state,
                owners=args.owners, edges=args.edges, nodes=args.nodes,
                costs=args.costs, origins=args.origins, jobs=args.jobs,
                output=args.output_directory, network=network,
            )
            owned, matched = connection.execute(
                "SELECT count(*), count(edge_key) FROM read_parquet(?)", [str(matches)]
            ).fetchone()
            invalid_limits = (
                count_invalid_maxspeeds(connection, args.edges, args.ways)
                if args.ways is not None else None
            )
            if invalid_limits is None:
                logger.warning("invalid maxspeed tag count unavailable without --ways")
        costs_path = (
            args.costs or args.output_directory / "unfitted" / "car_costs.parquet"
        )
        summary.write_text(
            f"# National radar area {args.department}, {args.state}\n\n"
            f"Inputs: {args.owners}, {args.edges}, {args.nodes}, {costs_path}, "
            f"{args.origins}, {args.jobs}\n\n"
            f"Owned: {owned}; matched: {matched}; unmatched: {owned - matched}\n\n"
            f"Directed car edges with invalid maxspeed tags: "
            f"{invalid_limits if invalid_limits is not None else 'unavailable'}\n\n"
            f"Warnings: {'no eligible features' if features is None else 'none'}\n\n"
            f"Elapsed: {clock.monotonic() - started:.1f} s\n\n"
            f"Outputs: {matches}, {features}\n", encoding="utf-8",
        )
        return 0
    except Exception:
        logger.exception("national radar area preparation failed")
        summary.write_text(f"# National radar area\n\nFailed; see {log}.\n",
                           encoding="utf-8")
        raise
    finally:
        logger.removeHandler(handler)
        national_radar_prepare.logger.removeHandler(handler)
        radar_speeds.logger.removeHandler(handler)
        speed_fit.logger.removeHandler(handler)
        handler.close()


if __name__ == "__main__":
    raise SystemExit(main())
