"""BPE service data handling for section 7.3."""

from __future__ import annotations

import errno
import hashlib
import json
import logging
import os
import time
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path

import duckdb
from common.duckdb_io import has_resource_environment, open_connection
from common.fileio import replace_with_retry
from common.grid import _CELL_ID_BASE

from landgrid.contours import SHARED_DIRECTORY, contours_table
from landgrid.jobs.controls import _file_signatures
from landgrid.origins.job import logged_job
from landgrid.services.code_list import ServicesConfig, load_config
from landgrid.services.shared import (
    _build_geometry,
    _input_paths,
    _load_codes,
    _pilot_parameters,
    _read_code_labels,
    load_data,
)

logger = logging.getLogger(__name__)


@contextmanager
def _timed_stage(stage: str) -> Generator[None, None, None]:
    started = time.perf_counter()
    try:
        yield
    finally:
        logger.warning(
            "Services stage %s elapsed %.2f seconds",
            stage,
            time.perf_counter() - started,
        )


TILE_M = 10_000


def _build_tiles(
    connection: duckdb.DuckDBPyConnection, name: str, source: str
) -> None:
    """Clip the single area polygon `source` to a grid of TILE_M tiles.

    Creates {name}_tiles(tx, ty, geom) in EPSG:3035 metres so that point
    membership can be tested against one small piece found by arithmetic on the
    coordinates, with the same result as testing the whole polygon.
    """
    connection.execute(f"""
        CREATE TEMP TABLE {name}_tiles AS
        WITH b AS (
            SELECT geom,
                   floor(ST_XMin(geom) / {TILE_M})::BIGINT AS x0,
                   floor(ST_XMax(geom) / {TILE_M})::BIGINT AS x1,
                   floor(ST_YMin(geom) / {TILE_M})::BIGINT AS y0,
                   floor(ST_YMax(geom) / {TILE_M})::BIGINT AS y1
            FROM {source}
        ), t AS (
            SELECT geom, tx, ty,
                   ST_MakeEnvelope(tx * {TILE_M}, ty * {TILE_M},
                                   (tx + 1) * {TILE_M}, (ty + 1) * {TILE_M}) AS box
            FROM b,
                 LATERAL (SELECT unnest(range(b.x0, b.x1 + 1)) AS tx),
                 LATERAL (SELECT unnest(range(b.y0, b.y1 + 1)) AS ty)
        )
        SELECT tx, ty, ST_Intersection(geom, box) AS geom FROM t
        WHERE ST_Intersects(geom, box)
    """)


def _covers(name: str, x: str, y: str) -> str:
    """SQL predicate: point (x, y) lies in the polygon tiled as {name}_tiles."""
    return (
        f"coalesce(EXISTS (SELECT 1 FROM {name}_tiles t "
        f"WHERE t.tx = floor(({x}) / {TILE_M})::BIGINT "
        f"AND t.ty = floor(({y}) / {TILE_M})::BIGINT "
        f"AND ST_Covers(t.geom, ST_Point({x}, {y}))), false)"
    )


def _create_populated_communes(
    connection: duckdb.DuckDBPyConnection, department: str, resolution_m: int
) -> None:
    """Find each core commune's most populated cell centre (section 7.3)."""
    bad_origins = connection.execute("""
        SELECT count(*) FROM origins WHERE cell_id IS NULL OR cell_id < 0
          OR ind IS NULL OR ind < 0 OR NOT isfinite(ind)
    """).fetchone()[0]
    if bad_origins:
        raise ValueError(f"invalid origin cells: {bad_origins}")
    connection.execute(
        "CREATE TEMP TABLE service_core_communes AS "
        "SELECT code, geom FROM communes WHERE departement = ?",
        [department],
    )
    connection.execute(f"""
        CREATE TEMP TABLE service_origin_points AS
        SELECT cell_id, ind,
               ST_Point((cell_id % {_CELL_ID_BASE}) * ? + ? / 2.0,
                        (cell_id // {_CELL_ID_BASE}) * ? + ? / 2.0) AS point
        FROM origins
    """, [resolution_m] * 4)
    connection.execute("""
        CREATE TEMP TABLE populated_communes AS
        SELECT code, cell_id, ind, point
        FROM service_origin_points JOIN service_core_communes
          ON ST_Covers(geom, point)
        QUALIFY row_number() OVER (PARTITION BY code ORDER BY ind DESC, cell_id) = 1
    """)


