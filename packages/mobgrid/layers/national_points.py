"""Assemble and validate the national representative points (section 4.2)."""

from __future__ import annotations

import argparse
import inspect
import json
import tempfile
import time
from collections.abc import Sequence
from datetime import date
from pathlib import Path

from common.areas import area_root, metropolitan_departments, resolve_area
from common.config import load_pilot_config
from common.duckdb_io import open_connection
from common.fileio import replace_with_retry

from mobgrid.layers.gridgraph import (
    _sql_path,
    checkpoint_matches,
    point_fingerprint,
    write_point_checkpoint,
)
from mobgrid.osm.config import load_network_config


def _area_files(
    root: Path,
    state: int,
    departments: Sequence[str],
) -> tuple[dict[int, list[Path]], dict[int, list[Path]], list[Path]]:
    pilot = load_pilot_config(root / "config" / "pilot.yaml")
    settings = load_network_config(root / "config" / "network.yaml").gridgraph
    names = {
        200: (settings.points_200m_pattern, settings.points_200m_dropped_pattern),
        1000: (settings.points_1000m_pattern, settings.points_1000m_dropped_pattern),
    }
    points = {resolution: [] for resolution in names}
    dropped = {resolution: [] for resolution in names}
    markers = []
    for department in departments:
        spec = resolve_area(f"d{department}", root)
        directory = (
            area_root(spec, root)
            / pilot.paths["base"]
            / "network"
            / str(state)
            / "national"
            / "core"
        )
        outputs = []
        for resolution, (point_name, dropped_name) in names.items():
            point, missing = directory / point_name, directory / dropped_name
            points[resolution].append(point)
            dropped[resolution].append(missing)
            outputs.extend((point, missing))
        marker = directory / settings.checkpoint_pattern
        if not marker.is_file():
            raise FileNotFoundError(f"area point checkpoint missing: {marker}")
        data = json.loads(marker.read_text(encoding="utf-8"))
        fingerprint = data.get("fingerprint")
        if not isinstance(fingerprint, str) or not checkpoint_matches(
            marker, fingerprint, outputs
        ):
            raise ValueError(f"area point checkpoint does not match outputs: {marker}")
        markers.append(marker)
    return points, dropped, markers


