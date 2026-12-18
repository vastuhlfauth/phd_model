"""Build social opportunities and destination flags for sections 7.5 and 7.6."""

from __future__ import annotations

import argparse
import hashlib
import inspect
import json
from pathlib import Path
from typing import Literal

import duckdb
import yaml
from acquire.manifest import load_manifest
from common.config import load_pilot_config
from common.duckdb_io import open_connection
from common.fileio import replace_with_retry
from common.grid import _CELL_ID_BASE
from pydantic import BaseModel, ConfigDict, Field, model_validator

from landgrid.contours import contours_table
from landgrid.nature.pipeline import (
    _file_signature,
    _find_source,
    _output_signatures,
    _run_stage,
    _source_path,
)
from landgrid.origins.job import logged_job
from landgrid.services.code_list import load_config as load_services_config
from landgrid.social import population as social_logic


class DestinationsConfig(BaseModel):
    """Validated bit order, thresholds and paths for destination products."""

    model_config = ConfigDict(extra="forbid")
    states: list[int]
    scenario: Literal["baseline"]
    resolutions_m: tuple[Literal[200], Literal[1000]]
    jobs_minimum: float = Field(gt=0)
    social_thresholds: dict[int, float]
    service_groups: list[str] = Field(min_length=17, max_length=17)
    nature_classes: list[str]
    jobs_pattern: str
    origins_pattern: str
    services_pattern: str
    nature_pattern: str
    social_pattern: str
    destinations_pattern: str
    checkpoint_pattern: str
    report: str
    log_directory: str
    contours_source: str

    @model_validator(mode="after")
    def validate_order(self) -> DestinationsConfig:
        if self.states != [2021, 2023]:
            raise ValueError("destinations must define both states in order")
        if set(self.social_thresholds) != set(self.resolutions_m) or any(
            value < 0 for value in self.social_thresholds.values()
        ):
            raise ValueError("social thresholds must cover both resolutions")
        if self.nature_classes != ["forest", "park", "sea_beach", "river"]:
            raise ValueError("nature bits must retain the section 7.4 order")
        if len(set(self.bit_names())) != len(self.bit_names()):
            raise ValueError("destination bit names must be distinct")
        return self

    def bit_names(self) -> list[str]:
        """Return the permanent bit order, with future types appended."""
        return ["jobs", *self.service_groups, *self.nature_classes, "social"]


def load_config(path: Path) -> DestinationsConfig:
    """Read the section 7.6 destination settings."""
    return DestinationsConfig.model_validate(
        yaml.safe_load(path.read_text(encoding="utf-8"))
    )


def input_paths(root: Path, config: DestinationsConfig, year: int) -> dict[str, Path]:
    """Resolve the four inputs at both resolutions."""
    result = {}
    for kind in ("jobs", "origins", "services", "nature"):
        pattern = getattr(config, f"{kind}_pattern")
        for res in config.resolutions_m:
            resolution = (
                ("200m" if res == 200 else "1km")
                if kind in ("jobs", "origins")
                else str(res)
            )
            result[f"{kind}_{res}"] = root / pattern.format(
                year=year, resolution=resolution
            )
    return result


