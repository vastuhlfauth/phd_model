# Step 10 O-D pilot: 2021 / pilot

- Scenario / resolution: baseline / 1000 m
- National estimate: 544,000 1 km cells, scaled linearly from pilot rates.
- Jobs within a time threshold sum complete 1-minute bins below that threshold; origins with no jobs in those bins count as zero.

## Local 4 km activity-density classes

Classes use residents plus jobs within 4 km at the cell representative point. Thresholds are activities per km² and remain TODO(confirm).

| Class | Threshold | Gironde cells | Share of cells | Residents | Share of residents |
|---|---|---:|---:|---:|---:|
| dense | >= 2200 | 196 | 1.9% | 596,847 | 37.3% |
| intermediate | 435 to <2200 | 657 | 6.4% | 390,643 | 24.4% |
| sparse | 50 to <435 | 4,933 | 48.3% | 546,922 | 34.2% |
| very_sparse | < 50 | 4,434 | 43.4% | 63,799 | 4.0% |

## Terminal-leg times and energies by local class

Car walking time and energy are totals for both walking ends; parking is destination-side. Bike handling covers both ends.
The car walking split and class-to-Shoup parking mapping remain TODO(confirm).

| Class | Car walking (min) | Car walking energy (kJ) | Parking (min) | Parking energy (kJ) | Bike handling (min) | Bike handling energy (kJ) |
|---|---:|---:|---:|---:|---:|---:|
| dense | 1.70 | 23.05 | 5.00 | 27.08 | 2.00 | 5.42 |
| intermediate | 1.10 | 14.91 | 2.00 | 10.83 | 2.00 | 5.42 |
| sparse | 1.20 | 16.27 | 0.50 | 2.71 | 2.00 | 5.42 |
| very_sparse | 1.20 | 16.27 | 0.00 | 0.00 | 2.00 | 5.42 |

## Run time and energy storage

| Mode | Period | ms/origin | Pilot search time (s) | Cutoff-hit share | National estimate (h) | Energy unit (kJ) | Rows overflowing 0.1 kJ |
|---|---|---:|---:|---:|---:|---:|---:|
| car | free_flow | 39.382 | 271.1 | 100.0% | 6.0 | 0.1 | 0 |
| car | am_school_term_weekday | 36.001 | 247.8 | 100.0% | 5.4 | 0.1 | 0 |
| car | interpeak_school_term_weekday | 40.746 | 280.5 | 100.0% | 6.2 | 0.1 | 0 |
| car | pm_school_term_weekday | 38.417 | 264.4 | 100.0% | 5.8 | 0.1 | 0 |
| bike | free_flow | 2.603 | 17.9 | 100.0% | 0.4 | 0.1 | 0 |

## Output sizes and national estimates

| Mode | Period | Product | Pilot rows | Pilot MB | Estimated national MB | Maximum curve-bin indices |
|---|---|---|---:|---:|---:|---|
| car | free_flow | od | 41,206,224 | 267.081 | 21108.8 | {'time': 119, 'distance': 751, 'energy': 66} |
| car | free_flow | curves | 65,746,770 | 292.387 | 23108.9 | {'time': 119, 'distance': 751, 'energy': 66} |
| car | free_flow | nearest | 348,240 | 2.170 | 171.5 | {'time': 119, 'distance': 751, 'energy': 66} |
| car | am_school_term_weekday | od | 39,736,937 | 260.028 | 20551.4 | {'energy': 77, 'time': 119, 'distance': 661} |
| car | am_school_term_weekday | curves | 62,956,661 | 282.656 | 22339.8 | {'energy': 77, 'time': 119, 'distance': 661} |
| car | am_school_term_weekday | nearest | 348,508 | 2.186 | 172.8 | {'energy': 77, 'time': 119, 'distance': 661} |
| car | interpeak_school_term_weekday | od | 40,876,618 | 265.847 | 21011.3 | {'distance': 751, 'time': 119, 'energy': 69} |
| car | interpeak_school_term_weekday | curves | 65,241,377 | 291.460 | 23035.6 | {'distance': 751, 'time': 119, 'energy': 69} |
| car | interpeak_school_term_weekday | nearest | 348,238 | 2.175 | 171.9 | {'distance': 751, 'time': 119, 'energy': 69} |
| car | pm_school_term_weekday | od | 39,448,389 | 258.697 | 20446.2 | {'time': 119, 'energy': 79, 'distance': 616} |
| car | pm_school_term_weekday | curves | 62,591,210 | 281.133 | 22219.4 | {'time': 119, 'energy': 79, 'distance': 616} |
| car | pm_school_term_weekday | nearest | 348,479 | 2.182 | 172.4 | {'time': 119, 'energy': 79, 'distance': 616} |
| bike | free_flow | od | 1,180,426 | 12.283 | 970.8 | {'energy': 164, 'distance': 58, 'time': 59} |
| bike | free_flow | curves | 12,775,926 | 53.374 | 4218.4 | {'energy': 164, 'distance': 58, 'time': 59} |
| bike | free_flow | nearest | 249,359 | 1.676 | 132.4 | {'energy': 164, 'distance': 58, 'time': 59} |

