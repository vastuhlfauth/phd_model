# Nature polygons pilot

Nature polygons are selected from the configured OSM snapshots, clipped to the services halo, and dissolved by class. The Gironde column reports area intersecting the department; the halo column reports the full clipped area.

Classes: forest (`landuse=forest` or `natural=wood`), parks (`leisure=park`, at least 2500 m² after clipping), forests (at least 5000 m² after dissolving), sea beaches (`natural=beach` within 500 m of `natural=coastline`) and rivers (`water=river`).

## Dissolved areas

| State | Scope | Class | Polygons | Area (ha) |
|---:|---|---|---:|---:|
| 2021 | Gironde | forest | 2722 | 467269.40 |
| 2021 | Gironde | park | 472 | 2180.20 |
| 2021 | Gironde | sea_beach | 41 | 803.02 |
| 2021 | Gironde | river | 68 | 7612.68 |
| 2021 | halo | forest | 15573 | 1276889.26 |
| 2021 | halo | park | 690 | 2562.23 |
| 2021 | halo | sea_beach | 125 | 3329.00 |
| 2021 | halo | river | 290 | 13361.84 |
| 2023 | Gironde | forest | 3217 | 470388.51 |
| 2023 | Gironde | park | 514 | 2206.52 |
| 2023 | Gironde | sea_beach | 44 | 819.57 |
| 2023 | Gironde | river | 68 | 7613.24 |
| 2023 | halo | forest | 17348 | 1291404.75 |
| 2023 | halo | park | 767 | 2853.45 |
| 2023 | halo | sea_beach | 130 | 3483.88 |
| 2023 | halo | river | 294 | 13399.72 |

## Polygon size bands

| State | Scope | Class | Size | Polygons |
|---:|---|---|---|---:|
| 2021 | Gironde | forest | <= 0.25 ha | 8 |
| 2021 | Gironde | forest | 0.25-1 ha | 488 |
| 2021 | Gironde | forest | 1-5 ha | 929 |
| 2021 | Gironde | forest | 5-25 ha | 516 |
| 2021 | Gironde | forest | > 25 ha | 781 |
| 2021 | Gironde | park | <= 0.25 ha | 2 |
| 2021 | Gironde | park | 0.25-1 ha | 220 |
| 2021 | Gironde | park | 1-5 ha | 155 |
| 2021 | Gironde | park | 5-25 ha | 79 |
| 2021 | Gironde | park | > 25 ha | 16 |
| 2021 | Gironde | sea_beach | <= 0.25 ha | 13 |
| 2021 | Gironde | sea_beach | 0.25-1 ha | 15 |
| 2021 | Gironde | sea_beach | 1-5 ha | 9 |
| 2021 | Gironde | sea_beach | 5-25 ha | 2 |
| 2021 | Gironde | sea_beach | > 25 ha | 2 |
| 2021 | Gironde | river | <= 0.25 ha | 40 |
| 2021 | Gironde | river | 0.25-1 ha | 14 |
| 2021 | Gironde | river | 1-5 ha | 10 |
| 2021 | Gironde | river | 5-25 ha | 2 |
| 2021 | Gironde | river | > 25 ha | 2 |
| 2021 | halo | forest | <= 0.25 ha | 0 |
| 2021 | halo | forest | 0.25-1 ha | 3742 |
| 2021 | halo | forest | 1-5 ha | 6508 |
| 2021 | halo | forest | 5-25 ha | 2755 |
| 2021 | halo | forest | > 25 ha | 2568 |
| 2021 | halo | park | <= 0.25 ha | 2 |
| 2021 | halo | park | 0.25-1 ha | 344 |
| 2021 | halo | park | 1-5 ha | 230 |
| 2021 | halo | park | 5-25 ha | 98 |
| 2021 | halo | park | > 25 ha | 16 |
| 2021 | halo | sea_beach | <= 0.25 ha | 32 |
| 2021 | halo | sea_beach | 0.25-1 ha | 33 |
| 2021 | halo | sea_beach | 1-5 ha | 34 |
| 2021 | halo | sea_beach | 5-25 ha | 16 |
| 2021 | halo | sea_beach | > 25 ha | 10 |
| 2021 | halo | river | <= 0.25 ha | 144 |
| 2021 | halo | river | 0.25-1 ha | 58 |
| 2021 | halo | river | 1-5 ha | 41 |
| 2021 | halo | river | 5-25 ha | 26 |
| 2021 | halo | river | > 25 ha | 21 |
| 2023 | Gironde | forest | <= 0.25 ha | 10 |
| 2023 | Gironde | forest | 0.25-1 ha | 593 |
| 2023 | Gironde | forest | 1-5 ha | 1182 |
| 2023 | Gironde | forest | 5-25 ha | 652 |
| 2023 | Gironde | forest | > 25 ha | 780 |
| 2023 | Gironde | park | <= 0.25 ha | 2 |
| 2023 | Gironde | park | 0.25-1 ha | 246 |
| 2023 | Gironde | park | 1-5 ha | 172 |
| 2023 | Gironde | park | 5-25 ha | 78 |
| 2023 | Gironde | park | > 25 ha | 16 |
| 2023 | Gironde | sea_beach | <= 0.25 ha | 16 |
| 2023 | Gironde | sea_beach | 0.25-1 ha | 15 |
| 2023 | Gironde | sea_beach | 1-5 ha | 9 |
| 2023 | Gironde | sea_beach | 5-25 ha | 2 |
| 2023 | Gironde | sea_beach | > 25 ha | 2 |
| 2023 | Gironde | river | <= 0.25 ha | 40 |
| 2023 | Gironde | river | 0.25-1 ha | 14 |
| 2023 | Gironde | river | 1-5 ha | 10 |
| 2023 | Gironde | river | 5-25 ha | 2 |
| 2023 | Gironde | river | > 25 ha | 2 |
| 2023 | halo | forest | <= 0.25 ha | 0 |
| 2023 | halo | forest | 0.25-1 ha | 4220 |
| 2023 | halo | forest | 1-5 ha | 7389 |
| 2023 | halo | forest | 5-25 ha | 3121 |
| 2023 | halo | forest | > 25 ha | 2618 |
| 2023 | halo | park | <= 0.25 ha | 3 |
| 2023 | halo | park | 0.25-1 ha | 393 |
| 2023 | halo | park | 1-5 ha | 256 |
| 2023 | halo | park | 5-25 ha | 97 |
| 2023 | halo | park | > 25 ha | 18 |
| 2023 | halo | sea_beach | <= 0.25 ha | 36 |
| 2023 | halo | sea_beach | 0.25-1 ha | 31 |
| 2023 | halo | sea_beach | 1-5 ha | 36 |
| 2023 | halo | sea_beach | 5-25 ha | 16 |
| 2023 | halo | sea_beach | > 25 ha | 11 |
| 2023 | halo | river | <= 0.25 ha | 146 |
| 2023 | halo | river | 0.25-1 ha | 58 |
| 2023 | halo | river | 1-5 ha | 41 |
| 2023 | halo | river | 5-25 ha | 27 |
| 2023 | halo | river | > 25 ha | 22 |

