# Radar-car speeds: pilot network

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

### Fit comparison with the previous run

The previous fit is retained here for comparison.

| Context rule | Group | Selected variables | Coefficients | Held-out error (%) | Model-limit error (%) |
|---|---|---|---|---:|---:|
| Previous | A | intercept only | intercept=0.00490226 | 5.30 | 5.52 |
| Previous | B | intersection_density_400m, activity_density_4km_log | intercept=-0.184677; intersection_density_400m=-0.165107; activity_density_4km_log=-0.0291968 | 9.17 | 9.59 |
| Previous | C | diagnostic only | — | n/a | n/a |
| Current | A | intercept only | intercept=0.00490226 | 5.30 | 5.52 |
| Current | B | intersection_density_400m, activity_density_4km_log | intercept=-0.184677; intersection_density_400m=-0.165107; activity_density_4km_log=-0.0291968 | 9.17 | 9.59 |
| Current | C | diagnostic only | — | n/a | n/a |

#### Single Group B model-limit error by context

| Context | Previous (%) | Current (%) |
|---|---:|---:|
| rural | 7.99 | 7.99 |
| urban | 30.66 | 30.66 |


## Free-flow speed fit

The 2021, 2023 and 2024 off-peak radar observations are pooled by physical segment. The target is the segment median speed; weighted least squares fits log(observed speed / modal recorded limit) on segments whose modal limit covers at least the configured share of measurements. Validation uses the recorded limit and its class; network predictions use the model limit and its class. Validation holds out whole spatial tiles; the reported error is the measurement-weighted median absolute relative speed error. The fitted factors apply to car cruising speeds; control delays are unchanged. Mean grade uses its absolute value because the radar records do not identify travel direction. Dual carriageways are identified from nearby oppositely directed one-way segments; the configured matching radius remains provisional.

Road-class groups: A: motorway, motorway_link, trunk, trunk_link; B: primary, primary_link, secondary, secondary_link, tertiary, tertiary_link, unclassified; C: residential, living_street, service, track, road, busway, pedestrian, path, footway, cycleway. A and both B regimes use factor 1 below the training minimum; no model is borrowed. Group C is diagnostic only and keeps configured speeds until survey-based calibration.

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
- Model-limit held-out error (within training group): 5.52%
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
- Model-limit held-out error (within training group): 9.59%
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

### Group B50

- Status: fitted; training segments: 358.
- Segments excluded by limit consistency: 237.
- 10 km tiles: 62
- Intercept-only held-out error: 11.56%
- Final held-out error: 7.51%
- Model-limit held-out error (within training group): 13.81%
- Selected features: activity_density_400m_log, road_class, intersection_density_400m

#### Held-out error by road class

| Category | Segments | Recorded limit (%) | Model limit (%) |
|---|---:|---:|---:|
| primary | 119 | 5.46 | 8.55 |
| secondary | 136 | 8.58 | 13.46 |
| tertiary | 60 | 20.52 | 43.02 |
| unclassified | <50 | 16.94 | 52.89 |

#### Held-out error by context

| Category | Segments | Recorded limit (%) | Model limit (%) |
|---|---:|---:|---:|
| rural | 202 | 7.42 | 28.49 |
| urban | 156 | 9.87 | 10.74 |

#### Held-out error by speed limit class

| Category | Segments | Recorded limit (%) | Model limit (%) |
|---|---:|---:|---:|
| 50 | 358 | 7.51 | 13.81 |

#### Forward-selection step 1

| Candidate tried | Held-out error (%) | Reduction (percentage points) |
|---|---:|---:|
| speed_limit_class | n/a | n/a |
| road_class | 11.24 | 0.32 |
| context | 10.25 | 1.31 |
| link_indicator | n/a | n/a |
| lanes | 12.31 | -0.74 |
| one_way | 11.36 | 0.21 |
| dual_carriageway | 11.33 | 0.24 |
| intersection_spacing_log | 10.74 | 0.83 |
| intersection_density_400m | 9.70 | 1.86 |
| activity_density_400m_log | 9.19 | 2.38 |
| activity_density_4km_log | 12.12 | -0.56 |
| curvature | 12.02 | -0.46 |
| mean_grade | 11.06 | 0.51 |

