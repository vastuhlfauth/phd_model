"""Extract OSM jobs features for an area (core and halo) (section 7.2)."""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import time
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Sequence

import duckdb
from acquire.manifest import SourceFile, load_manifest
from common.areas import metropolitan_departments
from common.config import load_pilot_config
from common.duckdb_io import has_resource_environment, open_connection
from common.fileio import replace_with_retry

from landgrid.contours import contours_table
from landgrid.osm import extract, national

logger = logging.getLogger(__name__)

_PUBLIC_AMENITIES = (
    "school",
    "college",
    "university",
    "kindergarten",
    "hospital",
    "clinic",
    "townhall",
    "courthouse",
    "police",
    "fire_station",
    "prison",
    "post_office",
    "post_depot",
    "library",
    "research_institute",
    "social_facility",
    "social_centre",
    "community_centre",
    "arts_centre",
    "baby_hatch",
    "ranger_station",
    "animal_shelter",
)
_AGRICULTURAL_LANDUSES = (
    "farmland",
    "vineyard",
    "orchard",
    "meadow",
    "farmyard",
    "greenhouse_horticulture",
    "plant_nursery",
)
_FARM_BUILDINGS = ("farm_auxiliary", "barn", "greenhouse")
_EXTRACTION_VERSION = 2
_CANDIDATE_COLUMNS = {
    "kind",
    "id",
    "tags",
    "refs",
    "lat",
    "lon",
    "ref_types",
    "ref_roles",
}


@dataclass(frozen=True)
class AreaGeometry:
    """Pilot EPCI union buffered in EPSG:3035."""

    geometry_wkb: bytes
    epci_count: int


@dataclass(frozen=True)
class ExtractionSummary:
    """Counts and timings for one checkpointed OSM extraction."""

    year: int
    input_path: str
    output_path: str
    checkpoint_directory: str
    elapsed_seconds: float
    input_bytes: int
    epci_count: int
    feature_count: int
    building_count: int
    public_site_count: int
    agricultural_count: int
    construction_count: int
    unassembled_relation_count: int
    candidate_stage_reused: bool


def _sql_path(path: str | Path) -> str:
    """Quote a local path for DuckDB SQL."""
    return str(Path(path).resolve()).replace("\\", "/").replace("'", "''")


