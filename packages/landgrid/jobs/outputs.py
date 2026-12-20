"""Section 7.6 jobs products and commune validation."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
from pathlib import Path
from typing import Any, Literal

import duckdb
from acquire.manifest import load_manifest
from common.config import load_pilot_config
from common.fileio import replace_with_retry

from landgrid.jobs.agriculture import _allocation_config
from landgrid.jobs.allocate import _centres, _public_config, split_population
from landgrid.jobs.controls import (
    JobsConfig,
    _data_outputs_match,
    _file_signatures,
    _insert_mapping_rows,
    _read_passage,
    _source_path,
    _stage_config_signature,
    load_jobs_config,
    national_allocation_targets_path,
    register_control_views,
)
from landgrid.origins.fichiers_fonciers import load_origins_config
from landgrid.origins.job import logged_job, open_restricted_connection


def aggregate_jobs(
    connection: duckdb.DuckDBPyConnection,
    groups: list[str],
    source_resolution_m: int,
    target_resolution_m: int,
    tolerance: float,
    target_relation: str | None = None,
) -> None:
    """Aggregate restricted jobs and check group controls by EPCI (section 7.6).

    The input relations are `parts(cell_id, commune, epci, sector, jobs)` and
    `controls(epci, sector, jobs)`. EPCI controls are checked before the cell
    totals are materialized.
    """
    columns = [f"jobs_{group.lower().replace('-', '_')}" for group in groups]
    if (
        not groups
        or len(set(groups)) != len(groups)
        or len(set(columns)) != len(columns)
        or any(re.fullmatch(r"[A-Z0-9]+(?:-[A-Z0-9]+)*", g) is None for g in groups)
    ):
        raise ValueError("invalid or duplicate jobs sectors")
    if (
        source_resolution_m <= 0
        or target_resolution_m <= source_resolution_m
        or target_resolution_m % source_resolution_m
        or not math.isfinite(tolerance)
        or tolerance <= 0
    ):
        raise ValueError("invalid grid resolutions or conservation tolerance")
    connection.execute("CREATE TEMP TABLE output_groups(sector VARCHAR PRIMARY KEY)")
    connection.executemany(
        "INSERT INTO output_groups VALUES (?)", [(g,) for g in groups]
    )
    invalid = connection.sql("""
        SELECT count(*) FROM parts
        WHERE cell_id IS NULL OR cell_id < 0 OR commune IS NULL OR epci IS NULL
           OR sector IS NULL OR jobs IS NULL OR NOT isfinite(jobs) OR jobs < 0
    """).fetchone()[0]
    invalid_controls = connection.sql("""
        SELECT count(*) FROM controls
        WHERE epci IS NULL OR sector IS NULL OR jobs IS NULL
           OR NOT isfinite(jobs) OR jobs < 0
    """).fetchone()[0]
    unknown = connection.sql("""
        SELECT count(*) FROM parts ANTI JOIN output_groups USING (sector)
    """).fetchone()[0]
    unknown_controls = connection.sql("""
        SELECT count(*) FROM controls ANTI JOIN output_groups USING (sector)
    """).fetchone()[0]
    duplicate_controls = connection.sql("""
        SELECT count(*) FROM (
            SELECT epci, sector FROM controls GROUP BY ALL HAVING count(*) > 1
        )
    """).fetchone()[0]
    missing_controls = connection.sql("""
        SELECT count(*) FROM (
            SELECT e.epci, g.sector FROM
                (SELECT DISTINCT epci FROM controls) e
                CROSS JOIN output_groups g
            ANTI JOIN controls c USING (epci, sector)
        )
    """).fetchone()[0]
    if invalid or invalid_controls or duplicate_controls or missing_controls:
        raise ValueError("invalid, duplicate or missing parts or controls")
    if unknown or unknown_controls:
        raise ValueError("unknown jobs sector")

    if target_relation is not None:
        target_errors = connection.execute(f"""
            SELECT count(*) FROM (
                SELECT t.commune, t.epci, t.sector, t.jobs target_jobs,
                       coalesce(sum(p.jobs), 0) part_jobs
                FROM {target_relation} t
                LEFT JOIN parts p USING (commune, epci, sector)
                GROUP BY t.commune, t.epci, t.sector, t.jobs
                HAVING abs(t.jobs - coalesce(sum(p.jobs), 0)) >
                       ? * greatest(1, abs(t.jobs))
                UNION ALL
                SELECT p.commune, p.epci, p.sector, 0, sum(p.jobs)
                FROM parts p ANTI JOIN {target_relation} t
                  USING (commune, epci, sector)
                GROUP BY p.commune, p.epci, p.sector
                HAVING sum(p.jobs) > ? * greatest(1, abs(sum(p.jobs)))
            )
        """, [tolerance, tolerance]).fetchone()[0]
        if target_errors:
            raise ValueError("jobs do not conserve national commune targets")
    else:
        unexpected_epci = connection.sql("""
        SELECT count(*) FROM (
            SELECT DISTINCT epci, sector FROM parts
            ANTI JOIN controls USING (epci, sector)
        )
        """).fetchone()[0]
        epci_errors = connection.execute(
            """
            SELECT count(*) FROM controls c
            LEFT JOIN (
                SELECT epci, sector, sum(jobs) AS jobs FROM parts GROUP BY ALL
            ) a USING (epci, sector)
            WHERE abs(c.jobs - coalesce(a.jobs, 0)) > ? * greatest(1, abs(c.jobs))
            """,
            [tolerance],
        ).fetchone()[0]
        if unexpected_epci or epci_errors:
            raise ValueError("jobs do not conserve EPCI controls")

        errors = connection.execute(
            """
            WITH a AS (SELECT sector, sum(jobs) AS jobs FROM parts GROUP BY sector),
                 c AS (SELECT sector, sum(jobs) AS jobs FROM controls GROUP BY sector)
            SELECT count(*) FROM c LEFT JOIN a USING (sector)
            WHERE abs(c.jobs - coalesce(a.jobs, 0)) > ? * greatest(1, abs(c.jobs))
            """,
            [tolerance],
        ).fetchone()[0]
        if errors:
            raise ValueError("jobs do not conserve group control totals")

    group_sums = ", ".join(
        f"sum(CASE WHEN sector = '{group}' THEN jobs ELSE 0 END)::DOUBLE AS {column}"
        for group, column in zip(groups, columns, strict=True)
    )
    connection.execute(f"""
        CREATE TEMP TABLE jobs_200m AS
        SELECT cell_id, sum(jobs)::DOUBLE AS jobs, {group_sums}
        FROM parts GROUP BY cell_id
    """)
    ratio = target_resolution_m // source_resolution_m
    parent = (
        f"((cell_id // 100000) // {ratio}) * 100000"
        f" + (cell_id % 100000) // {ratio}"
    )
    sums = ", ".join(f"sum({column})::DOUBLE AS {column}" for column in columns)
    connection.execute(f"""
        CREATE TEMP TABLE jobs_1km AS
        SELECT ({parent})::BIGINT AS cell_id, sum(jobs)::DOUBLE AS jobs, {sums}
        FROM jobs_200m GROUP BY 1
    """)
    for column in ["jobs", *columns]:
        left, right = connection.sql(
            f"SELECT (SELECT sum({column}) FROM jobs_200m), "
            f"(SELECT sum({column}) FROM jobs_1km)"
        ).fetchone()
        if abs((left or 0) - (right or 0)) > tolerance * max(1, abs(left or 0)):
            raise ValueError(f"grid aggregation does not conserve {column}")


def _check_allocation_checkpoint(
    root: Path,
    config: JobsConfig,
    stage: Literal["market", "public", "agriculture"],
    year: int,
    checkpoint: Path,
    product: Path,
    choice_path: Path,
    choices: dict[str, str],
) -> None:
    """Reject missing, stale, or differently chosen allocation products."""
    state = json.loads(checkpoint.read_text(encoding="utf-8"))
    signature = state.get("signature", {})
    if not isinstance(signature, dict):
        raise ValueError(f"allocation checkpoint is incomplete: {checkpoint.name}")
    expected_version = {"market": 6, "public": 3, "agriculture": 4}[stage]
    if (
        signature.get("version") != expected_version
        or signature.get("allocation_product_version") != 3
        or signature.get("config")
        != _stage_config_signature(root, config, stage, year)
        or (
            stage == "market"
            and signature.get("construction")
            != config.construction.model_dump(mode="json")
        )
    ):
        raise ValueError(f"allocation configuration is stale: {checkpoint.name}")
    input_signatures = signature.get("inputs")
    output_signatures = state.get("outputs")
    if (
        not isinstance(input_signatures, dict)
        or not isinstance(output_signatures, dict)
    ):
        raise ValueError(f"allocation checkpoint is incomplete: {checkpoint.name}")
    input_paths = [root / name for name in input_signatures]
    if stage == "market":
        report = root / config.report.output_directory / (
            config.market.validation_pattern.format(year=year)
        )
    elif stage == "public":
        report = root / config.report.output_directory / (
            _public_config(root, config).validation_pattern.format(year=year)
        )
    else:
        report = root / config.report.output_directory / (
            _allocation_config(root).validation_pattern.format(year=year)
        )
    output_paths = [root / name for name in output_signatures if root / name != report]
    if (
        not all(path.is_file() for path in input_paths)
        or input_signatures != _file_signatures(input_paths, root)
        or not all(path.is_file() for path in output_paths)
        or not _data_outputs_match(output_signatures, output_paths, report, root)
        or str(product.relative_to(root)) not in output_signatures
    ):
        raise ValueError(f"allocation checkpoint is stale: {checkpoint.name}")
    provenance = state.get("choice_provenance", {})
    if not isinstance(provenance, dict):
        raise ValueError(f"allocation choice is stale: {checkpoint.name}")
    digest = hashlib.sha256(choice_path.read_bytes()).hexdigest()
    if (
        provenance.get("applied") is not True
        or provenance.get("file") != str(choice_path.relative_to(root))
        or provenance.get("sha256") != digest
        or provenance.get("methods_by_group") != dict(sorted(choices.items()))
    ):
        raise ValueError(f"allocation choice is stale: {checkpoint.name}")


def _render_validation_report(
    connection: duckdb.DuckDBPyConnection,
    config: JobsConfig,
    choice: dict[str, Any],
    year: int,
) -> str:
    """Render aggregate job errors, key choice and known source gaps."""
    mappings = [(group, group) for group in config.job_groups]
    mappings += [
        (f"NA5:{na5}", group)
        for na5, groups in config.na5.items()
        for group in groups
    ]
    connection.execute(
        "CREATE TEMP TABLE evaluation_groups(label VARCHAR, sector VARCHAR)"
    )
    connection.executemany("INSERT INTO evaluation_groups VALUES (?, ?)", mappings)
    connection.execute(
        "CREATE TEMP TABLE size_classes(name VARCHAR, lo DOUBLE, hi DOUBLE)"
    )
    connection.executemany(
        "INSERT INTO size_classes VALUES (?, ?, ?)",
        [
            (item.name, item.min, item.max)
            for item in config.noise_size_classes_jobs
        ],
    )
    connection.execute("""
        CREATE TEMP TABLE validation_reference AS
        WITH totals AS (
            SELECT commune, sum(jobs)::DOUBLE AS jobs
            FROM commune_controls WHERE classification = 'group' GROUP BY commune
        )
        SELECT commune, 'all jobs' AS label, jobs FROM totals
        UNION ALL
        SELECT commune, sector, jobs FROM commune_controls
        WHERE classification = 'NA5'
    """)
    connection.execute("""
        CREATE TEMP TABLE validation_predictions AS
        WITH groups AS (
            SELECT a.commune, g.label, sum(a.jobs)::DOUBLE AS jobs
            FROM parts a JOIN evaluation_groups g USING (sector)
            GROUP BY a.commune, g.label
        ), totals AS (
            SELECT commune, sum(jobs)::DOUBLE AS jobs
            FROM parts GROUP BY commune
        )
        SELECT 'selected keys' AS method, commune, label, jobs FROM groups
        UNION ALL
        SELECT 'selected keys', commune, 'all jobs', jobs FROM totals
        UNION ALL
        SELECT method, commune, 'all jobs', sum(jobs)::DOUBLE
        FROM benchmark_forecasts GROUP BY method, commune
    """)
    rows = connection.sql("""
        WITH commune_sizes AS (
            SELECT commune, sum(jobs)::DOUBLE AS jobs
            FROM commune_controls
            WHERE classification = 'group' GROUP BY commune
        ), comparisons AS (
            SELECT r.label, s.name AS size_class, m.method, r.commune,
                   r.jobs AS reference, coalesce(p.jobs, 0) AS predicted
            FROM validation_reference r
            JOIN commune_sizes z USING (commune)
            JOIN size_classes s
              ON z.jobs >= s.lo AND (s.hi IS NULL OR z.jobs < s.hi)
            JOIN (
                SELECT DISTINCT 'selected keys' AS method, label
                FROM validation_reference
                UNION
                SELECT 'all premises benchmark', 'all jobs'
                UNION
                SELECT 'individuals benchmark', 'all jobs'
            ) m USING (label)
            LEFT JOIN validation_predictions p
              ON p.method = m.method AND p.label = r.label
             AND p.commune = r.commune
        )
        SELECT label,
               CASE WHEN grouping(size_class) = 1 THEN 'overall'
                    ELSE size_class END AS size_class,
               method, count(*) AS communes,
               sum(reference) AS census_jobs, sum(predicted) AS predicted_jobs,
               0.5 * sum(abs(predicted - reference))
                   / nullif(sum(reference), 0) AS dissimilarity,
               median(abs(predicted - reference) / nullif(reference, 0))
                   AS median_absolute_relative_error
        FROM comparisons
        GROUP BY GROUPING SETS ((label, size_class, method), (label, method))
        ORDER BY label, grouping(size_class) DESC, size_class, method
    """).fetchall()
    threshold = config.report.small_count_threshold
    lines = [
        f"# Jobs validation — {year}",
        "",
        "Communes are compared with census totals. D is half the sum of absolute",
        "commune errors divided by census jobs; median absolute relative error",
        "excludes communes with zero census jobs. Commune size classes use the",
        "12-group census total. NA5 references are independent census controls.",
        f"Counts below {threshold} are suppressed; no commune-level rows "
        "are published.",
        "",
        "| Reference | Commune size | Key | Communes | Census jobs | "
        "Predicted jobs | D | Median absolute relative error |",
        "|---|---|---|---:|---:|---:|---:|---:|",
    ]
    for label, size, method, count, census, predicted, d, median in rows:
        count_text = f"<{threshold}" if count < threshold else str(count)
        census_text = f"<{threshold}" if census < threshold else f"{census:.2f}"
        predicted_text = (
            f"<{threshold}" if predicted < threshold else f"{predicted:.2f}"
        )
        d_text = "n/a" if d is None else f"{d:.2%}"
        median_text = "n/a" if median is None else f"{median:.2%}"
        lines.append(
            f"| {label} | {size} | {method} | {count_text} | {census_text} | "
            f"{predicted_text} | {d_text} | {median_text} |"
        )

    chosen = choice.get("chosen_methods", {})
    means = choice.get("mean_dissimilarity", {})
    margins = choice.get("margin_to_next", {})
    if (
        not isinstance(chosen, dict)
        or not isinstance(means, dict)
        or not isinstance(margins, dict)
        or set(chosen) != set(config.job_groups)
    ):
        raise ValueError("jobs choice file does not contain all 12 groups")
    lines += [
        "",
        "## Chosen allocation keys",
        "",
        "Mean D is the two-year value stored in the choice file. The runner-up",
        "and margin are reported without recalculating the choice.",
        "",
        "| Group | Chosen key | Mean D | Runner-up | Runner-up mean D | Margin |",
        "|---|---|---:|---|---:|---:|",
    ]
    for group in config.job_groups:
        group_means = means.get(group)
        selected = chosen[group]
        if not isinstance(group_means, dict) or selected not in group_means:
            raise ValueError(f"choice scores are missing for {group}")
        ranked = sorted(
            [
                (method, float(value))
                for method, value in group_means.items()
                if method != selected
            ],
            key=lambda item: item[1],
        )
        if not ranked or group not in margins:
            raise ValueError(f"choice runner-up is missing for {group}")
        best_mean = float(group_means[selected])
        runner_up, runner_up_mean = ranked[0]
        margin = float(margins[group])
        if (
            not all(
                math.isfinite(value)
                for value in (best_mean, runner_up_mean, margin)
            )
            or abs((runner_up_mean - best_mean) - margin) > 1e-12
        ):
            raise ValueError(f"choice margin is inconsistent for {group}")
        lines.append(
            f"| {group} | {selected} | {best_mean:.2%} | {runner_up} | "
            f"{runner_up_mean:.2%} | {margin:.2%} |"
        )
    lines += [
        "",
        "## All-jobs benchmarks",
        "",
        "The all-premises and individuals benchmarks each allocate the EPCI total",
        "of all 12 groups at once. All premises use FF professional-premises",
        "surface, falling back to individuals only where an EPCI has no usable",
        "premises surface. These benchmarks are not sector-specific keys.",
        "",
        "## Known gaps",
        "",
        "- Military sites are incompletely mapped in OSM.",
        "- Forestry and oyster farming have no dedicated allocation keys.",
        "- Some professional premises still have no usable surface.",
        "",
    ]
    return "\n".join(lines)


def _build_benchmark_forecasts(
    connection: duckdb.DuckDBPyConnection, tolerance: float
) -> None:
    """Allocate all-jobs EPCI totals to all premises and individuals keys."""
    connection.execute("""
        CREATE TEMP TABLE benchmark_weights AS
        WITH totals AS (
            SELECT epci, sum(jobs)::DOUBLE AS jobs
            FROM controls GROUP BY epci
        ), premises AS (
            SELECT epci, sum(weight)::DOUBLE AS weight
            FROM premises_all GROUP BY epci
        ), all_premises_key AS (
            SELECT 'all premises benchmark' AS method, p.epci,
                   p.commune, p.cell_id, p.weight
            FROM premises_all p JOIN premises s USING (epci)
            WHERE s.weight > 0 AND p.weight > 0
            UNION ALL
            SELECT 'all premises benchmark', p.epci, p.commune,
                   p.cell_id, p.individuals
            FROM population p JOIN totals t USING (epci)
            LEFT JOIN premises s USING (epci)
            WHERE coalesce(s.weight, 0) <= 0 AND p.individuals > 0
        )
        SELECT * FROM all_premises_key
        UNION ALL
        SELECT 'individuals benchmark', epci, commune, cell_id, individuals
        FROM population WHERE individuals > 0
    """)
    missing = connection.sql("""
        WITH totals AS (
            SELECT epci, sum(jobs)::DOUBLE AS jobs FROM controls GROUP BY epci
        ), keys AS (
            SELECT method, epci, sum(weight)::DOUBLE AS weight
            FROM benchmark_weights GROUP BY method, epci
        ), methods(method) AS (
            VALUES ('all premises benchmark'), ('individuals benchmark')
        )
        SELECT count(*) FROM totals CROSS JOIN methods
        LEFT JOIN keys USING (method, epci)
        WHERE totals.jobs > 0 AND coalesce(keys.weight, 0) <= 0
    """).fetchone()[0]
    if missing:
        raise ValueError("positive EPCI total has no benchmark key")
    connection.execute("""
        CREATE TEMP TABLE benchmark_forecasts AS
        WITH totals AS (
            SELECT epci, sum(jobs)::DOUBLE AS jobs FROM controls GROUP BY epci
        ), weights AS (
            SELECT method, epci, sum(weight)::DOUBLE AS weight
            FROM benchmark_weights GROUP BY method, epci
        )
        SELECT w.method, b.epci, b.commune,
               t.jobs * b.weight / w.weight AS jobs
        FROM benchmark_weights b JOIN weights w USING (method, epci)
        JOIN totals t USING (epci)
    """)
    errors = connection.execute(
        """
        WITH totals AS (
            SELECT epci, sum(jobs)::DOUBLE AS jobs FROM controls GROUP BY epci
        ), actual AS (
            SELECT method, epci, sum(jobs)::DOUBLE AS jobs
            FROM benchmark_forecasts GROUP BY method, epci
        ), methods(method) AS (
            VALUES ('all premises benchmark'), ('individuals benchmark')
        )
        SELECT count(*) FROM totals CROSS JOIN methods
        LEFT JOIN actual USING (method, epci)
        WHERE abs(totals.jobs - coalesce(actual.jobs, 0))
            > ? * greatest(1, abs(totals.jobs))
        """,
        [tolerance],
    ).fetchone()[0]
    if errors:
        raise ValueError("benchmark allocations do not conserve EPCI totals")


def build_jobs_outputs(
    year: int,
    root: Path = Path("."),
    *,
    national_controls: Path | None = None,
) -> Path:
    """Write restricted 200 m and 1 km jobs products and validation (7.6)."""
    root = root.resolve()
    config = load_jobs_config(root / "config" / "jobs.yaml")
    if year not in config.premises.vintages:
        raise ValueError(f"unsupported year {year}")
    origins_config = load_origins_config(root / "config" / "origins.yaml")
    public_config = _public_config(root, config)
    farm_config = _allocation_config(root)
    directory = root / config.report.output_directory
    directory.mkdir(parents=True, exist_ok=True)

    origin_directory = root / origins_config.report.output_directory
    vintage = config.premises.vintages[year]
    origins_path = origin_directory / origins_config.downscale.output_pattern.format(
        year=year
    )
    residences_path = origin_directory / (
        origins_config.report.ff_cell_communes_pattern.format(vintage=vintage)
    )
    metadata_path = origin_directory / origins_config.report.metadata_pattern.format(
        vintage=vintage
    )
    commune_controls = directory / config.report.commune_pattern.format(year=year)
    epci_controls = directory / config.report.epci_pattern.format(year=year)
    national_control_paths = (
        (
            national_controls / config.report.commune_pattern.format(year=year),
            national_controls / config.report.epci_pattern.format(year=year),
        )
        if national_controls is not None else (None, None)
    )
    national_targets_path = (
        national_allocation_targets_path(config.report, national_controls, year)
        if national_controls is not None else None
    )
    choice_path = directory / config.market.choice_file
    products = [
        directory / config.market.output_pattern.format(year=year),
        directory / public_config.output_pattern.format(year=year),
        directory / farm_config.output_pattern.format(year=year),
    ]
    allocation_groups = [config.market.groups, public_config.groups, ["AZ"]]
    flattened_groups = [
        group for product_groups in allocation_groups for group in product_groups
    ]
    if (
        len(flattened_groups) != len(set(flattened_groups))
        or set(flattened_groups) != set(config.job_groups)
    ):
        raise ValueError("allocation products must partition all configured groups")
    allocation_checkpoints = [
        directory / config.market.checkpoint_pattern.format(year=year),
        directory / public_config.checkpoint_pattern.format(year=year),
        directory / farm_config.checkpoint_pattern.format(year=year),
    ]
    allocation_stages = ["market", "public", "agriculture"]
    for product, checkpoint in zip(
        products, allocation_checkpoints, strict=True
    ):
        if not product.is_file() or not checkpoint.is_file():
            raise FileNotFoundError(product if not product.is_file() else checkpoint)
    if not choice_path.is_file():
        raise FileNotFoundError(choice_path)
    choice = json.loads(choice_path.read_text(encoding="utf-8"))
    all_choices = choice.get("chosen_methods")
    if not isinstance(all_choices, dict) or set(all_choices) != set(config.job_groups):
        raise ValueError("jobs choice file does not contain all 12 groups")
    for product, checkpoint, groups, stage in zip(
        products,
        allocation_checkpoints,
        allocation_groups,
        allocation_stages,
        strict=True,
    ):
        expected_choices = {group: all_choices[group] for group in groups}
        _check_allocation_checkpoint(
            root,
            config,
            stage,
            year,
            checkpoint,
            product,
            choice_path,
            expected_choices,
        )

    sources = load_manifest(root / "config" / "sources.yaml")
    passage_path = root / _source_path(sources, config.geography.passage_source)
    contours_path = root / _source_path(sources, config.market.contours_source)
    premises_path = directory / config.premises.all_output_pattern.format(year=year)
    inputs = [
        *products,
        *allocation_checkpoints,
        commune_controls,
        epci_controls,
        choice_path,
        premises_path,
        origins_path,
        residences_path,
        metadata_path,
        passage_path,
        contours_path,
        *(path for path in national_control_paths if path is not None),
        *([national_targets_path] if national_targets_path is not None else []),
    ]
    for path in inputs:
        if not path.is_file():
            raise FileNotFoundError(path)

    output_200m = directory / config.outputs.output_200m_pattern.format(year=year)
    output_1km = directory / config.outputs.output_1km_pattern.format(year=year)
    report = directory / config.outputs.validation_pattern.format(year=year)
    checkpoint = directory / config.outputs.checkpoint_pattern.format(year=year)
    signature = {
        "version": 2,
        "inputs": _file_signatures(inputs, root),
        "configuration": {
            "groups": config.job_groups,
            "na5": config.na5,
            "size_classes": [
                item.model_dump(mode="json")
                for item in config.noise_size_classes_jobs
            ],
            "outputs": config.outputs.model_dump(mode="json"),
            "tolerance": config.report.conservation_relative_tolerance,
            "small_count_threshold": config.report.small_count_threshold,
            "resolutions": [
                origins_config.downscale.cell_resolution_m,
                origins_config.validation.eurostat_resolution_m,
            ],
        },
    }
    written = [output_200m, output_1km, report]
    with logged_job(
        root / config.report.logs_directory,
        f"jobs_{year}_outputs",
        [str(path.relative_to(root)) for path in inputs],
        config.report.small_count_threshold,
    ) as job:
        if all(path.is_file() for path in (output_200m, output_1km, checkpoint)):
            previous = json.loads(checkpoint.read_text(encoding="utf-8"))
            if (
                previous.get("signature") == signature
                and _data_outputs_match(
                    previous.get("outputs"), [output_200m, output_1km], report, root
                )
            ):
                if not report.is_file():
                    job.warnings.append(f"Report missing: {report}")
                job.outputs = [
                    str(path.relative_to(root)) for path in (*written, checkpoint)
                ]
                return report

        connection, spill = open_restricted_connection(directory)
        try:
            register_control_views(
                connection,
                commune_controls,
                epci_controls,
                national_commune_path=national_control_paths[0],
                national_epci_path=national_control_paths[1],
                national_targets_path=national_targets_path,
                core_department=(
                    load_pilot_config(root / "config" / "pilot.yaml").department
                    if national_targets_path is not None else None
                ),
            )
            for index, product in enumerate(products):
                connection.read_parquet(str(product)).create_view(
                    f"allocation_{index}"
                )
            connection.execute("""
                CREATE TEMP TABLE parts AS
                SELECT cell_id, commune, epci, sector, jobs FROM allocation_0
                UNION ALL SELECT cell_id, commune, epci, sector, jobs FROM allocation_1
                UNION ALL SELECT cell_id, commune, epci, sector, jobs FROM allocation_2
            """)
            connection.read_parquet(str(origins_path)).create_view("origins")
            connection.read_parquet(str(residences_path)).create_view("residences")
            connection.read_parquet(str(premises_path)).create_view("premises_input")
            members_source = (
                "area_national_commune_controls"
                if national_targets_path is not None else "commune_controls"
            )
            connection.execute(f"""
                CREATE TEMP TABLE members AS
                SELECT DISTINCT commune, epci FROM {members_source}
                WHERE classification = 'group'
            """)
            inconsistent_members = connection.sql("""
                SELECT count(*) FROM (
                    SELECT commune FROM members GROUP BY commune
                    HAVING count(*) <> 1
                )
            """).fetchone()[0]
            if inconsistent_members:
                raise ValueError("commune controls have inconsistent EPCI membership")
            outside_premises = connection.sql("""
                SELECT count(*) FROM premises_input p
                ANTI JOIN members m USING (commune)
            """).fetchone()[0]
            if outside_premises:
                raise ValueError("all-premises key contains communes outside controls")

            metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
            source_year = int(metadata["cog"]["source_year"])
            member_codes = {
                row[0]
                for row in connection.sql(
                    "SELECT commune FROM members ORDER BY commune"
                ).fetchall()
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
            _insert_mapping_rows(connection, "passage", list(passage.items()))
            _centres(
                connection,
                contours_path,
                origins_config.downscale.cell_resolution_m,
            )
            split_population(
                connection, config.report.conservation_relative_tolerance
            )
            connection.execute("""
                CREATE TEMP TABLE population AS
                SELECT p.cell_id, p.commune, m.epci, p.individuals
                FROM population_all p JOIN members m USING (commune)
            """)
            connection.execute("""
                CREATE TEMP TABLE premises_all AS
                SELECT p.cell_id, p.commune, m.epci, p.weight
                FROM premises_input p JOIN members m USING (commune)
            """)
            _build_benchmark_forecasts(
                connection, config.report.conservation_relative_tolerance
            )

            aggregate_jobs(
                connection,
                list(config.job_groups),
                origins_config.downscale.cell_resolution_m,
                origins_config.validation.eurostat_resolution_m,
                config.report.conservation_relative_tolerance,
                "local_allocation_targets"
                if national_targets_path is not None else None,
            )
            report_text = _render_validation_report(connection, config, choice, year)
            for relation, output in (
                ("jobs_200m", output_200m),
                ("jobs_1km", output_1km),
            ):
                temporary = output.with_suffix(".tmp.parquet")
                try:
                    connection.sql(
                        f"SELECT * FROM {relation} ORDER BY cell_id"
                    ).write_parquet(str(temporary), compression="zstd")
                    replace_with_retry(temporary, output)
                finally:
                    temporary.unlink(missing_ok=True)
            report_temp = report.with_suffix(".tmp.md")
            report_temp.write_text(report_text, encoding="utf-8")
            replace_with_retry(report_temp, report)
            checkpoint_temp = checkpoint.with_suffix(".tmp.json")
            checkpoint_temp.write_text(
                json.dumps(
                    {
                        "signature": signature,
                        "outputs": _file_signatures([output_200m, output_1km], root),
                    },
                    indent=2,
                )
                + "\n",
                encoding="utf-8",
            )
            replace_with_retry(checkpoint_temp, checkpoint)
            job.outputs = [
                str(path.relative_to(root)) for path in (*written, checkpoint)
            ]
            job.counts["cells_200m"] = int(
                connection.sql("SELECT count(*) FROM jobs_200m").fetchone()[0]
            )
            job.counts["cells_1km"] = int(
                connection.sql("SELECT count(*) FROM jobs_1km").fetchone()[0]
            )
        finally:
            connection.close()
            spill.cleanup()
    return report


def main(argv: list[str] | None = None) -> int:
    """Run the section-7.6 products and final validation for one year."""
    parser = argparse.ArgumentParser(description="Build final jobs outputs")
    parser.add_argument("--year", type=int, required=True)
    parser.add_argument("--root", type=Path, default=Path("."))
    parser.add_argument("--national-controls", type=Path)
    args = parser.parse_args(argv)
    report = build_jobs_outputs(
        args.year, args.root, national_controls=args.national_controls
    )
    print(f"Validation: {report}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
