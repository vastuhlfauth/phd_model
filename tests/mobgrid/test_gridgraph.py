import os

import duckdb
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from landgrid.jobs.controls import load_jobs_config
from mobgrid.layers.gridgraph import (
    check_graph_freshness,
    check_point_graph_membership,
    checkpoint_matches,
    choose_weight_source,
    foot_candidates,
    local_car_candidates,
    main,
    nearest_bike_nodes,
    point_fingerprint,
    prepare_premises_weights,
    reconcile_premises,
    select_representative_point,
    write_point_checkpoint,
)


def test_weighted_median_is_not_cell_centre_snap():
    result = select_representative_point(
        node_ids=np.array([1, 2]),
        node_xy=np.array([[20.0, 100.0], [100.0, 100.0]]),
        weights_xy=np.array([[10.0, 100.0], [180.0, 100.0]]),
        weights=np.array([9.0, 1.0]),
        lower_xy=np.array([0.0, 0.0]),
        resolution=200,
    )
    assert result.node_id == 1
    assert result.in_cell
    assert result.n_candidates == 2
    assert result.total_weight == 10


def test_empty_cell_uses_candidate_nearest_weighted_centre():
    result = select_representative_point(
        node_ids=np.array([4, 5]),
        node_xy=np.array([[210.0, 100.0], [400.0, 100.0]]),
        weights_xy=np.array([[190.0, 100.0]]),
        weights=np.array([1.0]),
        lower_xy=np.array([0.0, 0.0]),
        resolution=200,
    )
    assert result.node_id == 4
    assert not result.in_cell
    assert result.n_candidates == 0
    assert result.distance_to_weighted_centre_m == pytest.approx(20.0)


def test_equal_objective_breaks_ties_by_node_id():
    result = select_representative_point(
        node_ids=np.array([9, 3]),
        node_xy=np.array([[90.0, 100.0], [110.0, 100.0]]),
        weights_xy=np.array([[100.0, 100.0]]),
        weights=np.array([1.0]),
        lower_xy=np.array([0.0, 0.0]),
        resolution=200,
    )
    assert result.node_id == 3


def test_weight_fallback_uses_first_nonempty_positive_source():
    candidates = {
        "dwellings": np.array([]),
        "premises": np.array([0.0, 3.0]),
        "services": np.array([1.0]),
        "nature": np.array([1.0]),
    }
    assert choose_weight_source(candidates) == "premises"
    assert choose_weight_source({}) == "centre"


def test_local_candidates_use_uncontracted_filtered_scc():
    sources = np.array([1, 2, 2, 3, 10, 11, 3, 4, 3, 5, 3, 6])
    targets = np.array([2, 1, 3, 2, 11, 10, 4, 3, 5, 3, 6, 3])
    highways = np.array(
        [
            "residential",
            "residential",
            "primary",
            "primary",
            "residential",
            "residential",
            "service",
            "service",
            "trunk",
            "trunk",
            "track",
            "track",
        ]
    )
    motorroad = np.array([False] * 8 + [True, True, False, False])
    result = local_car_candidates(
        sources,
        targets,
        highways,
        motorroad,
        allowed_classes={"residential", "primary", "trunk"},
    )
    np.testing.assert_array_equal(result, [1, 2, 3])


def test_foot_candidates_exclude_nodes_only_weakly_connected():
    result = foot_candidates(
        np.array([1, 2, 3, 3, 5]), np.array([2, 3, 1, 4, 6])
    )
    np.testing.assert_array_equal(result, [1, 2, 3])


def test_bike_points_keep_common_nodes_and_snap_car_only_nodes():
    result = nearest_bike_nodes(
        np.array([10, 20, 30]),
        np.array([[0.0, 0.0], [10.0, 10.0], [5.0, 0.0]]),
        np.array([10, 40, 50]),
        np.array([[0.0, 0.0], [9.0, 10.0], [10.0, 0.0]]),
    )
    np.testing.assert_array_equal(result, [10, 40, 10])


def test_graph_freshness_rejects_graph_older_than_any_input(tmp_path):
    source = tmp_path / "edges"
    graph = tmp_path / "graph"
    source.write_bytes(b"source")
    graph.write_bytes(b"graph")
    os.utime(graph, ns=(1, 1))
    with pytest.raises(ValueError, match="stale"):
        check_graph_freshness([graph], [source])
    os.utime(graph, ns=(source.stat().st_mtime_ns + 1,) * 2)
    check_graph_freshness([graph], [source])


def test_point_fingerprint_changes_with_input_and_logic(tmp_path):
    source = tmp_path / "source"
    source.write_bytes(b"before")
    initial = point_fingerprint([source], b"logic")
    assert point_fingerprint([source], b"logic") == initial
    assert point_fingerprint([source], b"changed") != initial
    source.write_bytes(b"after")
    assert point_fingerprint([source], b"logic") != initial


