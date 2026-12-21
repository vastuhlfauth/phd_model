"""Workplace employment controls in jobs, implementing section 7.2."""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import math
import os
import shutil
import tempfile
import time
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import duckdb
import pyarrow as pa
import yaml
from acquire.manifest import SourceFile, load_manifest
from common.config import load_pilot_config
from common.duckdb_io import open_connection
from common.fileio import replace_with_retry
from pydantic import BaseModel, ConfigDict, Field, model_validator

from landgrid.origins.job import logged_job, open_restricted_connection

logger = logging.getLogger(__name__)


class SizeClass(BaseModel):
    """Half-open commune size interval, in jobs."""

    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1)
    min: float = Field(ge=0)
    max: float | None = Field(default=None, gt=0)


class CensusConfig(BaseModel):
    """Configured census files and CSV archive members."""

    model_config = ConfigDict(extra="forbid")
    na38_source: str
    na5_source: str
    format: Literal["csv", "parquet"]
    na38_member: str | None = None
    na5_member: str | None = None
    encoding: str | None = None

    @model_validator(mode="after")
    def validate_csv(self) -> CensusConfig:
        if self.format == "csv" and not all(
            (
                self.na38_member,
                self.na5_member,
                self.encoding,
            )
        ):
            raise ValueError("CSV census requires members and encoding")
        return self


class GeographyConfig(BaseModel):
    """COG sources and machine-header ranges for section 7.2."""

    model_config = ConfigDict(extra="forbid")
    epci_source: str
    passage_source: str
    target_year: int
    passage_range: str
    epci_range: str


@dataclass(frozen=True)
class ControlGeography:
    """Census controls mapped to distinct commune units and their COG members."""

    source_to_control: dict[str, str]
    member_to_control: dict[str, str]
    control_epcis: dict[str, str]
    rules: tuple[dict[str, Any], ...]


def _resolve_control_geography(
    passage_rows: list[tuple[Any, Any]],
    epci_by_commune: dict[str, str],
    selected_epcis: set[str],
    historical_rows: list[tuple[Any, Any]] | None = None,
) -> ControlGeography:
    """Resolve COG successor events without splitting same-EPCI control units."""
    targets_by_source: dict[str, set[str]] = {}
    for source, target in passage_rows:
        if source and target:
            targets_by_source.setdefault(str(source).strip(), set()).add(
                str(target).strip()
            )

    source_to_control: dict[str, str] = {}
    member_to_control: dict[str, str] = {}
    control_epcis: dict[str, str] = {}
    rules: list[dict[str, Any]] = []
    cross_epci: list[dict[str, Any]] = []
    historical_targets: dict[str, set[str]] = {}
    for source, target in historical_rows or []:
        if source and target:
            historical_targets.setdefault(str(source).strip(), set()).add(
                str(target).strip()
            )
    split_control_by_successor: dict[str, str] = {}
    split_rules: dict[str, dict[str, Any]] = {}
    for source, targets in sorted(historical_targets.items()):
        successors = sorted(targets)
        epcis = {
            epci_by_commune[code]
            for code in successors
            if code in epci_by_commune
        }
        if (
            len(successors) > 1
            and len(epcis) == 1
            and epcis & selected_epcis
        ):
            for successor in successors:
                split_control_by_successor[successor] = source
            split_rules[source] = {
                "source": source,
                "successors": successors,
                "epcis": sorted(epcis),
                "rule": "pre_split_union",
            }
    for source, targets in sorted(targets_by_source.items()):
        successors = sorted(targets)
        epcis = {
            epci_by_commune[code]
            for code in successors
            if code in epci_by_commune
        }
        if (
            len(successors) > 1
            and len(epcis) == 1
            and epcis & selected_epcis
        ):
            for successor in successors:
                split_control_by_successor[successor] = source
            split_rules[source] = {
                "source": source,
                "successors": successors,
                "epcis": sorted(epcis),
                "rule": "pre_split_union",
            }
    rules.extend(split_rules.values())

    for source, targets in sorted(targets_by_source.items()):
        successors = sorted(targets)
        epcis = sorted({
            epci_by_commune[code]
            for code in successors
            if code in epci_by_commune
        })
        if not set(epcis) & selected_epcis:
            continue
        missing_epcis = set(successors) - epci_by_commune.keys()
        if missing_epcis:
            raise ValueError(
                f"COG successors lack 2026 EPCI membership for {source}: "
                f"{sorted(missing_epcis)}"
            )
        if len(successors) == 1:
            control = split_control_by_successor.get(
                successors[0], successors[0]
            )
            source_to_control[source] = control
            member_to_control[successors[0]] = control
            control_epcis[control] = epcis[0]
            continue
        if len(epcis) == 1:
            source_to_control[source] = source
            for successor in successors:
                member_to_control[successor] = source
            control_epcis[source] = epcis[0]
            continue

        source_to_control[source] = source
        for successor in successors:
            member_to_control[successor] = successor
            control_epcis[successor] = epci_by_commune[successor]
        cross_epci.append({
            "source": source,
            "successors": successors,
            "epcis": epcis,
            "rule": "key_weighted_epci_split",
        })

    for commune, epci in epci_by_commune.items():
        if epci not in selected_epcis:
            continue
        control = member_to_control.get(commune)
        if control is None:
            control = commune
            member_to_control[commune] = control
            control_epcis[control] = epci
        if commune not in targets_by_source:
            source_to_control[commune] = control
            rules.append({
                "source": commune,
                "successors": [commune],
                "control_commune": control,
                "epcis": [epci],
                "rule": "current_cog_2026_identity",
            })
    if cross_epci:
        rules.extend(cross_epci)
    return ControlGeography(
        source_to_control=source_to_control,
        member_to_control=member_to_control,
        control_epcis=control_epcis,
        rules=tuple(rules),
    )


class ReportConfig(BaseModel):
    """Configured interim products and numerical/reporting thresholds."""

    model_config = ConfigDict(extra="forbid")
    national_inputs_pattern: str
    national_candidates_pattern: str
    output_directory: str
    national_directory: str
    national_choice_report: str
    logs_directory: str
    commune_pattern: str
    commune_members_pattern: str
    epci_pattern: str
    allocation_targets_pattern: str
    summary_pattern: str
    small_count_threshold: int = Field(gt=0)
    noise_threshold: float = Field(gt=0)
    conservation_relative_tolerance: float = Field(gt=0)
    source_rounding_absolute_tolerance: float = Field(ge=0)
    department_reference_absolute_tolerance: float = Field(ge=0)

    @model_validator(mode="after")
    def validate_output_directory(self) -> ReportConfig:
        parts = Path(self.output_directory).parts
        if parts[:2] != ("data", "interim") or ".." in parts:
            raise ValueError("jobs controls must be written under data/interim")
        national_parts = Path(self.national_directory).parts
        if national_parts[:2] != ("data", "interim") or ".." in national_parts:
            raise ValueError("national jobs controls must be under data/interim")
        report_path = Path(self.national_choice_report)
        if report_path.is_absolute() or ".." in report_path.parts:
            raise ValueError("national jobs choice report must stay within the project")
        if (
            Path(self.allocation_targets_pattern).name
            != self.allocation_targets_pattern
            or "{year}" not in self.allocation_targets_pattern
        ):
            raise ValueError("national allocation target pattern must be year-specific")
        return self


