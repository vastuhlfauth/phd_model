"""Checkpointed nature feature extraction and polygon build stages."""

from __future__ import annotations

import hashlib
import inspect
import json
import logging
import time
from collections.abc import Callable, Sequence
from datetime import date
from pathlib import Path

import duckdb
from acquire.manifest import SourceFile, load_manifest
from common.config import load_pilot_config
from common.duckdb_io import has_resource_environment, open_connection
from common.fileio import replace_with_retry

from landgrid.contours import contours_table
from landgrid.nature import access_points as cells_logic
from landgrid.nature import polygons as polygon_logic
from landgrid.nature.config import NatureConfig, load_nature_config
from landgrid.nature.polygons import build_polygons, report_aggregates
from landgrid.origins.job import logged_job
from landgrid.osm import extract, national
from landgrid.services.code_list import load_config as load_services_config
from landgrid.services.shared import _build_pilot_halo

logger = logging.getLogger(__name__)


def _sql_literal(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _file_signature(path: Path) -> dict[str, int | str]:
    stat = path.stat()
    return {
        "path": str(path.resolve()),
        "size": stat.st_size,
        "mtime_ns": stat.st_mtime_ns,
    }


def _output_signatures(paths: Sequence[Path]) -> list[dict[str, int | str]] | None:
    if not all(path.is_file() for path in paths):
        return None
    return [_file_signature(path) for path in paths]


def _fingerprint(
    functions: Sequence[Callable[..., object]],
    settings: object,
    inputs: object,
) -> str:
    """Hash stage function sources, settings and input signatures."""
    source = "\n".join(inspect.getsource(function) for function in functions)
    payload = {
        "code_sha256": hashlib.sha256(source.encode("utf-8")).hexdigest(),
        "settings": settings,
        "inputs": inputs,
    }
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, default=str).encode("utf-8")
    ).hexdigest()


def _write_json(path: Path, payload: dict[str, object]) -> None:
    temporary = path.with_suffix(".tmp.json")
    temporary.write_text(
        json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8"
    )
    replace_with_retry(temporary, path)


def _run_stage(
    outputs: list[Path],
    marker: Path,
    signature: str,
    producer: Callable[[], None],
    *,
    force: bool = False,
) -> tuple[float, bool]:
    """Run a stage when its fingerprint or output files no longer match."""
    previous = None
    if marker.is_file():
        previous = json.loads(marker.read_text(encoding="utf-8"))
    current_outputs = _output_signatures(outputs)
    if (
        not force
        and previous == {"signature": signature, "outputs": current_outputs}
        and current_outputs is not None
    ):
        logger.info("stage %s reused in 0.0 seconds", marker.stem)
        return 0.0, True

    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.unlink(missing_ok=True)
    started = time.perf_counter()
    logger.info("stage %s started", marker.stem)
    producer()
    current_outputs = _output_signatures(outputs)
    if current_outputs is None:
        missing = [str(path) for path in outputs if not path.is_file()]
        raise RuntimeError(
            f"stage {marker.stem} did not create expected outputs: {missing}"
        )
    elapsed = time.perf_counter() - started
    _write_json(marker, {"signature": signature, "outputs": current_outputs})
    logger.info("stage %s finished in %.1f seconds", marker.stem, elapsed)
    return elapsed, False


def _tag_filter(
    tags_expression: str,
    class_tags: dict[str, list[dict[str, str]]],
    *,
    include_coastline: bool,
) -> str:
    rules = [
        " AND ".join(
            f"{tags_expression}[{_sql_literal(key)}] = {_sql_literal(value)}"
            for key, value in rule.items()
        )
        for class_rules in class_tags.values()
        for rule in class_rules
    ]
    if include_coastline:
        rules.append(
            f"{tags_expression}['natural'] = 'coastline'"
        )
    return "(" + " OR ".join(f"({rule})" for rule in rules) + ")"


