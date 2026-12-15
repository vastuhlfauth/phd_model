"""EMP 2019 inputs and statistics for the section 12/13 car-time check."""

from __future__ import annotations

import math
from collections.abc import Sequence

import duckdb

_DISTANCE_BANDS = (
    ("1–2", 1.0, 2.0),
    ("2–5", 2.0, 5.0),
    ("5–10", 5.0, 10.0),
    ("10–20", 10.0, 20.0),
    ("20–40", 20.0, 40.0),
    ("40–80", 40.0, 80.0),
)

_REGION_SCOPE_FRANCE_EX_IDF = "france_excluding_idf"
_REGION_SCOPE_NOUVELLE_AQUITAINE = "nouvelle_aquitaine"
_SURVEY_PERIODS = ("am", "interpeak", "pm", "other")
_WEEKDAYS = ("lundi", "mardi", "mercredi", "jeudi", "vendredi")


def departure_period(minute_of_day: int) -> str:
    """Assign a departure minute to an AVATAR period (minutes since midnight)."""
    if not 0 <= minute_of_day < 24 * 60:
        raise ValueError("minute_of_day must be within one day")
    if 7 * 60 <= minute_of_day < 9 * 60 + 30:
        return "am"
    if 9 * 60 + 30 <= minute_of_day < 16 * 60 + 30:
        return "interpeak"
    if 16 * 60 + 30 <= minute_of_day < 19 * 60:
        return "pm"
    return "other"


def distance_band(distance_km: float) -> str | None:
    """Return a survey-distance band in kilometres, with 80 km included."""
    if not math.isfinite(distance_km):
        return None
    for index, (label, lower, upper) in enumerate(_DISTANCE_BANDS):
        if lower <= distance_km < upper or (
            index == len(_DISTANCE_BANDS) - 1 and distance_km == upper
        ):
            return label
    return None


def _weighted_quantiles(
    connection: duckdb.DuckDBPyConnection,
    *,
    source: str,
    group_columns: Sequence[str],
    value_column: str,
    weight_column: str,
) -> list[dict[str, object]]:
    """Return first-value weighted P25/median/P75 summaries using section 9.9's rule."""
    if not group_columns:
        raise ValueError("weighted quantiles require at least one grouping column")
    groups = ", ".join(group_columns)
    rows = connection.execute(
        f"""
        WITH ranked AS (
            SELECT {groups},
                CAST({value_column} AS DOUBLE) AS value,
                SUM(CAST({weight_column} AS DOUBLE)) OVER (
                    PARTITION BY {groups}
                    ORDER BY CAST({value_column} AS DOUBLE)
                    ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
                ) AS cumulative_weight,
                SUM(CAST({weight_column} AS DOUBLE)) OVER (
                    PARTITION BY {groups}
                ) AS total_weight
            FROM {source}
            WHERE {value_column} IS NOT NULL
              AND {weight_column} IS NOT NULL
              AND isfinite(CAST({value_column} AS DOUBLE))
              AND isfinite(CAST({weight_column} AS DOUBLE))
              AND CAST({weight_column} AS DOUBLE) > 0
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
            ) AS p75
        FROM ranked
        GROUP BY {groups}
        ORDER BY {groups}
        """
    ).fetchall()
    names = (*group_columns, "p25", "median", "p75")
    return [dict(zip(names, row, strict=True)) for row in rows]


def _survey_distance_band_sql(distance: str) -> str:
    clauses = [
        f"WHEN {distance} >= {lower} AND {distance} < {upper} "
        f"THEN '{label}'"
        for label, lower, upper in _DISTANCE_BANDS[:-1]
    ]
    final_label, final_lower, final_upper = _DISTANCE_BANDS[-1]
    clauses.append(
        f"WHEN {distance} >= {final_lower} AND {distance} <= {final_upper} "
        f"THEN '{final_label}'"
    )
    return "CASE " + " ".join(clauses) + " ELSE NULL END"


def _survey_period_sql(minutes: str) -> str:
    return f"""
        CASE
            WHEN {minutes} >= 420 AND {minutes} < 570 THEN 'am'
            WHEN {minutes} >= 570 AND {minutes} < 990 THEN 'interpeak'
            WHEN {minutes} >= 990 AND {minutes} < 1140 THEN 'pm'
            ELSE 'other'
        END
    """


def _build_survey_rows(connection: duckdb.DuckDBPyConnection) -> None:
    """Filter EMP car-driver trips; commune density remains survey-only."""
    departure_minute = """
        date_part('hour', TRY_CAST(MORIHDEP AS TIME)) * 60
        + date_part('minute', TRY_CAST(MORIHDEP AS TIME))
    """
    distance = "TRY_CAST(MDISTTOT_fin AS DOUBLE)"
    duration = "TRY_CAST(DUREE AS DOUBLE)"
    weekdays = ", ".join(repr(day) for day in _WEEKDAYS)
    connection.execute(f"""
        CREATE OR REPLACE TEMP TABLE survey_check_rows AS
        WITH eligible AS (
            SELECT
                trim(REG_ORI) AS origin_region,
                {_survey_period_sql(departure_minute)} AS period,
                {_survey_distance_band_sql(distance)} AS distance_band,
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
            WHERE upper(trim(PAYS_ORI)) = 'FRANCE'
              AND trim(REG_ORI) IS NOT NULL
              AND trim(REG_ORI) NOT IN ('', '99999', 'Ile-de-France')
              AND lower(trim(MDATE_jour)) IN ({weekdays})
              AND TRY_CAST(mtp AS DOUBLE) IN (3.1, 3.3)
              AND {duration} > 0
              AND {distance} BETWEEN 1 AND 80
              AND {distance} * 60 / {duration} <= 130
              AND TRY_CAST(POND_JOUR AS DOUBLE) > 0
              AND TRY_CAST(MORIHDEP AS TIME) IS NOT NULL
        )
        SELECT '{_REGION_SCOPE_FRANCE_EX_IDF}' AS region_scope, *
        FROM eligible
        WHERE distance_band IS NOT NULL
        UNION ALL
        SELECT '{_REGION_SCOPE_NOUVELLE_AQUITAINE}' AS region_scope, *
        FROM eligible
        WHERE distance_band IS NOT NULL
          AND origin_region = 'Nouvelle-Aquitaine'
    """)
