# Progress log: networks (steps 6, 8, 9, 10)

OSM extraction, directed edges, elevation, speeds and costs, graphs, O-D.
Newest entry first. Add yours at the top.

### Merge cleanup and point ownership (2026-12-24)

- Merged the national points fixes into the cleanup/rehearsal branch.
  Graph checkpoints retain only persistent point and graph outputs while
  clipping marks core from the area's canonical point and transit files.
- Reuse a completed cap45 chain only when the graph's inputs still match.
  If they do not, fail without modifying the existing scenario; cap45
  preparation cannot automatically overwrite a stale scenario.
- The isolated rehearsal preflights all selected graph checkpoints before
  running consumers and leaves source inputs unchanged.
- Validation: 166 targeted tests passed; Ruff clean. The full gridgraph
  test file was run in two batches after an initial combined run timed out
  at 110 seconds. No real-data rehearsal was run.

### Isolated national rehearsal (2026-12-24)

- Added an opt-in d90/d70 rehearsal for both configured states and baseline
  plus cap45. It runs national bridges/trunk/graphs, car/car-nature atlas,
  walk/bike area products and assembly, a d90 graph check, component reports
  and the final atlas report.
- Real inputs are read from the input root; all products, checkpoints,
  summaries and reports are routed to a separate output root. Partial atlas
  coverage and report origins are explicitly restricted to selected areas;
  normal production coverage remains national.
- Added output-root isolation/path validation and synthetic separate-root
  tests. No real-data rehearsal was run.
- Validation: 67 focused consumer/rehearsal tests passed; Ruff clean.

### Durable trunk-part invalidation (2026-12-24)

- Clean part fingerprints now include surviving input data, trunk-relevant
  settings, and `TRUNK_PART_VERSION`; edits to assembly code and unrelated
  config no longer stale cleaned area parts.
- When a cleaned part is stale, invalidate its durable part markers, baseline
  graph checkpoint, and cap45 record, then fail with a rebuild instruction.
- The runner propagates this failure; the next invocation no longer trusts the
  cap45 snapshot and replays the network stages. Tests cover both scenarios,
  marker invalidation, and retry behavior.
- Validation: 39 focused network/runner tests passed; Ruff clean.

### National split-cleanup consumers (2026-12-24)

- Keep national baseline and cap45 split cleanup; checkpoint durable area trunk
  parts before cap45 removes the split inputs, and assemble the national trunk
  from those parts.
- Graph producer and consumers now agree on the persistent point/graph output
  set; corrected the atlas area graph check to use the same set.
- Keep the bike-grid checkpoint in the baseline snapshot, not cap45's own
  stage list. The cap45 combined graph is built under `scenario=cap45`.
- The runner skips upstream stages on a valid cap45 snapshot, but only skips
  cap45 after both trunk parts validate and split cleanup is confirmed.
- A valid cap45 record with cleanup pending reuses upstream outputs and runs
  cap45's completion path to create missing parts and finish cleanup.
- Audited national bridges, car graph/checks, transit, and atlas marker output
  lists against their producers; none depend on cleaned split files.
- Added the d90 both-state smoke commands to `docs/data/step09_points_national.md`.
- Validation: 53 focused tests passed; Ruff clean. No real-data runs performed.

### National point ownership (2026-12-24)

- Use assembled origin, jobs and destination departments for activity cells;
  reject conflicting owners and include assigned cells outside the contour.
  Graphs mark core from each area's point and transit files, not its contour.
- Transit candidates exclude national activity and dropped cells; otherwise
  empty cells without an assembled owner retain geometric core membership.
- d90 2021 points completed in 63.3 s. Both states' required d90
  cells are covered at both resolutions, with no duplicate cells.
- Restart 43 required-cell owners and 46 additional positive-job owners;
  the latter are a conservative superset of outside-cell owners. Do not
  rerun the remaining areas' points solely because the fingerprint changed.
- Some assembled jobs >= 1 lack a destination row; N1 needs to audit this.
  The national point union's existing coverage and duplicate checks remain.
- Validation: 136 focused synthetic tests passed; Ruff clean.
- Commands and the restart lists are in `docs/data/step09_points_national.md`.

### Points commune geography (2026-12-24)

- Use the jobs EPCI-aware passage resolver and compose configured PLM parents
  through the passage before staging FF premises; retain exact reconciliation.
- Real d27 premises reconciled in 0.85/0.95 s for 2021/2023; its full 2021
  points attempt was terminated at 110 s during nature processing. Real d75
  premises reconciled for both years; d15 code 15141 resolved in both vintages.
- Points fingerprints include `run_points` source and change for all areas.
  Existing outputs of the 89 passing areas remain untouched, but an all-area
  points rerun would rebuild them; re-run only the seven failed areas.
- Tests: 91 passed, 0 failed; Ruff clean.

### National cost feature acceleration (2026-12-23)

- Compute only the terms selected by each national speed model; retain the
  2023 B50 activity term. Peak features apply only to motorway/trunk classes
  and links, retaining the 4 km taper and directional inbound calculation.
- Reuse an exact activity-disc index and a junction spatial index per area.
  Algorithm and model signatures invalidate stale batches; new batches resume.
  Unsupported model terms fail explicitly.
- d90/d33, both states: 411-455 sampled radar segments matched the saved
  densities within 2.2e-14; 30 sampled peak directions per area-state matched
  the scalar model. Speed factors differed by at most 2.3e-16 and peak
  factors by at most 2.7e-15.
- Warm-cache full physical-feature calculations, including input loading,
  exact speed limits and one peak-inbound direction, but excluding Parquet
  writes and cost stages: d90 2.1/3.3 s; d33 7.2/7.7 s (2021/2023).
  End-to-end cost time is unknown.
- Validation: 56 focused synthetic tests passed; Ruff clean.
- Resume with `python -m common.national run --stages costs --workers 3`.

### Radar checkpoint and stale-stage recovery (2026-12-23)

- Shared radar/AVATAR stages log old and new signatures, rebuild stale outputs,
  restore the previous output on failure and resume interrupted work.
- Radar runner markers now validate checkpoint inputs, outputs, model settings
  and compatible code provenance. Matching is retained when only national
  origins/jobs changed; features are rebuilt when eligible.
- Read-only audit selected 15 area-states: d01-d06 in both states, d59 in both
  states and d62 2021. Real d04 2021 completed in 4.9 s with its existing
  match and unfitted costs unchanged; it has no eligible matched features.
- Final-code isolated d04 activity-change check passed in 0.4 s. The remaining
  selection is 14 area-states. No AVATAR computation or output was rerun.
- Validation: 70 focused synthetic tests passed; Ruff clean.

### Radar invalid maxspeed fallback (2026-12-23)

- Non-positive, nonfinite or unparsable limits use the untagged French
  class/context default in car costs and radar matching. New edge parsing
  also treats invalid limits as missing for cycling classification.
- Radar area summaries count invalid tagged directed car edges by joining the
  source ways; absent tags are not included. Direct invocations without ways
  explicitly report the count unavailable.
- d59 2021: both zero-limit directed edges matched missing-limit cost results
  in an isolated 1.5 s real-data check. Source-tag count was 94 including
  other unparsable tags. No radar outputs were rewritten.
- The 192 runner markers have exactly three missing: d59 2021/2023 and d62
  2021. A no-force radar rerun reuses the other 189.
- The running AVATAR process was left untouched. Its station-edge reader
  still needs the invalid-limit fallback after the process finishes.
- Validation: 68 focused synthetic tests passed; Ruff clean.

### N2b overnight command sequence (2026-12-20)

- Added fail-fast PowerShell phase blocks from post-landgrid assembly through
  AVATAR, radar, both speed fits, costs, points, transit, per-area baseline and
  cap45 layers, national graphs/checks, and walk/bike atlas assembly.
- Kept graphs, grids, trunk, connectors and cap45 in one per-area runner chain,
  matching the validated `.parts` and `_split` cleanup points.
- Corrected the stale Gironde comparison note: national 500-origin department
  checks and component reports supersede the small pilot comparison.
- Recorded which timing figures are measured, extrapolated or unknown, and
  where AVATAR and jobs cleanup may occur.
- Documentation-only change; no national commands or tests were run.

### N2b national atlas: remove completed grid batches (2026-12-20)

- The national runner removes car/bike `.parts` after each final grid checkpoint.
- A complete, validated national cap45 build now removes the consumed baseline
  and cap45 `_split` tables; their pre-cleanup fingerprints are retained and
  revalidated, while the pilot split is retained for comparisons.
- Complete cap45 reruns validate and reuse their layer snapshot before cleanup.
- Runner, cap45 and cleanup tests: 41 passed; Ruff clean. No existing data
  files or grid checkpoints changed.

### N2b national atlas: compact split-edge storage (2026-12-20)

- Removed `node_elevations_m` from persisted `_split/edges.parquet`; split
  elevation profiles still drive climb and grade calculations during splitting.
- Retained `node_ids` and `geometry_wkb`, required by grid construction, and
  retained all cap45 inputs until the national cap45 layer checkpoint completes.
- Synthetic graph split tests: 11 passed; Ruff clean. No data files changed.

### N2b national atlas: car-period and storage reductions (2026-12-20)

- Added a national-only configured car-period subset: free flow plus AM
  school-term weekday. Pilot costs and layers still use all six periods.
- National peak factors, cost files, grids, trunk links, connectors, bridges,
  and graphs now accept the selected subset.
- Focused mobility tests: 190 passed; Ruff clean. No real-data runs performed.

### N2b items 5–6: national cap45 and run plan (2026-12-19)

- Added the additive runner `cap45` stage for both states, rebuilding core-owned
  grid, trunk, connectors, bridges and local combined graph from capped costs.
- Added scenario-aware national trunk, bridge and car graph assembly. The cap45
  atlas requires complete area layer snapshots and a current national graph
  provenance fingerprint.
- Added the full ordered PowerShell command chain and measured-versus-
  extrapolated estimates to `docs/data/step09_points_national.md`.
- Focused synthetic atlas, cap45 and runner tests: 100 passed; Ruff clean.
- No Gironde or national real-data runs were started; national outputs and
  checks remain pending.

### N2b item 5: national atlas implementation (2026-12-19)

- Added checkpointed national density and nature boundary-cell maps, core-only
  per-area walk/bike atlas runs, exact-coverage area assembly, and national
  baseline car and long-distance nature atlas commands.
- Atlas searches are time-only; the car nature product contains forest,
  sea-beach and park metrics only. Added a department quantile/null report.
- Enabled both 2021 and 2023 in the O-D state configuration.
- Synthetic atlas/report and national-runner tests: 73 passed; Ruff clean.
- No national data build or real atlas run was started. Commands and pending
  runtime estimates are in `docs/data/atlas_pilot_check.md`.

### N2b item 5: national car graph checks (2026-12-19)

- Added an independent 20 km department graph reconstruction from checkpointed
  area-owned grid, trunk, connector and bridge layers. The checker compares
  500+ resident origins against every national cell in both free flow and AM
  peak, and fails on slower national paths, lost reachability, or mismatches
  where the national path stays inside the area.
- Added an inhabited non-largest-SCC report by department; populations below
  50 are shown as `<50`.
- Synthetic checker tests: 8 passed; Ruff clean. No national or long real-data
  checks were run. Commands and limitations: `docs/data/step09_points_national.md`.

### N2b item 4: cap45 grid resume and atlas guard (2026-12-19)

- Cap-time rounding allows at most `n_edges + 2` float32 ulps, then lifts
  times to the cap; larger violations still fail.
- The existing 49-minute grid checkpoint matches unchanged inputs. A read-only
  check accepts the grid and would lift 53,818 AM values, including tiny
  differences below the previous failure threshold.
- Scenario preparation no longer copies rebuilt car layers; existing copied
  products are marked stale. Atlas requires the completed layer summary and
  a matching combined checkpoint and input snapshot.
- Focused cap45, atlas and runner tests: 81 passed; Ruff clean.
- Gironde cap45 layers completed in 118 s; atlas took 13.2 ms/origin for
  6,883 origins. Every total decreased; most service/nature metrics fell
  35–49% (full range 11.850–49.542%). At most 3 origins increased per metric;
  the maximum was +4,987.297 jobs within 15 min at origin 247603487.
- Nearest beach shortened at 247103442; nearest river shortened at 3 origins.
  Cause confirmed: both grid and connector searches choose paths by free-flow
  time, then sum period costs along those paths. Changed paths can therefore
  lower stored period costs even with every segment capped. This is a known
  approximation; no fix is needed. Details: `docs/data/atlas_cap45_results.md`.

### N2a: Corsican department validation (2026-12-19)

- Common pilot, radar and AVATAR config validators now accept department codes
  01–95 and the string codes 2A/2B; malformed and out-of-range values fail.
- Audited area selection through road edges, elevation/BD ALTI coverage, radar,
  AVATAR zone/matching, costs, points, grids, bridges and national car graph.
  These paths retain department codes as strings; BD ALTI source normalization
  already handles D2A/D2B.
- Focused config, area resolution, BD ALTI and runner tests: 59 passed; Ruff
  clean. Corsican network stages have not yet been rerun.

### N2b item 3: national car assembly (2026-12-18)

- Added checkpointed costed trunk extraction, national overlap validation and
  contraction, and combined-car graph assembly with SCC membership.
- Area model provenance must agree; provisional peak costs are recorded.
- Gironde pilot: 2,010 trunk links match; d33-only sampled graph has 5/64
  slower free-flow pairs (up to 179.297 s) and 10/64 slower AM peak pairs
  (up to 489.323 s), with no reachability differences. A differing pilot
  path leaves and re-enters the core; the full-halo reconstruction matched.
- National coverage, real overlap consistency, island classification and
  national SCC and Gironde checks remain open. Commands, timings and
  limitations: `docs/data/step09_points_national.md`.
- Focused synthetic tests: 12 passed; national runner: 27 passed; Ruff clean.

### N2b item 4: cap45 pilot (2026-12-18)

- Added isolated capped car costs, all six period costs, split costs and a
  reconstructed car-local graph; the wrapper rebuilds and checks the pilot's
  trunk, grid, connectors, bridges and combined graph.
- Car atlas reads the scenario graph but reuses baseline opportunities.
  Its origin batches resume from checkpoints; the comparator reports
  15/30-minute count changes and grid-edge changes.
- On the existing Gironde input, 10,000 sampled contracted arcs reproduced
  their baseline times from 13,831 split-edge members. The 1,542 zero-length,
  zero-time car split edges are accepted.
- Focused scenario, atlas, grid and national runner tests: 176 passed; Ruff clean.
- The full cap45 build and atlas exceed the two-minute command limit; their
  measured cap, elapsed times and count drops remain pending. Commands and
  prior baseline timings are in `docs/data/atlas_cap45_pilot.md`.

### Car atlas early stopping (2026-12-18)

- Car atlas searches can stop after the final count threshold when all nearest
  types are found and the search frontier cannot improve their door-to-door
  times; missing types retain the existing cutoff. Other modes are unchanged.
- Synthetic heap and Dial comparisons cover terminal legs, own cells, strict
  count boundaries and missing types.
- Atlas, O-D, Dijkstra and runner tests: 80 passed, 1 deselected; Ruff clean.
- The full Gironde comparison and new per-origin time remain pending: the
  previous 38.3 ms/origin for 6,883 origins implies over two minutes.
  Baseline-preserving commands are in `docs/data/atlas_pilot_check.md`.

### N2b item 3: national car graph groundwork (2026-12-18)

- Added a time-and-distance CSR constructor for canonical cell and transit
  points, grid edges, trunk links, connectors and bridges; it computes no energy.
- Added synthetic SCC membership and exact selected-pair comparison helpers.
  SCCs are reported, not automatically classified as geographic islands.
- Synthetic helper and runner tests: 30 passed; Ruff clean.
- Item 3 remains incomplete: N2a's national road batches contain ways and
  nodes, not a costed national trunk graph. Area trunk links are contracted
  independently and cannot safely be deduplicated as a national trunk.
- No production assembly, island classification, real Gironde comparison or
  national run was performed. See `docs/data/step09_points_national.md`.

### N2 network memory and margin (2026-12-18)

- Road-edge workers reserve 8 GB, allowing two under the 20 GB runner budget.
  An explicit out-of-memory failure retries once with a 14 GB reservation;
  other failures are not retried. Forced failures cannot leave a success marker.
- New area builds filter complete road ways intersecting the 20 km network
  margin from the unchanged 50 km clip. Existing edge markers remain reusable.
  The margin uses the configured core geography; point and graph halo
  checkpoints include the separate network setting.
- Synthetic tests cover crossing ways, core-start edges and missing nodes:
  151 passed; Ruff clean.
- An isolated comparison checks original core-start edge fields. Fresh 50 km
  and 20 km builds can measure Windows peak working set. Real d03 results
  remain pending: the old 50 km summary records 757.5 s but not peak memory.
  Comparator, edge and runner tests: 51 passed. BD ALTI extraction still uses
  the 50 km pilot setting.

### N2b item 2: core-owned transit (2026-12-18)

- Added the `transit_points` area stage, excluding core activity and dropped
  cells, and a checkpointed national union rejecting duplicate ownership.
