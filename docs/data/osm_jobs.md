# OSM jobs features: Gironde

## Sources and scope

- France Geofabrik extracts: `osm-2022`, dated 2022-01-01
  (`data/raw/osm/220101/france-220101.osm.pbf`, 4,138,048,011 bytes),
  and `osm-2024`, dated 2024-01-01
  (`data/raw/osm/240101/france-240101.osm.pbf`, 4,499,503,510 bytes).
  They correspond to the 2021 and 2023 stocks respectively; licence ODbL.
- The jobs extracts cover all 2026 EPCIs containing a Gironde commune plus
  the configured 50 km halo. The tables below instead use the 2026 Gironde
  boundary: the union of 534 commune contours. Features intersecting the
  boundary are counted; areas are clipped to it, in EPSG:3035.
- The existing `data/interim/osm/2021/pilot` cache is a transport-network
  extract, not a complete jobs-feature clip. The `mobgrid/osm` extraction
  patterns are reusable, but its filtered nodes and ways cannot provide this
  inventory. No existing 2024 jobs clip was reused.
- The buffered extracts contain 2,847,997 features in 2022 and 2,894,441
  in 2024; these are not Gironde counts. Both have <50 relations with null
  assembled geometry. Assembly uses way members, so this is not proof that
  every multipolygon or nested relation was complete. Candidate selection
  requires a way vertex in the buffered bounding box; an enormous feature
  crossing it without any vertex inside can be missed.

### Geometry collection check (2026-12-09)

The jobs extract itself retains geometry collections. The 2022 and 2024
snapshots contain 32 and 29 collections respectively, all agricultural land
(farmland, meadow or vineyard). Their polygon components total 30,284.48 and
11,836.04 ha respectively, summed over possibly overlapping features in the
jobs extraction area, not Gironde alone. The former agriculture build filtered for polygon and multipolygon geometry
types, excluding those collections. Other jobs polygon consumers used the same
filter; none of these collections was flagged as a building, public feature or
construction site. J4fix extracts polygon components in all four consumers.

The extract stores `geometry_wkb` as a BLOB, with EPSG:3035 coordinates but
no CRS label on that column, rather than the nature files' incorrect CRS84
geometry label. At the time of this check, jobs code and checkpoints were not
changed.

### J4fix rebuild and comparison

Run the following in order, stopping on any failure. First capture the
existing chosen AZ allocations and farm land; the capture refuses an existing
baseline directory, a provisional allocation, or a stale source. Do not
rebuild anything before capturing it. No OSM extraction or download is needed.
The comparison reports merged hectares by land type in Gironde and half the
absolute cell change divided by baseline AZ jobs across the selected EPCIs.
The annual agricultural validation reports give the fitted rates, individuals'
share and both D errors. All products and the baseline remain restricted.

Times below are approximate previous run times, not guarantees: FF premises
34 s/year; farm land 172/195 s; public sites 145/164 s; market 524/260 s;
public 68/67 s; agriculture 70/69 s; outputs 36/55 s (2021/2023 respectively).
Comparison and final allocations may each take these times; choices and the
audit should be short. Changed geometries may alter runtimes.

```text
python -m landgrid.jobs.agriculture_audit --capture --baseline-dir data\interim\landgrid\j4fix_baseline
python -m landgrid.jobs.ff_premises --year 2021
python -m landgrid.jobs.ff_premises --year 2023
python -m landgrid.jobs.agriculture --year 2021
python -m landgrid.jobs.agriculture --year 2023
python -m landgrid.jobs.public_sites --year 2021
python -m landgrid.jobs.public_sites --year 2023
python -m landgrid.jobs.allocate --year 2021 --groups "BE,FZ,GZ,HZ,IZ,JZ-NZ,RZ-UZ" --ignore-choice
python -m landgrid.jobs.allocate --year 2023 --groups "BE,FZ,GZ,HZ,IZ,JZ-NZ,RZ-UZ" --ignore-choice
python -m landgrid.jobs.allocate --choose
python -m landgrid.jobs.allocate --year 2021 --groups "OZ,PZ,QA,QB" --ignore-choice
python -m landgrid.jobs.allocate --year 2023 --groups "OZ,PZ,QA,QB" --ignore-choice
python -m landgrid.jobs.allocate --year 2021 --groups AZ --ignore-choice
python -m landgrid.jobs.allocate --year 2023 --groups AZ --ignore-choice
python -m landgrid.jobs.allocate --choose --groups "OZ,PZ,QA,QB"
python -m landgrid.jobs.allocate --choose --groups AZ
python -m landgrid.jobs.allocate --year 2021 --groups "BE,FZ,GZ,HZ,IZ,JZ-NZ,RZ-UZ"
python -m landgrid.jobs.allocate --year 2023 --groups "BE,FZ,GZ,HZ,IZ,JZ-NZ,RZ-UZ"
python -m landgrid.jobs.allocate --year 2021 --groups "OZ,PZ,QA,QB"
python -m landgrid.jobs.allocate --year 2023 --groups "OZ,PZ,QA,QB"
python -m landgrid.jobs.allocate --year 2021 --groups AZ
python -m landgrid.jobs.allocate --year 2023 --groups AZ
python -m landgrid.jobs.outputs --year 2021
python -m landgrid.jobs.outputs --year 2023
python -m landgrid.jobs.agriculture_audit --baseline-dir data\interim\landgrid\j4fix_baseline --report data\interim\landgrid\jobs_j4fix_comparison.md
```

