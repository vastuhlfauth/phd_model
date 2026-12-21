"""Fichiers fonciers premises keys in square metres (section 7.2)."""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import time
from pathlib import Path

import duckdb
from acquire.manifest import load_manifest
from common.config import load_pilot_config
from common.fileio import replace_with_retry

from landgrid.contours import contours_table
from landgrid.jobs.controls import (
    PremisesConfig,
    _data_outputs_match,
    _file_signatures,
    _insert_mapping_rows,
    _read_epci_members,
    _read_passage,
    _source_path,
    _stage_config_signature,
    load_jobs_config,
)
from landgrid.origins.fichiers_fonciers import load_origins_config
from landgrid.origins.job import JobSummary, logged_job, open_restricted_connection

logger = logging.getLogger(__name__)


def _stage_footprint_contours(
    connection: duckdb.DuckDBPyConnection, path: Path
) -> None:
    """Load metropolitan commune contours in EPSG:3035 for footprint screening."""
    source = contours_table(connection, path)
    connection.execute(f"""
        CREATE TEMP TABLE footprint_contours AS
        SELECT ST_Transform(ST_MakeValid(geom), 'EPSG:4326', 'EPSG:3035', true) AS geom
        FROM {source}
        WHERE departement NOT LIKE '97%' AND departement NOT LIKE '98%'
          AND geom IS NOT NULL AND NOT ST_IsEmpty(geom)
    """)
    if not connection.sql("SELECT count(*) FROM footprint_contours").fetchone()[0]:
        raise ValueError("no metropolitan contours for OSM footprint screening")


def _apply_footprint_fallback(
    connection: duckdb.DuckDBPyConnection,
    max_distance_m: float,
    border_distance_m: float,
    job: JobSummary | None = None,
) -> None:
    """Share eligible building footprints in m² among zero-surface premises."""
    connection.execute("""
        CREATE TEMP TABLE footprint_candidates AS
        WITH points AS (
            SELECT premise_id, commune, ST_Point(x, y) AS geom FROM premises_scoped
            WHERE weight = 0 AND x IS NOT NULL AND y IS NOT NULL
              AND isfinite(x) AND isfinite(y) AND x >= 0 AND y >= 0
        )
        SELECT p.premise_id, p.commune, b.osm_kind, b.osm_id,
               ST_Area(b.geom) AS area, ST_PointOnSurface(b.geom) AS point,
               p.geom AS premise_point,
               ST_Distance(p.geom, b.geom) AS distance
        FROM points p JOIN buildings b
          ON ST_Intersects(ST_Envelope(b.geom),
               ST_MakeEnvelope(ST_X(p.geom) - ?, ST_Y(p.geom) - ?,
                               ST_X(p.geom) + ?, ST_Y(p.geom) + ?))
        WHERE ST_Distance(p.geom, b.geom) <= ? AND ST_Area(b.geom) > 0
    """, [max_distance_m] * 5)
    connection.execute("""
        CREATE TEMP TABLE footprint_eligible AS
        SELECT DISTINCT b.osm_kind, b.osm_id
        FROM (SELECT DISTINCT osm_kind, osm_id, point FROM footprint_candidates) b
        JOIN footprint_contours c ON ST_Intersects(
            ST_Envelope(c.geom),
            ST_MakeEnvelope(ST_X(b.point) - ?, ST_Y(b.point) - ?,
                            ST_X(b.point) + ?, ST_Y(b.point) + ?)
        )
        WHERE ST_Distance(b.point, c.geom) <= ?
    """, [border_distance_m] * 5)
    connection.execute("""
        CREATE TEMP TABLE footprint_eligible_premises AS
        SELECT DISTINCT p.premise_id
        FROM (SELECT DISTINCT premise_id, premise_point FROM footprint_candidates) p
        JOIN footprint_contours c ON ST_Intersects(
            ST_Envelope(c.geom),
            ST_MakeEnvelope(ST_X(p.premise_point) - ?, ST_Y(p.premise_point) - ?,
                            ST_X(p.premise_point) + ?, ST_Y(p.premise_point) + ?)
        )
        WHERE ST_Distance(p.premise_point, c.geom) <= ?
    """, [border_distance_m] * 5)
    counts = connection.sql("""
        SELECT left(c.commune, 2) AS department,
               count(DISTINCT (c.premise_id, c.osm_kind, c.osm_id))
                   FILTER (WHERE e.osm_id IS NOT NULL
                           AND p.premise_id IS NOT NULL) AS kept,
               count(DISTINCT (c.premise_id, c.osm_kind, c.osm_id))
                   FILTER (WHERE e.osm_id IS NULL
                           OR p.premise_id IS NULL) AS dropped
        FROM footprint_candidates c LEFT JOIN footprint_eligible e
          USING (osm_kind, osm_id)
        LEFT JOIN footprint_eligible_premises p USING (premise_id)
        GROUP BY department ORDER BY department
    """).fetchall()
    if job is not None:
        for department, kept, dropped in counts:
            job.counts[f"footprint_kept_source_dept_{department}"] = int(kept)
            job.counts[f"footprint_dropped_source_dept_{department}"] = int(dropped)
    connection.execute("""
        CREATE TEMP TABLE footprint_matches AS
        WITH matched AS (
            SELECT c.* FROM footprint_candidates c
            SEMI JOIN footprint_eligible e USING (osm_kind, osm_id)
            SEMI JOIN footprint_eligible_premises p USING (premise_id)
            QUALIFY row_number() OVER (
                PARTITION BY premise_id ORDER BY distance, osm_kind, osm_id
            ) = 1
        )
        SELECT premise_id, area / count(*) OVER (
            PARTITION BY osm_kind, osm_id
        ) AS footprint FROM matched
    """)
    connection.execute("""
        ALTER TABLE premises_scoped ADD COLUMN footprint_weight DOUBLE
    """)
    connection.execute("""
        UPDATE premises_scoped SET footprint_weight =
            CASE WHEN weight > 0 THEN weight ELSE coalesce(m.footprint, 0) END
        FROM footprint_matches m WHERE premises_scoped.premise_id = m.premise_id
    """)
    connection.execute("""
        UPDATE premises_scoped SET footprint_weight = weight
        WHERE footprint_weight IS NULL
    """)


