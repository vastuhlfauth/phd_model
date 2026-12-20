"""Network extraction and edge-access configuration for section 8.1."""

from __future__ import annotations

from datetime import date, time
from pathlib import Path
from typing import Annotated, Literal

import yaml
from common.config import DEPARTMENT_CODE_PATTERN
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

Mode = Literal["car", "bike", "foot"]
SpeedContext = Literal["urban", "rural", "zone30", "motorway"]
SpeedContextRule = Literal["road_density", "intersection_density"]
PositiveSpeed = Annotated[float, Field(gt=0, allow_inf_nan=False)]
Probability = Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]
FacilitySideCount = Annotated[int, Field(ge=1, le=2)]
BikeClass = Literal[
    "separated_track_path",
    "painted_lane",
    "bus_lane",
    "low_speed",
    "mixed_traffic",
]
BikeReportFamily = Literal[
    "separated_track_path",
    "painted_lane",
    "bus_lane",
    "low_speed",
]
NationalCarPeriod = Literal[
    "am_school_term_weekday",
    "am_school_holiday_weekday",
    "interpeak_school_term_weekday",
    "interpeak_school_holiday_weekday",
    "pm_school_term_weekday",
    "pm_school_holiday_weekday",
]


class AccessRule(BaseModel):
    """OSM access precedence and defaults for one travel mode."""

    model_config = ConfigDict(extra="forbid")

    precedence: tuple[str, ...]
    denied: tuple[str, ...]
    hard_excluded_highways: tuple[str, ...] = ()
    excluded_highways: tuple[str, ...]
    mode_specific_only_highways: tuple[str, ...] = ()
    explicit_allowed_values: tuple[str, ...] = ()
    included_highways: tuple[str, ...] = ()
    sidewalk_values: tuple[str, ...] = ()
    default_allowed: bool


class UrbanDensityConfig(BaseModel):
    """Road-density fallback for untagged car-speed context."""

    model_config = ConfigDict(extra="forbid")

    radius_m: float = Field(gt=0)
    grid_cell_m: float = Field(gt=0, allow_inf_nan=False)
    fallback_threshold_km: float = Field(ge=0)


class CarDelayConfig(BaseModel):
    """Free-flow control and junction delay parameters."""

    model_config = ConfigDict(extra="forbid")

    signal_s: float = Field(ge=0)
    stop_s: float = Field(ge=0)
    give_way_s: float = Field(ge=0)
    mini_roundabout_s: float = Field(ge=0)
    crossing_s: float = Field(ge=0)
    at_to_node_s: float = Field(ge=0)
    degree_threshold: int = Field(gt=0)


class CarSpeedConfig(BaseModel):
    """Configured defaults, class factors, density rule and delay parameters."""

    model_config = ConfigDict(extra="forbid")

    fit_file: Path | None = None
    edge_features_file: Path | None = None
    fit_report_path: Path | None = None
    defaults_kmh_by_context: dict[SpeedContext, PositiveSpeed]
    class_overrides_kmh_by_context: dict[SpeedContext, dict[str, PositiveSpeed]]
    default_caps_kmh_by_highway: dict[str, PositiveSpeed]
    rural_oneway_speed_kmh_by_highway: dict[str, PositiveSpeed]
    context_rule: SpeedContextRule
    intersection_density_threshold_per_km2: PositiveSpeed
    realism_factor_by_highway: dict[str, PositiveSpeed]
    speed_limit_bucket_upper_bounds_kmh: tuple[PositiveSpeed, ...]
    urban_density: UrbanDensityConfig
    delays: CarDelayConfig

    @model_validator(mode="after")
    def validate_fit_inputs(self) -> CarSpeedConfig:
        if (self.fit_file is None) != (self.edge_features_file is None):
            raise ValueError(
                "car speed fit_file and edge_features_file must be configured together"
            )
        return self

    @field_validator("speed_limit_bucket_upper_bounds_kmh")
    @classmethod
    def validate_speed_buckets(cls, value: tuple[float, ...]) -> tuple[float, ...]:
        if not value or any(bound <= 0 for bound in value):
            raise ValueError("speed buckets must contain positive upper bounds")
        if tuple(sorted(set(value))) != value:
            raise ValueError("speed bucket upper bounds must increase strictly")
        return value


