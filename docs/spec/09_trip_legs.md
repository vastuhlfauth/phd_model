# 9. Trip legs: time

## 9.1 Unit and conventions

- **Time only (decision of 18 December 2026).** Trip legs give times in seconds and the distances of their moving legs in metres; distances also give the monetary cost (section 9.10). Bodily energy, computed in parallel until then (kJ above rest for a reference adult, with the KH and Compendium rate sets), is no longer computed: the surveys show that daily travel time per mode, not energy, is the regularity the model holds fixed (section 9.9), and energy served no other purpose. The former version of this section is kept in `archive/09_trip_legs_energy_2026-12-18.md` [Implementation pending: the code keeps computing energy until its removal, after the national runs of December 2026; no new code computes it].
- **Reference masses** still set bicycle speeds (section 9.7): the rider's mass m = 74 kg, the mean body mass of adults in France (Esteban study 2014–2016 of Santé publique France, weighted by the adult sex ratio), and the bike's mass m_bike.
- **Physical quantities only.** Outputs are times and distances. Perceived penalties (for transfers, crowding, discomfort) belong to the mode-use model (section 10.4).

## 9.2 A trip is a chain of legs

Every trip is built from legs (Figure 4). Its time is the sum over legs, T = Σ t, and its distance the sum of the distances of its moving legs. The same formulas serve the O-D computation, the scenario engine and the re-estimation of daily travel time per mode on EMP 2019 (section 9.9). Modes are compared at equal distance and at equal door-to-door time: for a given time, the distance reached (faster modes contract space).

![Figure 4. Trips as chains of legs, with the time model of each leg; red dots mark the legs where congestion or crowding act (section 9.8).](figures/fig4_trip_legs.png)

_Figure 4. Trips as chains of legs, with the time model of each leg; red dots mark the legs where congestion or crowding act (section 9.8) [TO UPDATE: the figure still shows the former energy model of each leg]._

## 9.3 Walking legs

Access and egress to stops, transfers, walking trips, and walks to and from cars and bikes all use the same formulas, applied segment by segment along the path (gradient i, length L):

```text
v(i)  = v0 · exp(−3.5·|i + 0.05|) / exp(−0.175)
t     = Σ L / v(i)
```

The speed is Tobler's (1993) hiking function rescaled so that v(0) = v0.

- **Parameters:** v0 = 4.8 km/h. The walking trips of the surveys give much lower speeds, declared distance over declared duration: 3.38 km/h in EMP 2019 (7,707 trips) and 3.63 km/h in ENTD 2008 (20,348 trips). These are door-to-door speeds, with crossings and stops on the way, and short durations are declared rounded to 5 or 10 min, so they are reported and not adopted [TO CONFIRM: keep 4.8 km/h for the walking legs of the O-D computation, or adopt a door-to-door value].
- **Gradients** are clipped to −45% and +45%.
- **Stairs and level changes** (stations, footbridges, underpasses):

```text
t_up   = Δh / 0.20 m/s
t_down = Δh / 0.30 m/s
```

On OSM steps, Δh comes from the unsmoothed elevation (section 8.1), the time is at least that of flat walking over the same length, and a bike on steps is pushed: walking time. Escalators are assumed in stations deeper than 10 m [TO CONFIRM: escalator and lift times]. OSM levels are rarely complete, so height differences come from the type of station:

| Place | Height difference | Note |
|---|---|---|
| Bus stop; tram or metro stop at street level | 0 |  |
| Rail platform change by underpass | 4 m down, then 4 m up |  |
| Rail platform change by footbridge | 7 m up, then 7 m down | Clearance above electrified tracks |
| Shallow underground station (older metro lines) | 6 m |  |
| Deep underground station (RER, newer metro lines) | 15 m | Escalators |
| Very deep station (e.g. Grand Paris Express) | 25 m | Escalators and lifts |

The heights are checked on a sample of stations.

- **Later:** walking speed in crowded stations (Fruin 1971).

## 9.4 Waiting and transfers

- **Time from timetables.** Range RAPTOR includes the initial wait in the median over the departure window, and transfer waits in each journey. A minimum transfer time applies: 2 min within a stop area, 3–5 min for rail.
- **Frequency-based approximation,** used when a scenario changes headways before timetables are regenerated:

```text
w = (h / 2) · (1 + CV²)      headways up to about 10–12 min: random arrivals
w = w_planned                longer headways: passengers time their arrival
```

h is the mean headway and CV the coefficient of variation of headways (Larson & Odoni 1981; Holroyd & Scraggs 1966). CV is zero in a timetable and positive when service is irregular: this is the reliability penalty. The limit between the two regimes is 10–12 min and w_planned = 4 min.

- **Without real-time data,** CV takes default values by mode and right of way, read from the headway-adherence levels of service of the TCQSM (Kittelson & Associates et al. 2003): A up to 0.21, B 0.22–0.30, C 0.31–0.39, D 0.40–0.52, E 0.53–0.74. Proposed: metro and rail 0.15 (A), tram on reserved track 0.25 (B), bus on bus lanes 0.35 (C), bus in mixed traffic 0.45 (D), bus in congested centres 0.60 (E). With the congestion module, the CV of buses in mixed traffic rises with the congestion index of their route.
- **Checks on EMP 2019.** EMP records door-to-door trip durations but not waits or headways, so it cannot test the CV values directly. It can test them together: modelled PT door-to-door times, which include the waits, are compared with declared PT trip durations by mode and density class; a systematic gap points to the waits, w_planned or the CV defaults.
- **Transfer legs** combine a walking leg on the foot network, the level change between platforms, and the wait for the next departure.

