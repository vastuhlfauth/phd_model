import duckdb
import pyarrow as pa
import pytest
from mobgrid.od.survey_check import (
    _build_survey_rows,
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
