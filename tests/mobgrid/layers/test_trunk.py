import duckdb
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
from mobgrid.layers.trunk import (
    _REQUIRED_PERIODS,
    TrunkInputs,
    _format_partition_row,
    _make_links,
    _prepare_car_edges,
    _weak_component_stats,
)

_CAPACITIES = {
    "motorway": {"rural": 2000, "urban": 1800},
    "motorway_link": {"rural": 1500, "urban": 1200},
    "motorroad_trunk": {"rural": 1900, "urban": 1700},
    "motorroad_primary": {"rural": 1900, "urban": 1700},
    "trunk_link": {"rural": 1400, "urban": 1200},
}
_PERIODS = tuple(sorted(_REQUIRED_PERIODS))


def _write_inputs(tmp_path, rows):
    base = tmp_path
    split = base / "_split"
    split.mkdir()
    edge_keys = []
    for index, row in enumerate(rows):
        row.setdefault("edge_key", f"{row['way_id']}:0:car:f")
        row.setdefault("mode", "car")
        row.setdefault("motorroad", False)
        row.setdefault("lanes", None)
        row.setdefault("lanes_bus", None)
        row.setdefault("lanes_psv", None)
        row.setdefault("is_urban", False)
        row.setdefault("length_m", 100.0 + index)
        row.setdefault("time_ff_s", 10.0 + index)
        row.setdefault("cell_1km_id", 0)
        edge_keys.append(row["edge_key"])

    edges = pa.Table.from_pylist(
        [
            {
                key: row[key]
                for key in (
                    "edge_key",
                    "way_id",
                    "from_node_id",
                    "to_node_id",
                    "highway",
                    "motorroad",
                    "lanes",
                    "lanes_bus",
                    "lanes_psv",
                    "cell_1km_id",
                    "mode",
                )
            }
            for row in rows
        ]
    )
    costs = pa.table(
        {
            "edge_key": edge_keys,
            "length_m": [row["length_m"] for row in rows],
            "car_time_s": [row["time_ff_s"] for row in rows],
        }
    )
    pq.write_table(edges, split / "edges.parquet")
    pq.write_table(costs, split / "edge_costs.parquet")

    car_costs = pa.table(
        {
            "edge_key": edge_keys,
            "time_s": [row["time_ff_s"] for row in rows],
            "is_urban": [row["is_urban"] for row in rows],
        }
    )
    pq.write_table(car_costs, base / "car_costs.parquet")
    period_costs = {}
    for name in _PERIODS:
        path = base / f"{name}.parquet"
        factor = {
            period: 1.1 + i / 100
            for i, period in enumerate(_PERIODS)
        }[name]
        pq.write_table(
            pa.table(
                {
                    "edge_key": edge_keys,
                    "time_s": [row["time_ff_s"] * factor for row in rows],
                }
            ),
            path,
        )
        period_costs[name] = path

    node_ids = sorted(
        {
            node_id
            for row in rows
            for node_id in (row["from_node_id"], row["to_node_id"])
        }
    )
    tag_values = []
    for node_id in node_ids:
        tags = {}
        for row in rows:
            if row["from_node_id"] == node_id or row["to_node_id"] == node_id:
                tags.update(row.get("node_tags", {}).get(node_id, {}))
        tag_values.append(list(tags.items()))
    tags_type = pa.map_(pa.string(), pa.string())
    nodes = pa.table(
        {
            "node_id": pa.array(node_ids, type=pa.int64()),
            "x": pa.array([500.0 + i for i in range(len(node_ids))]),
            "y": pa.array([600.0 + i for i in range(len(node_ids))]),
            "tags": pa.array(tag_values, type=tags_type),
        }
    )
    pq.write_table(nodes, base / "nodes.parquet")
    pq.write_table(
        pa.table(
            {
                "node_id": pa.array([], type=pa.int64()),
                "x": pa.array([], type=pa.float64()),
                "y": pa.array([], type=pa.float64()),
                "tags": pa.array([], type=tags_type),
            }
        ),
        split / "nodes_car.parquet",
    )
    return TrunkInputs(
        base=base,
        split_edges=split / "edges.parquet",
        split_costs=split / "edge_costs.parquet",
        split_nodes=split / "nodes_car.parquet",
        nodes=base / "nodes.parquet",
        car_costs=base / "car_costs.parquet",
        period_costs=period_costs,
        links=base / "trunk_links.parquet",
        trunk_nodes=base / "trunk_nodes.parquet",
        checkpoint=base / ".trunk.checkpoint.json",
    )


