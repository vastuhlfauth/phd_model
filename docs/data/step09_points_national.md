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

## National car graph: incomplete

The time-and-distance CSR constructor combines already-assembled national
car-routable points, transit points, core grid edges, trunk links, connectors
and bridges without calculating energy. Synthetic check helpers label every
strongly connected component and compare selected cell-pair times exactly.
They do not classify components as islands.

These are library helpers, not a runnable national pipeline. N2a currently
stores national road ways and nodes in batches; it does not produce the
costed, contracted national trunk layer required by the constructor. Area
trunk links are contracted independently, so unioning them can create
inconsistent overlapping paths. A national trunk producer and checkpointed
assembly are still needed before the SCC and Gironde checks can run.
