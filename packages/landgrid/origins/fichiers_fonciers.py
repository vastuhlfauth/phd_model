"""Fichiers fonciers dwelling counts for section 6."""

from __future__ import annotations

import argparse
import glob
import hashlib
import json
import logging
import math
import os
import statistics
import sys
import tempfile
import time
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

import duckdb
import pyarrow as pa
import yaml
from common.duckdb_io import read_parquet, write_parquet
from common.fileio import replace_with_retry
from common.grid import cell_id

from landgrid.origins.filosofi import (
    NaturalCellLookup,
    build_natural_cell_lookup,
    commune_codes_sql,
    derived_departments,
    source_csv,
)
from landgrid.origins.job import open_restricted_connection

LOGGER = logging.getLogger(__name__)
# Per-department checkpoints; national areas link this folder to the repository's.
SHARED_FF_DIRECTORY = "ff_shared"


@dataclass(frozen=True)
class VintageConfig:
    parquet_pattern: str
    second_home_column: str
    second_home_code: str
    second_home_source: str = "own"


@dataclass(frozen=True)
class CensusVintageConfig:
    format: str
    path: str
    geography_column: str
    measures: dict[str, str]
    temporal_measures: dict[str, dict[str, str]] = field(default_factory=dict)
    member: str | None = None
    delimiter: str | None = None
    geography_type_column: str | None = None
    geography_type: str | None = None
    time_period_column: str | None = None
    time_period: str | None = None
    table_column: str | None = None
    table_id: str | None = None
    dataset_column: str | None = None
    dataset_id: str | None = None
    measure_column: str | None = None
    observation_value_column: str | None = None


@dataclass(frozen=True)
class ReportConfig:
    interim_directory: str
    output_directory: str
    ff_vintage_to_census: dict[int, int]
    ff_cells_pattern: str
    ff_natural_pattern: str
    ff_checkpoint_pattern: str
    ff_checkpoint_data_pattern: str
    ff_checkpoint_metadata_pattern: str
    ff_communes_pattern: str
    ff_cell_communes_pattern: str
    ff_extra_codes_pattern: str
    filosofi_cells_cache_pattern: str
    filosofi_natural_cache_pattern: str
    metadata_pattern: str
    report_pattern: str
    count_suppression_threshold: int
    top_second_home_gaps: int
    ratio_quantiles: tuple[float, ...]
    comparison_report_pattern: str
    contours_2021: str
    cell_ratio_quantiles: tuple[float, ...]


@dataclass(frozen=True)
class DownscaleConfig:
    output_year: int
    ff_vintage: int
    cell_resolution_m: int
    output_pattern: str
    output_1km_pattern: str
    metadata_pattern: str
    composition_output_pattern: str
    composition_report_pattern: str
    composition_model_pattern: str
    composition_metadata_pattern: str
    composition_failures_pattern: str
    composition_checkpoint_pattern: str
    composition_stage_pattern: str
    composition_checkpoint_state: str
    crossval_choice_pattern: str
    crossval_report_pattern: str
    crossval_checkpoint_pattern: str
    crossval_fold_checkpoint_pattern: str
    crossval_folds: int
    crossval_seed: int
    crossval_tie_tolerance: float
    poisson_folds: int
    poisson_seed: int
    poisson_tolerance: float
    poisson_max_iterations: int
    poisson_coefficient_bound: float
    default_method: str
    fixed_methods: dict[str, str]
    ipf_tolerance: float
    ipf_max_iterations: int


@dataclass(frozen=True)
class ValidationConfig:
    eurostat_grid: str
    eurostat_resolution_m: int
    density_thresholds_population_km2: tuple[int, int]
    within_tolerance_fraction: float
    report_pattern: str
    checkpoint_pattern: str


@dataclass(frozen=True)
class JobConfig:
    log_directory: str
    ff_task_pattern: str
    composition_task: str
    validation_task: str
    crossval_task: str
    unpack_filosofi_task: str


@dataclass(frozen=True)
class GridYearConfig:
    ff_vintage: int
    source: str


@dataclass(frozen=True)
class OutputFieldConfig:
    count_mapping: dict[str, str]
    ff_mapping: dict[str, str]
    ratio_fields: dict[str, tuple[str, str]]


@dataclass(frozen=True)
class OriginsConfig:
    filosofi_200m_archive: str
    filosofi_natural_archive: str
    growth_2023: str
    min_growth_count: float
    vintages: dict[int, VintageConfig]
    census: dict[int, CensusVintageConfig]
    temporal_census_columns: dict[int, dict[str, str]]
    report: ReportConfig
    downscale: DownscaleConfig
    output_fields: OutputFieldConfig
    validation: ValidationConfig
    jobs: JobConfig
    logh: str
    vacant_code: str
    owner_code: str
    let_code: str
    social_code: str
    recent_transfer: dict[int, str]
    jannath_min: int
    dniv_code_threshold: int
    stoth_negative_missing: bool
    nbetagemax_used: bool
    construction_period_starts: tuple[int, int, int]
    second_home_rescaling: float | None
    grid_years: dict[int, GridYearConfig]
    temporal_2019_200m: str
    temporal_2019_natural: str
    cog_passage_path: str
    cog_target_year: int
    cog_missing_code_threshold: int
    cog_arrondissements: dict[str, str]

    def filosofi_sources(self, year: int) -> tuple[Path, Path]:
        """Return the configured 200 m and natural inputs for a grid year."""
        if year not in self.grid_years:
            raise ValueError(f"unsupported grid year: {year}")
        source = self.grid_years[year].source
        if source == "archives":
            return Path(self.filosofi_200m_archive), Path(self.filosofi_natural_archive)
        if source == "temporal_2019":
            return Path(self.temporal_2019_200m), Path(self.temporal_2019_natural)
        raise ValueError(f"unsupported Filosofi source: {source}")