class JobsOutputsConfig(BaseModel):
    """Section 7.6 products and validation outputs."""

    model_config = ConfigDict(extra="forbid")
    output_200m_pattern: str
    output_1km_pattern: str
    validation_pattern: str
    checkpoint_pattern: str

    @model_validator(mode="after")
    def validate_patterns(self) -> JobsOutputsConfig:
        for pattern in (
            self.output_200m_pattern,
            self.output_1km_pattern,
            self.validation_pattern,
            self.checkpoint_pattern,
        ):
            if Path(pattern).name != pattern or "{year}" not in pattern:
                raise ValueError("jobs output patterns must be local and year-specific")
        return self


class PremisesConfig(BaseModel):
    """Division keys and output names for FF premises."""

    model_config = ConfigDict(extra="forbid")
    division_ranges: dict[str, tuple[int, int]]
    public_owners: list[str]
    vintages: dict[int, int]
    output_pattern: str
    all_output_pattern: str
    typeact_output_pattern: str
    typeact_samples_pattern: str
    summary_pattern: str
    report_pattern: str
    osm_pattern: str
    footprint_max_distance_m: float = Field(gt=0)

    @model_validator(mode="after")
    def validate_divisions(self) -> PremisesConfig:
        divisions: list[int] = []
        for start, end in self.division_ranges.values():
            if not 1 <= start <= end <= 99:
                raise ValueError("invalid premises division range")
            divisions.extend(range(start, end + 1))
        if len(divisions) != len(set(divisions)):
            raise ValueError("overlapping premises divisions")
        if not self.public_owners or len(self.public_owners) != len(
            set(self.public_owners)
        ):
            raise ValueError("public owner codes must be nonempty and unique")
        for pattern in (
            self.output_pattern,
            self.all_output_pattern,
            self.typeact_output_pattern,
            self.typeact_samples_pattern,
            self.summary_pattern,
            self.report_pattern,
        ):
            if Path(pattern).name != pattern or "{year}" not in pattern:
                raise ValueError(
                    "premises output patterns must be local and year-specific"
                )
        if (
            Path(self.osm_pattern).name != self.osm_pattern
            or "{vintage}" not in self.osm_pattern
        ):
            raise ValueError("OSM pattern must be local and vintage-specific")
        return self


class KindergartenConfig(BaseModel):
    """Distinguish preschool education from social-work childcare."""

    model_config = ConfigDict(extra="forbid")
    amenity_value: str
    tag: str
    value: str
    matching_group: str
    other_group: str


class MilitarySite(BaseModel):
    """Known omitted military establishment and its 2026 commune."""

    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1)
    commune: str = Field(min_length=1)


class PublicSiteLocationConfig(BaseModel):
    """Public-site commune fallback distances in metres and maximum drop share."""

    model_config = ConfigDict(extra="forbid")
    max_distance_m: float = Field(gt=0, allow_inf_nan=False)
    max_dropped_fraction: float = Field(ge=0, le=1, allow_inf_nan=False)


class PublicSitesConfig(BaseModel):
    """OSM use and building tags classified by establishment activity."""

    model_config = ConfigDict(extra="forbid")
    output_pattern: str
    report_pattern: str
    checkpoint_pattern: str
    ff_checkpoint_pattern: str
    ff_checkpoint_meta_pattern: str
    levels_min: float = Field(gt=0, allow_inf_nan=False)
    levels_max: float = Field(gt=0, allow_inf_nan=False)
    location: PublicSiteLocationConfig
    military_sites: list[MilitarySite]
    amenity: dict[str, list[str]]
    office: dict[str, list[str]]
    building: dict[str, list[str]]
    kindergarten: KindergartenConfig
    excluded_amenities: list[str]

    @model_validator(mode="after")
    def validate_tags(self) -> PublicSitesConfig:
        if self.levels_max < self.levels_min:
            raise ValueError("maximum public building levels must not be below minimum")
        for pattern in (
            self.output_pattern, self.report_pattern, self.checkpoint_pattern,
            self.ff_checkpoint_pattern, self.ff_checkpoint_meta_pattern,
        ):
            if Path(pattern).name != pattern or "{year}" not in pattern:
                raise ValueError("public site outputs must be local and year-specific")
        for mapping in (self.amenity, self.office, self.building):
            values = [value for entries in mapping.values() for value in entries]
            if (
                not values
                or len(values) != len(set(values))
                or any(not value for value in values)
            ):
                raise ValueError("public site tag values must be nonempty and unique")
        if any(
            self.kindergarten.amenity_value in values
            for values in self.amenity.values()
        ):
            raise ValueError("kindergarten amenities use the conditional mapping")
        amenities = {value for values in self.amenity.values() for value in values}
        if amenities.intersection(self.excluded_amenities):
            raise ValueError("excluded amenities cannot be public activity tags")
        return self


class FarmTag(BaseModel):
    """OSM agricultural land tag and its overlap precedence."""

    model_config = ConfigDict(extra="forbid")
    tag_key: Literal["landuse", "building"]
    tag_value: str = Field(min_length=1)
    kind: str = Field(min_length=1)
    priority: int = Field(ge=1)


class AgricultureConfig(BaseModel):
    """Configured land, farmyard and farm-building output for section 7.2."""

    model_config = ConfigDict(extra="forbid")
    land_tags: list[FarmTag]
    farmyard_tag: str = Field(min_length=1)
    farm_building_values: list[str]
    output_pattern: str
    report_pattern: str
    checkpoint_pattern: str

    @model_validator(mode="after")
    def validate_agriculture(self) -> AgricultureConfig:
        priorities_expected = {
            "horticulture": 1,
            "orchard": 2,
            "vineyard": 3,
            "farmland": 4,
            "meadow": 5,
        }
        pairs = [(tag.tag_key, tag.tag_value) for tag in self.land_tags]
        priorities: dict[str, int] = {}
        for tag in self.land_tags:
            if tag.kind in priorities and priorities[tag.kind] != tag.priority:
                raise ValueError("agricultural types must have one priority")
            priorities[tag.kind] = tag.priority
        if (
            priorities != priorities_expected
            or len(pairs) != len(set(pairs))
            or len(priorities) != len(set(priorities.values()))
        ):
            raise ValueError(
                "agricultural land tags must use the configured type order"
            )
        if not self.farm_building_values or len(self.farm_building_values) != len(
            set(self.farm_building_values)
        ):
            raise ValueError("farm building tags must be nonempty and unique")
        for pattern in (
            self.output_pattern, self.report_pattern, self.checkpoint_pattern,
        ):
            if Path(pattern).name != pattern or "{year}" not in pattern:
                raise ValueError("agriculture outputs must be local and year-specific")
        return self


class ConstructionTag(BaseModel):
    """OSM polygon tag used as a temporary FZ construction site."""

    model_config = ConfigDict(extra="forbid")
    tag_key: Literal["building", "landuse"]
    tag_value: str = Field(min_length=1)


class ConstructionConfig(BaseModel):
    """Construction comparison settings for section 7.2."""

    model_config = ConfigDict(extra="forbid")
    population_threshold: float = Field(ge=0, allow_inf_nan=False)
    site_tags: list[ConstructionTag]
    minimum_class_communes: int = Field(ge=1)

    @model_validator(mode="after")
    def validate_site_tags(self) -> ConstructionConfig:
        pairs = [(tag.tag_key, tag.tag_value) for tag in self.site_tags]
        if not pairs or len(pairs) != len(set(pairs)):
            raise ValueError("construction site tags must be nonempty and unique")
        return self


