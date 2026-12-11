# Car grid pilot report

- State / area: 2021 / pilot
- Generated: 2026-12-11
- Gironde and halo pairs require both endpoint centres in their respective scope; cross-boundary pairs are excluded.
- Reach shares use 8 possible neighbours per origin cell per ring (24 across all rings); missing target cells count as not reached.
- Capacity scale factors are placeholders and are not applied.

## Edges and reach

| Scope | Ring | Origin cells | Possible pairs | Directed edges | Shared-node edges | Unreached pairs | Ring reach share | Share of 24 possible |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| Gironde | adjacent | 8,430 | 67,440 | 59,106 | 810 | 1,016 | 87.6% | 29.2% |
| Gironde | knight | 8,430 | 67,440 | 55,582 | 64 | 1,946 | 82.4% | 27.5% |
| Gironde | outer | 8,430 | 67,440 | 55,139 | 58 | 2,203 | 81.8% | 27.3% |
| Halo | adjacent | 16,759 | 134,072 | 112,439 | 44 | 425 | 83.9% | 28.0% |
| Halo | knight | 16,759 | 134,072 | 107,003 | 0 | 719 | 79.8% | 26.6% |
| Halo | outer | 16,759 | 134,072 | 106,531 | 4 | 791 | 79.5% | 26.5% |

### Unreached pairs by reason

| Scope | Ring | Reason | Pairs |
|---|---|---|---:|
| Gironde | adjacent | unreached | 1,016 |
| Gironde | knight | unreached | 1,946 |
| Gironde | outer | unreached | 2,203 |
| Halo | adjacent | unreached | 425 |
| Halo | knight | unreached | 719 |
| Halo | outer | unreached | 791 |

## Detour and speed

| Scope | Ring | Detour P10 | Median | P90 | Speed P10 (m/s) | Median | P90 |
|---|---|---:|---:|---:|---:|---:|---:|
| Gironde | adjacent | 1.02 | 1.39 | 2.45 | 10.89 | 17.39 | 20.96 |
| Gironde | knight | 1.10 | 1.41 | 2.13 | 11.95 | 17.41 | 20.67 |
| Gironde | outer | 1.11 | 1.41 | 2.11 | 12.07 | 17.41 | 20.64 |
| Halo | adjacent | 1.05 | 1.50 | 2.91 | 14.52 | 19.48 | 22.04 |
| Halo | knight | 1.14 | 1.50 | 2.37 | 15.60 | 19.41 | 21.60 |
| Halo | outer | 1.14 | 1.49 | 2.31 | 15.66 | 19.41 | 21.57 |

## Stray check

| Scope | Ring | Median | P90 | P99 | Share >0.5 | Share >0.7 | Share >0.9 |
|---|---|---:|---:|---:|---:|---:|---:|
| Gironde | adjacent | 0.00 | 0.66 | 0.92 | 16.9% | 8.5% | 1.3% |
| Gironde | knight | 0.18 | 0.68 | 0.91 | 19.8% | 9.0% | 1.3% |
| Gironde | outer | 0.21 | 0.74 | 0.93 | 26.0% | 12.7% | 1.9% |
| Halo | adjacent | 0.03 | 0.69 | 0.91 | 20.8% | 9.6% | 1.2% |
| Halo | knight | 0.24 | 0.69 | 0.90 | 23.3% | 9.4% | 1.0% |
| Halo | outer | 0.28 | 0.76 | 0.92 | 30.3% | 14.2% | 1.7% |

### Flagged share by detour class

