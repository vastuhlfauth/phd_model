# Car grid pilot report

- State / area: 2021 / pilot
- Generated: 2026-12-16
- Gironde and halo pairs require both endpoint centres in their respective scope; cross-boundary pairs are excluded.
- Reach shares use 8 possible neighbours per origin cell per ring (24 across all rings); missing target cells count as not reached.
- Capacity scale factors are placeholders and are not applied.

## Edges and reach

| Scope | Ring | Origin cells | Possible pairs | Directed edges | Shared-node edges | Unreached pairs | Ring reach share | Share of 24 possible |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| Gironde | adjacent | 9,898 | 79,184 | 63,544 | 810 | 80 | 80.2% | 26.7% |
| Gironde | knight | 9,898 | 79,184 | 61,104 | 64 | 164 | 77.2% | 25.7% |
| Gironde | outer | 9,898 | 79,184 | 60,890 | 58 | 188 | 76.9% | 25.6% |
| Halo | adjacent | 21,985 | 175,880 | 140,702 | 44 | 0 | 80.0% | 26.7% |
| Halo | knight | 21,985 | 175,880 | 136,648 | 0 | 2 | 77.7% | 25.9% |
| Halo | outer | 21,985 | 175,880 | 136,390 | 4 | 2 | 77.5% | 25.8% |

### Unreached pairs by reason

| Scope | Ring | Reason | Pairs |
|---|---|---|---:|
| Gironde | adjacent | unreached | 80 |
| Gironde | knight | unreached | 164 |
| Gironde | outer | unreached | 188 |
| Halo | knight | unreached | 2 |
| Halo | outer | unreached | 2 |

## Detour and speed

| Scope | Ring | Detour P10 | Median | P90 | Speed P10 (m/s) | Median | P90 |
|---|---|---:|---:|---:|---:|---:|---:|
| Gironde | adjacent | 1.01 | 1.40 | 2.59 | 11.01 | 17.52 | 21.22 |
| Gironde | knight | 1.10 | 1.42 | 2.35 | 11.94 | 17.47 | 20.91 |
| Gironde | outer | 1.10 | 1.42 | 2.32 | 12.00 | 17.45 | 20.88 |
| Halo | adjacent | 1.04 | 1.49 | 2.92 | 14.87 | 19.63 | 22.18 |
| Halo | knight | 1.14 | 1.50 | 2.40 | 15.78 | 19.51 | 21.67 |
| Halo | outer | 1.14 | 1.49 | 2.35 | 15.85 | 19.50 | 21.65 |

## Stray check

| Scope | Ring | Median | P90 | P99 | Share >0.5 | Share >0.7 | Share >0.9 |
|---|---|---:|---:|---:|---:|---:|---:|
| Gironde | adjacent | 0.00 | 0.70 | 0.95 | 18.5% | 10.1% | 2.4% |
| Gironde | knight | 0.20 | 0.74 | 0.95 | 23.2% | 12.2% | 2.9% |
| Gironde | outer | 0.23 | 0.79 | 0.95 | 29.2% | 16.0% | 3.6% |
| Halo | adjacent | 0.03 | 0.70 | 0.92 | 20.9% | 9.8% | 1.5% |
| Halo | knight | 0.24 | 0.70 | 0.92 | 23.7% | 10.2% | 1.5% |
| Halo | outer | 0.28 | 0.77 | 0.93 | 30.8% | 15.0% | 2.2% |

### Flagged share by detour class

| Scope | Ring | Detour class | Edges | Flagged | Share flagged |
|---|---|---|---:|---:|---:|
| Gironde | adjacent | 1.5-2 | 13,826 | 0 | 0.0% |
| Gironde | adjacent | <1.5 | 36,620 | 0 | 0.0% |
| Gironde | adjacent | >2 | 13,098 | 0 | 0.0% |
| Gironde | knight | 1.5-2 | 16,018 | 0 | 0.0% |
| Gironde | knight | <1.5 | 35,247 | 0 | 0.0% |
| Gironde | knight | >2 | 9,839 | 0 | 0.0% |
| Gironde | outer | 1.5-2 | 15,802 | 0 | 0.0% |
| Gironde | outer | <1.5 | 35,651 | 0 | 0.0% |
| Gironde | outer | >2 | 9,437 | 0 | 0.0% |
| Halo | adjacent | 1.5-2 | 32,859 | 0 | 0.0% |
| Halo | adjacent | <1.5 | 71,241 | 0 | 0.0% |
| Halo | adjacent | >2 | 36,602 | 0 | 0.0% |
| Halo | knight | 1.5-2 | 41,516 | 0 | 0.0% |
| Halo | knight | <1.5 | 68,546 | 0 | 0.0% |
| Halo | knight | >2 | 26,586 | 0 | 0.0% |
| Halo | outer | 1.5-2 | 41,692 | 0 | 0.0% |
| Halo | outer | <1.5 | 69,777 | 0 | 0.0% |
| Halo | outer | >2 | 24,921 | 0 | 0.0% |