class MarketConfig(BaseModel):
    """Market allocation inputs and interim outputs."""

    model_config = ConfigDict(extra="forbid")
    groups: list[str]
    contours_source: str
    output_pattern: str
    validation_pattern: str
    checkpoint_pattern: str
    scores_pattern: str
    choice_file: str
    typeact_min_premises: int = Field(ge=1)

    @model_validator(mode="after")
    def validate_settings(self) -> MarketConfig:
        if not self.groups or len(self.groups) != len(set(self.groups)):
            raise ValueError("market groups must be nonempty and unique")
        for pattern in (
            self.output_pattern,
            self.validation_pattern,
            self.checkpoint_pattern,
            self.scores_pattern,
        ):
            if Path(pattern).name != pattern or "{year}" not in pattern:
                raise ValueError(
                    "market output patterns must be local and year-specific"
                )
        if Path(self.choice_file).is_absolute() or ".." in Path(self.choice_file).parts:
            raise ValueError("market choice file must be within the interim directory")
        return self


class JobsConfig(BaseModel):
    """Jobs classifications and input/output settings for section 7.2."""

    model_config = ConfigDict(extra="forbid")
    job_groups: dict[str, list[str]]
    premises: PremisesConfig
    public_sites: PublicSitesConfig
    agriculture: AgricultureConfig
    construction: ConstructionConfig
    market: MarketConfig
    na5: dict[str, list[str]]
    reference_na5_department_totals: dict[int, float]
    noise_size_classes_jobs: list[SizeClass]
    census: dict[int, CensusConfig]
    geography: GeographyConfig
    report: ReportConfig
    outputs: JobsOutputsConfig

    @model_validator(mode="after")
    def validate_partitions(self) -> JobsConfig:
        codes = [code for members in self.job_groups.values() for code in members]
        if len(codes) != len(set(codes)):
            raise ValueError("each NA38 code must occur in exactly one job group")
        if set(self.premises.division_ranges) != set(self.job_groups):
            raise ValueError("premises divisions must cover all job groups")
        if not set(self.market.groups) <= set(self.job_groups):
            raise ValueError("market groups must be configured job groups")
        public_groups = {
            group
            for mapping in (
                self.public_sites.amenity,
                self.public_sites.office,
                self.public_sites.building,
            )
            for group in mapping
        } | {
            self.public_sites.kindergarten.matching_group,
            self.public_sites.kindergarten.other_group,
        }
        if not public_groups <= set(self.job_groups):
            raise ValueError("public site groups must be configured job groups")
        groups = [group for members in self.na5.values() for group in members]
        if len(groups) != len(set(groups)) or set(groups) != set(self.job_groups):
            raise ValueError("NA5 must partition the configured job groups")
        classes = self.noise_size_classes_jobs
        if not classes or classes[0].min != 0 or classes[-1].max is not None:
            raise ValueError("size classes must cover all nonnegative job totals")
        for index, size_class in enumerate(classes):
            if size_class.max is not None and size_class.max <= size_class.min:
                raise ValueError("size class upper bound must exceed its lower bound")
            if index and classes[index - 1].max != size_class.min:
                raise ValueError("size classes must be contiguous and non-overlapping")
        return self


def load_jobs_config(path: str | Path = "config/jobs.yaml") -> JobsConfig:
    """Load section 7.2 settings; thresholds and paths are in YAML."""
    with Path(path).open(encoding="utf-8") as stream:
        return JobsConfig.model_validate(yaml.safe_load(stream))


JobsStage = Literal[
    "premises", "market", "public_sites", "public", "farm_land", "agriculture"
]


def _jobs_config_signature(config: JobsConfig, stage: JobsStage) -> str:
    """Hash only jobs settings consumed by the requested stage."""
    report_fields = {"output_directory", "logs_directory", "small_count_threshold"}
    if stage == "premises":
        payload = {
            "premises": config.premises.model_dump(mode="json"),
            "geography": config.geography.model_dump(mode="json"),
            "contours_source": config.market.contours_source,
            "footprint_border_distance_m": config.public_sites.location.max_distance_m,
            "report": config.report.model_dump(mode="json", include=report_fields),
        }
    elif stage == "market":
        report_fields |= {
            "commune_pattern", "epci_pattern", "conservation_relative_tolerance",
        }
        payload = {
            "premises": config.premises.model_dump(
                mode="json",
                include={
                    "vintages", "output_pattern", "all_output_pattern",
                    "typeact_output_pattern", "typeact_samples_pattern",
                    "summary_pattern",
                },
            ),
            "geography": config.geography.model_dump(
                mode="json", include={"passage_source", "passage_range", "target_year"}
            ),
            "report": config.report.model_dump(mode="json", include=report_fields),
            "market": config.market.model_dump(mode="json"),
            "na5": config.na5,
            "noise_size_classes_jobs": [
                item.model_dump(mode="json") for item in config.noise_size_classes_jobs
            ],
        }
    elif stage in ("public_sites", "farm_land"):
        public = stage == "public_sites"
        payload = {
            "premises": (
                config.premises.model_dump(mode="json") if public
                else config.premises.model_dump(
                    mode="json", include={"vintages", "osm_pattern"}
                )
            ),
            "geography": (
                config.geography.model_dump(mode="json") if public
                else config.geography.model_dump(
                    mode="json", include={"epci_source", "epci_range", "target_year"}
                )
            ),
            stage: (
                config.public_sites.model_dump(mode="json") if public
                else config.agriculture.model_dump(mode="json")
            ),
            "contours_source": config.market.contours_source,
            "report": config.report.model_dump(mode="json", include=report_fields),
        }
    elif stage in ("public", "agriculture"):
        report_fields |= {
            "commune_pattern", "epci_pattern", "conservation_relative_tolerance",
        }
        payload = {
            "premises": config.premises.model_dump(
                mode="json", include={
                    "vintages", "output_pattern", "all_output_pattern",
                    "summary_pattern",
                },
            ),
            "geography": config.geography.model_dump(
                mode="json", include={"passage_source", "passage_range", "target_year"}
            ),
            "source_products": (
                config.public_sites.model_dump(
                    mode="json", include={"output_pattern", "checkpoint_pattern"}
                ) if stage == "public" else config.agriculture.model_dump(
                    mode="json", include={"output_pattern", "checkpoint_pattern"}
                )
            ),
            "contours_source": config.market.contours_source,
            "choice_file": config.market.choice_file,
            "report": config.report.model_dump(mode="json", include=report_fields),
            "noise_size_classes_jobs": [
                item.model_dump(mode="json") for item in config.noise_size_classes_jobs
            ],
        }
        if stage == "public":
            payload["groups"] = config.na5["OQ"]
    else:
        raise ValueError(f"unsupported jobs stage {stage}")
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def _stage_config_signature(
    root: Path, config: JobsConfig, stage: JobsStage, year: int
) -> dict[str, Any]:
    """Snapshot only configuration values consumed by each jobs stage."""
    origin = yaml.safe_load((root / "config" / "origins.yaml").read_text(
        encoding="utf-8"
    ))
    sources = load_manifest(root / "config" / "sources.yaml")
    vintage = config.premises.vintages[year]
    origin_values: dict[str, Any] = {
        "cell_resolution_m": origin["downscale"]["cell_resolution_m"],
    }
    if stage in ("premises", "public_sites", "farm_land"):
        if stage != "farm_land":
            origin_values["parquet_pattern"] = origin["vintages"][vintage][
                "parquet_pattern"
            ]
        pilot = yaml.safe_load(
            (root / "config" / "pilot.yaml").read_text(encoding="utf-8")
        )
        origin_values["pilot_department"] = pilot["department"]
        municipal = origin.get("cog", {}).get("municipal_arrondissements", [])
        if any(str(item["first"]).startswith(pilot["department"])
               for item in municipal):
            origin_values["municipal_arrondissements"] = municipal
        if stage == "public_sites":
            origin_values["halo_km"] = pilot["halo_km"]
        source_ids = [config.geography.epci_source]
        if stage != "farm_land":
            source_ids.append(config.geography.passage_source)
        source_ids.append(config.market.contours_source)
    else:
        origin_values.update({
            "output_pattern": origin["downscale"]["output_pattern"],
            "output_directory": origin["report"]["output_directory"],
            "ff_cell_communes_pattern": origin["report"]["ff_cell_communes_pattern"],
            "metadata_pattern": origin["report"]["metadata_pattern"],
        })
        source_ids = [config.market.contours_source, config.geography.passage_source]
    result = {
        "jobs": _jobs_config_signature(config, stage),
        "origins": origin_values,
        "sources": {
            source: str(_source_path(sources, source)) for source in source_ids
        },
    }
    if stage in ("premises", "public_sites", "farm_land", "market"):
        result["polygon_collection_revision"] = 1
    if stage in ("public", "agriculture"):
        result["allocation"] = yaml.safe_load(
            (root / "config" / f"jobs_{stage}.yaml").read_text(encoding="utf-8")
        )
    return result


