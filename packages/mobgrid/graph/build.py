"""Build per-mode OSM CSR graphs and their degree-2 contractions."""

from __future__ import annotations

import argparse
import tempfile
import time
from dataclasses import dataclass, replace
from pathlib import Path

import duckdb
import numpy as np
import numpy.typing as npt
import pyarrow as pa
import pyarrow.parquet as pq
from common.config import load_pilot_config
from common.fileio import replace_with_retry

from mobgrid.energy.rates import activity_rate_kj_per_min, load_energy_config
from mobgrid.graph.csr import (
    GRAPH_MODES,
    CSRGraph,
    GraphMode,
    build_csr_graph,
    graph_memory_bytes,
    legacy_graph_memory_bytes,
    save_graph,
    validate_edge_cost_join,
)
from mobgrid.graph.simplify import (
    contract_degree_two,
    largest_strong_component,
    weak_node_degrees,
)
from mobgrid.graph.split import split_graph_inputs


@dataclass(frozen=True)
class ModeGraphBuild:
    """Counts, memory and per-stage durations for one mode graph."""

    mode: GraphMode
    nodes_before_contraction: int
    edges_before_contraction: int
    nodes_after_contraction: int
    edges_after_contraction: int
    memory_before_bytes: int
    memory_after_bytes: int
    legacy_contracted_memory_bytes: int
    output_path: Path
    stage_seconds: tuple[tuple[str, float], ...]


@dataclass(frozen=True)
class GraphBuildResult:
    """Outputs and timing for a complete set of mode graphs."""

    validation_seconds: float
    modes: tuple[ModeGraphBuild, ...]
    trunk_nodes_outside_scc: tuple[int, ...] | None = None


def _sql_path(path: str | Path) -> str:
    return str(Path(path).resolve()).replace("\\", "/").replace("'", "''")


def _kept_node_mask(
    connection: duckdb.DuckDBPyConnection,
    edges_path: str | Path,
    nodes_path: str | Path,
    mode: GraphMode,
    graph: CSRGraph,
    split_nodes_path: str | Path | None = None,
) -> npt.NDArray[np.bool_]:
    """Flag signals, OSM junctions, mixed road classes and graph junctions."""
    edges_source = _sql_path(edges_path)
    nodes_source = _sql_path(nodes_path)
    node_table = f"SELECT * FROM read_parquet('{nodes_source}')"
    if split_nodes_path is not None:
        split_nodes_source = _sql_path(split_nodes_path)
        node_table += (
            f" UNION ALL BY NAME SELECT * FROM read_parquet('{split_nodes_source}')"
        )
    source_mode = "car" if mode == "car_local" else mode
    flagged = connection.execute(f"""
        WITH edge_ends AS (
            SELECT from_node_id AS node_id, way_id, highway
            FROM read_parquet('{edges_source}')
            WHERE mode = '{source_mode}'
            UNION ALL
            SELECT to_node_id AS node_id, way_id, highway
            FROM read_parquet('{edges_source}')
            WHERE mode = '{source_mode}'
        ),
        structural_nodes AS (
            SELECT node_id
            FROM edge_ends
            GROUP BY node_id
            HAVING count(DISTINCT way_id) > 1
                OR count(DISTINCT highway) > 1
        ),
        tagged_nodes AS (
            SELECT node_id
            FROM ({node_table}) node_table
            WHERE lower(coalesce(tags['highway'], '')) = 'traffic_signals'
               OR (lower(coalesce(tags['highway'], '')) = 'crossing'
                   AND lower(coalesce(tags['crossing'], '')) = 'traffic_signals')
               OR nullif(tags['junction'], '') IS NOT NULL
        )
        SELECT node_id FROM structural_nodes
        UNION
        SELECT node_id FROM tagged_nodes
    """).to_arrow_table()
    flagged_ids = np.asarray(
        flagged.column("node_id").to_numpy(zero_copy_only=False),
        dtype=np.int64,
    )
    kept = np.isin(graph.node_ids, flagged_ids)
    kept |= weak_node_degrees(graph) > 2
    return kept


