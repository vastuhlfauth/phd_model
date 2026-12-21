"""Market employment allocation and validation in jobs (sections 7.1 and 7.2)."""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import math
import time
from pathlib import Path
from typing import Any

import duckdb
import numpy as np
import yaml
from acquire.manifest import load_manifest
from common.config import load_pilot_config
from common.fileio import replace_with_retry
from numpy.typing import NDArray
from pydantic import BaseModel, ConfigDict, model_validator

from landgrid.contours import contours_table
from landgrid.jobs.construction import (
    construction_features,
    materialize_fitted_key,
    stage_construction_sites,
)
from landgrid.jobs.controls import (
    JobsConfig,
    _data_outputs_match,
    _file_signatures,
    _insert_mapping_rows,
    _read_epci_members,
    _read_passage,
    _source_path,
    _stage_config_signature,
    load_jobs_config,
    national_allocation_targets_path,
    register_control_views,
)
from landgrid.origins.fichiers_fonciers import load_origins_config
from landgrid.origins.job import logged_job, open_restricted_connection

logger = logging.getLogger(__name__)

CHOICE_METHODS = (
    "market",
    "typeact",
    "typeact_footprint",
    "all_footprint",
    "all premises",
    "individuals",
)
PUBLIC_METHODS = ("osm", "osm_ff", "ff_group", "all premises", "individuals")
CONSTRUCTION_METHODS = (
    "construction_threshold",
    "construction_sites",
    "construction_fitted",
)
MARKET_SCORE_METHODS = CHOICE_METHODS + CONSTRUCTION_METHODS


class PublicAllocationConfig(BaseModel):
    """Public allocation groups and restricted annual products."""

    model_config = ConfigDict(extra="forbid")
    groups: list[str]
    output_pattern: str
    validation_pattern: str
    scores_pattern: str
    checkpoint_pattern: str
    minimum_class_communes: int

    @model_validator(mode="after")
    def validate_settings(self) -> PublicAllocationConfig:
        if (
            not self.groups
            or len(self.groups) != len(set(self.groups))
            or self.minimum_class_communes < 1
        ):
            raise ValueError("public groups must be nonempty and unique")
        for pattern in (
            self.output_pattern,
            self.validation_pattern,
            self.scores_pattern,
            self.checkpoint_pattern,
        ):
            if Path(pattern).name != pattern or "{year}" not in pattern:
                raise ValueError(
                    "public output patterns must be local and year-specific"
                )
        return self


def _public_config(root: Path, config: JobsConfig) -> PublicAllocationConfig:
    """Read public settings without changing the existing site-build signature."""
    settings = PublicAllocationConfig.model_validate(
        yaml.safe_load(
            (root / "config" / "jobs_public.yaml").read_text(encoding="utf-8")
        )
    )
    if set(settings.groups) != set(config.na5["OQ"]):
        raise ValueError("public allocation groups must match NA5 OQ")
    return settings