class BikeSpeedTableConfig(BaseModel):
    """Provisional interpolation grid, tolerances and bike speed caps (9.7)."""

    model_config = ConfigDict(extra="forbid")

    grade_min: float
    grade_max: float
    grade_step: float = Field(gt=0, allow_inf_nan=False)
    clipped_grade_report_limit: int = Field(gt=0)
    speed_tolerance_kmh: float = Field(gt=0, allow_inf_nan=False)
    energy_relative_tolerance: float = Field(gt=0, allow_inf_nan=False)
    class_cap_kmh: dict[str, PositiveSpeed]
    highway_cap_kmh: dict[str, PositiveSpeed]


class BikeEdgeCostConfig(BaseModel):
    """Provisional bicycle stop probabilities and OSM surface mapping."""

    model_config = ConfigDict(extra="forbid")

    stop_sign_probability: float = Field(ge=0, le=1)
    give_way_probability: float = Field(ge=0, le=1)
    uncontrolled_junction_probability_by_class: dict[BikeClass, Probability]
    crossing_probability_by_class: dict[BikeClass, Probability]
    surface_aliases: dict[str, str]
    surface_by_tracktype: dict[str, str]
    surface_default_by_highway: dict[str, str]
    surface_default_by_bike_class: dict[BikeClass, str]


class GeoveloReportConfig(BaseModel):
    """Géovélo facility mapping and spatial matching for section 8.1."""

    model_config = ConfigDict(extra="forbid")

    source_ids_by_state: dict[int, str]
    amenagement_families: dict[str, BikeReportFamily | None]
    osm_cycleway_families: dict[str, BikeReportFamily]
    osm_generic_cycleway_side_counts: dict[str, FacilitySideCount]
    osm_unmarked_contraflow_rules: tuple[str, ...]
    match_tolerance_m: float = Field(gt=0, allow_inf_nan=False)
    match_sample_spacing_m: float = Field(gt=0, allow_inf_nan=False)


class RadarFileConfig(BaseModel):
    """Source identifier and CSV delimiter for a radar file (8.1)."""

    model_config = ConfigDict(extra="forbid")

    source_id: str
    delimiter: Literal[";", ","]


class RadarFitConfig(BaseModel):
    """Cross-validated free-flow car speed model settings (8.1)."""

    model_config = ConfigDict(extra="forbid")

    class_groups: dict[Literal["A", "B", "C"], tuple[str, ...]]
    min_training_segments: int = Field(gt=0)
    group_b_regime_boundary_kmh: PositiveSpeed
    cv_folds: int = Field(ge=2)
    cv_tile_size_m: int = Field(gt=0)
    measurement_weight_cap: int = Field(gt=0)
    min_recorded_limit_share: float = Field(gt=0, le=1, allow_inf_nan=False)
    min_error_reduction_percentage_points: float = Field(ge=0, allow_inf_nan=False)
    spatial_index_cell_m: int = Field(gt=0)
    activity_grid_cell_m: int = Field(gt=0)
    activity_density_radii_m: tuple[int, int]
    intersection_density_radius_m: int = Field(gt=0)
    dual_carriageway_match_distance_m: float = Field(gt=0, allow_inf_nan=False)
    dual_carriageway_parallel_cosine_threshold: float = Field(
        ge=-1, lt=0, allow_inf_nan=False
    )
    speed_limit_classes_kmh: dict[str, tuple[float | None, float | None]]

    @model_validator(mode="after")
    def validate_class_groups(self) -> "RadarFitConfig":
        if set(self.class_groups) != {"A", "B", "C"}:
            raise ValueError("radar fit class groups must be A, B and C")
        classes = [highway for group in self.class_groups.values() for highway in group]
        if len(classes) != len(set(classes)):
            raise ValueError("radar fit class groups must not overlap")
        near_radius, wide_radius = self.activity_density_radii_m
        if near_radius <= 0 or wide_radius <= near_radius:
            raise ValueError("activity density radii must be positive and increasing")
        for label, bounds in self.speed_limit_classes_kmh.items():
            lower, upper = bounds
            if upper is None or upper <= 0 or (lower is not None and lower > upper):
                raise ValueError(f"invalid speed-limit class bounds for {label}")
        return self


