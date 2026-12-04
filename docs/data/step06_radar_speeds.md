# Radar-car speeds: pilot network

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

The 2021, 2023 and 2024 off-peak radar observations are pooled by physical segment. The target is the segment median speed; weighted least squares fits log(observed speed / modal recorded limit) on segments whose modal limit covers at least the configured share of measurements. Validation uses the recorded limit and its class; network predictions use the model limit and its class. Validation holds out whole spatial tiles; the reported error is the measurement-weighted median absolute relative speed error. Coefficients are report-only; configured car defaults and realism factors are unchanged. Mean grade uses its absolute value because the radar records do not identify travel direction. Dual carriageways are identified from nearby oppositely directed one-way segments; the configured matching radius remains provisional.

Road-class groups: A: motorway, motorway_link, trunk, trunk_link; B: primary, primary_link, secondary, secondary_link, tertiary, tertiary_link, unclassified; C: residential, living_street, service, track, road, busway, pedestrian, path, footway, cycleway. Only Group A can fall back to Group B below the training minimum. Group C is diagnostic only and keeps configured speeds until survey-based calibration.

Validation: 5-fold, 10 km tile groups; measurement weights capped at 50; stop forward selection below 0.50 percentage-point improvement.
Minimum modal recorded-limit share: 80%.

### Segments excluded by recorded-limit consistency

| Group | Class | Context | Segments | Measurements |
|---|---|---|---:|---:|
| A | motorway | rural | <50 | 98 |
| A | motorway | urban | <50 | 243 |
| A | motorway_link | urban | <50 | 83 |
| A | trunk | rural | <50 | 911 |
| A | trunk | urban | <50 | 309 |
| A | trunk_link | urban | <50 | <50 |
| B | primary | rural | 192 | 13,973 |
| B | primary | urban | 170 | 3,904 |
| B | primary_link | urban | <50 | <50 |
| B | secondary | rural | 252 | 11,976 |
| B | secondary | urban | 325 | 3,996 |
| B | tertiary | rural | 77 | 3,106 |
| B | tertiary | urban | 60 | 636 |
| B | tertiary_link | rural | <50 | <50 |
| B | unclassified | rural | 63 | 356 |
| B | unclassified | urban | <50 | 259 |
| C | residential | rural | <50 | 131 |
| C | residential | urban | 51 | 366 |
| C | service | rural | <50 | 94 |
| C | service | urban | <50 | 110 |

### Group A

- Status: fitted; training segments: 620.
- Segments excluded by limit consistency: 112.
- 10 km tiles: <50
- Intercept-only held-out error: 5.30%
- Final held-out error: 5.30%
- Model-limit held-out error: 5.52%
- Selected features: intercept only

#### Held-out error by road class

| Category | Segments | Recorded limit (%) | Model limit (%) |
|---|---:|---:|---:|
| motorway | 320 | 6.58 | 6.76 |
| motorway_link | 114 | 22.62 | 33.20 |
| trunk | 138 | 2.28 | 2.97 |
| trunk_link | <50 | 7.36 | 20.88 |

#### Held-out error by context

| Category | Segments | Recorded limit (%) | Model limit (%) |
|---|---:|---:|---:|
| rural | 159 | 2.28 | 2.76 |
| urban | 461 | 10.59 | 9.69 |

#### Held-out error by speed limit class

| Category | Segments | Recorded limit (%) | Model limit (%) |
|---|---:|---:|---:|
| 110 | 129 | 8.81 | 9.48 |
| 130 | 228 | 5.08 | 5.08 |
| 50 | <50 | 34.28 | 7.99 |
| 70 | <50 | 26.19 | 15.20 |
| 80-90 | 232 | 3.46 | 4.07 |

#### Forward-selection step 1

| Candidate tried | Held-out error (%) | Reduction (percentage points) |
|---|---:|---:|
| speed_limit_class | 8.26 | -2.96 |
| road_class | 12.57 | -7.27 |
| context | 6.78 | -1.48 |
| link_indicator | 7.07 | -1.77 |
| lanes | 7.15 | -1.85 |
| one_way | n/a | n/a |
| dual_carriageway | 5.74 | -0.44 |
| intersection_spacing_log | 6.06 | -0.76 |
| intersection_density_400m | 5.47 | -0.17 |
| activity_density_400m_log | 5.38 | -0.08 |
| activity_density_4km_log | 6.98 | -1.68 |
| curvature | 6.94 | -1.63 |
| mean_grade | 5.91 | -0.61 |

