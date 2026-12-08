# Step 5 services pilot

The real-data services tables and aggregate report have not yet been built.
Run both state commands to regenerate this page:

```text
python -m landgrid.services --year 2021
python -m landgrid.services --year 2023
```

Equipment area membership uses final points. The cell tables have no area flag;
the cell-level flag is deferred to the destinations table in S5d.
