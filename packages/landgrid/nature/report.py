"""Render the section 7.4 two-state nature report."""

from __future__ import annotations

import json
import logging
import time
from pathlib import Path
from typing import Any

import duckdb
from common.config import load_pilot_config
from common.duckdb_io import open_connection
from common.fileio import replace_with_retry
from common.grid import _CELL_ID_BASE

from landgrid.nature.config import NatureConfig
from landgrid.services.code_list import load_config as load_services_config

logger = logging.getLogger(__name__)


def _create_core_origins(
    connection: duckdb.DuckDBPyConnection, resolution_m: int
) -> None:
    """Select populated origins whose centres lie in the core (section 7.4)."""
    invalid = connection.execute(
        "SELECT count(*) FROM origins WHERE cell_id IS NULL OR ind IS NULL "
        "OR ind < 0 OR NOT isfinite(ind)"
    ).fetchone()[0]
    if invalid:
        raise ValueError(f"{invalid} invalid origin cells")
    connection.execute(f"""
        CREATE OR REPLACE TEMP TABLE _nature_core_origins AS
        WITH points AS (
            SELECT o.cell_id, o.ind,
                   ST_Point((o.cell_id % {_CELL_ID_BASE}) * ? + ? / 2.0,
                            (o.cell_id // {_CELL_ID_BASE}) * ? + ? / 2.0) AS geom
            FROM origins o WHERE o.ind > 0
        )
        SELECT DISTINCT p.* FROM points p
        JOIN _nature_department_communes d ON ST_Covers(d.geom, p.geom)
    """, [resolution_m] * 4)
    if connection.execute(
        "SELECT count(*) FROM _nature_core_origins"
    ).fetchone()[0] == 0:
        raise ValueError("no populated core origin cells")


def _population_statistics(
    connection: duckdb.DuckDBPyConnection,
    class_name: str,
    resolution_m: int,
    distance_bands_m: list[float],
) -> dict[str, Any]:
    """Return population-weighted nearest-centre statistics in metres (section 7.4)."""
    connection.execute(
        "CREATE OR REPLACE TEMP TABLE _nature_remaining AS "
        "SELECT * FROM _nature_core_origins"
    )
    connection.execute(f"""
        CREATE OR REPLACE TEMP TABLE _nature_destinations AS
        SELECT cell_id,
               ST_Point((cell_id % {_CELL_ID_BASE}) * ? + ? / 2.0,
                        (cell_id // {_CELL_ID_BASE}) * ? + ? / 2.0) AS geom
        FROM destinations WHERE class = ?
    """, [resolution_m] * 4 + [class_name])
    if connection.execute(
        "SELECT count(*) FROM _nature_destinations"
    ).fetchone()[0] == 0:
        return {
            "own": 0.0, "median_m": None, "p75_m": None, "p90_m": None,
            "within": [0.0 for _ in distance_bands_m],
        }
    connection.execute("""
        CREATE OR REPLACE TEMP TABLE _nature_distances (
            cell_id BIGINT, ind DOUBLE, distance_m DOUBLE
        )
    """)
    radius = float(resolution_m)
    while True:
        connection.execute("""
            CREATE OR REPLACE TEMP TABLE _nature_matches AS
            SELECT o.cell_id, o.ind, min(ST_Distance(o.geom, d.geom)) AS distance_m
            FROM _nature_remaining o JOIN _nature_destinations d
              ON ST_DWithin(o.geom, d.geom, ?)
            GROUP BY o.cell_id, o.ind
        """, [radius])
        connection.execute(
            "INSERT INTO _nature_distances SELECT * FROM _nature_matches"
        )
        connection.execute("""
            DELETE FROM _nature_remaining
            WHERE cell_id IN (SELECT cell_id FROM _nature_matches)
        """)
        remaining = connection.execute(
            "SELECT count(*) FROM _nature_remaining"
        ).fetchone()[0]
        if remaining == 0:
            break
        radius *= 2
        if not radius < float("inf"):
            raise ValueError(f"nearest destination search failed for {class_name}")
    weighted = connection.execute("""
        WITH ranked AS (
            SELECT *, sum(ind) OVER (ORDER BY distance_m
                       ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS cumulative,
                   sum(ind) OVER () AS total
            FROM _nature_distances
        )
        SELECT coalesce(sum(ind) FILTER (WHERE distance_m = 0), 0) / max(total),
               min(distance_m) FILTER (WHERE cumulative >= total * 0.5),
               min(distance_m) FILTER (WHERE cumulative >= total * 0.75),
               min(distance_m) FILTER (WHERE cumulative >= total * 0.9)
        FROM ranked
    """).fetchone()
    within = [
        connection.execute(
            "SELECT coalesce(sum(ind) FILTER (WHERE distance_m <= ?), 0) / sum(ind) "
            "FROM _nature_distances", [band]
        ).fetchone()[0]
        for band in distance_bands_m
    ]
    return {
        "own": weighted[0], "median_m": weighted[1], "p75_m": weighted[2],
        "p90_m": weighted[3], "within": within,
    }


