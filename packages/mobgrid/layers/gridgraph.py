"""Grid graph construction for sections 4.2 and 8.3."""

from __future__ import annotations

import argparse
import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Collection, Mapping

import duckdb
import numpy as np
import numpy.typing as npt
import shapely
from landgrid.jobs.controls import PremisesConfig
from landgrid.jobs.ff_premises import stage_premises
from numba import njit

from mobgrid.graph.build import _read_point_nodes
from mobgrid.graph.csr import GRAPH_BUILD_VERSION
from mobgrid.osm.edges import _strongly_connected_components


@dataclass(frozen=True)
class RepresentativePoint:
    """Selected network node and diagnostics; distances are metres (4.2)."""

    node_id: int
    in_cell: bool
    n_candidates: int
    total_weight: float
    distance_to_weighted_centre_m: float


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
    """Return nodes in the largest uncontracted foot component (section 4.2)."""
    return _largest_component(from_ids, to_ids, weak=True)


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


def main(argv: list[str] | None = None) -> int:
    """Check graph membership for section 4.2 point files."""
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("check", help="check point nodes in rebuilt graphs")
    check.add_argument("--points-200m", type=Path, required=True)
    check.add_argument("--points-1000m", type=Path, required=True)
    check.add_argument("--graph-directory", type=Path, required=True)
    args = parser.parse_args(argv)
    counts = check_point_graph_membership(
        args.points_200m, args.points_1000m, args.graph_directory
    )
    for mode, count in counts.items():
        print(f"{mode}: {count} unique point nodes present")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
