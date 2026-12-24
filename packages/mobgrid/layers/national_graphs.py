"""Prepare halo points and point-enabled area graphs (sections 4.2 and 8)."""

from __future__ import annotations

import argparse
import inspect
import json
import tempfile
import time
from datetime import date
from pathlib import Path

import duckdb
from acquire.manifest import load_manifest
from common.areas import network_halo_km
from common.config import load_pilot_config
from common.fileio import replace_with_retry
from common.grid import _CELL_ID_BASE
from landgrid.destinations import _create_boundary
from landgrid.nature.config import load_nature_config
from landgrid.nature.pipeline import _find_source

from mobgrid.graph import build as graph_build
from mobgrid.graph.csr import GRAPH_MODES
from mobgrid.layers import gridgraph
from mobgrid.osm.config import load_network_config


def _clip_points(
    connection: duckdb.DuckDBPyConnection,
    source: Path,
    output: Path,
    resolution: int,
    *,
    own: Path,
) -> None:
    """Clip to the halo and mark membership from the area's canonical points."""
    connection.execute(f"""
        COPY (
            SELECT p.* EXCLUDE (core),
                   EXISTS (
                       SELECT 1 FROM read_parquet('{gridgraph._sql_path(own)}') o
                       WHERE o.cell_id = p.cell_id AND o.core
                   ) AS core
            FROM read_parquet('{gridgraph._sql_path(source)}') p
            WHERE EXISTS (
                SELECT 1 FROM pilot_halo h
                WHERE ST_Covers(h.geom, ST_Point(
                    ((p.cell_id % {_CELL_ID_BASE}) + 0.5) * {resolution},
                    ((p.cell_id // {_CELL_ID_BASE}) + 0.5) * {resolution}
                ))
            ) OR EXISTS (
                SELECT 1 FROM read_parquet('{gridgraph._sql_path(own)}') o
                WHERE o.cell_id = p.cell_id AND o.core
            )
            ORDER BY p.cell_id
        ) TO '{gridgraph._sql_path(output)}' (FORMAT PARQUET, COMPRESSION ZSTD)
    """)


def _build_core_transit(
    connection: duckdb.DuckDBPyConnection,
    edges: Path,
    nodes: Path,
    points: Path,
    output: Path,
    resolution: int,
    classes: tuple[str, ...],
) -> None:
    """Generate routing-only transit cells owned by the core (section 4.2)."""
    car_from, car_to, highway, motorroad = gridgraph._edge_arrays(
        connection, edges, "car", classes
    )
    if highway is None or motorroad is None:
        raise ValueError("car candidate edge columns are missing")
    candidates = gridgraph.local_car_candidates(
        car_from, car_to, highway, motorroad, allowed_classes=classes
    )
    bike_from, bike_to, _, _ = gridgraph._edge_arrays(connection, edges, "bike")
    bike = gridgraph._largest_component(bike_from, bike_to, weak=False)
    for mode, ids in (("car", candidates), ("bike", bike)):
        gridgraph._register_candidate_nodes(connection, mode, ids)
        gridgraph._create_candidate_edge_lines(
            connection, edges, nodes, mode, classes if mode == "car" else ()
        )
    transit = gridgraph._candidate_transit_points(connection, nodes, resolution, points)
    connection.register("_national_transit", transit)
    try:
        connection.execute(f"""
            COPY (
                SELECT t.*, TRUE AS core
                FROM _national_transit t
                WHERE EXISTS (
                    SELECT 1 FROM department_boundary d
                    WHERE ST_Covers(d.geom, ST_Point(
                        ((t.cell_id % {_CELL_ID_BASE}) + 0.5) * {resolution},
                        ((t.cell_id // {_CELL_ID_BASE}) + 0.5) * {resolution}
                    ))
                )
                ORDER BY cell_id
            ) TO '{gridgraph._sql_path(output)}' (FORMAT PARQUET, COMPRESSION ZSTD)
        """)
    finally:
        connection.unregister("_national_transit")