def load_origins_config(path: str | Path = "config/origins.yaml") -> OriginsConfig:
    """Load and validate the step-3 origins configuration."""
    with Path(path).open(encoding="utf-8") as stream:
        raw = yaml.safe_load(stream)
    if int(raw["cog"]["missing_code_threshold"]) < 0:
        raise ValueError("COG missing-code threshold must be non-negative")
    arrondissements: dict[str, str] = {}
    for group in raw["cog"]["municipal_arrondissements"]:
        first, last, commune = (str(group[key]) for key in ("first", "last", "commune"))
        if not all(
            len(code) == 5 and code.isdigit() for code in (first, last, commune)
        ):
            raise ValueError("municipal arrondissement codes must have five digits")
        if first > last:
            raise ValueError("municipal arrondissement range is reversed")
        for value in range(int(first), int(last) + 1):
            code = f"{value:05d}"
            if code in arrondissements:
                raise ValueError(f"duplicate municipal arrondissement {code}")
            arrondissements[code] = commune
    vintages = {
        int(vintage): VintageConfig(
            parquet_pattern=value["parquet_pattern"],
            second_home_column=value["second_home_column"],
            second_home_code=value["second_home_code"],
            second_home_source=value.get("second_home_source", "own"),
        )
        for vintage, value in raw["vintages"].items()
    }
    for vintage, vintage_config in vintages.items():
        if vintage_config.second_home_source not in {"own", "hybrid_2024"}:
            raise ValueError(f"invalid second_home_source for vintage {vintage}")
        if vintage_config.second_home_source == "hybrid_2024" and vintage not in {
            2021,
            2022,
        }:
            raise ValueError(
                "hybrid_2024 is only available for vintages 2021 and 2022"
            )
    census = {
        int(vintage): CensusVintageConfig(
            format=value["format"],
            path=value["path"],
            geography_column=value["geography_column"],
            measures=value["measures"],
            temporal_measures=value.get("temporal_measures", {}),
            member=value.get("member"),
            delimiter=value.get("delimiter"),
            geography_type_column=value.get("geography_type_column"),
            geography_type=value.get("geography_type"),
            time_period_column=value.get("time_period_column"),
            time_period=value.get("time_period"),
            table_column=value.get("table_column"),
            table_id=value.get("table_id"),
            dataset_column=value.get("dataset_column"),
            dataset_id=value.get("dataset_id"),
            measure_column=value.get("measure_column"),
            observation_value_column=value.get("observation_value_column"),
        )
        for vintage, value in raw["census"].items()
    }
    temporal_selector_names = {
        "individuals", "households", "under_15", "age_6_10", "age_11_14",
        "age_15_17", "age_18_24", "age_25_39", "age_40_54", "age_55_64",
        "age_65_79", "age_80p",
    }
    if (
        2023 not in census
        or set(census[2023].temporal_measures) != temporal_selector_names
        or any(
            set(selector) != {"table_id", "dataset_id", "measure"}
            or any(not value for value in selector.values())
            for selector in census[2023].temporal_measures.values()
        )
        or not census[2023].observation_value_column
    ):
        raise ValueError("invalid 2023 temporal census selectors")
    report = raw["report"]
    periods = tuple(
        int(value) for value in raw["cleaning"]["construction_period_starts"]
    )
    if len(periods) != 3 or list(periods) != sorted(set(periods)):
        raise ValueError("construction period starts must be three increasing years")
    downscale = raw["downscale"]
    if (
        int(downscale["poisson_folds"]) < 2
        or int(downscale["crossval_folds"]) != 5
        or not math.isfinite(float(downscale["crossval_tie_tolerance"]))
        or float(downscale["crossval_tie_tolerance"]) < 0
        or float(downscale["poisson_tolerance"]) <= 0
        or int(downscale["poisson_max_iterations"]) <= 0
        or not math.isfinite(float(downscale["poisson_coefficient_bound"]))
        or float(downscale["poisson_coefficient_bound"]) <= 0
        or downscale["default_method"] not in {"proportional", "composition", "within"}
        or set(downscale["fixed_methods"]) - {
            "ind", "ind_0_3", "ind_4_5", "ind_6_10", "ind_11_17",
            "ind_18_24", "ind_25_39", "ind_40_54", "ind_55_64",
            "ind_65_79", "ind_80p", "ind_inc", "men_1ind", "men_5ind",
            "men_fmp", "men_pauv", "ind_snv",
        }
        or any(value not in {"proportional", "composition", "within"}
               for value in downscale["fixed_methods"].values())
        or downscale["fixed_methods"].get("ind_inc") != "proportional"
        or float(downscale["ipf_tolerance"]) <= 0
        or int(downscale["ipf_max_iterations"]) <= 0
    ):
        raise ValueError("invalid composition model or IPF configuration")
    validation = raw["validation"]
    output_fields = raw["output_fields"]
    count_mapping = {
        str(source): str(target)
        for source, target in output_fields["count_mapping"].items()
    }
    ff_mapping = {
        str(source): str(target)
        for source, target in output_fields["ff_mapping"].items()
    }
    ratio_fields = {
        str(name): (str(values[0]), str(values[1]))
        for name, values in output_fields["ratio_fields"].items()
    }
    output_names = [
        *count_mapping.values(),
        *ff_mapping.values(),
        *ratio_fields,
    ]
    available_output_names = set(count_mapping.values()) | set(ff_mapping.values())
    if (
        not count_mapping
        or not ff_mapping
        or len(output_names) != len(set(output_names))
        or any(
            numerator not in available_output_names
            or denominator not in available_output_names
            for numerator, denominator in ratio_fields.values()
        )
    ):
        raise ValueError("invalid output field mapping")
    grid_years = {
        int(year): GridYearConfig(int(value["ff_vintage"]), str(value["source"]))
        for year, value in raw["filosofi"]["grid_years"].items()
    }
    if any(
        pair.ff_vintage not in vintages
        or pair.source not in {"archives", "temporal_2019"}
        for pair in grid_years.values()
    ):
        raise ValueError("invalid grid-year pairing")
    if int(downscale["output_year"]) not in grid_years:
        raise ValueError("default grid year has no pairing")
    temporal = raw["filosofi"]["temporal_2019"]
    growth_2023 = str(raw.get("growth_2023", "census"))
    if growth_2023 not in {"census", "fichiers_fonciers"}:
        raise ValueError("growth_2023 must be census or fichiers_fonciers")
    min_growth_count = float(raw["min_growth_count"])
    if not math.isfinite(min_growth_count) or min_growth_count <= 0:
        raise ValueError("min_growth_count must be finite and positive")
    temporal_census_columns = {
        int(year): {str(measure): str(column) for measure, column in values.items()}
        for year, values in raw["filosofi"]["temporal_census_columns"].items()
    }
    temporal_measure_names = {
        "individuals", "households", "under_15", "age_6_10", "age_11_14",
        "age_15_17", "age_18_24", "age_25_39", "age_40_54", "age_55_64",
        "age_65_79", "age_80p",
    }
    if (
        set(temporal_census_columns) != {2015, 2021}
        or any(
            set(measures) != temporal_measure_names
            for measures in temporal_census_columns.values()
        )
    ):
        raise ValueError("invalid temporal census column mapping")
    density_thresholds = tuple(
        int(value)
        for value in validation["density_thresholds_population_km2"]
    )
    if (
        len(density_thresholds) != 2
        or density_thresholds[0] <= 0
        or density_thresholds[0] >= density_thresholds[1]
    ):
        raise ValueError(
            "validation density thresholds must be two increasing positive values"
        )
    return OriginsConfig(
        filosofi_200m_archive=raw["filosofi"]["200m_archive"],
        filosofi_natural_archive=raw["filosofi"]["natural_archive"],
        growth_2023=growth_2023,
        min_growth_count=min_growth_count,
        vintages=vintages,
        census=census,
        temporal_census_columns=temporal_census_columns,
        report=ReportConfig(
            interim_directory=report["interim_directory"],
            output_directory=report["output_directory"],
            ff_vintage_to_census={
                int(vintage): int(census_vintage)
                for vintage, census_vintage in report[
                    "ff_vintage_to_census"
                ].items()
            },
            ff_cells_pattern=report["ff_cells_pattern"],
            ff_natural_pattern=report["ff_natural_pattern"],
            ff_checkpoint_pattern=report["ff_checkpoint_pattern"],
            ff_checkpoint_data_pattern=report["ff_checkpoint_data_pattern"],
            ff_checkpoint_metadata_pattern=report["ff_checkpoint_metadata_pattern"],
            ff_communes_pattern=report["ff_communes_pattern"],
            ff_cell_communes_pattern=report["ff_cell_communes_pattern"],
            ff_extra_codes_pattern=report["ff_extra_codes_pattern"],
            filosofi_cells_cache_pattern=report["filosofi_cells_cache_pattern"],
            filosofi_natural_cache_pattern=report["filosofi_natural_cache_pattern"],
            metadata_pattern=report["metadata_pattern"],
            report_pattern=report["report_pattern"],
            count_suppression_threshold=int(
                report["count_suppression_threshold"]
            ),
            top_second_home_gaps=int(report["top_second_home_gaps"]),
            ratio_quantiles=tuple(
                float(value) for value in report["ratio_quantiles"]
            ),
            comparison_report_pattern=report["comparison_report_pattern"],
            contours_2021=report["contours_2021"],
            cell_ratio_quantiles=tuple(
                float(value) for value in report["cell_ratio_quantiles"]
            ),
        ),
        downscale=DownscaleConfig(
            output_year=int(raw["downscale"]["output_year"]),
            ff_vintage=grid_years[int(downscale["output_year"])].ff_vintage,
            cell_resolution_m=int(raw["downscale"]["cell_resolution_m"]),
            output_pattern=raw["downscale"]["output_pattern"],
            output_1km_pattern=raw["downscale"]["output_1km_pattern"],
            metadata_pattern=raw["downscale"]["metadata_pattern"],
            composition_output_pattern=raw["downscale"]["composition_output_pattern"],
            composition_report_pattern=raw["downscale"]["composition_report_pattern"],
            composition_model_pattern=raw["downscale"]["composition_model_pattern"],
            composition_metadata_pattern=raw["downscale"]["composition_metadata_pattern"],
            composition_failures_pattern=raw["downscale"]["composition_failures_pattern"],
            composition_checkpoint_pattern=raw["downscale"][
                "composition_checkpoint_pattern"
            ],
            composition_stage_pattern=raw["downscale"]["composition_stage_pattern"],
            composition_checkpoint_state=raw["downscale"][
                "composition_checkpoint_state"
            ],
            crossval_choice_pattern=raw["downscale"]["crossval_choice_pattern"],
            crossval_report_pattern=raw["downscale"]["crossval_report_pattern"],
            crossval_checkpoint_pattern=raw["downscale"][
                "crossval_checkpoint_pattern"
            ],
            crossval_fold_checkpoint_pattern=raw["downscale"][
                "crossval_fold_checkpoint_pattern"
            ],
            crossval_folds=int(raw["downscale"]["crossval_folds"]),
            crossval_seed=int(raw["downscale"]["crossval_seed"]),
            crossval_tie_tolerance=float(
                raw["downscale"]["crossval_tie_tolerance"]
            ),
            poisson_folds=int(raw["downscale"]["poisson_folds"]),
            poisson_seed=int(raw["downscale"]["poisson_seed"]),
            poisson_tolerance=float(raw["downscale"]["poisson_tolerance"]),
            poisson_max_iterations=int(raw["downscale"]["poisson_max_iterations"]),
            poisson_coefficient_bound=float(downscale["poisson_coefficient_bound"]),
            default_method=str(downscale["default_method"]),
            fixed_methods=dict(downscale["fixed_methods"]),
            ipf_tolerance=float(raw["downscale"]["ipf_tolerance"]),
            ipf_max_iterations=int(raw["downscale"]["ipf_max_iterations"]),
        ),
        output_fields=OutputFieldConfig(
            count_mapping=count_mapping,
            ff_mapping=ff_mapping,
            ratio_fields=ratio_fields,
        ),
        validation=ValidationConfig(
            eurostat_grid=validation["eurostat_grid"],
            eurostat_resolution_m=int(validation["eurostat_resolution_m"]),
            density_thresholds_population_km2=density_thresholds,
            within_tolerance_fraction=float(
                validation["within_tolerance_fraction"]
            ),
            report_pattern=validation["report_pattern"],
            checkpoint_pattern=validation["checkpoint_pattern"],
        ),
        jobs=JobConfig(**raw["jobs"]),
        logh=raw["dwelling"]["logh"],
        vacant_code=raw["vacant"]["ccthp"],
        owner_code=raw["owner_occupied"]["ccthp"],
        let_code=raw["let"]["ccthp"],
        social_code=raw["social_housing"]["catpro2"],
        recent_transfer={
            int(vintage): code for vintage, code in raw["recent_transfer"].items()
        },
        jannath_min=int(raw["cleaning"]["jannath_min"]),
        dniv_code_threshold=int(raw["cleaning"]["dniv_code_threshold"]),
        stoth_negative_missing=bool(raw["cleaning"]["stoth_negative_missing"]),
        nbetagemax_used=bool(raw["cleaning"]["nbetagemax_used"]),
        construction_period_starts=periods,
        second_home_rescaling=raw["second_home_rescaling"],
        grid_years=grid_years,
        temporal_2019_200m=str(
            Path(temporal["200m_destination"]) / temporal["200m_member"]
        ),
        temporal_2019_natural=str(
            Path(temporal["natural_destination"]) / temporal["natural_member"]
        ),
        cog_passage_path=raw["cog"]["passage_path"],
        cog_target_year=int(raw["cog"]["target_year"]),
        cog_missing_code_threshold=int(raw["cog"]["missing_code_threshold"]),
        cog_arrondissements=arrondissements,
    )


def coordinate_to_200m_cell(easting_m: float, northing_m: float) -> int:
    """Assign EPSG:3035 coordinates to a 200 m cell by the floor rule."""
    if not math.isfinite(easting_m) or not math.isfinite(northing_m):
        raise ValueError("coordinates must be finite")
    if easting_m < 0 or northing_m < 0:
        raise ValueError("EPSG:3035 coordinates must be non-negative")
    return cell_id(northing_m, easting_m, 200)


def classify_dwelling(
    row: Mapping[str, Any],
    second_home_column: str,
    second_home_code: str,
    recent_transfer_code: str,
    *,
    logh: str = "t",
    vacant_code: str = "V",
    owner_code: str = "P",
    let_code: str = "L",
    social_code: str = "F1",
    second_home_source: str = "own",
) -> dict[str, int]:
    """Classify one Fichiers fonciers dwelling row (section 6.3)."""
    is_dwelling = row.get("logh") == logh
    is_vacant = is_dwelling and row.get("ccthp") == vacant_code
    second_value = row.get(second_home_column)
    if second_home_source not in {"own", "hybrid_2024"}:
        raise ValueError(f"invalid second_home_source: {second_home_source}")
    later_status = row.get("rppo_rs_2024")
    effective_second = (
        later_status if second_home_source == "hybrid_2024"
        and later_status in {"RS", "RPPO"} else second_value
    )
    is_second_home = is_dwelling and effective_second == second_home_code
    is_extra_dwelling = (
        is_dwelling
        and not is_vacant
        and not is_second_home
        and row.get("ccthp") not in {owner_code, let_code}
    )
    is_extra_dwelling_without_null = (
        is_extra_dwelling and row.get("ccthp") is not None
    )
    is_recent_transfer = (
        is_dwelling
        and not is_vacant
        and not is_second_home
        and second_value == recent_transfer_code
    )
    is_main = is_dwelling and not is_vacant and not is_second_home
    is_owner = is_main and row.get("ccthp") == owner_code
    is_owner_second_home = is_second_home and row.get("ccthp") == owner_code
    is_owner_recent_transfer = (
        is_recent_transfer and row.get("ccthp") == owner_code
    )
    is_social = is_dwelling and row.get("catpro2") == social_code
    is_social_main = is_social and is_main
    house = is_dwelling and row.get("loghmais") == "t"
    flat = is_dwelling and row.get("loghappt") == "t"
    return {
        "dwelling": int(is_dwelling),
        "vacant": int(is_vacant),
        "second_home": int(is_second_home),
        "main_residence": int(is_main),
        "extra_dwellings": int(is_extra_dwelling),
        "extra_dwellings_without_null": int(is_extra_dwelling_without_null),
        "broad_second_homes": int(is_second_home or is_extra_dwelling),
        "broad_second_homes_without_null": int(
            is_second_home or is_extra_dwelling_without_null
        ),
        "broad_main_residences": int(is_main and not is_extra_dwelling),
        "broad_main_residences_without_null": int(
            is_main and not is_extra_dwelling_without_null
        ),
        "recent_transfer": int(is_recent_transfer),
        "owner_occupied_main_residence": int(is_owner),
        "owner_occupied_second_home": int(is_owner_second_home),
        "owner_occupied_recent_transfer": int(is_owner_recent_transfer),
        "social_housing": int(is_social),
        "social_housing_main_residence": int(is_social_main),
        "house": int(house),
        "flat": int(flat),
    }


def _clean_dnbniv(value: Any, threshold: int) -> int | None:
    if value is None:
        return None
    try:
        number = int(str(value).strip())
    except (TypeError, ValueError):
        return None
    return None if number >= threshold else number


