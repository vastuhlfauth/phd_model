"""National assembly of the per-area landgrid tables.

``python -m landgrid.national_assembly --state 2021`` reads
``data/areas/dXX/data/interim/landgrid`` for every area, keeps the cells whose
EPSG:3035 centre lies in the area's own département, assigns uncovered centres
to the nearest available area, and sums jobs allocated by all areas per cell.
Writes ``data/base/national/{state}/{layer}.parquet`` with a ``department``
column and the checks of ``docs/data/national_landgrid_check.md``.
"""

from __future__ import annotations

import argparse
import math
from pathlib import Path

import duckdb
from acquire.manifest import load_manifest
from common.areas import AREAS_DIR
from common.duckdb_io import open_connection
from common.grid import _CELL_ID_BASE

from landgrid import destinations
from landgrid.nature.pipeline import _find_source, _source_path

MIN_COUNT = 50
INTERIM = Path("data") / "interim" / "landgrid"
# layer name -> (file pattern, resolution m); None = already flagged by inside_core
LAYERS: dict[str, tuple[str, int | None]] = {
    "origins_200m": ("origins_{y}_200m", 200),
    "origins_1km": ("origins_{y}_1km", 1000),
    "services_200m": ("services_{y}_200m", 200),
    "services_1km": ("services_{y}_1000m", 1000),
    "nature_200m": ("nature_{y}_200m", 200),
    "nature_1km": ("nature_{y}_1000m", 1000),
    "social_200m": ("social_{y}_200m", 200),
    "social_1km": ("social_{y}_1000m", 1000),
    "jobs_200m": ("jobs_{y}_200m", 200),
    "jobs_1km": ("jobs_{y}_1km", 1000),
    "destinations": ("destinations_{y}", None),
}


def suppress(count: int) -> str:
    """Format a count, hiding values below the disclosure threshold."""
    return f"<{MIN_COUNT}" if 0 < count < MIN_COUNT else f"{count:,}"


def _sql_path(path: Path) -> str:
    return path.resolve().as_posix().replace("'", "''")


def area_files(root: Path, pattern: str, state: int) -> list[Path]:
    """Return the existing per-area files of a layer, sorted by area."""
    name = pattern.format(y=state) + ".parquet"
    return sorted(
        path
        for path in (root / AREAS_DIR).glob(f"d*/{INTERIM.as_posix()}/{name}")
        if path.is_file()
    )


_DEPARTMENT_SQL = (
    "regexp_extract(filename, 'areas[/\\\\]d(\\w\\w)[/\\\\]', 1)"
)


def create_core_cells(
    connection: duckdb.DuckDBPyConnection,
    root: Path,
    state: int,
    layer_files: list[Path],
    resolution: int,
    contours: Path | None = None,
) -> None:
    """Create core cell IDs using destinations or identical centre tests (7.6)."""
    files = {
        path.parents[3].name: path
        for path in area_files(root, LAYERS["destinations"][0], state)
    }
    connection.execute(
        "CREATE OR REPLACE TEMP TABLE core "
        "(department VARCHAR, res INTEGER, cell_id BIGINT)"
    )
    for path in layer_files:
        area = path.parents[3].name
        department = area[1:]
        source = (
            f"SELECT DISTINCT {resolution} AS res, cell_id "
            f"FROM read_parquet('{_sql_path(path)}')"
        )
        if path.name == LAYERS["destinations"][0].format(y=state) + ".parquet":
            source += f" WHERE res = {resolution}"
        if area in files:
            connection.execute(
                "INSERT INTO core SELECT DISTINCT ?, res, cell_id "
                "FROM read_parquet(?) WHERE inside_core AND res = ?",
                [department, str(files[area]), resolution],
            )
            source = (
                f"SELECT s.res, s.cell_id FROM ({source}) s ANTI JOIN "
                f"read_parquet('{_sql_path(files[area])}') d "
                "ON s.res = d.res AND s.cell_id = d.cell_id"
            )
        if connection.execute(f"SELECT EXISTS ({source})").fetchone()[0]:
            if contours is None:
                config = destinations.load_config(root / "config" / "destinations.yaml")
                contour_source = _find_source(
                    load_manifest(root / "config" / "sources.yaml"),
                    config.contours_source,
                )
                contours = _source_path(root, contour_source)
            destinations._create_boundary(connection, contours, department)
            destinations._create_membership(connection, source)
            connection.execute(
                "INSERT INTO core SELECT ?, res, cell_id FROM cell_membership "
                "WHERE inside_core",
                [department],
            )