def _service_membership(connection: duckdb.DuckDBPyConnection) -> None:
    """Test original and placed points against halo and core (section 7.3)."""
    connection.execute("""
        CREATE TEMP TABLE service_membership_points AS
        SELECT source_id, 'original' AS kind, original_point AS geom
        FROM service_placed WHERE original_point IS NOT NULL
        UNION ALL
        SELECT source_id, 'final', final_point
        FROM service_placed WHERE final_point IS NOT NULL
    """)
    connection.execute("""
        CREATE TEMP TABLE service_membership_areas AS
        SELECT 'halo' AS area, geom FROM service_halo_tiles
        UNION ALL
        SELECT 'core', geom FROM service_department_tiles
    """)
    connection.execute("""
        CREATE TEMP TABLE service_membership AS
        WITH matched AS (
            SELECT p.source_id,
                   bool_or(p.kind = 'original' AND a.area = 'halo') AS original_halo,
                   bool_or(p.kind = 'final' AND a.area = 'halo') AS final_halo,
                   bool_or(p.kind = 'final' AND a.area = 'core') AS final_core
            FROM service_membership_points p
            JOIN service_membership_areas a ON ST_Covers(a.geom, p.geom)
            GROUP BY p.source_id
        )
        SELECT p.source_id, coalesce(m.original_halo, false) AS original_halo,
               coalesce(m.final_halo, false) AS final_halo,
               coalesce(m.final_core, false) AS final_core
        FROM service_placed p LEFT JOIN matched m USING (source_id)
    """)


