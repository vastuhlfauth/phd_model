"""Agricultural employment allocation helpers (sections 7.1 and 7.2)."""

from __future__ import annotations

import argparse
import hashlib
import json
from itertools import combinations
from pathlib import Path

import duckdb
import numpy as np
from acquire.manifest import load_manifest
from common.config import load_pilot_config
from numpy.typing import NDArray

from landgrid.jobs.controls import (
    JobsConfig,
    _file_signatures,
    _read_epci_members,
    _source_path,
    load_jobs_config,
)
from landgrid.jobs.public_sites import _stage_contours
from landgrid.origins.fichiers_fonciers import load_origins_config
from landgrid.origins.job import logged_job, open_restricted_connection

_LAND_KINDS = ("horticulture", "orchard", "vineyard", "farmland", "meadow")


def classify_farm_pieces(
    connection: duckdb.DuckDBPyConnection,
    tag_mapping: list[tuple[str, str, str, int]],
) -> None:
    """Classify clipped OSM polygons while retaining their source tags (7.2)."""
    if not tag_mapping or len({(key, value) for key, value, _, _ in tag_mapping}) != (
        len(tag_mapping)
    ):
        raise ValueError("agricultural source tags must be nonempty and unique")
    connection.execute("""
        CREATE TEMP TABLE farm_tag_mapping(
            tag_key VARCHAR, tag_value VARCHAR, kind VARCHAR, priority INTEGER
        )
    """)
    connection.executemany(
        "INSERT INTO farm_tag_mapping VALUES (?, ?, ?, ?)", tag_mapping
    )
    connection.execute("""
        CREATE TEMP TABLE farm_polygon_pieces AS
        SELECT p.cell_id, p.commune, m.kind, m.priority,
               m.tag_key || '=' || m.tag_value AS source_tag, p.geom
        FROM farm_input_pieces p JOIN farm_tag_mapping m
          ON p.tags[m.tag_key] = m.tag_value
    """)


def merge_farm_pieces(connection: duckdb.DuckDBPyConnection) -> None:
    """Union clipped polygons per cell and commune and return areas in m² (7.2).

    ``farm_polygon_pieces`` must contain cell_id, commune, kind, priority and
    valid polygon geometry clipped to the cell and commune. Lower priorities
    take precedence; distinct types of equal priority must not overlap.
    """
    invalid = connection.sql("""
        SELECT count(*) FROM farm_polygon_pieces
        WHERE cell_id IS NULL OR commune IS NULL OR kind IS NULL
           OR priority IS NULL OR geom IS NULL OR NOT ST_IsValid(geom)
    """).fetchone()[0]
    if invalid:
        raise ValueError("invalid agricultural polygon pieces")
    connection.execute("""
        CREATE TEMP TABLE farm_type_unions AS
        SELECT cell_id, commune, kind, priority, ST_Union_Agg(geom) AS geom,
               sum(ST_Area(geom)) AS before_m2
        FROM farm_polygon_pieces GROUP BY ALL
    """)
    ambiguous = connection.sql("""
        SELECT count(*) FROM farm_type_unions a JOIN farm_type_unions b
          ON a.cell_id=b.cell_id AND a.commune=b.commune
         AND a.kind < b.kind AND a.priority=b.priority
         AND ST_Intersects(a.geom, b.geom)
        WHERE ST_Area(ST_Intersection(a.geom, b.geom)) > 0
    """).fetchone()[0]
    if ambiguous:
        raise ValueError("overlapping equal-priority agricultural types")
    inconsistent = connection.sql("""
        SELECT count(*) FROM (
            SELECT kind FROM farm_type_unions GROUP BY kind
            HAVING count(DISTINCT priority) > 1
        )
    """).fetchone()[0]
    if inconsistent:
        raise ValueError("agricultural type has inconsistent priority")
    connection.execute("""
        CREATE TEMP TABLE farm_merged_areas AS
        WITH higher AS (
            SELECT a.cell_id, a.commune, a.kind,
                   ST_Union_Agg(b.geom) AS geom
            FROM farm_type_unions a JOIN farm_type_unions b
              ON a.cell_id=b.cell_id AND a.commune=b.commune
             AND b.priority < a.priority AND ST_Intersects(a.geom, b.geom)
            GROUP BY a.cell_id, a.commune, a.kind
        )
        SELECT a.cell_id, a.commune, a.kind, a.before_m2,
               ST_Area(CASE WHEN h.geom IS NULL THEN a.geom
                            ELSE ST_Difference(a.geom, h.geom) END) AS after_m2
        FROM farm_type_unions a LEFT JOIN higher h USING (cell_id, commune, kind)
    """)