Changing the consumer signatures also invalidates premises, public-site,
market, public and final-output checkpoints. The two-year choices and their
dependent allocations must therefore be refreshed as shown.

## Public-sector tags and footprints

### Public job-cell keys

`python -m landgrid.jobs.public_sites --year 2021` and `--year 2023` write
`jobs_public_sites_{year}.parquet` and `jobs_public_sites_{year}_report.md`
under `data/interim/landgrid/`. Each cell-commune-group row contains OSM floor
surface (`osm_surface`), uncovered FF surface (`ff_surface`), and site and
premise counts. FF uses the surface and shared-building fallback described in
`fichiers_fonciers.md`. An FF point on a matched OSM public building is
excluded. Intermediate FF points and checkpoints remain restricted.

Use tags precede building tags; a building shared by sites is split equally
among them. A site's commune and cell use its point on surface. For an
unmatched site, the unmultiplied footprint median falls back from the same
type and group to the group, then all public sites in its department. A
department with no usable median is an error. When defaults are needed, the
builder rejects a department not fully covered by the configured extraction
area rather than treating a partial department as complete. This check assumes
the input extract was built with the current pilot area and halo.

### Public-key comparison and allocation

The public comparison uses OSM surface, OSM plus uncovered FF surface, all
FF surface in the group's divisions (all owners), all professional premises,
and individuals. For a positive EPCI-group control, an empty OSM-only key
falls back to the full FF group key; an empty FF group key falls back to OSM.
For OSM plus uncovered FF, if only one component is available, that component
is used and reported as a fallback. If neither public source for the variant
is available, use all professional premises, then individuals. The all-premises
benchmark falls back to individuals; a positive control without individuals
is an error. Fallback allocations contribute to their variant's D.

The bounded pilot key check found that neither year's public variants need
individuals after the public and all-premises keys; it did not check the
individuals benchmark itself. Full comparisons and reports remain to be run.
The following commands are the intended order.
`--ignore-choice` builds comparisons and a provisional OSM-key output; the
choice extends the existing market choice without changing its market entries.
Scores, choices, validation reports and cell allocations remain in interim.
The three chosen 200 m allocation products retain one row per
`cell_id`, `commune`, `epci`, and `sector`, with `jobs`; summing by cell and
sector reproduces the previous product. Each allocation checkpoint records
the choice-file digest and the selected method for each group.
Public and agricultural source builds now fingerprint only consumed settings
and selected source paths, not whole configuration files. Their comparison,
choice and allocation signatures have separate public/AZ scopes. Allocations
fingerprint only their own choice entries and score hashes; changing another
group's entry does not invalidate them. Source/score changes remain errors.
Legacy checkpoints and choices require rebuilding; they are not migrated.

```text
python -m landgrid.jobs.allocate --year 2021 --groups OZ,PZ,QA,QB --ignore-choice
python -m landgrid.jobs.allocate --year 2023 --groups OZ,PZ,QA,QB --ignore-choice
python -m landgrid.jobs.allocate --choose --groups OZ,PZ,QA,QB
python -m landgrid.jobs.allocate --year 2021 --groups OZ,PZ,QA,QB
python -m landgrid.jobs.allocate --year 2023 --groups OZ,PZ,QA,QB
```

