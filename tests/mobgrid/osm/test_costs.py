"""Integration tests for the resumable section 8.1 cost stage."""

import json
import math
from pathlib import Path
from shutil import copyfile

import duckdb
import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq
import pytest
import yaml
from mobgrid.osm.config import load_network_config
from mobgrid.osm.edges import build_directed_edges

ROOT = Path(__file__).resolve().parents[3]


def test_national_models_require_fit_and_record_peak_fallback(tmp_path):
    from mobgrid.osm import costs

    network = load_network_config(ROOT / "config" / "network.yaml")
    settings = costs.NationalCostsConfig(
        speed_fit_models={2021: Path("fit.json"), 2023: Path("fit_2023.json")},
        peak_model=Path("national_peak.json"),
    )
    with pytest.raises(
        FileNotFoundError, match=r"python -m mobgrid\.osm\.national_speed_fit"
    ):
        costs._national_models(tmp_path, 2021, network, settings)
    (tmp_path / "fit.json").write_text("{}", encoding="utf-8")
    with pytest.raises(FileNotFoundError, match=r"national_speed_fit --state 2023"):
        costs._national_models(tmp_path, 2023, network, settings)
    assert network.avatar is not None
    assert network.avatar.peak_factors is not None
    pilot = tmp_path / network.avatar.peak_factors.peak_model_path
    pilot.parent.mkdir(parents=True)
    pilot.write_text('{"status":"fitted","models":{}}', encoding="utf-8")
    fit, peak, provisional = costs._national_models(tmp_path, 2021, network, settings)
    assert (fit, peak, provisional) == (tmp_path / "fit.json", pilot, True)
    national = tmp_path / "national_peak.json"
    national.write_text('{"status":"invalid"}', encoding="utf-8")
    with pytest.raises(ValueError, match="invalid peak model"):
        costs._national_models(tmp_path, 2021, network, settings)
    national.write_text('{"status":"fitted","models":{}}', encoding="utf-8")
    assert costs._national_models(tmp_path, 2021, network, settings) == (
        fit, national, False
    )


def test_national_peak_allows_areas_without_national_class_edges(tmp_path):
    import shapely
    from mobgrid.osm import costs

    network = load_network_config(ROOT / "config" / "network.yaml")
    output = tmp_path / "output"
    cache = tmp_path / "cache"
    output.mkdir()
    cache.mkdir()
    edges = tmp_path / "edges.parquet"
    nodes = tmp_path / "nodes.parquet"
    origins = tmp_path / "origins.parquet"
    jobs = tmp_path / "jobs.parquet"
    features = tmp_path / "features.parquet"
    fit = tmp_path / "fit.json"
    peak = tmp_path / "peak.json"
    pq.write_table(pa.Table.from_pylist([{
        "edge_key": "road", "mode": "car", "highway": "primary", "length_m": 100.0,
        "geometry_wkb": shapely.to_wkb(shapely.LineString([(0, 0), (100, 0)])),
    }]), edges)
    pq.write_table(pa.Table.from_pylist([{
        "edge_key": "road", "road_class": "primary", "link_indicator": 0.0,
        "lanes_value": 2.0, "lanes_missing": 0.0, "intersection_spacing_m": 500.0,
        "intersection_density_400m": 1.0, "activity_density_400m_log": 1.0,
        "activity_density_4km_log": 1.0,
    }]), features)
    pq.write_table(pa.table({"cell_id": [1], "ind": [3.0]}), origins)
    pq.write_table(pa.table({"cell_id": [1], "jobs": [2.0]}), jobs)
    pq.write_table(pa.table({
        "edge_key": ["road"], "time_s": [10.0], "is_urban": [False],
        "road_class": ["primary"], "speed_limit_bucket": ["primary"],
    }), output / "car_costs.parquet")
    fit.write_text("{}", encoding="utf-8")
    peak.write_text(json.dumps({
        "models": {
            f"{period}|{day}": {
                "intercept": 0.0, "coefficients": [], "coefficient_values": [],
                "duan_smearing_factor": 1.0,
            }
            for period in ("AM peak", "PM peak", "interpeak")
            for day in ("school-term-weekday", "school-holiday-weekday")
        },
    }), encoding="utf-8")
    paths = costs.NationalCostPaths(
        edges=edges, nodes=nodes, origins=origins, jobs=jobs, output=output,
        cache=cache, unfitted=tmp_path / "unfitted",
    )
    with duckdb.connect() as con:
        costs._national_peak_costs(
            con, paths=paths, features=features, origins=origins, jobs=jobs, fit=fit,
            peak=peak, provisional=True, network=network,
        )
    assert pq.read_table(output / "car_peak_factors.parquet").num_rows == 0
    periods = list(output.glob("car_costs_*_school-*-weekday.parquet"))
    assert len(periods) == 1
    assert periods[0].name == "car_costs_am_school-term-weekday.parquet"
    assert all(pq.read_table(path)["time_s"].to_pylist() == [10.0] for path in periods)


