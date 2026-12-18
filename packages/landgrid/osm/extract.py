"""Shared OSM extraction and polygon assembly for landgrid.

Candidate selection requires a way vertex in the area bounding box; polygons
crossing that box without a vertex inside can be missed.
"""

import json
import logging
import time
from pathlib import Path

import duckdb
from common.fileio import replace_with_retry


def assemble_features(
    connection: duckdb.DuckDBPyConnection,
    candidate_path: str | Path,
    feature_filter: str,
    node_filter: str,
    *,
    node_relations: bool = False,
) -> None:
    """Assemble candidate OSM ways and relations in EPSG:3035 (section 7)."""
    candidate = _sql_path(candidate_path)
    missing = connection.execute(
        f"""
        SELECT count(*) FROM read_parquet('{candidate}') w
        CROSS JOIN UNNEST(w.refs) AS reference(node_id)
        LEFT JOIN read_parquet('{candidate}') n
          ON n.kind = 'node' AND n.id = reference.node_id
        WHERE w.kind = 'way' AND n.id IS NULL
        """
    ).fetchone()[0]
    if missing:
        raise ValueError(
            f"candidate checkpoint is missing {missing} way-node references"
        )
    relation_lines = (
        "ST_Collect(list(w.geom ORDER BY m.sequence) "
        "FILTER (WHERE w.id IS NOT NULL))"
    )
    first_lines = "ST_Node(lines)" if node_relations else "lines"
    connection.execute(
        f"""
        CREATE OR REPLACE TEMP TABLE _osm_jobs_way_lines AS
        SELECT w.id, w.tags, w.refs,
               ST_MakeLine(list(ST_Transform(ST_Point(n.lon, n.lat),
                   'EPSG:4326', 'EPSG:3035', true)
                   ORDER BY reference.ordinal)) AS geom
        FROM read_parquet('{candidate}') w
        CROSS JOIN UNNEST(w.refs) WITH ORDINALITY AS reference(node_id, ordinal)
        JOIN read_parquet('{candidate}') n
          ON n.kind = 'node' AND n.id = reference.node_id
        WHERE w.kind = 'way'
        GROUP BY w.id, w.tags, w.refs
        """
    )
    connection.execute(
        f"""
        CREATE OR REPLACE TEMP TABLE _osm_prepared AS
        WITH relation_members AS (
            SELECT r.id AS relation_id, member.ordinal AS sequence,
                   list_extract(r.refs, member.ordinal) AS member_id,
                   list_extract(r.ref_types, member.ordinal) AS member_type
            FROM read_parquet('{candidate}') r
            CROSS JOIN UNNEST(generate_series(1, len(r.refs))) AS member(ordinal)
            WHERE r.kind = 'relation'
        ),
        relation_lines AS (
            SELECT r.id, r.tags,
                   count(w.id) AS members,
                   {relation_lines} AS lines
            FROM read_parquet('{candidate}') r
            LEFT JOIN relation_members m
              ON m.relation_id = r.id AND m.member_type = 'way'
            LEFT JOIN _osm_jobs_way_lines w ON w.id = m.member_id
            WHERE r.kind = 'relation'
            GROUP BY r.id, r.tags
        ), relation_first AS MATERIALIZED (
            SELECT *, TRY(ST_MakeValid(ST_BuildArea({first_lines}))) AS first_geom
            FROM relation_lines
        ), relation_areas AS MATERIALIZED (
            SELECT *, CASE WHEN members = 0 THEN NULL
                WHEN first_geom IS NOT NULL AND NOT ST_IsEmpty(first_geom)
                    THEN first_geom
                ELSE TRY(ST_MakeValid(ST_Buffer(
                    ST_BuildArea(ST_Node(lines)), 0)))
            END AS geom FROM relation_first
        ), way_shapes AS MATERIALIZED (
            SELECT *, TRY(CASE WHEN len(refs) >= 4
                   AND list_extract(refs, 1) = list_extract(refs, -1)
                   THEN ST_MakePolygon(geom) ELSE geom END) AS shape
            FROM _osm_jobs_way_lines w WHERE {feature_filter}
        ), way_first AS MATERIALIZED (
            SELECT *, TRY(ST_MakeValid(shape)) AS first_geom FROM way_shapes
        )
        SELECT 'node' AS osm_kind, n.id AS osm_id, n.tags,
               ST_Transform(ST_Point(n.lon, n.lat),
                   'EPSG:4326', 'EPSG:3035', true) AS geom,
               false AS failed
        FROM read_parquet('{candidate}') n
        WHERE n.kind = 'node' AND {node_filter}
        UNION ALL
        SELECT 'way', w.id, w.tags,
               coalesce(first_geom, TRY(ST_MakeValid(ST_Buffer(shape, 0)))),
               first_geom IS NULL
                   AND TRY(ST_MakeValid(ST_Buffer(shape, 0))) IS NULL
        FROM way_first w
        UNION ALL
        SELECT 'relation', id, tags, geom,
               members > 0 AND (geom IS NULL OR ST_IsEmpty(geom))
        FROM relation_areas
        """
    )
    connection.execute("""
        CREATE OR REPLACE TEMP TABLE _osm_failed_features AS
        SELECT osm_kind, osm_id FROM _osm_prepared WHERE failed
    """)
    connection.execute("""
        CREATE OR REPLACE TEMP TABLE osm_assembled AS
        SELECT osm_kind, osm_id, tags, geom FROM _osm_prepared WHERE NOT failed
    """)


