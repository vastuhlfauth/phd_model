"""OSM public establishment classification for jobs (section 7.2)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import duckdb
from acquire.manifest import load_manifest
from common.config import load_pilot_config
from common.fileio import replace_with_retry

from landgrid.jobs.controls import (
    JobsConfig,
    PublicSitesConfig,
    _data_outputs_match,
    _file_signatures,
    _read_epci_members,
    _read_passage,
    _source_path,
    _stage_config_signature,
    load_jobs_config,
)
from landgrid.jobs.ff_premises import stage_premises
from landgrid.origins.fichiers_fonciers import load_origins_config
from landgrid.origins.job import logged_job, open_restricted_connection


def classify_public_features(
    connection: duckdb.DuckDBPyConnection, config: PublicSitesConfig
) -> None:
    """Classify OSM tags by activity, prioritising use tags (section 7.2)."""
    connection.execute("""
        CREATE TEMP TABLE public_tag_mapping(
            tag_key VARCHAR, tag_value VARCHAR, job_group VARCHAR
        )
    """)
    rows = [
        (key, value, group)
        for key in ("amenity", "office", "building")
        for group, values in getattr(config, key).items()
        for value in values
    ]
    connection.executemany("INSERT INTO public_tag_mapping VALUES (?, ?, ?)", rows)
    connection.execute("CREATE TEMP TABLE excluded_amenities(value VARCHAR)")
    if config.excluded_amenities:
        connection.executemany(
            "INSERT INTO excluded_amenities VALUES (?)",
            [(value,) for value in config.excluded_amenities],
        )
    kindergarten = config.kindergarten
    connection.execute("""
        CREATE TEMP TABLE public_tagged AS
        WITH classified AS (
            SELECT f.*,
                   CASE WHEN f.tags['amenity'] = ?
                        THEN CASE WHEN f.tags[?] = ? THEN ? ELSE ? END
                        ELSE a.job_group END AS amenity_group,
                   o.job_group AS office_group, b.job_group AS building_group
            FROM osm_features f
            LEFT JOIN excluded_amenities e ON e.value = f.tags['amenity']
            LEFT JOIN public_tag_mapping a ON a.tag_key = 'amenity'
                AND a.tag_value = f.tags['amenity']
            LEFT JOIN public_tag_mapping o ON o.tag_key = 'office'
                AND o.tag_value = f.tags['office']
                AND e.value IS NULL
            LEFT JOIN public_tag_mapping b ON b.tag_key = 'building'
                AND b.tag_value = f.tags['building']
                AND e.value IS NULL
        )
        SELECT *, coalesce(amenity_group, office_group, building_group) AS job_group
        FROM classified
        WHERE coalesce(amenity_group, office_group, building_group) IS NOT NULL
    """, [
        kindergarten.amenity_value, kindergarten.tag, kindergarten.value,
        kindergarten.matching_group, kindergarten.other_group,
    ])


def match_public_buildings(
    connection: duckdb.DuckDBPyConnection, config: PublicSitesConfig
) -> None:
    """Share building footprints and floor area in m² among OSM use sites."""
    connection.execute("""
        CREATE TEMP TABLE public_use_sites AS
        SELECT osm_kind AS site_kind, osm_id AS site_id,
               CASE WHEN ST_GeometryType(geom) = 'POINT' THEN geom
                    ELSE ST_CollectionExtract(ST_MakeValid(geom), 3) END AS geom,
               coalesce(amenity_group, office_group) AS job_group
        FROM public_tagged
        WHERE coalesce(amenity_group, office_group) IS NOT NULL
          AND geom IS NOT NULL
          AND (ST_GeometryType(geom) = 'POINT'
               OR NOT ST_IsEmpty(ST_CollectionExtract(ST_MakeValid(geom), 3)))
    """)
    connection.execute("""
        CREATE TEMP TABLE public_candidate_buildings AS
        SELECT *, ST_Area(geom) AS area_m2 FROM (
            SELECT osm_kind AS building_kind, osm_id AS building_id,
                   ST_CollectionExtract(ST_MakeValid(geom), 3) AS geom,
                   tags['building:levels'] AS levels
            FROM osm_features
            WHERE tags['building'] IS NOT NULL AND tags['building'] <> 'no'
              AND geom IS NOT NULL
        ) WHERE NOT ST_IsEmpty(geom) AND ST_Area(geom) > 0
    """)
    connection.execute("""
        CREATE TEMP TABLE public_use_matches AS
        SELECT s.site_kind, s.site_id, s.job_group,
               b.building_kind, b.building_id
        FROM public_use_sites s JOIN public_candidate_buildings b
          ON ST_Intersects(ST_Envelope(s.geom), ST_Envelope(b.geom))
        WHERE CASE WHEN ST_GeometryType(s.geom) = 'POINT'
                   THEN ST_Covers(b.geom, s.geom)
                   WHEN ST_GeometryType(s.geom) IN ('POLYGON', 'MULTIPOLYGON')
                   THEN ST_Covers(s.geom, b.geom)
                   ELSE false END
    """)
    connection.execute("""
        CREATE TEMP TABLE public_sites AS
        SELECT * FROM public_use_sites
        UNION ALL
        SELECT t.osm_kind, t.osm_id, b.geom, t.building_group
        FROM public_tagged t
        JOIN public_candidate_buildings b
          ON b.building_kind = t.osm_kind AND b.building_id = t.osm_id
        WHERE t.building_group IS NOT NULL
          AND NOT EXISTS (
              SELECT 1 FROM public_use_matches m
              WHERE m.building_kind = t.osm_kind AND m.building_id = t.osm_id
          )
    """)
    connection.execute("""
        CREATE TEMP TABLE public_matches AS
        SELECT * FROM public_use_matches
        UNION ALL
        SELECT s.site_kind, s.site_id, s.job_group, s.site_kind, s.site_id
        FROM public_sites s
        JOIN public_candidate_buildings b
          ON s.site_kind = b.building_kind AND s.site_id = b.building_id
        WHERE NOT EXISTS (
            SELECT 1 FROM public_use_sites u
            WHERE u.site_kind = s.site_kind AND u.site_id = s.site_id
        )
    """)
    connection.execute(r"""
        CREATE TEMP TABLE public_parsed_buildings AS
        WITH matched AS (
            SELECT b.*, trim(b.levels) AS raw
            FROM public_candidate_buildings b
            WHERE EXISTS (
                SELECT 1 FROM public_matches m
                WHERE m.building_kind = b.building_kind
                  AND m.building_id = b.building_id
            )
        ), tokens AS (
            SELECT *,
                try_cast(raw AS DOUBLE) AS direct,
                CASE WHEN regexp_full_match(
                    raw,
                    '([0-9]+(\.[0-9]*)?|\.[0-9]+)'
                    '(\s*[,;]\s*([0-9]+(\.[0-9]*)?|\.[0-9]+))+'
                    '|' || '([0-9]+(\.[0-9]*)?|\.[0-9]+)\s*-\s*'
                    '([0-9]+(\.[0-9]*)?|\.[0-9]+)'
                ) THEN list_transform(
                    regexp_extract_all(raw, '([0-9]+(\.[0-9]*)?|\.[0-9]+)'),
                    x -> try_cast(x AS DOUBLE)
                ) END AS numbers,
                CASE WHEN upper(raw) = 'R' THEN 1.0
                     WHEN regexp_full_match(
                         upper(raw), 'R\s*\+\s*([0-9]+(\.[0-9]*)?|\.[0-9]+)'
                     ) THEN 1.0 + try_cast(
                         regexp_extract(raw, '([0-9]+(\.[0-9]*)?|\.[0-9]+)')
                         AS DOUBLE
                     ) END AS r_levels
            FROM matched
        ), classified AS (
            SELECT *,
                CASE WHEN isfinite(direct) AND direct BETWEEN ? AND ?
                         THEN 'direct'
                     WHEN list_min(numbers) >= ? AND list_max(numbers) <= ?
                         THEN 'list_range'
                     WHEN isfinite(r_levels) AND r_levels BETWEEN ? AND ?
                         THEN 'r_plus'
                     ELSE 'untagged' END AS levels_case
            FROM tokens
        )
        SELECT *, CASE levels_case WHEN 'direct' THEN direct
                   WHEN 'list_range' THEN list_avg(numbers)
                   WHEN 'r_plus' THEN r_levels ELSE 1.0 END AS level_multiplier
        FROM classified
    """, [config.levels_min, config.levels_max] * 3)
    connection.execute("""
        CREATE TEMP TABLE public_building_shares AS
        SELECT m.*, b.geom, b.levels, b.levels_case,
               b.area_m2 / count(*) OVER building AS area_m2,
               b.area_m2 * b.level_multiplier / count(*) OVER building AS floor_area_m2
        FROM public_matches m JOIN public_parsed_buildings b
          USING (building_kind, building_id)
        WINDOW building AS (PARTITION BY building_kind, building_id)
    """)
    connection.execute("""
        CREATE TEMP TABLE public_unmatched_sites AS
        SELECT s.* FROM public_sites s
        WHERE NOT EXISTS (
            SELECT 1 FROM public_matches m
            WHERE m.site_kind = s.site_kind AND m.site_id = s.site_id
        )
    """)


def exclude_covered_premises(connection: duckdb.DuckDBPyConnection) -> None:
    """Retain FF points outside every matched OSM public building footprint."""
    connection.execute("""
        CREATE TEMP TABLE public_valid_premises AS
        SELECT p.*, ST_Point(p.x, p.y) AS point FROM premises_scoped p
        WHERE p.x IS NOT NULL AND p.y IS NOT NULL
          AND isfinite(p.x) AND isfinite(p.y) AND p.x >= 0 AND p.y >= 0
    """)
    connection.execute("""
        CREATE TEMP TABLE public_covered_premises AS
        SELECT DISTINCT p.premise_id
        FROM public_valid_premises p
        JOIN (SELECT DISTINCT geom FROM public_building_shares) b
          ON ST_Covers(b.geom, p.point)
    """)
    connection.execute("""
        CREATE TEMP TABLE public_uncovered_premises AS
        SELECT p.* EXCLUDE (point)
        FROM public_valid_premises p ANTI JOIN public_covered_premises c
            USING (premise_id)
    """)


def stage_public_cells(
    connection: duckdb.DuckDBPyConnection, config: PublicSitesConfig, resolution: int
) -> None:
    """Build public OSM and FF cell-commune weights in m² (section 7.2)."""
    classify_public_features(connection, config)
    match_public_buildings(connection, config)
    exclude_covered_premises(connection)
    connection.execute("""
        CREATE TEMP TABLE public_site_locations AS
        WITH points AS (
            SELECT s.*, ST_PointOnSurface(s.geom) AS point,
                   CASE WHEN t.amenity_group IS NOT NULL
                        THEN 'amenity=' || t.tags['amenity']
                        WHEN t.office_group IS NOT NULL
                        THEN 'office=' || t.tags['office']
                        ELSE 'building=' || t.tags['building'] END AS site_type
            FROM public_sites s JOIN public_tagged t
              ON s.site_kind = t.osm_kind AND s.site_id = t.osm_id
            WHERE s.geom IS NOT NULL AND NOT ST_IsEmpty(s.geom)
        )
        SELECT p.*, c.commune, c.epci, left(c.commune, 2) AS department
        FROM points p JOIN site_contours c ON ST_Covers(c.geom, p.point)
    """)
    ambiguous = connection.sql("""
        SELECT count(*) FROM (
            SELECT site_kind, site_id FROM public_site_locations
            GROUP BY ALL HAVING count(*) > 1
        )
    """).fetchone()[0]
    if ambiguous:
        raise ValueError("public site point lies in multiple commune contours")
    connection.execute("""
        CREATE TEMP TABLE public_site_values AS
        WITH matched AS (
            SELECT site_kind, site_id, sum(area_m2) AS area_m2,
                   sum(floor_area_m2) AS floor_area_m2,
                   bool_or(levels_case <> 'untagged') AS has_levels
            FROM public_building_shares GROUP BY site_kind, site_id
        ), sites AS (
            SELECT l.*, m.area_m2, m.floor_area_m2, coalesce(m.has_levels, false)
                AS has_levels
            FROM public_site_locations l LEFT JOIN matched m USING (site_kind, site_id)
        ), type_medians AS (
            SELECT department, job_group, site_type, median(area_m2) AS area
            FROM sites WHERE area_m2 > 0 GROUP BY ALL
        ), group_medians AS (
            SELECT department, job_group, median(area_m2) AS area
            FROM sites WHERE area_m2 > 0 GROUP BY ALL
        ), all_medians AS (
            SELECT department, median(area_m2) AS area
            FROM sites WHERE area_m2 > 0 GROUP BY department
        )
        SELECT s.*,
               coalesce(s.floor_area_m2, t.area, g.area, a.area) AS surface,
               CASE WHEN s.area_m2 IS NOT NULL THEN 'none'
                    WHEN t.area IS NOT NULL THEN 'type'
                    WHEN g.area IS NOT NULL THEN 'group'
                    WHEN a.area IS NOT NULL THEN 'all'
                    ELSE 'unavailable' END AS default_level
        FROM sites s
        LEFT JOIN type_medians t USING (department, job_group, site_type)
        LEFT JOIN group_medians g USING (department, job_group)
        LEFT JOIN all_medians a USING (department)
    """)
    unavailable = connection.sql("""
        SELECT count(*) FROM public_site_values
        WHERE epci IS NOT NULL AND default_level = 'unavailable'
    """).fetchone()[0]
    if unavailable:
        raise ValueError("no departmental public footprint median is available")
    connection.execute("""
        CREATE TEMP TABLE public_cells AS
        WITH osm AS (
            SELECT (floor(ST_Y(point) / ?)::BIGINT * 100000
                     + floor(ST_X(point) / ?)::BIGINT) AS cell_id,
                   commune, job_group, sum(surface)::DOUBLE AS osm_surface,
                   count(*)::BIGINT AS sites
            FROM public_site_values WHERE epci IS NOT NULL
            GROUP BY ALL
        ), ff AS (
            SELECT (floor(y / ?)::BIGINT * 100000 + floor(x / ?)::BIGINT) AS cell_id,
                   commune, job_group, sum(footprint_weight)::DOUBLE AS ff_surface,
                   count(*)::BIGINT AS premises
            FROM public_uncovered_premises
            WHERE job_group IN (SELECT DISTINCT job_group FROM public_tag_mapping)
            GROUP BY ALL
        )
        SELECT coalesce(o.cell_id, f.cell_id) AS cell_id,
               coalesce(o.commune, f.commune) AS commune,
               coalesce(o.job_group, f.job_group) AS job_group,
               coalesce(o.osm_surface, 0)::DOUBLE AS osm_surface,
               coalesce(f.ff_surface, 0)::DOUBLE AS ff_surface,
               coalesce(o.sites, 0)::BIGINT AS sites,
               coalesce(f.premises, 0)::BIGINT AS premises
        FROM osm o FULL OUTER JOIN ff f USING (cell_id, commune, job_group)
    """, [resolution] * 4)


def _public_report(
    connection: duckdb.DuckDBPyConnection,
    config: JobsConfig,
    members: dict[str, str],
) -> str:
    """Render aggregate public-site diagnostics with small-count suppression."""
    threshold = config.report.small_count_threshold

    def count(value: int) -> str:
        return f"<{threshold}" if value < threshold else str(value)

    groups = sorted({
        group for mapping in (
            config.public_sites.amenity, config.public_sites.office,
            config.public_sites.building,
        ) for group in mapping
    } | {
        config.public_sites.kindergarten.matching_group,
        config.public_sites.kindergarten.other_group,
    })
    lines = [
        "# Public jobs site keys",
        "",
        "Surfaces are m². Levels share is the fraction of sites with at least",
        "one matched building with usable levels; shares with a small numerator",
        "or complement and surfaces for small site counts are suppressed.",
        "A default is an unmultiplied footprint median, by type, group or all",
        "public sites in the department.",
        "",
        "| Group | Sites | Surface m² | Levels share | Type default | "
        "Group default | All default | Split buildings | Tag disagreement | "
        "Covered FF premises | Invalid FF locations |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for group in groups:
        row = connection.execute("""
            SELECT count(*), coalesce(sum(surface), 0),
                   count(*) FILTER (WHERE has_levels),
                   count(*) FILTER (WHERE default_level = 'type'),
                   count(*) FILTER (WHERE default_level = 'group'),
                   count(*) FILTER (WHERE default_level = 'all')
            FROM public_site_values WHERE epci IS NOT NULL AND job_group = ?
        """, [group]).fetchone()
        sites, surface, levels, type_default, group_default, all_default = row
        split, disagreement = connection.execute("""
            WITH totals AS (
                SELECT building_kind, building_id, count(*) AS site_count
                FROM public_building_shares GROUP BY ALL
            )
            SELECT count(DISTINCT (b.building_kind, b.building_id))
                       FILTER (WHERE n.site_count > 1),
                   count(DISTINCT (b.building_kind, b.building_id))
                       FILTER (WHERE t.job_group IS NOT NULL
                                  AND t.job_group <> b.job_group)
            FROM public_building_shares b
            JOIN public_site_values s USING (site_kind, site_id)
            JOIN totals n USING (building_kind, building_id)
            LEFT JOIN osm_features f
              ON f.osm_kind = b.building_kind AND f.osm_id = b.building_id
            LEFT JOIN public_tag_mapping t ON t.tag_key = 'building'
              AND t.tag_value = f.tags['building']
            WHERE s.epci IS NOT NULL AND b.job_group = ?
        """, [group]).fetchone()
        covered = connection.execute("""
            SELECT count(*) FROM premises_scoped p
            WHERE p.job_group = ? AND p.x IS NOT NULL AND p.y IS NOT NULL
              AND isfinite(p.x) AND isfinite(p.y) AND p.x >= 0 AND p.y >= 0
              AND NOT EXISTS (
                  SELECT 1 FROM public_uncovered_premises u
                  WHERE u.premise_id = p.premise_id
              )
        """, [group]).fetchone()[0]
        invalid_locations = connection.execute("""
            SELECT count(*) FROM premises_scoped p
            WHERE p.job_group = ? AND (
                p.x IS NULL OR p.y IS NULL OR NOT isfinite(p.x) OR NOT isfinite(p.y)
                OR p.x < 0 OR p.y < 0
            )
        """, [group]).fetchone()[0]
        surface_text = "supp." if sites < threshold else f"{surface:.2f}"
        levels_text = (
            "supp." if levels < threshold or sites - levels < threshold
            else f"{levels / sites:.1%}"
        )
        lines.append(
            f"| {group} | {count(sites)} | {surface_text} | {levels_text} | "
            f"{count(type_default)} | {count(group_default)} | {count(all_default)} | "
            f"{count(split)} | {count(disagreement)} | {count(covered)} | "
            f"{count(invalid_locations)} |"
        )
    connection.execute("""
        CREATE OR REPLACE TEMP TABLE public_report_buildings AS
        SELECT DISTINCT b.building_kind, b.building_id, b.levels, b.levels_case
        FROM public_building_shares b
        JOIN public_site_values s USING (site_kind, site_id)
        WHERE s.epci IS NOT NULL
    """)
    cases = dict(connection.sql("""
        SELECT levels_case, count(*) FROM public_report_buildings GROUP BY levels_case
    """).fetchall())
    lines += [
        "",
        "## Building levels",
        "",
        "Distinct buildings matched to sites in selected EPCI, counted once even",
        "when shared. Invalid or missing levels use one footprint.",
        "",
        "| Parsing case | Buildings |",
        "|---|---:|",
    ]
    for label, key in (
        ("Direct", "direct"), ("List or range", "list_range"),
        ("R+n", "r_plus"), ("Untagged", "untagged"),
    ):
        lines.append(f"| {label} | {count(cases.get(key, 0))} |")
    lines += [
        "",
        "Raw untagged values, ordered by frequency (missing tags shown separately):",
        "",
        "| Raw value | Buildings |",
        "|---|---:|",
    ]
    values = connection.sql("""
        SELECT levels, count(*) AS buildings FROM public_report_buildings
        WHERE levels_case = 'untagged'
        GROUP BY levels ORDER BY buildings DESC, levels ASC NULLS FIRST
    """).fetchall()
    for raw, buildings in values:
        value = "(missing)" if raw is None else (
            json.dumps(raw, ensure_ascii=True)
            .replace("|", r"\|").replace("<", r"\u003c").replace(">", r"\u003e")
        )
        lines.append(f"| {value} | {count(buildings)} |")
    null_geometry = connection.sql(
        "SELECT count(*) FROM public_sites WHERE geom IS NULL OR ST_IsEmpty(geom)"
    ).fetchone()[0]
    lines += [
        "",
        "Public sites with missing or empty geometry in the extract: "
        f"{count(null_geometry)}.",
        "These sites cannot be placed. The OSM extract may miss unmapped sites",
        "and its documented assembly and boundary limitations apply.",
        "",
        "## Military sites omitted from extraction",
        "",
        "Known examples below identify EPCI where the gap may matter; this is",
        "not an exhaustive military-site inventory or an employment estimate.",
    ]
    for site in config.public_sites.military_sites:
        if site.commune in members:
            lines.append(f"- {site.name}: EPCI {members[site.commune]}.")
    lines.append("")
    return "\n".join(lines)


def _stage_contours(
    connection: duckdb.DuckDBPyConnection, path: Path
) -> None:
    """Load 2026 departmental commune contours in EPSG:3035."""
    connection.execute("""
        CREATE TEMP TABLE site_contours AS
        SELECT c.code AS commune, m.epci, c.departement AS department,
               ST_Transform(ST_MakeValid(c.geom), 'EPSG:4326', 'EPSG:3035', true)
                   AS geom
        FROM ST_Read(?) c LEFT JOIN members m ON c.code = m.commune
        WHERE c.departement IN (SELECT DISTINCT left(commune, 2) FROM members)
    """, [str(path)])
    missing = connection.sql("""
        SELECT count(*) FROM members m ANTI JOIN site_contours c USING (commune)
    """).fetchone()[0]
    if missing:
        raise ValueError("selected EPCI members are missing 2026 contours")


def _check_department_coverage(
    connection: duckdb.DuckDBPyConnection, halo_km: float
) -> None:
    """Reject departmental defaults when the OSM clip omits part of a department."""
    incomplete = connection.execute("""
        WITH clip AS (
            SELECT ST_Buffer(ST_Union_Agg(geom), ? * 1000) AS geom
            FROM site_contours WHERE epci IS NOT NULL
        ), needed AS (
            SELECT DISTINCT department FROM public_site_values
            WHERE epci IS NOT NULL AND default_level <> 'none'
        )
        SELECT DISTINCT c.department FROM site_contours c
        JOIN needed n USING (department) CROSS JOIN clip
        WHERE NOT ST_Covers(clip.geom, c.geom)
        ORDER BY c.department
    """, [halo_km]).fetchall()
    if incomplete:
        departments = ", ".join(row[0] for row in incomplete)
        raise ValueError(
            "OSM extraction does not cover departments needed for default "
            f"medians: {departments}; rebuild an extract covering them"
        )


def _write_json(path: Path, payload: dict) -> None:
    temporary = path.with_suffix(".tmp.json")
    try:
        temporary.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        replace_with_retry(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def build_public_sites(year: int, root: Path = Path(".")) -> Path:
    """Build checkpointed restricted public site and FF cell weights in m²."""
    root = root.resolve()
    config = load_jobs_config(root / "config" / "jobs.yaml")
    if year not in config.premises.vintages:
        raise ValueError(f"unsupported year {year}")
    origins = load_origins_config(root / "config" / "origins.yaml")
    pilot = load_pilot_config(root / "config" / "pilot.yaml")
    sources = load_manifest(root / "config" / "sources.yaml")
    vintage = config.premises.vintages[year]
    epci = root / _source_path(sources, config.geography.epci_source)
    passage_path = root / _source_path(sources, config.geography.passage_source)
    contours = root / _source_path(sources, config.market.contours_source)
    members = _read_epci_members(epci, pilot.department, config.geography)
    passage = _read_passage(
        passage_path, vintage, config.geography, selected_communes=set(members)
    )
    departments = sorted({commune[:2] for commune in members})
    ff_pattern = origins.vintages[vintage].parquet_pattern
    paths = [
        root / ff_pattern.format(department=department) for department in departments
    ]
    directory = root / config.report.output_directory
    directory.mkdir(parents=True, exist_ok=True)
    osm_path = directory / config.premises.osm_pattern.format(vintage=vintage)
    inputs = [epci, passage_path, contours, osm_path, *paths]
    for path in inputs:
        if not path.is_file():
            raise FileNotFoundError(path)
    input_signatures = _file_signatures(inputs, root)
    ff_signature = {
        "version": 2,
        "inputs": _file_signatures([epci, passage_path, osm_path, *paths], root),
        "config": _stage_config_signature(root, config, "premises", year),
    }
    signature = {
        "version": 3,
        "inputs": input_signatures,
        "config": _stage_config_signature(root, config, "public_sites", year),
    }
    settings = config.public_sites
    output = directory / settings.output_pattern.format(year=year)
    report = directory / settings.report_pattern.format(year=year)
    checkpoint = directory / settings.checkpoint_pattern.format(year=year)
    ff_checkpoint = directory / settings.ff_checkpoint_pattern.format(year=year)
    ff_metadata = directory / settings.ff_checkpoint_meta_pattern.format(year=year)
    with logged_job(
        root / config.report.logs_directory, f"jobs_public_sites_{year}",
        [str(p.relative_to(root)) for p in inputs],
        config.report.small_count_threshold,
    ) as job:
        job.warnings.append("Military sites are omitted from the OSM extraction.")
        if all(path.is_file() for path in (output, checkpoint)):
            previous = json.loads(checkpoint.read_text(encoding="utf-8"))
            if previous.get("signature") == signature and _data_outputs_match(
                previous.get("outputs"), [output], report, root
            ):
                if not report.is_file():
                    job.warnings.append(f"Report missing: {report}")
                job.counts.update(previous.get("counts", {}))
                job.outputs = [str(p.relative_to(root)) for p in (output, report)]
                return output
        connection, spill = open_restricted_connection(directory)
        try:
            connection.execute("LOAD spatial")
            ff_valid = False
            if ff_checkpoint.is_file() and ff_metadata.is_file():
                saved = json.loads(ff_metadata.read_text(encoding="utf-8"))
                ff_valid = saved.get("signature") == ff_signature and saved.get(
                    "outputs"
                ) == _file_signatures([ff_checkpoint], root)
            if ff_valid:
                connection.read_parquet(str(ff_checkpoint)).create_view("premises_scoped")
                connection.execute(
                    "CREATE TEMP TABLE members(commune VARCHAR, epci VARCHAR)"
                )
                connection.executemany(
                    "INSERT INTO members VALUES (?, ?)", list(members.items())
                )
            else:
                stage_premises(
                    connection, paths, passage, members, config.premises,
                    origins.downscale.cell_resolution_m, osm_path,
                )
                temporary = ff_checkpoint.with_suffix(".tmp.parquet")
                try:
                    connection.sql("SELECT * FROM premises_scoped").write_parquet(
                        str(temporary)
                    )
                    replace_with_retry(temporary, ff_checkpoint)
                finally:
                    temporary.unlink(missing_ok=True)
                _write_json(ff_metadata, {
                    "signature": ff_signature,
                    "outputs": _file_signatures([ff_checkpoint], root),
                })
            connection.read_parquet(str(osm_path)).create_view("public_osm_source")
            connection.execute("""
                CREATE TEMP TABLE osm_features AS
                SELECT osm_kind, osm_id, tags,
                       ST_GeomFromWKB(geometry_wkb) AS geom
                FROM public_osm_source
                WHERE is_building OR is_public_amenity OR is_public_office
            """)
            _stage_contours(connection, contours)
            stage_public_cells(
                connection, settings, origins.downscale.cell_resolution_m
            )
            _check_department_coverage(connection, pilot.halo_km)
            report_text = _public_report(connection, config, members)
            cells, sites, premises = connection.sql("""
                SELECT count(*), coalesce(sum(sites), 0), coalesce(sum(premises), 0)
                FROM public_cells
            """).fetchone()
            job.counts.update({
                "cell_group_rows": int(cells),
                "sites": int(sites),
                "uncovered_premises": int(premises),
            })
            temporary = output.with_suffix(".tmp.parquet")
            try:
                connection.sql(
                    "SELECT * FROM public_cells ORDER BY cell_id, commune, job_group"
                ).write_parquet(str(temporary))
                replace_with_retry(temporary, output)
            finally:
                temporary.unlink(missing_ok=True)
            report_temp = report.with_suffix(".tmp.md")
            try:
                report_temp.write_text(report_text, encoding="utf-8")
                replace_with_retry(report_temp, report)
            finally:
                report_temp.unlink(missing_ok=True)
            _write_json(checkpoint, {
                "signature": signature,
                "outputs": _file_signatures([output], root),
                "counts": job.counts,
            })
            job.outputs = [
                str(p.relative_to(root)) for p in (output, report, checkpoint)
            ]
        finally:
            connection.close()
            spill.cleanup()
    return output


def main(argv: list[str] | None = None) -> int:
    """Build one year's public-site job keys."""
    parser = argparse.ArgumentParser(description="Build public jobs site keys")
    parser.add_argument("--year", type=int, required=True)
    parser.add_argument("--root", type=Path, default=Path("."))
    args = parser.parse_args(argv)
    print(f"Output: {build_public_sites(args.year, args.root)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
