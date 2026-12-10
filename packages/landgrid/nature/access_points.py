"""Nature destination cells for section 7.4."""

from __future__ import annotations

import logging
import time

import duckdb
from common.grid import _CELL_ID_BASE

logger = logging.getLogger(__name__)


def _step(
    connection: duckdb.DuckDBPyConnection,
    name: str,
    sql: str,
    parameters: list[object],
) -> None:
    started = time.perf_counter()
    connection.execute(sql, parameters)
    logger.info("nature cells %s: %.2f seconds", name, time.perf_counter() - started)


def build_cells(
    connection: duckdb.DuckDBPyConnection,
    *,
    year: int,
    scenario: str,
    resolution_m: int,
    parent_resolution_m: int,
    access_spacing_m: float,
    clip_tolerance_m: float,
) -> None:
    """Build 200 m and nested 1 km destination tables; lengths in metres (7.4)."""
    if (
        resolution_m <= 0
        or parent_resolution_m <= resolution_m
        or parent_resolution_m % resolution_m
        or access_spacing_m <= 0
        or clip_tolerance_m <= 0
    ):
        raise ValueError("invalid nature grid, access spacing or clip tolerance")
    _step(connection, "rings", """
        CREATE OR REPLACE TEMP TABLE _nature_rings AS
        SELECT class, row_number() OVER () AS ring_id, part.geom AS geom
        FROM (
            SELECT class, unnest(ST_Dump(ST_Boundary(geom))) AS part
            FROM nature_polygons
        )
    """, [])
    _step(connection, "segments", """
        CREATE OR REPLACE TEMP TABLE _nature_segments AS
        WITH points AS (
            SELECT class, ring_id, unnest(ST_Dump(ST_Points(geom))) AS pt
            FROM _nature_rings
        ), ordered AS (
            SELECT class, ring_id, pt.path[1] AS ordinal, pt.geom AS point,
                   lag(pt.geom) OVER (
                       PARTITION BY ring_id ORDER BY pt.path[1]
                   ) AS previous
            FROM points
        )
        SELECT row_number() OVER () AS segment_id, class,
               ST_MakeLine(previous, point) AS geom
        FROM ordered WHERE previous IS NOT NULL AND NOT ST_Equals(previous, point)
    """, [])
    _step(connection, "halo segments", """
        CREATE OR REPLACE TEMP TABLE _nature_halo_segments AS
        WITH rings AS (
            SELECT row_number() OVER () AS ring_id, part.geom AS geom
            FROM (SELECT unnest(ST_Dump(ST_Boundary(geom))) AS part FROM pilot_halo)
        ), points AS (
            SELECT ring_id, unnest(ST_Dump(ST_Points(geom))) AS pt FROM rings
        ), ordered AS (
            SELECT ring_id, pt.geom AS point,
                   lag(pt.geom) OVER (
                       PARTITION BY ring_id ORDER BY pt.path[1]
                   ) AS previous
            FROM points
        ), segments AS (
            SELECT ST_MakeLine(previous, point) AS geom FROM ordered
            WHERE previous IS NOT NULL AND NOT ST_Equals(previous, point)
        )
        SELECT geom, ST_Buffer(geom, ?) AS buffer FROM segments
    """, [clip_tolerance_m])
    _step(connection, "halo matches", """
        CREATE OR REPLACE TEMP TABLE _nature_halo_matches AS
        SELECT s.segment_id, ST_Union_Agg(h.buffer) AS geom
        FROM _nature_segments s JOIN _nature_halo_segments h
          ON ST_DWithin(s.geom, h.geom, ?)
        GROUP BY s.segment_id
    """, [clip_tolerance_m])
    _step(connection, "clip exclusion", """
        CREATE OR REPLACE TEMP TABLE _nature_edge_segments AS
        SELECT s.class, s.geom AS original,
               CASE WHEN h.geom IS NOT NULL
                    THEN ST_Difference(s.geom, h.geom) ELSE s.geom END AS retained
        FROM _nature_segments s
        LEFT JOIN _nature_halo_matches h USING (segment_id)
    """, [])
    _step(connection, "segment cell intersections", f"""
        CREATE OR REPLACE TEMP TABLE _nature_cell_lengths AS
        WITH candidates AS (
            SELECT s.class, s.original, s.retained, x, y,
                   ST_MakeEnvelope(x * ?, y * ?, (x + 1) * ?, (y + 1) * ?) AS box
            FROM _nature_edge_segments s
            CROSS JOIN LATERAL generate_series(
                floor(ST_XMin(s.original) / ?)::BIGINT,
                floor(ST_XMax(s.original) / ?)::BIGINT
            ) gx(x)
            CROSS JOIN LATERAL generate_series(
                floor(ST_YMin(s.original) / ?)::BIGINT,
                floor(ST_YMax(s.original) / ?)::BIGINT
            ) gy(y)
        ), intersections AS (
            SELECT class, x, y,
                   ST_Intersection(original, box) AS raw,
                   ST_Intersection(retained, box) AS kept
            FROM candidates
        ), lengths AS (
            SELECT class, x, y,
                   CASE WHEN ST_XMin(raw) = (x + 1) * ?
                              OR ST_YMin(raw) = (y + 1) * ?
                        THEN 0 ELSE ST_Length(raw) END AS raw_m,
                   CASE WHEN ST_IsEmpty(kept)
                              OR ST_XMin(kept) = (x + 1) * ?
                              OR ST_YMin(kept) = (y + 1) * ?
                        THEN 0 ELSE ST_Length(kept) END AS boundary_m
            FROM intersections
        )
        SELECT class, (y * {_CELL_ID_BASE} + x)::BIGINT AS cell_id,
               sum(raw_m) AS raw_m, sum(boundary_m) AS boundary_m
        FROM lengths GROUP BY class, x, y
        HAVING sum(raw_m) > 0
    """, [resolution_m] * 12)
    _step(connection, "200 m aggregation", """
        CREATE OR REPLACE TEMP TABLE nature_cells_200 AS
        SELECT ?::INTEGER AS year, ?::VARCHAR AS scenario, cell_id, class,
               ceil(boundary_m / ?)::BIGINT AS access_points,
               boundary_m::FLOAT AS boundary_m
        FROM _nature_cell_lengths WHERE boundary_m > 0
    """, [year, scenario, access_spacing_m])
    _step(connection, "nested aggregation", f"""
        CREATE OR REPLACE TEMP TABLE nature_cells_1000 AS
        SELECT year, scenario, parent_id AS cell_id, class,
               sum(access_points)::BIGINT AS access_points,
               sum(boundary_m)::FLOAT AS boundary_m
        FROM (
            SELECT *, ((cell_id // {_CELL_ID_BASE}) // ? * {_CELL_ID_BASE}
                 + (cell_id % {_CELL_ID_BASE}) // ?)::BIGINT AS parent_id
            FROM nature_cells_200
        ) GROUP BY year, scenario, parent_id, class
    """, [parent_resolution_m // resolution_m] * 2)
