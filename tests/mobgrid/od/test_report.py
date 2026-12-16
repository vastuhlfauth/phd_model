from pathlib import Path

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from mobgrid.energy.rates import load_energy_config
from mobgrid.od.report import (
    _accessibility,
    _accessibility_without_legs,
    _car_energy_per_km,
    _intra_cell_statistics,
    _local_density_shares,
    _require_current_run,
    _resident_tertiles,
    _terminal_leg_statistics,
    _walk_nearest_shares,
)


def test_walk_nearest_shares_weight_residents_and_count_missing_as_far(tmp_path):
    origins = pa.table({"cell_id": [1, 2, 3], "population": [10.0, 30.0, 60.0]})
    nearest = tmp_path / "nearest.parquet"
    pq.write_table(
        pa.table(
            {
                "origin_cell": [1, 2],
                "type": ["shop", "shop"],
                "rank": [1, 1],
                "time_10s": [30, 50],
            }
        ),
        nearest,
    )
    with duckdb.connect() as connection:
        connection.register("_od_report_origins", _resident_tertiles(origins))
        (row,) = _walk_nearest_shares(connection, (nearest,), ("shop",), (5, 10))

    assert row["shares"] == pytest.approx([0.1, 0.4])
    assert row["median_minutes"] == pytest.approx((5 + 500 / 60) / 2)


def test_accessibility_uses_residents_tertiles_and_zeroes_missing_bins(tmp_path):
    origins = pa.table(
        {
            "cell_id": [10, 20, 30, 40, 50, 60],
            "population": [1.0, 2.0, 3.0, 4.0, 5.0, 6.0],
        }
    )
    curves = tmp_path / "curves.parquet"
    pq.write_table(
        pa.table(
            {
                "origin_cell": [10, 20, 30, 40, 50, 60],
                "metric": ["time"] * 6,
                "type": ["jobs"] * 6,
                "bin": [0, 1, 0, 0, 0, 0],
                "count": [5.0, 20.0, 30.0, 40.0, 50.0, 60.0],
            }
        ),
        curves,
    )

    with duckdb.connect() as connection:
        connection.register("_od_report_origins", _resident_tertiles(origins))
        rows = _accessibility(connection, (curves,), (1,), 60)

    assert rows == [
        {
            "minutes": 1,
            "density_tertile": "low",
            "origins": 2,
            "p10": 0.5,
            "median": 2.5,
            "p90": 4.5,
        },
        {
            "minutes": 1,
            "density_tertile": "middle",
            "origins": 2,
            "p10": 31.0,
            "median": 35.0,
            "p90": 39.0,
        },
        {
            "minutes": 1,
            "density_tertile": "high",
            "origins": 2,
            "p10": 51.0,
            "median": 55.0,
            "p90": 59.0,
        },
    ]


def test_local_density_shares_use_cell_centres_and_population_weights(tmp_path):
    density_path = tmp_path / "density.parquet"
    origins_path = tmp_path / "origins.parquet"
    boundary_path = tmp_path / "boundary.parquet"
    cells = [500_004_000, 500_004_001, 500_004_002]
    pq.write_table(
        pa.table(
            {
                "cell_id": cells,
                "activity_density_4km_log": [0.0, 8.0, 6.0],
                "density_class": ["very_sparse", "dense", "intermediate"],
            }
        ),
        density_path,
    )
    pq.write_table(
        pa.table({"cell_id": cells, "individuals": [100.0, 300.0, 900.0]}),
        origins_path,
    )
    with duckdb.connect() as connection:
        connection.execute("LOAD spatial")
        pq.write_table(
            connection.execute(
                "SELECT ST_AsWKB(ST_MakeEnvelope(4000000, 5000000, "
                "4002000, 5001000)) AS geometry_wkb"
            ).to_arrow_table(),
            boundary_path,
        )
        rows = _local_density_shares(
            connection, density_path, origins_path, boundary_path, 1000
        )

    by_class = {row["density_class"]: row for row in rows}
    assert by_class["dense"]["cells"] == 1
    assert by_class["dense"]["cell_share"] == pytest.approx(0.5)
    assert by_class["dense"]["residents"] == pytest.approx(300.0)
    assert by_class["dense"]["resident_share"] == pytest.approx(0.75)
    assert by_class["very_sparse"]["cell_share"] == pytest.approx(0.5)
    assert by_class["very_sparse"]["resident_share"] == pytest.approx(0.25)
    assert by_class["intermediate"]["cells"] == 0


