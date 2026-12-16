"""Section 13 validation of stored O-D products against plain searches."""

from __future__ import annotations

import json
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

import duckdb
import numpy as np
import pyarrow.parquet as pq
from common.config import load_pilot_config
from landgrid.destinations import (
    load_config as load_destinations_config,
)
from landgrid.services.code_list import load_config as load_services_config

from mobgrid.energy.rates import load_energy_config
from mobgrid.graph.config import load_search_config
from mobgrid.graph.csr import CSRGraph
from mobgrid.graph.dijkstra import SearchResult, SearchWorkspace, search
from mobgrid.od.compute import (
    IntraCellEdgeMedians,
    Mode,
    ProductInputs,
    TerminalValues,
    _cell_node_index,
    _column,
    _driving_energy_params,
    _find_graph_nodes,
    _load_intra_edge_medians,
    _load_search_inputs,
    _period_graph,
    _source_secondary,
    _terminal_values,
    _tile_names,
    _walk_detour_path,
    resolve_run_paths,
)
from mobgrid.od.config import OdConfig, load_od_config
from mobgrid.od.walk import neighbour_detours, walk_self_trip
from mobgrid.osm.config import load_network_config


@dataclass(frozen=True)
class IntraCellReference:
    distance_m: float
    network_time_s: float
    time_s: float
    energy_kj: float
    energy_body_kj: float | None = None
    energy_fixed_kj: float | None = None


def _reference_intra_cell(
    mode: Mode,
    medians: IntraCellEdgeMedians,
    node: int,
    terminal: TerminalValues,
    energy_config: Any,
    mean_distance_m: float,
) -> IntraCellReference:
    distance_m = mean_distance_m * medians.detour_ratio
    network_time_s = distance_m / medians.speed_m_s
    time_s = (
        network_time_s
        + terminal.source_time_s[node]
        + terminal.destination_time_s[node]
    )
    source_energy = terminal.source_energy_kj[node]
    destination_energy = terminal.destination_energy_kj[node]
    if mode == "car":
        free_flow_time_s = distance_m / medians.free_flow_speed_m_s
        rho = network_time_s / free_flow_time_s
        free, congested, rho_max = _driving_energy_params(energy_config)
        fraction = np.clip((rho - 1.0) / (rho_max - 1.0), 0.0, 1.0)
        energy_kj = (free + (congested - free) * fraction) * network_time_s / 60.0
        return IntraCellReference(
            distance_m,
            network_time_s,
            time_s,
            energy_kj + source_energy + destination_energy,
        )
    energy_body_kj = distance_m * medians.body_energy_kj_per_m
    energy_fixed_kj = (
        distance_m * medians.fixed_energy_kj_per_m + source_energy + destination_energy
    )
    return IntraCellReference(
        distance_m,
        network_time_s,
        time_s,
        energy_body_kj + energy_fixed_kj,
        energy_body_kj,
        energy_fixed_kj,
    )


def _read_rows(
    connection: duckdb.DuckDBPyConnection,
    path: Path,
    columns: tuple[str, ...],
    origin_cells: np.ndarray,
) -> list[dict[str, Any]]:
    if not path.is_file():
        raise FileNotFoundError(f"validation output is missing: {path}")
    selected = ", ".join(f'"{column}"' for column in columns)
    placeholders = ", ".join("?" for _ in origin_cells)
    return (
        connection.execute(
            f"""
        SELECT {selected}
        FROM read_parquet(?)
        WHERE origin_cell IN ({placeholders})
        """,
            [str(path), *[int(cell) for cell in origin_cells]],
        )
        .to_arrow_table()
        .to_pylist()
    )


