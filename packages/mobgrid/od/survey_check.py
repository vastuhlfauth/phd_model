"""EMP 2019 inputs and statistics for the section 12/13 car-time check."""

from __future__ import annotations

import argparse
import math
import os
import statistics
from collections.abc import Sequence
from pathlib import Path

import duckdb

from mobgrid.od.config import (
    OdConfig,
    SurveyCheckConfig,
    SurveyDistanceBand,
    load_od_config,
)
from mobgrid.od.store import _parquet_sources

_REGION_SCOPE_FRANCE_EX_IDF = "france_excluding_idf"
_REGION_SCOPE_NOUVELLE_AQUITAINE = "nouvelle_aquitaine"
_MODEL_PERIODS = (
    "free_flow",
    "am_school_term_weekday",
    "interpeak_school_term_weekday",
    "pm_school_term_weekday",
)
_MODEL_WEIGHTINGS = ("unweighted", "origin_residents_x_destination_jobs")


def departure_period(
    minute_of_day: int, bounds: dict[str, tuple[int, int]]
) -> str:
    """Assign a departure minute to an AVATAR period (minutes since midnight)."""
    if not 0 <= minute_of_day < 24 * 60:
        raise ValueError("minute_of_day must be within one day")
    for period, (start, end) in bounds.items():
        if start <= minute_of_day < end:
            return period
    return "other"


def distance_band(
    distance_km: float, bands: Sequence[SurveyDistanceBand]
) -> str | None:
    """Return a survey-distance band in kilometres, with 80 km included."""
    if not math.isfinite(distance_km):
        return None
    for index, band in enumerate(bands):
        if band.lower_km <= distance_km < band.upper_km or (
            index == len(bands) - 1 and distance_km == band.upper_km
        ):
            return band.label
    return None


def _weighted_quantiles(
    connection: duckdb.DuckDBPyConnection,
    *,
    source: str,
    group_columns: Sequence[str],
    value_column: str,
    weight_column: str,
) -> list[dict[str, object]]:
    """Return weighted means and first-value quantiles (section 9.9)."""
    if not group_columns:
        raise ValueError("weighted quantiles require at least one grouping column")
    groups = ", ".join(group_columns)
    rows = connection.execute(
        f"""
        WITH grouped AS (
            SELECT {groups},
                CAST({value_column} AS DOUBLE) AS value,
                SUM(CAST({weight_column} AS DOUBLE)) AS value_weight
            FROM {source}
            WHERE {value_column} IS NOT NULL
              AND {weight_column} IS NOT NULL
              AND isfinite(CAST({value_column} AS DOUBLE))
              AND isfinite(CAST({weight_column} AS DOUBLE))
              AND CAST({weight_column} AS DOUBLE) > 0
            GROUP BY {groups}, CAST({value_column} AS DOUBLE)
        ),
        ranked AS (
            SELECT {groups}, value, value_weight,
                SUM(value_weight) OVER (
                    PARTITION BY {groups}
                    ORDER BY value
                    ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
                ) AS cumulative_weight,
                SUM(value_weight) OVER (PARTITION BY {groups}) AS total_weight
            FROM grouped
        )
        SELECT {groups},
            min(value) FILTER (
                WHERE cumulative_weight >= total_weight * 0.25
            ) AS p25,
            min(value) FILTER (
                WHERE cumulative_weight >= total_weight * 0.50
            ) AS median,
            min(value) FILTER (
                WHERE cumulative_weight >= total_weight * 0.75
            ) AS p75,
            sum(value * value_weight) / sum(value_weight) AS mean
        FROM ranked
        GROUP BY {groups}
        ORDER BY {groups}
        """
    ).fetchall()
    names = (*group_columns, "p25", "median", "p75", "mean")
    return [dict(zip(names, row, strict=True)) for row in rows]


def _distance_band_sql(
    distance: str, bands: Sequence[SurveyDistanceBand]
) -> str:
    clauses = [
        f"WHEN {distance} >= {band.lower_km} "
        f"AND {distance} < {band.upper_km} "
        f"THEN {_sql_literal(band.label)}"
        for band in bands[:-1]
    ]
    final_band = bands[-1]
    clauses.append(
        f"WHEN {distance} >= {final_band.lower_km} "
        f"AND {distance} <= {final_band.upper_km} "
        f"THEN {_sql_literal(final_band.label)}"
    )
    return "CASE " + " ".join(clauses) + " ELSE NULL END"