Stopped: best reduction below configured tolerance.

Final coefficients (standardized continuous predictors):

| Term | Level / baseline | Coefficient |
|---|---|---:|
| intercept | — | 0.00490226 |

### Group B

- Status: fitted; training segments: 10,875.
- Segments excluded by limit consistency: 1,166.
- 10 km tiles: 112
- Intercept-only held-out error: 16.55%
- Final held-out error: 8.49%
- Model-limit held-out error: 9.94%
- Selected features: intersection_density_400m, context, activity_density_400m_log

#### Held-out error by road class

| Category | Segments | Recorded limit (%) | Model limit (%) |
|---|---:|---:|---:|
| primary | 3,295 | 8.74 | 9.97 |
| primary_link | <50 | 26.45 | 54.03 |
| secondary | 4,285 | 7.70 | 9.16 |
| secondary_link | <50 | 60.79 | 46.88 |
| tertiary | 1,687 | 10.40 | 14.18 |
| tertiary_link | <50 | 22.85 | 44.89 |
| unclassified | 1,559 | 10.41 | 10.14 |

#### Held-out error by context

| Category | Segments | Recorded limit (%) | Model limit (%) |
|---|---:|---:|---:|
| rural | 6,337 | 6.99 | 7.04 |
| urban | 4,538 | 17.43 | 32.90 |

#### Held-out error by speed limit class

| Category | Segments | Recorded limit (%) | Model limit (%) |
|---|---:|---:|---:|
| 110 | 108 | 13.99 | 33.70 |
| 130 | <50 | 82.25 | 35.80 |
| 50 | 358 | 30.94 | 29.17 |
| 70 | 943 | 11.50 | 9.78 |
| 80-90 | 9,419 | 7.83 | 9.77 |

#### Forward-selection step 1

| Candidate tried | Held-out error (%) | Reduction (percentage points) |
|---|---:|---:|
| speed_limit_class | 16.88 | -0.33 |
| road_class | 16.52 | 0.04 |
| context | 10.35 | 6.21 |
| link_indicator | 16.56 | -0.00 |
| lanes | 16.66 | -0.10 |
| one_way | 16.47 | 0.08 |
| dual_carriageway | 16.54 | 0.01 |
| intersection_spacing_log | 15.02 | 1.53 |
| intersection_density_400m | 9.79 | 6.76 |
| activity_density_400m_log | 13.24 | 3.31 |
| activity_density_4km_log | 14.14 | 2.42 |
| curvature | 15.92 | 0.64 |
| mean_grade | 16.41 | 0.14 |

Selected: `intersection_density_400m`.

#### Forward-selection step 2

| Candidate tried | Held-out error (%) | Reduction (percentage points) |
|---|---:|---:|
| speed_limit_class | 10.29 | -0.49 |
| road_class | 9.71 | 0.09 |
| context | 9.09 | 0.71 |
| link_indicator | 9.78 | 0.02 |
| lanes | 9.74 | 0.06 |
| one_way | 9.84 | -0.05 |
| dual_carriageway | 9.80 | -0.01 |
| intersection_spacing_log | 9.84 | -0.05 |
| activity_density_400m_log | 9.26 | 0.54 |
| activity_density_4km_log | 9.17 | 0.62 |
| curvature | 9.37 | 0.42 |
| mean_grade | 9.62 | 0.18 |

Selected: `context`.

#### Forward-selection step 3

| Candidate tried | Held-out error (%) | Reduction (percentage points) |
|---|---:|---:|
| speed_limit_class | 9.59 | -0.50 |
| road_class | 9.04 | 0.05 |
| link_indicator | 9.03 | 0.06 |
| lanes | 9.05 | 0.04 |
| one_way | 9.05 | 0.04 |
| dual_carriageway | 9.02 | 0.07 |
| intersection_spacing_log | 9.27 | -0.18 |
| activity_density_400m_log | 8.49 | 0.60 |
| activity_density_4km_log | 8.53 | 0.56 |
| curvature | 8.76 | 0.33 |
| mean_grade | 8.86 | 0.23 |

Selected: `activity_density_400m_log`.

#### Forward-selection step 4

