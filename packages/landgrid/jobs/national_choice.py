"""National jobs key choice from core-commune comparisons (section 7.2)."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from collections import defaultdict
from pathlib import Path
from typing import Any

import duckdb
import pyarrow as pa
from common.areas import area_root, metropolitan_departments, resolve_area
from common.fileio import replace_with_retry

from landgrid.jobs.agriculture import FARM_METHODS, _allocation_config
from landgrid.jobs.allocate import (
    PUBLIC_METHODS,
    _choice_payload,
    _market_choice_payload,
    _public_config,
    _stage_config_signature,
)
from landgrid.jobs.controls import load_jobs_config

_CORE_PARTS = "_national_core_parts"
def aggregate_core_scores(
    area_parts: list[dict[str, Any]],
) -> dict[int, dict[str, dict[str, float]]]:
    """Combine absolute commune errors once per core commune, then compute D."""
    totals: dict[tuple[int, str, str], list[float]] = defaultdict(
        lambda: [0.0, 0.0]
    )
    seen: set[tuple[int, str, str, str]] = set()
    for area in area_parts:
        department = area["department"]
        year = int(area["year"])
        if department not in metropolitan_departments():
            raise ValueError(f"unknown core département: {department}")
        for part in area["parts"]:
            commune = part["commune"]
            if not isinstance(commune, str) or not commune.startswith(department):
                raise ValueError(
                    f"commune {commune!r} is not owned by département {department}"
                )
            group = part["group"]
            method = part["method"]
            error = float(part["absolute_error"])
            jobs = float(part["jobs"])
            if (
                not group or not method or not math.isfinite(error)
                or not math.isfinite(jobs) or error < 0 or jobs < 0
            ):
                raise ValueError("invalid national key score part")
            key = (year, group, method, commune)
            if key in seen:
                raise ValueError(f"duplicate core commune score part: {key}")
            seen.add(key)
            total = totals[(year, group, method)]
            total[0] += error
            total[1] += jobs

    scores: dict[int, dict[str, dict[str, float]]] = {}
    for (year, group, method), (error, jobs) in sorted(totals.items()):
        if jobs <= 0:
            raise ValueError(f"national score has no jobs for {year}/{group}")
        scores.setdefault(year, {}).setdefault(group, {})[method] = (
            0.5 * error / jobs
        )
    return scores


def _dedupe_control_tables(
    connection: duckdb.DuckDBPyConnection, tolerance: float
) -> None:
    """Create unique national commune/EPCI controls from overlapping area copies."""
    invalid_duplicates = connection.execute("""
        SELECT count(*) FROM (
            SELECT commune, epci, classification, sector
            FROM area_commune_controls
            GROUP BY ALL
            HAVING max(jobs) - min(jobs) >
                   ? * greatest(1, abs(max(jobs)))
        )
    """, [tolerance]).fetchone()[0]
    ambiguous_communes = connection.sql("""
        SELECT count(*) FROM (
            SELECT commune FROM area_commune_controls
            GROUP BY commune HAVING count(DISTINCT epci) <> 1
        )
    """).fetchone()[0]
    invalid_epci_duplicates = connection.execute("""
        SELECT count(*) FROM (
            SELECT epci, classification, sector
            FROM area_epci_controls
            GROUP BY ALL
            HAVING max(jobs) - min(jobs) >
                   ? * greatest(1, abs(max(jobs)))
        )
    """, [tolerance]).fetchone()[0]
    if invalid_duplicates or ambiguous_communes or invalid_epci_duplicates:
        raise ValueError(
            "area job controls disagree across overlapping EPCI members"
        )
    connection.execute("""
        CREATE OR REPLACE TEMP TABLE national_commune_controls AS
        SELECT commune, epci, classification, sector, any_value(jobs) jobs
        FROM area_commune_controls
        GROUP BY commune, epci, classification, sector
    """)
    connection.execute("""
        CREATE OR REPLACE TEMP TABLE national_epci_controls AS
        SELECT epci, classification, sector, any_value(jobs) jobs
        FROM area_epci_controls
        GROUP BY epci, classification, sector
    """)
    conservation_errors = connection.execute("""
        SELECT count(*) FROM national_epci_controls e
        LEFT JOIN (
            SELECT epci, classification, sector, sum(jobs) jobs
            FROM national_commune_controls GROUP BY ALL
        ) c USING (epci, classification, sector)
        WHERE abs(e.jobs - coalesce(c.jobs, 0)) >
              ? * greatest(1, abs(e.jobs))
    """, [tolerance]).fetchone()[0]
    unexpected_commune_groups = connection.sql("""
        SELECT count(*) FROM (
            SELECT epci, classification, sector FROM national_commune_controls
            ANTI JOIN national_epci_controls USING (epci, classification, sector)
        )
    """).fetchone()[0]
    if conservation_errors or unexpected_commune_groups:
        raise ValueError("national commune controls do not conserve EPCI totals")


def _read_score(path: Path, department: str) -> dict[str, Any]:
    if not path.is_file():
        raise FileNotFoundError(f"missing core key comparison: {path}")
    payload = json.loads(path.read_text(encoding="utf-8"))
    parts = payload.get(_CORE_PARTS)
    if not isinstance(parts, list) or not parts:
        raise ValueError(f"comparison lacks core-commune score parts: {path}")
    return {"department": department, "parts": parts}


def build_national_controls(root: Path = Path(".")) -> Path:
    """Deduplicate area census controls into one conserved national control set."""
    root = root.resolve()
    config = load_jobs_config(root / "config" / "jobs.yaml")
    output_dir = root / config.report.national_directory
    output_dir.mkdir(parents=True, exist_ok=True)
    area_roots = [
        area_root(resolve_area(f"d{code}", root), root)
        for code in metropolitan_departments()
    ]
    tolerance = config.report.conservation_relative_tolerance
    for year in sorted(config.premises.vintages):
        area_directory = config.report.output_directory
        commune_paths = [
            area / area_directory / config.report.commune_pattern.format(year=year)
            for area in area_roots
        ]
        epci_paths = [
            area / area_directory / config.report.epci_pattern.format(year=year)
            for area in area_roots
        ]
        missing = [path for path in (*commune_paths, *epci_paths) if not path.is_file()]
        if missing:
            raise FileNotFoundError(f"national controls input missing: {missing[0]}")

        connection = duckdb.connect()
        try:
            connection.read_parquet([str(path) for path in commune_paths]).create_view(
                "area_commune_controls"
            )
            connection.read_parquet([str(path) for path in epci_paths]).create_view(
                "area_epci_controls"
            )
            _dedupe_control_tables(connection, tolerance)

            paths = (
                output_dir / config.report.commune_pattern.format(year=year),
                output_dir / config.report.epci_pattern.format(year=year),
            )
            for table, path in zip(
                ("national_commune_controls", "national_epci_controls"),
                paths,
                strict=True,
            ):
                temporary = path.with_suffix(".tmp.parquet")
                try:
                    connection.execute(
                        f"COPY (SELECT * FROM {table} ORDER BY ALL) "
                        f"TO '{temporary.as_posix()}' "
                        "(FORMAT PARQUET, COMPRESSION ZSTD)"
                    )
                    replace_with_retry(temporary, path)
                finally:
                    temporary.unlink(missing_ok=True)
        finally:
            connection.close()
    return output_dir


def build_national_allocation_targets(root: Path = Path(".")) -> list[Path]:
    """Write one chosen-key EPCI-to-commune allocation for each census year."""
    root = root.resolve()
    config = load_jobs_config(root / "config" / "jobs.yaml")
    choice_path = root / config.report.national_directory / config.market.choice_file
    choice = json.loads(choice_path.read_text(encoding="utf-8"))
    if choice.get("national_fit_version") == 1:
        from landgrid.jobs.national_keys import write_raw_targets

        return write_raw_targets(root)
    selected = choice.get("chosen_methods")
    if not isinstance(selected, dict) or set(selected) != set(config.job_groups):
        raise ValueError("national choice is missing one or more job groups")
    public_groups = set(_public_config(root, config).groups)
    control_dir = root / config.report.national_directory
    tolerance = config.report.conservation_relative_tolerance
    output_paths = []
    departments = metropolitan_departments()
    for year in sorted(config.premises.vintages):
        targets = []
        for department in departments:
            area_name = f"d{department}"
            area = area_root(resolve_area(area_name, root), root)
            for group in config.job_groups:
                category = (
                    "agriculture" if group == "AZ"
                    else "public" if group in public_groups
                    else "market"
                )
                pattern = (
                    _allocation_config(root).scores_pattern
                    if category == "agriculture"
                    else _public_config(root, config).scores_pattern
                    if category == "public"
                    else config.market.scores_pattern
                )
                relative = str(
                    (area / config.report.output_directory / pattern.format(year=year))
                    .relative_to(area)
                )
                expected_hash = (
                    choice.get("area_score_files", {})
                    .get(area_name, {}).get(category, {}).get(relative)
                )
                score_path = area / relative
                if not score_path.is_file():
                    raise FileNotFoundError(score_path)
                if (
                    expected_hash is None
                    or hashlib.sha256(score_path.read_bytes()).hexdigest()
                    != expected_hash
                ):
                    raise ValueError(f"national key comparison changed: {score_path}")
                parts = json.loads(
                    score_path.read_text(encoding="utf-8")
                ).get(_CORE_PARTS)
                method = selected[group]
                matching = [
                    part for part in parts or ()
                    if part.get("group") == group and part.get("method") == method
                ]
                if not matching:
                    raise ValueError(
                        f"missing chosen-key targets for {year}/{area_name}/{group}"
                    )
                for part in matching:
                    target = float(part["predicted_jobs"])
                    if not math.isfinite(target) or target < 0:
                        raise ValueError("invalid national commune allocation target")
                    targets.append({
                        "year": year,
                        "commune": part["commune"],
                        "epci": part["epci"],
                        "sector": group,
                        "method": method,
                        "jobs": target,
                    })

        connection = duckdb.connect()
        try:
            connection.register("_national_targets", pa.Table.from_pylist(targets))
            connection.execute("""
                CREATE TEMP TABLE targets AS
                SELECT year::INTEGER AS "year", commune::VARCHAR AS commune,
                       epci::VARCHAR AS epci, sector::VARCHAR AS sector,
                       method::VARCHAR AS "method", jobs::DOUBLE AS jobs
                FROM _national_targets
            """)
            duplicates = connection.sql("""
                SELECT count(*) FROM (
                    SELECT commune, sector FROM targets
                    GROUP BY ALL HAVING count(*) <> 1
                )
            """).fetchone()[0]
            epci_path = control_dir / config.report.epci_pattern.format(year=year)
            if not epci_path.is_file():
                raise FileNotFoundError(epci_path)
            commune_path = control_dir / config.report.commune_pattern.format(year=year)
            if not commune_path.is_file():
                raise FileNotFoundError(commune_path)
            connection.read_parquet(str(commune_path)).filter(
                "classification = 'group'"
            ).project("commune, epci, sector").create_view("commune_controls")
            connection.read_parquet(str(epci_path)).filter(
                "classification = 'group'"
            ).project("epci, sector, jobs").create_view("epci_controls")
            missing_communes = connection.sql("""
                SELECT count(*) FROM (
                    SELECT commune, epci, sector FROM commune_controls
                    ANTI JOIN targets USING (commune, epci, sector)
                    UNION ALL
                    SELECT commune, epci, sector FROM targets
                    ANTI JOIN commune_controls USING (commune, epci, sector)
                )
            """).fetchone()[0]
            errors = connection.execute("""
                SELECT count(*) FROM epci_controls e
                FULL OUTER JOIN (
                    SELECT epci, sector, sum(jobs) jobs
                    FROM targets GROUP BY epci, sector
                ) t USING (epci, sector)
                WHERE e.epci IS NULL OR t.epci IS NULL
                   OR abs(e.jobs - t.jobs) > ? * greatest(1, abs(e.jobs))
            """, [tolerance]).fetchone()[0]
            if duplicates or missing_communes or errors:
                raise ValueError(
                    "national commune targets do not conserve EPCI controls"
                )
            output = control_dir / config.report.allocation_targets_pattern.format(
                year=year
            )
            output.parent.mkdir(parents=True, exist_ok=True)
            temporary = output.with_suffix(".tmp.parquet")
            try:
                connection.execute(
                    f"COPY (SELECT * FROM targets ORDER BY epci, sector, commune) "
                    f"TO '{temporary.as_posix()}' "
                    "(FORMAT PARQUET, COMPRESSION ZSTD)"
                )
                replace_with_retry(temporary, output)
            finally:
                temporary.unlink(missing_ok=True)
            output_paths.append(output)
        finally:
            connection.close()
    return output_paths


def _merge_choice(
    root: Path,
    years: list[int],
    scores: dict[int, dict[str, dict[str, float]]],
    input_hashes: dict[str, dict[str, str]],
    area_score_hashes: dict[str, dict[str, dict[str, str]]],
    area_config_signatures: dict[str, dict[str, dict[str, str]]],
) -> tuple[dict[str, Any], dict[str, str]]:
    config = load_jobs_config(root / "config" / "jobs.yaml")
    annual_market = [scores[year] for year in years]
    payload = _market_choice_payload(annual_market, config.market.groups)
    settings = json.loads(
        (root / "config" / "jobs_public.yaml").read_text(encoding="utf-8")
    )
    public_groups = settings["groups"]
    public_scores = {
        group: {
            method: [scores[year][group][method] for year in years]
            for method in PUBLIC_METHODS
        }
        for group in public_groups
    }
    public_choice = _choice_payload(public_scores, PUBLIC_METHODS)
    agriculture_scores = {
        "AZ": {
            method: [scores[year]["AZ"][method] for year in years]
            for method in FARM_METHODS
        }
    }
    agriculture_choice = _choice_payload(agriculture_scores, FARM_METHODS)
    for field in (
        "chosen_methods", "dissimilarity", "mean_dissimilarity", "margin_to_next"
    ):
        payload[field].update(public_choice[field])
        payload[field]["AZ"] = agriculture_choice[field]["AZ"]
    payload["years"] = years
    payload["scope"] = "national_core_communes"
    payload["area_score_sha256"] = input_hashes
    payload["area_score_files"] = area_score_hashes
    payload["area_config_signatures"] = area_config_signatures
    return payload, public_groups


def build_national_choice(root: Path = Path(".")) -> tuple[Path, Path]:
    """Choose one national key per group and write the Gironde comparison first."""
    root = root.resolve()
    config = load_jobs_config(root / "config" / "jobs.yaml")
    first = area_root(resolve_area(f"d{metropolitan_departments()[0]}", root), root)
    first_input = first / config.report.output_directory / (
        config.report.national_inputs_pattern.format(year=min(config.premises.vintages))
    )
    if first_input.is_file():
        from landgrid.jobs.national_keys import build_raw_choice

        return build_raw_choice(root)
    years = sorted(config.premises.vintages)
    directory = root / config.report.output_directory
    areas = [f"d{code}" for code in metropolitan_departments()]
    area_parts: list[dict[str, Any]] = []
    input_hashes: dict[str, dict[str, str]] = {}
    area_score_hashes: dict[str, dict[str, dict[str, str]]] = {}
    area_config_signatures: dict[str, dict[str, dict[str, str]]] = {}
    public_settings = _public_config(root, config)
    agriculture_settings = _allocation_config(root)
    for area_name in areas:
        spec = resolve_area(area_name, root)
        area_root_path = area_root(spec, root)
        area_directory = area_root_path / config.report.output_directory
        input_hashes[area_name] = {}
        area_score_hashes[area_name] = {
            "market": {},
            "public": {},
            "agriculture": {},
        }
        area_config = load_jobs_config(area_root_path / "config" / "jobs.yaml")
        area_config_signatures[area_name] = {
            "public": {
                str(year): _stage_config_signature(
                    area_root_path, area_config, "public", year
                )
                for year in years
            },
            "agriculture": {
                str(year): _stage_config_signature(
                    area_root_path, area_config, "agriculture", year
                )
                for year in years
            },
        }
        for year in years:
            for category, pattern in (
                ("market", config.market.scores_pattern),
                ("public", public_settings.scores_pattern),
                ("agriculture", agriculture_settings.scores_pattern),
            ):
                path = area_directory / pattern.format(year=year)
                score = _read_score(path, spec.department)
                score["year"] = year
                area_parts.append(score)
                digest = hashlib.sha256(path.read_bytes()).hexdigest()
                relative = str(path.relative_to(area_root_path))
                input_hashes[area_name][f"{year}_{category}"] = digest
                area_score_hashes[area_name][category][relative] = digest

    scores = aggregate_core_scores(area_parts)
    missing_years = set(years) - scores.keys()
    if missing_years:
        raise ValueError(
            f"national comparison is missing years: {sorted(missing_years)}"
        )
    payload, public_groups = _merge_choice(
        root, years, scores, input_hashes, area_score_hashes,
        area_config_signatures,
    )
    output = root / config.report.national_directory / config.market.choice_file
    output.parent.mkdir(parents=True, exist_ok=True)
    reference = output if output.is_file() else directory / config.market.choice_file
    previous = (
        json.loads(reference.read_text(encoding="utf-8")) if reference.is_file() else {}
    )
    gironde = previous.get("gironde_choice", previous.get("chosen_methods"))
    if not isinstance(gironde, dict) or set(gironde) != set(config.job_groups):
        raise ValueError("Gironde choice is missing or incomplete")
    payload["gironde_choice"] = gironde
    for category, pattern, field in (
        ("market", config.market.scores_pattern, "score_sha256"),
        ("public", public_settings.scores_pattern, "public_score_sha256"),
        ("agriculture", agriculture_settings.scores_pattern,
         "agriculture_score_sha256"),
    ):
        payload[field] = {
            str((directory / pattern.format(year=year)).relative_to(root)):
            hashlib.sha256(
                (directory / pattern.format(year=year)).read_bytes()
            ).hexdigest()
            for year in years
        }
    payload["public_config_signatures"] = {
        str(year): _stage_config_signature(root, config, "public", year)
        for year in years
    }
    payload["agriculture_config_signatures"] = {
        str(year): _stage_config_signature(root, config, "agriculture", year)
        for year in years
    }
    lines = [
        "# National jobs key choice",
        "",
        "Choice minimizes the mean of the 2021 and 2023 commune dissimilarities,",
        "with every core commune included once. Values below are not rounded",
        "until display; D is half the absolute error divided by observed jobs.",
        "",
        "| Group | National key | Gironde key | National mean D | Runner-up | Margin |",
        "|---|---|---|---:|---|---:|",
    ]
    for group in sorted(config.job_groups):
        means = payload["mean_dissimilarity"][group]
        ranked = sorted(means, key=means.get)
        key = payload["chosen_methods"][group]
        next_key = ranked[1]
        lines.append(
            f"| {group} | {key} | {gironde[group]} | {means[key]:.2%} | "
            f"{next_key} ({means[next_key]:.2%}) | "
            f"{payload['margin_to_next'][group]:.2%} |"
        )
    lines += [
        "",
        f"Compared years: {', '.join(map(str, years))}.",
        f"Core departments: {len(areas)}. Score files: "
        f"{sum(map(len, input_hashes.values()))}.",
        "",
    ]
    report = root / config.report.national_choice_report
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text("\n".join(lines), encoding="utf-8")
    temporary = output.with_suffix(".tmp.json")
    try:
        temporary.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n",
                             encoding="utf-8")
        replace_with_retry(temporary, output)
    finally:
        temporary.unlink(missing_ok=True)
    return output, report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("."))
    args = parser.parse_args(argv)
    choice, report = build_national_choice(args.root)
    print(f"National choice: {choice}")
    print(f"Report: {report}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
