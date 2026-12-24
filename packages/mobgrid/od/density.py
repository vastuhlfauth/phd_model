"""Local 1 km density classes for section 9.6 terminal legs."""

from __future__ import annotations

import tempfile
from pathlib import Path

import duckdb
import numpy as np
import numpy.typing as npt
import pyarrow as pa
import pyarrow.parquet as pq
from common.config import load_pilot_config
from common.fileio import replace_with_retry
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


def _sql_path(path: Path) -> str:
    """Return a quoted-safe DuckDB path literal."""
    return path.resolve().as_posix().replace("'", "''")


def _build_density_targets(
    connection: duckdb.DuckDBPyConnection,
    source_paths: tuple[Path, ...],
    destination_path: Path,
    points_path: Path,
    state: int,
    scenario: str,
    resolution_m: int,
    spatial_cell_m: int,
) -> None:
    """Make density targets in metres, using grid-graph points when available."""
    invalid = connection.execute(
        """SELECT count(*) - count(DISTINCT cell_id),
                  count(*) FILTER (WHERE cell_id IS NULL OR x IS NULL OR y IS NULL
                                   OR NOT isfinite(x) OR NOT isfinite(y))
           FROM read_parquet(?)""",
        [str(points_path)],
    ).fetchone()
    if invalid is None or any(invalid):
        raise ValueError(f"invalid or duplicate representative points: {points_path}")
    unions = "\nUNION\n".join(
        "SELECT cell_id FROM read_parquet(?)" for _ in source_paths
    )
    if unions:
        unions += "\nUNION\n"
    connection.execute(
        f"""CREATE OR REPLACE TEMP TABLE _od_density_targets AS
        WITH cells AS (
            {unions}
            SELECT cell_id FROM read_parquet(?)
            WHERE year = ? AND scenario = ? AND res = ?
            UNION
            SELECT cell_id FROM read_parquet(?)
        ), located AS (
            SELECT c.cell_id,
                   coalesce(p.x, (c.cell_id % {_CELL_ID_BASE} + 0.5)
                       * {resolution_m}) AS x,
                   coalesce(p.y, (c.cell_id // {_CELL_ID_BASE} + 0.5)
                       * {resolution_m}) AS y
            FROM cells c LEFT JOIN read_parquet(?) p USING (cell_id)
        )
        SELECT cell_id, x, y,
               floor(x / {spatial_cell_m})::BIGINT AS gx,
               floor(y / {spatial_cell_m})::BIGINT AS gy
        FROM located""",
        [
            *(str(path) for path in source_paths),
            str(destination_path), state, scenario, resolution_m,
            str(points_path), str(points_path),
        ],
    )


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
    points_path = (
        _rooted(root, pilot.paths["base"])
        / "network" / str(state) / "pilot" / network.gridgraph.points_1000m_pattern
    )
    required_inputs = (
        origins_200,
        origins_1000,
        jobs_200,
        jobs_1000,
        services_1000,
        nature_1000,
        destination_flags,
        points_path,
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
        _build_density_targets(
            connection,
            (origins_1000, jobs_1000, services_1000, nature_1000),
            destination_flags,
            points_path,
            state,
            destinations.scenario,
            resolution_m,
            fit.spatial_index_cell_m,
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
        replace_with_retry(temporary, output)
    finally:
        temporary.unlink(missing_ok=True)
    return output


def build_national_cell_density(
    state: int,
    *,
    root: Path = Path("."),
    input_root: Path | None = None,
) -> Path:
    """Write density classes for every national car/bike point (section 9.6)."""
    from mobgrid.layers.gridgraph import (
        checkpoint_matches,
        point_fingerprint,
        write_point_checkpoint,
    )
    from mobgrid.layers.national_transit import _check_marker, load_files

    root = root.resolve()
    input_root = (input_root or root).resolve()
    od_config = load_od_config(input_root / "config" / "od.yaml")
    pilot = load_pilot_config(input_root / "config" / "pilot.yaml")
    destinations = load_destinations_config(
        input_root / "config" / "destinations.yaml"
    )
    network = load_network_config(input_root / "config" / "network.yaml")
    energy = load_energy_config(input_root / "config" / "energy.yaml")
    if state not in od_config.od_states or state not in pilot.years:
        raise ValueError(f"unsupported density state: {state}")

    base = input_root / pilot.paths["base"] / "national" / str(state)
    origins_200m = base / "origins_200m.parquet"
    origins_1km = base / "origins_1km.parquet"
    jobs_200m = base / "jobs_200m.parquet"
    jobs_1km = base / "jobs_1km.parquet"
    services_1km = base / "services_1km.parquet"
    nature_1km = base / "nature_1km.parquet"
    destination_flags = base / "destinations.parquet"
    settings = network.gridgraph
    points = base / settings.points_1000m_pattern
    point_marker = base / ".national_points.checkpoint.json"
    _check_marker(
        point_marker,
        [
            base / settings.points_200m_pattern,
            points,
            base / settings.points_200m_dropped_pattern,
            base / settings.points_1000m_dropped_pattern,
        ],
    )
    files = load_files(input_root)
    transit = base / files.transit_points_file
    _check_marker(base / files.national_transit_checkpoint, [transit])
    output = _rooted(
        root,
        od_config.national_cell_density_output_pattern.format(state=state),
    )
    marker = output.with_name(".national_cell_density.checkpoint.json")
    inputs = [
        origins_200m,
        origins_1km,
        jobs_200m,
        jobs_1km,
        services_1km,
        nature_1km,
        destination_flags,
        points,
        transit,
        point_marker,
        base / files.national_transit_checkpoint,
        input_root / "config" / "od.yaml",
        input_root / "config" / "network.yaml",
        input_root / "config" / "energy.yaml",
        Path(__file__),
    ]
    missing = [path for path in inputs if not path.is_file()]
    if missing:
        raise FileNotFoundError(f"national cell-density input missing: {missing[0]}")
    fingerprint = point_fingerprint(inputs, f"national-cell-density:{state}".encode())
    if checkpoint_matches(marker, fingerprint, [output]):
        return output

    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(f".{output.name}.tmp")
    with tempfile.TemporaryDirectory(
        prefix=".national-density-points-", dir=output.parent
    ) as directory:
        points_union = Path(directory) / "points_1000m.parquet"
        with duckdb.connect() as connection:
            connection.execute(f"""
                COPY (
                    SELECT cell_id, x, y
                    FROM read_parquet(
                        ['{_sql_path(points)}', '{_sql_path(transit)}'],
                        union_by_name = true
                    )
                    ORDER BY cell_id
                ) TO '{_sql_path(points_union)}'
                (FORMAT PARQUET, COMPRESSION ZSTD)
            """)
            point_duplicates = connection.execute(
                "SELECT count(*) - count(DISTINCT cell_id) "
                "FROM read_parquet(?)",
                [str(points_union)],
            ).fetchone()[0]
            if point_duplicates:
                raise ValueError(
                    f"national density points contain {point_duplicates} duplicates"
                )
            fit = network.radar_speeds.fit
            build_activity_cells(
                connection,
                origins_path=origins_200m,
                jobs_path=jobs_200m,
                network=network,
                table_name="_od_activity_cells",
            )
            _build_density_targets(
                connection,
                (origins_1km, jobs_1km, services_1km, nature_1km),
                destination_flags,
                points_union,
                state,
                destinations.scenario,
                od_config.od_resolution_m,
                fit.spatial_index_cell_m,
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
            density = connection.execute("""
                SELECT t.cell_id, d.activity_density_4km_log
                FROM _od_density_targets t
                JOIN _od_density_values d USING (cell_id)
                ORDER BY t.cell_id
            """).to_arrow_table()
    cell_ids = np.asarray(density.column("cell_id"), dtype=np.int64)
    density_logs = np.asarray(
        density.column("activity_density_4km_log"), dtype=np.float64
    )
    if (
        not len(cell_ids)
        or len(np.unique(cell_ids)) != len(cell_ids)
        or not np.isfinite(density_logs).all()
    ):
        raise ValueError("national cell-density table has invalid keys or values")
    classes = classify_density(density_logs, energy.density_class_thresholds)
    result = pa.table({
        "cell_id": pa.array(cell_ids, type=pa.int64()),
        "activity_density_4km_log": pa.array(density_logs, type=pa.float64()),
        "density_class": pa.array(classes.tolist(), type=pa.string()),
    })
    try:
        pq.write_table(result, temporary, compression="zstd")
        replace_with_retry(temporary, output)
    finally:
        temporary.unlink(missing_ok=True)
    write_point_checkpoint(marker, fingerprint, [output])
    return output
