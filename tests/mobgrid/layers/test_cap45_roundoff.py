import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from mobgrid.graph.csr import csr_from_indexed_edges, load_graph, save_graph
from mobgrid.layers.cap45_roundoff import (
    correct_checkpoint_roundoff,
    correct_graph_roundoff,
    correct_parquet_roundoff,
    correct_speed_roundoff,
)
from mobgrid.layers.gridgraph import checkpoint_matches, write_point_checkpoint


def test_corrects_float32_roundoff_without_changing_slower_edges():
    distances = np.array([33.3, 100.0], dtype=np.float32)
    just_below = np.nextafter(
        np.float32(float(distances[0]) / 12.5), np.float32(-np.inf)
    )
    times = np.array([just_below, 9.0], dtype=np.float32)
    table = pa.table({
        "distance_m": distances,
        "time_ff_s": times,
        "time_peak_s": np.array([times[0], 10.0], dtype=np.float32),
    })
    corrected = correct_speed_roundoff(table, 45.0)
    for column in ("time_ff_s", "time_peak_s"):
        assert corrected[column][0].as_py() >= float(distances[0]) / 12.5
    assert corrected["time_ff_s"][1].as_py() == 9.0
    assert corrected.schema == table.schema


def test_rejects_substantive_speed_violations_instead_of_masking_them():
    table = pa.table({
        "distance_m": np.array([100], dtype=np.float32),
        "time_ff_s": np.array([1], dtype=np.float32),
    })
    with pytest.raises(ValueError, match="round"):
        correct_speed_roundoff(table, 45.0)


def test_float32_cap_rounding_is_never_faster_for_many_lengths():
    rng = np.random.default_rng(20261218)
    distances = rng.uniform(0, 10000, 1000).astype(np.float32)
    times = (distances.astype(np.float64) / 12.5).astype(np.float32)
    table = pa.table({"distance_m": distances, "time_ff_s": times})
    result = correct_speed_roundoff(table, 45.0)
    corrected = result["time_ff_s"].to_numpy()
    required = distances.astype(np.float64) / 12.5
    unchanged = times.astype(np.float64) >= required
    assert np.all(corrected.astype(np.float64) >= required)
    np.testing.assert_array_equal(corrected[unchanged], times[unchanged])


def test_double_grid_values_allow_float32_upstream_roundoff():
    distance = np.float32(33.3)
    rounded_time = np.nextafter(
        np.float32(float(distance) / 12.5), np.float32(-np.inf)
    )
    assert float(rounded_time) < float(distance) / 12.5
    table = pa.table({
        "distance_m": np.array([distance], dtype=np.float64),
        "time_ff_s": np.array([rounded_time], dtype=np.float64),
    })
    result = correct_speed_roundoff(table, 45.0)
    assert result["time_ff_s"][0].as_py() >= float(distance) / 12.5


def test_grid_period_allows_path_rounding_but_rejects_larger_violation():
    cap = np.float32(100.0)
    ulp = float(np.spacing(cap))
    table = pa.table({
        "distance_m": [1250.0, 1250.0],
        "n_edges": np.array([1, 2], dtype=np.int32),
        "time_ff_s": [100.0, 100.0],
        "time_am_s": [100.0 - 3 * ulp, 100.0 - 4 * ulp],
    })
    result = correct_speed_roundoff(table, 45.0)
    assert result["time_am_s"].to_pylist() == [100.0, 100.0]
    invalid = table.set_column(
        table.schema.get_field_index("time_am_s"), "time_am_s",
        pa.array([100.0 - 4 * ulp, 100.0]),
    )
    with pytest.raises(ValueError, match="round"):
        correct_speed_roundoff(invalid, 45.0)


def test_parquet_roundoff_is_atomic_and_idempotent(tmp_path):
    path = tmp_path / "edges.parquet"
    distances = np.array([33.3, 100.0], dtype=np.float32)
    table = pa.table({
        "distance_m": distances,
        "time_ff_s": np.array([
            np.nextafter(np.float32(float(distances[0]) / 12.5), np.float32(-np.inf)),
            9.0,
        ], dtype=np.float32),
    }).replace_schema_metadata({b"unit": b"seconds"})
    pq.write_table(table, path, row_group_size=1)
    assert correct_parquet_roundoff(path, 45.0)
    corrected = pq.read_table(path)
    assert corrected["time_ff_s"][0].as_py() >= float(distances[0]) / 12.5
    assert corrected.schema.metadata == table.schema.metadata
    timestamp = path.stat().st_mtime_ns
    assert not correct_parquet_roundoff(path, 45.0)
    assert path.stat().st_mtime_ns == timestamp


def test_parquet_roundoff_does_not_replace_on_real_violation(tmp_path):
    path = tmp_path / "edges.parquet"
    pq.write_table(pa.table({
        "distance_m": np.array([33.3, 100], dtype=np.float32),
        "time_ff_s": np.array([2.664, 1], dtype=np.float32),
    }), path, row_group_size=1)
    original = path.read_bytes()
    with pytest.raises(ValueError, match="round"):
        correct_parquet_roundoff(path, 45.0)
    assert path.read_bytes() == original


def test_combined_graph_roundoff_covers_all_weights(tmp_path):
    length = np.array([33.3], dtype=np.float32)
    time = np.array([
        np.nextafter(np.float32(float(length[0]) / 12.5), np.float32(-np.inf))
    ], dtype=np.float32)
    graph = csr_from_indexed_edges(
        "combined_car", np.array([0, 1]), np.array([0]), np.array([1]),
        {"distance_m": length, "time_s": time, "time_ff_s": time,
         "time_am_s": time}, reference_mass_kg=74, bike_mass_kg=15,
    )
    path = tmp_path / "combined.npz"
    save_graph(graph, path)
    assert correct_graph_roundoff(path, 45.0)
    corrected = load_graph(path)
    for name in ("time_s", "time_ff_s", "time_am_s"):
        assert float(corrected.weights[name][0]) >= float(length[0]) / 12.5
    assert not correct_graph_roundoff(path, 45.0)


def test_roundoff_updates_only_a_valid_checkpoint(tmp_path):
    path = tmp_path / "edges.parquet"
    marker = tmp_path / "checkpoint.json"
    length = np.float32(33.3)
    time = np.nextafter(np.float32(float(length) / 12.5), np.float32(-np.inf))
    pq.write_table(pa.table({
        "distance_m": np.array([length], dtype=np.float32),
        "time_ff_s": np.array([time], dtype=np.float32),
    }), path)
    write_point_checkpoint(marker, "fingerprint", [path])
    assert correct_checkpoint_roundoff(marker, [path], [path], [], 45.0)
    assert checkpoint_matches(marker, "fingerprint", [path])
    assert not correct_checkpoint_roundoff(marker, [path], [path], [], 45.0)
    path.write_bytes(b"unexpected change")
    with pytest.raises(ValueError, match="checkpoint"):
        correct_checkpoint_roundoff(marker, [path], [path], [], 45.0)
