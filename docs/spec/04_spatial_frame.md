# 4. Spatial frame

## 4.1 Grids

All grids follow the INSPIRE-compatible LAEA grid (EPSG:3035) used by INSEE and Eurostat. INSEE's 200 m and 1 km cells nest exactly (25 sub-cells per 1 km cell), so population and income come straight from the Filosofi gridded data. The Eurostat 2021 census 1 km grid, on the same frame, serves to validate origins and gives residential change. Cell identifiers follow the INSPIRE naming so every table joins on one key.

## 4.2 Representative points

A cell's point is where its trips start and end, so it must stand for where people live and lie on the network itself, not be a centroid snapped afterwards.

- **Weights: occupied dwellings.** The weights are the Fichiers fonciers dwellings occupied as main residences (`logh` = 't', `ccthp` not 'V', not a second home by `proba_rprs` in 2022 or `rppo_rs` in 2024; section 6.3), at their positions from the cadastral plan. A cell with no occupied dwelling uses its opportunities instead (professional premises by surface, then services, then points every 50 m along the nature boundaries in the cell, then the cell centre). The classification is that of section 6.3, including the 2024 status for settled 2022 dwellings.
- **On the network: a weighted 1-median.** The point is the network node, inside the cell, that minimises the weighted sum of straight-line distances to the cell's occupied dwellings. Candidate nodes are those of the mode's uncontracted network in its largest strongly connected component, so that searches can leave and reach every point: local roads open to cars (no motorway, trunk link, access-controlled road (`motorroad`), track, private or service road, nor footway or path open to cars by exception) for the 1 km cells used by bike and car; the foot network for the 200 m cells. The routing graphs keep the chosen nodes when they contract chains of nodes.
- **Cells without a node** (decision of 11 December 2026). A cell crossed by a candidate road but holding none of its nodes takes the point of that road nearest to its weights (the weighted 1-median of the road's vertices in the cell, else the projection of the weighted centre), and the road is split there, its costs shared by length and its climb by the elevation profile. A cell crossed by no candidate road takes the nearest candidate node within 1 km (200 m cells) or 2 km (1 km cells), and otherwise gets no point; a cell holding only nature gets none, its polygon being reached through its other edge cells. A 1 km point on a road closed to bikes takes the nearest bike node for bike searches. In the Gironde pilot, 91.2% of residents have a node in their 200 m cell, 7.6% a point on the road crossing it and 1.2% the nearest node outside, about 180 m away; 87,600 cells of 200 m holding only nature are dropped, which leaves 15 small woods of Gironde (35 ha) without a reachable cell. Several cells can share one node, so a search credits every cell of a settled node.
- **Transit points** (decision of 14 December 2026). An empty 1 km cell crossed by a local car road, or by a bike-usable road for bike, gets a routing-only point on the crossing road nearest the cell centre, the road being split there. It is never an origin or a destination, but it lets grid edges follow roads through forests, where cells without content would otherwise leave gaps wider than the grid's reach of two cells. In the pilot 6,694 cells get one (3,053 for car and bike, 3,641 for bike only); car pairs more than 10 minutes too slow fall from 8,681 to 809. Unlike a centroid snapped to the nearest road, the 1-median cannot fall in a field between two hamlets or onto a farm track.
- **One point per cell for all states.** Points are computed on the baseline (Fichiers fonciers 2022) and kept for 2023 and for scenarios, so that changes in costs come from the networks and not from moving points; a cell that becomes inhabited or developed gets its point when it appears (section 11.3).
- Option to test in the pilot: a second "through" node on the main road crossing the cell, linked to the population point. This reduces the detour error that builds up when long paths must pass through every centroid.

## 4.3 Study area

- **Origins:** inhabited cells of metropolitan France. Corsica is a separate component; ferry links are out of scope for now.
- **Destinations:** France plus foreign NUTS3 regions adjacent to the border (Belgium, Luxembourg, Germany, Switzerland, Italy, Monaco, Spain, Andorra), extendable to NUTS2.
- **Routing network:** destinations plus a halo of about 50 km, so that French-to-French trips can transit abroad when faster.
- **Abroad, only jobs and nature.** No origins, population, services or social destinations are computed outside France.
    - Jobs: NUTS3 employment at place of work (Eurostat `nama_10r_3empers`, 2021 and 2023) allocated with the Overture method already validated in France (section 7.2). This matters most for the job centres French cross-border workers go to (Luxembourg-Kirchberg, Geneva, Basel), which have few residents.
    - Nature: OSM, as in France.

## 4.4 Tiles

Computation runs on tiles, for example 50 km × 50 km in EPSG:3035. Each tile carries a halo equal to the relevant mode's cutoff distance, so tiles are processed independently and in parallel. Trunk layers remain national.

## 4.5 Resolution, destinations and storage

**Resolution by mode.** Walk and PT are computed from 200 m cells to 200 m cells: walking access to and from stops is computed at 200 m, so PT inherits that resolution. Bike and car are computed from 1 km cells to 1 km cells.

**One destination grid with flags.** At each resolution, every cell carries a flag per opportunity type: jobs, each service type, each nature class, social (population above a threshold) and PT stop classes. A cell with at least one flag is a destination. A search reaches each destination once per origin and mode, whatever the number of types it holds, and records its cost only if it is reachable within the cutoff; cells without flags are crossed but not stored.

**Accessibility is never computed from stored aggregates.** Cumulative and radiative measures need the cost to each individual destination, which aggregation destroys. They are therefore computed during the search, at full resolution, as opportunity curves and nearest destinations of each type (section 10.2). Aggregation then only concerns the storage of the O-D table used by the distribution model.

**Storage of the O-D table.** Walk is stored in full at 200 m. PT is aggregated to 1 km pairs: population-weighted over the origin's 200 m sub-cells, opportunity-weighted over the destination's sub-cells, plus the minimum. Bike is stored at 1 km. Car is stored at 1 km up to 30 km, then optionally in nested 5 km and 10 km cells (Figure 3), each storing the opportunity-weighted mean time, distance and energy, their minimum, maximum and spread, and the total of opportunities. The band limits are parameters, set after the pilot. What is stored also decides what a land-use change costs (section 11.1).

![Figure 3. Optional storage bands for car destinations around one origin (illustration). The partition is nested: 25 cells of 1 km form a 5 km cell, four 5 km cells form a 10 km cell.](figures/fig3_storage_bands.png)

_Figure 3. Optional storage bands for car destinations around one origin (illustration). The partition is nested: 25 cells of 1 km form a 5 km cell, four 5 km cells form a 10 km cell._

The table summarises what each product keeps.

| Product | Resolution | Aggregated? | Used for |
|---|---|---|---|
| Opportunity curves (section 10.2) | Origin at 200 m (walk, PT) or 1 km (bike, car); every destination counted at full resolution | No: binned by cost (time, distance, energy) | Cumulative and radiative accessibility; intervening-opportunity models |
| Nearest destinations of each type | Same | No | First service or nature area in reach; access to PT stops |
| O-D table (job and social destinations) | As computed | Only for storage: PT to 1 km, car beyond 30 km optionally | Mobility model (section 10.4), daily energy, monetary cost |

**Distribution model with aggregated alternatives.** When far car destinations are stored in bands, the destination-choice model stays consistent if utilities include ln(opportunities) as a size term with a heterogeneity correction (Ben-Akiva & Lerman 1985); alternatively the model is estimated on a sample of 1 km alternatives (McFadden 1978).

> **Order of magnitude.** Metropolitan France has about 544,000 km², hence about 544,000 cells at 1 km and 13.6 million at 200 m; the 2021 census grid counts 374,622 inhabited 1 km cells, and about [TO CONFIRM: 2.3 million] 200 m cells are inhabited. Walking at 45 minutes (3.6 km at 4.8 km/h) reaches about 1,000 cells of 200 m, about 2.3 billion walk pairs (about 450 cells and 1 billion pairs at 30 minutes). Storing PT at 200 m to 200 m within 60–90 minutes would mean tens of billions of pairs, hence the aggregation to 1 km for storage. Car needs about 3,800 destinations per origin with bands (2,800 at 1 km, 340 at 5 km, 590 at 10 km), about 1.4 billion pairs from inhabited cells, roughly 14 GB uncompressed for time, distance and energy as 16-bit integers. Bike needs about 700 destinations per origin within 15 km.
