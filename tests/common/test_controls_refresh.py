import json
import shutil
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from common import controls_refresh
from common.controls_refresh import compare_parquet_rows


def _parquet(path: Path, rows: list[tuple[str, float]]) -> None:
    pq.write_table(
        pa.table({
            "commune": [row[0] for row in rows],
            "jobs": [row[1] for row in rows],
        }),
        path,
    )


def test_control_comparison_ignores_row_order_but_checks_duplicate_rows(
    tmp_path: Path,
) -> None:
    before = tmp_path / "before.parquet"
    after = tmp_path / "after.parquet"
    _parquet(before, [("33001", 1.0), ("33002", 2.0), ("33002", 2.0)])
    _parquet(after, [("33002", 2.0), ("33001", 1.0), ("33002", 2.0)])

    comparison = compare_parquet_rows(before, after, 1e-9)

    assert not comparison.changed
    assert comparison.before_rows == comparison.after_rows == 3
    assert comparison.before_only == comparison.after_only == 0


def test_control_comparison_reports_changed_rows_and_schema(
    tmp_path: Path,
) -> None:
    before = tmp_path / "before.parquet"
    after = tmp_path / "after.parquet"
    _parquet(before, [("33001", 1.0)])
    _parquet(after, [("33001", 2.0)])
    assert compare_parquet_rows(before, after, 1e-9).changed

    pq.write_table(pa.table({"commune": ["33001"]}), after)
    comparison = compare_parquet_rows(before, after, 1e-9)

    assert comparison.changed
    assert comparison.before_rows is None


def test_control_comparison_ignores_configured_relative_float_noise(
    tmp_path: Path,
) -> None:
    before = tmp_path / "before.parquet"
    after = tmp_path / "after.parquet"
    _parquet(before, [("33001", 100.0)])
    _parquet(after, [("33001", 100.0 + 5e-8)])

    assert not compare_parquet_rows(before, after, 1e-9).changed

    _parquet(after, [("33001", 100.0 + 2e-7)])
    assert compare_parquet_rows(before, after, 1e-9).changed


@pytest.mark.parametrize("changed", [False, True])
def test_refresh_snapshots_prior_controls_until_report_and_reruns_farm_land(
    tmp_path: Path,
    monkeypatch,
    changed: bool,
) -> None:
    config = tmp_path / "config"
    config.mkdir()
    shutil.copy2(Path("config/jobs.yaml"), config / "jobs.yaml")
    shutil.copy2(Path("config/resources.yaml"), config / "resources.yaml")
    area_root = tmp_path / "area"
    (area_root / "config").mkdir(parents=True)
    shutil.copy2(config / "jobs.yaml", area_root / "config" / "jobs.yaml")
    monkeypatch.setattr(
        controls_refresh, "prepare_area", lambda _spec, _root: area_root
    )
    outputs = controls_refresh._control_paths(area_root, [2021])[2021]
    for path in outputs.values():
        path.parent.mkdir(parents=True, exist_ok=True)
        _parquet(path, [("33001", 1.0)])
    before = {name: (p.read_bytes(), p.stat().st_mtime_ns)
              for name, p in outputs.items()}

    calls = []

    def run(command, cwd, _log):
        calls.append(command[2])
        if command[2] == "landgrid.jobs.controls":
            snapshots = list(
                (tmp_path / "data" / "interim" / "landgrid").glob(
                    "_controls_previous_*"
                )
            )
            assert snapshots
            previous = snapshots[0] / "d90" / "2021" / outputs["commune"].name
            assert previous.is_file()
            for path in outputs.values():
                _parquet(path, [("33001", 2.0 if changed else 1.0)])
            summary_path = (
                cwd / "data" / "interim" / "landgrid"
                / "jobs_controls_2021_summary.json"
            )
            summary_path.write_text(json.dumps({
                "commune_mapping_rules": [{
                    "rule": "pre_split_union",
                    "source": "33001",
                    "successors": ["33001", "33002"],
                }],
            }), encoding="utf-8")
        return 0

    results, report = controls_refresh.refresh_controls(
        ["d90"], [2021], repo_root=tmp_path, workers=1, runner=run
    )

    assert results[0].changed_states() == ({2021} if changed else set())
    assert results[0].farm_status[2021] == ("done" if changed else "not needed")
    assert results[0].rules_by_state[2021] == (
        "pre_split_union:33001->33001,33002",
    )
    assert calls == (
        ["landgrid.jobs.controls", "landgrid.jobs.agriculture"]
        if changed else ["landgrid.jobs.controls"]
    )
    if not changed:
        assert {name: (p.read_bytes(), p.stat().st_mtime_ns)
                for name, p in outputs.items()} == before
    from landgrid.jobs.controls import _file_signatures

    summary = json.loads(
        (area_root / "data" / "interim" / "landgrid"
         / "jobs_controls_2021_summary.json").read_text()
    )
    assert summary["output_signatures"] == _file_signatures(
        list(outputs.values()), area_root
    )
    assert "d90" in report.read_text(encoding="utf-8")
    assert not list(
        (tmp_path / "data" / "interim" / "landgrid").glob(
            "_controls_previous_*"
        )
    )
