"""Validated configuration for section 7.4 nature products."""

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator


class NatureConfig(BaseModel):
    """Nature stages, checkpoints and report settings."""

    model_config = ConfigDict(extra="forbid")

    snapshots: dict[int, str]
    area: Literal["services_halo"]
    contours_source: str = Field(min_length=1)
    features_pattern: str
    polygons_pattern: str
    cells_pattern: str
    cells_report_data_pattern: str
    report_data_pattern: str
    checkpoint_directory_pattern: str
    report: str
    log_directory: str
    park_min_area_m2: float = Field(gt=0)
    forest_min_area_m2: float = Field(gt=0)
    beach_distance_m: float = Field(gt=0)
    access_spacing_m: float = Field(gt=0)
    clip_tolerance_m: float = Field(gt=0)
    population_distance_bands_m: list[float] = Field(min_length=1)
    beach_distance_bands_m: list[float] = Field(min_length=1)
    size_bands_ha: list[float] = Field(min_length=1)
    class_tags: dict[str, list[dict[str, str]]]

    @model_validator(mode="after")
    def valid_nature_settings(self) -> "NatureConfig":
        if not self.snapshots or len(self.snapshots) != 2:
            raise ValueError("nature snapshots must define both states")
        if set(self.class_tags) != {
            "forest",
            "park",
            "sea_beach",
            "river",
        }:
            raise ValueError("nature class_tags must define all section 7.4 classes")
        if any(not rules for rules in self.class_tags.values()):
            raise ValueError("each nature class must have at least one tag rule")
        if any(
            not tag or any(not key or not value for key, value in tag.items())
            for rules in self.class_tags.values()
            for tag in rules
        ):
            raise ValueError("nature tag rules must contain non-empty key/value pairs")
        if any(value <= 0 for value in self.beach_distance_bands_m):
            raise ValueError("beach distance bands must be positive")
        if self.beach_distance_bands_m != sorted(set(self.beach_distance_bands_m)):
            raise ValueError("beach distance bands must be strictly increasing")
        if self.beach_distance_m not in self.beach_distance_bands_m:
            raise ValueError("beach distance threshold must be a distance band")
        if (
            any(value <= 0 for value in self.population_distance_bands_m)
            or self.population_distance_bands_m
            != sorted(set(self.population_distance_bands_m))
        ):
            raise ValueError(
                "population distance bands must be positive and increasing"
            )
        if any(value <= 0 for value in self.size_bands_ha):
            raise ValueError("nature size bands must be positive")
        if self.size_bands_ha != sorted(set(self.size_bands_ha)):
            raise ValueError("nature size bands must be strictly increasing")
        return self


def load_nature_config(path: Path) -> NatureConfig:
    """Read and validate the nature build settings."""
    content = yaml.safe_load(path.read_text(encoding="utf-8"))
    return NatureConfig.model_validate(content)
