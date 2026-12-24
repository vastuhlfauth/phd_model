"""Time-weighted national combined-car graph construction (section 8.5)."""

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
from common.areas import area_root, metropolitan_departments, resolve_area
from common.config import load_pilot_config
from common.duckdb_io import open_connection
from common.fileio import replace_with_retry
from common.grid import _CELL_ID_BASE

from mobgrid.energy.rates import load_energy_config
from mobgrid.graph.csr import CSRGraph, csr_from_indexed_edges, save_graph
from mobgrid.layers.gridgraph import (
    checkpoint_matches,
    point_fingerprint,
    write_point_checkpoint,
)
from mobgrid.layers.national_car_checks import component_membership
from mobgrid.layers.national_car_trunk import load_config
from mobgrid.layers.national_transit import _check_marker, load_files
from mobgrid.osm.config import car_period_files, load_network_config


def validate_unique_keys(table: pa.Table, names: tuple[str, ...]) -> None:
    """Reject duplicate or null directed layer keys."""
    for name in names:
        if name not in table.column_names or table[name].null_count:
            raise ValueError(f"missing or null key: {name}")
    with open_connection() as connection:
        connection.register("layer", table.select(names))
        keys = ", ".join(f'"{name}"' for name in names)
        duplicates = connection.execute(
            f"SELECT count(*) FROM (SELECT {keys} FROM layer "
            f"GROUP BY {keys} HAVING count(*) > 1)"
        ).fetchone()[0]
        if duplicates:
            raise ValueError(f"{duplicates} duplicate directed layer keys")


def filter_pilot_core(
    grid: pa.Table, connectors: pa.Table, bridges: pa.Table, nodes: pa.Table,
    boundary: Path, resolution_m: int,
) -> tuple[pa.Table, pa.Table, pa.Table]:
    """Keep grid origins and ramp-owned layers inside the Gironde core."""
    with open_connection() as connection:
        connection.execute("LOAD spatial")
        for name, table in (
            ("pilot_grid", grid), ("pilot_connectors", connectors),
            ("pilot_bridges", bridges), ("pilot_trunk_nodes", nodes),
        ):
            connection.register(name, table)
        connection.execute("""
            CREATE TEMP TABLE boundary AS
            SELECT ST_Union_Agg(ST_GeomFromWKB(geometry_wkb)) AS geom
            FROM read_parquet(?)
        """, [str(boundary)])
        if not connection.execute(
            "SELECT count(*) FROM boundary "
            "WHERE geom IS NOT NULL AND NOT ST_IsEmpty(geom)"
        ).fetchone()[0]:
            raise ValueError("pilot core boundary is missing or empty")
        missing = connection.execute("""
            SELECT count(*) FROM (
                SELECT node_id FROM pilot_connectors
                UNION SELECT from_node_id AS node_id FROM pilot_bridges
            ) e LEFT JOIN pilot_trunk_nodes n USING (node_id)
            WHERE n.node_id IS NULL OR n.x IS NULL OR n.y IS NULL
        """).fetchone()[0]
        if missing:
            raise ValueError(f"{missing} connector or bridge ramps lack coordinates")
        connection.execute(f"""
            CREATE TEMP TABLE core_cells AS
            SELECT g.from_cell FROM (SELECT DISTINCT from_cell FROM pilot_grid) g
            CROSS JOIN boundary b
            WHERE ST_Covers(b.geom, ST_Point(
                ((g.from_cell % {_CELL_ID_BASE}) + 0.5) * {resolution_m},
                ((g.from_cell // {_CELL_ID_BASE}) + 0.5) * {resolution_m}
            ))
        """)
        connection.execute("""
            CREATE TEMP TABLE core_ramps AS
            SELECT n.node_id FROM pilot_trunk_nodes n CROSS JOIN boundary b
            WHERE ST_Covers(b.geom, ST_Point(n.x, n.y))
        """)
        core_grid = connection.execute("""
            SELECT g.* FROM pilot_grid g JOIN core_cells c USING (from_cell)
        """).to_arrow_table()
        core_connectors = connection.execute("""
            SELECT c.* FROM pilot_connectors c
            JOIN core_ramps n USING (node_id)
        """).to_arrow_table()
        core_bridges = connection.execute("""
            SELECT g.* FROM pilot_bridges g
            JOIN core_ramps n ON n.node_id = g.from_node_id
        """).to_arrow_table()
    return core_grid, core_connectors, core_bridges


