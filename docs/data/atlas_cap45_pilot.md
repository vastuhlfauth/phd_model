# Gironde car atlas: cap45

## Status

The full pilot rebuild and atlas comparison are pending. The previous baseline
car-grid search took 449.675 seconds, and the reported baseline atlas search
took about 264 seconds for 6,883 origins; both exceed the two-minute command
limit. These are baseline observations, not cap45 runtime estimates.
The prior baseline trunk links, own-cell connectors, block5-transit connectors
and combined graph took 2.3, 12.6, 9.2 and 1.6 seconds respectively. The
scenario cost-preparation time is not measured.

The scenario reuses baseline land-use inputs and representative points, while
its car network and atlas are isolated under `scenario=cap45`. The comparison
reports each service, jobs and nature count at both thresholds as totals across
matched origins, with the percentage decrease and number of origins increasing.
Grid-edge changes are reported separately for retained, removed and added
directed edges. Counts and timings remain unmeasured until the commands run.
In a bounded input check, all 10,000 sampled baseline car-local graph arcs
matched the sum of their 13,831 split-edge costs. The pilot also contains
1,542 zero-length car split edges, all with zero time; these are accepted.

## Commands

Run in order from the project root, stopping on any failure:

```powershell
python -m mobgrid.layers.cap45_pipeline --state 2021
python -m mobgrid.od run --state 2021 --area pilot --mode car --period am_school_term_weekday --products atlas --scenario cap45
python -m mobgrid.od.atlas_compare --baseline 'data\results\atlas\state=2021\scenario=baseline\mode=car\area=pilot\atlas.parquet' --scenario 'data\results\atlas\state=2021\scenario=cap45\mode=car\area=pilot\atlas.parquet' --baseline-grid 'data\base\network\2021\pilot\grid_car_1000m.parquet' --scenario-grid 'data\base\network\2021\scenario=cap45\grid_car_1000m.parquet' --od-config 'config\od.yaml' --output 'docs\data\atlas_cap45_results.md'
```

The final command writes the measured comparison to `atlas_cap45_results.md`.
The first command prepares capped edge costs, then rebuilds and checks the
trunk, car grid, connectors, bridges and combined graph; it can be restarted.
Do not invoke the individual layer stages instead: the wrapper also validates
the cap and corrects representational rounding. Preparation copies baseline
inputs into the separate scenario directory; allow sufficient disk space.
The cap45 atlas checkpoints origin batches under `data/interim/od` and resumes
them when rerun with unchanged inputs.