## 9.5 Riding public transport

- **Time:** from the timetable; scenario edits change it. Later: dwell times grow with boardings and alightings (TCQSM 2013), and buses in mixed traffic follow car congestion except on bus lanes.
- **Crowding** acts on time only: at crush load, passengers are denied boarding and wait for the next departure. Crush loads per seat (seats plus standing room at about 4 passengers per m², divided by seats) [TO CONFIRM: against operators' vehicle data]:

| Vehicle | LF_max |
|---|---|
| Metro | 4.0 |
| Tram | 4.0 |
| Urban bus (standard or articulated) | 3.0 |
| RER and suburban trains (Transilien) | 2.5 |
| TER | 1.8 |
| Intercités | 1.3 |
| Interurban coach | 1.2 |
| TGV, long-distance coach | 1.1 |

- **Later:** load factors from PT flows assigned with the stored route groups; at crush load, denied boarding adds waiting.
- **Service quality in scenarios:** better frequency reduces waits; more capacity reduces denied boarding; closer stops shorten egress. All three change time through these formulas.

## 9.6 Car legs

- **Density class of a cell** (decision of 14 December 2026). The classes used by the terminal legs are local: each 1 km cell takes its class from the 4 km activity density at its representative point, residents plus jobs within 4 km, the measure of the free-flow speeds and peak factors (sections 8.1 and 12): dense from 2,200 per km², intermediate from 435, sparse from 50, very sparse below [TO CONFIRM]. The two upper thresholds are Eurostat's 1,500 and 300 inhabitants per km², scaled by the ratio of residents plus jobs to residents (about 1.45 in the pilot); the lowest is provisional. The values below, calibrated on the commune classes recorded by EMP 2019, are applied to these local classes; no commune-scale category enters the model. In Gironde the classes hold 37%, 24%, 34% and 4% of residents.
- **Walk to and from the car:** t_w minutes per car trip in total, split equally between the two ends, calibrated on the walking time declared for car trips in EMP 2019 (`MTEMPSMAP`), by density class and by parking type at the destination (`MSTATION`) (decision of 27 October 2026). Drivers declare 1.0 to 1.7 min per trip in total, and most declare none (58% to 75% of trips): about 1 min after parking at a private space, 1 to 2 min in the street and about 3 min in a paid car park, private spaces being 57% to 66% of destinations in sparse areas against 39% in dense areas. The former defaults, 0.5 to 4 min to the car (t_house, and t_apt by density with the share of houses s_house) and 0.5 to 5 min from it, gave 1.5 to 9 min per trip: about four times the declared values, and graded by assumption. Proposed per trip: dense 1.7, intermediate 1.1, sparse 1.2 and very sparse 1.2 min, with 1 min more as a sensitivity for unreported short walks [TO CONFIRM: final values from the calibration table of section 9.9].
- **Drive:** time from the car graph (free flow now, congested later).
- **Parking search** at the destination: t_ps by density class of the destination cell: about 0 in rural areas, 0.5 min suburban, 2 min urban, 5 min in dense centres (Shoup 2006), later a function of parking supply and occupancy. These values are provisional [TO CONFIRM]. A comparison of the pilot's door-to-door car times with EMP 2019 declared durations, by distance band and period (15 December 2026), found short trips from dense cells about 3 minutes slower than declared and suggested about 2 minutes of search in dense cells. But EMP's car trips are those people chose: in dense areas short car trips mostly end where parking is easy, the others being walked or made by PT, so the declared times understate what an arbitrary driver faces. The 2 minutes are kept as a lower-bound sensitivity, and terminal legs are calibrated after the mobility model (section 10.4), on simulated chosen trips compared with declared ones (`docs/data/step10_car_survey_check.md`).
- **Passengers,** two cases. A household passenger has the driver's walks and sits during the parking search. A carpool passenger, travelling with a driver from another household, also walks to a meeting point and waits there [TO CONFIRM: about 5 min walking and 3 min waiting per trip; carpool passengers declare 1 to 2 min of walking per trip in EMP 2019 and ENTD 2008, and waiting is not asked for car trips; the two cases are separated by the trip's companions, `MACCOMPM` and `MACCOMPHM`].

## 9.7 Bike legs

- **Get the bike and park it:** fixed times, about 1 min each, more for apartment buildings. Shared bikes later (walk to and from the dock).
- **Ride:** on each edge of slope i = tan θ, the speed v solves the force balance (di Prampero et al. 1979; Martin et al. 1998):

```text
P_r · η_d = v · [ M·g·(C_rr·cos θ + sin θ) + ½·ρ_air·C_dA·(v + v_w)² ]
M = m + m_bike,   η_d ≈ 0.976 (drivetrain)
P_r = clamp( P_0·(1 + k·i_eff), 0, P_max )     on every grade
i_eff = i + C_rr − C_rr,paved     (felt grade; C_rr,paved = 0.006)
v  ≤ v_max,desc on descents and ≤ the cap of the infrastructure class;
     at a cap, P_r is the power that holds it
```

