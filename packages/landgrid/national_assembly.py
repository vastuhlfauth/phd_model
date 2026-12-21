"""National assembly of the per-area landgrid tables (core cells only).

``python -m landgrid.national_assembly --state 2021`` reads
``data/areas/dXX/data/interim/landgrid`` for every area, keeps the cells whose
EPSG:3035 centre lies in the area's own département (the ``inside_core`` flag of
``destinations``, or the same contour test when destinations are unavailable)
and writes ``data/base/national/{state}/{layer}.parquet`` with a ``department``
column. It then writes the checks of ``docs/data/national_landgrid_check.md``.
"""

from __future__ import annotations

import argparse
from pathlib import Path

import duckdb
from acquire.manifest import load_manifest
from common.areas import AREAS_DIR
from common.duckdb_io import open_connection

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
    if resolution is not None:
        create_core_cells(connection, root, state, files, resolution, contours)
    listing = ", ".join(f"'{_sql_path(file)}'" for file in files)
    source = (
        f"SELECT *, {_DEPARTMENT_SQL} AS department FROM read_parquet([{listing}], "
        "filename = true, union_by_name = true)"
    )
    if resolution is None:
        keep = f"SELECT * EXCLUDE (filename) FROM ({source}) WHERE inside_core"
    else:
        keep = f"""
            SELECT s.* EXCLUDE (filename) FROM ({source}) s
            SEMI JOIN core c
              ON c.department = s.department AND c.cell_id = s.cell_id
             AND c.res = {resolution}
        """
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
    """Count core origin cells with no natural-level cell, and their individuals."""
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
    counts = {
        name: assemble_layer(connection, root, args.state, name, output_dir, contours)
        for name in selected
    }
    lines = [f"# National landgrid check, state {args.state}", "",
             "Core cells only: a cell belongs to the département that contains "
             "its EPSG:3035 centre. Counts below 50 are suppressed.", "",
             "## Rows and duplicates", "", "| layer | rows | duplicate keys |",
             "|---|---:|---:|"]
    for name, rows in counts.items():
        target = output_dir / f"{name}.parquet"
        dup = duplicate_cells(connection, target) if rows else 0
        lines.append(f"| {name} | {suppress(rows)} | {suppress(dup)} |")
    origins = output_dir / "origins_200m.parquet"
    if counts.get("origins_200m", 0) and args.state == 2021:
        natural = area_files(root, "filosofi_2021_natural", 2021)
        lines += ["", "## Origins against Filosofi 2021 (natural level)", "",
                  "Reference: the areas' Filosofi 2021 natural files, "
                  "deduplicated.", "",
                  "| quantity | raw | assembled | difference |", "|---|---:|---:|---:|"]
        for label, raw, got, diff in origins_totals_check(
                connection, origins, natural):
            lines.append(f"| {label} | {raw:,.0f} | {got:,.0f} | {diff:,.0f} |")
        cells, ind = outside_natural_cells(connection, origins)
        lines += ["", f"Core cells outside every natural-level cell: {suppress(cells)}"
                  f" ({ind:,.0f} individuals)."]
    jobs = output_dir / "jobs_200m.parquet"
    if counts.get("jobs_200m", 0):
        lines += ["", "## Jobs against the census controls (NA5)", "",
                  "| département | assembled | control | difference |",
                  "|---|---:|---:|---:|"]
        for code, got, ref in jobs_by_department(
                connection, root, args.state, jobs):
            lines.append(f"| {code} | {got:,.0f} | {ref:,.0f} | {got - ref:,.0f} |")
    write_check_report(root / args.report, lines)
    print(f"wrote {output_dir} and {root / args.report}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
