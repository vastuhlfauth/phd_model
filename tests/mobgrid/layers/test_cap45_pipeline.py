import json
import shutil
from pathlib import Path
from types import SimpleNamespace

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from common import national
from common.areas import resolve_area
from mobgrid.layers import cap45_pipeline, national_car_trunk, national_graphs
from mobgrid.layers.gridgraph import write_point_checkpoint
from mobgrid.osm.config import car_period_files, load_network_config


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
        bike_grid_edges_pattern="bike_grid.parquet",
        bike_grid_unreached_pattern="bike_grid_unreached.parquet",
        bike_grid_checkpoint_pattern=".bike_grid.json",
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
        points_1000m_pattern="points.parquet",
    )


def _national_completion_fixture(tmp_path, monkeypatch):
    repo = Path(__file__).resolve().parents[3]
    config = tmp_path / "config"
    config.mkdir()
    for name in (
        "pilot.yaml", "network.yaml", "energy.yaml", "cap45.yaml",
        "national_car.yaml", "national_network.yaml", "resources.yaml",
        "resources_network.yaml", "areas.yaml",
    ):
        shutil.copyfile(repo / "config" / name, config / name)
    pilot = cap45_pipeline.load_pilot_config(config / "pilot.yaml")
    network = load_network_config(config / "network.yaml")
    settings = network.gridgraph
    state = 2021
    state_base = tmp_path / pilot.paths["base"] / "network" / str(state)
    state_interim = tmp_path / pilot.paths["interim"] / "network" / str(state)
    baseline_base = state_base / "national"
    baseline_interim = state_interim / "national"
    cap45_base = state_base / "scenario=cap45"

    for base in (baseline_base, cap45_base):
        for name in (
            "edges.parquet", "edge_costs.parquet", "nodes.parquet",
            "car_costs.parquet", "points_200m.parquet",
            settings.points_1000m_pattern,
        ):
            path = base / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"input")
        for filename in car_period_files(network, "national").values():
            path = base / filename
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"period")
        (base / "car_peak_model.json").write_text(
            json.dumps({
                "status": "complete",
                "speed_fit": {"path": "fit"},
                "peak_model": {"path": "peak"},
                "provisional": True,
            }),
            encoding="utf-8",
        )
        split = base / "_split"
        split.mkdir(parents=True, exist_ok=True)
        for name in (
            "edges.parquet", "edge_costs.parquet", "nodes_car.parquet",
            "nodes_bike.parquet", "nodes_foot.parquet",
        ):
            (split / name).write_bytes(b"split")

    cap45_config = cap45_pipeline._load_cap45_config(config / "cap45.yaml")
    for filename in (
        cap45_config.files.checkpoint,
        cap45_config.files.edges,
        cap45_config.files.edge_costs,
        cap45_config.files.car_costs,
        cap45_config.files.car_local_graph,
        *car_period_files(network, "scenario=cap45").values(),
    ):
        path = cap45_base / filename
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"cap45 input")

    for marker, *outputs in cap45_pipeline._baseline_stage_files(
        baseline_base, baseline_interim, settings
    ).values():
        for path in outputs:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"baseline output")
        write_point_checkpoint(marker, "baseline", outputs)

    national_dir = tmp_path / pilot.paths["base"] / "national" / str(state)
    core = baseline_base / "core"
    national_dir.mkdir(parents=True)
    core.mkdir()
    point_names = (
        settings.points_200m_pattern, settings.points_1000m_pattern,
        settings.points_200m_dropped_pattern, settings.points_1000m_dropped_pattern,
    )
    for directory, marker_name in (
        (national_dir, ".national_points.checkpoint.json"),
        (core, settings.checkpoint_pattern),
    ):
        point_files = [directory / name for name in point_names]
        for path in point_files:
            pq.write_table(pa.table({"cell_id": [1], "core": [True]}), path)
        write_point_checkpoint(directory / marker_name, "points", point_files)
        transit_file = directory / "transit_points_1000m.parquet"
        pq.write_table(pa.table({"cell_id": [2], "core": [True]}), transit_file)
        transit_marker = (
            ".national_transit_points.checkpoint.json"
            if directory == national_dir else ".transit_points.checkpoint.json"
        )
        write_point_checkpoint(directory / transit_marker, "transit", [transit_file])
    (tmp_path / "contours.parquet").touch()
    monkeypatch.setattr(national_graphs, "load_manifest", lambda _: [])
    monkeypatch.setattr(
        national_graphs, "load_nature_config",
        lambda _: SimpleNamespace(contours_source="test"),
    )
    monkeypatch.setattr(
        national_graphs, "_find_source",
        lambda *_: SimpleNamespace(local_path="contours.parquet"),
    )
    monkeypatch.setattr(national_graphs, "_create_boundary", lambda *_: None)
    monkeypatch.setattr(
        national_graphs.gridgraph, "_build_point_pilot_halo", lambda *_: None
    )
    monkeypatch.setattr(
        national_graphs, "_clip_points",
        lambda _con, source, output, _resolution, *, own: shutil.copyfile(
            source, output
        ),
    )
    monkeypatch.setattr(
        national_graphs, "_merge_points",
        lambda _con, points, _transit, output: shutil.copyfile(points, output),
    )
    monkeypatch.setattr(national_graphs.graph_build, "main", lambda _args: 0)
    assert national_graphs.run(state, root=tmp_path, repo_root=tmp_path)["status"] \
        == "written"

    def write_stage(marker, outputs, fingerprint):
        for path in outputs:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"cap45 output")
        write_point_checkpoint(marker, fingerprint, outputs)

    def trunk_links(state, area, *, root, **kwargs):
        base = root / pilot.paths["base"] / "network" / str(state) / area
        outputs = (
            base / settings.trunk_links_pattern,
            base / settings.trunk_nodes_pattern,
        )
        write_stage(
            base / settings.trunk_checkpoint_pattern, outputs, "trunk"
        )
        return SimpleNamespace(status="written")

    def car_edges(state, area, *, root, **kwargs):
        base = root / pilot.paths["base"] / "network" / str(state) / area
        interim = root / pilot.paths["interim"] / "network" / str(state) / area
        outputs = (
            base / settings.car_grid_edges_pattern,
            base / settings.car_grid_splits_pattern,
            base / settings.car_grid_unreached_pattern,
        )
        write_stage(
            interim / settings.car_grid_checkpoint_pattern, outputs, "grid"
        )
        return {"status": "written"}

    def connectors(state, area, *, variant, root, **kwargs):
        base = root / pilot.paths["base"] / "network" / str(state) / area
        interim = root / pilot.paths["interim"] / "network" / str(state) / area
        if variant == "own_cell":
            outputs = (
                base / settings.trunk_connectors_pattern,
                base / settings.trunk_connector_unreached_pattern,
                base / settings.trunk_bridges_pattern,
            )
            marker = interim / settings.trunk_connector_checkpoint_pattern
        else:
            outputs = (
                base / settings.trunk_connectors_block5_transit_pattern,
                base / settings.trunk_connector_unreached_block5_transit_pattern,
            )
            marker = (
                interim / settings.trunk_connector_checkpoint_block5_transit_pattern
            )
        write_stage(marker, outputs, variant)
        return "written", tmp_path

    def combined(state, area, *, root, **kwargs):
        base = root / pilot.paths["base"] / "network" / str(state) / area
        interim = root / pilot.paths["interim"] / "network" / str(state) / area
        outputs = (
            base / "graph" / settings.combined_car_graph_block5_transit_pattern,
            base / settings.combined_car_nodes_block5_transit_pattern,
            base / settings.combined_car_outside_block5_transit_pattern,
            base / settings.combined_car_before_bridges_outside_block5_transit_pattern,
        )
        fingerprint = cap45_pipeline._combined_fingerprint(
            root, state, base, settings
        )
        write_stage(
            interim / settings.combined_car_checkpoint_block5_transit_pattern,
            outputs,
            fingerprint,
        )
        return "written", tmp_path

    monkeypatch.setattr(cap45_pipeline, "run_trunk_links", trunk_links)
    monkeypatch.setattr(cap45_pipeline, "run_car_edges", car_edges)
    monkeypatch.setattr(cap45_pipeline, "run_trunk_connectors", connectors)
    monkeypatch.setattr(cap45_pipeline, "run_combined_car", combined)
    monkeypatch.setattr(
        cap45_pipeline, "correct_checkpoint_roundoff", lambda *args: False
    )
    monkeypatch.setattr(
        cap45_pipeline, "check_reduced_speeds", lambda *args, **kwargs: 1
    )
    monkeypatch.setattr(
        national_car_trunk,
        "_prepare_car_edges",
        lambda *args, **kwargs: (
            None,
            pa.table({"edge_key": pa.array([], type=pa.string())}),
            pa.table({"node_id": pa.array([], type=pa.int64())}),
        ),
    )
    return tmp_path, pilot, state, resolve_area("d33", tmp_path)


