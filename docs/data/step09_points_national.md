# National representative points

The per-area `points` stage writes core-only point and dropped-cell files under
each area's `data/base/network/{state}/national/core/`. Membership uses the
assembled national origin, jobs and destination owners, including outside
cells, with contour membership for cells without an assembled assignment.
The halo network supplies candidate nodes. Graphs preserve the activity and
transit owners from the area files. Transit uses the national points and
dropped union as occupied cells; empty cells without a national assignment use
contour membership.

The 2026-12-24 repair changes every point fingerprint. The first list below
contains the 43 owners with missing inhabited or flagged cells. A further
46 owners have missing positive-job cells; this conservative audit includes
cells not necessarily outside a contour and includes the previously failed
areas. Rerun both lists, not all areas. National inputs for both states must be
complete and unchanged throughout the run.

```powershell
$required = 'd01 d02 d04 d05 d06 d08 d09 d11 d13 d14 d17 d22 d25 d29 d2A d2B d30 d31 d33 d34 d35 d39 d40 d44 d50 d54 d55 d56 d57 d59 d62 d64 d65 d66 d67 d68 d73 d74 d76 d80 d83 d85 d90'.Split(' ')
$additional = 'd03 d07 d10 d12 d15 d16 d18 d19 d21 d23 d24 d26 d27 d28 d32 d36 d37 d38 d41 d42 d45 d46 d47 d48 d49 d51 d52 d53 d58 d60 d61 d63 d69 d70 d72 d75 d77 d79 d81 d82 d86 d87 d88 d89 d91 d93'.Split(' ')
python -m common.national run --states 2021 2023 --stages points --areas $required --workers 3
if ($LASTEXITCODE -ne 0) { throw 'required area points failed' }
python -m common.national run --states 2021 2023 --stages points --areas $additional --workers 3
if ($LASTEXITCODE -ne 0) { throw 'additional area points failed' }
python -m mobgrid.layers.national_points --state 2021
if ($LASTEXITCODE -ne 0) { throw '2021 points union failed' }
python -m mobgrid.layers.national_points --state 2023
if ($LASTEXITCODE -ne 0) { throw '2023 points union failed' }
python -m common.national run --states 2021 2023 --stages transit_points --workers 3
if ($LASTEXITCODE -ne 0) { throw 'area transit points failed' }
python -m mobgrid.layers.national_transit assemble --state 2021
if ($LASTEXITCODE -ne 0) { throw '2021 transit union failed' }
python -m mobgrid.layers.national_transit assemble --state 2023
if ($LASTEXITCODE -ne 0) { throw '2023 transit union failed' }
```

The audit also found national jobs >= 1 without a destination row (e.g.
2021 cell 1444518826). The point union does not check this landgrid
consistency; have N1 check destination flags against assembled jobs.

Assembly requires all 96 areas and valid area point checkpoints. It writes
`points_200m.parquet`, `points_1000m.parquet`, and their corresponding
`_dropped` files under `data/base/national/{state}/`. It rejects duplicate or
non-core cells and verifies that every inhabited or flagged national cell is
present in either the points or dropped table. Logs and summaries are written
under `logs/`; elapsed time has not yet been measured.

The transit union requires every area checkpoint and rejects duplicate cells
and any overlap with activity or dropped cells. Once both national point and
transit assemblies and area costs are complete, build area graphs, core-origin
grids, trunk links, connectors and cap45 together:

```powershell
python -m common.national run --states 2021 2023 --stages graphs,grids,trunk,connectors,cap45 --workers 3
python -m mobgrid.layers.national_bridges --state 2021
python -m mobgrid.layers.national_bridges --state 2023
```