def _nonnegative_least_squares(
    areas: NDArray[np.float64], jobs: NDArray[np.float64]
) -> NDArray[np.float64]:
    """Fit nonnegative jobs per hectare by enumerating active type subsets."""
    types = areas.shape[1]
    best = np.zeros(types, dtype=np.float64)
    best_error = float(np.dot(jobs, jobs))
    for size in range(1, types + 1):
        for indices in combinations(range(types), size):
            columns = list(indices)
            coefficients = np.linalg.lstsq(areas[:, columns], jobs, rcond=None)[0]
            if np.any(coefficients < 0):
                continue
            residual = areas[:, columns] @ coefficients - jobs
            error = float(np.dot(residual, residual))
            if error < best_error:
                best_error = error
                best = np.zeros(types, dtype=np.float64)
                best[columns] = coefficients
    return best


def fit_farm_weights(
    areas: NDArray[np.float64],
    jobs: NDArray[np.float64],
    epcis: NDArray[np.str_],
) -> tuple[dict[str, NDArray[np.float64]], NDArray[np.float64]]:
    """Fit jobs/hectare on all communes and leaving each EPCI out (section 7.2)."""
    if (
        areas.ndim != 2
        or jobs.ndim != 1
        or epcis.ndim != 1
        or areas.shape[0] != jobs.size
        or jobs.size != epcis.size
        or areas.shape[1] == 0
        or not np.isfinite(areas).all()
        or not np.isfinite(jobs).all()
        or np.any(areas < 0)
        or np.any(jobs < 0)
        or np.any(epcis == "")
    ):
        raise ValueError("invalid commune agricultural areas, jobs, or EPCI codes")
    groups = np.unique(epcis)
    if len(groups) < 2:
        raise ValueError("leave-one-EPCI-out fitting requires at least two EPCIs")
    fits = {
        str(epci): _nonnegative_least_squares(areas[epcis != epci], jobs[epcis != epci])
        for epci in groups
    }
    return fits, _nonnegative_least_squares(areas, jobs)