@pytest.mark.parametrize(
    ("area", "core_only"),
    [("pilot", False), ("national", True)],
)
def test_scenario_layers_run_in_order_and_validate_each_checkpoint(
    tmp_path, monkeypatch, area, core_only
):
    settings = _settings()
    monkeypatch.setattr(
        cap45_pipeline,
        "load_pilot_config",
        lambda _: SimpleNamespace(
            years=[2021], paths={"base": "base", "interim": "interim"},
            department="33",
        ),
    )
    monkeypatch.setattr(
        cap45_pipeline,
        "load_network_config",
        lambda _: SimpleNamespace(
            states={2021: "state"},
            gridgraph=settings,
            national_car_periods=("am",),
        ),
    )
    events = []
    monkeypatch.setattr(
        cap45_pipeline,
        "run_trunk_links",
        lambda *a, **k: events.append(
            ("links", k.get("core_only", False))
        ) or SimpleNamespace(status="written"),
    )
    monkeypatch.setattr(
        cap45_pipeline,
        "run_car_edges",
        lambda *a, **k: events.append(
            ("grid", k.get("core_only", False))
        ) or {"status": "skipped"},
    )
    monkeypatch.setattr(
        cap45_pipeline,
        "cleanup_grid_parts",
        lambda state, area, mode, **kwargs: events.append(("cleanup", mode)),
    )
    monkeypatch.setattr(
        cap45_pipeline,
        "cleanup_national_split_inputs",
        lambda state, **kwargs: events.append(("cleanup", "split")),
    )
    monkeypatch.setattr(
        cap45_pipeline,
        "_prepare_national_trunk_parts",
        lambda root, state: events.append(("trunk parts", state)),
    )
    monkeypatch.setattr(
        cap45_pipeline,
        "run_trunk_connectors",
        lambda *a, **k: events.append(
            (k["variant"], k.get("core_only", False))
        ) or ("written", tmp_path),
    )
    monkeypatch.setattr(
        cap45_pipeline,
        "run_combined_car",
        lambda state, area, **kwargs: (
            events.append(("combined", area)) or ("written", tmp_path)
        ),
    )
    monkeypatch.setattr(
        cap45_pipeline,
        "correct_checkpoint_roundoff",
        lambda marker, *a: events.append(marker.name) or False,
    )
    monkeypatch.setattr(cap45_pipeline, "check_reduced_speeds", lambda *a, **k: 1)
    monkeypatch.setattr(
        cap45_pipeline, "_layer_snapshot", lambda *a, **k: "snapshot"
    )
    monkeypatch.setattr(
        cap45_pipeline,
        "_national_split_input_fingerprint",
        lambda *a, **k: "split-inputs",
    )
    result = cap45_pipeline.run_pilot_layers(
        2021, root=tmp_path, scenario="cap45", speed_kmh=45.0, area=area
    )
    expected_events = [
        ("links", core_only),
        ".trunk.json",
        ("grid", core_only),
        ("cleanup", "car"),
        ".grid.json",
        ("own_cell", core_only),
        ".own.json",
        ("block5_transit", core_only),
        ".transit.json",
        ("combined", "scenario=cap45"),
        ".combined.json",
    ]
    if area == "national":
        expected_events.append(("trunk parts", 2021))
        expected_events.append(("cleanup", "split"))
    assert events == expected_events
    assert result["summary"].is_file()
    assert "car grid: skipped" in result["summary"].read_text(encoding="utf-8")