def _compare_origin(
    origin_cell: int,
    result: SearchResult,
    node_to_cell: np.ndarray,
    product_inputs: ProductInputs,
    counted_types: tuple[str, ...],
    widths: tuple[float, float, float],
    resolution_m: int,
    energy_unit_kj: float,
    od_rows: list[dict[str, Any]],
    curve_rows: list[dict[str, Any]],
    nearest_rows: list[dict[str, Any]],
    *,
    terminal: TerminalValues | None = None,
    cutoff_s: float = float("inf"),
    source_offset_s: float = 0.0,
    driving_energy_params: tuple[float, float, float] | None = None,
    origin_node: int | None = None,
    intra_cell: IntraCellReference | None = None,
) -> dict[str, int]:
    if any(
        int(row["origin_cell"]) != origin_cell
        for row in (
            *od_rows,
            *curve_rows,
            *nearest_rows,
        )
    ):
        raise AssertionError(
            f"partition returned rows for the wrong origin {origin_cell}"
        )

    if terminal is None:
        zeros = np.zeros(len(node_to_cell), dtype=np.float64)
        terminal = TerminalValues(zeros, zeros, zeros, zeros)
    nodes = result.settled
    workspace = result.workspace
    distance_index = workspace.secondary_names.index("distance_m")
    energy_index = workspace.secondary_names.index("energy_kj")
    network_times = workspace.times[nodes] * result.scale - source_offset_s
    time_values = (
        workspace.times[nodes] * result.scale + terminal.destination_time_s[nodes]
    )
    distance_values = workspace.secondary[nodes, distance_index]
    energy_values = (
        workspace.secondary[nodes, energy_index] + terminal.destination_energy_kj[nodes]
    )
    if driving_energy_params is not None:
        free_flow_time_index = workspace.secondary_names.index("time_ff_s")
        free_flow_times = workspace.secondary[nodes, free_flow_time_index]
        ratios = np.divide(
            network_times,
            free_flow_times,
            out=np.where(network_times > 0, np.inf, 1.0),
            where=free_flow_times > 0,
        )
        congestion = np.clip(
            (ratios - 1.0) / (driving_energy_params[2] - 1.0), 0.0, 1.0
        )
        energy_values += (
            (
                driving_energy_params[0]
                + (driving_energy_params[1] - driving_energy_params[0]) * congestion
            )
            * network_times
            / 60.0
        )
    if intra_cell is not None:
        if origin_node is None:
            raise ValueError("intra-cell reference requires an origin node")
        origin_positions = np.flatnonzero(nodes == origin_node)
        if len(origin_positions) == 1:
            index = int(origin_positions[0])
            network_times[index] = intra_cell.network_time_s
            time_values[index] = intra_cell.time_s
            distance_values[index] = intra_cell.distance_m
            energy_values[index] = intra_cell.energy_kj
        elif intra_cell.time_s <= cutoff_s:
            raise AssertionError(f"intra-cell origin {origin_node} was not settled")
    eligible = time_values <= cutoff_s
    node_positions = {int(node): index for index, node in enumerate(nodes)}

    expected_od = {
        int(node_to_cell[node]): index
        for index, node in enumerate(nodes)
        if eligible[index] and product_inputs.od_flags[node]
    }
    if intra_cell is not None and intra_cell.time_s <= cutoff_s:
        assert origin_node is not None
        expected_od[int(node_to_cell[origin_node])] = node_positions[origin_node]
    actual_od = {int(row["destination_cell"]): row for row in od_rows}
    if len(actual_od) != len(od_rows) or set(actual_od) != set(expected_od):
        raise AssertionError(f"O-D destination mismatch for origin {origin_cell}")
    for cell, index in expected_od.items():
        node = int(nodes[index])
        row = actual_od[cell]
        if int(row["level"]) != resolution_m:
            raise AssertionError(f"O-D level mismatch for origin {origin_cell}")
        expected_costs = (
            time_values[index],
            network_times[index],
            distance_values[index],
            energy_values[index],
        )
        stored_costs = (
            float(row["time_10s"]) * 10,
            float(row["network_time_10s"]) * 10,
            float(row["distance_10m"]) * 10,
            float(row["energy_100j"]) * energy_unit_kj,
        )
        for name, actual, expected, unit in zip(
            ("time", "network time", "distance", "energy"),
            stored_costs,
            expected_costs,
            (10.0, 10.0, 10.0, energy_unit_kj),
            strict=True,
        ):
            if abs(actual - expected) > unit:
                raise AssertionError(
                    f"{name} O-D cost mismatch for origin {origin_cell}, cell {cell}"
                )
        if "energy_body_100j" in row:
            body_index = workspace.secondary_names.index("energy_body_kj")
            fixed_index = workspace.secondary_names.index("energy_fixed_kj")
            for field, column in (
                ("energy_body_kj", "energy_body_100j"),
                ("energy_fixed_kj", "energy_fixed_100j"),
            ):
                secondary_index = (
                    body_index if field == "energy_body_kj" else fixed_index
                )
                expected = workspace.secondary[node, secondary_index]
                if node == origin_node and intra_cell is not None:
                    value = (
                        intra_cell.energy_body_kj
                        if field == "energy_body_kj"
                        else intra_cell.energy_fixed_kj
                    )
                    if value is None:
                        raise AssertionError(
                            f"intra-cell {field} missing for origin {origin_cell}"
                        )
                    expected = value
                elif field == "energy_fixed_kj":
                    expected += terminal.destination_energy_kj[node]
                actual = float(row[column]) * energy_unit_kj
                if abs(actual - expected) > energy_unit_kj:
                    raise AssertionError(
                        f"{field} mismatch for origin {origin_cell}, cell {cell}"
                    )

    expected_curves: dict[tuple[str, str, int], np.float32] = {}
    metric_values = (
        time_values,
        distance_values,
        energy_values,
    )
    for metric, values, width in zip(
        ("time", "distance", "energy"), metric_values, widths, strict=True
    ):
        bins = np.floor(values[eligible] / width).astype(np.int64)
        eligible_nodes = nodes[eligible]
        for type_index, type_name in enumerate(counted_types):
            counts = product_inputs.counts[eligible_nodes, type_index]
            nonzero = counts != 0
            if not np.any(nonzero):
                continue
            sums = np.bincount(
                bins[nonzero],
                weights=counts[nonzero],
                minlength=int(bins[nonzero].max()) + 1,
            )
            for bin_index in np.flatnonzero(sums):
                expected_curves[(metric, type_name, int(bin_index))] = np.float32(
                    sums[bin_index]
                )
    actual_curves: dict[tuple[str, str, int], np.float32] = {}
    for row in curve_rows:
        key = (str(row["metric"]), str(row["type"]), int(row["bin"]))
        if key in actual_curves:
            raise AssertionError(f"duplicate curve bin for origin {origin_cell}: {key}")
        actual_curves[key] = np.float32(row["count"])
    if actual_curves != expected_curves:
        raise AssertionError(f"curve mismatch for origin {origin_cell}")

    expected_nearest: list[tuple[str, int, int, int, int]] = []
    for kind, name in enumerate(product_inputs.nearest_types):
        total = 0
        limit = int(product_inputs.required[kind]) + 2
        candidates = np.flatnonzero(
            eligible & product_inputs.nearest_flags[nodes, kind]
        )
        order = np.argsort(time_values[candidates], kind="stable")
        for index in candidates[order]:
            node = int(nodes[index])
            if total >= limit:
                break
            count = int(product_inputs.nearest_sizes[node, kind])
            expected_nearest.append(
                (name, total + 1, int(node_to_cell[node]), count, node)
            )
            total += count
    actual_nearest = sorted(
        nearest_rows, key=lambda row: (str(row["type"]), int(row["rank"]))
    )
    expected_nearest.sort(key=lambda row: (row[0], row[1]))
    if len(actual_nearest) != len(expected_nearest):
        raise AssertionError(f"nearest record count mismatch for origin {origin_cell}")
    for row, expected in zip(actual_nearest, expected_nearest, strict=True):
        name, rank, cell, count, node = expected
        if (
            str(row["type"]) != name
            or int(row["rank"]) != rank
            or int(row["destination_cell"]) != cell
            or int(row["count"]) != count
        ):
            raise AssertionError(f"nearest ranking mismatch for origin {origin_cell}")
        index = node_positions[node]
        expected_costs = (
            time_values[index],
            distance_values[index],
            energy_values[index],
        )
        stored_costs = (
            float(row["time_10s"]) * 10,
            float(row["distance_10m"]) * 10,
            float(row["energy_100j"]) * energy_unit_kj,
        )
        if any(
            abs(actual - expected_value) > unit
            for actual, expected_value, unit in zip(
                stored_costs,
                expected_costs,
                (10.0, 10.0, energy_unit_kj),
                strict=True,
            )
        ):
            raise AssertionError(f"nearest cost mismatch for origin {origin_cell}")

    return {
        "od_rows": len(od_rows),
        "curve_rows": len(curve_rows),
        "nearest_rows": len(nearest_rows),
    }


