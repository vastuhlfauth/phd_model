# OSM edge regression fixtures

The Monaco fixtures are derived from Geofabrik's Monaco extract dated
2022-01-01. They contain nodes and ways with highway or platform tags, and the
directed edges produced by edge-build version 6 with the project configuration.
The synthetic baseline was also produced by version 6.

Monaco data: © OpenStreetMap contributors, available under the
[Open Database License](https://www.openstreetmap.org/copyright).

# AVATAR fixtures

`avatar/` holds two extracts of the public AVATAR API (Cerema), retrieved on
7 December 2026; AVATAR data are public and reusable for publication (Cerema,
7 December 2026). `fixed_measures_3696_3697_2024-03-31.csv` is the corrected
six-minute series of two A630 points (DIR Atlantique) from 01:00 to 03:30 on
31 March 2024, across the change to summer time.
`operator_6_sample.json` holds three DIR Atlantique count points (3696, 3697
and the A63 slip-road point 3538) as returned by
`/operator/6?include_count_points=true`.
