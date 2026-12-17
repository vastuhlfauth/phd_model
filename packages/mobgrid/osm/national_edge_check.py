"""Compare area and national-extraction directed edges (section 8.1)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import duckdb


def compare_edges(
    connection: duckdb.DuckDBPyConnection,
    pilot: Path,
    national: Path,
) -> dict[str, int]:
    """Compare unique edge keys and exact lengths in metres, independent of order."""
    for label, path in (("pilot", pilot), ("national", national)):
        if not path.is_file():
            raise FileNotFoundError(path)
        total, invalid, duplicates = connection.execute(
            """
            SELECT count(*),
                count(*) FILTER (WHERE edge_key IS NULL OR length_m IS NULL
                    OR NOT isfinite(length_m) OR length_m < 0),
                count(*) - count(DISTINCT edge_key)
            FROM read_parquet(?)
            """,
            [str(path)],
        ).fetchone()
        if not total or invalid or duplicates:
            raise ValueError(
                f"{label} edges invalid: rows={total}, invalid={invalid}, "
                f"duplicate or null keys={duplicates}"
            )

    row = connection.execute(
        """
        WITH p AS (SELECT edge_key, length_m FROM read_parquet(?)),
             n AS (SELECT edge_key, length_m FROM read_parquet(?))
        SELECT count(*) FILTER (WHERE p.edge_key IS NOT NULL),
            count(*) FILTER (WHERE n.edge_key IS NOT NULL),
            count(*) FILTER (WHERE n.edge_key IS NULL),
            count(*) FILTER (WHERE p.edge_key IS NULL),
            count(*) FILTER (WHERE p.edge_key IS NOT NULL
                AND n.edge_key IS NOT NULL AND p.length_m <> n.length_m)
        FROM p FULL OUTER JOIN n USING (edge_key)
        """,
        [str(pilot), str(national)],
    ).fetchone()
    return dict(zip(
        ("pilot_edges", "national_edges", "missing", "extra", "different_lengths"),
        (int(value) for value in row),
        strict=True,
    ))


def main(argv: list[str] | None = None) -> int:
    """Print comparison counts and fail if either edge set differs."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pilot", type=Path, required=True)
    parser.add_argument("--national", type=Path, required=True)
    args = parser.parse_args(argv)
    with duckdb.connect() as connection:
        counts = compare_edges(connection, args.pilot, args.national)
    print(json.dumps(counts, indent=2))
    return int(any(counts[name] for name in ("missing", "extra", "different_lengths")))


if __name__ == "__main__":
    raise SystemExit(main())
