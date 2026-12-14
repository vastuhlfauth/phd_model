"""Validated O-D pilot configuration for section 10."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator

CarPeriod = Literal[
    "free_flow",
    "am_school_term_weekday",
    "am_school_holiday_weekday",
    "interpeak_school_term_weekday",
    "interpeak_school_holiday_weekday",
    "pm_school_term_weekday",
    "pm_school_holiday_weekday",
]
CountedType = Literal[
    "jobs",
    "jobs_az",
    "jobs_be",
    "jobs_fz",
    "jobs_gz",
    "jobs_hz",
    "jobs_iz",
    "jobs_jz_nz",
    "jobs_oz",
    "jobs_pz",
    "jobs_qa",
    "jobs_qb",
    "jobs_rz_uz",
    "population",
]
PositiveSeconds = Annotated[float, Field(gt=0, allow_inf_nan=False)]
PositiveResolution = Annotated[int, Field(gt=0)]
PositiveMeters = Annotated[float, Field(gt=0, allow_inf_nan=False)]


class OdConfig(BaseModel):
    """O-D periods, counted columns, cutoffs and output locations."""

    model_config = ConfigDict(extra="forbid")

    od_scenario: str = Field(min_length=1)
    od_resolution_m: PositiveResolution
    intra_cell_mean_distance_m: PositiveMeters
    od_states: list[int] = Field(min_length=1)
    od_car_periods: list[CarPeriod] = Field(min_length=1)
    od_counted_types: list[CountedType] = Field(min_length=1)
    od_validation_seed: int = Field(ge=0)
    od_validation_sample_size: int = Field(gt=0)
    od_accessibility_minutes: list[int] = Field(min_length=1)
    od_national_cell_estimate: int = Field(gt=0)
    cutoff_s_by_mode: dict[Literal["car", "bike"], PositiveSeconds]
    origin_batch_size: int = Field(gt=0)
    results_directory: Path
    cell_density_output_pattern: str = Field(min_length=1)
    interim_directory: Path
    report_path: Path
    log_directory: Path

    @field_validator("od_states", "od_accessibility_minutes")
    @classmethod
    def require_unique_integer_settings(cls, value: list[int]) -> list[int]:
        if len(set(value)) != len(value):
            raise ValueError("O-D configuration values must be unique")
        return value

    @field_validator("od_car_periods", "od_counted_types")
    @classmethod
    def require_unique_values(cls, value: list[str]) -> list[str]:
        if len(set(value)) != len(value):
            raise ValueError("O-D configuration values must be unique")
        return value

    @field_validator("cutoff_s_by_mode")
    @classmethod
    def require_both_modes(
        cls, value: dict[str, float]
    ) -> dict[str, float]:
        if set(value) != {"car", "bike"}:
            raise ValueError("O-D cutoffs must include car and bike")
        return value


def load_od_config(path: str | Path = "config/od.yaml") -> OdConfig:
    """Load and validate section 10 pilot settings."""
    with Path(path).open(encoding="utf-8") as stream:
        return OdConfig.model_validate(yaml.safe_load(stream))