## Feature geometry types

Polygon areas are summed before halo clipping and can overlap.

| State | Class | Geometry | Features | Polygon area (ha) |
|---:|---|---|---:|---:|
| 2021 | forest | GEOMETRYCOLLECTION | 154 | 188188.85 |
| 2021 | forest | LINESTRING | 3 | 0.00 |
| 2021 | forest | MULTIPOLYGON | 197 | 89071.22 |
| 2021 | forest | POINT | 121 | 0.00 |
| 2021 | forest | POLYGON | 51641 | 1408955.21 |
| 2021 | park | GEOMETRYCOLLECTION | 2 | 2.65 |
| 2021 | park | LINESTRING | 1 | 0.00 |
| 2021 | park | MULTIPOLYGON | 1 | 0.59 |
| 2021 | park | POINT | 32 | 0.00 |
| 2021 | park | POLYGON | 1671 | 3049.63 |
| 2021 | river | GEOMETRYCOLLECTION | 2 | 32.24 |
| 2021 | river | MULTIPOLYGON | 5 | 667.99 |
| 2021 | river | POLYGON | 978 | 16564.42 |
| 2021 | sea_beach | LINESTRING | 1 | 0.00 |
| 2021 | sea_beach | POINT | 44 | 0.00 |
| 2021 | sea_beach | POLYGON | 351 | 3964.69 |
| 2023 | forest | GEOMETRYCOLLECTION | 196 | 264679.21 |
| 2023 | forest | LINESTRING | 2 | 0.00 |
| 2023 | forest | MULTIPOLYGON | 226 | 142823.41 |
| 2023 | forest | POINT | 67 | 0.00 |
| 2023 | forest | POLYGON | 59767 | 1291070.58 |
| 2023 | park | GEOMETRYCOLLECTION | 2 | 2.65 |
| 2023 | park | MULTIPOLYGON | 3 | 6.98 |
| 2023 | park | POINT | 35 | 0.00 |
| 2023 | park | POLYGON | 1891 | 3375.68 |
| 2023 | river | GEOMETRYCOLLECTION | 2 | 32.24 |
| 2023 | river | MULTIPOLYGON | 4 | 651.14 |
| 2023 | river | POLYGON | 995 | 16556.82 |
| 2023 | sea_beach | POINT | 48 | 0.00 |
| 2023 | sea_beach | POLYGON | 374 | 4130.27 |

