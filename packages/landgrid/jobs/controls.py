"""Build jobs workplace control totals for section 7.2."""

from __future__ import annotations

import argparse
import json
import tempfile
import zipfile
from pathlib import Path
from typing import Any

import duckdb
import yaml
from acquire.manifest import load_manifest
from common.duckdb_io import open_connection
from pydantic import BaseModel, ConfigDict, Field


class SizeClass(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1)
    min: int = Field(ge=0)
    max: int | None = Field(default=None, ge=0)


class JobsConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    job_groups: dict[str, list[str]]
    na5: dict[str, list[str]]
    reference_na5_department_totals: dict[int, float]
    noise_size_classes_jobs: list[SizeClass]


def load_jobs_config(path: str | Path = "config/jobs.yaml") -> JobsConfig:
    """Load and validate jobs classifications and report settings."""
    with Path(path).open(encoding="utf-8") as stream:
        return JobsConfig.model_validate(yaml.safe_load(stream))


def map_commune_codes(
    codes: list[str] | set[str],
    passage: dict[str, str],
) -> dict[str, str]:
    """Map source commune codes through a one-to-one year passage."""
    return {code: passage.get(code, code) for code in codes}


def na38_to_group(code: str, mapping: dict[str, str]) -> str:
    """Map one NA38 code to one approved 12-group code."""
    normalized = str(code).strip().upper()
    try:
        return mapping[normalized]
    except KeyError as error:
        raise ValueError(f"unknown NA38 code: {normalized}") from error


def aggregate_epci(
    connection: duckdb.DuckDBPyConnection,
    commune_table: str,
) -> list[tuple[str, float]]:
    """Aggregate commune jobs to EPCI, retaining members outside the department."""
    return connection.execute(
        f"""
        SELECT epci, sum(jobs)::DOUBLE
        FROM {commune_table}
        GROUP BY epci
        ORDER BY epci
        """
    ).fetchall()


def _source_path(sources: list[Any], source_id: str) -> Path:
    matches = [source for source in sources if source.id == source_id]
    if len(matches) != 1:
        raise ValueError(f"manifest must contain exactly one source {source_id}")
    return Path(matches[0].local_path)


def _extract_zip_member(zip_path: Path, suffix: str, directory: Path) -> Path:
    with zipfile.ZipFile(zip_path) as archive:
        matches = [name for name in archive.namelist() if name.endswith(suffix)]
        if len(matches) != 1:
            raise ValueError(f"{zip_path} must contain exactly one {suffix}")
        return Path(archive.extract(matches[0], directory))


def _build_na38_mapping(config: JobsConfig) -> dict[str, str]:
    mapping: dict[str, str] = {}
    for group, codes in config.job_groups.items():
        for code in codes:
            if code in mapping and mapping[code] != group:
                raise ValueError(f"NA38 code {code} maps to two groups")
            mapping[code] = group
    return mapping


def _excel_column(number: int) -> str:
    letters = ""
    while number:
        number, remainder = divmod(number - 1, 26)
        letters = chr(65 + remainder) + letters
    return letters


def _read_passage(zip_path: Path, year: int) -> dict[str, str]:
    """Read source-year commune codes and map them to 2026."""
    with tempfile.TemporaryDirectory(prefix="jobs_passage_") as temp_name:
        with zipfile.ZipFile(zip_path) as archive:
            workbooks = [
                name for name in archive.namelist()
                if name.lower().endswith(".xlsx")
            ]
            if len(workbooks) != 1:
                raise ValueError("COG passage archive must contain one workbook")
            workbook = Path(archive.extract(workbooks[0], temp_name))

        connection = open_connection()
        try:
            connection.execute("LOAD excel")
            source_col = 2 + 2 * (year - 2003)
            target_col = 2 + 2 * (2026 - 2003)
            source_index = source_col - 1
            target_index = target_col - 1
            source_name = f"column{source_index}"
            target_name = f"column{target_index}"
            last_column = _excel_column(target_col)
            rows = connection.execute(
                f"""
                SELECT CAST({source_name} AS VARCHAR),
                       CAST({target_name} AS VARCHAR)
                FROM read_xlsx(
                    ?,
                    sheet='COM',
                    all_varchar=true,
                    range='A7:{last_column}100000'
                )
                """,
                [str(workbook)],
            ).fetchall()
        finally:
            connection.close()

    passage: dict[str, str] = {}
    for source, target in rows:
        if source is not None and target is not None:
            source_code = str(source).strip()
            target_code = str(target).strip()
            if source_code and target_code:
                passage[source_code] = target_code
    return passage