## Jobs within 15, 30 and 45 minutes by residents tertile

| Mode | Period | Terminal legs | Minutes | Residents tertile | Origins | P10 jobs | Median jobs | P90 jobs |
|---|---|---:|---|---:|---:|---:|---:|---:|
| car | free_flow | with | 15 | sparse | 2,295 | 1315.2 | 4535.7 | 10897.1 |
| car | free_flow | with | 15 | intermediate | 2,294 | 2254.0 | 6591.6 | 13613.4 |
| car | free_flow | with | 15 | dense | 2,294 | 4143.9 | 9335.0 | 29452.3 |
| car | free_flow | with | 30 | sparse | 2,295 | 10697.9 | 24784.5 | 82042.7 |
| car | free_flow | with | 30 | intermediate | 2,294 | 13855.7 | 38174.9 | 105686.9 |
| car | free_flow | with | 30 | dense | 2,294 | 17008.0 | 58501.3 | 357305.9 |
| car | free_flow | with | 45 | sparse | 2,295 | 25878.1 | 90107.2 | 476765.3 |
| car | free_flow | with | 45 | intermediate | 2,294 | 30520.8 | 142522.9 | 519320.0 |
| car | free_flow | with | 45 | dense | 2,294 | 51278.6 | 342420.9 | 627696.9 |
| car | free_flow | without | 15 | sparse | 2,295 | 1645.1 | 5835.6 | 16405.8 |
| car | free_flow | without | 15 | intermediate | 2,294 | 3050.8 | 8536.7 | 23240.0 |
| car | free_flow | without | 15 | dense | 2,294 | 5177.0 | 13140.6 | 96728.6 |
| car | free_flow | without | 30 | sparse | 2,295 | 14119.5 | 30326.0 | 178035.1 |
| car | free_flow | without | 30 | intermediate | 2,294 | 16088.0 | 47761.8 | 214568.6 |
| car | free_flow | without | 30 | dense | 2,294 | 18765.2 | 108641.4 | 499953.3 |
| car | free_flow | without | 45 | sparse | 2,295 | 28550.6 | 163452.1 | 576437.2 |
| car | free_flow | without | 45 | intermediate | 2,294 | 35373.9 | 264776.0 | 597163.0 |
| car | free_flow | without | 45 | dense | 2,294 | 68013.3 | 499580.7 | 639627.8 |
| car | am_school_term_weekday | with | 15 | sparse | 2,295 | 1312.5 | 4479.3 | 10331.6 |
| car | am_school_term_weekday | with | 15 | intermediate | 2,294 | 2254.0 | 6552.6 | 13001.1 |
| car | am_school_term_weekday | with | 15 | dense | 2,294 | 4124.6 | 9071.7 | 26508.6 |
| car | am_school_term_weekday | with | 30 | sparse | 2,295 | 9742.9 | 23110.6 | 59620.8 |
| car | am_school_term_weekday | with | 30 | intermediate | 2,294 | 13443.6 | 32492.1 | 69127.5 |
| car | am_school_term_weekday | with | 30 | dense | 2,294 | 16369.1 | 48119.4 | 224735.2 |
| car | am_school_term_weekday | with | 45 | sparse | 2,295 | 23926.7 | 67352.0 | 245404.8 |
| car | am_school_term_weekday | with | 45 | intermediate | 2,294 | 27834.2 | 83817.8 | 280355.2 |
| car | am_school_term_weekday | with | 45 | dense | 2,294 | 36710.7 | 150822.2 | 555679.9 |
| car | am_school_term_weekday | without | 15 | sparse | 2,295 | 1628.5 | 5802.7 | 14871.8 |
| car | am_school_term_weekday | without | 15 | intermediate | 2,294 | 3050.8 | 8338.8 | 20079.4 |
| car | am_school_term_weekday | without | 15 | dense | 2,294 | 5117.3 | 12308.3 | 67052.3 |
| car | am_school_term_weekday | without | 30 | sparse | 2,295 | 12600.1 | 27383.6 | 92245.5 |
| car | am_school_term_weekday | without | 30 | intermediate | 2,294 | 15258.2 | 38873.4 | 111086.2 |
| car | am_school_term_weekday | without | 30 | dense | 2,294 | 17883.7 | 61278.3 | 371963.0 |
| car | am_school_term_weekday | without | 45 | sparse | 2,295 | 25407.8 | 86035.7 | 377295.6 |
| car | am_school_term_weekday | without | 45 | intermediate | 2,294 | 31500.7 | 108602.8 | 417326.9 |
| car | am_school_term_weekday | without | 45 | dense | 2,294 | 44365.0 | 223107.1 | 581557.7 |
| car | interpeak_school_term_weekday | with | 15 | sparse | 2,295 | 1315.2 | 4497.6 | 10720.9 |
| car | interpeak_school_term_weekday | with | 15 | intermediate | 2,294 | 2254.0 | 6569.5 | 13418.0 |
| car | interpeak_school_term_weekday | with | 15 | dense | 2,294 | 4143.9 | 9216.5 | 28452.1 |
| car | interpeak_school_term_weekday | with | 30 | sparse | 2,295 | 10336.2 | 24401.5 | 75251.4 |
| car | interpeak_school_term_weekday | with | 30 | intermediate | 2,294 | 13813.2 | 37176.1 | 89382.4 |
| car | interpeak_school_term_weekday | with | 30 | dense | 2,294 | 16848.0 | 54443.1 | 313907.3 |
| car | interpeak_school_term_weekday | with | 45 | sparse | 2,295 | 25645.4 | 81817.0 | 408133.5 |
| car | interpeak_school_term_weekday | with | 45 | intermediate | 2,294 | 30351.8 | 115270.6 | 456419.2 |
| car | interpeak_school_term_weekday | with | 45 | dense | 2,294 | 48985.0 | 261269.8 | 604941.0 |
| car | interpeak_school_term_weekday | without | 15 | sparse | 2,295 | 1645.1 | 5817.0 | 16042.8 |
| car | interpeak_school_term_weekday | without | 15 | intermediate | 2,294 | 3050.8 | 8437.8 | 22250.2 |
| car | interpeak_school_term_weekday | without | 15 | dense | 2,294 | 5158.1 | 12950.4 | 87944.4 |
| car | interpeak_school_term_weekday | without | 30 | sparse | 2,295 | 13929.0 | 29472.2 | 154182.7 |
| car | interpeak_school_term_weekday | without | 30 | intermediate | 2,294 | 16007.9 | 45334.3 | 182204.0 |
| car | interpeak_school_term_weekday | without | 30 | dense | 2,294 | 18671.7 | 83851.7 | 461830.0 |
| car | interpeak_school_term_weekday | without | 45 | sparse | 2,295 | 28418.0 | 129862.6 | 540453.5 |
| car | interpeak_school_term_weekday | without | 45 | intermediate | 2,294 | 34973.7 | 201451.2 | 572288.0 |
| car | interpeak_school_term_weekday | without | 45 | dense | 2,294 | 60717.9 | 421596.5 | 618635.9 |
| car | pm_school_term_weekday | with | 15 | sparse | 2,295 | 1315.2 | 4475.8 | 10331.6 |
| car | pm_school_term_weekday | with | 15 | intermediate | 2,294 | 2254.0 | 6554.4 | 13017.3 |
| car | pm_school_term_weekday | with | 15 | dense | 2,294 | 4124.6 | 9073.5 | 26204.1 |
| car | pm_school_term_weekday | with | 30 | sparse | 2,295 | 9735.6 | 23105.1 | 60237.1 |
| car | pm_school_term_weekday | with | 30 | intermediate | 2,294 | 13432.9 | 32332.6 | 70062.0 |
| car | pm_school_term_weekday | with | 30 | dense | 2,294 | 16303.4 | 48082.5 | 212622.4 |
| car | pm_school_term_weekday | with | 45 | sparse | 2,295 | 23992.2 | 67053.0 | 251414.6 |
| car | pm_school_term_weekday | with | 45 | intermediate | 2,294 | 27675.9 | 83836.9 | 286355.8 |
| car | pm_school_term_weekday | with | 45 | dense | 2,294 | 35648.2 | 155071.2 | 540211.0 |
| car | pm_school_term_weekday | without | 15 | sparse | 2,295 | 1630.9 | 5799.8 | 14847.2 |
| car | pm_school_term_weekday | without | 15 | intermediate | 2,294 | 3050.8 | 8360.5 | 20395.3 |
| car | pm_school_term_weekday | without | 15 | dense | 2,294 | 5105.8 | 12368.8 | 66047.3 |
| car | pm_school_term_weekday | without | 30 | sparse | 2,295 | 12548.0 | 27273.3 | 99123.4 |
| car | pm_school_term_weekday | without | 30 | intermediate | 2,294 | 15242.1 | 38354.9 | 118132.1 |
| car | pm_school_term_weekday | without | 30 | dense | 2,294 | 17706.2 | 62431.5 | 351939.7 |
| car | pm_school_term_weekday | without | 45 | sparse | 2,295 | 25517.7 | 87100.2 | 376848.4 |
| car | pm_school_term_weekday | without | 45 | intermediate | 2,294 | 30808.2 | 109401.2 | 419552.6 |
| car | pm_school_term_weekday | without | 45 | dense | 2,294 | 43740.2 | 234453.0 | 570271.4 |
| bike | free_flow | with | 15 | sparse | 2,295 | 5.9 | 62.8 | 496.6 |
| bike | free_flow | with | 15 | intermediate | 2,294 | 31.5 | 181.9 | 839.7 |
| bike | free_flow | with | 15 | dense | 2,294 | 136.7 | 664.0 | 6513.0 |
| bike | free_flow | with | 30 | sparse | 2,295 | 88.2 | 582.3 | 2671.6 |
| bike | free_flow | with | 30 | intermediate | 2,294 | 290.6 | 1242.6 | 4028.9 |
| bike | free_flow | with | 30 | dense | 2,294 | 647.7 | 2748.2 | 28308.2 |
| bike | free_flow | with | 45 | sparse | 2,295 | 375.5 | 1661.1 | 6688.6 |
| bike | free_flow | with | 45 | intermediate | 2,294 | 848.4 | 3379.6 | 10456.7 |
| bike | free_flow | with | 45 | dense | 2,294 | 1835.1 | 6184.3 | 78506.2 |
| bike | free_flow | without | 15 | sparse | 2,295 | 7.7 | 93.8 | 653.4 |
| bike | free_flow | without | 15 | intermediate | 2,294 | 49.0 | 255.8 | 1133.3 |
| bike | free_flow | without | 15 | dense | 2,294 | 194.1 | 831.9 | 8612.1 |
| bike | free_flow | without | 30 | sparse | 2,295 | 100.6 | 653.3 | 3161.9 |
| bike | free_flow | without | 30 | intermediate | 2,294 | 346.5 | 1465.1 | 4557.5 |
| bike | free_flow | without | 30 | dense | 2,294 | 710.9 | 3116.6 | 32177.6 |
| bike | free_flow | without | 45 | sparse | 2,295 | 434.8 | 1860.1 | 7607.7 |
| bike | free_flow | without | 45 | intermediate | 2,294 | 902.1 | 3744.2 | 11217.0 |
| bike | free_flow | without | 45 | dense | 2,294 | 2053.4 | 6746.0 | 87633.9 |

