# Speeds measured by externally operated radar cars (DVVRCE)

- **Source:** French Ministry of the Interior, Délégation à la sécurité
  routière (DSR); [provider documentation](https://www.data.gouv.fr/api/1/datasets/r/aafea4cf-b6f3-407c-8216-471351d929b8).
  Resource URLs and Licence Ouverte 2.0 are recorded in
  [`config/sources.yaml`](../../config/sources.yaml).
- **Vintage:** nominally 2021, 2023 and 2024. The 2023 file includes 35
  records dated 1 January 2024.
- **Local path:** `data/raw/dvvrce/{2021,2023,2024,documentation}/`.
- **Files:** three CSVs and the provider's 135,466-byte v6 PDF. No archives.

| File | Bytes | Rows | Earliest | Latest |
|---|---:|---:|---|---|
| `opendata-vitesse-2021-01-01-2021-12-31.csv` | 285,295,623 | 6,650,719 | 2021-01-01 08:42 | 2021-12-31 16:17 |
| `opendata-vitesses-pratiquees-voitures-radars-2023-01-01-2023-12-31-.csv` | 700,085,045 | 12,788,751 | 2023-01-01 00:12 | 2024-01-01 02:21 |
| `opendata-vitesses-pratiquees-voitures-radars-2024-01-01-2024-12-31.csv` | 535,893,350 | 9,636,039 | 2024-01-01 00:58 | 2024-12-31 22:17 |
| `jeu-de-donnees-des-vitesses-pratiquees-issues-des-voitures-radar-privatisees-v6.pdf` | 135,466 | — | — | — |

## Columns (all three CSV files)

DuckDB infers the same schema for each. The 2021 and 2023 files use `;`;
2024 uses `,`. Dates have minute resolution; timezone is not specified in
the PDF.

| Column | DuckDB type | Unit | Meaning | Example |
|---|---|---|---|---|
| `date` | TIMESTAMP | date/time, minute | Measurement date and time | `2021-01-01 08:42` |
| `position` | VARCHAR | decimal degrees | Latitude and longitude separated by a space | `47.744946 -2.7685134` |
| `mesure` | BIGINT | km/h | Measured vehicle speed, including the equipment's technical margin | `106` |
| `limite` | BIGINT | km/h | Maximum authorized speed at the check location | `90` |

There is **no vehicle type or travel-direction/encounter field**. The PDF
says the equipment measures both approaching and overtaking vehicles, but
the records do not distinguish them. There is no vehicle, trip, road or
station key; spatial matching is approximate, not a key join.

## Provider documentation and caveats

The PDF describes externally operated state-owned radar cars in eight
regions: Normandie, Bretagne, Pays de la Loire, Centre-Val de Loire,
Nouvelle-Aquitaine, Bourgogne-Franche-Comté, Grand Est and Hauts-de-France.
Prefects set routes and times using local crash criteria. The dataset covers
only part of interurban roads and is not a representative traffic sample.
The speed includes the equipment's technical margin; the PDF does not
specify a numerical correction or its direction. Do not equate
`mesure > limite` with an offence. The equipment reads speed-limit signs;
the official processing and validation of offences is separate. The GPS can
produce uncorrected aberrant locations; these controls are excluded from
criminal processing. The PDF describes annual publication and refers to
2023; do not assume coverage is identical across vintages.

## Coordinates and quality

Positions are latitude then longitude in decimal degrees, consistent with
WGS84/EPSG:4326; the PDF does **not** explicitly identify the CRS, so this is
an assumption to confirm. Textual decimal digits vary widely (2021: 0–6
latitude and 0–11 longitude; 2023 and 2024: 1–15 and 1–19). Floating-point
printing does not establish GPS accuracy or measurement precision. No CSV
`position` field is SQL NULL. In 2021 six strings contain a literal `null`
coordinate (0.000090% of rows); in 2023 and 2024 all pairs parse.
The textual digit ranges above include these malformed tokens.

An illustrative coarse box (latitude 41–52, longitude -6–10 degrees) excludes
246 valid 2021 records (0.00370%) and none in 2023 or 2024; this is **not**
the share outside France. Exact shares against commune polygons remain
unmeasured: reading the 2021 contours exceeded the one-minute query limit and
was stopped. Run the resumable commands below; report outside as a share of
valid coordinate pairs and invalid/null shares separately. A polygon test
will also count points in the sea as outside, including possible legitimate
coastal measurement/GPS errors.

## Counts, speeds and measurement times

Gironde uses the existing 2026 union of 534 commune contours in
`data/interim/landgrid/osm_jobs_gironde_2026_boundary.parquet` (EPSG:3035;
see [OSM jobs](osm_jobs.md)). Boundary points count as inside. The pilot has
68,786 measurements in 2021, 392,952 in 2023 and 310,501 in 2024:
**772,239 total**. No 2024-dated rows from the nominal 2023 file fall in
Gironde. These are counts of measurements, not distinct vehicles or trips.

- [Gironde counts by year and limit, above-limit percentage and P15/median/P85](dvvrce/pilot_speed_by_limit.csv).
- [National counts and speeds by file and limit](dvvrce/national_speed_by_limit.csv);
  the 2023 file's 35 next-year rows are retained in its national totals.
- [Gironde counts by hour](dvvrce/pilot_hour.csv) and
  [weekday](dvvrce/pilot_weekday.csv): hour 0–23; weekday 0 is Sunday and
  6 is Saturday. Missing hour/weekday combinations have zero records.

Above-limit percentages use `mesure > limite` divided by all records in the
group, with no speed adjustment. Percentiles use DuckDB `quantile_cont`
(linear interpolation); speeds and limits are km/h. Counts are for the
nominal file years in the national table and actual measurement years in the
Gironde table.

## Matching to 2021 pilot car edges

The three Gironde files are combined and matched to the 2021 pilot network,
including its halo, so the 2023/2024 comparisons also include network-vintage
differences. Input edge geometries are EPSG:3035, not Lambert-93. Both edges
and points are transformed to Lambert-93 (EPSG:2154) for metre distances.
Shapely's STRtree `query_nearest`, as in the Géovélo check, assigns each point
to one nearest car segment; equidistant segments use the lowest sorted
`edge_key`. Reverse directed rows are collapsed by way id and segment index
before matching. No bearing, carriageway, travel direction, speed-limit
agreement or vehicle class filter is possible/applied. A nearby edge is not
proof that it is the observed road.

| Maximum distance | Measurements | Share of all 772,239 |
|---:|---:|---:|
| 10 m | 588,007 | 76.14% |
| 20 m | 671,276 | 86.93% |
| 30 m | 701,274 | 90.81% |

At 20 m, 18,109 distinct physical segments cover 3,879.341 km, summing each
selected segment's **full** ellipsoidal `length_m` once, without clipping at
the department boundary. Parallel/coincident OSM ways remain distinct.
The overall P10–P90 measurement counts per covered segment are
1, 1, 2, 2, 4, 6, 12, 27 and 87 (linear interpolation).
Urban flags are from `car_costs.parquet`; class is OSM `highway`. For every
class and urban flag, the [coverage table](dvvrce/edge_coverage.csv) gives
distinct segment count, metres and all nine measurement-count deciles,
including the median. A few cycleway/footway segments have car access in the
network; they are retained as car edges, not reclassified.

| Highway | Rural km | Urban km |
|---|---:|---:|
| cycleway | 0 | 0.251 |
| footway | 0.331 | 0 |
| living_street | 1.759 | 3.068 |
| motorway | 209.941 | 173.114 |
| motorway_link | 0.707 | 44.176 |
| primary | 506.519 | 196.551 |
| primary_link | 1.201 | 5.115 |
| residential | 116.094 | 236.613 |
| secondary | 739.135 | 216.042 |
| secondary_link | 0.114 | 0.167 |
| service | 151.523 | 110.827 |
| tertiary | 342.458 | 85.920 |
| tertiary_link | 0.465 | 0.274 |
| track | 2.306 | 0.594 |
| trunk | 59.980 | 67.071 |
| trunk_link | 1.002 | 12.989 |
| unclassified | 504.609 | 88.424 |

## Samples

First 20 rows returned by DuckDB for each file:
[2021](dvvrce/sample_2021.csv),
[2023](dvvrce/sample_2023.csv) and
[2024](dvvrce/sample_2024.csv).

## Pending exact France check

The standalone [check script](dvvrce_check.py) also provides `prepare` and
`match` subcommands to reproduce the Gironde selection and combined match:

```powershell
python -m docs.data.dvvrce_check prepare --csv data\raw\dvvrce\2021\opendata-vitesse-2021-01-01-2021-12-31.csv --boundary data\interim\landgrid\osm_jobs_gironde_2026_boundary.parquet --output data\interim\dvvrce\pilot_2021.parquet
python -m docs.data.dvvrce_check prepare --csv data\raw\dvvrce\2023\opendata-vitesses-pratiquees-voitures-radars-2023-01-01-2023-12-31-.csv --boundary data\interim\landgrid\osm_jobs_gironde_2026_boundary.parquet --output data\interim\dvvrce\pilot_2023.parquet
python -m docs.data.dvvrce_check prepare --csv data\raw\dvvrce\2024\opendata-vitesses-pratiquees-voitures-radars-2024-01-01-2024-12-31.csv --boundary data\interim\landgrid\osm_jobs_gironde_2026_boundary.parquet --output data\interim\dvvrce\pilot_2024.parquet
python -m docs.data.dvvrce_check match --pilot data\interim\dvvrce\pilot_2021.parquet data\interim\dvvrce\pilot_2023.parquet data\interim\dvvrce\pilot_2024.parquet --edges data\base\network\2021\pilot\edges.parquet --costs data\base\network\2021\pilot\car_costs.parquet --output data\interim\dvvrce\matching.json --distances 10 20 30 --covered-distance 20
```

The `france` subcommand caches the 2021 commune polygons and checkpoints each CSV
batch under `data/interim`; it checks input fingerprints before resuming,
logs under `logs/`, and writes a dated summary and per-file JSON counts.
Run these three commands in order in the project's `.venv`; they can take
longer than one minute:

```powershell
python -m docs.data.dvvrce_check france --csv data\raw\dvvrce\2021\opendata-vitesse-2021-01-01-2021-12-31.csv --contours data\raw\contours\2021\communes-5m.geojson.gz --boundary-cache data\interim\dvvrce\france_contours.parquet --checkpoint-dir data\interim\dvvrce\france_2021 --batch-size 200000 --log-dir logs
python -m docs.data.dvvrce_check france --csv data\raw\dvvrce\2023\opendata-vitesses-pratiquees-voitures-radars-2023-01-01-2023-12-31-.csv --contours data\raw\contours\2021\communes-5m.geojson.gz --boundary-cache data\interim\dvvrce\france_contours.parquet --checkpoint-dir data\interim\dvvrce\france_2023 --batch-size 200000 --log-dir logs
python -m docs.data.dvvrce_check france --csv data\raw\dvvrce\2024\opendata-vitesses-pratiquees-voitures-radars-2024-01-01-2024-12-31.csv --contours data\raw\contours\2021\communes-5m.geojson.gz --boundary-cache data\interim\dvvrce\france_contours.parquet --checkpoint-dir data\interim\dvvrce\france_2024 --batch-size 200000 --log-dir logs
```