def test_cap45_completion_guard_requires_summary_and_matching_graph(
    tmp_path, monkeypatch
):
    settings = _settings()
    pilot = SimpleNamespace(paths={"base": "base", "interim": "interim"})
    monkeypatch.setattr(cap45_pipeline, "load_pilot_config", lambda _: pilot)
    monkeypatch.setattr(
        cap45_pipeline,
        "load_network_config",
        lambda _: SimpleNamespace(
            gridgraph=settings, national_car_periods=("am",)
        ),
    )
    files = SimpleNamespace(
        checkpoint="prepare.json",
        edges="edges",
        edge_costs="costs",
        car_costs="car",
        split_edges="split_edges",
        split_edge_costs="split_costs",
        car_local_graph="graph/local.npz",
    )
    monkeypatch.setattr(
        cap45_pipeline, "_load_cap45_config", lambda _: SimpleNamespace(files=files)
    )
    monkeypatch.setattr(cap45_pipeline, "_combined_fingerprint", lambda *a: "combined")
    base = tmp_path / "base" / "network" / "2021" / "scenario=cap45"
    interim = tmp_path / "interim" / "network" / "2021" / "scenario=cap45"
    stages = cap45_pipeline._stage_files(base, interim, settings)
    from mobgrid.layers.gridgraph import write_point_checkpoint

    for name, (marker, *outputs) in stages.items():
        for path in outputs:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"valid")
        write_point_checkpoint(
            marker, "combined" if name == "combined" else name, outputs
        )
    for relative in (
        files.checkpoint,
        files.edges,
        files.edge_costs,
        files.car_costs,
        files.split_edges,
        files.split_edge_costs,
        files.car_local_graph,
        "am.parquet",
        "points.parquet",
    ):
        path = base / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"input")
    for name in ("cap45.yaml", "pilot.yaml", "network.yaml", "energy.yaml"):
        path = tmp_path / "config" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("config", encoding="utf-8")
    summary = tmp_path / "logs" / "2026-12-19_cap45_layers_2021_summary.md"
    summary.parent.mkdir()
    summary.write_text("- Status: complete\n", encoding="utf-8")
    marker = interim / cap45_pipeline._LAYER_MARKER
    with pytest.raises(ValueError, match="incomplete or stale"):
        cap45_pipeline.validate_cap45_layers(tmp_path, 2021, "pilot")
    marker.write_text(
        json.dumps({"state": 2021, "status": "building", "summary": summary.name}),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="incomplete or stale"):
        cap45_pipeline.validate_cap45_layers(tmp_path, 2021, "pilot")
    snapshot = cap45_pipeline._layer_snapshot(
        tmp_path, 2021, base, interim, settings, summary, "pilot"
    )
    marker.write_text(
        json.dumps(
            {
                "state": 2021,
                "status": "complete",
                "summary": summary.name,
                "stages": {name: "complete" for name in stages},
                "stale_products": [],
                "fingerprint": snapshot,
            }
        ),
        encoding="utf-8",
    )
    cap45_pipeline.validate_cap45_layers(tmp_path, 2021, "pilot")
    combined_marker, *combined_outputs = stages["combined"]
    write_point_checkpoint(combined_marker, "baseline", combined_outputs)
    with pytest.raises(ValueError, match="combined checkpoint"):
        cap45_pipeline._layer_snapshot(
            tmp_path, 2021, base, interim, settings, summary, "pilot"
        )
    write_point_checkpoint(combined_marker, "combined", combined_outputs)
    summary.write_text("- Status: failed\n", encoding="utf-8")
    with pytest.raises(ValueError, match="incomplete or stale"):
        cap45_pipeline.validate_cap45_layers(tmp_path, 2021, "pilot")
    summary.write_text("- Status: complete\n", encoding="utf-8")
    stages["combined"][1].write_bytes(b"baseline graph")
    with pytest.raises(ValueError, match="incomplete or stale"):
        cap45_pipeline.validate_cap45_layers(tmp_path, 2021, "pilot")