def _integer_column(table: pa.Table, name: str) -> np.ndarray:
    if name not in table.column_names:
        raise ValueError(f"missing graph field: {name}")
    column = table.column(name)
    if column.null_count or not pa.types.is_int64(column.type):
        raise ValueError(f"{name} must contain non-null int64 values")
    return np.asarray(column.to_numpy(), dtype=np.int64)


def _positions(
    table: pa.Table, column: str, keys: np.ndarray, offset: int = 0
) -> np.ndarray:
    values = _integer_column(table, column)
    positions = np.searchsorted(keys, values)
    valid = positions < len(keys)
    if np.any(~valid) or np.any(keys[positions[valid]] != values[valid]):
        raise ValueError(f"{column} refers to an unknown graph node")
    return positions + offset


def build_national_car_graph(
    points: pa.Table,
    transit: pa.Table,
    trunk_nodes: pa.Table,
    grid: pa.Table,
    links: pa.Table,
    connectors: pa.Table,
    bridges: pa.Table,
    *,
    periods: tuple[str, ...],
    reference_mass_kg: float,
    bike_mass_kg: float,
) -> tuple[CSRGraph, pa.Table]:
    """Combine canonical car cells and directed layers; times are seconds (8.5)."""
    cells = np.sort(np.concatenate((
        _integer_column(points, "cell_id"), _integer_column(transit, "cell_id"),
    )))
    trunks = np.sort(_integer_column(trunk_nodes, "node_id"))
    if not len(cells):
        raise ValueError("combined graph requires car-routable cells")
    if len(cells) != len(np.unique(cells)) or len(trunks) != len(np.unique(trunks)):
        raise ValueError("duplicate cell or trunk node ID")
    if not periods or len(periods) != len(set(periods)):
        raise ValueError("periods must be nonempty and unique")
    count = len(cells)
    source_grid = _positions(grid, "from_cell", cells)
    target_grid = _positions(grid, "to_cell", cells)
    source_links = _positions(links, "from_node_id", trunks, count)
    target_links = _positions(links, "to_node_id", trunks, count)
    source_bridges = _positions(bridges, "from_node_id", trunks, count)
    target_bridges = _positions(bridges, "to_node_id", trunks, count)
    connector_cells = _positions(connectors, "cell_id", cells)
    connector_nodes = _positions(connectors, "node_id", trunks, count)
    if "direction" not in connectors.column_names:
        raise ValueError("connectors require direction")
    direction = np.asarray(connectors.column("direction").to_pylist())
    if np.any(~np.isin(direction, ("entry", "exit"))):
        raise ValueError("connector directions must be entry or exit")
    sources = np.concatenate((
        source_grid, source_links,
        np.where(direction == "entry", connector_cells, connector_nodes),
        source_bridges,
    ))
    targets = np.concatenate((
        target_grid, target_links,
        np.where(direction == "entry", connector_nodes, connector_cells),
        target_bridges,
    ))
    weights = {}
    for name in ("time_ff_s", "distance_m", *(f"time_{p}_s" for p in periods)):
        arrays = []
        for table in (grid, links, connectors, bridges):
            if name not in table.column_names or table.column(name).null_count:
                raise ValueError(f"missing or null graph weight {name}")
            array = np.asarray(table.column(name).to_numpy(), dtype=np.float64)
            if (
                not np.isfinite(array).all() or np.any(array < 0)
                or np.any(array > np.finfo(np.float32).max)
            ):
                raise ValueError(f"invalid graph weight {name}")
            arrays.append(array)
        weights[name] = np.concatenate(arrays)
    weights["time_s"] = weights["time_ff_s"]
    total = count + len(trunks)
    graph = csr_from_indexed_edges(
        "combined_car", np.arange(total, dtype=np.int64), sources, targets, weights,
        reference_mass_kg=reference_mass_kg, bike_mass_kg=bike_mass_kg,
    )
    nodes = pa.table({
        "index": pa.array(np.arange(total, dtype=np.int64)),
        "kind": pa.chunked_array([
            pa.array(["cell"] * count, type=pa.string()),
            pa.array(["trunk"] * len(trunks), type=pa.string()),
        ]),
        "cell_id": pa.chunked_array([
            pa.array(cells), pa.nulls(len(trunks), type=pa.int64()),
        ]),
        "node_id": pa.chunked_array([
            pa.nulls(count, type=pa.int64()), pa.array(trunks),
        ]),
    })
    return graph, nodes


