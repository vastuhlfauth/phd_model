"""Merge and contract costed national car trunk edges (section 8.5)."""

from __future__ import annotations

import argparse
import inspect
import json
import tempfile
import time
from collections.abc import Sequence
from datetime import date
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import yaml
from common.areas import area_root, metropolitan_departments, resolve_area
from common.config import load_pilot_config
from common.duckdb_io import open_connection
from common.fileio import replace_with_retry
from pydantic import BaseModel, ConfigDict, Field, field_validator

from mobgrid.graph.csr import GRAPH_MODES
from mobgrid.layers.gridgraph import (
    checkpoint_matches,
    point_fingerprint,
    write_point_checkpoint,
)
from mobgrid.layers.national_transit import _check_marker
from mobgrid.layers.trunk import (
    TrunkInputs,
    _contract_directed_chains,
    _inputs,
    _prepare_car_edges,
    _promote_cycle_roots,
)
from mobgrid.osm.config import (
    GridGraphConfig,
    car_period_files,
    load_network_config,
)

# Bump when the per-area trunk-part outputs or their derivation change.
TRUNK_PART_VERSION = 1


class NationalCarConfig(BaseModel):
    """Names for independent national and Gironde verification products."""

    model_config = ConfigDict(extra="forbid")
    trunk_links_file: str
    trunk_nodes_file: str
    trunk_checkpoint: str
    graph_file: str
    graph_nodes_file: str
    components_file: str
    graph_checkpoint: str
    pilot_directory: str
    pilot_origins: int = Field(gt=0)
    pilot_destinations: int = Field(gt=0)

    @field_validator(
        "trunk_links_file", "trunk_nodes_file", "trunk_checkpoint", "graph_file",
        "graph_nodes_file", "components_file", "graph_checkpoint", "pilot_directory",
    )
    @classmethod
    def filename_only(cls, value: str) -> str:
        if not value or Path(value).name != value or value in {".", ".."}:
            raise ValueError(f"expected a filename: {value!r}")
        return value


def load_config(root: Path) -> NationalCarConfig:
    return NationalCarConfig.model_validate(yaml.safe_load(
        (root / "config" / "national_car.yaml").read_text(encoding="utf-8")
    ))


def merge_parts(
    edges: Sequence[pa.Table], nodes: Sequence[pa.Table]
) -> tuple[pa.Table, pa.Table]:
    """Deduplicate identical edge costs and union boundary flags across halos."""
    if not edges or not nodes:
        raise ValueError("national trunk requires area edge and node parts")
    edge_parts = pa.concat_tables(edges)
    if "edge_row" in edge_parts.column_names:
        edge_parts = edge_parts.drop(["edge_row"])
    node_parts = pa.concat_tables(nodes).select(
        ["node_id", "x", "y", "is_boundary", "is_signal"]
    )
    with open_connection() as connection:
        connection.register("edge_parts", edge_parts)
        connection.register("node_parts", node_parts)
        conflicts = connection.execute("""
            SELECT count(*) FROM (
                SELECT edge_key FROM (SELECT DISTINCT * FROM edge_parts)
                GROUP BY edge_key HAVING count(*) > 1
            )
        """).fetchone()[0]
        if conflicts:
            raise ValueError(f"{conflicts} trunk edges have conflicting area costs")
        bad_nodes = connection.execute("""
            SELECT count(*) FROM (
                SELECT node_id FROM node_parts
                GROUP BY node_id HAVING count(DISTINCT (x, y)) <> 1
                   OR count(*) FILTER (
                       WHERE node_id IS NULL OR x IS NULL OR y IS NULL
                          OR NOT isfinite(x) OR NOT isfinite(y)
                          OR is_boundary IS NULL OR is_signal IS NULL
                   ) > 0
            )
        """).fetchone()[0]
        if bad_nodes:
            raise ValueError(f"{bad_nodes} trunk nodes have conflicting coordinates")
        merged_edges = connection.execute(
            "SELECT DISTINCT * FROM edge_parts ORDER BY edge_key"
        ).to_arrow_table()
        merged_nodes = connection.execute("""
            SELECT node_id, first(x) AS x, first(y) AS y,
                   bool_or(is_boundary) AS is_boundary,
                   bool_or(is_signal) AS is_signal
            FROM node_parts GROUP BY node_id ORDER BY node_id
        """).to_arrow_table()
    return merged_edges, merged_nodes