def test_national_area_costs_use_models_and_refresh_provisional_peak(
    tmp_path, monkeypatch,
):
    from common import national as runner
    from common.areas import resolve_area
    from mobgrid.osm import avatar_factors, costs, elevation

    root = tmp_path
    area = root / "data" / "areas" / "d90"
    for config in (root / "config", area / "config"):
        config.mkdir(parents=True)
        for name in ("pilot.yaml", "network.yaml", "energy.yaml",
                     "avatar_national.yaml", "national_costs.yaml"):
            copyfile(ROOT / "config" / name, config / name)
        network_data = yaml.safe_load(
            (config / "network.yaml").read_text(encoding="utf-8")
        )
        network_data["speed_features"]["batch_segments"] = 1
        (config / "network.yaml").write_text(
            yaml.safe_dump(network_data), encoding="utf-8"
        )
    interim = area / "data" / "interim" / "osm" / "2021" / "national_roads"
    interim.mkdir(parents=True)
    base = area / "data" / "base" / "network" / "2021" / "national"
    grids = area / "data" / "interim" / "bdalti"
    grids.mkdir(parents=True)
    (grids / "synthetic.asc").write_text("synthetic", encoding="ascii")
    with duckdb.connect() as con:
        con.execute("""
            COPY (SELECT * FROM (VALUES
              (1::BIGINT, map {'highway': 'motorway', 'oneway': 'no'},
               [1,2]::BIGINT[]),
              (2::BIGINT, map {'highway': 'unclassified', 'maxspeed': '50'},
               [2,3]::BIGINT[])
            ) t(way_id, tags, refs)) TO ? (FORMAT PARQUET)
        """, [str(interim / "ways.parquet")])
        con.execute("""
            COPY (SELECT i::BIGINT AS node_id, map()::MAP(VARCHAR, VARCHAR) AS tags,
                         44.0 AS lat, 0.01 + i * 0.001 AS lon
                  FROM range(1, 4) t(i)) TO ? (FORMAT PARQUET)
        """, [str(interim / "nodes.parquet")])
        build_directed_edges(
            con, interim / "ways.parquet", interim / "nodes.parquet", base,
            config=load_network_config(area / "config" / "network.yaml"),
        )
    edge_path = base / "edges.parquet"
    edge_table = pq.read_table(edge_path)
    edge_table = edge_table.set_column(
        edge_table.schema.get_field_index("maxspeed_kmh"), "maxspeed_kmh",
        pc.if_else(
            pc.equal(edge_table["highway"], "unclassified"), 69.999999,
            edge_table["maxspeed_kmh"],
        ),
    )
    pq.write_table(edge_table, edge_path)
    monkeypatch.setattr(
        elevation, "sample_elevations", lambda paths, x, y: np.zeros(len(x))
    )
    monkeypatch.setattr(elevation, "nodes_without_tile", lambda paths, x, y: 0)
    common_args = [
        "--state", "2021", "--pilot-config", str(area / "config" / "pilot.yaml"),
        "--network-config", str(area / "config" / "network.yaml"),
        "--energy-config", str(area / "config" / "energy.yaml"),
    ]
    assert elevation.main(common_args + [
        "--area", "national", "--ways-area", "national_roads"
    ]) == 0
    coords = pq.read_table(base / "nodes.parquet").to_pylist()[0]
    cell = (int(coords["y"]) // 200) * 100000 + int(coords["x"]) // 200
    national = root / "data" / "base" / "national" / "2021"
    national.mkdir(parents=True)
    pq.write_table(pa.table({"cell_id": [cell], "ind": [1000000.0]}),
                   national / "origins_200m.parquet")
    pq.write_table(pa.table({"cell_id": [cell], "jobs": [1000.5]}),
                   national / "jobs_200m.parquet")
    network = load_network_config(area / "config" / "network.yaml")
    fit = root / "data" / "interim" / "speeds" / "national" / "2021" / "speed_fit.json"
    fit.parent.mkdir(parents=True)
    args = common_args + ["--department-area", "d90", "--repo-root", str(root)]
    with pytest.raises(FileNotFoundError, match=r"national_speed_fit --state 2021"):
        costs.main(args)
    fit.write_text(json.dumps({
        "group_b_regime_boundary_kmh": (
            network.radar_speeds.fit.group_b_regime_boundary_kmh
        ),
        "groups": {
            "A": {"status": "fitted", "intercept": math.log(0.8), "coefficients": []},
            "B50": {
                "status": "fitted", "intercept": 0.0, "coefficients": [{
                    "term": "activity_density_400m_log", "coefficient": -0.05,
                    "mean": 0.0, "scale": 1.0, "impute": 0.0,
                    "training_min": 0.0, "training_max": 20.0,
                }],
            },
            "B70+": {"status": "factor_one"},
        },
    }), encoding="utf-8")
    fit_signature = {
        "state": 2021,
        "network": costs._file_signature(root / "config" / "network.yaml"),
    }
    costs._save_checkpoint(fit.with_suffix(".checkpoint.json"), fit_signature, fit)
    assert network.avatar is not None and network.avatar.peak_factors is not None
    pilot = root / network.avatar.peak_factors.peak_model_path
    pilot.parent.mkdir(parents=True)

    def peak_model(factor):
        return {
            "status": "fitted",
            "models": {
                f"{period}|{day}": {
                    "intercept": math.log(factor), "coefficients": [],
                    "coefficient_values": [], "duan_smearing_factor": 1.0,
                }
                for period in ("AM peak", "PM peak", "interpeak")
                for day in ("school-term-weekday", "school-holiday-weekday")
            },
        }

    pilot.write_text(json.dumps(peak_model(1.5)), encoding="utf-8")
    assert costs.main(args) == 0
    for name in ("resources.yaml", "resources_network.yaml"):
        copyfile(ROOT / "config" / name, root / "config" / name)
    (root / "data" / "raw").mkdir()
    monkeypatch.setenv("PYTHONPATH", str(ROOT / "packages"))
    spec = resolve_area("d90", root)
    steps = runner.build_steps([2021], ["costs"], None)
    assert runner.run_area(spec, root, steps).steps["costs_2021"].status == "done"
    metadata = base / "car_peak_model.json"
    assert json.loads(metadata.read_text(encoding="utf-8"))["provisional"] is True
    car = pq.read_table(base / "car_costs.parquet").to_pylist()
    unfitted = pq.read_table(
        root / "data" / "interim" / "speeds" / "national" / "2021" / "d90"
        / "unfitted" / "car_costs.parquet"
    ).to_pylist()
    unfitted_times = {row["edge_key"]: row["time_s"] for row in unfitted}
    assert any(row["time_s"] > unfitted_times[row["edge_key"]] for row in car)
    cache = area / "data" / "interim" / "osm" / "2021" / "national" / "costs"
    assert len(list((cache / "feature_parts").glob("*.parquet"))) == 2
    feature_rows = pq.read_table(cache / "edge_features.parquet").to_pylist()
    assert any(
        row["group_name"] == "B" and row["activity_density_400m_log"] is not None
        for row in feature_rows
    )
    am = base / "car_costs_am_school-term-weekday.parquet"
    baseline = pq.read_table(am).to_pylist()
    car_times = {row["edge_key"]: row["time_s"] for row in car}
    assert any(row["time_s"] > car_times[row["edge_key"]] for row in baseline)
    assert network.national_car_periods == ("am_school_term_weekday",)
    assert not list(base.glob("car_costs_*_school-holiday-weekday.parquet"))
    assert not list(base.glob("car_costs_pm_*.parquet"))
    assert not list(base.glob("car_costs_interpeak_*.parquet"))
    factors = pq.read_table(base / "car_peak_factors.parquet")
    assert set(factors["period"].to_pylist()) == {"AM peak"}
    assert set(factors["day_type"].to_pylist()) == {"school-term-weekday"}
    active = base / "active_costs.parquet"
    active_time = active.stat().st_mtime_ns
    am_time = am.stat().st_mtime_ns
    assert costs.main(args) == 0
    assert am.stat().st_mtime_ns == am_time
    peak_parts = list((cache / "peak_parts").glob("*.parquet"))
    peak_part_times = [path.stat().st_mtime_ns for path in peak_parts]
    assert peak_parts
    (base / "car_peak_factors.parquet").unlink()
    assert costs.main(args) == 0
    assert [path.stat().st_mtime_ns for path in peak_parts] == peak_part_times
    assert len(peak_parts) >= 2
    factors = base / "car_peak_factors.parquet"
    original_factors = pq.read_table(factors).sort_by(
        [("edge_key", "ascending"), ("period", "ascending"), ("day_type", "ascending")]
    ).to_pylist()
    factors.unlink()
    peak_parts[0].unlink()
    read_inputs = avatar_factors._read_application_inputs

    def reverse_inputs(*args, **kwargs):
        edges, features = read_inputs(*args, **kwargs)
        order = pa.array(list(reversed(range(len(edges)))), type=pa.int64())
        return edges.take(order), features.take(order)

    monkeypatch.setattr(avatar_factors, "_read_application_inputs", reverse_inputs)
    assert costs.main(args) == 0
    monkeypatch.setattr(avatar_factors, "_read_application_inputs", read_inputs)
    assert pq.read_table(factors).sort_by(
        [("edge_key", "ascending"), ("period", "ascending"), ("day_type", "ascending")]
    ).to_pylist() == original_factors
    pm = base / "car_costs_pm_school-term-weekday.parquet"
    assert not pm.exists()
    am.unlink()
    assert costs.main(args) == 0
    assert am.is_file()
    assert not pm.exists()
    national_peak = (
        root / "data" / "interim" / "avatar" / "national" / "peak_model.json"
    )
    national_peak.parent.mkdir(parents=True)
    national_peak.write_text(json.dumps(peak_model(2.0)), encoding="utf-8")
    assert runner.run_area(spec, root, steps).steps["costs_2021"].status == "done"
    assert json.loads(metadata.read_text(encoding="utf-8"))["provisional"] is False
    assert json.loads(metadata.read_text(encoding="utf-8"))["status"] == "complete"
    assert active.stat().st_mtime_ns == active_time
    updated = {row["edge_key"]: row["time_s"] for row in pq.read_table(am).to_pylist()}
    assert any(updated[row["edge_key"]] > row["time_s"] for row in baseline)
    national_peak.unlink()
    write_periods = avatar_factors.write_period_car_costs

    def fail_periods(**kwargs):
        raise RuntimeError("interrupted peak output")

    monkeypatch.setattr(avatar_factors, "write_period_car_costs", fail_periods)
    with pytest.raises(RuntimeError, match="interrupted peak output"):
        costs.main(args)
    interrupted = json.loads(metadata.read_text(encoding="utf-8"))
    assert interrupted["provisional"] is True
    assert interrupted["status"] == "incomplete"
    monkeypatch.setattr(avatar_factors, "write_period_car_costs", write_periods)
    national_peak.write_text(json.dumps(peak_model(2.0)), encoding="utf-8")
    assert costs.main(args) == 0
    costs._save_checkpoint(
        fit.with_suffix(".checkpoint.json"), {**fit_signature, "state": 2023}, fit,
    )
    with pytest.raises(ValueError, match="stale or for another state"):
        costs.main(args)
    costs._save_checkpoint(fit.with_suffix(".checkpoint.json"), fit_signature, fit)
    fit_model = json.loads(fit.read_text(encoding="utf-8"))
    fit_model["groups"]["A"]["intercept"] = math.log(0.6)
    fit.write_text(json.dumps(fit_model), encoding="utf-8")
    with pytest.raises(ValueError, match="stale or for another state"):
        costs.main(args)
    costs._save_checkpoint(fit.with_suffix(".checkpoint.json"), fit_signature, fit)
    assert costs.main(args) == 0
    fitted_again = {
        row["edge_key"]: row["time_s"]
        for row in pq.read_table(base / "car_costs.parquet").to_pylist()
    }
    assert any(fitted_again[row["edge_key"]] > row["time_s"] for row in car)
    assert active.stat().st_mtime_ns == active_time


def test_cost_stage_recomputes_after_speed_change_without_rebuilding_edges(
    tmp_path, monkeypatch, capsys
):
    import mobgrid.osm.costs as costs
    import mobgrid.osm.elevation as elevation

    config_dir = tmp_path / "config"
    config_dir.mkdir()
    for name in ("pilot.yaml", "network.yaml", "energy.yaml"):
        copyfile(ROOT / "config" / name, config_dir / name)
    network_data = yaml.safe_load(
        (config_dir / "network.yaml").read_text(encoding="utf-8")
    )
    network_data["car_speed"]["fit_file"] = None
    network_data["car_speed"]["edge_features_file"] = None
    network_data["car_speed"]["fit_report_path"] = None
    (config_dir / "network.yaml").write_text(
        yaml.safe_dump(network_data), encoding="utf-8"
    )
    interim = tmp_path / "data" / "interim" / "osm" / "2021" / "pilot"
    interim.mkdir(parents=True)
    base = tmp_path / "data" / "base" / "network" / "2021" / "pilot"
    grid_dir = tmp_path / "data" / "interim" / "bdalti"
    grid_dir.mkdir(parents=True)
    (grid_dir / "synthetic.asc").write_text("synthetic", encoding="ascii")
    connection = duckdb.connect()
    connection.execute(
        """
        COPY (SELECT 1::BIGINT AS way_id,
                     map {'highway': 'primary', 'zone:traffic': 'FR:urban'}
                         AS tags, [1, 2]::BIGINT[] AS refs)
        TO ? (FORMAT PARQUET)
    """,
        [str(interim / "ways.parquet")],
    )
    connection.execute(
        """
        COPY (SELECT i::BIGINT AS node_id, map()::MAP(VARCHAR, VARCHAR) AS tags,
                     44.0 AS lat, 0.01 + i * 0.001 AS lon
              FROM range(1, 3) t(i))
        TO ? (FORMAT PARQUET)
    """,
        [str(interim / "nodes.parquet")],
    )
    network_path = config_dir / "network.yaml"
    energy_path = config_dir / "energy.yaml"
    network = load_network_config(network_path)
    build_directed_edges(
        connection,
        interim / "ways.parquet",
        interim / "nodes.parquet",
        base,
        config=network,
    )
    monkeypatch.setattr(
        elevation, "sample_elevations", lambda paths, x, y: np.zeros(len(x))
    )
    monkeypatch.setattr(elevation, "nodes_without_tile", lambda paths, x, y: 0)
    report = tmp_path / "step06.md"
    report.write_text("# Step 6\n", encoding="utf-8")
    args = [
        "--state",
        "2021",
        "--pilot-config",
        str(config_dir / "pilot.yaml"),
        "--network-config",
        str(network_path),
        "--energy-config",
        str(energy_path),
        "--report",
        str(report),
    ]
    assert costs.main(args) == 0
    elevation_report = tmp_path / "docs" / "data" / "step06_elevation_pilot.md"
    assert elevation_report.is_file()
    assert not elevation_report.with_name("step06_elevation_pilot_2021.md").exists()
    edges = base / "edges.parquet"
    output = base / "edge_costs.parquet"
    original_edges = edges.read_bytes()
    edge_mtime = edges.stat().st_mtime_ns
    before = pq.read_table(output)
    assert before.num_rows == pq.read_table(edges).num_rows
    assert len(set(before.column("edge_key").to_pylist())) == before.num_rows
    assert before.schema.field("walk_time_s").type == pa.float32()
    assert before.schema.field("length_m").type == pa.float32()
    assert "null elevation" in report.read_text(encoding="utf-8").lower()
    assert "urban" in report.read_text(encoding="utf-8").lower()
    terminal = capsys.readouterr().err
    for stage in ("loading", "walk", "speed tables", "bike riding", "stops", "writing"):
        assert stage in terminal

    completed_checkpoint = interim / "costs" / "completed.json"
    active_checkpoint = interim / "costs" / "active.json"
    for path, version in ((completed_checkpoint, 1), (active_checkpoint, 2)):
        saved = json.loads(path.read_text(encoding="utf-8"))
        saved["signature"]["version"] = version
        path.write_text(json.dumps(saved), encoding="utf-8")
    active_calls = []
    original_active = costs.enrich_active_edge_costs
    with monkeypatch.context() as patch:
        def unexpected(*args, **kwargs):
            raise AssertionError("matching elevation or car checkpoint was not reused")

        def count_active(*args, **kwargs):
            active_calls.append(True)
            return original_active(*args, **kwargs)

        patch.setattr(elevation, "enrich_edges_with_elevation", unexpected)
        patch.setattr(costs.speeds, "build_car_costs", unexpected)
        patch.setattr(costs, "enrich_active_edge_costs", count_active)
        assert costs.main(args) == 0
    assert active_calls == [True]
    assert edges.stat().st_mtime_ns == edge_mtime

    old_report = elevation_report.with_name("step06_elevation_pilot_2021.md")
    copyfile(elevation_report, old_report)
    checkpoint = interim / "elevation" / "completed.json"
    previous = json.loads(checkpoint.read_text(encoding="utf-8"))
    previous["report"] = elevation._file_signature(old_report)
    checkpoint.write_text(json.dumps(previous), encoding="utf-8")
    with monkeypatch.context() as patch:
        def unexpected_elevation(*args, **kwargs):
            raise AssertionError("matching elevation checkpoint was not reused")

        patch.setattr(elevation, "enrich_edges_with_elevation", unexpected_elevation)
        assert costs.main(args) == 0
    assert json.loads(checkpoint.read_text(encoding="utf-8"))["report"] == (
        elevation._file_signature(old_report)
    )

    with monkeypatch.context() as patch:
        def unexpected_join(*args, **kwargs):
            raise AssertionError("completed output was recomputed")

        patch.setattr(costs, "_write_costs", unexpected_join)
        assert costs.main(args) == 0

    output.unlink()
    with monkeypatch.context() as patch:

        def unexpected(*args, **kwargs):
            raise AssertionError("completed cost substage was recomputed")

        patch.setattr(costs.speeds, "build_car_costs", unexpected)
        patch.setattr(costs, "enrich_active_edge_costs", unexpected)
        assert costs.main(args) == 0

    config = yaml.safe_load(energy_path.read_text(encoding="utf-8"))
    config["walking"]["v0_kmh"] *= 2
    energy_path.write_text(yaml.safe_dump(config), encoding="utf-8")
    assert costs.main(args) == 0
    after = pq.read_table(output)
    before_walk = next(row for row in before.to_pylist() if row["walk_time_s"])
    after_walk = next(row for row in after.to_pylist() if row["walk_time_s"])
    assert after_walk["walk_time_s"] == pytest.approx(
        before_walk["walk_time_s"] / 2, rel=1e-6
    )
    assert edges.stat().st_mtime_ns == edge_mtime
    assert edges.read_bytes() == original_edges
    before_car = next(row for row in after.to_pylist() if row["car_time_s"])
    network_data = yaml.safe_load(network_path.read_text(encoding="utf-8"))
    network_data["car_speed"]["defaults_kmh_by_context"]["urban"] = 40
    network_path.write_text(yaml.safe_dump(network_data), encoding="utf-8")
    assert costs.main(args) == 0
    after_car = next(
        row for row in pq.read_table(output).to_pylist() if row["car_time_s"]
    )
    assert after_car["car_time_s"] == pytest.approx(
        before_car["car_time_s"] * 1.25, rel=1e-6
    )
    build_directed_edges(
        connection,
        interim / "ways.parquet",
        interim / "nodes.parquet",
        base,
        config=load_network_config(network_path),
    )
    assert edges.stat().st_mtime_ns == edge_mtime
    assert report.read_text(encoding="utf-8").count("## Edge costs") == 1
    fit_path = tmp_path / "fit.json"
    fit_path.write_text(
        json.dumps(
            {
                "group_b_regime_boundary_kmh": 70.0,
                "groups": {
                    "A": {"status": "factor_one"},
                    "B50": {
                        "status": "fitted",
                        "intercept": float(np.log(0.5)),
                        "coefficients": [],
                    },
                    "B70+": {
                        "status": "fitted",
                        "intercept": float(np.log(0.5)),
                        "coefficients": [],
                    }
                }
            }
        ),
        encoding="utf-8",
    )
    features_path = tmp_path / "features.parquet"
    car_keys = pq.read_table(base / "car_costs.parquet")["edge_key"]
    pq.write_table(
        pa.table({"edge_key": car_keys, "group_name": ["B"] * len(car_keys)}),
        features_path,
    )
    training_path = tmp_path / "training.parquet"
    pq.write_table(pa.table({"segment": [0]}), training_path)
    training_signature = costs._file_signature(training_path)
    costs._save_checkpoint(
        fit_path.with_suffix(".checkpoint.json"),
        {
            "features": training_signature,
            "fit_config": network.radar_speeds.fit.model_dump(mode="json"),
        },
        fit_path,
    )
    costs._save_checkpoint(
        features_path.with_suffix(".json"),
        {
            "fit": training_signature,
            "inputs": {
                "edges": costs._file_signature(base / "edges.parquet"),
                "nodes": costs._file_signature(base / "nodes.parquet"),
            },
        },
        features_path,
    )
    fit_report = tmp_path / "speed_fit.md"
    network_data["car_speed"].update(
        fit_file=str(fit_path),
        edge_features_file=str(features_path),
        fit_report_path=str(fit_report),
    )
    network_path.write_text(yaml.safe_dump(network_data), encoding="utf-8")
    sample_path = tmp_path / "pairs.parquet"
    pq.write_table(
        pa.table(
            {
                "mode": ["car"],
                "pair_id": ["car-1"],
                "origin_node_id": [1],
                "destination_node_id": [2],
            }
        ),
        sample_path,
    )
    graph_directory = tmp_path / "old_graph"
    graph_directory.mkdir()
    (graph_directory / "car.npz").write_bytes(b"old graph provenance")
    osrm_data = yaml.safe_load(
        (ROOT / "config" / "osrm.yaml").read_text(encoding="utf-8")
    )
    osrm_data["sample_path"] = str(sample_path)
    osrm_data["sampling"]["graph_directory"] = str(graph_directory)
    osrm_data["sampling"]["search_config"] = str(ROOT / "config" / "search.yaml")
    osrm_path = config_dir / "osrm.yaml"
    osrm_path.write_text(yaml.safe_dump(osrm_data), encoding="utf-8")
    fit_args = [*args, "--osrm-config", str(osrm_path)]
    with pytest.raises(ValueError, match="edge features are stale"):
        costs._validate_speed_fit_features(
            load_network_config(network_path), interim / "ways.parquet",
            base / "nodes.parquet",
        )
    assert costs.main(fit_args) == 0
    fitted_car = next(
        row for row in pq.read_table(output).to_pylist() if row["car_time_s"]
    )
    assert fitted_car["car_time_s"] == pytest.approx(
        after_car["car_time_s"] * 2, rel=1e-6
    )
    assert "OSRM sampled-pair car times" in fit_report.read_text(encoding="utf-8")
    baseline_path = (
        tmp_path / "data" / "interim" / "speeds" / "speed_fit_baseline_2021_pilot.json"
    )
    original_baseline = baseline_path.read_bytes()
    with monkeypatch.context() as patch:
        def unexpected_fit_rebuild(*args, **kwargs):
            raise AssertionError("completed fitted costs or baseline was recomputed")

        patch.setattr(costs, "_capture_speed_fit_baseline", unexpected_fit_rebuild)
        patch.setattr(costs.speeds, "build_car_costs", unexpected_fit_rebuild)
        assert costs.main(fit_args) == 0
    assert baseline_path.read_bytes() == original_baseline
    build_directed_edges(
        connection,
        interim / "ways.parquet",
        interim / "nodes.parquet",
        base,
        config=load_network_config(network_path),
        force=True,
    )
    assert edges.stat().st_mtime_ns != edge_mtime
    import mobgrid.osm.edges as edge_module

    def fail_write(*args, **kwargs):
        raise RuntimeError("interrupted rebuild")

    with monkeypatch.context() as patch:
        patch.setattr(edge_module, "_write_parquet_atomic", fail_write)
        with pytest.raises(RuntimeError, match="interrupted rebuild"):
            build_directed_edges(
                connection,
                interim / "ways.parquet",
                interim / "nodes.parquet",
                base,
                config=load_network_config(network_path),
                force=True,
            )
    assert not (base / "_edges.json").exists()
    connection.close()


@pytest.mark.parametrize(
    ("car_keys", "active_keys"),
    [
        ([], ["walk"]),
        (["car", "extra"], ["walk"]),
        (["car"], ["walk", "extra"]),
        (["car", "car"], ["walk"]),
        (["walk"], ["car"]),
    ],
)
def test_cost_join_rejects_missing_extra_and_duplicate_keys(
    tmp_path, car_keys, active_keys
):
    from mobgrid.osm.costs import _write_costs

    edges = tmp_path / "edges.parquet"
    car = tmp_path / "car.parquet"
    active = tmp_path / "active.parquet"
    pq.write_table(
        pa.table({"edge_key": ["car", "walk"], "mode": ["car", "foot"]}), edges
    )
    pq.write_table(pa.table({"edge_key": pa.array(car_keys, type=pa.string())}), car)
    pq.write_table(
        pa.table({"edge_key": pa.array(active_keys, type=pa.string())}), active
    )
    connection = duckdb.connect()
    try:
        with pytest.raises(ValueError, match="edge|cost"):
            _write_costs(connection, edges, car, active, tmp_path / "out.parquet")
    finally:
        connection.close()


def test_cost_report_speeds_and_urban_share(tmp_path):
    from mobgrid.osm.costs import _write_report

    edges = tmp_path / "edges.parquet"
    costs = tmp_path / "costs.parquet"
    report = tmp_path / "report.md"
    pq.write_table(
        pa.table(
            {
                "edge_key": ["a", "b", "c", "d"],
                "mode": ["car", "car", "foot", "bike"],
                "highway": ["residential"] * 4,
                "length_m": [100.0, 300.0, 100.0, 100.0],
                "climb_m": [0.0, 0.0, None, 0.0],
            }
        ),
        edges,
    )
    pq.write_table(
        pa.table(
            {
                "edge_key": ["a", "b", "c", "d"],
                "car_time_s": [10.0, 30.0, None, None],
                "walk_time_s": [None, None, None, None],
                "bike_time_s": [None, None, None, 20.0],
                "bike_zero_speed_segments": [None, None, None, 2],
                "is_urban": [True, False, None, None],
            }
        ),
        costs,
    )
    report.write_text("# Step 6\n\n## Other\n\nKept.\n", encoding="utf-8")
    connection = duckdb.connect()
    try:
        _write_report(connection, edges, costs, report)
        _write_report(connection, edges, costs, report)
    finally:
        connection.close()
    text = report.read_text(encoding="utf-8")
    assert "null elevation profiles: 1 of 4" in text
    assert "zero-speed bike segments (errors): 2" in text.lower()
    assert "| residential | 36.00 | n/a | 18.00 | 25.0% |" in text
    assert text.count("## Edge costs") == 1
    assert "## Other\n\nKept." in text


def test_speed_fit_report_suppresses_small_counts_and_reports_pair_change(
    tmp_path, monkeypatch
):
    import mobgrid.osm.costs as costs

    edges = tmp_path / "edges.parquet"
    car_costs = tmp_path / "car_costs.parquet"
    edge_costs = tmp_path / "edge_costs.parquet"
    nodes = tmp_path / "nodes.parquet"
    graph = tmp_path / "car.npz"
    sample = tmp_path / "pairs.parquet"
    search_config = tmp_path / "search.yaml"
    report = tmp_path / "speed_fit.md"
    pq.write_table(
        pa.table(
            {
                "edge_key": ["a", "b"],
                "highway": ["residential", "residential"],
                "length_m": [1000.0, 1000.0],
            }
        ),
        edges,
    )
    pq.write_table(
        pa.table(
            {
                "edge_key": ["a", "b"],
                "time_s": [110.0, 110.0],
                "is_urban": [True, True],
            }
        ),
        car_costs,
    )
    pq.write_table(
        pa.table(
            {
                "mode": ["car", "car"],
                "pair_id": ["car-1", "car-2"],
                "origin_node_id": [1, 2],
                "destination_node_id": [3, 4],
            }
        ),
        sample,
    )
    graph.write_bytes(b"synthetic graph")
    nodes.write_bytes(b"synthetic nodes")
    search_config.write_text("synthetic settings", encoding="utf-8")
    monkeypatch.setattr(costs, "_build_car_routing_graph", lambda *args, **kwargs: None)
    monkeypatch.setattr(
        costs,
        "_sampled_car_routes",
        lambda graph, pairs, config: [
            {
                "pair_id": pair["pair_id"],
                "model_time_s": (
                    110.0 if pair["pair_id"] == "car-1" else 130.0
                ),
                "model_distance_m": 1000.0,
            }
            for pair in pairs
        ],
    )
    baseline = {
        "version": 4,
        "edges": costs._file_signature(edges),
        "nodes": costs._file_signature(nodes),
        "car_costs": costs._file_signature(car_costs),
        "graph": costs._file_signature(graph),
        "routing_graph": {
            "sha256": "synthetic",
            "node_count": 2,
            "directed_edge_count": 2,
        },
        "sample": costs._file_signature(sample),
        "search_config": costs._file_signature(search_config),
        "car_speed_config": {"context_rule": "intersection_density"},
        "speed_rows": [("residential", True, 2, 36.0)],
        "routes": [
            {
                "pair_id": "car-1",
                "model_time_s": 100.0,
                "model_distance_m": 1000.0,
            },
            {
                "pair_id": "car-2",
                "model_time_s": 120.0,
                "model_distance_m": 1000.0,
            },
        ],
    }
    baseline_path = tmp_path / "baseline.json"
    baseline_path.write_text(json.dumps(baseline), encoding="utf-8")
    baseline = costs._load_speed_fit_baseline(baseline_path)
    connection = duckdb.connect()
    try:
        costs._write_speed_fit_report(
            connection,
            edges=edges,
            car_costs=car_costs,
            edge_costs=edge_costs,
            nodes=nodes,
            graph_path=graph,
            sample_path=sample,
            search_config=search_config,
            baseline=baseline,
            report=report,
            reference_mass_kg=74.0,
            bike_mass_kg=15.0,
            car_energy_kj_per_s=0.1,
        )
    finally:
        connection.close()
    text = report.read_text(encoding="utf-8")
    assert "| residential | urban | <50 | 36.00 | 32.73 | -9.1% |" in text
    assert "| <50 | <50 | <50 | <50 | +10.0 | +10.0 |" in text


def test_unfitted_baseline_rebuilds_without_legacy_checkpoints_and_resumes(
    tmp_path, monkeypatch
):
    """Section 8.1: stale joined costs must not block a matched no-fit baseline."""
    import mobgrid.osm.costs as costs

    edges = tmp_path / "edges.parquet"
    edges.write_bytes(b"current elevation-enriched edges")
    cache = tmp_path / "baseline"
    network = load_network_config(ROOT / "config" / "network.yaml")
    calls = []

    def build_unfitted(
        connection, edges_path, output_path, *, config, cache_directory
    ):
        assert edges_path == edges
        assert config.car_speed.fit_file is None
        assert config.car_speed.edge_features_file is None
        assert config.car_speed.context_rule == network.car_speed.context_rule
        assert config.car_speed.delays == network.car_speed.delays
        calls.append(True)
        output_path.write_bytes(b"unfitted costs")

    monkeypatch.setattr(costs.speeds, "build_car_costs", build_unfitted)
    with duckdb.connect() as connection:
        output = costs._prepare_unfitted_costs(
            connection, edges=edges, config=network, cache=cache
        )
        assert output.read_bytes() == b"unfitted costs"
        assert costs._prepare_unfitted_costs(
            connection, edges=edges, config=network, cache=cache
        ) == output
        assert len(calls) == 1
        edges.write_bytes(b"changed elevation-enriched edges")
        costs._prepare_unfitted_costs(
            connection, edges=edges, config=network, cache=cache
        )
        assert len(calls) == 2
        changed_network = network.model_copy(
            update={
                "car_speed": network.car_speed.model_copy(
                    update={
                        "defaults_kmh_by_context": {
                            **network.car_speed.defaults_kmh_by_context,
                            "urban": 40.0,
                        }
                    }
                )
            }
        )
        costs._prepare_unfitted_costs(
            connection, edges=edges, config=changed_network, cache=cache
        )
        assert len(calls) == 3


def test_baseline_routes_use_current_unfitted_costs_not_stale_graph(tmp_path):
    """Section 8.1: compare only the fit, not a previous context or old graph."""
    import mobgrid.osm.costs as costs

    edges = tmp_path / "edges.parquet"
    nodes = tmp_path / "nodes.parquet"
    car_costs = tmp_path / "car_costs.parquet"
    sample = tmp_path / "pairs.parquet"
    graph = tmp_path / "car.npz"
    graph.write_bytes(b"obsolete graph must not be loaded")
    pq.write_table(
        pa.table(
            {
                "edge_key": ["a", "b"],
                "from_node_id": [1, 2],
                "to_node_id": [2, 1],
                "way_id": [1, 2],
                "mode": ["car", "car"],
                "highway": ["primary", "primary"],
                "length_m": [100.0, 100.0],
                "climb_m": [0.0, 0.0],
            }
        ),
        edges,
    )
    pq.write_table(
        pa.table(
            {
                "edge_key": ["a", "b"],
                "time_s": [20.0, 30.0],
                "is_urban": [False, False],
                "speed_limit_bucket": ["80", "80"],
            }
        ),
        car_costs,
    )
    pq.write_table(
        pa.table(
            {
                "mode": ["car"],
                "pair_id": ["car-1"],
                "origin_node_id": [1],
                "destination_node_id": [2],
            }
        ),
        sample,
    )
    with duckdb.connect() as connection:
        connection.execute(
            """
            COPY (SELECT node_id, map()::MAP(VARCHAR, VARCHAR) AS tags
                  FROM (VALUES (1::BIGINT), (2::BIGINT)) t(node_id))
            TO ? (FORMAT PARQUET)
            """,
            [str(nodes)],
        )
        baseline = costs._capture_speed_fit_baseline(
            connection,
            edges=edges,
            nodes=nodes,
            car_costs=car_costs,
            graph_path=graph,
            sample_path=sample,
            search_config=ROOT / "config" / "search.yaml",
            car_speed_config={"context_rule": "intersection_density"},
            reference_mass_kg=74.0,
            bike_mass_kg=15.0,
            car_energy_kj_per_s=0.1,
        )
    assert baseline["routes"][0]["model_time_s"] == pytest.approx(20.0)
    assert baseline["routes"][0]["model_distance_m"] == pytest.approx(100.0)
    assert baseline["speed_rows"] == [("primary", False, 2, 14.4)]
    assert baseline["routing_graph"]["node_count"] == 2
    assert baseline["routing_graph"]["directed_edge_count"] == 2


def test_speed_fit_comparison_keeps_sampled_nodes_inside_contractible_chains(tmp_path):
    """Sections 8.1/13: both comparison graphs must retain OSRM sample endpoints."""
    import mobgrid.osm.costs as costs

    edges = tmp_path / "edges.parquet"
    nodes = tmp_path / "nodes.parquet"
    car_costs = tmp_path / "car_costs.parquet"
    fitted_car = tmp_path / "fitted_car.parquet"
    fitted_costs = tmp_path / "fitted_costs.parquet"
    sample = tmp_path / "pairs.parquet"
    graph = tmp_path / "car.npz"
    report = tmp_path / "speed_fit.md"
    graph.write_bytes(b"sample graph provenance")
    pq.write_table(
        pa.table(
            {
                "edge_key": ["a", "b", "c", "d", "e", "f"],
                "from_node_id": [1, 2, 2, 3, 3, 4],
                "to_node_id": [2, 1, 3, 2, 4, 3],
                "way_id": [1] * 6,
                "mode": ["car"] * 6,
                "highway": ["primary"] * 6,
                "length_m": [100.0] * 6,
                "climb_m": [0.0] * 6,
            }
        ),
        edges,
    )
    pq.write_table(
        pa.table(
            {
                "edge_key": ["a", "b", "c", "d", "e", "f"],
                "time_s": [10.0, 10.0, 20.0, 20.0, 30.0, 30.0],
                "is_urban": [False] * 6,
                "speed_limit_bucket": ["80"] * 6,
            }
        ),
        car_costs,
    )
    pq.write_table(
        pa.table(
            {
                "mode": ["car"],
                "pair_id": ["car-chain"],
                "origin_node_id": [2],
                "destination_node_id": [3],
            }
        ),
        sample,
    )
    with duckdb.connect() as connection:
        connection.execute(
            """
            COPY (SELECT node_id, map()::MAP(VARCHAR, VARCHAR) AS tags
                  FROM range(1, 5) t(node_id))
            TO ? (FORMAT PARQUET)
            """,
            [str(nodes)],
        )
        inputs = {
            "edges": edges,
            "nodes": nodes,
            "graph_path": graph,
            "sample_path": sample,
            "search_config": ROOT / "config" / "search.yaml",
            "reference_mass_kg": 74.0,
            "bike_mass_kg": 15.0,
            "car_energy_kj_per_s": 0.1,
        }
        baseline = costs._capture_speed_fit_baseline(
            connection,
            **inputs,
            car_costs=car_costs,
            car_speed_config={"context_rule": "intersection_density"},
        )
        assert baseline["routes"][0]["model_time_s"] == pytest.approx(20.0)
        connection.execute(
            """
            COPY (SELECT edge_key, time_s / 2 AS time_s, is_urban,
                         speed_limit_bucket FROM read_parquet($source))
            TO $target (FORMAT PARQUET)
            """,
            {"source": str(car_costs), "target": str(fitted_car)},
        )
        connection.execute(
            """
            COPY (SELECT e.edge_key, e.length_m, c.time_s AS car_time_s,
                         c.speed_limit_bucket FROM read_parquet($edges) e
                  JOIN read_parquet($costs) c USING (edge_key))
            TO $target (FORMAT PARQUET)
            """,
            {
                "edges": str(edges),
                "costs": str(fitted_car),
                "target": str(fitted_costs),
            },
        )
        costs._write_speed_fit_report(
            connection,
            **inputs,
            car_costs=fitted_car,
            edge_costs=fitted_costs,
            baseline=baseline,
            report=report,
        )
        with pytest.raises(ValueError, match="absent from the current network"):
            costs._build_car_routing_graph(
                connection,
                edges=edges,
                costs=fitted_costs,
                nodes=nodes,
                pairs=[{"origin_node_id": 2, "destination_node_id": 999}],
                reference_mass_kg=74.0,
                bike_mass_kg=15.0,
                car_energy_kj_per_s=0.1,
            )
    text = report.read_text(encoding="utf-8")
    assert "| primary | rural | <50 | 18.00 | 36.00 | +100.0% |" in text
    assert "| <50 | <50 | <50 | <50 | -10.0 | -10.0 |" in text
