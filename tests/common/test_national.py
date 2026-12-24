import shutil
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event

import pytest
import yaml
from common import national
from common.areas import resolve_area


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "resources.yaml").write_text(
        Path("config/resources.yaml").read_text(encoding="utf-8"), encoding="utf-8"
    )
    (tmp_path / "config" / "resources_network.yaml").write_text(
        Path("config/resources_network.yaml").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    (tmp_path / "config" / "pilot.yaml").write_text(
        yaml.safe_dump(
            {
                "department": "33",
                "halo_km": 50,
                "years": [2021, 2023],
                "paths": {
                    k: f"data/{k}"
                    for k in ("raw", "interim", "base", "derived", "results")
                },
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / "data" / "raw").mkdir(parents=True)
    return tmp_path


def _names(steps):
    return [step.key for step in steps]


def test_jobs_comparison_runs_checkpointed_key_prerequisites() -> None:
    commands = national._jobs_comparison_commands(2021, Path("national"))
    assert [command[2] for command in commands[:5]] == [
        "landgrid.jobs.osm_public", "landgrid.jobs.controls",
        "landgrid.jobs.ff_premises", "landgrid.jobs.agriculture",
        "landgrid.jobs.public_sites",
    ]
    assert commands[5][2] == "landgrid.jobs.national_keys"


def test_build_steps_order_and_social_stage():
    steps = national.build_steps(
        [2023, 2021], ["social", "origins", "jobs"], Path("/n")
    )
    assert _names(steps) == [
        "origins_2021", "origins_2023", "jobs_2021", "social_2021",
        "jobs_2023", "social_2023",
    ]
    jobs = next(step for step in steps if step.key == "jobs_2023")
    assert "--national-dir" in jobs.commands[0]
    assert jobs.commands[0][jobs.commands[0].index("--year") + 1] == "2024"
    public = next(c for c in jobs.commands if "landgrid.jobs.public_sites" in c)
    assert "--national-dir" in public
    assert public[public.index("--national-dir") + 1] == str(Path("/n"))
    with pytest.raises(ValueError):
        national.build_steps([2021], ["bogus"], None)


def test_costs_stage_follows_radar_and_rechecks_its_checkpoint(repo, monkeypatch):
    steps = national.build_steps([2021], ["elevation", "radar", "costs"], None)
    assert _names(steps) == ["elevation_2021", "radar_2021", "costs_2021"]
    assert steps[-1].commands[0][2] == "mobgrid.osm.costs"
    assert national._DEPENDS["costs"] == ("radar",)

    spec = resolve_area("d90", repo)
    calls = []
    monkeypatch.setattr(national, "_radar_marker_current", lambda *args: True)

    def run(command, cwd, log):
        calls.append(command[2])
        return 0

    national.run_area(spec, repo, steps, runner=run)
    calls.clear()
    result = national.run_area(spec, repo, steps, runner=run)
    assert result.steps["elevation_2021"].status == "reused"
    assert result.steps["radar_2021"].status == "reused"
    assert calls == ["mobgrid.osm.costs"]
    monkeypatch.setattr(national, "_radar_marker_current", lambda *args: False)
    calls.clear()
    result = national.run_area(spec, repo, steps, runner=run)
    assert result.steps["radar_2021"].status == "done"
    assert calls == ["mobgrid.osm.national_radar_area", "mobgrid.osm.costs"]
    result = national.run_area(
        spec, repo, steps,
        runner=lambda command, cwd, log: int(command[2] == "mobgrid.osm.costs"),
    )
    assert result.steps["costs_2021"].status == "failed"
    assert not national._marker(national.prepare_area(spec, repo), steps[-1]).exists()
    result = national.run_area(
        spec, repo, steps, force=True,
        runner=lambda command, cwd, log: int(
            command[2] == "mobgrid.osm.national_radar_area"
        ),
    )
    assert result.steps["radar_2021"].status == "failed"
    assert result.steps["costs_2021"].status == "skipped"


def test_core_points_stage_is_additive_and_rechecks_checkpoint(repo):
    steps = national.build_steps([2021], ["road_edges", "points"], None)
    assert _names(steps) == ["road_edges_2021", "points_2021"]
    assert steps[-1].commands[0][2:] == (
        "mobgrid.layers.gridgraph", "points", "--state", "2021",
        "--area", "national", "--core-only", "--repo-root", "{repo_root}",
    )
    spec = resolve_area("d90", repo)
    calls = []

    def run(command, cwd, log):
        calls.append(command[2])
        return 0

    national.run_area(spec, repo, steps, runner=run)
    calls.clear()
    national.run_area(spec, repo, steps, runner=run)
    assert calls == ["mobgrid.layers.gridgraph"]


def test_core_grids_stage_runs_both_modes_and_rechecks(repo):
    steps = national.build_steps([2021], ["grids"], None)
    assert _names(steps) == ["grids_2021"]
    commands = steps[0].commands
    assert [command[2] for command in commands] == [
        "mobgrid.layers.gridgraph", "mobgrid.layers.grid_parts",
        "mobgrid.layers.gridgraph", "mobgrid.layers.grid_parts",
    ]
    assert [commands[index][3] for index in (0, 2)] == [
        "car-edges", "bike-edges"
    ]
    assert [commands[index][commands[index].index("--mode") + 1]
            for index in (1, 3)] == ["car", "bike"]
    assert all("--core-only" in commands[index] for index in (0, 2))
    spec = resolve_area("d90", repo)
    calls = []

    def run(command, cwd, log):
        calls.append(command[2:4])
        return 0

    national.run_area(spec, repo, steps, runner=run)
    calls.clear()
    national.run_area(spec, repo, steps, runner=run)
    assert calls == [
        ("mobgrid.layers.gridgraph", "car-edges"),
        ("mobgrid.layers.grid_parts", "--state"),
        ("mobgrid.layers.gridgraph", "bike-edges"),
        ("mobgrid.layers.grid_parts", "--state"),
    ]


def test_graph_stage_uses_national_point_preparation(repo):
    steps = national.build_steps([2021], ["graphs", "grids"], None)
    assert _names(steps) == ["graphs_2021", "grids_2021"]
    assert steps[0].commands[0][2] == "mobgrid.layers.national_graphs"
    assert national._DEPENDS["grids"] == ("graphs",)


def test_transit_stage_precedes_graphs_and_rechecks(repo):
    steps = national.build_steps([2021], ["points", "transit_points", "graphs"], None)
    assert _names(steps) == ["points_2021", "transit_points_2021", "graphs_2021"]
    assert steps[1].commands[0][2] == "mobgrid.layers.national_transit"
    assert "transit_points" in national._DEPENDS["graphs"]
    calls = []
    spec = resolve_area("d90", repo)
    national.run_area(
        spec, repo, steps, runner=lambda c, cwd, log: calls.append(c) or 0
    )
    calls.clear()
    national.run_area(
        spec, repo, steps, runner=lambda c, cwd, log: calls.append(c) or 0
    )
    assert any(c[2] == "mobgrid.layers.national_transit" for c in calls)


def test_trunk_stages_run_core_ramps_and_bridges():
    steps = national.build_steps([2021], ["trunk", "connectors"], None)
    assert _names(steps) == ["trunk_2021", "connectors_2021"]
    assert steps[0].commands[0][3] == "links"
    commands = steps[1].commands
    assert len(commands) == 2
    assert all("--core-only" in command for command in commands)
    assert [command[command.index("--variant") + 1] for command in commands] == [
        "own_cell", "block5"
    ]


def test_atlas_stage_runs_area_walk_and_bike_and_rechecks(repo):
    steps = national.build_steps([2021], ["atlas"], None)
    assert _names(steps) == ["atlas_2021"]
    assert national._DEPENDS["atlas"] == ("graphs", "grids")
    commands = steps[0].commands
    assert len(commands) == 2
    assert [command[command.index("--mode") + 1] for command in commands] == [
        "walk", "bike"
    ]
    assert all(command[2] == "mobgrid.od.national_atlas" for command in commands)
    spec = resolve_area("d90", repo)
    calls = []

    def run(command, cwd, log):
        calls.append(command[command.index("--mode") + 1])
        return 0

    national.run_area(spec, repo, steps, runner=run)
    calls.clear()
    national.run_area(spec, repo, steps, runner=run)
    assert calls == ["walk", "bike"]


def test_non_osm_stages_do_not_require_national_tables(repo, monkeypatch):
    seen = []

    def fake_run_all(areas, states, stages, **kwargs):
        seen.extend(national.build_steps(states, stages, kwargs["national_dir"]))
        return [], seen

    monkeypatch.setattr(national, "run_all", fake_run_all)
    assert national.main([
        "run", "--repo-root", str(repo), "--areas", "d90", "--states", "2021",
        "--stages", "origins,services,social",
    ]) == 0
    assert _names(seen) == ["origins_2021", "services_2021", "social_2021"]


def test_jobs_stage_requires_national_commune_targets(repo, capsys):
    shutil.copyfile(Path("config/jobs.yaml"), repo / "config/jobs.yaml")
    config = yaml.safe_load(
        (repo / "config/jobs.yaml").read_text(encoding="utf-8")
    )
    choice_path = (
        repo / config["report"]["national_directory"]
        / config["market"]["choice_file"]
    )
    choice_path.parent.mkdir(parents=True, exist_ok=True)
    choice_path.write_text(
        '{"scope":"national_core_communes"}', encoding="utf-8"
    )
    national_dir = repo / config["report"]["national_directory"]
    national_dir.mkdir(parents=True, exist_ok=True)
    for kind in ("commune", "epci"):
        (national_dir / config["report"][f"{kind}_pattern"].format(year=2021)).touch()

    assert national.main([
        "run", "--repo-root", str(repo), "--areas", "d90", "--states", "2021",
        "--stages", "jobs",
    ]) == 2
    assert "choose-jobs" in capsys.readouterr().err


def test_run_area_resumes_and_isolates_failures(repo):
    steps = national.build_steps([2021], ["origins", "services", "nature"], None)
    calls = []

    def runner(command, cwd, log):
        calls.append((cwd.name, command[2]))
        return 1 if command[2] == "landgrid.services" else 0

    spec = resolve_area("d90", repo)
    first = national.run_area(spec, repo, steps, runner=runner)
    assert {k: v.status for k, v in first.steps.items()} == {
        "origins_2021": "done", "services_2021": "failed", "nature_2021": "done",
    }
    calls.clear()

    def successful(command, cwd, log):
        calls.append((cwd.name, command[2]))
        return 0

    second = national.run_area(spec, repo, steps, runner=successful)
    assert second.steps["origins_2021"].status == "reused"
    assert second.steps["services_2021"].status == "done"
    assert second.steps["nature_2021"].status == "reused"
    assert calls == [("d90", "landgrid.services")]
    calls.clear()
    third = national.run_area(spec, repo, steps, runner=successful)
    assert all(step.status == "reused" for step in third.steps.values())
    assert not calls


@pytest.mark.parametrize("failure_code", [1, 3221225477, 3221226505])
def test_road_chain_reruns_failed_and_unstarted_stages(repo, failure_code):
    steps = national.build_steps(
        [2021, 2023], ["road_clip", "road_edges", "elevation"], None,
    )
    spec = resolve_area("d90", repo)

    def failing(command, cwd, log):
        if (
            command[2] == "mobgrid.osm.edges"
            and command[command.index("--state") + 1] == "2021"
        ):
            return failure_code
        return 0

    first = national.run_area(spec, repo, steps, runner=failing)
    assert first.steps["road_edges_2021"].status == "failed"
    assert first.steps["elevation_2021"].status == "skipped"
    assert first.steps["elevation_2023"].status == "done"
    calls = []
    second = national.run_area(
        spec, repo, steps,
        runner=lambda command, cwd, log: calls.append(command[2]) or 0,
    )
    assert calls == [
        "mobgrid.osm.edges", "mobgrid.osm.unpack_bdalti", "mobgrid.osm.elevation",
    ]
    assert second.steps["road_clip_2021"].status == "reused"
    assert second.steps["road_edges_2021"].status == "done"
    assert second.steps["elevation_2021"].status == "done"
    assert all(
        second.steps[f"{stage}_2023"].status == "reused"
        for stage in ("road_clip", "road_edges", "elevation")
    )


def test_missing_nature_marker_runs_only_missing_state(repo):
    steps = national.build_steps([2021, 2023], ["nature"], None)
    spec = resolve_area("d48", repo)
    national.run_area(spec, repo, steps, runner=lambda *args: 0)
    root = national.prepare_area(spec, repo)
    national._marker(root, steps[0]).unlink()
    calls = []
    result = national.run_area(
        spec, repo, steps,
        runner=lambda command, cwd, log: calls.append(command) or 0,
    )
    assert len(calls) == 1
    assert calls[0][calls[0].index("--year") + 1] == "2021"
    assert result.steps["nature_2021"].status == "done"
    assert result.steps["nature_2023"].status == "reused"


def test_failed_origins_skip_dependents(repo):
    steps = national.build_steps([2021], ["origins", "services"], None)
    result = national.run_area(
        resolve_area("d48", repo), repo, steps, runner=lambda *a: 1
    )
    assert [s.status for s in result.steps.values()] == ["failed", "skipped"]
    table = national.summary_table([result], steps)
    assert "| d48 | failed" in table and "Failures:" in table


def test_failed_social_skips_destinations(repo):
    steps = national.build_steps([2021], ["social", "destinations"], None)
    result = national.run_area(
        resolve_area("d48", repo), repo, steps, runner=lambda *a: 1
    )
    assert [s.status for s in result.steps.values()] == ["failed", "skipped"]


def test_road_clip_runner_passes_repo_and_area(repo):
    steps = national.build_steps([2021, 2023], ["road_clip"], None)
    calls = []

    def runner(command, cwd, log):
        calls.append(command)
        return 0

    result = national.run_area(resolve_area("d48", repo), repo, steps, runner=runner)
    assert [step.status for step in result.steps.values()] == ["done", "done"]
    assert all(command[2] == "mobgrid.osm.national_roads" for command in calls)
    assert all(command[command.index("--area") + 1] == "d48" for command in calls)
    assert all(Path(command[command.index("--root") + 1]) == repo for command in calls)
    assert all("--worker" in command for command in calls)


def test_network_and_elevation_stages_follow_clipping():
    steps = national.build_steps(
        [2021], ["road_clip", "road_edges", "elevation"], None
    )
    assert _names(steps) == ["road_clip_2021", "road_edges_2021", "elevation_2021"]
    edge_command = steps[1].commands[0]
    assert edge_command[2] == "mobgrid.osm.edges"
    assert edge_command[edge_command.index("--input-area") + 1] == "national_roads"
    assert [command[2] for command in steps[2].commands] == [
        "mobgrid.osm.unpack_bdalti", "mobgrid.osm.elevation",
    ]
    assert steps[2].commands[1][-2:] == ("--ways-area", "national_roads")


def test_cap45_runner_stage_follows_all_baseline_network_layers():
    steps = national.build_steps(
        [2021],
        ["costs", "graphs", "grids", "trunk", "connectors", "cap45"],
        None,
    )
    assert _names(steps) == [
        "costs_2021", "graphs_2021", "grids_2021", "trunk_2021",
        "connectors_2021", "cap45_2021",
    ]
    command = steps[-1].commands[0]
    assert command[2] == "mobgrid.layers.cap45_pipeline"
    assert command[command.index("--area") + 1] == "national"
    assert set(national._DEPENDS["cap45"]) == {
        "costs", "graphs", "grids", "trunk", "connectors",
    }


def test_finished_cap45_chain_is_reused_without_running_area_stages(repo, monkeypatch):
    steps = national.build_steps(
        [2021], ["graphs", "grids", "trunk", "connectors", "cap45"], None
    )
    checked_snapshot = []
    checked_clean = []
    calls = []
    monkeypatch.setattr(
        national, "_cap45_layer_snapshot_current",
        lambda root, state: checked_snapshot.append((root.name, state)) or True,
    )
    monkeypatch.setattr(
        national, "_graph_checkpoint_current", lambda root, repo_root, state: True,
        raising=False,
    )
    monkeypatch.setattr(
        national, "_cleaned_national_layers_current",
        lambda root, state: checked_clean.append((root.name, state)) or True,
    )
    spec = resolve_area("d90", repo)

    result = national.run_area(
        spec, repo, steps,
        runner=lambda command, cwd, log: calls.append(command) or 0,
    )
    assert all(step.status == "reused" for step in result.steps.values())
    assert checked_snapshot == [("d90", 2021)]
    assert checked_clean == [("d90", 2021)]
    assert calls == []

    forced = national.run_area(
        spec, repo, steps, force=True,
        runner=lambda command, cwd, log: calls.append(command) or 0,
    )
    assert all(step.status == "done" for step in forced.steps.values())
    assert len(calls) == sum(len(step.commands) for step in steps)


def test_stale_cleaned_trunk_part_failure_is_not_swallowed(repo, monkeypatch):
    from mobgrid.layers import national_car_trunk

    source = Path(__file__).resolve().parents[2]
    shutil.copyfile(source / "config" / "cap45.yaml", repo / "config" / "cap45.yaml")
    monkeypatch.setattr(
        national, "_cap45_layer_snapshot_current", lambda root, state: True
    )

    def stale_part(*args, **kwargs):
        raise national_car_trunk.StaleCleanedTrunkPartError(
            "stale after split cleanup"
        )

    monkeypatch.setattr(national_car_trunk, "prepare_area_part", stale_part)
    with pytest.raises(
        national_car_trunk.StaleCleanedTrunkPartError,
        match="stale after split cleanup",
    ):
        national._cleaned_national_layers_current(repo, 2021)


def test_stale_cleaned_layers_force_area_stages_on_next_invocation(
    repo, monkeypatch
):
    from mobgrid.layers import national_car_trunk

    steps = national.build_steps(
        [2021], ["graphs", "grids", "trunk", "connectors", "cap45"], None
    )
    snapshot_results = iter((True, False))
    monkeypatch.setattr(
        national, "_cap45_layer_snapshot_current",
        lambda root, state: next(snapshot_results),
    )
    monkeypatch.setattr(
        national, "_graph_checkpoint_current", lambda root, repo_root, state: True,
        raising=False,
    )

    def stale_layers(root, state):
        raise national_car_trunk.StaleCleanedTrunkPartError(
            "stale after split cleanup"
        )

    monkeypatch.setattr(
        national, "_cleaned_national_layers_current", stale_layers
    )
    calls = []
    spec = resolve_area("d90", repo)
    with pytest.raises(national_car_trunk.StaleCleanedTrunkPartError):
        national.run_area(
            spec, repo, steps,
            runner=lambda command, cwd, log: calls.append(command) or 0,
        )
    assert calls == []

    monkeypatch.setattr(
        national, "_cleaned_national_layers_current", lambda root, state: False
    )
    result = national.run_area(
        spec, repo, steps,
        runner=lambda command, cwd, log: calls.append(command) or 0,
    )
    assert all(step.status == "done" for step in result.steps.values())
    assert len(calls) == sum(len(step.commands) for step in steps)


def test_changed_point_ownership_preserves_cleaned_network_chain(repo, monkeypatch):
    steps = national.build_steps(
        [2021], ["graphs", "grids", "trunk", "connectors", "cap45"], None
    )
    monkeypatch.setattr(national, "_cap45_layer_snapshot_current", lambda *_: True)
    monkeypatch.setattr(
        national, "_graph_checkpoint_current", lambda *_: False, raising=False
    )
    monkeypatch.setattr(national, "_cleaned_national_layers_current", lambda *_: True)
    calls = []
    spec = resolve_area("d90", repo)
    root = national.prepare_area(spec, repo)
    pilot = yaml.safe_load((root / "config" / "pilot.yaml").read_text())
    marker = (
        root / pilot["paths"]["interim"] / "network" / "2021"
        / "scenario=cap45" / ".cap45_layers.checkpoint.json"
    )
    marker.parent.mkdir(parents=True)
    marker.write_text("stale")
    with pytest.raises(ValueError, match="stale or unavailable graph inputs"):
        national.run_area(
            spec, repo, steps,
            runner=lambda command, cwd, log: calls.append(command) or 0,
        )
    assert calls == []
    assert marker.read_text() == "stale"


def test_network_stage_memory_is_separate_and_old_stages_do_not_read_it(repo):
    resources = national.load_resources(repo / "config" / "resources.yaml")
    network_path = repo / "config" / "resources_network.yaml"
    network_path.write_text(
        "stage_memory_gb:\n  graphs: 4\n  points: null\n", encoding="utf-8"
    )
    assert national._stage_limits(resources, repo, "graphs").memory_gb == 4
    assert national._stage_limits(resources, repo, "points").memory_gb == 6
    network_path.unlink()
    assert national._stage_limits(resources, repo, "nature").memory_gb == 12
    with pytest.raises(FileNotFoundError):
        national._stage_limits(resources, repo, "graphs")


def test_network_stage_rejects_memory_above_existing_runner_budget(repo):
    resources = national.load_resources(repo / "config" / "resources.yaml")
    (repo / "config" / "resources_network.yaml").write_text(
        "stage_memory_gb:\n  graphs: 21\n", encoding="utf-8"
    )
    with pytest.raises(ValueError, match="budget"):
        national._stage_limits(resources, repo, "graphs")


@pytest.mark.parametrize(
    "content",
    ["stage_memory_gb:\n  graphs: 0\n", "stage_memory_gb:\n  typo: 4\n"],
)
def test_network_stage_rejects_invalid_resource_settings(repo, content):
    resources = national.load_resources(repo / "config" / "resources.yaml")
    (repo / "config" / "resources_network.yaml").write_text(content, encoding="utf-8")
    with pytest.raises(ValueError):
        national._stage_limits(resources, repo, "graphs")


def test_network_stage_uses_configured_memory_for_reservation_and_subprocess(
    repo, monkeypatch
):
    (repo / "config" / "resources_network.yaml").write_text(
        "stage_memory_gb:\n  graphs: 4\n", encoding="utf-8"
    )
    budget = national.StageMemoryBudget(20)
    monkeypatch.setitem(national._DEPENDS, "graphs", ())
    steps = [national.Step("graphs", 2021, (("command",),))]

    def runner(command, cwd, log):
        assert budget.used == 4
        return 0

    result = national.run_area(
        resolve_area("pilot", repo), repo, steps, runner=runner, memory_budget=budget
    )
    assert result.steps["graphs_2021"].status == "done"
    assert budget.used == 0
    seen = {}

    def run(command, **kwargs):
        seen.update(kwargs["env"])
        return type("Result", (), {"returncode": 0})()

    monkeypatch.setattr(national.subprocess, "run", run)
    assert national._run_command(
        ("command",), repo, repo / "logs" / "test.log", stage="graphs"
    ) == 0
    assert seen["PHD_DUCKDB_MEMORY_GB"] == "4"
    assert seen["PHD_DUCKDB_THREADS"] == "3"
    assert national._run_command(
        ("command",), repo, repo / "logs" / "test.log", stage="graphs",
        limits=national.DuckDBLimits(memory_gb=14, threads=3),
    ) == 0
    assert seen["PHD_DUCKDB_MEMORY_GB"] == "14"


def test_radar_stage_uses_area_discovery(repo):
    steps = national.build_steps([2021], ["radar"], None)
    calls = []
    national.run_area(
        resolve_area("d48", repo), repo, steps,
        runner=lambda command, cwd, log: calls.append(command) or 0,
    )
    assert calls[0][2] == "mobgrid.osm.national_radar_area"
    assert calls[0][calls[0].index("--area") + 1] == "d48"
    assert Path(calls[0][calls[0].index("--repo-root") + 1]) == repo


def test_run_all_continues_after_area_exception(repo):
    steps_args = dict(repo_root=repo, workers=2, national_dir=None)

    def runner(command, cwd, log):
        if cwd.name == "d75":
            raise RuntimeError("boom")
        return 0

    results, _ = national.run_all(
        ["d75", "d90"], [2021], ["origins"], runner=runner, **steps_args
    )
    assert [r.steps["origins_2021"].status for r in results] == ["failed", "done"]


def test_stage_budget_waits_and_releases_after_failure(tmp_path):
    budget = national.StageMemoryBudget(20)
    started = Event()
    log = tmp_path / "runner.log"

    def heavy():
        with budget.reserve(14, log, "d25 road_edges_2021"):
            started.set()
            raise RuntimeError("stage failed")

    with ThreadPoolExecutor(max_workers=1) as pool:
        with budget.reserve(12, log, "d33 nature_2021"):
            future = pool.submit(heavy)
            with budget.condition:
                assert budget.condition.wait_for(
                    lambda: budget.waiting > 0, timeout=5
                )
            assert not started.is_set()
            assert "waiting for memory" in log.read_text(encoding="utf-8")
        with pytest.raises(RuntimeError, match="stage failed"):
            future.result(timeout=5)
    assert budget.used == 0
    with budget.reserve(20, log, "exact budget"):
        assert budget.used == 20
    with pytest.raises(ValueError, match="budget"):
        with budget.reserve(21, log, "oversized"):
            pass


def test_road_edges_retries_only_fresh_out_of_memory_with_larger_reservation(repo):
    resources = repo / "config" / "resources.yaml"
    settings = yaml.safe_load(resources.read_text(encoding="utf-8"))
    settings["runner"]["stage_memory_gb"]["road_edges"] = 8
    settings["runner"]["retry_memory_gb"] = {"road_edges": 14}
    resources.write_text(yaml.safe_dump(settings), encoding="utf-8")
    budget = national.StageMemoryBudget(20)
    spec = resolve_area("d90", repo)
    step = national.build_steps([2021], ["road_edges"], None)[0]
    limits = []

    def oom_then_success(command, cwd, log):
        limits.append(budget.used)
        if len(limits) == 1:
            with log.open("a", encoding="utf-8") as stream:
                stream.write("Out of Memory Error: failed to allocate\n")
            return 1
        return 0

    result = national.run_area(
        spec, repo, [step], runner=oom_then_success, memory_budget=budget
    )
    assert limits == [8, 14]
    assert result.steps[step.key].status == "done"
    assert budget.used == 0

    calls = []

    def ordinary_failure(command, cwd, log):
        calls.append(budget.used)
        return 1

    result = national.run_area(
        spec, repo, [step], runner=ordinary_failure, force=True, memory_budget=budget
    )
    assert calls == [8]
    assert result.steps[step.key].status == "failed"
    assert not national._marker(national.prepare_area(spec, repo), step).exists()


def test_two_road_edge_reservations_fit_but_retry_waits(tmp_path):
    budget = national.StageMemoryBudget(20)
    log = tmp_path / "runner.log"
    def retry():
        with budget.reserve(14, log, "retry"):
            return budget.used

    with ThreadPoolExecutor(max_workers=1) as pool:
        with budget.reserve(8, log, "first"):
            with budget.reserve(8, log, "second"):
                assert budget.used == 16
                future = pool.submit(retry)
                with budget.condition:
                    assert budget.condition.wait_for(lambda: budget.waiting, timeout=5)
            assert not future.done()
        assert future.result(timeout=5) == 14
