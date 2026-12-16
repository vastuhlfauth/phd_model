"""Row-for-row comparison of two parquet outputs (area regression test).

Usage: ``python -m common.area_compare --reference . --candidate data/areas/d33``
compares the landgrid outputs of the pilot with those of the d33 area.
"""

from __future__ import annotations

import argparse
from pathlib import Path

import duckdb

RENAMED_COLUMNS = {"inside_gironde": "inside_core"}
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


def _select(connection: duckdb.DuckDBPyConnection, path: Path) -> str:
    columns = [
        row[0]
        for row in connection.execute(
            "DESCRIBE SELECT * FROM read_parquet(?)", [str(path)]
        ).fetchall()
    ]
    names = ", ".join(
        f'"{column}" AS "{RENAMED_COLUMNS.get(column, column)}"' for column in columns
    )
    return f"SELECT {names} FROM read_parquet('{path.as_posix()}')"


def compare_files(reference: Path, candidate: Path) -> tuple[int, int, int]:
    """Return (reference rows, rows only in reference, rows only in candidate).

    Columns named in ``RENAMED_COLUMNS`` are compared under their new name.
    """
    connection = duckdb.connect()
    left, right = _select(connection, reference), _select(connection, candidate)
    rows = connection.execute(f"SELECT count(*) FROM ({left})").fetchone()[0]
    only_left = connection.execute(
        f"SELECT count(*) FROM (({left}) EXCEPT ALL ({right}))"
    ).fetchone()[0]
    only_right = connection.execute(
        f"SELECT count(*) FROM (({right}) EXCEPT ALL ({left}))"
    ).fetchone()[0]
    return rows, only_left, only_right


def compare_roots(
    reference: Path, candidate: Path, years: tuple[int, ...], subdir: str
) -> list[tuple[str, str]]:
    """Compare every layer present in both roots; return (name, status) pairs."""
    results = []
    for year in years:
        for pattern in LAYERS:
            name = pattern.format(year=year)
            left = reference / subdir / f"{name}.parquet"
            right = candidate / subdir / f"{name}.parquet"
            if not left.exists() or not right.exists():
                results.append((name, "missing"))
                continue
            rows, only_left, only_right = compare_files(left, right)
            ok = only_left == 0 and only_right == 0
            results.append((name, f"identical ({rows} rows)" if ok else
                            f"DIFFERENT (+{only_left} / -{only_right})"))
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
