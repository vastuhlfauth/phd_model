# Radar-car speeds: pilot network

> Historical result from the prior model-limit fit: the coefficients and errors
> below, including Group C, are superseded and must not be used. Rerun
> `python -m mobgrid.osm.radar_speeds --state 2021 --fit-only` to refresh them
> from the validated matching checkpoints without rematching.

Sections 8.1 and 12. Radar observations mix directions and vehicle types; the technical margin is unspecified and matching does not prove road identity.
Positions assume WGS84; matching distances use EPSG:3035. The network includes its halo and all measurement years use the requested pilot state.
Weekday peaks excluded: 07:00–09:30, 16:30–19:00, start inclusive and end exclusive; weekends retained. Peak periods are provisional.
Length counts each complete matched physical segment once. Medians and limit agreement are measurement-weighted; cruising speed is limit × realism factor, excluding control delays.
Counts below 50 are shown as <50.

| Class | Context | Segments | km | Measurements | Median measured (km/h) | Median cruising (km/h) | Limit agreement |
|---|---|---:|---:|---:|---:|---:|---:|
| footway | rural | <50 | 0.33 | <50 | 57.0 | 20.0 | 0.0% |
| living_street | rural | <50 | 1.12 | <50 | 63.0 | 20.0 | 0.0% |
| living_street | urban | <50 | 2.25 | 61 | 44.0 | 20.0 | 0.0% |
| motorway | rural | 116 | 204.66 | 779 | 128.0 | 130.0 | 81.4% |
| motorway | urban | 254 | 168.54 | 1,134 | 117.0 | 110.0 | 76.3% |
| motorway_link | rural | <50 | 0.71 | <50 | 114.0 | 80.0 | 0.0% |
| motorway_link | urban | 136 | 43.06 | 413 | 76.0 | 80.0 | 32.4% |
| primary | rural | 2,031 | 498.78 | 212,799 | 76.0 | 80.0 | 75.6% |
| primary | urban | 1,626 | 189.73 | 61,975 | 63.0 | 70.0 | 42.8% |
| primary_link | rural | <50 | 1.17 | 64 | 79.5 | 80.0 | 51.6% |
| primary_link | urban | <50 | 4.88 | 428 | 74.0 | 50.0 | 15.7% |
| residential | rural | 328 | 78.57 | 833 | 64.0 | 50.0 | 11.2% |
| residential | urban | 1,237 | 163.30 | 2,948 | 56.0 | 50.0 | 4.6% |
| secondary | rural | 2,626 | 732.53 | 175,465 | 78.0 | 80.0 | 77.7% |
| secondary | urban | 2,236 | 212.89 | 31,278 | 50.0 | 50.0 | 18.4% |
| secondary_link | rural | <50 | 0.11 | <50 | 60.0 | 80.0 | 100.0% |
| secondary_link | urban | <50 | 0.17 | <50 | 47.0 | 50.0 | 0.0% |
| service | rural | 556 | 100.94 | 1,176 | 74.0 | 20.0 | 0.4% |
| service | urban | 717 | 71.17 | 1,436 | 58.0 | 20.0 | 0.3% |
| tertiary | rural | 1,047 | 318.38 | 22,296 | 70.0 | 80.0 | 71.1% |
| tertiary | urban | 777 | 80.60 | 6,148 | 51.0 | 50.0 | 16.7% |
| tertiary_link | rural | <50 | 0.42 | <50 | 54.0 | 80.0 | 68.4% |
| tertiary_link | urban | <50 | 0.21 | <50 | 75.5 | 50.0 | 0.0% |
| track | rural | <50 | 1.29 | <50 | 79.0 | 20.0 | 0.0% |
| track | urban | <50 | 0.59 | <50 | 48.5 | 20.0 | 0.0% |
| trunk | rural | 58 | 60.05 | 3,169 | 82.0 | 80.0 | 87.9% |
| trunk | urban | 112 | 67.07 | 1,715 | 82.0 | 80.0 | 63.8% |
| trunk_link | rural | <50 | 1.00 | <50 | 83.5 | 80.0 | 87.5% |
| trunk_link | urban | 52 | 12.28 | 182 | 82.0 | 80.0 | 49.5% |
| unclassified | rural | 1,201 | 469.45 | 4,373 | 73.0 | 80.0 | 78.3% |
| unclassified | urban | 446 | 81.98 | 1,512 | 64.0 | 50.0 | 3.0% |

