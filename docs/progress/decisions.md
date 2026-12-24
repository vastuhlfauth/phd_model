## Decisions taken while coding

- 2026-12-24, merged network checkpoints: do not reuse a completed cap45
  chain or run the isolated rehearsal when its source graph inputs are stale.
  Preserve existing scenarios and fail explicitly; cap45 preparation does not
  yet support automatically replacing a stale completed scenario.

- 2026-12-24, national points (user direction): use the assembled national
  cell-to-department assignment for area activity points and graph core flags.
  Routing-only empty cells without an assembled owner use contour membership;
  transit candidates must exclude the national activity and dropped union.

- 2026-12-24, partial national rehearsal: run only d90/d70 for both configured
  states and baseline/cap45. Read national/area inputs from the source tree,
  keep it read-only, and route all derived layers, atlas products,
  checkpoints and reports to a separate output root. Partial walk/bike
  assembly and report coverage must be exact within the selected departments;
  production coverage remains national.

- 2026-12-24, durable area trunk parts: after split cleanup, validate only
  surviving trunk data, settings used by part construction, and
  `TRUNK_PART_VERSION`; do not fingerprint assembly code or unrelated config.
  A stale cleaned part invalidates its part markers, baseline graph checkpoint,
  and cap45 record, then requires a per-area network-chain rebuild.

- 2026-12-24, national split cleanup: retain baseline and cap45 `_split`
  deletion. Persist one checkpointed trunk part per area and scenario before
  cleanup; national trunk assembly consumes those durable parts. Reuse
  graph/grid/trunk/connector outputs from a valid cap45 snapshot, but rerun
  cap45's completion path unless both durable parts validate and splits are
  absent.

- 2026-12-22, national assembly (user decision, exception to section 7.6):
  sum jobs from all area files per cell. For every other layer, keep the core
  value; if its centre is outside all department contours, choose the nearest
  department's value, falling back to the next nearest area with that row.
  Never merge or average non-jobs rows. Count missing cells; the user will
  update the specification.

- 2026-12-21, early national assembly: allow selected origins/social layers
  before destinations exist. For absent destination flags or cells, use the
  same 2026 contour and centre predicate as `inside_core`; keep the 2021
  Filosofi comparison and leave unselected layer outputs untouched.

- 2026-12-21, N1 choice ownership: the national jobs choice is stored only
  under `data/interim/landgrid/jobs_national/`. The pilot choice remains
  separate; the file overwritten by the previous national run must be
  regenerated before any pilot jobs rerun. Areas receive the national choice.
- 2026-12-21, N1 d60 conservation: 60054 and 60694 belong to the same EPCI
  in the controls crosswalk. Preserve that pre-split control unit for all
  candidate keys; reject keys without observed units and conserve every
  candidate's EPCI totals before publishing. Do not discard successor shares
  or mask the loss by renormalizing a final short target table.

- 2026-12-21, N1 jobs population fallback (user decision): preserve centre
  containment with interior/lowest-code ties. When no contour covers the
  centre, use the commune with the largest cell intersection, else the nearest
  commune within 200 m (configured); fail beyond that distance. Map residence
  and contour codes to the same census control geography, including PLM
  parents and pre-split units. Report fallback and unmatched counts.

- 2026-12-20, N1 jobs national fitting (user approval): area comparisons export
  raw core-commune keys and observations only. Assemble complete metropolitan
  EPCIs before fitting or normalization; score fitted candidates using
  leave-one-EPCI-out coefficients. Persist final all-EPCI coefficients in the
  national choice and apply them in areas without local fitting. No
  single-EPCI fitting fallback. Publish the Gironde comparison report before
  the national choice; verify commune coverage and conserve every EPCI.

- 2026-12-20, N2b overnight run sequence: keep raw AVATAR files until the
  national model succeeds and is verified; retain N1 jobs checkpoints until
  both national assembly outputs pass validation. Run each area's graph, grid,
  trunk, connector and cap45 stages in one chain so validated split cleanup
  occurs before processing the next area.

- 2026-12-20, national atlas storage: remove a car or bike grid `.parts` root
  only after its final Parquet outputs match the stage checkpoint; preserve
  partial batches when a stage is interrupted.

- 2026-12-20, national atlas storage: retain national `_split` tables through
  baseline and cap45 grid construction, then remove the known split outputs
  only after the complete cap45 layer snapshot validates. Keep pilot splits
  available for grid comparisons.

- 2026-12-20, national atlas storage: `_split/edges.parquet` omits
  `node_elevations_m` after split calculations; retain `node_ids` and
  `geometry_wkb` for grid construction and cap45 rebuilds.

- 2026-12-20, national atlas: car costs and network layers store free-flow plus
  AM school-term weekday only. The Gironde pilot retains all six periods; the
  other four national peak periods can be added later for the full model.

- 2026-12-20, N1 jobs: choose every market/public/agriculture key once
  nationally over core communes and all metropolitan EPCIs, with each commune
  counted once. For each EPCI/group, allocate its total to communes using the
  selected key and EPCI-level fallback; persist those commune targets once.
  Each area allocates its core commune target to cells using the same key,
  normalized within that commune. This is equivalent to direct EPCI-to-cell
  allocation. Census commune values are validation references, never targets.
  Same-EPCI COG splits form one pre-split control unit; cross-EPCI splits use
  the selected group's own key weights. Conserve every EPCI exactly once.

- 2026-12-19, N1: supersede the 1 km public-site fallback: keep unmatched
  points only within 100 m of metropolitan commune contours; drop the rest.

- 2026-12-19, N1: unmatched public-site points use their nearest metropolitan
  commune within 1 km; drop more distant points and fail above a 0.5% drop rate
  (1 km limit superseded above; the drop-rate guard remains).

- 2026-12-19, N1: public-site default footprint medians use all national OSM
  features for each state and département, cached once, not the area's halo clip.

- 2026-12-18, N2: keep the 50 km road clip, but use a 20 km network
  margin for newly built area networks; reuse completed 50 km areas. Reserve
  8 GB per road-edge worker and retry explicit OOM once at 14 GB.

- 2026-12-18, N2b: each transit cell is placed once by its core département.
  Graphs use the national union clipped to their halos. Bridges are generated
  for core ramps and de-duplicated by directed key in national assembly.

- 2026-12-18, N2b cap45: approved exception to section 11.4. Cap each
  underlying car edge before rebuilding the car_local grid, trunk links,
  connectors, bridges and national car graph; reuse unchanged baseline outputs.
  Reduced-edge capping is inexact because segment speeds and paths can change.

- 2026-12-18, N2b: retain fractional job allocations in atlas threshold sums;
  store rounded 0.1-job values as float32. Services and distinct sites are
  integer counts.

- 2026-12-18, N2b: the accessibility atlas stores time-only products and does
  not calculate bodily energy. Counts use strict thresholds (`t < 15` and
  `t < 30` minutes), matching complete one-minute bins in section 10.2; own-cell
  opportunities are counted at time zero and own-cell nearest times are zero.

- 2026-12-17, national radar: assign each observation to one core by its
  coordinates, then match it against the owner's full core-plus-halo network.
  Keep all observations on a shared edge; check ownership and match counts.

- 2026-12-17, national roads: retain the landgrid global lock and configure
  road locks per snapshot year. Check free physical memory at road startup
  against its limit plus 2 GB; do not enforce a global pass-count cap.

- 2026-12-17, N2a radar: clip held-out numeric predictors to training-fold
  ranges in national CV and selection; recompute Gironde CV with the same rule.
  Previously reported pilot CV errors used unclipped held-out predictors.

- 2026-12-17, origins.temporal: on user approval, natural allocation uses
  census growth of the same measure across metropolitan France as the last
  fallback after département growth. Count affected units and cells.

- 2026-12-17, N2a: user confirmed Corsica belongs in the national road
  extraction, consistent with the metropolitan scope of section 4.3.

- 2026-12-17, services: published-count reconciliation maps the reference
  labels "Gironde"/"halo" to the code's "core"/"halo_50km" (published counts
  untouched). Point-in-area tests use the area polygons clipped to 10 km tiles
  and found by arithmetic on coordinates (`_build_tiles`, `_covers`), and
  per-commune flags are computed once; results equal `ST_Covers` on the whole
  polygon (tested). Chosen over a cell set because the services area is a
  polygon and unpopulated cells would otherwise be lost.

- 2026-12-17, origins.temporal: growth never fails. A growth unit without a
  census factor takes its département's growth for the same measure (6.3 rule).
  A natural cell's département comes from commune codes (arrondissements share
  their commune's département prefix), else the département containing the cell
  centre (shared communes Parquet), else the nearest. Each level is counted in
  the summary; raise only if nearest-level individuals exceed 1% of a
  département's (threshold in code, `max_nearest_share`; TODO move to config).

- 2026-12-17, origins.temporal: a base natural cell with no commune weights
  (border or merged commune outside the census table) takes the residence-
  weighted growth of the département holding most of its 200 m cells (commune
  codes read from the base and target cell-commune tables), instead of failing.
  Counted as `fallbacks.department_growth_cells` in the summary.

- 2026-12-17, N1 OSM assembly: checkpoint complete features in département
  batches, without clipping to the national boundary; retain batch fragments.
  An explicit `--resume-candidates` allows a verified old checkpoint whose
  signature differs, with a warning. This supersedes signature-only reuse.

- 2026-12-17, N1 resources: DuckDB memory and threads are per process; worker
  count is bounded by the configured machine budget, with separate spill
  folders per process and at most one national OSM pass at a time.

- 2026-12-17, N1 services: reuse a shared BPE selection Parquet across areas;
  serialize concurrent creators with an OS lock and retain area placement.

- 2026-12-17, N1: normalize municipal arrondissement codes to their parent
  commune before FF COG lookup and grouping; retain department checkpoints.

- 2026-12-16, N1 repair: social has its own origins-only runner step.
  Node relation member lines for nature before building areas; leave jobs
  assembly unchanged. Reuse nature candidates only with a matching signature.

- 2026-12-17, N1 national landgrid: one working folder per area (not a
  `--area` option); FF is computed once per département and vintage and shared
  by all areas (`ff_shared`); nature features go to every département their
  bounding box meets, jobs stay on centroids; commune contours are read once
  into a shared Parquet; core cells come from the
  `inside_core` flag of `destinations`; national assembly deduplicates the
  Filosofi natural cells across overlapping halos; the pilot choice files
  (composition method, jobs market key) are copied into every area; the
  national OSM clip uses a 60 km margin and drops unlocated relations; jobs
  and nature use separate national PBF scans.

- 2026-12-17, step 10 W1 (walk): shared foot nodes get zero-cost alias nodes
  (lowest cell id keeps the real node); origins are Gironde 2021 `ind > 0`
  cells; self-pair detour ignores zero-distance neighbours, falls back to the
  pilot median with a warning; validation covers walk only if its output
  exists; the national walk estimate (2.3 M origins) is in `config/od.yaml`.

- 2026-12-16, pilot rebuild review: accept steps 6 and 12 as confirmed with
  the committed code; the literal comparator verdict reflects refit/storage
  rounding. Keep the pre-rerun backup and pre-rebuild 2-minute parking
  sensitivity. Defer replacing graph row-position membership with stable
  edge keys; no format change or additional rerun in this closure.
- 2026-12-16, 2021 pilot rerun: compare car costs/routes against the original
  `pre_rerun_1215` snapshot, but prefer `current_before_rebuild` snapshots for
  downstream products; absent snapshots are not comparable, never identical.
  Compare Parquet rows independent of storage order and CSR graph arrays by
  value. Rebuild own-cell connectors to regenerate bridges before the separate
  block-5 transit connectors used by the combined graph.
- 2026-12-15, S10d superseding decision: mode and destination selection affect
  the EMP comparison, so the 2-minute conditional fit is not a calibration.
  Restore the provisional 5-minute dense parking default and retain 2 minutes
  as `emp_conditional_lower_bound` for sensitivity. Defer survey comparison and
  terminal-leg calibration until after the section 10.4 mobility model, using
  simulated chosen trips. EMP commune class remains survey-only.
- 2026-12-15, S10d: fit dense destination parking search on the six EMP 2019
  weighted mean targets for 1–2 and 2–5 km in the three school-term periods.
  Compare unweighted and residents × jobs model pairs from local dense origins;
  search 0–5 minutes in 0.25-minute steps, and choose the weighted fit subject
  to the 2-minute intermediate-class floor. Survey commune class 1 is a target
  only, never a model category. Retain the former 5-minute value for sensitivity.
  The weighted and unweighted unconstrained optima are 0.5 and 1.75 minutes;
  both constrained fits selected 2.0 minutes, initially applied to dense
  destinations; the superseding decision above restores the 5-minute default.
- 2026-12-15, S10c report fixes: show weighted means alongside medians, compare
  all requested period pairs, and summarize residents × jobs median ratios by
  period and configured short/middle/long band groups. Place survey commune
  codes alongside, but never in, the separate model local-class statistics.
- 2026-12-15, step 10 S10c: use the section 12/13 school-term windows:
  AM 07:00–09:30, interpeak 09:30–16:30, PM 16:30–19:00, and other for the
  rest. Follow section 13 with weighted EMP duration/speed quantiles by period
  and distance band, report both unweighted and residents × jobs model pairs,
  and show the free-flow model beside interpeak. `REG_ORI` identifies survey
  regions; EMP commune classes stratify survey rows only, while model tables use
  local density classes and never commune density.
- 2026-12-14, step 10 S10b nearest repair: record intra-cell costs as the
  source settles, before nearest candidate pruning. Post-search substitution
  cannot recover candidates discarded because the source's count filled k+2.
- 2026-12-14, step 10 S10b repair: include all graph representative points
  in the density targets and evaluate at their `x`, `y`; retain cell centres
  for source cells without a graph point. If an origin has no usable outgoing
  adjacent edges but has a zero-distance, zero-time adjacent link, use the
  adjacent outgoing edges of its zero-cost-connected neighbours, warning with
  the affected count and examples. Fail if no usable proxy exists.
- 2026-12-14, step 10 S10b report: report the median stored total car trip
  energy per network kilometre by period, including terminal-leg energy, and
  state that definition beside the result. Compare jobs accessibility with
  legs from total-time curves and without legs from stored `network_time_10s`.
- 2026-12-14, step 10 S10b intra-cell trips: use 521.4 m, the configured
  mean random-point distance in a 1 km square, multiplied by the median
  detour of outgoing directed grid edges marked `adjacent`. Use the median
  period speed for network time and the same cell's local-class terminal legs
  at both ends. Replace the self destination in O-D rows, curves and nearest
  rankings; car drive energy follows the median period/free-flow speed ratio.
- 2026-12-14, step 10 S10b congestion energy: compute the car driving rate
  from the ratio of accumulated period time to accumulated free-flow time on
  each path, clamp it at configured `congestion_rho_max`, and multiply by the
  path's period driving time. Keep `time_ff_s` as a secondary search weight;
  free flow has rho=1. Use the configured free-flow and congested rates.
- 2026-12-14, step 10 S10b terminal legs: use the section 9.6 car walk
  total by local class (dense 1.7, intermediate 1.1, sparse/very sparse 1.2
  minutes), split equally between the trip ends; add destination-class
  Shoup parking times (5/2/0.5/0 minutes). Mark the split and class-to-Shoup
  mapping `TODO(confirm)` as requested. Bike handling is one minute at each
  end. Retain the rejected household/apartment timings only under `legacy`;
  search products include source/destination times and energy, apply the
  cutoff to total time, keep network time in O-D output, and rank nearest
  destinations by exact total time.
- 2026-12-14, step 10 S10b density: use step 6's exact residents-plus-jobs
  4 km activity density, at each 1 km cell's representative point, to assign
  the four locally computed classes. Keep the EMP 2019 class-calibrated values
  attached to these local labels; do not use commune density or classifications.
  Configure provisional cutoffs at 2,200, 435 and 50 activities/km² and retain
  `TODO(confirm)` on all three.
- 2026-12-14, step 10 S10a bike storage: section 9.7's signed downhill work
  can make a mass-rescaling component negative while total energy stays
  non-negative. Store both bike component columns as signed int16, keeping
  total energy, time and distance unsigned. Choose the shared energy unit to
  fit total uint16 and both signed component ranges; count each overflowing
  O-D row once at 0.1 kJ, including component overflow. Never clip a component.
  Preserve checkpoint fingerprint checks; the storage source change triggers
  raw-tile regeneration on the next normal run, without `--force`.
- 2026-12-14, step 10 S10a input repair: reuse step 5's destination input
  resolver for jobs, services and nature, preserving the `1km` jobs suffix
  versus `1000m` service/nature suffixes. Read the upstream 1 km origins
  column `individuals`; alias it to `ind` only in the internal product table.
  No upstream data renaming, copies or permissive missing-column fallbacks.
- 2026-12-14, step 10 S10a validation/report: compare saved Parquet products
  with plain heap searches for 50 origins per mode/period, using configured
  seed 2021. Report residents tertiles by the G9d population/cell-id ranking;
  15/30/45-minute accessibility sums complete one-minute bins below each
  threshold. Scale national time and storage linearly to the configured
  544,000-cell estimate. Keep real runs and aggregate results pending locally.
- 2026-12-14, step 10 S10a: follow sections 10.1–10.3, 7.3 and 7.6 for the
  2021 `baseline` pilot: exact heap search per 1 km origin and car period;
  bike grid with transit points and combined block5-transit car graph; jobs
  and social flags for O-D rows, every settled counted cell for curves, and
  service/nature flags for nearest. Keep all 12 job groups pending confirmation
  of section 10.2's six-sector note; nearest service cells contribute their
  equipment counts toward configured k plus two. Use the requested 120-minute
  car and 60-minute bike cutoffs as `TODO(confirm)`, and car periods
  `free_flow` and `am_school_term_weekday`. Transit nodes route but are never
  recorded. Trunk layer commit `034812e` is the input baseline, brought forward
  before step 10 (decision of 2026-12-13).
- 2026-12-14, section 8.5 G9e checkpoint repair: comparison validation reuses
  the trunk builder's connector and combined artifact selectors for all three
  variants. Keep existing fingerprint and output freshness checks unchanged;
  a fresh block5_transit graph must not be tested against block5 artifacts.
- 2026-12-14, section 4.2 G9e endpoint repair: normalise accumulated vertex
  distances to the geometry length used for projected cuts and endpoints.
  Preserve exact zero-length endpoint links and strict split-order validation;
  do not mask roundoff with negative-length parts or relaxed ordering checks.
- 2026-12-14, section 4.2 G9e repair: when bike reuses the car-road point,
  preserve that bike edge's nullable reverse key and vertex index. A null means
  one-way access or a projected point, not permission to borrow split metadata
  from a different road. Keep reverse-edge validation in the graph builder.
- 2026-12-14, step 9a G9e: make `block5` the configured trunk-connector
  neighbourhood; keep `own_cell` as an explicit comparison option, following
  sections 8.3 and 8.5 and the T4 pilot result.
- 2026-12-14, section 4.2 G9e: add routing-only `transit` points to empty 1 km
  cells crossed by whitelisted local-car SCC or bike-main-component edges.
  Select the longest crossing road per cell, placing the point at its nearest
  in-cell vertex to the centre or projecting the centre. Reuse the car point
  for bike when accessible; otherwise select on bike edges. Bike-only rows have
  a null car `node_id`; every point remains mode-specific for edge splitting.
- 2026-12-14, sections 4.2 and 8.5 G9e: transit points can be settled for
  routing but are never origins or destinations, including in step 10 outputs.
  Comparison pairs use destination-role cells only; `block5_transit` reuses
  the stored block5 origin sample and full-network reference. No step 5 table
  changes.
- 2026-12-14, step 9a T4: keep `own_cell` as the configured connector default
  while testing `block5`. For `block5`, attach each ramp to every reached
  representative point in its 5 × 5 block with one directed 600 s local search;
  keep bridges shared and unchanged, and write connector/combined outputs apart.
  Adopt the variant only if the comparison reduces full-network error.
- 2026-12-14, step 9a T4 comparison: reuse the completed `own_cell` full-network
  reference and local-grid control for `block5`; rerun only its combined graph
  searches. Report both connector variants together and retain miss counts by
  distance band.
- 2026-12-13, step 9a T3 repair: consume the combined build's existing metadata
  and interim checkpoint locations without moving outputs or bypassing freshness
  validation. Stale pilot checkpoints must be rebuilt before comparison.
- 2026-12-13, step 9a T3: assess the combined graph against exact heap searches
  on full `car.npz` (including motorways), using the 600 G9d origin sample,
  3600 s cutoff, free flow and `am_school_term_weekday`. Compare the 24-neighbour
  local grid as the control. Keep the 13 reported unlinked boundary nodes in
  diagnostics; do not extend or filter the graph to hide them. Align reference
  peak costs through split-edge membership and contraction, leaving the default
  graph build unchanged (sections 8.5, 10.1 and 13).
- 2026-12-13, section 8.5 bridge links: search the uncontracted local graph
  for directed exit-to-entry paths up to 300 s when either endpoint lacks its
  corresponding connector. Retain every reached pair, deduplicate across
  searches, and record its local classes and bottleneck capacity; unknown
  edge capacities make the bridge capacity unknown. Report class groups as
  overlapping path membership (service, trunk/trunk_link, and all others);
  missing population is counted separately rather than assumed to be zero.
- 2026-12-13, step 9a T2: combined CSR node IDs are contiguous indices;
  the node table distinguishes cell IDs from trunk IDs. Preserve all grid
  edges and compute their driving energy from free-flow time and the
  configured energy rate. Store every node outside the largest SCC.
- 2026-12-13, step 9a T2: search connectors on the uncontracted local graph
  without SCC filtering. An entry uses a reverse search from the ramp; an exit
  uses a forward search. An existing own-cell point takes precedence; otherwise
  choose the fastest directed 3-by-3 neighbour, breaking ties by cell ID.
  The local-SCC boundary list is informational, not a connectivity failure.
- 2026-12-13, step 9a T2: preserve trunk boundaries in the existing largest
  `car_local` SCC; list boundaries outside it rather than extending the graph
  with disconnected components. Those boundaries need connector diagnostics.
- 2026-12-13, step 9a T1: define trunk as the exact complement of the
  `car_local` predicate, including `trunk_link` regardless of `motorroad` and
  every `motorroad=yes` edge. Keep boundaries, directed in/out-degree
  exceptions, and traffic signals; contract only directed 1-in/1-out chains,
  retaining unanchored cycles and never filtering an SCC. Sum classes and
  costs along each chain; `main_class` is the largest free-flow-time share
  (lexical tie-break). Use provisional per-lane values from section 12 in
  config, marked `TODO(confirm)`.
- 2026-12-13, step 9 G9d: the user chose 24 neighbours, keep all edges and
  no correction factor for now (section 8.3). The 2026-12-11 provisional
  `stray_share > 0.5` drop is superseded: dropping stray edges increased
  error for every pilot variant, because each edge carries its real path's
  exact time. Retain `stray_share` for congestion. The car reference uses
  `car_local.npz` only until the trunk layer exists. Retain the 2700 s car
  edge cutoff: target-limited searches stop when all targets settle, while
  the longer bound recovers exact long times and reduces unreached pairs from
  7,385 to 434.
