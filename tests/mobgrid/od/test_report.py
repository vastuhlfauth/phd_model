import duckdb
import pyarrow as pa
import pyarrow.parquet as pq
from mobgrid.od.report import _accessibility, _resident_tertiles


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