def map_commune_codes(
    codes: list[str] | set[str],
    passage: dict[str, str],
) -> dict[str, str]:
    """Map source communes to successors; reject missing passage codes."""
    missing = set(codes) - passage.keys()
    if missing:
        raise ValueError(f"communes absent from passage: {sorted(missing)}")
    return {code: passage[code] for code in codes}


def na38_to_group(code: str, mapping: dict[str, str]) -> str:
    """Map an NA38 industry code without discarding an unknown activity."""
    normalized = code.strip().upper()
    if normalized not in mapping:
        raise ValueError(f"unknown NA38 code: {normalized}")
    return mapping[normalized]


def aggregate_epci(
    connection: duckdb.DuckDBPyConnection,
    commune_table: str,
) -> list[tuple[str, float]]:
    """Sum commune job controls by EPCI (section 7.2)."""
    return connection.sql(
        f"SELECT epci, sum(jobs)::DOUBLE FROM {commune_table} "
        "GROUP BY epci ORDER BY epci"
    ).fetchall()


def _source_path(sources: list[SourceFile], source_id: str) -> Path:
    matches = [source for source in sources if source.id == source_id]
    if len(matches) != 1:
        raise ValueError(f"manifest must contain exactly one source {source_id}")
    return Path(matches[0].local_path)


def _extract_zip_member(path: Path, member: str, directory: Path) -> Path:
    with zipfile.ZipFile(path) as archive:
        matches = [name for name in archive.namelist() if name == member]
        if len(matches) != 1:
            raise ValueError(f"{path.name} must contain exactly one {member}")
        return Path(archive.extract(matches[0], directory))


def _read_workbook(
    path: Path,
    sheet: str,
    cell_range: str,
    query: str,
) -> list[tuple[Any, ...]]:
    with tempfile.TemporaryDirectory(prefix="jobs_cog_") as directory:
        with zipfile.ZipFile(path) as archive:
            members = [
                name for name in archive.namelist() if name.lower().endswith(".xlsx")
            ]
            if len(members) != 1:
                raise ValueError("COG archive must contain exactly one workbook")
            workbook = Path(archive.extract(members[0], directory))
        with open_connection() as connection:
            connection.execute("LOAD excel")
            relation = connection.sql(
                "SELECT * FROM read_xlsx(?, sheet=?, range=?, "
                "header=true, all_varchar=true)",
                params=[str(workbook), sheet, cell_range],
            )
            relation.create_view("cog_workbook")
            return connection.sql(query).fetchall()


def _read_passage(
    path: Path,
    year: int,
    settings: GeographyConfig | None = None,
    *,
    selected_communes: set[str] | None = None,
    epci_by_commune: dict[str, str] | None = None,
) -> dict[str, str]:
    """Map COM codes to 2026 using row-6 headers, without allocating splits."""
    settings = settings or load_jobs_config().geography
    rows = _read_workbook(
        path,
        "COM",
        settings.passage_range,
        f"SELECT CODGEO_{year}, CODGEO_{settings.target_year} "
        "FROM cog_workbook WHERE NIVGEO = 'COM'",
    )
    resolved: dict[str, str] = {}
    if epci_by_commune is not None:
        selected_epcis = {
            epci for commune, epci in epci_by_commune.items()
            if selected_communes is None or commune in selected_communes
        }
        geography = _resolve_control_geography(
            rows, epci_by_commune, selected_epcis
        )
        if any(item["rule"] == "key_weighted_epci_split"
               for item in geography.rules):
            raise ValueError("commune passage crosses EPCIs")
        resolved = geography.source_to_control
    targets: dict[str, set[str]] = {}
    for source, target in rows:
        if source and target:
            source, target = str(source).strip(), str(target).strip()
            targets.setdefault(source, set()).add(target)
    passage: dict[str, str] = {}
    for source, successors in targets.items():
        if len(successors) > 1:
            if source in resolved:
                passage[source] = resolved[source]
                continue
            if selected_communes is None or successors & selected_communes:
                raise ValueError(f"ambiguous commune passage for {source}")
            # Unrelated splits are outside the pilot; never pick one successor.
            continue
        passage[source] = next(iter(successors))
    if epci_by_commune is not None:
        for commune in epci_by_commune:
            passage.setdefault(commune, commune)
    passage.update(resolved)
    return passage


def _read_epci_members(
    path: Path,
    department: str | None,
    settings: GeographyConfig | None = None,
) -> dict[str, str]:
    """Select full 2026 EPCIs, including communes outside the pilot department."""
    settings = settings or load_jobs_config().geography
    rows = _read_workbook(
        path,
        "Composition_communale",
        settings.epci_range,
        "SELECT CODGEO, EPCI, DEP FROM cog_workbook",
    )
    selected = {
        epci for commune, epci, dep in rows
        if epci and (department is None or dep == department)
    }
    members: dict[str, str] = {}
    for commune, epci, _dep in rows:
        if commune and epci in selected:
            if commune in members and members[commune] != epci:
                raise ValueError(f"ambiguous EPCI membership for {commune}")
            members[str(commune)] = str(epci)
    if not members:
        raise ValueError("no EPCI members selected for the pilot department")
    return members


