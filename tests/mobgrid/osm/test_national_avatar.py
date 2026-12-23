import json
import math
from datetime import date, datetime, timedelta
from pathlib import Path

import duckdb
import httpx
import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq
import pytest
import shapely
import yaml
from mobgrid.osm import avatar, national_avatar
from mobgrid.osm.config import load_network_config


def _avatar():
    return load_network_config(Path("config/network.yaml")).avatar


def _settings():
    return national_avatar.NationalAvatarConfig.model_validate(
        yaml.safe_load(Path("config/avatar_national.yaml").read_text()),
    )


def test_section12_download_covers_all_operators_and_resumes(tmp_path):
    now = [0.0]
    starts = []

    def sleep(seconds):
        now[0] += seconds

    limiter = avatar.RateLimiter(
        5,
        monotonic=lambda: now[0],
        sleep=sleep,
    )
    payload = [
        {"id": 6, "name": "DIR A", "count_points": [{"id": 3696}]},
        {"id": 9, "name": "DIR B", "count_points": [{"id": 3697}]},
    ]
    fixture = (
        Path(__file__).resolve().parents[2]
        / "fixtures"
        / "avatar"
        / "fixed_measures_3696_3697_2024-03-31.csv"
    ).read_bytes()

    def handler(request):
        starts.append(now[0])
        if request.url.path.endswith("/operators"):
            assert dict(request.url.params) == {
                "limit": "0",
                "include_count_points": "true",
            }
            return httpx.Response(200, json=payload)
        return httpx.Response(200, content=fixture)

    cfg = _avatar().model_copy(
        update={
            "period_start": date(2024, 3, 1),
            "period_end": date(2024, 4, 30),
        }
    )
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        operators = national_avatar.fetch_operators(
            client,
            cfg,
            tmp_path / "operators.json",
            limiter,
        )
        assert [row["id"] for row in operators] == [6, 9]
        first = avatar.download_measures(
            client,
            cfg,
            [3696, 3697],
            tmp_path / "raw",
            limiter=limiter,
        )
        second = avatar.download_measures(
            client,
            cfg,
            [3696, 3697],
            tmp_path / "raw",
            limiter=limiter,
        )
        national_avatar.fetch_operators(
            client,
            cfg,
            tmp_path / "operators.json",
            limiter,
        )
    assert first["downloaded"] == 2 and second["skipped"] == 2
    assert len(starts) == 3
    assert np.diff(starts).tolist() == pytest.approx([12.5, 12.5])
    plan = national_avatar.estimate_download(_avatar(), range(9787), tmp_path / "none")
    assert plan["planned"] == 2940
    assert plan["minimum_hours"] == pytest.approx(2940 * 12.5 / 3600)


def test_section12_owner_is_by_point_not_edge_and_ties_are_unique(tmp_path):
    con = duckdb.connect()
    con.execute("LOAD spatial")
    departments = tmp_path / "departments.parquet"
    pq.write_table(
        pa.table(
            {
                "departement": ["75", "33", "971"],
                "geom_wkb": [
                    shapely.to_wkb(shapely.box(10, 0, 20, 10)),
                    shapely.to_wkb(shapely.box(0, 0, 10, 10)),
                    shapely.to_wkb(shapely.box(40, 0, 60, 10)),
                ],
            }
        ),
        departments,
    )
    stations = pa.table(
        {
            "count_point_id": [1, 2, 3, 4],
            "x_3035": [5.0, 15.0, 10.0, 50.0],
            "y_3035": [5.0, 5.0, 5.0, 5.0],
        }
    )
    owned = national_avatar.assign_station_owners(con, stations, departments)
    assert owned["department"].to_pylist() == ["33", "75", "33", None]
    selected = owned.filter(pc.equal(owned["department"], "33"))
    selected = selected.append_column(
        "direction_bearing_deg",
        pa.array([90.0, 90.0]),
    ).append_column("station_name", pa.array(["site1", "site3"]))
    edges = pa.table(
        {
            "edge_key": ["halo-edge-outside-core"],
            "highway": ["motorway"],
            "lanes": ["2"],
            "model_limit_kmh": [110.0],
            "cruising_kmh": [100.0],
            "is_urban": [False],
        }
    )
    matches = national_avatar.match_owned_stations(
        owned=selected,
        department="33",
        edges=edges,
        geometries=np.array([shapely.LineString([(0, 5), (20, 5)])]),
        cfg=_avatar(),
    )
    assert matches["count_point_id"].to_pylist() == [1, 3]
    assert matches["edge_key"].to_pylist() == ["halo-edge-outside-core"] * 2
    con.close()


