"""Agricultural employment allocation helpers (sections 7.1 and 7.2)."""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import time
from dataclasses import dataclass
from itertools import combinations
from pathlib import Path

import duckdb
import numpy as np
import yaml
from acquire.manifest import load_manifest
from common.config import load_pilot_config
from common.fileio import replace_with_retry
from numpy.typing import NDArray
from pydantic import BaseModel, ConfigDict, model_validator

from landgrid.jobs.controls import (
    JobsConfig,
    _data_outputs_match,
    _file_signatures,
    _insert_mapping_rows,
    _read_epci_members,
    _source_path,
    _stage_config_signature,
    load_jobs_config,
)
from landgrid.jobs.public_sites import _stage_contours
from landgrid.origins.fichiers_fonciers import load_origins_config
from landgrid.origins.job import logged_job, open_restricted_connection

logger = logging.getLogger(__name__)

_LAND_KINDS = ("horticulture", "orchard", "vineyard", "farmland", "meadow")
FARM_METHODS = (
    "equal_land", "farmyard", "fitted_land", "fitted_land_individuals",
    "ff_group", "all premises", "individuals",
)


class FarmAllocationConfig(BaseModel):
    """Names of restricted agricultural comparison and allocation products."""

    model_config = ConfigDict(extra="forbid")
    output_pattern: str
    validation_pattern: str
    scores_pattern: str
    checkpoint_pattern: str
    minimum_class_communes: int

    @model_validator(mode="after")
    def validate_settings(self) -> FarmAllocationConfig:
        if self.minimum_class_communes < 1:
            raise ValueError("minimum class size must be positive")
        for pattern in (
            self.output_pattern, self.validation_pattern, self.scores_pattern,
            self.checkpoint_pattern,
        ):
            if Path(pattern).name != pattern or "{year}" not in pattern:
                raise ValueError("agricultural outputs must be local and year-specific")
        return self


def _allocation_config(root: Path) -> FarmAllocationConfig:
    return FarmAllocationConfig.model_validate(
        yaml.safe_load(
            (root / "config" / "jobs_agriculture.yaml").read_text(encoding="utf-8")
        )
    )


def classify_farm_pieces(
    connection: duckdb.DuckDBPyConnection,
    tag_mapping: list[tuple[str, str, str, int]],
) -> None:
    """Classify clipped OSM polygons while retaining their source tags (7.2)."""
    if not tag_mapping or len({(key, value) for key, value, _, _ in tag_mapping}) != (
        len(tag_mapping)
    ):
        raise ValueError("agricultural source tags must be nonempty and unique")
    connection.execute("""
        CREATE TEMP TABLE farm_tag_mapping(
            tag_key VARCHAR, tag_value VARCHAR, kind VARCHAR, priority INTEGER
        )
    """)
    connection.executemany(
        "INSERT INTO farm_tag_mapping VALUES (?, ?, ?, ?)", tag_mapping
    )
    connection.execute("""
        CREATE TEMP TABLE farm_polygon_pieces AS
        SELECT p.cell_id, p.commune, m.kind, m.priority,
               m.tag_key || '=' || m.tag_value AS source_tag, p.geom
        FROM farm_input_pieces p JOIN farm_tag_mapping m
          ON p.tags[m.tag_key] = m.tag_value
    """)


def merge_farm_pieces(connection: duckdb.DuckDBPyConnection) -> None:
    """Union clipped polygons per cell and commune and return areas in m² (7.2).

    ``farm_polygon_pieces`` must contain cell_id, commune, kind, priority and
    valid polygon geometry clipped to the cell and commune. Lower priorities
    take precedence; distinct types of equal priority must not overlap.
    """
    invalid = connection.sql("""
        SELECT count(*) FROM farm_polygon_pieces
        WHERE cell_id IS NULL OR commune IS NULL OR kind IS NULL
           OR priority IS NULL OR geom IS NULL OR NOT ST_IsValid(geom)
    """).fetchone()[0]
    if invalid:
        raise ValueError("invalid agricultural polygon pieces")
    connection.execute("""
        CREATE TEMP TABLE farm_type_unions AS
        SELECT cell_id, commune, kind, priority, ST_Union_Agg(geom) AS geom,
               sum(ST_Area(geom)) AS before_m2
        FROM farm_polygon_pieces GROUP BY ALL
    """)
    ambiguous = connection.sql("""
        SELECT count(*) FROM farm_type_unions a JOIN farm_type_unions b
          ON a.cell_id=b.cell_id AND a.commune=b.commune
         AND a.kind < b.kind AND a.priority=b.priority
         AND ST_Intersects(a.geom, b.geom)
        WHERE ST_Area(ST_Intersection(a.geom, b.geom)) > 0
    """).fetchone()[0]
    if ambiguous:
        raise ValueError("overlapping equal-priority agricultural types")
    inconsistent = connection.sql("""
        SELECT count(*) FROM (
            SELECT kind FROM farm_type_unions GROUP BY kind
            HAVING count(DISTINCT priority) > 1
        )
    """).fetchone()[0]
    if inconsistent:
        raise ValueError("agricultural type has inconsistent priority")
    connection.execute("""
        CREATE TEMP TABLE farm_merged_areas AS
        WITH higher AS (
            SELECT a.cell_id, a.commune, a.kind,
                   ST_Union_Agg(b.geom) AS geom
            FROM farm_type_unions a JOIN farm_type_unions b
              ON a.cell_id=b.cell_id AND a.commune=b.commune
             AND b.priority < a.priority AND ST_Intersects(a.geom, b.geom)
            GROUP BY a.cell_id, a.commune, a.kind
        )
        SELECT a.cell_id, a.commune, a.kind, a.before_m2,
               ST_Area(CASE WHEN h.geom IS NULL THEN a.geom
                            ELSE ST_Difference(a.geom, h.geom) END) AS after_m2
        FROM farm_type_unions a LEFT JOIN higher h USING (cell_id, commune, kind)
    """)


def _nonnegative_least_squares(
    areas: NDArray[np.float64], jobs: NDArray[np.float64]
) -> NDArray[np.float64]:
    """Fit nonnegative coefficients by enumerating active feature subsets."""
    types = areas.shape[1]
    best = np.zeros(types, dtype=np.float64)
    best_error = float(np.dot(jobs, jobs))
    for size in range(1, types + 1):
        for indices in combinations(range(types), size):
            columns = list(indices)
            coefficients = np.linalg.lstsq(areas[:, columns], jobs, rcond=None)[0]
            if np.any(coefficients < 0):
                continue
            residual = areas[:, columns] @ coefficients - jobs
            error = float(np.dot(residual, residual))
            if error < best_error:
                best_error = error
                best = np.zeros(types, dtype=np.float64)
                best[columns] = coefficients
    return best


