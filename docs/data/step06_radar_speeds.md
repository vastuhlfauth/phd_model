# Radar-car speeds: pilot network

> The fit results below describe the previous single Group B model. The
> approved two-regime refit has not been run; regenerate this report with
> `python -m mobgrid.osm.radar_speeds --state 2021`. The edge fingerprint
> changed since matching, so the prior match checkpoints cannot be reused.

Sections 8.1 and 12. Radar observations mix directions and vehicle types; the technical margin is unspecified and matching does not prove road identity.
Positions assume WGS84; matching distances use EPSG:3035. The network includes its halo and all measurement years use the requested pilot state.
Weekday peaks excluded: 07:00–09:30, 16:30–19:00, start inclusive and end exclusive; weekends retained. Peak periods are provisional.
Length counts each complete matched physical segment once. Medians and limit agreement are measurement-weighted; cruising speed is limit × realism factor, excluding control delays.
Counts below 50 are shown as <50.

| Class | Context | Segments | km | Measurements | Median measured (km/h) | Median cruising (km/h) | Limit agreement |
|---|---|---:|---:|---:|---:|---:|---:|
| footway | rural | <50 | 0.33 | <50 | 57.0 | 20.0 | 0.0% |
| living_street | rural | <50 | 1.30 | <50 | 63.0 | 20.0 | 0.0% |
| living_street | urban | <50 | 2.07 | 59 | 44.0 | 20.0 | 0.0% |
| motorway | rural | 226 | 298.75 | 1,405 | 127.0 | 130.0 | 78.9% |
| motorway | urban | 144 | 74.45 | 508 | 111.0 | 90.0 | 76.8% |
| motorway_link | rural | <50 | 11.57 | 124 | 67.0 | 80.0 | 65.3% |
| motorway_link | urban | 105 | 32.20 | 290 | 89.0 | 70.0 | 18.3% |
| primary | rural | 2,385 | 561.04 | 237,303 | 75.0 | 80.0 | 75.7% |
| primary | urban | 1,272 | 127.47 | 37,471 | 61.0 | 70.0 | 39.4% |
| primary_link | rural | <50 | 2.60 | 179 | 77.0 | 80.0 | 54.2% |
| primary_link | urban | <50 | 3.44 | 313 | 73.0 | 50.0 | 21.4% |
| residential | rural | 542 | 118.57 | 1,333 | 65.0 | 50.0 | 4.7% |
| residential | urban | 1,023 | 123.29 | 2,448 | 54.0 | 50.0 | 6.7% |
| secondary | rural | 2,975 | 787.08 | 183,926 | 77.0 | 80.0 | 77.1% |
| secondary | urban | 1,887 | 158.34 | 22,817 | 47.0 | 50.0 | 19.2% |
| secondary_link | rural | <50 | 0.11 | <50 | 60.0 | 80.0 | 100.0% |
| secondary_link | urban | <50 | 0.17 | <50 | 47.0 | 50.0 | 0.0% |
| service | rural | 621 | 114.44 | 1,340 | 73.5 | 20.0 | 0.7% |
| service | urban | 652 | 57.67 | 1,272 | 57.0 | 20.0 | 0.0% |
| tertiary | rural | 1,197 | 342.61 | 23,819 | 69.0 | 80.0 | 71.6% |
| tertiary | urban | 627 | 56.37 | 4,625 | 48.0 | 50.0 | 11.6% |
| tertiary_link | rural | <50 | 0.50 | <50 | 57.0 | 80.0 | 56.5% |
| tertiary_link | urban | <50 | 0.13 | <50 | 77.5 | 50.0 | 0.0% |
| track | rural | <50 | 1.71 | <50 | 62.0 | 20.0 | 0.0% |
| track | urban | <50 | 0.18 | <50 | 35.5 | 20.0 | 0.0% |
| trunk | rural | 105 | 100.26 | 4,272 | 82.0 | 80.0 | 83.9% |
| trunk | urban | 65 | 26.86 | 612 | 82.5 | 80.0 | 47.9% |
| trunk_link | rural | <50 | 5.22 | 78 | 84.0 | 80.0 | 62.8% |
| trunk_link | urban | <50 | 8.06 | 128 | 80.0 | 80.0 | 48.4% |
| unclassified | rural | 1,423 | 521.20 | 5,340 | 72.0 | 80.0 | 76.6% |
| unclassified | urban | 224 | 30.24 | 545 | 52.0 | 50.0 | 2.6% |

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
| living_street | rural | <50 | 0.0% | 6.7% | 93.3% | 0.0% | 0.0% | 0.0% |
| living_street | urban | <50 | 0.0% | 0.0% | 100.0% | 0.0% | 0.0% | 0.0% |
| motorway_link | rural | 107 | 0.0% | 0.0% | 70.1% | 3.7% | 0.0% | 26.2% |
| motorway_link | urban | 98 | 1.0% | 1.0% | 9.2% | 24.5% | 5.1% | 59.2% |
| primary | rural | 103,549 | 1.1% | 9.8% | 88.0% | 1.1% | 0.0% | 0.0% |
| primary | urban | 10,622 | 3.1% | 16.9% | 78.8% | 1.2% | 0.0% | 0.0% |
| primary_link | rural | 99 | 0.0% | 0.0% | 98.0% | 0.0% | 0.0% | 2.0% |
| primary_link | urban | 234 | 0.0% | 0.0% | 99.1% | 0.0% | 0.9% | 0.0% |
| residential | rural | 1,221 | 4.6% | 19.2% | 74.9% | 1.1% | 0.2% | 0.1% |
| residential | urban | 1,882 | 8.0% | 9.9% | 78.2% | 3.7% | 0.1% | 0.2% |
| secondary | rural | 88,399 | 1.1% | 10.3% | 88.1% | 0.5% | 0.1% | 0.0% |
| secondary | urban | 10,022 | 4.0% | 1.2% | 87.2% | 7.0% | 0.5% | 0.1% |
| secondary_link | rural | <50 | 0.0% | 0.0% | 100.0% | 0.0% | 0.0% | 0.0% |
| secondary_link | urban | <50 | 0.0% | 66.7% | 33.3% | 0.0% | 0.0% | 0.0% |
| service | rural | 1,319 | 2.1% | 14.4% | 82.1% | 0.5% | 0.8% | 0.1% |
| service | urban | 1,203 | 4.4% | 15.7% | 76.6% | 2.1% | 0.7% | 0.5% |
| tertiary | rural | 16,452 | 1.8% | 23.4% | 74.5% | 0.2% | 0.0% | 0.0% |
| tertiary | urban | 2,289 | 3.9% | 9.0% | 83.9% | 2.5% | 0.5% | 0.2% |
| tertiary_link | rural | <50 | 26.1% | 17.4% | 56.5% | 0.0% | 0.0% | 0.0% |
| tertiary_link | urban | <50 | 0.0% | 0.0% | 83.3% | 16.7% | 0.0% | 0.0% |
| track | rural | <50 | 0.0% | 0.0% | 100.0% | 0.0% | 0.0% | 0.0% |
| track | urban | <50 | 0.0% | 0.0% | 100.0% | 0.0% | 0.0% | 0.0% |
| trunk | urban | <50 | 0.0% | 22.2% | 77.8% | 0.0% | 0.0% | 0.0% |
| trunk_link | rural | 71 | 0.0% | 2.8% | 67.6% | 1.4% | 23.9% | 4.2% |
| trunk_link | urban | 111 | 0.0% | 7.2% | 55.9% | 18.9% | 16.2% | 1.8% |
| unclassified | rural | 5,112 | 1.9% | 17.9% | 78.4% | 0.9% | 0.5% | 0.4% |
| unclassified | urban | 512 | 2.3% | 11.3% | 80.7% | 4.7% | 0.8% | 0.2% |


