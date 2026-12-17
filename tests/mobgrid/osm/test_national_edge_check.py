from pathlib import Path

import duckdb
import pytest
from mobgrid.osm.national_edge_check import compare_edges


def _write(connection: duckdb.DuckDBPyConnection, path: Path, values: str) -> None:
    connection.execute(
        f"COPY (SELECT * FROM (VALUES {values}) t(edge_key, length_m)) "
        "TO ? (FORMAT PARQUET)",
        [str(path)],
    )


def test_edge_comparison_ignores_order_and_detects_key_and_length_changes(
    tmp_path: Path,
) -> None:
    with duckdb.connect() as connection:
        pilot = tmp_path / "pilot.parquet"
        national = tmp_path / "national.parquet"
        _write(connection, pilot, "('a', 1.0), ('b', 2.0)")
        _write(connection, national, "('b', 2.0), ('a', 1.0)")
        assert compare_edges(connection, pilot, national) == {
            "pilot_edges": 2, "national_edges": 2, "missing": 0,
            "extra": 0, "different_lengths": 0,
        }
        _write(connection, national, "('a', 1.1), ('c', 3.0)")
        assert compare_edges(connection, pilot, national) == {
            "pilot_edges": 2, "national_edges": 2, "missing": 1,
            "extra": 1, "different_lengths": 1,
        }


@pytest.mark.parametrize(
    "values",
    ["('a', 1.0), ('a', 2.0)", "(NULL, 1.0)", "('a', NULL)", "('a', -1.0)"],
)
def test_edge_comparison_rejects_invalid_input(tmp_path: Path, values: str) -> None:
    with duckdb.connect() as connection:
        pilot = tmp_path / "pilot.parquet"
        national = tmp_path / "national.parquet"
        _write(connection, pilot, "('a', 1.0)")
        _write(connection, national, values)
        with pytest.raises(ValueError):
            compare_edges(connection, pilot, national)