- 2026-12-11, step 9 G9c2: increase the configured bike grid cutoff from
  900 to 2400 s to accommodate detours to outer neighbours; retain the
  configured 600 s car cutoff at that stage. G9d later raises the car cutoff
  to 2700 s for the 45-minute full-network comparison.
- 2026-12-11, step 9 G9c: select 24 bike neighbours, the full 5 × 5 block,
  because it meets section 8.3's exact 2 km edge requirement. Search exact
  heap time with the configured cutoff; report only pairs within the
  same Gironde/halo scope and compare bike and car on their matching directed
  pairs. Keep step energy as a separate output component so mass rescaling
  follows the graph formula.
- 2026-12-11, step 9 G9b2: identify a one-way car edge by the presence of only
  one directed row for its source segment, which also handles implicit OSM
  one-way rules. Use the section 12 capacity values provisionally; links use
  their parent class. Unknown capacity classes make path capacity null.
- 2026-12-11, step 9 G9b2: the bottleneck is the minimum source-edge capacity
  on the fastest path; an empty path has null capacity. Screenline capacity
  counts each directed local-car edge once per ordered cell pair, even if its
  geometry crosses that boundary multiple times, and includes all local-car
  edges rather than only the graph SCC.
- 2026-12-11, step 9 G9b2: keep the split's exact dominant class in
  `capacity_group` (links remain distinct groups), and classify urban when
  urban time share is strictly above 0.5. Leave every scale factor at 1.0;
  do not apply it to stored capacities.
- 2026-12-11, step 9 G9b2 report: classify a pair as Gironde only when both
  cell centres reconstructed from cell IDs are covered by the department
  boundary, and as halo only when both are outside; omit cross-boundary pairs.
  Reach share uses 8 possible targets per ring and reports each ring's
  contribution to all 24 targets.
- 2026-12-11, step 9 G9b1 search: use exact heap Dijkstra for stored grid
  edges. Leave Dial unchanged; its rounding is acceptable for the one-minute
  curves of step 10, where that choice will be assessed.
- 2026-12-11, step 9 G9b1: start with a 600 s local search cutoff; period
  times follow the free-flow path, with period-specific re-search reserved for
  G9d. Split-edge period times are apportioned by their free-flow time share
  (or length share for zero-time parent edges).
- 2026-12-11, step 9 G9b1 capacity staging: keep nullable
  `capacity_bottleneck_vph` and `capacity_screenline_vph` columns in the
  initial grid-edge schema, in vehicles per hour. G9b2 fills them before
  any congestion or scenario consumer uses the edges; it also adds the
  per-group scale-factor placeholders. This is the user's clarification of
  "from the start" in section 12.
- 2026-12-11, step 9 G9a5c: sample polygon boundaries at 20 m and use the
  2021 pilot point files for both nature states. Halo excludes polygons flagged
  inside Gironde. Compare dwelling-weighted means within the original candidate
  components, breaking equal centre distances by node ID; group cells by their
  centre and keep dwelling coordinates in memory without DuckDB spilling.
- 2026-12-11, step 9 G9a5b: do not infer dwelling-weighted gains or
  polygon-level reachability from cell-level aggregates. The missing
  comparison and polygon-to-cell evidence must be recovered before reporting.
- 2026-12-11, step 9 G9a5a repair: split one-way edges only in their
  existing direction. Coincident points retain distinct IDs joined by
  zero-cost edges in both directions, without creating reverse travel along
  the rest of a one-way edge.
- 2026-12-11, step 9 G9a5a: make representative points explicit on-network
  nodes by splitting both directed edge rows and their cost rows. Car time is
  exact under constant speed; walk and bike time/energy are prorated by length
  and remain approximations.
- 2026-12-11, step 9 G9a4: follow section 4.2 in order: in-cell candidate
  1-median; otherwise split on a crossing edge (median vertex, then projection);
  otherwise nearest candidate within configured distance, except nature-only
  cells and farther cells are dropped with reason/content flags. Reuse 1 km
  splits for bike only on bike-accessible edges.
- 2026-12-11, step 9 G9a4 performance: discover nature cells from each boundary
  segment's integer grid bounds, deduplicate ring/cell pairs, and intersect the
  original ring once per cell. This keeps the existing 50 m midpoint geometry
  while avoiding full-ring bounding-box candidate scans.
- 2026-12-10, step 9 G9a3 repair: keep the dwelling SELECT result on its own
  DuckDB relation while writing classified batches through the connection.
  Do not materialize the full FF input or change origins classification.
- 2026-12-10, step 9 G9a3: define the cell universe as the 2021/2023 union,
  OR content flags across years, and use each cell's earliest available year
  for its weights; a cell first present in 2023 uses 2023 inputs. `jobs_lt1_only`
  means positive sub-one jobs with no >=1 jobs in either state. Mark
  `crossed_by_candidate_edge` when a selected edge intersects a cell for a
  positive length and at least one endpoint lies outside that cell. Nature
  samples use 50 m segment midpoints and omit the configured halo-cut line.
- 2026-12-10, step 9 G9a: use the largest uncontracted foot SCC for
  candidates, matching the routing graph; report weak-component differences
  and cells losing candidates when the point pipeline is implemented.
- 2026-12-10, step 9 G9a: representative candidates are uncontracted nodes:
  the largest whitelisted local-road car SCC for 1 km and the largest foot
  SCC for 200 m. Rebuild graphs retaining selected nodes;
  map car-only nodes to the nearest bike node in a separate column.
- 2026-12-10, step 9 G9a: use the configured section-6.3 FF dwelling
  classification. Reuse FF premises staging for both vintages and require
  cell-commune-sector surface totals to match the existing premises outputs.
  Point-level coordinates remain under `data/`.
- 2026-12-10, step 9 G9a: on car-mode edges, candidate classes are residential,
  living_street, unclassified, tertiary, secondary, primary, trunk, road and
  primary/secondary/tertiary links, only with `motorroad=false`. Rely on step 6
  effective access; report excluded kilometres and nodes by reason.
- 2026-12-10, step 5 S5e: use unbuffered 2026 department communes and
  cell-centre coverage, matching the nature report; retain source cells
  outside Gironde and distinguish them from complete halo coverage.
- 2026-12-10, step 5 S5d: use the revised section 7.4 exact outer/inner
  boundary rule; exclude the halo cut within 1 m and sum 200 m cells to 1 km.
- 2026-12-10, step 4 J4fix: retain polygon components of jobs geometry
  collections without changing the shared extract or extraction checkpoints.
- 2026-12-09, step 5 S5c3: exclude protected areas, retain contours only for
  the services-identical pilot area, apply a 0.5 ha dissolved forest minimum,
  and select beaches within 500 m of the coastline boundary (section 7.4).
- 2026-12-09, step 5 S5c: retain the existing vertex-based OSM candidate
  selection, documenting its limitation. Audit the configured coastline
  distance as a proxy and list named Gironde beaches over 100 m from it.
- 2026-12-09, step 5 S5c: use the services' `contours-2026` geometry for both
  states and as the land mask. Apply the land clip only to protected areas;
  beaches (including intertidal polygons) and rivers are clipped only to halo.
- 2026-12-09, step 5 S5c: keep DuckDB's dissolve because 50,000 overlapping
  synthetic polygons built in 3.905 seconds, below the one-minute switch
  threshold. Fingerprint extract and build separately; `--force` clears all
  extraction pass checkpoints and rebuilds both stages.
- 2026-12-08, step 5 S5b: for BPE 2025, relocate only records with missing
  coordinates or `TR_DIST_PRECISION` `>= 500`; keep `_Z`/`_U` coordinates as
  a separate placement method. `QUALITE_XY` does not override the precision.
- 2026-12-08, step 5 S5b: assign equipment to Gironde and its halo by final
  point, reconciling additions, drops and boundary changes to the data page.
  Cell tables have no area flag. In S5d, cell flags use the cell centroid
  against the checker's Gironde boundary at both resolutions.
- 2026-12-08, step 5 S5a: keep the section 7.3 groups defined independently
  for each BPE vintage. No one-to-one 2021/2025 code crosswalk is published in
  the inspected Varmod/TYPEQU files; do not infer one from matching labels.
- 2026-12-08, step 5 S5a: treat BPE 2025 as the specified proxy for 2023, not
  as a 2023 observation. Retain the completed commune-check output; its
  national spatial refresh exceeded the two-minute limit.

- 2026-12-08, step 12: the user enabled Duan smearing for peak-factor
  application. Rebuild the fitted model to store per-period OOF smearing
  factors before producing smeared costs and reports.

- 2026-12-08, step 12: compute application factors only for motorway,
  motorway-link, trunk and trunk-link edges; preserve all other car costs with
  a SQL factor-1 fallback. Report arithmetic OOF station means and Duan
  smearing, but keep smearing disabled. Exclude N230 from radial checks.

- 2026-12-07, step 12 AVATAR P4: taper model factors to 1 by
  `activity_density_4km_log`, using configured station-training bounds
  2.9 and 5.14. Apply only motorway, motorway-link, trunk and trunk-link
  directed edges; keep every other road class at factor 1.

- 2026-12-07, step 12 AVATAR P3c: compute inbound from the matched directed
  edge's local bearing at every station point, including positional stations;
  never substitute counted or section bearings or due north. For radial roads,
  report the unique-station sign check for Bordeaux/opposite directions.
- 2026-12-07, step 12 AVATAR P3c: use average sorted-value ranks for Spearman
  correlation. Merge categorical road/link levels below three unique station
  sites into the nearest supported level; report level baselines and merges.
  Fingerprint the AVATAR factor computation functions in every step checkpoint
  and provide `--force` to bypass checkpoint reuse.

- 2026-12-07, step 12 AVATAR P3: fit models only on school-term and
  school-holiday weekdays. Report weekend and public-holiday factors as
  descriptions. Use out-of-fold predictions for residuals, whole-road-set
  forward selection for transfer tests, and a same-training-road intercept
  baseline. Compute truck shares from hourly rows with both truck and total
  flow present; calculate the 01:00-03:00 station correlation by Spearman rank.

- 2026-12-07, step 12 AVATAR P3: keep reference (b) as the default and floor
  station-period factors at 1.0 only after computing log-target factors.
  Retain D-coded original speeds because they measure congestion; reference
  (a) remains 0.05 higher at the median in sensitivity only.

- 2026-12-07, step 12 AVATAR P3: fit log(factor) models from matched-edge
  network variables only, with five station-site folds. Standardize continuous
  predictors inside each training fold, clip predictions to training ranges,
  and stop forward selection below a 0.5 percentage-point CV improvement.
  Keep the `inbound` candidate separate and reuse the same 200 m activity grid
  as the radar fit.

- 2026-12-07, step 12 AVATAR P2: night and off-peak reference windows are
  start-inclusive and end-exclusive (22:00-05:00 and 10:00-16:00). School
  calendar parsing keeps only Zone A, Bordeaux, Élèves or dash rows in the
  2023-2024 and 2024-2025 periods, converts timestamps to Europe/Paris and
  treats `end_date` as exclusive. Only sufficiently populated hour/day cells
  enter factor statistics.

- 2026-12-07, step 12 AVATAR P2: use reference (b), the median usable
  school-term weekday 10:00–16:00 speed, as the default free-flow station
  reference. Retain (a) night median and (c) matched-edge cruising median
  alternatives for sensitivity and model checks.

- 2026-12-07, step 6 AVATAR: Cerema confirmed that the data served on AVATAR
  are public and can be reused for publication (formal licences being
  clarified). Use the public corrected series and leave out values flagged as
  reconstructed; raw operator data are not available. The rule that nothing
  derived from AVATAR is published before the licence answer is lifted.
- 2026-12-07, step 11 budget test repair: update tests to the already
  deliberate EMP 2019 clock columns, plain figure labels, merged train
  scope/table, and full-roster household result key. Do not change
  `mobgrid/budget` code for these failures. Synthetic frame aggregation
  remains non-pilot; only the real EMP 2019 data test is pilot.
- 2026-12-04, step 6: as an approved exception pending a section 8.1 update,
  split Group B at 70 km/h: B50 means below 70, including 60; B70+ means
  70 or above. Use recorded limits for fitting and model limits for prediction.
  Any A or B regime with fewer than 200 consistent training segments uses
  factor 1; Group A no longer borrows Group B. Compare both B regimes with
  the single B model on the same held-out tile folds.
- 2026-12-04, step 6 comparison graphs: preserve all OSRM-sample endpoints
  when contracting both no-fit and fitted car graphs. Contraction boundaries
  may change with cost metadata, but the sampled OSM node IDs must remain
  queryable. Reject nodes absent from the largest component rather than
  discarding pairs or changing their endpoints.
- 2026-12-04, step 6 baseline repair: construct the before-fit comparison
  from separately checkpointed no-fit costs on the current network and
  context rule. Do not accept stale joined costs or route the old OSRM graph
  as though they shared the refreshed context. Keep the original production
  costs untouched while preparing this baseline; fingerprint its edges,
  nodes, sample and search settings for resumed runs.
- 2026-12-04, step 6: apply the configured 2021 radar fit to A/B car cruising
  speeds as `speed_limit × exp(beta · x)`, clipping each numeric predictor to
  its stored training range. Preserve control delays, Group C configured
  speeds, and all prior behavior when no fit is configured. Fingerprint both
  the fit and edge-feature file in cost checkpoints, and reject use outside
  the 2021 pilot. The aggregate before/after report pairs model times on the
  OSRM check sample; OSRM remains a network check, not a speed reference. Counts below
  50 stay suppressed and restricted cell values are never committed.
- 2026-12-04, step 6 checkpoint repair: fingerprint radar matching functions
  rather than the whole report/fit module. Permit verified legacy checkpoint
  migration and repeated reuse only with unchanged assignment inputs and output;
  a report-only edit must not force radar rematching.
- 2026-12-04, step 6: refresh only the cost-derived `urban`/`context` fields in
  existing radar-fit and all-edge feature caches using edge-key joins. Reuse
  radar matches in fit-only mode only when their assignment inputs and stored
  output still validate; retain the old fit in the aggregate report for A/B
  comparison. Do not write restricted-grid values to committed files.
- 2026-12-04, step 6: adopt intersection density for untagged urban/rural
  context, with the fitted 400 m threshold (45.757046 intersections/km²),
  retaining OSM tag precedence and the road-density option. Keep the existing
  defaults, including 90 km/h on untagged urban trunk roads and 80 km/h on
  their links: only 0.02 km of untagged urban trunk was covered in the pilot.
  Both are exceptions to section 8.1 pending a spec update; the context-rule
  implementation is complete, with pilot cost and fit outputs to be rebuilt.
- 2026-12-04, step 6: compare the road-density, intersection-density and
  contiguous inhabited-cell rules on directed edge lengths. Tagged agreement
  is 88.3%, 87.7% and 81.0%; untagged radar-limit agreement is 75.2%, 82.5%
  and 64.8%. The comparison was diagnostic; its aggregate report suppresses
  counts below 50. The following context-rule decision supersedes the
  comparison-stage choice of road density.
- 2026-12-04, step 6: the existing radar-fit definitions supersede the F2
  prompt: unclassified is Group B; dual carriageway uses nearby opposite
  one-way segments; grade is absolute; spatial radii use line centroids.
  Reuse these definitions for every directed edge without rerunning the fit.
- 2026-12-04, step 6: report radar-limit distributions on untagged edges by
  class and urban/rural model context to evaluate the context rule. Retain the
  configured speed defaults, including the urban trunk value, and suppress
  report counts below 50; do not publish restricted-grid cell values.
- 2026-12-04, step 6: fit log(segment median / modal recorded radar limit)
  only where that limit covers at least 80% of measurements. Use its class
  for training and the model limit/class for network predictions. Report
  both held-out errors and consistency exclusions. Group C is diagnostic
  only; retain configured speeds until survey calibration, without borrowing.
- 2026-12-04, step 6: implement the free-flow fit with Groups A (motorway and
  trunk), B (primary through tertiary and unclassified) and C (remaining
  classes). Group A below 200 segments uses Group B coefficients with predictors
  computed on its own edges. Select predictors by five-fold 10 km tile CV,
  measurement-weighted median absolute relative error, weights capped at 50,
  stopping below a 0.5 percentage-point reduction. Prefer a higher-class
  segment within 20 m after a nearest low-class match. Keep configured car
  defaults unchanged; untagged urban trunk coverage is only 0.02 km.
- 2026-12-04, step 6: compare radar spot speeds to the existing model
  configuration, including its 90 km/h untagged urban trunk default. Do not
  change configuration or specification; flag the section 8.1 mismatch and
  report matched urban trunk and trunk-link limit distributions for review.
- 2026-12-03, step 6: for DVVRCE assessment, use the existing 2026 Gironde
  commune union and the 2021 physical car network; nearest-edge matches do not
  establish direction or road identity. Source choice is still open.
- 2026-12-03, step 6: assess measured speeds before choosing a fitting source;
  OSRM is a network check, not a speed reference. Section 8.1 still describes
  OSRM calibration and must be reconciled before implementing the new fit.
- 2026-12-03, step 4 J6b: retain the approved section 7.2 exceptions pending
  a spec update: for an unmatched public amenity use the median footprint of
  its type in the department; compare AZ OSM farmland by type with equal
  hectare weights, plus farmyards/buildings, and compare FF agricultural
  premises. Final outputs report selected group keys and score all-premises
  and individuals benchmarks against the EPCI total of all groups at once.
- 2026-12-02, step 4 checkpoint repair: public-site/farm-land builds and
  public/AZ comparisons, choices and allocations fingerprint only consumed
  configuration values and selected source paths. Do not certify or migrate
  legacy whole-file signatures; rebuild sources, comparisons and choices.
  Allocation signatures use only their groups' choice entries and score
  hashes, while recording the original whole-file choice hash as provenance.
  Choice commands report changed/unchanged entries against the previous file.
- 2026-12-02, step 4 allocation outputs: retain `cell_id`, `commune`, `epci`,
  `sector`, and `jobs` in the three chosen allocation Parquets; their
  cell-sector sums remain unchanged. Record the choice-file hash and selected
  method per group in each allocation checkpoint.
- 2026-12-02, step 4 outputs: do not infer commune or EPCI attribution from
  cell-level allocations or publish an incomplete validation as final. The
  approved section 7.2 exceptions remain pending a spec update.
- 2026-12-02, step 4 J5c: add full-precision scores for the three construction
  variants and choose among all FZ candidates by mean 2021/2023 commune D;
  replace only the FZ choice. If the fitted candidate wins, refit on all
  selected EPCIs for final allocation, retaining the J5c fallback hierarchy.
  This approved section 7.2 exception remains pending a spec update.
- 2026-12-02, step 4 construction comparison: keep the three added FZ
  variants in comparison-only tables. `--ignore-choice` updates restricted
  scores and validation reports without rewriting the market allocation or
  choice. The section 7.2 exception below remains pending a spec update.
- 2026-12-02, step 4 construction: for each new FZ variant (threshold
  individuals, OSM sites and fitted combination), an empty EPCI key falls
  back to all professional premises, then unthresholded individuals. Report
  allocated jobs by fallback level, variant and year. Not yet implemented.
- 2026-12-02, step 4 construction: approved section 7.2 exception pending a
  spec update: omit highway and railway construction lines; compare polygonal
  building and landuse construction areas and an additional non-negative fit
  on typeact FZ premises, all premises and individuals, with held-out EPCI
  scores and all-EPCI coefficients for final allocation.
- 2026-12-02, step 4 J4c: approved section 7.2 exception pending a spec update:
  compare a non-negative AZ fit on the five agricultural land types in hectares
  plus commune-level individuals split from the origins grid as in J2. Score
  leave-one-EPCI-out; if selected, refit on all EPCI for the final cell key.
  Report full coefficients, leave-one-EPCI-out ranges and fitted-job
  attribution to individuals alongside the existing AZ candidates.
- 2026-12-02, step 4: shared public-site contours intentionally include full
  departments for medians; agricultural clipping must select EPCI members.
  Existing signed farm products may contain extra departmental communes:
  explicitly exclude and report them before AZ fitting/allocation, without
  rebuilding land or changing the selected cross-department EPCI scope.
- 2026-12-02, step 4: implement the approved section 7.2 AZ exception using
  annual leave-one-EPCI-out scores and annual full-EPCI final fits. Farmyard
  and building source areas are separately unioned, then summed. Forest/coast
  rankings are not inferred from agricultural land; an independent source is
  needed to name the largest EPCI for each.
- 2026-12-02, step 4: the farm-land build clips OSM polygons to each selected
  2026-commune and 200 m cell before applying the approved land-type priority.
  Farmyard and farm-building areas are unioned separately per cell and commune;
  reports contain only aggregate departmental areas.
- 2026-12-02, step 4: combine `greenhouse_horticulture`, `plant_nursery` and
  `building=greenhouse` into one horticulture type, using their polygon union
  and one fitted weight. Priority is horticulture, orchard, vineyard,
  farmland, meadow. Report each of the three source-tag areas before merging.

- 2026-12-02, step 4: approved section 7.2 exception pending spec update:
  agriculture compares merged OSM land (equal area and cross-validated
  non-negative type weights), farmyards/buildings, FF AZ premises, all
  premises and individuals; select lowest two-year mean D. Agricultural keys
  fall back to all premises, then individuals.

- 2026-12-02, step 4: approved section 7.1/7.2 exception pending spec update:
  missing public variant keys use the other public source as specified, then
  all professional premises, then individuals. OSM-plus-uncovered-FF with
  one nonzero component uses and reports that component. The all-premises
  benchmark falls back to individuals; the individuals key itself must exist.
  Score each fallback within its original variant and report allocated jobs.

- 2026-12-02, step 4: approved section 7.2 exception pending spec update:
  compare OSM-only, OSM plus uncovered FF, all FF group premises across owners,
  all professional premises and individuals for OZ, PZ, QA and QB; choose
  lowest mean commune D over both years and retain the runner-up margin.
  Section 7.1 still requires a zero-key error. The pilot has positive controls
  with zero OSM-only and FF-group keys; treatment is unresolved.

- 2026-12-02, step 4: replace the previous levels error/zero rule. Parse
  numeric levels directly, average comma/semicolon lists and hyphen ranges,
  and interpret `R+n` as n + 1 (`R` as 1). Components and results must be
  within 1–60; malformed or out-of-range values are untagged and use one
  footprint. Report distinct matched buildings by case and untagged raw values.
- 2026-12-02, step 4: market checkpoints fingerprint only the configuration
  values consumed by each stage. Legacy whole-file signatures do not establish
  those values and require a one-time rebuild, not an unsafe migration.
  Public-site defaults use the observed site footprint before levels, with
  type, group and all-public departmental fallbacks. Reject defaults if the
  configured OSM clip does not cover the whole needed department. Numeric zero
  levels are multiplied as zero; malformed and negative levels are errors.
- 2026-12-02, step 4: approved section 7.2 public-tag exception: use the
  activity groups and exclusions in `config/jobs.yaml`. For a missing type
  median, use the departmental median of the group's sites, then all public
  sites; report the number of sites at each fallback level. Amenity and office
  uses take precedence over a building's own tag; a building used by multiple
  sites shares its surface equally among them. Report split buildings and
  disagreements between building and site tags. The public jobs workflow and
  these median defaults remain unimplemented.
