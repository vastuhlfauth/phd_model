# Car trunk layer: Gironde and halo

- State / area: 2021 / pilot
- All lengths are directed kilometres; source-edge classes use the edge-geometry centroid cell.
- Node and link scopes use 1 km cell centres; cross-scope links are excluded from scope-specific link diagnostics.

## Directed kilometres by highway class

| Scope | Class | Car edges | Car km | Trunk edges | Trunk km | Local edges | Local km | Partition |
|---|---|---:|---:|---:|---:|---:|---:|---|
| Gironde | cycleway | 18 | 7.671 | 0 | 0.000 | 18 | 7.671 | PASS |
| Gironde | footway | 126 | 3.634 | 0 | 0.000 | 126 | 3.634 | PASS |
| Gironde | living_street | 3,238 | 220.384 | 0 | 0.000 | 3,238 | 220.384 | PASS |
| Gironde | motorway | 679 | 578.221 | 679 | 578.221 | 0 | 0.000 | PASS |
| Gironde | motorway_link | 714 | 136.211 | 714 | 136.211 | 0 | 0.000 | PASS |
| Gironde | path | 60 | 9.895 | 0 | 0.000 | 60 | 9.895 | PASS |
| Gironde | pedestrian | 265 | 11.751 | 0 | 0.000 | 265 | 11.751 | PASS |
| Gironde | primary | 13,515 | 1673.521 | 9 | 4.686 | 13,506 | 1668.835 | PASS |
| Gironde | primary_link | 241 | 17.495 | 2 | 0.145 | 239 | 17.349 | PASS |
| Gironde | residential | 132,285 | 11221.758 | 0 | 0.000 | 132,285 | 11221.758 | PASS |
| Gironde | road | 20 | 1.442 | 0 | 0.000 | 20 | 1.442 | PASS |
| Gironde | secondary | 32,591 | 4264.732 | 0 | 0.000 | 32,591 | 4264.732 | PASS |
| Gironde | secondary_link | 179 | 5.900 | 0 | 0.000 | 179 | 5.900 | PASS |
| Gironde | service | 112,613 | 7568.513 | 0 | 0.000 | 112,613 | 7568.513 | PASS |
| Gironde | tertiary | 53,518 | 8281.416 | 0 | 0.000 | 53,518 | 8281.416 | PASS |
| Gironde | tertiary_link | 256 | 11.285 | 0 | 0.000 | 256 | 11.285 | PASS |
| Gironde | track | 685 | 154.890 | 0 | 0.000 | 685 | 154.890 | PASS |
| Gironde | trunk | 322 | 156.942 | 157 | 85.305 | 165 | 71.637 | PASS |
| Gironde | trunk_link | 277 | 37.307 | 277 | 37.307 | 0 | 0.000 | PASS |
| Gironde | unclassified | 66,897 | 15916.398 | 0 | 0.000 | 66,897 | 15916.398 | PASS |
| Halo | bridleway | 10 | 10.575 | 0 | 0.000 | 10 | 10.575 | PASS |
| Halo | cycleway | 174 | 99.495 | 0 | 0.000 | 174 | 99.495 | PASS |
| Halo | footway | 36 | 4.429 | 0 | 0.000 | 36 | 4.429 | PASS |
| Halo | living_street | 2,507 | 121.682 | 0 | 0.000 | 2,507 | 121.682 | PASS |
| Halo | motorway | 534 | 738.004 | 534 | 738.004 | 0 | 0.000 | PASS |
| Halo | motorway_link | 347 | 73.989 | 347 | 73.989 | 0 | 0.000 | PASS |
| Halo | path | 87 | 19.348 | 0 | 0.000 | 87 | 19.348 | PASS |
| Halo | pedestrian | 73 | 3.532 | 0 | 0.000 | 73 | 3.532 | PASS |
| Halo | primary | 25,803 | 3795.529 | 106 | 29.743 | 25,697 | 3765.786 | PASS |
| Halo | primary_link | 443 | 41.422 | 6 | 0.466 | 437 | 40.956 | PASS |
| Halo | residential | 155,523 | 11994.075 | 0 | 0.000 | 155,523 | 11994.075 | PASS |
| Halo | road | 90 | 16.601 | 0 | 0.000 | 90 | 16.601 | PASS |
| Halo | secondary | 56,318 | 8421.946 | 0 | 0.000 | 56,318 | 8421.946 | PASS |
| Halo | secondary_link | 268 | 13.231 | 0 | 0.000 | 268 | 13.231 | PASS |
| Halo | service | 214,847 | 16906.527 | 0 | 0.000 | 214,847 | 16906.527 | PASS |
| Halo | tertiary | 91,456 | 16592.504 | 0 | 0.000 | 91,456 | 16592.504 | PASS |
| Halo | tertiary_link | 118 | 7.480 | 0 | 0.000 | 118 | 7.480 | PASS |
| Halo | track | 539 | 110.746 | 0 | 0.000 | 539 | 110.746 | PASS |
| Halo | trunk | 494 | 345.695 | 317 | 242.904 | 177 | 102.791 | PASS |
| Halo | trunk_link | 239 | 51.982 | 239 | 51.982 | 0 | 0.000 | PASS |
| Halo | unclassified | 195,834 | 43567.418 | 0 | 0.000 | 195,834 | 43567.418 | PASS |

