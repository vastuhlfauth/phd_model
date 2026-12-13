# Step 9 G9a pilot: representative points

The 2021 pilot point run completed on
11 December: it wrote 295,135 points at 200 m and 25,189 at 1 km, dropping
88,979 and 2,715 cells respectively. The detailed Gironde/halo candidate
aggregates are still pending.
Point-run stage timings are in `logs/2026-12-11_gridgraph_points_summary.md`.

The user reports that the point-enabled graph rebuild and membership check
passed on 11 December. Graph archives have no input signatures, so their
provenance relies on the reported rebuild and timestamps.

## Car candidate exclusions

These are whole-pilot results, not Gironde/halo breakdowns. Kilometres are
directed-edge lengths; a two-way road normally contributes twice. Exclusions
are sequential in the order shown; nodes lost have no remaining incident edge.
Motorroad exclusions therefore include any motorways tagged motorroad.

| Exclusion | Directed km | Nodes lost |
|---|---:|---:|
| motorroad | 388.182 | 388 |
| motorway and motorway link | 1,522.734 | 1,629 |
| trunk link | 68.047 | 234 |
| service | 24,475.040 | 143,455 |
| track | 265.636 | 562 |
| other non-whitelisted classes | 170.330 | 353 |

The largest whitelisted car strongly connected component has 379,920
uncontracted nodes. The largest uncontracted foot connected component has
658,414 nodes. All local-car candidates belong to the full car component;
173 candidate nodes are absent from the uncontracted bike component. This is
a node count, not the number of selected cell points needing a bike fallback.

## Cells with no or one candidate

The inspected cell universe combines both states' destination flags, positive
population and positive jobs. Counts cover the full pilot including Gironde;
the Gironde-only breakdown remains to be computed.

| Resolution | Cells considered | No candidate | One candidate |
|---|---:|---:|---:|
| 1 km | 27,904 | 4,804 | 2,095 |
| 200 m | 384,114 | 254,271 | 62,600 |

## Rebuild with point nodes

The graph builder accepts optional `--points-200m` and `--points-1000m` Parquet
paths. It preserves `node_id` for foot and car respectively, and `bike_node_id`
for bike. It checks every supplied ID against the mode's main component and
the rebuilt graph. A failed validation does not replace existing graphs.
The graph builder splits edges at the point-file split nodes.

After generation and rebuild, the standalone check is:

```powershell
python -m mobgrid.layers.gridgraph check --points-200m data\base\network\2021\pilot\points_200m.parquet --points-1000m data\base\network\2021\pilot\points_1000m.parquet --graph-directory data\base\network\2021\pilot\graph
```

It verifies unique point-node membership and graph mode, format version and
timestamps.

<!-- gridgraph-report-start -->
## Nature polygons without a reachable cell

Boundary samples every 20 m; area is the full polygon area. Halo excludes Gironde polygons. Both polygon states use the 2021 pilot point files.

| State | Resolution | Area | Class | Polygons | Unreachable | Unreachable area (ha) | Largest (ha) |
|---:|---:|---|---|---:|---:|---:|---:|
| 2021 | 200 m | Gironde | forest | 2722 | 15 | 34.8 | 5.6 |
| 2021 | 200 m | Halo | forest | 12851 | 751 | 5578.0 | 1581.4 |
| 2021 | 200 m | Gironde | park | 472 | 0 | 0.0 | 0.0 |
| 2021 | 200 m | Halo | park | 218 | 7 | 31.4 | 15.8 |
| 2021 | 200 m | Gironde | river | 68 | 0 | 0.0 | 0.0 |
| 2021 | 200 m | Halo | river | 222 | 51 | 36.2 | 6.9 |
| 2021 | 200 m | Gironde | sea_beach | 41 | 0 | 0.0 | 0.0 |
| 2021 | 200 m | Halo | sea_beach | 84 | 13 | 318.8 | 214.3 |
| 2021 | 1000 m | Gironde | forest | 2722 | 11 | 98.9 | 65.7 |
| 2021 | 1000 m | Halo | forest | 12851 | 85 | 1310.9 | 255.3 |
| 2021 | 1000 m | Gironde | park | 472 | 1 | 0.5 | 0.5 |
| 2021 | 1000 m | Halo | park | 218 | 0 | 0.0 | 0.0 |
| 2021 | 1000 m | Gironde | river | 68 | 0 | 0.0 | 0.0 |
| 2021 | 1000 m | Halo | river | 222 | 2 | 0.0 | 0.0 |
| 2021 | 1000 m | Gironde | sea_beach | 41 | 0 | 0.0 | 0.0 |
| 2021 | 1000 m | Halo | sea_beach | 84 | 8 | 13.8 | 8.5 |
| 2023 | 200 m | Gironde | forest | 3217 | 22 | 54.9 | 7.2 |
| 2023 | 200 m | Halo | forest | 14131 | 837 | 5701.2 | 1577.8 |
| 2023 | 200 m | Gironde | park | 514 | 0 | 0.0 | 0.0 |
| 2023 | 200 m | Halo | park | 253 | 9 | 32.0 | 15.8 |
| 2023 | 200 m | Gironde | river | 68 | 0 | 0.0 | 0.0 |
| 2023 | 200 m | Halo | river | 226 | 51 | 36.2 | 6.9 |
| 2023 | 200 m | Gironde | sea_beach | 44 | 0 | 0.0 | 0.0 |
| 2023 | 200 m | Halo | sea_beach | 86 | 13 | 331.9 | 227.4 |
| 2023 | 1000 m | Gironde | forest | 3217 | 14 | 133.0 | 65.7 |
| 2023 | 1000 m | Halo | forest | 14131 | 94 | 1345.7 | 255.3 |
| 2023 | 1000 m | Gironde | park | 514 | 1 | 0.5 | 0.5 |
| 2023 | 1000 m | Halo | park | 253 | 0 | 0.0 | 0.0 |
| 2023 | 1000 m | Gironde | river | 68 | 0 | 0.0 | 0.0 |
| 2023 | 1000 m | Halo | river | 226 | 5 | 14.7 | 14.5 |
| 2023 | 1000 m | Gironde | sea_beach | 44 | 0 | 0.0 | 0.0 |
| 2023 | 1000 m | Halo | sea_beach | 86 | 8 | 13.8 | 8.5 |

## Dwelling-weighted 1-median versus centre-snapped node

In-cell dwelling-weighted points only. Gironde membership uses the cell centre. Gain is centroid-snap distance minus 1-median distance; median and P90 cover different nodes, the mean is weighted by dwellings across all eligible cells.

| Resolution | Area | Cells | Different nodes | Share | Median gain (m) | P90 gain (m) | Dwelling-weighted mean gain (m) |
|---:|---|---:|---:|---:|---:|---:|---:|
| 200 m | Gironde | 35727 | 11423 | 32.0% | 14.8 | 61.7 | 9.6 |
| 200 m | Halo | 10295 | 2869 | 27.9% | 18.8 | 75.4 | 6.9 |
| 1000 m | Gironde | 6397 | 4378 | 68.4% | 78.2 | 308.9 | 49.5 |
| 1000 m | Halo | 4044 | 2805 | 69.4% | 76.1 | 309.8 | 66.8 |

<!-- gridgraph-report-end -->