def _outside_cells(
    connection: duckdb.DuckDBPyConnection, root: Path, contours: Path | None
) -> None:
    """Find exact nearest 2026 department for uncovered cell centres (section 7.6)."""
    connection.execute(f"""
        CREATE OR REPLACE TEMP TABLE _outside_points AS
        SELECT DISTINCT s._res AS res, s.cell_id,
            ST_Point((s.cell_id % {_CELL_ID_BASE}) * s._res + s._res / 2.0,
                     (s.cell_id // {_CELL_ID_BASE}) * s._res + s._res / 2.0) AS point
        FROM _assembly_source s ANTI JOIN _assembly_core c
            ON s._res=c.res AND s.cell_id=c.cell_id
    """)
    if not connection.execute("SELECT EXISTS (FROM _outside_points)").fetchone()[0]:
        connection.execute("""
            CREATE OR REPLACE TEMP TABLE _nearest_cells
                (res INTEGER, cell_id BIGINT, department VARCHAR, distance DOUBLE)
        """)
        return
    if contours is None:
        config = destinations.load_config(root / "config" / "destinations.yaml")
        contours = _source_path(
            root, _find_source(
                load_manifest(root / "config" / "sources.yaml"), config.contours_source
            )
        )
    existing = connection.execute("""
        SELECT count(*) FROM information_schema.tables
        WHERE table_name='_assembly_departments'
    """).fetchone()[0]
    if not existing:
        source = destinations.contours_table(connection, contours)
        areas = sorted(
            path.name[1:] for path in (root / AREAS_DIR).glob("d*") if path.is_dir()
        )
        connection.execute(f"""
            CREATE TEMP TABLE _assembly_departments AS
            SELECT departement AS department, ST_Transform(
                ST_MakeValid(geom), 'EPSG:4326', 'EPSG:3035', true
            ) AS geom
            FROM {source} WHERE departement IN (SELECT unnest(?))
        """, [areas])
        present = {
            row[0] for row in connection.execute(
                "SELECT department FROM _assembly_departments "
                "WHERE geom IS NOT NULL AND NOT ST_IsEmpty(geom)"
            ).fetchall()
        }
        missing = sorted(set(areas) - present)
        if missing:
            raise ValueError(f"missing department contours: {', '.join(missing)}")
        connection.execute("""
            CREATE TEMP TABLE _assembly_boxes AS
            SELECT *, ST_Envelope(geom) AS envelope
            FROM _assembly_departments WHERE geom IS NOT NULL AND NOT ST_IsEmpty(geom)
        """)
    connection.execute("""
        CREATE OR REPLACE TEMP TABLE _nearest_cells
            (res INTEGER, cell_id BIGINT, department VARCHAR, distance DOUBLE)
    """)
    _resolve_nearest(connection, "_outside_points", "_nearest_cells", by_area=False)


