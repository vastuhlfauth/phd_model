"""Build core-owned transit points and assemble them nationally (section 4.2)."""

from __future__ import annotations

import argparse
import inspect
import json
import tempfile
import time
from collections.abc import Sequence
from datetime import date
from pathlib import Path

import duckdb
import pyarrow.parquet as pq
import yaml
from acquire.manifest import load_manifest
from common.areas import area_root, metropolitan_departments, resolve_area
from common.config import load_pilot_config
from common.fileio import replace_with_retry
from landgrid.destinations import _create_boundary
from landgrid.nature.config import load_nature_config
from landgrid.nature.pipeline import _find_source
from pydantic import BaseModel, ConfigDict, field_validator

from mobgrid.layers import gridgraph, national_graphs
from mobgrid.osm.config import load_network_config


class NationalNetworkFiles(BaseModel):
    """Names of the national network's checkpointed products."""

    model_config = ConfigDict(extra="forbid")
    transit_points_file: str
    area_transit_checkpoint: str
    national_transit_checkpoint: str
    national_bridges_file: str
    national_bridges_checkpoint: str

    @field_validator("*")
    @classmethod
    def filename_only(cls, value: str) -> str:
        if not value or Path(value).name != value or value in {".", ".."}:
            raise ValueError(f"expected a filename, got {value!r}")
        return value


def load_files(root: Path) -> NationalNetworkFiles:
    return NationalNetworkFiles.model_validate(
        yaml.safe_load(
            (root / "config" / "national_network.yaml").read_text(encoding="utf-8")
        )
    )


def _check_marker(marker: Path, outputs: Sequence[Path]) -> None:
    if not marker.is_file():
        raise FileNotFoundError(f"checkpoint missing: {marker}")
    fingerprint = json.loads(marker.read_text(encoding="utf-8")).get("fingerprint")
    if not isinstance(fingerprint, str) or not gridgraph.checkpoint_matches(
        marker, fingerprint, outputs
    ):
        raise ValueError(f"checkpoint incomplete or stale: {marker}")