- Area graphs clip the national transit union rather than place halo transit
  independently. The grid stages consume those graph points.
- Synthetic tests cover core ownership, exclusion, union and graph clipping.
- National bridge assembly validates area connector checkpoints and retains
  the fastest free-flow path per directed node pair, reporting duplicates.
- The d33 comparison remains pending; no real-data computation was run.
  See `docs/data/step09_points_national.md`.

### N2b item 2: area trunk and connectors (2026-12-18)

- Added checkpointed trunk and connector runner stages, using the separate
  network resources. Connectors search from core ramps; bridges retain halo
  ramp targets. Areas with no trunk or no core ramps produce empty layers.
- Synthetic trunk and runner tests: 51 passed; Ruff clean.
- The isolated d33 pilot-input comparison remains unimplemented. Transit
  points selected independently in overlapping halos may differ physically
  for the same cell; resolve and validate before national assembly.
- No real-data computation was run. Commands and prerequisites are in
  `docs/data/step09_points_national.md`.

### N2b item 2: core points (2026-12-18)

- Added the `points` runner stage and a separate core-only point output.
  Cell-centre membership uses the same department boundary as destinations.
- Candidate nodes and SCCs use the full area network; only core cells supply
  weighted selections. Dropped rows carry `core`; transit is deferred.
- Synthetic tests cover both bike-access cases and runner checkpoint rechecks.
- National assembly checks area checkpoints, unique ownership and coverage of
  inhabited/flagged cells by points or dropped rows. Real assembly is pending.
- The runner `graphs` stage clips national points to the halo, adds transit
  points and builds point-enabled graphs; `grids` uses only core origins.
- Trunk, connectors and the d33 comparison remain pending. No real point or
  network run was made; see `docs/data/step09_points_national.md`.

### N2a item 5: per-area costs (2026-12-18)

- Added the runner `costs` stage after `radar`, with isolated network resource
  settings; existing stages and `config/resources.yaml` are unchanged.
- Each area uses its state's configured national fit, N1 activity cells and
  the national peak model. An absent fit fails; an absent peak model uses the
  Gironde model and marks `car_peak_model.json` provisional.
- Activity, all-edge features, peak-factor batches and individual periods are
  checkpointed. Runner rechecks costs when models change, without `--force`.
- Synthetic area/runner tests cover model selection, missing or stale fits,
  period resumption and provisional-to-national refresh. No real run made.
- Validation: 67 tests passed, including runner tests; Ruff passed.

### N2b cap45 scenario decision (2026-12-18)

- The user approved an exception to section 11.4: cap underlying car edges,
  then rebuild affected layers and the national graph; see `decisions.md`.
- N2a costs and N2b items 2–6 remain pending.

### N2b network resource groundwork (2026-12-18)

- Added separately validated network-stage memory settings; null overrides
  inherit the existing runner default pending peak-memory measurements.
- Existing road, elevation, nature and other stages keep their original resource
  configuration and do not read `config/resources_network.yaml`.
- New-stage reservation and subprocess environment use the same override and
  existing runner budget. No new network stages are registered yet.
- Per-area graph/point/grid/trunk work and items 3–6 remain pending; no pilot
  or national computation was launched.

### N2b item 1: fractional atlas jobs (2026-12-18)

- Fixed rejection and truncation of fractional job allocations: atlas searches
  sum jobs in float64 and write counts rounded to 0.1 as float32.
- Nearest jobs use the configured minimum of one job; service equipment and
  distinct nature-site counts remain integers. Invalid inputs are rejected.
- Synthetic atlas and compute tests passed; the Gironde rerun is still pending.
- Items 2–6 remain dependent on per-area runner integration and active inputs;
  the protected runner and national pipelines were not modified.

### N2b item 1: time-only accessibility atlas (2026-12-18)

- Added `--products atlas`; it records per-origin service/job counts, nearest
  times and distinct nature-site counts without O-D rows or full curves.
- Atlas searches use time only; full-product behavior remains the default.
  Thresholds are strict (`t < minutes`), matching complete step 10 curve bins;
  `--period free_flow` enables the requested car pilot comparison.
- Synthetic acceptance tests: 35 passed across atlas, O-D compute and products;
  Ruff passed. Pylance reported no diagnostics in changed source files.
- The Gironde comparisons and per-origin speed-up were not measured. Existing
  full-product baselines are in `docs/data/step10_od_pilot.md`; commands and
  pending results are in `docs/data/atlas_pilot_check.md`.
- No national run started. Item 2 needs `common.national` runner integration
  and resource/network stage coordination, which the user prohibited during
  active national passes; items 3–6 depend on those outputs.

### N2a item 4: national AVATAR (2026-12-18)

- Added an executable national download with one cached all-operator catalogue,
  shared five/minute limiter, stable monthly chunks and atomic CSV sidecars.
  Interrupted requests resume without repeating completed months.
- Point ownership uses the shared metropolitan 2026 cores; each owner matches
  against its full halo with pilot rules. Operator-prefixed site names avoid
  collisions. Calendars use zones A/B/C and Corse, preserving pilot defaults.
- Monthly cleaning, references, period factors, station-edge features, pooling
  and the national fit are checkpointed. N1 activity subsets include neighbours
  and the full 2 km-shifted 4 km inbound kernel.
- The estimator, candidate features, site folds and Duan smearing are reused.
  Report generation compares national OOF, national-on-Gironde and pilot levels.
  Missing national models select explicitly provisional Gironde for future costs.
- Download command: `python -m mobgrid.osm.national_avatar download`.
  Pacing estimate for the documented 9,787 points: 2,940 requests, 10.2 h;
  allow 12-24 h with transfers/retries. Actual count is logged before downloading.
- No download or real compute started. Runner, resources, edges, elevation,
  BD ALTI, landgrid OSM and nature were not edited while user reruns continue.
- Commands, prerequisites and pending numerical results are documented in
  `docs/data/step12_avatar_peak_model_national.md`.
- Validation: 58 synthetic tests passed in the three touched AVATAR modules;
  Ruff passed, and Pylance reported no diagnostics or syntax errors.

### Overnight stage resumption verified (2026-12-18)

- Synthetic runner tests prove completed stages/states are reused and only
  failed or unmarked stages execute. Both reported native crash codes are
  tested; dependent elevation runs after failed edges recover.
- A missing nature marker reruns only that state. Success-marker reuse is
  stage-level, not validation of files removed after successful execution.
- Run, without `--force`, in this order:
  `python -m landgrid.osm.national nature --year 2023 --resume-candidates`
  `python -m common.national run --states 2021 2023 --stages road_clip,road_edges,elevation`
  `python -m common.national run --states 2021 --stages nature`.
- Commands and memory scheduling are documented in
  `docs/data/step06_speed_fit_national.md`. No real reruns were launched;
  reliable national times still require the resulting summaries.
- Next N2a item remains paused until the user confirms reruns pass.
- Final validation: 66 synthetic tests passed across the five touched modules;
  Ruff passed for all changed Python files. No background jobs were started.

### Windows stage promotions (2026-12-18)

- Every file/directory rename or replace in landgrid and mobgrid uses
  common.fileio's bounded PermissionError retry; non-lock failures still raise.
  BD ALTI directory promotion retries without repeating extraction.
- Complete national pending outputs are verified against input/index signatures,
  all fragment checkpoints, staged file sizes/times and totals before promotion.
  Nature `--resume-candidates` accepts the exact pre-retry assembly identity;
  verification runs before indexing, assembly or copying. Incomplete/stale
  completed outputs fail explicitly. Earlier jobs checkpoint reuse is retained.
- Synthetic tests: 38 passed (fileio, national batches and BD ALTI); no real
  computation or promotion started. Nature 2023 completion command:
  `python -m landgrid.osm.national nature --year 2023 --resume-candidates`.
- The existing nature 2023 pending signature matches the pre-retry inputs;
  the user must run promotion, then confirm the overnight reruns.

### Runner stage memory (2026-12-18)

- Area stages reserve memory from a shared 20 GB runner budget: road_edges
  14 GB, nature 12 GB, other stages 6 GB. National OSM retains its separate
  12 GB profile. Waiting is logged to the area's runner log.
- Reservations cover the entire stage and release on success or failure.
  Synthetic tests verify stage subprocess limits, waiting and budget release.
- User reports all 96 road clips complete for both states; edge/nature native
  crashes and out-of-memory failures require reruns. No real runs started.

### N2a national radar fit orchestration (2026-12-17)

- Added fit input discovery for all 96 areas, checking every match and feature
  checkpoint, input signatures, and both activity tables' department coverage.
- Synthetic tests cover missing coverage and stale features. Real matching,
  numeric fits, per-state reports, runtime and memory remain pending.
- D33 road clip plus edge comparison took 2,087.9 s and 6.21 GB peak RSS;
  this does not isolate clipping or establish an average-area estimate.
- Ordered commands and prerequisites: `docs/data/step06_speed_fit_national.md`.

### N2a radar ownership through the runner (2026-12-17)

- Added area-runner radar input discovery: owned points, elevated halo network,
  unfitted costs and N1 national origins/jobs tables. Explicit input mode is
  retained. Synthetic matching and runner tests pass.
- National jobs and assembled activity tables are prerequisites; no national
  match, fit, completeness check or real timing has been run.

### N2a area edges and elevation (2026-12-17)

- Added runner stages for directed-edge construction and area-specific BD ALTI
  unpacking and elevation. The pilot paths and defaults remain unchanged.
- Edge DuckDB connections now honor runner resource limits instead of replacing
  them with a machine-wide limit. Synthetic runner and edge tests pass.
- Real area runtimes, border/halo raster coverage and disk use remain untested.
  Separate area unpacks duplicate archives' tiles across overlapping halos.

### N2a road clips through the runner (2026-12-17)

- Added a separate `road_clip` runner stage, retaining the existing default
  landgrid stages. Workers use their own configured limits and spill folders.
- User reports national road scans complete for both states, and d33 has
  4,461,184 identical directed edges with no missing, extra or length changes.
- Synthetic runner and road tests pass. Per-area clip times remain unmeasured;
  wait for running national passes before launching area workers.

### N2a radar unfitted-cost prerequisite (2026-12-17)

- Per-area radar preparation can now build its checkpointed unfitted car costs
  from the area's edges when no costs are supplied. Explicit checkpointed costs
  remain supported. Network discovery and national runner integration remain
  pending; no national fit or real timing was run.

### N2a radar preparation logging (2026-12-17)

- Pending stage signatures are written atomically; preparation logs record
  stage builds and reuse alongside radar validation warnings.

### N2a per-area radar inputs (2026-12-17)

- Added checkpointed area matching against full halo networks and fit-feature
  construction from N1 activity subsets, requiring verified unfitted costs.
- Synthetic tests cover ownership, unmatched and empty areas, feature keys and
  checkpoint reuse. Area network discovery and runner integration remain
  pending; no national fit, real timing or d33 comparison was run.

### N2a national radar owner preparation (2026-12-17)

- Added checkpointed preparation of exact unsimplified 2026 département cores,
  configured radar CSVs and combined owned observations, with resume.
- Source IDs remain stable; outside-core points inside the national bounding
  box remain unowned. Outside-box points are excluded and noted in the summary.
- Area matching and predictor orchestration, real runtimes and the national
  fit remain pending. Command: `docs/data/step06_speed_fit_national.md`.

### N2a road batch boundary repair (2026-12-17)

- Road batch indexes use the shared jobs/nature 2026 département table;
  area clipping retains the configured pilot contours.
- Département creation and reuse reject null codes. Existing road PBF
  candidates remain independently checkpointed; the failed index must restart.
- Synthetic road and national-batch tests cover nulls and candidate reuse.
  Real index timing and d33 comparison remain pending.

### N2a all-edge feature optimization, real validation pending (2026-12-17)

- Synthetic profile identified repeated activity-grid work and density joins.
  Build the grid once per run and restrict the 400 m candidate grid to its
  actual radius; the distance predicate and 4 km density are unchanged.
- Added parallel batches sharing a DuckDB database, and an exact keyed
  comparison against existing features before replacement. Synthetic speed
  tests: 10 passed; Ruff clean.
- No real d33 comparison or timing was run; the 20-minute target is unverified.
  Runner integration remains frozen. Command and details:
  `docs/data/step06_speed_features_national.md`.

### N2a national radar fit/report stage (2026-12-17)

- Added a resumable state-specific fit/report CLI for prepared owned points,
  matches and per-area features. It checks reconciliation and shared edges.
- Synthetic national speed-fit tests: 16 passed; no national data were run.
  Exact-core preparation and input orchestration remain pending.

### N2a cross-owner radar features (2026-12-17)

- Added cross-owner predictor consistency checks, one pooled target per edge,
  shared-edge Gironde scoring, and a separate Gironde-only comparison fit.
- Synthetic national speed-fit tests: 15 passed; no real data were processed.
  Exact-core preparation and executable orchestration remain pending.

### N2a radar CSV preparation (2026-12-17)

- Added streaming pilot-filtered CSV preparation with source and input-row
  identifiers. Bounds exclude non-metropolitan coordinates before projection.
- Existing pilot matching uses the same filters; the former matching
  fingerprint is accepted for validated fit-only checkpoints.
- Synthetic radar tests: 18 passed; no national data were processed. Exact core
  preparation and orchestration are still pending.

### N2a radar ownership and fold clipping, incomplete (2026-12-17)

- Added synthetic-tested point ownership, full-halo matching, match-count
  reconciliation, and pooled targets by edge key; duplicate observations and
  duplicate national training edge keys fail. Shared core boundaries choose
  the first department code; outside points remain explicitly unowned.
- Selection and scoring now clip held-out numerical values to each training
  fold's range. The supplied Gironde feature rows are refitted with that rule.
- CSV preparation, cross-owner feature assembly, correct Gironde scoring on
  shared edges, orchestration and executable report remain unimplemented.
  No national fit was run. Synthetic speed-fit tests: 16 passed; Ruff clean.

### N2a road resource isolation (2026-12-17)

- Road commands use an independent snapshot-year lock and their own 8 GB,
  four-thread settings, leaving the active jobs lock and resource config intact.
- A Windows free-physical-memory check requires the road limit plus 2 GB at
  startup. No total pass cap or ongoing reservation is enforced.
- Synthetic resources and road tests: 14 passed; Ruff clean. No pass was run.

### N2a item 1: national road pass (2026-12-17)

- Added snapshot road-way/node scans and grid-indexed département batches with
  the jobs spill cap. Area halos read complete ways from every intersecting
  batch, merge configured neighbour extracts and build edges only after clipping.
- Synthetic test covers cross-batch ways, shared junctions, overlap deduplication,
  conflicting sources, checkpoint reuse and pilot edge-key/length equality.
  Real d33 comparison and national passes remain unrun; runtime is unmeasured.
- Commands and caveats: `docs/data/step06_osm_national.md`. N1 runner integration
  remains frozen. Synthetic road module: 1 passed; Ruff clean.
- User clarified item 2: clip held-out predictors to training-fold ranges during
  selection; recompute Gironde CV under the same rule for comparison. The pilot's
  previously reported CV errors were unclipped. Item 2 remains pending.

### N2a item 2: national radar fit groundwork, incomplete (2026-12-17)

- Added synthetic-tested pooling and the existing tile-CV fitter, national
  out-of-fold Gironde scoring, comparison report rendering, and bounded activity
  subsets from N1 national origins/jobs tables, including adjacent departments.
- Section 8.1 requires separate fits for 2021 and 2023. No real data were run.
- Area-core radar matching and national feature assembly are not implemented;
  item 1's national road pass and area networks remain unavailable. Therefore no
  national fit, numerical comparison, run command or runtime estimate exists yet.
- Open: pilot held-out numeric predictions are not clipped to fold training
  ranges, unlike the section 8.1 prediction rule. Groundwork reuses pilot CV;
  resolve this discrepancy before producing the fit or its comparison.
- Synthetic tests: 6 passed; Ruff clean. See `docs/data/step06_speed_fit_national.md`.

### N2a: national edge comparison groundwork, incomplete (2026-12-17)

- Added an exact, order-independent directed edge-key and length comparator.
  Synthetic tests: 5 passed; Ruff clean. No d33 comparison was run.
- The national road scan, département batches, foreign-halo merge, and elevation
  decision are not implemented. Build whole area ways before splitting edges:
  graph nodes depend on all intersecting ways. Runner integration remains frozen.
- No road-pass command or defensible runtime estimate is available yet.

### N2a: national extraction scope, incomplete (2026-12-17)

- The user confirmed that the national road extraction must include Corsica,
  as required by section 4.3. Updated the existing national study polygon
  and invalidated its old area cache without invalidating the pilot cache.
- Synthetic extraction tests: 7 passed, one pilot deselected; Ruff clean.
- This is not the requested national road pass: partitioned extraction,
  foreign halos, elevation, radar fitting, AVATAR download/model, national
  costs, area checks and runtime estimates remain unimplemented.
- N1's runner accepts only landgrid stages; adding network stages to it
  requires `packages/common/national.py`, which is frozen during the runs.
- Section 8.1 requires a separate speed fit for each network vintage.

### Step 10 W1: walk layer in the O-D engine (2026-12-17)

