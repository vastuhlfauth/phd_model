# Car trunk layer: Gironde and halo

- State / area: 2021 / pilot
- All lengths are directed kilometres; source-edge classes use the edge-geometry centroid cell.
- Node and link scopes use 1 km cell centres; cross-scope links are excluded from scope-specific link diagnostics.

## Directed kilometres by highway class

| Scope | Class | Car edges | Car km | Local edges | Local km | Trunk edges | Trunk km | Partition |
|---|---|---:|---:|---:|---:|---:|---:|---|
| Gironde | cycleway | 18 | 7.671 | 18 | 7.671 | 0 | 0.000 | PASS |
| Gironde | footway | 126 | 3.634 | 126 | 3.634 | 0 | 0.000 | PASS |
| Gironde | living_street | 3,238 | 220.384 | 3,238 | 220.384 | 0 | 0.000 | PASS |
| Gironde | motorway | 679 | 578.221 | 0 | 0.000 | 679 | 578.221 | PASS |
| Gironde | motorway_link | 714 | 136.211 | 0 | 0.000 | 714 | 136.211 | PASS |
| Gironde | path | 60 | 9.895 | 60 | 9.895 | 0 | 0.000 | PASS |
| Gironde | pedestrian | 265 | 11.751 | 265 | 11.751 | 0 | 0.000 | PASS |
| Gironde | primary | 13,515 | 1673.521 | 13,506 | 1668.835 | 9 | 4.686 | PASS |
| Gironde | primary_link | 241 | 17.495 | 239 | 17.349 | 2 | 0.145 | PASS |
| Gironde | residential | 132,285 | 11221.758 | 132,285 | 11221.758 | 0 | 0.000 | PASS |
| Gironde | road | 20 | 1.442 | 20 | 1.442 | 0 | 0.000 | PASS |
| Gironde | secondary | 32,591 | 4264.732 | 32,591 | 4264.732 | 0 | 0.000 | PASS |
| Gironde | secondary_link | 179 | 5.900 | 179 | 5.900 | 0 | 0.000 | PASS |
| Gironde | service | 112,613 | 7568.513 | 112,613 | 7568.513 | 0 | 0.000 | PASS |
| Gironde | tertiary | 53,518 | 8281.416 | 53,518 | 8281.416 | 0 | 0.000 | PASS |
| Gironde | tertiary_link | 256 | 11.285 | 256 | 11.285 | 0 | 0.000 | PASS |
| Gironde | track | 685 | 154.890 | 685 | 154.890 | 0 | 0.000 | PASS |
| Gironde | trunk | 322 | 156.942 | 165 | 71.637 | 157 | 85.305 | PASS |
| Gironde | trunk_link | 277 | 37.307 | 0 | 0.000 | 277 | 37.307 | PASS |
| Gironde | unclassified | 66,897 | 15916.398 | 66,897 | 15916.398 | 0 | 0.000 | PASS |
| Halo | bridleway | 10 | 10.575 | 10 | 10.575 | 0 | 0.000 | PASS |
| Halo | cycleway | 174 | 99.495 | 174 | 99.495 | 0 | 0.000 | PASS |
| Halo | footway | 36 | 4.429 | 36 | 4.429 | 0 | 0.000 | PASS |
| Halo | living_street | 2,507 | 121.682 | 2,507 | 121.682 | 0 | 0.000 | PASS |
| Halo | motorway | 534 | 738.004 | 0 | 0.000 | 534 | 738.004 | PASS |
| Halo | motorway_link | 347 | 73.989 | 0 | 0.000 | 347 | 73.989 | PASS |
| Halo | path | 87 | 19.348 | 87 | 19.348 | 0 | 0.000 | PASS |
| Halo | pedestrian | 73 | 3.532 | 73 | 3.532 | 0 | 0.000 | PASS |
| Halo | primary | 25,803 | 3795.529 | 25,697 | 3765.786 | 106 | 29.743 | PASS |
| Halo | primary_link | 443 | 41.422 | 437 | 40.956 | 6 | 0.466 | PASS |
| Halo | residential | 155,523 | 11994.075 | 155,523 | 11994.075 | 0 | 0.000 | PASS |
| Halo | road | 90 | 16.601 | 90 | 16.601 | 0 | 0.000 | PASS |
| Halo | secondary | 56,318 | 8421.946 | 56,318 | 8421.946 | 0 | 0.000 | PASS |
| Halo | secondary_link | 268 | 13.231 | 268 | 13.231 | 0 | 0.000 | PASS |
| Halo | service | 214,847 | 16906.527 | 214,847 | 16906.527 | 0 | 0.000 | PASS |
| Halo | tertiary | 91,456 | 16592.504 | 91,456 | 16592.504 | 0 | 0.000 | PASS |
| Halo | tertiary_link | 118 | 7.480 | 118 | 7.480 | 0 | 0.000 | PASS |
| Halo | track | 539 | 110.746 | 539 | 110.746 | 0 | 0.000 | PASS |
| Halo | trunk | 494 | 345.695 | 177 | 102.791 | 317 | 242.904 | PASS |
| Halo | trunk_link | 239 | 51.982 | 0 | 0.000 | 239 | 51.982 | PASS |
| Halo | unclassified | 195,834 | 43567.418 | 195,834 | 43567.418 | 0 | 0.000 | PASS |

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