| Candidate tried | Held-out error (%) | Reduction (percentage points) |
|---|---:|---:|
| speed_limit_class | 8.51 | -0.02 |
| road_class | 8.41 | 0.08 |
| link_indicator | 8.45 | 0.03 |
| lanes | 8.55 | -0.06 |
| one_way | 8.53 | -0.05 |
| dual_carriageway | 8.50 | -0.01 |
| intersection_spacing_log | 8.69 | -0.20 |
| activity_density_4km_log | 8.63 | -0.14 |
| curvature | 8.33 | 0.16 |
| mean_grade | 8.52 | -0.03 |

Stopped: best reduction below configured tolerance.

Final coefficients (standardized continuous predictors):

| Term | Level / baseline | Coefficient |
|---|---|---:|
| intercept | — | -0.151929 |
| intersection_density_400m | — | -0.0904898 |
| context | urban / baseline rural | -0.123007 |
| activity_density_400m_log | — | -0.0753912 |

### Group C

- Status: diagnostic_only; consistent segments: 2,786.
- Segments excluded by limit consistency: 91.
- Not fitted or borrowed: the matched observations are diagnostic only; configured speeds remain unchanged.

## Output

The segment Parquet contains one row per physical segment and actual measurement year, both available directional edge keys, measurement count, P15, median and P85 speeds, the modal radar limit and its measurement-level agreement share with the model limit. Tied modal limits use the lower value. It also retains class, context, length, model limit and cruising speed. Per-file matching checkpoints support resumption. Fit features, the restricted-grid-derived activity densities and aggregate coefficients are cached under `data/interim/speeds/`; no cell-level jobs values are written to this report.

## All car-edge features

Directed edges; fit definitions and centroid-based radii. Activity densities are residents plus jobs per km²; curvature is radians/km, spacing metres, grade absolute. Quantiles are min, P25, median, P75 and max. Counts below 50 are shown as <50. Activity reflects the available pilot grids, including their coverage limits.

