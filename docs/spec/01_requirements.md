# 1. Purpose and requirements

The table translates the project requirements into design constraints.

| Requirement | Design implication |
|---|---|
| Time and distance per mode, per O-D pair, at cell scale; feeds the mobility model (section 10.4): mode use, time per mode, destinations | Store time and distance for every mode. For PT, also store components (access, wait, in-vehicle, transfers, egress, boardings) and the lines used. |
| Bodily energy per mode, to explain mode choice | Energy built leg by leg along each path, slope-dependent for walking and cycling, body mass explicit; stored in kJ above rest (section 9). |
| A fixed distribution of daily travel time per mode, within which each person's time is allocated by the time their activities require; mode use from equipment, income, household type, population category and accessibility | f_m, minutes per user day of each mode, national, from EMP 2019 for the reference scope of section 9.9 (local round trips made to do something at a destination) and its seven variants, checked on ENTD 2008; day patterns of mode use; allocation by national rank; total daily time and the budgets per population category as outputs; daily energy in parallel (sections 9.9 and 10.4). |
| Accessibility to jobs, services, nature and people within time, distance or energy limits; nearest service by type | Computed inside the routing pass at full resolution, never from aggregated O-D data (sections 4.5 and 10.2). |
| Walk and PT at 200 m; bike and car at 1 km | 200 m origins and destinations for walk and PT, 1 km for bike and car; storage can aggregate, accessibility does not. |
| Origins: individuals, households, buildings at 200 m | Filosofi 2021 natural level redistributed with Fichiers fonciers main residences located from the cadastral plan; Filosofi-like 2023 (section 6). |
| Opportunities: jobs, services, nature, social, varying with macro-economic dynamics | Control totals times allocation keys, per year and scenario, in one flagged destination grid (section 7). |
| Car times from measured speeds: free-flow speeds fitted on radar-car speeds; peak factors from road-operator stations and travel surveys in paper 1; congestion assignment later | Capacity and class on every edge of the reduced car network; congestion through BPR functions calibrated on that network (section 12). |
| Origins in metropolitan France; destinations include nearby foreign NUTS3 (later NUTS2) | Networks, jobs and nature extend beyond the border (no population or services abroad), plus a routing halo so French-to-French trips can transit abroad when faster. |
| Dynamic scenarios, including very large ones (station reopenings across France, redistribution of jobs and buildings) | Event timeline, automatic triage of edits, error bounds, full runs parallel by tile when needed (section 11). |
| Data searched online through available APIs | One acquisition package driven by a manifest of versioned sources (section 5). |
| Coherent reference years | Baseline 2021, second state 2023, one dating rule (section 5.2). |
| Python, as fast as possible; implemented with Claude Code and GitHub agents | DuckDB and Arrow for tables, numba for searches; repository, conventions and first files specified in section 14. |