- Branch `step/mobgrid-walk`. `mobgrid.od --mode walk` reuses the step 10
  search and products on `foot.npz` at 200 m, 2,700 s, free_flow only.
  Module `mobgrid/od/walk.py`; config keys `walk_*` in `config/od.yaml`.
- O-D stored in full (every reached point cell); curves for jobs, 12 groups and
  population; nearest for 17 service groups and 4 nature classes (stop classes
  wait for the PT build). Door-to-door = network, 74 kg.
- Origins: 55,256 Gironde 2021 resident cells (59,345 flagged resident points
  include the halo and 2023-only cells). 32,602 cells share a foot node with
  another cell: they get zero-cost alias nodes in an in-memory search graph.
- Self pair: 104.3 m x origin median detour, applied at settlement. Detours
  come from a pre-pass (about 4.6 ms/origin), cached in
  `data/interim/od/.../mode=walk/walk_intra_detour.parquet`; neighbours with
  zero network or straight distance are ignored; fallback = pilot median.
- Smoke on real data: about 5.8 ms/origin for the main search, so the pilot
  takes about 10 minutes: not run here. Sampled maxima fit uint16.
- `validate` includes walk when its output exists; `report` writes
  `step10_od_pilot.md` and `step10_walk_pilot.md`. Tertiles are now
  low/middle/high; `step10_od_pilot.md` regenerated from stored outputs.
  Run summary: full table first, then per-period sections.
- Not touched: `gridgraph_compare.py` still words its tertiles sparse/
  intermediate/dense.
- Run: `python -m mobgrid.od run --state 2021 --area pilot --mode walk`, then
  `validate`, then `report` (same `--state 2021 --area pilot`).
- Pilot run by the user on 2026-12-16: 55,256 origins, 3.75 ms per origin,
  validation passed, 436 origins on the detour fallback.

### Steps 6 and 12 confirmed with the committed code (2026-12-16)

- User completed and reviewed the full 2021 pilot rebuild through step 10.
  The comparison's literal "changed" verdict is rounding only, not a stale
  implementation: car edges differ by at most 0.33 s from fourth-decimal
  refit changes, routes by +0.04 to +0.24 s, car O-D by one 10 s storage unit.
- Points differ only in `distance_to_weighted_centre_m` (at most 2e-8 m).
  Foot/bike graphs differ only in `member_edge_rows` after source row reorder.
  Active costs, bike grid, bike O-D and density classes are identical.
- Steps 6 and 12 have no pending reruns. Regenerated step 6/9/10/12 reports
  and `step06_12_rerun_check.md` are committed; step 9 includes the transit
  points introduced on 14 December.
- Known issue: graph membership stores row positions into `edges.parquet`;
  rewrites can reorder them. Migrate to stable edge keys in future, not here.
- Keep `data/interim/pre_rerun_1215` in place. The 2-minute parking sensitivity
  in `data/results/od_sensitivity/` predates the rebuild and was not rerun.
- Documentation/report closure only; no new tests or computations required.

### Steps 6-12: signed deltas for stored O-D costs (2026-12-16)

- The user's post-rebuild comparison failed when a uint16 O-D cost decreased:
  DuckDB subtracted unsigned operands before converting the result to double.
- Cast both operands before subtraction, shared by overall and distance-band
  summaries. Stored data, units and changed-row detection are unchanged.
- Synthetic tests now use actual uint16 time/network-time/distance columns,
  exercising decreases and increases; the decrease reproduced the exact error.
- Focused comparison tests: 13 passed; Ruff and Pylance clean.
- No real comparison or rebuild was run. User-generated reports remain
  untouched; rerun the comparison command to generate its pending report.

### Step 6: all-edge features consume the fit baseline (2026-12-16)

- The user's rebuild reused elevation, built the unfitted baseline in 620.2 s,
  and matched/refitted in 99.9 s, then stopped before all-edge computation.
- Root cause: training recorded unfitted baseline costs, but `speed_features`
  fingerprinted production car costs. The saved training checkpoint matches
  exactly when checked read-only against its actual baseline inputs.
- Added validated `speed_features --baseline-costs` and passed the same path
  as matching in the rebuild script. Default production mode is unchanged;
  baseline mode cannot be combined with the context-only refresh.
- Synthetic production/baseline, resume and stale-baseline checks: 4 passed;
  Ruff clean. No checkpoint re-signing or real computation was performed.
- Rerun the corrected script; rebuild and comparison remain pending. The
  user's generated radar report and existing backups were left untouched.

### Steps 6 and 10: pilot rebuild PowerShell and density (2026-12-16)

- Fixed elevation stderr capture under Windows PowerShell 5.1; the reuse
  message and native exit code remain mandatory before proceeding.
- Replaced .NET file-copy and stopwatch calls with cmdlets for constrained
  language mode; synthetic checks confirmed stderr capture and copy mtime.
- Added cell-density rebuild after points, preserving its existing backup;
  the rerun report compares density classes and lists changed/missing cells.
- The cell list is explicitly requested even when fewer than 50 change; other
  aggregate small-count suppression remains unchanged.
- No rebuild or backups were run; pilot products and report remain pending.

### Steps 6, 9, 10 and 12: pilot rerun comparator (2026-12-16)

- Extended `mobgrid.osm.rerun_check` to compare saved car costs/routes and
  downstream active costs, graphs, points, grids, trunk products and O-D files.
- Exact checks use unordered Parquet rows and graph-array values. Changed
  products report paired time deltas; O-D time deltas are split by saved
  distance band. Missing backups are reported as not compared.
- The report is written to `docs/data/step06_12_rerun_check.md`. Nine focused
  synthetic tests pass; Ruff and Pylance diagnostics are clean.
- No backups, comparison, or real-data rebuild was run. The user's script
  command and comparison command remain to be run; the 2-minute parking
  sensitivity predates the rebuild and remains untouched.

### Steps 6, 9 and 10: ordered pilot rebuild script (2026-12-16)

- Added `scripts/rebuild_pilot_2021.ps1` with an exit-code gate and elapsed
  time for every stage. It requires the elevation CLI to report reuse.
- Step 0 backs up missing outputs and preserves modification times; existing
  snapshots are never overwritten. Different existing snapshots are retained
  and current copies go under `current_before_rebuild`.
- Rebuild includes baseline/matching, fit/features/costs, AVATAR, base and
  split-point graphs, trunk-boundary nodes, both grids, comparisons, trunk and
  combined graph, and bike/car O-D through survey check. No landgrid or
  parking-sensitivity stage is included.
- Own-cell connectors regenerate bridge links; block-5 transit connectors are
  built separately for the selected combined graph.
- Script parsed without executing it. No backups or real-data stages were run.

### Step 6: current-edge unfitted routing baseline (2026-12-16)

- Added `costs --prepare-fit-baseline`: checkpoint no-fit car costs from the
  current elevated edges, rebuild sampled comparison routes on a fresh graph,
  and record edge, node, cost and routing-graph provenance.
- Radar matching accepts `--baseline-costs` and validates its edge/config
  checkpoint; the ordinary route still validates the production car costs.
- Step order: elevation; prepare baseline; radar match and fit against its
  no-fit costs; build features; fitted car and active costs; AVATAR model/apply.
- Synthetic stale/fresh baseline and cost tests: 17 passed; Ruff clean.
  No real-data command was run. Backup/script and downstream rebuild remain.

### Steps 6 and 12: report-independent checkpoints; rebuild pending (2026-12-15)

- Elevation and peak-apply checkpoints ignore legacy report signatures; touching
  their reports no longer invalidates matching data checkpoints. The old
  elevation signature matches current data; the peak-apply input is stale.
- Separate jobs checkpoint fixes cover seven landgrid stages and their
  downstream validators. No landgrid run is part of the pilot rebuild.
- An unfitted cost baseline must be built from current elevated edges, with
  its real provenance, before radar matching and refitting. The existing radar
  command currently requires the stale production car checkpoint; a safe
  bootstrap and replacement of the stale routing baseline remain unimplemented.
- No additional backup, rebuild script, downstream comparison or real-data
  rebuild has been completed. Do not run the earlier command sequence.
- The 2-minute parking sensitivity in `data/results/od_sensitivity/` predates
  the eventual rebuild and must not be rerun as part of it.
- Synthetic checkpoint tests: 59 network and 92 landgrid passed; Ruff clean.

### Steps 6 and 12: car-cost rerun blocked by stale checkpoints (2026-12-15)

- The user backed up the prior costs and ran radar matching/fit (317.8 s)
  and all-edge features (3,541.8 s). The cost stage then rebuilt elevation
  and replaced the edges and nodes, invalidating those feature checkpoints.
- My earlier command order failed to preflight elevation; it must not be
  repeated unchanged. Existing car costs and their checkpoint are also stale.
- The saved no-fit routing baseline fingerprints older edges, nodes and car
  graph. A correct recovery must rebuild it rather than reuse it.
- The peak-model command was interrupted after writing period factors; peak
  apply did not complete. The model, apply and comparison remain pending.
- The active-cost checkpoint is stale too; an ordinary cost rebuild would
  regenerate walk/bike costs. Preserve those outputs and resolve scope before
  any such rebuild. The pre-rerun backup lacks `active_costs.parquet`.
- The generated radar report is an uncommitted user output and was preserved.

### Step 10: pilot closed at the provisional 5-min default (2026-12-15)

- Provenance resolved: the car outputs computed with 2 min dense parking were
  moved, uncommitted, to `data/results/od_sensitivity/parking_dense_2min/`, as
  the `emp_conditional_lower_bound` sensitivity run.
- The user reran the four car periods at the 5 min default, validated them
  (50 origins per mode and period, all passed) and regenerated the pilot
  report and the survey check. A 2,000,000-row AM sample joined to the
  sensitivity run differs by exactly 3 min of terminal time on 3.4% of pairs
  (dense destinations) and by 0 elsewhere.
- Car search: 137 ms/origin in free flow (81 ms in the first run, probably
  machine load), 87 AM, 87 interpeak, 111 PM.
- Spec section 9.6 records the provisional values, the conditional EMP fit
  and the move of terminal-leg calibration to after section 10.4.

### Step 10 S10d: conditional fit, not calibration (2026-12-15)

- Restored provisional dense parking of 5 min; retained the 2 min conditional
  fit under `emp_conditional_lower_bound`. The parking-calibrate command stays.
- Defer the survey comparison and terminal-leg calibration until the section
  10.4 mobility model produces simulated chosen trips; mode and destination
  selection make the present comparison conditional.
- The user's subsequent car run and validation completed for four periods.
  The modified pilot report states 2 min dense parking, and one existing AM
  dense-to-dense O-D pair has 3.67 min terminal time, consistent with 2 min
  parking plus 1.7 min walking, not the restored 5 min default.
- Existing outputs and the user's modified pilot report were left untouched;
  no O-D search was run. Their suitability as 5 min outputs is not established.
- Focused synthetic tests: 35 passed; Ruff clean.

### Step 10 S10d: calibrated parking applied (2026-12-15)

- The user's stored-output fit completed in 14.0 s over six groups and
  18,025 pairs. Unconstrained optima: 0.5 min weighted, 1.75 min unweighted;
  both constrained fits select the intermediate-class floor of 2.0 min.
- Set dense parking to 2.0 min; retain the former 5.0 min Shoup value as
  validated legacy configuration. Other density classes are unchanged.
- Committed the calibration report and objective figure. Its section 1–4
  tables remain the pre-calibration baseline until the user's car rerun.
- Focused synthetic tests: 35 passed; Ruff clean. Energy configuration changes
  invalidate the O-D fingerprints; no real car searches or reports were run.
- User must rerun the four car periods, validate, report and survey-check;
  before/after accessibility and survey comparisons remain pending.

### Step 10 S10d: calibration time conversion repair (2026-12-15)

- The user's calibration failed after 3.5 seconds: DuckDB overflowed when
  multiplying a stored `uint16` time by the decimal minutes conversion.
- Cast both stored and network times to double before conversion. Synthetic
  production-typed values reproduce the error before the fix and pass after it.
- Focused calibration tests: 4 passed; Ruff clean. No real calibration rerun.
- Run `python -m mobgrid.od parking-calibrate --state 2021 --area pilot` and
  return its summary; the configuration and subsequent runs remain pending.

### Step 10 S10d: stored-output fit implemented (2026-12-15)

- Added a resumable dense-parking grid fit using weighted EMP commune-class-1
  targets, local model classes and unweighted or residents × jobs pairs.
- Independently rounded network and total times can differ by 10 seconds after
  reconstructing terminal legs; verify that bound and adjust the stored total
  for candidate dense-destination parking.
- Synthetic tests cover reconstruction, weighted targets, the constraint,
  output generation and checkpoint reuse: 18 passed; Ruff clean. No real
  calibration was run.
- Run `python -m mobgrid.od parking-calibrate --state 2021 --area pilot`.
  Timing is unknown; the run writes its dated log and summary under `logs/`.
  Return the summary before changing `config/energy.yaml` or running the car
  searches; fitted values, after gaps, and all four reruns remain pending.

### Step 10 S10d: calibration decision recorded (2026-12-15)

- Committed the existing S10c report and figure. Recorded the requested S10d
  objective, model weights, search grid, floor and survey-only commune class.
- The fit, four optima, objective curve, configuration change and after
  comparisons are pending. Calibrations and long real-data scans must be run
  by the user; the preceding survey report scan exceeded 105 seconds.
- Section 9.6 currently specifies about 5 minutes for dense parking; the
  approved calibration would replace that default, but the spec is read-only.
- No O-D products or checkpoints were changed, and no tests were run.
- After the fit and configuration change, not before, run in order:
  `python -m mobgrid.od run --state 2021 --area pilot --mode car`,
  `python -m mobgrid.od validate --state 2021 --area pilot`,
  `python -m mobgrid.od report --state 2021 --area pilot`, and
  `python -m mobgrid.od survey-check --state 2021 --area pilot`.
  The previous car search took 9–10 minutes per period, excluding other work;
  timings for validation and reporting are unknown, and the previous survey
  report scan exceeded 105 seconds.

### Step 10 S10c: survey report corrections (2026-12-15)

- Fixed period keys in comparisons and figure series; AM, interpeak and PM now
  match their full model period names, with free flow alongside interpeak.
- Added weighted means to duration/speed and density comparisons, and interpreted
  residents × jobs ratios by scope, period and configured distance group.
- Placed survey commune codes and model local classes in adjacent columns for
  orientation only; neither classification is substituted for the other.
- Focused tests: 14 passed; Ruff clean. A corrected report run exceeded the
  105-second guard and was stopped; existing report/figure were not overwritten.
  The user must run `python -m mobgrid.od survey-check --state 2021 --area pilot`.

### Step 10 S10c: comparison report pipeline (2026-12-15)

- Added validated survey-check filters, periods, bands and output paths; added
  the `survey-check` CLI, weighted comparison tables, all-tile model inputs,
  local-class summaries and a three-panel figure writer.
- The report keeps EMP commune classes survey-only and reports model pairs
  both unweighted and residents × destination-jobs weighted.
- Excluded survey-only config from O-D fingerprints so existing free-flow/AM
  checkpoints remain reusable. Focused tests: 28 passed; Ruff clean.
- No new O-D search or data-backed report scan was run; both may exceed the
  two-minute limit. Run periods, validation and report generation remain.

### Step 10 S10c: model-side O-D summaries (2026-12-15)

- Added model O-D aggregation for the configured 2021 pilot periods, using
  network distance for bands and door-to-door time for duration and speed.
- Reports unweighted pairs and origin-residents × destination-jobs weights;
  terminal-time shares are grouped by the model's local origin density class.
- Synthetic checks prove model rows expose local classes, not
  `DENSITECOM_ORI`; focused tests: 6 passed; Ruff clean.
- No real O-D partitions were scanned. The report/figure and long searches
  remain pending.

### Step 10 S10c: EMP survey inputs (2026-12-15)

- Added the documented `K_DEPLOC` origin country/region and trip weekday
  fields to the EMP data page; `REG_ORI` identifies Nouvelle-Aquitaine.
- Survey rows use weekdays, car-driver modes 3.1/3.3, `POND_JOUR`,
  positive duration, 1–80 km and the section 9.9 130 km/h cap.
- Synthetic period, band, weighted-quantile and survey-scope tests: 5 passed;
  Ruff clean. A local scan confirmed all region/period/band groups are present.
- EMP commune density is retained only on survey rows. Model aggregation and
  report remain to be implemented; no O-D products were read.

### Step 10 S10c: school-term car periods (2026-12-15)

- Added the AVATAR interpeak and PM school-term periods to the O-D config.
- Made checkpoint fingerprints period-specific so adding periods does not
  invalidate existing free-flow and AM products.
- Migrated 24 verified free-flow and AM checkpoint markers (12 per period);
  all 24 now match the period-specific fingerprint and their outputs are intact.
- Focused config/computation tests: 18 passed; Ruff clean. No real searches.
- Next: implement the EMP duration check, model summaries, report and figure.

### Step 10 S10b: intra-cell nearest-ranking repair (2026-12-14)

- The user's density, bike and car runs completed; validation failed for car
  origin 241503494. The origin's forest count exhausted k+2 before its
  intra-cell time was substituted, discarding a faster neighbouring forest.