def test_checkpoint_only_reuses_unchanged_outputs_and_signature(tmp_path):
    marker = tmp_path / "checkpoint.json"
    output = tmp_path / "points.parquet"
    output.write_bytes(b"points")
    assert not checkpoint_matches(marker, "first", [output])
    write_point_checkpoint(marker, "first", [output])
    assert checkpoint_matches(marker, "first", [output])
    assert not checkpoint_matches(marker, "different", [output])
    output.write_bytes(b"changed")
    assert not checkpoint_matches(marker, "first", [output])
    output.unlink()
    assert not checkpoint_matches(marker, "first", [output])
    with pytest.raises(ValueError, match="requires outputs"):
        checkpoint_matches(marker, "first", [])


def test_premises_reconciliation_detects_missing_and_changed_groups(tmp_path):
    with duckdb.connect() as connection:
        connection.execute("""
            CREATE TABLE premises_aggregated AS
            SELECT 1::BIGINT AS cell_id, '33001' AS commune, 'GZ' AS job_group,
                   23.0::DOUBLE AS weight
        """)
        expected = tmp_path / "premises.parquet"
        connection.execute(
            "COPY premises_aggregated TO ? (FORMAT PARQUET)", [str(expected)]
        )
        reconcile_premises(connection, expected)
        connection.execute("UPDATE premises_aggregated SET weight = 24")
        with pytest.raises(ValueError, match="premises"):
            reconcile_premises(connection, expected)
        connection.execute("DELETE FROM premises_aggregated")
        with pytest.raises(ValueError, match="premises"):
            reconcile_premises(connection, expected)


def test_premises_staging_uses_shared_builder_and_checks_saved_totals(tmp_path):
    source = tmp_path / "source.parquet"
    expected = tmp_path / "expected.parquet"
    with duckdb.connect() as connection:
        connection.execute(
            """
            COPY (SELECT '33001' AS idcom, 1000.0 AS X, 2000.0 AS Y,
                '4' AS dteloc, '0510Z' AS cconac, 'UE' AS cconlc,
                'BUR1' AS typeact, 23.0 AS sprincp, 0.0 AS slocal,
                0.0 AS stoth, 'X' AS catpro2)
            TO ? (FORMAT PARQUET)
        """,
            [str(source)],
        )
        connection.execute(
            """
            COPY (SELECT 1000005::BIGINT AS cell_id, '33001' AS commune,
                         'BE' AS job_group, 23.0::DOUBLE AS weight)
            TO ? (FORMAT PARQUET)
        """,
            [str(expected)],
        )
        prepare_premises_weights(
            connection,
            [source],
            {"33001": "33001"},
            {"33001": "epci"},
            load_jobs_config().premises,
            200,
            expected,
        )
        assert connection.sql(
            "SELECT x, y, weight FROM premises_scoped"
        ).fetchone() == (1000.0, 2000.0, 23.0)


def test_point_graph_check_accepts_mode_specific_nodes_and_cli(tmp_path, capsys):
    p200 = tmp_path / "points_200m.parquet"
    p1000 = tmp_path / "points_1000m.parquet"
    pq.write_table(pa.table({"node_id": [3, 3]}), p200)
    pq.write_table(pa.table({"node_id": [1, 2], "bike_node_id": [1, 4]}), p1000)
    for mode, ids in (("car", [1, 2]), ("bike", [1, 4]), ("foot", [3])):
        np.savez(
            tmp_path / f"{mode}.npz",
            mode=np.array(mode),
            build_version=np.array(2),
            node_ids=np.array(ids, dtype=np.int64),
        )
    counts = check_point_graph_membership(p200, p1000, tmp_path)
    assert counts == {"car": 2, "bike": 2, "foot": 1}
    assert main(
        [
            "check",
            "--points-200m",
            str(p200),
            "--points-1000m",
            str(p1000),
            "--graph-directory",
            str(tmp_path),
        ]
    ) == 0
    assert "car" in capsys.readouterr().out


def test_point_graph_check_rejects_missing_stale_or_wrong_mode(tmp_path):
    p200 = tmp_path / "points_200m.parquet"
    p1000 = tmp_path / "points_1000m.parquet"
    pq.write_table(pa.table({"node_id": [3]}), p200)
    pq.write_table(pa.table({"node_id": [1], "bike_node_id": [2]}), p1000)
    for mode, ids in (("car", [1]), ("bike", [9]), ("foot", [3])):
        np.savez(
            tmp_path / f"{mode}.npz",
            mode=np.array(mode),
            build_version=np.array(2),
            node_ids=np.array(ids, dtype=np.int64),
        )
    with pytest.raises(ValueError, match="bike.*missing"):
        check_point_graph_membership(p200, p1000, tmp_path)
    np.savez(
        tmp_path / "bike.npz",
        mode=np.array("car"),
        build_version=np.array(2),
        node_ids=np.array([2], dtype=np.int64),
    )
    with pytest.raises(ValueError, match="bike.*mode"):
        check_point_graph_membership(p200, p1000, tmp_path)
    os.utime(tmp_path / "foot.npz", ns=(1, 1))
    with pytest.raises(ValueError, match="stale"):
        check_point_graph_membership(p200, p1000, tmp_path)