def place_services(
    connection: duckdb.DuckDBPyConnection,
    vintage: str,
    year: int,
    department: str,
    resolution_m: int,
    parent_resolution_m: int,
) -> None:
    """Place selected equipment and assign EPSG:3035 grid cells (section 7.3).

    The input relations are bpe{vintage}, service_codes, communes (EPSG:3035
    polygons), origins (200 m cell_id and individuals), pilot_department and
    pilot_halo. Coordinates in the resulting relations are in metres.
    """
    if vintage not in ("2021", "2025"):
        raise ValueError(f"unsupported BPE vintage: {vintage}")
    if (
        resolution_m <= 0
        or parent_resolution_m <= resolution_m
        or parent_resolution_m % resolution_m
    ):
        raise ValueError("invalid grid resolutions")
    bounds = connection.execute("""
        SELECT ST_XMin(ST_Envelope(projected)), ST_YMin(ST_Envelope(projected)),
               ST_XMax(ST_Envelope(projected)), ST_YMax(ST_Envelope(projected))
        FROM (
            SELECT ST_Transform(geom, 'EPSG:3035', 'EPSG:2154',
                                always_xy := true) AS projected
            FROM pilot_halo
        )
    """).fetchone()
    if bounds is None or any(value is None for value in bounds):
        raise ValueError("services halo has no projected bounds")
    connection.execute(
        "CREATE TEMP TABLE service_halo_bounds AS "
        "SELECT ?::DOUBLE min_x, ?::DOUBLE min_y, "
        "?::DOUBLE max_x, ?::DOUBLE max_y",
        list(bounds),
    )
    _build_tiles(connection, "service_halo", "pilot_halo")
    _build_tiles(connection, "service_department", "pilot_department")
    connection.execute(f"""
        CREATE TEMP TABLE commune_flags AS
        SELECT code, px, py,
               {_covers("service_halo", "px", "py")} AS in_halo,
               {_covers("service_department", "px", "py")} AS in_department
        FROM (
            SELECT code, ST_X(pt) AS px, ST_Y(pt) AS py
            FROM (SELECT code, ST_PointOnSurface(geom) AS pt FROM communes)
        )
    """)
    connection.execute("""
        CREATE TEMP TABLE service_area_communes AS
        SELECT code FROM commune_flags WHERE in_halo
    """)
    connection.execute(f"""
        CREATE TEMP TABLE service_bpe_scope AS
        SELECT b.*, s.group_name
        FROM bpe{vintage} b JOIN service_codes s
          ON s.code = b.TYPEQU AND s.vintage = ?
        CROSS JOIN service_halo_bounds bounds
        WHERE b.DEP NOT LIKE '97%' AND b.DEP NOT LIKE '98%'
          AND (
              b.DEP = ?
              OR b.DEPCOM IN (SELECT code FROM service_area_communes)
              OR coalesce(b.epsg, '') <> '2154'
              OR (b.x BETWEEN bounds.min_x AND bounds.max_x
                  AND b.y BETWEEN bounds.min_y AND bounds.max_y)
          )
    """, [vintage, department])
    invalid_coordinates = connection.execute("""
        SELECT count(*) FROM service_bpe_scope
        WHERE x IS NOT NULL AND y IS NOT NULL
          AND (NOT isfinite(x) OR NOT isfinite(y) OR epsg IS NULL)
    """).fetchone()[0]
    if invalid_coordinates:
        raise ValueError(
            f"{invalid_coordinates} equipment have invalid coordinates/CRS"
        )
    _create_populated_communes(connection, department, resolution_m)
    connection.execute(
        """
        CREATE TEMP TABLE service_placed AS
        WITH selected AS (
            SELECT row_number() OVER () AS source_id, b.*,
                   CASE WHEN b.x IS NOT NULL AND b.y IS NOT NULL THEN
                       ST_Transform(ST_Point(b.x, b.y), 'EPSG:' || b.epsg,
                                    'EPSG:3035', always_xy := true)
                   END AS original_point,
                   (b.x IS NULL OR b.y IS NULL) AS missing_coordinates,
                   CASE WHEN ? = '2021' THEN b.quality_xy = 'Mauvaise'
                        ELSE b.precision = '>= 500' END AS imprecise
            FROM service_bpe_scope b
        ), placed AS (
            SELECT s.*, f.in_halo AS commune_halo,
                   CASE WHEN NOT missing_coordinates AND NOT coalesce(imprecise, false)
                        THEN original_point
                        WHEN p.point IS NOT NULL AND f.in_department THEN p.point
                        WHEN f.code IS NOT NULL THEN ST_Point(f.px, f.py)
                   END AS final_point,
                   CASE WHEN NOT missing_coordinates AND NOT coalesce(imprecise, false)
                             AND ? = '2025'
                             AND (precision IS NULL OR precision IN ('_Z', '_U'))
                        THEN 'source coordinates, precision not given'
                        WHEN NOT missing_coordinates AND NOT coalesce(imprecise, false)
                        THEN 'coordinates'
                        WHEN p.point IS NOT NULL AND f.in_department
                        THEN 'population'
                        WHEN f.code IS NOT NULL THEN 'commune'
                        ELSE 'unplaceable' END AS placement_method
            FROM selected s LEFT JOIN commune_flags f ON f.code = s.DEPCOM
            LEFT JOIN populated_communes p ON p.code = s.DEPCOM
        )
        SELECT * FROM placed
    """,
        [vintage, vintage],
    )
    _service_membership(connection)
    connection.execute("""
        CREATE TEMP TABLE service_candidates AS
        SELECT p.*, m.original_halo, m.final_halo, m.final_core
        FROM service_placed p JOIN service_membership m USING (source_id)
    """)
    connection.execute(
        """
        CREATE TEMP TABLE service_dropped AS
        SELECT * FROM service_candidates
        WHERE (DEP = ? OR original_halo OR commune_halo)
          AND (final_point IS NULL OR NOT final_halo)
    """,
        [department],
    )
    invalid_points = connection.execute(f"""
        SELECT count(*) FROM service_candidates
        WHERE final_halo AND (
            NOT isfinite(ST_X(final_point)) OR NOT isfinite(ST_Y(final_point))
            OR ST_X(final_point) < 0 OR ST_Y(final_point) < 0
            OR floor(ST_X(final_point) / {resolution_m}) >= {_CELL_ID_BASE}
        )
    """).fetchone()[0]
    if invalid_points:
        raise ValueError(f"{invalid_points} services have invalid grid coordinates")
    connection.execute(
        f"""
        CREATE TEMP TABLE service_points AS
        WITH located AS (
            SELECT *, ST_X(final_point) AS final_x, ST_Y(final_point) AS final_y
            FROM service_candidates WHERE final_halo
        )
        SELECT ?::INTEGER AS year, year AS vintage, TYPEQU, group_name, DEPCOM,
               quality_xy, quality_geoloc, precision, final_x AS x, final_y AS y,
               (floor(final_y / {resolution_m})::BIGINT * {_CELL_ID_BASE}
                 + floor(final_x / {resolution_m})::BIGINT) AS cell_id_200m,
               (floor(final_y / {parent_resolution_m})::BIGINT * {_CELL_ID_BASE}
                 + floor(final_x / {parent_resolution_m})::BIGINT) AS cell_id_1km,
               placement_method, final_core AS inside_core, source_id
        FROM located
    """,
        [year],
    )


