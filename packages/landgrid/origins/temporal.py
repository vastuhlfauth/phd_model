"""Temporal census growth helpers for the approved section-6.3 exception."""

from __future__ import annotations

import argparse
import json
import logging
import math
import posixpath
import shutil
import tempfile
import xml.etree.ElementTree as ET
import zipfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path

import duckdb
import pyarrow as pa
from common.areas import metropolitan_departments
from common.duckdb_io import write_parquet
from common.fileio import replace_with_retry

from landgrid.contours import contours_table
from landgrid.origins.fichiers_fonciers import (
    OriginsConfig,
    _quoted_identifier,
    load_origins_config,
)
from landgrid.origins.job import open_restricted_connection

logger = logging.getLogger(__name__)


def projected_growth_factor(
    start_value: float,
    end_value: float,
    *,
    observed_years: float,
    projected_years: float,
) -> float:
    """Project a census growth factor across years using geometric growth."""
    values = (start_value, end_value, observed_years, projected_years)
    if (
        not all(math.isfinite(value) for value in values)
        or start_value <= 0
        or end_value < 0
        or observed_years <= 0
        or projected_years <= 0
    ):
        raise ValueError("invalid growth inputs")
    if end_value == 0:
        return 0.0
    exponent = projected_years / observed_years
    factor = math.exp((math.log(end_value) - math.log(start_value)) * exponent)
    if not math.isfinite(factor) or factor <= 0:
        raise ValueError("projected growth factor is not finite and positive")
    return factor


def rescale_age_margins(
    age_margins: Mapping[str, float],
    *,
    individual_total: float,
) -> tuple[dict[str, float], float]:
    """Rescale census age margins to grown individuals before age IPF (6.3)."""
    if (
        not math.isfinite(individual_total)
        or individual_total < 0
        or not age_margins
        or any(
            not name or not math.isfinite(value) or value < 0
            for name, value in age_margins.items()
        )
    ):
        raise ValueError("invalid age margin inputs")
    age_total = math.fsum(age_margins.values())
    if age_total == 0:
        if individual_total == 0:
            return dict(age_margins), 1.0
        raise ValueError("positive individuals have no age margin support")
    adjustment = individual_total / age_total
    return (
        {name: value * adjustment for name, value in age_margins.items()},
        adjustment,
    )


def derive_age_measures(
    measures: Mapping[str, float | None],
) -> dict[str, float | None]:
    """Derive the approved census age bands from their published components."""
    derived: dict[str, float | None] = {}
    direct = {
        "age_6_10": "age_6_10",
        "age_18_24": "age_18_24",
        "age_25_39": "age_25_39",
        "age_40_54": "age_40_54",
        "age_55_64": "age_55_64",
        "age_65_79": "age_65_79",
        "age_80p": "age_80p",
    }
    for output, source in direct.items():
        derived[output] = measures.get(source)
    under_15 = measures.get("under_15")
    age_6_10 = measures.get("age_6_10")
    age_11_14 = measures.get("age_11_14")
    age_15_17 = measures.get("age_15_17")
    derived["age_0_5"] = (
        under_15 - age_6_10 - age_11_14
        if under_15 is not None and age_6_10 is not None
        and age_11_14 is not None
        else None
    )
    derived["age_11_17"] = (
        age_11_14 + age_15_17
        if age_11_14 is not None and age_15_17 is not None
        else None
    )
    return derived


def calculate_growth_factors(
    base_measures: Mapping[str, float | None],
    target_measures: Mapping[str, float | None],
    *,
    variables: Sequence[str],
    measure_by_variable: Mapping[str, str | None],
    denominator_by_variable: Mapping[str, str],
    observed_years: float,
    projected_years: float,
    fallback_individual_growth: float | None = None,
    fallback_missing_to_individual: bool = False,
) -> tuple[dict[str, float], dict[str, int]]:
    """Calculate commune growth factors, with approved age and FF fallbacks."""
    variables = tuple(variables)
    if (
        not variables
        or len(variables) != len(set(variables))
        or set(variables) - set(measure_by_variable)
        or set(variables) - set(denominator_by_variable)
    ):
        raise ValueError("invalid census growth variable mapping")
    if fallback_individual_growth is not None and (
        not math.isfinite(fallback_individual_growth)
        or fallback_individual_growth < 0
    ):
        raise ValueError("invalid FF individual growth fallback")

    def measure_factor(name: str) -> float | None:
        start = base_measures.get(name)
        end = target_measures.get(name)
        if (
            start is None or end is None
            or not math.isfinite(start) or not math.isfinite(end)
            or start <= 0 or end < 0
        ):
            return None
        return projected_growth_factor(
            start, end, observed_years=observed_years,
            projected_years=projected_years,
        )

    individual_factor = measure_factor("individuals")
    fallbacks: dict[str, int] = {}
    if individual_factor is None:
        if fallback_individual_growth is None:
            raise ValueError("no valid individual census growth or FF fallback")
        individual_factor = fallback_individual_growth
        fallbacks["individual_from_ff"] = 1
    factors: dict[str, float] = {}
    age_measures = {
        "age_0_5", "age_6_10", "age_11_17", "age_18_24",
        "age_25_39", "age_40_54", "age_55_64", "age_65_79", "age_80p",
    }
    for variable in variables:
        measure = measure_by_variable[variable]
        if measure is None:
            denominator = denominator_by_variable[variable]
            factor = (
                individual_factor if denominator == "individuals"
                else measure_factor(denominator)
            )
            if factor is None:
                raise ValueError(
                    f"no valid census growth for denominator {denominator}"
                )
            factors[variable] = factor
            fallbacks["denominator"] = fallbacks.get("denominator", 0) + 1
        elif measure == "individuals":
            factors[variable] = individual_factor
        else:
            factor = measure_factor(measure)
            if factor is None and (
                measure in age_measures or fallback_missing_to_individual
            ):
                factor = individual_factor
                fallback_name = (
                    "age_to_individual" if measure in age_measures
                    else "measure_to_individual"
                )
                fallbacks[fallback_name] = fallbacks.get(fallback_name, 0) + 1
            if factor is None:
                raise ValueError(f"no valid census growth for measure {measure}")
            factors[variable] = factor
    return factors, fallbacks


def load_cog_passage_edges(
    path: str | Path,
    *,
    source_year: int,
    target_year: int,
) -> tuple[tuple[str, str], ...]:
    """Read year-specific commune passage edges from the INSEE COG workbook."""
    archive_path = Path(path)
    if not archive_path.is_file():
        raise FileNotFoundError(archive_path)
    if archive_path.suffix.casefold() == ".xlsx":
        workbook_bytes = archive_path.read_bytes()
    else:
        with zipfile.ZipFile(archive_path) as outer:
            workbooks = [
                member for member in outer.namelist()
                if member.casefold().endswith(".xlsx")
            ]
            if len(workbooks) != 1:
                raise ValueError("COG archive must contain exactly one workbook")
            workbook_bytes = outer.read(workbooks[0])

    namespace = {
        "main": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
        "office_rel": (
            "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
        ),
        "package_rel": "http://schemas.openxmlformats.org/package/2006/relationships",
    }
    with zipfile.ZipFile(BytesIO(workbook_bytes)) as workbook:
        workbook_xml = ET.fromstring(workbook.read("xl/workbook.xml"))
        relationships_xml = ET.fromstring(
            workbook.read("xl/_rels/workbook.xml.rels")
        )
        relationships = {
            relation.attrib["Id"]: relation.attrib["Target"]
            for relation in relationships_xml.findall(
                "package_rel:Relationship", namespace
            )
        }
        shared_strings: list[str] = []
        if "xl/sharedStrings.xml" in workbook.namelist():
            with workbook.open("xl/sharedStrings.xml") as source:
                for _, item in ET.iterparse(source, events=("end",)):
                    if item.tag.endswith("}si"):
                        shared_strings.append("".join(
                            part.text or ""
                            for part in item.findall(".//main:t", namespace)
                        ))
                        item.clear()

        def cell_text(cell: ET.Element) -> str:
            value = cell.find("main:v", namespace)
            if cell.attrib.get("t") == "inlineStr":
                return "".join(
                    part.text or ""
                    for part in cell.findall(".//main:t", namespace)
                )
            if value is None or value.text is None:
                return ""
            if cell.attrib.get("t") == "s":
                return shared_strings[int(value.text)]
            return value.text

        def column_index(reference: str) -> int:
            letters = "".join(
                character for character in reference if character.isalpha()
            )
            result = 0
            for letter in letters.upper():
                result = result * 26 + ord(letter) - ord("A") + 1
            return result

        sheet = next(
            (
                item for item in workbook_xml.findall(
                    "main:sheets/main:sheet", namespace
                )
                if item.attrib.get("name") == "COM"
            ),
            None,
        )
        if sheet is None:
            raise ValueError("COG workbook lacks the COM passage sheet")
        relation_id = sheet.attrib[f"{{{namespace['office_rel']}}}id"]
        target = relationships[relation_id]
        sheet_path = (
            target.lstrip("/")
            if target.startswith("/")
            else posixpath.normpath(posixpath.join("xl", target))
        )
        source_column_name = f"CODGEO_{source_year}"
        target_column_name = f"CODGEO_{target_year}"
        required_headers = {"NIVGEO", source_column_name, target_column_name}
        header_columns: dict[int, str] | None = None
        edges: set[tuple[str, str]] = set()
        found_headers = False
        with workbook.open(sheet_path) as source:
            for _, row in ET.iterparse(source, events=("end",)):
                if not row.tag.endswith("}row"):
                    continue
                values = {
                    column_index(cell.attrib["r"]): cell_text(cell).strip()
                    for cell in row.findall("main:c", namespace)
                }
                if header_columns is None:
                    if required_headers.issubset(values.values()):
                        header_columns = {
                            index: value for index, value in values.items()
                            if value in required_headers
                        }
                        found_headers = True
                else:
                    header_indices = {
                        name: index for index, name in header_columns.items()
                    }
                    if values.get(header_indices["NIVGEO"]) == "COM":
                        start = values.get(header_indices[source_column_name], "")
                        end = values.get(header_indices[target_column_name], "")
                        if start and end:
                            edges.add((start, end))
                row.clear()
        if not found_headers:
            raise ValueError(
                f"COG workbook lacks headers for {source_year} and {target_year}"
            )
        if not edges:
            raise ValueError("COG workbook contains no commune passage rows")
        return tuple(sorted(edges))


@dataclass(frozen=True)
class StableGrowthUnits:
    """Connected commune groups used as stable temporal growth units."""

    code_to_unit: dict[str, str]
    source_codes_by_unit: dict[str, tuple[str, ...]]
    target_codes_by_unit: dict[str, tuple[str, ...]]
    combined_units: frozenset[str]


def build_stable_growth_units(
    edges: Sequence[tuple[str, str]],
) -> StableGrowthUnits:
    """Connect COG merge/split chains without dividing commune totals."""
    parents: dict[str, str] = {}

    def find(code: str) -> str:
        parents.setdefault(code, code)
        if parents[code] != code:
            parents[code] = find(parents[code])
        return parents[code]

    def union(first: str, second: str) -> None:
        first_root = find(first)
        second_root = find(second)
        if first_root != second_root:
            parents[second_root] = first_root

    unique_edges = set(edges)
    if not unique_edges or any(
        not source.strip() or not target.strip()
        for source, target in unique_edges
    ):
        raise ValueError("COG passage edges must contain commune codes")
    for source, target in unique_edges:
        union(source.strip(), target.strip())

    sources_by_root: dict[str, set[str]] = {}
    targets_by_root: dict[str, set[str]] = {}
    for source, target in unique_edges:
        root = find(source.strip())
        sources_by_root.setdefault(root, set()).add(source.strip())
        targets_by_root.setdefault(root, set()).add(target.strip())

    code_to_unit: dict[str, str] = {}
    source_codes_by_unit: dict[str, tuple[str, ...]] = {}
    target_codes_by_unit: dict[str, tuple[str, ...]] = {}
    combined_units: set[str] = set()
    members_by_root: dict[str, set[str]] = {}
    for code in parents:
        members_by_root.setdefault(find(code), set()).add(code)
    for root, members in members_by_root.items():
        sources = tuple(sorted(sources_by_root.get(root, set())))
        targets = tuple(sorted(targets_by_root.get(root, set())))
        unit = targets[0] if len(targets) == 1 else "|".join(targets)
        if len(sources) > 1 or len(targets) > 1:
            combined_units.add(unit)
        source_codes_by_unit[unit] = sources
        target_codes_by_unit[unit] = targets
        for code in members:
            code_to_unit[code] = unit
    return StableGrowthUnits(
        code_to_unit=code_to_unit,
        source_codes_by_unit=source_codes_by_unit,
        target_codes_by_unit=target_codes_by_unit,
        combined_units=frozenset(combined_units),
    )


