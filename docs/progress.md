# Progress

Read this file at the start of every task and update it at the end.

## Current landgrid jobs work

- Assembly sums jobs across area files per cell; other layers retain core
  rows and choose the nearest available area for centres outside all 2026
  department contours. The corrected national totals remain to be computed.
- Origins and social can be assembled independently with `--layers`; missing
  destination flags use the 2026 contour centre test as `inside_core`.
  The report compares origins with Filosofi 2021 (a baseline for 2023) and
  jobs with state census controls. National assembly must be rerun to verify.
- Area key comparisons export raw core-commune surfaces, areas, individuals
  and observed jobs, with no local fitting or EPCI-fragment normalization.
- National comparison assembles complete metropolitan EPCIs, scores fitted
  candidates with leave-one-EPCI-out coefficients, and saves full national
  coefficients. The report compares selected keys with Gironde before choice
  publication and final allocation.
- For each EPCI/group, the selected method's commune shares become one
  national target table. Area allocations apply each core commune target to its
  cells using the same key; EPCI-spanning communes are not duplicated.
- Runner prerequisites preserve completed key checkpoints; raw exports and
  final allocations resume only when input/output provenance still matches.
- Real 2021 raw exports passed for d02 (91 s), d15 (47 s), d75 (104 s).
- User's national comparison completed 180/192 area-states. Geography repairs
  now map historical residence codes through the census control units and PLM
  parents. Unmatched centres use largest cell overlap, then nearest within
  the configured 200 m, failing beyond it.
- Fresh geography staging passed: d17 2021 (91 s), d49 2023 (37 s), d85 2021
  (31 s). All 183 existing raw export checkpoints validate; no completed key
  outputs were invalidated. Unchanged forced controls refreshes preserve
  original Parquet bytes/timestamps so the same command block reuses them.
- National choice and allocations completed. The output path fix was followed
  by 17 area-state failures on historical commune geography; jobs population
  staging now shares the national COG/control-unit and coastal-centre rules.
  d15/2021, d17/2021, d60/2021 and d85/2023 outputs passed without changing
  allocation products or checkpoints. Existing output signatures still match.
  Resume jobs and destinations without force.
- Do not repeat `choose-jobs` for this restart: it rewrites national controls,
  candidates and targets, invalidating completed allocation signatures.
- National choice now belongs in `data/interim/landgrid/jobs_national/`;
  the previous run overwrote the pilot choice, which must be regenerated
  before any pilot jobs rerun.
- PLM FF/public/OSM keys map municipal arrondissements before joins; changed
  PLM key checkpoints rebuild, while other areas retain their signatures.
  Raw exports reject zero premises keys for census communes at the configured
  500-job size-class boundary and reject keys without observed control units.
- d60's 60054/60694 split is within one EPCI, not cross-EPCI: reaggregate
  cached keys to 60054 through the controls crosswalk. Real 2023 candidate
  totals conserve EPCI 246000582 to 1.82e-12 across 79 method/group checks.
- Real PLM checks passed for d75/2021, d13/2021 and d69/2023. A later full
  d60 export retry was stopped at two minutes; its repaired cached keys and
  conservation were verified separately. Relaunch the unchanged command block.
- Run controls refresh, choose-jobs, jobs/destinations, then assembly for each
  state. The generated report is `docs/data/jobs_national_choice.md`.

## Current network work

- The cleanup and points branches are merged. Completed cap45 chains are
  reused only when the graph's current inputs still match its checkpoint;
  isolated rehearsal also checks those inputs before starting.
- Open: when a completed cap45 scenario has stale graph inputs, the runner
  stops without overwriting it. Automatic in-place scenario recovery remains
  unavailable because cap45 preparation refuses to replace stale scenarios.
- National core points use the assembled cell owners across both states;
  area graphs preserve point and transit ownership. Transit excludes national
  activity and dropped cells. The point union coverage check is unchanged.
- Restart the 43 areas with missing required cells plus 46 additional areas
  with missing positive-job cells, then rebuild both unions and all transit
  points. The additional list is a conservative audit, not a count of outside
  cells. See `docs/data/step09_points_national.md`.
- Open: some national jobs >= 1 have no national destination row (for example
  2021 cell 1444518826); N1 must check destinations after the jobs assembly.
- d90 2021 real points completed; both years' required d90 cells are present
  at both resolutions, with no duplicates.
- Points use the jobs EPCI-aware passage and configured arrondissement
  mappings before reconciling premises. d27 and d75 premises reconciled for
  both years; d15's split passage resolved for both vintages. The d27 full
  points attempt was stopped at 110 s before completion.
- The points logic fingerprint changes for every area; retain checkpoints for
  areas outside the selected restart rather than invoking all-area points.
- National cost features now use model-selected terms and reusable activity and
  junction indexes; batch checkpoints rebuild after the algorithm change.
  d90/d33 samples match saved radar and peak calculations for both states.
  Warm-cache feature benchmarks are 2.1/3.3 s (d90) and 7.2/7.7 s (d33),
  2021/2023 respectively; these exclude output writes and full cost stages.
  National costs still need the resumed run and end-to-end timings.
- Radar checkpoint audit selected d01-d06 in both states, d59 in both states
  and d62 2021. The d04 2021 check has completed; 14 remain for a no-force
  rerun. Unchanged matching and unfitted car costs are retained when only
  national activity inputs changed.
- The national AVATAR peak model completed; its separate station-edge
  maxspeed reader still needs invalid-limit handling.
- National atlas car stages are configured for free-flow and AM school-term
  weekday costs only; the Gironde pilot remains six-period.
- Persisted graph split edges omit elevation profiles after climb and grade
  derivation; grid geometry and node sequences remain available.
- Completed car and bike grid stages discard batch `.parts` only after their
  final outputs are checkpoint-verified.
- National baseline and cap45 `_split` tables are removed after the completed
  cap45 layer snapshot validates; pilot split files remain for comparisons.
- Graph checkpoints now retain only graph and point outputs; the national car
  trunk consumes checkpointed baseline/cap45 area parts written before cleanup.
- A validated cap45 snapshot lets resumed graph/grid/trunk/connector stages
  reuse their outputs; cap45 is reused only after both durable trunk parts
  validate and split cleanup is confirmed.
- National atlas graph checks use the graph producer's complete persistent
  output set; a d90 post-cleanup smoke sequence is documented.
- Clean trunk-part fingerprints use surviving data, trunk-relevant settings,
  and an explicit part version. A stale cleaned part invalidates its graph and
  cap45 checkpoints and fails explicitly; the next runner invocation rebuilds.
- An isolated d90/d70 partial rehearsal now routes derived products and reports
  to a separate output root and keeps partial atlas/report coverage scoped.
  Synthetic tests pass; no real-data rehearsal has been run.
- The post-landgrid N2b run order and cleanup points are documented in
  `docs/data/step09_points_national.md`; the full run has not been started.

## Where the history is

This file holds the current state only. Search the history for your step; don't read it whole.

