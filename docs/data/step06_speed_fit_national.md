# National free-flow speed fit

Status: **pending**. No national radar observations were matched or fitted.
The national road pass and area networks are not yet available.

Section 8.1 requires a separate fit for each network vintage, including 2023.
Both fits use the configured radar files and the existing pilot fitting rules.
The national report must give group/context training counts, coefficients and
tile-cross-validated errors against Gironde, plus national out-of-fold errors
on Gironde. Counts below the configured disclosure threshold are suppressed.

The current synthetic-tested groundwork can extract the relevant 200 m activity
cells from N1's national origins and jobs tables, pool area feature tables and
score a national fit on Gironde. It is not an end-to-end national pipeline:
area-core matching, feature construction and report execution remain pending.

Open point: the pilot's held-out prediction code standardizes numeric values
without clipping them to each fold's training range, while section 8.1 says
predictions are clipped. The groundwork reuses that pilot cross-validation
unchanged; whether to change cross-validation needs a decision before fitting.