## Nodes and contraction

| Scope | Before | After | Boundary | Entry | Exit | Both |
|---|---:|---:|---:|---:|---:|---:|
| Gironde | 1,758 | 1,079 | 558 | 239 | 242 | 77 |
| Halo | 1,512 | 814 | 461 | 208 | 204 | 49 |

## Trunk link lengths

| Scope | Links | km | p10 m | Median m | p90 m | Max m |
|---|---:|---:|---:|---:|---:|---:|
| Gironde | 1,157 | 813.154 | 35.6 | 289.5 | 1270.7 | 18502.3 |
| Halo | 840 | 1054.587 | 59.7 | 353.8 | 4043.2 | 28856.7 |

## Lanes and capacity by main class

| Scope | Main class | Links | Median lanes min | Median lanes max | Median capacity vph | Unknown capacity |
|---|---|---:|---:|---:|---:|---:|
| Gironde | motorway | 287 | 2.0 | 2.0 | 4000.0 | 0 |
| Gironde | motorway_link | 488 | 1.0 | 1.0 | 1200.0 | 0 |
| Gironde | primary | 5 | 2.0 | 3.0 | 3400.0 | 0 |
| Gironde | primary_link | 2 | 1.0 | 1.0 | 1700.0 | 0 |
| Gironde | trunk | 137 | 2.0 | 2.0 | 3400.0 | 0 |
| Gironde | trunk_link | 238 | 1.0 | 1.0 | 1400.0 | 0 |
| Halo | motorway | 166 | 2.0 | 2.0 | 4000.0 | 0 |
| Halo | motorway_link | 241 | 1.0 | 1.0 | 1500.0 | 0 |
| Halo | primary | 95 | 1.0 | 1.0 | 1700.0 | 0 |
| Halo | primary_link | 6 | 1.0 | 1.0 | 1900.0 | 0 |
| Halo | trunk | 142 | 2.0 | 2.0 | 3800.0 | 0 |
| Halo | trunk_link | 190 | 1.0 | 1.0 | 1400.0 | 0 |

## AVATAR period ratios

