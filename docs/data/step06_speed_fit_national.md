# National free-flow speed fit

Status: **pending**. No national radar observations were matched or fitted.
The national road pass and area networks are not yet available.

Section 8.1 requires a separate fit for each network vintage, including 2023.
Both fits use the configured radar files and the existing pilot fitting rules.
The national report must give group/context training counts, coefficients and
tile-cross-validated errors against Gironde, plus national out-of-fold errors
on Gironde. Counts below the configured disclosure threshold are suppressed.

Synthetic-tested helpers assign observations to exact department cores, match
each owner's points against its full halo network, retain unmatched observations
for reconciliation, pool observations by national edge key, extract N1 activity
cells and score a national fit on Gironde. A point on a shared core boundary
is assigned to the first department code. The helpers reject duplicate
source/point identifiers and duplicate national training edge keys.

Held-out numeric predictors are clipped to their training fold's range during
selection and scoring. The fit helper refits its supplied Gironde feature rows
with the same rule. Previously reported pilot CV errors were unclipped.

The CSV preparation helper streams filtered rows to Parquet with a stable
source-and-row identifier, reusing the pilot's speed and peak filters. It
requires a supplied WGS84 bounding box before transformation to EPSG:3035.

Cross-owner assembly verifies predictors before choosing one representation
per edge, joins targets pooled over all observations, and preserves Gironde
membership for scoring. A separately supplied Gironde feature table retains
its own observations for its comparison fit.

The fit/report stage can consume prepared owner, match and per-area feature
Parquets using `python -m mobgrid.osm.national_speed_fit --help`. It checks
ownership, pools and compares features, writes a state-specific model and
report, and checkpoints both outputs.

Exact unsimplified cores and owned points for all configured radar files can
now be prepared, checkpointed and resumed with:

```powershell
python -m mobgrid.osm.national_radar_prepare --contours data\raw\contours\2026\communes-5m.geojson.gz --output-directory data\interim\speeds\national\inputs
```

Coordinates outside the metropolitan bounding box are excluded before
projection; the summary counts unowned observations inside that box. Do not
use the simplified partition polygons for ownership.

For each area and state, `python -m mobgrid.osm.national_radar_area --help`
describes the explicit inputs. It requires the area's full halo network, a
validated unfitted car-cost checkpoint and N1's national origins and jobs.
If `--costs` is omitted, the area stage builds and checkpoints unfitted car
costs under its output directory; otherwise it validates the supplied costs.
It matches only owned points, retains unmatched points and writes a feature
table if any matched segment has a positive median speed, as in the pilot.
Cross-boundary activity cells are selected from the national tables. Areas
without eligible segments have no feature table; their matches file still
participates in reconciliation. National targets with zero median are excluded
from fitting; Gironde membership comes from matches, including shared edges.

The runner's `radar` stage discovers each area's national network, constructs
unfitted costs if needed and reads the N1 `origins_200m.parquet` and
`jobs_200m.parquet` national assembly tables. Run it only after ownership
preparation, area elevation and complete national landgrid assembly. No national
fit or numeric report has been produced; runtimes are unmeasured.

## Area costs

After both national fits and their checkpoints exist, run:

```powershell
python -m common.national run --states 2021 2023 --stages costs
```

The `costs` stage follows `radar` when both are selected. It reads state-specific
fits and the national peak model from `config/national_costs.yaml`, and the
Gironde peak model from `config/network.yaml` when the national peak is absent.
The speed fit is required; a missing or stale fit fails rather than falling back.
The national origins and jobs tables and elevated core-plus-halo networks must
already be complete. The separate Gironde pilot retains its own models.

Each area's `data/base/network/{state}/national/` contains free-flow car,
active and combined edge costs, six weekday peak-period car costs, peak factors,
and `car_peak_model.json`. The JSON records both model fingerprints, whether
the peak costs are provisional, and whether the area run is complete. Consumers
must reject incomplete outputs. Activity subsets, feature batches, peak-factor
batches and period outputs have individual checkpoints. A costs stage is
rechecked even when its runner success marker exists, so a newly available
national peak model replaces provisional products without `--force`.
Logs and summaries are under each area's `logs/`. Synthetic checks passed; no
area runtime or real-data output has been measured.

## Execution order

National-pass locks are per family and year. Area stages reserve a shared 20 GB
budget (road_edges 8 GB, nature 12 GB, others 6 GB); national OSM retains its
separate 12 GB profile. Wait for the jobs 2024 output before downstream activity
assembly. Resume jobs 2022 and prepare nature 2023 if needed:

```powershell
python -m landgrid.osm.national jobs --year 2022 --resume-candidates
python -m landgrid.osm.national nature --year 2023 --resume-candidates
```

After both national passes complete, finish landgrid area products and assemble
their core cells. Do not fit on a partial assembly:

```powershell
python -m common.national run --states 2021 2023 --stages nature,jobs,destinations --workers 1
python -m landgrid.national_assembly --state 2021
python -m landgrid.national_assembly --state 2023
```

Prepare elevated area networks and owned points, then match the points. Area
elevation extracts BD ALTI per halo, duplicating tiles across areas; raster
coverage and disk use have not been measured. New networks use the configured
20 km network margin around the configured core geography; the road clip and
BD ALTI extraction retain their 50 km
setting, and completed 50 km edge builds are reused. Complete intersecting ways
are retained, including nodes outside the margin. The d03 real-data comparison
and memory measurements remain pending.

