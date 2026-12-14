import duckdb
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
from mobgrid.energy.rates import load_energy_config
from mobgrid.od.density import _build_density_targets, classify_density
from mobgrid.osm.speed_fit import build_activity_density_4km


def test_density_classes_use_configured_activity_thresholds():
    thresholds = load_energy_config("config/energy.yaml").density_class_thresholds
    activity = np.array(
        [
            0.0,
            49.999,
            50.0,
            434.999,
            435.0,
            2199.999,
            2200.0,
        ]
    )

    classes = classify_density(np.log1p(activity), thresholds)

    assert classes.tolist() == [
        "very_sparse",
        "very_sparse",
        "sparse",
        "sparse",
        "intermediate",
        "intermediate",
        "dense",
    ]


def test_density_targets_include_points_and_use_representative_coordinates(tmp_path):
    points = tmp_path / "points.parquet"
    origins = tmp_path / "origins.parquet"
    destinations = tmp_path / "destinations.parquet"
    pq.write_table(pa.table({"cell_id": [100001, 100002], "x": [900., 1900.],
                             "y": [1100., 1100.]}), points)
    pq.write_table(pa.table({"cell_id": [100001, 100003]}), origins)
    pq.write_table(pa.table({"cell_id": [100001], "year": [2021],
                             "scenario": ["baseline"], "res": [1000]}), destinations)
    with duckdb.connect() as con:
        _build_density_targets(
            con, (origins,), destinations, points, 2021, "baseline", 1000, 1000
        )
        assert con.execute(
            "select cell_id, x, y from _od_density_targets order by cell_id"
        ).fetchall() == [
            (100001, 900., 1100.),
            (100002, 1900., 1100.),
            (100003, 3500., 1500.),
        ]
        con.execute(
            "create temp table activity as select 900.0 x, 1100.0 y, "
            "0::bigint gx, 1::bigint gy, 100.0 activity"
        )
        build_activity_density_4km(
            con, targets_table="_od_density_targets", activity_table="activity",
            output_table="density", target_id="cell_id", radius_m=4000,
            spatial_cell_m=1000,
        )
        actual = con.execute(
            "select activity_density_4km_log from density where cell_id=100002"
        ).fetchone()[0]
        assert actual == np.log1p(100 / (np.pi * 16))
