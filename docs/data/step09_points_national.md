# National representative points

The per-area `points` stage writes core-only point and dropped-cell files under
each area's `data/base/network/{state}/national/core/`. Membership uses the
cell centre and the same département boundary as destination flags. The halo
network supplies candidate nodes, not halo-cell weights. Each area generates
transit points separately, only for empty core cells.

After all areas' points and N1 national origins and destinations are complete:

```powershell
python -m common.national run --states 2021 2023 --stages points --workers 3
python -m mobgrid.layers.national_points --state 2021
python -m mobgrid.layers.national_points --state 2023
python -m common.national run --states 2021 2023 --stages transit_points --workers 3
python -m mobgrid.layers.national_transit assemble --state 2021
python -m mobgrid.layers.national_transit assemble --state 2023
```

Assembly requires all 96 areas and valid area point checkpoints. It writes
`points_200m.parquet`, `points_1000m.parquet`, and their corresponding
`_dropped` files under `data/base/national/{state}/`. It rejects duplicate or
non-core cells and verifies that every inhabited or flagged national cell is
present in either the points or dropped table. Logs and summaries are written
under `logs/`; elapsed time has not yet been measured.

The transit union requires every area checkpoint and rejects duplicate cells
and any overlap with activity or dropped cells. Once both national point and
transit assemblies and area costs are complete, area graphs,
core-origin grids, trunk links and core-ramp connectors can be built with:

```powershell
python -m common.national run --states 2021 2023 --stages graphs,grids,trunk,connectors --workers 3
python -m mobgrid.layers.national_bridges --state 2021
python -m mobgrid.layers.national_bridges --state 2023
```

Each graph stage clips national activity and transit points to the halo and
rebuilds point-enabled graphs. Grid searches use core origins and retain
halo destinations. Trunk links use the area network; connectors search from
core ramps, while bridge targets include halo ramps. Areas with no trunk or no
core ramps produce empty layers.

Bridge assembly checks all area connector checkpoints and retains the fastest
free-flow path for each directed node pair, with deterministic tie-breaking.
The Gironde pilot-input comparison is not yet implemented. None of these
commands has yet been run on real data.

## National car graph

After all area graphs, core grids, core connectors, national points, transit
points and bridges are complete for a state, run:

```powershell
python -m mobgrid.layers.national_car_trunk --state 2021
python -m mobgrid.layers.national_car_graph --state 2021
python -m mobgrid.layers.national_car_trunk --state 2023
python -m mobgrid.layers.national_car_graph --state 2023
```

The trunk producer extracts uncontracted costed edges from each area, checks
that area fit and peak model provenance agrees, deduplicates overlaps and
contracts once. Conflicting overlap costs fail explicitly. The summaries
identify provisional peak models. Area extraction is checkpointed. National
trunk coverage against the N2a road batches and the consistency of real
overlaps remain unverified. The full assembly writes a time-and-distance CSR
graph and strong-component membership without calculating energy.
Components are **not** classified geographically; the one-mainland-component
and island checks remain open. No national run has been made; national time
and memory are unknown. A crude 96 times the measured 13.9-second Gironde
trunk build is 22 minutes per state before national merging, but area sizes
differ and this is not a validated estimate.

### Gironde-only check (2021)

The following commands use pilot inputs and isolated interim outputs; they do
not modify atlas or cap45 outputs:

```powershell
python -m mobgrid.layers.national_car_trunk --state 2021 --pilot
python -m mobgrid.layers.national_car_graph --state 2021 --pilot
python -m mobgrid.layers.national_car_checks --state 2021
```

Measured times were 13.924, 6.605 and 2.989 seconds, respectively. The 2,010
reconstructed trunk links match the pilot's endpoints, distances, free-flow
and AM peak times. For four resident origins and 16 resident destinations, all
64 pairs were reachable in both graphs. The d33-only graph was slower for
5 free-flow pairs (maximum 179.297 seconds) and 10 AM peak pairs (maximum
489.323 seconds), not just rounding differences; it was never faster.
For one differing free-flow route, 19 pilot-path edges originate outside
Gironde. The pilot graph includes halo edges, while the d33-only graph keeps
only d33-owned grid edges and ramps. A preliminary full-halo reconstruction
matched all 64 pairs. Thus the requested d33-only equality is not met; the
national comparison must be repeated after neighbouring areas are assembled.
The many singleton SCCs of the d33-only graph include halo destination nodes
without their owners' outgoing edges and must not be interpreted as islands.
