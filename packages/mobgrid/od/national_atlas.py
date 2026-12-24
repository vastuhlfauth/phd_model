"""National and per-area time-only accessibility atlas runs (section 10)."""

from __future__ import annotations

import argparse
import inspect
from collections.abc import Sequence
from dataclasses import replace
from datetime import date
from pathlib import Path
from typing import Literal

import duckdb
from common.areas import area_root, metropolitan_departments, resolve_area
from common.config import load_pilot_config
from common.fileio import replace_with_retry
from common.grid import _CELL_ID_BASE
from landgrid.destinations import (
    load_config as load_destinations_config,
)
from landgrid.nature.config import load_nature_config
from landgrid.services.code_list import load_config as load_services_config

from mobgrid.energy.rates import load_energy_config
from mobgrid.graph.csr import GRAPH_MODES
from mobgrid.layers.gridgraph import (
    checkpoint_matches,
    point_fingerprint,
    write_point_checkpoint,
)
from mobgrid.layers.national_car_trunk import load_config as load_car_config
from mobgrid.layers.national_transit import _check_marker, load_files
from mobgrid.od.compute import (
    RunPaths,
    _fingerprint,
    _load_search_inputs,
    _run_atlas,
)
from mobgrid.od.config import load_od_config
from mobgrid.od.density import build_national_cell_density
from mobgrid.osm.config import load_network_config

AtlasMode = Literal["walk", "bike", "car", "car_nature"]


def _rooted(root: Path, configured: str | Path) -> Path:
    path = Path(configured)
    return path if path.is_absolute() else root / path


def _sql_path(path: Path) -> str:
    return path.resolve().as_posix().replace("'", "''")


def _national_base(
    root: Path, state: int, *, input_root: Path | None = None
) -> Path:
    source_root = input_root or root
    pilot = load_pilot_config(source_root / "config" / "pilot.yaml")
    return root / pilot.paths["base"] / "national" / str(state)


def _site_map_paths(
    root: Path, state: int, *, input_root: Path | None = None
) -> tuple[Path, Path]:
    source_root = input_root or root
    od = load_od_config(source_root / "config" / "od.yaml")
    return tuple(
        _rooted(
            root,
            od.atlas_nature_sites_output_pattern.format(
                state=state, resolution=resolution
            ),
        )
        for resolution in (200, 1000)
    )


def _site_map_fingerprint_inputs(
    root: Path, state: int, *, input_root: Path | None = None
) -> tuple[list[Path], tuple[Path, Path]]:
    source_root = input_root or root
    network = load_network_config(source_root / "config" / "network.yaml")
    nature = load_nature_config(source_root / "config" / "nature.yaml")
    base = _national_base(source_root, state)
    outputs = _site_map_paths(root, state, input_root=source_root)
    points = (
        base / network.gridgraph.points_200m_pattern,
        base / network.gridgraph.points_1000m_pattern,
    )
    point_marker = base / ".national_points.checkpoint.json"
    inputs = [
        source_root / nature.polygons_pattern.format(year=state),
        *points,
        point_marker,
        source_root / "config" / "od.yaml",
        source_root / "config" / "network.yaml",
        source_root / "config" / "nature.yaml",
        source_root / "config" / "destinations.yaml",
        Path(__file__),
    ]
    return inputs, outputs


