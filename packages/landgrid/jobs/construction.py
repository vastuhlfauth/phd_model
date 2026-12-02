"""Construction key groundwork for jobs (sections 7.1 and 7.2)."""

from __future__ import annotations

import duckdb
import numpy as np
from numpy.typing import NDArray

from landgrid.jobs.agriculture import fit_farm_weights


def construction_features(
    connection: duckdb.DuckDBPyConnection, population_threshold: float
) -> None:
    """Build FZ cell-commune features in m² and people (section 7.2)."""
    if not np.isfinite(population_threshold) or population_threshold < 0:
        raise ValueError("invalid construction population threshold")
    for table, column, selection in (
        ("typeact_key_weights", "weight", "method='typeact' AND sector='FZ'"),
        ("premises_all", "weight", "true"),
        ("population", "individuals", "true"),
    ):
        invalid = connection.sql(f"""
            SELECT count(*) FROM {table}
            WHERE ({selection}) AND (
                epci IS NULL OR cell_id IS NULL OR commune IS NULL
                OR {column} IS NULL OR NOT isfinite({column}) OR {column} < 0
            )
        """).fetchone()[0]
        if invalid:
            raise ValueError(f"invalid construction input: {table}")
    connection.execute("""
        CREATE TEMP TABLE construction_dense_population AS
        SELECT p.epci, p.cell_id, p.commune, p.individuals AS weight
        FROM population p JOIN origins o USING (cell_id)
        WHERE o.ind > ? AND p.individuals > 0
    """, [population_threshold])
    connection.execute("""
        CREATE TEMP TABLE construction_features AS
        WITH weights AS (
            SELECT epci, cell_id, commune, sum(weight) AS fz,
                   0.0 AS premises, 0.0 AS individuals
            FROM typeact_key_weights WHERE method='typeact' AND sector='FZ'
            GROUP BY ALL
            UNION ALL
            SELECT epci, cell_id, commune, 0.0, sum(weight), 0.0
            FROM premises_all GROUP BY ALL
            UNION ALL
            SELECT epci, cell_id, commune, 0.0, 0.0, sum(individuals)
            FROM population GROUP BY ALL
        )
        SELECT epci, cell_id, commune, sum(fz) AS fz,
               sum(premises) AS premises, sum(individuals) AS individuals
        FROM weights GROUP BY ALL
    """)
    invalid = connection.sql("""
        SELECT count(*) FROM construction_features
        WHERE epci IS NULL OR cell_id IS NULL OR commune IS NULL
           OR NOT isfinite(fz) OR fz < 0
           OR NOT isfinite(premises) OR premises < 0
           OR NOT isfinite(individuals) OR individuals < 0
    """).fetchone()[0]
    if invalid:
        raise ValueError("invalid construction cell features")


def fit_construction(
    features: NDArray[np.float64],
    jobs: NDArray[np.float64],
    epcis: NDArray[np.str_],
) -> tuple[dict[str, NDArray[np.float64]], NDArray[np.float64]]:
    """Fit FZ jobs on the three cell-summed features by held-out EPCI (7.2)."""
    if features.ndim != 2 or features.shape[1] != 3:
        raise ValueError("construction fit requires three features")
    return fit_farm_weights(features, jobs, epcis)


def materialize_fitted_key(
    connection: duckdb.DuckDBPyConnection, *, cross_validate: bool
) -> tuple[dict[str, NDArray[np.float64]], NDArray[np.float64]]:
    """Fit commune FZ jobs and create the corresponding cell key (section 7.2)."""
    invalid = connection.sql("""
        SELECT count(*) FROM (
            SELECT commune FROM commune_controls
            WHERE classification='group' AND sector='FZ'
            GROUP BY commune HAVING count(*) <> 1
        )
    """).fetchone()[0]
    if invalid:
        raise ValueError("duplicate commune FZ controls")
    missing = connection.sql("""
        SELECT count(*) FROM construction_features f
        ANTI JOIN (
            SELECT epci, commune FROM commune_controls
            WHERE classification='group' AND sector='FZ'
        ) c USING (epci, commune)
    """).fetchone()[0]
    if missing:
        raise ValueError("construction features lack commune FZ controls")
    rows = connection.sql("""
        WITH features AS (
            SELECT epci, commune, sum(fz) AS fz, sum(premises) AS premises,
                   sum(individuals) AS individuals
            FROM construction_features GROUP BY epci, commune
        )
        SELECT c.epci, c.jobs, coalesce(f.fz, 0), coalesce(f.premises, 0),
               coalesce(f.individuals, 0)
        FROM commune_controls c LEFT JOIN features f USING (epci, commune)
        WHERE c.classification='group' AND c.sector='FZ'
        ORDER BY c.epci, c.commune
    """).fetchall()
    if not rows or any(row[0] is None or row[1] is None for row in rows):
        raise ValueError("missing commune FZ controls")
    epcis = np.array([row[0] for row in rows], dtype=np.str_)
    jobs = np.array([row[1] for row in rows], dtype=np.float64)
    features = np.array([row[2:] for row in rows], dtype=np.float64)
    fits, full = fit_construction(features, jobs, epcis)
    connection.execute("""
        CREATE TEMP TABLE construction_coefficients(
            epci VARCHAR, fz DOUBLE, premises DOUBLE, individuals DOUBLE
        )
    """)
    connection.executemany(
        "INSERT INTO construction_coefficients VALUES (?, ?, ?, ?)",
        [
            (epci, *(coefficients if cross_validate else full))
            for epci, coefficients in fits.items()
        ],
    )
    connection.execute("""
        CREATE TEMP TABLE construction_fitted_key AS
        SELECT f.epci, f.cell_id, f.commune,
               f.fz*c.fz + f.premises*c.premises
                   + f.individuals*c.individuals AS weight
        FROM construction_features f JOIN construction_coefficients c USING (epci)
    """)
    connection.execute("DROP TABLE construction_coefficients")
    return fits, full