def area(
    state: int, *, root: Path = Path("."), repo_root: Path
) -> dict[str, object]:
    """Generate transit points only in empty core cells using the halo network."""
    root = root.resolve()
    pilot = load_pilot_config(root / "config" / "pilot.yaml")
    network = load_network_config(root / "config" / "network.yaml")
    files = load_files(root)
    if state not in pilot.years or state not in network.states:
        raise ValueError(f"unsupported state: {state}")
    settings = network.gridgraph
    base = root / pilot.paths["base"] / "network" / str(state) / "national"
    core = base / "core"
    point_outputs = [
        core / name
        for name in (
            settings.points_200m_pattern,
            settings.points_1000m_pattern,
            settings.points_200m_dropped_pattern,
            settings.points_1000m_dropped_pattern,
        )
    ]
    point_marker = core / settings.checkpoint_pattern
    output = core / files.transit_points_file
    marker = core / files.area_transit_checkpoint
    logs = root / settings.car_grid_log_directory
    logs.mkdir(parents=True, exist_ok=True)
    log = logs / f"{date.today()}_transit_points_{state}.log"
    summary = logs / f"{date.today()}_transit_points_{state}_summary.md"
    started = time.perf_counter()
    status, detail, count = "failed", "", 0
    inputs: list[Path] = []
    try:
        _check_marker(point_marker, point_outputs)
        national = repo_root.resolve() / pilot.paths["base"] / "national" / str(state)
        national_points = [national / path.name for path in point_outputs]
        national_marker = national / ".national_points.checkpoint.json"
        _check_marker(national_marker, national_points)
        manifest_path = root / "config" / "sources.yaml"
        nature_path = root / "config" / "nature.yaml"
        manifest = load_manifest(manifest_path)
        nature = load_nature_config(nature_path)
        contours = root / _find_source(manifest, nature.contours_source).local_path
        edges, nodes = base / "edges.parquet", base / "nodes.parquet"
        inputs = [
            edges,
            nodes,
            contours,
            point_marker,
            *point_outputs,
            national_marker,
            *national_points,
            manifest_path,
            nature_path,
            root / "config" / "pilot.yaml",
            root / "config" / "network.yaml",
            root / "config" / "national_network.yaml",
            Path(inspect.getfile(area)),
            Path(inspect.getfile(national_graphs)),
            Path(inspect.getfile(gridgraph)),
        ]
        missing = [p for p in inputs if not p.is_file()]
        if missing:
            raise FileNotFoundError(f"transit input missing: {missing[0]}")
        fingerprint = gridgraph.point_fingerprint(inputs, f"transit:{state}".encode())
        if gridgraph.checkpoint_matches(marker, fingerprint, [output]):
            status = "skipped"
        else:
            marker.unlink(missing_ok=True)
            core.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(prefix=".transit-", dir=core) as tmp:
                work = Path(tmp)
                occupied = work / "occupied.parquet"
                result = work / files.transit_points_file
                with duckdb.connect() as connection:
                    connection.execute("LOAD spatial")
                    _create_boundary(connection, contours, pilot.department)
                    point_path = gridgraph._sql_path(point_outputs[1])
                    dropped_path = gridgraph._sql_path(point_outputs[3])
                    national_point_path = gridgraph._sql_path(national_points[1])
                    national_dropped_path = gridgraph._sql_path(national_points[3])
                    occupied_path = gridgraph._sql_path(occupied)
                    connection.execute(f"""
                        COPY (SELECT cell_id FROM read_parquet('{point_path}')
                              UNION SELECT cell_id FROM read_parquet('{dropped_path}')
                              UNION SELECT cell_id
                                    FROM read_parquet('{national_point_path}')
                              UNION SELECT cell_id
                                    FROM read_parquet('{national_dropped_path}'))
                        TO '{occupied_path}' (FORMAT PARQUET)
                    """)
                    national_graphs._build_core_transit(
                        connection,
                        edges,
                        nodes,
                        occupied,
                        result,
                        1000,
                        settings.local_car_candidate_classes,
                    )
                if gridgraph.point_fingerprint(inputs, f"transit:{state}".encode()) != (
                    fingerprint
                ):
                    raise ValueError("transit inputs changed during construction")
                replace_with_retry(result, output)
            gridgraph.write_point_checkpoint(marker, fingerprint, [output])
            status = "written"
        count = pq.ParquetFile(output).metadata.num_rows
        return {"status": status, "count": count, "summary": summary}
    except Exception as error:
        detail = f"{type(error).__name__}: {error}"
        raise
    finally:
        elapsed = time.perf_counter() - started
        with log.open("a", encoding="utf-8") as stream:
            stream.write(f"{status}; {count} points; {elapsed:.3f} s; {detail}\n")
        summary.write_text(
            f"# Core transit points {state}\n\n- Status: {status}\n- Count: {count}\n"
            f"- Seconds: {elapsed:.3f}\n- Warnings: {detail or 'none'}\n"
            f"- Inputs: {', '.join(map(str, inputs))}\n- Output: {output}\n",
            encoding="utf-8",
        )