def _create_services_geometry(
    connection: duckdb.DuckDBPyConnection,
    contours_path: Path,
    department: str,
    halo_km: float,
) -> None:
    """Create the services halo and core geometry in EPSG:3035."""
    source = contours_table(connection, contours_path)
    connection.execute(
        f"""
        CREATE OR REPLACE TEMP TABLE _nature_department_communes AS
        SELECT ST_Transform(ST_MakeValid(geom), 'EPSG:4326', 'EPSG:3035',
                            always_xy := true) AS geom
        FROM {source}
        WHERE departement = ?
        """,
        [department],
    )
    _build_pilot_halo(connection, contours_path, department, halo_km)
    connection.execute(
        """
        CREATE OR REPLACE TEMP TABLE pilot_department AS
        SELECT ST_Union_Agg(geom) AS geom
        FROM _nature_department_communes
        """
    )
    row = connection.execute(
        "SELECT h.geom IS NOT NULL, d.geom IS NOT NULL "
        "FROM pilot_halo h CROSS JOIN pilot_department d"
    ).fetchone()
    if row is None or not row[0] or not row[1]:
        raise ValueError(f"no commune contours found for department {department!r}")


def _source_path(root: Path, source: SourceFile) -> Path:
    path = Path(source.local_path)
    return path if path.is_absolute() else root / path


def _find_source(sources: list[SourceFile], source_id: str) -> SourceFile:
    matches = [source for source in sources if source.id == source_id]
    if len(matches) != 1:
        raise ValueError(
            f"expected one source {source_id!r} in the acquisition manifest, "
            f"found {len(matches)}"
        )
    return matches[0]


def _clear_extract_pass_checkpoints(checkpoint_directory: Path) -> None:
    for name in ("pass1_seed", "pass2_ways", "selection", "pass3_nodes"):
        (checkpoint_directory / f"{name}.parquet").unlink(missing_ok=True)
        (checkpoint_directory / f"{name}.json").unlink(missing_ok=True)


def _candidate_signature(
    pbf_path: Path, signature: str, feature_filter: str, node_filter: str
) -> str:
    return hashlib.sha256(
        json.dumps(
            {
                "signature": signature,
                "pbf": _file_signature(pbf_path),
                "feature_filter": feature_filter,
                "node_filter": node_filter,
            },
            sort_keys=True,
        ).encode()
    ).hexdigest()


def _extract_features(
    connection: duckdb.DuckDBPyConnection,
    *,
    pbf_path: Path,
    checkpoint_directory: Path,
    output_path: Path,
    signature: str,
    class_tags: dict[str, list[dict[str, str]]],
    force: bool,
    keep_unlocated: bool = False,
) -> None:
    """Extract the nature features; ``keep_unlocated`` keeps NULL geometries.

    The national pass keeps them only to count the relations that could not be
    assembled; they are never partitioned.
    """
    feature_filter = _tag_filter(
        "tags", class_tags, include_coastline=True
    )
    node_filter = feature_filter
    checkpoint_directory.mkdir(parents=True, exist_ok=True)
    if force:
        _clear_extract_pass_checkpoints(checkpoint_directory)
    candidate_path = checkpoint_directory / "candidates.parquet"
    candidate_marker = checkpoint_directory / "candidates.json"
    candidate_signature = _candidate_signature(
        pbf_path, signature, feature_filter, node_filter
    )
    _run_stage(
        [candidate_path], candidate_marker, candidate_signature,
        lambda: extract._write_candidate_stage(
            connection,
            pbf_path,
            checkpoint_directory,
            candidate_path,
            candidate_signature,
            feature_filter,
            node_filter,
        ),
        force=force,
    )
    extract.assemble_features(
        connection,
        candidate_path,
        _tag_filter("w.tags", class_tags, include_coastline=True),
        _tag_filter("n.tags", class_tags, include_coastline=True),
        node_relations=True,
    )
    geometry_filter = (
        "" if keep_unlocated else "AND geom IS NOT NULL AND NOT ST_IsEmpty(geom)"
    )
    query = f"""
        SELECT osm_kind, osm_id, tags, ST_SetCRS(geom, 'EPSG:3035') AS geom
        FROM osm_assembled
        WHERE {_tag_filter("tags", class_tags, include_coastline=True)}
          {geometry_filter}
    """
    extract._write_parquet_stage(connection, query, output_path)
    candidate_path.unlink(missing_ok=True)
    candidate_marker.unlink(missing_ok=True)