def test_section12_interrupted_download_reuses_completed_month(tmp_path):
    body = (
        Path(__file__).resolve().parents[2]
        / "fixtures"
        / "avatar"
        / "fixed_measures_3696_3697_2024-03-31.csv"
    ).read_bytes()
    requests = []
    interrupted = [True]

    def handler(request):
        requests.append(request.url.params["start_time"])
        if interrupted[0] and request.url.params["start_time"].startswith("2024-04"):
            return httpx.Response(503)
        return httpx.Response(200, content=body)

    cfg = _avatar().model_copy(
        update={
            "period_start": date(2024, 3, 1),
            "period_end": date(2024, 4, 30),
            "max_retries": 0,
        }
    )
    limiter = avatar.RateLimiter(5, monotonic=lambda: 0.0, sleep=lambda s: None)
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(httpx.HTTPStatusError):
            avatar.download_measures(client, cfg, [3696], tmp_path, limiter=limiter)
        interrupted[0] = False
        result = avatar.download_measures(
            client, cfg, [3696], tmp_path, limiter=limiter
        )
    assert result["downloaded"] == 1 and result["skipped"] == 1
    assert sum(s.startswith("2024-03") for s in requests) == 1


def test_section12_preparation_namespaces_sites_across_operators(tmp_path):
    cfg = _avatar()
    operators = [
        {
            "id": operator,
            "name": f"operator{operator}",
            "count_points": [
                {
                    "id": operator,
                    "station_name": "shared-name",
                    "punctual_position": "POINT (2 48)",
                    "linear_section": "LINESTRING (1.999 48, 2.001 48)",
                }
            ],
        }
        for operator in (6, 9)
    ]
    con = duckdb.connect()
    con.execute("LOAD spatial")
    point = con.execute("""
        SELECT ST_AsWKB(ST_Transform(ST_Point(2,48),
            'EPSG:4326','EPSG:3035',true))
    """).fetchone()[0]
    departments = tmp_path / "departments.parquet"
    pq.write_table(
        pa.table(
            {
                "departement": ["33"],
                "geom_wkb": [
                    shapely.to_wkb(shapely.buffer(shapely.from_wkb(point), 1000))
                ],
            }
        ),
        departments,
    )
    result = national_avatar.prepare_stations(
        con,
        operators,
        departments,
        tmp_path / "stations.parquet",
        cfg,
    )
    assert result["department"].to_pylist() == ["33", "33"]
    assert result["station_name"].to_pylist() == ["6:shared-name", "9:shared-name"]
    assert result["operator_id"].to_pylist() == [6, 9]
    con.close()


def test_section12_zone_calendars_do_not_reuse_bordeaux_for_other_zones(tmp_path):
    school = tmp_path / "school.csv"
    school.write_text(
        "zones;location;population;start_date;end_date\n"
        "Zone A;Bordeaux;-;2024-02-10;2024-02-13\n"
        "Zone B;Rennes;-;2024-02-17;2024-02-20\n"
        "Zone C;Paris;-;2024-02-24;2024-02-27\n"
        "Corse;Corse;-;2024-03-02;2024-03-05\n",
        encoding="utf-8",
    )
    cfg = _avatar()
    a = national_avatar.build_zone_calendar(cfg, school, set(), "Zone A")
    b = national_avatar.build_zone_calendar(cfg, school, set(), "Zone B")
    corsica = national_avatar.build_zone_calendar(cfg, school, set(), "Corse")
    types = {row["day"]: row["day_type"] for row in a.to_pylist()}
    assert types[date(2024, 2, 13)] == "school-term-weekday"
    assert types[date(2024, 2, 12)] == "school-holiday-weekday"
    assert a.to_pylist() != b.to_pylist() != corsica.to_pylist()
    with pytest.raises(ValueError, match="school calendar"):
        national_avatar.build_zone_calendar(cfg, school, set(), "missing")