Each graph stage clips national activity and transit points to the halo,
retains its own points outside that halo, and rebuilds point-enabled graphs.
Grid searches use core origins and retain
halo destinations. Trunk links use the area network; connectors search from
core ramps, while bridge targets include halo ramps. Areas with no trunk or no
core ramps produce empty layers. Cap45 prepares durable baseline and cap45
trunk parts before removing the consumed `_split` files. After cleanup, the
complete cap45 snapshot lets a repeated runner invocation validate and reuse
the finished per-area chain without rebuilding it, provided the graph's
current inputs still match. If they do not, the runner stops and preserves
the old scenario: cap45 preparation cannot automatically overwrite a stale
completed scenario. Restore matching inputs or rebuild in a separate area tree;
do not force a rebuild into the existing scenario.

Bridge assembly checks all area connector checkpoints and retains the fastest
free-flow path for each directed node pair, with deterministic tie-breaking.
The national graph checks below supersede the small Gironde pilot-input
comparison for validation: they compare at least 500 origins per selected
department against all national cell destinations and report inhabited
non-largest components. The old 4-origin/16-destination pilot comparison is
not evidence for the national invariant. None of these commands has yet been
run on real data.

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

### National graph checks

After each state's national graph checkpoint is complete, compare at least 500
resident core origins from each requested department against every national
cell destination. The checker independently assembles the department reference
from its 20 km point/trunk nodes and checkpointed area-owned grid, connector,
bridge and trunk layers. It fails on any slower national pair, lost
reachability, or differing national time when the national shortest path stays
inside the department network. Paths that leave the department may be faster
on the national graph. Run the required mainland, island and component checks:

```powershell
python -m mobgrid.layers.national_car_checks --state 2021 --department 33 --origins 500
python -m mobgrid.layers.national_car_checks --state 2021 --department 75 --origins 500
python -m mobgrid.layers.national_car_checks --state 2021 --department 48 --origins 500
python -m mobgrid.layers.national_car_checks --state 2021 --department 29 --origins 500
python -m mobgrid.layers.national_car_checks --state 2021 --components
```

Repeat the five commands with `--state 2023`. Select `d56` instead of `d29` if
the western coastal coverage is more useful. The comparison covers both
free-flow and configured AM peak costs and all national cell destinations;
the component report lists every non-largest SCC containing inhabited core
cells by department, labels populations below 50 as `<50`, and counts Corsica
and other inhabited islands without grouping their separate components.

The checker is synthetic-tested, but these national commands have not been
run; runtime estimates are not yet measured. The earlier Gironde-only
comparison used four origins and 16 destinations and is not evidence for the
national invariant. No national graph, component or island result is claimed.

## N2b overnight run sequence

Assume the national road/elevation area stages are complete. Start after both
`landgrid.national_assembly` states have completed and the national origins,
jobs, services, nature and destinations are verified. Paste
each `& { ... }` block separately, in order. A nonzero command exit throws and
stops the remainder of that block; continue to the next block only after the
previous phase succeeds. Costs use the configured national free-flow and AM
school-term weekday periods only; the Gironde pilot remains six-period.

The AVATAR series download is a prerequisite if it has not already completed.
It is included below because no national AVATAR download/model has yet been
run. Its rate-limited download may take 12–24 hours by the existing planning
estimate, so this is not guaranteed to fit in one night.

### 1. AVATAR series and model

```powershell
& {
    python -m mobgrid.osm.national_avatar download
    if ($LASTEXITCODE -ne 0) { throw 'AVATAR download failed' }
    python -m mobgrid.osm.national_avatar clean
    if ($LASTEXITCODE -ne 0) { throw 'AVATAR clean failed' }
    python -m mobgrid.osm.national_avatar calendar
    if ($LASTEXITCODE -ne 0) { throw 'AVATAR calendar failed' }
    python -m mobgrid.osm.national_avatar match
    if ($LASTEXITCODE -ne 0) { throw 'AVATAR matching failed' }
    python -m mobgrid.osm.national_avatar model
    if ($LASTEXITCODE -ne 0) { throw 'AVATAR model failed' }
}
```

### 2. Radar preparation and area stage