def build_unit_growth_factors(
    connection: duckdb.DuckDBPyConnection,
    *,
    source_relation: str,
    target_relation: str,
    code_units_relation: str,
    scope_relation: str | None = None,
    variables: Sequence[str],
    measure_by_variable: Mapping[str, str | None],
    denominator_by_variable: Mapping[str, str],
    observed_years: float,
    projected_years: float,
    min_growth_count: float,
    fallback_relation: str | None = None,
    fallback_missing_to_individual: bool = False,
    population_2021_relation: str | None = None,
) -> dict[str, object]:
    """Compute unit and department census growth, with 2021 population (6.3)."""
    variables = tuple(variables)
    if (
        not variables
        or len(variables) != len(set(variables))
        or set(variables) - set(measure_by_variable)
        or set(variables) - set(denominator_by_variable)
        or observed_years <= 0
        or projected_years <= 0
        or not math.isfinite(observed_years)
        or not math.isfinite(projected_years)
        or not math.isfinite(min_growth_count)
        or min_growth_count <= 0
    ):
        raise ValueError("invalid unit growth inputs")
    measures = {
        measure
        for variable in variables
        for measure in (
            measure_by_variable[variable],
            denominator_by_variable[variable],
        )
        if measure is not None
    } | {"individuals"}
    quoted_source = _quoted_identifier(source_relation)
    quoted_target = _quoted_identifier(target_relation)
    quoted_mapping = _quoted_identifier(code_units_relation)
    for relation, required in (
        (quoted_source, {"commune_code", *measures}),
        (quoted_target, {"commune_code", *measures}),
        (quoted_mapping, {"commune_code", "unit_id"}),
    ):
        available = {
            str(row[0])
            for row in connection.execute(
                f"DESCRIBE SELECT * FROM {relation}"
            ).fetchall()
        }
        missing = required - available
        if missing:
            raise ValueError(
                f"growth input {relation} lacks columns: {', '.join(sorted(missing))}"
            )
    duplicate_mapping = connection.execute(
        f"""
        SELECT count(*) FROM (
            SELECT commune_code FROM {quoted_mapping}
            GROUP BY commune_code HAVING count(*) > 1
        )
        """
    ).fetchone()[0]
    if duplicate_mapping:
        raise ValueError("duplicate codes in stable growth-unit mapping")
    if fallback_relation is not None:
        quoted_fallback = _quoted_identifier(fallback_relation)
        fallback_columns = {
            str(row[0])
            for row in connection.execute(
                f"DESCRIBE SELECT * FROM {quoted_fallback}"
            ).fetchall()
        }
        if not {"unit_id", "fallback_individual_growth"}.issubset(
            fallback_columns
        ):
            raise ValueError("FF growth fallback lacks required columns")
    else:
        quoted_fallback = None
    quoted_scope = (
        _quoted_identifier(scope_relation) if scope_relation is not None else None
    )
    if quoted_scope is not None:
        scope_columns = {
            str(row[0])
            for row in connection.execute(
                f"DESCRIBE SELECT * FROM {quoted_scope}"
            ).fetchall()
        }
        if "unit_id" not in scope_columns:
            raise ValueError("growth-unit scope lacks unit_id")

    def aggregate_measure(alias: str, name: str, prefix: str) -> str:
        value = f"try_cast({alias}.{_quoted_identifier(name)} AS DOUBLE)"
        return (
            f"CASE WHEN count(*) FILTER (WHERE {value} IS NULL) = 0 "
            f"THEN sum({value}) END AS {_quoted_identifier(prefix + name)}"
        )

    source_fields = ",\n".join(
        aggregate_measure("s", name, "source_")
        for name in sorted(measures)
    )
    target_fields = ",\n".join(
        aggregate_measure("t", name, "target_")
        for name in sorted(measures)
    )
    connection.execute(
        f"""
        CREATE OR REPLACE TEMP TABLE _temporal_source_units AS
        SELECT m.unit_id, {source_fields}
        FROM {quoted_source} s
        JOIN {quoted_mapping} m USING (commune_code)
        GROUP BY m.unit_id
        """
    )
    connection.execute(
        f"""
        CREATE OR REPLACE TEMP TABLE _temporal_target_units AS
        SELECT m.unit_id, {target_fields}
        FROM {quoted_target} t
        JOIN {quoted_mapping} m USING (commune_code)
        GROUP BY m.unit_id
        """
    )
    # Census communes, not the pilot unit mapping, define department totals.
    def department(alias: str) -> str:
        code = f"trim(CAST({alias}.commune_code AS VARCHAR))"
        return (
            f"CASE WHEN left({code}, 2) IN ('97', '98') "
            f"THEN left({code}, 3) ELSE left({code}, 2) END"
        )

    for relation, alias, prefix in (
        (quoted_source, "s", "source_"),
        (quoted_target, "t", "target_"),
    ):
        fields = ", ".join(
            aggregate_measure(alias, name, prefix) for name in sorted(measures)
        )
        connection.execute(
            f"""
            CREATE OR REPLACE TEMP TABLE _temporal_{prefix}departments AS
            SELECT {department(alias)} AS department, {fields}
            FROM {relation} {alias}
            GROUP BY department
            """
        )
    connection.execute(
        f"""
        CREATE OR REPLACE TEMP TABLE _temporal_unit_departments AS
        WITH target AS (
            SELECT m.unit_id, min({department("t")}) AS department,
                count(DISTINCT {department("t")}) AS department_count
            FROM {quoted_target} t JOIN {quoted_mapping} m USING (commune_code)
            GROUP BY m.unit_id
        ), source AS (
            SELECT m.unit_id, min({department("s")}) AS department,
                count(DISTINCT {department("s")}) AS department_count
            FROM {quoted_source} s JOIN {quoted_mapping} m USING (commune_code)
            GROUP BY m.unit_id
        )
        SELECT unit_id, coalesce(t.department, s.department) AS department,
            coalesce(t.department_count, s.department_count) AS department_count
        FROM target t FULL OUTER JOIN source s USING (unit_id)
        """
    )
    if connection.execute(
        "SELECT count(*) FROM _temporal_unit_departments WHERE department_count > 1"
    ).fetchone()[0]:
        raise ValueError("stable growth unit spans multiple census departments")
    population_relation = _quoted_identifier(
        population_2021_relation or source_relation
    )
    connection.execute(
        f"""
        CREATE OR REPLACE TEMP TABLE _temporal_population_2021 AS
        SELECT m.unit_id, {aggregate_measure("p", "individuals", "population_2021_")}
        FROM {population_relation} p JOIN {quoted_mapping} m USING (commune_code)
        GROUP BY m.unit_id
        """
    )
    joined_fields = ",\n".join(
        f"s.{_quoted_identifier('source_' + name)}, "
        f"t.{_quoted_identifier('target_' + name)}, "
        f"ds.{_quoted_identifier('source_' + name)} AS "
        f"{_quoted_identifier('department_source_' + name)}, "
        f"dt.{_quoted_identifier('target_' + name)} AS "
        f"{_quoted_identifier('department_target_' + name)}"
        for name in sorted(measures)
    )
    fallback_join = (
        f"LEFT JOIN {quoted_fallback} f USING (unit_id)"
        if quoted_fallback is not None else ""
    )
    fallback_field = (
        "f.fallback_individual_growth"
        if quoted_fallback is not None else "NULL::DOUBLE"
    )
    connection.execute(
        f"""
        CREATE OR REPLACE TEMP TABLE _temporal_growth_inputs AS
        SELECT coalesce(s.unit_id, t.unit_id) AS unit_id, {joined_fields},
            {fallback_field} AS fallback_individual_growth,
            p.population_2021_individuals AS population_2021
        FROM _temporal_source_units s
        FULL OUTER JOIN _temporal_target_units t USING (unit_id)
        LEFT JOIN _temporal_unit_departments u USING (unit_id)
        LEFT JOIN _temporal_source_departments ds USING (department)
        LEFT JOIN _temporal_target_departments dt USING (department)
        LEFT JOIN _temporal_population_2021 p USING (unit_id)
        {fallback_join}
        """
    )

    exponent = projected_years / observed_years

    def raw_factor(measure: str, *, department_level: bool = False) -> str:
        prefix = "department_" if department_level else ""
        start = _quoted_identifier(prefix + "source_" + measure)
        end = _quoted_identifier(prefix + "target_" + measure)
        threshold = (
            "" if department_level else
            f" AND {start} >= {min_growth_count!r} AND {end} >= {min_growth_count!r}"
        )
        return (
            f"CASE WHEN isfinite({start}) AND isfinite({end}) "
            f"AND {start} > 0 AND {end} >= 0{threshold} "
            f"THEN pow({end} / {start}, {exponent!r}) END"
        )

    individual_raw = raw_factor("individuals")
    individual_department = raw_factor("individuals", department_level=True)
    individual_factor = (
        "coalesce("
        + individual_raw + ", " + individual_department
        + ", CASE WHEN isfinite(fallback_individual_growth) "
        "AND fallback_individual_growth >= 0 "
        "THEN fallback_individual_growth END)"
        if quoted_fallback is not None
        else f"coalesce({individual_raw}, {individual_department})"
    )
    household_raw = (
        raw_factor("households") if "households" in measures else "NULL::DOUBLE"
    )
    household_department = (
        raw_factor("households", department_level=True)
        if "households" in measures else "NULL::DOUBLE"
    )
    household_raw = f"coalesce({household_raw}, {household_department})"
    household_factor = (
        f"coalesce({household_raw}, {individual_factor})"
        if fallback_missing_to_individual else household_raw
    )

    age_measures = {
        "age_0_5", "age_6_10", "age_11_17", "age_18_24",
        "age_25_39", "age_40_54", "age_55_64", "age_65_79", "age_80p",
    }

    def factor_for_measure(measure: str) -> str:
        if measure == "individuals":
            return individual_factor
        if measure == "households":
            return household_factor
        factor = (
            f"coalesce({raw_factor(measure)}, "
            f"{raw_factor(measure, department_level=True)})"
        )
        if measure in age_measures or fallback_missing_to_individual:
            return f"coalesce({factor}, {individual_factor})"
        return factor

    def factor_for_variable(variable: str) -> str:
        measure = measure_by_variable[variable]
        if measure is None:
            measure = denominator_by_variable[variable]
        return (
            f"{factor_for_measure(measure)} "
            f"AS {_quoted_identifier(variable)}"
        )

    def department_factor_for_variable(variable: str) -> str:
        measure = measure_by_variable[variable]
        if measure is None:
            measure = denominator_by_variable[variable]
        own = raw_factor(measure, department_level=True)
        individuals = raw_factor("individuals", department_level=True)
        if measure != "individuals" and (
            measure in age_measures or fallback_missing_to_individual
        ):
            own = f"coalesce({own}, {individuals})"
        return f"{own} AS {_quoted_identifier(variable)}"

    factor_fields = ",\n".join(
        factor_for_variable(variable) for variable in variables
    )
    connection.execute(
        f"""
        CREATE OR REPLACE TEMP TABLE _temporal_growth_candidates AS
        SELECT unit_id, {factor_fields}
        FROM _temporal_growth_inputs
        """
    )
    invalid_factors = " OR ".join(
        f"{_quoted_identifier(variable)} IS NULL "
        f"OR NOT isfinite({_quoted_identifier(variable)}) "
        f"OR {_quoted_identifier(variable)} < 0"
        for variable in variables
    )
    connection.execute(
        f"""
        CREATE OR REPLACE TEMP TABLE _temporal_growth_factors AS
        SELECT * FROM _temporal_growth_candidates
        WHERE NOT ({invalid_factors})
        """
    )
    department_fields = ",\n".join(
        f"{department_factor_for_variable(variable)}" for variable in variables
    )
    connection.execute(
        "CREATE OR REPLACE TEMP TABLE _temporal_department_inputs AS SELECT "
        "ds.department, "
        + ", ".join(
            f"ds.{_quoted_identifier('source_' + name)} AS "
            f"{_quoted_identifier('department_source_' + name)}, "
            f"dt.{_quoted_identifier('target_' + name)} AS "
            f"{_quoted_identifier('department_target_' + name)}"
            for name in sorted(measures)
        )
        + " FROM _temporal_source_departments ds "
        "JOIN _temporal_target_departments dt USING (department)"
    )
    connection.execute(
        f"""
        CREATE OR REPLACE TEMP TABLE _temporal_department_growth_factors AS
        SELECT department, {department_fields}
        FROM _temporal_department_inputs
        """
    )
    metropolitan = ", ".join(
        "'" + code.replace("'", "''") + "'" for code in metropolitan_departments()
    )
    for relation, alias, prefix in (
        (quoted_source, "s", "source_"),
        (quoted_target, "t", "target_"),
    ):
        present = " OR ".join(
            f"try_cast({alias}.{_quoted_identifier(name)} AS DOUBLE) IS NOT NULL"
            for name in sorted(measures)
        )
        fields = ", ".join(
            aggregate_measure(alias, name, prefix) for name in sorted(measures)
        )
        connection.execute(f"""
            CREATE OR REPLACE TEMP TABLE _temporal_national_{prefix}units AS
            SELECT coalesce(m.unit_id, {alias}.commune_code) AS unit_id, {fields}
            FROM {relation} {alias}
            LEFT JOIN {quoted_mapping} m USING (commune_code)
            WHERE {present}
            GROUP BY 1
        """)
    connection.execute(f"""
        CREATE OR REPLACE TEMP TABLE _temporal_national_inputs AS
        SELECT {", ".join(
                f"sum(s.{_quoted_identifier('source_' + name)}) FILTER "
                f"(WHERE s.{_quoted_identifier('source_' + name)} IS NOT NULL "
                f"AND t.{_quoted_identifier('target_' + name)} IS NOT NULL) "
                f"AS {_quoted_identifier('department_source_' + name)}"
                for name in sorted(measures)
            )}, {", ".join(
                f"sum(t.{_quoted_identifier('target_' + name)}) FILTER "
                f"(WHERE s.{_quoted_identifier('source_' + name)} IS NOT NULL "
                f"AND t.{_quoted_identifier('target_' + name)} IS NOT NULL) "
                f"AS {_quoted_identifier('department_target_' + name)}"
                for name in sorted(measures)
            )}
        FROM _temporal_national_source_units s
        JOIN _temporal_national_target_units t USING (unit_id)
        WHERE left(s.unit_id, 2) IN ({metropolitan})
    """)
    connection.execute(f"""
        CREATE OR REPLACE TEMP TABLE _temporal_national_growth_factors AS
        SELECT {", ".join(
            f"{raw_factor(measure_by_variable[name] or denominator_by_variable[name],
                          department_level=True)} "
            f"AS {_quoted_identifier(name)}"
            for name in variables
        )} FROM _temporal_national_inputs
    """)

    def diagnostics(scope_join: str = "") -> dict[str, object]:
        scope_sql = f" {scope_join}" if scope_join else ""
        incomplete = int(connection.execute(
            f"""
            SELECT count(*) FROM _temporal_growth_candidates c
            {scope_sql}
            WHERE {invalid_factors}
            """
        ).fetchone()[0])
        matched = int(connection.execute(
            f"""
            SELECT count(*) FROM _temporal_growth_factors f
            {scope_sql}
            """
        ).fetchone()[0])
        individual_fallback_units = 0
        if quoted_fallback is not None:
            individual_fallback_units = int(connection.execute(
                f"""
                SELECT count(*) FROM _temporal_growth_inputs i
                {scope_sql}
                WHERE ({individual_raw}) IS NULL AND ({individual_department}) IS NULL
                    AND isfinite(fallback_individual_growth)
                    AND fallback_individual_growth >= 0
                """
            ).fetchone()[0])
        fallback_to_individual_by_variable: dict[str, int] = {}
        department_fallback_by_variable: dict[str, dict[str, int | float | None]] = {}
        for variable in variables:
            measure = measure_by_variable[variable] or denominator_by_variable[variable]
            row = connection.execute(
                f"""
                SELECT count(*), sum(population_2021),
                    count(*) FILTER (WHERE population_2021 IS NULL)
                FROM _temporal_growth_inputs i {scope_sql}
                WHERE ({raw_factor(measure)}) IS NULL
                    AND ({raw_factor(measure, department_level=True)}) IS NOT NULL
                """
            ).fetchone()
            department_fallback_by_variable[variable] = {
                "units": int(row[0]),
                "population_2021": (
                    None if row[2] else float(row[1] or 0)
                ),
                "missing_population_units": int(row[2]),
            }
        if fallback_missing_to_individual:
            for variable in variables:
                measure = measure_by_variable[variable]
                if measure is None:
                    measure = denominator_by_variable[variable]
                if measure == "individuals":
                    continue
                fallback_to_individual_by_variable[variable] = int(
                    connection.execute(
                        f"""
                        SELECT count(*) FROM _temporal_growth_inputs i
                        {scope_sql}
                        WHERE ({raw_factor(measure)}) IS NULL
                            AND ({raw_factor(measure, department_level=True)}) IS NULL
                            AND ({individual_factor}) IS NOT NULL
                        """
                    ).fetchone()[0]
                )
        return {
            "matched_growth_units": matched,
            "incomplete_growth_units": incomplete,
            "individual_from_ff_units": individual_fallback_units,
            "department_fallback_by_variable": department_fallback_by_variable,
            "fallback_to_individual_by_variable": (
                fallback_to_individual_by_variable
            ),
        }

    national_diagnostics = diagnostics()
    scoped_diagnostics = (
        diagnostics(f"SEMI JOIN {quoted_scope} USING (unit_id)")
        if quoted_scope is not None else None
    )
    unmatched_source_codes = int(connection.execute(
        f"""
        SELECT count(*) FROM {quoted_source} s
        LEFT JOIN {quoted_mapping} m USING (commune_code)
        WHERE m.unit_id IS NULL
        """
    ).fetchone()[0])
    unmatched_target_codes = int(connection.execute(
        f"""
        SELECT count(*) FROM {quoted_target} t
        LEFT JOIN {quoted_mapping} m USING (commune_code)
        WHERE m.unit_id IS NULL
        """
    ).fetchone()[0])
    return {
        **national_diagnostics,
        "unmatched_source_codes": unmatched_source_codes,
        "unmatched_target_codes": unmatched_target_codes,
        "national": national_diagnostics,
        **(
            {"run_scope": scoped_diagnostics}
            if scoped_diagnostics is not None else {}
        ),
    }


def allocate_commune_controls(
    connection: duckdb.DuckDBPyConnection,
    *,
    base_relation: str,
    growth_relation: str,
    weights_relation: str,
    variables: Sequence[str],
    age_variables: Sequence[str],
    individual_variable: str = "ind",
) -> dict[str, int | float]:
    """Grow commune controls and split them to target cells, preserving margins."""
    variables = tuple(variables)
    age_variables = tuple(age_variables)
    if (
        not variables
        or len(variables) != len(set(variables))
        or len(age_variables) != len(set(age_variables))
        or set(age_variables) - set(variables)
        or individual_variable not in variables
    ):
        raise ValueError("invalid temporal allocation variables")
    base = _quoted_identifier(base_relation)
    growth = _quoted_identifier(growth_relation)
    weights = _quoted_identifier(weights_relation)
    for relation, keys in (
        (base, ("commune_code", *variables)),
        (growth, ("commune_code", *variables)),
        (weights, ("cell_id", "commune_code", *variables)),
    ):
        columns = {
            str(row[0])
            for row in connection.execute(
                f"DESCRIBE SELECT * FROM {relation}"
            ).fetchall()
        }
        missing = set(keys) - columns
        if missing:
            raise ValueError(
                f"temporal input {relation} lacks columns: {', '.join(sorted(missing))}"
            )
    duplicate_queries = (
        (
            base,
            "commune_code",
            "duplicate base commune controls",
        ),
        (
            growth,
            "commune_code",
            "duplicate commune growth factors",
        ),
        (
            weights,
            "cell_id, commune_code",
            "duplicate target cell-commune weights",
        ),
    )
    for relation, keys, message in duplicate_queries:
        duplicate_count = connection.execute(
            f"""
            SELECT count(*) FROM (
                SELECT {keys} FROM {relation}
                GROUP BY {keys} HAVING count(*) > 1
            )
            """
        ).fetchone()[0]
        if duplicate_count:
            raise ValueError(message)
    for relation in (base, growth, weights):
        fields = (
            ("commune_code",) if relation != weights
            else ("cell_id", "commune_code")
        )
        key_checks = [
            f"{_quoted_identifier(name)} IS NULL" for name in fields
        ]
        key_checks.append(
            "trim(CAST(commune_code AS VARCHAR)) = ''"
        )
        value_checks = {
            name: (
                f"try_cast({_quoted_identifier(name)} AS DOUBLE) IS NULL "
                f"OR NOT isfinite(try_cast({_quoted_identifier(name)} AS DOUBLE)) "
                f"OR try_cast({_quoted_identifier(name)} AS DOUBLE) < 0"
            )
            for name in variables
        }
        values = " OR ".join(value_checks.values())
        invalid_count = connection.execute(
            f"SELECT count(*) FROM {relation} WHERE "
            f"{' OR '.join(key_checks)} "
            f"OR {values}"
        ).fetchone()[0]
        if invalid_count:
            counts = connection.execute(
                "SELECT "
                + ", ".join(
                    f"count(*) FILTER (WHERE {condition})"
                    for condition in value_checks.values()
                )
                + f" FROM {relation}"
            ).fetchone()
            invalid_columns = ", ".join(
                f"{name}: {count}"
                for name, count in zip(variables, counts, strict=True)
                if count
            )
            raise ValueError(
                f"invalid numeric values or keys in temporal input {relation} "
                f"({invalid_count} rows; columns: {invalid_columns or 'none'})"
            )

    grown = ",\n".join(
        f"CAST(b.{_quoted_identifier(name)} AS DOUBLE) "
        f"* CAST(g.{_quoted_identifier(name)} AS DOUBLE) "
        f"AS {_quoted_identifier(name)}"
        for name in variables
    )
    connection.execute(
        f"""
        CREATE OR REPLACE TEMP TABLE _temporal_controls_raw AS
        SELECT b.commune_code, {grown}
        FROM {base} b JOIN {growth} g USING (commune_code)
        """
    )
    overflow_checks = " OR ".join(
        f"NOT isfinite({_quoted_identifier(name)}) "
        f"OR {_quoted_identifier(name)} < 0"
        for name in variables
    )
    if connection.execute(
        f"SELECT count(*) FROM _temporal_controls_raw WHERE {overflow_checks}"
    ).fetchone()[0]:
        raise ValueError("grown commune controls are not finite")
    unmatched_base = int(connection.execute(
        f"""
        SELECT count(*) FROM {base} b
        LEFT JOIN {growth} g USING (commune_code)
        LEFT JOIN (
            SELECT DISTINCT commune_code FROM {weights}
        ) w USING (commune_code)
        WHERE g.commune_code IS NULL OR w.commune_code IS NULL
        """
    ).fetchone()[0])
    unmatched_target = int(connection.execute(
        f"""
        SELECT count(*) FROM (
            SELECT DISTINCT w.commune_code
            FROM {weights} w
            LEFT JOIN _temporal_controls_raw c USING (commune_code)
            WHERE c.commune_code IS NULL
        )
        """
    ).fetchone()[0])

    if age_variables:
        age_rows = connection.execute(
            f"""
            SELECT commune_code, {_quoted_identifier(individual_variable)},
                {", ".join(_quoted_identifier(name) for name in age_variables)}
            FROM _temporal_controls_raw
            ORDER BY commune_code
            """
        ).to_arrow_table().to_pylist()
        adjusted_rows = []
        for row in age_rows:
            margins, adjustment = rescale_age_margins(
                {name: float(row[name]) for name in age_variables},
                individual_total=float(row[individual_variable]),
            )
            adjusted_rows.append({
                "commune_code": str(row["commune_code"]),
                **margins,
                "_age_adjustment": adjustment,
            })
        adjusted_schema = pa.schema([
            ("commune_code", pa.string()),
            *((name, pa.float64()) for name in age_variables),
            ("_age_adjustment", pa.float64()),
        ])
        adjusted_table = pa.Table.from_pylist(
            adjusted_rows, schema=adjusted_schema
        )
        connection.register("_temporal_age_adjusted", adjusted_table)
        age_fields = ", ".join(
            f"a.{_quoted_identifier(name)} AS {_quoted_identifier(name)}"
            if name in age_variables
            else f"r.{_quoted_identifier(name)} AS {_quoted_identifier(name)}"
            for name in variables
        )
        connection.execute(
            f"""
            CREATE OR REPLACE TEMP TABLE _temporal_controls AS
            SELECT r.commune_code, {age_fields}, a._age_adjustment
            FROM _temporal_controls_raw r
            JOIN _temporal_age_adjusted a USING (commune_code)
            """
        )
        connection.unregister("_temporal_age_adjusted")
    else:
        connection.execute(
            """
            CREATE OR REPLACE TEMP TABLE _temporal_controls AS
            SELECT *, 1.0 AS _age_adjustment
            FROM _temporal_controls_raw
            """
        )

    weight_sums = ",\n".join(
        f"sum({_quoted_identifier(name)}) AS {_quoted_identifier(name)}"
        for name in variables
    )
    connection.execute(
        f"""
        CREATE OR REPLACE TEMP TABLE _temporal_weight_sums AS
        SELECT commune_code, {weight_sums}
        FROM {weights}
        GROUP BY commune_code
        """
    )
    for name in variables:
        unsupported = int(connection.execute(
            f"""
            SELECT count(*) FROM _temporal_controls c
            LEFT JOIN _temporal_weight_sums s USING (commune_code)
            WHERE c.{_quoted_identifier(name)} > 0
                AND coalesce(s.{_quoted_identifier(name)}, 0) <= 0
            """
        ).fetchone()[0])
        if unsupported:
            raise ValueError(
                f"positive {name} controls have zero target weights"
            )
    allocated = ",\n".join(
        f"CASE WHEN s.{_quoted_identifier(name)} > 0 "
        f"THEN c.{_quoted_identifier(name)} * w.{_quoted_identifier(name)} "
        f"/ s.{_quoted_identifier(name)} ELSE 0.0 END "
        f"AS {_quoted_identifier(name)}"
        for name in variables
    )
    connection.execute(
        f"""
        CREATE OR REPLACE TEMP TABLE _temporal_allocated AS
        SELECT w.cell_id, w.commune_code, {allocated}
        FROM {weights} w
        JOIN _temporal_controls c USING (commune_code)
        JOIN _temporal_weight_sums s USING (commune_code)
        """
    )
    cell_totals = ",\n".join(
        f"sum({_quoted_identifier(name)}) AS {_quoted_identifier(name)}"
        for name in variables
    )
    connection.execute(
        f"""
        CREATE OR REPLACE TEMP TABLE _temporal_target_cells AS
        SELECT cell_id, {cell_totals}
        FROM _temporal_allocated
        GROUP BY cell_id
        ORDER BY cell_id
        """
    )
    for name in variables:
        mismatches = int(connection.execute(
            f"""
            SELECT count(*) FROM (
                SELECT c.commune_code, c.{_quoted_identifier(name)} AS control,
                    coalesce(sum(a.{_quoted_identifier(name)}), 0) AS allocated
                FROM _temporal_controls c
                LEFT JOIN _temporal_allocated a USING (commune_code)
                GROUP BY c.commune_code, c.{_quoted_identifier(name)}
                HAVING abs(control - allocated) >
                    1e-9 * greatest(1.0, abs(control))
            )
            """
        ).fetchone()[0])
        if mismatches:
            raise RuntimeError(f"temporal allocation did not preserve {name} totals")

    age_adjustments = connection.execute(
        """
        SELECT count(*) FILTER (WHERE abs(_age_adjustment - 1.0) > 1e-12),
            min(_age_adjustment), max(_age_adjustment)
        FROM _temporal_controls
        """
    ).fetchone()
    return {
        "matched_communes": int(connection.execute(
            "SELECT count(*) FROM _temporal_controls"
        ).fetchone()[0]),
        "unmatched_base_communes": unmatched_base,
        "unmatched_target_communes": unmatched_target,
        "age_adjusted_communes": int(age_adjustments[0] or 0),
        "age_adjustment_min": float(age_adjustments[1] or 1.0),
        "age_adjustment_max": float(age_adjustments[2] or 1.0),
    }


