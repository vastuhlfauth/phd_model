import json
import shutil
from pathlib import Path

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import shapely
from mobgrid.layers import national_graphs
from mobgrid.layers.gridgraph import write_point_checkpoint


def test_graph_checkpoint_and_consumers_survive_split_cleanup(tmp_path, monkeypatch):
    from mobgrid.layers import cap45_pipeline, grid_parts, national_car_trunk
    from mobgrid.od import national_atlas

    root = tmp_path / "data" / "areas" / "d33"
    config = root / "config"
    config.mkdir(parents=True)
    repo = tmp_path
    for name in (
        "pilot.yaml", "network.yaml", "energy.yaml", "national_network.yaml",
        "areas.yaml", "national_car.yaml",
    ):
        source = Path(__file__).resolve().parents[3] / "config" / name
        shutil.copyfile(source, config / name)
    area = root / "data" / "base" / "network" / "2021" / "national"
    area.mkdir(parents=True)
    for name in ("edges.parquet", "nodes.parquet", "edge_costs.parquet"):
        (area / name).write_bytes(b"synthetic")
    (area / "car_peak_model.json").write_text(
        '{"status":"complete"}', encoding="utf-8"
    )
    (root / "contours.parquet").write_bytes(b"synthetic")
    national = repo / "data" / "base" / "national" / "2021"
    national.mkdir(parents=True)
    point_outputs = []
    for resolution in (200, 1000):
        for suffix in ("", "_dropped"):
            path = national / f"points_{resolution}m{suffix}.parquet"
            cells = [] if suffix else [0, 1]
            pq.write_table(
                pa.table({
                    "cell_id": pa.array(cells, type=pa.int64()),
                    "core": pa.array([True] * len(cells), type=pa.bool_()),
                }),
                path,
            )
            point_outputs.append(path)
    write_point_checkpoint(
        national / ".national_points.checkpoint.json", "x", point_outputs
    )
    transit = national / "transit_points_1000m.parquet"
    pq.write_table(pa.table({"cell_id": [2], "core": [True]}), transit)
    write_point_checkpoint(
        national / ".national_transit_points.checkpoint.json", "x", [transit]
    )
    core = area / "core"
    core.mkdir()
    local_points = []
    for source in point_outputs:
        target = core / source.name
        cells = [] if "_dropped" in source.name else [1]
        pq.write_table(
            pa.table({
                "cell_id": pa.array(cells, type=pa.int64()),
                "core": pa.array([True] * len(cells), type=pa.bool_()),
            }),
            target,
        )
        local_points.append(target)
    write_point_checkpoint(
        core / ".gridgraph_points.checkpoint.json", "x", local_points
    )
    local_transit = core / transit.name
    shutil.copyfile(transit, local_transit)
    write_point_checkpoint(
        core / ".transit_points.checkpoint.json", "x", [local_transit]
    )
    monkeypatch.setattr(national_graphs, "load_manifest", lambda _: [])
    monkeypatch.setattr(
        national_graphs, "load_nature_config",
        lambda _: type("Nature", (), {"contours_source": "test"})(),
    )
    monkeypatch.setattr(
        national_graphs, "_find_source",
        lambda *_: type("Source", (), {"local_path": "contours.parquet"})(),
    )
    monkeypatch.setattr(national_graphs, "_create_boundary", lambda *_: None)
    def build_halo(connection, *_args):
        connection.execute("""
            CREATE TEMP TABLE pilot_halo AS
            SELECT ST_GeomFromText(
                'POLYGON ((0 0,1000 0,1000 1000,0 1000,0 0))'
            ) geom
        """)

    monkeypatch.setattr(
        national_graphs.gridgraph, "_build_point_pilot_halo", build_halo
    )

    def build(_args):
        graph = area / "graph"
        graph.mkdir(exist_ok=True)
        for mode in national_graphs.GRAPH_MODES:
            (graph / f"{mode}.npz").write_bytes(b"graph")
        split = area / "_split"
        split.mkdir(exist_ok=True)
        for name in ("edges", "edge_costs", "nodes_car", "nodes_bike", "nodes_foot"):
            (split / f"{name}.parquet").write_bytes(b"split")
        return 0

    monkeypatch.setattr(national_graphs.graph_build, "main", build)
    assert national_graphs.run(2021, root=root, repo_root=repo)["status"] == "written"
    graph_points = pq.read_table(area / "points_1000m.parquet").to_pylist()
    assert [(row["cell_id"], row["core"]) for row in graph_points] == [
        (0, False), (1, True), (2, True),
    ]

    cap_split = (
        root / "data" / "base" / "network" / "2021" / "scenario=cap45" / "_split"
    )
    cap_split.mkdir(parents=True)
    for name in ("edges", "edge_costs", "nodes_car", "nodes_bike", "nodes_foot"):
        (cap_split / f"{name}.parquet").write_bytes(b"split")
    monkeypatch.setattr(cap45_pipeline, "validate_cap45_layers", lambda *a, **k: None)
    grid_parts.cleanup_national_split_inputs(2021, root=root)
    assert not (area / "_split" / "edges.parquet").exists()
    assert not (cap_split / "edges.parquet").exists()

    settings = national_graphs.load_network_config(
        config / "network.yaml"
    ).gridgraph
    national_car_trunk._validate_area_graph(area, settings)
    monkeypatch.setattr(national_atlas, "resolve_area", lambda _name, _root: root)
    monkeypatch.setattr(national_atlas, "area_root", lambda spec, _root: spec)
    national_atlas._check_area_graph(root, 2021, "33", "walk")
    assert national_graphs.run(2021, root=root, repo_root=repo)["status"] == "skipped"
    assert national_graphs.run(
        2021, root=root, repo_root=repo, check_only=True
    )["status"] == "current"
    pq.write_table(
        pa.table({"cell_id": [0, 1], "core": [True, True]}),
        core / "points_1000m.parquet",
    )
    write_point_checkpoint(
        core / ".gridgraph_points.checkpoint.json", "changed", local_points
    )
    assert national_graphs.run(
        2021, root=root, repo_root=repo, check_only=True
    )["status"] == "stale"
    assert not (area / "_split" / "edges.parquet").exists()


