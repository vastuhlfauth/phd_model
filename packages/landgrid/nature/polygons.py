"""Nature polygon handling for section 7.4."""

from __future__ import annotations

import duckdb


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
        + " OR ".join(
            f"({_tag_rule(tags_expression, rule)})" for rule in rules
        )
        + f") THEN {_sql_literal(class_name)} END"
        for class_name, rules in class_tags.items()
    )


def build_polygons(
    connection: duckdb.DuckDBPyConnection,
    *,
    class_tags: dict[str, list[dict[str, str]]],
    land_clip_audit_name_fragments: list[str],
    park_min_area_m2: float,
    beach_distance_m: float,
) -> None:
    """Build dissolved nature polygons in EPSG:3035 metres (section 7.4)."""
    if park_min_area_m2 <= 0 or beach_distance_m <= 0:
        raise ValueError("nature size and distance thresholds must be positive")
    coast_count = connection.execute(
        "SELECT count(*) FROM nature_features "
        "WHERE osm_kind = 'way' AND tags['natural'] = 'coastline'"
    ).fetchone()[0]
    if not coast_count:
        raise ValueError("no coastline ways found in the extraction area")

    connection.execute(
        """
        CREATE OR REPLACE TEMP TABLE beach_audit AS
        WITH beaches AS (
            SELECT f.osm_kind, f.osm_id, f.tags, f.geom,
                   ST_Intersects(f.geom, d.geom) AS inside_gironde
            FROM nature_features f
            CROSS JOIN pilot_halo h
            CROSS JOIN pilot_department d
            WHERE f.tags['natural'] = 'beach'
              AND ST_GeometryType(f.geom) IN ('POLYGON', 'MULTIPOLYGON')
              AND ST_Intersects(f.geom, h.geom)
        ), nearby AS (
            SELECT b.osm_kind, b.osm_id,
                   min(ST_Distance(b.geom, c.geom)) AS distance_m
            FROM beaches b
            JOIN nature_features c
              ON c.osm_kind = 'way' AND c.tags['natural'] = 'coastline'
             AND ST_DWithin(b.geom, c.geom, ?)
            GROUP BY b.osm_kind, b.osm_id
        ), distant_gironde AS (
            SELECT b.osm_kind, b.osm_id,
                   min(ST_Distance(b.geom, c.geom)) AS distance_m
            FROM beaches b
            CROSS JOIN nature_features c
            WHERE b.inside_gironde
              AND c.osm_kind = 'way' AND c.tags['natural'] = 'coastline'
              AND NOT EXISTS (
                  SELECT 1 FROM nature_features nearby_coast
                  WHERE nearby_coast.osm_kind = 'way'
                    AND nearby_coast.tags['natural'] = 'coastline'
                    AND ST_DWithin(b.geom, nearby_coast.geom, ?)
              )
            GROUP BY b.osm_kind, b.osm_id
        )
        SELECT b.osm_kind, b.osm_id, b.tags['name'] AS name,
               b.inside_gironde,
               coalesce(n.distance_m, g.distance_m) AS distance_m,
               coalesce(coalesce(n.distance_m, g.distance_m) <= ?, false)
                   AS retained
        FROM beaches b
        LEFT JOIN nearby n USING (osm_kind, osm_id)
        LEFT JOIN distant_gironde g USING (osm_kind, osm_id)
        """,
        [beach_distance_m, beach_distance_m, beach_distance_m],
    )

    connection.execute(
        f"""
        CREATE OR REPLACE TEMP TABLE nature_classified AS
        SELECT f.*, c.class
        FROM nature_features f
        CROSS JOIN LATERAL (
            SELECT unnest(list_filter(
                [{_class_expressions("f.tags", class_tags)}],
                x -> x IS NOT NULL
            )) AS class
        ) c
        WHERE ST_GeometryType(f.geom) IN ('POLYGON', 'MULTIPOLYGON')
        """,
    )
    connection.execute(
        """
        CREATE OR REPLACE TEMP TABLE protected_area_audit AS
        WITH clipped AS (
            SELECT c.tags['protect_class'] AS protect_class,
                   ST_CollectionExtract(ST_MakeValid(
                       ST_Intersection(c.geom, h.geom)), 3) AS before_land,
                   ST_CollectionExtract(ST_MakeValid(
                       ST_Intersection(ST_Intersection(c.geom, h.geom), l.geom)),
                       3) AS after_land
            FROM nature_classified c
            CROSS JOIN pilot_halo h
            CROSS JOIN nature_land l
            WHERE c.class = 'protected_area'
              AND ST_Intersects(c.geom, h.geom)
        )
        SELECT protect_class,
               ST_Union_Agg(before_land) AS geom_before,
               ST_Union_Agg(after_land) AS geom_after
        FROM clipped
        WHERE NOT ST_IsEmpty(before_land)
        GROUP BY protect_class
        """
    )
    name_filter = " OR ".join(
        f"lower(c.tags['name']) LIKE {_sql_literal(f'%{fragment.lower()}%')}"
        for fragment in land_clip_audit_name_fragments
    )
    connection.execute(
        f"""
        CREATE OR REPLACE TEMP TABLE protected_area_named_audit AS
        WITH clipped AS (
            SELECT c.tags['name'] AS name,
                   c.tags['protect_class'] AS protect_class,
                   ST_CollectionExtract(ST_MakeValid(
                       ST_Intersection(c.geom, h.geom)), 3) AS before_land,
                   ST_CollectionExtract(ST_MakeValid(
                       ST_Intersection(ST_Intersection(c.geom, h.geom), l.geom)),
                       3) AS after_land
            FROM nature_classified c
            CROSS JOIN pilot_halo h
            CROSS JOIN nature_land l
            WHERE c.class = 'protected_area'
              AND c.tags['name'] IS NOT NULL
              AND ({name_filter})
              AND ST_Intersects(c.geom, h.geom)
        )
        SELECT name, protect_class,
               ST_Union_Agg(before_land) AS geom_before,
               ST_Union_Agg(after_land) AS geom_after
        FROM clipped
        WHERE NOT ST_IsEmpty(before_land)
        GROUP BY name, protect_class
        """
    )
    connection.execute(
        """
        CREATE OR REPLACE TEMP TABLE nature_sources AS
        WITH clipped AS (
            SELECT c.* EXCLUDE (geom),
                   ST_CollectionExtract(ST_MakeValid(
                       CASE WHEN c.class = 'protected_area'
                            THEN ST_Intersection(
                                ST_Intersection(c.geom, h.geom), l.geom)
                            ELSE ST_Intersection(c.geom, h.geom) END), 3) AS geom
            FROM nature_classified c
            CROSS JOIN pilot_halo h
            CROSS JOIN nature_land l
            WHERE ST_Intersects(c.geom, h.geom)
              AND (c.class <> 'sea_beach' OR EXISTS (
                  SELECT 1 FROM beach_audit b WHERE b.osm_id = c.osm_id
                  AND b.osm_kind = c.osm_kind
                  AND b.retained
              ))
        )
        SELECT *, osm_kind || '/' || osm_id AS source_osm_id
        FROM clipped WHERE NOT ST_IsEmpty(geom)
          AND (class <> 'park' OR ST_Area(geom) >= ?)
        """,
        [park_min_area_m2],
    )
    connection.execute(
        """
        CREATE OR REPLACE TEMP TABLE nature_polygons AS
        WITH dissolved AS (
            SELECT class, ST_Union_Agg(geom) AS geom
            FROM nature_sources GROUP BY class
        ), parts AS (
            SELECT class, unnest(ST_Dump(geom)).geom AS geom
            FROM dissolved
        )
        SELECT p.class,
               row_number() OVER (ORDER BY p.class, ST_AsWKB(p.geom)) AS polygon_id,
               ST_Area(p.geom) AS area_m2, p.geom,
               list(DISTINCT s.source_osm_id ORDER BY s.source_osm_id)
                   AS source_osm_ids,
               ST_Intersects(p.geom, d.geom) AS inside_gironde,
               list(DISTINCT s.tags['protect_class'] ORDER BY s.tags['protect_class'])
                   FILTER (WHERE p.class = 'protected_area'
                                 AND s.tags['protect_class'] IS NOT NULL)
                   AS protect_class,
               min(b.distance_m) FILTER (WHERE p.class = 'sea_beach')
                   AS beach_distance_m
        FROM parts p
        JOIN nature_sources s ON s.class = p.class AND ST_Intersects(s.geom, p.geom)
        CROSS JOIN pilot_department d
        LEFT JOIN beach_audit b ON b.osm_id = s.osm_id
          AND b.osm_kind = s.osm_kind AND s.class = 'sea_beach'
        GROUP BY p.class, p.geom, d.geom
        """
    )