def _read_epci_members(
    zip_path: Path,
    department: str,
) -> dict[str, str]:
    """Map 2026 communes to EPCI for EPCIs containing the department."""
    with tempfile.TemporaryDirectory(prefix="jobs_epci_") as temp_name:
        with zipfile.ZipFile(zip_path) as archive:
            workbooks = [
                name for name in archive.namelist()
                if name.lower().endswith(".xlsx")
            ]
            if len(workbooks) != 1:
                raise ValueError("EPCI archive must contain one workbook")
            workbook = Path(archive.extract(workbooks[0], temp_name))

        connection = open_connection()
        try:
            connection.execute("LOAD excel")
            rows = connection.execute(
                """
                SELECT CAST(column0 AS VARCHAR),
                       CAST(column2 AS VARCHAR),
                       CAST(column4 AS VARCHAR)
                FROM read_xlsx(
                    ?,
                    sheet='Composition_communale',
                    all_varchar=true,
                    range='A7:F100000'
                )
                """,
                [str(workbook)],
            ).fetchall()
        finally:
            connection.close()

    selected_epcis = {
        str(epci).strip()
        for commune, epci, dep in rows
        if commune is not None
        and epci is not None
        and dep is not None
        and str(dep).strip() == department
    }
    members: dict[str, str] = {}
    for commune, epci, dep in rows:
        if commune is not None and epci is not None:
            epci_code = str(epci).strip()
            commune_code = str(commune).strip()
            if epci_code in selected_epcis:
                members[commune_code] = epci_code
    return members


def _read_2021_na38(
    connection: duckdb.DuckDBPyConnection,
    zip_path: Path,
    temporary_directory: Path,
) -> list[tuple[str, str, float]]:
    csv_path = _extract_zip_member(zip_path, "TD_EMP2_2021.csv", temporary_directory)
    return connection.execute(
        """
        SELECT TRIM(CAST(CODGEO AS VARCHAR)) AS commune,
               upper(TRIM(CAST(NA38 AS VARCHAR))) AS sector,
               sum(CAST(NB AS DOUBLE)) AS jobs
        FROM read_csv_auto(?, delim=';', header=true,
                           encoding='Windows-1252', all_varchar=true)
        WHERE TRIM(CAST(NIVGEO AS VARCHAR)) = 'COM'
          AND upper(TRIM(CAST(SEXE AS VARCHAR))) = '_T'
          AND upper(TRIM(CAST(STATR AS VARCHAR))) = '_T'
          AND upper(TRIM(CAST(NA38 AS VARCHAR))) <> '_T'
        GROUP BY commune, sector
        """,
        [str(csv_path)],
    ).fetchall()