def _destination_section(root: Path, config: NatureConfig) -> list[str]:
    """Render two-state destination and population aggregates (section 7.4)."""
    from acquire.manifest import load_manifest

    from landgrid.nature.pipeline import (
        _create_services_geometry,
        _find_source,
        _source_path,
    )

    services = load_services_config(root / "config" / "services.yaml")
    pilot = load_pilot_config(root / "config" / "pilot.yaml")
    source = _find_source(
        load_manifest(root / "config" / "sources.yaml"), config.contours_source
    )
    contours = _source_path(root, source)
    if not contours.is_file():
        raise FileNotFoundError(f"Missing nature commune contours: {contours}")
    child_resolution, parent_resolution = services.resolutions_m
    counts: list[tuple[int, int, str, str, int]] = []
    population: list[tuple[int, str, dict[str, Any]]] = []
    losses: list[tuple[int, str, int]] = []
    connection = open_connection()
    try:
        connection.execute("LOAD spatial")
        _create_services_geometry(connection, contours, pilot.department, pilot.halo_km)
        for year in sorted(config.snapshots):
            started = time.perf_counter()
            child_path = root / config.cells_pattern.format(
                year=year, resolution=child_resolution
            )
            parent_path = root / config.cells_pattern.format(
                year=year, resolution=parent_resolution
            )
            cells_report = root / config.cells_report_data_pattern.format(year=year)
            marker = child_path.with_suffix(".json")
            origin_path = root / services.origin_pattern.format(year=year)
            missing = [
                path for path in (
                    child_path, parent_path, cells_report, marker, origin_path
                )
                if not path.is_file()
            ]
            if missing:
                raise FileNotFoundError(
                    f"Missing nature destination inputs for state {year}: "
                    + ", ".join(str(path) for path in missing)
                )
            metadata = json.loads(marker.read_text(encoding="utf-8"))
            if metadata.get("outputs") != [
                _file_signature(path)
                for path in (child_path, parent_path, cells_report)
            ]:
                raise ValueError(f"nature cells checkpoint is stale for state {year}")
            clip_data = json.loads(cells_report.read_text(encoding="utf-8"))
            if clip_data.get("year") != year or "clip_line_lost" not in clip_data:
                raise ValueError(
                    f"nature cell report data is outdated for state {year}"
                )
            connection.execute(
                "CREATE OR REPLACE TEMP TABLE origins AS "
                "SELECT cell_id, ind FROM read_parquet(?)", [str(origin_path)]
            )
            _create_core_origins(connection, child_resolution)
            for resolution, path in (
                (child_resolution, child_path), (parent_resolution, parent_path)
            ):
                connection.execute(
                    "CREATE OR REPLACE TEMP TABLE destinations AS "
                    "SELECT cell_id, class FROM read_parquet(?)", [str(path)]
                )
                rows = connection.execute(f"""
                    WITH points AS (
                        SELECT *, ST_Point(
                            (cell_id % {_CELL_ID_BASE}) * ? + ? / 2.0,
                            (cell_id // {_CELL_ID_BASE}) * ? + ? / 2.0
                        ) AS geom FROM destinations
                    ), core AS (
                        SELECT DISTINCT p.class, p.cell_id FROM points p
                        JOIN _nature_department_communes d ON ST_Covers(d.geom, p.geom)
                    )
                    SELECT p.class, count(*) AS halo, count(g.cell_id) AS core
                    FROM points p LEFT JOIN core g USING (class, cell_id)
                    GROUP BY p.class
                """, [resolution] * 4).fetchall()
                found = {row[0]: row[1:] for row in rows}
                for class_name in config.class_tags:
                    halo, core = found.get(class_name, (0, 0))
                    counts.extend([
                        (year, resolution, class_name, "core", core),
                        (year, resolution, class_name, "halo", halo),
                    ])
                if resolution == child_resolution:
                    for class_name in config.class_tags:
                        population.append((
                            year, class_name,
                            _population_statistics(
                                connection, class_name, child_resolution,
                                config.population_distance_bands_m,
                            ),
                        ))
                        losses.append((
                            year, class_name,
                            clip_data["clip_line_lost"].get(class_name, 0),
                        ))
            logger.info("nature destination report %s: %.2f seconds",
                        year, time.perf_counter() - started)
    finally:
        connection.close()
    lines = [
        "", "## Destination cells", "",
        "Core membership uses the cell centre; halo counts cover the full output.",
        "", "| State | Resolution (m) | Scope | Class | Cells |",
        "|---:|---:|---|---|---:|",
    ]
    for year, resolution, class_name, scope, count in counts:
        lines.append(f"| {year} | {resolution} | {scope} | {class_name} | {count} |")
    bands = config.population_distance_bands_m
    lines.extend([
        "", "### Population check", "",
        "Core population is weighted by `ind`; distances are between cell centres. "
        "Distances are n/a where the class has no destinations in the halo.",
        "", "| State | Class | Own cell | Median (m) | P75 (m) | P90 (m) | "
        + " | ".join(f"Within {band:g} m" for band in bands) + " |",
        "|---:|---|---:|---:|---:|---:|"
        + "---:|" * len(bands),
    ])
    for year, class_name, stats in population:
        shares = " | ".join(f"{value:.1%}" for value in stats["within"])
        distances = [
            "n/a" if stats[key] is None else f"{stats[key]:.0f}"
            for key in ("median_m", "p75_m", "p90_m")
        ]
        lines.append(
            f"| {year} | {class_name} | {stats['own']:.1%} | "
            f"{' | '.join(distances)} | {shares} |"
        )
    lines.extend([
        "", "### Halo edge", "",
        "Cells lost entirely when the halo clip line is excluded (200 m).",
        "", "| State | Class | Cells lost |", "|---:|---|---:|",
    ])
    lines.extend(f"| {year} | {name} | {count} |" for year, name, count in losses)
    return lines