def _department_sql(column: str) -> str:
    """SQL département of a commune code: 2 digits, 3 for overseas (97, 98).

    Municipal arrondissements (13201, 69381, 75101) share their commune's
    département, so no arrondissement mapping is needed here.
    """
    code = f"trim(CAST({column} AS VARCHAR))"
    return (
        f"CASE WHEN left({code}, 2) IN ('97', '98') "
        f"THEN left({code}, 3) ELSE left({code}, 2) END"
    )


def allocate_natural_controls(
    connection: duckdb.DuckDBPyConnection,
    *,
    base_relation: str,
    base_cell_communes_relation: str,
    growth_relation: str,
    variables: Sequence[str],
    department_cells_relation: str | None = None,
    department_growth_relation: str | None = None,
    national_growth_relation: str | None = None,
    contours_expression: str | None = None,
    max_nearest_share: float = 0.01,
) -> dict[str, int]:
    """Apply residence-weighted commune growth to base natural-cell controls.

    A growth unit without a census factor takes its département's growth for
    the same measure (``department_growth_relation``: department, variables;
    spec 6.3); missing département factors use national census growth.
    Cells without commune weights follow ``_fill_missing_natural_growth``.
    """
    variables = tuple(variables)
    if not variables or len(variables) != len(set(variables)):
        raise ValueError("invalid temporal natural-cell variables")
    if national_growth_relation is not None:
        national_growth = _quoted_identifier(national_growth_relation)
        if connection.execute(
            f"SELECT count(*) FROM {national_growth}"
        ).fetchone()[0] != 1:
            raise ValueError("national growth factors must contain one row")
    base = _quoted_identifier(base_relation)
    communes = _quoted_identifier(base_cell_communes_relation)
    growth = _quoted_identifier(growth_relation)
    for relation, required in (
        (base, ("cell_id", "natural_cell_id", *variables)),
        (communes, ("cell_id", "idcom", "growth_unit", "main_residences")),
        (growth, ("commune_code", *variables)),
    ):
        columns = {
            str(row[0])
            for row in connection.execute(
                f"DESCRIBE SELECT * FROM {relation}"
            ).fetchall()
        }
        missing = set(required) - columns
        if missing:
            raise ValueError(
                f"temporal input {relation} lacks columns: "
                f"{', '.join(sorted(missing))}"
            )
    duplicate_growth = connection.execute(
        f"""
        SELECT count(*) FROM (
            SELECT commune_code FROM {growth}
            GROUP BY commune_code HAVING count(*) > 1
        )
        """
    ).fetchone()[0]
    if duplicate_growth:
        raise ValueError("duplicate commune growth factors")
    duplicate_base_cells = connection.execute(
        f"""
        SELECT count(*) FROM (
            SELECT cell_id FROM {base}
            GROUP BY cell_id HAVING count(*) > 1
        )
        """
    ).fetchone()[0]
    if duplicate_base_cells:
        raise ValueError("duplicate base natural-cell controls by cell")
    duplicate_commune_cells = connection.execute(
        f"""
        SELECT count(*) FROM (
            SELECT cell_id, idcom FROM {communes}
            GROUP BY cell_id, idcom HAVING count(*) > 1
        )
        """
    ).fetchone()[0]
    if duplicate_commune_cells:
        raise ValueError("duplicate base cell-commune rows")
    invalid_residences = connection.execute(
        f"""
        SELECT count(*) FROM {communes}
        WHERE cell_id IS NULL OR idcom IS NULL
            OR trim(CAST(idcom AS VARCHAR)) = ''
            OR growth_unit IS NULL
            OR trim(CAST(growth_unit AS VARCHAR)) = ''
            OR try_cast(main_residences AS DOUBLE) IS NULL
            OR NOT isfinite(try_cast(main_residences AS DOUBLE))
            OR try_cast(main_residences AS DOUBLE) < 0
        """
    ).fetchone()[0]
    if invalid_residences:
        raise ValueError("invalid base-year cell-commune residence weights")
    invalid_controls = " OR ".join(
        f"try_cast({_quoted_identifier(name)} AS DOUBLE) IS NULL "
        f"OR NOT isfinite(try_cast({_quoted_identifier(name)} AS DOUBLE)) "
        f"OR try_cast({_quoted_identifier(name)} AS DOUBLE) < 0"
        for name in variables
    )
    invalid_base = connection.execute(
        f"""
        SELECT count(*) FROM {base}
        WHERE cell_id IS NULL OR natural_cell_id IS NULL
            OR trim(CAST(natural_cell_id AS VARCHAR)) = ''
            OR {invalid_controls}
        """
    ).fetchone()[0]
    if invalid_base:
        raise ValueError("invalid base natural-cell controls")
    connection.execute(
        f"""
        CREATE OR REPLACE TEMP TABLE _temporal_natural_growth_weights AS
        SELECT b.natural_cell_id,
            c.growth_unit AS commune_code,
            sum(try_cast(c.main_residences AS DOUBLE)) AS main_residences
        FROM {base} b
        JOIN {communes} c USING (cell_id)
        GROUP BY b.natural_cell_id, c.growth_unit
        """
    )
    missing_units = connection.execute(
        f"""
        SELECT DISTINCT w.commune_code FROM _temporal_natural_growth_weights w
        LEFT JOIN {growth} g USING (commune_code)
        WHERE g.commune_code IS NULL
        """
    ).fetchall()
    department_growth_units = 0
    national_growth_units = 0
    if missing_units:
        if department_growth_relation is None and national_growth_relation is None:
            raise ValueError(
                f"{len(missing_units)} base natural-cell growth units "
                "lack growth factors"
            )
        department_join = ""
        national_join = ""
        if department_growth_relation is not None:
            department_growth = _quoted_identifier(department_growth_relation)
            if connection.execute(
                f"SELECT count(*) FROM (SELECT department FROM {department_growth} "
                "GROUP BY department HAVING count(*) > 1)"
            ).fetchone()[0]:
                raise ValueError("duplicate department growth factors")
            department_join = f"LEFT JOIN {department_growth} d USING (department)"
        if national_growth_relation is not None:
            national_growth = _quoted_identifier(national_growth_relation)
            national_join = f"CROSS JOIN {national_growth} n"

        def valid_department(name: str) -> str:
            if department_growth_relation is None:
                return "false"
            value = f"try_cast(d.{_quoted_identifier(name)} AS DOUBLE)"
            return f"({value} IS NOT NULL AND isfinite({value}) AND {value} >= 0)"

        national_used = " OR ".join(
            f"NOT {valid_department(name)}" for name in variables
        )
        fallback_fields = ", ".join(
            f"CASE WHEN {valid_department(name)} THEN "
            + (
                f"try_cast(d.{_quoted_identifier(name)} AS DOUBLE)"
                if department_growth_relation is not None else "NULL::DOUBLE"
            )
            + " ELSE "
            + (
                f"try_cast(n.{_quoted_identifier(name)} AS DOUBLE)"
                if national_growth_relation is not None else "NULL::DOUBLE"
            )
            + f" END AS {_quoted_identifier(name)}"
            for name in variables
        )
        connection.execute(
            f"""
            CREATE OR REPLACE TEMP TABLE _temporal_unit_growth_fallback AS
            SELECT m.commune_code, {fallback_fields},
                ({national_used}) AS used_national
            FROM (
                SELECT DISTINCT w.commune_code,
                    {_department_sql("w.commune_code")} AS department
                FROM _temporal_natural_growth_weights w
                LEFT JOIN {growth} g USING (commune_code)
                WHERE g.commune_code IS NULL
            ) m
            {department_join}
            {national_join}
            """
        )
        department_growth_units, national_growth_units = connection.execute(
            "SELECT count(*) FILTER (WHERE NOT used_national), "
            "count(*) FILTER (WHERE used_national) "
            "FROM _temporal_unit_growth_fallback"
        ).fetchone()
        growth_columns = ", ".join(
            _quoted_identifier(name) for name in ("commune_code", *variables)
        )
        connection.execute(
            f"CREATE OR REPLACE TEMP TABLE _temporal_natural_unit_growth AS "
            f"SELECT {growth_columns} FROM {growth} UNION ALL "
            f"SELECT {growth_columns} FROM _temporal_unit_growth_fallback"
        )
        growth = "_temporal_natural_unit_growth"
    checks = []
    for name in variables:
        value = f"try_cast({_quoted_identifier(name)} AS DOUBLE)"
        checks.extend((
            f"count(*) FILTER (WHERE {value} IS NULL)",
            f"count(*) FILTER (WHERE NOT isfinite({value}))",
            f"count(*) FILTER (WHERE {value} < 0)",
        ))
    counts = connection.execute(
        f"SELECT {', '.join(checks)} FROM {growth}"
    ).fetchone()
    errors = [
        f"{name}: {kind}={count}"
        for index, name in enumerate(variables)
        for kind, count in zip(
            ("null", "nonfinite", "negative"),
            counts[index * 3:index * 3 + 3],
            strict=True,
        )
        if count
    ]
    if errors:
        message = "invalid natural-cell growth factors: " + "; ".join(errors)
        logger.error(message)
        raise ValueError(message)
    factors = ",\n".join(
        f"CASE WHEN sum(w.main_residences) > 0 "
        f"THEN sum(w.main_residences * try_cast("
        f"g.{_quoted_identifier(name)} AS DOUBLE)) / sum(w.main_residences) "
        f"ELSE avg(try_cast(g.{_quoted_identifier(name)} AS DOUBLE)) END "
        f"AS {_quoted_identifier(name)}"
        for name in variables
    )
    connection.execute(
        f"""
        CREATE OR REPLACE TEMP TABLE _temporal_natural_growth_factors AS
        SELECT w.natural_cell_id, {factors},
            sum(w.main_residences) AS base_main_residences
        FROM _temporal_natural_growth_weights w
        JOIN {growth} g USING (commune_code)
        GROUP BY w.natural_cell_id
        """
    )
    department_cells = _fill_missing_natural_growth(
        connection,
        base=base,
        communes=communes,
        growth=growth,
        variables=variables,
        department_cells_relation=department_cells_relation,
        department_growth_relation=department_growth_relation,
        national_growth_relation=national_growth_relation,
        contours_expression=contours_expression,
        max_nearest_share=max_nearest_share,
    )
    base_totals = ",\n".join(
        f"sum(try_cast({_quoted_identifier(name)} AS DOUBLE)) "
        f"AS {_quoted_identifier(name)}"
        for name in variables
    )
    target_values = ",\n".join(
        f"b.{_quoted_identifier(name)} * "
        f"f.{_quoted_identifier(name)} AS {_quoted_identifier(name)}"
        for name in variables
    )
    connection.execute(
        f"""
        CREATE OR REPLACE TEMP TABLE _temporal_natural_controls AS
        WITH base AS (
            SELECT natural_cell_id,
                try_cast(regexp_extract(
                    natural_cell_id, 'RES([0-9]+)m', 1
                ) AS BIGINT) AS natural_cell_size_m,
                {base_totals}
            FROM {base}
            GROUP BY natural_cell_id
        )
        SELECT b.natural_cell_id, b.natural_cell_size_m, {target_values}
        FROM base b
        JOIN _temporal_natural_growth_factors f USING (natural_cell_id)
        """
    )
    invalid_size = int(connection.execute(
        """
        SELECT count(*) FROM _temporal_natural_controls
        WHERE natural_cell_size_m IS NULL OR natural_cell_size_m <= 0
        """
    ).fetchone()[0])
    if invalid_size:
        raise ValueError("base natural cells have invalid resolutions")
    invalid_targets = " OR ".join(
        f"NOT isfinite({_quoted_identifier(name)}) "
        f"OR {_quoted_identifier(name)} < 0"
        for name in variables
    )
    if connection.execute(
        "SELECT count(*) FROM _temporal_natural_controls "
        f"WHERE {invalid_targets}"
    ).fetchone()[0]:
        raise ValueError("grown natural-cell controls are not finite")
    unweighted_cells = int(connection.execute(
        """
        SELECT count(*) FROM _temporal_natural_growth_factors
        WHERE base_main_residences = 0
        """
    ).fetchone()[0])
    return {
        "natural_cells": int(connection.execute(
            "SELECT count(*) FROM _temporal_natural_controls"
        ).fetchone()[0]),
        "equal_growth_weight_cells": unweighted_cells,
        "department_growth_units": department_growth_units,
        "national_growth_units": national_growth_units,
        **department_cells,
    }