```powershell
& {
    python -m mobgrid.osm.national_radar_prepare --contours data\raw\contours\2026\communes-5m.geojson.gz --output-directory data\interim\speeds\national\inputs
    if ($LASTEXITCODE -ne 0) { throw 'national radar preparation failed' }
    python -m common.national run --states 2021 2023 --stages radar --workers 1
    if ($LASTEXITCODE -ne 0) { throw 'national radar stage failed' }
}
```

### 3. National speed fits

```powershell
& {
    python -m mobgrid.osm.national_speed_fit --state 2021 --network-config config\network.yaml --area-directory data\interim\speeds\national\2021 --owners data\interim\speeds\national\inputs\owners.parquet --model data\interim\speeds\national\2021\speed_fit.json --report docs\data\step06_speed_fit_national_2021.md --log-directory logs
    if ($LASTEXITCODE -ne 0) { throw '2021 national speed fit failed' }
    python -m mobgrid.osm.national_speed_fit --state 2023 --network-config config\network.yaml --area-directory data\interim\speeds\national\2023 --owners data\interim\speeds\national\inputs\owners.parquet --model data\interim\speeds\national\2023\speed_fit.json --report docs\data\step06_speed_fit_national_2023.md --log-directory logs
    if ($LASTEXITCODE -ne 0) { throw '2023 national speed fit failed' }
}
```

### 4. Area costs

```powershell
& {
    python -m common.national run --states 2021 2023 --stages costs --workers 3
    if ($LASTEXITCODE -ne 0) { throw 'national area costs failed' }
}
```

### 5. Representative points and national unions

```powershell
& {
    python -m common.national run --states 2021 2023 --stages points --workers 3
    if ($LASTEXITCODE -ne 0) { throw 'area points failed' }
    python -m mobgrid.layers.national_points --state 2021
    if ($LASTEXITCODE -ne 0) { throw '2021 points union failed' }
    python -m mobgrid.layers.national_points --state 2023
    if ($LASTEXITCODE -ne 0) { throw '2023 points union failed' }
}
```

### 6. Transit points and national unions

```powershell
& {
    python -m common.national run --states 2021 2023 --stages transit_points --workers 3
    if ($LASTEXITCODE -ne 0) { throw 'area transit points failed' }
    python -m mobgrid.layers.national_transit assemble --state 2021
    if ($LASTEXITCODE -ne 0) { throw '2021 transit union failed' }
    python -m mobgrid.layers.national_transit assemble --state 2023
    if ($LASTEXITCODE -ne 0) { throw '2023 transit union failed' }
}
```

### 7. Per-area baseline and cap45 chain

Keep all five stages in this single runner invocation. The runner completes an
area's graph, grids, trunk and connectors before cap45; after the complete
cap45 snapshot validates, it removes that area's consumed baseline and cap45
`_split` tables before moving to the next area. Grid `.parts` are removed only
after their final outputs match their checkpoints. Do not run baseline grids
for all areas in a separate invocation before cap45.

```powershell
& {
    python -m common.national run --states 2021 2023 --stages graphs,grids,trunk,connectors,cap45 --workers 3
    if ($LASTEXITCODE -ne 0) { throw 'per-area baseline and cap45 chain failed' }
}
```

### 8. Baseline and cap45 bridges

```powershell
& {
    python -m mobgrid.layers.national_bridges --state 2021
    if ($LASTEXITCODE -ne 0) { throw '2021 baseline bridges failed' }
    python -m mobgrid.layers.national_bridges --state 2023
    if ($LASTEXITCODE -ne 0) { throw '2023 baseline bridges failed' }
    python -m mobgrid.layers.national_bridges --state 2021 --scenario cap45
    if ($LASTEXITCODE -ne 0) { throw '2021 cap45 bridges failed' }
    python -m mobgrid.layers.national_bridges --state 2023 --scenario cap45
    if ($LASTEXITCODE -ne 0) { throw '2023 cap45 bridges failed' }
}
```

### 9. National baseline and cap45 trunks and graphs