def _read_na38(
    connection: duckdb.DuckDBPyConnection,
    year: int,
    root: Path,
    sources: list[Any],
    temporary_directory: Path,
) -> list[tuple[str, str, float]]:
    if year == 2021:
        zip_path = root / _source_path(sources, "emp-2021-td-emp2")
        return _read_2021_na38(connection, zip_path, temporary_directory)

    parquet_path = root / _source_path(sources, "emp-2023-empformactivity")
    return connection.execute(
        """
        SELECT TRIM(CAST(GEO AS VARCHAR)) AS commune,
               upper(TRIM(CAST(EMP_ACTIVITY AS VARCHAR))) AS sector,
               sum(OBS_VALUE)::DOUBLE AS jobs
        FROM read_parquet(?)
        WHERE GEO_OBJECT = 'COM'
          AND SEX = '_T'
          AND EMPFORM = '_T'
          AND EMPSTA_ENQ = '1'
          AND RP_MEASURE = 'NBEMP'
          AND EMP_ACTIVITY <> '_T'
        GROUP BY commune, sector
        """,
        [str(parquet_path)],
    ).fetchall()


def _read_na5(
    connection: duckdb.DuckDBPyConnection,
    year: int,
    root: Path,
    sources: list[Any],
    temporary_directory: Path,
) -> list[tuple[str, str, float]]:
    if year == 2021:
        zip_path = root / _source_path(sources, "emp-2021-td-emp3")
        csv_path = _extract_zip_member(
            zip_path, "TD_EMP3_2021.csv", temporary_directory
        )
        return connection.execute(
            """
            SELECT TRIM(CAST(CODGEO AS VARCHAR)) AS commune,
                   upper(TRIM(CAST(NA5 AS VARCHAR))) AS sector,
                   sum(CAST(NB AS DOUBLE)) AS jobs
            FROM read_csv_auto(?, delim=';', header=true,
                               encoding='Windows-1252', all_varchar=true)
            WHERE TRIM(CAST(NIVGEO AS VARCHAR)) = 'COM'
              AND upper(TRIM(CAST(SEXE AS VARCHAR))) = '_T'
              AND upper(TRIM(CAST(NA5 AS VARCHAR))) <> '_T'
            GROUP BY commune, sector
            """,
            [str(csv_path)],
        ).fetchall()

    parquet_path = root / _source_path(sources, "emp-2023-pcsactivity")
    return connection.execute(
        """
        SELECT TRIM(CAST(GEO AS VARCHAR)) AS commune,
               upper(TRIM(CAST(EMP_ACTIVITY AS VARCHAR))) AS sector,
               sum(OBS_VALUE)::DOUBLE AS jobs
        FROM read_parquet(?)
        WHERE GEO_OBJECT = 'COM'
          AND SEX = '_T'
          AND PCS = '_T'
          AND EMPSTA_ENQ = '1'
          AND RP_MEASURE = 'NBEMP'
          AND EMP_ACTIVITY <> '_T'
        GROUP BY commune, sector
        """,
        [str(parquet_path)],
    ).fetchall()


def _sum_by_key(rows: list[tuple[str, str, float]], key_index: int) -> dict[str, float]:
    totals: dict[str, float] = {}
    for row in rows:
        key = row[key_index]
        totals[key] = totals.get(key, 0.0) + float(row[-1])
    return totals