def _fill_missing_natural_growth(
    connection: duckdb.DuckDBPyConnection,
    *,
    base: str,
    communes: str,
    growth: str,
    variables: tuple[str, ...],
    department_cells_relation: str | None,
    department_growth_relation: str | None,
    national_growth_relation: str | None,
    contours_expression: str | None = None,
    individual_variable: str = "ind",
    max_nearest_share: float = 0.01,
) -> dict[str, int]:
    """Give natural cells without commune weights a département's growth.

    The département comes from, in order: the commune codes of the cell's
    200 m cells (``department_cells_relation``: cell_id, idcom; the majority
    département), the commune containing the cell centre, then the nearest
    commune (``contours_expression``: SQL table with ``departement`` and a
    WGS84 ``geom``). Its growth is the base-residence-weighted mean over its
    growth units. Returns the cells per level. Raises when nearest-level cells
    hold more than ``max_nearest_share`` of a département's individuals.
    """
    counts = {
        "department_growth_cells": 0,
        "national_growth_cells": 0,
        "department_by_commune_cells": 0,
        "department_by_centre_cells": 0,
        "department_by_nearest_cells": 0,
    }
    missing = int(connection.execute(
        f"""
        SELECT count(*) FROM (SELECT DISTINCT natural_cell_id FROM {base}) b
        LEFT JOIN _temporal_natural_growth_factors f USING (natural_cell_id)
        WHERE f.natural_cell_id IS NULL
        """
    ).fetchone()[0])
    if not missing:
        return counts

    def department(column: str) -> str:
        return _department_sql(column)

    if department_cells_relation is None:
        raise ValueError(
            f"{missing} base natural cells lack commune growth weights"
        )
    cells = _quoted_identifier(department_cells_relation)
    connection.execute(
        f"""
        CREATE OR REPLACE TEMP TABLE _temporal_natural_missing_department AS
        WITH missing AS (
            SELECT DISTINCT b.natural_cell_id FROM {base} b
            LEFT JOIN _temporal_natural_growth_factors f
                USING (natural_cell_id)
            WHERE f.natural_cell_id IS NULL
        ), votes AS (
            SELECT b.natural_cell_id, {department("d.idcom")} AS department,
                count(DISTINCT b.cell_id) AS cells
            FROM {base} b
            JOIN missing m USING (natural_cell_id)
            JOIN {cells} d USING (cell_id)
            WHERE d.idcom IS NOT NULL AND trim(CAST(d.idcom AS VARCHAR)) <> ''
            GROUP BY b.natural_cell_id, department
        )
        SELECT natural_cell_id, department, 'commune' AS level FROM (
            SELECT *, row_number() OVER (
                PARTITION BY natural_cell_id ORDER BY cells DESC, department
            ) AS rank FROM votes
        ) WHERE rank = 1
        """
    )
    if contours_expression is not None:
        connection.execute(
            f"""
            CREATE OR REPLACE TEMP TABLE _temporal_natural_centres AS
            SELECT DISTINCT b.natural_cell_id,
                ST_Transform(ST_Point(
                    try_cast(regexp_extract(b.natural_cell_id,
                        'E([0-9]+)$', 1) AS DOUBLE) + res / 2.0,
                    try_cast(regexp_extract(b.natural_cell_id,
                        'N([0-9]+)E', 1) AS DOUBLE) + res / 2.0
                ), 'EPSG:3035', 'EPSG:4326', always_xy := true) AS pt
            FROM (
                SELECT natural_cell_id,
                    try_cast(regexp_extract(natural_cell_id,
                        'RES([0-9]+)m', 1) AS DOUBLE) AS res
                FROM {base}
            ) b
            WHERE b.natural_cell_id NOT IN (
                SELECT natural_cell_id FROM _temporal_natural_growth_factors
                UNION SELECT natural_cell_id
                FROM _temporal_natural_missing_department
            ) AND res IS NOT NULL
            """
        )
        connection.execute(
            f"""
            INSERT INTO _temporal_natural_missing_department
            SELECT p.natural_cell_id, min(c.departement), 'centre'
            FROM _temporal_natural_centres p
            JOIN {contours_expression} c ON ST_Contains(c.geom, p.pt)
            GROUP BY p.natural_cell_id
            """
        )
        connection.execute(
            f"""
            INSERT INTO _temporal_natural_missing_department
            SELECT p.natural_cell_id,
                arg_min(c.departement, ST_Distance(c.geom, p.pt)), 'nearest'
            FROM _temporal_natural_centres p, {contours_expression} c
            WHERE p.natural_cell_id NOT IN (
                SELECT natural_cell_id FROM _temporal_natural_missing_department
            )
            GROUP BY p.natural_cell_id
            """
        )
    level_counts = dict(connection.execute(
        "SELECT level, count(*) FROM _temporal_natural_missing_department "
        "GROUP BY level"
    ).fetchall())
    counts["department_by_commune_cells"] = int(level_counts.get("commune", 0))
    counts["department_by_centre_cells"] = int(level_counts.get("centre", 0))
    counts["department_by_nearest_cells"] = int(level_counts.get("nearest", 0))
    if counts["department_by_nearest_cells"] and (
        individual_variable in variables
    ):
        ind = _quoted_identifier(individual_variable)
        excess = connection.execute(
            f"""
            WITH totals AS (
                SELECT department, sum(ind) AS individuals FROM (
                    SELECT b.cell_id, any_value(try_cast(b.{ind} AS DOUBLE))
                        AS ind, min({department("c.growth_unit")}) AS department
                    FROM {base} b JOIN {communes} c USING (cell_id)
                    GROUP BY b.cell_id
                ) GROUP BY department
            ), nearest AS (
                SELECT m.department,
                    sum(try_cast(b.{ind} AS DOUBLE)) AS individuals
                FROM _temporal_natural_missing_department m
                JOIN {base} b USING (natural_cell_id)
                WHERE m.level = 'nearest' GROUP BY m.department
            )
            SELECT n.department, n.individuals / (t.individuals + n.individuals)
            FROM nearest n LEFT JOIN totals t USING (department)
            WHERE n.individuals > ? * (coalesce(t.individuals, 0)
                + n.individuals)
            """,
            [max_nearest_share],
        ).fetchall()
        if excess:
            raise ValueError(
                "nearest-department growth holds more than "
                f"{max_nearest_share:.0%} of the individuals of "
                + ", ".join(str(row[0]) for row in excess)
            )
    averages = ",\n".join(
        f"CASE WHEN sum(u.weight) > 0 THEN sum(u.weight * try_cast("
        f"g.{_quoted_identifier(name)} AS DOUBLE)) / sum(u.weight) "
        f"ELSE avg(try_cast(g.{_quoted_identifier(name)} AS DOUBLE)) END "
        f"AS {_quoted_identifier(name)}"
        for name in variables
    )
    connection.execute(
        f"""
        CREATE OR REPLACE TEMP TABLE _temporal_department_growth AS
        WITH units AS (
            SELECT growth_unit AS commune_code,
                sum(try_cast(main_residences AS DOUBLE)) AS weight
            FROM {communes} GROUP BY growth_unit
        )
        SELECT {department("g.commune_code")} AS department, {averages}
        FROM {growth} g LEFT JOIN units u USING (commune_code)
        GROUP BY department
        """
    )
    department_join = (
        f"LEFT JOIN {_quoted_identifier(department_growth_relation)} c "
        "USING (department)"
        if department_growth_relation is not None else ""
    )
    national_join = (
        f"CROSS JOIN {_quoted_identifier(national_growth_relation)} n"
        if national_growth_relation is not None else ""
    )

    def valid(alias: str, name: str) -> str:
        value = f"try_cast({alias}.{_quoted_identifier(name)} AS DOUBLE)"
        return f"({value} IS NOT NULL AND isfinite({value}) AND {value} >= 0)"

    fields = []
    uses_national = []
    for name in variables:
        field = _quoted_identifier(name)
        local = valid("d", name)
        census = valid("c", name) if department_growth_relation else "false"
        national = f"n.{field}" if national_growth_relation else "NULL::DOUBLE"
        census_value = f"c.{field}" if department_growth_relation else "NULL::DOUBLE"
        fields.append(
            f"CASE WHEN {local} THEN d.{field} WHEN {census} THEN {census_value} "
            f"ELSE {national} END AS {field}"
        )
        uses_national.append(f"(NOT {local} AND NOT {census})")
    connection.execute(f"""
        CREATE OR REPLACE TEMP TABLE _temporal_natural_missing_growth AS
        SELECT b.natural_cell_id, {", ".join(fields)},
               ({" OR ".join(uses_national)}) AS used_national
        FROM (
            SELECT DISTINCT b.natural_cell_id FROM {base} b
            LEFT JOIN _temporal_natural_growth_factors f USING (natural_cell_id)
            WHERE f.natural_cell_id IS NULL
        ) b
        LEFT JOIN _temporal_natural_missing_department m USING (natural_cell_id)
        LEFT JOIN _temporal_department_growth d USING (department)
        {department_join}
        {national_join}
    """)
    invalid = " OR ".join(
        f"NOT {valid('g', name)}" for name in variables
    )
    if connection.execute(
        f"SELECT count(*) FROM _temporal_natural_missing_growth g WHERE {invalid}"
    ).fetchone()[0]:
        raise ValueError("missing or invalid national natural-cell growth factors")
    counts["national_growth_cells"] = int(connection.execute(
        "SELECT count(*) FROM _temporal_natural_missing_growth WHERE used_national"
    ).fetchone()[0])
    connection.execute("""
        INSERT INTO _temporal_natural_growth_factors
        SELECT * EXCLUDE (used_national), NULL
        FROM _temporal_natural_missing_growth
    """)
    unresolved = int(connection.execute(
        f"""
        SELECT count(*) FROM (SELECT DISTINCT natural_cell_id FROM {base}) b
        LEFT JOIN _temporal_natural_growth_factors f USING (natural_cell_id)
        WHERE f.natural_cell_id IS NULL
        """
    ).fetchone()[0])
    if unresolved:
        raise ValueError(
            f"{unresolved} base natural cells lack commune growth weights "
            "and a department growth"
        )
    counts["department_growth_cells"] = missing - counts["national_growth_cells"]
    return counts


def _natural_age_adjustment_distribution(
    connection: duckdb.DuckDBPyConnection,
) -> dict[str, object]:
    """Summarize pre-IPF age-margin factors across natural cells."""
    decile_probabilities = tuple(range(10, 100, 10))
    row = connection.execute(
        "SELECT quantile_cont(adjustment, 0.5), "
        + ", ".join(
            f"quantile_cont(adjustment, {percentile / 100})"
            for percentile in decile_probabilities
        )
        + ", count(*) FILTER (WHERE adjustment < 0.5), "
        "count(*) FILTER (WHERE adjustment > 2.0) "
        "FROM _temporal_natural_adjustment"
    ).fetchone()
    if row[0] is None:
        raise ValueError("natural-cell age adjustment distribution is empty")
    return {
        "median": float(row[0]),
        "deciles": {
            f"p{percentile}": float(row[index + 1])
            for index, percentile in enumerate(decile_probabilities)
        },
        "below_0_5": int(row[-2]),
        "above_2": int(row[-1]),
    }


def _natural_downscale_fallback_cell_counts(
    fallback_summary: Mapping[str, Mapping[str, int | float]],
) -> dict[str, int]:
    """Count only cells using dwellings or Filosofi household fallback weights."""
    return {
        method: int(fallback_summary.get(method, {}).get("cells", 0))
        for method in ("dwellings", "filosofi_households")
    }