- `docs/progress/log_networks.md`: steps 6, 8, 9 and 10. Latest entries:
  - Step 10 W1: walk layer in the O-D engine (2026-12-17)
  - Steps 6 and 12 confirmed with the committed code (2026-12-16)
  - Steps 6-12: signed deltas for stored O-D costs (2026-12-16)
  - Step 6: all-edge features consume the fit baseline (2026-12-16)
  - Steps 6 and 10: pilot rebuild PowerShell and density (2026-12-16)
  - Steps 6, 9, 10 and 12: pilot rerun comparator (2026-12-16)
  - Steps 6, 9 and 10: ordered pilot rebuild script (2026-12-16)
  - Step 6: current-edge unfitted routing baseline (2026-12-16)
  - Steps 6 and 12: report-independent checkpoints; rebuild pending (2026-12-15)
  - Steps 6 and 12: car-cost rerun blocked by stale checkpoints (2026-12-15)
  - Step 10: pilot closed at the provisional 5-min default (2026-12-15)
  - Step 10 S10d: conditional fit, not calibration (2026-12-15)
  - Step 10 S10a: bike pilot completed (2026-12-14)
  - Step 10 S10a: signed bike energy-component storage repair (2026-12-14)
  - Step 10 S10a: upstream input filename and population repair (2026-12-14)
  - Step 9a G9e: combined checkpoint variant repair (2026-12-14)
  - Step 9a G9e: endpoint split roundoff repair (2026-12-14)
  - Step 9a G9e: bike transit split metadata repair (2026-12-14)
  - Step 9a T3: comparison input-path repair (2026-12-13)
  - Step 9a T3: combined car comparison (2026-12-13)
  - Step 9a T2: local bridge links (2026-12-13)
  - Step 9 G9d: pilot choice (2026-12-13)
  - Step 9 G9d: grid/full-network comparison (2026-12-11)
  - Step 9 G9c2: bike cutoff and report (2026-12-11)
  - Step 9 G9c: bike grid edges and report (2026-12-11)
  - Step 9 G9b2: grid-edge capacities and car report (2026-12-11)
  - Step 9 G9b1: grid-path CLI and checkpoints (2026-12-11)
  - Step 9 G9a5c: point-report comparisons (2026-12-11)
  - Step 9 G9a5b: report input audit (2026-12-11)
  - Step 9 G9a5a: one-way split repair (2026-12-11)
  - Step 9 G9a5a: split-edge graph build (2026-12-11)
  - Step 9 G9a5: split-node check (2026-12-11)
  - Step 9 G9a4: points placement and runtime (2026-12-11)
  - Step 9 G9a3: dwelling batch cursor repair (2026-12-10)
  - Step 9 G9a: foot candidate SCC (2026-12-10)
  - Step 12: AVATAR P2 test repair (2026-12-07)
  - Step 12: AVATAR station peak factors, P2 (2026-12-07)
  - Step 6: Group B speed regimes (2026-12-04)
  - Step 6: preserving sampled endpoints during contraction (2026-12-04)
  - Step 6: rebuilding a consistent no-fit baseline (2026-12-04)
  - Step 6: applying the free-flow speed fit (2026-12-04)
  - Step 6: repeatable fit-only checkpoint validation (2026-12-04)
  - Step 6: context-rule decision recorded (2026-12-04)
  - Step 6: all-edge radar fit features (2026-12-04)
  - Step 6: recorded-limit fit correction (2026-12-04)
  - Step 6: radar preference and free-flow speed fit (2026-12-04)
  - Step 6: radar segment matching (2026-12-04)
  - Step 6: measured speeds V1a–V1c (2026-12-04)
  - Step 6: measured-speed sources (2026-12-03)
  - Step 6b: standalone Géovélo comparison (2026-11-24)
  - Step 6b: elevation climb sensitivity (2026-11-24)
  - Step 6b: edge-cost groundwork (2026-11-21)
  - Step 6b: road classes (2026-11-21)
  - Step 6: OSM network pilot pipeline
- `docs/progress/log_time_budget.md`: steps 11 and 12, the Zahavi reports and the spec of the time model. Latest entries:
  - Spec: time per mode and the mobility model (2026-11-20)
  - Mode-cell report: CLI and synthetic integration (2026-11-20)
  - Mode-cell report: reference energy calculations (2026-11-20)
- `docs/progress/log_landgrid.md`: steps 3 and 4. Latest entries:
  - Step 4 report-independent jobs checkpoints (2026-12-15)
  - Step 5 S5e social and destination flags (2026-12-10)
  - Step 5 S5d nature destination cells (2026-12-10)
  - Step 5 S5c3 nature corrections and bounded profiling (2026-12-09)
  - Step 5 S5c land-mask build repair (2026-12-09)
  - Step 5 S5c nature polygon stages, real runs pending (2026-12-09)
  - Step 5 S5b services pilot (2026-12-08)
  - Step 4 public and AZ scoped checkpoint repair (2026-12-02)
  - Step 4 output aggregation groundwork, incomplete (2026-12-02)
  - Step 4 construction polygon groundwork, incomplete (2026-12-02)
  - Step 4 construction groundwork, incomplete (2026-12-02)
  - Step 4 agricultural commune scope repair (2026-12-02)
  - Step 4 agricultural key choice and allocation (2026-12-02)
  - Step 4 agricultural land build (2026-12-02)
  - Step 4 agricultural groundwork, incomplete (2026-12-02)
  - Step 4 public-key fallback (2026-12-02)
  - Step 4 public-key comparison and allocation (2026-12-02)
  - Step 4 public building levels (2026-12-02)
  - Step 4 public-site cells and market signatures (2026-12-02)
  - Step 4 public-site groundwork, incomplete (2026-12-02)
  - Step 4 market choice score snapshot (2026-12-02)
  - Step 4 market footprint and choice (2026-12-02)
  - Step 4 market premises and allocation (2026-12-02)
  - Step 4 J1 scoped totals and census classification repair (2026-12-02)
  - Step 4 J1 COG Excel header fix (2026-12-02)
  - Step 4 J1 employment controls (2026-12-02)
  - Step 4 Gironde OSM jobs inventory (2026-12-01)
  - Step 4 boundary command parameter fix (2026-12-01)
  - Step 4 OSM inventory boundary blocker (2026-12-01)
  - Step 4 three-pass OSM extraction (2026-12-01)
  - Step 4 OSM source selection fix (2026-11-30)
  - Step 4 jobs data pages (2026-11-30)
  - Step 3 method-choice exception (2026-11-30)
  - Step 3 regression covariate clipping (2026-11-30)
  - Step 3 small-count temporal growth (2026-11-30)
  - Step 3 temporal report vintage boundaries (2026-11-30)
  - Step 3 temporal growth-unit key fix (2026-11-30)
  - Step 3 natural-cell temporal allocation (2026-11-30)
  - Step 3 FF stage performance (2026-11-30)
  - Step 3 FF cell-commune growth units (2026-11-29)
  - Step 3 commune parsing and FF performance (2026-11-27)
  - Step 3 year-aware origins inputs (2026-11-27)
  - Step 3 stable-unit census growth factors (2026-11-27)
  - Step 3 temporal archive preparation (2026-11-27)
  - Step 3 chosen composition and within covariates (2026-11-27)
  - Step 3 verified separation and proportional guards (2026-11-27)
  - Step 3 stable within-cell line search (2026-11-27)
  - Step 3 within-cell convergence repair (2026-11-27)
  - Step 3 grouped cross-validation integration (2026-11-27)
  - Step 3 within-cell experiment groundwork (2026-11-27)
  - Step 3 validation checkpoint serialization (2026-11-26)
  - Step 3 experimental composition and age consistency (2026-11-26)
  - Step 3 Eurostat validation missing-data handling (2026-11-26)
  - Step 3 household downscaling and section 6.5 validation (2026-11-26)
- `docs/progress/decisions.md`: decisions taken while coding, all steps.

At the end of a task: one dated entry of at most 25 lines at the top of your area's log,
decisions in `decisions.md`, and the step row, assumptions and open points below.

## Steps (table of section 14.5)