```powershell
& {
    python -m mobgrid.layers.national_car_trunk --state 2021
    if ($LASTEXITCODE -ne 0) { throw '2021 baseline national trunk failed' }
    python -m mobgrid.layers.national_car_graph --state 2021
    if ($LASTEXITCODE -ne 0) { throw '2021 baseline national graph failed' }
    python -m mobgrid.layers.national_car_trunk --state 2023
    if ($LASTEXITCODE -ne 0) { throw '2023 baseline national trunk failed' }
    python -m mobgrid.layers.national_car_graph --state 2023
    if ($LASTEXITCODE -ne 0) { throw '2023 baseline national graph failed' }
    python -m mobgrid.layers.national_car_trunk --state 2021 --scenario cap45
    if ($LASTEXITCODE -ne 0) { throw '2021 cap45 national trunk failed' }
    python -m mobgrid.layers.national_car_graph --state 2021 --scenario cap45
    if ($LASTEXITCODE -ne 0) { throw '2021 cap45 national graph failed' }
    python -m mobgrid.layers.national_car_trunk --state 2023 --scenario cap45
    if ($LASTEXITCODE -ne 0) { throw '2023 cap45 national trunk failed' }
    python -m mobgrid.layers.national_car_graph --state 2023 --scenario cap45
    if ($LASTEXITCODE -ne 0) { throw '2023 cap45 national graph failed' }
}
```

### 10. National graph checks

The checker covers baseline free-flow and configured AM peak and requires at
least 500 resident origins per department. It currently has no scenario
argument; these checks therefore validate the baseline national graph.

```powershell
& {
    python -m mobgrid.layers.national_car_checks --state 2021 --department 33 --origins 500
    if ($LASTEXITCODE -ne 0) { throw '2021 d33 graph check failed' }
    python -m mobgrid.layers.national_car_checks --state 2021 --department 75 --origins 500
    if ($LASTEXITCODE -ne 0) { throw '2021 d75 graph check failed' }
    python -m mobgrid.layers.national_car_checks --state 2021 --department 48 --origins 500
    if ($LASTEXITCODE -ne 0) { throw '2021 d48 graph check failed' }
    python -m mobgrid.layers.national_car_checks --state 2021 --department 29 --origins 500
    if ($LASTEXITCODE -ne 0) { throw '2021 d29 graph check failed' }
    python -m mobgrid.layers.national_car_checks --state 2021 --components
    if ($LASTEXITCODE -ne 0) { throw '2021 component report failed' }
    python -m mobgrid.layers.national_car_checks --state 2023 --department 33 --origins 500
    if ($LASTEXITCODE -ne 0) { throw '2023 d33 graph check failed' }
    python -m mobgrid.layers.national_car_checks --state 2023 --department 75 --origins 500
    if ($LASTEXITCODE -ne 0) { throw '2023 d75 graph check failed' }
    python -m mobgrid.layers.national_car_checks --state 2023 --department 48 --origins 500
    if ($LASTEXITCODE -ne 0) { throw '2023 d48 graph check failed' }
    python -m mobgrid.layers.national_car_checks --state 2023 --department 29 --origins 500
    if ($LASTEXITCODE -ne 0) { throw '2023 d29 graph check failed' }
    python -m mobgrid.layers.national_car_checks --state 2023 --components
    if ($LASTEXITCODE -ne 0) { throw '2023 component report failed' }
}
```

### 11. Atlas preparation and walk/bike area products