def _candidate_rows():
    rows = []
    for i in range(15):
        for day_type in ("school-term-weekday", "school-holiday-weekday"):
            for period in ("AM peak", "PM peak", "interpeak"):
                rows.append(
                    {
                        "count_point_id": i,
                        "station_name": f"{i % 2}:{i}",
                        "department": "33" if i < 5 else "75",
                        "period": period,
                        "day_type": day_type,
                        "factor": 1.1 + 0.03 * i,
                        "road_group": "other roads",
                        "road_class_group": "motorway",
                        "link_indicator": 0.0,
                        "lanes_value": 2.0,
                        "lanes_missing": 0.0,
                        "intersection_spacing_m": 100.0 + i,
                        "intersection_density_400m": 1.0,
                        "activity_density_400m_log": 3.0,
                        "activity_density_4km_log": 4.0,
                        "inbound": i * 0.1,
                    }
                )
    return pa.Table.from_pylist(rows)


def test_section12_national_fit_preserves_estimator_smearing_and_report(tmp_path):
    network = load_network_config(Path("config/network.yaml"))
    candidates = _candidate_rows()
    model = tmp_path / "peak_model.json"
    report = tmp_path / "report.md"
    result = national_avatar.fit_and_report(
        candidates,
        network,
        model,
        report,
        pilot_model=None,
        pilot_factors=None,
    )
    from mobgrid.osm import avatar_factors

    expected = avatar_factors.fit_peak_factor_models(
        candidates,
        cv_folds=network.radar_speeds.fit.cv_folds,
        stopping_percentage_points=(
            network.radar_speeds.fit.min_error_reduction_percentage_points
        ),
    )
    assert result["models"] == expected["models"]
    assert len(result["models"]) == 6 and result["status"] == "fitted"
    assert all(
        row["duan_smearing_factor"] > 0
        and all(value is not None for value in row["out_of_fold_predictions"])
        for row in result["models"].values()
    )
    assert json.loads(model.read_text())["provisional"] is False
    text = report.read_text()
    assert "national" in text and "Gironde" in text
    assert "Mean observed" in text and "Mean OOF predicted" in text
    assert "Duan" in text and "unavailable" in text
    duplicated = pa.concat_tables([candidates, candidates.slice(0, 1)])
    with pytest.raises(ValueError, match="duplicate"):
        national_avatar.fit_and_report(
            duplicated,
            network,
            model,
            report,
            pilot_model=None,
            pilot_factors=None,
        )


def test_missing_national_model_selects_provisional_pilot_not_invalid_national(
    tmp_path,
):
    pilot = tmp_path / "pilot.json"
    pilot.write_text(
        json.dumps(
            {
                "status": "fitted",
                "models": {"AM peak|school-term-weekday": {}},
            }
        )
    )
    national = tmp_path / "national.json"
    path, provisional = national_avatar.select_peak_model(national, pilot)
    assert path == pilot and provisional is True
    national.write_text('{"status":"invalid"}')
    with pytest.raises(ValueError, match="invalid"):
        national_avatar.select_peak_model(national, pilot)


