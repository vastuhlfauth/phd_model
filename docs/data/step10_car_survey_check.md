# S10c. Door-to-door car times against EMP 2019

State 2021, Gironde pilot. EMP trips are car-driver trips on weekdays, weighted by `POND_JOUR`; filters are positive `DUREE`, 1–80 km `MDISTTOT_fin`, and speed no greater than 130 km/h (section 9.9).

EMP scopes are France excluding Île-de-France and Nouvelle-Aquitaine. Model distance bands use network distance without terminal walks; model duration includes door-to-door terminal time. Model pair summaries are reported both unweighted and weighted by origin residents × destination jobs.

The model uses its local density class only. EMP `DENSITECOM_ORI` is used only to stratify survey rows, never as a model category.

![Median survey and model duration by period](step10_car_survey_check.png)

## S10d. Conditional dense parking fit

The EMP comparison is affected by mode and destination selection; this
conditional fit is **not a calibration**. Survey comparison and terminal-leg
calibration are deferred until after the mobility model (section 10.4), using
simulated chosen trips.

France excluding Île-de-France; EMP commune class 1 is a survey target only. Model origins and destinations use local density classes.
The candidate changes only dense-destination parking. Independently rounded 10-second network and total times can differ by up to 10 seconds when legs are reconstructed; the stored total anchors each candidate.

Baseline: 5 min. Weighted constrained sensitivity fit: **2 min**.

| Model weights | Unconstrained (min) | Constrained (min) |
|---|---:|---:|
| Unweighted | 1.75 | 2 |
| Residents × destination jobs | 0.5 | 2 |

![Dense parking objective curve](step10_car_parking_calibration.png)

| Search (min) | Unweighted objective (min²) | Weighted objective (min²) |
|---:|---:|---:|
| 0.00 | 17.4808 | 3.8451 |
| 0.25 | 13.5056 | 2.3906 |
| 0.50 | 10.1099 | 1.6687 |
| 0.75 | 7.2937 | 1.6792 |
| 1.00 | 5.0570 | 2.4222 |
| 1.25 | 3.3999 | 3.8977 |
| 1.50 | 2.3223 | 6.1057 |
| 1.75 | 1.8242 | 9.0462 |
| 2.00 | 1.9057 | 12.7192 |
| 2.25 | 2.5667 | 17.1247 |
| 2.50 | 3.8072 | 22.2626 |
| 2.75 | 5.6272 | 28.1331 |
| 3.00 | 8.0268 | 34.7360 |
| 3.25 | 11.0058 | 42.0715 |
| 3.50 | 14.5644 | 50.1394 |
| 3.75 | 18.7026 | 58.9398 |
| 4.00 | 23.4202 | 68.4727 |
| 4.25 | 28.7174 | 78.7381 |
| 4.50 | 34.5941 | 89.7359 |
| 4.75 | 41.0503 | 101.4663 |
| 5.00 | 48.0861 | 113.9292 |

| Period | Band (km) | Weighting | Survey mean (min) | Before gap (min) | Fitted gap (min) |
|---|---|---|---:|---:|---:|
| am | 1–2 | unweighted | 6.72 | +3.35 | +0.54 |
| am | 1–2 | residents × jobs | 6.72 | +4.45 | +1.46 |
| am | 2–5 | unweighted | 11.65 | +2.55 | +0.10 |
| am | 2–5 | residents × jobs | 11.65 | +4.58 | +1.64 |
| interpeak | 1–2 | unweighted | 7.68 | +2.39 | -0.42 |
| interpeak | 1–2 | residents × jobs | 7.68 | +3.48 | +0.50 |
| interpeak | 2–5 | unweighted | 11.43 | +2.69 | +0.24 |
| interpeak | 2–5 | residents × jobs | 11.43 | +4.78 | +1.84 |
| pm | 1–2 | unweighted | 6.30 | +3.77 | +0.96 |
| pm | 1–2 | residents × jobs | 6.30 | +4.87 | +1.88 |
| pm | 2–5 | unweighted | 12.42 | +1.78 | -0.67 |
| pm | 2–5 | residents × jobs | 12.42 | +3.81 | +0.87 |

Declared durations are rounded upwards for short trips, so survey means are
slightly high. Selection effects also limit interpretation of the fitted value.

Sections 1–4 below describe the earlier 5-minute baseline. A later pilot report
and a sampled existing O-D pair indicate 2-minute parking; those files are not
verified as matching the restored 5-minute default and have not been rerun.

## 1. Median duration (minutes)

Free flow is compared with interpeak survey trips and is shown alongside the interpeak model. Survey values are weighted quantiles.

| Survey scope | Survey period | Model period | Band (km) | Model weighting | Survey P25 | Survey median | Survey mean | Survey P75 | Model P25 | Model median | Model mean | Model P75 | Model/survey median |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| france_excluding_idf | am | am_school_term_weekday | 10–20 | unweighted | 15.0 | 20.0 | 22.2 | 30.0 | 14.7 | 17.3 | 17.9 | 20.0 | 0.87 |
| france_excluding_idf | am | am_school_term_weekday | 10–20 | origin_residents_x_destination_jobs | 15.0 | 20.0 | 22.2 | 30.0 | 25.7 | 30.0 | 29.8 | 34.0 | 1.50 |
| france_excluding_idf | am | am_school_term_weekday | 1–2 | unweighted | 4.0 | 5.0 | 5.3 | 5.0 | 2.8 | 3.3 | 3.7 | 3.8 | 0.67 |
| france_excluding_idf | am | am_school_term_weekday | 1–2 | origin_residents_x_destination_jobs | 4.0 | 5.0 | 5.3 | 5.0 | 9.8 | 10.8 | 10.5 | 11.8 | 2.17 |
| france_excluding_idf | am | am_school_term_weekday | 20–40 | unweighted | 30.0 | 30.0 | 35.3 | 40.0 | 27.5 | 32.5 | 32.8 | 37.5 | 1.08 |
| france_excluding_idf | am | am_school_term_weekday | 20–40 | origin_residents_x_destination_jobs | 30.0 | 30.0 | 35.3 | 40.0 | 35.5 | 40.0 | 40.5 | 45.5 | 1.33 |
| france_excluding_idf | am | am_school_term_weekday | 2–5 | unweighted | 5.0 | 10.0 | 9.5 | 10.0 | 4.7 | 5.5 | 6.0 | 6.5 | 0.55 |
| france_excluding_idf | am | am_school_term_weekday | 2–5 | origin_residents_x_destination_jobs | 5.0 | 10.0 | 9.5 | 10.0 | 13.5 | 15.7 | 15.6 | 17.7 | 1.57 |
| france_excluding_idf | am | am_school_term_weekday | 40–80 | unweighted | 45.0 | 60.0 | 67.3 | 80.0 | 50.5 | 59.7 | 59.9 | 68.8 | 0.99 |
| france_excluding_idf | am | am_school_term_weekday | 40–80 | origin_residents_x_destination_jobs | 45.0 | 60.0 | 67.3 | 80.0 | 54.8 | 62.5 | 62.7 | 70.3 | 1.04 |
| france_excluding_idf | am | am_school_term_weekday | 5–10 | unweighted | 10.0 | 15.0 | 15.4 | 20.0 | 8.2 | 9.7 | 10.2 | 11.0 | 0.64 |
| france_excluding_idf | am | am_school_term_weekday | 5–10 | origin_residents_x_destination_jobs | 10.0 | 15.0 | 15.4 | 20.0 | 19.8 | 23.0 | 23.1 | 26.7 | 1.53 |
| france_excluding_idf | interpeak | interpeak_school_term_weekday | 10–20 | unweighted | 15.0 | 20.0 | 21.5 | 25.0 | 14.7 | 17.3 | 17.5 | 19.8 | 0.87 |
| france_excluding_idf | interpeak | interpeak_school_term_weekday | 10–20 | origin_residents_x_destination_jobs | 15.0 | 20.0 | 21.5 | 25.0 | 23.0 | 26.7 | 26.9 | 30.7 | 1.33 |
| france_excluding_idf | interpeak | interpeak_school_term_weekday | 1–2 | unweighted | 5.0 | 5.0 | 6.1 | 8.0 | 2.8 | 3.3 | 3.7 | 3.8 | 0.67 |
| france_excluding_idf | interpeak | interpeak_school_term_weekday | 1–2 | origin_residents_x_destination_jobs | 5.0 | 5.0 | 6.1 | 8.0 | 9.8 | 10.8 | 10.5 | 11.8 | 2.17 |
| france_excluding_idf | interpeak | interpeak_school_term_weekday | 20–40 | unweighted | 30.0 | 30.0 | 34.8 | 40.0 | 26.7 | 31.3 | 31.4 | 36.0 | 1.04 |
| france_excluding_idf | interpeak | interpeak_school_term_weekday | 20–40 | origin_residents_x_destination_jobs | 30.0 | 30.0 | 34.8 | 40.0 | 31.0 | 35.0 | 35.7 | 39.7 | 1.17 |
| france_excluding_idf | interpeak | interpeak_school_term_weekday | 2–5 | unweighted | 5.0 | 10.0 | 9.4 | 10.0 | 4.7 | 5.5 | 6.0 | 6.5 | 0.55 |
| france_excluding_idf | interpeak | interpeak_school_term_weekday | 2–5 | origin_residents_x_destination_jobs | 5.0 | 10.0 | 9.4 | 10.0 | 13.3 | 15.7 | 15.6 | 17.7 | 1.57 |
| france_excluding_idf | interpeak | interpeak_school_term_weekday | 40–80 | unweighted | 45.0 | 60.0 | 59.6 | 65.0 | 46.8 | 54.2 | 54.8 | 62.2 | 0.90 |
| france_excluding_idf | interpeak | interpeak_school_term_weekday | 40–80 | origin_residents_x_destination_jobs | 45.0 | 60.0 | 59.6 | 65.0 | 47.2 | 53.8 | 54.6 | 61.0 | 0.90 |
| france_excluding_idf | interpeak | interpeak_school_term_weekday | 5–10 | unweighted | 10.0 | 15.0 | 14.8 | 15.0 | 8.2 | 9.7 | 10.1 | 11.0 | 0.64 |
| france_excluding_idf | interpeak | interpeak_school_term_weekday | 5–10 | origin_residents_x_destination_jobs | 10.0 | 15.0 | 14.8 | 15.0 | 19.0 | 22.5 | 22.6 | 26.3 | 1.50 |
| france_excluding_idf | interpeak | free_flow | 10–20 | unweighted | 15.0 | 20.0 | 21.5 | 25.0 | 14.5 | 17.2 | 17.4 | 19.7 | 0.86 |
| france_excluding_idf | interpeak | free_flow | 10–20 | origin_residents_x_destination_jobs | 15.0 | 20.0 | 21.5 | 25.0 | 22.2 | 25.5 | 25.9 | 29.5 | 1.27 |
| france_excluding_idf | interpeak | free_flow | 1–2 | unweighted | 5.0 | 5.0 | 6.1 | 8.0 | 2.8 | 3.3 | 3.7 | 3.8 | 0.67 |
| france_excluding_idf | interpeak | free_flow | 1–2 | origin_residents_x_destination_jobs | 5.0 | 5.0 | 6.1 | 8.0 | 9.8 | 10.8 | 10.5 | 11.8 | 2.17 |
| france_excluding_idf | interpeak | free_flow | 20–40 | unweighted | 30.0 | 30.0 | 34.8 | 40.0 | 26.2 | 30.7 | 30.8 | 35.2 | 1.02 |
| france_excluding_idf | interpeak | free_flow | 20–40 | origin_residents_x_destination_jobs | 30.0 | 30.0 | 34.8 | 40.0 | 29.5 | 33.3 | 33.9 | 37.7 | 1.11 |
| france_excluding_idf | interpeak | free_flow | 2–5 | unweighted | 5.0 | 10.0 | 9.4 | 10.0 | 4.7 | 5.5 | 6.0 | 6.5 | 0.55 |
| france_excluding_idf | interpeak | free_flow | 2–5 | origin_residents_x_destination_jobs | 5.0 | 10.0 | 9.4 | 10.0 | 13.3 | 15.7 | 15.6 | 17.7 | 1.57 |
| france_excluding_idf | interpeak | free_flow | 40–80 | unweighted | 45.0 | 60.0 | 59.6 | 65.0 | 45.0 | 51.7 | 52.5 | 59.3 | 0.86 |
| france_excluding_idf | interpeak | free_flow | 40–80 | origin_residents_x_destination_jobs | 45.0 | 60.0 | 59.6 | 65.0 | 44.3 | 50.7 | 51.7 | 57.7 | 0.84 |
| france_excluding_idf | interpeak | free_flow | 5–10 | unweighted | 10.0 | 15.0 | 14.8 | 15.0 | 8.2 | 9.7 | 10.0 | 11.0 | 0.64 |
| france_excluding_idf | interpeak | free_flow | 5–10 | origin_residents_x_destination_jobs | 10.0 | 15.0 | 14.8 | 15.0 | 18.7 | 22.3 | 22.3 | 26.2 | 1.49 |
| france_excluding_idf | pm | pm_school_term_weekday | 10–20 | unweighted | 15.0 | 20.0 | 23.6 | 30.0 | 14.7 | 17.5 | 17.9 | 20.0 | 0.88 |
| france_excluding_idf | pm | pm_school_term_weekday | 10–20 | origin_residents_x_destination_jobs | 15.0 | 20.0 | 23.6 | 30.0 | 26.3 | 30.7 | 30.4 | 34.7 | 1.53 |
| france_excluding_idf | pm | pm_school_term_weekday | 1–2 | unweighted | 5.0 | 5.0 | 5.8 | 5.0 | 2.8 | 3.3 | 3.7 | 3.8 | 0.67 |
| france_excluding_idf | pm | pm_school_term_weekday | 1–2 | origin_residents_x_destination_jobs | 5.0 | 5.0 | 5.8 | 5.0 | 9.8 | 10.8 | 10.5 | 11.8 | 2.17 |
| france_excluding_idf | pm | pm_school_term_weekday | 20–40 | unweighted | 30.0 | 30.0 | 35.1 | 40.0 | 27.5 | 32.8 | 33.0 | 37.7 | 1.09 |
| france_excluding_idf | pm | pm_school_term_weekday | 20–40 | origin_residents_x_destination_jobs | 30.0 | 30.0 | 35.1 | 40.0 | 36.5 | 41.0 | 41.4 | 46.3 | 1.37 |
| france_excluding_idf | pm | pm_school_term_weekday | 2–5 | unweighted | 5.0 | 10.0 | 9.6 | 10.0 | 4.7 | 5.5 | 6.0 | 6.5 | 0.55 |
| france_excluding_idf | pm | pm_school_term_weekday | 2–5 | origin_residents_x_destination_jobs | 5.0 | 10.0 | 9.6 | 10.0 | 13.5 | 15.8 | 15.6 | 17.7 | 1.58 |
| france_excluding_idf | pm | pm_school_term_weekday | 40–80 | unweighted | 45.0 | 60.0 | 59.0 | 65.0 | 51.3 | 60.8 | 60.9 | 70.2 | 1.01 |
| france_excluding_idf | pm | pm_school_term_weekday | 40–80 | origin_residents_x_destination_jobs | 45.0 | 60.0 | 59.0 | 65.0 | 56.0 | 63.7 | 63.8 | 71.5 | 1.06 |
| france_excluding_idf | pm | pm_school_term_weekday | 5–10 | unweighted | 10.0 | 15.0 | 15.4 | 15.0 | 8.2 | 9.7 | 10.2 | 11.0 | 0.64 |
| france_excluding_idf | pm | pm_school_term_weekday | 5–10 | origin_residents_x_destination_jobs | 10.0 | 15.0 | 15.4 | 15.0 | 19.8 | 23.2 | 23.1 | 26.7 | 1.54 |
| nouvelle_aquitaine | am | am_school_term_weekday | 10–20 | unweighted | 15.0 | 20.0 | 21.5 | 25.0 | 14.7 | 17.3 | 17.9 | 20.0 | 0.87 |
| nouvelle_aquitaine | am | am_school_term_weekday | 10–20 | origin_residents_x_destination_jobs | 15.0 | 20.0 | 21.5 | 25.0 | 25.7 | 30.0 | 29.8 | 34.0 | 1.50 |
| nouvelle_aquitaine | am | am_school_term_weekday | 1–2 | unweighted | 5.0 | 5.0 | 5.2 | 5.0 | 2.8 | 3.3 | 3.7 | 3.8 | 0.67 |
| nouvelle_aquitaine | am | am_school_term_weekday | 1–2 | origin_residents_x_destination_jobs | 5.0 | 5.0 | 5.2 | 5.0 | 9.8 | 10.8 | 10.5 | 11.8 | 2.17 |
| nouvelle_aquitaine | am | am_school_term_weekday | 20–40 | unweighted | 27.0 | 30.0 | 33.3 | 37.0 | 27.5 | 32.5 | 32.8 | 37.5 | 1.08 |
| nouvelle_aquitaine | am | am_school_term_weekday | 20–40 | origin_residents_x_destination_jobs | 27.0 | 30.0 | 33.3 | 37.0 | 35.5 | 40.0 | 40.5 | 45.5 | 1.33 |
| nouvelle_aquitaine | am | am_school_term_weekday | 2–5 | unweighted | 5.0 | 10.0 | 9.4 | 10.0 | 4.7 | 5.5 | 6.0 | 6.5 | 0.55 |
| nouvelle_aquitaine | am | am_school_term_weekday | 2–5 | origin_residents_x_destination_jobs | 5.0 | 10.0 | 9.4 | 10.0 | 13.5 | 15.7 | 15.6 | 17.7 | 1.57 |
| nouvelle_aquitaine | am | am_school_term_weekday | 40–80 | unweighted | 45.0 | 60.0 | 71.6 | 90.0 | 50.5 | 59.7 | 59.9 | 68.8 | 0.99 |
| nouvelle_aquitaine | am | am_school_term_weekday | 40–80 | origin_residents_x_destination_jobs | 45.0 | 60.0 | 71.6 | 90.0 | 54.8 | 62.5 | 62.7 | 70.3 | 1.04 |
| nouvelle_aquitaine | am | am_school_term_weekday | 5–10 | unweighted | 10.0 | 10.0 | 14.2 | 15.0 | 8.2 | 9.7 | 10.2 | 11.0 | 0.97 |
| nouvelle_aquitaine | am | am_school_term_weekday | 5–10 | origin_residents_x_destination_jobs | 10.0 | 10.0 | 14.2 | 15.0 | 19.8 | 23.0 | 23.1 | 26.7 | 2.30 |
| nouvelle_aquitaine | interpeak | interpeak_school_term_weekday | 10–20 | unweighted | 15.0 | 20.0 | 21.5 | 25.0 | 14.7 | 17.3 | 17.5 | 19.8 | 0.87 |
| nouvelle_aquitaine | interpeak | interpeak_school_term_weekday | 10–20 | origin_residents_x_destination_jobs | 15.0 | 20.0 | 21.5 | 25.0 | 23.0 | 26.7 | 26.9 | 30.7 | 1.33 |
| nouvelle_aquitaine | interpeak | interpeak_school_term_weekday | 1–2 | unweighted | 5.0 | 5.0 | 5.7 | 5.0 | 2.8 | 3.3 | 3.7 | 3.8 | 0.67 |
| nouvelle_aquitaine | interpeak | interpeak_school_term_weekday | 1–2 | origin_residents_x_destination_jobs | 5.0 | 5.0 | 5.7 | 5.0 | 9.8 | 10.8 | 10.5 | 11.8 | 2.17 |
| nouvelle_aquitaine | interpeak | interpeak_school_term_weekday | 20–40 | unweighted | 30.0 | 30.0 | 33.5 | 40.0 | 26.7 | 31.3 | 31.4 | 36.0 | 1.04 |
| nouvelle_aquitaine | interpeak | interpeak_school_term_weekday | 20–40 | origin_residents_x_destination_jobs | 30.0 | 30.0 | 33.5 | 40.0 | 31.0 | 35.0 | 35.7 | 39.7 | 1.17 |
| nouvelle_aquitaine | interpeak | interpeak_school_term_weekday | 2–5 | unweighted | 5.0 | 10.0 | 9.5 | 10.0 | 4.7 | 5.5 | 6.0 | 6.5 | 0.55 |
| nouvelle_aquitaine | interpeak | interpeak_school_term_weekday | 2–5 | origin_residents_x_destination_jobs | 5.0 | 10.0 | 9.5 | 10.0 | 13.3 | 15.7 | 15.6 | 17.7 | 1.57 |
| nouvelle_aquitaine | interpeak | interpeak_school_term_weekday | 40–80 | unweighted | 40.0 | 60.0 | 61.3 | 72.0 | 46.8 | 54.2 | 54.8 | 62.2 | 0.90 |
| nouvelle_aquitaine | interpeak | interpeak_school_term_weekday | 40–80 | origin_residents_x_destination_jobs | 40.0 | 60.0 | 61.3 | 72.0 | 47.2 | 53.8 | 54.6 | 61.0 | 0.90 |
| nouvelle_aquitaine | interpeak | interpeak_school_term_weekday | 5–10 | unweighted | 10.0 | 15.0 | 14.5 | 15.0 | 8.2 | 9.7 | 10.1 | 11.0 | 0.64 |
| nouvelle_aquitaine | interpeak | interpeak_school_term_weekday | 5–10 | origin_residents_x_destination_jobs | 10.0 | 15.0 | 14.5 | 15.0 | 19.0 | 22.5 | 22.6 | 26.3 | 1.50 |
| nouvelle_aquitaine | interpeak | free_flow | 10–20 | unweighted | 15.0 | 20.0 | 21.5 | 25.0 | 14.5 | 17.2 | 17.4 | 19.7 | 0.86 |
| nouvelle_aquitaine | interpeak | free_flow | 10–20 | origin_residents_x_destination_jobs | 15.0 | 20.0 | 21.5 | 25.0 | 22.2 | 25.5 | 25.9 | 29.5 | 1.27 |
| nouvelle_aquitaine | interpeak | free_flow | 1–2 | unweighted | 5.0 | 5.0 | 5.7 | 5.0 | 2.8 | 3.3 | 3.7 | 3.8 | 0.67 |
| nouvelle_aquitaine | interpeak | free_flow | 1–2 | origin_residents_x_destination_jobs | 5.0 | 5.0 | 5.7 | 5.0 | 9.8 | 10.8 | 10.5 | 11.8 | 2.17 |
| nouvelle_aquitaine | interpeak | free_flow | 20–40 | unweighted | 30.0 | 30.0 | 33.5 | 40.0 | 26.2 | 30.7 | 30.8 | 35.2 | 1.02 |
| nouvelle_aquitaine | interpeak | free_flow | 20–40 | origin_residents_x_destination_jobs | 30.0 | 30.0 | 33.5 | 40.0 | 29.5 | 33.3 | 33.9 | 37.7 | 1.11 |
| nouvelle_aquitaine | interpeak | free_flow | 2–5 | unweighted | 5.0 | 10.0 | 9.5 | 10.0 | 4.7 | 5.5 | 6.0 | 6.5 | 0.55 |
| nouvelle_aquitaine | interpeak | free_flow | 2–5 | origin_residents_x_destination_jobs | 5.0 | 10.0 | 9.5 | 10.0 | 13.3 | 15.7 | 15.6 | 17.7 | 1.57 |
| nouvelle_aquitaine | interpeak | free_flow | 40–80 | unweighted | 40.0 | 60.0 | 61.3 | 72.0 | 45.0 | 51.7 | 52.5 | 59.3 | 0.86 |
| nouvelle_aquitaine | interpeak | free_flow | 40–80 | origin_residents_x_destination_jobs | 40.0 | 60.0 | 61.3 | 72.0 | 44.3 | 50.7 | 51.7 | 57.7 | 0.84 |
| nouvelle_aquitaine | interpeak | free_flow | 5–10 | unweighted | 10.0 | 15.0 | 14.5 | 15.0 | 8.2 | 9.7 | 10.0 | 11.0 | 0.64 |
| nouvelle_aquitaine | interpeak | free_flow | 5–10 | origin_residents_x_destination_jobs | 10.0 | 15.0 | 14.5 | 15.0 | 18.7 | 22.3 | 22.3 | 26.2 | 1.49 |
| nouvelle_aquitaine | pm | pm_school_term_weekday | 10–20 | unweighted | 15.0 | 20.0 | 23.2 | 30.0 | 14.7 | 17.5 | 17.9 | 20.0 | 0.88 |
| nouvelle_aquitaine | pm | pm_school_term_weekday | 10–20 | origin_residents_x_destination_jobs | 15.0 | 20.0 | 23.2 | 30.0 | 26.3 | 30.7 | 30.4 | 34.7 | 1.53 |
| nouvelle_aquitaine | pm | pm_school_term_weekday | 1–2 | unweighted | 3.0 | 5.0 | 5.1 | 5.0 | 2.8 | 3.3 | 3.7 | 3.8 | 0.67 |
| nouvelle_aquitaine | pm | pm_school_term_weekday | 1–2 | origin_residents_x_destination_jobs | 3.0 | 5.0 | 5.1 | 5.0 | 9.8 | 10.8 | 10.5 | 11.8 | 2.17 |
| nouvelle_aquitaine | pm | pm_school_term_weekday | 20–40 | unweighted | 30.0 | 30.0 | 33.5 | 40.0 | 27.5 | 32.8 | 33.0 | 37.7 | 1.09 |
| nouvelle_aquitaine | pm | pm_school_term_weekday | 20–40 | origin_residents_x_destination_jobs | 30.0 | 30.0 | 33.5 | 40.0 | 36.5 | 41.0 | 41.4 | 46.3 | 1.37 |
| nouvelle_aquitaine | pm | pm_school_term_weekday | 2–5 | unweighted | 5.0 | 10.0 | 9.6 | 10.0 | 4.7 | 5.5 | 6.0 | 6.5 | 0.55 |
| nouvelle_aquitaine | pm | pm_school_term_weekday | 2–5 | origin_residents_x_destination_jobs | 5.0 | 10.0 | 9.6 | 10.0 | 13.5 | 15.8 | 15.6 | 17.7 | 1.58 |
| nouvelle_aquitaine | pm | pm_school_term_weekday | 40–80 | unweighted | 45.0 | 60.0 | 61.0 | 75.0 | 51.3 | 60.8 | 60.9 | 70.2 | 1.01 |
| nouvelle_aquitaine | pm | pm_school_term_weekday | 40–80 | origin_residents_x_destination_jobs | 45.0 | 60.0 | 61.0 | 75.0 | 56.0 | 63.7 | 63.8 | 71.5 | 1.06 |
| nouvelle_aquitaine | pm | pm_school_term_weekday | 5–10 | unweighted | 10.0 | 10.0 | 14.4 | 15.0 | 8.2 | 9.7 | 10.2 | 11.0 | 0.97 |
| nouvelle_aquitaine | pm | pm_school_term_weekday | 5–10 | origin_residents_x_destination_jobs | 10.0 | 10.0 | 14.4 | 15.0 | 19.8 | 23.2 | 23.1 | 26.7 | 2.32 |