def build_graphs(
    connection: duckdb.DuckDBPyConnection,
    edges_path: str | Path,
    edge_costs_path: str | Path,
    nodes_path: str | Path,
    output_directory: str | Path,
    *,
    reference_mass_kg: float,
    bike_mass_kg: float,
    car_energy_kj_per_s: float,
    points_200m: str | Path | None = None,
    points_1000m: str | Path | None = None,
    trunk_nodes: str | Path | None = None,
) -> GraphBuildResult:
    """Build contracted graphs, optionally preserving points and trunk boundaries."""
    point_nodes: dict[GraphMode, npt.NDArray[np.int64]] = {}
    boundary_nodes = _read_trunk_boundary_nodes(trunk_nodes) if trunk_nodes else None
    if points_200m is not None:
        point_nodes["foot"] = _read_point_nodes(points_200m, "node_id")
    if points_1000m is not None:
        point_nodes["car"] = _read_point_nodes(
            points_1000m, "node_id", allow_null=True
        )
        if "car_local" in GRAPH_MODES:
            point_nodes["car_local"] = point_nodes["car"]
        point_nodes["bike"] = _read_point_nodes(
            points_1000m, "bike_node_id", allow_null=True
        )
    destination = Path(output_directory)
    if not point_nodes and boundary_nodes is None:
        return _build_graphs(
            connection,
            edges_path,
            edge_costs_path,
            nodes_path,
            destination,
            reference_mass_kg=reference_mass_kg,
            bike_mass_kg=bike_mass_kg,
            car_energy_kj_per_s=car_energy_kj_per_s,
            point_nodes=point_nodes,
            points_200m=points_200m,
            points_1000m=points_1000m,
            boundary_nodes=boundary_nodes,
        )
    destination.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".points-build-", dir=destination) as tmp:
        stage = Path(tmp)
        result = _build_graphs(
            connection,
            edges_path,
            edge_costs_path,
            nodes_path,
            stage,
            reference_mass_kg=reference_mass_kg,
            bike_mass_kg=bike_mass_kg,
            car_energy_kj_per_s=car_energy_kj_per_s,
            point_nodes=point_nodes,
            points_200m=points_200m,
            points_1000m=points_1000m,
            boundary_nodes=boundary_nodes,
        )
        for mode, selected in point_nodes.items():
            with np.load(stage / f"{mode}.npz", allow_pickle=False) as archive:
                missing = np.setdiff1d(
                    selected, archive["node_ids"], assume_unique=True
                )
            if len(missing):
                raise ValueError(f"{mode} saved graph is missing {len(missing)} points")
        if boundary_nodes is not None:
            if result.trunk_nodes_outside_scc is None:
                raise ValueError("car_local boundary SCC validation was not performed")
            expected = np.setdiff1d(boundary_nodes, result.trunk_nodes_outside_scc)
            with np.load(stage / "car_local.npz", allow_pickle=False) as archive:
                missing = np.setdiff1d(
                    expected, archive["node_ids"], assume_unique=True
                )
            if len(missing):
                raise ValueError(
                    f"car_local saved graph is missing {len(missing)} boundaries"
                )
        for mode in GRAPH_MODES:
            replace_with_retry(stage / f"{mode}.npz", destination / f"{mode}.npz")
    return GraphBuildResult(
        result.validation_seconds,
        tuple(
            replace(summary, output_path=destination / f"{summary.mode}.npz")
            for summary in result.modes
        ),
        result.trunk_nodes_outside_scc,
    )


