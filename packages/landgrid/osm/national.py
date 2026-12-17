"""National OSM passes read once per snapshot and clipped per area (section 7.2).

The 4 GB France PBF is scanned once per snapshot and tag family (jobs, nature).
The assembled national table is partitioned by département of the feature
centroid. An area then reads the partitions of the départements within
``MARGIN_KM`` of its geometry and clips them, instead of scanning the PBF.
Jobs are keyed on the centroid; nature features are written to every
département their bounding box meets (``partition_by_extent``) and read back
deduplicated, because rivers and large polygons cross several départements.

Known difference from the per-area scan, for jobs: a feature whose centroid lies
more than ``MARGIN_KM`` outside the area but whose geometry reaches into it is
not seen.
"""

from __future__ import annotations

import argparse
import logging
from pathlib import Path

import duckdb
from common.resources import load_resources, national_resources

from landgrid.contours import contours_table
from landgrid.osm import extract

logger = logging.getLogger(__name__)

MARGIN_KM = 60.0
EXTENT_TOLERANCE_M = 1000.0
DEPARTMENTS_FILE = "departments.parquet"
_SIMPLIFY_M = 500.0


def national_area_wkb(
    connection: duckdb.DuckDBPyConnection, national_dir: Path, halo_km: float
) -> bytes:
    """Return the dissolved d?partements buffered by the halo (EPSG:3035)."""
    connection.execute("LOAD spatial")
    row = connection.execute(
        f"""
        SELECT ST_AsWKB(ST_Buffer(ST_Union_Agg(ST_GeomFromWKB(geom_wkb)), ?))
        FROM read_parquet('{extract._sql_path(national_dir / DEPARTMENTS_FILE)}')
        """,
        [halo_km * 1000],
    ).fetchone()
    return bytes(row[0])


def write_departments(
    connection: duckdb.DuckDBPyConnection, contours_path: Path, national_dir: Path
) -> Path:
    """Write simplified EPSG:3035 département polygons used as partition keys."""
    connection.execute("LOAD spatial")
    national_dir.mkdir(parents=True, exist_ok=True)
    target = national_dir / DEPARTMENTS_FILE
    if target.exists():
        return target
    source = contours_table(connection, contours_path)
    connection.execute(
        f"""
        COPY (
            SELECT departement, ST_AsWKB(ST_Simplify(ST_Union_Agg(geom), ?)) AS geom_wkb
            FROM (
                SELECT departement,
                       ST_Transform(ST_MakeValid(geom), 'EPSG:4326', 'EPSG:3035',
                                    true) AS geom
                FROM {source}
            )
            GROUP BY departement
        ) TO '{extract._sql_path(target)}' (FORMAT PARQUET)
        """,
        [_SIMPLIFY_M],
    )
    return target


def partition_by_department(
    connection: duckdb.DuckDBPyConnection,
    source: Path,
    national_dir: Path,
    name: str,
    geometry_expr: str,
) -> Path:
    """Write ``source`` to ``national_dir/name/dept=XX`` keyed on the centroid.

    ``geometry_expr`` is a SQL expression of a source column giving an
    EPSG:3035 geometry (NULL geometries go to ``dept=XX``). Centroids outside
    every département take the nearest one.
    """
    connection.execute("LOAD spatial")
    departments = extract._sql_path(national_dir / DEPARTMENTS_FILE)
    target = national_dir / name
    connection.execute(
        f"""
        CREATE OR REPLACE TEMP TABLE _national_departments AS
        SELECT departement, ST_GeomFromWKB(geom_wkb) AS geom
        FROM read_parquet('{departments}')
        """
    )
    connection.execute(
        f"""
        CREATE OR REPLACE TEMP TABLE _national_features AS
        SELECT row_number() OVER () AS _rid, s.*,
               CASE WHEN {geometry_expr} IS NULL THEN NULL
                    ELSE ST_Centroid({geometry_expr}) END AS _centroid
        FROM read_parquet('{extract._sql_path(source)}') s
        """
    )
    connection.execute(
        """
        CREATE OR REPLACE TEMP TABLE _national_keys AS
        WITH inside AS (
            SELECT f._rid, min(d.departement) AS dept
            FROM _national_features f JOIN _national_departments d
              ON ST_Intersects(d.geom, f._centroid)
            WHERE f._centroid IS NOT NULL
            GROUP BY f._rid
        ),
        outside AS (
            SELECT f._rid, arg_min(d.departement, ST_Distance(d.geom, f._centroid))
                   AS dept
            FROM _national_features f CROSS JOIN _national_departments d
            WHERE f._centroid IS NOT NULL
              AND f._rid NOT IN (SELECT _rid FROM inside)
            GROUP BY f._rid
        )
        SELECT * FROM inside UNION ALL SELECT * FROM outside
        """
    )
    if target.exists():
        for path in target.rglob("*.parquet"):
            path.unlink()
    target.mkdir(parents=True, exist_ok=True)
    connection.execute(
        f"""
        COPY (
            SELECT f.* EXCLUDE (_rid, _centroid),
                   coalesce(k.dept, 'XX') AS dept
            FROM _national_features f LEFT JOIN _national_keys k USING (_rid)
        ) TO '{extract._sql_path(target)}'
        (FORMAT PARQUET, COMPRESSION ZSTD, PARTITION_BY (dept), OVERWRITE_OR_IGNORE)
        """
    )
    return target