| Step | Content | Status | Branch | Notes |
|---|---|---|---|---|
| — | Repository skeleton (`/bootstrap`) | done | `step/bootstrap-skeleton` | uv workspace, package layout, configuration validation; Ruff and 3 tests pass (pinned Python 3.12.15) |
| 0 | GTFS rebuilding test | merged | `step/gtfs-rebuild-test` | Notes moved to `docs/progress/log_networks.md` (Step 0: notes from the steps table) |
| 1 | `common`: config, grid cells, DuckDB I/O | merged | `step/common-foundations` | Config validation; cell ids/codes, nesting, neighbour stencil and tiles; Arrow/Parquet helpers; Ruff clean and 12 tests pass |
| 2 | `acquire`: manifest and downloaders | merged | `step/acquire` | Configured pilot source catalog; resumable, size-checked and checksum-verified HTTP downloads; Geofabrik MD5; restricted-file registration; API discovery helpers with per-source auth header/scheme; HTML-page detection; `verified` tracking; dry-run CLI. No real downloads run. Ruff clean; 40 tests pass. |
| 2a | Source URLs and national acquisition coverage | merged | `data/source-urls` | Both requested updates combined in one commit with user approval. 726 file/registration entries; direct INSEE/SDES/Géovélo/CARS/NUTS/Eurostat URLs; producer-only national GTFS inventory; 96 metropolitan BD ALTI archives; 26 neighbouring OSM extracts; anonymous Overture Parquet extraction with national box. Ruff clean; 61 tests pass. Metadata/HEAD requests only; no data files downloaded. |
| 2b | Source URL fixes: OSM size-only verification, TCL Lyon GTFS resource | merged | `data/source-urls` | Neighbouring OSM extracts verified by `Content-Length` instead of a nonexistent `.md5`; TCL Lyon's dropped/overridden GTFS resource now resolves to the current SYTRAL Mobilités feed with a Mobility Database fallback. Ruff clean; 67 tests pass. Dry run: 0 blocked entries (down from 27). |
| 2c | Audit of the remaining 12 excluded community GTFS resources | merged | `data/source-urls` | Checked, for each of the 12 datasets with a community-tagged excluded GTFS resource, whether that dataset keeps another producer GTFS resource; all 12 do (true duplicates), so none needed a TCL-Lyon-style override. Added a `discover_gtfs` safeguard that logs a warning if a community exclusion would ever leave a dataset with zero producer GTFS resources, so a future case is caught automatically. Ruff clean; 68 tests pass. |
| 2d | France OSM sizes, resilient acquisition batches and reruns | merged | `fix/osm-size` | France uses HEAD sizes without MD5 sidecars; OSM discovery refreshes all 28 extracts. Failed acquisitions no longer abort the batch; summary counts/reasons and exit 1 on failures. Recorded matching files skip network requests and preserve verification/date. Tests first; Ruff clean; 81 tests pass. |
| 2e | Acquisition robustness, own GTFS archives, offline feed checks, Filosofi 2019 | merged | `fix/acquire-robustness` | Per-file atomic manifest persistence; Windows replacement retries and short-lived readers; strict latest-own-archive fallback; offline GTFS inventory command; covered-resource exclusions; both Filosofi 2019 archives acquired. Tests first; Ruff clean; 108 tests pass. Offline check: 551 downloaded, 536 passing feeds, 47 expired, 15 invalid/unusable, 18 flex indicators; no files deleted. |
| 3 | `landgrid/origins` | merged | `step/landgrid-origins` | Proportional wins within tolerance of the best regression; otherwise the lower-error regression wins. Configured section 6.6 1 km aliases, FF stocks and derived ratios are implemented; run the 2021/2023 commands. Eurostat mapping is an approved exception pending a spec update. |
| 4 | `landgrid/jobs` | merged | `step/landgrid-jobs` | Gironde jobs 2021 and 2023 at 200 m and 1 km; national core-key comparison and one-time commune targets implemented, full national run pending (section 7.2) |
| 5 | `landgrid/services`, `nature`, `social`, `destinations` | merged | `step/landgrid-services` | Merged on 2026-12-10. Services (17 BPE groups), nature (forest from 0.5 ha, parks, sea beaches, rivers; cells crossed by edges), social and destination flags for 2021 and 2023 at 200 m and 1 km, all real runs done; reports `step05_services_pilot`, `step05_nature_pilot`, `step05_destinations_pilot`. J4fix (jobs polygon parts) rerun and checked. |
| 6 | `mobgrid/osm` | merged | `step/mobgrid-speed-fit` | 2021 pilot rebuilt and reviewed on 2026-12-16: confirmed with the committed code; differences are refit/storage rounding only. Reports committed; no pending runs. |
| 7 | `mobgrid/energy` | merged | `step/mobgrid-energy` | Merged as `a2a85fa`. Notes moved to `docs/progress/log_networks.md` (Step 7: notes from the steps table) |
| 8 | `mobgrid/graph` | merged | `step/mobgrid-osm` | Compact CSR, bounded heap/Dial searches and three products tested synthetically; pilot benchmark favours Dial for all modes |
| 9 | `mobgrid/layers/gridgraph.py` | merged | `step/mobgrid-gridgraph` | Merged as `a850d40`; 24 neighbours, all edges kept, no correction factor; 2700 s car edge cutoff. Pilot rebuild reviewed on 2026-12-16; reports include the 14 December transit points. |
| 9a | `mobgrid/layers/trunk.py` | merged | `step/mobgrid-trunk` | Trunk layer merged as `034812e` and brought forward before step 10 (decision 2026-12-13). T4 selected `block5` (+3.2% bias, 2.3% median error) over `own_cell` (+5.7%, 4.7%); G9e combined graph includes routing-only transit nodes. |
| 10 | `mobgrid/od` | merged | `step/mobgrid-od` | Pilot rebuilt and reviewed on 2026-12-16: bike O-D and density classes identical, car O-D differs by one 10 s storage unit. Provisional 5-minute dense parking retained. The 2-minute outputs in `data/results/od_sensitivity/parking_dense_2min/` predate this rebuild and were not rerun. Survey comparison and terminal-leg calibration wait for section 10.4. |
| 10a | Walk layer (8.2 a) | merged | `step/mobgrid-walk` | Walk pilot run and validated by the user (2026-12-16). Access/egress to stop areas, transfer footpaths and nearest stop classes move to the PT build. See `docs/progress/log_networks.md` (Step 10 W1). |
| 11 | `mobgrid/budget` | merged | `step/mobgrid-budget-entd2008` | Merged as `63703d4`, `faa7219` (ENTD 2008) and `e9fb340` (time budget), test repairs in `9a840e8`. Notes moved to `docs/progress/log_time_budget.md` (Step 11: notes from the tables); budget test repairs preserve deliberate labels, scope, roster-key and fixture changes; real EMP 2019 remains pilot. |
| 12 | `mobgrid/congestion` P4 | merged | `step/mobgrid-peak-factors` | Refit and apply with configured Duan smearing completed and reviewed on 2026-12-16: confirmed with the committed code. Reports committed; no pending runs. |
| N1 | National landgrid runner (part 1) | in progress | `step/national-landgrid` | Area public-site and inland nature-report failures fixed; both national median caches need rebuilding, with matching checkpoints reusable. Targeted d60/d85 2021 controls now pass after excluding all-null split-successor placeholders; the all-area refresh and dependent farm-land checks remain. National jobs key choice and unique EPCI-to-commune allocation remain in progress. See `docs/progress/log_landgrid.md`. |
| N2a | National road network and costs | in progress | `step/national-network` | National runner config accepts 01–95 and Corsican 2A/2B codes; remaining area stages preserve these string codes. New networks use a 20 km margin from the unchanged 50 km road clip; completed 50 km networks are reused. Road-edge workers use 8 GB with one 14 GB retry after explicit OOM. Isolated d03 comparison and peak-memory commands are ready, but real results remain pending; BD ALTI extraction still uses the 50 km setting. National fit, costs and checks remain pending. Commands: `docs/data/step06_speed_fit_national.md` and `docs/data/step12_avatar_peak_model_national.md`. |
| N2b | National accessibility atlas | in progress | `step/national-network` | Items 1–4 as previously recorded. Items 5–6 include checkpointed atlas/reporting, national cap45 assembly, and the fail-fast post-landgrid command sequence through walk/bike assembly. Durable trunk parts recover stale clean checkpoints by invalidating graph/cap45 markers. An isolated d90/d70 rehearsal is implemented and documented; national runs, SCC/island results, quantiles and rehearsal remain pending. Durations are marked measured, extrapolated or unknown in `docs/data/step09_points_national.md`. |

Status values: not started, in progress, review, merged.

## Data pages written (`/schema`)

