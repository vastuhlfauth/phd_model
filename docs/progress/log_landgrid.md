# Landgrid origins

## 2026-12-22 - National assembly boundary contributions

- Sum all area job allocations by cell, including border and offshore cells.
  Other layers take the core row or, outside all department contours, the
  closest area with the required row; never combine overlapping values.
- Exact 2026 commune-contour distances use expanding spatial windows; report
  outside cells, fallback rows and missing cells among selected layers.
- A bounded d90/2021 origins 1 km ownership check took 31.69 s: 179 uncovered
  centres examined, 29 outside all contours. No national outputs were read.
- National assembly was not run: corrected totals and census/Filosofi checks
  remain pending. The 2021 Filosofi values are only a baseline for 2023.
- Per-department jobs differences can reflect cross-border cell ownership;
  the national total includes every summed job cell.
- Tests: 12 passed, 0 failed; Ruff clean.

## 2026-12-22 - Shared jobs population geography

- National raw keys, market, public, agriculture and outputs share one
  population staging function: census-year COG successors, pre-split control
  units, PLM parents, and centre/overlap/nearest within configured 200 m.
- Outputs map all-premises keys to control units before checking membership;
  unmatched keys remain errors. No output or allocation signatures were changed.
- Reviewed landgrid commune mappings: FF/public input preprocessing maps source
  features into 2026 geography before later control-unit staging; origins
  temporal/FF use growth units, and services use BPE-vintage commune placement.
  These have distinct roles and were not replaced by jobs control units.
- Real outputs: d15/2021 9.05 s, d17/2021 10.84 s, d60/2021 9.84 s,
  d85/2023 10.33 s; each passed with allocation files/checkpoints unchanged.
  d33/2021 output reused in 5.98 s. Of 192 area-states, 179 existing outputs
  have matching input/output file signatures, 13 have no output checkpoint.
- Tests: 65 passed, 0 failed; Ruff clean. Resume jobs/destinations unchanged,
  without force or re-running national choice.

## 2026-12-21 - Jobs output national target path

- National output resolves the targets directly in `--national-controls`, as
  does `allocate_area_keys`; the three legacy allocation paths do the same.
  Their national branches already return early through `allocate_area_keys`.
- Record external national input paths relative to the area root in output
  logs, matching the existing checkpoint signatures.
- d33/2021 real `landgrid.jobs.outputs` passed in 14.20 s; all three allocation
  Parquets and checkpoints retained their sizes and timestamps. Its summary
  reports completed, 129,914 200 m cells, 8,233 1 km cells and no warnings.
- Resume the jobs/destinations runner without `--force`. Do not rerun the
  choice step: it rewrites national inputs and invalidates allocations.
- Tests: 8 passed, 0 failed; Ruff clean.

## 2026-12-21 - Early national origins and social assembly

- `--layers` selects outputs independently of jobs and destinations; checks
  selected inputs exist in each area before writing. Unselected existing
  national output files are not changed.
- Missing destination files or unflagged cells use the existing destination
  membership test: 2026 commune contours, EPSG:3035 cell centre, `ST_Covers`.
  The 2021 Filosofi natural totals and outside-cell check remain in the report.
- Real d01/d69 2021: 2,650 shared 200 m input cells and 106 shared 1 km
  input cells; zero core duplicates at either resolution (4.52 s total).
- All 96 areas have all four selected layers for both states and a 2021
  natural-level reference. National assembly was not run.
- Tests: 8 passed, 0 failed; Ruff clean.

## 2026-12-21 - PLM jobs keys, d60 conservation and national choice path

- Compose configured PLM parents through passage before staging FF/public
  premises; map OSM commune contours too, restoring parent EPCI memberships.
  This covers public, farm and construction paths using the shared contours.
  Only PLM key signatures change; preserve unrelated completed key steps.
- Reject zero all-premises weights for communes at the configured 500-job
  census size boundary. Validate reused raw keys, not just their file stats.
- d60: controls record 60054/60694 as a pre-split union in EPCI 246000582,
  not a cross-EPCI split. Old typeact keys remained under 60694; normalization
  included their weights, but the final join discarded their predictions.
  Remap/reaggregate intact cached weights through the controls crosswalk.
  Reject unobserved positive keys and check every candidate's EPCI totals
  before writing national candidates. Never rescale a short target table.
- Real d60/2023 repaired raw keys passed in 54.16 s; 79 candidate/group
  totals differ from EPCI controls by at most 1.82e-12, no unobserved keys.
  A subsequent full export retry was stopped at two minutes; no national run.
- Real FF/raw timings: d75/2021 48.72/44.64 s; d13/2021 32.78/47.30 s;
  d69/2023 22.09/100.53 s. Their parent premises/typeact/footprint keys are
  positive. d75 public sites also passed in 51.56 s with matching reused.
- National choice reads/writes jobs_national/jobs_market_key_choice.json;
  area seeding and runner checks use it. Preserve pilot file on future writes.
  The already-overwritten pilot choice MUST be regenerated before pilot jobs.
- Tests: 139 passed, zero failed; Ruff clean. Same ordered block is valid;
  it rebuilds remaining PLM key outputs and regenerates candidates/targets.

## 2026-12-21 - Jobs residence geography and coastal centre repairs

- Read all configured FF/grid-year COG passages once; reuse controls' 2026
  successor/pre-split resolution, and compose PLM parent mappings through it.
  Log distinct residence-to-control mappings; unknown codes still fail.
- Previously unmapped codes -> 2026 successors (area/state):
  d25/2021: 25134->25185, 25628->25375; d26/2021: 26219->26216.
  d44/2023 halo and d49/2023: 49321->49160; d64/2023: 64541->64300.
  d69/2023: 69152->69149; d79/2023 halo and d86/2023: 86231->86247.
  d85/2021: 85307->85001; d85/2023: 85041,85271->85292.
- Fresh d49/2023 also resolves 49069->49126; fresh d85/2021 resolves
  85021->85076, 85037/85053->85289, 85041/85271->85292,
  85233->85223, 85307->85001. No missing Lyon arrondissement was observed;
  configured Paris/Lyon/Marseille parents remain covered by synthetic tests.
- Preserve centre/interior/lowest-code selection; otherwise choose largest
  cell intersection, then nearest commune within config/areas.yaml's 200 m.
  Counts are logged and included in raw-export summaries; fail beyond 200 m.
- Fresh real staging: d17/2021 90.66 s (one cell-overlap assignment, no
  unmatched); d49/2023 36.78 s; d85/2021 30.73 s. All passed, no cached staging.
- Preserve bytes/mtime of unchanged controls after forced comparison, updating
  control summary signatures; the full prior command block remains reusable.
  All 183 existing raw-export checkpoints validate; completed exports skip.
- Tests: 39 passed, zero failed; Ruff clean. Original tracked line endings
  restored; normal and --ignore-cr-at-eol diff statistics agree.

## 2026-12-20 - Raw core keys and once-national jobs fitting

- Replace area fitted comparisons with checkpointed raw commune keys and
  observations. Missing key prerequisites still run; completed keys remain.
- Assemble complete metropolitan EPCIs before candidate normalization or
  fitting; score leave-one-EPCI-out weights and persist all-EPCI coefficients.
  Area allocation applies them without fitting; no Paris-specific fallback.
- Preserve existing fallback chains and standalone Gironde allocation.
  Publish the Gironde comparison report before the national choice JSON.
- Validate raw observations against national commune controls, target
  uniqueness/coverage, EPCI totals, hashes and cell-to-commune conservation.
  Reuse unchanged allocation checkpoints; copying the same choice keeps mtime.
- Real raw exports, 2021: d02 91.03 s; d15 47.47 s; d75 103.53 s, all passed.
  Paris's earlier runner trial was stopped at 120 s; direct export succeeded.
  Raw-export-only extrapolation: 0.84-1.84 h for 192 area-states/3 workers;
  prerequisite rebuilds, national fitting and final allocation are additional,
  unmeasured. No national comparison/allocation run was started.
- Audit all 96 dated area logs (historical repeated occurrences, not distinct
  failures): typeact 51; missing FF 11; centres 6; residences 7; ambiguous
  passages 5; absent passages 2; public commune mapping 1; single-EPCI fit 1;
  legacy missing market scores 102. These score files are no longer consumed.
  Original choice summary remains 74 failed area-states (51/11/6/6).
- Tests: 114 distinct focused tests passed; Ruff clean. Run controls_refresh
  for all areas, choose-jobs, jobs/destinations, then assembly 2021 and 2023.

## 2026-12-20 - National comparison sample and prerequisite repairs

- Pool coded FF typeact samples nationally once per vintage, with input/config
  fingerprints; preserve EPCI and departement samples, then use the pool.
  An absent pooled typeact uses the existing all-premises/individuals fallback.
  Log and report each affected departement/typeact.
- Map configured municipal arrondissements for population/centres. Resolve
  overlapping centre contours by interior containment, then lowest code.
- Run checkpoint-aware OSM, controls, premises, farm and public prerequisites
  before comparing; retain unchanged completed key outputs.
- Reuse the controls' same-EPCI split rule for FF/public/population passages,
  retaining mappings outside the selected EPCIs for halo population.
- Original choice summary lists 74 failed area-states: 51 empty typeact
  samples, 11 missing FF keys, 6 centre failures, 6 unmapped residences.
  d69 failed only for missing FF in 2023. d02 2021 comparison passed in 97 s.
- d15 now builds all missing keys; d75 passes centre assignment but exposes
  the invalid per-area fitted comparison. The user approved national fitting
  restructuring; no single-EPCI fallback is introduced.
- Focused tests: 157 passed; Ruff clean. The combined synthetic run
  unexpectedly took 198 s; subsequent validation will use smaller selectors.

## 2026-12-20 - National jobs choice and commune targets

- Add a resumable `jobs_compare` runner stage for core-only score evidence,
  followed by a national choice report comparing each selected key with
  Gironde.
- Persist a single chosen-key target per national core commune and group. The
  EPCI-wide key and fallback determine commune shares; each area allocates its
  core commune target to cells using the same key.
- Validate target coverage against national commune controls and conservation
  against EPCI controls. Final products are restricted to core communes;
  census commune values remain validation references only.
- National allocation target provenance is included in allocation and output
  checkpoints. Gironde's standalone allocation behavior is unchanged.
- Focused synthetic/common/jobs tests: 112 passed; Ruff clean. No national
  comparisons or allocations were run; issue the reviewed command chain.

## 2026-12-20 - All-null split successors in controls

- Ignore census rows only when every employment value is null for a current
  identity-mapped successor in a same-EPCI pre-split union. Keep the missing
  control-commune guard, so a control with no usable observations still fails.
- Report excluded codes by classification and bump the controls checkpoint
  signature so prior successful summaries cannot bypass this validation.
- d60 and d85 2021 controls now conserve their NA38/NA5 totals and pass
  cross-classification checks (7.14 s and 6.66 s). Their failed runs had not
  produced prior 2021 Parquets, so no previous-file comparison is available.
