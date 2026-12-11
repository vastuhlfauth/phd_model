# Bike grid pilot report

- State / area: 2021 / pilot
- Generated: 2026-12-11
- Gironde and halo pairs require both endpoint centres in their respective scope; cross-boundary pairs are excluded.
- Reach shares use 8 possible neighbours per origin cell per ring (24 across all rings); missing target cells count as not reached.
- Bike energy at the graph reference mass includes the separately stored step-energy component; the output parts permit mass rescaling.

## Edges and reach

| Scope | Ring | Origin cells | Possible pairs | Directed edges | Shared-node edges | Unreached pairs | Ring reach share | Share of 24 possible |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| Gironde | adjacent | 8,430 | 67,440 | 59,456 | 810 | 666 | 88.2% | 29.4% |
| Gironde | knight | 8,430 | 67,440 | 56,236 | 64 | 1,292 | 83.4% | 27.8% |
| Gironde | outer | 8,430 | 67,440 | 55,886 | 58 | 1,456 | 82.9% | 27.6% |
| Halo | adjacent | 16,759 | 134,072 | 112,265 | 44 | 599 | 83.7% | 27.9% |
| Halo | knight | 16,759 | 134,072 | 106,600 | 0 | 1,122 | 79.5% | 26.5% |
| Halo | outer | 16,759 | 134,072 | 106,031 | 4 | 1,291 | 79.1% | 26.4% |

### Unreached pairs by reason

| Scope | Ring | Reason | Pairs |
|---|---|---|---:|
| Gironde | adjacent | unreached | 666 |
| Gironde | knight | unreached | 1,292 |
| Gironde | outer | unreached | 1,456 |
| Halo | adjacent | unreached | 599 |
| Halo | knight | unreached | 1,122 |
| Halo | outer | unreached | 1,291 |

## Detour and speed

| Scope | Ring | Detour P10 | Median | P90 | Speed P10 (m/s) | Median | P90 |
|---|---|---:|---:|---:|---:|---:|---:|
| Gironde | adjacent | 1.02 | 1.33 | 2.05 | 2.86 | 3.48 | 4.07 |
| Gironde | knight | 1.09 | 1.34 | 1.81 | 2.95 | 3.46 | 3.91 |
| Gironde | outer | 1.10 | 1.33 | 1.79 | 2.96 | 3.46 | 3.89 |
| Halo | adjacent | 1.04 | 1.38 | 2.26 | 2.67 | 3.39 | 4.29 |
| Halo | knight | 1.12 | 1.38 | 1.92 | 2.81 | 3.37 | 4.00 |
| Halo | outer | 1.12 | 1.37 | 1.88 | 2.83 | 3.37 | 3.99 |

## Stray check

| Scope | Ring | Median | P90 | P99 | Share flagged | Share >0.7 | Share >0.9 |
|---|---|---:|---:|---:|---:|---:|---:|
| Gironde | adjacent | 0.00 | 0.55 | 0.87 | 12.2% | 5.3% | 0.6% |
| Gironde | knight | 0.12 | 0.56 | 0.86 | 13.3% | 4.9% | 0.4% |
| Gironde | outer | 0.15 | 0.67 | 0.89 | 19.5% | 8.1% | 0.8% |
| Halo | adjacent | 0.00 | 0.56 | 0.86 | 12.8% | 5.0% | 0.5% |
| Halo | knight | 0.15 | 0.56 | 0.84 | 13.4% | 4.4% | 0.3% |
| Halo | outer | 0.17 | 0.67 | 0.88 | 20.3% | 8.1% | 0.8% |

### Flagged share by detour class

