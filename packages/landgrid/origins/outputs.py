"""Section 6.6 aggregated origins outputs."""

from __future__ import annotations

import argparse
import json
import logging
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import duckdb
from common.duckdb_io import write_parquet
from common.fileio import replace_with_retry

from landgrid.origins.downscale import _NUMERIC_TYPES, _sql_string
from landgrid.origins.fichiers_fonciers import (
    OriginsConfig,
    _quoted_identifier,
    load_origins_config,
)
from landgrid.origins.job import logged_job, open_restricted_connection

_INTEGER_TYPES = {
    "BIGINT",
    "HUGEINT",
    "INTEGER",
    "SMALLINT",
    "TINYINT",
    "UBIGINT",
    "UINTEGER",
    "USMALLINT",
    "UTINYINT",
}
_EUROSTAT_METRICS = (
    "residential_change",
    "residential_change_abroad",
    "eurostat_population",
)


def _configured_paths(
    config: OriginsConfig,
    year: int,
    output_directory: str | Path | None,
) -> tuple[Path, Path, Path, Path | None]:
    """Resolve the configured origins, FF, Eurostat and output paths."""
    output_dir = Path(output_directory or config.report.output_directory)
    if year == config.downscale.output_year:
        input_pattern = config.downscale.composition_output_pattern
        eurostat_path = Path(config.validation.eurostat_grid)
    elif year in config.report.ff_vintage_to_census.values():
        input_pattern = config.downscale.output_pattern
        eurostat_path = None
    else:
        supported = sorted(set(config.report.ff_vintage_to_census.values()))
        raise ValueError(f"year must be one of {supported}")
    vintage_matches = [
        vintage
        for vintage, census_year in config.report.ff_vintage_to_census.items()
        if census_year == year
    ]
    if len(vintage_matches) != 1:
        raise ValueError(f"year {year} must map to exactly one FF vintage")
    ff_path = output_dir / config.report.ff_cells_pattern.format(
        vintage=vintage_matches[0]
    )

    return (
        output_dir / input_pattern.format(year=year),
        output_dir / config.downscale.output_1km_pattern.format(year=year),
        ff_path,
        eurostat_path,
    )


def _column_types(
    connection: duckdb.DuckDBPyConnection,
    relation: str,
) -> dict[str, str]:
    """Return column names and DuckDB base types for a temporary relation."""
    return {
        str(row[0]): str(row[1]).upper().split("(", 1)[0]
        for row in connection.execute(
            f"DESCRIBE SELECT * FROM {relation}"
        ).fetchall()
    }