def aggregate_services(
    connection: duckdb.DuckDBPyConnection, year: int, scenario: str
) -> None:
    """Count equipment per group and nested grid cell (section 7.6)."""
    for resolution in ("200m", "1km"):
        connection.execute(
            f"""
            CREATE TEMP TABLE services_{resolution} AS
            SELECT ?::INTEGER AS year, ? AS scenario,
                   cell_id_{resolution} AS cell_id, group_name AS "group",
                   count(*)::BIGINT AS count
            FROM service_points GROUP BY ALL
        """,
            [year, scenario],
        )
    counts = connection.execute("""
        SELECT (SELECT count(*) FROM service_points),
               (SELECT coalesce(sum(count), 0) FROM services_200m),
               (SELECT coalesce(sum(count), 0) FROM services_1km)
    """).fetchone()
    if len(set(counts)) != 1:
        raise ValueError(f"service counts are not conserved: {counts}")
    mismatches = connection.execute("""
        SELECT count(*) FROM
        (SELECT "group", sum(count) AS n FROM services_200m GROUP BY 1) a
        FULL JOIN
        (SELECT "group", sum(count) AS n FROM services_1km GROUP BY 1) b
        USING ("group") WHERE a.n IS DISTINCT FROM b.n
    """).fetchone()[0]
    if mismatches:
        raise ValueError("service group totals differ between resolutions")


def reconcile_counts(connection: duckdb.DuckDBPyConnection) -> None:
    """Reconcile original-scope counts with final-point counts (section 7.3)."""
    connection.execute("""
        CREATE TEMP TABLE service_reconciliation AS
        SELECT group_name, area,
               countif(baseline) AS baseline,
               countif(NOT baseline AND retained AND missing_coordinates)
                   AS added_unlocated,
               countif(baseline AND dropped) AS dropped,
               countif(NOT baseline AND retained AND NOT missing_coordinates)
                   AS moved_in,
               countif(baseline AND NOT retained AND NOT dropped) AS moved_out,
               countif(retained) AS retained
        FROM reconciliation_input GROUP BY ALL
    """)
    errors = connection.execute("""
        SELECT count(*) FROM service_reconciliation
        WHERE baseline + added_unlocated - dropped + moved_in - moved_out <> retained
    """).fetchone()[0]
    if errors:
        raise ValueError("service area reconciliation does not balance")