def _validate_inputs(
    con: duckdb.DuckDBPyConnection,
    config: DestinationsConfig,
    year: int,
    paths: dict[str, Path],
    kinds: tuple[str, ...] = ("jobs", "origins", "services", "nature"),
) -> None:
    """Validate values, keys, grid nesting and per-type counts."""
    for kind in kinds:
        for res in config.resolutions_m:
            table = f"{kind}_{res}"
            con.read_parquet(str(paths[table])).create_view(table, replace=True)
            value = {
                "jobs": "jobs",
                "origins": "ind" if res == 200 else "individuals",
                "services": '"count"',
                "nature": "access_points",
            }[kind]
            integer_check = (
                f" OR {value} != floor({value})"
                if kind in ("services", "nature")
                else ""
            )
            invalid = con.execute(
                f"SELECT count(*) FROM {table} WHERE cell_id IS NULL OR cell_id < 0 "
                "OR typeof(cell_id) NOT IN "
                "('BIGINT', 'INTEGER', 'UBIGINT', 'UINTEGER') "
                f"OR {value} IS NULL OR {value} < 0 OR NOT isfinite({value})"
                f"{integer_check}"
            ).fetchone()[0]
            if invalid:
                raise ValueError(f"{table} has {invalid} invalid cell ids or counts")
            group = (
                '"group"'
                if kind == "services"
                else "class"
                if kind == "nature"
                else None
            )
            if group:
                allowed = (
                    config.service_groups
                    if kind == "services"
                    else config.nature_classes
                )
                unexpected = con.execute(
                    f"SELECT count(*) FROM {table} WHERE year IS DISTINCT FROM ? "
                    f"OR scenario IS DISTINCT FROM ? OR {group} IS NULL "
                    f"OR {group} NOT IN (SELECT unnest(?))",
                    [year, config.scenario, allowed],
                ).fetchone()[0]
                if unexpected:
                    raise ValueError(
                        f"{table} has {unexpected} unexpected types or states"
                    )
            keys = f"cell_id, {group}" if group else "cell_id"
            if not (kind == "origins" and res == 200):
                duplicate = con.execute(
                    f"SELECT count(*) FROM (SELECT {keys} FROM {table} "
                    f"GROUP BY {keys} HAVING count(*) > 1)"
                ).fetchone()[0]
                if duplicate:
                    raise ValueError(f"{table} contains {duplicate} duplicate keys")

    ratio = config.resolutions_m[1] // config.resolutions_m[0]
    parent = (
        f"((cell_id // {_CELL_ID_BASE}) // {ratio}) * {_CELL_ID_BASE} "
        f"+ (cell_id % {_CELL_ID_BASE}) // {ratio}"
    )
    for kind in kinds:
        if kind in ("services", "nature"):
            group = '"group"' if kind == "services" else "class"
            value = '"count"' if kind == "services" else "access_points"
            mismatch = con.execute(f"""
                WITH children AS (
                    SELECT {parent} AS cell_id, {group} AS kind, sum({value}) AS n
                    FROM {kind}_200 GROUP BY ALL
                ), parents AS (
                    SELECT cell_id, {group} AS kind, sum({value}) AS n
                    FROM {kind}_1000 GROUP BY ALL
                )
                SELECT count(*) FROM children FULL JOIN parents USING (cell_id, kind)
                WHERE coalesce(children.n, 0) != coalesce(parents.n, 0)
            """).fetchone()[0]
        else:
            mismatch = con.execute(f"""
                WITH children AS (SELECT DISTINCT {parent} AS cell_id FROM {kind}_200),
                     parents AS (SELECT DISTINCT cell_id FROM {kind}_1000)
                SELECT count(*) FROM children FULL JOIN parents USING (cell_id)
                WHERE children.cell_id IS NULL OR parents.cell_id IS NULL
            """).fetchone()[0]
        if mismatch:
            raise ValueError(
                f"{kind} grid nesting check failed for {mismatch} parent keys"
            )


def _create_membership(con: duckdb.DuckDBPyConnection, source: str) -> None:
    """Mark cell centres covered by a department commune, EPSG:3035 metres."""
    con.execute(f"""
        CREATE OR REPLACE TEMP TABLE cell_membership AS
        SELECT c.res, c.cell_id, bool_or(d.geom IS NOT NULL) AS inside_core
        FROM (
            SELECT res, cell_id,
                   ST_Point((cell_id % {_CELL_ID_BASE}) * res + res / 2.0,
                            (cell_id // {_CELL_ID_BASE}) * res + res / 2.0) AS geom
            FROM ({source})
        ) c LEFT JOIN department_boundary d ON ST_Covers(d.geom, c.geom)
        GROUP BY c.res, c.cell_id
    """)


