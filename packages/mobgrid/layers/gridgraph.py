"""Grid graph construction for sections 4.2 and 8.3."""

from __future__ import annotations

import argparse
import hashlib
import inspect
import json
import tempfile
import time
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Collection, Mapping, TypeVar

import duckdb
import numpy as np
import numpy.typing as npt
import pyarrow as pa
import pyarrow.parquet as pq
import shapely
from acquire.manifest import SourceFile, load_manifest
from common.config import load_pilot_config
from common.grid import _CELL_ID_BASE
from landgrid.jobs.controls import (
    PremisesConfig,
    _read_epci_members,
    _read_passage,
    load_jobs_config,
)
from landgrid.jobs.ff_premises import stage_premises
from landgrid.nature.config import load_nature_config
from landgrid.nature.pipeline import _create_services_geometry, _find_source
from landgrid.origins.fichiers_fonciers import (
    OriginsConfig,
    classify_dwelling,
    load_origins_config,
)
from landgrid.origins.job import open_restricted_connection
from landgrid.services.code_list import load_config as load_services_config
from numba import njit

from mobgrid.graph.build import _read_point_nodes
from mobgrid.graph.csr import GRAPH_BUILD_VERSION
from mobgrid.osm.config import load_network_config
from mobgrid.osm.edges import _strongly_connected_components


@dataclass(frozen=True)
class RepresentativePoint:
    """Selected network node and diagnostics; distances are metres (4.2)."""

    node_id: int
    in_cell: bool
    n_candidates: int
    total_weight: float
    distance_to_weighted_centre_m: float


@dataclass(frozen=True)
class CandidatePointData:
    """Uncontracted candidate nodes and nearest bike-node mappings."""

    car_ids: npt.NDArray[np.int64]
    car_xy: npt.NDArray[np.float64]
    foot_ids: npt.NDArray[np.int64]
    foot_xy: npt.NDArray[np.float64]
    bike_for_car: npt.NDArray[np.int64]


_StageResult = TypeVar("_StageResult")


def check_graph_freshness(graphs: Collection[Path], inputs: Collection[Path]) -> None:
    """Reject graphs older than their network inputs (section 4.2)."""
    if not graphs or not inputs:
        raise ValueError("graph freshness requires graphs and inputs")
    latest = max(path.stat().st_mtime_ns for path in inputs)
    stale = [str(path) for path in graphs if path.stat().st_mtime_ns < latest]
    if stale:
        raise ValueError(f"stale graph(s); rebuild required: {stale}")


def point_fingerprint(inputs: Collection[Path], logic: bytes) -> str:
    """Fingerprint input file identities and point-building logic (section 4.2)."""
    signatures = []
    for path in sorted(inputs):
        stat = path.stat()
        signatures.append((str(path.resolve()), stat.st_size, stat.st_mtime_ns))
    digest = hashlib.sha256(logic)
    digest.update(json.dumps(signatures, ensure_ascii=True).encode("utf-8"))
    return digest.hexdigest()


def checkpoint_matches(
    marker: Path, fingerprint: str, outputs: Collection[Path]
) -> bool:
    """Check that the inputs and every output match a completed checkpoint (4.2)."""
    if not outputs:
        raise ValueError("point checkpoint requires outputs")
    if not marker.is_file() or not all(path.is_file() for path in outputs):
        return False
    data = json.loads(marker.read_text(encoding="utf-8"))
    return data == {
        "fingerprint": fingerprint,
        "outputs": point_fingerprint(outputs, b""),
    }


def write_point_checkpoint(
    marker: Path, fingerprint: str, outputs: Collection[Path]
) -> None:
    """Atomically record the completed point outputs and their fingerprint (4.2)."""
    if not outputs:
        raise ValueError("point checkpoint requires outputs")
    data = {
        "fingerprint": fingerprint,
        "outputs": point_fingerprint(outputs, b""),
    }
    marker.parent.mkdir(parents=True, exist_ok=True)
    temporary = marker.with_name(marker.name + ".tmp")
    try:
        temporary.write_text(json.dumps(data, sort_keys=True), encoding="utf-8")
        temporary.replace(marker)
    finally:
        temporary.unlink(missing_ok=True)


def reconcile_premises(connection: duckdb.DuckDBPyConnection, expected: Path) -> None:
    """Require staged and saved sector surface totals to match in m² (4.2)."""
    duplicate_count = connection.execute(
        """
        SELECT count(*) FROM (
            SELECT cell_id, commune, job_group
            FROM read_parquet(?)
            GROUP BY ALL HAVING count(*) > 1
        )
        """,
        [str(expected)],
    ).fetchone()
    if duplicate_count is None or duplicate_count[0]:
        raise ValueError(f"duplicate premises aggregates in {expected}")
    mismatch = connection.execute(
        """
        SELECT count(*)
        FROM premises_aggregated s
        FULL OUTER JOIN read_parquet(?) p USING (cell_id, commune, job_group)
        WHERE s.cell_id IS NULL OR p.cell_id IS NULL
           OR s.weight IS DISTINCT FROM p.weight
        """,
        [str(expected)],
    ).fetchone()
    if mismatch is None or mismatch[0]:
        raise ValueError(f"premises surface totals do not match {expected}: {mismatch}")


def prepare_premises_weights(
    connection: duckdb.DuckDBPyConnection,
    paths: list[Path],
    passage: dict[str, str],
    members: dict[str, str],
    config: PremisesConfig,
    resolution: int,
    expected: Path,
) -> None:
    """Stage FF premises and reconcile their surface weights in m² (4.2)."""
    stage_premises(connection, paths, passage, members, config, resolution)
    reconcile_premises(connection, expected)


def choose_weight_source(weights: Mapping[str, np.ndarray]) -> str:
    """Choose the first nonempty positive weight source (section 4.2)."""
    for source in ("dwellings", "premises", "services", "nature"):
        values = weights.get(source)
        if values is not None:
            if not np.isfinite(values).all() or np.any(values < 0):
                raise ValueError(f"{source} weights must be finite and nonnegative")
            if np.any(values > 0):
                return source
    return "centre"


@njit(cache=True)
def _weighted_distances(
    candidates: np.ndarray, points: np.ndarray, weights: np.ndarray
) -> np.ndarray:
    scores = np.zeros(len(candidates), dtype=np.float64)
    for i in range(len(candidates)):
        for j in range(len(points)):
            dx = candidates[i, 0] - points[j, 0]
            dy = candidates[i, 1] - points[j, 1]
            scores[i] += weights[j] * np.sqrt(dx * dx + dy * dy)
    return scores


