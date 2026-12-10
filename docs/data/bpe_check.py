"""Check BPE schemas, service codes, coordinates and Gironde pilot counts."""

from __future__ import annotations

import argparse
from collections import defaultdict
from pathlib import Path

import duckdb
import pyarrow as pa
import pyarrow.csv as pacsv
from landgrid.services.code_list import ServiceGroups, load_groups
from landgrid.services.shared import (
    _build_geometry,
    _coordinate_quality,
    _csv_query,
    _input_paths,
    _load_codes,
    _pilot_parameters,
    _read_code_labels,
)
from landgrid.services.shared import (
    load_data as _load_data,
)

OUTPUT_DIR = Path("docs/data/bpe")


def _write_arrow_csv(table: pa.Table, path: Path) -> None:
    """Write a small derived validation table as CSV."""
    path.parent.mkdir(parents=True, exist_ok=True)
    pacsv.write_csv(table, path)


def _write_samples(
    connection: duckdb.DuckDBPyConnection,
    files: dict[str, dict[str, Path]],
    output_dir: Path,
) -> None:
    """Write 20-row source samples for each BPE vintage."""
    samples = {
        "2021": connection.execute(
            f"SELECT * FROM {_csv_query(files['2021']['data'])} LIMIT 20",
            [str(files["2021"]["data"])],
        ).to_arrow_table(),
        "2025": connection.execute(
            "SELECT * FROM read_parquet(?) LIMIT 20",
            [str(files["2025"]["data"])],
        ).to_arrow_table(),
    }
    for vintage, table in samples.items():
        _write_arrow_csv(table, output_dir / f"sample_{vintage}.csv")


def _write_schema(
    connection: duckdb.DuckDBPyConnection,
    files: dict[str, dict[str, Path]],
    output_dir: Path,
) -> None:
    """Write source column definitions, inferred types, units and examples."""
    rows = []
    for vintage in ("2021", "2025"):
        data_path = files[vintage]["data"]
        varmod_path = files[vintage]["varmod"]
        reader = _csv_query(data_path) if vintage == "2021" else "read_parquet(?)"
        schema = connection.execute(
            f"DESCRIBE SELECT * FROM {reader}", [str(data_path)]
        ).fetchall()
        variables = connection.execute(
            f"""
            SELECT COD_VAR, first(LIB_VAR)
            FROM {_csv_query(varmod_path)}
            GROUP BY COD_VAR
            """,
            [str(varmod_path)],
        ).fetchall()
        meanings = {str(name): str(meaning) for name, meaning in variables}
        sample = (
            connection.execute(f"SELECT * FROM {reader} LIMIT 20", [str(data_path)])
            .to_arrow_table()
            .to_pylist()
        )
        for column, duckdb_type, *_ in schema:
            if column not in meanings:
                raise ValueError(f"{vintage} Varmod has no definition for {column}")
            example = next(
                (record[column] for record in sample if record[column] is not None),
                "<NULL>",
            )
            if column == "AN":
                unit = "year"
            elif column in ("LAMBERT_X", "LAMBERT_Y"):
                unit = "metres"
            elif column in ("LONGITUDE", "LATITUDE"):
                unit = "decimal degrees"
            elif column == "NB_JOURS_OUVERT":
                unit = "days per week"
            elif column in (
                "NBEQUIDENT",
                "NBSALLES",
                "NBLIEUX",
                "NB_PDC",
                "NB_PDC_PA",
                "NB_PDC_ACCELEREE",
                "NB_PDC_LENTE",
                "NB_PDC_RAPIDE",
                "NB_PDC_ULTRARAPIDE",
            ):
                unit = "count"
            elif column == "CAPACITE":
                unit = "source-specific capacity"
            else:
                unit = "none (code, category or text)"
            rows.append(
                {
                    "vintage": vintage,
                    "column": column,
                    "duckdb_type": duckdb_type,
                    "unit": unit,
                    "meaning": meanings[column],
                    "example": str(example),
                }
            )
    _write_arrow_csv(pa.Table.from_pylist(rows), output_dir / "schema_columns.csv")