## 2. Median door-to-door speed (km/h)

| Survey scope | Survey period | Model period | Band (km) | Model weighting | Survey P25 | Survey median | Survey mean | Survey P75 | Model P25 | Model median | Model mean | Model P75 | Model/survey median |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| france_excluding_idf | am | am_school_term_weekday | 10–20 | unweighted | 30.0 | 40.0 | 40.7 | 48.0 | 49.8 | 54.9 | 53.2 | 58.3 | 1.37 |
| france_excluding_idf | am | am_school_term_weekday | 10–20 | origin_residents_x_destination_jobs | 30.0 | 40.0 | 40.7 | 48.0 | 25.5 | 30.4 | 30.9 | 34.7 | 0.76 |
| france_excluding_idf | am | am_school_term_weekday | 1–2 | unweighted | 12.0 | 12.8 | 17.0 | 20.0 | 23.2 | 27.9 | 27.1 | 31.6 | 2.17 |
| france_excluding_idf | am | am_school_term_weekday | 1–2 | origin_residents_x_destination_jobs | 12.0 | 12.8 | 17.0 | 20.0 | 7.5 | 8.4 | 9.2 | 9.5 | 0.66 |
| france_excluding_idf | am | am_school_term_weekday | 20–40 | unweighted | 40.0 | 50.0 | 49.2 | 60.0 | 53.7 | 57.9 | 57.0 | 61.2 | 1.16 |
| france_excluding_idf | am | am_school_term_weekday | 20–40 | origin_residents_x_destination_jobs | 40.0 | 50.0 | 49.2 | 60.0 | 37.5 | 41.9 | 43.3 | 48.1 | 0.84 |
| france_excluding_idf | am | am_school_term_weekday | 2–5 | unweighted | 14.5 | 24.0 | 24.1 | 32.3 | 34.9 | 40.6 | 39.2 | 45.1 | 1.69 |
| france_excluding_idf | am | am_school_term_weekday | 2–5 | origin_residents_x_destination_jobs | 14.5 | 24.0 | 24.1 | 32.3 | 12.2 | 13.8 | 14.6 | 15.7 | 0.57 |
| france_excluding_idf | am | am_school_term_weekday | 40–80 | unweighted | 40.0 | 53.3 | 52.5 | 65.0 | 56.8 | 60.0 | 60.2 | 63.4 | 1.13 |
| france_excluding_idf | am | am_school_term_weekday | 40–80 | origin_residents_x_destination_jobs | 40.0 | 53.3 | 52.5 | 65.0 | 50.5 | 55.4 | 55.4 | 59.8 | 1.04 |
| france_excluding_idf | am | am_school_term_weekday | 5–10 | unweighted | 21.5 | 30.0 | 31.9 | 40.0 | 44.2 | 49.6 | 47.8 | 53.4 | 1.65 |
| france_excluding_idf | am | am_school_term_weekday | 5–10 | origin_residents_x_destination_jobs | 21.5 | 30.0 | 31.9 | 40.0 | 16.9 | 19.0 | 20.5 | 22.2 | 0.63 |
| france_excluding_idf | interpeak | interpeak_school_term_weekday | 10–20 | unweighted | 30.0 | 40.0 | 40.5 | 48.0 | 50.4 | 55.1 | 53.8 | 58.4 | 1.38 |
| france_excluding_idf | interpeak | interpeak_school_term_weekday | 10–20 | origin_residents_x_destination_jobs | 30.0 | 40.0 | 40.5 | 48.0 | 29.0 | 34.5 | 34.7 | 39.8 | 0.86 |
| france_excluding_idf | interpeak | interpeak_school_term_weekday | 1–2 | unweighted | 10.8 | 12.0 | 15.1 | 18.0 | 23.2 | 27.9 | 27.1 | 31.6 | 2.32 |
| france_excluding_idf | interpeak | interpeak_school_term_weekday | 1–2 | origin_residents_x_destination_jobs | 10.8 | 12.0 | 15.1 | 18.0 | 7.5 | 8.4 | 9.2 | 9.5 | 0.70 |
| france_excluding_idf | interpeak | interpeak_school_term_weekday | 20–40 | unweighted | 40.0 | 50.0 | 49.1 | 60.0 | 55.4 | 58.9 | 59.1 | 62.4 | 1.18 |
| france_excluding_idf | interpeak | interpeak_school_term_weekday | 20–40 | origin_residents_x_destination_jobs | 40.0 | 50.0 | 49.1 | 60.0 | 42.7 | 47.9 | 48.9 | 54.3 | 0.96 |
| france_excluding_idf | interpeak | interpeak_school_term_weekday | 2–5 | unweighted | 14.2 | 24.0 | 23.4 | 30.0 | 34.9 | 40.6 | 39.3 | 45.1 | 1.69 |
| france_excluding_idf | interpeak | interpeak_school_term_weekday | 2–5 | origin_residents_x_destination_jobs | 14.2 | 24.0 | 23.4 | 30.0 | 12.1 | 13.7 | 14.6 | 15.7 | 0.57 |
| france_excluding_idf | interpeak | interpeak_school_term_weekday | 40–80 | unweighted | 45.0 | 58.7 | 57.3 | 70.0 | 59.6 | 63.7 | 65.8 | 71.0 | 1.09 |
| france_excluding_idf | interpeak | interpeak_school_term_weekday | 40–80 | origin_residents_x_destination_jobs | 45.0 | 58.7 | 57.3 | 70.0 | 57.2 | 63.8 | 64.4 | 71.4 | 1.09 |
| france_excluding_idf | interpeak | interpeak_school_term_weekday | 5–10 | unweighted | 21.4 | 30.0 | 30.5 | 36.0 | 44.4 | 49.6 | 48.0 | 53.5 | 1.65 |
| france_excluding_idf | interpeak | interpeak_school_term_weekday | 5–10 | origin_residents_x_destination_jobs | 21.4 | 30.0 | 30.5 | 36.0 | 16.8 | 19.0 | 21.1 | 23.6 | 0.63 |
| france_excluding_idf | interpeak | free_flow | 10–20 | unweighted | 30.0 | 40.0 | 40.5 | 48.0 | 50.8 | 55.3 | 54.1 | 58.6 | 1.38 |
| france_excluding_idf | interpeak | free_flow | 10–20 | origin_residents_x_destination_jobs | 30.0 | 40.0 | 40.5 | 48.0 | 30.3 | 35.9 | 36.2 | 41.5 | 0.90 |
| france_excluding_idf | interpeak | free_flow | 1–2 | unweighted | 10.8 | 12.0 | 15.1 | 18.0 | 23.2 | 27.9 | 27.1 | 31.6 | 2.32 |
| france_excluding_idf | interpeak | free_flow | 1–2 | origin_residents_x_destination_jobs | 10.8 | 12.0 | 15.1 | 18.0 | 7.5 | 8.4 | 9.2 | 9.5 | 0.70 |
| france_excluding_idf | interpeak | free_flow | 20–40 | unweighted | 40.0 | 50.0 | 49.1 | 60.0 | 56.3 | 59.6 | 60.2 | 63.2 | 1.19 |
| france_excluding_idf | interpeak | free_flow | 20–40 | origin_residents_x_destination_jobs | 40.0 | 50.0 | 49.1 | 60.0 | 44.7 | 50.3 | 51.5 | 57.6 | 1.01 |
| france_excluding_idf | interpeak | free_flow | 2–5 | unweighted | 14.2 | 24.0 | 23.4 | 30.0 | 34.9 | 40.7 | 39.3 | 45.1 | 1.69 |
| france_excluding_idf | interpeak | free_flow | 2–5 | origin_residents_x_destination_jobs | 14.2 | 24.0 | 23.4 | 30.0 | 12.1 | 13.7 | 14.7 | 15.7 | 0.57 |
| france_excluding_idf | interpeak | free_flow | 40–80 | unweighted | 45.0 | 58.7 | 57.3 | 70.0 | 61.3 | 66.5 | 68.9 | 75.7 | 1.13 |
| france_excluding_idf | interpeak | free_flow | 40–80 | origin_residents_x_destination_jobs | 45.0 | 58.7 | 57.3 | 70.0 | 60.5 | 68.0 | 68.3 | 75.7 | 1.16 |
| france_excluding_idf | interpeak | free_flow | 5–10 | unweighted | 21.4 | 30.0 | 30.5 | 36.0 | 44.5 | 49.7 | 48.1 | 53.5 | 1.66 |
| france_excluding_idf | interpeak | free_flow | 5–10 | origin_residents_x_destination_jobs | 21.4 | 30.0 | 30.5 | 36.0 | 16.8 | 19.0 | 21.3 | 24.2 | 0.63 |
| france_excluding_idf | pm | pm_school_term_weekday | 10–20 | unweighted | 30.0 | 38.0 | 38.2 | 48.0 | 49.6 | 54.8 | 53.1 | 58.3 | 1.44 |
| france_excluding_idf | pm | pm_school_term_weekday | 10–20 | origin_residents_x_destination_jobs | 30.0 | 38.0 | 38.2 | 48.0 | 24.7 | 29.7 | 30.1 | 33.8 | 0.78 |
| france_excluding_idf | pm | pm_school_term_weekday | 1–2 | unweighted | 12.0 | 12.0 | 16.4 | 18.0 | 23.2 | 27.9 | 27.1 | 31.6 | 2.32 |
| france_excluding_idf | pm | pm_school_term_weekday | 1–2 | origin_residents_x_destination_jobs | 12.0 | 12.0 | 16.4 | 18.0 | 7.5 | 8.4 | 9.2 | 9.5 | 0.70 |
| france_excluding_idf | pm | pm_school_term_weekday | 20–40 | unweighted | 40.0 | 48.0 | 48.8 | 60.0 | 53.0 | 57.7 | 56.5 | 61.0 | 1.20 |
| france_excluding_idf | pm | pm_school_term_weekday | 20–40 | origin_residents_x_destination_jobs | 40.0 | 48.0 | 48.8 | 60.0 | 36.9 | 41.3 | 42.4 | 46.5 | 0.86 |
| france_excluding_idf | pm | pm_school_term_weekday | 2–5 | unweighted | 12.7 | 24.0 | 22.8 | 30.0 | 34.8 | 40.6 | 39.2 | 45.1 | 1.69 |
| france_excluding_idf | pm | pm_school_term_weekday | 2–5 | origin_residents_x_destination_jobs | 12.7 | 24.0 | 22.8 | 30.0 | 12.2 | 13.8 | 14.6 | 15.7 | 0.57 |
| france_excluding_idf | pm | pm_school_term_weekday | 40–80 | unweighted | 48.0 | 58.0 | 57.9 | 67.0 | 55.7 | 59.3 | 59.2 | 62.5 | 1.02 |
| france_excluding_idf | pm | pm_school_term_weekday | 40–80 | origin_residents_x_destination_jobs | 48.0 | 58.0 | 57.9 | 67.0 | 49.9 | 54.4 | 54.2 | 58.2 | 0.94 |
| france_excluding_idf | pm | pm_school_term_weekday | 5–10 | unweighted | 20.0 | 30.0 | 29.9 | 36.0 | 44.2 | 49.5 | 47.7 | 53.4 | 1.65 |
| france_excluding_idf | pm | pm_school_term_weekday | 5–10 | origin_residents_x_destination_jobs | 20.0 | 30.0 | 29.9 | 36.0 | 16.9 | 19.0 | 20.5 | 22.1 | 0.63 |
| nouvelle_aquitaine | am | am_school_term_weekday | 10–20 | unweighted | 30.0 | 40.0 | 39.8 | 48.0 | 49.8 | 54.9 | 53.2 | 58.3 | 1.37 |
| nouvelle_aquitaine | am | am_school_term_weekday | 10–20 | origin_residents_x_destination_jobs | 30.0 | 40.0 | 39.8 | 48.0 | 25.5 | 30.4 | 30.9 | 34.7 | 0.76 |
| nouvelle_aquitaine | am | am_school_term_weekday | 1–2 | unweighted | 12.0 | 12.0 | 16.0 | 18.0 | 23.2 | 27.9 | 27.1 | 31.6 | 2.32 |
| nouvelle_aquitaine | am | am_school_term_weekday | 1–2 | origin_residents_x_destination_jobs | 12.0 | 12.0 | 16.0 | 18.0 | 7.5 | 8.4 | 9.2 | 9.5 | 0.70 |
| nouvelle_aquitaine | am | am_school_term_weekday | 20–40 | unweighted | 42.0 | 50.4 | 52.0 | 60.0 | 53.7 | 57.9 | 57.0 | 61.2 | 1.15 |
| nouvelle_aquitaine | am | am_school_term_weekday | 20–40 | origin_residents_x_destination_jobs | 42.0 | 50.4 | 52.0 | 60.0 | 37.5 | 41.9 | 43.3 | 48.1 | 0.83 |
| nouvelle_aquitaine | am | am_school_term_weekday | 2–5 | unweighted | 14.2 | 24.0 | 27.5 | 36.0 | 34.9 | 40.6 | 39.2 | 45.1 | 1.69 |
| nouvelle_aquitaine | am | am_school_term_weekday | 2–5 | origin_residents_x_destination_jobs | 14.2 | 24.0 | 27.5 | 36.0 | 12.2 | 13.8 | 14.6 | 15.7 | 0.57 |
| nouvelle_aquitaine | am | am_school_term_weekday | 40–80 | unweighted | 37.0 | 56.0 | 51.7 | 63.2 | 56.8 | 60.0 | 60.2 | 63.4 | 1.07 |
| nouvelle_aquitaine | am | am_school_term_weekday | 40–80 | origin_residents_x_destination_jobs | 37.0 | 56.0 | 51.7 | 63.2 | 50.5 | 55.4 | 55.4 | 59.8 | 0.99 |
| nouvelle_aquitaine | am | am_school_term_weekday | 5–10 | unweighted | 24.0 | 32.0 | 35.2 | 42.9 | 44.2 | 49.6 | 47.8 | 53.4 | 1.55 |
| nouvelle_aquitaine | am | am_school_term_weekday | 5–10 | origin_residents_x_destination_jobs | 24.0 | 32.0 | 35.2 | 42.9 | 16.9 | 19.0 | 20.5 | 22.2 | 0.59 |
| nouvelle_aquitaine | interpeak | interpeak_school_term_weekday | 10–20 | unweighted | 30.0 | 40.0 | 39.6 | 45.0 | 50.4 | 55.1 | 53.8 | 58.4 | 1.38 |
| nouvelle_aquitaine | interpeak | interpeak_school_term_weekday | 10–20 | origin_residents_x_destination_jobs | 30.0 | 40.0 | 39.6 | 45.0 | 29.0 | 34.5 | 34.7 | 39.8 | 0.86 |
| nouvelle_aquitaine | interpeak | interpeak_school_term_weekday | 1–2 | unweighted | 12.0 | 12.0 | 15.4 | 18.0 | 23.2 | 27.9 | 27.1 | 31.6 | 2.32 |
| nouvelle_aquitaine | interpeak | interpeak_school_term_weekday | 1–2 | origin_residents_x_destination_jobs | 12.0 | 12.0 | 15.4 | 18.0 | 7.5 | 8.4 | 9.2 | 9.5 | 0.70 |
| nouvelle_aquitaine | interpeak | interpeak_school_term_weekday | 20–40 | unweighted | 40.0 | 50.0 | 48.8 | 60.0 | 55.4 | 58.9 | 59.1 | 62.4 | 1.18 |
| nouvelle_aquitaine | interpeak | interpeak_school_term_weekday | 20–40 | origin_residents_x_destination_jobs | 40.0 | 50.0 | 48.8 | 60.0 | 42.7 | 47.9 | 48.9 | 54.3 | 0.96 |
| nouvelle_aquitaine | interpeak | interpeak_school_term_weekday | 2–5 | unweighted | 12.0 | 24.0 | 23.6 | 32.0 | 34.9 | 40.6 | 39.3 | 45.1 | 1.69 |
| nouvelle_aquitaine | interpeak | interpeak_school_term_weekday | 2–5 | origin_residents_x_destination_jobs | 12.0 | 24.0 | 23.6 | 32.0 | 12.1 | 13.7 | 14.6 | 15.7 | 0.57 |
| nouvelle_aquitaine | interpeak | interpeak_school_term_weekday | 40–80 | unweighted | 36.5 | 60.0 | 56.4 | 71.0 | 59.6 | 63.7 | 65.8 | 71.0 | 1.06 |
| nouvelle_aquitaine | interpeak | interpeak_school_term_weekday | 40–80 | origin_residents_x_destination_jobs | 36.5 | 60.0 | 56.4 | 71.0 | 57.2 | 63.8 | 64.4 | 71.4 | 1.06 |
| nouvelle_aquitaine | interpeak | interpeak_school_term_weekday | 5–10 | unweighted | 24.0 | 32.0 | 32.8 | 36.8 | 44.4 | 49.6 | 48.0 | 53.5 | 1.55 |
| nouvelle_aquitaine | interpeak | interpeak_school_term_weekday | 5–10 | origin_residents_x_destination_jobs | 24.0 | 32.0 | 32.8 | 36.8 | 16.8 | 19.0 | 21.1 | 23.6 | 0.59 |
| nouvelle_aquitaine | interpeak | free_flow | 10–20 | unweighted | 30.0 | 40.0 | 39.6 | 45.0 | 50.8 | 55.3 | 54.1 | 58.6 | 1.38 |
| nouvelle_aquitaine | interpeak | free_flow | 10–20 | origin_residents_x_destination_jobs | 30.0 | 40.0 | 39.6 | 45.0 | 30.3 | 35.9 | 36.2 | 41.5 | 0.90 |
| nouvelle_aquitaine | interpeak | free_flow | 1–2 | unweighted | 12.0 | 12.0 | 15.4 | 18.0 | 23.2 | 27.9 | 27.1 | 31.6 | 2.32 |
| nouvelle_aquitaine | interpeak | free_flow | 1–2 | origin_residents_x_destination_jobs | 12.0 | 12.0 | 15.4 | 18.0 | 7.5 | 8.4 | 9.2 | 9.5 | 0.70 |
| nouvelle_aquitaine | interpeak | free_flow | 20–40 | unweighted | 40.0 | 50.0 | 48.8 | 60.0 | 56.3 | 59.6 | 60.2 | 63.2 | 1.19 |
| nouvelle_aquitaine | interpeak | free_flow | 20–40 | origin_residents_x_destination_jobs | 40.0 | 50.0 | 48.8 | 60.0 | 44.7 | 50.3 | 51.5 | 57.6 | 1.01 |
| nouvelle_aquitaine | interpeak | free_flow | 2–5 | unweighted | 12.0 | 24.0 | 23.6 | 32.0 | 34.9 | 40.7 | 39.3 | 45.1 | 1.69 |
| nouvelle_aquitaine | interpeak | free_flow | 2–5 | origin_residents_x_destination_jobs | 12.0 | 24.0 | 23.6 | 32.0 | 12.1 | 13.7 | 14.7 | 15.7 | 0.57 |
| nouvelle_aquitaine | interpeak | free_flow | 40–80 | unweighted | 36.5 | 60.0 | 56.4 | 71.0 | 61.3 | 66.5 | 68.9 | 75.7 | 1.11 |
| nouvelle_aquitaine | interpeak | free_flow | 40–80 | origin_residents_x_destination_jobs | 36.5 | 60.0 | 56.4 | 71.0 | 60.5 | 68.0 | 68.3 | 75.7 | 1.13 |
| nouvelle_aquitaine | interpeak | free_flow | 5–10 | unweighted | 24.0 | 32.0 | 32.8 | 36.8 | 44.5 | 49.7 | 48.1 | 53.5 | 1.55 |
| nouvelle_aquitaine | interpeak | free_flow | 5–10 | origin_residents_x_destination_jobs | 24.0 | 32.0 | 32.8 | 36.8 | 16.8 | 19.0 | 21.3 | 24.2 | 0.60 |
| nouvelle_aquitaine | pm | pm_school_term_weekday | 10–20 | unweighted | 30.0 | 40.0 | 40.1 | 48.0 | 49.6 | 54.8 | 53.1 | 58.3 | 1.37 |
| nouvelle_aquitaine | pm | pm_school_term_weekday | 10–20 | origin_residents_x_destination_jobs | 30.0 | 40.0 | 40.1 | 48.0 | 24.7 | 29.7 | 30.1 | 33.8 | 0.74 |
| nouvelle_aquitaine | pm | pm_school_term_weekday | 1–2 | unweighted | 12.0 | 13.2 | 18.1 | 20.0 | 23.2 | 27.9 | 27.1 | 31.6 | 2.11 |
| nouvelle_aquitaine | pm | pm_school_term_weekday | 1–2 | origin_residents_x_destination_jobs | 12.0 | 13.2 | 18.1 | 20.0 | 7.5 | 8.4 | 9.2 | 9.5 | 0.64 |
| nouvelle_aquitaine | pm | pm_school_term_weekday | 20–40 | unweighted | 40.0 | 50.0 | 50.7 | 60.0 | 53.0 | 57.7 | 56.5 | 61.0 | 1.15 |
| nouvelle_aquitaine | pm | pm_school_term_weekday | 20–40 | origin_residents_x_destination_jobs | 40.0 | 50.0 | 50.7 | 60.0 | 36.9 | 41.3 | 42.4 | 46.5 | 0.83 |
| nouvelle_aquitaine | pm | pm_school_term_weekday | 2–5 | unweighted | 13.6 | 21.6 | 20.8 | 24.0 | 34.8 | 40.6 | 39.2 | 45.1 | 1.88 |
| nouvelle_aquitaine | pm | pm_school_term_weekday | 2–5 | origin_residents_x_destination_jobs | 13.6 | 21.6 | 20.8 | 24.0 | 12.2 | 13.8 | 14.6 | 15.7 | 0.64 |
| nouvelle_aquitaine | pm | pm_school_term_weekday | 40–80 | unweighted | 40.0 | 55.7 | 55.8 | 66.7 | 55.7 | 59.3 | 59.2 | 62.5 | 1.06 |
| nouvelle_aquitaine | pm | pm_school_term_weekday | 40–80 | origin_residents_x_destination_jobs | 40.0 | 55.7 | 55.8 | 66.7 | 49.9 | 54.4 | 54.2 | 58.2 | 0.98 |
| nouvelle_aquitaine | pm | pm_school_term_weekday | 5–10 | unweighted | 24.0 | 32.0 | 32.3 | 42.0 | 44.2 | 49.5 | 47.7 | 53.4 | 1.55 |
| nouvelle_aquitaine | pm | pm_school_term_weekday | 5–10 | origin_residents_x_destination_jobs | 24.0 | 32.0 | 32.3 | 42.0 | 16.9 | 19.0 | 20.5 | 22.1 | 0.59 |