| Scope | Ring | Detour class | Edges | Flagged | Share flagged |
|---|---|---|---:|---:|---:|
| Gironde | adjacent | 1.5-2 | 13,380 | 2,464 | 18.4% |
| Gironde | adjacent | <1.5 | 34,344 | 1,025 | 3.0% |
| Gironde | adjacent | >2 | 11,382 | 6,489 | 57.0% |
| Gironde | knight | 1.5-2 | 15,047 | 4,149 | 27.6% |
| Gironde | knight | <1.5 | 33,372 | 1,255 | 3.8% |
| Gironde | knight | >2 | 7,163 | 5,625 | 78.5% |
| Gironde | outer | 1.5-2 | 14,757 | 5,974 | 40.5% |
| Gironde | outer | <1.5 | 33,676 | 2,755 | 8.2% |
| Gironde | outer | >2 | 6,706 | 5,631 | 84.0% |
| Halo | adjacent | 1.5-2 | 26,436 | 4,619 | 17.5% |
| Halo | adjacent | <1.5 | 56,464 | 1,348 | 2.4% |
| Halo | adjacent | >2 | 29,539 | 17,401 | 58.9% |
| Halo | knight | 1.5-2 | 33,254 | 8,569 | 25.8% |
| Halo | knight | <1.5 | 53,355 | 1,702 | 3.2% |
| Halo | knight | >2 | 20,394 | 14,609 | 71.6% |
| Halo | outer | 1.5-2 | 33,370 | 12,784 | 38.3% |
| Halo | outer | <1.5 | 54,230 | 4,578 | 8.4% |
| Halo | outer | >2 | 18,931 | 14,934 | 78.9% |

## Peak periods

| Scope | Ring | Period | Edges | Share >1.01 | Mean ratio when >1.01 |
|---|---|---|---:|---:|---:|
| Gironde | adjacent | am_school_holiday_weekday | 58,296 | 0.1% | 1.068 |
| Gironde | adjacent | am_school_term_weekday | 58,296 | 0.1% | 1.196 |
| Gironde | adjacent | interpeak_school_holiday_weekday | 58,296 | 0.1% | 1.186 |
| Gironde | adjacent | interpeak_school_term_weekday | 58,296 | 0.1% | 1.145 |
| Gironde | adjacent | pm_school_holiday_weekday | 58,296 | 0.1% | 1.489 |
| Gironde | adjacent | pm_school_term_weekday | 58,296 | 0.1% | 1.271 |
| Gironde | knight | am_school_holiday_weekday | 55,518 | 0.1% | 1.060 |
| Gironde | knight | am_school_term_weekday | 55,518 | 0.1% | 1.145 |
| Gironde | knight | interpeak_school_holiday_weekday | 55,518 | 0.1% | 1.141 |
| Gironde | knight | interpeak_school_term_weekday | 55,518 | 0.1% | 1.109 |
| Gironde | knight | pm_school_holiday_weekday | 55,518 | 0.1% | 1.381 |
| Gironde | knight | pm_school_term_weekday | 55,518 | 0.1% | 1.214 |
| Gironde | outer | am_school_holiday_weekday | 55,081 | 0.1% | 1.060 |
| Gironde | outer | am_school_term_weekday | 55,081 | 0.1% | 1.133 |
| Gironde | outer | interpeak_school_holiday_weekday | 55,081 | 0.1% | 1.131 |
| Gironde | outer | interpeak_school_term_weekday | 55,081 | 0.1% | 1.101 |
| Gironde | outer | pm_school_holiday_weekday | 55,081 | 0.2% | 1.351 |
| Gironde | outer | pm_school_term_weekday | 55,081 | 0.2% | 1.193 |
| Halo | adjacent | am_school_holiday_weekday | 112,395 | 0.0% | n/a |
| Halo | adjacent | am_school_term_weekday | 112,395 | 0.0% | n/a |
| Halo | adjacent | interpeak_school_holiday_weekday | 112,395 | 0.0% | n/a |
| Halo | adjacent | interpeak_school_term_weekday | 112,395 | 0.0% | n/a |
| Halo | adjacent | pm_school_holiday_weekday | 112,395 | 0.0% | n/a |
| Halo | adjacent | pm_school_term_weekday | 112,395 | 0.0% | n/a |
| Halo | knight | am_school_holiday_weekday | 107,003 | 0.0% | 1.056 |
| Halo | knight | am_school_term_weekday | 107,003 | 0.0% | 1.072 |
| Halo | knight | interpeak_school_holiday_weekday | 107,003 | 0.0% | 1.083 |
| Halo | knight | interpeak_school_term_weekday | 107,003 | 0.0% | 1.064 |
| Halo | knight | pm_school_holiday_weekday | 107,003 | 0.0% | 1.236 |
| Halo | knight | pm_school_term_weekday | 107,003 | 0.0% | 1.136 |
| Halo | outer | am_school_holiday_weekday | 106,527 | 0.0% | 1.072 |
| Halo | outer | am_school_term_weekday | 106,527 | 0.0% | 1.168 |
| Halo | outer | interpeak_school_holiday_weekday | 106,527 | 0.0% | 1.109 |
| Halo | outer | interpeak_school_term_weekday | 106,527 | 0.0% | 1.083 |
| Halo | outer | pm_school_holiday_weekday | 106,527 | 0.0% | 1.306 |
| Halo | outer | pm_school_term_weekday | 106,527 | 0.0% | 1.176 |