The rider pushes harder on climbs, eases off on descents and freewheels below i = −1/k. A rule of no pedalling on every descent would stop riders on gentle slopes, where gravity does not overcome rolling resistance (below about 0.6% with C_rr = 0.006); the checks of step 7 showed it. The rider responds to the felt grade, the slope plus the extra rolling resistance of the surface over a paved road (decision of 24 November 2026). With the slope alone, riders stopped on grass or sand descents of 2.7–3%, where rolling resistance offsets gravity once power falls to zero (2,813 segments in the 2021 pilot); on paved surfaces nothing changes. P_0, k and P_max are calibrated on observed speeds. P_0 is the power that holds, on the flat, the mean ride speed of the bike trips of a survey: the weighted sum of declared distances divided by the weighted sum of ride times, a ride time being the declared duration minus the times to get and park the bike (2 × 1 min) and the expected stop delays. When so little time remains that the ride would exceed 45 km/h, the whole declared duration is taken as ride time instead; the trip stays in the calibration. EMP 2019 gives 13.55 km/h and P_0 = 34.8 W (727 of its 1,023 bike trips, the others being out of the scope of section 9.9). EMP 2019 does not separate e-bikes from bicycles (its bicycle code includes electric assistance), so they cannot be set apart; ENTD 2008, when e-bikes were still rare, gives a close value, 34.0 W at 13.39 km/h (2,146 trips), which suggests that they move the 2019 value little. Provisional values for the other parameters: k = 37, P_max = 200 W, v_max,desc = 30 km/h; the checks of step 7 used P_0 = 52.5 W (16 km/h) [TO CONFIRM: k and P_max; Parkin & Rotheram (2010) measured about 150 W on the flat and 250 W on climbs for UK commuters with an 85th-percentile speed of 22 km/h, a fitter population than the survey cyclists, so their ratio of climbing to flat power is the more transferable result].

- **Stops** at signals and junctions, with a probability by infrastructure class: time lost = v/(2·a_dec) + v/(2·a_acc) + expected wait, since the ride time already covers the stop's metres at cruising speed (for a random arrival at a signal of cycle C and red time R, the expected wait is R²/(2C); Webster 1958).
- **Defaults:** C_rr by surface (table below); C_dA = 0.55 m² (upright position); ρ_air = 1.2 kg/m³; no wind; m = reference mass, m_bike = 15 kg.

Rolling resistance for city-bike tyres, by OSM `surface`:

| OSM surface | C_rr |
|---|---|
| asphalt, concrete, paved; missing tag on paved roads (default) | 0.006 |
| concrete:plates, concrete:lanes | 0.007 |
| paving_stones | 0.008 |
| compacted | 0.010 |
| fine_gravel | 0.012 |
| sett, cobblestone, unhewn_cobblestone | 0.015 |
| gravel, pebblestone, unpaved, ground, dirt, earth | 0.020 |
| grass, sand | 0.030, or not routable |

When `surface` is missing, it comes from `tracktype` (grade1 compacted, grade2 fine gravel, grade3 and grade4 gravel, grade5 grass), else from the class: paved for roads, cycleways, busways and footways, paving stones for pedestrian streets, compacted for paths, gravel for tracks and bridleways. Unknown values take the class default and are counted.

- **Effect of mass on speed.** On the flat, mass only enters rolling resistance: 10 kg more slows a rider by about 2% at 16 km/h. On a 5% climb it slows them by about 10%.
- **E-bike:** the motor adds P_m = min(250 W, a·P_r) below 25 km/h and nothing above (EU pedelec rules); m_bike about 23 kg. The rider keeps the power function of a non-assisted cyclist, so assistance turns into speed [TO CONFIRM: an effort factor f_e per support level multiplying P_r, 1.0 by default]. The assistance factor a follows manufacturers' support levels, for example Bosch Performance Line (model year 2021): eco 0.55, tour 1.2, sport 2.0, turbo 3.0, with tour as default.

## 9.8 Where congestion and crowding act

| Penalty | Legs | Effect on time | Data | Phase |
|---|---|---|---|---|
| Road congestion | Drive | Congested link speeds | Google Maps; traffic counts | Congestion (section 12) |
| Parking pressure | Parking search; walk from car | Search and walking times | Density now; parking supply later | Defaults now |
| Buses in traffic | PT ride | Follow car speeds, except on bus lanes | OSM bus lanes; congested speeds | Congestion |
| Irregular headways | Wait | Factor (1 + CV²) | Default CV by mode and right of way (TCQSM bands); later linked to congestion | Defaults now |
| Vehicle crowding | PT ride; wait | Dwell times; denied boarding | PT loads from the flow model | Defaults now |
| Station crowding | Transfers | Walking speed (Fruin 1971) | Station loads from the PT assignment of the model | Later |
| Bike traffic and signals | Bike ride; stops | Stops; speed caps on busy tracks | — | Later |

Congestion comes from BPR functions on the reduced car network (section 12); crowding is a loop in which loads at period t set penalties at period t+1.

## 9.9 Daily travel time per mode

**The constant (decision of 20 November 2026).** The model's reference constant is the distribution of daily travel time per mode, f_m: the minutes a person spends in mode m on a weekday on which they use it (a user day of m). It is national, from EMP 2019 under the reference scope below, with ENTD 2008 as the check. A long literature finds daily travel time per person roughly stable across places and periods while speeds, distances and modes change (Zahavi & Talvitie 1980; Marchetti 1994; Schafer & Victor 2000); reviews find the averages fairly stable but individuals and contexts varying widely (Mokhtarian & Chen 2004; Metz 2008; Ahmed & Stopher 2014) [TO CONFIRM: literature to extend, in geography and anthropology]. Kölbl & Helbing (2003) find the regularity per mode: in the UK, 1972–1998, mean daily time differs between modes but changes little within each. The French surveys support this reading better than one budget per person (results below). Time per user day of walking, car driving and urban PT is equivalent between 2008 and 2019 within ±15%. Time per motorised mode barely changes across density classes while distance and speed rise together. Within a mode, population groups differ mainly by distance. Total daily time, by contrast, rose by about 8% per day with trips, and no population grouping absorbs the rise. Total daily time is therefore an output: it follows from the modes each person uses and from how far their activities are (section 10.4). The daily budget per population category, b_k, the reference from 27 October to 20 November 2026, becomes a validation output: the model must reproduce it, but does not impose it.