## Peak periods

| Scope | Ring | Period | Edges | Share >1.01 | Mean ratio when >1.01 |
|---|---|---|---:|---:|---:|
| Gironde | adjacent | am_school_holiday_weekday | 62,712 | 0.1% | 1.066 |
| Gironde | adjacent | am_school_term_weekday | 62,712 | 0.1% | 1.184 |
| Gironde | adjacent | interpeak_school_holiday_weekday | 62,712 | 0.1% | 1.176 |
| Gironde | adjacent | interpeak_school_term_weekday | 62,712 | 0.1% | 1.137 |
| Gironde | adjacent | pm_school_holiday_weekday | 62,712 | 0.2% | 1.399 |
| Gironde | adjacent | pm_school_term_weekday | 62,712 | 0.1% | 1.259 |
| Gironde | knight | am_school_holiday_weekday | 61,036 | 0.1% | 1.055 |
| Gironde | knight | am_school_term_weekday | 61,036 | 0.2% | 1.128 |
| Gironde | knight | interpeak_school_holiday_weekday | 61,036 | 0.2% | 1.123 |
| Gironde | knight | interpeak_school_term_weekday | 61,036 | 0.2% | 1.097 |
| Gironde | knight | pm_school_holiday_weekday | 61,036 | 0.2% | 1.284 |
| Gironde | knight | pm_school_term_weekday | 61,036 | 0.2% | 1.189 |
| Gironde | outer | am_school_holiday_weekday | 60,832 | 0.1% | 1.053 |
| Gironde | outer | am_school_term_weekday | 60,832 | 0.2% | 1.114 |
| Gironde | outer | interpeak_school_holiday_weekday | 60,832 | 0.2% | 1.110 |
| Gironde | outer | interpeak_school_term_weekday | 60,832 | 0.2% | 1.087 |
| Gironde | outer | pm_school_holiday_weekday | 60,832 | 0.3% | 1.259 |
| Gironde | outer | pm_school_term_weekday | 60,832 | 0.2% | 1.169 |
| Halo | adjacent | am_school_holiday_weekday | 140,658 | 0.0% | 1.019 |
| Halo | adjacent | am_school_term_weekday | 140,658 | 0.0% | 1.085 |
| Halo | adjacent | interpeak_school_holiday_weekday | 140,658 | 0.0% | 1.029 |
| Halo | adjacent | interpeak_school_term_weekday | 140,658 | 0.0% | 1.022 |
| Halo | adjacent | pm_school_holiday_weekday | 140,658 | 0.0% | 1.082 |
| Halo | adjacent | pm_school_term_weekday | 140,658 | 0.0% | 1.047 |
| Halo | knight | am_school_holiday_weekday | 136,648 | 0.0% | 1.039 |
| Halo | knight | am_school_term_weekday | 136,648 | 0.0% | 1.077 |
| Halo | knight | interpeak_school_holiday_weekday | 136,648 | 0.0% | 1.066 |
| Halo | knight | interpeak_school_term_weekday | 136,648 | 0.0% | 1.051 |
| Halo | knight | pm_school_holiday_weekday | 136,648 | 0.0% | 1.188 |
| Halo | knight | pm_school_term_weekday | 136,648 | 0.0% | 1.108 |
| Halo | outer | am_school_holiday_weekday | 136,386 | 0.0% | 1.046 |
| Halo | outer | am_school_term_weekday | 136,386 | 0.0% | 1.142 |
| Halo | outer | interpeak_school_holiday_weekday | 136,386 | 0.0% | 1.070 |
| Halo | outer | interpeak_school_term_weekday | 136,386 | 0.0% | 1.053 |
| Halo | outer | pm_school_holiday_weekday | 136,386 | 0.0% | 1.197 |
| Halo | outer | pm_school_term_weekday | 136,386 | 0.0% | 1.113 |

