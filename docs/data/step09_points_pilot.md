# Step 9 G9a pilot: preliminary candidate inspection

This report is incomplete: no representative points have been generated.
Weight-source, location, snapped-centroid comparison and per-stage point-run
statistics are not available.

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

Of 302,201 contracted car nodes touching whitelisted edges, 1,038 are outside
the largest whitelisted strongly connected component, leaving 301,163.

## Loss from contraction

The inspected cell universe combines both states' destination flags, positive
population and positive jobs. Counts cover the full pilot including Gironde.
The uncontracted comparison uses the relevant largest strongly connected
component before intersecting with the contracted graph.

| Resolution | Cells considered | Lost their sole candidate | Lost all candidates |
|---|---:|---:|---:|
| 1 km | 27,904 | 837 | 1,744 |
| 200 m | 384,114 | 421 | 566 |

The second loss column also includes cells that had multiple candidates before
contraction. These counts do not measure where final representative points land.