def _clip_national_features(
    connection: duckdb.DuckDBPyConnection,
    national_dir: Path,
    year: int,
    output_path: Path,
) -> None:
    """Select the national nature features that meet the services halo."""
    area_wkb = connection.execute("SELECT ST_AsWKB(geom) FROM pilot_halo").fetchone()[0]
    files = national.area_partition_glob(
        connection, national_dir, f"nature_features_{year}", bytes(area_wkb)
    )
    listing = ", ".join(f"'{path}'" for path in files)
    query = f"""
        SELECT n.osm_kind, n.osm_id, n.tags, ST_SetCRS(n.geom, 'EPSG:3035') AS geom
        FROM read_parquet([{listing}]) n CROSS JOIN pilot_halo h
        WHERE ST_Intersects(n.geom, h.geom)
        QUALIFY row_number() OVER (PARTITION BY n.osm_kind, n.osm_id) = 1
    """
    extract._write_parquet_stage(connection, query, output_path)


def _national_coast_intersects(
    connection: duckdb.DuckDBPyConnection, national_dir: Path, year: int
) -> bool:
    """Check same-year national coastline ways against the area's halo."""
    area = bytes(connection.execute(
        "SELECT ST_AsWKB(geom) FROM pilot_halo"
    ).fetchone()[0])
    files = national.area_partition_glob(
        connection, national_dir, f"nature_features_{year}", area
    )
    result = connection.execute("""
        SELECT EXISTS (
            SELECT 1 FROM read_parquet(?) n CROSS JOIN pilot_halo h
            WHERE n.osm_kind = 'way' AND n.tags['natural'] = 'coastline'
              AND ST_Intersects(n.geom, h.geom)
        )
    """, [files]).fetchone()
    return bool(result[0])


