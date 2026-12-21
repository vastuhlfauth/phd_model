# 7. Opportunities: jobs, services, nature, social

## 7.1 One rule for every layer: control totals times allocation keys

For a cell c, a sector or type k, a year t and a scenario s, the opportunity count is the control total of the cell's zone Z multiplied by the cell's share of the allocation key within that zone:

```text
O(c,k,t,s) = T(Z(c),k,t,s) × w(c,k,t,s) / Σ_{c' in Z} w(c',k,t,s)
```

Macro-economic dynamics enter through the totals T (for example sector growth by EPCI); local changes enter through the keys w (new premises, a business park, a new hospital). Opportunities are stored at 200 m and aggregated to 1 km. The `landgrid` module is independent of the networks: a macro scenario reruns only these tables, in seconds to minutes.

**One destination grid with flags.** Every 200 m cell, and every 1 km cell, carries one flag per opportunity type: jobs, each service group, each nature class, social, PT stop classes. A cell can hold jobs, services, both or none; it is a destination if any flag is set, and each search reaches it once whatever the number of types (section 10).

**How each type is measured** (section 10.2):

| Type | Measure | Stored per origin and mode |
|---|---|---|
| Jobs (total and by sector) | Radiative accessibility; time, distance and monetary cost of each O-D pair, for the distribution model and modal shares | Opportunity curves; O-D table |
| Social (population) | Radiative accessibility, calibrated on surveys; time, distance and monetary cost of each O-D pair | Opportunity curves; O-D table |
| Services (BPE groups of section 7.3) | First one, or first k, in reach; time to reach all types of a set | Time and distance of the k nearest |
| Nature (each class) | First one in reach | Same |
| PT stops (for walk and car) | First one in reach, by class of stop | Same |

## 7.2 Jobs

- **Control totals** (decision of 2 December 2026): jobs at place of work from the census (INSEE, `TD_EMP2` for 2021, the Melodi table `DS_RP_TD_EMPLOI_LT_EMPFORMACTIVITY_COMP_2023` for 2023), by 2026 EPCI and 12 groups of NA38: AZ; BE; FZ; GZ; HZ; IZ; JZ to NZ; OZ; PZ; QA; QB; RZ to UZ. The groups separate administration, education, health and social work, whose keys differ; NA5 serves for validation. An EPCI includes all its member communes, also those outside the département. Jobs are downscaled from EPCI to 200 m and validated by commune with the same source: the same data at two scales. The error is reported as the dissimilarity D, the share of jobs placed in the wrong commune, by commune size: below 500 jobs, census values by group are mostly sampling noise (70% are zero in communes under 50 jobs).
- **Years:** 2021 with the Fichiers fonciers 2022 and OSM of 1 January 2022; 2023 with the Fichiers fonciers 2024 and OSM of 1 January 2024.
- **Fichiers fonciers premises** (`dteloc` = '4'). The group comes from the two-digit division of `cconac` (NAF); the weight is `sprincp`, else `slocal`, else `stoth`.
    - A premises with no surface takes the footprint of the OSM building at its point, or of the nearest within 20 m, shared among the premises in it. In Gironde in 2022, 9,076 premises had no surface, including 2,410 of the 5,696 coded industry (establishments valued without surfaces); 663 industry premises keep none.
    - 44% of premises have no `cconac`. They are assigned to the groups in proportion to P(group | `typeact`) among the coded premises of the EPCI (of the département below 30 premises). They are kept: leaving out those of the vacancy test (`cconlc` = 'CB', private owner, no `cconac`) made every group worse, so they hold jobs.
- **OSM public sites.** Each tag goes to the group where the census counts its jobs:
    - OZ: `amenity` = `townhall`, `courthouse`, `police`, `fire_station`, `prison`, `ranger_station`; `office=government`; `building` = `government`, `civic`, `public`, `fire_station`.
    - PZ: `amenity` = `school`, `college`, `university`, and `kindergarten` with `school:FR` = `maternelle`; the matching `building` values.
    - QA: `amenity` = `hospital`, `clinic`; `building=hospital`.
    - QB: `amenity` = `social_facility`, `social_centre`, `baby_hatch`, and the other `kindergarten` (crèches).
    - Left out: post offices and train stations (HZ), libraries, arts centres and museums (RZ to UZ) and research institutes (JZ to NZ), which the census counts in market groups; community centres and animal shelters, with few jobs; `landuse=education` and `institutional`, to avoid counting a site twice.
    - A site's surface is the footprint of its buildings, each counted once, × `building:levels` where tagged (4 to 5% of public buildings; a list or range takes its mean, `R+n` counts n + 1, other values count as untagged). Use tags (`amenity`, `office`) decide over `building`; a building shared by sites of different groups is split equally. A site with no footprint takes the median footprint of its type in the département, else of its group, else of all public sites.