- Synthetic controls tests: 18 passed; Ruff clean. The all-area refresh and
  dependent farm-land checks remain to be run with the prepared command.

## 2026-12-20 - Current COG successor controls and comparison tolerance

- Map a current census commune absent from the source-vintage passage column
  even when it is already a successor in a split; retain the split's control
  commune. This fixes the reported missing codes in d12, d14, d15, d27, d49,
  d60, d69 and d85.
- Compare numeric control values with the configured relative tolerance so
  aggregation-order noise does not appear as a data change. Keep exact
  multiset comparison for duplicate-key outputs.
- First all-area refresh completed, but its exact comparison over-reported
  EPCI differences; failures remain in the specified areas. The row-level
  baselines were removed only after that report was written, so a second
  report compares against the first refresh and cannot reconstruct those
  original baselines.
- Synthetic controls/refresh tests: 21 passed; Ruff clean. Retry the failed
  area/state controls before using the report as the final change inventory.

## 2026-12-20 - National jobs controls refresh

- Resolve COG successor/split geography across configured census vintages.
  Same-EPCI successors share one control commune; current communes absent from
  the passage table use identity mapping only when present in current EPCI data.
- Preserve the commune-to-control crosswalk and mapping rules with controls.
  Add `--force` and a national refresh wrapper that snapshots previous Parquets,
  compares existing commune/EPCI outputs row-for-row, and writes the comparison
  before removing snapshots. New crosswalk files are reported separately.
- On changed controls, rerun the dependent farm-land stage; it currently has
  no controls input in its checkpoint signature and will safely reuse unchanged
  land outputs.
- Synthetic controls/refresh tests: 20 passed; Ruff clean. Full-area refresh
  was approved and is pending; national key choice/allocation remain in progress.

## 2026-12-19 - Area public sites and inland nature reports

- Enforce the public-site drop-fraction guard only when building national
  medians; area jobs still record the kept and dropped counts.
- Empty nature destination classes now report zero cells and population shares,
  with unavailable nearest-distance quantiles shown as n/a.
- Changing the location function invalidates both national median caches, but
  both matching checkpoints remain valid. Rebuild the medians before area jobs.
- Jobs remain blocked: area setup seeds the pilot choice without the scores or
  comparison checkpoints needed by allocation. Pilot scores match the choice
  hashes, but public and farm source checkpoints are stale; copying files or
  bypassing provenance validation would not fix this safely.
- d01 nature had 121,461/152,337 features versus d02's 36,179/41,879. Only
  total timings were logged, so the 855/1,716 s versus 58/159 s disparity
  cannot be attributed to a particular phase from these logs.
- Synthetic public-site and nature-report tests: 56 passed; real smoke pending.

## 2026-12-19 - Border exclusion for OSM jobs keys

- Replace the 1 km public-site fallback by 100 m; report outside-contour kept
  and dropped points by nearest département. Dropped public sites no longer
  exclude FF premises from the combined key. The 0.5% drop guard remains.
- Screen FF footprint candidates and their FF anchor points against French
  contours within 100 m; count kept and dropped candidate matches by FF source
  département. FF and public-FF checkpoints now include contours and the limit.
- Farm and construction polygon keys already clip to selected French commune
  interiors, including boundary-crossing polygons. Synthetic border tests
  confirm foreign polygon area contributes nothing; polygon-level dropped
  counts by département are not produced.
- The previous 2021 summary recorded 87 outside-contour sites within 100 m
  and 491 outside in total, implying 404 dropped under the new rule before
  rerunning. The 2021 matching checkpoint is reusable; the interrupted 2023
  match did not publish a checkpoint and must match again.
- Completed runner jobs markers require `--force`; inner unchanged checkpoints
  still resume. Full-area and national reruns remain user-run.
- Synthetic jobs tests: 99 passed; Ruff clean.

## 2026-12-19 - Public-site nearest-commune fallback

- For points outside all contours, use the geometrically nearest metropolitan
  commune up to 1 km; break equal-distance ties by commune code. Beyond 1 km,
  drop the point and fail only if dropped points exceed 0.5% of located sites.
- National and area jobs summaries include ambiguity, distance-band and dropped
  counts, with affected departments ranked by total and counted per band.
  Dropped sites are attributed to their nearest department for reporting only.
  Summary counts retain the configured small-count suppression.
- Area public-site assignment loads national contours so halo points can match
  neighbouring departments; farm and allocation contour scopes are unchanged.
- The failed 2021 run logged 5,137 ambiguous and 491 unmatched sites. Its
  matching checkpoint is present and its metadata remains valid with the new
  settings; the actual resumed national pass remains user-run.
- A synthetic 491-point, 35,000-contour fallback took 1.08 s with two threads;
  this is not a national runtime estimate.
- Synthetic public-site and controls tests: 67 passed; Ruff clean.

## 2026-12-19 - Public-site boundary assignment and matching checkpoint

- Assign sites covered by multiple 2026 commune contours to an interior
  match first, then the lowest commune code; log the ambiguous point count.
  Fail when a located public site matches no contour. National and area
  processing use the same assignment.
- Persist matched sites and summed footprint areas before commune assignment,
  with source, configuration and matching-code signatures. Later failures or
  assignment changes can resume without repeating matching.
- The failed 2021 run wrote no matched checkpoint: the former checkpoint was
  after assignment. Its first rerun must load and match OSM again; subsequent
  restarts can reuse the new checkpoint. No national run was started here.
- Synthetic boundary, overlap, missing-contour and interrupted-resume tests
  pass; real national results and runtimes remain pending.

## 2026-12-19 - National jobs profiling and repeated-work reduction

- Bulk-load COG mappings via Arrow instead of row-wise DuckDB inserts; reuse
  shared commune contours and publish the existing public FF checkpoint from
  a newly built premises stage. Add timings for jobs processing phases.
- Cache OSM area clips only after input, geometry, query and output signatures
  have been verified; old clips are compared once before receiving a marker.
- d90 2021 isolated timings: controls 9.01 s, FF stage 9.97 s, farm stage
  15.42 s, public build with local medians 34.41 s. Controls, FF, farm and
  public matched reference outputs within 1e-9 relative tolerance (maximum
  absolute differences respectively 0, 1.46e-11, 0 and 3.64e-12).
- d33 2021 controls 13.34 s and FF stage 24.42 s matched pilot checkpoints
  within 1e-9, maximum absolute difference 2.91e-11.
- d03 isolated controls, FF, farm and public spatial phases total about 286 s
  for both states; 96 areas at two workers extrapolates to 3.8 h for only
  these phases. This is not a national runtime estimate: it excludes initial
  OSM clipping, setup, public aggregation, allocation, output and median work.
- First OSM clipping remains slow: d90 took 41.70 s; d03 exceeded 105 s.
  d03 farm cell clipping took 50.02 s for 2023. National-median public builds
  and complete area runtimes remain unmeasured; the builds are user-run.
- Synthetic affected-module tests: 124 passed, 1 pilot deselected; Ruff clean.

## 2026-12-19 - National public-site medians and restart checkpoints

- Compute unmultiplied type, group and all-site footprint medians once per
  state from national jobs features; validate every metropolitan department
  and cache provenance before an area starts public-site processing.
- Retain unchanged area pilot configuration and identical OSM clips so their
  timestamps do not invalidate existing jobs substage checkpoints. Clip
  comparison reads both files and can itself be costly.
- The national matching pass is synthetic-tested but its full-France runtime,
  memory use and completion remain unverified. It checkpoints footprints
  after matching; interruption during matching restarts that work.
- d03 recorded seconds for 2021/2023: controls 249/303, FF premises 297/385,
  farm land 423/464, failed public sites 878/489: 58.1 minutes total. A naive
  96-area, two-worker extrapolation is 46.5 hours for these substeps only.
  Logs have no finer timings. No d33 equivalence or speed improvement verified.
- Synthetic jobs and runner tests: 83 passed; Ruff clean. No real runs.

## 2026-12-19 - Inland nature coastline check

- When an area has no extracted coastline, test same-year national coastline
  ways against its halo. An intersection remains an error; otherwise beach
  polygons are empty and other nature classes continue. No new data source.
- Synthetic coastline and polygon tests pass; real national rerun pending.

## 2026-12-18 - Windows promotions and national nature completion

- Landgrid file/directory promotions use common.fileio retries, as do mobgrid
  stages. Lock exhaustion and non-permission errors remain explicit failures.
- Nature's fully assembled pending output can finish promotion without
  rebuilding its index, assembling batches or copying fragments; input and
  completed-output signatures, fragment files and counts are verified first.
- Synthetic tests cover a persistent final lock followed by rename-only resume,
  missing completed files, and transient file/directory locks. No real runs.
- Run `python -m landgrid.osm.national nature --year 2023 --resume-candidates`
  before the area nature reruns. Completed 2024 jobs remain untouched.

## 2026-12-17 - National jobs geometry repair

- Assemble and validate polygons per feature; retry failed/empty areas using
  noded lines and a zero buffer, then skip and count unrecoverable features.
  Clip intersections likewise retry after a zero buffer.
- `--resume-candidates` accepts the verified previous jobs assembly identity:
  completed fragments stay unchanged, so the resumed output mixes old and
  repaired assembly. Batch markers and the summary report skipped counts;
  legacy completed batches had no skipped features.
- Synthetic self-intersection and interrupted-batch tests pass. No national
  data were modified or rerun; the 2024 jobs pass remains running.

## 2026-12-17 - Temporal national growth regression

- National fallback now pairs comparable census units per measure, excluding
  all-null records before unit aggregation; both union inputs select every
  requested variable explicitly. Missing département measures fall back to
  their national measure, not departmental population. Invalid factors log
  variable and counts.
- The 2021 national census has 16 all-null metropolitan commune records.
  Synthetic tests pass; the bounded d32 allocation check reached its
  110-second limit before factor construction completed. Full reruns pending.

## 2026-12-17 - Neighbouring-department temporal growth

- Département census factors include neighbours outside the area's growth-unit
  mapping. Natural allocation falls back by measure to metropolitan census
  growth if département growth is unavailable; invalid growth still fails.
- Summaries count national-fallback units and natural cells. Synthetic temporal
  tests: 44 passed; Ruff clean. The d25 real rerun remains pending.

## 2026-12-17 - Services placement vectorization

- On a 20,000-row d33 BPE sample, the origin-to-commune join was still
  running after 75 s; it used Python grid-coordinate UDFs inside the join.
- Materialize core communes and vectorized cell centres before the DuckDB
  spatial join; calculate cell IDs in SQL. BPE source-coordinate bounds
  retain core/halo-commune and other-CRS exceptions for relocation.
- Halo/core point membership uses a single spatial join against tiled
  polygons. On the full 520,184 selected 2021 rows, d33 placement took
  9.32 s (2 threads, 2 GB; input/geometry setup excluded). Point and 200 m/
  1 km outputs matched the completed 2021 outputs exactly, ignoring order.