| Period | Scope | Main class | Links | Share above 1.01 | Mean ratio |
|---|---|---:|---:|---:|
| am_school_holiday_weekday | Gironde | motorway | 287 | 94.1% | 1.115 |
| am_school_holiday_weekday | Gironde | motorway_link | 488 | 93.6% | 1.115 |
| am_school_holiday_weekday | Gironde | primary | 5 | 0.0% | 1.000 |
| am_school_holiday_weekday | Gironde | primary_link | 2 | 0.0% | 1.000 |
| am_school_holiday_weekday | Gironde | trunk | 137 | 90.5% | 1.130 |
| am_school_holiday_weekday | Gironde | trunk_link | 238 | 86.6% | 1.116 |
| am_school_holiday_weekday | Halo | motorway | 166 | 0.0% | 1.000 |
| am_school_holiday_weekday | Halo | motorway_link | 241 | 0.0% | 1.000 |
| am_school_holiday_weekday | Halo | primary | 95 | 0.0% | 1.000 |
| am_school_holiday_weekday | Halo | primary_link | 6 | 0.0% | 1.000 |
| am_school_holiday_weekday | Halo | trunk | 142 | 0.0% | 1.000 |
| am_school_holiday_weekday | Halo | trunk_link | 190 | 0.0% | 1.000 |
| am_school_term_weekday | Gironde | motorway | 287 | 96.5% | 1.484 |
| am_school_term_weekday | Gironde | motorway_link | 488 | 99.2% | 1.560 |
| am_school_term_weekday | Gironde | primary | 5 | 0.0% | 1.000 |
| am_school_term_weekday | Gironde | primary_link | 2 | 0.0% | 1.000 |
| am_school_term_weekday | Gironde | trunk | 137 | 100.0% | 1.573 |
| am_school_term_weekday | Gironde | trunk_link | 238 | 94.1% | 1.592 |
| am_school_term_weekday | Halo | motorway | 166 | 0.6% | 1.000 |
| am_school_term_weekday | Halo | motorway_link | 241 | 0.8% | 1.000 |
| am_school_term_weekday | Halo | primary | 95 | 0.0% | 1.000 |
| am_school_term_weekday | Halo | primary_link | 6 | 0.0% | 1.000 |
| am_school_term_weekday | Halo | trunk | 142 | 0.0% | 1.000 |
| am_school_term_weekday | Halo | trunk_link | 190 | 0.0% | 1.000 |
| interpeak_school_holiday_weekday | Gironde | motorway | 287 | 99.3% | 1.222 |
| interpeak_school_holiday_weekday | Gironde | motorway_link | 488 | 99.2% | 1.217 |
| interpeak_school_holiday_weekday | Gironde | primary | 5 | 0.0% | 1.000 |
| interpeak_school_holiday_weekday | Gironde | primary_link | 2 | 0.0% | 1.000 |
| interpeak_school_holiday_weekday | Gironde | trunk | 137 | 100.0% | 1.257 |
| interpeak_school_holiday_weekday | Gironde | trunk_link | 238 | 94.1% | 1.203 |
| interpeak_school_holiday_weekday | Halo | motorway | 166 | 1.2% | 1.001 |
| interpeak_school_holiday_weekday | Halo | motorway_link | 241 | 0.8% | 1.002 |
| interpeak_school_holiday_weekday | Halo | primary | 95 | 0.0% | 1.000 |
| interpeak_school_holiday_weekday | Halo | primary_link | 6 | 0.0% | 1.000 |
| interpeak_school_holiday_weekday | Halo | trunk | 142 | 0.0% | 1.000 |
| interpeak_school_holiday_weekday | Halo | trunk_link | 190 | 0.0% | 1.000 |
| interpeak_school_term_weekday | Gironde | motorway | 287 | 99.3% | 1.062 |
| interpeak_school_term_weekday | Gironde | motorway_link | 488 | 99.2% | 1.062 |
| interpeak_school_term_weekday | Gironde | primary | 5 | 0.0% | 1.000 |
| interpeak_school_term_weekday | Gironde | primary_link | 2 | 0.0% | 1.000 |
| interpeak_school_term_weekday | Gironde | trunk | 137 | 100.0% | 1.328 |
| interpeak_school_term_weekday | Gironde | trunk_link | 238 | 94.1% | 1.307 |
| interpeak_school_term_weekday | Halo | motorway | 166 | 0.6% | 1.000 |
| interpeak_school_term_weekday | Halo | motorway_link | 241 | 0.8% | 1.000 |
| interpeak_school_term_weekday | Halo | primary | 95 | 0.0% | 1.000 |
| interpeak_school_term_weekday | Halo | primary_link | 6 | 0.0% | 1.000 |
| interpeak_school_term_weekday | Halo | trunk | 142 | 0.0% | 1.000 |
| interpeak_school_term_weekday | Halo | trunk_link | 190 | 0.0% | 1.000 |
| pm_school_holiday_weekday | Gironde | motorway | 287 | 99.3% | 1.367 |
| pm_school_holiday_weekday | Gironde | motorway_link | 488 | 99.2% | 1.340 |
| pm_school_holiday_weekday | Gironde | primary | 5 | 0.0% | 1.000 |
| pm_school_holiday_weekday | Gironde | primary_link | 2 | 0.0% | 1.000 |
| pm_school_holiday_weekday | Gironde | trunk | 137 | 100.0% | 1.990 |
| pm_school_holiday_weekday | Gironde | trunk_link | 238 | 94.1% | 1.849 |
| pm_school_holiday_weekday | Halo | motorway | 166 | 1.2% | 1.002 |
| pm_school_holiday_weekday | Halo | motorway_link | 241 | 0.8% | 1.002 |
| pm_school_holiday_weekday | Halo | primary | 95 | 0.0% | 1.000 |
| pm_school_holiday_weekday | Halo | primary_link | 6 | 0.0% | 1.000 |
| pm_school_holiday_weekday | Halo | trunk | 142 | 0.0% | 1.000 |
| pm_school_holiday_weekday | Halo | trunk_link | 190 | 0.0% | 1.000 |
| pm_school_term_weekday | Gironde | motorway | 287 | 99.3% | 1.546 |
| pm_school_term_weekday | Gironde | motorway_link | 488 | 99.2% | 1.470 |
| pm_school_term_weekday | Gironde | primary | 5 | 0.0% | 1.000 |
| pm_school_term_weekday | Gironde | primary_link | 2 | 0.0% | 1.000 |
| pm_school_term_weekday | Gironde | trunk | 137 | 100.0% | 1.582 |
| pm_school_term_weekday | Gironde | trunk_link | 238 | 94.1% | 1.477 |
| pm_school_term_weekday | Halo | motorway | 166 | 1.2% | 1.001 |
| pm_school_term_weekday | Halo | motorway_link | 241 | 0.8% | 1.002 |
| pm_school_term_weekday | Halo | primary | 95 | 0.0% | 1.000 |
| pm_school_term_weekday | Halo | primary_link | 6 | 0.0% | 1.000 |
| pm_school_term_weekday | Halo | trunk | 142 | 0.0% | 1.000 |
| pm_school_term_weekday | Halo | trunk_link | 190 | 0.0% | 1.000 |

AVATAR factors apply only where `avatar_factors apply` set them; unaffected halo edges remain at 1.0. Links may include affected edges across the boundary.

## Weak components

| Scope | Components | Largest component km |
|---|---:|---:|
| Gironde | 43 | 665.030 |
| Halo | 66 | 278.524 |

## Partition check

| Scope | Car edges | Local + trunk | Car km | Local + trunk km |
|---|---:|---:|---:|---:|
| Gironde | 418,499 | 418,499 | 50279.365 | 50279.365 |
| Halo | 745,740 | 745,740 | 102936.209 | 102936.209 |

## Connectors and combined car graph

Results are pending the connector and combined-graph runs. Regenerate this report
with `python -m mobgrid.layers.trunk report --state 2021 --area pilot`.

## Timings

- Layer summary: `logs\2026-12-13_trunk_2021_pilot_summary.md`

| Stage | Seconds |
|---|---:|
| preflight | 0.039 |
| filter and inputs | 2.908 |
| directed contraction and aggregation | 0.337 |
| write and checkpoint | 0.016 |
| total | 3.348 |
| Report aggregation and rendering | 1.548 |
