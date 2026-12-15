import duckdb
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from mobgrid.od.survey_check import (
    _build_model_rows,
    _build_survey_rows,
    _build_weighted_model_rows,
    _summarize_model_rows,
    _weighted_quantiles,
    departure_period,
    distance_band,
)


def test_departure_period_boundaries():
    assert departure_period(6 * 60 + 59) == "other"
    assert departure_period(7 * 60) == "am"
    assert departure_period(9 * 60 + 29) == "am"
    assert departure_period(9 * 60 + 30) == "interpeak"
    assert departure_period(16 * 60 + 29) == "interpeak"
    assert departure_period(16 * 60 + 30) == "pm"
    assert departure_period(18 * 60 + 59) == "pm"
    assert departure_period(19 * 60) == "other"


def test_departure_period_rejects_minutes_outside_a_day():
    with pytest.raises(ValueError, match="within one day"):
        departure_period(24 * 60)


def test_distance_bands_use_lower_inclusive_edges_and_include_80_km():
    assert distance_band(0.99) is None
    assert distance_band(1) == "1–2"
    assert distance_band(2) == "2–5"
    assert distance_band(5) == "5–10"
    assert distance_band(10) == "10–20"
    assert distance_band(20) == "20–40"
    assert distance_band(40) == "40–80"
    assert distance_band(80) == "40–80"
    assert distance_band(80.01) is None


def test_weighted_quantiles_use_first_value_reaching_each_weight_threshold():
    with duckdb.connect() as connection:
        connection.register(
            "quantile_fixture",
            pa.table(
                {
                    "group_name": ["a", "a", "a"],
                    "value": [1.0, 2.0, 3.0],
                    "weight": [1.0, 3.0, 2.0],
                }
            ),
        )
        result = _weighted_quantiles(
            connection,
            source="quantile_fixture",
            group_columns=("group_name",),
            value_column="value",
            weight_column="weight",
        )
    assert result == [{"group_name": "a", "p25": 2.0, "median": 2.0, "p75": 3.0}]


def test_survey_filter_uses_trip_region_and_weekday_fields():
    with duckdb.connect() as connection:
        connection.register(
            "survey_all_trips",
            pa.table(
                {
                    "PAYS_ORI": [
                        "FRANCE",
                        "FRANCE",
                        "FRANCE",
                        "BELGIQUE",
                        "FRANCE",
                        "FRANCE",
                        "FRANCE",
                        "FRANCE",
                        "FRANCE",
                    ],
                    "REG_ORI": [
                        "Nouvelle-Aquitaine",
                        "Ile-de-France",
                        "Nouvelle-Aquitaine",
                        "Nouvelle-Aquitaine",
                        "Nouvelle-Aquitaine",
                        "Nouvelle-Aquitaine",
                        "Nouvelle-Aquitaine",
                        "Nouvelle-Aquitaine",
                        "Nouvelle-Aquitaine",
                    ],
                    "MDATE_jour": [
                        "lundi",
                        "mardi",
                        "samedi",
                        "lundi",
                        "lundi",
                        "lundi",
                        "lundi",
                        "lundi",
                        "lundi",
                    ],
                    "mtp": [3.1, 3.1, 3.1, 3.1, 3.2, 3.1, 3.1, 3.1, 3.1],
                    "DUREE": [
                        60.0,
                        60.0,
                        60.0,
                        60.0,
                        60.0,
                        0.0,
                        60.0,
                        60.0,
                        30.0,
                    ],
                    "MDISTTOT_fin": [
                        50.0,
                        50.0,
                        50.0,
                        50.0,
                        50.0,
                        50.0,
                        0.5,
                        81.0,
                        80.0,
                    ],
                    "MORIHDEP": ["07:00:00"] * 9,
                    "POND_JOUR": [2.0] * 9,
                    "DENSITECOM_ORI": [2, 1, 3, 2, 2, 2, 2, 2, 2],
                }
            ),
        )
        _build_survey_rows(connection)
        rows = connection.execute(
            """
            SELECT region_scope, period, distance_band, commune_density_code
            FROM survey_check_rows
            ORDER BY region_scope
            """
        ).fetchall()
    assert rows == [
        ("france_excluding_idf", "am", "40–80", "2"),
        ("nouvelle_aquitaine", "am", "40–80", "2"),
    ]


def test_model_summaries_use_network_distance_and_only_local_density(tmp_path):
    od_path = tmp_path / "od.parquet"
    origins_path = tmp_path / "origins.parquet"
    jobs_path = tmp_path / "jobs.parquet"
    density_path = tmp_path / "density.parquet"
    pq.write_table(
        pa.table(
            {
                "origin_cell": [1, 1],
                "destination_cell": [10, 20],
                "distance_10m": [100, 200],
                "time_10s": [120, 240],
                "network_time_10s": [60, 180],
            }
        ),
        od_path,
    )
    pq.write_table(
        pa.table({"cell_id": [1], "individuals": [100]}),
        origins_path,
    )
    pq.write_table(
        pa.table({"cell_id": [10, 20], "jobs": [3, 1]}),
        jobs_path,
    )
    pq.write_table(
        pa.table({"cell_id": [1], "density_class": ["dense"]}),
        density_path,
    )

    with duckdb.connect() as connection:
        _build_model_rows(
            connection,
            od_files=(od_path,),
            origins_path=origins_path,
            jobs_path=jobs_path,
            density_path=density_path,
            period="interpeak_school_term_weekday",
        )
        columns = {
            row[0]
            for row in connection.execute("DESCRIBE model_check_rows").fetchall()
        }
        _build_weighted_model_rows(connection)
        quantiles, terminal = _summarize_model_rows(connection)

    assert "local_density_class" in columns
    assert "DENSITECOM_ORI" not in columns
    assert "commune_density_code" not in columns
    one_km = next(
        row
        for row in quantiles
        if row["distance_band"] == "1–2" and row["weighting"] == "unweighted"
    )
    assert one_km["median"] == 20
    assert one_km["speed_median"] == 3
    one_km_terminal = next(
        row
        for row in terminal
        if row["distance_band"] == "1–2"
        and row["weighting"] == "unweighted"
    )
    assert one_km_terminal["local_density_class"] == "dense"
    assert one_km_terminal["terminal_time_share"] == 0.5