def select_representative_point(
    *,
    node_ids: npt.NDArray[np.int64],
    node_xy: npt.NDArray[np.float64],
    weights_xy: npt.NDArray[np.float64],
    weights: npt.NDArray[np.float64],
    lower_xy: npt.NDArray[np.float64],
    resolution: int,
) -> RepresentativePoint:
    """Select a weighted 1-median node; coordinates and distances are metres (4.2)."""
    if (
        len(node_ids) == 0
        or node_xy.shape != (len(node_ids), 2)
        or weights_xy.shape != (len(weights), 2)
        or lower_xy.shape != (2,)
        or resolution <= 0
        or not np.isfinite(node_xy).all()
        or not np.isfinite(weights_xy).all()
        or not np.isfinite(weights).all()
        or not np.isfinite(lower_xy).all()
        or np.any(weights < 0)
        or weights.sum() <= 0
    ):
        raise ValueError("invalid nodes, cell or weights for representative point")
    centre = np.average(weights_xy, axis=0, weights=weights)
    inside = np.all((node_xy >= lower_xy) & (node_xy < lower_xy + resolution), axis=1)
    indices = np.flatnonzero(inside)
    n_candidates = len(indices)
    if n_candidates:
        scores = _weighted_distances(node_xy[indices], weights_xy, weights)
    else:
        indices = np.arange(len(node_ids))
        scores = np.hypot(node_xy[:, 0] - centre[0], node_xy[:, 1] - centre[1])
    index = indices[np.lexsort((node_ids[indices], scores))[0]]
    distance = np.hypot(*(node_xy[index] - centre))
    return RepresentativePoint(
        int(node_ids[index]),
        bool(n_candidates),
        n_candidates,
        float(weights.sum()),
        float(distance),
    )


def _csr_adjacency(
    source: np.ndarray, target: np.ndarray, node_count: int
) -> tuple[np.ndarray, np.ndarray]:
    order = np.argsort(source, kind="stable")
    indptr = np.empty(node_count + 1, dtype=np.int64)
    indptr[0] = 0
    np.cumsum(np.bincount(source, minlength=node_count), out=indptr[1:])
    return indptr, target[order]


def _largest_component(
    from_ids: npt.NDArray[np.int64],
    to_ids: npt.NDArray[np.int64],
    *,
    weak: bool,
) -> npt.NDArray[np.int64]:
    if len(from_ids) != len(to_ids) or not len(from_ids):
        raise ValueError("network must contain aligned nonempty edge arrays")
    node_ids = np.unique(np.concatenate((from_ids, to_ids)))
    source = np.searchsorted(node_ids, from_ids)
    target = np.searchsorted(node_ids, to_ids)
    if weak:
        source, target = np.concatenate((source, target)), np.concatenate(
            (target, source)
        )
    indptr, indices = _csr_adjacency(source, target, len(node_ids))
    reverse_indptr, reverse_indices = _csr_adjacency(target, source, len(node_ids))
    labels, sizes, count = _strongly_connected_components(
        indptr, indices, reverse_indptr, reverse_indices
    )
    if count == 0:
        raise ValueError("network has no connected component")
    return node_ids[labels == np.argmax(sizes[:count])]


def local_car_candidates(
    from_ids: npt.NDArray[np.int64],
    to_ids: npt.NDArray[np.int64],
    highways: np.ndarray,
    motorroad: npt.NDArray[np.bool_],
    *,
    allowed_classes: Collection[str],
) -> npt.NDArray[np.int64]:
    """Return uncontracted nodes in the largest local-road SCC (section 4.2)."""
    if not (len(from_ids) == len(to_ids) == len(highways) == len(motorroad)):
        raise ValueError("local car edge arrays must have equal lengths")
    keep = np.isin(highways, list(allowed_classes)) & ~motorroad
    return _largest_component(from_ids[keep], to_ids[keep], weak=False)


def foot_candidates(
    from_ids: npt.NDArray[np.int64], to_ids: npt.NDArray[np.int64]
) -> npt.NDArray[np.int64]:
    """Return nodes in the largest uncontracted foot SCC (section 4.2)."""
    return _largest_component(from_ids, to_ids, weak=False)


def nearest_bike_nodes(
    car_node_ids: npt.NDArray[np.int64],
    car_xy: npt.NDArray[np.float64],
    bike_node_ids: npt.NDArray[np.int64],
    bike_xy: npt.NDArray[np.float64],
) -> npt.NDArray[np.int64]:
    """Map car nodes to bike-network nodes using EPSG:3035 metres (section 4.2)."""
    if (
        car_xy.shape != (len(car_node_ids), 2)
        or bike_xy.shape != (len(bike_node_ids), 2)
        or len(bike_node_ids) == 0
        or len(np.unique(bike_node_ids)) != len(bike_node_ids)
        or not np.isfinite(car_xy).all()
        or not np.isfinite(bike_xy).all()
    ):
        raise ValueError("invalid car or bike node coordinates")
    result = car_node_ids.copy()
    missing = np.flatnonzero(~np.isin(car_node_ids, bike_node_ids))
    if len(missing):
        tree = shapely.STRtree(shapely.points(bike_xy))
        pairs = tree.query_nearest(shapely.points(car_xy[missing]), all_matches=True)
        order = np.lexsort((bike_node_ids[pairs[1]], pairs[0]))
        queries = pairs[0, order]
        first = np.r_[True, queries[1:] != queries[:-1]]
        result[missing[queries[first]]] = bike_node_ids[pairs[1, order[first]]]
    return result


def check_point_graph_membership(
    points_200m: Path, points_1000m: Path, graph_directory: Path
) -> dict[str, int]:
    """Verify point node IDs in their rebuilt mode graphs (section 4.2)."""
    paths = {
        "car": (points_1000m, "node_id"),
        "bike": (points_1000m, "bike_node_id"),
        "foot": (points_200m, "node_id"),
    }
    for mode, (points, _) in paths.items():
        check_graph_freshness([graph_directory / f"{mode}.npz"], [points])
    counts: dict[str, int] = {}
    for mode, (points, column) in paths.items():
        selected = _read_point_nodes(points, column)
        with np.load(graph_directory / f"{mode}.npz", allow_pickle=False) as archive:
            if (
                "build_version" not in archive
                or int(archive["build_version"]) != GRAPH_BUILD_VERSION
            ):
                raise ValueError(f"{mode} graph build version is obsolete")
            if "mode" not in archive or str(archive["mode"].item()) != mode:
                raise ValueError(f"{mode} graph has an incorrect mode")
            ids = archive["node_ids"]
            if (
                ids.dtype != np.int64
                or ids.ndim != 1
                or len(np.unique(ids)) != len(ids)
            ):
                raise ValueError(f"{mode} graph has invalid node IDs")
            missing = np.setdiff1d(selected, ids, assume_unique=True)
        if len(missing):
            raise ValueError(f"{mode} graph is missing {len(missing)} point node(s)")
        counts[mode] = len(selected)
    return counts


def _rooted_path(root: Path, path: str | Path) -> Path:
    value = Path(path)
    return value if value.is_absolute() else root / value


def _manifest_path(
    root: Path, sources: list[SourceFile], source_id: str
) -> Path:
    source = _find_source(sources, source_id)
    return _rooted_path(root, source.local_path)