def assemble(
    state: int,
    *,
    root: Path = Path("."),
    input_root: Path | None = None,
    pilot_only: bool = False,
    scenario: str = "baseline",
    departments: Sequence[str] | None = None,
) -> dict[str, object]:
    """Assemble checkpointed national directed car layers (seconds, section 8.5)."""
    root = root.resolve()
    input_root = (input_root or root).resolve()
    pilot = load_pilot_config(input_root / "config" / "pilot.yaml")
    network = load_network_config(input_root / "config" / "network.yaml")
    config = load_config(input_root)
    files = load_files(input_root)
    if state not in pilot.years or state not in network.states:
        raise ValueError(f"unsupported state: {state}")
    if scenario not in ("baseline", "cap45") or (
        pilot_only and scenario != "baseline"
    ):
        raise ValueError("national graph scenario must be baseline or cap45")
    settings = network.gridgraph
    periods = tuple(sorted(car_period_files(network, "national")))
    national = root / pilot.paths["base"] / "national" / str(state)
    input_national = (
        input_root / pilot.paths["base"] / "national" / str(state)
    )
    work = root / pilot.paths["interim"] / config.pilot_directory / str(state)
    target = work if pilot_only else national
    if scenario == "cap45":
        target = national / "scenario=cap45"
    trunk_links, trunk_nodes = (
        target / config.trunk_links_file, target / config.trunk_nodes_file
    )
    trunk_marker = target / config.trunk_checkpoint
    outputs = [
        target / config.graph_file, target / config.graph_nodes_file,
        target / config.components_file,
    ]
    provenance_file = target / ".national_car_graph_provenance.json"
    marker = target / config.graph_checkpoint
    logs = root / settings.car_grid_log_directory
    logs.mkdir(parents=True, exist_ok=True)
    label = "pilot" if pilot_only else (
        "national" if scenario == "baseline" else "national_cap45"
    )
    prefix = f"{date.today()}_car_graph_{label}_{state}"
    log, summary = logs / f"{prefix}.log", logs / f"{prefix}_summary.md"
    status, warning, detail = "failed", "", ""
    started = time.perf_counter()
    inputs: list[Path] = []
    try:
        _check_marker(trunk_marker, [trunk_links, trunk_nodes])
        areas = (
            ("pilot",) if pilot_only else
            tuple(metropolitan_departments() if departments is None else departments)
        )
        grids, connectors, markers = [], [], []
        for area in areas:
            area_path = (
                input_root if pilot_only else area_root(
                    resolve_area(f"d{area}", input_root), input_root
                )
            )
            area_name = (
                "pilot" if pilot_only
                else "national" if scenario == "baseline"
                else "scenario=cap45"
            )
            base = area_path / pilot.paths["base"] / "network" / str(state) / area_name
            interim = (
                area_path / pilot.paths["interim"] / "network" / str(state) / area_name
            )
            grid = base / settings.car_grid_edges_pattern
            connector = base / settings.trunk_connectors_block5_transit_pattern
            if not pilot_only and scenario == "baseline":
                grid_marker = interim / settings.car_grid_checkpoint_pattern
                connector_marker = (
                    interim / settings.trunk_connector_checkpoint_block5_transit_pattern
                )
                _check_marker(grid_marker, [
                    grid, base / settings.car_grid_splits_pattern,
                    base / settings.car_grid_unreached_pattern,
                ])
                _check_marker(connector_marker, [
                    connector,
                    base / settings.trunk_connector_unreached_block5_transit_pattern,
                ])
                markers.extend((grid_marker, connector_marker))
            elif scenario == "cap45":
                from mobgrid.layers.cap45_pipeline import (
                    validate_cap45_layers,
                )

                validate_cap45_layers(area_path, state, "national")
                markers.append(
                    interim / ".cap45_layers.checkpoint.json"
                )
            grids.append(grid)
            connectors.append(connector)
        if pilot_only:
            base = root / pilot.paths["base"] / "network" / str(state) / "pilot"
            points = base / settings.points_1000m_pattern
            transit = None
            bridges = base / settings.trunk_bridges_pattern
            markers.append(root / settings.car_grid_gironde_boundary_path)
        else:
            points = input_national / settings.points_1000m_pattern
            point_outputs = [
                input_national / settings.points_200m_pattern,
                points,
                input_national / settings.points_200m_dropped_pattern,
                input_national / settings.points_1000m_dropped_pattern,
            ]
            point_marker = input_national / ".national_points.checkpoint.json"
            _check_marker(point_marker, point_outputs)
            transit = input_national / files.transit_points_file
            transit_marker = input_national / files.national_transit_checkpoint
            _check_marker(transit_marker, [transit])
            bridge_base = target if scenario == "cap45" else national
            bridges = bridge_base / files.national_bridges_file
            bridge_marker = bridge_base / files.national_bridges_checkpoint
            _check_marker(bridge_marker, [bridges])
            markers.extend((point_marker, transit_marker, bridge_marker))
        inputs = [
            points, *(() if transit is None else (transit,)), bridges,
            trunk_links, trunk_nodes, trunk_marker, *grids, *connectors, *markers,
            input_root / "config" / "pilot.yaml",
            input_root / "config" / "network.yaml",
            input_root / "config" / "energy.yaml",
            input_root / "config" / "national_car.yaml",
            Path(__file__), Path(inspect.getfile(component_membership)),
        ]
        missing = [path for path in inputs if not path.is_file()]
        if missing:
            raise FileNotFoundError(f"national car graph input missing: {missing[0]}")
        signature_label = label if departments is None else (
            f"{label}:{','.join(areas)}"
        )
        signature = f"national-car:{signature_label}:{state}".encode()
        fingerprint = point_fingerprint(inputs, signature)
        expected_inputs = [str(path.resolve()) for path in inputs]
        provenance_matches = False
        if provenance_file.is_file():
            saved = json.loads(provenance_file.read_text(encoding="utf-8"))
            provenance_matches = (
                saved.get("state") == state
                and saved.get("scenario") == scenario
                and saved.get("fingerprint") == fingerprint
                and saved.get("signature") == signature.decode()
                and saved.get("inputs") == expected_inputs
            )
        if (
            checkpoint_matches(marker, fingerprint, outputs)
            and provenance_matches
        ):
            status = "skipped"
        else:
            point_table = pq.ParquetFile(points).read(columns=["cell_id", "node_id"])
            point_table = point_table.filter(point_table["node_id"].is_valid()).select(
                ["cell_id"]
            )
            if transit is None:
                transit_table = point_table.slice(0, 0)
            else:
                transit_table = pq.ParquetFile(transit).read(
                    columns=["cell_id", "node_id"]
                )
                transit_table = transit_table.filter(
                    transit_table["node_id"].is_valid()
                ).select(["cell_id"])
            weights = ["time_ff_s", "distance_m", *(f"time_{p}_s" for p in periods)]

            def read_layers(paths: list[Path], keys: list[str]) -> pa.Table:
                return pa.concat_tables([
                    pq.ParquetFile(path).read(columns=[*keys, *weights])
                    for path in paths
                ])

            grid = read_layers(grids, ["from_cell", "to_cell"])
            connector = read_layers(connectors, ["cell_id", "node_id", "direction"])
            bridge = read_layers([bridges], ["from_node_id", "to_node_id"])
            links = read_layers([trunk_links], ["from_node_id", "to_node_id"])
            trunk_node_table = pq.ParquetFile(trunk_nodes).read()
            if pilot_only:
                grid, connector, bridge = filter_pilot_core(
                    grid, connector, bridge, trunk_node_table,
                    root / settings.car_grid_gironde_boundary_path,
                    settings.car_grid_resolution_m,
                )
            validate_unique_keys(grid, ("from_cell", "to_cell"))
            validate_unique_keys(connector, ("cell_id", "node_id", "direction"))
            validate_unique_keys(bridge, ("from_node_id", "to_node_id"))
            energy = load_energy_config(input_root / "config" / "energy.yaml")
            graph, graph_nodes = build_national_car_graph(
                point_table, transit_table,
                trunk_node_table.select(["node_id"]),
                grid, links, connector, bridge, periods=periods,
                reference_mass_kg=energy.reference_mass_kg,
                bike_mass_kg=energy.bike.bike_mass_kg,
            )
            components = component_membership(graph, graph_nodes)
            if point_fingerprint(inputs, signature) != fingerprint:
                raise ValueError("car graph inputs changed during assembly")
            target.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(prefix=".car-graph-", dir=target) as tmp:
                temporary = [Path(tmp) / path.name for path in outputs]
                temporary_provenance = (
                    Path(tmp) / ".national_car_graph_provenance.json"
                )
                save_graph(graph, temporary[0])
                pq.write_table(graph_nodes, temporary[1], compression="zstd")
                pq.write_table(components, temporary[2], compression="zstd")
                temporary_provenance.write_text(
                    json.dumps(
                        {
                            "state": state,
                            "scenario": scenario,
                            "fingerprint": fingerprint,
                            "signature": signature.decode(),
                            "inputs": [str(path.resolve()) for path in inputs],
                        },
                        sort_keys=True,
                    )
                    + "\n",
                    encoding="utf-8",
                )
                for source, destination in zip(temporary, outputs, strict=True):
                    replace_with_retry(source, destination)
                replace_with_retry(temporary_provenance, provenance_file)
            write_point_checkpoint(marker, fingerprint, outputs)
            status = "written"
        component_table = pq.ParquetFile(outputs[2]).read(
            columns=["component", "component_size"]
        )
        sizes = np.asarray(component_table["component_size"].to_numpy(), dtype=np.int64)
        labels = np.asarray(component_table["component"].to_numpy(), dtype=np.int64)
        detail = (
            f"- Scope: partial rehearsal ({', '.join(f'd{area}' for area in areas)})\n"
            if departments is not None and len(areas) < len(metropolitan_departments())
            else ""
        ) + (
            f"- Nodes: {len(labels)}\n- Strong components: {len(np.unique(labels))}\n"
            f"- Nodes outside largest component: {len(labels) - int(sizes.max())}\n"
            "- Component membership is reported; geographic islands are not "
            "automatically classified.\n"
        )
        return {"status": status, "graph": outputs[0], "nodes": outputs[1],
                "components": outputs[2], "marker": marker, "summary": summary}
    except Exception as exc:
        warning = f"{type(exc).__name__}: {exc}"
        raise
    finally:
        elapsed = time.perf_counter() - started
        with log.open("a", encoding="utf-8") as stream:
            stream.write(f"{status}; {elapsed:.3f}s; {warning}\n")
        summary.write_text(
            f"# {label} car graph {state}\n\n- Status: {status}\n{detail}"
            f"- Seconds: {elapsed:.3f}\n- Warning: {warning or 'none'}\n"
            f"- Inputs: {', '.join(map(str, inputs))}\n"
            f"- Outputs: {', '.join(map(str, outputs))}\n",
            encoding="utf-8",
        )


