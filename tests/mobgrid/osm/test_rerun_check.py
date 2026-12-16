import math
from pathlib import Path

import duckdb
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from mobgrid.osm.rerun_check import (
    CostComparison,
    DensityComparison,
    _compare_costs,
    _compare_density_classes,
    _compare_product,
    _density_class_table,
    _npz_product_pair,
    _render_report,
    _route_band_summaries,
)


def test_density_classes_report_changed_added_and_removed_cells(tmp_path):
    before = _write_cost_fixture(
        tmp_path, "density_before.parquet",
        [
            {"cell_id": 1, "density_class": "dense"},
            {"cell_id": 2, "density_class": "sparse"},
            {"cell_id": 3, "density_class": "dense"},
        ],
    )
    after = _write_cost_fixture(
        tmp_path, "density_after.parquet",
        [
            {"cell_id": 1, "density_class": "dense"},
            {"cell_id": 2, "density_class": "dense"},
            {"cell_id": 4, "density_class": "sparse"},
        ],
    )
    with duckdb.connect() as connection:
        result = _compare_density_classes(connection, before, after)
    assert result.status == "changed"
    assert result.changes == [(2, "sparse", "dense"), (3, "dense", None),
                              (4, None, "sparse")]
    report = "\n".join(_density_class_table(result))
    assert "| 2 | sparse | dense |" in report
    assert "| 3 | dense | missing |" in report
    assert "| 4 | missing | sparse |" in report


def test_density_classes_compare_only_class_and_require_both_files(tmp_path):
    before = _write_cost_fixture(
        tmp_path, "before_density.parquet",
        [{"cell_id": 1, "density_class": "dense", "activity_density_4km_log": 1.0}],
    )
    after = _write_cost_fixture(
        tmp_path, "after_density.parquet",
        [{"cell_id": 1, "density_class": "dense", "activity_density_4km_log": 2.0}],
    )
    with duckdb.connect() as connection:
        assert _compare_density_classes(connection, before, after).status == "identical"
        assert _compare_density_classes(
            connection, tmp_path / "missing.parquet", after
        ).status == "not compared"


def test_density_classes_reject_duplicate_cell_ids(tmp_path):
    before = _write_cost_fixture(
        tmp_path, "duplicates.parquet",
        [{"cell_id": 1, "density_class": "dense"},
         {"cell_id": 1, "density_class": "sparse"}],
    )
    with duckdb.connect() as connection, pytest.raises(ValueError, match="unique"):
        _compare_density_classes(connection, before, before)


def _write_cost_fixture(tmp_path, name, rows):
    path = tmp_path / name
    pq.write_table(pa.Table.from_pylist(rows), path)
    return path


def test_cost_comparison_uses_stored_precision_and_suppresses_small_counts(
    tmp_path,
):
    edges = _write_cost_fixture(
        tmp_path,
        "edges.parquet",
        [
            {
                "edge_key": f"edge-{index}",
                "mode": "car",
                "length_m": 100.0,
            }
            for index in range(52)
        ]
        + [{"edge_key": "rare", "mode": "car", "length_m": 20.0}],
    )
    before_rows = [
        {
            "edge_key": f"edge-{index}",
            "time_s": 10.0,
            "road_class": "residential",
            "is_urban": True,
        }
        for index in range(52)
    ] + [
        {
            "edge_key": "rare",
            "time_s": 4.0,
            "road_class": "path",
            "is_urban": False,
        }
    ]
    after_rows = [dict(row) for row in before_rows]
    after_rows[0]["time_s"] = 10.0000001
    before_factors = _write_cost_fixture(
        tmp_path,
        "before_factors.parquet",
        [
            {
                "edge_key": row["edge_key"],
                "day_type": "school-term-weekday",
                "period": "AM peak",
                "F": 1.1,
            }
            for row in before_rows
        ],
    )
    after_factors = _write_cost_fixture(
        tmp_path,
        "after_factors.parquet",
        [
            {
                "edge_key": row["edge_key"],
                "day_type": "school-term-weekday",
                "period": "AM peak",
                "F": 1.2,
            }
            for row in before_rows
        ],
    )
    before = _write_cost_fixture(tmp_path, "before.parquet", before_rows)
    after = _write_cost_fixture(tmp_path, "after.parquet", after_rows)
    connection = duckdb.connect()
    try:
        result = _compare_costs(
            connection,
            label="AM peak school-term-weekday",
            edges=edges,
            before_costs=before,
            after_costs=after,
            before_factors=before_factors,
            after_factors=after_factors,
            period="AM peak",
            day_type="school-term-weekday",
        )
    finally:
        connection.close()

    assert result.changed
    assert result.changed_edges == 1
    assert result.edge_count == 53
    residential = next(
        row for row in result.groups if row["road_class"] == "residential"
    )
    assert residential["edge_count"] == 52
    assert residential["changed_edges"] == 1
    assert residential["speed_before_kmh"] == pytest.approx(36.0)
    assert residential["speed_after_kmh"] == pytest.approx(
        (3.6 * 5200.0) / (52 * 10.0 + 1e-7)
    )
    assert residential["factor_before"] == pytest.approx(1.1)
    assert residential["factor_after"] == pytest.approx(1.2)
    text = _render_report(
        state=2021,
        area="pilot",
        before=tmp_path,
        comparisons=[result],
        routes=[],
    )
    assert "suppressed" in text
    assert "path" not in text
    assert "Verdict: changed" in text