def build_origins_1km(
    *,
    year: int,
    config_path: str | Path = "config/origins.yaml",
    output_directory: str | Path | None = None,
) -> dict[str, Any]:
    """Build section 6.6: sum 200 m people, household and dwelling counts to 1 km."""
    config = load_origins_config(config_path)
    input_path, output_path, ff_path, eurostat_path = _configured_paths(
        config, year, output_directory
    )
    if not input_path.is_file():
        raise FileNotFoundError(input_path)
    if not ff_path.is_file():
        raise FileNotFoundError(ff_path)
    if eurostat_path is not None and not eurostat_path.is_file():
        raise FileNotFoundError(eurostat_path)

    source_resolution_m = config.downscale.cell_resolution_m
    target_resolution_m = config.validation.eurostat_resolution_m
    if (
        source_resolution_m <= 0
        or target_resolution_m <= source_resolution_m
        or target_resolution_m % source_resolution_m
    ):
        raise ValueError("1 km output resolution must nest the 200 m input grid")
    cell_ratio = target_resolution_m // source_resolution_m

    output_path.parent.mkdir(parents=True, exist_ok=True)
    connection, spill = open_restricted_connection(output_path.parent)
    try:
        connection.execute(
            "CREATE TEMP VIEW _origins_200m AS SELECT * FROM read_parquet("
            f"{_sql_string(str(input_path.resolve()))})"
        )
        input_types = _column_types(connection, "_origins_200m")
        if (
            "cell_id" not in input_types
            or input_types["cell_id"] not in _INTEGER_TYPES
        ):
            raise ValueError("200 m origins must have an integer cell_id")
        count_mapping = config.output_fields.count_mapping
        missing_counts = count_mapping.keys() - input_types.keys()
        if missing_counts:
            raise ValueError(
                "200 m origins lack configured output count fields: "
                + ", ".join(sorted(missing_counts))
            )
        non_numeric_counts = [
            name for name in count_mapping
            if input_types[name] not in _NUMERIC_TYPES
        ]
        if non_numeric_counts:
            raise ValueError(
                "configured 200 m origin fields must be numeric: "
                + ", ".join(sorted(non_numeric_counts))
            )

        invalid_ids = int(connection.execute(
            "SELECT count(*) FROM _origins_200m "
            "WHERE cell_id IS NULL OR cell_id < 0"
        ).fetchone()[0])
        if invalid_ids:
            raise ValueError("200 m origins contain null or negative cell ids")
        duplicate_ids = int(connection.execute(
            """
            SELECT count(*) FROM (
                SELECT cell_id FROM _origins_200m
                GROUP BY cell_id HAVING count(*) > 1
            )
            """
        ).fetchone()[0])
        if duplicate_ids:
            raise ValueError("200 m origins contain duplicate cell ids")

        count_sql = ", ".join(
            f"sum({_quoted_identifier(source)}) "
            f"AS {_quoted_identifier(target)}"
            for source, target in count_mapping.items()
        )
        parent_cell_id = (
            f"((cell_id // 100000) // {cell_ratio}) * 100000"
            f" + ((cell_id % 100000) // {cell_ratio})"
        )
        connection.execute(
            f"""
            CREATE TEMP TABLE _origins_1km AS
            SELECT CAST({parent_cell_id} AS BIGINT) AS cell_id,
                {count_sql}
            FROM _origins_200m
            GROUP BY 1
            """
        )

        connection.execute(
            "CREATE TEMP VIEW _ff_cells_200m AS SELECT * FROM read_parquet("
            f"{_sql_string(str(ff_path.resolve()))})"
        )
        ff_types = _column_types(connection, "_ff_cells_200m")
        ff_mapping = config.output_fields.ff_mapping
        missing_ff = ({"cell_id"} | ff_mapping.keys()) - ff_types.keys()
        if missing_ff:
            raise ValueError(
                "Fichiers fonciers cell file lacks configured stock fields: "
                + ", ".join(sorted(missing_ff))
            )
        if ff_types["cell_id"] not in _INTEGER_TYPES:
            raise ValueError("Fichiers fonciers cells must have integer cell_id")
        non_numeric_ff = [
            name for name in ff_mapping
            if ff_types[name] not in _NUMERIC_TYPES
        ]
        if non_numeric_ff:
            raise ValueError(
                "configured Fichiers fonciers stock fields must be numeric: "
                + ", ".join(sorted(non_numeric_ff))
            )
        invalid_ff_ids = int(connection.execute(
            "SELECT count(*) FROM _ff_cells_200m "
            "WHERE cell_id IS NULL OR cell_id < 0"
        ).fetchone()[0])
        if invalid_ff_ids:
            raise ValueError("Fichiers fonciers cells contain invalid cell ids")
        ff_sum_sql = ", ".join(
            f"sum(f.{_quoted_identifier(source)}) "
            f"AS {_quoted_identifier(target)}"
            for source, target in ff_mapping.items()
        )
        connection.execute(
            f"""
            CREATE TEMP TABLE _ff_by_cell AS
            SELECT f.cell_id, {ff_sum_sql}
            FROM _ff_cells_200m f
            SEMI JOIN _origins_200m o USING (cell_id)
            GROUP BY f.cell_id
            """
        )
        ff_parent_cell_id = (
            f"((f.cell_id // 100000) // {cell_ratio}) * 100000"
            f" + ((f.cell_id % 100000) // {cell_ratio})"
        )
        ff_parent_sums = ", ".join(
            f"sum(f.{_quoted_identifier(target)}) "
            f"AS {_quoted_identifier(target)}"
            for target in ff_mapping.values()
        )
        connection.execute(
            f"""
            CREATE TEMP TABLE _ff_1km AS
            SELECT CAST({ff_parent_cell_id} AS BIGINT) AS cell_id,
                {ff_parent_sums}
            FROM _ff_by_cell f
            GROUP BY 1
            """
        )
        stock_sql = ", ".join(
            f"coalesce(f.{_quoted_identifier(target)}, 0) "
            f"AS {_quoted_identifier(target)}"
            for target in ff_mapping.values()
        )
        connection.execute(
            f"""
            CREATE TEMP TABLE _origins_1km_with_stocks AS
            SELECT o.*, {stock_sql}
            FROM _origins_1km o
            LEFT JOIN _ff_1km f USING (cell_id)
            """
        )
        ratio_sql = ", ".join(
            f"CASE WHEN {_quoted_identifier(denominator)} = 0 THEN NULL "
            f"ELSE {_quoted_identifier(numerator)} "
            f"/ {_quoted_identifier(denominator)} END "
            f"AS {_quoted_identifier(name)}"
            for name, (numerator, denominator)
            in config.output_fields.ratio_fields.items()
        )
        connection.execute(
            f"""
            CREATE TEMP TABLE _origins_1km_final AS
            SELECT *, {ratio_sql}
            FROM _origins_1km_with_stocks
            """
        )

        missing_cells: dict[str, int] = {}
        cells_with_missing: int | None = None
        output_relation = "_origins_1km_final"
        if eurostat_path is not None:
            connection.execute(
                "CREATE TEMP VIEW _eurostat_2021 AS SELECT * FROM read_parquet("
                f"{_sql_string(str(eurostat_path.resolve()))})"
            )
            eurostat_types = _column_types(connection, "_eurostat_2021")
            required_eurostat = {"GRD_ID", "T", "CHG_IN", "CHG_OUT"}
            missing_eurostat = required_eurostat - eurostat_types.keys()
            if missing_eurostat:
                raise ValueError(
                    "Eurostat grid lacks required columns: "
                    + ", ".join(sorted(missing_eurostat))
                )
            non_numeric_eurostat = [
                name for name in ("T", "CHG_IN", "CHG_OUT")
                if eurostat_types[name] not in _NUMERIC_TYPES
            ]
            if non_numeric_eurostat:
                raise ValueError(
                    "Eurostat values must be numeric: "
                    + ", ".join(sorted(non_numeric_eurostat))
                )
            if eurostat_types["GRD_ID"] != "VARCHAR":
                raise ValueError("Eurostat GRD_ID must be text")

            eurostat_code = (
                f"'CRS3035RES{target_resolution_m}mN' "
                "|| CAST((o.cell_id // 100000) "
                f"* {target_resolution_m} AS VARCHAR) "
                "|| 'E' || CAST((o.cell_id % 100000) "
                f"* {target_resolution_m} AS VARCHAR)"
            )
            duplicates = int(connection.execute(
                f"""
                SELECT count(*) FROM (
                    SELECT o.cell_id
                    FROM _origins_1km_final o
                    JOIN _eurostat_2021 e ON e.GRD_ID = {eurostat_code}
                    GROUP BY o.cell_id
                    HAVING count(*) > 1
                )
                """
            ).fetchone()[0])
            if duplicates:
                raise ValueError(
                    "Eurostat grid has duplicate rows for output 1 km cells"
                )

            connection.execute(
                f"""
                CREATE TEMP TABLE _origins_1km_with_eurostat AS
                SELECT o.*,
                    CASE WHEN e.CHG_IN >= 0 AND e.CHG_OUT >= 0
                        THEN e.CHG_IN + e.CHG_OUT
                    END AS residential_change,
                    CASE WHEN e.CHG_OUT >= 0
                        THEN e.CHG_OUT
                    END AS residential_change_abroad,
                    CASE WHEN e.T >= 0 THEN e.T END AS eurostat_population
                FROM _origins_1km_final o
                LEFT JOIN _eurostat_2021 e ON e.GRD_ID = {eurostat_code}
                """
            )
            output_relation = "_origins_1km_with_eurostat"
            missing_row = connection.execute(
                """
                SELECT
                    count(*) FILTER (WHERE residential_change IS NULL),
                    count(*) FILTER (
                        WHERE residential_change_abroad IS NULL
                    ),
                    count(*) FILTER (WHERE eurostat_population IS NULL),
                    count(*) FILTER (
                        WHERE residential_change IS NULL
                           OR residential_change_abroad IS NULL
                           OR eurostat_population IS NULL
                    )
                FROM _origins_1km_with_eurostat
                """
            ).fetchone()
            missing_cells = dict(zip(
                _EUROSTAT_METRICS,
                (int(value) for value in missing_row[:3]),
                strict=True,
            ))
            cells_with_missing = int(missing_row[3])

        temporary = output_path.with_suffix(".tmp.parquet")
        write_parquet(connection, f"SELECT * FROM {output_relation}", temporary)
        replace_with_retry(temporary, output_path)
        cell_count = int(connection.execute(
            f"SELECT count(*) FROM {output_relation}"
        ).fetchone()[0])
        result: dict[str, Any] = {
            "year": year,
            "input": str(input_path),
            "fichiers_fonciers": str(ff_path),
            "output": str(output_path),
            "cells": cell_count,
        }
        if cells_with_missing is not None:
            result["eurostat_cells_with_any_missing_value"] = cells_with_missing
            result["eurostat_missing_cells"] = missing_cells
        return result
    finally:
        connection.close()
        spill.cleanup()


