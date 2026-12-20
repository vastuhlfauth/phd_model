from __future__ import annotations

import hashlib
import heapq
import os
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import yaml
from mobgrid.graph.csr import csr_from_indexed_edges, load_graph, save_graph
from mobgrid.layers import cap45
from mobgrid.osm.config import load_network_config

_PERIODS = (
    "am_school_term_weekday",
    "am_school_holiday_weekday",
    "interpeak_school_term_weekday",
    "interpeak_school_holiday_weekday",
    "pm_school_term_weekday",
    "pm_school_holiday_weekday",
)


def _write_parquet(path: Path, table: pa.Table) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(table, path)


def _write_fixture(
    root: Path,
    *,
    speed_m_s: float = 12.5,
    edge_lengths: dict[str, float] | None = None,
    edge_times: dict[str, float] | None = None,
    period_times: dict[str, float] | None = None,
) -> tuple[Path, Path]:
    config = root / "config"
    config.mkdir(parents=True)
    (config / "pilot.yaml").write_text(
        yaml.safe_dump(
            {
                "department": "33",
                "halo_km": 50,
                "years": [2021],
                "paths": {
                    "raw": "data/raw",
                    "interim": "data/interim",
                    "base": "data/base",
                    "derived": "data/derived",
                    "results": "data/results",
                },
            }
        ),
        encoding="utf-8",
    )
    (config / "cap45.yaml").write_text(
        yaml.safe_dump(
            {
                "source_area": "pilot",
                "scenario_area": "scenario=cap45",
                "network_directory_template": "{base}/network/{state}/{area}",
                "speed_kmh": speed_m_s * 3.6,
                "files": {
                    "edges": "edges.parquet",
                    "edge_costs": "edge_costs.parquet",
                    "car_costs": "car_costs.parquet",
                    "split_edges": "_split/edges.parquet",
                    "split_edge_costs": "_split/edge_costs.parquet",
                    "car_local_graph": "graph/car_local.npz",
                    "checkpoint": ".cap45_prepare_checkpoint.json",
                },
                "log_directory": "logs",
                "baseline_grid_logs_backup_directory": "logs/cap45_baseline_grid_logs",
            }
        ),
        encoding="utf-8",
    )
    area = root / "data" / "base" / "network" / "2021" / "pilot"
    edge_lengths = edge_lengths or {
        "direct": 100.0,
        "via1": 1.0,
        "via2": 1.0,
        "extra": 100.0,
        "walk": 7.0,
    }
    edge_times = edge_times or {"direct": 5.0, "via1": 3.0, "via2": 3.0, "extra": 2.0}
    period_times = period_times or {
        "direct": 4.0,
        "via1": 3.0,
        "via2": 3.0,
        "extra": 2.0,
    }
    keys = ["direct", "via1", "via2", "extra", "walk"]
    edges = pa.table(
        {
            "edge_key": pa.array(keys),
            "mode": pa.array(["car", "car", "car", "car", "foot"]),
            "length_m": pa.array(
                [edge_lengths[key] for key in keys], type=pa.float32()
            ),
            "highway": pa.array(
                ["primary", "primary", "primary", "primary", "footway"]
            ),
            "motorroad": pa.array([False, False, False, False, False]),
            "from_node_id": pa.array([0, 0, 1, 5, 3], type=pa.int64()),
            "to_node_id": pa.array([2, 1, 2, 6, 4], type=pa.int64()),
        }
    )
    _write_parquet(area / "edges.parquet", edges)
    cost_order = ["walk", "via2", "direct", "extra", "via1"]
    costs = pa.table(
        {
            "edge_key": pa.array(cost_order),
            "length_m": pa.array(
                [edge_lengths[key] for key in cost_order], type=pa.float32()
            ),
            "car_time_s": pa.array(
                [None if key == "walk" else edge_times[key] for key in cost_order],
                type=pa.float32(),
            ),
            "walk_time_s": pa.array([4.0, None, None, None, None], type=pa.float32()),
            "bike_time_s": pa.array([8.0, None, None, None, None], type=pa.float32()),
        }
    )
    _write_parquet(area / "edge_costs.parquet", costs)
    car_costs = pa.table(
        {
            "edge_key": pa.array(["via2", "direct", "extra", "via1"]),
            "time_s": pa.array(
                [edge_times[key] for key in ("via2", "direct", "extra", "via1")],
                type=pa.float32(),
            ),
            "is_urban": pa.array([False, False, False, False]),
            "road_class": pa.array(["primary"] * 4),
        }
    )
    _write_parquet(area / "car_costs.parquet", car_costs)
    split_edges = pa.table(
        {
            "edge_key": pa.array(
                [
                    "direct#1",
                    "direct#2",
                    "via1",
                    "via2",
                    "extra",
                    "walk",
                ]
            ),
            "mode": pa.array(["car", "car", "car", "car", "car", "foot"]),
            "length_m": pa.array(
                [
                    edge_lengths["direct"] * 0.4,
                    edge_lengths["direct"] * 0.6,
                    edge_lengths["via1"],
                    edge_lengths["via2"],
                    edge_lengths["extra"],
                    edge_lengths["walk"],
                ],
                type=pa.float32(),
            ),
            "highway": pa.array(["primary"] * 5 + ["footway"]),
            "motorroad": pa.array([False] * 6),
            "from_node_id": pa.array([0, 1, 0, 1, 5, 3], type=pa.int64()),
            "to_node_id": pa.array([1, 2, 1, 2, 6, 4], type=pa.int64()),
        }
    )
    _write_parquet(area / "_split" / "edges.parquet", split_edges)
    split_costs = pa.table(
        {
            "edge_key": pa.array(
                [
                    "via2",
                    "walk",
                    "direct#1",
                    "direct#2",
                    "via1",
                    "extra",
                ]
            ),
            "length_m": pa.array(
                [
                    edge_lengths["via2"],
                    edge_lengths["walk"],
                    edge_lengths["direct"] * 0.4,
                    edge_lengths["direct"] * 0.6,
                    edge_lengths["via1"],
                    edge_lengths["extra"],
                ],
                type=pa.float32(),
            ),
            "car_time_s": pa.array(
                [
                    edge_times["via2"],
                    None,
                    edge_times["direct"] * 0.4,
                    edge_times["direct"] * 0.6,
                    edge_times["via1"],
                    edge_times["extra"],
                ],
                type=pa.float32(),
            ),
            "walk_time_s": pa.array(
                [None, 4.0, None, None, None, None], type=pa.float32()
            ),
        }
    )
    _write_parquet(area / "_split" / "edge_costs.parquet", split_costs)
    for period in _PERIODS:
        period_costs = pa.table(
            {
                "edge_key": pa.array(["via1", "extra", "via2", "direct"]),
                "time_s": pa.array(
                    [period_times[key] for key in ("via1", "extra", "via2", "direct")],
                    type=pa.float32(),
                ),
                "is_urban": pa.array([False, False, False, False]),
            }
        )
        _write_parquet(area / f"{period}.parquet", period_costs)

    direct_parts = (
        np.float32(edge_times["direct"] * 0.4),
        np.float32(edge_times["direct"] * 0.6),
    )
    direct_graph_time = np.float32(float(direct_parts[0]) + float(direct_parts[1]))
    graph = csr_from_indexed_edges(
        "car_local",
        np.array([0, 1, 2], dtype=np.int64),
        np.array([0, 0, 1], dtype=np.int64),
        np.array([2, 1, 2], dtype=np.int64),
        {
            "time_s": np.array(
                [
                    direct_graph_time,
                    edge_times["via1"],
                    edge_times["via2"],
                ],
                dtype=np.float32,
            ),
            "distance_m": np.array([100.0, 1.0, 1.0], dtype=np.float32),
            "energy_kj": np.array([7.0, 8.0, 9.0], dtype=np.float32),
            "climb_m": np.zeros(3, dtype=np.float32),
            "separated_length_m": np.zeros(3, dtype=np.float32),
        },
        reference_mass_kg=74.0,
        bike_mass_kg=85.0,
        member_offsets=np.array([0, 2, 3, 4], dtype=np.int64),
        member_edge_rows=np.array([0, 1, 2, 3], dtype=np.int64),
    )
    save_graph(graph, area / "graph" / "car_local.npz")
    (root / "config" / "network.yaml").write_text("synthetic: true\n", encoding="utf-8")
    return root, area