def _point_cell_inputs(
    root: Path, years: tuple[int, ...], child_resolution: int,
    parent_resolution: int,
) -> dict[int, dict[int, dict[str, Path]]]:
    origins = load_origins_config(root / "config" / "origins.yaml")
    jobs = load_jobs_config(root / "config" / "jobs.yaml")
    services = load_services_config(root / "config" / "services.yaml")
    nature = load_nature_config(root / "config" / "nature.yaml")
    result: dict[int, dict[int, dict[str, Path]]] = {}
    for year in years:
        result[year] = {}
        for resolution in (child_resolution, parent_resolution):
            origins_pattern = (
                origins.downscale.output_pattern
                if resolution == child_resolution
                else origins.downscale.output_1km_pattern
            )
            jobs_pattern = (
                jobs.outputs.output_200m_pattern
                if resolution == child_resolution
                else jobs.outputs.output_1km_pattern
            )
            result[year][resolution] = {
                "origins": _rooted_path(
                    root, origins.report.output_directory
                ) / origins_pattern.format(year=year),
                "jobs": _rooted_path(
                    root, jobs.report.output_directory
                ) / jobs_pattern.format(year=year),
                "services": _rooted_path(
                    root,
                    services.cells_pattern.format(
                        year=year, resolution=resolution
                    ),
                ),
                "nature": _rooted_path(
                    root,
                    nature.cells_pattern.format(
                        year=year, resolution=resolution
                    ),
                ),
            }
    return result


def _build_point_cell_universe(
    connection: duckdb.DuckDBPyConnection,
    years: tuple[int, ...],
    resolutions: tuple[int, int],
    inputs: dict[int, dict[int, dict[str, Path]]],
    scenario: str,
) -> None:
    """Create sorted union cells and flags from the 2021/2023 landgrid (4.2)."""
    for resolution in resolutions:
        rows: list[str] = []
        parameters: list[object] = []
        for year in years:
            source = inputs[year][resolution]
            residents_column = "ind" if resolution == resolutions[0] else "individuals"
            rows.extend(
                [
                    f"""
                    SELECT cell_id, {year}::INTEGER AS year,
                           TRUE AS residents, FALSE AS jobs_ge1,
                           FALSE AS jobs_lt1, FALSE AS services,
                           FALSE AS nature
                    FROM read_parquet(?)
                    WHERE coalesce({residents_column}, 0) > 0
                    """,
                    f"""
                    SELECT cell_id, {year}::INTEGER AS year,
                           FALSE AS residents, coalesce(jobs, 0) >= 1 AS jobs_ge1,
                           coalesce(jobs, 0) > 0 AND coalesce(jobs, 0) < 1
                               AS jobs_lt1,
                           FALSE AS services, FALSE AS nature
                    FROM read_parquet(?) WHERE coalesce(jobs, 0) > 0
                    """,
                    f"""
                    SELECT cell_id, {year}::INTEGER AS year,
                           FALSE AS residents, FALSE AS jobs_ge1,
                           FALSE AS jobs_lt1, coalesce(count, 0) > 0 AS services,
                           FALSE AS nature
                    FROM read_parquet(?)
                    WHERE scenario = ? AND coalesce(count, 0) > 0
                    """,
                    f"""
                    SELECT cell_id, {year}::INTEGER AS year,
                           FALSE AS residents, FALSE AS jobs_ge1,
                           FALSE AS jobs_lt1, FALSE AS services,
                           coalesce(access_points, 0) > 0 AS nature
                    FROM read_parquet(?) WHERE coalesce(access_points, 0) > 0
                    """,
                ]
            )
            parameters.extend(
                [
                    str(source["origins"]),
                    str(source["jobs"]),
                    str(source["services"]),
                    scenario,
                    str(source["nature"]),
                ]
            )
        rows = [row for row in rows if row]
        connection.execute(
            f"""
            CREATE OR REPLACE TEMP TABLE _point_rows_{resolution} AS
            {" UNION ALL ".join(rows)}
            """,
            parameters,
        )
        connection.execute(
            f"""
            CREATE OR REPLACE TEMP TABLE _point_cells_{resolution} AS
            SELECT cell_id,
                   bool_or(residents) AS residents,
                   bool_or(jobs_ge1) AS jobs_ge1,
                   bool_or(jobs_lt1) AND NOT bool_or(jobs_ge1)
                       AS jobs_lt1_only,
                   bool_or(services) AS services,
                   bool_or(nature) AS nature,
                   min(year)::INTEGER AS source_year,
                   (cell_id % {_CELL_ID_BASE}) * {resolution}::DOUBLE
                       AS lower_x,
                   (cell_id // {_CELL_ID_BASE}) * {resolution}::DOUBLE
                       AS lower_y
            FROM _point_rows_{resolution}
            GROUP BY cell_id
            HAVING bool_or(residents) OR bool_or(jobs_ge1)
                OR bool_or(jobs_lt1) OR bool_or(services) OR bool_or(nature)
            """
        )
        connection.execute(
            f"""
            CREATE OR REPLACE TEMP TABLE _point_cells_geom_{resolution} AS
            SELECT *, ST_MakeEnvelope(
                lower_x, lower_y, lower_x + {resolution}, lower_y + {resolution}
            ) AS geom
            FROM _point_cells_{resolution}
            """
        )
        count = connection.execute(
            f"SELECT count(*) FROM _point_cells_{resolution}"
        ).fetchone()
        if count is None or count[0] == 0:
            raise ValueError(f"no landgrid cells found at {resolution} m")


def _edge_arrays(
    connection: duckdb.DuckDBPyConnection,
    edges_path: Path,
    mode: str,
    allowed_classes: tuple[str, ...] = (),
) -> tuple[np.ndarray, np.ndarray, np.ndarray | None, np.ndarray | None]:
    fields = "from_node_id, to_node_id"
    parameters: list[object] = [str(edges_path), mode]
    where = "mode = ?"
    if mode == "car":
        fields += ", highway, motorroad"
        where += " AND highway IN (" + ", ".join("?" for _ in allowed_classes) + ")"
        parameters.extend(allowed_classes)
    table = connection.execute(
        f"SELECT {fields} FROM read_parquet(?) WHERE {where}", parameters
    ).to_arrow_table()
    from_ids = np.asarray(
        table.column("from_node_id").to_numpy(zero_copy_only=False),
        dtype=np.int64,
    )
    to_ids = np.asarray(
        table.column("to_node_id").to_numpy(zero_copy_only=False),
        dtype=np.int64,
    )
    if mode != "car":
        return from_ids, to_ids, None, None
    highways = np.asarray(table.column("highway").to_pylist(), dtype=str)
    motorroad = np.asarray(
        table.column("motorroad").fill_null(False).to_numpy(zero_copy_only=False),
        dtype=np.bool_,
    )
    return from_ids, to_ids, highways, motorroad


def _register_candidate_nodes(
    connection: duckdb.DuckDBPyConnection, mode: str, node_ids: np.ndarray
) -> None:
    connection.register(
        "_candidate_node_transfer",
        pa.table({"node_id": pa.array(node_ids, type=pa.int64())}),
    )
    try:
        connection.execute(
            f"""
            CREATE OR REPLACE TEMP TABLE _candidate_nodes_{mode} AS
            SELECT node_id FROM _candidate_node_transfer
            """
        )
    finally:
        connection.unregister("_candidate_node_transfer")