def stage_premises(
    connection: duckdb.DuckDBPyConnection,
    paths: list[Path],
    passage: dict[str, str],
    members: dict[str, str],
    config: PremisesConfig,
    resolution: int,
    osm_path: Path | None = None,
    *,
    contours_path: Path | None = None,
    border_distance_m: float | None = None,
    job: JobSummary | None = None,
) -> None:
    """Stage selected premises and aggregate cell-commune-sector weights in m²."""
    started = time.monotonic()
    for name, columns, rows in (
        ("passage", "native VARCHAR, commune VARCHAR", list(passage.items())),
        ("members", "commune VARCHAR, epci VARCHAR", list(members.items())),
        (
            "divisions",
            "division INTEGER, job_group VARCHAR",
            [
                (division, group)
                for group, (start, end) in config.division_ranges.items()
                for division in range(start, end + 1)
            ],
        ),
        ("public_owners", "code VARCHAR", [(code,) for code in config.public_owners]),
    ):
        connection.execute(f"CREATE TEMP TABLE {name} ({columns})")
        _insert_mapping_rows(connection, name, rows)
    connection.read_parquet([str(path) for path in paths]).create_view("ff_source")
    connection.execute("""
        CREATE TEMP TABLE premises_native AS
        SELECT trim(CAST(idcom AS VARCHAR)) AS native,
               X::DOUBLE AS x, Y::DOUBLE AS y, cconac, cconlc, typeact, catpro2,
               sprincp::DOUBLE AS sprincp, slocal::DOUBLE AS slocal,
               stoth::DOUBLE AS stoth
        FROM ff_source WHERE trim(CAST(dteloc AS VARCHAR)) = '4'
    """)
    invalid_surfaces = connection.sql("""
        SELECT count(*) FROM premises_native n
        JOIN passage p USING (native) JOIN members m USING (commune)
        WHERE sprincp IS NULL OR NOT isfinite(sprincp) OR sprincp < 0
           OR slocal IS NULL OR NOT isfinite(slocal) OR slocal < 0
           OR stoth IS NULL OR NOT isfinite(stoth) OR stoth < 0
    """).fetchone()[0]
    if invalid_surfaces:
        raise ValueError("invalid null, negative or nonfinite premises surface")
    connection.execute("""
        CREATE TEMP TABLE premises_scoped AS
        SELECT row_number() OVER () AS premise_id,
            p.commune, m.epci, n.x, n.y, n.typeact, n.cconlc,
            d.job_group,
            nullif(trim(n.cconac), '') IS NOT NULL AS has_cconac,
            CASE WHEN n.sprincp > 0 THEN 'sprincp'
                 WHEN n.slocal > 0 THEN 'slocal'
                 WHEN n.stoth > 0 THEN 'stoth' ELSE 'none' END AS fallback,
            coalesce(nullif(n.sprincp, 0), nullif(n.slocal, 0),
                     nullif(n.stoth, 0), 0)::DOUBLE AS weight,
            EXISTS (
                SELECT 1 FROM unnest(string_split_regex(
                    upper(coalesce(n.catpro2, '')), '\\s+')) AS tokens(code)
                JOIN public_owners owners ON tokens.code = owners.code
            ) AS public_owner,
            nullif(trim(n.cconac), '') IS NULL
                AND trim(coalesce(n.cconlc, '')) = 'CB'
                AND NOT EXISTS (
                    SELECT 1 FROM unnest(string_split_regex(
                        upper(coalesce(n.catpro2, '')), '\\s+')) AS tokens(code)
                    JOIN public_owners owners ON tokens.code = owners.code
                ) AS vacancy_proxy
        FROM premises_native n JOIN passage p USING (native)
        JOIN members m USING (commune)
        LEFT JOIN divisions d
            ON d.division = try_cast(regexp_extract(trim(n.cconac), '^(\\d{2})', 1)
                                     AS INTEGER)
    """)
    logger.warning("Staged FF premises in %.2f seconds", time.monotonic() - started)
    if osm_path is not None:
        if contours_path is None or border_distance_m is None:
            raise ValueError("OSM footprints require contours and a border distance")
        started = time.monotonic()
        connection.execute("LOAD spatial")
        _stage_footprint_contours(connection, contours_path)
        connection.read_parquet(str(osm_path)).create_view("osm_buildings_source")
        connection.execute("""
            CREATE TEMP TABLE buildings AS
            SELECT * FROM (
                SELECT osm_kind, osm_id, ST_CollectionExtract(
                    ST_MakeValid(ST_GeomFromWKB(geometry_wkb)), 3
                ) AS geom
                FROM osm_buildings_source
                WHERE is_building AND geometry_wkb IS NOT NULL
            ) WHERE NOT ST_IsEmpty(geom)
        """)
        logger.warning(
            "Staged OSM buildings in %.2f seconds", time.monotonic() - started
        )
        started = time.monotonic()
        _apply_footprint_fallback(
            connection, config.footprint_max_distance_m, border_distance_m, job
        )
        logger.warning("Matched footprint fallback in %.2f seconds",
                       time.monotonic() - started)
    else:
        connection.execute(
            "ALTER TABLE premises_scoped ADD COLUMN footprint_weight DOUBLE"
        )
        connection.execute("UPDATE premises_scoped SET footprint_weight = weight")
    started = time.monotonic()
    connection.execute(
        """
        CREATE TEMP TABLE premises_aggregated AS
        SELECT (floor(y / ?)::BIGINT * 100000 + floor(x / ?)::BIGINT) AS cell_id,
               commune, job_group, sum(weight)::DOUBLE AS weight,
               sum(footprint_weight)::DOUBLE AS footprint_weight,
               count(*)::BIGINT AS premises,
               sum(CASE WHEN public_owner THEN weight ELSE 0 END)::DOUBLE
                   AS public_weight,
               count(*) FILTER (WHERE public_owner)::BIGINT AS public_premises
        FROM premises_scoped
        WHERE job_group IS NOT NULL AND x IS NOT NULL AND y IS NOT NULL
          AND isfinite(x) AND isfinite(y) AND x >= 0 AND y >= 0
        GROUP BY cell_id, commune, job_group
    """,
        [resolution, resolution],
    )
    connection.execute("""
        CREATE TEMP TABLE premises_all_aggregated AS
        SELECT (floor(y / ?)::BIGINT * 100000 + floor(x / ?)::BIGINT) AS cell_id,
               commune, sum(weight)::DOUBLE AS weight,
               sum(footprint_weight)::DOUBLE AS footprint_weight
        FROM premises_scoped
        WHERE x IS NOT NULL AND y IS NOT NULL AND isfinite(x) AND isfinite(y)
          AND x >= 0 AND y >= 0
        GROUP BY cell_id, commune
    """, [resolution, resolution])
    connection.execute("""
        CREATE TEMP TABLE premises_typeact AS
        SELECT (floor(y / ?)::BIGINT * 100000 + floor(x / ?)::BIGINT) AS cell_id,
               commune, epci, substring(commune, 1, 2) AS department, typeact,
               vacancy_proxy, sum(weight)::DOUBLE AS weight,
               sum(footprint_weight)::DOUBLE AS footprint_weight,
               count(*)::BIGINT AS premises
        FROM premises_scoped
        WHERE NOT has_cconac AND typeact IS NOT NULL
          AND x IS NOT NULL AND y IS NOT NULL AND isfinite(x) AND isfinite(y)
          AND x >= 0 AND y >= 0
        GROUP BY cell_id, commune, epci, department, typeact, vacancy_proxy
    """, [resolution, resolution])
    connection.execute("""
        CREATE TEMP TABLE typeact_samples AS
        WITH samples AS (
            SELECT 'epci' AS scope, epci AS scope_code, typeact, job_group,
                   count(*)::BIGINT AS premises
            FROM premises_scoped
            WHERE has_cconac AND typeact IS NOT NULL AND job_group IS NOT NULL
            GROUP BY epci, typeact, job_group
            UNION ALL
            SELECT 'department', left(n.native, 2), n.typeact, d.job_group,
                   count(*)::BIGINT
            FROM premises_native n
            JOIN divisions d ON d.division = try_cast(
                regexp_extract(trim(n.cconac), '^(\\d{2})', 1) AS INTEGER
            )
            WHERE nullif(trim(n.cconac), '') IS NOT NULL
              AND n.typeact IS NOT NULL
            GROUP BY left(n.native, 2), n.typeact, d.job_group
        )
        SELECT scope, scope_code, typeact, job_group, sum(premises)::BIGINT AS premises
        FROM samples GROUP BY ALL
    """)
    logger.warning("Aggregated FF premises in %.2f seconds", time.monotonic() - started)


