"""Fichiers fonciers premises keys in square metres (section 7.2)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import duckdb
from acquire.manifest import load_manifest
from common.config import load_pilot_config

from landgrid.jobs.controls import (
    PremisesConfig,
    _file_signatures,
    _read_epci_members,
    _read_passage,
    _source_path,
    load_jobs_config,
)
from landgrid.origins.fichiers_fonciers import load_origins_config
from landgrid.origins.job import logged_job, open_restricted_connection


def stage_premises(
    connection: duckdb.DuckDBPyConnection,
    paths: list[Path],
    passage: dict[str, str],
    members: dict[str, str],
    config: PremisesConfig,
    resolution: int,
) -> None:
    """Stage selected premises and aggregate cell-commune-sector weights in m²."""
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
        connection.executemany(
            f"INSERT INTO {name} VALUES ({', '.join('?' for _ in rows[0])})", rows
        )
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
        SELECT p.commune, m.epci, n.x, n.y, n.typeact, n.cconlc,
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
    connection.execute(
        """
        CREATE TEMP TABLE premises_aggregated AS
        SELECT (floor(y / ?)::BIGINT * 100000 + floor(x / ?)::BIGINT) AS cell_id,
               commune, job_group, sum(weight)::DOUBLE AS weight,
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
        CREATE TEMP TABLE premises_typeact AS
        SELECT (floor(y / ?)::BIGINT * 100000 + floor(x / ?)::BIGINT) AS cell_id,
               commune, epci, substring(commune, 1, 2) AS department, typeact,
               vacancy_proxy, sum(weight)::DOUBLE AS weight,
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
    return "\n".join(lines)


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
    passage = _read_passage(passage_path, vintage, geo, selected_communes=set(members))
    departments = sorted({commune[:2] for commune in members})
    pattern = origins.vintages[vintage].parquet_pattern
    inputs = [
        root / "config" / name
        for name in ("jobs.yaml", "origins.yaml", "pilot.yaml", "sources.yaml")
    ]
    inputs += [epci, passage_path]
    paths = [root / pattern.format(department=department) for department in departments]
    inputs += paths
    for path in inputs:
        if not path.is_file():
            raise FileNotFoundError(path)
    directory = root / config.report.output_directory
    directory.mkdir(parents=True, exist_ok=True)
    output = directory / config.premises.output_pattern.format(year=year)
    typeact_output = directory / config.premises.typeact_output_pattern.format(
        year=year
    )
    typeact_samples = directory / config.premises.typeact_samples_pattern.format(
        year=year
    )
    report = directory / config.premises.report_pattern.format(year=year)
    summary = directory / config.premises.summary_pattern.format(year=year)
    signature = {"version": 3, "inputs": _file_signatures(inputs, root)}
    with logged_job(
        root / config.report.logs_directory,
        f"jobs_ff_premises_{year}",
        [str(p.relative_to(root)) for p in inputs],
        config.report.small_count_threshold,
    ) as job:
        if all(path.is_file() for path in (summary, output, typeact_output,
                                           typeact_samples, report)):
            previous = json.loads(summary.read_text(encoding="utf-8"))
            output_paths = [output, typeact_output, typeact_samples, report]
            if previous.get("signature") == signature and previous.get(
                "outputs"
            ) == _file_signatures(output_paths, root):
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
            )
            temporary = output.with_suffix(".tmp.parquet")
            try:
                connection.sql(
                    "SELECT * FROM premises_aggregated "
                    "ORDER BY cell_id, commune, job_group"
                ).write_parquet(str(temporary))
                temporary.replace(output)
            finally:
                temporary.unlink(missing_ok=True)
            for table, destination in (
                ("premises_typeact", typeact_output),
                ("typeact_samples", typeact_samples),
            ):
                temporary = destination.with_suffix(".tmp.parquet")
                try:
                    connection.sql(f"SELECT * FROM {table} ORDER BY ALL").write_parquet(
                        str(temporary)
                    )
                    temporary.replace(destination)
                finally:
                    temporary.unlink(missing_ok=True)
            report_temp = report.with_suffix(".tmp.md")
            report_temp.write_text(
                _report(connection, config.report.small_count_threshold),
                encoding="utf-8",
            )
            report_temp.replace(report)
            summary_temp = summary.with_suffix(".tmp.json")
            summary_temp.write_text(
                json.dumps(
                    {
                        "signature": signature,
                        "outputs": _file_signatures(
                            [output, typeact_output, typeact_samples, report], root
                        ),
                    },
                    indent=2,
                )
                + "\n",
                encoding="utf-8",
            )
            summary_temp.replace(summary)
            job.outputs = [
                str(p.relative_to(root))
                for p in (output, typeact_output, typeact_samples, report, summary)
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