## 3. Model terminal-time share by local density class

This model-side table contains only the local class, not EMP commune density.

| Model period | Band (km) | Model weighting | Local density class | Pairs | Terminal-time share |
| --- | --- | --- | --- | --- | --- |
| free_flow | 10–20 | origin_residents_x_destination_jobs | dense | 65929 | 21.3% |
| free_flow | 10–20 | origin_residents_x_destination_jobs | intermediate | 188427 | 21.2% |
| free_flow | 10–20 | origin_residents_x_destination_jobs | sparse | 1292973 | 18.4% |
| free_flow | 10–20 | origin_residents_x_destination_jobs | very_sparse | 479623 | 11.5% |
| free_flow | 10–20 | unweighted | dense | 65929 | 16.1% |
| free_flow | 10–20 | unweighted | intermediate | 188573 | 13.6% |
| free_flow | 10–20 | unweighted | sparse | 1293480 | 10.4% |
| free_flow | 10–20 | unweighted | very_sparse | 479805 | 9.7% |
| free_flow | 1–2 | origin_residents_x_destination_jobs | dense | 757 | 59.9% |
| free_flow | 1–2 | origin_residents_x_destination_jobs | intermediate | 2328 | 54.7% |
| free_flow | 1–2 | origin_residents_x_destination_jobs | sparse | 15103 | 43.1% |
| free_flow | 1–2 | origin_residents_x_destination_jobs | very_sparse | 4635 | 41.4% |
| free_flow | 1–2 | unweighted | dense | 757 | 64.4% |
| free_flow | 1–2 | unweighted | intermediate | 2328 | 56.2% |
| free_flow | 1–2 | unweighted | sparse | 15103 | 50.0% |
| free_flow | 1–2 | unweighted | very_sparse | 4635 | 46.3% |
| free_flow | 20–40 | origin_residents_x_destination_jobs | dense | 255598 | 13.0% |
| free_flow | 20–40 | origin_residents_x_destination_jobs | intermediate | 719333 | 14.5% |
| free_flow | 20–40 | origin_residents_x_destination_jobs | sparse | 4023113 | 14.1% |
| free_flow | 20–40 | origin_residents_x_destination_jobs | very_sparse | 1564271 | 11.2% |
| free_flow | 20–40 | unweighted | dense | 255598 | 7.3% |
| free_flow | 20–40 | unweighted | intermediate | 720173 | 7.0% |
| free_flow | 20–40 | unweighted | sparse | 4025811 | 6.4% |
| free_flow | 20–40 | unweighted | very_sparse | 1565042 | 5.8% |
| free_flow | 2–5 | origin_residents_x_destination_jobs | dense | 5117 | 41.0% |
| free_flow | 2–5 | origin_residents_x_destination_jobs | intermediate | 16056 | 39.3% |
| free_flow | 2–5 | origin_residents_x_destination_jobs | sparse | 105604 | 29.9% |
| free_flow | 2–5 | origin_residents_x_destination_jobs | very_sparse | 30951 | 28.0% |
| free_flow | 2–5 | unweighted | dense | 5117 | 43.3% |
| free_flow | 2–5 | unweighted | intermediate | 16056 | 35.6% |
| free_flow | 2–5 | unweighted | sparse | 105604 | 30.7% |
| free_flow | 2–5 | unweighted | very_sparse | 30957 | 28.2% |
| free_flow | 40–80 | origin_residents_x_destination_jobs | dense | 698444 | 4.7% |
| free_flow | 40–80 | origin_residents_x_destination_jobs | intermediate | 1826449 | 7.8% |
| free_flow | 40–80 | origin_residents_x_destination_jobs | sparse | 9392796 | 9.2% |
| free_flow | 40–80 | origin_residents_x_destination_jobs | very_sparse | 4007803 | 8.8% |
| free_flow | 40–80 | unweighted | dense | 699834 | 3.8% |
| free_flow | 40–80 | unweighted | intermediate | 1829110 | 3.4% |
| free_flow | 40–80 | unweighted | sparse | 9400358 | 3.9% |
| free_flow | 40–80 | unweighted | very_sparse | 4013820 | 3.9% |
| free_flow | 5–10 | origin_residents_x_destination_jobs | dense | 17220 | 27.7% |
| free_flow | 5–10 | origin_residents_x_destination_jobs | intermediate | 52730 | 29.3% |
| free_flow | 5–10 | origin_residents_x_destination_jobs | sparse | 367084 | 20.7% |
| free_flow | 5–10 | origin_residents_x_destination_jobs | very_sparse | 121122 | 16.8% |
| free_flow | 5–10 | unweighted | dense | 17220 | 27.6% |
| free_flow | 5–10 | unweighted | intermediate | 52730 | 22.0% |
| free_flow | 5–10 | unweighted | sparse | 367111 | 17.9% |
| free_flow | 5–10 | unweighted | very_sparse | 121176 | 16.7% |
| am_school_term_weekday | 10–20 | origin_residents_x_destination_jobs | dense | 70667 | 18.3% |
| am_school_term_weekday | 10–20 | origin_residents_x_destination_jobs | intermediate | 199346 | 18.7% |
| am_school_term_weekday | 10–20 | origin_residents_x_destination_jobs | sparse | 1316504 | 17.1% |
| am_school_term_weekday | 10–20 | origin_residents_x_destination_jobs | very_sparse | 481049 | 11.6% |
| am_school_term_weekday | 10–20 | unweighted | dense | 70667 | 14.1% |
| am_school_term_weekday | 10–20 | unweighted | intermediate | 199488 | 12.8% |
| am_school_term_weekday | 10–20 | unweighted | sparse | 1317013 | 10.4% |
| am_school_term_weekday | 10–20 | unweighted | very_sparse | 481231 | 9.7% |
| am_school_term_weekday | 1–2 | origin_residents_x_destination_jobs | dense | 758 | 59.9% |
| am_school_term_weekday | 1–2 | origin_residents_x_destination_jobs | intermediate | 2329 | 54.7% |
| am_school_term_weekday | 1–2 | origin_residents_x_destination_jobs | sparse | 15105 | 43.1% |
| am_school_term_weekday | 1–2 | origin_residents_x_destination_jobs | very_sparse | 4635 | 41.4% |
| am_school_term_weekday | 1–2 | unweighted | dense | 758 | 64.4% |
| am_school_term_weekday | 1–2 | unweighted | intermediate | 2329 | 56.2% |
| am_school_term_weekday | 1–2 | unweighted | sparse | 15105 | 50.0% |
| am_school_term_weekday | 1–2 | unweighted | very_sparse | 4635 | 46.3% |
| am_school_term_weekday | 20–40 | origin_residents_x_destination_jobs | dense | 262816 | 9.7% |
| am_school_term_weekday | 20–40 | origin_residents_x_destination_jobs | intermediate | 752796 | 11.6% |
| am_school_term_weekday | 20–40 | origin_residents_x_destination_jobs | sparse | 4230231 | 12.0% |
| am_school_term_weekday | 20–40 | origin_residents_x_destination_jobs | very_sparse | 1613075 | 10.6% |
| am_school_term_weekday | 20–40 | unweighted | dense | 262816 | 6.1% |
| am_school_term_weekday | 20–40 | unweighted | intermediate | 753651 | 6.0% |
| am_school_term_weekday | 20–40 | unweighted | sparse | 4233124 | 6.1% |
| am_school_term_weekday | 20–40 | unweighted | very_sparse | 1613870 | 5.8% |
| am_school_term_weekday | 2–5 | origin_residents_x_destination_jobs | dense | 5285 | 40.9% |
| am_school_term_weekday | 2–5 | origin_residents_x_destination_jobs | intermediate | 16144 | 39.2% |
| am_school_term_weekday | 2–5 | origin_residents_x_destination_jobs | sparse | 105662 | 29.9% |
| am_school_term_weekday | 2–5 | origin_residents_x_destination_jobs | very_sparse | 30951 | 28.0% |
| am_school_term_weekday | 2–5 | unweighted | dense | 5285 | 42.9% |
| am_school_term_weekday | 2–5 | unweighted | intermediate | 16144 | 35.6% |
| am_school_term_weekday | 2–5 | unweighted | sparse | 105662 | 30.7% |
| am_school_term_weekday | 2–5 | unweighted | very_sparse | 30957 | 28.2% |
| am_school_term_weekday | 40–80 | origin_residents_x_destination_jobs | dense | 703483 | 3.9% |
| am_school_term_weekday | 40–80 | origin_residents_x_destination_jobs | intermediate | 1886237 | 6.2% |
| am_school_term_weekday | 40–80 | origin_residents_x_destination_jobs | sparse | 10152562 | 7.4% |
| am_school_term_weekday | 40–80 | origin_residents_x_destination_jobs | very_sparse | 4458128 | 7.4% |
| am_school_term_weekday | 40–80 | unweighted | dense | 705332 | 3.2% |
| am_school_term_weekday | 40–80 | unweighted | intermediate | 1889916 | 2.9% |
| am_school_term_weekday | 40–80 | unweighted | sparse | 10162245 | 3.4% |
| am_school_term_weekday | 40–80 | unweighted | very_sparse | 4464370 | 3.5% |
| am_school_term_weekday | 5–10 | origin_residents_x_destination_jobs | dense | 18951 | 26.9% |
| am_school_term_weekday | 5–10 | origin_residents_x_destination_jobs | intermediate | 54538 | 28.0% |
| am_school_term_weekday | 5–10 | origin_residents_x_destination_jobs | sparse | 368213 | 20.6% |
| am_school_term_weekday | 5–10 | origin_residents_x_destination_jobs | very_sparse | 121129 | 16.8% |
| am_school_term_weekday | 5–10 | unweighted | dense | 18951 | 26.2% |
| am_school_term_weekday | 5–10 | unweighted | intermediate | 54538 | 21.8% |
| am_school_term_weekday | 5–10 | unweighted | sparse | 368240 | 17.9% |
| am_school_term_weekday | 5–10 | unweighted | very_sparse | 121183 | 16.7% |
| interpeak_school_term_weekday | 10–20 | origin_residents_x_destination_jobs | dense | 67899 | 20.4% |
| interpeak_school_term_weekday | 10–20 | origin_residents_x_destination_jobs | intermediate | 192126 | 20.6% |
| interpeak_school_term_weekday | 10–20 | origin_residents_x_destination_jobs | sparse | 1301753 | 18.1% |
| interpeak_school_term_weekday | 10–20 | origin_residents_x_destination_jobs | very_sparse | 480160 | 11.5% |
| interpeak_school_term_weekday | 10–20 | unweighted | dense | 67899 | 15.4% |
| interpeak_school_term_weekday | 10–20 | unweighted | intermediate | 192272 | 13.3% |
| interpeak_school_term_weekday | 10–20 | unweighted | sparse | 1302263 | 10.4% |
| interpeak_school_term_weekday | 10–20 | unweighted | very_sparse | 480342 | 9.7% |
| interpeak_school_term_weekday | 1–2 | origin_residents_x_destination_jobs | dense | 758 | 59.9% |
| interpeak_school_term_weekday | 1–2 | origin_residents_x_destination_jobs | intermediate | 2328 | 54.7% |
| interpeak_school_term_weekday | 1–2 | origin_residents_x_destination_jobs | sparse | 15105 | 43.1% |
| interpeak_school_term_weekday | 1–2 | origin_residents_x_destination_jobs | very_sparse | 4635 | 41.4% |
| interpeak_school_term_weekday | 1–2 | unweighted | dense | 758 | 64.4% |
| interpeak_school_term_weekday | 1–2 | unweighted | intermediate | 2328 | 56.2% |
| interpeak_school_term_weekday | 1–2 | unweighted | sparse | 15105 | 50.0% |
| interpeak_school_term_weekday | 1–2 | unweighted | very_sparse | 4635 | 46.3% |
| interpeak_school_term_weekday | 20–40 | origin_residents_x_destination_jobs | dense | 259027 | 11.9% |
| interpeak_school_term_weekday | 20–40 | origin_residents_x_destination_jobs | intermediate | 737961 | 13.6% |
| interpeak_school_term_weekday | 20–40 | origin_residents_x_destination_jobs | sparse | 4100588 | 13.5% |
| interpeak_school_term_weekday | 20–40 | origin_residents_x_destination_jobs | very_sparse | 1574507 | 11.1% |
| interpeak_school_term_weekday | 20–40 | unweighted | dense | 259027 | 6.8% |
| interpeak_school_term_weekday | 20–40 | unweighted | intermediate | 738771 | 6.6% |
| interpeak_school_term_weekday | 20–40 | unweighted | sparse | 4103379 | 6.3% |
| interpeak_school_term_weekday | 20–40 | unweighted | very_sparse | 1575306 | 5.8% |
| interpeak_school_term_weekday | 2–5 | origin_residents_x_destination_jobs | dense | 5168 | 40.9% |
| interpeak_school_term_weekday | 2–5 | origin_residents_x_destination_jobs | intermediate | 16100 | 39.3% |
| interpeak_school_term_weekday | 2–5 | origin_residents_x_destination_jobs | sparse | 105647 | 29.9% |
| interpeak_school_term_weekday | 2–5 | origin_residents_x_destination_jobs | very_sparse | 30951 | 28.0% |
| interpeak_school_term_weekday | 2–5 | unweighted | dense | 5168 | 43.1% |
| interpeak_school_term_weekday | 2–5 | unweighted | intermediate | 16100 | 35.6% |
| interpeak_school_term_weekday | 2–5 | unweighted | sparse | 105647 | 30.7% |
| interpeak_school_term_weekday | 2–5 | unweighted | very_sparse | 30957 | 28.2% |
| interpeak_school_term_weekday | 40–80 | origin_residents_x_destination_jobs | dense | 692334 | 4.4% |
| interpeak_school_term_weekday | 40–80 | origin_residents_x_destination_jobs | intermediate | 1835983 | 7.4% |
| interpeak_school_term_weekday | 40–80 | origin_residents_x_destination_jobs | sparse | 9720729 | 8.7% |
| interpeak_school_term_weekday | 40–80 | origin_residents_x_destination_jobs | very_sparse | 4175242 | 8.4% |
| interpeak_school_term_weekday | 40–80 | unweighted | dense | 694136 | 3.6% |
| interpeak_school_term_weekday | 40–80 | unweighted | intermediate | 1839529 | 3.2% |
| interpeak_school_term_weekday | 40–80 | unweighted | sparse | 9729530 | 3.7% |
| interpeak_school_term_weekday | 40–80 | unweighted | very_sparse | 4181320 | 3.8% |
| interpeak_school_term_weekday | 5–10 | origin_residents_x_destination_jobs | dense | 17731 | 27.4% |
| interpeak_school_term_weekday | 5–10 | origin_residents_x_destination_jobs | intermediate | 53387 | 28.9% |
| interpeak_school_term_weekday | 5–10 | origin_residents_x_destination_jobs | sparse | 367797 | 20.7% |
| interpeak_school_term_weekday | 5–10 | origin_residents_x_destination_jobs | very_sparse | 121132 | 16.8% |
| interpeak_school_term_weekday | 5–10 | unweighted | dense | 17731 | 27.1% |
| interpeak_school_term_weekday | 5–10 | unweighted | intermediate | 53387 | 21.9% |
| interpeak_school_term_weekday | 5–10 | unweighted | sparse | 367824 | 17.9% |
| interpeak_school_term_weekday | 5–10 | unweighted | very_sparse | 121186 | 16.7% |
| pm_school_term_weekday | 10–20 | origin_residents_x_destination_jobs | dense | 73329 | 17.7% |
| pm_school_term_weekday | 10–20 | origin_residents_x_destination_jobs | intermediate | 201539 | 18.6% |
| pm_school_term_weekday | 10–20 | origin_residents_x_destination_jobs | sparse | 1317710 | 17.3% |
| pm_school_term_weekday | 10–20 | origin_residents_x_destination_jobs | very_sparse | 480980 | 11.5% |
| pm_school_term_weekday | 10–20 | unweighted | dense | 73329 | 13.5% |
| pm_school_term_weekday | 10–20 | unweighted | intermediate | 201684 | 12.6% |
| pm_school_term_weekday | 10–20 | unweighted | sparse | 1318221 | 10.4% |
| pm_school_term_weekday | 10–20 | unweighted | very_sparse | 481162 | 9.7% |
| pm_school_term_weekday | 1–2 | origin_residents_x_destination_jobs | dense | 758 | 59.9% |
| pm_school_term_weekday | 1–2 | origin_residents_x_destination_jobs | intermediate | 2329 | 54.7% |
| pm_school_term_weekday | 1–2 | origin_residents_x_destination_jobs | sparse | 15105 | 43.1% |
| pm_school_term_weekday | 1–2 | origin_residents_x_destination_jobs | very_sparse | 4635 | 41.4% |
| pm_school_term_weekday | 1–2 | unweighted | dense | 758 | 64.4% |
| pm_school_term_weekday | 1–2 | unweighted | intermediate | 2329 | 56.2% |
| pm_school_term_weekday | 1–2 | unweighted | sparse | 15105 | 50.0% |
| pm_school_term_weekday | 1–2 | unweighted | very_sparse | 4635 | 46.3% |
| pm_school_term_weekday | 20–40 | origin_residents_x_destination_jobs | dense | 266390 | 8.8% |
| pm_school_term_weekday | 20–40 | origin_residents_x_destination_jobs | intermediate | 761493 | 11.4% |
| pm_school_term_weekday | 20–40 | origin_residents_x_destination_jobs | sparse | 4250220 | 12.0% |
| pm_school_term_weekday | 20–40 | origin_residents_x_destination_jobs | very_sparse | 1613524 | 10.7% |
| pm_school_term_weekday | 20–40 | unweighted | dense | 266390 | 5.7% |
| pm_school_term_weekday | 20–40 | unweighted | intermediate | 762354 | 5.8% |
| pm_school_term_weekday | 20–40 | unweighted | sparse | 4253123 | 6.1% |
| pm_school_term_weekday | 20–40 | unweighted | very_sparse | 1614338 | 5.8% |
| pm_school_term_weekday | 2–5 | origin_residents_x_destination_jobs | dense | 5298 | 40.9% |
| pm_school_term_weekday | 2–5 | origin_residents_x_destination_jobs | intermediate | 16149 | 39.2% |
| pm_school_term_weekday | 2–5 | origin_residents_x_destination_jobs | sparse | 105670 | 29.9% |
| pm_school_term_weekday | 2–5 | origin_residents_x_destination_jobs | very_sparse | 30951 | 28.0% |
| pm_school_term_weekday | 2–5 | unweighted | dense | 5298 | 42.9% |
| pm_school_term_weekday | 2–5 | unweighted | intermediate | 16149 | 35.6% |
| pm_school_term_weekday | 2–5 | unweighted | sparse | 105670 | 30.7% |
| pm_school_term_weekday | 2–5 | unweighted | very_sparse | 30957 | 28.2% |
| pm_school_term_weekday | 40–80 | origin_residents_x_destination_jobs | dense | 708425 | 3.7% |
| pm_school_term_weekday | 40–80 | origin_residents_x_destination_jobs | intermediate | 1895726 | 6.1% |
| pm_school_term_weekday | 40–80 | origin_residents_x_destination_jobs | sparse | 10195123 | 7.4% |
| pm_school_term_weekday | 40–80 | origin_residents_x_destination_jobs | very_sparse | 4485537 | 7.5% |
| pm_school_term_weekday | 40–80 | unweighted | dense | 710288 | 3.0% |
| pm_school_term_weekday | 40–80 | unweighted | intermediate | 1899401 | 2.8% |
| pm_school_term_weekday | 40–80 | unweighted | sparse | 10205031 | 3.3% |
| pm_school_term_weekday | 40–80 | unweighted | very_sparse | 4491769 | 3.5% |
| pm_school_term_weekday | 5–10 | origin_residents_x_destination_jobs | dense | 19333 | 26.8% |
| pm_school_term_weekday | 5–10 | origin_residents_x_destination_jobs | intermediate | 54780 | 28.0% |
| pm_school_term_weekday | 5–10 | origin_residents_x_destination_jobs | sparse | 368404 | 20.6% |
| pm_school_term_weekday | 5–10 | origin_residents_x_destination_jobs | very_sparse | 121132 | 16.8% |
| pm_school_term_weekday | 5–10 | unweighted | dense | 19333 | 26.0% |
| pm_school_term_weekday | 5–10 | unweighted | intermediate | 54780 | 21.7% |
| pm_school_term_weekday | 5–10 | unweighted | sparse | 368431 | 17.9% |
| pm_school_term_weekday | 5–10 | unweighted | very_sparse | 121186 | 16.7% |