def _resolve_nearest(
    connection: duckdb.DuckDBPyConnection,
    source: str,
    target: str,
    *,
    by_area: bool,
) -> None:
    """Find exact nearest contours by expanding search windows in metres."""
    area = "AND p.department=d.department" if by_area else ""
    key = "res,cell_id,department" if by_area else "res,cell_id"
    radius = float(connection.execute(f"SELECT min(res) FROM {source}").fetchone()[0])
    while True:
        connection.execute(f"""
            CREATE OR REPLACE TEMP TABLE _remaining_points AS
            SELECT * FROM {source} ANTI JOIN {target} USING ({key})
        """)
        remaining = connection.execute(
            "SELECT EXISTS (FROM _remaining_points)"
        ).fetchone()[0]
        if not remaining:
            break
        if not math.isfinite(radius):
            raise ValueError("could not find a nearest department contour")
        connection.execute(f"""
            INSERT INTO {target}
            WITH candidates AS (
                SELECT p.res,p.cell_id,d.department,
                       min(ST_Distance(p.point,d.geom)) AS distance
                FROM _remaining_points p JOIN _assembly_boxes d
                ON ST_Intersects(
                    ST_MakeEnvelope(ST_X(p.point)-?, ST_Y(p.point)-?,
                                    ST_X(p.point)+?, ST_Y(p.point)+?),
                    d.envelope
                ) {area}
                GROUP BY p.res,p.cell_id,d.department
            )
            SELECT res,cell_id,department,distance FROM candidates
            WHERE distance<=?
            QUALIFY row_number() OVER (
                PARTITION BY {key} ORDER BY distance,department
            )=1
        """, [radius] * 5)
        radius *= 2


def assemble_layer(
    connection: duckdb.DuckDBPyConnection,
    root: Path,
    state: int,
    name: str,
    output_dir: Path,
    contours: Path | None = None,
) -> int:
    """Write one national layer from the areas' files; return its row count."""
    pattern, resolution = LAYERS[name]
    files = area_files(root, pattern, state)
    if not files:
        return 0
    if resolution is None:
        connection.execute("""
            CREATE OR REPLACE TEMP TABLE _assembly_core
                (department VARCHAR, res INTEGER, cell_id BIGINT)
        """)
        for res in (200, 1000):
            create_core_cells(connection, root, state, files, res, contours)
            connection.execute("INSERT INTO _assembly_core SELECT * FROM core")
    else:
        create_core_cells(connection, root, state, files, resolution, contours)
        connection.execute(
            "CREATE OR REPLACE TEMP TABLE _assembly_core AS SELECT * FROM core"
        )
    listing = ", ".join(f"'{_sql_path(file)}'" for file in files)
    res_expr = "res" if resolution is None else str(resolution)
    connection.execute(
        "CREATE OR REPLACE TEMP VIEW _assembly_source AS "
        f"SELECT *, {_DEPARTMENT_SQL} AS department, {res_expr} AS _res "
        f"FROM read_parquet([{listing}], filename = true, union_by_name = true)"
    )
    connection.execute("""
        CREATE OR REPLACE TEMP TABLE _core_owners AS
        SELECT res,cell_id,min(department) AS department
        FROM _assembly_core GROUP BY res,cell_id
    """)
    connection.execute("LOAD spatial")
    _outside_cells(connection, root, contours)
    if name.startswith("jobs_"):
        columns = connection.execute("""
            DESCRIBE SELECT * EXCLUDE(filename,department,_res) FROM _assembly_source
        """).fetchall()
        sums = [f'sum("{column}") AS "{column}"' for column, *_ in columns
                if column != "cell_id"]
        if not sums or any(
            not column.startswith("jobs")
            for column, *_ in columns if column != "cell_id"
        ):
            raise ValueError(f"unexpected jobs schema for {name}")
        keep = f"""
            SELECT s.cell_id, coalesce(c.department,n.department) AS department,
                   {", ".join(sums)}
            FROM _assembly_source s
            LEFT JOIN _core_owners c ON s._res=c.res AND s.cell_id=c.cell_id
            LEFT JOIN _nearest_cells n ON s._res=n.res AND s.cell_id=n.cell_id
            GROUP BY s.cell_id,coalesce(c.department,n.department)
        """
    else:
        columns = {
            row[0] for row in connection.execute("DESCRIBE _assembly_source").fetchall()
        }
        keys = [
            key for key in ("_res", "cell_id", "class", "group", "scenario", "sector")
            if key in columns
        ]
        partition = ", ".join(f's."{key}"' for key in keys)
        has_outside = connection.execute(
            "SELECT EXISTS (FROM _nearest_cells WHERE distance > 0)"
        ).fetchone()[0]
        if has_outside:
            connection.execute(f"""
                CREATE OR REPLACE TEMP TABLE _available_points AS
                SELECT DISTINCT s._res AS res,s.cell_id,s.department,
                    ST_Point((s.cell_id % {_CELL_ID_BASE}) * s._res + s._res / 2.0,
                             (s.cell_id // {_CELL_ID_BASE}) * s._res + s._res / 2.0)
                        AS point
                FROM _assembly_source s JOIN _nearest_cells n
                    ON s._res=n.res AND s.cell_id=n.cell_id AND n.distance>0
            """)
            connection.execute("""
                CREATE OR REPLACE TEMP TABLE _available_distances
                    (res INTEGER,cell_id BIGINT,department VARCHAR,distance DOUBLE)
            """)
            _resolve_nearest(
                connection, "_available_points", "_available_distances", by_area=True
            )
        connection.execute("""
            CREATE OR REPLACE TEMP TABLE _outside_selected AS
            SELECT s.* EXCLUDE(filename,_res),n.department AS nearest_department
            FROM _assembly_source s JOIN _nearest_cells n
              ON s._res=n.res AND s.cell_id=n.cell_id AND n.distance>0
            JOIN _available_distances d
              ON s._res=d.res AND s.cell_id=d.cell_id AND s.department=d.department
        """ + f"""
            QUALIFY dense_rank() OVER (
                PARTITION BY {partition}
                ORDER BY d.distance,s.department
            )=1
        """ if has_outside else """
            CREATE OR REPLACE TEMP TABLE _outside_selected AS
            SELECT * EXCLUDE(filename,_res), department AS nearest_department
            FROM _assembly_source WHERE false
        """)
        keep = """
            SELECT s.* EXCLUDE(filename,_res) FROM _assembly_source s
            JOIN _core_owners c ON c.department=s.department
                 AND c.res=s._res AND c.cell_id=s.cell_id
            UNION ALL
            SELECT * EXCLUDE(nearest_department) FROM _outside_selected
        """
    connection.execute("""
        CREATE OR REPLACE TEMP TABLE _assembly_stats AS
        SELECT (SELECT count(*) FROM _nearest_cells WHERE distance > 0)
                   AS outside_cells,
               0::BIGINT AS missing_rows, 0::BIGINT AS fallback_rows
    """)
    if not name.startswith("jobs_"):
        connection.execute("""
            UPDATE _assembly_stats SET fallback_rows=(
                SELECT count(*) FROM _outside_selected
                WHERE department<>nearest_department
            )
        """)
    output_dir.mkdir(parents=True, exist_ok=True)
    target = output_dir / f"{name}.parquet"
    connection.execute(
        f"COPY ({keep}) TO '{_sql_path(target)}' (FORMAT PARQUET, COMPRESSION ZSTD)"
    )
    return connection.execute(
        f"SELECT count(*) FROM read_parquet('{_sql_path(target)}')"
    ).fetchone()[0]


