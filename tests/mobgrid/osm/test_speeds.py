import json
from pathlib import Path

import duckdb
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from mobgrid.osm.config import load_network_config
from mobgrid.osm.speeds import (
    _rasterize_lines,
    build_car_costs,
    write_car_speed_report,
)

ROOT = Path(__file__).parents[3]


def _write_edges(path, records):
    connection = duckdb.connect()
    connection.execute("LOAD spatial")
    geometry = [
        connection.execute(
            "SELECT ST_AsWKB(ST_GeomFromText(?))", [record["wkt"]]
        ).fetchone()[0]
        for record in records
    ]
    connection.close()
    pq.write_table(
        pa.table(
            {
                "edge_key": [
                    record["edge_key"] + ":0:car:f" for record in records
                ],
                "way_id": [
                    record.get("way_id", index + 1)
                    for index, record in enumerate(records)
                ],
                "to_node_id": [
                    record.get("to_node_id", index + 1)
                    for index, record in enumerate(records)
                ],
                "is_forward": [record.get("is_forward", True) for record in records],
                "mode": ["car"] * len(records),
                "length_m": [record["length_m"] for record in records],
                "geometry_wkb": geometry,
                "highway": [record["highway"] for record in records],
                "service": pa.array(
                    [record.get("service") for record in records], type=pa.string()
                ),
                "oneway": pa.array(
                    [record.get("oneway") for record in records], type=pa.string()
                ),
                "maxspeed_kmh": [record["maxspeed_kmh"] for record in records],
                "speed_context": pa.array(
                    [record["speed_context"] for record in records], type=pa.string()
                ),
                "signal_count": [record.get("signal_count", 0) for record in records],
                "stop_count": [record.get("stop_count", 0) for record in records],
                "give_way_count": [
                    record.get("give_way_count", 0) for record in records
                ],
                "crossing_count": [
                    record.get("crossing_count", 0) for record in records
                ],
                "mini_roundabout_count": [
                    record.get("mini_roundabout_count", 0) for record in records
                ],
                "to_degree": [record.get("to_degree", 2) for record in records],
            }
        ),
        path,
    )


def _record(
    edge_key,
    wkt,
    *,
    length_m=100.0,
    highway="residential",
    maxspeed_kmh=None,
    speed_context="urban",
    **counts,
):
    return {
        "edge_key": edge_key,
        "wkt": wkt,
        "length_m": length_m,
        "highway": highway,
        "maxspeed_kmh": maxspeed_kmh,
        "speed_context": speed_context,
        **counts,
    }


def _config():
    config = load_network_config(ROOT / "config" / "network.yaml")
    car_speed = config.car_speed.model_copy(
        update={"fit_file": None, "edge_features_file": None}
    )
    return config.model_copy(update={"car_speed": car_speed})


def test_speed_command_logs_to_terminal_and_file(tmp_path, monkeypatch, capsys):
    from types import SimpleNamespace

    import mobgrid.osm.speeds as speeds

    config_path = tmp_path / "config" / "pilot.yaml"
    config_path.parent.mkdir()
    monkeypatch.setattr(speeds, "load_network_config", lambda path: _config())
    monkeypatch.setattr(
        speeds, "load_pilot_config",
        lambda path: SimpleNamespace(
            paths={"base": "data/base", "interim": "data/interim"}
        ),
    )
    monkeypatch.setattr(
        speeds, "open_connection", lambda: SimpleNamespace(close=lambda: None)
    )
    monkeypatch.setattr(
        speeds, "build_car_costs",
        lambda *args, **kwargs: speeds.CarCostSummary(
            1, 500, 1, 0.88, (("residential", 0.5),), "costs.parquet", 50
        ),
    )
    log = tmp_path / "speed.log"
    summary = tmp_path / "summary.md"
    assert speeds.main([
        "--state", "2021", "--pilot-config", str(config_path),
        "--report", str(tmp_path / "report.md"),
        "--log", str(log), "--summary", str(summary),
    ]) == 0
    assert "wrote 1 directed car costs" in capsys.readouterr().err
    assert "wrote 1 directed car costs" in log.read_text(encoding="utf-8")
    assert "88.0%" in summary.read_text(encoding="utf-8")


