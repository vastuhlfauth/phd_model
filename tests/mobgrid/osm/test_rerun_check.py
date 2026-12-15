import math
from pathlib import Path

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from mobgrid.osm.rerun_check import (
    CostComparison,
    _compare_costs,
    _render_report,
    _route_band_summaries,
)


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
    )

    assert "Verdict: identical" in text
