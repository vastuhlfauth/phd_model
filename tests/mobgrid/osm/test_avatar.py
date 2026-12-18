import json
import shutil
from datetime import date
from pathlib import Path

import duckdb
import httpx
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import shapely
from mobgrid.osm import avatar
from mobgrid.osm.config import AvatarConfig, load_network_config

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "avatar"
CSV_FIXTURE = FIXTURES / "fixed_measures_3696_3697_2024-03-31.csv"
OPERATOR_FIXTURE = FIXTURES / "operator_6_sample.json"


def _config(**overrides) -> AvatarConfig:
    values = {
        "api_url": "https://avatar.example/api",
        "operator_id": 6,
        "state": 2021,
        "department": "33",
        "period_start": date(2023, 11, 1),
        "period_end": date(2024, 10, 31),
        "traffic_vars": ("flow", "speed", "trucks"),
        "points_per_request": 40,
        "row_limit": 1_000_000,
        "requests_per_minute": 5,
        "request_timeout_s": 60,
        "max_retries": 0,
        "max_speed_kmh": 200,
        "usable_confidence_codes": ("A", "B", "C", "D"),
        "match_highways": ("motorway", "motorway_link", "trunk", "trunk_link"),
        "match_distance_m": 30,
        "max_bearing_difference_deg": 45,
        "bearing_half_window_m": 10,
        "positional_max_distance_m": 5,
        "positional_min_distance_ratio": 2,
        "boundary_path": "boundary.parquet",
        "raw_directory": "raw",
        "output_directory": "out",
        "report_path": "report.md",
        "log_directory": "logs",
    }
    values.update(overrides)
    return AvatarConfig.model_validate(values)


class _FakeClock:
    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def test_network_yaml_avatar_section_validates():
    network = load_network_config(Path("config/network.yaml"))
    assert network.avatar is not None
    assert network.avatar.period_start == date(2023, 11, 1)
    assert network.avatar.usable_confidence_codes == ("A", "B", "C", "D")


def test_month_windows_cover_the_period_inclusively():
    windows = avatar.month_windows(date(2023, 11, 1), date(2024, 10, 31))
    assert len(windows) == 12
    assert windows[0] == avatar.Window(
        "2023-11", "2023-11-01T00:00:00", "2023-11-30T23:59:59"
    )
    february = next(window for window in windows if window.label == "2024-02")
    assert february.end == "2024-02-29T23:59:59"
    assert windows[-1].end == "2024-10-31T23:59:59"
    clipped = avatar.month_windows(date(2024, 3, 15), date(2024, 4, 2))
    assert [(w.start, w.end) for w in clipped] == [
        ("2024-03-15T00:00:00", "2024-03-31T23:59:59"),
        ("2024-04-01T00:00:00", "2024-04-02T23:59:59"),
    ]
    with pytest.raises(ValueError):
        avatar.month_windows(date(2024, 2, 1), date(2024, 1, 1))


def test_chunk_ids_are_sorted_unique_groups():
    assert avatar.chunk_ids([5, 3, 3, 9, 1], 2) == [(1, 3), (5, 9)]
    with pytest.raises(ValueError):
        avatar.chunk_ids([1], 0)


def test_rate_limiter_spaces_request_starts():
    fake = _FakeClock()
    limiter = avatar.RateLimiter(
        5, margin_s=0, monotonic=fake.monotonic, sleep=fake.sleep
    )
    limiter.wait()
    limiter.wait()
    fake.now += 20
    limiter.wait()
    assert fake.sleeps == [pytest.approx(12.0)]


def _mock_client(calls: list[httpx.Request], body: bytes) -> httpx.Client:
    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, content=body, headers={"content-type": "text/csv"})

    return httpx.Client(transport=httpx.MockTransport(handler))


