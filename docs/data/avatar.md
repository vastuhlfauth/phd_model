# AVATAR traffic counting points

- **Source:** [Cerema AVATAR](https://avatar.cerema.fr/), [API documentation](https://avatar.cerema.fr/api/doc),
  [data dictionary](https://avatar.cerema.fr/api/static/doc/mpd.html), and
  [catalogue](https://www.data.gouv.fr/datasets/avatar-plate-forme-publique-des-donnees-de-trafic-des-gestionnaires-routiers).
- **Vintage:** live catalogue queried 2026-12-04; sample 24–28 March 2025.
- **Local path:** `data/raw/avatar/sample/`.
- **File:** `gironde_2025-03-24_2025-03-28.csv`, 567,845 bytes,
  8,400 rows; no archives. It contains corrected, not raw, observations.
- **CRS:** AVATAR's `punctual_position` is WKT in EPSG:4326 according to its
  data dictionary. Pilot edge geometry is EPSG:3035.
- **Keys and joins:** AVATAR `count_point_id` joins the measurement to
  `countpoints.id`; `count_point_name` is the operator's name, not the
  AVATAR numeric ID. See the RRN check below.

## Access and licence

The public API serves corrected `fixed_measures` and station metadata
anonymously, at a documented limit of five requests per minute. Its
`raw_measures` endpoints require authentication. For raw data, create a
Cerema Orion account and **request AVATAR rights for the relevant
operator/data**; an account alone does not guarantee access. Do not send a
token in a command line or commit it. The public corrected series can
contain reconstructed values, flagged in the download.

The AVATAR catalogue says **licence not specified**. Neither DIR Atlantique
nor Bordeaux Métropole has a `terms_of_use_url` in the operator API.
[Bordeaux Métropole's separate traffic-counter dataset](https://www.data.gouv.fr/datasets/compteur-de-trafic-1)
states Licence Ouverte / Open Licence, but this does not establish a licence
for its AVATAR feed. DIR Atlantique's AVATAR-feed licence was not stated in
the checked operator metadata.

On 7 December 2026, the AVATAR team (Cerema) answered by email that the data
collected on AVATAR are public and can be reused for publication; the
licences are being clarified. Raw operator data are not public and cannot be
provided. AVATAR holds no history earlier than what it serves. Reconstructed
values are identified by the `*_predicted` flags (and `perc_*_predicted` in
aggregates) and qualified by the `*_confidence` codes. Cerema suggested a
contact who runs a traffic observatory covering the territory, for
complementary series.

## Station series for peak factors (section 12)

`python -m mobgrid.osm.avatar` (settings in `config/network.yaml`, section
`avatar`) downloads, cleans and matches the six-minute public corrected
series of DIR Atlantique's count points in the pilot, for 1 November 2023 to
31 October 2024; its report is
[step06_avatar_stations.md](step06_avatar_stations.md).

P2 is implemented and resumable by `calendar`, `references`, `factors`,
`sensitivity`, `report` and `all`. Settings are in `config/network.yaml`,
subsection `avatar.peak_factors`. Real P1 outputs and calendar caches were not
present in this session, so the generated report and figure remain pending.

- **Stations.** `GET /operator/6?include_count_points=true`, cached in
  `data/raw/avatar/countpoints/operator_6.json`; points covered by the Gironde
  boundary go to `data/interim/avatar/stations.parquet`.
- **Counted direction.** Each point carries the BD TOPO road link that
  supports it (`meas_roadlink`, with its geometry and nature, e.g.
  "Bretelle" for slip roads) and `meas_roadlink_way`: 1 when the counted
  direction follows the link's digitised direction, -1 when it is opposite.
  The point's `linear_section` (about 300 m) also follows the counted
  direction in the points checked; it serves as a fallback when the way is
  missing. `op_direction` ("Sens 1"/"Sens 2") and `op_destination` ("Vers
  A10") are operator labels.
- **Download.** `GET /fixed_measures/download`, 40 points and one calendar
  month per request (about 300,000 rows, below the 1,000,000-row limit of the
  CSV endpoint), at most five requests per minute. Files go to
  `data/raw/avatar/fixed_measures/<month>/`, each with a JSON sidecar of its
  query, rows, size and SHA-256; complete files are skipped on rerun. The
  `start_time` and `end_time` parameters are local times, both inclusive.
- **Quality codes** ([AVATAR](https://avatar.cerema.fr/documentation/module-ia#qualite)).
  Original values are graded by their deviation from AVATAR's forecast: A
  below 5% of the sample maximum, B 5-10%, C 10-25%, D above 25%
  ("évènement exceptionnel suspecté"). Values missing or filtered are
  reconstructed and coded E (absent), F (zero), G (constant), H (excessive)
  or I (low cumulative confidence). Only A-D values with `*_predicted` = 0
  count as measurements; D is kept, since congestion itself departs from the
  forecast.
- **Cleaning.** `data/interim/avatar/measures.parquet`: one row per point and
  six-minute interval, UTC and local start times, UTC offset, flows, speed,
  flags, and `speed_usable`/`flow_usable`. Speeds above 200 km/h or at or
  below 0 are unusable. Duplicates across files are kept once.
- **Matching.** `data/interim/avatar/station_edges.parquet`: the nearest
  directed pilot car edge of class motorway, trunk, primary or their links
  within 30 m whose local bearing is within 45 degrees of the counted
  direction; slip-road points prefer link classes. Primary is needed because
  OSM maps the A631 in Bordeaux as primary. Points without a counted
  direction take the carriageway they lie on (nearest edge within 5 m, the
  other direction at least twice as far): AVATAR places each point on its
  carriageway, as the points with a direction confirm (253 of 260). Points
  whose counted carriageway is far while the other is near, or two points of
  one station with different destinations on the same edge, are flagged. The
  edge's limit and cruising speed come from the current car costs (edge time
  minus control delays).

## Operators and Gironde inventory

National N2a item 4 is implemented separately by
`python -m mobgrid.osm.national_avatar download`; see
[national peak model](step12_avatar_peak_model_national.md). It discovers all
operators through the public `/operators` catalogue with `limit=0` and
`include_count_points=true`, retaining one resumable snapshot. The pilot CLI,
operator and output paths are unchanged. National matching uses unique point
ownership and each owner's halo; school calendars are local to each zone.

Of the public points returned by `countpoints/?limit=0`, those inside the
2018 simplified [Nouvelle-Aquitaine region outline](https://raw.githubusercontent.com/gregoiredavid/france-geojson/master/regions/nouvelle-aquitaine/region-nouvelle-aquitaine.geojson)
belong to DIR Atlantique (405 points) and Bordeaux Métropole (492).
All 9,787 catalogue points had a position. This is a point-based inventory,
not proof that no other operator serves the region; the regional outline is
simplified and from 2018.

The 2026 Gironde union of 534 communes, including its boundary, contains 291
DIR Atlantique and 492 Bordeaux Métropole **counting points**. A physical
station may have multiple directions or channels. [All 783 points](avatar/gironde_points.csv)
and [counts by operator and operator road name](avatar/gironde_roads.csv) are
provided; an empty road name is unknown, not a road category. The 182
unnamed Bordeaux points are retained. The API returns some names with
replacement characters; they are not silently repaired.

Variable counts are an observation window, **not an inventory of hardware
capability**. For 09:00–09:59 local on 24 March 2025, the public corrected
series contains:

| Operator | Points | Flow present | Occupancy present | Speed present |
|---|---:|---:|---:|---:|
| DIR Atlantique | 291 | 290 | 0 | 154 |
| Bordeaux Métropole | 492 | 412 | 0 | 0 |

The 154 DIR points with speed comprise A630 90, N230 26, A63 17, A62 14,
A631 3, N89 3 and A660 1. Of these, 145 have at least one
`speed_predicted=0` value and 10 have at least one `speed_predicted=1` value;
these sets overlap. Missing in this hour does not prove a point never
measures a variable. Bordeaux's separate catalogue describes five-minute
loop counts and SIREDO speed stations, but says SIREDO is not available in
real time through that open-data service; this does not establish its
coverage in AVATAR.

In the current catalogue, the 291 DIR points reference 156 six-minute
real-time sources and 135 hourly sources; Bordeaux points reference a
five-minute source. Source resolution can change through history. DIR
Atlantique also describes its native six-minute data in its
[2023 publication](https://www.dir.atlantique.developpement-durable.gouv.fr/trafic-moyen-journalier-annuel-2023-a1261.html).
For 152 of the 156 current six-minute DIR points, corrected speed exists at
2023-10-25 00:00 Europe/Paris (142 not predicted, 10 predicted). Source
metadata for most switches to six-minute service at that instant; it is not
itself proof of the first speed observation. The complete start of speed
history for **every** station is not established.

For the seven sampled points specifically, a public query found no
non-null speed from 2020-01-01 through 2023-10-24 23:59:59 local; all seven
have a corrected speed at 2023-10-25 00:00. Data before 2020 were not checked.
Their hourly historical flow starts at least as early as 2020-01-01 for five
and 2021-04-17 for the other two, within that same bounded query. These
are first returned records in the tested window, not proven absolute starts.

## Columns: sample CSV

Types are DuckDB inference from this file. The CSV is UTF-8, semicolon
separated; blank values are null.

| Column | Type | Unit | Meaning | Example |
|---|---|---|---|---|
| `count_point_id` | BIGINT | — | AVATAR point key | 3524 |
| `count_point_name` | VARCHAR | — | Operator point name | MB333.R3 |
| `measure_datetime` | TIMESTAMPTZ | date/time | Start of interval, with local offset | 2025-03-24T00:00:00+01:00 |
| `flow[veh/h]` | BIGINT | vehicles/hour | Corrected total flow rate | 1300 |
| `flow_trucks[veh/h]` | BIGINT | vehicles/hour | Corrected heavy-vehicle flow rate | 32 |
| `occupancy[%]` | VARCHAR | % | Occupancy; all sample values blank, so type not inferred numerically | blank |
| `speed[km/h]` | DOUBLE | km/h | Corrected speed | 124.0 |
| `flow_confidence` | VARCHAR | — | Flow quality code | D |
| `flow_predicted` | BIGINT | — | Flow reconstruction flag | 0 |
| `flow_trucks_confidence` | VARCHAR | — | Heavy-vehicle flow quality code | A |
| `flow_trucks_predicted` | BIGINT | — | Heavy-vehicle flow reconstruction flag | 0 |
| `occupancy_confidence` | VARCHAR | — | Occupancy quality code | blank |
| `occupancy_predicted` | VARCHAR | — | Occupancy reconstruction flag; all blank | blank |
| `speed_confidence` | VARCHAR | — | Speed quality code | C |
| `speed_predicted` | BIGINT | — | Speed reconstruction flag | 0 |

## Weekday sample and quality

The sample is Monday 24 through Friday 28 March 2025, Europe/Paris,
outside zone A holidays ([winter](https://www.info.gouv.fr/actualite/les-dates-des-vacances-scolaires-dhiver-2025)
and [spring](https://www.info.gouv.fr/actualite/les-dates-des-vacances-scolaires-de-printemps-2025)).
It uses the six-minute public corrected series for five A630 points and
one each on A62 and A63. [First 20 rows](avatar/sample_20.csv).

There are 1,200 expected six-minute intervals per point, 8,400 total. All
8,400 interval timestamps and speed values are present: **0% missing
corrected intervals and 0% missing corrected speeds**. Nine speed values
(0.107%) are flagged predicted; this is not a measurement of raw missingness.
Occupancy is blank in every row, and flow is present in every row. Do not
treat corrected values as unmodified sensor observations.

[Hourly medians](avatar/sample_hourly_medians.csv) are per point and local
hour, over all 50 six-minute values in that hour across the five weekdays,
using DuckDB `median` and including flagged predictions. They are not medians
of daily hourly averages and are not flow-weighted.

## Reference and network checks

The local `rrn-stations` file has 20 header fields but every one of its
1,372 data rows has 19 fields; in the inspected rows the extra header is
`code_insee_commune`. Only the first field is used here. Exact,
case-sensitive `count_point_name = code_pme` matches all seven sampled
points, 154 of the 291 DIR points and none of the 492 Bordeaux points. The
AVATAR numeric ID is not the RRN key; name matches are not proof of
identical geometry or direction.

Distances below use the nearest 2021 pilot **car-accessible** OSM edge with
`highway` exactly `motorway` or `trunk` (not link classes), including the
pilot halo. Both geometries are transformed to EPSG:2154 before Euclidean
distance. No road-name or direction constraint is applied; proximity alone
is not a validated road join.

| AVATAR id | Name | Road | Nearest edge key | Class | Distance m |
|---:|---|---|---|---|---:|
| 3524 | MB333.R3 | A62 | 5181895:0:car:f | motorway | 0.20 |
| 3540 | MB333.C1 | A63 | 283527232:0:car:f | motorway | 0.09 |
| 3696 | MB333.G2 | A630 | 488281583:0:car:f | motorway | 2.31 |
| 3697 | MB333.G1 | A630 | 385158739:0:car:f | motorway | 2.47 |
| 3698 | MB333.G3 | A630 | 183842358:0:car:f | motorway | 0.34 |
| 3699 | MB333.H2 | A630 | 22938796:0:car:f | motorway | 0.52 |
| 3700 | MB333.H1 | A630 | 234352713:2:car:f | motorway | 0.78 |