def run_national(
    root: Path, year: int, pbf_override: Path | None, output_dir: Path | None,
    *, resume_candidates: bool = False,
) -> int:
    """Scan the France PBF of one state's snapshot once; partition by d?partement."""
    root = root.resolve()
    config = load_nature_config(root / "config" / "nature.yaml")
    sources = load_manifest(root / "config" / "sources.yaml")
    pbf_path = pbf_override or _source_path(
        root, _find_source(sources, config.snapshots[year])
    )
    contours_path = _source_path(root, _find_source(sources, config.contours_source))
    pilot = load_pilot_config(root / "config" / "pilot.yaml")
    national_dir = output_dir or root / pilot.paths["interim"] / "landgrid" / "national"
    national_dir.mkdir(parents=True, exist_ok=True)
    task = f"national_osm_nature_{year}"
    log_path = root / "logs" / f"{date.today().isoformat()}_{task}.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        handlers=[
            logging.StreamHandler(),
            logging.FileHandler(log_path, encoding="utf-8"),
        ],
    )
    started = time.monotonic()
    connection = open_connection()
    try:
        settings = national.configure_spill_limit(connection, root)
        connection.execute("LOAD spatial")
        if not has_resource_environment():
            connection.execute(
                "SET temp_directory = ?", [str(national_dir / "_duckdb_temp")]
            )
        national.write_departments(connection, contours_path, national_dir)
        area_wkb = national.national_area_wkb(connection, national_dir, pilot.halo_km)
        connection.execute(
            "CREATE OR REPLACE TEMP TABLE _osm_jobs_area AS "
            "SELECT ST_GeomFromWKB(?) AS geom",
            [area_wkb],
        )
        checkpoint = national_dir / f"nature_{year}_checkpoint"
        checkpoint.mkdir(parents=True, exist_ok=True)
        candidate = checkpoint / "candidates.parquet"
        marker = checkpoint / "candidates.json"
        feature_filter = _tag_filter("tags", config.class_tags, include_coastline=True)
        signature = hashlib.sha256(
            f"{pbf_path.stat().st_size}:{area_wkb.hex()}:unlocated".encode()
        ).hexdigest()
        candidate_signature = _candidate_signature(
            pbf_path, signature, feature_filter, feature_filter
        )
        if candidate.exists() or marker.exists():
            saved = json.loads(marker.read_text("utf-8")) if marker.is_file() else {}
            valid_output = (
                candidate.is_file()
                and saved.get("outputs") == _output_signatures([candidate])
            )
            if not valid_output or not isinstance(saved.get("signature"), str):
                raise ValueError(
                    f"unverified OSM candidate checkpoint: {candidate}"
                )
            if saved["signature"] != candidate_signature:
                if not resume_candidates:
                    raise ValueError(
                        f"unverified OSM candidate checkpoint: {candidate}"
                    )
                logger.warning(
                    "using requested candidates with a different signature: %s",
                    candidate,
                )
            logger.info("reusing nature candidates %s", candidate)
        else:
            _run_stage(
                [candidate], marker, candidate_signature,
                lambda: extract._write_candidate_stage(
                    connection, pbf_path, checkpoint, candidate, candidate_signature,
                    feature_filter, feature_filter,
                ),
            )
        counts = national.assemble_partitioned(
            connection, candidate, national_dir, checkpoint,
            f"nature_features_{year}", "nature", year,
            _tag_filter("w.tags", config.class_tags, include_coastline=True),
            _tag_filter("n.tags", config.class_tags, include_coastline=True),
            feature_filter,
            cells_per_degree=settings.grid_cells_per_degree,
            hash_buckets=settings.hash_buckets,
            resume_completed=resume_candidates,
        )
        report = {
            "year": year,
            "features_written": (
                counts["features"] - counts["unlocated_relations"]
                - counts["unlocated_other"]
            ),
            "unlocated_dropped": {"relation": counts["unlocated_relations"]},
        }
        (national_dir / f"nature_features_{year}_summary.json").write_text(
            json.dumps(report, indent=2), encoding="utf-8"
        )
        logger.warning("national nature %s: %s", year, report)
        summary = root / "logs" / f"{date.today().isoformat()}_{task}_summary.md"
        summary.write_text(
            f"# National nature {year}\n\nInput: {pbf_path}\n\n"
            f"Candidates: {candidate}\n\nCounts: {report}\n\n"
            f"Elapsed: {time.monotonic() - started:.1f} seconds\n\n"
            f"Peak memory: {national._peak_memory_bytes() / 1e9:.2f} GB\n\n"
            f"Output: {national_dir / f'nature_features_{year}'}\n",
            encoding="utf-8",
        )
    finally:
        connection.close()
    return 0


def _build_outputs(
    connection: duckdb.DuckDBPyConnection,
    *,
    features_path: Path,
    polygons_path: Path,
    report_data_path: Path,
    config: NatureConfig,
    year: int,
    national_dir: Path | None = None,
) -> None:
    connection.execute(
        "CREATE OR REPLACE TEMP TABLE nature_features AS "
        "SELECT osm_kind, osm_id, tags, ST_SetCRS(geom, 'EPSG:3035') AS geom "
        "FROM read_parquet(?)",
        [str(features_path)],
    )
    has_coast = connection.execute("""
        SELECT EXISTS (
            SELECT 1 FROM nature_features
            WHERE osm_kind = 'way' AND tags['natural'] = 'coastline'
        )
    """).fetchone()[0]
    national_coast = None
    if not has_coast and national_dir is not None:
        national_coast = _national_coast_intersects(connection, national_dir, year)
    build_polygons(
        connection,
        class_tags=config.class_tags,
        park_min_area_m2=config.park_min_area_m2,
        forest_min_area_m2=config.forest_min_area_m2,
        beach_distance_m=config.beach_distance_m,
        beach_audit_distance_m=config.beach_distance_bands_m[-1],
        national_coast_intersects=national_coast,
    )
    data = report_aggregates(
        connection,
        year=year,
        class_names=list(config.class_tags),
        beach_distance_bands_m=config.beach_distance_bands_m,
        size_bands_ha=config.size_bands_ha,
        beach_distance_m=config.beach_distance_m,
        forest_min_area_m2=config.forest_min_area_m2,
    )
    extract._write_parquet_stage(
        connection,
        "SELECT * REPLACE (ST_SetCRS(geom, 'EPSG:3035') AS geom) FROM nature_polygons",
        polygons_path,
    )
    _write_json(report_data_path, data)