- 2026-12-02, step 4: applying a market key choice keeps its original score
  files immutable; validate both annual score hashes and validation inputs
  instead of rewriting numerically nondeterministic comparison scores.
- 2026-12-02, step 4: approved section 7.2 exception pending spec update:
  zero-surface premises use a shared OSM building footprint, covering first,
  else nearest within 20 m, using the corresponding snapshot. Compare sector,
  typeact, their footprint variants, all professional premises and individuals;
  select the minimum mean 2021/2023 D per market group including FZ. Preserve
  the old market fallback without a choice. The prior all-premises comparison
  only included mapped `cconac`; the new benchmark includes all located
  professional premises, so its earlier D must be recomputed.
- 2026-12-02, step 4 J3: compare market allocation keys using job-weighted
  dissimilarity D = 1/2 sum of absolute commune errors divided by census jobs,
  overall and in every size class with at least 10 communes. For the two
  comparison variants, split the weight of premises without `cconac` but with
  `typeact` by premise-count shares from premises with both fields, over all
  12 mapped groups; use EPCI shares at 30 or more observations, otherwise the
  full department. The vacancy-excluded variant drops `cconlc = 'CB'` premises
  without `cconac` when no `catpro2` token is public. Leave premises without
  either field out. Report group weights added and communes with zero
  predictions where census jobs are at least 20; do not choose a key. Keep
  samples, allocations and commune-level lists in `data/interim/landgrid/`.
- 2026-12-02, step 4: split each origins cell's individuals among its communes
  using 2022 or 2024 FF main-residence shares, mapping native `idcom` from
  the metadata's COG source year to 2026. A positive-population cell without
  residences uses its 2026 contour centre; ambiguous or missing matches fail.
  Report fallback cells and population and compare EPCI and commune sums.
  The all-premises benchmark falls back to individuals if premises are absent;
  a positive control without an individuals benchmark key is an error.
- 2026-12-02, step 4: approved section 7.2 exceptions pending a spec update:
  agriculture's main comparisons are OSM farmland area per type and farmyards
  plus farm buildings; FF agricultural premises are a comparison. Unmatched
  public amenities use the departmental median footprint of their type.
  These future keys are not implemented by the premises stage.
- 2026-12-02, step 4: classify any public code in a combined `catpro2` as
  public, retain owner types in market keys, and use the first positive
  `sprincp`, `slocal`, then `stoth`. The configured two-digit division mapping
  leaves gaps unassigned, including 83; it does not validate subclasses.
- 2026-12-02, step 4 J1: correct the classification using the actual 38 census
  NA38 codes, not section-level BE/JZ/MZ placeholders. NA5 is independent
  validation; distinguish it from controls with `classification` in Parquet.
  Conserve scoped fractional controls in DOUBLE at relative tolerance 1e-9;
  disclose independent NA5 errors above 0.01 jobs and compare two-decimal
  department references within 0.005 jobs. These are rounding checks, not
  smoothing or rescaling. Noise classes are half-open and below-five includes
  zeros. New configured landgrid products supersede incorrect interim-root
  outputs; never allocate a COG split touching selected EPCIs without a rule.
- 2026-12-02, step 4 J1: read COG Excel machine headers from row 6 with
  `header=true`, binding named columns rather than inferred positional names.
  Filter the annual passage to `NIVGEO = 'COM'` before commune mapping.
- 2026-12-02, step 4 J1: group NA38 sectors as AZ; BE; FZ; GZ; HZ; IZ;
  JZ-NZ; OZ; PZ; QA; QB; RZ-UZ. Keep NA38 and NA5 as validation fields in
  the JSON summary and in the commune/EPCI control outputs. Select 2026 EPCIs
  containing a commune of the configured pilot department, then retain all
  their member communes, including members outside the department.
- 2026-12-01, step 4: for the OSM inventory, count features intersecting the
  2026 Gironde union and clip footprint areas to it. Match public nodes to
  covering building polygons and public areas to contained building polygons;
  count each matched building once per tag and in the overall levels share.
  These spatial matches are not a deduplicated establishment allocation.
- 2026-12-01, step 4: use named parameters for the Gironde boundary `COPY`
  query; the attempted positional form bound the department code as the source
  path. A synthetic GeoJSON smoke test verified the corrected query and reuse.
- 2026-12-01, step 4: replace item A's single `ST_ReadOSM` pass with three
  filtered passes (relations + pilot-bbox node ids; target and member ways;
  nodes of candidate ways + target nodes in the bbox), each checkpointed. The
  single pass joined every French feature way to every French node and
  spilled 196 GiB before failing on both snapshots. A way or relation is now a
  candidate when one of its (member) way nodes lies in the bbox, instead of
  when its bounding box overlaps it; only features crossing the whole 50 km
  margin without a vertex in it could differ. Extraction version 2.
- 2026-11-30, step 4: select national OSM snapshots by manifest ID
  `osm-{year}`, checking their source type and vintage. Do not select solely
  by vintage because neighbouring extracts share those dates.
- 2026-11-30, step 4: item A extracts each OSM snapshot in one `ST_ReadOSM`
  pass, retaining target features and geometry members for 2026 EPCIs
  containing département 33 plus the configured margin. Build and checkpoint
  candidate features separately from the clipped Parquet output. France-scale
  runtime and counts remain unverified; compile the inventory only after the
  user returns both snapshot summaries.
- 2026-11-30, step 3: pending a section 6.6 spec update, set the 2021
  `residential_change` output to Eurostat `CHG_IN + CHG_OUT` (residents whose
  2020 residence differed, whether in France or abroad), retain `CHG_OUT` as
  `residential_change_abroad`, and retain `T` as `eurostat_population`.
  Null/negative Eurostat values stay null and are counted; omit all three
  fields in 2023 because no post-2021 source is available. Configure the
  source/output field maps for reuse by the eventual 200 m output; sum the
  vintage-matched FF stocks at 1 km and derive household size/SNV mean income
  after summation. Zero-denominator ratios are null. Do not synthesize `active`
  or car-ownership fields; omit 1 km-only-inappropriate `imputed` and
  `natural_cell_id`.
- 2026-11-30, step 3: approved exception to section 6.3 step 4 pending a
  spec update: retain proportional when its pooled error is within 0.5 points
  of the better regression; otherwise select the regression with lower pooled
  error. Both regressions have the same weight form, so neither is simpler.
  Failed or over-bound regression fits still force proportional.
- 2026-11-30, step 3: approved exception to section 6.3 step 4, pending a
  spec update: clip each prediction covariate to the fitted model's observed
  training range before standardisation, including within each cross-validation
  fold. Keep mean imputation and missing indicators; report clipped-cell counts
  by modelled variable and covariate.
- 2026-11-30, step 3: approved exception to section 6.3 step 7, pending the
  user's spec update: derived census counts below configured `min_growth_count`
  in either year use département growth for the same measure, falling back to
  unit individual growth only when département growth is unavailable. The same
  approved exception covers T5c covariate clipping, if implemented separately.
  The 2023 census-growth check weights unit counts by 2022 FF main-residence
  shares inside the run's cells.
- 2026-11-30, step 3: 2023 temporal individuals use the population of main
  residences (`LOG_T4` / `DS_RP_SERIE_HISTORIQUE` /
  `DWELLINGS_POPSIZE_OCS_DW_MAIN`), matching `P21_PMEN`, not total-population
  `POP`. Scope growth diagnostics to run-cell units and retain full-input
  diagnostics separately under `national`; compare census-measure and grid
  growth for every variable.
- 2026-11-30, step 3: 2023 FF cells use the base Filosofi grid year for their
  natural-cell assignments when no target-year Filosofi grid exists. Reject
  stale 2021 composition outputs whose FF signature differs from current
  `ff_cells_2022`; rebuild composition rather than bypassing that guard.
- 2026-11-30, step 3: build the 2021-to-2023 temporal product from 2021
  composition/Filosofi controls, census 2021-to-2023 measures on stable COG
  units, 2021 FF cell-commune growth weights and 2024 FF split cells. Keep
  natural allocation as the default and report variable totals, sources and
  fallback counts beside the standard 2023 output.
- 2026-11-30, step 3: compare temporal predictions by 200 m cell using 2021
  natural boundaries. Exclude whole 2021 natural cells missing any 2019-based
  natural prediction from every product and reference; disclose exclusions.
- 2026-11-30, step 3: validate base FF cell-commune uniqueness by `cell_id`
  and `idcom`, not growth unit; distinct communes may share a stable unit
  and their main residences contribute to that unit's natural-cell weight.
- 2026-11-30, step 3: default temporal allocation grows each base natural-cell
  control by growth factors averaged across its growth units using base-vintage
  FF main residences, then reuses direct-build weights and models to split it.
  Keep the previous commune allocation selectable. Set `growth_2023: census`
  as the configured default (variant a); retain variant b.
- 2026-11-30, step 3: align sparse temporal report products to the direct
  pilot grid. Treat a missing prediction as zero only when no target FF cell
  exists; disclose excluded outside-pilot values without rescaling. Report
  full-build age-adjustment and target equal-split diagnostics as such.
- 2026-11-30, step 3: compare temporal variants a/b and the direct 2021
  composition grid on the shared pilot cell scope; reuse section-6.5
  non-imputed 200 m metrics. Count missing census commune codes only within
  pilot scope and report outside-scope census communes separately. Summarize
  age-margin adjustments before natural-cell IPF.
- 2026-11-30, step 3: temporal variant a uses commune-level 2015–2021 census
  measures aggregated to stable growth units, with the six-year geometric
  rate projected over two years; variant b uses 2021–2022 FF main residences.
  Refit 2019 composition coefficients on 2019 inputs, apply them to 2022 FF
  features, split boundary cells by FF main residences, then rescale age
  margins and run natural-cell IPF.
- 2026-11-30, step 3: derive pilot scope from each Filosofi 200 m row's
  natural identifier and commune list; cache by Parquet and pilot signatures.
  Preserve FF map semantics using materialized resolution/corner equality keys.
- 2026-11-29, step 3: retain vintage `idcom` for reporting and attach a
  stable `growth_unit` connecting configured FF vintage, previous-year and
  grid-year passage edges to 2026. A source split stays a combined unit. Select the
  previous year's COG if over 10 distinct available-partition codes are absent
  from the vintage year and over half of those occur in the previous year.
- 2026-11-27, step 3: parse five-character `lcog_geo` codes as concatenated
  in 2019 and comma-separated in 2021; retain leading zeroes and COG letters.
- 2026-11-27, step 3: cache metropolitan Filosofi sources as Parquet by
  grid year and source signature; check complete FF output signatures before
  reading inputs. Recheck real build timings after rebuilding.
- 2026-11-27, step 3: reuse the 2021 composition method choices for 2019;
  refit on 2019 without cross-validation. Fail if the choice file is missing.
- 2026-11-27, step 3: build temporal growth units as connected groups in the
  year-specific COG passage table. Sum census and Filosofi values over a unit;
  merges, splits and chains are never proportionally allocated. Apply one
  growth factor to the unit and every target commune it contains, and report
  combined-unit counts and household totals for both temporal products.
- 2026-11-27, step 3: for the temporal experiment, carry the 2021 Filosofi
  scope forward using census growth rather than absolute census margins as an
  explicit section-6.3 step-7 exception, pending the temporal test and spec
  update. Compare 2019-2021 geometric census growth and FF dwelling growth.
  Use the approved census age-band combinations, reconcile age margins to
  individuals, and split commune-crossing cells by FF main residences.
- 2026-11-27, step 3: keep the configured 80 bound on `dnbniv` as a
  plausibility check, without using `dniv`; correct section 6.3 wording later.
- 2026-11-27, step 3: apply configured per-variable method overrides before
  cross-validation choices, with the configured default as fallback. Mark
  within-model INSEE comparisons in-sample; Eurostat remains independent.
- 2026-11-27, step 3: `ind_inc` uses configured proportional individual
  weights, not regressions or method choice; retain its age-IPF margin.
  No boundary or penalized fits. Regression failures and standardized
  non-intercept coefficients above the configured bound (10) fall back
  to proportional, with fit/fold/reason in reports and choices.
- 2026-11-27, step 3: compare within-cell Poisson likelihood increments
  directly to avoid cancellation of large totals; retain the unpenalized
  conditional model and configured tolerance.
- 2026-11-27, step 3: assess within-cell Poisson convergence on the full
  conditional predictor update, not absolute coefficient changes or damped
  steps. Retain the unpenalized model and explicit failures for divergent fits.
- 2026-11-27, step 3: compare proportional, composition and within-cell
  predictions on the same non-imputed validation cells, grouped by natural
  cell; originally, within 0.5 percentage points, choose the simpler method
  (superseded by the 2026-11-30 method-choice exception above). Do not adopt the
  experimental method until the real cross-validation results are reviewed.
- 2026-11-27, step 3: keep the section-6.3 direct second-home rule. Adding
  non-vacant dwellings that are neither owner-occupied nor let improves totals
  but worsens median commune ratios to the census: 185% to 239% in 2022 and
  118% to 184% in 2024. The extra category's `T` counts change from 18,067
  to 6,411 and its `B` counts from 1,184 to 11,157 across vintages.
- 2026-11-27, step 3: the within-natural-cell regression is an experimental
  exception to section 6.3; retain the proportional benchmark and leave the
  specification unchanged pending results.
- 2026-11-26, step 3: test direct counterpart weights and individual-offset
  age and standard-of-living regressions as an experimental override of
  section 6.3; retain proportional downscaling as the benchmark and leave
  the specification unchanged pending validation.
- 2026-11-26, step 3: for section-6.5 density, use the full 1 km² cell area
  when Eurostat `LAND_SURFACE` is null or non-positive. Retain unmatched
  200 m validation cells and matched cells with unavailable populations in
  separate density classes; exclude unavailable population from 1 km totals.
- 2026-11-26, step 3: section-6.5 density strata use Eurostat population
  divided by `LAND_SURFACE` when positive; median absolute relative errors omit zero
  references, but the tolerance share includes them and requires exact zero
  predictions. The equal-split baseline predicts zero when no main-residence
  cell exists in a natural-level cell.
- 2026-11-26, step 3: adopt `hybrid_2024` for 2021 and 2022 under section 6.3.
  Join 2024 `rppo_rs` by `idlocal`; settled `RS`/`RPPO` override the earlier
  status and other/missing statuses use the vintage's own `proba_rprs`.
  Default hybrid builds use `data/interim/landgrid`; `own` comparisons use a
  separate output directory. 2024 remains `own`.
- 2026-11-25, step 3: use the verified 2023 census selectors in
  `config/origins.yaml`: commune historical series `LOG_T1` /
  `DS_RP_SERIE_HISTORIQUE`, with the four `TAB_MEASURE` mappings documented
  in `docs/data/census_dossier_complet.md`.
- 2026-11-25, step 3: keep 2021 and 2022 second-home classification in
  `proba_rprs = 'RS'`, and 2024 in `rppo_rs = 'RS'`; recent transfers remain
  main residences with `AC` or `MR` as a separate flag. Leave the section-6.3
  step-7 second-home rescaling coefficient unconfirmed in config.
- 2026-11-25, step 3: follow sections 6.2-6.3 for Fichiers fonciers locations
  (`X`/`Y`, EPSG:3035) and the vintage-specific occupied-stock fields
  (`proba_rprs` for 2022, `rppo_rs` for 2024).
- 2026-11-25, step 3: document restricted Fichiers fonciers using aggregate
  counts only; section 6.3 defines the occupied-stock rule and field meanings.
- 2026-11-25, step 3d: write an `idcom` commune aggregate beside each FF cell
  aggregate. Rank recent-transfer variants by the mean normalized absolute
  count error for main residences and second homes; suppress displayed counts
  below 50.
- 2026-11-24, step 6: disable calibration by default (`reference: none`).
  Preserve and report last values of stalled or iteration-limited fits, flag
  bounds and omit unfinished holdout metrics rather than claiming convergence.
- 2026-11-24, step 6: calibrate against the configured named reference; OSRM
  is an exploratory network check, not a speed reference. Exclude and count
  pairs outside the provisional cutoff; if rerouting exceeds the fitted cutoff,
  exclude those pairs from the refit and all holdout metric stages.
- 2026-11-24, step 6 OSRM: retain NoRoute/NoSegment as completed outcomes
  without replacement; report them by stratum and exclude them from metrics
  and fitting. Exclude successful routes with either endpoint snapped over
  25 m, report snapping distributions, and retain prior raw responses.
- 2026-11-24, step 6: fit one realism factor per highway class with the
  supplied class-group bounds. Estimate log-ratio Jacobian covariance and
  iteratively fix the most imprecise or unidentifiable parameter to its
  provisional value until the remaining standard errors satisfy the limit.
  Refit once after rerouting; evaluate its holdout on those fixed paths.
- 2026-11-24, step 6: report signed model-minus-OSRM bias and mean signed
  relative time error; exclude routes not settled by the configured Dial
  cutoff from metrics while reporting their counts in each stratum.
- 2026-11-24, step 6: assign an origin the nearest classified car edge within
  500 m, with edge-key tie-breaking; beyond that distance use rural. Report
  tagged, density-derived and fallback shares for distinct sampled origins.
- 2026-11-24, step 6: serialize OSRM queries with an OS lock and retain the
  last request timestamp across restarts. Store all raw HTTP responses with
  UTC dates; resume only structurally valid successful routes. Do not follow
  redirects, which could bypass the request interval.
- 2026-11-24, step 8: select Dial in `config/search.yaml`; the 1,000-origin
  pilot benchmark found it faster in car, bike and foot. Heap remains available.
- 2026-11-24, step 8: graph version 2 keeps class and speed-bucket changes
  as contraction boundaries and stores ordered zero-based directed-edge row
  positions from the exact source Parquet; replacing that file requires a rebuild.
- 2026-11-24, step 8: compute requested road-class and speed-bucket path times
  in a compiled pass over the settle order after searching, rather than in the
  heap loop. Dial uses configured 0.1 s rounding; the heap retains float costs.
  For shortest-path costs, the rounding-error bound uses the greater edge count
  of the rounded-optimal and float-optimal paths, since their routes can differ,
  plus one half-resolution allowance if a source offset is rounded.
- 2026-11-24, step 8: queue ties use insertion order in both variants, so
  rounded searches agree on predecessors and secondary path weights. The
  benchmark selects no production queue; it reports the faster variant.
- 2026-11-24, step 8: save each mode graph as an uncompressed `.npz`
  containing int64 OSM node ids and offsets, int32 neighbour indices,
  float32 time/secondary weights, and the same arrays for the transpose
  (transpose arrays superseded by version 2 above).
  Keep the reference-mass bike energy total plus its per-kilogram, drag,
  pedalling and step-walking components so edge energy can be recomposed
  for another body mass without rebuilding.
- 2026-11-24, step 8: contract only unkept physical degree-2 nodes whose
  two incident links permit a continuous direction (both bidirectional, or
  one incoming and one outgoing). Keep signals, tagged/multi-way junctions,
  mixed-road-class nodes and nodes with more than two neighbours; leave an
  unanchored degree-2 cycle intact.
- 2026-11-24, step 6b: keep the Géovélo comparison out of edge builds and
  generate it with a standalone command. Match 5 m length-weighted samples to
  the nearest same-family OSM line within 15 m. Count generic lane tags on
  both sides; count designated paths once and report other car-free bike paths
  separately. Keep the comparison-only OSM classifications out of routing.
- 2026-11-24, step 6b: validate `geovelo-2022` inside the configured pilot
  department only. Map `ame_d`/`ame_g` to the four existing bike families;
  count non-empty unmapped and explicitly null-mapped values as excluded.
  Count each amenagement side and OSM `cycleway:left/right/both` once, but
  count a two-sided separated feature or a separate OSM `highway=cycleway`/
  `highway=path` geometry once. Match clipped Géovélo length to the union of
  same-family OSM buffers at the configured 15 m tolerance.
- 2026-11-24, step 6b: smoothing sensitivity is report-only and recomputes
  from saved raw way elevations; 0 m means no smoothing and 50 m is required
  for the map and ranked lists. Assign each directed car edge to the
  10 km EPSG:3035 tile containing its endpoint midpoint, with tile id
  `floor(northing / 10000) * 100000 + floor(easting / 10000)`. Rates use
  complete directed edge lengths. Optional flat/hilly tile-id lists each
  aggregate their selected tiles into a reference-zone curve.
- 2026-11-24, step 6b: load node coordinates, raw elevations and endpoint
  tags once, then use sorted node-id indexes and Arrow list offsets for active
  segment inputs. Remove the per-batch node join/window query, preserve the
  cost formula and timing categories, and invalidate active/joined checkpoints
  while retaining the independent car-cost checkpoint.
- 2026-11-24, step 6b: user approved section 9.7 rider power based on
  effective grade `i + (Crr_surface - Crr_paved)`; force balance retains
  physical grade and paved speeds are unchanged. Spec wording will follow.
  Stairs use raw node elevations, at least flat-walking time, and walking
  cost for bikes pushed; riding energy components are null on bike steps.
  Remaining positive-length zero speeds are reported as errors with null
  edge costs. This supersedes the earlier zero-speed decision below.
- 2026-11-24, step 6b: retain the configured power/force model for zero-speed
  bike segments. Count and diagnose them, and null their edge time and energy;
  do not invent a minimum speed. Paved fallback surfaces are configured for
  platform, steps, corridor and each bike-infrastructure class.
- 2026-11-24, step 6b: retain elevation enrichment of edge and node tables;
  write costs separately by directed edge key, with versioned checkpoints for
  car, active and joined outputs. Report class speeds as directed length
  divided by travel time, and urban shares on directed car length.
- 2026-11-23, step 6b: smooth each way's interpolated profile by the
  distance integral of its piecewise-linear elevation over a centred window.
  Extend endpoint slopes to preserve uniform grades; do not bridge missing
  samples. The configured 50 m window remains `TODO(confirm)`.
- 2026-11-23, step 6b: keep terrain samples on nodes and store bridge/tunnel
  interpolation per way and node sequence, with directed copies on edges.
  Active costs require those profiles. Report complete treated way lengths
  once per structure type, independent of mode and direction.
- 2026-11-23, step 6b: clip non-stair walking and bike grades to their
  respective configured ranges in active costs, preserving physical climb.
  Report directed segment counts and lengths by mode and OSM highway class;
  rank affected edges by full directed-edge length and show the signed grade
  with greatest magnitude. Produce the same diagnostics at elevation time,
  before costs; the report limit is configured.
- 2026-11-23, step 6b: section 9.7 stop time means additional time beyond
  the cruising time already included in the ride: v/(2*a_dec) +
  v/(2*a_acc), plus expected wait. Stop energy stays unchanged; the user
  will align the spec wording separately.
- 2026-11-23, step 6b: keep sampled node elevations on `nodes.parquet` so
  active-mode costs can use every ordered segment's grade. Write walk/bike
  costs separately by directed `edge_key`; keep incomplete profiles null and
  count them rather than substituting an edge-average grade. Store cycling
  energy as per-kg work, drag and unloaded pedalling components so each term
  follows section 9.7's mass dependence.
- 2026-11-23, step 6: retain ellipsoidal ordered-line segment lengths;
  pairwise lag was slower on replicated Monaco data. Materialize narrow
  per-way/segment intermediates without changing the edge schema.
