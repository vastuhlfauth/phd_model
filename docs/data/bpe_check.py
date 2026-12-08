"""Check BPE schemas, service codes, coordinates and Gironde pilot counts."""

from __future__ import annotations

import argparse
from collections import defaultdict
from pathlib import Path

import duckdb
import pyarrow as pa
import pyarrow.csv as pacsv

GROUPS: dict[str, dict[str, tuple[str, ...]]] = {
    "Primary school": {
        "2021": ("C101", "C102", "C104", "C105"),
        "2025": ("C107", "C108", "C109"),
    },
    "Lower secondary": {"2021": ("C201",), "2025": ("C201",)},
    "Upper secondary": {
        "2021": ("C301", "C302", "C303"),
        "2025": ("C301", "C302", "C303"),
    },
    "University": {
        "2021": ("C501", "C502", "C503", "C504", "C505", "C509"),
        "2025": ("C501", "C502", "C503", "C504", "C505", "C509"),
    },
    "Childcare": {
        "2021": ("D502",),
        "2025": ("D502", "D509"),
    },
    "Large food stores": {
        "2021": ("B101", "B102"),
        "2025": ("B104", "B105"),
    },
    "Convenience stores": {"2021": ("B201",), "2025": ("B201",)},
    "Employment and public-service desks": {
        "2021": ("A122", "A128"),
        "2025": ("A122", "A128"),
    },
    "Town hall": {"2021": ("A129",), "2025": ("A129",)},
    "Bank": {"2021": ("A203",), "2025": ("A203",)},
    "Post office": {
        "2021": ("A206", "A208"),
        "2025": ("A206", "A208"),
    },
    "Hospital": {
        "2021": ("D101", "D102", "D103", "D106"),
        "2025": ("D101", "D102", "D103", "D106"),
    },
    "General practitioner": {"2021": ("D201",), "2025": ("D265",)},
    "Ophthalmologist": {"2021": ("D208",), "2025": ("D270",)},
    "Dentist": {"2021": ("D221",), "2025": ("D277",)},
    "Sports": {
        "2021": ("F101", "F103", "F107", "F109"),
        "2025": ("F101", "F103", "F107", "F109"),
    },
    "Restaurants": {"2021": ("A504",), "2025": ("A504",)},
}

SOURCE_IDS = {
    "2021": {
        "data": "bpe-data-2021",
        "varmod": "bpe-varmod-2021",
        "contours": "contours-2021",
    },
    "2025": {
        "data": "bpe-2025",
        "varmod": "bpe-varmod-2025",
        "typequ": "bpe-typequ-2025",
        "contours": "contours-2026",
    },
}
PILOT_CONFIG = Path("config/pilot.yaml")
OUTPUT_DIR = Path("docs/data/bpe")


def _input_paths(root: Path) -> dict[str, dict[str, Path]]:
    """Resolve BPE and commune inputs from the registered source catalog."""
    import yaml

    catalog = yaml.safe_load(
        (root / "config" / "sources.yaml").read_text(encoding="utf-8")
    )
    registered = {
        item["id"]: root / item["local_path"] for item in catalog["sources"]
    }
    missing = {
        source_id
        for vintage in SOURCE_IDS.values()
        for source_id in vintage.values()
        if source_id not in registered
    }
    if missing:
        raise ValueError(f"Missing source registrations: {sorted(missing)}")
    return {
        vintage: {
            name: registered[source_id] for name, source_id in inputs.items()
        }
        for vintage, inputs in SOURCE_IDS.items()
    }


def _csv_query(path: Path) -> str:
    """Return a parameterized CSV reader for the source-defined schema."""
    return "read_csv_auto(?, all_varchar=true, encoding='utf-8')"


def _read_code_labels(
    connection: duckdb.DuckDBPyConnection, path: Path, vintage: str
) -> dict[str, str]:
    """Read section 7.3 equipment-type labels from each vintage's nomenclature."""
    if vintage == "2021":
        rows = connection.execute(
            f"""
            SELECT COD_MOD, LIB_MOD
            FROM {_csv_query(path)}
            WHERE COD_VAR = 'TYPEQU'
            """,
            [str(path)],
        ).fetchall()
    else:
        rows = connection.execute(
            f"""
            SELECT TYPEQU, LIB
            FROM {_csv_query(path)}
            """,
            [str(path)],
        ).fetchall()
    labels = {str(code): str(label) for code, label in rows}
    if len(labels) != len(rows):
        raise ValueError(f"{vintage} nomenclature contains duplicate equipment codes")
    return labels


def _load_codes(
    connection: duckdb.DuckDBPyConnection,
    labels: dict[str, dict[str, str]],
) -> list[dict[str, str]]:
    """Validate section 7.3 codes and register their vintage-specific labels."""
    rows = []
    for group, vintages in GROUPS.items():
        for vintage, codes in vintages.items():
            missing = sorted(set(codes) - labels[vintage].keys())
            if missing:
                raise ValueError(
                    f"{vintage} nomenclature is missing {group} codes: {missing}"
                )
            for code in codes:
                rows.append(
                    {
                        "group_name": group,
                        "vintage": vintage,
                        "code": code,
                        "label": labels[vintage][code],
                    }
                )
    connection.register("service_codes_input", pa.Table.from_pylist(rows))
    connection.execute(
        "CREATE TEMP TABLE service_codes AS SELECT * FROM service_codes_input"
    )
    return rows