def assemble(
    state: int,
    *,
    root: Path = Path("."),
    departments: Sequence[str] | None = None,
) -> dict[str, object]:
    """Union unique, unoccupied core transit cells from all areas."""
    root = root.resolve()
    pilot = load_pilot_config(root / "config" / "pilot.yaml")
    network = load_network_config(root / "config" / "network.yaml")
    files = load_files(root)
    if state not in pilot.years or state not in network.states:
        raise ValueError(f"unsupported state: {state}")
    codes = tuple(metropolitan_departments() if departments is None else departments)
    if not codes or len(codes) != len(set(codes)):
        raise ValueError("departments must be nonempty and unique")
    settings = network.gridgraph
    national = root / pilot.paths["base"] / "national" / str(state)
    output = national / files.transit_points_file
    marker = national / files.national_transit_checkpoint
    logs = root / settings.car_grid_log_directory
    logs.mkdir(parents=True, exist_ok=True)
    log = logs / f"{date.today()}_national_transit_{state}.log"
    summary = logs / f"{date.today()}_national_transit_{state}_summary.md"
    status, detail, count = "failed", "", 0
    started = time.perf_counter()
    inputs: list[Path] = []
    try:
        point_marker = national / ".national_points.checkpoint.json"
        points = [
            national / name
            for name in (
                settings.points_200m_pattern,
                settings.points_1000m_pattern,
                settings.points_200m_dropped_pattern,
                settings.points_1000m_dropped_pattern,
            )
        ]
        _check_marker(point_marker, points)
        paths, markers = [], []
        for code in codes:
            base = area_root(resolve_area(f"d{code}", root), root)
            core = (
                base
                / pilot.paths["base"]
                / "network"
                / str(state)
                / "national"
                / "core"
            )
            path, area_marker = (
                core / files.transit_points_file,
                core / files.area_transit_checkpoint,
            )
            _check_marker(area_marker, [path])
            paths.append(path)
            markers.append(area_marker)
        inputs = [
            *points,
            point_marker,
            *paths,
            *markers,
            root / "config" / "national_network.yaml",
            Path(inspect.getfile(assemble)),
        ]
        fingerprint = gridgraph.point_fingerprint(
            inputs, f"national-transit:{state}".encode()
        )
        if gridgraph.checkpoint_matches(marker, fingerprint, [output]):
            status = "skipped"
        else:
            marker.unlink(missing_ok=True)
            national.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(
                prefix=".national-transit-", dir=national
            ) as tmp:
                temporary = Path(tmp) / files.transit_points_file
                with duckdb.connect() as connection:
                    connection.execute(
                        "CREATE TEMP VIEW transit AS SELECT * FROM read_parquet("
                        + "["
                        + ", ".join(f"'{gridgraph._sql_path(p)}'" for p in paths)
                        + "])"
                    )
                    invalid, duplicate = connection.execute("""
                        SELECT count(*) FILTER (
                            WHERE cell_id IS NULL OR core IS DISTINCT FROM TRUE
                        ), count(*) - count(DISTINCT cell_id) FROM transit
                    """).fetchone()
                    if invalid or duplicate:
                        raise ValueError(
                            f"invalid core rows {invalid}; duplicate cells {duplicate}"
                        )
                    occupied = connection.execute(
                        """
                        SELECT count(*) FROM transit t
                        WHERE EXISTS (SELECT 1 FROM read_parquet(?) p
                                      WHERE p.cell_id=t.cell_id)
                           OR EXISTS (SELECT 1 FROM read_parquet(?) p
                                      WHERE p.cell_id=t.cell_id)
                    """,
                        [str(points[1]), str(points[3])],
                    ).fetchone()[0]
                    if occupied:
                        raise ValueError(
                            f"{occupied} occupied cells have transit points"
                        )
                    connection.execute(
                        "COPY (SELECT * FROM transit ORDER BY cell_id) TO ? "
                        "(FORMAT PARQUET, COMPRESSION ZSTD)",
                        [str(temporary)],
                    )
                if (
                    gridgraph.point_fingerprint(
                        inputs, f"national-transit:{state}".encode()
                    )
                    != fingerprint
                ):
                    raise ValueError("national transit inputs changed during assembly")
                replace_with_retry(temporary, output)
            gridgraph.write_point_checkpoint(marker, fingerprint, [output])
            status = "written"
        count = pq.ParquetFile(output).metadata.num_rows
        return {"status": status, "count": count, "summary": summary}
    except Exception as error:
        detail = f"{type(error).__name__}: {error}"
        raise
    finally:
        elapsed = time.perf_counter() - started
        with log.open("a", encoding="utf-8") as stream:
            stream.write(f"{status}; {count} points; {elapsed:.3f} s; {detail}\n")
        summary.write_text(
            f"# National transit points {state}\n\n- Status: {status}\n"
            f"- Areas: {len(codes)}\n- Count: {count}\n- Seconds: {elapsed:.3f}\n"
            f"- Warnings: {detail or 'none'}\n- Inputs: {', '.join(map(str, inputs))}\n"
            f"- Output: {output}\n",
            encoding="utf-8",
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("area", "assemble"))
    parser.add_argument("--state", type=int, required=True)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--repo-root", type=Path)
    args = parser.parse_args(argv)
    if args.command == "area" and args.repo_root is None:
        parser.error("area requires --repo-root")
    result = (
        area(args.state, root=args.root, repo_root=args.repo_root)
        if args.command == "area"
        else assemble(args.state, root=args.root)
    )
    print(f"transit points: {result['status']}; summary: {result['summary']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