def assemble(
    state: int,
    *,
    root: Path = Path("."),
    departments: Sequence[str] | None = None,
) -> dict[str, object]:
    """Union core points and audit inhabited/flagged cells at 200 m and 1 km."""
    root = root.resolve()
    pilot = load_pilot_config(root / "config" / "pilot.yaml")
    network = load_network_config(root / "config" / "network.yaml")
    if state not in pilot.years or state not in network.states:
        raise ValueError(f"unsupported state: {state}")
    codes = tuple(metropolitan_departments() if departments is None else departments)
    if not codes or len(codes) != len(set(codes)):
        raise ValueError("departments must be nonempty and unique")
    started = time.perf_counter()
    log_dir = root / network.gridgraph.car_grid_log_directory
    log_dir.mkdir(parents=True, exist_ok=True)
    log = log_dir / f"{date.today()}_national_points_{state}.log"
    summary = log_dir / f"{date.today()}_national_points_{state}_summary.md"
    status = "failed"
    detail = ""
    counts: dict[int, tuple[int, int]] = {}
    try:
        points, dropped, markers = _area_files(root, state, codes)
        base = root / pilot.paths["base"] / "national" / str(state)
        settings = network.gridgraph
        destinations = base / "destinations.parquet"
        origins = {
            200: base / "origins_200m.parquet",
            1000: base / "origins_1km.parquet",
        }
        output = {
            200: (
                base / settings.points_200m_pattern,
                base / settings.points_200m_dropped_pattern,
            ),
            1000: (
                base / settings.points_1000m_pattern,
                base / settings.points_1000m_dropped_pattern,
            ),
        }
        inputs = [
            root / "config" / "network.yaml",
            root / "config" / "pilot.yaml",
            destinations,
            *origins.values(),
            *markers,
            *(path for paths in points.values() for path in paths),
            *(path for paths in dropped.values() for path in paths),
            Path(inspect.getfile(assemble)),
        ]
        missing = [path for path in inputs if not path.is_file()]
        if missing:
            raise FileNotFoundError(f"national point input missing: {missing[0]}")
        fingerprint = point_fingerprint(inputs, f"national-points:{state}".encode())
        outputs = [path for pair in output.values() for path in pair]
        marker = base / ".national_points.checkpoint.json"
        if checkpoint_matches(marker, fingerprint, outputs):
            status = "skipped"
        else:
            marker.unlink(missing_ok=True)
            base.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(
                prefix=".national-points-", dir=base
            ) as tmp:
                temporary = Path(tmp)
                with open_connection() as connection:
                    for resolution, (point_path, dropped_path) in output.items():
                        for table, paths in (
                            ("area_points", points[resolution]),
                            ("area_dropped", dropped[resolution]),
                        ):
                            files = ", ".join(f"'{_sql_path(path)}'" for path in paths)
                            connection.execute(
                                f"CREATE OR REPLACE TEMP VIEW {table} AS "
                                f"SELECT * FROM read_parquet([{files}])"
                            )
                        invalid = connection.execute("""
                            SELECT count(*) FROM (
                                SELECT cell_id, core FROM area_points
                                UNION ALL SELECT cell_id, core FROM area_dropped
                            ) WHERE cell_id IS NULL OR core IS DISTINCT FROM TRUE
                        """).fetchone()[0]
                        duplicates = connection.execute("""
                            SELECT count(*) FROM (
                                SELECT cell_id FROM (
                                    SELECT cell_id FROM area_points
                                    UNION ALL SELECT cell_id FROM area_dropped
                                ) GROUP BY cell_id HAVING count(*) <> 1
                            )
                        """).fetchone()[0]
                        if invalid or duplicates:
                            raise ValueError(
                                f"{resolution} m: invalid core rows {invalid}; "
                                f"duplicate cells {duplicates}"
                            )
                        resident = "ind" if resolution == 200 else "individuals"
                        missing_count = connection.execute(
                            f"""
                            WITH required AS (
                                SELECT cell_id FROM read_parquet(?)
                                WHERE coalesce({resident}, 0) > 0
                                UNION
                                SELECT cell_id FROM read_parquet(?)
                                WHERE res = ? AND flags <> 0
                            ), available AS (
                                SELECT cell_id FROM area_points
                                UNION ALL SELECT cell_id FROM area_dropped
                            )
                            SELECT count(*) FROM required
                            ANTI JOIN available USING (cell_id)
                        """,
                            [str(origins[resolution]), str(destinations), resolution],
                        ).fetchone()[0]
                        if missing_count:
                            raise ValueError(
                                f"{resolution} m: {missing_count} required cells "
                                "missing from both points and dropped cells"
                            )
                        counts[resolution] = tuple(
                            int(
                                connection.execute(
                                    f"SELECT count(*) FROM {table}"
                                ).fetchone()[0]
                            )
                            for table in ("area_points", "area_dropped")
                        )
                        for table, target in (
                            ("area_points", point_path),
                            ("area_dropped", dropped_path),
                        ):
                            connection.execute(
                                f"COPY (SELECT * FROM {table} ORDER BY cell_id) TO ? "
                                "(FORMAT PARQUET, COMPRESSION ZSTD)",
                                [str(temporary / target.name)],
                            )
                if point_fingerprint(inputs, f"national-points:{state}".encode()) != (
                    fingerprint
                ):
                    raise ValueError("national point inputs changed during assembly")
                for target in outputs:
                    replace_with_retry(temporary / target.name, target)
            write_point_checkpoint(marker, fingerprint, outputs)
            status = "written"
        return {"status": status, "counts": counts, "summary": summary}
    except Exception as error:
        detail = f"{type(error).__name__}: {error}"
        raise
    finally:
        elapsed = time.perf_counter() - started
        message = f"{state}: {status}; {elapsed:.3f} s; {detail or 'no warnings'}"
        with log.open("a", encoding="utf-8") as stream:
            stream.write(message + "\n")
        summary.write_text(
            f"# National points {state}\n\n- Status: {status}\n"
            f"- Areas: {len(codes)}\n- Counts (points, dropped): {counts}\n"
            f"- Seconds: {elapsed:.3f}\n- Warning: {detail or 'none'}\n",
            encoding="utf-8",
        )


def main(argv: list[str] | None = None) -> int:
    """Assemble national point outputs for a state."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", required=True, type=int)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    args = parser.parse_args(argv)
    result = assemble(args.state, root=args.root)
    print(f"national points: {result['status']}; summary: {result['summary']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