def _sql_text(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _sql_values(values: Sequence[str]) -> str:
    return ", ".join(_sql_text(value) for value in values)


def _feature_tag_filter(tags: str) -> str:
    amenities = _sql_values(_PUBLIC_AMENITIES)
    landuses = _sql_values(_AGRICULTURAL_LANDUSES)
    return f"""
        (
            ({tags}['building'] IS NOT NULL AND {tags}['building'] <> 'no')
            OR {tags}['amenity'] IN ({amenities})
            OR {tags}['office'] = 'government'
            OR {tags}['landuse'] IN ({landuses})
            OR {tags}['landuse'] = 'construction'
            OR {tags}['highway'] = 'construction'
            OR {tags}['railway'] = 'construction'
        )
    """


def _node_tag_filter(tags: str) -> str:
    amenities = _sql_values(_PUBLIC_AMENITIES)
    return f"""
        (
            (
                {tags}['building'] IS NOT NULL
                AND {tags}['building'] <> 'no'
            )
            OR {tags}['amenity'] IN ({amenities})
            OR {tags}['office'] = 'government'
            OR {tags}['landuse'] = 'construction'
            OR {tags}['highway'] = 'construction'
            OR {tags}['railway'] = 'construction'
        )
    """


def build_pilot_area(
    connection: duckdb.DuckDBPyConnection,
    contours_path: str | Path,
    *,
    department: str,
    halo_km: float,
) -> AreaGeometry:
    """Dissolve all 2026 EPCIs containing pilot communes and buffer in metres."""
    if halo_km <= 0:
        raise ValueError("halo_km must be positive")

    connection.execute("LOAD spatial")
    started = time.monotonic()
    contours = contours_table(connection, Path(contours_path))
    row = connection.execute(
        f"""
        WITH communes AS MATERIALIZED (
            SELECT departement, epci, ST_MakeValid(geom) AS geom
            FROM {contours}
            WHERE epci IS NOT NULL
        ),
        pilot_epcis AS (
            SELECT DISTINCT epci
            FROM communes
            WHERE departement = ?
        ),
        dissolved AS (
            SELECT ST_Union_Agg(c.geom) AS geom
            FROM communes c
            JOIN pilot_epcis p USING (epci)
        ),
        projected AS (
            SELECT ST_Transform(geom, 'EPSG:4326', 'EPSG:3035', true) AS geom
            FROM dissolved
        ),
        buffered AS (
            SELECT ST_Buffer(geom, ?) AS geom
            FROM projected
            WHERE geom IS NOT NULL
        )
        SELECT ST_AsWKB(geom),
               (SELECT count(*) FROM pilot_epcis)
        FROM buffered
        """,
        [department, halo_km * 1000],
    ).fetchone()
    if row is None or row[0] is None or row[1] == 0:
        raise ValueError(
            f"no 2026 EPCI contours found for department {department!r}"
        )
    logger.warning("Built jobs area in %.2f seconds", time.monotonic() - started)
    return AreaGeometry(bytes(row[0]), int(row[1]))


BBox = extract.BBox
_area_bbox = extract._area_bbox
_bbox_filter = extract._bbox_filter
_selection_query = extract._selection_query
_candidate_assembly_query = extract._candidate_assembly_query
_run_stage = extract._run_stage
_write_parquet_stage = extract._write_parquet_stage
_write_json = extract._write_json


def _seed_pass_query(pbf_path: str | Path, bbox: BBox) -> str:
    return extract._seed_pass_query(pbf_path, bbox, _feature_tag_filter("tags"))


def _way_pass_query(pbf_path: str | Path, seed_path: str | Path) -> str:
    return extract._way_pass_query(pbf_path, seed_path, _feature_tag_filter("tags"))


def _node_pass_query(pbf_path: str | Path, ways_path: str | Path,
                     selection_path: str | Path, bbox: BBox) -> str:
    return extract._node_pass_query(
        pbf_path, ways_path, selection_path, bbox, _node_tag_filter("tags")
    )


def _write_candidate_stage(connection: duckdb.DuckDBPyConnection, pbf: Path,
                           checkpoint: Path, candidate_stage: Path,
                           signature: str) -> None:
    extract._write_candidate_stage(
        connection, pbf, checkpoint, candidate_stage, signature,
        _feature_tag_filter("tags"), _node_tag_filter("tags")
    )


def _write_features(
    connection: duckdb.DuckDBPyConnection,
    candidate_path: str | Path,
    output_path: str | Path,
    area: AreaGeometry | None,
    *,
    year: int,
    clip: bool = True,
) -> None:
    """Assemble EPSG:3035 ways and multipolygons, then clip to the pilot area."""
    output = Path(output_path)
    temporary = output.with_suffix(".tmp.parquet")
    temporary.unlink(missing_ok=True)
    if clip:
        if area is None:
            raise ValueError("an area is required when clipping OSM jobs")
        connection.execute(
            "CREATE OR REPLACE TEMP TABLE _osm_jobs_area AS "
            "SELECT ST_GeomFromWKB(?) AS geom",
            [area.geometry_wkb],
        )

    extract.assemble_features(
        connection, candidate_path,
        _feature_tag_filter("w.tags"), _node_tag_filter("n.tags"),
    )

    public_amenities = _sql_values(_PUBLIC_AMENITIES)
    agricultural_landuses = _sql_values(_AGRICULTURAL_LANDUSES)
    farm_buildings = _sql_values(_FARM_BUILDINGS)
    if clip:
        connection.execute("""
            CREATE OR REPLACE TEMP TABLE _osm_jobs_clipped AS
            WITH tested AS MATERIALIZED (
                SELECT f.*, a.geom AS area,
                       TRY(ST_Intersects(f.geom, a.geom)) AS intersects
                FROM osm_assembled f CROSS JOIN _osm_jobs_area a
            ), intersections AS MATERIALIZED (
                SELECT *, CASE WHEN geom IS NOT NULL AND intersects
                    THEN TRY(ST_Intersection(geom, area)) END AS first_geom
                FROM tested
            )
            SELECT *, CASE WHEN geom IS NULL THEN NULL
                WHEN intersects = false THEN NULL
                ELSE coalesce(first_geom, TRY(ST_Intersection(
                    ST_Buffer(geom, 0), area)))
                END AS clipped_geom
            FROM intersections
        """)
        connection.execute("""
            INSERT INTO _osm_failed_features
            SELECT osm_kind, osm_id FROM _osm_jobs_clipped
            WHERE geom IS NOT NULL AND intersects IS DISTINCT FROM false
              AND clipped_geom IS NULL
        """)
        geometry_source = """
            SELECT osm_kind, osm_id, tags, clipped_geom AS geom
            FROM _osm_jobs_clipped
            WHERE geom IS NULL OR clipped_geom IS NOT NULL
        """
    else:
        geometry_source = "SELECT osm_kind, osm_id, tags, geom FROM features"
    query = f"""
        WITH features AS (SELECT * FROM osm_assembled),
        clipped AS (
            {geometry_source}
        )
        SELECT {year}::INTEGER AS year,
               osm_kind, osm_id, tags,
               coalesce(
                   tags['building'] IS NOT NULL
                       AND tags['building'] <> 'no',
                   false
               ) AS is_building,
               coalesce(tags['amenity'] IN ({public_amenities}), false)
                   AS is_public_amenity,
               coalesce(tags['office'] = 'government', false)
                   AS is_public_office,
               coalesce(tags['landuse'] IN ({agricultural_landuses}), false)
                   AS is_agricultural_land,
               coalesce(tags['building'] IN ({farm_buildings}), false)
                   AS is_farm_building,
               coalesce(
                   tags['building'] = 'construction'
                       OR tags['highway'] = 'construction'
                       OR tags['landuse'] = 'construction'
                       OR tags['railway'] = 'construction',
                   false
               ) AS is_construction,
               CASE WHEN geom IS NULL THEN NULL
                    ELSE ST_GeometryType(geom)
               END AS geometry_type,
               CASE WHEN geom IS NULL THEN NULL
                    ELSE ST_AsWKB(geom)
               END AS geometry_wkb
        FROM clipped
    """
    try:
        connection.execute(
            f"COPY ({query}) TO '{_sql_path(temporary)}' "
            "(FORMAT PARQUET, COMPRESSION ZSTD)"
        )
        replace_with_retry(temporary, output)
    finally:
        temporary.unlink(missing_ok=True)


def _same_clip(
    connection: duckdb.DuckDBPyConnection, left: Path, right: Path
) -> bool:
    """Compare unordered clipped-feature multisets before replacing a checkpoint."""
    schemas = [
        connection.execute(
            "DESCRIBE SELECT * FROM read_parquet(?)", [str(path)]
        ).fetchall()
        for path in (left, right)
    ]
    if [(row[0], row[1]) for row in schemas[0]] != [
        (row[0], row[1]) for row in schemas[1]
    ]:
        return False
    result = connection.execute("""
        SELECT EXISTS (
            SELECT * FROM read_parquet(?) EXCEPT ALL
            SELECT * FROM read_parquet(?)
        ) OR EXISTS (
            SELECT * FROM read_parquet(?) EXCEPT ALL
            SELECT * FROM read_parquet(?)
        )
    """, [str(left), str(right), str(right), str(left)]).fetchone()
    return not bool(result[0])


def clip_national_jobs(
    connection: duckdb.DuckDBPyConnection,
    national_dir: Path,
    output_path: Path,
    area: AreaGeometry,
    *,
    year: int,
) -> int:
    """Write an area's OSM jobs features by clipping the national partitions.

    Same columns as ``_write_features``; geometries are re-clipped to the area.
    Relations without assembled geometry are not located and are dropped.
    """
    started = time.monotonic()
    files = national.area_partition_glob(
        connection, national_dir, f"osm_jobs_{year}", area.geometry_wkb
    )
    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_suffix(".tmp.parquet")
    listing = ", ".join(f"'{path}'" for path in files)
    connection.execute(
        "CREATE OR REPLACE TEMP TABLE _osm_jobs_area AS "
        "SELECT ST_GeomFromWKB(?) AS geom",
        [area.geometry_wkb],
    )
    query = f"""
        WITH clipped AS (
            SELECT n.* EXCLUDE (geometry_wkb, geometry_type, dept),
                   ST_Intersection(ST_GeomFromWKB(n.geometry_wkb), a.geom) AS geom
            FROM read_parquet([{listing}]) n CROSS JOIN _osm_jobs_area a
            WHERE n.geometry_wkb IS NOT NULL
              AND ST_Intersects(ST_GeomFromWKB(n.geometry_wkb), a.geom)
        )
        SELECT * EXCLUDE (geom), ST_GeometryType(geom) AS geometry_type,
               ST_AsWKB(geom) AS geometry_wkb
        FROM clipped
    """
    signature = hashlib.sha256(json.dumps({
        "year": year,
        "area": hashlib.sha256(area.geometry_wkb).hexdigest(),
        "inputs": [_file_signature(path) for path in files],
        "query": query,
        "duckdb": duckdb.__version__,
    }, sort_keys=True).encode("utf-8")).hexdigest()
    marker = output.with_suffix(".clip.json")
    if marker.is_file() and output.is_file():
        metadata = json.loads(marker.read_text(encoding="utf-8"))
        count = metadata.get("feature_count")
        if (
            metadata.get("signature") == signature
            and metadata.get("output") == _file_signature(output)
            and isinstance(count, int)
            and count >= 0
        ):
            logger.warning(
                "Reused verified national OSM clip in %.2f seconds",
                time.monotonic() - started,
            )
            return count
    try:
        connection.execute(
            f"COPY ({query}) TO '{_sql_path(temporary)}' "
            "(FORMAT PARQUET, COMPRESSION ZSTD)"
        )
        logger.warning(
            "Clipped national OSM jobs partitions in %.2f seconds",
            time.monotonic() - started,
        )
        started = time.monotonic()
        if output.is_file() and _same_clip(connection, output, temporary):
            logger.info("reusing unchanged national jobs clip %s", output)
        else:
            replace_with_retry(temporary, output)
        logger.warning(
            "Compared and published OSM jobs clip in %.2f seconds",
            time.monotonic() - started,
        )
    finally:
        temporary.unlink(missing_ok=True)
    count = _feature_counts(connection, output)[0]
    temporary_marker = marker.with_suffix(".tmp.json")
    try:
        temporary_marker.write_text(json.dumps({
            "signature": signature,
            "output": _file_signature(output),
            "feature_count": count,
        }, indent=2) + "\n", encoding="utf-8")
        replace_with_retry(temporary_marker, marker)
    finally:
        temporary_marker.unlink(missing_ok=True)
    return count


def run_national(
    root: Path, year: int, pbf_override: Path | None, output_dir: Path | None,
    *, resume_candidates: bool = False,
    benchmark_departments: tuple[str, str] | None = None,
) -> int:
    """Scan the France PBF of one snapshot once and partition it by département."""
    sources = load_manifest(root / "config" / "sources.yaml")
    pilot = load_pilot_config(root / "config" / "pilot.yaml")
    pbf = pbf_override or _source_path(sources, _source_for_year(sources, year).id)
    contours_path = _source_path(sources, _latest_contours_source(sources).id)
    national_dir = output_dir or root / pilot.paths["interim"] / "landgrid" / "national"
    production_dir = (root / pilot.paths["interim"] / "landgrid" / "national").resolve()
    if benchmark_departments and (
        len(set(benchmark_departments)) != 2
        or not set(benchmark_departments) <= set(metropolitan_departments())
    ):
        raise ValueError("benchmark requires two distinct metropolitan departments")
    if benchmark_departments and national_dir.resolve().is_relative_to(production_dir):
        raise ValueError("benchmark output directory must be outside national outputs")
    task = f"national_osm_jobs_{year}"
    if benchmark_departments:
        task += f"_benchmark_d{benchmark_departments[0]}_d{benchmark_departments[1]}"
    _configure_logging(root / "logs" / f"{date.today().isoformat()}_{task}.log")
    connection = open_connection()
    try:
        settings = national.configure_spill_limit(connection, root)
        started = time.perf_counter()
        national.write_departments(connection, contours_path, national_dir)
        area_wkb = (
            national.benchmark_area_wkb(
                connection, national_dir / national.DEPARTMENTS_FILE,
                benchmark_departments,
            )
            if benchmark_departments
            else national.national_area_wkb(connection, national_dir, pilot.halo_km)
        )
        area = AreaGeometry(area_wkb, 0)
        checkpoint = national_dir / f"osm_jobs_{year}_checkpoint"
        checkpoint.mkdir(parents=True, exist_ok=True)
        candidate = checkpoint / "candidates.parquet"
        marker = checkpoint / "candidates.json"
        signature = _run_signature(pbf, area, year)
        reused = _candidate_stage_is_valid(connection, candidate, marker, signature)
        if not reused:
            if candidate.exists() or marker.exists():
                old = json.loads(marker.read_text("utf-8")) if marker.is_file() else {}
                old_signature = old.get("signature")
                if not (
                    resume_candidates and isinstance(old_signature, str)
                    and _candidate_stage_is_valid(
                        connection, candidate, marker, old_signature
                    )
                ):
                    raise ValueError(
                        f"unverified OSM candidate checkpoint: {candidate}"
                    )
                logger.warning(
                    "using requested candidates with a different signature: %s",
                    candidate,
                )
                reused = True
            else:
                connection.execute(
                    "CREATE OR REPLACE TEMP TABLE _osm_jobs_area AS "
                    "SELECT ST_GeomFromWKB(?) AS geom", [area.geometry_wkb]
                )
                _write_candidate_stage(
                    connection, pbf, checkpoint, candidate, signature
                )
                _write_json(marker, {
                    "signature": signature, "columns": sorted(_CANDIDATE_COLUMNS),
                })
        output = national_dir / f"osm_jobs_{year}"
        assembly_counts = national.assemble_partitioned(
            connection, candidate, national_dir, checkpoint, output.name,
            "jobs", year, _feature_tag_filter("w.tags"),
            _node_tag_filter("n.tags"), "true",
            cells_per_degree=settings.grid_cells_per_degree,
            hash_buckets=settings.hash_buckets,
            resume_legacy_jobs=resume_candidates,
        )
        counts = _feature_counts(connection, output / "*" / "*.parquet")
        elapsed = time.perf_counter() - started
        summary = ExtractionSummary(
            year, str(pbf), str(output), str(checkpoint), elapsed, pbf.stat().st_size,
            area.epci_count, *counts, candidate_stage_reused=reused,
        )
        summary_path = root / "logs" / f"{date.today().isoformat()}_{task}_summary.md"
        _write_summary(summary, summary_path)
        with summary_path.open("a", encoding="utf-8") as stream:
            peak = national._peak_memory_bytes() / 1e9
            stream.write(f"- Peak memory: {peak:.2f} GB\n")
            stream.write(
                f"- Skipped invalid geometries: "
                f"{assembly_counts.get('skipped_geometry', 0)}\n"
            )
            for batch_marker in sorted((checkpoint / "assembly").glob("batch_*.json")):
                batch_state = json.loads(batch_marker.read_text(encoding="utf-8"))
                skipped = batch_state["counts"].get("skipped_geometry", 0)
                stream.write(f"- {batch_marker.stem}: skipped geometry {skipped}\n")
            if benchmark_departments:
                node_count, way_count, relation_count = national.candidate_counts(
                    connection, candidate
                )
                stream.write(
                    f"- Bounding-box departments: {', '.join(benchmark_departments)}\n"
                    f"- Candidate nodes / ways / relations: "
                    f"{node_count} / {way_count} / {relation_count}\n"
                )
        logger.info("national jobs pass %s: %d features in %.0f s",
                    year, summary.feature_count, elapsed)
    finally:
        connection.close()
    return 0


def _file_signature(path: str | Path) -> dict[str, int | str]:
    candidate = Path(path)
    stat = candidate.stat()
    return {
        "path": str(candidate.resolve()),
        "size": stat.st_size,
        "mtime_ns": stat.st_mtime_ns,
    }


def _run_signature(
    pbf_path: str | Path, area: AreaGeometry, year: int
) -> str:
    payload = {
        "version": _EXTRACTION_VERSION,
        "year": year,
        "pbf": _file_signature(pbf_path),
        "area_wkb": hashlib.sha256(area.geometry_wkb).hexdigest(),
    }
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True).encode("utf-8")
    ).hexdigest()