def test_download_skips_complete_requests(tmp_path):
    cfg = _config()
    calls: list[httpx.Request] = []
    fake = _FakeClock()
    limiter = avatar.RateLimiter(5, monotonic=fake.monotonic, sleep=fake.sleep)
    with _mock_client(calls, CSV_FIXTURE.read_bytes()) as client:
        first = avatar.download_measures(
            client, cfg, [3697, 3696], tmp_path, months=["2024-03"], limiter=limiter
        )
        second = avatar.download_measures(
            client, cfg, [3697, 3696], tmp_path, months=["2024-03"], limiter=limiter
        )
    assert first == {"planned": 1, "downloaded": 1, "skipped": 0, "rows": 32}
    assert second == {"planned": 1, "downloaded": 0, "skipped": 1, "rows": 0}
    assert len(calls) == 1
    query = dict(calls[0].url.params)
    assert query["count_point_ids"] == "3696,3697"
    assert query["start_time"] == "2024-03-01T00:00:00"
    assert query["end_time"] == "2024-03-31T23:59:59"
    assert query["time_zone"] == "Europe/Paris"
    assert query["traffic_vars"] == "flow,speed,trucks"
    [csv] = list(tmp_path.glob("2024-03/*.csv"))
    meta = json.loads(csv.with_suffix(".json").read_text(encoding="utf-8"))
    assert meta["rows"] == 32 and meta["bytes"] == csv.stat().st_size
    with pytest.raises(ValueError, match="months outside"):
        avatar.plan_downloads(cfg, [1], tmp_path, months=["2025-01"])


def test_download_rejects_truncated_or_malformed_files(tmp_path):
    fake = _FakeClock()
    limiter = avatar.RateLimiter(5, monotonic=fake.monotonic, sleep=fake.sleep)
    with _mock_client([], CSV_FIXTURE.read_bytes()) as client:
        with pytest.raises(ValueError, match="row limit"):
            avatar.download_measures(
                client,
                _config(row_limit=32),
                [3696],
                tmp_path / "a",
                months=["2024-03"],
                limiter=limiter,
            )
    assert not list((tmp_path / "a").rglob("*.csv"))
    with _mock_client([], b"count_point_id;measure_datetime\n1;x\n") as client:
        with pytest.raises(ValueError, match="missing columns"):
            avatar.download_measures(
                client,
                _config(),
                [3696],
                tmp_path / "b",
                months=["2024-03"],
                limiter=limiter,
            )


def test_download_resumes_when_sidecar_is_incomplete(tmp_path, caplog):
    cfg = _config()
    calls = []
    fake = _FakeClock()
    limiter = avatar.RateLimiter(
        5, monotonic=fake.monotonic, sleep=fake.sleep,
    )
    with _mock_client(calls, CSV_FIXTURE.read_bytes()) as client:
        avatar.download_measures(
            client, cfg, [3696], tmp_path, months=["2024-03"], limiter=limiter,
        )
        sidecar = next(tmp_path.glob("2024-03/*.json"))
        sidecar.write_text("{", encoding="utf-8")
        result = avatar.download_measures(
            client, cfg, [3696], tmp_path, months=["2024-03"], limiter=limiter,
        )
    assert result["downloaded"] == 1 and len(calls) == 2
    assert "incomplete download metadata" in caplog.text


def _stage_raw(raw_dir: Path, name: str, source: Path) -> Path:
    target = raw_dir / "2024-03" / name
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, target)
    target.with_suffix(".json").write_text(
        json.dumps({"params": {}, "bytes": target.stat().st_size}), encoding="utf-8"
    )
    return target