- 2026-11-23, step 6b: retain the requested 0.5%-grade bike speed grid
  and refine interpolated speeds with vectorised force balance: plain linear
  interpolation exceeds the requested tolerance at cap/coasting transitions.
  The user-supplied caps and tolerances are provisional `TODO(confirm)` values.
- 2026-11-23, step 6b: exclude cost-only speed settings from extraction as
  well as edge-build signatures; this changes old extraction signatures once.
- 2026-11-23, step 6b: per request, apply configured low-speed caps only
  without maxspeed; treat rural trunk/primary as dual carriageways only for
  explicit `oneway=yes`, and count signalised crossings only as signals.
  The new speed caps and per-control delays remain `TODO(confirm)`.
- 2026-11-23, step 6b: flatten BD ALTI raster tiles at department level,
  rejecting duplicate basenames before extraction. Native Windows tar lacks
  `-s`, so group listed tiles by nesting depth and use `--strip-components`
  with tile-only file lists. Keep short staging folders and extended-length
  Windows cleanup; preserve old nested/stale output rather than overwriting it.
- 2026-11-21, step 6b: select BD ALTI archives by intersecting department
  commune contours with the configured, buffered pilot geometry, rather than
  assuming a fixed neighbour list. Store elevations and directional profiles
  directly on `edges.parquet`; transform node coordinates from EPSG:3035 to
  the raster CRS EPSG:2154 before sampling. The elevation report separates
  nodes outside all tile footprints from no-data interpolation results.
  Windows `tar` 3.8.9 listed the configured 7z archive, so no `py7zr`
  dependency was added; extraction was not run per the task instruction.
- 2026-11-21, step 6b: store car costs in a one-to-one directed-edge
  `car_costs.parquet`, separate from geometry/elevation. `maxspeed` takes
  precedence over provisional class/context defaults; untagged contexts use
  a fitted length-weighted road-density threshold, and each directional
  control plus qualifying to-node contributes a configured delay. All
  provisional speeds, realism factors, density settings, delays and bucket
  bounds remain `TODO(confirm)` in `config/network.yaml`. Exclude car-speed
  settings from the edge-build cache signature so tuning them cannot replace
  already-enriched edges.
- 2026-10-19, step 11, the spec 09 replacement flagged below (2026-10-19,
  step 7 second round) is resolved: the user confirmed `docs/spec/09_trip_legs_energy.md`
  (commit `76e5260`, "Spec 9: bike descents, e-bike rider share,
  passengers, EMP test design") is now committed on `main` and contains
  the file this project treats as section 9's authority, including its
  9.9 re-estimation steps and the EMP test design referenced by step 11.
- 2026-10-19, step 7, `docs/spec_v10_changes.md` (referenced by the task)
  was not committed to the repo; the user pointed to the untracked
  `docs/spec/spec_v10.zip`, which contains it plus every changed spec
  file since version 8. Diffed `09_trip_legs_energy.md` between the
  current tracked copy and the zip's version: the only change is one
  sentence in 9.8 (congestion now comes from BPR functions on the
  reduced network, section 12, rather than an out-of-equilibrium loop),
  which does not affect any formula of 9.1-9.8 implemented here. The
  spec files were not committed (out of scope: v10 also touches 8, 11,
  12, 13, 14, 15, unrelated to this step), and `docs/spec/09_trip_legs_energy.md`
  (version 9, already tracked) was left unmodified since its section 9
  content is identical in substance to v10's.
- 2026-10-19, step 7, the section 9.5 PT-ride formula's three rates
  (`r_sit`, `r_relaxed`, `r_restless` = 1.5, 2.6, 6.7 kJ/min) are pinned
  to the literal KH figures in `config/energy.yaml`'s `pt_ride` block,
  not switched by the configured `rate_set`: the spec tags all three
  "(KH)" and the Compendium has no restless-standing equivalent. The
  general `activity_rates` table (sitting, standing, driving) does
  switch between KH and Compendium, since section 9.2 gives both for
  those.
- 2026-10-19, step 7, added `mobgrid/energy/checks.py`
  (`python -m mobgrid.energy.checks --out <dir>`), a verification command
  producing 10 PNGs plus a Markdown check table, built only from
  `rates`/`walk`/`bike`/`legs`' public functions. Provisional scenario
  values requested by the user (bike power sets A/B, `v_max,desc`,
  terminal-leg times, bus/metro/car parameters, trips per day) live only
  in `checks.build_provisional`, never in `config/energy.yaml` (which
  keeps its `null`/`TODO(confirm)` placeholders). Notable modelling
  choices, documented in the generated report's own "Modelling notes"
  section: (1) e-bike figures reuse bike set A's rider power profile
  plus the configured pedelec assist factor, so rider effort does not
  fall with more assistance in this simple model (flagged explicitly by
  two F3 COMPARE rows against the Compendium's light/high-support MET
  values); (2) F4's e-bike roll/climb/stops/drag split is computed at
  the e-bike's own (faster) speed divided by the same efficiency, as if
  unassisted, overstating the rider's real cost (F3's rider-only split
  is the correct one); (3) PT legs in F7/F8/F9 use an illustrative
  400 m each-way access/egress walk (not given by the task) and an
  implied load factor `1/(1-standing_share)` from section 9.5's
  first-phase standing shares; (4) F9-B's "train" mode reuses the metro
  chain's terminal legs with its own seated rate, per the task's "Train:
  metro terminal legs"; (5) bike/car stop and parking-search durations
  count only energy, not an added time cost (section 9.7's stop-time
  formula needs signal-timing data not configured). Ran
  `python -m mobgrid.energy.checks --out docs/data/step7_energy` once:
  27 PASS, 0 FAIL, 9 COMPARE; committed the 10 PNGs and the check table.
  Added `tests/mobgrid/energy/test_checks.py` (smoke test: runs the
  command into a tmp dir, asserts 10 PNGs, the report file, and no
  `FAIL` table row). `matplotlib` added as a `dev` dependency
  (`uv add --dev matplotlib`).
- 2026-10-13, long-running job policy (task A), appended the user's exact
  instructions to [.github/copilot-instructions.md](../.github/copilot-instructions.md),
  ignored `logs/`, and configured pytest to exclude `pilot` tests by default.
  National extraction and real calibration must be run by the user, with
  resumable checkpoints, dated logs and summaries. Task B's relation-based
  GTFS rebuild is planned only; implementation awaits approval. Validation:
  Ruff clean; default pytest run reports 155 passed and 2 pilot tests
  deselected in 16.93 s. The PowerShell tool reported a separate wrapper
  `SetShouldExit` error after both commands completed successfully.
- 2026-10-13, step 0 method change (user-approved override of section 5.6),
  replace the failed stop-only rule with **OSM route-relation matching by
  normalised name first, then by geometry**, followed by spatial verification
  of the matched portions. Route decisions use the most-travelled pattern on
  the reference date, not the worst pattern. Name matches use network/operator
  tags as tie-breakers; geometry-only matches are `kept-renamed`. Tram, metro
  and rail are cut at uncovered ends before theta; buses and ferries are only
  kept or dropped. Networks below 50% relation coverage are `not-testable`.
- 2026-10-13, step 0 extraction, use DuckDB `ST_ReadOSM` in three filtered
  passes preserving `refs`, `ref_types` and `ref_roles`; no new dependency.
  Cache relation, member, way and stop/platform Parquet under
  `data/interim/osm_pt_routes/{date}`. DuckDB is capped at 60% of physical RAM
  and spills under `data/interim`. Each dated run checkpoints completed
  Parquet stages and writes the required log and summary.
- 2026-10-13, step 0 scoring, calibrate each family over r, k, theta and the
  minimum geometry share. Report known-case precision/recall/F1 and exact
  outcomes separately from the false-change rate among all other test-area
  routes presumed unchanged; exclude `not-testable`. Rank exact known outcomes
  first, then F1, then the lower false-change rate. Recommendations remain
  `TODO(confirm)` until the user runs the real calibration.
- 2026-10-13, step 0 synthetic validation, Ruff is clean and the default
  pytest run reports **174 passed, 2 pilot tests deselected in 23.26 s**.
  Synthetic fixtures cover normalised name matching, network/operator
  tie-breaking, E/F-style geometry renaming, construction exclusion,
  cut-before-theta, main-pattern selection, bus/ferry no-cut decisions,
  low-coverage `not-testable`, track-qualified fixed-guideway fallback,
  known-case/false-change scoring and confirmed-only scenario edits. The
  Luxembourg smoke was subsequently run; no download, pilot, calibration or
  national job was run by Copilot.
- 2026-10-13, step 0 smoke check, the Luxembourg 2024 extraction validates the
  three-pass DuckDB schema: 690 relations (644 bus, 44 train, 2 tram), 100% of
  the 79,404 member ways with a geometry and 100% of the 19,111 member stops
  with coordinates. `process_peak_memory_bytes` returned nothing because
  `GetCurrentProcess` kept ctypes' default `c_int` result type, truncating the
  64-bit pseudo-handle so `GetProcessMemoryInfo` failed with
  `ERROR_INVALID_HANDLE`; the handle is now typed `c_void_p`. A clean rerun
  took 6.6 seconds and peaked at 0.71 GiB. Linear compressed-input runtime
  estimates are 11.2 minutes for France 2022 and 12.1 minutes for France
  2024. The corresponding 71.24 and 77.46 GiB memory figures are conservative
  upper bounds, not forecasts: most work streams, while DuckDB is capped at
  60% of RAM and spills to disk. On this 31.64 GiB PC, the verified runtime
  settings are a 19.0 GiB memory limit, 12 default threads and spill directory
  `data/interim/osm_pt_routes/_duckdb_temp`.
- 2026-10-13, step 0 resumability, OSM extraction publishes each Parquet
  stage atomically and skips existing stages. GTFS ZIP tables are extracted
  atomically and reused. Calibration checkpoints every completed parameter
  point to
  `data/interim/gtfs_rebuild/calibration_scratch/calibration_grid_tables.pkl`
  and invalidates that checkpoint when the grid or table-precompute signature
  changes; the final result pickle is reused on rerun.
- 2026-10-13, step 0 contour repair, the first full calibration stopped while
  unioning the national commune contours for rail coverage because an invalid
  overseas polygon had a hole outside its shell. Both EPCI and national
  coverage unions now apply DuckDB `ST_MakeValid` to each source geometry
  before aggregation. A synthetic multi-commune regression reproduces the
  original `TopologyException` before the fix and verifies inside/outside stop
  filtering afterwards. The long calibration was not rerun by Copilot.
- 2026-10-14, step 0 table calibration, replaced the repeated Python scan of
  national relation geometry. The pipeline first keeps one main pattern per
  route reaching a test EPCI, plus known cases. DuckDB then bbox-prefilters
  same-mode relations within 1 km of individual pattern stops and writes
  persistent pattern, name-match and stop/relation-distance Parquet tables.
  Exact spatial distances are computed once up to the largest radius; the
  complete grid is evaluated from scalar tables in one DuckDB query. Every
  point is still logged and atomically checkpointed, using a new cache format
  that cannot reuse the two points from the abandoned geometry-loop run.
- 2026-10-14, step 0 Sète benchmark, a clean subset run retained 22 main
  patterns and completed in 66.6 seconds. Spatial precompute took 31.6 seconds
  (3,344 candidate relations, 3,784 distance rows, 49 name rows); all cached
  route outcomes for the 405-point grid took 0.6 seconds, and scoring,
  per-point logging and checkpointing took about 2.8 seconds total (about
  0.007 seconds per point). The subset produced 44 route/date outcomes and did
  not update national chosen parameters or candidates.
- 2026-10-14, step 0 first full national run, completed in 16m 27s (one-time
  spatial precompute 9.7 min over 647 reduced patterns, 185,724 candidate
  relations, 177,158 distance rows; the full 405-point grid itself in 5.1 s).
  Known-case metrics were strong (bus/ferry F1 1.00, metro/rail F1 1.00, tram
  F1 0.92), but the bus/ferry false-change rate was 30-73% at *every* grid
  point, never below 32.63%. Traced to TBM bus line "1" (name-matched
  correctly, ref "1"): 34 of 50 stops sit 0.4-7 m from the matched relation
  (near-perfect), but 16 of 50 have no relation way/stop within the largest
  calibrated radius (100 m) -- a genuine OSM bus-route mapping-completeness
  gap, not a matching bug. 516 candidates were written, overwhelmingly bus.
- 2026-10-14, step 0 BHNS/express decision (section 5.6, user-approved),
  given the bus mapping gap above: bus and ferry are never auto-applied to a
  past state; `PtChangeCatalogue.changes_after`/`removed_route_keys` read
  only `confirmed` by default (Express G 901, H 911/912, Sète A). BHNS/express
  routes are the one exception -- identified by `Express`, `BHNS`,
  `Liane(s)`, `Chronobus` in the GTFS short/long name or `route_desc`
  (`classify_bhns`) -- and are verified like a tram: cut at uncovered ends
  before theta, using dedicated bus infrastructure in OSM
  (`highway=busway`/`bus_guideway`, `busway=*`, `lanes:bus=*`, excluding
  construction/proposed) instead of the plain kept/dropped bus rule. This
  required two new `ways.parquet` columns (`busway`, `lanes_bus`);
  `extract_osm_pt_routes` now detects a cache missing them and rebuilds only
  `ways.parquet` from the already-cached `ways_raw`/`nodes_raw`/`members`
  stages (verified on a Luxembourg smoke rerun: all five other stages
  skipped, `ways.parquet` rebuilt from cache in about 3.6 s, no PBF rescan;
  confirmed real `busway`/`lanes:bus` tag values and one `highway=bus_guideway`
  way present). The France 2022/2024 route caches still predate these
  columns and must be re-extracted by the user (same command as before; both
  dates needed, since the dated caches are unioned and must share a schema).
- 2026-10-14, step 0 France ways.parquet rebuild, the user reran both dated
  extractions; as expected, the four PBF-scan stages were skipped and only
  `ways.parquet` was rebuilt from cache, with no PBF rescan. The Luxembourg
  smoke's "a few seconds" estimate for this step was wrong at national scale:
  the final join/aggregate over millions of ways and their points is not
  input-size-independent, and it took about 32 minutes for 2022
  (2,337,542 ways) and about 2h 37min for 2024 (3,004,246 ways). Both caches
  now carry real `busway`/`lanes_bus` data: 2022 has 1,212 `highway in
  (busway, bus_guideway)` ways, 14,329 `busway=*` ways and 1,707
  `lanes:bus=*` ways; 2024 has 6,827/17,944/2,660 respectively.
- 2026-10-14, step 0 checkpoint-invalidation bug, the first `calibrate` rerun
  after the ways.parquet rebuild silently reused the pre-BHNS results pickle
  and skipped recomputation entirely: unlike the relation-table precompute
  and grid checkpoints, the top-level `--results-pickle` had no input
  signature, only an "if the file exists, load it" check. Fixed with
  `_calibration_run_signature`, hashing the config, the GTFS
  inventory/sources/contours files and every OSM route cache file's size and
  mtime, stored alongside the pickle as `*.signature.json`; a changed
  signature (such as a rebuilt `ways.parquet`) forces recomputation. A
  synthetic regression proves the signature changes when a route-cache file
  is rewritten and is stable otherwise. The real calibration still needs to
  be rerun by the user with this fix in place.
- 2026-10-14, step 0 second full national run (with the signature fix, BHNS
  rule and new `ways.parquet` columns in effect), completed. Precompute took
  about 40 minutes this time (185,724 candidate relations, 177,495 distance
  rows, up from 177,158 -- the extra per-way BHNS in-service `CASE` adds real
  cost at this scale) versus 9.7 minutes before; the grid itself still only
  11.5 s. Known cases stayed strong (bus/ferry F1 1.00 incl. both Bordeaux
  Express cases now correctly "dropped" both dates; metro/rail F1 1.00; tram
  F1 0.92 unchanged). The bus/ferry false-change rate is still high (70.35%
  recommended), confirming the 2026-10-13 finding: this is an OSM
  bus-route-mapping-completeness limitation BHNS treatment cannot fix for
  ordinary bus lines, which is why bus/ferry are never auto-applied (decision
  above). `classify_bhns` correctly flagged 16 real routes from GTFS names,
  including TBM's "Lianes N" convention and the three confirmed Express
  lines (901, 911, 912) plus TCL's "98EX ... (Express)"; two TBM Lianes show
  0% of stops on dedicated bus infrastructure (OSM simply has none mapped for
  those lines). `config/pt_changes.yaml` now has 50 `to_review` (2 BHNS) and
  468 `not_applied` candidates from real post-BHNS data, replacing the
  provisional migration; `docs/data/step0_gtfs_rebuild.md` is current (the
  stale banner was naturally overwritten by the real `write_report` run).
- 2026-10-14, step 0 rail score-aliasing bug, `chosen["rail"]` literally
  copied metro's `GridPoint` (rail reuses metro's r/k/theta/geometry_share
  since section 5.6 has no labelled rail known case), which also copied
  metro's *score* -- unlike ferry (genuinely merged into the "bus" family
  everywhere, so aliasing `chosen["ferry"] = chosen["bus"]` is correct),
  rail is a distinct, separately-evaluated family, so the report's "rail"
  row silently showed metro's 9/9 known cases and 0.00% false-change rate
  instead of rail's own. Fixed: rail's score is now recomputed from rail's
  own routes at metro's chosen parameters. A synthetic regression (distinct
  metro-kept vs rail-dropped routes) proves the two scores differ and
  `chosen["rail"].score is not chosen["metro"].score`. The real rail false-
  change rate is **33.51%** (65 of 194 presumed-unchanged SNCF routes cut or
  dropped), not the reported 0.00%; patched directly into the cached
  results pickle/report/`pt_changes.yaml` (pure recomputation from already-
  cached `final_routes`, no rerun needed) and reverified: Ruff clean, 193
  tests pass.
- 2026-10-14, step 0 false-change detail for tram/metro/rail at the
  recommended point: metro has 0 presumed-unchanged routes (IDFM/STAR
  Rennes are restricted to known-case metro lines only, so every metro
  route is a known case); tram has 20 presumed-unchanged, 2 flagged (`tcl_lyon`
  `T4`, both dates, `cut`, 100% covered after cutting -- a real end
  extension, not a mapping gap); rail has 194 presumed-unchanged, 65 flagged
  (mostly SNCF TER/TGV/OCESN routes, `cut` or `dropped`, shares from 0% to
  100%), consistent with rail inheriting metro's strict `geometry_share=0.7`
  threshold on routes it was never calibrated against.
- 2026-10-14, step 0 tram known-case failures (2 of 8, giving F1 0.92): (a)
  `bordeaux_tram_f_rename` (route 164/F) is `cut` at both dates, not the
  expected `kept-renamed`: 11 of its leading stops are not within range of
  the matched relation "A" at either date (100% covered after cutting), so F
  apparently extends beyond old A's historic tracks at its start, unlike E
  (163), which is fully covered (0 stops cut) at both dates. (b)
  `bordeaux_tram_a_airport` (route 59/A) is `kept` in 2022 (100% covered, no
  cut) against an expected `cut`: OSM's "A" relation already carries the
  full route geometry to the airport in the 2022-01-01 extract, suggesting
  the track was mapped (or physically built) before the line's commercial
  opening date used to set the known-case expectation. Both read as likely
  mislabelled known-case assumptions (an OSM-vs-GTFS evidence question,
  not a pipeline defect) rather than matching/verification bugs, pending the
  user's confirmation of Bordeaux's actual track history.
- 2026-10-14, step 0 TBM line 05/Liane 5 investigation and rejection,
  flagged `dropped` in 2024 only (to_review). Confirmed **not** a ref-
  normalisation issue: GTFS `route_short_name` "5" matches OSM `ref` "5"
  exactly in both dated extracts (matching always uses `route_short_name`,
  never the zero-padded internal GTFS `route_id` "05"); a repo-wide audit
  found zero `route_short_name` values with a leading zero in any test
  network, so `normalise_ref` needed no change and nothing else is affected.
  Root cause: OSM gained two additional `ref='5'` relations by 2024
  (16438549/16438550, "Lianes 5 -> Villenave-d'Ornon Courrejean", alongside
  the original 2425811/2425812 "-> Piscine Chambery") -- a genuine route-
  variant addition, not a mapping error. Because "05"/"Lianes 5" is BHNS-
  classified, coverage only counts `busway`/`lanes:bus`-tagged ways, which
  are sparsely mapped here: 2022 barely passed (a 3-stop remnant, 100%
  covered after cutting, just clears bus's `theta=0.9`) and 2024 falls to
  66.7% (4/6) after cutting. Added `PtChangeCatalogue.rejected` (with a
  `notes` field) for candidates a reviewer has confirmed are false
  positives; `_write_review_lists` now excludes `confirmed` *and*
  `rejected` route keys so they are not re-surfaced on a rerun. TBM 05 was
  moved from `to_review` into `rejected` with the finding above recorded.
- 2026-10-14, step 0 "relations give identity, tracks give coverage"
  decision (user-confirmed field corrections): known cases were wrong, not
  the pipeline. Line F opened 2025-12-06 (did not exist 1 Jan 2022/2024;
  `expected_2022`/`expected_2024` corrected from `kept-renamed` to `cut`,
  kept only on stops served by whatever line's tracks were in service that
  date); tram A ended at Merignac Centre on 1 Jan 2022, with the airport
  branch opening in 2023 (its `cut`/`kept` expectation was already correct).
  For tram, metro and rail only, coverage now checks any in-service
  same-mode relation's ways on that date, not only the one(s) selected as
  the route's identity match (`track_covered`, new CTE in
  `_bulk_evaluation_sql`; bus/ferry unchanged). A synthetic regression
  proves a stop is covered via an unmatched same-mode relation's track. Also
  added, defensively: ways whose `opening_date`/`start_date` (full ISO or a
  bare year) is after the snapshot date are excluded from `in_service` and
  `bus_lane_in_service`; the SQL checks column existence first, so older
  caches without these columns keep working unchanged (two new regression
  tests in `tests/mobgrid/pt/test_relation_tables.py`, a new module).
  Inspected the Bordeaux tram A airport-branch ways in the 2022-01-01
  `_stages/ways_raw.parquet` (the raw OSM tags, not just the narrower
  `ways.parquet` columns): none of its 207 member ways carry `construction`,
  `opening_date` or `start_date` at all, so this specific case is a genuine
  OSM-data gap (the track was mapped as ordinary `railway=tram` well before
  the 2023 opening), not something the new filter or a re-extraction can
  fix; `ways.parquet` still needed the two new columns added regardless (for
  other lines), bumping its required-columns set again -- a further France
  re-extraction (both dates, reusing cached stages, no PBF rescan) is
  optional and only given below if wanted, not run automatically.