def _write_parquet(
    connection: duckdb.DuckDBPyConnection, table: str, path: Path
) -> None:
    """Atomically publish a DuckDB relation as Parquet."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp.parquet")
    connection.execute(f"COPY {table} TO ? (FORMAT PARQUET)", [str(temporary)])
    replace_with_retry(temporary, path)


def _write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp.json")
    temporary.write_text(
        json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    replace_with_retry(temporary, path)


@contextmanager
def _selection_lock(path: Path) -> Generator[None, None, None]:
    """Serialize shared BPE cache creation across area processes."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as lock:
        if os.name == "nt":
            import msvcrt

            while True:
                lock.seek(0)
                try:
                    msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError as error:
                    if error.errno not in (errno.EACCES, errno.EDEADLK):
                        raise
                    time.sleep(0.1)
            try:
                yield
            finally:
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(lock.fileno(), fcntl.LOCK_UN)


def _load_selected(
    connection: duckdb.DuckDBPyConnection,
    root: Path,
    config: ServicesConfig,
    files: dict[str, dict[str, Path]],
    year: int,
    vintage: str,
) -> None:
    """Share the selected national BPE input across areas (section 7.3)."""
    inputs = [
        files[vintage]["data"],
        root / "config" / "services.yaml",
        root / "packages" / "landgrid" / "services" / "shared.py",
    ]
    signature = _file_signatures(inputs, root)
    selected_codes = [
        row[0]
        for row in connection.execute(
            "SELECT DISTINCT code FROM service_codes WHERE vintage = ? ORDER BY code",
            [vintage],
        ).fetchall()
    ]
    if not selected_codes:
        raise ValueError(f"no selected BPE codes for vintage {vintage}")
    identity = {"inputs": signature, "vintage": vintage, "codes": selected_codes}
    digest = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
    directory = root / SHARED_DIRECTORY
    name = Path(config.input_checkpoint_pattern.format(year=year)).stem
    data = directory / f"{name}_{digest}.parquet"
    with _selection_lock(directory / f"{name}_{digest}.lock"):
        if not data.is_file():
            load_data(connection, files, (vintage,))
            connection.execute(
                f"""
                CREATE TEMP TABLE selected_checkpoint AS
                SELECT b.* FROM bpe{vintage} b
                SEMI JOIN service_codes s ON b.TYPEQU = s.code AND s.vintage = ?
                """,
                [vintage],
            )
            _write_parquet(connection, "selected_checkpoint", data)
            connection.execute(f"DROP TABLE bpe{vintage}")
            connection.execute("DROP TABLE selected_checkpoint")
    path = data.as_posix().replace("'", "''")
    connection.execute(
        f"CREATE TEMP VIEW bpe{vintage} AS SELECT * FROM read_parquet('{path}')"
    )