def test_clip_points_uses_cell_centres_and_marks_area_core(tmp_path):
    source = tmp_path / "national.parquet"
    output = tmp_path / "clipped.parquet"
    own = tmp_path / "own.parquet"
    pq.write_table(pa.table({"cell_id": [0], "core": [True]}), own)
    pq.write_table(
        pa.table(
            {
                "cell_id": pa.array([0, 1, 2, 3], type=pa.int64()),
                "core": [True, True, True, True],
                "x": [9000.0, 9000.0, 9000.0, 9000.0],
            }
        ),
        source,
    )
    with duckdb.connect() as connection:
        connection.execute("LOAD spatial")
        connection.execute("""
            CREATE TEMP TABLE department_boundary AS
            SELECT ST_GeomFromText(
                'POLYGON ((0 0, 1000 0, 1000 1000, 0 1000, 0 0))'
            ) AS geom
        """)
        connection.execute("""
            CREATE TEMP TABLE pilot_halo AS
            SELECT ST_GeomFromText(
                'POLYGON ((0 0, 2500 0, 2500 1000, 0 1000, 0 0))'
            ) AS geom
        """)
        national_graphs._clip_points(connection, source, output, 1000, own=own)
    rows = pq.read_table(output).to_pylist()
    assert [(row["cell_id"], row["core"]) for row in rows] == [
        (0, True),
        (1, False),
        (2, False),
    ]


