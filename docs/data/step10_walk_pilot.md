# Step 10 walk pilot: 2021 / pilot

- Scenario / resolution: baseline / 200 m, free_flow, cutoff 2700 s.
- Reference body mass: 74 kg; door-to-door equals the network (no terminal legs).
- Origins (Gironde residents' 200 m cells): 55,256; resident points flagged incl. halo: 59,345; cells sharing a foot node: 32,602.
- National estimate: 2,300,000 200 m origins, scaled linearly.

## Run time

| ms/origin | Search time (s) | Cutoff-hit share | National estimate (h) |
|---:|---:|---:|---:|
| 3.752 | 207.3 | 100.0% | 2.4 |

## Output sizes and national estimates

| Product | Pilot rows | Pilot MB | Estimated national MB | Maximum curve-bin indices |
|---|---:|---:|---:|---|
| od | 22,132,476 | 136.006 | 5661.2 | {'distance': 15, 'time': 44, 'energy': 72} |
| curves | 53,462,232 | 215.294 | 8961.5 | {'distance': 15, 'time': 44, 'energy': 72} |
| nearest | 1,071,783 | 6.289 | 261.8 | {'distance': 15, 'time': 44, 'energy': 72} |

## Overflow check

- Rows overflowing 0.1 kJ in uint16 (limit 6,553.5 kJ): 0.
- Maximum stored O-D energy: 723.9 kJ; nearest: 693.4 kJ.
- Maximum stored O-D distance: 3,910 m of 655,350 m; nearest: 3,870 m.
- Maximum stored O-D time: 2,700 s.

## Jobs within 15, 30 and 45 minutes on foot by residents tertile

| Minutes | Residents tertile | Origins | P10 jobs | Median jobs | P90 jobs |
|---:|---|---:|---:|---:|---:|
| 15 | low | 18,419 | 2.4 | 21.9 | 186.6 |
| 15 | middle | 18,419 | 7.3 | 43.4 | 345.2 |
| 15 | high | 18,418 | 35.1 | 290.3 | 2836.6 |
| 30 | low | 18,419 | 16.6 | 133.3 | 896.9 |
| 30 | middle | 18,419 | 38.5 | 221.1 | 1425.4 |
| 30 | high | 18,418 | 148.6 | 1086.0 | 12937.6 |
| 45 | low | 18,419 | 55.3 | 378.2 | 2227.4 |
| 45 | middle | 18,419 | 108.9 | 591.5 | 3034.8 |
| 45 | high | 18,418 | 341.0 | 2263.4 | 34021.5 |

## Nearest service or nature class on foot

Shares are of Gironde residents (200 m cells weighted by population); the median is over origins reaching the type within the cutoff.

| Type | Within 5 min | Within 10 min | Within 15 min | Median minutes |
|---|---:|---:|---:|---:|
| Primary school | 27.3% | 58.8% | 75.6% | 17.00 |
| Lower secondary | 7.5% | 23.4% | 38.2% | 23.83 |
| Upper secondary | 6.0% | 16.2% | 24.5% | 24.83 |
| University | 1.4% | 4.9% | 10.0% | 25.17 |
| Childcare | 15.1% | 36.1% | 51.3% | 21.83 |
| Large food stores | 12.8% | 34.9% | 50.5% | 21.50 |
| Convenience stores | 6.0% | 14.9% | 23.1% | 24.33 |
| Employment and public-service desks | 2.4% | 6.9% | 13.3% | 28.00 |
| Town hall | 8.8% | 22.7% | 38.1% | 19.33 |
| Bank | 16.1% | 35.1% | 48.3% | 21.83 |
| Post office | 11.9% | 34.2% | 53.2% | 21.83 |
| Hospital | 2.9% | 9.1% | 17.5% | 24.83 |
| General practitioner | 31.6% | 56.8% | 70.2% | 18.83 |
| Ophthalmologist | 5.1% | 16.4% | 29.3% | 23.67 |
| Dentist | 23.5% | 48.0% | 62.4% | 19.67 |
| Sports | 7.5% | 26.2% | 47.5% | 21.17 |
| Restaurants | 49.9% | 73.1% | 83.3% | 13.83 |
| forest | 43.7% | 67.8% | 80.8% | 3.33 |
| park | 27.6% | 49.8% | 58.4% | 18.17 |
| sea_beach | 1.0% | 1.9% | 2.7% | 17.83 |
| river | 5.7% | 13.1% | 20.5% | 21.17 |

## Self-pair detour

Self distance is 104.3 m times the origin's median detour (network over straight distance to reached adjacent cells); time at v0 and energy at the flat rate. The mean distance remains TODO(confirm).

| Min | P10 | P25 | Median | P75 | P90 | Max | Origins |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 0.996 | 1.014 | 1.130 | 1.348 | 1.683 | 2.277 | 28.141 | 54,820 |

- Pilot median detour (fallback value): 1.3481.
- Origins on the fallback: 436; first 10: [1199917509, 1201417577, 1201717584, 1202017571, 1202117558, 1202117561, 1202217574, 1202317556, 1202517556, 1202717513] (full list in `C:\work\phd_model\data\interim\od\state=2021\area=pilot\scenario=baseline\mode=walk\walk_intra_detour.parquet`, column `fallback`).

## Product validation

- Fixed seed: 2021; origins: 50; status: passed.