def _build_site_map(
    connection: duckdb.DuckDBPyConnection,
    point_path: Path,
    polygon_path: Path,
    output: Path,
    resolution_m: int,
    classes: tuple[str, ...],
) -> None:
    """Write (cell_id, class, polygon_id) for boundary-crossed cells, in metres."""
    connection.execute("LOAD spatial")
    connection.execute(f"""
        CREATE OR REPLACE TEMP TABLE _atlas_map_cells AS
        SELECT DISTINCT cell_id,
               cell_id % {_CELL_ID_BASE} AS x,
               cell_id // {_CELL_ID_BASE} AS y
        FROM read_parquet(?)
    """, [str(point_path)])
    duplicates = connection.execute(
        "SELECT count(*) - count(DISTINCT cell_id) "
        "FROM read_parquet(?)",
        [str(point_path)],
    ).fetchone()[0]
    if duplicates:
        raise ValueError(f"national atlas points contain {duplicates} duplicates")
    class_params = ", ".join("?" for _ in classes)
    connection.execute(f"""
        CREATE OR REPLACE TEMP TABLE _atlas_map_boundaries AS
        SELECT class, polygon_id, ST_Boundary(geom) AS geom
        FROM read_parquet(?)
        WHERE class IN ({class_params})
    """, [str(polygon_path), *classes])
    invalid = connection.execute("""
        SELECT count(*) FROM _atlas_map_boundaries
        WHERE class IS NULL OR polygon_id IS NULL OR geom IS NULL OR ST_IsEmpty(geom)
    """).fetchone()[0]
    if invalid:
        raise ValueError(f"{invalid} national atlas nature polygons are invalid")
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(f".{output.name}.tmp")
    connection.execute(f"""
        COPY (
            WITH intersections AS (
                SELECT c.cell_id, c.x, c.y, p.class, p.polygon_id,
                       ST_Intersection(
                           p.geom,
                           ST_MakeEnvelope(
                               c.x * {resolution_m}, c.y * {resolution_m},
                               (c.x + 1) * {resolution_m},
                               (c.y + 1) * {resolution_m}
                           )
                       ) AS geom
                FROM _atlas_map_cells c
                JOIN _atlas_map_boundaries p
                  ON ST_Intersects(
                      p.geom,
                      ST_MakeEnvelope(
                          c.x * {resolution_m}, c.y * {resolution_m},
                          (c.x + 1) * {resolution_m},
                          (c.y + 1) * {resolution_m}
                      )
                  )
            )
            SELECT DISTINCT cell_id, class, polygon_id
            FROM intersections
            WHERE ST_Length(geom) > 0
              AND ST_XMin(geom) <> (x + 1) * {resolution_m}
              AND ST_YMin(geom) <> (y + 1) * {resolution_m}
            ORDER BY cell_id, class, polygon_id
        ) TO '{_sql_path(temporary)}'
        (FORMAT PARQUET, COMPRESSION ZSTD)
    """)
    replace_with_retry(temporary, output)


def prepare(
    state: int,
    *,
    root: Path = Path("."),
    input_root: Path | None = None,
) -> dict[str, Path]:
    """Build national density classes and nature boundary-cell maps."""
    root = root.resolve()
    input_root = (input_root or root).resolve()
    pilot = load_pilot_config(input_root / "config" / "pilot.yaml")
    network = load_network_config(input_root / "config" / "network.yaml")
    destinations = load_destinations_config(
        input_root / "config" / "destinations.yaml"
    )
    nature = load_nature_config(input_root / "config" / "nature.yaml")
    if state not in pilot.years or state not in network.states:
        raise ValueError(f"unsupported atlas state: {state}")
    input_base = _national_base(input_root, state)
    output_base = _national_base(root, state, input_root=input_root)
    _check_marker(
        input_base / ".national_points.checkpoint.json",
        [
            input_base / network.gridgraph.points_200m_pattern,
            input_base / network.gridgraph.points_1000m_pattern,
            input_base / network.gridgraph.points_200m_dropped_pattern,
            input_base / network.gridgraph.points_1000m_dropped_pattern,
        ],
    )
    density_path = build_national_cell_density(
        state, root=root, input_root=input_root
    )
    map_inputs, outputs = _site_map_fingerprint_inputs(
        root, state, input_root=input_root
    )
    missing = [path for path in map_inputs if not path.is_file()]
    if missing:
        raise FileNotFoundError(f"national atlas site-map input missing: {missing[0]}")
    marker = output_base / ".atlas_nature_sites.checkpoint.json"
    fingerprint = point_fingerprint(
        map_inputs, f"national-atlas-sites:{state}".encode()
    )
    if not checkpoint_matches(marker, fingerprint, outputs):
        marker.unlink(missing_ok=True)
        polygon_path = input_root / nature.polygons_pattern.format(year=state)
        if not polygon_path.is_file():
            raise FileNotFoundError(polygon_path)
        with duckdb.connect() as connection:
            for resolution, points_path, output in zip(
                (200, 1000),
                (
                    input_base / network.gridgraph.points_200m_pattern,
                    input_base / network.gridgraph.points_1000m_pattern,
                ),
                outputs,
                strict=True,
            ):
                _build_site_map(
                    connection,
                    points_path,
                    polygon_path,
                    output,
                    resolution,
                    tuple(destinations.nature_classes),
                )
        write_point_checkpoint(marker, fingerprint, outputs)
    return {"cell_density": density_path, "nature_sites_200m": outputs[0],
            "nature_sites_1000m": outputs[1]}