def test_complete_national_cap45_skips_and_cleans_without_split_inputs(
    tmp_path, monkeypatch
):
    settings = _settings()
    monkeypatch.setattr(
        cap45_pipeline,
        "load_pilot_config",
        lambda _: SimpleNamespace(
            years=[2021], paths={"base": "base", "interim": "interim"},
            department="33",
        ),
    )
    monkeypatch.setattr(
        cap45_pipeline,
        "load_network_config",
        lambda _: SimpleNamespace(
            states={2021: "state"},
            gridgraph=settings,
            national_car_periods=("am",),
        ),
    )
    monkeypatch.setattr(cap45_pipeline, "validate_cap45_layers", lambda *a, **k: None)
    cleanups = []
    monkeypatch.setattr(
        cap45_pipeline,
        "cleanup_grid_parts",
        lambda *a, **k: cleanups.append("grid"),
    )
    monkeypatch.setattr(
        cap45_pipeline,
        "cleanup_national_split_inputs",
        lambda *a, **k: cleanups.append("split"),
    )
    monkeypatch.setattr(
        cap45_pipeline,
        "_prepare_national_trunk_parts",
        lambda root, state: cleanups.append("trunk parts"),
    )
    interim = tmp_path / "interim" / "network" / "2021" / "scenario=cap45"
    interim.mkdir(parents=True)
    (interim / cap45_pipeline._LAYER_MARKER).write_text(
        json.dumps({"status": "complete", "summary": "done_summary.md"}),
        encoding="utf-8",
    )

    result = cap45_pipeline.run_pilot_layers(
        2021, root=tmp_path, scenario="cap45", speed_kmh=45.0, area="national"
    )

    assert result == {
        "status": "skipped",
        "summary": tmp_path / "logs" / "done_summary.md",
    }
    assert cleanups == ["grid", "trunk parts", "split"]