- 2026-10-14, step 0 re-score from cached tables (no re-extraction), only
  the grid-evaluation SQL changed (track_covered), so re-scoring reused the
  existing `relation_tables` precompute cache directly via
  `calibrate_relations`, skipping GTFS/EPCI reloading entirely (a few
  seconds, not minutes). Result: tram known cases improved from 5/8 to
  **7/8** (F1 0.92, only the Merignac/airport OSM-data gap above remains
  wrong) and tram's false-change rate dropped from 10.00% to **0.00%**
  (zero of 20 presumed-unchanged routes now wrongly flagged). Rail's
  false-change rate dropped from 33.51% to **17.01%** (33 of 194
  presumed-unchanged SNCF routes still cut or dropped, mostly `cut` with
  a wide range of post-cut shares -- a remaining, smaller OSM rail-mapping
  gap). Metro was unchanged (9/9, 0 presumed-unchanged, already restricted
  to known-case lines only). `config/gtfs_rebuild.yaml`'s `chosen` block
  did not need updating: every family's recommended `r_m`/`k`/`theta`/
  `geometry_share` came out identical to before the fix.
- 2026-10-14, step 0 rail default-kept and its own review cap, rail is
  policy-equivalent to bus (`changes_after`/`removed_route_keys` already
  only ever read `confirmed`, regardless of family). `_write_review_lists`
  now computes `to_review` per family: bus/ferry combined keep their top-50
  BHNS-then-trips cap; rail gets its own top-30-by-trips cap (no BHNS
  concept), so it never competes with bus for the same 50 slots. In
  practice no SNCF candidate currently reaches `to_review`: the network's
  own OSM relation-match coverage is only 59% (2022) / 56% (2024), below
  the shared 90% eligibility gate, so all 63 SNCF candidates land in
  `not_applied` -- correct and expected, not a bug; the per-family cap will
  bind once SNCF's coverage improves or another rail network is added.
- 2026-10-14, step 0 candidate review reduction (section 5.6 point 3), the
  flat 516-candidate list is replaced by `to_review` (candidates whose
  network has >=90% OSM relation coverage on every date they were flagged,
  ranked BHNS/express first then by reference-date trips, capped at 50) and
  `not_applied` (every other candidate, with full evidence, never auto-
  applied). `config/pt_changes.yaml`'s existing 516 candidates were migrated
  into `not_applied` as a provisional bucket (schema-valid, nothing deleted),
  since they were computed before BHNS classification existed and must be
  regenerated by a fresh `calibrate` run to be correctly re-split.
  `docs/data/step0_gtfs_rebuild.md` is marked stale for the same reason.
- 2026-10-14, step 0 past-state sensitivity (section 11.4), added
  `PtChangeCatalogue.removed_route_keys(state_date, sensitivity=...)`:
  `"confirmed"` (default) subtracts only confirmed edits; the future past-
  state builder can pass `"confirmed_and_candidates"` to additionally drop
  every candidate (`to_review` or `not_applied`) whose outcome on that date
  is `dropped`, for sensitivity testing; `kept-renamed` candidates are never
  removed, since they describe a route kept on a different alignment.
- 2026-10-14, step 0 open limitation, the bus/ferry false-change rate (above)
  means neither the bus/ferry `chosen` calibration values nor a bulk
  `not_applied` candidate should be trusted as ground truth without manual
  review; the BHNS/90%-coverage changes reduce but do not eliminate this,
  since most French bus lines are not BHNS and OSM bus-route mapping
  completeness cannot be improved from this project. Validation: Ruff clean;
  188 tests pass, 2 pilot tests deselected.
- 2026-10-14, step 0 opening_date re-extraction impact check (read-only), the
  user re-extracted both France ways.parquet caches with the opening_date/
  start_date columns. A national scan found only 81 (2022-01-01) and 68
  (2024-01-01) ways nationwide with an `opening_date`/`start_date` after
  that cache's own snapshot date; of those, the only tram/metro/rail
  relations affected are TER P53 (Hauts-de-France) in 2022 and Transilien
  K/TER K15 (Paris-Crepy-en-Valois-Laon) in 2024 -- neither overlaps any of
  the 5 test EPCIs. No known case, false-change figure or reported route
  changes; the expensive national precompute rebuild (distances are not
  read-only recoverable from the cached scalar tables; re-deriving them
  would cost as much as the earlier ~40-minute ways.parquet rebuild) was
  not run, since this bounded check already proves it would not matter.
- 2026-10-14, step 0 Merignac airport branch confirmed, added
  `bordeaux_tram_a_merignac_airport` (`type: pt_extend`, route `59`, opened
  2023-04-01) to `pt_changes.yaml`'s `confirmed` list, recording that tram A
  ended at Merignac Centre on 1 Jan 2022 and the airport branch is kept in
  the 2024 state, with the OSM-tagged-before-opening data gap noted.
  `PtChange` gained an optional `notes` field (mirroring
  `PtChangeCandidate`) for this kind of methodological caveat. Open
  limitation: `removed_route_keys()` still treats every confirmed change
  the same way, regardless of `type` -- for a `pt_new_line` the whole route
  is correctly absent before `opened`, but for a `pt_extend` it is *also*
  fully removed rather than trimmed to its pre-extension stops; the actual
  partial trim is expected to come from the calibration's own `cut`
  start/end indices once the (not yet built) scenario engine applies
  network edits, not from this simplified route-level sensitivity helper.
- 2026-10-14, step 0 tram and metro thresholds confirmed, removed the
  blanket `TODO(confirm)` from `config/gtfs_rebuild.yaml`; `tram`
  (`r_m=25, k=1, theta=0.5, geometry_share=0.3`) and `metro` (`r_m=25,
  k=2, theta=0.5, geometry_share=0.7`) are confirmed with their known-case
  and false-change evidence recorded inline. `bus`, `ferry` and `rail` keep
  a per-family `TODO(confirm)` comment stating they are screening/review
  only and never applied automatically; `rail` additionally notes it
  reuses metro's values for screening only (section 5.6 has no labelled
  rail known case).
- 2026-10-14, step 0 done. Method: match each 2026 route's main pattern by
  normalised ref/name first, then by covered-stop geometry (multiple tied
  relations, e.g. Bordeaux's old tram A onto 2026 lines E and F); verify
  coverage for tram, metro and rail against any in-service same-mode
  relation's track on that date, not only the identity match ("relations
  give identity, tracks give coverage"); for tram/metro/rail, cut uncovered
  end runs of length >= k before applying theta; bus and ferry are kept or
  dropped only. Bus, ferry and rail are never applied automatically
  (screening/review only, split into a coverage- and trip-ranked
  `to_review` and a `not_applied` list, plus a `rejected` list for
  reviewer-confirmed false positives); only `confirmed` edits reach a past
  state by default, with a `confirmed_and_candidates` sensitivity option.
  Known limitations: OSM sometimes tags a track as in service before its
  documented opening date (a genuine data gap patched case by case through
  `confirmed`, as for Merignac above, not detectable from tags alone when
  absent, as confirmed for Bordeaux tram A's 2022 ways); bus and rail OSM
  route-relation/way mapping is nationally incomplete, so their false-change
  rates stay non-trivial (bus/ferry ~70%, rail ~17%) regardless of
  parameters, which is why both remain manual-review-only rather than
  auto-applied. Final validation: Ruff clean; 197 tests pass, 2 pilot tests
  deselected.
- 2026-10-15, step 0 TCL Lyon rejections (reviewer check), the user
  reviewed `pt_changes.yaml`'s `to_review` candidates for `tcl_lyon` and
  confirmed that routes 112, 143, 49, 52, 68, 69, 7601, 77, 85, 98EX, C12,
  C18 and C26 existed long before 2022 (from 1910 to 2015); moved all 13
  from `to_review` to `rejected` with the note "existed before 2022
  (reviewer check)", so they are not re-surfaced on future reruns. One of
  them ("7601") is classified `mode=ferry` in the 2026 TCL Lyon GTFS feed,
  not bus, an unrelated upstream data-quality quirk noted but not changed.
- 2026-10-15, `network_coverage_by_date` investigated (not a bug), the
  user flagged that this field showed the identical ratio for 2022 and
  2024 for every `tcl_lyon` candidate (0.917738 both dates). Traced
  through `network_relation_coverage` (relation_pipeline.py) and the
  underlying per-date `evaluate_networks`/`evaluate_cached_grid` SQL: both
  already key every computation by `date_key`, confirmed by inspecting the
  cached pickle directly -- 9 of TCL Lyon's 389 routes have a *different*
  matched relation id or outcome between 2022 and 2024, but the network's
  overall matched-route *set* (357 of 389) is identical in both years at
  bus's then-chosen r_m=100 m (a generous radius at which OSM relation
  *presence* for a long-mapped network barely shifts in two years, even
  though which specific relation wins differs). Every other network
  (tbm_bordeaux, lio_occitanie, sete_agglopole, sncf, star_rennes) already
  shows genuinely different coverage between dates, confirming the
  computation is correct and the identical TCL figure is a real property
  of a stable network, not a caching or date-mixing bug -- consistent with
  the user's own finding (above) that several TCL routes long predate
  2022. No code change was needed for this point; the existing
  `test_network_relation_coverage_is_the_matched_share_per_network_date`
  regression test already proves per-date independence with routes that
  differ between dates.
- 2026-10-15, bus/ferry outcome rule replaced with fixed match shares (no
  calibrated theta), section 5.6 point 2: a name match covering >=50% of a
  route's stops is `kept`; a name match below 30% is treated as a homonym
  (a coincidental ref/name match, not the same line) and discarded so the
  geometry pass can find the real relation instead; a geometry match
  reaching >=50% is `kept-renamed`; otherwise `dropped`. A name match in
  the ambiguous 30-49% zone is *not* rescued by geometry (literal reading
  of the rule: only a match that itself reaches 50%, or a homonym's
  geometry fallback, can avoid `dropped`) -- proven by
  `test_bus_name_match_in_the_ambiguous_zone_is_dropped_without_geometry_rescue`.
  BHNS/express buses (Bordeaux Express G/H, Sete A) are unaffected, since
  they are verified like a tram via the pre-existing cut-then-theta path,
  not this rule -- *however*, Sete's route A has `is_bhns=False` in the
  2026 GTFS feed (its short/long name is "A"/"Ligne A", containing none of
  the `classify_bhns` keywords `express`/`bhns`/`liane`/`chronobus`), so it
  already went through the regular bus rule under both the old and the new
  system; its 2024 known-case check already disagreed before this fix too
  (covered_share reached 0.9-1.0 via geometry, `kept-renamed` instead of
  the expected `dropped`), a pre-existing OSM/ground-truth gap unrelated to
  today's change. Its removal from the 2026-to-past-state mapping is
  unaffected either way, since it is in `confirmed`, applied regardless of
  calibration scoring. Bus/ferry no longer calibrate `theta`/`k` at all (a
  grid search over them now always ties, since the SQL no longer consults
  either for their outcome); `calibrate_relations`'s grid loop still
  iterates them unchanged for shared-code simplicity, but
  `config/gtfs_rebuild.yaml`/the report now write `theta`/`k` as `null`
  for bus and ferry rather than the grid's arbitrary tie-broken value.
  Lyon's 2023 TCL network renumbering (new route numbers reusing OSM
  relations of long-standing lines) is the motivating real-world example
  of why geometry-based rename detection matters even for buses, not just
  trams.
- 2026-10-15, ferry coverage uses member stops/piers only, within a fixed
  200 m, never ways (section 5.6 point 3): way-based distances are now
  excluded from the precompute entirely for `mode=ferry` patterns, and the
  member-stop distance bound is widened to `max(r_m grid max, 200 m)` so
  real pier connections beyond the bus/tram/metro radii are not silently
  dropped; the 200 m check applies regardless of the grid's own `r_m`.
  This is a precompute-level (not just evaluation-level) change -- the
  cached `relation_distances.parquet` must be rebuilt, since it does not
  retain whether a cached distance came from a way or a member stop.
  Bumped `_CACHE_VERSION` to 4 to force this. Proven by
  `test_ferry_coverage_uses_member_piers_not_ways_within_a_fixed_200m`
  (a relation with a 0 m decoy way and 150 m piers is covered via the
  piers; a relation with a 0 m decoy way and 5 km piers is never a match).
- 2026-10-15, bus/ferry review list simplified (section 5.6 point 4):
  `to_review` now keeps every BHNS/express candidate plus every candidate
  dropped (on any date) under the new fixed rule above, ranked by trips,
  with no cap and no network-coverage eligibility gate (both removed,
  since the fixed rule already filters out weak matches); everything else
  (kept-renamed, non-BHNS, never dropped) goes to `not_applied`. Rail
  keeps its separate 90%-coverage gate and top-30-by-trips cap unchanged,
  since it has no BHNS concept and is always screening-only like bus.
  `network_coverage_by_date` is still recorded on every candidate as
  context even where it no longer gates bus/ferry eligibility.
- 2026-10-15, validation: all four fixes above were proven on synthetic
  fixtures (`tests/mobgrid/pt/test_relation_pipeline.py`,
  `tests/mobgrid/pt/test_pt_cli.py`) and smoke-tested on real cached data
  via a `--networks sete_agglopole` subset `calibrate` run (completed in
  about 1m40s, well under the 2-minute budget) before being handed off;
  the national re-score itself was *not* run (it needs a full precompute
  rebuild -- ways/relations parsing over the full national caches, ~40
  minutes, same order as the earlier busway/lanes_bus rebuild -- a genuine
  long job per policy, left for the user to run with the same `calibrate`
  command as before). Final validation: Ruff clean; 202 tests pass, 2
  pilot tests deselected.
- 2026-10-15, PT openings CSV (`config/French transit openings 2022 to
  2026.csv` -- the user's "pt_openings_2022_2026.csv" refers to this
  file, read-only, never edited) used to extend step 0's known cases and
  `pt_changes.yaml`. Scope narrowed on review (87 high/medium-confidence
  rows span 42 networks nationwide, far beyond the 8 networks step 0 has
  GTFS data for): mapped now only (a) the pilot area (INSEE department 33
  Gironde + 50 km halo, from `config/pilot.yaml`) and (b) the step-0 test
  areas needed for known cases (Lyon, Rennes/Paris metro); the remaining
  ~41 networks are deferred (see the open point below).
- 2026-10-15, real-GTFS correction to `bordeaux_tram_a_airport`: the
  openings CSV's row NAQ-12 describes tram A's Dec 2025 restructuring to a
  single terminus at each end, transferring its airport and Floirac
  Dravemont branches to F and E. Checked the cached GTFS extract directly
  (real terminal stop names of route 59's trips): its 2026 main pattern is
  Le Haillan Rostand <-> La Gardette-Bassens-Carbon-Blanc and never reaches
  the airport at all (not even as a minor variant) -- the former known
  case tested a scenario that no longer matches the feed. Renamed/fixed it
  to `bordeaux_tram_a_restructuring` (expected kept/kept, A's core predates
  2022 unchanged) and corrected `pt_changes.yaml`'s
  `bordeaux_tram_a_merignac_airport` confirmed edit from `route_ids: ['59']`
  to `['164']` (tram F, which carries the airport branch in the 2026
  feed), since the manual override for the OSM 2022 data gap must target
  the route that actually reaches the airport. Added
  `bordeaux_tram_c_blanquefort_branch` (NAQ-13, kept/kept: C's Blanquefort
  branch also moved to E, C's own remaining core is unaffected).
- 2026-10-15, new known cases from the pilot area and Lyon (point 1),
  reasoned per row rather than applying the remove/keep/modify mapping
  guide literally where it does not fit the route-level, end-cut-based
  outcome model: "new_station" events (a single infill stop, not an
  endpoint) and purely service-level rebrands do not trigger `cut` (only a
  contiguous uncovered *end* run does), so they are expected `kept`/`kept`
  at the route level even where the CSV's per-stop state is "remove" for
  that one stop. Added: `bordeaux_ter_42_le_verdon` (NAQ-02 + NAQ-10,
  TER 42/route L42+F42, kept/kept), `bordeaux_ter_41_arcachon` (NAQ-04,
  TER 41/F41+F41+, kept/kept), `bordeaux_ter_13_angouleme` (NAQ-06,
  TER 13/L13, kept/kept), `niort_saintes_royan_17` (NAQ-07, TER 17/L17+D17,
  a stop of which falls inside the Gironde+50km halo; kept/kept, confirms
  the baseline), `lyon_metro_b_extension` (ARA-02, cut/kept, a normal
  extension), `lyon_tram_t4_feyssine` (ARA-11, confidence low, single
  press source, inferred to reuse existing T1 track; kept/kept). Checked a
  further three Nouvelle-Aquitaine rail corridors (TER 18 Angouleme-
  Limoges, TER 25 Felletin, TER 57 Aurillac-Brive) against the actual
  buffered Gironde+50km polygon: none have a stop inside it, so none were
  added. `ARA-07`/tram T6 and all four Paris-metro/Rennes-metro rows
  already matched the existing known cases exactly (state values agree
  with `expected_2022`/`expected_2024`); no duplicates were added.
  `BRE-03` (a line-b suspension entirely within 2024, not spanning either
  reference date) is subsumed by the existing `rennes_metro_line_b` case
  for the same route id and was not added separately. Rail gained its
  first-ever labelled known cases (previously 0/0); metro and tram each
  gained one net-new case plus two renamed/corrected ones for Bordeaux.
- 2026-10-15, reusable openings-to-GTFS mapping tool (point 2), added
  `packages/mobgrid/pt/pt_openings.py` and a `mobgrid.pt.cli map-openings`
  command: for one GTFS resource and a network-name substring filter,
  proposes candidate 2026 route id(s) per opening row by normalised line
  code (stripping `TER`/`RER`/`Ligne` prefixes, keeping just the code
  token, e.g. "TER 42 Bordeaux - Pointe-de-Grave" -> "42") and GTFS mode
  family, falling back to a restricted (never the shared extraction, never
  the whole feed) `section_from`/`section_to` stop-name check when several
  distinct corridors share a code or mode (for example two different rail
  lines both coincidentally named "C"). Writes
  `config/pt_openings_mapping.csv` (merging by `opening_id`, never
  discarding other networks' rows) with a `match_confidence` column
  (`exact`/`stop-confirmed`/`ambiguous`/`none`); never writes to
  `pt_changes.yaml` itself. Tested on Bordeaux (resource 83024, `--network-
  contains TBM`): 6 of 7 rows matched `exact` (A/C/E/F trams, Express G),
  correctly including both mission-code variants of the same corridor
  (`L42`+`F42`) as one match; Express H matched `ambiguous` with exactly
  the right two circular-direction route ids (`911`/`912`, refs `H1`/`H2`)
  -- confirming the existing `bordeaux_bus_express_h` confirmed edit is
  correct, and NAQ-01's airport branch correctly resolved to route `164`
  (F), independently corroborating the correction above. A single-letter
  code needed a dedicated "prefix, not bare substring" tier (`H` matching
  `H1`/`H2` but not an unrelated route whose long name merely contains the
  letter "h") -- covered by
  `test_single_letter_code_matches_numbered_circular_variants_by_prefix`.
  Within today's narrowed scope (pilot area + Lyon/Rennes/Paris metro),
  every row mapped successfully; nothing is in `pt_changes.yaml`'s
  "could not map" sense for this batch. Most of the resulting
  tram/metro/rail matches do not need a new `pt_changes.yaml` confirmed
  entry at all: only bus/BHNS and the one OSM-data-gap override need a
  manual edit, since tram/metro/rail changes are otherwise auto-applied
  through the calibrated cut logic (the existing `confirmed` list already
  had only 4 entries, none of them plain extensions).
- 2026-10-15, open point for the national PT step: `config/French transit
  openings 2022 to 2026.csv` has 87 high/medium-confidence rows across 42
  networks; only the pilot area and step-0 test-area rows were mapped
  today. Run `mobgrid.pt.cli map-openings` network by network for the
  remaining ~41 networks (Strasbourg CTS, Nancy STAN, Montpellier TaM,
  Nantes Naolib, Marseille RTM, Toulouse Tisseo, Caen Twisto, Brest Bibus,
  Grenoble SMMAG, Nice tramway, and the other regional TER feeds), review
  each network's `config/pt_openings_mapping.csv` proposals (especially
  anything `ambiguous`/`none`), and only then add the confirmed ones to
  `pt_changes.yaml`. Also open: 8 CSV rows have `state_2022` or
  `state_2024` equal to `add` (a line/section that closed before 2026, so
  it has no counterpart in the 2026 GTFS feed at all and cannot be scored
  as a known case): ARA-09 (TER 67 Aurillac-Brive, 2026 planned works
  closure), GES-02 (Nancy tram line 1, TVR withdrawn Mar 2023), HDF-03
  (TER P64 Laon-Hirson, suspended Dec 2023), IDF-05 (RER C Massy-
  Epinay-sur-Orge, replaced by T12 Dec 2023 -- `state_2024` is "keep", so
  only its 2022 state is affected), NAQ-09 (Busseau-Felletin, closed Sep
  2025), NOR-02 (Serqueux-Gisors, closed Jul 2024), NOR-03 (Le Havre-
  Montivilliers Lezarde branch, closed Sep 2024), OCC-09 (Toulouse tram T2,
  withdrawn Jun 2023). For each, decide per network whether to rebuild the
  missing service from its OSM route relation with an estimated frequency,
  or leave it out of `n` and report the gap -- not decided here.
  `planned_not_open` rows (18 total, all `keep`/`keep`) need no past-state
  action by design and are left for the scenario engine (section 11).
- 2026-10-15, step 0 re-score pending: adding the known cases above (and
  the `pt_changes.yaml` fix) only changes `config/gtfs_rebuild.yaml`/
  `config/pt_changes.yaml` content, which the top-level calibration
  signature already covers -- but the cached relation-table precompute was
  bumped to `_CACHE_VERSION = 4` by the same-day ferry/bus fix earlier,
  so it is already invalid pending that fix's own full national recompute
  (handed off previously, not yet run by the user); a local, in-budget
  re-score was not attempted a second time today for the same reason.
  Tram/metro thresholds in `config/gtfs_rebuild.yaml` are unchanged by
  today's edits and remain confirmed. The exact command to run (identical
  to the one already given, since both days' changes are covered by the
  same cache-invalidation and will rebuild together) is repeated in the
  final chat response; its output's known-case table and false-change
  rates should be read back for the final report once it completes.
- 2026-10-15, step 0 national recompute finalized, the user ran the
  full national `calibrate` command handed off above
  (`logs/2026-10-15_gtfs_calibration.log`/`_summary.md`); 1,294
  route/date outcomes scored, one flagged network/date pair
  (`star_rennes` 2022-01-01, below 50% OSM relation coverage, retained
  `not-testable`). Results, regenerating `config/gtfs_rebuild.yaml`,
  `config/pt_changes.yaml` and `docs/data/step0_gtfs_rebuild.md`:
  - bus: known 7/10, false-change 29.23% (`r_m=100`, fixed-share rule,
    `k`/`theta` null -- screening only, never auto-applied).
  - ferry: known 7/10, false-change 29.23% (reuses bus's parameters and
    known cases, `k`/`theta` null -- screening only, never auto-applied).
  - metro: known 11/11, F1 1.00, false-change 20.00% (`r_m=25, k=2,
    theta=0.5, geometry_share=0.3`, down from the former 0.7 now that
    the known-case set also covers the Lyon metro B and Paris metro
    4/12 extensions) -- **confirmed**.
  - rail: known 0/6, false-change 20.74% (reuses metro's parameters for
    screening only; every Nouvelle-Aquitaine TER known case -- Bordeaux
    TER 42/41/13 -- is obtained as `kept-renamed` instead of the
    expected `kept`, a genuine OSM rail-relation-naming gap, not a
    parameter issue -- screening only, never auto-applied).
  - tram: known 12/12, F1 1.00, false-change 0.00% (`r_m=25, k=1,
    theta=0.5, geometry_share=0.3`, now including the Lyon T4/T6 and
    Bordeaux tram C/E/F cases) -- **confirmed**.
  `config/gtfs_rebuild.yaml`'s blanket `TODO(confirm)` header (rewritten
  by the `calibrate` CLI on every run) was replaced again with the
  per-family comments above: tram and metro marked confirmed with their
  evidence inline; bus, ferry and rail keep a per-family `TODO(confirm)`
  stating they are screening/review only. `to_review` holds 180
  candidates (every BHNS/express bus/ferry route, plus every bus/ferry
  route dropped under the fixed name/geometry-share rule, with no cap;
  rail keeps its own 90%-coverage gate and top-30-by-trips cap); 340
  more are `not_applied` (kept as evidence, never auto-applied). Step 0
  is complete: Ruff clean; 211 tests pass, 2 pilot tests deselected.