## 4. Survey commune class and model local class (orientation only)

The following are different classifications: survey `DENSITECOM_ORI` is an EMP commune category; `local_density_class` is computed locally for the model. They are side by side for orientation only, not matched categories; no commune-scale category enters model calculations. Survey values are repeated across model weightings and model values across survey scopes. Unknown survey codes are shown separately.

| Survey scope | Survey period | Model period | Band (km) | Model weighting | Survey commune code | Survey median (min) | Survey mean (min) | Model local class | Model median (min) | Model mean (min) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| france_excluding_idf | am | am_school_term_weekday | 10–20 | unweighted | 1 | 25.0 | 25.9 | dense | 25.8 | 26.2 |
| france_excluding_idf | am | am_school_term_weekday | 10–20 | unweighted | 2 | 20.0 | 22.7 | intermediate | 20.8 | 21.8 |
| france_excluding_idf | am | am_school_term_weekday | 10–20 | unweighted | 3 | 20.0 | 20.8 | sparse | 17.3 | 17.5 |
| france_excluding_idf | am | am_school_term_weekday | 10–20 | unweighted | 4 | 15.0 | 17.3 | very_sparse | 16.0 | 16.0 |
| france_excluding_idf | am | am_school_term_weekday | 10–20 | origin_residents_x_destination_jobs | 1 | 25.0 | 25.9 | dense | 30.3 | 30.2 |
| france_excluding_idf | am | am_school_term_weekday | 10–20 | origin_residents_x_destination_jobs | 2 | 20.0 | 22.7 | intermediate | 30.7 | 30.5 |
| france_excluding_idf | am | am_school_term_weekday | 10–20 | origin_residents_x_destination_jobs | 3 | 20.0 | 20.8 | sparse | 25.0 | 25.6 |
| france_excluding_idf | am | am_school_term_weekday | 10–20 | origin_residents_x_destination_jobs | 4 | 15.0 | 17.3 | very_sparse | 17.8 | 18.4 |
| france_excluding_idf | am | am_school_term_weekday | 1–2 | unweighted | 1 | 5.0 | 6.7 | dense | 10.2 | 10.1 |
| france_excluding_idf | am | am_school_term_weekday | 1–2 | unweighted | 2 | 5.0 | 5.1 | intermediate | 5.3 | 5.3 |
| france_excluding_idf | am | am_school_term_weekday | 1–2 | unweighted | 3 | 5.0 | 4.8 | sparse | 3.3 | 3.4 |
| france_excluding_idf | am | am_school_term_weekday | 1–2 | unweighted | 4 | 5.0 | 5.0 | very_sparse | 2.7 | 2.7 |
| france_excluding_idf | am | am_school_term_weekday | 1–2 | origin_residents_x_destination_jobs | 1 | 5.0 | 6.7 | dense | 11.2 | 11.2 |
| france_excluding_idf | am | am_school_term_weekday | 1–2 | origin_residents_x_destination_jobs | 2 | 5.0 | 5.1 | intermediate | 5.8 | 6.0 |
| france_excluding_idf | am | am_school_term_weekday | 1–2 | origin_residents_x_destination_jobs | 3 | 5.0 | 4.8 | sparse | 4.0 | 4.1 |
| france_excluding_idf | am | am_school_term_weekday | 1–2 | origin_residents_x_destination_jobs | 4 | 5.0 | 5.0 | very_sparse | 3.0 | 3.1 |
| france_excluding_idf | am | am_school_term_weekday | 20–40 | unweighted | 1 | 40.0 | 43.8 | dense | 37.2 | 37.1 |
| france_excluding_idf | am | am_school_term_weekday | 20–40 | unweighted | 2 | 30.0 | 34.9 | intermediate | 35.8 | 35.7 |
| france_excluding_idf | am | am_school_term_weekday | 20–40 | unweighted | 3 | 30.0 | 33.8 | sparse | 32.5 | 32.8 |
| france_excluding_idf | am | am_school_term_weekday | 20–40 | unweighted | 4 | 30.0 | 34.1 | very_sparse | 30.5 | 30.7 |
| france_excluding_idf | am | am_school_term_weekday | 20–40 | origin_residents_x_destination_jobs | 1 | 40.0 | 43.8 | dense | 37.3 | 37.7 |
| france_excluding_idf | am | am_school_term_weekday | 20–40 | origin_residents_x_destination_jobs | 2 | 30.0 | 34.9 | intermediate | 40.5 | 40.8 |
| france_excluding_idf | am | am_school_term_weekday | 20–40 | origin_residents_x_destination_jobs | 3 | 30.0 | 33.8 | sparse | 43.0 | 42.4 |
| france_excluding_idf | am | am_school_term_weekday | 20–40 | origin_residents_x_destination_jobs | 4 | 30.0 | 34.1 | very_sparse | 39.5 | 39.8 |
| france_excluding_idf | am | am_school_term_weekday | 2–5 | unweighted | 1 | 10.0 | 11.6 | dense | 14.2 | 14.2 |
| france_excluding_idf | am | am_school_term_weekday | 2–5 | unweighted | 2 | 10.0 | 9.7 | intermediate | 8.0 | 8.3 |
| france_excluding_idf | am | am_school_term_weekday | 2–5 | unweighted | 3 | 5.0 | 7.4 | sparse | 5.5 | 5.6 |
| france_excluding_idf | am | am_school_term_weekday | 2–5 | unweighted | 4 | 5.0 | 5.7 | very_sparse | 4.8 | 4.8 |
| france_excluding_idf | am | am_school_term_weekday | 2–5 | origin_residents_x_destination_jobs | 1 | 10.0 | 11.6 | dense | 16.0 | 16.2 |
| france_excluding_idf | am | am_school_term_weekday | 2–5 | origin_residents_x_destination_jobs | 2 | 10.0 | 9.7 | intermediate | 10.0 | 10.5 |
| france_excluding_idf | am | am_school_term_weekday | 2–5 | origin_residents_x_destination_jobs | 3 | 5.0 | 7.4 | sparse | 6.5 | 6.6 |
| france_excluding_idf | am | am_school_term_weekday | 2–5 | origin_residents_x_destination_jobs | 4 | 5.0 | 5.7 | very_sparse | 5.0 | 5.1 |
| france_excluding_idf | am | am_school_term_weekday | 40–80 | unweighted | 1 | 60.0 | 78.9 | dense | 57.7 | 58.6 |
| france_excluding_idf | am | am_school_term_weekday | 40–80 | unweighted | 2 | 60.0 | 62.2 | intermediate | 58.8 | 59.2 |
| france_excluding_idf | am | am_school_term_weekday | 40–80 | unweighted | 3 | 60.0 | 68.0 | sparse | 60.2 | 60.3 |
| france_excluding_idf | am | am_school_term_weekday | 40–80 | unweighted | 4 | 60.0 | 64.2 | very_sparse | 59.5 | 59.6 |
| france_excluding_idf | am | am_school_term_weekday | 40–80 | origin_residents_x_destination_jobs | 1 | 60.0 | 78.9 | dense | 58.5 | 59.2 |
| france_excluding_idf | am | am_school_term_weekday | 40–80 | origin_residents_x_destination_jobs | 2 | 60.0 | 62.2 | intermediate | 62.2 | 62.2 |
| france_excluding_idf | am | am_school_term_weekday | 40–80 | origin_residents_x_destination_jobs | 3 | 60.0 | 68.0 | sparse | 63.8 | 64.0 |
| france_excluding_idf | am | am_school_term_weekday | 40–80 | origin_residents_x_destination_jobs | 4 | 60.0 | 64.2 | very_sparse | 67.5 | 67.2 |
| france_excluding_idf | am | am_school_term_weekday | 5–10 | unweighted | 1 | 20.0 | 21.1 | dense | 19.7 | 20.3 |
| france_excluding_idf | am | am_school_term_weekday | 5–10 | unweighted | 2 | 13.0 | 14.2 | intermediate | 12.7 | 13.4 |
| france_excluding_idf | am | am_school_term_weekday | 5–10 | unweighted | 3 | 10.0 | 12.5 | sparse | 9.7 | 9.7 |
| france_excluding_idf | am | am_school_term_weekday | 5–10 | unweighted | 4 | 10.0 | 12.0 | very_sparse | 8.7 | 8.6 |
| france_excluding_idf | am | am_school_term_weekday | 5–10 | origin_residents_x_destination_jobs | 1 | 20.0 | 21.1 | dense | 23.8 | 24.1 |
| france_excluding_idf | am | am_school_term_weekday | 5–10 | origin_residents_x_destination_jobs | 2 | 13.0 | 14.2 | intermediate | 18.7 | 18.4 |
| france_excluding_idf | am | am_school_term_weekday | 5–10 | origin_residents_x_destination_jobs | 3 | 10.0 | 12.5 | sparse | 11.7 | 12.1 |
| france_excluding_idf | am | am_school_term_weekday | 5–10 | origin_residents_x_destination_jobs | 4 | 10.0 | 12.0 | very_sparse | 9.8 | 9.8 |
| france_excluding_idf | interpeak | interpeak_school_term_weekday | 10–20 | unweighted | 1 | 20.0 | 25.2 | dense | 23.7 | 24.0 |
| france_excluding_idf | interpeak | interpeak_school_term_weekday | 10–20 | unweighted | 2 | 20.0 | 22.1 | intermediate | 20.2 | 20.7 |
| france_excluding_idf | interpeak | interpeak_school_term_weekday | 10–20 | unweighted | 3 | 15.0 | 19.5 | sparse | 17.2 | 17.3 |
| france_excluding_idf | interpeak | interpeak_school_term_weekday | 10–20 | unweighted | 4 | 15.0 | 18.6 | very_sparse | 16.0 | 16.0 |
| france_excluding_idf | interpeak | interpeak_school_term_weekday | 10–20 | origin_residents_x_destination_jobs | 1 | 20.0 | 25.2 | dense | 26.8 | 27.1 |
| france_excluding_idf | interpeak | interpeak_school_term_weekday | 10–20 | origin_residents_x_destination_jobs | 2 | 20.0 | 22.1 | intermediate | 27.2 | 27.6 |
| france_excluding_idf | interpeak | interpeak_school_term_weekday | 10–20 | origin_residents_x_destination_jobs | 3 | 15.0 | 19.5 | sparse | 23.0 | 23.6 |
| france_excluding_idf | interpeak | interpeak_school_term_weekday | 10–20 | origin_residents_x_destination_jobs | 4 | 15.0 | 18.6 | very_sparse | 17.7 | 18.2 |
| france_excluding_idf | interpeak | free_flow | 10–20 | unweighted | 1 | 20.0 | 25.2 | dense | 22.7 | 23.1 |
| france_excluding_idf | interpeak | free_flow | 10–20 | unweighted | 2 | 20.0 | 22.1 | intermediate | 19.8 | 20.2 |
| france_excluding_idf | interpeak | free_flow | 10–20 | unweighted | 3 | 15.0 | 19.5 | sparse | 17.2 | 17.2 |
| france_excluding_idf | interpeak | free_flow | 10–20 | unweighted | 4 | 15.0 | 18.6 | very_sparse | 16.0 | 16.0 |
| france_excluding_idf | interpeak | free_flow | 10–20 | origin_residents_x_destination_jobs | 1 | 20.0 | 25.2 | dense | 25.5 | 26.0 |
| france_excluding_idf | interpeak | free_flow | 10–20 | origin_residents_x_destination_jobs | 2 | 20.0 | 22.1 | intermediate | 26.2 | 26.8 |
| france_excluding_idf | interpeak | free_flow | 10–20 | origin_residents_x_destination_jobs | 3 | 15.0 | 19.5 | sparse | 22.3 | 23.0 |
| france_excluding_idf | interpeak | free_flow | 10–20 | origin_residents_x_destination_jobs | 4 | 15.0 | 18.6 | very_sparse | 17.7 | 18.2 |
| france_excluding_idf | interpeak | interpeak_school_term_weekday | 1–2 | unweighted | 1 | 5.0 | 7.7 | dense | 10.2 | 10.1 |
| france_excluding_idf | interpeak | interpeak_school_term_weekday | 1–2 | unweighted | 2 | 5.0 | 6.1 | intermediate | 5.3 | 5.3 |
| france_excluding_idf | interpeak | interpeak_school_term_weekday | 1–2 | unweighted | 3 | 5.0 | 5.1 | sparse | 3.3 | 3.4 |
| france_excluding_idf | interpeak | interpeak_school_term_weekday | 1–2 | unweighted | 4 | 5.0 | 5.9 | very_sparse | 2.7 | 2.7 |
| france_excluding_idf | interpeak | interpeak_school_term_weekday | 1–2 | origin_residents_x_destination_jobs | 1 | 5.0 | 7.7 | dense | 11.2 | 11.2 |
| france_excluding_idf | interpeak | interpeak_school_term_weekday | 1–2 | origin_residents_x_destination_jobs | 2 | 5.0 | 6.1 | intermediate | 5.8 | 6.0 |
| france_excluding_idf | interpeak | interpeak_school_term_weekday | 1–2 | origin_residents_x_destination_jobs | 3 | 5.0 | 5.1 | sparse | 4.0 | 4.1 |
| france_excluding_idf | interpeak | interpeak_school_term_weekday | 1–2 | origin_residents_x_destination_jobs | 4 | 5.0 | 5.9 | very_sparse | 3.0 | 3.1 |
| france_excluding_idf | interpeak | free_flow | 1–2 | unweighted | 1 | 5.0 | 7.7 | dense | 10.2 | 10.1 |
| france_excluding_idf | interpeak | free_flow | 1–2 | unweighted | 2 | 5.0 | 6.1 | intermediate | 5.3 | 5.3 |
| france_excluding_idf | interpeak | free_flow | 1–2 | unweighted | 3 | 5.0 | 5.1 | sparse | 3.3 | 3.4 |
| france_excluding_idf | interpeak | free_flow | 1–2 | unweighted | 4 | 5.0 | 5.9 | very_sparse | 2.7 | 2.7 |
| france_excluding_idf | interpeak | free_flow | 1–2 | origin_residents_x_destination_jobs | 1 | 5.0 | 7.7 | dense | 11.2 | 11.2 |
| france_excluding_idf | interpeak | free_flow | 1–2 | origin_residents_x_destination_jobs | 2 | 5.0 | 6.1 | intermediate | 5.8 | 6.0 |
| france_excluding_idf | interpeak | free_flow | 1–2 | origin_residents_x_destination_jobs | 3 | 5.0 | 5.1 | sparse | 4.0 | 4.1 |
| france_excluding_idf | interpeak | free_flow | 1–2 | origin_residents_x_destination_jobs | 4 | 5.0 | 5.9 | very_sparse | 3.0 | 3.1 |
| france_excluding_idf | interpeak | interpeak_school_term_weekday | 20–40 | unweighted | 1 | 30.0 | 39.6 | dense | 33.5 | 33.8 |
| france_excluding_idf | interpeak | interpeak_school_term_weekday | 20–40 | unweighted | 2 | 30.0 | 34.8 | intermediate | 33.0 | 32.9 |
| france_excluding_idf | interpeak | interpeak_school_term_weekday | 20–40 | unweighted | 3 | 30.0 | 32.5 | sparse | 31.3 | 31.5 |
| france_excluding_idf | interpeak | interpeak_school_term_weekday | 20–40 | unweighted | 4 | 30.0 | 33.5 | very_sparse | 30.2 | 30.2 |
| france_excluding_idf | interpeak | interpeak_school_term_weekday | 20–40 | unweighted | unknown | 43.4 | 43.4 | — | — | — |
| france_excluding_idf | interpeak | interpeak_school_term_weekday | 20–40 | origin_residents_x_destination_jobs | 1 | 30.0 | 39.6 | dense | 33.0 | 33.5 |
| france_excluding_idf | interpeak | interpeak_school_term_weekday | 20–40 | origin_residents_x_destination_jobs | 2 | 30.0 | 34.8 | intermediate | 35.2 | 35.5 |
| france_excluding_idf | interpeak | interpeak_school_term_weekday | 20–40 | origin_residents_x_destination_jobs | 3 | 30.0 | 32.5 | sparse | 37.5 | 37.6 |
| france_excluding_idf | interpeak | interpeak_school_term_weekday | 20–40 | origin_residents_x_destination_jobs | 4 | 30.0 | 33.5 | very_sparse | 36.5 | 36.6 |
| france_excluding_idf | interpeak | interpeak_school_term_weekday | 20–40 | origin_residents_x_destination_jobs | unknown | 43.4 | 43.4 | — | — | — |
| france_excluding_idf | interpeak | free_flow | 20–40 | unweighted | 1 | 30.0 | 39.6 | dense | 31.5 | 31.9 |
| france_excluding_idf | interpeak | free_flow | 20–40 | unweighted | 2 | 30.0 | 34.8 | intermediate | 31.3 | 31.4 |
| france_excluding_idf | interpeak | free_flow | 20–40 | unweighted | 3 | 30.0 | 32.5 | sparse | 30.8 | 30.9 |
| france_excluding_idf | interpeak | free_flow | 20–40 | unweighted | 4 | 30.0 | 33.5 | very_sparse | 30.0 | 30.1 |
| france_excluding_idf | interpeak | free_flow | 20–40 | unweighted | unknown | 43.4 | 43.4 | — | — | — |
| france_excluding_idf | interpeak | free_flow | 20–40 | origin_residents_x_destination_jobs | 1 | 30.0 | 39.6 | dense | 31.3 | 31.8 |
| france_excluding_idf | interpeak | free_flow | 20–40 | origin_residents_x_destination_jobs | 2 | 30.0 | 34.8 | intermediate | 33.2 | 33.6 |
| france_excluding_idf | interpeak | free_flow | 20–40 | origin_residents_x_destination_jobs | 3 | 30.0 | 32.5 | sparse | 35.8 | 36.0 |
| france_excluding_idf | interpeak | free_flow | 20–40 | origin_residents_x_destination_jobs | 4 | 30.0 | 33.5 | very_sparse | 35.8 | 36.0 |
| france_excluding_idf | interpeak | free_flow | 20–40 | origin_residents_x_destination_jobs | unknown | 43.4 | 43.4 | — | — | — |
| france_excluding_idf | interpeak | interpeak_school_term_weekday | 2–5 | unweighted | 1 | 10.0 | 11.4 | dense | 14.0 | 14.1 |
| france_excluding_idf | interpeak | interpeak_school_term_weekday | 2–5 | unweighted | 2 | 10.0 | 9.2 | intermediate | 8.0 | 8.2 |
| france_excluding_idf | interpeak | interpeak_school_term_weekday | 2–5 | unweighted | 3 | 5.0 | 7.4 | sparse | 5.5 | 5.6 |
| france_excluding_idf | interpeak | interpeak_school_term_weekday | 2–5 | unweighted | 4 | 5.0 | 6.6 | very_sparse | 4.8 | 4.8 |
| france_excluding_idf | interpeak | interpeak_school_term_weekday | 2–5 | origin_residents_x_destination_jobs | 1 | 10.0 | 11.4 | dense | 16.0 | 16.2 |
| france_excluding_idf | interpeak | interpeak_school_term_weekday | 2–5 | origin_residents_x_destination_jobs | 2 | 10.0 | 9.2 | intermediate | 10.0 | 10.5 |
| france_excluding_idf | interpeak | interpeak_school_term_weekday | 2–5 | origin_residents_x_destination_jobs | 3 | 5.0 | 7.4 | sparse | 6.5 | 6.6 |
| france_excluding_idf | interpeak | interpeak_school_term_weekday | 2–5 | origin_residents_x_destination_jobs | 4 | 5.0 | 6.6 | very_sparse | 5.0 | 5.1 |
| france_excluding_idf | interpeak | free_flow | 2–5 | unweighted | 1 | 10.0 | 11.4 | dense | 14.0 | 14.1 |
| france_excluding_idf | interpeak | free_flow | 2–5 | unweighted | 2 | 10.0 | 9.2 | intermediate | 8.0 | 8.2 |
| france_excluding_idf | interpeak | free_flow | 2–5 | unweighted | 3 | 5.0 | 7.4 | sparse | 5.5 | 5.6 |
| france_excluding_idf | interpeak | free_flow | 2–5 | unweighted | 4 | 5.0 | 6.6 | very_sparse | 4.8 | 4.8 |
| france_excluding_idf | interpeak | free_flow | 2–5 | origin_residents_x_destination_jobs | 1 | 10.0 | 11.4 | dense | 16.0 | 16.2 |
| france_excluding_idf | interpeak | free_flow | 2–5 | origin_residents_x_destination_jobs | 2 | 10.0 | 9.2 | intermediate | 10.0 | 10.5 |
| france_excluding_idf | interpeak | free_flow | 2–5 | origin_residents_x_destination_jobs | 3 | 5.0 | 7.4 | sparse | 6.5 | 6.6 |
| france_excluding_idf | interpeak | free_flow | 2–5 | origin_residents_x_destination_jobs | 4 | 5.0 | 6.6 | very_sparse | 5.0 | 5.1 |
| france_excluding_idf | interpeak | interpeak_school_term_weekday | 40–80 | unweighted | 1 | 60.0 | 64.1 | dense | 51.5 | 52.9 |
| france_excluding_idf | interpeak | interpeak_school_term_weekday | 40–80 | unweighted | 2 | 57.0 | 58.3 | intermediate | 52.3 | 53.2 |
| france_excluding_idf | interpeak | interpeak_school_term_weekday | 40–80 | unweighted | 3 | 50.0 | 58.9 | sparse | 54.3 | 54.9 |
| france_excluding_idf | interpeak | interpeak_school_term_weekday | 40–80 | unweighted | 4 | 50.0 | 52.7 | very_sparse | 55.3 | 55.7 |
| france_excluding_idf | interpeak | interpeak_school_term_weekday | 40–80 | origin_residents_x_destination_jobs | 1 | 60.0 | 64.1 | dense | 51.8 | 52.9 |
| france_excluding_idf | interpeak | interpeak_school_term_weekday | 40–80 | origin_residents_x_destination_jobs | 2 | 57.0 | 58.3 | intermediate | 53.0 | 53.0 |
| france_excluding_idf | interpeak | interpeak_school_term_weekday | 40–80 | origin_residents_x_destination_jobs | 3 | 50.0 | 58.9 | sparse | 54.5 | 55.4 |
| france_excluding_idf | interpeak | interpeak_school_term_weekday | 40–80 | origin_residents_x_destination_jobs | 4 | 50.0 | 52.7 | very_sparse | 58.8 | 59.6 |
| france_excluding_idf | interpeak | free_flow | 40–80 | unweighted | 1 | 60.0 | 64.1 | dense | 48.3 | 50.0 |
| france_excluding_idf | interpeak | free_flow | 40–80 | unweighted | 2 | 57.0 | 58.3 | intermediate | 49.3 | 50.3 |
| france_excluding_idf | interpeak | free_flow | 40–80 | unweighted | 3 | 50.0 | 58.9 | sparse | 51.7 | 52.4 |
| france_excluding_idf | interpeak | free_flow | 40–80 | unweighted | 4 | 50.0 | 52.7 | very_sparse | 53.5 | 54.0 |
| france_excluding_idf | interpeak | free_flow | 40–80 | origin_residents_x_destination_jobs | 1 | 60.0 | 64.1 | dense | 48.3 | 49.9 |
| france_excluding_idf | interpeak | free_flow | 40–80 | origin_residents_x_destination_jobs | 2 | 57.0 | 58.3 | intermediate | 49.5 | 50.1 |
| france_excluding_idf | interpeak | free_flow | 40–80 | origin_residents_x_destination_jobs | 3 | 50.0 | 58.9 | sparse | 51.5 | 52.6 |
| france_excluding_idf | interpeak | free_flow | 40–80 | origin_residents_x_destination_jobs | 4 | 50.0 | 52.7 | very_sparse | 56.7 | 57.5 |
| france_excluding_idf | interpeak | interpeak_school_term_weekday | 5–10 | unweighted | 1 | 15.0 | 17.6 | dense | 18.7 | 19.5 |
| france_excluding_idf | interpeak | interpeak_school_term_weekday | 5–10 | unweighted | 2 | 15.0 | 14.6 | intermediate | 12.5 | 13.1 |
| france_excluding_idf | interpeak | interpeak_school_term_weekday | 5–10 | unweighted | 3 | 10.0 | 12.9 | sparse | 9.5 | 9.7 |
| france_excluding_idf | interpeak | interpeak_school_term_weekday | 5–10 | unweighted | 4 | 10.0 | 10.7 | very_sparse | 8.7 | 8.6 |
| france_excluding_idf | interpeak | interpeak_school_term_weekday | 5–10 | origin_residents_x_destination_jobs | 1 | 15.0 | 17.6 | dense | 23.5 | 23.6 |
| france_excluding_idf | interpeak | interpeak_school_term_weekday | 5–10 | origin_residents_x_destination_jobs | 2 | 15.0 | 14.6 | intermediate | 17.7 | 17.6 |
| france_excluding_idf | interpeak | interpeak_school_term_weekday | 5–10 | origin_residents_x_destination_jobs | 3 | 10.0 | 12.9 | sparse | 11.7 | 12.1 |
| france_excluding_idf | interpeak | interpeak_school_term_weekday | 5–10 | origin_residents_x_destination_jobs | 4 | 10.0 | 10.7 | very_sparse | 9.8 | 9.8 |
| france_excluding_idf | interpeak | free_flow | 5–10 | unweighted | 1 | 15.0 | 17.6 | dense | 18.3 | 19.2 |
| france_excluding_idf | interpeak | free_flow | 5–10 | unweighted | 2 | 15.0 | 14.6 | intermediate | 12.5 | 13.0 |
| france_excluding_idf | interpeak | free_flow | 5–10 | unweighted | 3 | 10.0 | 12.9 | sparse | 9.5 | 9.6 |
| france_excluding_idf | interpeak | free_flow | 5–10 | unweighted | 4 | 10.0 | 10.7 | very_sparse | 8.7 | 8.6 |
| france_excluding_idf | interpeak | free_flow | 5–10 | origin_residents_x_destination_jobs | 1 | 15.0 | 17.6 | dense | 23.3 | 23.4 |
| france_excluding_idf | interpeak | free_flow | 5–10 | origin_residents_x_destination_jobs | 2 | 15.0 | 14.6 | intermediate | 17.5 | 17.3 |
| france_excluding_idf | interpeak | free_flow | 5–10 | origin_residents_x_destination_jobs | 3 | 10.0 | 12.9 | sparse | 11.5 | 12.0 |
| france_excluding_idf | interpeak | free_flow | 5–10 | origin_residents_x_destination_jobs | 4 | 10.0 | 10.7 | very_sparse | 9.8 | 9.8 |
| france_excluding_idf | other | — | 10–20 | — | 1 | 20.0 | 22.4 | dense | — | — |
| france_excluding_idf | other | — | 10–20 | — | 2 | 15.0 | 18.0 | intermediate | — | — |
| france_excluding_idf | other | — | 10–20 | — | 3 | 15.0 | 18.3 | sparse | — | — |
| france_excluding_idf | other | — | 10–20 | — | 4 | 15.0 | 15.0 | very_sparse | — | — |
| france_excluding_idf | other | — | 1–2 | — | 1 | 5.0 | 7.6 | dense | — | — |
| france_excluding_idf | other | — | 1–2 | — | 2 | 5.0 | 6.4 | intermediate | — | — |
| france_excluding_idf | other | — | 1–2 | — | 3 | 5.0 | 5.6 | sparse | — | — |
| france_excluding_idf | other | — | 1–2 | — | 4 | 5.0 | 6.5 | very_sparse | — | — |
| france_excluding_idf | other | — | 20–40 | — | 1 | 30.0 | 32.0 | dense | — | — |
| france_excluding_idf | other | — | 20–40 | — | 2 | 30.0 | 32.0 | intermediate | — | — |
| france_excluding_idf | other | — | 20–40 | — | 3 | 30.0 | 30.9 | sparse | — | — |
| france_excluding_idf | other | — | 20–40 | — | 4 | 30.0 | 30.9 | very_sparse | — | — |
| france_excluding_idf | other | — | 2–5 | — | 1 | 10.0 | 11.8 | dense | — | — |
| france_excluding_idf | other | — | 2–5 | — | 2 | 10.0 | 8.4 | intermediate | — | — |
| france_excluding_idf | other | — | 2–5 | — | 3 | 5.0 | 6.8 | sparse | — | — |
| france_excluding_idf | other | — | 2–5 | — | 4 | 5.0 | 5.7 | very_sparse | — | — |
| france_excluding_idf | other | — | 40–80 | — | 1 | 45.0 | 48.7 | dense | — | — |
| france_excluding_idf | other | — | 40–80 | — | 2 | 46.0 | 51.5 | intermediate | — | — |
| france_excluding_idf | other | — | 40–80 | — | 3 | 50.0 | 54.4 | sparse | — | — |
| france_excluding_idf | other | — | 40–80 | — | 4 | 45.0 | 66.9 | very_sparse | — | — |
| france_excluding_idf | other | — | 5–10 | — | 1 | 15.0 | 17.8 | dense | — | — |
| france_excluding_idf | other | — | 5–10 | — | 2 | 15.0 | 13.6 | intermediate | — | — |
| france_excluding_idf | other | — | 5–10 | — | 3 | 10.0 | 12.3 | sparse | — | — |
| france_excluding_idf | other | — | 5–10 | — | 4 | 15.0 | 13.4 | very_sparse | — | — |
| france_excluding_idf | pm | pm_school_term_weekday | 10–20 | unweighted | 1 | 30.0 | 31.3 | dense | 26.8 | 27.2 |
| france_excluding_idf | pm | pm_school_term_weekday | 10–20 | unweighted | 2 | 20.0 | 22.9 | intermediate | 21.2 | 22.1 |
| france_excluding_idf | pm | pm_school_term_weekday | 10–20 | unweighted | 3 | 20.0 | 20.0 | sparse | 17.3 | 17.5 |
| france_excluding_idf | pm | pm_school_term_weekday | 10–20 | unweighted | 4 | 15.0 | 18.7 | very_sparse | 16.0 | 16.0 |
| france_excluding_idf | pm | pm_school_term_weekday | 10–20 | unweighted | unknown | 20.0 | 20.0 | — | — | — |
| france_excluding_idf | pm | pm_school_term_weekday | 10–20 | origin_residents_x_destination_jobs | 1 | 30.0 | 31.3 | dense | 31.3 | 31.1 |
| france_excluding_idf | pm | pm_school_term_weekday | 10–20 | origin_residents_x_destination_jobs | 2 | 20.0 | 22.9 | intermediate | 30.8 | 30.7 |
| france_excluding_idf | pm | pm_school_term_weekday | 10–20 | origin_residents_x_destination_jobs | 3 | 20.0 | 20.0 | sparse | 24.7 | 25.3 |
| france_excluding_idf | pm | pm_school_term_weekday | 10–20 | origin_residents_x_destination_jobs | 4 | 15.0 | 18.7 | very_sparse | 17.8 | 18.3 |
| france_excluding_idf | pm | pm_school_term_weekday | 10–20 | origin_residents_x_destination_jobs | unknown | 20.0 | 20.0 | — | — | — |
| france_excluding_idf | pm | pm_school_term_weekday | 1–2 | unweighted | 1 | 5.0 | 6.3 | dense | 10.2 | 10.1 |
| france_excluding_idf | pm | pm_school_term_weekday | 1–2 | unweighted | 2 | 5.0 | 6.2 | intermediate | 5.3 | 5.3 |
| france_excluding_idf | pm | pm_school_term_weekday | 1–2 | unweighted | 3 | 5.0 | 5.1 | sparse | 3.3 | 3.4 |
| france_excluding_idf | pm | pm_school_term_weekday | 1–2 | unweighted | 4 | 5.0 | 6.7 | very_sparse | 2.7 | 2.7 |
| france_excluding_idf | pm | pm_school_term_weekday | 1–2 | origin_residents_x_destination_jobs | 1 | 5.0 | 6.3 | dense | 11.2 | 11.2 |
| france_excluding_idf | pm | pm_school_term_weekday | 1–2 | origin_residents_x_destination_jobs | 2 | 5.0 | 6.2 | intermediate | 5.8 | 6.0 |
| france_excluding_idf | pm | pm_school_term_weekday | 1–2 | origin_residents_x_destination_jobs | 3 | 5.0 | 5.1 | sparse | 4.0 | 4.1 |
| france_excluding_idf | pm | pm_school_term_weekday | 1–2 | origin_residents_x_destination_jobs | 4 | 5.0 | 6.7 | very_sparse | 3.0 | 3.1 |
| france_excluding_idf | pm | pm_school_term_weekday | 20–40 | unweighted | 1 | 35.0 | 39.6 | dense | 39.7 | 39.5 |
| france_excluding_idf | pm | pm_school_term_weekday | 20–40 | unweighted | 2 | 30.0 | 35.4 | intermediate | 36.8 | 36.7 |
| france_excluding_idf | pm | pm_school_term_weekday | 20–40 | unweighted | 3 | 30.0 | 32.1 | sparse | 32.7 | 32.9 |
| france_excluding_idf | pm | pm_school_term_weekday | 20–40 | unweighted | 4 | 30.0 | 31.1 | very_sparse | 30.7 | 30.6 |
| france_excluding_idf | pm | pm_school_term_weekday | 20–40 | origin_residents_x_destination_jobs | 1 | 35.0 | 39.6 | dense | 39.3 | 39.9 |
| france_excluding_idf | pm | pm_school_term_weekday | 20–40 | origin_residents_x_destination_jobs | 2 | 30.0 | 35.4 | intermediate | 41.3 | 41.5 |
| france_excluding_idf | pm | pm_school_term_weekday | 20–40 | origin_residents_x_destination_jobs | 3 | 30.0 | 32.1 | sparse | 42.8 | 42.3 |
| france_excluding_idf | pm | pm_school_term_weekday | 20–40 | origin_residents_x_destination_jobs | 4 | 30.0 | 31.1 | very_sparse | 38.8 | 39.3 |
| france_excluding_idf | pm | pm_school_term_weekday | 2–5 | unweighted | 1 | 10.0 | 12.4 | dense | 14.2 | 14.2 |
| france_excluding_idf | pm | pm_school_term_weekday | 2–5 | unweighted | 2 | 10.0 | 9.3 | intermediate | 8.0 | 8.3 |
| france_excluding_idf | pm | pm_school_term_weekday | 2–5 | unweighted | 3 | 5.0 | 6.9 | sparse | 5.5 | 5.6 |
| france_excluding_idf | pm | pm_school_term_weekday | 2–5 | unweighted | 4 | 5.0 | 7.3 | very_sparse | 4.8 | 4.8 |
| france_excluding_idf | pm | pm_school_term_weekday | 2–5 | origin_residents_x_destination_jobs | 1 | 10.0 | 12.4 | dense | 16.2 | 16.2 |
| france_excluding_idf | pm | pm_school_term_weekday | 2–5 | origin_residents_x_destination_jobs | 2 | 10.0 | 9.3 | intermediate | 10.0 | 10.5 |
| france_excluding_idf | pm | pm_school_term_weekday | 2–5 | origin_residents_x_destination_jobs | 3 | 5.0 | 6.9 | sparse | 6.5 | 6.6 |
| france_excluding_idf | pm | pm_school_term_weekday | 2–5 | origin_residents_x_destination_jobs | 4 | 5.0 | 7.3 | very_sparse | 5.0 | 5.1 |
| france_excluding_idf | pm | pm_school_term_weekday | 40–80 | unweighted | 1 | 60.0 | 62.9 | dense | 61.7 | 62.2 |
| france_excluding_idf | pm | pm_school_term_weekday | 40–80 | unweighted | 2 | 55.0 | 56.9 | intermediate | 61.3 | 61.5 |
| france_excluding_idf | pm | pm_school_term_weekday | 40–80 | unweighted | 3 | 55.0 | 55.9 | sparse | 61.0 | 61.1 |
| france_excluding_idf | pm | pm_school_term_weekday | 40–80 | unweighted | 4 | 60.0 | 62.3 | very_sparse | 59.8 | 60.1 |
| france_excluding_idf | pm | pm_school_term_weekday | 40–80 | origin_residents_x_destination_jobs | 1 | 60.0 | 62.9 | dense | 62.0 | 62.5 |
| france_excluding_idf | pm | pm_school_term_weekday | 40–80 | origin_residents_x_destination_jobs | 2 | 55.0 | 56.9 | intermediate | 63.3 | 63.3 |
| france_excluding_idf | pm | pm_school_term_weekday | 40–80 | origin_residents_x_destination_jobs | 3 | 55.0 | 55.9 | sparse | 64.0 | 64.3 |
| france_excluding_idf | pm | pm_school_term_weekday | 40–80 | origin_residents_x_destination_jobs | 4 | 60.0 | 62.3 | very_sparse | 67.7 | 67.3 |
| france_excluding_idf | pm | pm_school_term_weekday | 5–10 | unweighted | 1 | 15.0 | 20.0 | dense | 19.8 | 20.4 |
| france_excluding_idf | pm | pm_school_term_weekday | 5–10 | unweighted | 2 | 15.0 | 14.5 | intermediate | 12.7 | 13.4 |
| france_excluding_idf | pm | pm_school_term_weekday | 5–10 | unweighted | 3 | 10.0 | 12.5 | sparse | 9.7 | 9.7 |
| france_excluding_idf | pm | pm_school_term_weekday | 5–10 | unweighted | 4 | 10.0 | 10.9 | very_sparse | 8.7 | 8.6 |
| france_excluding_idf | pm | pm_school_term_weekday | 5–10 | origin_residents_x_destination_jobs | 1 | 15.0 | 20.0 | dense | 24.0 | 24.2 |
| france_excluding_idf | pm | pm_school_term_weekday | 5–10 | origin_residents_x_destination_jobs | 2 | 15.0 | 14.5 | intermediate | 18.7 | 18.4 |
| france_excluding_idf | pm | pm_school_term_weekday | 5–10 | origin_residents_x_destination_jobs | 3 | 10.0 | 12.5 | sparse | 11.7 | 12.1 |
| france_excluding_idf | pm | pm_school_term_weekday | 5–10 | origin_residents_x_destination_jobs | 4 | 10.0 | 10.9 | very_sparse | 9.8 | 9.8 |
| nouvelle_aquitaine | am | am_school_term_weekday | 10–20 | unweighted | 1 | 25.0 | 29.8 | dense | 25.8 | 26.2 |
| nouvelle_aquitaine | am | am_school_term_weekday | 10–20 | unweighted | 2 | 20.0 | 22.2 | intermediate | 20.8 | 21.8 |
| nouvelle_aquitaine | am | am_school_term_weekday | 10–20 | unweighted | 3 | 15.0 | 19.7 | sparse | 17.3 | 17.5 |
| nouvelle_aquitaine | am | am_school_term_weekday | 10–20 | unweighted | 4 | 14.0 | 13.0 | very_sparse | 16.0 | 16.0 |
| nouvelle_aquitaine | am | am_school_term_weekday | 10–20 | origin_residents_x_destination_jobs | 1 | 25.0 | 29.8 | dense | 30.3 | 30.2 |
| nouvelle_aquitaine | am | am_school_term_weekday | 10–20 | origin_residents_x_destination_jobs | 2 | 20.0 | 22.2 | intermediate | 30.7 | 30.5 |
| nouvelle_aquitaine | am | am_school_term_weekday | 10–20 | origin_residents_x_destination_jobs | 3 | 15.0 | 19.7 | sparse | 25.0 | 25.6 |
| nouvelle_aquitaine | am | am_school_term_weekday | 10–20 | origin_residents_x_destination_jobs | 4 | 14.0 | 13.0 | very_sparse | 17.8 | 18.4 |
| nouvelle_aquitaine | am | am_school_term_weekday | 1–2 | unweighted | 1 | 5.0 | 7.1 | dense | 10.2 | 10.1 |
| nouvelle_aquitaine | am | am_school_term_weekday | 1–2 | unweighted | 2 | 5.0 | 4.7 | intermediate | 5.3 | 5.3 |
| nouvelle_aquitaine | am | am_school_term_weekday | 1–2 | unweighted | 3 | 5.0 | 4.9 | sparse | 3.3 | 3.4 |
| nouvelle_aquitaine | am | am_school_term_weekday | 1–2 | unweighted | 4 | — | — | very_sparse | 2.7 | 2.7 |
| nouvelle_aquitaine | am | am_school_term_weekday | 1–2 | origin_residents_x_destination_jobs | 1 | 5.0 | 7.1 | dense | 11.2 | 11.2 |
| nouvelle_aquitaine | am | am_school_term_weekday | 1–2 | origin_residents_x_destination_jobs | 2 | 5.0 | 4.7 | intermediate | 5.8 | 6.0 |
| nouvelle_aquitaine | am | am_school_term_weekday | 1–2 | origin_residents_x_destination_jobs | 3 | 5.0 | 4.9 | sparse | 4.0 | 4.1 |
| nouvelle_aquitaine | am | am_school_term_weekday | 1–2 | origin_residents_x_destination_jobs | 4 | — | — | very_sparse | 3.0 | 3.1 |
| nouvelle_aquitaine | am | am_school_term_weekday | 20–40 | unweighted | 1 | 30.0 | 33.9 | dense | 37.2 | 37.1 |
| nouvelle_aquitaine | am | am_school_term_weekday | 20–40 | unweighted | 2 | 30.0 | 29.8 | intermediate | 35.8 | 35.7 |
| nouvelle_aquitaine | am | am_school_term_weekday | 20–40 | unweighted | 3 | 30.0 | 34.9 | sparse | 32.5 | 32.8 |
| nouvelle_aquitaine | am | am_school_term_weekday | 20–40 | unweighted | 4 | 18.0 | 25.8 | very_sparse | 30.5 | 30.7 |
| nouvelle_aquitaine | am | am_school_term_weekday | 20–40 | origin_residents_x_destination_jobs | 1 | 30.0 | 33.9 | dense | 37.3 | 37.7 |
| nouvelle_aquitaine | am | am_school_term_weekday | 20–40 | origin_residents_x_destination_jobs | 2 | 30.0 | 29.8 | intermediate | 40.5 | 40.8 |
| nouvelle_aquitaine | am | am_school_term_weekday | 20–40 | origin_residents_x_destination_jobs | 3 | 30.0 | 34.9 | sparse | 43.0 | 42.4 |
| nouvelle_aquitaine | am | am_school_term_weekday | 20–40 | origin_residents_x_destination_jobs | 4 | 18.0 | 25.8 | very_sparse | 39.5 | 39.8 |
| nouvelle_aquitaine | am | am_school_term_weekday | 2–5 | unweighted | 1 | 10.0 | 11.8 | dense | 14.2 | 14.2 |
| nouvelle_aquitaine | am | am_school_term_weekday | 2–5 | unweighted | 2 | 10.0 | 9.8 | intermediate | 8.0 | 8.3 |
| nouvelle_aquitaine | am | am_school_term_weekday | 2–5 | unweighted | 3 | 5.0 | 7.7 | sparse | 5.5 | 5.6 |
| nouvelle_aquitaine | am | am_school_term_weekday | 2–5 | unweighted | 4 | 5.0 | 6.7 | very_sparse | 4.8 | 4.8 |
| nouvelle_aquitaine | am | am_school_term_weekday | 2–5 | origin_residents_x_destination_jobs | 1 | 10.0 | 11.8 | dense | 16.0 | 16.2 |
| nouvelle_aquitaine | am | am_school_term_weekday | 2–5 | origin_residents_x_destination_jobs | 2 | 10.0 | 9.8 | intermediate | 10.0 | 10.5 |
| nouvelle_aquitaine | am | am_school_term_weekday | 2–5 | origin_residents_x_destination_jobs | 3 | 5.0 | 7.7 | sparse | 6.5 | 6.6 |
| nouvelle_aquitaine | am | am_school_term_weekday | 2–5 | origin_residents_x_destination_jobs | 4 | 5.0 | 6.7 | very_sparse | 5.0 | 5.1 |
| nouvelle_aquitaine | am | am_school_term_weekday | 40–80 | unweighted | 1 | — | — | dense | 57.7 | 58.6 |
| nouvelle_aquitaine | am | am_school_term_weekday | 40–80 | unweighted | 2 | 60.0 | 54.4 | intermediate | 58.8 | 59.2 |
| nouvelle_aquitaine | am | am_school_term_weekday | 40–80 | unweighted | 3 | 90.0 | 87.1 | sparse | 60.2 | 60.3 |
| nouvelle_aquitaine | am | am_school_term_weekday | 40–80 | unweighted | 4 | 45.0 | 72.5 | very_sparse | 59.5 | 59.6 |
| nouvelle_aquitaine | am | am_school_term_weekday | 40–80 | origin_residents_x_destination_jobs | 1 | — | — | dense | 58.5 | 59.2 |
| nouvelle_aquitaine | am | am_school_term_weekday | 40–80 | origin_residents_x_destination_jobs | 2 | 60.0 | 54.4 | intermediate | 62.2 | 62.2 |
| nouvelle_aquitaine | am | am_school_term_weekday | 40–80 | origin_residents_x_destination_jobs | 3 | 90.0 | 87.1 | sparse | 63.8 | 64.0 |
| nouvelle_aquitaine | am | am_school_term_weekday | 40–80 | origin_residents_x_destination_jobs | 4 | 45.0 | 72.5 | very_sparse | 67.5 | 67.2 |
| nouvelle_aquitaine | am | am_school_term_weekday | 5–10 | unweighted | 1 | 20.0 | 24.7 | dense | 19.7 | 20.3 |
| nouvelle_aquitaine | am | am_school_term_weekday | 5–10 | unweighted | 2 | 15.0 | 14.6 | intermediate | 12.7 | 13.4 |
| nouvelle_aquitaine | am | am_school_term_weekday | 5–10 | unweighted | 3 | 10.0 | 12.3 | sparse | 9.7 | 9.7 |
| nouvelle_aquitaine | am | am_school_term_weekday | 5–10 | unweighted | 4 | 10.0 | 8.9 | very_sparse | 8.7 | 8.6 |
| nouvelle_aquitaine | am | am_school_term_weekday | 5–10 | origin_residents_x_destination_jobs | 1 | 20.0 | 24.7 | dense | 23.8 | 24.1 |
| nouvelle_aquitaine | am | am_school_term_weekday | 5–10 | origin_residents_x_destination_jobs | 2 | 15.0 | 14.6 | intermediate | 18.7 | 18.4 |
| nouvelle_aquitaine | am | am_school_term_weekday | 5–10 | origin_residents_x_destination_jobs | 3 | 10.0 | 12.3 | sparse | 11.7 | 12.1 |
| nouvelle_aquitaine | am | am_school_term_weekday | 5–10 | origin_residents_x_destination_jobs | 4 | 10.0 | 8.9 | very_sparse | 9.8 | 9.8 |
| nouvelle_aquitaine | interpeak | interpeak_school_term_weekday | 10–20 | unweighted | 1 | 25.0 | 26.4 | dense | 23.7 | 24.0 |
| nouvelle_aquitaine | interpeak | interpeak_school_term_weekday | 10–20 | unweighted | 2 | 20.0 | 23.2 | intermediate | 20.2 | 20.7 |
| nouvelle_aquitaine | interpeak | interpeak_school_term_weekday | 10–20 | unweighted | 3 | 20.0 | 19.3 | sparse | 17.2 | 17.3 |
| nouvelle_aquitaine | interpeak | interpeak_school_term_weekday | 10–20 | unweighted | 4 | 15.0 | 17.8 | very_sparse | 16.0 | 16.0 |
| nouvelle_aquitaine | interpeak | interpeak_school_term_weekday | 10–20 | origin_residents_x_destination_jobs | 1 | 25.0 | 26.4 | dense | 26.8 | 27.1 |
| nouvelle_aquitaine | interpeak | interpeak_school_term_weekday | 10–20 | origin_residents_x_destination_jobs | 2 | 20.0 | 23.2 | intermediate | 27.2 | 27.6 |
| nouvelle_aquitaine | interpeak | interpeak_school_term_weekday | 10–20 | origin_residents_x_destination_jobs | 3 | 20.0 | 19.3 | sparse | 23.0 | 23.6 |
| nouvelle_aquitaine | interpeak | interpeak_school_term_weekday | 10–20 | origin_residents_x_destination_jobs | 4 | 15.0 | 17.8 | very_sparse | 17.7 | 18.2 |
| nouvelle_aquitaine | interpeak | free_flow | 10–20 | unweighted | 1 | 25.0 | 26.4 | dense | 22.7 | 23.1 |
| nouvelle_aquitaine | interpeak | free_flow | 10–20 | unweighted | 2 | 20.0 | 23.2 | intermediate | 19.8 | 20.2 |
| nouvelle_aquitaine | interpeak | free_flow | 10–20 | unweighted | 3 | 20.0 | 19.3 | sparse | 17.2 | 17.2 |
| nouvelle_aquitaine | interpeak | free_flow | 10–20 | unweighted | 4 | 15.0 | 17.8 | very_sparse | 16.0 | 16.0 |
| nouvelle_aquitaine | interpeak | free_flow | 10–20 | origin_residents_x_destination_jobs | 1 | 25.0 | 26.4 | dense | 25.5 | 26.0 |
| nouvelle_aquitaine | interpeak | free_flow | 10–20 | origin_residents_x_destination_jobs | 2 | 20.0 | 23.2 | intermediate | 26.2 | 26.8 |
| nouvelle_aquitaine | interpeak | free_flow | 10–20 | origin_residents_x_destination_jobs | 3 | 20.0 | 19.3 | sparse | 22.3 | 23.0 |
| nouvelle_aquitaine | interpeak | free_flow | 10–20 | origin_residents_x_destination_jobs | 4 | 15.0 | 17.8 | very_sparse | 17.7 | 18.2 |
| nouvelle_aquitaine | interpeak | interpeak_school_term_weekday | 1–2 | unweighted | 1 | 3.0 | 6.8 | dense | 10.2 | 10.1 |
| nouvelle_aquitaine | interpeak | interpeak_school_term_weekday | 1–2 | unweighted | 2 | 5.0 | 5.7 | intermediate | 5.3 | 5.3 |
| nouvelle_aquitaine | interpeak | interpeak_school_term_weekday | 1–2 | unweighted | 3 | 5.0 | 5.6 | sparse | 3.3 | 3.4 |
| nouvelle_aquitaine | interpeak | interpeak_school_term_weekday | 1–2 | unweighted | 4 | 5.0 | 5.0 | very_sparse | 2.7 | 2.7 |
| nouvelle_aquitaine | interpeak | interpeak_school_term_weekday | 1–2 | origin_residents_x_destination_jobs | 1 | 3.0 | 6.8 | dense | 11.2 | 11.2 |
| nouvelle_aquitaine | interpeak | interpeak_school_term_weekday | 1–2 | origin_residents_x_destination_jobs | 2 | 5.0 | 5.7 | intermediate | 5.8 | 6.0 |
| nouvelle_aquitaine | interpeak | interpeak_school_term_weekday | 1–2 | origin_residents_x_destination_jobs | 3 | 5.0 | 5.6 | sparse | 4.0 | 4.1 |
| nouvelle_aquitaine | interpeak | interpeak_school_term_weekday | 1–2 | origin_residents_x_destination_jobs | 4 | 5.0 | 5.0 | very_sparse | 3.0 | 3.1 |
| nouvelle_aquitaine | interpeak | free_flow | 1–2 | unweighted | 1 | 3.0 | 6.8 | dense | 10.2 | 10.1 |
| nouvelle_aquitaine | interpeak | free_flow | 1–2 | unweighted | 2 | 5.0 | 5.7 | intermediate | 5.3 | 5.3 |
| nouvelle_aquitaine | interpeak | free_flow | 1–2 | unweighted | 3 | 5.0 | 5.6 | sparse | 3.3 | 3.4 |
| nouvelle_aquitaine | interpeak | free_flow | 1–2 | unweighted | 4 | 5.0 | 5.0 | very_sparse | 2.7 | 2.7 |
| nouvelle_aquitaine | interpeak | free_flow | 1–2 | origin_residents_x_destination_jobs | 1 | 3.0 | 6.8 | dense | 11.2 | 11.2 |
| nouvelle_aquitaine | interpeak | free_flow | 1–2 | origin_residents_x_destination_jobs | 2 | 5.0 | 5.7 | intermediate | 5.8 | 6.0 |
| nouvelle_aquitaine | interpeak | free_flow | 1–2 | origin_residents_x_destination_jobs | 3 | 5.0 | 5.6 | sparse | 4.0 | 4.1 |
| nouvelle_aquitaine | interpeak | free_flow | 1–2 | origin_residents_x_destination_jobs | 4 | 5.0 | 5.0 | very_sparse | 3.0 | 3.1 |
| nouvelle_aquitaine | interpeak | interpeak_school_term_weekday | 20–40 | unweighted | 1 | 30.0 | 34.0 | dense | 33.5 | 33.8 |
| nouvelle_aquitaine | interpeak | interpeak_school_term_weekday | 20–40 | unweighted | 2 | 30.0 | 36.7 | intermediate | 33.0 | 32.9 |
| nouvelle_aquitaine | interpeak | interpeak_school_term_weekday | 20–40 | unweighted | 3 | 30.0 | 31.5 | sparse | 31.3 | 31.5 |
| nouvelle_aquitaine | interpeak | interpeak_school_term_weekday | 20–40 | unweighted | 4 | 25.0 | 26.8 | very_sparse | 30.2 | 30.2 |
| nouvelle_aquitaine | interpeak | interpeak_school_term_weekday | 20–40 | origin_residents_x_destination_jobs | 1 | 30.0 | 34.0 | dense | 33.0 | 33.5 |
| nouvelle_aquitaine | interpeak | interpeak_school_term_weekday | 20–40 | origin_residents_x_destination_jobs | 2 | 30.0 | 36.7 | intermediate | 35.2 | 35.5 |
| nouvelle_aquitaine | interpeak | interpeak_school_term_weekday | 20–40 | origin_residents_x_destination_jobs | 3 | 30.0 | 31.5 | sparse | 37.5 | 37.6 |
| nouvelle_aquitaine | interpeak | interpeak_school_term_weekday | 20–40 | origin_residents_x_destination_jobs | 4 | 25.0 | 26.8 | very_sparse | 36.5 | 36.6 |
| nouvelle_aquitaine | interpeak | free_flow | 20–40 | unweighted | 1 | 30.0 | 34.0 | dense | 31.5 | 31.9 |
| nouvelle_aquitaine | interpeak | free_flow | 20–40 | unweighted | 2 | 30.0 | 36.7 | intermediate | 31.3 | 31.4 |
| nouvelle_aquitaine | interpeak | free_flow | 20–40 | unweighted | 3 | 30.0 | 31.5 | sparse | 30.8 | 30.9 |
| nouvelle_aquitaine | interpeak | free_flow | 20–40 | unweighted | 4 | 25.0 | 26.8 | very_sparse | 30.0 | 30.1 |
| nouvelle_aquitaine | interpeak | free_flow | 20–40 | origin_residents_x_destination_jobs | 1 | 30.0 | 34.0 | dense | 31.3 | 31.8 |
| nouvelle_aquitaine | interpeak | free_flow | 20–40 | origin_residents_x_destination_jobs | 2 | 30.0 | 36.7 | intermediate | 33.2 | 33.6 |
| nouvelle_aquitaine | interpeak | free_flow | 20–40 | origin_residents_x_destination_jobs | 3 | 30.0 | 31.5 | sparse | 35.8 | 36.0 |
| nouvelle_aquitaine | interpeak | free_flow | 20–40 | origin_residents_x_destination_jobs | 4 | 25.0 | 26.8 | very_sparse | 35.8 | 36.0 |
| nouvelle_aquitaine | interpeak | interpeak_school_term_weekday | 2–5 | unweighted | 1 | 10.0 | 10.7 | dense | 14.0 | 14.1 |
| nouvelle_aquitaine | interpeak | interpeak_school_term_weekday | 2–5 | unweighted | 2 | 10.0 | 10.3 | intermediate | 8.0 | 8.2 |
| nouvelle_aquitaine | interpeak | interpeak_school_term_weekday | 2–5 | unweighted | 3 | 5.0 | 7.6 | sparse | 5.5 | 5.6 |
| nouvelle_aquitaine | interpeak | interpeak_school_term_weekday | 2–5 | unweighted | 4 | 10.0 | 8.0 | very_sparse | 4.8 | 4.8 |
| nouvelle_aquitaine | interpeak | interpeak_school_term_weekday | 2–5 | origin_residents_x_destination_jobs | 1 | 10.0 | 10.7 | dense | 16.0 | 16.2 |
| nouvelle_aquitaine | interpeak | interpeak_school_term_weekday | 2–5 | origin_residents_x_destination_jobs | 2 | 10.0 | 10.3 | intermediate | 10.0 | 10.5 |
| nouvelle_aquitaine | interpeak | interpeak_school_term_weekday | 2–5 | origin_residents_x_destination_jobs | 3 | 5.0 | 7.6 | sparse | 6.5 | 6.6 |
| nouvelle_aquitaine | interpeak | interpeak_school_term_weekday | 2–5 | origin_residents_x_destination_jobs | 4 | 10.0 | 8.0 | very_sparse | 5.0 | 5.1 |
| nouvelle_aquitaine | interpeak | free_flow | 2–5 | unweighted | 1 | 10.0 | 10.7 | dense | 14.0 | 14.1 |
| nouvelle_aquitaine | interpeak | free_flow | 2–5 | unweighted | 2 | 10.0 | 10.3 | intermediate | 8.0 | 8.2 |
| nouvelle_aquitaine | interpeak | free_flow | 2–5 | unweighted | 3 | 5.0 | 7.6 | sparse | 5.5 | 5.6 |
| nouvelle_aquitaine | interpeak | free_flow | 2–5 | unweighted | 4 | 10.0 | 8.0 | very_sparse | 4.8 | 4.8 |
| nouvelle_aquitaine | interpeak | free_flow | 2–5 | origin_residents_x_destination_jobs | 1 | 10.0 | 10.7 | dense | 16.0 | 16.2 |
| nouvelle_aquitaine | interpeak | free_flow | 2–5 | origin_residents_x_destination_jobs | 2 | 10.0 | 10.3 | intermediate | 10.0 | 10.5 |
| nouvelle_aquitaine | interpeak | free_flow | 2–5 | origin_residents_x_destination_jobs | 3 | 5.0 | 7.6 | sparse | 6.5 | 6.6 |
| nouvelle_aquitaine | interpeak | free_flow | 2–5 | origin_residents_x_destination_jobs | 4 | 10.0 | 8.0 | very_sparse | 5.0 | 5.1 |
| nouvelle_aquitaine | interpeak | interpeak_school_term_weekday | 40–80 | unweighted | 1 | 60.0 | 76.1 | dense | 51.5 | 52.9 |
| nouvelle_aquitaine | interpeak | interpeak_school_term_weekday | 40–80 | unweighted | 2 | 60.0 | 58.6 | intermediate | 52.3 | 53.2 |
| nouvelle_aquitaine | interpeak | interpeak_school_term_weekday | 40–80 | unweighted | 3 | 60.0 | 60.2 | sparse | 54.3 | 54.9 |
| nouvelle_aquitaine | interpeak | interpeak_school_term_weekday | 40–80 | unweighted | 4 | 45.0 | 51.4 | very_sparse | 55.3 | 55.7 |
| nouvelle_aquitaine | interpeak | interpeak_school_term_weekday | 40–80 | origin_residents_x_destination_jobs | 1 | 60.0 | 76.1 | dense | 51.8 | 52.9 |
| nouvelle_aquitaine | interpeak | interpeak_school_term_weekday | 40–80 | origin_residents_x_destination_jobs | 2 | 60.0 | 58.6 | intermediate | 53.0 | 53.0 |
| nouvelle_aquitaine | interpeak | interpeak_school_term_weekday | 40–80 | origin_residents_x_destination_jobs | 3 | 60.0 | 60.2 | sparse | 54.5 | 55.4 |
| nouvelle_aquitaine | interpeak | interpeak_school_term_weekday | 40–80 | origin_residents_x_destination_jobs | 4 | 45.0 | 51.4 | very_sparse | 58.8 | 59.6 |
| nouvelle_aquitaine | interpeak | free_flow | 40–80 | unweighted | 1 | 60.0 | 76.1 | dense | 48.3 | 50.0 |
| nouvelle_aquitaine | interpeak | free_flow | 40–80 | unweighted | 2 | 60.0 | 58.6 | intermediate | 49.3 | 50.3 |
| nouvelle_aquitaine | interpeak | free_flow | 40–80 | unweighted | 3 | 60.0 | 60.2 | sparse | 51.7 | 52.4 |
| nouvelle_aquitaine | interpeak | free_flow | 40–80 | unweighted | 4 | 45.0 | 51.4 | very_sparse | 53.5 | 54.0 |
| nouvelle_aquitaine | interpeak | free_flow | 40–80 | origin_residents_x_destination_jobs | 1 | 60.0 | 76.1 | dense | 48.3 | 49.9 |
| nouvelle_aquitaine | interpeak | free_flow | 40–80 | origin_residents_x_destination_jobs | 2 | 60.0 | 58.6 | intermediate | 49.5 | 50.1 |
| nouvelle_aquitaine | interpeak | free_flow | 40–80 | origin_residents_x_destination_jobs | 3 | 60.0 | 60.2 | sparse | 51.5 | 52.6 |
| nouvelle_aquitaine | interpeak | free_flow | 40–80 | origin_residents_x_destination_jobs | 4 | 45.0 | 51.4 | very_sparse | 56.7 | 57.5 |
| nouvelle_aquitaine | interpeak | interpeak_school_term_weekday | 5–10 | unweighted | 1 | 15.0 | 18.0 | dense | 18.7 | 19.5 |
| nouvelle_aquitaine | interpeak | interpeak_school_term_weekday | 5–10 | unweighted | 2 | 15.0 | 15.2 | intermediate | 12.5 | 13.1 |
| nouvelle_aquitaine | interpeak | interpeak_school_term_weekday | 5–10 | unweighted | 3 | 10.0 | 12.9 | sparse | 9.5 | 9.7 |
| nouvelle_aquitaine | interpeak | interpeak_school_term_weekday | 5–10 | unweighted | 4 | 10.0 | 9.5 | very_sparse | 8.7 | 8.6 |
| nouvelle_aquitaine | interpeak | interpeak_school_term_weekday | 5–10 | origin_residents_x_destination_jobs | 1 | 15.0 | 18.0 | dense | 23.5 | 23.6 |
| nouvelle_aquitaine | interpeak | interpeak_school_term_weekday | 5–10 | origin_residents_x_destination_jobs | 2 | 15.0 | 15.2 | intermediate | 17.7 | 17.6 |
| nouvelle_aquitaine | interpeak | interpeak_school_term_weekday | 5–10 | origin_residents_x_destination_jobs | 3 | 10.0 | 12.9 | sparse | 11.7 | 12.1 |
| nouvelle_aquitaine | interpeak | interpeak_school_term_weekday | 5–10 | origin_residents_x_destination_jobs | 4 | 10.0 | 9.5 | very_sparse | 9.8 | 9.8 |
| nouvelle_aquitaine | interpeak | free_flow | 5–10 | unweighted | 1 | 15.0 | 18.0 | dense | 18.3 | 19.2 |
| nouvelle_aquitaine | interpeak | free_flow | 5–10 | unweighted | 2 | 15.0 | 15.2 | intermediate | 12.5 | 13.0 |
| nouvelle_aquitaine | interpeak | free_flow | 5–10 | unweighted | 3 | 10.0 | 12.9 | sparse | 9.5 | 9.6 |
| nouvelle_aquitaine | interpeak | free_flow | 5–10 | unweighted | 4 | 10.0 | 9.5 | very_sparse | 8.7 | 8.6 |
| nouvelle_aquitaine | interpeak | free_flow | 5–10 | origin_residents_x_destination_jobs | 1 | 15.0 | 18.0 | dense | 23.3 | 23.4 |
| nouvelle_aquitaine | interpeak | free_flow | 5–10 | origin_residents_x_destination_jobs | 2 | 15.0 | 15.2 | intermediate | 17.5 | 17.3 |
| nouvelle_aquitaine | interpeak | free_flow | 5–10 | origin_residents_x_destination_jobs | 3 | 10.0 | 12.9 | sparse | 11.5 | 12.0 |
| nouvelle_aquitaine | interpeak | free_flow | 5–10 | origin_residents_x_destination_jobs | 4 | 10.0 | 9.5 | very_sparse | 9.8 | 9.8 |
| nouvelle_aquitaine | other | — | 10–20 | — | 1 | 20.0 | 24.7 | dense | — | — |
| nouvelle_aquitaine | other | — | 10–20 | — | 2 | 20.0 | 19.5 | intermediate | — | — |
| nouvelle_aquitaine | other | — | 10–20 | — | 3 | 15.0 | 17.5 | sparse | — | — |
| nouvelle_aquitaine | other | — | 10–20 | — | 4 | 15.0 | 13.9 | very_sparse | — | — |
| nouvelle_aquitaine | other | — | 1–2 | — | 1 | 5.0 | 4.9 | dense | — | — |
| nouvelle_aquitaine | other | — | 1–2 | — | 2 | 10.0 | 7.8 | intermediate | — | — |
| nouvelle_aquitaine | other | — | 1–2 | — | 3 | 5.0 | 6.0 | sparse | — | — |
| nouvelle_aquitaine | other | — | 1–2 | — | 4 | — | — | very_sparse | — | — |
| nouvelle_aquitaine | other | — | 20–40 | — | 1 | 30.0 | 33.1 | dense | — | — |
| nouvelle_aquitaine | other | — | 20–40 | — | 2 | 30.0 | 29.0 | intermediate | — | — |
| nouvelle_aquitaine | other | — | 20–40 | — | 3 | 30.0 | 29.5 | sparse | — | — |
| nouvelle_aquitaine | other | — | 20–40 | — | 4 | 30.0 | 30.0 | very_sparse | — | — |
| nouvelle_aquitaine | other | — | 2–5 | — | 1 | 10.0 | 13.4 | dense | — | — |
| nouvelle_aquitaine | other | — | 2–5 | — | 2 | 5.0 | 8.1 | intermediate | — | — |
| nouvelle_aquitaine | other | — | 2–5 | — | 3 | 10.0 | 7.9 | sparse | — | — |
| nouvelle_aquitaine | other | — | 2–5 | — | 4 | 5.0 | 5.0 | very_sparse | — | — |
| nouvelle_aquitaine | other | — | 40–80 | — | 1 | — | — | dense | — | — |
| nouvelle_aquitaine | other | — | 40–80 | — | 2 | 60.0 | 61.0 | intermediate | — | — |
| nouvelle_aquitaine | other | — | 40–80 | — | 3 | 45.0 | 55.3 | sparse | — | — |
| nouvelle_aquitaine | other | — | 40–80 | — | 4 | — | — | very_sparse | — | — |
| nouvelle_aquitaine | other | — | 5–10 | — | 1 | 15.0 | 15.1 | dense | — | — |
| nouvelle_aquitaine | other | — | 5–10 | — | 2 | 15.0 | 13.0 | intermediate | — | — |
| nouvelle_aquitaine | other | — | 5–10 | — | 3 | 10.0 | 12.1 | sparse | — | — |
| nouvelle_aquitaine | other | — | 5–10 | — | 4 | 15.0 | 15.0 | very_sparse | — | — |
| nouvelle_aquitaine | pm | pm_school_term_weekday | 10–20 | unweighted | 1 | 30.0 | 31.7 | dense | 26.8 | 27.2 |
| nouvelle_aquitaine | pm | pm_school_term_weekday | 10–20 | unweighted | 2 | 25.0 | 27.0 | intermediate | 21.2 | 22.1 |
| nouvelle_aquitaine | pm | pm_school_term_weekday | 10–20 | unweighted | 3 | 15.0 | 18.9 | sparse | 17.3 | 17.5 |
| nouvelle_aquitaine | pm | pm_school_term_weekday | 10–20 | unweighted | 4 | 15.0 | 16.6 | very_sparse | 16.0 | 16.0 |
| nouvelle_aquitaine | pm | pm_school_term_weekday | 10–20 | unweighted | unknown | 20.0 | 20.0 | — | — | — |
| nouvelle_aquitaine | pm | pm_school_term_weekday | 10–20 | origin_residents_x_destination_jobs | 1 | 30.0 | 31.7 | dense | 31.3 | 31.1 |
| nouvelle_aquitaine | pm | pm_school_term_weekday | 10–20 | origin_residents_x_destination_jobs | 2 | 25.0 | 27.0 | intermediate | 30.8 | 30.7 |
| nouvelle_aquitaine | pm | pm_school_term_weekday | 10–20 | origin_residents_x_destination_jobs | 3 | 15.0 | 18.9 | sparse | 24.7 | 25.3 |
| nouvelle_aquitaine | pm | pm_school_term_weekday | 10–20 | origin_residents_x_destination_jobs | 4 | 15.0 | 16.6 | very_sparse | 17.8 | 18.3 |
| nouvelle_aquitaine | pm | pm_school_term_weekday | 10–20 | origin_residents_x_destination_jobs | unknown | 20.0 | 20.0 | — | — | — |
| nouvelle_aquitaine | pm | pm_school_term_weekday | 1–2 | unweighted | 1 | 5.0 | 6.4 | dense | 10.2 | 10.1 |
| nouvelle_aquitaine | pm | pm_school_term_weekday | 1–2 | unweighted | 2 | 5.0 | 5.4 | intermediate | 5.3 | 5.3 |
| nouvelle_aquitaine | pm | pm_school_term_weekday | 1–2 | unweighted | 3 | 5.0 | 4.4 | sparse | 3.3 | 3.4 |
| nouvelle_aquitaine | pm | pm_school_term_weekday | 1–2 | unweighted | 4 | 5.0 | 8.6 | very_sparse | 2.7 | 2.7 |
| nouvelle_aquitaine | pm | pm_school_term_weekday | 1–2 | origin_residents_x_destination_jobs | 1 | 5.0 | 6.4 | dense | 11.2 | 11.2 |
| nouvelle_aquitaine | pm | pm_school_term_weekday | 1–2 | origin_residents_x_destination_jobs | 2 | 5.0 | 5.4 | intermediate | 5.8 | 6.0 |
| nouvelle_aquitaine | pm | pm_school_term_weekday | 1–2 | origin_residents_x_destination_jobs | 3 | 5.0 | 4.4 | sparse | 4.0 | 4.1 |
| nouvelle_aquitaine | pm | pm_school_term_weekday | 1–2 | origin_residents_x_destination_jobs | 4 | 5.0 | 8.6 | very_sparse | 3.0 | 3.1 |
| nouvelle_aquitaine | pm | pm_school_term_weekday | 20–40 | unweighted | 1 | 40.0 | 42.2 | dense | 39.7 | 39.5 |
| nouvelle_aquitaine | pm | pm_school_term_weekday | 20–40 | unweighted | 2 | 30.0 | 34.0 | intermediate | 36.8 | 36.7 |
| nouvelle_aquitaine | pm | pm_school_term_weekday | 20–40 | unweighted | 3 | 30.0 | 30.7 | sparse | 32.7 | 32.9 |
| nouvelle_aquitaine | pm | pm_school_term_weekday | 20–40 | unweighted | 4 | 30.0 | 31.3 | very_sparse | 30.7 | 30.6 |
| nouvelle_aquitaine | pm | pm_school_term_weekday | 20–40 | origin_residents_x_destination_jobs | 1 | 40.0 | 42.2 | dense | 39.3 | 39.9 |
| nouvelle_aquitaine | pm | pm_school_term_weekday | 20–40 | origin_residents_x_destination_jobs | 2 | 30.0 | 34.0 | intermediate | 41.3 | 41.5 |
| nouvelle_aquitaine | pm | pm_school_term_weekday | 20–40 | origin_residents_x_destination_jobs | 3 | 30.0 | 30.7 | sparse | 42.8 | 42.3 |
| nouvelle_aquitaine | pm | pm_school_term_weekday | 20–40 | origin_residents_x_destination_jobs | 4 | 30.0 | 31.3 | very_sparse | 38.8 | 39.3 |
| nouvelle_aquitaine | pm | pm_school_term_weekday | 2–5 | unweighted | 1 | 10.0 | 12.8 | dense | 14.2 | 14.2 |
| nouvelle_aquitaine | pm | pm_school_term_weekday | 2–5 | unweighted | 2 | 10.0 | 9.4 | intermediate | 8.0 | 8.3 |
| nouvelle_aquitaine | pm | pm_school_term_weekday | 2–5 | unweighted | 3 | 5.0 | 7.3 | sparse | 5.5 | 5.6 |
| nouvelle_aquitaine | pm | pm_school_term_weekday | 2–5 | unweighted | 4 | 5.0 | 7.3 | very_sparse | 4.8 | 4.8 |
| nouvelle_aquitaine | pm | pm_school_term_weekday | 2–5 | origin_residents_x_destination_jobs | 1 | 10.0 | 12.8 | dense | 16.2 | 16.2 |
| nouvelle_aquitaine | pm | pm_school_term_weekday | 2–5 | origin_residents_x_destination_jobs | 2 | 10.0 | 9.4 | intermediate | 10.0 | 10.5 |
| nouvelle_aquitaine | pm | pm_school_term_weekday | 2–5 | origin_residents_x_destination_jobs | 3 | 5.0 | 7.3 | sparse | 6.5 | 6.6 |
| nouvelle_aquitaine | pm | pm_school_term_weekday | 2–5 | origin_residents_x_destination_jobs | 4 | 5.0 | 7.3 | very_sparse | 5.0 | 5.1 |
| nouvelle_aquitaine | pm | pm_school_term_weekday | 40–80 | unweighted | 1 | 60.0 | 62.8 | dense | 61.7 | 62.2 |
| nouvelle_aquitaine | pm | pm_school_term_weekday | 40–80 | unweighted | 2 | 60.0 | 60.7 | intermediate | 61.3 | 61.5 |
| nouvelle_aquitaine | pm | pm_school_term_weekday | 40–80 | unweighted | 3 | 50.0 | 60.4 | sparse | 61.0 | 61.1 |
| nouvelle_aquitaine | pm | pm_school_term_weekday | 40–80 | unweighted | 4 | 60.0 | 54.3 | very_sparse | 59.8 | 60.1 |
| nouvelle_aquitaine | pm | pm_school_term_weekday | 40–80 | origin_residents_x_destination_jobs | 1 | 60.0 | 62.8 | dense | 62.0 | 62.5 |
| nouvelle_aquitaine | pm | pm_school_term_weekday | 40–80 | origin_residents_x_destination_jobs | 2 | 60.0 | 60.7 | intermediate | 63.3 | 63.3 |
| nouvelle_aquitaine | pm | pm_school_term_weekday | 40–80 | origin_residents_x_destination_jobs | 3 | 50.0 | 60.4 | sparse | 64.0 | 64.3 |
| nouvelle_aquitaine | pm | pm_school_term_weekday | 40–80 | origin_residents_x_destination_jobs | 4 | 60.0 | 54.3 | very_sparse | 67.7 | 67.3 |
| nouvelle_aquitaine | pm | pm_school_term_weekday | 5–10 | unweighted | 1 | 20.0 | 19.4 | dense | 19.8 | 20.4 |
| nouvelle_aquitaine | pm | pm_school_term_weekday | 5–10 | unweighted | 2 | 10.0 | 14.7 | intermediate | 12.7 | 13.4 |
| nouvelle_aquitaine | pm | pm_school_term_weekday | 5–10 | unweighted | 3 | 10.0 | 12.6 | sparse | 9.7 | 9.7 |
| nouvelle_aquitaine | pm | pm_school_term_weekday | 5–10 | unweighted | 4 | 5.0 | 5.0 | very_sparse | 8.7 | 8.6 |
| nouvelle_aquitaine | pm | pm_school_term_weekday | 5–10 | origin_residents_x_destination_jobs | 1 | 20.0 | 19.4 | dense | 24.0 | 24.2 |
| nouvelle_aquitaine | pm | pm_school_term_weekday | 5–10 | origin_residents_x_destination_jobs | 2 | 10.0 | 14.7 | intermediate | 18.7 | 18.4 |
| nouvelle_aquitaine | pm | pm_school_term_weekday | 5–10 | origin_residents_x_destination_jobs | 3 | 10.0 | 12.6 | sparse | 11.7 | 12.1 |
| nouvelle_aquitaine | pm | pm_school_term_weekday | 5–10 | origin_residents_x_destination_jobs | 4 | 5.0 | 5.0 | very_sparse | 9.8 | 9.8 |

## Interpretation

Below, each value is the median of the band-specific model/survey median-duration ratios within that group, using residents × jobs model weights; below 1 means faster, above 1 slower. Bands are equally weighted in this descriptive summary.
- france_excluding_idf, AM: under 10 km: 1.57; 10–40 km: 1.42; 40–80 km: 1.04.
- france_excluding_idf, INTERPEAK: under 10 km: 1.57; 10–40 km: 1.25; 40–80 km: 0.90.
- france_excluding_idf, PM: under 10 km: 1.58; 10–40 km: 1.45; 40–80 km: 1.06.
- nouvelle_aquitaine, AM: under 10 km: 2.17; 10–40 km: 1.42; 40–80 km: 1.04.
- nouvelle_aquitaine, INTERPEAK: under 10 km: 1.57; 10–40 km: 1.25; 40–80 km: 0.90.
- nouvelle_aquitaine, PM: under 10 km: 2.17; 10–40 km: 1.45; 40–80 km: 1.06.
The median of the weighted period/band/local-class terminal shares is 35% under 10 km and 7% at 40–80 km. Terminal legs/parking and network speeds/peak factors may respectively affect short and long trips; these shares do not establish the cause of the gap.
Declared durations are rounded and include unreported waits; small gaps should not be over-read.
