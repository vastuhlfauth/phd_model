"""Market employment allocation and validation in jobs (sections 7.1 and 7.2)."""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

import duckdb
from acquire.manifest import load_manifest

from landgrid.jobs.controls import (
    JobsConfig,
    _file_signatures,
    _read_passage,
    _source_path,
    load_jobs_config,
)
from landgrid.origins.fichiers_fonciers import load_origins_config
from landgrid.origins.job import logged_job, open_restricted_connection


def split_population(connection: duckdb.DuckDBPyConnection, tolerance: float) -> None:
    """Split cell individuals by commune residences, then by centre (section 6.3)."""
    invalid = connection.sql("""
        SELECT count(*) FROM origins WHERE cell_id IS NULL OR ind IS NULL
          OR NOT isfinite(ind) OR ind < 0
    """).fetchone()[0]
    duplicates = connection.sql("""
        SELECT count(*) FROM (
            SELECT cell_id FROM origins GROUP BY cell_id HAVING count(*) > 1
        )
    """).fetchone()[0]
    if invalid or duplicates:
        raise ValueError("invalid or duplicate origin cells")
    invalid = connection.sql("""
        SELECT count(*) FROM residences r JOIN origins o USING (cell_id)
        WHERE r.idcom IS NULL OR r.main_residences IS NULL
           OR NOT isfinite(r.main_residences) OR r.main_residences < 0
    """).fetchone()[0]
    unmapped = connection.sql("""
        SELECT count(*) FROM residences r JOIN origins o USING (cell_id)
        ANTI JOIN passage p ON r.idcom = p.native WHERE r.main_residences > 0
    """).fetchone()[0]
    if invalid or unmapped:
        raise ValueError("invalid or unmapped cell-commune residences")
    connection.execute("""
        CREATE TEMP TABLE population_centre_fallback AS
        SELECT o.cell_id, o.ind FROM origins o
        LEFT JOIN (SELECT cell_id, sum(main_residences) AS residences
                   FROM residences GROUP BY cell_id) r USING (cell_id)
        WHERE o.ind > 0 AND coalesce(r.residences, 0) = 0
    """)
    missing_centres = connection.sql("""
        SELECT count(*) FROM (
            SELECT f.cell_id FROM population_centre_fallback f
            LEFT JOIN centres c USING (cell_id)
            GROUP BY f.cell_id HAVING count(c.commune) <> 1
        )
    """).fetchone()[0]
    if missing_centres:
        raise ValueError("population fallback centres must match exactly one commune")
    connection.execute("""
        CREATE TEMP TABLE population_all AS
        WITH weights AS (
            SELECT r.cell_id, p.commune, sum(r.main_residences) AS weight
            FROM residences r JOIN passage p ON r.idcom = p.native
            JOIN origins o USING (cell_id)
            WHERE r.main_residences > 0 GROUP BY r.cell_id, p.commune
        ), shares AS (
            SELECT cell_id, commune, weight,
                   sum(weight) OVER (PARTITION BY cell_id) AS total FROM weights
        )
        SELECT s.cell_id, s.commune, o.ind * s.weight / s.total AS individuals
        FROM shares s JOIN origins o USING (cell_id) WHERE o.ind > 0
        UNION ALL
        SELECT f.cell_id, c.commune, f.ind
        FROM population_centre_fallback f JOIN centres c USING (cell_id)
    """)
    error = connection.execute(
        """
        SELECT count(*) FROM origins o LEFT JOIN
            (SELECT cell_id, sum(individuals) AS ind
             FROM population_all GROUP BY cell_id) p
            USING (cell_id)
        WHERE abs(o.ind - coalesce(p.ind, 0)) > ? * greatest(1, abs(o.ind))
    """,
        [tolerance],
    ).fetchone()[0]
    if error:
        raise ValueError("population split does not conserve cell individuals")