def _read_control_geography(
    path: Path,
    year: int,
    epci_by_commune: dict[str, str],
    selected_epcis: set[str],
    settings: GeographyConfig | None = None,
    historical_years: tuple[int, ...] = (),
) -> ControlGeography:
    """Read COG events and construct historical control-unit membership."""
    settings = settings or load_jobs_config().geography
    history_columns = [
        historical_year
        for historical_year in historical_years
        if historical_year != year and historical_year != settings.target_year
    ]
    columns = [f"CODGEO_{year}", f"CODGEO_{settings.target_year}"]
    columns.extend(f"CODGEO_{history_year}" for history_year in history_columns)
    rows = _read_workbook(
        path,
        "COM",
        settings.passage_range,
        f"SELECT {', '.join(columns)} FROM cog_workbook WHERE NIVGEO = 'COM'",
    )
    historical_rows = [
        (row[index], row[1])
        for row in rows
        for index in range(2, len(columns))
    ]
    return _resolve_control_geography(
        [row[:2] for row in rows],
        epci_by_commune,
        selected_epcis,
        historical_rows,
    )


def _load_census(
    connection: duckdb.DuckDBPyConnection,
    year: int,
    classification: Literal["na38", "na5"],
    root: Path,
    sources: list[SourceFile],
    settings: CensusConfig,
    directory: Path,
) -> str:
    """Create a lazy, selected workplace observation view; values are in jobs."""
    source_id = (
        settings.na38_source if classification == "na38" else settings.na5_source
    )
    path = root / _source_path(sources, source_id)
    source_name = f"source_{year}_{classification}"
    result_name = f"raw_{year}_{classification}"
    if settings.format == "csv":
        member = (
            settings.na38_member if classification == "na38" else settings.na5_member
        )
        if member is None or settings.encoding is None:
            raise ValueError("CSV census requires an archive member and encoding")
        path = _extract_zip_member(path, member, directory)
        utf8_path = path.with_suffix(".utf8.csv")
        with path.open(encoding=settings.encoding) as source:
            with utf8_path.open("w", encoding="utf-8", newline="") as destination:
                shutil.copyfileobj(source, destination)
        connection.read_csv(
            str(utf8_path),
            delimiter=";",
            header=True,
            all_varchar=True,
        ).create_view(source_name)
        query = (
            f"SELECT trim(CODGEO) AS commune, upper(trim({classification})) AS sector, "
            f"CAST(NB AS DOUBLE) AS jobs FROM {source_name} WHERE NIVGEO = 'COM'"
        )
    else:
        connection.read_parquet(str(path)).create_view(source_name)
        dimension = "EMPFORM" if classification == "na38" else "PCS"
        query = (
            "SELECT trim(GEO) AS commune, upper(trim(EMP_ACTIVITY)) AS sector, "
            f"OBS_VALUE::DOUBLE AS jobs FROM {source_name} "
            f"WHERE GEO_OBJECT = 'COM' AND SEX = '_T' AND {dimension} = '_T' "
            "AND EMPSTA_ENQ = '1' AND RP_MEASURE = 'NBEMP' "
            f"AND TIME_PERIOD = DATE '{year}-01-01' AND FREQ = 'A' "
            "AND EMP_ACTIVITY <> '_T'"
        )
    connection.sql(query).create_view(result_name)
    return result_name


def _insert_mapping_rows(
    connection: duckdb.DuckDBPyConnection,
    table: str,
    rows: list[tuple[Any, ...]],
) -> None:
    """Insert a small code mapping in one Arrow batch."""
    if not rows:
        raise ValueError(f"{table} mapping is empty")
    started = time.monotonic()
    columns = list(zip(*rows, strict=True))
    data = pa.table({
        f"column_{index}": pa.array(values) for index, values in enumerate(columns)
    })
    connection.register("_jobs_mapping_batch", data)
    try:
        connection.execute(f"INSERT INTO {table} SELECT * FROM _jobs_mapping_batch")
    finally:
        connection.unregister("_jobs_mapping_batch")
    logger.warning(
        "Loaded %s mapping in %.2f seconds", table, time.monotonic() - started
    )


def register_control_views(
    connection: duckdb.DuckDBPyConnection,
    commune_path: Path,
    epci_path: Path,
    *,
    national_commune_path: Path | None = None,
    national_epci_path: Path | None = None,
    national_targets_path: Path | None = None,
    core_department: str | None = None,
) -> None:
    """Register one area's controls, using deduplicated national controls if given."""
    if (national_commune_path is None) != (national_epci_path is None):
        raise ValueError("national commune and EPCI controls must be supplied together")
    if (national_targets_path is not None) != (core_department is not None):
        raise ValueError("national targets require a core department")
    if national_targets_path is not None and national_commune_path is None:
        raise ValueError("national allocation targets require national controls")
    connection.read_parquet(str(epci_path)).filter(
        "classification = 'group'"
    ).project("epci, sector, jobs").create_view("area_controls")
    if national_commune_path is None:
        connection.read_parquet(str(commune_path)).create_view("commune_controls")
        connection.execute("CREATE VIEW controls AS SELECT * FROM area_controls")
        return
    for path in (national_commune_path, national_epci_path):
        if not path.is_file():
            raise FileNotFoundError(f"national jobs controls are missing: {path}")
    connection.read_parquet(str(national_commune_path)).create_view(
        "national_commune_controls"
    )
    connection.read_parquet(str(national_epci_path)).filter(
        "classification = 'group'"
    ).project("epci, sector, jobs").create_view("national_epci_controls")
    connection.execute("""
        CREATE VIEW area_epci_scope AS SELECT DISTINCT epci FROM area_controls
    """)
    connection.execute("""
        CREATE VIEW controls AS
        SELECT c.* FROM national_epci_controls c
        SEMI JOIN area_epci_scope USING (epci)
    """)
    connection.execute("""
        CREATE VIEW area_national_commune_controls AS
        SELECT c.* FROM national_commune_controls c
        SEMI JOIN area_epci_scope USING (epci)
    """)
    if national_targets_path is not None:
        if not national_targets_path.is_file():
            raise FileNotFoundError(
                f"national jobs allocation targets are missing: "
                f"{national_targets_path}"
            )
        connection.read_parquet(str(national_targets_path)).create_view(
            "national_allocation_targets"
        )
        connection.execute("""
            CREATE TEMP TABLE local_target_communes AS
            SELECT DISTINCT commune FROM national_allocation_targets
            WHERE starts_with(commune, ?)
        """, [core_department])
        connection.execute("""
            CREATE VIEW local_allocation_targets AS
            SELECT t.* FROM national_allocation_targets t
            SEMI JOIN local_target_communes USING (commune)
        """)
        connection.execute("""
            CREATE VIEW commune_controls AS
            SELECT c.* FROM area_national_commune_controls c
            SEMI JOIN local_target_communes USING (commune)
        """)
    else:
        connection.execute("""
            CREATE VIEW commune_controls AS
            SELECT * FROM area_national_commune_controls
        """)


def national_allocation_targets_path(
    report: ReportConfig, root: Path, year: int
) -> Path:
    """Resolve the configured national commune-target Parquet for a vintage."""
    return (
        root / report.national_directory
        / report.allocation_targets_pattern.format(year=year)
    )