def _energy_unit(path: Path) -> float:
    metadata = pq.read_schema(path).metadata or {}
    if b"energy_unit_kj" not in metadata:
        raise ValueError(f"O-D output has no energy unit metadata: {path}")
    unit = float(metadata[b"energy_unit_kj"])
    if not np.isfinite(unit) or unit <= 0:
        raise ValueError(f"O-D output has invalid energy unit metadata: {path}")
    return unit


def _partition_rows(
    connection: duckdb.DuckDBPyConnection,
    output_root: Path,
    sample_cells: np.ndarray,
    tile_size_m: int,
    resolution_m: int,
    mode: Mode,
) -> tuple[
    dict[int, list[dict[str, Any]]],
    dict[int, list[dict[str, Any]]],
    dict[int, list[dict[str, Any]]],
    float,
]:
    od_columns = (
        "origin_cell",
        "destination_cell",
        "level",
        "time_10s",
        "network_time_10s",
        "distance_10m",
        "energy_100j",
    )
    if mode == "bike":
        od_columns += ("energy_body_100j", "energy_fixed_100j")
    names = {
        "od": od_columns,
        "curves": ("origin_cell", "metric", "type", "bin", "count"),
        "nearest": (
            "origin_cell",
            "type",
            "rank",
            "destination_cell",
            "time_10s",
            "distance_10m",
            "energy_100j",
            "count",
        ),
    }
    grouped: dict[str, dict[int, list[dict[str, Any]]]] = {
        name: defaultdict(list) for name in names
    }
    unit: float | None = None
    tiles = _tile_names(sample_cells, tile_size_m, resolution_m)
    for tile in np.unique(tiles):
        cells = sample_cells[tiles == tile]
        directory = output_root / f"tile={tile}"
        files = {name: directory / f"{name}.parquet" for name in names}
        tile_unit = _energy_unit(files["od"])
        if unit is not None and tile_unit != unit:
            raise ValueError("O-D energy unit differs between tile partitions")
        unit = tile_unit
        for name, path in files.items():
            rows = _read_rows(connection, path, names[name], cells)
            for row in rows:
                grouped[name][int(row["origin_cell"])].append(row)
    if unit is None:
        raise ValueError("validation sample has no origin tiles")
    return (
        grouped["od"],
        grouped["curves"],
        grouped["nearest"],
        unit,
    )