def _create_reconciliation(
    connection: duckdb.DuckDBPyConnection,
    vintage: str,
    department: str,
    reference: Path,
    halo_bounds: tuple[float, float, float, float],
    check_reference: bool = True,
) -> None:
    """Reconcile final geometry against the checker's published totals.

    The published group counts exist for the reference département only; other
    areas skip that comparison.
    """
    connection.execute(
        """
        CREATE TEMP TABLE reconciliation_input AS
        SELECT group_name, 'core' AS area,
               coalesce(DEP = ? AND (? <> '2025' OR epsg = '2154'), false) AS baseline,
               (final_halo AND final_core) AS retained,
               missing_coordinates, (final_point IS NULL) AS dropped
        FROM service_candidates
        UNION ALL
        SELECT group_name, 'halo_50km',
               coalesce(original_halo AND (? <> '2025' OR epsg = '2154')
                        AND x BETWEEN ? AND ? AND y BETWEEN ? AND ?, false),
               final_halo, missing_coordinates, (final_point IS NULL)
        FROM service_candidates
    """,
        [
            department,
            vintage,
            vintage,
            halo_bounds[0],
            halo_bounds[2],
            halo_bounds[1],
            halo_bounds[3],
        ],
    )
    reconcile_counts(connection)
    mismatches = connection.execute(
        """
        WITH expected AS (
            SELECT DISTINCT group_name, area FROM service_codes
            CROSS JOIN (VALUES ('core'), ('halo_50km')) a(area)
            WHERE vintage = ?
        ), reference AS (
            SELECT "group" AS group_name,
                   CASE area WHEN 'Gironde' THEN 'core' WHEN 'halo' THEN 'halo_50km'
                        ELSE area END AS area,
                   equipment_count
            FROM read_csv_auto(?, all_varchar = true)
            WHERE vintage = ? AND level = 'group'
        )
        SELECT count(*) FROM expected e
        FULL JOIN reference r USING (group_name, area)
        FULL JOIN service_reconciliation s USING (group_name, area)
        WHERE e.group_name IS NULL OR r.group_name IS NULL
          OR cast(r.equipment_count AS BIGINT) <> coalesce(s.baseline, 0)
    """,
        [vintage, str(reference), vintage],
    ).fetchone()[0]
    if check_reference and mismatches:
        raise ValueError(f"{mismatches} published BPE group counts do not match")
    unaccounted = connection.execute(
        """
        SELECT count(*) FROM service_candidates c
        WHERE DEP = ?
          AND NOT EXISTS
              (SELECT 1 FROM service_points p WHERE p.source_id = c.source_id)
          AND NOT EXISTS
              (SELECT 1 FROM service_dropped d WHERE d.source_id = c.source_id)
    """,
        [department],
    ).fetchone()[0]
    if unaccounted:
        raise ValueError(f"{unaccounted} department records were not accounted for")


def _report_data(
    connection: duckdb.DuckDBPyConnection, year: int, vintage: str
) -> dict[str, object]:
    """Collect aggregate-only reconciliation, placement and cell statistics."""
    reconciliation = connection.execute("""
        SELECT group_name, area, baseline, added_unlocated, dropped,
               moved_in, moved_out, retained
        FROM service_reconciliation ORDER BY group_name, area
    """).fetchall()
    methods = connection.execute("""
        SELECT group_name, placement_method, count(*) FROM service_points
        GROUP BY ALL ORDER BY 1, 2
    """).fetchall()
    cells = connection.execute("""
        SELECT '200m', "group", count(*), sum(count),
               sum(count) FILTER (WHERE count > 1)
        FROM services_200m GROUP BY 1, 2
        UNION ALL
        SELECT '1km', "group", count(*), sum(count),
               sum(count) FILTER (WHERE count > 1)
        FROM services_1km GROUP BY 1, 2 ORDER BY 1, 2
    """).fetchall()
    dropped = connection.execute("""
        SELECT group_name, DEPCOM,
               CASE WHEN final_point IS NULL THEN 'commune not found'
                    ELSE 'outside halo' END AS reason, count(*)
        FROM service_dropped GROUP BY ALL ORDER BY 1, 2, 3
    """).fetchall()
    return {
        "year": year,
        "vintage": vintage,
        "reconciliation": reconciliation,
        "methods": methods,
        "cells": cells,
        "dropped": dropped,
    }