```powershell
python -m common.national run --states 2021 2023 --stages road_clip,road_edges,elevation --workers 1
python -m mobgrid.osm.national_radar_prepare --contours data\raw\contours\2026\communes-5m.geojson.gz --output-directory data\interim\speeds\national\inputs
python -m common.national run --states 2021 2023 --stages radar --workers 1
```

Each fit checks all 96 match checkpoints and the complete department coverage
of both national activity tables. Output reports are separate by state:

```powershell
python -m mobgrid.osm.national_speed_fit --state 2021 --network-config config\network.yaml --area-directory data\interim\speeds\national\2021 --owners data\interim\speeds\national\inputs\owners.parquet --model data\interim\speeds\national\2021\speed_fit.json --report docs\data\step06_speed_fit_national_2021.md --log-directory logs
python -m mobgrid.osm.national_speed_fit --state 2023 --network-config config\network.yaml --area-directory data\interim\speeds\national\2023 --owners data\interim\speeds\national\inputs\owners.parquet --model data\interim\speeds\national\2023\speed_fit.json --report docs\data\step06_speed_fit_national_2023.md --log-directory logs
```

The d33 2021 clip **including directed-edge construction and comparison** took
2,087.9 s (34.8 min), with 6.21 GB peak process memory. That is not a clip-only
or an average-area time. Other area stages, fit times and peak memory remain
unmeasured; use runner summaries to estimate national totals after sample areas.
Configured memory is reserved per stage; actual per-worker peak memory remains
to be measured.

## Overnight failure reruns (2026-12-18)

Run these in order, without `--force`:

```powershell
python -m landgrid.osm.national nature --year 2023 --resume-candidates
python -m common.national run --states 2021 2023 --stages road_clip,road_edges,elevation
python -m common.national run --states 2021 --stages nature
```

The first command verifies the complete pending output and only promotes it;
it does not reindex, reassemble or copy batches. Verification includes the
pre-retry input identity, batch files, staged files and totals.

The area runner reuses existing success markers under each area's
`logs/_runner/`; failed/native-crashed or unstarted stages have no marker and
are retried. Dependencies skipped after a failure are retried on the next
invocation, after their prerequisite succeeds or is reused. This is stage
resumption, not verification of output files deleted after a successful stage.
Do not remove markers or use `--force` for these overnight failures.

Default three workers obey the shared budget: two 8 GB road_edges stages may
overlap; two nature stages cannot. An explicit road_edges out-of-memory failure
is retried once at 14 GB after reserving that amount; unrelated failures are
not retried. Waiting and retries are recorded in area logs.

### Isolated d03 margin comparison

The existing 50 km d03 2021 build took 757.5 seconds; its peak memory was not
recorded. The commands below rebuild both margins separately to measure their
elapsed time and process peak working set. They do not overwrite the finished
area network. Run them sequentially with the area runner stopped; each can take
more than two minutes. These standalone measurements use the standalone DuckDB
settings, not the runner's 8 GB reservation. Stop on any nonzero exit.

```powershell
$day = Get-Date -Format yyyy-MM-dd
python -m mobgrid.osm.edges --state 2021 --area national --input-area national_roads --config data\areas\d03\config\network.yaml --pilot-config data\areas\d03\config\pilot.yaml --output-directory data\areas\d03\data\interim\osm\2021\margin_check\50 --force --measure-peak-memory --log "logs\${day}_d03_margin_50.log" --summary "logs\${day}_d03_margin_50_summary.md" --report docs\data\d03_margin_50_report.md
python -m mobgrid.osm.edges --state 2021 --area national --input-area national_roads --network-margin --config data\areas\d03\config\network.yaml --pilot-config data\areas\d03\config\pilot.yaml --output-directory data\areas\d03\data\interim\osm\2021\margin_check\20 --force --measure-peak-memory --log "logs\${day}_d03_margin_20.log" --summary "logs\${day}_d03_margin_20_summary.md" --report docs\data\d03_margin_20_report.md
python -m mobgrid.layers.network_margin_check --previous-edges data\areas\d03\data\base\network\2021\national\edges.parquet --previous-nodes data\areas\d03\data\base\network\2021\national\nodes.parquet --reduced-edges data\areas\d03\data\interim\osm\2021\margin_check\20\edges.parquet --reduced-nodes data\areas\d03\data\interim\osm\2021\margin_check\20\nodes.parquet --contours data\raw\contours\2026\communes-5m.geojson.gz --department 03 --output "logs\${day}_d03_margin_historical_comparison.json"
python -m mobgrid.layers.network_margin_check --previous-edges data\areas\d03\data\interim\osm\2021\margin_check\50\edges.parquet --previous-nodes data\areas\d03\data\interim\osm\2021\margin_check\50\nodes.parquet --reduced-edges data\areas\d03\data\interim\osm\2021\margin_check\20\edges.parquet --reduced-nodes data\areas\d03\data\interim\osm\2021\margin_check\20\nodes.parquet --contours data\raw\contours\2026\communes-5m.geojson.gz --department 03 --output "logs\${day}_d03_margin_fresh_comparison.json"
```

The comparator checks original edge fields for starts in the 2026 département
core, excluding added elevation fields. Outputs count missing, extra and changed
edges and exit nonzero if any differ. The report and fresh 50 km
timing do not reconstruct the original build's unrecorded peak.
After the check, restart the runner without `--force`:

```powershell
python -m common.national run --states 2021 2023 --stages road_clip,road_edges,elevation --workers 2
```
Use the dated runner summaries for actual rerun times; no reliable national
road/elevation/nature timing has been measured. Stop before radar matching and
the next N2a item until the user confirms these reruns pass.