def _candidate_coordinates(
    connection: duckdb.DuckDBPyConnection,
    nodes_path: Path,
    mode: str,
    node_ids: np.ndarray,
) -> np.ndarray:
    table = connection.execute(
        f"""
        SELECT n.node_id, n.x::DOUBLE AS x, n.y::DOUBLE AS y
        FROM read_parquet(?) n
        JOIN _candidate_nodes_{mode} c USING (node_id)
        ORDER BY n.node_id
        """,
        [str(nodes_path)],
    ).to_arrow_table()
    ordered_ids = np.asarray(
        table.column("node_id").to_numpy(zero_copy_only=False), dtype=np.int64
    )
    xy = np.column_stack(
        (
            table.column("x").to_numpy(zero_copy_only=False),
            table.column("y").to_numpy(zero_copy_only=False),
        )
    ).astype(np.float64, copy=False)
    if (
        not np.array_equal(ordered_ids, node_ids)
        or not np.isfinite(xy).all()
    ):
        raise ValueError(f"{mode} candidate nodes are missing finite coordinates")
    return xy


def _create_candidate_edge_lines(
    connection: duckdb.DuckDBPyConnection,
    edges_path: Path,
    nodes_path: Path,
    mode: str,
    allowed_classes: tuple[str, ...] = (),
) -> None:
    filters = "e.mode = ?"
    parameters: list[object] = [str(edges_path), str(nodes_path), str(nodes_path), mode]
    if mode == "car":
        filters += " AND e.highway IN (" + ", ".join(
            "?" for _ in allowed_classes
        ) + ") AND NOT e.motorroad"
        parameters.extend(allowed_classes)
    connection.execute(
        f"""
        CREATE OR REPLACE TEMP TABLE _candidate_edges_{mode} AS
        SELECT DISTINCT e.from_node_id, e.to_node_id,
               a.x::DOUBLE AS x1, a.y::DOUBLE AS y1,
               b.x::DOUBLE AS x2, b.y::DOUBLE AS y2
        FROM read_parquet(?) e
        JOIN _candidate_nodes_{mode} src ON e.from_node_id = src.node_id
        JOIN _candidate_nodes_{mode} dst ON e.to_node_id = dst.node_id
        JOIN read_parquet(?) a ON e.from_node_id = a.node_id
        JOIN read_parquet(?) b ON e.to_node_id = b.node_id
        WHERE {filters}
        """,
        parameters,
    )


def _candidate_edge_crossings(
    connection: duckdb.DuckDBPyConnection, resolution: int, mode: str
) -> set[int]:
    connection.execute(
        f"""
        CREATE OR REPLACE TEMP TABLE _candidate_lines_{resolution} AS
        SELECT ST_MakeLine(ST_Point(x1, y1), ST_Point(x2, y2)) AS geom,
               (floor(y1 / {resolution})::BIGINT * {_CELL_ID_BASE}
                    + floor(x1 / {resolution})::BIGINT) AS from_cell_id,
               (floor(y2 / {resolution})::BIGINT * {_CELL_ID_BASE}
                    + floor(x2 / {resolution})::BIGINT) AS to_cell_id
        FROM _candidate_edges_{mode}
        """
    )
    rows = connection.execute(
        f"""
        SELECT DISTINCT c.cell_id
        FROM _candidate_lines_{resolution} e
        JOIN _point_cells_geom_{resolution} c
          ON ST_Intersects(e.geom, c.geom)
        WHERE (e.from_cell_id <> c.cell_id OR e.to_cell_id <> c.cell_id)
          AND ST_Length(ST_Intersection(e.geom, c.geom)) > 0
        """
    ).fetchall()
    return {int(row[0]) for row in rows}


def _load_nature_boundaries(
    connection: duckdb.DuckDBPyConnection,
    years: tuple[int, ...],
    nature_paths: dict[int, Path],
    contours_path: Path,
    department: str,
    halo_km: float,
    clip_tolerance_m: float,
) -> None:
    connection.execute("LOAD spatial")
    _create_services_geometry(connection, contours_path, department, halo_km)
    parts = []
    parameters: list[object] = []
    for year in years:
        parts.append(
            f"SELECT {year}::INTEGER AS year, class, geom "
            "FROM read_parquet(?)"
        )
        parameters.append(str(nature_paths[year]))
    connection.execute(
        f"""
        CREATE OR REPLACE TEMP TABLE _point_nature_polygons AS
        {" UNION ALL ".join(parts)}
        """,
        parameters,
    )
    connection.execute(
        """
        CREATE OR REPLACE TEMP TABLE _point_nature_boundaries AS
        SELECT p.year, p.class,
               ST_Difference(
                   ST_Boundary(p.geom),
                   ST_Buffer(ST_Boundary(h.geom), ?)
               ) AS geom
        FROM _point_nature_polygons p CROSS JOIN pilot_halo h
        """,
        [clip_tolerance_m],
    )


def _append_nature_weights(
    connection: duckdb.DuckDBPyConnection,
    resolution: int,
    cell_ids: np.ndarray,
    spacing_m: float,
) -> None:
    connection.register(
        "_point_block_transfer",
        pa.table({"cell_id": pa.array(cell_ids, type=pa.int64())}),
    )
    try:
        connection.execute(
            f"""
            CREATE OR REPLACE TEMP TABLE _point_cells_block AS
            SELECT c.* FROM _point_cells_geom_{resolution} c
            JOIN _point_block_transfer b USING (cell_id)
            """
        )
    finally:
        connection.unregister("_point_block_transfer")
    connection.execute(
        f"""
        INSERT INTO _point_weights_{resolution}
        WITH intersections AS (
            SELECT c.cell_id, c.source_year, p.class,
                   ST_Intersection(p.geom, c.geom) AS geom,
                   c.lower_x, c.lower_y
            FROM _point_cells_block c
            JOIN _point_nature_boundaries p ON p.year = c.source_year
              AND ST_Intersects(p.geom, c.geom)
        ), parts AS (
            SELECT cell_id, source_year, class, lower_x, lower_y,
                   unnest(ST_Dump(geom)) AS part
            FROM intersections
        ), lines AS (
            SELECT cell_id, part.geom AS line,
                   ST_Length(part.geom)::DOUBLE AS length_m
            FROM parts
            WHERE ST_Length(part.geom) > 0
              AND ST_XMin(part.geom) <> lower_x + {resolution}
              AND ST_YMin(part.geom) <> lower_y + {resolution}
        ), samples AS (
            SELECT cell_id, ST_LineInterpolatePoint(
                line,
                (i * ? + least(?, length_m - i * ?) / 2.0) / length_m
            ) AS point
            FROM lines
            CROSS JOIN LATERAL generate_series(
                0, ceil(length_m / ?)::BIGINT - 1
            ) AS steps(i)
        )
        SELECT cell_id, 'nature', ST_X(point), ST_Y(point), 1.0
        FROM samples
        """,
        [spacing_m, spacing_m, spacing_m, spacing_m],
    )