def aggregate_dwelling_rows(
    rows: Iterable[Mapping[str, Any]],
    second_home_column: str,
    second_home_code: str,
    recent_transfer_code: str,
    *,
    vintage: int = 2022,
    logh: str = "t",
    vacant_code: str = "V",
    owner_code: str = "P",
    let_code: str = "L",
    social_code: str = "F1",
) -> dict[str, int | float | None]:
    """Aggregate a synthetic list of premises into one 200 m cell summary."""
    totals = {
        "dwellings": 0,
        "main_residences": 0,
        "vacant": 0,
        "second_homes": 0,
        "extra_dwellings": 0,
        "extra_dwellings_without_null": 0,
        "broad_second_homes": 0,
        "broad_second_homes_without_null": 0,
        "broad_main_residences": 0,
        "broad_main_residences_without_null": 0,
        "recent_transfers": 0,
        "owner_occupied_main_residences": 0,
        "owner_occupied_second_homes": 0,
        "owner_occupied_recent_transfers": 0,
        "social_housing": 0,
        "social_housing_main_residences": 0,
        "houses": 0,
        "flats": 0,
    }
    npiece_values: list[int] = []
    dnbniv_values: list[int] = []
    stoth_values: list[int] = []
    jannath_values: list[int] = []
    npiece_sum = npiece_sum_sq = 0
    dnbniv_sum = dnbniv_sum_sq = 0

    for row in rows:
        classified = classify_dwelling(
            row,
            second_home_column,
            second_home_code,
            recent_transfer_code,
            logh=logh,
            vacant_code=vacant_code,
            owner_code=owner_code,
            let_code=let_code,
            social_code=social_code,
        )
        if not classified["dwelling"]:
            continue
        totals["dwellings"] += 1
        totals["main_residences"] += classified["main_residence"]
        totals["vacant"] += classified["vacant"]
        totals["second_homes"] += classified["second_home"]
        for key in (
            "extra_dwellings",
            "extra_dwellings_without_null",
            "broad_second_homes",
            "broad_second_homes_without_null",
            "broad_main_residences",
            "broad_main_residences_without_null",
        ):
            totals[key] += classified[key]
        totals["recent_transfers"] += classified["recent_transfer"]
        totals["owner_occupied_main_residences"] += classified[
            "owner_occupied_main_residence"
        ]
        totals["owner_occupied_second_homes"] += classified[
            "owner_occupied_second_home"
        ]
        totals["owner_occupied_recent_transfers"] += classified[
            "owner_occupied_recent_transfer"
        ]
        totals["social_housing"] += classified["social_housing"]
        totals["social_housing_main_residences"] += classified[
            "social_housing_main_residence"
        ]
        totals["houses"] += classified["house"]
        totals["flats"] += classified["flat"]

        if classified["main_residence"]:
            try:
                npiece = int(row["npiece_i"])
            except (KeyError, TypeError, ValueError):
                npiece = None
            if npiece is not None:
                npiece_values.append(npiece)
                npiece_sum += npiece
                npiece_sum_sq += npiece * npiece

            dnbniv = _clean_dnbniv(row.get("dnbniv"), 80)
            if dnbniv is not None:
                dnbniv_values.append(dnbniv)
                dnbniv_sum += dnbniv
                dnbniv_sum_sq += dnbniv * dnbniv

            try:
                stoth = int(row["stoth"])
            except (KeyError, TypeError, ValueError):
                stoth = None
            if stoth is not None and stoth >= 0:
                stoth_values.append(stoth)

            try:
                jannath = int(row["jannath"])
            except (KeyError, TypeError, ValueError):
                jannath = None
            if jannath is not None and 1600 <= jannath <= vintage:
                jannath_values.append(jannath)

    totals.update(
        {
            "npiece_i_sum": npiece_sum,
            "npiece_i_sum_sq": npiece_sum_sq,
            "dnbniv_sum": dnbniv_sum,
            "dnbniv_sum_sq": dnbniv_sum_sq,
            "stoth_valid_count": len(stoth_values),
            "jannath_valid_count": len(jannath_values),
            "stoth_median": statistics.median(stoth_values) if stoth_values else None,
            "stoth_std": (
                statistics.pstdev(stoth_values) if len(stoth_values) > 1 else 0.0
                if stoth_values
                else None
            ),
            "jannath_median": (
                statistics.median(jannath_values) if jannath_values else None
            ),
            "jannath_std": (
                statistics.pstdev(jannath_values) if len(jannath_values) > 1 else 0.0
                if jannath_values
                else None
            ),
        }
    )
    return totals


def _file_signature(path: Path) -> dict[str, int | str]:
    stat = path.stat()
    return {
        "path": str(path.resolve()),
        "size": stat.st_size,
        "mtime_ns": stat.st_mtime_ns,
    }


def build_ff_cells_signature(
    vintage: int,
    config: OriginsConfig,
    input_files: Sequence[Path],
    code_version: int = 6,
    *,
    include_cog_arrondissements: bool = True,
) -> str:
    """Build the cache signature for one Fichiers fonciers vintage."""
    payload = {
        "version": code_version,
        "vintage": vintage,
        "config": {
            "dwelling": config.logh,
            "vacant": config.vacant_code,
            "owner": config.owner_code,
            "let": config.let_code,
            "social": config.social_code,
            "recent_transfer": config.recent_transfer[vintage],
            "jannath_min": config.jannath_min,
            "dniv_code_threshold": config.dniv_code_threshold,
            "stoth_negative_missing": config.stoth_negative_missing,
            "nbetagemax_used": config.nbetagemax_used,
            "construction_period_starts": config.construction_period_starts,
            "second_home_rescaling": config.second_home_rescaling,
            "cog_target_year": config.cog_target_year,
            "cog_missing_code_threshold": config.cog_missing_code_threshold,
            "cog_vintages": sorted(config.vintages),
            "cog_grid_years": sorted(config.grid_years),
            "vintage": vars(config.vintages[vintage]),
            "hybrid_vintage": (
                vars(config.vintages[2024])
                if config.vintages[vintage].second_home_source == "hybrid_2024"
                else None
            ),
        },
        "inputs": [_file_signature(path) for path in input_files],
    }
    if include_cog_arrondissements:
        payload["config"]["cog_arrondissements"] = config.cog_arrondissements
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True).encode("utf-8")
    ).hexdigest()


def build_ff_department_signature(
    vintage: int,
    config: OriginsConfig,
    department: str,
    filosofi_archive: Path,
    natural_archive: Path,
    grid_year: int,
) -> str:
    """Build the signature of one department checkpoint.

    It depends on the department's own partitions, the Filosofi archives and the
    configuration, not on the other departments of the area, so every area that
    needs the department reuses the same checkpoint.
    """
    files = [
        filosofi_archive,
        natural_archive,
        _partition_for_department(config, vintage, department),
    ]
    if config.vintages[vintage].second_home_source == "hybrid_2024":
        files.append(_partition_for_department(config, 2024, department))
    signature = build_ff_cells_signature(
        vintage, config, files, include_cog_arrondissements=False
    )
    return hashlib.sha256(
        f"{signature}:{department}:{grid_year}".encode("utf-8")
    ).hexdigest()


def prepare_filosofi_parquet(
    connection: duckdb.DuckDBPyConnection,
    source: Path,
    member: str,
    target: Path,
) -> None:
    """Cache one complete metropolitan Filosofi input as Parquet (6.3)."""
    signature = {"source": _file_signature(source), "member": member, "version": 1}
    metadata_path = target.with_suffix(".json")
    if target.is_file() and metadata_path.is_file():
        if json.loads(metadata_path.read_text(encoding="utf-8")) == signature:
            return
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(
        prefix="filosofi_parquet_", dir=target.parent
    ) as directory:
        csv_path = source_csv(source, member, Path(directory))
        csv_literal = _sql_literal(str(csv_path.resolve()))
        columns = {
            row[0] for row in connection.execute(
                f"DESCRIBE SELECT * FROM read_csv_auto({csv_literal}, header=true)"
            ).fetchall()
        }
        types = ", types={'lcog_geo': 'VARCHAR'}" if "lcog_geo" in columns else ""
        temporary = target.with_suffix(".tmp.parquet")
        write_parquet(
            connection,
            f"SELECT * FROM read_csv_auto({csv_literal}, header=true{types})",
            temporary,
        )
        replace_with_retry(temporary, target)
    temporary_metadata = metadata_path.with_suffix(".tmp.json")
    temporary_metadata.write_text(
        json.dumps(signature, sort_keys=True), encoding="utf-8"
    )
    replace_with_retry(temporary_metadata, metadata_path)


def _register_filosofi_parquet(
    connection: duckdb.DuckDBPyConnection, cells: Path, natural: Path
) -> None:
    """Load Filosofi lookup tables directly into DuckDB, without Python rows."""
    expression = commune_codes_sql("lcog_geo")
    connection.execute(
        f"""
        CREATE TEMP TABLE _filosofi_200m AS
        SELECT idcar_200m AS cell_code, array_to_string({expression}, ',') AS lcog_geo
        FROM read_parquet(?)
        """,
        [str(cells)],
    )
    connection.execute(
        """
        CREATE TEMP TABLE _natural_cells AS
        SELECT DISTINCT CASE WHEN regexp_full_match(
                idcar_nat, '^CRS3035RES[0-9]+mN[0-9]+E[0-9]+$'
            ) THEN idcar_nat
            ELSE error('invalid Filosofi natural-level identifier')
            END AS natural_cell_id,
            CAST(regexp_extract(idcar_nat, '^CRS3035RES([0-9]+)mN', 1) AS BIGINT)
                AS resolution_m,
            CAST(regexp_extract(idcar_nat, 'mN([0-9]+)E', 1) AS BIGINT)
                AS northing_m,
            CAST(regexp_extract(idcar_nat, 'E([0-9]+)$', 1) AS BIGINT)
                AS easting_m
        FROM read_parquet(?)
        """,
        [str(natural)],
    )
    invalid = connection.execute(
        """
        SELECT count(*) FROM _natural_cells
        WHERE natural_cell_id IS NULL OR resolution_m < 200 OR resolution_m % 200 <> 0
            OR northing_m % resolution_m <> 0 OR easting_m % resolution_m <> 0
        """
    ).fetchone()[0]
    if invalid:
        raise ValueError("invalid Filosofi natural-level cell coordinates")
    if not connection.execute("SELECT count(*) FROM _natural_cells").fetchone()[0]:
        raise ValueError("Filosofi natural-level file contains no cells")


def _filosofi_200m_map(
    connection: duckdb.DuckDBPyConnection,
    archive: Path,
    temporary_directory: Path,
) -> dict[str, str]:
    """Read Filosofi 200 m commune intersections for location diagnostics."""
    with tempfile.TemporaryDirectory(
        prefix="filosofi_200m_", dir=temporary_directory
    ) as directory:
        csv_path = source_csv(archive, "carreaux_200m_met.csv", Path(directory))
        rows = connection.execute(
            f"""
            SELECT idcar_200m, array_to_string({commune_codes_sql('lcog_geo')}, ',')
            FROM read_csv_auto(?, header=true, types={{'lcog_geo': 'VARCHAR'}})
            """,
            [str(csv_path)],
        ).fetchall()
    return {
        str(cell): "" if commune is None else str(commune)
        for cell, commune in rows
    }


def _filosofi_natural_ids(
    connection: duckdb.DuckDBPyConnection,
    archive: Path,
    temporary_directory: Path,
) -> NaturalCellLookup:
    """Read and index metropolitan Filosofi natural-level cell identifiers."""
    with tempfile.TemporaryDirectory(
        prefix="filosofi_natural_", dir=temporary_directory
    ) as directory:
        csv_path = source_csv(
            archive, "carreaux_nivNaturel_met.csv", Path(directory)
        )
        rows = connection.execute(
            """
            SELECT DISTINCT idcar_nat
            FROM read_csv_auto(?, header=true)
            """,
            [str(csv_path)],
        ).fetchall()
    return build_natural_cell_lookup(str(row[0]) for row in rows)