- Synthetic services tests: 12 passed; no production output was rewritten.

## 2026-12-17 - Temporal growth fallbacks (d13, d14, d16-d18)

- Growth units lacking census factors take the département growth
  (`department_growth_units`); `_temporal_department_growth_factors` added.
- Natural cells: département by commune, centre, nearest; counts
  `department_by_commune_cells`, `department_by_centre_cells`,
  `department_by_nearest_cells` in the summary fallbacks.
- Synthetic tests in `tests/landgrid/origins/test_temporal.py` (42 passed).

## 2026-12-17 - N1 national jobs spill incident

- The user reports the resumed 2022 jobs pass spent over 30 minutes in
  `_batch_index` and spilled 133 GB; terminals were killed and spill deleted.
- Anchor indexing now assigns nodes via a small lon/lat grid and joins
  hash-partitioned node, way and relation anchors, not the full candidates
  table to itself. Grid assignment controls assembly batches only; final jobs
  partitions still use exact feature centroids. Nature uses the same index.
- Reduced the configured national DuckDB defaults to 12 GB and four threads;
  runner limits are unchanged. National jobs and nature configure DuckDB's
  60 GB spill limit from `config/national_osm.yaml` without changing the
  runner's config schema. DuckDB spill is cleaned on ordinary failures.
- Synthetic tests only; the two-department benchmark remains pending. Run:
  `python -m landgrid.osm.national jobs --year 2022 --benchmark 25 90 --output-dir data\interim\national_osm_benchmark_25_90`
- Its dated `national_osm_jobs_2022_benchmark_d25_d90_summary.md` reports
  time, peak RSS, candidate counts and sampled DuckDB spill (a lower bound).
  Index partitions and outputs are not spill; resumed timings omit reused work.
- Log times separate the full-PBF scan stages from indexing and batch assembly.
  Use `python -m landgrid.osm.national counts --candidates data\interim\landgrid\national\osm_jobs_2022_checkpoint\candidates.parquet`
  for national counts. Rough estimate: retain measured full-PBF scan time and
  scale sample indexing/assembly by the national/sample candidate-way ratio;
  sparsity, Paris and large relations make this uncertain, not a guarantee.
- Do not restart the national jobs or nature 2023 pass until the benchmark has
  been reviewed; no real pass was started.

## 2026-12-17 - N1 resumable national OSM assembly

- Jobs and nature reuse verified candidate Parquets, assemble whole features in
  département batches without national-boundary clipping, and checkpoint each
  batch. Nature still partitions by extent; jobs still use centroids.
- `--resume-candidates` explicitly permits a previous signature mismatch after
  checking the available checkpoint metadata; it logs a warning. Final output
  is staged and existing unmatched output is never overwritten.
- Batch fragments remain on disk alongside final output; logs report batch time,
  process peak memory and unlocated relations. National time, memory and disk
  requirements remain unmeasured; no real pass was run.
- Synthetic OSM tests: 23 passed, one pilot deselected; Ruff clean.

## 2026-12-17 - N1 DuckDB resource limits

- `config/resources.yaml` controls the 32 GB memory budget, national 16 GB /
  six threads, runner default three workers at 6 GB / three threads, and spill
  root under data. The runner rejects worker counts above the configured budget.
- Runner stages inherit limits through the environment and use private spill
  directories removed when their process exits; the national CLI similarly
  isolates spill and excludes concurrent national passes with an OS lock.
- Synthetic resource and runner tests only; national OSM assembly repair pending.

## 2026-12-17 - N1 shared BPE selection

- Services previously selected national BPE separately in each area. Selected
  inputs use a shared Parquet with an operating-system file lock so concurrent
  areas build it once. Its key now includes the actual vintage-specific TYPEQU
  set: the synthetic regression reproduced cross-area cache reuse when files
  matched but selections differed, and now confirms separate selections.
- Synthetic cProfile on the small placement fixtures shows 3.27 s in placement
  and 3.71 s in aggregation under profiler overhead; this does not explain or
  predict the 852.67 s real d48 run. BPE tests: 8 passed; Ruff clean.

## 2026-12-17 - N1 d33 services scope and timings

- The d33 2021 log records 1,550.48 s (09:17:32–09:43:23); the 2023 run
  records 990.50 s. Both logs have only whole-job timings, so the exact historic
  stage split is unavailable. Source inspection found each area materialized
  the shared national selected BPE and placed all selected rows before the halo
  filter. DuckDB's synthetic EXPLAIN reports `SPATIAL_JOIN` for `ST_Covers`;
  this was not an unindexed spatial join.
- BPE loading is now lazy and area candidates are materialized before coordinate
  transformation/placement (core department, halo commune points, plus all
  EPSG:2154 coordinates within halo bounds); the origins-to-commune join only
  considers core communes. Stage timings are now logged for subsequent runs.
- Synthetic services tests pass; no real data was run. The d33 rerun is needed
  to measure actual stage times and validate runtime improvement.

## 2026-12-17 - N1 tolerant area comparison

- `common.area_compare` matches rows on exact non-floating columns and compares
  floating values at relative tolerance 1e-9, reporting the maximum absolute
  float difference. It accepts both `_1km` and `_1000m` social filenames.
- Synthetic comparator tests: 7 passed; Ruff clean.

## 2026-12-17 - N1 arrondissement COG repair

- Map configured Paris, Lyon and Marseille arrondissement codes to parent
  communes for COG selection and cell-commune output; preserve shared FF
  classification checkpoints. Synthetic FF tests: 36 passed.

## 2026-12-16 - N1 runner and nature assembly repair

- The runner checks national département polygons only when nature or jobs are
  selected. Social is an independent origins-only step with its own status;
  destinations still builds its existing flags and social outputs.
- Nature relation assembly nodes crossing member lines before building areas;
  jobs retain the original assembly. Synthetic tests cover crossing rings and
  holes, but the reported national TopologyException has not been rerun.
- Nature candidate checkpoints now have input signatures and survive assembly
  errors. Previously generated candidates have no signature and cannot be
  verified; the first retry must rescan the PBF, including old partial passes.
- Tests: runner, destinations, nature polygons and S5c3 synthetic tests passed;
  Ruff clean. User must run both national nature passes and the test areas.

## 2026-12-17 - N1 national runner, part 1

- Areas (item 1): one working folder per area, `data/areas/dXX`, with its own
  `config/` copy, a generated `config/pilot.yaml` (département, halo from
  `config/areas.yaml`, 50 km default), a junction to `data/raw` and to `packages`,
  and seeded choice files and BPE reference. Chosen because stages already read
  `root/config` and write under `root/data`: no change to the 76
  `load_pilot_config` call sites. The pilot is the repo root (33, 50 km).
  `common.area_compare` checks d33 against the pilot row for row (not run on real data).
- Gironde (item 2): `inside_gironde`/`final_gironde` became `inside_core`/
  `final_core` (destinations, services, nature, gridgraph reads both names);
  `_create_gironde_origins`, `nature_report_gironde` and the JSON key
  `gironde_beaches_over_minimum_m` renamed; labels "core"/"halo". The services
  published-count check is now limited to `reference_department` (33).
  `acquire/discovery.py` holds a national region table: unchanged. Jobs sources
  were already parametric. Mobgrid report labels left as is.
- National OSM (item 3): `python -m landgrid.osm.national jobs|nature --year Y`
  writes `dept=XX` partitions; areas clip them. Measured on Monaco only.
- Runner (item 4) and assembly (item 5): see decisions; checks in
  `docs/data/national_landgrid_check.md` (written by the assembly).
- Test areas (item 6): d90 origins 2021 done in 139 s; services fixes above;
  extrapolation in `docs/data/national_test_areas.md` (about 96 h, 24 h, 12 h
  for 1, 4, 8 workers, unmeasured).
- Tests: areas 5, national 4, osm national 2, assembly 3, destinations/services/
  nature 36, gridgraph 89 passed; Ruff clean.
- Follow-up (user answers): FF is computed once per département and vintage in
  `data/interim/landgrid/ff_shared` (junction in every area; signature does not
  depend on other départements); nature features are partitioned by bounding-box
  extent (1 km tolerance), deduplicated by (osm_kind, osm_id) when an area reads
  them, and unlocated relations are counted in `nature_features_{year}_summary.json`;
  jobs keep centroid partitioning, untouched. Commune contours are converted once
  to Parquet (`data/interim/landgrid/shared`, `landgrid.contours`) and read by
  destinations, services, nature and the national department table; jobs and the
  2021 origins report still read the GeoJSON. Mobgrid "Gironde" labels: N2b.


## 2026-12-15 - Step 4 report-independent jobs checkpoints

- Farm land, premises, public sites, market, public and agriculture allocation,
  and final jobs checkpoints now fingerprint data products, not reports.
- Legacy report entries are ignored while real products and downstream input
  signatures remain checked. Missing reports produce a job warning.
- Read-only checks: saved data-output signatures match for all seven stages in
  both years; these checks did not verify every input or rerun a stage.
- Synthetic module tests: 92 passed; Ruff clean. No landgrid data was rebuilt.

## 2026-12-10 - Step 5 S5e social and destination flags

- Add social tables and configured 23-bit destination tables, with input,
  nested-count, flag-decoding and 2026 Gironde centre checks.
- Both states passed the checks: 97.56 s for 2021, 103.19 s for 2023;
  the two-state report took 95.64 s. Six synthetic tests pass; Ruff clean.
- Expected social references match the inclusive source-cell counts, not
  Gironde-centre counts. Some pilot job and population centres lie outside
  Gironde; the sources do not cover the full halo.
- Cell IDs alone cannot independently establish an input's absolute CRS;
  the checks validate cross-resolution nesting and per-type child sums.
- Report: `docs/data/step05_destinations_pilot.md`. No per-cell products
  from restricted sources are committed.

## 2026-12-10 - Step 5 S5d nature destination cells

- Add separately fingerprinted cells stage, exact segmented ring intersections,
  halo-boundary exclusion, nested aggregation and population-distance report.
- 5 km square window from the largest 2021 forest, with a square test halo:
  preparation 0.056 s; rings, segments, halo segments, halo matches and clip
  exclusion each <0.01 s; cell intersections 0.05 s; 200 m and 1 km aggregation
  0.01 s each; 226 cells; total 0.142 s. This is not a full-halo benchmark.
- Attempted to prepare the actual halo for the window; stopped after 120 s
  before geometry preparation finished. Full-state and report timings remain
  unknown; the few-minute target is not verified.
- Run `python -m landgrid.nature polygons --year 2021`, then the same command
  for 2023, then `python -m landgrid.nature report`; expect over two minutes
  for halo preparation and an unknown total per command on this machine.
- Synthetic nature tests: 17 passed; changed-file Ruff clean.

## 2026-12-10 - Step 4 J4fix jobs geometry collections

- Extract polygon components in farm, construction, FF and public consumers;
  preserve point public sites and discard geometries without polygon parts.
