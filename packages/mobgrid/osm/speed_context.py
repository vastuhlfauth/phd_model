"""Shared spatial definitions for inferring untagged car-speed context."""

from __future__ import annotations

import duckdb


def build_intersection_density(
    connection: duckdb.DuckDBPyConnection,
    *,
    targets_table: str,
    junctions_table: str,
    output_table: str,
    target_id: str,
    radius_m: int,
    grid_cell_m: int,
) -> None:
    """Count degree-3+ junctions per km² in a centroid-centred disc (8.1)."""
    grid_cells = -(-radius_m // grid_cell_m)
    connection.execute(f"""
        CREATE OR REPLACE TEMP TABLE {output_table} AS
        SELECT e.{target_id},
               count(j.node_id) / (
                   pi() * ({radius_m} / 1000.0) * ({radius_m} / 1000.0)
               ) AS intersection_density_400m
        FROM {targets_table} e
        LEFT JOIN {junctions_table} j
          ON j.gx BETWEEN e.gx - {grid_cells} AND e.gx + {grid_cells}
         AND j.gy BETWEEN e.gy - {grid_cells} AND e.gy + {grid_cells}
         AND (j.x - e.x) * (j.x - e.x)
             + (j.y - e.y) * (j.y - e.y) <= {radius_m} * {radius_m}
        GROUP BY e.{target_id}
    """)