def build_tables(
    con: duckdb.DuckDBPyConnection,
    year: int,
    config: DestinationsConfig,
    paths: dict[str, Path],
) -> None:
    """Build and independently verify social and flag tables (sections 7.5–7.6)."""
    _validate_inputs(con, config, year, paths)
    for res in config.resolutions_m:
        social_logic.create_social(con, res, year, config.scenario)
    con.execute(
        "CREATE OR REPLACE TEMP TABLE expected_flags "
        "(res INTEGER, cell_id BIGINT, bit INTEGER)"
    )
    for res in config.resolutions_m:
        con.execute(
            f"INSERT INTO expected_flags SELECT ?, cell_id, 0 FROM jobs_{res} "
            "WHERE jobs >= ?",
            [res, config.jobs_minimum],
        )
        for bit, name in enumerate(config.service_groups, 1):
            con.execute(
                f"INSERT INTO expected_flags SELECT ?, cell_id, ? FROM services_{res} "
                'WHERE "group" = ? AND "count" > 0',
                [res, bit, name],
            )
        for bit, name in enumerate(
            config.nature_classes, 1 + len(config.service_groups)
        ):
            con.execute(
                f"INSERT INTO expected_flags SELECT ?, cell_id, ? FROM nature_{res} "
                "WHERE class = ? AND access_points > 0",
                [res, bit, name],
            )
        con.execute(
            f"INSERT INTO expected_flags SELECT ?, cell_id, ? FROM social_{res} "
            "WHERE population > ?",
            [res, config.bit_names().index("social"), config.social_thresholds[res]],
        )
    ratio = config.resolutions_m[1] // config.resolutions_m[0]
    social_bit = config.bit_names().index("social")
    mismatch = con.execute(
        f"""
        WITH children AS (
            SELECT DISTINCT ((cell_id // {_CELL_ID_BASE}) // ?) * {_CELL_ID_BASE}
                          + (cell_id % {_CELL_ID_BASE}) // ? AS cell_id, bit
            FROM expected_flags WHERE res = ? AND bit > 0 AND bit < ?
        )
        SELECT count(*) FROM expected_flags p
        LEFT JOIN children c ON p.cell_id = c.cell_id AND p.bit = c.bit
        WHERE p.res = ? AND p.bit > 0 AND p.bit < ? AND c.cell_id IS NULL
        """,
        [
            ratio,
            ratio,
            config.resolutions_m[0],
            social_bit,
            config.resolutions_m[1],
            social_bit,
        ],
    ).fetchone()[0]
    if mismatch:
        raise ValueError(f"destination flag nesting failed for {mismatch} parent keys")
    _create_membership(con, "SELECT DISTINCT res, cell_id FROM expected_flags")
    con.execute(
        """
        CREATE OR REPLACE TEMP TABLE destination_cells AS
        SELECT ?::INTEGER AS year, ?::VARCHAR AS scenario, e.res, e.cell_id,
               sum(1::BIGINT << e.bit)::BIGINT AS flags, m.inside_core
        FROM expected_flags e JOIN cell_membership m USING (res, cell_id)
        GROUP BY e.res, e.cell_id, m.inside_core
    """,
        [year, config.scenario],
    )
    mismatch = con.execute(
        """
        WITH decoded AS (
            SELECT d.res, d.cell_id, b.bit
            FROM destination_cells d CROSS JOIN range(?) b(bit)
            WHERE (d.flags & (1::BIGINT << b.bit)) != 0
        ), difference AS (
            (SELECT * FROM decoded EXCEPT SELECT * FROM expected_flags)
            UNION ALL
            (SELECT * FROM expected_flags EXCEPT SELECT * FROM decoded)
        )
        SELECT count(*) FROM difference
    """,
        [len(config.bit_names())],
    ).fetchone()[0]
    if mismatch:
        raise ValueError(f"destination flag decoding failed for {mismatch} keys")


