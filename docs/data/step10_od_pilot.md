# Step 10 O-D pilot: 2021 / pilot

- Scenario / resolution: baseline / 1000 m
- National estimate: 544,000 1 km cells, scaled linearly from pilot rates.
- Jobs within a time threshold sum complete 1-minute bins below that threshold; origins with no jobs in those bins count as zero.

> **Status:** The measurements below are the committed S10a baseline. S10b
> density and O-D reruns were not run here. After running them, regenerate this
> report with `python -m mobgrid.od report --state 2021 --area pilot` for local
> density shares, leg costs, accessibility with and without legs, and the
> nearest-service, car energy/km and intra-cell summaries.

## Run time and energy storage

| Mode | Period | ms/origin | Pilot search time (s) | Cutoff-hit share | National estimate (h) | Energy unit (kJ) | Rows overflowing 0.1 kJ |
|---|---|---:|---:|---:|---:|---:|---:|
| car | free_flow | 130.868 | 900.8 | 100.0% | 19.8 | 0.1 | 0 |
| car | am_school_term_weekday | 72.624 | 499.9 | 100.0% | 11.0 | 0.1 | 0 |
| bike | free_flow | 13.992 | 96.3 | 100.0% | 2.1 | 0.1 | 0 |

## Output sizes and national estimates

| Mode | Period | Product | Pilot rows | Pilot MB | Estimated national MB | Maximum curve-bin indices |
|---|---|---|---:|---:|---:|---|
| car | free_flow | od | 41,342,664 | 223.254 | 17644.9 | {'time': 119, 'energy': 65, 'distance': 751} |
| car | free_flow | curves | 66,230,690 | 294.712 | 23292.7 | {'time': 119, 'energy': 65, 'distance': 751} |
| car | free_flow | nearest | 347,275 | 2.153 | 170.2 | {'time': 119, 'energy': 65, 'distance': 751} |
| car | am_school_term_weekday | od | 39,956,418 | 217.431 | 17184.7 | {'distance': 667, 'time': 119, 'energy': 65} |
| car | am_school_term_weekday | curves | 62,750,055 | 281.627 | 22258.5 | {'distance': 667, 'time': 119, 'energy': 65} |
| car | am_school_term_weekday | nearest | 347,216 | 2.152 | 170.1 | {'distance': 667, 'time': 119, 'energy': 65} |
| bike | free_flow | od | 1,259,112 | 11.651 | 920.9 | {'distance': 60, 'time': 59, 'energy': 163} |
| bike | free_flow | curves | 13,394,897 | 55.587 | 4393.3 | {'distance': 60, 'time': 59, 'energy': 163} |
| bike | free_flow | nearest | 253,460 | 1.702 | 134.5 | {'distance': 60, 'time': 59, 'energy': 163} |

## Jobs accessibility by residents tertile

| Mode | Period | Minutes | Residents tertile | Origins | P10 jobs | Median jobs | P90 jobs |
|---|---|---:|---|---:|---:|---:|---:|
| car | free_flow | 15 | sparse | 2,295 | 1714.0 | 5956.9 | 16718.0 |
| car | free_flow | 15 | intermediate | 2,294 | 3161.3 | 8651.1 | 23456.8 |
| car | free_flow | 15 | dense | 2,294 | 5247.2 | 13250.5 | 98966.5 |
| car | free_flow | 30 | sparse | 2,295 | 14333.6 | 30670.5 | 180665.5 |
| car | free_flow | 30 | intermediate | 2,294 | 16258.3 | 48201.4 | 217921.2 |
| car | free_flow | 30 | dense | 2,294 | 18924.6 | 110992.6 | 502890.2 |
| car | free_flow | 45 | sparse | 2,295 | 28998.8 | 166490.0 | 578275.0 |
| car | free_flow | 45 | intermediate | 2,294 | 35921.4 | 267396.2 | 597757.5 |
| car | free_flow | 45 | dense | 2,294 | 69508.5 | 502151.4 | 640383.4 |
| car | am_school_term_weekday | 15 | sparse | 2,295 | 1702.6 | 5896.1 | 14986.1 |
| car | am_school_term_weekday | 15 | intermediate | 2,294 | 3161.3 | 8478.5 | 20513.5 |
| car | am_school_term_weekday | 15 | dense | 2,294 | 5213.0 | 12457.4 | 68364.7 |
| car | am_school_term_weekday | 30 | sparse | 2,295 | 12894.0 | 27572.7 | 93512.5 |
| car | am_school_term_weekday | 30 | intermediate | 2,294 | 15434.5 | 39310.5 | 111755.4 |
| car | am_school_term_weekday | 30 | dense | 2,294 | 18073.2 | 61993.3 | 374112.6 |
| car | am_school_term_weekday | 45 | sparse | 2,295 | 25669.5 | 86829.2 | 379799.1 |
| car | am_school_term_weekday | 45 | intermediate | 2,294 | 31824.4 | 109782.8 | 421386.8 |
| car | am_school_term_weekday | 45 | dense | 2,294 | 44609.7 | 225263.9 | 582114.6 |
| bike | free_flow | 15 | sparse | 2,295 | 10.4 | 95.6 | 657.1 |
| bike | free_flow | 15 | intermediate | 2,294 | 52.2 | 259.9 | 1139.3 |
| bike | free_flow | 15 | dense | 2,294 | 197.1 | 841.7 | 8619.1 |
| bike | free_flow | 30 | sparse | 2,295 | 110.3 | 667.1 | 3165.2 |
| bike | free_flow | 30 | intermediate | 2,294 | 357.2 | 1476.6 | 4567.6 |
| bike | free_flow | 30 | dense | 2,294 | 719.6 | 3138.6 | 32736.6 |
| bike | free_flow | 45 | sparse | 2,295 | 450.0 | 1883.8 | 7673.6 |
| bike | free_flow | 45 | intermediate | 2,294 | 915.9 | 3768.5 | 11230.8 |
| bike | free_flow | 45 | dense | 2,294 | 2078.5 | 6752.3 | 87636.3 |

