"""Raw core-commune jobs keys and national fitting (sections 7.1 and 7.2)."""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
from pathlib import Path
from typing import Any, Literal

import duckdb
import numpy as np
import pyarrow as pa
import yaml
from acquire.manifest import load_manifest
from common.config import load_pilot_config
from common.fileio import replace_with_retry
from pydantic import BaseModel, ConfigDict, Field

from landgrid.jobs.agriculture import _LAND_KINDS, _allocation_config, fit_farm_weights
from landgrid.jobs.allocate import (
    _build_typeact_imputations,
    _centres,
    _choice_provenance,
    _public_config,
    split_population,
)
from landgrid.jobs.construction import stage_construction_sites
from landgrid.jobs.controls import (
    JobsConfig,
    _file_signatures,
    _insert_mapping_rows,
    _read_epci_members,
    _read_workbook,
    _resolve_control_geography,
    _source_path,
    _stage_config_signature,
    load_jobs_config,
)
from landgrid.jobs.ff_premises import national_typeact_samples
from landgrid.jobs.public_sites import _stage_contours
from landgrid.origins.fichiers_fonciers import load_origins_config
from landgrid.origins.job import logged_job, open_restricted_connection


class PopulationAreaConfig(BaseModel):
    """Maximum coastal population-centre fallback distance, in metres (6.3)."""

    model_config = ConfigDict(extra="ignore")
    population_centre_max_distance_m: float = Field(gt=0, allow_inf_nan=False)


def _population_passage(
    path: Path,
    config: JobsConfig,
    year: int,
    source_year: int,
    current: dict[str, str],
    selected_epcis: set[str],
    arrondissements: dict[str, str],
) -> dict[str, str]:
    """Map FF vintages to the census's 2026 control units, including creations."""
    other_years = sorted(
        (
            set(config.census)
            | set(config.premises.vintages.values())
            | {v - 1 for v in config.premises.vintages.values()}
            | {source_year}
        )
        - {year, config.geography.target_year}
    )
    columns = [year, config.geography.target_year, *other_years]
    rows = _read_workbook(
        path,
        "COM",
        config.geography.passage_range,
        f"SELECT {', '.join(f'CODGEO_{y}' for y in columns)} "
        "FROM cog_workbook WHERE NIVGEO = 'COM'",
    )
    geography = _resolve_control_geography(
        [(r[0], r[1]) for r in rows],
        current,
        selected_epcis,
        [
            (r[i], r[1])
            for r in rows
            for i, y in enumerate(columns)
            if y in config.census and y != year
        ],
    )
    if any(r["rule"] == "key_weighted_epci_split" for r in geography.rules):
        raise ValueError("population commune passage crosses EPCIs")
    targets: dict[str, set[str]] = {}
    for row in rows:
        if not row[1]:
            continue
        target = str(row[1]).strip()
        control = geography.member_to_control.get(target, target)
        for i, native in enumerate(row):
            if i != 1 and native:
                targets.setdefault(str(native).strip(), set()).add(control)
    passage = {
        native: next(iter(controls))
        for native, controls in targets.items()
        if len(controls) == 1
    }
    passage.update(geography.source_to_control)
    passage.update(geography.member_to_control)
    for commune in current:
        passage.setdefault(commune, commune)
    passage.update(
        {
            native: passage.get(commune, commune)
            for native, commune in arrondissements.items()
        }
    )
    return passage


def _stage_population_geography(
    con: duckdb.DuckDBPyConnection,
    root: Path,
    config: JobsConfig,
    year: int,
    *,
    epci_relation: str = "members",
) -> None:
    """Stage shared COG control-unit population geography (sections 6.3, 7.1)."""
    origins = load_origins_config(root / "config" / "origins.yaml")
    sources = load_manifest(root / "config" / "sources.yaml")
    epci_path = root / _source_path(sources, config.geography.epci_source)
    passage_path = root / _source_path(sources, config.geography.passage_source)
    current = _read_epci_members(epci_path, None, config.geography)
    selected_epcis = {
        row[0]
        for row in con.sql(f"SELECT DISTINCT epci FROM {epci_relation}").fetchall()
    }
    metadata = (
        root / origins.report.output_directory
        / origins.report.metadata_pattern.format(vintage=config.premises.vintages[year])
    )
    source_year = int(
        json.loads(metadata.read_text(encoding="utf-8"))["cog"]["source_year"]
    )
    passage = _population_passage(
        passage_path, config, year, source_year, current, selected_epcis,
        origins.cog_arrondissements,
    )
    con.execute("CREATE TEMP TABLE passage(native VARCHAR, commune VARCHAR)")
    _insert_mapping_rows(con, "passage", list(passage.items()))
    mapped = con.sql("""
        SELECT DISTINCT r.idcom,p.commune FROM residences r
        JOIN origins o USING(cell_id) JOIN passage p ON r.idcom=p.native
        WHERE r.main_residences>0 AND r.idcom<>p.commune ORDER BY ALL
    """).fetchall()
    logging.getLogger(__name__).warning("Residence control-unit mappings: %s", mapped)
    contours = root / _source_path(sources, config.market.contours_source)
    area_config = root / "config" / "areas.yaml"
    population_config = PopulationAreaConfig.model_validate(
        yaml.safe_load(area_config.read_text(encoding="utf-8"))
    )
    _centres(
        con, contours, origins.downscale.cell_resolution_m, passage,
        max_distance_m=population_config.population_centre_max_distance_m,
    )
    split_population(con, config.report.conservation_relative_tolerance)


def _signatures(paths: list[Path], root: Path) -> dict[str, list[int]]:
    return {
        os.path.relpath(path, root): [path.stat().st_size, path.stat().st_mtime_ns]
        for path in paths
    }