def _read_trunk_boundary_nodes(path: str | Path) -> npt.NDArray[np.int64]:
    """Read boundary node identifiers from section 8.5 trunk nodes."""
    table = pq.read_table(path, columns=["node_id", "is_boundary"])
    ids, boundary = table.column("node_id"), table.column("is_boundary")
    if (
        not pa.types.is_int64(ids.type)
        or not pa.types.is_boolean(boundary.type)
        or ids.null_count
        or boundary.null_count
    ):
        raise ValueError(f"{path}: invalid trunk node IDs or boundary flags")
    return np.unique(table.filter(boundary).column("node_id").to_numpy())


def _read_point_nodes(
    path: str | Path, column: str, *, allow_null: bool = False
) -> npt.NDArray[np.int64]:
    """Read distinct point-node identifiers, allowing absent mode nodes (4.2)."""
    table = pq.read_table(path, columns=[column])
    values = table.column(column)
    if not pa.types.is_int64(values.type) or (
        values.null_count and not allow_null
    ):
        raise ValueError(f"{path}: {column} must contain int64 node ids")
    selected = values.filter(values.is_valid())
    if not len(selected):
        raise ValueError(f"{path}: {column} has no point node ids")
    return np.unique(selected.to_numpy(zero_copy_only=False))


def _build_graphs(
    connection: duckdb.DuckDBPyConnection,
    edges_path: str | Path,
    edge_costs_path: str | Path,
    nodes_path: str | Path,
    output_directory: str | Path,
    *,
    reference_mass_kg: float,
    bike_mass_kg: float,
    car_energy_kj_per_s: float,
    point_nodes: dict[GraphMode, npt.NDArray[np.int64]],
    points_200m: str | Path | None = None,
    points_1000m: str | Path | None = None,
    boundary_nodes: npt.NDArray[np.int64] | None = None,
) -> GraphBuildResult:
    """Build SCC-filtered graphs, preserving validated point IDs when supplied."""
    graph_edges_path: str | Path = edges_path
    graph_costs_path: str | Path = edge_costs_path
    split_nodes_path: dict[GraphMode, Path] = {}
    if points_200m is not None or points_1000m is not None:
        split_inputs = split_graph_inputs(
            connection,
            edges_path,
            edge_costs_path,
            nodes_path,
            points_200m=points_200m,
            points_1000m=points_1000m,
        )
        graph_edges_path = split_inputs.edges_path
        graph_costs_path = split_inputs.edge_costs_path
        split_nodes_path.update(split_inputs.nodes_by_mode)
        if "car" in split_nodes_path:
            split_nodes_path["car_local"] = split_nodes_path["car"]
    started = time.perf_counter()
    validate_edge_cost_join(connection, graph_edges_path, graph_costs_path)
    validation_seconds = time.perf_counter() - started
    destination = Path(output_directory)
    destination.mkdir(parents=True, exist_ok=True)
    summaries = []
    outside_scc: tuple[int, ...] | None = None

    for mode in GRAPH_MODES:
        stages: list[tuple[str, float]] = []
        stage_started = time.perf_counter()
        graph = build_csr_graph(
            connection,
            graph_edges_path,
            graph_costs_path,
            mode,
            reference_mass_kg=reference_mass_kg,
            bike_mass_kg=bike_mass_kg,
            car_energy_kj_per_s=car_energy_kj_per_s,
        )
        stages.append(("join and CSR", time.perf_counter() - stage_started))

        stage_started = time.perf_counter()
        component = largest_strong_component(graph)
        if mode == "car_local" and boundary_nodes is not None:
            outside_scc = tuple(
                int(node) for node in np.setdiff1d(boundary_nodes, component.node_ids)
            )
        stages.append(("largest SCC", time.perf_counter() - stage_started))
        selected = point_nodes.get(mode)
        if selected is not None:
            missing = np.setdiff1d(selected, component.node_ids, assume_unique=True)
            if len(missing):
                raise ValueError(
                    f"{mode} graph is missing {len(missing)} point node(s) in its "
                    "largest component"
                )
        nodes_before = len(component.node_ids)
        edges_before = len(component.indices)

        stage_started = time.perf_counter()
        kept_nodes = _kept_node_mask(
            connection,
            graph_edges_path,
            nodes_path,
            mode,
            component,
            split_nodes_path.get(mode),
        )
        if selected is not None:
            kept_nodes |= np.isin(component.node_ids, selected)
        if mode == "car_local" and boundary_nodes is not None:
            kept_nodes |= np.isin(component.node_ids, boundary_nodes)
        stages.append(("kept-node flags", time.perf_counter() - stage_started))

        stage_started = time.perf_counter()
        contracted = contract_degree_two(component, kept_nodes)
        if selected is not None:
            missing = np.setdiff1d(selected, contracted.node_ids, assume_unique=True)
            if len(missing):
                raise ValueError(
                    f"{mode} graph contraction lost {len(missing)} point node(s)"
                )
        stages.append(("contraction", time.perf_counter() - stage_started))

        output_path = destination / f"{mode}.npz"
        stage_started = time.perf_counter()
        save_graph(contracted, output_path)
        stages.append(("write", time.perf_counter() - stage_started))
        summaries.append(
            ModeGraphBuild(
                mode=mode,
                nodes_before_contraction=nodes_before,
                edges_before_contraction=edges_before,
                nodes_after_contraction=len(contracted.node_ids),
                edges_after_contraction=len(contracted.indices),
                memory_before_bytes=graph_memory_bytes(component),
                memory_after_bytes=graph_memory_bytes(contracted),
                legacy_contracted_memory_bytes=legacy_graph_memory_bytes(contracted),
                output_path=output_path,
                stage_seconds=tuple(stages),
            )
        )

    return GraphBuildResult(validation_seconds, tuple(summaries), outside_scc)