def test_class_context_default_is_used_only_when_maxspeed_is_null(tmp_path):
    edges = tmp_path / "edges.parquet"
    costs = tmp_path / "car_costs.parquet"
    _write_edges(
        edges,
        [
            _record("default", "LINESTRING (0 0, 100 0)"),
            _record(
                "rural_default",
                "LINESTRING (20000 0, 20100 0)",
                highway="trunk",
                speed_context="rural",
            ),
            _record(
                "tagged",
                "LINESTRING (10000 0, 10100 0)",
                maxspeed_kmh=30.0,
                speed_context="rural",
            ),
        ],
    )
    connection = duckdb.connect()
    try:
        summary = build_car_costs(connection, edges, costs, config=_config())
        rows = {
            row[0]: row[1:]
            for row in connection.execute(
                f"SELECT split_part(edge_key, ':', 1), time_s, is_urban, road_class, "
                f"speed_limit_bucket FROM read_parquet('{costs.as_posix()}')"
            ).fetchall()
        }
    finally:
        connection.close()

    assert rows["default"][0] == pytest.approx(7.2)
    assert rows["default"][1] is True
    assert rows["default"][2] == "residential"
    assert rows["default"][3]
    assert rows["rural_default"][0] == pytest.approx(100 * 3.6 / 80)
    assert rows["rural_default"][2] == "trunk"
    assert rows["rural_default"][3]
    assert rows["tagged"][0] == pytest.approx(12.0)
    assert rows["tagged"][1] is False
    assert rows["tagged"][2] == "residential"
    assert rows["tagged"][3]
    assert dict(summary.urban_length_share_by_class)["trunk"] == 0


def test_invalid_limits_use_same_cost_as_missing_limits(tmp_path):
    edges = tmp_path / "edges.parquet"
    costs = tmp_path / "car_costs.parquet"
    _write_edges(
        edges,
        [
            _record(str(index), f"LINESTRING ({index * 10000} 0, "
                    f"{index * 10000 + 100} 0)", maxspeed_kmh=value)
            for index, value in enumerate([None, 0.0, -5.0, float("nan"), 30.0])
        ],
    )
    with duckdb.connect() as connection:
        build_car_costs(connection, edges, costs, config=_config())
        times = dict(connection.execute(
            "SELECT split_part(edge_key, ':', 1), time_s FROM read_parquet(?)",
            [str(costs)],
        ).fetchall())
    for key in ("1", "2", "3"):
        assert times[key] == pytest.approx(times["0"])
    assert times["4"] == pytest.approx(12.0)


def test_unparseable_stored_limit_uses_missing_limit_default(tmp_path):
    edges = tmp_path / "edges.parquet"
    costs = tmp_path / "car_costs.parquet"
    _write_edges(edges, [
        _record("missing", "LINESTRING (0 0, 100 0)"),
        _record("invalid", "LINESTRING (10000 0, 10100 0)", maxspeed_kmh="bad"),
    ])
    with duckdb.connect() as connection:
        build_car_costs(connection, edges, costs, config=_config())
        times = connection.execute(
            "SELECT time_s FROM read_parquet(?)", [str(costs)]
        ).fetchall()
    assert [row[0] for row in times] == pytest.approx([7.2, 7.2])