def test_cost_comparison_treats_sub_ulp_differences_as_identical(tmp_path):
    edges = _write_cost_fixture(
        tmp_path,
        "edges.parquet",
        [{"edge_key": "edge", "mode": "car", "length_m": 100.0}],
    )
    before = _write_cost_fixture(
        tmp_path,
        "before.parquet",
        [
            {
                "edge_key": "edge",
                "time_s": 10.0,
                "road_class": "residential",
                "is_urban": True,
            }
        ],
    )
    after = _write_cost_fixture(
        tmp_path,
        "after.parquet",
        [
            {
                "edge_key": "edge",
                "time_s": math.nextafter(10.0, math.inf),
                "road_class": "residential",
                "is_urban": True,
            }
        ],
    )
    connection = duckdb.connect()
    try:
        result = _compare_costs(
            connection,
            label="Free flow",
            edges=edges,
            before_costs=before,
            after_costs=after,
        )
    finally:
        connection.close()

    assert not result.changed


def test_route_band_comparison_reports_rerun_and_peak_deltas():
    pair_ids = [f"pair-{index}" for index in range(60)]

    def routes(time_s, distance_m):
        return {
            pair_id: {
                "pair_id": pair_id,
                "model_time_s": time_s,
                "model_distance_m": distance_m,
            }
            for pair_id in pair_ids
        }

    free_before = routes(80.0, 5000.0)
    free_after = routes(90.0, 5100.0)
    period_before = routes(100.0, 5200.0)
    period_after = routes(130.0, 5300.0)
    summary = _route_band_summaries(
        case="AM peak school-term-weekday",
        pair_ids=pair_ids,
        before_routes=period_before,
        after_routes=period_after,
        before_free=free_before,
        after_free=free_after,
        bounds_km=(10.0, 20.0, 50.0),
    )

    assert summary == [
        {
            "case": "AM peak school-term-weekday",
            "band": "0-10 km",
            "before_count": 60,
            "after_count": 60,
            "paired_count": 60,
            "before_mean_s": 100.0,
            "before_median_s": 100.0,
            "after_mean_s": 130.0,
            "after_median_s": 130.0,
            "rerun_mean_delta_s": 30.0,
            "rerun_median_delta_s": 30.0,
            "before_peak_mean_delta_s": 20.0,
            "before_peak_median_delta_s": 20.0,
            "before_peak_count": 60,
            "after_peak_mean_delta_s": 40.0,
            "after_peak_median_delta_s": 40.0,
            "after_peak_count": 60,
        }
    ]


def test_identical_verdict_when_no_cost_row_exceeds_rounding():
    same = CostComparison(
        label="Free flow",
        changed_edges=0,
        edge_count=100,
        max_abs_change_s=0.0,
        rounding_epsilon=2.220446049250313e-16,
        total={
            "edge_count": 100,
            "changed_edges": 0,
            "max_abs_change_s": 0.0,
            "speed_before_kmh": 36.0,
            "speed_after_kmh": 36.0,
            "factor_before": None,
            "factor_after": None,
        },
        groups=[],
    )

    text = _render_report(
        state=2021,
        area="pilot",
        before=Path("before"),
        comparisons=[same],
        routes=[],
        density=DensityComparison("changed", [(42, "dense", "sparse")]),
    )

    assert "Verdict: identical" in text
    assert "| 42 | dense | sparse |" in text