def allocate_keys(
    connection: duckdb.DuckDBPyConnection, groups: list[str], tolerance: float
) -> None:
    """Allocate three key options, retaining cell-commune provenance (section 7.1)."""
    if not groups or len(groups) != len(set(groups)):
        raise ValueError("market groups must be nonempty and unique")
    connection.execute("CREATE TEMP TABLE requested_groups(sector VARCHAR)")
    connection.executemany(
        "INSERT INTO requested_groups VALUES (?)", [(g,) for g in groups]
    )
    connection.execute("""
        CREATE TEMP TABLE selected_controls AS
        SELECT c.* FROM controls c JOIN requested_groups g USING (sector)
    """)
    invalid = connection.sql("""
        SELECT count(*) FROM selected_controls
        WHERE jobs IS NULL OR NOT isfinite(jobs) OR jobs < 0
    """).fetchone()[0]
    duplicates = connection.sql("""
        SELECT count(*) FROM (SELECT epci, sector FROM selected_controls
                              GROUP BY ALL HAVING count(*) > 1)
    """).fetchone()[0]
    if invalid or duplicates:
        raise ValueError("invalid or duplicate EPCI controls")
    connection.execute("""
        CREATE TEMP TABLE all_premises AS
        SELECT cell_id, commune, epci, sum(weight)::DOUBLE AS weight
        FROM premises GROUP BY ALL
    """)
    connection.execute("""
        CREATE TEMP TABLE allocation_fallbacks AS
        WITH group_sum AS (
            SELECT epci, job_group AS sector, sum(weight) AS weight
            FROM premises GROUP BY ALL
        ), all_sum AS (
            SELECT epci, sum(weight) AS weight FROM all_premises GROUP BY epci
        ), pop_sum AS (
            SELECT epci, sum(individuals) AS weight FROM population GROUP BY epci
        )
        SELECT c.epci, c.sector,
            CASE WHEN coalesce(g.weight, 0) > 0 THEN 'group'
                 WHEN coalesce(a.weight, 0) > 0 THEN 'all premises'
                 WHEN coalesce(p.weight, 0) > 0 THEN 'individuals'
                 ELSE 'none' END AS fallback
        FROM selected_controls c LEFT JOIN group_sum g USING (epci, sector)
        LEFT JOIN all_sum a USING (epci) LEFT JOIN pop_sum p USING (epci)
    """)
    no_key = connection.sql("""
        SELECT count(*) FROM selected_controls c JOIN allocation_fallbacks f
            USING (epci, sector) WHERE c.jobs > 0 AND f.fallback = 'none'
    """).fetchone()[0]
    if no_key:
        raise ValueError("positive EPCI control has no allocation key")
    connection.execute("""
        CREATE TEMP TABLE allocation_weights AS
        WITH group_weights AS (
            SELECT epci, job_group AS sector, cell_id, commune, weight
            FROM premises WHERE weight > 0
        ), all_weights AS (
            SELECT c.epci, c.sector, p.cell_id, p.commune, p.weight
            FROM selected_controls c JOIN all_premises p USING (epci) WHERE p.weight > 0
        ), pop_weights AS (
            SELECT c.epci, c.sector, p.cell_id, p.commune, p.individuals AS weight
            FROM selected_controls c JOIN population p USING (epci)
            WHERE p.individuals > 0
        )
        SELECT 'market' AS method, g.* FROM group_weights g
        JOIN allocation_fallbacks f USING (epci, sector) WHERE f.fallback = 'group'
        UNION ALL
        SELECT 'market', a.* FROM all_weights a
        JOIN allocation_fallbacks f USING (epci, sector)
        WHERE f.fallback = 'all premises'
        UNION ALL
        SELECT 'market', p.* FROM pop_weights p
        JOIN allocation_fallbacks f USING (epci, sector)
        WHERE f.fallback = 'individuals'
        UNION ALL
        SELECT 'all premises', a.* FROM all_weights a
        UNION ALL
        SELECT 'all premises', p.* FROM pop_weights p
        WHERE NOT EXISTS (SELECT 1 FROM all_weights a WHERE a.epci = p.epci
                          AND a.sector = p.sector)
        UNION ALL
        SELECT 'individuals', p.* FROM pop_weights p
    """)
    missing_benchmark = connection.sql("""
        SELECT count(*) FROM selected_controls c CROSS JOIN
            (VALUES ('market'), ('all premises'), ('individuals')) m(method)
        WHERE c.jobs > 0 AND NOT EXISTS (
            SELECT 1 FROM allocation_weights w
            WHERE w.epci = c.epci AND w.sector = c.sector AND w.method = m.method
        )
    """).fetchone()[0]
    if missing_benchmark:
        raise ValueError("positive control has no benchmark key")
    connection.execute("""
        CREATE TEMP TABLE allocated AS
        SELECT w.method, w.epci, w.sector, w.cell_id, w.commune,
               c.jobs * w.weight / sum(w.weight) OVER
                   (PARTITION BY w.method, w.epci, w.sector) AS jobs
        FROM allocation_weights w JOIN selected_controls c USING (epci, sector)
    """)
    error = connection.execute(
        """
        SELECT count(*) FROM selected_controls c CROSS JOIN
            (VALUES ('market'), ('all premises'), ('individuals')) m(method)
        LEFT JOIN (SELECT method, epci, sector, sum(jobs) AS jobs
                   FROM allocated GROUP BY ALL) a
          ON a.method = m.method AND a.epci = c.epci AND a.sector = c.sector
        WHERE abs(c.jobs - coalesce(a.jobs, 0)) > ? * greatest(1, abs(c.jobs))
    """,
        [tolerance],
    ).fetchone()[0]
    if error:
        raise ValueError("allocated jobs do not conserve EPCI controls")


