# Step 6/12 car-cost rerun check (2021, pilot)

- Saved baseline: `C:\work\phd_model\data\interim\pre_rerun_1215`
- Changed-edge rounding: one ULP at the stored `time_s` floating-point precision (epsilon ≤ 2.22e-16 × max(1, |time|)).
- Counts below 50 are suppressed. Peak factors are length-weighted applied factors; missing factors use 1.0.

## Free-flow costs

| Case | Road class | Context | Edges | Changed | Changed (%) | Max |Δt| (s) | Speed before (km/h) | Speed after (km/h) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Free flow | ALL | all | 1,161,645 | 534,916 | 46.048 | 0.331849 | 42.48 | 42.47 |
| Free flow | cycleway | rural | 140 | suppressed | 0.000 | 0.000000 | 19.87 | 19.87 |
| Free flow | cycleway | urban | 52 | suppressed | 0.000 | 0.000000 | 19.08 | 19.08 |
| Free flow | footway | urban | 156 | suppressed | 0.000 | 0.000000 | 17.93 | 17.93 |
| Free flow | living_street | rural | 883 | suppressed | 0.000 | 0.000000 | 18.11 | 18.11 |
| Free flow | living_street | urban | 4,862 | suppressed | 0.000 | 0.000000 | 17.37 | 17.37 |
| Free flow | motorway | rural | 898 | suppressed | 0.000 | 0.000000 | 126.04 | 126.04 |
| Free flow | motorway | urban | 315 | suppressed | 0.000 | 0.000000 | 96.92 | 96.92 |
| Free flow | motorway_link | rural | 382 | suppressed | 0.000 | 0.000000 | 70.54 | 70.54 |
| Free flow | motorway_link | urban | 679 | suppressed | 0.000 | 0.000000 | 56.24 | 56.24 |
| Free flow | path | rural | 113 | suppressed | 0.000 | 0.000000 | 19.56 | 19.56 |
| Free flow | pedestrian | urban | 332 | suppressed | 0.000 | 0.000000 | 16.33 | 16.33 |
| Free flow | primary | rural | 21,086 | 21,086 | 100.000 | 0.096354 | 67.10 | 67.10 |
| Free flow | primary | urban | 18,138 | 18,138 | 100.000 | 0.062267 | 37.36 | 37.35 |
| Free flow | primary_link | rural | 176 | 176 | 100.000 | 0.013717 | 49.33 | 49.33 |
| Free flow | primary_link | urban | 508 | 508 | 100.000 | 0.047166 | 37.28 | 37.26 |
| Free flow | residential | rural | 80,685 | suppressed | 0.000 | 0.000000 | 42.60 | 42.60 |
| Free flow | residential | urban | 207,052 | suppressed | 0.000 | 0.000000 | 34.36 | 34.36 |
| Free flow | road | rural | 92 | suppressed | 0.000 | 0.000000 | 70.86 | 70.86 |
| Free flow | secondary | rural | 47,386 | 47,386 | 100.000 | 0.168041 | 68.97 | 68.96 |
| Free flow | secondary | urban | 41,089 | 41,089 | 100.000 | 0.092244 | 35.07 | 35.06 |
| Free flow | secondary_link | rural | 87 | 87 | 100.000 | 0.003708 | 37.88 | 37.88 |
| Free flow | secondary_link | urban | 360 | 360 | 100.000 | 0.020495 | 24.66 | 24.66 |
| Free flow | service | rural | 151,956 | suppressed | 0.000 | 0.000000 | 19.03 | 19.03 |
| Free flow | service | urban | 175,504 | suppressed | 0.000 | 0.000000 | 17.25 | 17.25 |
| Free flow | tertiary | rural | 95,854 | 95,854 | 100.000 | 0.290079 | 68.24 | 68.24 |
| Free flow | tertiary | urban | 48,424 | 48,424 | 100.000 | 0.222220 | 32.55 | 32.54 |
| Free flow | tertiary_link | rural | 113 | 113 | 100.000 | 0.002775 | 43.51 | 43.51 |
| Free flow | tertiary_link | urban | 261 | 261 | 100.000 | 0.019722 | 16.45 | 16.45 |
| Free flow | track | rural | 846 | suppressed | 0.000 | 0.000000 | 19.75 | 19.75 |
| Free flow | track | urban | 378 | suppressed | 0.000 | 0.000000 | 18.18 | 18.18 |
| Free flow | trunk | rural | 543 | suppressed | 0.000 | 0.000000 | 103.62 | 103.62 |
| Free flow | trunk | urban | 271 | suppressed | 0.000 | 0.000000 | 82.11 | 82.11 |
| Free flow | trunk_link | rural | 206 | suppressed | 0.000 | 0.000000 | 63.50 | 63.50 |
| Free flow | trunk_link | urban | 310 | suppressed | 0.000 | 0.000000 | 50.10 | 50.10 |
| Free flow | unclassified | rural | 225,111 | 225,111 | 100.000 | 0.331849 | 70.04 | 70.04 |
| Free flow | unclassified | urban | 36,323 | 36,323 | 100.000 | 0.060092 | 40.70 | 40.68 |

## Six peak-period costs and applied factors