def _stage_premises_weights(
    temporary_directory: Path,
    year: int,
    paths: list[Path],
    passage: dict[str, str],
    members: dict[str, str],
    config: PremisesConfig,
    expected: Path,
    resolution: int,
) -> Path:
    output = temporary_directory / f"premises_{year}.parquet"
    connection, spill = open_restricted_connection(temporary_directory)
    try:
        prepare_premises_weights(
            connection, paths, passage, members, config, resolution, expected
        )
        connection.execute(
            """
            COPY (
                SELECT x::DOUBLE AS x, y::DOUBLE AS y, weight::DOUBLE AS weight
                FROM premises_scoped
                WHERE x IS NOT NULL AND y IS NOT NULL
                  AND isfinite(x) AND isfinite(y) AND x >= 0 AND y >= 0
                  AND weight > 0
            ) TO ? (FORMAT PARQUET)
            """,
            [str(output)],
        )
    finally:
        connection.close()
        spill.cleanup()
    return output


def _stage_occupied_dwelling_locations(
    connection: duckdb.DuckDBPyConnection,
    paths_2022: list[Path],
    paths_2024: list[Path],
    origins_config: OriginsConfig,
    vintage: int,
    resolutions: tuple[int, int],
) -> None:
    vintage_config = origins_config.vintages[vintage]
    recent_code = origins_config.recent_transfer[vintage]
    second_home_column = vintage_config.second_home_column
    source_paths = [str(path) for path in paths_2022]
    later_paths = [str(path) for path in paths_2024]
    duplicate_later_ids = connection.execute(
        """
        SELECT count(*) FROM (
            SELECT idlocal FROM read_parquet(?)
            WHERE idlocal IS NOT NULL GROUP BY idlocal HAVING count(*) > 1
        )
        """,
        [later_paths],
    ).fetchone()
    if duplicate_later_ids is None or duplicate_later_ids[0]:
        raise ValueError("duplicate 2024 FF idlocal values in point inputs")
    connection.execute("""
        CREATE OR REPLACE TEMP TABLE _point_dwelling_locations (
            x DOUBLE, y DOUBLE
        )
    """)
    cursor = connection.sql(
        f"""
        SELECT try_cast(f.X AS DOUBLE) AS x, try_cast(f.Y AS DOUBLE) AS y,
               f.logh, f.ccthp,
               f.{second_home_column} AS second_home_value,
               later.rppo_rs AS rppo_rs_2024
        FROM read_parquet(?) f
        LEFT JOIN read_parquet(?) later ON f.idlocal = later.idlocal
        WHERE f.logh = ? AND f.X IS NOT NULL AND f.Y IS NOT NULL
          AND isfinite(try_cast(f.X AS DOUBLE))
          AND isfinite(try_cast(f.Y AS DOUBLE))
          AND try_cast(f.X AS DOUBLE) >= 0 AND try_cast(f.Y AS DOUBLE) >= 0
          AND (
              (floor(try_cast(f.Y AS DOUBLE) / {resolutions[0]})::BIGINT
                   * {_CELL_ID_BASE}
               + floor(try_cast(f.X AS DOUBLE) / {resolutions[0]})::BIGINT)
                  IN (SELECT cell_id FROM _point_cells_{resolutions[0]})
              OR
              (floor(try_cast(f.Y AS DOUBLE) / {resolutions[1]})::BIGINT
                   * {_CELL_ID_BASE}
               + floor(try_cast(f.X AS DOUBLE) / {resolutions[1]})::BIGINT)
                  IN (SELECT cell_id FROM _point_cells_{resolutions[1]})
          )
        """,
        params=[source_paths, later_paths, origins_config.logh],
    ).execute()
    while True:
        batch = cursor.fetchmany(8192)
        if not batch:
            break
        selected = []
        for x, y, logh, ccthp, second_home_value, later_status in batch:
            row = {
                "logh": logh,
                "ccthp": ccthp,
                second_home_column: second_home_value,
                "rppo_rs_2024": later_status,
            }
            classification = classify_dwelling(
                row,
                second_home_column,
                vintage_config.second_home_code,
                recent_code,
                logh=origins_config.logh,
                vacant_code=origins_config.vacant_code,
                owner_code=origins_config.owner_code,
                let_code=origins_config.let_code,
                social_code=origins_config.social_code,
                second_home_source=vintage_config.second_home_source,
            )
            if classification["main_residence"]:
                selected.append((float(x), float(y)))
        if selected:
            connection.executemany(
                "INSERT INTO _point_dwelling_locations VALUES (?, ?)", selected
            )


def _build_point_weights(
    connection: duckdb.DuckDBPyConnection,
    years: tuple[int, ...],
    resolutions: tuple[int, int],
    services_paths: dict[int, Path],
    premises_paths: dict[int, Path],
) -> None:
    for resolution in resolutions:
        connection.execute(
            f"""
            CREATE OR REPLACE TEMP TABLE _point_weights_{resolution} (
                cell_id BIGINT, source VARCHAR, x DOUBLE, y DOUBLE, weight DOUBLE
            )
            """
        )
        connection.execute(
            f"""
            INSERT INTO _point_weights_{resolution}
            SELECT c.cell_id, 'dwellings', d.x, d.y, 1.0
            FROM _point_dwelling_locations d
            JOIN _point_cells_{resolution} c
              ON c.cell_id = (floor(d.y / {resolution})::BIGINT
                                  * {_CELL_ID_BASE}
                               + floor(d.x / {resolution})::BIGINT)
            """
        )
        for year in years:
            connection.execute(
                f"""
                INSERT INTO _point_weights_{resolution}
                SELECT c.cell_id, 'premises', p.x, p.y, p.weight
                FROM read_parquet(?) p
                JOIN _point_cells_{resolution} c
                  ON c.source_year = ? AND c.cell_id =
                     (floor(p.y / {resolution})::BIGINT * {_CELL_ID_BASE}
                      + floor(p.x / {resolution})::BIGINT)
                """,
                [str(premises_paths[year]), year],
            )
            cell_column = (
                "cell_id_200m"
                if resolution == resolutions[0]
                else "cell_id_1km"
            )
            connection.execute(
                f"""
                INSERT INTO _point_weights_{resolution}
                SELECT c.cell_id, 'services', p.x::DOUBLE, p.y::DOUBLE, 1.0
                FROM read_parquet(?) p
                JOIN _point_cells_{resolution} c
                  ON c.cell_id = p.{cell_column} AND c.source_year = ?
                WHERE p.x IS NOT NULL AND p.y IS NOT NULL
                  AND isfinite(p.x) AND isfinite(p.y)
                """,
                [str(services_paths[year]), year],
            )
        connection.execute(
            f"""
            INSERT INTO _point_weights_{resolution}
            SELECT cell_id, 'centre',
                   lower_x + {resolution} / 2.0,
                   lower_y + {resolution} / 2.0, 1.0
            FROM _point_cells_{resolution}
            """
        )