## Time shares by road class and urban context

| Scope | Ring | Split | Class / context | Time (s) | Share |
|---|---|---|---|---:|---:|
| Gironde | adjacent | road_class | bridleway | 0.00 | 0.0% |
| Gironde | adjacent | road_class | footway | 190.51 | 0.0% |
| Gironde | adjacent | road_class | living_street | 21,464.67 | 0.2% |
| Gironde | adjacent | road_class | pedestrian | 1,287.44 | 0.0% |
| Gironde | adjacent | road_class | primary | 635,543.07 | 7.0% |
| Gironde | adjacent | road_class | primary_link | 9,658.87 | 0.1% |
| Gironde | adjacent | road_class | residential | 1,341,312.40 | 14.7% |
| Gironde | adjacent | road_class | road | 10.89 | 0.0% |
| Gironde | adjacent | road_class | secondary | 1,634,256.65 | 17.9% |
| Gironde | adjacent | road_class | secondary_link | 1,510.99 | 0.0% |
| Gironde | adjacent | road_class | service | 57,679.44 | 0.6% |
| Gironde | adjacent | road_class | tertiary | 2,355,209.01 | 25.8% |
| Gironde | adjacent | road_class | tertiary_link | 4,080.29 | 0.0% |
| Gironde | adjacent | road_class | track | 3,261.25 | 0.0% |
| Gironde | adjacent | road_class | trunk | 34,104.44 | 0.4% |
| Gironde | adjacent | road_class | unclassified | 3,012,270.99 | 33.1% |
| Gironde | adjacent | urban_rural | rural | 7,245,843.54 | 79.5% |
| Gironde | adjacent | urban_rural | urban | 1,865,997.38 | 20.5% |
| Gironde | knight | road_class | bridleway | 0.00 | 0.0% |
| Gironde | knight | road_class | footway | 337.26 | 0.0% |
| Gironde | knight | road_class | living_street | 25,728.88 | 0.2% |
| Gironde | knight | road_class | pedestrian | 1,706.31 | 0.0% |
| Gironde | knight | road_class | primary | 1,140,034.90 | 7.7% |
| Gironde | knight | road_class | primary_link | 17,984.46 | 0.1% |
| Gironde | knight | road_class | residential | 1,819,587.30 | 12.3% |
| Gironde | knight | road_class | secondary | 2,952,271.20 | 19.9% |
| Gironde | knight | road_class | secondary_link | 2,850.97 | 0.0% |
| Gironde | knight | road_class | service | 77,264.70 | 0.5% |
| Gironde | knight | road_class | tertiary | 4,018,170.22 | 27.1% |
| Gironde | knight | road_class | tertiary_link | 6,763.15 | 0.0% |
| Gironde | knight | road_class | track | 4,306.68 | 0.0% |
| Gironde | knight | road_class | trunk | 41,486.31 | 0.3% |
| Gironde | knight | road_class | unclassified | 4,705,492.01 | 31.8% |
| Gironde | knight | urban_rural | rural | 11,841,260.23 | 79.9% |
| Gironde | knight | urban_rural | urban | 2,972,724.10 | 20.1% |
| Gironde | outer | road_class | bridleway | 0.00 | 0.0% |
| Gironde | outer | road_class | footway | 457.14 | 0.0% |
| Gironde | outer | road_class | living_street | 26,033.75 | 0.2% |
| Gironde | outer | road_class | pedestrian | 2,022.91 | 0.0% |
| Gironde | outer | road_class | primary | 1,225,018.37 | 7.8% |
| Gironde | outer | road_class | primary_link | 18,523.23 | 0.1% |
| Gironde | outer | road_class | residential | 1,870,501.25 | 11.9% |
| Gironde | outer | road_class | secondary | 3,164,083.44 | 20.2% |
| Gironde | outer | road_class | secondary_link | 3,074.87 | 0.0% |
| Gironde | outer | road_class | service | 79,318.12 | 0.5% |
| Gironde | outer | road_class | tertiary | 4,293,922.32 | 27.4% |
| Gironde | outer | road_class | tertiary_link | 7,219.27 | 0.0% |
| Gironde | outer | road_class | track | 5,569.34 | 0.0% |
| Gironde | outer | road_class | trunk | 46,584.54 | 0.3% |
| Gironde | outer | road_class | unclassified | 4,929,415.42 | 31.5% |
| Gironde | outer | urban_rural | rural | 12,535,885.66 | 80.0% |
| Gironde | outer | urban_rural | urban | 3,135,858.32 | 20.0% |
| Halo | adjacent | road_class | bridleway | 453.89 | 0.0% |
| Halo | adjacent | road_class | living_street | 14,165.02 | 0.1% |
| Halo | adjacent | road_class | pedestrian | 157.05 | 0.0% |
| Halo | adjacent | road_class | primary | 1,076,086.85 | 6.2% |
| Halo | adjacent | road_class | primary_link | 9,445.65 | 0.1% |
| Halo | adjacent | road_class | residential | 1,191,490.26 | 6.8% |
| Halo | adjacent | road_class | road | 1,284.59 | 0.0% |
| Halo | adjacent | road_class | secondary | 2,399,603.14 | 13.7% |
| Halo | adjacent | road_class | secondary_link | 4,192.11 | 0.0% |
| Halo | adjacent | road_class | service | 48,478.90 | 0.3% |
| Halo | adjacent | road_class | tertiary | 4,381,861.98 | 25.1% |
| Halo | adjacent | road_class | tertiary_link | 2,583.24 | 0.0% |
| Halo | adjacent | road_class | track | 698.21 | 0.0% |
| Halo | adjacent | road_class | trunk | 6,858.01 | 0.0% |
| Halo | adjacent | road_class | unclassified | 8,330,837.61 | 47.7% |
| Halo | adjacent | urban_rural | rural | 15,518,712.18 | 88.8% |
| Halo | adjacent | urban_rural | urban | 1,949,484.34 | 11.2% |
| Halo | knight | road_class | living_street | 15,334.23 | 0.1% |
| Halo | knight | road_class | pedestrian | 73.72 | 0.0% |
| Halo | knight | road_class | primary | 1,912,820.14 | 6.9% |
| Halo | knight | road_class | primary_link | 16,397.55 | 0.1% |
| Halo | knight | road_class | residential | 1,477,282.45 | 5.3% |
| Halo | knight | road_class | road | 1,478.75 | 0.0% |
| Halo | knight | road_class | secondary | 4,215,450.94 | 15.1% |
| Halo | knight | road_class | secondary_link | 7,019.41 | 0.0% |
| Halo | knight | road_class | service | 50,196.80 | 0.2% |
| Halo | knight | road_class | tertiary | 7,560,035.08 | 27.1% |
| Halo | knight | road_class | tertiary_link | 4,808.81 | 0.0% |
| Halo | knight | road_class | track | 349.10 | 0.0% |
| Halo | knight | road_class | trunk | 11,667.09 | 0.0% |
| Halo | knight | road_class | unclassified | 12,636,613.89 | 45.3% |
| Halo | knight | urban_rural | rural | 24,825,733.94 | 89.0% |
| Halo | knight | urban_rural | urban | 3,083,794.03 | 11.0% |
| Halo | outer | road_class | bridleway | 0.00 | 0.0% |
| Halo | outer | road_class | living_street | 15,698.87 | 0.1% |
| Halo | outer | road_class | pedestrian | 20.26 | 0.0% |
| Halo | outer | road_class | primary | 2,064,312.66 | 7.0% |
| Halo | outer | road_class | primary_link | 16,927.14 | 0.1% |
| Halo | outer | road_class | residential | 1,494,233.15 | 5.1% |
| Halo | outer | road_class | road | 1,467.87 | 0.0% |
| Halo | outer | road_class | secondary | 4,538,756.84 | 15.4% |
| Halo | outer | road_class | secondary_link | 7,457.99 | 0.0% |
| Halo | outer | road_class | service | 54,130.87 | 0.2% |
| Halo | outer | road_class | tertiary | 8,064,490.45 | 27.3% |
| Halo | outer | road_class | tertiary_link | 5,082.79 | 0.0% |
| Halo | outer | road_class | trunk | 13,662.72 | 0.0% |
| Halo | outer | road_class | unclassified | 13,232,645.38 | 44.8% |
| Halo | outer | urban_rural | rural | 26,253,545.34 | 89.0% |
| Halo | outer | urban_rural | urban | 3,255,341.65 | 11.0% |

