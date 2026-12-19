import duckdb
import pyarrow as pa
import pyarrow.parquet as pq
from mobgrid.od.national_atlas_report import _format, _summarize_product


def test_report_summarizes_metrics_and_null_nearest_by_department(tmp_path):
    atlas = tmp_path / "atlas.parquet"
    origins = tmp_path / "origins.parquet"
    pq.write_table(
        pa.table({
            "origin_cell": [1, 2],
            "individuals": pa.array([30, 60], type=pa.float32()),
            "jobs_within_15min": pa.array([10, 100], type=pa.float32()),
            "jobs_nearest_time_10s": pa.array(
                [None, 20], type=pa.uint16()
            ),
        }),
        atlas,
    )
    pq.write_table(
        pa.table({
            "cell_id": [1, 2],
            "department": ["01", "02"],
            "individuals": [30, 60],
            "ind": [30, 60],
        }),
        origins,
    )
    with duckdb.connect() as connection:
        count, nulls, metrics = _summarize_product(
            connection, atlas, origins, "ind"
        )
    assert count == 2
    assert nulls == {"jobs_nearest_time_10s": 1}
    assert metrics["jobs_within_15min"][0][0] == "01"
    assert metrics["jobs_within_15min"][0][1:] == (10.0, 10.0, 10.0)
    assert metrics["jobs_nearest_time_10s"][0] == ("01", None, None, None)
    assert _format(49, count=True) == "<50"
    assert _format(0, count=True) == "0.0"
