"""Local 1 km density classes for section 9.6 terminal legs."""

from __future__ import annotations

from pathlib import Path

import duckdb
import numpy as np
import numpy.typing as npt
import pyarrow as pa
import pyarrow.parquet as pq
from common.config import load_pilot_config
from common.grid import _CELL_ID_BASE
from landgrid.destinations import (
    input_paths as destination_input_paths,
)
from landgrid.destinations import (
    load_config as load_destinations_config,
)
from landgrid.origins.fichiers_fonciers import load_origins_config

from mobgrid.energy.rates import DensityClassThresholds, load_energy_config
from mobgrid.od.config import load_od_config
from mobgrid.osm.config import load_network_config
from mobgrid.osm.speed_fit import (
    build_activity_cells,
    build_activity_density_4km,
)


def classify_density(
    activity_density_4km_log: npt.ArrayLike,
    thresholds: DensityClassThresholds,
) -> npt.NDArray[np.str_]:
    """Classify log1p 4 km activity density using activities per km²."""
    density_log = np.asarray(activity_density_4km_log, dtype=np.float64)
    if not np.isfinite(density_log).all() or np.any(density_log < 0):
        raise ValueError("4 km activity density logs must be finite and non-negative")
    classes = np.full(density_log.shape, "very_sparse", dtype="<U12")
    classes[
        density_log
        >= np.nextafter(np.log1p(thresholds.sparse_min_activity_per_km2), -np.inf)
    ] = "sparse"
    classes[
        density_log
        >= np.nextafter(np.log1p(thresholds.intermediate_min_activity_per_km2), -np.inf)
    ] = "intermediate"
    classes[
        density_log
        >= np.nextafter(np.log1p(thresholds.dense_min_activity_per_km2), -np.inf)
    ] = "dense"
    return classes


def _rooted(root: Path, configured: str | Path) -> Path:
    path = Path(configured)
    return path if path.is_absolute() else root / path


def build_cell_density(state: int, *, root: Path = Path(".")) -> Path:
    """Write 1 km cell density using the exact step 6 activity-grid measure."""
    root = root.resolve()
    od_config = load_od_config(root / "config" / "od.yaml")
    pilot = load_pilot_config(root / "config" / "pilot.yaml")
    destinations = load_destinations_config(root / "config" / "destinations.yaml")
    origins = load_origins_config(root / "config" / "origins.yaml")
    network = load_network_config(root / "config" / "network.yaml")
    energy = load_energy_config(root / "config" / "energy.yaml")
    if state not in od_config.od_states or state not in pilot.years:
        raise ValueError(f"unsupported density state: {state}")

    landgrid_inputs = destination_input_paths(root, destinations, state)
    origins_200 = _rooted(
        root, origins.report.output_directory
    ) / origins.downscale.composition_output_pattern.format(year=state)
    origins_1000 = _rooted(
        root, origins.report.output_directory
    ) / origins.downscale.output_1km_pattern.format(year=state)
    jobs_200 = landgrid_inputs["jobs_200"]
    jobs_1000 = landgrid_inputs["jobs_1000"]
    services_1000 = landgrid_inputs["services_1000"]
    nature_1000 = landgrid_inputs["nature_1000"]
    destination_flags = _rooted(
        root, destinations.destinations_pattern.format(year=state)
    )
    required_inputs = (
        origins_200,
        origins_1000,
        jobs_200,
        jobs_1000,
        services_1000,
        nature_1000,
        destination_flags,
    )
    missing = [path for path in required_inputs if not path.is_file()]
    if missing:
        raise FileNotFoundError(f"density input is missing: {missing[0]}")

    fit = network.radar_speeds.fit
    resolution_m = od_config.od_resolution_m
    with duckdb.connect() as connection:
        build_activity_cells(
            connection,
            origins_path=origins_200,
            jobs_path=jobs_200,
            network=network,
            table_name="_od_activity_cells",
        )
        connection.execute(
            f"""CREATE OR REPLACE TEMP TABLE _od_density_targets AS
            WITH cells AS (
                SELECT cell_id FROM read_parquet(?)
                UNION
                SELECT cell_id FROM read_parquet(?)
                UNION
                SELECT cell_id FROM read_parquet(?)
                UNION
                SELECT cell_id FROM read_parquet(?)
                UNION
                SELECT cell_id FROM read_parquet(?)
                WHERE year = ? AND scenario = ? AND res = ?
            ), points AS (
                SELECT cell_id,
                       (cell_id % {_CELL_ID_BASE}) * {resolution_m}
                           + {resolution_m / 2} AS x,
                       (cell_id // {_CELL_ID_BASE}) * {resolution_m}
                           + {resolution_m / 2} AS y
                FROM cells
            )
            SELECT cell_id, x, y,
                   floor(x / {fit.spatial_index_cell_m})::BIGINT AS gx,
                   floor(y / {fit.spatial_index_cell_m})::BIGINT AS gy
            FROM points""",
            [
                str(origins_1000),
                str(jobs_1000),
                str(services_1000),
                str(nature_1000),
                str(destination_flags),
                state,
                destinations.scenario,
                od_config.od_resolution_m,
            ],
        )
        build_activity_density_4km(
            connection,
            targets_table="_od_density_targets",
            activity_table="_od_activity_cells",
            output_table="_od_density_values",
            target_id="cell_id",
            radius_m=fit.activity_density_radii_m[1],
            spatial_cell_m=fit.spatial_index_cell_m,
        )
        density = connection.execute(
            """SELECT t.cell_id, d.activity_density_4km_log
            FROM _od_density_targets t
            JOIN _od_density_values d USING (cell_id)
            ORDER BY t.cell_id"""
        ).to_arrow_table()

    cell_ids = np.asarray(density.column("cell_id"), dtype=np.int64)
    density_logs = np.asarray(
        density.column("activity_density_4km_log"), dtype=np.float64
    )
    if (
        not len(cell_ids)
        or len(np.unique(cell_ids)) != len(cell_ids)
        or not np.isfinite(density_logs).all()
    ):
        raise ValueError("computed cell-density table has invalid keys or values")
    density_classes = classify_density(density_logs, energy.density_class_thresholds)
    result = pa.table(
        {
            "cell_id": pa.array(cell_ids, type=pa.int64()),
            "activity_density_4km_log": pa.array(density_logs, type=pa.float64()),
            "density_class": pa.array(density_classes.tolist(), type=pa.string()),
        }
    )
    output = _rooted(root, od_config.cell_density_output_pattern.format(state=state))
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(f".{output.name}.tmp")
    try:
        pq.write_table(result, temporary, compression="zstd")
        temporary.replace(output)
    finally:
        temporary.unlink(missing_ok=True)
    return output
