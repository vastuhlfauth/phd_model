# Overture places

- **Source:** Overture Maps Foundation, release `2026-09-23.1`,
  `s3://overturemaps-us-west-2/release/2026-09-23.1/theme=places/type=place/*`;
  per-record source licences are in `sources`. See `config/sources.yaml`.
- **Local file:** `data/raw/overture/2026-09-23.1/overture-places.parquet`;
  1,459,547,233 bytes, 8,572,658 rows, 70 row groups. This is a local
  bounding-box extract, not the global release.
- **Geometry:** GeoParquet 1.0 metadata: WKB `Point`; no explicit `crs`
  member, so the GeoParquet default is OGC:CRS84 (longitude, latitude).
  DuckDB reports `GEOMETRY('OGC:CRS84')`. The metadata bbox is
  `[-5.5, 40.39999874, 10.00000146, 51.6000059]`.
- **Keys and joins:** `id` is the Overture place identifier. Spatially join
  point geometry to commune contours after transforming CRS if necessary;
  neither postcode nor locality is a commune code.

## Columns

| Column | DuckDB type | Unit / meaning |
|---|---|---|
| `id` | `VARCHAR` | Place identifier |
| `geometry` | `GEOMETRY('OGC:CRS84')` | Point, longitude/latitude |
| `confidence` | `DOUBLE` | Confidence score, 0–1 |
| `websites`, `emails`, `socials`, `phones` | `VARCHAR[]` | Contact links/values |
| `brand` | `STRUCT` | `wikidata` and nested `names` |
| `addresses` | `STRUCT[]` | `freeform`, `locality`, `postcode`, `region`, `country` |
| `names` | `STRUCT` | `primary`, `common` map, and `rules` array |
| `sources` | `STRUCT[]` | `property`, `dataset`, `license`, `record_id`, `update_time`, `confidence`, `between`, `provider`, `resource`, `version` |
| `operating_status` | `VARCHAR` | Status such as `open` or `permanently_closed`; nullable |
| `basic_category` | `VARCHAR` | Basic category; not necessarily top-level |
| `taxonomy` | `STRUCT` | `primary`, `hierarchy` string array, `alternates` string array |
| `version` | `INTEGER` | Feature version |
| `bbox` | `STRUCT` | `xmin`, `xmax`, `ymin`, `ymax`, all `DOUBLE` |
| `theme`, `type` | `VARCHAR` | `places`, `place` throughout this file |

`names.rules` is an array of structs with `variant`, `language`,
`perspectives` (`mode`, `countries`), `value`, `between`, and `side`.
`brand.names` has the same structure as `names`. For example, a place can
have `basic_category = 'b2b_service'` and taxonomy hierarchy
`['services_and_business', 'b2b_service', 'b2b_agriculture_service',
'livestock_breeder']`; hierarchy element 1 is the top-level category.

## Gironde: top categories and confidence

The 2026 Gironde boundary is the union of 534 commune contours in
`data/raw/contours/2026/communes-5m.geojson.gz`. A bbox prefilter followed
by point-in-polygon `covers` (including boundaries) finds 62,540 places.
No operating-status or confidence filter is applied.

| Top-level `taxonomy.hierarchy[1]` | Places |
|---|---:|
| `services_and_business` | 16,925 |
| `shopping` | 10,894 |
| `food_and_drink` | 9,417 |
| `lifestyle_services` | 4,490 |
| `sports_and_recreation` | 3,255 |
| `travel_and_transportation` | 3,205 |
| `health_care` | 3,108 |
| `community_and_government` | 2,758 |
| `lodging` | 2,194 |
| `education` | 2,151 |
| `arts_and_entertainment` | 1,414 |
| null or empty hierarchy | 1,196 |
| `cultural_and_historic` | 1,069 |
| `geographic_entities` | 464 |

There are only 13 non-null top-level categories, so all are shown.

| Confidence band | Places |
|---|---:|
| [0, 0.5) | 14,616 |
| [0.5, 0.75) | 11,669 |
| [0.75, 0.9) | 18,503 |
| [0.9, 1] | 17,752 |

## Quirks

- Across the extract, `geometry` and `confidence` have no nulls;
  `basic_category` is null for 231,180 rows. `operating_status` is null for
  6,420,360, `open` for 2,007,847 and `permanently_closed` for 144,451.
  Null status must not silently be treated as open.
- The repository does not contain the category-to-NACE mapping from the
  Monte Carlo study mentioned in section 7.2. The tracked
  `packages/landgrid/jobs/overture_poi.py` is a placeholder, and the legacy
  employment-comparison directory cited in section 14 is not present.
  No mapping has been invented.

## Sample

The category/hierarchy example above illustrates the nested fields. A sample
confidence value is `0.774997889995575`; a sample source dataset is `meta`.
