"""Population-based social destinations for section 7.5."""

import duckdb


def create_social(
    connection: duckdb.DuckDBPyConnection,
    resolution: int,
    year: int,
    scenario: str,
) -> None:
    """Sum residents per cell, retaining every positive population (section 7.5)."""
    column = "ind" if resolution == 200 else "individuals"
    connection.execute(
        f"""
        CREATE OR REPLACE TEMP TABLE social_{resolution} AS
        SELECT ?::INTEGER AS year, ?::VARCHAR AS scenario, cell_id::BIGINT AS cell_id,
               sum({column})::DOUBLE AS population
        FROM origins_{resolution}
        GROUP BY cell_id HAVING sum({column}) > 0
        """,
        [year, scenario],
    )