def _file_signature(path: Path) -> dict[str, int | str]:
    stat = path.stat()
    return {
        "path": str(path.resolve()),
        "size": stat.st_size,
        "mtime_ns": stat.st_mtime_ns,
    }


def _read_state_data(root: Path, config: NatureConfig, year: int) -> dict[str, Any]:
    polygons = root / config.polygons_pattern.format(year=year)
    report_data = root / config.report_data_pattern.format(year=year)
    marker = polygons.with_suffix(".json")
    missing = [path for path in (polygons, report_data, marker) if not path.is_file()]
    if missing:
        paths = ", ".join(str(path) for path in missing)
        raise FileNotFoundError(
            f"Missing nature outputs for state {year}: {paths}; run "
            f"`python -m landgrid.nature polygons --year {year}` first"
        )
    metadata = json.loads(marker.read_text(encoding="utf-8"))
    expected_outputs = metadata.get("outputs")
    if expected_outputs != [_file_signature(polygons), _file_signature(report_data)]:
        raise ValueError(f"nature output checkpoint is stale for state {year}")
    data = json.loads(report_data.read_text(encoding="utf-8"))
    if data.get("year") != year:
        raise ValueError(f"nature report data has the wrong year for state {year}")
    required = {
        "classes", "size_bands", "beach_bands", "core_beaches_over_minimum_m",
        "geometry_types", "forest_minimum",
    }
    if not required.issubset(data):
        raise ValueError(f"nature report data is outdated for state {year}; rebuild it")
    return data


def _markdown_cell(value: object) -> str:
    return str(value).replace("|", "\\|").replace("\n", " ")