def _candidate_stage_is_valid(
    connection: duckdb.DuckDBPyConnection,
    stage: Path,
    marker: Path,
    signature: str,
) -> bool:
    if not stage.is_file() or not marker.is_file():
        return False
    metadata = json.loads(marker.read_text(encoding="utf-8"))
    if metadata.get("signature") != signature:
        return False
    columns = {
        row[0]
        for row in connection.execute(
            f"DESCRIBE SELECT * FROM read_parquet('{_sql_path(stage)}')"
        ).fetchall()
    }
    return _CANDIDATE_COLUMNS <= columns


def _output_is_valid(marker: Path, signature: str, output: Path) -> bool:
    if not output.is_file() or not marker.is_file():
        return False
    metadata = json.loads(marker.read_text(encoding="utf-8"))
    return metadata.get("signature") == signature


def _feature_counts(
    connection: duckdb.DuckDBPyConnection, output: Path
) -> tuple[int, int, int, int, int, int]:
    row = connection.execute(
        f"""
        SELECT count(*),
               count(*) FILTER (WHERE is_building),
               count(*) FILTER (
                   WHERE is_public_amenity OR is_public_office
               ),
               count(*) FILTER (
                   WHERE is_agricultural_land OR is_farm_building
               ),
               count(*) FILTER (WHERE is_construction),
               count(*) FILTER (
                   WHERE osm_kind = 'relation' AND geometry_wkb IS NULL
               )
        FROM read_parquet('{_sql_path(output)}')
        """
    ).fetchone()
    return tuple(int(value) for value in row)