- **Farm land** from OSM, merged so that overlaps count once, the more specific type winning: horticulture (`greenhouse_horticulture`, `plant_nursery`, `building=greenhouse`), orchard, vineyard, farmland, meadow. Before merging, OSM mapped 1,641 km² of vineyards in Gironde in 2022, 1,454 km² after (about 1,100 km² in reality). Relations whose assembly also yields stray lines count by their polygon parts; before this fix of 10 December 2026, 131 km² of vineyards were left out in 2022 and 48 km² in 2024.
- **Construction:** individuals in cells above 200 inhabitants, and OSM construction sites (`building` or `landuse` = `construction`; lines left out), are tested as keys.
- **Choice of key** (decision of 2 December 2026). Each group keeps the candidate with the lowest D averaged over 2021 and 2023: the premises keys above, with and without OSM footprints; all premises; OSM public sites, alone or with the premises of the group's divisions that they do not cover; the premises of those divisions alone; fitted combinations; individuals. A fitted combination is a non-negative fit of commune jobs on commune areas, surfaces and individuals, scored with leave-one-EPCI-out weights and applied to cells with the weights of all EPCI. A key that is empty in an EPCI falls back to the other public source (public groups), then to all premises, then to individuals. The choice, with every score, is in `jobs_market_key_choice.json`. Gironde:

  | Group | Key kept | Mean D | Runner-up |
  |---|---|---:|---|
  | AZ | fitted: vineyard 0.159 jobs per hectare, farmland 0.019, meadow 0.004, and 0.003 per individual (16% of jobs), 2021 fit; in 2023 vineyard 0.168, farmland 0.022, meadow 0 | 27.9% | individuals, 34.4% |
  | BE | all premises, with footprints | 24.9% | premises by `typeact`, with footprints, 27.3% |
  | FZ | fitted: individuals (67% of jobs) and all premises (30%) | 17.7% | all premises, 18.5% |
  | GZ | all premises | 12.7% | premises by `typeact`, 12.9% |
  | HZ | all premises, with footprints | 18.9% | all premises, 19.8% |
  | IZ | premises by `typeact`, with footprints | 19.6% | premises by `typeact`, 19.7% |
  | JZ to NZ | premises by `typeact` | 13.8% | the same with footprints, 14.0% |
  | RZ to UZ | premises by `typeact` | 14.5% | the same with footprints, 14.6% |
  | OZ | all premises | 21.8% | OSM sites and premises, 22.3% |
  | PZ | OSM sites and premises of division 85 | 17.7% | OSM sites, 18.8% |
  | QA | OSM sites and premises of division 86 | 11.9% | premises of division 86, 19.7% |
  | QB | individuals | 20.7% | OSM sites and premises, 20.9% |

  Margins under 0.5 points are within the noise of the census by commune; the choice is rerun for each new territory, and is made once for metropolitan France in the national run (below). The keys of section 7.2 as first written did worse: premises with a `cconac` only (D 15 to 33% by group), OSM construction sites (41%), individuals above 200 inhabitants (36%), Fichiers fonciers agricultural premises (64%).
- **Result:** all jobs by commune, D 10.1% in 2021 and 9.9% in 2023, against 14.5% and 13.7% when all premises allocate all jobs at once, and 20.8% and 20.1% for individuals. By commune size in 2021: 7.4% from 5,000 jobs, 14.8% from 500 to 4,999, 18.8% from 50 to 499.
- **Known gaps:** military sites (air bases of Mérignac and Cazaux, Camp de Souge) are not extracted, so their jobs go to the other administration keys of their EPCI; forestry (division 02, the pine forest of southern Gironde) and oyster farming (03, Arcachon basin) are in AZ without a key of their own.
- **National run** (decisions of 19 to 21 December 2026). The steps above, defined on Gironde, are run once for metropolitan France:
    - **One choice of key.** Each département exports the candidate keys and observed jobs of its own communes, each commune counted once. The candidates are scored over all metropolitan EPCIs with the D and the averaging above; fitted combinations are fitted on all EPCIs, with leave-one-EPCI-out weights for the scores, and the weights of all EPCIs are applied to cells. The choice, with every score and weight, is reported next to Gironde's in `docs/data/jobs_national_choice.md`.
    - **Each EPCI allocated once.** For each EPCI and group, the total is allocated to its communes by the chosen key, with the EPCI-level fallbacks above; each département then allocates its communes' targets to cells by the same key, normalised within the commune. This equals allocating the EPCI total directly to cells, and an EPCI spanning several départements loses or duplicates no job. Census values by commune serve only to compute D, never as targets.
    - **Commune codes.** Census, Fichiers fonciers and residence codes are mapped to the 2026 communes through the COG passage tables and the 2026 events; the arrondissements of Paris, Lyon and Marseille go to their commune. A commune split after the census within one EPCI stays one control unit, its pre-split extent; split across EPCIs, it shares the old commune's jobs by the group's key.
    - **Border.** The OSM extract includes a strip of the neighbouring countries. Public sites outside every French commune are kept within 100 m, the commune outlines being simplified, and dropped beyond; Fichiers fonciers footprint matches are screened the same way, and farm and construction polygons are clipped to French communes. Sites abroad therefore take no French jobs; jobs abroad come from Eurostat (below). The median footprints of public sites are computed once per year from all national features of each département, not from one département's halo.
    - **Cells without a residence record.** A populated 200 m cell with no residence record goes to the commune holding its centre (interior first, then the lowest code), else to the commune holding most of the cell, else to the nearest commune within 200 m.