## Median time to nearest service or nature class (with legs)

| Mode | Period | Type | Reachable origins | Median minutes |
|---|---|---|---:|---:|
| car | free_flow | Primary school | 6,883 | 4.17 |
| car | free_flow | Lower secondary | 6,883 | 9.33 |
| car | free_flow | Upper secondary | 6,883 | 13.67 |
| car | free_flow | University | 6,883 | 35.83 |
| car | free_flow | Childcare | 6,883 | 8.00 |
| car | free_flow | Large food stores | 6,883 | 8.00 |
| car | free_flow | Convenience stores | 6,883 | 11.33 |
| car | free_flow | Employment and public-service desks | 6,883 | 12.17 |
| car | free_flow | Town hall | 6,883 | 4.00 |
| car | free_flow | Bank | 6,883 | 8.67 |
| car | free_flow | Post office | 6,883 | 5.33 |
| car | free_flow | Hospital | 6,883 | 17.33 |
| car | free_flow | General practitioner | 6,883 | 5.67 |
| car | free_flow | Ophthalmologist | 6,883 | 13.67 |
| car | free_flow | Dentist | 6,883 | 7.00 |
| car | free_flow | Sports | 6,883 | 5.00 |
| car | free_flow | Restaurants | 6,883 | 4.17 |
| car | free_flow | forest | 6,883 | 2.33 |
| car | free_flow | park | 6,883 | 8.83 |
| car | free_flow | sea_beach | 6,883 | 55.67 |
| car | free_flow | river | 6,883 | 10.00 |
| car | am_school_term_weekday | Primary school | 6,883 | 4.17 |
| car | am_school_term_weekday | Lower secondary | 6,883 | 9.33 |
| car | am_school_term_weekday | Upper secondary | 6,883 | 13.67 |
| car | am_school_term_weekday | University | 6,883 | 38.83 |
| car | am_school_term_weekday | Childcare | 6,883 | 8.00 |
| car | am_school_term_weekday | Large food stores | 6,883 | 8.00 |
| car | am_school_term_weekday | Convenience stores | 6,883 | 11.33 |
| car | am_school_term_weekday | Employment and public-service desks | 6,883 | 12.17 |
| car | am_school_term_weekday | Town hall | 6,883 | 4.00 |
| car | am_school_term_weekday | Bank | 6,883 | 8.83 |
| car | am_school_term_weekday | Post office | 6,883 | 5.33 |
| car | am_school_term_weekday | Hospital | 6,883 | 17.67 |
| car | am_school_term_weekday | General practitioner | 6,883 | 5.67 |
| car | am_school_term_weekday | Ophthalmologist | 6,883 | 13.83 |
| car | am_school_term_weekday | Dentist | 6,883 | 7.00 |
| car | am_school_term_weekday | Sports | 6,883 | 5.00 |
| car | am_school_term_weekday | Restaurants | 6,883 | 4.17 |
| car | am_school_term_weekday | forest | 6,883 | 2.33 |
| car | am_school_term_weekday | park | 6,883 | 8.83 |
| car | am_school_term_weekday | sea_beach | 6,793 | 64.00 |
| car | am_school_term_weekday | river | 6,883 | 10.00 |
| car | interpeak_school_term_weekday | Primary school | 6,883 | 4.17 |
| car | interpeak_school_term_weekday | Lower secondary | 6,883 | 9.33 |
| car | interpeak_school_term_weekday | Upper secondary | 6,883 | 13.67 |
| car | interpeak_school_term_weekday | University | 6,883 | 36.50 |
| car | interpeak_school_term_weekday | Childcare | 6,883 | 8.00 |
| car | interpeak_school_term_weekday | Large food stores | 6,883 | 8.00 |
| car | interpeak_school_term_weekday | Convenience stores | 6,883 | 11.33 |
| car | interpeak_school_term_weekday | Employment and public-service desks | 6,883 | 12.17 |
| car | interpeak_school_term_weekday | Town hall | 6,883 | 4.00 |
| car | interpeak_school_term_weekday | Bank | 6,883 | 8.83 |
| car | interpeak_school_term_weekday | Post office | 6,883 | 5.33 |
| car | interpeak_school_term_weekday | Hospital | 6,883 | 17.33 |
| car | interpeak_school_term_weekday | General practitioner | 6,883 | 5.67 |
| car | interpeak_school_term_weekday | Ophthalmologist | 6,883 | 13.83 |
| car | interpeak_school_term_weekday | Dentist | 6,883 | 7.00 |
| car | interpeak_school_term_weekday | Sports | 6,883 | 5.00 |
| car | interpeak_school_term_weekday | Restaurants | 6,883 | 4.17 |
| car | interpeak_school_term_weekday | forest | 6,883 | 2.33 |
| car | interpeak_school_term_weekday | park | 6,883 | 8.83 |
| car | interpeak_school_term_weekday | sea_beach | 6,883 | 58.17 |
| car | interpeak_school_term_weekday | river | 6,883 | 10.00 |
| car | pm_school_term_weekday | Primary school | 6,883 | 4.17 |
| car | pm_school_term_weekday | Lower secondary | 6,883 | 9.33 |
| car | pm_school_term_weekday | Upper secondary | 6,883 | 13.67 |
| car | pm_school_term_weekday | University | 6,883 | 38.50 |
| car | pm_school_term_weekday | Childcare | 6,883 | 8.00 |
| car | pm_school_term_weekday | Large food stores | 6,883 | 8.00 |
| car | pm_school_term_weekday | Convenience stores | 6,883 | 11.33 |
| car | pm_school_term_weekday | Employment and public-service desks | 6,883 | 12.17 |
| car | pm_school_term_weekday | Town hall | 6,883 | 4.00 |
| car | pm_school_term_weekday | Bank | 6,883 | 8.83 |
| car | pm_school_term_weekday | Post office | 6,883 | 5.33 |
| car | pm_school_term_weekday | Hospital | 6,883 | 17.67 |
| car | pm_school_term_weekday | General practitioner | 6,883 | 5.67 |
| car | pm_school_term_weekday | Ophthalmologist | 6,883 | 13.83 |
| car | pm_school_term_weekday | Dentist | 6,883 | 7.00 |
| car | pm_school_term_weekday | Sports | 6,883 | 5.00 |
| car | pm_school_term_weekday | Restaurants | 6,883 | 4.17 |
| car | pm_school_term_weekday | forest | 6,883 | 2.33 |
| car | pm_school_term_weekday | park | 6,883 | 8.83 |
| car | pm_school_term_weekday | sea_beach | 6,783 | 65.17 |
| car | pm_school_term_weekday | river | 6,883 | 10.17 |
| bike | free_flow | Primary school | 6,876 | 11.67 |
| bike | free_flow | Lower secondary | 6,079 | 29.33 |
| bike | free_flow | Upper secondary | 4,181 | 34.17 |
| bike | free_flow | University | 835 | 38.00 |
| bike | free_flow | Childcare | 6,276 | 25.17 |
| bike | free_flow | Large food stores | 6,411 | 24.83 |
| bike | free_flow | Convenience stores | 5,135 | 34.00 |
| bike | free_flow | Employment and public-service desks | 5,242 | 36.33 |
| bike | free_flow | Town hall | 6,848 | 11.67 |
| bike | free_flow | Bank | 6,017 | 26.67 |
| bike | free_flow | Post office | 6,879 | 16.00 |
| bike | free_flow | Hospital | 3,061 | 38.00 |
| bike | free_flow | General practitioner | 6,847 | 18.00 |
| bike | free_flow | Ophthalmologist | 4,197 | 35.00 |
| bike | free_flow | Dentist | 6,644 | 21.83 |
| bike | free_flow | Sports | 6,874 | 14.83 |
| bike | free_flow | Restaurants | 6,879 | 11.17 |
| bike | free_flow | forest | 6,883 | 5.33 |
| bike | free_flow | park | 5,903 | 27.00 |
| bike | free_flow | sea_beach | 621 | 29.17 |
| bike | free_flow | river | 5,079 | 24.83 |