def _stage_farm_features(
    connection: duckdb.DuckDBPyConnection,
    osm_path: Path,
    resolution_m: int,
    config: JobsConfig,
) -> None:
    """Clip agricultural OSM polygons to 2026 commune-cell pieces in m² (7.2)."""
    connection.read_parquet(str(osm_path)).create_view("farm_osm_source")
    columns = {
        row[0]
        for row in connection.execute(
            "DESCRIBE SELECT * FROM farm_osm_source"
        ).fetchall()
    }
    required = {
        "osm_kind", "osm_id", "tags", "is_agricultural_land",
        "is_farm_building", "geometry_type", "geometry_wkb",
    }
    missing = required - columns
    if missing:
        raise ValueError(f"OSM jobs extract lacks columns: {sorted(missing)}")

    mapped_tags = [
        (tag.tag_key, tag.tag_value, tag.kind, tag.priority)
        for tag in config.agriculture.land_tags
    ]
    feature_tags = {
        (key, value)
        for key, value, _, _ in mapped_tags
    }
    feature_tags.add(("landuse", config.agriculture.farmyard_tag))
    feature_tags.update(
        ("building", value) for value in config.agriculture.farm_building_values
    )
    connection.execute("""
        CREATE TEMP TABLE farm_feature_tags(tag_key VARCHAR, tag_value VARCHAR)
    """)
    connection.executemany(
        "INSERT INTO farm_feature_tags VALUES (?, ?)", sorted(feature_tags)
    )
    connection.execute("""
        CREATE TEMP TABLE farm_osm_features AS
        SELECT osm_kind, osm_id, tags,
               ST_MakeValid(ST_GeomFromWKB(geometry_wkb)) AS geom
        FROM farm_osm_source
        WHERE (is_agricultural_land OR is_farm_building)
          AND geometry_wkb IS NOT NULL
          AND geometry_type IN ('POLYGON', 'MULTIPOLYGON')
          AND EXISTS (
              SELECT 1 FROM farm_feature_tags t
              WHERE tags[t.tag_key] = t.tag_value
          )
    """)
    connection.execute("""
        CREATE TEMP TABLE farm_commune_clips AS
        SELECT f.osm_kind, f.osm_id, f.tags, c.commune,
               ST_Intersection(f.geom, c.geom) AS geom
        FROM farm_osm_features f
        JOIN site_contours c ON ST_Intersects(f.geom, c.geom)
    """)
    connection.execute("""
        CREATE TEMP TABLE farm_cell_pieces AS
        WITH indexed AS (
            SELECT c.*, east.ix AS easting_index, north.iy AS northing_index
            FROM farm_commune_clips c
            CROSS JOIN UNNEST(generate_series(
                floor(ST_XMin(c.geom) / ?)::BIGINT,
                floor(ST_XMax(c.geom) / ?)::BIGINT
            )) AS east(ix)
            CROSS JOIN UNNEST(generate_series(
                floor(ST_YMin(c.geom) / ?)::BIGINT,
                floor(ST_YMax(c.geom) / ?)::BIGINT
            )) AS north(iy)
        ), clipped AS (
            SELECT (northing_index * 100000 + easting_index)::BIGINT AS cell_id,
                   commune, tags,
                   ST_Intersection(
                       geom,
                       ST_MakeEnvelope(
                           easting_index * ?, northing_index * ?,
                           (easting_index + 1) * ?, (northing_index + 1) * ?
                       )
                   ) AS geom
            FROM indexed
        )
        SELECT cell_id, commune, tags, geom
        FROM clipped
        WHERE NOT ST_IsEmpty(geom) AND ST_Area(geom) > 0
    """, [resolution_m] * 8)
    connection.execute("""
        CREATE TEMP TABLE farm_input_pieces AS
        SELECT cell_id, commune, tags, geom FROM farm_cell_pieces
    """)
    classify_farm_pieces(connection, mapped_tags)
    merge_farm_pieces(connection)
    farmyard = config.agriculture.farmyard_tag.replace("'", "''")
    buildings = ", ".join(
        "'" + value.replace("'", "''") + "'"
        for value in config.agriculture.farm_building_values
    )
    connection.execute(f"""
        CREATE TEMP TABLE farm_other_areas AS
        SELECT cell_id, commune, 'farmyard' AS measure,
               ST_Area(ST_Union_Agg(geom))::DOUBLE AS area_m2
        FROM farm_cell_pieces
        WHERE tags['landuse'] = '{farmyard}'
        GROUP BY cell_id, commune
        UNION ALL
        SELECT cell_id, commune, 'farm_building' AS measure,
               ST_Area(ST_Union_Agg(geom))::DOUBLE AS area_m2
        FROM farm_cell_pieces
        WHERE tags['building'] IN ({buildings})
        GROUP BY cell_id, commune
    """)
    connection.execute("""
        CREATE TEMP TABLE farm_land_cells AS
        WITH land AS (
            SELECT cell_id, commune,
                   sum(after_m2) FILTER (WHERE kind = 'horticulture')::DOUBLE
                       AS horticulture_m2,
                   sum(after_m2) FILTER (WHERE kind = 'orchard')::DOUBLE
                       AS orchard_m2,
                   sum(after_m2) FILTER (WHERE kind = 'vineyard')::DOUBLE
                       AS vineyard_m2,
                   sum(after_m2) FILTER (WHERE kind = 'farmland')::DOUBLE
                       AS farmland_m2,
                   sum(after_m2) FILTER (WHERE kind = 'meadow')::DOUBLE
                       AS meadow_m2
            FROM farm_merged_areas GROUP BY cell_id, commune
        ), other AS (
            SELECT cell_id, commune,
                   sum(area_m2) FILTER (WHERE measure = 'farmyard')::DOUBLE
                       AS farmyard_m2,
                   sum(area_m2) FILTER (WHERE measure = 'farm_building')::DOUBLE
                       AS farm_building_m2
            FROM farm_other_areas GROUP BY cell_id, commune
        )
        SELECT coalesce(l.cell_id, o.cell_id)::BIGINT AS cell_id,
               coalesce(l.commune, o.commune) AS commune,
               coalesce(l.horticulture_m2, 0)::DOUBLE AS horticulture_m2,
               coalesce(l.orchard_m2, 0)::DOUBLE AS orchard_m2,
               coalesce(l.vineyard_m2, 0)::DOUBLE AS vineyard_m2,
               coalesce(l.farmland_m2, 0)::DOUBLE AS farmland_m2,
               coalesce(l.meadow_m2, 0)::DOUBLE AS meadow_m2,
               coalesce(o.farmyard_m2, 0)::DOUBLE AS farmyard_m2,
               coalesce(o.farm_building_m2, 0)::DOUBLE AS farm_building_m2
        FROM land l FULL OUTER JOIN other o USING (cell_id, commune)
    """)