def write_report(root: Path, config: NatureConfig) -> Path:
    """Write the report only when both state checkpoints are available."""
    state_data = {
        year: _read_state_data(root, config, year)
        for year in sorted(config.snapshots)
    }
    years = sorted(config.snapshots)
    if not years:
        raise ValueError("nature report requires configured states")
    first_year, last_year = years[0], years[-1]
    named_beach_minimum_m = config.beach_distance_m
    lines = [
        "# Nature polygons pilot",
        "",
        "Nature polygons are selected from the configured OSM snapshots, "
        "clipped to the services halo, and dissolved by class. The core "
        "column reports area intersecting the department; the halo column "
        "reports the full clipped area.",
        "",
        "Classes: forest (`landuse=forest` or `natural=wood`), parks "
        f"(`leisure=park`, at least {config.park_min_area_m2:g} m² after clipping), "
        f"forests (at least {config.forest_min_area_m2:g} m² after dissolving), "
        "sea beaches (`natural=beach` within "
        f"{config.beach_distance_m:g} m of `natural=coastline`) and rivers "
        "(`water=river`).",
        "",
        "## Dissolved areas",
        "",
        "| State | Scope | Class | Polygons | Area (ha) |",
        "|---:|---|---|---:|---:|",
    ]
    for year, data in state_data.items():
        for row in data["classes"]:
            lines.append(
                f"| {year} | {_markdown_cell(row['scope'])} | "
                f"{_markdown_cell(row['class'])} | {row['polygon_count']} | "
                f"{row['area_ha']:.2f} |"
            )

    lines.extend(
        [
            "",
            "## Polygon size bands",
            "",
            "| State | Scope | Class | Size | Polygons |",
            "|---:|---|---|---|---:|",
        ]
    )
    for year, data in state_data.items():
        for row in data["size_bands"]:
            lines.append(
                f"| {year} | {_markdown_cell(row['scope'])} | "
                f"{_markdown_cell(row['class'])} | "
                f"{_markdown_cell(row['band'])} | {row['polygon_count']} |"
            )

    lines.extend([
        "", "## Feature geometry types", "",
        "Polygon areas are summed before halo clipping and can overlap.",
        "", "| State | Class | Geometry | Features | Polygon area (ha) |",
        "|---:|---|---|---:|---:|",
    ])
    for year, data in state_data.items():
        for row in data["geometry_types"]:
            lines.append(
                f"| {year} | {_markdown_cell(row['class'])} | "
                f"{_markdown_cell(row['geometry_type'])} | {row['feature_count']} | "
                f"{row['polygon_area_ha']:.2f} |"
            )
    lines.extend([
        "", "## Forest minimum", "",
        "The minimum applies to each halo-clipped dissolved forest part.",
        "", "| State | Scope | Before count | Before (ha) | After count | After (ha) |",
        "|---:|---|---:|---:|---:|---:|",
    ])
    for year, data in state_data.items():
        for row in data["forest_minimum"]:
            lines.append(
                f"| {year} | {_markdown_cell(row['scope'])} | {row['before_count']} | "
                f"{row['before_area_ha']:.2f} | {row['after_count']} | "
                f"{row['after_area_ha']:.2f} |"
            )
    lines.extend([
        "", f"## Core change from {first_year} to {last_year}", "",
        "| Class | Count change | Area change (ha) |", "|---|---:|---:|",
    ])
    first = {row["class"]: row for row in state_data[first_year]["classes"]
             if row["scope"] == "core"}
    last = {row["class"]: row for row in state_data[last_year]["classes"]
            if row["scope"] == "core"}
    for class_name in config.class_tags:
        count_change = (
            last[class_name]["polygon_count"] - first[class_name]["polygon_count"]
        )
        lines.append(
            f"| {_markdown_cell(class_name)} | "
            f"{count_change:+d} | "
            f"{last[class_name]['area_ha'] - first[class_name]['area_ha']:+.2f} |"
        )

    lines.extend(
        [
            "",
            "## Beach distance to coastline",
            "",
            f"Distances above {config.beach_distance_m:g} m are excluded "
            "from the nature polygon output.",
            "",
            "| State | Scope | Coastline distance | Beaches |",
            "|---:|---|---|---:|",
        ]
    )
    for year, data in state_data.items():
        for row in data["beach_bands"]:
            lines.append(
                f"| {year} | {_markdown_cell(row['scope'])} | "
                f"{_markdown_cell(row['band'])} | {row['beach_count']} |"
            )

    lines.extend(
        [
            "",
            "## Named core beaches more than "
            f"{named_beach_minimum_m:g} m from the coastline",
            "",
            "| State | Beach | Distance (m) | OSM feature |",
            "|---:|---|---:|---|",
        ]
    )
    named_rows = 0
    for year, data in state_data.items():
        for row in data["core_beaches_over_minimum_m"]:
            named_rows += 1
            lines.append(
                f"| {year} | {_markdown_cell(row['name'])} | "
                f"{row['distance_m']:.1f} | "
                f"{_markdown_cell(row['osm_kind'])}/{row['osm_id']} |"
            )
    if not named_rows:
        lines.append("| - | None | - | - |")

    lines.extend(_destination_section(root, config))
    lines.extend(
        [
            "",
            "## Limitation and attribution",
            "",
            "OSM candidate selection is vertex-based: a polygon crossing the "
            "area box with no vertex inside it can be missed.",
            "",
            "OpenStreetMap contributors. Data are available under the "
            "Open Database License (ODbL) 1.0. Source snapshots: "
            f"`{config.snapshots[first_year]}` for state {first_year} and "
            f"`{config.snapshots[last_year]}` for state {last_year}.",
            "",
        ]
    )
    destination = root / config.report
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_suffix(".tmp.md")
    temporary.write_text("\n".join(lines), encoding="utf-8")
    replace_with_retry(temporary, destination)
    return destination
