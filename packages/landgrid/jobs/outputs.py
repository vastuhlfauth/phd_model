"""Restricted jobs grid aggregation groundwork for section 7.6."""

from __future__ import annotations

import math
import re

import duckdb


def aggregate_jobs(
    connection: duckdb.DuckDBPyConnection,
    groups: list[str],
    source_resolution_m: int,
    target_resolution_m: int,
    tolerance: float,
) -> None:
    """Sum jobs by group at nested grid resolutions in metres (section 7.6).

    The input relations are `parts(cell_id, sector, jobs)` and
    `controls(epci, sector, jobs)`. Global control conservation is checked;
    EPCI and commune attribution cannot be checked from cell totals.
    """
    columns = [f"jobs_{group.lower().replace('-', '_')}" for group in groups]
    if (
        not groups
        or len(set(groups)) != len(groups)
        or len(set(columns)) != len(columns)
        or any(re.fullmatch(r"[A-Z0-9]+(?:-[A-Z0-9]+)*", g) is None for g in groups)
    ):
        raise ValueError("invalid or duplicate jobs sectors")
    if (
        source_resolution_m <= 0
        or target_resolution_m <= source_resolution_m
        or target_resolution_m % source_resolution_m
        or not math.isfinite(tolerance)
        or tolerance <= 0
    ):
        raise ValueError("invalid grid resolutions or conservation tolerance")
    connection.execute("CREATE TEMP TABLE output_groups(sector VARCHAR PRIMARY KEY)")
    connection.executemany(
        "INSERT INTO output_groups VALUES (?)", [(g,) for g in groups]
    )
    invalid = connection.sql("""
        SELECT count(*) FROM parts
        WHERE cell_id IS NULL OR cell_id < 0 OR sector IS NULL
           OR jobs IS NULL OR NOT isfinite(jobs) OR jobs < 0
    """).fetchone()[0]
    invalid_controls = connection.sql("""
        SELECT count(*) FROM controls
        WHERE epci IS NULL OR sector IS NULL OR jobs IS NULL
           OR NOT isfinite(jobs) OR jobs < 0
    """).fetchone()[0]
    unknown = connection.sql("""
        SELECT count(*) FROM parts ANTI JOIN output_groups USING (sector)
    """).fetchone()[0]
    unknown_controls = connection.sql("""
        SELECT count(*) FROM controls ANTI JOIN output_groups USING (sector)
    """).fetchone()[0]
    duplicate_controls = connection.sql("""
        SELECT count(*) FROM (
            SELECT epci, sector FROM controls GROUP BY ALL HAVING count(*) > 1
        )
    """).fetchone()[0]
    missing_controls = connection.sql("""
        SELECT count(*) FROM output_groups ANTI JOIN controls USING (sector)
    """).fetchone()[0]
    if invalid or invalid_controls or duplicate_controls or missing_controls:
        raise ValueError("invalid, duplicate or missing parts or controls")
    if unknown or unknown_controls:
        raise ValueError("unknown jobs sector")

    errors = connection.execute("""
        WITH a AS (SELECT sector, sum(jobs) AS jobs FROM parts GROUP BY sector),
             c AS (SELECT sector, sum(jobs) AS jobs FROM controls GROUP BY sector)
        SELECT count(*) FROM c LEFT JOIN a USING (sector)
        WHERE abs(c.jobs - coalesce(a.jobs, 0)) > ? * greatest(1, abs(c.jobs))
    """, [tolerance]).fetchone()[0]
    if errors:
        raise ValueError("jobs do not conserve group control totals")

    group_sums = ", ".join(
        f"sum(CASE WHEN sector = '{group}' THEN jobs ELSE 0 END)::DOUBLE AS {column}"
        for group, column in zip(groups, columns, strict=True)
    )
    connection.execute(f"""
        CREATE TEMP TABLE jobs_200m AS
        SELECT cell_id, sum(jobs)::DOUBLE AS jobs, {group_sums}
        FROM parts GROUP BY cell_id
    """)
    ratio = target_resolution_m // source_resolution_m
    parent = (
        f"((cell_id // 100000) // {ratio}) * 100000"
        f" + (cell_id % 100000) // {ratio}"
    )
    sums = ", ".join(f"sum({column})::DOUBLE AS {column}" for column in columns)
    connection.execute(f"""
        CREATE TEMP TABLE jobs_1km AS
        SELECT ({parent})::BIGINT AS cell_id, sum(jobs)::DOUBLE AS jobs, {sums}
        FROM jobs_200m GROUP BY 1
    """)
    for column in ["jobs", *columns]:
        left, right = connection.sql(
            f"SELECT (SELECT sum({column}) FROM jobs_200m), "
            f"(SELECT sum({column}) FROM jobs_1km)"
        ).fetchone()
        if abs((left or 0) - (right or 0)) > tolerance * max(1, abs(left or 0)):
            raise ValueError(f"grid aggregation does not conserve {column}")
