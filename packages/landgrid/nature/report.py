"""Render the section 7.4 two-state nature report."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from landgrid.nature.config import NatureConfig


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
        "classes", "size_bands", "beach_bands", "gironde_beaches_over_minimum_m",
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
        "clipped to the services halo, and dissolved by class. The Gironde "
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
        "", f"## Gironde change from {first_year} to {last_year}", "",
        "| Class | Count change | Area change (ha) |", "|---|---:|---:|",
    ])
    first = {row["class"]: row for row in state_data[first_year]["classes"]
             if row["scope"] == "Gironde"}
    last = {row["class"]: row for row in state_data[last_year]["classes"]
            if row["scope"] == "Gironde"}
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
            "## Named Gironde beaches more than "
            f"{named_beach_minimum_m:g} m from the coastline",
            "",
            "| State | Beach | Distance (m) | OSM feature |",
            "|---:|---|---:|---|",
        ]
    )
    named_rows = 0
    for year, data in state_data.items():
        for row in data["gironde_beaches_over_minimum_m"]:
            named_rows += 1
            lines.append(
                f"| {year} | {_markdown_cell(row['name'])} | "
                f"{row['distance_m']:.1f} | "
                f"{_markdown_cell(row['osm_kind'])}/{row['osm_id']} |"
            )
    if not named_rows:
        lines.append("| - | None | - | - |")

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
    temporary.replace(destination)
    return destination