def _register_config(
    connection: duckdb.DuckDBPyConnection,
    config: JobsConfig,
    passage: dict[str, str],
    members: dict[str, str],
) -> None:
    """Materialize small code mappings; all national table operations stay in SQL."""
    tables = {
        "passage": ("native VARCHAR, commune VARCHAR", list(passage.items())),
        "members": ("commune VARCHAR, epci VARCHAR", list(members.items())),
        "groups": ("sector VARCHAR", [(group,) for group in config.job_groups]),
        "na38_groups": (
            "sector VARCHAR, job_group VARCHAR",
            [
                (code, group)
                for group, codes in config.job_groups.items()
                for code in codes
            ],
        ),
        "group_na5": (
            "job_group VARCHAR, sector VARCHAR",
            [
                (group, sector)
                for sector, groups in config.na5.items()
                for group in groups
            ],
        ),
        "na5_sectors": ("sector VARCHAR", [(sector,) for sector in config.na5]),
    }
    for name, (columns, rows) in tables.items():
        connection.execute(f"CREATE TEMP TABLE {name} ({columns})")
        _insert_mapping_rows(connection, name, rows)


def _all_null_identity_communes(
    connection: duckdb.DuckDBPyConnection,
    raw: str,
    identity_codes: set[str],
) -> set[str]:
    """Find selected split successors represented only by all-null placeholders."""
    if not identity_codes:
        return set()
    connection.execute(
        "CREATE OR REPLACE TEMP TABLE _identity_codes(commune VARCHAR)"
    )
    connection.executemany(
        "INSERT INTO _identity_codes VALUES (?)",
        [(code,) for code in sorted(identity_codes)],
    )
    return {
        row[0]
        for row in connection.sql(
            f"""
            SELECT r.commune FROM {raw} r
            JOIN _identity_codes i USING (commune)
            GROUP BY r.commune
            HAVING count(*) = count(*) FILTER (WHERE r.jobs IS NULL)
            """
        ).fetchall()
    }


def _scope_observations(
    connection: duckdb.DuckDBPyConnection,
    raw: str,
    name: str,
    empty_identity_communes: set[str] | None = None,
) -> None:
    empty_identity_communes = empty_identity_communes or set()
    connection.execute(
        "CREATE OR REPLACE TEMP TABLE _empty_identity_communes(commune VARCHAR)"
    )
    if empty_identity_communes:
        connection.executemany(
            "INSERT INTO _empty_identity_communes VALUES (?)",
            [(code,) for code in sorted(empty_identity_communes)],
        )
    connection.execute(
        f"CREATE TEMP TABLE {name} AS "
        f"SELECT p.commune, m.epci, r.sector, r.jobs FROM {raw} r "
        "JOIN passage p ON r.commune = p.native "
        "JOIN members m ON p.commune = m.commune "
        "ANTI JOIN _empty_identity_communes e ON r.commune = e.commune"
    )
    invalid = connection.sql(
        f"SELECT count(*) FROM {name} "
        "WHERE jobs IS NULL OR NOT isfinite(jobs) OR jobs < 0"
    ).fetchone()[0]
    if invalid:
        raise ValueError(f"{name}: missing or invalid pilot employment observations")
    missing = [
        row[0]
        for row in connection.sql(
            f"SELECT m.commune FROM members m ANTI JOIN {name} s USING (commune) "
            "ORDER BY m.commune"
        ).fetchall()
    ]
    if missing:
        raise ValueError(
            f"{name}: census missing selected EPCI member communes: {missing}"
        )


def _complete_controls(connection: duckdb.DuckDBPyConnection) -> None:
    """Sum merges before completing observed communes' absent sectors with zero."""
    connection.execute("""
        CREATE TEMP TABLE commune_groups AS
        WITH totals AS (
            SELECT s.commune, s.epci, g.job_group AS sector, sum(s.jobs) AS jobs
            FROM scoped_na38 s JOIN na38_groups g USING (sector)
            GROUP BY s.commune, s.epci, g.job_group
        )
        SELECT m.commune, m.epci, g.sector, coalesce(t.jobs, 0)::DOUBLE AS jobs
        FROM members m CROSS JOIN groups g
        LEFT JOIN totals t USING (commune, epci, sector)
    """)
    connection.execute("""
        CREATE TEMP TABLE commune_na5 AS
        WITH totals AS (
            SELECT commune, epci, sector, sum(jobs) AS jobs
            FROM scoped_na5 GROUP BY commune, epci, sector
        )
        SELECT m.commune, m.epci, n.sector, coalesce(t.jobs, 0)::DOUBLE AS jobs
        FROM members m CROSS JOIN na5_sectors n
        LEFT JOIN totals t USING (commune, epci, sector)
    """)
    for classification in ("groups", "na5"):
        connection.execute(
            f"CREATE TEMP TABLE epci_{classification} AS "
            f"SELECT epci, sector, sum(jobs)::DOUBLE AS jobs "
            f"FROM commune_{classification} GROUP BY epci, sector"
        )


def _total(connection: duckdb.DuckDBPyConnection, relation: str) -> float:
    return float(connection.sql(f"SELECT sum(jobs) FROM {relation}").fetchone()[0])


def _na5_validation(
    connection: duckdb.DuckDBPyConnection,
    level: Literal["commune", "epci"],
    absolute_tolerance: float,
) -> dict[str, float | int]:
    """Compare derived and independent NA5 controls at the same geographic level."""
    row = connection.execute(
        f"""
        WITH derived AS (
            SELECT c.{level}, n.sector, sum(c.jobs) AS jobs
            FROM {level}_groups c
            JOIN group_na5 n ON c.sector = n.job_group
            GROUP BY c.{level}, n.sector
        )
        SELECT max(abs(d.jobs - r.jobs)),
               count(*) FILTER (WHERE abs(d.jobs - r.jobs) > ?)
        FROM derived d JOIN {level}_na5 r USING ({level}, sector)
        """,
        [absolute_tolerance],
    ).fetchone()
    return {"max_absolute_error_jobs": float(row[0]), "cells_outside_tolerance": row[1]}


def _noise(
    connection: duckdb.DuckDBPyConnection,
    config: JobsConfig,
) -> dict[str, dict[str, int | float | None]]:
    """Include every configured group and zero in the below-threshold share."""
    result = {}
    for size_class in config.noise_size_classes_jobs:
        row = connection.execute(
            """
            WITH totals AS (
                SELECT commune, sum(jobs) AS total FROM commune_groups GROUP BY commune
            )
            SELECT count(DISTINCT c.commune),
                   avg(CAST(c.jobs = 0 AS INTEGER)),
                   avg(CAST(c.jobs < ? AS INTEGER))
            FROM commune_groups c JOIN totals t USING (commune)
            WHERE t.total >= ? AND (? IS NULL OR t.total < ?)
            """,
            [
                config.report.noise_threshold,
                size_class.min,
                size_class.max,
                size_class.max,
            ],
        ).fetchone()
        result[size_class.name] = {
            "commune_count": row[0],
            "zero_share": row[1],
            "below_5_share": row[2],
        }
    return result


def _write_controls(
    connection: duckdb.DuckDBPyConnection,
    level: Literal["commune", "epci"],
    destination: Path,
) -> None:
    key = "commune, epci" if level == "commune" else "epci"
    temporary = destination.with_suffix(".tmp.parquet")
    try:
        connection.sql(
            f"SELECT {key}, 'group' AS classification, sector, jobs "
            f"FROM {level}_groups UNION ALL "
            f"SELECT {key}, 'NA5' AS classification, 'NA5:' || sector AS sector, jobs "
            f"FROM {level}_na5 ORDER BY ALL"
        ).write_parquet(str(temporary))
        replace_with_retry(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)