def test_section12_area_periods_resume_without_rewriting_references(
    tmp_path,
    monkeypatch,
):
    network = load_network_config(Path("config/network.yaml"))
    cfg = network.avatar.model_copy(
        update={
            "period_start": date(2024, 5, 6),
            "period_end": date(2024, 5, 7),
            "peak_factors": network.avatar.peak_factors.model_copy(
                update={
                    "min_station_usable_share": 0.0,
                    "min_distinct_days": 2,
                }
            ),
        }
    )
    network = network.model_copy(update={"avatar": cfg})
    observations = []
    for day, speed in ((date(2024, 5, 6), 40.0), (date(2024, 5, 7), 80.0)):
        for hour, intervals, value in ((7, 25, speed), (10, 40, 80.0)):
            for index in range(intervals):
                observations.append(
                    {
                        "count_point_id": 1,
                        "speed_kmh": value,
                        "speed_usable": True,
                        "measure_start_local": datetime.combine(
                            day,
                            datetime.min.time(),
                        )
                        + timedelta(hours=hour, minutes=6 * index),
                    }
                )
    measures = tmp_path / "measures.parquet"
    pq.write_table(pa.Table.from_pylist(observations), measures)
    stations = pa.table({"count_point_id": [1]})
    matches = pa.table(
        {
            "count_point_id": [1],
            "match_status": ["directional"],
            "position_conflict": [False],
            "sibling_conflict": [False],
            "cruising_kmh": [100.0],
        }
    )
    from mobgrid.osm import avatar_factors

    calendar = avatar_factors.build_calendar(
        cfg.period_start,
        cfg.period_end,
        school_holidays=set(),
        public_holidays=set(),
    )
    with duckdb.connect() as con:
        kwargs = dict(
            measures=measures,
            matches=matches,
            stations=stations,
            calendar=calendar,
            output=tmp_path,
            network=network,
            signature={},
        )
        first = national_avatar._area_periods(con, **kwargs)
        am = next(r for r in first.to_pylist() if r["period"] == "AM peak")
        assert am["factor"] == pytest.approx(1.5)
        kwargs["signature"] = {"input": "changed"}
        rebuilt = national_avatar._area_periods(con, **kwargs)
        assert rebuilt.equals(first)
        outputs = [
            tmp_path / avatar_factors.REFERENCES_FILE,
            tmp_path / "period_factors.parquet",
        ]
        before = [p.stat().st_mtime_ns for p in outputs]

        def no_rebuild(*args, **kwargs):
            raise AssertionError("completed area targets must be reused")

        monkeypatch.setattr(avatar_factors, "compute_station_references", no_rebuild)
        monkeypatch.setattr(avatar_factors, "compute_period_factors", no_rebuild)
        second = national_avatar._area_periods(con, **kwargs)
        assert first.equals(second)
        assert [p.stat().st_mtime_ns for p in outputs] == before


def test_section12_calendar_command_reuses_completed_zones(tmp_path, monkeypatch):
    csv = (
        "zones;location;population;start_date;end_date\n"
        "Zone A;Bordeaux;-;2024-02-10;2024-02-13\n"
        "Zone B;Rennes;-;2024-02-17;2024-02-20\n"
        "Zone C;Paris;-;2024-02-24;2024-02-27\n"
        "Corse;Corse;-;2024-03-02;2024-03-05\n"
    )
    requests = []

    def handler(request):
        requests.append(request)
        if request.url.path.endswith(".json"):
            return httpx.Response(200, json={"2024-05-01": "holiday"})
        return httpx.Response(200, text=csv)

    monkeypatch.setattr(
        avatar,
        "_client",
        lambda cfg: httpx.Client(transport=httpx.MockTransport(handler)),
    )
    network = load_network_config(Path("config/network.yaml"))
    settings = _settings()
    national_avatar.run_calendar(tmp_path, network, settings)
    outputs = list(
        (tmp_path / settings.output_directory / "calendars").glob("*.parquet")
    )
    before = [p.stat().st_mtime_ns for p in outputs]
    national_avatar.run_calendar(tmp_path, network, settings)
    assert len(requests) == 2 and len(outputs) == 4
    assert [p.stat().st_mtime_ns for p in outputs] == before