def _survey_period_sql(
    minutes: str, bounds: dict[str, tuple[int, int]]
) -> str:
    clauses = " ".join(
        f"WHEN {minutes} >= {start} AND {minutes} < {end} "
        f"THEN '{period}'"
        for period, (start, end) in bounds.items()
    )
    return f"""
        CASE
            {clauses}
            ELSE 'other'
        END
    """


def _sql_literal(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _build_survey_rows(
    connection: duckdb.DuckDBPyConnection, config: SurveyCheckConfig
) -> None:
    """Filter EMP car-driver trips; commune density remains survey-only."""
    departure_minute = """
        date_part('hour', TRY_CAST(MORIHDEP AS TIME)) * 60
        + date_part('minute', TRY_CAST(MORIHDEP AS TIME))
    """
    distance = "TRY_CAST(MDISTTOT_fin AS DOUBLE)"
    duration = "TRY_CAST(DUREE AS DOUBLE)"
    weekdays = ", ".join(_sql_literal(day) for day in config.weekdays)
    car_driver_modes = ", ".join(str(mode) for mode in config.car_driver_mtp)
    country_label = _sql_literal(config.country_label.upper())
    idf_region_label = _sql_literal(config.idf_region_label)
    target_region_label = _sql_literal(config.nouvelle_aquitaine_region_label)
    connection.execute(f"""
        CREATE OR REPLACE TEMP TABLE survey_check_rows AS
        WITH eligible AS (
            SELECT
                trim(REG_ORI) AS origin_region,
                {_survey_period_sql(
                    departure_minute, config.departure_period_bounds_minutes
                )} AS period,
                {_distance_band_sql(distance, config.distance_bands_km)}
                    AS distance_band,
                {duration} AS duration_min,
                {distance} AS distance_km,
                {distance} * 60 / {duration} AS speed_kmh,
                TRY_CAST(POND_JOUR AS DOUBLE) AS weight,
                CASE
                    WHEN TRY_CAST(DENSITECOM_ORI AS INTEGER) BETWEEN 1 AND 4
                        THEN CAST(TRY_CAST(DENSITECOM_ORI AS INTEGER) AS VARCHAR)
                    ELSE 'unknown'
                END AS commune_density_code
            FROM survey_all_trips
            WHERE upper(trim(PAYS_ORI)) = {country_label}
              AND trim(REG_ORI) IS NOT NULL
              AND trim(REG_ORI) NOT IN ('', '99999', {idf_region_label})
              AND lower(trim(MDATE_jour)) IN ({weekdays})
              AND TRY_CAST(mtp AS DOUBLE) IN ({car_driver_modes})
              AND {duration} > 0
              AND {distance} BETWEEN
                  {config.distance_bands_km[0].lower_km}
                  AND {config.distance_bands_km[-1].upper_km}
              AND {distance} * 60 / {duration} <= {config.max_car_speed_kmh}
              AND TRY_CAST(POND_JOUR AS DOUBLE) > 0
              AND TRY_CAST(MORIHDEP AS TIME) IS NOT NULL
        )
        SELECT '{_REGION_SCOPE_FRANCE_EX_IDF}' AS region_scope, *
        FROM eligible
        WHERE distance_band IS NOT NULL
        UNION ALL
        SELECT {_sql_literal(_REGION_SCOPE_NOUVELLE_AQUITAINE)} AS region_scope, *
        FROM eligible
        WHERE distance_band IS NOT NULL
          AND origin_region = {target_region_label}
    """)


def _build_model_rows(
    connection: duckdb.DuckDBPyConnection,
    *,
    od_files: Sequence[Path],
    origins_path: Path,
    jobs_path: Path,
    density_path: Path,
    period: str,
    distance_bands: Sequence[SurveyDistanceBand],
) -> None:
    """Build model pairs using network distance and local origin density only."""
    if period not in _MODEL_PERIODS:
        raise ValueError(f"unsupported model period: {period}")
    od_source = _parquet_sources(tuple(od_files))
    origins_source = _parquet_sources((origins_path,))
    jobs_source = _parquet_sources((jobs_path,))
    density_source = _parquet_sources((density_path,))
    connection.execute(f"""
        CREATE OR REPLACE TEMP VIEW model_check_rows AS
        WITH source_rows AS (
            SELECT
                od.origin_cell,
                od.destination_cell,
                od.distance_10m * 0.01 AS network_distance_km,
                od.time_10s / 6.0 AS duration_min,
                od.network_time_10s / 6.0 AS network_time_min,
                o.individuals::DOUBLE AS origin_residents,
                coalesce(j.jobs, 0)::DOUBLE AS destination_jobs,
                d.density_class AS local_density_class
            FROM read_parquet({od_source}) od
            JOIN read_parquet({origins_source}) o
                ON o.cell_id = od.origin_cell
            LEFT JOIN read_parquet({jobs_source}) j
                ON j.cell_id = od.destination_cell
            JOIN read_parquet({density_source}) d
                ON d.cell_id = od.origin_cell
            WHERE od.distance_10m * 0.01 BETWEEN
                {distance_bands[0].lower_km}
                AND {distance_bands[-1].upper_km}
        )
        SELECT
            '{period}' AS period,
            origin_cell,
            destination_cell,
            {_distance_band_sql("network_distance_km", distance_bands)}
                AS distance_band,
            network_distance_km,
            duration_min,
            network_time_min,
            network_distance_km * 60 / duration_min AS speed_kmh,
            origin_residents,
            destination_jobs,
            local_density_class
        FROM source_rows
    """)
    invalid_rows = connection.execute("""
        SELECT count(*)
        FROM model_check_rows
        WHERE duration_min <= 0
           OR network_time_min > duration_min
           OR origin_residents IS NULL OR origin_residents < 0
           OR destination_jobs < 0
           OR local_density_class IS NULL
           OR local_density_class NOT IN (
               'dense', 'intermediate', 'sparse', 'very_sparse'
           )
    """).fetchone()
    if invalid_rows is None or int(invalid_rows[0]) > 0:
        raise ValueError("model O-D rows have invalid time or local density values")


def _build_weighted_model_rows(
    connection: duckdb.DuckDBPyConnection,
) -> None:
    connection.execute("""
        CREATE OR REPLACE TEMP VIEW model_check_weighted AS
        SELECT period, distance_band, duration_min, speed_kmh,
            network_time_min, local_density_class,
            'unweighted' AS weighting, 1.0::DOUBLE AS weight
        FROM model_check_rows
        UNION ALL
        SELECT period, distance_band, duration_min, speed_kmh,
            network_time_min, local_density_class,
            'origin_residents_x_destination_jobs' AS weighting,
            origin_residents * destination_jobs AS weight
        FROM model_check_rows
    """)


def _summarize_model_rows(
    connection: duckdb.DuckDBPyConnection,
) -> tuple[
    list[dict[str, object]],
    list[dict[str, object]],
    list[dict[str, object]],
]:
    """Summarize model duration/speed and terminal-time shares by local class."""
    groups = ("period", "distance_band", "weighting")
    duration_rows = _weighted_quantiles(
        connection,
        source="model_check_weighted",
        group_columns=groups,
        value_column="duration_min",
        weight_column="weight",
    )
    speed_rows = _weighted_quantiles(
        connection,
        source="model_check_weighted",
        group_columns=groups,
        value_column="speed_kmh",
        weight_column="weight",
    )
    speeds = {
        tuple(row[name] for name in groups): row
        for row in speed_rows
    }
    quantiles = []
    for row in duration_rows:
        key = tuple(row[name] for name in groups)
        speed = speeds[key]
        quantiles.append(
            {
                **row,
                "speed_p25": speed["p25"],
                "speed_median": speed["median"],
                "speed_p75": speed["p75"],
                "speed_mean": speed["mean"],
            }
        )
    terminal_rows = connection.execute("""
        SELECT period, distance_band, weighting, local_density_class,
            count(*) AS pairs,
            sum((duration_min - network_time_min) * weight)
                / sum(duration_min * weight) AS terminal_time_share
        FROM model_check_weighted
        WHERE weight > 0
        GROUP BY period, distance_band, weighting, local_density_class
        ORDER BY period, distance_band, weighting, local_density_class
    """).fetchall()
    terminal_names = (
        "period",
        "distance_band",
        "weighting",
        "local_density_class",
        "pairs",
        "terminal_time_share",
    )
    local_duration_rows = _weighted_quantiles(
        connection,
        source="model_check_weighted",
        group_columns=(*groups, "local_density_class"),
        value_column="duration_min",
        weight_column="weight",
    )
    return quantiles, [
        dict(zip(terminal_names, row, strict=True)) for row in terminal_rows
    ], local_duration_rows


def _format_number(value: object, digits: int = 1) -> str:
    if value is None:
        return "—"
    return f"{float(value):.{digits}f}"


def _markdown_table(
    headers: Sequence[str], rows: Sequence[Sequence[object]]
) -> list[str]:
    lines = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for row in rows:
        cells = [str(value).replace("|", "\\|").replace("\n", " ") for value in row]
        lines.append("| " + " | ".join(cells) + " |")
    return lines


def _model_period_for_survey(period: str) -> str:
    return {
        "am": "am_school_term_weekday",
        "interpeak": "interpeak_school_term_weekday",
        "pm": "pm_school_term_weekday",
    }[period]


def _period_od_files(
    output_base: Path, periods: Sequence[str]
) -> dict[str, tuple[Path, ...]]:
    files_by_period = {
        period: tuple(
            sorted((output_base / f"period={period}").glob("tile=*/od.parquet"))
        )
        for period in periods
    }
    missing = [period for period, files in files_by_period.items() if not files]
    if missing:
        raise FileNotFoundError(
            f"missing car O-D tile partitions for period={missing[0]}"
        )
    return files_by_period


def _comparison_rows(
    survey_rows: Sequence[dict[str, object]],
    model_rows: Sequence[dict[str, object]],
) -> list[dict[str, object]]:
    survey_by_key = {
        (row["region_scope"], row["period"], row["distance_band"]): row
        for row in survey_rows
    }
    model_by_key = {
        (row["period"], row["distance_band"], row["weighting"]): row
        for row in model_rows
    }
    combinations = (
        ("am", _model_period_for_survey("am")),
        ("interpeak", _model_period_for_survey("interpeak")),
        ("interpeak", "free_flow"),
        ("pm", _model_period_for_survey("pm")),
    )
    results: list[dict[str, object]] = []
    for scope in (
        _REGION_SCOPE_FRANCE_EX_IDF,
        _REGION_SCOPE_NOUVELLE_AQUITAINE,
    ):
        for survey_period, model_period in combinations:
            survey_by_band = {
                key[2]: row
                for key, row in survey_by_key.items()
                if key[:2] == (scope, survey_period)
            }
            for band, survey in survey_by_band.items():
                for weighting in _MODEL_WEIGHTINGS:
                    model = model_by_key.get((model_period, band, weighting))
                    if model is None:
                        continue
                    survey_median = survey["median"]
                    model_median = model["median"]
                    ratio = (
                        float(model_median) / float(survey_median)
                        if survey_median and model_median is not None
                        else None
                    )
                    results.append(
                        {
                            "region_scope": scope,
                            "survey_period": survey_period,
                            "model_period": model_period,
                            "distance_band": band,
                            "weighting": weighting,
                            "survey": survey,
                            "model": model,
                            "median_ratio": ratio,
                        }
                    )
    return results


def _interpret_comparisons(
    comparison_rows: Sequence[dict[str, object]],
    terminal_rows: Sequence[dict[str, object]],
    config: SurveyCheckConfig,
) -> list[str]:
    bands = config.distance_bands_km
    short_end, long_start = config.interpretation_breaks_km
    groups = (
        (
            f"under {short_end:g} km",
            {b.label for b in bands if b.upper_km <= short_end},
        ),
        (
            f"{short_end:g}–{long_start:g} km",
            {
                b.label for b in bands
                if b.lower_km >= short_end and b.upper_km <= long_start
            },
        ),
        (
            f"{long_start:g}–{bands[-1].upper_km:g} km",
            {b.label for b in bands if b.lower_km >= long_start},
        ),
    )
    lines = [
        "Below, each value is the median of the band-specific model/survey "
        "median-duration ratios within that group, using residents × jobs "
        "model weights; below 1 means faster, above 1 slower. Bands are "
        "equally weighted in this descriptive summary."
    ]
    for scope in (_REGION_SCOPE_FRANCE_EX_IDF, _REGION_SCOPE_NOUVELLE_AQUITAINE):
        for period in ("am", "interpeak", "pm"):
            period_rows = [
                row for row in comparison_rows
                if row["region_scope"] == scope
                and row["survey_period"] == period
                and row["model_period"] == _model_period_for_survey(period)
                and row["weighting"] == "origin_residents_x_destination_jobs"
                and row["median_ratio"] is not None
            ]
            parts = []
            for label, band_labels in groups:
                ratios = [
                    float(row["median_ratio"])
                    for row in period_rows if row["distance_band"] in band_labels
                ]
                value = f"{statistics.median(ratios):.2f}" if ratios else "unavailable"
                parts.append(f"{label}: {value}")
            lines.append(f"- {scope}, {period.upper()}: " + "; ".join(parts) + ".")
    short_shares = [
        float(row["terminal_time_share"]) for row in terminal_rows
        if row["weighting"] == "origin_residents_x_destination_jobs"
        and row["period"] != "free_flow"
        and row["distance_band"] in groups[0][1]
    ]
    long_shares = [
        float(row["terminal_time_share"]) for row in terminal_rows
        if row["weighting"] == "origin_residents_x_destination_jobs"
        and row["period"] != "free_flow"
        and row["distance_band"] in groups[2][1]
    ]
    if short_shares and long_shares:
        lines.append(
            "The median of the weighted period/band/local-class terminal shares "
            f"is {statistics.median(short_shares):.0%} {groups[0][0]} and "
            f"{statistics.median(long_shares):.0%} at {groups[2][0]}. "
            "Terminal legs/parking and network speeds/peak factors may "
            "respectively affect short and long trips; these shares do not "
            "establish the cause of the gap."
        )
    else:
        lines.append(
            "Table 3 shows terminal shares; the comparison does not establish "
            "whether short-trip terminal legs or long-trip network speeds and "
            "peak factors cause the gap."
        )
    lines.append(
        "Declared durations are rounded and include unreported waits; small "
        "gaps should not be over-read."
    )
    return lines


def _write_survey_check_figure(
    path: Path,
    config: SurveyCheckConfig,
    comparison_rows: Sequence[dict[str, object]],
) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    periods = ("am", "interpeak", "pm")
    scope_labels = {
        _REGION_SCOPE_FRANCE_EX_IDF: "France excluding Île-de-France",
        _REGION_SCOPE_NOUVELLE_AQUITAINE: "Nouvelle-Aquitaine",
    }
    bands = [band.label for band in config.distance_bands_km]
    figure, axes = plt.subplots(1, 3, figsize=(16, 5), sharey=True)
    for axis, period in zip(axes, periods, strict=True):
        x_positions = list(range(len(bands)))
        for scope, scope_label in scope_labels.items():
            values = {
                str(row["distance_band"]): float(row["survey"]["median"])
                for row in comparison_rows
                if row["region_scope"] == scope
                and row["survey_period"] == period
                and row["model_period"] == _model_period_for_survey(period)
                and row["weighting"] == "unweighted"
            }
            axis.plot(
                x_positions,
                [values.get(band, math.nan) for band in bands],
                marker="o",
                label=f"Survey: {scope_label}",
            )
        model_periods = [_model_period_for_survey(period)]
        if period == "interpeak":
            model_periods.append("free_flow")
        for model_period in model_periods:
            for weighting in _MODEL_WEIGHTINGS:
                values = {
                    str(row["distance_band"]): float(row["model"]["median"])
                    for row in comparison_rows
                    if row["region_scope"] == _REGION_SCOPE_FRANCE_EX_IDF
                    and row["survey_period"] == period
                    and row["model_period"] == model_period
                    and row["weighting"] == weighting
                }
                weight_label = (
                    "unweighted"
                    if weighting == "unweighted"
                    else "residents × jobs"
                )
                label = (
                    f"Model: {model_period.replace('_school_term_weekday', '')}, "
                    f"{weight_label}"
                )
                axis.plot(
                    x_positions,
                    [values.get(band, math.nan) for band in bands],
                    marker="s",
                    linestyle="--" if model_period == "free_flow" else "-",
                    label=label,
                )
        axis.set_title(period.capitalize())
        axis.set_xticks(x_positions, bands)
        axis.set_xlabel("Distance band (km)")
        axis.grid(True, alpha=0.25)
    axes[0].set_ylabel("Median duration (minutes)")
    axes[-1].legend(fontsize="small", loc="best")
    figure.suptitle(
        "EMP 2019 declared car-driver duration vs Gironde 2021 model\n"
        "Survey commune classes are not used in model summaries"
    )
    figure.tight_layout()
    path.parent.mkdir(parents=True, exist_ok=True)
    figure.savefig(path, dpi=160)
    plt.close(figure)


def _density_comparison_rows(
    survey_rows: Sequence[dict[str, object]],
    model_rows: Sequence[dict[str, object]],
) -> list[list[object]]:
    survey = {
        (
            r["region_scope"], r["period"], r["distance_band"],
            r["commune_density_code"],
        ): r
        for r in survey_rows
    }
    model = {
        (r["period"], r["distance_band"], r["weighting"], r["local_density_class"]): r
        for r in model_rows
    }
    groups = sorted({key[:3] for key in survey})
    result: list[list[object]] = []
    for scope, period, band in groups:
        model_periods = (
            [_model_period_for_survey(str(period))]
            if period in ("am", "interpeak", "pm")
            else []
        )
        if period == "interpeak":
            model_periods.append("free_flow")
        available = [
            (p, w) for p in model_periods for w in _MODEL_WEIGHTINGS
            if any(key[:3] == (p, band, w) for key in model)
        ]
        if not available:
            available = [("—", "—")]
        codes = ["1", "2", "3", "4"]
        classes = ["dense", "intermediate", "sparse", "very_sparse"]
        if (scope, period, band, "unknown") in survey:
            codes.append("unknown")
            classes.append("—")
        for model_period, weighting in available:
            for code, local_class in zip(codes, classes, strict=True):
                s = survey.get((scope, period, band, code))
                m = model.get((model_period, band, weighting, local_class))
                result.append([
                    scope, period, model_period, band, weighting,
                    code, _format_number(s["median"] if s else None),
                    _format_number(s["mean"] if s else None),
                    local_class, _format_number(m["median"] if m else None),
                    _format_number(m["mean"] if m else None),
                ])
    return result


def _write_survey_check_report(
    report_path: Path,
    figure_path: Path,
    config: SurveyCheckConfig,
    survey_duration_rows: Sequence[dict[str, object]],
    survey_speed_rows: Sequence[dict[str, object]],
    survey_density_rows: Sequence[dict[str, object]],
    model_duration_rows: Sequence[dict[str, object]],
    model_terminal_rows: Sequence[dict[str, object]],
    model_local_rows: Sequence[dict[str, object]],
) -> None:
    comparisons = _comparison_rows(survey_duration_rows, model_duration_rows)
    figure_reference = os.path.relpath(figure_path, report_path.parent).replace(
        "\\", "/"
    )

    def comparison_table(metric: str) -> list[list[object]]:
        rows = []
        for row in comparisons:
            survey = row["survey"]
            model_key = "speed_" if metric == "speed" else ""
            survey_values = {
                "p25": survey["p25"],
                "median": survey["median"],
                "mean": survey["mean"],
                "p75": survey["p75"],
            }
            model_values = {
                "p25": row["model"][f"{model_key}p25"]
                if metric == "speed"
                else row["model"]["p25"],
                "median": row["model"][f"{model_key}median"]
                if metric == "speed"
                else row["model"]["median"],
                "mean": row["model"][f"{model_key}mean"]
                if metric == "speed"
                else row["model"]["mean"],
                "p75": row["model"][f"{model_key}p75"]
                if metric == "speed"
                else row["model"]["p75"],
            }
            survey_speed = next(
                (
                    speed
                    for speed in survey_speed_rows
                    if speed["region_scope"] == row["region_scope"]
                    and speed["period"] == row["survey_period"]
                    and speed["distance_band"] == row["distance_band"]
                ),
                None,
            )
            if metric == "speed":
                if survey_speed is None:
                    continue
                survey_values = {
                    "p25": survey_speed["p25"],
                    "median": survey_speed["median"],
                    "mean": survey_speed["mean"],
                    "p75": survey_speed["p75"],
                }
            ratio = row["median_ratio"]
            if metric == "speed" and survey_values["median"]:
                ratio = float(model_values["median"]) / float(
                    survey_values["median"]
                )
            rows.append(
                [
                    row["region_scope"],
                    row["survey_period"],
                    row["model_period"],
                    row["distance_band"],
                    row["weighting"],
                    *(
                        _format_number(survey_values[k])
                        for k in ("p25", "median", "mean", "p75")
                    ),
                    *(
                        _format_number(model_values[k])
                        for k in ("p25", "median", "mean", "p75")
                    ),
                    _format_number(ratio, 2),
                ]
            )
        return rows

    lines = [
        "# S10c. Door-to-door car times against EMP 2019",
        "",
        "State 2021, Gironde pilot. EMP trips are car-driver trips on weekdays, "
        "weighted by `POND_JOUR`; filters are positive `DUREE`, 1–80 km "
        "`MDISTTOT_fin`, and speed no greater than "
        f"{config.max_car_speed_kmh:g} km/h (section 9.9).",
        "",
        "EMP scopes are France excluding Île-de-France and Nouvelle-Aquitaine. "
        "Model distance bands use network distance without terminal walks; model "
        "duration includes door-to-door terminal time. Model pair summaries are "
        "reported both unweighted and weighted by origin residents × destination jobs.",
        "",
        "The model uses its local density class only. EMP `DENSITECOM_ORI` is "
        "used only to stratify survey rows, never as a model category.",
        "",
        f"![Median survey and model duration by period]({figure_reference})",
        "",
        "## 1. Median duration (minutes)",
        "",
        "Free flow is compared with interpeak survey trips and is shown alongside "
        "the interpeak model. Survey values are weighted quantiles.",
        "",
        *_markdown_table(
            [
                "Survey scope",
                "Survey period",
                "Model period",
                "Band (km)",
                "Model weighting",
                "Survey P25",
                "Survey median",
                "Survey mean",
                "Survey P75",
                "Model P25",
                "Model median",
                "Model mean",
                "Model P75",
                "Model/survey median",
            ],
            comparison_table("duration"),
        ),
        "",
        "## 2. Median door-to-door speed (km/h)",
        "",
        *_markdown_table(
            [
                "Survey scope",
                "Survey period",
                "Model period",
                "Band (km)",
                "Model weighting",
                "Survey P25",
                "Survey median",
                "Survey mean",
                "Survey P75",
                "Model P25",
                "Model median",
                "Model mean",
                "Model P75",
                "Model/survey median",
            ],
            comparison_table("speed"),
        ),
        "",
        "## 3. Model terminal-time share by local density class",
        "",
        "This model-side table contains only the local class, not EMP commune density.",
        "",
        *_markdown_table(
            [
                "Model period",
                "Band (km)",
                "Model weighting",
                "Local density class",
                "Pairs",
                "Terminal-time share",
            ],
            [
                [
                    row["period"],
                    row["distance_band"],
                    row["weighting"],
                    row["local_density_class"],
                    row["pairs"],
                    _format_number(float(row["terminal_time_share"]) * 100, 1)
                    + "%",
                ]
                for row in model_terminal_rows
            ],
        ),
        "",
        "## 4. Survey commune class and model local class (orientation only)",
        "",
        "The following are different classifications: survey `DENSITECOM_ORI` "
        "is an EMP commune category; `local_density_class` is computed locally "
        "for the model. They are side by side for orientation only, not matched "
        "categories; no commune-scale category enters model calculations. "
        "Survey values are repeated across model weightings and model values "
        "across survey scopes. Unknown survey codes are shown separately.",
        "",
        *_markdown_table(
            [
                "Survey scope",
                "Survey period",
                "Model period",
                "Band (km)",
                "Model weighting",
                "Survey commune code",
                "Survey median (min)",
                "Survey mean (min)",
                "Model local class",
                "Model median (min)",
                "Model mean (min)",
            ],
            _density_comparison_rows(survey_density_rows, model_local_rows),
        ),
        "",
        "## Interpretation",
        "",
        *_interpret_comparisons(comparisons, model_terminal_rows, config),
        "",
    ]
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text("\n".join(lines), encoding="utf-8")
    _write_survey_check_figure(figure_path, config, comparisons)


def generate_survey_check(
    state: int, area: str, *, root: Path = Path(".")
) -> Path:
    """Write EMP/model comparisons for state and area from existing products."""
    root = root.resolve()
    od_config: OdConfig = load_od_config(root / "config" / "od.yaml")
    config = od_config.survey_check
    if state not in od_config.od_states:
        raise ValueError(f"unsupported O-D state: {state}")
    if area != "pilot":
        raise ValueError(f"unsupported O-D area: {area!r}")

    from mobgrid.budget.emp2019 import extract_tables, register_views
    from mobgrid.od.compute import resolve_run_paths

    def rooted(path: Path) -> Path:
        return path if path.is_absolute() else root / path

    run_paths = resolve_run_paths(
        root, state, area, "car", od_config.od_resolution_m
    )
    output_base = (
        root
        / od_config.results_directory
        / f"state={state}"
        / f"area={area}"
        / f"scenario={od_config.od_scenario}"
        / "mode=car"
    )
    model_periods = (
        "free_flow",
        _model_period_for_survey("am"),
        _model_period_for_survey("interpeak"),
        _model_period_for_survey("pm"),
    )
    model_files = _period_od_files(output_base, model_periods)
    csv_paths = extract_tables(
        rooted(config.emp_data_path),
        rooted(config.emp_csv_directory),
    )
    with duckdb.connect() as connection:
        register_views(connection, csv_paths)
        _build_survey_rows(connection, config)
        survey_duration_rows = _weighted_quantiles(
            connection,
            source="survey_check_rows",
            group_columns=("region_scope", "period", "distance_band"),
            value_column="duration_min",
            weight_column="weight",
        )
        survey_speed_rows = _weighted_quantiles(
            connection,
            source="survey_check_rows",
            group_columns=("region_scope", "period", "distance_band"),
            value_column="speed_kmh",
            weight_column="weight",
        )
        survey_density_rows = _weighted_quantiles(
            connection,
            source="survey_check_rows",
            group_columns=(
                "region_scope",
                "period",
                "distance_band",
                "commune_density_code",
            ),
            value_column="duration_min",
            weight_column="weight",
        )
        model_duration_rows: list[dict[str, object]] = []
        model_terminal_rows: list[dict[str, object]] = []
        model_local_rows: list[dict[str, object]] = []
        for period, od_files in model_files.items():
            _build_model_rows(
                connection,
                od_files=od_files,
                origins_path=run_paths.origins,
                jobs_path=run_paths.jobs,
                density_path=run_paths.cell_density,
                period=period,
                distance_bands=config.distance_bands_km,
            )
            _build_weighted_model_rows(connection)
            duration_rows, terminal_rows, local_rows = _summarize_model_rows(
                connection
            )
            model_duration_rows.extend(duration_rows)
            model_terminal_rows.extend(terminal_rows)
            model_local_rows.extend(local_rows)

    report_path = rooted(config.report_path)
    figure_path = rooted(config.figure_path)
    _write_survey_check_report(
        report_path,
        figure_path,
        config,
        survey_duration_rows,
        survey_speed_rows,
        survey_density_rows,
        model_duration_rows,
        model_terminal_rows,
        model_local_rows,
    )
    calibration = config.parking_calibration
    result_path = rooted(calibration.result_path)
    if result_path.exists():
        from mobgrid.od.parking_calibration import attach_calibration_report

        calibration_figure = rooted(calibration.figure_path)
        if not calibration_figure.is_file():
            raise FileNotFoundError(
                f"missing calibration figure: {calibration_figure}"
            )
        attach_calibration_report(report_path, result_path, calibration_figure)
    return report_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Compare EMP 2019 car durations with model O-D times."
    )
    parser.add_argument("--state", type=int, required=True)
    parser.add_argument("--area", choices=("pilot",), required=True)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    args = parser.parse_args(argv)
    report_path = generate_survey_check(args.state, args.area, root=args.root)
    print(f"Wrote EMP car survey check: {report_path}")
    return 0