class RadarSpeedConfig(BaseModel):
    """Pilot radar matching, peak periods and output locations (8.1)."""

    model_config = ConfigDict(extra="forbid")

    state: int = Field(gt=0)
    department: str = Field(pattern=DEPARTMENT_CODE_PATTERN)
    files: tuple[RadarFileConfig, ...]
    peak_periods: tuple[tuple[time, time], ...]
    match_distance_m: float = Field(gt=0, allow_inf_nan=False)
    match_preference_classes: tuple[str, ...]
    match_preferred_classes: tuple[str, ...]
    report_suppression_count: int = Field(gt=0)
    fit: RadarFitConfig
    boundary_path: str
    output_directory: str
    report_path: str
    log_directory: str

    @model_validator(mode="after")
    def validate_periods(self) -> "RadarSpeedConfig":
        if not self.files or not self.peak_periods:
            raise ValueError("radar files and peak periods must not be empty")
        if any(start >= end for start, end in self.peak_periods):
            raise ValueError("peak periods must start before they end")
        if len({file.source_id for file in self.files}) != len(self.files):
            raise ValueError("radar source identifiers must be unique")
        return self


class SpeedFeaturesConfig(BaseModel):
    """Batching and comparison settings for edge features (8.1)."""

    model_config = ConfigDict(extra="forbid")

    batch_segments: int = Field(gt=0)
    batch_workers: int = Field(gt=0)
    comparison_tolerance: float = Field(ge=0, allow_inf_nan=False)


class PeakFactorsConfig(BaseModel):
    """AVATAR peak-factor and calendar settings (section 12)."""

    model_config = ConfigDict(extra="forbid")

    min_station_usable_share: float = Field(default=0.5, ge=0, le=1)
    default_reference: Literal["a", "b", "c"] = "b"
    min_distinct_days: int = Field(default=20, gt=0)
    min_intervals_per_hour: int = Field(default=5, gt=0)
    night_start_hour: int = Field(default=22, ge=0, le=23)
    night_end_hour: int = Field(default=5, ge=0, le=23)
    offpeak_start_hour: int = Field(default=10, ge=0, le=23)
    offpeak_end_hour: int = Field(default=16, ge=0, le=23)
    public_holidays_url: str = "https://calendrier.api.gouv.fr/jours-feries/metropole.json"
    school_holidays_url: str = (
        "https://data.education.gouv.fr/api/explore/v2.1/catalog/datasets/"
        "fr-en-calendrier-scolaire/exports/csv"
    )
    calendar_cache_directory: str = "data/raw/calendar"
    report_path: str = "docs/data/step12_avatar_peak_factors.md"
    figure_path: str = "docs/data/step12_avatar_peak_factors.png"
    peak_model_path: str = "data/interim/avatar/peak_model.json"
    peak_model_report_path: str = "docs/data/step12_avatar_peak_model.md"
    density_taper_feature: Literal["activity_density_4km_log"] = (
        "activity_density_4km_log"
    )
    density_taper_min_log: float = Field(gt=0, allow_inf_nan=False)
    density_taper_p05_log: float = Field(gt=0, allow_inf_nan=False)
    apply_duan_smearing: bool = False
    radial_check_excluded_roads: tuple[str, ...] = ("N230",)
    route_distance_bands_km: tuple[PositiveSpeed, ...] = (
        10.0,
        20.0,
        50.0,
    )


class AvatarConfig(BaseModel):
    """AVATAR station download, cleaning and matching for peak factors (12)."""

    model_config = ConfigDict(extra="forbid")

    api_url: str
    operator_id: int = Field(gt=0)
    state: int = Field(gt=0)
    department: str = Field(pattern=DEPARTMENT_CODE_PATTERN)
    period_start: date
    period_end: date
    traffic_vars: tuple[Literal["flow", "speed", "occ", "trucks"], ...]
    points_per_request: int = Field(gt=0, le=1000)
    row_limit: int = Field(gt=0)
    requests_per_minute: float = Field(gt=0, allow_inf_nan=False)
    request_timeout_s: float = Field(gt=0, allow_inf_nan=False)
    max_retries: int = Field(ge=0)
    max_speed_kmh: PositiveSpeed
    usable_confidence_codes: tuple[str, ...]
    match_highways: tuple[str, ...]
    match_distance_m: float = Field(gt=0, allow_inf_nan=False)
    max_bearing_difference_deg: float = Field(gt=0, le=90, allow_inf_nan=False)
    bearing_half_window_m: float = Field(gt=0, allow_inf_nan=False)
    positional_max_distance_m: float = Field(gt=0, allow_inf_nan=False)
    positional_min_distance_ratio: float = Field(gt=1, allow_inf_nan=False)
    boundary_path: str
    raw_directory: str
    output_directory: str
    report_path: str
    log_directory: str
    peak_factors: PeakFactorsConfig | None = None

    @model_validator(mode="after")
    def validate_period(self) -> "AvatarConfig":
        if self.period_end < self.period_start:
            raise ValueError("AVATAR period must not end before it starts")
        if not {"flow", "speed"}.issubset(self.traffic_vars):
            raise ValueError("AVATAR downloads need flow and speed")
        if not self.usable_confidence_codes or not self.match_highways:
            raise ValueError("AVATAR quality codes and match classes must be set")
        return self