def test_each_control_adds_one_delay_and_junction_delay_is_smaller(tmp_path):
    edges = tmp_path / "edges.parquet"
    costs = tmp_path / "car_costs.parquet"
    _write_edges(
        edges,
        [
            _record("none", "LINESTRING (0 0, 100 0)"),
            _record(
                "controls",
                "LINESTRING (10000 0, 10100 0)",
                signal_count=1,
                stop_count=1,
                give_way_count=1,
                crossing_count=1,
                mini_roundabout_count=1,
            ),
            _record(
                "junction",
                "LINESTRING (20000 0, 20100 0)",
                to_degree=3,
            ),
        ],
    )
    config = _config()
    connection = duckdb.connect()
    try:
        build_car_costs(connection, edges, costs, config=config)
        rows = dict(
            connection.execute(
                f"SELECT split_part(edge_key, ':', 1), time_s "
                f"FROM read_parquet('{costs.as_posix()}')"
            ).fetchall()
        )
    finally:
        connection.close()

    base = 100 * 3.6 / 50
    assert rows["controls"] - rows["none"] == pytest.approx(
        15 + 5 + 2 + 3
    )
    assert rows["junction"] - rows["none"] == pytest.approx(
        config.car_speed.delays.at_to_node_s
    )
    assert rows["none"] == pytest.approx(base)


def test_default_caps_and_directional_dual_carriageway(tmp_path):
    edges = tmp_path / "edges.parquet"
    costs = tmp_path / "car_costs.parquet"
    records = [
        _record("parking", "LINESTRING (0 0, 100 0)", highway="service",
                service="parking_aisle"),
        _record("trunk", "LINESTRING (10000 0, 10100 0)",
                highway="trunk", speed_context="rural"),
        _record("dual", "LINESTRING (20000 0, 20100 0)",
                highway="primary", speed_context="rural", oneway="yes"),
        _record("home", "LINESTRING (30000 0, 30100 0)",
                speed_context="motorway"),
        _record("explicit", "LINESTRING (40000 0, 40100 0)",
                highway="service", maxspeed_kmh=40.0),
        _record("crossing", "LINESTRING (50000 0, 50100 0)", crossing_count=1),
        _record("signal", "LINESTRING (60000 0, 60100 0)", signal_count=1),
    ]
    _write_edges(edges, records)
    connection = duckdb.connect()
    try:
        build_car_costs(connection, edges, costs, config=_config())
        times = dict(connection.execute(
            "SELECT split_part(edge_key, ':', 1), time_s FROM read_parquet(?)",
            [str(costs)],
        ).fetchall())
    finally:
        connection.close()
    assert times["parking"] == pytest.approx(100 * 3.6 / 20)
    assert times["trunk"] == pytest.approx(100 * 3.6 / 80)
    assert times["dual"] == pytest.approx(100 * 3.6 / 110)
    assert times["home"] == pytest.approx(100 * 3.6 / 50)
    assert times["explicit"] == pytest.approx(100 * 3.6 / 40)
    assert times["crossing"] == pytest.approx(100 * 3.6 / 50)
    assert times["signal"] == pytest.approx(100 * 3.6 / 50 + 15)


@pytest.mark.parametrize(
    ("highway", "expected_speed"),
    [
        ("living_street", 20), ("service", 20), ("track", 20),
        ("residential", 50), ("footway", 20), ("path", 20),
        ("cycleway", 20), ("pedestrian", 20), ("bridleway", 20),
    ],
)
def test_default_caps_apply_in_all_contexts(tmp_path, highway, expected_speed):
    edges = tmp_path / "edges.parquet"
    costs = tmp_path / "costs.parquet"
    _write_edges(edges, [
        _record("edge", "LINESTRING (0 0, 100 0)", highway=highway,
                speed_context="motorway")
    ])
    connection = duckdb.connect()
    try:
        build_car_costs(connection, edges, costs, config=_config())
        time_s = connection.execute(
            "SELECT time_s FROM read_parquet(?)", [str(costs)]
        ).fetchone()[0]
    finally:
        connection.close()
    assert time_s == pytest.approx(360 / expected_speed)


