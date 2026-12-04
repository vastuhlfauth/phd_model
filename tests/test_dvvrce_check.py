import json

import duckdb
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import shapely
from shapely import LineString, Point, Polygon

from docs.data.dvvrce_check import count_outside, france, match, match_points


def test_nearest_edge_distances_and_deterministic_ties():
    edges = np.array(
        [LineString([(0, 0), (100, 0)]), LineString([(0, 20), (100, 20)])],
        dtype=object,
    )
    points = np.array([Point(50, 0), Point(50, 10), Point(50, 45)], dtype=object)

    indices, distances = match_points(edges, points, 30)

    assert indices.tolist() == [0, 0, 1]
    np.testing.assert_allclose(distances, [0, 10, 25])


def test_unmatched_and_empty_points():
    edges = np.array([LineString([(0, 0), (10, 0)])], dtype=object)
    points = shapely.points([5, 5], [31, 30])
    indices, distances = match_points(edges, points, 30)
    assert indices.tolist() == [-1, 0]
    assert np.isinf(distances[0])
    assert distances[1] == 30
    indices, distances = match_points(edges, np.array([], dtype=object), 30)
    assert len(indices) == len(distances) == 0


def test_outside_excludes_missing_coordinates_and_includes_boundary():
    tree = shapely.STRtree([Polygon([(0, 0), (1, 0), (1, 1), (0, 1)])])
    assert count_outside(tree, np.array([0.5, 0, 2, np.nan]), np.array([0.5] * 4)) == (
        3,
        1,
        1,
    )


def test_france_checkpoint_resume(tmp_path):
    contours = tmp_path / "contours.geojson"
    contours.write_text(
        json.dumps(
            {
                "type": "FeatureCollection",
                "features": [
                    {
                        "type": "Feature",
                        "properties": {},
                        "geometry": {
                            "type": "Polygon",
                            "coordinates": [[[0, 0], [1, 0], [1, 1], [0, 1], [0, 0]]],
                        },
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    csv = tmp_path / "speeds.csv"
    csv.write_text(
        "date;position;mesure;limite\n"
        "2023-01-01 10:00;0.5 0.5;70;80\n"
        "2023-01-01 10:01;0.5 2;70;80\n"
        "2023-01-01 10:02;null 0.5;70;80\n",
        encoding="utf-8",
    )
    args = (csv, contours, tmp_path / "boundary.parquet", tmp_path / "parts", 2)
    first = france(*args)
    assert (first["rows"], first["valid"], first["invalid"], first["outside"]) == (
        3,
        2,
        1,
        1,
    )
    assert france(*args) == first


def test_match_combines_files_without_double_counting_directions(tmp_path):
    con = duckdb.connect()
    con.execute("LOAD spatial")
    geom = con.execute(
        """SELECT ST_AsWKB(ST_Transform(
            ST_GeomFromText('LINESTRING (0 45, 0.01 45)'),
            'EPSG:4326', 'EPSG:3035', always_xy := true))"""
    ).fetchone()[0]
    edges = tmp_path / "edges.parquet"
    costs = tmp_path / "costs.parquet"
    pq.write_table(
        pa.table(
            {
                "edge_key": ["1:0:car:f", "1:0:car:r"],
                "highway": ["primary", "primary"],
                "length_m": [800.0, 800.0],
                "geometry_wkb": [geom, geom],
                "mode": ["car", "car"],
            }
        ),
        edges,
    )
    pq.write_table(
        pa.table({"edge_key": ["1:0:car:f", "1:0:car:r"], "is_urban": [False, False]}),
        costs,
    )
    pilots = [tmp_path / "a.parquet", tmp_path / "b.parquet"]
    for path in pilots:
        pq.write_table(pa.table({"lat": [45.0], "lon": [0.005]}), path)
    output = tmp_path / "matching.json"
    match(pilots, edges, costs, output, [10, 20, 30], 20)
    result = json.loads(output.read_text(encoding="utf-8"))
    assert result["within_m"]["20"] == 2
    assert result["covered_by_class_urban"][0][2:4] == [1, 800.0]
    assert result["covered_edge_count_deciles"] == [2.0] * 9