def _report(connection: duckdb.DuckDBPyConnection, threshold: int) -> str:
    """Return aggregate diagnostics with small groups and their shares suppressed."""
    rows = connection.sql("""
        SELECT CASE WHEN grouping(job_group) = 1 THEN 'all groups'
                    ELSE coalesce(job_group, 'invalid division') END AS sector,
               CASE WHEN grouping(fallback) = 1 THEN 'all fallbacks'
                    ELSE fallback END AS fallback,
               count(*) AS n, sum(weight) AS weight
        FROM premises_scoped
        GROUP BY GROUPING SETS ((job_group, fallback), (job_group), (fallback))
        ORDER BY sector, fallback
    """).fetchall()
    totals = connection.sql(
        "SELECT count(*), coalesce(sum(weight), 0) FROM premises_scoped"
    ).fetchone()
    location = connection.sql("""
        SELECT count(*) FROM premises_scoped
        WHERE job_group IS NOT NULL AND
          (x IS NULL OR y IS NULL OR NOT isfinite(x) OR NOT isfinite(y)
           OR x < 0 OR y < 0)
    """).fetchone()[0]
    unmapped = connection.sql("""
        SELECT count(*) FROM premises_native n ANTI JOIN passage p USING (native)
    """).fetchone()[0]
    lines = [
        "# Premises weights",
        "",
        "Scope: selected 2026 EPCI members; surfaces in m².",
        "Shares use all scoped premises and surfaces, including invalid divisions.",
        "Small counts and their related weight and shares are suppressed.",
        "",
        "| Group | Fallback | Premises | Share | Weight m² | Weight share |",
        "|---|---|---:|---:|---:|---:|",
    ]
    for group, fallback, count, weight in rows:
        if count < threshold:
            values = (f"<{threshold}", "supp.", "supp.", "supp.")
        elif totals[0] - count < threshold:
            values = ("supp.", "supp.", "supp.", "supp.")
        else:
            values = (
                str(count),
                f"{count / totals[0]:.2%}",
                f"{weight:.2f}",
                f"{weight / totals[1]:.2%}" if totals[1] else "n/a",
            )
        lines.append(f"| {group} | {fallback} | {' | '.join(values)} |")
    lines.extend(
        [
            "",
            f"- Valid-division premises without a usable location: "
            f"{f'<{threshold}' if location < threshold else location}",
            f"- Premises in input departments absent from the passage: "
            f"{f'<{threshold}' if unmapped < threshold else unmapped}",
            "",
        ]
    )
    lines += ["", "## OSM footprint fallback", "",
              "| Group | Gained premises | Gained m² | Still zero |",
              "|---|---:|---:|---:|"]
    for group, gained, weight, remaining in connection.sql("""
        SELECT coalesce(job_group, 'unassigned'),
            count(*) FILTER (WHERE weight = 0 AND footprint_weight > 0),
            sum(footprint_weight - weight),
            count(*) FILTER (WHERE footprint_weight = 0)
        FROM premises_scoped GROUP BY job_group ORDER BY 1
    """).fetchall():
        gained_text = f"<{threshold}" if gained < threshold else str(gained)
        remaining_text = f"<{threshold}" if remaining < threshold else str(remaining)
        weight_text = "supp." if gained < threshold else f"{weight:.2f}"
        lines.append(f"| {group} | {gained_text} | {weight_text} | {remaining_text} |")
    return "\n".join(lines)