def _validation_modes(
    root: Path, od_config: OdConfig, state: int, area: str
) -> tuple[Mode, ...]:
    """Validate car and bike always, and walk once its outputs exist."""
    walk_output = (
        root
        / od_config.results_directory
        / f"state={state}"
        / f"area={area}"
        / f"scenario={od_config.od_scenario}"
        / "mode=walk"
    )
    return ("car", "bike", "walk") if walk_output.is_dir() else ("car", "bike")


def _walk_sample_detours(
    root: Path,
    od_config: OdConfig,
    energy_config: Any,
    state: int,
    area: str,
    scenario: str,
    inputs: Any,
    workspace: SearchWorkspace,
    sample_cells: np.ndarray,
    sample_nodes: np.ndarray,
) -> dict[int, float]:
    """Recompute the sampled origins' median detours and check the stored ones."""
    detour_path = _walk_detour_path(root, od_config, state, area, scenario)
    stored = pq.read_table(detour_path).to_pydict()
    stored_detour = dict(
        zip(stored["origin_cell"], stored["detour_ratio"], strict=True)
    )
    stored_fallback = dict(zip(stored["origin_cell"], stored["fallback"], strict=True))
    points = inputs.points
    point_cells = _column(points, "cell_id", np.int64)
    point_nodes, found = _find_graph_nodes(
        _cell_node_index(inputs.node_to_cell), point_cells
    )
    if not np.all(found):
        raise AssertionError("200 m points are absent from the walk graph")
    ratios, counts = neighbour_detours(
        inputs.graph,
        workspace,
        od_config.cutoff_s_by_mode["walk"],
        sample_cells,
        sample_nodes,
        point_cells,
        point_nodes,
        _column(points, "x", np.float64),
        _column(points, "y", np.float64),
    )
    detours: dict[int, float] = {}
    for cell, ratio, count in zip(sample_cells, ratios, counts, strict=True):
        cell = int(cell)
        if (count == 0) != bool(stored_fallback[cell]):
            raise AssertionError(f"walk detour fallback mismatch for origin {cell}")
        # Fallback origins carry the stored pilot median.
        value = stored_detour[cell] if count == 0 else float(ratio)
        if abs(value - stored_detour[cell]) > 1e-9:
            raise AssertionError(f"walk detour mismatch for origin {cell}")
        detours[cell] = value
    return detours