| Group | Variable | Edges | Missing | Min | P25 | Median | P75 | Max |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| A | activity_density_400m | 3,604 | 0.0% | 0 | 0 | 2.07 | 689 | 9.1e+03 |
| A | activity_density_400m_log | 3,604 | 0.0% | 0 | 0 | 1.12 | 6.54 | 9.12 |
| A | activity_density_4km | 3,604 | 0.0% | 0 | 0 | 54.7 | 814 | 6.85e+03 |
| A | activity_density_4km_log | 3,604 | 0.0% | 0 | 0 | 4.02 | 6.7 | 8.83 |
| A | curvature | 3,604 | 0.0% | 0 | 0.00236 | 0.301 | 3 | 79.6 |
| A | dual_carriageway | 3,604 | 0.0% | 0 | 0 | 0 | 1 | 1 |
| A | intersection_density_400m | 3,604 | 0.0% | 0 | 9.95 | 37.8 | 85.5 | 436 |
| A | intersection_spacing_m | 3,604 | 56.1% | 3.17 | 92.6 | 310 | 575 | 1.04e+04 |
| A | lanes_missing | 3,604 | 0.0% | 0 | 0 | 0 | 0 | 1 |
| A | lanes_value | 3,604 | 20.5% | 1 | 1 | 2 | 2 | 19 |
| A | link_indicator | 3,604 | 0.0% | 0 | 0 | 0 | 1 | 1 |
| A | mean_grade | 3,604 | 0.0% | 2.47e-06 | 0.00255 | 0.00673 | 0.0148 | 0.23 |
| A | model_limit_kmh | 3,604 | 0.0% | 20 | 80 | 90 | 110 | 130 |
| A | one_way | 3,604 | 0.0% | 0 | 1 | 1 | 1 | 1 |
| A | untagged | 3,604 | 0.0% | 0 | 0 | 0 | 1 | 1 |
| A | urban | 3,604 | 0.0% | 0 | 1 | 1 | 1 | 1 |
| B | activity_density_400m | 534,916 | 0.0% | 0 | 0 | 0 | 57.1 | 3.42e+04 |
| B | activity_density_400m_log | 534,916 | 0.0% | 0 | 0 | 0 | 4.06 | 10.4 |
| B | activity_density_4km | 534,916 | 0.0% | 0 | 0 | 0 | 66.9 | 9.4e+03 |
| B | activity_density_4km_log | 534,916 | 0.0% | 0 | 0 | 0 | 4.22 | 9.15 |
| B | curvature | 534,916 | 0.0% | 0 | 0 | 1.25 | 4.11 | 512 |
| B | dual_carriageway | 534,916 | 0.0% | 0 | 0 | 0 | 0 | 1 |
| B | intersection_density_400m | 534,916 | 0.0% | 0 | 5.97 | 15.9 | 49.7 | 649 |
| B | intersection_spacing_m | 534,916 | 26.9% | 0.115 | 47.7 | 144 | 408 | 1.25e+04 |
| B | lanes_missing | 534,916 | 0.0% | 0 | 1 | 1 | 1 | 1 |
| B | lanes_value | 534,916 | 87.1% | 1 | 2 | 2 | 2 | 9 |
| B | link_indicator | 534,916 | 0.0% | 0 | 0 | 0 | 0 | 1 |
| B | mean_grade | 534,916 | 0.0% | 0 | 0.00398 | 0.011 | 0.0258 | 0.619 |
| B | model_limit_kmh | 534,916 | 0.0% | 10 | 50 | 80 | 80 | 110 |
| B | one_way | 534,916 | 0.0% | 0 | 0 | 0 | 0 | 1 |
| B | untagged | 534,916 | 0.0% | 0 | 1 | 1 | 1 | 1 |
| B | urban | 534,916 | 0.0% | 0 | 0 | 0 | 1 | 1 |
| C | activity_density_400m | 623,125 | 0.0% | 0 | 0 | 0 | 1.13e+03 | 3.64e+04 |
| C | activity_density_400m_log | 623,125 | 0.0% | 0 | 0 | 0 | 7.03 | 10.5 |
| C | activity_density_4km | 623,125 | 0.0% | 0 | 0 | 0 | 358 | 9.45e+03 |
| C | activity_density_4km_log | 623,125 | 0.0% | 0 | 0 | 0 | 5.88 | 9.15 |
| C | curvature | 623,125 | 0.0% | 0 | 0 | 1.56 | 11.8 | 1.6e+03 |
| C | dual_carriageway | 623,125 | 0.0% | 0 | 0 | 0 | 0 | 1 |
| C | intersection_density_400m | 623,125 | 0.0% | 0 | 25.9 | 67.6 | 135 | 657 |
| C | intersection_spacing_m | 623,125 | 48.2% | 0.208 | 29.7 | 63.1 | 121 | 5.32e+03 |
| C | lanes_missing | 623,125 | 0.0% | 0 | 1 | 1 | 1 | 1 |
| C | lanes_value | 623,125 | 91.9% | 1 | 2 | 2 | 2 | 42 |
| C | link_indicator | 623,125 | 0.0% | 0 | 0 | 0 | 0 | 0 |
| C | mean_grade | 623,125 | 0.0% | 0 | 0.0033 | 0.00906 | 0.0229 | 0.547 |
| C | model_limit_kmh | 623,125 | 0.0% | 5 | 20 | 20 | 50 | 90 |
| C | one_way | 623,125 | 0.0% | 0 | 0 | 0 | 0 | 1 |
| C | untagged | 623,125 | 0.0% | 0 | 1 | 1 | 1 | 1 |
| C | urban | 623,125 | 0.0% | 0 | 0 | 1 | 1 | 1 |

| Group | Variable | Value | Edges |
|---|---|---|---:|
| A | road_class | motorway | 1,213 |
| A | road_class | motorway_link | 1,061 |
| A | road_class | trunk | 814 |
| A | road_class | trunk_link | 516 |
| B | road_class | primary | 39,224 |
| B | road_class | primary_link | 684 |
| B | road_class | secondary | 88,475 |
| B | road_class | secondary_link | 447 |
| B | road_class | tertiary | 144,278 |
| B | road_class | tertiary_link | 374 |
| B | road_class | unclassified | 261,434 |
| C | road_class | bridleway | <50 |
| C | road_class | cycleway | 192 |
| C | road_class | footway | 162 |
| C | road_class | living_street | 5,745 |
| C | road_class | path | 147 |
| C | road_class | pedestrian | 338 |
| C | road_class | residential | 287,737 |
| C | road_class | road | 110 |
| C | road_class | service | 327,460 |
| C | road_class | track | 1,224 |
| A | model_speed_limit_class | 110 | 614 |
| A | model_speed_limit_class | 130 | 889 |
| A | model_speed_limit_class | 50 | 251 |
| A | model_speed_limit_class | 70 | 248 |
| A | model_speed_limit_class | 80-90 | 1,571 |
| A | model_speed_limit_class | <=30 | <50 |
| B | model_speed_limit_class | 110 | 488 |
| B | model_speed_limit_class | 50 | 158,060 |
| B | model_speed_limit_class | 70 | 10,821 |
| B | model_speed_limit_class | 80-90 | 349,008 |
| B | model_speed_limit_class | <=30 | 16,268 |
| B | model_speed_limit_class | other | 271 |
| C | model_speed_limit_class | 50 | 256,261 |
| C | model_speed_limit_class | 70 | 310 |
| C | model_speed_limit_class | 80-90 | 464 |
| C | model_speed_limit_class | <=30 | 365,785 |
| C | model_speed_limit_class | other | 305 |
| A | context | rural | 862 |
| A | context | urban | 2,742 |
| B | context | rural | 367,060 |
| B | context | urban | 167,856 |
| C | context | rural | 211,216 |
| C | context | urban | 411,909 |