## Capacities

| Scope | Ring | Capacity group | Edges with (a) | P10 (veh/h) | Median (veh/h) | P90 (veh/h) |
|---|---|---|---:|---:|---:|---:|
| Gironde | adjacent | bridleway_rural | 22 | 900.00 | 1,200.00 | 1,400.00 |
| Gironde | adjacent | living_street_rural | 24 | 300.00 | 300.00 | 300.00 |
| Gironde | adjacent | living_street_urban | 39 | 300.00 | 300.00 | 300.00 |
| Gironde | adjacent | pedestrian_urban | 0 | n/a | n/a | n/a |
| Gironde | adjacent | primary_link_rural | 1 | 700.00 | 700.00 | 700.00 |
| Gironde | adjacent | primary_link_urban | 5 | 400.00 | 600.00 | 660.00 |
| Gironde | adjacent | primary_rural | 2,533 | 400.00 | 900.00 | 1,600.00 |
| Gironde | adjacent | primary_urban | 604 | 300.00 | 400.00 | 700.00 |
| Gironde | adjacent | residential_rural | 4,180 | 400.00 | 600.00 | 600.00 |
| Gironde | adjacent | residential_urban | 3,048 | 400.00 | 400.00 | 400.00 |
| Gironde | adjacent | secondary_rural | 8,469 | 400.00 | 900.00 | 1,400.00 |
| Gironde | adjacent | secondary_urban | 1,400 | 400.00 | 400.00 | 700.00 |
| Gironde | adjacent | service_rural | 131 | 300.00 | 300.00 | 300.00 |
| Gironde | adjacent | service_urban | 15 | 300.00 | 300.00 | 300.00 |
| Gironde | adjacent | tertiary_rural | 15,003 | 600.00 | 900.00 | 1,200.00 |
| Gironde | adjacent | tertiary_urban | 1,689 | 400.00 | 400.00 | 700.00 |
| Gironde | adjacent | track_rural | 12 | 300.00 | 300.00 | 300.00 |
| Gironde | adjacent | trunk_rural | 84 | 400.00 | 1,400.00 | 3,600.00 |
| Gironde | adjacent | trunk_urban | 1 | 300.00 | 300.00 | 300.00 |
| Gironde | adjacent | unclassified_rural | 24,892 | 600.00 | 900.00 | 900.00 |
| Gironde | adjacent | unclassified_urban | 562 | 400.00 | 400.00 | 600.00 |
| Gironde | knight | bridleway_rural | 4 | 600.00 | 600.00 | 600.00 |
| Gironde | knight | living_street_rural | 21 | 300.00 | 300.00 | 300.00 |
| Gironde | knight | living_street_urban | 16 | 300.00 | 300.00 | 300.00 |
| Gironde | knight | pedestrian_urban | 0 | n/a | n/a | n/a |
| Gironde | knight | primary_link_urban | 1 | 400.00 | 400.00 | 400.00 |
| Gironde | knight | primary_rural | 2,995 | 400.00 | 600.00 | 1,200.00 |
| Gironde | knight | primary_urban | 700 | 400.00 | 400.00 | 700.00 |
| Gironde | knight | residential_rural | 2,868 | 400.00 | 600.00 | 600.00 |
| Gironde | knight | residential_urban | 2,069 | 400.00 | 400.00 | 400.00 |
| Gironde | knight | secondary_rural | 9,462 | 400.00 | 900.00 | 1,400.00 |
| Gironde | knight | secondary_urban | 1,624 | 300.00 | 400.00 | 600.00 |
| Gironde | knight | service_rural | 137 | 300.00 | 300.00 | 300.00 |
| Gironde | knight | service_urban | 8 | 300.00 | 300.00 | 300.00 |
| Gironde | knight | tertiary_rural | 15,733 | 600.00 | 900.00 | 1,200.00 |
| Gironde | knight | tertiary_urban | 1,593 | 400.00 | 400.00 | 600.00 |
| Gironde | knight | track_rural | 12 | 300.00 | 300.00 | 300.00 |
| Gironde | knight | trunk_rural | 73 | 400.00 | 1,400.00 | 3,240.00 |
| Gironde | knight | trunk_urban | 1 | 400.00 | 400.00 | 400.00 |
| Gironde | knight | unclassified_rural | 23,328 | 600.00 | 900.00 | 900.00 |
| Gironde | knight | unclassified_urban | 364 | 400.00 | 400.00 | 600.00 |
| Gironde | outer | bridleway_rural | 0 | n/a | n/a | n/a |
| Gironde | outer | living_street_rural | 26 | 300.00 | 300.00 | 300.00 |
| Gironde | outer | living_street_urban | 12 | 300.00 | 300.00 | 300.00 |
| Gironde | outer | primary_rural | 3,007 | 400.00 | 600.00 | 1,200.00 |
| Gironde | outer | primary_urban | 728 | 400.00 | 400.00 | 600.00 |
| Gironde | outer | residential_rural | 2,767 | 400.00 | 600.00 | 600.00 |
| Gironde | outer | residential_urban | 2,006 | 400.00 | 400.00 | 400.00 |
| Gironde | outer | secondary_rural | 9,584 | 400.00 | 900.00 | 1,400.00 |
| Gironde | outer | secondary_urban | 1,576 | 300.00 | 400.00 | 600.00 |
| Gironde | outer | service_rural | 141 | 300.00 | 300.00 | 300.00 |
| Gironde | outer | service_urban | 9 | 300.00 | 300.00 | 300.00 |
| Gironde | outer | tertiary_rural | 16,051 | 400.00 | 900.00 | 1,200.00 |
| Gironde | outer | tertiary_urban | 1,563 | 400.00 | 400.00 | 600.00 |
| Gironde | outer | track_rural | 13 | 300.00 | 300.00 | 300.00 |
| Gironde | outer | trunk_rural | 74 | 400.00 | 1,400.00 | 3,600.00 |
| Gironde | outer | unclassified_rural | 22,885 | 600.00 | 900.00 | 900.00 |
| Gironde | outer | unclassified_urban | 353 | 400.00 | 400.00 | 600.00 |
| Halo | adjacent | bridleway_rural | 0 | n/a | n/a | n/a |
| Halo | adjacent | living_street_rural | 19 | 300.00 | 300.00 | 300.00 |
| Halo | adjacent | living_street_urban | 21 | 300.00 | 300.00 | 300.00 |
| Halo | adjacent | pedestrian_urban | 0 | n/a | n/a | n/a |
| Halo | adjacent | primary_link_rural | 3 | 660.00 | 900.00 | 1,140.00 |
| Halo | adjacent | primary_rural | 5,534 | 600.00 | 900.00 | 1,600.00 |
| Halo | adjacent | primary_urban | 1,147 | 400.00 | 400.00 | 900.00 |
| Halo | adjacent | residential_rural | 3,942 | 400.00 | 600.00 | 600.00 |
| Halo | adjacent | residential_urban | 2,449 | 400.00 | 400.00 | 400.00 |
| Halo | adjacent | road_rural | 2 | 600.00 | 600.00 | 600.00 |
| Halo | adjacent | secondary_link_urban | 8 | 400.00 | 400.00 | 400.00 |
| Halo | adjacent | secondary_rural | 15,323 | 600.00 | 900.00 | 1,400.00 |
| Halo | adjacent | secondary_urban | 2,261 | 400.00 | 400.00 | 800.00 |
| Halo | adjacent | service_rural | 204 | 300.00 | 300.00 | 300.00 |
| Halo | adjacent | service_urban | 10 | 300.00 | 300.00 | 300.00 |
| Halo | adjacent | tertiary_rural | 33,030 | 600.00 | 900.00 | 1,200.00 |
| Halo | adjacent | tertiary_urban | 2,087 | 400.00 | 400.00 | 700.00 |
| Halo | adjacent | track_rural | 4 | 300.00 | 300.00 | 300.00 |
| Halo | adjacent | trunk_rural | 23 | 600.00 | 900.00 | 1,600.00 |
| Halo | adjacent | trunk_urban | 2 | 300.00 | 300.00 | 300.00 |
| Halo | adjacent | unclassified_rural | 72,782 | 600.00 | 900.00 | 900.00 |
| Halo | adjacent | unclassified_urban | 1,802 | 400.00 | 400.00 | 600.00 |
| Halo | knight | living_street_rural | 2 | 300.00 | 300.00 | 300.00 |
| Halo | knight | living_street_urban | 5 | 300.00 | 300.00 | 300.00 |
| Halo | knight | primary_rural | 6,391 | 400.00 | 900.00 | 1,200.00 |
| Halo | knight | primary_urban | 1,213 | 400.00 | 400.00 | 800.00 |
| Halo | knight | residential_rural | 2,234 | 400.00 | 600.00 | 600.00 |
| Halo | knight | residential_urban | 1,173 | 300.00 | 400.00 | 400.00 |
| Halo | knight | secondary_link_urban | 3 | 400.00 | 400.00 | 560.00 |
| Halo | knight | secondary_rural | 16,665 | 400.00 | 900.00 | 1,400.00 |
| Halo | knight | secondary_urban | 2,198 | 400.00 | 400.00 | 800.00 |
| Halo | knight | service_rural | 72 | 300.00 | 300.00 | 300.00 |
| Halo | knight | service_urban | 3 | 300.00 | 300.00 | 300.00 |
| Halo | knight | tertiary_rural | 35,908 | 600.00 | 900.00 | 1,200.00 |
| Halo | knight | tertiary_urban | 1,744 | 400.00 | 400.00 | 700.00 |
| Halo | knight | track_rural | 2 | 300.00 | 300.00 | 300.00 |
| Halo | knight | trunk_rural | 29 | 380.00 | 600.00 | 1,040.00 |
| Halo | knight | trunk_urban | 4 | 460.00 | 600.00 | 600.00 |
| Halo | knight | unclassified_rural | 67,840 | 600.00 | 900.00 | 900.00 |
| Halo | knight | unclassified_urban | 1,159 | 400.00 | 400.00 | 600.00 |
| Halo | outer | bridleway_rural | 0 | n/a | n/a | n/a |
| Halo | outer | living_street_rural | 7 | 300.00 | 300.00 | 300.00 |
| Halo | outer | living_street_urban | 3 | 300.00 | 300.00 | 300.00 |
| Halo | outer | primary_rural | 6,571 | 400.00 | 900.00 | 1,200.00 |
| Halo | outer | primary_urban | 1,188 | 400.00 | 400.00 | 800.00 |
| Halo | outer | residential_rural | 2,047 | 400.00 | 600.00 | 600.00 |
| Halo | outer | residential_urban | 1,110 | 300.00 | 400.00 | 400.00 |
| Halo | outer | secondary_link_urban | 3 | 400.00 | 400.00 | 720.00 |
| Halo | outer | secondary_rural | 17,000 | 400.00 | 900.00 | 1,200.00 |
| Halo | outer | secondary_urban | 2,131 | 400.00 | 400.00 | 800.00 |
| Halo | outer | service_rural | 72 | 300.00 | 300.00 | 300.00 |
| Halo | outer | service_urban | 1 | 300.00 | 300.00 | 300.00 |
| Halo | outer | tertiary_rural | 35,921 | 600.00 | 900.00 | 1,200.00 |
| Halo | outer | tertiary_urban | 1,685 | 400.00 | 400.00 | 700.00 |
| Halo | outer | trunk_rural | 27 | 360.00 | 600.00 | 900.00 |
| Halo | outer | trunk_urban | 2 | 360.00 | 600.00 | 840.00 |
| Halo | outer | unclassified_rural | 67,547 | 600.00 | 900.00 | 900.00 |
| Halo | outer | unclassified_urban | 1,070 | 400.00 | 400.00 | 600.00 |

### Screenline / bottleneck ratio on orthogonal edges

| Scope | Ring | Edges | Median ratio | P90 ratio |
|---|---|---:|---:|---:|
| Gironde | adjacent | 31,613 | 1.50 | 6.00 |
| Halo | adjacent | 70,952 | 1.50 | 4.50 |

### Null bottleneck capacity (a)

| Scope | Ring | Edges with null (a) |
|---|---|---:|
| Gironde | adjacent | 830 |
| Gironde | knight | 95 |
| Gironde | outer | 95 |
| Halo | adjacent | 49 |
| Halo | knight | 3 |
| Halo | outer | 5 |

## Timings

- `car-edges` summary: `C:\work\phd_model\logs\2026-12-16_grid_car_edges_summary.md`
- `car-edges` preflight: 0.002 s
- `car-edges` load graph and points: 0.117 s
- `car-edges` load edge attributes: 180.355 s
- `car-edges` search and write: 269.201 s
- `car-edges` total stage time: 449.675 s
- `car-report` aggregation and rendering: 1.625 s
