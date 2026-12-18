"""Compare core-start OSM edges from two isolated area builds (section 8.1)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import duckdb
from landgrid.destinations import _create_boundary

from mobgrid.osm.edges import EDGE_COLUMNS


def compare_core_edges(
    connection: duckdb.DuckDBPyConnection,
    previous_edges: Path,
    previous_nodes: Path,
    reduced_edges: Path,
    reduced_nodes: Path,
) -> dict[str, int]:
    """Compare every original field for core-start edges (8.1)."""
    previous_columns = {
        row[0] for row in connection.execute(
            "DESCRIBE SELECT * FROM read_parquet(?)", [str(previous_edges)]
        ).fetchall()
    }
    missing_columns = EDGE_COLUMNS - previous_columns
    if missing_columns:
        raise ValueError(
            f"{previous_edges}: missing edge fields {sorted(missing_columns)}"
        )
    reduced_columns = {
        row[0] for row in connection.execute(
            "DESCRIBE SELECT * FROM read_parquet(?)", [str(reduced_edges)]
        ).fetchall()
    }
    missing_columns = EDGE_COLUMNS - reduced_columns
    if missing_columns:
        raise ValueError(
            f"{reduced_edges}: missing edge fields {sorted(missing_columns)}"
        )
    for edges, nodes in (
        (previous_edges, previous_nodes), (reduced_edges, reduced_nodes)
    ):
        missing = connection.execute("""
            SELECT count(*) FROM read_parquet(?) e
            ANTI JOIN read_parquet(?) n ON e.from_node_id = n.node_id
        """, [str(edges), str(nodes)]).fetchone()[0]
        if missing:
            raise ValueError(f"{edges}: {missing} edges have no start node")
        duplicates = connection.execute("""
            SELECT count(*) - count(DISTINCT edge_key) FROM read_parquet(?)
        """, [str(edges)]).fetchone()[0]
        if duplicates:
            raise ValueError(f"{edges}: {duplicates} duplicate or null edge keys")
    columns = ", ".join(f'e."{column}"' for column in sorted(EDGE_COLUMNS))
    changed = " OR ".join(
        f'p."{column}" IS DISTINCT FROM r."{column}"'
        for column in sorted(EDGE_COLUMNS - {"edge_key"})
    )
    row = connection.execute(f"""
        WITH p AS (
            SELECT {columns} FROM read_parquet(?) e
            JOIN read_parquet(?) n ON e.from_node_id = n.node_id
            WHERE EXISTS (
                SELECT 1 FROM department_boundary b
                WHERE ST_Covers(b.geom, ST_Point(n.x, n.y))
            )
        ), r AS (
            SELECT {columns} FROM read_parquet(?) e
            JOIN read_parquet(?) n ON e.from_node_id = n.node_id
            WHERE EXISTS (
                SELECT 1 FROM department_boundary b
                WHERE ST_Covers(b.geom, ST_Point(n.x, n.y))
            )
        )
        SELECT count(*) FILTER (WHERE p.edge_key IS NOT NULL),
               count(*) FILTER (WHERE r.edge_key IS NOT NULL),
               count(*) FILTER (WHERE r.edge_key IS NULL),
               count(*) FILTER (WHERE p.edge_key IS NULL),
               count(*) FILTER (WHERE p.edge_key IS NOT NULL
                   AND r.edge_key IS NOT NULL AND ({changed}))
        FROM p FULL OUTER JOIN r USING (edge_key)
    """, [
        str(previous_edges), str(previous_nodes), str(reduced_edges), str(reduced_nodes)
    ]).fetchone()
    result = dict(zip(
        ("previous", "reduced", "missing", "extra", "changed"),
        (int(value) for value in row), strict=True,
    ))
    if not result["previous"] or not result["reduced"]:
        raise ValueError("core edge comparison is empty")
    return result


def main(argv: list[str] | None = None) -> int:
    """Print and optionally save the core comparison; fail on a difference."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--previous-edges", type=Path, required=True)
    parser.add_argument("--previous-nodes", type=Path, required=True)
    parser.add_argument("--reduced-edges", type=Path, required=True)
    parser.add_argument("--reduced-nodes", type=Path, required=True)
    parser.add_argument("--contours", type=Path, required=True)
    parser.add_argument("--department", required=True)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    with duckdb.connect() as connection:
        connection.execute("LOAD spatial")
        _create_boundary(connection, args.contours, args.department)
        result = compare_core_edges(
            connection, args.previous_edges, args.previous_nodes,
            args.reduced_edges, args.reduced_nodes,
        )
    report = json.dumps(result, indent=2)
    print(report)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(report + "\n", encoding="utf-8")
    return int(any(result[key] for key in ("missing", "extra", "changed")))


if __name__ == "__main__":
    raise SystemExit(main())