def _configure_loader(monkeypatch: pytest.MonkeyPatch) -> None:
    period_files = {period: f"{period}.parquet" for period in _PERIODS}
    settings = load_network_config(
        Path(__file__).resolve().parents[2] / "config" / "network.yaml"
    ).gridgraph.model_copy(update={"car_grid_period_files": period_files})
    monkeypatch.setattr(
        cap45,
        "load_network_config",
        lambda _path: SimpleNamespace(
            states=(2021,), gridgraph=settings,
        ),
    )


def test_preparation_references_baseline_and_skips_rebuilt_layers(
    tmp_path, monkeypatch
):
    root, baseline = _write_fixture(tmp_path)
    _configure_loader(monkeypatch)
    for relative in (
        "grid_car_1000m.parquet", "trunk_links.parquet",
        "trunk_connectors.parquet", "trunk_bridges.parquet",
        "graph/combined_car_block5_transit.npz",
        "combined_car_block5_transit_nodes.parquet",
    ):
        path = baseline / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"baseline")
    cap45.prepare_cap45(2021, root=root)
    scenario = baseline.parent / "scenario=cap45"
    assert not (scenario / "grid_car_1000m.parquet").exists()
    assert not (scenario / "trunk_links.parquet").exists()
    assert not (scenario / "trunk_connectors.parquet").exists()
    assert not (scenario / "trunk_bridges.parquet").exists()
    assert not (scenario / "graph" / "combined_car_block5_transit.npz").exists()
    assert not (scenario / "combined_car_block5_transit_nodes.parquet").exists()
    for relative in ("edges.parquet", "_split/edges.parquet"):
        assert os.path.samefile(baseline / relative, scenario / relative)
    for relative in (
        "edge_costs.parquet", "car_costs.parquet", "_split/edge_costs.parquet",
        "graph/car_local.npz", *[f"{period}.parquet" for period in _PERIODS],
    ):
        assert not os.path.samefile(baseline / relative, scenario / relative)