def _render_report(root: Path, config: ServicesConfig) -> None:
    """Regenerate the combined aggregate report from annual checkpoints."""
    lines = [
        "# Step 5 services pilot",
        "",
        "Area membership uses final points; the published halo includes the core.",
        "The published core counts already include its unlocated records.",
        "Added unlocated records are those absent from the published area count.",
        "Moves include differences between source-department and final-point scopes.",
        "",
    ]
    for year in config.states:
        path = root / config.report_data_pattern.format(year=year)
        checkpoint = root / config.checkpoint_pattern.format(year=year)
        if not path.is_file() or not checkpoint.is_file():
            lines.extend([f"## {year}", "", "Not built.", ""])
            continue
        state = json.loads(checkpoint.read_text(encoding="utf-8"))
        input_paths = [root / name for name in state["inputs"]]
        output_paths = [root / name for name in state["outputs"]]
        if state["inputs"] != _file_signatures(input_paths, root) or state[
            "outputs"
        ] != _file_signatures(output_paths, root):
            lines.extend([f"## {year}", "", "Checkpoint is stale; rebuild.", ""])
            continue
        data = json.loads(path.read_text(encoding="utf-8"))
        lines.extend(
            [
                f"## {year} (BPE {data['vintage']})",
                "",
                "### Count reconciliation",
                "",
                "| Group | Area | Data page | Added unlocated | Dropped | Moved in | "
                "Moved out | Retained |",
                "|---|---|---:|---:|---:|---:|---:|---:|",
            ]
        )
        for row in data["reconciliation"]:
            lines.append("| " + " | ".join(map(str, row)) + " |")
        lines.extend(
            [
                "",
                "### Placement methods",
                "",
                "| Group | Method | Count |",
                "|---|---|---:|",
            ]
        )
        for row in data["methods"]:
            lines.append("| " + " | ".join(map(str, row)) + " |")
        lines.extend(
            [
                "",
                "### Occupied cells and sharing",
                "",
                "| Resolution | Group | Cells | Equipment | "
                "Equipment in shared cells |",
                "|---|---|---:|---:|---:|",
            ]
        )
        for res, group, cells, total, shared in data["cells"]:
            shared = shared or 0
            lines.append(
                f"| {res} | {group} | {cells} | {total} | "
                f"{shared} ({100 * shared / total:.1f}%) |"
            )
        lines.extend(
            [
                "",
                "200 m and 1 km totals match for every group.",
                "",
                "### Dropped equipment",
                "",
                "| Group | Commune | Reason | Count |",
                "|---|---|---|---:|",
            ]
        )
        for row in data["dropped"]:
            lines.append("| " + " | ".join(str(x) for x in row) + " |")
        lines.append("")
    path = root / config.report
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp.md")
    temporary.write_text("\n".join(lines), encoding="utf-8")
    replace_with_retry(temporary, path)