def test_national_completion_reuses_runner_after_real_part_creation(
    tmp_path, monkeypatch
):
    root, pilot, state, spec = _national_completion_fixture(tmp_path, monkeypatch)
    result = cap45_pipeline.run_pilot_layers(
        state, root=root, scenario="cap45", speed_kmh=45.0, area="national"
    )
    assert result["status"] == "complete"
    cap45_pipeline.validate_cap45_layers(root, state, area="national")

    base = root / pilot.paths["base"] / "network" / str(state)
    assert not any(
        (base / area / "_split" / name).exists()
        for area in ("national", "scenario=cap45")
        for name in (
            "edges.parquet", "edge_costs.parquet", "nodes_car.parquet",
            "nodes_bike.parquet", "nodes_foot.parquet",
        )
    )
    for scenario in ("baseline", "cap45"):
        outputs = national_car_trunk._area_part_paths(root, state, scenario)
        assert all(path.is_file() for path in outputs)
        assert outputs[2].with_name(".trunk_part_clean.checkpoint.json").is_file()

    monkeypatch.setattr(national, "prepare_area", lambda _spec, _repo: root)
    steps = national.build_steps(
        [state], ["graphs", "grids", "trunk", "connectors", "cap45"], None
    )
    calls = []
    runner_result = national.run_area(
        spec, root, steps, runner=lambda command, *_: calls.append(command) or 0
    )
    assert all(item.status == "reused" for item in runner_result.steps.values())
    assert calls == []