```powershell
& {
    python -m mobgrid.od.national_atlas prepare --state 2021
    if ($LASTEXITCODE -ne 0) { throw '2021 atlas preparation failed' }
    python -m mobgrid.od.national_atlas prepare --state 2023
    if ($LASTEXITCODE -ne 0) { throw '2023 atlas preparation failed' }
    python -m common.national run --states 2021 2023 --stages atlas --workers 3
    if ($LASTEXITCODE -ne 0) { throw 'walk and bike area atlas failed' }
    python -m mobgrid.od.national_atlas assemble --state 2021 --mode walk
    if ($LASTEXITCODE -ne 0) { throw '2021 walk atlas assembly failed' }
    python -m mobgrid.od.national_atlas assemble --state 2021 --mode bike
    if ($LASTEXITCODE -ne 0) { throw '2021 bike atlas assembly failed' }
    python -m mobgrid.od.national_atlas assemble --state 2023 --mode walk
    if ($LASTEXITCODE -ne 0) { throw '2023 walk atlas assembly failed' }
    python -m mobgrid.od.national_atlas assemble --state 2023 --mode bike
    if ($LASTEXITCODE -ne 0) { throw '2023 bike atlas assembly failed' }
}
```

### Cleanup points

- Keep national raw AVATAR files until the `model` command succeeds and its
  summary/checkpoint is verified. Only then may raw AVATAR be removed if space
  is needed; do not remove interim model, matching or checkpoint outputs used
  by later cost stages.
- Keep N1 jobs checkpoints until both `landgrid.national_assembly` outputs are
  verified. Clean them only after national assembly validation; this sequence
  does not remove any jobs checkpoints.
- The per-area network runner performs grid `.parts` and `_split` cleanup only
  at the validated checkpoints described in `atlas_disk_budget.md`. Do not
  manually delete partial batches or splits.

### Expected durations (estimates, not execution results)

| Phase | Best available duration | Basis |
|---|---:|---|
| AVATAR download, cleaning, matching and model | 12–24 h for download; remaining steps unknown | Extrapolated rate-limit planning range for download (not measured); processing has no national timing. |
| Radar preparation and area stage | Unknown | Not measured. The d33 road clip + directed-edge construction/comparison took 34.8 min measured, but that is not radar runtime. |
| Both national speed fits | Unknown | No fit timing measured. |
| Area costs | Unknown | No runtime measured; Gironde's six-period cost output was 399 MiB, not a timing proxy for free-flow + AM. |
| Points and national unions | Unknown | No runtime measured. |
| Transit points and national unions | Unknown | No separate output-size or runtime measure. |
| Per-area graphs/grids/trunk/connectors/cap45 | About 2.1 h for both states for cap45 alone | Extrapolated as 96 × 118 s / 3 workers per state from the measured 118 s Gironde cap45 wrapper; remaining chain time is unknown. |
| Baseline and cap45 bridges | Unknown | No national timing measured. |
| National baseline/cap45 trunks and graphs | About 44 min for baseline trunks in both states; rest unknown | Extrapolated from the measured 13.9 s Gironde trunk build × 96 areas; national merge, cap45 trunks and graph construction are unmeasured. |
| National graph checks | Unknown | No representative timing measured. |
| Atlas preparation and walk/bike | Walk ~1.6 h and bike ~16 min for both states at three balanced workers | Extrapolated from full-product Gironde pilot times; atlas-mode timing and preparation are unmeasured. |

This is not a validated overnight estimate. The AVATAR download alone may take
12–24 hours, while the other unmeasured phases and national checks add unknown
time. Use the dated stage summaries to update estimates as the run proceeds.

### d90 cleanup-resume smoke test (run after merging)

Use the project's `.venv` Python from the repository root. The first area
command processes both states; repeat it unchanged to confirm the completed
graph/grid/trunk/connector/cap45 stages are all reported as reused. The
per-area trunk commands then verify the durable baseline and cap45 parts after
split cleanup. Atlas preparation and walk/bike area products run for both
states.