| Case | Road class | Context | Edges | Changed | Changed (%) | Max |Δt| (s) | Speed before (km/h) | Speed after (km/h) | Peak factor before | Peak factor after |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| AM peak school-term-weekday | ALL | all | 1,161,645 | 536,845 | 46.214 | 0.537485 | 42.42 | 42.42 | 1.002472 | 1.002471 |
| AM peak school-term-weekday | cycleway | rural | 140 | suppressed | 0.000 | 0.000000 | 19.87 | 19.87 | 1.000000 | 1.000000 |
| AM peak school-term-weekday | cycleway | urban | 52 | suppressed | 0.000 | 0.000000 | 19.08 | 19.08 | 1.000000 | 1.000000 |
| AM peak school-term-weekday | footway | urban | 156 | suppressed | 0.000 | 0.000000 | 17.93 | 17.93 | 1.000000 | 1.000000 |
| AM peak school-term-weekday | living_street | rural | 883 | suppressed | 0.000 | 0.000000 | 18.11 | 18.11 | 1.000000 | 1.000000 |
| AM peak school-term-weekday | living_street | urban | 4,862 | suppressed | 0.000 | 0.000000 | 17.37 | 17.37 | 1.000000 | 1.000000 |
| AM peak school-term-weekday | motorway | rural | 898 | 419 | 46.659 | 0.537485 | 110.02 | 110.03 | 1.140461 | 1.140435 |
| AM peak school-term-weekday | motorway | urban | 315 | 243 | 77.143 | 0.100880 | 67.67 | 67.67 | 1.401829 | 1.401801 |
| AM peak school-term-weekday | motorway_link | rural | 382 | 185 | 48.429 | 0.075312 | 56.42 | 56.42 | 1.246649 | 1.246670 |
| AM peak school-term-weekday | motorway_link | urban | 679 | 526 | 77.467 | 0.066788 | 38.69 | 38.69 | 1.426808 | 1.426784 |
| AM peak school-term-weekday | path | rural | 113 | suppressed | 0.000 | 0.000000 | 19.56 | 19.56 | 1.000000 | 1.000000 |
| AM peak school-term-weekday | pedestrian | urban | 332 | suppressed | 0.000 | 0.000000 | 16.33 | 16.33 | 1.000000 | 1.000000 |
| AM peak school-term-weekday | primary | rural | 21,086 | 21,086 | 100.000 | 0.096354 | 67.10 | 67.10 | 1.000000 | 1.000000 |
| AM peak school-term-weekday | primary | urban | 18,138 | 18,138 | 100.000 | 0.062267 | 37.36 | 37.35 | 1.000000 | 1.000000 |
| AM peak school-term-weekday | primary_link | rural | 176 | 176 | 100.000 | 0.013717 | 49.33 | 49.33 | 1.000000 | 1.000000 |
| AM peak school-term-weekday | primary_link | urban | 508 | 508 | 100.000 | 0.047166 | 37.28 | 37.26 | 1.000000 | 1.000000 |
| AM peak school-term-weekday | residential | rural | 80,685 | suppressed | 0.000 | 0.000000 | 42.60 | 42.60 | 1.000000 | 1.000000 |
| AM peak school-term-weekday | residential | urban | 207,052 | suppressed | 0.000 | 0.000000 | 34.36 | 34.36 | 1.000000 | 1.000000 |
| AM peak school-term-weekday | road | rural | 92 | suppressed | 0.000 | 0.000000 | 70.86 | 70.86 | 1.000000 | 1.000000 |
| AM peak school-term-weekday | secondary | rural | 47,386 | 47,386 | 100.000 | 0.168041 | 68.97 | 68.96 | 1.000000 | 1.000000 |
| AM peak school-term-weekday | secondary | urban | 41,089 | 41,089 | 100.000 | 0.092244 | 35.07 | 35.06 | 1.000000 | 1.000000 |
| AM peak school-term-weekday | secondary_link | rural | 87 | 87 | 100.000 | 0.003708 | 37.88 | 37.88 | 1.000000 | 1.000000 |
| AM peak school-term-weekday | secondary_link | urban | 360 | 360 | 100.000 | 0.020495 | 24.66 | 24.66 | 1.000000 | 1.000000 |
| AM peak school-term-weekday | service | rural | 151,956 | suppressed | 0.000 | 0.000000 | 19.03 | 19.03 | 1.000000 | 1.000000 |
| AM peak school-term-weekday | service | urban | 175,504 | suppressed | 0.000 | 0.000000 | 17.25 | 17.25 | 1.000000 | 1.000000 |
| AM peak school-term-weekday | tertiary | rural | 95,854 | 95,854 | 100.000 | 0.290079 | 68.24 | 68.24 | 1.000000 | 1.000000 |
| AM peak school-term-weekday | tertiary | urban | 48,424 | 48,424 | 100.000 | 0.222220 | 32.55 | 32.54 | 1.000000 | 1.000000 |
| AM peak school-term-weekday | tertiary_link | rural | 113 | 113 | 100.000 | 0.002775 | 43.51 | 43.51 | 1.000000 | 1.000000 |
| AM peak school-term-weekday | tertiary_link | urban | 261 | 261 | 100.000 | 0.019722 | 16.45 | 16.45 | 1.000000 | 1.000000 |
| AM peak school-term-weekday | track | rural | 846 | suppressed | 0.000 | 0.000000 | 19.75 | 19.75 | 1.000000 | 1.000000 |
| AM peak school-term-weekday | track | urban | 378 | suppressed | 0.000 | 0.000000 | 18.18 | 18.18 | 1.000000 | 1.000000 |
| AM peak school-term-weekday | trunk | rural | 543 | 160 | 29.466 | 0.104888 | 94.36 | 94.36 | 1.091356 | 1.091353 |
| AM peak school-term-weekday | trunk | urban | 271 | 133 | 49.077 | 0.079829 | 60.54 | 60.54 | 1.308061 | 1.308094 |
| AM peak school-term-weekday | trunk_link | rural | 206 | 55 | 26.699 | 0.043415 | 56.76 | 56.76 | 1.115038 | 1.115028 |
| AM peak school-term-weekday | trunk_link | urban | 310 | 208 | 67.097 | 0.025283 | 35.84 | 35.84 | 1.369253 | 1.369255 |
| AM peak school-term-weekday | unclassified | rural | 225,111 | 225,111 | 100.000 | 0.331849 | 70.04 | 70.04 | 1.000000 | 1.000000 |
| AM peak school-term-weekday | unclassified | urban | 36,323 | 36,323 | 100.000 | 0.060092 | 40.70 | 40.68 | 1.000000 | 1.000000 |
| AM peak school-holiday-weekday | ALL | all | 1,161,645 | 536,756 | 46.207 | 0.331849 | 42.46 | 42.46 | 1.000622 | 1.000622 |
| AM peak school-holiday-weekday | cycleway | rural | 140 | suppressed | 0.000 | 0.000000 | 19.87 | 19.87 | 1.000000 | 1.000000 |
| AM peak school-holiday-weekday | cycleway | urban | 52 | suppressed | 0.000 | 0.000000 | 19.08 | 19.08 | 1.000000 | 1.000000 |
| AM peak school-holiday-weekday | footway | urban | 156 | suppressed | 0.000 | 0.000000 | 17.93 | 17.93 | 1.000000 | 1.000000 |
| AM peak school-holiday-weekday | living_street | rural | 883 | suppressed | 0.000 | 0.000000 | 18.11 | 18.11 | 1.000000 | 1.000000 |
| AM peak school-holiday-weekday | living_street | urban | 4,862 | suppressed | 0.000 | 0.000000 | 17.37 | 17.37 | 1.000000 | 1.000000 |
| AM peak school-holiday-weekday | motorway | rural | 898 | 401 | 44.655 | 0.208407 | 121.17 | 121.17 | 1.039101 | 1.039096 |
| AM peak school-holiday-weekday | motorway | urban | 315 | 239 | 75.873 | 0.026739 | 88.22 | 88.22 | 1.091781 | 1.091774 |
| AM peak school-holiday-weekday | motorway_link | rural | 382 | 176 | 46.073 | 0.020726 | 66.91 | 66.91 | 1.053782 | 1.053787 |
| AM peak school-holiday-weekday | motorway_link | urban | 679 | 520 | 76.583 | 0.015812 | 51.36 | 51.36 | 1.090255 | 1.090250 |
| AM peak school-holiday-weekday | path | rural | 113 | suppressed | 0.000 | 0.000000 | 19.56 | 19.56 | 1.000000 | 1.000000 |
| AM peak school-holiday-weekday | pedestrian | urban | 332 | suppressed | 0.000 | 0.000000 | 16.33 | 16.33 | 1.000000 | 1.000000 |
| AM peak school-holiday-weekday | primary | rural | 21,086 | 21,086 | 100.000 | 0.096354 | 67.10 | 67.10 | 1.000000 | 1.000000 |
| AM peak school-holiday-weekday | primary | urban | 18,138 | 18,138 | 100.000 | 0.062267 | 37.36 | 37.35 | 1.000000 | 1.000000 |
| AM peak school-holiday-weekday | primary_link | rural | 176 | 176 | 100.000 | 0.013717 | 49.33 | 49.33 | 1.000000 | 1.000000 |
| AM peak school-holiday-weekday | primary_link | urban | 508 | 508 | 100.000 | 0.047166 | 37.28 | 37.26 | 1.000000 | 1.000000 |
| AM peak school-holiday-weekday | residential | rural | 80,685 | suppressed | 0.000 | 0.000000 | 42.60 | 42.60 | 1.000000 | 1.000000 |
| AM peak school-holiday-weekday | residential | urban | 207,052 | suppressed | 0.000 | 0.000000 | 34.36 | 34.36 | 1.000000 | 1.000000 |
| AM peak school-holiday-weekday | road | rural | 92 | suppressed | 0.000 | 0.000000 | 70.86 | 70.86 | 1.000000 | 1.000000 |
| AM peak school-holiday-weekday | secondary | rural | 47,386 | 47,386 | 100.000 | 0.168041 | 68.97 | 68.96 | 1.000000 | 1.000000 |
| AM peak school-holiday-weekday | secondary | urban | 41,089 | 41,089 | 100.000 | 0.092244 | 35.07 | 35.06 | 1.000000 | 1.000000 |
| AM peak school-holiday-weekday | secondary_link | rural | 87 | 87 | 100.000 | 0.003708 | 37.88 | 37.88 | 1.000000 | 1.000000 |
| AM peak school-holiday-weekday | secondary_link | urban | 360 | 360 | 100.000 | 0.020495 | 24.66 | 24.66 | 1.000000 | 1.000000 |
| AM peak school-holiday-weekday | service | rural | 151,956 | suppressed | 0.000 | 0.000000 | 19.03 | 19.03 | 1.000000 | 1.000000 |
| AM peak school-holiday-weekday | service | urban | 175,504 | suppressed | 0.000 | 0.000000 | 17.25 | 17.25 | 1.000000 | 1.000000 |
| AM peak school-holiday-weekday | tertiary | rural | 95,854 | 95,854 | 100.000 | 0.290079 | 68.24 | 68.24 | 1.000000 | 1.000000 |
| AM peak school-holiday-weekday | tertiary | urban | 48,424 | 48,424 | 100.000 | 0.222220 | 32.55 | 32.54 | 1.000000 | 1.000000 |
| AM peak school-holiday-weekday | tertiary_link | rural | 113 | 113 | 100.000 | 0.002775 | 43.51 | 43.51 | 1.000000 | 1.000000 |
| AM peak school-holiday-weekday | tertiary_link | urban | 261 | 261 | 100.000 | 0.019722 | 16.45 | 16.45 | 1.000000 | 1.000000 |
| AM peak school-holiday-weekday | track | rural | 846 | suppressed | 0.000 | 0.000000 | 19.75 | 19.75 | 1.000000 | 1.000000 |
| AM peak school-holiday-weekday | track | urban | 378 | suppressed | 0.000 | 0.000000 | 18.18 | 18.18 | 1.000000 | 1.000000 |
| AM peak school-holiday-weekday | trunk | rural | 543 | 130 | 23.941 | 0.031263 | 100.79 | 100.79 | 1.026562 | 1.026561 |
| AM peak school-holiday-weekday | trunk | urban | 271 | 128 | 47.232 | 0.025250 | 76.25 | 76.25 | 1.067825 | 1.067834 |
| AM peak school-holiday-weekday | trunk_link | rural | 206 | suppressed | 23.301 | 0.010627 | 62.00 | 62.00 | 1.023404 | 1.023403 |
| AM peak school-holiday-weekday | trunk_link | urban | 310 | 198 | 63.871 | 0.005817 | 46.40 | 46.40 | 1.074304 | 1.074303 |
| AM peak school-holiday-weekday | unclassified | rural | 225,111 | 225,111 | 100.000 | 0.331849 | 70.04 | 70.04 | 1.000000 | 1.000000 |
| AM peak school-holiday-weekday | unclassified | urban | 36,323 | 36,323 | 100.000 | 0.060092 | 40.70 | 40.68 | 1.000000 | 1.000000 |
| PM peak school-term-weekday | ALL | all | 1,161,645 | 535,709 | 46.116 | 0.331849 | 42.42 | 42.42 | 1.002729 | 1.002729 |
| PM peak school-term-weekday | cycleway | rural | 140 | suppressed | 0.000 | 0.000000 | 19.87 | 19.87 | 1.000000 | 1.000000 |
| PM peak school-term-weekday | cycleway | urban | 52 | suppressed | 0.000 | 0.000000 | 19.08 | 19.08 | 1.000000 | 1.000000 |
| PM peak school-term-weekday | footway | urban | 156 | suppressed | 0.000 | 0.000000 | 17.93 | 17.93 | 1.000000 | 1.000000 |
| PM peak school-term-weekday | living_street | rural | 883 | suppressed | 0.000 | 0.000000 | 18.11 | 18.11 | 1.000000 | 1.000000 |
| PM peak school-term-weekday | living_street | urban | 4,862 | suppressed | 0.000 | 0.000000 | 17.37 | 17.37 | 1.000000 | 1.000000 |
| PM peak school-term-weekday | motorway | rural | 898 | 241 | 26.837 | 0.295525 | 107.57 | 107.57 | 1.167313 | 1.167295 |
| PM peak school-term-weekday | motorway | urban | 315 | 105 | 33.333 | 0.068918 | 64.93 | 64.93 | 1.455776 | 1.455747 |
| PM peak school-term-weekday | motorway_link | rural | 382 | 149 | 39.005 | 0.044698 | 56.38 | 56.38 | 1.251260 | 1.251242 |
| PM peak school-term-weekday | motorway_link | urban | 679 | 133 | 19.588 | 0.052127 | 40.89 | 40.89 | 1.359240 | 1.359214 |
| PM peak school-term-weekday | path | rural | 113 | suppressed | 0.000 | 0.000000 | 19.56 | 19.56 | 1.000000 | 1.000000 |
| PM peak school-term-weekday | pedestrian | urban | 332 | suppressed | 0.000 | 0.000000 | 16.33 | 16.33 | 1.000000 | 1.000000 |
| PM peak school-term-weekday | primary | rural | 21,086 | 21,086 | 100.000 | 0.096354 | 67.10 | 67.10 | 1.000000 | 1.000000 |
| PM peak school-term-weekday | primary | urban | 18,138 | 18,138 | 100.000 | 0.062267 | 37.36 | 37.35 | 1.000000 | 1.000000 |
| PM peak school-term-weekday | primary_link | rural | 176 | 176 | 100.000 | 0.013717 | 49.33 | 49.33 | 1.000000 | 1.000000 |
| PM peak school-term-weekday | primary_link | urban | 508 | 508 | 100.000 | 0.047166 | 37.28 | 37.26 | 1.000000 | 1.000000 |
| PM peak school-term-weekday | residential | rural | 80,685 | suppressed | 0.000 | 0.000000 | 42.60 | 42.60 | 1.000000 | 1.000000 |
| PM peak school-term-weekday | residential | urban | 207,052 | suppressed | 0.000 | 0.000000 | 34.36 | 34.36 | 1.000000 | 1.000000 |
| PM peak school-term-weekday | road | rural | 92 | suppressed | 0.000 | 0.000000 | 70.86 | 70.86 | 1.000000 | 1.000000 |
| PM peak school-term-weekday | secondary | rural | 47,386 | 47,386 | 100.000 | 0.168041 | 68.97 | 68.96 | 1.000000 | 1.000000 |
| PM peak school-term-weekday | secondary | urban | 41,089 | 41,089 | 100.000 | 0.092244 | 35.07 | 35.06 | 1.000000 | 1.000000 |
| PM peak school-term-weekday | secondary_link | rural | 87 | 87 | 100.000 | 0.003708 | 37.88 | 37.88 | 1.000000 | 1.000000 |
| PM peak school-term-weekday | secondary_link | urban | 360 | 360 | 100.000 | 0.020495 | 24.66 | 24.66 | 1.000000 | 1.000000 |
| PM peak school-term-weekday | service | rural | 151,956 | suppressed | 0.000 | 0.000000 | 19.03 | 19.03 | 1.000000 | 1.000000 |
| PM peak school-term-weekday | service | urban | 175,504 | suppressed | 0.000 | 0.000000 | 17.25 | 17.25 | 1.000000 | 1.000000 |
| PM peak school-term-weekday | tertiary | rural | 95,854 | 95,854 | 100.000 | 0.290079 | 68.24 | 68.24 | 1.000000 | 1.000000 |
| PM peak school-term-weekday | tertiary | urban | 48,424 | 48,424 | 100.000 | 0.222220 | 32.55 | 32.54 | 1.000000 | 1.000000 |
| PM peak school-term-weekday | tertiary_link | rural | 113 | 113 | 100.000 | 0.002775 | 43.51 | 43.51 | 1.000000 | 1.000000 |
| PM peak school-term-weekday | tertiary_link | urban | 261 | 261 | 100.000 | 0.019722 | 16.45 | 16.45 | 1.000000 | 1.000000 |
| PM peak school-term-weekday | track | rural | 846 | suppressed | 0.000 | 0.000000 | 19.75 | 19.75 | 1.000000 | 1.000000 |
| PM peak school-term-weekday | track | urban | 378 | suppressed | 0.000 | 0.000000 | 18.18 | 18.18 | 1.000000 | 1.000000 |
| PM peak school-term-weekday | trunk | rural | 543 | 58 | 10.681 | 0.015277 | 91.87 | 91.87 | 1.120774 | 1.120773 |
| PM peak school-term-weekday | trunk | urban | 271 | suppressed | 12.546 | 0.000663 | 61.59 | 61.59 | 1.301702 | 1.301701 |
| PM peak school-term-weekday | trunk_link | rural | 206 | suppressed | 12.136 | 0.002434 | 57.62 | 57.62 | 1.100469 | 1.100466 |
| PM peak school-term-weekday | trunk_link | urban | 310 | suppressed | 15.484 | 0.000000 | 38.04 | 38.04 | 1.285320 | 1.285320 |
| PM peak school-term-weekday | unclassified | rural | 225,111 | 225,111 | 100.000 | 0.331849 | 70.04 | 70.04 | 1.000000 | 1.000000 |
| PM peak school-term-weekday | unclassified | urban | 36,323 | 36,323 | 100.000 | 0.060092 | 40.70 | 40.68 | 1.000000 | 1.000000 |
| PM peak school-holiday-weekday | ALL | all | 1,161,645 | 536,861 | 46.216 | 1.658926 | 42.42 | 42.42 | 1.002794 | 1.002796 |
| PM peak school-holiday-weekday | cycleway | rural | 140 | suppressed | 0.000 | 0.000000 | 19.87 | 19.87 | 1.000000 | 1.000000 |
| PM peak school-holiday-weekday | cycleway | urban | 52 | suppressed | 0.000 | 0.000000 | 19.08 | 19.08 | 1.000000 | 1.000000 |
| PM peak school-holiday-weekday | footway | urban | 156 | suppressed | 0.000 | 0.000000 | 17.93 | 17.93 | 1.000000 | 1.000000 |
| PM peak school-holiday-weekday | living_street | rural | 883 | suppressed | 0.000 | 0.000000 | 18.11 | 18.11 | 1.000000 | 1.000000 |
| PM peak school-holiday-weekday | living_street | urban | 4,862 | suppressed | 0.000 | 0.000000 | 17.37 | 17.37 | 1.000000 | 1.000000 |
| PM peak school-holiday-weekday | motorway | rural | 898 | 433 | 48.218 | 1.658926 | 108.68 | 108.66 | 1.156562 | 1.156768 |
| PM peak school-holiday-weekday | motorway | urban | 315 | 243 | 77.143 | 0.060646 | 77.72 | 77.72 | 1.233618 | 1.233602 |
| PM peak school-holiday-weekday | motorway_link | rural | 382 | 185 | 48.429 | 0.041184 | 58.29 | 58.29 | 1.210156 | 1.210233 |
| PM peak school-holiday-weekday | motorway_link | urban | 679 | 526 | 77.467 | 0.034927 | 45.03 | 45.03 | 1.243178 | 1.243170 |
| PM peak school-holiday-weekday | path | rural | 113 | suppressed | 0.000 | 0.000000 | 19.56 | 19.56 | 1.000000 | 1.000000 |
| PM peak school-holiday-weekday | pedestrian | urban | 332 | suppressed | 0.000 | 0.000000 | 16.33 | 16.33 | 1.000000 | 1.000000 |
| PM peak school-holiday-weekday | primary | rural | 21,086 | 21,086 | 100.000 | 0.096354 | 67.10 | 67.10 | 1.000000 | 1.000000 |
| PM peak school-holiday-weekday | primary | urban | 18,138 | 18,138 | 100.000 | 0.062267 | 37.36 | 37.35 | 1.000000 | 1.000000 |
| PM peak school-holiday-weekday | primary_link | rural | 176 | 176 | 100.000 | 0.013717 | 49.33 | 49.33 | 1.000000 | 1.000000 |
| PM peak school-holiday-weekday | primary_link | urban | 508 | 508 | 100.000 | 0.047166 | 37.28 | 37.26 | 1.000000 | 1.000000 |
| PM peak school-holiday-weekday | residential | rural | 80,685 | suppressed | 0.000 | 0.000000 | 42.60 | 42.60 | 1.000000 | 1.000000 |
| PM peak school-holiday-weekday | residential | urban | 207,052 | suppressed | 0.000 | 0.000000 | 34.36 | 34.36 | 1.000000 | 1.000000 |
| PM peak school-holiday-weekday | road | rural | 92 | suppressed | 0.000 | 0.000000 | 70.86 | 70.86 | 1.000000 | 1.000000 |
| PM peak school-holiday-weekday | secondary | rural | 47,386 | 47,386 | 100.000 | 0.168041 | 68.97 | 68.96 | 1.000000 | 1.000000 |
| PM peak school-holiday-weekday | secondary | urban | 41,089 | 41,089 | 100.000 | 0.092244 | 35.07 | 35.06 | 1.000000 | 1.000000 |
| PM peak school-holiday-weekday | secondary_link | rural | 87 | 87 | 100.000 | 0.003708 | 37.88 | 37.88 | 1.000000 | 1.000000 |
| PM peak school-holiday-weekday | secondary_link | urban | 360 | 360 | 100.000 | 0.020495 | 24.66 | 24.66 | 1.000000 | 1.000000 |
| PM peak school-holiday-weekday | service | rural | 151,956 | suppressed | 0.000 | 0.000000 | 19.03 | 19.03 | 1.000000 | 1.000000 |
| PM peak school-holiday-weekday | service | urban | 175,504 | suppressed | 0.000 | 0.000000 | 17.25 | 17.25 | 1.000000 | 1.000000 |
| PM peak school-holiday-weekday | tertiary | rural | 95,854 | 95,854 | 100.000 | 0.290079 | 68.24 | 68.24 | 1.000000 | 1.000000 |
| PM peak school-holiday-weekday | tertiary | urban | 48,424 | 48,424 | 100.000 | 0.222220 | 32.55 | 32.54 | 1.000000 | 1.000000 |
| PM peak school-holiday-weekday | tertiary_link | rural | 113 | 113 | 100.000 | 0.002775 | 43.51 | 43.51 | 1.000000 | 1.000000 |
| PM peak school-holiday-weekday | tertiary_link | urban | 261 | 261 | 100.000 | 0.019722 | 16.45 | 16.45 | 1.000000 | 1.000000 |
| PM peak school-holiday-weekday | track | rural | 846 | suppressed | 0.000 | 0.000000 | 19.75 | 19.75 | 1.000000 | 1.000000 |
| PM peak school-holiday-weekday | track | urban | 378 | suppressed | 0.000 | 0.000000 | 18.18 | 18.18 | 1.000000 | 1.000000 |
| PM peak school-holiday-weekday | trunk | rural | 543 | 162 | 29.834 | 0.394241 | 83.65 | 83.65 | 1.225758 | 1.225807 |
| PM peak school-holiday-weekday | trunk | urban | 271 | 133 | 49.077 | 0.035232 | 54.54 | 54.54 | 1.456781 | 1.456793 |
| PM peak school-holiday-weekday | trunk_link | rural | 206 | 55 | 26.699 | 0.028015 | 52.39 | 52.39 | 1.210454 | 1.210464 |
| PM peak school-holiday-weekday | trunk_link | urban | 310 | 208 | 67.097 | 0.007519 | 32.27 | 32.27 | 1.517232 | 1.517233 |
| PM peak school-holiday-weekday | unclassified | rural | 225,111 | 225,111 | 100.000 | 0.331849 | 70.04 | 70.04 | 1.000000 | 1.000000 |
| PM peak school-holiday-weekday | unclassified | urban | 36,323 | 36,323 | 100.000 | 0.060092 | 40.70 | 40.68 | 1.000000 | 1.000000 |
| interpeak school-term-weekday | ALL | all | 1,161,645 | 535,348 | 46.085 | 0.331849 | 42.46 | 42.46 | 1.000616 | 1.000616 |
| interpeak school-term-weekday | cycleway | rural | 140 | suppressed | 0.000 | 0.000000 | 19.87 | 19.87 | 1.000000 | 1.000000 |
| interpeak school-term-weekday | cycleway | urban | 52 | suppressed | 0.000 | 0.000000 | 19.08 | 19.08 | 1.000000 | 1.000000 |
| interpeak school-term-weekday | footway | urban | 156 | suppressed | 0.000 | 0.000000 | 17.93 | 17.93 | 1.000000 | 1.000000 |
| interpeak school-term-weekday | living_street | rural | 883 | suppressed | 0.000 | 0.000000 | 18.11 | 18.11 | 1.000000 | 1.000000 |
| interpeak school-term-weekday | living_street | urban | 4,862 | suppressed | 0.000 | 0.000000 | 17.37 | 17.37 | 1.000000 | 1.000000 |
| interpeak school-term-weekday | motorway | rural | 898 | 197 | 21.938 | 0.038240 | 123.38 | 123.38 | 1.021095 | 1.021093 |
| interpeak school-term-weekday | motorway | urban | 315 | suppressed | 3.492 | 0.008918 | 92.04 | 92.04 | 1.049340 | 1.049336 |
| interpeak school-term-weekday | motorway_link | rural | 382 | 104 | 27.225 | 0.004405 | 68.49 | 68.49 | 1.029642 | 1.029640 |
| interpeak school-term-weekday | motorway_link | urban | 679 | 62 | 9.131 | 0.005137 | 53.44 | 53.44 | 1.050266 | 1.050263 |
| interpeak school-term-weekday | path | rural | 113 | suppressed | 0.000 | 0.000000 | 19.56 | 19.56 | 1.000000 | 1.000000 |
| interpeak school-term-weekday | pedestrian | urban | 332 | suppressed | 0.000 | 0.000000 | 16.33 | 16.33 | 1.000000 | 1.000000 |
| interpeak school-term-weekday | primary | rural | 21,086 | 21,086 | 100.000 | 0.096354 | 67.10 | 67.10 | 1.000000 | 1.000000 |
| interpeak school-term-weekday | primary | urban | 18,138 | 18,138 | 100.000 | 0.062267 | 37.36 | 37.35 | 1.000000 | 1.000000 |
| interpeak school-term-weekday | primary_link | rural | 176 | 176 | 100.000 | 0.013717 | 49.33 | 49.33 | 1.000000 | 1.000000 |
| interpeak school-term-weekday | primary_link | urban | 508 | 508 | 100.000 | 0.047166 | 37.28 | 37.26 | 1.000000 | 1.000000 |
| interpeak school-term-weekday | residential | rural | 80,685 | suppressed | 0.000 | 0.000000 | 42.60 | 42.60 | 1.000000 | 1.000000 |
| interpeak school-term-weekday | residential | urban | 207,052 | suppressed | 0.000 | 0.000000 | 34.36 | 34.36 | 1.000000 | 1.000000 |
| interpeak school-term-weekday | road | rural | 92 | suppressed | 0.000 | 0.000000 | 70.86 | 70.86 | 1.000000 | 1.000000 |
| interpeak school-term-weekday | secondary | rural | 47,386 | 47,386 | 100.000 | 0.168041 | 68.97 | 68.96 | 1.000000 | 1.000000 |
| interpeak school-term-weekday | secondary | urban | 41,089 | 41,089 | 100.000 | 0.092244 | 35.07 | 35.06 | 1.000000 | 1.000000 |
| interpeak school-term-weekday | secondary_link | rural | 87 | 87 | 100.000 | 0.003708 | 37.88 | 37.88 | 1.000000 | 1.000000 |
| interpeak school-term-weekday | secondary_link | urban | 360 | 360 | 100.000 | 0.020495 | 24.66 | 24.66 | 1.000000 | 1.000000 |
| interpeak school-term-weekday | service | rural | 151,956 | suppressed | 0.000 | 0.000000 | 19.03 | 19.03 | 1.000000 | 1.000000 |
| interpeak school-term-weekday | service | urban | 175,504 | suppressed | 0.000 | 0.000000 | 17.25 | 17.25 | 1.000000 | 1.000000 |
| interpeak school-term-weekday | tertiary | rural | 95,854 | 95,854 | 100.000 | 0.290079 | 68.24 | 68.24 | 1.000000 | 1.000000 |
| interpeak school-term-weekday | tertiary | urban | 48,424 | 48,424 | 100.000 | 0.222220 | 32.55 | 32.54 | 1.000000 | 1.000000 |
| interpeak school-term-weekday | tertiary_link | rural | 113 | 113 | 100.000 | 0.002775 | 43.51 | 43.51 | 1.000000 | 1.000000 |
| interpeak school-term-weekday | tertiary_link | urban | 261 | 261 | 100.000 | 0.019722 | 16.45 | 16.45 | 1.000000 | 1.000000 |
| interpeak school-term-weekday | track | rural | 846 | suppressed | 0.000 | 0.000000 | 19.75 | 19.75 | 1.000000 | 1.000000 |
| interpeak school-term-weekday | track | urban | 378 | suppressed | 0.000 | 0.000000 | 18.18 | 18.18 | 1.000000 | 1.000000 |
| interpeak school-term-weekday | trunk | rural | 543 | suppressed | 8.287 | 0.009459 | 96.49 | 96.49 | 1.070023 | 1.070022 |
| interpeak school-term-weekday | trunk | urban | 271 | suppressed | 1.107 | 0.000313 | 69.19 | 69.19 | 1.167703 | 1.167702 |
| interpeak school-term-weekday | trunk_link | rural | 206 | suppressed | 4.854 | 0.002100 | 59.46 | 59.46 | 1.067326 | 1.067324 |
| interpeak school-term-weekday | trunk_link | urban | 310 | suppressed | 0.000 | 0.000000 | 41.54 | 41.54 | 1.191027 | 1.191027 |
| interpeak school-term-weekday | unclassified | rural | 225,111 | 225,111 | 100.000 | 0.331849 | 70.04 | 70.04 | 1.000000 | 1.000000 |
| interpeak school-term-weekday | unclassified | urban | 36,323 | 36,323 | 100.000 | 0.060092 | 40.70 | 40.68 | 1.000000 | 1.000000 |
| interpeak school-holiday-weekday | ALL | all | 1,161,645 | 536,861 | 46.216 | 1.832693 | 42.45 | 42.45 | 1.001347 | 1.001349 |
| interpeak school-holiday-weekday | cycleway | rural | 140 | suppressed | 0.000 | 0.000000 | 19.87 | 19.87 | 1.000000 | 1.000000 |
| interpeak school-holiday-weekday | cycleway | urban | 52 | suppressed | 0.000 | 0.000000 | 19.08 | 19.08 | 1.000000 | 1.000000 |
| interpeak school-holiday-weekday | footway | urban | 156 | suppressed | 0.000 | 0.000000 | 17.93 | 17.93 | 1.000000 | 1.000000 |
| interpeak school-holiday-weekday | living_street | rural | 883 | suppressed | 0.000 | 0.000000 | 18.11 | 18.11 | 1.000000 | 1.000000 |
| interpeak school-holiday-weekday | living_street | urban | 4,862 | suppressed | 0.000 | 0.000000 | 17.37 | 17.37 | 1.000000 | 1.000000 |
| interpeak school-holiday-weekday | motorway | rural | 898 | 433 | 48.218 | 1.832693 | 114.16 | 114.14 | 1.101815 | 1.102038 |
| interpeak school-holiday-weekday | motorway | urban | 315 | 243 | 77.143 | 0.039343 | 86.03 | 86.03 | 1.121400 | 1.121394 |
| interpeak school-holiday-weekday | motorway_link | rural | 382 | 185 | 48.429 | 0.046402 | 61.32 | 61.32 | 1.150569 | 1.150668 |
| interpeak school-holiday-weekday | motorway_link | urban | 679 | 526 | 77.467 | 0.024148 | 49.41 | 49.41 | 1.136270 | 1.136274 |
| interpeak school-holiday-weekday | path | rural | 113 | suppressed | 0.000 | 0.000000 | 19.56 | 19.56 | 1.000000 | 1.000000 |
| interpeak school-holiday-weekday | pedestrian | urban | 332 | suppressed | 0.000 | 0.000000 | 16.33 | 16.33 | 1.000000 | 1.000000 |
| interpeak school-holiday-weekday | primary | rural | 21,086 | 21,086 | 100.000 | 0.096354 | 67.10 | 67.10 | 1.000000 | 1.000000 |
| interpeak school-holiday-weekday | primary | urban | 18,138 | 18,138 | 100.000 | 0.062267 | 37.36 | 37.35 | 1.000000 | 1.000000 |
| interpeak school-holiday-weekday | primary_link | rural | 176 | 176 | 100.000 | 0.013717 | 49.33 | 49.33 | 1.000000 | 1.000000 |
| interpeak school-holiday-weekday | primary_link | urban | 508 | 508 | 100.000 | 0.047166 | 37.28 | 37.26 | 1.000000 | 1.000000 |
| interpeak school-holiday-weekday | residential | rural | 80,685 | suppressed | 0.000 | 0.000000 | 42.60 | 42.60 | 1.000000 | 1.000000 |
| interpeak school-holiday-weekday | residential | urban | 207,052 | suppressed | 0.000 | 0.000000 | 34.36 | 34.36 | 1.000000 | 1.000000 |
| interpeak school-holiday-weekday | road | rural | 92 | suppressed | 0.000 | 0.000000 | 70.86 | 70.86 | 1.000000 | 1.000000 |
| interpeak school-holiday-weekday | secondary | rural | 47,386 | 47,386 | 100.000 | 0.168041 | 68.97 | 68.96 | 1.000000 | 1.000000 |
| interpeak school-holiday-weekday | secondary | urban | 41,089 | 41,089 | 100.000 | 0.092244 | 35.07 | 35.06 | 1.000000 | 1.000000 |
| interpeak school-holiday-weekday | secondary_link | rural | 87 | 87 | 100.000 | 0.003708 | 37.88 | 37.88 | 1.000000 | 1.000000 |
| interpeak school-holiday-weekday | secondary_link | urban | 360 | 360 | 100.000 | 0.020495 | 24.66 | 24.66 | 1.000000 | 1.000000 |
| interpeak school-holiday-weekday | service | rural | 151,956 | suppressed | 0.000 | 0.000000 | 19.03 | 19.03 | 1.000000 | 1.000000 |
| interpeak school-holiday-weekday | service | urban | 175,504 | suppressed | 0.000 | 0.000000 | 17.25 | 17.25 | 1.000000 | 1.000000 |
| interpeak school-holiday-weekday | tertiary | rural | 95,854 | 95,854 | 100.000 | 0.290079 | 68.24 | 68.24 | 1.000000 | 1.000000 |
| interpeak school-holiday-weekday | tertiary | urban | 48,424 | 48,424 | 100.000 | 0.222220 | 32.55 | 32.54 | 1.000000 | 1.000000 |
| interpeak school-holiday-weekday | tertiary_link | rural | 113 | 113 | 100.000 | 0.002775 | 43.51 | 43.51 | 1.000000 | 1.000000 |
| interpeak school-holiday-weekday | tertiary_link | urban | 261 | 261 | 100.000 | 0.019722 | 16.45 | 16.45 | 1.000000 | 1.000000 |
| interpeak school-holiday-weekday | track | rural | 846 | suppressed | 0.000 | 0.000000 | 19.75 | 19.75 | 1.000000 | 1.000000 |
| interpeak school-holiday-weekday | track | urban | 378 | suppressed | 0.000 | 0.000000 | 18.18 | 18.18 | 1.000000 | 1.000000 |
| interpeak school-holiday-weekday | trunk | rural | 543 | 162 | 29.834 | 0.282786 | 97.62 | 97.62 | 1.057473 | 1.057506 |
| interpeak school-holiday-weekday | trunk | urban | 271 | 133 | 49.077 | 0.021705 | 74.20 | 74.20 | 1.096343 | 1.096362 |
| interpeak school-holiday-weekday | trunk_link | rural | 206 | 55 | 26.699 | 0.022357 | 59.83 | 59.83 | 1.061147 | 1.061166 |
| interpeak school-holiday-weekday | trunk_link | urban | 310 | 208 | 67.097 | 0.006272 | 44.72 | 44.72 | 1.114851 | 1.114871 |
| interpeak school-holiday-weekday | unclassified | rural | 225,111 | 225,111 | 100.000 | 0.331849 | 70.04 | 70.04 | 1.000000 | 1.000000 |
| interpeak school-holiday-weekday | unclassified | urban | 36,323 | 36,323 | 100.000 | 0.060092 | 40.70 | 40.68 | 1.000000 | 1.000000 |