def _append_point_stage_log(log_path: Path, message: str) -> None:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("a", encoding="utf-8") as stream:
        stream.write(message + "\n")


def _run_point_stage(
    log_path: Path, name: str, action: Callable[[], _StageResult]
) -> tuple[_StageResult, float]:
    started = time.perf_counter()
    result = action()
    elapsed = time.perf_counter() - started
    _append_point_stage_log(log_path, f"{name}: {elapsed:.3f} s")
    return result, elapsed


def _point_output_schema(include_bike: bool) -> pa.Schema:
    columns = [
        ("cell_id", pa.int64()),
        ("node_id", pa.int64()),
    ]
    if include_bike:
        columns.append(("bike_node_id", pa.int64()))
    columns.extend(
        [
            ("x", pa.float64()),
            ("y", pa.float64()),
            ("weight_source", pa.string()),
            ("in_cell", pa.bool_()),
            ("n_candidates", pa.int32()),
            ("total_weight", pa.float64()),
            ("distance_to_weighted_centre_m", pa.float64()),
            ("crossed_by_candidate_edge", pa.bool_()),
            ("residents", pa.bool_()),
            ("jobs_ge1", pa.bool_()),
            ("jobs_lt1_only", pa.bool_()),
            ("services", pa.bool_()),
            ("nature", pa.bool_()),
        ]
    )
    return pa.schema(columns)