def _merge_points(
    connection: duckdb.DuckDBPyConnection, points: Path, transit: Path, output: Path,
) -> None:
    """Combine clipped activity and canonical transit points without duplicates."""
    duplicate = connection.execute("""
        SELECT count(*) FROM read_parquet(?) p
        JOIN read_parquet(?) t USING (cell_id)
    """, [str(points), str(transit)]).fetchone()[0]
    if duplicate:
        raise ValueError(f"{duplicate} cells have both activity and transit points")
    connection.execute(f"""
        COPY (SELECT * FROM read_parquet('{gridgraph._sql_path(points)}')
              UNION ALL BY NAME
              SELECT * FROM read_parquet('{gridgraph._sql_path(transit)}'))
        TO '{gridgraph._sql_path(output)}' (FORMAT PARQUET, COMPRESSION ZSTD)
    """)


def run(
    state: int,
    *,
    root: Path = Path("."),
    repo_root: Path,
    check_only: bool = False,
) -> dict[str, object]:
    """Build checkpointed area graphs from national points and complete costs."""
    from mobgrid.layers.national_transit import _check_marker, load_files

    root = root.resolve()
    pilot = load_pilot_config(root / "config" / "pilot.yaml")
    network_halo = network_halo_km(
        root / "config" / "areas.yaml", clip_halo_km=pilot.halo_km
    )
    network = load_network_config(root / "config" / "network.yaml")
    if state not in pilot.years or state not in network.states:
        raise ValueError(f"unsupported state: {state}")
    base = root / pilot.paths["base"] / "network" / str(state) / "national"
    national = repo_root.resolve() / pilot.paths["base"] / "national" / str(state)
    settings = network.gridgraph
    point_names = (settings.points_200m_pattern, settings.points_1000m_pattern)
    dropped_names = (
        settings.points_200m_dropped_pattern,
        settings.points_1000m_dropped_pattern,
    )
    national_outputs = [national / name for name in (*point_names, *dropped_names)]
    national_marker = national / ".national_points.checkpoint.json"
    if not national_marker.is_file():
        raise FileNotFoundError(
            f"national points missing: {national_marker}; run "
            f"python -m mobgrid.layers.national_points --state {state}"
        )
    metadata = json.loads(national_marker.read_text(encoding="utf-8"))
    fingerprint = metadata.get("fingerprint")
    if not isinstance(fingerprint, str) or not gridgraph.checkpoint_matches(
        national_marker, fingerprint, national_outputs
    ):
        raise ValueError(f"national points are incomplete or stale: {national_marker}")
    files = load_files(root)
    transit = national / files.transit_points_file
    transit_marker = national / files.national_transit_checkpoint
    _check_marker(transit_marker, [transit])
    core = base / "core"
    local_points = [core / name for name in (*point_names, *dropped_names)]
    local_point_marker = core / settings.checkpoint_pattern
    _check_marker(local_point_marker, local_points)
    local_transit = core / files.transit_points_file
    local_transit_marker = core / files.area_transit_checkpoint
    _check_marker(local_transit_marker, [local_transit])
    cost_metadata = base / "car_peak_model.json"
    if not cost_metadata.is_file():
        raise FileNotFoundError(f"area costs metadata missing: {cost_metadata}")
    cost_status = json.loads(cost_metadata.read_text(encoding="utf-8")).get("status")
    if cost_status != "complete":
        raise ValueError(f"area costs are incomplete: {cost_metadata}")
    manifest = load_manifest(root / "config" / "sources.yaml")
    nature = load_nature_config(root / "config" / "nature.yaml")
    contours = root / _find_source(manifest, nature.contours_source).local_path
    edges, nodes, costs = (
        base / name for name in ("edges.parquet", "nodes.parquet", "edge_costs.parquet")
    )
    inputs = [
        edges,
        nodes,
        costs,
        cost_metadata,
        contours,
        national_marker,
        transit_marker,
        transit,
        local_point_marker,
        *local_points,
        local_transit_marker,
        local_transit,
        *national_outputs,
        root / "config" / "pilot.yaml",
        root / "config" / "network.yaml",
        root / "config" / "energy.yaml",
        root / "config" / "national_network.yaml",
        root / "config" / "areas.yaml",
        Path(inspect.getfile(run)),
        Path(inspect.getfile(graph_build)),
        Path(inspect.getfile(gridgraph)),
    ]
    missing = [path for path in inputs if not path.is_file()]
    if missing:
        raise FileNotFoundError(f"area graph input missing: {missing[0]}")
    fingerprint = gridgraph.point_fingerprint(inputs, f"graphs:{state}".encode())
    point_outputs = [base / name for name in point_names]
    outputs = [
        *point_outputs,
        *(base / "graph" / f"{mode}.npz" for mode in GRAPH_MODES),
    ]
    marker = base / "graph" / ".national_graphs.checkpoint.json"
    if check_only:
        return {
            "status": (
                "current"
                if gridgraph.checkpoint_matches(marker, fingerprint, outputs)
                else "stale"
            )
        }
    logs = root / settings.car_grid_log_directory
    logs.mkdir(parents=True, exist_ok=True)
    log = logs / f"{date.today()}_national_graphs_{state}.log"
    summary = logs / f"{date.today()}_national_graphs_{state}_summary.md"
    started = time.perf_counter()
    status = "failed"
    detail = ""
    try:
        if gridgraph.checkpoint_matches(marker, fingerprint, outputs):
            status = "skipped"
        else:
            marker.unlink(missing_ok=True)
            base.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(prefix=".area-points-", dir=base) as tmp:
                work = Path(tmp)
                with duckdb.connect() as connection:
                    connection.execute("LOAD spatial")
                    _create_boundary(connection, contours, pilot.department)
                    gridgraph._build_point_pilot_halo(
                        connection, contours, pilot.department, network_halo
                    )
                    child = work / point_names[0]
                    parent = work / point_names[1]
                    _clip_points(
                        connection, national / point_names[0], child, 200,
                        own=local_points[0],
                    )
                    _clip_points(
                        connection, national / point_names[1], parent, 1000,
                        own=local_points[1],
                    )
                    clipped_transit = work / files.transit_points_file
                    _clip_points(
                        connection, transit, clipped_transit, 1000, own=local_transit
                    )
                    combined = work / f"transit_{point_names[1]}"
                    _merge_points(connection, parent, clipped_transit, combined)
                    replace_with_retry(combined, parent)
                for source, target in zip((child, parent), point_outputs, strict=True):
                    replace_with_retry(source, target)
            graph_build.main(
                [
                    "--state",
                    str(state),
                    "--area",
                    "national",
                    "--no-report",
                    "--pilot-config",
                    str(root / "config" / "pilot.yaml"),
                    "--energy-config",
                    str(root / "config" / "energy.yaml"),
                    "--points-200m",
                    str(point_outputs[0]),
                    "--points-1000m",
                    str(point_outputs[1]),
                ]
            )
            if gridgraph.point_fingerprint(inputs, f"graphs:{state}".encode()) != (
                fingerprint
            ):
                raise ValueError("area graph inputs changed during construction")
            gridgraph.write_point_checkpoint(marker, fingerprint, outputs)
            status = "written"
        return {"status": status, "summary": summary}
    except Exception as error:
        detail = f"{type(error).__name__}: {error}"
        raise
    finally:
        elapsed = time.perf_counter() - started
        with log.open("a", encoding="utf-8") as stream:
            stream.write(f"{status}; {elapsed:.3f} s; {detail or 'no warnings'}\n")
        summary.write_text(
            f"# Area graphs {state}\n\n- Status: {status}\n- Seconds: {elapsed:.3f}\n"
            f"- Warning: {detail or 'none'}\n",
            encoding="utf-8",
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=int, required=True)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--repo-root", type=Path, required=True)
    args = parser.parse_args(argv)
    result = run(args.state, root=args.root, repo_root=args.repo_root)
    print(f"area graphs: {result['status']}; summary: {result['summary']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