logger = logging.getLogger(__name__)


def _sql_path(path: str | Path) -> str:
    return str(Path(path).resolve()).replace("\\", "/").replace("'", "''")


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


def _seed_pass_query(
    pbf_path: str | Path,
    bbox: BBox,
    feature_filter: str,
    relation_types: str = "('multipolygon')",
) -> str:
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
               AND tags['type'] IN {relation_types}
               AND {feature_filter})
    """


def _way_pass_query(
    pbf_path: str | Path, seed_path: str | Path, feature_filter: str
) -> str:
    """Pass 2: target ways plus member ways of the pass-1 relations.

    Only the small relation-member id set is hashed; the PBF is streamed.
    """
    pbf = _sql_path(pbf_path)
    seed = _sql_path(seed_path)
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
    node_filter: str,
) -> str:
    """Pass 3: every node of a candidate way, plus target nodes in the bbox."""
    pbf = _sql_path(pbf_path)
    ways = _sql_path(ways_path)
    selection = _sql_path(selection_path)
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
    feature_filter: str,
    node_filter: str,
    relation_types: str = "('multipolygon')",
) -> None:
    """Three filtered ST_ReadOSM passes, each a stream with small hash sides."""
    bbox = _area_bbox(connection)
    logger.info("pilot bbox (lon/lat): %s", bbox)
    seed = _run_stage(
        connection, checkpoint, "pass1_seed", signature,
        _seed_pass_query(pbf, bbox, feature_filter, relation_types),
    )
    ways = _run_stage(
        connection, checkpoint, "pass2_ways", signature,
        _way_pass_query(pbf, seed, feature_filter),
    )
    selection = _run_stage(
        connection, checkpoint, "selection", signature,
        _selection_query(seed, ways),
    )
    nodes = _run_stage(
        connection, checkpoint, "pass3_nodes", signature,
        _node_pass_query(pbf, ways, selection, bbox, node_filter),
    )
    _write_parquet_stage(
        connection,
        _candidate_assembly_query(seed, ways, selection, nodes),
        candidate_stage,
    )
    for name in ("pass1_seed", "pass2_ways", "selection", "pass3_nodes"):
        (checkpoint / f"{name}.parquet").unlink(missing_ok=True)
        (checkpoint / f"{name}.json").unlink(missing_ok=True)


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
        replace_with_retry(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _write_json(path: Path, payload: dict[str, object]) -> None:
    temporary = path.with_suffix(".tmp.json")
    temporary.write_text(
        json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8"
    )
    replace_with_retry(temporary, path)