- **Comparison method: Overture POIs** mapped to NACE, as in the existing Monte Carlo study: deferred until its category mapping is in the repository.
- **Not used:** population-in-reach scaling (possibly later); Sirene (multi-site firms booking staff at one establishment, registered offices, coarse size bands); Flores (replaced by EMP).
- **Abroad:** NUTS3 totals (Eurostat `nama_10r_3empers`) allocated with the Overture method.
- **Dynamics:** economic planning scenarios (continued metropolisation, decentralisation) defined as trajectories of totals by EPCI and sector, to be provided; keys change with new premises between millésimes and with scenario projects.

## 7.3 Services

- **Source:** BPE 2021 (baseline) and BPE 2025 for the 2023 state (equipment at 1 January 2025, a proxy two years later), geolocated per equipment (`docs/data/bpe.md`).
- **Location.** Equipment located within 500 m keeps its coordinates. Equipment located at 500 m or worse (2025 `TR_DIST_PRECISION` of 500 m or more, mostly placed at random in its commune; 2021 `QUALITE_XY` "Mauvaise") or without coordinates is placed in the most populated 200 m cell of its commune, from the origins of the same state; outside the area of the origin grids, in the cell holding the commune's point on surface. Among the selected types in Gironde this concerns 498 imprecise and 259 unlocated equipment in 2025, and 602 imprecise in 2021. Services in the 50 km halo of the pilot are kept, so that cells near the border find their nearest services beyond it. In BPE 2025, equipment with coordinates but no stated precision (`_Z`, `_U`) keeps its coordinates: these are mostly sports equipment, located by the Ministry of Sports' census (1,400 in the pilot area). Equipment belongs to an area by its final point; relocated equipment that lands beyond the halo is dropped, as are 2021 records whose commune code no longer exists: 101 records in 2021, three of them for the commune code, and 110 in 2023; the others come from communes astride the halo boundary. INSEE revised the nomenclature in 2023, so each group below is defined in both nomenclatures, from INSEE's lists of equipment types for 2021 and 2025.
- **Measure:** set per group: the nearest, the k nearest, or the time needed to reach every type of a set. Two more destinations than required are kept to handle closures (section 11).

Groups retained:

| Group | Measure | BPE 2021 codes | BPE 2025 codes (2023 nomenclature) |
|---|---|---|---|
| Primary school | Nearest | C1: C101, C102, C104, C105 | C1: C107, C108, C109 |
| Lower secondary | Nearest | C201 | Same |
| Upper secondary | Nearest | C301 general and technological, C302 vocational, C303 agricultural | Same |
| University | Nearest | C5: C501 to C505, C509 | Same |
| Childcare | Nearest | D502 (micro-crèches without a code of their own) | D502, D509 micro-crèche |
| Large food stores | Nearest | B101 hypermarket, B102 supermarket | B104, B105 (wider scope: department stores, multi-stores) |
| Convenience stores | Nearest | B201 | Same |
| Employment and public-service desks | Nearest | A122 Pôle emploi, A128 France services | A122 France Travail, A128 France services |
| Town hall | Nearest | A129 | Same |
| Bank | Nearest | A203 | Same |
| Post office | Nearest | A206 post office, A208 agency (relay points A207 excluded) | Same |
| Hospital | Nearest | D101 short stay, D102 medium stay, D103 long stay, D106 emergency | Same codes (short-term care, follow-up and rehabilitation, long-term care, emergency) |
| General practitioner | Three nearest | D201 | D265 |
| Ophthalmologist | Nearest | D208 | D270 |
| Dentist | Nearest | D221 | D277 |
| Sports | Three nearest among the four types | F101 pool, F103 tennis, F107 athletics, F109 fitness trail | Same |
| Restaurants | Five nearest | A504 | Same |

**Selection** (user decision of 8 December 2026). Seventeen groups from 36 equipment types; types within a group count as one destination type. Sections of lycées (C304, C305), the specialists set (psychiatry and paediatrics) and post-office relay points in shops (A207) are not destinations. In Gironde, the groups keep their size across vintages (primary schools 1,001 in 2021 and 1,003 in 2025, upper secondary 113 and 113, hospitals 87 and 91), except where the nomenclature widened: large food stores 326 and 394, general practitioners 1,987 and 2,232, childcare 330 and 519 (micro-crèches coded apart since 2023), athletics (F107) 74 and 171 (kept as is).