def test_clean_flags_reconstructed_values_and_keeps_dst_offsets(tmp_path):
    raw = tmp_path / "raw"
    _stage_raw(raw, "a.csv", CSV_FIXTURE)
    _stage_raw(raw, "b.csv", CSV_FIXTURE)  # duplicate rows are kept once
    extra = tmp_path / "extra.csv"
    extra.write_text(
        "count_point_id;measure_datetime;flow[veh/h];speed[km/h];flow_confidence;"
        "flow_predicted;speed_confidence;speed_predicted\n"
        "3700;2024-03-31T08:00:00+02:00;900;40.0;E;1;E;1\n"
        "3700;2024-03-31T08:06:00+02:00;900;250.0;A;0;A;0\n"
        "3700;2024-03-31T08:12:00+02:00;;;;;;\n",
        encoding="utf-8",
    )
    _stage_raw(raw, "c.csv", extra)
    incomplete = raw / "2024-03" / "d.csv"
    shutil.copyfile(CSV_FIXTURE, incomplete)  # no sidecar: ignored
    files = avatar.raw_files(raw)
    assert [path.name for path in files] == ["a.csv", "b.csv", "c.csv"]
    output = tmp_path / "measures.parquet"
    con = duckdb.connect()
    summary = avatar.clean_measures(
        con, files, output, max_speed_kmh=200, usable_codes=("A", "B", "C", "D")
    )
    assert summary == {"files": 3, "rows_read": 67, "rows_kept": 35}
    rows = con.execute(
        f"""SELECT count_point_id, count(*), count(*) FILTER (WHERE speed_usable),
                   count(*) FILTER (WHERE flow_usable),
                   min(utc_offset_minutes), max(utc_offset_minutes)
            FROM read_parquet('{output.as_posix()}') GROUP BY 1 ORDER BY 1"""
    ).fetchall()
    assert rows == [
        (3696, 16, 16, 16, 60, 120),
        (3697, 16, 16, 15, 60, 120),
        (3700, 3, 0, 1, 120, 120),
    ]
    local = con.execute(
        f"""SELECT strftime(measure_start_local, '%H:%M')
            FROM read_parquet('{output.as_posix()}')
            WHERE count_point_id = 3696 ORDER BY measure_start_utc"""
    ).fetchall()
    assert [row[0] for row in local][9:11] == ["01:54", "03:00"]


def _box(min_lon, min_lat, max_lon, max_lat, con) -> object:
    polygon = shapely.box(min_lon, min_lat, max_lon, max_lat)
    return avatar._to_3035(con, [shapely.to_wkt(polygon)])[0]


def test_station_directions_follow_the_counted_way():
    con = duckdb.connect()
    con.execute("LOAD spatial")
    count_points = json.loads(OPERATOR_FIXTURE.read_text(encoding="utf-8"))[
        "count_points"
    ]
    table = avatar.station_table(
        con, count_points, _box(-1.0, 44.5, 0.0, 45.0, con), half_window_m=10
    )
    rows = {row["count_point_id"]: row for row in table.to_pylist()}
    assert set(rows) == {3538, 3696, 3697}
    assert 60 < rows[3696]["direction_bearing_deg"] < 120  # towards the east
    assert 240 < rows[3697]["direction_bearing_deg"] < 300  # towards the west
    # Slip road digitised against traffic: counted direction reversed (NW).
    assert rows[3538]["meas_roadlink_way"] == -1
    assert 290 < rows[3538]["direction_bearing_deg"] < 340
    assert all(row["direction_source"] == "roadlink_way" for row in rows.values())
    assert all(row["direction_check_deg"] < 20 for row in rows.values())
    north = avatar.station_table(
        con, count_points, _box(-1.0, 44.8, 0.0, 45.0, con), half_window_m=10
    )
    assert sorted(north["count_point_id"].to_pylist()) == [3696, 3697]
    fallback = [dict(cp, meas_roadlink_way=None) for cp in count_points[:1]]
    [row] = avatar.station_table(
        con, fallback, _box(-1.0, 44.5, 0.0, 45.0, con), half_window_m=10
    ).to_pylist()
    assert row["direction_source"] == "linear_section"
    assert 60 < row["direction_bearing_deg"] < 120


def _edges_table():
    lines = {
        "east": shapely.LineString([(0, 0), (100, 0)]),
        "west": shapely.LineString([(100, 12), (0, 12)]),
        "link_east": shapely.LineString([(0, -5), (100, -5)]),
        "two_f": shapely.LineString([(0, 200), (100, 200)]),
        "two_r": shapely.LineString([(100, 200), (0, 200)]),
    }
    table = pa.table(
        {
            "edge_key": list(lines),
            "highway": ["motorway", "motorway", "motorway_link", "primary", "primary"],
            "lanes": ["3", "3", "1", "2", "2"],
            "model_limit_kmh": [130.0, 130.0, 80.0, 80.0, 80.0],
            "cruising_kmh": [130.5, 130.5, 80.0, 70.0, 70.0],
            "is_urban": [False, False, False, False, False],
        }
    )
    return table, shapely.from_wkb([shapely.to_wkb(line) for line in lines.values()])