def _signature(
    year: int,
    config_path: Path,
    paths: dict[str, Path],
    extra_inputs: tuple[Path, ...],
) -> str:
    functions = (
        DestinationsConfig,
        _validate_inputs,
        _create_membership,
        build_tables,
        _create_boundary,
        social_logic.create_social,
        run_checkpointed_build,
        _run_stage,
    )
    code = "\n".join(inspect.getsource(function) for function in functions)
    fingerprint = hashlib.sha256(
        code.encode("utf-8") + str(_CELL_ID_BASE).encode() + config_path.read_bytes()
    ).hexdigest()
    return hashlib.sha256(
        json.dumps(
            {
                "code_config": fingerprint,
                "year": year,
                "inputs": [
                    _file_signature(path) for path in [*paths.values(), *extra_inputs]
                ],
            },
            sort_keys=True,
        ).encode()
    ).hexdigest()


def run_checkpointed_build(
    con: duckdb.DuckDBPyConnection,
    year: int,
    config: DestinationsConfig,
    config_path: Path,
    paths: dict[str, Path],
    output: Path,
    marker: Path,
    *,
    social_paths: dict[int, Path] | None = None,
    extra_inputs: tuple[Path, ...] = (),
) -> bool:
    """Rebuild when code, configuration, inputs, boundary or outputs change."""
    outputs = [output, *(social_paths or {}).values()]
    signature = _signature(year, config_path, paths, extra_inputs)

    def produce() -> None:
        build_tables(con, year, config, paths)
        for path, query in [
            (output, "SELECT * FROM destination_cells"),
            *(
                (path, f"SELECT * FROM social_{res}")
                for res, path in (social_paths or {}).items()
            ),
        ]:
            path.parent.mkdir(parents=True, exist_ok=True)
            temporary = path.with_suffix(".tmp.parquet")
            con.execute(f"COPY ({query}) TO ? (FORMAT PARQUET)", [str(temporary)])
            replace_with_retry(temporary, path)

    _, reused = _run_stage(outputs, marker, signature, produce)
    return reused


def _create_boundary(
    con: duckdb.DuckDBPyConnection, contours: Path, department: str
) -> None:
    """Load unbuffered 2026 department communes, matching the nature report."""
    source = contours_table(con, contours)
    con.execute(
        f"""
        CREATE OR REPLACE TEMP TABLE department_boundary AS
        SELECT ST_Transform(ST_MakeValid(geom), 'EPSG:4326', 'EPSG:3035',
                            always_xy := true) AS geom
        FROM {source} WHERE departement = ?
    """,
        [department],
    )
    if (
        con.execute(
            "SELECT count(*) FROM department_boundary WHERE geom IS NOT NULL"
        ).fetchone()[0]
        == 0
    ):
        raise ValueError(f"no commune contours for department {department!r}")


def _settings(root: Path) -> tuple[DestinationsConfig, Path, str]:
    config = load_config(root / "config" / "destinations.yaml")
    services = load_services_config(root / "config" / "services.yaml")
    if config.service_groups != list(services.groups):
        raise ValueError(
            "destination service bit order differs from service definitions"
        )
    pilot = load_pilot_config(root / "config" / "pilot.yaml")
    source = _find_source(
        load_manifest(root / "config" / "sources.yaml"), config.contours_source
    )
    return config, _source_path(root, source), pilot.department


def _extra_inputs(root: Path, contours: Path) -> tuple[Path, ...]:
    return (
        contours,
        root / "config" / "pilot.yaml",
        root / "config" / "services.yaml",
        root / "config" / "sources.yaml",
    )