def fit_farm_weights(
    areas: NDArray[np.float64],
    jobs: NDArray[np.float64],
    epcis: NDArray[np.str_],
) -> tuple[dict[str, NDArray[np.float64]], NDArray[np.float64]]:
    """Fit nonnegative commune features, holding out each EPCI (section 7.2)."""
    if (
        areas.ndim != 2
        or jobs.ndim != 1
        or epcis.ndim != 1
        or areas.shape[0] != jobs.size
        or jobs.size != epcis.size
        or areas.shape[1] == 0
        or not np.isfinite(areas).all()
        or not np.isfinite(jobs).all()
        or np.any(areas < 0)
        or np.any(jobs < 0)
        or np.any(epcis == "")
    ):
        raise ValueError("invalid commune agricultural areas, jobs, or EPCI codes")
    groups = np.unique(epcis)
    if len(groups) < 2:
        raise ValueError("leave-one-EPCI-out fitting requires at least two EPCIs")
    fits = {
        str(epci): _nonnegative_least_squares(areas[epcis != epci], jobs[epcis != epci])
        for epci in groups
    }
    return fits, _nonnegative_least_squares(areas, jobs)


@dataclass(frozen=True)
class FarmKeyFits:
    """Full and leave-one-EPCI-out AZ model fits and attribution shares."""

    land: NDArray[np.float64]
    land_by_epci: dict[str, NDArray[np.float64]]
    land_individuals: NDArray[np.float64]
    land_individuals_by_epci: dict[str, NDArray[np.float64]]
    land_individuals_cv_share: float | None
    land_individuals_full_share: float | None


def _individual_attribution_share(
    features: NDArray[np.float64],
    epcis: NDArray[np.str_],
    full: NDArray[np.float64],
    fits: dict[str, NDArray[np.float64]],
) -> tuple[float | None, float | None]:
    """Return cross-validated and full-fit shares due to individuals."""
    if not features.shape[0]:
        return None, None
    cross_validated = np.stack([fits[str(epci)] for epci in epcis])
    cv_components = features * cross_validated
    cv_total = float(cv_components.sum())
    cv_people = float(cv_components[:, -1].sum())
    full_components = features * full
    full_total = float(full_components.sum())
    full_people = float(full_components[:, -1].sum())
    return (
        cv_people / cv_total if cv_total > 0 else None,
        full_people / full_total if full_total > 0 else None,
    )


