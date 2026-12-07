# Free-flow car speed fit (2021 pilot)

The configured radar fit adjusts cruising speed on fitted road groups using edge features clipped to each term's training range. Control delays are unchanged. Speeds are length-weighted and include delays: 3.6 × total directed length / total edge time.

| Road class | Context | Edges | Before (km/h) | After (km/h) | Change (%) |
|---|---|---:|---:|---:|---:|
| bridleway | rural | <50 | 19.94 | 19.94 | +0.0% |
| cycleway | rural | 140 | 19.87 | 19.87 | +0.0% |
| cycleway | urban | 52 | 19.08 | 19.08 | +0.0% |
| footway | rural | <50 | 19.83 | 19.83 | +0.0% |
| footway | urban | 156 | 17.93 | 17.93 | +0.0% |
| living_street | rural | 883 | 18.11 | 18.11 | +0.0% |
| living_street | urban | 4,862 | 17.37 | 17.37 | +0.0% |
| motorway | rural | 898 | 125.43 | 126.04 | +0.5% |
| motorway | urban | 315 | 96.48 | 96.92 | +0.5% |
| motorway_link | rural | 382 | 70.23 | 70.54 | +0.4% |
| motorway_link | urban | 679 | 56.02 | 56.24 | +0.4% |
| path | rural | 113 | 19.56 | 19.56 | -0.0% |
| path | urban | <50 | 18.67 | 18.67 | -0.0% |
| pedestrian | rural | <50 | 19.82 | 19.82 | +0.0% |
| pedestrian | urban | 332 | 16.33 | 16.33 | +0.0% |
| primary | rural | 21,086 | 68.05 | 67.10 | -1.4% |
| primary | urban | 18,138 | 35.19 | 37.36 | +6.2% |
| primary_link | rural | 176 | 50.73 | 49.33 | -2.8% |
| primary_link | urban | 508 | 34.21 | 37.28 | +9.0% |
| residential | rural | 80,685 | 42.60 | 42.60 | -0.0% |
| residential | urban | 207,052 | 34.36 | 34.36 | -0.0% |
| road | rural | 92 | 70.86 | 70.86 | +0.0% |
| road | urban | <50 | 39.62 | 39.62 | -0.0% |
| secondary | rural | 47,386 | 69.33 | 68.97 | -0.5% |
| secondary | urban | 41,089 | 31.08 | 35.07 | +12.8% |
| secondary_link | rural | 87 | 39.57 | 37.88 | -4.3% |
| secondary_link | urban | 360 | 22.93 | 24.66 | +7.5% |
| service | rural | 151,956 | 19.03 | 19.03 | -0.0% |
| service | urban | 175,504 | 17.25 | 17.25 | +0.0% |
| tertiary | rural | 95,854 | 69.05 | 68.24 | -1.2% |
| tertiary | urban | 48,424 | 31.52 | 32.55 | +3.2% |
| tertiary_link | rural | 113 | 45.86 | 43.51 | -5.1% |
| tertiary_link | urban | 261 | 16.17 | 16.45 | +1.7% |
| track | rural | 846 | 19.75 | 19.75 | -0.0% |
| track | urban | 378 | 18.18 | 18.18 | +0.0% |
| trunk | rural | 543 | 103.13 | 103.62 | +0.5% |
| trunk | urban | 271 | 81.77 | 82.11 | +0.4% |
| trunk_link | rural | 206 | 63.24 | 63.50 | +0.4% |
| trunk_link | urban | 310 | 49.93 | 50.10 | +0.3% |
| unclassified | rural | 225,111 | 70.73 | 70.04 | -1.0% |
| unclassified | urban | 36,323 | 36.10 | 40.70 | +12.7% |

## OSRM sampled-pair car times

Paired shortest-path times on the car pairs sampled for the OSRM network check; only pairs reachable both before and after are included. OSRM remains an independent network check, not a speed reference.

| Sampled pairs | Paired routes | Routable before | Routable after | Paired mean change (s) | Paired median change (s) |
|---:|---:|---:|---:|---:|---:|
| 1,500 | 1,471 | 1,474 | 1,473 | +5.0 | -0.2 |

Sample source: `C:\work\phd_model\data\interim\osrm\pairs.parquet`. OSRM sample graph: `C:\work\phd_model\data\base\network\2021\pilot\graph\car.npz`. Both comparison graphs use the current edges and context rule. Restricted origins/jobs cell values are not written.
