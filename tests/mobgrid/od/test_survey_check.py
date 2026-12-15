import duckdb
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from mobgrid.od.config import load_od_config
from mobgrid.od.survey_check import (
    _build_model_rows,
    _build_survey_rows,
    _build_weighted_model_rows,
    _comparison_rows,
    _interpret_comparisons,
    _period_od_files,
    _summarize_model_rows,
    _weighted_quantiles,
    _write_survey_check_report,
    departure_period,
    distance_band,
)

SURVEY_CONFIG = load_od_config().survey_check


def test_departure_period_boundaries():
    bounds = SURVEY_CONFIG.departure_period_bounds_minutes
    assert departure_period(6 * 60 + 59, bounds) == "other"
    assert departure_period(7 * 60, bounds) == "am"
    assert departure_period(9 * 60 + 29, bounds) == "am"
    assert departure_period(9 * 60 + 30, bounds) == "interpeak"
    assert departure_period(16 * 60 + 29, bounds) == "interpeak"
    assert departure_period(16 * 60 + 30, bounds) == "pm"
    assert departure_period(18 * 60 + 59, bounds) == "pm"
    assert departure_period(19 * 60, bounds) == "other"


def test_departure_period_rejects_minutes_outside_a_day():
    with pytest.raises(ValueError, match="within one day"):
        departure_period(
            24 * 60, SURVEY_CONFIG.departure_period_bounds_minutes
        )


def test_distance_bands_use_lower_inclusive_edges_and_include_80_km():
    bands = SURVEY_CONFIG.distance_bands_km
    assert distance_band(0.99, bands) is None
    assert distance_band(1, bands) == "1–2"
    assert distance_band(2, bands) == "2–5"
    assert distance_band(5, bands) == "5–10"
    assert distance_band(10, bands) == "10–20"
    assert distance_band(20, bands) == "20–40"
    assert distance_band(40, bands) == "40–80"
    assert distance_band(80, bands) == "40–80"
    assert distance_band(80.01, bands) is None


def test_model_input_resolves_all_tile_partitions(tmp_path):
    output_base = tmp_path / "mode=car"
    first = (
        output_base
        / "period=free_flow"
        / "tile=N2400000E3400000"
        / "od.parquet"
    )
    second = (
        output_base
        / "period=free_flow"
        / "tile=N2450000E3450000"
        / "od.parquet"
    )
    for path in (first, second):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()

    assert _period_od_files(output_base, ("free_flow",)) == {
        "free_flow": (first, second)
    }


def test_interpretation_reflects_short_long_ratios_and_terminal_shares():
    comparisons = [
        {
            "region_scope": "france_excluding_idf",
            "weighting": "origin_residents_x_destination_jobs",
            "model_period": "am_school_term_weekday",
            "survey_period": "am",
            "distance_band": "1–2",
            "median_ratio": 0.8,
        },
        {
            "region_scope": "france_excluding_idf",
            "weighting": "origin_residents_x_destination_jobs",
            "model_period": "am_school_term_weekday",
            "survey_period": "am",
            "distance_band": "10–20",
            "median_ratio": 1.1,
        },
        {
            "region_scope": "france_excluding_idf",
            "weighting": "origin_residents_x_destination_jobs",
            "model_period": "am_school_term_weekday",
            "survey_period": "am",
            "distance_band": "40–80",
            "median_ratio": 1.2,
        },
    ]
    terminal_rows = [
        {
            "weighting": "unweighted",
            "distance_band": "1–2",
            "terminal_time_share": 0.4,
        },
        {
            "weighting": "unweighted",
            "distance_band": "40–80",
            "terminal_time_share": 0.1,
        },
    ]

    text = " ".join(
        _interpret_comparisons(comparisons, terminal_rows, SURVEY_CONFIG)
    )

    assert "AM" in text
    assert "under 10 km: 0.80" in text
    assert "10–40 km: 1.10" in text
    assert "40–80 km: 1.20" in text


