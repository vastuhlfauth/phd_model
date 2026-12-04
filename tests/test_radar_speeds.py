from datetime import time
from types import SimpleNamespace

import duckdb
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import shapely
from mobgrid.osm import radar_speeds
from mobgrid.osm.config import load_network_config
from mobgrid.osm.costs import _CAR_BUILD_VERSION, _file_signature, _save_checkpoint
from mobgrid.osm.radar_speeds import (
    aggregate_segments,
    load_segments,
    match_file,
    match_points,
    read_measurements,
    write_report,
)
from shapely import LineString, Point


@pytest.mark.parametrize(
    ("delimiter", "stamp"),
    [(";", "2021-01-04T07:00"), (";", "2023-01-02 07:00"), (",", "2024-01-01 07:00")],
)
def test_formats_peak_boundaries_and_weekends(tmp_path, delimiter, stamp):
    csv = tmp_path / "radar.csv"
    rows = [
        (stamp, 1),
        ("2023-01-02 06:59", 2),
        ("2023-01-02 09:30", 3),
        ("2023-01-02 09:29", 8),
        ("2023-01-02 16:30", 4),
        ("2023-01-02 18:59", 9),
        ("2023-01-02 19:00", 5),
        ("2023-01-07 08:00", 6),
        ("2023-01-08 17:00", 7),
    ]
    csv.write_text(
        delimiter.join(["date", "position", "mesure", "limite"])
        + "\n"
        + "".join(
            delimiter.join([date, "45 0", str(speed), "80"]) + "\n"
            for date, speed in rows
        ),
        encoding="utf-8",
    )
    con = duckdb.connect()
    peaks = ((time(7), time(9, 30)), (time(16, 30), time(19)))
    result = read_measurements(con, csv, delimiter, peaks)
    assert result["mesure"].to_pylist() == [2, 3, 5, 6, 7]


def test_nearest_tie_and_max_distance():
    edges = np.array(
        [LineString([(0, 0), (100, 0)]), LineString([(0, 20), (100, 20)])],
        dtype=object,
    )
    indices = match_points(edges, np.array([Point(50, 10), Point(50, 41)]), 20)
    assert indices.tolist() == [0, -1]


def test_segment_year_aggregation_and_limit_agreement(tmp_path):
    measurements = tmp_path / "matched.parquet"
    pq.write_table(
        pa.table(
            {
                "segment": [0, 0, 0, 0, 0],
                "year": [2021, 2021, 2021, 2021, 2023],
                "mesure": [40, 60, 80, 100, 30],
                "limite": [50, 50, 70, 70, 70],
            }
        ),
        measurements,
    )
    edges = pa.table(
        {
            "segment": [0],
            "edge_keys": [["1:0:car:f", "1:0:car:r"]],
            "model_limit_kmh": [50.0],
            "highway": ["trunk"],
            "is_urban": [True],
            "length_m": [1000.0],
            "cruising_kmh": [45.0],
            "untagged": [True],
        }
    )
    con = duckdb.connect()
    result = aggregate_segments(con, [measurements], edges)
    rows = result.to_pylist()
    assert len(rows) == 2
    assert rows[0]["edge_keys"] == ["1:0:car:f", "1:0:car:r"]
    assert rows[0]["measurements"] == 4
    assert rows[0]["median_kmh"] == 70
    assert rows[0]["p15_kmh"] == pytest.approx(49)
    assert rows[0]["p85_kmh"] == pytest.approx(91)
    assert rows[0]["radar_limit_kmh"] == 50
    assert rows[0]["limit_agreement_share"] == 0.5
    assert rows[1]["limit_agreement_share"] == 0


