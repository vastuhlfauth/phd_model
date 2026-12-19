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

## N2b items 5–6: national runs and estimates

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