def _farm_report(
    connection: duckdb.DuckDBPyConnection,
    year: int,
    departments: list[str],
    config: JobsConfig,
) -> str:
    """Render aggregate agricultural areas only; no feature-level data (7.2)."""
    areas = {
        (str(department), str(kind)): (float(before), float(after))
        for department, kind, before, after in connection.execute("""
            SELECT c.department, a.kind, sum(a.before_m2), sum(a.after_m2)
            FROM farm_merged_areas a JOIN site_contours c USING (commune)
            GROUP BY c.department, a.kind
        """).fetchall()
    }
    horticulture_sources = {
        (str(department), str(source_tag)): float(area)
        for department, source_tag, area in connection.execute("""
            SELECT c.department, p.source_tag, sum(ST_Area(p.geom))
            FROM farm_polygon_pieces p JOIN site_contours c USING (commune)
            WHERE p.kind = 'horticulture'
            GROUP BY c.department, p.source_tag
        """).fetchall()
    }
    other_areas = {
        (str(department), str(measure)): float(area)
        for department, measure, area in connection.execute("""
            SELECT c.department, a.measure, sum(a.area_m2)
            FROM farm_other_areas a JOIN site_contours c USING (commune)
            GROUP BY c.department, a.measure
        """).fetchall()
    }
    tags = sorted(
        f"{tag.tag_key}={tag.tag_value}"
        for tag in config.agriculture.land_tags
        if tag.kind == "horticulture"
    )
    lines = [
        f"# Farm land areas — {year}",
        "",
        "Areas are clipped to 2026 commune contours and reported in m². "
        "Feature counts and feature-level records are not included.",
        "",
        "## Land by type",
        "",
        "| Department | Type | Before merging (m²) | After merging (m²) |",
        "|---|---|---:|---:|",
    ]
    for department in departments:
        for kind in _LAND_KINDS:
            before, after = areas.get((department, kind), (0.0, 0.0))
            lines.append(
                f"| {department} | {kind} | {before:,.2f} | {after:,.2f} |"
            )
    lines.extend([
        "",
        "## Horticulture source tags before merging",
        "",
        "| Department | Source tag | Area (m²) |",
        "|---|---|---:|",
    ])
    for department in departments:
        for tag in tags:
            lines.append(
                f"| {department} | `{tag}` | "
                f"{horticulture_sources.get((department, tag), 0.0):,.2f} |"
            )
    lines.extend([
        "",
        "## Farmyards and farm buildings",
        "",
        "| Department | Measure | Area (m²) |",
        "|---|---|---:|",
    ])
    for department in departments:
        for measure in ("farmyard", "farm_building"):
            lines.append(
                f"| {department} | {measure} | "
                f"{other_areas.get((department, measure), 0.0):,.2f} |"
            )
    lines.append("")
    return "\n".join(lines)


