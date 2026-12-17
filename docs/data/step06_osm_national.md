# National OSM road extraction

Section 8.1. The pass reads each configured France and neighbouring-country PBF
once per state and checkpoints road ways and their nodes in département batches.
The batch label is assigned by the grid lookup of the first way node, not an
exact administrative membership. Batch bounds include all referenced nodes, so
an area also reads batches whose long ways reach its halo. It then applies the
pilot's node-in-simplified-halo rule and retains complete ways and their nodes.
The batch grid uses the existing shared jobs/nature `departments.parquet`,
derived from the 2026 contours; that table must already exist and have no null
department codes. Area clipping still uses the configured pilot contours.
Directed edges are built after the area clip, so crossing ways determine the
same graph-node splits as in the pilot. Duplicate OSM ids across extracts must
agree; conflicting versions fail rather than being silently merged.

Road commands use `config/national_roads.yaml` for their 8 GB, four-thread
DuckDB limit and 2 GB free-physical-memory headroom; the spill cap remains
shared with national OSM. A Windows free-memory check runs at startup, not
continuously, and cannot reserve memory against simultaneous starts. The
`roads_<snapshot year>` lock prevents duplicate road commands for that year;
it is independent of the existing landgrid national lock. There is no global
cap on concurrent passes.
Completed scans, batches, area clips and comparison edges are checkpointed.
Changing the department table invalidates any index and batch checkpoints, but
does not invalidate the PBF candidate scan.
Existing incompatible outputs are not overwritten. Each source and batch has
persistent checkpoints; DuckDB spill is transient. All configured neighbouring
extracts for the snapshot must be present. No downloads are started.

No national pass or d33 comparison was run during development. A synthetic
fixture matched pilot edge keys and lengths, including a way anchored outside
the halo, shared junctions and overlapping source extracts. Real runtime,
disk requirements and peak memory are unmeasured; the older jobs pass took
6,744 s, but its timings are not a road-pass estimate.

For the road pass and comparison, run:

```powershell
python -m mobgrid.osm.national_roads scan --state 2021
python -m mobgrid.osm.national_roads clip --state 2021 --area d33 --compare-pilot
python -m mobgrid.osm.national_roads scan --state 2023
python -m mobgrid.osm.national_roads clip --state 2023 --area d33
```

For other areas use `clip --state <state> --area dXX`. Network-stage integration
in the shared national runner remains frozen until the current runs finish.
The `--compare-pilot` check fails if any directed edge key or length differs.
Each command writes a dated log and summary under `logs/`.