def _memory_mib(byte_count: int) -> str:
    return f"{byte_count / (1024 * 1024):.1f}"


def _graph_report_section(
    result: GraphBuildResult,
    *,
    state: int,
    area: str,
) -> str:
    lines = [
        "## Graph build",
        "",
        f"- State / area: {state} / {area}",
        f"- One-to-one edge-cost validation: {result.validation_seconds:.2f} s",
        "- Memory counts include forward and transposed CSR arrays.",
        "- Legacy memory is estimated for the new contracted topology, without "
        "the new membership map; it is not a measurement of the old pilot graph.",
        "",
        "| Mode | Nodes before contraction | Edges before contraction | "
        "Nodes after contraction | Edges after contraction | "
        "Memory before (MiB) | Memory after (MiB) | Legacy estimate (MiB) |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for summary in result.modes:
        lines.append(
            f"| {summary.mode} | {summary.nodes_before_contraction:,} | "
            f"{summary.edges_before_contraction:,} | "
            f"{summary.nodes_after_contraction:,} | "
            f"{summary.edges_after_contraction:,} | "
            f"{_memory_mib(summary.memory_before_bytes)} | "
            f"{_memory_mib(summary.memory_after_bytes)} | "
            f"{_memory_mib(summary.legacy_contracted_memory_bytes)} |"
        )
    if result.trunk_nodes_outside_scc is not None:
        nodes = ", ".join(str(node) for node in result.trunk_nodes_outside_scc)
        lines.extend([
            "",
            f"- Trunk boundary nodes outside the car-local largest SCC: "
            f"{len(result.trunk_nodes_outside_scc)}",
            f"- Node IDs: {nodes or 'none'}",
        ])
    lines.extend(
        [
            "",
            "| Mode | Join and CSR (s) | Largest SCC (s) | Kept-node flags (s) | "
            "Contraction (s) | Write (s) |",
            "|---|---:|---:|---:|---:|---:|",
        ]
    )
    for summary in result.modes:
        timings = dict(summary.stage_seconds)
        lines.append(
            f"| {summary.mode} | {timings['join and CSR']:.2f} | "
            f"{timings['largest SCC']:.2f} | "
            f"{timings['kept-node flags']:.2f} | "
            f"{timings['contraction']:.2f} | {timings['write']:.2f} |"
        )
    lines.append("")
    return "\n".join(lines)


def write_graph_report(
    report_path: str | Path,
    result: GraphBuildResult,
    *,
    state: int,
    area: str,
) -> None:
    """Idempotently replace the graph-build section in the step 6 report."""
    report = Path(report_path)
    if not report.is_file():
        raise FileNotFoundError(f"build the step 6 report first: {report}")
    old = report.read_text(encoding="utf-8")
    marker = "\n## Graph build\n"
    if marker in old:
        start = old.index(marker)
        end = old.find("\n## ", start + len(marker))
        old = old[:start] + (old[end:] if end != -1 else "")
    section = _graph_report_section(result, state=state, area=area)
    temporary = report.with_suffix(".tmp.md")
    try:
        temporary.write_text(
            old.rstrip() + "\n\n" + section,
            encoding="utf-8",
        )
        replace_with_retry(temporary, report)
    finally:
        temporary.unlink(missing_ok=True)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=int, required=True)
    parser.add_argument("--area", choices=("pilot", "national"), default="pilot")
    parser.add_argument("--pilot-config", type=Path, default=Path("config/pilot.yaml"))
    parser.add_argument(
        "--energy-config", type=Path, default=Path("config/energy.yaml")
    )
    reports = parser.add_mutually_exclusive_group()
    reports.add_argument("--report", type=Path)
    reports.add_argument("--no-report", action="store_true")
    parser.add_argument("--points-200m", type=Path)
    parser.add_argument("--points-1000m", type=Path)
    parser.add_argument("--trunk-nodes", type=Path)
    return parser