def write_temporal_product(
    connection: duckdb.DuckDBPyConnection,
    *,
    base_relation: str,
    growth_relation: str,
    weights_relation: str,
    target_cells_relation: str,
    variables: Sequence[str],
    age_variables: Sequence[str],
    output_path: Path,
    summary_path: Path,
    variant: str,
    allocation: str = "commune",
    config_path: str | Path = "config/origins.yaml",
    units_with_several_communes: int = 0,
    fallbacks: Mapping[str, object] | None = None,
    national: Mapping[str, int] | None = None,
    unmatched_communes: Mapping[str, int] | None = None,
    base_year: int | None = None,
    target_year: int | None = None,
    base_totals: Mapping[str, float] | None = None,
    growth_sources: Mapping[str, Mapping[str, object]] | None = None,
) -> dict[str, object]:
    """Split grown controls and write the temporal product."""
    variables = tuple(variables)
    if variant not in {"a", "b"}:
        raise ValueError("temporal variant must be 'a' or 'b'")
    if allocation not in {"commune", "natural"}:
        raise ValueError("temporal allocation must be 'commune' or 'natural'")
    target_columns = {
        str(row[0])
        for row in connection.execute(
            f"DESCRIBE SELECT * FROM {_quoted_identifier(target_cells_relation)}"
        ).fetchall()
    }
    if not variables or not {
        "cell_id", "natural_cell_id", "natural_cell_size_m"
    }.issubset(target_columns):
        raise ValueError("temporal target cells lack required keys")
    if allocation == "commune":
        allocation_report = allocate_commune_controls(
            connection,
            base_relation=base_relation,
            growth_relation=growth_relation,
            weights_relation=weights_relation,
            variables=variables,
            age_variables=age_variables,
        )
        fields = ", ".join(
            f"coalesce(a.{_quoted_identifier(name)}, 0.0) "
            f"AS {_quoted_identifier(name)}"
            for name in variables
        )
        connection.execute(
            f"""
            CREATE OR REPLACE TEMP TABLE _composition_origins AS
            SELECT t.cell_id, t.natural_cell_id, t.natural_cell_size_m, {fields}
            FROM {_quoted_identifier(target_cells_relation)} t
            LEFT JOIN _temporal_target_cells a USING (cell_id)
            ORDER BY t.cell_id
            """
        )
    else:
        columns = {
            str(row[0])
            for row in connection.execute(
                "DESCRIBE SELECT * FROM _composition_origins"
            ).fetchall()
        }
        missing = {"cell_id", "natural_cell_id", *variables} - columns
        if missing:
            raise ValueError(
                "natural temporal allocation lacks columns: "
                + ", ".join(sorted(missing))
            )
        allocation_report = {
            "unmatched_base_communes": 0,
            "unmatched_target_communes": 0,
            "age_adjusted_communes": 0,
            "age_adjustment_min": 1.0,
            "age_adjustment_max": 1.0,
        }
    natural_adjustment = {
        "adjusted_natural_cells": 0,
        "minimum": 1.0,
        "maximum": 1.0,
    }
    ipf_failures: dict[str, str] = {}
    if age_variables:
        age_sum = " + ".join(
            _quoted_identifier(name) for name in age_variables
        )
        connection.execute(
            f"""
            CREATE OR REPLACE TEMP TABLE _temporal_natural_margins AS
            SELECT natural_cell_id, sum(ind) AS individuals,
                sum({age_sum}) AS age_total
            FROM _composition_origins
            GROUP BY natural_cell_id
            """
        )
        unsupported = int(connection.execute(
            """
            SELECT count(*) FROM _temporal_natural_margins
            WHERE age_total = 0 AND individuals > 0
            """
        ).fetchone()[0])
        if unsupported:
            raise ValueError("positive individuals have no age margin support")
        connection.execute(
            """
            CREATE OR REPLACE TEMP TABLE _temporal_natural_adjustment AS
            SELECT natural_cell_id,
                CASE WHEN age_total > 0 THEN individuals / age_total
                    ELSE 1.0 END AS adjustment
            FROM _temporal_natural_margins
            """
        )
        for name in age_variables:
            column = _quoted_identifier(name)
            connection.execute(
                f"""
                UPDATE _composition_origins AS dst
                SET {column} = dst.{column} * src.adjustment
                FROM _temporal_natural_adjustment AS src
                WHERE dst.natural_cell_id = src.natural_cell_id
                """
            )
        adjustment_stats = connection.execute(
            """
            SELECT count(*) FILTER (WHERE abs(adjustment - 1.0) > 1e-12),
                min(adjustment), max(adjustment)
            FROM _temporal_natural_adjustment
            """
        ).fetchone()
        cell_distribution = _natural_age_adjustment_distribution(connection)
        natural_adjustment = {
            "adjusted_natural_cells": int(adjustment_stats[0] or 0),
            "minimum": float(adjustment_stats[1] or 1.0),
            "maximum": float(adjustment_stats[2] or 1.0),
            "cell_distribution": cell_distribution,
        }
        from landgrid.origins.composition import balance_age_groups

        config = load_origins_config(config_path)
        ipf_failures = balance_age_groups(
            connection,
            tuple(age_variables),
            tolerance=config.downscale.ipf_tolerance,
            max_iterations=config.downscale.ipf_max_iterations,
        )
    if ipf_failures:
        raise RuntimeError(
            f"temporal age IPF failed for {len(ipf_failures)} natural cells"
        )
    totals_row = connection.execute(
        "SELECT "
        + ", ".join(
            f"sum({_quoted_identifier(name)}) AS {_quoted_identifier(name)}"
            for name in variables
        )
        + " FROM _composition_origins"
    ).fetchone()
    totals = {
        name: float(value or 0.0)
        for name, value in zip(variables, totals_row, strict=True)
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    summary_path.parent.mkdir(parents=True, exist_ok=True)
    temporary_output = output_path.with_suffix(".tmp.parquet")
    write_parquet(
        connection, "SELECT * FROM _composition_origins", temporary_output
    )
    replace_with_retry(temporary_output, output_path)
    summary: dict[str, object] = {
        "variant": variant,
        "allocation": allocation,
        "totals": totals,
        "units_with_several_communes": units_with_several_communes,
        "fallbacks": dict(fallbacks or {}),
        "unmatched_communes": {
            "base": allocation_report["unmatched_base_communes"],
            "target": allocation_report["unmatched_target_communes"],
        },
        "age_margin_adjustment": {
            "adjusted_units": allocation_report["age_adjusted_communes"],
            "unit_minimum": allocation_report["age_adjustment_min"],
            "unit_maximum": allocation_report["age_adjustment_max"],
            **natural_adjustment,
        },
    }
    if base_totals is not None:
        if base_year is None or target_year is None:
            raise ValueError("temporal total comparison requires both years")
        summary["totals_by_variable"] = {
            name: {
                f"base_{base_year}": float(base_totals[name]),
                f"target_{target_year}": totals[name],
                "change": totals[name] - float(base_totals[name]),
            }
            for name in variables
        }
    if growth_sources is not None:
        source_summaries = {}
        for name, source in growth_sources.items():
            summary_source = dict(source)
            if base_totals is not None:
                base_total = float(base_totals[name])
                target_total = totals[name]
                summary_source["grid_growth"] = {
                    f"base_{base_year}": base_total,
                    f"target_{target_year}": target_total,
                    "factor": (
                        target_total / base_total if base_total > 0 else None
                    ),
                }
            source_summaries[name] = summary_source
        summary["growth_sources"] = source_summaries
    if national is not None:
        summary["national"] = dict(national)
    if unmatched_communes is not None:
        summary["unmatched_communes"] = {
            **summary["unmatched_communes"],
            **unmatched_communes,
        }
    temporary_summary = summary_path.with_suffix(".tmp.json")
    temporary_summary.write_text(
        json.dumps(summary, indent=2, sort_keys=True), encoding="utf-8"
    )
    replace_with_retry(temporary_summary, summary_path)
    return summary


def _load_temporal_census_2023(
    connection: duckdb.DuckDBPyConnection,
    config: OriginsConfig,
) -> str:
    """Load configured 2023 census selectors into normalized commune measures."""
    census = config.census[2023]
    required = (
        census.geography_type_column,
        census.geography_type,
        census.time_period_column,
        census.time_period,
        census.table_column,
        census.dataset_column,
        census.measure_column,
        census.observation_value_column,
    )
    if census.format != "parquet" or any(value is None for value in required):
        raise ValueError("incomplete 2023 temporal census configuration")
    selectors = census.temporal_measures
    expected = {
        "individuals", "households", "under_15", "age_6_10", "age_11_14",
        "age_15_17", "age_18_24", "age_25_39", "age_40_54", "age_55_64",
        "age_65_79", "age_80p",
    }
    if set(selectors) != expected:
        raise ValueError("incomplete 2023 temporal census measure selectors")

    table_column = _quoted_identifier(census.table_column)
    dataset_column = _quoted_identifier(census.dataset_column)
    measure_column = _quoted_identifier(census.measure_column)
    selector_conditions = [
        f"(CAST({table_column} AS VARCHAR) = ? "
        f"AND CAST({dataset_column} AS VARCHAR) = ? "
        f"AND CAST({measure_column} AS VARCHAR) = ?)"
        for _ in selectors
    ]
    selector_parameters = [
        value
        for name in selectors
        for value in (
            selectors[name]["table_id"],
            selectors[name]["dataset_id"],
            selectors[name]["measure"],
        )
    ]
    case_expression = " ".join(
        f"WHEN {condition} THEN '{name}'"
        for name, condition in zip(
            selectors, selector_conditions, strict=True
        )
    )
    where_selectors = " OR ".join(selector_conditions)
    geography = _quoted_identifier(census.geography_column)
    geography_type = _quoted_identifier(census.geography_type_column)
    period = _quoted_identifier(census.time_period_column)
    value_column = _quoted_identifier(census.observation_value_column)
    connection.execute(
        f"""
        CREATE OR REPLACE TEMP TABLE _temporal_census_2023_rows AS
        SELECT regexp_extract(
                CAST({geography} AS VARCHAR), '([0-9A-Z]{{5}})$', 1
            ) AS commune_code,
            CASE {case_expression} END AS measure_name,
            try_cast({value_column} AS DOUBLE) AS value
        FROM read_parquet(?)
        WHERE CAST({geography_type} AS VARCHAR) = ?
            AND CAST({period} AS VARCHAR) = ?
            AND ({where_selectors})
        """,
        [
            *selector_parameters,
            census.path,
            census.geography_type,
            census.time_period,
            *selector_parameters,
        ],
    )
    duplicates = int(connection.execute(
        """
        SELECT count(*) FROM (
            SELECT commune_code, measure_name
            FROM _temporal_census_2023_rows
            WHERE commune_code <> ''
            GROUP BY commune_code, measure_name
            HAVING count(*) > 1
        )
        """
    ).fetchone()[0])
    if duplicates:
        raise ValueError(
            "2023 temporal census selectors must yield one row per "
            "commune and measure"
        )
    projections = ", ".join(
        f"max(value) FILTER (WHERE measure_name = '{name}') "
        f"AS {_quoted_identifier(name)}"
        for name in selectors
    )
    connection.execute(
        f"""
        CREATE OR REPLACE TEMP TABLE _temporal_census_2023_selected AS
        SELECT commune_code, {projections}
        FROM _temporal_census_2023_rows
        WHERE commune_code <> ''
        GROUP BY commune_code
        """
    )
    connection.execute(
        """
        CREATE OR REPLACE TEMP TABLE _temporal_census_2023 AS
        SELECT commune_code, individuals, households,
            under_15 - age_6_10 - age_11_14 AS age_0_5,
            age_6_10,
            age_11_14 + age_15_17 AS age_11_17,
            age_18_24, age_25_39, age_40_54, age_55_64,
            age_65_79, age_80p
        FROM _temporal_census_2023_selected
        """
    )
    return "_temporal_census_2023"


def _temporal_census_source_label(
    measure: str,
    source_columns: Mapping[str, str],
    target_selectors: Mapping[str, Mapping[str, str]],
) -> str:
    """Describe the configured 2021-to-2023 census measures for one basis."""
    derived = {
        "age_0_5": (("under_15", "age_6_10", "age_11_14"), "-"),
        "age_11_17": (("age_11_14", "age_15_17"), "+"),
    }
    if measure in derived:
        parts, operator = derived[measure]
        source = f" {operator} ".join(source_columns[name] for name in parts)
        target_parts = [
            f"{target_selectors[name]['measure']} "
            f"({target_selectors[name]['table_id']} / "
            f"{target_selectors[name]['dataset_id']})"
            for name in parts
        ]
        return f"{source} -> {f' {operator} '.join(target_parts)}"
    if measure not in source_columns or measure not in target_selectors:
        raise ValueError(f"no census source label for measure {measure}")
    selector = target_selectors[measure]
    return (
        f"{source_columns[measure]} -> {selector['measure']} "
        f"({selector['table_id']} / {selector['dataset_id']})"
    )


def _temporal_census_growth_summary(
    connection: duckdb.DuckDBPyConnection,
    *,
    measure: str,
    scope_relation: str,
) -> dict[str, int | float | None]:
    """Summarize valid census growth for one measure over the run's units."""
    source_column = _quoted_identifier(f"source_{measure}")
    target_column = _quoted_identifier(f"target_{measure}")
    valid_pair = (
        f"isfinite(i.{source_column}) AND isfinite(i.{target_column}) "
        f"AND i.{source_column} >= 0 AND i.{target_column} >= 0 "
        "AND isfinite(s.share) AND s.share >= 0 AND s.share <= 1"
    )
    run_units = int(connection.execute(
        f"SELECT count(*) FROM {_quoted_identifier(scope_relation)}"
    ).fetchone()[0])
    row = connection.execute(
        f"""
        SELECT count(*) FILTER (WHERE {valid_pair}),
            sum(i.{source_column} * s.share) FILTER (WHERE {valid_pair}),
            sum(i.{target_column} * s.share) FILTER (WHERE {valid_pair}),
            count(*) FILTER (WHERE s.share IS NULL)
        FROM _temporal_growth_inputs i
        JOIN {_quoted_identifier(scope_relation)} s USING (unit_id)
        """
    ).fetchone()
    valid_units = int(row[0] or 0)
    source_total = float(row[1]) if row[1] is not None else None
    target_total = float(row[2]) if row[2] is not None else None
    return {
        "run_units": run_units,
        "valid_units": valid_units,
        "missing_residence_share_units": int(row[3]),
        "source_total": source_total,
        "target_total": target_total,
        "factor": (
            target_total / source_total
            if source_total is not None and source_total > 0
            and target_total is not None
            else None
        ),
    }


def _load_stable_temporal_code_units(
    connection: duckdb.DuckDBPyConnection,
    *,
    config: OriginsConfig,
    base_cell_communes_path: Path,
) -> None:
    """Build the same COG-connected unit map used by FF cell-commune outputs."""
    years = sorted(
        {
            year
            for vintage in config.vintages
            for year in (vintage - 1, vintage)
        }
        | set(config.grid_years)
    )
    edges = tuple(
        edge
        for year in years
        for edge in load_cog_passage_edges(
            config.cog_passage_path,
            source_year=year,
            target_year=config.cog_target_year,
        )
    )
    code_to_unit = build_stable_growth_units(edges).code_to_unit
    connection.register("_temporal_cog_units_input", pa.table({
        "commune_code": list(code_to_unit),
        "unit_id": list(code_to_unit.values()),
    }))
    try:
        unmapped = int(connection.execute(
            """
            SELECT count(DISTINCT idcom)
            FROM read_parquet(?) c
            LEFT JOIN _temporal_cog_units_input m
                ON c.idcom = m.commune_code
            WHERE m.commune_code IS NULL
            """,
            [str(base_cell_communes_path)],
        ).fetchone()[0])
        mismatched = int(connection.execute(
            """
            SELECT count(DISTINCT c.idcom)
            FROM read_parquet(?) c
            JOIN _temporal_cog_units_input m
                ON c.idcom = m.commune_code
            WHERE c.growth_unit <> m.unit_id
            """,
            [str(base_cell_communes_path)],
        ).fetchone()[0])
        if unmapped or mismatched:
            raise ValueError(
                "COG stable units do not match ff_cell_communes base codes "
                f"({unmapped} unmapped, {mismatched} conflicting)"
            )
        connection.execute(
            """
            CREATE OR REPLACE TEMP TABLE _temporal_code_units AS
            SELECT commune_code, unit_id
            FROM _temporal_cog_units_input
            """
        )
    finally:
        connection.unregister("_temporal_cog_units_input")


def build_temporal_origins(
    *,
    base_year: int,
    target_year: int,
    variant: str | None = None,
    allocation: str = "natural",
    config_path: str | Path = "config/origins.yaml",
) -> dict[str, object]:
    """Build the 200 m temporal origins comparison from configured inputs."""
    config = load_origins_config(config_path)
    if variant is None:
        variant = "a" if config.growth_2023 == "census" else "b"
    if (base_year, target_year) not in {(2019, 2021), (2021, 2023)}:
        raise ValueError(
            "the temporal comparison supports base 2019/target 2021 "
            "or base 2021/target 2023"
        )
    if variant not in {"a", "b"}:
        raise ValueError("temporal variant must be 'a' or 'b'")
    if (base_year, target_year) == (2021, 2023) and variant != "a":
        raise ValueError("the 2021-to-2023 temporal comparison uses census growth")
    if allocation not in {"commune", "natural"}:
        raise ValueError("temporal allocation must be 'commune' or 'natural'")
    output_directory = Path(config.report.output_directory)
    base_vintage = config.grid_years[base_year].ff_vintage
    target_vintages = [
        vintage
        for vintage, census_year in config.report.ff_vintage_to_census.items()
        if census_year == target_year
    ]
    if len(target_vintages) != 1:
        raise ValueError(f"no unique FF vintage configured for {target_year}")
    target_vintage = target_vintages[0]
    base_path = output_directory / config.downscale.composition_output_pattern.format(
        year=base_year
    )
    base_composition_metadata_path = output_directory / (
        config.downscale.composition_metadata_pattern.format(year=base_year)
    )
    base_cell_communes_path = output_directory / (
        config.report.ff_cell_communes_pattern.format(vintage=base_vintage)
    )
    base_ff_cells_path = output_directory / (
        config.report.ff_cells_pattern.format(vintage=base_vintage)
    )
    base_ff_natural_path = output_directory / (
        config.report.ff_natural_pattern.format(vintage=base_vintage)
    )
    base_ff_metadata_path = output_directory / (
        config.report.metadata_pattern.format(vintage=base_vintage)
    )
    target_cell_communes_path = output_directory / (
        config.report.ff_cell_communes_pattern.format(vintage=target_vintage)
    )
    target_ff_cells_path = output_directory / (
        config.report.ff_cells_pattern.format(vintage=target_vintage)
    )
    target_ff_metadata_path = output_directory / (
        config.report.metadata_pattern.format(vintage=target_vintage)
    )
    for path in (
        base_path, base_composition_metadata_path, base_cell_communes_path,
        base_ff_cells_path, base_ff_natural_path, base_ff_metadata_path,
        target_cell_communes_path, target_ff_cells_path, target_ff_metadata_path,
    ):
        if not path.is_file():
            raise FileNotFoundError(path)
    base_ff_metadata = json.loads(
        base_ff_metadata_path.read_text(encoding="utf-8")
    )
    target_ff_metadata = json.loads(
        target_ff_metadata_path.read_text(encoding="utf-8")
    )
    base_composition_metadata = json.loads(
        base_composition_metadata_path.read_text(encoding="utf-8")
    )
    # 2023 FF cells are split on the base Filosofi natural-cell grid.
    target_grid_year = (
        target_year if target_year in config.grid_years else base_year
    )
    metadata_mismatches = []
    if base_ff_metadata.get("grid_year") != base_year:
        metadata_mismatches.append(
            f"base FF grid year is {base_ff_metadata.get('grid_year')!r}, "
            f"expected {base_year}"
        )
    if target_ff_metadata.get("grid_year") != target_grid_year:
        metadata_mismatches.append(
            f"target FF grid year is {target_ff_metadata.get('grid_year')!r}, "
            f"expected {target_grid_year}"
        )
    if (
        base_ff_metadata.get("second_home_source")
        != config.vintages[base_vintage].second_home_source
    ):
        metadata_mismatches.append("base FF second-home source is misconfigured")
    if (
        target_ff_metadata.get("second_home_source")
        != config.vintages[target_vintage].second_home_source
    ):
        metadata_mismatches.append("target FF second-home source is misconfigured")
    if not base_ff_metadata.get("signature"):
        metadata_mismatches.append("base FF metadata has no signature")
    if not target_ff_metadata.get("signature"):
        metadata_mismatches.append("target FF metadata has no signature")
    if base_composition_metadata.get("completed") is not True:
        metadata_mismatches.append("base composition is incomplete")
    if (
        base_composition_metadata.get("ff_signature")
        != base_ff_metadata.get("signature")
    ):
        metadata_mismatches.append(
            "base composition FF signature does not match ff_cells "
            f"{base_vintage}"
        )
    if metadata_mismatches:
        raise ValueError(
            "temporal input metadata mismatch: " + "; ".join(metadata_mismatches)
        )
    method_choice_path = output_directory / (
        config.downscale.crossval_choice_pattern.format(
            year=config.downscale.output_year
        )
    )
    if not method_choice_path.is_file():
        raise FileNotFoundError(method_choice_path)
    _, natural_archive = config.filosofi_sources(base_year)
    households_archive, _ = config.filosofi_sources(base_year)
    if not natural_archive.is_file() or not households_archive.is_file():
        missing = (
            natural_archive
            if not natural_archive.is_file()
            else households_archive
        )
        raise FileNotFoundError(missing)
    census_config = config.census[2021]
    census_archive = Path(census_config.path)
    if not census_archive.is_file() or not census_config.member:
        raise FileNotFoundError(census_archive)
    if target_year == 2023 and not Path(config.census[2023].path).is_file():
        raise FileNotFoundError(config.census[2023].path)

    from landgrid.origins.composition import (
        AGE_VARIABLES,
        DIRECT_WEIGHTS,
        REGRESSION_VARIABLES,
        apply_models,
        load_method_choices,
    )
    from landgrid.origins.filosofi import source_csv

    output_path = (
        output_directory / config.downscale.output_pattern.format(year=target_year)
        if (base_year, target_year) == (2021, 2023)
        else output_directory / (
            f"origins_{target_year}_from_{base_year}_{variant}_{allocation}_200m.parquet"
        )
    )
    summary_path = output_path.with_suffix(".json")
    connection, spill = open_restricted_connection(output_directory)
    try:
        base_columns = {
            str(row[0]): str(row[1]).upper().split("(", 1)[0]
            for row in connection.execute(
                "DESCRIBE SELECT * FROM read_parquet(?)", [str(base_path)]
            ).fetchall()
        }
        candidates = tuple(dict.fromkeys((
            "ind", *AGE_VARIABLES, "men", *DIRECT_WEIGHTS,
            *REGRESSION_VARIABLES,
        )))
        variables = tuple(name for name in candidates if name in base_columns)
        age_variables = tuple(name for name in AGE_VARIABLES if name in variables)
        if "ind" not in variables or "men" not in variables:
            raise ValueError("2019 composition grid lacks ind or men")
        if age_variables not in (AGE_VARIABLES, AGE_VARIABLES[:-1]):
            raise ValueError("2019 composition grid has incomplete age groups")
        non_numeric = [
            name for name in variables
            if base_columns[name] not in {
                "DOUBLE", "FLOAT", "DECIMAL", "REAL", "BIGINT", "INTEGER", "HUGEINT"
            }
        ]
        if non_numeric:
            raise ValueError(
                "2019 composition variables must be numeric: "
                + ", ".join(non_numeric)
            )
        age_measure_by_variable = {
            "ind_0_3": "age_0_5",
            "ind_4_5": "age_0_5",
            "ind_6_10": "age_6_10",
            "ind_11_17": "age_11_17",
            "ind_18_24": "age_18_24",
            "ind_25_39": "age_25_39",
            "ind_40_54": "age_40_54",
            "ind_55_64": "age_55_64",
            "ind_65_79": "age_65_79",
            "ind_80p": "age_80p",
        }
        measure_by_variable = {
            name: (
                "individuals" if name == "ind"
                else "households" if name == "men"
                else age_measure_by_variable[name] if name in age_measure_by_variable
                else None
            )
            for name in variables
        }
        denominator_by_variable = {
            name: (
                "individuals"
                if name in age_variables or name == "ind_snv"
                else "households"
            )
            for name in variables
        }
        connection.execute(
            "CREATE OR REPLACE TEMP TABLE _temporal_base_origins AS "
            "SELECT * FROM read_parquet(?)",
            [str(base_path)],
        )
        base_totals: dict[str, float] | None = None
        if target_year == 2023:
            row = connection.execute(
                "SELECT "
                + ", ".join(
                    f"sum({_quoted_identifier(name)}) "
                    f"AS {_quoted_identifier(name)}"
                    for name in variables
                )
                + " FROM _temporal_base_origins"
            ).fetchone()
            base_totals = {
                name: float(value or 0.0)
                for name, value in zip(variables, row, strict=True)
            }
        connection.execute(
            "CREATE OR REPLACE TEMP TABLE _temporal_base_cell_communes AS "
            "SELECT * FROM read_parquet(?)",
            [str(base_cell_communes_path)],
        )
        connection.execute(
            """
            CREATE OR REPLACE TEMP TABLE _temporal_base_shares AS
            WITH cells AS (
                SELECT cell_id, growth_unit, main_residences,
                    sum(main_residences) OVER (PARTITION BY cell_id) AS cell_residences,
                    count(*) OVER (PARTITION BY cell_id) AS commune_count
                FROM _temporal_base_cell_communes
            )
            SELECT cell_id, growth_unit,
                CASE WHEN cell_residences > 0
                    THEN main_residences / cell_residences
                    ELSE 1.0 / commune_count END AS share
            FROM cells
            """
        )
        connection.execute(
            f"""
            CREATE OR REPLACE TEMP TABLE _temporal_base_controls AS
            SELECT s.growth_unit AS commune_code,
                {", ".join(
                    f"sum(try_cast(b.{_quoted_identifier(name)} AS DOUBLE) * s.share) "
                    f"AS {_quoted_identifier(name)}"
                    for name in variables
                )}
            FROM _temporal_base_origins b
            JOIN _temporal_base_shares s USING (cell_id)
            GROUP BY s.growth_unit
            """
        )
        connection.execute(
            """
            CREATE OR REPLACE TEMP TABLE _temporal_target_scope AS
            SELECT cell_id, natural_cell_id,
                try_cast(regexp_extract(
                    natural_cell_id, 'RES([0-9]+)m', 1
                ) AS BIGINT) AS natural_cell_size_m
            FROM read_parquet(?)
            WHERE natural_cell_id IS NOT NULL AND natural_cell_id <> ''
            """,
            [str(target_ff_cells_path)],
        )
        connection.execute(
            """
            CREATE OR REPLACE TEMP TABLE _temporal_run_growth_units AS
            SELECT DISTINCT c.growth_unit AS unit_id
            FROM _temporal_base_cell_communes c
            JOIN _temporal_base_origins b USING (cell_id)
            WHERE c.growth_unit IS NOT NULL AND trim(c.growth_unit) <> ''
            """
        )
        if target_year == 2023:
            connection.execute(
                """
                CREATE OR REPLACE TEMP TABLE _temporal_run_residence_shares AS
                SELECT c.growth_unit AS unit_id,
                    CASE WHEN sum(c.main_residences) > 0 THEN
                        sum(c.main_residences) FILTER (WHERE b.cell_id IS NOT NULL)
                            / sum(c.main_residences)
                    END AS share
                FROM _temporal_base_cell_communes c
                LEFT JOIN _temporal_base_origins b USING (cell_id)
                GROUP BY c.growth_unit
                HAVING count(b.cell_id) > 0
                """
            )
        if allocation == "commune":
            connection.execute(
                f"""
                CREATE OR REPLACE TEMP TABLE _composition_origins AS
                SELECT f.cell_id, f.natural_cell_id, f.natural_cell_size_m,
                    {", ".join(
                        f"coalesce(try_cast(b.{_quoted_identifier(name)} "
                        "AS DOUBLE), 0.0) "
                        f"AS {_quoted_identifier(name)}"
                        for name in variables
                    )}
                FROM _temporal_target_scope f
                LEFT JOIN _temporal_base_origins b USING (cell_id)
                """
            )
        if connection.execute(
            "SELECT count(*) FROM _temporal_target_scope "
            "WHERE natural_cell_size_m IS NULL"
        ).fetchone()[0]:
            raise ValueError("target FF cells have invalid natural-cell sizes")

        with tempfile.TemporaryDirectory(
            prefix="temporal_origins_", dir=output_directory
        ) as directory_name:
            directory = Path(directory_name)
            natural_csv = source_csv(
                natural_archive, "carreaux_nivNaturel_met.csv", directory
            )
            reference_csv = source_csv(
                households_archive, "carreaux_200m_met.csv", directory
            )
            with zipfile.ZipFile(census_archive) as archive:
                try:
                    with archive.open(census_config.member) as source:
                        with (directory / "census_2021.csv").open("wb") as target:
                            shutil.copyfileobj(source, target)
                except KeyError as error:
                    raise ValueError(
                        f"census archive lacks {census_config.member}"
                    ) from error
            census_csv = directory / "census_2021.csv"
            code_column = _quoted_identifier(census_config.geography_column)
            census_delimiter = (census_config.delimiter or ";").replace("'", "''")
            census_tables: dict[int, str] = {}
            source_census_year = max(
                year for year in config.temporal_census_columns
                if year <= base_year
            )
            target_census_year = (
                target_year
                if target_year in config.temporal_census_columns
                else 2023
            )
            census_years = {source_census_year}
            if target_census_year in config.temporal_census_columns:
                census_years.add(target_census_year)
            for year in sorted(census_years):
                mapped_columns = config.temporal_census_columns[year]
                selected = ", ".join(
                    f"try_cast(nullif(replace(trim(CAST("
                    f"{_quoted_identifier(column)} AS VARCHAR)), ',', '.'), '') "
                    f"AS DOUBLE) AS {_quoted_identifier(name)}"
                    for name, column in mapped_columns.items()
                )
                connection.execute(
                    f"""
                    CREATE OR REPLACE TEMP TABLE _temporal_census_{year} AS
                    WITH raw AS (
                        SELECT trim(CAST({code_column} AS VARCHAR)) AS commune_code,
                            {selected}
                        FROM read_csv(
                            ?, delim='{census_delimiter}', header=true,
                            all_varchar=true
                        )
                    )
                    SELECT commune_code, individuals, households,
                        under_15 - age_6_10 - age_11_14 AS age_0_5,
                        age_6_10,
                        age_11_14 + age_15_17 AS age_11_17,
                        age_18_24, age_25_39, age_40_54, age_55_64,
                        age_65_79, age_80p
                    FROM raw
                    WHERE commune_code <> ''
                    """,
                    [str(census_csv)],
                )
                census_tables[year] = f"_temporal_census_{year}"

            if target_year == 2023:
                target_census_relation = _load_temporal_census_2023(
                    connection, config
                )
                _load_stable_temporal_code_units(
                    connection,
                    config=config,
                    base_cell_communes_path=base_cell_communes_path,
                )
            else:
                target_census_relation = census_tables[target_census_year]
                connection.execute(
                    """
                    CREATE OR REPLACE TEMP TABLE _temporal_code_units AS
                    SELECT DISTINCT idcom AS commune_code, growth_unit AS unit_id
                    FROM read_parquet(?)
                    """,
                    [str(base_cell_communes_path)],
                )
            connection.execute(
                """
                CREATE OR REPLACE TEMP TABLE _temporal_ff_unit_growth AS
                WITH source AS (
                    SELECT growth_unit AS unit_id,
                        sum(main_residences) AS source_residences
                    FROM read_parquet(?)
                    GROUP BY growth_unit
                ),
                target AS (
                    SELECT growth_unit AS unit_id,
                        sum(main_residences) AS target_residences
                    FROM read_parquet(?)
                    GROUP BY growth_unit
                )
                SELECT coalesce(s.unit_id, t.unit_id) AS unit_id,
                    s.source_residences, t.target_residences,
                    CASE WHEN s.source_residences > 0
                        THEN coalesce(t.target_residences, 0)
                            / s.source_residences
                        ELSE 1.0 END AS fallback_individual_growth
                FROM source s FULL OUTER JOIN target t USING (unit_id)
                """,
                [str(base_cell_communes_path), str(target_cell_communes_path)],
            )
            ff_units_without_source = int(connection.execute(
                "SELECT count(*) FROM _temporal_ff_unit_growth "
                "WHERE coalesce(source_residences, 0) <= 0"
            ).fetchone()[0])
            if variant == "a":
                growth_report = build_unit_growth_factors(
                    connection,
                    source_relation=census_tables[source_census_year],
                    target_relation=target_census_relation,
                    code_units_relation="_temporal_code_units",
                    scope_relation="_temporal_run_growth_units",
                    variables=variables,
                    measure_by_variable=measure_by_variable,
                    denominator_by_variable=denominator_by_variable,
                    observed_years=target_census_year - source_census_year,
                    projected_years=target_year - base_year,
                    fallback_relation=(
                        "_temporal_ff_unit_growth" if target_year == 2021 else None
                    ),
                    fallback_missing_to_individual=True,
                    min_growth_count=config.min_growth_count,
                    population_2021_relation=census_tables[2021],
                )
            else:
                connection.execute(
                    f"""
                    CREATE OR REPLACE TEMP TABLE _temporal_growth_factors AS
                    SELECT unit_id,
                        {", ".join(
                            "fallback_individual_growth AS "
                            + _quoted_identifier(name)
                            for name in variables
                        )}
                    FROM _temporal_ff_unit_growth
                    """
                )
                growth_report = {
                    "matched_growth_units": int(connection.execute(
                        "SELECT count(*) FROM _temporal_growth_factors"
                    ).fetchone()[0]),
                    "ff_units_without_source": ff_units_without_source,
                    "unmatched_source_codes": 0,
                    "unmatched_target_codes": 0,
                }
            national_growth = growth_report.get("national", growth_report)
            run_growth = growth_report.get("run_scope", {})
            national_fallback_counts = national_growth.get(
                "fallback_to_individual_by_variable", {}
            )
            run_fallback_counts = run_growth.get(
                "fallback_to_individual_by_variable", {}
            )
            run_ff_units_without_source = int(connection.execute(
                """
                SELECT count(*) FROM _temporal_ff_unit_growth f
                SEMI JOIN _temporal_run_growth_units s USING (unit_id)
                WHERE coalesce(f.source_residences, 0) <= 0
                """
            ).fetchone()[0])
            national_growth_counts = {
                "growth_individual_from_ff_units": int(
                    national_growth.get("individual_from_ff_units", 0)
                ),
                "incomplete_growth_units": int(
                    national_growth.get("incomplete_growth_units", 0)
                ),
                "ff_units_without_source": ff_units_without_source,
                **{
                    f"growth_to_individual_{name}": int(count)
                    for name, count in national_fallback_counts.items()
                },
            }
            run_growth_counts = {
                "department_growth_by_variable": run_growth.get(
                    "department_fallback_by_variable", {}
                ),
                "growth_individual_from_ff_units": int(
                    run_growth.get("individual_from_ff_units", 0)
                ),
                "incomplete_growth_units": int(
                    run_growth.get("incomplete_growth_units", 0)
                ),
                "ff_units_without_source": run_ff_units_without_source,
                **{
                    f"growth_to_individual_{name}": int(count)
                    for name, count in run_fallback_counts.items()
                },
            }
            temporal_growth_sources: dict[str, dict[str, object]] | None = None
            if target_year == 2023:
                target_selectors = config.census[2023].temporal_measures
                source_columns = config.temporal_census_columns[2021]
                temporal_growth_sources = {}
                for name in variables:
                    measure = measure_by_variable[name]
                    basis = measure or denominator_by_variable[name]
                    temporal_growth_sources[name] = {
                        "measure": basis,
                        "source": _temporal_census_source_label(
                            basis, source_columns, target_selectors
                        ),
                        "census_growth": _temporal_census_growth_summary(
                            connection,
                            measure=basis,
                            scope_relation="_temporal_run_residence_shares",
                        ),
                        "fallback": (
                            "department, then individuals"
                            if basis != "individuals" else "department"
                        ),
                        "fallback_units": int(
                            run_fallback_counts.get(name, 0)
                        ),
                        "department_fallback": run_growth.get(
                            "department_fallback_by_variable", {}
                        ).get(name),
                    }
            connection.execute(
                """
                CREATE OR REPLACE TEMP TABLE _temporal_growth_for_allocation AS
                SELECT unit_id AS commune_code, * EXCLUDE (unit_id)
                FROM _temporal_growth_factors
                """
            )
            methods = load_method_choices(
                method_choice_path, config.downscale
            )
            if allocation == "natural":
                connection.execute(
                    "CREATE OR REPLACE TEMP TABLE _temporal_department_cells AS "
                    "SELECT cell_id, idcom FROM read_parquet(?) UNION "
                    "SELECT cell_id, idcom FROM read_parquet(?)",
                    [str(base_cell_communes_path),
                     str(target_cell_communes_path)],
                )
                natural_growth_report = allocate_natural_controls(
                    connection,
                    base_relation="_temporal_base_origins",
                    base_cell_communes_relation="_temporal_base_cell_communes",
                    growth_relation="_temporal_growth_for_allocation",
                    variables=variables,
                    department_cells_relation="_temporal_department_cells",
                    department_growth_relation=(
                        "_temporal_department_growth_factors"
                        if variant == "a" else None
                    ),
                    national_growth_relation=(
                        "_temporal_national_growth_factors"
                        if variant == "a" else None
                    ),
                    contours_expression=contours_table(
                        connection, Path(config.report.contours_2021)
                    ),
                )
                natural_controls = connection.execute(
                    "SELECT natural_cell_id AS idcar_nat, "
                    "natural_cell_size_m AS tmaille, "
                    + ", ".join(_quoted_identifier(name) for name in variables)
                    + " FROM _temporal_natural_controls ORDER BY natural_cell_id"
                ).to_arrow_table()
                natural_cell_ids = natural_controls.column(
                    "idcar_nat"
                ).to_pylist()
                from landgrid.origins.composition import apply_direct_weights
                from landgrid.origins.downscale import downscale_natural_cells

                downscale_fallbacks = downscale_natural_cells(
                    connection,
                    natural_controls,
                    target_ff_cells_path,
                    reference_csv,
                    natural_cell_ids,
                    config.downscale.cell_resolution_m,
                )
                connection.execute(
                    f"""
                    CREATE OR REPLACE TEMP TABLE _composition_origins AS
                    SELECT cell_id, natural_cell_id, natural_cell_size_m,
                        {", ".join(
                            _quoted_identifier(name) for name in variables
                        )}
                    FROM _downscaled_origins
                    """
                )
                direct_fallbacks = apply_direct_weights(
                    connection,
                    target_ff_cells_path,
                    config.downscale.cell_resolution_m,
                )
                model_reports = apply_models(
                    connection,
                    natural_csv,
                    base_ff_natural_path,
                    base_ff_cells_path,
                    config.downscale,
                    methods=methods,
                    reference_200m=reference_csv,
                    cross_validate=False,
                    training_origins=base_path,
                    prediction_ff_cells=target_ff_cells_path,
                )
                connection.execute(
                    """
                    CREATE OR REPLACE TEMP TABLE _temporal_natural_scope AS
                    SELECT cell_id, natural_cell_id, natural_cell_size_m
                    FROM _composition_origins
                    """
                )
                units_with_several_communes = int(connection.execute(
                    """
                    SELECT count(*) FROM (
                        SELECT growth_unit
                        FROM _temporal_base_cell_communes
                        GROUP BY growth_unit
                        HAVING count(DISTINCT idcom) > 1
                    )
                    """
                ).fetchone()[0])
                summary = write_temporal_product(
                    connection,
                    base_relation="_temporal_base_controls",
                    growth_relation="_temporal_growth_for_allocation",
                    weights_relation="_temporal_weights_for_allocation",
                    target_cells_relation="_temporal_natural_scope",
                    variables=variables,
                    age_variables=age_variables,
                    output_path=output_path,
                    summary_path=summary_path,
                    variant=variant,
                    allocation="natural",
                    config_path=config_path,
                    units_with_several_communes=units_with_several_communes,
                    base_year=base_year if base_totals is not None else None,
                    target_year=target_year if base_totals is not None else None,
                    base_totals=base_totals,
                    growth_sources=temporal_growth_sources,
                    fallbacks={
                        "natural_cells": natural_growth_report["natural_cells"],
                        "equal_growth_weight_cells": (
                            natural_growth_report["equal_growth_weight_cells"]
                        ),
                        "department_growth_cells": (
                            natural_growth_report["department_growth_cells"]
                        ),
                        "department_growth_units": (
                            natural_growth_report["department_growth_units"]
                        ),
                        "national_growth_cells": (
                            natural_growth_report["national_growth_cells"]
                        ),
                        "national_growth_units": (
                            natural_growth_report["national_growth_units"]
                        ),
                        "department_by_commune_cells": (
                            natural_growth_report["department_by_commune_cells"]
                        ),
                        "department_by_centre_cells": (
                            natural_growth_report["department_by_centre_cells"]
                        ),
                        "department_by_nearest_cells": (
                            natural_growth_report["department_by_nearest_cells"]
                        ),
                        "natural_downscale_fallback_cells": (
                            _natural_downscale_fallback_cell_counts(
                                downscale_fallbacks
                            )
                        ),
                        "direct_weight_fallback_cells": sum(
                            int(value) for value in direct_fallbacks.values()
                        ),
                        "model_regression_fallbacks": sum(
                            "fallback_reason" in report
                            for report in model_reports.values()
                        ),
                        "configured_proportional_variables": sum(
                            report.get("method") == "proportional"
                            and "fallback_reason" not in report
                            for report in model_reports.values()
                        ),
                        **run_growth_counts,
                    },
                    national=national_growth_counts,
                    unmatched_communes={
                        "growth_source": int(
                            growth_report.get("unmatched_source_codes", 0)
                        ),
                        "growth_target": int(
                            growth_report.get("unmatched_target_codes", 0)
                        ),
                    },
                )
                return {
                    "output": str(output_path),
                    "summary": str(summary_path),
                    "variant": variant,
                    "allocation": allocation,
                    "totals": summary["totals"],
                    "units_with_several_communes": units_with_several_communes,
                    "fallbacks": summary["fallbacks"],
                    "national": summary.get("national"),
                    "unmatched_communes": summary["unmatched_communes"],
                    "age_margin_adjustment": summary["age_margin_adjustment"],
                    "totals_by_variable": summary.get("totals_by_variable"),
                    "growth_sources": summary.get("growth_sources"),
                }
            model_reports = apply_models(
                connection,
                natural_csv,
                base_ff_natural_path,
                base_ff_cells_path,
                config.downscale,
                methods=methods,
                reference_200m=reference_csv,
                cross_validate=False,
                weight_relation="_temporal_model_weights",
                training_origins=base_path,
                prediction_ff_cells=target_ff_cells_path,
            )
            model_columns = {
                str(row[0])
                for row in connection.execute(
                    "DESCRIBE SELECT * FROM _temporal_model_weights"
                ).fetchall()
            }
            target_ff_columns = {
                str(row[0])
                for row in connection.execute(
                    "DESCRIBE SELECT * FROM read_parquet(?)",
                    [str(target_ff_cells_path)],
                ).fetchall()
            }
            direct_missing = set(DIRECT_WEIGHTS.values()) - target_ff_columns
            if direct_missing:
                raise ValueError(
                    "target FF cells lack direct composition weights: "
                    + ", ".join(sorted(direct_missing))
                )
            model_weight_expressions = []
            for name in variables:
                if name == "men":
                    expression = "coalesce(f.main_residences, 0.0)"
                elif name in DIRECT_WEIGHTS:
                    expression = (
                        "coalesce(f."
                        + _quoted_identifier(DIRECT_WEIGHTS[name])
                        + ", 0.0)"
                    )
                elif name in REGRESSION_VARIABLES:
                    weight_column = _quoted_identifier(name)
                    rate_column = _quoted_identifier(name + "_rate")
                    if {name, name + "_rate"} - model_columns:
                        raise ValueError(
                            f"composition did not produce weights for {name}"
                        )
                    exposure = (
                        "ind"
                        if name in age_variables or name == "ind_snv"
                        else "men"
                    )
                    expression = (
                        f"CASE WHEN coalesce("
                        f"b.{_quoted_identifier(exposure)}, 0.0) > 0 "
                        f"THEN w.{weight_column} "
                        f"ELSE coalesce(f.main_residences, 0.0) * w.{rate_column} END"
                    )
                else:
                    expression = "coalesce(f.main_residences, 0.0)"
                model_weight_expressions.append(
                    f"{expression} AS {_quoted_identifier(name)}"
                )
            connection.execute(
                f"""
                CREATE OR REPLACE TEMP TABLE _temporal_cell_weights AS
                SELECT f.cell_id, {", ".join(model_weight_expressions)}
                FROM read_parquet(?) f
                JOIN _temporal_target_scope scope USING (cell_id)
                LEFT JOIN _temporal_model_weights w USING (cell_id)
                LEFT JOIN read_parquet(?) b USING (cell_id)
                """,
                [str(target_ff_cells_path), str(base_path)],
            )
            target_outside_scope = int(connection.execute(
                """
                SELECT count(*) FROM read_parquet(?) f
                LEFT JOIN _temporal_target_scope s USING (cell_id)
                WHERE s.cell_id IS NULL
                """,
                [str(target_ff_cells_path)],
            ).fetchone()[0])
            target_equal_splits = int(connection.execute(
                """
                SELECT count(DISTINCT cell_id) FROM (
                    SELECT cell_id, sum(main_residences) AS total
                    FROM read_parquet(?)
                    GROUP BY cell_id
                ) WHERE total = 0
                """,
                [str(target_cell_communes_path)],
            ).fetchone()[0])
            base_equal_splits = int(connection.execute(
                """
                SELECT count(DISTINCT cell_id) FROM (
                    SELECT cell_id, sum(main_residences) AS total
                    FROM read_parquet(?)
                    GROUP BY cell_id
                ) WHERE total = 0
                """,
                [str(base_cell_communes_path)],
            ).fetchone()[0])
            connection.execute(
                f"""
                CREATE OR REPLACE TEMP TABLE _temporal_weights_raw AS
                WITH rows AS (
                    SELECT c.cell_id, c.growth_unit AS commune_code,
                        c.main_residences,
                        CASE WHEN sum(c.main_residences) OVER (
                            PARTITION BY c.cell_id
                        ) > 0
                            THEN c.main_residences / sum(c.main_residences)
                                OVER (PARTITION BY c.cell_id)
                            ELSE 1.0 / count(*) OVER (PARTITION BY c.cell_id)
                        END AS share,
                        {", ".join(
                            f"w.{_quoted_identifier(name)} "
                            f"AS {_quoted_identifier('cell_' + name)}"
                            for name in variables
                        )}
                    FROM read_parquet(?) c
                    JOIN _temporal_cell_weights w USING (cell_id)
                )
                SELECT cell_id, commune_code,
                    sum(main_residences) AS _main_weight,
                    sum(share) AS _equal_weight,
                    {", ".join(
                        f"sum({_quoted_identifier('cell_' + name)} * share) "
                        f"AS {_quoted_identifier(name)}"
                        for name in variables
                    )}
                FROM rows
                GROUP BY cell_id, commune_code
                """,
                [str(target_cell_communes_path)],
            )
            weight_fallbacks = {}
            for name in variables:
                zero_units = int(connection.execute(
                    f"""
                    SELECT count(*) FROM (
                        SELECT w.commune_code
                        FROM _temporal_weights_raw w
                        JOIN _temporal_base_controls b USING (commune_code)
                        WHERE b.{_quoted_identifier(name)} > 0
                        GROUP BY w.commune_code, b.{_quoted_identifier(name)}
                        HAVING sum(w.{_quoted_identifier(name)}) <= 0
                    )
                    """
                ).fetchone()[0])
                weight_fallbacks[name] = zero_units
            connection.execute(
                f"""
                CREATE OR REPLACE TEMP TABLE _temporal_weights_for_allocation AS
                SELECT cell_id, commune_code,
                    {", ".join(
                        f"CASE WHEN sum({_quoted_identifier(name)}) OVER "
                        "(PARTITION BY commune_code) > 0 "
                        f"THEN {_quoted_identifier(name)} "
                        "WHEN sum(_main_weight) OVER (PARTITION BY commune_code) > 0 "
                        "THEN _main_weight ELSE _equal_weight "
                        f"END AS {_quoted_identifier(name)}"
                        for name in variables
                    )}
                FROM _temporal_weights_raw
                """
            )
            units_with_several_communes = int(connection.execute(
                """
                SELECT count(*) FROM (
                    SELECT growth_unit
                    FROM read_parquet(?)
                    GROUP BY growth_unit
                    HAVING count(DISTINCT idcom) > 1
                )
                """,
                [str(base_cell_communes_path)],
            ).fetchone()[0])
            summary = write_temporal_product(
                connection,
                base_relation="_temporal_base_controls",
                growth_relation="_temporal_growth_for_allocation",
                weights_relation="_temporal_weights_for_allocation",
                target_cells_relation="_temporal_target_scope",
                variables=variables,
                age_variables=age_variables,
                output_path=output_path,
                summary_path=summary_path,
                variant=variant,
                allocation="commune",
                config_path=config_path,
                units_with_several_communes=units_with_several_communes,
                base_year=base_year if base_totals is not None else None,
                target_year=target_year if base_totals is not None else None,
                base_totals=base_totals,
                growth_sources=temporal_growth_sources,
                fallbacks={
                    "base_cells_equal_commune_split": base_equal_splits,
                    "target_cells_equal_commune_split": target_equal_splits,
                    "target_ff_cells_outside_scope": target_outside_scope,
                    "model_regression_fallbacks": sum(
                        "fallback_reason" in report
                        for report in model_reports.values()
                    ),
                    "configured_proportional_variables": sum(
                        report.get("method") == "proportional"
                        and "fallback_reason" not in report
                        for report in model_reports.values()
                    ),
                    **run_growth_counts,
                    **{
                        f"zero_weight_units_{name}": count
                        for name, count in weight_fallbacks.items()
                    },
                },
                national=national_growth_counts,
                unmatched_communes={
                    "growth_source": int(
                        growth_report.get("unmatched_source_codes", 0)
                    ),
                    "growth_target": int(
                        growth_report.get("unmatched_target_codes", 0)
                    ),
                },
            )
        return {
            "output": str(output_path),
            "summary": str(summary_path),
            "variant": variant,
            "allocation": allocation,
            "totals": summary["totals"],
            "units_with_several_communes": units_with_several_communes,
            "fallbacks": summary["fallbacks"],
            "national": summary.get("national"),
            "unmatched_communes": summary["unmatched_communes"],
            "age_margin_adjustment": summary["age_margin_adjustment"],
            "totals_by_variable": summary.get("totals_by_variable"),
            "growth_sources": summary.get("growth_sources"),
        }
    finally:
        connection.close()
        spill.cleanup()


def _temporal_natural_metrics(
    connection: duckdb.DuckDBPyConnection,
    prediction_path: Path,
    natural_path: Path,
) -> list[dict[str, object]]:
    """Compare natural-cell totals with Filosofi 2021 (section 6.5)."""
    connection.execute(
        """
        CREATE OR REPLACE TEMP TABLE _temporal_report_natural_reference AS
        SELECT CAST(idcar_nat AS VARCHAR) AS natural_cell_id,
            CAST(tmaille AS BIGINT) AS natural_cell_size_m,
            CAST(ind AS DOUBLE) AS reference_individuals,
            CAST(men AS DOUBLE) AS reference_households,
            CAST(ind_0_3 + ind_4_5 + ind_6_10 + ind_11_17 AS DOUBLE)
                AS reference_under_18,
            CAST(ind_65_79 + ind_80p AS DOUBLE) AS reference_age_65_plus
        FROM read_csv_auto(?)
        """,
        [str(natural_path)],
    )
    duplicate_references = connection.execute(
        """
        SELECT count(*) FROM (
            SELECT natural_cell_id
            FROM _temporal_report_natural_reference
            GROUP BY natural_cell_id HAVING count(*) > 1
        )
        """
    ).fetchone()[0]
    if duplicate_references:
        raise ValueError("Filosofi 2021 has duplicate natural-cell identifiers")

    required = (
        "cell_id", "natural_cell_id", "natural_cell_size_m", "ind", "men",
        "ind_0_3", "ind_4_5", "ind_6_10", "ind_11_17", "ind_65_79", "ind_80p",
    )
    columns = {
        str(row[0])
        for row in connection.execute(
            "DESCRIBE SELECT * FROM read_parquet(?)", [str(prediction_path)]
        ).fetchall()
    }
    missing = set(required) - columns
    if missing:
        raise ValueError(
            "temporal comparison product lacks columns: "
            + ", ".join(sorted(missing))
        )
    connection.execute(
        """
        CREATE OR REPLACE TEMP TABLE _temporal_report_natural_prediction AS
        SELECT natural_cell_id, natural_cell_size_m,
            sum(ind) AS predicted_individuals,
            sum(men) AS predicted_households,
            sum(ind_0_3 + ind_4_5 + ind_6_10 + ind_11_17)
                AS predicted_under_18,
            sum(ind_65_79 + ind_80p) AS predicted_age_65_plus
        FROM read_parquet(?)
        GROUP BY natural_cell_id, natural_cell_size_m
        """,
        [str(prediction_path)],
    )
    missing_reference = connection.execute(
        """
        SELECT count(*) FROM _temporal_report_natural_prediction p
        LEFT JOIN _temporal_report_natural_reference r USING (natural_cell_id)
        WHERE r.natural_cell_id IS NULL
        """
    ).fetchone()[0]
    if missing_reference:
        raise ValueError(
            "temporal predictions include natural cells absent from Filosofi 2021"
        )

    variable_fields = (
        ("individuals", "individuals"),
        ("households", "households"),
        ("under_18", "under_18"),
        ("age_65_plus", "age_65_plus"),
    )
    value_queries = "\nUNION ALL\n".join(
        f"""
        SELECT p.natural_cell_size_m, '{variable}' AS variable,
            p.predicted_{field} AS predicted,
            r.reference_{field} AS reference
        FROM _temporal_report_natural_prediction p
        JOIN _temporal_report_natural_reference r USING (natural_cell_id)
        """
        for variable, field in variable_fields
    )
    return connection.execute(
        f"""
        WITH values_by_cell AS ({value_queries})
        SELECT natural_cell_size_m, variable, count(*) AS cell_count,
            count(*) FILTER (WHERE reference > 0) AS positive_reference_count,
            sum(predicted) AS predicted_total,
            sum(reference) AS reference_total,
            sum(predicted) / nullif(sum(reference), 0) AS ratio,
            avg(abs(predicted - reference)) AS mean_absolute_error,
            quantile_cont(
                abs(predicted - reference) / NULLIF(abs(reference), 0), 0.5
            ) AS median_absolute_relative_error
        FROM values_by_cell
        GROUP BY natural_cell_size_m, variable
        ORDER BY natural_cell_size_m, variable
        """
    ).to_arrow_table().to_pylist()


def _temporal_equal_split_summary(
    connection: duckdb.DuckDBPyConnection,
    grid_path: Path,
    cell_communes_path: Path,
) -> dict[str, int | float]:
    """Summarize household and individual totals in equal-split cells."""
    row = connection.execute(
        """
        WITH split_cells AS (
            SELECT cell_id, count(DISTINCT idcom) AS commune_count
            FROM read_parquet(?)
            GROUP BY cell_id
            HAVING count(DISTINCT idcom) > 1 AND sum(main_residences) = 0
        )
        SELECT count(*), coalesce(sum(c.commune_count), 0),
            coalesce(sum(g.men), 0.0), coalesce(sum(g.ind), 0.0)
        FROM split_cells c
        JOIN read_parquet(?) g USING (cell_id)
        """,
        [str(cell_communes_path), str(grid_path)],
    ).fetchone()
    return {
        "cells": int(row[0]),
        "communes": int(row[1]),
        "households": float(row[2]),
        "individuals": float(row[3]),
    }


def _temporal_pilot_commune_counts(
    connection: duckdb.DuckDBPyConnection,
    reference_path: Path,
    census_csv: Path,
    census_geography_column: str,
    census_delimiter: str,
    prediction_path: Path,
) -> dict[str, int]:
    """Separate unmatched pilot communes from census communes outside the pilot."""
    connection.execute(
        """
        CREATE OR REPLACE TEMP TABLE _temporal_report_pilot_natural AS
        SELECT DISTINCT natural_cell_id
        FROM read_parquet(?)
        """,
        [str(prediction_path)],
    )
    connection.execute(
        """
        CREATE OR REPLACE TEMP TABLE _temporal_report_pilot_communes AS
        SELECT DISTINCT trim(commune.code) AS commune_code
        FROM read_csv_auto(?) f
        JOIN _temporal_report_pilot_natural n
          ON n.natural_cell_id = f.idcar_nat
        CROSS JOIN UNNEST(string_split(CAST(f.lcog_geo AS VARCHAR), ','))
            AS commune(code)
        WHERE trim(commune.code) <> ''
        """,
        [str(reference_path)],
    )
    geography = _quoted_identifier(census_geography_column)
    delimiter = census_delimiter.replace("'", "''")
    connection.execute(
        f"""
        CREATE OR REPLACE TEMP TABLE _temporal_report_census_communes AS
        SELECT DISTINCT trim(CAST({geography} AS VARCHAR)) AS commune_code
        FROM read_csv(?, delim='{delimiter}', header=true, all_varchar=true)
        WHERE trim(CAST({geography} AS VARCHAR)) <> ''
        """,
        [str(census_csv)],
    )
    row = connection.execute(
        """
        SELECT count(*) AS pilot_communes,
            count(*) FILTER (WHERE c.commune_code IS NOT NULL)
                AS matched_pilot_communes,
            count(*) FILTER (WHERE c.commune_code IS NULL)
                AS unmatched_pilot_communes
        FROM _temporal_report_pilot_communes p
        LEFT JOIN _temporal_report_census_communes c USING (commune_code)
        """
    ).fetchone()
    outside_scope = connection.execute(
        """
        SELECT count(*) FROM _temporal_report_census_communes c
        LEFT JOIN _temporal_report_pilot_communes p USING (commune_code)
        WHERE p.commune_code IS NULL
        """
    ).fetchone()[0]
    return {
        "pilot_communes": int(row[0]),
        "matched_pilot_communes": int(row[1]),
        "unmatched_pilot_communes": int(row[2]),
        "outside_pilot_communes": int(outside_scope),
    }


def _temporal_report_count(value: int, threshold: int) -> str:
    return f"<{threshold}" if value < threshold else f"{value:,}"


def _temporal_report_total(value: float, threshold: int) -> str:
    return f"<{threshold}" if abs(value) < threshold else f"{value:,.1f}"


def _temporal_shared_report_scope(
    connection: duckdb.DuckDBPyConnection,
    direct_path: Path,
    natural_path: Path,
    output_path: Path,
) -> dict[str, int | float]:
    """Keep complete 2021 natural cells covered by the 2019-based product."""
    for path in (direct_path, natural_path):
        invalid = connection.execute(
            """
            SELECT count(*) FROM (
                SELECT cell_id FROM read_parquet(?)
                GROUP BY cell_id HAVING cell_id IS NULL OR count(*) > 1
            )
            """,
            [str(path)],
        ).fetchone()[0]
        if invalid:
            raise ValueError(f"{path} has null or duplicate cell ids")
        invalid_natural = connection.execute(
            """
            SELECT count(*) FROM read_parquet(?)
            WHERE natural_cell_id IS NULL OR natural_cell_id = ''
                OR natural_cell_size_m IS NULL OR natural_cell_size_m <= 0
            """,
            [str(path)],
        ).fetchone()[0]
        if invalid_natural:
            raise ValueError(f"{path} has invalid natural-cell assignments")
    connection.execute(
        """
        CREATE OR REPLACE TEMP TABLE _report_incomplete_natural_cells AS
        SELECT DISTINCT d.natural_cell_id
        FROM read_parquet(?) d
        ANTI JOIN read_parquet(?) p USING (cell_id)
        """,
        [str(direct_path), str(natural_path)],
    )
    excluded = connection.execute(
        """
        SELECT count(DISTINCT d.natural_cell_id), count(*),
            coalesce(sum(d.ind), 0.0), coalesce(sum(d.men), 0.0)
        FROM read_parquet(?) d
        SEMI JOIN _report_incomplete_natural_cells x USING (natural_cell_id)
        """,
        [str(direct_path)],
    ).fetchone()
    connection.execute(
        """
        CREATE OR REPLACE TEMP TABLE _report_shared_direct AS
        SELECT d.* FROM read_parquet(?) d
        ANTI JOIN _report_incomplete_natural_cells x USING (natural_cell_id)
        """,
        [str(direct_path)],
    )
    if not connection.execute(
        "SELECT count(*) FROM _report_shared_direct"
    ).fetchone()[0]:
        raise ValueError("no complete 2021 natural cells have base-year coverage")
    write_parquet(connection, "SELECT * FROM _report_shared_direct", output_path)
    return {
        "natural_cells": int(excluded[0]),
        "cells": int(excluded[1]),
        "individuals": float(excluded[2]),
        "households": float(excluded[3]),
    }


def _scope_temporal_report_product(
    connection: duckdb.DuckDBPyConnection,
    direct_path: Path,
    temporal_path: Path,
    ff_path: Path,
    output_path: Path,
    *,
    allow_natural_reassignment: bool = False,
) -> dict[str, int | float]:
    """Align temporal predictions to the 2021 pilot cells for section 6.5."""
    for relation, path in (
        ("_report_direct", direct_path),
        ("_report_temporal", temporal_path),
    ):
        connection.execute(
            f"CREATE OR REPLACE TEMP VIEW {relation} AS SELECT * FROM read_parquet("
            + "'" + str(path.resolve()).replace("'", "''") + "')"
        )
        invalid = connection.execute(
            f"""
            SELECT count(*) FROM (
                SELECT cell_id FROM {relation}
                GROUP BY cell_id HAVING cell_id IS NULL OR count(*) > 1
            )
            """
        ).fetchone()[0]
        if invalid:
            raise ValueError(f"{path} has null or duplicate cell ids")
        invalid_natural = connection.execute(
            f"""
            SELECT count(*) FROM {relation}
            WHERE natural_cell_id IS NULL OR natural_cell_id = ''
                OR natural_cell_size_m IS NULL OR natural_cell_size_m <= 0
            """
        ).fetchone()[0]
        if invalid_natural:
            raise ValueError(f"{path} has invalid natural-cell assignments")
    keys = {"cell_id", "natural_cell_id", "natural_cell_size_m"}
    columns = [
        str(row[0])
        for row in connection.execute("DESCRIBE _report_temporal").fetchall()
    ]
    if not keys.union({"ind", "men"}).issubset(columns):
        raise ValueError("temporal product lacks required report columns")
    mismatch = connection.execute(
        """
        SELECT count(*) FROM _report_direct d
        JOIN _report_temporal p USING (cell_id)
        WHERE d.natural_cell_id IS DISTINCT FROM p.natural_cell_id
           OR d.natural_cell_size_m IS DISTINCT FROM p.natural_cell_size_m
        """
    ).fetchone()[0]
    if mismatch and not allow_natural_reassignment:
        raise ValueError("temporal and direct natural-cell assignments differ")
    unexpected = connection.execute(
        """
        SELECT count(*) FROM _report_temporal p
        JOIN (SELECT DISTINCT natural_cell_id FROM _report_direct) s
            USING (natural_cell_id)
        LEFT JOIN _report_direct d USING (cell_id)
        WHERE d.cell_id IS NULL
        """
    ).fetchone()[0]
    if unexpected and not allow_natural_reassignment:
        raise ValueError("temporal product has cells missing from the pilot grid")
    missing_ff = connection.execute(
        """
        SELECT count(*) FROM _report_direct d
        LEFT JOIN _report_temporal p USING (cell_id)
        SEMI JOIN read_parquet(?) f ON d.cell_id = f.cell_id
        WHERE p.cell_id IS NULL
        """,
        [str(ff_path)],
    ).fetchone()[0]
    if missing_ff:
        raise ValueError("temporal predictions missing for pilot FF cells")
    missing = connection.execute(
        """
        SELECT count(*) FROM _report_direct d
        LEFT JOIN _report_temporal p USING (cell_id)
        WHERE p.cell_id IS NULL
        """
    ).fetchone()[0]
    outside = connection.execute(
        """
        SELECT count(*), count(DISTINCT p.natural_cell_id),
            coalesce(sum(p.ind), 0.0), coalesce(sum(p.men), 0.0)
        FROM _report_temporal p
        ANTI JOIN _report_direct d USING (cell_id)
        """
    ).fetchone()
    fields = ", ".join(
        f"CASE WHEN p.cell_id IS NULL THEN 0.0 "
        f"ELSE p.{_quoted_identifier(name)} END AS {_quoted_identifier(name)}"
        for name in columns if name not in keys
    )
    connection.execute(
        f"""
        CREATE OR REPLACE TEMP TABLE _report_scoped_temporal AS
        SELECT d.cell_id, d.natural_cell_id, d.natural_cell_size_m, {fields}
        FROM _report_direct d LEFT JOIN _report_temporal p USING (cell_id)
        """
    )
    write_parquet(connection, "SELECT * FROM _report_scoped_temporal", output_path)
    return {
        "zero_filled_cells": int(missing),
        "reassigned_cells": int(mismatch),
        "outside_cells": int(outside[0]),
        "outside_natural_cells": int(outside[1]),
        "outside_individuals": float(outside[2]),
        "outside_households": float(outside[3]),
    }


def build_temporal_test_report(
    *,
    variant: str | None = None,
    config_path: str | Path = "config/origins.yaml",
    pilot_config_path: str | Path = "config/pilot.yaml",
) -> Path:
    """Compare temporal allocations with the direct 2021 Filosofi grid."""
    config = load_origins_config(config_path)
    if variant is None:
        variant = "a" if config.growth_2023 == "census" else "b"
    if variant not in {"a", "b"}:
        raise ValueError("temporal variant must be 'a' or 'b'")
    output_directory = Path(config.report.output_directory)
    direct_path = output_directory / (
        config.downscale.composition_output_pattern.format(year=2021)
    )
    base_path = output_directory / (
        config.downscale.composition_output_pattern.format(year=2019)
    )
    base_communes_path = output_directory / (
        config.report.ff_cell_communes_pattern.format(
            vintage=config.grid_years[2019].ff_vintage
        )
    )
    target_communes_path = output_directory / (
        config.report.ff_cell_communes_pattern.format(
            vintage=config.grid_years[2021].ff_vintage
        )
    )
    target_ff_path = output_directory / config.report.ff_cells_pattern.format(
        vintage=config.grid_years[2021].ff_vintage
    )
    allocation_paths = {
        allocation: output_directory
        / f"origins_2021_from_2019_{variant}_{allocation}_200m.parquet"
        for allocation in ("commune", "natural")
    }
    products = {"2021 direct": direct_path, **{
        f"Variant {variant} / {allocation}": path
        for allocation, path in allocation_paths.items()
    }}
    summary_paths = {
        allocation: path.with_suffix(".json")
        for allocation, path in allocation_paths.items()
    }
    required_paths = (
        base_path, base_communes_path, target_communes_path, target_ff_path,
        *products.values(), *summary_paths.values(),
    )
    for path in required_paths:
        if not path.is_file():
            raise FileNotFoundError(path)
    summaries = {
        allocation: json.loads(path.read_text(encoding="utf-8"))
        for allocation, path in summary_paths.items()
    }
    for allocation, summary in summaries.items():
        distribution = summary.get("age_margin_adjustment", {}).get(
            "cell_distribution"
        )
        if not isinstance(distribution, dict) or set(distribution) != {
            "median", "deciles", "below_0_5", "above_2",
        }:
            raise ValueError(
                f"{summary_paths[allocation]} lacks per-cell age adjustment "
                "distribution; rebuild both allocations before reporting"
            )

    reference_archive, natural_archive = config.filosofi_sources(2021)
    eurostat_path = Path(config.validation.eurostat_grid)
    census_config = config.census[2021]
    census_archive = Path(census_config.path)
    for path in (reference_archive, natural_archive, eurostat_path, census_archive):
        if not path.is_file():
            raise FileNotFoundError(path)
    if not census_config.member:
        raise ValueError("the 2021 census ZIP member is not configured")

    from landgrid.origins.fichiers_fonciers import _pilot_department
    from landgrid.origins.filosofi import source_csv
    from landgrid.origins.report import _load_department_boundary
    from landgrid.origins.validation import (
        _extract_filosofi_200m,
        calculate_validation_metrics,
        render_validation_report,
    )

    department = _pilot_department(pilot_config_path)
    report_path = output_directory / "origins_temporal_test.md"
    report_path.parent.mkdir(parents=True, exist_ok=True)
    connection, spill = open_restricted_connection(output_directory)
    try:
        with tempfile.TemporaryDirectory(
            prefix="temporal_test_report_", dir=output_directory
        ) as directory_name:
            directory = Path(directory_name)
            baseline_path = directory / "shared_direct.parquet"
            exclusions = _temporal_shared_report_scope(
                connection, direct_path, allocation_paths["natural"], baseline_path
            )
            products["2021 direct"] = baseline_path
            coverage = {}
            for allocation, path in allocation_paths.items():
                scoped_path = directory / f"scoped_{allocation}.parquet"
                coverage[allocation] = _scope_temporal_report_product(
                    connection, baseline_path, path, target_ff_path, scoped_path,
                    allow_natural_reassignment=allocation == "natural",
                )
                products[f"Variant {variant} / {allocation}"] = scoped_path
            reference_csv = _extract_filosofi_200m(
                reference_archive, directory
            )
            scoped_reference = directory / "shared_reference.parquet"
            connection.execute(
                """
                CREATE OR REPLACE TEMP TABLE _report_shared_reference AS
                SELECT i.* FROM read_csv_auto(?) i
                WHERE NOT EXISTS (
                    SELECT 1 FROM _report_incomplete_natural_cells x
                    WHERE i.idcar_nat = x.natural_cell_id
                )
                AND EXISTS (
                    SELECT 1 FROM UNNEST(string_split(
                        CAST(i.lcog_geo AS VARCHAR), ','
                    )) AS commune(code)
                    WHERE left(trim(commune.code), length(?)) = ?
                )
                """,
                [str(reference_csv), department, department],
            )
            write_parquet(
                connection, "SELECT * FROM _report_shared_reference",
                scoped_reference,
            )
            natural_csv = source_csv(
                natural_archive, "carreaux_nivNaturel_met.csv", directory
            )
            with zipfile.ZipFile(census_archive) as archive:
                try:
                    with archive.open(census_config.member) as source:
                        census_csv = directory / "census_2021.csv"
                        with census_csv.open("wb") as target:
                            shutil.copyfileobj(source, target)
                except KeyError as error:
                    raise ValueError(
                        f"census archive lacks {census_config.member}"
                    ) from error

            commune_counts = _temporal_pilot_commune_counts(
                connection,
                reference_csv,
                census_csv,
                census_config.geography_column,
                census_config.delimiter or ";",
                baseline_path,
            )
            equal_splits = {
                "Base 2019": _temporal_equal_split_summary(
                    connection, base_path, base_communes_path
                ),
                **{
                    f"Variant {variant} / {allocation}":
                    _temporal_equal_split_summary(
                        connection, allocation_paths[allocation],
                        target_communes_path,
                    )
                    for allocation in allocation_paths
                },
            }
            natural_metrics = {
                label: _temporal_natural_metrics(connection, path, natural_csv)
                for label, path in products.items()
            }

            _load_department_boundary(
                connection, Path(config.report.contours_2021), department
            )
            validation_sections: dict[str, str] = {}
            for label, path in products.items():
                metrics_200m, _, eurostat_reasons = calculate_validation_metrics(
                    connection,
                    path,
                    scoped_reference,
                    target_ff_path,
                    eurostat_path,
                    department=department,
                    cell_resolution_m=config.downscale.cell_resolution_m,
                    eurostat_resolution_m=config.validation.eurostat_resolution_m,
                    density_thresholds_population_km2=(
                        config.validation.density_thresholds_population_km2
                    ),
                    within_tolerance_fraction=(
                        config.validation.within_tolerance_fraction
                    ),
                )
                proportional_metrics = [
                    {**row, "method": label}
                    for row in metrics_200m
                    if row["method"] == "proportional"
                ]
                rendered = render_validation_report(
                    2021,
                    department,
                    proportional_metrics,
                    [],
                    eurostat_reasons,
                    config.report.count_suppression_threshold,
                    config.validation.within_tolerance_fraction,
                )
                validation_sections[label] = rendered.split(
                    "## INSEE 200 m cells published without imputation", 1
                )[1].split("## Eurostat 1 km cells", 1)[0].strip()

        threshold = config.report.count_suppression_threshold
        lines = [
            "# Temporal origins test — Filosofi 2021",
            "",
            f"The 2021 direct composition grid and temporal variant {variant} "
            "under commune and natural-cell allocation are "
            "compared with the metropolitan Filosofi 2021 reference. Natural-cell "
            "statistics use cells in the shared pilot output scope. The 200 m "
            "section uses the validation module's non-imputed cells, metrics, "
            "density classes, natural-cell-size breakdowns and suppression rules.",
            "",
            "The 2019 and 2021 natural-cell boundaries can differ. Predictions "
            "are matched by 200 m cell and aggregated using 2021 boundaries. "
            "Entire 2021 natural cells with any missing natural-allocation "
            "prediction are excluded from all products and reference metrics. "
            "Missing commune predictions are zero-filled only when no target "
            "FF cell exists. Excluded natural-cell counts refer to the product's "
            "own boundaries and can overlap the retained scope. "
            "No predictions are rescaled.",
            "",
            "Incomplete-coverage exclusions from the direct 2021 grid: "
            f"{_temporal_report_count(int(exclusions['natural_cells']), threshold)} "
            "natural cells, "
            f"{_temporal_report_count(int(exclusions['cells']), threshold)} "
            "200 m cells, "
            f"{_temporal_report_total(float(exclusions['individuals']), threshold)} "
            "individuals and "
            f"{_temporal_report_total(float(exclusions['households']), threshold)} "
            "households.",
            "",
            "| Allocation | Zero-filled pilot cells | Reassigned 200 m cells | "
            "Excluded 200 m cells | "
            "Excluded natural cells | Excluded individuals | Excluded households |",
            "|---|---:|---:|---:|---:|---:|---:|",
        ]
        for allocation, values in coverage.items():
            lines.append(
                (
                    "| {allocation} | {zero} | {reassigned} | {cells} | {natural} | "
                    "{ind} | {men} |"
                ).format(
                    allocation=allocation,
                    zero=_temporal_report_count(
                        int(values["zero_filled_cells"]), threshold
                    ),
                    reassigned=_temporal_report_count(
                        int(values["reassigned_cells"]), threshold
                    ),
                    cells=_temporal_report_count(
                        int(values["outside_cells"]), threshold
                    ),
                    natural=_temporal_report_count(
                        int(values["outside_natural_cells"]), threshold
                    ),
                    ind=_temporal_report_total(
                        float(values["outside_individuals"]), threshold
                    ),
                    men=_temporal_report_total(
                        float(values["outside_households"]), threshold
                    ),
                )
            )
        lines.extend([
            "",
            "## Natural-level cells",
            "",
            "| Product | Natural cell (m) | Variable | Cells | Positive reference | "
            "Prediction total | Filosofi total | Total ratio | Mean absolute "
            "error | Median absolute relative error |",
            "|---|---:|---|---:|---:|---:|---:|---:|---:|---:|",
        ])
        for label, metrics in natural_metrics.items():
            for row in metrics:
                median = row["median_absolute_relative_error"]
                ratio = row["ratio"]
                lines.append(
                    "| {product} | {size} | {variable} | {cells} | {positive} | "
                    "{predicted} | {reference} | {ratio} | {mae} | {median} |".format(
                        product=label,
                        size=row["natural_cell_size_m"],
                        variable=row["variable"],
                        cells=_temporal_report_count(
                            int(row["cell_count"]), threshold
                        ),
                        positive=_temporal_report_count(
                            int(row["positive_reference_count"]), threshold
                        ),
                        predicted=_temporal_report_total(
                            float(row["predicted_total"]), threshold
                        ),
                        reference=_temporal_report_total(
                            float(row["reference_total"]), threshold
                        ),
                        ratio="NA" if ratio is None else f"{float(ratio):.3f}",
                        mae=_temporal_report_total(
                            float(row["mean_absolute_error"]), threshold
                        ),
                        median=(
                            "NA" if median is None
                            else f"{100 * float(median):.1f}%"
                        ),
                    )
                )
        lines.extend([
            "",
            "## Non-imputed 200 m cells",
            "",
            f"Pilot department: {department}. All counts below {threshold} "
            "are suppressed. Median absolute relative error excludes "
            "zero-reference cells; the within-tolerance share includes them. "
            "Equal-split is omitted here because this report compares the direct "
            "grid and the two temporal allocations.",
            "",
        ])
        for label, section in validation_sections.items():
            lines.extend([f"### {label}", "", section, ""])

        lines.extend([
            "## Commune matching and pilot scope",
            "",
            "| Pilot communes | Matched census codes | Unmatched within pilot | "
            "Census communes outside pilot (excluded) |",
            "|---:|---:|---:|---:|",
            "| {pilot} | {matched} | {unmatched} | {outside} |".format(
                pilot=_temporal_report_count(
                    commune_counts["pilot_communes"], threshold
                ),
                matched=_temporal_report_count(
                    commune_counts["matched_pilot_communes"], threshold
                ),
                unmatched=_temporal_report_count(
                    commune_counts["unmatched_pilot_communes"], threshold
                ),
                outside=_temporal_report_count(
                    commune_counts["outside_pilot_communes"], threshold
                ),
            ),
            "",
            "The census-code comparison is restricted to communes intersecting "
            "the shared pilot natural-cell scope. Census communes outside that "
            "scope are counted separately and are not treated as unmatched.",
            "",
            "The following allocation diagnostics are growth-unit counts from "
            "the full temporal builds, not pilot-only commune counts:",
            "",
            "| Allocation | Unmatched base units | "
            "Unmatched target units |",
            "|---|---:|---:|",
        ])
        for allocation, summary in summaries.items():
            unmatched = summary["unmatched_communes"]
            lines.append(
                "| {allocation} | {base} | {target} |".format(
                    allocation=allocation,
                    base=_temporal_report_count(int(unmatched["base"]), threshold),
                    target=_temporal_report_count(
                        int(unmatched["target"]), threshold
                    ),
                )
            )

        lines.extend([
            "",
            "## Equal commune splits",
            "",
            "Totals are for cells intersecting multiple communes whose combined "
            "Fichiers fonciers main-residence count is zero; those cells use "
            "equal commune shares. Target totals cover the full temporal output, "
            "including cells outside the comparison scope.",
            "",
            "| Stage | Cells | Commune rows | Households | Individuals |",
            "|---|---:|---:|---:|---:|",
        ])
        for stage, values in equal_splits.items():
            lines.append(
                "| {stage} | {cells} | {communes} | {households} | "
                "{individuals} |".format(
                    stage=stage,
                    cells=_temporal_report_count(values["cells"], threshold),
                    communes=_temporal_report_count(values["communes"], threshold),
                    households=_temporal_report_total(
                        values["households"], threshold
                    ),
                    individuals=_temporal_report_total(
                        values["individuals"], threshold
                    ),
                )
            )

        if variant == "a":
            lines.extend([
                "",
                "## Department growth fallbacks",
                "",
                "Run-scope growth units and their full 2021 census population "
                "in main residences; population is unavailable if any selected "
                "unit lacks a 2021 count.",
                "",
                "| Allocation | Variable | Units | 2021 population | "
                "Units missing population |",
                "|---|---|---:|---:|---:|",
            ])
            for allocation, summary in summaries.items():
                department_fallbacks = summary.get("fallbacks", {}).get(
                    "department_growth_by_variable", {}
                )
                for variable, values in department_fallbacks.items():
                    population = values["population_2021"]
                    population_text = (
                        "NA" if population is None
                        else _temporal_report_total(population, threshold)
                    )
                    missing = _temporal_report_count(
                        values["missing_population_units"], threshold
                    )
                    lines.append(
                        f"| {allocation} | {variable} | "
                        f"{_temporal_report_count(values['units'], threshold)} | "
                        f"{population_text} | {missing} |"
                    )

        lines.extend([
            "",
            "## Natural-cell age-margin adjustment",
            "",
            "Adjustment is individuals divided by the summed pre-IPF age margin "
            "for each natural cell across the entire temporal output scope, "
            "including cells outside the pilot; outliers are strictly below 0.5 "
            "or above 2.",
            "",
            "| Allocation | Median | p10 | p20 | p30 | p40 | p50 | p60 | p70 | "
            "p80 | p90 | Below 0.5 | Above 2 |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
        ])
        for allocation, summary in summaries.items():
            distribution = summary["age_margin_adjustment"]["cell_distribution"]
            deciles = distribution["deciles"]
            lines.append(
                "| {allocation} | {median:.4f} | {p10:.4f} | {p20:.4f} | "
                "{p30:.4f} | {p40:.4f} | {p50:.4f} | {p60:.4f} | "
                "{p70:.4f} | {p80:.4f} | {p90:.4f} | {below} | {above} |".format(
                    allocation=allocation,
                    median=float(distribution["median"]),
                    **{name: float(value) for name, value in deciles.items()},
                    below=_temporal_report_count(
                        int(distribution["below_0_5"]), threshold
                    ),
                    above=_temporal_report_count(
                        int(distribution["above_2"]), threshold
                    ),
                )
            )
        lines.append("")

        temporary = report_path.with_suffix(".tmp.md")
        temporary.write_text("\n".join(lines), encoding="utf-8")
        replace_with_retry(temporary, report_path)
        return report_path
    finally:
        connection.close()
        spill.cleanup()


def main(argv: Sequence[str] | None = None) -> int:
    """Build a temporal origins product or compare the 2019 pilot variants."""
    parser = argparse.ArgumentParser(
        description="Build temporal origins grids"
    )
    subparsers = parser.add_subparsers(dest="command")
    report_parser = subparsers.add_parser(
        "report", help="compare temporal variants with Filosofi 2021"
    )
    report_parser.add_argument(
        "--config", type=Path, default=Path("config/origins.yaml")
    )
    report_parser.add_argument(
        "--pilot-config", type=Path, default=Path("config/pilot.yaml")
    )
    report_parser.add_argument("--variant", choices=("a", "b"))
    parser.add_argument("--base", type=int)
    parser.add_argument("--target", type=int)
    parser.add_argument("--variant", choices=("a", "b"))
    parser.add_argument(
        "--allocation", choices=("commune", "natural"), default="natural"
    )
    parser.add_argument("--config", type=Path, default=Path("config/origins.yaml"))
    args = parser.parse_args(argv)
    from landgrid.origins.job import logged_job

    if args.command == "report":
        config = load_origins_config(args.config)
        with logged_job(
            Path(config.jobs.log_directory),
            "origins_temporal_test_report",
            [
                str(args.config), str(args.pilot_config),
                config.report.output_directory,
            ],
            config.report.count_suppression_threshold,
        ) as job:
            report_path = build_temporal_test_report(
                variant=args.variant,
                config_path=args.config,
                pilot_config_path=args.pilot_config,
            )
            job.outputs.append(str(report_path))
        result = {"report": str(report_path)}
        print(json.dumps(result, indent=2))
        return 0
    if args.base is None or args.target is None:
        parser.error("build mode requires --base and --target")
    config = load_origins_config(args.config)
    variant = args.variant or (
        "a" if config.growth_2023 == "census" else "b"
    )
    task = f"origins_temporal_{variant}_{args.allocation}"
    with logged_job(
        Path(config.jobs.log_directory),
        task,
        [str(args.config), config.report.output_directory],
        config.report.count_suppression_threshold,
    ) as job:
        result = build_temporal_origins(
            base_year=args.base,
            target_year=args.target,
            variant=variant,
            allocation=args.allocation,
            config_path=args.config,
        )
        job.outputs.extend((str(result["output"]), str(result["summary"])))
        job.counts["units_with_several_communes"] = int(
            result["units_with_several_communes"]
        )
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