def allocate_farm_keys(
    connection: duckdb.DuckDBPyConnection, tolerance: float, *, cross_validate: bool
) -> FarmKeyFits:
    """Allocate AZ keys; land coefficients are jobs/hectare (sections 7.1, 7.2)."""
    for table in (
        "requested_groups", "selected_controls", "farm_coefficients",
        "farm_individual_coefficients", "farm_key_cells", "farm_weights",
        "allocation_fallbacks", "allocated",
    ):
        connection.execute(f"DROP TABLE IF EXISTS {table}")
    connection.execute("""
        CREATE TEMP TABLE requested_groups AS SELECT 'AZ'::VARCHAR AS sector;
        CREATE TEMP TABLE selected_controls AS
        SELECT * FROM controls WHERE sector='AZ'
    """)
    if connection.sql("""
        SELECT count(*) FROM selected_controls
        WHERE epci IS NULL OR jobs IS NULL OR NOT isfinite(jobs) OR jobs < 0
    """).fetchone()[0] or connection.sql("""
        SELECT count(*) FROM (SELECT epci FROM selected_controls GROUP BY epci
                              HAVING count(*) > 1)
    """).fetchone()[0]:
        raise ValueError("invalid or duplicate AZ EPCI controls")
    if connection.sql("""
        SELECT count(*) FROM commune_controls
        WHERE classification='group' AND sector='AZ'
          AND (epci IS NULL OR commune IS NULL OR jobs IS NULL
               OR NOT isfinite(jobs) OR jobs < 0)
    """).fetchone()[0] or connection.sql("""
        SELECT count(*) FROM (
            SELECT commune FROM commune_controls
            WHERE classification='group' AND sector='AZ'
            GROUP BY commune HAVING count(*) <> 1
        )
    """).fetchone()[0]:
        raise ValueError("invalid or duplicate commune AZ controls")
    if connection.execute("""
        WITH sums AS (
            SELECT epci, sum(jobs) AS jobs FROM commune_controls
            WHERE classification='group' AND sector='AZ' GROUP BY epci
        )
        SELECT count(*) FROM selected_controls c FULL JOIN sums s USING (epci)
        WHERE c.epci IS NULL OR s.epci IS NULL
           OR abs(c.jobs-s.jobs)>?*greatest(1, abs(c.jobs))
    """, [tolerance]).fetchone()[0]:
        raise ValueError("commune AZ controls do not match EPCI controls")
    for table, columns in (
        ("farm_land", tuple(f"{kind}_m2" for kind in _LAND_KINDS)
         + ("farmyard_m2", "farm_building_m2")),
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
    area_sql = ", ".join(
        f"sum({kind}_m2) / 10000.0 AS {kind}"
        for kind in _LAND_KINDS
    )
    rows = connection.sql(f"""
        WITH areas AS (
            SELECT epci, commune, {area_sql}
            FROM farm_land GROUP BY epci, commune
        ), persons AS (
            SELECT epci, commune, sum(individuals) AS individuals
            FROM population GROUP BY epci, commune
        )
        SELECT r.epci, r.commune, r.jobs,
               {", ".join(f"coalesce(a.{kind}, 0)" for kind in _LAND_KINDS)},
               coalesce(p.individuals, 0)
        FROM commune_controls r
        LEFT JOIN areas a USING (epci, commune)
        LEFT JOIN persons p USING (epci, commune)
        WHERE r.classification='group' AND r.sector='AZ'
        ORDER BY r.epci, r.commune
    """).fetchall()
    if not rows:
        raise ValueError("no commune AZ controls for fitting")
    epcis = np.array([row[0] for row in rows], dtype=np.str_)
    jobs = np.array([row[2] for row in rows], dtype=np.float64)
    features = np.array([row[3:] for row in rows], dtype=np.float64)
    fits, full = fit_farm_weights(
        features[:, :len(_LAND_KINDS)], jobs, epcis
    )
    individual_fits, individual_full = fit_farm_weights(
        features, jobs, epcis
    )
    cv_share, full_share = _individual_attribution_share(
        features, epcis, individual_full, individual_fits
    )
    land_coefficients = [
        fits[epci] if cross_validate else full for epci in fits
    ]
    land_individual_coefficients = [
        individual_fits[epci] if cross_validate else individual_full
        for epci in individual_fits
    ]
    connection.execute("""
        CREATE TEMP TABLE farm_coefficients(
            epci VARCHAR, horticulture DOUBLE, orchard DOUBLE, vineyard DOUBLE,
            farmland DOUBLE, meadow DOUBLE
        )
    """)
    connection.executemany(
        "INSERT INTO farm_coefficients VALUES (?, ?, ?, ?, ?, ?)",
        [
            (epci, *values)
            for epci, values in zip(fits, land_coefficients, strict=True)
        ],
    )
    connection.execute("""
        CREATE TEMP TABLE farm_individual_coefficients(
            epci VARCHAR, horticulture DOUBLE, orchard DOUBLE, vineyard DOUBLE,
            farmland DOUBLE, meadow DOUBLE, individuals DOUBLE
        )
    """)
    connection.executemany(
        "INSERT INTO farm_individual_coefficients VALUES (?, ?, ?, ?, ?, ?, ?)",
        [
            (epci, *values)
            for epci, values in zip(
                individual_fits, land_individual_coefficients, strict=True
            )
        ],
    )
    connection.execute("""
        CREATE TEMP TABLE farm_key_cells AS
        WITH land AS (
            SELECT epci, cell_id, commune,
                   sum(horticulture_m2) AS horticulture_m2,
                   sum(orchard_m2) AS orchard_m2,
                   sum(vineyard_m2) AS vineyard_m2,
                   sum(farmland_m2) AS farmland_m2,
                   sum(meadow_m2) AS meadow_m2,
                   sum(farmyard_m2) AS farmyard_m2,
                   sum(farm_building_m2) AS farm_building_m2
            FROM farm_land GROUP BY epci, cell_id, commune
        ), persons AS (
            SELECT epci, cell_id, commune, sum(individuals) AS individuals
            FROM population GROUP BY epci, cell_id, commune
        )
        SELECT coalesce(l.epci, p.epci) AS epci,
               coalesce(l.cell_id, p.cell_id) AS cell_id,
               coalesce(l.commune, p.commune) AS commune,
               coalesce(l.horticulture_m2, 0) AS horticulture_m2,
               coalesce(l.orchard_m2, 0) AS orchard_m2,
               coalesce(l.vineyard_m2, 0) AS vineyard_m2,
               coalesce(l.farmland_m2, 0) AS farmland_m2,
               coalesce(l.meadow_m2, 0) AS meadow_m2,
               coalesce(l.farmyard_m2, 0) AS farmyard_m2,
               coalesce(l.farm_building_m2, 0) AS farm_building_m2,
               coalesce(p.individuals, 0) AS individuals
        FROM land l FULL OUTER JOIN persons p
          USING (epci, cell_id, commune)
    """)
    fitted = " + ".join(
        f"f.{kind}_m2 * c.{kind} / 10000.0" for kind in _LAND_KINDS
    )
    fitted_with_individuals = (
        fitted + " + f.individuals * c.individuals"
    )
    equal = " + ".join(f"f.{kind}_m2" for kind in _LAND_KINDS)
    connection.execute(f"""
        CREATE TEMP TABLE farm_weights AS
        SELECT 'equal_land' AS method, f.epci, 'AZ' AS sector, f.cell_id, f.commune,
               ({equal}) / 10000.0 AS weight FROM farm_land f
        UNION ALL
        SELECT 'farmyard', f.epci, 'AZ', f.cell_id, f.commune,
               f.farmyard_m2 + f.farm_building_m2 FROM farm_land f
        UNION ALL
        SELECT 'fitted_land', f.epci, 'AZ', f.cell_id, f.commune,
               {fitted} FROM farm_land f JOIN farm_coefficients c USING (epci)
        UNION ALL
        SELECT 'fitted_land_individuals', f.epci, 'AZ', f.cell_id, f.commune,
               {fitted_with_individuals}
        FROM farm_key_cells f JOIN farm_individual_coefficients c USING (epci)
        UNION ALL
        SELECT 'ff_group', epci, 'AZ', cell_id, commune, weight
        FROM premises WHERE job_group='AZ'
        UNION ALL
        SELECT 'all premises', epci, 'AZ', cell_id, commune, weight FROM premises_all
        UNION ALL
        SELECT 'individuals', epci, 'AZ', cell_id, commune, individuals
        FROM population
    """)
    connection.execute("""
        CREATE TEMP TABLE allocation_fallbacks AS
        WITH sums AS (
            SELECT epci, sector, method, sum(weight) weight
            FROM farm_weights GROUP BY ALL
        ), availability AS (
            SELECT c.epci, c.sector, m.method,
                   coalesce(o.weight, 0) own, coalesce(a.weight, 0) all_premises,
                   coalesce(p.weight, 0) individuals
            FROM selected_controls c
            CROSS JOIN (VALUES ('equal_land'), ('farmyard'), ('fitted_land'),
                ('fitted_land_individuals'), ('ff_group'), ('all premises'),
                ('individuals')) m(method)
            LEFT JOIN sums o ON o.epci=c.epci AND o.method=m.method
            LEFT JOIN sums a ON a.epci=c.epci AND a.method='all premises'
            LEFT JOIN sums p ON p.epci=c.epci AND p.method='individuals'
        ), selected AS (
            SELECT *, CASE WHEN own>0 THEN 'own'
                WHEN method<>'individuals' AND all_premises>0 THEN 'all premises'
                WHEN individuals>0 THEN 'individuals' ELSE 'none' END fallback
            FROM availability
        )
        SELECT epci, sector, method, fallback,
               CASE WHEN fallback='own' THEN method ELSE fallback END key_method
        FROM selected
    """)
    missing = connection.sql("""
        SELECT c.epci, f.method FROM selected_controls c
        JOIN allocation_fallbacks f USING (epci, sector)
        WHERE c.jobs>0 AND f.fallback='none'
    """).fetchall()
    if missing:
        raise ValueError(f"positive EPCI control has no allocation key: {missing}")
    connection.execute("""
        CREATE TEMP TABLE allocated AS
        SELECT f.method, w.epci, w.sector, w.cell_id, w.commune,
               c.jobs*w.weight/sum(w.weight) OVER
                    (PARTITION BY f.method, w.epci, w.sector) jobs
        FROM farm_weights w JOIN selected_controls c USING (epci, sector)
        JOIN allocation_fallbacks f ON f.epci=w.epci AND f.sector=w.sector
                                   AND f.key_method=w.method
        WHERE w.weight>0
    """)
    if connection.execute("""
        SELECT count(*) FROM selected_controls c JOIN allocation_fallbacks f
          USING (epci, sector)
        LEFT JOIN (SELECT method, epci, sector, sum(jobs) jobs
                   FROM allocated GROUP BY ALL) a
          ON a.method=f.method AND a.epci=c.epci AND a.sector=c.sector
        WHERE abs(c.jobs-coalesce(a.jobs, 0)) > ?*greatest(1, abs(c.jobs))
    """, [tolerance]).fetchone()[0]:
        raise ValueError("allocated jobs do not conserve EPCI controls")
    return FarmKeyFits(
        land=full,
        land_by_epci=fits,
        land_individuals=individual_full,
        land_individuals_by_epci=individual_fits,
        land_individuals_cv_share=cv_share,
        land_individuals_full_share=full_share,
    )


def _stage_farm_features(
    connection: duckdb.DuckDBPyConnection,
    osm_path: Path,
    resolution_m: int,
    config: JobsConfig,
) -> None:
    """Clip agricultural OSM polygons to 2026 commune-cell pieces in m² (7.2)."""
    started = time.monotonic()
    connection.read_parquet(str(osm_path)).create_view("farm_osm_source")
    columns = {
        row[0]
        for row in connection.execute(
            "DESCRIBE SELECT * FROM farm_osm_source"
        ).fetchall()
    }
    required = {
        "osm_kind", "osm_id", "tags", "is_agricultural_land",
        "is_farm_building", "geometry_type", "geometry_wkb",
    }
    missing = required - columns
    if missing:
        raise ValueError(f"OSM jobs extract lacks columns: {sorted(missing)}")

    mapped_tags = [
        (tag.tag_key, tag.tag_value, tag.kind, tag.priority)
        for tag in config.agriculture.land_tags
    ]
    feature_tags = {
        (key, value)
        for key, value, _, _ in mapped_tags
    }
    feature_tags.add(("landuse", config.agriculture.farmyard_tag))
    feature_tags.update(
        ("building", value) for value in config.agriculture.farm_building_values
    )
    connection.execute("""
        CREATE TEMP TABLE farm_feature_tags(tag_key VARCHAR, tag_value VARCHAR)
    """)
    connection.executemany(
        "INSERT INTO farm_feature_tags VALUES (?, ?)", sorted(feature_tags)
    )
    connection.execute("""
        CREATE TEMP TABLE farm_osm_features AS
        SELECT * FROM (
            SELECT osm_kind, osm_id, tags,
                   ST_CollectionExtract(
                       ST_MakeValid(ST_GeomFromWKB(geometry_wkb)), 3
                   ) AS geom
            FROM farm_osm_source
            WHERE (is_agricultural_land OR is_farm_building)
              AND geometry_wkb IS NOT NULL
              AND EXISTS (
                  SELECT 1 FROM farm_feature_tags t
                  WHERE tags[t.tag_key] = t.tag_value
              )
        ) WHERE NOT ST_IsEmpty(geom)
    """)
    logger.warning(
        "Staged farm OSM features in %.2f seconds", time.monotonic() - started
    )
    started = time.monotonic()
    connection.execute("""
        CREATE TEMP TABLE farm_commune_clips AS
        SELECT f.osm_kind, f.osm_id, f.tags, c.commune,
               ST_Intersection(f.geom, c.geom) AS geom
        FROM farm_osm_features f
        JOIN site_contours c ON ST_Intersects(f.geom, c.geom)
        WHERE c.epci IS NOT NULL
    """)
    logger.warning(
        "Clipped farms to communes in %.2f seconds", time.monotonic() - started
    )
    started = time.monotonic()
    connection.execute("""
        CREATE TEMP TABLE farm_cell_pieces AS
        WITH indexed AS (
            SELECT c.*, east.ix AS easting_index, north.iy AS northing_index
            FROM farm_commune_clips c
            CROSS JOIN UNNEST(generate_series(
                floor(ST_XMin(c.geom) / ?)::BIGINT,
                floor(ST_XMax(c.geom) / ?)::BIGINT
            )) AS east(ix)
            CROSS JOIN UNNEST(generate_series(
                floor(ST_YMin(c.geom) / ?)::BIGINT,
                floor(ST_YMax(c.geom) / ?)::BIGINT
            )) AS north(iy)
        ), clipped AS (
            SELECT (northing_index * 100000 + easting_index)::BIGINT AS cell_id,
                   commune, tags,
                   ST_Intersection(
                       geom,
                       ST_MakeEnvelope(
                           easting_index * ?, northing_index * ?,
                           (easting_index + 1) * ?, (northing_index + 1) * ?
                       )
                   ) AS geom
            FROM indexed
        )
        SELECT cell_id, commune, tags, geom
        FROM clipped
        WHERE NOT ST_IsEmpty(geom) AND ST_Area(geom) > 0
    """, [resolution_m] * 8)
    logger.warning(
        "Clipped farms to cells in %.2f seconds", time.monotonic() - started
    )
    started = time.monotonic()
    connection.execute("""
        CREATE TEMP TABLE farm_input_pieces AS
        SELECT cell_id, commune, tags, geom FROM farm_cell_pieces
    """)
    classify_farm_pieces(connection, mapped_tags)
    merge_farm_pieces(connection)
    logger.warning("Merged farm pieces in %.2f seconds", time.monotonic() - started)
    started = time.monotonic()
    farmyard = config.agriculture.farmyard_tag.replace("'", "''")
    buildings = ", ".join(
        "'" + value.replace("'", "''") + "'"
        for value in config.agriculture.farm_building_values
    )
    connection.execute(f"""
        CREATE TEMP TABLE farm_other_areas AS
        SELECT cell_id, commune, 'farmyard' AS measure,
               ST_Area(ST_Union_Agg(geom))::DOUBLE AS area_m2
        FROM farm_cell_pieces
        WHERE tags['landuse'] = '{farmyard}'
        GROUP BY cell_id, commune
        UNION ALL
        SELECT cell_id, commune, 'farm_building' AS measure,
               ST_Area(ST_Union_Agg(geom))::DOUBLE AS area_m2
        FROM farm_cell_pieces
        WHERE tags['building'] IN ({buildings})
        GROUP BY cell_id, commune
    """)
    connection.execute("""
        CREATE TEMP TABLE farm_land_cells AS
        WITH land AS (
            SELECT cell_id, commune,
                   sum(after_m2) FILTER (WHERE kind = 'horticulture')::DOUBLE
                       AS horticulture_m2,
                   sum(after_m2) FILTER (WHERE kind = 'orchard')::DOUBLE
                       AS orchard_m2,
                   sum(after_m2) FILTER (WHERE kind = 'vineyard')::DOUBLE
                       AS vineyard_m2,
                   sum(after_m2) FILTER (WHERE kind = 'farmland')::DOUBLE
                       AS farmland_m2,
                   sum(after_m2) FILTER (WHERE kind = 'meadow')::DOUBLE
                       AS meadow_m2
            FROM farm_merged_areas GROUP BY cell_id, commune
        ), other AS (
            SELECT cell_id, commune,
                   sum(area_m2) FILTER (WHERE measure = 'farmyard')::DOUBLE
                       AS farmyard_m2,
                   sum(area_m2) FILTER (WHERE measure = 'farm_building')::DOUBLE
                       AS farm_building_m2
            FROM farm_other_areas GROUP BY cell_id, commune
        )
        SELECT coalesce(l.cell_id, o.cell_id)::BIGINT AS cell_id,
               coalesce(l.commune, o.commune) AS commune,
               coalesce(l.horticulture_m2, 0)::DOUBLE AS horticulture_m2,
               coalesce(l.orchard_m2, 0)::DOUBLE AS orchard_m2,
               coalesce(l.vineyard_m2, 0)::DOUBLE AS vineyard_m2,
               coalesce(l.farmland_m2, 0)::DOUBLE AS farmland_m2,
               coalesce(l.meadow_m2, 0)::DOUBLE AS meadow_m2,
               coalesce(o.farmyard_m2, 0)::DOUBLE AS farmyard_m2,
               coalesce(o.farm_building_m2, 0)::DOUBLE AS farm_building_m2
        FROM land l FULL OUTER JOIN other o USING (cell_id, commune)
    """)
    logger.warning("Aggregated farm cells in %.2f seconds", time.monotonic() - started)


def _farm_report(
    connection: duckdb.DuckDBPyConnection,
    year: int,
    departments: list[str],
    config: JobsConfig,
) -> str:
    """Render aggregate agricultural areas only; no feature-level data (7.2)."""
    areas = {
        (str(department), str(kind)): (float(before), float(after))
        for department, kind, before, after in connection.execute("""
            SELECT c.department, a.kind, sum(a.before_m2), sum(a.after_m2)
            FROM farm_merged_areas a JOIN site_contours c USING (commune)
            GROUP BY c.department, a.kind
        """).fetchall()
    }
    horticulture_sources = {
        (str(department), str(source_tag)): float(area)
        for department, source_tag, area in connection.execute("""
            SELECT c.department, p.source_tag, sum(ST_Area(p.geom))
            FROM farm_polygon_pieces p JOIN site_contours c USING (commune)
            WHERE p.kind = 'horticulture'
            GROUP BY c.department, p.source_tag
        """).fetchall()
    }
    other_areas = {
        (str(department), str(measure)): float(area)
        for department, measure, area in connection.execute("""
            SELECT c.department, a.measure, sum(a.area_m2)
            FROM farm_other_areas a JOIN site_contours c USING (commune)
            GROUP BY c.department, a.measure
        """).fetchall()
    }
    tags = sorted(
        f"{tag.tag_key}={tag.tag_value}"
        for tag in config.agriculture.land_tags
        if tag.kind == "horticulture"
    )
    lines = [
        f"# Farm land areas — {year}",
        "",
        "Areas are clipped to 2026 commune contours and reported in m². "
        "Feature counts and feature-level records are not included.",
        "",
        "## Land by type",
        "",
        "| Department | Type | Before merging (m²) | After merging (m²) |",
        "|---|---|---:|---:|",
    ]
    for department in departments:
        for kind in _LAND_KINDS:
            before, after = areas.get((department, kind), (0.0, 0.0))
            lines.append(
                f"| {department} | {kind} | {before:,.2f} | {after:,.2f} |"
            )
    lines.extend([
        "",
        "## Horticulture source tags before merging",
        "",
        "| Department | Source tag | Area (m²) |",
        "|---|---|---:|",
    ])
    for department in departments:
        for tag in tags:
            lines.append(
                f"| {department} | `{tag}` | "
                f"{horticulture_sources.get((department, tag), 0.0):,.2f} |"
            )
    lines.extend([
        "",
        "## Farmyards and farm buildings",
        "",
        "| Department | Measure | Area (m²) |",
        "|---|---|---:|",
    ])
    for department in departments:
        for measure in ("farmyard", "farm_building"):
            lines.append(
                f"| {department} | {measure} | "
                f"{other_areas.get((department, measure), 0.0):,.2f} |"
            )
    lines.append("")
    return "\n".join(lines)


def _write_json(path: Path, payload: dict[str, object]) -> None:
    temporary = path.with_suffix(".tmp.json")
    try:
        temporary.write_text(
            json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        replace_with_retry(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def build_farm_land(year: int, root: Path = Path(".")) -> Path:
    """Build the restricted 200 m agricultural land table (sections 7.1, 7.2)."""
    root = root.resolve()
    config = load_jobs_config(root / "config" / "jobs.yaml")
    if year not in config.premises.vintages:
        raise ValueError(f"unsupported year {year}")
    origins = load_origins_config(root / "config" / "origins.yaml")
    pilot = load_pilot_config(root / "config" / "pilot.yaml")
    sources = load_manifest(root / "config" / "sources.yaml")
    vintage = config.premises.vintages[year]
    epci = root / _source_path(sources, config.geography.epci_source)
    contours = root / _source_path(sources, config.market.contours_source)
    members = _read_epci_members(epci, pilot.department, config.geography)
    directory = root / config.report.output_directory
    directory.mkdir(parents=True, exist_ok=True)
    osm_path = directory / config.premises.osm_pattern.format(vintage=vintage)
    output = directory / config.agriculture.output_pattern.format(year=year)
    report = directory / config.agriculture.report_pattern.format(year=year)
    checkpoint = directory / config.agriculture.checkpoint_pattern.format(year=year)
    inputs = [epci, contours, osm_path]
    for path in inputs:
        if not path.is_file():
            raise FileNotFoundError(path)
    signature = {
        "version": 2,
        "year": year,
        "inputs": _file_signatures(inputs, root),
        "config": _stage_config_signature(root, config, "farm_land", year),
    }
    with logged_job(
        root / config.report.logs_directory,
        f"jobs_farm_land_{year}",
        [str(path.relative_to(root)) for path in inputs],
        config.report.small_count_threshold,
    ) as job:
        if all(path.is_file() for path in (output, checkpoint)):
            previous = json.loads(checkpoint.read_text(encoding="utf-8"))
            if previous.get("signature") == signature and _data_outputs_match(
                previous.get("outputs"), [output], report, root
            ):
                if not report.is_file():
                    job.warnings.append(f"Report missing: {report}")
                job.counts.update(previous.get("counts", {}))
                job.outputs = [
                    str(path.relative_to(root)) for path in (output, report)
                ]
                return output
        connection, spill = open_restricted_connection(directory)
        try:
            connection.execute("LOAD spatial")
            connection.execute(
                "CREATE TEMP TABLE members(commune VARCHAR, epci VARCHAR)"
            )
            connection.executemany(
                "INSERT INTO members VALUES (?, ?)", list(members.items())
            )
            _stage_contours(connection, contours)
            _stage_farm_features(
                connection, osm_path, origins.downscale.cell_resolution_m, config
            )
            departments = sorted({commune[:2] for commune in members})
            report_text = _farm_report(connection, year, departments, config)
            cell_rows = int(connection.sql(
                "SELECT count(*) FROM farm_land_cells"
            ).fetchone()[0])
            job.counts.update({
                "cell_commune_rows": cell_rows,
                "communes": len(members),
            })
            temporary = output.with_suffix(".tmp.parquet")
            try:
                started = time.monotonic()
                connection.sql("""
                    SELECT * FROM farm_land_cells
                    ORDER BY cell_id, commune
                """).write_parquet(str(temporary), compression="zstd")
                replace_with_retry(temporary, output)
                logger.warning(
                    "Wrote farm cells in %.2f seconds", time.monotonic() - started
                )
            finally:
                temporary.unlink(missing_ok=True)
            report_temp = report.with_suffix(".tmp.md")
            try:
                report_temp.write_text(report_text, encoding="utf-8")
                replace_with_retry(report_temp, report)
            finally:
                report_temp.unlink(missing_ok=True)
            _write_json(checkpoint, {
                "signature": signature,
                "outputs": _file_signatures([output], root),
                "counts": job.counts,
            })
            job.outputs = [
                str(path.relative_to(root)) for path in (output, report, checkpoint)
            ]
        finally:
            connection.close()
            spill.cleanup()
    return output


def _check_farm_source(root: Path, config: JobsConfig, year: int) -> None:
    """Reject stale farm land, its inputs, or its output (section 7.2)."""
    directory = root / config.report.output_directory
    sources = load_manifest(root / "config" / "sources.yaml")
    vintage = config.premises.vintages[year]
    inputs = [
        root / _source_path(sources, config.geography.epci_source),
        root / _source_path(sources, config.market.contours_source),
        directory / config.premises.osm_pattern.format(vintage=vintage),
    ]
    for path in inputs:
        if not path.is_file():
            raise FileNotFoundError(path)
    expected = {
        "version": 2,
        "year": year,
        "inputs": _file_signatures(inputs, root),
        "config": _stage_config_signature(root, config, "farm_land", year),
    }
    state = json.loads(
        (directory / config.agriculture.checkpoint_pattern.format(year=year))
        .read_text(encoding="utf-8")
    )
    outputs = [directory / config.agriculture.output_pattern.format(year=year)]
    report = directory / config.agriculture.report_pattern.format(year=year)
    if (
        not all(path.is_file() for path in outputs)
        or state.get("signature") != expected
        or not _data_outputs_match(state.get("outputs"), outputs, report, root)
    ):
        raise ValueError(f"farm land for {year} is stale; rebuild it")


def _check_farm_scores(
    root: Path, config: JobsConfig, settings: FarmAllocationConfig, year: int
) -> None:
    """Verify annual comparison inputs and immutable score snapshot."""
    directory = root / config.report.output_directory
    state = json.loads(
        (directory / settings.checkpoint_pattern.format(year=year))
        .read_text(encoding="utf-8")
    )
    signature = state["signature"]
    choice_name = str((directory / config.market.choice_file).relative_to(root))
    inputs = {k: v for k, v in signature["inputs"].items() if k != choice_name}
    if (
        signature.get("version") != 4
        or signature.get("config")
        != _stage_config_signature(root, config, "agriculture", year)
        or inputs != _file_signatures([root / path for path in inputs], root)
    ):
        raise ValueError(f"agriculture comparison for {year} is stale; rebuild it")
    score = directory / settings.scores_pattern.format(year=year)
    name = str(score.relative_to(root))
    if name not in state["outputs"] or {name: state["outputs"][name]} != (
        _file_signatures([score], root)
    ):
        raise ValueError(f"agriculture scores for {year} changed; rebuild comparison")
    _check_premises_source(root, config, year)
    _check_farm_source(root, config, year)


def _check_premises_source(root: Path, config: JobsConfig, year: int) -> None:
    """Verify the premises build without requiring unrelated public sites."""
    from landgrid.jobs.controls import _stage_config_signature

    directory = root / config.report.output_directory
    state = json.loads(
        (directory / config.premises.summary_pattern.format(year=year))
        .read_text(encoding="utf-8")
    )
    signature = state["signature"]
    required = {
        str((directory / pattern.format(year=year)).relative_to(root))
        for pattern in (
            config.premises.output_pattern, config.premises.all_output_pattern
        )
    }
    if (
        signature.get("version") != 5
        or signature.get("config")
        != _stage_config_signature(root, config, "premises", year)
        or signature["inputs"] != _file_signatures(
            [root / path for path in signature["inputs"]], root
        )
        or not _data_outputs_match(
            state["outputs"],
            [root / path for path in state["outputs"]
             if path != str((directory / config.premises.report_pattern.format(
                 year=year
             )).relative_to(root))],
            directory / config.premises.report_pattern.format(year=year),
            root,
        )
        or not required <= state["outputs"].keys()
    ):
        raise ValueError(f"premises for {year} are stale; rebuild them")


def build_farm_choice(root: Path = Path(".")) -> Path:
    """Extend the choice with the lowest two-year AZ dissimilarity (7.2)."""
    from landgrid.jobs.allocate import (
        _choice_change_messages,
        _choice_payload,
        _score_values,
    )

    root = root.resolve()
    config = load_jobs_config(root / "config" / "jobs.yaml")
    settings = _allocation_config(root)
    directory = root / config.report.output_directory
    years = sorted(config.premises.vintages)
    if len(years) != 2:
        raise ValueError("agriculture choice requires exactly two years")
    for year in years:
        _check_farm_scores(root, config, settings, year)
    paths = [directory / settings.scores_pattern.format(year=y) for y in years]
    annual = [
        _score_values(json.loads(path.read_text(encoding="utf-8")))
        for path in paths
    ]
    selected = _choice_payload({
        "AZ": {
            method: [data["AZ"][method] for data in annual] for method in FARM_METHODS
        }
    }, FARM_METHODS)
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
        "chosen_methods", "dissimilarity", "mean_dissimilarity", "margin_to_next"
    ):
        payload[field].update(selected[field])
    payload["agriculture_score_sha256"] = {
        str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in paths
    }
    payload["agriculture_config_signatures"] = {
        str(year): _stage_config_signature(root, config, "agriculture", year)
        for year in years
    }
    with logged_job(
        root / config.report.logs_directory, "jobs_agriculture_choice",
        [str(p.relative_to(root)) for p in paths], config.report.small_count_threshold,
    ) as job:
        job.warnings.extend(changes)
        _write_json(output, payload)
        job.outputs = [str(output.relative_to(root))]
    for message in changes:
        print(message)
    return output


def _allocation_report(
    connection: duckdb.DuckDBPyConnection, config: JobsConfig,
    settings: FarmAllocationConfig, year: int,
    fits: FarmKeyFits,
    *, cross_validate: bool = True,
) -> str:
    """Summarize commune error and fitted jobs/hectare (sections 7.1, 7.2)."""
    connection.execute(
        "CREATE TEMP TABLE size_classes(name VARCHAR, lo DOUBLE, hi DOUBLE)"
    )
    connection.executemany(
        "INSERT INTO size_classes VALUES (?, ?, ?)",
        [(s.name, s.min, s.max) for s in config.noise_size_classes_jobs],
    )
    rows = connection.execute("""
        WITH sizes AS (
            SELECT commune, sum(jobs) size FROM commune_controls
            WHERE classification='group' GROUP BY commune
        ), refs AS (
            SELECT commune, sector AS label, jobs FROM commune_controls
            WHERE (classification='group' AND sector='AZ')
               OR (classification='NA5' AND sector='NA5:AZ')
        ), predicted AS (
            SELECT method, commune, sum(jobs) jobs FROM allocated GROUP BY ALL
        ), comparison AS (
            SELECT r.label, s.name size_class, m.method, r.jobs actual,
                   coalesce(p.jobs, 0) predicted
            FROM refs r JOIN sizes z USING (commune)
            JOIN size_classes s ON z.size>=s.lo AND (s.hi IS NULL OR z.size<s.hi)
            CROSS JOIN (SELECT DISTINCT method FROM allocation_fallbacks) m
            LEFT JOIN predicted p ON p.commune=r.commune AND p.method=m.method
        )
        SELECT label, CASE WHEN grouping(size_class)=1 THEN 'overall'
                           ELSE size_class END, method, count(*),
               0.5*sum(abs(predicted-actual))/nullif(sum(actual), 0),
               median(abs(predicted-actual)/nullif(actual, 0))
        FROM comparison
        GROUP BY GROUPING SETS ((label, size_class, method), (label, method))
        HAVING grouping(size_class)=1 OR count(*)>=?
        ORDER BY label, grouping(size_class) DESC, size_class, method
    """, [settings.minimum_class_communes]).fetchall()
    threshold = config.report.small_count_threshold
    lines = [
        f"# Agricultural jobs validation: {year}", "",
        ("Fitted-land uses leave-one-EPCI-out weights. D is half" if cross_validate
         else "Fitted-land uses all-EPCI weights. D is half"),
        "the sum of absolute commune errors divided by census jobs; relative",
        "error medians exclude zero census jobs. NA5:AZ is independent.", "",
        "| Reference | Commune size | Key | Communes | D | Median relative error |",
        "|---|---|---|---:|---:|---:|",
    ]
    for label, size, method, count, d, median in rows:
        n = f"<{threshold}" if count < threshold else str(count)
        d_text = "n/a" if d is None else f"{d:.2%}"
        med_text = "n/a" if median is None else f"{median:.2%}"
        lines.append(f"| {label} | {size} | {method} | {n} | {d_text} | {med_text} |")
    maximum_error = connection.sql("""
        SELECT coalesce(max(abs(c.jobs-coalesce(a.jobs, 0))), 0)
        FROM selected_controls c JOIN allocation_fallbacks f USING (epci, sector)
        LEFT JOIN (SELECT method, epci, sector, sum(jobs) AS jobs
                   FROM allocated GROUP BY ALL) a
          ON a.method=f.method AND a.epci=c.epci AND a.sector=c.sector
    """).fetchone()[0]
    lines += ["", f"Maximum EPCI control difference: {maximum_error:.12g} jobs."]
    matrix = np.stack(list(fits.land_by_epci.values()))
    lines += [
        "", "## Fitted weights (jobs/hectare)", "",
        "| Land type | Full fit | Leave-one-EPCI-out minimum | Maximum |",
        "|---|---:|---:|---:|",
    ]
    for index, kind in enumerate(_LAND_KINDS):
        lines.append(
            f"| {kind} | {fits.land[index]:.6g} | "
            f"{matrix[:, index].min():.6g} | "
            f"{matrix[:, index].max():.6g} |"
        )
    individual_matrix = np.stack(list(fits.land_individuals_by_epci.values()))
    lines += [
        "",
        "## Fitted land and individuals weights",
        "",
        "Land coefficients are jobs/hectare; the individuals coefficient is "
        "jobs/person.",
        "",
        "| Feature | Full fit | Leave-one-EPCI-out minimum | Maximum |",
        "|---|---:|---:|---:|",
    ]
    for index, feature in enumerate((*_LAND_KINDS, "individuals")):
        lines.append(
            f"| {feature} | {fits.land_individuals[index]:.6g} | "
            f"{individual_matrix[:, index].min():.6g} | "
            f"{individual_matrix[:, index].max():.6g} |"
        )
    cv_share = fits.land_individuals_cv_share
    full_share = fits.land_individuals_full_share
    if cross_validate and cv_share is not None:
        lines += [
            "",
            "Leave-one-EPCI-out fitted-model share attributed to individuals: "
            f"{cv_share:.2%}.",
        ]
    if full_share is not None:
        lines.append(
            "All-EPCI fitted-model share attributed to individuals: "
            f"{full_share:.2%}."
        )
    lines += [
        "", "## Fallback jobs", "",
        "| Variant | Level | Jobs |", "|---|---|---:|",
    ]
    for method, level, jobs in connection.sql("""
        SELECT f.method, f.fallback, sum(c.jobs)
        FROM allocation_fallbacks f JOIN selected_controls c USING (epci, sector)
        GROUP BY f.method, f.fallback ORDER BY f.method, f.fallback
    """).fetchall():
        value = f"<{threshold}" if jobs < threshold else f"{jobs:.2f}"
        lines.append(f"| {method} | {level} | {value} |")
    lines += [
        "", "## Known gaps", "",
        "Forestry (division 02, Landes de Gascogne pine forest) and oyster farming",
        "(division 03, Arcachon basin) have no dedicated key. Val de l'Eyre is",
        "a forested EPCI; the basin spans Bassin d'Arcachon Nord (COBAN) and",
        "Bassin d'Arcachon Sud (COBAS). The largest forest/coast EPCI cannot be",
        "ranked from the available farm-land data.", "",
    ]
    return "\n".join(lines)


def build_farm_allocation(
    year: int,
    root: Path = Path("."),
    *,
    use_choice: bool = True,
    national_controls: Path | None = None,
) -> Path:
    """Compare or allocate restricted 200 m agriculture jobs (sections 7.1, 7.2)."""
    if national_controls is not None:
        from landgrid.jobs.national_keys import allocate_area_keys

        return allocate_area_keys(root, year, ["AZ"], "agriculture", national_controls)
    from landgrid.jobs.allocate import (
        _apply_choices,
        _centres,
        _choice_provenance,
        _core_score_payload,
        _market_scores,
        _reallocate_chosen_by_commune_targets,
        _write_text_atomic,
        split_population,
        write_allocation_product,
    )
    from landgrid.jobs.controls import (
        _read_passage,
        national_allocation_targets_path,
        register_control_views,
    )

    root = root.resolve()
    config = load_jobs_config(root / "config" / "jobs.yaml")
    settings = _allocation_config(root)
    if year not in config.premises.vintages:
        raise ValueError(f"unsupported year {year}")
    origins = load_origins_config(root / "config" / "origins.yaml")
    sources = load_manifest(root / "config" / "sources.yaml")
    directory = root / config.report.output_directory
    directory.mkdir(parents=True, exist_ok=True)
    origin_dir = root / origins.report.output_directory
    vintage = config.premises.vintages[year]
    origin = origin_dir / origins.downscale.output_pattern.format(year=year)
    residences = origin_dir / origins.report.ff_cell_communes_pattern.format(
        vintage=vintage
    )
    metadata = origin_dir / origins.report.metadata_pattern.format(vintage=vintage)
    premises = directory / config.premises.output_pattern.format(year=year)
    all_premises = directory / config.premises.all_output_pattern.format(year=year)
    land = directory / config.agriculture.output_pattern.format(year=year)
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
        origin, residences, metadata,
        premises, all_premises, land, commune, epci, contours, passage_path,
        directory / config.premises.summary_pattern.format(year=year),
        directory / config.agriculture.checkpoint_pattern.format(year=year),
        *(path for path in national_control_paths if path is not None),
        *([national_targets_path] if national_targets_path is not None else []),
    ]
    for path in inputs:
        if not path.is_file():
            raise FileNotFoundError(path)
    _check_premises_source(root, config, year)
    _check_farm_source(root, config, year)
    output = directory / settings.output_pattern.format(year=year)
    report = directory / settings.validation_pattern.format(year=year)
    score = directory / settings.scores_pattern.format(year=year)
    checkpoint = directory / settings.checkpoint_pattern.format(year=year)
    choice_path = directory / config.market.choice_file
    choice = "equal_land"
    choice_signature = None
    if use_choice:
        payload = json.loads(choice_path.read_text(encoding="utf-8"))
        years = sorted(config.premises.vintages)
        expected = {
            str((directory / settings.scores_pattern.format(year=y)).relative_to(root))
            for y in years
        }
        hashes = payload.get("agriculture_score_sha256", {})
        if (
            payload.get("years") != years or set(hashes) != expected
            or payload.get("agriculture_config_signatures") != {
                str(y): _stage_config_signature(root, config, "agriculture", y)
                for y in years
            }
        ):
            raise ValueError("agriculture choice is missing or invalid; run --choose")
        for path, digest in hashes.items():
            if hashlib.sha256((root / path).read_bytes()).hexdigest() != digest:
                raise ValueError("agriculture choice scores changed; rebuild choice")
        for score_year in years:
            _check_farm_scores(root, config, settings, score_year)
        choice = payload["chosen_methods"]["AZ"]
        if choice not in FARM_METHODS:
            raise ValueError("invalid agriculture choice method")
        choice_signature = {
            "chosen_methods": {"AZ": choice},
            "score_sha256": hashes,
        }
    provenance = _choice_provenance(
        root, choice_path, {"AZ": choice}, applied=use_choice
    )
    signature = {
        "version": 4,
        "allocation_product_version": 3,
        "inputs": _file_signatures(inputs, root),
        "config": _stage_config_signature(root, config, "agriculture", year),
        "choice": choice_signature,
    }
    with logged_job(
        root / config.report.logs_directory, f"jobs_{year}_agriculture",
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
                    str(p.relative_to(root)) for p in (*written, checkpoint)
                ]
                return output
        connection, spill = open_restricted_connection(directory)
        try:
            for name, path in (("origins", origin), ("residences", residences)):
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
                                      HAVING count(*)<>1)
            """).fetchone()[0]:
                raise ValueError("commune controls have inconsistent EPCI membership")
            member_codes = {
                r[0] for r in connection.sql("SELECT commune FROM members").fetchall()
            }
            source_year = int(
                json.loads(metadata.read_text(encoding="utf-8"))["cog"]["source_year"]
            )
            passage = _read_passage(
                passage_path, source_year, config.geography,
                selected_communes=member_codes,
                epci_by_commune=_read_epci_members(
                    root / _source_path(sources, config.geography.epci_source),
                    None, config.geography,
                ),
            )
            passage.update(origins.cog_arrondissements)
            connection.execute(
                "CREATE TEMP TABLE passage(native VARCHAR, commune VARCHAR)"
            )
            _insert_mapping_rows(connection, "passage", list(passage.items()))
            _centres(
                connection, contours, origins.downscale.cell_resolution_m,
                origins.cog_arrondissements,
            )
            split_population(connection, config.report.conservation_relative_tolerance)
            connection.execute("""
                CREATE TEMP TABLE population AS
                SELECT p.cell_id, p.commune, m.epci, p.individuals
                FROM population_all p JOIN members m USING (commune)
            """)
            excluded_land_rows = 0
            for name, path in (
                ("premises", premises), ("premises_all", all_premises),
                ("farm_land", land),
            ):
                connection.read_parquet(str(path)).create_view(f"{name}_input")
                connection.execute(f"""
                    CREATE TEMP TABLE {name}_mapped AS
                    SELECT p.* REPLACE (coalesce(g.commune, p.commune) AS commune)
                    FROM {name}_input p LEFT JOIN passage g ON p.commune=g.native
                """)
                outside = connection.sql(
                    f"SELECT count(*) FROM {name}_mapped p "
                    "ANTI JOIN members m USING (commune)"
                ).fetchone()[0]
                if outside and name != "farm_land":
                    raise ValueError(f"{name} contains communes outside the controls")
                if name == "farm_land":
                    excluded_land_rows = outside
                    job.counts["farm_land_rows_outside_selected_epci"] = outside
                    if outside:
                        job.warnings.append(
                            "Farm-land source includes out-of-scope communes; "
                            "only selected EPCI members are used."
                        )
                connection.execute(
                    f"CREATE TEMP TABLE {name} AS SELECT p.*, m.epci "
                    f"FROM {name}_mapped p JOIN members m USING (commune)"
                )
            tolerance = config.report.conservation_relative_tolerance
            fits = allocate_farm_keys(
                connection, tolerance, cross_validate=True
            )
            report_text = _allocation_report(
                connection, config, settings, year, fits
            )
            threshold = config.report.small_count_threshold
            excluded_text = (
                f"<{threshold}" if excluded_land_rows < threshold
                else str(excluded_land_rows)
            )
            report_text += (
                f"\nFarm-land rows outside selected EPCI: {excluded_text}. "
                "Excluded before fitting and allocation.\n"
            )
            scores = (
                _market_scores(connection, FARM_METHODS) if not use_choice else None
            )
            score_payload = None
            if scores is not None:
                score_payload = _core_score_payload(
                    connection, root, scores, FARM_METHODS
                )
            if use_choice and choice in (
                "fitted_land", "fitted_land_individuals"
            ):
                for table in (
                    "requested_groups", "selected_controls", "farm_coefficients",
                    "farm_individual_coefficients", "farm_key_cells", "farm_weights",
                    "allocation_fallbacks", "allocated", "size_classes",
                ):
                    connection.execute(f"DROP TABLE {table}")
                fits = allocate_farm_keys(
                    connection, tolerance, cross_validate=False
                )
                final_report = _allocation_report(
                    connection, config, settings, year, fits,
                    cross_validate=False,
                )
                report_text += "\n## Final all-EPCI fit validation\n\n" + final_report
            if use_choice:
                _apply_choices(connection, ["AZ"], {"AZ": choice})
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
            _write_json(checkpoint, {
                "signature": signature,
                "choice_provenance": provenance,
                "outputs": _file_signatures(
                    [path for path in written if path != report], root
                ),
            })
            job.outputs = [
                str(p.relative_to(root)) for p in (*written, checkpoint)
            ]
        finally:
            connection.close()
            spill.cleanup()
    return output


def main(argv: list[str] | None = None) -> int:
    """Build annual agricultural land areas for the selected pilot EPCIs."""
    parser = argparse.ArgumentParser(description="Build agricultural jobs land areas")
    parser.add_argument("--year", type=int, required=True)
    parser.add_argument("--root", type=Path, default=Path("."))
    parser.add_argument("--national-controls", type=Path)
    args = parser.parse_args(argv)
    if args.national_controls is None:
        result = build_farm_land(args.year, args.root)
    else:
        result = build_farm_allocation(
            args.year, args.root, national_controls=args.national_controls
        )
    print(f"Output: {result}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
