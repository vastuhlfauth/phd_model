from pathlib import Path

import numpy as np
import pyarrow as pa
import pytest
from mobgrid.energy.rates import load_energy_config
from mobgrid.graph.csr import csr_from_indexed_edges
from mobgrid.graph.dijkstra import SearchWorkspace, search
from mobgrid.od.compute import _product_rows, build_product_inputs
from mobgrid.od.products import SearchProducts
from mobgrid.od.walk import (
    ALIAS_NODE_BASE,
    adjacent_cells,
    alias_foot_graph,
    neighbour_detours,
    resolve_detours,
    walk_self_trip,
)

C0 = 5000 * 100_000 + 100
CELLS = np.array([C0, C0 + 1, C0 + 2, C0 + 5])
NODE_IDS = np.array([10, 11, 12, 10])
X = np.array([0.0, 200.0, 400.0, 1000.0])
Y = np.zeros(4)


def _foot_graph():
    sources = np.array([0, 1, 1, 2])
    targets = np.array([1, 0, 2, 1])
    time_s = np.array([70, 70, 90, 90], dtype=np.float32)
    distance_m = np.array([220, 220, 200, 200], dtype=np.float32)
    return csr_from_indexed_edges(
        "foot",
        np.array([10, 11, 12]),
        sources,
        targets,
        {
            "time_s": time_s,
            "distance_m": distance_m,
            "energy_kj": distance_m / 10,
        },
        reference_mass_kg=74.0,
        bike_mass_kg=15.0,
    )


def test_cells_sharing_a_foot_node_get_zero_cost_alias_nodes():
    foot = alias_foot_graph(_foot_graph(), CELLS, NODE_IDS)

    assert foot.shared_node_cells == 1
    assert foot.node_to_cell.tolist() == [C0, C0 + 1, C0 + 2, C0 + 5]
    assert foot.graph.node_ids[3] == ALIAS_NODE_BASE + C0 + 5
    workspace = SearchWorkspace(foot.graph, ("distance_m", "energy_kj"))
    result = search(
        foot.graph, workspace, np.array([1], dtype=np.int32), np.zeros(1), 600.0
    )
    assert result.time_s.tolist() == [70.0, 0.0, 90.0, 70.0]
    assert workspace.secondary[3].tolist() == [220.0, 22.0]


def test_adjacent_cells_are_the_eight_neighbours():
    neighbours = adjacent_cells(np.array([C0]))[0]

    assert len(set(neighbours.tolist()) | {C0}) == 9
    assert {C0 - 1, C0 + 1, C0 + 100_000, C0 - 100_000 + 1} <= set(
        neighbours.tolist()
    )


def test_median_detour_uses_reached_adjacent_cells_and_falls_back():
    foot = alias_foot_graph(_foot_graph(), CELLS, NODE_IDS)
    workspace = SearchWorkspace(foot.graph, ("distance_m", "energy_kj"))
    origins = np.array([C0 + 1, C0 + 5])

    ratios, counts = neighbour_detours(
        foot.graph,
        workspace,
        600.0,
        origins,
        foot.cell_nodes[[1, 3]],
        CELLS,
        foot.cell_nodes,
        X,
        Y,
    )
    detours, fallback, pilot_median = resolve_detours(ratios, counts)

    # 220/200 to the west and 200/200 to the east; C0 + 5 has no neighbour.
    assert ratios[0] == pytest.approx(1.05)
    assert counts.tolist() == [2, 0]
    assert fallback.tolist() == [False, True]
    assert pilot_median == pytest.approx(1.05)
    assert detours.tolist() == pytest.approx([1.05, 1.05])


def test_self_pair_is_flat_walk_over_mean_distance_times_detour():
    energy = load_energy_config(Path("config/energy.yaml"))

    distance_m, time_s, energy_kj = walk_self_trip(104.3, 1.2, energy)

    assert distance_m == pytest.approx(104.3 * 1.2)
    assert time_s == pytest.approx(distance_m / (energy.walking.v0_kmh / 3.6))
    assert energy_kj > 0
    assert walk_self_trip(104.3, 2.4, energy)[2] == pytest.approx(2 * energy_kj)
    with pytest.raises(ValueError, match="detour"):
        walk_self_trip(104.3, 0.0, energy)


def test_walk_products_record_every_cell_and_count_unflagged_cells():
    foot = alias_foot_graph(_foot_graph(), CELLS, NODE_IDS)
    node_to_cell = foot.node_to_cell
    recordable = node_to_cell >= 0
    destinations = pa.table({"cell_id": CELLS, "flags": [1 | 2, 0, 2, 0]})
    jobs = pa.table({"cell_id": CELLS, "jobs": [1.0, 5.0, 3.0, 2.0]})
    origins = pa.table({"cell_id": CELLS, "ind": [1.0, 2.0, 3.0, 4.0]})
    services = pa.table(
        {"cell_id": [CELLS[0], CELLS[2]], "group": ["A", "A"], "count": [1, 2]}
    )
    nature = pa.table(
        {"cell_id": pa.array([], pa.int64()), "class": pa.array([], pa.string()),
         "access_points": pa.array([], pa.int64())}
    )
    inputs = build_product_inputs(
        node_to_cell,
        recordable,
        destinations,
        jobs,
        origins,
        services,
        nature,
        counted_types=("jobs", "population"),
        service_groups=("A",),
        nature_classes=(),
        service_k=(2,),
    )
    assert inputs.od_flags.tolist() == [True, False, False, False]
    products = SearchProducts(
        recordable,
        inputs.counts,
        inputs.nearest_flags,
        inputs.required,
        nearest_extra=0,
        nearest_sizes=inputs.nearest_sizes,
        bin_widths=(60.0, 250.0, 10.0),
        bin_counts=(11, 4, 4),
    )
    workspace = SearchWorkspace(foot.graph, ("distance_m", "energy_kj"))
    products.set_intra_cell(1, 80.0, 80.0, 120.0, 12.0)
    result = search(
        foot.graph,
        workspace,
        np.array([1], dtype=np.int32),
        np.zeros(1),
        600.0,
        products=products,
    )

    od, curves, nearest = _product_rows(
        C0 + 1, products, result, node_to_cell, ("jobs", "population"), ("A",),
        "walk", 200,
    )

    by_cell = {row["destination_cell"]: row for row in od}
    assert set(by_cell) == set(CELLS.tolist())
    assert by_cell[C0 + 1]["distance_m"] == 120.0
    assert by_cell[C0 + 1]["time_s"] == by_cell[C0 + 1]["network_time_s"] == 80.0
    assert by_cell[C0 + 5]["time_s"] == by_cell[C0]["time_s"] == 70.0
    time_jobs = {
        row["bin"]: row["count"]
        for row in curves
        if row["metric"] == "time" and row["type"] == "jobs"
    }
    # Unflagged cells count: the self cell (80 s override), cells at 70 and 90 s.
    assert time_jobs == {1: 11.0}
    ranked = [(row["destination_cell"], row["rank"], row["count"]) for row in nearest]
    assert ranked == [
        (C0, 1, 1),
        (C0 + 2, 2, 2),
    ]