def validate_cap45_national_graph(
    root: Path, state: int, *, input_root: Path | None = None
) -> None:
    """Require a current national cap45 graph built from verified area layers."""
    root = root.resolve()
    input_root = (input_root or root).resolve()
    pilot = load_pilot_config(input_root / "config" / "pilot.yaml")
    config = load_config(input_root)
    target = (
        root / pilot.paths["base"] / "national" / str(state) / "scenario=cap45"
    )
    graph_marker = target / config.graph_checkpoint
    outputs = [
        target / config.graph_file,
        target / config.graph_nodes_file,
        target / config.components_file,
    ]
    _check_marker(graph_marker, outputs)
    provenance_file = target / ".national_car_graph_provenance.json"
    if not provenance_file.is_file():
        raise ValueError(
            "national cap45 graph provenance is missing; rerun national "
            f"graph assembly with --state {state} --scenario cap45"
        )
    provenance = json.loads(provenance_file.read_text(encoding="utf-8"))
    if (
        provenance.get("state") != state
        or provenance.get("scenario") != "cap45"
        or not isinstance(provenance.get("signature"), str)
        or not isinstance(provenance.get("inputs"), list)
    ):
        raise ValueError("national cap45 graph provenance is invalid")
    inputs = [Path(path) for path in provenance["inputs"]]
    if any(not path.is_file() for path in inputs) or point_fingerprint(
        inputs, provenance["signature"].encode()
    ) != provenance.get("fingerprint"):
        raise ValueError(
            "national cap45 graph is stale; rerun national car graph assembly"
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", required=True, type=int)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--pilot", action="store_true")
    parser.add_argument(
        "--scenario", choices=("baseline", "cap45"), default="baseline"
    )
    args = parser.parse_args(argv)
    result = assemble(
        args.state,
        root=args.root,
        pilot_only=args.pilot,
        scenario=args.scenario,
    )
    print(f"car graph: {result['status']}; {result['summary']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
