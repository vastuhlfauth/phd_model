# Car-local 1 km grid edges

Sections 8.3, 8.4 and 12. The input network and points use EPSG:3035.

`grid_car_1000m.parquet` contains one row per reached directed pair of point
cells in the 5 × 5 neighbourhood. `from_cell`, `to_cell` are 1 km cell IDs;
`d_north`, `d_east` are cell offsets and `ring` is `adjacent`, `knight`, or
`outer`. `shared_node` marks a zero-time pair sharing a network node.

`time_ff_s` is exact heap-search time in seconds on the contracted car-local
graph. `distance_m` and `straight_m` are metres; `n_edges` counts original
split network edges. Each `time_{period}_s` is in seconds and sums that
period's costs on the free-flow path, not a separately searched period path.
`stray_share` is the length share outside the straight segment's 1 km cell
supercover; `stray_flag` marks shares above the configured 0.5 threshold.
`capacity_bottleneck_vph` and `capacity_screenline_vph` are nullable vehicles
per hour and stay null until G9b2, before these edges are consumed.

`grid_car_1000m_splits.parquet` has `from_cell`, `to_cell`, `kind`, `value`
and `time_s`: one row per road class, speed-limit bucket or urban/rural
component, in seconds. Each kind sums to `time_ff_s`.
`grid_car_1000m_unreached.parquet` lists directed pairs with `reason=unreached`
after the configured 600 s cutoff.

The `car-edges` command uses fingerprinted origin batches under `data/interim`
and writes timings to `logs/{date}_grid_car_edges.log` and the matching summary.
Rebuild the point-enabled mode graphs first; `check` verifies point membership.

## Bounded pilot window (2026-12-11)

The densest 5 × 5 pilot block has 25 points. A 600 s induced local-road window
from the existing car graph (2,111 nodes and 4,583 arcs after access-control
filtering and SCC selection) produced 336 edges and 2,099 split rows. Loading
real period costs and geometries took 2.150 s; routing, attribute calculation
and Parquet writing took 0.389 s after warm-up.

Scaling the latter to 25,189 origins, plus the measured window load, gives
about 6.6 minutes. This is an optimistic indicative projection: the induced
window is clipped, and full-graph attribute loading, varying origin density,
resumable-batch overhead and the separate graph build are not measured.