```powershell
& {
    python -m common.national run --areas d90 --states 2021 2023 --stages graphs,grids,trunk,connectors,cap45 --workers 1
    if ($LASTEXITCODE -ne 0) { throw 'first d90 area chain failed' }
    python -m common.national run --areas d90 --states 2021 2023 --stages graphs,grids,trunk,connectors,cap45 --workers 1
    if ($LASTEXITCODE -ne 0) { throw 'd90 area-chain resume failed' }
    python -m mobgrid.layers.national_car_trunk --state 2021 --prepare-area --department 90 --scenario baseline
    if ($LASTEXITCODE -ne 0) { throw 'd90 2021 baseline trunk part failed' }
    python -m mobgrid.layers.national_car_trunk --state 2021 --prepare-area --department 90 --scenario cap45
    if ($LASTEXITCODE -ne 0) { throw 'd90 2021 cap45 trunk part failed' }
    python -m mobgrid.layers.national_car_trunk --state 2023 --prepare-area --department 90 --scenario baseline
    if ($LASTEXITCODE -ne 0) { throw 'd90 2023 baseline trunk part failed' }
    python -m mobgrid.layers.national_car_trunk --state 2023 --prepare-area --department 90 --scenario cap45
    if ($LASTEXITCODE -ne 0) { throw 'd90 2023 cap45 trunk part failed' }
    python -m mobgrid.od.national_atlas prepare --state 2021
    if ($LASTEXITCODE -ne 0) { throw '2021 atlas preparation failed' }
    python -m mobgrid.od.national_atlas area --state 2021 --department 90 --mode walk
    if ($LASTEXITCODE -ne 0) { throw '2021 d90 walk atlas failed' }
    python -m mobgrid.od.national_atlas area --state 2021 --department 90 --mode bike
    if ($LASTEXITCODE -ne 0) { throw '2021 d90 bike atlas failed' }
    python -m mobgrid.od.national_atlas prepare --state 2023
    if ($LASTEXITCODE -ne 0) { throw '2023 atlas preparation failed' }
    python -m mobgrid.od.national_atlas area --state 2023 --department 90 --mode walk
    if ($LASTEXITCODE -ne 0) { throw '2023 d90 walk atlas failed' }
    python -m mobgrid.od.national_atlas area --state 2023 --department 90 --mode bike
    if ($LASTEXITCODE -ne 0) { throw '2023 d90 bike atlas failed' }
}
```

### Isolated d90/d70 national-network rehearsal

After the national inputs are ready, this runs the partial two-state,
baseline/cap45 rehearsal without writing into the source tree. The selected
departments are d90 and d70; generated layers, atlas products, checkpoints and
reports go under the separate output root. Do not set that root inside the
input tree or use a linked directory. Both areas' graph checkpoints, cleaned
trunk parts, and cap45 layers must be current for both states. The rehearsal
preflights the graph inputs without modifying the source tree. The real-data
rehearsal has not been run.

```powershell
python -m mobgrid.layers.national_rehearsal --input-root C:\work\phd_model --output-root C:\work\phd_model_rehearsal --states 2021 2023 --departments 90 70 --scenarios baseline cap45
```

## Superseded N2b command list

Do not run the following historical command list; it puts cap45 after the
baseline national checks and does not place cleanup within each area's chain.
Use the ordered phase blocks above instead.

The following is the full dependency order. Paste each PowerShell line in order;
each throws immediately when its command fails. Baseline area costs must first
exist from the `costs` stage. All national data runs are user-run only.

