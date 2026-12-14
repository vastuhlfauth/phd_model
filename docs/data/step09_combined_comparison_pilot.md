# Trunk connector variants against the full network

- State / area: 2021 / pilot
- Origins: 200 per residents tertile (seed 20261211), using the G9d population sample.
- Cutoff: 60 minutes.
- Reference: exact heap searches on the full `car.npz` graph, including motorways, between the same 1 km representative points.
- `block5` and `block5_transit` reuse the stored full-network reference and local-grid control; only combined-car searches are rerun.
- Peak period: `am_school_term_weekday`; each graph minimises its period-specific edge times.
- Distances are straight-line between cell representative points. Each graph's pair denominator is the union of its reached pairs and the full-reference reached pairs.
- Bias and relative error use commonly reached pairs with positive reference time. Search times are measured per origin.

## Pair metrics by graph, period and distance band

| Variant | Graph | Period | Band | Reference pairs | Graph reached | Bias | Median abs. relative error | Median abs. error (min) | ±2 min | ±5 min | Ref missed (n) | Ref missed (%) | Extra (n) | Extra (%) |
|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| own_cell | combined_car | am_school_term_weekday | 1-2 km | 5170 | 5170 | 0.17% | 0.00% | 0.000 | 99.61% | 99.94% | 0 | 0.00% | 0 | 0.00% |
| own_cell | combined_car | am_school_term_weekday | 2-5 km | 35084 | 35070 | 1.96% | 0.00% | 0.000 | 98.75% | 99.71% | 14 | 0.04% | 0 | 0.00% |
| own_cell | combined_car | am_school_term_weekday | 5-10 km | 120398 | 120218 | 4.13% | 1.60% | 0.173 | 93.82% | 98.68% | 180 | 0.15% | 0 | 0.00% |
| own_cell | combined_car | am_school_term_weekday | 10-20 km | 448056 | 446645 | 5.09% | 3.29% | 0.640 | 82.89% | 96.12% | 1411 | 0.31% | 0 | 0.00% |
| own_cell | combined_car | am_school_term_weekday | 20-40 km | 1556038 | 1517901 | 5.46% | 4.32% | 1.597 | 60.46% | 93.27% | 38137 | 2.45% | 0 | 0.00% |
| own_cell | combined_car | am_school_term_weekday | 40-80 km | 1643136 | 1271845 | 4.90% | 4.39% | 2.200 | 43.82% | 94.41% | 371291 | 22.60% | 0 | 0.00% |
| own_cell | combined_car | am_school_term_weekday | 80+ km | 7555 | 4553 | 2.12% | 1.67% | 0.945 | 82.58% | 99.67% | 3002 | 39.74% | 0 | 0.00% |
| own_cell | combined_car | am_school_term_weekday | all | 3816866 | 3402831 | 5.10% | 4.13% | 1.628 | 58.86% | 94.35% | 414035 | 10.85% | 0 | 0.00% |
| control | local_grid | am_school_term_weekday | 1-2 km | 5170 | 5170 | 0.43% | 0.00% | 0.000 | 99.57% | 99.67% | 0 | 0.00% | 0 | 0.00% |
| control | local_grid | am_school_term_weekday | 2-5 km | 35084 | 35057 | 2.35% | 0.00% | 0.000 | 98.58% | 99.17% | 27 | 0.08% | 0 | 0.00% |
| control | local_grid | am_school_term_weekday | 5-10 km | 120398 | 119959 | 5.30% | 1.61% | 0.175 | 92.71% | 96.75% | 439 | 0.36% | 0 | 0.00% |
| control | local_grid | am_school_term_weekday | 10-20 km | 448056 | 441622 | 7.99% | 3.37% | 0.648 | 80.07% | 90.36% | 6434 | 1.44% | 0 | 0.00% |
| control | local_grid | am_school_term_weekday | 20-40 km | 1556038 | 1400049 | 7.93% | 4.50% | 1.647 | 57.90% | 84.59% | 155989 | 10.02% | 0 | 0.00% |
| control | local_grid | am_school_term_weekday | 40-80 km | 1643136 | 951679 | 7.79% | 4.81% | 2.467 | 40.19% | 79.19% | 691457 | 42.08% | 0 | 0.00% |
| control | local_grid | am_school_term_weekday | 80+ km | 7555 | 0 | n/a | n/a | n/a | n/a | n/a | 7555 | 100.00% | 0 | n/a |
| control | local_grid | am_school_term_weekday | all | 3816866 | 2954965 | 7.71% | 4.31% | 1.620 | 57.50% | 84.41% | 861901 | 22.58% | 0 | 0.00% |
| own_cell | combined_car | free_flow | 1-2 km | 5170 | 5170 | 0.23% | 0.00% | 0.000 | 99.40% | 99.92% | 0 | 0.00% | 0 | 0.00% |
| own_cell | combined_car | free_flow | 2-5 km | 35095 | 35085 | 2.18% | 0.00% | 0.000 | 98.24% | 99.65% | 10 | 0.03% | 0 | 0.00% |
| own_cell | combined_car | free_flow | 5-10 km | 120628 | 120410 | 4.64% | 1.69% | 0.182 | 92.21% | 98.37% | 218 | 0.18% | 0 | 0.00% |
| own_cell | combined_car | free_flow | 10-20 km | 450929 | 449226 | 5.71% | 3.48% | 0.676 | 80.66% | 95.75% | 1703 | 0.38% | 0 | 0.00% |
| own_cell | combined_car | free_flow | 20-40 km | 1589732 | 1573165 | 6.16% | 4.86% | 1.750 | 56.16% | 91.81% | 16567 | 1.04% | 0 | 0.00% |
| own_cell | combined_car | free_flow | 40-80 km | 2282452 | 1779122 | 5.51% | 4.96% | 2.453 | 37.26% | 91.84% | 503330 | 22.05% | 0 | 0.00% |
| own_cell | combined_car | free_flow | 80+ km | 29889 | 15603 | 2.95% | 2.60% | 1.441 | 68.04% | 98.84% | 14286 | 47.80% | 0 | 0.00% |
| own_cell | combined_car | free_flow | all | 4515324 | 3979210 | 5.71% | 4.69% | 1.909 | 52.05% | 92.58% | 536114 | 11.87% | 0 | 0.00% |
| control | local_grid | free_flow | 1-2 km | 5170 | 5170 | 0.54% | 0.00% | 0.000 | 99.32% | 99.65% | 0 | 0.00% | 0 | 0.00% |
| control | local_grid | free_flow | 2-5 km | 35095 | 35057 | 2.80% | 0.00% | 0.000 | 97.91% | 99.06% | 38 | 0.11% | 0 | 0.00% |
| control | local_grid | free_flow | 5-10 km | 120628 | 119959 | 6.85% | 1.70% | 0.182 | 90.67% | 95.40% | 669 | 0.55% | 0 | 0.00% |
| control | local_grid | free_flow | 10-20 km | 450929 | 441631 | 11.68% | 3.57% | 0.682 | 76.70% | 86.75% | 9298 | 2.06% | 0 | 0.00% |
| control | local_grid | free_flow | 20-40 km | 1589732 | 1400162 | 12.02% | 5.22% | 1.884 | 52.09% | 76.35% | 189570 | 11.92% | 0 | 0.00% |
| control | local_grid | free_flow | 40-80 km | 2282452 | 951890 | 10.20% | 5.80% | 2.924 | 33.57% | 70.42% | 1330562 | 58.30% | 0 | 0.00% |
| control | local_grid | free_flow | 80+ km | 29889 | 0 | n/a | n/a | n/a | n/a | n/a | 29889 | 100.00% | 0 | n/a |
| control | local_grid | free_flow | all | 4515324 | 2955298 | 11.04% | 4.96% | 1.871 | 52.02% | 77.09% | 1560026 | 34.55% | 0 | 0.00% |
| block5 | combined_car | am_school_term_weekday | 1-2 km | 5170 | 5170 | 0.03% | 0.00% | 0.000 | 99.98% | 100.00% | 0 | 0.00% | 0 | 0.00% |
| block5 | combined_car | am_school_term_weekday | 2-5 km | 35084 | 35074 | 1.60% | 0.00% | 0.000 | 99.65% | 99.96% | 10 | 0.03% | 0 | 0.00% |
| block5 | combined_car | am_school_term_weekday | 5-10 km | 120398 | 120253 | 3.19% | 1.12% | 0.128 | 97.59% | 99.66% | 145 | 0.12% | 0 | 0.00% |
| block5 | combined_car | am_school_term_weekday | 10-20 km | 448056 | 447085 | 3.63% | 2.47% | 0.493 | 91.76% | 99.22% | 971 | 0.22% | 0 | 0.00% |
| block5 | combined_car | am_school_term_weekday | 20-40 km | 1556038 | 1540313 | 3.89% | 3.02% | 1.112 | 75.56% | 97.77% | 15725 | 1.01% | 0 | 0.00% |
| block5 | combined_car | am_school_term_weekday | 40-80 km | 1643136 | 1382931 | 3.22% | 2.60% | 1.333 | 68.71% | 97.44% | 260205 | 15.84% | 0 | 0.00% |
| block5 | combined_car | am_school_term_weekday | 80+ km | 7555 | 6175 | 0.77% | 0.44% | 0.260 | 97.64% | 100.00% | 1380 | 18.27% | 0 | 0.00% |
| block5 | combined_car | am_school_term_weekday | all | 3816866 | 3538430 | 3.54% | 2.71% | 1.027 | 76.00% | 97.92% | 278436 | 7.29% | 0 | 0.00% |
| block5 | combined_car | free_flow | 1-2 km | 5170 | 5170 | 0.03% | 0.00% | 0.000 | 99.98% | 100.00% | 0 | 0.00% | 0 | 0.00% |
| block5 | combined_car | free_flow | 2-5 km | 35095 | 35090 | 1.58% | 0.00% | 0.000 | 99.64% | 99.96% | 5 | 0.01% | 0 | 0.00% |
| block5 | combined_car | free_flow | 5-10 km | 120628 | 120476 | 3.13% | 1.00% | 0.112 | 97.80% | 99.67% | 152 | 0.13% | 0 | 0.00% |
| block5 | combined_car | free_flow | 10-20 km | 450929 | 449901 | 3.53% | 2.35% | 0.466 | 92.52% | 99.26% | 1028 | 0.23% | 0 | 0.00% |
| block5 | combined_car | free_flow | 20-40 km | 1589732 | 1581461 | 3.72% | 2.81% | 1.014 | 78.42% | 97.79% | 8271 | 0.52% | 0 | 0.00% |
| block5 | combined_car | free_flow | 40-80 km | 2282452 | 1991621 | 2.77% | 2.05% | 1.042 | 74.83% | 97.87% | 290831 | 12.74% | 0 | 0.00% |
| block5 | combined_car | free_flow | 80+ km | 29889 | 24083 | 0.88% | 0.46% | 0.266 | 96.47% | 100.00% | 5806 | 19.43% | 0 | 0.00% |
| block5 | combined_car | free_flow | all | 4515324 | 4209231 | 3.19% | 2.32% | 0.900 | 79.10% | 98.07% | 306093 | 6.78% | 0 | 0.00% |
| block5_transit | combined_car | am_school_term_weekday | 1-2 km | 5170 | 5170 | 0.03% | 0.00% | 0.000 | 99.98% | 100.00% | 0 | 0.00% | 0 | 0.00% |
| block5_transit | combined_car | am_school_term_weekday | 2-5 km | 35084 | 35077 | 1.47% | 0.00% | 0.000 | 99.73% | 99.99% | 7 | 0.02% | 0 | 0.00% |
| block5_transit | combined_car | am_school_term_weekday | 5-10 km | 120398 | 120347 | 2.59% | 0.87% | 0.098 | 98.44% | 99.93% | 51 | 0.04% | 0 | 0.00% |
| block5_transit | combined_car | am_school_term_weekday | 10-20 km | 448056 | 447376 | 2.95% | 2.10% | 0.422 | 94.32% | 99.74% | 680 | 0.15% | 0 | 0.00% |
| block5_transit | combined_car | am_school_term_weekday | 20-40 km | 1556038 | 1544015 | 2.99% | 2.45% | 0.903 | 83.80% | 99.16% | 12023 | 0.77% | 0 | 0.00% |
| block5_transit | combined_car | am_school_term_weekday | 40-80 km | 1643136 | 1456524 | 2.26% | 1.89% | 0.962 | 83.06% | 99.38% | 186612 | 11.36% | 0 | 0.00% |
| block5_transit | combined_car | am_school_term_weekday | 80+ km | 7555 | 6347 | 0.68% | 0.25% | 0.137 | 98.63% | 100.00% | 1208 | 15.99% | 0 | 0.00% |
| block5_transit | combined_car | am_school_term_weekday | all | 3816866 | 3616285 | 2.65% | 2.10% | 0.813 | 85.50% | 99.35% | 200581 | 5.26% | 0 | 0.00% |
| block5_transit | combined_car | free_flow | 1-2 km | 5170 | 5170 | 0.03% | 0.00% | 0.000 | 99.98% | 100.00% | 0 | 0.00% | 0 | 0.00% |
| block5_transit | combined_car | free_flow | 2-5 km | 35095 | 35093 | 1.46% | 0.00% | 0.000 | 99.72% | 99.99% | 2 | 0.01% | 0 | 0.00% |
| block5_transit | combined_car | free_flow | 5-10 km | 120628 | 120570 | 2.54% | 0.76% | 0.087 | 98.64% | 99.93% | 58 | 0.05% | 0 | 0.00% |
| block5_transit | combined_car | free_flow | 10-20 km | 450929 | 450195 | 2.88% | 2.00% | 0.399 | 94.93% | 99.72% | 734 | 0.16% | 0 | 0.00% |
| block5_transit | combined_car | free_flow | 20-40 km | 1589732 | 1583937 | 2.87% | 2.29% | 0.826 | 86.24% | 98.98% | 5795 | 0.36% | 0 | 0.00% |
| block5_transit | combined_car | free_flow | 40-80 km | 2282452 | 2072403 | 2.01% | 1.58% | 0.806 | 86.09% | 99.35% | 210049 | 9.20% | 0 | 0.00% |
| block5_transit | combined_car | free_flow | 80+ km | 29889 | 25104 | 0.74% | 0.29% | 0.164 | 97.71% | 100.00% | 4785 | 16.01% | 0 | 0.00% |
| block5_transit | combined_car | free_flow | all | 4515324 | 4293901 | 2.42% | 1.82% | 0.724 | 87.63% | 99.28% | 221423 | 4.90% | 0 | 0.00% |