## OSRM sampled routes

The same 1,500 car pairs are routed on each saved and rebuilt cost set. Rerun deltas are after minus before. Peak deltas are period minus free-flow within the same saved/rebuilt run. Distance bands use the saved pre-rerun free-flow route distance so each pair stays in one band.

| Case | Distance band | Before n | Before mean / median (s) | After n | After mean / median (s) | Paired n | Rerun Δ mean / median (s) | Before peak−free mean / median (s) | After peak−free mean / median (s) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| free flow | 0-10 km | 618 | 342.07 / 309.95 | 618 | 342.11 / 310.00 | 618 | 0.04 / 0.00 | — | — |
| free flow | 10-20 km | 238 | 886.31 / 861.45 | 238 | 886.42 / 861.45 | 238 | 0.11 / 0.10 | — | — |
| free flow | 20-50 km | 356 | 1821.20 / 1799.45 | 356 | 1821.36 / 1799.80 | 356 | 0.16 / 0.10 | — | — |
| free flow | >=50 km | 261 | 3516.78 / 3504.10 | 261 | 3517.02 / 3504.10 | 261 | 0.24 / 0.10 | — | — |
| AM peak school-term-weekday | 0-10 km | 618 | 344.49 / 309.95 | 618 | 344.54 / 310.00 | 618 | 0.04 / 0.00 | 2.42 / 0.00 | 2.42 / 0.00 |
| AM peak school-term-weekday | 10-20 km | 238 | 914.13 / 874.35 | 238 | 914.24 / 874.50 | 238 | 0.11 / 0.10 | 27.82 / 0.00 | 27.82 / 0.00 |
| AM peak school-term-weekday | 20-50 km | 356 | 1924.71 / 1896.45 | 356 | 1924.86 / 1896.65 | 356 | 0.16 / 0.10 | 103.50 / 0.00 | 103.50 / 0.00 |
| AM peak school-term-weekday | >=50 km | 250 | 3761.08 / 3729.15 | 250 | 3761.27 / 3729.20 | 250 | 0.20 / 0.10 | 300.98 / 151.40 | 300.93 / 151.55 |
| PM peak school-term-weekday | 0-10 km | 618 | 344.74 / 309.95 | 618 | 344.79 / 310.00 | 618 | 0.04 / 0.00 | 2.67 / 0.00 | 2.67 / 0.00 |
| PM peak school-term-weekday | 10-20 km | 238 | 916.50 / 874.35 | 238 | 916.61 / 874.50 | 238 | 0.11 / 0.10 | 30.19 / 0.00 | 30.19 / 0.00 |
| PM peak school-term-weekday | 20-50 km | 356 | 1941.83 / 1902.05 | 356 | 1941.99 / 1902.35 | 356 | 0.16 / 0.10 | 120.63 / 0.00 | 120.63 / 0.00 |
| PM peak school-term-weekday | >=50 km | 247 | 3808.48 / 3802.90 | 247 | 3808.71 / 3803.00 | 247 | 0.23 / 0.10 | 361.06 / 166.20 | 361.04 / 165.60 |
| interpeak school-term-weekday | 0-10 km | 618 | 342.77 / 309.95 | 618 | 342.81 / 310.00 | 618 | 0.04 / 0.00 | 0.70 / 0.00 | 0.70 / 0.00 |
| interpeak school-term-weekday | 10-20 km | 238 | 891.92 / 862.95 | 238 | 892.03 / 863.10 | 238 | 0.11 / 0.10 | 5.61 / 0.00 | 5.61 / 0.00 |
| interpeak school-term-weekday | 20-50 km | 356 | 1850.20 / 1820.00 | 356 | 1850.35 / 1820.45 | 356 | 0.16 / 0.10 | 28.99 / 0.00 | 28.99 / 0.00 |
| interpeak school-term-weekday | >=50 km | 260 | 3607.14 / 3575.85 | 260 | 3607.37 / 3576.05 | 260 | 0.23 / 0.10 | 96.83 / 49.80 | 96.82 / 49.80 |