## Time shares by road class and urban context

| Scope | Ring | Split | Class / context | Time (s) | Share |
|---|---|---|---|---:|---:|
| Gironde | adjacent | road_class | bridleway | 0.00 | 0.0% |
| Gironde | adjacent | road_class | footway | 190.51 | 0.0% |
| Gironde | adjacent | road_class | living_street | 18,414.09 | 0.2% |
| Gironde | adjacent | road_class | pedestrian | 1,086.33 | 0.0% |
| Gironde | adjacent | road_class | primary | 459,375.17 | 6.0% |
| Gironde | adjacent | road_class | primary_link | 2,917.89 | 0.0% |
| Gironde | adjacent | road_class | residential | 1,209,670.62 | 15.8% |
| Gironde | adjacent | road_class | road | 10.89 | 0.0% |
| Gironde | adjacent | road_class | secondary | 1,202,916.15 | 15.7% |
| Gironde | adjacent | road_class | secondary_link | 1,148.13 | 0.0% |
| Gironde | adjacent | road_class | service | 32,836.58 | 0.4% |
| Gironde | adjacent | road_class | tertiary | 2,022,533.03 | 26.4% |
| Gironde | adjacent | road_class | tertiary_link | 3,473.65 | 0.0% |
| Gironde | adjacent | road_class | track | 3,108.58 | 0.0% |
| Gironde | adjacent | road_class | trunk | 15,350.76 | 0.2% |
| Gironde | adjacent | road_class | unclassified | 2,698,129.43 | 35.2% |
| Gironde | adjacent | urban_rural | rural | 6,161,922.01 | 80.3% |
| Gironde | adjacent | urban_rural | urban | 1,509,239.78 | 19.7% |
| Gironde | knight | road_class | bridleway | 0.00 | 0.0% |
| Gironde | knight | road_class | footway | 214.64 | 0.0% |
| Gironde | knight | road_class | living_street | 16,952.41 | 0.1% |
| Gironde | knight | road_class | pedestrian | 579.77 | 0.0% |
| Gironde | knight | road_class | primary | 801,542.55 | 6.6% |
| Gironde | knight | road_class | primary_link | 4,392.75 | 0.0% |
| Gironde | knight | road_class | residential | 1,546,555.33 | 12.8% |
| Gironde | knight | road_class | secondary | 2,080,454.70 | 17.2% |
| Gironde | knight | road_class | secondary_link | 1,662.90 | 0.0% |
| Gironde | knight | road_class | service | 39,823.75 | 0.3% |
| Gironde | knight | road_class | tertiary | 3,404,630.36 | 28.2% |
| Gironde | knight | road_class | tertiary_link | 5,043.67 | 0.0% |
| Gironde | knight | road_class | track | 4,170.97 | 0.0% |
| Gironde | knight | road_class | trunk | 13,986.71 | 0.1% |
| Gironde | knight | road_class | unclassified | 4,154,340.93 | 34.4% |
| Gironde | knight | urban_rural | rural | 9,863,718.24 | 81.7% |
| Gironde | knight | urban_rural | urban | 2,210,633.21 | 18.3% |
| Gironde | outer | road_class | bridleway | 0.00 | 0.0% |
| Gironde | outer | road_class | footway | 180.65 | 0.0% |
| Gironde | outer | road_class | living_street | 15,995.53 | 0.1% |
| Gironde | outer | road_class | pedestrian | 478.04 | 0.0% |
| Gironde | outer | road_class | primary | 857,832.28 | 6.8% |
| Gironde | outer | road_class | primary_link | 4,246.11 | 0.0% |
| Gironde | outer | road_class | residential | 1,552,397.59 | 12.3% |
| Gironde | outer | road_class | secondary | 2,225,370.72 | 17.6% |
| Gironde | outer | road_class | secondary_link | 1,677.57 | 0.0% |
| Gironde | outer | road_class | service | 37,872.09 | 0.3% |
| Gironde | outer | road_class | tertiary | 3,613,242.81 | 28.5% |
| Gironde | outer | road_class | tertiary_link | 4,776.73 | 0.0% |
| Gironde | outer | road_class | track | 4,614.22 | 0.0% |
| Gironde | outer | road_class | trunk | 15,430.44 | 0.1% |
| Gironde | outer | road_class | unclassified | 4,337,190.67 | 34.2% |
| Gironde | outer | urban_rural | rural | 10,424,675.02 | 82.3% |
| Gironde | outer | urban_rural | urban | 2,246,630.43 | 17.7% |
| Halo | adjacent | road_class | bridleway | 453.89 | 0.0% |
| Halo | adjacent | road_class | living_street | 11,141.65 | 0.1% |
| Halo | adjacent | road_class | pedestrian | 157.05 | 0.0% |
| Halo | adjacent | road_class | primary | 781,657.46 | 5.7% |
| Halo | adjacent | road_class | primary_link | 7,408.28 | 0.1% |
| Halo | adjacent | road_class | residential | 987,547.33 | 7.2% |
| Halo | adjacent | road_class | road | 964.59 | 0.0% |
| Halo | adjacent | road_class | secondary | 1,841,553.52 | 13.4% |
| Halo | adjacent | road_class | secondary_link | 3,535.10 | 0.0% |
| Halo | adjacent | road_class | service | 38,662.67 | 0.3% |
| Halo | adjacent | road_class | tertiary | 3,428,319.55 | 25.0% |
| Halo | adjacent | road_class | tertiary_link | 1,777.54 | 0.0% |
| Halo | adjacent | road_class | track | 698.21 | 0.0% |
| Halo | adjacent | road_class | trunk | 3,246.78 | 0.0% |
| Halo | adjacent | road_class | unclassified | 6,617,386.35 | 48.2% |
| Halo | adjacent | urban_rural | rural | 12,105,410.23 | 88.2% |
| Halo | adjacent | urban_rural | urban | 1,619,099.75 | 11.8% |
| Halo | knight | road_class | living_street | 10,650.52 | 0.0% |
| Halo | knight | road_class | pedestrian | 73.72 | 0.0% |
| Halo | knight | road_class | primary | 1,357,400.77 | 6.3% |
| Halo | knight | road_class | primary_link | 12,465.06 | 0.1% |
| Halo | knight | road_class | residential | 1,162,144.25 | 5.4% |
| Halo | knight | road_class | road | 931.52 | 0.0% |
| Halo | knight | road_class | secondary | 3,171,272.46 | 14.8% |
| Halo | knight | road_class | secondary_link | 5,823.34 | 0.0% |
| Halo | knight | road_class | service | 40,437.64 | 0.2% |
| Halo | knight | road_class | tertiary | 5,811,135.85 | 27.1% |
| Halo | knight | road_class | tertiary_link | 3,119.57 | 0.0% |
| Halo | knight | road_class | track | 349.10 | 0.0% |
| Halo | knight | road_class | trunk | 6,354.57 | 0.0% |
| Halo | knight | road_class | unclassified | 9,827,679.51 | 45.9% |
| Halo | knight | urban_rural | rural | 18,975,721.35 | 88.6% |
| Halo | knight | urban_rural | urban | 2,434,116.53 | 11.4% |
| Halo | outer | road_class | bridleway | 0.00 | 0.0% |
| Halo | outer | road_class | living_street | 11,280.48 | 0.1% |
| Halo | outer | road_class | pedestrian | 20.26 | 0.0% |
| Halo | outer | road_class | primary | 1,465,140.12 | 6.5% |
| Halo | outer | road_class | primary_link | 12,447.80 | 0.1% |
| Halo | outer | road_class | residential | 1,169,630.10 | 5.2% |
| Halo | outer | road_class | road | 1,066.52 | 0.0% |
| Halo | outer | road_class | secondary | 3,402,376.08 | 15.1% |
| Halo | outer | road_class | secondary_link | 6,236.81 | 0.0% |
| Halo | outer | road_class | service | 43,091.07 | 0.2% |
| Halo | outer | road_class | tertiary | 6,179,118.06 | 27.4% |
| Halo | outer | road_class | tertiary_link | 3,213.37 | 0.0% |
| Halo | outer | road_class | trunk | 7,580.00 | 0.0% |
| Halo | outer | road_class | unclassified | 10,258,295.24 | 45.5% |
| Halo | outer | urban_rural | rural | 20,008,347.77 | 88.7% |
| Halo | outer | urban_rural | urban | 2,551,148.14 | 11.3% |