## Combined-graph error by residents tertile

| Variant | Period | Tertile | Band | Reference pairs | Graph reached | Bias | Median abs. relative error | Median abs. error (min) | ±2 min | ±5 min | Ref missed (n) | Ref missed (%) | Extra (n) | Extra (%) |
|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| own_cell | am_school_term_weekday | dense | 1-2 km | 1753 | 1753 | 0.31% | 0.00% | 0.000 | 99.49% | 99.83% | 0 | 0.00% | 0 | 0.00% |
| own_cell | am_school_term_weekday | dense | 2-5 km | 12029 | 12025 | 3.01% | 0.00% | 0.000 | 97.82% | 99.32% | 4 | 0.03% | 0 | 0.00% |
| own_cell | am_school_term_weekday | dense | 5-10 km | 41154 | 41101 | 5.76% | 3.42% | 0.411 | 88.02% | 97.34% | 53 | 0.13% | 0 | 0.00% |
| own_cell | am_school_term_weekday | dense | 10-20 km | 153398 | 152836 | 6.97% | 4.87% | 1.041 | 70.58% | 92.45% | 562 | 0.37% | 0 | 0.00% |
| own_cell | am_school_term_weekday | dense | 20-40 km | 535053 | 515862 | 6.57% | 5.39% | 2.068 | 48.37% | 89.18% | 19191 | 3.59% | 0 | 0.00% |
| own_cell | am_school_term_weekday | dense | 40-80 km | 523476 | 388138 | 5.27% | 4.77% | 2.393 | 38.53% | 93.63% | 135338 | 25.85% | 0 | 0.00% |
| own_cell | am_school_term_weekday | dense | 80+ km | 3855 | 2223 | 2.27% | 1.75% | 0.972 | 80.16% | 99.46% | 1632 | 42.33% | 0 | 0.00% |
| own_cell | am_school_term_weekday | dense | all | 1271252 | 1114472 | 6.08% | 4.97% | 1.993 | 50.15% | 91.63% | 156780 | 12.33% | 0 | 0.00% |
| own_cell | am_school_term_weekday | intermediate | 1-2 km | 1785 | 1785 | 0.01% | 0.00% | 0.000 | 100.00% | 100.00% | 0 | 0.00% | 0 | 0.00% |
| own_cell | am_school_term_weekday | intermediate | 2-5 km | 11909 | 11905 | 1.36% | 0.00% | 0.000 | 99.58% | 99.99% | 4 | 0.03% | 0 | 0.00% |
| own_cell | am_school_term_weekday | intermediate | 5-10 km | 41030 | 40996 | 3.06% | 1.00% | 0.104 | 97.31% | 99.50% | 34 | 0.08% | 0 | 0.00% |
| own_cell | am_school_term_weekday | intermediate | 10-20 km | 152125 | 151813 | 4.10% | 2.80% | 0.534 | 89.54% | 98.23% | 312 | 0.21% | 0 | 0.00% |
| own_cell | am_school_term_weekday | intermediate | 20-40 km | 529776 | 520552 | 4.89% | 3.95% | 1.433 | 65.95% | 95.63% | 9224 | 1.74% | 0 | 0.00% |
| own_cell | am_school_term_weekday | intermediate | 40-80 km | 580807 | 456778 | 4.83% | 4.30% | 2.158 | 45.03% | 94.63% | 124029 | 21.35% | 0 | 0.00% |
| own_cell | am_school_term_weekday | intermediate | 80+ km | 2350 | 1530 | 1.97% | 1.61% | 0.868 | 84.31% | 100.00% | 820 | 34.89% | 0 | 0.00% |
| own_cell | am_school_term_weekday | intermediate | all | 1320250 | 1185827 | 4.65% | 3.86% | 1.504 | 62.42% | 95.77% | 134423 | 10.18% | 0 | 0.00% |
| own_cell | am_school_term_weekday | sparse | 1-2 km | 1632 | 1632 | 0.20% | 0.00% | 0.000 | 99.33% | 100.00% | 0 | 0.00% | 0 | 0.00% |
| own_cell | am_school_term_weekday | sparse | 2-5 km | 11146 | 11140 | 1.47% | 0.00% | 0.000 | 98.86% | 99.82% | 6 | 0.05% | 0 | 0.00% |
| own_cell | am_school_term_weekday | sparse | 5-10 km | 38214 | 38121 | 3.52% | 0.00% | 0.000 | 96.30% | 99.22% | 93 | 0.24% | 0 | 0.00% |
| own_cell | am_school_term_weekday | sparse | 10-20 km | 142533 | 141996 | 4.13% | 2.45% | 0.452 | 89.03% | 97.81% | 537 | 0.38% | 0 | 0.00% |
| own_cell | am_school_term_weekday | sparse | 20-40 km | 491209 | 481487 | 4.87% | 3.70% | 1.328 | 67.47% | 95.10% | 9722 | 1.98% | 0 | 0.00% |
| own_cell | am_school_term_weekday | sparse | 40-80 km | 538853 | 426929 | 4.64% | 4.12% | 2.071 | 47.34% | 94.89% | 111924 | 20.77% | 0 | 0.00% |
| own_cell | am_school_term_weekday | sparse | 80+ km | 1350 | 800 | 1.98% | 1.69% | 0.953 | 86.00% | 99.62% | 550 | 40.74% | 0 | 0.00% |
| own_cell | am_school_term_weekday | sparse | all | 1225364 | 1102532 | 4.60% | 3.63% | 1.397 | 63.84% | 95.57% | 122832 | 10.02% | 0 | 0.00% |
| own_cell | free_flow | dense | 1-2 km | 1753 | 1753 | 0.43% | 0.00% | 0.000 | 99.37% | 99.77% | 0 | 0.00% | 0 | 0.00% |
| own_cell | free_flow | dense | 2-5 km | 12037 | 12031 | 3.52% | 0.00% | 0.000 | 96.63% | 99.15% | 6 | 0.05% | 0 | 0.00% |
| own_cell | free_flow | dense | 5-10 km | 41246 | 41190 | 6.88% | 3.74% | 0.427 | 84.70% | 96.60% | 56 | 0.14% | 0 | 0.00% |
| own_cell | free_flow | dense | 10-20 km | 154717 | 153941 | 8.14% | 5.56% | 1.156 | 66.49% | 91.72% | 776 | 0.50% | 0 | 0.00% |
| own_cell | free_flow | dense | 20-40 km | 549448 | 543039 | 7.55% | 6.23% | 2.261 | 43.96% | 87.05% | 6409 | 1.17% | 0 | 0.00% |
| own_cell | free_flow | dense | 40-80 km | 831943 | 640815 | 5.99% | 5.43% | 2.658 | 31.70% | 89.98% | 191128 | 22.97% | 0 | 0.00% |
| own_cell | free_flow | dense | 80+ km | 18629 | 9605 | 3.18% | 2.72% | 1.504 | 64.54% | 98.42% | 9024 | 48.44% | 0 | 0.00% |
| own_cell | free_flow | dense | all | 1610307 | 1402908 | 6.80% | 5.62% | 2.309 | 42.71% | 89.38% | 207399 | 12.88% | 0 | 0.00% |
| own_cell | free_flow | intermediate | 1-2 km | 1785 | 1785 | 0.02% | 0.00% | 0.000 | 99.89% | 100.00% | 0 | 0.00% | 0 | 0.00% |
| own_cell | free_flow | intermediate | 2-5 km | 11910 | 11910 | 1.42% | 0.00% | 0.000 | 99.41% | 99.99% | 0 | 0.00% | 0 | 0.00% |
| own_cell | free_flow | intermediate | 5-10 km | 41107 | 41065 | 3.28% | 1.04% | 0.107 | 96.57% | 99.38% | 42 | 0.10% | 0 | 0.00% |
| own_cell | free_flow | intermediate | 10-20 km | 152956 | 152597 | 4.42% | 2.92% | 0.553 | 88.39% | 98.18% | 359 | 0.23% | 0 | 0.00% |
| own_cell | free_flow | intermediate | 20-40 km | 540183 | 535732 | 5.44% | 4.36% | 1.555 | 61.77% | 94.78% | 4451 | 0.82% | 0 | 0.00% |
| own_cell | free_flow | intermediate | 40-80 km | 752587 | 590424 | 5.32% | 4.79% | 2.389 | 39.15% | 92.83% | 162163 | 21.55% | 0 | 0.00% |
| own_cell | free_flow | intermediate | 80+ km | 6901 | 3716 | 2.57% | 2.40% | 1.347 | 74.22% | 99.62% | 3185 | 46.15% | 0 | 0.00% |
| own_cell | free_flow | intermediate | all | 1507897 | 1337697 | 5.15% | 4.32% | 1.723 | 56.32% | 94.52% | 170200 | 11.29% | 0 | 0.00% |
| own_cell | free_flow | sparse | 1-2 km | 1632 | 1632 | 0.23% | 0.00% | 0.000 | 98.90% | 100.00% | 0 | 0.00% | 0 | 0.00% |
| own_cell | free_flow | sparse | 2-5 km | 11148 | 11144 | 1.54% | 0.00% | 0.000 | 98.71% | 99.83% | 4 | 0.04% | 0 | 0.00% |
| own_cell | free_flow | sparse | 5-10 km | 38275 | 38155 | 3.69% | 0.01% | 0.001 | 95.63% | 99.20% | 120 | 0.31% | 0 | 0.00% |
| own_cell | free_flow | sparse | 10-20 km | 143256 | 142688 | 4.47% | 2.56% | 0.475 | 87.69% | 97.50% | 568 | 0.40% | 0 | 0.00% |
| own_cell | free_flow | sparse | 20-40 km | 500101 | 494394 | 5.41% | 4.10% | 1.461 | 63.47% | 93.83% | 5707 | 1.14% | 0 | 0.00% |
| own_cell | free_flow | sparse | 40-80 km | 697922 | 547883 | 5.15% | 4.60% | 2.281 | 41.73% | 92.96% | 150039 | 21.50% | 0 | 0.00% |
| own_cell | free_flow | sparse | 80+ km | 4359 | 2282 | 2.56% | 2.17% | 1.212 | 72.70% | 99.34% | 2077 | 47.65% | 0 | 0.00% |
| own_cell | free_flow | sparse | all | 1397120 | 1238605 | 5.08% | 4.09% | 1.627 | 58.03% | 94.11% | 158515 | 11.35% | 0 | 0.00% |
| block5 | am_school_term_weekday | dense | 1-2 km | 1753 | 1753 | 0.05% | 0.00% | 0.000 | 99.94% | 100.00% | 0 | 0.00% | 0 | 0.00% |
| block5 | am_school_term_weekday | dense | 2-5 km | 12029 | 12025 | 2.24% | 0.00% | 0.000 | 99.33% | 99.98% | 4 | 0.03% | 0 | 0.00% |
| block5 | am_school_term_weekday | dense | 5-10 km | 41154 | 41123 | 3.68% | 2.25% | 0.276 | 96.40% | 99.74% | 31 | 0.08% | 0 | 0.00% |
| block5 | am_school_term_weekday | dense | 10-20 km | 153398 | 153037 | 4.00% | 2.93% | 0.628 | 88.45% | 99.22% | 361 | 0.24% | 0 | 0.00% |
| block5 | am_school_term_weekday | dense | 20-40 km | 535053 | 527921 | 3.97% | 3.12% | 1.186 | 73.13% | 97.43% | 7132 | 1.33% | 0 | 0.00% |
| block5 | am_school_term_weekday | dense | 40-80 km | 523476 | 440143 | 2.92% | 2.31% | 1.174 | 73.01% | 97.78% | 83333 | 15.92% | 0 | 0.00% |
| block5 | am_school_term_weekday | dense | 80+ km | 3855 | 3249 | 0.65% | 0.26% | 0.148 | 98.95% | 100.00% | 606 | 15.72% | 0 | 0.00% |
| block5 | am_school_term_weekday | dense | all | 1271252 | 1179785 | 3.54% | 2.71% | 1.044 | 76.27% | 97.91% | 91467 | 7.20% | 0 | 0.00% |
| block5 | am_school_term_weekday | intermediate | 1-2 km | 1785 | 1785 | -0.00% | 0.00% | 0.000 | 100.00% | 100.00% | 0 | 0.00% | 0 | 0.00% |
| block5 | am_school_term_weekday | intermediate | 2-5 km | 11909 | 11908 | 1.31% | 0.00% | 0.000 | 99.88% | 100.00% | 1 | 0.01% | 0 | 0.00% |
| block5 | am_school_term_weekday | intermediate | 5-10 km | 41030 | 41006 | 2.79% | 0.87% | 0.094 | 98.47% | 99.76% | 24 | 0.06% | 0 | 0.00% |
| block5 | am_school_term_weekday | intermediate | 10-20 km | 152125 | 151916 | 3.44% | 2.44% | 0.465 | 93.68% | 99.47% | 209 | 0.14% | 0 | 0.00% |
| block5 | am_school_term_weekday | intermediate | 20-40 km | 529776 | 526061 | 3.84% | 3.08% | 1.120 | 76.53% | 98.33% | 3715 | 0.70% | 0 | 0.00% |
| block5 | am_school_term_weekday | intermediate | 40-80 km | 580807 | 488710 | 3.38% | 2.76% | 1.418 | 66.92% | 97.18% | 92097 | 15.86% | 0 | 0.00% |
| block5 | am_school_term_weekday | intermediate | 80+ km | 2350 | 1853 | 0.97% | 0.64% | 0.379 | 96.71% | 100.00% | 497 | 21.15% | 0 | 0.00% |
| block5 | am_school_term_weekday | intermediate | all | 1320250 | 1223707 | 3.54% | 2.80% | 1.062 | 75.85% | 98.08% | 96543 | 7.31% | 0 | 0.00% |
| block5 | am_school_term_weekday | sparse | 1-2 km | 1632 | 1632 | 0.03% | 0.00% | 0.000 | 100.00% | 100.00% | 0 | 0.00% | 0 | 0.00% |
| block5 | am_school_term_weekday | sparse | 2-5 km | 11146 | 11141 | 1.20% | 0.00% | 0.000 | 99.75% | 99.90% | 5 | 0.04% | 0 | 0.00% |
| block5 | am_school_term_weekday | sparse | 5-10 km | 38214 | 38124 | 3.10% | 0.00% | 0.000 | 97.90% | 99.47% | 90 | 0.24% | 0 | 0.00% |
| block5 | am_school_term_weekday | sparse | 10-20 km | 142533 | 142132 | 3.43% | 2.02% | 0.391 | 93.28% | 98.97% | 401 | 0.28% | 0 | 0.00% |
| block5 | am_school_term_weekday | sparse | 20-40 km | 491209 | 486331 | 3.86% | 2.83% | 1.011 | 77.16% | 97.55% | 4878 | 0.99% | 0 | 0.00% |
| block5 | am_school_term_weekday | sparse | 40-80 km | 538853 | 454078 | 3.35% | 2.70% | 1.381 | 66.47% | 97.37% | 84775 | 15.73% | 0 | 0.00% |
| block5 | am_school_term_weekday | sparse | 80+ km | 1350 | 1073 | 0.82% | 0.13% | 0.073 | 95.25% | 100.00% | 277 | 20.52% | 0 | 0.00% |
| block5 | am_school_term_weekday | sparse | all | 1225364 | 1134938 | 3.54% | 2.60% | 0.962 | 75.88% | 97.75% | 90426 | 7.38% | 0 | 0.00% |
| block5 | free_flow | dense | 1-2 km | 1753 | 1753 | 0.05% | 0.00% | 0.000 | 99.94% | 100.00% | 0 | 0.00% | 0 | 0.00% |
| block5 | free_flow | dense | 2-5 km | 12037 | 12036 | 2.20% | 0.00% | 0.000 | 99.34% | 99.98% | 1 | 0.01% | 0 | 0.00% |
| block5 | free_flow | dense | 5-10 km | 41246 | 41209 | 3.54% | 2.01% | 0.250 | 96.92% | 99.77% | 37 | 0.09% | 0 | 0.00% |
| block5 | free_flow | dense | 10-20 km | 154717 | 154260 | 3.86% | 2.76% | 0.571 | 89.66% | 99.26% | 457 | 0.30% | 0 | 0.00% |
| block5 | free_flow | dense | 20-40 km | 549448 | 546675 | 3.75% | 2.83% | 1.044 | 77.22% | 97.52% | 2773 | 0.50% | 0 | 0.00% |
| block5 | free_flow | dense | 40-80 km | 831943 | 736216 | 2.45% | 1.80% | 0.909 | 78.94% | 98.39% | 95727 | 11.51% | 0 | 0.00% |
| block5 | free_flow | dense | 80+ km | 18629 | 15228 | 0.83% | 0.44% | 0.248 | 96.45% | 99.99% | 3401 | 18.26% | 0 | 0.00% |
| block5 | free_flow | dense | all | 1610307 | 1507911 | 3.07% | 2.19% | 0.873 | 80.28% | 98.23% | 102396 | 6.36% | 0 | 0.00% |
| block5 | free_flow | intermediate | 1-2 km | 1785 | 1785 | -0.00% | 0.00% | 0.000 | 100.00% | 100.00% | 0 | 0.00% | 0 | 0.00% |
| block5 | free_flow | intermediate | 2-5 km | 11910 | 11910 | 1.31% | 0.00% | 0.000 | 99.83% | 100.00% | 0 | 0.00% | 0 | 0.00% |
| block5 | free_flow | intermediate | 5-10 km | 41107 | 41086 | 2.77% | 0.85% | 0.092 | 98.54% | 99.74% | 21 | 0.05% | 0 | 0.00% |
| block5 | free_flow | intermediate | 10-20 km | 152956 | 152761 | 3.35% | 2.31% | 0.439 | 94.34% | 99.47% | 195 | 0.13% | 0 | 0.00% |
| block5 | free_flow | intermediate | 20-40 km | 540183 | 537984 | 3.66% | 2.85% | 1.024 | 79.55% | 98.17% | 2199 | 0.41% | 0 | 0.00% |
| block5 | free_flow | intermediate | 40-80 km | 752587 | 652557 | 2.94% | 2.23% | 1.122 | 73.08% | 97.45% | 100030 | 13.29% | 0 | 0.00% |
| block5 | free_flow | intermediate | 80+ km | 6901 | 5407 | 1.01% | 0.71% | 0.397 | 97.17% | 100.00% | 1494 | 21.65% | 0 | 0.00% |
| block5 | free_flow | intermediate | all | 1507897 | 1403958 | 3.23% | 2.43% | 0.927 | 78.98% | 98.05% | 103939 | 6.89% | 0 | 0.00% |
| block5 | free_flow | sparse | 1-2 km | 1632 | 1632 | 0.04% | 0.00% | 0.000 | 100.00% | 100.00% | 0 | 0.00% | 0 | 0.00% |
| block5 | free_flow | sparse | 2-5 km | 11148 | 11144 | 1.21% | 0.00% | 0.000 | 99.75% | 99.90% | 4 | 0.04% | 0 | 0.00% |
| block5 | free_flow | sparse | 5-10 km | 38275 | 38181 | 3.08% | 0.00% | 0.000 | 97.94% | 99.48% | 94 | 0.25% | 0 | 0.00% |
| block5 | free_flow | sparse | 10-20 km | 143256 | 142880 | 3.37% | 1.97% | 0.380 | 93.67% | 99.03% | 376 | 0.26% | 0 | 0.00% |
| block5 | free_flow | sparse | 20-40 km | 500101 | 496802 | 3.75% | 2.73% | 0.967 | 78.52% | 97.69% | 3299 | 0.66% | 0 | 0.00% |
| block5 | free_flow | sparse | 40-80 km | 697922 | 602848 | 2.97% | 2.24% | 1.128 | 71.69% | 97.68% | 95074 | 13.62% | 0 | 0.00% |
| block5 | free_flow | sparse | 80+ km | 4359 | 3448 | 0.88% | 0.32% | 0.189 | 95.45% | 100.00% | 911 | 20.90% | 0 | 0.00% |
| block5 | free_flow | sparse | all | 1397120 | 1297362 | 3.29% | 2.35% | 0.895 | 77.85% | 97.91% | 99758 | 7.14% | 0 | 0.00% |
| block5_transit | am_school_term_weekday | dense | 1-2 km | 1753 | 1753 | 0.05% | 0.00% | 0.000 | 99.94% | 100.00% | 0 | 0.00% | 0 | 0.00% |
| block5_transit | am_school_term_weekday | dense | 2-5 km | 12029 | 12026 | 2.16% | 0.00% | 0.000 | 99.36% | 100.00% | 3 | 0.02% | 0 | 0.00% |
| block5_transit | am_school_term_weekday | dense | 5-10 km | 41154 | 41133 | 3.35% | 2.08% | 0.258 | 96.95% | 99.94% | 21 | 0.05% | 0 | 0.00% |
| block5_transit | am_school_term_weekday | dense | 10-20 km | 153398 | 153088 | 3.47% | 2.66% | 0.568 | 90.91% | 99.68% | 310 | 0.20% | 0 | 0.00% |
| block5_transit | am_school_term_weekday | dense | 20-40 km | 535053 | 529051 | 3.20% | 2.63% | 0.995 | 80.38% | 98.81% | 6002 | 1.12% | 0 | 0.00% |
| block5_transit | am_school_term_weekday | dense | 40-80 km | 523476 | 460712 | 2.22% | 1.81% | 0.933 | 83.36% | 99.19% | 62764 | 11.99% | 0 | 0.00% |
| block5_transit | am_school_term_weekday | dense | 80+ km | 3855 | 3330 | 0.57% | 0.23% | 0.133 | 99.49% | 100.00% | 525 | 13.62% | 0 | 0.00% |
| block5_transit | am_school_term_weekday | dense | all | 1271252 | 1201627 | 2.84% | 2.21% | 0.872 | 83.71% | 99.12% | 69625 | 5.48% | 0 | 0.00% |
| block5_transit | am_school_term_weekday | intermediate | 1-2 km | 1785 | 1785 | -0.00% | 0.00% | 0.000 | 100.00% | 100.00% | 0 | 0.00% | 0 | 0.00% |
| block5_transit | am_school_term_weekday | intermediate | 2-5 km | 11909 | 11908 | 1.22% | 0.00% | 0.000 | 99.95% | 100.00% | 1 | 0.01% | 0 | 0.00% |
| block5_transit | am_school_term_weekday | intermediate | 5-10 km | 41030 | 41014 | 2.37% | 0.69% | 0.070 | 99.20% | 99.99% | 16 | 0.04% | 0 | 0.00% |
| block5_transit | am_school_term_weekday | intermediate | 10-20 km | 152125 | 151938 | 2.87% | 2.09% | 0.400 | 95.76% | 99.90% | 187 | 0.12% | 0 | 0.00% |
| block5_transit | am_school_term_weekday | intermediate | 20-40 km | 529776 | 526604 | 3.03% | 2.55% | 0.924 | 84.17% | 99.46% | 3172 | 0.60% | 0 | 0.00% |
| block5_transit | am_school_term_weekday | intermediate | 40-80 km | 580807 | 513702 | 2.37% | 2.05% | 1.049 | 81.66% | 99.43% | 67105 | 11.55% | 0 | 0.00% |
| block5_transit | am_school_term_weekday | intermediate | 80+ km | 2350 | 1895 | 0.89% | 0.55% | 0.298 | 97.89% | 100.00% | 455 | 19.36% | 0 | 0.00% |
| block5_transit | am_school_term_weekday | intermediate | all | 1320250 | 1249314 | 2.69% | 2.22% | 0.855 | 85.24% | 99.52% | 70936 | 5.37% | 0 | 0.00% |
| block5_transit | am_school_term_weekday | sparse | 1-2 km | 1632 | 1632 | 0.03% | 0.00% | 0.000 | 100.00% | 100.00% | 0 | 0.00% | 0 | 0.00% |
| block5_transit | am_school_term_weekday | sparse | 2-5 km | 11146 | 11143 | 1.00% | 0.00% | 0.000 | 99.90% | 99.96% | 3 | 0.03% | 0 | 0.00% |
| block5_transit | am_school_term_weekday | sparse | 5-10 km | 38214 | 38200 | 2.01% | 0.00% | 0.000 | 99.24% | 99.85% | 14 | 0.04% | 0 | 0.00% |
| block5_transit | am_school_term_weekday | sparse | 10-20 km | 142533 | 142350 | 2.49% | 1.56% | 0.302 | 96.47% | 99.64% | 183 | 0.13% | 0 | 0.00% |
| block5_transit | am_school_term_weekday | sparse | 20-40 km | 491209 | 488360 | 2.72% | 2.15% | 0.780 | 87.11% | 99.20% | 2849 | 0.58% | 0 | 0.00% |
| block5_transit | am_school_term_weekday | sparse | 40-80 km | 538853 | 482110 | 2.17% | 1.79% | 0.918 | 84.27% | 99.49% | 56743 | 10.53% | 0 | 0.00% |
| block5_transit | am_school_term_weekday | sparse | 80+ km | 1350 | 1122 | 0.63% | 0.02% | 0.010 | 97.33% | 100.00% | 228 | 16.89% | 0 | 0.00% |
| block5_transit | am_school_term_weekday | sparse | all | 1225364 | 1165344 | 2.42% | 1.86% | 0.719 | 87.63% | 99.41% | 60020 | 4.90% | 0 | 0.00% |
| block5_transit | free_flow | dense | 1-2 km | 1753 | 1753 | 0.05% | 0.00% | 0.000 | 99.94% | 100.00% | 0 | 0.00% | 0 | 0.00% |
| block5_transit | free_flow | dense | 2-5 km | 12037 | 12037 | 2.12% | 0.00% | 0.000 | 99.38% | 100.00% | 0 | 0.00% | 0 | 0.00% |
| block5_transit | free_flow | dense | 5-10 km | 41246 | 41219 | 3.22% | 1.85% | 0.231 | 97.46% | 99.95% | 27 | 0.07% | 0 | 0.00% |
| block5_transit | free_flow | dense | 10-20 km | 154717 | 154314 | 3.35% | 2.48% | 0.518 | 91.94% | 99.66% | 403 | 0.26% | 0 | 0.00% |
| block5_transit | free_flow | dense | 20-40 km | 549448 | 547160 | 3.04% | 2.39% | 0.880 | 84.08% | 98.54% | 2288 | 0.42% | 0 | 0.00% |
| block5_transit | free_flow | dense | 40-80 km | 831943 | 759307 | 1.91% | 1.44% | 0.730 | 86.87% | 99.26% | 72636 | 8.73% | 0 | 0.00% |
| block5_transit | free_flow | dense | 80+ km | 18629 | 15957 | 0.68% | 0.25% | 0.144 | 97.72% | 100.00% | 2672 | 14.34% | 0 | 0.00% |
| block5_transit | free_flow | dense | all | 1610307 | 1532281 | 2.48% | 1.81% | 0.729 | 86.90% | 99.07% | 78026 | 4.85% | 0 | 0.00% |
| block5_transit | free_flow | intermediate | 1-2 km | 1785 | 1785 | -0.00% | 0.00% | 0.000 | 100.00% | 100.00% | 0 | 0.00% | 0 | 0.00% |
| block5_transit | free_flow | intermediate | 2-5 km | 11910 | 11910 | 1.22% | 0.00% | 0.000 | 99.90% | 100.00% | 0 | 0.00% | 0 | 0.00% |
| block5_transit | free_flow | intermediate | 5-10 km | 41107 | 41094 | 2.35% | 0.65% | 0.069 | 99.27% | 99.98% | 13 | 0.03% | 0 | 0.00% |
| block5_transit | free_flow | intermediate | 10-20 km | 152956 | 152783 | 2.79% | 1.98% | 0.381 | 96.35% | 99.89% | 173 | 0.11% | 0 | 0.00% |
| block5_transit | free_flow | intermediate | 20-40 km | 540183 | 538338 | 2.89% | 2.38% | 0.853 | 86.82% | 99.24% | 1845 | 0.34% | 0 | 0.00% |
| block5_transit | free_flow | intermediate | 40-80 km | 752587 | 680120 | 2.11% | 1.71% | 0.873 | 85.14% | 99.34% | 72467 | 9.63% | 0 | 0.00% |
| block5_transit | free_flow | intermediate | 80+ km | 6901 | 5559 | 0.93% | 0.57% | 0.298 | 97.97% | 100.00% | 1342 | 19.45% | 0 | 0.00% |
| block5_transit | free_flow | intermediate | all | 1507897 | 1432057 | 2.47% | 1.94% | 0.761 | 87.57% | 99.39% | 75840 | 5.03% | 0 | 0.00% |
| block5_transit | free_flow | sparse | 1-2 km | 1632 | 1632 | 0.04% | 0.00% | 0.000 | 100.00% | 100.00% | 0 | 0.00% | 0 | 0.00% |
| block5_transit | free_flow | sparse | 2-5 km | 11148 | 11146 | 1.00% | 0.00% | 0.000 | 99.90% | 99.96% | 2 | 0.02% | 0 | 0.00% |
| block5_transit | free_flow | sparse | 5-10 km | 38275 | 38257 | 2.00% | 0.00% | 0.000 | 99.25% | 99.84% | 18 | 0.05% | 0 | 0.00% |
| block5_transit | free_flow | sparse | 10-20 km | 143256 | 143098 | 2.46% | 1.52% | 0.292 | 96.64% | 99.59% | 158 | 0.11% | 0 | 0.00% |
| block5_transit | free_flow | sparse | 20-40 km | 500101 | 498439 | 2.67% | 2.09% | 0.750 | 87.98% | 99.18% | 1662 | 0.33% | 0 | 0.00% |
| block5_transit | free_flow | sparse | 40-80 km | 697922 | 632976 | 2.01% | 1.60% | 0.814 | 86.20% | 99.46% | 64946 | 9.31% | 0 | 0.00% |
| block5_transit | free_flow | sparse | 80+ km | 4359 | 3588 | 0.72% | 0.11% | 0.064 | 97.24% | 100.00% | 771 | 17.69% | 0 | 0.00% |
| block5_transit | free_flow | sparse | all | 1397120 | 1329563 | 2.29% | 1.73% | 0.689 | 88.53% | 99.39% | 67557 | 4.84% | 0 | 0.00% |

