import shutil
from pathlib import Path

import pytest
from common.config import load_pilot_config
from mobgrid.layers import national_graphs, national_rehearsal


def _copy_rehearsal_config(input_root: Path) -> None:
    source = Path(__file__).resolve().parents[3] / "config"
    target = input_root / "config"
    target.mkdir(parents=True)
    for name in ("pilot.yaml", "network.yaml", "od.yaml"):
        shutil.copyfile(source / name, target / name)


def test_rehearsal_routes_consumers_and_report_to_output_root(
    tmp_path, monkeypatch
):
    input_root = tmp_path / "input"
    output_root = tmp_path / "output"
    _copy_rehearsal_config(input_root)
    states = load_pilot_config(input_root / "config" / "pilot.yaml").years
    calls = []

    def graph_check(state, *, root, repo_root, check_only):
        assert root in {
            input_root / "data" / "areas" / "d90",
            input_root / "data" / "areas" / "d70",
        }
        assert repo_root == input_root and check_only
        return {"status": "current"}

    monkeypatch.setattr(national_graphs, "run", graph_check)

    def consumer(*args, **kwargs):
        assert kwargs["root"] == output_root
        assert kwargs["input_root"] == input_root
        calls.append((args, kwargs))
        return {"status": "skipped"}

    monkeypatch.setattr(national_rehearsal.national_bridges, "assemble", consumer)
    monkeypatch.setattr(national_rehearsal.national_car_trunk, "produce", consumer)
    monkeypatch.setattr(national_rehearsal.national_car_graph, "assemble", consumer)
    monkeypatch.setattr(national_rehearsal.national_atlas, "prepare", consumer)
    monkeypatch.setattr(national_rehearsal.national_atlas, "run_national", consumer)
    monkeypatch.setattr(national_rehearsal.national_atlas, "run_area", consumer)
    monkeypatch.setattr(
        national_rehearsal.national_atlas, "assemble_area_atlas", consumer
    )
    monkeypatch.setattr(national_rehearsal.national_car_checks, "check_area", consumer)
    monkeypatch.setattr(
        national_rehearsal.national_car_checks,
        "report_inhabited_components",
        consumer,
    )

    def report(states, scenarios, **kwargs):
        assert kwargs["root"] == output_root
        assert kwargs["input_root"] == input_root
        calls.append(((states, scenarios), kwargs))
        return output_root / "atlas-report.md"

    monkeypatch.setattr(
        national_rehearsal.national_atlas_report, "generate_report", report
    )
    summary = national_rehearsal.run_rehearsal(
        input_root,
        output_root,
        states=states,
        departments=("90", "70"),
        scenarios=("baseline", "cap45"),
    )
    assert summary.is_relative_to(output_root)
    assert summary.is_file()
    assert calls
    assert not list(input_root.rglob("*.md"))


def test_rehearsal_rejects_stale_graphs_without_touching_inputs(tmp_path, monkeypatch):
    input_root = tmp_path / "input"
    output_root = tmp_path / "output"
    _copy_rehearsal_config(input_root)
    states = load_pilot_config(input_root / "config" / "pilot.yaml").years
    monkeypatch.setattr(national_graphs, "run", lambda *args, **kwargs: {
        "status": "stale"
    })
    with pytest.raises(ValueError, match="stale"):
        national_rehearsal.run_rehearsal(
            input_root, output_root, states=states,
            departments=("90", "70"), scenarios=("baseline", "cap45"),
        )
    assert "Status: failed" in (
        output_root / "logs" / "national_rehearsal_summary.md"
    ).read_text()
    assert not list(input_root.rglob("*.md"))


def test_rehearsal_rejects_overlapping_input_and_output_roots(tmp_path):
    input_root = tmp_path / "input"
    _copy_rehearsal_config(input_root)
    pilot = load_pilot_config(input_root / "config" / "pilot.yaml")
    with pytest.raises(ValueError, match="separate sibling trees"):
        national_rehearsal._validate_scope(
            input_root,
            input_root / "output",
            pilot.years,
            ("90", "70"),
            ("baseline", "cap45"),
        )