def _check_area_graph(
    root: Path, state: int, department: str, mode: Literal["walk", "bike"]
) -> tuple[Path, Path, Path]:
    pilot = load_pilot_config(root / "config" / "pilot.yaml")
    network = load_network_config(root / "config" / "network.yaml")
    spec = resolve_area(f"d{department}", root)
    area = area_root(spec, root)
    base = area / pilot.paths["base"] / "network" / str(state) / "national"
    interim = area / pilot.paths["interim"] / "network" / str(state) / "national"
    point_path = base / (
        network.gridgraph.points_200m_pattern
        if mode == "walk" else network.gridgraph.points_1000m_pattern
    )
    _check_marker(
        base / "graph" / ".national_graphs.checkpoint.json",
        [
            base / network.gridgraph.points_200m_pattern,
            base / network.gridgraph.points_1000m_pattern,
            *(base / "graph" / f"{mode}.npz" for mode in GRAPH_MODES),
        ],
    )
    if mode == "bike":
        _check_marker(
            interim / network.gridgraph.bike_grid_checkpoint_pattern,
            [
                base / network.gridgraph.bike_grid_edges_pattern,
                base / network.gridgraph.bike_grid_unreached_pattern,
            ],
        )
    return area, base, point_path


def _validate_prepared(
    root: Path,
    state: int,
    resolution_m: int,
    *,
    input_root: Path | None = None,
) -> tuple[Path, Path]:
    input_root = (input_root or root).resolve()
    base = _national_base(root, state, input_root=input_root)
    density = build_national_cell_density(
        state, root=root, input_root=input_root
    )
    map_outputs = _site_map_paths(root, state, input_root=input_root)
    marker = base / ".atlas_nature_sites.checkpoint.json"
    inputs, expected_outputs = _site_map_fingerprint_inputs(
        root, state, input_root=input_root
    )
    missing = [path for path in inputs if not path.is_file()]
    if missing:
        raise FileNotFoundError(f"national atlas site-map input missing: {missing[0]}")
    fingerprint = point_fingerprint(
        inputs, f"national-atlas-sites:{state}".encode()
    )
    if not checkpoint_matches(marker, fingerprint, expected_outputs):
        raise ValueError(
            f"national atlas nature site map is missing or stale; "
            f"run python -m mobgrid.od.national_atlas prepare --state {state}"
        )
    return density, map_outputs[0 if resolution_m == 200 else 1]