**How the regularity is read.** f_m is an empirical regularity, estimated on the surveys and held fixed in scenarios, not a physiological law. Travel practices are entangled with the equipment, infrastructures and norms available to people (Shove, Pantzar & Watson 2012), and the per-mode regularity is read as an outcome of that entanglement, which can shift in either direction. Its drift between 2008 and 2019 is stated with every long-horizon result (drift factor δ_m, section 10.4).

**Definitions.** Modes: walk, bike, car driver, car passenger, urban PT, train and other modes, by each trip's main mode. Minutes in m are the declared door-to-door durations of the day's trips whose main mode is m, terminal walks and waits included; the walking legs of other trips stay in their trip's mode. A user day of m is a weekday (Monday to Friday) with at least one trip in m kept by the scope; a day using several modes is a user day of each. f_m is stored as the weighted mean and the 1st to 99th percentiles of minutes per user day, with bootstrap intervals, not as a fitted curve: Hubert & Toint (2006) did not confirm the entropy-based form Kölbl & Helbing proposed for the daily time distribution. Saturday and Sunday get their own f_m in a later version (decision of 20 November 2026).

**Why time and not energy.** Until 27 October 2026 the reference was the daily energy budget of Kölbl & Helbing (2003). Re-estimated with each trip's declared walking and waiting times (below), energy is no more stable than time (values in the needs scope of 20 October 2026, then the reference):

| Ratio between extremes | Daily time | Energy, former default walks | Energy, declared walks |
|---|---|---|---|
| Density classes, dense ÷ very sparse (2019 / 2008) | 1.08 / 1.08 | 1.31 / 1.43 (Compendium) | 1.27 / 1.35 (Compendium) |
| Main-mode groups, highest ÷ lowest | 4.2 / 4.3 | 1.6 to 2.2 | 4.0 to 4.3 |
| 2019 ÷ 2008 (density proxy) | 1.08 | 1.02 | 1.09 to 1.10 |

The near-equality of energy across modes, and its stability between 2008 and 2019, came from the default walks to and from the car: about four times longer than declared, and graded by density class (section 9.6). With declared walks, energy follows time at each mode's intensity per minute. Trips per day on days with trips are also flat across density classes (3.3 in EMP 2019, 3.5 in ENTD 2008). Energy is no longer computed (decision of 18 December 2026, section 9.1); this comparison is kept as the reason, and the former energy results are in `archive/09_trip_legs_energy_2026-12-18.md`.

**Use in the model.** f_m enters the mobility model of section 10.4. Mode use is modelled as day patterns; the time each person's activities require in each mode comes from the O-D products; that time is mapped onto f_m by national rank, so the national f_m is kept exactly while persons whose activities are farther take its upper part; destinations follow from the opportunity curves within the allocated time. Each f_m is national: places differ through the modes their residents use and how far their activities are, not through f_m (decision of 20 November 2026). The cell's total daily time T(c) is an output, not a constraint. The former constraint T(c) = B(c), with B(c) = Σ_k p_k(c) · b_k, is retired.

**What is tested.** For each mode: is the distribution of minutes per user day the same in 2008 and 2019, and across density classes, population categories, income quintiles, household vehicles, household type and day purpose (with or without a work or study trip), while distances and speeds differ?

- Means are tested for equivalence: two one-sided tests at ±15% and ±10%, on 90% intervals.
- Distributions are compared by weighted Kolmogorov–Smirnov distance and by deciles.
- Each subgroup's gap to the national mean is split into a distance part and a speed part.
- The change of each mode's time is split into trips per user day × km per trip × speed, with bounds for the coarser rounding of declared durations in 2019.
- The model is tested by its counterfactual: each mode keeps its 2008 distribution and only mode use changes; the predicted 2019 mean and distribution are compared with the observed ones.

The former tests by population category (daily time across density classes, income classes and years) are kept, as descriptions and as the validation of b_k. Everything is run per day with trips (comparable in both surveys) and per person, days without trips included, for the reference scope and for each of the other seven scopes defined below. Trips per day are tested in the same way.

**Results (step 12 reports of 20 November 2026; reference scope, weekdays).** Sources: `docs/data/step12_modes.md`, `step12_groupings.md`, `step12_mode_cells.md` and `step12_income.md`; ratios 2019/2008 with 90% intervals.

| Mode | Minutes per user day, 2008 → 2019 | Ratio [90% CI] | Equivalent within ±15% |
|---|---|---|---|
| Walk | 30.3 → 31.9 | 1.053 [1.001, 1.104] | yes |
| Car driver | 60.3 → 64.3 | 1.066 [1.039, 1.101] | yes |
| Urban PT | 72.1 → 75.0 | 1.040 [0.971, 1.101] | yes |
| Other modes | 59.0 → 59.4 | 1.007 [0.893, 1.150] | yes |
| Car passenger | 40.2 → 45.3 | 1.129 [1.060, 1.203] | not shown |
| Train | 117.4 → 127.1 | 1.082 [0.984, 1.179] | not shown |
| Bike | 38.0 → 39.3 | 1.035 [0.894, 1.180] | not shown (few days) |

