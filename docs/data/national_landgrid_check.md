# National landgrid check

Not yet generated: it needs every area to be finished. The assembly overwrites
this file with row and duplicate counts per layer, the national totals of
individuals, households and income against the Filosofi 2021 natural-level
file (with the count of core cells outside every natural-level cell), and jobs
per département against the census NA5 controls. Counts below 50 are suppressed.

```
python -m landgrid.national_assembly --state 2021
python -m landgrid.national_assembly --state 2023
```

Output: `data/base/national/{state}/` (one parquet per layer, core cells only).
The second run overwrites this report, so keep a copy of the 2021 one if needed.

Origins and social can be assembled before jobs and destinations:

```
python -m landgrid.national_assembly --state 2021 --layers origins_200m,origins_1km,social_200m,social_1km --report docs/data/national_landgrid_check_2021_partial.md
python -m landgrid.national_assembly --state 2023 --layers origins_200m,origins_1km,social_200m,social_1km --report docs/data/national_landgrid_check_2023_partial.md
```

Every selected layer must exist for every area directory. The assembly uses
existing destination flags where available and otherwise tests cell centres
against the configured 2026 commune contours, as for `inside_core`. The 2021
report still compares origins with the deduplicated Filosofi natural files.
Unselected output files are left untouched and are not listed in these reports.