## Runtime and settled nodes per origin

| Variant | Graph | Period | Origins | Mean ms/origin | Mean settled nodes | Graph nodes | Directed edges | Graph memory (MiB) |
|---|---|---|---:|---:|---:|---:|---:|---:|
| own_cell | combined_car | am_school_term_weekday | 600 | 25.755 | 6312.123 | 27082 | 514035 | 34.935 |
| reference | full_network | am_school_term_weekday | 600 | 104.892 | 114308.958 | 436183 | 992213 | 69.907 |
| control | local_grid | am_school_term_weekday | 600 | 24.026 | 4925.942 | 25189 | 510882 | 21.040 |
| own_cell | combined_car | free_flow | 600 | 27.543 | 7514.545 | 27082 | 514035 | 34.935 |
| reference | full_network | free_flow | 600 | 132.015 | 142284.318 | 436183 | 992213 | 58.552 |
| control | local_grid | free_flow | 600 | 24.378 | 4926.497 | 25189 | 510882 | 21.040 |
| block5 | combined_car | am_school_term_weekday | 600 | 27.290 | 6579.983 | 27082 | 530838 | 36.057 |
| block5 | combined_car | free_flow | 600 | 30.660 | 7937.727 | 27082 | 530838 | 36.057 |
| block5_transit | combined_car | am_school_term_weekday | 600 | 5.960 | 7187.745 | 30135 | 629207 | 42.694 |
| block5_transit | combined_car | free_flow | 600 | 6.785 | 8633.882 | 30135 | 629207 | 42.694 |