def _write_point_resolution(
    connection: duckdb.DuckDBPyConnection,
    *,
    resolution: int,
    block_size: int,
    candidates: np.ndarray,
    candidate_xy: np.ndarray,
    crossed_cells: set[int],
    nature_spacing_m: float,
    output_path: Path,
    bike_node_by_car: dict[int, int] | None = None,
) -> tuple[int, int]:
    include_bike = bike_node_by_car is not None
    schema = _point_output_schema(include_bike)
    writer = pq.ParquetWriter(output_path, schema, compression="zstd")
    row_count = 0
    out_of_cell_count = 0
    last_cell_id = -1
    try:
        while True:
            cells = connection.execute(
                f"""
                SELECT cell_id, residents, jobs_ge1, jobs_lt1_only,
                       services, nature
                FROM _point_cells_{resolution}
                WHERE cell_id > ? ORDER BY cell_id LIMIT ?
                """,
                [last_cell_id, block_size],
            ).fetchall()
            if not cells:
                break
            cell_ids = np.asarray([row[0] for row in cells], dtype=np.int64)
            _append_nature_weights(
                connection, resolution, cell_ids, nature_spacing_m
            )
            connection.register(
                "_point_block_transfer",
                pa.table({"cell_id": pa.array(cell_ids, type=pa.int64())}),
            )
            try:
                weights = connection.execute(
                    f"""
                    SELECT w.cell_id, w.source, w.x, w.y, w.weight
                    FROM _point_weights_{resolution} w
                    JOIN _point_block_transfer b USING (cell_id)
                    ORDER BY w.cell_id, w.source, w.x, w.y
                    """
                ).fetchall()
            finally:
                connection.unregister("_point_block_transfer")
            grouped: dict[int, dict[str, list[tuple[float, float, float]]]] = (
                defaultdict(lambda: defaultdict(list))
            )
            for cell_id, source, x, y, weight in weights:
                grouped[int(cell_id)][str(source)].append(
                    (float(x), float(y), float(weight))
                )
            output_rows = []
            for cell in cells:
                cell_id = int(cell[0])
                by_source = grouped[cell_id]
                weight_arrays = {
                    source: np.asarray(
                        [value[2] for value in by_source.get(source, [])],
                        dtype=np.float64,
                    )
                    for source in ("dwellings", "premises", "services", "nature")
                }
                source = choose_weight_source(weight_arrays)
                selected_weights = by_source[source]
                weights_xy = np.asarray(
                    [(value[0], value[1]) for value in selected_weights],
                    dtype=np.float64,
                ).reshape((-1, 2))
                weights_value = np.asarray(
                    [value[2] for value in selected_weights], dtype=np.float64
                )
                point = select_representative_point(
                    node_ids=candidates,
                    node_xy=candidate_xy,
                    weights_xy=weights_xy,
                    weights=weights_value,
                    lower_xy=np.asarray(
                        [
                            (cell_id % _CELL_ID_BASE) * resolution,
                            (cell_id // _CELL_ID_BASE) * resolution,
                        ],
                        dtype=np.float64,
                    ),
                    resolution=resolution,
                )
                node_index = int(np.searchsorted(candidates, point.node_id))
                row = {
                    "cell_id": cell_id,
                    "node_id": point.node_id,
                    "x": float(candidate_xy[node_index, 0]),
                    "y": float(candidate_xy[node_index, 1]),
                    "weight_source": source,
                    "in_cell": point.in_cell,
                    "n_candidates": point.n_candidates,
                    "total_weight": point.total_weight,
                    "distance_to_weighted_centre_m":
                        point.distance_to_weighted_centre_m,
                    "crossed_by_candidate_edge": cell_id in crossed_cells,
                    "residents": bool(cell[1]),
                    "jobs_ge1": bool(cell[2]),
                    "jobs_lt1_only": bool(cell[3]),
                    "services": bool(cell[4]),
                    "nature": bool(cell[5]),
                }
                if include_bike:
                    row["bike_node_id"] = bike_node_by_car[point.node_id]
                output_rows.append(row)
                row_count += 1
                out_of_cell_count += int(not point.in_cell)
            writer.write_table(pa.Table.from_pylist(output_rows, schema=schema))
            last_cell_id = int(cells[-1][0])
    finally:
        writer.close()
    return row_count, out_of_cell_count


def _write_points_summary(
    path: Path,
    *,
    state: int,
    area: str,
    fingerprint: str,
    status: str,
    counts: dict[int, tuple[int, int]],
    timings: dict[str, float],
) -> None:
    lines = [
        "# Gridgraph points run",
        "",
        f"- State: {state}",
        f"- Area: {area}",
        f"- Status: {status}",
        f"- Fingerprint: `{fingerprint}`",
        "",
        "| Resolution | Points | `in_cell = false` |",
        "|---:|---:|---:|",
    ]
    for resolution, (total, out_of_cell) in sorted(counts.items()):
        lines.append(f"| {resolution} m | {total} | {out_of_cell} |")
    lines.extend(["", "## Stage timings", ""])
    lines.extend(
        f"- {name}: {elapsed:.3f} s" for name, elapsed in timings.items()
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _read_point_counts(outputs: dict[int, Path]) -> dict[int, tuple[int, int]]:
    result: dict[int, tuple[int, int]] = {}
    with duckdb.connect() as connection:
        for resolution, path in outputs.items():
            row = connection.execute(
                """
                SELECT count(*), count(*) FILTER (WHERE NOT in_cell)
                FROM read_parquet(?)
                """,
                [str(path)],
            ).fetchone()
            if row is None:
                raise ValueError(f"cannot count output point rows in {path}")
            result[resolution] = (int(row[0]), int(row[1]))
    return result


def run_points(
    state: int,
    area: str,
    *,
    force: bool = False,
    root: Path = Path("."),
) -> dict[str, object]:
    """Build EPSG:3035 representative points in bounded cell blocks (4.2)."""
    root = root.resolve()
    if Path(area).name != area or area in {"", ".", ".."}:
        raise ValueError(f"invalid network area: {area!r}")
    pilot = load_pilot_config(root / "config" / "pilot.yaml")
    if state not in pilot.years:
        raise ValueError(f"unsupported point state: {state}")
    network = load_network_config(root / "config" / "network.yaml")
    if state not in network.states:
        raise ValueError(f"unsupported network state: {state}")
    origins = load_origins_config(root / "config" / "origins.yaml")
    jobs = load_jobs_config(root / "config" / "jobs.yaml")
    services = load_services_config(root / "config" / "services.yaml")
    nature = load_nature_config(root / "config" / "nature.yaml")
    years = tuple(sorted(pilot.years))
    child_resolution, parent_resolution = services.resolutions_m
    resolutions = (child_resolution, parent_resolution)
    landgrid_inputs = _point_cell_inputs(
        root, years, child_resolution, parent_resolution
    )
    service_points = {
        year: _rooted_path(
            root, services.points_pattern.format(year=year)
        )
        for year in years
    }
    nature_polygons = {
        year: _rooted_path(root, nature.polygons_pattern.format(year=year))
        for year in years
    }
    manifest = load_manifest(root / "config" / "sources.yaml")
    epci_path = _manifest_path(root, manifest, jobs.geography.epci_source)
    passage_path = _manifest_path(root, manifest, jobs.geography.passage_source)
    contours_source = _find_source(manifest, nature.contours_source)
    contours_path = _rooted_path(root, contours_source.local_path)
    members = _read_epci_members(epci_path, pilot.department, jobs.geography)
    departments = sorted({commune[:2] for commune in members})
    passages = {
        year: _read_passage(
            passage_path,
            jobs.premises.vintages[year],
            jobs.geography,
            selected_communes=set(members),
        )
        for year in years
    }
    premise_sources = {
        year: [
            _rooted_path(
                root,
                origins.vintages[jobs.premises.vintages[year]]
                .parquet_pattern.format(department=department),
            )
            for department in departments
        ]
        for year in years
    }
    premise_expected = {
        year: _rooted_path(
            root, jobs.report.output_directory
        ) / jobs.premises.output_pattern.format(year=year)
        for year in years
    }
    dwelling_vintage = origins.downscale.ff_vintage
    dwelling_paths = [
        _rooted_path(
            root,
            origins.vintages[dwelling_vintage]
            .parquet_pattern.format(department=department),
        )
        for department in departments
    ]
    hybrid_paths = [
        _rooted_path(
            root,
            origins.vintages[2024]
            .parquet_pattern.format(department=department),
        )
        for department in departments
    ]
    network_directory = (
        root / pilot.paths["base"] / "network" / str(state) / area
    )
    edges_path = network_directory / "edges.parquet"
    nodes_path = network_directory / "nodes.parquet"
    outputs = {
        child_resolution: network_directory
        / network.gridgraph.points_200m_pattern,
        parent_resolution: network_directory
        / network.gridgraph.points_1000m_pattern,
    }
    marker = network_directory / network.gridgraph.checkpoint_pattern
    config_paths = [
        root / "config" / name
        for name in (
            "network.yaml",
            "pilot.yaml",
            "origins.yaml",
            "jobs.yaml",
            "services.yaml",
            "nature.yaml",
            "sources.yaml",
        )
    ]
    fingerprint_inputs = [
        *config_paths,
        epci_path,
        passage_path,
        contours_path,
        edges_path,
        nodes_path,
        *dwelling_paths,
        *hybrid_paths,
        *(path for year in years for path in premise_sources[year]),
        *premise_expected.values(),
        *service_points.values(),
        *nature_polygons.values(),
        *(
            path
            for year in years
            for resolution in resolutions
            for path in landgrid_inputs[year][resolution].values()
        ),
    ]
    fingerprint_inputs = sorted(set(fingerprint_inputs))
    missing = [path for path in fingerprint_inputs if not path.is_file()]
    if missing:
        raise FileNotFoundError(f"missing point input(s): {missing}")
    logic_functions = (
        choose_weight_source,
        select_representative_point,
        local_car_candidates,
        foot_candidates,
        nearest_bike_nodes,
        classify_dwelling,
        prepare_premises_weights,
        stage_premises,
        reconcile_premises,
        _build_point_cell_universe,
        _point_cell_inputs,
        _edge_arrays,
        _candidate_coordinates,
        _create_candidate_edge_lines,
        _candidate_edge_crossings,
        _append_nature_weights,
        _load_nature_boundaries,
        _stage_premises_weights,
        _stage_occupied_dwelling_locations,
        _build_point_weights,
        _point_output_schema,
        _write_point_resolution,
        _write_points_summary,
        run_points,
    )
    logic = b"\n".join(
        inspect.getsource(function).encode("utf-8")
        for function in logic_functions
    )
    fingerprint = point_fingerprint(fingerprint_inputs, logic)
    log_directory = _rooted_path(root, jobs.report.logs_directory)
    run_date = date.today().isoformat()
    log_path = log_directory / f"{run_date}_gridgraph_points.log"
    summary_path = log_directory / f"{run_date}_gridgraph_points_summary.md"
    _append_point_stage_log(
        log_path, f"Started points state={state} area={area} force={force}"
    )
    if not force and checkpoint_matches(marker, fingerprint, outputs.values()):
        counts = _read_point_counts(outputs)
        _append_point_stage_log(log_path, "Checkpoint matched; skipped")
        _write_points_summary(
            summary_path,
            state=state,
            area=area,
            fingerprint=fingerprint,
            status="skipped",
            counts=counts,
            timings={},
        )
        return {
            "skipped": True,
            "outputs": outputs,
            "counts": counts,
            "fingerprint": fingerprint,
            "summary": summary_path,
        }

    interim_directory = _rooted_path(root, pilot.paths["interim"])
    interim_directory.mkdir(parents=True, exist_ok=True)
    network_directory.mkdir(parents=True, exist_ok=True)
    timings: dict[str, float] = {}
    counts: dict[int, tuple[int, int]] = {}
    with tempfile.TemporaryDirectory(
        prefix="gridgraph_points_", dir=interim_directory
    ) as working_directory:
        working = Path(working_directory)
        connection = duckdb.connect()
        try:
            connection.execute("SET temp_directory = ?", [str(working)])
            connection.execute("LOAD spatial")
            _, elapsed = _run_point_stage(
                log_path,
                "cell universe",
                lambda: _build_point_cell_universe(
                    connection,
                    years,
                    resolutions,
                    landgrid_inputs,
                    services.scenario,
                ),
            )
            timings["cell universe"] = elapsed

            def build_candidates() -> CandidatePointData:
                car_from, car_to, highways, motorroad = _edge_arrays(
                    connection,
                    edges_path,
                    "car",
                    network.gridgraph.local_car_candidate_classes,
                )
                if highways is None or motorroad is None:
                    raise ValueError("car candidate edge columns are missing")
                car_nodes = local_car_candidates(
                    car_from,
                    car_to,
                    highways,
                    motorroad,
                    allowed_classes=network.gridgraph.local_car_candidate_classes,
                )
                foot_from, foot_to, _, _ = _edge_arrays(
                    connection, edges_path, "foot"
                )
                foot_nodes = foot_candidates(foot_from, foot_to)
                bike_from, bike_to, _, _ = _edge_arrays(
                    connection, edges_path, "bike"
                )
                bike_nodes = _largest_component(
                    bike_from, bike_to, weak=False
                )
                for mode, node_ids in (
                    ("car", car_nodes),
                    ("foot", foot_nodes),
                    ("bike", bike_nodes),
                ):
                    _register_candidate_nodes(connection, mode, node_ids)
                car_xy = _candidate_coordinates(
                    connection, nodes_path, "car", car_nodes
                )
                foot_xy = _candidate_coordinates(
                    connection, nodes_path, "foot", foot_nodes
                )
                bike_xy = _candidate_coordinates(
                    connection, nodes_path, "bike", bike_nodes
                )
                _create_candidate_edge_lines(
                    connection,
                    edges_path,
                    nodes_path,
                    "car",
                    network.gridgraph.local_car_candidate_classes,
                )
                _create_candidate_edge_lines(
                    connection, edges_path, nodes_path, "foot"
                )
                bike_for_car = nearest_bike_nodes(
                    car_nodes, car_xy, bike_nodes, bike_xy
                )
                return CandidatePointData(
                    car_ids=car_nodes,
                    car_xy=car_xy,
                    foot_ids=foot_nodes,
                    foot_xy=foot_xy,
                    bike_for_car=bike_for_car,
                )

            candidates, elapsed = _run_point_stage(
                log_path, "candidate components and coordinates", build_candidates
            )
            timings["candidate components and coordinates"] = elapsed
            candidate_data = candidates

            def prepare_weights() -> None:
                staged_premises = {}
                for year in years:
                    staged_premises[year], premise_elapsed = _run_point_stage(
                        log_path,
                        f"premises weights {year}",
                        lambda year=year: _stage_premises_weights(
                            working,
                            year,
                            premise_sources[year],
                            passages[year],
                            members,
                            jobs.premises,
                            premise_expected[year],
                            child_resolution,
                        ),
                    )
                    timings[f"premises weights {year}"] = premise_elapsed
                _stage_occupied_dwelling_locations(
                    connection,
                    dwelling_paths,
                    hybrid_paths,
                    origins,
                    dwelling_vintage,
                    resolutions,
                )
                _build_point_weights(
                    connection,
                    years,
                    resolutions,
                    service_points,
                    staged_premises,
                )
                _load_nature_boundaries(
                    connection,
                    years,
                    nature_polygons,
                    contours_path,
                    pilot.department,
                    pilot.halo_km,
                    nature.clip_tolerance_m,
                )

            _, elapsed = _run_point_stage(
                log_path, "dwellings, premises and service weights", prepare_weights
            )
            timings["dwellings, premises and service weights"] = elapsed

            def write_outputs() -> None:
                crossed = {}
                for resolution, mode in (
                    (child_resolution, "foot"),
                    (parent_resolution, "car"),
                ):
                    crossed[resolution] = _candidate_edge_crossings(
                        connection, resolution, mode
                    )
                temporary_outputs = {
                    resolution: working / outputs[resolution].name
                    for resolution in resolutions
                }
                counts[child_resolution] = _write_point_resolution(
                    connection,
                    resolution=child_resolution,
                    block_size=network.gridgraph.cell_block_size,
                    candidates=candidate_data.foot_ids,
                    candidate_xy=candidate_data.foot_xy,
                    crossed_cells=crossed[child_resolution],
                    nature_spacing_m=nature.access_spacing_m,
                    output_path=temporary_outputs[child_resolution],
                )
                bike_map = dict(
                    zip(
                        candidate_data.car_ids.tolist(),
                        candidate_data.bike_for_car.tolist(),
                        strict=True,
                    )
                )
                counts[parent_resolution] = _write_point_resolution(
                    connection,
                    resolution=parent_resolution,
                    block_size=network.gridgraph.cell_block_size,
                    candidates=candidate_data.car_ids,
                    candidate_xy=candidate_data.car_xy,
                    crossed_cells=crossed[parent_resolution],
                    nature_spacing_m=nature.access_spacing_m,
                    output_path=temporary_outputs[parent_resolution],
                    bike_node_by_car=bike_map,
                )
                for resolution in resolutions:
                    temporary_outputs[resolution].replace(outputs[resolution])

            _, elapsed = _run_point_stage(
                log_path, "point selection and writes", write_outputs
            )
            timings["point selection and writes"] = elapsed
        finally:
            connection.close()
    _, elapsed = _run_point_stage(
        log_path,
        "checkpoint",
        lambda: write_point_checkpoint(marker, fingerprint, outputs.values()),
    )
    timings["checkpoint"] = elapsed
    _write_points_summary(
        summary_path,
        state=state,
        area=area,
        fingerprint=fingerprint,
        status="written",
        counts=counts,
        timings=timings,
    )
    return {
        "skipped": False,
        "outputs": outputs,
        "counts": counts,
        "fingerprint": fingerprint,
        "timings": timings,
        "summary": summary_path,
    }


def main(argv: list[str] | None = None, *, root: Path | None = None) -> int:
    """Build section 4.2 point files or check their graph membership."""
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("check", help="check point nodes in rebuilt graphs")
    check.add_argument("--points-200m", type=Path, required=True)
    check.add_argument("--points-1000m", type=Path, required=True)
    check.add_argument("--graph-directory", type=Path, required=True)
    points = commands.add_parser("points", help="build representative point files")
    points.add_argument("--state", type=int, required=True)
    points.add_argument("--area", required=True)
    points.add_argument("--force", action="store_true")
    args = parser.parse_args(argv)
    if args.command == "points":
        result = run_points(
            args.state, args.area, force=args.force, root=root or Path.cwd()
        )
        status = "skipped" if result["skipped"] else "written"
        for resolution, (count, outside) in sorted(result["counts"].items()):
            print(
                f"{resolution} m: {count} points, "
                f"{outside} with in_cell=false"
            )
        print(f"points: {status}; summary: {result.get('summary', 'checkpoint')}")
        return 0
    counts = check_point_graph_membership(
        args.points_200m, args.points_1000m, args.graph_directory
    )
    for mode, count in counts.items():
        print(f"{mode}: {count} unique point nodes present")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