def run_area(
    state: int,
    department: str,
    mode: Literal["walk", "bike"],
    *,
    root: Path = Path("."),
    input_root: Path | None = None,
    departments: Sequence[str] | None = None,
    partial_rehearsal: bool = False,
    force: bool = False,
) -> dict[str, object]:
    """Run core-only walk or bike atlas origins on a department halo graph."""
    root = root.resolve()
    input_root = (input_root or root).resolve()
    if partial_rehearsal and (
        input_root == root or not departments or department not in departments
    ):
        raise ValueError(
            "partial area atlas requires separate input/output roots and "
            "a selected department"
        )
    pilot = load_pilot_config(input_root / "config" / "pilot.yaml")
    od = load_od_config(input_root / "config" / "od.yaml")
    network = load_network_config(input_root / "config" / "network.yaml")
    destinations = load_destinations_config(
        input_root / "config" / "destinations.yaml"
    )
    services = load_services_config(input_root / "config" / "services.yaml")
    energy = load_energy_config(input_root / "config" / "energy.yaml")
    if (
        state not in pilot.years
        or state not in od.od_states
        or state not in network.states
        or department not in metropolitan_departments()
    ):
        raise ValueError(f"unsupported atlas area/state: {department} / {state}")
    area, base, points = _check_area_graph(
        input_root, state, department, mode
    )
    input_national = _national_base(input_root, state)
    density, sites = _validate_prepared(
        root, state, 200 if mode == "walk" else 1000,
        input_root=input_root,
    )
    settings = network.gridgraph
    if mode == "walk":
        bike_edges = area / pilot.paths["base"] / "network" / str(state) / "national"
        graph_inputs = [base / "graph" / "foot.npz", points]
        foot_graph = base / "graph" / "foot.npz"
        bike_graph = graph_inputs[0]
        bike_edges_path = bike_edges / settings.bike_grid_edges_pattern
    else:
        foot_graph = None
        bike_graph = base / "graph" / "bike.npz"
        bike_edges_path = base / settings.bike_grid_edges_pattern
        graph_inputs = [
            bike_graph,
            bike_edges_path,
            base / settings.bike_grid_unreached_pattern,
            points,
        ]
    nature = load_nature_config(input_root / "config" / "nature.yaml")
    polygon_path = input_root / nature.polygons_pattern.format(year=state)
    origins_path = input_national / (
        "origins_200m.parquet" if mode == "walk" else "origins_1km.parquet"
    )
    jobs_path = input_national / (
        "jobs_200m.parquet" if mode == "walk" else "jobs_1km.parquet"
    )
    services_path = input_national / (
        "services_200m.parquet" if mode == "walk" else "services_1km.parquet"
    )
    nature_path = input_national / (
        "nature_200m.parquet" if mode == "walk" else "nature_1km.parquet"
    )
    destination_path = input_national / "destinations.parquet"
    paths = RunPaths(
        base=base,
        bike_edges=bike_edges_path,
        bike_graph=bike_graph,
        car_graph=base / "graph" / "not_used.npz",
        car_grid_edges=base / settings.car_grid_edges_pattern,
        car_nodes=base / settings.combined_car_nodes_block5_transit_pattern,
        points=points,
        boundary=destination_path,
        jobs=jobs_path,
        origins=origins_path,
        destinations=destination_path,
        services=services_path,
        nature=nature_path,
        cell_density=density,
        foot_graph=foot_graph,
        nature_polygons=polygon_path,
        nature_sites=sites,
    )
    if not polygon_path.is_file():
        raise FileNotFoundError(polygon_path)
    files = load_files(input_root)
    transit = input_national / files.transit_points_file
    _check_marker(input_national / files.national_transit_checkpoint, [transit])
    point_outputs = [
        input_national / settings.points_200m_pattern,
        input_national / settings.points_1000m_pattern,
        input_national / settings.points_200m_dropped_pattern,
        input_national / settings.points_1000m_dropped_pattern,
    ]
    _check_marker(
        input_national / ".national_points.checkpoint.json", point_outputs
    )
    input_paths = [
        *graph_inputs,
        *point_outputs,
        transit,
        origins_path,
        jobs_path,
        services_path,
        nature_path,
        destination_path,
        density,
        sites,
        polygon_path,
        input_root / "config" / "od.yaml",
        input_root / "config" / "network.yaml",
        input_root / "config" / "energy.yaml",
        input_root / "config" / "destinations.yaml",
        input_root / "config" / "services.yaml",
        input_root / "config" / "pilot.yaml",
        Path(inspect.getfile(_load_search_inputs)),
        Path(__file__),
    ]
    fingerprint = _fingerprint(
        tuple(input_paths),
        state=state,
        area=f"d{department}:baseline:{mode}",
        mode=mode,
        period="free_flow",
        cutoff_s=od.cutoff_s_by_mode[mode],
        config=od,
    )
    resolution = 200 if mode == "walk" else 1000
    with duckdb.connect() as connection:
        inputs = _load_search_inputs(
            connection,
            paths,
            state,
            mode,
            od,
            destinations,
            services,
            destinations.scenario,
            resolution,
            time_only=True,
            core_only=True,
        )
        output = (
            root / od.atlas_results_directory
            / f"state={state}" / f"scenario={od.od_scenario}"
            / f"mode={mode}" / f"area=d{department}"
        )
        result = _run_atlas(
            connection,
            inputs,
            paths,
            root=root,
            state=state,
            area=f"d{department}",
            mode=mode,
            resolution_m=resolution,
            od_config=od,
            destination_config=destinations,
            service_config=services,
            energy_config=energy,
            period=None,
            atlas_fingerprint=fingerprint,
            output_directory=output,
            force=force,
        )
    scope = (
        f"partial rehearsal ({', '.join(f'd{code}' for code in departments)})"
        if partial_rehearsal else None
    )
    _write_area_summary(root, state, department, mode, result, scope=scope)
    return result


