"""OSM public establishment classification for jobs (section 7.2)."""

import duckdb

from landgrid.jobs.controls import PublicSitesConfig


def classify_public_features(
    connection: duckdb.DuckDBPyConnection, config: PublicSitesConfig
) -> None:
    """Classify OSM tags by activity, prioritising use tags (section 7.2)."""
    connection.execute("""
        CREATE TEMP TABLE public_tag_mapping(
            tag_key VARCHAR, tag_value VARCHAR, job_group VARCHAR
        )
    """)
    rows = [
        (key, value, group)
        for key in ("amenity", "office", "building")
        for group, values in getattr(config, key).items()
        for value in values
    ]
    connection.executemany("INSERT INTO public_tag_mapping VALUES (?, ?, ?)", rows)
    connection.execute("CREATE TEMP TABLE excluded_amenities(value VARCHAR)")
    if config.excluded_amenities:
        connection.executemany(
            "INSERT INTO excluded_amenities VALUES (?)",
            [(value,) for value in config.excluded_amenities],
        )
    kindergarten = config.kindergarten
    connection.execute("""
        CREATE TEMP TABLE public_tagged AS
        WITH classified AS (
            SELECT f.*,
                   CASE WHEN f.tags['amenity'] = ?
                        THEN CASE WHEN f.tags[?] = ? THEN ? ELSE ? END
                        ELSE a.job_group END AS amenity_group,
                   o.job_group AS office_group, b.job_group AS building_group
            FROM osm_features f
            LEFT JOIN excluded_amenities e ON e.value = f.tags['amenity']
            LEFT JOIN public_tag_mapping a ON a.tag_key = 'amenity'
                AND a.tag_value = f.tags['amenity']
            LEFT JOIN public_tag_mapping o ON o.tag_key = 'office'
                AND o.tag_value = f.tags['office']
                AND e.value IS NULL
            LEFT JOIN public_tag_mapping b ON b.tag_key = 'building'
                AND b.tag_value = f.tags['building']
                AND e.value IS NULL
        )
        SELECT *, coalesce(amenity_group, office_group, building_group) AS job_group
        FROM classified
        WHERE coalesce(amenity_group, office_group, building_group) IS NOT NULL
    """, [
        kindergarten.amenity_value, kindergarten.tag, kindergarten.value,
        kindergarten.matching_group, kindergarten.other_group,
    ])


def match_public_buildings(connection: duckdb.DuckDBPyConnection) -> None:
    """Share building footprints and floor area in m² among OSM use sites."""
    connection.execute("""
        CREATE TEMP TABLE public_use_sites AS
        SELECT osm_kind AS site_kind, osm_id AS site_id, geom,
               coalesce(amenity_group, office_group) AS job_group
        FROM public_tagged
        WHERE coalesce(amenity_group, office_group) IS NOT NULL
    """)
    connection.execute("""
        CREATE TEMP TABLE public_candidate_buildings AS
        SELECT osm_kind AS building_kind, osm_id AS building_id, geom,
               tags['building:levels'] AS levels,
               ST_Area(geom) AS area_m2
        FROM osm_features
        WHERE tags['building'] IS NOT NULL AND tags['building'] <> 'no'
          AND geom IS NOT NULL
          AND ST_GeometryType(geom) IN ('POLYGON', 'MULTIPOLYGON')
          AND ST_Area(geom) > 0
    """)
    connection.execute("""
        CREATE TEMP TABLE public_use_matches AS
        SELECT s.site_kind, s.site_id, s.job_group,
               b.building_kind, b.building_id
        FROM public_use_sites s JOIN public_candidate_buildings b
          ON ST_Intersects(ST_Envelope(s.geom), ST_Envelope(b.geom))
        WHERE CASE WHEN ST_GeometryType(s.geom) = 'POINT'
                   THEN ST_Covers(b.geom, s.geom)
                   WHEN ST_GeometryType(s.geom) IN ('POLYGON', 'MULTIPOLYGON')
                   THEN ST_Covers(s.geom, b.geom)
                   ELSE false END
    """)
    connection.execute("""
        CREATE TEMP TABLE public_sites AS
        SELECT * FROM public_use_sites
        UNION ALL
        SELECT t.osm_kind, t.osm_id, t.geom, t.building_group
        FROM public_tagged t
        JOIN public_candidate_buildings b
          ON b.building_kind = t.osm_kind AND b.building_id = t.osm_id
        WHERE t.building_group IS NOT NULL
          AND NOT EXISTS (
              SELECT 1 FROM public_use_matches m
              WHERE m.building_kind = t.osm_kind AND m.building_id = t.osm_id
          )
    """)
    connection.execute("""
        CREATE TEMP TABLE public_matches AS
        SELECT * FROM public_use_matches
        UNION ALL
        SELECT s.site_kind, s.site_id, s.job_group, s.site_kind, s.site_id
        FROM public_sites s
        JOIN public_candidate_buildings b
          ON s.site_kind = b.building_kind AND s.site_id = b.building_id
        WHERE NOT EXISTS (
            SELECT 1 FROM public_use_sites u
            WHERE u.site_kind = s.site_kind AND u.site_id = s.site_id
        )
    """)
    invalid_levels = connection.sql("""
        SELECT count(*) FROM public_candidate_buildings b
        WHERE b.levels IS NOT NULL AND trim(b.levels) <> ''
          AND EXISTS (
              SELECT 1 FROM public_matches m
              WHERE m.building_kind = b.building_kind
                AND m.building_id = b.building_id
          )
          AND (try_cast(b.levels AS DOUBLE) IS NULL
               OR NOT isfinite(try_cast(b.levels AS DOUBLE))
               OR try_cast(b.levels AS DOUBLE) <= 0)
    """).fetchone()[0]
    if invalid_levels:
        raise ValueError("invalid building:levels on public building")
    connection.execute("""
        CREATE TEMP TABLE public_building_shares AS
        SELECT m.*, b.geom, b.levels,
               b.area_m2 / count(*) OVER building AS area_m2,
               b.area_m2 * coalesce(try_cast(nullif(trim(b.levels), '') AS DOUBLE), 1)
                   / count(*) OVER building AS floor_area_m2
        FROM public_matches m JOIN public_candidate_buildings b
          USING (building_kind, building_id)
        WINDOW building AS (PARTITION BY building_kind, building_id)
    """)
    connection.execute("""
        CREATE TEMP TABLE public_unmatched_sites AS
        SELECT s.* FROM public_sites s
        WHERE NOT EXISTS (
            SELECT 1 FROM public_matches m
            WHERE m.site_kind = s.site_kind AND m.site_id = s.site_id
        )
    """)


def exclude_covered_premises(connection: duckdb.DuckDBPyConnection) -> None:
    """Retain FF points outside every matched OSM public building footprint."""
    connection.execute("""
        CREATE TEMP TABLE public_uncovered_premises AS
        SELECT p.* FROM premises_scoped p
        WHERE p.x IS NOT NULL AND p.y IS NOT NULL
          AND isfinite(p.x) AND isfinite(p.y) AND p.x >= 0 AND p.y >= 0
          AND NOT EXISTS (
              SELECT 1 FROM public_building_shares b
              WHERE ST_Covers(b.geom, ST_Point(p.x, p.y))
          )
    """)
