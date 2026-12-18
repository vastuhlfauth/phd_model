# Project instructions

## What this project is

A Python pipeline that builds, for metropolitan France:

- **`landgrid`**: origins (population, households, dwellings at 200 m) and opportunities (jobs, services, nature, social) per cell, year and scenario;
- **`mobgrid`**: multimodal O-D costs and accessibility (time, distance, monetary cost) for walk, bike, car and public transport (PT).

**Energy is being removed (decision of 18 December 2026, spec section 9.1).** The spec no longer computes bodily energy. Existing code keeps computing it until a dedicated removal step after the national runs of December 2026: do not remove it before that step, and do not add energy to any new code. This is the one known, intended difference between code and spec; it is not a reason to stop and ask.

It covers two states (2021 and 2023) and scenarios. The full specification is in `docs/spec/`; start with `docs/spec/README.md`. **The spec is the source of truth.** When code and spec disagree, or the spec is unclear, stop and ask before writing code.

## Where things are

- `docs/spec/`: the specification, one file per section (cite as "section 9.3").
- `docs/data/`: one page per dataset (columns, types, units, samples). Read it before using a dataset. **Never guess a column name.**
- `docs/progress.md`: current state, steps, assumptions and open points. Read it first. The history is in `docs/progress/`: one log per area (`log_networks.md`, `log_time_budget.md`), newest entry first, and `decisions.md`. Search these files for your step; never read them whole.
- `config/`: every parameter, in YAML, validated with pydantic. No parameter, path, year or threshold in code.
- `data/`: raw and derived data, never committed. `data/raw/` is read-only.
- `legacy/`: previous scripts, for reference only. Do not import them.

## Conventions

- **Coordinates:** EPSG:3035 (metres) everywhere. Other systems only when reading inputs or writing maps.
- **Cell ids:** `(N // res) * 100_000 + (E // res)`, with the resolution (200 or 1000) stored alongside. INSPIRE codes `CRS3035RES{res}mN{N}E{E}` for joins with INSEE files. 25 cells of 200 m in each 1 km cell.
- **Units:**
  - time in seconds, stored in 10 s units;
  - distance in metres, stored in 10 m units;
  - energy in kJ above rest for the reference mass in `config/energy.yaml` (74 kg), stored in 0.1 kJ units;
  - net MET-minutes are derived.
- **States and geography:** 2021 and 2023. Physical stocks are dated 1 January of the following year. Communes and EPCI use the 2026 geography, NUTS the 2024 version.
- **Storage:** Parquet, partitioned by scenario, mode and tile. Integer and float32 types.

## Stack

- Python 3.12 with `uv`.
- DuckDB (spatial, httpfs) for all table work.
- pyarrow and Parquet for storage.
- numpy and numba for graph searches on CSR arrays.
- pydantic and PyYAML for configuration.
- pytest and ruff.

Rules for speed:

- No pandas or geopandas in hot paths (allowed for small reports and plots).
- No Python loops over large arrays or tables.
- Read large files lazily with DuckDB. Never load a national file in memory in a test.

## How to work

1. **One task at a time:** one step of the table in section 14.5, or one explicit request. Do not start other steps.
2. **Plan first** when a task touches more than one package or needs a new dependency; wait for approval.
3. **Tests first:** write the acceptance tests with the reference numbers of the spec, check that they fail, then implement until they pass.
4. **Keep functions small and typed,** with docstrings that state units and the spec section they implement.
5. **`[TO CONFIRM: …]` items:** use the value in `config/`, mark it with a `TODO(confirm)` comment, and list it in `docs/progress.md`. Never invent a value silently.
6. **Before finishing,** run `ruff check` on the files you changed and `pytest` on the test files you changed or added, and fix every failure. Never run the whole test suite: it takes over an hour, and I run it myself.
7. **Finish** by adding one dated entry of at most 25 lines at the top of your area's log in `docs/progress/`, decisions to `docs/progress/decisions.md`, and by updating `docs/progress.md` (step status, assumptions, open points).
8. **Read only what the task names:** the spec sections it cites (search the file for the section heading), not whole spec files; the latest entries of your area's log, not the whole history.

## Do not

- Do not edit `data/raw/`, `docs/spec/` or `legacy/`.
- Do not hard-code paths, URLs, years, thresholds or API keys. Keys come from environment variables.
- Do not add a dependency without saying why.
- Do not commit to `main`. Work on the branch of the step.

## Long-running jobs (never run them yourself)
- Never run a command that may take more than about 2 minutes: real-data runs, calibrations, pilot or national computations, downloads, or tests marked pilot.
- Instead: make the code work on synthetic fixtures, and if useful on a small real sample that runs in under 2 minutes (e.g. the Monaco or Luxembourg OSM files in data/raw/osm, or --limit N); then give me the exact command to run in my own terminal, and stop.
- Every long job is resumable (skips finished parts, checkpoints under data/interim), logs to logs/{YYYY-MM-DD}_{task}.log, and ends by writing logs/{YYYY-MM-DD}_{task}_summary.md (inputs, counts, timings, warnings, output paths).
- When I come back with a summary, read only the summary, and the end of the log if there was an error.

## Reporting and credit use
- End every task with one report of at most 15 lines: files changed, test result (passed/failed counts), commands for me to run, and at most one question.
- Never paste logs, diffs, code or long tables into the chat. Write details to docs/ or logs/ and give the path.
- Do every point of my message, then report once. If one point is blocked, note it, skip it and continue with the others; do not stop to ask unless continuing would damage data or main.
- Run only the tests of the module you changed, while working and at the end. Never run the full suite, and never leave a command running in a background shell.
- Never start long runs or downloads; give me the command, written as `python -m ...` (I run it in the project's `.venv`; `uv` is not on my PATH).