def test_section12_clean_command_creates_month_output_and_resumes(
    tmp_path, monkeypatch
):
    network = load_network_config(Path("config/network.yaml"))
    cfg = network.avatar.model_copy(
        update={
            "period_start": date(2024, 3, 1),
            "period_end": date(2024, 3, 31),
        }
    )
    network = network.model_copy(update={"avatar": cfg})
    settings = _settings()
    output = tmp_path / settings.output_directory
    output.mkdir(parents=True)
    pq.write_table(
        pa.table({"count_point_id": [3696, 3697], "department": ["33", "33"]}),
        output / avatar.STATIONS_FILE,
    )
    window = avatar.month_windows(cfg.period_start, cfg.period_end)[0]
    params = avatar.request_params(cfg, [3696, 3697], window)
    raw = avatar.raw_target(
        tmp_path / settings.raw_directory / "fixed_measures",
        [3696, 3697],
        window,
        params,
    )
    raw.parent.mkdir(parents=True)
    fixture = (
        Path(__file__).resolve().parents[2]
        / "fixtures"
        / "avatar"
        / "fixed_measures_3696_3697_2024-03-31.csv"
    )
    raw.write_bytes(fixture.read_bytes())
    raw.with_suffix(".json").write_text(
        json.dumps(
            {
                "params": params,
                "bytes": raw.stat().st_size,
            }
        )
    )
    first = national_avatar.run("clean", tmp_path, network, settings)
    month = output / "measures" / "2024-03.parquet"
    assert first == {"months": 1} and pq.read_table(month).num_rows == 32
    before = month.stat().st_mtime_ns

    def no_rebuild(*args, **kwargs):
        raise AssertionError("cleaned month must be reused")

    monkeypatch.setattr(avatar, "clean_measures", no_rebuild)
    second = national_avatar.run("clean", tmp_path, network, settings)
    assert second == first and month.stat().st_mtime_ns == before


def test_section12_candidates_keep_neighbor_activity_at_shifted_kernel(
    tmp_path,
    monkeypatch,
):
    network = load_network_config(Path("config/network.yaml"))
    geometry = shapely.LineString([(4100000, 3000100), (4100200, 3000100)])
    edges, nodes, costs, origins, jobs = [
        tmp_path / f"{name}.parquet"
        for name in ("edges", "nodes", "costs", "origins", "jobs")
    ]
    pq.write_table(
        pa.table(
            {
                "edge_key": ["edge"],
                "geometry_wkb": [shapely.to_wkb(geometry)],
            }
        ),
        edges,
    )
    cells = [15000 * 100000 + 20500, 15000 * 100000 + 20525]
    pq.write_table(
        pa.table(
            {
                "cell_id": cells,
                "ind": [0.0, 100.0],
                "department": ["33", "75"],
            }
        ),
        origins,
    )
    pq.write_table(pa.table({"cell_id": cells, "jobs": [0.0, 0.0]}), jobs)
    segments = pa.table({"segment": [0], "edge_keys": [["edge"]]})
    monkeypatch.setattr(
        national_avatar.radar_speeds,
        "load_segments",
        lambda *args: (segments, np.array([geometry])),
    )

    def features(*args):
        assert len(args[8]) == 1
        return pa.table(
            {
                "segment": [0],
                "road_class": ["motorway"],
                "link_indicator": [0.0],
                "lanes_value": [2.0],
                "lanes_missing": [0.0],
                "intersection_spacing_m": [100.0],
                "intersection_density_400m": [1.0],
                "activity_density_400m_log": [3.0],
                "activity_density_4km_log": [4.0],
            }
        )

    monkeypatch.setattr(national_avatar.speed_features, "compute_batch", features)
    stations = pa.table(
        {
            "count_point_id": [1],
            "station_name": ["6:site"],
            "department": ["33"],
            "x_3035": [4100100.0],
            "y_3035": [3000100.0],
        }
    )
    matches = pa.table(
        {
            "count_point_id": [1],
            "edge_key": ["edge"],
            "highway": ["motorway"],
        }
    )
    periods = pa.table(
        {
            "count_point_id": [1],
            "period": ["AM peak"],
            "day_type": ["school-term-weekday"],
            "factor": [1.5],
        }
    )
    with duckdb.connect() as con:
        con.execute("LOAD spatial")
        result = national_avatar._prepare_candidates(
            con,
            network,
            _settings(),
            tmp_path,
            stations,
            matches,
            periods,
            edges,
            nodes,
            costs,
            origins,
            jobs,
        )
    row = result.to_pylist()[0]
    assert row["inbound"] == pytest.approx(math.log1p(100 / (16 * math.pi)))
    assert row["department"] == "33" and row["station_name"] == "6:site"