## Car energy per network kilometre by period

Median stored total trip energy divided by network distance; terminal walking and parking energy are included.

| Period | Median kJ/km | O-D rows |
|---|---:|---:|
| free_flow | 4.96 | 41,206,146 |
| am_school_term_weekday | 5.75 | 39,736,859 |
| interpeak_school_term_weekday | 5.22 | 40,876,540 |
| pm_school_term_weekday | 5.86 | 39,448,311 |

## Intra-cell trips

Median door-to-door self-trip time and distance from stored self rows.

| Mode | Period | Local class | Origins | Median minutes | Median distance (km) |
|---|---|---|---:|---:|---:|
| car | free_flow | dense | 192 | 8.50 | 0.82 |
| car | free_flow | intermediate | 609 | 4.33 | 0.80 |
| car | free_flow | sparse | 4,040 | 2.50 | 0.74 |
| car | free_flow | very_sparse | 2,042 | 1.83 | 0.70 |
| car | am_school_term_weekday | dense | 192 | 8.50 | 0.82 |
| car | am_school_term_weekday | intermediate | 609 | 4.33 | 0.80 |
| car | am_school_term_weekday | sparse | 4,040 | 2.50 | 0.74 |
| car | am_school_term_weekday | very_sparse | 2,042 | 1.83 | 0.70 |
| car | interpeak_school_term_weekday | dense | 192 | 8.50 | 0.82 |
| car | interpeak_school_term_weekday | intermediate | 609 | 4.33 | 0.80 |
| car | interpeak_school_term_weekday | sparse | 4,040 | 2.50 | 0.74 |
| car | interpeak_school_term_weekday | very_sparse | 2,042 | 1.83 | 0.70 |
| car | pm_school_term_weekday | dense | 192 | 8.50 | 0.82 |
| car | pm_school_term_weekday | intermediate | 609 | 4.33 | 0.80 |
| car | pm_school_term_weekday | sparse | 4,040 | 2.50 | 0.74 |
| car | pm_school_term_weekday | very_sparse | 2,042 | 1.83 | 0.70 |
| bike | free_flow | dense | 192 | 5.75 | 0.74 |
| bike | free_flow | intermediate | 609 | 5.67 | 0.74 |
| bike | free_flow | sparse | 4,040 | 5.50 | 0.70 |
| bike | free_flow | very_sparse | 2,042 | 5.33 | 0.68 |

## Product validation

- Fixed seed: 2021; origins per mode/period: 50.

| Mode | Period | Origins | O-D rows | Curve rows | Nearest rows | Status |
|---|---|---:|---:|---:|---:|---|
| car | free_flow | 50 | 295552 | 473568 | 2511 | passed |
| car | am_school_term_weekday | 50 | 283100 | 452230 | 2512 | passed |
| car | interpeak_school_term_weekday | 50 | 292651 | 470970 | 2511 | passed |
| car | pm_school_term_weekday | 50 | 280136 | 450290 | 2513 | passed |
| bike | free_flow | 50 | 8759 | 94786 | 1798 | passed |