- Apply self-trip time, distance and energy during product recording, before
  nearest candidates are pruned. Preserve bike energy-component serialization.
- Bounded searches of the failing origin match brute-force nearest rankings
  in both car periods; the nearest forest is cell 241603494.
- Focused O-D tests: 30 passed; Ruff clean. No full pilot job run here.
- Regenerate bike and car products, then rerun validation and the report.

### Step 10 S10b: density coverage and stale-report repair (2026-12-14)

- The user's density build succeeded, but bike, car and validation stopped:
  the density target union omitted 3,692 pilot points, including 262
  destination-role points. Both graphs' cell IDs are covered by points.
- Density targets now include all representative points, evaluate the step 6
  measure at their EPSG:3035 `x`, `y`, and use cell centres only for other
  source cells without a point. Rebuild density before rerunning searches.
- One pilot car origin has only zero-length adjacent edges. Use adjacent edges
  of zero-cost-connected adjacent cells as an explicit warned proxy; verified
  both car periods for that origin. Runs and validation remain pending.
- The report rejects run summaries older than the density product, preventing
  pre-S10b O-D schema from being used after failed runs.
- Bounded pilot target check: 32,958 targets, no missing graph cells or point
  coordinate mismatches. Focused tests: 28 passed; Ruff clean.

### Step 10 S10b: expanded pilot report (2026-12-14)

- Added the Gironde density-class thresholds/shares, configured leg times and
  energies, jobs accessibility with and without legs, and nearest medians.
- Added car median stored trip energy per network kilometre by period and
  intra-cell time/distance summaries by local class.
- Synthetic report tests: 5 passed; Ruff clean. Pilot reruns and report output
  remain pending because the real searches exceed the two-minute limit.

### Step 10 S10b: intra-cell trips (2026-12-14)

- Added the configured 521.4 m mean random-point distance, scaled by the
  median detour of each origin's outgoing `adjacent` grid edges; median edge
  speed supplies network time, with configured terminal legs at both ends.
- Replaced the origin's zero-network self product in O-D rows, curves and
  nearest rankings. Car energy uses the intra-cell period/free-flow ratio;
  bike energy uses the median edge components.
- The seeded validator independently derives intra-cell costs from edge
  medians and checks self rows, curves and exact nearest ordering.
- Focused O-D tests: 28 passed; Ruff clean. No real-data runs.

### Step 10 S10b: path-dependent car energy (2026-12-14)

- Added accumulated `time_ff_s` to car period searches. Driving energy now
  uses the configured linear rate interpolation on the full path's
  period/free-flow time ratio, clamped at `rho_max`; free flow uses `r_free`.
- Product energy bins, nearest costs and O-D rows include the path-dependent
  drive energy. Validation independently recomputes the ratio and energy from
  period and free-flow labels.
- Synthetic tests distinguish whole-path from per-edge ratios and verify rho
  clamping. Focused tests: 37 passed; Ruff clean. No real-data runs.

### Step 10 S10b: terminal legs in O-D products (2026-12-14)

- Added the configured local-class car walk split and destination parking
  search, and one-minute bike handling legs at both ends. Retained the
  rejected household/apartment times under `legacy` for sensitivity checks.
- O-D rows, curves and nearest rankings use door-to-door time and energy;
  cutoffs apply to total time. O-D output stores `network_time_10s` alongside
  total time. Nearest products re-sort destinations by total time, preserving
  exact rankings after destination offsets.
- Validation independently adds terminal offsets to settled network labels
  and brute-sorts nearest destinations; focused synthetic tests cover shifted
  bins, cutoff, reordering, density alignment and leg energies.
- Focused OD and dependent tests: 73 passed; Ruff clean. No real-data jobs run.
- Next: implement path congestion energy, intra-cell trips and the full report;
  then build density and rerun bike and both car periods locally.

### Step 10 S10b: local density classes (2026-12-14)

- Added the four-class 1 km density product using the step 6 4 km activity
  measure at each cell representative point; the shared density function now
  serves both step 6 speed fitting and this product.
- Configured local activity cutoffs of 2,200, 435 and 50 per km², all marked
  `TODO(confirm)`. No commune-scale classifications enter the model.
- Added Gironde residents/cells share reporting and threshold/equivalence tests.
  Focused tests: 21 passed; Ruff clean.
- No real-data job run. Build the state product with
  `python -m mobgrid.od density --state 2021`; the report needs that output.

### Step 10 S10a: bike pilot completed (2026-12-14)

- Read the user's completed `2026-12-14_od_2021_pilot_bike_summary.md` only.
- Bike free flow: 6,883 origins; 96.304 s search time, 13.992 ms/origin.
  All 6,883 searches hit the configured cutoff.
- Energy unit stays at 0.1 kJ; zero overflow rows. Maximum curve-bin indices:
  time 59, distance 60, energy 163.
- Outputs: O-D 1,259,112 rows / 11.651 MB; curves 13,394,897 rows / 55.587 MB;
  nearest 253,460 rows / 1.702 MB.
- Car free flow and AM, seeded product validation and aggregate report remain
  pending. Next: `python -m mobgrid.od run --state 2021 --area pilot --mode car`.
- Documentation only; no tests or real-data jobs run by the assistant.

### Step 10 S10a: signed bike energy-component storage repair (2026-12-14)

- The user's bike search finished its raw tiles but failed on finalization:
  unsigned conversion rejected a negative body-energy component.
- Read-only inspection of 12 saved tiles (1,259,112 O-D rows) found 298
  negative-component rows, minimum -22.866 kJ, with no non-finite components.
  This is valid signed downhill work under section 9.7, not rounding noise.
- Store both bike parts as signed int16; retain unsigned total energy and the
  shared Parquet energy-unit metadata. Include both signed bounds in unit
  selection and component-overflow rows in the reported overflow count.
- Synthetic regressions cover signed downhill parts, both int16 bounds,
  invalid values and unit widening when total energy alone would fit.
- Before repair: 5 failed, 4 passed; after: 9 passed, 0 failed. Ruff and
  Pylance syntax checks clean. Three real failing rows finalized correctly
  at 0.1 kJ in temporary storage; temporary outputs were removed.
- No real searches or upstream writes; saved checkpoints are untouched.
  Storage-source fingerprints change, so the normal rerun regenerates tiles.
  Rerun bike without `--force`, then continue car, validation and report.

### Step 10 S10a: upstream input filename and population repair (2026-12-14)

- Bike startup requested nonexistent `jobs_2021_1000.parquet`; the actual
  configured step 4/5 output is `jobs_2021_1km.parquet`.
- Reused the step 5 destination input resolver for jobs, services and nature.
  Schema-only inspection also confirmed that 1 km origins store `individuals`,
  not `ind`; repaired both resident selection and population curve loading.
- Added synthetic path checks for both modes and resident-selection tests
  covering zero population, transit roles, absent nodes and outside centroids.
  Updated the product-loading fixture to the upstream population schema.
- Tests first: 5 failed, 3 passed before repair; 8 passed, 0 failed after.
  Ruff clean. Read-only path checks pass for all inputs in both modes.
- No real searches, downloads or upstream writes. Rerun the same bike command
  without `--force`; real timings and the aggregate report remain pending.

### Step 10 S10a: O-D pilot implementation (2026-12-14)

- Implemented checkpointed exact heap searches for 2021 Gironde car
  (`free_flow`, school-term AM) and bike, with long O-D, curve and
  equipment-ranked nearest Parquet products partitioned by configured tiles.
- Validation samples 50 origins per mode/period (seed 2021) and compares the
  saved products with plain searches; the report aggregates run metrics,
  accessibility by G9d residents tertile, nearest times and national estimates.
- Synthetic acceptance tests: 36 passed, 1 deselected; Ruff clean. Pylance
  diagnostics were clear. No real-data runs, validation or report generation
  were started because they exceed the local two-minute limit.
- Run locally in order:
  ```powershell
  python -m mobgrid.od run --state 2021 --area pilot --mode bike
  python -m mobgrid.od run --state 2021 --area pilot --mode car
  python -m mobgrid.od validate --state 2021 --area pilot
  python -m mobgrid.od report --state 2021 --area pilot
  ```
- Pilot timings remain unmeasured; summaries will provide per-period rates.
  S10b (terminal legs and intra-cell trips) remains the next step.

### Step 9a G9e: combined checkpoint variant repair (2026-12-14)

- User completed the rebuild through block5_transit combined: 30,135 nodes,
  629,207 directed edges, 44,767,754 bytes, 100% cell SCC coverage; 1.837 s.
  Trunk compare then rejected the freshly written combined checkpoint.
- The validator's two-variant selection incorrectly used block5 connectors,
  graph outputs and marker for block5_transit. Reuse the trunk builder's existing
  artifact selectors rather than adding another copy of the selection logic.
- Extended the existing regression to all three variants, asserting input,
  output and marker paths plus rejection of stale checkpoints. Both transit
  cases failed before the fix. Module validation: 89 passed, 0 failed; Ruff clean.
- The real block5_transit combined checkpoint passes read-only validation now.
  No data files or checkpoints changed; no comparison or real-data build run.
- Resume the script at 6a trunk compare, then grid compare and compare-report.
  No upstream rebuild is needed; preserve the user's step 6 report changes.

### Step 9a G9e: endpoint split roundoff repair (2026-12-14)

- After regenerating points, graph build rejected `738673205:5:bike:f`.
  Its endpoint's accumulated vertex distance exceeded Shapely's geometry
  length by 5.684e-14 m, producing an unordered final cut.
- Normalise cumulative vertex distances to the geometry length, so vertex,
  projection and endpoint cuts share one scale. Strict ordering stays enabled;
  endpoint links retain zero length and cost instead of becoming tiny slivers.
- Four new synthetic cases cover both endpoints and both roundoff directions;
  all failed before the fix. Split module: 11 passed, 0 failed; Ruff clean.
- Read-only replay of just the reported edge and reverse produced four valid
  parts, including two zero-length endpoint links; no data files were changed.
- Resume the existing script at 1b graph build; no points regeneration needed.
  No full graph build or other real-data job was run.

### Step 9a G9e: bike transit split metadata repair (2026-12-14)

- User's points run completed in 6.8 minutes; the output contains 25,189
  destination and 6,694 transit rows (the printed count excludes transit rows).
  Graph build then rejected bike edge `126628007:0:bike:f`.
- Read-only inspection confirmed that its transit row borrowed the reverse key
  `97971823:0:bike:r` from a different road. Field-wise SQL coalescing also
  borrowed vertex indices when the selected point was a projection.
- Select nullable reverse keys and vertex indices by the chosen road, retaining
  null for one-way roads and projections. Graph reverse-edge checks are unchanged.
- Added four synthetic cases covering one-/two-way roads and vertex/projection
  points; three failed before the fix. Module validation: 84 passed, 0 failed;
  Ruff clean; Pylance syntax checks clean.
- No real-data jobs run. Rerun points (`--force`, about 7 minutes from the user's
  run), then resume the existing script at graph build; keep the saved reference
  and pre-transit comparison outputs.

### Step 9a G9e: transit points and block5 comparison (2026-12-14)

- Recorded the T4 choice: `block5` default, with `own_cell` retained; added
  1 km routing-only transit points on crossing local-car SCC and bike-main
  roads. Bike-only transit rows have null car IDs and mode-specific split
  coordinates; endpoint vertices split correctly.
- Filtered car/bike searches, trunk connectors, combined graphs and comparison
  pairs by valid mode nodes; comparisons report destination-role cells only.
  Added `block5_transit` outputs, reusing the block5 sample and full reference.
- Compare-report adds transit counts by mode and Gironde/halo, edge/memory
  changes against the saved pre-transit grid report, and >10-minute slow-pair
  counts before/after. Transit cells are routing-only, including step 10.
- Synthetic validation: 123 tests passed across the four touched modules;
  Ruff clean. No real-data jobs run; config changes require rebuilding inputs.
- User run order: graph build, check, car edges, bike edges, block5 connectors,
  block5 combined graph, block5_transit compare, gridgraph compare, compare-report.

### Step 9a T4: grid checkpoint failure (2026-12-14)

- User ran block5 connectors (17,639; 30.792 s) and combined graph
  (530,838 edges; 2.038 s); comparison stopped at grid checkpoint validation.
- The grid output fingerprint still matches its checkpoint. Of its recorded
  input paths, only `config/network.yaml` is newer than that checkpoint; T4
  added connector and comparison settings there, changing its fingerprint.
- The old checkpoint stores only a combined fingerprint, not per-input
  provenance, so it cannot independently verify the old config contents.
  Keep the freshness guard; do not rewrite or bypass the checkpoint.
- Safe recovery: rebuild car grid edges, then both combined graphs and the
  own-cell comparison before retrying block5 comparison and report.
  The prior grid build took about 17 minutes; no jobs were run here.

### Step 9a T4: 5 × 5 ramp connector experiment (2026-12-14)

- Added the configured `own_cell` default and opt-in `block5` connectors; the
  latter attaches every reached cell point within the 5 × 5 block and records
  signed cell offsets. Existing own-cell connector/combined filenames remain.
- Bridges are shared unchanged. `block5` combined graph, node/SCC files,
  comparison outputs and checkpoints have separate names.
- `block5` comparison reuses the stored full-network reference and local-grid
  control, rerunning only its combined searches. Report both variants by band
  and residents tertile, including reach counts, runtimes and graph sizes.
- Worst-pairs list now ranks the 20 largest absolute differences among pairs
  reached by both graphs, at free flow, independently for each variant.
- Synthetic corner-ramp test: own-cell 38 s; block5 and full network 12 s.
  Trunk tests: 24 passed; focused gridgraph comparison/report tests: 3 passed.
  Ruff clean; Pylance reports no diagnostics. No pilot jobs were run.
- Run connectors, combined, compare and compare-report with `--variant block5`;
  leave the configured default as `own_cell` until the A/B report is reviewed.

### Step 9a T3: comparison input-path repair (2026-12-13)

- Fixed comparison metadata paths to match the combined build: Parquet tables
  beside `graph/`, with only the CSR inside it; build checkpoint under the
  configured interim network directory.
- Corrected the synthetic runner fixture and added a checkpoint-location
  regression; both failed before the fix. Module validation: 75 passed,
  0 failed; Ruff clean.
- Read-only pilot checks find existing car-grid and combined checkpoints stale.
  No real search or rebuild was run; retain freshness checks.
- Run `python -m mobgrid.layers.gridgraph car-edges --state 2021 --area pilot
  --force`, then `python -m mobgrid.layers.trunk combined --state 2021 --area
  pilot --force`, then the T3 comparison and report commands below.

### Step 9a T3: combined car comparison (2026-12-13)

- Added a checkpointed comparison of exact full-car, combined-car and
  24-neighbour local-grid searches on the same 600 G9d origins, at 3600 s.
- Compared free flow and the configured school-term AM period; reference peak
  costs follow split-edge and contraction membership without changing defaults.
- Report metrics by distance band and density third, runtime and settled nodes,
  plus the 20 worst free-flow pairs with combined-SCC endpoint flags.
- Synthetic motorway/ramp, period-alignment, 80+ km band, report and CLI tests
  pass; Ruff clean. No real-data comparison was run.
- Run `python -m mobgrid.layers.trunk compare --state 2021 --area pilot
  --force`, then `python -m mobgrid.layers.trunk compare-report`; review the
  generated report before closing T3.

### Step 9a T2: local bridge links (2026-12-13)

- Added checkpointed five-minute exit-to-entry searches on the unfiltered local
  graph for missing connector directions, with path classes and capacities.
- The combined CSR includes bridges and checkpoints the pre-bridge SCC
  exclusion table alongside the post-bridge result.
- Report bridge classes, remaining unlinked boundary directions and nodes,
  before/after SCC coverage and scoped outside-cell population availability.
- Synthetic trunk tests pass; pilot bridge and combined runs remain for user.

### Step 9a T2: connectors (2026-12-13)

- The user reports 348 of 1,019 boundary nodes outside the local SCC;
  sampled nodes are one-way entries or exits. This is informational.
- Added exact directed connector searches on an unfiltered local CSR, with
  six same-path period costs, 10-minute cutoff and batch checkpoints.
- Added the combined CSR and node table, plus a list of all cell and trunk
  nodes outside its largest SCC. The report includes connector distributions,
  missing directions, graph size, memory and SCC coverage.
- Synthetic connector, combined-graph, report and CSR tests: 18 passed;
  Ruff clean.
  pilot connector and combined runs remain for the user's terminal.

### Step 9a T2: trunk report partition (2026-12-13)

- Corrected the local/trunk class-table labels and added directional class
  regression checks. Clarified AVATAR coverage and boundary-crossing links.
- The graph build optionally retains trunk boundaries in the car-local largest
  SCC and lists excluded boundary IDs in its report.
- Connector and combined-graph implementation remains pending.

### Step 9a T1: car trunk links (2026-12-13)

- Brought the section 8.5 trunk layer forward from the later section 14.5 list,
  before the step 10 car trip matrix.
- The trunk selection is the complement of `car_local`; split edges keep graph
  keys aligned. Directed chains retain boundaries, degree exceptions and
  traffic signals, without SCC filtering.
- Added link costs, six AVATAR-period times, lane ranges, bottleneck capacities,
  `trunk_nodes`, output fingerprints and an aggregate Gironde/halo report CLI.