## Downstream products

Exact products are compared by array values or unordered Parquet rows. Changed products are paired by their directed-edge, cell-pair or node keys when unique; O-D time deltas are also grouped by saved distance band. Current pre-rebuild snapshots are preferred when present.

| Product | Status | Files | Changed rows | Rows | Changed (%) |
|---|---|---:|---:|---:|---:|
| Active costs | identical | suppressed | suppressed | 3,299,539 | suppressed |
| Foot graph | changed | suppressed | 1,916,871 | 25,425,488 | 7.539 |
| Bike graph | changed | suppressed | 1,517,778 | 25,646,252 | 5.918 |
| Representative points | changed | suppressed | 250 | 418,712 | 0.060 |
| Bike grid | identical | suppressed | suppressed | 739,866 | suppressed |
| Car grid | changed | suppressed | 3,397,234 | 3,699,350 | 91.833 |
| Trunk | changed | suppressed | 19,901 | 23,124 | 86.062 |
| Combined graph | changed | suppressed | 623,799 | 659,695 | 94.559 |
| Bike O-D free_flow | identical | suppressed | suppressed | 1,180,426 | suppressed |
| Car O-D free_flow | changed | suppressed | 3,172,833 | 41,206,239 | 7.700 |
| Car O-D am_school_term_weekday | changed | suppressed | 6,057,227 | 39,736,976 | 15.243 |
| Car O-D interpeak_school_term_weekday | changed | suppressed | 3,286,424 | 40,876,631 | 8.040 |
| Car O-D pm_school_term_weekday | changed | suppressed | 4,477,160 | 39,448,397 | 11.349 |

Changed-product details use after-minus-before; counts below 50 and their deltas are suppressed.

