from types import SimpleNamespace

import pytest
from mobgrid.layers import cap45_pipeline


def _settings():
    return SimpleNamespace(
        car_grid_log_directory="logs",
        trunk_links_pattern="trunk_links.parquet",
        trunk_nodes_pattern="trunk_nodes.parquet",
        trunk_checkpoint_pattern=".trunk.json",
        car_grid_edges_pattern="grid.parquet",
        car_grid_splits_pattern="grid_splits.parquet",
        car_grid_unreached_pattern="grid_unreached.parquet",
        car_grid_checkpoint_pattern=".grid.json",
        trunk_connectors_pattern="own.parquet",
        trunk_connector_unreached_pattern="own_unreached.parquet",
        trunk_bridges_pattern="bridges.parquet",
        trunk_connector_checkpoint_pattern=".own.json",
        trunk_connectors_block5_transit_pattern="transit.parquet",
        trunk_connector_unreached_block5_transit_pattern="transit_unreached.parquet",
        trunk_connector_checkpoint_block5_transit_pattern=".transit.json",
        combined_car_graph_block5_transit_pattern="combined.npz",
        combined_car_nodes_block5_transit_pattern="combined_nodes.parquet",
        combined_car_outside_block5_transit_pattern="combined_outside.parquet",
        combined_car_before_bridges_outside_block5_transit_pattern="before.parquet",
        combined_car_checkpoint_block5_transit_pattern=".combined.json",
        car_grid_period_files={"am": "am.parquet"},
    )


def test_scenario_layers_run_in_order_and_validate_each_checkpoint(
    tmp_path, monkeypatch
):
    settings = _settings()
    monkeypatch.setattr(cap45_pipeline, "load_pilot_config", lambda _: SimpleNamespace(
        years=[2021], paths={"base": "base", "interim": "interim"}
    ))
    monkeypatch.setattr(
        cap45_pipeline, "load_network_config",
        lambda _: SimpleNamespace(states={2021: "state"}, gridgraph=settings),
    )
    events = []
    monkeypatch.setattr(cap45_pipeline, "run_trunk_links", lambda *a, **k: (
        events.append("links") or SimpleNamespace(status="written")
    ))
    monkeypatch.setattr(cap45_pipeline, "run_car_edges", lambda *a, **k: (
        events.append("grid") or {"status": "written"}
    ))
    monkeypatch.setattr(cap45_pipeline, "run_trunk_connectors", lambda *a, **k: (
        events.append(k["variant"]) or ("written", tmp_path)
    ))
    monkeypatch.setattr(cap45_pipeline, "run_combined_car", lambda *a, **k: (
        events.append("combined") or ("written", tmp_path)
    ))
    monkeypatch.setattr(cap45_pipeline, "correct_checkpoint_roundoff",
                        lambda marker, *a: events.append(marker.name) or False)
    monkeypatch.setattr(cap45_pipeline, "check_reduced_speeds", lambda *a, **k: 1)
    result = cap45_pipeline.run_pilot_layers(
        2021, root=tmp_path, scenario="cap45", speed_kmh=45.0
    )
    assert events == [
        "links", ".trunk.json", "grid", ".grid.json", "own_cell", ".own.json",
        "block5_transit", ".transit.json", "combined", ".combined.json",
    ]
    assert result["summary"].is_file()


def test_scenario_layers_reject_baseline_area(tmp_path):
    with pytest.raises(ValueError, match="cap45"):
        cap45_pipeline.run_pilot_layers(
            2021, root=tmp_path, scenario="baseline", speed_kmh=45.0
        )


def test_scenario_layers_report_stage_failure(tmp_path, monkeypatch):
    settings = _settings()
    monkeypatch.setattr(cap45_pipeline, "load_pilot_config", lambda _: SimpleNamespace(
        years=[2021], paths={"base": "base", "interim": "interim"}
    ))
    monkeypatch.setattr(
        cap45_pipeline, "load_network_config",
        lambda _: SimpleNamespace(states={2021: "state"}, gridgraph=settings),
    )

    def fail(*args, **kwargs):
        raise ValueError("missing capped costs")

    monkeypatch.setattr(cap45_pipeline, "run_trunk_links", fail)
    with pytest.raises(ValueError, match="missing capped costs"):
        cap45_pipeline.run_pilot_layers(
            2021, root=tmp_path, scenario="cap45", speed_kmh=45.0
        )
    summary = next((tmp_path / "logs").glob("*_cap45_layers_2021_summary.md"))
    assert "Status: failed" in summary.read_text(encoding="utf-8")
    assert "missing capped costs" in summary.read_text(encoding="utf-8")


def test_pipeline_command_prepares_costs_before_rebuilding(tmp_path, monkeypatch):
    events = []
    monkeypatch.setattr(
        cap45_pipeline, "prepare_cap45",
        lambda state, root: events.append(("prepare", state, root)),
    )
    monkeypatch.setattr(
        cap45_pipeline, "_load_cap45_config",
        lambda path: SimpleNamespace(scenario_area="scenario=cap45", speed_kmh=45.0),
    )
    monkeypatch.setattr(
        cap45_pipeline, "run_pilot_layers",
        lambda state, **kwargs: events.append(("layers", state, kwargs))
        or {"status": "complete", "summary": tmp_path / "summary.md"},
    )
    assert cap45_pipeline.main(["--state", "2021", "--root", str(tmp_path)]) == 0
    assert events[0] == ("prepare", 2021, tmp_path.resolve())
    assert events[1] == (
        "layers", 2021, {"root": tmp_path.resolve(), "scenario": "cap45",
                         "speed_kmh": 45.0},
    )