## Capacities

| Scope | Ring | Capacity group | Edges with (a) | P10 (veh/h) | Median (veh/h) | P90 (veh/h) |
|---|---|---|---:|---:|---:|---:|
| Gironde | adjacent | bridleway_rural | 0 | n/a | n/a | n/a |
| Gironde | adjacent | living_street_rural | 24 | 300.00 | 300.00 | 300.00 |
| Gironde | adjacent | living_street_urban | 39 | 300.00 | 300.00 | 300.00 |
| Gironde | adjacent | pedestrian_urban | 0 | n/a | n/a | n/a |
| Gironde | adjacent | primary_link_rural | 1 | 700.00 | 700.00 | 700.00 |
| Gironde | adjacent | primary_link_urban | 4 | 460.00 | 600.00 | 670.00 |
| Gironde | adjacent | primary_rural | 2,270 | 400.00 | 900.00 | 1,600.00 |
| Gironde | adjacent | primary_urban | 572 | 400.00 | 400.00 | 700.00 |
| Gironde | adjacent | residential_rural | 3,905 | 400.00 | 600.00 | 600.00 |
| Gironde | adjacent | residential_urban | 3,027 | 400.00 | 400.00 | 400.00 |
| Gironde | adjacent | secondary_rural | 7,388 | 600.00 | 900.00 | 1,400.00 |
| Gironde | adjacent | secondary_urban | 1,274 | 400.00 | 400.00 | 700.00 |
| Gironde | adjacent | service_rural | 88 | 300.00 | 300.00 | 300.00 |
| Gironde | adjacent | service_urban | 15 | 300.00 | 300.00 | 300.00 |
| Gironde | adjacent | tertiary_rural | 14,055 | 600.00 | 900.00 | 1,200.00 |
| Gironde | adjacent | tertiary_urban | 1,654 | 400.00 | 400.00 | 700.00 |
| Gironde | adjacent | track_rural | 12 | 300.00 | 300.00 | 300.00 |
| Gironde | adjacent | trunk_rural | 72 | 400.00 | 1,400.00 | 3,600.00 |
| Gironde | adjacent | trunk_urban | 1 | 300.00 | 300.00 | 300.00 |
| Gironde | adjacent | unclassified_rural | 23,321 | 600.00 | 900.00 | 900.00 |
| Gironde | adjacent | unclassified_urban | 557 | 400.00 | 400.00 | 600.00 |
| Gironde | knight | bridleway_rural | 0 | n/a | n/a | n/a |
| Gironde | knight | living_street_rural | 21 | 300.00 | 300.00 | 300.00 |
| Gironde | knight | living_street_urban | 13 | 300.00 | 300.00 | 300.00 |
| Gironde | knight | pedestrian_urban | 0 | n/a | n/a | n/a |
| Gironde | knight | primary_rural | 2,576 | 400.00 | 700.00 | 1,200.00 |
| Gironde | knight | primary_urban | 634 | 400.00 | 400.00 | 700.00 |
| Gironde | knight | residential_rural | 2,573 | 400.00 | 600.00 | 600.00 |
| Gironde | knight | residential_urban | 1,969 | 400.00 | 400.00 | 400.00 |
| Gironde | knight | secondary_rural | 8,023 | 400.00 | 900.00 | 1,400.00 |
| Gironde | knight | secondary_urban | 1,345 | 400.00 | 400.00 | 600.00 |
| Gironde | knight | service_rural | 75 | 300.00 | 300.00 | 300.00 |
| Gironde | knight | service_urban | 7 | 300.00 | 300.00 | 300.00 |
| Gironde | knight | tertiary_rural | 14,629 | 600.00 | 900.00 | 1,200.00 |
| Gironde | knight | tertiary_urban | 1,511 | 400.00 | 400.00 | 600.00 |
| Gironde | knight | track_rural | 12 | 300.00 | 300.00 | 300.00 |
| Gironde | knight | trunk_rural | 60 | 400.00 | 1,400.00 | 3,600.00 |
| Gironde | knight | trunk_urban | 1 | 400.00 | 400.00 | 400.00 |
| Gironde | knight | unclassified_rural | 21,702 | 600.00 | 900.00 | 900.00 |
| Gironde | knight | unclassified_urban | 351 | 400.00 | 400.00 | 600.00 |
| Gironde | outer | bridleway_rural | 0 | n/a | n/a | n/a |
| Gironde | outer | living_street_rural | 24 | 300.00 | 300.00 | 300.00 |
| Gironde | outer | living_street_urban | 12 | 300.00 | 300.00 | 300.00 |
| Gironde | outer | primary_rural | 2,571 | 400.00 | 700.00 | 1,200.00 |
| Gironde | outer | primary_urban | 653 | 400.00 | 400.00 | 600.00 |
| Gironde | outer | residential_rural | 2,476 | 400.00 | 600.00 | 600.00 |
| Gironde | outer | residential_urban | 1,858 | 400.00 | 400.00 | 400.00 |
| Gironde | outer | secondary_rural | 8,143 | 400.00 | 900.00 | 1,400.00 |
| Gironde | outer | secondary_urban | 1,294 | 400.00 | 400.00 | 600.00 |
| Gironde | outer | service_rural | 75 | 300.00 | 300.00 | 300.00 |
| Gironde | outer | service_urban | 9 | 300.00 | 300.00 | 300.00 |
| Gironde | outer | tertiary_rural | 14,881 | 400.00 | 900.00 | 1,200.00 |
| Gironde | outer | tertiary_urban | 1,434 | 400.00 | 400.00 | 600.00 |
| Gironde | outer | track_rural | 11 | 300.00 | 300.00 | 300.00 |
| Gironde | outer | trunk_rural | 56 | 400.00 | 1,400.00 | 3,600.00 |
| Gironde | outer | unclassified_rural | 21,239 | 600.00 | 900.00 | 900.00 |
| Gironde | outer | unclassified_urban | 332 | 400.00 | 400.00 | 600.00 |
| Halo | adjacent | bridleway_rural | 0 | n/a | n/a | n/a |
| Halo | adjacent | living_street_rural | 15 | 300.00 | 300.00 | 300.00 |
| Halo | adjacent | living_street_urban | 20 | 300.00 | 300.00 | 300.00 |
| Halo | adjacent | pedestrian_urban | 0 | n/a | n/a | n/a |
| Halo | adjacent | primary_link_rural | 3 | 660.00 | 900.00 | 1,140.00 |
| Halo | adjacent | primary_rural | 4,305 | 600.00 | 900.00 | 1,600.00 |
| Halo | adjacent | primary_urban | 1,053 | 400.00 | 400.00 | 900.00 |
| Halo | adjacent | residential_rural | 3,214 | 400.00 | 600.00 | 600.00 |
| Halo | adjacent | residential_urban | 2,204 | 400.00 | 400.00 | 400.00 |
| Halo | adjacent | secondary_link_urban | 6 | 400.00 | 400.00 | 400.00 |
| Halo | adjacent | secondary_rural | 11,748 | 600.00 | 900.00 | 1,400.00 |
| Halo | adjacent | secondary_urban | 2,043 | 400.00 | 400.00 | 800.00 |
| Halo | adjacent | service_rural | 159 | 300.00 | 300.00 | 300.00 |
| Halo | adjacent | service_urban | 9 | 300.00 | 300.00 | 300.00 |
| Halo | adjacent | tertiary_rural | 25,981 | 600.00 | 900.00 | 1,200.00 |
| Halo | adjacent | tertiary_urban | 1,879 | 400.00 | 400.00 | 700.00 |
| Halo | adjacent | track_rural | 4 | 300.00 | 300.00 | 300.00 |
| Halo | adjacent | trunk_rural | 11 | 300.00 | 600.00 | 600.00 |
| Halo | adjacent | trunk_urban | 2 | 300.00 | 300.00 | 300.00 |
| Halo | adjacent | unclassified_rural | 58,153 | 600.00 | 900.00 | 900.00 |
| Halo | adjacent | unclassified_urban | 1,581 | 400.00 | 400.00 | 600.00 |
| Halo | knight | living_street_urban | 3 | 300.00 | 300.00 | 300.00 |
| Halo | knight | primary_rural | 4,860 | 400.00 | 900.00 | 1,200.00 |
| Halo | knight | primary_urban | 1,044 | 400.00 | 400.00 | 800.00 |
| Halo | knight | residential_rural | 1,706 | 400.00 | 600.00 | 600.00 |
| Halo | knight | residential_urban | 969 | 300.00 | 400.00 | 400.00 |
| Halo | knight | secondary_link_urban | 3 | 400.00 | 400.00 | 560.00 |
| Halo | knight | secondary_rural | 12,691 | 400.00 | 900.00 | 1,200.00 |
| Halo | knight | secondary_urban | 1,899 | 400.00 | 400.00 | 800.00 |
| Halo | knight | service_rural | 52 | 300.00 | 300.00 | 300.00 |
| Halo | knight | service_urban | 2 | 300.00 | 300.00 | 300.00 |
| Halo | knight | tertiary_rural | 28,003 | 600.00 | 900.00 | 1,200.00 |
| Halo | knight | tertiary_urban | 1,477 | 400.00 | 400.00 | 700.00 |
| Halo | knight | track_rural | 2 | 300.00 | 300.00 | 300.00 |
| Halo | knight | trunk_rural | 21 | 300.00 | 600.00 | 900.00 |
| Halo | knight | trunk_urban | 4 | 460.00 | 600.00 | 600.00 |
| Halo | knight | unclassified_rural | 53,284 | 600.00 | 900.00 | 900.00 |
| Halo | knight | unclassified_urban | 980 | 400.00 | 400.00 | 600.00 |
| Halo | outer | bridleway_rural | 0 | n/a | n/a | n/a |
| Halo | outer | living_street_rural | 5 | 300.00 | 300.00 | 300.00 |
| Halo | outer | living_street_urban | 3 | 300.00 | 300.00 | 300.00 |
| Halo | outer | primary_rural | 4,977 | 400.00 | 900.00 | 1,200.00 |
| Halo | outer | primary_urban | 1,049 | 400.00 | 400.00 | 800.00 |
| Halo | outer | residential_rural | 1,556 | 400.00 | 600.00 | 600.00 |
| Halo | outer | residential_urban | 934 | 300.00 | 400.00 | 400.00 |
| Halo | outer | secondary_link_urban | 3 | 400.00 | 400.00 | 720.00 |
| Halo | outer | secondary_rural | 12,941 | 400.00 | 900.00 | 1,200.00 |
| Halo | outer | secondary_urban | 1,847 | 400.00 | 400.00 | 800.00 |
| Halo | outer | service_rural | 53 | 300.00 | 300.00 | 300.00 |
| Halo | outer | service_urban | 1 | 300.00 | 300.00 | 300.00 |
| Halo | outer | tertiary_rural | 27,967 | 600.00 | 900.00 | 1,200.00 |
| Halo | outer | tertiary_urban | 1,408 | 400.00 | 400.00 | 700.00 |
| Halo | outer | trunk_rural | 22 | 310.00 | 600.00 | 900.00 |
| Halo | outer | trunk_urban | 2 | 360.00 | 600.00 | 840.00 |
| Halo | outer | unclassified_rural | 52,874 | 600.00 | 900.00 | 900.00 |
| Halo | outer | unclassified_urban | 884 | 400.00 | 400.00 | 600.00 |

### Screenline / bottleneck ratio on orthogonal edges

| Scope | Ring | Edges | Median ratio | P90 ratio |
|---|---|---:|---:|---:|
| Gironde | adjacent | 29,435 | 1.56 | 6.24 |
| Halo | adjacent | 56,952 | 1.50 | 4.67 |

### Null bottleneck capacity (a)

| Scope | Ring | Edges with null (a) |
|---|---|---:|
| Gironde | adjacent | 827 |
| Gironde | knight | 80 |
| Gironde | outer | 71 |
| Halo | adjacent | 49 |
| Halo | knight | 3 |
| Halo | outer | 5 |

## Timings

- `car-edges` summary: `C:\work\phd_model\logs\2026-12-11_grid_car_edges_summary.md`
- `car-edges` preflight: 0.003 s
- `car-edges` load graph and points: 0.188 s
- `car-edges` load edge attributes: 509.838 s
- `car-edges` search and write: 513.114 s
- `car-edges` total stage time: 1023.143 s
- `car-report` aggregation and rendering: 1.591 s