## Median time to nearest service or nature class

| Mode | Period | Type | Reachable origins | Median minutes |
|---|---|---|---:|---:|
| car | free_flow | Primary school | 6,883 | 2.33 |
| car | free_flow | Lower secondary | 6,883 | 7.33 |
| car | free_flow | Upper secondary | 6,883 | 11.33 |
| car | free_flow | University | 6,883 | 31.67 |
| car | free_flow | Childcare | 6,883 | 6.00 |
| car | free_flow | Large food stores | 6,883 | 5.83 |
| car | free_flow | Convenience stores | 6,883 | 9.17 |
| car | free_flow | Employment and public-service desks | 6,883 | 10.00 |
| car | free_flow | Town hall | 6,883 | 2.33 |
| car | free_flow | Bank | 6,883 | 6.67 |
| car | free_flow | Post office | 6,883 | 3.50 |
| car | free_flow | Hospital | 6,883 | 14.67 |
| car | free_flow | General practitioner | 6,883 | 3.83 |
| car | free_flow | Ophthalmologist | 6,883 | 11.50 |
| car | free_flow | Dentist | 6,883 | 5.00 |
| car | free_flow | Sports | 6,883 | 3.17 |
| car | free_flow | Restaurants | 6,883 | 2.17 |
| car | free_flow | forest | 6,883 | 0.00 |
| car | free_flow | park | 6,883 | 7.00 |
| car | free_flow | sea_beach | 6,883 | 53.00 |
| car | free_flow | river | 6,883 | 8.00 |
| car | am_school_term_weekday | Primary school | 6,883 | 2.33 |
| car | am_school_term_weekday | Lower secondary | 6,883 | 7.33 |
| car | am_school_term_weekday | Upper secondary | 6,883 | 11.50 |
| car | am_school_term_weekday | University | 6,883 | 35.33 |
| car | am_school_term_weekday | Childcare | 6,883 | 6.00 |
| car | am_school_term_weekday | Large food stores | 6,883 | 5.83 |
| car | am_school_term_weekday | Convenience stores | 6,883 | 9.17 |
| car | am_school_term_weekday | Employment and public-service desks | 6,883 | 10.00 |
| car | am_school_term_weekday | Town hall | 6,883 | 2.33 |
| car | am_school_term_weekday | Bank | 6,883 | 6.67 |
| car | am_school_term_weekday | Post office | 6,883 | 3.50 |
| car | am_school_term_weekday | Hospital | 6,883 | 15.17 |
| car | am_school_term_weekday | General practitioner | 6,883 | 3.83 |
| car | am_school_term_weekday | Ophthalmologist | 6,883 | 11.67 |
| car | am_school_term_weekday | Dentist | 6,883 | 5.00 |
| car | am_school_term_weekday | Sports | 6,883 | 3.17 |
| car | am_school_term_weekday | Restaurants | 6,883 | 2.17 |
| car | am_school_term_weekday | forest | 6,883 | 0.00 |
| car | am_school_term_weekday | park | 6,883 | 7.00 |
| car | am_school_term_weekday | sea_beach | 6,817 | 61.83 |
| car | am_school_term_weekday | river | 6,883 | 8.17 |
| bike | free_flow | Primary school | 6,878 | 9.75 |
| bike | free_flow | Lower secondary | 6,194 | 27.83 |
| bike | free_flow | Upper secondary | 4,304 | 33.00 |
| bike | free_flow | University | 883 | 37.17 |
| bike | free_flow | Childcare | 6,328 | 23.33 |
| bike | free_flow | Large food stores | 6,469 | 23.00 |
| bike | free_flow | Convenience stores | 5,269 | 32.83 |
| bike | free_flow | Employment and public-service desks | 5,412 | 35.17 |
| bike | free_flow | Town hall | 6,851 | 9.67 |
| bike | free_flow | Bank | 6,089 | 25.00 |
| bike | free_flow | Post office | 6,879 | 14.00 |
| bike | free_flow | Hospital | 3,192 | 37.17 |
| bike | free_flow | General practitioner | 6,851 | 16.00 |
| bike | free_flow | Ophthalmologist | 4,327 | 33.83 |
| bike | free_flow | Dentist | 6,692 | 20.00 |
| bike | free_flow | Sports | 6,876 | 12.83 |
| bike | free_flow | Restaurants | 6,881 | 9.17 |
| bike | free_flow | forest | 6,883 | 0.00 |
| bike | free_flow | park | 6,010 | 25.50 |
| bike | free_flow | sea_beach | 635 | 27.50 |
| bike | free_flow | river | 5,177 | 23.33 |

## Product validation

- Fixed seed: 2021; origins per mode/period: 50.

| Mode | Period | Origins | O-D rows | Curve rows | Nearest rows | Status |
|---|---|---:|---:|---:|---:|---|
| car | free_flow | 50 | 296898 | 477335 | 2499 | passed |
| car | am_school_term_weekday | 50 | 285140 | 451598 | 2498 | passed |
| bike | free_flow | 50 | 9325 | 99446 | 1836 | passed |
