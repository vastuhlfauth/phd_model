from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from mobgrid.od.atlas_compare import (
    check_reduced_speeds,
    compare_atlases,
    compare_grid_edges,
    main,
)


def _write(path, ids, jobs, nature):
    pq.write_table(
        pa.table({
            "origin_cell": ids,
            "jobs_within_15min": jobs,
            "nature_park_sites_30min": nature,
        }),
        path,
    )


def test_compare_atlases_matches_origins_and_reports_drops_and_increases(tmp_path):
    baseline = tmp_path / "baseline.parquet"
    cap = tmp_path / "cap.parquet"
    _write(baseline, [1, 2], [100.0, 200.0], [2, 0])
    _write(cap, [2, 1], [180.0, 90.0], [1, 1])
    result = {row.metric: row for row in compare_atlases(baseline, cap, (15, 30))}
    assert result["jobs_within_15min"].baseline_total == 300
    assert result["jobs_within_15min"].scenario_total == 270
    assert result["jobs_within_15min"].decrease_percent == 10
    assert result["jobs_within_15min"].increased_origins == 0
    assert result["nature_park_sites_30min"].decrease_percent == 0
    assert result["nature_park_sites_30min"].increased_origins == 1


@pytest.mark.parametrize("ids", [[1, 1], [1, 3]])
def test_compare_atlases_rejects_duplicate_or_different_origins(tmp_path, ids):
    baseline = tmp_path / "baseline.parquet"
    cap = tmp_path / "cap.parquet"
    _write(baseline, [1, 2], [1.0, 1.0], [1, 1])
    _write(cap, ids, [1.0, 1.0], [1, 1])
    with pytest.raises(ValueError, match="origin"):
        compare_atlases(baseline, cap, (15, 30))


def test_compare_atlases_rejects_invalid_counts(tmp_path):
    baseline = tmp_path / "baseline.parquet"
    cap = tmp_path / "cap.parquet"
    _write(baseline, [1], [1.0], [1])
    _write(cap, [1], [float("nan")], [1])
    with pytest.raises(ValueError, match="invalid"):
        compare_atlases(baseline, cap, (15, 30))


def test_compare_atlases_reports_zero_baseline_without_dividing(tmp_path):
    baseline = tmp_path / "baseline.parquet"
    cap = tmp_path / "cap.parquet"
    _write(baseline, [1], [0.0], [0])
    _write(cap, [1], [1.0], [0])
    result = {row.metric: row for row in compare_atlases(baseline, cap, (15, 30))}
    assert result["jobs_within_15min"].decrease_percent is None
    assert result["jobs_within_15min"].increased_origins == 1


def test_compare_grid_edges_accounts_for_changed_and_missing_edges(tmp_path):
    baseline = tmp_path / "baseline.parquet"
    cap = tmp_path / "cap.parquet"
    pq.write_table(pa.table({
        "from_cell": [1, 1, 2], "to_cell": [2, 3, 3],
        "time_ff_s": [100.0, 200.0, 300.0],
        "time_am_s": [110.0, 210.0, 310.0],
    }), baseline)
    pq.write_table(pa.table({
        "from_cell": [1, 1, 1], "to_cell": [3, 2, 4],
        "time_ff_s": [200.0, 100.0, 400.0],
        "time_am_s": [210.0, 120.0, 410.0],
    }), cap)
    result = compare_grid_edges(baseline, cap)
    assert (result.retained, result.changed) == (2, 1)
    assert (result.removed, result.added) == (1, 1)


def test_reduced_speed_check_covers_all_periods(tmp_path):
    grid = tmp_path / "grid.parquet"
    pq.write_table(pa.table({
        "distance_m": [100.0, 100.0],
        "time_ff_s": [8.0, 9.0],
        "time_am_s": [8.0, 7.0],
    }), grid)
    with pytest.raises(ValueError, match="time_am_s.*1"):
        check_reduced_speeds(grid, 45.0)
    with pytest.raises(ValueError, match="missing.*time_pm_s"):
        check_reduced_speeds(grid, 45.0, periods=("am", "pm"))
    pq.write_table(pa.table({
        "distance_m": [100.0],
        "time_ff_s": [8.0],
        "time_am_s": [9.0],
    }), grid)
    assert check_reduced_speeds(grid, 45.0, periods=("am",)) == 1


def test_comparison_command_writes_the_requested_drop_report(tmp_path):
    baseline = tmp_path / "baseline.parquet"
    cap = tmp_path / "cap.parquet"
    grid = tmp_path / "grid.parquet"
    report = tmp_path / "report.md"
    _write(baseline, [1, 2], [100.0, 200.0], [2, 0])
    _write(cap, [2, 1], [180.0, 90.0], [1, 1])
    pq.write_table(pa.table({
        "from_cell": [1], "to_cell": [2], "time_ff_s": [8.0],
    }), grid)
    config = Path(__file__).resolve().parents[3] / "config" / "od.yaml"
    assert main([
        "--baseline", str(baseline), "--scenario", str(cap),
        "--baseline-grid", str(grid), "--scenario-grid", str(grid),
        "--od-config", str(config), "--output", str(report),
    ]) == 0
    content = report.read_text(encoding="utf-8")
    assert "| jobs_within_15min | 300.0 | 270.0 | 30.0 | 10.000 |" in content
    assert "Retained edges with a changed time: 0 (0.000%)" in content