- 2026-10-15, step 0 national policy (user-directed change of approach,
  no manual review): the goal becomes a national model, so the per-family
  OSM-calibrated automatic rule above is retired for every family except
  tram. Metro, rail, bus and ferry (including BHNS/express, whose own
  automatic cut rule is retired too -- it now follows bus's own policy)
  keep every 2026 route in both past states by default, changed only by
  the PT openings list's auto-applied matches. Metro's calibration (known
  11/11, false-change 20.00%) is not investigated further, per the user's
  explicit instruction, even though it scored well; it is kept in
  `config/gtfs_rebuild.yaml`/the report as a historical/screening
  reference only, like bus/ferry/rail's own numbers.
  - **Precedence** (section 5.6 point 7): openings list > tram automatic
    rule > default keep, implemented as
    `mobgrid.pt.pt_policy.resolve_route_presence(family_rule,
    opening_removed, tram_rule_removed)`, a pure function with its own
    `tests/mobgrid/pt/test_pt_policy.py` (6 tests: openings override wins
    both ways and for every family; the tram rule is only consulted for
    `family_rule="automatic_osm"`, never for a default-keep family even if
    a caller passes a value for it; default keep when no source has an
    opinion).
  - **Openings-list auto-application** (point 4): `OpeningDerivedChange`
    (`pt_changes.py`) is a new model distinct from the manually-written
    `PtChange` -- it reads `state_2022`/`state_2024` directly from the CSV
    (`keep`/`remove`/`modify`) rather than a single `opened` date, since a
    `modify` row (a restructuring, not a clean creation) has no such date;
    `modify` is treated the same as `remove` (absent), reusing the
    existing `pt_extend`-vs-full-removal caveat already documented for
    manual edits. `PtChangeCatalogue` gained a `from_openings` list, read
    by `removed_route_keys` alongside `confirmed`; the former
    `sensitivity="confirmed_and_candidates"` option (which read
    `to_review`/`not_applied`) is removed outright, since it directly
    contradicted the new point 6 (see below). `mobgrid.pt.pt_openings
    .apply_openings_matches(openings_csv, mapping_csv)` applies a row only
    when its own CSV `confidence` is high/medium *and* its mapped
    `match_confidence` is exact/stop-confirmed *and* it resolves to
    exactly one 2026 route id; every other row becomes one log line
    (`mobgrid.pt apply-openings`, a new CLI command, logs each via the
    standard run log -- `logger.warning` for not-applied rows,
    `logger.info` for known gaps -- rather than a bespoke log file format).
    `write_from_openings` merges the result into `config/pt_changes.yaml`'s
    `from_openings`, replacing it wholesale each run (unlike
    `to_review`/`not_applied`, the openings CSV describes one ground
    truth per route, not evidence to accumulate across reruns).
  - **Multiple openings rows per 2026 route, found on real data:**
    Bordeaux tram F (route 164) has two openings rows matched to it --
    NAQ-01 (the 2023 Mérignac-airport branch, `state_2024="keep"`) and
    NAQ-15 (route F's own Dec 2025 restructuring joining several old tram
    A corridors, `state_2024="modify"`) -- that disagree about 2024.
    `removed_route_keys` resolves this conservatively: the route counts as
    removed at a state date as soon as *any* `from_openings` entry says so
    (an OR across entries), which happens to be the technically correct
    call here (route F in its 2026 form genuinely did not exist by Jan
    2024, since the whole-line restructuring was Dec 2025, even though
    NAQ-01's own narrower claim about just the airport branch is "keep").
    Documented as a deliberate, tested simplification (a dedicated test in
    `test_pt_changes.py`), not an oversight; a future CSV update that ever
    pairs `add` with `remove`/`modify` in the same row's two states would
    need re-examining (not observed in the current 120-row CSV: every
    `add` only ever pairs with `keep` or `add`).
  - **Closed-before-2026 rows** (point 5, CSV `state` `add`): 8 rows
    (IDF-05, ARA-09, GES-02, HDF-03, NOR-02, NOR-03, NAQ-09, OCC-09) have
    no 2026 GTFS counterpart at all; `apply_openings_matches` excludes the
    whole row from both `applied` and the ambiguous/none log, returning it
    separately as `closed_before_2026`, rendered in the report as a named
    "known gap" list (not folded into the generic not-applied log, since
    the reason is structural, not a matching failure).
  - **Ran for real** (fast, no GTFS downloads needed, since
    `config/pt_openings_mapping.csv` already had the 7 TBM Bordeaux rows
    mapped on 2026-10-15 earlier): `uv run python -m mobgrid.pt
    apply-openings` applied 6 of 7 (NAQ-11, a circular H1/H2 BHNS pair, is
    still `ambiguous`), logged 106 not-applied rows and 8 known gaps.
  - **`config/gtfs_rebuild.yaml`** gained a `national_policy` section
    (new `NationalPolicy`/`FamilyPolicy`/`OpeningsListPolicy` Pydantic
    models in `config.py`, optional/`None` by default so every existing
    test fixture that builds a bare `GtfsRebuildConfig` still validates)
    recording the decision date, precedence and per-family rule; `chosen`'s
    per-family comments were updated in place (metro/bus/ferry/rail marked
    "retired, historical reference only"; tram unchanged, still
    confirmed/applied).
  - **Report** (`report.py`/`docs/data/step0_gtfs_rebuild.md`): regenerated
    from the *existing* calibration pickle (no recalibration -- the user
    said to stop that work) with new "National policy" and "PT openings
    list: applied changes and known gaps" sections at the top (the latter
    calls `apply_openings_matches` live, so it always reflects the current
    CSV/mapping state); the old calibration sections are relabelled
    "historical reference"/"informational only" throughout rather than
    removed, since they still document how the retired numbers were
    produced and remain useful screening evidence.
  - **Mapping all networks** (point 4's "for all networks"): only
    TBM Bordeaux (1 of 47 high/medium-confidence networks) has been
    mapped so far; running `map-openings` network by network for the
    remaining 46 is a genuine long job (each needs its GTFS resource
    downloaded/extracted) and was not run, per policy. Of those 46, 9
    share IDFM's already-configured resource (80921: `IDFM`, `RATP
    (IDFM)`, `RATP; Société des grands projets (IDFM)`, `Société des
    grands projets (IDFM)`, `Stretto (Keolis + SNCF) (IDFM)`, `Keolis
    Tisse (IDFM)`, `SNCF Voyageurs (IDFM)`, `SNCF Voyageurs / SNCF Réseau
    (IDFM)`, `IDFM (operator Transdev per Wikipedia)`), 14 share SNCF's
    already-configured resource (83582: every `TER ...` row except `TER
    Occitanie (liO)`, plus `SNCF Réseau / RFI; TER Auvergne-Rhône-Alpes`),
    and 3 more match an existing `networks` entry exactly (`SAM (Sète
    Agglopôle Méditerranée)` -> `sete_agglopole` 81575, `STAR (Rennes
    Métropole)` -> `star_rennes` 83281, `TCL (SYTRAL Mobilités)` ->
    `tcl_lyon` 81943) -- all resolved by exact/substring matching on
    already-known, human-confirmed resource ids, not guessed. `TER
    Occitanie (liO)` is ambiguous between `lio_occitanie` (81026) and
    `sncf` (83582) and needs a human decision. The remaining 19 networks
    (Aix-Marseille-Provence/Lebus+/RTM, Bibus, CTS, Citézen, Filibus,
    Geneva tram 17, Grand Reims Mobilités, Irigo, Le Met', M réso, Naolib,
    Péribus, STAN, T2C, TaM, Tisséo, Twisto) have no configured resource id
    yet; automated fuzzy name matching against `config/gtfs_inventory.csv`
    only found weak, unreliable candidates for these (not applied, to
    avoid silently guessing a wrong resource id), so they need a human to
    pick the correct `resource_id` from `config/gtfs_inventory.csv` before
    `map-openings` can run for them. The exact commands for the resolved
    networks are given in the final chat response.
- 2026-10-16, step 0 openings-list application fix (user-reported: the
  2026-10-15 rule would have deleted whole lines nationally). Two errors
  fixed:
  1. **Fall-through, not removal, for `keep`/`modify`** (point 1):
     `OpeningDerivedChange.instruction_at` now returns `None` (no
     instruction) whenever a state is `keep` or `modify`, regardless of
     `change_type` -- only `remove` ever produces an instruction. The
     2026-10-15 version treated `modify` the same as `remove`, which
     would have deleted Bordeaux trams A/C/E/F, Grenoble D, Clermont B/C
     and Lyon T4/TB11/C27 nationwide (all real restructuring/renaming/
     relocation rows describing a line that already existed in another
     form). `add` is unaffected, still a reported gap (point 5's existing
     logic).
  2. **`remove`'s effect depends on `change_type`** (point 2):
     `instruction_at` maps `new_line`/`reopening` + `remove` to `drop`
     (whole route absent); `extension` + `remove` to `cut` (keep the
     stops up to `section_from`, the old terminus, drop the stops toward
     `section_to`); `new_station` + `remove` to `new_station` (remove
     only that one stop, named in `section_from`). Every other
     `change_type` (`restructuring`, `renaming`, `relocation`,
     `suspension`, `closure`) gives no instruction even if its state
     happens to be `remove` (5 real `suspension` rows do this -- see the
     assumption below) -- logged via `unhandled_remove_at` rather than
     guessed. New module `packages/mobgrid/pt/route_edits.py` resolves
     `cut`/`new_station` edits against a route's ordered stop names:
     `resolve_route_edits` narrows a kept index range (`cut`, anchored
     by matching `section_from`/`section_to` against stop names,
     direction-agnostic) and an excluded-index set (`new_station`); an
     edit whose anchor(s) cannot be located is skipped and logged
     (`unresolved_opening_ids`), never guessed, and never blocks another
     resolvable edit on the same route. `collect_edit_specs` gathers every
     active `cut`/`new_station` across a catalogue's `from_openings` for
     one state, grouped by `(network, route_id)`.
  3. **Combine, not OR, per route/state** (point 3): `removed_route_keys`
     now only treats a `drop` instruction as removal; `cut`/`new_station`
     edits from several rows on the same route combine (narrow the same
     kept range further) rather than any one of them individually
     deleting the route, replacing the 2026-10-15 OR rule across entire
     `from_openings` entries (which is what made a restructuring row like
     Bordeaux tram F's NAQ-15 wrongly combine with NAQ-01's real cut into
     a full removal). Proven on the real metro 14 case (IDF-11 north
     extension + IDF-12 south extension, both `remove`/`remove` at both
     dates): both cuts apply together, the route is never dropped
     (`test_metro_14_two_extensions_combine_without_ever_dropping_the_route`,
     `test_metro_14_two_extensions_cut_both_ends_without_dropping`).
  4. **NAQ-11 (circular Bus Express H1/H2) reclassified `exact`, not
     `ambiguous`**: `propose_route_matches`'s prefix-match fallback (used
     for numbered/lettered variants of one code, e.g. `H` -> `H1`/`H2`)
     previously fell through to `ambiguous` whenever the generic stop-hint
     disambiguation failed to narrow -- which it always does here, since
     the CSV's `section_from`/`section_to` free text ("Cenon Gare
     (circular H1/H2)") is not a real GTFS stop name. Since every variant
     reached this way belongs to the one reported circular/directional
     service (not a genuine collision between unrelated lines), it is now
     `exact` with every variant's route id, not a human-reviewed
     `ambiguous`. `TODO(confirm)`: this widens the prefix-match
     heuristic's auto-apply surface slightly (a coincidental same-prefix,
     *different* line could misfire the same way); flagged as an
     assumption to check below, not blocking, since the heuristic's match
     pool (short prefix diff <= 2 characters) was already deliberately
     narrow.
  - **Real-data validation** (`resolve_route_edits` against the cached
    TBM Bordeaux GTFS, `data/interim/pt_openings_mapping/83024`, read-only,
    one-off check, not a committed test per the isolation rule): route
    164/F's main pattern (1,388 trips, Bègles <-> Aéroport) has 34 stops;
    NAQ-01's cut (anchor "Carrefour des Quatre Chemins (Mérignac)" ->
    "Mérignac Aéroport") resolves cleanly to 29 kept stops, dropping
    exactly the 5 new stations the CSV's own notes list (Mérignac Soleil,
    Chemin Long, Cadera-Issartier, Caroline Aigle, Aéroport) -- confirms
    the engine's bidirectional stop-name containment match and direction-
    agnostic cut logic against ground truth.
  - **Redid the Bordeaux application** (`uv run python -m mobgrid.pt
    apply-openings` after the fix, and `mobgrid.pt map-openings` rerun for
    TBM to pick up the NAQ-11 reclassification): 8 applied (up from 6:
    911 and 912 now both resolve), 105 not applied, 8 known gaps. Result,
    matching the table given by the user: 1 Jan 2022 -- A (59), C (61), E
    (163) kept (restructuring rows give no instruction); F (164) cut at
    "Quatre Chemins" (NAQ-01's `extension`); G (901), H1 (911), H2 (912)
    dropped (`new_line`). 1 Jan 2024 -- A, C, E kept; F has no active
    openings instruction (falls through to the tram automatic rule,
    i.e. the confirmed OSM-based cut/keep result applies); G, H1, H2
    dropped. Proven in
    `tests/mobgrid/pt/test_pt_openings.py::test_bordeaux_real_rows_match_the_documented_outcomes`,
    reading only the two committed CSVs (the openings CSV and
    `pt_openings_mapping.csv`), never `data/interim`, so it is isolated
    and deterministic.
  - **Retired a now-conflicting legacy manual edit**: `config/
    pt_changes.yaml`'s `confirmed` list had a 2026-10-14-era
    `bordeaux_tram_a_merignac_airport` (`type: pt_extend`, route `164`,
    opened 2023-04-01) entry -- the same real-world fact as NAQ-01, but
    using the coarser pre-openings-list mechanism (full route removal,
    not a precise cut). With `removed_route_keys` ORing `confirmed` and
    `from_openings` drops together, this legacy entry would have kept
    route 164 wholly absent at 2022 regardless of the fix, contradicting
    "F cut, not dropped". Removed it now that the openings list derives
    the same fact more precisely; `bordeaux_bus_express_g`/`_h` (routes
    901/911/912) are left as-is, since they duplicate but do not
    conflict with NAQ-08/NAQ-11 (both mechanisms agree: drop).
    **Fixed (2026-10-16 follow-up):** `confirmed` (keyed by the project's
    own `networks:` slugs, e.g. `tbm_bordeaux`) and `from_openings` (keyed
    by the CSV's raw `network` string, e.g. `TBM (Bordeaux Métropole)`)
    used to mix two different, never-reconciled network-naming
    conventions within the same `removed_route_keys()` result set.
    `removed_route_keys` now takes a `network_resource_ids` mapping (built
    by `mobgrid.pt.pt_changes.build_network_resource_ids`, merging
    `GtfsRebuildConfig.networks` slugs with
    `national_policy.openings_list.network_resource_ids`, plus an optional
    `mode_split_network_resource_ids` for `"TER Occitanie (liO)"`) and
    returns `(GTFS resource id, route_id)` keys throughout, so the same
    physical network is counted once regardless of which source named it.
    Tested in `tests/mobgrid/pt/test_pt_changes.py
    ::test_removed_route_keys_counts_same_route_once_from_both_conventions`.
    `mobgrid.pt.route_edits.collect_edit_specs` still keys its
    `cut`/`new_station` edits by `from_openings`'s own raw CSV network
    string (a single source, so no mixing risk there) -- left as-is.
  - **Resolved the 19 unresolved networks from point 5** (a lookup over
    `config/gtfs_inventory.csv`'s dataset title/AOM/agency-name columns,
    no download): all 45 single-resource networks plus the IDFM (9) and
    SNCF (14) groups are now recorded in `config/gtfs_rebuild.yaml`'s
    `national_policy.openings_list.network_resource_ids`. Evidence
    (dataset title | agency name | EPCI):

    | Network | Resource id | Evidence |
    |---|---:|---|
    | Aix-Marseille-Provence / Lebus+ (...) / RTM (...) | 81969 | "Réseaux urbains de la Métropole Aix-Marseille-Provence", bundling every AMP sub-network (Marseille, Aubagne, Gémenos, ...) in one resource -- covers all three CSV network strings (RTM's Marseille rows, Lebus+'s Aubagne/Gémenos/Miramas rows) without picking one sub-area resource |
    | Bibus (Brest Métropole) | 43286 | "Réseau urbain Bibus", agency "Bibus"/"TAD Bibus", EPCI Brest Métropole |
    | CTS (Eurométropole de Strasbourg) | 79220 | "Réseau urbain CTS", agency "CTS", EPCI Eurométropole de Strasbourg |
    | Citézen (SMiTU Thionville-Fensch) | 80459 | "Réseau urbain TeMo'b", agency "Keolis Thionville Fensch", EPCI CA Portes de France-Thionville (matches the CSV row's city: Thionville/Hayange/Yutz) |
    | Filibus (Chartres métropole) | 80587 | "Réseau urbain Filibus", agency "Filibus", EPCI CA Chartres Métropole |
    | Geneva tram 17 (Annemasse Agglo / ...) | 76779 | "Réseau urbain TAC Mobilité", agency "TAC Mobilités", EPCI CA Annemasse-Les Voirons-Agglomération (matches the CSV row's city: Annemasse) |
    | Grand Reims Mobilités | 80594 | "Réseau urbain Grand Reims Mobilités", agency "Transdev Reims", EPCI CU du Grand Reims |
    | Irigo (Angers Loire Métropole) | 80036 | "Réseau urbain Irigo", agency "IRIGO", EPCI CU Angers Loire Métropole |
    | Le Met' (Eurométropole de Metz) | 80725 | "Réseau urbain Le Met'", agency "LE MET'", EPCI Metz Métropole |
    | M réso (SMMAG) | 83459 | "Réseau urbain TAG", agency "M Réso - Métropole Grenobloise" (TAG is the old brand name), EPCI Grenoble-Alpes-Métropole |
    | Naolib (Nantes Métropole) | 84101 | "Réseau urbain Naolib", agency "Naolib", EPCI Nantes Métropole |
    | Péribus (Grand Périgueux) | 82357 | "Réseau urbain Péribus", agency "Périmouv (Grand Perigueux)", EPCI CA Le Grand Périgueux |
    | STAN (Métropole du Grand Nancy) | 83710 | "Réseau urbain Stan", agency "STAN Nancy", EPCI Métropole du Grand Nancy |
    | T2C (SMTC Clermont) | 83465 | "Réseau urbain T2C", agency "T2C", EPCI Clermont Auvergne Métropole |
    | TaM (Montpellier Méditerranée Métropole) | 84199 | "Réseau urbain TaM", agency "TaM", EPCI Montpellier Méditerranée Métropole |
    | Tisséo | 81678 | "Réseau urbain Tisséo", agency "Tisséo" |

    **TER Occitanie (liO)** resolved by mode (point 5's rule): all three
    of its CSV rows (OCC-05, OCC-13, PLN-13) are `mode=rail`, so every one
    resolves to SNCF's resource (83582); recorded generically in
    `mode_split_network_resource_ids` (rail -> 83582, bus/bhns/trolleybus
    -> 81026/`lio_occitanie`) so a future CSV update adding a genuine
    liO coach row is still handled correctly, not hard-coded to today's
    all-rail reality. New `mobgrid.pt.pt_openings.run_mapping_grouped`
    resolves each row only against its own mode's resource, writing one
    merged `write_mapping_csv` call so neither mode group's run can
    overwrite the other's result for a different row.

    **Twisto (Caen la mer)** was initially left as a logged gap here
    (no dedicated GTFS resource found in `config/gtfs_inventory.csv`,
    only the Normandy regional aggregate); investigated 2026-10-16 (see
    the decision entry below) and resolved by mapping it against the
    existing Normandy aggregate (resource 81942), not by acquiring a
    second, dedicated feed.
  - **New batch command** `mobgrid.pt map-and-apply-all`: iterates every
    configured `network_resource_ids`/`mode_split_network_resource_ids`
    entry, resolving/extracting each resource (resumable: `extract_gtfs_
    tables` already skips files already present under
    `data/interim/pt_openings_mapping/<resource_id>`) and mapping it,
    logging and continuing past any one network's download/extraction
    failure rather than aborting the batch (`_run_map_and_apply_all`,
    tested in `tests/mobgrid/pt/test_pt_cli_map_and_apply_all.py` with a
    synthetic inventory where one of two resources is missing); finally
    runs `apply_openings_matches`/`write_from_openings` once. Writes
    `logs/{date}_pt_openings_map_and_apply_all.log` and `..._summary.md`
    per the long-job convention. **Validated for real** (fast, reused the
    already-cached TBM Bordeaux resource, `--networks "TBM (Bordeaux
    Métropole)"`, 0.1 minutes): mapped 1 network, applied 8 changes,
    identical result to the dedicated `map-openings`+`apply-openings`
    pair above. The full national run (remaining ~44 networks, each
    needing its own GTFS download/extraction) was not run, per policy;
    the exact command is given in the final chat response.
  - Ruff clean; 243 tests pass, 2 pilot tests deselected.
- 2026-10-16, Twisto (Caen la mer) acquisition gap investigated and
  national GTFS coverage checked (user follow-up to the three points
  above).
  1. **Root cause (not a discovery bug).** A full live dump of
     `GET https://transport.data.gouv.fr/api/datasets` (802 datasets,
     2026-10-16) contains no dataset for Twisto/Caen la mer at all.
     Twisto's actual GTFS (data.gouv.fr dataset
     `caen-la-mer-reseau-twisto-gtfs-siri-2`, id
     `68f1879c2c4ca61855ff1994`, resource `GTFS_twisto.zip`, id
     `71728bd6-b9a4-48e3-93ee-ac566e42fe99`, format zip, check:status 200
     as of 2026-07-19, ~4.3 MB) exists only on the *general* data.gouv.fr
     open-data catalogue, harvested there from Twisto's own portal
     (data.twisto.fr) -- it was never referenced with transport.data.
     gouv.fr's PAN (the national transport registry), which is the *only*
     catalogue `acquire.discovery.discover_gtfs` queries, by design
     (section 5.1: producer-owned GTFS resources from the national
     transport portal). `discover_gtfs`'s classification logic (format
     filter, community-resource exclusion, drop/override lists) is
     correct and unaffected; there was nothing in it to fix, because the
     dataset it needed to see was never in its input at all.
  2. **Correction of scope.** Caen la mer's network is *not* fully absent
     from the acquisition: "Twisto (Caen la mer)" already appears as one
     of 31 agencies inside the already-configured Normandy regional
     aggregate (resource 81942, valid 2026-09-30 to 2028-06-30, not
     expired). Only a *dedicated*, single-producer resource was missing
     -- exactly why the openings-list mapping work left it as a gap
     earlier (resolving one specific network against a 31-agency
     aggregate is unreliable), not because Caen has zero PT data in our
     acquisition.
  3. **Decision (2026-10-16 follow-up, superseding the paragraph below as
     first written): no dedicated feed is acquired.** Twisto's real
     producer feed (data.gouv.fr dataset
     `caen-la-mer-reseau-twisto-gtfs-siri-2`, resource `GTFS_twisto.zip`)
     was initially added to `config/sources.yaml` and a command was
     handed off to download it, but the user decided against this:
     Caen la mer is already covered by the Normandy aggregate, the same
     as 865 other AOMs nationally (point 5 below); acquiring a second,
     dedicated copy would duplicate its trips once a future PT-build step
     merges every network's feed into one multimodal network (see the
     2026-10-16 follow-up entry below for the new deduplication
     requirement this raised). The
     `config/sources.yaml` entry was **removed**. Instead, `Twisto (Caen
     la mer)` was mapped directly against the already-downloaded
     Normandy aggregate (`uv run python -m mobgrid.pt map-openings
     --resource-id 81942 --network-contains Twisto`, offline, fast; its
     one real row, NOR-01, line T3, matched `exact` to GTFS route
     `ATOUMOD029:Line:T3:LOC`) and `config/gtfs_rebuild.yaml`'s
     `national_policy.openings_list.network_resource_ids` gained
     `Twisto (Caen la mer): 81942` (so all 47 high/medium-confidence
     networks are now resolved, 0 remaining in `unresolved_networks`).
     `uv run python -m mobgrid.pt apply-openings` rerun: 9 applied (up
     from 8), `from_openings` now includes NOR-01 (`extension`, `remove`/
     `keep` -> `cut` at 2022, no instruction at 2024, matching the
     project's already-established cut-at-old-terminus rule).
  4. **Fix the cause, systematically**: added real, tested
     infrastructure (not a one-off script) to catch this whole class of
     gap -- a producer registered with the PAM registry whose own feed
     the PAN never sees -- for any French authority, not just Twisto.
     `acquire.discovery.discover_aoms` fetches the PAN's own AOM registry
     (`GET /api/aoms/geojson`, one metadata call, 1,148 AOMs with name/
     SIREN/department); `classify_aom_coverage` cross-references each
     AOM, offline, against `config/gtfs_inventory.csv`'s already-cached
     `covered_area`/validity columns (no new downloads), three ways: a
     `dedicated` resource (a valid resource's `covered_area` lists an
     `epci` entry whose INSEE code equals the AOM's own SIREN -- true
     for most urban AOMs, which are themselves the EPCI), `indirect`
     coverage only (a department- or region-level aggregate bundles it,
     like Twisto in the Normandy aggregate), or `uncovered` (nothing at
     any level). New `acquire --check-aom-coverage` CLI flag runs both
     steps and writes `config/gtfs_aom_coverage.csv`. Tested (13 new
     tests in `tests/acquire/test_discovery.py`), including a
     completeness check that the module's own department/region
     crosswalk (`_REGION_DEPARTMENTS`) exactly covers
     `AcquisitionConfig.metropolitan_departments`, so a typo in the
     hand-written crosswalk cannot silently misclassify a department.
  5. **National coverage result** (run for real, `--check-aom-coverage
     --reference-date 2026-10-13`, one live API call plus an offline
     cross-check against the existing inventory -- a few seconds, well
     within budget): of 1,127 metropolitan AOMs, **0 are uncovered at any
     level** -- every metropolitan authority has at least a region- or
     department-level aggregate covering it. 262 have their own dedicated
     resource; **865 (including Twisto) are covered only indirectly**,
     via a broader aggregate, with no dedicated producer feed of their
     own in our inventory. (13 overseas/DROM-COM AOMs are genuinely
     uncovered at any level, but overseas territories are out of this
     project's metropolitan-France scope, so this is not itself a gap to
     close.) 865 is expected and not itself alarming -- most small/rural
     AOMs are correctly served only by a regional aggregate, the same
     pattern already used deliberately for bus/rail/TER networks
     elsewhere in step 0 -- but it is not filtered by population, so it
     mixes genuinely-negligible small AOMs with any large urban ones that
     may be worth a dedicated feed.
  6. **No population filter (2026-10-16 decision).** Narrowing the 865
     "indirect only" AOMs by EPCI population was considered (it would
     have needed INSEE's ~25.6 MB commune-level population table, a
     genuine download-and-aggregate national computation, not run) but
     the user decided it is unnecessary: since 0 metropolitan AOMs are
     uncovered at any level (point 5), a population filter cannot change
     that headline finding -- it would only have ranked which
     indirect-only AOMs might be worth a dedicated feed, a question point
     3 above now answers directly (no: aggregate-only coverage is an
     accepted, normal outcome, not a gap to close, so there is nothing to
     rank). The draft filtering script was removed rather than kept
     unused. `config/gtfs_aom_coverage.csv` (the dedicated/indirect/
     uncovered classification itself) is kept, since it remains the
     useful, already-computed national coverage evidence.
  7. **Suspensions, decided (not an open assumption any more):** a
     `suspension`-change-type row paired with a `remove` state (5 real
     CSV rows, e.g. ARA-01 TER Chambéry-Modane) gives no instruction --
     the line is presumed kept for that state. A temporary works closure
     spanning part of the 2022-2024 window does not remove a line from a
     state meant to represent the *normal* network; `instruction_at`
     already implemented this (only `new_line`/`reopening`/`extension`/
     `new_station` ever produce an instruction), and this entry confirms
     it is deliberate, settled behaviour, not a pending question.
  8. **Offline guarantee made explicit.** `mobgrid.pt.pt_openings.
     resolve_and_extract` (used by both `map-openings` and
     `map-and-apply-all`) never downloaded anything to begin with --
     ``resolve_gtfs_local_path`` only reads the ``local_path`` already
     recorded by a prior ``acquire`` run, and extraction only opens that
     local file -- but it now raises a clear, specific
     ``FileNotFoundError`` naming the missing path and the ``acquire``
     command to run when a configured resource is not yet downloaded,
     instead of a generic error surfacing from inside ``zipfile``. Proven
     with `test_resolve_and_extract_never_attempts_a_network_call` (the
     module imports no network client at all) and two behavioural tests
     (reads an already-downloaded feed; raises the clear error otherwise)
     in `tests/mobgrid/pt/test_pt_openings.py`.
  - Ruff clean; 256 tests pass, 2 pilot tests deselected (96 of them, all
    passing, are in `packages/acquire`).
- 2026-10-16, follow-up to the Twisto/AOM-coverage work above (two final
  adjustments, user-directed):
  1. **No dedicated Twisto feed.** Reverted the `config/sources.yaml`
     addition; Twisto stays covered only via the Normandy aggregate
     (resource 81942), the same as the other 865 indirect-only AOMs --
     adding a dedicated feed for it specifically, while leaving the other
     865 untouched, would have been an arbitrary, inconsistent exception,
     and would duplicate its trips once a future PT-build step merges
     every network's feed into one multimodal network. Mapped directly
     against 81942 instead (see point 3 above for the exact result: 9
     `from_openings` entries now, up from 8).
  2. **New requirement recorded for the future PT-build step
     (`00_prepare_public_transport.py`, section 14.5): when the same
     agency's trips appear in both a dedicated producer feed and a
     broader aggregate feed (now an expected, accepted situation for at
     least 865 French authorities, confirmed above -- not a special case
     limited to Twisto), the build must keep only one copy -- the
     dedicated producer feed's -- before any trip-level deduplication
     across feeds.** Rationale: a dedicated feed and an aggregate that
     both include the same agency describe the *same* physical service
     twice; a trip-level dedup alone (matching by trip/stop/time) is not
     guaranteed to catch every duplicate (feeds can differ slightly in
     ids, timestamps or shape precision even for the same real trip), so
     the agency-level precedence rule must run first, as a coarse,
     reliable pre-filter, with trip-level dedup handling only genuine
     residual overlaps between *different* feeds/agencies. Not
     implemented yet (the PT-build step itself has not started, step 6+
     in the table above); tracked as a new entry under "Open points from
     the spec" below.
- 2026-10-09, bootstrap, use a four-member uv workspace with per-package setuptools metadata, so each package can be developed and installed independently.
- 2026-10-09, bootstrap, keep the pilot's area, years, halo and data directories in YAML; validate generic formats and positive/unique values in Pydantic.
- 2026-10-09, bootstrap, pin the project to Python 3.12 with `uv python pin 3.12` (writes `.python-version`); the sandbox's system Python (3.14) is only used to bootstrap `uv` itself. `.python-version` and `uv.lock` are committed so every agent and CI run uses the same interpreter and locked dependency set.
- 2026-10-09, step 1, keep tile size and halo caller-supplied because section 4.4 gives tile dimensions as examples and the halo depends on the mode cutoff.
- 2026-10-09, step 1, reject easting indices of 100,000 or more because the cell-id encoding uses 100,000 as its base.
- 2026-10-09, step 2, keep source URLs, vintages, local paths, checksums and licenses in `config/sources.yaml`; leave unknown values unset or marked `TODO(confirm)` rather than guessing.
- 2026-10-09, step 2, download only configured direct-HTTP files; API-discovery and manual sources are listed by the CLI but are not treated as downloadable file URLs.
- 2026-10-09, step 2, register restricted files only after they are placed locally; calculate their size and SHA-256 without downloading or altering them.
- 2026-10-09, step 2 (review follow-up), make the acquisition API client's auth header name and scheme (e.g. `Authorization: Bearer …` or `X-Api-Key: …`) configurable per source via `api_key_header`/`api_key_scheme`, instead of hardcoding `Authorization: Bearer`.
- 2026-10-09, step 2 (review follow-up), require every manifest source to have a unique, non-empty `id`; `load_manifest`/`save_manifest` fail with a clear message otherwise. Registered restricted records now get a generated id (`restricted:{source}:{relative path}`) instead of a blank one, and the CLI keys its download-update map by `local_path` (already guaranteed unique) rather than by `id`.
- 2026-10-09, step 2 (review follow-up), add a `verified` field to `SourceFile`: `True` only when a download was checked against a configured `expected_size_bytes`, MD5 (explicit or via `md5_url`), or `sha256`; otherwise the download is accepted (if the basic transport-length check passes) but logged and recorded as `verified: false`, since Content-Length alone is not an independent integrity check. The SHA-256 of the downloaded file is always computed and stored regardless of whether it was checked against anything.
- 2026-10-09, step 2 (review follow-up), reject downloads whose response looks like an HTML page (Content-Type `text/html`, or a body starting with `<!DOCTYPE`/`<html`) instead of the expected data file, to catch a web-page URL mistakenly configured in place of a direct file URL.
- 2026-10-09, source URLs, replace page/API placeholders with one direct file entry per requested file. Keep published redirect URLs, and name extensionless endpoints using the entry id plus the known extension. Census 2021 is the 2024-12-31 edition; census 2023 is the 2026-09-03 edition, whose URL INSEE replaces. The 2023 EMP passage workbook records the new dimension codes.
- 2026-10-09, national coverage, combine both requested source updates in one commit. Use the national Overture box directly (west/south/east/north: -5.5, 40.4, 10.0, 51.6), not a pilot acquisition box. Save all columns as Parquet from anonymous S3 release 2026-09-23.1; archive before approximately 2026-11-22. Precise France and adjacent NUTS3 clipping comes later. The pilot processing area comes from the Gironde polygon plus 50 km.
- 2026-10-09, GTFS discovery, the initial 565 GTFS resources span 487 distinct datasets. Excluding 13 community/third-party resources leaves **552 producer-owned GTFS resources across 486 datasets**. Retain overlapping aggregates/local feeds and every producer resource; do not deduplicate. **33 datasets have multiple GTFS resources (99 resources)**, flagged in [the inventory](../config/gtfs_inventory.csv) and listed in [the multiple-resource dataset list](../config/gtfs_multiple_resources.csv). Published public URL keys remain as supplied by producers.
- 2026-10-09, GTFS availability, IDFM, STAR Rennes, Sète Agglopôle Méditerranée, TBM Bordeaux and SNCF (TER/Intercités/TGV) have available producer resources in the API. TCL Lyon's producer resource **65812** is API-marked unavailable; its available community copy is deliberately excluded. List unavailable entries, and record later GTFS download failures without aborting the batch.
- 2026-10-09, step-0 coverage, **liO Occitanie and Rémi producer feeds are present** (`reseau-lio-occitanie`, resource 81026; `remi-offre-theorique-mobilite-reseau-interurbain-regional`, resource 83530). Couserans-Pyrénées (Ariège) and Marche Occitane – Val d'Anglin (Indre, SIREN **200035137**) have no networks of their own. **Check coverage spatially in step 0 using stops inside their 2026 EPCI polygons, not by network/EPCI name.** Feed presence alone does not establish that coverage.
- 2026-10-09, IGN discovery, resolve all 11 Atom feed pages and all matching entry pages. Found **96 metropolitan département archives**, with edition dates and advertised sizes recorded; Corsica uses `LAMB93-IGN78C`. Keep original `.7z` files; exclude overseas entries. After observing HTTP 429, pace IGN requests to at most one per second, respect numeric or HTTP-date `Retry-After`, and permit up to five retries with increasing backoff.
- 2026-10-09, acquisition configuration, keep discovery URLs, raw-path templates, metropolitan département codes, neighbouring regions/vintages, step-0 feed patterns, and HTTP limits in validated [config/acquisition.yaml](../config/acquisition.yaml), not in source code. The Overture S3 region is configured in its manifest record. Declare DuckDB as a direct acquisition dependency (already in the project's environment) for anonymous Parquet extraction.
- 2026-10-09, neighbouring OSM, HEAD-check all 26 exact requested PBF URLs and their 26 `.md5` URLs. **All PBFs return 200; all exact `.osm.pbf.md5` sidecars return 404.** Record these separately. List checksum-blocked entries without silently dropping verification or guessing alternate names. No PBF/checksum bodies were downloaded.
- 2026-10-09, Eurostat, use actual acquisition date as vintage and directory for both all-years TSV archives; reset stale checksums when that date changes. Key download updates by unique entry id (superseding path-keyed download updates) so the date-dependent path can be persisted. Restricted registration remains path-based.
- 2026-10-09, validation, `uv run --locked --offline ruff check .` passes and `uv run --locked --offline pytest -q` reports **61 tests passed**, including producer/community filtering, multiple-resource inventory, IGN pagination/Corsica/retry pacing, request-limit configuration validation, separate OSM/MD5 availability, metadata-only CLI discovery, nonfatal GTFS failures, actual-date Eurostat paths, offline dry runs, and an actual local DuckDB Parquet bounding-box test. Saved [the full dry-run output](data/acquire_dry_run.txt): **690 HTTP downloads proposed, 1 Overture extraction, 27 unavailable/checksum-blocked entries, 8 manual/restricted skips**. Exit 0; the manifest is unchanged by dry run and no acquisition records were written.
- 2026-10-09, OSM size-only verification, Geofabrik publishes no `.md5` sidecar for dated regional extracts (confirmed: all 26 exact sidecar URLs returned HTTP 404). `discover_osm` now does one HEAD per neighbouring PBF, captures the advertised `Content-Length` as `expected_size_bytes`, and no longer requests or configures `md5_url`/`md5_available` for these 26 entries. `download_source` now classifies `verified` as `True` (checksum matched), the literal `"size"` (only `expected_size_bytes` matched `Content-Length`, no checksum available), or `False` (neither); `SourceFile.verified` accepts `bool | Literal["size"] | None`. France's `osm-2022`/`osm-2024` entries are untouched and keep their real `.md5` checks at download time.
- 2026-10-09, TCL Lyon GTFS, transport.data.gouv.fr tags resource **81943** (the current SYTRAL Mobilités feed, `datagouv_id abebedc6-28cf-4e2e-9c64-db57a40156f8`) as a community copy even though it is the producer's own published URL, which excluded it from the producer-only catalog; resource **65812** (the deprecated 2022 Grand Lyon open-data URL) was the only resource retained, and it is unavailable. Added `gtfs_dropped_resource_ids` and `gtfs_resource_overrides` to [config/acquisition.yaml](../config/acquisition.yaml) so `discover_gtfs` reproducibly drops 65812 and force-includes 81943 at its stable `data.gouv.fr` redirect URL on every re-discovery, instead of hand-editing the manifest. 81943 is now the sole TCL Lyon entry.
- 2026-10-09, download fallback, added a generic `fallback_url` field to `SourceFile` (HTTP access only) and a `download_source` retry: on `httpx.HTTPError`, `ChecksumMismatchError`, `SizeMismatchError` or `UnexpectedHtmlResponseError` from the primary URL, it retries once against `fallback_url` (if configured) and records a note that the fallback was used; the manifest's `url` field stays the primary. Configured resource 81943's `fallback_url` to the Mobility Database copy `https://files.mobilitydatabase.org/tdg-81943/tdg-81943-202610090009/tdg-81943-202610090009.zip`. After dropping 65812, **no other GTFS resource is currently flagged unavailable** in the producer-only catalog, so no further Mobility Database fallback was needed for this pass; the override/fallback mechanism in config is reusable if one resurfaces.
- 2026-10-09, re-validation, re-ran `uv run --locked --offline ruff check .` (clean) and `uv run --locked --offline pytest -q` (**67 tests passed**, including new size-only verification, fallback-on-failure/fallback-also-fails, drop/override, and a real-config TCL Lyon regression test). Re-ran `--discover --dataset osm` and `--discover --dataset gtfs` to regenerate the manifest; GTFS step-0 coverage now reports **TCL Lyon: 1 available resource** (previously missing). Regenerated [the dry-run output](data/acquire_dry_run.txt): **717 HTTP downloads proposed, 1 Overture extraction, 0 unavailable/checksum-blocked entries (down from 27), 8 manual/restricted skips**. Exit 0.
- 2026-10-09, excluded community GTFS resources audit, checked all 12 datasets whose only remaining community-tagged (and thus excluded) GTFS resource might have left them with no producer feed, the TCL Lyon pattern. For every one, the dataset keeps another resource that is genuinely a producer copy (format GTFS, available, not community-tagged): IDFM (2, duplicates of the kept STIF feed 80921), Astuce Rouen Normandie (1, duplicate of 64973), CAESM zone Sud (2, duplicates of 79897), Mouvéo Audomarois (1, duplicate of 83987), Horizon Châteauroux (1, duplicate of 84169), TUD Digne (1, duplicate of 83915), Transp'Or (1, duplicate of 84099), T'CAP Privas (1, duplicate of its own two kept resources 79272/81342), TUB Decazeville (2, duplicates of 11492). All 12 are true duplicates; none needed an override. Recorded the full list, with dataset id/slug/title, network (covered area), excluded resource id/URL, sibling producer resource ids and decision, in [config/gtfs_excluded_community_resources.csv](../config/gtfs_excluded_community_resources.csv). Added a `discover_gtfs` safeguard: whenever excluding a community-tagged resource would leave a dataset with zero kept GTFS resources, it now logs a warning naming the dataset, so a future TCL-Lyon-style case is caught automatically instead of silently losing coverage.

- 2026-10-09, France OSM correction (sections 5.1/5.3), the user explicitly approved overriding section 5.3's incorrect claim that dated Geofabrik files have `.md5` sidecars, without editing the specification. This supersedes the earlier progress/checklist claim that France's sidecars exist. HEAD-only requests returned HTTP 200 and `Content-Length` **4,138,048,011 bytes** for `osm-2022` and **4,499,503,510 bytes** for `osm-2024`; stored these in the manifest and removed both `md5_url` values. No PBF data was fetched.
- 2026-10-09, France OSM discovery, refresh configured France entries together with the 26 neighbouring extracts, retaining France ids and paths and requesting no sidecars. Downloads store SHA-256 and `verified: size`; a matching stored local digest on rerun does not upgrade that classification to a provider checksum match.
- 2026-10-09, acquisition batches, continue after HTTP, filesystem, validation or DuckDB entry failures for any source, persist successful records, and print downloaded/already-present/skipped/failed counts plus each failure's id/reason. Actual acquisitions exit 1 for any failed or known-unavailable entry (including GTFS); retain existing exit 2 for manual/restricted skips without failures and offline dry-run exit 0. GTFS failure metadata remains recorded as before.
- 2026-10-09, idempotency, compare recorded local size and SHA-256 (and cached MD5 when supplied) before fetching a checksum sidecar or data. Preserve recorded verification and download date; changed local content is downloaded again. Existing Overture acquisition metadata in the user's worktree was preserved and excluded from the fix commit.
- 2026-10-09, validation, regression tests first reproduced **9 failures / 40 passes**; additional uppercase cached-MD5 coverage reproduced 2 classification failures before normalization. Final `uv run ruff check .` is clean and `uv run pytest -q` reports **81 passed**, including both France downloads with mocked bytes, offline reruns, corruption detection, HTTP/S3 batch continuation, persisted successes, summary counts/reasons, and nonzero GTFS/unavailable outcomes. No dependencies added.

- 2026-10-09, acquisition robustness (sections 5.1/5.4/5.6), persist each completed
  file before starting the next one, with unique same-directory temporary files.
  Replacement makes at most five attempts, waiting one second only on
  `PermissionError`; terminal write failures are logged and stop acquisition.
  A Windows regression reproduced our own YAML reader holding a replacement
  lock; manifest readers now close the handle before parsing. Failed attempts
  leave the previous manifest intact and clean up their temporary file.
- 2026-10-09, GTFS archive policy, user explicitly chose **only the requested
  resource's latest permanent URL**, less than 60 days old, with a valid GTFS
  ZIP before publication. No older archives, sibling downloads or Mobility
  Database fallbacks for identified GTFS resources. Dataset detail history is
  top-level, keyed by `resource_id`, with `payload.permanent_url` and
  `payload.download_datetime`; verified against the public Le Puy API response.
  Archive URL/date/resource id are separate manifest fields; the producer URL
  stays unchanged. The GTFS read timeout is configured at 300 seconds.
- 2026-10-09, GTFS recovery, **81023 (STAS)** and **84089 (Saint-Sulpice-la-Pointe)**
  downloaded from their producer URLs with the longer timeout. **81042
  (Aire'MOB)** returned HTTP 204 and was recovered from its own **2026-09-01**
  archive, with provenance and local size/SHA-256 persisted. **83905 (Le Puy)**
  and its latest **2026-10-01** archive both contain HTML; the already downloaded
  **83906** passes the offline check. Per user instruction, 83905 is recorded as
  `broken resource, dataset covered by 83906`, excluded and not counted as a
  failure. The same local sibling validation applies to any failed resource;
  exclusions are rechecked if covering files disappear.
- 2026-10-09, offline GTFS inspection, added `--check-gtfs`, which writes ZIP CRC
  validity, required/present files, flex indicators, effective first/last
  service dates, expiry, stop/trip counts, agency names, WGS84 bounding box and
  explicit errors to [the inventory](../config/gtfs_inventory.csv). Calendar
  weekday flags and date exceptions are applied only to service ids used by
  trips. Metadata tables are streamed to scratch space and read with DuckDB;
  raw files and the manifest are unchanged by the check. This is acquisition
  triage, not a full GTFS validator; see [the data page](data/gtfs.md).
- 2026-10-09, Filosofi temporal validation, added and downloaded both supplied
  **2019** INSEE ZIPs under `data/raw/filosofi/2019/`: natural level **6,282,711
  bytes**, 200 m benchmark **61,770,743 bytes**, with dates and local SHA-256 in
  the manifest. No provider checksum was available, so `verified: false`.
  The current spec places the temporal test in **section 6.5**, not 6.6.
- 2026-10-09, validation, acceptance tests first reproduced **11 failures /
  35 passes**, plus the absent GTFS-check module; later repros covered stale
  exclusions, Windows reader locks and stale archive provenance. Final
  `uv run ruff check .` passes and `uv run pytest -q` reports **108 passed**.
  The existing France OSM synthetic test now clears real acquisition hashes
  before downloading mock bytes, keeping tests independent of downloaded data.
  No dependency added.
- 2026-10-09, national offline check, run after implementation commit `c36491b`:
  **552 configured resources**, **551 downloaded**, **550 valid ZIPs**,
  **536 feeds passing all checks**, **15 downloaded files with errors**,
  **47 expired feeds**, **18 files with flex/on-demand indicators**.
  Expiry and flex counts overlap the other categories. The only missing file is
  excluded resource **83905**, covered by validated **83906** (service through
  **2027-08-28**). Command exit **0**; manifest SHA-256 unchanged; no network or
  raw-file modification/deletion.
- 2026-10-09, feed issues retained in the inventory: **82278** is not a ZIP
  (the published GTFS-RT `.proto` URL); **83019** is an outer ZIP containing a
  nested feed, not GTFS tables at that level; **83820** contains only agency and
  stops. **78904/84240/83511** have CSV parsing errors (bounded follow-up samples
  confirmed an unescaped quote, a short row and mixed line endings);
  **81652/81649/84018** have incorrect calendar exception headers.
  **14652/84068/83627/83629/78387/12616** have no effective service dates for
  their trips. All files remain untouched for review; no permissive parser
  fallback, alternate filename guess, sibling download or automatic deletion.
  Full facts, dates and errors are persisted in
  [the checked inventory](../config/gtfs_inventory.csv).
- 2026-10-12, step 0, built the rebuild test entirely in `mobgrid/pt`
  (`gtfs_clean.py` exact-date service selection, `stop_tables.py` OSM
  public-transport stop extraction and GTFS pattern extraction,
  `gtfs_rebuild.py` match/score/cut engine, `epci.py` EPCI polygon
  membership, `calibrate.py` the calibration driver, `report.py` the
  markdown writer), configured in `config/gtfs_rebuild.yaml`. Reference
  date **2026-10-13** (Tuesday, in school term, inside every test
  network's configured GTFS validity window, including STAR Rennes's
  split timetable versions). OSM mode-family classification (bus, tram,
  metro, rail) is a documented tag-priority rule in `stop_tables.py`, not
  a config value, since it is deterministic classification logic rather
  than a tunable threshold.
- 2026-10-12, step 0 performance, OSM extraction reads the PBF in three
  passes (node coordinates without tags, matching ways, matching nodes)
  instead of carrying a `tags` MAP for every node, and the lifecycle-tag
  exclusion uses `list_filter` instead of a correlated `EXISTS`/`UNNEST`
  subquery (250s to 65s on a France-wide way scan in testing). GTFS
  pattern grouping hashes the ordered stop sequence before `GROUP BY`
  instead of grouping by the `LIST` column directly, and IDFM/STAR
  Rennes's `trips.txt`/`stop_times.txt` (IDFM's `stop_times.txt` is
  1.1 GB) are pre-filtered to the needed routes with a streaming Python
  pass before DuckDB reads them, since only a handful of metro routes are
  needed from otherwise huge national/regional feeds. The EPCI-polygon
  union is a materialised `TEMP TABLE`, not a `VIEW` (a view recomputed
  the union, read and reprojection on every query: about 70-180s per
  query; the table drops this to under 0.2s), with a bounding-box
  candidate table computed before the exact `ST_Within` test. OSM public
  transport stops are cached once per dated extract to
  `data/interim/osm_pt_stops/{stamp}.parquet`; later runs only read the
  Parquet. Even with all of this, the real run over 8 networks and both
  OSM dates took about **2 hours**, dominated by two full-France OSM
  scans (the OSM bounding box is close to national because a few SNCF
  long-distance patterns reach several test EPCIs).
- 2026-10-12, step 0 calibration result, chosen on the known cases of
  section 5.6: **r = 100 m, k = 2, theta (bus) = 0.70, theta (tram) =
  theta (metro) = theta (rail) = 0.50**. Metro (F1 0.75) and tram (F1
  0.67) fit reasonably; **bus does not** (F1 <= 0.02 at every grid point;
  about half of all ~1,570 route-level bus cases, almost all expected
  "kept", score below any candidate theta). The most likely cause is
  genuinely sparse bus-stop mapping in the dated 2022/2024 OSM extracts,
  which section 5.6 names as the least complete family, not a code
  defect; metro/tram stops are far more consistently pre-mapped. Marked
  `TODO(confirm)` in `config/gtfs_rebuild.yaml`; do not use the bus theta
  for scenario triage before reviewing a sample of its "dropped" routes
  by hand. Lyon's BHNS Part-Dieu - Sept-Chemins case has no confirmed
  opening date ([TO CONFIRM], section 5.6) and is reported for manual
  review only, matched to its closest current route (125) by name, not
  scored. Full per-case results, the complete score table, per-EPCI
  dropped/cut bus lines and the rail manual-review list are in
  [the committed report](data/step0_gtfs_rebuild.md).
- 2026-10-12, step 0 rural EPCI coverage (resolves the pending open
  point below), checked spatially with each network's real GTFS stops
  against the exact 2026 EPCI polygon, not by feed presence: **Couserans-
  Pyrénées is covered** (30 liO Occitanie patterns intersect its
  polygon); **Marche Occitane - Val d'Anglin has no liO, Rémi or SNCF
  stop inside its polygon** (0 of all three), consistent with "no
  network of its own" but showing that even the regional coach/rail
  networks named in the spec text do not call directly inside this
  EPCI's communes.
- 2026-10-16, code-review follow-up on the openings-list policy
  enforcement and the PT change catalogue:
  - **`apply_openings_matches` no longer hardcodes its confidence
    thresholds.** `include_row_confidence`/`apply_match_confidence` are
    now keyword parameters (defaulting to today's configured values,
    `high`/`medium` and `exact`/`stop-confirmed`, only for a caller with
    no loaded policy); `mobgrid.pt apply-openings` (now also takes
    `--config`, like `map-and-apply-all`) and `map-and-apply-all` both
    pass `national_policy.openings_list.include_row_confidence`/
    `apply_match_confidence` through explicitly, and `report.py` passes
    the same fields from the config it already has when one is
    configured. Previously, editing these two config fields would have
    silently desynced the report's description from what was actually
    applied. Tested in
    `tests/mobgrid/pt/test_pt_openings.py
    ::test_apply_openings_matches_uses_configured_confidence_thresholds`.
  - **`write_from_openings` no longer crashes on an existing, empty
    `pt_changes.yaml`.** `yaml.safe_load` returns `None` for an empty or
    whitespace-only file; `raw = yaml.safe_load(...) or {}` restores the
    previous "missing file" fallback for that case too. Tested in
    `tests/mobgrid/pt/test_pt_changes.py
    ::test_write_from_openings_treats_an_empty_file_as_an_empty_mapping`.
  - **`removed_route_keys` now returns one `(GTFS resource id, route_id)`
    key regardless of source**, fixing the network-naming mismatch
    flagged below under "Fixed (2026-10-16 follow-up)": it takes a
    `network_resource_ids` mapping (built by the new
    `mobgrid.pt.pt_changes.build_network_resource_ids` from
    `GtfsRebuildConfig.networks` plus
    `national_policy.openings_list.network_resource_ids`) and an optional
    `mode_split_network_resource_ids`, so `confirmed`'s config slug and
    `from_openings`'s raw CSV network string resolve to the same key when
    they name the same physical network. `resolve_route_presence` and
    `resolve_route_edits`/`collect_edit_specs` remain uncalled by any
    pipeline code (see the open point added below) -- this fix only
    changes `removed_route_keys`'s own key space for whenever that future
    consumer arrives.
  - **Rewrote `test_only_confirmed_and_dropped_openings_changes_are_subtracted`**
    (now `test_removed_route_keys_equals_confirmed_plus_openings_drops_only`):
    it encoded a stale assumption that `to_review`/`not_applied` screening
    candidates are always disjoint from applied drops, which is false for
    real data (TCL Lyon's `TB12` is both `candidate_tcl_lyon_TB12`, old
    automatic OSM screening, informational only, and `ARA-08`, a real
    openings-list `new_line` drop). The acceptance test now asserts the
    current policy directly: the routes removed from a past state equal
    exactly `changes_after` plus the openings list's `drop` instructions,
    and clearing `to_review`/`not_applied` entirely never changes
    `removed_route_keys()`'s result, using TB12 as the proof case
    (section 5.6 point 6: these lists are informational only).
- 2026-10-16, national `map-and-apply-all` run follow-up: fixed the 15
  rows that carried a real `remove` instruction but were not applied.
  - **Paris metro "M"-prefix normalisation** (IDF-01 M4, IDF-02 M12,
    IDF-10 M11, IDF-11/IDF-12/IDF-14 M14): the openings CSV conventionally
    writes a numbered Paris metro line as `"M4"`/`"M11"`/`"M12"`/`"M14"`,
    but every checked metro feed's own `route_short_name` (IDFM, Lyon,
    Rennes) is bare -- IDFM's numbered lines never carry the `M` at all,
    and letter-coded lines (Lyon A-D, Rennes a/b) were never `M`-prefixed
    in the CSV either. `mobgrid.pt.pt_openings.normalise_line_name` now
    takes an optional `mode` and strips a leading `M`/`m` only when
    `mode="metro"` and it is immediately followed by a digit (never for a
    bare letter code), so it only ever fires for the one real convention
    mismatch, not by hardcoding the four known line numbers. Tested in
    `tests/mobgrid/pt/test_pt_openings.py
    ::test_normalise_line_name_strips_metro_m_prefix_for_numbered_lines`
    and `::test_metro_m_prefix_matches_the_bare_gtfs_short_name` (plus a
    regression test that letter codes are never touched).
  - **Multi-route `new_station`/`extension` rows** (NAQ-02 TER 42, 8
    routes; NAQ-10 TER 41/42, 3; PDL-03 TER 22/24, 2): a `new_station`/
    `extension` row matched to several identically-named same-corridor
    route variants (unlike `new_line`/`reopening`, safe to apply to every
    variant by identity alone) is now narrowed by `mobgrid.pt.pt_openings
    ._match_by_name` to only the variants that actually call at the
    hinted stop (`section_from`/`section_to`), using the existing
    `_disambiguate_by_stops` narrowing; a variant that does not call
    there is excluded from the mapping CSV's `candidate_route_ids` and
    named in its `notes`, never guessed in. `apply_openings_matches`'s
    former `new_line`/`reopening`-only multi-route gate is retired
    entirely, since the same four instruction-capable change types now
    all either apply by identity (`new_line`/`reopening`) or have already
    been narrowed to the calling routes by the mapping step
    (`extension`/`new_station`) -- one `OpeningDerivedChange` per route
    id either way. Tested in `tests/mobgrid/pt/test_pt_openings.py
    ::test_new_station_narrows_same_corridor_routes_to_those_calling_there`,
    `::test_extension_keeps_every_route_when_all_of_them_call_at_the_anchor`,
    `::test_new_line_is_never_narrowed_by_the_new_station_extension_rule`
    and `::test_apply_openings_matches_allows_a_multi_route_extension_match`.
  - **Whole-mode-family stop-name fallback** (IDF-17 Tzen 4, GES-06 Mettis
    A, NAQ-03 Péribus BHNS Est-Ouest, PAC-05 Lebus+ Aubagne-Gémenos, OCC-05
    Pont-Saint-Esprit-Avignon, OCC-13 Montréjeau-Luchon): a row still left
    `none`/`ambiguous` after ordinary line-name matching now falls back to
    searching every route of its own mode family by `section_from`/
    `section_to` stop names alone, ignoring line names entirely
    (`mobgrid.pt.pt_openings._match_by_stop_names_within_mode`). Unlike
    `_disambiguate_by_stops` (narrows an already name-matched handful,
    where matching *either* hint is enough), this requires *every*
    non-empty hint to be served by the *same* route -- a single-hint
    match across a whole family (hundreds of routes) is far more likely
    to be coincidental -- and is accepted only when it narrows to exactly
    one route, never guessed. Spot-checked against the real cached IDFM
    feed: IDF-17 (Tzen 4) stays correctly unresolved, since neither
    Tzen1 nor Tzen4's real GTFS stops are named "Viry-Châtillon" at all
    (a genuine CSV-vs-GTFS place-name mismatch, not a bug); the mechanism
    itself is proven with synthetic fixtures in `tests/mobgrid/pt
    /test_pt_openings.py
    ::test_stop_name_fallback_resolves_a_row_with_no_line_name_match`,
    `::test_stop_name_fallback_refuses_to_guess_between_two_matching_routes`
    and `::test_stop_name_fallback_also_resolves_an_ambiguous_name_match`.
    Some of the six rows may still end up correctly unresolved after a
    real rerun, logged rather than guessed -- that is by design.
  - **WARNING/INFO logging split** (section 5.6 point 6): `apply_openings
    _matches` now classifies every not-applied row instead of logging all
    of them the same way. A row whose `change_type` can never give an
    instruction (`restructuring`/`renaming`/`suspension`/`closure`/
    `relocation`) or whose state is never `remove` (e.g. a `planned_not_
    open` line) is counted under `not_applied_by_design` (one count per
    reason: `non_instruction_change_type`, `no_remove_state`,
    `low_confidence`), logged at INFO; only a row that *does* carry a
    real `remove` instruction (an accepted-confidence, instruction-capable
    row) but whose match failed is logged at WARNING, in `OpeningsApplica
    tion.warnings`, one line per row. `mobgrid.pt.cli._log_openings_appli
    cation` and `report.py`'s `_openings_application` both use the new
    fields; the now-impossible "missing change_type" check and the
    `_MULTI_ROUTE_CHANGE_TYPES` multi-route gate were removed as dead
    code (an instruction-necessary row's `change_type` is always one of
    the four known values by construction). Tested in `tests/mobgrid/pt
    /test_pt_openings.py::test_ambiguous_row_is_a_warning_and_low_confidence_row_is_info`
    and `::test_apply_openings_matches_counts_rows_with_no_instruction_as_info`.
- 2026-10-16, reconciliation of the full national run (no new run
  needed, read from the existing `config/pt_changes.yaml`/
  `config/pt_openings_mapping.csv` and the day's own
  `logs/2026-10-16_pt_openings_map_and_apply_all.log`):
  - **Confirmed no regression.** All 120 openings-list rows fall into
    exactly one of six row-level categories (applied 53, remove-not-
    applied/warnings 5, low confidence 19, no remove state 13,
    non-instruction change type 22, known gap 8 -- sums to 120). The
    reported "136" was `len(result.applied)` (route-level: 5 rows now
    resolve to several routes -- `GES-05`×6, `NAQ-02`×8, `NAQ-10`×3,
    `NAQ-11`×2, `PDL-03`×2, 16 extra entries -- 69+5+54+8 = 136) added to
    the other, row-level counts; comparing the pre-fix run (11:43/14:06
    in the same log, confirmed still pre-fix by `IDF-01 ... match_
    confidence='none'`) to the current one by row shows 10 rows gained
    (the metro six, `NAQ-02`, `NAQ-10`, `OCC-13`, `PDL-03`, as intended)
    and 17 rows "lost" -- all 17 are `restructuring`/`renaming`/
    `suspension` rows (never an instruction regardless of state) or
    `extension`/`new_line` rows whose state is `keep`/`keep`
    (`planned_not_open`, no instruction yet); none ever produced a real
    instruction before or after, so today's `not_applied_by_design`
    reclassification only stopped writing their old, functionally-inert
    "for the record" entries into `from_openings` -- no route's presence
    in a built state changes.
  - **Fixed the bookkeeping**: `OpeningsApplication` gained
    `applied_opening_ids` (row-level, distinct `opening_id`s) and
    `row_counts()` (one count per the six categories, row-level
    throughout); `apply_openings_matches` now raises if they do not sum
    to the number of CSV rows read, so a future miscount or
    double-counted row is caught immediately rather than silently
    reported wrong. `cli.py`/`report.py` report applied rows and
    route-level edits as two separate numbers. Tested in
    `tests/mobgrid/pt/test_pt_openings.py
    ::test_row_counts_sum_to_total_rows_and_distinguish_route_level_edits`
    (synthetic, one row per category plus a multi-route row) and
    `::test_real_openings_list_row_counts_reconcile_to_the_total` (the
    real committed CSV/mapping/config, no new run).
  - **5 residual warnings accepted as gaps** (IDF-17 Tzen 4, GES-06
    Mettis A, NAQ-03 BHNS Est-Ouest, OCC-05 Pont-Saint-Esprit-Avignon,
    PAC-05 Lebus+ Aubagne-Gémenos): each stays `match_confidence=
    'none'`/`'ambiguous'` after both the ordinary line-name pipeline and
    the whole-mode-family stop-name fallback, a genuine CSV-vs-GTFS
    mismatch (free-text place names, e.g. "Viry-Châtillon", that do not
    literally occur as a GTFS `stop_name` on the real feed, confirmed by
    spot-checking IDF-17 against the cached IDFM feed in the previous
    entry) rather than a code gap; recorded here rather than re-attempted
    automatically, per the national policy's "log it, never guess" rule.
  - **`map-and-apply-all` now reads each GTFS resource once.** Grouping
    by network-name alias (one `run_mapping` call per
    `network_resource_ids` key) read the same resource repeatedly --
    IDFM's resource 80921 alone 5 times ("IDFM", "IDFM (operator
    Transdev...)", "Keolis Tisse (IDFM)", "RATP (IDFM)", "RATP; Société
    des grands projets (IDFM)"), since `load_openings_rows`'s substring
    match already made some of those aliases redundant with each other
    (e.g. `network_contains="IDFM"` alone already matches
    `"RATP (IDFM)"` rows too). `_run_map_and_apply_all` now groups every
    alias by its *resolved resource id* first and extracts/reads it once
    per resource, via the new `mobgrid.pt.pt_openings
    .run_mapping_for_networks`/`load_openings_rows_for_networks` (one
    `propose_route_matches` call covering every alias's rows in a single
    pass) and a `get_table_dir` cache shared with the mode-split loop (so
    a resource used by both a flat alias and `"TER Occitanie (liO)"`'s
    mode-split entry, e.g. SNCF's 83582, is also read only once). Tested
    in `tests/mobgrid/pt/test_pt_cli_map_and_apply_all.py
    ::test_map_and_apply_all_reads_each_resource_once` (two network-name
    aliases sharing one resource id; asserts the extraction call is made
    exactly once per distinct resource id, and both aliases' rows still
    map correctly).
- 2026-10-20, step 11 (section 9.9, step 11 round 9 then round 12):
  **reversed** the round-5 decision that an implausibly fast bike trip,
  while flagged by the door-to-door speed check, is reported but *not*
  distance-corrected (unlike walk and car), because cycling's main
  energy term is time-based. That reasoning missed that the formula's
  "stops" sub-term still multiplies by `distance_km` and by the
  (distance-derived) ride speed squared (section 9.7); an uncorrected
  implausible distance still reaches total energy through it. Found when
  the user asked why the 2008-2019 compare figure's per-group bars were
  all close (2019 mostly slightly higher) while the 2008 *overall* mean
  was far higher: traced to 3 ENTD 2008 cycling trips declared at
  c. 360-376 km in 65-90 min (245-347 km/h); the worst one alone produced
  ~1.3M kJ for its one day, and its section 9.9 population weight
  (c. 20,400 person-days, about 9.6% of the whole multimodal group's
  weight) dominated every "overall" figure/table for 2008. **New
  decision:** bike's flagged distance is corrected exactly like walk's
  and car's (same median-speed-of-not-flagged-trips rule,
  `trip_legs.build_trip_legs`'s "corrected" CTE, new
  `cycle_median_speed_kmh`); EMP 2019 is unaffected, since 0 of its 1,023
  cycle trips were ever flagged. Before -> after (ENTD 2008, density
  proxy): multimodal group mean 1,642.6 -> 687.7 kJ (kh), CI
  [664.7, 3724.7] -> [660.6, 714.9]; cycle group mean 601.9 -> 588.0 kJ
  (cp); overall (all groups) mean 625.0/572.8 -> 533.3/481.1 kJ (kh/cp);
  calibrated P0 47.5 -> 34.0 W (2019: 34.8 W, now close). Regression test
  `test_implausibly_fast_cycle_trip_has_its_distance_corrected`
  (`tests/mobgrid/budget/test_emp2019.py`) pins the corrected distance
  and that a flagged trip's energy stays the same order of magnitude as
  a plausible one. See also `CHANGELOG.md`.