class GridGraphConfig(BaseModel):
    """Grid, point and trunk settings for sections 4.2, 8.3, 8.4 and 8.5."""

    model_config = ConfigDict(extra="forbid")

    trunk_connector_neighbourhood: Literal["own_cell", "block5"]
    car_grid_cutoff_s: float = Field(gt=0, allow_inf_nan=False)
    car_grid_resolution_m: int = Field(gt=0)
    car_grid_stray_threshold: float | None = Field(ge=0, le=1, allow_inf_nan=False)
    car_grid_edges_pattern: str
    car_grid_splits_pattern: str
    car_grid_unreached_pattern: str
    car_grid_checkpoint_pattern: str
    car_grid_parts_directory: str
    car_grid_log_directory: Path
    car_grid_report_path: str
    car_grid_gironde_boundary_path: str
    car_grid_period_files: dict[str, str]
    trunk_links_pattern: str
    trunk_nodes_pattern: str
    trunk_checkpoint_pattern: str
    trunk_report_path: str
    trunk_connector_cutoff_s: float = Field(gt=0, allow_inf_nan=False)
    trunk_connector_batch_size: int = Field(gt=0)
    trunk_connectors_pattern: str
    trunk_connector_unreached_pattern: str
    trunk_connector_checkpoint_pattern: str
    trunk_connector_parts_directory: str
    trunk_connectors_block5_pattern: str
    trunk_connector_unreached_block5_pattern: str
    trunk_connector_checkpoint_block5_pattern: str
    trunk_connectors_block5_transit_pattern: str
    trunk_connector_unreached_block5_transit_pattern: str
    trunk_connector_checkpoint_block5_transit_pattern: str
    trunk_bridge_cutoff_s: float = Field(gt=0, allow_inf_nan=False)
    trunk_bridges_pattern: str
    combined_car_graph_pattern: str
    combined_car_nodes_pattern: str
    combined_car_outside_pattern: str
    combined_car_before_bridges_outside_pattern: str
    combined_car_checkpoint_pattern: str
    combined_car_graph_block5_pattern: str
    combined_car_nodes_block5_pattern: str
    combined_car_outside_block5_pattern: str
    combined_car_before_bridges_outside_block5_pattern: str
    combined_car_checkpoint_block5_pattern: str
    combined_car_graph_block5_transit_pattern: str
    combined_car_nodes_block5_transit_pattern: str
    combined_car_outside_block5_transit_pattern: str
    combined_car_before_bridges_outside_block5_transit_pattern: str
    combined_car_checkpoint_block5_transit_pattern: str
    bike_grid_cutoff_s: float = Field(gt=0, allow_inf_nan=False)
    bike_grid_edges_pattern: str
    bike_grid_unreached_pattern: str
    bike_grid_checkpoint_pattern: str
    bike_grid_parts_directory: str
    bike_grid_report_path: str
    bike_report_distance_tolerance_m: float = Field(ge=0, allow_inf_nan=False)
    compare_car_cutoff_s: float = Field(gt=0, allow_inf_nan=False)
    compare_bike_cutoff_s: float = Field(gt=0, allow_inf_nan=False)
    compare_sample_per_tertile: int = Field(gt=0)
    compare_seed: int = Field(ge=0)
    compare_neighbourhoods: tuple[int, ...]
    compare_stray_thresholds: tuple[float, ...]
    compare_distance_band_edges_km: tuple[float, ...]
    compare_error_tolerances_min: tuple[float, ...]
    compare_batch_size: int = Field(gt=0)
    compare_interim_directory: Path
    compare_sample_pattern: str
    compare_parts_directory: str
    compare_reference_pattern: str
    compare_origin_stats_pattern: str
    compare_checkpoint_pattern: str
    compare_output_pattern: str
    compare_log_directory: Path
    compare_report_path: str
    combined_compare_cutoff_s: float = Field(gt=0, allow_inf_nan=False)
    combined_compare_period: str
    combined_compare_distance_band_edges_km: tuple[float, ...]
    combined_compare_output_pattern: str
    combined_compare_reference_pattern: str
    combined_compare_origin_stats_pattern: str
    combined_compare_checkpoint_pattern: str
    combined_compare_parts_directory: str
    combined_compare_output_block5_pattern: str
    combined_compare_origin_stats_block5_pattern: str
    combined_compare_checkpoint_block5_pattern: str
    combined_compare_parts_block5_directory: str
    combined_compare_output_block5_transit_pattern: str
    combined_compare_origin_stats_block5_transit_pattern: str
    combined_compare_checkpoint_block5_transit_pattern: str
    combined_compare_parts_block5_transit_directory: str
    combined_compare_report_path: str
    capacity_per_lane_vph: dict[
        str, dict[Literal["urban", "rural"], PositiveSpeed]
    ]
    capacity_scale: dict[str, PositiveSpeed]
    local_car_candidate_classes: tuple[str, ...]
    cell_block_size: int = Field(gt=0)
    nearest_node_max_distance_200m_m: float = Field(gt=0)
    nearest_node_max_distance_1000m_m: float = Field(gt=0)
    points_200m_pattern: str
    points_1000m_pattern: str
    points_200m_dropped_pattern: str
    points_1000m_dropped_pattern: str
    checkpoint_pattern: str
    pilot_halo_cache_pattern: str
    nature_report_spacing_m: float = Field(gt=0)
    points_report_path: str
    dwelling_hybrid_vintage: int

    @model_validator(mode="after")
    def validate_point_patterns(self) -> "GridGraphConfig":
        if self.compare_neighbourhoods != (8, 16, 24):
            raise ValueError("comparison neighbourhoods must be 8, 16 and 24")
        if (
            not self.compare_stray_thresholds
            or any(not 0 <= threshold <= 1
                   for threshold in self.compare_stray_thresholds)
            or len(set(self.compare_stray_thresholds))
            != len(self.compare_stray_thresholds)
        ):
            raise ValueError("comparison stray thresholds must be unique probabilities")
        if (
            len(self.compare_distance_band_edges_km) < 2
            or any(bound <= 0 for bound in self.compare_distance_band_edges_km)
            or tuple(sorted(set(self.compare_distance_band_edges_km)))
            != self.compare_distance_band_edges_km
        ):
            raise ValueError("comparison distance bands must increase strictly")
        if (
            not self.compare_error_tolerances_min
            or any(value <= 0 for value in self.compare_error_tolerances_min)
            or len(set(self.compare_error_tolerances_min))
            != len(self.compare_error_tolerances_min)
        ):
            raise ValueError("comparison time tolerances must be unique and positive")
        if self.combined_compare_period not in self.car_grid_period_files:
            raise ValueError(
                "combined car comparison period must have configured grid costs"
            )
        if (
            len(self.combined_compare_distance_band_edges_km) < 2
            or any(bound <= 0
                   for bound in self.combined_compare_distance_band_edges_km)
            or tuple(sorted(set(self.combined_compare_distance_band_edges_km)))
            != self.combined_compare_distance_band_edges_km
        ):
            raise ValueError(
                "combined comparison distance bands must increase strictly"
            )
        required_capacity_classes = {
            "trunk", "primary", "secondary", "tertiary", "unclassified",
            "road", "residential", "living_street", "service", "track",
        }
        if not required_capacity_classes.issubset(self.capacity_per_lane_vph):
            raise ValueError("capacity per lane must define every section 12 class")
        required_trunk_capacity_classes = {
            "motorway",
            "motorway_link",
            "motorroad_trunk",
            "motorroad_primary",
            "trunk_link",
        }
        if not required_trunk_capacity_classes.issubset(
            self.capacity_per_lane_vph
        ):
            raise ValueError(
                "capacity per lane must define every section 8.5 trunk class"
            )
        if any(set(contexts) != {"urban", "rural"}
               for contexts in self.capacity_per_lane_vph.values()):
            raise ValueError("capacity per lane needs urban and rural values")
        if not self.local_car_candidate_classes or len(
            self.local_car_candidate_classes
        ) != len(set(self.local_car_candidate_classes)):
            raise ValueError("local car candidate classes must be nonempty and unique")
        for pattern in (
            self.points_200m_pattern,
            self.points_1000m_pattern,
            self.points_200m_dropped_pattern,
            self.points_1000m_dropped_pattern,
            self.checkpoint_pattern,
            self.pilot_halo_cache_pattern,
            self.car_grid_edges_pattern,
            self.car_grid_splits_pattern,
            self.car_grid_unreached_pattern,
            self.car_grid_checkpoint_pattern,
            self.car_grid_parts_directory,
            self.trunk_links_pattern,
            self.trunk_nodes_pattern,
            self.trunk_checkpoint_pattern,
            self.trunk_connectors_pattern,
            self.trunk_connector_unreached_pattern,
            self.trunk_connector_checkpoint_pattern,
            self.trunk_connector_parts_directory,
            self.trunk_bridges_pattern,
            self.combined_car_graph_pattern,
            self.combined_car_nodes_pattern,
            self.combined_car_outside_pattern,
            self.combined_car_before_bridges_outside_pattern,
            self.combined_car_checkpoint_pattern,
            self.bike_grid_edges_pattern,
            self.bike_grid_unreached_pattern,
            self.bike_grid_checkpoint_pattern,
            self.bike_grid_parts_directory,
            self.compare_sample_pattern,
            self.compare_parts_directory,
            self.compare_reference_pattern,
            self.compare_origin_stats_pattern,
            self.compare_checkpoint_pattern,
            self.compare_output_pattern,
            *self.car_grid_period_files.values(),
        ):
            if Path(pattern).name != pattern:
                raise ValueError("gridgraph file patterns must be local filenames")
        return self