| Scope | Ring | Detour class | Edges | Flagged | Share flagged |
|---|---|---|---:|---:|---:|
| Gironde | adjacent | 1.5-2 | 12,812 | 2,444 | 19.1% |
| Gironde | adjacent | <1.5 | 39,486 | 1,186 | 3.0% |
| Gironde | adjacent | >2 | 7,158 | 3,606 | 50.4% |
| Gironde | knight | 1.5-2 | 12,345 | 3,469 | 28.1% |
| Gironde | knight | <1.5 | 40,490 | 1,589 | 3.9% |
| Gironde | knight | >2 | 3,401 | 2,407 | 70.8% |
| Gironde | outer | 1.5-2 | 11,989 | 4,984 | 41.6% |
| Gironde | outer | <1.5 | 40,839 | 3,462 | 8.5% |
| Gironde | outer | >2 | 3,058 | 2,438 | 79.7% |
| Halo | adjacent | 1.5-2 | 26,473 | 4,163 | 15.7% |
| Halo | adjacent | <1.5 | 68,881 | 1,588 | 2.3% |
| Halo | adjacent | >2 | 16,911 | 8,577 | 50.7% |
| Halo | knight | 1.5-2 | 28,214 | 6,635 | 23.5% |
| Halo | knight | <1.5 | 69,860 | 2,042 | 2.9% |
| Halo | knight | >2 | 8,526 | 5,650 | 66.3% |
| Halo | outer | 1.5-2 | 27,475 | 10,127 | 36.9% |
| Halo | outer | <1.5 | 71,030 | 5,774 | 8.1% |
| Halo | outer | >2 | 7,526 | 5,666 | 75.3% |

## Climb, separated infrastructure and energy

| Scope | Ring | Climb P10 (m/km) | Median | P90 | Separated length share P10 | Median | P90 | Energy P10 (kJ/km) | Median | P90 |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Gironde | adjacent | 0.49 | 4.02 | 17.19 | 0.0% | 0.0% | 0.0% | 56.83 | 73.70 | 119.07 |
| Gironde | knight | 0.74 | 4.59 | 16.31 | 0.0% | 0.0% | 0.0% | 60.79 | 75.94 | 113.84 |
| Gironde | outer | 0.75 | 4.64 | 16.18 | 0.0% | 0.0% | 0.0% | 61.09 | 76.06 | 112.91 |
| Halo | adjacent | 1.56 | 9.30 | 26.27 | 0.0% | 0.0% | 0.0% | 54.49 | 86.84 | 154.86 |
| Halo | knight | 2.56 | 10.40 | 23.34 | 0.0% | 0.0% | 0.0% | 62.10 | 89.99 | 141.75 |
| Halo | outer | 2.61 | 10.51 | 23.11 | 0.0% | 0.0% | 0.0% | 62.56 | 90.17 | 140.32 |

## Bike against car on the same pairs

| Scope | Ring | Pairs (car time >0) | Time ratio P10 | Median | P90 |
|---|---|---:|---:|---:|---:|
| Gironde | adjacent | 58,230 | 2.72 | 4.68 | 6.22 |
| Gironde | knight | 55,341 | 2.99 | 4.71 | 6.02 |
| Gironde | outer | 54,854 | 3.04 | 4.72 | 6.00 |
| Halo | adjacent | 112,147 | 3.19 | 5.20 | 7.01 |
| Halo | knight | 106,437 | 3.67 | 5.24 | 6.64 |
| Halo | outer | 105,859 | 3.71 | 5.25 | 6.61 |

### Path distance comparison

- Same directed pairs, excluding shared-node edges for both modes; shorter/longer requires a difference greater than 1 m. The median is bike distance / car distance; zero car distances are excluded from the ratio.

| Scope | Ring | Pairs | Bike path shorter | Bike path longer | Median distance ratio |
|---|---|---:|---:|---:|---:|
| Gironde | adjacent | 58,230 | 25.9% | 1.3% | 1.00 |
| Gironde | knight | 55,341 | 37.9% | 2.2% | 1.00 |
| Gironde | outer | 54,854 | 39.1% | 2.3% | 1.00 |
| Halo | adjacent | 112,147 | 31.3% | 1.6% | 1.00 |
| Halo | knight | 106,437 | 44.2% | 2.7% | 1.00 |
| Halo | outer | 105,859 | 45.5% | 2.8% | 1.00 |

## Timings

- `bike-edges` summary: `C:\work\phd_model\logs\2026-12-11_grid_bike_edges_summary.md`
- `bike-edges` preflight: 0.002 s
- `bike-edges` load graph and points: 0.340 s
- `bike-edges` load edge attributes: 3.632 s
- `bike-edges` search and write: 233.107 s
- `bike-edges` total stage time: 237.081 s
- `bike-report` aggregation and rendering: 0.866 s