def test_class_realism_factor_scales_explicit_speed_limit(tmp_path):
    edges = tmp_path / "edges.parquet"
    costs = tmp_path / "car_costs.parquet"
    _write_edges(
        edges,
        [
            _record(
                "tagged",
                "LINESTRING (0 0, 100 0)",
                maxspeed_kmh=30.0,
            ),
        ],
    )
    config = _config()
    factors = dict(config.car_speed.realism_factor_by_highway)
    factors["residential"] = 0.5
    car_speed = config.car_speed.model_copy(
        update={"realism_factor_by_highway": factors}
    )
    config = config.model_copy(update={"car_speed": car_speed})
    connection = duckdb.connect()
    try:
        build_car_costs(connection, edges, costs, config=config)
        time_s, bucket = connection.execute(
            f"""
            SELECT time_s, speed_limit_bucket
            FROM read_parquet('{costs.as_posix()}')
            """
        ).fetchone()
    finally:
        connection.close()

    assert time_s == pytest.approx(24.0)
    assert bucket == "le_30"


def _fitted_config(tmp_path, records):
    fit_path = tmp_path / "free_flow_fit.json"
    fit_path.write_text(
        json.dumps(
            {
                "group_b_regime_boundary_kmh": 70.0,
                "groups": {
                    "A": {"status": "factor_one"},
                    "B50": {"status": "factor_one"},
                    "B70+": {
                        "status": "fitted",
                        "intercept": 0.0,
                        "coefficients": [
                            {
                                "term": "intersection_density_400m",
                                "coefficient": 0.1,
                                "impute": 0.0,
                                "mean": 0.0,
                                "scale": 1.0,
                                "training_min": 0.0,
                                "training_max": 10.0,
                            },
                            {
                                "term": "activity_density_4km_log",
                                "coefficient": 0.2,
                                "impute": 0.0,
                                "mean": 0.0,
                                "scale": 1.0,
                                "training_min": 0.0,
                                "training_max": 5.0,
                            },
                        ],
                    }
                }
            }
        ),
        encoding="utf-8",
    )
    features_path = tmp_path / "edge_features.parquet"
    pq.write_table(
        pa.table(
            {
                "edge_key": [f"{record['edge_key']}:0:car:f" for record in records],
                "group_name": ["B"] * len(records),
                "intersection_density_400m": [
                    record["intersection_density_400m"] for record in records
                ],
                "activity_density_4km_log": [
                    record["activity_density_4km_log"] for record in records
                ],
            }
        ),
        features_path,
    )
    config = _config()
    car_speed = config.car_speed.model_copy(
        update={
            "fit_file": fit_path,
            "edge_features_file": features_path,
        }
    )
    return config.model_copy(update={"car_speed": car_speed})


def test_fitted_speed_uses_group_coefficients_and_keeps_control_delays(tmp_path):
    records = [
        {
            **_record(
                "inside",
                "LINESTRING (0 0, 100 0)",
                highway="primary",
                maxspeed_kmh=80.0,
                speed_context="rural",
                signal_count=1,
            ),
            "intersection_density_400m": 5.0,
            "activity_density_4km_log": 2.0,
        }
    ]
    edges = tmp_path / "edges.parquet"
    costs = tmp_path / "costs.parquet"
    _write_edges(edges, records)
    connection = duckdb.connect()
    try:
        build_car_costs(
            connection,
            edges,
            costs,
            config=_fitted_config(tmp_path, records),
        )
        time_s = connection.execute(
            "SELECT time_s FROM read_parquet(?)", [str(costs)]
        ).fetchone()[0]
    finally:
        connection.close()

    expected_speed = 80.0 * np.exp(0.1 * 5.0 + 0.2 * 2.0)
    assert time_s == pytest.approx(100 * 3.6 / expected_speed + 15.0)


