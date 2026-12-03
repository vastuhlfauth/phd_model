"""Extract OSM jobs features for the Gironde pilot (section 7.2)."""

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
from common.config import load_pilot_config
from common.duckdb_io import open_connection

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
    contours = _sql_path(contours_path)
    row = connection.execute(
        f"""
        WITH communes AS MATERIALIZED (
            SELECT departement, epci, ST_MakeValid(geom) AS geom
            FROM ST_Read('{contours}')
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
    return AreaGeometry(bytes(row[0]), int(row[1]))


BBox = tuple[float, float, float, float]


def _area_bbox(
    connection: duckdb.DuckDBPyConnection, margin_degrees: float = 0.01
) -> BBox:
    """Return the pilot area's WGS84 envelope (west, south, east, north)."""
    row = connection.execute(
        """
        SELECT ST_XMin(bbox), ST_YMin(bbox), ST_XMax(bbox), ST_YMax(bbox)
        FROM (
            SELECT ST_Envelope(ST_Transform(
                geom, 'EPSG:3035', 'EPSG:4326', true
            )) AS bbox
            FROM _osm_jobs_area
        )
        """
    ).fetchone()
    west, south, east, north = (float(value) for value in row)
    return (
        west - margin_degrees,
        south - margin_degrees,
        east + margin_degrees,
        north + margin_degrees,
    )


def _bbox_filter(bbox: BBox, lon: str = "lon", lat: str = "lat") -> str:
    west, south, east, north = bbox
    return (
        f"({lon} BETWEEN {west!r} AND {east!r} "
        f"AND {lat} BETWEEN {south!r} AND {north!r})"
    )


def _seed_pass_query(pbf_path: str | Path, bbox: BBox) -> str:
    """Pass 1: target multipolygon relations and the ids of nodes in the bbox.

    A streaming filter with no joins, so memory stays flat on France-scale input.
    """
    pbf = _sql_path(pbf_path)
    return f"""
        SELECT kind::VARCHAR AS kind, id,
               CASE WHEN kind = 'relation' THEN tags END AS tags,
               CASE WHEN kind = 'relation' THEN refs END AS refs,
               CASE WHEN kind = 'relation'
                    THEN ref_types::VARCHAR[] END AS ref_types,
               CASE WHEN kind = 'relation' THEN ref_roles END AS ref_roles
        FROM ST_ReadOSM('{pbf}')
        WHERE (kind = 'node' AND {_bbox_filter(bbox)})
           OR (kind = 'relation'
               AND tags['type'] = 'multipolygon'
               AND {_feature_tag_filter('tags')})
    """


def _way_pass_query(pbf_path: str | Path, seed_path: str | Path) -> str:
    """Pass 2: target ways plus member ways of the pass-1 relations.

    Only the small relation-member id set is hashed; the PBF is streamed.
    """
    pbf = _sql_path(pbf_path)
    seed = _sql_path(seed_path)
    feature_filter = _feature_tag_filter("tags")
    return f"""
        WITH member_ways AS (
            SELECT DISTINCT member_id AS id
            FROM (
                SELECT unnest(refs) AS member_id,
                       unnest(ref_types) AS member_type
                FROM read_parquet('{seed}')
                WHERE kind = 'relation'
            )
            WHERE member_type = 'way'
        )
        SELECT id,
               CASE WHEN {feature_filter} THEN tags
                    ELSE map()::MAP(VARCHAR, VARCHAR)
               END AS tags,
               refs,
               coalesce({feature_filter}, false) AS is_feature
        FROM ST_ReadOSM('{pbf}')
        WHERE kind = 'way'
          AND ({feature_filter} OR id IN (SELECT id FROM member_ways))
    """


def _selection_query(seed_path: str | Path, ways_path: str | Path) -> str:
    """Pick candidate ways and relations from the staged passes (no PBF scan).

    A target way is a candidate when one of its nodes lies in the area bbox; a
    relation is a candidate when one of its member ways does, and then all its
    member ways are kept so the multipolygon can be assembled.
    """
    seed = _sql_path(seed_path)
    ways = _sql_path(ways_path)
    return f"""
        WITH bbox_nodes AS (
            SELECT id FROM read_parquet('{seed}') WHERE kind = 'node'
        ),
        hit_ways AS (
            SELECT DISTINCT w.id
            FROM read_parquet('{ways}') w
            CROSS JOIN UNNEST(w.refs) AS reference(node_id)
            WHERE reference.node_id IN (SELECT id FROM bbox_nodes)
        ),
        relation_members AS (
            SELECT relation_id, member_id
            FROM (
                SELECT id AS relation_id,
                       unnest(refs) AS member_id,
                       unnest(ref_types) AS member_type
                FROM read_parquet('{seed}')
                WHERE kind = 'relation'
            )
            WHERE member_type = 'way'
        ),
        candidate_relations AS (
            SELECT DISTINCT m.relation_id AS id
            FROM relation_members m
            JOIN hit_ways h ON h.id = m.member_id
        ),
        candidate_ways AS (
            SELECT w.id
            FROM read_parquet('{ways}') w
            JOIN hit_ways h ON h.id = w.id
            WHERE w.is_feature
            UNION
            SELECT m.member_id
            FROM relation_members m
            JOIN candidate_relations r ON r.id = m.relation_id
        )
        SELECT 'way' AS kind, id FROM candidate_ways
        UNION ALL
        SELECT 'relation' AS kind, id FROM candidate_relations
    """


def _node_pass_query(
    pbf_path: str | Path,
    ways_path: str | Path,
    selection_path: str | Path,
    bbox: BBox,
) -> str:
    """Pass 3: every node of a candidate way, plus target nodes in the bbox."""
    pbf = _sql_path(pbf_path)
    ways = _sql_path(ways_path)
    selection = _sql_path(selection_path)
    node_filter = _node_tag_filter("tags")
    return f"""
        WITH needed AS (
            SELECT DISTINCT reference.node_id AS id
            FROM read_parquet('{ways}') w
            CROSS JOIN UNNEST(w.refs) AS reference(node_id)
            WHERE w.id IN (
                SELECT id FROM read_parquet('{selection}') WHERE kind = 'way'
            )
        )
        SELECT id, tags, lat, lon, is_member
        FROM (
            SELECT id, lat, lon,
                   CASE WHEN {node_filter} THEN tags
                        ELSE map()::MAP(VARCHAR, VARCHAR)
                   END AS tags,
                   id IN (SELECT id FROM needed) AS is_member,
                   {_bbox_filter(bbox)} AND coalesce({node_filter}, false)
                       AS is_target_in_bbox
            FROM ST_ReadOSM('{pbf}')
            WHERE kind = 'node'
        )
        WHERE is_member OR is_target_in_bbox
    """


def _candidate_assembly_query(
    seed_path: str | Path,
    ways_path: str | Path,
    selection_path: str | Path,
    nodes_path: str | Path,
) -> str:
    """Combine the staged passes into the candidate checkpoint schema."""
    seed = _sql_path(seed_path)
    ways = _sql_path(ways_path)
    selection = _sql_path(selection_path)
    nodes = _sql_path(nodes_path)
    return f"""
        SELECT 'node' AS kind, n.id, n.tags,
               NULL::BIGINT[] AS refs, n.lat, n.lon,
               NULL::VARCHAR[] AS ref_types, NULL::VARCHAR[] AS ref_roles
        FROM read_parquet('{nodes}') n
        CROSS JOIN _osm_jobs_area a
        WHERE n.is_member
           OR ST_Covers(
               a.geom,
               ST_Transform(
                   ST_Point(n.lon, n.lat), 'EPSG:4326', 'EPSG:3035', true
               )
           )
        UNION ALL
        SELECT 'way' AS kind, w.id, w.tags, w.refs,
               NULL::DOUBLE AS lat, NULL::DOUBLE AS lon,
               NULL::VARCHAR[] AS ref_types, NULL::VARCHAR[] AS ref_roles
        FROM read_parquet('{ways}') w
        WHERE w.id IN (
            SELECT id FROM read_parquet('{selection}') WHERE kind = 'way'
        )
        UNION ALL
        SELECT 'relation' AS kind, r.id, r.tags, r.refs,
               NULL::DOUBLE AS lat, NULL::DOUBLE AS lon,
               r.ref_types, r.ref_roles
        FROM read_parquet('{seed}') r
        WHERE r.kind = 'relation'
          AND r.id IN (
              SELECT id FROM read_parquet('{selection}')
              WHERE kind = 'relation'
          )
    """


def _run_stage(
    connection: duckdb.DuckDBPyConnection,
    checkpoint: Path,
    name: str,
    signature: str,
    query: str,
) -> Path:
    """Write one Parquet stage, or reuse it if its marker matches the run."""
    path = checkpoint / f"{name}.parquet"
    marker = checkpoint / f"{name}.json"
    if path.is_file() and marker.is_file():
        metadata = json.loads(marker.read_text(encoding="utf-8"))
        if metadata.get("signature") == signature:
            logger.info("reusing stage %s", path)
            return path
    path.unlink(missing_ok=True)
    marker.unlink(missing_ok=True)
    started = time.perf_counter()
    logger.info("writing stage %s", path)
    _write_parquet_stage(connection, query, path)
    _write_json(marker, {"signature": signature})
    logger.info(
        "stage %s done in %.1f seconds", name, time.perf_counter() - started
    )
    return path


def _write_candidate_stage(
    connection: duckdb.DuckDBPyConnection,
    pbf: Path,
    checkpoint: Path,
    candidate_stage: Path,
    signature: str,
) -> None:
    """Three filtered ST_ReadOSM passes, each a stream with small hash sides."""
    bbox = _area_bbox(connection)
    logger.info("pilot bbox (lon/lat): %s", bbox)
    seed = _run_stage(
        connection, checkpoint, "pass1_seed", signature,
        _seed_pass_query(pbf, bbox),
    )
    ways = _run_stage(
        connection, checkpoint, "pass2_ways", signature,
        _way_pass_query(pbf, seed),
    )
    selection = _run_stage(
        connection, checkpoint, "selection", signature,
        _selection_query(seed, ways),
    )
    nodes = _run_stage(
        connection, checkpoint, "pass3_nodes", signature,
        _node_pass_query(pbf, ways, selection, bbox),
    )
    _write_parquet_stage(
        connection,
        _candidate_assembly_query(seed, ways, selection, nodes),
        candidate_stage,
    )
    for name in ("pass1_seed", "pass2_ways", "selection", "pass3_nodes"):
        (checkpoint / f"{name}.parquet").unlink(missing_ok=True)
        (checkpoint / f"{name}.json").unlink(missing_ok=True)


def _write_features(
    connection: duckdb.DuckDBPyConnection,
    candidate_path: str | Path,
    output_path: str | Path,
    area: AreaGeometry,
    *,
    year: int,
) -> None:
    """Assemble EPSG:3035 ways and multipolygons, then clip to the pilot area."""
    candidate = _sql_path(candidate_path)
    output = Path(output_path)
    temporary = output.with_suffix(".tmp.parquet")
    temporary.unlink(missing_ok=True)
    connection.execute(
        "CREATE OR REPLACE TEMP TABLE _osm_jobs_area AS "
        "SELECT ST_GeomFromWKB(?) AS geom",
        [area.geometry_wkb],
    )

    missing_nodes = int(
        connection.execute(
            f"""
            SELECT count(*)
            FROM read_parquet('{candidate}') w
            CROSS JOIN UNNEST(w.refs) AS reference(node_id)
            LEFT JOIN read_parquet('{candidate}') n
              ON n.kind = 'node' AND n.id = reference.node_id
            WHERE w.kind = 'way' AND n.id IS NULL
            """
        ).fetchone()[0]
    )
    if missing_nodes:
        raise ValueError(
            f"candidate checkpoint is missing {missing_nodes} way-node references"
        )

    connection.execute(
        f"""
        CREATE OR REPLACE TEMP TABLE _osm_jobs_way_lines AS
        SELECT w.id, w.tags, w.refs,
               ST_MakeLine(list(
                   ST_Transform(
                       ST_Point(n.lon, n.lat),
                       'EPSG:4326', 'EPSG:3035', true
                   )
                   ORDER BY reference.ordinal
               )) AS geom
        FROM read_parquet('{candidate}') w
        CROSS JOIN UNNEST(w.refs) WITH ORDINALITY
            AS reference(node_id, ordinal)
        JOIN read_parquet('{candidate}') n
          ON n.kind = 'node' AND n.id = reference.node_id
        WHERE w.kind = 'way'
        GROUP BY w.id, w.tags, w.refs
        """
    )

    feature_filter = _feature_tag_filter("w.tags")
    node_filter = _node_tag_filter("n.tags")
    public_amenities = _sql_values(_PUBLIC_AMENITIES)
    agricultural_landuses = _sql_values(_AGRICULTURAL_LANDUSES)
    farm_buildings = _sql_values(_FARM_BUILDINGS)
    query = f"""
        WITH relation_members AS (
            SELECT r.id AS relation_id,
                   member.ordinal AS sequence,
                   list_extract(r.refs, member.ordinal) AS member_id,
                   list_extract(r.ref_types, member.ordinal) AS member_type
            FROM read_parquet('{candidate}') r
            CROSS JOIN UNNEST(generate_series(1, len(r.refs)))
                AS member(ordinal)
            WHERE r.kind = 'relation'
        ),
        relation_areas AS (
            SELECT r.id,
                   r.tags,
                   CASE WHEN count(w.id) = 0 THEN NULL
                        ELSE ST_MakeValid(ST_BuildArea(ST_Collect(list(
                            w.geom ORDER BY m.sequence
                        ) FILTER (WHERE w.id IS NOT NULL))))
                   END AS geom
            FROM read_parquet('{candidate}') r
            LEFT JOIN relation_members m
              ON m.relation_id = r.id AND m.member_type = 'way'
            LEFT JOIN _osm_jobs_way_lines w ON w.id = m.member_id
            WHERE r.kind = 'relation'
            GROUP BY r.id, r.tags
        ),
        features AS (
            SELECT 'node' AS osm_kind, n.id AS osm_id, n.tags,
                   ST_Transform(
                       ST_Point(n.lon, n.lat),
                       'EPSG:4326', 'EPSG:3035', true
                   ) AS geom
            FROM read_parquet('{candidate}') n
            WHERE n.kind = 'node' AND {node_filter}
            UNION ALL
            SELECT 'way', w.id, w.tags,
                   ST_MakeValid(
                       CASE WHEN len(w.refs) >= 4
                                  AND list_extract(w.refs, 1)
                                      = list_extract(w.refs, -1)
                            THEN ST_MakePolygon(w.geom)
                            ELSE w.geom
                       END
                   )
            FROM _osm_jobs_way_lines w
            WHERE {feature_filter}
            UNION ALL
            SELECT 'relation', r.id, r.tags, a.geom
            FROM read_parquet('{candidate}') r
            JOIN relation_areas a ON a.id = r.id
            WHERE r.kind = 'relation'
        ),
        clipped AS (
            SELECT f.osm_kind, f.osm_id, f.tags,
                   CASE WHEN f.geom IS NULL THEN NULL
                        ELSE ST_Intersection(f.geom, a.geom)
                   END AS geom
            FROM features f
            CROSS JOIN _osm_jobs_area a
            WHERE f.geom IS NULL OR ST_Intersects(f.geom, a.geom)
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
        temporary.replace(output)
    finally:
        temporary.unlink(missing_ok=True)


def _write_parquet_stage(
    connection: duckdb.DuckDBPyConnection,
    query: str,
    path: Path,
) -> None:
    temporary = path.with_suffix(".tmp.parquet")
    temporary.unlink(missing_ok=True)
    try:
        connection.execute(
            f"COPY ({query}) TO '{_sql_path(temporary)}' "
            "(FORMAT PARQUET, COMPRESSION ZSTD)"
        )
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def _write_json(path: Path, payload: dict[str, object]) -> None:
    temporary = path.with_suffix(".tmp.json")
    temporary.write_text(
        json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8"
    )
    temporary.replace(path)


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
    pbf_path = _source_path(sources, pbf_source.id)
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