def _centres(
    connection: duckdb.DuckDBPyConnection, contours: Path, resolution: int
) -> None:
    """Assign unsupported positive-population cells to 2026 contour centres."""
    connection.execute("CREATE TEMP TABLE centres(cell_id BIGINT, commune VARCHAR)")
    count = connection.sql("""
        SELECT count(*) FROM origins o LEFT JOIN (
            SELECT cell_id, sum(main_residences) AS residences
            FROM residences GROUP BY cell_id
        ) r USING (cell_id) WHERE o.ind > 0 AND coalesce(r.residences, 0) = 0
    """).fetchone()[0]
    if not count:
        return
    connection.execute("LOAD spatial")
    connection.execute(
        """
        INSERT INTO centres
        WITH missing AS (
            SELECT o.cell_id,
                ST_Point((o.cell_id % 100000) * ? + ? / 2.0,
                         floor(o.cell_id / 100000) * ? + ? / 2.0) AS point
            FROM origins o LEFT JOIN (
                SELECT cell_id, sum(main_residences) AS residences
                FROM residences GROUP BY cell_id
            ) r USING (cell_id)
            WHERE o.ind > 0 AND coalesce(r.residences, 0) = 0
        ), polygons AS (
            SELECT code AS commune,
                   ST_Transform(geom, 'EPSG:4326', 'EPSG:3035', true) AS geom
            FROM ST_Read(?)
        )
        SELECT m.cell_id, p.commune FROM missing m JOIN polygons p
          ON ST_Covers(p.geom, m.point)
    """,
        [resolution, resolution, resolution, resolution, str(contours)],
    )