def _write_json(path: Path, payload: dict[str, object]) -> None:
    temporary = path.with_suffix(".tmp.json")
    try:
        temporary.write_text(
            json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def _signature(paths: list[Path], root: Path, values: dict[str, object]) -> str:
    payload = {
        "version": 1,
        "inputs": _file_signatures(paths, root),
        "settings": values,
    }
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def build_farm_land(year: int, root: Path = Path(".")) -> Path:
    """Build the restricted 200 m agricultural land table (sections 7.1, 7.2)."""
    root = root.resolve()
    config = load_jobs_config(root / "config" / "jobs.yaml")
    if year not in config.premises.vintages:
        raise ValueError(f"unsupported year {year}")
    origins = load_origins_config(root / "config" / "origins.yaml")
    pilot = load_pilot_config(root / "config" / "pilot.yaml")
    sources = load_manifest(root / "config" / "sources.yaml")
    vintage = config.premises.vintages[year]
    epci = root / _source_path(sources, config.geography.epci_source)
    contours = root / _source_path(sources, config.market.contours_source)
    members = _read_epci_members(epci, pilot.department, config.geography)
    directory = root / config.report.output_directory
    directory.mkdir(parents=True, exist_ok=True)
    osm_path = directory / config.premises.osm_pattern.format(vintage=vintage)
    output = directory / config.agriculture.output_pattern.format(year=year)
    report = directory / config.agriculture.report_pattern.format(year=year)
    checkpoint = directory / config.agriculture.checkpoint_pattern.format(year=year)
    inputs = [
        root / "config" / name
        for name in ("jobs.yaml", "origins.yaml", "pilot.yaml", "sources.yaml")
    ] + [epci, contours, osm_path]
    for path in inputs:
        if not path.is_file():
            raise FileNotFoundError(path)
    signature = _signature(
        inputs,
        root,
        {
            "year": year,
            "vintage": vintage,
            "resolution_m": origins.downscale.cell_resolution_m,
            "pilot_department": pilot.department,
            "land_tags": [
                tag.model_dump(mode="json") for tag in config.agriculture.land_tags
            ],
            "farmyard_tag": config.agriculture.farmyard_tag,
            "farm_building_values": config.agriculture.farm_building_values,
        },
    )
    with logged_job(
        root / config.report.logs_directory,
        f"jobs_farm_land_{year}",
        [str(path.relative_to(root)) for path in inputs],
        config.report.small_count_threshold,
    ) as job:
        if all(path.is_file() for path in (output, report, checkpoint)):
            previous = json.loads(checkpoint.read_text(encoding="utf-8"))
            if previous.get("signature") == signature and previous.get(
                "outputs"
            ) == _file_signatures([output, report], root):
                job.counts.update(previous.get("counts", {}))
                job.outputs = [
                    str(path.relative_to(root)) for path in (output, report)
                ]
                return output
        connection, spill = open_restricted_connection(directory)
        try:
            connection.execute("LOAD spatial")
            connection.execute(
                "CREATE TEMP TABLE members(commune VARCHAR, epci VARCHAR)"
            )
            connection.executemany(
                "INSERT INTO members VALUES (?, ?)", list(members.items())
            )
            _stage_contours(connection, contours)
            _stage_farm_features(
                connection, osm_path, origins.downscale.cell_resolution_m, config
            )
            departments = sorted({commune[:2] for commune in members})
            report_text = _farm_report(connection, year, departments, config)
            cell_rows = int(connection.sql(
                "SELECT count(*) FROM farm_land_cells"
            ).fetchone()[0])
            job.counts.update({
                "cell_commune_rows": cell_rows,
                "communes": len(members),
            })
            temporary = output.with_suffix(".tmp.parquet")
            try:
                connection.sql("""
                    SELECT * FROM farm_land_cells
                    ORDER BY cell_id, commune
                """).write_parquet(str(temporary), compression="zstd")
                temporary.replace(output)
            finally:
                temporary.unlink(missing_ok=True)
            report_temp = report.with_suffix(".tmp.md")
            try:
                report_temp.write_text(report_text, encoding="utf-8")
                report_temp.replace(report)
            finally:
                report_temp.unlink(missing_ok=True)
            _write_json(checkpoint, {
                "signature": signature,
                "outputs": _file_signatures([output, report], root),
                "counts": job.counts,
            })
            job.outputs = [
                str(path.relative_to(root)) for path in (output, report, checkpoint)
            ]
        finally:
            connection.close()
            spill.cleanup()
    return output


def main(argv: list[str] | None = None) -> int:
    """Build annual agricultural land areas for the selected pilot EPCIs."""
    parser = argparse.ArgumentParser(description="Build agricultural jobs land areas")
    parser.add_argument("--year", type=int, required=True)
    parser.add_argument("--root", type=Path, default=Path("."))
    args = parser.parse_args(argv)
    print(f"Output: {build_farm_land(args.year, args.root)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