def _build_stage(
    connection: duckdb.DuckDBPyConnection,
    *,
    features_path: Path,
    polygons_path: Path,
    report_data_path: Path,
    config: NatureConfig,
    year: int,
    national_dir: Path | None = None,
) -> None:
    _build_outputs(
        connection,
        features_path=features_path,
        polygons_path=polygons_path,
        report_data_path=report_data_path,
        config=config,
        year=year,
        national_dir=national_dir,
    )


def _cells_outputs(
    connection: duckdb.DuckDBPyConnection,
    *,
    polygons_path: Path,
    child_path: Path,
    parent_path: Path,
    report_path: Path,
    config: NatureConfig,
    year: int,
    scenario: str,
    resolution_m: int,
    parent_resolution_m: int,
) -> None:
    """Write destination cells and clip-line losses for section 7.4."""
    connection.execute(
        "CREATE OR REPLACE TEMP TABLE nature_polygons AS "
        "SELECT class, geom FROM read_parquet(?)", [str(polygons_path)]
    )
    cells_logic.build_cells(
        connection, year=year, scenario=scenario, resolution_m=resolution_m,
        parent_resolution_m=parent_resolution_m,
        access_spacing_m=config.access_spacing_m,
        clip_tolerance_m=config.clip_tolerance_m,
    )
    extract._write_parquet_stage(
        connection, "SELECT * FROM nature_cells_200", child_path
    )
    extract._write_parquet_stage(
        connection, "SELECT * FROM nature_cells_1000", parent_path
    )
    losses = connection.execute("""
        SELECT class, count(*) AS lost FROM _nature_cell_lengths
        WHERE boundary_m = 0 GROUP BY class ORDER BY class
    """).fetchall()
    _write_json(report_path, {
        "year": year,
        "clip_line_lost": {class_name: count for class_name, count in losses},
    })