## Untagged urban trunk defaults

The existing 90 km/h trunk and 80 km/h trunk-link defaults are unchanged. Section 8.1 specifies a 50 km/h urban default except for motorways and their links; the untagged urban trunk length in this pilot is only 0.02 km.
Limit shares are fractions of matched measurements; other limits are included in the denominator.

| Class | km | Measurements | 50 km/h | 70 km/h | 90 km/h | 110 km/h |
|---|---:|---:|---:|---:|---:|---:|
| trunk | 0.02 | <50 | 0.0% | 22.2% | 0.0% | 0.0% |
| trunk_link | 6.46 | 111 | 0.0% | 7.2% | 18.9% | 16.2% |

### Fit comparison with the previous road-density context

The previous fit is retained here for comparison; only the cost-derived urban/context values were refreshed; other predictors were retained. Coefficients remain report-only.

| Context rule | Group | Selected variables | Coefficients | Held-out error (%) | Model-limit error (%) |
|---|---|---|---|---:|---:|
| Previous road-density | A | intercept only | intercept=0.00490226 | 5.30 | 5.52 |
| Previous road-density | B | intersection_density_400m, context, activity_density_400m_log | intercept=-0.151929; intersection_density_400m=-0.0904898; context[urban; baseline rural]=-0.123007; activity_density_400m_log=-0.0753912 | 8.49 | 9.94 |
| Previous road-density | C | diagnostic only | — | n/a | n/a |
| Refreshed intersection-density | A | intercept only | intercept=0.00490226 | 5.30 | 5.52 |
| Refreshed intersection-density | B | intersection_density_400m, activity_density_4km_log | intercept=-0.184677; intersection_density_400m=-0.165107; activity_density_4km_log=-0.0291968 | 9.17 | 9.59 |
| Refreshed intersection-density | C | diagnostic only | — | n/a | n/a |