## Forest minimum

The minimum applies to each halo-clipped dissolved forest part.

| State | Scope | Before count | Before (ha) | After count | After (ha) |
|---:|---|---:|---:|---:|---:|
| 2021 | Gironde | 4185 | 467553.52 | 2722 | 467269.40 |
| 2021 | halo | 34160 | 1279183.10 | 15573 | 1276889.26 |
| 2023 | Gironde | 4974 | 470715.34 | 3217 | 470388.51 |
| 2023 | halo | 38835 | 1293976.80 | 17348 | 1291404.75 |

## Gironde change from 2021 to 2023

| Class | Count change | Area change (ha) |
|---|---:|---:|
| forest | +495 | +3119.11 |
| park | +42 | +26.32 |
| sea_beach | +3 | +16.56 |
| river | +0 | +0.56 |

## Beach distance to coastline

Distances above 500 m are excluded from the nature polygon output.

| State | Scope | Coastline distance | Beaches |
|---:|---|---|---:|
| 2021 | Gironde | 0-100 m | 72 |
| 2021 | Gironde | 100-500 m | 0 |
| 2021 | Gironde | 500-2000 m | 0 |
| 2021 | Gironde | > 2000 m (excluded) | 37 |
| 2021 | halo | 0-100 m | 195 |
| 2021 | halo | 100-500 m | 0 |
| 2021 | halo | 500-2000 m | 0 |
| 2021 | halo | > 2000 m (excluded) | 110 |
| 2023 | Gironde | 0-100 m | 74 |
| 2023 | Gironde | 100-500 m | 1 |
| 2023 | Gironde | 500-2000 m | 2 |
| 2023 | Gironde | > 2000 m (excluded) | 38 |
| 2023 | halo | 0-100 m | 199 |
| 2023 | halo | 100-500 m | 1 |
| 2023 | halo | 500-2000 m | 3 |
| 2023 | halo | > 2000 m (excluded) | 114 |

## Named Gironde beaches more than 500 m from the coastline

| State | Beach | Distance (m) | OSM feature |
|---:|---|---:|---|
| 2021 | Bègles Plage | 23083.0 | way/25874471 |
| 2021 | La petite plage du Tedey | 5490.0 | way/341059559 |
| 2021 | Libourne plage | 27873.9 | way/407011520 |
| 2021 | Plage 1 | 32824.8 | way/125863517 |
| 2021 | Plage 2 | 32987.4 | way/176706371 |
| 2021 | Plage de Piqueyrot | 4235.2 | way/549188949 |
| 2021 | Plage du Lac | 14284.0 | way/27514042 |
| 2021 | Plage du Moulin Blanc | 14412.1 | way/188174624 |
| 2021 | Plage du Port | 7196.9 | way/127254533 |
| 2021 | Île de Mijema | 65424.8 | way/30472456 |
| 2023 | Bègles Plage | 23083.0 | way/25874471 |
| 2023 | La petite plage du Tedey | 5490.0 | way/341059559 |
| 2023 | Libourne plage | 27873.9 | way/407011520 |
| 2023 | Plage 1 | 34740.2 | way/125863517 |
| 2023 | Plage 2 | 34892.0 | way/176706371 |
| 2023 | Plage de Piqueyrot | 4235.2 | way/549188949 |
| 2023 | Plage du Jaugà | 1853.9 | way/199042981 |
| 2023 | Plage du Lac | 14284.0 | way/27514042 |
| 2023 | Plage du Moulin Blanc | 14412.1 | way/188174624 |
| 2023 | Plage du Port | 7196.9 | way/127254533 |
| 2023 | Île de Mijema | 65424.8 | way/30472456 |

## Limitation and attribution

OSM candidate selection is vertex-based: a polygon crossing the area box with no vertex inside it can be missed.

OpenStreetMap contributors. Data are available under the Open Database License (ODbL) 1.0. Source snapshots: `osm-2022` for state 2021 and `osm-2024` for state 2023.
