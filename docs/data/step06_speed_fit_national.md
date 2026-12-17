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

This is not an end-to-end national pipeline. Exact-core preparation, area
orchestration, cross-owner edge feature assembly
and executable report remain pending. A pooled edge may have observations from
more than one owner: preserve all its observations and verify its features
before choosing one representation. The old per-area feature output alone
cannot safely provide that pooled target, a Gironde-only refit or Gironde-only
scoring. No national fit, numeric report or runnable national-fit command is
available yet.