def _partition_for_department(
    config: OriginsConfig,
    vintage: int,
    department: str,
) -> Path:
    pattern = config.vintages[vintage].parquet_pattern
    return Path(pattern.format(department=department))


def _quoted_identifier(value: str) -> str:
    return '"' + value.replace('"', '""') + '"'


def _sql_literal(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _temp_table_exists(
    connection: duckdb.DuckDBPyConnection,
    table_name: str,
) -> bool:
    return bool(
        connection.execute(
            "SELECT count(*) FROM information_schema.tables WHERE table_name = ?",
            [table_name],
        ).fetchone()[0]
    )


def _register_lookup_tables(
    connection: duckdb.DuckDBPyConnection,
    filosofi_200m: Mapping[str, str],
    natural_cell_lookup: NaturalCellLookup,
) -> None:
    if not _temp_table_exists(connection, "_filosofi_200m"):
        connection.register(
            "_filosofi_200m_input",
            pa.Table.from_pydict(
                {
                    "cell_code": list(filosofi_200m),
                    "lcog_geo": list(filosofi_200m.values()),
                }
            ),
        )
        try:
            connection.execute(
                """
                CREATE TEMP TABLE _filosofi_200m AS
                SELECT cell_code, lcog_geo FROM _filosofi_200m_input
                """
            )
        finally:
            connection.unregister("_filosofi_200m_input")

    if not _temp_table_exists(connection, "_natural_cells"):
        natural_rows = [
            {
                "natural_cell_id": code,
                "resolution_m": resolution,
                "northing_m": northing,
                "easting_m": easting,
            }
            for resolution, cells in natural_cell_lookup.items()
            for (northing, easting), code in cells.items()
        ]
        if not natural_rows:
            raise ValueError("Filosofi natural-level file contains no cells")
        connection.register(
            "_natural_cells_input",
            pa.Table.from_pylist(natural_rows),
        )
        try:
            connection.execute(
                """
                CREATE TEMP TABLE _natural_cells AS
                SELECT * FROM _natural_cells_input
                """
            )
        finally:
            connection.unregister("_natural_cells_input")


def _create_natural_cell_map(
    connection: duckdb.DuckDBPyConnection,
    partitions: Sequence[Path],
) -> None:
    paths = "[" + ", ".join(
        _sql_literal(str(path.resolve())) for path in partitions
    ) + "]"
    connection.execute(
        f"""
        CREATE OR REPLACE TEMP TABLE _ff_cell_map AS
        WITH grid_cells AS MATERIALIZED (
            SELECT DISTINCT
                CAST(floor(Y / 200) * 200 AS BIGINT) AS northing_m,
                CAST(floor(X / 200) * 200 AS BIGINT) AS easting_m
            FROM read_parquet({paths})
            WHERE X IS NOT NULL AND Y IS NOT NULL
                AND isfinite(X) AND isfinite(Y) AND X >= 0 AND Y >= 0
        ),
        keys AS MATERIALIZED (
            SELECT
                CAST(floor(p.northing_m / 200) AS BIGINT)
                    * 100000
                    + CAST(floor(p.easting_m / 200) AS BIGINT)
                    AS cell_id,
                resolutions.resolution_m,
                CAST(floor(p.northing_m / resolutions.resolution_m)
                    * resolutions.resolution_m AS BIGINT) AS northing_m,
                CAST(floor(p.easting_m / resolutions.resolution_m)
                    * resolutions.resolution_m AS BIGINT) AS easting_m
            FROM grid_cells AS p
            CROSS JOIN (
                SELECT DISTINCT resolution_m FROM _natural_cells
            ) AS resolutions
        ),
        matches AS (
            SELECT keys.cell_id, n.natural_cell_id
            FROM keys
            JOIN _natural_cells AS n
              ON n.resolution_m = keys.resolution_m
             AND n.northing_m = keys.northing_m
             AND n.easting_m = keys.easting_m
        )
        SELECT cell_id,
            min(natural_cell_id) AS natural_cell_id,
            count(*) AS matching_natural_cells
        FROM matches
        GROUP BY cell_id
        """
    )
    ambiguous = connection.execute(
        """
        SELECT cell_id FROM _ff_cell_map
        WHERE matching_natural_cells > 1
        LIMIT 1
        """
    ).fetchone()
    if ambiguous is not None:
        raise ValueError(
            f"multiple natural-level cells match 200 m cell {ambiguous[0]}"
        )


def derived_departments_for_pilot(
    connection: duckdb.DuckDBPyConnection,
    pilot_department: str,
) -> set[str]:
    """Derive departments sharing natural cells reached by the pilot."""
    rows = connection.execute(
        """
        WITH cells AS (
            SELECT cell_code, lcog_geo,
                CAST(regexp_extract(
                    cell_code, 'RES200mN([0-9]+)E([0-9]+)', 1
                ) AS BIGINT) AS northing_m,
                CAST(regexp_extract(
                    cell_code, 'RES200mN([0-9]+)E([0-9]+)', 2
                ) AS BIGINT) AS easting_m
            FROM _filosofi_200m
            WHERE lcog_geo IS NOT NULL
        ),
        pilot_natural AS (
            SELECT DISTINCT natural_cells.natural_cell_id
            FROM cells
            CROSS JOIN (
                SELECT DISTINCT resolution_m FROM _natural_cells
            ) AS resolutions
            JOIN _natural_cells AS natural_cells
              ON natural_cells.resolution_m = resolutions.resolution_m
             AND natural_cells.northing_m
                    = floor(cells.northing_m / resolutions.resolution_m)
                      * resolutions.resolution_m
             AND natural_cells.easting_m
                    = floor(cells.easting_m / resolutions.resolution_m)
                      * resolutions.resolution_m
            CROSS JOIN UNNEST(string_split(cells.lcog_geo, ',')) AS commune(code)
            WHERE left(trim(commune.code), length(?)) = ?
        ),
        neighbor_communes AS (
            SELECT DISTINCT trim(commune.code) AS commune_code
            FROM cells
            CROSS JOIN (
                SELECT DISTINCT resolution_m FROM _natural_cells
            ) AS resolutions
            JOIN _natural_cells AS natural_cells
              ON natural_cells.resolution_m = resolutions.resolution_m
             AND natural_cells.northing_m
                    = floor(cells.northing_m / resolutions.resolution_m)
                      * resolutions.resolution_m
             AND natural_cells.easting_m
                    = floor(cells.easting_m / resolutions.resolution_m)
                      * resolutions.resolution_m
            JOIN pilot_natural
              ON pilot_natural.natural_cell_id = natural_cells.natural_cell_id
            CROSS JOIN UNNEST(string_split(cells.lcog_geo, ',')) AS commune(code)
        )
        SELECT commune_code FROM neighbor_communes
        """,
        [pilot_department, pilot_department],
    ).fetchall()
    departments = derived_departments(str(row[0]) for row in rows)
    if pilot_department not in departments:
        raise ValueError(
            f"Filosofi 200 m map does not reach pilot department "
            f"{pilot_department!r}"
        )
    return departments


def _pilot_department(path: str | Path = "config/pilot.yaml") -> str:
    with Path(path).open(encoding="utf-8") as stream:
        value = yaml.safe_load(stream)["department"]
    department = str(value).strip()
    if not department:
        raise ValueError("config/pilot.yaml has an empty department")
    return department


def _pilot_selection(
    connection: duckdb.DuckDBPyConnection,
    cells: Path,
    pilot_path: Path,
    cache: Path,
) -> tuple[set[str], set[str]]:
    """Select pilot natural cells and their departments from Filosofi (6.3)."""
    department = _pilot_department(pilot_path)
    signature = {
        "version": 1,
        "cells": _file_signature(cells),
        "pilot": _file_signature(pilot_path),
    }
    if cache.is_file():
        payload = json.loads(cache.read_text(encoding="utf-8"))
        if payload.get("signature") == signature:
            ids = payload["natural_cell_ids"]
            departments = payload["departments"]
            if (
                not isinstance(ids, list)
                or not ids
                or not all(isinstance(value, str) and value for value in ids)
                or not isinstance(departments, list)
                or not all(isinstance(value, str) and value for value in departments)
                or department not in departments
            ):
                raise ValueError(f"invalid pilot selection cache: {cache}")
            return set(ids), set(departments)

    expression = commune_codes_sql("lcog_geo")
    row = connection.execute(
        f"""
        WITH cells AS MATERIALIZED (
            SELECT idcar_nat, {expression} AS codes FROM read_parquet(?)
        ),
        pilot AS MATERIALIZED (
            SELECT DISTINCT idcar_nat FROM cells
            WHERE list_count(list_filter(
                codes, code -> left(code, length(?)) = ?
            )) > 0
        ),
        selected AS (
            SELECT cells.codes FROM cells SEMI JOIN pilot USING (idcar_nat)
        )
        SELECT (SELECT list(idcar_nat ORDER BY idcar_nat) FROM pilot),
            list(DISTINCT CASE
                WHEN upper(left(commune.code, 2)) IN ('2A', '2B')
                THEN upper(left(commune.code, 2))
                ELSE left(commune.code, 2) END)
        FROM selected CROSS JOIN UNNEST(codes) AS commune(code)
        """,
        [str(cells), department, department],
    ).fetchone()
    ids, departments = row
    if (
        not ids
        or any(not isinstance(value, str) or not value for value in ids)
        or not departments
        or department not in departments
    ):
        raise ValueError(
            f"Filosofi 200 m map does not reach pilot department {department!r}"
        )
    result = {
        "signature": signature,
        "natural_cell_ids": sorted(ids),
        "departments": sorted(departments),
    }
    temporary = cache.with_suffix(".tmp.json")
    temporary.write_text(json.dumps(result, sort_keys=True), encoding="utf-8")
    replace_with_retry(temporary, cache)
    return set(ids), set(departments)


def build_department_ff_cells(
    connection: duckdb.DuckDBPyConnection,
    vintage: int,
    department: str,
    config: OriginsConfig,
    filosofi_200m: Mapping[str, str],
    natural_cell_lookup: NaturalCellLookup,
) -> tuple[str, dict[str, int]]:
    """Classify one department in DuckDB and return its staging table."""
    started = time.perf_counter()
    vintage_config = config.vintages[vintage]
    partition = _partition_for_department(config, vintage, department)
    if not partition.is_file():
        raise FileNotFoundError(partition)

    _register_lookup_tables(connection, filosofi_200m, natural_cell_lookup)
    if not _temp_table_exists(connection, "_ff_cell_map"):
        _create_natural_cell_map(connection, [partition])

    source = str(partition.resolve())
    available = {
        row[0]
        for row in connection.execute(
            "DESCRIBE SELECT * FROM read_parquet(?)",
            [source],
        ).fetchall()
    }
    vintage_config = config.vintages[vintage]
    required = {
        "idcom",
        "X",
        "Y",
        "logh",
        "ccthp",
        vintage_config.second_home_column,
    }
    hybrid = vintage_config.second_home_source == "hybrid_2024"
    if hybrid:
        if vintage not in {2021, 2022}:
            raise ValueError(
                "hybrid_2024 is only available for vintages 2021 and 2022"
            )
        required.add("idlocal")
    missing = required - available
    if missing:
        raise ValueError(
            f"department {department} is missing required FF columns: "
            + ", ".join(sorted(missing))
        )

    def field(name: str, alias: str | None = None) -> str:
        output_name = alias or name
        expression = (
            f"source.{_quoted_identifier(name)}"
            if name in available
            else "NULL"
        )
        return f"{expression} AS {_quoted_identifier(output_name)}"

    fields = [
        "idlocal",
        "X",
        "Y",
        "logh",
        "ccthp",
        "catpro2",
        "npiece_i",
        "dnbniv",
        "stoth",
        "jannath",
        "loghmais",
        "loghappt",
    ]
    source_fields = [field(name) for name in fields]
    source_fields.extend(
        [
            field("idcom"),
            field(vintage_config.second_home_column, "second_home_value"),
        ]
    )
    join_sql = ""
    parameters = [source]
    if hybrid:
        later_partition = _partition_for_department(config, 2024, department)
        if not later_partition.is_file():
            raise FileNotFoundError(later_partition)
        later_source = str(later_partition.resolve())
        duplicate = connection.execute(
            "SELECT count(*) FROM (SELECT idlocal FROM read_parquet(?) "
            "WHERE idlocal IS NOT NULL GROUP BY idlocal HAVING count(*) > 1)",
            [later_source],
        ).fetchone()[0]
        if duplicate:
            raise ValueError(
                f"duplicate 2024 idlocal values in department {department}"
            )
        source_fields.append("later.rppo_rs AS rppo_rs_2024")
        join_sql = (
            "LEFT JOIN read_parquet(?) AS later "
            "ON source.idlocal = later.idlocal"
        )
        parameters.append(later_source)
    else:
        source_fields.append("NULL AS rppo_rs_2024")
    second_value = (
        "CASE WHEN rppo_rs_2024 IN ('RS', 'RPPO') THEN rppo_rs_2024 "
        "ELSE second_home_value END"
        if hybrid else _quoted_identifier("second_home_value")
    )
    original_value = _quoted_identifier("second_home_value")
    logh = _sql_literal(config.logh)
    vacant = _sql_literal(config.vacant_code)
    owner = _sql_literal(config.owner_code)
    let = _sql_literal(config.let_code)
    social = _sql_literal(config.social_code)
    second_home = _sql_literal(vintage_config.second_home_code)
    recent = _sql_literal(config.recent_transfer[vintage])
    dnbniv_threshold = config.dniv_code_threshold
    jannath_min = config.jannath_min
    stoth_valid = "TRY_CAST(stoth AS BIGINT) IS NOT NULL"
    stoth_negative_diagnostic = "FALSE"
    if config.stoth_negative_missing:
        stoth_valid += " AND TRY_CAST(stoth AS BIGINT) >= 0"
        stoth_negative_diagnostic = "TRY_CAST(stoth AS BIGINT) < 0"
    cell_code = (
        "'CRS3035RES200mN' || CAST(CAST(floor(Y / 200) * 200 AS BIGINT) AS VARCHAR)"
        " || 'E' || CAST(CAST(floor(X / 200) * 200 AS BIGINT) AS VARCHAR)"
    )
    valid_location = (
        "X IS NOT NULL AND Y IS NOT NULL AND isfinite(X) AND isfinite(Y) "
        "AND X >= 0 AND Y >= 0"
    )
    table_name = f"_ff_department_{department.lower()}"
    separator_pattern = _sql_literal(r"\s*,\s*")
    connection.execute(
        f"""
        CREATE OR REPLACE TEMP TABLE {_quoted_identifier(table_name)} AS
        WITH source AS (
            SELECT {', '.join(source_fields)}
            FROM read_parquet(?) AS source
            {join_sql}
        ),
        located AS (
            SELECT *,
                CASE WHEN {valid_location}
                    THEN CAST(floor(Y / 200) AS BIGINT) * 100000
                        + CAST(floor(X / 200) AS BIGINT)
                END AS cell_id,
                CASE WHEN {valid_location} THEN {cell_code} END AS cell_code,
                ({valid_location}) AS valid_location
            FROM source
        ),
        classified AS (
            SELECT location.*,
                CASE WHEN logh = {logh} THEN 1 ELSE 0 END AS dwelling,
                CASE WHEN logh = {logh} AND ccthp = {vacant}
                    THEN 1 ELSE 0 END AS vacant,
                CASE WHEN logh = {logh} AND {second_value} = {second_home}
                    THEN 1 ELSE 0 END AS second_home,
                CASE WHEN logh = {logh} AND ccthp IS DISTINCT FROM {vacant}
                    AND {original_value} = {recent}
                    AND ({second_value}) IS DISTINCT FROM {second_home}
                    THEN 1 ELSE 0 END AS recent_transfer,
                CASE WHEN logh = {logh}
                    AND ccthp IS DISTINCT FROM {vacant}
                    AND {second_value} IS DISTINCT FROM {second_home}
                    THEN 1 ELSE 0 END AS main_residence,
                CASE WHEN logh = {logh}
                    AND ccthp IS DISTINCT FROM {vacant}
                    AND {second_value} IS DISTINCT FROM {second_home}
                    AND ccthp IS DISTINCT FROM {owner}
                    AND ccthp IS DISTINCT FROM {let}
                    THEN 1 ELSE 0 END AS extra_dwellings,
                CASE WHEN logh = {logh}
                    AND ccthp IS DISTINCT FROM {vacant}
                    AND {second_value} IS DISTINCT FROM {second_home}
                    AND ccthp IS DISTINCT FROM {owner}
                    AND ccthp IS DISTINCT FROM {let}
                    AND ccthp IS NOT NULL
                    THEN 1 ELSE 0 END AS extra_dwellings_without_null,
                CASE WHEN logh = {logh}
                    AND ccthp IS DISTINCT FROM {vacant}
                    AND {second_value} IS DISTINCT FROM {second_home}
                    AND ccthp = {owner}
                    THEN 1 ELSE 0 END AS owner_occupied_main_residence,
                CASE WHEN logh = {logh}
                    AND {second_value} = {second_home}
                    AND ccthp = {owner}
                    THEN 1 ELSE 0 END AS owner_occupied_second_home,
                CASE WHEN logh = {logh}
                    AND ccthp IS DISTINCT FROM {vacant}
                    AND {original_value} = {recent}
                    AND ({second_value}) IS DISTINCT FROM {second_home}
                    AND ccthp = {owner}
                    THEN 1 ELSE 0 END AS owner_occupied_recent_transfer,
                CASE WHEN logh = {logh} AND catpro2 = {social}
                    THEN 1 ELSE 0 END AS social_housing,
                CASE WHEN logh = {logh} AND catpro2 = {social}
                    AND ccthp IS DISTINCT FROM {vacant}
                    AND {second_value} IS DISTINCT FROM {second_home}
                    THEN 1 ELSE 0 END AS social_housing_main_residence,
                CASE WHEN logh = {logh} AND loghmais = 't'
                    THEN 1 ELSE 0 END AS house,
                CASE WHEN logh = {logh} AND loghappt = 't'
                    THEN 1 ELSE 0 END AS flat,
                TRY_CAST(npiece_i AS BIGINT) AS npiece_i_clean,
                CASE
                    WHEN regexp_full_match(trim(CAST(dnbniv AS VARCHAR)),
                                           '^[+-]?[0-9]+$')
                     AND TRY_CAST(trim(CAST(dnbniv AS VARCHAR)) AS BIGINT)
                        < {dnbniv_threshold}
                        THEN TRY_CAST(trim(CAST(dnbniv AS VARCHAR)) AS BIGINT)
                END AS dnbniv_clean,
                CASE
                    WHEN {stoth_valid}
                        THEN TRY_CAST(stoth AS BIGINT)
                END AS stoth_clean,
                CASE
                    WHEN TRY_CAST(jannath AS INTEGER) BETWEEN {jannath_min}
                         AND {vintage}
                        THEN TRY_CAST(jannath AS INTEGER)
                END AS jannath_clean
            FROM located AS location
        ),
        categorized AS (
            SELECT classified.*,
                second_home + extra_dwellings AS broad_second_homes,
                second_home + extra_dwellings_without_null
                    AS broad_second_homes_without_null,
                main_residence - extra_dwellings AS broad_main_residences,
                main_residence - extra_dwellings_without_null
                    AS broad_main_residences_without_null
            FROM classified
        )
        SELECT categorized.*,
            nat_cell.natural_cell_id,
            CASE WHEN categorized.idcom IS NOT NULL
                AND filosofi.lcog_geo IS NOT NULL
                AND NOT list_contains(
                    regexp_split_to_array(
                        CAST(filosofi.lcog_geo AS VARCHAR), {separator_pattern}
                    ),
                    trim(CAST(categorized.idcom AS VARCHAR))
                )
                THEN 1 ELSE 0 END AS idcom_commune_mismatch
        FROM categorized
        LEFT JOIN _ff_cell_map AS nat_cell USING (cell_id)
        LEFT JOIN _filosofi_200m AS filosofi
          ON filosofi.cell_code = categorized.cell_code
        """,
        parameters,
    )
    diagnostic_keys = (
        "premises_without_coordinates",
        "main_residences_outside_natural_cells",
        "dnbniv_code_values",
        "stoth_negative_missing",
        "jannath_below_min",
        "jannath_above_vintage",
        "idcom_commune_mismatch",
    )
    diagnostic_values = connection.execute(
        f"""
            SELECT
                count(*) FILTER (WHERE NOT valid_location),
                count(*) FILTER (WHERE dwelling = 1 AND main_residence = 1
                    AND natural_cell_id IS NULL),
                count(*) FILTER (WHERE main_residence = 1
                    AND dnbniv IS NOT NULL AND dnbniv_clean IS NULL),
                count(*) FILTER (WHERE main_residence = 1
                    AND {stoth_negative_diagnostic}),
                count(*) FILTER (WHERE main_residence = 1
                    AND TRY_CAST(jannath AS INTEGER) < {jannath_min}),
                count(*) FILTER (WHERE main_residence = 1
                    AND TRY_CAST(jannath AS INTEGER) > {vintage}),
                count(*) FILTER (WHERE dwelling = 1
                    AND idcom_commune_mismatch = 1)
            FROM {_quoted_identifier(table_name)}
            """
    ).fetchone()
    diagnostics = {
        key: int(value)
        for key, value in zip(diagnostic_keys, diagnostic_values, strict=True)
    }
    if hybrid:
        branch_counts = connection.execute(
            f"""
            SELECT count(*) FILTER (WHERE rppo_rs_2024 = 'RS'),
                count(*) FILTER (WHERE rppo_rs_2024 = 'RPPO'),
                count(*) FILTER (WHERE rppo_rs_2024 IS NULL
                    OR rppo_rs_2024 NOT IN ('RS', 'RPPO'))
            FROM {_quoted_identifier(table_name)} WHERE dwelling = 1
            """
        ).fetchone()
        diagnostics.update(dict(zip(
            ("hybrid_settled_rs", "hybrid_settled_rppo", "hybrid_fallback"),
            map(int, branch_counts), strict=True,
        )))
    LOGGER.info(
        "Fichiers fonciers vintage %s department %s classified in %.2f seconds",
        vintage,
        department,
        time.perf_counter() - started,
    )
    return table_name, diagnostics


def _covariate_fields(config: OriginsConfig, cell_count: str) -> str:
    """Return dwelling-level SQL aggregates for section 6.3."""
    first, second, third = config.construction_period_starts
    periods = {
        "av45": f"jannath_clean < {first}",
        "45_70": f"jannath_clean >= {first} AND jannath_clean < {second}",
        "70_90": f"jannath_clean >= {second} AND jannath_clean < {third}",
        "ap90": f"jannath_clean >= {third}",
        "inc": "jannath_clean IS NULL",
    }
    fields = [
        "sum(house * main_residence) AS main_residence_houses",
        "sum(flat * main_residence) AS main_residence_flats",
        "sum(house * main_residence) / nullif(sum(main_residence), 0) AS house_share",
        "sum(owner_occupied_main_residence) / nullif(sum(main_residence), 0) "
        "AS owner_share",
        "sum(second_home) / nullif(sum(dwelling), 0) AS second_home_share",
        "sum(social_housing_main_residence) / nullif(sum(main_residence), 0) "
        "AS social_share",
        f"sum(main_residence) / ({cell_count}) AS main_residences_per_200m",
    ]
    for column in ("npiece_i_clean", "dnbniv_clean"):
        name = column.removesuffix("_clean")
        for operation, suffix in (("avg", "mean"), ("stddev_pop", "std")):
            fields.append(
                f"{operation}({column}) FILTER (WHERE main_residence = 1) "
                f"AS {name}_{suffix}"
            )
    for name, condition in periods.items():
        count = f"count(*) FILTER (WHERE main_residence = 1 AND {condition})"
        fields.extend((
            f"{count} AS construction_{name}",
            f"{count} / nullif(sum(main_residence), 0) AS construction_{name}_share",
        ))
    return ",\n".join(fields)


def aggregate_staged_ff_cells(
    connection: duckdb.DuckDBPyConnection,
    staging_tables: Sequence[str],
    vintage: int,
    config: OriginsConfig | None = None,
) -> pa.Table:
    """Aggregate staged premise classifications per 200 m cell in DuckDB."""
    if not staging_tables:
        raise ValueError("at least one staged department table is required")
    if config is None:
        config = load_origins_config()
    union = " UNION ALL ".join(
        f"SELECT * FROM {_quoted_identifier(table)}" for table in staging_tables
    )
    return connection.execute(
        f"""
        SELECT ? AS vintage, cell_id,
            coalesce(natural_cell_id, '') AS natural_cell_id,
            sum(dwelling) AS dwellings,
            sum(main_residence) AS main_residences,
            sum(vacant) AS vacant,
            sum(second_home) AS second_homes,
            sum(extra_dwellings) AS extra_dwellings,
            sum(extra_dwellings_without_null)
                AS extra_dwellings_without_null,
            sum(broad_second_homes) AS broad_second_homes,
            sum(broad_second_homes_without_null)
                AS broad_second_homes_without_null,
            sum(broad_main_residences) AS broad_main_residences,
            sum(broad_main_residences_without_null)
                AS broad_main_residences_without_null,
            sum(recent_transfer) AS recent_transfers,
            sum(owner_occupied_main_residence)
                AS owner_occupied_main_residences,
            sum(owner_occupied_second_home) AS owner_occupied_second_homes,
            sum(owner_occupied_recent_transfer)
                AS owner_occupied_recent_transfers,
            sum(social_housing) AS social_housing,
            sum(social_housing_main_residence)
                AS social_housing_main_residences,
            sum(house) AS houses,
            sum(flat) AS flats,
            coalesce(sum(npiece_i_clean) FILTER (WHERE main_residence = 1), 0)
                AS npiece_i_sum,
            coalesce(sum(npiece_i_clean * npiece_i_clean)
                FILTER (WHERE main_residence = 1), 0) AS npiece_i_sum_sq,
            coalesce(sum(dnbniv_clean) FILTER (WHERE main_residence = 1), 0)
                AS dnbniv_sum,
            coalesce(sum(dnbniv_clean * dnbniv_clean)
                FILTER (WHERE main_residence = 1), 0) AS dnbniv_sum_sq,
            median(stoth_clean) FILTER (WHERE main_residence = 1)
                AS stoth_median,
            stddev_pop(stoth_clean) FILTER (WHERE main_residence = 1)
                AS stoth_std,
            count(stoth_clean) FILTER (WHERE main_residence = 1)
                AS stoth_valid_count,
            median(jannath_clean) FILTER (WHERE main_residence = 1)
                AS jannath_median,
            stddev_pop(jannath_clean) FILTER (WHERE main_residence = 1)
                AS jannath_std,
            count(jannath_clean) FILTER (WHERE main_residence = 1)
                AS jannath_valid_count,
            {_covariate_fields(config, "1.0")}
        FROM ({union}) AS staged
        WHERE valid_location AND dwelling = 1
        GROUP BY cell_id, natural_cell_id
        ORDER BY cell_id
        """,
        [vintage],
    ).to_arrow_table()


def aggregate_staged_ff_natural(
    connection: duckdb.DuckDBPyConnection,
    staging_tables: Sequence[str],
    vintage: int,
    config: OriginsConfig,
) -> pa.Table:
    """Aggregate dwellings directly at natural level for section 6.3."""
    if not staging_tables:
        raise ValueError("at least one staged department table is required")
    union = " UNION ALL ".join(
        f"SELECT * FROM {_quoted_identifier(table)}" for table in staging_tables
    )
    resolution = config.downscale.cell_resolution_m
    cell_count = (
        f"pow(CAST(regexp_extract(natural_cell_id, 'RES([0-9]+)mN', 1) "
        f"AS DOUBLE) / {resolution}, 2)"
    )
    return connection.execute(
        f"""
        SELECT ? AS vintage, natural_cell_id,
            sum(dwelling) AS dwellings, sum(main_residence) AS main_residences,
            median(stoth_clean) FILTER (WHERE main_residence = 1) AS stoth_median,
            stddev_pop(stoth_clean) FILTER (WHERE main_residence = 1) AS stoth_std,
            median(jannath_clean) FILTER (WHERE main_residence = 1) AS jannath_median,
            stddev_pop(jannath_clean) FILTER (WHERE main_residence = 1) AS jannath_std,
            {_covariate_fields(config, cell_count)}
        FROM ({union}) AS staged
        WHERE valid_location AND dwelling = 1 AND natural_cell_id IS NOT NULL
        GROUP BY natural_cell_id
        ORDER BY natural_cell_id
        """,
        [vintage],
    ).to_arrow_table()


def aggregate_staged_ff_cell_communes(
    connection: duckdb.DuckDBPyConnection,
    staging_tables: Sequence[str],
    config: OriginsConfig | None = None,
) -> pa.Table:
    """Aggregate cell weights by the communes of their main residences."""
    if not staging_tables:
        raise ValueError("at least one staged department table is required")
    if config is None:
        config = load_origins_config()
    first, second, third = config.construction_period_starts
    periods = {
        "av45": f"jannath_clean < {first}",
        "45_70": f"jannath_clean >= {first} AND jannath_clean < {second}",
        "70_90": f"jannath_clean >= {second} AND jannath_clean < {third}",
        "ap90": f"jannath_clean >= {third}",
        "inc": "jannath_clean IS NULL",
    }
    construction = ",\n".join(
        f"count(*) FILTER (WHERE main_residence = 1 AND {condition}) "
        f"AS construction_{name}"
        for name, condition in periods.items()
    )
    union = " UNION ALL ".join(
        f"SELECT * FROM {_quoted_identifier(table)}" for table in staging_tables
    )
    return connection.execute(
        f"""
        SELECT cell_id, trim(CAST(idcom AS VARCHAR)) AS commune_code,
            sum(main_residence) AS main_residences,
            sum(owner_occupied_main_residence)
                AS owner_occupied_main_residences,
            sum(house * main_residence) AS main_residence_houses,
            sum(flat * main_residence) AS main_residence_flats,
            sum(social_housing_main_residence)
                AS social_housing_main_residences,
            {construction}
        FROM ({union}) AS staged
        WHERE valid_location AND dwelling = 1 AND idcom IS NOT NULL
            AND trim(CAST(idcom AS VARCHAR)) <> ''
        GROUP BY cell_id, commune_code
        ORDER BY cell_id, commune_code
        """
    ).to_arrow_table()


def _cell_communes_with_growth_units(
    connection: duckdb.DuckDBPyConnection,
    staging_tables: Sequence[str],
    coverage_files: Sequence[Path],
    vintage: int,
    config: OriginsConfig,
) -> tuple[pa.Table, dict[str, int]]:
    """Count 200 m cell communes and map stable COG growth units (6.3)."""
    from landgrid.origins.temporal import (
        build_stable_growth_units,
        load_cog_passage_edges,
    )

    union = " UNION ALL ".join(
        f"SELECT * FROM {_quoted_identifier(table)}" for table in staging_tables
    )
    codes = {
        config.cog_arrondissements.get(row[0], row[0])
        for row in connection.execute(
            "SELECT DISTINCT trim(CAST(idcom AS VARCHAR)) FROM read_parquet(?) "
            "WHERE idcom IS NOT NULL AND trim(CAST(idcom AS VARCHAR)) <> ''",
            [[str(path) for path in coverage_files]],
        ).fetchall()
    }
    years = sorted(
        {year for item in config.vintages for year in (item - 1, item)}
        | set(config.grid_years)
    )
    edges = {
        year: load_cog_passage_edges(
            config.cog_passage_path, source_year=year,
            target_year=config.cog_target_year,
        )
        for year in years
    }
    source_codes = {
        year: {source for source, _ in year_edges}
        for year, year_edges in edges.items()
    }
    missing = codes - source_codes[vintage]
    previous_present = missing & source_codes[vintage - 1]
    source_year = vintage
    if (
        len(missing) > config.cog_missing_code_threshold
        and len(previous_present) * 2 > len(missing)
    ):
        source_year = vintage - 1
    cog = {
        "source_year": source_year,
        "vintage_year_missing_codes": len(missing),
        "previous_year_present_codes": len(previous_present),
        "selected_year_missing_codes": len(codes - source_codes[source_year]),
        "coverage_partition_count": len(coverage_files),
    }
    LOGGER.info(
        "COG source year %s; missing from vintage year %s; present in previous "
        "year %s; missing from selected year %s; coverage partitions %s",
        source_year, cog["vintage_year_missing_codes"],
        cog["previous_year_present_codes"], cog["selected_year_missing_codes"],
        cog["coverage_partition_count"],
    )
    mapping = build_stable_growth_units(
        tuple(edge for year_edges in edges.values() for edge in year_edges)
    ).code_to_unit
    missing_idcom = connection.execute(
        f"SELECT count(*) FROM ({union}) WHERE valid_location AND dwelling = 1 "
        "AND (idcom IS NULL OR trim(CAST(idcom AS VARCHAR)) = '')"
    ).fetchone()[0]
    if missing_idcom:
        raise ValueError(f"{missing_idcom} located dwellings have no commune code")
    cell_communes = aggregate_staged_ff_cell_communes(
        connection, staging_tables, config
    )
    connection.register("_ff_cell_communes_input", cell_communes)
    connection.register("_ff_cog_arrondissements", pa.table({
        "idcom": list(config.cog_arrondissements),
        "commune": list(config.cog_arrondissements.values()),
    }))
    connection.register("_ff_cog_units", pa.table({
        "idcom": list(mapping),
        "growth_unit": list(mapping.values()),
    }))
    try:
        unmapped = connection.execute(
            "SELECT count(DISTINCT commune_code) FROM _ff_cell_communes_input c "
            "LEFT JOIN _ff_cog_arrondissements a ON c.commune_code = a.idcom "
            "LEFT JOIN _ff_cog_units u "
            "ON coalesce(a.commune, c.commune_code) = u.idcom "
            "WHERE u.idcom IS NULL"
        ).fetchone()[0]
        if unmapped:
            raise ValueError(
                f"{unmapped} located dwelling commune codes lack COG units"
            )
        result = connection.execute(
            "SELECT c.cell_id, coalesce(a.commune, c.commune_code) AS idcom, "
            "u.growth_unit, sum(c.main_residences) AS main_residences "
            "FROM _ff_cell_communes_input c "
            "LEFT JOIN _ff_cog_arrondissements a ON c.commune_code = a.idcom "
            "JOIN _ff_cog_units u ON coalesce(a.commune, c.commune_code) = u.idcom "
            "GROUP BY ALL ORDER BY c.cell_id, idcom"
        ).to_arrow_table()
    finally:
        connection.unregister("_ff_cell_communes_input")
        connection.unregister("_ff_cog_arrondissements")
        connection.unregister("_ff_cog_units")
    return result, cog


def aggregate_staged_ff_communes(
    connection: duckdb.DuckDBPyConnection,
    staging_tables: Sequence[str],
    vintage: int,
) -> pa.Table:
    """Aggregate section-6.5 dwelling counts by FF commune code."""
    if not staging_tables:
        raise ValueError("at least one staged department table is required")
    union = " UNION ALL ".join(
        f"SELECT * FROM {_quoted_identifier(table)}" for table in staging_tables
    )
    return connection.execute(
        f"""
        SELECT ? AS vintage,
            trim(CAST(idcom AS VARCHAR)) AS commune_code,
            sum(dwelling) AS dwellings,
            sum(main_residence) AS main_residences,
            sum(vacant) AS vacant,
            sum(second_home) AS second_homes,
            sum(extra_dwellings) AS extra_dwellings,
            sum(extra_dwellings_without_null)
                AS extra_dwellings_without_null,
            sum(broad_second_homes) AS broad_second_homes,
            sum(broad_second_homes_without_null)
                AS broad_second_homes_without_null,
            sum(broad_main_residences) AS broad_main_residences,
            sum(broad_main_residences_without_null)
                AS broad_main_residences_without_null,
            sum(recent_transfer) AS recent_transfers,
            sum(owner_occupied_main_residence)
                AS owner_occupied_main_residences,
            sum(owner_occupied_second_home) AS owner_occupied_second_homes,
            sum(owner_occupied_recent_transfer)
                AS owner_occupied_recent_transfers,
            sum(social_housing_main_residence)
                AS social_housing_main_residences
        FROM ({union}) AS staged
        WHERE dwelling = 1 AND idcom IS NOT NULL
            AND trim(CAST(idcom AS VARCHAR)) <> ''
        GROUP BY commune_code
        ORDER BY commune_code
        """,
        [vintage],
    ).to_arrow_table()


def aggregate_staged_ff_extra_codes(
    connection: duckdb.DuckDBPyConnection,
    staging_tables: Sequence[str],
    residence_code_column: str,
) -> list[dict[str, int | str]]:
    """Aggregate additional dwelling counts by occupancy and residence code."""
    if not staging_tables:
        raise ValueError("at least one staged department table is required")
    if residence_code_column not in {"proba_rprs", "rppo_rs"}:
        raise ValueError(f"unsupported residence code column: {residence_code_column}")
    union = " UNION ALL ".join(
        f"SELECT * FROM {_quoted_identifier(table)}" for table in staging_tables
    )
    return (
        connection.execute(
            f"""
            WITH staged AS ({union})
            SELECT 'ccthp' AS code_type,
                coalesce(CAST(ccthp AS VARCHAR), '(null)') AS code,
                sum(extra_dwellings) AS extra_with_null,
                sum(extra_dwellings_without_null) AS extra_without_null
            FROM staged
            WHERE dwelling = 1 AND extra_dwellings = 1
            GROUP BY ccthp
            UNION ALL
            SELECT '{residence_code_column}' AS code_type,
                coalesce(CAST(second_home_value AS VARCHAR), '(null)') AS code,
                sum(extra_dwellings) AS extra_with_null,
                sum(extra_dwellings_without_null) AS extra_without_null
            FROM staged
            WHERE dwelling = 1 AND extra_dwellings = 1
            GROUP BY second_home_value
            ORDER BY code_type, code
            """
        )
        .to_arrow_table()
        .to_pylist()
    )


def build_ff_cells(
    vintage: int,
    departments: Sequence[str] | None = None,
    *,
    filosofi_200m_archive: str | Path | None = None,
    filosofi_natural_archive: str | Path | None = None,
    config_path: str | Path = "config/origins.yaml",
    pilot_config_path: str | Path = "config/pilot.yaml",
    output: str | Path | None = None,
    force: bool = False,
    second_home_source: str | None = None,
    year: int | None = None,
) -> dict[str, object]:
    """Build or reuse combined department 200 m dwelling cells."""
    config = load_origins_config(config_path)
    grid_year = config.downscale.output_year if year is None else year
    configured_cells, configured_natural = config.filosofi_sources(grid_year)
    if vintage not in config.vintages:
        raise ValueError(f"unsupported origins vintage: {vintage}")
    configured_source = config.vintages[vintage].second_home_source
    if second_home_source is not None:
        if second_home_source not in {"own", "hybrid_2024"}:
            raise ValueError(f"invalid second_home_source: {second_home_source}")
        config.vintages[vintage] = replace(
            config.vintages[vintage], second_home_source=second_home_source
        )
    hybrid = config.vintages[vintage].second_home_source == "hybrid_2024"
    if hybrid and vintage not in {2021, 2022}:
        raise ValueError(
            "hybrid_2024 is only available for vintages 2021 and 2022"
        )
    if (
        not hybrid
        and configured_source == "hybrid_2024"
        and (
            output is None
            or Path(output).resolve()
            == Path(config.report.output_directory).resolve()
        )
    ):
        raise ValueError("the own comparison requires a separate output directory")

    output_directory = Path(output or config.report.output_directory)
    output_directory.mkdir(parents=True, exist_ok=True)
    output_path = output_directory / config.report.ff_cells_pattern.format(
        vintage=vintage
    )
    natural_output_path = output_directory / (
        config.report.ff_natural_pattern.format(vintage=vintage)
    )
    commune_output_path = output_directory / (
        config.report.ff_communes_pattern.format(vintage=vintage)
    )
    cell_communes_output_path = output_directory / (
        config.report.ff_cell_communes_pattern.format(vintage=vintage)
    )
    extra_codes_output_path = output_directory / (
        config.report.ff_extra_codes_pattern.format(vintage=vintage)
    )
    metadata_path = output_directory / config.report.metadata_pattern.format(
        vintage=vintage
    )
    filosofi_archive = Path(filosofi_200m_archive or configured_cells)
    natural_archive = Path(filosofi_natural_archive or configured_natural)
    coverage_files = sorted(
        Path(path) for path in glob.glob(
            config.vintages[vintage].parquet_pattern.format(department="*")
        )
    )
    if not coverage_files:
        raise FileNotFoundError(f"no FF partitions found for vintage {vintage}")
    requested_departments = (
        None if departments is None
        else sorted({str(value).strip() for value in departments})
    )
    pilot_path = Path(pilot_config_path)
    pilot_signature = (
        _file_signature(pilot_path)
        if requested_departments is None and pilot_path.is_file()
        else None
    )
    if not force and all(path.is_file() for path in (
        output_path, natural_output_path, commune_output_path,
        cell_communes_output_path, extra_codes_output_path, metadata_path,
    )):
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        cached_departments = metadata.get("departments")
        counts = metadata.get("output_counts")
        selection_matches = (
            metadata.get("requested_departments") == requested_departments
            and (
                requested_departments is not None
                or (
                    pilot_signature is not None
                    and metadata.get("pilot_signature") == pilot_signature
                )
            )
        )
        if (
            selection_matches
            and isinstance(cached_departments, list)
            and isinstance(counts, dict)
            and isinstance(metadata.get("cog"), dict)
            and all(key in counts for key in (
                "row_count", "commune_row_count", "cell_communes_row_count",
                "extra_codes_row_count"
            ))
        ):
            input_files = [
                filosofi_archive, natural_archive, Path(config.cog_passage_path),
                *coverage_files,
                *[
                    _partition_for_department(config, vintage, department)
                    for department in cached_departments
                ],
            ]
            if hybrid:
                input_files.extend(
                    _partition_for_department(config, 2024, department)
                    for department in cached_departments
                )
            if all(path.is_file() for path in input_files):
                signature = build_ff_cells_signature(vintage, config, input_files)
                if grid_year != config.downscale.output_year:
                    signature = hashlib.sha256(
                        f"{signature}:{grid_year}".encode("utf-8")
                    ).hexdigest()
                if metadata.get("signature") == signature:
                    LOGGER.info("Reused FF output cache before loading inputs")
                    return {
                        "output": str(output_path),
                        "natural_output": str(natural_output_path),
                        "communes_output": str(commune_output_path),
                        "cell_communes_output": str(cell_communes_output_path),
                        "extra_codes_output": str(extra_codes_output_path),
                        "cached": True,
                        "signature": signature,
                        "departments": cached_departments,
                        "cog": metadata["cog"],
                        **counts,
                    }
    connection, spill = open_restricted_connection(output_directory)
    try:
        stage_started = time.perf_counter()
        if not filosofi_archive.is_file():
            raise FileNotFoundError(filosofi_archive)
        if not natural_archive.is_file():
            raise FileNotFoundError(natural_archive)
        cached_cells = output_directory / (
            config.report.filosofi_cells_cache_pattern.format(year=grid_year)
        )
        cached_natural = (
            output_directory / config.report.filosofi_natural_cache_pattern.format(
                year=grid_year
            )
        )
        prepare_filosofi_parquet(
            connection, filosofi_archive, "carreaux_200m_met.csv", cached_cells
        )
        prepare_filosofi_parquet(
            connection, natural_archive, "carreaux_nivNaturel_met.csv", cached_natural
        )
        LOGGER.info("Filosofi Parquet preparation: %.2f seconds",
                    time.perf_counter() - stage_started)
        stage_started = time.perf_counter()
        _register_filosofi_parquet(connection, cached_cells, cached_natural)
        LOGGER.info("Filosofi lookup loading: %.2f seconds",
                    time.perf_counter() - stage_started)
        stage_started = time.perf_counter()
        if departments is None:
            _, selected_departments = _pilot_selection(
                connection, cached_cells, pilot_path,
                cached_cells.with_suffix(".pilot.json"),
            )
            resolved_departments = sorted(selected_departments)
        else:
            resolved_departments = sorted({str(value).strip() for value in departments})
        if not resolved_departments or any(not value for value in resolved_departments):
            raise ValueError("at least one valid department is required")
        LOGGER.info("Department selection: %.2f seconds",
                    time.perf_counter() - stage_started)

        input_files = [
            filosofi_archive,
            natural_archive,
            Path(config.cog_passage_path),
            *coverage_files,
            *[
                _partition_for_department(config, vintage, department)
                for department in resolved_departments
            ],
        ]
        if hybrid:
            input_files.extend(
                _partition_for_department(config, 2024, department)
                for department in resolved_departments
            )
        if any(not path.is_file() for path in input_files):
            missing = [str(path) for path in input_files if not path.is_file()]
            raise FileNotFoundError("; ".join(missing))

        signature = build_ff_cells_signature(vintage, config, input_files)
        if grid_year != config.downscale.output_year:
            signature = hashlib.sha256(
                f"{signature}:{grid_year}".encode("utf-8")
            ).hexdigest()

        if (
            not force
            and output_path.is_file()
            and natural_output_path.is_file()
            and commune_output_path.is_file()
            and cell_communes_output_path.is_file()
            and extra_codes_output_path.is_file()
            and metadata_path.is_file()
        ):
            metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
            if metadata.get("signature") == signature and isinstance(
                metadata.get("cog"), dict
            ):
                counts = {
                    "row_count": int(
                        read_parquet(connection, output_path).aggregate(
                            "count(*)"
                        ).fetchone()[0]
                    ),
                    "commune_row_count": int(
                        read_parquet(connection, commune_output_path).aggregate(
                            "count(*)"
                        ).fetchone()[0]
                    ),
                    "cell_communes_row_count": int(
                        read_parquet(connection, cell_communes_output_path).aggregate(
                            "count(*)"
                        ).fetchone()[0]
                    ),
                    "extra_codes_row_count": int(
                        read_parquet(connection, extra_codes_output_path).aggregate(
                            "count(*)"
                        ).fetchone()[0]
                    ),
                }
                metadata.update({
                    "requested_departments": requested_departments,
                    "pilot_signature": pilot_signature,
                    "output_counts": counts,
                })
                temporary_metadata = metadata_path.with_suffix(".tmp.json")
                temporary_metadata.write_text(
                    json.dumps(metadata, indent=2, sort_keys=True), encoding="utf-8"
                )
                replace_with_retry(temporary_metadata, metadata_path)
                return {
                    "output": str(output_path),
                    "natural_output": str(natural_output_path),
                    "communes_output": str(commune_output_path),
                    "cell_communes_output": str(cell_communes_output_path),
                    "extra_codes_output": str(extra_codes_output_path),
                    "cached": True,
                    "signature": signature,
                    "departments": resolved_departments,
                    "cog": metadata["cog"],
                    **counts,
                }

        metadata_path.unlink(missing_ok=True)
        stage_started = time.perf_counter()
        _create_natural_cell_map(
            connection,
            [
                _partition_for_department(config, vintage, department)
                for department in resolved_departments
            ],
        )
        LOGGER.info("FF natural-cell map: %.2f seconds",
                    time.perf_counter() - stage_started)

        diagnostics = {
            "premises_without_coordinates": 0,
            "main_residences_outside_natural_cells": 0,
            "dnbniv_code_values": 0,
            "stoth_negative_missing": 0,
            "jannath_below_min": 0,
            "jannath_above_vintage": 0,
            "idcom_commune_mismatch": 0,
        }
        if hybrid:
            diagnostics.update({
                "hybrid_settled_rs": 0,
                "hybrid_settled_rppo": 0,
                "hybrid_fallback": 0,
            })
        department_diagnostics_all = {}
        staging_tables = []
        checkpoint_directory = output_directory / SHARED_FF_DIRECTORY / (
            config.report.ff_checkpoint_pattern.format(vintage=vintage)
        )
        checkpoint_directory.mkdir(parents=True, exist_ok=True)
        for department in resolved_departments:
            department_signature = build_ff_department_signature(
                vintage, config, department, filosofi_archive, natural_archive,
                grid_year,
            )
            stage_path = checkpoint_directory / (
                config.report.ff_checkpoint_data_pattern.format(department=department)
            )
            stage_metadata_path = checkpoint_directory / (
                config.report.ff_checkpoint_metadata_pattern.format(
                    department=department
                )
            )
            stage_metadata = {}
            if not force and stage_path.is_file() and stage_metadata_path.is_file():
                stage_metadata = json.loads(
                    stage_metadata_path.read_text(encoding="utf-8")
                )
            if stage_metadata.get("signature") == department_signature:
                table_name = f"_ff_department_{department.lower()}"
                connection.execute(
                    f"CREATE TEMP VIEW {_quoted_identifier(table_name)} AS "
                    f"SELECT * FROM read_parquet({_sql_literal(str(stage_path))})"
                )
                department_diagnostics = stage_metadata["diagnostics"]
                LOGGER.info("Reused FF department %s checkpoint", department)
            else:
                table_name, department_diagnostics = build_department_ff_cells(
                    connection,
                    vintage,
                    department,
                    config,
                    {},
                    {},
                )
                stage_started = time.perf_counter()
                temporary_stage = stage_path.with_suffix(f".{os.getpid()}.tmp.parquet")
                write_parquet(
                    connection,
                    f"SELECT * FROM {_quoted_identifier(table_name)}",
                    temporary_stage,
                )
                replace_with_retry(temporary_stage, stage_path)
                temporary_metadata = stage_metadata_path.with_suffix(
                    f".{os.getpid()}.tmp.json"
                )
                temporary_metadata.write_text(
                    json.dumps({
                        "signature": department_signature,
                        "diagnostics": department_diagnostics,
                    }, sort_keys=True),
                    encoding="utf-8",
                )
                replace_with_retry(temporary_metadata, stage_metadata_path)
                LOGGER.info("FF department %s checkpoint: %.2f seconds",
                            department, time.perf_counter() - stage_started)
            staging_tables.append(table_name)
            department_diagnostics_all[department] = department_diagnostics
            for key, value in department_diagnostics.items():
                diagnostics[key] += value
        stage_started = time.perf_counter()
        table = aggregate_staged_ff_cells(connection, staging_tables, vintage, config)
        natural_table = aggregate_staged_ff_natural(
            connection, staging_tables, vintage, config
        )
        commune_table = aggregate_staged_ff_communes(
            connection,
            staging_tables,
            vintage,
        )
        cell_communes_table, cog = _cell_communes_with_growth_units(
            connection, staging_tables, coverage_files, vintage, config
        )
        extra_codes = aggregate_staged_ff_extra_codes(
            connection,
            staging_tables,
            config.vintages[vintage].second_home_column,
        )
        LOGGER.info("FF aggregation: %.2f seconds",
                    time.perf_counter() - stage_started)
        extra_codes_table = pa.Table.from_pylist(
            extra_codes,
            schema=pa.schema(
                [
                    ("code_type", pa.string()),
                    ("code", pa.string()),
                    ("extra_with_null", pa.int64()),
                    ("extra_without_null", pa.int64()),
                ]
            ),
        )
        stage_started = time.perf_counter()
        connection.register("_ff_cells", table)
        connection.register("_ff_natural", natural_table)
        connection.register("_ff_communes", commune_table)
        connection.register("_ff_cell_communes", cell_communes_table)
        connection.register("_ff_extra_codes", extra_codes_table)
        try:
            temporary = output_path.with_suffix(".tmp.parquet")
            natural_temporary = natural_output_path.with_suffix(".tmp.parquet")
            commune_temporary = commune_output_path.with_suffix(".tmp.parquet")
            cell_communes_temporary = cell_communes_output_path.with_suffix(
                ".tmp.parquet"
            )
            extra_codes_temporary = extra_codes_output_path.with_suffix(
                ".tmp.parquet"
            )
            write_parquet(
                connection,
                "SELECT * FROM _ff_cells",
                temporary,
            )
            write_parquet(connection, "SELECT * FROM _ff_natural", natural_temporary)
            write_parquet(
                connection,
                "SELECT * FROM _ff_communes",
                commune_temporary,
            )
            write_parquet(
                connection, "SELECT * FROM _ff_cell_communes",
                cell_communes_temporary,
            )
            write_parquet(
                connection,
                "SELECT * FROM _ff_extra_codes",
                extra_codes_temporary,
            )
            replace_with_retry(temporary, output_path)
            replace_with_retry(natural_temporary, natural_output_path)
            replace_with_retry(commune_temporary, commune_output_path)
            replace_with_retry(
                cell_communes_temporary, cell_communes_output_path
            )
            replace_with_retry(extra_codes_temporary, extra_codes_output_path)
        finally:
            connection.unregister("_ff_cells")
            connection.unregister("_ff_natural")
            connection.unregister("_ff_communes")
            connection.unregister("_ff_cell_communes")
            connection.unregister("_ff_extra_codes")

        LOGGER.info("FF output writing: %.2f seconds",
                    time.perf_counter() - stage_started)
        metadata_path.with_suffix(".tmp.json").write_text(
            json.dumps(
                {
                    "signature": signature,
                    "diagnostics": diagnostics,
                    "department_diagnostics": department_diagnostics_all,
                    "second_home_source": config.vintages[vintage].second_home_source,
                    "grid_year": grid_year,
                    "departments": resolved_departments,
                    "cog": cog,
                    "commune_row_count": commune_table.num_rows,
                    "cell_communes_row_count": cell_communes_table.num_rows,
                    "requested_departments": requested_departments,
                    "pilot_signature": pilot_signature,
                    "output_counts": {
                        "row_count": table.num_rows,
                        "commune_row_count": commune_table.num_rows,
                        "cell_communes_row_count": cell_communes_table.num_rows,
                        "extra_codes_row_count": extra_codes_table.num_rows,
                    },
                },
                indent=2,
                sort_keys=True,
            ),
            encoding="utf-8",
        )
        replace_with_retry(metadata_path.with_suffix(".tmp.json"), metadata_path)
        return {
            "output": str(output_path),
            "natural_output": str(natural_output_path),
            "communes_output": str(commune_output_path),
            "cell_communes_output": str(cell_communes_output_path),
            "extra_codes_output": str(extra_codes_output_path),
            "cached": False,
            "signature": signature,
            "departments": resolved_departments,
            "cog": cog,
            "row_count": table.num_rows,
            "commune_row_count": commune_table.num_rows,
            "cell_communes_row_count": cell_communes_table.num_rows,
            "extra_codes_row_count": extra_codes_table.num_rows,
            "diagnostics": diagnostics,
        }
    finally:
        connection.close()
        spill.cleanup()


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point for building one FF vintage."""
    arguments = list(argv) if argv is not None else sys.argv[1:]
    if arguments and arguments[0] == "report":
        from landgrid.origins.report import main as report_main

        return report_main(arguments[1:])

    parser = argparse.ArgumentParser(
        description=(
            "Build step-3 dwelling cells; use the report command for "
            "commune validation"
        )
    )
    parser.add_argument("--vintage", type=int, required=True)
    parser.add_argument("--year", type=int)
    parser.add_argument("--department", action="append")
    parser.add_argument(
        "--filosofi-200m",
        type=Path,
    )
    parser.add_argument("--filosofi-natural", type=Path)
    parser.add_argument("--config", type=Path, default=Path("config/origins.yaml"))
    parser.add_argument(
        "--output",
        type=Path,
    )
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--second-home-source", choices=("own", "hybrid_2024"))
    args = parser.parse_args(arguments)
    logging.basicConfig(level=logging.INFO)
    from landgrid.origins.job import logged_job

    config = load_origins_config(args.config)
    cells_source, natural_source = config.filosofi_sources(
        args.year if args.year is not None else config.downscale.output_year
    )
    threshold = config.report.count_suppression_threshold
    with logged_job(
        Path(config.jobs.log_directory),
        config.jobs.ff_task_pattern.format(vintage=args.vintage),
        [
            str(args.filosofi_200m or cells_source),
            str(args.filosofi_natural or natural_source),
            config.vintages[args.vintage].parquet_pattern,
            config.cog_passage_path,
        ],
        threshold,
    ) as job:
        result = build_ff_cells(
            args.vintage,
            args.department,
            filosofi_200m_archive=args.filosofi_200m,
            filosofi_natural_archive=args.filosofi_natural,
            config_path=args.config,
            output=args.output,
            force=args.force,
            second_home_source=args.second_home_source,
            year=args.year,
        )
        job.outputs.extend(
            str(result[name]) for name in (
                "output", "natural_output", "communes_output", "cell_communes_output",
                "extra_codes_output",
            )
        )
        LOGGER.info("COG coverage: %s", result["cog"])
        for key in (
            "row_count", "commune_row_count", "cell_communes_row_count",
            "extra_codes_row_count",
        ):
            job.counts[key] = int(result[key])
    displayed = dict(result)
    for key in (
        "row_count", "commune_row_count", "cell_communes_row_count",
        "extra_codes_row_count",
    ):
        value = displayed.get(key)
        if isinstance(value, int) and value < threshold:
            displayed[key] = f"<{threshold}"
    diagnostics = displayed.get("diagnostics")
    if isinstance(diagnostics, dict):
        displayed["diagnostics"] = {
            key: f"<{threshold}" if value < threshold else value
            for key, value in diagnostics.items()
        }
    print(json.dumps(displayed, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