def extract_osm_pbf(
    connection: duckdb.DuckDBPyConnection,
    pbf_path: str | Path,
    checkpoint_directory: str | Path,
    output_path: str | Path,
    area: AreaGeometry,
    *,
    year: int,
) -> ExtractionSummary:
    """Extract and assemble one snapshot in three filtered ST_ReadOSM passes.

    Section 7.2. Every pass filters to the pilot bbox or to small id sets while
    streaming, so no France-wide join or materialization is needed.
    """
    started = time.perf_counter()
    pbf = Path(pbf_path)
    if not pbf.is_file():
        raise FileNotFoundError(pbf)
    output = Path(output_path)
    checkpoint = Path(checkpoint_directory)
    checkpoint.mkdir(parents=True, exist_ok=True)
    output.parent.mkdir(parents=True, exist_ok=True)
    connection.execute("LOAD spatial")
    temporary_directory = checkpoint / "_duckdb_temp"
    temporary_directory.mkdir(parents=True, exist_ok=True)
    if not has_resource_environment():
        connection.execute(
            f"SET temp_directory = '{_sql_path(temporary_directory)}'"
        )
    connection.execute("SET preserve_insertion_order = false")
    connection.execute(
        "CREATE OR REPLACE TEMP TABLE _osm_jobs_area AS "
        "SELECT ST_GeomFromWKB(?) AS geom",
        [area.geometry_wkb],
    )

    signature = _run_signature(pbf, area, year)
    output_marker = checkpoint / "output.json"
    if _output_is_valid(output_marker, signature, output):
        counts = _feature_counts(connection, output)
        logger.info("reusing completed OSM jobs output %s", output)
        return ExtractionSummary(
            year,
            str(pbf),
            str(output),
            str(checkpoint),
            time.perf_counter() - started,
            pbf.stat().st_size,
            area.epci_count,
            *counts,
            candidate_stage_reused=True,
        )

    candidate_stage = checkpoint / "candidates.parquet"
    candidate_marker = checkpoint / "candidates.json"
    candidate_reused = _candidate_stage_is_valid(
        connection, candidate_stage, candidate_marker, signature
    )
    if not candidate_reused:
        candidate_stage.unlink(missing_ok=True)
        candidate_marker.unlink(missing_ok=True)
        logger.info("scanning %s in three filtered ST_ReadOSM passes", pbf)
        _write_candidate_stage(
            connection, pbf, checkpoint, candidate_stage, signature
        )
        _write_json(
            candidate_marker,
            {"signature": signature, "columns": sorted(_CANDIDATE_COLUMNS)},
        )
    else:
        logger.info("reusing OSM jobs candidate checkpoint %s", candidate_stage)

    logger.info("assembling clipped feature geometries for %s", year)
    _write_features(connection, candidate_stage, output, area, year=year)
    counts = _feature_counts(connection, output)
    _write_json(
        output_marker,
        {
            "signature": signature,
            "feature_count": counts[0],
            "building_count": counts[1],
            "public_site_count": counts[2],
            "agricultural_count": counts[3],
            "construction_count": counts[4],
            "unassembled_relation_count": counts[5],
        },
    )
    return ExtractionSummary(
        year,
        str(pbf),
        str(output),
        str(checkpoint),
        time.perf_counter() - started,
        pbf.stat().st_size,
        area.epci_count,
        *counts,
        candidate_stage_reused=candidate_reused,
    )


