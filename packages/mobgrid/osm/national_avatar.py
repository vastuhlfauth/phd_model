"""National AVATAR downloads, owned station matches and peak models (section 12)."""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import tempfile
import time
from collections.abc import Sequence
from datetime import date
from pathlib import Path

import duckdb
import httpx
import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq
import shapely
import yaml
from common.areas import area_root, metropolitan_departments, resolve_area
from common.config import load_pilot_config
from common.duckdb_io import open_connection
from common.fileio import replace_with_retry
from pydantic import BaseModel, ConfigDict, Field, model_validator

from mobgrid.osm import (
    avatar,
    avatar_factors,
    national_radar_prepare,
    national_speed_fit,
    radar_speeds,
    speed_features,
    speed_fit,
)
from mobgrid.osm.config import AvatarConfig, NetworkConfig, load_network_config
from mobgrid.osm.costs import _file_signature, _prepare_unfitted_costs
from mobgrid.osm.speeds import _sql_text

logger = logging.getLogger(__name__)


class _Warnings(logging.Handler):
    def __init__(self) -> None:
        super().__init__(level=logging.WARNING)
        self.messages: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.messages.append(record.getMessage())


class NationalAvatarConfig(BaseModel):
    """National storage, bounded table work and local school calendars."""

    model_config = ConfigDict(extra="forbid")
    departments_path: Path
    raw_directory: Path
    output_directory: Path
    report_path: Path
    log_directory: Path
    memory_gb: int = Field(gt=0)
    threads: int = Field(gt=0)
    activity_subset_margin_m: int = Field(gt=0)
    school_zones: dict[str, list[str]]

    @model_validator(mode="after")
    def validate_zones(self) -> NationalAvatarConfig:
        departments = [d for group in self.school_zones.values() for d in group]
        if (
            len(departments) != len(set(departments))
            or set(departments) != set(metropolitan_departments())
            or set(self.school_zones) != {"Zone A", "Zone B", "Zone C", "Corse"}
        ):
            raise ValueError("school zones must cover all 96 departments exactly once")
        return self


