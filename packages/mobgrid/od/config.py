"""Validated O-D pilot configuration for section 10."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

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
PositiveMinutes = Annotated[float, Field(gt=0, allow_inf_nan=False)]
PositiveResolution = Annotated[int, Field(gt=0)]
PositiveMeters = Annotated[float, Field(gt=0, allow_inf_nan=False)]
PositiveKm = Annotated[float, Field(gt=0, allow_inf_nan=False)]
PositiveKmPerHour = Annotated[float, Field(gt=0, allow_inf_nan=False)]
SurveyPeriod = Literal["am", "interpeak", "pm"]


class SurveyDistanceBand(BaseModel):
    """Configured survey/model distance band in kilometres."""

    model_config = ConfigDict(extra="forbid")

    label: str = Field(min_length=1)
    lower_km: PositiveKm
    upper_km: PositiveKm


class ParkingCalibrationConfig(BaseModel):
    """Grid, survey target and outputs for the section 9.6 calibration."""

    model_config = ConfigDict(extra="forbid")

    min_search_min: float = Field(ge=0, allow_inf_nan=False)
    max_search_min: PositiveMinutes
    step_min: PositiveMinutes
    survey_commune_code: str = Field(min_length=1)
    distance_band_labels: list[str] = Field(min_length=1)
    checkpoint_directory: Path
    result_path: Path
    figure_path: Path

    @model_validator(mode="after")
    def validate_grid(self) -> ParkingCalibrationConfig:
        steps = (self.max_search_min - self.min_search_min) / self.step_min
        if steps < 0 or abs(steps - round(steps)) > 1e-9:
            raise ValueError(
                "parking calibration grid must have an integral number of steps"
            )
        if len(set(self.distance_band_labels)) != len(self.distance_band_labels):
            raise ValueError("parking calibration distance bands must be unique")
        return self


class SurveyCheckConfig(BaseModel):
    """EMP 2019 filters and output locations for the section 12/13 check."""

    model_config = ConfigDict(extra="forbid")

    emp_data_path: Path
    emp_csv_directory: Path
    report_path: Path
    figure_path: Path
    car_driver_mtp: list[float] = Field(min_length=1)
    weekdays: list[str] = Field(min_length=1)
    country_label: str = Field(min_length=1)
    idf_region_label: str = Field(min_length=1)
    nouvelle_aquitaine_region_label: str = Field(min_length=1)
    max_car_speed_kmh: PositiveKmPerHour
    departure_period_bounds_minutes: dict[SurveyPeriod, tuple[int, int]]
    distance_bands_km: list[SurveyDistanceBand] = Field(min_length=1)
    interpretation_breaks_km: tuple[PositiveKm, PositiveKm]
    parking_calibration: ParkingCalibrationConfig

    @field_validator("car_driver_mtp", "weekdays")
    @classmethod
    def require_unique_survey_values(
        cls, value: list[float] | list[str]
    ) -> list[float] | list[str]:
        if len(set(value)) != len(value):
            raise ValueError("survey-check values must be unique")
        return value

    @field_validator("departure_period_bounds_minutes")
    @classmethod
    def require_ordered_period_bounds(
        cls, value: dict[str, tuple[int, int]]
    ) -> dict[str, tuple[int, int]]:
        if tuple(value) != ("am", "interpeak", "pm"):
            raise ValueError("survey periods must be ordered AM, interpeak, PM")
        previous_end = None
        for start, end in value.values():
            if (
                not 0 <= start < end <= 24 * 60
                or (previous_end is not None and start != previous_end)
            ):
                raise ValueError("survey period boundaries must be contiguous")
            previous_end = end
        return value

    @field_validator("distance_bands_km")
    @classmethod
    def require_contiguous_distance_bands(
        cls, value: list[SurveyDistanceBand]
    ) -> list[SurveyDistanceBand]:
        for index, band in enumerate(value):
            if band.lower_km >= band.upper_km:
                raise ValueError("distance-band upper bound must exceed lower bound")
            if index and band.lower_km != value[index - 1].upper_km:
                raise ValueError("survey distance bands must be contiguous")
        if len({band.label for band in value}) != len(value):
            raise ValueError("survey distance-band labels must be unique")
        return value

    @model_validator(mode="after")
    def require_interpretation_band_breaks(self) -> SurveyCheckConfig:
        bands = self.distance_bands_km
        short_end, long_start = self.interpretation_breaks_km
        edges = {band.lower_km for band in bands} | {bands[-1].upper_km}
        if (
            not bands[0].lower_km < short_end < long_start < bands[-1].upper_km
            or short_end not in edges
            or long_start not in edges
        ):
            raise ValueError("interpretation breaks must align with distance bands")
        selected = [
            band for band in bands
            if band.label in self.parking_calibration.distance_band_labels
        ]
        if (
            [band.label for band in selected]
            != self.parking_calibration.distance_band_labels
            or any(
                left.upper_km != right.lower_km
                for left, right in zip(selected, selected[1:])
            )
        ):
            raise ValueError(
                "parking calibration bands must be configured and contiguous"
            )
        return self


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
    atlas_accessibility_minutes: tuple[int, int]
    atlas_car_period: CarPeriod
    od_national_cell_estimate: int = Field(gt=0)
    walk_national_origin_estimate: int = Field(gt=0)
    cutoff_s_by_mode: dict[Literal["car", "bike", "walk"], PositiveSeconds]
    walk_resolution_m: PositiveResolution
    walk_intra_cell_mean_distance_m: PositiveMeters
    walk_report_path: Path
    origin_batch_size: int = Field(gt=0)
    results_directory: Path
    atlas_results_directory: Path
    atlas_national_check_report_path: Path
    national_cell_density_output_pattern: str = Field(min_length=1)
    atlas_nature_sites_output_pattern: str = Field(min_length=1)
    cell_density_output_pattern: str = Field(min_length=1)
    interim_directory: Path
    report_path: Path
    log_directory: Path
    survey_check: SurveyCheckConfig

    @field_validator("atlas_accessibility_minutes")
    @classmethod
    def require_ordered_atlas_thresholds(
        cls, value: tuple[int, int]
    ) -> tuple[int, int]:
        if value[0] <= 0 or value[0] >= value[1]:
            raise ValueError(
                "atlas accessibility thresholds must be positive and increasing"
            )
        return value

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
        if set(value) != {"car", "bike", "walk"}:
            raise ValueError("O-D cutoffs must include car, bike and walk")
        return value


def load_od_config(path: str | Path = "config/od.yaml") -> OdConfig:
    """Load and validate section 10 pilot settings."""
    with Path(path).open(encoding="utf-8") as stream:
        return OdConfig.model_validate(yaml.safe_load(stream))