def _shortest_time(graph, source: int, target: int) -> float:
    best = [float("inf")] * len(graph.node_ids)
    best[source] = 0.0
    queue = [(0.0, source)]
    while queue:
        time_s, node = heapq.heappop(queue)
        if time_s != best[node]:
            continue
        if node == target:
            return time_s
        for edge in range(int(graph.indptr[node]), int(graph.indptr[node + 1])):
            neighbour = int(graph.indices[edge])
            candidate = time_s + float(graph.weights["time_s"][edge])
            if candidate < best[neighbour]:
                best[neighbour] = candidate
                heapq.heappush(queue, (candidate, neighbour))
    return best[target]


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_prepare_caps_all_periods_preserves_baseline_and_resumes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root, baseline = _write_fixture(tmp_path)
    _configure_loader(monkeypatch)
    shared_log = root / "logs" / "2026-12-18_grid_car_edges.log"
    shared_log.parent.mkdir(parents=True)
    shared_log.write_text("baseline grid log\n", encoding="utf-8")
    baseline_hashes = {
        path.relative_to(baseline): _digest(path)
        for path in baseline.rglob("*")
        if path.is_file()
    }

    result = cap45.prepare_cap45(2021, root=root)
    scenario = root / "data" / "base" / "network" / "2021" / "scenario=cap45"
    assert result["status"] == "written"
    assert pq.read_table(scenario / "edge_costs.parquet")["car_time_s"].to_pylist() == [
        None,
        3.0,
        8.0,
        8.0,
        3.0,
    ]
    assert pq.read_table(scenario / "edge_costs.parquet")[
        "walk_time_s"
    ].to_pylist() == [
        4.0,
        None,
        None,
        None,
        None,
    ]
    assert pq.read_table(scenario / "car_costs.parquet")["time_s"].to_pylist() == [
        3.0,
        8.0,
        8.0,
        3.0,
    ]
    for period in _PERIODS:
        times = pq.read_table(scenario / f"{period}.parquet")["time_s"].to_pylist()
        assert times == [3.0, 8.0, 3.0, 8.0]

    split = pq.read_table(scenario / "_split" / "edge_costs.parquet")
    split_times = dict(
        zip(
            split["edge_key"].to_pylist(),
            split["car_time_s"].to_pylist(),
            strict=True,
        )
    )
    assert split_times["direct#1"] == pytest.approx(3.2)
    assert split_times["direct#2"] == pytest.approx(4.8)
    assert split_times["direct#1"] / 8.0 == pytest.approx(2.0 / 5.0)
    assert split_times["direct#2"] / 8.0 == pytest.approx(3.0 / 5.0)

    before = load_graph(scenario / "graph" / "car_local.npz")
    original_graph = load_graph(baseline / "graph" / "car_local.npz")
    assert _shortest_time(original_graph, 0, 2) == 5.0
    assert _shortest_time(before, 0, 2) == 6.0
    np.testing.assert_array_equal(
        before.weights["energy_kj"], original_graph.weights["energy_kj"]
    )
    np.testing.assert_array_equal(
        before.weights["distance_m"], original_graph.weights["distance_m"]
    )
    assert {
        path.relative_to(baseline): _digest(path)
        for path in baseline.rglob("*")
        if path.is_file()
    } == baseline_hashes
    archived_log = root / "logs" / "cap45_baseline_grid_logs" / shared_log.name
    assert shared_log.read_text(encoding="utf-8") == "baseline grid log\n"
    assert archived_log.read_text(encoding="utf-8") == "baseline grid log\n"

    scenario_hashes = {
        path.relative_to(scenario): _digest(path)
        for path in scenario.rglob("*")
        if path.is_file()
    }
    resumed = cap45.prepare_cap45(2021, root=root)
    assert resumed["status"] == "skipped"
    assert {
        path.relative_to(scenario): _digest(path)
        for path in scenario.rglob("*")
        if path.is_file()
    } == scenario_hashes