#### Group B model-limit error by context

| Context | Previous road-density (%) | Refreshed intersection-density (%) |
|---|---:|---:|
| rural | 7.04 | 7.99 |
| urban | 32.90 | 30.66 |


## Free-flow speed fit

The 2021, 2023 and 2024 off-peak radar observations are pooled by physical segment. The target is the segment median speed; weighted least squares fits log(observed speed / modal recorded limit) on segments whose modal limit covers at least the configured share of measurements. Validation uses the recorded limit and its class; network predictions use the model limit and its class. Validation holds out whole spatial tiles; the reported error is the measurement-weighted median absolute relative speed error. Coefficients are report-only; configured car defaults and realism factors are unchanged. Mean grade uses its absolute value because the radar records do not identify travel direction. Dual carriageways are identified from nearby oppositely directed one-way segments; the configured matching radius remains provisional.

Road-class groups: A: motorway, motorway_link, trunk, trunk_link; B: primary, primary_link, secondary, secondary_link, tertiary, tertiary_link, unclassified; C: residential, living_street, service, track, road, busway, pedestrian, path, footway, cycleway. Only Group A can fall back to Group B below the training minimum. Group C is diagnostic only and keeps configured speeds until survey-based calibration.

Validation: 5-fold, 10 km tile groups; measurement weights capped at 50; stop forward selection below 0.50 percentage-point improvement.
Minimum modal recorded-limit share: 80%.

### Segments excluded by recorded-limit consistency

| Group | Class | Context | Segments | Measurements |
|---|---|---|---:|---:|
| A | motorway | rural | <50 | 236 |
| A | motorway | urban | <50 | 105 |
| A | motorway_link | rural | <50 | <50 |
| A | motorway_link | urban | <50 | 69 |
| A | trunk | rural | <50 | 949 |
| A | trunk | urban | <50 | 271 |
| A | trunk_link | rural | <50 | <50 |
| A | trunk_link | urban | <50 | <50 |
| B | primary | rural | 230 | 14,833 |
| B | primary | urban | 132 | 3,044 |
| B | primary_link | rural | <50 | <50 |
| B | secondary | rural | 311 | 12,997 |
| B | secondary | urban | 266 | 2,975 |
| B | tertiary | rural | 91 | 3,190 |
| B | tertiary | urban | <50 | 552 |
| B | tertiary_link | rural | <50 | <50 |
| B | unclassified | rural | 75 | 536 |
| B | unclassified | urban | <50 | 79 |
| C | residential | rural | <50 | 94 |
| C | residential | urban | <50 | 403 |
| C | service | rural | <50 | 90 |
| C | service | urban | <50 | 114 |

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
| rural | 328 | 3.81 | 3.97 |
| urban | 292 | 18.12 | 15.83 |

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
| context | 5.71 | -0.41 |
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
- Final held-out error: 9.17%
- Model-limit held-out error: 9.59%
- Selected features: intersection_density_400m, activity_density_4km_log