def _write_partial_origin_filter(
    root: Path,
    input_root: Path,
    state: int,
    departments: Sequence[str],
    network,
) -> Path:
    """Checkpoint selected resident core cells for a partial car atlas."""
    pilot = load_pilot_config(input_root / "config" / "pilot.yaml")
    settings = network.gridgraph
    point_paths = [
        area_root(resolve_area(f"d{code}", input_root), input_root)
        / pilot.paths["base"] / "network" / str(state) / "national"
        / settings.points_1000m_pattern
        for code in departments
    ]
    missing = [path for path in point_paths if not path.is_file()]
    if missing:
        raise FileNotFoundError(f"partial atlas point input missing: {missing[0]}")
    output = (
        root / pilot.paths["interim"] / "national_rehearsal" / str(state)
        / "origin_cells_1km.parquet"
    )
    marker = output.with_name(".origin_cells.checkpoint.json")
    inputs = [
        *point_paths,
        input_root / "config" / "network.yaml",
        input_root / "config" / "pilot.yaml",
    ]
    fingerprint = point_fingerprint(
        inputs,
        f"partial-atlas-origins:{state}:{','.join(departments)}".encode(),
    )
    if checkpoint_matches(marker, fingerprint, [output]):
        return output
    output.parent.mkdir(parents=True, exist_ok=True)
    paths_sql = ", ".join(f"'{_sql_path(path)}'" for path in point_paths)
    temporary = output.with_name(f".{output.name}.tmp")
    with duckdb.connect() as connection:
        connection.execute(f"""
            COPY (
                SELECT DISTINCT cell_id
                FROM read_parquet([{paths_sql}], union_by_name=true)
                WHERE core AND residents AND node_id IS NOT NULL
                  AND role = 'destination'
                ORDER BY cell_id
            ) TO '{_sql_path(temporary)}'
            (FORMAT PARQUET, COMPRESSION ZSTD)
        """)
    replace_with_retry(temporary, output)
    write_point_checkpoint(marker, fingerprint, [output])
    return output