Selected: `activity_density_400m_log`.

#### Forward-selection step 2

| Candidate tried | Held-out error (%) | Reduction (percentage points) |
|---|---:|---:|
| speed_limit_class | n/a | n/a |
| road_class | 8.14 | 1.05 |
| context | 8.58 | 0.61 |
| link_indicator | n/a | n/a |
| lanes | 9.70 | -0.51 |
| one_way | 9.15 | 0.04 |
| dual_carriageway | 9.14 | 0.05 |
| intersection_spacing_log | 8.30 | 0.89 |
| intersection_density_400m | 9.14 | 0.04 |
| activity_density_4km_log | 8.68 | 0.50 |
| curvature | 9.19 | -0.00 |
| mean_grade | 9.44 | -0.25 |

Selected: `road_class`.

#### Forward-selection step 3

| Candidate tried | Held-out error (%) | Reduction (percentage points) |
|---|---:|---:|
| speed_limit_class | n/a | n/a |
| context | 7.65 | 0.49 |
| link_indicator | n/a | n/a |
| lanes | 8.48 | -0.34 |
| one_way | 8.05 | 0.08 |
| dual_carriageway | 7.99 | 0.15 |
| intersection_spacing_log | 7.60 | 0.53 |
| intersection_density_400m | 7.51 | 0.63 |
| activity_density_4km_log | 7.86 | 0.27 |
| curvature | 8.37 | -0.24 |
| mean_grade | 8.50 | -0.36 |

Selected: `intersection_density_400m`.

#### Forward-selection step 4

| Candidate tried | Held-out error (%) | Reduction (percentage points) |
|---|---:|---:|
| speed_limit_class | n/a | n/a |
| context | 8.82 | -1.31 |
| link_indicator | n/a | n/a |
| lanes | 7.89 | -0.38 |
| one_way | 7.81 | -0.30 |
| dual_carriageway | 7.38 | 0.13 |
| intersection_spacing_log | 7.79 | -0.28 |
| activity_density_4km_log | 7.49 | 0.02 |
| curvature | 8.20 | -0.69 |
| mean_grade | 8.32 | -0.81 |

Stopped: best reduction below configured tolerance.

Final coefficients (standardized continuous predictors):

| Term | Level / baseline | Coefficient |
|---|---|---:|
| intercept | — | 0.064839 |
| activity_density_400m_log | — | -0.0801735 |
| road_class | secondary / baseline primary | 0.0207067 |
| road_class | tertiary / baseline primary | -0.113258 |
| road_class | unclassified / baseline primary | -0.107824 |
| intersection_density_400m | — | -0.0124821 |

### Group B70+

- Status: fitted; training segments: 10,517.
- Segments excluded by limit consistency: 929.
- 10 km tiles: 112
- Intercept-only held-out error: 16.74%
- Final held-out error: 9.19%
- Model-limit held-out error (within training group): 9.60%
- Selected features: intersection_density_400m, activity_density_4km_log

#### Held-out error by road class

| Category | Segments | Recorded limit (%) | Model limit (%) |
|---|---:|---:|---:|
| primary | 3,176 | 9.52 | 9.82 |
| primary_link | <50 | 21.02 | 49.75 |
| secondary | 4,149 | 8.21 | 8.78 |
| secondary_link | <50 | 59.06 | 44.15 |
| tertiary | 1,627 | 12.14 | 13.64 |
| tertiary_link | <50 | 19.50 | 19.50 |
| unclassified | 1,516 | 10.43 | 10.16 |

#### Held-out error by context

| Category | Segments | Recorded limit (%) | Model limit (%) |
|---|---:|---:|---:|
| rural | 7,091 | 8.13 | 8.00 |
| urban | 3,426 | 19.32 | 31.20 |

#### Held-out error by speed limit class