## Matching preference

When the nearest segment is service, track, path, footway, cycleway, living_street or residential, it is replaced by the nearest unclassified-or-higher road within the same 20 m when one exists. Otherwise the original match is retained.

| Nearest class before preference | Matched class after preference | Measurements moved |
|---|---|---:|
| cycleway | primary | <50 |
| living_street | primary | <50 |
| living_street | secondary | <50 |
| living_street | tertiary | <50 |
| residential | motorway | <50 |
| residential | motorway_link | <50 |
| residential | primary | 1,550 |
| residential | primary_link | <50 |
| residential | secondary | 969 |
| residential | tertiary | 126 |
| residential | trunk | <50 |
| residential | unclassified | <50 |
| service | motorway | <50 |
| service | motorway_link | <50 |
| service | primary | 1,474 |
| service | secondary | 1,114 |
| service | tertiary | 286 |
| service | trunk | <50 |
| service | trunk_link | <50 |
| service | unclassified | <50 |
| track | primary | <50 |
| track | secondary | <50 |

## Recorded limits by model context

Only measurements on edges without an OSM `maxspeed` are included. Context is the model's urban/rural classification; each share uses all recorded limits in its class/context as the denominator.

| Class | Model context | Measurements | ≤50 km/h | 70 km/h | 80 km/h | 90 km/h | 110 km/h | 130 km/h |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| footway | rural | <50 | 0.0% | 0.0% | 100.0% | 0.0% | 0.0% | 0.0% |
| living_street | rural | <50 | 0.0% | 7.7% | 92.3% | 0.0% | 0.0% | 0.0% |
| living_street | urban | <50 | 0.0% | 0.0% | 100.0% | 0.0% | 0.0% | 0.0% |
| motorway_link | rural | <50 | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 100.0% |
| motorway_link | urban | 204 | 0.5% | 0.5% | 41.2% | 13.7% | 2.5% | 41.7% |
| primary | rural | 95,965 | 0.9% | 10.9% | 87.1% | 1.1% | 0.0% | 0.0% |
| primary | urban | 18,206 | 3.3% | 8.0% | 87.3% | 1.2% | 0.2% | 0.0% |
| primary_link | rural | <50 | 0.0% | 0.0% | 97.1% | 0.0% | 0.0% | 2.9% |
| primary_link | urban | 299 | 0.0% | 0.0% | 99.0% | 0.0% | 0.7% | 0.3% |
| residential | rural | 784 | 11.9% | 21.7% | 63.9% | 2.6% | 0.0% | 0.0% |
| residential | urban | 2,319 | 4.9% | 10.8% | 81.3% | 2.7% | 0.2% | 0.2% |
| secondary | rural | 83,515 | 1.0% | 10.5% | 88.1% | 0.4% | 0.0% | 0.0% |
| secondary | urban | 14,906 | 3.8% | 3.1% | 87.2% | 5.4% | 0.4% | 0.1% |
| secondary_link | rural | <50 | 0.0% | 0.0% | 100.0% | 0.0% | 0.0% | 0.0% |
| secondary_link | urban | <50 | 0.0% | 66.7% | 33.3% | 0.0% | 0.0% | 0.0% |
| service | rural | 1,168 | 2.1% | 15.3% | 81.3% | 0.4% | 0.8% | 0.1% |
| service | urban | 1,354 | 4.2% | 14.8% | 77.9% | 2.0% | 0.7% | 0.4% |
| tertiary | rural | 15,579 | 1.5% | 24.5% | 73.8% | 0.2% | 0.0% | 0.0% |
| tertiary | urban | 3,162 | 4.4% | 7.9% | 84.9% | 2.0% | 0.5% | 0.2% |
| tertiary_link | rural | <50 | 31.6% | 0.0% | 68.4% | 0.0% | 0.0% | 0.0% |
| tertiary_link | urban | <50 | 0.0% | 40.0% | 50.0% | 10.0% | 0.0% | 0.0% |
| track | rural | <50 | 0.0% | 0.0% | 100.0% | 0.0% | 0.0% | 0.0% |
| track | urban | <50 | 0.0% | 0.0% | 100.0% | 0.0% | 0.0% | 0.0% |
| trunk | urban | <50 | 0.0% | 22.2% | 77.8% | 0.0% | 0.0% | 0.0% |
| trunk_link | rural | <50 | 0.0% | 0.0% | 87.5% | 0.0% | 12.5% | 0.0% |
| trunk_link | urban | 158 | 0.0% | 6.3% | 56.3% | 13.9% | 20.3% | 3.2% |
| unclassified | rural | 4,195 | 1.8% | 16.8% | 79.9% | 0.9% | 0.4% | 0.2% |
| unclassified | urban | 1,429 | 2.3% | 18.8% | 74.9% | 2.4% | 0.8% | 0.8% |