def run_national(
    state: int,
    mode: Literal["car", "car_nature"],
    *,
    root: Path = Path("."),
    input_root: Path | None = None,
    departments: Sequence[str] | None = None,
    partial_rehearsal: bool = False,
    scenario: Literal["baseline", "cap45"] = "baseline",
    force: bool = False,
) -> dict[str, object]:
    """Run national car metrics, including long-distance baseline nature."""
    root = root.resolve()
    input_root = (input_root or root).resolve()
    if partial_rehearsal and (
        input_root == root or not departments
    ):
        raise ValueError(
            "partial national atlas requires separate input/output roots "
            "and selected departments"
        )
    if not partial_rehearsal and departments is not None:
        raise ValueError("department filtering is only available in partial rehearsal")
    pilot = load_pilot_config(input_root / "config" / "pilot.yaml")
    od = load_od_config(input_root / "config" / "od.yaml")
    network = load_network_config(input_root / "config" / "network.yaml")
    destinations = load_destinations_config(
        input_root / "config" / "destinations.yaml"
    )
    services = load_services_config(input_root / "config" / "services.yaml")
    energy = load_energy_config(input_root / "config" / "energy.yaml")
    if (
        state not in pilot.years
        or state not in od.od_states
        or state not in network.states
    ):
        raise ValueError(f"unsupported national atlas state: {state}")
    if scenario not in ("baseline", "cap45") or (
        scenario == "cap45" and mode != "car"
    ):
        raise ValueError("cap45 national atlas supports only car metrics")
    national = _national_base(root, state, input_root=input_root)
    input_national = _national_base(input_root, state)
    density, sites = _validate_prepared(
        root, state, 1000, input_root=input_root
    )
    settings = network.gridgraph
    points = input_national / settings.points_1000m_pattern
    car_base = (
        national if scenario == "baseline" else national / "scenario=cap45"
    )
    if scenario == "cap45":
        from mobgrid.layers.cap45_pipeline import validate_cap45_layers
        from mobgrid.layers.national_car_graph import (
            validate_cap45_national_graph,
        )

        for department in (
            metropolitan_departments() if departments is None else departments
        ):
            area_root_path = area_root(
                resolve_area(f"d{department}", input_root), input_root
            )
            validate_cap45_layers(area_root_path, state, "national")
        validate_cap45_national_graph(root, state, input_root=input_root)
    car_config = load_car_config(input_root)
    graph_path = car_base / car_config.graph_file
    nodes_path = car_base / car_config.graph_nodes_file
    graph_marker = car_base / car_config.graph_checkpoint
    _check_marker(
        graph_marker,
        [graph_path, nodes_path, car_base / car_config.components_file],
    )
    files = load_files(input_root)
    transit = input_national / files.transit_points_file
    _check_marker(input_national / files.national_transit_checkpoint, [transit])
    _check_marker(
        input_national / ".national_points.checkpoint.json",
        [
            input_national / settings.points_200m_pattern,
            input_national / settings.points_1000m_pattern,
            input_national / settings.points_200m_dropped_pattern,
            input_national / settings.points_1000m_dropped_pattern,
        ],
    )
    nature = load_nature_config(input_root / "config" / "nature.yaml")
    polygon_path = input_root / nature.polygons_pattern.format(year=state)
    paths = RunPaths(
        base=car_base,
        bike_edges=car_base / settings.bike_grid_edges_pattern,
        bike_graph=car_base / "graph" / "bike.npz",
        car_graph=graph_path,
        car_grid_edges=car_base / settings.car_grid_edges_pattern,
        car_nodes=nodes_path,
        points=points,
        boundary=input_national / "destinations.parquet",
        jobs=input_national / "jobs_1km.parquet",
        origins=input_national / "origins_1km.parquet",
        destinations=input_national / "destinations.parquet",
        services=input_national / "services_1km.parquet",
        nature=input_national / "nature_1km.parquet",
        cell_density=density,
        nature_polygons=polygon_path,
        nature_sites=sites,
    )
    if partial_rehearsal:
        paths = replace(
            paths,
            origin_filter=_write_partial_origin_filter(
                root, input_root, state, departments, network
            ),
        )
    classes = (
        ("forest", "sea_beach", "park")
        if mode == "car_nature" else tuple(destinations.nature_classes)
    )
    output_mode = mode
    period = od.atlas_car_period
    area_scope = (
        f"partial:{','.join(departments)}" if partial_rehearsal else "all"
    )
    input_paths = [
        graph_path,
        nodes_path,
        points,
        transit,
        paths.origins,
        paths.jobs,
        paths.destinations,
        paths.services,
        paths.nature,
        *(() if paths.origin_filter is None else (paths.origin_filter,)),
        density,
        sites,
        polygon_path,
        graph_marker,
        input_root / "config" / "od.yaml",
        input_root / "config" / "network.yaml",
        input_root / "config" / "energy.yaml",
        input_root / "config" / "destinations.yaml",
        input_root / "config" / "services.yaml",
        input_root / "config" / "pilot.yaml",
        Path(inspect.getfile(_load_search_inputs)),
        Path(__file__),
    ]
    fingerprint = _fingerprint(
        tuple(input_paths),
        state=state,
        area=f"national:{scenario}:{output_mode}:{area_scope}",
        mode="car",
        period=period,
        cutoff_s=od.cutoff_s_by_mode["car"],
        config=od,
    )
    with duckdb.connect() as connection:
        inputs = _load_search_inputs(
            connection,
            paths,
            state,
            "car",
            od,
            destinations,
            services,
            destinations.scenario,
            1000,
            time_only=True,
            core_only=True,
        )
        output = (
            root / od.atlas_results_directory
            / f"state={state}" / f"scenario={scenario}"
            / f"mode={output_mode}"
        )
        result = _run_atlas(
            connection,
            inputs,
            paths,
            root=root,
            state=state,
            area="national",
            mode="car",
            resolution_m=1000,
            od_config=od,
            destination_config=destinations,
            service_config=services,
            energy_config=energy,
            period=period,
            scenario=scenario,
            atlas_fingerprint=fingerprint,
            output_directory=output,
            output_mode=output_mode,
            nature_classes=classes,
            include_opportunities=mode != "car_nature",
            force=force,
        )
    scope = (
        f"partial rehearsal ({', '.join(f'd{code}' for code in departments)})"
        if partial_rehearsal else None
    )
    _write_national_summary(root, state, output_mode, result, scope=scope)
    return result