def _check_premises_coverage(
    con: duckdb.DuckDBPyConnection, config: JobsConfig, table: str,
) -> None:
    """Reject missing premises weights in large census communes (section 7.2)."""
    minimum_jobs = next(
        size.min for size in config.noise_size_classes_jobs
        if size.name == "500_to_4999"
    )
    missing = con.execute(f"""
        SELECT o.commune FROM (
            SELECT commune,sum(weight) jobs FROM {table}
            WHERE method='_observed' GROUP BY commune
        ) o LEFT JOIN (
            SELECT commune,sum(weight) weight FROM {table}
            WHERE method='all premises' GROUP BY commune
        ) k USING(commune)
        WHERE o.jobs>=? AND coalesce(k.weight,0)=0 ORDER BY o.commune
    """, [minimum_jobs]).fetchall()
    if missing:
        raise ValueError(f"large census communes have zero premises keys: {missing}")


def _check_key_controls(con: duckdb.DuckDBPyConnection, table: str) -> None:
    missing = con.sql(f"""
        SELECT DISTINCT k.commune,k.epci FROM {table} k ANTI JOIN (
            SELECT * FROM {table} WHERE method='_observed'
        ) o USING(commune,epci,sector) WHERE k.weight>0
    """).fetchall()
    if missing:
        raise ValueError(f"keys belong to unobserved control units: {missing}")


def _remap_cached_control_keys(
    con: duckdb.DuckDBPyConnection, table: str, members_path: Path,
) -> None:
    """Reaggregate intact cached key weights through the controls crosswalk (7.1)."""
    con.read_parquet(str(members_path)).create_view("cached_control_members")
    con.execute(f"""
        CREATE TEMP TABLE remapped_core_keys AS
        SELECT coalesce(m.control_commune,k.commune) commune,
               coalesce(m.epci,k.epci) epci,k.sector,k.method,sum(k.weight) weight
        FROM {table} k LEFT JOIN cached_control_members m ON k.commune=m.commune
        GROUP BY ALL
    """)
    _check_key_controls(con, "remapped_core_keys")