## Untagged urban trunk defaults

The existing 90 km/h trunk and 80 km/h trunk-link defaults are unchanged. Section 8.1 specifies a 50 km/h urban default except for motorways and their links; the untagged urban trunk length in this pilot is only 0.02 km.
Limit shares are fractions of matched measurements; other limits are included in the denominator.

| Class | km | Measurements | 50 km/h | 70 km/h | 90 km/h | 110 km/h |
|---|---:|---:|---:|---:|---:|---:|
| trunk | 0.02 | <50 | 0.0% | 22.2% | 0.0% | 0.0% |
| trunk_link | 9.21 | 158 | 0.0% | 6.3% | 13.9% | 20.3% |

## Free-flow speed fit

The 2021, 2023 and 2024 off-peak radar observations are pooled by physical segment. The target is the segment median speed; weighted least squares fits log(observed speed / model limit), using the configured measurement weights. Predictions are model limit × exp(linear predictor). Validation holds out whole spatial tiles; the reported error is the measurement-weighted median absolute relative speed error. Coefficients are report-only; configured car defaults and realism factors are unchanged. Mean grade uses its absolute value because the radar records do not identify travel direction. Dual carriageways are identified from nearby oppositely directed one-way segments; the configured matching radius remains provisional.

Road-class groups: A: motorway, motorway_link, trunk, trunk_link; B: primary, primary_link, secondary, secondary_link, tertiary, tertiary_link, unclassified; C: residential, living_street, service, track, road, busway, pedestrian, path, footway, cycleway. Groups below the configured training minimum use Group B coefficients with predictors computed on their own edges.

Validation: 5-fold, 10 km tile groups; measurement weights capped at 50; stop forward selection below 0.50 percentage-point improvement.

### Group A

- Status: fitted; training segments: 732.
- 10 km tiles: <50
- Intercept-only held-out error: 6.44%
- Final held-out error: 6.44%
- Selected features: intercept only

#### Forward-selection step 1

| Candidate tried | Held-out error (%) | Reduction (percentage points) |
|---|---:|---:|
| speed_limit_class | 7.84 | -1.40 |
| road_class | 7.77 | -1.32 |
| context | 6.44 | 0.01 |
| link_indicator | 6.69 | -0.25 |
| lanes | 6.83 | -0.39 |
| one_way | n/a | n/a |
| dual_carriageway | 6.60 | -0.16 |
| intersection_spacing_log | 6.58 | -0.14 |
| intersection_density_400m | 6.24 | 0.20 |
| activity_density_400m_log | 6.67 | -0.23 |
| activity_density_4km_log | 7.22 | -0.78 |
| curvature | 6.77 | -0.33 |
| mean_grade | 6.72 | -0.27 |

Stopped: best reduction below configured tolerance.

Final coefficients (standardized continuous predictors):

| Term | Level / baseline | Coefficient |
|---|---|---:|
| intercept | — | 0.0264518 |

### Group B

- Status: fitted; training segments: 12,041.
- 10 km tiles: 112
- Intercept-only held-out error: 10.20%
- Final held-out error: 8.63%
- Selected features: activity_density_400m_log

#### Forward-selection step 1

| Candidate tried | Held-out error (%) | Reduction (percentage points) |
|---|---:|---:|
| speed_limit_class | 10.76 | -0.56 |
| road_class | 10.06 | 0.14 |
| context | 10.52 | -0.31 |
| link_indicator | 10.16 | 0.05 |
| lanes | 10.15 | 0.05 |
| one_way | 10.18 | 0.03 |
| dual_carriageway | 10.09 | 0.11 |
| intersection_spacing_log | 9.60 | 0.60 |
| intersection_density_400m | 9.35 | 0.85 |
| activity_density_400m_log | 8.63 | 1.58 |
| activity_density_4km_log | 9.18 | 1.03 |
| curvature | 9.74 | 0.46 |
| mean_grade | 10.02 | 0.18 |

Selected: `activity_density_400m_log`.

#### Forward-selection step 2