def test_comparison_includes_all_requested_period_pairs():
    survey = [
        {"region_scope": "france_excluding_idf", "period": period,
         "distance_band": "1–2", "median": 10}
        for period in ("am", "interpeak", "pm")
    ]
    periods = (
        "am_school_term_weekday", "interpeak_school_term_weekday",
        "pm_school_term_weekday", "free_flow",
    )
    model = [
        {"period": period, "distance_band": "1–2", "weighting": "unweighted",
         "median": 12}
        for period in periods
    ]
    rows = _comparison_rows(survey, model)
    assert {(row["survey_period"], row["model_period"]) for row in rows} == {
        ("am", periods[0]), ("interpeak", periods[1]),
        ("pm", periods[2]), ("interpeak", "free_flow"),
    }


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
    assert result == [{
        "group_name": "a", "p25": 2.0, "median": 2.0, "p75": 3.0,
        "mean": pytest.approx(13 / 6),
    }]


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
        _build_survey_rows(connection, SURVEY_CONFIG)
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
            distance_bands=SURVEY_CONFIG.distance_bands_km,
        )
        columns = {
            row[0]
            for row in connection.execute("DESCRIBE model_check_rows").fetchall()
        }
        _build_weighted_model_rows(connection)
        quantiles, terminal, local_quantiles = _summarize_model_rows(connection)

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
    assert all(
        "DENSITECOM_ORI" not in row and "commune_density_code" not in row
        for row in local_quantiles
    )


def test_report_keeps_survey_commune_and_model_local_classes_separate(tmp_path):
    report_path = tmp_path / "report.md"
    figure_path = tmp_path / "figure.png"
    survey_rows = [
        {
            "region_scope": "france_excluding_idf",
            "period": "interpeak",
            "distance_band": "1–2",
            "p25": 10.0,
            "median": 12.0,
            "p75": 14.0,
            "mean": 12.5,
        }
    ]
    speed_rows = [
        {
            **survey_rows[0],
            "p25": 5.0,
            "median": 6.0,
            "p75": 7.0,
        }
    ]
    survey_density_rows = [
        {
            **survey_rows[0],
            "commune_density_code": "1",
            "median": 12.0,
        }
    ]
    model_rows = [
        {
            "period": "interpeak_school_term_weekday",
            "distance_band": "1–2",
            "weighting": "unweighted",
            "p25": 9.0,
            "median": 11.0,
            "p75": 13.0,
            "speed_p25": 5.0,
            "speed_median": 6.0,
            "speed_p75": 7.0,
            "mean": 11.5,
            "speed_mean": 6.5,
        }
    ]
    for survey_period, model_period in (
        ("am", "am_school_term_weekday"),
        ("pm", "pm_school_term_weekday"),
    ):
        survey_rows.append({**survey_rows[0], "period": survey_period})
        speed_rows.append({**speed_rows[0], "period": survey_period})
        model_rows.append({**model_rows[0], "period": model_period})
    model_rows.append({**model_rows[0], "period": "free_flow"})
    terminal_rows = [
        {
            "period": "interpeak_school_term_weekday",
            "distance_band": "1–2",
            "weighting": "unweighted",
            "local_density_class": "dense",
            "pairs": 4,
            "terminal_time_share": 0.25,
        }
    ]
    local_rows = [
        {
            "period": "interpeak_school_term_weekday",
            "distance_band": "1–2",
            "weighting": "unweighted",
            "local_density_class": "dense",
            "median": 11.0,
            "mean": 11.5,
        }
    ]

    _write_survey_check_report(
        report_path,
        figure_path,
        SURVEY_CONFIG,
        survey_rows,
        speed_rows,
        survey_density_rows,
        model_rows,
        terminal_rows,
        local_rows,
    )
    report = report_path.read_text(encoding="utf-8")
    assert figure_path.is_file()
    assert "Survey commune code" in report
    assert "Model local class" in report
    assert "| 1 | 12.0 | 12.5 | dense | 11.0 | 11.5 |" in report
    assert "Survey mean" in report
    assert "Model mean" in report
    duration_table = report.split("## 1.", 1)[1].split("## 2.", 1)[0]
    speed_table = report.split("## 2.", 1)[1].split("## 3.", 1)[0]
    for table in (duration_table, speed_table):
        for pair in (
            "| am | am_school_term_weekday |",
            "| interpeak | interpeak_school_term_weekday |",
            "| interpeak | free_flow |",
            "| pm | pm_school_term_weekday |",
        ):
            assert pair in table
    assert "no commune-scale category enters model calculations" in report
    assert "DENSITECOM_ORI" not in report.split(
        "## 3. Model terminal-time share", maxsplit=1
    )[1].split("## 4.", maxsplit=1)[0]