@pytest.mark.parametrize("change", [-1, 1])
def test_product_comparison_uses_semantic_parquet_rows_and_distance_bands(
    tmp_path, change,
):
    """Section 10.3: uint16 10-second/metre costs allow signed rerun deltas."""
    schema = pa.schema(
        [
            ("origin_cell", pa.int64()),
            ("destination_cell", pa.int64()),
            ("level", pa.uint16()),
            ("time_10s", pa.uint16()),
            ("network_time_10s", pa.uint16()),
            ("distance_10m", pa.uint16()),
        ]
    )
    rows = [
        {
            "origin_cell": index,
            "destination_cell": index + 100,
            "level": 1,
            "time_10s": 491,
            "network_time_10s": 490,
            "distance_10m": 50,
        }
        for index in range(55)
    ]
    before = tmp_path / "before_od.parquet"
    pq.write_table(pa.Table.from_pylist(rows, schema=schema), before)
    after_rows = [dict(row) for row in reversed(rows)]
    for row in after_rows[:3]:
        row["time_10s"] += change
        row["network_time_10s"] += change
        row["distance_10m"] += change
    after = tmp_path / "after_od.parquet"
    pq.write_table(pa.Table.from_pylist(after_rows, schema=schema), after)
    connection = duckdb.connect()
    try:
        result = _compare_product(
            connection,
            label="Car O-D AM",
            before_files={"od.parquet": before},
            after_files={"od.parquet": after},
            exact=False,
            distance_bands_km=(1.0, 5.0),
        )
    finally:
        connection.close()

    assert result.status == "changed"
    assert result.changed_rows == 3
    assert result.row_count == 55
    time_metric = next(row for row in result.details if row["metric"] == "time_s")
    assert time_metric["mean_delta"] == pytest.approx(10.0 * change)
    assert time_metric["median_delta"] == pytest.approx(10.0 * change)
    assert time_metric["bands"][0]["band"] == "0-1 km"
    assert time_metric["bands"][0]["changed_rows"] == 3
    assert time_metric["bands"][0]["mean_delta"] == pytest.approx(10.0 * change)
    assert time_metric["bands"][0]["median_delta"] == pytest.approx(10.0 * change)
    for metric in result.details:
        assert metric["mean_delta"] == pytest.approx(10.0 * change)
        assert metric["median_delta"] == pytest.approx(10.0 * change)


def test_exact_product_comparison_ignores_parquet_row_order(tmp_path):
    before = _write_cost_fixture(
        tmp_path,
        "before.parquet",
        [{"cell_id": 1, "value": "a"}, {"cell_id": 2, "value": "b"}],
    )
    after = _write_cost_fixture(
        tmp_path,
        "after.parquet",
        [{"cell_id": 2, "value": "b"}, {"cell_id": 1, "value": "a"}],
    )
    connection = duckdb.connect()
    try:
        result = _compare_product(
            connection,
            label="Points",
            before_files={"points.parquet": before},
            after_files={"points.parquet": after},
            exact=True,
            distance_bands_km=(1.0, 5.0),
        )
    finally:
        connection.close()

    assert result.status == "identical"
    assert result.changed_rows == 0


def test_exact_product_comparison_lists_missing_and_changed_files(tmp_path):
    before = _write_cost_fixture(
        tmp_path, "before.parquet", [{"cell_id": 1, "value": 10}]
    )
    after = _write_cost_fixture(
        tmp_path, "after.parquet", [{"cell_id": 1, "value": 20}]
    )
    connection = duckdb.connect()
    try:
        result = _compare_product(
            connection,
            label="Active costs",
            before_files={"active_costs.parquet": before},
            after_files={"active_costs.parquet": after, "new.parquet": after},
            exact=True,
            distance_bands_km=(1.0, 5.0),
        )
    finally:
        connection.close()

    assert result.status == "changed"
    assert result.file_count == 2
    assert {row["file"] for row in result.details} == {
        "active_costs.parquet",
        "new.parquet",
    }


def test_product_comparison_does_not_infer_changes_without_a_backup(tmp_path):
    after = _write_cost_fixture(
        tmp_path, "after.parquet", [{"cell_id": 1, "value": 20}]
    )
    connection = duckdb.connect()
    try:
        result = _compare_product(
            connection,
            label="Active costs",
            before_files={},
            after_files={"active_costs.parquet": after},
            exact=True,
            distance_bands_km=(1.0, 5.0),
        )
    finally:
        connection.close()

    assert result.status == "not compared"


def test_graph_archive_comparison_handles_string_arrays_and_weight_deltas(tmp_path):
    before = tmp_path / "before.npz"
    after = tmp_path / "after.npz"
    np.savez(
        before,
        mode=np.asarray("combined_car"),
        indices=np.asarray([0, 1, 0], dtype=np.int32),
        weight_names=np.asarray(["time_s"]),
        weight_0=np.asarray([10.0, 20.0, 30.0], dtype=np.float32),
    )
    np.savez(
        after,
        mode=np.asarray("combined_car"),
        indices=np.asarray([0, 1, 0], dtype=np.int32),
        weight_names=np.asarray(["time_s"]),
        weight_0=np.asarray([11.0, 20.0, 30.0], dtype=np.float32),
    )

    changed, total, details = _npz_product_pair(
        before, after, summarize=True
    )

    assert changed == 1
    assert total == 3
    assert next(row for row in details if row["metric"] == "time_s")[
        "mean_delta"
    ] == pytest.approx(1.0)