def main(argv: Sequence[str] | None = None) -> int:
    """Run the section-6.6 1 km origins builder."""
    parser = argparse.ArgumentParser(
        description="Aggregate section 6 origins to 1 km cells"
    )
    parser.add_argument("--config", type=Path, default=Path("config/origins.yaml"))
    parser.add_argument("--output", type=Path)
    parser.add_argument("--year", type=int, required=True)
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO)
    config = load_origins_config(args.config)
    input_path, _, ff_path, eurostat_path = _configured_paths(
        config, args.year, args.output
    )
    inputs = [str(input_path), str(ff_path)]
    if eurostat_path is not None:
        inputs.append(str(eurostat_path))
    with logged_job(
        Path(config.jobs.log_directory),
        f"origins_{args.year}_1km",
        [*inputs, str(args.output or config.report.output_directory)],
        config.report.count_suppression_threshold,
    ) as job:
        result = build_origins_1km(
            year=args.year,
            config_path=args.config,
            output_directory=args.output,
        )
        job.outputs.append(str(result["output"]))
        job.counts["cells"] = int(result["cells"])
        if "eurostat_cells_with_any_missing_value" in result:
            job.counts["eurostat_cells_with_any_missing_value"] = int(
                result["eurostat_cells_with_any_missing_value"]
            )
        if "eurostat_missing_cells" in result:
            for name, count in result["eurostat_missing_cells"].items():
                job.counts[f"eurostat_missing_{name}"] = int(count)
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