- No mode is shown equivalent within ±10%: the upper bounds of the main modes are about 1.10. The distributions kept their shape: the weighted KS distance between years is 0.03 to 0.13 by mode.
- Per person, the rise from 52.0 to 57.0 min splits into +1.5 [0.3, 2.8] from more people using modes (urban PT and train) and +3.5 [2.1, 4.8] from more time per user, mostly car drivers. Each mode's 2008 distribution with 2019 mode use predicts 53.5 min, about 7% below the observed 57.0; the predicted and observed distributions differ by a KS distance of 0.031.
- Across density classes (2008), car drivers spend 58 to 62 min per user day while their km rise from 28.5 (dense) to 44.5 (very sparse) and their door-to-door speed from 28 to 44 km/h. Car passengers (38.9 to 42.9 min) and urban PT (68.5 to 73.7 min) also vary much less than their distances. Walking is the exception: 34.1 min per walking day in dense areas, 20.4 in very sparse ones, at about 3.6 km/h everywhere.
- Within a mode, groups differ mainly by distance. Car drivers in 2008: employed 64.3 min and retired 51.9; work or study days 65.9 and other days 53.3; income Q1 53.4 and Q5 66.7; all at 33 to 37 km/h.
- The day's mode pattern explains more of daily time than any population grouping: η² is 0.145 (2008) and 0.158 (2019) for the day-mode group, 0.033 and 0.041 for population category, under 0.01 for income, density, household vehicles and household type. No grouping absorbs the 2008–2019 rise: with each cell's 2008 mean and the 2019 cell shares, the observed 2019 mean is 1.068 to 1.099 times the predicted one.
- The within-mode drift does not come from who uses the mode: reweighting 2019 users to the 2008 mix of category × density × income leaves the ratios unchanged (car driver 1.066 before, 1.073 after). Car drivers gained 4.0 min per user day: longer trips +5.2, slower trips at constant distance +2.1, fewer trips −3.3; coarser rounding of 2019 durations could account for 0 to 3.1 min. The rise sits in commuting groups (employed 1.081, work or study days 1.076, retired 1.018). The slowdown at constant distance is larger than the macro speed changes reported outside city centres; the literature and macro data available do not explain it, and congestion indicators have not been checked.
- Income does not change the picture: the rise is similar across quintiles, and the gap between the richest and the poorest quintile is stable (Q5/Q1 1.195 in 2008, 1.173 in 2019, change −0.022 [−0.134, 0.074]).

**Scope: three switches (decision of 6 November 2026).** Every result is given for a named scope, made of one setting of each of three independent switches. The scope is written in words in each report's title and scope line and in every figure's subtitle, and its id (the three settings joined by hyphens, e.g. `round-dest-local`) in every output file; a section or table that uses a different scope from its report names that scope in its heading.

- **Days: round-trip days (`round`) or all days (`alldays`).** A round-trip day starts and ends at a residence: the first trip's origin purpose and the last trip's destination purpose are 1.1 (going home), 1.2 (returning to an occasional residence) or 1.3 (returning to a parent's or friend's home). The test uses the raw purpose codes (`MOTPREC` and `MMOTIFDES`; ENTD 2008 `V2_MMOTIFORI` and `V2_MMOTIFDES`), before the return-home reassignment. It runs on every trip of the described day in the survey's trip table (`K_DEPLOC` in both surveys), within 80 km of home or not, ordered by `num_dep` (`NODEP`), whatever the other two switches; the long-distance voyage tables are not linked into the day. When the first origin purpose is missing, `MORIDOM` (`V2_MORIDOM`) = 1 counts as leaving home; a missing last destination purpose leaves the day open. ENTD 2008 codes 1.11 (study) and 1.12 (childcare) are not residences. Days that do not close are left out of both the numerator and the denominator. A day without trips counts as zero in per-person values, unless both surveys give, in comparable terms, being away from home as the reason for not travelling; such a day is then not a round-trip day. The voyage tables cannot date these absences: ENTD 2008's are not among the project's inputs, and EMP 2019's public fields lack complete dates.
- **Purposes: destination purposes (`dest`) or all purposes (`allpurp`).** Destination purposes leave out three kinds of trips. The first is motive group 8: holidays away from a second home, going to a second or an occasional residence, and other personal reasons (EMP 2019 8.1–8.4; ENTD 2008 8.80, 8.81, 8.82 and 8.89). The second is walking or cycling as the activity itself, such as strolls, hikes, rides and runs. These are trips whose main mode is walking or the bike and whose raw destination purpose is either 7.7 (strolling without a precise destination) or 7.8 (going to a place to walk or ride), or else 7.6 (sport) when the destination is only a turning point, left by the next trip less than 15 minutes after arrival (arrival `MDESHARR` and next departure `MORIHDEP`; ENTD 2008 `V2_MDESHARR` and `V2_MORIHDEP`). The trip that brings the person back takes the same purpose under the return-home rule and is left out with it. The third is professional rounds (recorded destination purpose EMP 2019 9.4, ENTD 2008 9.95; decision of 18 November 2026). Both questionnaires record a round as one trip with its number of stops, total distance and farthest commune, but the EMP 2019 duration can include the time spent working at each stop (SDES guide to the EMP 2019 tables, V4): car-driver rounds last 68 minutes per trip in 2019 against 33 in 2008, for a similar share of car-driver trips (1.2% and 1.1%). Only the round itself is left out, by its recorded destination code; the trip from its last stop is kept. Every other purpose is kept: 7.1 to 7.5 (associations and worship, leisure centres, eating out, monuments, shows), walking or cycling to a place where a sport is played and where the person stays, and trips by car or public transport for purposes 7.6 to 7.8. The 15-minute threshold is checked at 5 and 30 minutes.
- **Distance: local trips (`local`) or the whole day table (`daytable`).** Local trips are those of activities within 80 km of home, as in SDES (`mobloc` = 1; ENTD 2008 `V2_DLOCAL` = 1). The whole day table keeps every trip of the described day in `K_DEPLOC`, including those beyond 80 km. It is not total mobility: long-distance travel described in the voyage module (EMP 2019 `K_VOYAGE` and `K_VOY_DEPDET`, and their ENTD 2008 equivalents) has its own recall period, an annual weight valid only for the whole population, and only the main trips of each voyage, and it is outside every scope. Whether ENTD 2008's `K_DEPLOC` records the trips beyond 80 km as fully as EMP 2019's is checked; if it does not, the 2008 `daytable` results are labelled partial coverage and are not compared with 2019.