- Added provisional trunk capacities per lane as `TODO(confirm)` in config.
- Focused graph/gridgraph/trunk tests: 113 passed, 1 deselected; Ruff clean.
  Pylance reports no diagnostics in the new trunk code or tests; two existing
  unused-variable warnings remain elsewhere in `gridgraph.py`.
- The full pilot layer build/report are intentionally left for the user's
  terminal; provisional capacities still need confirmation from the report.

### Step 9 G9d: pilot choice (2026-12-13)

- The user chose 24 neighbours, keep all edges, no correction factor; the
  provisional stray drop is superseded. Preserve `stray_share` for congestion.
- The production threshold is null for car and bike; flags are disabled,
  while all reached edges and their exact path costs remain.
- The 2700 s target-limited car cutoff recovered exact long paths: 434
  unreached pairs versus 7,385 at 600 s.
- Regenerated `docs/data/step09_grid_comparison_pilot.md` from saved results;
  no comparison searches were rerun. Step 9 is ready for review.
- Gridgraph tests: 70 passed; Ruff clean.

### Step 9 G9d: grid/full-network comparison (2026-12-11)

- Added checkpointed exact heap comparisons for 8/16/24 neighbours and
  keep-all/drop-0.7/drop-0.5 stray rules, with pair, density, reach, runtime
  and graph-size outputs plus a report generator.
- Set car grid-edge cutoff to 2700 s to match the car reference cutoff.
  Existing car edges were built at 600 s; cutoff and checkpoint guards now
  prevent comparing those stale/incomplete edges.
- A bounded three-origin window exercised both modes and all nine variants in
  6.4 s including setup, graph loading/building and 54 searches; it did not
  write comparison outputs or rebuild edges. Linear search-work projection
  for 600 origins is about 2 min; total compare runtime remains unmeasured.
- Ruff clean; gridgraph and graph tests: 109 passed, 1 deselected.
- Full metrics/report were not generated. Rebuild car edges, then run
  `compare` and `compare-report`; car reference uses `car_local.npz` only.
- Provisional choice at this stage: 24 neighbours and drop
  `stray_share > 0.5`; superseded by the 13 December pilot choice.

### Step 9 G9c2: bike cutoff and report (2026-12-11)

- Raised the configured bike cutoff to 2400 s; car remained at 600 s at this
  stage (raised to 2700 s for the G9d comparison).
- The previous 900 s full run took 160.343 s in recorded stages and left
  222,490 pairs unreached. Runtime and reach at 2400 s remain unmeasured.
- Corrected the matched-pair distance comparison, with a 1 m tolerance,
  shared-node exclusion, longer share and median bike/car distance ratio.
- Synthetic tests cover a bike shortcut, tolerance boundaries and shared nodes.
- Gridgraph tests: 56 passed; Ruff clean.
- Rebuild the bike edges and report with the commands in the final report.

### Step 9 G9c: bike grid edges and report (2026-12-11)

- Generalised the exact heap grid search by mode. Bike paths use `bike.npz`,
  each point's `bike_node_id`, the configured 900 s cutoff and all 24 targets
  in the 5 × 5 block; edge and unreached outputs are checkpointed in batches.
- Added reference-mass bike energy parts (including the separate step-energy
  term), climb, separated length, zero-speed segments and the shared stray
  check. `bike-report` aggregates Gironde/halo diagnostics and matched car
  comparisons.
- Selected the 24-neighbour option in section 8.3; see `decisions.md`.
- A bounded real 25-origin 5 × 5 pilot window took 0.183 s to load graph and
  points, 3.434 s to load attributes, and 0.357 s to search/write (3.974 s
  total; 282 reached edges, 228 unreached pairs). The linear projection to
  25,189 origins is about 6.1 min, optimistic and excluding merge overhead.
- Graph and gridgraph tests: 94 passed, 1 deselected; Ruff clean.
- The full bike edge run and data-backed report were not run; see
  `docs/data/grid_bike_1000m.md` for the bounded-window details.
- Run `bike-edges --state 2021 --area pilot`, then `bike-report`.

### Step 9 G9b2: grid-edge capacities and car report (2026-12-11)

- Added direction-aware lane counts, configured capacity per lane, path
  bottlenecks, orthogonal screenlines and dominant-class/urban groups.
- Screenlines count each directed local-car edge once per ordered cell pair;
  unknown per-lane classes leave bottleneck capacity null.
- Added `car-report` aggregates by ring and Gironde/halo scope, including reach,
  detour, stray, peak-time, split-time and capacity tables plus timings.
- Capacity values and scale factors are provisional `TODO(confirm)` values;
  exact values and scope rules are recorded in `docs/progress.md` and
  `decisions.md`.
- Gridgraph and graph tests: 89 passed, 1 deselected; Ruff clean.
- The forced pilot rebuild was not run (previous search/write took 870 s).
  Run `car-edges --force`, then `car-report`; the output report awaits those
  results.

### Step 9 G9b1: grid-path CLI and checkpoints (2026-12-11)

- Added the car-local graph filter, SCC/contraction with retained points, and
  membership checks. Synthetic tests compare the other graph archives byte for
  byte and cover exclusions and split points.
- Added exact target-limited heap searches, streamed grid-edge/split/unreached
  Parquet writers, period costs apportioned to split edges, geometry-based
  stray shares, and the CLI with resumable fingerprinted origin batches.
- Exact heap searches and deferred capacities are recorded in `decisions.md`;
  Dial is unchanged. No full real-data graph build was run.
- A 25-origin induced pilot window took 2.150 s to load attributes and 0.389 s
  for routing, attributes and writing. A naive 25,189-origin projection is
  6.6 min, optimistic: the window is clipped and full-graph load is unmeasured.
  Details are in `docs/data/grid_car_1000m.md`.
- Graph/gridgraph synthetic tests: 76 passed, 1 deselected; Ruff clean.

### Step 9 G9a5c: point-report comparisons (2026-12-11)

- Added boundary-sample polygon reachability and dwelling-weighted node
  comparisons to the point report. Dwelling totals are checked against the
  saved point weights; coordinates remain in memory.
- The 2021 200 m results match the supplied reference: 15 Gironde forest
  polygons (34.8 ha), 751 halo forest polygons (5,578.0 ha), and 13 halo
  beaches (318.8 ha) are unreachable by the sampled-cell method.
- Both nature years use the baseline 2021 pilot points; areas are whole
  polygons, and Gironde/halo categories are disjoint.
- Gridgraph tests: 27 passed; Ruff clean. Detailed Gironde/halo candidate
  aggregates remain pending.

### Step 9 G9a5b: report input audit (2026-12-11)

- The user reports that the point-enabled rebuild and membership check passed.
  The updated graph-build table is in `docs/data/step06_osm_pilot.md`.
- A read-only join of 2021 origins and 200 m points/drops gives Gironde
  resident shares: in-cell 91.2339%, split vertex 6.6547%, split projection
  0.9584%, nearest node 1.1523%, dropped far 0.0008%, dropped nature 0%.
  Gironde membership uses the 200 m cell centre.
- The requested complete report was not generated: saved points contain no
  dwelling locations, centroid-snapped candidate or objective scores, and the
  graph archives have no node coordinates. Step 5 cells aggregate boundary
  lengths by class and cell, not polygon. The polygon-to-cell relationship
  would need reconstruction to count unreachable polygons correctly.
- No report command or synthetic report test was added; the report remains
  outstanding. No real-data build was run.

### Step 9 G9a5a: one-way split repair (2026-12-11)

- The user's build failed on eight car/bike split rows with no reverse key;
  the subsequent membership check used stale graphs.
- Split one-way edges without inventing reverse travel. Distinct points at a
  coincident position remain connected by zero-cost edges in both directions.
- Point-file preflight also found 34 directed coincident-position groups.
  Synthetic tests cover one-way edges, coincident points and missing named
  reverse edges. Graph/gridgraph tests: 59 passed, 1 deselected; Ruff clean.
- The real-data rebuild remains to be rerun by the user.

### Step 9 G9a5a: split-edge graph build (2026-12-11)

- Added the point-driven split copies for edges and costs, with reverse-edge
  handling, multiple ordered cuts, interpolated geometry/elevations, counts,
  and per-mode split-node coordinates.
- CSR graphs now build from the split copies when point files are supplied;
  no-points graph bytes remain identical.
- Synthetic graph and gridgraph tests: 55 passed, 1 deselected; Ruff clean.
- No real-data build or step 9 report was run; the full points report remains
  outstanding.

### Step 9 G9a5: split-node check (2026-12-11)

- The user's G9a4 pilot rerun completed: 295,135 200 m points and 25,189
  1 km points, with 88,979 and 2,715 dropped cells respectively.
- Synthetic checks verify negative split-node membership in foot, car and
  bike graphs, including rejection when any mode's split node is absent.
- Gridgraph tests: 25 passed; Ruff clean.
- Split-edge graph construction, the complete Gironde/halo report, and the
  point-enabled rebuild remain outstanding. Do not run that rebuild yet.

### Step 9 G9a4: points placement and runtime (2026-12-11)

- Implemented in-cell weighted 1-medians, crossing-edge split points, bounded
  nearest-node fallback, nature/far drops, bike split reuse and dropped-cell
  outputs. Synthetic tests cover projection fractions, two-way/bike edges,
  both snap limits and checkpoint reuse.
- Nature sampling now assigns cells from boundary-vertex segments, deduplicates
  ring/cell pairs, then intersects the original ring to preserve midpoint
  positions. Bounded real nature-cell window (without pilot-halo clipping):
  0.50 s / 8,192 200 m cells and 0.46 s / 2,048 1 km cells.
- Earlier real-window timings: 10,240-cell candidate preparation 24.05 s,
  edge crossings 7.27 s, writes 3.18 s; occupied-dwelling staging 0.45 s on
  128/32 cells; premise staging 32.44/32.25 s by vintage.
- Baseline pilot stages were 35,524.8 s (selection/writes) and 1,536.8 s
  (weights). Full pilot not run; cold halo preparation exceeded 100 s before
  stopping. Warm-cache full-run estimate is 6–10 min, unverified.
- Gridgraph tests: 21 passed; Ruff clean. Rerun:
  `python -m mobgrid.layers.gridgraph points --state 2021 --area pilot --force`.

### Step 9 G9a3: dwelling batch cursor repair (2026-12-10)

- Reproduced the reported six-column unpacking failure using synthetic FF.
  Inserts on the same connection replaced the active dwelling SELECT result.
- Read through an independent DuckDB relation so inserts do not reset the
  bounded read stream; classification and weight rules are unchanged.
- Added one- and multi-batch regressions (8,193 occupied dwellings), including
  vacant and hybrid-2024 second-home exclusions.
- Gridgraph tests: 17 passed; Ruff clean. No pilot rerun or raw-data reads.
- Rerun: `python -m mobgrid.layers.gridgraph points --state 2021 --area pilot`.

### Step 9 G9a3: point files (2026-12-10)

- Added the `points` command, bounded cell blocks, all four prioritized weight
  sources, 2021/2023 cell flags, candidate-edge diagnostics, and checkpointed
  Parquet outputs at 200 m and 1 km.
- Synthetic end-to-end CLI test covers source priority, a 2023-only cell,
  fallback, bike-node mapping, checkpoint skip and `--force`.
- Gridgraph tests: 15 passed; Ruff clean. No pilot data or point files were read
  or generated; run and report are deferred to the next task.

### Step 9 G9a: foot candidate SCC (2026-12-10)

- Foot candidates now use the largest uncontracted strongly connected
  component, matching the routing graph's component rule.
- A synthetic directed-network regression passes; gridgraph tests: 14 passed,
  Ruff clean. No real data were inspected.
- The points pipeline, end-to-end test, weak-versus-strong component report
  and pilot timings remain outstanding. No points or graphs were generated.

### Step 9 G9a: point pipeline status (2026-12-10)

- Committed the graph-rebuild report written by the user.
- Reviewed the existing point helpers and upstream staging interfaces without
  inspecting real data. The points command, end-to-end synthetic test and
  final pilot report remain unimplemented.
- No point generation, graph rebuild or membership check was run.

### Step 9 G9a: point-in-graph check (2026-12-10)

- Added a standalone check for foot, car and bike point-node membership in
  their respective rebuilt graph archives, including graph mode, version,
  node IDs and timestamps. The bike check uses `bike_node_id`.
- The point-generation pipeline, point files, pilot report and pilot timings
  remain outstanding; the check cannot yet be run on real point files.

### Step 9 G9a: uncontracted candidate rule (2026-12-10)

- Candidate helpers now select the largest uncontracted local-car SCC and
  uncontracted foot connected component; bike mapping preserves common nodes
  and snaps car-only nodes to the nearest bike-network node.
- Graph builds can optionally retain point IDs from 200 m and 1 km Parquet;
  mode-specific IDs are validated before and after contraction. Point-enabled
  builds stage all graphs before replacing existing graphs.
- Whole-pilot cells lacking an uncontracted candidate: 4,804 of 27,904 at
  1 km and 254,271 of 384,114 at 200 m. See the preliminary step 9 report.
- All 379,920 local-car candidates are in the full car SCC; 173 are absent
  from the uncontracted bike SCC. The eventual point fallback count is unknown.
- Targeted candidate and graph-build tests: 19 passed; Ruff clean.
- A Gironde geometry inspection was stopped at 110 seconds without results.
  Point CLI, bike-point output, checkpointed orchestration, final report and
  its timings remain unimplemented; no points or pilot graphs were written.

### Step 9 G9a: contracted candidates groundwork (2026-12-10)

- The user rebuilt all 2021 pilot graphs after the current network inputs.
  Graph versions are current and the cost checkpoints match their recorded
  edge, node and output signatures; graph files lack input fingerprints.
- Added tested weighted-node selection, local-road SCC filtering, premises
  reconciliation, and checkpoint primitives. These are not a complete CLI.
- Added the existing landgrid workspace package as a mobgrid dependency for
  reuse of the unchanged FF premises staging function.
- Measured whole-pilot exclusions and loss from contraction; aggregates are in
  `docs/data/step09_points_pilot.md`. No FF positions were inspected or written.
- Ten synthetic tests passed and Ruff was clean. Point generation, the
  checkpointed pipeline, the requested final report and pilot timings remain
  outstanding; no points were generated.

### Step 9 G9a: pilot preflight (2026-12-10)

- The three 2021 pilot graphs are dated 24 November; edges, nodes and joined
  costs were rebuilt on 4 December. Rebuild the graphs before generating points.
- Graph archives store a build version, not their input fingerprints. The
  speed-fit baseline records the existing car graph and current edges and nodes,
  but does not establish which inputs produced that graph.
- The previous graph build took about 41 seconds in the step 6 report.
- The FF premises output aggregates by cell, commune and sector and does not
  retain point coordinates. Reuse its shared staging logic and reconcile
  surface totals against the existing outputs for both years.
- G9a implementation, synthetic tests, point outputs and pilot report remain
  outstanding; no pilot point generation was run.

### Step 12: AVATAR P4 smearing preflight (2026-12-08)

- The user-run unsmeared apply completed in 397.863 s: features 14.769 s,
  factors 42.058 s, period costs 2.308 s and routes 338.365 s. The report's
  route table matches the previous slow-run rounded values; total runtime
  remains above two minutes.
- The user enabled Duan smearing. The saved model predates the stored
  smearing coefficients, so the subsequent apply failed before writing
  updated outputs. Apply now checks the model before loading features and
  reports whether smearing was actually applied.
- Rebuild the model and rerun apply locally; `model --force` rewrites the
  existing model report, so preserve any wanted local edits before running it.
  Smeared factors, routes and the updated report remain unverified.

### Step 12: AVATAR P4 station-check day-type repair (2026-12-08)

- The user-run fast apply reached features in 21.649 s, factors in 73.895 s
  and period costs in 3.751 s, then failed before route timings or a report.
- Station-period observations include weekends/public holidays, but applied
  factors cover only school-term and school-holiday weekdays. Filter the
  station comparison to these modeled day types before checking for missing
  factors; retain the factor-1 fallback for non-national roads.
- The generated pilot tables now yield all six weekday station groups with
  145 pairs each; a synthetic regression checks weekend filtering and missing
  national-factor errors. The complete pilot apply still needs a user rerun.

### Step 12: AVATAR P4 apply fast path and report checks (2026-12-08)

- Restrict apply inputs in DuckDB to directed car edges of the four national
  classes and only the geometry and feature columns used for scoring.
- Prepare the pilot boundary and compute midpoint halo membership with
  vectorized Shapely predicates; write non-national car-edge costs unchanged
  through a SQL left join with factor 1.
- Report arithmetic observed and OOF predicted means, their ratio and Duan
  smearing by period/day type. Smearing remains off by configuration; exclude
  N230 from the radial check and report remaining failures.
- Synthetic slow-path parity test, all 27 AVATAR factor tests, and Ruff pass.
- The real `apply --force` was not run under the two-minute pilot-computation
  limit; runtime timings, pilot report refresh and route equivalence remain
  pending. Run `python -m mobgrid.osm.avatar_factors apply --force`.

### Step 12: AVATAR P4 peak factors on the pilot network (2026-12-07)