def duplicate_cells(connection: duckdb.DuckDBPyConnection, path: Path) -> int:
    """Count (res, cell_id[, class, group]) keys that appear more than once."""
    columns = {
        row[0]
        for row in connection.execute(
            f"DESCRIBE SELECT * FROM read_parquet('{_sql_path(path)}')"
        ).fetchall()
    }
    keys = [c for c in ("res", "cell_id", "class", "group", "scenario", "sector")
            if c in columns]
    quoted = ", ".join(f'"{key}"' for key in keys)
    return connection.execute(
        f"SELECT count(*) FROM (SELECT {quoted} FROM "
        f"read_parquet('{_sql_path(path)}') GROUP BY {quoted} HAVING count(*) > 1)"
    ).fetchone()[0]


def origins_totals_check(
    connection: duckdb.DuckDBPyConnection, origins: Path, natural_files: list[Path]
) -> list[tuple[str, float, float, float]]:
    """Compare individuals, households and income with the Filosofi natural file.

    The areas overlap through their halos, so natural cells are deduplicated on
    all columns before summing.
    """
    listing = ", ".join(f"'{_sql_path(path)}'" for path in natural_files)
    connection.execute(
        "CREATE OR REPLACE TEMP VIEW _natural AS SELECT DISTINCT * FROM "
        f"read_parquet([{listing}], union_by_name = true)"
    )
    rows = []
    for label, column in (("individuals", "ind"), ("households", "men"),
                          ("income (ind_snv)", "ind_snv")):
        raw = connection.execute(
            f"SELECT sum({column}) FROM _natural"
        ).fetchone()[0]
        got = connection.execute(
            f"SELECT sum({column}) FROM read_parquet('{_sql_path(origins)}')"
        ).fetchone()[0]
        raw, got = float(raw or 0), float(got or 0)
        rows.append((label, raw, got, got - raw))
    return rows