- Invalidate consumer checkpoints, not the shared OSM extraction checkpoints.
- Add a pre-rebuild snapshot and aggregate comparison for Gironde farm areas
  and AZ cell movement at both resolutions. Annual AZ validation retains
  fitted coefficients, individuals shares and cross-validation errors.
- Touched jobs tests: 69 passed; changed-file Ruff clean.
- Rebuild chain and indicative timings: `docs/data/osm_jobs.md`. No real-data
  builds or scans run; the baseline must be captured before rebuilding.

## 2026-12-09 - Step 5 S5c3 nature corrections

- Extract polygon components, label nature geometries EPSG:3035, remove the
  protected class and land mask, and share the services halo construction.
- The 0.5 ha forest minimum follows clipping and dissolve; beaches use 500 m
  to coastline boundaries. Reports include geometry, forest and state audits.
- 2023 40 km window, 708 features, old/new seconds: beach 0.18/0.08;
  classification 0.01/0.01; clip 0.05/0.02; dissolve plus provenance and
  flags 0.13/0.15; forest and park minimums <0.01 each. Old protected audits
  <0.01 each; new report intersection 0.02, using the square as department.
  Largest forest part 83,821 ha. Thresholds/classes differ between timings.
- A 100 km window with the actual Gironde geometry identified repeated report
  intersections: 13.06 + 8.76 s before reuse, 10.41 s after; dissolve
  1.92/3.71 s, provenance 1.60/1.70 s. Full-state runtime remains unverified.
- A 140 km window included a 193,492 ha forest; dissolve took 5.38 s,
  provenance 3.46 s and Gironde report intersections 15.86 s. The 2023
  checkpoint contains 196 forest collections with 264,679.21 ha of polygon
  components before halo clipping, matching the reported diagnosis.
- Jobs collection and CRS findings are in `docs/data/osm_jobs.md`. Nature
  extraction fingerprints change and both states need re-extraction/build;
  the last extraction took 206 s, but the new full build time is unknown.
- Nature tests: 15 passed; changed-file Ruff clean.

## 2026-12-09 - Step 5 S5c land-mask build repair

- Both user-run builds failed after extraction: DuckDB rejected the halo
  geometry outside the commune union aggregate.
- Aggregate the single halo geometry in the land-mask query; extraction
  fingerprinted functions and settings are unchanged, and both feature
  checkpoints match their recorded output signatures.
- Added a synthetic commune-file test for union, halo clipping and an empty
  mask. Pipeline tests: 8 passed; Ruff clean. No PBF scan was run for this
  repair.
- Both builds and the combined report still need to be rerun and verified.

## 2026-12-09 - Step 5 S5c nature polygon stages (implemented; real runs pending)

- Shared OSM passes and assembly are committed with the calendar manifest
  repair in `12b8308`; jobs OSM and manifest tests passed (23 passed, 1
  deselected).
- Added configured snapshots, services-halo geometry, 2026 commune land mask,
  separately fingerprinted extract/build checkpoints, `--force`, and stage
  timing logs.
- Protected areas alone are clipped to commune land. Beaches and rivers keep
  their full halo-clipped geometries; the report audits land removed by
  protect class and by matching Gironde/Arcachon feature names.
- Synthetic pipeline tests: 11 passed; Ruff clean. A 50,000-overlapping-
  polygon build took 3.905 s, below the one-minute threshold; DuckDB dissolve
  retained, no Shapely switch.
- No France PBF was read. The previous jobs extraction took 6,744.2 s per
  snapshot; each nature state is expected to take about 112 minutes plus build.
- Real nature outputs and the report remain to be generated after both
  configured PBF snapshots are processed.

## 2026-12-08 - Step 5 S5b services pilot

- Added configured BPE groups, source validation, final-point placement,
  nested cell counts, checkpointed CLI and aggregate reconciliation report.
- Kept 2025 `_U`/`_Z` precision coordinates as a distinct placement method;
  area membership uses final points, not a cell flag.
- Origin cells are assigned to communes by their centres; the pilot builds
  and real group counts, placement shares and runtimes remain to be run.
- Validated all 17 configured groups and 36 codes per vintage against the
  local BPE nomenclatures.
- Six synthetic tests pass; Ruff is clean. The checker pilot took 104.2 s:
  five CSVs were byte-identical, while coordinate sharing had identical rows
  in a different order because its query does not order results.
- Updated steps 6 and 12 to merged; step 5 remains in progress.

## 2026-12-08 - Step 5 S5a BPE data page and checks

- Added the BPE 2021/2025 schema page, code labels and source registrations.
- Verified all 36 selected codes per vintage; no published code crosswalk was
  present in the supplied Varmod/TYPEQU files.
- Generated 20-row samples and code/group counts for Gironde and its configured
  50 km halo; recorded quality modalities, commune checks and exact-coordinate
  sharing in `docs/data/bpe/`.
- The 2025 selected services include 498 Gironde records with reported
  positioning precision of 500 m or more; section 7.3's blanket sub-100 m
  statement needs review. BPE 2025 is dated 1 January 2025, used as the
  specified 2023 proxy.
- The nationwide point-in-commune check produced its CSV once; a later refresh
  exceeded the two-minute limit and was stopped. Use
  `python -m docs.data.bpe_check --commune-only` locally if it needs refreshing.
- `ruff check docs/data/bpe_check.py` and the bounded pilot output command pass.
- No services tables were built; S5b remains.

## 2026-12-03 - Step 4 J6b final jobs outputs and validation

- Added the resumable section 7.6 command for 200 m and nested 1 km jobs.
- It verifies current allocation checkpoints and choice provenance, then
  checks every EPCI-by-group control before writing cell totals.
- The final report compares selected totals and NA5 sectors by commune,
  includes choice-file mean D and runner-up margins, and scores the
  all-premises and individuals benchmarks against all jobs at once.
- Added synthetic coverage proving EPCI attribution errors fail even when
  national group totals still match.
- `test_outputs.py`: 5 passed; Ruff clean after final formatting.
- No real-data runs were made; run both annual output commands after current
  choices and allocations are rebuilt.

## 2026-12-02 - Step 4 public and AZ scoped checkpoint repair

- User-run market allocations succeeded for both years. Public sources failed
  on the legacy whole-file jobs configuration signature; both farm sources
  also failed signature checks. Existing restricted files were not modified.
- Added consumed-setting scopes for public sites, farm land, public comparison
  and allocation, and AZ comparison and allocation. Choices record those
  annual scopes; legacy checkpoints and choices require rebuilding.
- Allocation cache keys use only their own choice entries and score hashes;
  the original choice-file hash remains recorded as provenance.
- Public/AZ choice commands print and summarize changes against previous entries.
- Synthetic source, scope, allocation and choice tests: 76 passed; Ruff clean.
- The full ordered 16-command rebuild sequence is in
  `docs/data/osm_jobs.md`, "Rebuilding legacy public and agricultural checkpoints".
- No real builds or choices were run; changed public/AZ entries remain unverified.

## 2026-12-02 - Step 4 allocation attribution and choice provenance

- The market, public and agriculture allocation products now retain
  `cell_id`, `commune`, `epci`, `sector` and `jobs`; rows aggregate only within
  that full key, preserving the previous cell-sector sums.
- Their checkpoints record the choice-file hash and selected method per group.
  A product-version signature forces cell-only outputs to rebuild.
- A synthetic shared-cell/two-commune/two-EPCI test verifies distinct output
  rows and conservation to each EPCI for all three product paths.
- `test_allocate.py` and `test_agriculture.py`: 35 passed; Ruff clean.
- No real-data allocation was run. Rebuild all six annual products with the
  current choice before downstream validation.

## 2026-12-02 - Step 4 output aggregation groundwork (incomplete)

- Added synthetic-tested 200 m group/total aggregation and 1 km nesting, with
  global group-control conservation checks.
- Existing allocation products contain only cell, sector and jobs: commune and
  EPCI attribution is lost, so exact EPCI checks and commune validation cannot
  be reconstructed from them. No final output command or report was added.
- The requested four all-jobs benchmarks are not individually specified.
- The public and agriculture checkpoints predate the current choice file;
  their selected allocations need provenance verification before final output.

## 2026-12-02 - Step 4 J5c FZ choice

- Market scoring now writes full-precision D for the three construction
  candidates; only the FZ entry expands to nine candidates.
- The two-year choice replaces FZ only. If the fitted candidate wins, final
  allocation refits weights on all selected EPCIs and applies the J5c fallback.
- Synthetic allocation and choice tests: 20 passed; Ruff clean.
- The 2021 real-data score refresh exceeded the 118-second cap; existing
  score/choice files remain unchanged. The 2023 refresh and allocations were
  not run. Rerun both comparisons, then choice and both annual allocations.

## 2026-12-02 - Step 4 FZ construction comparison

- Wired threshold individuals, merged construction-site polygons and the
  leave-one-EPCI-out fitted combination into the FZ comparison report.
- Added own-key, all-premises and individuals fallback with EPCI conservation.
  The report gives FZ D by commune size class, fallback jobs and fitted
  coefficients, ranges and term shares; counts below 50 are suppressed.
- `--ignore-choice` is score/report-only; it does not rewrite market outputs
  or the choice file. Existing market candidates and choice methods are intact.
- Synthetic acceptance and all 19 allocation tests pass; Ruff is clean.
  Production data comparisons remain for the user to run.

## 2026-12-02 - Step 4 construction polygon groundwork (incomplete)

- Added a synthetic-tested helper to clip and union selected OSM construction
  polygons by 2026 commune and cell; overlapping footprints count once.
- It excludes nonmember communes and nonpolygonal geometries. The helper is
  not connected to a production build or allocation.
- The FZ fallback has been clarified; production scoring, reporting, choice
  and allocation are still incomplete. Do not run construction comparisons.

## 2026-12-02 - Step 4 construction groundwork (incomplete)

- Added synthetic-tested construction features: the population threshold is
  applied before splitting a cell among communes, and the fit uses typeact FZ
  surface, all professional surface and individuals.
- Added non-negative leave-one-EPCI-out fitting and cell-key materialization.
- No production workflow uses these helpers yet. OSM construction polygons,
  fallback allocation, scoring, reports, choice and market integration remain.
- Do not run construction comparisons or replace the existing market choice.

## 2026-12-02 — Step 4 J4c: agricultural fit with individuals

- Added the AZ non-negative fit using five land types in hectares plus
  commune-split individuals, scored with leave-one-EPCI-out fits.
- The seven AZ candidates enter the existing two-year choice; if selected,
  allocation refits on all EPCIs. Reports give all-EPCI weights, fold ranges
  and the fitted-job share attributed to individuals.
- Agriculture score checkpoints were versioned so older J4b scores cannot
  resume as current. Restricted outputs remain under `data/interim/landgrid/`.
- Synthetic fit, key allocation and two-year workflow tests pass; Ruff clean.
- J4b baseline: residents mean D 34.4%, fitted land 35.8%, equal land 37.7%.
  No new real comparison or allocation was run; rerun the five AZ commands.