def _write_json(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".part")
    temporary.write_text(
        json.dumps(payload, indent=2, sort_keys=True, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    replace_with_retry(temporary, path)


def _write_table(table: pa.Table, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp.parquet")
    pq.write_table(table, temporary)
    replace_with_retry(temporary, path)


def fetch_operators(
    client: httpx.Client,
    cfg: AvatarConfig,
    cache: Path,
    limiter: avatar.RateLimiter,
) -> list[dict]:
    """Cache one complete catalogue snapshot, sharing the five/minute limiter."""
    if cache.is_file():
        payload = json.loads(cache.read_text("utf-8"))
    else:
        limiter.wait()
        response = client.get(
            cfg.api_url.rstrip("/") + "/operators",
            params={"limit": "0", "include_count_points": "true"},
        )
        response.raise_for_status()
        payload = response.json()
    if (
        not isinstance(payload, list)
        or not payload
        or any(
            not isinstance(row, dict)
            or not isinstance(row.get("id"), int)
            or not isinstance(row.get("count_points"), list)
            for row in payload
        )
    ):
        raise ValueError("invalid AVATAR operators catalogue")
    ids = [row["id"] for row in payload]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate AVATAR operator identifiers")
    if not cache.is_file():
        _write_json(cache, payload)
    return payload


def assign_station_owners(
    con: duckdb.DuckDBPyConnection,
    stations: pa.Table,
    departments: Path,
) -> pa.Table:
    """Assign each EPSG:3035 point to one core; boundary ties use the first code."""
    con.execute("LOAD spatial")
    con.register("_national_avatar_points", stations)
    invalid, duplicates = con.execute("""
        SELECT count(*) FILTER (WHERE count_point_id IS NULL
            OR x_3035 IS NULL OR y_3035 IS NULL
            OR NOT isfinite(x_3035) OR NOT isfinite(y_3035)),
            count(*) - count(DISTINCT count_point_id)
        FROM _national_avatar_points
    """).fetchone()
    if invalid or duplicates:
        raise ValueError("invalid or duplicate AVATAR point coordinates/identifiers")
    invalid_cores = con.execute(
        """
        SELECT count(*) FILTER (WHERE departement IS NULL OR geom_wkb IS NULL)
            + count(*) - count(DISTINCT departement)
        FROM read_parquet(?)
    """,
        [str(departments)],
    ).fetchone()[0]
    if invalid_cores:
        raise ValueError("invalid department partition")
    return con.execute(
        """
        SELECT p.*, d.departement AS department FROM _national_avatar_points p
        LEFT JOIN (
            SELECT * FROM read_parquet(?)
            WHERE departement IN (SELECT unnest(?))
        ) d
          ON ST_Covers(ST_GeomFromWKB(d.geom_wkb), ST_Point(p.x_3035,p.y_3035))
        QUALIFY row_number() OVER (
            PARTITION BY p.count_point_id ORDER BY d.departement
        ) = 1 ORDER BY p.count_point_id
    """,
        [str(departments), list(metropolitan_departments())],
    ).to_arrow_table()


def prepare_stations(
    con: duckdb.DuckDBPyConnection,
    operators: list[dict],
    departments: Path,
    output: Path,
    cfg: AvatarConfig,
) -> pa.Table:
    """Preserve pilot directions and namespace sites before national ownership."""
    con.execute("LOAD spatial")
    bounds = con.execute(
        """
        SELECT min(ST_XMin(ST_GeomFromWKB(geom_wkb))),
               min(ST_YMin(ST_GeomFromWKB(geom_wkb))),
               max(ST_XMax(ST_GeomFromWKB(geom_wkb))),
               max(ST_YMax(ST_GeomFromWKB(geom_wkb))) FROM read_parquet(?)
        WHERE departement IN (SELECT unnest(?))
    """,
        [str(departments), list(metropolitan_departments())],
    ).fetchone()
    if any(value is None for value in bounds):
        raise ValueError("department partition has no bounds")
    tables = []
    catalogue_count = 0
    for operator in operators:
        points = operator["count_points"]
        catalogue_count += len(points)
        table = avatar.station_table(
            con,
            points,
            shapely.box(*bounds),
            cfg.bearing_half_window_m,
        )
        names = [
            f"{operator['id']}:{row['station_name'] or row['count_point_id']}"
            for row in table.to_pylist()
        ]
        table = table.set_column(
            table.schema.get_field_index("station_name"),
            "station_name",
            pa.array(names, type=pa.string()),
        )
        tables.append(
            table.append_column(
                "operator_id",
                pa.array([operator["id"]] * len(table), type=pa.int64()),
            )
        )
    owned = assign_station_owners(con, pa.concat_tables(tables), departments)
    inside = owned.filter(pc.is_valid(owned["department"]))
    excluded = catalogue_count - len(inside)
    if excluded:
        logger.warning(
            "%d catalogue points outside metropolitan cores/unlocated", excluded
        )
    if not len(inside):
        raise ValueError("no AVATAR count points in metropolitan department cores")
    _write_table(inside, output)
    return inside


def estimate_download(
    cfg: AvatarConfig,
    station_ids: Sequence[int],
    raw_dir: Path,
) -> dict[str, int | float]:
    """Return request counts and rate-limited hours, excluding transfer/retries."""
    plan = avatar.plan_downloads(cfg, station_ids, raw_dir)
    remaining = sum(
        not avatar._download_complete(p, params) for _, _, params, p in plan
    )
    return {
        "station_count": len(set(station_ids)),
        "planned": len(plan),
        "remaining": remaining,
        "minimum_hours": remaining
        * avatar.RateLimiter(cfg.requests_per_minute).interval
        / 3600,
    }


def match_owned_stations(
    *,
    owned: pa.Table,
    department: str,
    edges: pa.Table,
    geometries: np.ndarray,
    cfg: AvatarConfig,
) -> pa.Table:
    """Match owned points on the full core-plus-halo network with pilot rules."""
    selected = owned.filter(pc.equal(owned["department"], department))
    matched = avatar.match_stations(
        selected,
        edges,
        geometries,
        max_distance_m=cfg.match_distance_m,
        max_bearing_difference_deg=cfg.max_bearing_difference_deg,
        half_window_m=cfg.bearing_half_window_m,
        positional_max_distance_m=cfg.positional_max_distance_m,
        positional_min_distance_ratio=cfg.positional_min_distance_ratio,
    )
    return matched.append_column(
        "department",
        pa.array([department] * len(matched), type=pa.string()),
    )


def build_zone_calendar(
    cfg: AvatarConfig,
    school_path: Path,
    public: set[date],
    zone: str,
) -> pa.Table:
    """Use the local school zone (including Corse), retaining pilot day types."""
    school = avatar_factors.parse_school_holiday_csv(
        school_path,
        zone=zone,
        location=None,
    )
    if not any(cfg.period_start <= day <= cfg.period_end for day in school):
        raise ValueError(f"school calendar has no measured-period holidays for {zone}")
    return avatar_factors.build_calendar(
        cfg.period_start,
        cfg.period_end,
        school_holidays=school,
        public_holidays=public,
    )


def _model_summary(
    candidates: pa.Table,
    model: dict,
    department: str | None = None,
) -> list[str]:
    lines = []
    for key, fitted in sorted(model["models"].items()):
        period, day_type = key.split("|")
        subset = [
            r
            for r in candidates.to_pylist()
            if r["period"] == period and r["day_type"] == day_type
        ]
        predictions = fitted["out_of_fold_predictions"]
        if len(predictions) != len(subset) or any(p is None for p in predictions):
            raise ValueError(f"incomplete out-of-fold predictions for {key}")
        selected = [
            (row, prediction)
            for row, prediction in zip(subset, predictions, strict=True)
            if department is None or row["department"] == department
        ]
        if not selected:
            continue
        observed = np.array([r["factor"] for r, _ in selected])
        predicted = np.array([p for _, p in selected])
        smear = fitted["duan_smearing_factor"]
        error = np.median(np.abs(predicted - observed) / observed) * 100
        lines.append(
            f"| {period} | {day_type} | {len(selected)} | {observed.mean():.3f} "
            f"| {predicted.mean():.3f} | {(predicted * smear).mean():.3f} "
            f"| {smear:.3f} | {error:.3f} |"
        )
    return lines


def fit_and_report(
    candidates: pa.Table,
    network: NetworkConfig,
    model_path: Path,
    report_path: Path,
    *,
    pilot_model: dict | None,
    pilot_factors: pa.Table | None,
) -> dict:
    """Fit once nationally with unchanged site CV, features and Duan smearing."""
    rows = candidates.to_pylist()
    keys = [(r["count_point_id"], r["period"], r["day_type"]) for r in rows]
    if len(keys) != len(set(keys)):
        raise ValueError("duplicate national station-period-day-type targets")
    if not rows or any(
        not np.isfinite(r["factor"])
        or r["factor"] < 1
        or not r["station_name"]
        or r["department"] not in metropolitan_departments()
        for r in rows
    ):
        raise ValueError("invalid national peak-model targets")
    fit_cfg = network.radar_speeds.fit
    fit = avatar_factors.fit_peak_factor_models(
        candidates,
        cv_folds=fit_cfg.cv_folds,
        stopping_percentage_points=fit_cfg.min_error_reduction_percentage_points,
    )
    cfg = network.avatar
    periods = avatar_factors.model_periods(network.radar_speeds.peak_periods)
    if cfg is None:
        raise ValueError("national fit requires avatar configuration")
    expected = {
        f"{period}|{day_type}"
        for period in ("AM peak", "PM peak", "interpeak")
        for day_type in ("school-term-weekday", "school-holiday-weekday")
    }
    if set(fit["models"]) != expected:
        raise ValueError(
            "national fit is missing one of the six period/day-type models"
        )
    model = {
        **fit,
        "status": "fitted",
        "provisional": False,
        "reference": "b",
        "floor": 1.0,
        "periods": list(periods),
        "interpeak": [periods[0][1], periods[1][0]],
        "measurement_period": [
            cfg.period_start.isoformat(),
            cfg.period_end.isoformat(),
        ],
        "network_state": cfg.state,
        "applies_to_states": list(network.states),
    }
    header = [
        "| Period | Day type | Stations | Mean observed | Mean OOF predicted | "
        "Mean OOF with Duan | Duan | OOF relative error (%) |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    lines = [
        "# National AVATAR peak model (section 12)",
        "",
        "Same estimator, candidate features, site folds and Duan rule as Gironde.",
        f"Measured {cfg.period_start} to {cfg.period_end}; "
        "one model applies to both states.",
        "",
        "## national out-of-fold results",
        "",
        *header,
        *_model_summary(candidates, model),
        "",
        "## National fit on Gironde stations",
        "",
        *header,
        *_model_summary(candidates, model, cfg.department),
        "",
        "## Gironde pilot comparison",
        "",
    ]
    if pilot_model is None:
        logger.warning("Gironde peak model unavailable for comparison")
        lines.append("Gironde pilot model unavailable; no comparison invented.")
    else:
        lines.extend(header)
        for key, fitted in sorted(pilot_model["models"].items()):
            period, day_type = key.split("|")
            predictions = [
                p for p in fitted["out_of_fold_predictions"] if p is not None
            ]
            observed_rows = [
                r
                for r in (
                    pilot_factors.to_pylist() if pilot_factors is not None else []
                )
                if r["period"] == period and r["day_type"] == day_type
            ]
            observed = (
                f"{np.mean([r['factor'] for r in observed_rows]):.3f}"
                if len(observed_rows) == len(predictions) and observed_rows
                else "unavailable"
            )
            predicted = f"{np.mean(predictions):.3f}" if predictions else "unavailable"
            smear = fitted["duan_smearing_factor"]
            smeared = (
                f"{np.mean(predictions) * smear:.3f}" if predictions else "unavailable"
            )
            lines.append(
                f"| {period} | {day_type} | {len(predictions)} | {observed} "
                f"| {predicted} | {smeared} | {smear:.3f} "
                f"| {fitted['heldout_error_percent']:.3f} |"
            )
    json_models = {}
    for key, fitted in model["models"].items():
        steps = []
        for step in fitted["selection_steps"]:
            trials = []
            for trial in step["trials"]:
                if not np.isfinite(trial["heldout_error_percent"]):
                    logger.warning(
                        "%s: non-estimable selection trial %s",
                        key,
                        trial["candidate"],
                    )
                    trial = {**trial, "heldout_error_percent": None}
                trials.append(trial)
            steps.append({**step, "trials": trials})
        json_models[key] = {**fitted, "selection_steps": steps}
    _write_json(model_path, {**model, "models": json_models})
    report_path.parent.mkdir(parents=True, exist_ok=True)
    temporary_report = report_path.with_name(report_path.name + ".part")
    temporary_report.write_text("\n".join(lines) + "\n", encoding="utf-8")
    replace_with_retry(temporary_report, report_path)
    return model


def select_peak_model(national: Path, pilot: Path) -> tuple[Path, bool]:
    """Select the national fit, or explicitly provisional Gironde until ready."""
    path = national if national.is_file() else pilot
    model = json.loads(path.read_text("utf-8"))
    if model.get("status") != "fitted" or not isinstance(model.get("models"), dict):
        raise ValueError(f"invalid peak model: {path}")
    provisional = path == pilot
    if provisional:
        logger.warning(
            "national AVATAR model not ready: provisional Gironde model %s", pilot
        )
    return path, provisional


def _area_network(root: Path, base: Path, department: str, state: int) -> Path:
    area = area_root(resolve_area(f"d{department}", root), root)
    return area / base / "network" / str(state) / "national"


def _signature(
    paths: list[Path],
    network: NetworkConfig,
    settings: NationalAvatarConfig,
) -> dict[str, object]:
    for path in paths:
        if not path.is_file():
            raise FileNotFoundError(path)
    return {
        "inputs": [_file_signature(p) for p in paths],
        "network": network.model_dump(mode="json"),
        "national": settings.model_dump(mode="json"),
        "logic": {
            m.__name__: hashlib.sha256(Path(m.__file__).read_bytes()).hexdigest()
            for m in (avatar, avatar_factors, speed_features, speed_fit)
        },
        "orchestration": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
    }


def _copy_query(
    con: duckdb.DuckDBPyConnection,
    query: str,
    parameters: list[object],
    output: Path,
) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_suffix(".tmp.parquet")
    con.execute(
        f"COPY ({query}) TO {_sql_text(str(temporary))} "
        "(FORMAT PARQUET, COMPRESSION ZSTD)",
        parameters,
    )
    replace_with_retry(temporary, output)


def _resume_failed_copy(output: Path, signature: dict[str, object]) -> None:
    """Refresh only the interrupted pre-COPY-fix signature; rebuild its output."""
    pending = output.with_suffix(".pending.json")
    if not pending.is_file() or output.with_suffix(".checkpoint.json").exists():
        return
    old = json.loads(pending.read_text(encoding="utf-8"))
    if old.get("orchestration") != (
        "ff478b701373b65371367467c7490b9cc5e9919ee236f682b85d484e6fee15cd"
    ):
        return
    if {**old, "orchestration": signature["orchestration"]} == signature:
        logger.info("resuming interrupted COPY stage with corrected target: %s", output)
        _write_json(pending, signature)


def _area_periods(
    con: duckdb.DuckDBPyConnection,
    *,
    measures: Path,
    matches: pa.Table,
    stations: pa.Table,
    calendar: pa.Table,
    output: Path,
    network: NetworkConfig,
    signature: dict[str, object],
) -> pa.Table:
    """Checkpoint quality-filtered references and station-period targets (12)."""
    cfg = network.avatar
    if cfg is None or cfg.peak_factors is None:
        raise ValueError("national periods require avatar.peak_factors")
    references_path = output / avatar_factors.REFERENCES_FILE
    signature = {**signature, "measures": _file_signature(measures)}
    national_radar_prepare._stage(
        references_path,
        signature,
        lambda: avatar_factors.compute_station_references(
            con,
            measures=measures,
            matches=matches,
            stations=stations,
            calendar=calendar,
            output=references_path,
            cfg=cfg.peak_factors,
        ),
    )
    references = pq.read_table(references_path)
    refs = {
        r["count_point_id"]: r["reference_b_kmh"]
        for r in references.to_pylist()
        if r["reference_b_kmh"] is not None
    }
    periods = output / "period_factors.parquet"
    national_radar_prepare._stage(
        periods,
        {**signature, "references": _file_signature(references_path)},
        lambda: _write_table(
            avatar_factors.compute_period_factors(
                con,
                measures,
                calendar,
                station_ids=list(refs),
                references=refs,
                peak_periods=avatar_factors.model_periods(
                    network.radar_speeds.peak_periods
                ),
                minimum_distinct_days=cfg.peak_factors.min_distinct_days,
            ),
            periods,
        ),
    )
    return pq.read_table(periods)


def _prepare_candidates(
    con: duckdb.DuckDBPyConnection,
    network: NetworkConfig,
    settings: NationalAvatarConfig,
    directory: Path,
    stations: pa.Table,
    matches: pa.Table,
    periods: pa.Table,
    edges: Path,
    nodes: Path,
    costs: Path,
    origins: Path,
    jobs: Path,
) -> pa.Table:
    """Compute only station-edge predictors, using N1 cells across all owners."""
    segments, geometries = radar_speeds.load_segments(con, edges, costs, network)
    con.register("_avatar_segments", segments)
    con.register("_avatar_matches", matches)
    mapping = con.execute("""
        SELECT DISTINCT m.edge_key, s.segment
        FROM _avatar_matches m JOIN _avatar_segments s
          ON list_contains(s.edge_keys,m.edge_key) WHERE m.edge_key IS NOT NULL
    """).to_arrow_table()
    indices = pc.index_in(pc.unique(mapping["segment"]), value_set=segments["segment"])
    if indices.null_count or not len(indices):
        raise ValueError("no station segments mapped to the area network")
    chosen = pc.take(segments, indices)
    bounds = tuple(shapely.total_bounds(geometries[indices.to_numpy()]))
    with tempfile.TemporaryDirectory(prefix="activity_", dir=directory) as temp:
        local_origins, local_jobs = national_speed_fit.write_activity_subset(
            con,
            origins,
            jobs,
            Path(temp),
            bounds=bounds,
            radius_m=settings.activity_subset_margin_m,
            cell_resolution_m=network.radar_speeds.fit.activity_grid_cell_m,
        )
        features = speed_features.compute_batch(
            con,
            edges,
            nodes,
            local_origins,
            local_jobs,
            segments,
            network,
            Path(temp) / "targets.parquet",
            chosen,
        )
        activity = speed_fit.build_activity_cells(
            con,
            origins_path=local_origins,
            jobs_path=local_jobs,
            network=network,
        )
    con.register("_avatar_features", features)
    con.register("_avatar_mapping", mapping)
    directed_features = con.execute("""
        SELECT m.edge_key,f.* FROM _avatar_mapping m JOIN _avatar_features f
            USING (segment)
    """).to_arrow_table()
    directed_edges = con.execute(
        """
        SELECT e.edge_key,e.geometry_wkb FROM read_parquet(?) e
        SEMI JOIN _avatar_mapping m USING (edge_key)
    """,
        [str(edges)],
    ).to_arrow_table()
    result = avatar_factors.build_peak_candidate_features(
        period_factors=periods,
        stations=stations,
        matches=matches,
        edge_features=directed_features,
        edges=directed_edges,
        activity_cells=activity,
        grid_cell_m=network.radar_speeds.fit.activity_grid_cell_m,
        radius_m=network.radar_speeds.fit.activity_density_radii_m[1],
        bearing_half_window_m=network.avatar.bearing_half_window_m,
    )
    return result.append_column(
        "department",
        pa.array(
            [stations["department"][0].as_py()] * len(result),
            type=pa.string(),
        ),
    )


def run(
    step: str,
    root: Path,
    network: NetworkConfig,
    settings: NationalAvatarConfig,
) -> dict:
    """Run one resumable national step; never change road or landgrid products."""
    cfg = network.avatar
    if cfg is None or cfg.peak_factors is None:
        raise ValueError("national AVATAR requires avatar.peak_factors")
    output = root / settings.output_directory
    raw = root / settings.raw_directory
    output.mkdir(parents=True, exist_ok=True)
    departments = root / settings.departments_path
    stations_path = output / avatar.STATIONS_FILE
    limiter = avatar.RateLimiter(cfg.requests_per_minute)
    con = open_connection()
    try:
        con.execute("SET memory_limit = ?", [f"{settings.memory_gb}GB"])
        con.execute("SET threads = ?", [settings.threads])
        spill = output / "_duckdb_temp"
        spill.mkdir(parents=True, exist_ok=True)
        con.execute("SET temp_directory = ?", [str(spill)])
        con.execute("LOAD spatial")
        if step == "download":
            cache = raw / "operators.json"
            with avatar._client(cfg) as client:
                operators = fetch_operators(client, cfg, cache, limiter)
                national_radar_prepare._stage(
                    stations_path,
                    _signature([cache, departments], network, settings),
                    lambda: prepare_stations(
                        con, operators, departments, stations_path, cfg
                    ),
                )
                ids = pq.read_table(stations_path, columns=["count_point_id"])[
                    "count_point_id"
                ].to_pylist()
                estimate = estimate_download(cfg, ids, raw / "fixed_measures")
                _write_json(output / "download_estimate.json", estimate)
                logger.info("national download plan: %s", estimate)
                result = avatar.download_measures(
                    client,
                    cfg,
                    ids,
                    raw / "fixed_measures",
                    limiter=limiter,
                )
            _write_json(output / "download_summary.json", result)
            return result
        stations = pq.read_table(stations_path)
        ids = stations["count_point_id"].to_pylist()
        plan = avatar.plan_downloads(cfg, ids, raw / "fixed_measures")
        missing = [
            str(p)
            for _, _, params, p in plan
            if not avatar._download_complete(p, params)
        ]
        if missing and step != "match":
            raise ValueError(
                f"national AVATAR download incomplete: {len(missing)} requests; "
                "use the provisional Gironde model for costs"
            )
        clean_paths = [
            output / "measures" / f"{window.label}.parquet"
            for window in avatar.month_windows(cfg.period_start, cfg.period_end)
        ]
        if step == "clean":
            (output / "measures").mkdir(parents=True, exist_ok=True)
            for clean in clean_paths:
                files = [p for window, _, _, p in plan if window.label == clean.stem]
                national_radar_prepare._stage(
                    clean,
                    _signature(files, network, settings),
                    lambda files=files, clean=clean: avatar.clean_measures(
                        con,
                        files,
                        clean,
                        max_speed_kmh=cfg.max_speed_kmh,
                        usable_codes=cfg.usable_confidence_codes,
                    ),
                )
            return {"months": len(clean_paths)}
        pilot = load_pilot_config(root / "config" / "pilot.yaml")
        base = Path(pilot.paths["base"])
        national_cells = root / base / "national" / str(cfg.state)
        candidate_paths = []
        if step == "model":
            for zone in settings.school_zones:
                if not (output / "calendars" / f"{zone}.parquet").is_file():
                    raise FileNotFoundError("run national AVATAR calendar first")
        for department in sorted(set(stations["department"].to_pylist())):
            area = output / f"d{department}"
            area.mkdir(parents=True, exist_ok=True)
            matches_path = area / avatar.MATCHES_FILE
            network_dir = _area_network(root, base, department, cfg.state)
            edges = network_dir / "edges.parquet"
            nodes = network_dir / "nodes.parquet"
            owned = stations.filter(pc.equal(stations["department"], department))
            if step == "match":
                inputs = _signature([stations_path, edges], network, settings)
                costs = _prepare_unfitted_costs(
                    con,
                    edges=edges,
                    config=network,
                    cache=area / "unfitted",
                )
                inputs["costs"] = _file_signature(costs)

                def build_matches():
                    table, geometry = avatar.load_edges(
                        con,
                        edges,
                        costs,
                        network,
                        cfg.match_highways,
                    )
                    _write_table(
                        match_owned_stations(
                            owned=owned,
                            department=department,
                            edges=table,
                            geometries=geometry,
                            cfg=cfg,
                        ),
                        matches_path,
                    )

                national_radar_prepare._stage(matches_path, inputs, build_matches)
                continue
            if step != "model":
                raise ValueError(f"unknown national AVATAR step: {step}")
            matches = pq.read_table(matches_path)
            zone = next(
                k for k, values in settings.school_zones.items() if department in values
            )
            calendar_path = output / "calendars" / f"{zone}.parquet"
            calendar = pq.read_table(calendar_path)
            measures = area / avatar.MEASURES_FILE
            signature = _signature(
                [*clean_paths, stations_path, matches_path, calendar_path],
                network,
                settings,
            )
            ids = owned["count_point_id"].to_pylist()
            placeholders = ",".join("?" for _ in ids)
            _resume_failed_copy(measures, signature)
            national_radar_prepare._stage(
                measures,
                signature,
                lambda: _copy_query(
                    con,
                    f"SELECT * FROM read_parquet(?) WHERE count_point_id IN "
                    f"({placeholders})",
                    [[str(p) for p in clean_paths], *ids],
                    measures,
                ),
            )
            periods = _area_periods(
                con,
                measures=measures,
                matches=matches,
                stations=owned,
                calendar=calendar,
                output=area,
                network=network,
                signature=signature,
            )
            if not len(periods):
                logger.warning(
                    "%s: no station-period targets survive quality filters", department
                )
                continue
            origins, jobs = (
                national_cells / "origins_200m.parquet",
                national_cells / "jobs_200m.parquet",
            )
            candidates = area / "candidates.parquet"
            costs = _prepare_unfitted_costs(
                con,
                edges=edges,
                config=network,
                cache=area / "unfitted",
            )
            national_radar_prepare._stage(
                candidates,
                _signature(
                    [
                        area / "period_factors.parquet",
                        stations_path,
                        matches_path,
                        edges,
                        nodes,
                        costs,
                        origins,
                        jobs,
                    ],
                    network,
                    settings,
                ),
                lambda: _write_table(
                    _prepare_candidates(
                        con,
                        network,
                        settings,
                        area,
                        owned,
                        matches,
                        periods,
                        edges,
                        nodes,
                        costs,
                        origins,
                        jobs,
                    ),
                    candidates,
                ),
            )
            candidate_paths.append(candidates)
        if step == "match":
            return {"areas": len(set(stations["department"].to_pylist()))}
        if not candidate_paths:
            raise ValueError("no national peak-model candidates")
        pooled = output / "candidates.parquet"
        pooled_signature = _signature(candidate_paths, network, settings)
        _resume_failed_copy(pooled, pooled_signature)
        national_radar_prepare._stage(
            pooled,
            pooled_signature,
            lambda: _copy_query(
                con,
                "SELECT * FROM read_parquet(?) ORDER BY "
                "department,count_point_id,period,day_type",
                [[str(p) for p in candidate_paths]],
                pooled,
            ),
        )
        candidates = pq.read_table(pooled)
        pilot_model_path = root / cfg.peak_factors.peak_model_path
        pilot_periods = root / cfg.output_directory / "peak_period_factors.parquet"
        model_path = output / "peak_model.json"
        report_path = root / settings.report_path
        comparison_inputs = [
            p for p in (pilot_model_path, pilot_periods) if p.is_file()
        ]
        national_radar_prepare._stage(
            model_path,
            _signature([pooled, *comparison_inputs], network, settings),
            lambda: fit_and_report(
                candidates,
                network,
                model_path,
                report_path,
                pilot_model=json.loads(pilot_model_path.read_text("utf-8"))
                if pilot_model_path.is_file()
                else None,
                pilot_factors=pq.read_table(pilot_periods)
                if pilot_periods.is_file()
                else None,
            ),
        )
        if not report_path.is_file():
            raise FileNotFoundError(f"national model report missing: {report_path}")
        model = json.loads(model_path.read_text("utf-8"))
        return {"models": len(model["models"]), "candidate_rows": len(candidates)}
    finally:
        con.close()


def run_calendar(
    root: Path,
    network: NetworkConfig,
    settings: NationalAvatarConfig,
) -> dict[str, int]:
    """Cache all local school zones without changing the pilot's calendar cache."""
    cfg = network.avatar
    if cfg is None or cfg.peak_factors is None:
        raise ValueError("national AVATAR requires avatar.peak_factors")
    cache = root / settings.raw_directory / "calendar"
    with avatar._client(cfg) as client:
        _, public = avatar_factors.fetch_calendar(client, cfg.peak_factors, cache)
    (root / settings.output_directory / "calendars").mkdir(parents=True, exist_ok=True)
    for zone in settings.school_zones:
        output = root / settings.output_directory / "calendars" / f"{zone}.parquet"
        signature = {
            **_signature(
                [cache / "fr-en-calendrier-scolaire.csv", cache / "metropole.json"],
                network,
                settings,
            ),
            "zone": zone,
        }
        national_radar_prepare._stage(
            output,
            signature,
            lambda: _write_table(
                build_zone_calendar(
                    cfg,
                    cache / "fr-en-calendrier-scolaire.csv",
                    public,
                    zone,
                ),
                output,
            ),
        )
    return {"zones": len(settings.school_zones)}


def main(argv: list[str] | None = None) -> int:
    """Execute only the requested national AVATAR step, with dated summaries."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "step", choices=("download", "clean", "calendar", "match", "model")
    )
    parser.add_argument("--repo-root", type=Path, default=Path.cwd())
    parser.add_argument(
        "--network-config", type=Path, default=Path("config/network.yaml")
    )
    parser.add_argument(
        "--config", type=Path, default=Path("config/avatar_national.yaml")
    )
    args = parser.parse_args(argv)
    root = args.repo_root.resolve()
    network = load_network_config(root / args.network_config)
    settings = NationalAvatarConfig.model_validate(
        yaml.safe_load((root / args.config).read_text("utf-8")),
    )
    log_dir = root / settings.log_directory
    log_dir.mkdir(parents=True, exist_ok=True)
    task = f"avatar_national_{args.step}"
    warnings = _Warnings()
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        handlers=[
            logging.StreamHandler(),
            logging.FileHandler(
                log_dir / f"{date.today()}_{task}.log",
                encoding="utf-8",
            ),
            warnings,
        ],
    )
    started = time.monotonic()
    summary: dict[str, object] = {
        "step": args.step,
        "status": "failed",
        "counts": None,
    }
    try:
        result = (
            run_calendar(root, network, settings)
            if args.step == "calendar"
            else run(args.step, root, network, settings)
        )
        summary.update(status="complete", counts=result)
        return 0
    except Exception as error:
        summary["error"] = str(error)
        logger.exception("national AVATAR %s failed", args.step)
        return 1
    finally:
        summary["elapsed_s"] = time.monotonic() - started
        summary["warnings"] = warnings.messages
        summary["inputs"] = str(root / settings.raw_directory)
        summary["output"] = str(root / settings.output_directory)
        (log_dir / f"{date.today()}_{task}_summary.md").write_text(
            "# National AVATAR run\n\n" + json.dumps(summary, indent=2) + "\n",
            encoding="utf-8",
        )


if __name__ == "__main__":
    raise SystemExit(main())