def partition_by_extent(
    connection: duckdb.DuckDBPyConnection,
    source: Path,
    national_dir: Path,
    name: str,
) -> int:
    """Write ``source`` to ``national_dir/name/dept=XX`` by geometry extent.

    Each feature (columns ``osm_kind``, ``osm_id``, ``geom`` in EPSG:3035) goes to
    every département whose polygon meets its bounding box (with
    ``EXTENT_TOLERANCE_M`` for the simplified polygons), so a river keeps one
    copy per département it crosses whatever its centroid. A feature whose box
    meets no département takes the nearest one. Rows with a NULL or empty
    geometry are not written. Readers deduplicate on ``(osm_kind, osm_id)``.
    Returns the number of features written (before duplication).
    """
    connection.execute("LOAD spatial")
    departments = extract._sql_path(national_dir / DEPARTMENTS_FILE)
    target = national_dir / name
    connection.execute(
        f"""
        CREATE OR REPLACE TEMP TABLE _extent_departments AS
        SELECT departement, ST_GeomFromWKB(geom_wkb) AS geom,
               ST_Buffer(ST_GeomFromWKB(geom_wkb), {EXTENT_TOLERANCE_M}) AS wide
        FROM read_parquet('{departments}')
        """
    )
    connection.execute(
        f"""
        CREATE OR REPLACE TEMP TABLE _extent_features AS
        SELECT row_number() OVER () AS _rid, s.*,
               ST_MakeEnvelope(ST_XMin(s.geom), ST_YMin(s.geom),
                               ST_XMax(s.geom), ST_YMax(s.geom)) AS _box
        FROM read_parquet('{extract._sql_path(source)}') s
        WHERE s.geom IS NOT NULL AND NOT ST_IsEmpty(s.geom)
        """
    )
    connection.execute(
        """
        CREATE OR REPLACE TEMP TABLE _extent_keys AS
        WITH hit AS (
            SELECT f._rid, d.departement AS dept
            FROM _extent_features f JOIN _extent_departments d
              ON ST_Intersects(d.wide, f._box)
        ),
        miss AS (
            SELECT f._rid, arg_min(d.departement, ST_Distance(d.geom, f._box)) AS dept
            FROM _extent_features f CROSS JOIN _extent_departments d
            WHERE f._rid NOT IN (SELECT _rid FROM hit)
            GROUP BY f._rid
        )
        SELECT * FROM hit UNION ALL SELECT * FROM miss
        """
    )
    if target.exists():
        for path in target.rglob("*.parquet"):
            path.unlink()
    target.mkdir(parents=True, exist_ok=True)
    connection.execute(
        f"""
        COPY (
            SELECT f.* EXCLUDE (_rid, _box), k.dept
            FROM _extent_features f JOIN _extent_keys k USING (_rid)
        ) TO '{extract._sql_path(target)}'
        (FORMAT PARQUET, COMPRESSION ZSTD, PARTITION_BY (dept), OVERWRITE_OR_IGNORE)
        """
    )
    count = connection.execute("SELECT count(*) FROM _extent_features").fetchone()
    return int(count[0])


def area_partition_glob(
    connection: duckdb.DuckDBPyConnection,
    national_dir: Path,
    name: str,
    area_wkb: bytes,
) -> list[str]:
    """Return the partition files of départements within ``MARGIN_KM`` of the area."""
    connection.execute("LOAD spatial")
    rows = connection.execute(
        f"""
        SELECT departement
        FROM read_parquet('{extract._sql_path(national_dir / DEPARTMENTS_FILE)}')
        WHERE ST_DWithin(ST_GeomFromWKB(geom_wkb), ST_GeomFromWKB(?), ?)
        """,
        [area_wkb, MARGIN_KM * 1000],
    ).fetchall()
    codes = {row[0] for row in rows} | {"XX"}
    files = []
    for code in sorted(codes):
        files.extend(
            path.as_posix()
            for path in (national_dir / name / f"dept={code}").glob("*.parquet")
        )
    if not files:
        raise FileNotFoundError(
            f"no national partitions for {name!r} under {national_dir}"
        )
    return files


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="landgrid.osm.national",
        description="Scan a France PBF once per snapshot and partition by département.",
    )
    sub = parser.add_subparsers(dest="family", required=True)
    for family in ("jobs", "nature"):
        item = sub.add_parser(family)
        item.add_argument("--root", type=Path, default=Path("."))
        item.add_argument("--year", type=int, required=True,
                          help="OSM year for jobs; state (2021/2023) for nature")
        item.add_argument("--pbf", type=Path,
                          help="sample run: read this PBF (e.g. Monaco) instead")
        item.add_argument("--output-dir", type=Path,
                          help="national directory (default under data/interim)")
    return parser


def main(argv: list[str] | None = None) -> int:
    """Run one national pass; implemented in the family modules."""
    args = _parser().parse_args(argv)
    root = args.root.resolve()
    resources = load_resources(root / "config" / "resources.yaml")
    with national_resources(resources, root):
        if args.family == "jobs":
            from landgrid.jobs import osm_public

            return osm_public.run_national(
                root, args.year, args.pbf, args.output_dir
            )
        from landgrid.nature import pipeline

        return pipeline.run_national(root, args.year, args.pbf, args.output_dir)


if __name__ == "__main__":
    raise SystemExit(main())