## Graph size

| Variant | Connectors | Nodes | Directed edges | Memory (MiB) |
|---|---:|---:|---:|---:|
| own_cell | 836 | 27082 | 514035 | 34.935 |
| block5 | 17639 | 27082 | 530838 | 36.057 |
| block5_transit | 18624 | 30135 | 629207 | 42.694 |

## Transit points by mode and geography

Transit cells are routing-only; Gironde uses cell-centroid membership, and halo counts are the remaining cells in the pilot network area.

| Scope | Car only | Bike only | Both |
|---|---:|---:|---:|
| Gironde | 0 | 1084 | 384 |
| halo | 0 | 2557 | 2669 |

## Grid-edge and memory change from transit points

| Mode | Previous edges | Current edges | Change | Previous memory (MiB) | Current memory (MiB) | Change (MiB) |
|---|---:|---:|---:|---:|---:|---:|
| car | 510882 | 608266 | +97384 | 21.040 | 25.010 | +3.970 |
| bike | 504620 | 726417 | +221797 | 20.789 | 29.826 | +9.037 |

## Pairs more than 10 minutes slower than the full network

| Variant | Pairs |
|---|---:|
| block5 | 8681 |
| block5_transit | 809 |

## Twenty largest shared-reach time differences at free flow

Only pairs reached by both the full network and the compared graph are ranked, by absolute time difference. Misses are counted by band above. Times are minutes; SCC flags identify cell endpoints outside the combined largest SCC.