def _write_text_atomic(path: Path, text: str) -> None:
    """Replace a restricted text product only after it has been fully written."""
    temporary = path.with_suffix(f".tmp{path.suffix}")
    try:
        temporary.write_text(text, encoding="utf-8")
        replace_with_retry(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def write_allocation_product(
    connection: duckdb.DuckDBPyConnection, output: Path
) -> None:
    """Write chosen 200 m jobs by cell, commune and EPCI (sections 7.1, 7.6)."""
    invalid = connection.sql("""
        SELECT count(*) FROM chosen_allocated
        WHERE cell_id IS NULL OR commune IS NULL OR epci IS NULL OR sector IS NULL
           OR jobs IS NULL OR NOT isfinite(jobs) OR jobs < 0
    """).fetchone()[0]
    if invalid:
        raise ValueError("chosen allocation contains invalid rows")
    temporary = output.with_suffix(".tmp.parquet")
    try:
        connection.sql("""
            SELECT cell_id, commune, epci, sector, sum(jobs)::DOUBLE AS jobs
            FROM chosen_allocated
            GROUP BY cell_id, commune, epci, sector
            ORDER BY cell_id, commune, epci, sector
        """).write_parquet(str(temporary), compression="zstd")
        replace_with_retry(temporary, output)
    finally:
        temporary.unlink(missing_ok=True)


def _choice_provenance(
    root: Path,
    choice_path: Path,
    choices: dict[str, str],
    *,
    applied: bool,
) -> dict[str, object]:
    """Describe the exact choice entries used by a restricted allocation."""
    if applied and not choice_path.is_file():
        raise FileNotFoundError(choice_path)
    return {
        "applied": applied,
        "file": str(choice_path.relative_to(root)) if applied else None,
        "sha256": (
            hashlib.sha256(choice_path.read_bytes()).hexdigest() if applied else None
        ),
        "methods_by_group": dict(sorted(choices.items())),
    }


def _score_values(payload: dict[str, Any]) -> dict[str, Any]:
    """Unwrap score-only comparison metadata while accepting older score files."""
    scores = payload.get("scores", payload)
    if not isinstance(scores, dict):
        raise ValueError("invalid jobs comparison score payload")
    return scores


def _choice_payload(
    scores: dict[str, dict[str, list[float]]],
    allowed_methods: tuple[str, ...] = CHOICE_METHODS,
) -> dict:
    """Choose lowest two-year mean commune dissimilarity (section 7.2)."""
    chosen: dict[str, str] = {}
    margins: dict[str, float] = {}
    means: dict[str, dict[str, float]] = {}
    for group, methods in scores.items():
        if set(methods) != set(allowed_methods):
            raise ValueError(f"incomplete key scores for {group}")
        if any(
            len(values) != 2 or any(not math.isfinite(v) or v < 0 for v in values)
            for values in methods.values()
        ):
            raise ValueError(f"invalid two-year scores for {group}")
        means[group] = {method: sum(methods[method]) / 2 for method in allowed_methods}
        ranked = sorted(allowed_methods, key=lambda method: means[group][method])
        chosen[group] = ranked[0]
        margins[group] = means[group][ranked[1]] - means[group][ranked[0]]
    return {
        "chosen_methods": chosen,
        "dissimilarity": scores,
        "mean_dissimilarity": means,
        "margin_to_next": margins,
    }


def _choice_change_messages(
    previous: dict[str, str], selected: dict[str, str]
) -> list[str]:
    """Report changed or unchanged group entries without restricted counts."""
    return [
        f"Choice {group}: unchanged ({method})"
        if previous.get(group) == method
        else (
            f"Choice {group}: {previous.get(group, 'not previously chosen')} "
            f"-> {method}"
        )
        for group, method in sorted(selected.items())
    ]


def _market_choice_payload(
    annual_scores: list[dict[str, dict[str, float]]],
    groups: list[str],
) -> dict:
    """Choose market keys, comparing construction candidates only for FZ."""
    if len(annual_scores) != 2 or "FZ" not in groups:
        raise ValueError("market choice requires two years and the FZ group")
    for data in annual_scores:
        if set(data) != set(groups):
            raise ValueError("market scores have an incomplete group set")
        for group in groups:
            if not set(CHOICE_METHODS).issubset(data[group]):
                raise ValueError(f"incomplete market scores for {group}")
        if not set(CONSTRUCTION_METHODS).issubset(data["FZ"]):
            raise ValueError("incomplete FZ construction scores")

    scores = {
        group: {
            method: [data[group][method] for data in annual_scores]
            for method in CHOICE_METHODS
        }
        for group in groups
    }
    fz_scores = {
        **scores["FZ"],
        **{
            method: [data["FZ"][method] for data in annual_scores]
            for method in CONSTRUCTION_METHODS
        },
    }
    payload = _choice_payload(scores)
    fz_payload = _choice_payload(
        {"FZ": fz_scores}, CHOICE_METHODS + CONSTRUCTION_METHODS
    )
    for field in (
        "chosen_methods",
        "dissimilarity",
        "mean_dissimilarity",
        "margin_to_next",
    ):
        payload[field]["FZ"] = fz_payload[field]["FZ"]
    return payload


def _apply_choices(
    connection: duckdb.DuckDBPyConnection,
    groups: list[str],
    choices: dict[str, str],
    *,
    include_construction: bool = False,
) -> None:
    """Select one previously conserved allocation per group (section 7.1)."""
    from landgrid.jobs.agriculture import FARM_METHODS

    allowed_methods = set(CHOICE_METHODS) | set(PUBLIC_METHODS) | set(FARM_METHODS)
    if include_construction:
        allowed_methods.update(CONSTRUCTION_METHODS)
    if set(choices) != set(groups) or any(
        method not in allowed_methods for method in choices.values()
    ):
        raise ValueError("invalid or incomplete market key choices")
    connection.execute(
        "CREATE TEMP TABLE chosen_methods(sector VARCHAR, method VARCHAR)"
    )
    connection.executemany(
        "INSERT INTO chosen_methods VALUES (?, ?)", list(choices.items())
    )
    allocation_source = (
        "SELECT * FROM allocated "
        "UNION ALL SELECT * FROM construction_selected_allocated"
        if include_construction else "SELECT * FROM allocated"
    )
    connection.execute("""
        CREATE TEMP TABLE chosen_allocated AS
        SELECT a.* FROM (""" + allocation_source + """) a
        JOIN chosen_methods c USING (sector, method)
    """)


def _reallocate_chosen_by_commune_targets(
    connection: duckdb.DuckDBPyConnection,
    targets_path: Path,
    department: str,
    tolerance: float,
) -> None:
    """Apply national commune totals to each core commune's local cell weights."""
    connection.read_parquet(str(targets_path)).create_view(
        "national_allocation_targets_input"
    )
    connection.execute("""
        CREATE TEMP TABLE local_targets AS
        SELECT commune, epci, sector, method, jobs
        FROM national_allocation_targets_input
        WHERE starts_with(commune, ?)
    """, [department])
    invalid_targets = connection.sql("""
        SELECT count(*) FROM (
            SELECT commune, sector FROM local_targets
            GROUP BY ALL HAVING count(*) <> 1
        )
    """).fetchone()[0]
    mismatch = connection.sql("""
        SELECT count(*) FROM local_targets t
        ANTI JOIN chosen_methods m USING (sector, method)
    """).fetchone()[0]
    if invalid_targets or mismatch:
        raise ValueError("invalid or unchosen national commune allocation targets")
    connection.execute("""
        CREATE TEMP TABLE local_weights AS
        SELECT a.*, sum(a.jobs) OVER (
            PARTITION BY a.commune, a.sector
        ) AS commune_weight
        FROM chosen_allocated a
        SEMI JOIN local_targets t
          ON a.commune=t.commune AND a.epci=t.epci
         AND a.sector=t.sector AND a.method=t.method
    """)
    missing_weights = connection.sql("""
        SELECT count(*) FROM local_targets t
        LEFT JOIN (
            SELECT commune, epci, sector, method, max(commune_weight) commune_weight
            FROM local_weights GROUP BY ALL
        ) w USING (commune, epci, sector, method)
        WHERE t.jobs > 0 AND coalesce(w.commune_weight, 0) <= 0
    """).fetchone()[0]
    if missing_weights:
        raise ValueError("positive national commune target has no local cell weights")
    connection.execute("""
        CREATE TEMP TABLE reallocated_chosen AS
        SELECT w.method, w.epci, w.sector, w.cell_id, w.commune,
               t.jobs * w.jobs / nullif(w.commune_weight, 0) AS jobs
        FROM local_weights w JOIN local_targets t
          USING (commune, epci, sector, method)
        WHERE w.commune_weight > 0
    """)
    errors = connection.execute("""
        SELECT count(*) FROM local_targets t
        LEFT JOIN (
            SELECT commune, epci, sector, sum(jobs) jobs
            FROM reallocated_chosen GROUP BY ALL
        ) a USING (commune, epci, sector)
        WHERE abs(t.jobs - coalesce(a.jobs, 0)) > ? * greatest(1, abs(t.jobs))
    """, [tolerance]).fetchone()[0]
    if errors:
        raise ValueError("national commune allocation does not conserve targets")
    connection.execute("DROP TABLE chosen_allocated")
    connection.execute(
        "ALTER TABLE reallocated_chosen RENAME TO chosen_allocated"
    )


def allocate_public_keys(
    connection: duckdb.DuckDBPyConnection, groups: list[str], tolerance: float
) -> None:
    """Allocate public keys in m² or individuals, conserving EPCI jobs (7.1)."""
    if not groups or len(groups) != len(set(groups)):
        raise ValueError("public groups must be nonempty and unique")
    connection.execute("CREATE TEMP TABLE requested_groups(sector VARCHAR)")
    connection.executemany(
        "INSERT INTO requested_groups VALUES (?)", [(g,) for g in groups]
    )
    connection.execute("""
        CREATE TEMP TABLE selected_controls AS
        SELECT c.* FROM controls c JOIN requested_groups g USING (sector)
    """)
    invalid = connection.sql("""
        SELECT count(*) FROM selected_controls
        WHERE epci IS NULL OR jobs IS NULL OR NOT isfinite(jobs) OR jobs < 0
    """).fetchone()[0]
    duplicates = connection.sql("""
        SELECT count(*) FROM (SELECT epci, sector FROM selected_controls
                              GROUP BY ALL HAVING count(*) > 1)
    """).fetchone()[0]
    if invalid or duplicates:
        raise ValueError("invalid or duplicate EPCI controls")
    for table, columns in (
        ("public_sites", ("osm_surface", "ff_surface")),
        ("premises", ("weight",)),
        ("premises_all", ("weight",)),
        ("population", ("individuals",)),
    ):
        conditions = " OR ".join(
            f"{column} IS NULL OR NOT isfinite({column}) OR {column} < 0"
            for column in columns
        )
        if connection.sql(
            f"SELECT count(*) FROM {table} WHERE cell_id IS NULL OR commune IS NULL "
            f"OR epci IS NULL OR {conditions}"
        ).fetchone()[0]:
            raise ValueError(f"invalid {table} weights")
    connection.execute("""
        CREATE TEMP TABLE public_weights AS
        SELECT 'osm' AS method, epci, job_group AS sector, cell_id, commune,
               osm_surface AS weight FROM public_sites
        UNION ALL
        SELECT 'osm_ff', epci, job_group, cell_id, commune,
               osm_surface + ff_surface FROM public_sites
        UNION ALL
        SELECT 'uncovered_ff', epci, job_group, cell_id, commune,
               ff_surface FROM public_sites
        UNION ALL
        SELECT 'ff_group', epci, job_group, cell_id, commune, weight FROM premises
        UNION ALL
        SELECT 'all premises', c.epci, c.sector, p.cell_id, p.commune, p.weight
        FROM selected_controls c JOIN premises_all p USING (epci)
        UNION ALL
        SELECT 'individuals', c.epci, c.sector, p.cell_id, p.commune, p.individuals
        FROM selected_controls c JOIN population p USING (epci)
    """)
    connection.execute("""
        CREATE TEMP TABLE allocation_fallbacks AS
        WITH sums AS (
            SELECT epci, sector, method, sum(weight) AS weight
            FROM public_weights GROUP BY ALL
        ), availability AS (
            SELECT c.epci, c.sector, m.method,
                   coalesce(o.weight, 0) AS osm,
                   coalesce(u.weight, 0) AS uncovered_ff,
                   coalesce(f.weight, 0) AS ff_group,
                   coalesce(a.weight, 0) AS all_premises,
                   coalesce(p.weight, 0) AS individuals
            FROM selected_controls c CROSS JOIN
              (VALUES ('osm'), ('osm_ff'), ('ff_group'), ('all premises'),
                      ('individuals')) m(method)
            LEFT JOIN sums o ON o.epci=c.epci AND o.sector=c.sector AND o.method='osm'
            LEFT JOIN sums u ON u.epci=c.epci AND u.sector=c.sector
                            AND u.method='uncovered_ff'
            LEFT JOIN sums f ON f.epci=c.epci AND f.sector=c.sector
                            AND f.method='ff_group'
            LEFT JOIN sums a ON a.epci=c.epci AND a.sector=c.sector
                            AND a.method='all premises'
            LEFT JOIN sums p ON p.epci=c.epci AND p.sector=c.sector
                            AND p.method='individuals'
        ), chosen AS (
            SELECT *,
                CASE
                    WHEN method='osm' AND osm > 0 THEN 'own'
                    WHEN method='osm' AND ff_group > 0 THEN 'ff_group'
                    WHEN method='ff_group' AND ff_group > 0 THEN 'own'
                    WHEN method='ff_group' AND osm > 0 THEN 'osm'
                    WHEN method='osm_ff' AND osm > 0 AND uncovered_ff > 0 THEN 'own'
                    WHEN method='osm_ff' AND osm > 0 THEN 'osm'
                    WHEN method='osm_ff' AND uncovered_ff > 0 THEN 'uncovered_ff'
                    WHEN method='all premises' AND all_premises > 0 THEN 'own'
                    WHEN method='individuals' AND individuals > 0 THEN 'own'
                    WHEN method <> 'individuals' AND all_premises > 0
                        THEN 'all premises'
                    WHEN individuals > 0 THEN 'individuals'
                    ELSE 'none'
                END AS fallback
            FROM availability
        )
        SELECT epci, sector, method, fallback,
               CASE WHEN fallback='own' THEN method ELSE fallback END AS key_method
        FROM chosen
    """)
    no_key = connection.sql("""
        SELECT c.epci, c.sector, f.method FROM selected_controls c
        JOIN allocation_fallbacks f USING (epci, sector)
        WHERE c.jobs > 0 AND f.fallback='none'
        ORDER BY c.epci, c.sector, f.method
    """).fetchall()
    if no_key:
        raise ValueError(f"positive EPCI control has no allocation key: {no_key}")
    connection.execute("""
        CREATE TEMP TABLE allocated AS
        SELECT f.method, w.epci, w.sector, w.cell_id, w.commune,
               c.jobs * w.weight / sum(w.weight) OVER
                 (PARTITION BY f.method, w.epci, w.sector) AS jobs
        FROM public_weights w JOIN selected_controls c USING (epci, sector)
        JOIN allocation_fallbacks f ON f.epci=w.epci AND f.sector=w.sector
                                   AND f.key_method=w.method
        WHERE w.weight > 0
    """)
    error = connection.execute(
        """
        SELECT count(*) FROM selected_controls c JOIN allocation_fallbacks f
          USING (epci, sector)
        LEFT JOIN (SELECT method, epci, sector, sum(jobs) jobs
                   FROM allocated GROUP BY ALL) a
          ON a.method=f.method AND a.epci=c.epci AND a.sector=c.sector
        WHERE abs(c.jobs - coalesce(a.jobs, 0)) > ? * greatest(1, abs(c.jobs))
    """,
        [tolerance],
    ).fetchone()[0]
    if error:
        raise ValueError("allocated jobs do not conserve EPCI controls")


def split_population(connection: duckdb.DuckDBPyConnection, tolerance: float) -> None:
    """Split cell individuals by commune residences, then by centre (section 6.3)."""
    invalid = connection.sql("""
        SELECT count(*) FROM origins WHERE cell_id IS NULL OR ind IS NULL
          OR NOT isfinite(ind) OR ind < 0
    """).fetchone()[0]
    duplicates = connection.sql("""
        SELECT count(*) FROM (
            SELECT cell_id FROM origins GROUP BY cell_id HAVING count(*) > 1
        )
    """).fetchone()[0]
    if invalid or duplicates:
        raise ValueError("invalid or duplicate origin cells")
    invalid = connection.sql("""
        SELECT count(*) FROM residences r JOIN origins o USING (cell_id)
        WHERE r.idcom IS NULL OR r.main_residences IS NULL
           OR NOT isfinite(r.main_residences) OR r.main_residences < 0
    """).fetchone()[0]
    unmapped = connection.sql("""
        SELECT count(*) FROM residences r JOIN origins o USING (cell_id)
        ANTI JOIN passage p ON r.idcom = p.native WHERE r.main_residences > 0
    """).fetchone()[0]
    if invalid or unmapped:
        codes = connection.sql("""
            SELECT DISTINCT r.idcom FROM residences r JOIN origins o USING(cell_id)
            ANTI JOIN passage p ON r.idcom=p.native
            WHERE r.main_residences>0 ORDER BY r.idcom
        """).fetchall()
        raise ValueError(
            f"invalid or unmapped cell-commune residences: invalid={invalid}, "
            f"unmapped={unmapped}, codes={[r[0] for r in codes]}"
        )
    connection.execute("""
        CREATE TEMP TABLE population_centre_fallback AS
        SELECT o.cell_id, o.ind FROM origins o
        LEFT JOIN (SELECT cell_id, sum(main_residences) AS residences
                   FROM residences GROUP BY cell_id) r USING (cell_id)
        WHERE o.ind > 0 AND coalesce(r.residences, 0) = 0
    """)
    missing_centres = connection.sql("""
        SELECT count(*) FROM (
            SELECT f.cell_id FROM population_centre_fallback f
            LEFT JOIN centres c USING (cell_id)
            GROUP BY f.cell_id HAVING count(c.commune) <> 1
        )
    """).fetchone()[0]
    if missing_centres:
        raise ValueError("population fallback centres must match exactly one commune")
    connection.execute("""
        CREATE TEMP TABLE population_all AS
        WITH weights AS (
            SELECT r.cell_id, p.commune, sum(r.main_residences) AS weight
            FROM residences r JOIN passage p ON r.idcom = p.native
            JOIN origins o USING (cell_id)
            WHERE r.main_residences > 0 GROUP BY r.cell_id, p.commune
        ), shares AS (
            SELECT cell_id, commune, weight,
                   sum(weight) OVER (PARTITION BY cell_id) AS total FROM weights
        )
        SELECT s.cell_id, s.commune, o.ind * s.weight / s.total AS individuals
        FROM shares s JOIN origins o USING (cell_id) WHERE o.ind > 0
        UNION ALL
        SELECT f.cell_id, c.commune, f.ind
        FROM population_centre_fallback f JOIN centres c USING (cell_id)
    """)
    error = connection.execute(
        """
        SELECT count(*) FROM origins o LEFT JOIN
            (SELECT cell_id, sum(individuals) AS ind
             FROM population_all GROUP BY cell_id) p
            USING (cell_id)
        WHERE abs(o.ind - coalesce(p.ind, 0)) > ? * greatest(1, abs(o.ind))
    """,
        [tolerance],
    ).fetchone()[0]
    if error:
        raise ValueError("population split does not conserve cell individuals")


def allocate_keys(
    connection: duckdb.DuckDBPyConnection,
    groups: list[str],
    tolerance: float,
    typeact_min_premises: int,
) -> None:
    """Allocate market and typeact keys, retaining provenance (section 7.1)."""
    if not groups or len(groups) != len(set(groups)):
        raise ValueError("market groups must be nonempty and unique")
    if typeact_min_premises < 1:
        raise ValueError("typeact minimum sample must be positive")
    connection.execute("CREATE TEMP TABLE requested_groups(sector VARCHAR)")
    connection.executemany(
        "INSERT INTO requested_groups VALUES (?)", [(g,) for g in groups]
    )
    connection.execute("""
        CREATE TEMP TABLE selected_controls AS
        SELECT c.* FROM controls c JOIN requested_groups g USING (sector)
    """)
    invalid = connection.sql("""
        SELECT count(*) FROM selected_controls
        WHERE jobs IS NULL OR NOT isfinite(jobs) OR jobs < 0
    """).fetchone()[0]
    duplicates = connection.sql("""
        SELECT count(*) FROM (SELECT epci, sector FROM selected_controls
                              GROUP BY ALL HAVING count(*) > 1)
    """).fetchone()[0]
    if invalid or duplicates:
        raise ValueError("invalid or duplicate EPCI controls")
    connection.execute("""
        CREATE TEMP TABLE all_premises AS
        SELECT cell_id, commune, epci, sum(weight)::DOUBLE AS weight,
               sum(footprint_weight)::DOUBLE AS footprint_weight
        FROM premises GROUP BY ALL
    """)
    connection.execute("""
        CREATE TEMP TABLE all_professional AS
        SELECT * FROM premises_all
    """)
    _build_typeact_imputations(connection, typeact_min_premises)
    connection.execute("""
        CREATE TEMP TABLE typeact_key_weights AS
        SELECT 'typeact' AS method, epci, job_group AS sector, cell_id, commune,
               sum(weight)::DOUBLE AS weight
        FROM premises GROUP BY epci, job_group, cell_id, commune
        UNION ALL
        SELECT 'typeact_no_vacancy', epci, job_group, cell_id, commune,
               sum(weight)::DOUBLE
        FROM premises GROUP BY epci, job_group, cell_id, commune
        UNION ALL
        SELECT 'typeact_footprint', epci, job_group, cell_id, commune,
               sum(footprint_weight)::DOUBLE
        FROM premises GROUP BY epci, job_group, cell_id, commune
        UNION ALL
        SELECT method, epci, sector, cell_id, commune, weight
        FROM typeact_imputed_weights
    """)
    connection.execute("""
        CREATE TEMP TABLE allocation_fallbacks AS
        WITH key_weights AS (
            SELECT 'market' AS method, epci, job_group AS sector, weight
            FROM premises
            UNION ALL
            SELECT method, epci, sector, weight FROM typeact_key_weights
        ), group_sum AS (
            SELECT method, epci, sector, sum(weight) AS weight
            FROM key_weights GROUP BY ALL
        ), all_sum AS (
            SELECT epci, sum(weight) AS weight
            FROM all_premises GROUP BY epci
        ), professional_sum AS (
            SELECT epci, sum(weight) AS weight,
                   sum(footprint_weight) AS footprint_weight
            FROM all_professional GROUP BY epci
        ), pop_sum AS (
            SELECT epci, sum(individuals) AS weight FROM population GROUP BY epci
        )
        SELECT c.epci, c.sector, m.method,
            CASE WHEN m.method = 'individuals'
                       AND coalesce(p.weight, 0) > 0 THEN 'individuals'
                 WHEN m.method = 'individuals' THEN 'none'
                 WHEN m.method = 'all_footprint'
                       AND coalesce(ap.footprint_weight, 0) > 0 THEN 'all_footprint'
                 WHEN m.method = 'all_footprint'
                       AND coalesce(p.weight, 0) > 0 THEN 'individuals'
                 WHEN m.method = 'all premises'
                       AND coalesce(ap.weight, 0) > 0 THEN 'all_professional'
                 WHEN m.method = 'all premises'
                       AND coalesce(p.weight, 0) > 0 THEN 'individuals'
                 WHEN coalesce(g.weight, 0) > 0 THEN 'group'
                 WHEN coalesce(a.weight, 0) > 0 THEN 'all premises'
                 WHEN coalesce(p.weight, 0) > 0 THEN 'individuals'
                 ELSE 'none' END AS fallback
        FROM selected_controls c
        CROSS JOIN (VALUES ('market'), ('typeact'), ('typeact_no_vacancy'),
                           ('typeact_footprint'), ('all_footprint'),
                           ('all premises'), ('individuals')) m(method)
        LEFT JOIN group_sum g ON g.epci = c.epci AND g.sector = c.sector
                              AND g.method = m.method
        LEFT JOIN all_sum a ON a.epci = c.epci
        LEFT JOIN professional_sum ap ON ap.epci = c.epci
        LEFT JOIN pop_sum p ON p.epci = c.epci
    """)
    no_key = connection.sql("""
        SELECT count(*) FROM selected_controls c JOIN allocation_fallbacks f
            USING (epci, sector)             WHERE c.jobs > 0 AND f.fallback = 'none'
    """).fetchone()[0]
    if no_key:
        raise ValueError("positive EPCI control has no allocation key")
    connection.execute("""
        CREATE TEMP TABLE allocation_weights AS
        WITH key_weights AS (
            SELECT 'market' AS method, epci, job_group AS sector, cell_id,
                   commune, weight FROM premises
            UNION ALL
            SELECT method, epci, sector, cell_id, commune, weight
            FROM typeact_key_weights
        ), group_weights AS (
            SELECT f.method, g.epci, g.sector, g.cell_id, g.commune, g.weight
            FROM key_weights g JOIN allocation_fallbacks f
              ON f.epci = g.epci AND f.sector = g.sector AND f.method = g.method
            WHERE f.fallback = 'group' AND g.weight > 0
        ), all_weights AS (
            SELECT c.epci, c.sector, p.cell_id, p.commune, p.weight
            FROM selected_controls c JOIN all_premises p USING (epci) WHERE p.weight > 0
        ), pop_weights AS (
            SELECT c.epci, c.sector, p.cell_id, p.commune, p.individuals AS weight
            FROM selected_controls c JOIN population p USING (epci)
            WHERE p.individuals > 0
        )
        SELECT * FROM group_weights
        UNION ALL
        SELECT f.method, a.* FROM all_weights a JOIN allocation_fallbacks f
          USING (epci, sector) WHERE f.fallback = 'all premises'
        UNION ALL
        SELECT f.method, c.epci, c.sector, p.cell_id, p.commune, p.footprint_weight
        FROM selected_controls c JOIN all_professional p USING (epci)
        JOIN allocation_fallbacks f ON f.epci = c.epci AND f.sector = c.sector
        WHERE f.fallback = 'all_footprint' AND p.footprint_weight > 0
        UNION ALL
        SELECT f.method, c.epci, c.sector, p.cell_id, p.commune, p.weight
        FROM selected_controls c JOIN all_professional p USING (epci)
        JOIN allocation_fallbacks f ON f.epci = c.epci AND f.sector = c.sector
        WHERE f.fallback = 'all_professional' AND p.weight > 0
        UNION ALL
        SELECT f.method, p.* FROM pop_weights p JOIN allocation_fallbacks f
          USING (epci, sector) WHERE f.fallback = 'individuals'
    """)
    method_values = """
        (VALUES ('market'), ('typeact'), ('typeact_no_vacancy'),
                ('typeact_footprint'), ('all_footprint'),
                ('all premises'), ('individuals'))
    """
    missing_benchmark = connection.sql("""
        SELECT count(*) FROM selected_controls c CROSS JOIN
            """ + method_values + """ m(method)
        WHERE c.jobs > 0 AND NOT EXISTS (
            SELECT 1 FROM allocation_weights w
            WHERE w.epci = c.epci AND w.sector = c.sector AND w.method = m.method
        )
    """).fetchone()[0]
    if missing_benchmark:
        raise ValueError("positive control has no benchmark key")
    connection.execute("""
        CREATE TEMP TABLE allocated AS
        SELECT w.method, w.epci, w.sector, w.cell_id, w.commune,
               c.jobs * w.weight / sum(w.weight) OVER
                   (PARTITION BY w.method, w.epci, w.sector) AS jobs
        FROM allocation_weights w JOIN selected_controls c USING (epci, sector)
    """)
    error = connection.execute(
        """
        SELECT count(*) FROM selected_controls c CROSS JOIN
            """ + method_values + """ m(method)
        LEFT JOIN (SELECT method, epci, sector, sum(jobs) AS jobs
                   FROM allocated GROUP BY ALL) a
          ON a.method = m.method AND a.epci = c.epci AND a.sector = c.sector
        WHERE abs(c.jobs - coalesce(a.jobs, 0)) > ? * greatest(1, abs(c.jobs))
    """,
        [tolerance],
    ).fetchone()[0]
    if error:
        raise ValueError("allocated jobs do not conserve EPCI controls")


def allocate_construction_keys(
    connection: duckdb.DuckDBPyConnection, tolerance: float
) -> None:
    """Allocate FZ keys in m² or people with fallback (sections 7.1 and 7.2)."""
    connection.execute("""
        CREATE TEMP TABLE construction_key_weights AS
        SELECT 'construction_threshold' AS method, epci, 'FZ' AS sector,
               cell_id, commune, weight
        FROM construction_dense_population
        UNION ALL
        SELECT 'construction_sites', m.epci, 'FZ', s.cell_id, s.commune, s.area_m2
        FROM construction_sites s JOIN members m USING (commune)
        UNION ALL
        SELECT 'construction_fitted', epci, 'FZ', cell_id, commune, weight
        FROM construction_fitted_key
    """)
    invalid = connection.sql("""
        SELECT count(*) FROM construction_key_weights
        WHERE method IS NULL OR epci IS NULL OR cell_id IS NULL OR commune IS NULL
           OR weight IS NULL OR NOT isfinite(weight) OR weight < 0
    """).fetchone()[0]
    if invalid:
        raise ValueError("invalid construction key weights")
    connection.execute("""
        CREATE TEMP TABLE construction_fallbacks AS
        WITH sums AS (
            SELECT epci, method, sum(weight) AS weight
            FROM construction_key_weights GROUP BY ALL
        ), all_premises AS (
            SELECT epci, sum(weight) AS weight FROM premises_all GROUP BY epci
        ), population AS (
            SELECT epci, sum(individuals) AS weight FROM population GROUP BY epci
        )
        SELECT c.epci, c.sector, m.method,
               CASE WHEN coalesce(k.weight, 0) > 0 THEN 'own'
                    WHEN coalesce(a.weight, 0) > 0 THEN 'all premises'
                    WHEN coalesce(p.weight, 0) > 0 THEN 'individuals'
                    ELSE 'none' END AS fallback
        FROM selected_controls c
        CROSS JOIN (VALUES
            ('construction_threshold'), ('construction_sites'),
            ('construction_fitted')
        ) m(method)
        LEFT JOIN sums k ON k.epci=c.epci AND k.method=m.method
        LEFT JOIN all_premises a ON a.epci=c.epci
        LEFT JOIN population p ON p.epci=c.epci
        WHERE c.sector='FZ'
    """)
    no_key = connection.sql("""
        SELECT count(*) FROM selected_controls c
        JOIN construction_fallbacks f USING (epci, sector)
        WHERE c.jobs > 0 AND f.fallback='none'
    """).fetchone()[0]
    if no_key:
        raise ValueError("positive FZ control has no construction fallback key")
    connection.execute("""
        CREATE TEMP TABLE construction_allocated AS
        WITH selected_weights AS (
            SELECT k.method, k.epci, k.sector, k.cell_id, k.commune, k.weight
            FROM construction_key_weights k JOIN construction_fallbacks f
              USING (epci, sector, method)
            WHERE f.fallback='own' AND k.weight > 0
            UNION ALL
            SELECT f.method, c.epci, c.sector, p.cell_id, p.commune, p.weight
            FROM selected_controls c JOIN premises_all p USING (epci)
            JOIN construction_fallbacks f USING (epci, sector)
            WHERE f.fallback='all premises' AND p.weight > 0
              AND c.sector='FZ'
            UNION ALL
            SELECT f.method, c.epci, c.sector, p.cell_id, p.commune,
                   p.individuals AS weight
            FROM selected_controls c JOIN population p USING (epci)
            JOIN construction_fallbacks f USING (epci, sector)
            WHERE f.fallback='individuals' AND p.individuals > 0
              AND c.sector='FZ'
        )
        SELECT w.method, w.epci, w.sector, w.cell_id, w.commune,
               c.jobs * w.weight / sum(w.weight)
                   OVER (PARTITION BY w.method, w.epci, w.sector) AS jobs
        FROM selected_weights w JOIN selected_controls c USING (epci, sector)
    """)
    errors = connection.execute("""
        SELECT count(*) FROM selected_controls c
        JOIN construction_fallbacks f USING (epci, sector)
        LEFT JOIN (
            SELECT method, epci, sector, sum(jobs) AS jobs
            FROM construction_allocated GROUP BY ALL
        ) a USING (method, epci, sector)
        WHERE abs(c.jobs-coalesce(a.jobs, 0)) > ?
            * greatest(1, abs(c.jobs))
    """, [tolerance]).fetchone()[0]
    if errors:
        raise ValueError("construction allocations do not conserve FZ controls")


def _select_construction_allocation(
    connection: duckdb.DuckDBPyConnection,
    method: str,
    tolerance: float,
) -> None:
    """Prepare the chosen FZ construction key, fitting the final key on all EPCIs."""
    if method not in CONSTRUCTION_METHODS:
        connection.execute("""
            CREATE TEMP TABLE construction_selected_allocated AS
            SELECT * FROM construction_allocated WHERE false
        """)
        return
    if method != "construction_fitted":
        connection.execute(
            """
            CREATE TEMP TABLE construction_selected_allocated AS
            SELECT * FROM construction_allocated WHERE method=?
            """,
            [method],
        )
        return

    connection.execute("DROP TABLE construction_fitted_key")
    materialize_fitted_key(connection, cross_validate=False)
    connection.execute("""
        CREATE TEMP TABLE construction_selected_fallbacks AS
        WITH key_totals AS (
            SELECT epci, sum(weight) AS weight
            FROM construction_fitted_key GROUP BY epci
        ), premise_totals AS (
            SELECT epci, sum(weight) AS weight FROM premises_all GROUP BY epci
        ), population_totals AS (
            SELECT epci, sum(individuals) AS weight FROM population GROUP BY epci
        )
        SELECT c.epci, c.sector,
               CASE WHEN coalesce(k.weight, 0) > 0 THEN 'own'
                    WHEN coalesce(a.weight, 0) > 0 THEN 'all premises'
                    WHEN coalesce(p.weight, 0) > 0 THEN 'individuals'
                    ELSE 'none' END AS fallback
        FROM selected_controls c
        LEFT JOIN key_totals k USING (epci)
        LEFT JOIN premise_totals a USING (epci)
        LEFT JOIN population_totals p USING (epci)
        WHERE c.sector='FZ'
    """)
    no_key = connection.sql("""
        SELECT count(*) FROM selected_controls c
        JOIN construction_selected_fallbacks f USING (epci, sector)
        WHERE c.jobs > 0 AND f.fallback='none'
    """).fetchone()[0]
    if no_key:
        raise ValueError("positive FZ control has no final construction key")
    connection.execute("""
        CREATE TEMP TABLE construction_selected_allocated AS
        WITH selected_weights AS (
            SELECT f.epci, 'FZ' AS sector, f.cell_id, f.commune, f.weight
            FROM construction_fitted_key f
            JOIN construction_selected_fallbacks b USING (epci)
            WHERE b.fallback='own' AND f.weight > 0
            UNION ALL
            SELECT p.epci, 'FZ', p.cell_id, p.commune, p.weight
            FROM premises_all p JOIN construction_selected_fallbacks b USING (epci)
            WHERE b.fallback='all premises' AND p.weight > 0
            UNION ALL
            SELECT p.epci, 'FZ', p.cell_id, p.commune, p.individuals
            FROM population p JOIN construction_selected_fallbacks b USING (epci)
            WHERE b.fallback='individuals' AND p.individuals > 0
        )
        SELECT 'construction_fitted' AS method, w.epci, w.sector, w.cell_id,
               w.commune,
               c.jobs * w.weight / sum(w.weight)
                   OVER (PARTITION BY w.epci, w.sector) AS jobs
        FROM selected_weights w JOIN selected_controls c USING (epci, sector)
    """)
    errors = connection.execute("""
        SELECT count(*) FROM selected_controls c
        JOIN construction_selected_fallbacks f USING (epci, sector)
        LEFT JOIN (
            SELECT epci, sector, sum(jobs) AS jobs
            FROM construction_selected_allocated GROUP BY ALL
        ) a USING (epci, sector)
        WHERE abs(c.jobs-coalesce(a.jobs, 0)) > ?
            * greatest(1, abs(c.jobs))
    """, [tolerance]).fetchone()[0]
    if errors:
        raise ValueError("final construction allocation does not conserve FZ controls")


def _build_typeact_imputations(
    connection: duckdb.DuckDBPyConnection, minimum_sample: int
) -> None:
    """Split typeact keys using EPCI, département, then national samples (7.2)."""
    invalid = connection.sql("""
        SELECT count(*) FROM premises_typeact
        WHERE cell_id IS NULL OR commune IS NULL OR epci IS NULL
           OR department IS NULL OR typeact IS NULL
           OR weight IS NULL OR NOT isfinite(weight) OR weight < 0
           OR premises IS NULL OR premises < 0
    """).fetchone()[0]
    if invalid:
        raise ValueError("invalid typeact premises keys")
    connection.execute("""
        CREATE TEMP TABLE typeact_sample_totals AS
        SELECT scope, scope_code, typeact, sum(premises)::BIGINT AS premises
        FROM typeact_samples GROUP BY scope, scope_code, typeact
    """)
    connection.execute("""
        CREATE TEMP TABLE typeact_targets AS
        SELECT cell_id, commune, epci, department, typeact, vacancy_proxy,
               sum(weight)::DOUBLE AS weight,
               sum(footprint_weight)::DOUBLE AS footprint_weight,
               sum(premises)::BIGINT AS premises
        FROM premises_typeact
        GROUP BY cell_id, commune, epci, department, typeact, vacancy_proxy
    """)
    connection.execute("""
        CREATE TEMP TABLE typeact_sample_scopes AS
            SELECT t.*,
                CASE WHEN coalesce(e.premises, 0) >= ?
                     THEN 'epci'
                     WHEN coalesce(d.premises, 0) > 0 THEN 'department'
                     WHEN coalesce(n.premises, 0) > 0 THEN 'national'
                     ELSE 'none' END AS sample_scope,
                CASE WHEN coalesce(e.premises, 0) >= ?
                     THEN t.epci
                     WHEN coalesce(d.premises, 0) > 0 THEN t.department
                     ELSE 'national' END AS sample_scope_code
            FROM typeact_targets t
            LEFT JOIN typeact_sample_totals e
              ON e.scope = 'epci' AND e.scope_code = t.epci AND e.typeact = t.typeact
            LEFT JOIN typeact_sample_totals d
              ON d.scope = 'department' AND d.scope_code = t.department
                 AND d.typeact = t.typeact
            LEFT JOIN typeact_sample_totals n
              ON n.scope = 'national' AND n.scope_code = 'national'
                 AND n.typeact = t.typeact
    """, [minimum_sample, minimum_sample])
    for department, typeact, scope in connection.sql("""
        SELECT DISTINCT department, typeact, sample_scope
        FROM typeact_sample_scopes WHERE sample_scope IN ('national', 'none')
          AND footprint_weight > 0 ORDER BY ALL
    """).fetchall():
        logger.warning("Typeact fallback: department=%s typeact=%s scope=%s",
                       department, typeact, scope)
    connection.execute("""
        CREATE TEMP TABLE typeact_shares AS
        SELECT t.cell_id, t.commune, t.epci, t.department, t.typeact,
               t.vacancy_proxy, t.weight, t.footprint_weight, t.premises,
               t.sample_scope,
               s.job_group, s.premises::DOUBLE / total.premises AS share
        FROM typeact_sample_scopes t
        JOIN typeact_samples s ON s.scope = t.sample_scope
             AND s.scope_code = t.sample_scope_code AND s.typeact = t.typeact
        JOIN typeact_sample_totals total ON total.scope = s.scope
             AND total.scope_code = s.scope_code AND total.typeact = s.typeact
    """)
    connection.execute("""
        CREATE TEMP TABLE typeact_imputed_weights AS
        SELECT method, epci, job_group AS sector, cell_id, commune,
               sum(CASE WHEN method = 'typeact_footprint'
                        THEN footprint_weight ELSE weight END * share)::DOUBLE AS weight
        FROM typeact_shares
        CROSS JOIN (VALUES ('typeact'), ('typeact_no_vacancy'),
                           ('typeact_footprint')) methods(method)
        WHERE cell_id IS NOT NULL AND footprint_weight > 0 AND share > 0
          AND (method <> 'typeact_no_vacancy' OR NOT vacancy_proxy)
        GROUP BY method, epci, sector, cell_id, commune
    """)


def _centres(
    connection: duckdb.DuckDBPyConnection, contours: Path, resolution: int,
    arrondissements: dict[str, str] | None = None,
    *, max_distance_m: float | None = None,
) -> None:
    """Assign cells by centre, overlap, then optional bounded distance in m (6.3)."""
    connection.execute("CREATE TEMP TABLE centres(cell_id BIGINT, commune VARCHAR)")
    count = connection.sql("""
        SELECT count(*) FROM origins o LEFT JOIN (
            SELECT cell_id, sum(main_residences) AS residences
            FROM residences GROUP BY cell_id
        ) r USING (cell_id) WHERE o.ind > 0 AND coalesce(r.residences, 0) = 0
    """).fetchone()[0]
    if not count:
        return
    started = time.monotonic()
    connection.execute("LOAD spatial")
    source = contours_table(connection, contours)
    connection.execute(
        "CREATE TEMP TABLE centre_arrondissements(native VARCHAR, commune VARCHAR)"
    )
    if arrondissements:
        _insert_mapping_rows(
            connection, "centre_arrondissements", list(arrondissements.items())
        )
    connection.execute(
        """
        CREATE TEMP TABLE missing_population_centres AS
            SELECT o.cell_id,
                ST_Point((o.cell_id % 100000) * ? + ? / 2.0,
                         floor(o.cell_id / 100000) * ? + ? / 2.0) AS point
            FROM origins o LEFT JOIN (
                SELECT cell_id, sum(main_residences) AS residences
                FROM residences GROUP BY cell_id
            ) r USING (cell_id)
            WHERE o.ind > 0 AND coalesce(r.residences, 0) = 0
        """, [resolution, resolution, resolution, resolution],
    )
    connection.execute(
        f"""
        CREATE TEMP TABLE population_centre_polygons AS
            SELECT coalesce(a.commune, c.code) AS commune,
                   ST_Transform(geom, 'EPSG:4326', 'EPSG:3035', true) AS geom
            FROM {source} c LEFT JOIN centre_arrondissements a ON c.code=a.native
        """
    )
    connection.execute("""
        INSERT INTO centres
        SELECT m.cell_id, p.commune
        FROM missing_population_centres m JOIN population_centre_polygons p
          ON ST_Covers(p.geom, m.point)
        QUALIFY row_number() OVER (
            PARTITION BY m.cell_id
            ORDER BY ST_Contains(p.geom, m.point) DESC, p.commune
        ) = 1
    """)
    point_count = connection.sql("SELECT count(*) FROM centres").fetchone()[0]
    overlap_count = nearest_count = 0
    if max_distance_m is not None:
        connection.execute("""
            CREATE TEMP TABLE unmatched_population_cells AS
            SELECT m.*, ST_MakeEnvelope(
                ST_X(point)-?/2.0,ST_Y(point)-?/2.0,
                ST_X(point)+?/2.0,ST_Y(point)+?/2.0
            ) AS geom
            FROM missing_population_centres m ANTI JOIN centres USING(cell_id)
        """, [resolution] * 4)
        connection.execute("""
            INSERT INTO centres
            WITH cell_intersections AS (
                SELECT m.cell_id,p.commune,
                    sum(ST_Area(ST_Intersection(m.geom,p.geom))) AS area
                FROM unmatched_population_cells m JOIN population_centre_polygons p
                  ON ST_Intersects(m.geom,p.geom)
                GROUP BY m.cell_id,p.commune
            )
            SELECT cell_id,commune FROM cell_intersections WHERE area>0
            QUALIFY row_number() OVER (
                PARTITION BY cell_id ORDER BY area DESC,commune
            )=1
        """)
        overlap_count = connection.sql(
            "SELECT count(*) FROM centres"
        ).fetchone()[0] - point_count
        connection.execute("""
            INSERT INTO centres
            SELECT m.cell_id,p.commune
            FROM (SELECT m.* FROM unmatched_population_cells m
                  ANTI JOIN centres USING(cell_id)) m
            JOIN population_centre_polygons p ON ST_DWithin(m.point,p.geom,?)
            QUALIFY row_number() OVER (
                PARTITION BY m.cell_id
                ORDER BY ST_Distance(m.point,p.geom),p.commune
            )=1
        """, [max_distance_m])
        nearest_count = connection.sql(
            "SELECT count(*) FROM centres"
        ).fetchone()[0] - point_count - overlap_count
    logger.warning(
        "Population centre assignments: point=%s, cell_overlap=%s, nearest=%s, "
        "unmatched=%s", point_count, overlap_count, nearest_count,
        count - point_count - overlap_count - nearest_count,
    )
    connection.execute("""
        CREATE TEMP TABLE population_centre_counts AS
        SELECT ?::BIGINT AS centre_point, ?::BIGINT AS centre_cell_overlap,
               ?::BIGINT AS centre_nearest, ?::BIGINT AS centre_unmatched
    """, [
        point_count, overlap_count, nearest_count,
        count - point_count - overlap_count - nearest_count,
    ])
    logger.warning(
        "Assigned contour centres in %.2f seconds", time.monotonic() - started
    )


def _validation_report(
    connection: duckdb.DuckDBPyConnection, config: JobsConfig, groups: list[str]
) -> str:
    """Render job-weighted validation and restricted premise diagnostics."""
    threshold = config.report.small_count_threshold
    connection.execute(
        "CREATE TEMP TABLE evaluation_groups(label VARCHAR, sector VARCHAR)"
    )
    mappings = [(group, group) for group in groups]
    mappings += [("market total", group) for group in groups]
    for na5, members in config.na5.items():
        if set(members) <= set(groups):
            mappings.extend((f"NA5:{na5}", group) for group in members)
    connection.executemany("INSERT INTO evaluation_groups VALUES (?, ?)", mappings)
    connection.execute(
        "CREATE TEMP TABLE size_classes(name VARCHAR, lo DOUBLE, hi DOUBLE)"
    )
    connection.executemany(
        "INSERT INTO size_classes VALUES (?, ?, ?)",
        [(size.name, size.min, size.max) for size in config.noise_size_classes_jobs],
    )
    connection.execute("""
        CREATE TEMP TABLE evaluation_reference AS
        WITH individual AS (
            SELECT commune, sector AS label, jobs FROM commune_controls
            WHERE classification = 'group' AND sector IN
                (SELECT sector FROM requested_groups)
            UNION ALL
            SELECT commune, 'market total', sum(jobs) FROM commune_controls
            WHERE classification = 'group' AND sector IN
                (SELECT sector FROM requested_groups) GROUP BY commune
            UNION ALL
            SELECT commune, sector, jobs FROM commune_controls
            WHERE classification = 'NA5' AND sector IN
                (SELECT DISTINCT label FROM evaluation_groups
                 WHERE starts_with(label, 'NA5:'))
        ), commune_size AS (
            SELECT commune, sum(jobs) AS size FROM commune_controls
            WHERE classification = 'group' GROUP BY commune
        )
        SELECT i.commune, i.label, i.jobs, s.name AS size_class
        FROM individual i JOIN commune_size n USING (commune)
        JOIN size_classes s ON n.size >= s.lo AND (s.hi IS NULL OR n.size < s.hi)
    """)
    rows = connection.execute(
        """
        WITH predicted AS (
            SELECT a.method, a.commune, g.label, sum(a.jobs) AS jobs
            FROM allocated a JOIN evaluation_groups g USING (sector)
            GROUP BY ALL
        ), comparison AS (
            SELECT r.label, r.size_class, r.commune, r.jobs AS census_jobs,
                   m.method, coalesce(p.jobs, 0) AS predicted_jobs
            FROM evaluation_reference r
            CROSS JOIN (SELECT DISTINCT method FROM allocation_fallbacks) m
        LEFT JOIN predicted p ON p.commune = r.commune AND p.label = r.label
                              AND p.method = m.method
        )
        SELECT label,
            CASE WHEN grouping(size_class) = 1 THEN 'overall'
                 ELSE size_class END AS size_class,
            method, count(*) AS communes,
            0.5 * sum(abs(predicted_jobs - census_jobs))
                / nullif(sum(census_jobs), 0) AS dissimilarity
        FROM comparison
        GROUP BY GROUPING SETS ((label, size_class, method), (label, method))
        HAVING grouping(size_class) = 1 OR count(*) >= 10
        ORDER BY label, grouping(size_class) DESC, size_class, method
    """
    ).fetchall()
    lines = [
        "# Market jobs validation",
        "",
        "Dissimilarity is one half the sum of absolute commune errors divided by",
        "census jobs; it is the share of jobs placed in the wrong commune. Commune",
        "classes use total census jobs across all configured groups. NA5 references",
        "are independent. All keys preserve EPCI controls; missing sector keys fall",
        "back to mapped premises and then individuals. All-premises benchmarks",
        "include every located professional premise. Premises counts below 50",
        "are shown as <50 and their associated weights are suppressed.",
        "",
        "| Group | Commune size | Key | Communes | Dissimilarity D |",
        "|---|---|---|---:|---:|",
    ]
    for label, size, method, count, dissimilarity in rows:
        value = "n/a" if dissimilarity is None else f"{dissimilarity:.2%}"
        lines.append(f"| {label} | {size} | {method} | {count} | {value} |")
    lines += [
        "",
        "## Added typeact weights",
        "",
        "Weights are in m². Counts are premises contributing positive weight to",
        "the group; split premises may contribute to more than one group.",
        "",
        "| Group | Key variant | Premises | Added weight m² |",
        "|---|---|---:|---:|",
    ]
    added_rows = connection.sql("""
        WITH contributions AS (
            SELECT 'typeact' AS method, job_group, premises,
                   weight * share AS added_weight
            FROM typeact_shares
            WHERE cell_id IS NOT NULL AND weight > 0 AND share > 0
            UNION ALL
            SELECT 'typeact_no_vacancy', job_group, premises,
                   weight * share
            FROM typeact_shares
            WHERE cell_id IS NOT NULL AND weight > 0 AND share > 0
              AND NOT vacancy_proxy
        ), totals AS (
            SELECT method, job_group, sum(premises)::BIGINT AS premises,
                   sum(added_weight)::DOUBLE AS weight
            FROM contributions GROUP BY method, job_group
        )
        SELECT g.sector, m.method, coalesce(t.premises, 0),
               coalesce(t.weight, 0)
        FROM requested_groups g
        CROSS JOIN (VALUES ('typeact'), ('typeact_no_vacancy')) m(method)
        LEFT JOIN totals t ON t.job_group = g.sector AND t.method = m.method
        ORDER BY g.sector, m.method
    """).fetchall()
    for group, method, count, weight in added_rows:
        if count < threshold:
            values = (f"<{threshold}", "supp.")
        else:
            values = (str(count), f"{weight:.2f}")
        lines.append(f"| {group} | {method} | {values[0]} | {values[1]} |")
    lines += [
        "",
        "## Census jobs at least 20 with zero predicted jobs",
        "",
        "| Group | Key | Commune | Census jobs |",
        "|---|---|---|---:|",
    ]
    for group, method, commune, jobs in connection.sql("""
        WITH predicted AS (
            SELECT a.method, a.commune, a.sector, sum(a.jobs) AS jobs
            FROM allocated a GROUP BY ALL
        )
        SELECT r.label, m.method, r.commune, r.jobs
        FROM evaluation_reference r
        CROSS JOIN (SELECT DISTINCT method FROM allocation_fallbacks) m
        LEFT JOIN predicted p ON p.commune = r.commune AND p.sector = r.label
                              AND p.method = m.method
        WHERE r.label IN (SELECT sector FROM requested_groups)
          AND r.jobs >= 20 AND coalesce(p.jobs, 0) = 0
        ORDER BY r.label, m.method, r.commune
    """).fetchall():
        lines.append(f"| {group} | {method} | {commune} | {jobs:.2f} |")
    max_error = connection.sql("""
        SELECT coalesce(max(abs(c.jobs - coalesce(a.jobs, 0))), 0)
        FROM selected_controls c
        CROSS JOIN (SELECT DISTINCT method FROM allocation_fallbacks) m
        LEFT JOIN (
            SELECT method, epci, sector, sum(jobs) AS jobs FROM allocated GROUP BY ALL
        ) a ON a.method = m.method AND a.epci = c.epci AND a.sector = c.sector
    """).fetchone()[0]
    lines += [
        "",
        f"Maximum EPCI control difference across keys: {max_error:.12g} jobs "
        "(checked to the configured conservation tolerance).",
    ]
    lines += [
        "",
        "## Population conservation by EPCI",
        "",
        "| EPCI | Individuals, cell keys | Sum of commune individuals |",
        "|---|---:|---:|",
    ]
    population_rows = connection.sql("""
        WITH communes AS (
            SELECT epci, commune, sum(individuals) AS individuals
            FROM population GROUP BY ALL
        ), totals AS (
            SELECT epci, sum(individuals) AS individuals FROM population GROUP BY epci
        )
        SELECT e.epci, coalesce(t.individuals, 0), coalesce(sum(c.individuals), 0)
        FROM (SELECT DISTINCT epci FROM selected_controls) e
        LEFT JOIN totals t USING (epci) LEFT JOIN communes c USING (epci)
        GROUP BY e.epci, t.individuals ORDER BY e.epci
    """).fetchall()
    for epci, total, commune_total in population_rows:
        if not math.isclose(
            total,
            commune_total,
            rel_tol=config.report.conservation_relative_tolerance,
            abs_tol=config.report.conservation_relative_tolerance,
        ):
            raise ValueError("population EPCI and commune totals differ")
        rendered = f"<{threshold}" if total < threshold else f"{total:.4f}"
        commune_rendered = (
            f"<{threshold}" if commune_total < threshold else f"{commune_total:.4f}"
        )
        lines.append(f"| {epci} | {rendered} | {commune_rendered} |")
    centre_count, centre_population = connection.sql("""
        SELECT count(*), coalesce(sum(ind), 0) FROM population_centre_fallback
    """).fetchone()
    count_text = f"<{threshold}" if centre_count < threshold else str(centre_count)
    if centre_count < threshold:
        pop_text = "supp."
    else:
        pop_text = (
            f"<{threshold}" if centre_population < threshold
            else f"{centre_population:.4f}"
        )
    lines += [
        "",
        f"Centre fallback across the full origins grid: {count_text} cells; "
        f"individuals: {pop_text}.",
        "",
        "## Market fallback cases",
        "",
        "| EPCI | Group | Key | Jobs |",
        "|---|---|---|---:|",
    ]
    for epci, group, fallback, jobs in connection.sql("""
        SELECT f.epci, f.sector, f.method || ': ' || f.fallback, c.jobs
        FROM allocation_fallbacks f JOIN selected_controls c USING (epci, sector)
        WHERE f.fallback <> 'group' AND c.jobs > 0
        ORDER BY f.epci, f.sector, f.method
    """).fetchall():
        value = f"<{threshold}" if jobs < threshold else f"{jobs:.2f}"
        lines.append(f"| {epci} | {group} | {fallback} | {value} |")
    lines += [
        "",
        "## Public-owner weights",
        "",
        "| Group | Premises | Total m² | Public-owner m² | Share |",
        "|---|---:|---:|---:|---:|",
    ]
    for group, count, weight, public, public_count in connection.sql("""
        SELECT job_group, sum(premises), sum(weight), sum(public_weight),
               sum(public_premises)
        FROM premises WHERE job_group IN (SELECT sector FROM requested_groups)
        GROUP BY job_group ORDER BY job_group
    """).fetchall():
        if count < threshold:
            values = (f"<{threshold}", "supp.", "supp.", "supp.")
        elif public_count < threshold or count - public_count < threshold:
            values = (str(count), f"{weight:.2f}", "supp.", "supp.")
        else:
            values = (
                str(count),
                f"{weight:.2f}",
                f"{public:.2f}",
                f"{public / weight:.2%}" if weight else "n/a",
            )
        lines.append(f"| {group} | {' | '.join(values)} |")
    lines.append("")
    return "\n".join(lines)


def _construction_report(
    connection: duckdb.DuckDBPyConnection,
    config: JobsConfig,
    fits: dict[str, NDArray[np.float64]],
    full: NDArray[np.float64],
) -> str:
    """Render restricted FZ D, fallback jobs and fit diagnostics (section 7.2)."""
    if (
        full.shape != (3,) or not fits or not np.isfinite(full).all()
        or np.any(full < 0)
    ):
        raise ValueError("invalid construction fit diagnostics")
    fit_matrix = np.stack(list(fits.values()))
    if (
        fit_matrix.ndim != 2 or fit_matrix.shape[1] != 3
        or not np.isfinite(fit_matrix).all()
        or np.any(fit_matrix < 0)
    ):
        raise ValueError("invalid leave-one-EPCI-out construction fits")
    score_rows = connection.execute("""
        WITH size_totals AS (
            SELECT commune, sum(jobs) AS jobs FROM commune_controls
            WHERE classification='group' GROUP BY commune
        ), sizes AS (
            SELECT s.commune, c.name AS size_class
            FROM size_totals s JOIN size_classes c
              ON s.jobs >= c.lo AND (c.hi IS NULL OR s.jobs < c.hi)
        ), predicted AS (
            SELECT method, commune, sum(jobs) AS jobs FROM allocated
            WHERE sector='FZ' GROUP BY method, commune
            UNION ALL
            SELECT method, commune, sum(jobs) FROM construction_allocated
            GROUP BY method, commune
        ), methods AS (
            SELECT DISTINCT method FROM allocation_fallbacks WHERE sector='FZ'
            UNION
            SELECT 'construction_threshold'
            UNION
            SELECT 'construction_sites'
            UNION
            SELECT 'construction_fitted'
        ), comparison AS (
            SELECT m.method, r.commune, r.jobs AS actual,
                   coalesce(p.jobs, 0) AS predicted, s.size_class
            FROM commune_controls r JOIN sizes s USING (commune)
            CROSS JOIN methods m
            LEFT JOIN predicted p ON p.method=m.method AND p.commune=r.commune
            WHERE r.classification='group' AND r.sector='FZ'
        )
        SELECT CASE WHEN grouping(size_class)=1 THEN 'overall'
                    ELSE size_class END AS size_class,
               method, count(*) AS communes,
               0.5 * sum(abs(predicted-actual))/nullif(sum(actual), 0) AS d
        FROM comparison
        GROUP BY GROUPING SETS ((size_class, method), (method))
        HAVING grouping(size_class)=1 OR count(*) >= ?
        ORDER BY grouping(size_class) DESC, size_class, method
    """, [config.construction.minimum_class_communes]).fetchall()
    threshold = config.report.small_count_threshold
    lines = [
        "",
        "## FZ construction comparison",
        "",
        "D is one half the sum of absolute commune job errors divided by census",
        "FZ jobs. Classes use commune total jobs across all 12 groups.",
        "",
        "| Commune size | Key variant | Communes | D |",
        "|---|---|---:|---:|",
    ]
    for size, method, count, dissimilarity in score_rows:
        count_text = f"<{threshold}" if count < threshold else str(count)
        d_text = "n/a" if dissimilarity is None else f"{dissimilarity:.2%}"
        lines.append(f"| {size} | {method} | {count_text} | {d_text} |")
    lines += [
        "",
        "### Construction fallback jobs",
        "",
        "| Variant | Fallback level | Jobs |",
        "|---|---|---:|",
    ]
    fallback_rows = connection.sql("""
        WITH methods(method) AS (VALUES
            ('construction_threshold'), ('construction_sites'),
            ('construction_fitted')
        ), levels(level) AS (VALUES ('own'), ('all premises'), ('individuals'))
        SELECT m.method, l.level, coalesce(sum(c.jobs), 0)
        FROM methods m CROSS JOIN levels l
        LEFT JOIN construction_fallbacks f
          ON f.method=m.method AND f.fallback=l.level
        LEFT JOIN selected_controls c ON c.epci=f.epci AND c.sector=f.sector
        GROUP BY m.method, l.level
        ORDER BY m.method, l.level
    """).fetchall()
    for method, level, jobs in fallback_rows:
        jobs_text = f"<{threshold}" if jobs < threshold else f"{jobs:.2f}"
        lines.append(f"| {method} | {level} | {jobs_text} |")

    feature_rows = connection.sql("""
        SELECT epci, sum(fz), sum(premises), sum(individuals)
        FROM construction_features GROUP BY epci
    """).fetchall()
    names = ("typeact FZ surface", "all professional premises", "individuals")
    contributions = [0.0, 0.0, 0.0]
    for epci, *features in feature_rows:
        if epci not in fits:
            raise ValueError(f"missing held-out construction fit for {epci}")
        for index, feature in enumerate(features):
            contributions[index] += float(feature) * float(fits[epci][index])
    contribution_total = sum(contributions)
    lines += [
        "",
        "### Fitted combination coefficients",
        "",
        "The comparison uses leave-one-EPCI-out coefficients. Coefficients "
        "below are jobs per m² for surfaces "
        "and jobs per person for individuals. Contribution shares use the "
        "leave-one-EPCI-out fits applied to their held-out EPCI features.",
        "",
        "| Feature | Full fit | Held-out fit min-max | Key contribution share |",
        "|---|---:|---:|---:|",
    ]
    for index, name in enumerate(names):
        spread = (
            f"{fit_matrix[:, index].min():.6g}-{fit_matrix[:, index].max():.6g}"
        )
        share = (
            f"{contributions[index] / contribution_total:.2%}"
            if contribution_total > 0 else "n/a"
        )
        lines.append(f"| {name} | {full[index]:.6g} | {spread} | {share} |")
    lines.append("")
    return "\n".join(lines)


def _market_scores(
    connection: duckdb.DuckDBPyConnection,
    methods: tuple[str, ...] = MARKET_SCORE_METHODS,
) -> dict[str, dict[str, float]]:
    """Compute each key's overall commune D from census jobs (section 7.2)."""
    include_construction = any(method in CONSTRUCTION_METHODS for method in methods)
    predicted_sources = """
        SELECT method, commune, sector, sum(jobs) AS jobs
        FROM allocated GROUP BY ALL
    """
    method_sources = """
        SELECT DISTINCT sector, method FROM allocation_fallbacks
    """
    if include_construction:
        predicted_sources += """
            UNION ALL
            SELECT method, commune, sector, sum(jobs) AS jobs
            FROM construction_allocated GROUP BY ALL
        """
        method_sources += """
            UNION
            SELECT 'FZ' AS sector, method FROM construction_fallbacks
        """
    rows = connection.sql(f"""
        WITH predicted AS (
            {predicted_sources}
        ), methods AS (
            {method_sources}
        )
        SELECT r.sector, m.method,
               0.5 * sum(abs(coalesce(p.jobs, 0) - r.jobs))
                   / nullif(sum(r.jobs), 0) AS d
        FROM commune_controls r JOIN requested_groups g USING (sector)
        JOIN methods m USING (sector)
        LEFT JOIN predicted p ON p.sector = r.sector AND p.commune = r.commune
                               AND p.method = m.method
        WHERE r.classification = 'group'
        GROUP BY r.sector, m.method
    """).fetchall()
    result: dict[str, dict[str, float]] = {}
    for group, method, value in rows:
        if method in methods and (
            method not in CONSTRUCTION_METHODS or group == "FZ"
        ):
            if value is None or not math.isfinite(value):
                raise ValueError(f"undefined dissimilarity for {group}, {method}")
            result.setdefault(group, {})[method] = value
    return result


def _national_core_score_parts(
    connection: duckdb.DuckDBPyConnection,
    department: str,
    methods: tuple[str, ...] = MARKET_SCORE_METHODS,
) -> list[dict[str, object]]:
    """Return absolute error and census jobs by core commune and candidate key."""
    include_construction = any(method in CONSTRUCTION_METHODS for method in methods)
    predicted = """
        SELECT method, commune, sector, sum(jobs) AS jobs
        FROM allocated GROUP BY ALL
    """
    available = """
        SELECT DISTINCT sector, method FROM allocation_fallbacks
    """
    if include_construction:
        predicted += """
            UNION ALL
            SELECT method, commune, sector, sum(jobs) AS jobs
            FROM construction_allocated GROUP BY ALL
        """
        available += """
            UNION SELECT 'FZ' AS sector, method FROM construction_fallbacks
        """
    rows = connection.execute(f"""
        WITH predicted AS ({predicted}),
        methods AS ({available})
        SELECT r.commune, any_value(r.epci) AS epci, r.sector, m.method,
               sum(abs(coalesce(p.jobs, 0) - r.jobs)) AS absolute_error,
               sum(r.jobs) AS jobs,
               sum(coalesce(p.jobs, 0)) AS predicted_jobs
        FROM commune_controls r
        JOIN requested_groups g USING (sector)
        JOIN methods m USING (sector)
        LEFT JOIN predicted p
          ON p.commune = r.commune AND p.sector = r.sector AND p.method = m.method
        WHERE r.classification = 'group'
          AND starts_with(r.commune, ?)
        GROUP BY r.commune, r.sector, m.method
        ORDER BY r.commune, r.sector, m.method
    """, [department]).fetchall()
    allowed = set(methods)
    return [
        {
            "commune": commune,
            "epci": epci,
            "group": group,
            "method": method,
            "absolute_error": float(error),
            "jobs": float(jobs),
            "predicted_jobs": float(predicted_jobs),
        }
        for commune, epci, group, method, error, jobs, predicted_jobs in rows
        if method in allowed
    ]


def _core_score_payload(
    connection: duckdb.DuckDBPyConnection,
    root: Path,
    scores: dict[str, dict[str, float]],
    methods: tuple[str, ...] = MARKET_SCORE_METHODS,
) -> dict[str, Any]:
    """Attach core-commune metrics when running in a prepared area workspace."""
    payload: dict[str, Any] = {"scores": scores}
    pilot_path = root / "config" / "pilot.yaml"
    if pilot_path.is_file():
        payload["_national_core_parts"] = _national_core_score_parts(
            connection, load_pilot_config(pilot_path).department, methods
        )
    return payload


def build_choice(root: Path = Path(".")) -> Path:
    """Select market keys using both completed annual validations (section 7.2)."""
    root = root.resolve()
    config = load_jobs_config(root / "config" / "jobs.yaml")
    directory = root / config.report.output_directory
    years = sorted(config.premises.vintages)
    if len(years) != 2:
        raise ValueError("market choice requires exactly two years")
    inputs = [directory / config.market.scores_pattern.format(year=y) for y in years]
    for year in years:
        checkpoint = directory / config.market.checkpoint_pattern.format(year=year)
        state = json.loads(checkpoint.read_text(encoding="utf-8"))
        if (
            state["signature"].get("version") != 6
            or state["signature"].get("config")
            != _stage_config_signature(root, config, "market", year)
            or state["signature"].get("construction")
            != config.construction.model_dump(mode="json")
        ):
            raise ValueError(f"market validation for {year} is stale; rebuild it")
        field = state["signature"]["inputs"]
        report = directory / config.market.validation_pattern.format(year=year)
        saved = state["outputs"]
        if field != _file_signatures([root / path for path in field], root) or (
            not _data_outputs_match(
                saved, [root / p for p in saved if root / p != report], report, root
            )
        ):
            raise ValueError(f"market validation for {year} is stale; rebuild it")
        premises_summary = directory / config.premises.summary_pattern.format(year=year)
        premises_state = json.loads(premises_summary.read_text(encoding="utf-8"))
        if premises_state["signature"].get("version") != 5 or premises_state[
            "signature"
        ].get("config") != _stage_config_signature(root, config, "premises", year):
            raise ValueError(f"premises for {year} are stale; rebuild them")
        field = premises_state["signature"]["inputs"]
        report = directory / config.premises.report_pattern.format(year=year)
        saved = premises_state["outputs"]
        if field != _file_signatures([root / path for path in field], root) or (
            not _data_outputs_match(
                saved, [root / p for p in saved if root / p != report], report, root
            )
        ):
            raise ValueError(f"premises for {year} are stale; rebuild them")
    annual = []
    for path in inputs:
        data = json.loads(path.read_text(encoding="utf-8"))
        annual.append(_score_values(data))
    payload = _market_choice_payload(annual, config.market.groups)
    payload["years"] = years
    payload["inputs"] = _file_signatures(inputs, root)
    payload["score_sha256"] = {
        str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in inputs
    }
    output = directory / config.market.choice_file
    if output.is_file():
        old = json.loads(output.read_text(encoding="utf-8"))
        if old.get("years") == years and "public_score_sha256" in old:
            for field in (
                "chosen_methods",
                "dissimilarity",
                "mean_dissimilarity",
                "margin_to_next",
            ):
                payload[field].update(
                    {
                        group: old[field][group]
                        for group in _public_config(root, config).groups
                    }
                )
            payload["public_score_sha256"] = old["public_score_sha256"]
        if old.get("years") == years and "agriculture_score_sha256" in old:
            for field in (
                "chosen_methods", "dissimilarity", "mean_dissimilarity",
                "margin_to_next",
            ):
                payload[field]["AZ"] = old[field]["AZ"]
            payload["agriculture_score_sha256"] = old["agriculture_score_sha256"]
    output.parent.mkdir(parents=True, exist_ok=True)
    with logged_job(
        root / config.report.logs_directory,
        "jobs_market_choice",
        [str(p.relative_to(root)) for p in inputs],
        config.report.small_count_threshold,
    ) as job:
        temporary = output.with_suffix(".tmp.json")
        try:
            temporary.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
            replace_with_retry(temporary, output)
        finally:
            temporary.unlink(missing_ok=True)
        job.outputs = [str(output.relative_to(root))]
    return output


def build_market(
    year: int,
    groups: list[str],
    root: Path = Path("."),
    *,
    use_choice: bool = True,
    national_controls: Path | None = None,
) -> Path:
    """Build restricted market jobs with validation and signature-based resume."""
    if national_controls is not None:
        from landgrid.jobs.national_keys import allocate_area_keys

        return allocate_area_keys(root, year, groups, "market", national_controls)
    root = root.resolve()
    config = load_jobs_config(root / "config" / "jobs.yaml")
    if year not in config.premises.vintages:
        raise ValueError(f"unsupported year {year}")
    if set(groups) != set(config.market.groups) or len(groups) != len(set(groups)):
        raise ValueError(
            "the market output requires exactly the configured market groups"
        )
    origin_config = load_origins_config(root / "config" / "origins.yaml")
    sources = load_manifest(root / "config" / "sources.yaml")
    directory = root / config.report.output_directory
    directory.mkdir(parents=True, exist_ok=True)
    origin_dir = root / origin_config.report.output_directory
    vintage = config.premises.vintages[year]
    origin_path = origin_dir / origin_config.downscale.output_pattern.format(year=year)
    residence_path = origin_dir / origin_config.report.ff_cell_communes_pattern.format(
        vintage=vintage
    )
    residence_metadata = origin_dir / origin_config.report.metadata_pattern.format(
        vintage=vintage
    )
    premises_path = directory / config.premises.output_pattern.format(year=year)
    all_premises_path = directory / config.premises.all_output_pattern.format(year=year)
    typeact_path = directory / config.premises.typeact_output_pattern.format(year=year)
    typeact_samples_path = directory / config.premises.typeact_samples_pattern.format(
        year=year
    )
    osm_path = directory / config.premises.osm_pattern.format(vintage=vintage)
    premises_summary = directory / config.premises.summary_pattern.format(year=year)
    commune_path = directory / config.report.commune_pattern.format(year=year)
    epci_path = directory / config.report.epci_pattern.format(year=year)
    national_control_paths = (
        (
            national_controls / config.report.commune_pattern.format(year=year),
            national_controls / config.report.epci_pattern.format(year=year),
        )
        if national_controls is not None else (None, None)
    )
    national_targets_path = (
        national_allocation_targets_path(config.report, national_controls, year)
        if use_choice and national_controls is not None else None
    )
    contours = root / _source_path(sources, config.market.contours_source)
    passage_path = root / _source_path(sources, config.geography.passage_source)
    inputs = [
        origin_path,
        residence_path,
        residence_metadata,
        premises_path,
        all_premises_path,
        typeact_path,
        typeact_samples_path,
        premises_summary,
        commune_path,
        epci_path,
        contours,
        passage_path,
        osm_path,
        *(path for path in national_control_paths if path is not None),
        *([national_targets_path] if national_targets_path is not None else []),
    ]
    for path in inputs:
        if not path.is_file():
            raise FileNotFoundError(path)
    premises_state = json.loads(premises_summary.read_text(encoding="utf-8"))
    premises_signatures = premises_state["signature"]["inputs"]
    if (
        premises_state["signature"].get("version") != 5
        or premises_state["signature"].get("config")
        != _stage_config_signature(root, config, "premises", year)
        or premises_signatures
        != (_file_signatures([root / path for path in premises_signatures], root))
    ):
        raise ValueError("premises inputs changed; rebuild the premises stage")
    saved_outputs = premises_state["outputs"]
    premises_report = directory / config.premises.report_pattern.format(year=year)
    if not _data_outputs_match(
        saved_outputs,
        [root / path for path in saved_outputs if root / path != premises_report],
        premises_report,
        root,
    ):
        raise ValueError("premises outputs changed; rebuild the premises stage")
    metadata = json.loads(residence_metadata.read_text(encoding="utf-8"))
    source_year = int(metadata["cog"]["source_year"])
    output = directory / config.market.output_pattern.format(year=year)
    report = directory / config.market.validation_pattern.format(year=year)
    scores_path = directory / config.market.scores_pattern.format(year=year)
    choice_path = directory / config.market.choice_file
    choices = dict.fromkeys(groups, "market")
    using_choice = use_choice and choice_path.is_file()
    if using_choice:
        payload = json.loads(choice_path.read_text(encoding="utf-8"))
        if payload.get("years") != sorted(config.premises.vintages):
            raise ValueError("invalid market choice years")
        expected_scores = {
            str(
                (directory / config.market.scores_pattern.format(year=y)).relative_to(
                    root
                )
            )
            for y in config.premises.vintages
        }
        if set(payload.get("score_sha256", {})) != expected_scores:
            raise ValueError("invalid market choice score sources")
        for path, digest in payload["score_sha256"].items():
            score_file = root / path
            if hashlib.sha256(score_file.read_bytes()).hexdigest() != digest:
                raise ValueError("market choice scores changed; rebuild the choice")
        for score_year in config.premises.vintages:
            score_checkpoint = directory / config.market.checkpoint_pattern.format(
                year=score_year
            )
            state = json.loads(score_checkpoint.read_text(encoding="utf-8"))
            saved = state["signature"]
            original_inputs = {
                path: value
                for path, value in saved["inputs"].items()
                if path != str(choice_path.relative_to(root))
            }
            if (
                saved.get("version") != 6
                or saved.get("config")
                != _stage_config_signature(root, config, "market", score_year)
                or saved.get("construction")
                != config.construction.model_dump(mode="json")
                or saved.get("groups") != sorted(groups)
                or original_inputs
                != _file_signatures([root / path for path in original_inputs], root)
                or (
                    score_year == year
                    and original_inputs != _file_signatures(inputs, root)
                )
            ):
                raise ValueError(
                    f"market validation inputs for {score_year} changed; "
                    "rebuild scores and choice"
                )
            summary_path = directory / config.premises.summary_pattern.format(
                year=score_year
            )
            premises_validation = json.loads(summary_path.read_text(encoding="utf-8"))
            if (
                premises_validation["signature"].get("version") != 5
                or premises_validation["signature"].get("config")
                != _stage_config_signature(root, config, "premises", score_year)
                or any(
                    field != _file_signatures([root / path for path in field], root)
                    for field in (
                        premises_validation["signature"]["inputs"],
                        premises_validation["outputs"],
                    )
                )
            ):
                raise ValueError(
                    f"premises for {score_year} changed; rebuild scores and choice"
                )
        choices = {group: payload["chosen_methods"][group] for group in groups}
        if any(
            method not in set(CHOICE_METHODS) | set(CONSTRUCTION_METHODS)
            for method in choices.values()
        ):
            raise ValueError("invalid market choice methods")
        inputs.append(choice_path)
    checkpoint = directory / config.market.checkpoint_pattern.format(year=year)
    signature = {
        "version": 6,
        "allocation_product_version": 3,
        "key_fallback_version": 1,
        "inputs": _file_signatures(inputs, root),
        "groups": sorted(groups),
        "config": _stage_config_signature(root, config, "market", year),
        "construction": config.construction.model_dump(mode="json"),
        "choice_provenance": _choice_provenance(
            root, choice_path, choices, applied=using_choice
        ),
    }
    score_only = not use_choice
    written_products = [report, scores_path]
    if not score_only:
        written_products.insert(0, output)
    with logged_job(
        root / config.report.logs_directory,
        f"jobs_{year}_market",
        [str(p.relative_to(root)) for p in inputs],
        config.report.small_count_threshold,
    ) as job:
        data_products = [path for path in written_products if path != report]
        if all(path.is_file() for path in (*data_products, checkpoint)):
            previous = json.loads(checkpoint.read_text(encoding="utf-8"))
            if previous.get("signature") == signature and _data_outputs_match(
                previous.get("outputs"), data_products, report, root
            ):
                if not report.is_file():
                    job.warnings.append(f"Report missing: {report}")
                job.outputs = [str(p.relative_to(root))
                               for p in (*written_products, checkpoint)]
                return output
        connection, spill = open_restricted_connection(directory)
        try:
            for name, path in (
                ("origins", origin_path),
                ("residences", residence_path),
            ):
                connection.read_parquet(str(path)).create_view(name)
            register_control_views(
                connection,
                commune_path,
                epci_path,
                national_commune_path=national_control_paths[0],
                national_epci_path=national_control_paths[1],
                national_targets_path=national_targets_path,
                core_department=(
                    load_pilot_config(root / "config" / "pilot.yaml").department
                    if national_targets_path is not None else None
                ),
            )
            members_source = (
                "area_national_commune_controls"
                if national_targets_path is not None else "commune_controls"
            )
            connection.execute(f"""
                CREATE TEMP TABLE members AS
                SELECT DISTINCT commune, epci FROM {members_source}
                WHERE classification = 'group'
            """)
            invalid_members = connection.sql("""
                SELECT count(*) FROM (SELECT commune FROM members GROUP BY commune
                                      HAVING count(*) <> 1)
            """).fetchone()[0]
            if invalid_members:
                raise ValueError("commune controls have inconsistent EPCI membership")
            member_codes = {
                r[0] for r in connection.sql("SELECT commune FROM members").fetchall()
            }
            passage = _read_passage(
                passage_path,
                source_year,
                config.geography,
                selected_communes=member_codes,
                epci_by_commune=_read_epci_members(
                    root / _source_path(sources, config.geography.epci_source),
                    None, config.geography,
                ),
            )
            passage.update(origin_config.cog_arrondissements)
            connection.execute(
                "CREATE TEMP TABLE passage(native VARCHAR, commune VARCHAR)"
            )
            _insert_mapping_rows(connection, "passage", list(passage.items()))
            _centres(
                connection, contours, origin_config.downscale.cell_resolution_m,
                origin_config.cog_arrondissements,
            )
            split_population(connection, config.report.conservation_relative_tolerance)
            connection.execute("""
                CREATE TEMP TABLE population AS
                SELECT p.cell_id, p.commune, m.epci, p.individuals
                FROM population_all p JOIN members m USING (commune)
            """)
            connection.execute("LOAD spatial")
            from landgrid.jobs.public_sites import _stage_contours

            _stage_contours(connection, contours)
            stage_construction_sites(
                connection,
                osm_path,
                origin_config.downscale.cell_resolution_m,
                [
                    (tag.tag_key, tag.tag_value)
                    for tag in config.construction.site_tags
                ],
            )
            connection.read_parquet(str(premises_path)).create_view("premises_input")
            connection.execute("""
                CREATE TEMP TABLE premises AS
                SELECT p.*, m.epci FROM premises_input p JOIN members m USING (commune)
            """)
            connection.read_parquet(str(all_premises_path)).create_view(
                "premises_all_input"
            )
            connection.execute("""
                CREATE TEMP TABLE premises_all AS
                SELECT p.*, m.epci
                FROM premises_all_input p JOIN members m USING (commune)
            """)
            connection.read_parquet(str(typeact_path)).create_view("premises_typeact")
            connection.read_parquet(str(typeact_samples_path)).create_view(
                "typeact_samples"
            )
            needs_pool = connection.execute("""
                SELECT count(*) FROM premises_typeact t
                LEFT JOIN (
                    SELECT scope_code, typeact, sum(premises) AS premises
                    FROM typeact_samples WHERE scope='department' GROUP BY ALL
                ) d ON d.scope_code=t.department AND d.typeact=t.typeact
                WHERE t.footprint_weight > 0 AND coalesce(d.premises, 0)=0
            """).fetchone()[0]
            if needs_pool:
                from landgrid.jobs.ff_premises import national_typeact_samples

                pooled = national_typeact_samples(connection, root, year)
                signature["inputs"].update(_file_signatures([pooled], root))
                connection.execute("""
                    CREATE TEMP TABLE typeact_samples_with_pool AS
                    SELECT * FROM typeact_samples
                    UNION ALL SELECT * FROM read_parquet(?)
                """, [str(pooled)])
                connection.execute("DROP VIEW typeact_samples")
                connection.execute(
                    "CREATE VIEW typeact_samples AS "
                    "SELECT * FROM typeact_samples_with_pool"
                )
            allocate_keys(
                connection,
                groups,
                config.report.conservation_relative_tolerance,
                config.market.typeact_min_premises,
            )
            construction_features(
                connection, config.construction.population_threshold
            )
            fits, full = materialize_fitted_key(connection, cross_validate=True)
            allocate_construction_keys(
                connection, config.report.conservation_relative_tolerance
            )
            report_text = _validation_report(connection, config, groups)
            sample_fallbacks = connection.sql("""
                SELECT DISTINCT department, typeact, sample_scope
                FROM typeact_sample_scopes
                WHERE sample_scope IN ('national', 'none') AND footprint_weight > 0
                ORDER BY ALL
            """).fetchall()
            report_text += (
                "\n\n## Typeact sample fallbacks\n\n"
                "Without a pooled sample, the existing all-premises then "
                "individuals key fallback applies.\n\n"
                "| Departement | Typeact | Sample |\n|---|---|---|\n"
                + "\n".join(
                    f"| {dept} | {typeact} | {scope} |"
                    for dept, typeact, scope in sample_fallbacks
                )
            )
            report_text += _construction_report(connection, config, fits, full)
            scores = _market_scores(connection) if not using_choice else None
            score_payload = (
                _core_score_payload(connection, root, scores)
                if scores is not None else None
            )
            if not score_only:
                _select_construction_allocation(
                    connection,
                    choices["FZ"],
                    config.report.conservation_relative_tolerance,
                )
                _apply_choices(
                    connection, groups, choices, include_construction=True
                )
                if national_targets_path is not None:
                    _reallocate_chosen_by_commune_targets(
                        connection,
                        national_targets_path,
                        load_pilot_config(root / "config" / "pilot.yaml").department,
                        config.report.conservation_relative_tolerance,
                    )
                write_allocation_product(connection, output)
            report_temp = report.with_suffix(".tmp.md")
            report_temp.write_text(report_text, encoding="utf-8")
            replace_with_retry(report_temp, report)
            if scores is not None:
                scores_temp = scores_path.with_suffix(".tmp.json")
                try:
                    scores_temp.write_text(
                        json.dumps(score_payload, indent=2, sort_keys=True) + "\n",
                        encoding="utf-8",
                    )
                    replace_with_retry(scores_temp, scores_path)
                finally:
                    scores_temp.unlink(missing_ok=True)
            checkpoint_temp = checkpoint.with_suffix(".tmp.json")
            checkpoint_temp.write_text(
                json.dumps(
                    {
                        "signature": signature,
                        "choice_provenance": signature["choice_provenance"],
                        "outputs": _file_signatures(data_products, root),
                    },
                    indent=2,
                )
                + "\n",
                encoding="utf-8",
            )
            replace_with_retry(checkpoint_temp, checkpoint)
            job.outputs = [str(p.relative_to(root))
                           for p in (*written_products, checkpoint)]
        finally:
            connection.close()
            spill.cleanup()
    return output


def _check_public_sources(root: Path, config: JobsConfig, year: int) -> None:
    """Reject stale premises and public-site products before use."""
    directory = root / config.report.output_directory
    for path, version, stage, expected in (
        (
            directory / config.premises.summary_pattern.format(year=year),
            5,
            "premises",
            [
                directory / config.premises.output_pattern.format(year=year),
                directory / config.premises.all_output_pattern.format(year=year),
            ],
        ),
        (
            directory / config.public_sites.checkpoint_pattern.format(year=year),
            3,
            "public_sites",
            [directory / config.public_sites.output_pattern.format(year=year)],
        ),
    ):
        state = json.loads(path.read_text(encoding="utf-8"))
        signature = state["signature"]
        if (
            signature.get("version") != version
            or signature.get("config")
            != _stage_config_signature(root, config, stage, year)
        ):
            raise ValueError(f"{path.name} is stale; rebuild its source")
        inputs = signature["inputs"]
        saved = state["outputs"]
        report_pattern = (
            config.premises.report_pattern
            if stage == "premises"
            else config.public_sites.report_pattern
        )
        report = directory / report_pattern.format(year=year)
        if inputs != _file_signatures([root / item for item in inputs], root) or (
            not _data_outputs_match(
                saved, [root / p for p in saved if root / p != report], report, root
            )
        ):
            raise ValueError(f"{path.name} is stale; rebuild its source")
        if (
            not {str(item.relative_to(root)) for item in expected}
            <= state["outputs"].keys()
        ):
            raise ValueError(f"{path.name} does not cover required source outputs")


def _check_public_scores(
    root: Path, config: JobsConfig, settings: PublicAllocationConfig, year: int
) -> None:
    """Check annual comparison inputs and its immutable score snapshot."""
    directory = root / config.report.output_directory
    checkpoint = directory / settings.checkpoint_pattern.format(year=year)
    state = json.loads(checkpoint.read_text(encoding="utf-8"))
    signature = state["signature"]
    inputs = {
        path: value
        for path, value in signature["inputs"].items()
        if path != str((directory / config.market.choice_file).relative_to(root))
    }
    if (
        signature.get("version") != 3
        or signature.get("groups") != sorted(settings.groups)
        or signature.get("config")
        != _stage_config_signature(root, config, "public", year)
        or inputs != _file_signatures([root / path for path in inputs], root)
    ):
        raise ValueError(f"public comparison for {year} is stale; rebuild it")
    score = directory / settings.scores_pattern.format(year=year)
    saved = state["outputs"]
    score_name = str(score.relative_to(root))
    if score_name not in saved or {score_name: saved[score_name]} != _file_signatures(
        [score], root
    ):
        raise ValueError(f"public scores for {year} changed; rebuild comparison")
    _check_public_sources(root, config, year)


def build_public_choice(root: Path = Path(".")) -> Path:
    """Extend the market choice with two-year public-group scores (7.2)."""
    root = root.resolve()
    config = load_jobs_config(root / "config" / "jobs.yaml")
    settings = _public_config(root, config)
    directory = root / config.report.output_directory
    years = sorted(config.premises.vintages)
    if len(years) != 2:
        raise ValueError("public choice requires exactly two years")
    for year in years:
        _check_public_scores(root, config, settings, year)
    paths = [directory / settings.scores_pattern.format(year=year) for year in years]
    annual = [
        _score_values(json.loads(path.read_text(encoding="utf-8")))
        for path in paths
    ]
    scores = {
        group: {
            method: [data[group][method] for data in annual]
            for method in PUBLIC_METHODS
        }
        for group in settings.groups
    }
    selected = _choice_payload(scores, PUBLIC_METHODS)
    output = directory / config.market.choice_file
    payload = json.loads(output.read_text(encoding="utf-8"))
    if payload.get("years") != years or not set(config.market.groups) <= set(
        payload["chosen_methods"]
    ):
        raise ValueError("market choice is missing or has incompatible years")
    changes = _choice_change_messages(
        payload["chosen_methods"], selected["chosen_methods"]
    )
    for field in (
        "chosen_methods",
        "dissimilarity",
        "mean_dissimilarity",
        "margin_to_next",
    ):
        payload[field].update(selected[field])
    payload["public_score_sha256"] = {
        str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in paths
    }
    payload["public_config_signatures"] = {
        str(year): _stage_config_signature(root, config, "public", year)
        for year in years
    }
    with logged_job(
        root / config.report.logs_directory,
        "jobs_public_choice",
        [str(p.relative_to(root)) for p in paths],
        config.report.small_count_threshold,
    ) as job:
        job.warnings.extend(changes)
        temporary = output.with_suffix(".tmp.json")
        try:
            temporary.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
            replace_with_retry(temporary, output)
        finally:
            temporary.unlink(missing_ok=True)
        job.outputs = [str(output.relative_to(root))]
    for message in changes:
        print(message)
    return output


def _public_report(
    connection: duckdb.DuckDBPyConnection,
    config: JobsConfig,
    settings: PublicAllocationConfig,
    year: int,
) -> str:
    """Render commune D and median absolute relative errors for public jobs."""
    connection.execute(
        "CREATE TEMP TABLE evaluation_groups(label VARCHAR, sector VARCHAR)"
    )
    mappings = [(group, group) for group in settings.groups]
    mappings += [("NA5:OQ", group) for group in settings.groups]
    connection.executemany("INSERT INTO evaluation_groups VALUES (?, ?)", mappings)
    connection.execute(
        "CREATE TEMP TABLE size_classes(name VARCHAR, lo DOUBLE, hi DOUBLE)"
    )
    connection.executemany(
        "INSERT INTO size_classes VALUES (?, ?, ?)",
        [(item.name, item.min, item.max) for item in config.noise_size_classes_jobs],
    )
    rows = connection.execute(
        """
        WITH sizes AS (
            SELECT commune, sum(jobs) size FROM commune_controls
            WHERE classification='group' GROUP BY commune
        ), refs AS (
            SELECT commune, sector AS label, jobs FROM commune_controls
            WHERE (classification='group' AND sector IN
                    (SELECT sector FROM requested_groups))
               OR (classification='NA5' AND sector='NA5:OQ')
        ), predicted AS (
            SELECT a.method, a.commune, g.label, sum(a.jobs) jobs
            FROM allocated a JOIN evaluation_groups g USING (sector) GROUP BY ALL
        ), comparison AS (
            SELECT r.label, s.name size_class, m.method, r.jobs actual,
                   coalesce(p.jobs, 0) predicted
            FROM refs r JOIN sizes z USING (commune)
            JOIN size_classes s ON z.size >= s.lo AND (s.hi IS NULL OR z.size < s.hi)
            CROSS JOIN (SELECT DISTINCT method FROM allocation_fallbacks) m
            LEFT JOIN predicted p ON p.commune=r.commune AND p.label=r.label
                                  AND p.method=m.method
        )
        SELECT label, CASE WHEN grouping(size_class)=1 THEN 'overall'
                           ELSE size_class END, method, count(*),
               0.5 * sum(abs(predicted-actual))/nullif(sum(actual), 0),
               median(abs(predicted-actual)/nullif(actual, 0))
        FROM comparison
        GROUP BY GROUPING SETS ((label, size_class, method), (label, method))
        HAVING grouping(size_class)=1 OR count(*) >= ?
        ORDER BY label, grouping(size_class) DESC, size_class, method
    """,
        [settings.minimum_class_communes],
    ).fetchall()
    lines = [
        "# Public jobs validation",
        "",
        "D is half the sum of absolute commune errors divided by census jobs.",
        "Median absolute relative error excludes communes with zero census jobs.",
        "NA5:OQ is an independent census reference; size classes use all groups.",
        "Each variant preserves EPCI controls, including its fallback allocation.",
        "",
        "| Group | Commune size | Key | Communes | D | Median relative error |",
        "|---|---|---|---:|---:|---:|",
    ]
    threshold = config.report.small_count_threshold
    for label, size, method, count, d, median in rows:
        count_text = f"<{threshold}" if count < threshold else str(count)
        d_text = "n/a" if d is None else f"{d:.2%}"
        median_text = "n/a" if median is None else f"{median:.2%}"
        lines.append(
            f"| {label} | {size} | {method} | {count_text} | {d_text} | {median_text} |"
        )
    max_error = connection.sql("""
        SELECT coalesce(max(abs(c.jobs - coalesce(a.jobs, 0))), 0)
        FROM selected_controls c JOIN allocation_fallbacks f USING (epci, sector)
        LEFT JOIN (SELECT method, epci, sector, sum(jobs) AS jobs
                   FROM allocated GROUP BY ALL) a
          ON a.method=f.method AND a.epci=c.epci AND a.sector=c.sector
    """).fetchone()[0]
    lines += [
        "",
        f"Maximum EPCI control difference across keys: {max_error:.12g} jobs.",
        "",
        "## Jobs allocated by fallback level",
        "",
        "Own means the complete variant key; for OSM plus FF, a single",
        "available component is reported as the corresponding fallback.",
        "",
        "| Year | Group | Variant | Fallback level | Jobs |",
        "|---:|---|---|---|---:|",
    ]
    fallback_rows = connection.sql("""
        WITH totals AS (
            SELECT f.sector, f.method, f.fallback, sum(c.jobs) AS jobs
            FROM allocation_fallbacks f JOIN selected_controls c USING (epci, sector)
            GROUP BY f.sector, f.method, f.fallback
        )
        SELECT g.sector, m.method, l.level, coalesce(t.jobs, 0)
        FROM requested_groups g
        CROSS JOIN (SELECT DISTINCT method FROM allocation_fallbacks) m
        CROSS JOIN (VALUES ('own'), ('osm'), ('uncovered_ff'), ('ff_group'),
                           ('all premises'), ('individuals')) l(level)
        LEFT JOIN totals t ON t.sector=g.sector AND t.method=m.method
                          AND t.fallback=l.level
        ORDER BY g.sector, m.method, l.level
    """).fetchall()
    for group, method, level, jobs in fallback_rows:
        jobs_text = f"<{threshold}" if jobs < threshold else f"{jobs:.2f}"
        lines.append(f"| {year} | {group} | {method} | {level} | {jobs_text} |")
    lines.append("")
    return "\n".join(lines)


def build_public(
    year: int,
    groups: list[str],
    root: Path = Path("."),
    *,
    use_choice: bool = True,
    national_controls: Path | None = None,
) -> Path:
    """Compare or allocate public keys to restricted 200 m jobs (7.1, 7.2)."""
    if national_controls is not None:
        from landgrid.jobs.national_keys import allocate_area_keys

        return allocate_area_keys(root, year, groups, "public", national_controls)
    root = root.resolve()
    config = load_jobs_config(root / "config" / "jobs.yaml")
    settings = _public_config(root, config)
    if year not in config.premises.vintages:
        raise ValueError(f"unsupported year {year}")
    if set(groups) != set(settings.groups) or len(groups) != len(set(groups)):
        raise ValueError("public output requires exactly the configured public groups")
    origin_config = load_origins_config(root / "config" / "origins.yaml")
    sources = load_manifest(root / "config" / "sources.yaml")
    directory = root / config.report.output_directory
    directory.mkdir(parents=True, exist_ok=True)
    origin_dir = root / origin_config.report.output_directory
    vintage = config.premises.vintages[year]
    origin = origin_dir / origin_config.downscale.output_pattern.format(year=year)
    residences = origin_dir / origin_config.report.ff_cell_communes_pattern.format(
        vintage=vintage
    )
    metadata = origin_dir / origin_config.report.metadata_pattern.format(
        vintage=vintage
    )
    premises = directory / config.premises.output_pattern.format(year=year)
    all_premises = directory / config.premises.all_output_pattern.format(year=year)
    sites = directory / config.public_sites.output_pattern.format(year=year)
    commune = directory / config.report.commune_pattern.format(year=year)
    epci = directory / config.report.epci_pattern.format(year=year)
    national_control_paths = (
        (
            national_controls / config.report.commune_pattern.format(year=year),
            national_controls / config.report.epci_pattern.format(year=year),
        )
        if national_controls is not None else (None, None)
    )
    national_targets_path = (
        national_allocation_targets_path(config.report, national_controls, year)
        if use_choice and national_controls is not None else None
    )
    contours = root / _source_path(sources, config.market.contours_source)
    passage_path = root / _source_path(sources, config.geography.passage_source)
    inputs = [
        origin,
        residences,
        metadata,
        premises,
        all_premises,
        sites,
        commune,
        epci,
        contours,
        passage_path,
        directory / config.premises.summary_pattern.format(year=year),
        directory / config.public_sites.checkpoint_pattern.format(year=year),
        *(path for path in national_control_paths if path is not None),
        *([national_targets_path] if national_targets_path is not None else []),
    ]
    for path in inputs:
        if not path.is_file():
            raise FileNotFoundError(path)
    _check_public_sources(root, config, year)
    output = directory / settings.output_pattern.format(year=year)
    report = directory / settings.validation_pattern.format(year=year)
    score = directory / settings.scores_pattern.format(year=year)
    checkpoint = directory / settings.checkpoint_pattern.format(year=year)
    choice_path = directory / config.market.choice_file
    choices = dict.fromkeys(groups, "osm")
    choice_signature = None
    if use_choice:
        payload = json.loads(choice_path.read_text(encoding="utf-8"))
        years = sorted(config.premises.vintages)
        expected = {
            str((directory / settings.scores_pattern.format(year=y)).relative_to(root))
            for y in years
        }
        if (
            payload.get("years") != years
            or set(payload.get("public_score_sha256", {})) != expected
            or payload.get("public_config_signatures") != {
                str(y): _stage_config_signature(root, config, "public", y)
                for y in years
            }
        ):
            raise ValueError("public choice is missing or invalid; run --choose")
        for path, digest in payload["public_score_sha256"].items():
            if hashlib.sha256((root / path).read_bytes()).hexdigest() != digest:
                raise ValueError("public choice scores changed; rebuild choice")
        for score_year in years:
            _check_public_scores(root, config, settings, score_year)
        choices = {group: payload["chosen_methods"][group] for group in groups}
        if any(method not in PUBLIC_METHODS for method in choices.values()):
            raise ValueError("invalid public choice methods")
        choice_signature = {
            "chosen_methods": choices,
            "score_sha256": payload["public_score_sha256"],
        }
    provenance = _choice_provenance(root, choice_path, choices, applied=use_choice)
    signature = {
        "version": 3,
        "allocation_product_version": 3,
        "groups": sorted(groups),
        "inputs": _file_signatures(inputs, root),
        "config": _stage_config_signature(root, config, "public", year),
        "choice": choice_signature,
    }
    with logged_job(
        root / config.report.logs_directory,
        f"jobs_{year}_public",
        [
            str(p.relative_to(root))
            for p in [*inputs, *([choice_path] if use_choice else [])]
        ],
        config.report.small_count_threshold,
    ) as job:
        written = [report, score] if not use_choice else [output, report, score]
        if all(path.is_file() for path in (*written, checkpoint)):
            previous = json.loads(checkpoint.read_text(encoding="utf-8"))
            if previous.get("signature") == signature and _data_outputs_match(
                previous.get("outputs"), [path for path in written if path != report],
                report, root
            ):
                if not report.is_file():
                    job.warnings.append(f"Report missing: {report}")
                job.outputs = [
                    str(p.relative_to(root))
                    for p in (*written, checkpoint)
                ]
                return output
        connection, spill = open_restricted_connection(directory)
        try:
            for name, path in (
                ("origins", origin),
                ("residences", residences),
            ):
                connection.read_parquet(str(path)).create_view(name)
            register_control_views(
                connection,
                commune,
                epci,
                national_commune_path=national_control_paths[0],
                national_epci_path=national_control_paths[1],
                national_targets_path=national_targets_path,
                core_department=(
                    load_pilot_config(root / "config" / "pilot.yaml").department
                    if national_targets_path is not None else None
                ),
            )
            members_source = (
                "area_national_commune_controls"
                if national_targets_path is not None else "commune_controls"
            )
            connection.execute(f"""
                CREATE TEMP TABLE members AS SELECT DISTINCT commune, epci
                FROM {members_source} WHERE classification = 'group'
            """)
            if connection.sql("""
                SELECT count(*) FROM (SELECT commune FROM members GROUP BY commune
                                      HAVING count(*) <> 1)
            """).fetchone()[0]:
                raise ValueError("commune controls have inconsistent EPCI membership")
            member_codes = {
                r[0] for r in connection.sql("SELECT commune FROM members").fetchall()
            }
            source_year = int(
                json.loads(metadata.read_text(encoding="utf-8"))["cog"]["source_year"]
            )
            passage = _read_passage(
                passage_path,
                source_year,
                config.geography,
                selected_communes=member_codes,
                epci_by_commune=_read_epci_members(
                    root / _source_path(sources, config.geography.epci_source),
                    None, config.geography,
                ),
            )
            passage.update(origin_config.cog_arrondissements)
            connection.execute(
                "CREATE TEMP TABLE passage(native VARCHAR, commune VARCHAR)"
            )
            _insert_mapping_rows(connection, "passage", list(passage.items()))
            _centres(
                connection, contours, origin_config.downscale.cell_resolution_m,
                origin_config.cog_arrondissements,
            )
            split_population(connection, config.report.conservation_relative_tolerance)
            connection.execute("""
                CREATE TEMP TABLE population AS
                SELECT p.cell_id, p.commune, m.epci, p.individuals
                FROM population_all p JOIN members m USING (commune)
            """)
            for name, path in (
                ("premises", premises),
                ("premises_all", all_premises),
                ("public_sites", sites),
            ):
                connection.read_parquet(str(path)).create_view(f"{name}_input")
                connection.execute(f"""
                    CREATE TEMP TABLE {name}_mapped AS
                    SELECT p.* REPLACE (coalesce(g.commune, p.commune) AS commune)
                    FROM {name}_input p LEFT JOIN passage g ON p.commune=g.native
                """)
                if connection.sql(
                    f"SELECT count(*) FROM {name}_mapped p "
                    "ANTI JOIN members m USING (commune)"
                ).fetchone()[0]:
                    raise ValueError(f"{name} contains communes outside the controls")
                connection.execute(
                    f"CREATE TEMP TABLE {name} AS SELECT p.*, m.epci "
                    f"FROM {name}_mapped p JOIN members m USING (commune)"
                )
            allocate_public_keys(
                connection, groups, config.report.conservation_relative_tolerance
            )
            report_text = _public_report(connection, config, settings, year)
            scores = (
                _market_scores(connection, PUBLIC_METHODS) if not use_choice else None
            )
            score_payload = (
                _core_score_payload(
                    connection, root, scores, PUBLIC_METHODS
                )
                if scores is not None else None
            )
            if use_choice:
                _apply_choices(connection, groups, choices)
                if national_targets_path is not None:
                    _reallocate_chosen_by_commune_targets(
                        connection,
                        national_targets_path,
                        load_pilot_config(root / "config" / "pilot.yaml").department,
                        config.report.conservation_relative_tolerance,
                    )
                write_allocation_product(connection, output)
            _write_text_atomic(report, report_text)
            if scores is not None:
                _write_text_atomic(
                    score,
                    json.dumps(score_payload, indent=2, sort_keys=True) + "\n",
                )
            _write_text_atomic(
                checkpoint,
                json.dumps(
                    {
                        "signature": signature,
                        "choice_provenance": provenance,
                        "outputs": _file_signatures(
                            [path for path in written if path != report], root
                        ),
                    },
                    indent=2,
                )
                + "\n",
            )
            job.outputs = [
                str(p.relative_to(root)) for p in (*written, checkpoint)
            ]
        finally:
            connection.close()
            spill.cleanup()
    return output


def main(argv: list[str] | None = None) -> int:
    """Allocate the configured market or public groups for a census year."""
    parser = argparse.ArgumentParser(description="Allocate jobs to 200 m cells")
    parser.add_argument("--year", type=int)
    parser.add_argument("--groups", help="Comma-separated market or public groups")
    parser.add_argument(
        "--choose", action="store_true", help="Choose keys for both years"
    )
    parser.add_argument(
        "--ignore-choice",
        action="store_true",
        help="Rebuild comparison scores without applying an existing choice",
    )
    parser.add_argument("--root", type=Path, default=Path("."))
    parser.add_argument("--national-controls", type=Path)
    args = parser.parse_args(argv)
    if args.choose:
        if args.year is not None or args.ignore_choice:
            parser.error("--choose cannot be combined with --year or --ignore-choice")
        if args.groups is None:
            result = build_choice(args.root)
        else:
            groups = [group.strip() for group in args.groups.split(",")]
            if groups == ["AZ"]:
                from landgrid.jobs.agriculture import build_farm_choice

                result = build_farm_choice(args.root)
            else:
                config = load_jobs_config(args.root / "config" / "jobs.yaml")
                settings = _public_config(args.root, config)
                if (
                    set(groups) != set(settings.groups)
                    or len(groups) != len(set(groups))
                ):
                    parser.error(
                        "--choose --groups requires exactly AZ or the public groups"
                    )
                result = build_public_choice(args.root)
        print(f"Output: {result}")
        return 0
    if args.year is None or args.groups is None:
        parser.error("--year and --groups are required unless --choose is used")
    groups = [group.strip() for group in args.groups.split(",")]
    if groups == ["AZ"]:
        from landgrid.jobs.agriculture import build_farm_allocation

        result = build_farm_allocation(
            args.year,
            args.root,
            use_choice=not args.ignore_choice,
            national_controls=args.national_controls,
        )
        print(f"Output: {result}")
        return 0
    config = load_jobs_config(args.root / "config" / "jobs.yaml")
    public = _public_config(args.root, config)
    if set(groups) == set(public.groups):
        result = build_public(
            args.year,
            groups,
            args.root,
            use_choice=not args.ignore_choice,
            national_controls=args.national_controls,
        )
    else:
        result = build_market(
            args.year,
            groups,
            args.root,
            use_choice=not args.ignore_choice,
            national_controls=args.national_controls,
        )
        if args.ignore_choice:
            output_directory = args.root / config.report.output_directory
            validation = output_directory / config.market.validation_pattern.format(
                year=args.year
            )
            scores = output_directory / config.market.scores_pattern.format(
                year=args.year
            )
            print(
                f"Validation: {validation}"
            )
            print(f"Scores: {scores}")
            return 0
    print(f"Output: {result}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