def _write_control_members(
    geography: ControlGeography, destination: Path
) -> None:
    """Write current COG communes to their unsplit control units."""
    table = pa.Table.from_pylist([
        {
            "commune": commune,
            "control_commune": control,
            "epci": geography.control_epcis[control],
        }
        for commune, control in sorted(geography.member_to_control.items())
    ])
    temporary = destination.with_suffix(".tmp.parquet")
    try:
        import pyarrow.parquet as pq

        pq.write_table(table, temporary, compression="zstd")
        replace_with_retry(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)


def _file_signatures(paths: list[Path], root: Path) -> dict[str, list[int]]:
    return {
        os.path.relpath(path, root): [path.stat().st_size, path.stat().st_mtime_ns]
        for path in paths
        if path.is_file()
    }


def _data_outputs_match(
    saved: object, outputs: list[Path], report: Path, root: Path
) -> bool:
    """Validate data output signatures while accepting legacy report signatures."""
    if not isinstance(saved, dict) or not all(path.is_file() for path in outputs):
        return False
    report_name = str(report.relative_to(root))
    data_signatures = {
        name: value for name, value in saved.items() if name != report_name
    }
    return data_signatures == _file_signatures(outputs, root)


def _compare_codes(
    connection: duckdb.DuckDBPyConnection,
    year: int,
    raw: str,
    root: Path,
    directory: Path,
    sources: list[SourceFile],
    config: JobsConfig,
    warnings: list[str],
) -> dict[str, Any]:
    """Compare observed NA38 and derived group codes in the two census sources."""
    codes_by_year = {}
    configured_codes = {
        code for values in config.job_groups.values() for code in values
    }
    for census_year, census in config.census.items():
        if not (root / _source_path(sources, census.na38_source)).is_file():
            warnings.append(f"NA38 code comparison unavailable for {census_year}")
            continue
        relation = (
            raw
            if census_year == year
            else _load_census(
                connection,
                census_year,
                "na38",
                root,
                sources,
                census,
                directory,
            )
        )
        codes = [
            row[0]
            for row in connection.sql(
                f"SELECT DISTINCT sector FROM {relation} ORDER BY sector"
            ).fetchall()
        ]
        unknown = set(codes) - configured_codes
        if unknown:
            raise ValueError(f"unknown NA38 codes in {census_year}: {sorted(unknown)}")
        codes_by_year[census_year] = codes
    group_codes = {
        census_year: sorted(
            {
                group
                for group, codes in config.job_groups.items()
                if any(code in observed for code in codes)
            }
        )
        for census_year, observed in codes_by_year.items()
    }
    available = len(codes_by_year) == len(config.census)
    return {
        "available": available,
        "na38_codes_by_year": codes_by_year,
        "group_codes_by_year": group_codes,
        "same_na38_codes": available
        and all(codes == codes_by_year[year] for codes in codes_by_year.values()),
        "same_group_codes": available
        and all(codes == group_codes[year] for codes in group_codes.values()),
    }


def _summarize_controls(
    connection: duckdb.DuckDBPyConnection,
    config: JobsConfig,
    year: int,
    department: str,
    raw_na5: str,
    warnings: list[str],
) -> dict[str, Any]:
    """Check same-scope conservation and independent rounded NA5 estimates, in jobs."""
    settings = config.report
    na38_total = _total(connection, "scoped_na38")
    totals = {
        "na38": na38_total,
        "groups": _total(connection, "commune_groups"),
        "na5": _total(connection, "commune_na5"),
        "groups_epci": _total(connection, "epci_groups"),
        "na5_epci": _total(connection, "epci_na5"),
    }
    conserved = all(
        math.isclose(
            totals[actual],
            totals[reference],
            rel_tol=settings.conservation_relative_tolerance,
        )
        for actual, reference in (
            ("groups", "na38"),
            ("groups_epci", "na38"),
            ("na5_epci", "na5"),
        )
    )
    if not conserved:
        raise ValueError("job controls do not conserve source totals")
    validations = {
        level: _na5_validation(
            connection,
            level,
            settings.source_rounding_absolute_tolerance,
        )
        for level in ("commune", "epci")
    }
    consistent = abs(
        na38_total - totals["na5"]
    ) <= settings.source_rounding_absolute_tolerance and all(
        v["cells_outside_tolerance"] == 0 for v in validations.values()
    )
    department_total = float(
        connection.execute(
            f"SELECT sum(jobs) FROM {raw_na5} WHERE starts_with(commune, ?)",
            [department],
        ).fetchone()[0]
    )
    reference = config.reference_na5_department_totals[year]
    reference_matches = (
        abs(department_total - reference)
        <= settings.department_reference_absolute_tolerance
    )
    if not consistent:
        warnings.append(
            "NA38 and independent NA5 differ beyond source rounding tolerance"
        )
    if not reference_matches:
        warnings.append("Department NA5 differs from its documented rounded reference")
    below = connection.execute(
        "SELECT count(*) FROM epci_groups WHERE jobs < ?",
        [settings.small_count_threshold],
    ).fetchone()[0]
    return {
        "totals": {
            **totals,
            "conserved": conserved,
            "consistent_within_tolerance": consistent,
        },
        "na5_validation": validations,
        "department_na5": {
            "department": department,
            "total": department_total,
            "reference": reference,
            "difference_jobs": department_total - reference,
            "absolute_tolerance_jobs": settings.department_reference_absolute_tolerance,
            "matches_reference": reference_matches,
        },
        "epci_group_cells_below_50": below,
        "noise_by_commune_jobs_size": _noise(connection, config),
    }