## Urban/rural context-rule comparison

The three cutoffs are fitted by maximum length-weighted agreement on directed car edges with urban/rural OSM context tags; tagged contexts are the in-sample labels. Rule (a) reuses the current road-density fit. Rule (b) uses the all-edge intersection-density feature. Rule (c) uses 200 m origin cells with `ind > 0`, joined by edge or corner contact; an edge is a member when its centroid falls in such a cell. Its threshold is the minimum contiguous area size. Radar-limit labels are on untagged matched segments; limits ≤50 km/h are urban, ≥70 km/h are rural, and other values are excluded. For mixed segment labels, the directed-edge score is the share of qualifying measurements that agree. Directed car-edge length weights all scores and context changes. Counts below 50 are shown as <50.

| Rule | Fitted threshold | Tagged agreement |
|---|---:|---:|
| a | 5.01214 km of road within 500 m | 88.3% |
| b | 45.757 intersections per km² within 400 m | 87.7% |
| c | 3.44 km² in the contiguous inhabited-cell area | 81.0% |

Length-weighted label agreement overall and by road class. The tile columns summarize per-10 km-tile agreements (P10, median, P90); tile identifiers are not published.

| Rule | Labels | Scope | Directed km | Edges | Agreement | Tile P10 | Tile median | Tile P90 | Tiles |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|
| a | OSM tags | All classes | 741.57 | 6,908 | 88.3% | 50.5% | 98.7% | 100.0% | 81 |
| a | OSM tags | primary | 228.25 | 1,569 | 85.0% | 58.7% | 98.7% | 100.0% | <50 |
| a | OSM tags | primary_link | 0.60 | <50 | 0.0% | 0.0% | 0.0% | 0.0% | <50 |
| a | OSM tags | residential | 77.75 | 1,334 | 88.5% | 28.3% | 100.0% | 100.0% | <50 |
| a | OSM tags | secondary | 238.38 | 2,179 | 90.7% | 33.2% | 100.0% | 100.0% | <50 |
| a | OSM tags | secondary_link | 0.20 | <50 | 100.0% | 100.0% | 100.0% | 100.0% | <50 |
| a | OSM tags | service | 2.10 | <50 | 100.0% | 100.0% | 100.0% | 100.0% | <50 |
| a | OSM tags | tertiary | 124.53 | 1,327 | 91.8% | 0.0% | 100.0% | 100.0% | <50 |
| a | OSM tags | tertiary_link | 0.12 | <50 | 100.0% | 100.0% | 100.0% | 100.0% | <50 |
| a | OSM tags | unclassified | 69.67 | 464 | 84.3% | 3.6% | 100.0% | 100.0% | <50 |
| b | OSM tags | All classes | 741.57 | 6,908 | 87.7% | 42.6% | 98.2% | 100.0% | 81 |
| b | OSM tags | primary | 228.25 | 1,569 | 86.6% | 60.8% | 99.6% | 100.0% | <50 |
| b | OSM tags | primary_link | 0.60 | <50 | 100.0% | 100.0% | 100.0% | 100.0% | <50 |
| b | OSM tags | residential | 77.75 | 1,334 | 87.1% | 52.9% | 100.0% | 100.0% | <50 |
| b | OSM tags | secondary | 238.38 | 2,179 | 88.4% | 13.5% | 100.0% | 100.0% | <50 |
| b | OSM tags | secondary_link | 0.20 | <50 | 100.0% | 100.0% | 100.0% | 100.0% | <50 |
| b | OSM tags | service | 2.10 | <50 | 86.2% | 20.0% | 100.0% | 100.0% | <50 |
| b | OSM tags | tertiary | 124.53 | 1,327 | 91.0% | 0.0% | 96.1% | 100.0% | <50 |
| b | OSM tags | tertiary_link | 0.12 | <50 | 100.0% | 100.0% | 100.0% | 100.0% | <50 |
| b | OSM tags | unclassified | 69.67 | 464 | 83.7% | 0.0% | 100.0% | 100.0% | <50 |
| c | OSM tags | All classes | 741.57 | 6,908 | 81.0% | 0.0% | 84.7% | 100.0% | 81 |
| c | OSM tags | primary | 228.25 | 1,569 | 88.7% | 0.0% | 99.1% | 100.0% | <50 |
| c | OSM tags | primary_link | 0.60 | <50 | 100.0% | 100.0% | 100.0% | 100.0% | <50 |
| c | OSM tags | residential | 77.75 | 1,334 | 48.3% | 0.0% | 0.0% | 100.0% | <50 |
| c | OSM tags | secondary | 238.38 | 2,179 | 82.3% | 0.0% | 81.7% | 100.0% | <50 |
| c | OSM tags | secondary_link | 0.20 | <50 | 17.8% | 10.0% | 50.0% | 90.0% | <50 |
| c | OSM tags | service | 2.10 | <50 | 72.3% | 16.4% | 81.9% | 96.4% | <50 |
| c | OSM tags | tertiary | 124.53 | 1,327 | 87.1% | 0.0% | 98.8% | 100.0% | <50 |
| c | OSM tags | tertiary_link | 0.12 | <50 | 100.0% | 100.0% | 100.0% | 100.0% | <50 |
| c | OSM tags | unclassified | 69.67 | 464 | 76.9% | 0.0% | 86.4% | 100.0% | <50 |
| a | Radar limits | All classes | 4230.23 | 19,027 | 75.2% | 52.1% | 84.1% | 100.0% | 111 |
| a | Radar limits | footway | 0.66 | <50 | 100.0% | 100.0% | 100.0% | 100.0% | <50 |
| a | Radar limits | living_street | 5.73 | 50 | 39.2% | 0.0% | 0.0% | 61.6% | <50 |
| a | Radar limits | motorway_link | 20.16 | 63 | 4.0% | 0.0% | 0.0% | 10.6% | <50 |
| a | Radar limits | primary | 584.92 | 3,104 | 76.5% | 0.0% | 74.5% | 100.0% | 55 |
| a | Radar limits | primary_link | 3.72 | <50 | 20.7% | 0.0% | 7.5% | 100.0% | <50 |
| a | Radar limits | residential | 400.78 | 2,433 | 39.0% | 0.0% | 44.1% | 100.0% | 87 |
| a | Radar limits | secondary | 1187.09 | 5,379 | 80.7% | 22.9% | 91.2% | 100.0% | 93 |
| a | Radar limits | secondary_link | 0.42 | <50 | 27.3% | 0.0% | 100.0% | 100.0% | <50 |
| a | Radar limits | service | 325.38 | 2,396 | 60.7% | 20.4% | 69.4% | 100.0% | 88 |
| a | Radar limits | tertiary | 641.35 | 2,460 | 83.4% | 47.4% | 89.2% | 100.0% | 85 |
| a | Radar limits | tertiary_link | 0.98 | <50 | 47.9% | 0.0% | 0.0% | 83.4% | <50 |
| a | Radar limits | track | 3.77 | <50 | 68.5% | 0.0% | 50.0% | 100.0% | <50 |
| a | Radar limits | trunk | 0.04 | <50 | 0.0% | 0.0% | 0.0% | 0.0% | <50 |
| a | Radar limits | trunk_link | 10.21 | <50 | 9.8% | 0.0% | 0.0% | 27.9% | <50 |
| a | Radar limits | unclassified | 1045.00 | 3,037 | 83.9% | 60.3% | 90.8% | 100.0% | 96 |
| b | Radar limits | All classes | 4230.23 | 19,027 | 82.5% | 63.6% | 90.2% | 100.0% | 111 |
| b | Radar limits | footway | 0.66 | <50 | 100.0% | 100.0% | 100.0% | 100.0% | <50 |
| b | Radar limits | living_street | 5.73 | 50 | 45.5% | 0.0% | 32.5% | 100.0% | <50 |
| b | Radar limits | motorway_link | 20.16 | 63 | 41.4% | 0.0% | 40.8% | 100.0% | <50 |
| b | Radar limits | primary | 584.92 | 3,104 | 84.9% | 8.1% | 87.6% | 100.0% | 55 |
| b | Radar limits | primary_link | 3.72 | <50 | 31.1% | 0.0% | 0.0% | 100.0% | <50 |
| b | Radar limits | residential | 400.78 | 2,433 | 53.1% | 10.9% | 59.4% | 100.0% | 87 |
| b | Radar limits | secondary | 1187.09 | 5,379 | 85.4% | 43.9% | 92.8% | 100.0% | 93 |
| b | Radar limits | secondary_link | 0.42 | <50 | 27.3% | 0.0% | 100.0% | 100.0% | <50 |
| b | Radar limits | service | 325.38 | 2,396 | 67.9% | 26.5% | 78.9% | 100.0% | 88 |
| b | Radar limits | tertiary | 641.35 | 2,460 | 87.8% | 58.0% | 94.4% | 100.0% | 85 |
| b | Radar limits | tertiary_link | 0.98 | <50 | 56.3% | 0.0% | 58.5% | 100.0% | <50 |
| b | Radar limits | track | 3.77 | <50 | 90.6% | 30.0% | 100.0% | 100.0% | <50 |
| b | Radar limits | trunk | 0.04 | <50 | 0.0% | 0.0% | 0.0% | 0.0% | <50 |
| b | Radar limits | trunk_link | 10.21 | <50 | 36.7% | 0.0% | 46.4% | 71.5% | <50 |
| b | Radar limits | unclassified | 1045.00 | 3,037 | 92.0% | 74.4% | 98.3% | 100.0% | 96 |
| c | Radar limits | All classes | 4230.23 | 19,027 | 64.8% | 33.7% | 72.3% | 100.0% | 111 |
| c | Radar limits | footway | 0.66 | <50 | 100.0% | 100.0% | 100.0% | 100.0% | <50 |
| c | Radar limits | living_street | 5.73 | 50 | 12.0% | 0.0% | 0.0% | 20.0% | <50 |
| c | Radar limits | motorway_link | 20.16 | 63 | 70.0% | 12.5% | 100.0% | 100.0% | <50 |
| c | Radar limits | primary | 584.92 | 3,104 | 59.9% | 5.8% | 58.7% | 99.5% | 55 |
| c | Radar limits | primary_link | 3.72 | <50 | 25.7% | 0.0% | 0.0% | 100.0% | <50 |
| c | Radar limits | residential | 400.78 | 2,433 | 28.9% | 0.0% | 34.7% | 100.0% | 87 |
| c | Radar limits | secondary | 1187.09 | 5,379 | 75.7% | 7.6% | 91.9% | 100.0% | 93 |
| c | Radar limits | secondary_link | 0.42 | <50 | 11.0% | 0.0% | 0.0% | 100.0% | <50 |
| c | Radar limits | service | 325.38 | 2,396 | 60.0% | 4.2% | 61.9% | 100.0% | 88 |
| c | Radar limits | tertiary | 641.35 | 2,460 | 69.5% | 30.0% | 81.6% | 100.0% | 85 |
| c | Radar limits | tertiary_link | 0.98 | <50 | 43.7% | 0.0% | 44.6% | 100.0% | <50 |
| c | Radar limits | track | 3.77 | <50 | 68.5% | 0.0% | 50.0% | 100.0% | <50 |
| c | Radar limits | trunk | 0.04 | <50 | 0.0% | 0.0% | 0.0% | 0.0% | <50 |
| c | Radar limits | trunk_link | 10.21 | <50 | 68.6% | 23.1% | 89.4% | 100.0% | <50 |
| c | Radar limits | unclassified | 1045.00 | 3,037 | 67.7% | 34.4% | 80.3% | 100.0% | 96 |

Context changes apply only where no OSM context tag overrides the fallback rule. They are directed car-edge length; the road-density radius is 500 m and the intersection density radius is 400 m.

| Alternative vs (a) | Changed km | Rural to urban (km) | Urban to rural (km) |
|---|---:|---:|---:|
| b | 10380.39 | 1382.66 | 8997.73 |
| c | 31261.46 | 7883.32 | 23378.13 |

This comparison is diagnostic only; the existing road-density context rule remains in use.