def test_fitted_speed_clips_predictors_to_training_range(tmp_path):
    records = [
        {
            **_record(
                "outside",
                "LINESTRING (0 0, 100 0)",
                highway="primary",
                maxspeed_kmh=80.0,
                speed_context="rural",
            ),
            "intersection_density_400m": 100.0,
            "activity_density_4km_log": -1.0,
        }
    ]
    edges = tmp_path / "edges.parquet"
    costs = tmp_path / "costs.parquet"
    _write_edges(edges, records)
    connection = duckdb.connect()
    try:
        build_car_costs(
            connection,
            edges,
            costs,
            config=_fitted_config(tmp_path, records),
        )
        time_s = connection.execute(
            "SELECT time_s FROM read_parquet(?)", [str(costs)]
        ).fetchone()[0]
    finally:
        connection.close()

    expected_speed = 80.0 * np.exp(0.1 * 10.0)
    assert time_s == pytest.approx(100 * 3.6 / expected_speed)


def test_regime_prediction_routes_on_actual_model_limit_and_small_group():
    from mobgrid.osm.speeds import _fit_log_speed_expression

    models = {
        "A": {"status": "factor_one", "segments": 199},
        "B50": {"status": "fitted", "intercept": np.log(0.9), "coefficients": []},
        "B70+": {"status": "fitted", "intercept": np.log(0.8), "coefficients": []},
        "C": {"status": "diagnostic_only"},
    }
    expression, _ = _fit_log_speed_expression(models, 70.0)
    con = duckdb.connect()
    try:
        rows = con.execute(
            f"""SELECT {expression} FROM (VALUES
            ('B', 50.0), ('B', 60.0), ('B', 70.0), ('A', 80.0), ('C', 30.0)
            ) AS f(group_name, speed_limit_kmh)"""
        ).fetchall()
    finally:
        con.close()
    assert [row[0] for row in rows] == pytest.approx([0.9, 0.9, 0.8, 1.0, None])
    models["B50"] = {"status": "factor_one", "segments": 199}
    expression, _ = _fit_log_speed_expression(models, 70.0)
    con = duckdb.connect()
    try:
        factor = con.execute(
            f"SELECT {expression} FROM (SELECT 'B' AS group_name, "
            "50.0 AS speed_limit_kmh) f"
        ).fetchone()[0]
    finally:
        con.close()
    assert factor == 1.0


def test_car_costs_use_resolved_limit_for_regime(tmp_path):
    records = [
        {
            **_record(
                str(limit), f"LINESTRING ({index * 10000} 0, {index * 10000 + 100} 0)",
                highway="primary", maxspeed_kmh=limit, speed_context="rural",
            ),
            "intersection_density_400m": 0.0,
            "activity_density_4km_log": 0.0,
        }
        for index, limit in enumerate((50.0, 60.0, 70.0))
    ]
    edges = tmp_path / "edges.parquet"
    output = tmp_path / "costs.parquet"
    _write_edges(edges, records)
    config = _fitted_config(tmp_path, records)
    config.car_speed.fit_file.write_text(
        json.dumps({
            "group_b_regime_boundary_kmh": 70.0,
            "groups": {
                "A": {"status": "factor_one"},
                "B50": {"status": "factor_one"},
                "B70+": {
                    "status": "fitted", "intercept": np.log(0.8), "coefficients": []
                },
                "C": {"status": "diagnostic_only"},
            },
        }),
        encoding="utf-8",
    )
    con = duckdb.connect()
    try:
        build_car_costs(con, edges, output, config=config)
        times = dict(con.execute(
            "SELECT split_part(edge_key, ':', 1), time_s FROM read_parquet(?)",
            [str(output)],
        ).fetchall())
    finally:
        con.close()
    assert times["50.0"] == pytest.approx(360 / 50)
    assert times["60.0"] == pytest.approx(360 / 60)
    assert times["70.0"] == pytest.approx(360 / (70 * 0.8))