def _write_table(con: duckdb.DuckDBPyConnection, table: str, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp.parquet")
    try:
        con.execute(
            f"COPY (SELECT * FROM {table} ORDER BY ALL) TO ? "
            "(FORMAT PARQUET, COMPRESSION ZSTD)",
            [str(temporary)],
        )
        replace_with_retry(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _input_paths(root: Path, config: JobsConfig, year: int) -> dict[str, Path]:
    origins = load_origins_config(root / "config" / "origins.yaml")
    directory = root / config.report.output_directory
    vintage = config.premises.vintages[year]
    return {
        "origins": root
        / origins.report.output_directory
        / origins.downscale.output_pattern.format(year=year),
        "residences": root
        / origins.report.output_directory
        / origins.report.ff_cell_communes_pattern.format(vintage=vintage),
        "commune_controls": directory / config.report.commune_pattern.format(year=year),
        "premises": directory / config.premises.output_pattern.format(year=year),
        "premises_all": directory
        / config.premises.all_output_pattern.format(year=year),
        "premises_typeact": directory
        / config.premises.typeact_output_pattern.format(year=year),
        "typeact_samples": directory
        / config.premises.typeact_samples_pattern.format(year=year),
        "public_sites": directory
        / config.public_sites.output_pattern.format(year=year),
        "farm_land": directory / config.agriculture.output_pattern.format(year=year),
        "osm": directory / config.premises.osm_pattern.format(vintage=vintage),
    }


def stage_cell_keys(
    con: duckdb.DuckDBPyConnection,
    root: Path,
    config: JobsConfig,
    year: int,
) -> list[Path]:
    """Stage unnormalized keys in m², hectares and individuals; never fit locally."""
    origins = load_origins_config(root / "config" / "origins.yaml")
    sources = load_manifest(root / "config" / "sources.yaml")
    paths = _input_paths(root, config, year)
    for name, path in paths.items():
        if name != "osm":
            con.read_parquet(str(path)).create_view(f"{name}_input")
    con.execute("CREATE TEMP VIEW origins AS SELECT * FROM origins_input")
    con.execute("CREATE TEMP VIEW residences AS SELECT * FROM residences_input")
    epci_path = root / _source_path(sources, config.geography.epci_source)
    passage_path = root / _source_path(sources, config.geography.passage_source)
    metadata = (
        root / origins.report.output_directory
        / origins.report.metadata_pattern.format(vintage=config.premises.vintages[year])
    )
    area_config = root / "config" / "areas.yaml"
    department = load_pilot_config(root / "config" / "pilot.yaml").department
    con.execute(
        """
        CREATE TEMP TABLE members AS
        SELECT DISTINCT commune, epci FROM commune_controls_input
        WHERE starts_with(commune, ?)
    """,
        [department],
    )
    contours = root / _source_path(sources, config.market.contours_source)
    _stage_population_geography(
        con, root, config, year, epci_relation="commune_controls_input"
    )
    con.execute("""
        CREATE TEMP TABLE population AS
        SELECT p.*, m.epci FROM population_all p JOIN members m USING (commune)
    """)
    for name in (
        "premises",
        "premises_all",
        "premises_typeact",
        "public_sites",
        "farm_land",
    ):
        con.execute(f"""
            CREATE TEMP TABLE {name} AS
            SELECT p.* REPLACE (coalesce(g.commune, p.commune) AS commune)
            FROM {name}_input p LEFT JOIN passage g ON p.commune=g.native
        """)
    pool = national_typeact_samples(con, root, year)
    con.read_parquet(str(pool)).create_view("national_typeact_samples")
    con.execute("""
        CREATE TEMP VIEW typeact_samples AS
        SELECT * FROM typeact_samples_input
        UNION ALL SELECT * FROM national_typeact_samples
    """)
    _build_typeact_imputations(con, config.market.typeact_min_premises)
    _stage_contours(con, contours)
    stage_construction_sites(
        con,
        paths["osm"],
        origins.downscale.cell_resolution_m,
        [(tag.tag_key, tag.tag_value) for tag in config.construction.site_tags],
    )
    con.execute("""
        CREATE TEMP TABLE key_premises AS
        SELECT p.cell_id, p.commune, m.epci, p.job_group AS sector,
               p.weight, p.footprint_weight
        FROM premises p JOIN members m USING (commune)
    """)
    con.execute("""
        CREATE TEMP TABLE typeact_weights AS
        SELECT p.cell_id, p.commune, p.epci, p.sector, v.method,
               CASE WHEN v.method='typeact_footprint'
                    THEN p.footprint_weight ELSE p.weight END AS weight
        FROM key_premises p CROSS JOIN
          (VALUES ('typeact'), ('typeact_no_vacancy'), ('typeact_footprint')) v(method)
        UNION ALL
        SELECT cell_id, commune, epci, sector, method, weight
        FROM typeact_imputed_weights
    """)
    con.execute("CREATE TEMP TABLE job_groups(sector VARCHAR)")
    _insert_mapping_rows(con, "job_groups", [(g,) for g in config.job_groups])
    land = " + ".join(f"f.{kind}_m2" for kind in _LAND_KINDS)
    features = "\nUNION ALL\n".join(
        f"SELECT f.cell_id, f.commune, m.epci, 'AZ', '_feature_{kind}', "
        f"f.{kind}_m2/10000.0 FROM farm_land f JOIN members m USING (commune)"
        for kind in _LAND_KINDS
    )
    con.execute(
        f"""
        CREATE TEMP TABLE cell_keys AS
        SELECT cell_id, commune, epci, sector, 'market' AS method, weight
        FROM key_premises
        UNION ALL SELECT cell_id, commune, epci, sector, method, weight
        FROM typeact_weights
        UNION ALL
        SELECT p.cell_id, p.commune, p.epci, g.sector, '_coded_all', p.weight
        FROM key_premises p CROSS JOIN job_groups g
        UNION ALL
        SELECT p.cell_id, p.commune, m.epci, g.sector, v.method,
               CASE WHEN v.method='all_footprint'
                    THEN p.footprint_weight ELSE p.weight END
        FROM premises_all p JOIN members m USING (commune)
        CROSS JOIN job_groups g
        CROSS JOIN (VALUES ('all premises'), ('all_footprint')) v(method)
        UNION ALL
        SELECT p.cell_id, p.commune, p.epci, g.sector, 'individuals', p.individuals
        FROM population p CROSS JOIN job_groups g
        UNION ALL
        SELECT p.cell_id, p.commune, m.epci, p.job_group, v.method,
               CASE WHEN v.method='osm' THEN p.osm_surface
                    WHEN v.method='_uncovered' THEN p.ff_surface
                    ELSE p.osm_surface+p.ff_surface END
        FROM public_sites p JOIN members m USING (commune)
        CROSS JOIN (VALUES ('osm'), ('osm_ff'), ('_uncovered')) v(method)
        UNION ALL
        SELECT cell_id, commune, epci, sector, 'ff_group', weight FROM key_premises
        UNION ALL
        SELECT p.cell_id, p.commune, p.epci, 'FZ', 'construction_threshold',
               p.individuals
        FROM population p JOIN origins o USING (cell_id)
        WHERE o.ind > ?
        UNION ALL
        SELECT s.cell_id, coalesce(g.commune,s.commune), m.epci, 'FZ',
               'construction_sites', s.area_m2
        FROM construction_sites s LEFT JOIN passage g ON s.commune=g.native
        JOIN members m ON m.commune=coalesce(g.commune,s.commune)
        UNION ALL
        SELECT cell_id, commune, epci, 'FZ', '_feature_fz', weight
        FROM typeact_weights WHERE method='typeact' AND sector='FZ'
        UNION ALL
        SELECT f.cell_id, f.commune, m.epci, 'AZ', 'equal_land', ({land})/10000.0
        FROM farm_land f JOIN members m USING (commune)
        UNION ALL
        SELECT f.cell_id, f.commune, m.epci, 'AZ', 'farmyard',
               f.farmyard_m2+f.farm_building_m2
        FROM farm_land f JOIN members m USING (commune)
        UNION ALL {features}
    """,
        [config.construction.population_threshold],
    )
    invalid = con.sql("""
        SELECT count(*) FROM cell_keys WHERE cell_id IS NULL OR commune IS NULL
          OR epci IS NULL OR weight IS NULL OR NOT isfinite(weight) OR weight < 0
    """).fetchone()[0]
    if invalid:
        raise ValueError(f"invalid raw jobs keys: {invalid}")
    return [
        *paths.values(),
        epci_path,
        passage_path,
        metadata,
        contours,
        area_config,
        pool,
        *(
            root / "config" / name
            for name in ("jobs.yaml", "origins.yaml", "pilot.yaml", "sources.yaml")
        ),
    ]


def export_core_keys(year: int, root: Path = Path(".")) -> Path:
    """Write raw commune keys and observations once per core, with no predictions."""
    root = root.resolve()
    config = load_jobs_config(root / "config" / "jobs.yaml")
    directory = root / config.report.output_directory
    directory.mkdir(parents=True, exist_ok=True)
    output = directory / config.report.national_inputs_pattern.format(year=year)
    checkpoint = output.with_suffix(".json")
    department = load_pilot_config(root / "config" / "pilot.yaml").department
    with logged_job(
        root / config.report.logs_directory,
        f"jobs_core_keys_{year}",
        [],
        config.report.small_count_threshold,
    ) as job:
        if output.is_file() and checkpoint.is_file():
            saved = json.loads(checkpoint.read_text(encoding="utf-8"))
            inputs = saved.get("inputs", {})
            if (
                saved.get("version") == 1
                and inputs == _signatures([root / p for p in inputs], root)
                and saved.get("output") == _signatures([output], root)
            ):
                with duckdb.connect() as check:
                    check.read_parquet(str(output)).create_view("saved_raw_keys")
                    try:
                        _check_premises_coverage(check, config, "saved_raw_keys")
                        try:
                            _check_key_controls(check, "saved_raw_keys")
                        except ValueError as error:
                            logging.getLogger(__name__).warning(
                                "Remapping cached control keys: %s", error
                            )
                            members_path = directory / (
                                config.report.commune_members_pattern.format(year=year)
                            )
                            _remap_cached_control_keys(
                                check, "saved_raw_keys", members_path
                            )
                            _check_premises_coverage(
                                check, config, "remapped_core_keys"
                            )
                            _write_table(check, "remapped_core_keys", output)
                            saved["inputs"].update(_signatures([members_path], root))
                            saved["output"] = _signatures([output], root)
                            checkpoint.write_text(
                                json.dumps(saved, indent=2) + "\n", encoding="utf-8"
                            )
                    except ValueError as error:
                        logging.getLogger(__name__).warning(
                            "Rebuilding keys: %s", error
                        )
                    else:
                        job.outputs = [str(output.relative_to(root))]
                        return output
        con, spill = open_restricted_connection(directory)
        try:
            inputs = stage_cell_keys(con, root, config, year)
            if ("population_centre_counts",) in con.sql("SHOW TABLES").fetchall():
                counts = con.sql("SELECT * FROM population_centre_counts")
                job.counts.update(zip(counts.columns, counts.fetchone(), strict=True))
            con.execute(
                """
                CREATE TEMP TABLE raw_core_keys AS
                SELECT commune, epci, sector, method, sum(weight)::DOUBLE AS weight
                FROM cell_keys WHERE starts_with(commune, ?)
                GROUP BY commune, epci, sector, method
                UNION ALL
                SELECT commune, epci, sector, '_observed', jobs
                FROM commune_controls_input
                WHERE classification='group' AND starts_with(commune, ?)
            """,
                [department, department],
            )
            _check_premises_coverage(con, config, "raw_core_keys")
            _check_key_controls(con, "raw_core_keys")
            _write_table(con, "raw_core_keys", output)
            checkpoint.write_text(
                json.dumps(
                    {
                        "version": 1,
                        "inputs": _signatures(inputs, root),
                        "output": _signatures([output], root),
                    },
                    indent=2,
                )
                + "\n",
                encoding="utf-8",
            )
            job.counts["raw_key_rows"] = con.sql(
                "SELECT count(*) FROM raw_core_keys"
            ).fetchone()[0]
            job.outputs = [
                str(output.relative_to(root)),
                str(checkpoint.relative_to(root)),
            ]
        finally:
            con.close()
            spill.cleanup()
    return output


def fit_national_keys(
    con: duckdb.DuckDBPyConnection,
) -> dict[str, dict[str, Any]]:
    """Fit whole metropolitan EPCIs, holding out every EPCI for scoring (7.1)."""
    specifications = {
        "construction_fitted": ("FZ", ["_feature_fz", "all premises", "individuals"]),
        "fitted_land": ("AZ", [f"_feature_{k}" for k in _LAND_KINDS]),
        "fitted_land_individuals": (
            "AZ",
            [f"_feature_{k}" for k in _LAND_KINDS] + ["individuals"],
        ),
    }
    result = {}
    for method, (sector, columns) in specifications.items():
        expressions = ", ".join(
            f"coalesce(sum(k.weight) FILTER (WHERE k.method='{column}'),0)"
            for column in columns
        )
        rows = con.execute(
            f"""
            SELECT o.commune, o.epci, o.weight, {expressions}
            FROM raw_keys o LEFT JOIN raw_keys k
              ON k.commune=o.commune AND k.epci=o.epci AND k.sector=o.sector
              AND k.method<>'_observed'
            WHERE o.method='_observed' AND o.sector=?
            GROUP BY o.commune, o.epci, o.weight ORDER BY o.epci, o.commune
        """,
            [sector],
        ).fetchall()
        epcis = np.array([r[1] for r in rows], dtype=np.str_)
        jobs = np.array([r[2] for r in rows], dtype=np.float64)
        features = np.array([r[3:] for r in rows], dtype=np.float64)
        heldout, full = fit_farm_weights(features, jobs, epcis)
        result[method] = {
            "sector": sector,
            "features": columns,
            "full": full.tolist(),
            "heldout": {epci: weights.tolist() for epci, weights in heldout.items()},
        }
    return result


def materialize_fitted_weights(
    con: duckdb.DuckDBPyConnection,
    fits: dict[str, dict[str, Any]],
    *,
    cross_validate: bool,
    source: str = "raw_keys",
) -> None:
    """Apply saved coefficients to raw keys; no fitting occurs at area allocation."""
    coefficients = [
        {
            "method": method,
            "epci": epci,
            "sector": fit["sector"],
            "feature": feature,
            "coefficient": coefficient,
        }
        for method, fit in fits.items()
        for epci, heldout in fit["heldout"].items()
        for feature, coefficient in zip(
            fit["features"], heldout if cross_validate else fit["full"], strict=True
        )
    ]
    con.register("_coefficients", pa.Table.from_pylist(coefficients))
    id_column = "k.cell_id," if source == "cell_keys" else ""
    group_id = "k.cell_id," if source == "cell_keys" else ""
    con.execute(f"""
        CREATE OR REPLACE TEMP TABLE fitted_keys AS
        SELECT {id_column} k.commune, k.epci, k.sector, c.method,
               sum(k.weight*c.coefficient)::DOUBLE AS weight
        FROM {source} k JOIN _coefficients c
          ON k.epci=c.epci AND k.sector=c.sector AND k.method=c.feature
        GROUP BY {group_id} k.commune, k.epci, k.sector, c.method
    """)


def candidate_options(config: JobsConfig) -> list[tuple[str, str, str, int]]:
    """Return the existing candidate fallback chains, in priority order (7.2)."""
    result = []
    public = set(config.public_sites.amenity)
    for group in config.job_groups:
        if group == "AZ":
            methods = [
                "equal_land",
                "farmyard",
                "fitted_land",
                "fitted_land_individuals",
                "ff_group",
                "all premises",
                "individuals",
            ]
        elif group in public:
            methods = ["osm", "osm_ff", "ff_group", "all premises", "individuals"]
        else:
            methods = [
                "market",
                "typeact",
                "typeact_no_vacancy",
                "typeact_footprint",
                "all_footprint",
                "all premises",
                "individuals",
            ]
            if group == "FZ":
                methods += [
                    "construction_threshold",
                    "construction_sites",
                    "construction_fitted",
                ]
        for method in methods:
            fallbacks = [method]
            if group in public:
                if method == "osm":
                    fallbacks += ["ff_group"]
                elif method == "ff_group":
                    fallbacks += ["osm"]
                elif method == "osm_ff":
                    fallbacks += ["osm", "_uncovered"]
            elif method in (
                "market",
                "typeact",
                "typeact_no_vacancy",
                "typeact_footprint",
            ):
                fallbacks += ["_coded_all"]
            if method != "individuals":
                if method != "all_footprint" and "all premises" not in fallbacks:
                    fallbacks += ["all premises"]
                fallbacks += ["individuals"]
            result.extend(
                (group, method, key, priority) for priority, key in enumerate(fallbacks)
            )
    return result


def allocate_national_candidates(
    con: duckdb.DuckDBPyConnection,
    config: JobsConfig,
) -> None:
    """Normalize all candidate keys over complete EPCIs, never over area fragments."""
    _check_key_controls(con, "raw_keys")
    con.execute("""
        CREATE OR REPLACE TEMP TABLE candidate_options(
            sector VARCHAR, method VARCHAR, key_method VARCHAR, priority INTEGER)
    """)
    _insert_mapping_rows(con, "candidate_options", candidate_options(config))
    con.execute("""
        CREATE OR REPLACE TEMP TABLE all_keys AS
        SELECT * FROM raw_keys WHERE method<>'_observed'
        UNION ALL SELECT * FROM fitted_keys
    """)
    con.execute("""
        CREATE OR REPLACE TEMP TABLE selected_keys AS
        WITH totals AS (
            SELECT epci, sector, method, sum(weight) weight
            FROM all_keys GROUP BY ALL
        ), available AS (
            SELECT DISTINCT o.epci, c.sector, c.method, c.key_method, c.priority
            FROM raw_keys o JOIN candidate_options c ON o.sector=c.sector
            JOIN totals t ON t.epci=o.epci AND t.sector=c.sector
                         AND t.method=c.key_method AND t.weight>0
            WHERE o.method='_observed'
        )
        SELECT * EXCLUDE(priority) FROM available
        QUALIFY row_number() OVER (
            PARTITION BY epci, sector, method ORDER BY priority
        )=1
    """)
    missing = con.sql("""
        SELECT count(*) FROM (
            SELECT DISTINCT o.epci, o.sector, c.method
            FROM raw_keys o JOIN candidate_options c USING(sector)
            ANTI JOIN selected_keys s
              ON s.epci=o.epci AND s.sector=o.sector AND s.method=c.method
            WHERE o.method='_observed' AND o.weight>0
        )
    """).fetchone()[0]
    if missing:
        raise ValueError(f"positive national controls lack candidate keys: {missing}")
    con.execute("""
        CREATE OR REPLACE TEMP TABLE national_predictions AS
        WITH controls AS (
            SELECT epci,sector,sum(weight) jobs FROM raw_keys
            WHERE method='_observed' GROUP BY epci,sector
        ), normalized AS (
            SELECT k.commune,k.epci,k.sector,s.method,s.key_method,
                c.jobs*k.weight/sum(k.weight) OVER (
                    PARTITION BY k.epci,k.sector,s.method
                ) AS jobs
            FROM all_keys k JOIN selected_keys s
              ON k.epci=s.epci AND k.sector=s.sector AND k.method=s.key_method
            JOIN controls c ON k.epci=c.epci AND k.sector=c.sector
        )
        SELECT o.commune,o.epci,o.sector,c.method,s.key_method,
               coalesce(sum(n.jobs),0)::DOUBLE jobs
        FROM raw_keys o
        JOIN (SELECT DISTINCT sector,method FROM candidate_options) c USING(sector)
        LEFT JOIN selected_keys s
          ON s.epci=o.epci AND s.sector=o.sector AND s.method=c.method
        LEFT JOIN normalized n
          ON n.commune=o.commune AND n.epci=o.epci AND n.sector=o.sector
             AND n.method=c.method
        WHERE o.method='_observed'
        GROUP BY o.commune,o.epci,o.sector,c.method,s.key_method
    """)
    errors = con.execute("""
        SELECT count(*) FROM (
            SELECT epci,sector,sum(weight) jobs FROM raw_keys
            WHERE method='_observed' GROUP BY ALL
        ) o JOIN (
            SELECT epci,sector,method,sum(jobs) jobs FROM national_predictions
            GROUP BY ALL
        ) p USING(epci,sector)
        WHERE abs(o.jobs-p.jobs)>?*greatest(1,abs(o.jobs))
    """, [config.report.conservation_relative_tolerance]).fetchone()[0]
    if errors:
        raise ValueError(
            f"candidate predictions do not conserve EPCI controls: {errors}"
        )


def _check_raw_inputs(path: Path, area: Path) -> None:
    saved = json.loads(path.with_suffix(".json").read_text(encoding="utf-8"))
    if (
        saved.get("version") != 1
        or saved.get("inputs") != _signatures([area / p for p in saved["inputs"]], area)
        or saved.get("output") != _signatures([path], area)
    ):
        raise ValueError(f"stale raw core keys: {path}")


def build_raw_choice(root: Path) -> tuple[Path, Path]:
    """Score nationally fitted candidates, publish the report before allocation."""
    from common.areas import area_root, metropolitan_departments, resolve_area

    from landgrid.jobs.allocate import _choice_payload, _market_choice_payload

    config = load_jobs_config(root / "config" / "jobs.yaml")
    years = sorted(config.premises.vintages)
    all_scores = {}
    all_fits = {}
    input_hashes = {}
    candidate_hashes = {}
    for year in years:
        paths = []
        for department in metropolitan_departments():
            area = area_root(resolve_area(f"d{department}", root), root)
            path = (
                area
                / config.report.output_directory
                / (config.report.national_inputs_pattern.format(year=year))
            )
            _check_raw_inputs(path, area)
            paths.append(path)
            input_hashes[os.path.relpath(path, root)] = hashlib.sha256(
                path.read_bytes()
            ).hexdigest()
        directory = root / config.report.national_directory
        directory.mkdir(parents=True, exist_ok=True)
        con, spill = open_restricted_connection(directory)
        try:
            con.read_parquet([str(p) for p in paths]).create_view("raw_keys")
            duplicate = con.sql("""
                SELECT count(*) FROM (
                    SELECT commune,epci,sector,method FROM raw_keys
                    GROUP BY ALL HAVING count(*)<>1
                )
            """).fetchone()[0]
            if duplicate:
                raise ValueError(f"duplicate raw core keys: {duplicate}")
            _check_premises_coverage(con, config, "raw_keys")
            controls = directory / config.report.commune_pattern.format(year=year)
            con.read_parquet(str(controls)).create_view("national_commune_controls")
            errors = con.execute(
                """
                SELECT count(*) FROM (
                    SELECT commune,epci,sector,jobs FROM national_commune_controls
                    WHERE classification='group'
                ) c FULL JOIN (
                    SELECT commune,epci,sector,weight FROM raw_keys
                    WHERE method='_observed'
                ) o USING(commune,epci,sector)
                WHERE c.commune IS NULL OR o.commune IS NULL
                   OR abs(c.jobs-o.weight)>?*greatest(1,abs(c.jobs))
            """,
                [config.report.conservation_relative_tolerance],
            ).fetchone()[0]
            if errors:
                raise ValueError(
                    f"raw core observations differ from controls: {errors}"
                )
            fits = fit_national_keys(con)
            all_fits[str(year)] = fits
            materialize_fitted_weights(con, fits, cross_validate=True)
            allocate_national_candidates(con, config)
            rows = con.sql("""
                SELECT p.sector,p.method,
                    0.5*sum(abs(p.jobs-o.weight))/nullif(sum(o.weight),0) AS d
                FROM national_predictions p JOIN raw_keys o
                  ON p.commune=o.commune AND p.epci=o.epci AND p.sector=o.sector
                WHERE o.method='_observed' GROUP BY p.sector,p.method
            """).fetchall()
            scores = {}
            for group, method, value in rows:
                if value is None or not np.isfinite(value):
                    raise ValueError(
                        f"undefined national score: {year}/{group}/{method}"
                    )
                scores.setdefault(group, {})[method] = float(value)
            all_scores[year] = scores
            materialize_fitted_weights(con, fits, cross_validate=False)
            allocate_national_candidates(con, config)
            output = directory / config.report.national_candidates_pattern.format(
                year=year
            )
            _write_table(con, "national_predictions", output)
            candidate_hashes[os.path.relpath(output, root)] = hashlib.sha256(
                output.read_bytes()
            ).hexdigest()
        finally:
            con.close()
            spill.cleanup()
    payload = _market_choice_payload(
        [{g: all_scores[y][g] for g in config.market.groups} for y in years],
        config.market.groups,
    )
    for groups, methods in (
        (
            list(_public_config(root, config).groups),
            ("osm", "osm_ff", "ff_group", "all premises", "individuals"),
        ),
        (
            ["AZ"],
            (
                "equal_land",
                "farmyard",
                "fitted_land",
                "fitted_land_individuals",
                "ff_group",
                "all premises",
                "individuals",
            ),
        ),
    ):
        selected = _choice_payload(
            {
                g: {m: [all_scores[y][g][m] for y in years] for m in methods}
                for g in groups
            },
            methods,
        )
        for field in (
            "chosen_methods",
            "dissimilarity",
            "mean_dissimilarity",
            "margin_to_next",
        ):
            payload[field].update(selected[field])
    choice = root / config.report.national_directory / config.market.choice_file
    previous = choice if choice.is_file() else (
        root / config.report.output_directory / config.market.choice_file
    )
    old = json.loads(previous.read_text(encoding="utf-8"))
    gironde = old.get("gironde_choice", old["chosen_methods"])
    payload.update(
        {
            "years": years,
            "scope": "national_core_communes",
            "national_fit_version": 1,
            "raw_core_inputs": input_hashes,
            "candidate_sha256": candidate_hashes,
            "fitted_coefficients": all_fits,
            "gironde_choice": gironde,
        }
    )
    lines = [
        "# National jobs key choice",
        "",
        "Raw core communes are counted once; complete metropolitan EPCIs are",
        "assembled before leave-one-EPCI-out scoring. Final coefficients are",
        "fitted on all EPCIs; allocation never fits locally.",
        "",
        "| Group | National | Gironde | Changed | Mean D |",
        "|---|---|---|---|---:|",
    ]
    for group in config.job_groups:
        method = payload["chosen_methods"][group]
        lines.append(
            f"| {group} | {method} | {gironde[group]} | "
            f"{method != gironde[group]} | "
            f"{payload['mean_dissimilarity'][group][method]:.2%} |"
        )
    report = root / config.report.national_choice_report
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text("\n".join(lines) + "\n", encoding="utf-8")
    temporary = choice.with_suffix(".tmp.json")
    try:
        temporary.write_text(
            json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        replace_with_retry(temporary, choice)
    finally:
        temporary.unlink(missing_ok=True)
    return choice, report


def write_raw_targets(root: Path) -> list[Path]:
    """Select final national predictions, conserving each EPCI once (section 7.1)."""
    config = load_jobs_config(root / "config" / "jobs.yaml")
    choice_path = root / config.report.national_directory / config.market.choice_file
    choice = json.loads(choice_path.read_text(encoding="utf-8"))
    outputs = []
    for year in choice["years"]:
        directory = root / config.report.national_directory
        candidates = directory / config.report.national_candidates_pattern.format(
            year=year
        )
        if (
            hashlib.sha256(candidates.read_bytes()).hexdigest()
            != (choice["candidate_sha256"][os.path.relpath(candidates, root)])
        ):
            raise ValueError("national candidate predictions changed")
        con, spill = open_restricted_connection(directory)
        try:
            con.execute("CREATE TEMP TABLE choices(sector VARCHAR,method VARCHAR)")
            _insert_mapping_rows(con, "choices", list(choice["chosen_methods"].items()))
            con.read_parquet(str(candidates)).create_view("candidates")
            con.execute("""
                CREATE TEMP TABLE targets AS
                SELECT c.* FROM candidates c JOIN choices USING(sector,method)
            """)
            communes = directory / config.report.commune_pattern.format(year=year)
            con.read_parquet(str(communes)).create_view("commune_controls")
            coverage_errors = con.sql("""
                SELECT count(*) FROM (
                    SELECT commune,epci,sector FROM commune_controls
                    WHERE classification='group'
                ) c FULL JOIN (
                    SELECT commune,epci,sector,count(*) n FROM targets GROUP BY ALL
                ) t USING(commune,epci,sector)
                WHERE c.commune IS NULL OR t.commune IS NULL OR t.n<>1
            """).fetchone()[0]
            if coverage_errors:
                raise ValueError(
                    f"national target commune coverage is incomplete: {coverage_errors}"
                )
            controls = directory / config.report.epci_pattern.format(year=year)
            con.read_parquet(str(controls)).create_view("controls")
            errors = con.execute(
                """
                SELECT count(*) FROM (
                    SELECT epci,sector,jobs FROM controls WHERE classification='group'
                ) e FULL JOIN (
                    SELECT epci,sector,sum(jobs) jobs FROM targets GROUP BY ALL
                ) t USING(epci,sector)
                WHERE e.epci IS NULL OR t.epci IS NULL
                   OR abs(e.jobs-t.jobs)>?*greatest(1,abs(e.jobs))
            """,
                [config.report.conservation_relative_tolerance],
            ).fetchone()[0]
            if errors:
                raise ValueError(
                    f"national targets do not conserve EPCI controls: {errors}"
                )
            output = directory / config.report.allocation_targets_pattern.format(
                year=year
            )
            _write_table(con, "targets", output)
            outputs.append(output)
        finally:
            con.close()
            spill.cleanup()
    return outputs


def allocate_area_keys(
    root: Path,
    year: int,
    groups: list[str],
    category: Literal["market", "public", "agriculture"],
    national_controls: Path,
) -> Path:
    """Apply persisted full national coefficients and commune targets to cells."""
    from landgrid.jobs.allocate import write_allocation_product

    root = root.resolve()
    config = load_jobs_config(root / "config" / "jobs.yaml")
    directory = root / config.report.output_directory
    choice_path = directory / config.market.choice_file
    choice = json.loads(choice_path.read_text(encoding="utf-8"))
    if choice.get("national_fit_version") != 1:
        raise ValueError("national fitted choice is missing; run choose-jobs")
    raw = directory / config.report.national_inputs_pattern.format(year=year)
    _check_raw_inputs(raw, root)
    repo = (root / "data" / "raw").resolve().parent.parent
    raw_relative = os.path.relpath(raw, repo)
    if hashlib.sha256(raw.read_bytes()).hexdigest() != (
        choice["raw_core_inputs"].get(raw_relative)
    ):
        raise ValueError("area raw core keys changed; rerun national choice")
    settings = (
        config.market
        if category == "market"
        else _public_config(root, config)
        if category == "public"
        else _allocation_config(root)
    )
    output = directory / settings.output_pattern.format(year=year)
    report = directory / settings.validation_pattern.format(year=year)
    checkpoint = directory / settings.checkpoint_pattern.format(year=year)
    targets = national_controls / config.report.allocation_targets_pattern.format(
        year=year
    )
    candidates = national_controls / config.report.national_candidates_pattern.format(
        year=year
    )
    if hashlib.sha256(candidates.read_bytes()).hexdigest() != (
        choice["candidate_sha256"].get(os.path.relpath(candidates, repo))
    ):
        raise ValueError("national candidate keys changed; rerun national choice")
    choices = {group: choice["chosen_methods"][group] for group in groups}
    provenance = _choice_provenance(root, choice_path, choices, applied=True)
    with logged_job(
        root / config.report.logs_directory,
        f"jobs_{year}_{category}",
        [str(raw), str(targets)],
        config.report.small_count_threshold,
    ) as job:
        if all(path.is_file() for path in (output, report, checkpoint)):
            from landgrid.jobs.outputs import _check_allocation_checkpoint

            try:
                _check_allocation_checkpoint(
                    root,
                    config,
                    category,
                    year,
                    checkpoint,
                    output,
                    choice_path,
                    choices,
                )
            except ValueError as error:
                logging.getLogger(__name__).warning("Rebuilding allocation: %s", error)
            else:
                job.outputs = [
                    str(p.relative_to(root)) for p in (output, report, checkpoint)
                ]
                return output
        con, spill = open_restricted_connection(directory)
        try:
            inputs = stage_cell_keys(con, root, config, year)
            fits = choice["fitted_coefficients"][str(year)]
            materialize_fitted_weights(
                con, fits, cross_validate=False, source="cell_keys"
            )
            con.execute("""
                CREATE TEMP TABLE all_cell_keys AS
                SELECT cell_id,commune,epci,sector,method,sum(weight) weight
                FROM (
                    SELECT * FROM cell_keys UNION ALL SELECT * FROM fitted_keys
                ) GROUP BY ALL
            """)
            con.read_parquet(str(targets)).create_view("national_targets")
            con.read_parquet(str(candidates)).create_view("national_candidates")
            con.execute(
                "CREATE TEMP TABLE chosen_groups(sector VARCHAR,method VARCHAR)"
            )
            _insert_mapping_rows(con, "chosen_groups", list(choices.items()))
            department = load_pilot_config(root / "config" / "pilot.yaml").department
            con.execute(
                """
                CREATE TEMP TABLE local_targets AS
                SELECT t.* FROM national_targets t
                JOIN chosen_groups USING(sector,method)
                WHERE starts_with(t.commune, ?)
            """,
                [department],
            )
            mismatch = con.execute(
                """
                SELECT count(*) FROM local_targets t
                FULL JOIN (
                    SELECT c.* FROM national_candidates c
                    JOIN chosen_groups USING(sector,method)
                    WHERE starts_with(c.commune, ?)
                ) c USING(commune,epci,sector,method)
                WHERE t.commune IS NULL OR c.commune IS NULL
                   OR t.key_method IS DISTINCT FROM c.key_method
                   OR t.jobs IS DISTINCT FROM c.jobs
            """,
                [department],
            ).fetchone()[0]
            if mismatch:
                raise ValueError("national targets differ from chosen predictions")
            con.execute("""
                CREATE TEMP TABLE chosen_allocated AS
                SELECT k.cell_id,k.commune,k.epci,k.sector,t.method,
                    t.jobs*k.weight/sum(k.weight) OVER (
                        PARTITION BY k.commune,k.epci,k.sector
                    ) AS jobs
                FROM all_cell_keys k JOIN local_targets t
                  ON k.commune=t.commune AND k.epci=t.epci AND k.sector=t.sector
                     AND k.method=t.key_method
                WHERE k.weight>0
            """)
            errors = con.execute(
                """
                SELECT count(*) FROM local_targets t LEFT JOIN (
                    SELECT commune,epci,sector,sum(jobs) jobs FROM chosen_allocated
                    GROUP BY ALL
                ) a USING(commune,epci,sector)
                WHERE abs(t.jobs-coalesce(a.jobs,0))>?*greatest(1,abs(t.jobs))
            """,
                [config.report.conservation_relative_tolerance],
            ).fetchone()[0]
            if errors:
                raise ValueError(
                    "area cell keys do not conserve national commune targets"
                )
            write_allocation_product(con, output)
            report.write_text(
                "# National jobs area allocation\n\n"
                "Persisted national coefficients applied; no local fit.\n"
                f"National choice SHA256: {provenance['sha256']}\n"
                "Core commune targets conserved within configured tolerance.\n",
                encoding="utf-8",
            )
            signature = {
                "version": {"market": 6, "public": 3, "agriculture": 4}[category],
                "allocation_product_version": 3,
                "config": _stage_config_signature(root, config, category, year),
                "inputs": _signatures(
                    [*inputs, raw, targets, candidates, choice_path], root
                ),
                "national_fit_version": 1,
            }
            if category == "market":
                signature["construction"] = config.construction.model_dump(mode="json")
            checkpoint.write_text(
                json.dumps(
                    {
                        "signature": signature,
                        "choice_provenance": provenance,
                        "outputs": _file_signatures([output, report], root),
                    },
                    indent=2,
                )
                + "\n",
                encoding="utf-8",
            )
            job.outputs = [
                str(p.relative_to(root)) for p in (output, report, checkpoint)
            ]
        finally:
            con.close()
            spill.cleanup()
    return output


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--year", type=int, required=True)
    parser.add_argument("--root", type=Path, default=Path("."))
    args = parser.parse_args(argv)
    print(f"Raw core keys: {export_core_keys(args.year, args.root)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