def build_controls(
    year: int,
    root: Path = Path("."),
) -> dict[str, Any]:
    """Build commune and EPCI employment controls for one census year."""
    if year not in (2021, 2023):
        raise ValueError("year must be 2021 or 2023")

    root = root.resolve()
    config = load_jobs_config(root / "config/jobs.yaml")
    sources = load_manifest(root / "config/sources.yaml")
    na38_mapping = _build_na38_mapping(config)

    with (root / "config/pilot.yaml").open(encoding="utf-8") as stream:
        department = str(yaml.safe_load(stream)["department"])

    epci_path = root / _source_path(sources, "cog-epci-2026")
    passage_path = root / _source_path(sources, "cog-passage-annuelle-2026")
    commune_to_epci = _read_epci_members(epci_path, department)
    passage = _read_passage(passage_path, year)

    output_directory = root / "data/interim"
    output_directory.mkdir(parents=True, exist_ok=True)
    commune_output = output_directory / f"jobs_controls_{year}_commune.parquet"
    epci_output = output_directory / f"jobs_controls_{year}_epci.parquet"
    summary_output = output_directory / f"jobs_controls_{year}_summary.json"

    connection = open_connection()
    try:
        with tempfile.TemporaryDirectory(
            prefix="jobs_controls_", dir=output_directory
        ) as temp_name:
            temporary_directory = Path(temp_name)
            na38_rows = _read_na38(
                connection, year, root, sources, temporary_directory
            )
            na5_rows = _read_na5(
                connection, year, root, sources, temporary_directory
            )

        native_communes = {str(row[0]).strip() for row in na38_rows}
        unmapped_communes: set[str] = set()
        commune_group_rows: list[tuple[str, str, str, float]] = []
        commune_na5_rows: list[tuple[str, str, str, float]] = []
        commune_na38_totals: dict[str, float] = {}
        group_totals: dict[str, float] = {}

        for native_commune, sector, jobs in na38_rows:
            commune = passage.get(native_commune, native_commune)
            if commune not in commune_to_epci:
                unmapped_communes.add(native_commune)
                continue
            try:
                group = na38_to_group(sector, na38_mapping)
            except ValueError:
                continue
            jobs_value = float(jobs)
            commune_group_rows.append(
                (commune, commune_to_epci[commune], group, jobs_value)
            )
            commune_na38_totals[commune] = (
                commune_na38_totals.get(commune, 0.0) + jobs_value
            )
            group_totals[group] = group_totals.get(group, 0.0) + jobs_value

        for native_commune, sector, jobs in na5_rows:
            commune = passage.get(native_commune, native_commune)
            if commune in commune_to_epci:
                commune_na5_rows.append(
                    (
                        commune,
                        commune_to_epci[commune],
                        sector,
                        float(jobs),
                    )
                )

        if not commune_group_rows:
            raise ValueError("no commune jobs could be mapped to selected 2026 EPCIs")

        connection.execute(
            "CREATE TEMP TABLE commune_groups "
            "(commune VARCHAR, epci VARCHAR, sector VARCHAR, jobs DOUBLE)"
        )
        connection.executemany(
            "INSERT INTO commune_groups VALUES (?, ?, ?, ?)",
            commune_group_rows,
        )
        connection.execute("""
            CREATE TEMP TABLE commune_groups_12 AS
            SELECT commune, epci, sector, sum(jobs)::DOUBLE AS jobs
            FROM commune_groups
            GROUP BY commune, epci, sector
        """)
        connection.execute(
            "CREATE TEMP TABLE commune_na5 "
            "(commune VARCHAR, epci VARCHAR, sector VARCHAR, jobs DOUBLE)"
        )
        connection.executemany(
            "INSERT INTO commune_na5 VALUES (?, ?, ?, ?)",
            commune_na5_rows,
        )

        connection.execute(
            f"""
            COPY (
                SELECT commune, sector, sum(jobs)::DOUBLE AS jobs
                FROM commune_groups_12
                GROUP BY commune, sector
                UNION ALL
                SELECT commune, ('NA5:' || sector) AS sector,
                       sum(jobs)::DOUBLE AS jobs
                FROM commune_na5
                GROUP BY commune, sector
            ) TO '{commune_output.as_posix()}' (FORMAT PARQUET)
            """
        )

        connection.execute(
            f"""
            COPY (
                SELECT epci, sector, sum(jobs)::DOUBLE AS jobs
                FROM commune_groups_12
                GROUP BY epci, sector
                UNION ALL
                SELECT epci, ('NA5:' || sector) AS sector,
                       sum(jobs)::DOUBLE AS jobs
                FROM commune_na5
                GROUP BY epci, sector
            ) TO '{epci_output.as_posix()}' (FORMAT PARQUET)
            """
        )

        na38_total = sum(float(row[2]) for row in na38_rows)
        group_total = sum(group_totals.values())
        na5_total = sum(float(row[2]) for row in na5_rows)
        tolerance = 1e-6

        department_na5 = sum(
            float(jobs)
            for native_commune, sector, jobs in na5_rows
            if str(native_commune).startswith(department)
        )
        reference = float(
            config.reference_na5_department_totals[year]
        )
        department_na5_matches_reference = abs(department_na5 - reference) <= tolerance

        epci_below_50 = connection.execute(
            """
            SELECT count(*) FROM (
                SELECT epci, sector
                FROM commune_groups_12
                GROUP BY epci, sector
                HAVING sum(jobs) < 50
            )
            """
        ).fetchone()[0]

        noise: dict[str, dict[str, int | float]] = {}
        commune_job_totals = connection.execute(
            "SELECT commune, sum(jobs)::DOUBLE FROM commune_groups_12 "
            "GROUP BY commune"
        ).fetchall()
        connection.execute(
            "CREATE TEMP TABLE noise_cells AS "
            "SELECT c.commune, g.sector, "
            "coalesce(sum(v.jobs), 0)::DOUBLE AS jobs "
            "FROM (SELECT DISTINCT commune FROM commune_groups_12) c "
            "CROSS JOIN (SELECT DISTINCT sector FROM commune_groups_12) g "
            "LEFT JOIN commune_groups_12 v "
            "  ON v.commune = c.commune AND v.sector = g.sector "
            "GROUP BY c.commune, g.sector"
        )
        for size_class in config.noise_size_classes_jobs:
            commune_codes = [
                commune for commune, jobs in commune_job_totals
                if jobs >= size_class.min
                and (size_class.max is None or jobs <= size_class.max)
            ]
            if not commune_codes:
                noise[size_class.name] = {
                    "commune_count": 0,
                    "zero_share": 0.0,
                    "below_5_share": 0.0,
                }
                continue
            placeholders = ",".join(["?"] * len(commune_codes))
            values = connection.execute(
                f"""
                SELECT
                    count(*) FILTER (WHERE jobs = 0)::DOUBLE
                        / count(*)::DOUBLE AS zero_share,
                    count(*) FILTER (WHERE jobs > 0 AND jobs < 5)::DOUBLE
                        / count(*)::DOUBLE AS below_5_share
                FROM noise_cells
                WHERE commune IN ({placeholders})
                """,
                commune_codes,
            ).fetchone()
            noise[size_class.name] = {
                "commune_count": len(commune_codes),
                "zero_share": float(values[0]),
                "below_5_share": float(values[1]),
            }

        summary: dict[str, Any] = {
            "year": year,
            "native_commune_count": len(native_communes),
            "selected_epci_count": len(set(commune_to_epci.values())),
            "selected_epci_member_count": len(commune_to_epci),
            "unmapped_commune_count": len(unmapped_communes),
            "unmapped_communes": sorted(unmapped_communes),
            "totals": {
                "na38": na38_total,
                "groups": group_total,
                "na5": na5_total,
                "consistent_within_tolerance": (
                    abs(na38_total - group_total) <= tolerance
                    and abs(na38_total - na5_total) <= tolerance
                ),
            },
            "department_na5": {
                "department": department,
                "total": department_na5,
                "reference": reference,
                "matches_reference": department_na5_matches_reference,
            },
            "epci_group_cells_below_50": epci_below_50,
            "noise_by_commune_jobs_size": noise,
            "same_na38_and_group_codes": sorted(na38_mapping),
            "outputs": [
                str(commune_output.relative_to(root)),
                str(epci_output.relative_to(root)),
            ],
        }
        summary_output.write_text(
            json.dumps(summary, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        summary["summary"] = str(summary_output.relative_to(root))
        return summary
    finally:
        connection.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Build INSEE jobs workplace control totals"
    )
    parser.add_argument("--year", type=int, choices=(2021, 2023), required=True)
    parser.add_argument("--root", type=Path, default=Path("."))
    args = parser.parse_args(argv)
    summary = build_controls(args.year, args.root)
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
