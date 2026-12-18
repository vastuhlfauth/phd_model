# National AVATAR peak model (N2a item 4, section 12)

## Status

Implementation and synthetic checks only. No national catalogue, series,
station matching or model fit has been run by the agent. Numerical national
results are pending; the `model` command replaces this page with observed/OOF
means, Duan smearing and relative errors for all stations and for Gironde,
plus the existing Gironde pilot comparison. Missing pilot observations are
reported as unavailable, never inferred from predictions.

## Download and duration

```powershell
python -m mobgrid.osm.national_avatar download
```

The configured period and filters are those of the pilot: 1 November 2023
through 31 October 2024, original A-D values only, reconstructed values excluded.
The download itself retains quality flags; cleaning applies the same speed and
flow usability rules as the pilot.

One cached `GET /operators?limit=0&include_count_points=true` discovers every
operator, not a hard-coded DIR list. The response shape and unlimited catalogue
query are verified against the public
[AVATAR Swagger documentation](https://avatar.cerema.fr/api/swagger.json).
Points are restricted to the 96 metropolitan cores in the shared 2026
department partition. All their corrected series are requested, including
flow-only points: current capability is not proof of historical speed absence.

Using the previously documented 9,787 catalogue points gives 245 batches of
40 points per month, 2,940 CSV requests. At five requests/minute with the
existing 0.5-second safety margin, pacing alone is about **10.2 hours**.
Allow **12-24 hours** for transfer time and retries; this is a planning range,
not a measured runtime. The actual metropolitan count and remaining-request
estimate are logged before CSV downloading starts.

The catalogue snapshot is retained on restart, preserving chunk identities.
Completed CSV/query/size sidecars are skipped. Each CSV is atomically promoted;
metadata promotion is atomic too. Interrupted/incomplete metadata is logged
and that request is downloaded again. CSV truncation at the API row limit
still fails explicitly. The same limiter covers catalogue and CSV requests.
Do not run another AVATAR downloader concurrently under the same public quota.

## Subsequent commands

Run expensive matching/model stages after the current road/elevation reruns
and N1 national origins/jobs assembly are complete:

```powershell
python -m mobgrid.osm.national_avatar clean
python -m mobgrid.osm.national_avatar calendar
python -m mobgrid.osm.national_avatar match
python -m mobgrid.osm.national_avatar model
```

- Cleaning is checkpointed per calendar month, not one national in-memory table.
- Point ownership uses EPSG:3035 core containment; shared-boundary ties choose
  one department deterministically. Matching reads that owner's whole halo
  network, with unchanged directional, positional and slip-road preferences.
  Matching can run before the CSV download finishes.
- Operator IDs namespace site names, so identically named sites of different
  operators are not merged in conflicts or cross-validation.
- School day types use local zones A/B/C and the separate Corse calendar.
  The pilot's Bordeaux parser defaults remain unchanged.
- Only station-edge predictors are built, using existing section 8.1 helpers.
  Activity comes from N1 national tables, including neighbouring owners; the
  subset extends 6 km to cover the 2 km shifted, 4 km inbound kernels.
- Verified unfitted car costs are checkpointed under AVATAR's own area outputs
  for matching; no existing road, elevation or pilot cost file is rewritten.
- References, period factors, area candidates, pooling and the national fit
  are checkpointed. The fit retains the pilot's features, five site folds,
  forward-selection stopping rule and Duan smearing. It requires all six
  period/day-type models and complete OOF predictions. Non-estimable selection
  diagnostics are explicitly logged and stored as null, not invalid JSON.
- The one fit uses the pilot's configured network state and the measured
  2023-2024 series; its payload records application to both configured states.

## Outputs and provisional costs

Settings are in `config/avatar_national.yaml`; pilot settings remain in
`config/network.yaml`. Outputs stay under `data/interim/avatar/national`,
raw snapshots/series under `data/raw/avatar/national`, with dated
`logs/{date}_avatar_national_{step}.log` and corresponding `_summary.md`
(status, inputs, counts, elapsed time, warnings and output directory).

`select_peak_model` returns the Gironde model with `provisional=True` and a
warning when the national fit is absent. An invalid national model fails
explicitly rather than silently falling back. The N2a `costs` runner stage uses
this selection, marks each area's peak outputs in `car_peak_model.json`, and
rechecks them when a national model becomes available. An incomplete download
prevents a partial national fit, not provisional Gironde costs. See
`step06_speed_fit_national.md` for cost prerequisites and the runner command.
