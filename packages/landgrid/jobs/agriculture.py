"""Agricultural employment allocation helpers (sections 7.1 and 7.2)."""

from itertools import combinations

import duckdb
import numpy as np
from numpy.typing import NDArray


def classify_farm_pieces(
    connection: duckdb.DuckDBPyConnection,
    tag_mapping: list[tuple[str, str, str, int]],
) -> None:
    """Classify clipped OSM polygons while retaining their source tags (7.2)."""
    if not tag_mapping or len({(key, value) for key, value, _, _ in tag_mapping}) != (
        len(tag_mapping)
    ):
        raise ValueError("agricultural source tags must be nonempty and unique")
    connection.execute("""
        CREATE TEMP TABLE farm_tag_mapping(
            tag_key VARCHAR, tag_value VARCHAR, kind VARCHAR, priority INTEGER
        )
    """)
    connection.executemany(
        "INSERT INTO farm_tag_mapping VALUES (?, ?, ?, ?)", tag_mapping
    )
    connection.execute("""
        CREATE TEMP TABLE farm_polygon_pieces AS
        SELECT p.cell_id, p.commune, m.kind, m.priority,
               m.tag_key || '=' || m.tag_value AS source_tag, p.geom
        FROM farm_input_pieces p JOIN farm_tag_mapping m
          ON p.tags[m.tag_key] = m.tag_value
    """)


def merge_farm_pieces(connection: duckdb.DuckDBPyConnection) -> None:
    """Union clipped polygons per cell and commune and return areas in m² (7.2).

    ``farm_polygon_pieces`` must contain cell_id, commune, kind, priority and
    valid polygon geometry clipped to the cell and commune. Lower priorities
    take precedence; distinct types of equal priority must not overlap.
    """
    invalid = connection.sql("""
        SELECT count(*) FROM farm_polygon_pieces
        WHERE cell_id IS NULL OR commune IS NULL OR kind IS NULL
           OR priority IS NULL OR geom IS NULL OR NOT ST_IsValid(geom)
    """).fetchone()[0]
    if invalid:
        raise ValueError("invalid agricultural polygon pieces")
    connection.execute("""
        CREATE TEMP TABLE farm_type_unions AS
        SELECT cell_id, commune, kind, priority, ST_Union_Agg(geom) AS geom,
               sum(ST_Area(geom)) AS before_m2
        FROM farm_polygon_pieces GROUP BY ALL
    """)
    ambiguous = connection.sql("""
        SELECT count(*) FROM farm_type_unions a JOIN farm_type_unions b
          ON a.cell_id=b.cell_id AND a.commune=b.commune
         AND a.kind < b.kind AND a.priority=b.priority
         AND ST_Intersects(a.geom, b.geom)
        WHERE ST_Area(ST_Intersection(a.geom, b.geom)) > 0
    """).fetchone()[0]
    if ambiguous:
        raise ValueError("overlapping equal-priority agricultural types")
    inconsistent = connection.sql("""
        SELECT count(*) FROM (
            SELECT kind FROM farm_type_unions GROUP BY kind
            HAVING count(DISTINCT priority) > 1
        )
    """).fetchone()[0]
    if inconsistent:
        raise ValueError("agricultural type has inconsistent priority")
    connection.execute("""
        CREATE TEMP TABLE farm_merged_areas AS
        WITH higher AS (
            SELECT a.cell_id, a.commune, a.kind,
                   ST_Union_Agg(b.geom) AS geom
            FROM farm_type_unions a JOIN farm_type_unions b
              ON a.cell_id=b.cell_id AND a.commune=b.commune
             AND b.priority < a.priority AND ST_Intersects(a.geom, b.geom)
            GROUP BY a.cell_id, a.commune, a.kind
        )
        SELECT a.cell_id, a.commune, a.kind, a.before_m2,
               ST_Area(CASE WHEN h.geom IS NULL THEN a.geom
                            ELSE ST_Difference(a.geom, h.geom) END) AS after_m2
        FROM farm_type_unions a LEFT JOIN higher h USING (cell_id, commune, kind)
    """)


def _nonnegative_least_squares(
    areas: NDArray[np.float64], jobs: NDArray[np.float64]
) -> NDArray[np.float64]:
    """Fit nonnegative jobs per hectare by enumerating active type subsets."""
    types = areas.shape[1]
    best = np.zeros(types, dtype=np.float64)
    best_error = float(np.dot(jobs, jobs))
    for size in range(1, types + 1):
        for indices in combinations(range(types), size):
            columns = list(indices)
            coefficients = np.linalg.lstsq(areas[:, columns], jobs, rcond=None)[0]
            if np.any(coefficients < 0):
                continue
            residual = areas[:, columns] @ coefficients - jobs
            error = float(np.dot(residual, residual))
            if error < best_error:
                best_error = error
                best = np.zeros(types, dtype=np.float64)
                best[columns] = coefficients
    return best


def fit_farm_weights(
    areas: NDArray[np.float64],
    jobs: NDArray[np.float64],
    epcis: NDArray[np.str_],
) -> tuple[dict[str, NDArray[np.float64]], NDArray[np.float64]]:
    """Fit jobs/hectare on all communes and leaving each EPCI out (section 7.2)."""
    if (
        areas.ndim != 2
        or jobs.ndim != 1
        or epcis.ndim != 1
        or areas.shape[0] != jobs.size
        or jobs.size != epcis.size
        or areas.shape[1] == 0
        or not np.isfinite(areas).all()
        or not np.isfinite(jobs).all()
        or np.any(areas < 0)
        or np.any(jobs < 0)
        or np.any(epcis == "")
    ):
        raise ValueError("invalid commune agricultural areas, jobs, or EPCI codes")
    groups = np.unique(epcis)
    if len(groups) < 2:
        raise ValueError("leave-one-EPCI-out fitting requires at least two EPCIs")
    fits = {
        str(epci): _nonnegative_least_squares(areas[epcis != epci], jobs[epcis != epci])
        for epci in groups
    }
    return fits, _nonnegative_least_squares(areas, jobs)