| Variant | Origin cell | Destination cell | Full-network min | Combined min | Straight km | Origin outside SCC | Destination outside SCC |
|---|---:|---:|---:|---:|---:|---|---|
| own_cell | 244603429 | 244003429 | 5.72 | 57.94 | 5.57 | no | no |
| own_cell | 244603428 | 244003429 | 5.72 | 57.95 | 5.57 | no | no |
| own_cell | 244603429 | 243903428 | 8.85 | 56.96 | 7.18 | no | no |
| own_cell | 244603428 | 243903428 | 8.86 | 56.96 | 7.17 | no | no |
| own_cell | 244603429 | 243803428 | 9.17 | 56.85 | 7.26 | no | no |
| own_cell | 244603428 | 243803428 | 9.17 | 56.85 | 7.25 | no | no |
| own_cell | 244603429 | 243903427 | 9.94 | 57.05 | 7.31 | no | no |
| own_cell | 244603428 | 243903427 | 9.94 | 57.05 | 7.31 | no | no |
| own_cell | 244603429 | 243803427 | 10.39 | 56.18 | 8.05 | no | no |
| own_cell | 244603428 | 243803427 | 10.40 | 56.19 | 8.05 | no | no |
| own_cell | 244603429 | 244003432 | 11.55 | 56.99 | 6.26 | no | no |
| own_cell | 244603428 | 244003432 | 11.55 | 56.99 | 6.26 | no | no |
| own_cell | 244603429 | 243803430 | 9.27 | 54.71 | 7.54 | no | no |
| own_cell | 244603428 | 243803430 | 9.27 | 54.72 | 7.54 | no | no |
| own_cell | 244603429 | 244003431 | 11.17 | 56.62 | 6.44 | no | no |
| own_cell | 244603428 | 244003431 | 11.18 | 56.62 | 6.44 | no | no |
| own_cell | 245003430 | 244003429 | 8.59 | 53.07 | 10.48 | no | no |
| own_cell | 244603429 | 243803431 | 9.83 | 54.28 | 7.90 | no | no |
| own_cell | 244603429 | 243903431 | 10.34 | 54.80 | 7.61 | no | no |
| own_cell | 244603428 | 243803431 | 9.83 | 54.29 | 7.90 | no | no |
| block5 | 244603429 | 244003429 | 5.72 | 57.94 | 5.57 | no | no |
| block5 | 244603428 | 244003429 | 5.72 | 57.95 | 5.57 | no | no |
| block5 | 244603429 | 243903428 | 8.85 | 56.96 | 7.18 | no | no |
| block5 | 244603428 | 243903428 | 8.86 | 56.96 | 7.17 | no | no |
| block5 | 244603429 | 243803428 | 9.17 | 56.85 | 7.26 | no | no |
| block5 | 244603428 | 243803428 | 9.17 | 56.85 | 7.25 | no | no |
| block5 | 244603429 | 243903427 | 9.94 | 57.05 | 7.31 | no | no |
| block5 | 244603428 | 243903427 | 9.94 | 57.05 | 7.31 | no | no |
| block5 | 244603429 | 243803427 | 10.39 | 56.18 | 8.05 | no | no |
| block5 | 244603428 | 243803427 | 10.40 | 56.19 | 8.05 | no | no |
| block5 | 244603429 | 244003432 | 11.55 | 56.99 | 6.26 | no | no |
| block5 | 244603428 | 244003432 | 11.55 | 56.99 | 6.26 | no | no |
| block5 | 244603429 | 243803430 | 9.27 | 54.71 | 7.54 | no | no |
| block5 | 244603428 | 243803430 | 9.27 | 54.72 | 7.54 | no | no |
| block5 | 244603429 | 244003431 | 11.17 | 56.62 | 6.44 | no | no |
| block5 | 244603428 | 244003431 | 11.18 | 56.62 | 6.44 | no | no |
| block5 | 245003430 | 244003429 | 8.59 | 53.07 | 10.48 | no | no |
| block5 | 244603429 | 243803431 | 9.83 | 54.28 | 7.90 | no | no |
| block5 | 244603429 | 243903431 | 10.34 | 54.80 | 7.61 | no | no |
| block5 | 244603428 | 243803431 | 9.83 | 54.29 | 7.90 | no | no |
| block5_transit | 243403469 | 247103451 | 41.55 | 58.11 | 41.23 | no | no |
| block5_transit | 248903479 | 247103451 | 40.39 | 56.34 | 32.92 | no | no |
| block5_transit | 245103479 | 247103451 | 38.17 | 53.98 | 34.91 | no | no |
| block5_transit | 245203486 | 247103451 | 40.87 | 56.62 | 40.48 | no | no |
| block5_transit | 243503465 | 247103451 | 38.48 | 54.14 | 38.64 | no | no |
| block5_transit | 246203483 | 247103451 | 37.97 | 53.53 | 33.34 | no | no |
| block5_transit | 248903478 | 247103451 | 41.32 | 56.85 | 32.82 | no | no |
| block5_transit | 245003485 | 247103451 | 38.43 | 53.86 | 39.55 | no | no |
| block5_transit | 245003487 | 247103451 | 41.28 | 56.70 | 41.83 | no | no |
| block5_transit | 248703478 | 247103451 | 39.06 | 54.45 | 31.58 | no | no |
| block5_transit | 248603479 | 247103451 | 37.58 | 52.97 | 31.72 | no | no |
| block5_transit | 248203474 | 247103451 | 28.57 | 43.91 | 25.50 | no | no |
| block5_transit | 247703488 | 247103451 | 39.24 | 54.49 | 37.96 | no | no |
| block5_transit | 248103480 | 247103451 | 37.31 | 52.55 | 30.62 | no | no |
| block5_transit | 248103479 | 247103451 | 36.85 | 51.93 | 29.96 | no | no |
| block5_transit | 243903466 | 247103451 | 35.18 | 50.21 | 35.63 | no | no |
| block5_transit | 247003487 | 247103451 | 42.48 | 57.49 | 36.31 | no | no |
| block5_transit | 248303479 | 247103451 | 36.87 | 51.87 | 30.57 | no | no |
| block5_transit | 245503437 | 247103451 | 39.56 | 54.53 | 20.97 | no | no |
| block5_transit | 244103476 | 247103451 | 42.81 | 57.77 | 39.33 | no | no |