| Direction | Attachment | Connectors |
|---|---|---:|
| entry | neighbour_cell | 14 |
| entry | own_cell | 403 |
| exit | neighbour_cell | 17 |
| exit | own_cell | 402 |

| P10 s | Median s | P90 s |
|---:|---:|---:|
| 21.8 | 78.6 | 250.2 |

### Boundary directions without a connector

| Node ID | Direction | Reason |
|---:|---|---|
| 21466141 | entry | unreached_within_cutoff |
| 35225028 | entry | unreached_within_cutoff |
| 35225029 | entry | unreached_within_cutoff |
| 35228936 | entry | unreached_within_cutoff |
| 36127314 | entry | unreached_within_cutoff |
| 36133148 | exit | unreached_within_cutoff |
| 36133987 | exit | unreached_within_cutoff |
| 101439055 | exit | unreached_within_cutoff |
| 242242450 | entry | unreached_within_cutoff |
| 242242544 | entry | unreached_within_cutoff |
| 242242771 | entry | unreached_within_cutoff |
| 244630464 | exit | unreached_within_cutoff |
| 245469652 | exit | unreached_within_cutoff |
| 245469659 | entry | unreached_within_cutoff |
| 245469945 | exit | unreached_within_cutoff |
| 245469954 | entry | unreached_within_cutoff |
| 246991017 | exit | unreached_within_cutoff |
| 247088950 | exit | unreached_within_cutoff |
| 247089211 | entry | unreached_within_cutoff |
| 247089213 | entry | unreached_within_cutoff |
| 249778829 | entry | unreached_within_cutoff |
| 249778863 | exit | unreached_within_cutoff |
| 250569320 | entry | unreached_within_cutoff |
| 250569333 | exit | unreached_within_cutoff |
| 250569350 | entry | unreached_within_cutoff |
| 257156240 | exit | unreached_within_cutoff |
| 257156485 | entry | unreached_within_cutoff |
| 276289286 | entry | unreached_within_cutoff |
| 277179184 | exit | unreached_within_cutoff |
| 277398794 | exit | unreached_within_cutoff |
| 277398810 | entry | unreached_within_cutoff |
| 279779210 | entry | unreached_within_cutoff |
| 279818623 | exit | unreached_within_cutoff |
| 279818645 | entry | unreached_within_cutoff |
| 291607671 | entry | unreached_within_cutoff |
| 291607671 | exit | unreached_within_cutoff |
| 291608043 | entry | unreached_within_cutoff |
| 291608045 | entry | unreached_within_cutoff |
| 291623261 | entry | unreached_within_cutoff |
| 291623282 | exit | unreached_within_cutoff |
| 291817615 | entry | unreached_within_cutoff |
| 293770061 | entry | unreached_within_cutoff |
| 293770061 | exit | unreached_within_cutoff |
| 298601381 | entry | unreached_within_cutoff |
| 301582889 | exit | unreached_within_cutoff |
| 302804029 | entry | unreached_within_cutoff |
| 302804057 | exit | unreached_within_cutoff |
| 302804357 | entry | unreached_within_cutoff |
| 313583060 | entry | unreached_within_cutoff |
| 313583071 | exit | unreached_within_cutoff |
| 313602335 | entry | unreached_within_cutoff |
| 313750636 | exit | unreached_within_cutoff |
| 313753580 | exit | unreached_within_cutoff |
| 315098722 | entry | unreached_within_cutoff |
| 315098722 | exit | unreached_within_cutoff |
| 315104278 | exit | unreached_within_cutoff |
| 315104409 | entry | unreached_within_cutoff |
| 315104887 | exit | unreached_within_cutoff |
| 315105214 | entry | unreached_within_cutoff |
| 317784315 | exit | unreached_within_cutoff |
| 317784418 | entry | unreached_within_cutoff |
| 322929275 | entry | unreached_within_cutoff |
| 332272138 | entry | unreached_within_cutoff |
| 332277300 | entry | unreached_within_cutoff |
| 341298013 | exit | unreached_within_cutoff |
| 341298554 | entry | unreached_within_cutoff |
| 341299253 | exit | unreached_within_cutoff |
| 387738312 | entry | unreached_within_cutoff |
| 387742927 | exit | unreached_within_cutoff |
| 387747168 | exit | unreached_within_cutoff |
| 387747182 | entry | unreached_within_cutoff |
| 410891186 | entry | unreached_within_cutoff |
| 411060113 | exit | unreached_within_cutoff |
| 411060114 | entry | unreached_within_cutoff |
| 411060150 | exit | unreached_within_cutoff |
| 413598583 | entry | unreached_within_cutoff |
| 413598856 | entry | unreached_within_cutoff |
| 443715434 | entry | unreached_within_cutoff |
| 448301528 | exit | unreached_within_cutoff |
| 452739666 | exit | unreached_within_cutoff |
| 457831279 | exit | unreached_within_cutoff |
| 457831280 | entry | unreached_within_cutoff |
| 457831281 | exit | unreached_within_cutoff |
| 457831282 | entry | unreached_within_cutoff |
| 458755211 | exit | unreached_within_cutoff |
| 458873219 | exit | unreached_within_cutoff |
| 458873221 | entry | unreached_within_cutoff |
| 458873226 | exit | unreached_within_cutoff |
| 458873242 | entry | unreached_within_cutoff |
| 458873249 | exit | unreached_within_cutoff |
| 504619392 | exit | unreached_within_cutoff |
| 513717542 | exit | unreached_within_cutoff |
| 526407104 | entry | unreached_within_cutoff |
| 550508103 | exit | unreached_within_cutoff |
| 550508114 | entry | unreached_within_cutoff |
| 550519565 | exit | unreached_within_cutoff |
| 554494592 | exit | unreached_within_cutoff |
| 557080143 | entry | unreached_within_cutoff |
| 577369677 | exit | unreached_within_cutoff |
| 577384414 | exit | unreached_within_cutoff |
| 577386364 | exit | unreached_within_cutoff |
| 621473684 | entry | unreached_within_cutoff |
| 621473711 | exit | unreached_within_cutoff |
| 621474993 | exit | unreached_within_cutoff |
| 621475013 | entry | unreached_within_cutoff |
| 662944928 | entry | unreached_within_cutoff |
| 726554914 | exit | unreached_within_cutoff |
| 726554990 | entry | unreached_within_cutoff |
| 778618155 | entry | unreached_within_cutoff |
| 778638608 | entry | unreached_within_cutoff |
| 778646893 | entry | unreached_within_cutoff |
| 778654326 | exit | unreached_within_cutoff |
| 778654327 | entry | unreached_within_cutoff |
| 785842423 | entry | unreached_within_cutoff |
| 785842423 | exit | unreached_within_cutoff |
| 785842429 | entry | unreached_within_cutoff |
| 785842429 | exit | unreached_within_cutoff |
| 878836973 | exit | unreached_within_cutoff |
| 878836997 | entry | unreached_within_cutoff |
| 878896966 | exit | unreached_within_cutoff |
| 879530528 | entry | unreached_within_cutoff |
| 879659520 | entry | unreached_within_cutoff |
| 882253871 | exit | unreached_within_cutoff |
| 882253943 | entry | unreached_within_cutoff |
| 882254481 | entry | unreached_within_cutoff |
| 882254498 | exit | unreached_within_cutoff |
| 918068870 | entry | unreached_within_cutoff |
| 918069457 | entry | unreached_within_cutoff |
| 918070379 | exit | unreached_within_cutoff |
| 918070774 | exit | unreached_within_cutoff |
| 987039204 | entry | unreached_within_cutoff |
| 987039211 | exit | unreached_within_cutoff |
| 1031845061 | exit | unreached_within_cutoff |
| 1031845184 | entry | unreached_within_cutoff |
| 1031845320 | entry | unreached_within_cutoff |
| 1031845552 | exit | unreached_within_cutoff |
| 1075391499 | exit | unreached_within_cutoff |
| 1080578397 | exit | unreached_within_cutoff |
| 1091814871 | exit | unreached_within_cutoff |
| 1100228888 | entry | unreached_within_cutoff |
| 1105632293 | exit | unreached_within_cutoff |
| 1112863509 | entry | unreached_within_cutoff |
| 1112981474 | entry | unreached_within_cutoff |
| 1195217437 | exit | unreached_within_cutoff |
| 1195217478 | entry | unreached_within_cutoff |
| 1231391870 | entry | unreached_within_cutoff |
| 1231396873 | exit | unreached_within_cutoff |
| 1243846848 | entry | unreached_within_cutoff |
| 1243846858 | exit | unreached_within_cutoff |
| 1268399016 | entry | unreached_within_cutoff |
| 1268399031 | exit | unreached_within_cutoff |
| 1268399047 | entry | unreached_within_cutoff |
| 1268399060 | exit | unreached_within_cutoff |
| 1273412408 | exit | unreached_within_cutoff |
| 1286897306 | exit | unreached_within_cutoff |
| 1286897361 | entry | unreached_within_cutoff |
| 1286897482 | exit | unreached_within_cutoff |
| 1314463936 | exit | unreached_within_cutoff |
| 1350464209 | exit | unreached_within_cutoff |
| 1373013916 | entry | unreached_within_cutoff |
| 1373076350 | entry | unreached_within_cutoff |
| 1373076493 | exit | unreached_within_cutoff |
| 1388330972 | entry | unreached_within_cutoff |
| 1392026565 | entry | unreached_within_cutoff |
| 1404369970 | entry | unreached_within_cutoff |
| 1404370113 | exit | unreached_within_cutoff |
| 1423429306 | exit | unreached_within_cutoff |
| 1423436992 | entry | unreached_within_cutoff |
| 1423436992 | exit | unreached_within_cutoff |
| 1423465061 | exit | unreached_within_cutoff |
| 1423465071 | entry | unreached_within_cutoff |
| 1445698643 | entry | unreached_within_cutoff |
| 1446011124 | entry | unreached_within_cutoff |
| 1449176977 | exit | unreached_within_cutoff |
| 1449177016 | exit | unreached_within_cutoff |
| 1449746810 | entry | unreached_within_cutoff |
| 1449746810 | exit | unreached_within_cutoff |
| 1449746821 | entry | unreached_within_cutoff |
| 1449746825 | exit | unreached_within_cutoff |
| 1449773054 | entry | unreached_within_cutoff |
| 1450929731 | exit | unreached_within_cutoff |
| 1451196197 | entry | unreached_within_cutoff |
| 1451196197 | exit | unreached_within_cutoff |
| 1451196241 | entry | unreached_within_cutoff |
| 1451196241 | exit | unreached_within_cutoff |
| 1451196244 | entry | unreached_within_cutoff |
| 1451196244 | exit | unreached_within_cutoff |
| 1451196269 | entry | unreached_within_cutoff |
| 1451196269 | exit | unreached_within_cutoff |
| 1451223668 | exit | unreached_within_cutoff |
| 1451223688 | entry | unreached_within_cutoff |
| 1474506862 | entry | unreached_within_cutoff |
| 1474506862 | exit | unreached_within_cutoff |
| 1474506893 | entry | unreached_within_cutoff |
| 1474506893 | exit | unreached_within_cutoff |
| 1474912126 | exit | unreached_within_cutoff |
| 1474912127 | entry | unreached_within_cutoff |
| 1474940330 | exit | unreached_within_cutoff |
| 1474942829 | entry | unreached_within_cutoff |
| 1474942840 | exit | unreached_within_cutoff |
| 1503873712 | exit | unreached_within_cutoff |
| 1538354840 | entry | unreached_within_cutoff |
| 1538354848 | exit | unreached_within_cutoff |
| 1538354850 | exit | unreached_within_cutoff |
| 1538354892 | entry | unreached_within_cutoff |
| 1589578920 | entry | unreached_within_cutoff |
| 1589578920 | exit | unreached_within_cutoff |
| 1767279378 | exit | unreached_within_cutoff |
| 1768565073 | entry | unreached_within_cutoff |
| 1831301249 | entry | unreached_within_cutoff |
| 1831301249 | exit | unreached_within_cutoff |
| 1835105931 | entry | unreached_within_cutoff |
| 1835105938 | exit | unreached_within_cutoff |
| 1835105973 | exit | unreached_within_cutoff |
| 1835105987 | entry | unreached_within_cutoff |
| 1838897984 | entry | unreached_within_cutoff |
| 1838897988 | exit | unreached_within_cutoff |
| 1838930572 | exit | unreached_within_cutoff |
| 1876595172 | entry | unreached_within_cutoff |
| 1876595184 | exit | unreached_within_cutoff |
| 1876629747 | exit | unreached_within_cutoff |
| 1893886828 | exit | unreached_within_cutoff |
| 1893894305 | exit | unreached_within_cutoff |
| 1893894320 | entry | unreached_within_cutoff |
| 1942600735 | entry | unreached_within_cutoff |
| 1956487362 | exit | unreached_within_cutoff |
| 1956487371 | entry | unreached_within_cutoff |
| 2010300354 | entry | unreached_within_cutoff |
| 2010300354 | exit | unreached_within_cutoff |
| 2012888271 | exit | unreached_within_cutoff |
| 2012888275 | entry | unreached_within_cutoff |
| 2012888303 | exit | unreached_within_cutoff |
| 2012888304 | entry | unreached_within_cutoff |
| 2040597557 | exit | unreached_within_cutoff |
| 2040597616 | entry | unreached_within_cutoff |
| 2162466626 | entry | unreached_within_cutoff |
| 2162466658 | exit | unreached_within_cutoff |
| 2179625441 | entry | unreached_within_cutoff |
| 2179625441 | exit | unreached_within_cutoff |
| 2352318248 | entry | unreached_within_cutoff |
| 2352318265 | exit | unreached_within_cutoff |
| 2352318269 | entry | unreached_within_cutoff |
| 2352318275 | exit | unreached_within_cutoff |
| 2587088563 | exit | unreached_within_cutoff |
| 2587088571 | entry | unreached_within_cutoff |
| 2605864519 | entry | unreached_within_cutoff |
| 2653076204 | entry | unreached_within_cutoff |
| 2653076204 | exit | unreached_within_cutoff |
| 2653076273 | exit | unreached_within_cutoff |
| 3031615846 | entry | unreached_within_cutoff |
| 3031615855 | exit | unreached_within_cutoff |
| 3088823216 | exit | unreached_within_cutoff |
| 3124939291 | entry | unreached_within_cutoff |
| 3189033108 | entry | unreached_within_cutoff |
| 3193927645 | exit | unreached_within_cutoff |
| 3346501652 | entry | unreached_within_cutoff |
| 3346501652 | exit | unreached_within_cutoff |
| 3361843706 | exit | unreached_within_cutoff |
| 3442850169 | entry | unreached_within_cutoff |
| 3634939388 | exit | unreached_within_cutoff |
| 3634939390 | exit | unreached_within_cutoff |
| 3634939391 | entry | unreached_within_cutoff |
| 3634960509 | entry | unreached_within_cutoff |
| 3921252258 | exit | unreached_within_cutoff |
| 4418740812 | entry | unreached_within_cutoff |
| 4475953240 | entry | unreached_within_cutoff |
| 4475953244 | exit | unreached_within_cutoff |
| 4674993576 | entry | unreached_within_cutoff |
| 4675037404 | entry | unreached_within_cutoff |
| 4675037496 | entry | unreached_within_cutoff |
| 4675037497 | exit | unreached_within_cutoff |
| 4675221132 | entry | unreached_within_cutoff |
| 4675221133 | entry | unreached_within_cutoff |
| 4675221134 | exit | unreached_within_cutoff |
| 4675420914 | entry | unreached_within_cutoff |
| 4675421290 | exit | unreached_within_cutoff |
| 4680335068 | entry | unreached_within_cutoff |
| 4680336043 | exit | unreached_within_cutoff |
| 4680336254 | entry | unreached_within_cutoff |
| 4833169097 | exit | unreached_within_cutoff |
| 4898193769 | exit | unreached_within_cutoff |
| 5216870210 | entry | unreached_within_cutoff |
| 5216870328 | exit | unreached_within_cutoff |
| 5434072973 | entry | unreached_within_cutoff |
| 5434840152 | exit | unreached_within_cutoff |
| 6281781858 | exit | unreached_within_cutoff |
| 6281782135 | entry | unreached_within_cutoff |
| 6582374187 | exit | unreached_within_cutoff |
| 6829109386 | exit | unreached_within_cutoff |
| 6829109496 | entry | unreached_within_cutoff |
| 7007019150 | exit | unreached_within_cutoff |
| 7123000752 | entry | unreached_within_cutoff |
| 7123000752 | exit | unreached_within_cutoff |
| 7151986791 | entry | unreached_within_cutoff |
| 7151986791 | exit | unreached_within_cutoff |
| 7154393714 | entry | unreached_within_cutoff |
| 7154393717 | exit | unreached_within_cutoff |
| 7873755015 | exit | unreached_within_cutoff |
| 8433072606 | entry | unreached_within_cutoff |
| 8433072606 | exit | unreached_within_cutoff |
| 8479296881 | entry | unreached_within_cutoff |
| 8479299318 | entry | unreached_within_cutoff |
| 8712976092 | entry | unreached_within_cutoff |
| 8712976092 | exit | unreached_within_cutoff |
| 8810060262 | entry | unreached_within_cutoff |
| 8810060262 | exit | unreached_within_cutoff |
| 8810068577 | entry | unreached_within_cutoff |
| 8810068580 | exit | unreached_within_cutoff |
| 8982830852 | exit | unreached_within_cutoff |

