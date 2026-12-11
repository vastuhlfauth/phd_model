# Bike 1 km grid edges

Sections 4.2 and 8.3. The graph and points use EPSG:3035. `bike-edges`
searches the directed bike graph by exact heap time from each point's
`bike_node_id`, to the points in the 5 × 5 cell block, within the configured
2400 s cutoff. Car uses its separately configured 600 s cutoff. Searches
stop early when all existing target nodes have been settled.

`grid_bike_1000m.parquet` contains one row per reached directed pair.
`from_cell` and `to_cell` are 1 km cell IDs; `d_north`, `d_east` and `ring`
describe the offset. `time_s` is seconds, `distance_m` and `straight_m` are
metres, and `n_edges` counts original split edges. `shared_node` marks pairs
whose representative points use the same bike node.

`energy_per_kg_kj_per_kg`, `energy_drag_kj`, `pedalling_energy_kj`, and
`energy_step_kj` are path sums from the bike edge-cost components.
`energy_kj` is the graph's total at its reference body mass. For another body
mass `m`, apply the same graph rule:

```
energy_per_kg_kj_per_kg * (bike_mass_kg + m)
+ energy_drag_kj
+ (pedalling_energy_kj + energy_step_kj) * m / reference_mass_kg
```

`climb_m` sums positive height differences, `separated_length_m` sums length
on separated bike infrastructure, and `zero_speed_segments` sums the bike
edge-cost counts. `stray_share` is the path-length share outside the straight
segment's 1 km cell supercover; `stray_flag` uses the configured threshold.

`grid_bike_1000m_unreached.parquet` lists directed point pairs without a
settled path within the cutoff. Fingerprinted batches, checkpoints, logs and
stage summaries follow the car-grid workflow. `bike-report` compares the
results with car edges on the same directed pairs and writes the configured
pilot report. Its distance comparison excludes shared-node edges for both
modes, reports shorter and longer shares using the configured 1 m tolerance,
and gives the median bike/car distance ratio (excluding zero car distances).

## Bounded pilot window (2026-12-11)

A complete 5 × 5 bike-point window (25 origins) took 0.183 s to load the graph
and points, 3.434 s to load edge attributes, and 0.357 s to search and write
temporary Parquet outputs (3.974 s total). It produced 282 reached edges and
228 unreached pairs. A linear projection to 25,189 origins is about 6.1 min,
optimistic because it excludes final merge overhead and assumes the measured
window represents the full pilot. The later full run at 900 s took 160.343 s
in recorded stages; a full run at 2400 s remains to be measured.
