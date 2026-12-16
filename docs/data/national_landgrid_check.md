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