- Added the resumable `apply` CLI, national-network edge features and
  midpoint/local-bearing `inbound` reuse for AM, PM and interpeak factors.
- Added the configured 4 km activity-density taper at 2.9 to 5.14 log
  activity; motorway, motorway-link, trunk and trunk-link edges taper,
  while every other road class remains at factor 1.
- Writes `car_peak_factors.parquet`, six period-cost Parquet outputs and the
  P4 report scaffold with class/context, station, radial and route checks.
- Added synthetic taper and non-target-class tests; 23 AVATAR factor tests
  pass and Ruff passes.
- The pilot real-data apply crossed the two-minute guard and was stopped;
  no P4 Parquet or report output was left behind. Run
  `python -m mobgrid.osm.avatar_factors apply` in the project `.venv`.

### Step 12: AVATAR P3c inbound and checkpoint repair (2026-12-07)

- Fixed positional-station inbound by reading the local bearing of the matched
  directed edge with `avatar.bearing_at` at the station point, instead of
  counted/section bearing fallbacks.
- Replaced the `_spearman` position-index ranks with average ranks of sorted
  values; the night factor/truck-share correlation is -0.438 (n=138).
- Merged sparse categorical levels below three station sites: `primary` road
  class is merged into `trunk`; link indicator support is also categorical
  and merge-aware. Coefficient rows now show level and baseline.
- Added source-function SHA-256 fingerprints to every AVATAR P2/P3 checkpoint
  signature and a `--force` flag for model/references/factors/report reruns.
- Regenerated `docs/data/step12_avatar_peak_model.md` with the corrected
  inbound distribution, 56-station radial sign check (12 failures), Spearman
  correlation and coefficients. The 21 focused AVATAR tests pass and Ruff passes.

### Step 12: AVATAR P3 repair (2026-12-07)

- Replaced repeated `to_pylist` inbound scans with NumPy arrays reused once per
  candidate table build. The synthetic slow/fast regression is included.
- P3 now fits only school-term and school-holiday weekdays. Coefficient output
  includes standardised and own-unit values, training mean/SD and factor at means.
- Residual reports now use out-of-fold predictions and list the largest ten
  station residuals. Transfer tests select on each source road set and compare
  the held-out result to an intercept fitted on the same training roads.
- Truck shares now use only rows where truck and total flow are both present,
  avoiding summation across six-minute non-hourly rows. Night correlation is
  Spearman across stations, with n.
- The P2 `report` step completed in 34.442 s and regenerated
  `docs/data/step12_avatar_peak_factors.md`.
- The 17 focused AVATAR factor tests pass and Ruff passes.
- The real P3 model run exceeds the local two-minute limit; run it in the user's
  terminal with `python -m mobgrid.osm.avatar_factors model`.

### Step 12: AVATAR P3 period type repair (2026-12-07)

- Fixed the model CLI's validated `datetime.time` period boundaries and
  their JSON serialization; unsupported sub-minute boundaries fail explicitly.
- Regression tests use the configured AM/PM periods and check their boundary
  classification; 15 AVATAR factor tests and Ruff pass.
- The prior P3 implementation is not validated: transfer tests fit an
  intercept only, and the reported residuals compare factors to 1 rather than
  to model predictions. Vehicle-mix calculations also need correction.
- Do not use P3 model results until these outstanding errors are repaired.

### Step 12: AVATAR P3 peak-factor model (2026-12-07)

- Added exact AM/PM/interpeak period aggregation with usable-day and
  interval minima, and floors period factors at 1.0.
- Added matched-edge candidates, grouped station-site CV, intercept and
  road-group baselines, forward selection, transfer tests and JSON export.
- Reused the radar-fit 200 m origins-plus-jobs activity grid for the inbound
  4 km density difference at 2 km ahead versus behind.
- Added the resumable `model` CLI step and aggregate P3 report generation.
- Fixed P2 station counts and replaced station-level sensitivity rows with
  road/hour summaries; `other trunk roads` is restricted to N89.
- Synthetic P3 and P2 tests pass; real model/report output was not run.

### Step 12: AVATAR P2 pipeline completion (2026-12-07)

- Fixed night and off-peak windows as start-inclusive, end-exclusive:
  22:00-05:00 and 10:00-16:00.
- Added exact zone-A/Bordeaux/Élèves-or-dash/2023-2024 or 2024-2025
  calendar filtering and Europe/Paris timestamp conversion.
- Only hour/day cells with at least the configured usable interval count enter
  mean, median, P15, P85 and distinct-day statistics.
- Added resumable `calendar`, `references`, `factors`, `sensitivity`, `report`
  and `all` checkpoints; the full measures file is queried lazily through
  DuckDB rather than loaded with PyArrow.
- Added synthetic CLI end-to-end coverage. Nine P2 tests pass; Ruff passes.
- Real P1 outputs and calendar caches are absent, so no real-data P2 run or
  generated report/figure was produced in this session.

### Step 12: AVATAR P2 test repair (2026-12-07)

- Corrected inconsistent holiday fixtures and Arrow timestamp values; fixed
  the mean and daily factor aggregation, DuckDB station-id registration, and
  the misplaced Pydantic config field.
- Added the missing CLI entry point, but explicitly block P2 execution:
  the existing full-data pipeline reads the entire measures file into memory,
  lacks resumable processing, and its calendar, sensitivity and report still
  need validation. The earlier claim that report assembly was ready was wrong.
- Seven synthetic tests pass; Ruff passes. No real data run or download.

### Step 12: AVATAR station peak factors, P2 (2026-12-07)

- Added `mobgrid.osm.avatar_factors`, Pydantic settings under
  `avatar.peak_factors`, public-holiday and zone-A school-holiday caches,
  per-station references, 72-cell station/day-type/hour factors, and 08:00
  /17:00 sensitivity tables.
- Kept only directional or positional matches without position or sibling
  conflicts, subject to the configurable usable-speed coverage threshold.
  Mean factors use reference × mean(1/speed); D-coded values remain in the
  base calculation and are isolated in sensitivity.
- Added the P2 report/figure CLI surface and synthetic acceptance tests.
  Real calendar download and P1 Parquet report assembly were not run.

### Step 6: AVATAR station speeds, P1 (2026-12-07)

- New `mobgrid.osm.avatar` (stations, download, clean, match, report, all),
  settings in `config/network.yaml` (`avatar`), report
  `docs/data/step06_avatar_stations.md`. Cerema confirmed reuse for
  publication on 7 December 2026.
- The API serves several points per CSV request: 40 points per month keeps
  each file near 300,000 rows; the Gironde download is about 96 requests,
  some 20 minutes at the public limit of five per minute.
- Counted direction from `meas_roadlink` and `meas_roadlink_way` (fallback:
  `linear_section` orientation). On the pilot network, points 3696 and 3697
  (A630, both carriageways) and 3538 (A63 slip road) match their own
  directed edges at 2-3 m, within 2 degrees.
- Quality codes A-D are original values, E-I reconstructed (AVATAR
  documentation); usable speeds need A-D and `speed_predicted` = 0.
- Full run (user, 7 December 2026): 291 points, 96 requests in 22 min,
  14,731,344 six-minute rows; 153 points have usable speeds, 145 of them on
  at least half the intervals without a matching conflict. Quality codes and
  reconstruction flags agree exactly (A-D not predicted, E-I predicted).
- Matching refined after the run: primary classes added (A631), points
  without a counted direction matched by position (31), conflicts flagged
  (3 points, 2 with speeds). All 291 points are matched: 260 directional,
  31 positional. Synthetic tests: 13 passed.

### Step 6: Group B speed regimes (2026-12-04)

- Split B at 70 km/h, using recorded limits to train and model limits to
  predict; limits from 50 to below 70 go to B50. Below 200 consistent
  segments, A and either B regime use factor 1 without borrowing.
- Compare single and split B models on shared tile folds, by regime, class
  and context, with recorded-limit and model-limit predictions.
- Reject old single-B fits and stale all-edge features at cost build. Reuse
  fit-feature checkpoints reliably; validate fitted car-cost checkpoints.
- Elevation changed the edge fingerprint after matching; the prior matches
  and all-edge features are stale. Rematch and rebuild edge features before
  costs. Cached counts are A 620, B50 358, B70+ 10,517, before rebuilding.
- Synthetic tests: 61 passed; Ruff and Pylance clean. The refit, coefficients
  and cost/route comparisons have not been run.

### Step 6: preserving sampled endpoints during contraction (2026-12-04)

- Reproduced the reported routing failure: degree-2 contraction removed
  sampled nodes lying inside a homogeneous road chain.
- Both comparison graphs now preserve every sampled origin/destination
  before contraction. Genuinely absent nodes fail at component validation;
  pairs are never silently dropped or snapped elsewhere.
- Added graph/routing stage timings. Existing no-fit car-cost checkpoints
  remain reusable; no production costs were changed by validation.
- Cost-module tests: 11 passed, including the complete fitted CLI, checkpoint
  resume, and a before/after report with interior-chain endpoints. Ruff and
  Pylance clean.
- Verified all 2,987 actual sample endpoints exist in the raw car network.
  The full baseline diagnostic was stopped at 110 seconds, without a snapshot.
- A small real primary-road extract (<50 pairs) passed no-fit costs, actual
  fitted costs, both graph searches and aggregate reporting in 1.71 seconds.
  Details: `logs/2026-12-04_speed_fit_sample_validation_summary.md`.
- The full fitted pilot remains unverified. Resume the existing command;
  no cache deletion is needed.

### Step 6: rebuilding a consistent no-fit baseline (2026-12-04)

- The user-run fitted cost build failed before speed calculation: elevation
  rewrote edge/node fingerprints, while the joined-cost checkpoint still
  described the old context rule. Those costs cannot be certified as the
  current intersection-density baseline.
- Build separate unfitted car costs under `data/interim/speeds/`, using the
  current edges, context settings and unchanged delays. Checkpoint this
  substage independently; do not require or modify legacy cost checkpoints.
- Build the baseline routing graph from those unfitted costs, not the old
  OSRM graph. Both comparison graphs now use the same network and context.
- Baseline snapshots also fingerprint edges and nodes; stale snapshots fail
  before replacing production costs. Keep the regenerated elevation report
  so its completion fingerprint remains valid.
- Synthetic regressions: 10 cost-module tests pass; Ruff and Pylance clean.
  No real rebuild was run. Resume with
  `python -m mobgrid.osm.costs --state 2021 --area pilot`.

### Step 6: applying the free-flow speed fit (2026-12-04)

- Configured the existing 2021 fit for pilot car costs. Fitted A/B cruising
  speeds use the model limit multiplied by `exp(beta · x)`; numeric predictors
  are clipped to their training ranges, control delays stay unchanged, and
  Group C keeps configured speeds. A missing fit retains the previous behavior.
- The fit and all-edge feature files enter the car-cost and completed-cost
  signatures. Applying this configured fit outside the 2021 pilot now fails
  clearly.
- The cost command snapshots validated pre-fit aggregates/routes once, then
  writes `docs/data/step06_speed_fit.md` with length-weighted speeds including
  delays and paired OSRM-sample time changes. Counts below 50 are suppressed;
  no restricted grid-cell values are written.
- Restored the previous road-density comparison rows from commit `302b911`.
  The pre-existing car-speed pilot report is included unchanged.
- Synthetic tests: 41 passed; Ruff clean. The pilot rebuild exceeded the
  two-minute real-data limit and was not run to completion. Run
  `python -m mobgrid.osm.costs --state 2021 --area pilot` to rebuild and emit
  the final aggregate report.

### Step 6: repeatable fit-only checkpoint validation (2026-12-04)

- Fixed the rejected DVVRCE checkpoint after the context refresh: migration had
  saved a whole-module hash before the final report-only edit, while reuse
  accepted only the earlier pre-migration hash.
- Matching now fingerprints its assignment/reading/segment-building functions
  and SQL helpers, independently of fitting and reporting. Recognize the verified
  context-refresh digest and allow repeat validation of migrated checkpoints.
- Retain output fingerprints, edge/boundary/CSV fingerprints, matching settings
  and schema checks; missing caches produce the standard stale-checkpoint error.
- Synthetic regressions failed before the fix; 4 tests pass after it. Ruff and
  Pylance are clean. All three actual match checkpoints validated read-only.
- No real fit or feature refresh was run; existing reports were left untouched.
  Resume with `python -m mobgrid.osm.radar_speeds --state 2021 --fit-only`.

### Step 6: intersection-density fit refresh (2026-12-04)

- Refreshed `urban` and `context` in the radar-fit and all-edge feature caches
  from rebuilt car costs through `edge_key` joins; no predictors were recomputed.
- Updated the cost, feature and dependent fit signatures. Fit-only reused matched
  measurements only after validating their unchanged matching inputs.
- Group B now selects intersection density and 4 km activity density. Held-out
  error is 9.17%; model-limit error is 9.59% (previous: 8.49%, 9.94%).
- Group B model-limit errors by context: urban 30.66%, rural 7.99% (previous
  road-density rule: 32.90%, 7.04%). Coefficients and full comparison are in
  `docs/data/step06_radar_speeds.md`; counts below 50 remain suppressed.
- Pilot refresh: 10.6 s; fit-only: 93.6 s. Synthetic tests: 4 passed; Ruff clean.

### Step 6: intersection-density context implementation (2026-12-04)

- Added the configurable `road_density` / `intersection_density` rule; the
  default is intersection density at 45.757046 intersections/km² within 400 m.
- The fit feature and car-cost context now share the same degree-3+ junction
  count and centroid-disc calculation. Explicit OSM contexts remain authoritative.
- The intersection-density cache fingerprints its edges, radius, grid and logic.
  The car-cost checkpoint version is bumped; dependent cost and fit signatures
  include the context configuration and input fingerprints.
- All speed defaults are unchanged, including 90 km/h on untagged urban trunk.
- Synthetic speed and feature tests: 30 passed; Ruff clean. No pilot data run;
  rebuild and A/B refit remain for the user.

### Step 6: context-rule decision recorded (2026-12-04)

- Recorded the decision to use intersection density for untagged context.
  The fitted threshold is 45.757046 intersections/km² within 400 m.
- Implementation is complete. Rebuild car costs, dependent fit features and
  the A/B fit on the pilot before interpreting refreshed outputs.

### Step 6: urban/rural context-rule comparison (2026-12-04)

- Compared road-length density, intersection density and contiguous inhabited
  200 m cells. Thresholds were fitted on tagged directed edges; built-up cells
  connect through edge or corner contact.
- OSM-tag agreement: 88.3%, 87.7% and 81.0%; untagged radar-limit agreement:
  75.2%, 82.5% and 64.8%, respectively. Class and 10 km tile summaries are in
  `docs/data/step06_radar_speeds.md`.
- Alternatives (b) and (c) change 10,380.39 km and 31,261.46 km of directed
  fallback edge length versus (a). Keep the current road-density rule in use.
- Report contains aggregates only; counts below 50 are suppressed. Pilot run:
  8.1 s. Synthetic tests: 3 passed; Ruff clean.

### Step 6: all-edge radar fit features (2026-12-04)

- Added resumable directed car-edge features using the unchanged radar fit
  builder, with a mandatory comparison to the validated matched-feature cache.
- Group B includes unclassified; dual carriageway uses opposite nearby one-way
  segments, grade is absolute, and radii use line centroids, as in the fit.
- The output includes activity densities and their fit log transforms. Only
  aggregate quantiles and missing shares enter the report; small counts are
  suppressed. Edge and batch products stay under data/interim.
- Synthetic spatial and resume tests: 2 passed; Ruff clean. The real build and its
  matched-edge comparison remain for the user to run. The fit was not rerun.

### Step 6: radar preference and context-limit report refresh (2026-12-04)

- The report includes the preference-aware measurement moves by source and
  destination class, plus untagged recorded-limit shares by class and urban/
  rural model context.
- It retains the configured car-speed defaults; 0.02 km of untagged urban
  trunk remains too little to justify a config change. The context-limit table
  reports observed disagreement without changing the context rule.
- The refreshed fit output is aggregate-only; counts below 50 are suppressed,
  and restricted-grid cell values are not written to committed files.
- Matching preference is covered by synthetic cases for service-to-primary
  reassignment and retaining an isolated residential match.
- Synthetic radar tests: 15 passed; Ruff clean. No pilot computation was
  started during this task.

### Step 6: recorded-limit fit correction (2026-12-04)

- Fit A/B against the segment's modal recorded limit when its share is at
  least 80%; use the recorded limit class in training and the model class
  for network predictions. Report both held-out errors and exclusions.
- Group C is diagnostic only; keep configured speeds pending survey calibration.
- `--fit-only` requires validated matching checkpoints, including the previous
  preference-aware run, and never starts matching. Feature caches are rebuilt.
- The prior report is retained as historical; rerun before interpreting results.
- Peak periods and the dual-carriageway radius remain provisional.
- Synthetic radar tests: 15 passed; Ruff clean. No real fit was run.

### Step 6: radar preference and free-flow speed fit (2026-12-04)

- Prefer unclassified-or-higher roads within 20 m when the nearest match is
  service, track, path, footway, cycleway, living street or residential;
  report moved measurements by source and destination class.