def _source_path(sources: list[SourceFile], source_id: str) -> Path:
    for source in sources:
        if source.id == source_id:
            path = Path(source.local_path)
            if not path.is_file():
                raise FileNotFoundError(path)
            return path
    raise KeyError(f"source id {source_id!r} is not in the manifest")


def _source_for_year(sources: list[SourceFile], year: int) -> SourceFile:
    """Select the national OSM manifest entry for a snapshot year."""
    source_id = f"osm-{year}"
    matches = [
        source
        for source in sources
        if source.id == source_id
        and source.source == "osm"
        and source.vintage[:4] == str(year)
    ]
    if len(matches) != 1:
        raise ValueError(
            f"expected one national OSM source {source_id!r} with vintage "
            f"{year}, found {len(matches)}"
        )
    return matches[0]


def _latest_contours_source(sources: list[SourceFile]) -> SourceFile:
    contours = [source for source in sources if source.source == "contours"]
    if not contours:
        raise ValueError("the acquisition manifest has no commune contours")
    return max(contours, key=lambda source: source.vintage)


def _configure_logging(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        handlers=[
            logging.StreamHandler(),
            logging.FileHandler(path, encoding="utf-8"),
        ],
    )


def _write_summary(summary: ExtractionSummary, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        f"""# OSM jobs extraction {summary.year}

- Input: `{summary.input_path}` ({summary.input_bytes:,} bytes)
- Pilot EPCIs: {summary.epci_count}
- Output: `{summary.output_path}`
- Checkpoint: `{summary.checkpoint_directory}`
- Elapsed: {summary.elapsed_seconds:.1f} seconds
- Features: {summary.feature_count:,}
- Building-tagged features: {summary.building_count:,}
- Public-site features: {summary.public_site_count:,}
- Agricultural features: {summary.agricultural_count:,}
- Construction features: {summary.construction_count:,}
- Multipolygon relations without assembled
  geometry: {summary.unassembled_relation_count:,}
- Candidate checkpoint reused: {summary.candidate_stage_reused}
""",
        encoding="utf-8",
    )


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="landgrid.jobs.osm_public")
    parser.add_argument("--year", type=int, required=True)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--pilot-config", type=Path, required=True)
    parser.add_argument(
        "--national-dir", type=Path,
        help="clip this national partitioned pass instead of scanning the PBF",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """Run one dated public/agricultural/construction feature extraction."""
    args = _parser().parse_args(argv)
    task = f"osm_jobs_{args.year}"
    log_path = Path("logs") / f"{date.today().isoformat()}_{task}.log"
    summary_path = Path("logs") / f"{date.today().isoformat()}_{task}_summary.md"
    _configure_logging(log_path)

    sources = load_manifest(args.manifest)
    pilot = load_pilot_config(args.pilot_config)
    pbf_source = _source_for_year(sources, args.year)
    contours_source = _latest_contours_source(sources)
    pbf_path = (
        None if args.national_dir else _source_path(sources, pbf_source.id)
    )
    contours_path = _source_path(sources, contours_source.id)
    output = (
        Path(pilot.paths["interim"])
        / "landgrid"
        / f"osm_jobs_{args.year}.parquet"
    )
    checkpoint = output.parent / f"osm_jobs_{args.year}_checkpoint"
    connection = open_connection()
    try:
        area = build_pilot_area(
            connection,
            contours_path,
            department=pilot.department,
            halo_km=pilot.halo_km,
        )
        if args.national_dir:
            count = clip_national_jobs(
                connection, args.national_dir, output, area, year=args.year
            )
            logger.info("clipped %s national features to %s", count, output)
            return 0
        summary = extract_osm_pbf(
            connection,
            pbf_path,
            checkpoint,
            output,
            area,
            year=args.year,
        )
        _write_summary(summary, summary_path)
        logger.info(
            "wrote %s features for %s in %.1f seconds; summary: %s",
            summary.feature_count,
            args.year,
            summary.elapsed_seconds,
            summary_path,
        )
    finally:
        connection.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
