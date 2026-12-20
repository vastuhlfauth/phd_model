# National atlas storage budget (2026-12-20)

No national build was run. Measures are from Gironde 2021; 2023 has no
comparable area output. The projections below carry forward the earlier
96-area × 2-state, area-edge-weighted pilot estimate and are not national
measurements.

| Stage | Gironde measure | Revised 192 area-state projection | Retain / cleanup point |
|---|---:|---:|---|
| Costs | 399 MiB (pilot's six peaks) | ~36 GiB | National writes free-flow + AM only; costs stay through cap45. |
| Points | 14 MiB | ~1.8 GiB | Keep for graphs, grids and atlas. |
| Transit points | Not separately measured | Unknown | Keep for graph assembly. |
| Graph + split, while building | 1.509 GiB combined | ~159 GiB | `_split/edges.parquet` drops the 0.180 GiB compressed elevation-profile column; retain geometry and node sequences through cap45 grids. |
| Graphs, after split cleanup | 0.438 GiB | ~52 GiB | Graphs remain; after the complete cap45 checkpoint, remove the known `_split` outputs for `national` and `scenario=cap45`. |
| Grids | 118 MiB final; 611 MiB parts | ~15 GiB final | Remove each mode's `.parts` only after its final outputs match the grid checkpoint. |
| Trunk / connectors / bridges | 0.16 / 1.8 MiB | ~0.02 / 0.2 GiB | Keep final layers for national graph assembly. |
| National car graphs | d33-only sample: 13.5 MiB | ~5.1 GiB for 4 graphs | Linear extrapolation: 96 areas × 2 states × baseline/cap45; unverified. |
| cap45 area layers | 3,130 MiB folder, including copied reusable files | ~73 GiB incremental proxy | New runs hard-link unchanged baseline files; only rebuilt outputs add storage. |
| Atlas | Walk 56 MiB; bike/car about 7–8 MiB each | ~8 GiB final | Keep final Parquet outputs; no full O-D tables or curves. |
| **Known final total** |  | **~192 GiB + transit-point unknown** | Retained outputs only; excludes the temporary graph/split peak, raw inputs, spill, and pre-existing copied Gironde cap45 files. |

The revised known total is close to the 200 GiB target, not a guarantee: it
leaves only about 8 GiB for the unmeasured transit points and estimation error.
The d33 baseline grid parts occupy 0.597 GiB and cap45 grid parts 0.065 GiB;
these are temporary per-area peaks, not retained totals. Run the area stages
through cap45 in one per-area runner chain with three workers so each area's
split tables are removed before moving on. Running all area grids first and
cap45 later would retain the projected split volume and exceed the target.

The existing Gironde `scenario=cap45` folder is still a 3.056 GiB physical
copy: its sampled files are not hard links to baseline. The new reference
implementation applies to future builds; this task did not migrate or delete
existing data. The current 2021 pilot split file is 1,017,500,601 bytes, with
193,742,419 compressed bytes in `node_elevations_m`; no existing split or
`.parts` file was modified.

After national cap45 completion, only these files are removed from each
`national/_split` and `scenario=cap45/_split` directory:
`edges.parquet`, `edge_costs.parquet`, `nodes_car.parquet`,
`nodes_bike.parquet`, and `nodes_foot.parquet`. Pilot `_split` files remain
because the optional grid-comparison workflow reads them.