class NetworkConfig(BaseModel):
    """Validated OSM extraction and tiling parameters."""

    model_config = ConfigDict(extra="forbid")

    states: dict[int, str]
    contour_source_id: str
    kept_tags: tuple[str, ...]
    area_simplify_tolerance_m: float = Field(gt=0)
    elevation_smoothing_window_m: float = Field(gt=0, allow_inf_nan=False)
    known_highways: tuple[str, ...]
    access_rules: dict[Mode, AccessRule]
    oneway_yes: tuple[str, ...]
    oneway_no: tuple[str, ...]
    oneway_reverse: tuple[str, ...]
    control_highways: tuple[str, ...]
    signal_highways: tuple[str, ...]
    maxspeed_tokens_kmh: dict[str, float | None]
    speed_context_tags: tuple[str, ...]
    speed_context_values: dict[str, Literal["urban", "rural", "zone30", "motorway"]]
    car_speed: CarSpeedConfig
    mph_to_kmh: float = Field(gt=0)
    busway_values: tuple[str, ...]
    bike_classes: dict[BikeClass, tuple[str, ...]]
    bike_speed_table: BikeSpeedTableConfig
    bike_edge_costs: BikeEdgeCostConfig
    geovelo_report: GeoveloReportConfig
    radar_speeds: RadarSpeedConfig
    speed_features: SpeedFeaturesConfig
    gridgraph: GridGraphConfig
    national_car_periods: tuple[NationalCarPeriod, ...] = (
        "am_school_term_weekday",
    )
    avatar: AvatarConfig | None = None
    tile_size_m: int = Field(gt=0)

    @model_validator(mode="after")
    def validate_national_car_periods(self) -> "NetworkConfig":
        if (
            not self.national_car_periods
            or len(set(self.national_car_periods)) != len(self.national_car_periods)
            or not set(self.national_car_periods).issubset(
                self.gridgraph.car_grid_period_files
            )
        ):
            raise ValueError(
                "national car periods must be unique configured grid periods"
            )
        return self


def car_period_files(network: NetworkConfig, area: str) -> dict[str, str]:
    """Return all pilot periods or the configured national subset."""
    if area == "pilot":
        return dict(network.gridgraph.car_grid_period_files)
    if area not in {"national", "scenario=cap45"}:
        raise ValueError(f"unsupported car-period scope: {area!r}")
    return {
        period: network.gridgraph.car_grid_period_files[period]
        for period in network.national_car_periods
    }


def load_network_config(path: str | Path) -> NetworkConfig:
    """Load and validate ``config/network.yaml``."""
    with Path(path).open(encoding="utf-8") as stream:
        return NetworkConfig.model_validate(yaml.safe_load(stream))
