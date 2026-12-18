"""Time-weighted national combined-car graph construction (section 8.5)."""

from __future__ import annotations

import numpy as np
import pyarrow as pa

from mobgrid.graph.csr import CSRGraph, csr_from_indexed_edges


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