def main(argv: list[str] | None = None) -> int:
    """Build all mode graphs and update the step 6 report."""
    args = _parser().parse_args(argv)
    pilot = load_pilot_config(args.pilot_config)
    energy = load_energy_config(args.energy_config)
    if args.state not in pilot.years:
        raise ValueError(f"unsupported state {args.state}; configured: {pilot.years}")

    root = args.pilot_config.resolve().parent.parent
    base = root / pilot.paths["base"] / "network" / str(args.state) / args.area
    edges_path = base / "edges.parquet"
    costs_path = base / "edge_costs.parquet"
    nodes_path = base / "nodes.parquet"
    output_directory = base / "graph"
    default_report = (
        root / "docs" / "data" / "step06_osm_pilot.md"
        if args.area == "pilot" and args.state == pilot.years[0]
        else root / "docs" / "data" / f"step06_osm_{args.area}_{args.state}.md"
    )
    report_path = args.report or default_report
    for path in (edges_path, costs_path, nodes_path):
        if not path.is_file():
            raise FileNotFoundError(path)
    if not args.no_report and not report_path.is_file():
        raise FileNotFoundError(f"build the step 6 report first: {report_path}")

    car_rate = activity_rate_kj_per_min(
        energy.activity_rates["driving_free_flow"],
        energy.rate_set,
        energy.reference_mass_kg,
    )
    connection = duckdb.connect()
    try:
        result = build_graphs(
            connection,
            edges_path,
            costs_path,
            nodes_path,
            output_directory,
            reference_mass_kg=energy.reference_mass_kg,
            bike_mass_kg=energy.bike.bike_mass_kg,
            car_energy_kj_per_s=car_rate / 60.0,
            points_200m=args.points_200m,
            points_1000m=args.points_1000m,
            trunk_nodes=args.trunk_nodes,
        )
    finally:
        connection.close()
    if not args.no_report:
        write_graph_report(
            report_path,
            result,
            state=args.state,
            area=args.area,
        )
    print(_graph_report_section(result, state=args.state, area=args.area))
    for summary in result.modes:
        print(f"Wrote {summary.output_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