| Candidate tried | Held-out error (%) | Reduction (percentage points) |
|---|---:|---:|
| speed_limit_class | 9.26 | -0.63 |
| road_class | 8.63 | -0.01 |
| context | 9.03 | -0.41 |
| link_indicator | 8.65 | -0.02 |
| lanes | 8.66 | -0.04 |
| one_way | 8.64 | -0.01 |
| dual_carriageway | 8.62 | 0.01 |
| intersection_spacing_log | 8.80 | -0.18 |
| intersection_density_400m | 8.62 | 0.00 |
| activity_density_4km_log | 8.58 | 0.04 |
| curvature | 8.41 | 0.22 |
| mean_grade | 8.63 | -0.01 |

Stopped: best reduction below configured tolerance.

Final coefficients (standardized continuous predictors):

| Term | Level / baseline | Coefficient |
|---|---|---:|
| intercept | — | -0.0831895 |
| activity_density_400m_log | — | -0.0390307 |

### Group C

- Status: fitted; training segments: 2,877.
- 10 km tiles: 100
- Intercept-only held-out error: 46.99%
- Final held-out error: 19.12%
- Selected features: road_class, activity_density_400m_log

#### Forward-selection step 1

| Candidate tried | Held-out error (%) | Reduction (percentage points) |
|---|---:|---:|
| speed_limit_class | 21.19 | 25.79 |
| road_class | 20.31 | 26.68 |
| context | 41.54 | 5.45 |
| link_indicator | n/a | n/a |
| lanes | 45.85 | 1.14 |
| one_way | 47.78 | -0.79 |
| dual_carriageway | 46.98 | 0.00 |
| intersection_spacing_log | 46.02 | 0.97 |
| intersection_density_400m | 45.82 | 1.17 |
| activity_density_400m_log | 38.88 | 8.11 |
| activity_density_4km_log | 45.82 | 1.17 |
| curvature | 44.85 | 2.14 |
| mean_grade | 46.70 | 0.29 |

Selected: `road_class`.

#### Forward-selection step 2

| Candidate tried | Held-out error (%) | Reduction (percentage points) |
|---|---:|---:|
| speed_limit_class | 20.21 | 0.10 |
| context | 20.20 | 0.11 |
| link_indicator | n/a | n/a |
| lanes | 20.82 | -0.51 |
| one_way | 20.10 | 0.21 |
| dual_carriageway | 20.22 | 0.09 |
| intersection_spacing_log | 20.15 | 0.16 |
| intersection_density_400m | 19.87 | 0.44 |
| activity_density_400m_log | 19.12 | 1.20 |
| activity_density_4km_log | 20.01 | 0.30 |
| curvature | 20.19 | 0.12 |
| mean_grade | 20.28 | 0.03 |

Selected: `activity_density_400m_log`.

#### Forward-selection step 3

| Candidate tried | Held-out error (%) | Reduction (percentage points) |
|---|---:|---:|
| speed_limit_class | 18.79 | 0.33 |
| context | 19.17 | -0.06 |
| link_indicator | n/a | n/a |
| lanes | 19.48 | -0.37 |
| one_way | 19.06 | 0.05 |
| dual_carriageway | 19.09 | 0.03 |
| intersection_spacing_log | 19.35 | -0.23 |
| intersection_density_400m | 18.88 | 0.23 |
| activity_density_4km_log | 19.13 | -0.01 |
| curvature | 19.19 | -0.07 |
| mean_grade | 19.06 | 0.06 |

Stopped: best reduction below configured tolerance.

Final coefficients (standardized continuous predictors):

| Term | Level / baseline | Coefficient |
|---|---|---:|
| intercept | — | 0.854669 |
| road_class | living_street / baseline footway | 0.0400583 |
| road_class | residential / baseline footway | -0.698864 |
| road_class | service / baseline footway | 0.208756 |
| road_class | track / baseline footway | 0.0958659 |
| activity_density_400m_log | — | -0.113543 |

## Output

The segment Parquet contains one row per physical segment and actual measurement year, both available directional edge keys, measurement count, P15, median and P85 speeds, the modal radar limit and its measurement-level agreement share with the model limit. Tied modal limits use the lower value. It also retains class, context, length, model limit and cruising speed. Per-file matching checkpoints support resumption. Fit features, the restricted-grid-derived activity densities and aggregate coefficients are cached under `data/interim/speeds/`; no cell-level jobs values are written to this report.
