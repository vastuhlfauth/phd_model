# Bike grid pilot report

- State / area: 2021 / pilot
- Generated: 2026-12-16
- Gironde and halo pairs require both endpoint centres in their respective scope; cross-boundary pairs are excluded.
- Reach shares use 8 possible neighbours per origin cell per ring (24 across all rings); missing target cells count as not reached.
- Bike energy at the graph reference mass includes the separately stored step-energy component; the output parts permit mass rescaling.

## Edges and reach

| Scope | Ring | Origin cells | Possible pairs | Directed edges | Shared-node edges | Unreached pairs | Ring reach share | Share of 24 possible |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| Gironde | adjacent | 9,898 | 79,184 | 75,254 | 810 | 920 | 95.0% | 31.7% |
| Gironde | knight | 9,898 | 79,184 | 72,681 | 64 | 1,753 | 91.8% | 30.6% |
| Gironde | outer | 9,898 | 79,184 | 72,169 | 58 | 2,007 | 91.1% | 30.4% |
| Halo | adjacent | 21,985 | 175,880 | 168,112 | 44 | 1,654 | 95.6% | 31.9% |
| Halo | knight | 21,985 | 175,880 | 163,607 | 0 | 3,161 | 93.0% | 31.0% |
| Halo | outer | 21,985 | 175,880 | 162,750 | 4 | 3,588 | 92.5% | 30.8% |

### Unreached pairs by reason

| Scope | Ring | Reason | Pairs |
|---|---|---|---:|
| Gironde | adjacent | unreached | 920 |
| Gironde | knight | unreached | 1,753 |
| Gironde | outer | unreached | 2,007 |
| Halo | adjacent | unreached | 1,654 |
| Halo | knight | unreached | 3,161 |
| Halo | outer | unreached | 3,588 |

## Detour and speed

| Scope | Ring | Detour P10 | Median | P90 | Speed P10 (m/s) | Median | P90 |
|---|---|---:|---:|---:|---:|---:|---:|
| Gironde | adjacent | 1.01 | 1.34 | 2.12 | 2.70 | 3.41 | 3.97 |
| Gironde | knight | 1.09 | 1.35 | 1.85 | 2.80 | 3.39 | 3.84 |
| Gironde | outer | 1.10 | 1.34 | 1.82 | 2.81 | 3.39 | 3.83 |
| Halo | adjacent | 1.05 | 1.39 | 2.39 | 2.62 | 3.31 | 4.17 |
| Halo | knight | 1.12 | 1.39 | 1.98 | 2.74 | 3.31 | 3.94 |
| Halo | outer | 1.13 | 1.38 | 1.94 | 2.75 | 3.31 | 3.92 |

## Stray check

| Scope | Ring | Median | P90 | P99 | Share flagged | Share >0.7 | Share >0.9 |
|---|---|---:|---:|---:|---:|---:|---:|
| Gironde | adjacent | 0.00 | 0.58 | 0.88 | 0.0% | 5.7% | 0.6% |
| Gironde | knight | 0.14 | 0.59 | 0.87 | 0.0% | 5.6% | 0.5% |
| Gironde | outer | 0.17 | 0.68 | 0.89 | 0.0% | 8.9% | 0.8% |
| Halo | adjacent | 0.00 | 0.60 | 0.88 | 0.0% | 6.1% | 0.6% |
| Halo | knight | 0.16 | 0.59 | 0.85 | 0.0% | 5.4% | 0.3% |
| Halo | outer | 0.19 | 0.69 | 0.89 | 0.0% | 9.2% | 0.8% |

### Flagged share by detour class