- Combined nodes: 27,082; edges: 514,035.
- CSR memory: 34.9 MiB.
- Cell nodes in largest SCC: 25,026 / 25,189 (99.4%).
- Cell nodes outside largest SCC: 163.
- Trunk nodes outside largest SCC: 78 / 1,893.

### Local bridge links

Counts overlap when a path crosses more than one class group.

| Class crossed | Bridges |
|---|---:|
| service | 116 |
| trunk | 177 |
| other | 85 |

| P10 s | Median s | P90 s |
|---:|---:|---:|
| 18.1 | 103.4 | 247.7 |

### Boundary directions without a connector or bridge

| Node ID | Direction | Reason |
|---:|---|---|
| 257156240 | exit | unreached_within_cutoff |
| 257156485 | entry | unreached_within_cutoff |
| 1268399031 | exit | unreached_within_cutoff |
| 1268399047 | entry | unreached_within_cutoff |
| 1314463936 | exit | unreached_within_cutoff |
| 1831301249 | entry | unreached_within_cutoff |
| 1831301249 | exit | unreached_within_cutoff |
| 2179625441 | entry | unreached_within_cutoff |
| 2179625441 | exit | unreached_within_cutoff |
| 3346501652 | entry | unreached_within_cutoff |
| 3346501652 | exit | unreached_within_cutoff |
| 3921252258 | exit | unreached_within_cutoff |
| 7123000752 | entry | unreached_within_cutoff |
| 7123000752 | exit | unreached_within_cutoff |
| 7151986791 | entry | unreached_within_cutoff |
| 7151986791 | exit | unreached_within_cutoff |
| 8433072606 | entry | unreached_within_cutoff |
| 8433072606 | exit | unreached_within_cutoff |
| 8712976092 | entry | unreached_within_cutoff |
| 8712976092 | exit | unreached_within_cutoff |
| 8810060262 | entry | unreached_within_cutoff |
| 8810060262 | exit | unreached_within_cutoff |

