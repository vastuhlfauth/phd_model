import json
import shutil

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq
import shapely
from mobgrid.layers import national_graphs
from mobgrid.layers.gridgraph import write_point_checkpoint


def test_clip_points_uses_cell_centres_and_marks_area_core(tmp_path):
    source = tmp_path / "national.parquet"
    output = tmp_path / "clipped.parquet"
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
        national_graphs._clip_points(connection, source, output, 1000)
    rows = pq.read_table(output).to_pylist()
    assert [(row["cell_id"], row["core"]) for row in rows] == [
        (0, True),
        (1, False),
        (2, False),
    ]


def test_transit_points_keep_halo_destinations_and_core_flags(tmp_path):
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
        national_graphs._add_transit(
            connection, edges, nodes, points, output, 1000, ("residential",)
        )
    rows = pq.read_table(output).to_pylist()
    assert [(row["cell_id"], row["role"], row["core"]) for row in rows] == [
        (0, "activity", True),
        (1, "transit", True),
        (2, "transit", False),
        (3, "transit", False),
    ]


def test_graph_stage_reuses_checkpoints_and_refreshes_costs(tmp_path, monkeypatch):
    repo = tmp_path
    root = repo / "data" / "areas" / "d33"
    config = root / "config"
    config.mkdir(parents=True)
    for name in ("pilot.yaml", "network.yaml", "energy.yaml"):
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
    monkeypatch.setattr(
        national_graphs.gridgraph, "_build_point_pilot_halo", lambda *_: None
    )
    monkeypatch.setattr(
        national_graphs, "_clip_points",
        lambda _con, source, output, _resolution: shutil.copyfile(source, output),
    )
    monkeypatch.setattr(
        national_graphs, "_add_transit",
        lambda _con, _edges, _nodes, points, output, *_: shutil.copyfile(
            points, output
        ),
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