| Scope | Ring | Detour class | Edges | Flagged | Share flagged |
|---|---|---|---:|---:|---:|
| Gironde | adjacent | 1.5-2 | 16,185 | 0 | 0.0% |
| Gironde | adjacent | <1.5 | 49,270 | 0 | 0.0% |
| Gironde | adjacent | >2 | 9,799 | 0 | 0.0% |
| Gironde | knight | 1.5-2 | 16,402 | 0 | 0.0% |
| Gironde | knight | <1.5 | 51,284 | 0 | 0.0% |
| Gironde | knight | >2 | 4,995 | 0 | 0.0% |
| Gironde | outer | 1.5-2 | 16,062 | 0 | 0.0% |
| Gironde | outer | <1.5 | 51,710 | 0 | 0.0% |
| Gironde | outer | >2 | 4,397 | 0 | 0.0% |
| Halo | adjacent | 1.5-2 | 39,605 | 0 | 0.0% |
| Halo | adjacent | <1.5 | 100,045 | 0 | 0.0% |
| Halo | adjacent | >2 | 28,462 | 0 | 0.0% |
| Halo | knight | 1.5-2 | 43,381 | 0 | 0.0% |
| Halo | knight | <1.5 | 104,666 | 0 | 0.0% |
| Halo | knight | >2 | 15,560 | 0 | 0.0% |
| Halo | outer | 1.5-2 | 42,605 | 0 | 0.0% |
| Halo | outer | <1.5 | 106,317 | 0 | 0.0% |
| Halo | outer | >2 | 13,828 | 0 | 0.0% |

## Climb, separated infrastructure and energy

| Scope | Ring | Climb P10 (m/km) | Median | P90 | Separated length share P10 | Median | P90 | Energy P10 (kJ/km) | Median | P90 |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Gironde | adjacent | 0.36 | 3.20 | 15.96 | 0.0% | 0.0% | 0.0% | 58.75 | 77.67 | 122.71 |
| Gironde | knight | 0.52 | 3.63 | 15.27 | 0.0% | 0.0% | 0.0% | 61.91 | 79.48 | 117.36 |
| Gironde | outer | 0.53 | 3.66 | 15.10 | 0.0% | 0.0% | 0.0% | 62.12 | 79.43 | 116.65 |
| Halo | adjacent | 1.02 | 7.49 | 24.37 | 0.0% | 0.0% | 0.0% | 56.97 | 90.22 | 148.97 |
| Halo | knight | 1.54 | 8.52 | 22.00 | 0.0% | 0.0% | 0.0% | 63.50 | 91.21 | 137.39 |
| Halo | outer | 1.57 | 8.63 | 21.77 | 0.0% | 0.0% | 0.0% | 63.83 | 91.23 | 136.19 |

## Bike against car on the same pairs

| Scope | Ring | Pairs (car time >0) | Time ratio P10 | Median | P90 |
|---|---|---:|---:|---:|---:|
| Gironde | adjacent | 62,117 | 2.70 | 4.71 | 6.25 |
| Gironde | knight | 59,883 | 2.91 | 4.71 | 6.04 |
| Gironde | outer | 59,533 | 2.94 | 4.72 | 6.03 |
| Halo | adjacent | 139,858 | 3.27 | 5.27 | 7.03 |
| Halo | knight | 134,997 | 3.71 | 5.28 | 6.66 |
| Halo | outer | 134,505 | 3.76 | 5.29 | 6.63 |

### Path distance comparison

- Same directed pairs, excluding shared-node edges for both modes; shorter/longer requires a difference greater than 1 m. The median is bike distance / car distance; zero car distances are excluded from the ratio.

| Scope | Ring | Pairs | Bike path shorter | Bike path longer | Median distance ratio |
|---|---|---:|---:|---:|---:|
| Gironde | adjacent | 62,139 | 26.3% | 1.2% | 1.00 |
| Gironde | knight | 59,887 | 38.9% | 2.1% | 1.00 |
| Gironde | outer | 59,533 | 40.2% | 2.2% | 1.00 |
| Halo | adjacent | 139,858 | 29.8% | 1.6% | 1.00 |
| Halo | knight | 134,997 | 42.9% | 2.7% | 1.00 |
| Halo | outer | 134,505 | 44.1% | 2.8% | 1.00 |

## Timings

- `bike-edges` summary: `C:\work\phd_model\logs\2026-12-16_grid_bike_edges_summary.md`
- `bike-edges` preflight: 0.019 s
- `bike-edges` load graph and points: 0.201 s
- `bike-edges` load edge attributes: 3.479 s
- `bike-edges` search and write: 259.760 s
- `bike-edges` total stage time: 263.459 s
- `bike-report` aggregation and rendering: 0.962 s