def test_changed_core_points_after_cleanup_preserves_network_chain(
    tmp_path, monkeypatch
):
    root, pilot, state, spec = _national_completion_fixture(tmp_path, monkeypatch)
    cap45_pipeline.run_pilot_layers(
        state, root=root, scenario="cap45", speed_kmh=45.0, area="national"
    )
    settings = load_network_config(root / "config" / "network.yaml").gridgraph
    core = root / pilot.paths["base"] / "network" / str(state) / "national" / "core"
    point_files = [
        core / name
        for name in (
            settings.points_200m_pattern, settings.points_1000m_pattern,
            settings.points_200m_dropped_pattern, settings.points_1000m_dropped_pattern,
        )
    ]
    pq.write_table(pa.table({"cell_id": [1, 3], "core": [True, True]}), point_files[1])
    write_point_checkpoint(core / settings.checkpoint_pattern, "changed", point_files)
    assert national._cap45_layer_snapshot_current(root, state)
    assert not national._graph_checkpoint_current(root, root, state)
    marker = (
        root / pilot.paths["interim"] / "network" / str(state) / "scenario=cap45"
        / cap45_pipeline._LAYER_MARKER
    )
    monkeypatch.setattr(national, "prepare_area", lambda _spec, _repo: root)
    steps = national.build_steps(
        [state], ["graphs", "grids", "trunk", "connectors", "cap45"], None
    )
    calls = []
    before = marker.read_bytes()
    with pytest.raises(ValueError, match="stale or unavailable graph inputs"):
        national.run_area(
            spec, root, steps, runner=lambda command, *_: calls.append(command) or 0
        )
    assert not calls
    assert marker.read_bytes() == before


def test_national_completion_recovers_after_record_before_parts(
    tmp_path, monkeypatch
):
    root, pilot, state, spec = _national_completion_fixture(tmp_path, monkeypatch)
    prepare_parts = cap45_pipeline._prepare_national_trunk_parts

    def interrupt_after_record(*_args):
        raise RuntimeError("simulated interruption after cap45 record")

    monkeypatch.setattr(
        cap45_pipeline, "_prepare_national_trunk_parts", interrupt_after_record
    )
    with pytest.raises(RuntimeError, match="after cap45 record"):
        cap45_pipeline.run_pilot_layers(
            state, root=root, scenario="cap45", speed_kmh=45.0, area="national"
        )
    cap45_pipeline.validate_cap45_layers(root, state, area="national")
    base = root / pilot.paths["base"] / "network" / str(state)
    assert (base / "national" / "_split" / "edges.parquet").is_file()
    for scenario in ("baseline", "cap45"):
        outputs = national_car_trunk._area_part_paths(root, state, scenario)
        assert not outputs[2].exists()

    monkeypatch.setattr(
        cap45_pipeline, "_prepare_national_trunk_parts", prepare_parts
    )
    monkeypatch.setattr(national, "prepare_area", lambda _spec, _repo: root)
    steps = national.build_steps(
        [state], ["graphs", "grids", "trunk", "connectors", "cap45"], None
    )
    calls = []

    def resume_cap45(command, cwd, _log):
        calls.append(command)
        assert command[2] == "mobgrid.layers.cap45_pipeline"
        result = cap45_pipeline.run_pilot_layers(
            state, root=cwd, scenario="cap45", speed_kmh=45.0, area="national"
        )
        assert result["status"] == "skipped"
        return 0

    runner_result = national.run_area(
        spec, root, steps, runner=resume_cap45
    )
    assert all(item.status == "reused" for item in runner_result.steps.values())
    assert len(calls) == 1
    assert calls[0][2] == "mobgrid.layers.cap45_pipeline"
    assert not (base / "national" / "_split" / "edges.parquet").exists()
    for scenario in ("baseline", "cap45"):
        outputs = national_car_trunk._area_part_paths(root, state, scenario)
        assert all(path.is_file() for path in outputs)
        assert outputs[2].with_name(".trunk_part_clean.checkpoint.json").is_file()


