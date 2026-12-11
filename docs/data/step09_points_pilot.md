# Step 9 G9a pilot: preliminary candidate inspection

This preliminary report is incomplete. The 2021 pilot point run completed on
11 December: it wrote 295,135 points at 200 m and 25,189 at 1 km, dropping
88,979 and 2,715 cells respectively. The detailed Gironde/halo aggregates,
snapped-centroid comparison and point-enabled graph build are still pending.
Point-run stage timings are in `logs/2026-12-11_gridgraph_points_summary.md`.

The 2021 pilot graphs were rebuilt on 10 December after the current edge, node
and cost files. Cost-checkpoint input and output file signatures match. Graph
archives have no input signatures, so their provenance relies on the reported
rebuild and timestamps rather than an embedded fingerprint.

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
The point files now include split nodes, but the graph builder does not yet
split edges. Do not run the point-preserving build until that is implemented.

After generation and rebuild, the standalone check is:

```powershell
python -m mobgrid.layers.gridgraph check --points-200m data\base\network\2021\pilot\points_200m.parquet --points-1000m data\base\network\2021\pilot\points_1000m.parquet --graph-directory data\base\network\2021\pilot\graph
```

It verifies unique point-node membership and graph mode, format version and
timestamps. The check has only been exercised on synthetic data.
