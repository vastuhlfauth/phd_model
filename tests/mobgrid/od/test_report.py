import duckdb
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from mobgrid.od.report import (
    _accessibility,
    _local_density_shares,
    _resident_tertiles,
)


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
            "density_tertile": "sparse",
            "origins": 2,
            "p10": 0.5,
            "median": 2.5,
            "p90": 4.5,
        },
        {
            "minutes": 1,
            "density_tertile": "intermediate",
            "origins": 2,
            "p10": 31.0,
            "median": 35.0,
            "p90": 39.0,
        },
        {
            "minutes": 1,
            "density_tertile": "dense",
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