- Add untagged recorded-limit shares by class and urban/rural model context.
  Keep the configured car-speed defaults: untagged urban trunk is only 0.02 km.
- Fit groups A/B/C with measurement weights capped at 50, five-fold 10 km tile
  validation and forward selection stopping below a 0.5 percentage-point gain.
  Groups under 200 segments use Group B coefficients and their own predictors.
- Origins and jobs activity, intersection density/spacing, curvature, grade,
  limits, road class and context are used; coefficients remain report-only.
- Dual-carriageway matching radius remains provisional. The full pilot was not
  run; the existing report is marked as a pre-preference baseline.
- Synthetic radar tests: 12 passed; Ruff clean.

### Step 6: radar segment matching (2026-12-04)

- Added the resumable pilot off-peak radar match, segment-year percentiles and
  measurement-weighted class/context report; no model fit is performed yet.
- Weekday peak windows are provisional; weekends remain. Tie matches use the
  lowest edge key; both available directions are retained.
- User chose the existing speed model baseline, including urban trunk 90 km/h;
  the report flags its section 8.1 mismatch and tabulates radar limit shares.
- Matching uses EPSG:3035; source coordinates assume WGS84. Radar speeds mix
  directions and vehicle types and include an unspecified technical margin.
- Synthetic tests: 6 passed; Ruff clean. The full pilot command remains to run.

### Step 6: measured speeds V1a–V1c (2026-12-04)

- V1a source inventory remains open for selection; V1b DVVRCE checks are
  documented in `docs/data/dvvrce.md`.
- V1c AVATAR: documented the public catalogue, Gironde operator/road
  inventory, a seven-point corrected six-minute weekday sample, RRN keys,
  and nearest pilot motorway/trunk distances.
- 154 DIR Atlantique points had corrected speed in the sampled hour; the
  seven sample points have speed from 2023-10-25 in the tested 2020–2023
  window. The full station-by-station start is not established.
- Raw measurements require an Orion account and operator-specific AVATAR
  rights; per-operator AVATAR licence remains unconfirmed. Corrected
  predictions are flagged and raw missingness is unknown.
- No source choice, speed fit, package code or specification change.

### Step 6: DVVRCE dataset checks (2026-12-03)

- Documented radar-car files, provider caveats, samples and speed/time
  distributions. Encounter direction and vehicle type are not available.
- The 2026 Gironde boundary selects 772,239 measurements across the three
  files; 86.93% match a 2021 physical car edge within 20 m.
- Covered lengths and measurement-count deciles by class/context are in the
  data page and its linked table; matching is not a validated road join.
- The exact France polygon query exceeded one minute and was stopped; a
  resumable, logged command is provided for each file.
- Five synthetic tests passed; the source choice and geographic CRS
  confirmation remain open. No fitting or spec change.

### Step 6: measured-speed sources (2026-12-03)

- Added radar-car CSVs and documentation, the national-road station reference,
  and AVATAR platform metadata to the source manifest; no data downloaded.
- The source choice remains open; AVATAR's catalogue licence is unspecified.
- Section 8.1 still calls for OSRM calibration; reconcile it before a new fit.
- Updated steps 4 and 8 to merged and step 6's provisional-speed note.

### Step 6: optional calibration and stalled fits (2026-11-24)

- The user-run OSRM fit stalled before convergence; the optimiser is unchanged.
- `calibration.reference` selects none, OSRM or Google; none is the default
  and the report explains the skipped calibration. Google needs a configured
  pair-id-keyed Parquet reference.
- Stalled or iteration-limited fits report last values and bound flags without
  claiming convergence or holdout metrics; converged bound values are flagged.
- Synthetic tests: 20 passed; Ruff clean. No real-data report or calibration
  run was started during this fix.

### Step 6: calibration cutoff and references (2026-11-24)

- The user-run report processed 2,500 pairs; calibration stopped at the
  provisional Dial cutoff. Exclude and count eligible cutoff pairs before
  splitting; count fitted-cutoff exclusions and keep holdout comparisons aligned.
- Calibration selects a named OSRM or pair-id-keyed Parquet reference, with
  validated durations and distances; missing reference pairs are counted.
- The report cites upstream OSRM profile defaults and identifies the deployed
  profile as unverified. OSRM is a network check, not a speed reference.
- Synthetic tests: 30 passed; Ruff clean. No real-data report or calibration
  run was started during this fix.

### Step 6: OSRM unreachable and snapping outcomes (2026-11-24)

- The user-run query saved 1,607 routes before a NoRoute stopped it; the
  report could not run because 893 sample responses were missing.
- NoRoute and NoSegment are resumable outcomes, logged and reported by stratum
  with coordinates and Dial times, without replacement pairs.
- Successful routes with either snap distance over the configured 25 m limit
  are excluded from metrics and calibration; report endpoint distributions.
- Existing responses are retained. Mocked tests: 18 passed; Ruff clean.
- No pilot, download or server request was run during this fix.

### Step 6: OSRM car calibration (2026-11-24)

- Added bounded log-time-ratio fits for each road-class factor and six control
  delays, on a seeded half of car pairs. The first fit uses original Dial
  paths; one reroute precedes a refit on the new fixed paths.
- Report holdout metrics for all three parameter sets, path-change share,
  linearized standard errors, correlations and provisional fixes for
  unidentifiable or high-uncertainty parameters. Values remain report-only.
- Original graph members and provisional costs are checked; a cutoff or fit
  failure is explicit and preserves the baseline report. Route phases resume.
- Synthetic OSRM tests: 26 passed; Ruff clean. No pilot or OSRM server run.

### Step 6: OSRM baseline routing metrics (2026-11-24)

- Added Dial time and distance comparisons by mode, crow-fly band and origin
  context, including signed bias, median errors, tolerance shares and relative
  error. Cutoff exclusions and response dates are explicit.
- Route results checkpoint per mode; the report records origin-context
  provenance and marks car calibration as pending.
- Offline sample/query/report tests: 15 passed; Ruff clean. Synthetic reports
  use stored test responses only; no pilot or server run.

### Step 6: OSRM pilot sample (2026-11-24)

- Added seeded, balanced mode/context/band graph-node sampling with Dial's
  walking cutoff and the 10 km inward boundary rule for long car bands.
- Origins use the nearest classified car-edge geometry within 500 m; equal
  distances use edge key, and the rural fallback and assignment shares are
  recorded. Mode checkpoints are reusable by input fingerprint.
- A foot stratum with no candidate after the configured attempts is reported
  and its quota redistributed; the limit does not prove a stratum is empty.
- Synthetic sampling/query tests and Ruff were run; no pilot or server run.

### Step 6: OSRM query stage (2026-11-24)

- Added serial, rate-limited FOSSGIS-compatible queries with durable raw
  responses and UTC request/response dates; successful pairs resume.
- An OS lock prevents concurrent runs; request timestamps persist across
  restarts. HTTP 429 stops immediately; 5xx and network retries are bounded.
- Tests mock HTTP: 5 passed; Ruff clean. No OSRM server was contacted.
- The stratified sample and routing/calibration report remain to implement.

### Step 8: benchmark cutoff and queue (2026-11-24)

- The million-node synthetic chain now settles all one million nodes; previously
  the 12,000 s cutoff stopped it after 12,001 nodes.
- Select Dial in search configuration after the pilot benchmark found it faster
  in every mode; heap remains available. Low-level callers pass the choice.
- Synthetic graph tests: 13 passed; Ruff clean. The corrected synthetic
  benchmark is pilot-marked and was not run.

### Step 8: graph storage, search and products (2026-11-24)

- Graph archives version 2 store compact class and bucket ids, reverse arc
  references, and ordered original Parquet edge-row membership.
- Contraction retains class and bucket transitions; SCC filtering and archive
  round trips preserve the member paths and weight sums.
- Bounded multi-source heap and rounded-tick Dial searches reuse their arrays;
  reverse searches reuse forward arc weights and optional category splits
  are calculated after search in settle order.
- Destination settlement fills O-D, binned opportunity and nearest arrays;
  capacity errors are reported explicitly and workspaces reset between searches.
- Synthetic storage tests: 11 passed; search/product/benchmark tests: 17
  passed; Ruff clean. No pilot build or benchmark was run.
- Report estimates the old format on the new topology alongside actual memory;
  the previously reported pilot car graph used 248 MiB for 976k arcs.
- Configure mode cutoffs in `config/search.yaml`; then rebuild the pilot and
  run the resumable 1,000-origin benchmark and the pilot-marked microbenchmark.

### Step 8: CSR and degree-2 graph build (2026-11-24)

- Added per-mode CSR arrays from the validated one-to-one edge/cost join,
  including time, distance, reference-mass energy, climb and bike/car
  components; every graph also stores its transpose.
- Largest-SCC filtering reuses the OSM Kosaraju routine. Degree-2 chains
  stop at kept nodes and sum every float32 weight; unanchored cycles remain
  intact. Kept nodes include signals, junctions and mixed road classes.
- Added `python -m mobgrid.graph.build --state 2021 --area pilot`; it writes
  three `.npz` graphs and reports node/edge counts, array memory and stage
  timings to the terminal and step 6 report.
- Synthetic graph tests: 10 passed; Ruff clean. No pilot or national build
  was run. Dijkstra and search products remain for the rest of step 8.
- Command for the user: `python -m mobgrid.graph.build --state 2021 --area pilot`.

### Step 6b: standalone Géovélo comparison (2026-11-24)

- Removed the Géovélo comparison from edge builds; it now has a standalone
  `python -m mobgrid.osm.geovelo_report` command.
- Replaced buffer unions with Shapely STRtree nearest-line matching of
  length-weighted samples at 5 m spacing, within the configured 15 m.
- Generic OSM `cycleway=lane` and `cycleway:both=lane` count both sides.
  `highway=cycleway`, designated paths/footways and `cycleway:*=track` are
  counted as cycle facilities; other car-free paths open to bikes appear in
  a separate table. Routing's `bike_infra` is unchanged.
- Mapped `DOUBLE SENS CYCLABLE NON MATERIALISE` to low speed. Report reruns
  preserve later sections, and elevation rewrites preserve smoothing
  sensitivity. The report notes Géovélo is itself based on OSM.
- Synthetic validation: 46 focused OSM tests passed; Ruff clean. No pilot or
  national build was run. Next, run the standalone command and confirm the
  requested under-60-second pilot timing.
- Command: `python -m mobgrid.osm.geovelo_report --state 2021 --config
  config/network.yaml --manifest config/sources.yaml --pilot-config
  config/pilot.yaml --report docs/data/step06_osm_pilot.md`.

### Step 6b: Géovélo department comparison (2026-11-24)

- Added configured `ame_d`/`ame_g` family mappings, including marked and
  unmarked contraflow, plus explicit exclusions and a 15 m matching threshold.
- The step 6 report lists distinct values, excluded counts/lengths, family
  lengths by commune, and Géovélo same-family matched shares.
- Both sources are clipped to the configured department; OSM uses way tags
  and ordered way geometry, not directed-edge lengths. Two-sided facilities
  count twice; separated paths count once.
- Synthetic report test covers two-sided OSM/Géovélo lanes, a two-way path,
  distinct values, exclusions and matching; report settings leave the edge
  cache signature unchanged. Focused OSM tests: 21 passed; Ruff clean.
- No pilot or national build was run. Run the step 6 report to inspect the
  real department values and matching results.

### Step 6b: elevation climb sensitivity (2026-11-24)

- Added report-only `--smoothing-windows`; alternative windows are computed
  from saved raw way elevations and do not rewrite stored profiles.
- Report whole-pilot and 10 km tile car climb per directed kilometre, the
  50 m PNG map and 10 flattest/hilliest tile lists.
- Tile IDs use 10 km EPSG:3035 squares; an edge is assigned by the midpoint
  of its endpoint coordinates. `--flat-tiles` and `--hilly-tiles` aggregate
  selected tile lists as the two reference zones.
- Synthetic flat-noise/slope and report-only CLI tests pass: 16 tests;
  Ruff clean. Pilot not run; choose reference tiles from the output.

### Step 6b: vectorized active costs (2026-11-24)

- Load sorted node ids, coordinates, raw elevations and endpoint tags once.
  Map edge nodes with `numpy.searchsorted`; flatten Arrow lists and gather
  segment endpoints without SQL windows or per-batch node-file reads.
- Preserve the loading, walk, speed-table, bike-riding, stops and writing
  timing logs; invalidate active/joined cost checkpoints, not car costs.
- Legacy-query comparisons on synthetic edges and the Monaco fixtures match
  walk/bike times and energies at 1e-6 relative tolerance.
- Focused validation: 25 tests passed and Ruff clean. Pilot not run; rerun to
  verify the requested walk/bike target of under 60 s and inspect timings.

### Step 6b: pilot active-cost corrections (2026-11-24)

- Use the approved surface-adjusted effective grade for bike rider power;
  physical grade still determines forces and paved outputs remain unchanged.
- Use raw node samples for stairs; floor stair time at flat walking time,
  and treat bike steps as pushing, without riding or stop components.
- Report any remaining zero-speed segments as errors; aggregate and print
  loading, walking, table, riding, stop and writing times across batches.
- Version active and joined cost checkpoints separately from the unchanged
  car checkpoint; matching edge, elevation and car outputs can be reused.
- Synthetic regressions cover the speed grid, stairs, checkpoint invalidation
  and timing logs: 88 passed, Ruff clean. No pilot rerun; inspect timings and
  reports after rerunning.

### Step 6b: pilot cost failure (2026-11-24)

- Added surface defaults for every known highway and bike class, including
  platform, corridor and steps.
- Masked bike divisions; positive-length zero-speed segments invalidate their
  edge costs and are counted with class, surface, grade and cap diagnostics.
- Synthetic grass/sand at -2.8% yields zero: configured power and coasting
  are both zero. No unsupported speed floor was introduced; the failed pilot
  log did not record its actual combinations.
- Both elevation commands use the existing pilot report name and migrate an
  identical old-name checkpoint without redoing elevation. The old duplicate
  is retained until that migration has run.
- The edge change adds only forced-rebuild/cache handling and does not change
  segment assignment SQL. Pilot assign-segments timing regression is unexplained.
- Validation: 19 touched-module tests passed; Ruff clean. No pilot rerun.

### Step 6b: resumable edge costs (2026-11-24)

- Added the cost CLI: checkpointed elevation, car and B1 active costs,
  one-to-one float32 cost output, and per-stage terminal/file timings.
- Cost parameters invalidate costs without rebuilding edge topology; explicit
  `--force` rebuilds edges. The step 6 report includes elevation coverage,
  class speed and urban-length diagnostics.
- Synthetic tests cover speed changes, reuse after interrupted joins, key
  validation, report values and interrupted forced builds: 26 passed;
  Ruff clean. Pilot performance remains unverified.

### Step 6b: elevation profiles, car density and timing (2026-11-24)

- Compute profiles and candidate clipped grades once per undirected
  `(way_id, segment_index)`; derive each direction from the shared result.
- Materialize only needed node columns for profile work and replace the
  smoothing update with a table join. Bump the completion checkpoint version.
- Monaco regression uses deterministic synthetic elevations and the original
  directed implementation as its baseline: 14,149 profiles and 314 clipped
  segments match, with a 1 mm elevation tolerance; raw and smoothed
  directed-climb totals also match to 1 mm.
- Elevation and car-speed stages now log elapsed times to terminal and dated
  files; car speeds also write a dated run summary.
- Car density rasterizes undirected segments to configured 50 m cells and
  uses tiled focal-disc convolution. A checkpoint reuses completed densities;
  the unused single-option fitting-strategy setting was removed.
- Synthetic and Monaco tests cover density splitting, disc and tile boundaries,
  configuration and checkpoint invalidation: 37 passed; Ruff clean. No pilot
  run. Monaco has no rural car labels, so fitted agreement and pilot timing
  remain unverified.

### Step 6b: way elevation and active costs (2026-11-23)

- Extract bridge, tunnel and layer tags; interpolate complete bridge/tunnel
  ways between endpoints by distance and store per-way and directed profiles.
- Report treated bridge/tunnel length once per way; preserve raw node samples.
- Smooth complete way-profile runs with a distance-weighted 50 m window;
  report directed mode climb before/after and incomplete counts.
- Separate read and write cursors prevent Arrow batch readers being truncated
  during smoothing and active-cost processing.
- Active costs clip walking and bike grades to their respective configured
  ranges; a grade report counts affected directed segments by mode/highway
  and ranks the 20 longest affected edges, retaining their original grades.
- The elevation report also provides these clipping diagnostics before the
  cost stage; synthetic tests compare both reports' counts.
- The elevation CLI checkpoints sampling and completed outputs in interim
  storage and writes dated logs and run summaries.
- Count only the additional braking and acceleration time beyond the
  cruising time already included in the edge ride, plus the signal wait.
- Stop energy is unchanged. The user confirmed this reading of section 9.7;
  the spec wording will be aligned separately.
- Synthetic tests: 27 passed, 1 pilot deselected; Ruff clean. No pilot ran.

### Step 6b: active-mode edge costs (2026-11-23)

- Added directed walk and bike costs from ordered node elevations, summing
  segment-by-segment grades; steps use the configured stair formula.