def contract_trunk(
    edges: pa.Table, nodes: pa.Table, *, periods: tuple[str, ...]
) -> tuple[pa.Table, pa.Table]:
    """Contract directed chains, retaining ramps and signals; metres and seconds."""
    if not periods or len(set(periods)) != len(periods):
        raise ValueError("trunk periods must be nonempty and unique")
    node_ids = np.asarray(nodes["node_id"].to_numpy(), dtype=np.int64)
    if not len(node_ids) or np.any(np.diff(node_ids) <= 0):
        raise ValueError("trunk nodes must be unique and sorted")
    source_ids = np.asarray(edges["from_node_id"].to_numpy(), dtype=np.int64)
    target_ids = np.asarray(edges["to_node_id"].to_numpy(), dtype=np.int64)
    sources = np.searchsorted(node_ids, source_ids)
    targets = np.searchsorted(node_ids, target_ids)
    if (
        np.any(sources >= len(node_ids)) or np.any(targets >= len(node_ids))
        or not np.array_equal(node_ids[sources], source_ids)
        or not np.array_equal(node_ids[targets], target_ids)
    ):
        raise ValueError("trunk edge references a missing node")
    order = np.lexsort((np.arange(len(edges)), targets, sources))
    sources, targets = sources[order], targets[order]
    indptr = np.empty(len(node_ids) + 1, dtype=np.int64)
    indptr[0] = 0
    np.cumsum(np.bincount(sources, minlength=len(node_ids)), out=indptr[1:])
    incoming = np.bincount(targets, minlength=len(node_ids))
    outgoing = np.diff(indptr)
    kept = (
        np.asarray(nodes["is_boundary"].to_numpy(), dtype=bool)
        | np.asarray(nodes["is_signal"].to_numpy(), dtype=bool)
        | (incoming != 1) | (outgoing != 1)
    )
    if not _promote_cycle_roots(indptr, targets, kept):
        raise ValueError("invalid uncontracted trunk cycle")
    starts, ends, offsets, members, count, complete = _contract_directed_chains(
        indptr, targets, kept
    )
    if not complete:
        raise ValueError("trunk contraction did not account for every edge")
    rows = order[members[:offsets[count]]]
    starts_at = offsets[:count]
    columns: dict[str, pa.Array] = {
        "from_node_id": pa.array(node_ids[starts[:count]], type=pa.int64()),
        "to_node_id": pa.array(node_ids[ends[:count]], type=pa.int64()),
        "n_edges": pa.array(np.diff(offsets[:count + 1]), type=pa.int32()),
    }
    for name in ("distance_m", "time_ff_s", *(f"time_{p}_s" for p in periods)):
        values = np.asarray(edges[name].to_numpy(), dtype=np.float64)
        if not np.isfinite(values).all() or np.any(values < 0):
            raise ValueError(f"invalid trunk weight: {name}")
        totals = np.add.reduceat(values[rows], starts_at)
        columns[name] = pa.array(totals, type=pa.float32())
    lanes = np.asarray(edges["lanes_per_direction"].to_numpy(), dtype=np.int32)
    columns["lanes_min"] = pa.array(np.minimum.reduceat(lanes[rows], starts_at))
    columns["lanes_max"] = pa.array(np.maximum.reduceat(lanes[rows], starts_at))
    capacity = np.asarray(edges["capacity_vph"].to_numpy(), dtype=np.float64)
    minimum_capacity = np.minimum.reduceat(capacity[rows], starts_at)
    columns["capacity_vph"] = pa.array(
        minimum_capacity, mask=np.isnan(minimum_capacity), type=pa.float32()
    )
    return pa.table(columns), nodes.filter(pa.array(kept))