## 2026-12-02 - Step 4 agricultural commune scope repair

- Reproduced the AZ comparison failure: the farm builder used all departmental
  contours, including nonmember communes in the neighbouring department.
- Future builds clip only selected EPCI members. Existing signed farm-land
  products remain usable: allocation explicitly filters to control membership
  and reports excluded row counts and a warning.
- Full selected EPCI scope is unchanged, including cross-department members.
  Premises with out-of-scope communes still fail.
- Synthetic builder and two-year workflow regressions pass: 12 tests passed;
  Ruff clean. No real comparison or allocation was run.
- Rerun the five documented AZ commands; no farm-land rebuild is required.

## 2026-12-02 - Step 4 agricultural key choice and allocation

- Compare six AZ keys with own, all-premises and individuals fallback;
  leave-one-EPCI-out non-negative land fits score D for each year.
- Extend the existing two-year choice; selected fitted land uses each year's
  full-EPCI fit. Outputs, scores, weights and validation remain restricted.
- Synthetic two-year choice, full fit, fallback and conservation tests pass.
  Input checkpoint signatures for both years are current; no real comparison
  or allocation was run.
- Report forestry and oyster gaps, naming relevant EPCI. Forest/coast EPCI
  rankings remain unverified: the available source contains neither layer.

## 2026-12-02 - Step 4 agricultural land build

- Added the resumable 2021/2023 OSM farm-land build for selected EPCI members:
  commune-contour clipping, priority merges, and 200 m cell-commune areas.
- Output includes five land types, farmyards and farm buildings in restricted
  `data/interim/landgrid/`; report contains department aggregate areas only.
- Horticulture's three source tags and each type's before/after merge areas
  are reported. Feature counts and records are not disclosed.
- Synthetic file-to-cell acceptance passed, including overlaps and cell splits.
- No real-data build was run. Agriculture key comparison and later jobs stages
  remain out of scope.

## 2026-12-02 - Step 4 agricultural groundwork (incomplete)

- Added synthetic-tested tag classification and cell-commune polygon union
  with more-specific types taking precedence, and non-negative full and
  leave-one-EPCI-out fits. A fixture combines the three horticulture tags.
- The farm-land build, comparison, choice, allocation, gap report and their
  command-line workflows are not implemented. Do not run agricultural jobs.
- Synthetic tests: 8 passed; Ruff and Pylance diagnostics clean. No real data run.

## 2026-12-02 - Step 4 public-key fallback

- Public keys fall back to the other specified public source, then all
  professional premises, then individuals; combined OSM/uncovered-FF keys
  report use of only one component. Fallback jobs remain in variant scores.
- Validation reports include jobs by variant, group, year and fallback level;
  small job totals are suppressed. Public comparison checkpoints are bumped.
- Bounded pilot key check: both years' public variants have a usable public
  or all-premises key for every positive control. It did not check the
  individuals benchmark; full comparisons and choice remain user runs.
- Synthetic allocation, fallback, scoring, reporting and resume tests pass.

## 2026-12-02 - Step 4 public-key comparison and allocation

- Implement five public keys, two-year group choice with margin, restricted
  200 m allocation, group and NA5 validation, and signature-checked resume.
- The public choice extends the existing market choice; market scores and
  selected methods remain readable. Synthetic acceptance: 17 tests passed.
- Pilot input checkpoint metadata is current. A bounded key check found
  positive controls with zero OSM-only and group-FF weights in both years.
  Section 7.1 requires an error for zero-sum keys, so actual comparisons and
  choice are blocked pending a decision; no fallback is assumed.
- Real comparisons and allocation were not run. Commands and blocker:
  `docs/data/osm_jobs.md`, public-key comparison section.

## 2026-12-02 - Step 4 public building levels

- The user completed both market builds and allocations and the 2021 public
  build; 2023 failed on a matched public building with levels `1,2`.
- Parse numeric, list/range and `R+n` levels; use one footprint for missing,
  malformed or out-of-range values. Report distinct buildings by case and
  untagged raw-value frequency, suppressing counts below the configured limit.
- Both public years need rerunning; the changed jobs configuration also
  invalidates their existing FF checkpoints. Market checkpoints are unaffected.
- Synthetic parsing, shared-building report and stale public checkpoint tests
  pass; real-data reruns and report review remain with the user.

## 2026-12-02 - Step 4 public-site cells and market signatures

- Market premises, comparisons and choice now fingerprint consumed config
  values, excluding public tags. Legacy signatures cannot prove those values;
  rebuild both premises, comparisons, the choice and allocations once.
- Added the resumable annual public-site cell build and restricted report:
  use-tag precedence, shared buildings, levels, three median fallbacks,
  2026 commune points and uncovered FF footprint-fallback weights.
- A default requires complete departmental coverage by the configured OSM
  clip; missing coverage, absent medians and invalid levels fail explicitly.
  The coverage check assumes the extract matches the current pilot settings.
- The report suppresses small counts and identifies known omitted military
  sites by selected EPCI; the list is not exhaustive.
- Synthetic file-to-cell, shared footprint, fallback, exclusion and resume
  tests pass. No full public-site computation was run.
- Public-key validation, selection and allocation remain future work.

## 2026-12-02 - Step 4 public-site groundwork (incomplete)

- Added configured public activity tags, conditional kindergarten mapping and
  exclusion of the listed non-public uses.
- Added synthetic helpers for matching use sites to public building footprints,
  sharing a building among sites, and excluding covered FF premise points.
- This is not yet a public jobs build: departmental median defaults, reporting,
  key comparisons, two-year choice and allocation integration remain open.
- The jobs configuration changed, so existing market checkpoints and choices
  must be rebuilt before applying them.

## 2026-12-02 - Step 4 market choice score snapshot

- Both premises builds and initial market comparisons completed in the user's
  run. The choice and 2021 allocation completed; the 2023 allocation failed
  because the 2021 rerun rewrote score values with rounding differences.
- Preserve the selected score snapshots when applying a choice; check both
  years' validation inputs and score hashes before allocating.
- Reproduced the rounding issue in a synthetic two-year workflow; the choice
  must be rebuilt from the current scores, then both allocations rerun.

## 2026-12-02 - Step 4 market footprint and choice

- Add snapshot-matched OSM footprint fallback for zero-surface premises,
  sharing a building among matched premises; retain original surfaces.
- Compare footprint variants and select per-group keys by mean 2021/2023 D,
  including FZ. Choice and scores are restricted and checkpointed.
- Correct the all-premises benchmark to include unmapped professional premises;
  the pre-choice market fallback remains the original mapped-premises key.
- Synthetic footprint, allocation, choice, conservation and resume tests pass;
  real-data runtimes, gains, scores and chosen methods await user runs.

## 2026-12-02 - Step 4 J3 typeact market validation

- Added two restricted comparison keys: distribute no-`cconac` premises with
  `typeact` by observed premise-count shares in all 12 groups; use EPCI shares
  at 30 or more premises and otherwise the full department shares.
- The second variant excludes the `cconlc = 'CB'`, private-owner vacancy proxy.
  Premises with neither `cconac` nor `typeact` remain out; no key was selected.
- J2's 500–4,999-job commune medians were BE 64.7% (individuals 53.6%),
  IZ 61.7% (all premises 44.9%), RZ-UZ 53.4% (individuals 37.4%), and HZ
  100%; these small-commune medians do not choose a key.
- Replaced median relative error with job-weighted dissimilarity D, overall
  and for every commune-size class containing at least 10 communes. Reports
  include added weight by group and zero predictions where census jobs are 20+.
- Premise counts below 50 are suppressed; validation commune counts and D
  remain visible. Outputs and typeact samples stay in `data/interim/landgrid/`.
- Synthetic allocation, department fallback, vacancy exclusion, D and resume
  tests: 13 passed; Ruff and Pylance syntax/signature checks passed.
- No real-data build was run. Run premises then market commands for both years;
  later OSM, agriculture and construction keys remain.

## 2026-12-02 - Step 4 market premises and allocation

- Added configured division groups, surface fallback and combined public-owner
  classification for the full selected EPCI scope, including department 24.
- Cell-commune weights, public-owner counts, jobs and validation reports stay
  in interim; signatures guard completed products. Invalid surfaces are errors.
- Split origins individuals across 2026 communes with FF residence shares,
  mapping native `idcom` using the FF metadata's COG source year; use 2026
  contour centres for unsupported cells. Report and check population totals.
- Allocate the seven market groups, with all-premises and individuals fallbacks;
  compare both benchmarks, commune errors and available independent NA5.
- Synthetic allocation, geometry, report and resume checks pass; Ruff passes.
  Real builds and their reports remain pending.

## 2026-12-02 - Step 4 J1 real control builds

- Ran both year commands; current input/output signatures matched the
  completed products, and the summaries report no warnings.
- The 28 selected 2026 EPCIs include 536 member communes; no selected pilot
  commune is unmapped. Counts include members outside Gironde.
- 2021 scoped totals: 728,882.5843 jobs; NA38, groups and NA5 agree within
  source precision. Gironde NA5 is 727,918.1295, within 0.005 of reference.
- 2023 scoped totals: 763,295.8236 jobs; the independent NA5 difference is
  within 0.01. Gironde NA5 is 762,345.72555, within 0.005 of reference.
- Both years have identical observed NA38 and derived group codes.
  EPCI-group counts below 50 are reported, not smoothed (4 in 2021, 1 in 2023).
- Focused controls tests: 14 passed; Ruff passed. J1 verified; continue at J2.

## 2026-12-02 - Step 4 J1 scoped totals and census classification repair

- Correct the NA38-to-12 mapping for industry (BZ, CA-CM, DZ, EZ) and
  information/professional services (JA-JC, MA-MC); reject unknown activities.
- Sum 2021 detailed sexes/statuses, not absent `_T` rows; explicitly select
  2023 period, frequency, geography and total dimensions.
- Aggregate jobs in DuckDB after commune passage and full-EPCI selection;
  compare NA38, groups and independent NA5 on that same scope.
- Separate outside-scope communes from pilot mapping failures. Unrelated COG
  splits are excluded; splits touching selected EPCIs remain explicit errors.
- Complete all 12 groups, include zeros below five, and use half-open size
  classes. Compare rounded department references within half a cent.
- Products now use configured `data/interim/landgrid`; filter classification
  `group` for controls, `NA5` for references. Old interim-root products are
  superseded. Keep fractional controls in DOUBLE without rescaling.
- Add input/output-signature resume, atomic writes and aggregate job reports.
- Synthetic acceptance tests cover both full census paths, zero groups, exact
  EPCI conservation, unknown/null inputs, scope, rounding, splits and resume.
- Controls tests: 14 passed; Ruff passed; Pylance reports no errors.
- Real checks used bounded census-code samples and the small COG workbooks
  only; no full census build was run. Rerun both year commands.

## 2026-12-02 - Step 4 J1 COG Excel header fix

- Reproduced the reported EPCI binding error and the same passage-reader
  error with synthetic XLSX archives.