The annual validation reports show group and independent NA5:OQ commune D
and median absolute relative error by total-jobs commune size class; zero
census observations are excluded from the relative-error median. They also
show jobs by year, group, variant and fallback level, including the complete
own key; job totals below 50 are suppressed. Source and score signatures
protect the two-year choice. Only the chosen allocation is the final product.

Numeric `building:levels` values, including decimals, multiply footprints.
Comma/semicolon lists and hyphenated ranges use the mean of their values;
`R+n` uses n + 1 and `R` uses 1. Each list or range component and each final
value must be within the configured 1–60 range. Missing, malformed and
out-of-range values are treated as untagged and use one footprint. The report
counts distinct buildings by parsing case and lists untagged raw values by
frequency. Its site-level levels share counts only usable values. The earlier
inventory below reports raw nonempty tags, not parsed levels.

The report suppresses small counts and associated surfaces or shares. It
includes known omitted military sites, not a complete military inventory:
[BA 106](https://www.defense.gouv.fr/air/base-aerienne-106),
[Camp de Souge](https://www.gironde.gouv.fr/layout/set/print/Actualites/Communiques-de-presse/Communiques-de-presse-2023/Octobre-2023/79eme-ceremonie-d-hommage-aux-Fusilles-du-Camp-de-Souge-et-80eme-anniversaire),
and [BA 120](https://www.defense.gouv.fr/sites/default/files/ministere-armees/LPM%2024-30%20--%20GIRONDE.pdf).
The configured 2026 commune codes map them through the selected EPCI
membership; [INSEE](https://www.insee.fr/fr/metadonnees/geographie/commune/33273-martignas-sur-jalle)
and [INSEE](https://www.insee.fr/fr/metadonnees/geographie/commune/33529-la-teste-de-buch)
identify Bordeaux Métropole and the Bassin d'Arcachon Sud respectively.

An amenity or office node is associated with a building polygon that covers
it, including its outline. An amenity or office polygon is associated with
building polygons it covers; a polygon carrying both tags matches itself.
Building-tagged public features use the same matching rule. Unmatched public
amenities are candidates for the section 7.2 default surface, not evidence that
no building exists in reality. A line or other unsupported geometry would be
unmatched; the public features in these two extracts are points or polygons.

`Nodes`, `Ways`, and `Relations` are OSM element types. `With` and `Without`
count tagged features with and without a matched footprint; `Buildings` counts
distinct matched building features, not sites. `Area` sums their clipped
footprints once per tag; `Levels` is the share of those buildings with a
non-empty `building:levels` tag, not a validation that its value is numeric.
Each building is counted once within a tag and in the overall total, but a
building associated with different tags occurs in multiple rows. <50 exactly
topologically equal footprint pairs were found among the matched buildings;
overlapping but unequal polygons and unmapped buildings remain possible.

Counts below 50 are shown as `<50`. `supp.` suppresses levels shares where
either the tagged or untagged building count is below 50. Area is in m².

### 2022

| Tag | Nodes | Ways | Relations | With | Without | Buildings | Area m² | Levels |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `amenity=school` | 412 | 653 | <50 | 872 | 201 | 4,172 | 1,549,310 | 2.2% |
| `amenity=college` | <50 | <50 | <50 | 72 | <50 | 380 | 227,993 | supp. |
| `amenity=university` | <50 | <50 | <50 | <50 | <50 | 426 | 251,560 | 27.0% |
| `amenity=kindergarten` | 51 | <50 | <50 | 76 | <50 | 98 | 44,831 | supp. |
| `amenity=hospital` | <50 | <50 | <50 | <50 | <50 | 970 | 545,183 | supp. |
| `amenity=clinic` | <50 | <50 | <50 | <50 | <50 | <50 | 26,313 | supp. |
| `amenity=townhall` | 251 | 235 | <50 | 482 | <50 | 477 | 191,227 | supp. |
| `amenity=courthouse` | <50 | <50 | <50 | <50 | <50 | <50 | 20,046 | supp. |
| `amenity=police` | 68 | 51 | <50 | 104 | <50 | 149 | 42,850 | supp. |
| `amenity=fire_station` | <50 | 78 | <50 | 76 | <50 | 212 | 83,166 | supp. |
| `amenity=prison` | <50 | <50 | <50 | <50 | <50 | <50 | 14,311 | supp. |
| `amenity=post_office` | 375 | 59 | <50 | 412 | <50 | 408 | 251,433 | supp. |
| `amenity=post_depot` | <50 | <50 | <50 | <50 | <50 | <50 | 10,754 | supp. |
| `amenity=library` | 104 | 55 | <50 | 146 | <50 | 147 | 115,564 | supp. |
| `amenity=research_institute` | <50 | <50 | <50 | <50 | <50 | <50 | 26,897 | supp. |
| `amenity=social_facility` | 171 | 126 | <50 | 282 | <50 | 885 | 500,783 | supp. |
| `amenity=social_centre` | <50 | <50 | <50 | <50 | <50 | <50 | 19,927 | supp. |
| `amenity=community_centre` | 120 | 219 | <50 | 333 | <50 | 390 | 195,302 | supp. |
| `amenity=arts_centre` | <50 | <50 | <50 | 58 | <50 | 60 | 110,909 | supp. |
| `amenity=baby_hatch` | <50 | <50 | <50 | <50 | <50 | <50 | 0 | supp. |
| `amenity=ranger_station` | <50 | <50 | <50 | <50 | <50 | <50 | 0 | supp. |
| `amenity=animal_shelter` | <50 | <50 | <50 | <50 | <50 | <50 | 110 | supp. |
| `building=civic` | <50 | 72 | <50 | 74 | <50 | 74 | 50,211 | supp. |
| `building=college` | <50 | <50 | <50 | <50 | <50 | <50 | 28,693 | supp. |
| `building=fire_station` | <50 | 67 | <50 | 69 | <50 | 69 | 49,524 | supp. |
| `building=government` | <50 | <50 | <50 | <50 | <50 | <50 | 10,374 | supp. |
| `building=hospital` | <50 | <50 | <50 | 55 | <50 | 57 | 172,329 | supp. |
| `building=kindergarten` | <50 | <50 | <50 | <50 | <50 | <50 | 13,641 | supp. |
| `building=museum` | <50 | <50 | <50 | <50 | <50 | <50 | 0 | supp. |
| `building=public` | <50 | 96 | <50 | 103 | <50 | 103 | 99,768 | supp. |
| `building=school` | <50 | 354 | <50 | 371 | <50 | 372 | 361,297 | 13.7% |
| `building=train_station` | <50 | <50 | <50 | <50 | <50 | <50 | 30,297 | supp. |
| `building=university` | <50 | <50 | <50 | <50 | <50 | <50 | 67,642 | supp. |
| `office=government` | 52 | 65 | <50 | 114 | <50 | 243 | 185,875 | supp. |

### 2024

| Tag | Nodes | Ways | Relations | With | Without | Buildings | Area m² | Levels |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `amenity=school` | 410 | 699 | <50 | 923 | 199 | 4,424 | 1,696,878 | 3.5% |
| `amenity=college` | <50 | <50 | <50 | 84 | <50 | 405 | 233,542 | supp. |
| `amenity=university` | <50 | <50 | <50 | <50 | <50 | 437 | 287,471 | 30.7% |
| `amenity=kindergarten` | 67 | <50 | <50 | 94 | <50 | 114 | 56,681 | supp. |
| `amenity=hospital` | <50 | <50 | <50 | <50 | <50 | 947 | 546,530 | supp. |
| `amenity=clinic` | <50 | <50 | <50 | <50 | <50 | <50 | 29,504 | supp. |
| `amenity=townhall` | 315 | 243 | <50 | 553 | <50 | 552 | 209,637 | supp. |
| `amenity=courthouse` | <50 | <50 | <50 | <50 | <50 | <50 | 20,046 | supp. |
| `amenity=police` | 69 | 57 | <50 | 110 | <50 | 155 | 46,596 | supp. |
| `amenity=fire_station` | <50 | 79 | <50 | 77 | <50 | 208 | 92,840 | supp. |
| `amenity=prison` | <50 | <50 | <50 | <50 | <50 | <50 | 22,106 | supp. |
| `amenity=post_office` | 361 | 59 | <50 | 398 | <50 | 395 | 240,557 | supp. |
| `amenity=post_depot` | <50 | <50 | <50 | <50 | <50 | <50 | 36,159 | supp. |
| `amenity=library` | 104 | 61 | <50 | 157 | <50 | 162 | 137,184 | supp. |
| `amenity=research_institute` | <50 | <50 | <50 | <50 | <50 | <50 | 50,073 | supp. |
| `amenity=social_facility` | 182 | 147 | <50 | 311 | <50 | 976 | 534,229 | supp. |
| `amenity=social_centre` | <50 | <50 | <50 | <50 | <50 | <50 | 28,598 | supp. |
| `amenity=community_centre` | 130 | 256 | <50 | 377 | <50 | 435 | 219,766 | supp. |
| `amenity=arts_centre` | <50 | <50 | <50 | 63 | <50 | 65 | 115,565 | supp. |
| `amenity=baby_hatch` | <50 | <50 | <50 | <50 | <50 | <50 | 0 | supp. |
| `amenity=ranger_station` | <50 | <50 | <50 | <50 | <50 | <50 | 0 | supp. |
| `amenity=animal_shelter` | <50 | <50 | <50 | <50 | <50 | <50 | 110 | supp. |
| `building=civic` | <50 | 79 | <50 | 80 | <50 | 80 | 51,276 | supp. |
| `building=college` | <50 | <50 | <50 | <50 | <50 | <50 | 53,960 | supp. |
| `building=fire_station` | <50 | 71 | <50 | 73 | <50 | 73 | 56,675 | supp. |
| `building=government` | <50 | <50 | <50 | <50 | <50 | <50 | 21,441 | supp. |
| `building=hospital` | <50 | 69 | <50 | 79 | <50 | 81 | 186,979 | supp. |
| `building=kindergarten` | <50 | 52 | <50 | 53 | <50 | 53 | 22,696 | supp. |
| `building=museum` | <50 | <50 | <50 | <50 | <50 | <50 | 0 | supp. |
| `building=public` | <50 | 110 | <50 | 136 | <50 | 136 | 119,513 | supp. |
| `building=school` | <50 | 538 | <50 | 562 | <50 | 567 | 558,456 | 16.8% |
| `building=train_station` | <50 | <50 | <50 | <50 | <50 | <50 | 35,828 | supp. |
| `building=university` | <50 | 59 | <50 | 64 | <50 | 64 | 103,731 | supp. |
| `office=government` | 71 | 71 | <50 | 139 | <50 | 270 | 199,334 | supp. |

### Overall coverage and duplicate tagging

Across all public tags, 9,189 distinct matched building features in 2022
cover 4,430,615 m²; 352 have levels, **3.8%**. In 2024, 9,873 cover
4,863,808 m²; 535 have levels, **5.4%**. These include buildings associated
through amenities or offices, not only buildings with an explicit public tag.

| Measure, distinct amenity/office features | 2022 | 2024 |
|---|---:|---:|
| All such features | 3,504 | 3,809 |
| Amenities without a matched footprint | 330 | 342 |
| Offices without a matched footprint | <50 | <50 |
| Nodes on or inside a building | 1,456 | 1,586 |
| Areas also tagged as a building | 937 | 1,024 |
| Areas containing another building feature | 777 | 853 |
| Areas in both preceding categories | <50 | <50 |

The three duplication categories are feature counts, not deduplicated
establishments. An area with both its own building tag and another contained
building appears in both area categories. Site and building association is
geometric, not a resolved one-site employment key.

## Agriculture and construction

### FZ construction comparison

The market `--ignore-choice` comparison now includes threshold individuals,
polygonal OSM construction sites, and the leave-one-EPCI-out fitted
combination alongside the existing FZ candidates. Construction sites use
`building=construction` and `landuse=construction` polygons; lines and
highway/railway tags are excluded. Polygons are clipped and unioned by
selected 2026 commune and 200 m cell. Threshold individuals use the configured
whole-cell threshold before the population is split among communes.

Each added variant uses its own EPCI key, then all professional premises, then
unthresholded individuals. Its validation section reports D by commune size
class for all FZ candidates, jobs by fallback level for each added variant,
and the fitted combination's full coefficients, leave-one-EPCI-out ranges,
and contribution shares. Counts below 50 are suppressed. These details stay
in the restricted annual report under `data/interim/landgrid/`.

Annual score files include the full-precision overall D for all three new
variants. The two-year choice compares them with the existing FZ candidates
and replaces only the FZ entry; all other group choices remain unchanged. If
the fitted combination wins, the final allocation refits its weights on all
selected EPCIs and applies the same own-key, all-premises, individuals fallback.
The commands first refresh both score/report files without changing allocations
or the choice, then rebuild the choice and allocate the market for both years.

```text
python -m landgrid.jobs.allocate --year 2021 --groups "BE,FZ,GZ,HZ,IZ,JZ-NZ,RZ-UZ" --ignore-choice
python -m landgrid.jobs.allocate --year 2023 --groups "BE,FZ,GZ,HZ,IZ,JZ-NZ,RZ-UZ" --ignore-choice
python -m landgrid.jobs.allocate --choose
python -m landgrid.jobs.allocate --year 2021 --groups "BE,FZ,GZ,HZ,IZ,JZ-NZ,RZ-UZ"
python -m landgrid.jobs.allocate --year 2023 --groups "BE,FZ,GZ,HZ,IZ,JZ-NZ,RZ-UZ"
```

### Agricultural-key comparison and allocation

Early farm-land products also contain unrelated communes in the departments
of selected EPCI members. Allocation explicitly restricts these products to
the commune-control membership before fitting, and reports excluded rows
with suppressed counts and a warning. Cross-department members are retained.
New land builds clip only selected members; existing signed land products do
not need rebuilding. Rerun the five commands below after the AZ model change.

The five disjoint farm-land types in `jobs_farm_land_{year}.parquet` are
compared with equal area weights, non-negative jobs-per-hectare weights fitted
to commune AZ jobs, and a non-negative fit using both the five land types in
hectares and commune-level individuals. Individuals come from the origins grid
split among communes as in J2. Both fitted keys use leave-one-EPCI-out fits
for their comparison scores. The restricted annual report gives the full-fit
coefficients, the leave-one-EPCI-out minimum and maximum, and the share of
fitted AZ jobs attributed to individuals for the additional-regressor model.
Farmyards plus farm buildings, FF AZ premises, all premises, and individuals
are also compared. Farmyard and building areas are separately unioned in the
source, then summed; overlaps between the two may therefore be counted twice.
Each variant falls back to all premises, then individuals, and fallbacks count
towards its commune dissimilarity D.

The choice extends the existing market/public choice using the lowest mean D
over the two years. If either fitted key wins, each year's final allocation
uses that year's fit on all EPCI, not the held-out fits. Comparisons, score
files, choice, annual validation reports and cell allocations stay in
`data/interim/landgrid/`. Reports give group and independent NA5:AZ errors,
size-class medians, fallback jobs and EPCI conservation; selected fitted-key
allocations also have a full-fit validation. Score and input signatures guard
the choice. Run these after the annual farm-land, controls, premises and
origins products and market choice are ready:

```text
python -m landgrid.jobs.allocate --year 2021 --groups AZ --ignore-choice
python -m landgrid.jobs.allocate --year 2023 --groups AZ --ignore-choice
python -m landgrid.jobs.allocate --choose --groups AZ
python -m landgrid.jobs.allocate --year 2021 --groups AZ
python -m landgrid.jobs.allocate --year 2023 --groups AZ
```

### Rebuilding legacy public and agricultural checkpoints

Run the following commands in order in the project's activated environment.
Stop at a failed command. These runs may exceed two minutes and are for the
user to run, not automated validation. No download or OSM extraction is needed.
The existing controls, premises, origins and market comparison inputs must
still be current. All detailed products remain under `data/interim/landgrid/`.

The two choice commands print one changed/unchanged message per group and
include those messages in their dated choice summaries under `logs/`. They
compare against the entries in the choice file immediately before replacing
their own groups, leaving other groups untouched. The current baseline is
OZ `all premises`, PZ and QA `osm_ff`, QB `individuals`, and AZ
`fitted_land_individuals`. No rebuilt choices have been run or certified yet.

```text
python -m landgrid.jobs.public_sites --year 2021
python -m landgrid.jobs.public_sites --year 2023
python -m landgrid.jobs.agriculture --year 2021
python -m landgrid.jobs.agriculture --year 2023
python -m landgrid.jobs.allocate --year 2021 --groups "OZ,PZ,QA,QB" --ignore-choice
python -m landgrid.jobs.allocate --year 2023 --groups "OZ,PZ,QA,QB" --ignore-choice
python -m landgrid.jobs.allocate --year 2021 --groups AZ --ignore-choice
python -m landgrid.jobs.allocate --year 2023 --groups AZ --ignore-choice
python -m landgrid.jobs.allocate --choose --groups "OZ,PZ,QA,QB"
python -m landgrid.jobs.allocate --choose --groups AZ
python -m landgrid.jobs.allocate --year 2021 --groups "BE,FZ,GZ,HZ,IZ,JZ-NZ,RZ-UZ"
python -m landgrid.jobs.allocate --year 2023 --groups "BE,FZ,GZ,HZ,IZ,JZ-NZ,RZ-UZ"
python -m landgrid.jobs.allocate --year 2021 --groups "OZ,PZ,QA,QB"
python -m landgrid.jobs.allocate --year 2023 --groups "OZ,PZ,QA,QB"
python -m landgrid.jobs.allocate --year 2021 --groups AZ
python -m landgrid.jobs.allocate --year 2023 --groups AZ
```

Forestry (division 02) and oyster farming (division 03) lack dedicated keys.
The [Val de l'Eyre](https://www.valdeleyre.fr/le-val-de-leyre/la-cdc/le-territoire/)
is a forested EPCI in the Landes de Gascogne; the Arcachon basin includes
Bassin d'Arcachon Nord (COBAN) and Bassin d'Arcachon Sud (COBAS). The
farm-land source does not measure forest or coastline, so it cannot establish
which EPCI has the most forest or coast. A suitable independent spatial
source is needed for those rankings.

### Source inventory

Feature counts and summed areas by tag are below. Areas are clipped to the
boundary; overlapping features and relation/member duplication are not removed,
so these are mapped areas, not necessarily distinct hectares. Agricultural
land-use nodes are not retained by the extractor; such points contribute no
area. `highway=construction` and `railway=construction` often describe lines;
their areas are not road or railway worksite footprints. The extractor treats
closed ways as polygons, so a nonzero highway area need not be a mapped site.

| Tag | 2022 features | 2022 m² | 2024 features | 2024 m² |
|---|---:|---:|---:|---:|
| `landuse=farmland` | 857 | 722,500,449 | 930 | 736,459,373 |
| `landuse=vineyard` | 6,912 | 1,641,138,316 | 13,898 | 1,399,150,757 |
| `landuse=orchard` | 86 | 11,599,368 | 221 | 11,788,549 |
| `landuse=meadow` | 2,269 | 632,176,338 | 2,496 | 622,544,214 |
| `landuse=farmyard` | 188 | 1,953,759 | 258 | 3,099,290 |
| `landuse=greenhouse_horticulture` | <50 | 266,828 | <50 | 276,912 |
| `landuse=plant_nursery` | <50 | 99,806 | <50 | 99,846 |
| `building=farm_auxiliary` | <50 | 15,473 | 78 | 30,019 |
| `building=barn` | <50 | 5,474 | <50 | 9,411 |
| `building=greenhouse` | 148 | 309,329 | 172 | 359,459 |
| `building=construction` | 91 | 235,920 | 105 | 106,712 |
| `highway=construction` | 118 | 13,790 | 178 | 13,201 |
| `landuse=construction` | 528 | 4,260,416 | 548 | 4,635,886 |
| `railway=construction` | <50 | 0 | <50 | 0 |

Agricultural land use is an approved section 7.2 exception pending a spec
update. Construction mapping is date-sensitive. These inventory areas are
not a calibrated jobs allocation.

### Final grid outputs and validation

After rebuilding the current public/AZ choices and all six annual allocations,
run the final section 7.6 products:

```text
python -m landgrid.jobs.outputs --year 2021
python -m landgrid.jobs.outputs --year 2023
```

Each command writes the 200 m and nested 1 km jobs tables plus
`jobs_{year}_validation.md` under `data/interim/landgrid/`. It refuses stale
allocation checkpoints or choice provenance, checks every EPCI-by-group
allocation against its controls, and checks both grid totals. The report
compares selected jobs with the commune total and independent NA5 controls,
gives the choice-file key, mean D, runner-up and margin for each group, and
compares all-premises and individuals benchmarks against the EPCI total of all
12 groups at once. Counts below 50 are suppressed. These are real-data runs
and may exceed two minutes; run them locally after the upstream products are
current.