def _validation_report(
    connection: duckdb.DuckDBPyConnection, config: JobsConfig, groups: list[str]
) -> str:
    """Render suppressed commune errors, fallback cases and population totals."""
    threshold = config.report.small_count_threshold
    tolerance = config.market.within_tolerance_fraction
    connection.execute(
        "CREATE TEMP TABLE evaluation_groups(label VARCHAR, sector VARCHAR)"
    )
    mappings = [(group, group) for group in groups]
    mappings += [("market total", group) for group in groups]
    for na5, members in config.na5.items():
        if set(members) <= set(groups):
            mappings.extend((f"NA5:{na5}", group) for group in members)
    connection.executemany("INSERT INTO evaluation_groups VALUES (?, ?)", mappings)
    connection.execute(
        "CREATE TEMP TABLE size_classes(name VARCHAR, lo DOUBLE, hi DOUBLE)"
    )
    connection.executemany(
        "INSERT INTO size_classes VALUES (?, ?, ?)",
        [(size.name, size.min, size.max) for size in config.noise_size_classes_jobs],
    )
    connection.execute("""
        CREATE TEMP TABLE evaluation_reference AS
        WITH individual AS (
            SELECT commune, sector AS label, jobs FROM commune_controls
            WHERE classification = 'group' AND sector IN
                (SELECT sector FROM requested_groups)
            UNION ALL
            SELECT commune, 'market total', sum(jobs) FROM commune_controls
            WHERE classification = 'group' AND sector IN
                (SELECT sector FROM requested_groups) GROUP BY commune
            UNION ALL
            SELECT commune, sector, jobs FROM commune_controls
            WHERE classification = 'NA5' AND sector IN
                (SELECT DISTINCT label FROM evaluation_groups
                 WHERE starts_with(label, 'NA5:'))
        ), commune_size AS (
            SELECT commune, sum(jobs) AS size FROM commune_controls
            WHERE classification = 'group' GROUP BY commune
        )
        SELECT i.commune, i.label, i.jobs, s.name AS size_class
        FROM individual i JOIN commune_size n USING (commune)
        JOIN size_classes s ON n.size >= s.lo AND (s.hi IS NULL OR n.size < s.hi)
    """)
    rows = connection.execute(
        """
        WITH predicted AS (
            SELECT a.method, a.commune, g.label, sum(a.jobs) AS jobs
            FROM allocated a JOIN evaluation_groups g USING (sector)
            GROUP BY ALL
        )
        SELECT r.label, r.size_class, m.method, count(*) AS n,
            count(*) FILTER (WHERE r.jobs > 0) AS positive_n,
            median(abs(coalesce(p.jobs, 0) - r.jobs) / nullif(r.jobs, 0))
                AS median_error,
            count(*) FILTER (
                WHERE abs(coalesce(p.jobs, 0) - r.jobs) <= ? * abs(r.jobs)
            ) AS within_count,
            avg(CASE WHEN abs(coalesce(p.jobs, 0) - r.jobs) <= ? * abs(r.jobs)
                     THEN 1.0 ELSE 0.0 END) AS within
        FROM evaluation_reference r CROSS JOIN
            (VALUES ('market'), ('all premises'), ('individuals')) m(method)
        LEFT JOIN predicted p ON p.commune = r.commune AND p.label = r.label
                              AND p.method = m.method
        GROUP BY ALL ORDER BY r.label, r.size_class, m.method
    """,
        [tolerance, tolerance],
    ).fetchall()
    lines = [
        "# Market jobs validation",
        "",
        "Commune classes use total census jobs across all groups; zero-reference",
        "communes are excluded from median relative errors and count as within",
        "tolerance only when predicted jobs are zero. NA5 references are independent.",
        "All methods preserve the same EPCI controls; all-premises falls back to",
        "individuals when no premises weight exists. Small counts are suppressed.",
        "",
        "| Group | Commune size | Key | Communes | Median error | Within tolerance |",
        "|---|---|---|---:|---:|---:|",
    ]
    for label, size, method, count, positive, median, within_count, within in rows:
        if count < threshold or positive < threshold:
            values = (
                f"<{threshold}" if count < threshold else str(count),
                "supp.",
                "supp.",
            )
        else:
            within_text = (
                "supp."
                if within_count < threshold or count - within_count < threshold
                else f"{within:.2%}"
            )
            values = (str(count), f"{median:.2%}", within_text)
        lines.append(f"| {label} | {size} | {method} | {' | '.join(values)} |")
    max_error = connection.sql("""
        SELECT coalesce(max(abs(c.jobs - coalesce(a.jobs, 0))), 0)
        FROM selected_controls c CROSS JOIN
            (VALUES ('market'), ('all premises'), ('individuals')) m(method)
        LEFT JOIN (
            SELECT method, epci, sector, sum(jobs) AS jobs FROM allocated GROUP BY ALL
        ) a ON a.method = m.method AND a.epci = c.epci AND a.sector = c.sector
    """).fetchone()[0]
    lines += [
        "",
        f"Maximum EPCI control difference across keys: {max_error:.12g} jobs "
        "(checked to the configured conservation tolerance).",
    ]
    lines += [
        "",
        "## Population conservation by EPCI",
        "",
        "| EPCI | Individuals, cell keys | Sum of commune individuals |",
        "|---|---:|---:|",
    ]
    population_rows = connection.sql("""
        WITH communes AS (
            SELECT epci, commune, sum(individuals) AS individuals
            FROM population GROUP BY ALL
        ), totals AS (
            SELECT epci, sum(individuals) AS individuals FROM population GROUP BY epci
        )
        SELECT e.epci, coalesce(t.individuals, 0), coalesce(sum(c.individuals), 0)
        FROM (SELECT DISTINCT epci FROM selected_controls) e
        LEFT JOIN totals t USING (epci) LEFT JOIN communes c USING (epci)
        GROUP BY e.epci, t.individuals ORDER BY e.epci
    """).fetchall()
    for epci, total, commune_total in population_rows:
        if not math.isclose(
            total,
            commune_total,
            rel_tol=config.report.conservation_relative_tolerance,
            abs_tol=config.report.conservation_relative_tolerance,
        ):
            raise ValueError("population EPCI and commune totals differ")
        rendered = f"<{threshold}" if total < threshold else f"{total:.4f}"
        commune_rendered = (
            f"<{threshold}" if commune_total < threshold else f"{commune_total:.4f}"
        )
        lines.append(f"| {epci} | {rendered} | {commune_rendered} |")
    centre_count, centre_population = connection.sql("""
        SELECT count(*), coalesce(sum(ind), 0) FROM population_centre_fallback
    """).fetchone()
    count_text = f"<{threshold}" if centre_count < threshold else str(centre_count)
    if centre_count < threshold:
        pop_text = "supp."
    else:
        pop_text = (
            f"<{threshold}" if centre_population < threshold
            else f"{centre_population:.4f}"
        )
    lines += [
        "",
        f"Centre fallback across the full origins grid: {count_text} cells; "
        f"individuals: {pop_text}.",
        "",
        "## Market fallback cases",
        "",
        "| EPCI | Group | Key | Jobs |",
        "|---|---|---|---:|",
    ]
    for epci, group, fallback, jobs in connection.sql("""
        SELECT f.epci, f.sector, f.fallback, c.jobs
        FROM allocation_fallbacks f JOIN selected_controls c USING (epci, sector)
        WHERE f.fallback <> 'group' AND c.jobs > 0 ORDER BY f.epci, f.sector
    """).fetchall():
        value = f"<{threshold}" if jobs < threshold else f"{jobs:.2f}"
        lines.append(f"| {epci} | {group} | {fallback} | {value} |")
    lines += [
        "",
        "## Public-owner weights",
        "",
        "| Group | Premises | Total m² | Public-owner m² | Share |",
        "|---|---:|---:|---:|---:|",
    ]
    for group, count, weight, public, public_count in connection.sql("""
        SELECT job_group, sum(premises), sum(weight), sum(public_weight),
               sum(public_premises)
        FROM premises WHERE job_group IN (SELECT sector FROM requested_groups)
        GROUP BY job_group ORDER BY job_group
    """).fetchall():
        if count < threshold:
            values = (f"<{threshold}", "supp.", "supp.", "supp.")
        elif public_count < threshold or count - public_count < threshold:
            values = (str(count), f"{weight:.2f}", "supp.", "supp.")
        else:
            values = (
                str(count),
                f"{weight:.2f}",
                f"{public:.2f}",
                f"{public / weight:.2%}" if weight else "n/a",
            )
        lines.append(f"| {group} | {' | '.join(values)} |")
    lines.append("")
    return "\n".join(lines)