def outside_natural_cells(
    connection: duckdb.DuckDBPyConnection, origins: Path
) -> tuple[int, float]:
    """Count assembled origin cells with no natural-level cell, and individuals."""
    row = connection.execute(
        "SELECT count(*), coalesce(sum(ind), 0) FROM "
        f"read_parquet('{_sql_path(origins)}') WHERE natural_cell_id IS NULL"
    ).fetchone()
    return int(row[0]), float(row[1])


def jobs_by_department(
    connection: duckdb.DuckDBPyConnection, root: Path, state: int, jobs: Path
) -> list[tuple[str, float, float]]:
    """Return (département, assembled jobs, census NA5 control) per département."""
    controls = area_files(root, "jobs_controls_{y}_commune", state)
    if not controls:
        return []
    listing = ", ".join(f"'{_sql_path(path)}'" for path in controls)
    control_rows = connection.execute(
        f"""
        SELECT department, sum(jobs) FROM (
            SELECT jobs, regexp_extract(filename, 'areas[/\\\\]d(\\w\\w)[/\\\\]', 1)
                   AS department, commune
            FROM read_parquet([{listing}], filename = true, union_by_name = true)
            WHERE classification = 'NA5'
        ) WHERE commune LIKE department || '%' GROUP BY department
        """
    ).fetchall()
    got = dict(connection.execute(
        f"SELECT department, sum(jobs) FROM read_parquet('{_sql_path(jobs)}') "
        "GROUP BY department"
    ).fetchall())
    return [(code, float(got.get(code, 0) or 0), float(value or 0))
            for code, value in sorted(control_rows)]