def _build(inputs, resolution_m=1000):
    with duckdb.connect() as connection:
        stats, edges, nodes = _prepare_car_edges(
            connection,
            inputs,
            period_names=_PERIODS,
            capacities=_CAPACITIES,
            resolution_m=resolution_m,
        )
    links, kept_nodes = _make_links(
        edges,
        nodes,
        period_names=_PERIODS,
        energy_kj_per_s=0.1,
    )
    return stats, edges, nodes, links, kept_nodes


def _edge(
    way_id,
    source,
    target,
    highway,
    *,
    motorroad=False,
    lanes=None,
    is_urban=False,
    length=100.0,
    time=10.0,
):
    return {
        "way_id": way_id,
        "from_node_id": source,
        "to_node_id": target,
        "highway": highway,
        "motorroad": motorroad,
        "lanes": lanes,
        "is_urban": is_urban,
        "length_m": length,
        "time_ff_s": time,
    }


def test_car_local_and_trunk_partition_every_car_edge_and_kilometre(tmp_path):
    rows = [
        _edge(1, 1, 2, "motorway", lanes="2"),
        _edge(2, 3, 4, "motorway_link", lanes="1"),
        _edge(3, 5, 6, "trunk_link", lanes="1"),
        _edge(4, 7, 8, "trunk", motorroad=True, lanes="2"),
        _edge(5, 9, 10, "primary", motorroad=True, lanes="2"),
        _edge(6, 11, 12, "trunk", lanes="2"),
        _edge(7, 13, 14, "primary", lanes="2"),
        _edge(8, 15, 16, "residential", lanes="2"),
    ]
    inputs = _write_inputs(tmp_path, rows)

    stats, edges, _, links, _ = _build(inputs)

    car_count, car_length, local_count, local_length, trunk_count, trunk_length = stats
    assert car_count == 8
    assert local_count == 3
    assert trunk_count == 5
    assert set(edges.column("way_id").to_pylist()) == {1, 2, 3, 4, 5}
    assert local_count + trunk_count == car_count
    np.testing.assert_allclose(local_length + trunk_length, car_length)
    np.testing.assert_allclose(
        sum(links.column("distance_m").to_pylist()),
        sum(row["length_m"] for row in rows if row["highway"] in {
            "motorway", "motorway_link", "trunk_link"
        } or row["motorroad"]),
    )


def test_report_partition_columns_match_layers():
    motorway = ("Gironde", "motorway", 2, 300.0, 0, 0.0, 2, 300.0)
    residential = ("Gironde", "residential", 1, 100.0, 1, 100.0, 0, 0.0)
    assert _format_partition_row(motorway) == (
        "| Gironde | motorway | 2 | 0.300 | 0 | 0.000 | 2 | 0.300 | PASS |"
    )
    assert _format_partition_row(residential) == (
        "| Gironde | residential | 1 | 0.100 | 1 | 0.100 | 0 | 0.000 | PASS |"
    )