def test_clipped_transit_keeps_owner_location_and_rejects_activity_collision(tmp_path):
    transit = tmp_path / "transit.parquet"
    activity = tmp_path / "activity.parquet"
    output = tmp_path / "output.parquet"
    pq.write_table(pa.table({"cell_id": [1], "core": [True], "x": [1400.0]}), transit)
    pq.write_table(pa.table({"cell_id": [2], "core": [True], "x": [2500.0]}), activity)
    with duckdb.connect() as connection:
        connection.execute("LOAD spatial")
        connection.execute("""
            CREATE TEMP TABLE department_boundary AS
            SELECT ST_GeomFromText('POLYGON ((0 0,1000 0,1000 1000,0 1000,0 0))') geom
        """)
        connection.execute("""
            CREATE TEMP TABLE pilot_halo AS
            SELECT ST_GeomFromText('POLYGON ((0 0,3000 0,3000 1000,0 1000,0 0))') geom
        """)
        clipped = tmp_path / "clipped.parquet"
        national_graphs._clip_points(connection, transit, clipped, 1000, own=activity)
        national_graphs._merge_points(connection, activity, clipped, output)
        rows = pq.read_table(output).to_pylist()
        assert [(r["cell_id"], r["x"], r["core"]) for r in rows] == [
            (2, 2500.0, True), (1, 1400.0, False),
        ]
        with pytest.raises(ValueError, match="both activity and transit"):
            national_graphs._merge_points(connection, transit, clipped, output)


def test_clip_points_uses_canonical_area_ownership_outside_boundary(tmp_path):
    source = tmp_path / "national.parquet"
    own = tmp_path / "own.parquet"
    output = tmp_path / "clipped.parquet"
    pq.write_table(pa.table({"cell_id": [0, 1, 2], "core": [True] * 3}), source)
    pq.write_table(pa.table({"cell_id": [1, 2], "core": [True, True]}), own)
    with duckdb.connect() as connection:
        connection.execute("LOAD spatial")
        connection.execute("""
            CREATE TEMP TABLE pilot_halo AS
            SELECT ST_GeomFromText('POLYGON ((0 0,2000 0,2000 1000,0 1000,0 0))') geom
        """)
        national_graphs._clip_points(connection, source, output, 1000, own=own)
    assert pq.read_table(output)["core"].to_pylist() == [False, True, True]


def test_transit_points_are_generated_only_for_empty_core_cells(tmp_path):
    nodes = tmp_path / "nodes.parquet"
    edges = tmp_path / "edges.parquet"
    points = tmp_path / "points.parquet"
    output = tmp_path / "combined.parquet"
    pq.write_table(
        pa.table({"node_id": [1, 2], "x": [500.0, 4500.0], "y": [500.0, 500.0]}),
        nodes,
    )
    rows = []
    for mode in ("car", "bike"):
        for forward in (True, False):
            source, target = (1, 2) if forward else (2, 1)
            coords = (
                [(500, 500), (4500, 500)]
                if forward else [(4500, 500), (500, 500)]
            )
            rows.append({
                "edge_key": f"1:0:{mode}:{'f' if forward else 'r'}",
                "mode": mode, "way_id": 1, "is_forward": forward,
                "from_node_id": source, "to_node_id": target,
                "node_ids": [source, target],
                "geometry_wkb": shapely.to_wkb(shapely.LineString(coords)),
                "highway": "residential", "motorroad": False,
            })
    pq.write_table(pa.Table.from_pylist(rows), edges)
    pq.write_table(
        pa.table({"cell_id": [0], "role": ["activity"], "core": [True]}),
        points,
    )
    with duckdb.connect() as connection:
        connection.execute("LOAD spatial")
        connection.execute("""
            CREATE TEMP TABLE department_boundary AS
            SELECT ST_GeomFromText(
                'POLYGON ((0 0, 2000 0, 2000 1000, 0 1000, 0 0))'
            ) AS geom
        """)
        connection.execute("""
            CREATE TEMP TABLE pilot_halo AS
            SELECT ST_GeomFromText(
                'POLYGON ((0 0, 4000 0, 4000 1000, 0 1000, 0 0))'
            ) AS geom
        """)
        national_graphs._build_core_transit(
            connection, edges, nodes, points, output, 1000, ("residential",)
        )
    rows = pq.read_table(output).to_pylist()
    assert [(row["cell_id"], row["role"], row["core"]) for row in rows] == [
        (1, "transit", True),
    ]


