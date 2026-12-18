"""Shared national Parquet copy of the 2026 commune contours.

Reading the contours GeoJSON takes about a minute; every area and stage used to
repeat it. The file is converted once to Parquet (same columns, EPSG:4326
geometry) in a directory shared by all areas, keyed on the source size and
modification time.
"""

from __future__ import annotations

import os
from pathlib import Path

import duckdb
from common.fileio import replace_with_retry

SHARED_DIRECTORY = Path("data") / "interim" / "landgrid" / "shared"


def _sql_path(path: Path) -> str:
    return str(path).replace("\\", "/").replace("'", "''")


def contours_table(
    connection: duckdb.DuckDBPyConnection,
    contours_path: Path,
    shared_dir: Path | None = None,
) -> str:
    """Return a SQL table expression reading the contours (WGS84, source columns).

    Builds the shared Parquet on first use; falls back to ``ST_Read`` when the
    source is not a file that can be converted.
    """
    contours_path = Path(contours_path)
    connection.execute("LOAD spatial")
    if not contours_path.is_file():
        return f"ST_Read('{_sql_path(contours_path)}')"
    stat = contours_path.stat()
    directory = Path(shared_dir) if shared_dir is not None else SHARED_DIRECTORY
    target = directory / (
        f"{contours_path.stem}_{stat.st_size}_{int(stat.st_mtime)}.parquet"
    )
    if not target.exists():
        directory.mkdir(parents=True, exist_ok=True)
        temporary = target.with_name(f"{target.name}.{os.getpid()}.tmp")
        connection.execute(
            f"COPY (SELECT * FROM ST_Read('{_sql_path(contours_path)}')) "
            f"TO '{_sql_path(temporary)}' (FORMAT PARQUET)"
        )
        replace_with_retry(temporary, target)
    return f"read_parquet('{_sql_path(target)}')"
