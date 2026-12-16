# National test areas (90, 75, 48)

Measured on 2026-12-16 with `python -m common.national run --local-osm`
(the national OSM passes are not built yet, so only stages that do not read the
PBF could be run inside the two-minute limit).

| area | stage | state | result | elapsed |
|---|---|---|---|---:|
| d90 | origins (FF 2022 + downscale + composition + outputs) | 2021 | done | 139 s |
| d90 | services | 2021 | stopped at the reconciliation, see below | 240 s |
| d75, d48 | all | | not run (commands below) | |

The d90 origins run used the pilot choice files seeded by the runner, and the
composition hash check accepted them. FF aggregation (98 s of the 118 s FF step)
reads 96 coverage partitions whatever the area, so it is a fixed cost per area.
FF classification is now shared per département and vintage (`ff_shared`): the
first area computes a département, later areas reuse it, so the d90 FF staging
is not repeated for d75 or d48 beyond their own and neighbouring départements.

## Area-specific failures found

1. Services need `docs/data/bpe/counts_by_code.csv` and a `packages/` folder
   under the area root (source files are fingerprinted). `prepare_area` now seeds
   the CSV and links `packages/` like `data/raw`.
2. Services compared the final counts with the **Gironde** published BPE counts.
   This check now runs only for `reference_department` (`config/services.yaml`,
   `33`); other areas skip it. The d90 services run was not repeated (it takes
   longer than two minutes).

## Extrapolation (no stage other than origins measured on a non-pilot area)

Pilot times per state, 2021 (2023 is shorter once the BPE input is cached):
services 1,950 s (2023: 706 s), nature 132 s, destinations 98 s, jobs about
800 s (market 188, FF premises 240, agriculture 121, public sites 119, outputs
105), origins 139 s (d90). Assuming the pilot halo cost, one area takes about
1,800 s per state, and the national run about 96 areas x 2 states x 1,800 s.

| workers | wall time | note |
|---|---:|---|
| 1 | about 96 h | |
| 4 | about 24 h | |
| 8 | about 12 h | memory and disk contention not measured |

Small areas (90, 48) should be faster than the pilot, Paris (75) slower on
services and jobs because of its density. These are estimates, not measures.
The national OSM passes come on top (see the log).

## Commands

```
python -m common.national run --areas d90 d75 d48 --states 2021 2023 --workers 3
```

Run it after the national OSM passes; with `--local-osm` it runs without them
but scans the PBF per area (hours). Per-stage times are in
`logs/{date}_national_run_summary.md` and `data/areas/dXX/logs/`.
