from datetime import date

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq

from mobgrid.osm import avatar_factors


def test_day_type_keeps_holiday_bridge_days_apart():
    public = {date(2024, 5, 8)}
    school = {date(2024, 5, 9)}
    assert avatar_factors.classify_day(date(2024, 5, 6), public, school) == "school-term-weekday"
    assert avatar_factors.classify_day(date(2024, 5, 7), public, school) == "school-holiday-weekday"
    assert avatar_factors.classify_day(date(2024, 5, 8), public, school) == "weekend-or-public-holiday"
    assert avatar_factors.classify_day(date(2024, 5, 11), public, school) == "weekend-or-public-holiday"


def test_calendar_covers_period_and_public_holiday_takes_precedence():
    table = avatar_factors.build_calendar(
        date(2024, 5, 6),
        date(2024, 5, 11),
        school_holidays={date(2024, 5, 7)},
        public_holidays={date(2024, 5, 8)},
    )
    rows = table.to_pylist()
    assert [row["day_type"] for row in rows] == [
        "school-term-weekday",
        "school-holiday-weekday",
        "weekend-or-public-holiday",
        "weekend-or-public-holiday",
        "weekend-or-public-holiday",
        "weekend-or-public-holiday",
    ]


def test_peak_factor_uses_inverse_speed_mean_and_daily_median(tmp_path):
    con = duckdb.connect()
    measures = pa.table(
        {
            "count_point_id": [1] * 10,
            "measure_start_local": pa.array(
                [
                    "2024-05-06T08:00:00",
                    "2024-05-06T08:06:00",
                    "2024-05-06T08:12:00",
                    "2024-05-06T08:18:00",
                    "2024-05-06T08:24:00",
                    "2024-05-07T08:00:00",
                    "2024-05-07T08:06:00",
                    "2024-05-07T08:12:00",
                    "2024-05-07T08:18:00",
                    "2024-05-07T08:24:00",
                ],
                type=pa.timestamp("s"),
            ),
            "speed_kmh": [40.0, 40.0, 40.0, 20.0, 20.0, 80.0, 80.0, 80.0, 80.0, 80.0],
            "speed_usable": [True] * 10,
            "speed_confidence": ["A", "A", "A", "D", "D", "A", "A", "A", "A", "A"],
        }
    )
    calendar = avatar_factors.build_calendar(
        date(2024, 5, 6),
        date(2024, 5, 7),
        school_holidays=set(),
        public_holidays=set(),
    )
    output = tmp_path / "factors.parquet"
    result = avatar_factors.compute_peak_factors(
        con,
        measures,
        calendar,
        station_ids=[1],
        references={1: 80.0},
        minimum_distinct_days=2,
        minimum_intervals_per_hour=5,
        output=output,
    )
    rows = pq.read_table(output).to_pylist()
    row = next(
        row
        for row in rows
        if row["day_type"] == "school-term-weekday" and row["local_hour"] == 8
    )
    assert row["mean_factor"] == 7.5
    assert row["distinct_days"] == 2
    assert row["interval_count"] == 10
    assert row["d_interval_share"] == 0.2