def test_synthetic_spatial_join_and_report(tmp_path, monkeypatch):
    con = duckdb.connect()
    con.execute("LOAD spatial")
    geom = con.execute(
        """SELECT ST_AsWKB(ST_Transform(
            ST_GeomFromText('LINESTRING (0 45, 0.01 45)'),
            'EPSG:4326', 'EPSG:3035', always_xy := true))"""
    ).fetchone()[0]
    edge_path = tmp_path / "edges.parquet"
    cost_path = tmp_path / "costs.parquet"
    keys = ["1:0:car:f", "1:0:car:r"]
    pq.write_table(
        pa.table(
            {
                "edge_key": keys,
                "way_id": [1, 1],
                "mode": ["car", "car"],
                "highway": ["trunk", "trunk"],
                "length_m": [800.0, 800.0],
                "geometry_wkb": [geom, geom],
                "oneway": [None, None],
                "speed_context": ["urban", "urban"],
                "maxspeed_kmh": [None, None],
            }
        ),
        edge_path,
    )
    pq.write_table(pa.table({"edge_key": keys, "is_urban": [True, True]}), cost_path)
    network = load_network_config("config/network.yaml")
    segments, geoms = load_segments(con, edge_path, cost_path, network)
    assert segments["model_limit_kmh"].to_pylist() == [90.0]
    assert segments["edge_keys"].to_pylist() == [keys]
    csv = tmp_path / "radar.csv"
    csv.write_text(
        "date;position;mesure;limite\n"
        "2021-01-04T10:00;45 0.005;75;90\n"
        "2021-01-04T08:00;45 0.005;75;90\n"
        "2021-01-04T10:00;46 0.005;75;90\n",
        encoding="utf-8",
    )
    polygon = shapely.box(-0.1, 44.9, 0.1, 45.1)
    output = tmp_path / "match.parquet"
    assert match_file(
        con, csv, ";", network.radar_speeds.peak_periods, polygon, geoms, 20, output
    ) == (1, 1)
    report = tmp_path / "report.md"
    write_report(con, [output], segments, report, 50, network.radar_speeds.peak_periods)
    text = report.read_text(encoding="utf-8")
    assert "| trunk | urban | <50 | 0.80 | <50 | 75.0 | 90.0 | 100.0% |" in text
    assert "| trunk | 0.80 | <50 | 0.0% | 0.0% | 100.0% | 0.0% |" in text
    assert "Section 8.1 specifies a 50 km/h urban" in text

    root = tmp_path / "workspace"
    base = root / "data" / "base" / "network" / "2021" / "pilot"
    base.mkdir(parents=True)
    pq.write_table(pq.read_table(edge_path), base / "edges.parquet")
    pq.write_table(pq.read_table(cost_path), base / "car_costs.parquet")
    boundary = root / "boundary.parquet"
    boundary_geom = con.execute(
        """SELECT ST_AsWKB(ST_Transform(
            ST_GeomFromText('POLYGON ((-0.1 44.9, 0.1 44.9, 0.1 45.1,
                                     -0.1 45.1, -0.1 44.9))'),
            'EPSG:4326', 'EPSG:3035', always_xy := true))"""
    ).fetchone()[0]
    pq.write_table(pa.table({"geometry_wkb": [boundary_geom]}), boundary)
    checkpoint = (
        root / "data" / "interim" / "osm" / "2021" / "pilot" / "costs" / "car.json"
    )
    _save_checkpoint(
        checkpoint,
        {
            "version": _CAR_BUILD_VERSION,
            "edges": _file_signature(base / "edges.parquet"),
            "config": network.car_speed.model_dump(mode="json"),
        },
        base / "car_costs.parquet",
    )
    cfg = network.radar_speeds.model_copy(
        update={
            "files": network.radar_speeds.files[:1],
            "boundary_path": "boundary.parquet",
            "output_directory": "output",
            "report_path": "report.md",
            "log_directory": "logs",
        }
    )
    network = network.model_copy(update={"radar_speeds": cfg})
    monkeypatch.setattr(radar_speeds, "load_network_config", lambda _: network)
    monkeypatch.setattr(
        radar_speeds,
        "load_pilot_config",
        lambda _: SimpleNamespace(
            years=(2021,),
            department="33",
            paths={"base": "data/base", "interim": "data/interim"},
        ),
    )
    monkeypatch.setattr(
        radar_speeds,
        "load_manifest",
        lambda _: [SimpleNamespace(id=cfg.files[0].source_id, local_path=str(csv))],
    )
    args = ["--state", "2021", "--pilot-config", str(root / "config" / "pilot.yaml")]
    assert radar_speeds.main(args) == 0
    part = root / "output" / "dvvrce-2021_matched.parquet"
    modified = part.stat().st_mtime_ns
    assert radar_speeds.main(args) == 0
    assert part.stat().st_mtime_ns == modified
    assert pq.read_table(root / "output" / "radar_segments_2021.parquet").num_rows == 1
    assert (root / "report.md").is_file()
    with csv.open("a", encoding="utf-8") as stream:
        stream.write("2021-01-04T10:01;45 0.005;80;90\n")
    assert radar_speeds.main(args) == 0
    result = pq.read_table(root / "output" / "radar_segments_2021.parquet")
    assert result["measurements"].to_pylist() == [2]