#### Held-out error by road class

| Category | Segments | Recorded limit (%) | Model limit (%) |
|---|---:|---:|---:|
| primary | 3,295 | 9.47 | 9.72 |
| primary_link | <50 | 20.51 | 49.44 |
| secondary | 4,285 | 8.28 | 8.82 |
| secondary_link | <50 | 59.53 | 43.72 |
| tertiary | 1,687 | 12.21 | 13.66 |
| tertiary_link | <50 | 19.66 | 19.66 |
| unclassified | 1,559 | 10.33 | 9.95 |

#### Held-out error by context

| Category | Segments | Recorded limit (%) | Model limit (%) |
|---|---:|---:|---:|
| rural | 7,293 | 8.10 | 7.99 |
| urban | 3,582 | 19.41 | 30.66 |

#### Held-out error by speed limit class

| Category | Segments | Recorded limit (%) | Model limit (%) |
|---|---:|---:|---:|
| 110 | 108 | 13.34 | 29.73 |
| 130 | <50 | 91.13 | 38.52 |
| 50 | 358 | 26.44 | 25.09 |
| 70 | 943 | 10.92 | 9.29 |
| 80-90 | 9,419 | 8.86 | 9.51 |

#### Forward-selection step 1

| Candidate tried | Held-out error (%) | Reduction (percentage points) |
|---|---:|---:|
| speed_limit_class | 16.88 | -0.33 |
| road_class | 16.52 | 0.04 |
| context | 10.99 | 5.57 |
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
| context | 9.66 | 0.13 |
| link_indicator | 9.78 | 0.02 |
| lanes | 9.74 | 0.06 |
| one_way | 9.84 | -0.05 |
| dual_carriageway | 9.80 | -0.01 |
| intersection_spacing_log | 9.84 | -0.05 |
| activity_density_400m_log | 9.26 | 0.54 |
| activity_density_4km_log | 9.17 | 0.62 |
| curvature | 9.37 | 0.42 |
| mean_grade | 9.62 | 0.18 |

Selected: `activity_density_4km_log`.

#### Forward-selection step 3

| Candidate tried | Held-out error (%) | Reduction (percentage points) |
|---|---:|---:|
| speed_limit_class | 9.37 | -0.20 |
| road_class | 9.01 | 0.16 |
| context | 8.84 | 0.33 |
| link_indicator | 9.16 | 0.01 |
| lanes | 9.26 | -0.09 |
| one_way | 9.21 | -0.04 |
| dual_carriageway | 9.18 | -0.01 |
| intersection_spacing_log | 9.50 | -0.33 |
| activity_density_400m_log | 9.30 | -0.13 |
| curvature | 8.88 | 0.29 |
| mean_grade | 9.12 | 0.05 |

Stopped: best reduction below configured tolerance.

Final coefficients (standardized continuous predictors):

| Term | Level / baseline | Coefficient |
|---|---|---:|
| intercept | — | -0.184677 |
| intersection_density_400m | — | -0.165107 |
| activity_density_4km_log | — | -0.0291968 |

### Group C

- Status: diagnostic_only; consistent segments: 2,786.
- Segments excluded by limit consistency: 91.
- Not fitted or borrowed: the matched observations are diagnostic only; configured speeds remain unchanged.

## Output

The segment Parquet contains one row per physical segment and actual measurement year, both available directional edge keys, measurement count, P15, median and P85 speeds, the modal radar limit and its measurement-level agreement share with the model limit. Tied modal limits use the lower value. It also retains class, context, length, model limit and cruising speed. Per-file matching checkpoints support resumption. Fit features, the restricted-grid-derived activity densities and aggregate coefficients are cached under `data/interim/speeds/`; no cell-level jobs values are written to this report.
