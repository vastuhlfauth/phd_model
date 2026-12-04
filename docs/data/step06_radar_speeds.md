# Radar-car speeds: pilot network

> Historical F1 baseline: these figures predate the preference for higher-class
> roads and the free-flow fit. They are not post-change results; rerun
> `python -m mobgrid.osm.radar_speeds --state 2021` to regenerate this report.

Sections 8.1 and 12. Radar observations mix directions and vehicle types; the technical margin is unspecified and matching does not prove road identity.
Positions assume WGS84; matching distances use EPSG:3035. The network includes its halo and all measurement years use the requested pilot state.
Weekday peaks excluded: 07:00–09:30, 16:30–19:00, start inclusive and end exclusive; weekends retained. Peak periods are provisional.
Length counts each complete matched physical segment once. Medians and limit agreement are measurement-weighted; cruising speed is limit × realism factor, excluding control delays.
Counts below 50 are shown as <50.

| Class | Context | Segments | km | Measurements | Median measured (km/h) | Median cruising (km/h) | Limit agreement |
|---|---|---:|---:|---:|---:|---:|---:|
| cycleway | urban | <50 | 0.25 | <50 | 34.0 | 20.0 | 0.0% |
| footway | rural | <50 | 0.33 | <50 | 57.0 | 20.0 | 0.0% |
| living_street | rural | <50 | 1.76 | <50 | 72.0 | 20.0 | 0.0% |
| living_street | urban | <50 | 2.65 | 88 | 42.0 | 20.0 | 0.0% |
| motorway | rural | 116 | 204.66 | 774 | 128.0 | 130.0 | 81.9% |
| motorway | urban | 254 | 168.54 | 1,121 | 118.0 | 110.0 | 76.3% |
| motorway_link | rural | <50 | 0.71 | <50 | 114.0 | 80.0 | 0.0% |
| motorway_link | urban | 135 | 42.96 | 405 | 75.0 | 80.0 | 32.3% |
| primary | rural | 2,014 | 498.40 | 211,168 | 76.0 | 80.0 | 75.7% |
| primary | urban | 1,585 | 188.52 | 60,572 | 64.0 | 70.0 | 43.1% |
| primary_link | rural | <50 | 1.17 | 64 | 79.5 | 80.0 | 51.6% |
| primary_link | urban | <50 | 4.88 | 425 | 74.0 | 50.0 | 15.1% |
| residential | rural | 489 | 103.59 | 1,810 | 65.0 | 50.0 | 6.7% |
| residential | urban | 1,803 | 217.28 | 4,659 | 51.0 | 50.0 | 4.5% |
| secondary | rural | 2,613 | 731.95 | 174,695 | 78.0 | 80.0 | 77.8% |
| secondary | urban | 2,154 | 210.44 | 29,925 | 50.0 | 50.0 | 18.7% |
| secondary_link | rural | <50 | 0.11 | <50 | 60.0 | 80.0 | 100.0% |
| secondary_link | urban | <50 | 0.17 | <50 | 47.0 | 50.0 | 0.0% |
| service | rural | 885 | 142.57 | 2,777 | 74.0 | 20.0 | 0.5% |
| service | urban | 1,182 | 101.54 | 2,788 | 52.0 | 20.0 | 0.7% |
| tertiary | rural | 1,037 | 316.56 | 22,141 | 70.0 | 80.0 | 71.1% |
| tertiary | urban | 745 | 78.87 | 5,885 | 51.0 | 50.0 | 17.1% |
| tertiary_link | rural | <50 | 0.42 | <50 | 54.0 | 80.0 | 68.4% |
| tertiary_link | urban | <50 | 0.21 | <50 | 75.5 | 50.0 | 0.0% |
| track | rural | <50 | 1.29 | <50 | 67.5 | 20.0 | 0.0% |
| track | urban | <50 | 0.59 | <50 | 34.0 | 20.0 | 0.0% |
| trunk | rural | 57 | 59.98 | 3,164 | 82.0 | 80.0 | 87.8% |
| trunk | urban | 112 | 67.07 | 1,705 | 82.0 | 80.0 | 63.7% |
| trunk_link | rural | <50 | 1.00 | <50 | 83.5 | 80.0 | 87.5% |
| trunk_link | urban | 52 | 12.28 | 181 | 82.0 | 80.0 | 49.2% |
| unclassified | rural | 1,186 | 468.03 | 4,346 | 73.0 | 80.0 | 78.3% |
| unclassified | urban | 422 | 80.54 | 1,462 | 64.0 | 50.0 | 3.1% |

## Untagged urban trunk defaults

The existing configuration uses 90 km/h for untagged urban trunk roads and 80 km/h for trunk links. Section 8.1 specifies a 50 km/h urban default except for motorways and their links. This comparison uses the existing model, not a correction of either source.
Limit shares are fractions of matched measurements; other limits are included in the denominator.

| Class | km | Measurements | 50 km/h | 70 km/h | 90 km/h | 110 km/h |
|---|---:|---:|---:|---:|---:|---:|
| trunk | 0.02 | <50 | 0.0% | 22.2% | 0.0% | 0.0% |
| trunk_link | 9.21 | 157 | 0.0% | 6.4% | 14.0% | 20.4% |

## Output

The segment Parquet contains one row per physical segment and actual measurement year, both available directional edge keys, measurement count, P15, median and P85 speeds, the modal radar limit and its measurement-level agreement share with the model limit. Tied modal limits use the lower value. It also retains class, context, length, model limit and cruising speed. Per-file matching checkpoints support resumption. The origins and restricted jobs grids are not used in this matching stage.