- Read the machine headers on row 6 explicitly; select `CODGEO`, `EPCI`,
  `DEP` and year-specific passage columns by name, not `column0` positions.
- Restrict passage rows to `COM`; preserve the first data row and code zeros.
- Controls module: 6 tests passed; Ruff and Pylance syntax checks passed.
- Small real COG reader check: 28 EPCIs, 536 member communes (two outside
  Gironde); the 2021 merger maps `33409` to `33008`.
- Full census commands and their output summaries remain unverified; rerun
  both year commands in the user's terminal.

## 2026-12-02 - Step 4 J1 employment controls

- Added `landgrid.jobs.controls` to build 2021 and 2023 workplace employment
  totals from TD_EMP2/empformactivity and NA5 validation totals.
- 2026 COG EPCI membership includes every commune of EPCIs selected by the
  configured department; the annual passage maps source commune codes first.
- Output totals are written to `data/interim/` as commune and EPCI Parquet
  tables, with group and NA5 sector fields and a JSON summary.
- Summary checks cover NA38/group/NA5 consistency, department NA5 reference
  totals, unmapped communes, small EPCI cells and commune-size noise.
- Synthetic tests cover a merged commune, NA38 grouping and cross-department
  EPCI membership; 3 passed. Ruff passed. Real-data runs were not started.

## 2026-12-01 — Step 4 Gironde OSM jobs inventory

- Both dated pilot extracts are inventoried against the union of 534 Gironde
  communes; per-tag counts, clipped footprint areas, missing footprints and
  duplicate-tag measures are in `docs/data/osm_jobs.md`.
- Of distinct matched public-building features, 3.8% in 2022 and 5.4% in
  2024 have a non-empty `building:levels` tag. Small counts are suppressed.
- Agriculture and construction areas remain mapped feature sums, not
  deduplicated land areas or calibrated job keys.
- No France PBF was read during the inventory; each analysis query stayed
  below one minute. Geometry assembly still needs major speedup nationally.

## 2026-12-01 — Step 4 boundary command parameter fix

- The user-side boundary command failed before reading contours: positional
  `COPY` parameters bound `33` as the `ST_Read` dataset.
- A named-parameter version produced a valid non-empty geometry on a synthetic
  GeoJSON and reused the completed checkpoint on its second invocation.
- Rerun the corrected command on the 2026 contours; the Gironde inventory and
  public-building levels share remain pending.

## 2026-12-01 — Step 4 OSM inventory boundary blocker

- Both buffered pilot extractions completed: 2022 has 2,847,997 features in
  6,744.2 s; 2024 has 2,894,441 features in 22,503.1 s.
- The Gironde commune-boundary union query was interrupted after 50 s, before
  any feature inventory query, in accordance with the user time limit.
- Buffered pilot totals are not Gironde totals. The requested inventory and
  public-building `building:levels` share remain pending.
- Geometry assembly must be much faster before a national run.

## 2026-12-01 — Step 4 three-pass OSM extraction

- Replace the single-pass join with three filtered, checkpointed PBF passes;
  candidate selection and its boundary limitation are recorded in decisions.
- The 2022 buffered pilot completed: 2,847,997 features in 6,744.2 seconds.
- User reports geometry assembly alone took about 1 h 47 min; it must be made
  much faster before a national run.
- The user is running 2024; defer the OSM jobs inventory until both outputs
  are available, including the Gironde public-building `building:levels` share.

## 2026-11-30 — Step 4 OSM source selection fix

- Both snapshot commands stopped before scanning: the manifest contains 14 OSM
  extracts per vintage, including neighbouring countries and regions.
- Select the national `osm-{year}` entry and verify source type and vintage;
  missing or mismatched entries remain explicit errors.
- Tests cover both actual manifest snapshots, invalid source metadata, and the
  CLI up to the extraction boundary. Verified the configured input paths exist.
- France runs and the deferred OSM jobs inventory remain pending.

## 2026-11-30 — Step 4 item A: OSM jobs extractor

- Implement one-pass, checkpointed OSM candidate extraction for 2022 and 2024,
  clipped to 2026 EPCIs containing département 33 plus the configured halo.
- Assemble direct way polygons and multipolygon relations; retain tags,
  feature flags and clipped WKB in Parquet with resumable checkpoints/logs.
- The contour check selected 28 EPCIs; synthetic feature tests and the Monaco
  PBF pilot passed. Ruff and Pylance checks are clean.
- France snapshot scans were not run. Run the two CLI commands and return their
  summaries before creating `docs/data/osm_jobs.md`.

## 2026-11-30 — Step 4 jobs data pages

- Document census workplace employment, FF professional premises and Overture
  places for the Gironde pilot; no package code or raw data changed.
- Census NA5 totals are fractional; 2026 EPCI membership requires the COG
  passage for a 2021 merger, and two EPCI extend into Dordogne.
- FF `cconac` includes numeric-only codes outside Cerema's documented NAF
  subclass format; prefix-based NA5 results are provisional. Combined owner
  codes, zero surfaces and missing activity need explicit treatment.
- Overture's category-to-NACE mapping from the cited study is not present.
- Spatial pilot counts use the 2026 commune boundary; restricted FF results
  are aggregate-only with small counts suppressed.
- Documentation only; no tests, data modifications, or long jobs.

## 2026-11-30 — Section 6.6 1 km origins outputs

- Add `python -m landgrid.origins.outputs --year 2021` or `--year 2023` to
  map current 200 m counts to section 6.6 names and sum by nested 1 km cell.
- Use the vintage-matched FF cell table for dwelling stocks; calculate household
  size and mean SNV income after summing, leaving zero-denominator ratios null.
- For 2021, join Eurostat `CHG_IN`, `CHG_OUT` and `T`; null/negative inputs
  remain missing and affected output-cell counts are reported. Do not join
  these 2020–2021 measures to 2023.
- Keep `active`, cars, `imputed` and `natural_cell_id` absent from 1 km output.
- Section 6.6 exception pending a spec update: `residential_change` is
  `CHG_IN + CHG_OUT`, `residential_change_abroad` is `CHG_OUT`, and
  `eurostat_population` is `T`. Reusable source-to-output maps are in
  `config/origins.yaml`.
- Focused origins outputs/config tests: 36 passed; Ruff passed. No real-data
  output was built.

## 2026-11-30 — Step 3 method-choice exception

- Keep proportional within the configured tolerance of the best regression;
  otherwise select the regression with lower pooled error.
- Preserve proportional fallback for failed or over-bound fits. The section 6.3
  step 4 exception is approved pending a spec update.
- Synthetic validation and cross-validation tests: 22 passed; Ruff passed.
- Rebuild choices, compositions and temporal products; no real-data run.

## 2026-11-30 — Step 3 regression covariate clipping

- Both regression models clip observed prediction covariates to their fitted
  training ranges; missing values retain mean imputation and indicators.
- Cross-validation uses each fold's training ranges; composition reports
  clipped-cell counts per modelled variable and covariate.
- Invalidate prior composition and cross-validation checkpoints; rebuild the
  choices and compositions before the temporal products.
- Synthetic composition and cross-validation tests: 32 passed; Ruff passed.
- Section 6.3 step 4 exception approved pending a spec update; real rebuilds
  and temporal report remain for the user to run.

## 2026-11-30 — Step 3 small-count temporal growth

- For both variant-a periods, require configured minimum counts of 50 in both
  census years after deriving age bands; otherwise use the same measure's
  département growth, then individual growth if unavailable.
- Département totals use all available census communes, not pilot units;
  report affected units and their 2021 main-residence population by variable.
- Weight the 2023 census-growth check by each unit's 2022 FF main-residence
  share in the run cells. Missing shares and census populations are disclosed.
- Synthetic temporal and FF tests: 73 passed; Ruff passed. No real-data runs.
- The section 6.3 exception is approved pending the user's spec update; rebuild
  both composition grids, temporal products and the variant-a report.

## 2026-11-30 — Step 3 scoped temporal growth diagnostics

- Use the main-residence population selector `LOG_T4` /
  `DS_RP_SERIE_HISTORIQUE` / `DWELLINGS_POPSIZE_OCS_DW_MAIN` for 2023
  individuals, matching `P21_PMEN`; `POP` is total population.
- Limit growth fallback and incomplete-unit counts to run-cell growth units;
  retain full-input counts under the JSON `national` key.
- Separate dwelling and Filosofi-household downscale fallback cell counts;
  report each variable's census-measure growth beside grid growth.
- Synthetic temporal module: 33 passed; Ruff passed. No real-data build run.

## 2026-11-30 — Step 3 temporal FF grid metadata

- The real command rejected `ff_cells_2024` because its metadata records grid
  year 2021. This is the intended Filosofi natural grid for splitting 2023
  cells, so validate against the base grid year when the target has no grid.
- The same run exposed an outdated `origins_2021_composition.json` FF
  signature; rebuild the 2021 composition after the current 2022 FF build.
- Synthetic temporal module: 32 passed; Ruff passed. No real-data build run.

## 2026-11-30 — Step 3 2021-to-2023 temporal origins

- Add the default census path from the 2021 composition/Filosofi natural cells
  to the 2023 product, using stable COG units and the configured census selectors.
- Weight natural-cell growth with `ff_cell_communes_2022`; split with
  `ff_cells_2024`. Write `origins_2023_200m.parquet` and a JSON comparison
  of base/target totals, growth sources and fallback counts.
- Synthetic end-to-end test covers stable-unit aggregation and a missing-age
  fallback. Focused origins tests: 76 passed; Ruff passed.
- The real-data build was not run; see the command in the task report.

## 2026-11-30 — Step 3 temporal report vintage boundaries

- The real natural allocation completed, but the report rejected differing
  2019 and 2021 natural-cell assignments.
- Match temporal predictions by 200 m cell and aggregate on 2021 boundaries.
  Exclude and count entire 2021 natural cells lacking complete base-year
  natural-allocation coverage for every product and reference metric.
- Report reassignment and excluded values; preserve existing missing-FF and
  departmental reference checks. Do not change or rescale build products.
- Synthetic temporal module: 31 passed; Ruff passed. Real report needs rerun.

## 2026-11-30 — Step 3 temporal growth-unit key fix

- The real variant-a commune allocation completed; the natural allocation
  rejected distinct base communes sharing a growth unit in a 200 m cell.
- Validate the FF cell-commune key using `cell_id` and original `idcom`;
  aggregate their main residences by natural cell and growth unit as before.
- Synthetic regression verifies weighted totals for two communes in one unit
  and rejection of duplicate original cell-commune rows.
- Temporal module: 30 passed; Ruff passed. Natural build and report need reruns.

## 2026-11-30 — Step 3 natural-cell temporal allocation

- Add a natural-level allocation using base natural-cell totals and growth
  factors weighted by base-vintage Fichiers fonciers main residences.
- Reuse the direct builder's natural downscaling, direct weights, and
  base-coefficient model functions; retain commune allocation as an option.