def report_aggregates(
    connection: duckdb.DuckDBPyConnection,
    *,
    year: int,
    class_names: list[str],
    beach_distance_bands_m: list[float],
    size_bands_ha: list[float],
    land_clip_audit_name_fragments: list[str],
) -> dict[str, object]:
    """Summarize dissolved area and beach audit for the nature report."""
    beach_labels = [
        f"0-{beach_distance_bands_m[0]:g} m",
        *[
            f"{lower:g}-{upper:g} m"
            for lower, upper in zip(
                beach_distance_bands_m, beach_distance_bands_m[1:]
            )
        ],
        f"> {beach_distance_bands_m[-1]:g} m (excluded)",
    ]
    size_labels = [
        f"<= {size_bands_ha[0]:g} ha",
        *[
            f"{lower:g}-{upper:g} ha"
            for lower, upper in zip(size_bands_ha, size_bands_ha[1:])
        ],
        f"> {size_bands_ha[-1]:g} ha",
    ]
    size_cases = " ".join(
        f"WHEN area_ha <= {upper!r} THEN {_sql_literal(label)}"
        for upper, label in zip(size_bands_ha, size_labels)
    )
    connection.execute(
        """
        CREATE OR REPLACE TEMP TABLE nature_report_regions AS
        SELECT class, 'halo' AS scope, area_m2 / 10000.0 AS area_ha
        FROM nature_polygons
        UNION ALL
        SELECT p.class, 'Gironde',
               ST_Area(ST_Intersection(p.geom, d.geom)) / 10000.0 AS area_ha
        FROM nature_polygons p
        CROSS JOIN pilot_department d
        WHERE p.inside_gironde
          AND ST_Area(ST_Intersection(p.geom, d.geom)) > 0
        """
    )
    class_rows = connection.execute(
        """
        SELECT scope, class, count(*) AS polygon_count,
               sum(area_ha) AS area_ha
        FROM nature_report_regions
        GROUP BY scope, class ORDER BY scope, class
        """
    ).fetchall()
    size_rows = connection.execute(
        f"""
        SELECT scope, class, CASE {size_cases}
                   ELSE {_sql_literal(size_labels[-1])} END AS band,
               count(*) AS polygon_count
        FROM nature_report_regions
        GROUP BY scope, class, band
        ORDER BY scope, class, band
        """
    ).fetchall()
    distance_case = " ".join(
        (
            f"WHEN distance_m <= {upper!r} THEN "
            f"{_sql_literal(beach_labels[index])}"
            if index == 0
            else (
                f"WHEN distance_m > {beach_distance_bands_m[index - 1]!r} "
                f"AND distance_m <= {upper!r} "
                f"THEN {_sql_literal(beach_labels[index])}"
            )
        )
        for index, upper in enumerate(beach_distance_bands_m)
    )
    beach_rows = connection.execute(
        f"""
        WITH beach_bands AS (
            SELECT inside_gironde, CASE {distance_case}
                       ELSE {_sql_literal(beach_labels[-1])} END AS band
            FROM beach_audit
        )
        SELECT scope, band, count(*) AS beach_count
        FROM (
            SELECT 'halo' AS scope, band FROM beach_bands
            UNION ALL
            SELECT 'Gironde', band FROM beach_bands WHERE inside_gironde
        )
        GROUP BY scope, band ORDER BY scope, band
        """
    ).fetchall()
    named_beaches = connection.execute(
        """
        SELECT DISTINCT name, distance_m, osm_kind, osm_id
        FROM beach_audit
        WHERE inside_gironde AND distance_m > ?
          AND name IS NOT NULL AND trim(name) <> ''
        ORDER BY name, distance_m, osm_kind, osm_id
        """,
        [beach_distance_bands_m[0]],
    ).fetchall()
    protected_area_rows = connection.execute(
        """
        WITH regions AS (
            SELECT 'halo' AS scope, protect_class,
                   ST_Area(geom_before) / 10000.0 AS before_ha,
                   ST_Area(geom_after) / 10000.0 AS after_ha
            FROM protected_area_audit
            UNION ALL
            SELECT 'Gironde', p.protect_class,
                   ST_Area(ST_Intersection(p.geom_before, d.geom)) / 10000.0,
                   ST_Area(ST_Intersection(p.geom_after, d.geom)) / 10000.0
            FROM protected_area_audit p
            CROSS JOIN pilot_department d
        )
        SELECT scope, protect_class, sum(before_ha), sum(after_ha)
        FROM regions
        GROUP BY scope, protect_class
        ORDER BY scope, protect_class
        """
    ).fetchall()
    named_protected_rows = connection.execute(
        """
        WITH regions AS (
            SELECT 'halo' AS scope, name, protect_class,
                   ST_Area(geom_before) / 10000.0 AS before_ha,
                   ST_Area(geom_after) / 10000.0 AS after_ha
            FROM protected_area_named_audit
            UNION ALL
            SELECT 'Gironde', p.name, p.protect_class,
                   ST_Area(ST_Intersection(p.geom_before, d.geom)) / 10000.0,
                   ST_Area(ST_Intersection(p.geom_after, d.geom)) / 10000.0
            FROM protected_area_named_audit p
            CROSS JOIN pilot_department d
        )
        SELECT scope, name, protect_class, sum(before_ha), sum(after_ha)
        FROM regions
        GROUP BY scope, name, protect_class
        ORDER BY scope, name, protect_class
        """
    ).fetchall()
    class_values = {
        (scope, class_name): {
            "polygon_count": polygon_count,
            "area_ha": area_ha,
        }
        for scope, class_name, polygon_count, area_ha in class_rows
    }
    size_values = {
        (scope, class_name, band): polygon_count
        for scope, class_name, band, polygon_count in size_rows
    }
    beach_values = {
        (scope, band): beach_count
        for scope, band, beach_count in beach_rows
    }
    scopes = ["Gironde", "halo"]
    return {
        "year": year,
        "classes": [
            {
                "scope": scope,
                "class": class_name,
                "polygon_count": class_values.get(
                    (scope, class_name), {}
                ).get("polygon_count", 0),
                "area_ha": class_values.get(
                    (scope, class_name), {}
                ).get("area_ha", 0.0),
            }
            for scope in scopes
            for class_name in class_names
        ],
        "size_bands": [
            {
                "scope": scope,
                "class": class_name,
                "band": band,
                "polygon_count": size_values.get((scope, class_name, band), 0),
            }
            for scope in scopes
            for class_name in class_names
            for band in size_labels
        ],
        "beach_bands": [
            {"scope": scope, "band": band, "beach_count": beach_count}
            for scope in scopes
            for band in beach_labels
            for beach_count in [beach_values.get((scope, band), 0)]
        ],
        "gironde_beaches_over_minimum_m": [
            {
                "name": name,
                "distance_m": distance_m,
                "osm_kind": osm_kind,
                "osm_id": osm_id,
            }
            for name, distance_m, osm_kind, osm_id in named_beaches
        ],
        "protected_area_land_clip": [
            {
                "scope": scope,
                "protect_class": protect_class or "unspecified",
                "area_before_ha": before_ha,
                "area_after_ha": after_ha,
                "area_removed_ha": before_ha - after_ha,
            }
            for scope, protect_class, before_ha, after_ha in protected_area_rows
        ],
        "named_protected_area_land_clip": [
            {
                "scope": scope,
                "name": name,
                "protect_class": protect_class or "unspecified",
                "area_before_ha": before_ha,
                "area_after_ha": after_ha,
                "area_removed_ha": before_ha - after_ha,
            }
            for scope, name, protect_class, before_ha, after_ha
            in named_protected_rows
        ],
        "land_clip_audit_name_fragments": land_clip_audit_name_fragments,
    }