def test_graph_stage_reuses_checkpoints_and_refreshes_costs(tmp_path, monkeypatch):
    repo = tmp_path
    root = repo / "data" / "areas" / "d33"
    config = root / "config"
    config.mkdir(parents=True)
    for name in (
        "pilot.yaml", "network.yaml", "energy.yaml", "national_network.yaml",
        "areas.yaml",
    ):
        shutil.copyfile(f"config/{name}", config / name)
    area = root / "data" / "base" / "network" / "2021" / "national"
    area.mkdir(parents=True)
    for name in ("edges.parquet", "nodes.parquet", "edge_costs.parquet"):
        (area / name).write_bytes(b"synthetic")
    costs = area / "car_peak_model.json"
    costs.write_text('{"status":"complete"}', encoding="utf-8")
    contours = root / "contours.parquet"
    contours.write_bytes(b"synthetic")
    national = repo / "data" / "base" / "national" / "2021"
    national.mkdir(parents=True)
    outputs = []
    for resolution in (200, 1000):
        for suffix in ("", "_dropped"):
            path = national / f"points_{resolution}m{suffix}.parquet"
            pq.write_table(pa.table({"cell_id": [1], "core": [True]}), path)
            outputs.append(path)
    write_point_checkpoint(national / ".national_points.checkpoint.json", "x", outputs)
    transit = national / "transit_points_1000m.parquet"
    pq.write_table(pa.table({"cell_id": [2], "core": [True]}), transit)
    write_point_checkpoint(
        national / ".national_transit_points.checkpoint.json", "x", [transit]
    )
    core = area / "core"
    core.mkdir()
    core_outputs = [core / path.name for path in outputs]
    for source, target in zip(outputs, core_outputs, strict=True):
        shutil.copyfile(source, target)
    write_point_checkpoint(
        core / ".gridgraph_points.checkpoint.json", "x", core_outputs
    )
    core_transit = core / transit.name
    shutil.copyfile(transit, core_transit)
    write_point_checkpoint(
        core / ".transit_points.checkpoint.json", "x", [core_transit]
    )
    monkeypatch.setattr(national_graphs, "load_manifest", lambda _: [])
    monkeypatch.setattr(
        national_graphs, "load_nature_config",
        lambda _: type("Nature", (), {"contours_source": "test"})(),
    )
    monkeypatch.setattr(
        national_graphs, "_find_source",
        lambda *_: type("Source", (), {"local_path": "contours.parquet"})(),
    )
    monkeypatch.setattr(national_graphs, "_create_boundary", lambda *_: None)
    halos = []
    monkeypatch.setattr(
        national_graphs.gridgraph, "_build_point_pilot_halo",
        lambda _con, _contours, _department, halo: halos.append(halo),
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
    calls = []

    def build(args):
        calls.append(args)
        graph = area / "graph"
        graph.mkdir(exist_ok=True)
        for mode in national_graphs.GRAPH_MODES:
            (graph / f"{mode}.npz").write_bytes(b"graph")
        split = area / "_split"
        split.mkdir(exist_ok=True)
        for name in ("edges", "edge_costs", "nodes_car", "nodes_bike", "nodes_foot"):
            (split / f"{name}.parquet").write_bytes(b"split")
        return 0

    monkeypatch.setattr(national_graphs.graph_build, "main", build)
    assert national_graphs.run(2021, root=root, repo_root=repo)["status"] == "written"
    assert national_graphs.run(2021, root=root, repo_root=repo)["status"] == "skipped"
    assert len(calls) == 1
    costs.write_text(json.dumps({"status": "complete", "model": "updated"}))
    assert national_graphs.run(2021, root=root, repo_root=repo)["status"] == "written"
    assert len(calls) == 2
    settings = config / "areas.yaml"
    settings.write_text(
        settings.read_text(encoding="utf-8").replace(
            "network_halo_km: 20", "network_halo_km: 18"
        ),
        encoding="utf-8",
    )
    assert national_graphs.run(2021, root=root, repo_root=repo)["status"] == "written"
    assert halos == [20, 20, 18]