def build_market(year: int, groups: list[str], root: Path = Path(".")) -> Path:
    """Build restricted market jobs with validation and signature-based resume."""
    root = root.resolve()
    config = load_jobs_config(root / "config" / "jobs.yaml")
    if year not in config.premises.vintages:
        raise ValueError(f"unsupported year {year}")
    if set(groups) != set(config.market.groups) or len(groups) != len(set(groups)):
        raise ValueError(
            "the market output requires exactly the configured market groups"
        )
    origin_config = load_origins_config(root / "config" / "origins.yaml")
    sources = load_manifest(root / "config" / "sources.yaml")
    directory = root / config.report.output_directory
    directory.mkdir(parents=True, exist_ok=True)
    origin_dir = root / origin_config.report.output_directory
    vintage = config.premises.vintages[year]
    origin_path = origin_dir / origin_config.downscale.output_pattern.format(year=year)
    residence_path = origin_dir / origin_config.report.ff_cell_communes_pattern.format(
        vintage=vintage
    )
    residence_metadata = origin_dir / origin_config.report.metadata_pattern.format(
        vintage=vintage
    )
    premises_path = directory / config.premises.output_pattern.format(year=year)
    premises_summary = directory / config.premises.summary_pattern.format(year=year)
    commune_path = directory / config.report.commune_pattern.format(year=year)
    epci_path = directory / config.report.epci_pattern.format(year=year)
    contours = root / _source_path(sources, config.market.contours_source)
    passage_path = root / _source_path(sources, config.geography.passage_source)
    inputs = [
        root / "config" / name for name in ("jobs.yaml", "origins.yaml", "sources.yaml")
    ] + [
        origin_path,
        residence_path,
        residence_metadata,
        premises_path,
        premises_summary,
        commune_path,
        epci_path,
        contours,
        passage_path,
    ]
    for path in inputs:
        if not path.is_file():
            raise FileNotFoundError(path)
    premises_state = json.loads(premises_summary.read_text(encoding="utf-8"))
    premises_signatures = premises_state["signature"]["inputs"]
    if premises_state["signature"]["version"] != 2 or premises_signatures != (
        _file_signatures([root / path for path in premises_signatures], root)
    ):
        raise ValueError("premises inputs changed; rebuild the premises stage")
    saved_outputs = premises_state["outputs"]
    if saved_outputs != _file_signatures([root / path for path in saved_outputs], root):
        raise ValueError("premises outputs changed; rebuild the premises stage")
    metadata = json.loads(residence_metadata.read_text(encoding="utf-8"))
    source_year = int(metadata["cog"]["source_year"])
    output = directory / config.market.output_pattern.format(year=year)
    report = directory / config.market.validation_pattern.format(year=year)
    checkpoint = directory / config.market.checkpoint_pattern.format(year=year)
    signature = {
        "version": 1,
        "inputs": _file_signatures(inputs, root),
        "groups": sorted(groups),
    }
    with logged_job(
        root / config.report.logs_directory,
        f"jobs_{year}_market",
        [str(p.relative_to(root)) for p in inputs],
        config.report.small_count_threshold,
    ) as job:
        if output.is_file() and report.is_file() and checkpoint.is_file():
            previous = json.loads(checkpoint.read_text(encoding="utf-8"))
            if previous.get("signature") == signature and previous.get(
                "outputs"
            ) == _file_signatures([output, report], root):
                job.outputs = [
                    str(p.relative_to(root)) for p in (output, report, checkpoint)
                ]
                return output
        connection, spill = open_restricted_connection(directory)
        try:
            for name, path in (
                ("origins", origin_path),
                ("residences", residence_path),
                ("commune_controls", commune_path),
            ):
                connection.read_parquet(str(path)).create_view(name)
            connection.read_parquet(str(epci_path)).filter(
                "classification = 'group'"
            ).project("epci, sector, jobs").create_view("controls")
            connection.execute("""
                CREATE TEMP TABLE members AS
                SELECT DISTINCT commune, epci FROM commune_controls
            """)
            invalid_members = connection.sql("""
                SELECT count(*) FROM (SELECT commune FROM members GROUP BY commune
                                      HAVING count(*) <> 1)
            """).fetchone()[0]
            if invalid_members:
                raise ValueError("commune controls have inconsistent EPCI membership")
            member_codes = {
                r[0] for r in connection.sql("SELECT commune FROM members").fetchall()
            }
            passage = _read_passage(
                passage_path,
                source_year,
                config.geography,
                selected_communes=member_codes,
            )
            connection.execute(
                "CREATE TEMP TABLE passage(native VARCHAR, commune VARCHAR)"
            )
            connection.executemany(
                "INSERT INTO passage VALUES (?, ?)", list(passage.items())
            )
            _centres(connection, contours, origin_config.downscale.cell_resolution_m)
            split_population(connection, config.report.conservation_relative_tolerance)
            connection.execute("""
                CREATE TEMP TABLE population AS
                SELECT p.cell_id, p.commune, m.epci, p.individuals
                FROM population_all p JOIN members m USING (commune)
            """)
            connection.read_parquet(str(premises_path)).create_view("premises_input")
            connection.execute("""
                CREATE TEMP TABLE premises AS
                SELECT p.*, m.epci FROM premises_input p JOIN members m USING (commune)
            """)
            allocate_keys(
                connection, groups, config.report.conservation_relative_tolerance
            )
            report_text = _validation_report(connection, config, groups)
            temporary = output.with_suffix(".tmp.parquet")
            try:
                connection.sql("""
                    SELECT cell_id, sector, sum(jobs)::DOUBLE AS jobs
                    FROM allocated WHERE method = 'market'
                    GROUP BY cell_id, sector ORDER BY cell_id, sector
                """).write_parquet(str(temporary))
                temporary.replace(output)
            finally:
                temporary.unlink(missing_ok=True)
            report_temp = report.with_suffix(".tmp.md")
            report_temp.write_text(report_text, encoding="utf-8")
            report_temp.replace(report)
            checkpoint_temp = checkpoint.with_suffix(".tmp.json")
            checkpoint_temp.write_text(
                json.dumps(
                    {
                        "signature": signature,
                        "outputs": _file_signatures([output, report], root),
                    },
                    indent=2,
                )
                + "\n",
                encoding="utf-8",
            )
            checkpoint_temp.replace(checkpoint)
            job.outputs = [
                str(p.relative_to(root)) for p in (output, report, checkpoint)
            ]
        finally:
            connection.close()
            spill.cleanup()
    return output


def main(argv: list[str] | None = None) -> int:
    """Allocate the configured market groups for a census year."""
    parser = argparse.ArgumentParser(description="Allocate market jobs to 200 m cells")
    parser.add_argument("--year", type=int, required=True)
    parser.add_argument("--groups", required=True, help="Comma-separated market groups")
    parser.add_argument("--root", type=Path, default=Path("."))
    args = parser.parse_args(argv)
    groups = [group.strip() for group in args.groups.split(",")]
    print(f"Output: {build_market(args.year, groups, args.root)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