def _load_data(
    connection: duckdb.DuckDBPyConnection, files: dict[str, dict[str, Path]]
) -> None:
    """Load section 7.3 fields; Lambert X/Y coordinates are in metres."""
    connection.execute(
        f"""
        CREATE TEMP TABLE bpe2021 AS
        SELECT AN::VARCHAR AS year, DEP, DEPCOM, TYPEQU,
               LAMBERT_X::DOUBLE AS x, LAMBERT_Y::DOUBLE AS y,
               QUALITE_XY AS quality_xy, NULL::VARCHAR AS quality_geoloc,
               NULL::VARCHAR AS precision, '2154' AS epsg
        FROM {_csv_query(files['2021']['data'])}
        """,
        [str(files["2021"]["data"])],
    )
    connection.execute(
        """
        CREATE TEMP TABLE bpe2025 AS
        SELECT AN::VARCHAR AS year, DEP, DEPCOM, TYPEQU,
               LAMBERT_X::DOUBLE AS x, LAMBERT_Y::DOUBLE AS y,
               QUALITE_XY AS quality_xy, QUALITE_GEOLOC AS quality_geoloc,
               TR_DIST_PRECISION AS precision, EPSG AS epsg
        FROM read_parquet(?)
        """,
        [str(files["2025"]["data"])],
    )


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
        reader = (
            _csv_query(data_path) if vintage == "2021" else "read_parquet(?)"
        )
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
        sample = connection.execute(
            f"SELECT * FROM {reader} LIMIT 20", [str(data_path)]
        ).to_arrow_table().to_pylist()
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


def _pilot_parameters(root: Path) -> tuple[str, float, Path]:
    """Read the configured department and halo distance in km."""
    import yaml

    config = yaml.safe_load((root / PILOT_CONFIG).read_text(encoding="utf-8"))
    department = str(config["department"])
    halo_km = float(config["halo_km"])
    temp_directory = root / config["paths"]["interim"]
    if halo_km <= 0:
        raise ValueError("config/pilot.yaml halo_km must be positive")
    return department, halo_km, temp_directory


def _build_geometry(
    connection: duckdb.DuckDBPyConnection,
    files: dict[str, dict[str, Path]],
    department: str,
    halo_km: float,
) -> tuple[float, float, float, float]:
    """Buffer the pilot by km in EPSG:3035; return bounds in EPSG:2154 metres."""
    contours_2026 = files["2025"]["contours"]
    connection.execute(
        """
        CREATE TEMP TABLE pilot_halo AS
        WITH communes AS (
            SELECT ST_Transform(ST_MakeValid(geom), 'EPSG:4326', 'EPSG:3035',
                                always_xy := true) AS geom
            FROM ST_Read(?)
            WHERE departement = ?
        )
        SELECT ST_Buffer(ST_Union_Agg(geom), ?) AS geom FROM communes
        """,
        [str(contours_2026), department, halo_km * 1000],
    )
    bounds = connection.execute(
        """
        SELECT ST_XMin(ST_Envelope(projected)),
               ST_YMin(ST_Envelope(projected)),
               ST_XMax(ST_Envelope(projected)),
               ST_YMax(ST_Envelope(projected))
        FROM (
            SELECT ST_Transform(geom, 'EPSG:3035', 'EPSG:2154',
                                always_xy := true) AS projected
            FROM pilot_halo
        )
        """
    ).fetchone()
    if bounds is None or any(value is None for value in bounds):
        raise ValueError(f"No commune contours found for department {department}")
    return tuple(float(value) for value in bounds)


def _coordinate_quality(
    connection: duckdb.DuckDBPyConnection, department: str
) -> pa.Table:
    """Count coordinate-quality modalities nationally and in Gironde (section 7.3)."""
    rows = []
    quality_fields = {
        "2021": ("quality_xy",),
        "2025": ("quality_xy", "quality_geoloc", "precision"),
    }
    for vintage, fields in quality_fields.items():
        table_name = f"bpe{vintage}"
        selected_filter = (
            f"AND TYPEQU IN (SELECT code FROM service_codes "
            f"WHERE vintage = '{vintage}')"
        )
        for scope, scope_filter in (
            ("all BPE", ""),
            ("section 7.3 services", selected_filter),
        ):
            for area, where in (
                ("national", "TRUE"),
                ("Gironde", "DEP = ?"),
            ):
                for field in fields:
                    sql = f"""
                        SELECT coalesce({field}, '<NULL>') AS modality,
                               count(*) AS equipment,
                               countif(x IS NULL OR y IS NULL)
                                   AS without_coordinates
                        FROM {table_name}
                        WHERE {where} {scope_filter}
                        GROUP BY 1
                        ORDER BY 1
                    """
                    params = [department] if area == "Gironde" else []
                    for modality, equipment, missing in connection.execute(
                        sql, params
                    ).fetchall():
                        rows.append(
                            {
                                "vintage": vintage,
                                "scope": scope,
                                "area": area,
                                "quality_field": {
                                    "quality_xy": "QUALITE_XY",
                                    "quality_geoloc": "QUALITE_GEOLOC",
                                    "precision": "TR_DIST_PRECISION",
                                }[field],
                                "modality": modality,
                                "equipment": equipment,
                                "without_coordinates": missing,
                                "without_coordinates_pct": (
                                    100 * missing / equipment if equipment else 0
                                ),
                            }
                        )
    return pa.Table.from_pylist(rows)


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
            (group, code, area): int(count)
            for group, code, _label, area, count in rows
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
            for group in GROUPS:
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


def run(
    root: Path, *, pilot_only: bool = False, commune_only: bool = False
) -> None:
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
    code_rows = _load_codes(connection, labels)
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
            _counts(connection, department, halo_bounds, code_rows),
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