def run_state(root: Path, year: int) -> None:
    """Build one state's social and destination Parquet files."""
    config, contours, department = _settings(root)
    if year not in config.states:
        raise ValueError(f"unsupported state {year}")
    paths = input_paths(root, config, year)
    destination = root / config.destinations_pattern.format(year=year)
    social_paths = {
        res: root / config.social_pattern.format(year=year, resolution=res)
        for res in config.resolutions_m
    }
    marker = root / config.checkpoint_pattern.format(year=year)
    with logged_job(
        root / config.log_directory,
        f"destinations_{year}",
        [str(p) for p in [*paths.values(), contours]],
        0,
    ) as summary:
        con = open_connection()
        try:
            con.execute("LOAD spatial")
            _create_boundary(con, contours, department)
            reused = run_checkpointed_build(
                con,
                year,
                config,
                root / "config" / "destinations.yaml",
                paths,
                destination,
                marker,
                social_paths=social_paths,
                extra_inputs=_extra_inputs(root, contours),
            )
            summary.outputs.extend(
                str(p) for p in [destination, *social_paths.values(), marker]
            )
            summary.counts["checkpoint_reused"] = int(reused)
        finally:
            con.close()


def run_social_build(
    con: duckdb.DuckDBPyConnection,
    year: int,
    config: DestinationsConfig,
    paths: dict[str, Path],
    outputs: dict[int, Path],
) -> None:
    """Write section 7.5 social population per cell at both resolutions."""
    _validate_inputs(con, config, year, paths, ("origins",))
    for res, path in outputs.items():
        social_logic.create_social(con, res, year, config.scenario)
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".tmp.parquet")
        con.execute(
            f"COPY (SELECT * FROM social_{res}) TO ? (FORMAT PARQUET)",
            [str(temporary)],
        )
        replace_with_retry(temporary, path)


def run_social_state(root: Path, year: int) -> None:
    """Build social population outputs without other destination inputs."""
    config = load_config(root / "config" / "destinations.yaml")
    if year not in config.states:
        raise ValueError(f"unsupported state {year}")
    paths = input_paths(root, config, year)
    outputs = {
        res: root / config.social_pattern.format(year=year, resolution=res)
        for res in config.resolutions_m
    }
    inputs = [paths[f"origins_{res}"] for res in config.resolutions_m]
    with logged_job(
        root / config.log_directory, f"social_{year}",
        [str(path) for path in inputs], 0,
    ) as summary:
        con = open_connection()
        try:
            run_social_build(con, year, config, paths, outputs)
            summary.outputs.extend(str(path) for path in outputs.values())
        finally:
            con.close()


