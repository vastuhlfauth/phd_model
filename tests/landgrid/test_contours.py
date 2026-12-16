"""Shared contours Parquet (national runner)."""

from __future__ import annotations

import json
from pathlib import Path

import duckdb
from landgrid.contours import contours_table


def _write_contours(path: Path) -> None:
    features = [
        {
            "type": "Feature",
            "properties": {"code": code, "departement": department},
            "geometry": {
                "type": "Polygon",
                "coordinates": [[[x, 0], [x + 1, 0], [x + 1, 1], [x, 0]]],
            },
        }
        for code, department, x in (("33001", "33", 0), ("34001", "34", 2))
    ]
    path.write_text(
        json.dumps({"type": "FeatureCollection", "features": features}),
        encoding="utf-8",
    )


def test_contours_converted_once_and_reused(tmp_path: Path) -> None:
    source = tmp_path / "contours.geojson"
    _write_contours(source)
    shared = tmp_path / "shared"
    connection = duckdb.connect()

    first = contours_table(connection, source, shared)
    parquet = list(shared.glob("*.parquet"))
    assert len(parquet) == 1 and first.startswith("read_parquet(")
    stamp = parquet[0].stat().st_mtime_ns
    rows = connection.execute(
        f"SELECT code, departement, ST_Area(geom) FROM {first} ORDER BY code"
    ).fetchall()
    assert [row[:2] for row in rows] == [("33001", "33"), ("34001", "34")]
    assert rows[0][2] == 0.5

    assert contours_table(connection, source, shared) == first
    assert len(list(shared.glob("*.parquet"))) == 1
    assert parquet[0].stat().st_mtime_ns == stamp
