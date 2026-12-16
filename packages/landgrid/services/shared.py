"""Shared BPE inputs, quality checks and pilot geometry."""

from pathlib import Path

import duckdb
import pyarrow as pa

from landgrid.contours import contours_table
from landgrid.services.code_list import ServiceGroups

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


def _input_paths(root: Path) -> dict[str, dict[str, Path]]:
    """Resolve BPE and commune inputs from the registered source catalog."""
    import yaml

    catalog = yaml.safe_load(
        (root / "config" / "sources.yaml").read_text(encoding="utf-8")
    )
    registered = {item["id"]: root / item["local_path"] for item in catalog["sources"]}
    missing = {
        source_id
        for vintage in SOURCE_IDS.values()
        for source_id in vintage.values()
        if source_id not in registered
    }
    if missing:
        raise ValueError(f"Missing source registrations: {sorted(missing)}")
    return {
        vintage: {name: registered[source_id] for name, source_id in inputs.items()}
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


def load_data(
    connection: duckdb.DuckDBPyConnection,
    files: dict[str, dict[str, Path]],
    vintages: tuple[str, ...] = ("2021", "2025"),
) -> None:
    """Load section 7.3 fields; Lambert X/Y coordinates are in metres."""
    if "2021" in vintages:
        connection.execute(
            f"""
        CREATE TEMP TABLE bpe2021 AS
        SELECT AN::VARCHAR AS year, DEP, DEPCOM, TYPEQU,
               LAMBERT_X::DOUBLE AS x, LAMBERT_Y::DOUBLE AS y,
               QUALITE_XY AS quality_xy, NULL::VARCHAR AS quality_geoloc,
               NULL::VARCHAR AS precision, '2154' AS epsg
        FROM {_csv_query(files["2021"]["data"])}
        """,
            [str(files["2021"]["data"])],
        )
    if "2025" in vintages:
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


def _build_pilot_halo(
    connection: duckdb.DuckDBPyConnection,
    contours_path: Path,
    department: str,
    halo_km: float,
) -> None:
    """Build the services pilot halo in EPSG:3035 metres."""
    source = contours_table(connection, contours_path)
    connection.execute(
        f"""
        CREATE TEMP TABLE pilot_halo AS
        WITH communes AS (
            SELECT ST_Transform(ST_MakeValid(geom), 'EPSG:4326', 'EPSG:3035',
                                always_xy := true) AS geom
            FROM {source}
            WHERE departement = ?
        )
        SELECT ST_Buffer(ST_Union_Agg(geom), ?) AS geom FROM communes
        """,
        [department, halo_km * 1000],
    )


def _build_geometry(
    connection: duckdb.DuckDBPyConnection,
    files: dict[str, dict[str, Path]],
    department: str,
    halo_km: float,
) -> tuple[float, float, float, float]:
    """Buffer the pilot by km in EPSG:3035; return bounds in EPSG:2154 metres."""
    contours_2026 = files["2025"]["contours"]
    _build_pilot_halo(connection, contours_2026, department, halo_km)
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
    """Count coordinate-quality modalities nationally and in the core (section 7.3)."""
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
                ("Core", "DEP = ?"),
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
                    params = [department] if area == "Core" else []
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


def _load_codes(
    connection: duckdb.DuckDBPyConnection,
    labels: dict[str, dict[str, str]],
    groups: ServiceGroups,
) -> list[dict[str, str]]:
    """Validate section 7.3 codes and register their vintage-specific labels."""
    rows = []
    groups.validate_codes(labels)
    for group, definition in groups.groups.items():
        for vintage, codes in definition.codes.items():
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