def _commune_checks(
    connection: duckdb.DuckDBPyConnection,
    files: dict[str, dict[str, Path]],
    department: str,
) -> pa.Table:
    """Check section 7.3 points in metres against their stated commune."""
    rows = []
    for vintage in ("2021", "2025"):
        contour_path = files[vintage]["contours"]
        connection.execute(
            f"""
            CREATE OR REPLACE TEMP TABLE communes_{vintage} AS
            SELECT code, departement,
                   ST_Transform(ST_MakeValid(geom), 'EPSG:4326', 'EPSG:2154',
                                always_xy := true) AS geom
            FROM ST_Read(?)
            WHERE departement NOT LIKE '97%' AND departement NOT LIKE '98%'
            """,
            [str(contour_path)],
        )
        table_name = f"bpe{vintage}"
        epsg_filter = "AND b.epsg = '2154'" if vintage == "2025" else ""
        for area, department_filter in (
            ("metropolitan France", ""),
            ("Gironde", "AND b.DEP = ?"),
        ):
            params: list[str] = []
            if area == "Gironde":
                params.append(department)
            result = connection.execute(
                f"""
                SELECT count(*) AS eligible,
                       countif(c.code IS NULL) AS commune_code_unmatched,
                       countif(c.code IS NOT NULL AND
                               NOT ST_Covers(c.geom, ST_Point(b.x, b.y)))
                           AS outside_commune
                FROM {table_name} b
                LEFT JOIN communes_{vintage} c ON b.DEPCOM = c.code
                WHERE b.x IS NOT NULL AND b.y IS NOT NULL
                  AND b.DEP NOT LIKE '97%' AND b.DEP NOT LIKE '98%'
                  {epsg_filter} {department_filter}
                """,
                params,
            ).fetchone()
            eligible, unmatched, outside = map(int, result)
            checked = eligible - unmatched
            rows.append(
                {
                    "vintage": vintage,
                    "area": area,
                    "eligible_with_coordinates": eligible,
                    "commune_code_unmatched": unmatched,
                    "checked": checked,
                    "outside_commune": outside,
                    "outside_commune_pct": 100 * outside / checked if checked else 0,
                    "boundary_vintage": "2021" if vintage == "2021" else "2026",
                }
            )
    return pa.Table.from_pylist(rows)


def _counts(
    connection: duckdb.DuckDBPyConnection,
    department: str,
    halo_bounds: tuple[float, float, float, float],
    code_rows: list[dict[str, str]],
    groups: ServiceGroups,
) -> pa.Table:
    """Count section 7.3 equipment rows by code and area, including a 50 km halo."""
    count_rows = []
    for vintage in ("2021", "2025"):
        table_name = f"bpe{vintage}"
        epsg_filter = "AND b.epsg = '2154'" if vintage == "2025" else ""
        rows = connection.execute(
            f"""
            WITH matched AS (
                SELECT s.group_name, s.code, s.label, b.DEP, b.x, b.y
                FROM {table_name} b
                JOIN service_codes s
                  ON s.vintage = ? AND s.code = b.TYPEQU
                WHERE true {epsg_filter}
            ),
            area_counts AS (
                SELECT group_name, code, label, 'Gironde' AS area, count(*) AS n
                FROM matched WHERE DEP = ?
                GROUP BY ALL
                UNION ALL
                SELECT m.group_name, m.code, m.label, 'halo_50km' AS area,
                       count(*) AS n
                FROM matched m CROSS JOIN pilot_halo h
                WHERE m.x BETWEEN ? AND ? AND m.y BETWEEN ? AND ?
                  AND m.x IS NOT NULL AND m.y IS NOT NULL
                  AND ST_Covers(
                      h.geom,
                      ST_Transform(ST_Point(m.x, m.y), 'EPSG:2154',
                                   'EPSG:3035', always_xy := true)
                  )
                GROUP BY ALL
            )
            SELECT group_name, code, label, area, n
            FROM area_counts
            """,
            [vintage, department, *halo_bounds],
        ).fetchall()
        observed = {
            (group, code, area): int(count) for group, code, _label, area, count in rows
        }
        for item in (row for row in code_rows if row["vintage"] == vintage):
            for area in ("Gironde", "halo_50km"):
                count_rows.append(
                    {
                        "vintage": vintage,
                        "area": area,
                        "level": "code",
                        "group": item["group_name"],
                        "code": item["code"],
                        "label": item["label"],
                        "equipment_count": observed.get(
                            (item["group_name"], item["code"], area), 0
                        ),
                    }
                )
    total_by_group: dict[tuple[str, str, str], int] = defaultdict(int)
    for row in count_rows:
        key = (row["vintage"], row["area"], row["group"])
        total_by_group[key] += row["equipment_count"]
    group_rows_out = []
    for vintage in ("2021", "2025"):
        for area in ("Gironde", "halo_50km"):
            for group in groups.groups:
                group_rows_out.append(
                    {
                        "vintage": vintage,
                        "area": area,
                        "level": "group",
                        "group": group,
                        "code": "",
                        "label": "",
                        "equipment_count": total_by_group.get(
                            (vintage, area, group), 0
                        ),
                    }
                )
    return pa.Table.from_pylist(count_rows + group_rows_out)