def test_speed_without_fit_file_keeps_configured_speed_and_delays(tmp_path):
    edges = tmp_path / "edges.parquet"
    costs = tmp_path / "costs.parquet"
    _write_edges(
        edges,
        [
            _record(
                "baseline",
                "LINESTRING (0 0, 100 0)",
                highway="primary",
                maxspeed_kmh=80.0,
                speed_context="rural",
                signal_count=1,
            )
        ],
    )
    connection = duckdb.connect()
    try:
        build_car_costs(connection, edges, costs, config=_config())
        time_s = connection.execute(
            "SELECT time_s FROM read_parquet(?)", [str(costs)]
        ).fetchone()[0]
    finally:
        connection.close()

    assert time_s == pytest.approx(100 * 3.6 / 80.0 + 15.0)


def test_density_threshold_maximises_label_agreement_and_reports_urban_share(
    tmp_path, caplog,
):
    edges = tmp_path / "edges.parquet"
    costs = tmp_path / "car_costs.parquet"
    report = tmp_path / "car_speeds.md"
    caplog.set_level("INFO", logger="mobgrid.osm.speeds")
    _write_edges(
        edges,
        [
            _record(
                "urban",
                "LINESTRING (0 0, 200 0)",
                length_m=200.0,
                speed_context="urban",
            ),
            _record(
                "rural",
                "LINESTRING (10000 0, 10100 0)",
                speed_context="rural",
            ),
            _record(
                "inferred",
                "LINESTRING (0 10, 100 10)",
                speed_context=None,
            ),
        ],
    )
    connection = duckdb.connect()
    try:
        config = _config()
        car_speed = config.car_speed.model_copy(
            update={"context_rule": "road_density"}
        )
        config = config.model_copy(update={"car_speed": car_speed})
        summary = build_car_costs(connection, edges, costs, config=config)
        inferred_urban = connection.execute(
            f"""
            SELECT is_urban
            FROM read_parquet('{costs.as_posix()}')
            WHERE split_part(edge_key, ':', 1) = 'inferred'
            """
        ).fetchone()[0]
    finally:
        connection.close()

    assert summary.density_agreement == pytest.approx(1.0)
    assert "density calculation completed in" in caplog.text
    assert "car costs completed in" in caplog.text
    assert 0.1 < summary.density_threshold_km <= 0.3
    assert inferred_urban is True
    shares = dict(summary.urban_length_share_by_class)
    assert shares["residential"] == pytest.approx(0.75)
    write_car_speed_report(summary, report, state=2021, area="pilot")
    contents = report.read_text(encoding="utf-8")
    assert "Length-weighted urban/rural label agreement: 100.0%" in contents
    assert "residential" in contents
    assert "75.0%" in contents


def test_grid_density_splits_lines_and_counts_two_way_roads_once(tmp_path):
    edges = tmp_path / "edges.parquet"
    costs = tmp_path / "costs.parquet"
    _write_edges(edges, [
        _record("forward", "LINESTRING (-525 25, 525 25)", length_m=1050,
                speed_context=None, way_id=7),
        _record("reverse", "LINESTRING (525 25, -525 25)", length_m=1050,
                speed_context=None, way_id=7, is_forward=False),
        _record("outside", "LINESTRING (0 575, 100 575)", length_m=100,
                speed_context=None, way_id=8),
    ])
    connection = duckdb.connect()
    try:
        build_car_costs(connection, edges, costs, config=_config())
        total = connection.execute(
            "SELECT sum(length_m) FROM _car_density_cells"
        ).fetchone()[0]
        densities = dict(connection.execute(
            "SELECT split_part(edge_key, ':', 1), road_density_km "
            "FROM _car_edge_densities"
        ).fetchall())
    finally:
        connection.close()
    assert total == pytest.approx(1150)
    assert densities["forward"] == pytest.approx(1.025, abs=1e-9)
    assert densities["reverse"] == pytest.approx(densities["forward"], abs=1e-9)


