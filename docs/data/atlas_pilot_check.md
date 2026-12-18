# Accessibility atlas pilot check (N2b item 1)

## Status

The atlas implementation has passed synthetic acceptance tests. No Gironde
pilot run was started, so atlas-to-step-10 differences and atlas speed-up per
origin are not measured yet.

The existing full-product pilot baselines in
[`step10_od_pilot.md`](./step10_od_pilot.md) are 2.603 ms/origin for bike,
39.382 ms/origin for car free flow and 36.001 ms/origin for AM car. The car
free-flow full-product run took 271.1 seconds, over the two-minute run limit.

## Commands

Run these in the project environment to produce the atlas pilot products:

```powershell
python -m mobgrid.od run --state 2021 --area pilot --mode walk --products atlas
python -m mobgrid.od run --state 2021 --area pilot --mode bike --products atlas
python -m mobgrid.od run --state 2021 --area pilot --mode car --products atlas --period free_flow
python -m mobgrid.od run --state 2021 --area pilot --mode car --products atlas
```

The final car command uses the configured AM school-term period. Atlas search
times per origin are written to each run summary. Compare job counts to the
complete one-minute step-10 curve bins below 15 and 30 minutes, and nearest
times to the step-10 nearest product, applying the specified zero-minute
own-cell rule. Record the measured differences and per-origin speed-up here
after the pilot runs; none are inferred from the existing full-product times.