```powershell
python -m common.national run --states 2021 2023 --stages costs --workers 3; if ($LASTEXITCODE -ne 0) { throw 'costs failed' }
python -m common.national run --states 2021 2023 --stages points --workers 3; if ($LASTEXITCODE -ne 0) { throw 'area points failed' }
python -m mobgrid.layers.national_points --state 2021; if ($LASTEXITCODE -ne 0) { throw '2021 points union failed' }
python -m mobgrid.layers.national_points --state 2023; if ($LASTEXITCODE -ne 0) { throw '2023 points union failed' }
python -m common.national run --states 2021 2023 --stages transit_points --workers 3; if ($LASTEXITCODE -ne 0) { throw 'area transit points failed' }
python -m mobgrid.layers.national_transit assemble --state 2021; if ($LASTEXITCODE -ne 0) { throw '2021 transit union failed' }
python -m mobgrid.layers.national_transit assemble --state 2023; if ($LASTEXITCODE -ne 0) { throw '2023 transit union failed' }
python -m common.national run --states 2021 2023 --stages graphs,grids,trunk,connectors --workers 3; if ($LASTEXITCODE -ne 0) { throw 'baseline area layers failed' }
python -m mobgrid.layers.national_bridges --state 2021; if ($LASTEXITCODE -ne 0) { throw '2021 bridges failed' }
python -m mobgrid.layers.national_bridges --state 2023; if ($LASTEXITCODE -ne 0) { throw '2023 bridges failed' }
python -m mobgrid.layers.national_car_trunk --state 2021; if ($LASTEXITCODE -ne 0) { throw '2021 national trunk failed' }
python -m mobgrid.layers.national_car_graph --state 2021; if ($LASTEXITCODE -ne 0) { throw '2021 national graph failed' }
python -m mobgrid.layers.national_car_trunk --state 2023; if ($LASTEXITCODE -ne 0) { throw '2023 national trunk failed' }
python -m mobgrid.layers.national_car_graph --state 2023; if ($LASTEXITCODE -ne 0) { throw '2023 national graph failed' }
python -m mobgrid.layers.national_car_checks --state 2021 --department 33 --origins 500; if ($LASTEXITCODE -ne 0) { throw '2021 d33 check failed' }
python -m mobgrid.layers.national_car_checks --state 2021 --department 75 --origins 500; if ($LASTEXITCODE -ne 0) { throw '2021 d75 check failed' }
python -m mobgrid.layers.national_car_checks --state 2021 --department 48 --origins 500; if ($LASTEXITCODE -ne 0) { throw '2021 d48 check failed' }
python -m mobgrid.layers.national_car_checks --state 2021 --department 29 --origins 500; if ($LASTEXITCODE -ne 0) { throw '2021 d29 check failed' }
python -m mobgrid.layers.national_car_checks --state 2021 --components; if ($LASTEXITCODE -ne 0) { throw '2021 components failed' }
python -m mobgrid.layers.national_car_checks --state 2023 --department 33 --origins 500; if ($LASTEXITCODE -ne 0) { throw '2023 d33 check failed' }
python -m mobgrid.layers.national_car_checks --state 2023 --department 75 --origins 500; if ($LASTEXITCODE -ne 0) { throw '2023 d75 check failed' }
python -m mobgrid.layers.national_car_checks --state 2023 --department 48 --origins 500; if ($LASTEXITCODE -ne 0) { throw '2023 d48 check failed' }
python -m mobgrid.layers.national_car_checks --state 2023 --department 29 --origins 500; if ($LASTEXITCODE -ne 0) { throw '2023 d29 check failed' }
python -m mobgrid.layers.national_car_checks --state 2023 --components; if ($LASTEXITCODE -ne 0) { throw '2023 components failed' }
python -m common.national run --states 2021 2023 --stages cap45 --workers 3; if ($LASTEXITCODE -ne 0) { throw 'area cap45 failed' }
python -m mobgrid.layers.national_car_trunk --state 2021 --scenario cap45; if ($LASTEXITCODE -ne 0) { throw '2021 cap45 trunk failed' }
python -m mobgrid.layers.national_bridges --state 2021 --scenario cap45; if ($LASTEXITCODE -ne 0) { throw '2021 cap45 bridges failed' }
python -m mobgrid.layers.national_car_graph --state 2021 --scenario cap45; if ($LASTEXITCODE -ne 0) { throw '2021 cap45 graph failed' }
python -m mobgrid.layers.national_car_trunk --state 2023 --scenario cap45; if ($LASTEXITCODE -ne 0) { throw '2023 cap45 trunk failed' }
python -m mobgrid.layers.national_bridges --state 2023 --scenario cap45; if ($LASTEXITCODE -ne 0) { throw '2023 cap45 bridges failed' }
python -m mobgrid.layers.national_car_graph --state 2023 --scenario cap45; if ($LASTEXITCODE -ne 0) { throw '2023 cap45 graph failed' }
python -m mobgrid.od.national_atlas prepare --state 2021; if ($LASTEXITCODE -ne 0) { throw '2021 atlas preparation failed' }
python -m mobgrid.od.national_atlas prepare --state 2023; if ($LASTEXITCODE -ne 0) { throw '2023 atlas preparation failed' }
python -m common.national run --states 2021 2023 --stages atlas --workers 3; if ($LASTEXITCODE -ne 0) { throw 'area walk/bike atlas failed' }
python -m mobgrid.od.national_atlas assemble --state 2021 --mode walk; if ($LASTEXITCODE -ne 0) { throw '2021 walk assembly failed' }
python -m mobgrid.od.national_atlas assemble --state 2021 --mode bike; if ($LASTEXITCODE -ne 0) { throw '2021 bike assembly failed' }
python -m mobgrid.od.national_atlas assemble --state 2023 --mode walk; if ($LASTEXITCODE -ne 0) { throw '2023 walk assembly failed' }
python -m mobgrid.od.national_atlas assemble --state 2023 --mode bike; if ($LASTEXITCODE -ne 0) { throw '2023 bike assembly failed' }
python -m mobgrid.od.national_atlas national --state 2021 --mode car; if ($LASTEXITCODE -ne 0) { throw '2021 baseline car atlas failed' }
python -m mobgrid.od.national_atlas national --state 2021 --mode car_nature; if ($LASTEXITCODE -ne 0) { throw '2021 long-distance nature failed' }
python -m mobgrid.od.national_atlas national --state 2023 --mode car; if ($LASTEXITCODE -ne 0) { throw '2023 baseline car atlas failed' }
python -m mobgrid.od.national_atlas national --state 2023 --mode car_nature; if ($LASTEXITCODE -ne 0) { throw '2023 long-distance nature failed' }
python -m mobgrid.od.national_atlas national --state 2021 --mode car --scenario cap45; if ($LASTEXITCODE -ne 0) { throw '2021 cap45 atlas failed' }
python -m mobgrid.od.national_atlas national --state 2023 --mode car --scenario cap45; if ($LASTEXITCODE -ne 0) { throw '2023 cap45 atlas failed' }
python -m mobgrid.od.national_atlas_report --states 2021 2023 --scenarios baseline cap45; if ($LASTEXITCODE -ne 0) { throw 'national atlas report failed' }
```

