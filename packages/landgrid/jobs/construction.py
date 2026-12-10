"""Construction key groundwork for jobs (sections 7.1 and 7.2)."""

from __future__ import annotations

from pathlib import Path

import duckdb
import numpy as np
from numpy.typing import NDArray

from landgrid.jobs.agriculture import fit_farm_weights


def stage_construction_sites(
    connection: duckdb.DuckDBPyConnection,
    osm_path: Path,
    resolution_m: int,
    tags: list[tuple[str, str]],
) -> None:
    """Union OSM site areas in m² per 200 m cell and 2026 commune (7.2)."""
    if resolution_m <= 0 or not tags or len(tags) != len(set(tags)):
        raise ValueError("invalid construction site resolution or tags")
    connection.read_parquet(str(osm_path)).create_view("construction_osm_source")
    columns = {
        row[0] for row in connection.sql(
            "DESCRIBE SELECT * FROM construction_osm_source"
        ).fetchall()
    }
    missing = {"tags", "geometry_type", "geometry_wkb"} - columns
    if missing:
        raise ValueError(f"OSM jobs extract lacks columns: {sorted(missing)}")
    connection.execute("""
        CREATE TEMP TABLE construction_site_tags(tag_key VARCHAR, tag_value VARCHAR)
    """)
    connection.executemany("INSERT INTO construction_site_tags VALUES (?, ?)", tags)
    connection.execute("""
        CREATE TEMP TABLE construction_site_clips AS
        WITH features AS (
            SELECT ST_CollectionExtract(
                ST_MakeValid(ST_GeomFromWKB(f.geometry_wkb)), 3
            ) AS geom
            FROM construction_osm_source f
            WHERE f.geometry_wkb IS NOT NULL AND EXISTS (
                SELECT 1 FROM construction_site_tags t
                WHERE f.tags[t.tag_key] = t.tag_value
            )
        )
        SELECT c.commune, ST_Intersection(f.geom, c.geom) AS geom
        FROM features f JOIN site_contours c ON ST_Intersects(f.geom, c.geom)
        WHERE c.epci IS NOT NULL AND NOT ST_IsEmpty(f.geom)
    """)
    connection.execute("""
        CREATE TEMP TABLE construction_sites AS
        WITH indexed AS (
            SELECT c.*, east.ix AS easting_index, north.iy AS northing_index
            FROM construction_site_clips c
            CROSS JOIN UNNEST(generate_series(
                floor(ST_XMin(c.geom) / ?)::BIGINT,
                floor(ST_XMax(c.geom) / ?)::BIGINT
            )) AS east(ix)
            CROSS JOIN UNNEST(generate_series(
                floor(ST_YMin(c.geom) / ?)::BIGINT,
                floor(ST_YMax(c.geom) / ?)::BIGINT
            )) AS north(iy)
        ), clipped AS (
            SELECT (northing_index * 100000 + easting_index)::BIGINT AS cell_id,
                   commune, ST_Intersection(
                       geom, ST_MakeEnvelope(
                           easting_index * ?, northing_index * ?,
                           (easting_index + 1) * ?, (northing_index + 1) * ?
                       )
                   ) AS geom
            FROM indexed
        )
        SELECT cell_id, commune, ST_Area(ST_Union_Agg(geom))::DOUBLE AS area_m2
        FROM clipped WHERE NOT ST_IsEmpty(geom) AND ST_Area(geom) > 0
        GROUP BY cell_id, commune
    """, [resolution_m] * 8)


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