def run_polygons(
    root: Path, year: int, *, force: bool = False, national_dir: Path | None = None
) -> None:
    """Run the checkpointed extraction, polygon and cell stages for one state.

    With ``national_dir``, features are clipped from the national partitioned
    pass (``python -m landgrid.osm.national nature``) instead of scanning the PBF.
    """
    root = root.resolve()
    config_path = root / "config" / "nature.yaml"
    config = load_nature_config(config_path)
    if year not in config.snapshots:
        raise ValueError(f"unsupported nature state: {year}")

    sources = load_manifest(root / "config" / "sources.yaml")
    pbf_source = _find_source(sources, config.snapshots[year])
    if pbf_source.source != "osm":
        raise ValueError(f"nature snapshot {pbf_source.id!r} is not an OSM source")
    contours_source = _find_source(sources, config.contours_source)
    if contours_source.source != "contours":
        raise ValueError(
            f"nature area source {config.contours_source!r} is not commune contours"
        )
    pbf_path = _source_path(root, pbf_source)
    contours_path = _source_path(root, contours_source)
    for label, path in (
        ("OSM PBF", pbf_path), ("commune contours", contours_path)
    ):
        if national_dir is not None and path is pbf_path:
            continue
        if not path.is_file():
            raise FileNotFoundError(f"Missing nature {label}: {path}")

    pilot = load_pilot_config(root / "config" / "pilot.yaml")
    services = load_services_config(root / "config" / "services.yaml")
    features_path = root / config.features_pattern.format(year=year)
    polygons_path = root / config.polygons_pattern.format(year=year)
    report_data_path = root / config.report_data_pattern.format(year=year)
    child_resolution, parent_resolution = services.resolutions_m
    child_path = root / config.cells_pattern.format(
        year=year, resolution=child_resolution
    )
    parent_path = root / config.cells_pattern.format(
        year=year, resolution=parent_resolution
    )
    cells_report_path = root / config.cells_report_data_pattern.format(year=year)
    cells_marker = child_path.with_suffix(".json")
    checkpoint_directory = root / config.checkpoint_directory_pattern.format(
        year=year
    )
    feature_marker = features_path.with_suffix(".json")
    polygon_marker = polygons_path.with_suffix(".json")
    inputs = [
        pbf_path, contours_path, config_path, root / "config" / "pilot.yaml",
        root / "config" / "services.yaml",
    ]

    with logged_job(
        root / config.log_directory,
        f"nature_{year}",
        [str(path) for path in inputs],
        threshold=0,
    ) as summary:
        connection = open_connection()
        try:
            connection.execute("LOAD spatial")
            temp_directory = root / pilot.paths["interim"] / "_nature_duckdb_temp"
            temp_directory.mkdir(parents=True, exist_ok=True)
            if not has_resource_environment():
                connection.execute("SET temp_directory = ?", [str(temp_directory)])
            _create_services_geometry(
                connection,
                contours_path,
                pilot.department,
                pilot.halo_km,
            )
            area_wkb = connection.execute(
                "SELECT ST_AsWKB(geom) FROM pilot_halo"
            ).fetchone()[0]
            connection.execute(
                "CREATE OR REPLACE TEMP TABLE _osm_jobs_area AS "
                "SELECT ST_GeomFromWKB(?) AS geom",
                [area_wkb],
            )
            extract_functions = (
                _sql_literal,
                _extract_features,
                _tag_filter,
                _clear_extract_pass_checkpoints,
                _create_services_geometry,
                _build_pilot_halo,
                _file_signature,
                _fingerprint,
                _run_stage,
                extract._area_bbox,
                extract._bbox_filter,
                extract._seed_pass_query,
                extract._way_pass_query,
                extract._selection_query,
                extract._node_pass_query,
                extract._candidate_assembly_query,
                extract._run_stage,
                extract._write_candidate_stage,
                extract._write_parquet_stage,
                extract._write_json,
                extract._sql_path,
                extract.assemble_features,
            )
            extract_signature = _fingerprint(
                extract_functions,
                {
                    "year": year,
                    "snapshot": pbf_source.id,
                    "area": config.area,
                    "class_tags": config.class_tags,
                    "contours_source": config.contours_source,
                    "department": pilot.department,
                    "halo_km": pilot.halo_km,
                },
                {
                    "pbf": (
                        {"national": str(national_dir)}
                        if national_dir is not None
                        else _file_signature(pbf_path)
                    ),
                    "contours": _file_signature(contours_path),
                    "area_wkb_sha256": hashlib.sha256(area_wkb).hexdigest(),
                },
            )
            extract_elapsed, extract_reused = _run_stage(
                [features_path],
                feature_marker,
                extract_signature,
                (
                    lambda: _clip_national_features(
                        connection, national_dir, year, features_path
                    )
                    if national_dir is not None
                    else _extract_features(
                        connection,
                        pbf_path=pbf_path,
                        checkpoint_directory=checkpoint_directory / "extract",
                        output_path=features_path,
                        signature=extract_signature,
                        class_tags=config.class_tags,
                        force=force,
                    )
                ),
                force=force,
            )

            build_signature = _fingerprint(
                (
                    _sql_literal,
                    _file_signature,
                    _fingerprint,
                    _run_stage,
                    _build_outputs,
                    _national_coast_intersects,
                    polygon_logic._sql_literal,
                    polygon_logic._tag_rule,
                    polygon_logic._class_expressions,
                    _build_stage,
                    build_polygons,
                    report_aggregates,
                    polygon_logic._step,
                    extract._write_parquet_stage,
                    extract._sql_path,
                    _write_json,
                ),
                {
                    "year": year,
                    "class_tags": config.class_tags,
                    "park_min_area_m2": config.park_min_area_m2,
                    "forest_min_area_m2": config.forest_min_area_m2,
                    "beach_distance_m": config.beach_distance_m,
                    "beach_distance_bands_m": config.beach_distance_bands_m,
                    "size_bands_ha": config.size_bands_ha,
                    "area": config.area,
                    "contours_source": config.contours_source,
                    "department": pilot.department,
                    "halo_km": pilot.halo_km,
                },
                {
                    "features": _file_signature(features_path),
                    "contours": _file_signature(contours_path),
                },
            )
            build_elapsed, build_reused = _run_stage(
                [polygons_path, report_data_path],
                polygon_marker,
                build_signature,
                lambda: _build_stage(
                    connection,
                    features_path=features_path,
                    polygons_path=polygons_path,
                    report_data_path=report_data_path,
                    config=config,
                    year=year,
                    national_dir=national_dir,
                ),
                force=force,
            )
            cells_signature = _fingerprint(
                (
                    _cells_outputs, cells_logic._step, cells_logic.build_cells,
                    extract._write_parquet_stage, extract._sql_path, _write_json,
                ),
                {
                    "year": year, "scenario": services.scenario,
                    "resolutions": services.resolutions_m,
                    "access_spacing_m": config.access_spacing_m,
                    "clip_tolerance_m": config.clip_tolerance_m,
                    "cell_id_base": cells_logic._CELL_ID_BASE,
                },
                {
                    "polygons": _file_signature(polygons_path),
                    "area_wkb_sha256": hashlib.sha256(area_wkb).hexdigest(),
                },
            )
            cells_elapsed, cells_reused = _run_stage(
                [child_path, parent_path, cells_report_path], cells_marker,
                cells_signature,
                lambda: _cells_outputs(
                    connection, polygons_path=polygons_path, child_path=child_path,
                    parent_path=parent_path, report_path=cells_report_path,
                    config=config, year=year, scenario=services.scenario,
                    resolution_m=child_resolution,
                    parent_resolution_m=parent_resolution,
                ),
                force=force,
            )
            summary.counts["features"] = connection.execute(
                "SELECT count(*) FROM read_parquet(?)", [str(features_path)]
            ).fetchone()[0]
            summary.counts["polygons"] = connection.execute(
                "SELECT count(*) FROM read_parquet(?)", [str(polygons_path)]
            ).fetchone()[0]
            summary.outputs.extend(
                str(path)
                for path in (
                    features_path,
                    feature_marker,
                    polygons_path,
                    polygon_marker,
                    report_data_path,
                    child_path,
                    parent_path,
                    cells_marker,
                    cells_report_path,
                )
            )
            logger.info(
                "nature stages: extract %.1f seconds%s; build %.1f seconds%s; "
                "cells %.1f seconds%s",
                extract_elapsed,
                " (reused)" if extract_reused else "",
                build_elapsed,
                " (reused)" if build_reused else "",
                cells_elapsed,
                " (reused)" if cells_reused else "",
            )
        finally:
            connection.close()


def write_nature_report(root: Path) -> Path:
    """Write the two-state nature report from existing stage outputs."""
    from landgrid.nature.report import write_report

    root = root.resolve()
    config = load_nature_config(root / "config" / "nature.yaml")
    services = load_services_config(root / "config" / "services.yaml")
    inputs = [
        str(root / config.cells_pattern.format(year=year, resolution=resolution))
        for year in sorted(config.snapshots)
        for resolution in services.resolutions_m
    ]
    inputs.extend(
        str(root / services.origin_pattern.format(year=year))
        for year in sorted(config.snapshots)
    )
    with logged_job(
        root / config.log_directory, "nature_report", inputs, threshold=0
    ) as summary:
        destination = write_report(root, config)
        summary.outputs.append(str(destination))
    return destination