| Product / file | Metric | Changed / paired | Mean Δ | Median Δ |
|---|---|---:|---:|---:|
| data\base\network\2021\pilot\graph\foot.npz | row content | 1,916,871 / 25,425,488 | — | — |
| data\base\network\2021\pilot\graph\bike.npz | row content | 1,517,778 / 25,646,252 | — | — |
| data\base\network\2021\pilot\points_1000m.parquet | row content | suppressed | suppressed | suppressed |
| data\base\network\2021\pilot\points_200m.parquet | row content | 242 / 295,135 | — | — |
| data\base\network\2021\pilot\grid_car_1000m.parquet | time_ff_s | 604,041 / 608,266 | 0.01 | 0.01 |
| ↳ 0-10 km | time_ff_s | 595,221 / 599,446 | 0.01 | 0.01 |
| ↳ 10-20 km | time_ff_s | 7,230 / 7,230 | 0.05 | 0.02 |
| ↳ 20-50 km | time_ff_s | 1,590 / 1,590 | 0.07 | 0.04 |
| data\base\network\2021\pilot\grid_car_1000m.parquet | distance_m | 90 / 608,266 | 93.56 | 25.06 |
| data\base\network\2021\pilot\grid_car_1000m.parquet | time_am_school_term_weekday_s | 604,094 / 608,266 | 0.01 | 0.01 |
| ↳ 0-10 km | time_am_school_term_weekday_s | 595,274 / 599,446 | 0.01 | 0.01 |
| ↳ 10-20 km | time_am_school_term_weekday_s | 7,230 / 7,230 | 0.05 | 0.02 |
| ↳ 20-50 km | time_am_school_term_weekday_s | 1,590 / 1,590 | 0.07 | 0.04 |
| data\base\network\2021\pilot\grid_car_1000m.parquet | time_am_school_holiday_weekday_s | 604,093 / 608,266 | 0.01 | 0.01 |
| ↳ 0-10 km | time_am_school_holiday_weekday_s | 595,273 / 599,446 | 0.01 | 0.01 |
| ↳ 10-20 km | time_am_school_holiday_weekday_s | 7,230 / 7,230 | 0.05 | 0.02 |
| ↳ 20-50 km | time_am_school_holiday_weekday_s | 1,590 / 1,590 | 0.07 | 0.04 |
| data\base\network\2021\pilot\grid_car_1000m.parquet | time_interpeak_school_term_weekday_s | 604,091 / 608,266 | 0.01 | 0.01 |
| ↳ 0-10 km | time_interpeak_school_term_weekday_s | 595,271 / 599,446 | 0.01 | 0.01 |
| ↳ 10-20 km | time_interpeak_school_term_weekday_s | 7,230 / 7,230 | 0.05 | 0.02 |
| ↳ 20-50 km | time_interpeak_school_term_weekday_s | 1,590 / 1,590 | 0.07 | 0.04 |
| data\base\network\2021\pilot\grid_car_1000m.parquet | time_interpeak_school_holiday_weekday_s | 604,094 / 608,266 | 0.01 | 0.01 |
| ↳ 0-10 km | time_interpeak_school_holiday_weekday_s | 595,274 / 599,446 | 0.01 | 0.01 |
| ↳ 10-20 km | time_interpeak_school_holiday_weekday_s | 7,230 / 7,230 | 0.05 | 0.02 |
| ↳ 20-50 km | time_interpeak_school_holiday_weekday_s | 1,590 / 1,590 | 0.07 | 0.04 |
| data\base\network\2021\pilot\grid_car_1000m.parquet | time_pm_school_term_weekday_s | 604,094 / 608,266 | 0.01 | 0.01 |
| ↳ 0-10 km | time_pm_school_term_weekday_s | 595,274 / 599,446 | 0.01 | 0.01 |
| ↳ 10-20 km | time_pm_school_term_weekday_s | 7,230 / 7,230 | 0.05 | 0.02 |
| ↳ 20-50 km | time_pm_school_term_weekday_s | 1,590 / 1,590 | 0.07 | 0.04 |
| data\base\network\2021\pilot\grid_car_1000m.parquet | time_pm_school_holiday_weekday_s | 604,094 / 608,266 | 0.01 | 0.01 |
| ↳ 0-10 km | time_pm_school_holiday_weekday_s | 595,274 / 599,446 | 0.01 | 0.01 |
| ↳ 10-20 km | time_pm_school_holiday_weekday_s | 7,230 / 7,230 | 0.05 | 0.02 |
| ↳ 20-50 km | time_pm_school_holiday_weekday_s | 1,590 / 1,590 | 0.07 | 0.04 |
| data\base\network\2021\pilot\grid_car_1000m_splits.parquet | row content | 2,793,140 / 3,090,648 | — | — |
| data\base\network\2021\pilot\trunk_bridges.parquet | time_ff_s | 81 / 307 | 0.00 | 0.00 |
| ↳ 0-10 km | time_ff_s | 81 / 307 | 0.00 | 0.00 |
| data\base\network\2021\pilot\trunk_bridges.parquet | time_am_school_holiday_weekday_s | 131 / 307 | 0.00 | 0.00 |
| ↳ 0-10 km | time_am_school_holiday_weekday_s | 131 / 307 | 0.00 | 0.00 |
| data\base\network\2021\pilot\trunk_bridges.parquet | time_am_school_term_weekday_s | 131 / 307 | 0.00 | 0.00 |
| ↳ 0-10 km | time_am_school_term_weekday_s | 131 / 307 | 0.00 | 0.00 |
| data\base\network\2021\pilot\trunk_bridges.parquet | time_interpeak_school_holiday_weekday_s | 132 / 307 | -0.00 | 0.00 |
| ↳ 0-10 km | time_interpeak_school_holiday_weekday_s | 132 / 307 | -0.00 | 0.00 |
| data\base\network\2021\pilot\trunk_bridges.parquet | time_interpeak_school_term_weekday_s | 90 / 307 | 0.00 | 0.00 |
| ↳ 0-10 km | time_interpeak_school_term_weekday_s | 90 / 307 | 0.00 | 0.00 |
| data\base\network\2021\pilot\trunk_bridges.parquet | time_pm_school_holiday_weekday_s | 132 / 307 | 0.00 | 0.00 |
| ↳ 0-10 km | time_pm_school_holiday_weekday_s | 132 / 307 | 0.00 | 0.00 |
| data\base\network\2021\pilot\trunk_bridges.parquet | time_pm_school_term_weekday_s | 90 / 307 | 0.00 | 0.00 |
| ↳ 0-10 km | time_pm_school_term_weekday_s | 90 / 307 | 0.00 | 0.00 |
| data\base\network\2021\pilot\trunk_connectors_block5_transit.parquet | row content | 18,519 / 18,624 | — | — |
| data\base\network\2021\pilot\trunk_links.parquet | time_ff_s | 108 / 2,010 | 0.00 | 0.00 |
| ↳ 0-10 km | time_ff_s | 108 / 1,984 | 0.00 | 0.00 |
| ↳ 10-20 km | time_ff_s | suppressed | suppressed | suppressed |
| ↳ 20-50 km | time_ff_s | suppressed | suppressed | suppressed |
| data\base\network\2021\pilot\trunk_links.parquet | time_am_school_holiday_weekday_s | 1,192 / 2,010 | -0.00 | -0.00 |
| ↳ 0-10 km | time_am_school_holiday_weekday_s | 1,180 / 1,984 | 0.00 | -0.00 |
| ↳ 10-20 km | time_am_school_holiday_weekday_s | suppressed | suppressed | suppressed |
| ↳ 20-50 km | time_am_school_holiday_weekday_s | suppressed | suppressed | suppressed |
| data\base\network\2021\pilot\trunk_links.parquet | time_am_school_term_weekday_s | 1,240 / 2,010 | -0.00 | -0.00 |
| ↳ 0-10 km | time_am_school_term_weekday_s | 1,228 / 1,984 | -0.00 | -0.00 |
| ↳ 10-20 km | time_am_school_term_weekday_s | suppressed | suppressed | suppressed |
| ↳ 20-50 km | time_am_school_term_weekday_s | suppressed | suppressed | suppressed |
| data\base\network\2021\pilot\trunk_links.parquet | time_interpeak_school_holiday_weekday_s | 1,248 / 2,010 | 0.01 | 0.00 |
| ↳ 0-10 km | time_interpeak_school_holiday_weekday_s | 1,236 / 1,984 | 0.01 | 0.00 |
| ↳ 10-20 km | time_interpeak_school_holiday_weekday_s | suppressed | suppressed | suppressed |
| ↳ 20-50 km | time_interpeak_school_holiday_weekday_s | suppressed | suppressed | suppressed |
| data\base\network\2021\pilot\trunk_links.parquet | time_interpeak_school_term_weekday_s | 351 / 2,010 | 0.00 | 0.00 |
| ↳ 0-10 km | time_interpeak_school_term_weekday_s | 340 / 1,984 | -0.00 | 0.00 |
| ↳ 10-20 km | time_interpeak_school_term_weekday_s | suppressed | suppressed | suppressed |
| ↳ 20-50 km | time_interpeak_school_term_weekday_s | suppressed | suppressed | suppressed |
| data\base\network\2021\pilot\trunk_links.parquet | time_pm_school_holiday_weekday_s | 1,248 / 2,010 | 0.01 | -0.00 |
| ↳ 0-10 km | time_pm_school_holiday_weekday_s | 1,236 / 1,984 | 0.01 | -0.00 |
| ↳ 10-20 km | time_pm_school_holiday_weekday_s | suppressed | suppressed | suppressed |
| ↳ 20-50 km | time_pm_school_holiday_weekday_s | suppressed | suppressed | suppressed |
| data\base\network\2021\pilot\trunk_links.parquet | time_pm_school_term_weekday_s | 355 / 2,010 | -0.00 | 0.00 |
| ↳ 0-10 km | time_pm_school_term_weekday_s | 343 / 1,984 | -0.00 | 0.00 |
| ↳ 10-20 km | time_pm_school_term_weekday_s | suppressed | suppressed | suppressed |
| ↳ 20-50 km | time_pm_school_term_weekday_s | suppressed | suppressed | suppressed |
| data\base\network\2021\pilot\graph\combined_car_block5_transit.npz | time_ff_s | 622,395 / 629,207 | 0.02 | 0.01 |
| data\base\network\2021\pilot\graph\combined_car_block5_transit.npz | time_interpeak_school_holiday_weekday_s | 623,636 / 629,207 | 0.02 | 0.01 |
| data\base\network\2021\pilot\graph\combined_car_block5_transit.npz | time_pm_school_holiday_weekday_s | 623,636 / 629,207 | 0.02 | 0.01 |
| data\base\network\2021\pilot\graph\combined_car_block5_transit.npz | time_am_school_term_weekday_s | 623,625 / 629,207 | 0.02 | 0.01 |
| data\base\network\2021\pilot\graph\combined_car_block5_transit.npz | distance_m | 90 / 629,207 | 93.56 | 25.06 |
| data\base\network\2021\pilot\graph\combined_car_block5_transit.npz | time_interpeak_school_term_weekday_s | 622,693 / 629,207 | 0.02 | 0.01 |
| data\base\network\2021\pilot\graph\combined_car_block5_transit.npz | time_s | 622,395 / 629,207 | 0.02 | 0.01 |
| data\base\network\2021\pilot\graph\combined_car_block5_transit.npz | time_pm_school_term_weekday_s | 622,696 / 629,207 | 0.02 | 0.01 |
| data\base\network\2021\pilot\graph\combined_car_block5_transit.npz | time_am_school_holiday_weekday_s | 623,572 / 629,207 | 0.02 | 0.01 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=free_flow\tile=N2350000E3500000\od.parquet | time_s | 71 / 5,801 | 8.59 | 10.00 |
| ↳ 0-10 km | time_s | suppressed | suppressed | suppressed |
| ↳ 10-20 km | time_s | suppressed | suppressed | suppressed |
| ↳ 20-50 km | time_s | suppressed | suppressed | suppressed |
| ↳ >=50 km | time_s | 66 / 5,250 | 8.48 | 10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=free_flow\tile=N2350000E3500000\od.parquet | network_time_s | 80 / 5,801 | 8.75 | 10.00 |
| ↳ 0-10 km | network_time_s | suppressed | suppressed | suppressed |
| ↳ 10-20 km | network_time_s | suppressed | suppressed | suppressed |
| ↳ 20-50 km | network_time_s | suppressed | suppressed | suppressed |
| ↳ >=50 km | network_time_s | 71 / 5,250 | 8.59 | 10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=free_flow\tile=N2400000E3400000\od.parquet | time_s | 1,189 / 128,529 | 5.07 | 10.00 |
| ↳ 0-10 km | time_s | suppressed | suppressed | suppressed |
| ↳ 10-20 km | time_s | suppressed | suppressed | suppressed |
| ↳ 20-50 km | time_s | 59 / 7,639 | 7.63 | 10.00 |
| ↳ >=50 km | time_s | 1,113 / 118,526 | 4.90 | 10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=free_flow\tile=N2400000E3400000\od.parquet | network_time_s | 1,122 / 128,529 | 4.97 | 10.00 |
| ↳ 0-10 km | network_time_s | suppressed | suppressed | suppressed |
| ↳ 10-20 km | network_time_s | suppressed | suppressed | suppressed |
| ↳ 20-50 km | network_time_s | 53 / 7,639 | 6.60 | 10.00 |
| ↳ >=50 km | network_time_s | 1,043 / 118,526 | 4.77 | 10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=free_flow\tile=N2400000E3400000\od.parquet | distance_m | suppressed | suppressed | suppressed |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=free_flow\tile=N2400000E3450000\od.parquet | time_s | 18,498 / 3,711,062 | -0.06 | -10.00 |
| ↳ 0-10 km | time_s | suppressed | suppressed | suppressed |
| ↳ 10-20 km | time_s | 209 / 115,714 | 1.29 | 10.00 |
| ↳ 20-50 km | time_s | 2,427 / 872,631 | 2.33 | 10.00 |
| ↳ >=50 km | time_s | 15,833 / 2,689,722 | -0.44 | -10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=free_flow\tile=N2400000E3450000\od.parquet | network_time_s | 18,539 / 3,711,062 | 0.07 | 10.00 |
| ↳ 0-10 km | network_time_s | suppressed | suppressed | suppressed |
| ↳ 10-20 km | network_time_s | 180 / 115,714 | 0.89 | 10.00 |
| ↳ 20-50 km | network_time_s | 2,579 / 872,631 | 3.20 | 10.00 |
| ↳ >=50 km | network_time_s | 15,753 / 2,689,722 | -0.46 | -10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=free_flow\tile=N2400000E3450000\od.parquet | distance_m | 563 / 3,711,062 | -1196.27 | -770.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=free_flow\tile=N2400000E3500000\od.parquet | time_s | 31,325 / 7,030,469 | -1.08 | -10.00 |
| ↳ 0-10 km | time_s | 74 / 138,999 | 0.54 | 10.00 |
| ↳ 10-20 km | time_s | 496 / 397,148 | 0.24 | 10.00 |
| ↳ 20-50 km | time_s | 4,171 / 1,755,142 | 1.77 | 10.00 |
| ↳ >=50 km | time_s | 26,584 / 4,739,180 | -1.56 | -10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=free_flow\tile=N2400000E3500000\od.parquet | network_time_s | 31,272 / 7,030,469 | -1.05 | -10.00 |
| ↳ 0-10 km | network_time_s | 78 / 138,999 | -0.51 | -10.00 |
| ↳ 10-20 km | network_time_s | 456 / 397,148 | -0.22 | -10.00 |
| ↳ 20-50 km | network_time_s | 4,134 / 1,755,142 | 1.79 | 10.00 |
| ↳ >=50 km | network_time_s | 26,604 / 4,739,180 | -1.51 | -10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=free_flow\tile=N2400000E3500000\od.parquet | distance_m | 530 / 7,030,469 | 1783.98 | 200.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=free_flow\tile=N2450000E3400000\od.parquet | time_s | 10,603 / 1,592,918 | 4.04 | 10.00 |
| ↳ 0-10 km | time_s | suppressed | suppressed | suppressed |
| ↳ 10-20 km | time_s | 70 / 20,790 | 6.86 | 10.00 |
| ↳ 20-50 km | time_s | 894 / 153,603 | 5.79 | 10.00 |
| ↳ >=50 km | time_s | 9,619 / 1,406,255 | 3.85 | 10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=free_flow\tile=N2450000E3400000\od.parquet | network_time_s | 10,687 / 1,592,918 | 3.99 | 10.00 |
| ↳ 0-10 km | network_time_s | suppressed | suppressed | suppressed |
| ↳ 10-20 km | network_time_s | suppressed | suppressed | suppressed |
| ↳ 20-50 km | network_time_s | 859 / 153,603 | 6.39 | 10.00 |
| ↳ >=50 km | network_time_s | 9,764 / 1,406,255 | 3.77 | 10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=free_flow\tile=N2450000E3400000\od.parquet | distance_m | 477 / 1,592,918 | -3445.64 | -770.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=free_flow\tile=N2450000E3450000\od.parquet | time_s | 55,714 / 9,847,322 | -1.90 | -10.00 |
| ↳ 0-10 km | time_s | 377 / 158,902 | 0.19 | 10.00 |
| ↳ 10-20 km | time_s | 1,709 / 434,313 | -0.66 | -10.00 |
| ↳ 20-50 km | time_s | 13,610 / 2,931,037 | -3.22 | -10.00 |
| ↳ >=50 km | time_s | 40,018 / 6,323,070 | -1.52 | -10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=free_flow\tile=N2450000E3450000\od.parquet | network_time_s | 55,510 / 9,847,322 | -1.92 | -10.00 |
| ↳ 0-10 km | network_time_s | 384 / 158,902 | 0.16 | 10.00 |
| ↳ 10-20 km | network_time_s | 1,718 / 434,313 | -0.44 | -10.00 |
| ↳ 20-50 km | network_time_s | 13,492 / 2,931,037 | -3.05 | -10.00 |
| ↳ >=50 km | network_time_s | 39,916 / 6,323,070 | -1.63 | -10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=free_flow\tile=N2450000E3450000\od.parquet | distance_m | 2,392 / 9,847,322 | -1761.12 | -770.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=free_flow\tile=N2450000E3500000\od.parquet | time_s | 94,624 / 11,180,306 | -1.13 | -10.00 |
| ↳ 0-10 km | time_s | 766 / 272,383 | -2.85 | -10.00 |
| ↳ 10-20 km | time_s | 4,230 / 764,393 | -2.19 | -10.00 |
| ↳ 20-50 km | time_s | 35,834 / 3,894,004 | -1.19 | -10.00 |
| ↳ >=50 km | time_s | 53,794 / 6,249,526 | -0.98 | -10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=free_flow\tile=N2450000E3500000\od.parquet | network_time_s | 94,326 / 11,180,306 | -1.15 | -10.00 |
| ↳ 0-10 km | network_time_s | 749 / 272,383 | -2.92 | -10.00 |
| ↳ 10-20 km | network_time_s | 4,126 / 764,393 | -2.48 | -10.00 |
| ↳ 20-50 km | network_time_s | 36,229 / 3,894,004 | -1.15 | -10.00 |
| ↳ >=50 km | network_time_s | 53,222 / 6,249,526 | -1.02 | -10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=free_flow\tile=N2450000E3500000\od.parquet | distance_m | 24,693 / 11,180,306 | -1529.53 | -1770.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=free_flow\tile=N2450000E3550000\od.parquet | time_s | 2,018 / 242,717 | 7.79 | 10.00 |
| ↳ 0-10 km | time_s | suppressed | suppressed | suppressed |
| ↳ 10-20 km | time_s | suppressed | suppressed | suppressed |
| ↳ 20-50 km | time_s | 233 / 46,793 | 2.19 | 10.00 |
| ↳ >=50 km | time_s | 1,770 / 187,674 | 8.55 | 10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=free_flow\tile=N2450000E3550000\od.parquet | network_time_s | 2,146 / 242,717 | 7.82 | 10.00 |
| ↳ 0-10 km | network_time_s | suppressed | suppressed | suppressed |
| ↳ 10-20 km | network_time_s | suppressed | suppressed | suppressed |
| ↳ 20-50 km | network_time_s | 208 / 46,793 | 1.44 | 10.00 |
| ↳ >=50 km | network_time_s | 1,923 / 187,674 | 8.52 | 10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=free_flow\tile=N2450000E3550000\od.parquet | distance_m | 59 / 242,717 | -124.58 | 990.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=free_flow\tile=N2500000E3400000\od.parquet | time_s | 1,322 / 127,920 | 5.87 | 10.00 |
| ↳ 0-10 km | time_s | suppressed | suppressed | suppressed |
| ↳ 10-20 km | time_s | suppressed | suppressed | suppressed |
| ↳ 20-50 km | time_s | 266 / 17,652 | 9.40 | 10.00 |
| ↳ >=50 km | time_s | 1,049 / 108,569 | 4.95 | 10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=free_flow\tile=N2500000E3400000\od.parquet | network_time_s | 1,319 / 127,920 | 5.51 | 10.00 |
| ↳ 0-10 km | network_time_s | suppressed | suppressed | suppressed |
| ↳ 10-20 km | network_time_s | suppressed | suppressed | suppressed |
| ↳ 20-50 km | network_time_s | 240 / 17,652 | 9.75 | 10.00 |
| ↳ >=50 km | network_time_s | 1,066 / 108,569 | 4.50 | 10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=free_flow\tile=N2500000E3400000\od.parquet | distance_m | suppressed | suppressed | suppressed |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=free_flow\tile=N2500000E3450000\od.parquet | time_s | 73,613 / 6,450,290 | -3.77 | -10.00 |
| ↳ 0-10 km | time_s | 532 / 117,676 | 0.75 | 10.00 |
| ↳ 10-20 km | time_s | 2,148 / 244,925 | 0.59 | 10.00 |
| ↳ 20-50 km | time_s | 7,535 / 738,682 | -0.76 | -10.00 |
| ↳ >=50 km | time_s | 63,398 / 5,349,007 | -4.31 | -10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=free_flow\tile=N2500000E3450000\od.parquet | network_time_s | 74,167 / 6,450,290 | -3.74 | -10.00 |
| ↳ 0-10 km | network_time_s | 603 / 117,676 | 1.31 | 10.00 |
| ↳ 10-20 km | network_time_s | 2,155 / 244,925 | 0.60 | 10.00 |
| ↳ 20-50 km | network_time_s | 7,512 / 738,682 | -0.83 | -10.00 |
| ↳ >=50 km | network_time_s | 63,897 / 5,349,007 | -4.28 | -10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=free_flow\tile=N2500000E3450000\od.parquet | distance_m | 3,039 / 6,450,290 | 221.12 | -770.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=free_flow\tile=N2500000E3500000\od.parquet | time_s | 6,984 / 823,446 | -5.31 | -10.00 |
| ↳ 0-10 km | time_s | suppressed | suppressed | suppressed |
| ↳ 10-20 km | time_s | 383 / 40,346 | -3.37 | -10.00 |
| ↳ 20-50 km | time_s | 1,563 / 161,365 | -4.31 | -10.00 |
| ↳ >=50 km | time_s | 4,989 / 609,067 | -5.76 | -10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=free_flow\tile=N2500000E3500000\od.parquet | network_time_s | 7,044 / 823,446 | -5.34 | -10.00 |
| ↳ 0-10 km | network_time_s | suppressed | suppressed | suppressed |
| ↳ 10-20 km | network_time_s | 399 / 40,346 | -3.53 | -10.00 |
| ↳ 20-50 km | network_time_s | 1,641 / 161,365 | -4.20 | -10.00 |
| ↳ >=50 km | network_time_s | 4,970 / 609,067 | -5.86 | -10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=free_flow\tile=N2500000E3500000\od.parquet | distance_m | 150 / 823,446 | -3479.87 | -550.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=free_flow\tile=N2550000E3450000\od.parquet | time_s | 460 / 65,372 | 0.70 | 10.00 |
| ↳ 0-10 km | time_s | suppressed | suppressed | suppressed |
| ↳ 10-20 km | time_s | suppressed | suppressed | suppressed |
| ↳ 20-50 km | time_s | 52 / 9,697 | -3.08 | -10.00 |
| ↳ >=50 km | time_s | 398 / 52,702 | 1.26 | 10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=free_flow\tile=N2550000E3450000\od.parquet | network_time_s | 445 / 65,372 | -0.43 | -10.00 |
| ↳ 0-10 km | network_time_s | suppressed | suppressed | suppressed |
| ↳ 10-20 km | network_time_s | suppressed | suppressed | suppressed |
| ↳ 20-50 km | network_time_s | suppressed | suppressed | suppressed |
| ↳ >=50 km | network_time_s | 392 / 52,702 | 0.20 | 10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=free_flow\tile=N2550000E3450000\od.parquet | distance_m | suppressed | suppressed | suppressed |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=am_school_term_weekday\tile=N2350000E3500000\od.parquet | time_s | 80 / 5,464 | 4.25 | 10.00 |
| ↳ 0-10 km | time_s | suppressed | suppressed | suppressed |
| ↳ 10-20 km | time_s | suppressed | suppressed | suppressed |
| ↳ 20-50 km | time_s | suppressed | suppressed | suppressed |
| ↳ >=50 km | time_s | 73 / 4,810 | 3.70 | 10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=am_school_term_weekday\tile=N2350000E3500000\od.parquet | network_time_s | 86 / 5,464 | 4.65 | 10.00 |
| ↳ 0-10 km | network_time_s | suppressed | suppressed | suppressed |
| ↳ 10-20 km | network_time_s | suppressed | suppressed | suppressed |
| ↳ 20-50 km | network_time_s | suppressed | suppressed | suppressed |
| ↳ >=50 km | network_time_s | 78 / 4,810 | 4.10 | 10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=am_school_term_weekday\tile=N2400000E3400000\od.parquet | time_s | 1,813 / 122,006 | 4.67 | 10.00 |
| ↳ 0-10 km | time_s | suppressed | suppressed | suppressed |
| ↳ 10-20 km | time_s | suppressed | suppressed | suppressed |
| ↳ 20-50 km | time_s | 99 / 8,177 | 9.39 | 10.00 |
| ↳ >=50 km | time_s | 1,692 / 111,477 | 4.35 | 10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=am_school_term_weekday\tile=N2400000E3400000\od.parquet | network_time_s | 1,806 / 122,006 | 4.87 | 10.00 |
| ↳ 0-10 km | network_time_s | suppressed | suppressed | suppressed |
| ↳ 10-20 km | network_time_s | suppressed | suppressed | suppressed |
| ↳ 20-50 km | network_time_s | 100 / 8,177 | 8.60 | 10.00 |
| ↳ >=50 km | network_time_s | 1,680 / 111,477 | 4.57 | 10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=am_school_term_weekday\tile=N2400000E3400000\od.parquet | distance_m | suppressed | suppressed | suppressed |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=am_school_term_weekday\tile=N2400000E3450000\od.parquet | time_s | 35,754 / 3,669,678 | -3.08 | -10.00 |
| ↳ 0-10 km | time_s | suppressed | suppressed | suppressed |
| ↳ 10-20 km | time_s | 215 / 117,028 | 1.26 | 10.00 |
| ↳ 20-50 km | time_s | 2,774 / 927,927 | 1.72 | 10.00 |
| ↳ >=50 km | time_s | 32,736 / 2,591,724 | -3.52 | -10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=am_school_term_weekday\tile=N2400000E3450000\od.parquet | network_time_s | 35,846 / 3,669,678 | -3.03 | -10.00 |
| ↳ 0-10 km | network_time_s | suppressed | suppressed | suppressed |
| ↳ 10-20 km | network_time_s | 181 / 117,028 | 0.61 | 10.00 |
| ↳ 20-50 km | network_time_s | 2,905 / 927,927 | 2.50 | 10.00 |
| ↳ >=50 km | network_time_s | 32,733 / 2,591,724 | -3.55 | -10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=am_school_term_weekday\tile=N2400000E3450000\od.parquet | distance_m | 244 / 3,669,678 | 4236.35 | 3590.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=am_school_term_weekday\tile=N2400000E3500000\od.parquet | time_s | 60,926 / 6,715,050 | -2.95 | -10.00 |
| ↳ 0-10 km | time_s | 76 / 138,999 | 0.53 | 10.00 |
| ↳ 10-20 km | time_s | 497 / 400,227 | 0.14 | 10.00 |
| ↳ 20-50 km | time_s | 4,744 / 1,861,260 | 0.87 | 10.00 |
| ↳ >=50 km | time_s | 55,609 / 4,314,564 | -3.31 | -10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=am_school_term_weekday\tile=N2400000E3500000\od.parquet | network_time_s | 61,470 / 6,715,050 | -2.95 | -10.00 |
| ↳ 0-10 km | network_time_s | 78 / 138,999 | -0.51 | -10.00 |
| ↳ 10-20 km | network_time_s | 464 / 400,227 | -0.43 | -10.00 |
| ↳ 20-50 km | network_time_s | 4,710 / 1,861,260 | 0.89 | 10.00 |
| ↳ >=50 km | network_time_s | 56,218 / 4,314,564 | -3.30 | -10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=am_school_term_weekday\tile=N2400000E3500000\od.parquet | distance_m | 1,462 / 6,715,050 | 1824.51 | 2900.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=am_school_term_weekday\tile=N2450000E3400000\od.parquet | time_s | 16,745 / 1,521,329 | -2.23 | -10.00 |
| ↳ 0-10 km | time_s | suppressed | suppressed | suppressed |
| ↳ 10-20 km | time_s | 63 / 21,064 | 6.83 | 10.00 |
| ↳ 20-50 km | time_s | 979 / 158,416 | 6.02 | 10.00 |
| ↳ >=50 km | time_s | 15,678 / 1,329,470 | -2.79 | -10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=am_school_term_weekday\tile=N2450000E3400000\od.parquet | network_time_s | 16,656 / 1,521,329 | -2.10 | -10.00 |
| ↳ 0-10 km | network_time_s | suppressed | suppressed | suppressed |
| ↳ 10-20 km | network_time_s | 50 / 21,064 | 4.40 | 10.00 |
| ↳ 20-50 km | network_time_s | 909 / 158,416 | 6.52 | 10.00 |
| ↳ >=50 km | network_time_s | 15,677 / 1,329,470 | -2.63 | -10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=am_school_term_weekday\tile=N2450000E3400000\od.parquet | distance_m | 102 / 1,521,329 | 4653.82 | 8240.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=am_school_term_weekday\tile=N2450000E3450000\od.parquet | time_s | 104,425 / 9,818,139 | -4.20 | -10.00 |
| ↳ 0-10 km | time_s | 399 / 162,789 | -0.28 | -10.00 |
| ↳ 10-20 km | time_s | 1,978 / 456,540 | -1.45 | -10.00 |
| ↳ 20-50 km | time_s | 23,124 / 3,086,042 | -4.10 | -10.00 |
| ↳ >=50 km | time_s | 78,924 / 6,112,768 | -4.32 | -10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=am_school_term_weekday\tile=N2450000E3450000\od.parquet | network_time_s | 104,491 / 9,818,139 | -4.16 | -10.00 |
| ↳ 0-10 km | network_time_s | 406 / 162,789 | -0.39 | -10.00 |
| ↳ 10-20 km | network_time_s | 1,993 / 456,540 | -1.29 | -10.00 |
| ↳ 20-50 km | network_time_s | 23,241 / 3,086,042 | -4.08 | -10.00 |
| ↳ >=50 km | network_time_s | 78,851 / 6,112,768 | -4.27 | -10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=am_school_term_weekday\tile=N2450000E3450000\od.parquet | distance_m | 929 / 9,818,139 | -1061.67 | -10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=am_school_term_weekday\tile=N2450000E3500000\od.parquet | time_s | 133,844 / 10,828,582 | -0.10 | -10.00 |
| ↳ 0-10 km | time_s | 795 / 273,220 | -2.65 | -10.00 |
| ↳ 10-20 km | time_s | 4,558 / 775,319 | -2.02 | -10.00 |
| ↳ 20-50 km | time_s | 44,486 / 4,090,044 | -0.70 | -10.00 |
| ↳ >=50 km | time_s | 84,005 / 5,689,999 | 0.35 | 10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=am_school_term_weekday\tile=N2450000E3500000\od.parquet | network_time_s | 132,948 / 10,828,582 | -0.09 | -10.00 |
| ↳ 0-10 km | network_time_s | 765 / 273,220 | -2.63 | -10.00 |
| ↳ 10-20 km | network_time_s | 4,404 / 775,319 | -2.32 | -10.00 |
| ↳ 20-50 km | network_time_s | 44,579 / 4,090,044 | -0.70 | -10.00 |
| ↳ >=50 km | network_time_s | 83,200 / 5,689,999 | 0.38 | 10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=am_school_term_weekday\tile=N2450000E3500000\od.parquet | distance_m | 7,810 / 10,828,582 | 49.76 | 750.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=am_school_term_weekday\tile=N2450000E3550000\od.parquet | time_s | 1,634 / 217,617 | 5.14 | 10.00 |
| ↳ 0-10 km | time_s | suppressed | suppressed | suppressed |
| ↳ 10-20 km | time_s | suppressed | suppressed | suppressed |
| ↳ 20-50 km | time_s | 255 / 47,939 | 1.14 | 10.00 |
| ↳ >=50 km | time_s | 1,364 / 161,427 | 5.89 | 10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=am_school_term_weekday\tile=N2450000E3550000\od.parquet | network_time_s | 1,642 / 217,617 | 5.03 | 10.00 |
| ↳ 0-10 km | network_time_s | suppressed | suppressed | suppressed |
| ↳ 10-20 km | network_time_s | suppressed | suppressed | suppressed |
| ↳ 20-50 km | network_time_s | 214 / 47,939 | 0.93 | 10.00 |
| ↳ >=50 km | network_time_s | 1,413 / 161,427 | 5.64 | 10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=am_school_term_weekday\tile=N2450000E3550000\od.parquet | distance_m | 58 / 217,617 | 341.72 | 990.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=am_school_term_weekday\tile=N2500000E3400000\od.parquet | time_s | 1,758 / 113,852 | 0.85 | 10.00 |
| ↳ 0-10 km | time_s | suppressed | suppressed | suppressed |
| ↳ 10-20 km | time_s | suppressed | suppressed | suppressed |
| ↳ 20-50 km | time_s | 266 / 17,654 | 9.40 | 10.00 |
| ↳ >=50 km | time_s | 1,485 / 94,499 | -0.72 | -10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=am_school_term_weekday\tile=N2500000E3400000\od.parquet | network_time_s | 1,720 / 113,852 | 0.92 | 10.00 |
| ↳ 0-10 km | network_time_s | suppressed | suppressed | suppressed |
| ↳ 10-20 km | network_time_s | suppressed | suppressed | suppressed |
| ↳ 20-50 km | network_time_s | 240 / 17,654 | 9.75 | 10.00 |
| ↳ >=50 km | network_time_s | 1,467 / 94,499 | -0.61 | -10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=am_school_term_weekday\tile=N2500000E3400000\od.parquet | distance_m | suppressed | suppressed | suppressed |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=am_school_term_weekday\tile=N2500000E3450000\od.parquet | time_s | 102,234 / 5,864,002 | -1.27 | -10.00 |
| ↳ 0-10 km | time_s | 532 / 117,678 | 0.75 | 10.00 |
| ↳ 10-20 km | time_s | 2,212 / 246,408 | 0.38 | 10.00 |
| ↳ 20-50 km | time_s | 9,901 / 766,088 | 0.95 | 10.00 |
| ↳ >=50 km | time_s | 89,589 / 4,733,828 | -1.57 | -10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=am_school_term_weekday\tile=N2500000E3450000\od.parquet | network_time_s | 102,418 / 5,864,002 | -1.25 | -10.00 |
| ↳ 0-10 km | network_time_s | 603 / 117,678 | 1.31 | 10.00 |
| ↳ 10-20 km | network_time_s | 2,203 / 246,408 | 0.47 | 10.00 |
| ↳ 20-50 km | network_time_s | 10,013 / 766,088 | 0.79 | 10.00 |
| ↳ >=50 km | network_time_s | 89,599 / 4,733,828 | -1.53 | -10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=am_school_term_weekday\tile=N2500000E3450000\od.parquet | distance_m | 3,473 / 5,864,002 | 273.61 | -130.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=am_school_term_weekday\tile=N2500000E3500000\od.parquet | time_s | 16,557 / 806,401 | 4.58 | 10.00 |
| ↳ 0-10 km | time_s | 57 / 12,822 | -6.49 | -10.00 |
| ↳ 10-20 km | time_s | 446 / 41,666 | -4.30 | -10.00 |
| ↳ 20-50 km | time_s | 2,359 / 170,886 | -0.34 | -10.00 |
| ↳ >=50 km | time_s | 13,695 / 581,027 | 5.77 | 10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=am_school_term_weekday\tile=N2500000E3500000\od.parquet | network_time_s | 16,861 / 806,401 | 4.56 | 10.00 |
| ↳ 0-10 km | network_time_s | suppressed | suppressed | suppressed |
| ↳ 10-20 km | network_time_s | 486 / 41,666 | -4.65 | -10.00 |
| ↳ 20-50 km | network_time_s | 2,390 / 170,886 | -0.15 | -10.00 |
| ↳ >=50 km | network_time_s | 13,947 / 581,027 | 5.72 | 10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=am_school_term_weekday\tile=N2500000E3500000\od.parquet | distance_m | 3,496 / 806,401 | 741.07 | 750.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=am_school_term_weekday\tile=N2550000E3450000\od.parquet | time_s | 397 / 54,606 | 1.89 | 10.00 |
| ↳ 0-10 km | time_s | suppressed | suppressed | suppressed |
| ↳ 10-20 km | time_s | suppressed | suppressed | suppressed |
| ↳ 20-50 km | time_s | 52 / 9,697 | -3.08 | -10.00 |
| ↳ >=50 km | time_s | 335 / 41,936 | 2.78 | 10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=am_school_term_weekday\tile=N2550000E3450000\od.parquet | network_time_s | 367 / 54,606 | 0.95 | 10.00 |
| ↳ 0-10 km | network_time_s | suppressed | suppressed | suppressed |
| ↳ 10-20 km | network_time_s | suppressed | suppressed | suppressed |
| ↳ 20-50 km | network_time_s | suppressed | suppressed | suppressed |
| ↳ >=50 km | network_time_s | 314 / 41,936 | 1.97 | 10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=am_school_term_weekday\tile=N2550000E3450000\od.parquet | distance_m | suppressed | suppressed | suppressed |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=interpeak_school_term_weekday\tile=N2350000E3500000\od.parquet | time_s | 81 / 5,747 | 8.77 | 10.00 |
| ↳ 0-10 km | time_s | suppressed | suppressed | suppressed |
| ↳ 10-20 km | time_s | suppressed | suppressed | suppressed |
| ↳ 20-50 km | time_s | suppressed | suppressed | suppressed |
| ↳ >=50 km | time_s | 75 / 5,188 | 8.67 | 10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=interpeak_school_term_weekday\tile=N2350000E3500000\od.parquet | network_time_s | 60 / 5,747 | 9.33 | 10.00 |
| ↳ 0-10 km | network_time_s | suppressed | suppressed | suppressed |
| ↳ 10-20 km | network_time_s | suppressed | suppressed | suppressed |
| ↳ 20-50 km | network_time_s | suppressed | suppressed | suppressed |
| ↳ >=50 km | network_time_s | 50 / 5,188 | 9.20 | 10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=interpeak_school_term_weekday\tile=N2400000E3400000\od.parquet | time_s | 1,093 / 128,023 | 5.33 | 10.00 |
| ↳ 0-10 km | time_s | suppressed | suppressed | suppressed |
| ↳ 10-20 km | time_s | suppressed | suppressed | suppressed |
| ↳ 20-50 km | time_s | 58 / 7,744 | 8.97 | 10.00 |
| ↳ >=50 km | time_s | 1,018 / 117,910 | 5.09 | 10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=interpeak_school_term_weekday\tile=N2400000E3400000\od.parquet | network_time_s | 1,109 / 128,023 | 4.84 | 10.00 |
| ↳ 0-10 km | network_time_s | suppressed | suppressed | suppressed |
| ↳ 10-20 km | network_time_s | suppressed | suppressed | suppressed |
| ↳ 20-50 km | network_time_s | 67 / 7,744 | 6.42 | 10.00 |
| ↳ >=50 km | network_time_s | 1,014 / 117,910 | 4.60 | 10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=interpeak_school_term_weekday\tile=N2400000E3400000\od.parquet | distance_m | suppressed | suppressed | suppressed |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=interpeak_school_term_weekday\tile=N2400000E3450000\od.parquet | time_s | 19,366 / 3,705,177 | 0.11 | 10.00 |
| ↳ 0-10 km | time_s | suppressed | suppressed | suppressed |
| ↳ 10-20 km | time_s | 210 / 116,005 | 1.52 | 10.00 |
| ↳ 20-50 km | time_s | 2,487 / 886,991 | 2.31 | 10.00 |
| ↳ >=50 km | time_s | 16,640 / 2,669,186 | -0.24 | -10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=interpeak_school_term_weekday\tile=N2400000E3450000\od.parquet | network_time_s | 19,766 / 3,705,177 | 0.05 | 10.00 |
| ↳ 0-10 km | network_time_s | suppressed | suppressed | suppressed |
| ↳ 10-20 km | network_time_s | 184 / 116,005 | 0.65 | 10.00 |
| ↳ 20-50 km | network_time_s | 2,599 / 886,991 | 3.03 | 10.00 |
| ↳ >=50 km | network_time_s | 16,956 / 2,669,186 | -0.41 | -10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=interpeak_school_term_weekday\tile=N2400000E3450000\od.parquet | distance_m | 342 / 3,705,177 | 767.75 | -760.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=interpeak_school_term_weekday\tile=N2400000E3500000\od.parquet | time_s | 35,017 / 6,990,680 | -0.63 | -10.00 |
| ↳ 0-10 km | time_s | 74 / 138,999 | 0.54 | 10.00 |
| ↳ 10-20 km | time_s | 497 / 397,921 | 0.18 | 10.00 |
| ↳ 20-50 km | time_s | 4,331 / 1,782,602 | 1.55 | 10.00 |
| ↳ >=50 km | time_s | 30,115 / 4,671,158 | -0.96 | -10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=interpeak_school_term_weekday\tile=N2400000E3500000\od.parquet | network_time_s | 35,144 / 6,990,680 | -0.62 | -10.00 |
| ↳ 0-10 km | network_time_s | 78 / 138,999 | -0.51 | -10.00 |
| ↳ 10-20 km | network_time_s | 458 / 397,921 | -0.22 | -10.00 |
| ↳ 20-50 km | network_time_s | 4,366 / 1,782,602 | 1.58 | 10.00 |
| ↳ >=50 km | network_time_s | 30,242 / 4,671,158 | -0.94 | -10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=interpeak_school_term_weekday\tile=N2400000E3500000\od.parquet | distance_m | 533 / 6,990,680 | 1542.83 | 10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=interpeak_school_term_weekday\tile=N2450000E3400000\od.parquet | time_s | 10,465 / 1,579,000 | 3.92 | 10.00 |
| ↳ 0-10 km | time_s | suppressed | suppressed | suppressed |
| ↳ 10-20 km | time_s | 56 / 21,008 | 6.07 | 10.00 |
| ↳ 20-50 km | time_s | 914 / 155,680 | 5.91 | 10.00 |
| ↳ >=50 km | time_s | 9,475 / 1,389,994 | 3.72 | 10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=interpeak_school_term_weekday\tile=N2450000E3400000\od.parquet | network_time_s | 10,548 / 1,579,000 | 3.81 | 10.00 |
| ↳ 0-10 km | network_time_s | suppressed | suppressed | suppressed |
| ↳ 10-20 km | network_time_s | 51 / 21,008 | 6.08 | 10.00 |
| ↳ 20-50 km | network_time_s | 891 / 155,680 | 6.30 | 10.00 |
| ↳ >=50 km | network_time_s | 9,588 / 1,389,994 | 3.56 | 10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=interpeak_school_term_weekday\tile=N2450000E3400000\od.parquet | distance_m | 434 / 1,579,000 | -606.29 | -770.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=interpeak_school_term_weekday\tile=N2450000E3450000\od.parquet | time_s | 56,756 / 9,844,913 | -2.09 | -10.00 |
| ↳ 0-10 km | time_s | 386 / 160,040 | 0.10 | 10.00 |
| ↳ 10-20 km | time_s | 1,754 / 441,360 | -0.88 | -10.00 |
| ↳ 20-50 km | time_s | 14,132 / 2,997,877 | -3.29 | -10.00 |
| ↳ >=50 km | time_s | 40,484 / 6,245,636 | -1.74 | -10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=interpeak_school_term_weekday\tile=N2450000E3450000\od.parquet | network_time_s | 56,681 / 9,844,913 | -2.06 | -10.00 |
| ↳ 0-10 km | network_time_s | 387 / 160,040 | 0.13 | 10.00 |
| ↳ 10-20 km | network_time_s | 1,757 / 441,360 | -0.52 | -10.00 |
| ↳ 20-50 km | network_time_s | 14,075 / 2,997,877 | -3.05 | -10.00 |
| ↳ >=50 km | network_time_s | 40,462 / 6,245,636 | -1.80 | -10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=interpeak_school_term_weekday\tile=N2450000E3450000\od.parquet | distance_m | 7,763 / 9,844,913 | -998.20 | 150.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=interpeak_school_term_weekday\tile=N2450000E3500000\od.parquet | time_s | 102,948 / 11,088,258 | -1.17 | -10.00 |
| ↳ 0-10 km | time_s | 787 / 273,093 | -2.81 | -10.00 |
| ↳ 10-20 km | time_s | 4,317 / 769,942 | -2.24 | -10.00 |
| ↳ 20-50 km | time_s | 37,718 / 3,986,118 | -1.15 | -10.00 |
| ↳ >=50 km | time_s | 60,126 / 6,059,105 | -1.09 | -10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=interpeak_school_term_weekday\tile=N2450000E3500000\od.parquet | network_time_s | 102,506 / 11,088,258 | -1.20 | -10.00 |
| ↳ 0-10 km | network_time_s | 744 / 273,093 | -2.96 | -10.00 |
| ↳ 10-20 km | network_time_s | 4,133 / 769,942 | -2.56 | -10.00 |
| ↳ 20-50 km | network_time_s | 38,157 / 3,986,118 | -1.17 | -10.00 |
| ↳ >=50 km | network_time_s | 59,472 / 6,059,105 | -1.11 | -10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=interpeak_school_term_weekday\tile=N2450000E3500000\od.parquet | distance_m | 3,075 / 11,088,258 | 176.50 | -10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=interpeak_school_term_weekday\tile=N2450000E3550000\od.parquet | time_s | 1,866 / 236,962 | 7.41 | 10.00 |
| ↳ 0-10 km | time_s | suppressed | suppressed | suppressed |
| ↳ 10-20 km | time_s | suppressed | suppressed | suppressed |
| ↳ 20-50 km | time_s | 224 / 47,026 | 2.59 | 10.00 |
| ↳ >=50 km | time_s | 1,626 / 181,683 | 8.09 | 10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=interpeak_school_term_weekday\tile=N2450000E3550000\od.parquet | network_time_s | 1,781 / 236,962 | 7.59 | 10.00 |
| ↳ 0-10 km | network_time_s | suppressed | suppressed | suppressed |
| ↳ 10-20 km | network_time_s | suppressed | suppressed | suppressed |
| ↳ 20-50 km | network_time_s | 203 / 47,026 | 1.63 | 10.00 |
| ↳ >=50 km | network_time_s | 1,563 / 181,683 | 8.37 | 10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=interpeak_school_term_weekday\tile=N2450000E3550000\od.parquet | distance_m | 71 / 236,962 | 2438.45 | 990.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=interpeak_school_term_weekday\tile=N2500000E3400000\od.parquet | time_s | 1,303 / 123,920 | 5.83 | 10.00 |
| ↳ 0-10 km | time_s | suppressed | suppressed | suppressed |
| ↳ 10-20 km | time_s | suppressed | suppressed | suppressed |
| ↳ 20-50 km | time_s | 266 / 17,652 | 9.40 | 10.00 |
| ↳ >=50 km | time_s | 1,030 / 104,569 | 4.87 | 10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=interpeak_school_term_weekday\tile=N2500000E3400000\od.parquet | network_time_s | 1,346 / 123,920 | 5.69 | 10.00 |
| ↳ 0-10 km | network_time_s | suppressed | suppressed | suppressed |
| ↳ 10-20 km | network_time_s | suppressed | suppressed | suppressed |
| ↳ 20-50 km | network_time_s | 240 / 17,652 | 9.75 | 10.00 |
| ↳ >=50 km | network_time_s | 1,093 / 104,569 | 4.75 | 10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=interpeak_school_term_weekday\tile=N2500000E3400000\od.parquet | distance_m | 119 / 123,920 | 6.55 | 160.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=interpeak_school_term_weekday\tile=N2500000E3450000\od.parquet | time_s | 72,785 / 6,290,179 | -3.11 | -10.00 |
| ↳ 0-10 km | time_s | 532 / 117,677 | 0.75 | 10.00 |
| ↳ 10-20 km | time_s | 2,171 / 245,280 | 0.49 | 10.00 |
| ↳ 20-50 km | time_s | 7,679 / 748,609 | -0.41 | -10.00 |
| ↳ >=50 km | time_s | 62,403 / 5,178,613 | -3.60 | -10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=interpeak_school_term_weekday\tile=N2500000E3450000\od.parquet | network_time_s | 72,524 / 6,290,179 | -3.11 | -10.00 |
| ↳ 0-10 km | network_time_s | 603 / 117,677 | 1.31 | 10.00 |
| ↳ 10-20 km | network_time_s | 2,162 / 245,280 | 0.56 | 10.00 |
| ↳ 20-50 km | network_time_s | 7,523 / 748,609 | -0.58 | -10.00 |
| ↳ >=50 km | network_time_s | 62,236 / 5,178,613 | -3.59 | -10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=interpeak_school_term_weekday\tile=N2500000E3450000\od.parquet | distance_m | 8,131 / 6,290,179 | 118.76 | 160.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=interpeak_school_term_weekday\tile=N2500000E3500000\od.parquet | time_s | 7,146 / 821,743 | -3.54 | -10.00 |
| ↳ 0-10 km | time_s | suppressed | suppressed | suppressed |
| ↳ 10-20 km | time_s | 382 / 41,094 | -3.35 | -10.00 |
| ↳ 20-50 km | time_s | 1,614 / 167,549 | -4.03 | -10.00 |
| ↳ >=50 km | time_s | 5,101 / 600,297 | -3.38 | -10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=interpeak_school_term_weekday\tile=N2500000E3500000\od.parquet | network_time_s | 7,415 / 821,743 | -3.37 | -10.00 |
| ↳ 0-10 km | network_time_s | suppressed | suppressed | suppressed |
| ↳ 10-20 km | network_time_s | 405 / 41,094 | -3.58 | -10.00 |
| ↳ 20-50 km | network_time_s | 1,700 / 167,549 | -3.75 | -10.00 |
| ↳ >=50 km | network_time_s | 5,274 / 600,297 | -3.22 | -10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=interpeak_school_term_weekday\tile=N2500000E3500000\od.parquet | distance_m | 475 / 821,743 | -221.79 | 160.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=interpeak_school_term_weekday\tile=N2550000E3450000\od.parquet | time_s | 450 / 61,941 | 0.84 | 10.00 |
| ↳ 0-10 km | time_s | suppressed | suppressed | suppressed |
| ↳ 10-20 km | time_s | suppressed | suppressed | suppressed |
| ↳ 20-50 km | time_s | 52 / 9,697 | -3.08 | -10.00 |
| ↳ >=50 km | time_s | 388 / 49,271 | 1.44 | 10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=interpeak_school_term_weekday\tile=N2550000E3450000\od.parquet | network_time_s | 421 / 61,941 | 0.17 | 10.00 |
| ↳ 0-10 km | network_time_s | suppressed | suppressed | suppressed |
| ↳ 10-20 km | network_time_s | suppressed | suppressed | suppressed |
| ↳ 20-50 km | network_time_s | suppressed | suppressed | suppressed |
| ↳ >=50 km | network_time_s | 368 / 49,271 | 0.92 | 10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=interpeak_school_term_weekday\tile=N2550000E3450000\od.parquet | distance_m | suppressed | suppressed | suppressed |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=pm_school_term_weekday\tile=N2350000E3500000\od.parquet | time_s | 85 / 5,348 | 10.00 | 10.00 |
| ↳ 0-10 km | time_s | suppressed | suppressed | suppressed |
| ↳ 10-20 km | time_s | suppressed | suppressed | suppressed |
| ↳ 20-50 km | time_s | suppressed | suppressed | suppressed |
| ↳ >=50 km | time_s | 78 / 4,715 | 10.00 | 10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=pm_school_term_weekday\tile=N2350000E3500000\od.parquet | network_time_s | 86 / 5,348 | 9.07 | 10.00 |
| ↳ 0-10 km | network_time_s | suppressed | suppressed | suppressed |
| ↳ 10-20 km | network_time_s | suppressed | suppressed | suppressed |
| ↳ 20-50 km | network_time_s | suppressed | suppressed | suppressed |
| ↳ >=50 km | network_time_s | 76 / 4,715 | 8.95 | 10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=pm_school_term_weekday\tile=N2400000E3400000\od.parquet | time_s | 1,566 / 118,599 | 8.91 | 10.00 |
| ↳ 0-10 km | time_s | suppressed | suppressed | suppressed |
| ↳ 10-20 km | time_s | suppressed | suppressed | suppressed |
| ↳ 20-50 km | time_s | 106 / 8,450 | 9.06 | 10.00 |
| ↳ >=50 km | time_s | 1,441 / 107,791 | 8.92 | 10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=pm_school_term_weekday\tile=N2400000E3400000\od.parquet | network_time_s | 1,624 / 118,599 | 8.77 | 10.00 |
| ↳ 0-10 km | network_time_s | suppressed | suppressed | suppressed |
| ↳ 10-20 km | network_time_s | suppressed | suppressed | suppressed |
| ↳ 20-50 km | network_time_s | 98 / 8,450 | 8.98 | 10.00 |
| ↳ >=50 km | network_time_s | 1,500 / 107,791 | 8.73 | 10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=pm_school_term_weekday\tile=N2400000E3400000\od.parquet | distance_m | suppressed | suppressed | suppressed |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=pm_school_term_weekday\tile=N2400000E3450000\od.parquet | time_s | 24,513 / 3,668,424 | 2.42 | 10.00 |
| ↳ 0-10 km | time_s | suppressed | suppressed | suppressed |
| ↳ 10-20 km | time_s | 215 / 117,074 | 1.35 | 10.00 |
| ↳ 20-50 km | time_s | 2,728 / 931,085 | 1.91 | 10.00 |
| ↳ >=50 km | time_s | 21,541 / 2,587,266 | 2.50 | 10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=pm_school_term_weekday\tile=N2400000E3450000\od.parquet | network_time_s | 24,343 / 3,668,424 | 2.61 | 10.00 |
| ↳ 0-10 km | network_time_s | suppressed | suppressed | suppressed |
| ↳ 10-20 km | network_time_s | 184 / 117,074 | 0.43 | 10.00 |
| ↳ 20-50 km | network_time_s | 2,890 / 931,085 | 2.51 | 10.00 |
| ↳ >=50 km | network_time_s | 21,242 / 2,587,266 | 2.64 | 10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=pm_school_term_weekday\tile=N2400000E3450000\od.parquet | distance_m | 395 / 3,668,424 | 4396.71 | 4720.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=pm_school_term_weekday\tile=N2400000E3500000\od.parquet | time_s | 45,761 / 6,694,914 | 1.90 | 10.00 |
| ↳ 0-10 km | time_s | 76 / 138,999 | 0.53 | 10.00 |
| ↳ 10-20 km | time_s | 500 / 400,548 | 0.16 | 10.00 |
| ↳ 20-50 km | time_s | 4,876 / 1,875,387 | 0.76 | 10.00 |
| ↳ >=50 km | time_s | 40,309 / 4,279,980 | 2.06 | 10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=pm_school_term_weekday\tile=N2400000E3500000\od.parquet | network_time_s | 45,679 / 6,694,914 | 1.96 | 10.00 |
| ↳ 0-10 km | network_time_s | 78 / 138,999 | -0.51 | -10.00 |
| ↳ 10-20 km | network_time_s | 463 / 400,548 | -0.45 | -10.00 |
| ↳ 20-50 km | network_time_s | 4,893 / 1,875,387 | 0.73 | 10.00 |
| ↳ >=50 km | network_time_s | 40,245 / 4,279,980 | 2.14 | 10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=pm_school_term_weekday\tile=N2400000E3500000\od.parquet | distance_m | 868 / 6,694,914 | 786.44 | 440.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=pm_school_term_weekday\tile=N2450000E3400000\od.parquet | time_s | 10,900 / 1,485,606 | 4.16 | 10.00 |
| ↳ 0-10 km | time_s | suppressed | suppressed | suppressed |
| ↳ 10-20 km | time_s | 67 / 21,244 | 6.42 | 10.00 |
| ↳ 20-50 km | time_s | 993 / 160,868 | 5.95 | 10.00 |
| ↳ >=50 km | time_s | 9,818 / 1,291,082 | 3.96 | 10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=pm_school_term_weekday\tile=N2450000E3400000\od.parquet | network_time_s | 11,002 / 1,485,606 | 4.25 | 10.00 |
| ↳ 0-10 km | network_time_s | suppressed | suppressed | suppressed |
| ↳ 10-20 km | network_time_s | 50 / 21,244 | 5.20 | 10.00 |
| ↳ 20-50 km | network_time_s | 943 / 160,868 | 6.12 | 10.00 |
| ↳ >=50 km | network_time_s | 9,990 / 1,291,082 | 4.07 | 10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=pm_school_term_weekday\tile=N2450000E3400000\od.parquet | distance_m | 496 / 1,485,606 | -1143.21 | -2100.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=pm_school_term_weekday\tile=N2450000E3450000\od.parquet | time_s | 66,609 / 9,804,228 | -1.41 | -10.00 |
| ↳ 0-10 km | time_s | 394 / 163,411 | 0.00 | 0.00 |
| ↳ 10-20 km | time_s | 1,785 / 460,712 | -0.81 | -10.00 |
| ↳ 20-50 km | time_s | 16,556 / 3,112,570 | -2.36 | -10.00 |
| ↳ >=50 km | time_s | 47,874 / 6,067,535 | -1.12 | -10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=pm_school_term_weekday\tile=N2450000E3450000\od.parquet | network_time_s | 66,986 / 9,804,228 | -1.37 | -10.00 |
| ↳ 0-10 km | network_time_s | 392 / 163,411 | 0.15 | 10.00 |
| ↳ 10-20 km | network_time_s | 1,877 / 460,712 | -1.05 | -10.00 |
| ↳ 20-50 km | network_time_s | 16,404 / 3,112,570 | -2.19 | -10.00 |
| ↳ >=50 km | network_time_s | 48,313 / 6,067,535 | -1.11 | -10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=pm_school_term_weekday\tile=N2450000E3450000\od.parquet | distance_m | 2,661 / 9,804,228 | -1434.27 | -2100.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=pm_school_term_weekday\tile=N2450000E3500000\od.parquet | time_s | 123,167 / 10,845,293 | -1.01 | -10.00 |
| ↳ 0-10 km | time_s | 781 / 273,411 | -2.88 | -10.00 |
| ↳ 10-20 km | time_s | 4,372 / 776,580 | -2.29 | -10.00 |
| ↳ 20-50 km | time_s | 41,628 / 4,098,665 | -0.93 | -10.00 |
| ↳ >=50 km | time_s | 76,386 / 5,696,637 | -0.96 | -10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=pm_school_term_weekday\tile=N2450000E3500000\od.parquet | network_time_s | 122,859 / 10,845,293 | -1.04 | -10.00 |
| ↳ 0-10 km | network_time_s | 749 / 273,411 | -2.92 | -10.00 |
| ↳ 10-20 km | network_time_s | 4,247 / 776,580 | -2.57 | -10.00 |
| ↳ 20-50 km | network_time_s | 42,020 / 4,098,665 | -0.94 | -10.00 |
| ↳ >=50 km | network_time_s | 75,843 / 5,696,637 | -0.99 | -10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=pm_school_term_weekday\tile=N2450000E3500000\od.parquet | distance_m | 3,170 / 10,845,293 | -416.05 | -270.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=pm_school_term_weekday\tile=N2450000E3550000\od.parquet | time_s | 1,575 / 217,224 | 2.39 | 10.00 |
| ↳ 0-10 km | time_s | suppressed | suppressed | suppressed |
| ↳ 10-20 km | time_s | suppressed | suppressed | suppressed |
| ↳ 20-50 km | time_s | 256 / 48,231 | 1.25 | 10.00 |
| ↳ >=50 km | time_s | 1,304 / 160,740 | 2.59 | 10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=pm_school_term_weekday\tile=N2450000E3550000\od.parquet | network_time_s | 1,518 / 217,224 | 2.23 | 10.00 |
| ↳ 0-10 km | network_time_s | suppressed | suppressed | suppressed |
| ↳ 10-20 km | network_time_s | suppressed | suppressed | suppressed |
| ↳ 20-50 km | network_time_s | 222 / 48,231 | 0.27 | 10.00 |
| ↳ >=50 km | network_time_s | 1,281 / 160,740 | 2.52 | 10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=pm_school_term_weekday\tile=N2450000E3550000\od.parquet | distance_m | 76 / 217,224 | -661.18 | 990.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=pm_school_term_weekday\tile=N2500000E3400000\od.parquet | time_s | 1,180 / 106,409 | 6.22 | 10.00 |
| ↳ 0-10 km | time_s | suppressed | suppressed | suppressed |
| ↳ 10-20 km | time_s | suppressed | suppressed | suppressed |
| ↳ 20-50 km | time_s | 266 / 17,654 | 9.40 | 10.00 |
| ↳ >=50 km | time_s | 907 / 87,056 | 5.26 | 10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=pm_school_term_weekday\tile=N2500000E3400000\od.parquet | network_time_s | 1,263 / 106,409 | 5.93 | 10.00 |
| ↳ 0-10 km | network_time_s | suppressed | suppressed | suppressed |
| ↳ 10-20 km | network_time_s | suppressed | suppressed | suppressed |
| ↳ 20-50 km | network_time_s | 240 / 17,654 | 9.75 | 10.00 |
| ↳ >=50 km | network_time_s | 1,010 / 87,056 | 4.97 | 10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=pm_school_term_weekday\tile=N2500000E3400000\od.parquet | distance_m | suppressed | suppressed | suppressed |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=pm_school_term_weekday\tile=N2500000E3450000\od.parquet | time_s | 78,184 / 5,643,277 | 0.36 | 10.00 |
| ↳ 0-10 km | time_s | 532 / 117,678 | 0.75 | 10.00 |
| ↳ 10-20 km | time_s | 2,227 / 246,410 | 0.32 | 10.00 |
| ↳ 20-50 km | time_s | 9,260 / 767,051 | 1.38 | 10.00 |
| ↳ >=50 km | time_s | 66,165 / 4,512,138 | 0.21 | 10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=pm_school_term_weekday\tile=N2500000E3450000\od.parquet | network_time_s | 78,721 / 5,643,277 | 0.44 | 10.00 |
| ↳ 0-10 km | network_time_s | 603 / 117,678 | 1.31 | 10.00 |
| ↳ 10-20 km | network_time_s | 2,220 / 246,410 | 0.40 | 10.00 |
| ↳ 20-50 km | network_time_s | 9,260 / 767,051 | 1.22 | 10.00 |
| ↳ >=50 km | network_time_s | 66,638 / 4,512,138 | 0.32 | 10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=pm_school_term_weekday\tile=N2500000E3450000\od.parquet | distance_m | 3,637 / 5,643,277 | -349.73 | -1080.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=pm_school_term_weekday\tile=N2500000E3500000\od.parquet | time_s | 15,780 / 805,973 | 3.24 | 10.00 |
| ↳ 0-10 km | time_s | 50 / 12,820 | -6.00 | -10.00 |
| ↳ 10-20 km | time_s | 408 / 41,673 | -3.77 | -10.00 |
| ↳ 20-50 km | time_s | 2,326 / 171,823 | -1.26 | -10.00 |
| ↳ >=50 km | time_s | 12,996 / 579,657 | 4.31 | 10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=pm_school_term_weekday\tile=N2500000E3500000\od.parquet | network_time_s | 16,098 / 805,973 | 3.16 | 10.00 |
| ↳ 0-10 km | network_time_s | suppressed | suppressed | suppressed |
| ↳ 10-20 km | network_time_s | 417 / 41,673 | -3.76 | -10.00 |
| ↳ 20-50 km | network_time_s | 2,404 / 171,823 | -1.14 | -10.00 |
| ↳ >=50 km | network_time_s | 13,242 / 579,657 | 4.18 | 10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=pm_school_term_weekday\tile=N2500000E3500000\od.parquet | distance_m | 161 / 805,973 | -70.06 | -130.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=pm_school_term_weekday\tile=N2550000E3450000\od.parquet | time_s | 392 / 52,912 | 2.14 | 10.00 |
| ↳ 0-10 km | time_s | suppressed | suppressed | suppressed |
| ↳ 10-20 km | time_s | suppressed | suppressed | suppressed |
| ↳ 20-50 km | time_s | 52 / 9,697 | -3.08 | -10.00 |
| ↳ >=50 km | time_s | 330 / 40,242 | 3.09 | 10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=pm_school_term_weekday\tile=N2550000E3450000\od.parquet | network_time_s | 372 / 52,912 | 0.91 | 10.00 |
| ↳ 0-10 km | network_time_s | suppressed | suppressed | suppressed |
| ↳ 10-20 km | network_time_s | suppressed | suppressed | suppressed |
| ↳ 20-50 km | network_time_s | suppressed | suppressed | suppressed |
| ↳ >=50 km | network_time_s | 319 / 40,242 | 1.91 | 10.00 |
| data\results\od\state=2021\area=pilot\scenario=baseline\mode=car\period=pm_school_term_weekday\tile=N2550000E3450000\od.parquet | distance_m | suppressed | suppressed | suppressed |

## Cell density classes

Status: identical

Verdict: changed