def test_rasterization_handles_grid_corners_and_negative_boundaries():
    x, y, lengths = _rasterize_lines(
        np.array([50.0, 0.0]), np.array([50.0, 0.0]),
        np.array([-50.0, -100.0]), np.array([-50.0, 0.0]), 50.0,
    )
    cells = {}
    for cx, cy, length in zip(x, y, lengths, strict=True):
        cells[(cx, cy)] = cells.get((cx, cy), 0) + length
    diagonal = 50 * np.sqrt(2)
    assert cells == pytest.approx({
        (0, 0): diagonal,
        (-1, -1): diagonal,
        (-1, 0): 50,
        (-2, 0): 50,
    })


def test_focal_disc_excludes_diagonal_outside_and_crosses_tiles(tmp_path):
    edges = tmp_path / "edges.parquet"
    _write_edges(edges, [
        _record("center", "LINESTRING (20 25, 30 25)", length_m=10),
        _record("inside", "LINESTRING (350 375, 360 375)", length_m=10),
        _record("outside", "LINESTRING (400 425, 410 425)", length_m=10),
        _record("west", "LINESTRING (25570 25, 25580 25)", length_m=10),
        _record("east", "LINESTRING (25620 25, 25630 25)", length_m=10),
    ])
    connection = duckdb.connect()
    try:
        build_car_costs(connection, edges, tmp_path / "costs.parquet", config=_config())
        densities = dict(connection.execute(
            "SELECT split_part(edge_key, ':', 1), road_density_km "
            "FROM _car_edge_densities"
        ).fetchall())
    finally:
        connection.close()
    assert densities["center"] == pytest.approx(0.02, abs=1e-9)
    assert densities["west"] == pytest.approx(0.02, abs=1e-9)
    assert densities["east"] == pytest.approx(0.02, abs=1e-9)


@pytest.mark.parametrize("invalid", [0, -50, float("inf"), float("nan")])
def test_density_grid_cell_must_be_positive_and_finite(invalid):
    density = _config().car_speed.urban_density
    with pytest.raises(ValueError):
        type(density).model_validate({**density.model_dump(), "grid_cell_m": invalid})


def test_density_checkpoint_reuses_and_invalidates(tmp_path, monkeypatch):
    import mobgrid.osm.speeds as speeds

    edges = tmp_path / "edges.parquet"
    _write_edges(edges, [_record("edge", "LINESTRING (0 0, 100 0)")])
    output = tmp_path / "costs.parquet"
    cache = tmp_path / "cache"
    calls = []
    original = speeds._grid_density

    def tracked(*args):
        calls.append(1)
        return original(*args)

    monkeypatch.setattr(speeds, "_grid_density", tracked)
    config = _config()
    connection = duckdb.connect()
    try:
        build_car_costs(connection, edges, output, config=config, cache_directory=cache)
        build_car_costs(connection, edges, output, config=config, cache_directory=cache)
        changed_density = config.car_speed.urban_density.model_copy(
            update={"grid_cell_m": 25}
        )
        changed_car = config.car_speed.model_copy(
            update={"urban_density": changed_density}
        )
        changed = config.model_copy(update={"car_speed": changed_car})
        build_car_costs(
            connection, edges, output, config=changed, cache_directory=cache
        )
        _write_edges(edges, [_record("edge", "LINESTRING (0 0, 150 0)")])
        build_car_costs(
            connection, edges, output, config=changed, cache_directory=cache
        )
    finally:
        connection.close()
    assert len(calls) == 3


