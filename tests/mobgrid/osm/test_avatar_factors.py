import subprocess
import sys
from datetime import date, datetime

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from mobgrid.osm import avatar_factors
from mobgrid.osm.config import load_network_config


def test_day_type_keeps_holiday_bridge_days_apart():
    public = {date(2024, 5, 8)}
    school = {date(2024, 5, 9)}
    assert (
        avatar_factors.classify_day(date(2024, 5, 6), public, school)
        == "school-term-weekday"
    )
    assert (
        avatar_factors.classify_day(date(2024, 5, 9), public, school)
        == "school-holiday-weekday"
    )
    assert (
        avatar_factors.classify_day(date(2024, 5, 8), public, school)
        == "weekend-or-public-holiday"
    )
    assert (
        avatar_factors.classify_day(date(2024, 5, 11), public, school)
        == "weekend-or-public-holiday"
    )


def test_calendar_covers_period_and_public_holiday_takes_precedence():
    table = avatar_factors.build_calendar(
        date(2024, 5, 6),
        date(2024, 5, 11),
        school_holidays={date(2024, 5, 7)},
        public_holidays={date(2024, 5, 7), date(2024, 5, 8)},
    )
    rows = table.to_pylist()
    assert [row["day_type"] for row in rows] == [
        "school-term-weekday",
        "weekend-or-public-holiday",
        "weekend-or-public-holiday",
        "school-term-weekday",
        "school-term-weekday",
        "weekend-or-public-holiday",
    ]


def test_peak_factor_uses_inverse_speed_mean_and_daily_median(tmp_path):
    con = duckdb.connect()
    measures = pa.table(
        {
            "count_point_id": [1] * 10,
            "measure_start_local": pa.array(
                [
                    datetime.fromisoformat(value)
                    for value in [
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
                    ]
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
    avatar_factors.compute_peak_factors(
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
    assert row["mean_factor"] == pytest.approx(1.9)
    assert row["daily_median_factor"] == pytest.approx(1.9)
    assert row["p15_factor"] == pytest.approx(1.27)
    assert row["p85_factor"] == pytest.approx(2.53)
    assert row["distinct_days"] == 2
    assert row["interval_count"] == 10
    assert row["d_interval_share"] == 0.2


def test_module_cli_exposes_help():
    result = subprocess.run(
        [sys.executable, "-m", "mobgrid.osm.avatar_factors", "--help"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert "usage:" in result.stdout


def test_daily_percentiles_are_not_weighted_by_interval_count():
    con = duckdb.connect()
    moments = [
        datetime(2024, 5, day, 8, minute * 6)
        for day, count in [(6, 5), (7, 10), (8, 4)]
        for minute in range(count)
    ]
    measures = pa.table(
        {
            "count_point_id": [1] * 19,
            "measure_start_local": moments,
            "speed_kmh": [40.0] * 5 + [80.0] * 10 + [20.0] * 4,
            "speed_usable": [True] * 19,
            "speed_confidence": ["A"] * 19,
        }
    )
    calendar = avatar_factors.build_calendar(
        date(2024, 5, 6),
        date(2024, 5, 8),
        school_holidays=set(),
        public_holidays=set(),
    )
    factors = avatar_factors.compute_peak_factors(
        con,
        measures,
        calendar,
        station_ids=[1],
        references={1: 80.0},
        minimum_distinct_days=2,
        minimum_intervals_per_hour=5,
    )
    row = next(
        row
        for row in factors.to_pylist()
        if row["day_type"] == "school-term-weekday" and row["local_hour"] == 8
    )
    assert row["mean_factor"] == pytest.approx(36 / 19)
    assert row["daily_median_factor"] == pytest.approx(2)
    assert row["distinct_days"] == 2
    assert row["interval_count"] == 19
    too_few = avatar_factors.compute_peak_factors(
        con,
        measures,
        calendar,
        station_ids=[1],
        references={1: 80.0},
        minimum_distinct_days=3,
        minimum_intervals_per_hour=5,
    )
    row = next(
        row
        for row in too_few.to_pylist()
        if row["day_type"] == "school-term-weekday" and row["local_hour"] == 8
    )
    assert row["mean_factor"] is None


def test_module_cli_does_not_silently_run_incomplete_pipeline():
    result = subprocess.run(
        [sys.executable, "-m", "mobgrid.osm.avatar_factors", "all"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode != 0
    assert "P2 pipeline is not ready" in result.stderr


def test_network_config_loads_peak_factors():
    config = load_network_config("config/network.yaml")
    assert config.avatar is not None
    assert config.avatar.peak_factors is not None
    assert config.avatar.peak_factors.default_reference == "b"