- 2026-10-20, step 11 wrap-up, unrelated pre-existing test failure found
  while re-running the full suite (not caused by, or fixed in, this
  branch; left for the step-0 GTFS rebuild work): `tests/mobgrid/pt
  /test_calibration_pilot.py::test_chosen_parameters_resolve_the_clear_cut_known_cases`
  fails with `AttributeError: 'dict' object has no attribute 'r_m'`.
  Root cause (confirmed via `git log -S "chosen: dict"` and a scratch
  `main` worktree with the same local `data/results/step0_gtfs_rebuild
  /calibration_run.pkl` and `data/interim/osm_pt_stops` cache: fails
  identically on `main`, so this is pre-existing, not introduced here):
  commit `b7be54e` ("Step 0: route relation extraction, memory
  settings", 2026-10-13) changed `GtfsRebuildConfig.chosen` from a single
  `ChosenFamilyParameters` to `dict[ModeFamily, ChosenFamilyParameters]`
  (per-mode-family calibration, `packages/mobgrid/pt/config.py`) without
  updating this test, which still does `chosen = _CONFIG.chosen;
  chosen.r_m`. Not a stale pickle (the pickle, dated 2026-10-12, is read
  later in the same test via `run.final_evaluations`, never reached);
  the likely fix is updating the test to index the per-family dict (e.g.
  `chosen["bus"].r_m`, or iterate every family), not regenerating the
  pickle or changing the loader. No GitHub issue filed: no issue/PR
  write tool or `gh` CLI was available in this environment; recorded
  here and in the `step/mobgrid-budget-entd2008` PR description instead.