def _coordinate_sharing(
    connection: duckdb.DuckDBPyConnection,
    department: str,
    halo_bounds: tuple[float, float, float, float],
) -> pa.Table:
    """Measure exact shared Lambert coordinate pairs in metres (section 7.3)."""
    rows = []
    for vintage in ("2021", "2025"):
        table_name = f"bpe{vintage}"
        epsg_filter = "AND b.epsg = '2154'" if vintage == "2025" else ""
        results = connection.execute(
            f"""
            WITH selected AS (
                SELECT s.group_name, b.DEP, b.x, b.y,
                       ST_Covers(
                           h.geom,
                           ST_Transform(ST_Point(b.x, b.y), 'EPSG:2154',
                                        'EPSG:3035', always_xy := true)
                       ) AS in_halo
                FROM {table_name} b
                JOIN service_codes s ON s.vintage = ? AND s.code = b.TYPEQU
                CROSS JOIN pilot_halo h
                WHERE b.x IS NOT NULL AND b.y IS NOT NULL
                  {epsg_filter}
                  AND b.x BETWEEN ? AND ? AND b.y BETWEEN ? AND ?
            ),
            scoped AS (
                SELECT *, 'Gironde' AS area FROM selected WHERE DEP = ?
                UNION ALL
                SELECT *, 'halo_50km' AS area FROM selected WHERE in_halo
            ),
            duplicate_points AS (
                SELECT area, group_name, x, y, count(*) AS n
                FROM scoped
                GROUP BY area, group_name, x, y
            ),
            totals AS (
                SELECT area, group_name, sum(n) AS geolocated,
                       coalesce(sum(n) FILTER (WHERE n > 1), 0) AS sharing_rows
                FROM duplicate_points
                GROUP BY area, group_name
            )
            SELECT area, group_name, geolocated, sharing_rows
            FROM totals
            """,
            [vintage, *halo_bounds, department],
        ).fetchall()
        for area, group, geolocated, sharing in results:
            rows.append(
                {
                    "vintage": vintage,
                    "area": area,
                    "group": group,
                    "geolocated_equipment": int(geolocated),
                    "sharing_coordinate_equipment": int(sharing),
                    "sharing_coordinate_pct": (
                        100 * sharing / geolocated if geolocated else 0
                    ),
                }
            )
    return pa.Table.from_pylist(rows)


def run(root: Path, *, pilot_only: bool = False, commune_only: bool = False) -> None:
    """Generate BPE data-page evidence from the registered local inputs."""
    files = _input_paths(root)
    for vintage, inputs in files.items():
        for name, relative in inputs.items():
            path = relative
            if not path.is_file():
                raise FileNotFoundError(f"Missing {vintage} {name} input: {path}")

    connection = duckdb.connect()
    connection.execute("SET enable_progress_bar = false")
    connection.execute("LOAD spatial")
    department, halo_km, temp_directory = _pilot_parameters(root)
    connection.execute(f"SET temp_directory = '{temp_directory.as_posix()}'")
    labels = {
        "2021": _read_code_labels(connection, files["2021"]["varmod"], "2021"),
        "2025": _read_code_labels(connection, files["2025"]["typequ"], "2025"),
    }
    groups = load_groups(root / "config" / "services.yaml")
    code_rows = _load_codes(connection, labels, groups)
    _load_data(connection, files)
    print("Loaded both BPE tables.", flush=True)
    output_dir = root / OUTPUT_DIR
    output_dir.mkdir(parents=True, exist_ok=True)
    if not commune_only:
        halo_bounds = _build_geometry(connection, files, department, halo_km)
        print("Built the configured pilot halo.", flush=True)
        _write_samples(connection, files, output_dir)
        print("Wrote the vintage samples.", flush=True)
        _write_schema(connection, files, output_dir)
        _write_arrow_csv(
            _coordinate_quality(connection, department),
            output_dir / "coordinate_quality.csv",
        )
        _write_arrow_csv(
            _counts(connection, department, halo_bounds, code_rows, groups),
            output_dir / "counts_by_code.csv",
        )
        print("Counted service equipment by code and area.", flush=True)
        _write_arrow_csv(
            _coordinate_sharing(connection, department, halo_bounds),
            output_dir / "coordinate_sharing.csv",
        )
    if not pilot_only:
        _write_arrow_csv(
            _commune_checks(connection, files, department),
            output_dir / "commune_coordinate_check.csv",
        )
        print("Checked coordinates against commune contours.", flush=True)
    print(f"Inputs and outputs checked for {len(code_rows)} vintage-code rows.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument(
        "--pilot-only",
        action="store_true",
        help="Write pilot counts/shares and skip the national spatial check.",
    )
    modes.add_argument(
        "--commune-only",
        action="store_true",
        help="Check all geolocated equipment against its commune polygon.",
    )
    args = parser.parse_args()
    run(
        args.root.resolve(),
        pilot_only=args.pilot_only,
        commune_only=args.commune_only,
    )


if __name__ == "__main__":
    main()