- Census growth is the configured default (`growth_2023: census`, variant a);
  variant b remains available. The temporal report compares both allocations
  with direct 2021.
- A synthetic 200 m natural-cell control verifies exact base-total × weighted
  growth; focused temporal tests passed before the final test parametrization.
  Ruff findings were corrected, but final validation was not rerun.
- Real variant-a builds and the report were not run.

## 2026-11-30 — Step 3 temporal report scope fix

- Both real temporal variants completed; the report rejected their sparse
  2022 FF cell scopes against the direct 2021 pilot grid.
- Compare on direct pilot cells, filling absent predictions only when the cell
  is absent from target FF; reject assignment conflicts and missing FF-cell
  predictions. Excluded outside-pilot cells and totals are reported.
- Age-adjustment and target equal-split diagnostics retain the full temporal
  scope and are labelled accordingly. Original allocation unmatched counts
  are growth-unit counts, separate from pilot commune matching.
- Synthetic end-to-end report and scope regressions pass; the real report
  remains to be rerun and reviewed.

## 2026-11-30 — Step 3 temporal test report

- Added `python -m landgrid.origins.temporal report` to compare temporal
  variants a/b and the direct 2021 composition grid with Filosofi 2021.
- Report covers natural-cell sums, validation.py non-imputed 200 m metrics,
  pilot-only commune matching, equal-split cell totals and pre-IPF age-margin
  adjustment quantiles/outlier counts.
- Temporal summaries now retain the natural-cell adjustment median, deciles,
  and counts below 0.5 and above 2 so the report uses pre-IPF values.
- Temporal module tests and Ruff pass; the real report was not run. Existing
  variants must be rebuilt to add the adjustment distribution.

## 2026-11-30 — Step 3 temporal allocation-scope fix

- Both real variants progressed past model training but failed on invalid
  temporal weights. A synthetic full-command fixture reproduces the error
  when FF cells lie outside the target natural-cell scope.
- Restrict allocation weights to target cells; count excluded FF cells in the
  summary. Preserve the target scope when allocation creates cell totals.
- Use unit-wide main-residence fallback weights and identify invalid columns.
- Full synthetic commands for both growth variants, including model fitting,
  age IPF and zero-direct-weight fallback, pass. Affected modules: 44 passed;
  Ruff passed. Real-data completion remains unverified.

## 2026-11-30 — Step 3 temporal training-cell fix

- Both temporal variants failed during the 2019 within-cell training check.
- Train on the 2019 composition grid and 2021 FF covariates, independently
  of the 2022 prediction grid and its natural-cell assignments.
- Synthetic regression verifies different natural-cell assignments, training
  cells absent from the target, target covariates and duplicate rejection.
- Composition and temporal module tests: 41 passed; Ruff passed.
- The real temporal builds were not rerun; their completion remains unverified.

## 2026-11-30 — Step 3 temporal 2019–2021 comparison

- Added `python -m landgrid.origins.temporal --base 2019 --target 2021
  --variant a|b`; variant a uses geometric 2015–2021 census growth projected
  over two years, variant b uses Fichiers fonciers main-residence growth.
- Base controls are shared across communes by 2021 FF residence counts;
  target weights use 2022 FF cells and cell-commune residence shares.
- Refit composition weights on 2019 inputs, apply them to 2022 FF features,
  rescale age margins, and run natural-cell age IPF.
- Outputs include the 200 m Parquet and JSON totals, multi-commune units,
  fallback counts, unmatched communes, and age-margin adjustments.
- Synthetic two-commune acceptance test: 1 passed; Ruff passed. No real-data
  build was run.

## 2026-11-30 — Step 3 FF stage performance

- Select pilot natural cells and neighbouring departments directly from the
  Filosofi 200 m natural identifiers and commune lists; cache both by Parquet
  and pilot configuration signatures.
- Materialize FF grid keys before the DuckDB natural-cell equality join;
  preserve missing-location and overlapping-natural-cell checks.
- Synthetic equivalence and cache invalidation: 35 FF module tests passed;
  Ruff passed.
- Isolated 2022 real-data check: selection 0.163 s, map 0.265 s; five
  departments as before. All 233,038 previous output cell assignments match.
  The selected 3,953 natural cells match the old geometric selection.
- No complete FF build run; full output and rebuild timings remain unverified.

## 2026-11-29 — Step 3 FF cell-commune growth units

- Each FF build writes original `idcom`, common stable `growth_unit` and main
  residences by 200 m cell and commune, including zero-count dwelling groups.
- Units connect configured vintage, previous-year and grid-year edges to 2026.
  Split units remain combined, not individual 2026 commune codes.
- Source-year selection and distinct-code coverage over all available vintage
  partitions are logged and saved in build JSON; threshold is configured at 10.
- Synthetic integration: one test passed; Ruff passed. No real build run;
  actual coverage counts and chosen years remain to be checked in build logs.

## 2026-11-27 — Step 3 commune parsing and FF performance

- Filosofi 2019 concatenates five-character `lcog_geo` codes; 2021 uses
  comma-separated codes. Both use the same column name. Preserve leading zeroes.
- In the 2021 FF checkpoint for Gironde, mismatches drop from 75,982 to <50.
- The corrected 2019 Gironde scope reaches 3,884 natural cells, versus
  3,870 before; 14 are added, none removed. Rebuild downstream products.
- FF builds now log stage times, cache both full Filosofi inputs as Parquet,
  check completed outputs before loading data, and use grid-key joins.
- Historical 2021 FF log: 699 s total, about 6.5 s classification; cached
  2022 log: 472 s total. Other stages were not timed in those runs.
- Synthetic FF tests: 33 passed; Ruff passed. The <60 s build and <10 s cache
  targets have not been verified on real builds; no full job was run.
- COG-mapped cell-commune output and temporal products remain open.

## 2026-11-27 — Step 3 year-aware origins inputs

- Configured the 2019/2021 Filosofi-to-FF pairings once; the default remains
  2021. FF, downscale and composition accept `--year`.
- The 2019 builders read the unpacked interim CSVs and reuse 2021 method
  choices; model fits use 2019 data without cross-validation.
- Synthetic touched-module tests: 55 passed; Ruff passed. No real data run.
- Not yet implemented: COG-mapped cell-commune output, census integration,
  temporal comparison and the 2023 grid. Do not treat the commands below
  as completing the temporal test.
- Prepare files with `python -m landgrid.origins.unpack_filosofi`.
- Build FF: `python -m landgrid.origins.fichiers_fonciers --vintage 2021 --year 2019`;
  `python -m landgrid.origins.fichiers_fonciers --vintage 2022`;
  `python -m landgrid.origins.fichiers_fonciers --vintage 2024`.
- Run `python -m landgrid.origins.downscale --year 2019`, then
  `python -m landgrid.origins.composition --year 2019`. The latter requires
  the 2021 method-choice JSON under interim.

## 2026-11-27 — Step 3 stable-unit census growth factors

- Census measures are summed within connected, year-specific COG units before
  growth ratios are calculated; per-variable factors use census measures or
  their denominator.
- Added individual-growth fallback support for unavailable census bases and
  fallback-to-individual handling for missing configured measures.
- Synthetic temporal tests: 16 passed; Ruff passed. No real data was accessed.
- The end-to-end 2019–2021 temporal test and 2023 grid remain open.

## 2026-11-27 — Step 3 temporal archive preparation

- Added resumable preparation of the two nested 2019 Filosofi archives using
  Windows `tar`, restricted to configured interim destinations.
- Synthetic extraction tests: 5 passed; Ruff and Pylance syntax checks passed.
  The real archives were not unpacked or validated in this session.
- The 2019 unpacker is not yet integrated with the FF or composition builders.
  Commune allocation, COG matching, growth and temporal outputs remain open.
- Run `python -m landgrid.origins.unpack_filosofi` to prepare the archives.

## 2026-11-27 — Step 3 chosen composition and within covariates

- Applied configured overrides, then cross-validation choices, then the
  configured default; missing choice files warn. The benchmark is unchanged.
- Within models train on eligible non-imputed 200 m observations in reached
  natural cells. Within-constant/dependent features are dropped and recorded;
  interim reports include dispersion-adjusted model diagnostics.
- Composition and cross-validation checkpoints invalidate on changed inputs
  or fitting rules. INSEE within results are in-sample; Eurostat is independent.
- The `dnbniv` bound of 80 stays as a plausibility check; `dniv` is not used.
  Section 6.3 wording will be fixed separately.
- Synthetic touched-module tests: 44 passed; Ruff passed. No real data or full
  jobs were run.

## 2026-11-27 — Step 3 verified separation and proportional guards

- Reproduced the actual fold-1 `ind_inc` failure: the missing-covariate
  indicator separates the unknown-age counts; its finite unpenalized fit
  does not exist. The earlier synthetic numerical fixes did not resolve it.
- At the user's direction, configured `ind_inc` proportional to individuals;
  excluded it from both fitting paths and method choice, retained its age-IPF
  margin. No boundary solution or regularization was applied.
- Added the configured absolute bound of 10 on non-intercept coefficients.
  Separation/non-convergence, singular fits and over-bound coefficients cause
  logged proportional fallbacks in composition and cross-validation.
- Cross-validation reports and JSON list fit/fold/reason; any failed variable
  is forced to proportional in final choices. Changed rules invalidate old
  checkpoints; the existing proportional benchmark is untouched.
- Synthetic changed-module tests: 54 passed. Ruff passed, excluding the
  unrelated pre-existing E501 in `fichiers_fonciers.py`.
- With explicit approval, checked all five actual folds in separate hard-capped
  runs: fitting, scoring and all three methods' control totals passed.
  Actual composition fitting/IPF and pooled JSON/report generation also passed.
  `men_5ind` used the configured guard (over-bound/singular fits).
- Each check stayed below two minutes; retained only aggregate diagnostics
  under `data/interim/landgrid/guarded_crossval_checks/`.
- Run `python -m landgrid.origins.crossval`; rebuild composition if needed with
  `python -m landgrid.origins.composition`. Neither full command was run.

## 2026-11-27 — Step 3 stable within-cell line search

- The user's retry completed fold 0 and failed fitting `ind_inc` in fold 1.
- Reproduced the same error synthetically with correlated covariates:
  subtracting large log-likelihood totals rejected a positive Newton update.
- Compare the conditional likelihood increment directly using `expm1` and
  `log1p`; keep the model, convergence tolerance and full-step stopping rule
  unchanged. Failed line searches now report aggregate step diagnostics.
- Synthetic composition tests: 14 passed; Ruff passed. The prior weak-variation
  repair and explicit separated-fit failure remain covered.
- No real-data run; the original `ind_inc` cause remains unverified.
- Retry `python -m landgrid.origins.crossval`; fold 0 can be reused.

## 2026-11-27 — Step 3 within-cell convergence repair

- The user's cross-validation run failed in fold 0 during within-cell fitting.
- Reproduced false non-convergence synthetically with weak within-group
  covariate variation; absolute coefficient updates did not stabilize even
  though the conditional predictions had stabilized.
