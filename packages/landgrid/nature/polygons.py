"""Nature polygon handling for section 7.4."""

from __future__ import annotations

import logging
import time

import duckdb

logger = logging.getLogger(__name__)


def _sql_literal(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _tag_rule(tags_expression: str, rule: dict[str, str]) -> str:
    return " AND ".join(
        f"{tags_expression}[{_sql_literal(key)}] = {_sql_literal(value)}"
        for key, value in rule.items()
    )


def _class_expressions(
    tags_expression: str, class_tags: dict[str, list[dict[str, str]]]
) -> str:
    return ", ".join(
        "CASE WHEN ("
        + " OR ".join(f"({_tag_rule(tags_expression, rule)})" for rule in rules)
        + f") THEN {_sql_literal(class_name)} END"
        for class_name, rules in class_tags.items()
    )


def _step(
    connection: duckdb.DuckDBPyConnection,
    name: str,
    sql: str,
    parameters: list[float] | None = None,
) -> None:
    started = time.perf_counter()
    connection.execute(sql, parameters or [])
    logger.info("nature build %s: %.2f seconds", name, time.perf_counter() - started)


def build_polygons(
    connection: duckdb.DuckDBPyConnection,
    *,
    class_tags: dict[str, list[dict[str, str]]],
    park_min_area_m2: float,
    forest_min_area_m2: float,
    beach_distance_m: float,
    beach_audit_distance_m: float,
    national_coast_intersects: bool | None = None,
) -> None:
    """Build dissolved nature polygons in EPSG:3035 metres (section 7.4)."""
    if min(park_min_area_m2, forest_min_area_m2, beach_distance_m) <= 0:
        raise ValueError("nature size and distance thresholds must be positive")
    if beach_audit_distance_m < beach_distance_m:
        raise ValueError("beach audit distance must include the retention distance")

    _step(connection, "classification", f"""
        CREATE OR REPLACE TEMP TABLE nature_classified AS
        SELECT f.* EXCLUDE (geom), ST_GeometryType(f.geom)::VARCHAR AS geometry_type,
               ST_CollectionExtract(ST_MakeValid(f.geom), 3) AS geom, c.class
        FROM nature_features f
        CROSS JOIN LATERAL (
            SELECT unnest(list_filter(
                [{_class_expressions("f.tags", class_tags)}],
                x -> x IS NOT NULL
            )) AS class
        ) c
    """)
    _step(connection, "beach audit", """
        CREATE OR REPLACE TEMP TABLE nature_coast AS
        SELECT CASE WHEN ST_GeometryType(geom) IN ('POLYGON', 'MULTIPOLYGON')
                    THEN ST_Boundary(geom) ELSE geom END AS geom
        FROM nature_features
        WHERE osm_kind = 'way' AND tags['natural'] = 'coastline'
    """)
    if (
        not connection.execute("SELECT count(*) FROM nature_coast").fetchone()[0]
        and national_coast_intersects is not False
    ):
        raise ValueError("no coastline ways found in the extraction area")
    _step(connection, "beach distances", """
        CREATE OR REPLACE TEMP TABLE beach_audit AS
        WITH beaches AS (
            SELECT f.osm_kind, f.osm_id, f.tags, f.geom,
                   ST_Intersects(f.geom, d.geom) AS inside_core
            FROM nature_classified f
            CROSS JOIN pilot_halo h CROSS JOIN pilot_department d
            WHERE f.class = 'sea_beach' AND NOT ST_IsEmpty(f.geom)
              AND ST_Intersects(f.geom, h.geom)
        ), nearby AS (
            SELECT b.osm_kind, b.osm_id,
                   min(ST_Distance(b.geom, c.geom)) AS distance_m
            FROM beaches b JOIN nature_coast c
              ON ST_DWithin(b.geom, c.geom, ?)
            GROUP BY b.osm_kind, b.osm_id
        ), distant_named AS (
            SELECT b.osm_kind, b.osm_id, min(ST_Distance(b.geom, c.geom)) AS distance_m
            FROM beaches b CROSS JOIN nature_coast c
            WHERE b.inside_core AND b.tags['name'] IS NOT NULL
              AND NOT EXISTS (
                  SELECT 1 FROM nearby n
                  WHERE n.osm_kind = b.osm_kind AND n.osm_id = b.osm_id
              )
            GROUP BY b.osm_kind, b.osm_id
        )
        SELECT b.osm_kind, b.osm_id, b.tags['name'] AS name, b.inside_core,
               coalesce(n.distance_m, g.distance_m) AS distance_m,
               coalesce(coalesce(n.distance_m, g.distance_m) <= ?, false) AS retained
        FROM beaches b LEFT JOIN nearby n USING (osm_kind, osm_id)
        LEFT JOIN distant_named g USING (osm_kind, osm_id)
    """, [beach_audit_distance_m, beach_distance_m])
    _step(connection, "classification and clip", """
        CREATE OR REPLACE TEMP TABLE nature_clipped AS
        SELECT c.* EXCLUDE (geom),
               CASE WHEN ST_Covers(h.geom, c.geom) THEN c.geom
                    ELSE ST_CollectionExtract(
                        ST_MakeValid(ST_Intersection(c.geom, h.geom)), 3)
               END AS geom
        FROM nature_classified c CROSS JOIN pilot_halo h
        WHERE NOT ST_IsEmpty(c.geom) AND ST_Intersects(c.geom, h.geom)
          AND (c.class <> 'sea_beach' OR EXISTS (
              SELECT 1 FROM beach_audit b WHERE b.osm_id = c.osm_id
                AND b.osm_kind = c.osm_kind AND b.retained
          ))
    """)
    _step(connection, "park minimum", """
        CREATE OR REPLACE TEMP TABLE nature_sources AS
        SELECT *, osm_kind || '/' || osm_id AS source_osm_id
        FROM nature_clipped
        WHERE NOT ST_IsEmpty(geom) AND (class <> 'park' OR ST_Area(geom) >= ?)
    """, [park_min_area_m2])
    _step(connection, "dissolve", """
        CREATE OR REPLACE TEMP TABLE nature_parts_before_minimum AS
        WITH dissolved AS (
            SELECT class, ST_Union_Agg(geom) AS geom
            FROM nature_sources GROUP BY class
        ), parts AS (
            SELECT class, unnest(ST_Dump(geom)).geom AS geom FROM dissolved
        )
        SELECT class, row_number() OVER (ORDER BY class, ST_AsWKB(geom)) AS polygon_id,
               ST_Area(geom) AS area_m2, geom FROM parts
        WHERE NOT ST_IsEmpty(geom)
    """)
    _step(connection, "forest minimum", """
        CREATE OR REPLACE TEMP TABLE nature_parts AS
        SELECT * FROM nature_parts_before_minimum
        WHERE class <> 'forest' OR area_m2 >= ?
    """, [forest_min_area_m2])
    _step(connection, "provenance spatial match", """
        CREATE OR REPLACE TEMP TABLE nature_provenance_pairs AS
        WITH components AS (
            SELECT class, source_osm_id, osm_kind, osm_id,
                   unnest(ST_Dump(geom)).geom AS geom
            FROM nature_sources
        ), points AS (
            SELECT * EXCLUDE (geom), ST_PointOnSurface(geom) AS geom FROM components
        )
        SELECT p.polygon_id, p.class AS part_class, s.class AS source_class,
               s.source_osm_id, s.osm_kind, s.osm_id
        FROM nature_parts p JOIN points s ON ST_Intersects(p.geom, s.geom)
    """)
    _step(connection, "provenance aggregation", """
        CREATE OR REPLACE TEMP TABLE nature_provenance AS
        SELECT s.polygon_id,
               list(DISTINCT s.source_osm_id ORDER BY s.source_osm_id)
                   AS source_osm_ids,
               min(b.distance_m) FILTER (WHERE s.part_class = 'sea_beach')
                   AS beach_distance_m
        FROM nature_provenance_pairs s
        LEFT JOIN beach_audit b ON b.osm_kind = s.osm_kind AND b.osm_id = s.osm_id
          AND s.source_class = 'sea_beach'
        WHERE s.part_class = s.source_class
        GROUP BY s.polygon_id
    """)
    _step(connection, "flags", """
        CREATE OR REPLACE TEMP TABLE nature_polygons AS
        SELECT p.class, p.polygon_id, p.area_m2, p.geom, s.source_osm_ids,
               ST_Intersects(p.geom, d.geom) AS inside_core, s.beach_distance_m
        FROM nature_parts p JOIN nature_provenance s USING (polygon_id)
        CROSS JOIN pilot_department d
    """)
    missing = connection.execute(
        "SELECT count(*) FROM nature_parts p "
        "ANTI JOIN nature_provenance s USING (polygon_id)"
    ).fetchone()[0]
    if missing:
        raise ValueError(
            f"{missing} dissolved nature polygons have no source provenance"
        )


def report_aggregates(
    connection: duckdb.DuckDBPyConnection,
    *,
    year: int,
    class_names: list[str],
    beach_distance_bands_m: list[float],
    size_bands_ha: list[float],
    beach_distance_m: float,
    forest_min_area_m2: float,
) -> dict[str, object]:
    """Summarize dissolved area and audits in hectares (section 7.4)."""
    beach_labels = [
        f"0-{beach_distance_bands_m[0]:g} m",
        *[f"{a:g}-{b:g} m" for a, b in zip(
            beach_distance_bands_m, beach_distance_bands_m[1:]
        )],
        f"> {beach_distance_bands_m[-1]:g} m (excluded)",
    ]
    size_labels = [
        f"<= {size_bands_ha[0]:g} ha",
        *[f"{a:g}-{b:g} ha" for a, b in zip(size_bands_ha, size_bands_ha[1:])],
        f"> {size_bands_ha[-1]:g} ha",
    ]
    size_cases = " ".join(
        f"WHEN area_ha <= {upper!r} THEN {_sql_literal(label)}"
        for upper, label in zip(size_bands_ha, size_labels)
    )
    _step(connection, "report core intersections", """
        CREATE OR REPLACE TEMP TABLE nature_report_core AS
        SELECT p.class, p.area_m2,
               ST_Area(ST_Intersection(p.geom, d.geom)) / 10000.0 AS area_ha
        FROM nature_parts_before_minimum p CROSS JOIN pilot_department d
        WHERE ST_Intersects(p.geom, d.geom)
    """)
    _step(connection, "report regions", """
        CREATE OR REPLACE TEMP TABLE nature_report_regions AS
        SELECT class, 'halo' AS scope, area_m2 / 10000.0 AS area_ha
        FROM nature_parts_before_minimum
        WHERE class <> 'forest' OR area_m2 >= ?
        UNION ALL
        SELECT class, 'core', area_ha
        FROM nature_report_core
        WHERE area_ha > 0 AND (class <> 'forest' OR area_m2 >= ?)
    """, [forest_min_area_m2, forest_min_area_m2])
    class_rows = connection.execute("""
        SELECT scope, class, count(*), sum(area_ha) FROM nature_report_regions
        GROUP BY scope, class
    """).fetchall()
    size_rows = connection.execute(f"""
        SELECT scope, class, CASE {size_cases}
               ELSE {_sql_literal(size_labels[-1])} END AS band, count(*)
        FROM nature_report_regions GROUP BY scope, class, band
    """).fetchall()
    distance_cases = " ".join(
        f"WHEN distance_m <= {upper!r} THEN {_sql_literal(label)}"
        for upper, label in zip(beach_distance_bands_m, beach_labels)
    )
    beach_rows = connection.execute(f"""
        WITH bands AS (
            SELECT inside_core, CASE {distance_cases}
                ELSE {_sql_literal(beach_labels[-1])} END AS band FROM beach_audit
        )
        SELECT scope, band, count(*) FROM (
            SELECT 'halo' AS scope, band FROM bands
            UNION ALL SELECT 'core', band FROM bands WHERE inside_core
        ) GROUP BY scope, band
    """).fetchall()
    named_rows = connection.execute("""
        SELECT name, distance_m, osm_kind, osm_id FROM beach_audit
        WHERE inside_core AND distance_m > ?
          AND name IS NOT NULL AND trim(name) <> ''
        ORDER BY name, distance_m, osm_kind, osm_id
    """, [beach_distance_m]).fetchall()
    geometry_rows = connection.execute("""
        SELECT class, geometry_type, count(*), sum(ST_Area(geom)) / 10000.0
        FROM nature_classified
        GROUP BY class, geometry_type ORDER BY class, geometry_type
    """).fetchall()
    forest_rows = connection.execute("""
        WITH regions AS (
            SELECT 'halo' AS scope, area_m2 / 10000.0 AS area_ha, area_m2
            FROM nature_parts_before_minimum WHERE class = 'forest'
            UNION ALL
            SELECT 'core', area_ha, area_m2
            FROM nature_report_core WHERE class = 'forest'
        )
        SELECT scope, count(*) FILTER (WHERE area_ha > 0),
               coalesce(sum(area_ha), 0),
               count(*) FILTER (WHERE area_ha > 0 AND area_m2 >= ?),
               coalesce(sum(area_ha) FILTER (WHERE area_m2 >= ?), 0)
        FROM regions GROUP BY scope
    """, [forest_min_area_m2, forest_min_area_m2]).fetchall()
    class_values = {(s, c): (n, a) for s, c, n, a in class_rows}
    size_values = {(s, c, b): n for s, c, b, n in size_rows}
    beach_values = {(s, b): n for s, b, n in beach_rows}
    forest_values = {s: (n1, a1, n2, a2) for s, n1, a1, n2, a2 in forest_rows}
    return {
        "year": year,
        "classes": [
            {"scope": s, "class": c,
             "polygon_count": class_values.get((s, c), (0, 0))[0],
             "area_ha": class_values.get((s, c), (0, 0))[1]}
            for s in ("core", "halo") for c in class_names
        ],
        "size_bands": [
            {"scope": s, "class": c, "band": b,
             "polygon_count": size_values.get((s, c, b), 0)}
            for s in ("core", "halo") for c in class_names for b in size_labels
        ],
        "beach_bands": [
            {"scope": s, "band": b, "beach_count": beach_values.get((s, b), 0)}
            for s in ("core", "halo") for b in beach_labels
        ],
        "core_beaches_over_minimum_m": [
            {"name": n, "distance_m": d, "osm_kind": k, "osm_id": i}
            for n, d, k, i in named_rows
        ],
        "geometry_types": [
            {"class": c, "geometry_type": t, "feature_count": n, "polygon_area_ha": a}
            for c, t, n, a in geometry_rows
        ],
        "forest_minimum": [
            {"scope": s, "before_count": values[0], "before_area_ha": values[1],
             "after_count": values[2], "after_area_ha": values[3]}
            for s in ("core", "halo")
            for values in [forest_values.get(s, (0, 0.0, 0, 0.0))]
        ],
    }