def validate_od(
    state: int,
    area: str,
    *,
    root: Path = Path("."),
) -> dict[str, object]:
    """Compare stored products with plain exact searches on a seeded sample."""
    root = root.resolve()
    od_config: OdConfig = load_od_config(root / "config" / "od.yaml")
    search_config = load_search_config(root / "config" / "search.yaml")
    pilot = load_pilot_config(root / "config" / "pilot.yaml")
    destination_config = load_destinations_config(root / "config" / "destinations.yaml")
    service_config = load_services_config(root / "config" / "services.yaml")
    energy_config = load_energy_config(root / "config" / "energy.yaml")
    if state not in od_config.od_states or state not in pilot.years:
        raise ValueError(f"unsupported O-D state: {state}")
    if destination_config.scenario != od_config.od_scenario:
        raise ValueError("O-D scenario differs from the configured pilot scenario")
    if tuple(destination_config.service_groups) != tuple(service_config.groups):
        raise ValueError("service and destination bit orders disagree")
    if tuple(destination_config.nature_classes) != (
        "forest",
        "park",
        "sea_beach",
        "river",
    ):
        raise ValueError("nature destination order does not match section 7.4")

    results: list[dict[str, object]] = []
    for mode in _validation_modes(root, od_config, state, area):
        resolution_m = (
            od_config.walk_resolution_m if mode == "walk" else od_config.od_resolution_m
        )
        paths = resolve_run_paths(root, state, area, mode, resolution_m)
        network = load_network_config(root / "config" / "network.yaml")
        with duckdb.connect() as connection:
            inputs = _load_search_inputs(
                connection,
                paths,
                state,
                mode,
                od_config,
                destination_config,
                service_config,
                od_config.od_scenario,
                resolution_m,
            )
            if len(inputs.origin_cells) < od_config.od_validation_sample_size:
                raise ValueError(
                    f"{mode} has fewer resident origins than the validation sample"
                )
            rng = np.random.default_rng(od_config.od_validation_seed)
            sample_positions = np.sort(
                rng.choice(
                    len(inputs.origin_cells),
                    size=od_config.od_validation_sample_size,
                    replace=False,
                )
            )
            sample_cells = inputs.origin_cells[sample_positions]
            sample_nodes = inputs.origin_nodes[sample_positions]
            periods = (
                tuple(od_config.od_car_periods) if mode == "car" else ("free_flow",)
            )
            terminal = _terminal_values(
                mode, inputs.product_inputs.density_class_ids, energy_config
            )
            driving_energy_params = (
                _driving_energy_params(energy_config) if mode == "car" else None
            )
            output_base = (
                root
                / od_config.results_directory
                / f"state={state}"
                / f"area={area}"
                / f"scenario={destination_config.scenario}"
                / f"mode={mode}"
            )
            for period in periods:
                graph: CSRGraph = (
                    inputs.graph
                    if mode in ("bike", "walk")
                    else _period_graph(inputs.graph, period)
                )
                edge_path = paths.bike_edges if mode == "bike" else paths.car_grid_edges
                secondary_names = (
                    ("distance_m", "energy_kj", "energy_body_kj", "energy_fixed_kj")
                    if mode == "bike"
                    else ("distance_m", "energy_kj")
                    if mode == "walk"
                    else ("distance_m", "energy_kj", "time_ff_s")
                )
                workspace = SearchWorkspace(graph, secondary_names)
                if mode == "walk":
                    walk_detours = _walk_sample_detours(
                        root,
                        od_config,
                        energy_config,
                        state,
                        area,
                        destination_config.scenario,
                        inputs,
                        workspace,
                        sample_cells,
                        sample_nodes,
                    )
                    intra_medians = {}
                else:
                    intra_medians = _load_intra_edge_medians(
                        connection,
                        edge_path,
                        mode,
                        period,
                        inputs.origin_cells,
                        energy_config,
                    )
                od_rows, curve_rows, nearest_rows, energy_unit = _partition_rows(
                    connection,
                    output_base / f"period={period}",
                    sample_cells,
                    network.tile_size_m,
                    resolution_m,
                    mode,
                )
                totals = {"od_rows": 0, "curve_rows": 0, "nearest_rows": 0}
                for origin_cell, source in zip(sample_cells, sample_nodes, strict=True):
                    source_offset_s = float(terminal.source_time_s[source])
                    if mode == "walk":
                        distance_m, time_s, energy_kj = walk_self_trip(
                            od_config.walk_intra_cell_mean_distance_m,
                            walk_detours[int(origin_cell)],
                            energy_config,
                        )
                        intra_cell = IntraCellReference(
                            distance_m, time_s, time_s, energy_kj
                        )
                    else:
                        intra_cell = _reference_intra_cell(
                            mode,
                            intra_medians[int(origin_cell)],
                            int(source),
                            terminal,
                            energy_config,
                            od_config.intra_cell_mean_distance_m,
                        )
                    result = search(
                        graph,
                        workspace,
                        np.asarray([source], dtype=np.int32),
                        np.asarray([source_offset_s], dtype=np.float64),
                        od_config.cutoff_s_by_mode[mode],
                        queue="heap",
                        source_secondary=_source_secondary(
                            mode,
                            secondary_names,
                            terminal.source_energy_kj[source],
                        ),
                    )
                    checked = _compare_origin(
                        int(origin_cell),
                        result,
                        inputs.node_to_cell,
                        inputs.product_inputs,
                        tuple(od_config.od_counted_types),
                        (
                            search_config.time_bin_s,
                            search_config.distance_bin_m,
                            search_config.energy_bin_kj,
                        ),
                        resolution_m,
                        energy_unit,
                        od_rows.get(int(origin_cell), []),
                        curve_rows.get(int(origin_cell), []),
                        nearest_rows.get(int(origin_cell), []),
                        terminal=terminal,
                        cutoff_s=od_config.cutoff_s_by_mode[mode],
                        source_offset_s=source_offset_s,
                        driving_energy_params=driving_energy_params,
                        origin_node=int(source),
                        intra_cell=intra_cell,
                    )
                    for product, count in checked.items():
                        totals[product] += count
                results.append(
                    {
                        "mode": mode,
                        "period": period,
                        "origins": len(sample_cells),
                        **totals,
                        "status": "passed",
                    }
                )

    summary = {
        "state": state,
        "area": area,
        "seed": od_config.od_validation_seed,
        "sample_size": od_config.od_validation_sample_size,
        "results": results,
    }
    day = date.today().isoformat()
    log_directory = root / od_config.log_directory
    json_path = log_directory / f"{day}_od_{state}_{area}_validation.json"
    summary_path = log_directory / f"{day}_od_{state}_{area}_validation_summary.md"
    log_directory.mkdir(parents=True, exist_ok=True)
    json_path.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    lines = [
        f"# O-D validation: {state} / {area}",
        "",
        f"- Seed: {od_config.od_validation_seed}",
        f"- Origins per mode and period: {od_config.od_validation_sample_size}",
        "- Modes validated: "
        + ", ".join(dict.fromkeys(str(r["mode"]) for r in results)),
        "",
        "| Mode | Period | Origins | O-D rows | Curve rows | Nearest rows | Status |",
        "|---|---|---:|---:|---:|---:|---|",
    ]
    lines.extend(
        f"| {item['mode']} | {item['period']} | {item['origins']} | "
        f"{item['od_rows']} | {item['curve_rows']} | {item['nearest_rows']} | "
        f"{item['status']} |"
        for item in results
    )
    summary_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {
        **summary,
        "json": json_path,
        "summary": summary_path,
    }