| Category | Segments | Recorded limit (%) | Model limit (%) |
|---|---:|---:|---:|
| 110 | 108 | 13.82 | 30.29 |
| 130 | <50 | 90.14 | 37.81 |
| 70 | 943 | 11.18 | 9.17 |
| 80-90 | 9,419 | 8.89 | 9.60 |

#### Forward-selection step 1

| Candidate tried | Held-out error (%) | Reduction (percentage points) |
|---|---:|---:|
| speed_limit_class | 16.88 | -0.14 |
| road_class | 16.59 | 0.15 |
| context | 11.11 | 5.63 |
| link_indicator | 16.74 | -0.00 |
| lanes | 16.83 | -0.09 |
| one_way | 16.50 | 0.24 |
| dual_carriageway | 16.45 | 0.29 |
| intersection_spacing_log | 15.10 | 1.64 |
| intersection_density_400m | 9.80 | 6.94 |
| activity_density_400m_log | 13.33 | 3.41 |
| activity_density_4km_log | 14.21 | 2.53 |
| curvature | 16.03 | 0.71 |
| mean_grade | 16.55 | 0.19 |

Selected: `intersection_density_400m`.

#### Forward-selection step 2

| Candidate tried | Held-out error (%) | Reduction (percentage points) |
|---|---:|---:|
| speed_limit_class | 10.20 | -0.40 |
| road_class | 9.72 | 0.08 |
| context | 9.66 | 0.15 |
| link_indicator | 9.81 | -0.00 |
| lanes | 9.76 | 0.04 |
| one_way | 9.83 | -0.02 |
| dual_carriageway | 9.83 | -0.03 |
| intersection_spacing_log | 9.81 | -0.00 |
| activity_density_400m_log | 9.22 | 0.59 |
| activity_density_4km_log | 9.19 | 0.62 |
| curvature | 9.44 | 0.36 |
| mean_grade | 9.60 | 0.20 |

Selected: `activity_density_4km_log`.

#### Forward-selection step 3

| Candidate tried | Held-out error (%) | Reduction (percentage points) |
|---|---:|---:|
| speed_limit_class | 9.30 | -0.11 |
| road_class | 9.04 | 0.15 |
| context | 8.88 | 0.31 |
| link_indicator | 9.17 | 0.02 |
| lanes | 9.26 | -0.07 |
| one_way | 9.20 | -0.01 |
| dual_carriageway | 9.19 | -0.00 |
| intersection_spacing_log | 9.54 | -0.35 |
| activity_density_400m_log | 9.33 | -0.14 |
| curvature | 8.87 | 0.32 |
| mean_grade | 9.11 | 0.08 |

Stopped: best reduction below configured tolerance.

Final coefficients (standardized continuous predictors):

| Term | Level / baseline | Coefficient |
|---|---|---:|
| intercept | — | -0.187322 |
| intersection_density_400m | — | -0.167979 |
| activity_density_4km_log | — | -0.0295894 |

### Group C

- Status: diagnostic_only; consistent segments: 2,786.
- Segments excluded by limit consistency: 91.
- Not fitted or borrowed: the matched observations are diagnostic only; configured speeds remain unchanged.

### Group B regimes versus single model

B50 uses recorded limits below 70 km/h; B70+ uses limits at or above it. At prediction the model limit selects the regime. Recorded-limit errors use the recorded regime; model-limit errors route by model limit, training on the recorded regime. Both models use identical held-out tile folds.