def run(root: Path, year: int) -> None:
    """Build core service products for one state (sections 7.3 and 7.6)."""
    root = root.resolve()
    config_path = root / "config" / "services.yaml"
    config = load_config(config_path)
    if year not in config.states:
        raise ValueError(f"unsupported state: {year}")
    vintage = config.states[year]
    files = _input_paths(root)
    origin = root / config.origin_pattern.format(year=year)
    reference = root / config.reference_counts
    required = [
        files[vintage]["data"],
        files["2021"]["varmod"],
        files["2025"]["typequ"],
        files["2025"]["contours"],
        origin,
        reference,
        config_path,
        root / "config" / "pilot.yaml",
        root / "config" / "sources.yaml",
        root / "packages" / "landgrid" / "services" / "bpe.py",
        root / "packages" / "landgrid" / "services" / "shared.py",
        root / "packages" / "landgrid" / "services" / "code_list.py",
    ]
    for path in required:
        if not path.is_file():
            raise FileNotFoundError(f"Missing service input: {path}")
    child, parent = config.resolutions_m
    points = root / config.points_pattern.format(year=year)
    cell_files = [
        root / config.cells_pattern.format(year=year, resolution=res)
        for res in config.resolutions_m
    ]
    report_data = root / config.report_data_pattern.format(year=year)
    checkpoint = root / config.checkpoint_pattern.format(year=year)
    outputs = [points, *cell_files, report_data]
    inputs = _file_signatures(required, root)
    with logged_job(
        root / config.log_directory,
        f"services_{year}",
        [str(p) for p in required],
        config.log_suppression_threshold,
    ) as summary:
        if checkpoint.is_file() and all(path.is_file() for path in outputs):
            state = json.loads(checkpoint.read_text(encoding="utf-8"))
            if state == {"inputs": inputs, "outputs": _file_signatures(outputs, root)}:
                _render_report(root, config)
                data = json.loads(report_data.read_text(encoding="utf-8"))
                summary.counts["retained"] = sum(row[2] for row in data["methods"])
                summary.counts["dropped"] = sum(row[3] for row in data["dropped"])
                summary.outputs.extend(str(p) for p in [*outputs, root / config.report])
                summary.warnings.append("Reused completed checkpoint.")
                return
        connection = open_connection()
        try:
            connection.execute("LOAD spatial")
            department, halo_km, temp_directory = _pilot_parameters(root)
            if not has_resource_environment():
                connection.execute("SET temp_directory = ?", [str(temp_directory)])
            with _timed_stage("read-code-labels-and-groups"):
                labels = {
                    "2021": _read_code_labels(
                        connection, files["2021"]["varmod"], "2021"
                    ),
                    "2025": _read_code_labels(
                        connection, files["2025"]["typequ"], "2025"
                    ),
                }
                _load_codes(connection, labels, config)
            with _timed_stage("load-selected-bpe"):
                _load_selected(connection, root, config, files, year, vintage)
            with _timed_stage("build-area-geometry"):
                halo_bounds = _build_geometry(connection, files, department, halo_km)
                contours_source = contours_table(
                    connection, files["2025"]["contours"]
                )
                connection.execute(
                    f"""
                    CREATE TEMP TABLE communes AS
                    SELECT code, departement,
                           ST_Transform(ST_MakeValid(geom), 'EPSG:4326',
                                        'EPSG:3035', always_xy := true) AS geom
                    FROM {contours_source}
                    WHERE departement NOT LIKE '97%' AND departement NOT LIKE '98%'
                """
                )
                connection.execute(
                    """
                    CREATE TEMP TABLE pilot_department AS
                    SELECT ST_Union_Agg(geom) AS geom FROM communes
                    WHERE departement = ?
                """,
                    [department],
                )
            with _timed_stage("load-origins"):
                connection.execute(
                    """
                    CREATE TEMP TABLE origins AS
                    SELECT cell_id, ind FROM read_parquet(?)
                """,
                    [str(origin)],
                )
            with _timed_stage("place-services"):
                place_services(
                    connection, vintage, year, department, child, parent
                )
            with _timed_stage("aggregate-services"):
                aggregate_services(connection, year, config.scenario)
            with _timed_stage("reconcile-published-counts"):
                _create_reconciliation(
                    connection,
                    vintage,
                    department,
                    reference,
                    halo_bounds,
                    check_reference=department == config.reference_department,
                )
            with _timed_stage("write-service-outputs"):
                connection.execute("""
                    CREATE TEMP VIEW output_points AS
                    SELECT * EXCLUDE (group_name, source_id), group_name AS "group"
                    FROM service_points
                """)
                _write_parquet(connection, "output_points", points)
                _write_parquet(connection, "services_200m", cell_files[0])
                _write_parquet(connection, "services_1km", cell_files[1])
                _write_json(report_data, _report_data(connection, year, vintage))
            _write_json(
                checkpoint,
                {
                    "inputs": inputs,
                    "outputs": _file_signatures(outputs, root),
                },
            )
            _render_report(root, config)
            summary.counts["retained"] = connection.execute(
                "SELECT count(*) FROM service_points"
            ).fetchone()[0]
            summary.counts["dropped"] = connection.execute(
                "SELECT count(*) FROM service_dropped"
            ).fetchone()[0]
            summary.outputs.extend(str(p) for p in [*outputs, root / config.report])
        finally:
            connection.close()
