# National representative points

The per-area `points` stage writes core-only point and dropped-cell files under
each area's `data/base/network/{state}/national/core/`. Membership uses the
cell centre and the same département boundary as destination flags. The halo
network supplies candidate nodes, not halo-cell weights. Transit points are
added later when each area's halo graph is built.

After all areas' points and N1 national origins and destinations are complete:

```powershell
python -m common.national run --states 2021 2023 --stages points --workers 3
python -m mobgrid.layers.national_points --state 2021
python -m mobgrid.layers.national_points --state 2023
```

Assembly requires all 96 areas and valid area point checkpoints. It writes
`points_200m.parquet`, `points_1000m.parquet`, and their corresponding
`_dropped` files under `data/base/national/{state}/`. It rejects duplicate or
non-core cells and verifies that every inhabited or flagged national cell is
present in either the points or dropped table. Logs and summaries are written
under `logs/`; elapsed time has not yet been measured.

The runner's `grids` stage supports core-origin car and bike edges while keeping
halo points as destinations. It requires the area point-enabled graphs and
halo points, whose preparation is not yet implemented. The Gironde
area-to-pilot comparison and the other network stages remain pending.