def test_prepare_applies_configured_lower_speed_to_split_edges(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root, _ = _write_fixture(tmp_path, speed_m_s=5.0)
    _configure_loader(monkeypatch)

    cap45.prepare_cap45(2021, root=root)

    scenario = root / "data" / "base" / "network" / "2021" / "scenario=cap45"
    split_costs = pq.read_table(scenario / "_split" / "edge_costs.parquet")
    by_key = dict(
        zip(
            split_costs["edge_key"].to_pylist(),
            split_costs["car_time_s"].to_pylist(),
            strict=True,
        )
    )
    assert by_key == {
        "via2": 3.0,
        "walk": None,
        "direct#1": 8.0,
        "direct#2": 12.0,
        "via1": 3.0,
        "extra": 20.0,
    }
    graph = load_graph(scenario / "graph" / "car_local.npz")
    assert _shortest_time(graph, 0, 2) == 6.0


def test_prepare_resumes_after_downstream_layers_write_outputs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root, baseline = _write_fixture(tmp_path)
    _configure_loader(monkeypatch)
    cap45.prepare_cap45(2021, root=root)
    scenario = baseline.parent / "scenario=cap45"
    (scenario / "grid_car_1000m.parquet").write_bytes(b"rebuilt grid")
    (scenario / "new-layer.parquet").write_bytes(b"new layer")

    assert cap45.prepare_cap45(2021, root=root)["status"] == "skipped"
    assert (scenario / "grid_car_1000m.parquet").read_bytes() == b"rebuilt grid"
    (scenario / "car_costs.parquet").write_bytes(b"corrupted")
    with pytest.raises(ValueError, match="changed"):
        cap45.prepare_cap45(2021, root=root)


def test_prepare_rejects_replaced_baseline_reference(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root, baseline = _write_fixture(tmp_path)
    _configure_loader(monkeypatch)
    cap45.prepare_cap45(2021, root=root)
    scenario = baseline.parent / "scenario=cap45"
    reference = scenario / "edges.parquet"
    reference.unlink()
    reference.write_bytes((baseline / "edges.parquet").read_bytes())

    with pytest.raises(ValueError, match="reference"):
        cap45.prepare_cap45(2021, root=root)

    assert (baseline / "edges.parquet").is_file()


def test_prepare_accepts_zero_length_split_edges(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root, baseline = _write_fixture(tmp_path)
    _configure_loader(monkeypatch)
    for filename in ("edges.parquet", "edge_costs.parquet"):
        path = baseline / "_split" / filename
        table = pq.ParquetFile(path).read()
        keys = table["edge_key"].to_pylist()
        for column, values in (
            ("length_m", {"direct#1": 0.0, "direct#2": 100.0}),
            ("car_time_s", {"direct#1": 0.0, "direct#2": 5.0}),
        ):
            if column not in table.column_names:
                continue
            index = table.schema.get_field_index(column)
            data = table[column].to_pylist()
            for key, value in values.items():
                data[keys.index(key)] = value
            table = table.set_column(index, column, pa.array(data, type=pa.float32()))
        pq.write_table(table, path)
    assert cap45.prepare_cap45(2021, root=root)["status"] == "written"


def test_prepare_rejects_missing_period_edge_without_claiming_completion(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root, _ = _write_fixture(tmp_path)
    _configure_loader(monkeypatch)
    period = (
        root / "data" / "base" / "network" / "2021" / "pilot" / f"{_PERIODS[0]}.parquet"
    )
    _write_parquet(
        period,
        pa.table(
            {
                "edge_key": pa.array(["direct", "via1"]),
                "time_s": pa.array([4.0, 3.0], type=pa.float32()),
            }
        ),
    )

    with pytest.raises(ValueError, match="join|edge"):
        cap45.prepare_cap45(2021, root=root)

    checkpoint = (
        root
        / "data"
        / "base"
        / "network"
        / "2021"
        / "scenario=cap45"
        / ".cap45_prepare_checkpoint.json"
    )
    assert (
        not checkpoint.exists()
        or '"status": "complete"' not in checkpoint.read_text(encoding="utf-8")
    )


def test_prepared_float32_costs_and_graph_round_up(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    lengths = {
        "direct": 33.3,
        "via1": 99.9,
        "via2": 123.4,
        "extra": 100.1,
        "walk": 7.0,
    }
    times = {"direct": 0.1, "via1": 0.1, "via2": 0.1, "extra": 0.1}
    root, _ = _write_fixture(
        tmp_path,
        edge_lengths=lengths,
        edge_times=times,
        period_times=times,
    )
    _configure_loader(monkeypatch)

    cap45.prepare_cap45(2021, root=root)

    scenario = root / "data" / "base" / "network" / "2021" / "scenario=cap45"
    costs = pq.read_table(scenario / "car_costs.parquet")
    observed = dict(
        zip(
            costs["edge_key"].to_pylist(),
            costs["time_s"].to_pylist(),
            strict=True,
        )
    )
    for key in ("direct", "via1", "via2", "extra"):
        assert observed[key] >= lengths[key] / 12.5

    for period in _PERIODS:
        rows = pq.read_table(scenario / f"{period}.parquet")
        observed_period = dict(
            zip(rows["edge_key"].to_pylist(), rows["time_s"].to_pylist(), strict=True)
        )
        for key in ("direct", "via1", "via2", "extra"):
            assert observed_period[key] >= lengths[key] / 12.5

    graph = load_graph(scenario / "graph" / "car_local.npz")
    split_edges = pq.read_table(scenario / "_split" / "edges.parquet")
    split_lengths = split_edges["length_m"].to_pylist()
    for arc, time_s in enumerate(graph.weights["time_s"]):
        start, stop = graph.member_offsets[arc : arc + 2]
        required_time = (
            sum(
                split_lengths[int(row)]
                for row in graph.member_edge_rows[int(start) : int(stop)]
            )
            / 12.5
        )
        assert float(time_s) >= required_time