- [EMP 2019 public tables](data/emp2019.md) (step 11)
- [ENTD 2008 public tables](data/entd2008.md) (step 11, section 9.9's 2008-2019 comparison)
- [Commune contours](data/commune_contours.md) (step 6)
- [BD ALTI 25 m elevation grids](data/bdalti.md) (step 6)
- [OSM directed edges, elevation and active costs](data/osm_edges.md) (step 6)
- [Radar-car measured speeds](data/dvvrce.md) (step 6)
- [AVATAR traffic counting points](data/avatar.md) (step 6)
- [Fichiers fonciers](data/fichiers_fonciers.md) (step 3)
- [Filosofi grids](data/filosofi.md) (step 3)
- [Eurostat census grid](data/eurostat_grid.md) (step 3)
- [Census dossier complet](data/census_dossier_complet.md) (step 3)
- [Census workplace employment](data/census_jobs.md) (step 4)
- [Overture places](data/overture_places.md) (step 4)
- [OSM jobs features](data/osm_jobs.md) (step 4)

## Known issues

- Graph `member_edge_rows` stores row positions into `edges.parquet`, which
  change when the file is rewritten in another row order. Use stable edge
  keys instead in a future change; no graph-format change in this closure.

## Assumptions to check

- 2026-12-18, N2b: network-stage memory limits inherit the existing runner
  default until per-stage peak memory is measured; see `config/resources_network.yaml`.

- 2026-12-17, step 10 W1: walk self pair = 104.3 m (0.5214 x 200 m,
  `walk_intra_cell_mean_distance_m`, TODO(confirm)) times the origin's median
  detour (network over straight distance to its reached 8 neighbours), time at
  v0 on the flat, energy at the flat rate, 74 kg. Origins with no reached
  neighbour use the pilot median detour and are listed in a warning. The
  stored walk O-D, curves and nearest use the real 74 kg reference mass.

- 2026-12-14, step 10 S10a: use one exact heap search per 1 km origin and
  period; the 2021 baseline pilot uses 12 job groups until section 10.2's
  “6 job sectors” is confirmed. Use the 17 service groups' configured
  equipment k plus two, recording cells until cumulative equipment reaches
  that limit; use the four nature classes with k=1. Transit nodes are routing
  only. Configure the requested 120-minute car and 60-minute bike cutoffs as
  `TODO(confirm)`; run car in free flow and AM school-term weekday.
- 2026-12-14, step 10 S10a: validate 50 origins per mode and period with seed
  2021. Report accessibility by G9d residents tertiles, summing complete
  one-minute bins below 15, 30 and 45 minutes; scale national estimates to
  544,000 cells. Bike completed at 13.992 ms/origin with 0.1 kJ energy units
  and no overflow; car completed at 130.868 ms/origin free flow and 72.624
  ms/origin in the AM peak. All searches hit the cutoff, product validation
  passed, and the aggregate report is committed.
- 2026-12-14, step 10 S10b: derive density classes locally from step 6's
  `activity_density_4km_log`, evaluated at 1 km representative points. Use
  thresholds 2,200/435/50 activities per km² (all `TODO(confirm)`); keep
  local classes only and never use commune density.
- 2026-12-14, step 10 S10b: model intra-cell trips with 521.4 m times the
  median detour of outgoing `adjacent` grid edges, median period speed, and
  two same-class terminal legs. Synthetic validation checks the self row,
  curves and nearest ranks. Real reruns and report remain pending.
- 2026-12-14, step 10 S10b: the first density product omitted graph cells;
  include all graph points at their coordinates. For the one pilot car origin
  with only zero-length adjacent links, use adjacent edges from its zero-cost
  connected neighbours with an explicit warning. The density product was rebuilt.
- 2026-12-14, step 10 S10b: the rebuilt density and both mode runs completed,
  but validation found nearest pruning before self-trip correction. Apply the
  intra-cell costs at settlement and regenerate both modes before validating.
- 2026-12-15, step 10 S10c: use school-term AM/interpeak/PM departure windows
  from AVATAR; `REG_ORI` exposes survey scope for Nouvelle-Aquitaine and
  France excluding Île-de-France. Commune density is survey-only; the model
  remains stratified by its local density class.
- 2026-12-15, step 10 S10c: report weighted survey P25/median/P75 against
  unweighted and residents × jobs model summaries by distance band and period.
  Show free flow beside interpeak; means complement rounded medians. Survey
  commune classes and model local classes are shown side by side for
  orientation only; commune categories never enter model calculations.
- 2026-12-15, step 10 S10d: use the provisional 5-minute dense parking
  default; keep the conditional 2-minute fit as a sensitivity. Defer EMP
  comparison and terminal-leg calibration until simulated chosen trips from
  the section 10.4 mobility model are available. Commune classes remain survey-only.
- 2026-12-13, step 9a T3: use exact full-car searches (motorways included) as
  reference against the combined graph and a local-grid control. Reuse the
  600 G9d origins, search to 3600 s in free flow and the school-term AM period,
  and leave the graph-build default unchanged. The user reports 836 connectors,
  307 bridges, 99.4% cell and 95.9% trunk-node SCC coverage, and 13 unlinked
  boundary nodes; retain those nodes as diagnostics. T3 reports 5.7% free-flow
  bias for combined-car pairs.
- 2026-12-14, step 9a T4/G9e: configure `block5` by default and retain
  `own_cell`; T4 reports +3.2% bias and 2.3% median error for block5 versus
  +5.7% and 4.7% for own_cell. Add 1 km `transit` points to empty cells crossed
  by candidate roads; settle them for routing only, never as step 10 origins
  or destinations. `block5_transit` reuses the stored block5 sample/reference.
- 2026-12-13, step 9 G9d: keep 24 neighbours and all stray edges; defer the
  correction factor until the trunk layer is assessed. The pilot car reference
  used local roads only. Current edge checkpoints include the whole config
  and source file identities, so future rebuilds must refresh after changes.
- 2026-12-13, step 9a T1: the trunk layer is the exact complement of
  `car_local`; directed links retain summed car costs and six AVATAR periods.
  Provisional capacity per lane (rural/urban, vehicles/hour; `TODO(confirm)`):
  motorway 2000/1800, motorway_link 1500/1200, motorroad trunk/primary
  1900/1700, and trunk_link 1400/1200. Confirm against section 12 before
  calibration. The real pilot link build and aggregate report remain to run.
- 2026-12-11, step 9 G9c: use the 24-neighbour 5 × 5 bike block and the
  configured 2400 s cutoff. The full 900 s run took 160.343 s and left
  222,490 pairs unreached; the 2400 s build left 6,696 pairs unreached.
- 2026-12-11, step 9 G9b2: provisional capacity per lane (rural/urban,
  vehicles per hour; all `TODO(confirm)`): trunk 1800/1000; primary 1600/900;
  secondary 1400/800; tertiary 1200/700; unclassified and road 900/600;
  residential 600/400; living_street 300/300; service and track 300/300.
  `capacity_scale` is 1.0 per group (`TODO(confirm)`), calibrated in step 12.
  Classes without a configured per-lane capacity and empty shared-node paths
  have null bottleneck capacity; cross-boundary pairs are omitted from the
  Gironde/halo report.
- 2026-12-11, step 9 G9a5c: both nature states use the 2021 pilot point files;
  boundary-sample reachability is an approximation, not an intersection test.
- 2026-12-11, step 9 G9a5: the G9a4 full pilot points run completed, but
  Gironde-only candidate counts, weak-versus-strong foot differences,
  and premise reconciliation remain unverified. The user reports a successful
  point-enabled graph rebuild and membership check.
- 2026-12-10, step 5 S5e: input ID nesting is validated at both resolutions,
  but IDs without coordinates cannot independently prove absolute CRS. Some
  jobs and population cells have centres outside Gironde; coverage beyond
  the pilot's Gironde-scoped sources is incomplete.
- 2026-12-10, step 5 S5d: a 5 km forest window passed; actual halo
  preparation exceeded 120 s and was stopped. Full-state performance and
  both-state destination/population reports remain unverified.
- 2026-12-10, step 4 J4fix: capture existing AZ and farm products before the
  ordered rebuild in `docs/data/osm_jobs.md`; refitted rates, errors, Gironde
  areas and cell-movement shares remain pending the user's runs.
- 2026-12-09, step 5 S5c3: vertex-based selection can miss polygons crossing
  the bounding box without an inside vertex. Coastline proximity is a proxy;
  review named Gironde beaches over 500 m after rebuilding both snapshots.
  The ten-minute full-state build target remains unverified.
- 2026-12-08, step 5 S5b: assign origin cells to communes by their 200 m
  cell centre in the 2026 contours; boundary cells can overlap communes.
  Final-point area counts reconcile against the checker scopes. Run both
  services commands to obtain pilot counts, placement methods and runtimes.
  S5d counts cell-level Gironde membership by cell centroid.
- 2026-12-08, step 5 S5a: BPE 2025 is a 2025-01-01 snapshot used as the
  specified 2023 proxy. No code crosswalk was found for the selected groups.
  The point-in-commune output was produced once; its refresh exceeded two
  minutes, so rerun `python -m docs.data.bpe_check --commune-only` locally if
  needed. Section 7.3's blanket sub-100 m claim needs review against the
  recorded precision classes.
- 2026-12-16, steps 6 and 12: full pilot rebuild reviewed and confirmed with
  the committed code, including Duan smearing. The comparator's "changed"
  verdict reflects refit/storage rounding; no further rerun is pending.
- 2026-12-04, step 6: the two Group B regimes and no-borrowing fallback
  are an approved exception pending a section 8.1 update. Pilot coefficients,
  held-out errors, speeds and OSRM-sample changes were rebuilt and reviewed
  on 2026-12-16; reports now describe the committed fit.
- 2026-12-04, step 6: edge predictors retain the fit's group, dual-carriageway,
  absolute-grade and centroid definitions; the 2021 all-edge pilot build and
  matched-edge comparison are complete.
- 2026-12-04, step 6: Group C radar matches are diagnostic only; its configured
  speeds remain until the section 12 survey calibration. The corrected A/B
  fit and held-out model-limit errors are in the refreshed pilot report.
- 2026-12-04, step 6: retain the configured car-speed defaults; the radar
  report contains only 0.02 km of untagged urban trunk. Weekday peak exclusions
  07:00–09:30 and 16:30–19:00 remain provisional (`TODO(confirm)`). The
  dual-carriageway detector's 50 m radius also remains provisional.
- 2026-12-04, step 6: compare all three context rules against tagged edges and
  untagged radar limits in `docs/data/step06_radar_speeds.md`. Intersection
  density is selected and implemented as an exception to section 8.1. The
  2021 A/B fit is wired into the cost stage with training-range clipping and
  unchanged control delays; the real pilot cost rebuild and
  `docs/data/step06_speed_fit.md` aggregate comparison are complete.
  The before-fit comparison uses separately checkpointed no-fit costs and
  routes on the current network/context, not the older joined costs/graph.
  Both graph contractions retain every sample endpoint. Synthetic CLI/resume
  and a small real fitted comparison pass; the full pilot was confirmed
  with the committed code on 2026-12-16.
- 2026-12-04, step 6 AVATAR: speed availability is a one-hour corrected-data
  snapshot, not an exhaustive capability or history inventory. Operator
  licences and raw-data access require confirmation; predicted values are
  not direct observations. See `docs/data/avatar.md`.
- 2026-12-07, step 12 AVATAR P2: implementation and synthetic CLI validation
  are complete; pilot period inputs, model and apply were rebuilt and reviewed
  on 2026-12-16. Reference (b) remains the provisional default (section 12).
- 2026-12-07, step 12 AVATAR P3c: period handling, weekday model filtering,
  inbound edge bearings, Spearman ranks, sparse categorical levels,
  coefficient reporting, OOF residuals, transfer selection and checkpoint
  fingerprints are repaired. The real P3 pilot model completed in 82.903 s;
  21 focused AVATAR factor tests and Ruff pass.
- 2026-12-03, step 6 DVVRCE: positions are assumed WGS84; confirm the source
  CRS. Exact outside-France shares await the user-run boundary checks in the
  data page. Nearest-edge matches are descriptive, not verified road joins.
- 2026-12-03, step 6: source metadata was checked, not the datasets; the
  AVATAR catalogue does not specify a licence. Radar measurements include the
  equipment's technical margin and cover only part of interurban roads.
- 2026-12-03, step 4 J6b: the final output command checks current allocation
  checkpoints/choice provenance, EPCI-by-group controls and nested grid totals.
  Its validation covers selected commune totals, independent NA5 controls and
  all-premises/individuals all-jobs benchmarks. No production outputs were run;
  run both years after refreshing the stale public/AZ inputs and allocations.
- 2026-12-02, step 4 allocations: both attributed market products were written
  in the user's run. Public and both farm sources failed legacy signatures.
  Stage-scoped signatures are implemented; no legacy checkpoints are certified
  or migrated. Rebuild sources, comparisons and choices, then all six products
  using the ordered commands in `docs/data/osm_jobs.md`. The choice commands
  report changes from OZ all premises, PZ/QA osm_ff, QB individuals and AZ
  fitted_land_individuals; new choices have not yet been run. The four all-jobs
  benchmarks need definition.
- 2026-12-02, step 4 J5c: score all three FZ construction variants at full
  precision and choose among them with existing FZ candidates, without
  changing other group entries. A selected fitted key is refit on all EPCIs
  before the J5c fallback is applied. Synthetic tests pass, but annual score
  refresh exceeded the 118-second cap; rerun both comparisons before choice.
  `--ignore-choice` leaves market outputs and the choice file unchanged.
- 2026-12-02, step 4 J4c: approved section 7.2 exception pending a spec
  update. Compare the five land types in hectares plus J2 commune-split
  individuals, using leave-one-EPCI-out fits; if selected, allocate with the
  all-EPCI fit. J4b baseline means: residents D 34.4%, fitted land 35.8%,
  equal land 37.7%. The updated comparisons and choice are not yet run.
- 2026-12-02, step 4: AZ comparison now filters older farm-land products to
  selected EPCI membership and reports excluded rows. Future builds clip
  only members; no land rebuild is required. Rerun the five AZ commands.
- 2026-12-02, step 4: the three horticulture source tags form one type and
  share one fitted weight. Report their separate pre-merge areas. The
  annual farm-land build now writes restricted cell-commune areas and
  aggregate departmental reports. AZ comparisons and allocation await user runs.
- 2026-12-02, step 4: agricultural land keys are an approved section 7.2
  exception. Each annual fitted key is cross-validated by EPCI and refitted
  on all EPCI if chosen. Farmyard/building overlaps may be counted twice.
- 2026-12-02, step 4: public key fallbacks are an approved section 7.1/7.2
  exception pending a spec update. A bounded key check found both years have
  public or all-premises keys for positive controls; the individuals benchmark
  and complete comparison reports await the user runs.
- 2026-12-02, step 4: public levels lists/ranges use their mean, `R+n` uses
  n + 1, and invalid or out-of-range values use one footprint. Both annual
  public-site and FF source checkpoints were current at the bounded check.
- 2026-12-02, step 4: public-site builds use a type/group/all departmental
  footprint median hierarchy. A needed incomplete-department OSM clip fails;
  the check assumes the extract matches current pilot settings. Inspect both
  user-run summaries and reports before public-key comparisons and choice.
- 2026-12-02, step 4: both market comparisons, the two-year choice and both
  allocations completed in the user's run. J5 will revisit FZ, and section
  7.2 exceptions remain pending a spec update.
- 2026-12-02, step 4: market population splits use FF main-residence shares
  and 2026 cell-centre fallback where needed; real fallback counts, EPCI
  conservation and D reports await review.
- 2026-12-02, step 4 J3: comparison keys distribute premises without
  `cconac` using `typeact` premise-count shares, using the EPCI at 30+ source
  premises and otherwise the full department. The separate vacancy-excluded
  variant uses the agreed combined-owner rule. Synthetic validation passed;
  real D reports and the rebuilt two-year key choice await review.
- 2026-12-02, step 4 J1: NA5 estimates are independent and may differ by
  source rounding; differences are reported, not rescaled. Both full-scope
  builds conserve totals and match the rounded Gironde references: 2021
  728,882.5843 scoped jobs and -0.000525 department-reference difference;
  2023 763,295.8236 scoped jobs and -0.00445 difference. Neither difference
  exceeds its configured tolerance; no selected pilot commune is unmapped.
- 2026-12-01, step 4: item A extracts OSM candidates for the 2026 EPCIs
  containing département 33 plus the configured halo. Both pilot extracts and
  the Gironde inventory are complete. Geometric footprint matches do not
  resolve establishments or guarantee all buildings are mapped.
- 2026-11-30, step 4: FF activity aggregation is provisional by division
  prefix; numeric-only `cconac` values do not match Cerema's documented NAF
  subclass format. Combined `catpro2` codes now use any-code public membership.
- 2026-11-30, step 3: the method-choice rule is an approved section 6.3
  step 4 exception pending a spec update; review rebuilt cross-validation choices.
- 2026-11-30, step 3: section 6.6 1 km outputs sum current 200 m numeric origin
  measures through the configured source/output aliases, add vintage-matched
  FF dwelling stocks, then derive household size and mean SNV income. In 2021,
  `residential_change` is Eurostat `CHG_IN + CHG_OUT`,
  `residential_change_abroad` is `CHG_OUT`, and `eurostat_population` is `T`;
  null/negative values remain missing and affected cells are counted. These
  Eurostat fields are absent in 2023; `active`, cars, `imputed` and
  `natural_cell_id` are absent from 1 km outputs. Zero-denominator ratios are
  null. The Eurostat mapping is an approved exception pending a spec update.
- 2026-11-30, step 3: training-range clipping is an approved section 6.3
  step 4 exception pending a spec update; review clipped-cell counts after
  rebuilding the compositions.
- 2026-11-30, step 3: département-first growth for counts below the configured
  threshold is an approved section-6.3 exception pending a spec update after
  the rebuild and temporal test. The census comparison uses located 2022 FF
  residence shares; review missing shares and affected-unit populations.
- 2026-11-29, step 3: FF vintage-year COG is assumed unless available-partition
  coverage triggers the configured previous-year fallback; real counts await builds.
- 2026-11-30, step 3: temporal variant a uses geometric census growth from
  2015–2021 projected over two years; variant b uses 2021–2022 FF main-
  residence growth. Both real builds completed after the allocation-scope fix.
  The section-6.3 step-7 exception still needs comparison and specification
  follow-up.
- 2026-11-30, step 3: the temporal report compares the configured growth
  variant's commune and natural allocations with direct 2021 using 2021
  natural boundaries. Whole 2021 natural cells without complete 2019-based
  natural predictions are excluded and counted. Missing commune predictions
  without target FF are zero-filled; full-scope diagnostics are identified
  separately. Real report rerun remains pending.
- 2026-11-30, step 3: temporal variant a uses census growth by default
  (`growth_2023: census`). Natural-cell margins are grown by commune factors
  weighted with base-vintage FF main residences, then split with the direct
  builder; commune allocation remains selectable. Distinct original communes
  in a cell may share a growth unit; their residence counts are summed.
  Both builds completed; the report needs rerunning.
- 2026-11-30, step 3: the 2021-to-2023 temporal command uses direct 2021/2023
  census measures aggregated by the configured stable COG units. Individuals
  use the 2023 main-residence population selector matching `P21_PMEN`, not
  total-population `POP`. Growth diagnostics are scoped to run-cell units;
  national counts and per-variable census/grid growth are reported separately.
  2021 FF cell-commune residences weight natural-cell growth and 2024 FF cells
  split the product. Synthetic acceptance passed; the real build remains pending.
- 2026-11-27, step 3: within-cell Poisson is an experimental exception to
  section 6.3 pending cross-validation; existing FF cleaning is unchanged.
- 2026-11-27, step 3: `dnbniv` uses the 80 plausibility bound; `dniv` is not
  used. The section 6.3 wording awaits correction.
- 2026-11-26, step 3: experimental regressions use household-weighted
  natural-cell means for standardisation and missing-covariate imputation;
  linearly dependent predictors are omitted. Cross-validation reports
  household-weighted natural-cell mean absolute errors.
- 2026-11-26, step 3: use the section 6.3 adopted hybrid for 2021/2022;
  2024 remains `own`. Fully contained natural cells are defined against the
  dissolved 2021 commune contours in EPSG:3035.
- 2026-11-26, step 3: test the broader second-home/occasional-dwelling
  category as second homes plus disjoint non-vacant dwellings whose `ccthp`
  is neither `P` nor `L`; report both including- and excluding-null variants.
- 2026-11-26, step 3: validation density classes use Eurostat 2021 `T` divided
  by positive `LAND_SURFACE`, or 1 km² otherwise. Unmatched and unavailable
  populations have separate classes; median relative errors omit zero-reference
  cells, while the within-tolerance share accepts only exact zero predictions.
- 2026-11-25, step 3: verified 2023 census selectors are configured in
  `config/origins.yaml`. For department 33, three housing totals differ from
  2021 by at most 3.39%; second homes differ by +6.35%, which remains an
  interpretation point for the real FF comparison.
- 2026-11-25, step 3: follow specification sections 6.2-6.3 for `X`/`Y` in
  EPSG:3035 and the vintage-specific occupied-stock fields. `ban_geom` EWKB
  carries SRID 2154. `loghvac = 't'` and `ccthp = 'V'` agree in the
  department-33 dwelling partition. Exact outside-bbox share remains open
  because the full local commune-geometry scan exceeded one minute.
  Departmental Filosofi totals use the official 200 m `lcog_geo`
  commune-intersection list; natural-cell straddlers remain a lower bound,
  and the Eurostat join is limited to linked 1 km ids.
- 2026-11-24, step 6 OSRM: fit uses unrounded arc cruising seconds and
  directional control counts, but reported paths use Dial rounding. Standard
  errors and correlations are linearized and approximate at active bounds;
  unsupported or imprecise parameters are fixed at provisional values. The
  deployed OSRM car profile is unverified; its fit is exploratory, not a speed
  reference.
- 2026-11-24, step 6b: Géovélo amenagement values map to the four OSM bike
  families in `config/network.yaml`; null-mapped and unknown non-empty values
  are excluded and counted. Generic cycleway lanes count on both sides;
  designated cycleways and designated paths count once, while other car-free
  paths open to bikes are reported separately. Same-family matching uses
  length-weighted samples no farther apart than 5 m and a 15 m nearest-line
  limit. Géovélo is built from OSM, so this checks classification, not OSM
  completeness.
- 2026-11-24, step 6b: elevation sensitivity assigns each directed car edge
  to the 10 km EPSG:3035 tile containing its endpoint midpoint; tile ids are
  `floor(northing / 10000) * 100000 + floor(easting / 10000)`. Climb rates
  divide by complete directed car-edge length only. This is report grouping,
  not a change to stored profiles.
- 2026-11-23, step 6b: the 50 m elevation smoothing window in
  `config/network.yaml` is provisional (`TODO(confirm)`); review pilot
  directed-climb totals before adopting it nationally.
- 2026-10-19, step 7, the headway random-arrivals/planned-arrival regime
  boundary (section 9.4: "headways up to about 10-12 min") is set to its
  upper end, 12 min, in `config/energy.yaml`
  `waiting.headway_regime_threshold_min`, since the spec gives a range
  rather than a single value.
- 2026-11-21, step 6b: provisional car-speed values in
  `config/network.yaml` (`TODO(confirm)`): context defaults are 50 km/h
  urban, 80 km/h rural, 30 km/h zone30 and 130 km/h motorway, with class
  overrides for trunk/primary roads; all realism factors are 1.0 until R4.
  Untagged context uses undirected car-road length on a 50 m grid within a
  500 m cell-centred disc and a fitted length-weighted urban/rural separator
  (1 km fallback). Grid resolution is provisional (`TODO(confirm)`). Control
  delays are 15 s per signal, 5 s per stop, 2 s per give-way,
  3 s per mini-roundabout, 0 s per unsignalled crossing and 2 s at
  to-nodes of degree 3+, with
  30/50/80/110 km/h speed-limit bucket bounds. Confirm defaults, class
  overrides, factors, density rule, delays and buckets against the pilot/R4.
- 2026-11-23, step 6b: provisional bike infrastructure caps, stop
  probabilities, signal timing and surface fallbacks are configured with
  `TODO(confirm)` markers in `config/network.yaml` and `config/energy.yaml`.
  Confirm them against observed speeds, junctions and mapped surfaces before
  interpreting costs as calibrated.
- 2026-10-09, bootstrap, the initial base configuration contains the EPSG:3035 coordinate system and 200 m/1 km resolutions; `config/base.yaml`.
- 2026-10-12, step 0, a pattern's expected outcome defaults to "kept" at
  both state dates unless it is one of section 5.6's listed known
  changes; this lets the calibration score every bus/tram/metro route of
  the test networks, not just the handful of explicitly named cases.
- 2026-10-13, step 0, routes not listed as labelled known cases in each test
  area are presumed unchanged for false-change scoring. This is not ground
  truth and is reported separately from known-case precision/recall/F1.
- 2026-10-16, step 0 NAQ-11-style prefix-family reclassification (bus
  express H -> H1/H2), a same-prefix match pool (code length diff <= 2)
  that the generic stop-hint disambiguation cannot narrow at all is now
  `exact` rather than `ambiguous`, since every real case so far is one
  circular/directional service's own numbered variants, not two different
  lines. `TODO(confirm)`: a coincidental same-prefix match between two
  genuinely unrelated lines would misfire the same way and auto-apply
  without review; not observed in any of today's mapped data, but worth
  checking if a future network's mapped candidates look wrong.

## Open points from the spec

Each item stays open until a value is decided; the value goes into `config/`.

- [ ] Step 10 S10a: confirm the 12 job groups versus section 10.2's “6 job
  sectors”; confirm the provisional 120-minute car and 60-minute bike cutoffs.
  The 2021 Gironde `baseline` bike and both car periods ran; product validation
  passed and the pilot report is committed.
- [ ] Step 10 S10b: confirm the local density thresholds in
  `config/energy.yaml`; 2,200 and 435 are the activity-scaled Eurostat
  references, while 50 is provisional. The car access split and
  class-to-Shoup parking mapping also remain `TODO(confirm)` pending the
  section 9.9 table. Density classes, terminal legs, path-dependent car energy
  and intra-cell products are implemented; regenerate bike and both car
  periods after the nearest-ranking repair, validate, and generate the
  expanded report locally.
- [ ] Step 10 S10c: verify the corrected EMP 2019 comparison report and figure.
  The existing report includes AM, interpeak and PM comparisons and is committed.
  Product validation status has not been reported.
- [ ] Step 10 S10d: confirm the provisional 5-minute dense parking after
  section 10.4, using simulated chosen trips. The existing user-run pilot
  report and a sampled O-D pair indicate 2-minute parking; 5-minute output
  provenance is unverified. No rerun was requested or performed.
- [x] Step 9 G9d: run car and bike edge builds and comparison, and record
  the pilot's 24-neighbour keep-all choice.
- [ ] Step 9a T1: run trunk links and the Gironde/halo report; confirm the
  provisional trunk capacity-per-lane values in `config/network.yaml`.
- [x] Step 9a T2: user ran connectors, combined graph and trunk report; 13
  boundary nodes remain without a link.
- [x] Step 9a T3: user ran the full-car comparison and generated
  `docs/data/step09_combined_comparison_pilot.md`; combined-car free-flow bias
  was 5.7%.
- [x] Step 9a G9e: graph/points, car and bike grids, connectors, combined graph
  and comparisons rebuilt and reviewed on 2026-12-16; reports include the
  14 December transit points.
- [ ] Step 5: run S5d for both states and regenerate the destination report;
  verify the full-halo runtime and population checks.
- [x] Step 6: implement the selected intersection-density context rule,
  preserve tagged contexts and road-density selection, and update dependent
  car-cost checkpoint signatures.
- [x] Step 6: refresh 2021 urban/context feature columns from rebuilt car costs,
  update dependent signatures, refit A/B and inspect the side-by-side report.
- [x] Step 6: repair fit-only reuse after the context-refresh checkpoint migration;
  matching fingerprints now exclude report-only edits. All three existing
  measurement checkpoints validate; resume the interrupted fit with
  `python -m mobgrid.osm.radar_speeds --state 2021 --fit-only`.
- [x] Step 6: run `python -m mobgrid.osm.speed_features --state 2021` and
  inspect its summary and matched-edge comparison.
- [ ] Step 6: review the refreshed matching report and free-flow fit; confirm
  peak periods and the dual-carriageway radius. AVATAR reuse is confirmed
  (Cerema, 7 December 2026); raw operator data are not public. Establish full
  station-by-station speed-history starts if AVATAR data are considered.
- [ ] Step 6: run the DVVRCE France-boundary checks in `docs/data/dvvrce.md`;
  record exact outside shares and confirm the position CRS.
- [ ] Step 4: rerun both FZ construction comparisons, review their restricted
  reports, rebuild the FZ-only two-year choice and allocate both market years.
  The 2021 score refresh exceeded the 118-second cap; 2023 was not run.
- [ ] Step 4: run both AZ comparisons, choice and allocations; inspect reports.
  Establish the largest forest/coast EPCI from an independent spatial source.
- [ ] Step 4: run both public comparisons and the two-year choice; inspect
  fallback jobs and commune validation before allocating both years.
- [ ] Step 4: rebuild legacy public and farm sources for both years, refresh
  public/AZ comparisons and choices, inspect changed/unchanged choice entries,
  then rebuild all six allocations and run both final output/validation
  commands; inspect their aggregate reports.
- [ ] Step 4: validate FF numeric-only activity codes and the NAF-to-NA5
  crosswalk, and decide treatment of zero surfaces.
- [ ] Step 4: locate the cited Overture-to-NACE mapping; none is in the
  repository. Apply the 2021-to-2026 commune passage before EPCI joins.
- [x] Step 4: prepare the Gironde boundary and compile the inventory from
  both OSM pilot outputs, including public-building `building:levels` coverage.
- [ ] Step 4: substantially accelerate OSM geometry assembly before a national
  run; the 2022 pilot spent about 1 h 47 min in this stage.
- [ ] Step 3: rebuild both compositions, the 2023 grid and both variant-a
  allocations, then rerun `python -m landgrid.origins.temporal report --variant a`;
  review growth fallbacks and both allocations against the 2021 reference.
- [x] Step 3: integrate within-cell fitting, grouped cross-validation,
  dispersion and zero-offset reporting, per-variable choice-file handling and
  aggregate cross-validation reporting.
- [x] Step 3: apply per-variable choices to the final composition product;
  keep the proportional output as the benchmark.
- [ ] Step 3: run the grouped 2021 cross-validation command and review its
  interim-only method choices and diagnostics. Actual `ind_inc` separation is
  resolved by configured proportional individual weights; all five folds passed
  separate capped checks. The full command was not run; old checkpoints are
  invalidated by the changed fitting rules.
- [ ] Step 3, sections 6.3 and 6.5: rebuild FF cell-commune outputs and inspect
  COG coverage; rebuild the 2021 composition against current `ff_cells_2022`,
  then run the 2021-to-2023 temporal command and review totals, fallbacks, age
  reconciliation and comparison report. The synthetic command passes; the
  real product and 1 km output were not run.
- [ ] Step 3, section 6.5: run the documented aggregate validation on the
  restricted pilot inputs and review composition/IPF failures and performance;
  no real-data build or report was run during coding.
- [ ] Step 6 OSRM: rerun the report with calibration disabled. Select a
  suitable reference before interpreting car holdout performance, parameter
  uncertainty or proposed values; the OSRM fit stalled. Foot strata unfilled after
  the configured attempt limit are reported, not proven empty. Calibration
  counts and excludes pairs outside the provisional or fitted Dial cutoff.
  Check unreachable and over-25 m snapping exclusions in the report.
- [ ] Step 8: rebuild version 2 graphs on the 2021 pilot and inspect per-mode
  counts, memory and timings; compare car memory with the prior 248 MiB for
  976k arcs. The pilot was not run during coding.
- [ ] Step 8: rerun the corrected million-settled-node synthetic
  microbenchmark; the 1,000-origin pilot benchmark favours Dial in all modes.
- [ ] Step 6b: validate the provisional 50 m elevation smoothing window
  against the pilot's before/after climb report.
- [ ] Step 6b: run the elevation sensitivity report, select the flat and
  hilly reference tile lists, then rerun with `--flat-tiles` and
  `--hilly-tiles` to compare their climb rates.
- [ ] Step 6b: rerun the pilot extraction, edge build and elevation; inspect
  treated structure lengths, climb changes and clipped-edge diagnostics.
- [ ] Step 6b: measure segment-shared elevation performance on the pilot;
  Monaco regression uses synthetic elevations rather than BD ALTI samples.
- [ ] Step 6b: measure 50 m grid car-density performance and verify fitted
  tagged-edge agreement near 88% on the pilot. Monaco lacks rural labels.
- [ ] Step 6b: run the unified cost stage on the pilot and inspect its step 6
  elevation, speed and urban-length diagnostics.
- [ ] Step 6b: verify the approved surface-adjusted power rule eliminates
  zero-speed bike segments in the pilot report; inspect any remaining errors.
- [ ] Step 6b: inspect raw-elevation stair speeds and active-cost timing
  breakdown on the pilot and verify optimized walk/bike costs are under 60 s;
  this change has not been run on the pilot.
- [ ] Step 6: investigate the observed assign-segments timing regression
  (498 s versus 150 s); the forced-rebuild change did not alter its SQL.
- [ ] Step 6: verify the version 7 pilot edge-build time is under five minutes.
  DuckDB memory limit and threads are not exposed by the loaded base, pilot or
  network configs; the existing connection setup remains in use.
- [ ] Step 6b (section 8.4): validate car class/context defaults and
  overrides, realism factors, urban-density radius/fallback/fitting rule,
  control and junction delays, and speed-limit buckets; provisional values
  are marked `TODO(confirm)` in `config/network.yaml`.
- [ ] Step 6b (sections 8.3 and 9.7): confirm the provisional bike class
  and highway speed caps, grade grid and tolerances in `config/network.yaml`.
  Active-mode cost functions now use these plus the user-supplied provisional
  stop probabilities and surface fallbacks; all remain unconfirmed.
- [ ] Step 6b (section 8.1): rerun the standalone department-only Géovélo
  report and confirm the point matcher completes under 60 s; inspect the
  updated lengths and matching shares. Do not run the pilot during coding.
- [ ] Step 6b: user rerun of BD ALTI unpack after the Windows path-length
  fix; move aside old nested/stale department outputs first. Real archive
  extraction was not run during validation; no new parameter assumptions.
- [x] Sections 9.9 and 10.4: Saturday and Sunday get their own f_m, in a
  later version (decision of 20 November 2026).
- [ ] Section 9.12: car passengers, train and bike are not shown stable;
  whether they keep a fixed f_m.
- [x] Section 10.4: multimodal patterns split by their main combinations,
  in a later version (decision of 20 November 2026).
- [ ] Section 10.4: driving licence, PT pass and bike per cell.
- [x] Section 10.4: household type per cell comes from the synthetic
  population (decision of 20 November 2026).
- [ ] Section 6.1: method of the synthetic population.
- [x] Section 10.4: accessibility variables: time to the 1st, 2nd and 3rd
  nearest opportunities, or opportunities within 15, 30 and 45 min, per
  mode and opportunity type (decision of 20 November 2026).
- [ ] Section 10.4: estimation sources of the accessibility terms (EMC²,
  MOBPRO, EMP 2019 through CASD), combined with the national person and
  household terms (to be tested).
- [x] Section 10.4: multinomial logit, nested only if the tests call for it
  (decision of 20 November 2026).
- [ ] Section 10.4: purposes out of a mode's reach in the required time
  (to be tested).
- [x] Section 10.4: time is the ranking key (decision of 20 November 2026).
- [ ] Section 10.4: calibration of rho_m (EMC², or categories in EMP 2019;
  to be tested).
- [x] Section 10.4: allocated time shorter than the nearest destinations:
  the nearest are kept and the excess reported (decision of 20 November 2026).
- [x] Section 10.4: the extended radiation parameter is calibrated on
  MOBPRO with the time tilt in place, iterating (decision of 20 November 2026).
- [ ] Section 10.4: delta_m as a yearly trend or only as a sensitivity
  (to be tested).
- [x] Section 10.4: travel outside the reference scope is added at its
  observed level per population category, unchanged across scenarios
  (decision of 20 November 2026).
- [x] Section 9.9: income variables settled by the step 12 income report
  (ENTD 2008 bracket midpoint per consumption unit; EMP 2019 imputed decile).
- [x] No microdata for the 1994 survey: the per-mode constant cannot be
  tested before 2008 (sections 10.4 and 15).

- [x] Step 11/12 (section 9.9): the described-day chain uses all `K_DEPLOC`
  rows, including non-local rows, without joining voyage trips (decision
  of 6 November 2026).
- [x] Step 11/12: voyage dates are not used to flag away days. The
  documented immobility reasons lack a comparable away-from-home category.
- [ ] Step 11/12: the ENTD local-mobility documentation does not establish
  systematic beyond-80-km coverage. Label `daytable` partial and suppress
  its cross-year ratio when wiring the reports.
- [ ] Step 7 (`mobgrid/energy`): PT crush load per seat (LF_max) by
  vehicle type, `config/energy.yaml` `pt_ride.load_factor_max`
  [TO CONFIRM: against operators' vehicle data], section 9.5
- [ ] Step 7: bike force-balance power selection `k`, `P_max` and
  `v_max,desc`, `config/energy.yaml` `bike.power` (all still `null`); the
  spec gives no numeric value for these, only "calibrated on observed
  commuter speeds on gradients (Parkin & Rotheram 2010)", section 9.7.
  `P_0 = 34.8 W` is now confirmed (step 11, EMP 2019 re-estimation,
  third round) and no longer on this list. Needed before the
  graph/layers steps can assign real bike edge speeds from slope alone;
  the leg-level speed solver itself (`mobgrid.energy.bike.solve_bike_speed_m_per_s`)
  does not need them, since it takes power as an explicit argument.
- [x] Step 7: rejected household/apartment walk times are retained only under
  `config/energy.yaml` `car.walk_to_car.legacy`; S10b uses local density-class
  trip totals split equally between ends (section 9.6). Confirm the configured
  split against the section 9.9 table before treating it as final.
- [ ] Step 7: bike stop time parameters (deceleration, acceleration,
  signal cycle, red time), `config/energy.yaml` `bike.stops`
  [TO CONFIRM: not yet calibrated against observed junction/signal
  behaviour], section 9.7.
- [ ] Step 7: carpool passenger origin legs (walk to a meeting point,
  wait standing), `config/energy.yaml` `car.carpool_passenger`
  [TO CONFIRM: provisional, no survey or observed pickup pattern],
  section 9.6.
- [ ] Step 7: e-bike rider-effort reduction by assist level,
  `config/energy.yaml` `bike.ebike.effort_factor_by_level` (all `1.0`)
  [TO CONFIRM: not yet calibrated]; a hook for a future calibration
  against the Compendium's light/high-support MET values (section 9.7),
  which the model currently does not reproduce (see the `checks.py`
  COMPARE rows).
- [ ] Inhabited 200 m cells: about 2.3 million (section 4.5)
- [ ] EMC² surveys: access conditions (section 5.3)
- [ ] EMC² surveys: zoning and leg detail (section 5.4)
- [ ] Géovélo cycle infrastructure: a version for 2021 (sections 5.3 and 8.1)
- [x] Exact earliest Géovélo 2022 monthly vintage and direct resource URL: 2022-07-18, proxy for 2021
- [x] Filosofi 2021 imputed 200 m benchmark: published file URL configured
- [x] Overture places: release 2026-09-23.1 and national Parquet extraction configured
- [x] Archive Overture before approximately 2026-11-22; `data/raw/overture/2026-09-23.1/overture-places.parquet` exists
- [x] Step 0: TCL Lyon GTFS now resolves to the current SYTRAL Mobilités resource 81943 (producer URL + Mobility Database fallback); the deprecated 65812 resource is dropped
- [x] Step 0: verify liO/Rémi stops inside the 2026 Couserans-Pyrénées and Marche Occitane – Val d'Anglin EPCI polygons: Couserans-Pyrénées is covered (30 liO patterns); Marche Occitane has no liO/Rémi/SNCF stop inside its polygon
- [x] Neighbouring OSM extracts: Geofabrik publishes no `.md5` sidecar for dated regional files; verified by `Content-Length`-based size instead
- [x] France OSM extracts: same size-only verification for both vintages; section 5.3's dated-extract `.md5` claim is incorrect (user-approved override, 2026-10-09); already corrected in spec version 9, section 5.3 (the tracked `docs/spec/05_data_acquisition.md` now reads "dated extracts... are published without `.md5` files"), so no further specification edit is needed
- [ ] Acquisition API resources: direct file URLs, source-specific licenses, and expected checksums where providers publish them
- [ ] Lyon BHNS Part-Dieu – Sept-Chemins: opening date (section 5.6)
- [ ] Step 0 relation parameters: run the approved Luxembourg smoke, national
  relation extractions and calibration; review `kept-renamed`/`dropped`
  candidates and confirm recommended r, k, theta and geometry shares
- [x] Step 0 PT openings list: resolve every network's GTFS resource id
  (2026-10-16, see the decision entries above); all 47 of 47 high/medium-
  confidence networks now have a configured `resource_id` (or, for `TER
  Occitanie (liO)`, a per-mode resolution), including `Twisto (Caen la
  mer)`, mapped against the existing Normandy aggregate rather than a
  dedicated feed
- [x] Step 0 PT openings list: run `mobgrid.pt map-and-apply-all` for
  every network: completed 2026-10-16, 47 of 47 networks mapped, 0
  failed, 53 rows applied (69 route-level edits), 5 rows left as
  accepted residual gaps, see the decision entries above
- [ ] Future PT-build step (`00_prepare_public_transport.py`, section
  14.5): when the same agency's trips appear in both a dedicated
  producer feed and a broader aggregate feed, keep only the dedicated
  feed's copy before any trip-level deduplication across feeds
  (2026-10-16 decision, see the decision entry above; not yet
  implemented, since this step has not started)
- [ ] Future PT state builder (same step as above): must call
  `mobgrid.pt.pt_policy.resolve_route_presence` (per-route keep/drop
  precedence: openings list > tram automatic rule > default keep) and
  `mobgrid.pt.route_edits.resolve_route_edits`/`collect_edit_specs`
  (combined `cut`/`new_station` edits per route) when it builds each
  past state; both are implemented and tested (2026-10-15/16) but not
  yet called from any pipeline code, since no state builder exists yet.
  Pass `removed_route_keys` a `network_resource_ids` mapping built with
  `mobgrid.pt.pt_changes.build_network_resource_ids` (2026-10-16 fix) so
  `confirmed`'s config-slug networks and `from_openings`'s raw CSV
  network names resolve to the same `(GTFS resource id, route_id)` key.

- [ ] PT: rule for a regular service whose `calendar`/`calendar_dates` window has already expired by the state/reference date — shift it to its last valid week (e.g. same weekday pattern one week back) or drop it entirely (section 8.6/14.4)
- [ ] Car ownership model: functional form, e.g. ordered or multinomial logit (section 6.4)
- [ ] Public-sector jobs: default surface by amenity type when there is no building footprint (section 7.2)
- [ ] PT engine: departure sampling if plain RAPTOR is kept, after the benchmark (section 8.6)
- [ ] Crush loads per seat (LF_max): check against operators' vehicle data (section 9.5)
- [x] EMP 2019: leg detail and durations in the public tables (section 9.9) — resolved by step 11 (`mobgrid.budget.emp`): K_DEPLOC has no leg detail, so terminal legs use the model's own section 9.4-9.7 defaults by density class/vehicle, not a real decomposition; companions (`MACCOMPM`/`MACCOMPHM`) separate household from carpool passengers.
- [ ] PT headway/CV by vehicle for the section 9.9 re-estimation: `config.pt_ride.headway_min_am_peak`, new in step 11, is provisional (no survey or operator data)
- [ ] PT station height by vehicle for the section 9.9 re-estimation: `config.pt_ride.station_height_m`, new in step 11, is provisional (no station-sample data, unlike section 9.3's own table)
- [ ] PT access/egress walk distance by density for the section 9.9 re-estimation: `config.pt_ride.access_walk_m_by_density`, new in step 11, is provisional
- [ ] Bike get/park time for the section 9.9 P0 re-estimation: `config.bike.get_park_min`, new in step 11, is provisional (reused step 7's `checks.py` illustrative value)
- [ ] Bike stops per km for the section 9.9 P0 re-estimation: `config.bike.stops.stops_per_km`, new in step 11, is provisional (reused step 7's `checks.py` illustrative value, no junction-density data)
- [ ] ENTD 2008 `STATUTCOM_UU_ORI`/`_DES` disclosure-masked codes '8'/'9' (and a blank status), seen in the real archive alongside the documented C/B/I/H: no meaning is given in `docs/data/entd2008.md` or EMP 2019's dictionary; `emp2019._UU_STATUS_BY_CODE` leaves them unmapped (`NULL`), falling back to the density proxy's 'intermediate' default like a stray grid code (step 11, eleventh round)
- [ ] PT fares and passes by network (section 9.10)
- [ ] Bike and e-bike prices and lifetimes (section 9.10)
- [ ] Fiscal power of the car fleet by cell, 5 CV by default (section 9.10)
- [ ] Opportunity-curve storage: number of job sectors counted, 6 by default (section 10.2)
- [ ] Google Routes API: pricing tier of `staticDuration`, `polyline` and traffic on polylines (section 12)
- [ ] Traffic counts: national and departmental sources (section 12)
