"""Row-for-row comparison of two parquet outputs (area regression test).

Usage: ``python -m common.area_compare --reference . --candidate data/areas/d33``
compares the landgrid outputs of the pilot with those of the d33 area.
"""

from __future__ import annotations

import argparse
from pathlib import Path

import duckdb

RENAMED_COLUMNS = {"inside_gironde": "inside_core"}
RELATIVE_TOLERANCE = 1e-9
LAYERS = (
    "origins_{year}_200m",
    "origins_{year}_1km",
    "services_{year}_200m",
    "services_{year}_1km",
    "nature_{year}_200m",
    "nature_{year}_1km",
    "social_{year}_200m",
    "social_{year}_1km",
    "jobs_{year}_200m",
    "jobs_{year}_1km",
    "destinations_{year}",
)


def _quoted(column: str) -> str:
    return '"' + column.replace('"', '""') + '"'


def _select(connection: duckdb.DuckDBPyConnection, path: Path) -> str:
    columns = [
        row[0]
        for row in connection.execute(
            "DESCRIBE SELECT * FROM read_parquet(?)", [str(path)]
        ).fetchall()
    ]
    names = ", ".join(
        f"{_quoted(column)} AS {_quoted(RENAMED_COLUMNS.get(column, column))}"
        for column in columns
    )
    location = path.as_posix().replace("'", "''")
    return f"SELECT {names} FROM read_parquet('{location}')"


def compare_files(reference: Path, candidate: Path) -> tuple[int, int, int, float]:
    """Compare rows, allowing 1e-9 relative difference in floating columns.

    Returns row count, rows only in reference, rows only in candidate, and the
    maximum absolute difference in paired floating-point columns.
    """
    connection = duckdb.connect()
    left, right = _select(connection, reference), _select(connection, candidate)
    left_schema = connection.execute(
        f"DESCRIBE SELECT * FROM ({left})"
    ).fetchall()
    right_schema = connection.execute(
        f"DESCRIBE SELECT * FROM ({right})"
    ).fetchall()
    if [(row[0], row[1]) for row in left_schema] != [
        (row[0], row[1]) for row in right_schema
    ]:
        raise ValueError("area comparison schemas differ")
    float_columns = [
        row[0]
        for row in left_schema
        if row[1].upper() in {"FLOAT", "DOUBLE", "REAL"}
        or row[1].upper().startswith("DECIMAL")
    ]
    rows = connection.execute(f"SELECT count(*) FROM ({left})").fetchone()[0]
    if not float_columns:
        only_left = connection.execute(
            f"SELECT count(*) FROM (({left}) EXCEPT ALL ({right}))"
        ).fetchone()[0]
        only_right = connection.execute(
            f"SELECT count(*) FROM (({right}) EXCEPT ALL ({left}))"
        ).fetchone()[0]
        return rows, only_left, only_right, 0.0

    exact_columns = [
        row[0] for row in left_schema if row[0] not in float_columns
    ]
    partition = ", ".join(f"{_quoted(name)}" for name in exact_columns) or "1"
    order = ", ".join(f"{_quoted(name)} NULLS FIRST" for name in float_columns)
    row_alias = _quoted("_compare_occurrence")
    left_rows = (
        f"SELECT *, row_number() OVER (PARTITION BY {partition} ORDER BY {order}) "
        f"AS {row_alias} FROM ({left})"
    )
    right_rows = (
        f"SELECT *, row_number() OVER (PARTITION BY {partition} ORDER BY {order}) "
        f"AS {row_alias} FROM ({right})"
    )
    conditions = [
        f"l.{row_alias} = r.{row_alias}",
        *(
            f"l.{_quoted(name)} IS NOT DISTINCT FROM r.{_quoted(name)}"
            for name in exact_columns
        ),
    ]
    join = " AND ".join(conditions)
    differences = [
        f"abs(l.{_quoted(name)}::DOUBLE - r.{_quoted(name)}::DOUBLE)"
        for name in float_columns
    ]
    mismatch = " OR ".join(
        f"""((l.{_quoted(name)} IS NULL) <> (r.{_quoted(name)} IS NULL))
        OR (l.{_quoted(name)} IS NOT NULL AND r.{_quoted(name)} IS NOT NULL
            AND NOT (abs(l.{_quoted(name)}::DOUBLE -
                         r.{_quoted(name)}::DOUBLE)
                     <= {RELATIVE_TOLERANCE} * greatest(
                         abs(l.{_quoted(name)}::DOUBLE),
                         abs(r.{_quoted(name)}::DOUBLE))))"""
        for name in float_columns
    )
    maximum = f"greatest({', '.join(differences)})"
    result = connection.execute(f"""
        WITH l AS ({left_rows}), r AS ({right_rows}), paired AS (
            SELECT l.{row_alias} AS left_row, r.{row_alias} AS right_row,
                   ({mismatch}) AS value_mismatch,
                   {maximum} AS max_difference
            FROM l FULL OUTER JOIN r ON {join}
        )
        SELECT count(*) FILTER (
                   WHERE left_row IS NOT NULL
                     AND (right_row IS NULL OR value_mismatch)
               ),
               count(*) FILTER (
                   WHERE right_row IS NOT NULL
                     AND (left_row IS NULL OR value_mismatch)
               ),
               coalesce(max(max_difference) FILTER (
                   WHERE left_row IS NOT NULL AND right_row IS NOT NULL
               ), 0)
        FROM paired
    """).fetchone()
    return rows, int(result[0]), int(result[1]), float(result[2])


def _layer_path(root: Path, subdir: str, name: str) -> Path:
    path = root / subdir / f"{name}.parquet"
    if name.startswith("social_") and name.endswith("_1km"):
        alternate = root / subdir / f"{name[:-3]}1000m.parquet"
        if not path.is_file() and alternate.is_file():
            return alternate
    return path


def compare_roots(
    reference: Path, candidate: Path, years: tuple[int, ...], subdir: str
) -> list[tuple[str, str]]:
    """Compare every layer present in both roots; return (name, status) pairs."""
    results = []
    for year in years:
        for pattern in LAYERS:
            name = pattern.format(year=year)
            left = _layer_path(reference, subdir, name)
            right = _layer_path(candidate, subdir, name)
            if not left.exists() or not right.exists():
                results.append((name, "missing"))
                continue
            rows, only_left, only_right, max_difference = compare_files(left, right)
            ok = only_left == 0 and only_right == 0
            detail = f"{rows} rows; max float abs diff {max_difference:.3g}"
            results.append((name, f"identical ({detail})" if ok else
                            f"DIFFERENT (+{only_left} / -{only_right}; {detail})"))
    return results


def main() -> None:
    """Print the comparison table and exit non-zero on any difference."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reference", type=Path, default=Path("."))
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument("--years", type=int, nargs="+", default=[2021, 2023])
    parser.add_argument("--subdir", default="data/interim/landgrid")
    args = parser.parse_args()
    results = compare_roots(
        args.reference, args.candidate, tuple(args.years), args.subdir
    )
    for name, status in results:
        print(f"{name}: {status}")
    raise SystemExit(1 if any(s.startswith("DIFFERENT") for _, s in results) else 0)


if __name__ == "__main__":
    main()