def test_national_split_provenance_survives_cleanup(tmp_path, monkeypatch):
    files = SimpleNamespace(
        split_edges="_split/edges.parquet",
        split_edge_costs="_split/edge_costs.parquet",
    )
    monkeypatch.setattr(
        cap45_pipeline,
        "load_pilot_config",
        lambda _: SimpleNamespace(paths={"base": "data/base"}),
    )
    monkeypatch.setattr(
        cap45_pipeline, "_load_cap45_config", lambda _: SimpleNamespace(files=files)
    )
    state_root = tmp_path / "data" / "base" / "network" / "2021"
    split_files = [
        state_root / area / name
        for area in ("national", "scenario=cap45")
        for name in (
            files.split_edges,
            files.split_edge_costs,
            "_split/nodes_car.parquet",
            "_split/nodes_bike.parquet",
            "_split/nodes_foot.parquet",
        )
    ]
    for path in split_files:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"split input")

    fingerprint = cap45_pipeline._national_split_input_fingerprint(
        tmp_path, 2021
    )
    assert cap45_pipeline._national_split_input_fingerprint(
        tmp_path, 2021, fingerprint
    ) == fingerprint
    with pytest.raises(ValueError, match="changed"):
        cap45_pipeline._national_split_input_fingerprint(
            tmp_path, 2021, "stale"
        )

    for path in split_files:
        path.unlink()
    assert cap45_pipeline._national_split_input_fingerprint(
        tmp_path, 2021, fingerprint
    ) == fingerprint
    split_files[0].write_bytes(b"partial")
    with pytest.raises(ValueError, match="incomplete or missing"):
        cap45_pipeline._national_split_input_fingerprint(
            tmp_path, 2021, fingerprint
        )


def test_scenario_layers_reject_baseline_area(tmp_path):
    with pytest.raises(ValueError, match="cap45"):
        cap45_pipeline.run_pilot_layers(
            2021, root=tmp_path, scenario="baseline", speed_kmh=45.0
        )


def test_scenario_layers_report_stage_failure(tmp_path, monkeypatch):
    settings = _settings()
    monkeypatch.setattr(
        cap45_pipeline,
        "load_pilot_config",
        lambda _: SimpleNamespace(
            years=[2021], paths={"base": "base", "interim": "interim"}
        ),
    )
    monkeypatch.setattr(
        cap45_pipeline,
        "load_network_config",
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
        cap45_pipeline,
        "prepare_cap45",
        lambda state, **kwargs: events.append(("prepare", state, kwargs)),
    )
    monkeypatch.setattr(
        cap45_pipeline,
        "_load_cap45_config",
        lambda path: SimpleNamespace(scenario_area="scenario=cap45", speed_kmh=45.0),
    )
    monkeypatch.setattr(
        cap45_pipeline,
        "run_pilot_layers",
        lambda state, **kwargs: (
            events.append(("layers", state, kwargs))
            or {"status": "complete", "summary": tmp_path / "summary.md"}
        ),
    )
    assert cap45_pipeline.main(["--state", "2021", "--root", str(tmp_path)]) == 0
    assert events[0] == (
        "prepare", 2021, {"root": tmp_path.resolve(), "source_area": None}
    )
    assert events[1] == (
        "layers",
        2021,
        {
            "root": tmp_path.resolve(),
            "scenario": "cap45",
            "speed_kmh": 45.0,
            "area": "pilot",
        },
    )


def test_pipeline_command_uses_national_area_inputs(tmp_path, monkeypatch):
    events = []
    monkeypatch.setattr(
        cap45_pipeline,
        "prepare_cap45",
        lambda state, **kwargs: events.append(("prepare", state, kwargs)),
    )
    monkeypatch.setattr(
        cap45_pipeline,
        "_load_cap45_config",
        lambda path: SimpleNamespace(scenario_area="scenario=cap45", speed_kmh=45.0),
    )
    monkeypatch.setattr(
        cap45_pipeline,
        "run_pilot_layers",
        lambda state, **kwargs: (
            events.append(("layers", state, kwargs))
            or {"status": "complete", "summary": tmp_path / "summary.md"}
        ),
    )
    assert cap45_pipeline.main([
        "--state", "2021", "--area", "national", "--root", str(tmp_path)
    ]) == 0
    assert events[0] == (
        "prepare",
        2021,
        {"root": tmp_path.resolve(), "source_area": "national"},
    )
    assert events[1][0:2] == ("layers", 2021)
    assert events[1][2]["area"] == "national"