### Duration estimates (not execution results)

- **Measured:** Gironde cap45 layer wrapper, 118 s under load; cap45 car atlas,
  13.2 ms/origin for 6,883 origins. The grid portion was about five times slower
  under load than on a quiet laptop. Gironde walk full-product baseline was
  3.752 ms/origin; bike full-product baseline was 2.603 ms/origin.
- **Extrapolated cap45 area work:** 96 × 118 s / 3 workers ≈ 63 min per state,
  or about 2.1 h for both states. This assumes every area costs as much as d33;
  area sizes vary, so treat it as a rough lower-confidence estimate.
- **Extrapolated trunk:** the prior 13.9 s Gironde trunk build scaled as 96
  equal areas is about 22 min per state, 44 min total. National merge,
  graph construction, bridges and checks have no measured runtime.
- **Extrapolated atlas:** using full-product pilot times as conservative proxies,
  walk is about 2.4 h/state serial (roughly 1.6 h for both at three balanced
  workers); bike is about 24 min/state serial (roughly 16 min for both at
  three workers). Atlas-mode speedups are not measured.
- **Extrapolated national car:** 13.2 ms/origin × 544,000 ≈ 2 h/state and
  scenario. This gives about 8 h for baseline and cap45 car; the long-distance
  nature search has no pilot timing, so 2 h/state is only a same-cost proxy.
  National car graph memory/runtime and car nature remain unknown.
- Costs, baseline area stages, data preparation, graph checks and final report
  have no representative end-to-end pilot timings. Whole-chain duration is
  therefore not established; the proxy totals already exceed a short night.
