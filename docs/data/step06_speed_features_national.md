# All-edge speed features

Section 8.1. A synthetic profile identified repeated activity-grid construction
and spatial density joins as substantial costs. The activity table is now
created once per run and shared by batch connections. The 400 m query searches
only the 400 m grid neighbourhood rather than the 4 km neighbourhood; the
distance predicate and the 4 km query are unchanged.

Batch workers share one DuckDB database and its configured DuckDB memory and
thread limits. `config/network.yaml` retains one worker by default; `--workers`
sets within-area concurrency. Synthetic tests compare all directed feature
values with the serial reference and exercise two workers. They do not measure
department-scale performance.

To compare the existing pilot feature file before replacing it, after refreshing
the pilot radar-fit checkpoint under the new fold-clipping rule:

```powershell
python -m mobgrid.osm.speed_features --state 2021 --workers 2 --compare-existing
```

The command fails without replacing the existing feature file if any key,
column or value differs. It also checks matched radar features and writes its
normal dated log and summary. The real d33 equality check and runtime, including
the under-20-minute target, remain unmeasured; no real-data job was run.
The N2a `costs` stage builds checkpointed per-area features from these
helpers and national activity cells; its real-data runtime remains unmeasured.