**Note on B1.** The prefix B1 also contains B103, DIY superstores, in both nomenclatures; for food, B103 is excluded. For the back-test, both vintages are mapped to these common groups, so that changes of nomenclature are not read as openings or closures.

- **Dynamics:** scenarios open or close services; a presence model based on thresholds of population in the catchment (Berry & Garrison 1958), estimated on BPE, can project them under population or macro scenarios.

## 7.4 Nature

- **Sources:** OSM forests and woods (`landuse=forest`, `natural=wood`), parks (`leisure=park`, at least 2,500 m², i.e. 50 m × 50 m), sea beaches (`natural=beach` within 500 m of `natural=coastline`) and rivers (`water=river`) instead of all water bodies. Polygons are dissolved within a class, so touching woods form one area; the classes stay separate.
- **Thresholds** (user decision of 9 December 2026). A forest area counts from 0.5 ha after dissolving, the forest threshold of IGN and FAO; without a minimum, a copse would make almost every rural cell a nature destination. In the Gironde pilot, sea beaches lie within 100 m of the coastline, and the lake beaches (Hourtin-Carcans, Lacanau, Bègles, Libourne) more than 2 km from it; the 500 m distance also leaves out the few in between, at the mouth of the Leyre and on the lagoon of Vieux-Boucau. Lake and river beaches are not destinations.
- **No protected-area class.** In OSM, `boundary=protected_area` mixes nature reserves with heritage sites (the World Heritage area of central Bordeaux, 1,783 ha, an abbey, a wash-house) and with regional natural parks that cover whole communes, towns included, so the tag does not mark a place to go.
- **Access points:** the polygon boundary, outer and inner rings (a clearing is a forest edge too), without the line where the study area cuts a polygon. A 200 m cell is a destination of the class when the boundary passes through it, by an exact test: network crossings and OSM entrances lie on the boundary and add no cell, and points every 50 m could miss a cell that the boundary only clips. Each cell counts one access point per 50 m of boundary, rounded up; a 1 km cell sums its 200 m cells. Access starts at the edge, not at the centroid, which can lie kilometres from any entrance.
- **Measure:** the first one in reach for each class, without weighting by size.
- **Dynamics:** mostly static; scenarios can add or remove areas (new park, greening).

## 7.5 Social opportunities

- **Purpose:** visits to family and friends, measured as population within reach.
- **Destinations:** 200 m cells with more than 50 inhabitants (walk and PT) and 1 km cells with more than 200 inhabitants (bike and car), from the origin tables; France only.
- **Measure:** radiative accessibility from the opportunity curves (section 10.2), calibrated on surveys (EMP 2019, EMC²); time, distance and monetary cost of each O-D pair in the O-D table, for modal shares.
- **Dynamics:** follows the population of each state and scenario.

## 7.6 Outputs and use

- `jobs(year, scenario, cell_id, jobs, jobs_az, …, jobs_rz_uz)`, one column per group of section 7.2, `services(year, scenario, cell_id, group, count)`, `nature(year, scenario, cell_id, class, access_points)`, `social(year, scenario, cell_id, population)` at 200 m and 1 km, and `destinations(year, scenario, res, cell_id, flags)` with one bit per type.
- The economic model uses them as destination sizes; `mobgrid` uses the flags to decide which cells to record and the counts to fill the opportunity curves.
- **Flags** (decision of 10 December 2026). Jobs: at least one job in the cell, all groups together; spreading jobs by land and residents leaves fractions in many cells, and in Gironde in 2021 about 27,400 of the 130,200 cells of 200 m holding jobs have one or more, the others holding 3.6% of the jobs. Each service group: at least one equipment. Each nature class: at least one access point. Social: more than 50 inhabitants at 200 m and more than 200 at 1 km (section 7.5). The 1 km flags apply the same rules to the 1 km tables. PT stop classes are added with the networks. The bits keep a fixed order; new types are appended. Jobs and residents below a threshold stay in the tables and in the opportunity curves (section 10.2); they get no O-D rows of their own.
- **Cells and areas.** A cell belongs to an area (Gironde in the pilot) when its centre lies in the area's boundary, in EPSG:3035, so a border cell counts once.
- **Pilot coverage.** In the Gironde pilot, jobs and population cover Gironde only, while services and nature reach 50 km beyond it, so origins near the border miss jobs and residents across it until the national run. In 2023, 96,800 cells of 200 m in Gironde are destinations, four in five for one type only, mostly forest edges (`docs/data/step05_destinations_pilot.md`).
