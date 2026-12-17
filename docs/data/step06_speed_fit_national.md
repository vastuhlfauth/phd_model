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
