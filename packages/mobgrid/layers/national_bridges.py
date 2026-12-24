"""Assemble directed core-ramp bridge links nationally (section 8.5)."""

from __future__ import annotations

import argparse
import inspect
import tempfile
import time
from collections.abc import Sequence
from datetime import date
from pathlib import Path

import pyarrow.parquet as pq
from common.areas import area_root, metropolitan_departments, resolve_area
from common.config import load_pilot_config
from common.duckdb_io import open_connection
from common.fileio import replace_with_retry

from mobgrid.layers import gridgraph
from mobgrid.layers.national_transit import _check_marker, load_files
from mobgrid.osm.config import load_network_config


def assemble(
    state: int,
    *,
    root: Path = Path("."),
    input_root: Path | None = None,
    departments: Sequence[str] | None = None,
    scenario: str = "baseline",
) -> dict[str, object]:
    """Union directed bridges; retain the fastest path per key, in seconds."""
    root = root.resolve()
    input_root = (input_root or root).resolve()
    pilot = load_pilot_config(input_root / "config" / "pilot.yaml")
    network = load_network_config(input_root / "config" / "network.yaml")
    files = load_files(input_root)
    if state not in pilot.years or state not in network.states:
        raise ValueError(f"unsupported state: {state}")
    if scenario not in ("baseline", "cap45"):
        raise ValueError("bridge scenario must be baseline or cap45")
    codes = tuple(metropolitan_departments() if departments is None else departments)
    if not codes or len(codes) != len(set(codes)):
        raise ValueError("departments must be nonempty and unique")
    scope = (
        f"partial rehearsal ({', '.join(f'd{code}' for code in codes)})"
        if set(codes) != set(metropolitan_departments())
        else "all metropolitan departments"
    )
    settings = network.gridgraph
    national = root / pilot.paths["base"] / "national" / str(state)
    if scenario == "cap45":
        national = national / "scenario=cap45"
    output = national / files.national_bridges_file
    marker = national / files.national_bridges_checkpoint
    logs = root / settings.car_grid_log_directory
    logs.mkdir(parents=True, exist_ok=True)
    label = "" if scenario == "baseline" else "_cap45"
    log = logs / f"{date.today()}_national_bridges{label}_{state}.log"
    summary = logs / f"{date.today()}_national_bridges{label}_{state}_summary.md"
    status, detail, count, duplicates = "failed", "", 0, 0
    started = time.perf_counter()
    inputs: list[Path] = []
    try:
        paths, markers, checkpoint_outputs = [], [], []
        for code in codes:
            area = area_root(
                resolve_area(f"d{code}", input_root), input_root
            )
            area_name = "national" if scenario == "baseline" else "scenario=cap45"
            base = area / pilot.paths["base"] / "network" / str(state) / area_name
            outputs = [
                base / settings.trunk_connectors_pattern,
                base / settings.trunk_connector_unreached_pattern,
                base / settings.trunk_bridges_pattern,
            ]
            if scenario == "baseline":
                area_marker = (
                    area
                    / pilot.paths["interim"]
                    / "network"
                    / str(state)
                    / "national"
                    / settings.trunk_connector_checkpoint_pattern
                )
                _check_marker(area_marker, outputs)
            else:
                from mobgrid.layers.cap45_pipeline import (
                    validate_cap45_layers,
                )

                validate_cap45_layers(area, state, "national")
                area_marker = (
                    area
                    / pilot.paths["interim"]
                    / "network"
                    / str(state)
                    / "scenario=cap45"
                    / ".cap45_layers.checkpoint.json"
                )
            paths.append(outputs[2])
            markers.append(area_marker)
            checkpoint_outputs.extend(outputs)
        inputs = [
            *checkpoint_outputs,
            *markers,
            input_root / "config" / "network.yaml",
            input_root / "config" / "national_network.yaml",
            Path(inspect.getfile(assemble)),
        ]
        signature = f"national-bridges:{scenario}:{state}".encode()
        fingerprint = gridgraph.point_fingerprint(inputs, signature)
        total = sum(pq.ParquetFile(path).metadata.num_rows for path in paths)
        if gridgraph.checkpoint_matches(marker, fingerprint, [output]):
            status = "skipped"
        else:
            marker.unlink(missing_ok=True)
            national.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(prefix=".bridges-", dir=national) as tmp:
                temporary = Path(tmp) / files.national_bridges_file
                with open_connection() as connection:
                    paths_sql = ", ".join(f"'{gridgraph._sql_path(p)}'" for p in paths)
                    connection.execute(
                        "CREATE TEMP VIEW bridges AS "
                        f"SELECT * FROM read_parquet([{paths_sql}])"
                    )
                    invalid = connection.execute("""
                        SELECT count(*) FROM bridges
                        WHERE from_node_id IS NULL OR to_node_id IS NULL
                           OR time_ff_s IS NULL OR NOT isfinite(time_ff_s)
                           OR time_ff_s < 0
                    """).fetchone()[0]
                    if invalid:
                        raise ValueError(
                            f"{invalid} bridge rows have invalid keys or times"
                        )
                    columns = [
                        row[0]
                        for row in connection.execute("DESCRIBE bridges").fetchall()
                    ]
                    priority = [
                        "time_ff_s",
                        "distance_m",
                        "energy_kj",
                        "classes",
                        "capacity_vph",
                    ]
                    order = priority + sorted(
                        c
                        for c in columns
                        if c not in {*priority, "from_node_id", "to_node_id"}
                    )
                    order_sql = ", ".join(
                        '"' + name.replace('"', '""') + '" NULLS LAST' for name in order
                    )
                    connection.execute(f"""
                        COPY (SELECT * EXCLUDE (rank) FROM (
                            SELECT *, row_number() OVER (
                                PARTITION BY from_node_id, to_node_id
                                ORDER BY {order_sql}
                            ) AS rank FROM bridges
                        ) WHERE rank=1 ORDER BY from_node_id, to_node_id)
                        TO '{gridgraph._sql_path(temporary)}'
                        (FORMAT PARQUET, COMPRESSION ZSTD)
                    """)
                if gridgraph.point_fingerprint(inputs, signature) != fingerprint:
                    raise ValueError("bridge inputs changed during assembly")
                replace_with_retry(temporary, output)
            gridgraph.write_point_checkpoint(marker, fingerprint, [output])
            status = "written"
        count = pq.ParquetFile(output).metadata.num_rows
        duplicates = total - count
        return {
            "status": status,
            "count": count,
            "duplicates": duplicates,
            "summary": summary,
        }
    except Exception as error:
        detail = f"{type(error).__name__}: {error}"
        raise
    finally:
        elapsed = time.perf_counter() - started
        with log.open("a", encoding="utf-8") as stream:
            stream.write(f"{status}; {count} bridges; {elapsed:.3f} s; {detail}\n")
        summary.write_text(
            f"# National bridges {scenario} {state}\n\n"
            f"- Status: {status}\n- Scope: {scope}\n- Areas: {len(codes)}\n"
            f"- Bridges: {count}\n- Duplicate keys: {duplicates}\n"
            f"- Seconds: {elapsed:.3f}\n- Warnings: {detail or 'none'}\n"
            f"- Inputs: {', '.join(map(str, inputs))}\n- Output: {output}\n",
            encoding="utf-8",
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=int, required=True)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument(
        "--scenario", choices=("baseline", "cap45"), default="baseline"
    )
    args = parser.parse_args(argv)
    result = assemble(args.state, root=args.root, scenario=args.scenario)
    print(f"national bridges: {result['status']}; summary: {result['summary']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