def _validate_area_graph(base: Path, settings: GridGraphConfig) -> Path:
    """Require the complete point-enabled graph checkpoint for an area."""
    outputs = [
        base / settings.points_200m_pattern,
        base / settings.points_1000m_pattern,
        *(base / "graph" / f"{mode}.npz" for mode in GRAPH_MODES),
    ]
    marker = base / "graph" / ".national_graphs.checkpoint.json"
    _check_marker(marker, outputs)
    return marker


def _area_part_paths(
    area_root_path: Path, state: int, scenario: str,
) -> tuple[Path, Path, Path]:
    """Return durable area trunk parts outside the disposable split directory."""
    pilot = load_pilot_config(area_root_path / "config" / "pilot.yaml")
    area_name = "national" if scenario == "baseline" else "scenario=cap45"
    directory = (
        area_root_path / pilot.paths["interim"] / "network" / str(state)
        / area_name / "national_trunk"
    )
    return (
        directory / "edges.parquet",
        directory / "nodes.parquet",
        directory / ".trunk_part.checkpoint.json",
    )


class StaleCleanedTrunkPartError(RuntimeError):
    """A cleaned area part is stale and its source splits must be rebuilt."""


def _area_part_persistent_fingerprint(
    state: int,
    department: str,
    scenario: str,
    source: TrunkInputs,
    settings: GridGraphConfig,
) -> str:
    """Fingerprint surviving trunk data, settings, and explicitly versioned logic."""
    inputs = [
        source.nodes,
        source.car_costs,
        *source.period_costs.values(),
    ]
    logic = json.dumps(
        {
            "version": TRUNK_PART_VERSION,
            "state": state,
            "department": department,
            "scenario": scenario,
            "period_names": tuple(sorted(source.period_costs)),
            "capacity_per_lane_vph": settings.capacity_per_lane_vph,
            "car_grid_resolution_m": settings.car_grid_resolution_m,
        },
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return point_fingerprint(
        inputs, b"trunk-part-clean:" + logic
    )


def prepare_area_part(
    area_root_path: Path,
    state: int,
    department: str,
    *,
    scenario: str = "baseline",
    read_only: bool = False,
) -> dict[str, object]:
    """Checkpoint a costed department trunk part before split cleanup (8.5)."""
    from mobgrid.layers.cap45_pipeline import validate_cap45_layers

    area_root_path = area_root_path.resolve()
    if scenario not in ("baseline", "cap45"):
        raise ValueError("area trunk scenario must be baseline or cap45")
    pilot = load_pilot_config(area_root_path / "config" / "pilot.yaml")
    area_name = "national" if scenario == "baseline" else "scenario=cap45"
    source, area_network = _inputs(area_root_path, state, area_name)
    settings = area_network.gridgraph
    periods = tuple(sorted(car_period_files(area_network, "national")))
    metadata = source.base / "car_peak_model.json"
    area_interim = (
        area_root_path / pilot.paths["interim"] / "network" / str(state)
    )
    baseline_source, baseline_network = _inputs(area_root_path, state, "national")
    graph_marker = _validate_area_graph(
        baseline_source.base, baseline_network.gridgraph
    )
    cap45_record_marker = (
        area_interim / "scenario=cap45" / ".cap45_layers.checkpoint.json"
    )
    cap45_marker = None
    if scenario == "cap45":
        validate_cap45_layers(area_root_path, state, "national")
        cap45_marker = cap45_record_marker
    details = json.loads(metadata.read_text(encoding="utf-8"))
    if (
        details.get("status") != "complete"
        or not isinstance(details.get("speed_fit"), dict)
        or not isinstance(details.get("peak_model"), dict)
        or not isinstance(details.get("provisional"), bool)
    ):
        raise ValueError(f"area {department} has invalid cost model metadata")
    inputs = [
        source.split_edges, source.split_costs, source.split_nodes,
        source.nodes, source.car_costs, *source.period_costs.values(),
        area_root_path / "config" / "network.yaml",
        area_root_path / "config" / "national_car.yaml",
        Path(inspect.getfile(_prepare_car_edges)), Path(__file__), metadata,
        graph_marker,
        *(() if cap45_marker is None else (cap45_marker,)),
    ]
    missing = [path for path in inputs if not path.is_file()]
    split_inputs = {
        source.split_edges, source.split_costs, source.split_nodes,
    }
    missing_splits = {path for path in missing if path in split_inputs}
    missing_other = [path for path in missing if path not in split_inputs]
    if missing_other or (missing_splits and missing_splits != split_inputs):
        raise FileNotFoundError(
            f"area {department} trunk part inputs missing: "
            f"{(missing_other or sorted(missing_splits))[0]}"
        )
    if read_only and not missing_splits:
        raise ValueError(
            f"area d{department} {scenario} is not cleaned; read-only "
            "rehearsal requires its durable trunk part and removed split inputs"
        )
    parts = _area_part_paths(area_root_path, state, scenario)
    part_edges, part_nodes, part_marker = parts
    clean_marker = part_marker.with_name(".trunk_part_clean.checkpoint.json")
    part_outputs = (part_edges, part_nodes)
    persistent_fingerprint = _area_part_persistent_fingerprint(
        state, department, scenario, source, settings,
    )
    if missing_splits == split_inputs:
        if checkpoint_matches(clean_marker, persistent_fingerprint, part_outputs):
            return {
                "status": "skipped", "edges": part_edges, "nodes": part_nodes,
                "marker": part_marker,
            }
        if not read_only:
            for marker in (
                part_marker, clean_marker, graph_marker, cap45_record_marker
            ):
                marker.unlink(missing_ok=True)
        raise StaleCleanedTrunkPartError(
            f"area d{department} {scenario} trunk part is stale after split "
            "cleanup"
            + (
                "; read-only validation left source checkpoints unchanged"
                if read_only else
                "; its graph and cap45 checkpoints were invalidated"
            )
            + ". Rerun the per-area network chain to recreate split inputs "
            "and the durable trunk part."
        )
    fingerprint = point_fingerprint(
        inputs, f"trunk-part:{state}:{department}:{scenario}".encode()
    )
    if (
        checkpoint_matches(part_marker, fingerprint, part_outputs)
        and checkpoint_matches(clean_marker, persistent_fingerprint, part_outputs)
    ):
        return {"status": "skipped", "edges": part_edges, "nodes": part_nodes,
                "marker": part_marker}
    with open_connection() as connection:
        _, edge_table, node_table = _prepare_car_edges(
            connection, source, period_names=periods,
            capacities=settings.capacity_per_lane_vph,
            resolution_m=settings.car_grid_resolution_m, allow_empty=True,
        )
    if point_fingerprint(
        inputs, f"trunk-part:{state}:{department}:{scenario}".encode()
    ) != fingerprint:
        raise ValueError(f"trunk inputs changed during area {department}")
    part_edges.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(
        prefix=".trunk-part-", dir=part_edges.parent
    ) as tmp:
        for table, path in zip(
            (edge_table, node_table), (part_edges, part_nodes), strict=True
        ):
            temporary = Path(tmp) / path.name
            pq.write_table(table, temporary, compression="zstd")
            replace_with_retry(temporary, path)
    write_point_checkpoint(part_marker, fingerprint, part_outputs)
    write_point_checkpoint(clean_marker, persistent_fingerprint, part_outputs)
    return {"status": "written", "edges": part_edges, "nodes": part_nodes,
            "marker": part_marker}


def produce(
    state: int,
    *,
    root: Path = Path("."),
    input_root: Path | None = None,
    pilot_only: bool = False,
    scenario: str = "baseline",
    departments: Sequence[str] | None = None,
    read_only_area_parts: bool = False,
) -> dict[str, object]:
    """Build a checkpointed national trunk from costed area inputs (8.5)."""
    root = root.resolve()
    input_root = (input_root or root).resolve()
    pilot = load_pilot_config(input_root / "config" / "pilot.yaml")
    network = load_network_config(input_root / "config" / "network.yaml")
    config = load_config(input_root)
    if state not in pilot.years or state not in network.states:
        raise ValueError(f"unsupported state: {state}")
    if scenario not in ("baseline", "cap45") or (
        pilot_only and scenario != "baseline"
    ):
        raise ValueError("national trunk scenario must be baseline or cap45")
    settings = network.gridgraph
    periods = tuple(sorted(car_period_files(network, "national")))
    national = root / pilot.paths["base"] / "national" / str(state)
    work = root / pilot.paths["interim"] / config.pilot_directory / str(state)
    if not pilot_only:
        work = root / pilot.paths["interim"] / "national" / str(state)
    if scenario == "cap45":
        national = national / "scenario=cap45"
        work = work / "scenario=cap45"
    target = work if pilot_only else national
    output = [target / config.trunk_links_file, target / config.trunk_nodes_file]
    marker = target / config.trunk_checkpoint
    logs = root / settings.car_grid_log_directory
    logs.mkdir(parents=True, exist_ok=True)
    label = "pilot" if pilot_only else (
        "national" if scenario == "baseline" else "national_cap45"
    )
    prefix = f"{date.today()}_car_trunk_{label}_{state}"
    log, summary = logs / f"{prefix}.log", logs / f"{prefix}_summary.md"
    started = time.perf_counter()
    status, warning, link_count = "failed", "", 0
    model_status = "pilot costs" if pilot_only else "not validated"
    models: tuple[dict[str, object], dict[str, object], bool] | None = None
    paths: list[Path] = []
    areas = (
        ("pilot",) if pilot_only else
        tuple(metropolitan_departments() if departments is None else departments)
    )
    scope = (
        f"partial rehearsal ({', '.join(f'd{area}' for area in areas)})"
        if not pilot_only and set(areas) != set(metropolitan_departments())
        else "all metropolitan departments"
    )
    try:
        part_files: list[tuple[Path, Path]] = []
        for area in areas:
            area_root_path = (
                input_root if pilot_only else area_root(
                    resolve_area(f"d{area}", input_root), input_root
                )
            )
            area_name = (
                "pilot" if pilot_only
                else "national" if scenario == "baseline"
                else "scenario=cap45"
            )
            source, area_network = _inputs(area_root_path, state, area_name)
            area_settings = area_network.gridgraph
            if (
                area_settings.car_grid_period_files != settings.car_grid_period_files
                or tuple(sorted(area_network.national_car_periods)) != periods
                or area_settings.capacity_per_lane_vph != settings.capacity_per_lane_vph
                or area_settings.car_grid_resolution_m != settings.car_grid_resolution_m
            ):
                raise ValueError(f"area {area} has incompatible trunk settings")
            if scenario == "cap45":
                from mobgrid.layers.cap45_pipeline import (
                    validate_cap45_layers,
                )

                validate_cap45_layers(area_root_path, state, "national")
            metadata = source.base / "car_peak_model.json"
            if not pilot_only:
                details = json.loads(metadata.read_text(encoding="utf-8"))
                fit, peak, provisional = (
                    details.get("speed_fit"), details.get("peak_model"),
                    details.get("provisional"),
                )
                if (
                    details.get("status") != "complete"
                    or not isinstance(fit, dict) or not isinstance(peak, dict)
                    or not isinstance(provisional, bool)
                ):
                    raise ValueError(f"area {area} has invalid cost model metadata")
                current = (fit, peak, provisional)
                if models is not None and models != current:
                    raise ValueError(f"area {area} uses different cost models")
                models = current
                model_status = "provisional Gironde peak" if provisional else "national"
            if pilot_only:
                part_directory = work / f"area={area}"
                parts = (
                    part_directory / "edges.parquet",
                    part_directory / "nodes.parquet",
                )
                part_marker = part_directory / ".trunk_part.checkpoint.json"
                inputs = [
                    source.split_edges, source.split_costs, source.split_nodes,
                    source.nodes, source.car_costs,
                    *source.period_costs.values(),
                    area_root_path / "config" / "network.yaml",
                    input_root / "config" / "national_car.yaml",
                    Path(inspect.getfile(_prepare_car_edges)), Path(__file__),
                ]
                missing = [path for path in inputs if not path.is_file()]
                if missing:
                    raise FileNotFoundError(
                        f"costed trunk input missing: {missing[0]}"
                    )
                fingerprint = point_fingerprint(
                    inputs, f"trunk-part:{state}:{area}".encode()
                )
                if not checkpoint_matches(part_marker, fingerprint, parts):
                    with open_connection() as connection:
                        _, edge_table, node_table = _prepare_car_edges(
                            connection, source, period_names=periods,
                            capacities=settings.capacity_per_lane_vph,
                            resolution_m=settings.car_grid_resolution_m,
                            allow_empty=True,
                        )
                    part_directory.mkdir(parents=True, exist_ok=True)
                    for table, path in zip(
                        (edge_table, node_table), parts, strict=True
                    ):
                        pq.write_table(table, path, compression="zstd")
                    write_point_checkpoint(part_marker, fingerprint, parts)
                part_edges, part_nodes = parts
            else:
                prepare_area_part(
                    area_root_path, state, area, scenario=scenario,
                    read_only=read_only_area_parts,
                )
                part_edges, part_nodes, part_marker = _area_part_paths(
                    area_root_path, state, scenario
                )
            paths.extend((part_edges, part_nodes, part_marker))
            part_files.append((part_edges, part_nodes))
            with log.open("a", encoding="utf-8") as stream:
                stream.write(f"{area}: prepared trunk part\n")
        fingerprint = point_fingerprint(
            [*paths, input_root / "config" / "national_car.yaml", Path(__file__)],
            f"national-trunk:{state}:{label}".encode(),
        )
        if checkpoint_matches(marker, fingerprint, output):
            status = "skipped"
        else:
            edges, nodes = merge_parts(
                [pq.ParquetFile(part[0]).read() for part in part_files],
                [pq.ParquetFile(part[1]).read() for part in part_files],
            )
            links, kept = contract_trunk(edges, nodes, periods=periods)
            if point_fingerprint(
                [*paths, input_root / "config" / "national_car.yaml", Path(__file__)],
                f"national-trunk:{state}:{label}".encode(),
            ) != fingerprint:
                raise ValueError("trunk parts changed during contraction")
            target.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(prefix=".trunk-", dir=target) as tmp:
                for table, path in zip((links, kept), output, strict=True):
                    temporary = Path(tmp) / path.name
                    pq.write_table(table, temporary, compression="zstd")
                    replace_with_retry(temporary, path)
            write_point_checkpoint(marker, fingerprint, output)
            status = "written"
        link_count = pq.ParquetFile(output[0]).metadata.num_rows
        return {"status": status, "links": output[0], "nodes": output[1],
                "marker": marker, "summary": summary}
    except Exception as exc:
        warning = f"{type(exc).__name__}: {exc}"
        raise
    finally:
        elapsed = time.perf_counter() - started
        with log.open("a", encoding="utf-8") as stream:
            stream.write(f"{status}: {link_count} links; {elapsed:.3f}s; {warning}\n")
        summary.write_text(
            f"# {label} car trunk {state}\n\n- Status: {status}\n"
            f"- Scope: {scope}\n"
            f"- Links: {link_count}\n- Seconds: {elapsed:.3f}\n"
            f"- Cost models: {model_status}\n"
            f"- Warnings: {warning or 'none'}\n"
            f"- Inputs: {', '.join(map(str, paths))}\n"
            f"- Outputs: {', '.join(map(str, output))}\n",
            encoding="utf-8",
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", required=True, type=int)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--pilot", action="store_true")
    parser.add_argument(
        "--prepare-area", action="store_true",
        help="prepare or validate one durable area trunk part",
    )
    parser.add_argument("--department")
    parser.add_argument(
        "--scenario", choices=("baseline", "cap45"), default="baseline"
    )
    args = parser.parse_args(argv)
    if args.prepare_area:
        if args.pilot or args.department is None:
            parser.error("--prepare-area requires --department and cannot use --pilot")
        spec = resolve_area(f"d{args.department}", args.root)
        area_path = area_root(spec, args.root)
        result = prepare_area_part(
            area_path, args.state, args.department, scenario=args.scenario
        )
        print(
            f"area car trunk part: {result['status']}; "
            f"{result['edges']}; {result['nodes']}"
        )
    else:
        if args.department is not None:
            parser.error("--department requires --prepare-area")
        result = produce(
            args.state,
            root=args.root,
            pilot_only=args.pilot,
            scenario=args.scenario,
        )
        print(f"car trunk: {result['status']}; {result['summary']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