def build_controls(
    year: int, root: Path = Path("."), *, force: bool = False
) -> dict[str, Any]:
    """Build resumable section 7.2 controls; preserve fractional source job totals."""
    root = root.resolve()
    config = load_jobs_config(root / "config" / "jobs.yaml")
    if year not in config.census:
        raise ValueError(f"year must be one of {sorted(config.census)}")
    pilot = load_pilot_config(root / "config" / "pilot.yaml")
    sources = load_manifest(root / "config" / "sources.yaml")
    settings = config.report
    directory = root / settings.output_directory
    directory.mkdir(parents=True, exist_ok=True)
    outputs = [
        directory / settings.commune_pattern.format(year=year),
        directory / settings.epci_pattern.format(year=year),
        directory / settings.commune_members_pattern.format(year=year),
    ]
    summary_path = directory / settings.summary_pattern.format(year=year)
    geo = config.geography
    inputs = [
        root / "config" / name for name in ("jobs.yaml", "pilot.yaml", "sources.yaml")
    ] + [
        root / _source_path(sources, source)
        for source in (
            geo.epci_source,
            geo.passage_source,
            *[
                source
                for census in config.census.values()
                for source in (census.na38_source, census.na5_source)
            ],
        )
    ]
    signature = {"version": 6, "inputs": _file_signatures(inputs, root)}
    with logged_job(
        root / settings.logs_directory,
        f"jobs_controls_{year}",
        [str(path.relative_to(root)) for path in inputs],
        settings.small_count_threshold,
    ) as job:
        if not force and summary_path.is_file() and all(
            path.is_file() for path in outputs
        ):
            previous = json.loads(summary_path.read_text(encoding="utf-8"))
            if previous.get("signature") == signature and previous.get(
                "output_signatures"
            ) == _file_signatures(outputs, root):
                job.outputs = [
                    str(path.relative_to(root)) for path in outputs + [summary_path]
                ]
                job.warnings = previous["warnings"].copy()
                return previous
        started = time.monotonic()
        epci_by_commune = _read_epci_members(
            root / _source_path(sources, geo.epci_source),
            None,
            geo,
        )
        selected_epcis = {
            epci for commune, epci in epci_by_commune.items()
            if commune.startswith(pilot.department)
        }
        if not selected_epcis:
            raise ValueError("no EPCI selected for the control department")
        geography = _read_control_geography(
            root / _source_path(sources, geo.passage_source),
            year,
            epci_by_commune,
            selected_epcis,
            geo,
            tuple(config.census),
        )
        cross_epci_splits = [
            item for item in geography.rules
            if item["rule"] == "key_weighted_epci_split"
        ]
        if cross_epci_splits:
            raise ValueError(
                "COG split crosses EPCIs and needs the national chosen key before "
                f"controls can be allocated: {cross_epci_splits}"
            )
        passage = geography.source_to_control
        members = geography.control_epcis
        logger.warning(
            "Read COG workbooks in %.2f seconds", time.monotonic() - started
        )
        connection, spill = open_restricted_connection(directory)
        try:
            with tempfile.TemporaryDirectory(
                prefix="jobs_census_", dir=directory
            ) as temp:
                _register_config(connection, config, passage, members)
                started = time.monotonic()
                raw = {
                    classification: _load_census(
                        connection,
                        year,
                        classification,
                        root,
                        sources,
                        config.census[year],
                        Path(temp),
                    )
                    for classification in ("na38", "na5")
                }
                compatibility = _compare_codes(
                    connection,
                    year,
                    raw["na38"],
                    root,
                    Path(temp),
                    sources,
                    config,
                    job.warnings,
                )
                logger.warning(
                    "Prepared census and code comparison in %.2f seconds",
                    time.monotonic() - started,
                )

                started = time.monotonic()
                unmapped = [
                    row[0]
                    for row in connection.execute(
                        f"SELECT DISTINCT r.commune FROM {raw['na38']} r "
                        "ANTI JOIN passage p ON r.commune = p.native "
                        "WHERE starts_with(r.commune, ?) ORDER BY r.commune",
                        [pilot.department],
                    ).fetchall()
                ]
                if unmapped:
                    raise ValueError(
                        f"pilot communes absent from COG passage: {unmapped}"
                    )
                outside = connection.sql(
                    f"SELECT count(DISTINCT r.commune) FROM {raw['na38']} r "
                    "LEFT JOIN passage p ON r.commune = p.native "
                    "ANTI JOIN members m ON p.commune = m.commune"
                ).fetchone()[0]
                identity_codes = {
                    str(item["source"])
                    for item in geography.rules
                    if item["rule"] == "current_cog_2026_identity"
                }
                split_successors = {
                    str(successor)
                    for item in geography.rules
                    if item["rule"] == "pre_split_union"
                    for successor in item["successors"]
                    if str(successor) != str(item["source"])
                }
                identity_codes.intersection_update(split_successors)
                empty_identity_communes = {
                    classification: _all_null_identity_communes(
                        connection, raw[classification], identity_codes
                    )
                    for classification in ("na38", "na5")
                }
                for classification in ("na38", "na5"):
                    empty_codes = empty_identity_communes[classification]
                    if empty_codes:
                        job.warnings.append(
                            f"{classification}: all-null current-code placeholders "
                            f"excluded: {sorted(empty_codes)}"
                        )
                    _scope_observations(
                        connection,
                        raw[classification],
                        f"scoped_{classification}",
                        empty_codes,
                    )
                logger.warning(
                    "Scoped census observations in %.2f seconds",
                    time.monotonic() - started,
                )
                started = time.monotonic()
                unknown_na5 = connection.sql(
                    "SELECT DISTINCT s.sector FROM scoped_na5 s "
                    "ANTI JOIN na5_sectors n USING (sector)"
                ).fetchall()
                if unknown_na5:
                    raise ValueError(f"unknown NA5 codes: {unknown_na5}")
                _complete_controls(connection)
                statistics = _summarize_controls(
                    connection,
                    config,
                    year,
                    pilot.department,
                    raw["na5"],
                    job.warnings,
                )
                logger.warning(
                    "Aggregated and checked controls in %.2f seconds",
                    time.monotonic() - started,
                )
                summary = {
                    "year": year,
                    "scope": f"full_{geo.target_year}_pilot_epcis",
                    "selected_epci_count": len(set(members.values())),
                    "selected_epci_member_count": sum(
                        epci in selected_epcis
                        for epci in epci_by_commune.values()
                    ),
                    "selected_control_unit_count": len(members),
                    "outside_scope_commune_count": outside,
                    "unmapped_commune_count": len(unmapped),
                    "unmapped_communes": unmapped,
                    "commune_mapping_rules": list(geography.rules),
                    "all_null_current_communes": {
                        classification: sorted(codes)
                        for classification, codes
                        in empty_identity_communes.items()
                    },
                    **statistics,
                    "code_compatibility": compatibility,
                    "warnings": job.warnings.copy(),
                    "outputs": [str(path.relative_to(root)) for path in outputs],
                    "summary": str(summary_path.relative_to(root)),
                    "signature": signature,
                }
                started = time.monotonic()
                for level, output in zip(
                    ("commune", "epci"), outputs[:2], strict=True
                ):
                    _write_controls(connection, level, output)
                _write_control_members(geography, outputs[2])
                logger.warning(
                    "Wrote control tables in %.2f seconds", time.monotonic() - started
                )
                summary["output_signatures"] = _file_signatures(outputs, root)
                temporary = summary_path.with_suffix(".tmp.json")
                try:
                    temporary.write_text(
                        json.dumps(summary, indent=2, allow_nan=False) + "\n",
                        encoding="utf-8",
                    )
                    replace_with_retry(temporary, summary_path)
                finally:
                    temporary.unlink(missing_ok=True)
                job.counts = {
                    "selected_epcis": len(set(members.values())),
                    "selected_member_communes": summary["selected_epci_member_count"],
                    "outside_scope_communes": outside,
                    "unmapped_communes": len(unmapped),
                    "all_null_current_communes_na38": len(
                        empty_identity_communes["na38"]
                    ),
                    "all_null_current_communes_na5": len(
                        empty_identity_communes["na5"]
                    ),
                    "small_epci_group_cells": statistics["epci_group_cells_below_50"],
                }
                job.outputs = [
                    str(path.relative_to(root)) for path in outputs + [summary_path]
                ]
                return summary
        finally:
            connection.close()
            spill.cleanup()


def main(argv: list[str] | None = None) -> int:
    """Run a configured census year and print only aggregate diagnostics."""
    parser = argparse.ArgumentParser(description="Build workplace employment controls")
    parser.add_argument("--year", type=int, required=True)
    parser.add_argument("--root", type=Path, default=Path("."))
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args(argv)
    summary = build_controls(args.year, args.root, force=args.force)
    print(f"Summary: {summary['summary']}")
    print(f"Scoped job totals: {summary['totals']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