The reference scope is `round-dest-local`: local round trips made to do something at a destination. The scope `alldays-allpurp-local` reproduces the producers' published indicators and checks the reconstruction against them. The open scope, `alldays-allpurp-daytable`, keeps every trip recorded for the described day, as most of the time-budget literature does with travel diaries. Every output is produced for each of the eight scopes, and a cross-scope comparison sets them side by side, with the effect of each switch. The needs scope of 20 October 2026, which also left out sport by every mode, strolls and going to a place to walk, is retired.

**Re-estimation on EMP 2019 and the EMC² surveys:**

1. Rebuild each respondent's survey day as legs. `K_DEPLOC` gives, for each trip, the main mode, the declared duration (`DUREE`), the distance (`MDISTTOT_fin`), the purpose and the companions, with the weight `POND_jour`. For both surveys, a return home (motive codes 1.1–1.3) takes the trip's origin motive. Per SDES's November 2024 note, `MOT_SEQ_COMPL` is the dominant activity of a sequence between home, usual workplace and place of study; use it on unique sequences, not as a trip motive. Time comes from the declared durations and needs no model. Each trip's declared walking and waiting minutes are kept to calibrate the terminal legs (decision of 27 October 2026): `MTEMPSMAP` ("Au cours de ce déplacement, combien de temps en tout avez-vous marché ?", asked for every trip not made entirely on foot, walking in car parks included) and `MTPSATTENT` (total waiting time, asked for public transport, taxi and train trips) give the calibration table of section 9.6. Walking and cycling trips calibrate v0 and P_0 (declared distance over duration, by age band; sections 9.3 and 9.7).
   - **Implausible speeds.** A trip whose declared speed, distance over duration, exceeds 7 km/h on foot, 35 km/h by bike or 130 km/h by car (driver or passenger) has a wrong distance or duration. It stays in the sample: its duration is kept and its distance is replaced by the duration times the median speed of the same mode's trips that are not flagged. Bike trips are corrected like walking and car trips (decision of 20 October 2026): three ENTD 2008 bike trips were declared at about 360 km in 65 to 90 min. Corrected trips: walking 1,569 of 10,180 in EMP 2019 and 467 of 27,429 in ENTD 2008, a share nine times higher in 2019 [TO CONFIRM: how `MDISTTOT_fin` is computed for short walks]; car 0 of 29,990 and 413 of 85,302; bike 0 of 1,023 and 25 of 3,266. Durations are not checked for any mode [TO CONFIRM: a duration check for every mode, which matters more now that time is the reference].