def _stations(rows):
    names = (
        "count_point_id",
        "x_3035",
        "y_3035",
        "direction_bearing_deg",
        "roadlink_nature",
        "station_name",
        "op_destination",
    )
    rows = [tuple(row) + (None,) * (len(names) - len(row)) for row in rows]
    return pa.table({name: [row[i] for row in rows] for i, name in enumerate(names)})


def _match(stations):
    edges, geometries = _edges_table()
    table = avatar.match_stations(
        stations,
        edges,
        geometries,
        max_distance_m=30,
        max_bearing_difference_deg=45,
        half_window_m=10,
        positional_max_distance_m=5,
        positional_min_distance_ratio=2,
    )
    return {row["count_point_id"]: row for row in table.to_pylist()}


def test_match_picks_the_counted_carriageway():
    result = _match(
        _stations(
            [
                (1, 50.0, 9.0, 90.0, "Type autoroutier"),  # nearer the westbound edge
                (3, 50.0, 9.0, 0.0, "Type autoroutier"),
                (4, 500.0, 500.0, 90.0, None),
                (5, 50.0, -4.0, 90.0, "Type autoroutier"),
                (6, 50.0, -4.0, 90.0, "Bretelle"),
            ]
        )
    )
    assert (result[1]["match_status"], result[1]["edge_key"]) == ("directional", "east")
    assert result[1]["distance_m"] == pytest.approx(9.0)
    assert result[1]["bearing_difference_deg"] == pytest.approx(0.0)
    assert result[1]["position_conflict"] is True
    assert result[1]["nearest_agrees"] is False
    assert (
        result[3]["match_status"] == "opposite_only" and result[3]["edge_key"] is None
    )
    assert result[4]["match_status"] == "unmatched" and result[4]["candidates"] == 0
    assert result[4]["position_conflict"] is None
    assert result[5]["edge_key"] == "east" and result[5]["link_mismatch"] is False
    assert result[5]["nearest_agrees"] is True  # nearer slip road, same direction
    assert result[6]["edge_key"] == "link_east" and result[6]["link_mismatch"] is False
    assert result[6]["position_conflict"] is False
    assert result[1]["model_limit_kmh"] == 130.0


def test_match_without_direction_uses_the_carriageway_under_the_point():
    result = _match(
        _stations(
            [
                (2, 50.0, 9.0, None, None),  # west at 3 m, east at 9 m
                (7, 50.0, 6.0, None, None),  # west at 6 m: beyond 5 m
                (8, 50.0, 10.0, None, None),  # west at 2 m, east at 10 m
                (9, 50.0, 201.0, None, None),  # both directions on one way
            ]
        )
    )
    assert (result[2]["match_status"], result[2]["edge_key"]) == ("positional", "west")
    assert result[2]["bearing_difference_deg"] == pytest.approx(0.0)
    assert result[2]["position_conflict"] is None
    assert result[7]["match_status"] == "road_only"
    assert (result[8]["match_status"], result[8]["edge_key"]) == ("positional", "west")
    assert result[9]["match_status"] == "road_only"
    assert result[9]["edge_key"] in {"two_f", "two_r"}


def test_match_flags_points_of_one_station_sharing_an_edge():
    result = _match(
        _stations(
            [
                (10, 50.0, 1.0, 90.0, None, "S1", "Vers Nord"),
                (11, 50.0, 2.0, 90.0, None, "S1", "Vers Sud"),
                (12, 50.0, 11.0, 270.0, None, "S2", "Vers Sud"),
                (13, 50.0, 1.0, 90.0, None, "S2", "Vers Nord"),
            ]
        )
    )
    assert result[10]["sibling_conflict"] and result[11]["sibling_conflict"]
    assert not result[12]["sibling_conflict"] and not result[13]["sibling_conflict"]