def _report_state(
    con: duckdb.DuckDBPyConnection,
    config: DestinationsConfig,
    year: int,
    paths: dict[str, Path],
    destination: Path,
    social_paths: dict[int, Path],
) -> list[dict[str, object]]:
    """Aggregate only department and halo counts, never per-cell values."""
    _validate_inputs(con, config, year, paths)
    con.execute(
        "CREATE OR REPLACE TEMP TABLE destination_cells AS "
        "SELECT * FROM read_parquet(?)",
        [str(destination)],
    )
    for res, path in social_paths.items():
        con.execute(
            f"CREATE OR REPLACE TEMP TABLE social_{res} AS "
            "SELECT * FROM read_parquet(?)",
            [str(path)],
        )
    sources = ["SELECT res, cell_id FROM destination_cells"]
    for res in config.resolutions_m:
        sources.extend(
            (
                f"SELECT {res} res, cell_id FROM jobs_{res} WHERE jobs > 0",
                f"SELECT {res} res, cell_id FROM social_{res}",
            )
        )
    _create_membership(con, " UNION ".join(sources))
    result = []
    social_bit = config.bit_names().index("social")
    for res in config.resolutions_m:
        for area, predicate in (
            ("Core", "m.inside_core"),
            ("Halo (inclusive)", "TRUE"),
            ("Outside core", "NOT m.inside_core"),
        ):
            types = con.execute(
                f"""
                SELECT b.bit, count(*) FROM destination_cells d
                JOIN cell_membership m USING (res, cell_id)
                CROSS JOIN range(?) b(bit)
                WHERE d.res = ? AND {predicate}
                  AND (d.flags & (1::BIGINT << b.bit)) != 0
                GROUP BY b.bit ORDER BY b.bit
            """,
                [len(config.bit_names()), res],
            ).fetchall()
            totals = con.execute(
                f"""
                SELECT count(*), count(*) FILTER (WHERE bit_count(d.flags) = 1),
                       count(*) FILTER (WHERE bit_count(d.flags) BETWEEN 2 AND 3),
                       count(*) FILTER (WHERE bit_count(d.flags) >= 4)
                FROM destination_cells d JOIN cell_membership m USING (res, cell_id)
                WHERE d.res = ? AND {predicate}
            """,
                [res],
            ).fetchone()
            jobs = con.execute(
                f"""
                SELECT count(*) FILTER (WHERE j.jobs > 0),
                       count(*) FILTER (WHERE (coalesce(d.flags, 0) & 1) != 0),
                       coalesce(sum(j.jobs) FILTER (
                           WHERE (coalesce(d.flags, 0) & 1) != 0), 0)
                           / nullif(sum(j.jobs), 0)
                FROM jobs_{res} j JOIN cell_membership m
                    ON m.res = ? AND m.cell_id = j.cell_id
                LEFT JOIN destination_cells d ON d.res = m.res AND d.cell_id = m.cell_id
                WHERE j.jobs > 0 AND {predicate}
            """,
                [res],
            ).fetchone()
            social = con.execute(
                f"""
                SELECT count(*),
                       count(*) FILTER (
                           WHERE (coalesce(d.flags, 0)
                                  & (1::BIGINT << {social_bit})) != 0),
                       coalesce(sum(s.population) FILTER (
                           WHERE (coalesce(d.flags, 0)
                                  & (1::BIGINT << {social_bit})) != 0
                       ), 0) / nullif(sum(s.population), 0)
                FROM social_{res} s JOIN cell_membership m
                    ON m.res = ? AND m.cell_id = s.cell_id
                LEFT JOIN destination_cells d ON d.res = m.res AND d.cell_id = m.cell_id
                WHERE {predicate}
            """,
                [res],
            ).fetchone()
            result.append(
                {
                    "year": year,
                    "res": res,
                    "area": area,
                    "types": dict(types),
                    "totals": totals,
                    "jobs": jobs,
                    "social": social,
                }
            )
    return result


def _percentage(value: float | None) -> str:
    return "n/a" if value is None else f"{100 * value:.1f}%"