2. Sum the day's travel time, trips and km over the trips of the described day kept by the scope, and compute them per day with trips and per person. The two surveys choose the described day differently:
   - **EMP 2019** draws the described day among the days of the previous week on which the respondent went out: the last weekday out, and Saturday or Sunday if they went out on it. Every described day therefore has trips. Respondents who stayed home all week (`MIMMOSEM` = 1) describe no day and have no date; they are 455 of 13,825 respondents, 2.6% by individual weight. Days without going out are those ticked in `IMMODEP`, one flag per day from J−1 to J−7 (`IMMODEP_A` to `IMMODEP_G` in `K_INDIVIDU`, with a summary flag `IMMODEP_FLAG`). The per-person weekday value is Σ `pond_jour` × value over trips on described Monday–Friday days ÷ 5 ÷ Σ `pond_indC`; Saturday and Sunday use the corresponding trips on described days ÷ 1 ÷ Σ `pond_indC`, and the 7-day average uses all described days ÷ 7 ÷ Σ `pond_indC` (SDES, “Mise à disposition des tables de l’EMP 2019 – V4”, p. 4). The `pond_jour` weight includes `pond_indC` and the day-selection probability.
   - **ENTD 2008** describes, for one selected person per household (18,632 respondents, `K_INDIVIDU`), the weekday before the visit whatever happened on it, and one or both weekend days. A weekday without trips counts zero: 2,945 of the 18,632 weekdays (15.8% unweighted; `V2_MOBILREF` = 0). The per-person weekday value is Σ `POIDS_JOUR` × value ÷ Σ `POIDS_JOUR` over all reference weekdays. The household members file (`Q_TCM_INDIVIDU`, 49,283 persons) is used for ages and occupations only, never as a count of respondents. Weekend days without trips are flagged (`V2_MIMMOSAM`, `V2_MIMMODIM`) [TO CONFIRM: which respondents were asked about each weekend day]. For comparison, local household surveys of 2009–2017 give 12.6% of persons without trips on a weekday, outside Île-de-France (Cerema's unified base; Observatoire des territoires 2023).

   For both surveys, people who went out but made no trip kept by the scope contribute zero to these per-person values. With round-trip days, the days that do not close leave both the numerator and the denominator. EMP 2019 subtracts their `pond_jour` from 5 × Σ `pond_indC` for weekdays, from Σ `pond_indC` for Saturday or Sunday, and from 7 × Σ `pond_indC` for the 7-day average, counting open days of every type. ENTD 2008 subtracts their `POIDS_JOUR` from Σ `POIDS_JOUR`.

   The shares of persons without trips in the two surveys measure different things and are not compared; daily times per person are compared, since each survey's rule gives a per-person figure.
3. Test the hypothesis: daily travel time and trips per day by population category (section 6.1: children 6–17, employed, unemployed, retired, other inactive) × density class of the commune of residence (the four levels of the INSEE density grid, in the public tables), and population category × income quintile of the household, per day with trips and per person. Income is the household's income per consumption unit (modified OECD scale: 1 for the first adult, 0.5 for each other person aged 14 or more, 0.3 for each child under 14), in quintiles computed within each survey, so that 2008 and 2019 compare positions in the distribution, not euros (ENTD 2008: the midpoint of the declared income bracket per consumption unit; EMP 2019: INSEE's imputed income decile, re-cut under individual weights; `docs/data/step12_income.md`). Then, to describe how time is spent, time by main-mode group of the day, grouped as in Kölbl & Helbing by the one mode used besides walking: walking only, bike, car driver, car passenger with a household driver, car passenger with a driver from another household (carpool, formal or informal), urban PT and train (short and long train days merged, long-train days being too few); multimodal days (two or more modes besides walking, driving and riding as a passenger counting as two) and days with other modes form two more groups.
4. Use the EMC² surveys of 14 EPCIs, which locate residents at a finer zoning, to test the variation of time per mode and of mode use within urban areas (centre, suburbs, periphery), and to calibrate the allocation of section 10.4.
5. Fit f_m for each mode on EMP 2019 (reference scope, weekdays): the weighted mean and percentiles of minutes per user day, with bootstrap intervals, and km and door-to-door speed per user day; the same on ENTD 2008, as the check. Compare the levels with the literature's values per mode (Kölbl & Helbing 2003).
6. Estimate the inputs of the mobility model of section 10.4 on the same days: day patterns of mode use by population category, income quintile, household type and household vehicles; trips per weekday by purpose, mode, category and pattern. Keep b_k, the daily time per population category, as a validation output, and test whether category, income or household type still matter within a mode once distance is accounted for [decision after estimation].

**Change between 2008 and 2019 (ENTD 2008).** The same reconstruction is run on ENTD 2008, its codes mapped to those of EMP 2019 (`docs/data/entd2008.md`): `V2_MTEMPSMAP`, `V2_MTPSATTENT` and `V2_MSTATION` for the declared walking, waiting and parking. Days are counted per described day with their own weights (weekday, Saturday, Sunday): up to three days per person, against one in EMP 2019, so counts of days and of persons are kept apart. Sample flow: 18,632 respondents; 36,927 described days with trips (15,687 weekdays, 11,670 Saturdays, 9,570 Sundays). In EMP 2019: 13,825 respondents; 13,370 days with trips. The days kept by each scope are counted in the reports. Trips with a zero day weight (`POIDS_JOUR`) are dropped; durations are the declared `V2_DUREE`, since the corrected duration `v2_mduree` is never filled; distances are the corrected `distcor` where it is filled (0.23% of trips) and the declared distance otherwise. The model is the same in both years (P_0 = 34.8 W, terminal-leg rules), so differences come from behaviour; the P_0 calibrated on ENTD 2008 (34.0 W) is reported for information only. The question: did each mode's time per user day stay the same while distances, speeds and the use of modes changed, and did each category's daily travel time? The 4-level density grid does not exist in ENTD 2008, so the comparison uses, in both years, a proxy available in both surveys: the urban-unit status of each trip end crossed with the size of the residence's urban unit. EMP 2019 is also run with this proxy, to measure its effect against the grid. With declared terminal legs, density no longer enters the reconstruction, so the proxy only changes how residents are classified.

| Trip-end status | Residence unit: rural or under 20,000 (size class 0–3) | 20,000 to 199,999 (4–6) | 200,000 or more, Paris (7–8) |
|---|---|---|---|
| City centre | sparse | intermediate | dense |
| Suburb | sparse | intermediate | intermediate |
| Isolated town | sparse | sparse | sparse |
| Rural, outside urban units | very sparse | very sparse | very sparse |

**Weights and confidence intervals.** Statistics over days use the day weight (`POND_jour` in EMP 2019, `POIDS_JOUR` in ENTD 2008); shares of days out use the individual weight (`pond_indC`, `PONDKI`), and per-person values use the survey-specific estimators above. The 95% confidence intervals of means (time, trips and km) are percentile intervals over 200 bootstrap replicates: households are drawn with replacement, and each keeps its weights, multiplied by the number of times it is drawn. Differences between 2008 and 2019 get their interval from the two surveys' replicates. Medians are given without intervals.