def national_typeact_samples(
    connection: duckdb.DuckDBPyConnection, root: Path, year: int
) -> Path:
    """Cache pooled coded-premises counts for section 7.2 over metropolitan France."""
    from common.areas import metropolitan_departments

    from landgrid.contours import SHARED_DIRECTORY

    config = load_jobs_config(root / "config" / "jobs.yaml")
    origins = load_origins_config(root / "config" / "origins.yaml")
    vintage = config.premises.vintages[year]
    paths = [
        root / origins.vintages[vintage].parquet_pattern.format(department=dept)
        for dept in metropolitan_departments()
    ]
    fingerprint = hashlib.sha256(json.dumps({
        "inputs": _file_signatures(paths, root),
        "divisions": config.premises.division_ranges,
    }, sort_keys=True).encode()).hexdigest()
    target = root / SHARED_DIRECTORY / (
        Path(config.premises.typeact_samples_pattern.format(year=year)).stem
        + f"_{fingerprint[:16]}.parquet"
    )
    if target.is_file():
        return target
    started = time.monotonic()
    target.parent.mkdir(parents=True, exist_ok=True)
    connection.read_parquet([str(path) for path in paths]).create_view(
        "_national_typeact_source"
    )
    connection.execute(
        "CREATE OR REPLACE TEMP TABLE _national_typeact_divisions"
        "(division INTEGER, job_group VARCHAR)"
    )
    _insert_mapping_rows(connection, "_national_typeact_divisions", [
        (division, group)
        for group, (first, last) in config.premises.division_ranges.items()
        for division in range(first, last + 1)
    ])
    temporary = target.with_name(f"{target.name}.{os.getpid()}.tmp")
    try:
        connection.execute("""
            COPY (
                SELECT 'national' AS scope, 'national' AS scope_code,
                       n.typeact, d.job_group, count(*)::BIGINT AS premises
                FROM _national_typeact_source n
                JOIN _national_typeact_divisions d ON d.division = try_cast(
                    regexp_extract(trim(n.cconac), '^(\\d{2})', 1) AS INTEGER
                )
                WHERE trim(CAST(n.dteloc AS VARCHAR)) = '4'
                  AND n.typeact IS NOT NULL
                GROUP BY n.typeact, d.job_group
            ) TO ? (FORMAT PARQUET)
        """, [str(temporary)])
        replace_with_retry(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)
    logger.warning("Pooled national typeact samples in %.2f seconds",
                   time.monotonic() - started)
    return target