def test_accessibility_without_legs_uses_stored_network_times(tmp_path):
    origins = pa.table(
        {
            "cell_id": [10, 20, 30, 40, 50, 60],
            "population": [1.0, 2.0, 3.0, 4.0, 5.0, 6.0],
        }
    )
    od_path = tmp_path / "od.parquet"
    jobs_path = tmp_path / "jobs.parquet"
    pq.write_table(
        pa.table(
            {
                "origin_cell": [10, 20, 30, 40, 50, 60],
                "destination_cell": [101, 102, 103, 104, 105, 106],
                "network_time_10s": [0, 3, 6, 9, 12, 15],
            }
        ),
        od_path,
    )
    pq.write_table(
        pa.table(
            {
                "cell_id": [101, 102, 103, 104, 105, 106],
                "jobs": [5, 10, 15, 20, 25, 30],
            }
        ),
        jobs_path,
    )

    with duckdb.connect() as connection:
        connection.register("_od_report_origins", _resident_tertiles(origins))
        rows = _accessibility_without_legs(connection, (od_path,), jobs_path, (1, 2))

    by_key = {(row["minutes"], row["density_tertile"]): row["median"] for row in rows}
    assert by_key == {
        (1, "low"): 7.5,
        (1, "middle"): 0.0,
        (1, "high"): 0.0,
        (2, "low"): 7.5,
        (2, "middle"): 17.5,
        (2, "high"): 0.0,
    }


def test_terminal_leg_report_uses_configured_class_values():
    root = Path(__file__).resolve().parents[3]
    energy = load_energy_config(root / "config" / "energy.yaml")

    rows = _terminal_leg_statistics(energy)

    assert [row["density_class"] for row in rows] == [
        "dense",
        "intermediate",
        "sparse",
        "very_sparse",
    ]
    assert [row["car_walk_min"] for row in rows] == [1.7, 1.1, 1.2, 1.2]
    assert [row["parking_min"] for row in rows] == [5.0, 2.0, 0.5, 0.0]
    assert {row["bike_handling_min"] for row in rows} == {2.0}
    assert all(row["car_walk_energy_kj"] > 0 for row in rows)
    assert all(row["bike_handling_energy_kj"] > 0 for row in rows)


def test_car_energy_and_intra_cell_report_statistics_use_stored_rows(tmp_path):
    od_path = tmp_path / "od.parquet"
    density_path = tmp_path / "density.parquet"
    pq.write_table(
        pa.table(
            {
                "origin_cell": [10, 10, 20, 30],
                "destination_cell": [10, 20, 20, 30],
                "time_10s": [9, 10, 12, 15],
                "distance_10m": [100, 200, 300, 400],
                "energy_100j": [50, 100, 150, 200],
            }
        ),
        od_path,
    )
    pq.write_table(
        pa.table(
            {
                "cell_id": [10, 20, 30],
                "density_class": ["dense", "sparse", "intermediate"],
            }
        ),
        density_path,
    )

    with duckdb.connect() as connection:
        median_kj_per_km, pairs = _car_energy_per_km(
            connection, (od_path,), energy_unit_kj=0.1
        )
        intra = _intra_cell_statistics(connection, (od_path,), density_path)

    assert median_kj_per_km == pytest.approx(5.0)
    assert pairs == 4
    by_class = {row["density_class"]: row for row in intra}
    assert by_class["dense"]["median_minutes"] == pytest.approx(1.5)
    assert by_class["dense"]["median_distance_km"] == pytest.approx(1.0)
    assert by_class["sparse"]["median_minutes"] == pytest.approx(2.0)
    assert by_class["intermediate"]["median_minutes"] == pytest.approx(2.5)
    assert by_class["very_sparse"]["origins"] == 0


def test_report_rejects_runs_older_than_density_input(tmp_path):
    import os

    run = tmp_path / "run.json"
    density = tmp_path / "density.parquet"
    run.touch()
    density.touch()
    os.utime(run, ns=(1_000_000_000, 1_000_000_000))
    os.utime(density, ns=(2_000_000_000, 2_000_000_000))
    with pytest.raises(ValueError, match="rerun.*density"):
        _require_current_run(run, density, "bike")