def assemble_area_atlas(
    state: int,
    mode: Literal["walk", "bike"],
    *,
    root: Path = Path("."),
    input_root: Path | None = None,
    departments: Sequence[str] | None = None,
    partial_rehearsal: bool = False,
) -> Path:
    """Union area atlas rows and require exact national resident-cell coverage."""
    root = root.resolve()
    input_root = (input_root or root).resolve()
    if partial_rehearsal and (
        input_root == root or not departments
    ):
        raise ValueError(
            "partial atlas assembly requires separate input/output roots "
            "and selected departments"
        )
    if not partial_rehearsal and departments is not None:
        raise ValueError("department filtering is only available in partial rehearsal")
    pilot = load_pilot_config(input_root / "config" / "pilot.yaml")
    od = load_od_config(input_root / "config" / "od.yaml")
    network = load_network_config(input_root / "config" / "network.yaml")
    if state not in pilot.years or mode not in ("walk", "bike"):
        raise ValueError(f"unsupported area atlas assembly: {state} / {mode}")
    national = _national_base(input_root, state)
    resolution = 200 if mode == "walk" else 1000
    origins = national / f"origins_{'200m' if resolution == 200 else '1km'}.parquet"
    points = national / (
        network.gridgraph.points_200m_pattern
        if resolution == 200 else network.gridgraph.points_1000m_pattern
    )
    node_name = "node_id" if mode == "walk" else "bike_node_id"
    codes = tuple(
        departments if partial_rehearsal else metropolitan_departments()
    )
    files = [
        root / od.atlas_results_directory / f"state={state}"
        / f"scenario={od.od_scenario}" / f"mode={mode}"
        / f"area=d{code}" / "atlas.parquet"
        for code in codes
    ]
    point_paths = [
        area_root(resolve_area(f"d{code}", input_root), input_root)
        / pilot.paths["base"] / "network" / str(state) / "national"
        / network.gridgraph.points_200m_pattern
        if mode == "walk" else
        area_root(resolve_area(f"d{code}", input_root), input_root)
        / pilot.paths["base"] / "network" / str(state) / "national"
        / network.gridgraph.points_1000m_pattern
        for code in codes
    ] if partial_rehearsal else []
    missing = [
        path for path in (origins, points, *files, *point_paths)
        if not path.is_file()
    ]
    if missing:
        raise FileNotFoundError(f"area atlas assembly input missing: {missing[0]}")
    output = (
        root / od.atlas_results_directory / f"state={state}"
        / f"scenario={od.od_scenario}" / f"mode={mode}" / "atlas.parquet"
    )
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_suffix(".tmp.parquet")
    file_list = ", ".join(f"'{_sql_path(path)}'" for path in files)
    partial_points = ", ".join(f"'{_sql_path(path)}'" for path in point_paths)
    population_column = "ind" if mode == "walk" else "individuals"
    with duckdb.connect() as connection:
        if partial_rehearsal:
            missing_origins = connection.execute(f"""
                SELECT count(*) FROM read_parquet([{partial_points}],
                                                   union_by_name=true) p
                JOIN read_parquet(?) o
                  USING (cell_id)
                WHERE o.{population_column} > 0
                  AND p.core AND p.residents AND p.{node_name} IS NULL
            """, [str(origins)]).fetchone()[0]
        else:
            missing_origins = connection.execute(f"""
                SELECT count(*) FROM read_parquet(?) o
                LEFT JOIN read_parquet(?) p USING (cell_id)
                WHERE o.{population_column} > 0
                  AND (p.cell_id IS NULL OR p.{node_name} IS NULL)
            """, [str(origins), str(points)]).fetchone()[0]
        if missing_origins:
            raise ValueError(
                f"{missing_origins} inhabited national {mode} cells lack graph points"
            )
        duplicate_rows = connection.execute(f"""
            SELECT count(*) FROM (
                SELECT origin_cell FROM read_parquet([{file_list}], union_by_name=true)
                GROUP BY origin_cell HAVING count(*) > 1
            )
        """).fetchone()[0]
        if duplicate_rows:
            raise ValueError(f"area atlas has {duplicate_rows} duplicate origins")
        expected_source = (
            f"read_parquet([{partial_points}], union_by_name=true)"
            if partial_rehearsal else "read_parquet(?)"
        )
        expected_predicate = (
            f"p.core AND p.residents AND p.{node_name} IS NOT NULL"
            if partial_rehearsal else f"p.{node_name} IS NOT NULL"
        )
        expected_parameters = (
            [str(origins)] if partial_rehearsal
            else [str(origins), str(points)]
        )
        origin_diff = connection.execute(f"""
            WITH actual AS (
                SELECT origin_cell FROM read_parquet([{file_list}], union_by_name=true)
            ), expected AS (
                SELECT o.cell_id
                FROM read_parquet(?) o
                JOIN {expected_source} p USING (cell_id)
                WHERE o.{population_column} > 0 AND {expected_predicate}
            )
            SELECT
                (SELECT count(*) FROM expected e
                 ANTI JOIN actual a ON a.origin_cell = e.cell_id),
                (SELECT count(*) FROM actual a
                 ANTI JOIN expected e ON e.cell_id = a.origin_cell)
        """, expected_parameters).fetchone()
        if any(origin_diff):
            raise ValueError(
                f"area atlas origin coverage differs from national points: "
                f"missing={origin_diff[0]}, unexpected={origin_diff[1]}"
            )
        connection.execute(f"""
            COPY (
                SELECT * FROM read_parquet([{file_list}], union_by_name=true)
                ORDER BY origin_cell
            ) TO '{_sql_path(temporary)}'
            (FORMAT PARQUET, COMPRESSION ZSTD)
        """)
    replace_with_retry(temporary, output)
    if partial_rehearsal:
        output.with_suffix(".scope.md").write_text(
            f"# Partial atlas assembly\n\n"
            f"- State: {state}\n- Mode: {mode}\n"
            f"- Departments: {', '.join(f'd{code}' for code in codes)}\n"
            f"- Source root: `{input_root}`\n- Output: `{output}`\n",
            encoding="utf-8",
        )
    return output