Boundary nodes without any connector or bridge: 257156240, 257156485, 1268399031, 1268399047, 1831301249, 2179625441, 3346501652, 3921252258, 7123000752, 7151986791, 8433072606, 8712976092, 8810060262

### Largest SCC before and after bridges

| Stage | Cell nodes in SCC | Trunk nodes in SCC |
|---|---:|---:|
| Before | 25,026 / 25,189 (99.4%) | 1,584 / 1,893 (83.7%) |
| After | 25,026 / 25,189 (99.4%) | 1,815 / 1,893 (95.9%) |

Residents sum known values only; missing population is not zero.

| Stage | Scope | Outside cells | Known residents | Missing population cells |
|---|---|---:|---:|---:|
| Before | Gironde | 8 | 122.5 | 0 |
| Before | Halo | 155 | n/a | 155 |
| After | Gironde | 8 | 122.5 | 0 |
| After | Halo | 155 | n/a | 155 |
- Outside-SCC node list: `data\base\network\2021\pilot\combined_car_outside_scc.parquet`.

## Timings

- Layer summary: `logs\2026-12-13_trunk_2021_pilot_summary.md`

| Stage | Seconds |
|---|---:|
| preflight | 0.039 |
| filter and inputs | 2.908 |
| directed contraction and aggregation | 0.337 |
| write and checkpoint | 0.016 |
| total | 3.348 |
| Report aggregation and rendering | 1.775 |