def test_load_edges_recovers_limits_and_cruising_speeds(tmp_path):
    network = load_network_config(Path("config/network.yaml"))
    line = shapely.to_wkb(shapely.LineString([(0, 0), (1000, 0)]))
    edges = tmp_path / "edges.parquet"
    pq.write_table(
        pa.table(
            {
                "edge_key": ["m:0:car:f", "t:0:car:f", "r:0:car:f"],
                "mode": ["car", "car", "car"],
                "highway": ["motorway", "trunk", "residential"],
                "lanes": ["3", None, None],
                "oneway": ["yes", "yes", None],
                "length_m": [1000.0, 1000.0, 1000.0],
                "maxspeed_kmh": [130.0, None, None],
                "speed_context": pa.array([None, None, None], type=pa.string()),
                "geometry_wkb": [line, line, line],
                "signal_count": [0, 1, 0],
                "stop_count": [0, 0, 0],
                "give_way_count": [0, 0, 0],
                "crossing_count": [0, 0, 0],
                "mini_roundabout_count": [0, 0, 0],
                "to_degree": [3, 2, 2],
            }
        ),
        edges,
    )
    delays = network.car_speed.delays
    costs = tmp_path / "car_costs.parquet"
    pq.write_table(
        pa.table(
            {
                "edge_key": ["m:0:car:f", "t:0:car:f", "r:0:car:f"],
                "time_s": [
                    1000 * 3.6 / 130 + delays.at_to_node_s,
                    1000 * 3.6 / 85 + delays.signal_s,
                    60.0,
                ],
                "is_urban": [False, True, True],
            }
        ),
        costs,
    )
    con = duckdb.connect()
    table, geometries = avatar.load_edges(
        con, edges, costs, network, ("motorway", "trunk")
    )
    rows = {row["edge_key"]: row for row in table.to_pylist()}
    assert set(rows) == {"m:0:car:f", "t:0:car:f"}
    assert rows["m:0:car:f"]["cruising_kmh"] == pytest.approx(130.0)
    assert rows["t:0:car:f"]["model_limit_kmh"] == pytest.approx(90.0)
    assert rows["t:0:car:f"]["cruising_kmh"] == pytest.approx(85.0)
    assert len(geometries) == 2


def test_report_writes_aggregates_only(tmp_path):
    con = duckdb.connect()
    con.execute("LOAD spatial")
    count_points = json.loads(OPERATOR_FIXTURE.read_text(encoding="utf-8"))[
        "count_points"
    ]
    stations = tmp_path / "stations.parquet"
    pq.write_table(
        avatar.station_table(
            con, count_points, _box(-1.0, 44.5, 0.0, 45.0, con), half_window_m=10
        ),
        stations,
    )
    raw = tmp_path / "raw"
    _stage_raw(raw, "a.csv", CSV_FIXTURE)
    measures = tmp_path / "measures.parquet"
    avatar.clean_measures(
        con,
        avatar.raw_files(raw),
        measures,
        max_speed_kmh=200,
        usable_codes=("A", "B", "C", "D"),
    )
    matches = tmp_path / "matches.parquet"
    pq.write_table(
        pa.table(
            {
                "count_point_id": [3696, 3697, 3538],
                "match_status": ["directional", "directional", "unmatched"],
                "edge_key": ["e1", "e2", None],
                "highway": ["motorway", "motorway", None],
                "distance_m": [1.0, 2.0, None],
                "bearing_difference_deg": [3.0, 4.0, None],
                "edge_lanes": ["3", "3", None],
                "model_limit_kmh": [90.0, 90.0, None],
                "cruising_kmh": [90.0, 90.0, None],
                "is_urban": [True, True, None],
                "link_mismatch": [False, False, None],
                "nearest_agrees": [True, False, None],
                "position_conflict": [False, True, None],
                "sibling_conflict": [False, False, None],
                "candidates": [2, 2, 0],
            }
        ),
        matches,
    )
    report = tmp_path / "report.md"
    avatar.write_report(
        con,
        cfg=_config(period_start=date(2024, 3, 31), period_end=date(2024, 3, 31)),
        stations=stations,
        measures=measures,
        matches=matches,
        output=report,
    )
    text = report.read_text(encoding="utf-8")
    assert "230 six-minute intervals per point" in text
    assert "inside the pilot boundary: 3; with at least one usable speed: 2" in text
    assert "| 3696 | MB333.G2 | A630 | Vers Pont D’Aquitaine | directional |" in text
    assert "## Points without speed values" in text
    assert "nearest edge runs in that direction for 1 of 2" in text
    assert "| 3697 | MB333.G1 | 33-A630-1+130 | A630 | Vers A10 | directional |" in text
    assert "01:54" not in text and "2024-03-31T" not in text