- The bike cost function reuses the grade speed table, applies provisional
  control probabilities and signal wait, and resolves surface/tracktype
  fallbacks. Unknown surface values fall back by highway and are counted.
- Elevation enrichment now stores nullable `elevation_m` on nodes for this
  later cost function. Incomplete profiles stay null and are counted.
- Bike energy stores its per-kg and drag parts separately, plus unloaded
  pedalling energy; separated length and positive climb are retained.
- Provisional caps, stop probabilities and surface maps are
  `TODO(confirm)` in `config/network.yaml`; signal timing remains in
  `config/energy.yaml`.
- Synthetic active-cost and elevation tests: 10 passed; Ruff and Pylance clean.
  No pilot, national build, download or raw-data modification was run.
- B2 stage orchestration and the Géovélo check remain.

### Step 6: edge-build performance (2026-11-23)

- Bumped edge-build cache version to 7; narrowed point and segment rows,
  materialized per-way attributes, sparse controls, directions and allowed edges,
  and computed degrees from allowed edges.
- Compute centroids, cells and tiles once per segment; reverse geometry only
  for output. Added elapsed logs for the new stages and disabled DuckDB
  insertion-order preservation for the CLI.
- Version 6 regression baselines match every edge column on synthetic cases
  and 14,149 Monaco directed edges; lengths match within 1 mm.
- Monaco local builds: 1.65 s old and 0.36 s new; these are not pilot timings.
  Replicated Monaco segment test: ordered-line length 0.381 s, pairwise lag
  0.466 s, so the existing ordered-line calculation was retained.
- CLI uses the existing extraction connection setup and configured interim
  path; memory limit and threads are not exposed by the loaded configs.
- Validation: 19 edge tests passed; Ruff and Pylance clean. No pilot run.
- Pilot timing and the under-five-minute target remain to be verified by user.

### Step 6b: bike speed-table groundwork (2026-11-23)

- Added the provisional grade grid, tolerances, class and highway speed caps.
- Coarse linear interpolation alone misses the requested 0.1 km/h tolerance
  near coasting and speed-cap transitions. Vectorised bracketed force balance
  refines the interpolated result; no scalar solver is called per segment.
- Tested speed and per-km energy against the energy package over all eight
  surfaces and the four requested caps, including grades beyond the grid.
- Speed-table and car-speed tuning no longer invalidate extraction or edge
  signatures. Existing extraction signatures change once on the next run.
- This is groundwork, not a cost stage: walk/bike edge aggregation, stops,
  surface fallbacks, cache orchestration and the Géovélo report remain.
- Validation: 54 changed-module tests passed, 1 pilot deselected; Ruff and
  Pylance clean.
- No pilot, national build, downloads or raw-data modification was run.

### Step 6b: car defaults and controls (2026-11-23)

- Added provisional default-only class speed caps, rural trunk/primary
  `oneway=yes` dual-carriageway defaults, and typed control delays.
- Edge-build version 6 retains raw `oneway`, separates stop and give-way,
  and classifies signalised crossings as signals without double-counting.
- Bike costs, the unified resumable cost stage and the Géovélo report remain:
  the spec and configuration do not set class caps, stop probabilities,
  surface fallbacks, interpolation tolerance or Géovélo family mappings.
- Validation: 29 changed-module tests passed; Ruff and Pylance clean.
- No pilot, national build, downloads or raw-data modification was run.

### Step 6b: Windows flat BD ALTI unpack (2026-11-23)

- Fixed Windows path-length failures by extracting only listed `.asc` tiles
  into short staging folders and flattening to `bdalti/D###/<tile>.asc`;
  department outputs no longer include the manifest source id.
- Checked native `tar --help` and option parsing: `-s` is unsupported;
  `--strip-components` with tile-only `-T` lists works, including mixed depths.
- Reject duplicate basenames case-insensitively and verify every tile before
  promotion/reuse. Failed staging trees use `\\?\` cleanup on Windows.
- The sampler already finds flat tiles with recursive discovery; unchanged.
- Regression fixtures use names listed from the real D016 archive. A tiny
  synthetic archive exercises native tar; flat final paths are under 160
  characters at the project root. No real archive extraction was run.
- Validation: 10 unpack tests passed; Ruff clean; no Pylance errors.
- Retry: `python -m mobgrid.osm.unpack_bdalti --area pilot`
  Move aside old nested/stale department outputs first; they are preserved.

### Step 6b: car free-flow costs (2026-11-21)

- Added configured car free-flow speeds with `maxspeed` precedence, class/context
  defaults, per-class realism factors, and speed-limit buckets; directional
  control counts and qualifying to-node degrees add configured delays.
- Untagged contexts use clipped car-edge length within a centroid radius.
  The threshold maximizes length-weighted agreement on tagged urban/rural
  edges; the report records agreement and urban directed-length shares by
  class, including zero-share classes.
- Defaults, class overrides, realism factors, density settings, delays and
  bucket bounds are provisional `TODO(confirm)` values in
  `config/network.yaml`; see `docs/progress.md`.
- Speed-only config changes no longer invalidate enriched edges, preserving
  BD ALTI results when tuning car parameters.
- Validation: 28 focused edge/elevation/unpack/speed tests passed; Ruff and
  Pylance diagnostics passed. No archive extraction, pilot or national build
  was run. Bike costs remain for step 6b.

### Step 6b: BD ALTI and edge elevation (2026-11-21)

- Added `mobgrid.osm.unpack_bdalti`: it intersects the configured pilot buffer
  with 2021 department contours, selects the corresponding `bdalti` manifest
  archives, and atomically unpacks them under `data/interim/bdalti/D###/`.
- Added the edge-elevation stage: node coordinates transform from EPSG:3035 to
  the BD ALTI EPSG:2154 grid; ordered OSM segments produce directional endpoint
  elevations, climb, descent and mean grade on `edges.parquet`.
- The elevation report separates nodes outside every tile from nodes with no
  valid interpolation sample. Added data pages for BD ALTI and commune contours.
- Synthetic elevation/unpack tests: 9 passed; Ruff and Pylance diagnostics
  passed. The native Windows `tar` listed the Gironde archive; no extraction,
  pilot, or national build was run.
- Unpack command: `python -m mobgrid.osm.unpack_bdalti --area pilot`
- Car free-flow speed and delay costs remain for step 6b.

### Step 6b: edge-cost groundwork (2026-11-21)

- Added a deterministic directed mode edge key and retained `tracktype` on
  edges for the requested one-to-one cost join and surface fallback. The edge
  cache version is 5. Segment identity also prevents repeated endpoint pairs
  on one way from duplicating control counts.
- Validation: 14 synthetic edge tests passed; Ruff and Pylance diagnostics
  passed.
- This is groundwork only: the BD ALTI unpack CLI, elevation integration,
  car and active-mode costs, resumable cost stage and Géovélo report remain.
  The BD ALTI and Géovélo dataset pages are still absent; document their
  verified schemas before using those datasets. No unpacking, pilot or
  national build was run.

### Step 6b: road classes (2026-11-21)

- Added the configured highway allowlist, filtering unknown ways before graph
  segmentation, and ensured ways without a highway remain foot-only.
  The edge-build cache version is 4.
- The edge report counts dropped ways by highway value and tabulates car
  non-road edges by their effective access tag and value; access rules for
  known classes are unchanged.
- Synthetic edge tests: 13 passed; Ruff and Pylance syntax checks passed.
  No pilot or national build was run. Elevation, costs and the Géovélo
  comparison remain to be implemented.
- Set section 9.7's provisional bike parameters k=37, P_max=200 W and
  descent cap=30 km/h in `config/energy.yaml` (`TODO(confirm)`: calibrate
  against observed commuter speeds). The energy-rate tests: 13 passed;
  Ruff passed.
- The bike solver now applies `v_max,desc` only on negative gradients,
  as confirmed by the user; class caps still apply on every gradient.
  At the configured P_0 the descent cap does not bind on level ground.
  The focused bike tests: 30 passed; Ruff passed.
- Elevation groundwork only: an ESRI ASCII grid sampler interpolates across
  aligned tile boundaries and propagates missing cells; a directional profile
  helper computes climb, descent and mean grade. Three synthetic tests passed;
  Ruff passed. Neither helper is connected to network outputs yet.
- There are no dataset pages for BD ALTI or Géovélo in `docs/data/`; their
  schemas and the remaining elevation, car and bike costs, cost-stage CLI,
  Géovélo check and unpack CLI remain to be completed. Windows `tar`
  successfully listed the Gironde `.7z`, so `py7zr` is not needed here.

### Step 6: OSM network pilot pipeline

- OSM extraction reads all nodes in the WGS84 area bounds, joins unnested way
  references to nodes covered by the once-simplified area, then reads only
  out-of-bounds nodes needed by retained ways. The stages are resumable and
  the extraction signature is version 3.
- Directed edges apply configured access exclusions, count direction-filtered
  controls along each edge, and record same-mode `to_degree`. Lengths use
  DuckDB's ellipsoidal spheroid function on ordered node coordinates (WGS84
  parameters, numerically GRS80-equivalent at sub-millimetre edge precision);
  geometry remains EPSG:3035.
- Edge fields and rules are documented in
  [docs/data/osm_edges.md](docs/data/osm_edges.md). The user generated the
  connectivity report at `docs/data/step06_osm_pilot.md`.
- Open points: area simplification tolerance is provisionally 10 m and
  `maxspeed=walk` is provisionally 5 km/h; both are marked `TODO(confirm)` in
  `config/network.yaml`.
- Final focused validation: 13 synthetic tests passed, 1 pilot test deselected,
  and Ruff passed. No PBF/pilot or national run was performed during validation.
- User ran the 2021 pilot extraction on 2026-11-19: cached stages were reused,
  yielding 438,593 ways and 3,688,154 nodes in 20.9 seconds, with no warnings.
  This timing is for the cached run, not a fresh extraction.
- User ran the 2021 pilot edge build: 4,464,264 directed mode edges and
  3,688,154 nodes in 1,487.6 seconds, with no warnings. The connectivity report
  was written; its acceptance results have not been assessed here.
- Run the pilot with:
  `python -m mobgrid.osm.extract --state 2021 --area pilot`
  `python -m mobgrid.osm.edges --state 2021 --area pilot --report docs/data/step06_osm_pilot.md`
- Follow-up fixes (2026-11-19): generic `access` no longer opens car-restricted
  non-road classes; bicycle-only access on footway and steps is enforced.
  Extraction retains the seven R2 hint tags, and edge rows now include nullable
  `speed_context`. Segment assignment uses cumulative graph-node counts and
  logs the elapsed time for every build stage, including connectivity/report.
- Monaco edge benchmark (2,503 ways, 10,909 nodes; same 14,203 edges): the
  prior range join took 2.180 s overall (0.097 s assigning segments); the
  linear assignment took 2.934 s (0.153 s assigning segments). This is one
  small sequential sample, not evidence of a pilot speedup. The requested
  under-5-minute pilot target remains unverified; no 2021 pilot or national run
  was performed.
- Current focused validation: 17 OSM tests passed, 1 pilot test deselected;
  Ruff passed. The report header now describes ellipsoidal lengths from the
  ordered node latitude/longitude coordinates.

### Notes moved from the steps table (2026-11-21)

| Step | Content | Status | Branch | Notes |
|---|---|---|---|---|
| 0 | GTFS rebuilding test | merged | `step/gtfs-rebuild-test` | **2026-10-15/16 national policy (no manual review):** tram alone keeps the automatic OSM relation rule (confirmed parameters); metro, rail, bus and ferry (including BHNS/express, whose own automatic cut rule is retired) keep every 2026 route in both past states by default, changed only by the PT openings list's auto-applied exact/stop-confirmed, high/medium-confidence matches. A `keep`/`modify` row gives no instruction at all (falls through to the tram rule or default keep); a `remove` row's effect depends on `change_type` -- `new_line`/`reopening` drop the route, `extension` cuts it at its old terminus, `new_station` removes only that stop (`mobgrid.pt.pt_changes.OpeningDerivedChange.instruction_at`, `mobgrid.pt.route_edits`); several rows' cuts/stop-removals on one route combine rather than any one dropping it; a `suspension` row never produces an instruction (settled decision: a temporary works closure does not remove a line from a state meant to represent the normal network). Precedence: openings list > tram automatic rule > default keep (`mobgrid.pt.pt_policy.resolve_route_presence`, tested). `to_review`/`not_applied` are informational only; nothing in the pipeline reads them. Lines closed before 2026 (`state` `add`) are left out and listed in the report as a known gap. The metro/bus/ferry/rail calibration numbers are kept in `config/gtfs_rebuild.yaml`/the report as a historical/screening reference only; metro's false changes are not investigated further. All 47 high/medium-confidence networks now have a resolved GTFS resource, including `Twisto (Caen la mer)`, mapped against the existing Normandy regional aggregate (resource 81942) rather than acquiring a second, duplicate-trip dedicated feed (2026-10-16 decision: an aggregate-only network is an accepted, normal outcome, not a gap to close). `mobgrid.pt map-and-apply-all` maps and applies every network in one resumable, logged, offline-only batch run (never downloads; raises a clear error if a resource isn't acquired yet), grouping network-name aliases by resolved GTFS resource id so each resource is read exactly once. `acquire --check-aom-coverage` confirmed 0 of 1,127 metropolitan AOMs are fully uncovered (865, including Twisto, have only indirect/aggregate coverage, accepted as sufficient -- no population filter needed). National run complete: 47 of 47 networks mapped, 53 rows applied (69 route-level edits), 5 rows left as accepted residual gaps (IDF-17, GES-06, NAQ-03, OCC-05, PAC-05), 0 regressions on reconciliation. The future national PT-build step must keep only the dedicated producer feed's copy of an agency that also appears in a broader aggregate, before any trip-level dedup across feeds (recorded below under "Open points from the spec"). Merged into `main` 2026-10-16. |
| 7 | `mobgrid/energy` | review | `step/mobgrid-energy` | Leg formulas of section 9.1 to 9.8: `rates.py` (`config/energy.yaml` loader, KH/Compendium activity rates, `sedentary_energy_kj`), `walk.py` (Tobler speed, Minetti gradient factor, stairs), `bike.py` (force-balance speed solver, ride/stop energy, separated-infra factor, e-bike pedelec assist), `legs.py` (`Leg` chain T=sum(t)/E=sum(e), waiting, PT ride crowding, car congestion). Reproduces every section 9.2 reference rate and the 9.3/9.7 checks (gradient factors, 1 km flat walk 160/211 kJ, 10 m stairs 22.9 kJ, 16 km/h mechanical power ~52.5 W, +-mass speed changes, one-stop energy). Second round of fixes (user-reported, 2026-10-19): unified clamp formula `P_r = clamp(P0.(1+k.i), 0, Pmax)` on every grade fixes a zero-speed plateau just past a flat descent (`bike.select_ride_power_w`/`ride_speed_and_power`/`required_power_w`); e-bike rider/motor energy now split by `s_r = P_r/(P_r+P_m)` on every edge and stop (`ebike_ride_speed_and_power`, `ebike_rider_share`, `bike_ride_energy_kj`/`stop_energy_kj`'s new `rider_share`); `climbing_work_j_per_kg` is now signed; bike stops add time (`bike.stop_time_s`, new `config.bike.stops`, TODO(confirm)); terminal walking legs use the active rate set's c0, not a hardcoded Compendium; added the carpool passenger (`config.car.carpool_passenger`, TODO(confirm)) alongside the household passenger; bus/train rides use the first-phase standing shares of 9.5 everywhere, not seated-only; new `config.bike.ebike.effort_factor_by_level` (TODO(confirm), default 1.0) hooks a future rider-effort-vs-assist calibration. **Third round (after step 11's P0 calibration and a new `docs/spec/09_trip_legs_energy.md`):** section 9.7 gains an unloaded pedalling cost, `e = m.u_ped.t_ped` with `u_ped` = 1 net MET/pedalled minute (`config.bike.pedalling_unloaded_net_met`, ACSM/Swain 2000, not TODO(confirm): a literature value), on the rider's own mass only, for bike and e-bike riders alike, not scaled by `rider_share` or `separated_infra_factor` (`bike.unloaded_pedalling_energy_kj`, new keyword-only params of `bike.bike_ride_energy_kj`); `config.bike.power.p0_w` is now `34.8` (confirmed by step 11's EMP calibration, no longer `null`), `k`/`p_max_w`/`v_max_descent_kmh` stay TODO(confirm). `checks.py`'s own illustrative set-A P0 (~52.5 W, self-derived from the 16 km/h force-balance check) is unaffected; its "metabolic rate, 16 km/h flat" check now expects ~18.2 kJ/min (was ~13.1) with the unloaded term added; F4's roll/climb/stops/drag decomposition deliberately excludes the unloaded term (documented: a mechanical-work-only split). Verification command `python -m mobgrid.energy.checks --out docs/data/step7_energy` (`checks.py`, matplotlib dev dependency) writes 10 PNGs (F1-F10, F7 now also covers F7b's fixed-time panels, F9 now has three panels A/B/C) plus `docs/data/step7_energy_checks.md` (27 PASS/0 FAIL/10 COMPARE, rerun after the third round); run once, committed. Ruff clean; 71 energy tests pass (361 total, 3 pilot deselected). |