def write_report(root: Path) -> Path:
    """Write the two-state aggregate pilot report (sections 7.5 and 7.6)."""
    config, contours, department = _settings(root)
    inputs = []
    for year in config.states:
        inputs.extend(input_paths(root, config, year).values())
    with logged_job(
        root / config.log_directory,
        "destinations_report",
        [str(p) for p in [*inputs, contours]],
        0,
    ) as summary:
        con = open_connection()
        try:
            con.execute("LOAD spatial")
            _create_boundary(con, contours, department)
            rows = []
            for year in config.states:
                paths = input_paths(root, config, year)
                destination = root / config.destinations_pattern.format(year=year)
                social_paths = {
                    res: root / config.social_pattern.format(year=year, resolution=res)
                    for res in config.resolutions_m
                }
                marker = root / config.checkpoint_pattern.format(year=year)
                expected = {
                    "signature": _signature(
                        year,
                        root / "config" / "destinations.yaml",
                        paths,
                        _extra_inputs(root, contours),
                    ),
                    "outputs": _output_signatures(
                        [destination, *social_paths.values()]
                    ),
                }
                if (
                    not marker.is_file()
                    or expected["outputs"] is None
                    or (json.loads(marker.read_text(encoding="utf-8")) != expected)
                ):
                    raise ValueError(
                        f"destination checkpoint is missing or stale for {year}"
                    )
                rows.extend(
                    _report_state(con, config, year, paths, destination, social_paths)
                )
        finally:
            con.close()

        lines = [
            "# Step 5 destinations pilot",
            "",
            "Core membership uses the EPSG:3035 cell centre and 2026 commune "
            "boundaries. Halo counts include the core; outside-core counts are "
            "shown for coverage.",
            "",
            "Jobs and population derive from core-scoped area sources, not full "
            "halo coverage; services and nature reach the halo beyond the core. Some "
            "source cells have centres outside the core, as the tables show. Origins "
            "near the border therefore cannot rely on complete jobs or residents "
            "beyond it until the national run.",
            "The reference jobs and population figures describe all source cells, "
            "including those with centres outside the core.",
            "",
            "Grid checks verify nested parent IDs in all four inputs and exact "
            "service and nature child sums. IDs alone cannot independently prove "
            "the absolute CRS or origin of every input grid.",
            "",
            "## Bit order",
            "",
            "| Bit | Type |",
            "|---:|---|",
        ]
        lines.extend(
            f"| {bit} | {name} |" for bit, name in enumerate(config.bit_names())
        )
        lines.extend(
            [
                "",
                "## Flagged cells by type",
                "",
                "| State | Resolution (m) | Scope | Type | Cells |",
                "|---:|---:|---|---|---:|",
            ]
        )
        for row in rows:
            for bit, name in enumerate(config.bit_names()):
                lines.append(
                    f"| {row['year']} | {row['res']} | {row['area']} | {name} | "
                    f"{row['types'].get(bit, 0)} |"
                )
        lines.extend(
            [
                "",
                "## All destinations",
                "",
                "| State | Resolution (m) | Scope | Cells | 1 type | 2–3 types | "
                "4 or more types |",
                "|---:|---:|---|---:|---:|---:|---:|",
            ]
        )
        for row in rows:
            cells, one, few, many = row["totals"]
            lines.append(
                f"| {row['year']} | {row['res']} | {row['area']} | {cells} | "
                f"{one} | {few} | {many} |"
            )
        for name, key, label in (
            ("Jobs", "jobs", "jobs"),
            ("Social", "social", "residents"),
        ):
            lines.extend(
                [
                    "",
                    f"## {name}",
                    "",
                    f"| State | Resolution (m) | Scope | Cells with {label} | "
                    f"Flagged cells | Share of {label} flagged |",
                    "|---:|---:|---|---:|---:|---:|",
                ]
            )
            for row in rows:
                count, flagged, share = row[key]
                lines.append(
                    f"| {row['year']} | {row['res']} | {row['area']} | {count} | "
                    f"{flagged} | {_percentage(share)} |"
                )
        lines.extend(
            [
                "",
                "## Change in flagged cells, 2021 to 2023",
                "",
                "| Resolution (m) | Scope | Type | 2021 | 2023 | Change |",
                "|---:|---|---|---:|---:|---:|",
            ]
        )
        by_key = {(r["year"], r["res"], r["area"]): r for r in rows}
        for res in config.resolutions_m:
            for area in ("Core", "Halo (inclusive)", "Outside core"):
                old = by_key[(2021, res, area)]["types"]
                new = by_key[(2023, res, area)]["types"]
                for bit, name in enumerate(config.bit_names()):
                    before, after = old.get(bit, 0), new.get(bit, 0)
                    lines.append(
                        f"| {res} | {area} | {name} | {before} | {after} | "
                        f"{after - before:+d} |"
                    )
        target = root / config.report
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = target.with_suffix(".tmp.md")
        temporary.write_text("\n".join(lines) + "\n", encoding="utf-8")
        replace_with_retry(temporary, target)
        summary.outputs.append(str(target))
        return target


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", nargs="?", choices=["report", "social"])
    parser.add_argument("--year", type=int)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    args = parser.parse_args()
    if args.command == "report":
        if args.year is not None:
            parser.error("report uses both states; omit --year")
        write_report(args.root)
    elif args.year is None:
        parser.error("--year is required for a build")
    elif args.command == "social":
        run_social_state(args.root, args.year)
    else:
        run_state(args.root, args.year)


if __name__ == "__main__":
    main()