def build_premises(year: int, root: Path = Path(".")) -> Path:
    """Write resumable restricted cell-commune FF premises weights (section 7.2)."""
    root = root.resolve()
    config = load_jobs_config(root / "config" / "jobs.yaml")
    if year not in config.premises.vintages:
        raise ValueError(f"unsupported year {year}")
    origins = load_origins_config(root / "config" / "origins.yaml")
    pilot = load_pilot_config(root / "config" / "pilot.yaml")
    sources = load_manifest(root / "config" / "sources.yaml")
    geo = config.geography
    epci = root / _source_path(sources, geo.epci_source)
    passage_path = root / _source_path(sources, geo.passage_source)
    members = _read_epci_members(epci, pilot.department, geo)
    vintage = config.premises.vintages[year]
    passage = _read_passage(
        passage_path, vintage, geo, selected_communes=set(members),
        epci_by_commune=members,
    )
    passage.update({
        native: passage.get(commune, commune)
        for native, commune in origins.cog_arrondissements.items()
    })
    departments = sorted({commune[:2] for commune in members})
    pattern = origins.vintages[vintage].parquet_pattern
    inputs = [epci, passage_path]
    paths = [root / pattern.format(department=department) for department in departments]
    inputs += paths
    osm_path = (
        root / config.report.output_directory
        / config.premises.osm_pattern.format(vintage=vintage)
    )
    inputs.append(osm_path)
    contours = root / _source_path(sources, config.market.contours_source)
    inputs.append(contours)
    for path in inputs:
        if not path.is_file():
            raise FileNotFoundError(path)
    directory = root / config.report.output_directory
    directory.mkdir(parents=True, exist_ok=True)
    output = directory / config.premises.output_pattern.format(year=year)
    all_output = directory / config.premises.all_output_pattern.format(year=year)
    typeact_output = directory / config.premises.typeact_output_pattern.format(
        year=year
    )
    typeact_samples = directory / config.premises.typeact_samples_pattern.format(
        year=year
    )
    report = directory / config.premises.report_pattern.format(year=year)
    summary = directory / config.premises.summary_pattern.format(year=year)
    signature = {
        "version": 5,
        "inputs": _file_signatures(inputs, root),
        "config": _stage_config_signature(root, config, "premises", year),
    }
    with logged_job(
        root / config.report.logs_directory,
        f"jobs_ff_premises_{year}",
        [str(p.relative_to(root)) for p in inputs],
        config.report.small_count_threshold,
    ) as job:
        if all(path.is_file() for path in (summary, output, all_output, typeact_output,
                                           typeact_samples)):
            previous = json.loads(summary.read_text(encoding="utf-8"))
            output_paths = [output, all_output, typeact_output, typeact_samples]
            if previous.get("signature") == signature and _data_outputs_match(
                previous.get("outputs"), output_paths, report, root
            ):
                if not report.is_file():
                    job.warnings.append(f"Report missing: {report}")
                job.outputs = [
                    str(p.relative_to(root))
                    for p in (*output_paths, summary)
                ]
                return output
        connection, spill = open_restricted_connection(directory)
        try:
            stage_premises(
                connection,
                paths,
                passage,
                members,
                config.premises,
                origins.downscale.cell_resolution_m,
                osm_path,
                contours_path=contours,
                border_distance_m=config.public_sites.location.max_distance_m,
                job=job,
            )
            public_checkpoint = directory / (
                config.public_sites.ff_checkpoint_pattern.format(year=year)
            )
            public_metadata = directory / (
                config.public_sites.ff_checkpoint_meta_pattern.format(year=year)
            )
            public_signature = {
                "version": 2,
                "inputs": _file_signatures(
                    [epci, passage_path, contours, osm_path, *paths], root
                ),
                "config": _stage_config_signature(root, config, "premises", year),
            }
            public_valid = False
            if public_checkpoint.is_file() and public_metadata.is_file():
                saved = json.loads(public_metadata.read_text(encoding="utf-8"))
                public_valid = saved.get("signature") == public_signature and saved.get(
                    "outputs"
                ) == _file_signatures([public_checkpoint], root)
            if not public_valid:
                started = time.monotonic()
                temporary = public_checkpoint.with_suffix(".tmp.parquet")
                try:
                    connection.sql("SELECT * FROM premises_scoped").write_parquet(
                        str(temporary)
                    )
                    replace_with_retry(temporary, public_checkpoint)
                finally:
                    temporary.unlink(missing_ok=True)
                temporary = public_metadata.with_suffix(".tmp.json")
                try:
                    temporary.write_text(
                        json.dumps({
                            "signature": public_signature,
                            "outputs": _file_signatures([public_checkpoint], root),
                        }, indent=2) + "\n",
                        encoding="utf-8",
                    )
                    replace_with_retry(temporary, public_metadata)
                finally:
                    temporary.unlink(missing_ok=True)
                logger.warning(
                    "Wrote reusable public FF checkpoint in %.2f seconds",
                    time.monotonic() - started,
                )
            temporary = output.with_suffix(".tmp.parquet")
            started = time.monotonic()
            try:
                connection.sql(
                    "SELECT * FROM premises_aggregated "
                    "ORDER BY cell_id, commune, job_group"
                ).write_parquet(str(temporary))
                replace_with_retry(temporary, output)
            finally:
                temporary.unlink(missing_ok=True)
            for table, destination in (
                ("premises_all_aggregated", all_output),
                ("premises_typeact", typeact_output),
                ("typeact_samples", typeact_samples),
            ):
                temporary = destination.with_suffix(".tmp.parquet")
                try:
                    connection.sql(f"SELECT * FROM {table} ORDER BY ALL").write_parquet(
                        str(temporary)
                    )
                    replace_with_retry(temporary, destination)
                finally:
                    temporary.unlink(missing_ok=True)
            logger.warning(
                "Wrote FF premises tables in %.2f seconds", time.monotonic() - started
            )
            report_temp = report.with_suffix(".tmp.md")
            report_temp.write_text(
                _report(connection, config.report.small_count_threshold),
                encoding="utf-8",
            )
            replace_with_retry(report_temp, report)
            summary_temp = summary.with_suffix(".tmp.json")
            summary_temp.write_text(
                json.dumps(
                    {
                        "signature": signature,
                        "outputs": _file_signatures(
                            [
                                output, all_output, typeact_output,
                                typeact_samples,
                            ],
                            root,
                        ),
                    },
                    indent=2,
                )
                + "\n",
                encoding="utf-8",
            )
            replace_with_retry(summary_temp, summary)
            job.outputs = [
                str(p.relative_to(root))
                for p in (
                    output, all_output, typeact_output, typeact_samples, report,
                    summary, public_checkpoint, public_metadata,
                )
            ]
        finally:
            connection.close()
            spill.cleanup()
    return output


def main(argv: list[str] | None = None) -> int:
    """Run the configured FF stock for the requested census year."""
    parser = argparse.ArgumentParser(description="Build jobs premises weights")
    parser.add_argument("--year", type=int, required=True)
    parser.add_argument("--root", type=Path, default=Path("."))
    args = parser.parse_args(argv)
    print(f"Output: {build_premises(args.year, args.root)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