- Centered the fitting design within natural cells (conditional likelihood
  unchanged) and check the full Newton update of the conditional predictor.
  Damped steps cannot masquerade as convergence; divergent fits still fail.
- Fitting errors now identify the variable, iteration limit and predictor-step
  size, without including restricted observations.
- Synthetic solver and cross-validation tests: 17 passed; Ruff passed.
  No real-data run; the original failing variable remains unverified.
- Retry `python -m landgrid.origins.crossval`; completed folds are resumable.

## 2026-11-27 — Step 3 grouped cross-validation integration

- Added the standalone five-fold grouped cross-validation command, refitting
  natural-level and within-cell models outside each held-out natural cell.
- Applied the existing direct-weight and age-IPF steps to all three methods;
  scored the shared, non-imputed section-6.5 200 m holdouts by cell size and
  Eurostat density class.
- Added per-fold interim checkpoints, pooled method choices, within-model
  dispersion and suppressed zero-offset counts, plus the aggregate report.
- Synthetic acceptance and targeted validation/config tests passed. Ruff passed
  on changed code; an unrelated pre-existing E501 in `fichiers_fonciers.py`
  was excluded. No restricted inputs or real data were accessed.
- Run `python -m landgrid.origins.crossval` to perform the experiment.

## 2026-11-27 — Step 3 within-cell experiment groundwork

- Added a standalone within-cell Poisson fitting primitive with
  household-weighted preprocessing, zero-offset exclusion and
  Pearson-dispersion-adjusted standard errors.
- Added grouped-fold, pooled-median and tie-breaking validation helpers.
- Recorded the second-home decision and the experimental specification
  exception. The proportional benchmark remains unchanged.
- The new helpers are not connected to the composition or validation
  commands. Cross-validation, choice-file handling, model reporting and
  chosen-method output remain to be implemented; do not interpret the
  existing reports as cross-validated results.
- Only synthetic tests were run; no real data was accessed.

## 2026-11-26 — Step 3 validation checkpoint serialization

- Fixed positive-reference counts returned by DuckDB as decimals, which caused
  the aggregate JSON checkpoint to fail during the user's validation run.
- Synthetic tests cover JSON serialization for both validation paths; no
  real-data validation was rerun. Rerun `python -m landgrid.origins.validation`.

## 2026-11-26 — Step 3 experimental composition and age consistency

- Added dwelling-level natural and 200 m FF covariates and direct counterpart
  weights, with household fallbacks and the proportional benchmark retained.
- Added standardised household-weighted Poisson models, five-fold validation,
  individual-first age/income weights and natural-cell age IPF with `ind_inc`.
- Extended section-6.5 three-method validation and Eurostat age comparisons;
  under-11 and under-18 ratios to under-15 are informational only.
- Restricted products, model diagnostics and cell failures remain in interim.
  FF departments, models and validation metrics have resumable checkpoints;
  the three commands write dated logs and aggregate summaries.
- Synthetic touched-module tests and Ruff pass; no real data was run.
- Real-data performance, model convergence and age-margin compatibility remain
  open. Commands are in `docs/data/step03_origins_pilot.md`.
- Existing cleaning applies the floor-code threshold to `dnbniv`; section
  6.3 names `dniv`. The discrepancy remains open before model interpretation.

## 2026-11-26 — Step 3: Eurostat validation missing-data handling

- Count non-imputed 200 m validation cells by Eurostat match, unavailable
  population, and null, zero or negative land surface; counts may overlap.
- Fall back to the full 1 km² area for missing or non-positive land surface.
  Retain unmatched and unavailable-population cells in separate density classes.
- Exclude unavailable population from 1 km comparison totals; do not abort when
  no valid 1 km comparison remains.
- Synthetic validation tests and Ruff pass; no real-data validation was run.

## 2026-11-26 — Step 3: household downscaling and section 6.5 validation

- Added 2021 Filosofi natural-cell downscaling to 200 m using hybrid 2022
  Fichiers fonciers main residences, with dwelling and Filosofi-household
  fallbacks; 200 m natural cells are copied.
- Added the aggregate-only validation report against non-imputed INSEE 200 m
  cells and the Eurostat 1 km grid, including natural-cell/density strata and
  the equal-split baseline.
- Added synthetic coverage for zone-total preservation, fallback selection,
  error statistics, 1 km containment and suppression of counts below 50.
- Targeted origins tests: 32 passed; Ruff passed. No restricted-data build or
  report was run.
- Rebuild, commune-report, downscale and validation commands are documented
  in `docs/data/step03_origins_pilot.md`.

## 2026-11-26 — Step 3: adopting the 2021/2022 hybrid

- Adopted `hybrid_2024` as the configured 2021 and 2022 rule under section 6.3;
  2024 remains `own`, and own comparisons require a separate output directory.
- Extended the `idlocal` join to 2021 and kept the default hybrid output at
  `data/interim/landgrid/`.
- Updated comparison wording and removed the obsolete build warning; the five
  pilot départements took 2–4 seconds each.
- Focused synthetic hybrid tests pass (3 cases); Ruff passes. No real-data
  build was run.
- Recorded the broader second-home/occasional-dwelling commune and
  natural-cell comparisons, including both null-`ccthp` variants; synthetic
  report tests pass. No broader-category report was run on restricted data.

## 2026-11-26 — Step 3: experimental 2022 hybrid comparison

- Added opt-in `hybrid_2024`; the default remains `own` and hybrid builds
  require a separate output directory. 2022 vacancy remains unchanged.
- Added SQL/Python synthetic branch tests, duplicate-key rejection and
  suppressed CLI counts; settled 2024 RS transfers are not main residences.
- Added a side-by-side census comparison, hybrid branch counts and natural-cell
  household-ratio deciles using complete geometric department containment.
- Synthetic origins tests: 26 passed; Ruff passed. No real data was read.
- Real-data commands are documented in `docs/data/step03_origins_pilot.md`,
  but interrupted builds lack checkpoints and automatic logs/summaries.
- Hybrid adoption and the real-data comparison remain open.

## 2026-11-25 — Step 3d: census selectors and commune report

- Verified 2023 commune housing selectors in the public long-form census file:
  `LOG_T1` / `DS_RP_SERIE_HISTORIQUE` and four housing `TAB_MEASURE` values.
- Added the dimension-value row-count inventory and documented the selected
  periods, selectors, and department-33 comparison. Three measures are within
  3.4% of 2021; second homes differ by +6.35%.
- Added `ff_communes_{vintage}.parquet` beside the cell aggregate, including
  owner-occupied inputs for the recent-transfer sensitivity cases.
- Added the `report` subcommand with matched-commune ratios/deciles, three
  transfer interpretations, top second-home gaps, Filosofi `log_soc`, and
  suppressed small counts.
- Synthetic origins tests and Ruff pass. No real FF build or report was run.

## 2026-11-25 — Step 3c: SQL pipeline and census schemas

- Moved Fichiers fonciers classification, cell assignment, cleaning
  diagnostics and aggregation into DuckDB; synthetic results match the
  Python reference.
- Derived the default department set from the pilot commune list and natural
  cells; `--department` remains an override.
- Added the census dossier-complet schema page with the 2021 and 2023 row
  counts. The 2023 Parquet has no `P23_*` fields and stores measures in
  `OBS_VALUE` with dimension selectors.
- Kept the 2023 commune comparison pending verified housing selectors; no
  census observations or guessed selectors were added to documentation.
- Targeted origins tests: 13 passed; Ruff passed. No real FF build or report
  was run.

## 2026-11-25 — Step 3 origins: config, natural helpers and FF cells

- Added `config/origins.yaml` for 2021, 2022 and 2024 FF vintages and section
  6.3 cleaning codes. Only the second-home rescaling coefficient is unconfirmed.
- Added `filosofi.py` natural-cell decoding, 200 m containment and derived
  département lists from `lcog_geo`.
- Added `fichiers_fonciers.py` 200 m classification, cleaning, aggregation,
  cache signatures and restricted-data diagnostics. House/flat flags use
  `loghmais` / `loghappt`.
- Synthetic tests pass; real FF builds and commune ratios remain deferred to
  the commands in `docs/data/step03_origins_pilot.md`.

## 2026-11-25 — Step 3b aggregate checks

- Added restricted-data aggregate checks to `docs/data/fichiers_fonciers.md`;
  counts below 50 are suppressed and no row-level values are included.
- In the 2022 département-33 partition, `X`/`Y` match EPSG:3035 ranges and
  98.54% of dwellings match a Filosofi 200 m row. `ban_geom` EWKB records
  SRID 2154; 35.93% of paired points fall in different 200 m cells.
- Exact share outside the département-33 bounding box remains open; the full
  local commune-geometry scan exceeded the one-minute limit.
- No local Cerema documentation was found for `source_geo`, `vecteur`,
  `ccthp` or `proba_rprs`; no code meanings or field substitutions inferred.
- `loghvac = 't'` and `ccthp = 'V'` select exactly the same 74,847 dwellings.
  The two candidate main-residence rules each count 782,301.
- 774,603 candidates lie in a Filosofi 200 m row intersecting 33, against
  735,421.1 Filosofi households. Fewer than 50 located candidates fall outside
  every natural-level cell (0.0056%); 1,190 candidates lack `X` or `Y`.
- Strict / combined `catpro2` containing `F1`: 111,881 / 118,658, versus
  99,906.6 Filosofi `log_soc` in the 33 200 m rows.
- Neighboring departments required: 17, 24, 40 and 47; all four 2022
  `pb0010_local` partitions exist. No package code or specification changed.

## 2026-11-25 — Step 3 data pages (in progress)

- Added Fichiers fonciers, Filosofi and Eurostat grid pages; indexed all three.
- Fichiers fonciers 2022 department-33 Parquet reads directly in DuckDB:
  1,766,607 rows; `idlocal` is unique.
- The 2022 schema has no `geomloc` or `rppo_rs`; no aliases were inferred.
  Section 6.3's four occupancy/residence groups cannot be computed.
- Filosofi 2021 totals: 2,324,577 200 m rows and 146,641 natural-level rows
  across metropolitan France, Martinique and La Réunion.
- The department-33 Filosofi subset uses official `lcog_geo` commune
  intersections. 200 m sums reconcile to natural-level values in every
  metropolitan natural cell (maximum household gap about 1.5e-9).
- Natural-level cells with linked populated 200 m records in both department
  33 and another department: at least 157; 19,450.2 whole-cell households.
- Eurostat grid IDs round-trip for all 4,595,919 grid-coded rows. 6,992
  linked 1 km cells total 1,656,946 population; this is not a clipped or
  independently boundary-validated total.
- A direct DuckDB read of the full 2021 commune geometry exceeded 60 seconds
  and was stopped. No raw data changed and no package code was added.
- Before implementation, resolve the missing Fichiers fonciers fields and
  obtain exact geometric straddler / Eurostat boundary counts if needed.
