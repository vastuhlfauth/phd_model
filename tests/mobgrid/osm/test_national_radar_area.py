from pathlib import Path

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq
import shapely
from common.areas import resolve_area
from common.config import load_pilot_config
from mobgrid.osm import national_radar_area
from mobgrid.osm.config import load_network_config
from mobgrid.osm.costs import _file_signature, _save_checkpoint
from mobgrid.osm.national_radar_area import count_invalid_maxspeeds
from mobgrid.osm.radar_speeds import load_segments


def test_count_invalid_tagged_car_edges(tmp_path):
    edges = tmp_path / "edges.parquet"
    ways = tmp_path / "ways.parquet"
    pq.write_table(pa.table({
        "way_id": [1, 1, 2, 3, 4, 5, 6, 7],
        "mode": ["car", "car", "car", "car", "car", "bike", "car", "car"],
        "maxspeed_kmh": [0.0, 0.0, None, None, 50.0, 0.0, -1.0, None],
    }), edges)
    pq.write_table(pa.table({
        "way_id": [1, 2, 3, 4, 5, 6, 7],
        "tags": pa.array([
            [("maxspeed", "0")], [("maxspeed", "nonsense")], [],
            [("maxspeed", "50")], [("maxspeed", "0")], [("maxspeed", "-1")],
            [("maxspeed", "")],
        ], type=pa.map_(pa.string(), pa.string())),
    }), ways)
    with duckdb.connect() as connection:
        assert count_invalid_maxspeeds(connection, edges, ways) == 5


def test_radar_invalid_speed_uses_untagged_rural_default(tmp_path):
    edges = tmp_path / "edges.parquet"
    costs = tmp_path / "costs.parquet"
    line = shapely.to_wkb(shapely.LineString([(0, 0), (100, 0)]))
    pq.write_table(pa.table({
        "edge_key": ["1:0:car:f"], "way_id": [1], "highway": ["unclassified"],
        "length_m": [100.0], "geometry_wkb": [line], "is_forward": [True],
        "from_node_id": [1], "to_node_id": [2], "to_degree": [2],
        "lanes": [None], "oneway": ["no"], "motorroad": [False],
        "mean_grade": [0.0], "maxspeed_kmh": [0.0], "speed_context": ["rural"],
        "mode": ["car"],
    }), edges)
    pq.write_table(pa.table({"edge_key": ["1:0:car:f"], "is_urban": [False]}), costs)
    with duckdb.connect() as connection:
        connection.execute("LOAD spatial")
        table, _ = load_segments(
            connection, edges, costs, load_network_config("config/network.yaml")
        )
    assert table["untagged"].to_pylist() == [True]
    assert table["model_limit_kmh"].to_pylist() == [80.0]


def test_marker_checks_saved_inputs_outputs_and_logic(tmp_path, monkeypatch):
    config = tmp_path / "config"
    config.mkdir()
    for name in ("pilot.yaml", "network.yaml"):
        (config / name).write_bytes((Path("config") / name).read_bytes())
    network = load_network_config(config / "network.yaml")
    pilot = load_pilot_config(config / "pilot.yaml")
    spec = resolve_area("d04", tmp_path, halo_km=50)
    paths = national_radar_area.discover_area_inputs(
        tmp_path, spec, state=2021, base_path=Path(pilot.paths["base"]),
        radar_output=Path(network.radar_speeds.output_directory),
    )
    costs = paths["output"] / "unfitted" / "car_costs.parquet"
    inputs = [
        paths["owners"], paths["edges"], paths["nodes"], costs,
        costs.parent / "car.json", paths["origins"], paths["jobs"],
    ]
    for path in inputs:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"input")
    matches = paths["output"] / "matches.parquet"
    pq.write_table(pa.table({
        "segment": pa.array([None], type=pa.int64()),
        "mesure": pa.array([None], type=pa.float64()),
    }), matches)
    signature = {
        "department": "04", "state": 2021,
        "logic": national_radar_area._logic_signature(),
        "network": network.model_dump(mode="json"),
        "inputs": [_file_signature(path) for path in inputs],
    }
    _save_checkpoint(matches.with_suffix(".checkpoint.json"), signature, matches)
    assert national_radar_area.area_checkpoint_current(tmp_path, spec, 2021)
    monkeypatch.setattr(
        national_radar_area, "_logic_signature", lambda: {"changed": "x"}
    )
    assert not national_radar_area.area_checkpoint_current(tmp_path, spec, 2021)
    monkeypatch.undo()
    inputs[-1].write_bytes(b"changed input")
    assert not national_radar_area.area_checkpoint_current(tmp_path, spec, 2021)
