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

## Execution order

Wait for the running jobs 2024 pass to finish before starting these commands;
the jobs national lock is global and the area runner does not reserve memory
against concurrent national passes. Resume jobs 2022 and prepare nature 2023
if it is not already complete:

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
coverage and disk use have not been measured.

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
Start with `--workers 1` until per-worker process memory is measured.
