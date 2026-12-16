"""Validate the configured BPE service groups (section 7.3)."""

from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator


class ServiceGroup(BaseModel):
    """Codes for one group and its nearest-destination count."""

    model_config = ConfigDict(extra="forbid")
    k: int = Field(gt=0)
    codes: dict[str, list[str]]


class ServiceGroups(BaseModel):
    """Validate unique vintage-code assignments and nomenclature membership."""

    model_config = ConfigDict(extra="ignore")
    groups: dict[str, ServiceGroup] = Field(min_length=1)

    @model_validator(mode="after")
    def unique_codes(self) -> "ServiceGroups":
        seen: set[tuple[str, str]] = set()
        for group in self.groups.values():
            if set(group.codes) != {"2021", "2025"}:
                raise ValueError("each group must define both BPE vintages")
            for vintage, codes in group.codes.items():
                if not codes:
                    raise ValueError("groups must not have empty code lists")
                for code in codes:
                    key = (vintage, code)
                    if key in seen:
                        raise ValueError(f"overlap in {vintage} code {code}")
                    seen.add(key)
        return self

    def validate_codes(self, labels: dict[str, dict[str, str]]) -> None:
        """Check each configured code against its source nomenclature."""
        for name, group in self.groups.items():
            for vintage, codes in group.codes.items():
                missing = set(codes) - labels[vintage].keys()
                if missing:
                    raise ValueError(
                        f"{vintage} nomenclature missing {name}: {missing}"
                    )


def load_groups(path: Path) -> ServiceGroups:
    """Read the service definitions from YAML."""
    content = yaml.safe_load(path.read_text(encoding="utf-8"))
    return ServiceGroups.model_validate(content)


class ServicesConfig(ServiceGroups):
    """Paths, state mapping and groups for the service build."""

    model_config = ConfigDict(extra="forbid")
    states: dict[int, str]
    coordinate_system: str
    resolutions_m: tuple[int, int]
    scenario: str
    origin_pattern: str
    points_pattern: str
    cells_pattern: str
    report: str
    reference_counts: str
    reference_department: str = "33"
    checkpoint_pattern: str
    input_checkpoint_pattern: str
    input_checkpoint_metadata_pattern: str
    report_data_pattern: str
    log_directory: str
    log_suppression_threshold: int = Field(ge=0)

    @model_validator(mode="after")
    def valid_resolutions(self) -> "ServicesConfig":
        child, parent = self.resolutions_m
        if child <= 0 or parent <= child or parent % child:
            raise ValueError("service resolutions must be positive and nested")
        if not self.states or not self.scenario or not self.coordinate_system:
            raise ValueError("states, coordinate system and scenario are required")
        return self


def load_config(path: Path) -> ServicesConfig:
    """Read the complete service build configuration."""
    content = yaml.safe_load(path.read_text(encoding="utf-8"))
    return ServicesConfig.model_validate(content)