def _write_area_summary(
    root: Path,
    state: int,
    department: str,
    mode: str,
    result: dict[str, object],
    *,
    scope: str | None = None,
) -> Path:
    path = (
        root / "logs"
        / f"{date.today()}_national_atlas_{state}_{department}_{mode}_summary.md"
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "\n".join([
            f"# National atlas: {state}, d{department}, {mode}",
            "",
            f"- Status: {result['status']}",
            *([f"- Scope: {scope}"] if scope is not None else []),
            f"- Core origins: {result['origins']:,}",
            f"- Search time: {result['search_elapsed_s']:.3f} s",
            f"- Search time per origin: {result['search_ms_per_origin']:.3f} ms",
            f"- Output: `{result['output']}`",
            f"- Null nearest by type: `{result['null_nearest']}`",
            f"- Null nature nearest: `{result['null_nature_nearest']}`",
            "",
        ]),
        encoding="utf-8",
    )
    return path


def _write_national_summary(
    root: Path,
    state: int,
    mode: str,
    result: dict[str, object],
    *,
    scope: str | None = None,
) -> Path:
    path = root / "logs" / (
        f"{date.today()}_national_atlas_{state}_{mode}_summary.md"
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "\n".join([
            f"# National atlas: {state}, {mode}",
            "",
            f"- Status: {result['status']}",
            *([f"- Scope: {scope}"] if scope is not None else []),
            f"- Core origins: {result['origins']:,}",
            f"- Search time: {result['search_elapsed_s']:.3f} s",
            f"- Search time per origin: {result['search_ms_per_origin']:.3f} ms",
            f"- Output: `{result['output']}`",
            f"- Null nearest by type: `{result['null_nearest']}`",
            f"- Null nature nearest: `{result['null_nature_nearest']}`",
            "",
        ]),
        encoding="utf-8",
    )
    return path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    prepare_parser = commands.add_parser("prepare")
    prepare_parser.add_argument("--state", type=int, required=True)
    area_parser = commands.add_parser("area")
    area_parser.add_argument("--state", type=int, required=True)
    area_parser.add_argument("--department", required=True)
    area_parser.add_argument("--mode", choices=("walk", "bike"), required=True)
    area_parser.add_argument("--root", type=Path, default=Path.cwd())
    area_parser.add_argument("--force", action="store_true")
    national_parser = commands.add_parser("national")
    national_parser.add_argument("--state", type=int, required=True)
    national_parser.add_argument("--mode", choices=("car", "car_nature"), required=True)
    national_parser.add_argument(
        "--scenario", choices=("baseline", "cap45"), default="baseline"
    )
    national_parser.add_argument("--root", type=Path, default=Path.cwd())
    national_parser.add_argument("--force", action="store_true")
    assemble_parser = commands.add_parser("assemble")
    assemble_parser.add_argument("--state", type=int, required=True)
    assemble_parser.add_argument("--mode", choices=("walk", "bike"), required=True)
    assemble_parser.add_argument("--root", type=Path, default=Path.cwd())
    args = parser.parse_args(argv)
    if args.command == "prepare":
        result = prepare(args.state)
        for name, path in result.items():
            print(f"{name}: {path}")
    elif args.command == "area":
        department = args.department.removeprefix("d")
        result = run_area(
            args.state, department, args.mode, root=args.root, force=args.force
        )
        print(f"Completed {args.mode} atlas: {result['output']}")
    elif args.command == "national":
        result = run_national(
            args.state,
            args.mode,
            root=args.root,
            scenario=args.scenario,
            force=args.force,
        )
        print(f"Completed {args.mode} atlas: {result['output']}")
    else:
        result = assemble_area_atlas(args.state, args.mode, root=args.root)
        print(f"Assembled {args.mode} atlas: {result}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
