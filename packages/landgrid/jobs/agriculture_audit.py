"""Compare saved and rebuilt agricultural jobs products (section 7.2)."""

from __future__ import annotations

import argparse
import json
import math
import shutil
from pathlib import Path

import duckdb
from common.config import load_pilot_config
from common.duckdb_io import open_connection

from landgrid.jobs.agriculture import _allocation_config, _check_farm_source
from landgrid.jobs.controls import _file_signatures, load_jobs_config
from landgrid.origins.fichiers_fonciers import load_origins_config

_MEASURES = (
    "horticulture", "orchard", "vineyard", "farmland", "meadow",
    "farmyard", "farm_building",
)


def compare_year(
    connection: duckdb.DuckDBPyConnection,
    before_land: Path,
    after_land: Path,
    before_jobs: Path,
    after_jobs: Path,
    department: str,
    source_resolution: int,
    target_resolution: int,
    tolerance: float,
) -> tuple[dict[str, tuple[float, float]], tuple[float, float]]:
    """Compare department areas in hectares and moved shares at nested grids (7.2)."""
    if source_resolution <= 0 or target_resolution % source_resolution:
        raise ValueError("invalid nested resolutions")
    columns = ", ".join(f"sum({kind}_m2) / 10000.0" for kind in _MEASURES)
    areas = []
    for path in (before_land, after_land):
        values = connection.execute(
            f"SELECT {columns} FROM read_parquet(?) WHERE starts_with(commune, ?)",
            [str(path), department],
        ).fetchone()
        if values is None or any(value is None for value in values):
            raise ValueError(f"no department farm areas in {path}")
        areas.append(values)
    shares = []
    for ratio in (1, target_resolution // source_resolution):
        row = connection.execute("""
            WITH old AS (
                SELECT ((cell_id // 100000) // ?) * 100000
                     + (cell_id % 100000) // ? AS cell, sum(jobs) AS jobs
                FROM read_parquet(?) GROUP BY cell
            ), new AS (
                SELECT ((cell_id // 100000) // ?) * 100000
                     + (cell_id % 100000) // ? AS cell, sum(jobs) AS jobs
                FROM read_parquet(?) GROUP BY cell
            )
            SELECT sum(coalesce(old.jobs, 0)), sum(coalesce(new.jobs, 0)),
                   sum(abs(coalesce(old.jobs, 0) - coalesce(new.jobs, 0))) / 2
            FROM old FULL OUTER JOIN new USING (cell)
        """, [ratio, ratio, str(before_jobs), ratio, ratio, str(after_jobs)]).fetchone()
        if row is None or any(
            value is None or not math.isfinite(value) for value in row
        ):
            raise ValueError("missing or nonfinite agricultural allocations")
        old_total, new_total, moved = map(float, row)
        if old_total <= 0 or abs(old_total - new_total) > tolerance * max(1, old_total):
            raise ValueError("agricultural allocation totals differ")
        shares.append(moved / old_total)
    return dict(zip(_MEASURES, zip(*areas), strict=True)), (shares[0], shares[1])


def _verified_product(root: Path, product: Path, checkpoint: Path) -> dict:
    state = json.loads(checkpoint.read_text(encoding="utf-8"))
    name = str(product.relative_to(root))
    if state.get("outputs", {}).get(name) != _file_signatures([product], root)[name]:
        raise ValueError(f"product does not match checkpoint: {product}")
    return state


def main(argv: list[str] | None = None) -> int:
    """Capture pre-fix products or write their aggregate comparison (section 7.2)."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("."))
    parser.add_argument("--baseline-dir", type=Path, required=True)
    parser.add_argument("--report", type=Path)
    parser.add_argument("--capture", action="store_true")
    args = parser.parse_args(argv)
    if args.capture == (args.report is not None):
        parser.error("specify either --capture or --report")
    root = args.root.resolve()
    baseline = (root / args.baseline_dir).resolve()
    config = load_jobs_config(root / "config" / "jobs.yaml")
    settings = _allocation_config(root)
    origins = load_origins_config(root / "config" / "origins.yaml")
    pilot = load_pilot_config(root / "config" / "pilot.yaml")
    directory = root / config.report.output_directory
    years = sorted(config.premises.vintages)
    products = []
    for year in years:
        land = directory / config.agriculture.output_pattern.format(year=year)
        jobs = directory / settings.output_pattern.format(year=year)
        farm_checkpoint = directory / config.agriculture.checkpoint_pattern.format(
            year=year
        )
        land_state = _verified_product(root, land, farm_checkpoint)
        jobs_state = _verified_product(
            root, jobs, directory / settings.checkpoint_pattern.format(year=year)
        )
        if not jobs_state.get("choice_provenance", {}).get("applied"):
            raise ValueError(f"agriculture allocation for {year} is not the chosen key")
        revision = land_state["signature"]["config"].get("polygon_collection_revision")
        if args.capture and revision is not None:
            raise ValueError(f"farm land for {year} is not a pre-fix baseline")
        expected = _file_signatures([land, farm_checkpoint], root)
        if any(jobs_state["signature"]["inputs"].get(k) != v
               for k, v in expected.items()):
            raise ValueError(f"agriculture allocation for {year} is stale")
        if not args.capture:
            _check_farm_source(root, config, year)
        products.append((year, land, jobs))
    if args.capture:
        if baseline.exists():
            raise FileExistsError(f"baseline directory already exists: {baseline}")
        baseline.mkdir(parents=True)
        for _, land, jobs in products:
            shutil.copy2(land, baseline / land.name)
            shutil.copy2(jobs, baseline / jobs.name)
        print(f"Saved baseline in {baseline}")
        return 0
    lines = [
        "# Agricultural geometry collection comparison", "",
        f"Areas are merged hectares in department {pilot.department}; job movement "
        "covers the full selected EPCI area and equals half the sum of absolute "
        "cell changes divided by baseline AZ jobs.", "",
    ]
    with open_connection() as connection:
        for year, land, jobs in products:
            areas, shares = compare_year(
                connection, baseline / land.name, land, baseline / jobs.name, jobs,
                pilot.department, origins.downscale.cell_resolution_m,
                origins.validation.eurostat_resolution_m,
                config.report.conservation_relative_tolerance,
            )
            lines.extend([f"## {year}", "", "| Type | Before (ha) | After (ha) |",
                          "|---|---:|---:|"])
            lines.extend(f"| {kind} | {old:.2f} | {new:.2f} |"
                         for kind, (old, new) in areas.items())
            lines.extend([
                "", f"Moved jobs, {origins.downscale.cell_resolution_m} m: "
                f"{shares[0]:.2%}.",
                f"Moved jobs, {origins.validation.eurostat_resolution_m} m: "
                f"{shares[1]:.2%}.",
                f"Rates, individual share and D: "
                f"{settings.validation_pattern.format(year=year)}.", "",
            ])
    report = root / args.report
    report.write_text("\n".join(lines), encoding="utf-8")
    print(f"Report: {report}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