def test_two_carriageways_contract_ramps_and_sum_all_costs(tmp_path):
    rows = [
        _edge(1, 1, 2, "motorway", lanes="2", is_urban=True, length=100, time=10),
        _edge(2, 2, 3, "motorway", lanes="3", length=120, time=12),
        _edge(3, 10, 11, "motorway", lanes="2", length=200, time=20),
        _edge(4, 11, 12, "motorway", lanes="3", length=220, time=22),
        _edge(5, 100, 1, "residential", length=30, time=4),
        _edge(6, 3, 101, "residential", length=40, time=5),
        _edge(7, 200, 10, "residential", length=50, time=6),
        _edge(8, 12, 201, "residential", length=60, time=7),
        _edge(9, 30, 32, "motorway", lanes="2"),
        _edge(10, 32, 30, "motorway", lanes="2"),
        _edge(11, 300, 30, "residential", length=70, time=8),
        _edge(12, 30, 301, "residential", length=80, time=9),
    ]
    inputs = _write_inputs(tmp_path, rows)

    stats, _, _, links, nodes = _build(inputs)

    assert stats[0] == 12
    assert stats[2] == 6
    assert stats[4] == 6
    ramp_kinds = {
        int(node): kind
        for node, kind, is_boundary in zip(
            nodes.column("node_id").to_pylist(),
            nodes.column("kind").to_pylist(),
            nodes.column("is_boundary").to_pylist(),
        )
        if is_boundary
    }
    assert ramp_kinds == {
        1: "entry",
        3: "exit",
        10: "entry",
        12: "exit",
        30: "both",
    }
    assert 1 in nodes.column("node_id").to_pylist()
    assert not {2, 11, 32} & set(nodes.column("node_id").to_pylist())

    trunk_rows = [row for row in rows if row["highway"] == "motorway"]
    for name, value in (
        ("distance_m", sum(row["length_m"] for row in trunk_rows)),
        ("time_ff_s", sum(row["time_ff_s"] for row in trunk_rows)),
        ("energy_kj", sum(row["time_ff_s"] * 0.1 for row in trunk_rows)),
    ):
        np.testing.assert_allclose(
            sum(links.column(name).to_pylist()), value, rtol=1e-6
        )
    for index, period in enumerate(_PERIODS):
        np.testing.assert_allclose(
            sum(links.column(f"time_{period}_s").to_pylist()),
            sum(row["time_ff_s"] * (1.1 + index / 100) for row in trunk_rows),
            rtol=1e-6,
        )

    first_link = next(
        index
        for index, (source, target) in enumerate(
            zip(
                links.column("from_node_id").to_pylist(),
                links.column("to_node_id").to_pylist(),
            )
        )
        if source == 1 and target == 3
    )
    assert links.column("n_edges")[first_link].as_py() == 2
    assert links.column("lanes_min")[first_link].as_py() == 2
    assert links.column("lanes_max")[first_link].as_py() == 3
    assert links.column("capacity_vph")[first_link].as_py() == 3600
    assert links.column("classes")[first_link].as_py() == ["motorway"]
    assert links.column("main_class")[first_link].as_py() == "motorway"
    assert nodes.column("cell_1km_id").to_pylist() == [0, 0, 0, 0, 0]


def test_interchange_and_traffic_signal_nodes_are_kept(tmp_path):
    rows = [
        _edge(1, 1, 2, "motorway"),
        _edge(2, 2, 3, "motorway"),
        _edge(3, 2, 4, "motorway_link"),
        _edge(4, 4, 5, "motorway_link"),
    ]
    rows[2]["node_tags"] = {4: {"highway": "traffic_signals"}}
    inputs = _write_inputs(tmp_path, rows)

    _, _, _, links, nodes = _build(inputs)

    kept = set(nodes.column("node_id").to_pylist())
    assert {2, 4}.issubset(kept)
    assert any(
        source == 2 and target == 4 and count == 1
        for source, target, count in zip(
            links.column("from_node_id").to_pylist(),
            links.column("to_node_id").to_pylist(),
            links.column("n_edges").to_pylist(),
        )
    )


def test_weak_component_report_uses_directed_link_lengths():
    count, largest_km = _weak_component_stats(
        np.asarray([1, 2, 8], dtype=np.int64),
        np.asarray([2, 3, 9], dtype=np.int64),
        np.asarray([100.0, 200.0, 300.0], dtype=np.float64),
    )

    assert count == 2
    assert largest_km == 0.3