def test_intersection_density_checkpoint_reuses_and_invalidates(
    tmp_path, monkeypatch
):
    import mobgrid.osm.speeds as speeds

    edges = tmp_path / "edges.parquet"
    _write_edges(
        edges,
        [_record("edge", "LINESTRING (0 0, 100 0)", to_degree=3)],
    )
    output = tmp_path / "costs.parquet"
    cache = tmp_path / "cache"
    calls = []
    original = speeds.build_intersection_density

    def tracked(*args, **kwargs):
        calls.append(1)
        return original(*args, **kwargs)

    monkeypatch.setattr(speeds, "build_intersection_density", tracked)
    config = _config()
    connection = duckdb.connect()
    try:
        build_car_costs(connection, edges, output, config=config,
                        cache_directory=cache)
        build_car_costs(connection, edges, output, config=config,
                        cache_directory=cache)
        fit = config.radar_speeds.fit.model_copy(
            update={"spatial_index_cell_m": 100}
        )
        radar = config.radar_speeds.model_copy(update={"fit": fit})
        changed = config.model_copy(update={"radar_speeds": radar})
        build_car_costs(connection, edges, output, config=changed,
                        cache_directory=cache)
        _write_edges(edges, [_record("edge", "LINESTRING (0 0, 150 0)")])
        build_car_costs(connection, edges, output, config=changed,
                        cache_directory=cache)
    finally:
        connection.close()

    assert len(calls) == 3


def test_monaco_car_density_runs_without_rural_labels(tmp_path):
    edges = ROOT / "tests" / "fixtures" / "osm_monaco_baseline.parquet"
    connection = duckdb.connect()
    try:
        summary = build_car_costs(
            connection, edges, tmp_path / "costs.parquet", config=_config()
        )
    finally:
        connection.close()
    assert summary.edge_count == 2364
    assert summary.density_agreement is None
    assert summary.density_threshold_km == (
        _config().car_speed.urban_density.fallback_threshold_km
    )


def test_context_rule_default_is_intersection_density():
    config = _config()

    assert config.car_speed.context_rule == "intersection_density"
    assert config.car_speed.intersection_density_threshold_per_km2 == pytest.approx(
        45.757046
    )


def test_context_rules_classify_the_same_edges_differently(tmp_path):
    edges = tmp_path / "edges.parquet"
    records = [
        _record(
            "target",
            "LINESTRING (-50 0, 50 0)",
            speed_context=None,
            to_node_id=10_000,
        )
    ]
    for index in range(24):
        angle = 2 * np.pi * index / 24
        x, y = 100 * np.cos(angle), 100 * np.sin(angle)
        records.append(
            _record(
                f"junction-{index}",
                f"LINESTRING ({x - 5} {y}, {x} {y})",
                length_m=5,
                speed_context=None,
                to_node_id=index,
                to_degree=3,
            )
        )
    _write_edges(edges, records)

    results = {}
    for rule in ("road_density", "intersection_density"):
        config = _config()
        car_speed = config.car_speed.model_copy(update={"context_rule": rule})
        config = config.model_copy(update={"car_speed": car_speed})
        connection = duckdb.connect()
        try:
            costs = tmp_path / f"{rule}.parquet"
            build_car_costs(connection, edges, costs, config=config)
            results[rule] = connection.execute(
                "SELECT is_urban FROM read_parquet(?) "
                "WHERE split_part(edge_key, ':', 1) = 'target'",
                [str(costs)],
            ).fetchone()[0]
        finally:
            connection.close()

    assert results == {"road_density": False, "intersection_density": True}


def test_tagged_context_precedes_selected_inference_rule(tmp_path):
    edges = tmp_path / "edges.parquet"
    _write_edges(
        edges,
        [
            _record(
                "tagged-urban",
                "LINESTRING (0 0, 100 0)",
                speed_context="urban",
                to_node_id=1,
                to_degree=3,
            ),
            _record(
                "tagged-rural",
                "LINESTRING (0 0, 100 0)",
                speed_context="rural",
                to_node_id=2,
                to_degree=3,
            ),
        ],
    )
    config = _config()
    connection = duckdb.connect()
    try:
        costs = tmp_path / "costs.parquet"
        build_car_costs(connection, edges, costs, config=config)
        rows = connection.execute(
            "SELECT split_part(edge_key, ':', 1), is_urban "
            "FROM read_parquet(?) ORDER BY 1",
            [str(costs)],
        ).fetchall()
    finally:
        connection.close()

    assert rows == [
        ("tagged-rural", False),
        ("tagged-urban", True),
    ]