def write_check_report(path: Path, sections: list[str]) -> None:
    """Write the Markdown check report."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(sections) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    """Assemble the national tables of one state and write the checks."""
    parser = argparse.ArgumentParser(prog="landgrid.national_assembly")
    parser.add_argument("--state", type=int, required=True)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument(
        "--contours", type=Path,
        help="override configured 2026 commune contours for core membership",
    )
    parser.add_argument(
        "--layers", help="comma-separated layer names (default: all layers)"
    )
    parser.add_argument("--report", type=Path,
                        default=Path("docs/data/national_landgrid_check.md"))
    args = parser.parse_args(argv)
    root = args.root.resolve()
    selected = list(LAYERS) if args.layers is None else args.layers.split(",")
    if not selected or any(name not in LAYERS for name in selected):
        parser.error(f"--layers must contain names from: {', '.join(LAYERS)}")
    if len(set(selected)) != len(selected):
        parser.error("--layers must not contain duplicates")
    if args.layers is not None:
        areas = {
            path.name for path in (root / AREAS_DIR).glob("d*") if path.is_dir()
        }
        if not areas:
            raise ValueError(f"no area directories found under {root / AREAS_DIR}")
        for name in selected:
            present = {path.parents[3].name for path in area_files(
                root, LAYERS[name][0], args.state
            )}
            missing = sorted(areas - present)
            if missing:
                raise ValueError(f"{name} missing for areas: {', '.join(missing)}")
    contours = args.contours
    if contours is not None and not contours.is_absolute():
        contours = root / contours
    connection = open_connection()
    output_dir = root / "data" / "base" / "national" / str(args.state)
    connection.execute("""
        CREATE TEMP TABLE _outside_by_layer(layer VARCHAR,res INTEGER,cell_id BIGINT)
    """)
    counts = {}
    outside_counts = {}
    for name in selected:
        counts[name] = assemble_layer(
            connection, root, args.state, name, output_dir, contours
        )
        if counts[name]:
            outside_counts[name] = connection.execute(
                "SELECT outside_cells,fallback_rows FROM _assembly_stats"
            ).fetchone()
            connection.execute("""
                INSERT INTO _outside_by_layer
                SELECT ?,res,cell_id FROM _nearest_cells WHERE distance > 0
            """, [name])
    lines = [f"# National landgrid check, state {args.state}", "",
             "Cell centres outside all département contours use the nearest "
             "available area; jobs sum all core-commune allocations. "
             "Counts below 50 are suppressed.", "",
             "## Rows and duplicates", "", "| layer | rows | duplicate keys |",
             "|---|---:|---:|"]
    for name, rows in counts.items():
        target = output_dir / f"{name}.parquet"
        dup = duplicate_cells(connection, target) if rows else 0
        lines.append(f"| {name} | {suppress(rows)} | {suppress(dup)} |")
    lines += ["", "## Outside-centre cells", "",
              "Missing means no area has a row for a cell seen in another selected "
              "layer at the same resolution; sparse layers may legitimately be absent.",
              "", "| layer | outside cells | fallback rows | missing cells |",
              "|---|---:|---:|---:|"]
    for name, (outside, fallback) in outside_counts.items():
        resolution = LAYERS[name][1]
        missing = connection.execute("""
            SELECT count(*) FROM (
                SELECT DISTINCT res,cell_id FROM _outside_by_layer
                WHERE (? IS NULL OR res=?)
            ) u ANTI JOIN (
                SELECT DISTINCT res,cell_id FROM _outside_by_layer WHERE layer=?
            ) l USING(res,cell_id)
        """, [resolution, resolution, name]).fetchone()[0]
        lines.append(
            f"| {name} | {suppress(outside)} | {suppress(fallback)} | "
            f"{suppress(missing)} |"
        )
    origins = output_dir / "origins_200m.parquet"
    if counts.get("origins_200m", 0):
        natural = area_files(root, "filosofi_2021_natural", 2021)
        lines += ["", "## Origins against Filosofi 2021 (natural level)", "",
                  "Reference: the areas' Filosofi 2021 natural files, "
                  "deduplicated. For 2023 this is a baseline, not a 2023 control.", "",
                  "| quantity | raw | assembled | difference |", "|---|---:|---:|---:|"]
        for label, raw, got, diff in origins_totals_check(
                connection, origins, natural):
            lines.append(f"| {label} | {raw:,.0f} | {got:,.0f} | {diff:,.0f} |")
        cells, ind = outside_natural_cells(connection, origins)
        lines += ["", f"Cells outside every natural-level cell: {suppress(cells)}"
                  f" ({ind:,.0f} individuals)."]
    jobs = output_dir / "jobs_200m.parquet"
    if counts.get("jobs_200m", 0):
        lines += ["", "## Jobs against the census controls (NA5)", "",
                  "| département | assembled | control | difference |",
                  "|---|---:|---:|---:|"]
        department_jobs = jobs_by_department(connection, root, args.state, jobs)
        for code, got, ref in department_jobs:
            lines.append(f"| {code} | {got:,.0f} | {ref:,.0f} | {got - ref:,.0f} |")
        got = float(connection.execute(
            f"SELECT coalesce(sum(jobs), 0) FROM read_parquet('{_sql_path(jobs)}')"
        ).fetchone()[0])
        ref = sum(row[2] for row in department_jobs)
        lines.append(f"| National | {got:,.0f} | {ref:,.0f} | {got - ref:,.0f} |")
    write_check_report(root / args.report, lines)
    print(f"wrote {output_dir} and {root / args.report}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
