# Radar-car speeds: pilot network

The report has not yet been generated on the pilot data. Run
`python -m mobgrid.osm.radar_speeds --state 2021` to replace this page with
the class/context comparison and the untagged urban trunk and trunk-link
limit distributions. The command can take more than two minutes.

The baseline is the existing model: its untagged urban trunk and trunk-link
defaults are 90 and 80 km/h, while section 8.1 specifies 50 km/h for urban
roads other than motorways and motorway links. This difference remains open.
The provisional weekday peak exclusions are configured in `network.yaml`.

The command writes `data/interim/speeds/radar_segments_2021.parquet`: one row
per physical segment and actual measurement year, with both available
directional `edge_keys`, `measurements`, `p15_kmh`, `median_kmh`, `p85_kmh`,
`radar_limit_kmh` and `limit_agreement_share`. Tied modal limits use the lower
value. The output also retains class, urban flag, length, model limit and
cruising speed. Matching uses EPSG:3035 and the assumed WGS84 positions;
the earlier DVVRCE descriptive check used EPSG:2154. Per-source matched
observations and fingerprinted checkpoints allow interrupted runs to resume.
Neither the origins nor the restricted jobs grids are used in this item;
the next fitting stages will need them.
