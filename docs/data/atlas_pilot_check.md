# Accessibility atlas pilot check (N2b item 1)

## Status

The user reported that Gironde atlas runs failed when fractional job counts
were rejected. That error is fixed and covered by synthetic tests; a Gironde
AM car atlas exists, but atlas-to-step-10 differences and atlas speed-up remain
pending.

Job counts are accumulated as float64 and stored as float32 after rounding
to 0.1 jobs. The nearest-job destination has at least one job; service and
distinct nature-site counts remain integers. Compare job counts to the curves
after applying the same output rounding.

The existing full-product pilot baselines in
[`step10_od_pilot.md`](./step10_od_pilot.md) are 2.603 ms/origin for bike,
39.382 ms/origin for car free flow and 36.001 ms/origin for AM car. The car
free-flow full-product run took 271.1 seconds, over the two-minute run limit.

## Commands

Run these in the project environment to produce the atlas pilot products:

```powershell
python -m mobgrid.od run --state 2021 --area pilot --mode walk --products atlas
python -m mobgrid.od run --state 2021 --area pilot --mode bike --products atlas
python -m mobgrid.od run --state 2021 --area pilot --mode car --products atlas --period free_flow
python -m mobgrid.od run --state 2021 --area pilot --mode car --products atlas
```

The final car command uses the configured AM school-term period. Atlas search
times per origin are written to each run summary. Compare job counts to the
complete one-minute step-10 curve bins below 15 and 30 minutes, and nearest
times to the step-10 nearest product, applying the specified zero-minute
own-cell rule. Record the measured differences and per-origin speed-up here
after the pilot runs; none are inferred from the existing full-product times.

## Car early-stop comparison (2026-12-18)

The AM car atlas now stops only when the 30-minute count frontier is complete,
all nearest types have been found, and the frontier is no earlier than every
current nearest door-to-door time. This last condition is needed because
destination legs differ. Missing types still require the existing cutoff.

The current Gironde atlas has 6,883 origins. At the reported 38.3 ms/origin,
the previous search alone took approximately 264 seconds, so the complete
rerun was not performed under the two-minute command limit. Equality and the
new time per origin are pending. To preserve the baseline outside the output
partition, run from the project root (stop if the backup already exists):

```powershell
if (Test-Path 'logs\atlas_car_2021_pilot_before_early_stop.parquet') { throw 'Baseline backup already exists' }
Copy-Item -LiteralPath 'data\results\atlas\state=2021\scenario=baseline\mode=car\area=pilot\atlas.parquet' -Destination 'logs\atlas_car_2021_pilot_before_early_stop.parquet' -ErrorAction Stop
$runDay = Get-Date -Format yyyy-MM-dd
python -m mobgrid.od run --state 2021 --area pilot --mode car --products atlas
if ($LASTEXITCODE -ne 0) { throw 'Atlas run failed; do not compare outputs' }
python -c "import pyarrow.parquet as pq,sys; old=pq.ParquetFile(r'logs\atlas_car_2021_pilot_before_early_stop.parquet').read(); new=pq.ParquetFile(r'data\results\atlas\state=2021\scenario=baseline\mode=car\area=pilot\atlas.parquet').read(); equal=old.equals(new,check_metadata=True); print('Exact ordered table and schema match:',equal,'rows:',old.num_rows,new.num_rows); sys.exit(not equal)"
if ($LASTEXITCODE -ne 0) { throw 'Atlas comparison failed' }
Get-Content ("logs\{0}_od_2021_pilot_car_atlas_summary.md" -f $runDay)
```

The comparison checks the full ordered table, schema, metadata and row count;
the summary reports the new search time per origin. Do not treat either result
as established until these commands complete.

## National atlas implementation (2026-12-19)

The time-only national workflow and the department quantile/null report are
implemented and synthetically tested. `config/od.yaml` now enables both states.
No national atlas, nature map, density build, or real Gironde atlas comparison
was run in this task.

After national points, transit points, origins, destinations, and area
walk/bike graphs and grids are complete, run:

```powershell
python -m mobgrid.od.national_atlas prepare --state 2021
python -m mobgrid.od.national_atlas prepare --state 2023
python -m common.national run --states 2021 2023 --stages atlas --workers 3
python -m mobgrid.od.national_atlas assemble --state 2021 --mode walk
python -m mobgrid.od.national_atlas assemble --state 2021 --mode bike
python -m mobgrid.od.national_atlas assemble --state 2023 --mode walk
python -m mobgrid.od.national_atlas assemble --state 2023 --mode bike
python -m mobgrid.od.national_atlas national --state 2021 --mode car
python -m mobgrid.od.national_atlas national --state 2021 --mode car_nature
python -m mobgrid.od.national_atlas national --state 2023 --mode car
python -m mobgrid.od.national_atlas national --state 2023 --mode car_nature
python -m mobgrid.od.national_atlas_report
```

National car products require the matching national car graph checkpoint;
`car_nature` uses only forest, sea-beach, and park nearest/count products.
The report writes `docs/data/atlas_national_check.md` and rejects missing,
duplicate, or unmapped atlas origins. Runtime estimates and all national
quantiles/null counts remain pending real runs.

The national `cap45` stage is registered after baseline costs, graphs, grids,
trunk and connectors. It reuses the pilot cost cap, float32 roundoff correction,
checkpoint reuse and completion/provenance checks. Once each area's cap45 layer
summary is complete, build the national cap45 trunk and bridges, then the
scenario graph:

```powershell
python -m common.national run --states 2021 2023 --stages cap45 --workers 3
python -m mobgrid.layers.national_car_trunk --state 2021 --scenario cap45
python -m mobgrid.layers.national_bridges --state 2021 --scenario cap45
python -m mobgrid.layers.national_car_graph --state 2021 --scenario cap45
python -m mobgrid.layers.national_car_trunk --state 2023 --scenario cap45
python -m mobgrid.layers.national_bridges --state 2023 --scenario cap45
python -m mobgrid.layers.national_car_graph --state 2023 --scenario cap45
python -m mobgrid.od.national_atlas national --state 2021 --mode car --scenario cap45
python -m mobgrid.od.national_atlas national --state 2023 --mode car --scenario cap45
python -m mobgrid.od.national_atlas_report --states 2021 2023 --scenarios baseline cap45
```

The cap45 atlas refuses to proceed unless each area's layer snapshot and
combined-graph checkpoint are current and the national graph provenance still
matches its inputs. These are command examples, not completed national runs.