**Outputs of the re-estimation** (weighted; reference: days with trips, the reference scope, declared terminal legs; every output is given for each of the eight scopes and labelled with it):

- sample flows of both surveys, persons and days kept apart;
- daily travel time by population category × density class, per day with trips and per person: mean with interval, median and distribution (weighted densities); cells of fewer than 50 persons left blank;
- the constancy summary: within each category, the ratio of the highest to the lowest density class and the coefficient of variation across classes, and the difference between 2008 and 2019 with its interval;
- the same by population category × income quintile, with its constancy summary;
- trips per day and minutes per trip, per day with trips and per person, by category, by density class and by income quintile;
- mode use by population category, income quintile, household type and household vehicles: the shares of day patterns (day-mode groups) and of person-days using each mode, the inputs of the mode-use model of section 10.4;
- per mode, both years: f_m (weighted mean and 1st to 99th percentiles of minutes per user day, with intervals), km and door-to-door speed per user day, the 2019/2008 ratio with its equivalence verdicts; the same by density class, population category, income quintile, household vehicles, household type and day purpose, with each subgroup's gap to the national mean split into distance and speed; the change split into trips × km per trip × speed, with the duration-rounding bounds; the reweighting of 2019 users to the 2008 mix;
- the per-mode counterfactual at person level: each mode's 2008 distribution with 2019 mode use, mean and distribution against the observed 2019, and the split of the change into mode use and time per user;
- daily time by main-mode group, overall, by category, by density class and by income quintile, with means, medians and intervals;
- variants: the other seven scopes; weekdays only; P_0;
- the cross-scope comparison: the core indicators of the eight scopes side by side, by population category, with the 2019/2008 ratio and the effect of flipping each switch from the reference;
- declared walking and waiting minutes by mode group × density class, and for car trips by parking type at the destination (`MSTATION`) × density class: the calibration table of section 9.6;
- calibrated v0 and P_0; trips corrected for implausible speeds, by mode; what each rule of the scope removes (distance, group 8, walking or cycling as the activity, days that do not close), as shares of trips, time and km, by mode group and population category; open days by reason; the stay at the destination of walking and cycling trips for purposes 7.6 to 7.8, with the threshold at 5, 15 and 30 minutes;
- for ENTD 2008, the same outputs, the fill rates of `distcor` and `v2_mduree`, and a comparison of 2008 and 2019 with the density proxy in both years.

## 9.10 Monetary cost

Each mode has a fixed cost per year and, for the car, a cost per km that includes fuel, maintenance and tyres. The variable part is computed from the stored distances without new searches; the fixed part enters the mode-choice model per household.

| Mode | Fixed cost | Cost per km or per trip |
|---|---|---|
| Car | Middle bracket of the official mileage scale (barème kilométrique 2025), by fiscal power: 1,065 € (3 CV) to 1,515 € (7 CV and more) per year, e.g. 1,395 € for 5 CV; applied per car to the cell's households with 0, 1 or 2+ cars (section 6.4) | 0.316 € (3 CV) to 0.394 € (7 CV and more) per km, e.g. 0.357 € for 5 CV; +20% for electric cars |
| PT | Monthly pass of the network serving the origin; employers reimburse half of commuting passes in France [TO CONFIRM: fares by network] | Single fare when no pass is held [TO CONFIRM: fares by network] |
| Bike, e-bike | Purchase cost, annualised [TO CONFIRM: prices and lifetimes; the average price of all bikes sold in France was about 2,000 € in 2024, pulled up by e-bikes] | 0 |
| Walk | 0 | 0 |

The mileage scale is the tax allowance for the use of a private car; its middle bracket (5,001 to 20,000 km per year) has the form a × d + b, which reads directly as a cost per km a and a fixed cost b. The fiscal power of the car fleet by cell is set by default to 5 CV [TO CONFIRM: fleet composition]. Tolls and parking charges can be added later.

## 9.11 Computation along paths

- Searches minimise time; distance, climb, time per road class and length on separated bike infrastructure are summed along the resulting fastest path in the same pass. Uphill and downhill differ, so each direction of a road has its own time. Grid edges carry the times and distances of their underlying paths, so national searches never touch OSM again.
- PT times are assembled from their legs: walking legs from the walk layer, level changes at transfers, waits and rides.
- Option for the bike mode: a least-climb path, as cyclists avoid climbs; compare with the fastest path in the pilot.

## 9.12 Open choices

- Time per mode (decision of 20 November 2026; sections 9.9 and 10.4): weekday f_m from EMP 2019, Saturday and Sunday f_m in a later version; whether car passengers, train and bike, not shown stable, keep a fixed f_m; the tolerance used to call it stable (±15%; ±10% is not reached); the drift factors δ_m (1 by default; as a trend or a sensitivity, to be tested).
- Rider power on slopes and speed caps, to calibrate on observed speeds.
- Walking speed v0: 4.8 km/h, or the door-to-door speeds of the surveys (3.4 to 3.6 km/h; section 9.3).
- Plausibility checks for the declared durations of every mode, and for public transport and train distances (section 9.9).
- The stay at the destination that separates walking or cycling as the activity from walking or cycling to a sport: 15 minutes, checked at 5 and 30 (section 9.9).
- Defaults for stairs, parking times and the congestion and crowding coefficients, all tested for sensitivity of mode shares.