| Limit | Regime | Dimension | Category | Segments | Single B (%) | Regime (%) |
|---|---|---|---|---:|---:|---:|
| recorded | B50 | overall | all | 358 | 26.44 | 7.51 |
| recorded | B50 | road_class | primary | 119 | 25.09 | 5.46 |
| recorded | B50 | road_class | secondary | 136 | 28.16 | 8.58 |
| recorded | B50 | road_class | tertiary | 60 | 25.59 | 20.52 |
| recorded | B50 | road_class | unclassified | <50 | 21.39 | 16.94 |
| recorded | B50 | context | rural | 202 | 23.97 | 7.42 |
| recorded | B50 | context | urban | 156 | 38.45 | 9.87 |
| recorded | B70+ | overall | all | 10,517 | 9.07 | 9.19 |
| recorded | B70+ | road_class | primary | 3,176 | 9.35 | 9.52 |
| recorded | B70+ | road_class | primary_link | <50 | 20.51 | 21.02 |
| recorded | B70+ | road_class | secondary | 4,149 | 8.21 | 8.21 |
| recorded | B70+ | road_class | secondary_link | <50 | 59.53 | 59.06 |
| recorded | B70+ | road_class | tertiary | 1,627 | 12.09 | 12.14 |
| recorded | B70+ | road_class | tertiary_link | <50 | 19.66 | 19.50 |
| recorded | B70+ | road_class | unclassified | 1,516 | 10.27 | 10.43 |
| recorded | B70+ | context | rural | 7,091 | 8.04 | 8.13 |
| recorded | B70+ | context | urban | 3,426 | 19.06 | 19.32 |
| model | B50 | overall | all | 3,940 | 31.70 | 15.99 |
| model | B50 | road_class | primary | 1,270 | 32.90 | 15.36 |
| model | B50 | road_class | primary_link | <50 | 69.88 | 37.06 |
| model | B50 | road_class | secondary | 1,769 | 29.39 | 15.27 |
| model | B50 | road_class | secondary_link | <50 | 43.72 | 14.39 |
| model | B50 | road_class | tertiary | 627 | 36.93 | 19.28 |
| model | B50 | road_class | tertiary_link | <50 | 58.08 | 36.17 |
| model | B50 | road_class | unclassified | 246 | 41.78 | 29.27 |
| model | B50 | context | rural | 615 | 29.16 | 13.77 |
| model | B50 | context | urban | 3,325 | 32.76 | 16.71 |
| model | B70+ | overall | all | 6,935 | 7.77 | 7.82 |
| model | B70+ | road_class | primary | 2,025 | 8.06 | 8.12 |
| model | B70+ | road_class | primary_link | <50 | 20.51 | 21.02 |
| model | B70+ | road_class | secondary | 2,516 | 7.28 | 7.28 |
| model | B70+ | road_class | secondary_link | <50 | 59.53 | 59.06 |
| model | B70+ | road_class | tertiary | 1,060 | 9.68 | 9.90 |
| model | B70+ | road_class | tertiary_link | <50 | 16.92 | 17.13 |
| model | B70+ | road_class | unclassified | 1,313 | 8.93 | 9.18 |
| model | B70+ | context | rural | 6,678 | 7.59 | 7.68 |
| model | B70+ | context | urban | 257 | 18.50 | 18.78 |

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
| A | urban | 3,604 | 0.0% | 0 | 0 | 0 | 1 | 1 |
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
| A | model_speed_limit_class | 110 | 615 |
| A | model_speed_limit_class | 130 | 889 |
| A | model_speed_limit_class | 50 | 251 |
| A | model_speed_limit_class | 70 | 248 |
| A | model_speed_limit_class | 80-90 | 1,570 |
| A | model_speed_limit_class | <=30 | <50 |
| B | model_speed_limit_class | 110 | 597 |
| B | model_speed_limit_class | 50 | 140,697 |
| B | model_speed_limit_class | 70 | 10,821 |
| B | model_speed_limit_class | 80-90 | 366,262 |
| B | model_speed_limit_class | <=30 | 16,268 |
| B | model_speed_limit_class | other | 271 |
| C | model_speed_limit_class | 50 | 256,255 |
| C | model_speed_limit_class | 70 | 310 |
| C | model_speed_limit_class | 80-90 | 470 |
| C | model_speed_limit_class | <=30 | 365,785 |
| C | model_speed_limit_class | other | 305 |
| A | context | rural | 2,029 |
| A | context | urban | 1,575 |
| B | context | rural | 389,813 |
| B | context | urban | 145,103 |
| C | context | rural | 234,737 |
| C | context | urban | 388,388 |
