import hashlib
import math
import shutil
from pathlib import Path
from types import SimpleNamespace

import duckdb
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import shapely
from mobgrid.osm import avatar, avatar_factors, speed_features, speed_fit
from mobgrid.osm.config import load_network_config
from mobgrid.osm.costs import (
    _checkpoint_matches,
    _file_signature,
    _save_checkpoint,
    _unfitted_cost_signature,
)
from shapely import LineString


def test_activity_disc_index_matches_exact_centred_discs():
    cells = pa.table({
        "x": [100.0, 300.0, 500.0, 100.0, 300.0, 500.0],
        "y": [100.0, 100.0, 100.0, 300.0, 300.0, 500.0],
        "activity": [10.0, 3.0, 8.0, 2.0, 15.0, 7.0],
    })
    index = speed_features.ActivityDiscIndex(cells)
    points = np.array([
        [100.0, 100.0], [300.0, 100.0], [200.0, 200.0],
        [500.0, 500.0], [-1000.0, -1000.0],
    ])
    for radius in (200.0, 400.0):
        x = cells["x"].to_numpy()
        y = cells["y"].to_numpy()
        weights = cells["activity"].to_numpy()
        expected = np.array([
            weights[(x - a) ** 2 + (y - b) ** 2 <= radius**2].sum()
            for a, b in points
        ])
        assert index.disc_sums(points[:, 0], points[:, 1], radius) == pytest.approx(
            expected
        )


def test_activity_disc_index_includes_only_exact_boundary_cells():
    cells = pa.table({
        "x": [4100000.0, 4100300.0, 4100300.0, 4100300.000000001],
        "y": [3000000.0, 3000400.0, 2999600.0, 3000400.0],
        "activity": [1.0, 2.0, 4.0, 8.0],
    })
    index = speed_features.ActivityDiscIndex(cells)
    centers = np.array([4100000.0, 4100000.000000001])
    ys = np.array([3000000.0, 3000000.0])
    expected = []
    for x, y in zip(centers, ys, strict=True):
        cx = cells["x"].to_numpy()
        cy = cells["y"].to_numpy()
        weights = cells["activity"].to_numpy()
        expected.append(weights[(cx - x) ** 2 + (cy - y) ** 2 <= 500.0**2].sum())
    assert index.disc_sums(centers, ys, 500.0) == pytest.approx(expected)
    index = speed_features.ActivityDiscIndex(pa.table({
        "x": [4100100.0], "y": [3000100.0], "activity": [1.0],
    }))
    assert index.disc_sums(
        np.array([4097312.513311699]), np.array([2997231.216640709]), 4000.0,
    )[0] == 0.0


def test_indexed_inbound_matches_directional_reference():
    cells = pa.table({
        "x": [100.0, 300.0, 500.0, 100.0, 300.0, 500.0],
        "y": [100.0, 100.0, 100.0, 300.0, 300.0, 500.0],
        "activity": [10.0, 3.0, 8.0, 2.0, 15.0, 7.0],
    })
    lines = np.array([
        LineString([(100, 100), (300, 100), (300, 300)]),
        LineString([(300, 300), (300, 100), (100, 100)]),
        LineString([(100, 100), (100, 100)]),
    ])
    index = speed_features.ActivityDiscIndex(cells)
    got = speed_features.indexed_inbound(lines, index, 200, 400)
    expected = []
    for line in lines:
        midpoint = shapely.line_interpolate_point(line, 0.5, normalized=True)
        bearing = avatar.bearing_at(line, midpoint, 200)
        expected.append(
            0.0 if bearing is None else avatar_factors.compute_inbound_feature(
                station_x_m=midpoint.x, station_y_m=midpoint.y, bearing_deg=bearing,
                activity_cells=cells, grid_cell_m=200, radius_m=400,
            )
        )
    assert got == pytest.approx(expected, abs=1e-12)
    assert got[0] == pytest.approx(-got[1], abs=1e-12)


def test_model_feature_requirements_follow_each_group():
    fitted = {
        "groups": {
            "A": {"coefficients": []},
            "B50": {"coefficients": [{"term": "activity_density_400m_log"}]},
            "B70+": {"coefficients": [
                {"term": "intersection_density_400m"}, {"term": "context"},
            ]},
        },
    }
    peak = {"models": {"AM peak|school-term-weekday": {
        "coefficients": [{"term": "inbound"}],
    }}}
    periods = ("AM peak|school-term-weekday",)
    requirements = speed_features.model_feature_requirements(fitted, peak, periods)
    assert requirements["A"] == set()
    assert requirements["B50"] == {"activity_density_400m_log"}
    assert requirements["B70+"] == {"intersection_density_400m", "context"}
    assert requirements["peak"] == {"inbound", "activity_density_4km_log"}
    fitted["groups"]["A"]["coefficients"] = [{"term": "not_computed"}]
    with pytest.raises(ValueError, match="not_computed"):
        speed_features.model_feature_requirements(fitted, peak, periods)
    fitted["groups"]["A"]["coefficients"] = []
    peak["models"][periods[0]]["coefficients"] = [{"term": "not_computed_peak"}]
    with pytest.raises(ValueError, match="not_computed_peak"):
        speed_features.model_feature_requirements(fitted, peak, periods)


def test_compare_feature_files_requires_exact_keyed_values(tmp_path):
    reference = tmp_path / "before.parquet"
    candidate = tmp_path / "after.parquet"
    pq.write_table(pa.table({"edge_key": ["a", "b"], "value": [1.0, None]}), reference)
    pq.write_table(pa.table({"edge_key": ["b", "a"], "value": [None, 1.0]}), candidate)
    with duckdb.connect() as con:
        assert speed_features.compare_feature_files(con, reference, candidate) == 2
        pq.write_table(
            pa.table({"edge_key": ["b", "a"], "value": [None, 1.01]}), candidate
        )
        with pytest.raises(ValueError, match="different"):
            speed_features.compare_feature_files(con, reference, candidate)


def test_refresh_urban_columns_joins_costs_and_refreshes_signatures(tmp_path):
    con = duckdb.connect()
    costs = tmp_path / "car_costs.parquet"
    fit_features = tmp_path / "radar_fit_features.parquet"
    edge_features = tmp_path / "edge_features.parquet"
    pq.write_table(
        pa.table(
            {
                "edge_key": ["e1", "e2", "e3"],
                "is_urban": [True, False, True],
            }
        ),
        costs,
    )
    pq.write_table(
        pa.table({"segment": [0, 1], "context": ["rural", "urban"]}),
        fit_features,
    )
    pq.write_table(
        pa.table({"edge_key": ["e1", "e2"], "context": ["rural", "urban"]}),
        edge_features,
    )
    fit_checkpoint = fit_features.with_suffix(".json")
    edge_checkpoint = edge_features.with_suffix(".json")
    fit_signature = {"costs": _file_signature(costs)}
    edge_signature_base = {"inputs": fit_signature, "logic": "synthetic"}

    fit_count, edge_count, saved_fit_signature, saved_edge_signature = (
        speed_features.refresh_urban_columns(
            con,
            costs_path=costs,
            fit_features_path=fit_features,
            fit_checkpoint=fit_checkpoint,
            edge_features_path=edge_features,
            edge_checkpoint=edge_checkpoint,
            segment_edges=pa.table(
                {
                    "segment": [0, 1],
                    "edge_keys": [["e1", "e3"], ["e2"]],
                }
            ),
            fit_signature=fit_signature,
            edge_signature_base=edge_signature_base,
        )
    )

    assert fit_count == 2
    assert edge_count == 2
    fit = pq.read_table(fit_features)
    assert fit["urban"].to_pylist() == [True, False]
    assert fit["context"].to_pylist() == ["urban", "rural"]
    edges = pq.read_table(edge_features)
    assert edges["urban"].to_pylist() == [True, False]
    assert edges["context"].to_pylist() == ["urban", "rural"]
    assert _checkpoint_matches(fit_checkpoint, saved_fit_signature, fit_features)
    assert _checkpoint_matches(edge_checkpoint, saved_edge_signature, edge_features)
    con.close()


@pytest.mark.parametrize("use_baseline", [False, True])
def test_all_edge_features_match_fit_and_spatial_reference_values(
    tmp_path, monkeypatch, use_baseline
):
    con = duckdb.connect()
    con.execute("LOAD spatial")
    x, y = 4100100, 3000100
    lines = [
        LineString([(x, y), (x + 100, y)]),
        LineString([(x + 100, y), (x + 200, y)]),
        LineString([(x + 200, y), (x + 300, y)]),
        LineString([(x + 300, y), (x + 400, y), (x + 400, y + 100)]),
    ]
    geometry = shapely.to_wkb(lines).tolist()
    segments = pa.table(
        {
            "segment": [0, 1, 2, 3],
            "edge_keys": [[f"1:{i}:car:f", f"1:{i}:car:r"] for i in range(4)],
            "way_id": [1] * 4,
            "segment_index": list(range(4)),
            "from_node_id": [0, 1, 2, 3],
            "to_node_id": [1, 2, 3, 4],
            "length_m": [100.0, 100.0, 100.0, 200.0],
            "highway": ["unclassified"] * 4,
            "is_urban": [False] * 4,
            "lanes": [None] * 4,
            "oneway": ["no"] * 4,
            "abs_mean_grade": [0.01] * 4,
            "model_limit_kmh": [80.0] * 4,
            "untagged": [True] * 4,
            "geometry_wkb": geometry,
        }
    )
    edges = tmp_path / "edges.parquet"
    pq.write_table(
        pa.table(
            {
                "mode": ["car"] * 5,
                "to_node_id": [0, 1, 2, 3, 4],
                "to_degree": [2, 3, 3, 2, 3],
            }
        ),
        edges,
    )
    nodes = tmp_path / "nodes.parquet"
    pq.write_table(
        pa.table(
            {
                "node_id": [0, 1, 2, 3, 4],
                "x": [x, x + 100, x + 200, x + 300, x + 400],
                "y": [y, y, y, y, y + 100],
            }
        ),
        nodes,
    )
    origins, jobs = tmp_path / "origins.parquet", tmp_path / "jobs.parquet"
    cell = (y // 200) * 100000 + (x // 200)
    pq.write_table(pa.table({"cell_id": [cell, cell + 10], "ind": [100, 300]}), origins)
    pq.write_table(pa.table({"cell_id": [cell, cell + 10], "jobs": [20, 40]}), jobs)
    network = load_network_config("config/network.yaml")
    actual = speed_features.compute_batch(
        con,
        edges,
        nodes,
        origins,
        jobs,
        segments,
        network,
        tmp_path / "targets.parquet",
    )
    speed_fit._create_activity_cells(
        con, origins_path=origins, jobs_path=jobs, network=network,
        table_name="_shared_activity",
    )
    cached = speed_features.compute_batch(
        con, edges, nodes, origins, jobs, segments, network,
        tmp_path / "cached_targets.parquet", activity_table="_shared_activity",
    )
    assert cached.equals(actual)
    requirements = {
        "A": set(), "B50": {"activity_density_400m_log"},
        "B70+": {"intersection_density_400m", "context"},
        "peak": {"activity_density_4km_log", "inbound"},
    }
    activity = con.execute(
        "SELECT x, y, activity FROM _shared_activity"
    ).to_arrow_table()
    optimized = speed_features.compute_selected_features(
        con, edges, nodes, segments, network, requirements, activity,
    )
    expected = actual.to_pylist()
    selected = optimized.to_pylist()
    for before, after in zip(expected, selected, strict=True):
        assert after["group_name"] == before["group_name"]
        assert after["context"] == before["context"]
        assert after["intersection_density_400m"] == pytest.approx(
            before["intersection_density_400m"]
        )
    assert all(row["activity_density_400m_log"] is None for row in selected)
    mixed = segments.set_column(
        segments.schema.get_field_index("highway"), "highway",
        pa.array(["motorway", "unclassified", "unclassified", "footway"]),
    ).set_column(
        segments.schema.get_field_index("model_limit_kmh"), "model_limit_kmh",
        pa.array([130.0, 50.0, 80.0, 30.0]),
    )
    mixed_reference = speed_features.compute_batch(
        con, edges, nodes, origins, jobs, mixed, network,
        tmp_path / "mixed_targets.parquet", activity_table="_shared_activity",
    ).to_pylist()
    mixed_selected = speed_features.compute_selected_features(
        con, edges, nodes, mixed, network, requirements, activity,
    ).to_pylist()
    assert [row["group_name"] for row in mixed_selected] == ["A", "B", "B", "C"]
    assert mixed_selected[0]["activity_density_4km_log"] == pytest.approx(
        mixed_reference[0]["activity_density_4km_log"]
    )
    assert mixed_selected[1]["activity_density_400m_log"] == pytest.approx(
        mixed_reference[1]["activity_density_400m_log"]
    )
    assert mixed_selected[2]["intersection_density_400m"] == pytest.approx(
        mixed_reference[2]["intersection_density_400m"]
    )
    assert mixed_selected[1]["intersection_density_400m"] is None
    assert mixed_selected[2]["activity_density_400m_log"] is None
    assert mixed_selected[3]["intersection_density_400m"] is None
    boundary = mixed.set_column(
        mixed.schema.get_field_index("model_limit_kmh"), "model_limit_kmh",
        pa.array([130.0, 70.0, 80.0, 30.0], type=pa.float32()),
    )
    precise = speed_features.compute_selected_features(
        con, edges, nodes, boundary, network, requirements, activity,
        model_limits=np.array([130.0, 69.999999, 80.0, 30.0]),
    ).to_pylist()
    assert precise[1]["activity_density_400m_log"] is not None
    assert precise[1]["intersection_density_400m"] is None
    rows = actual.to_pylist()
    assert rows[1]["group_name"] == "B"
    assert rows[1]["intersection_spacing_m"] == pytest.approx(100)
    assert rows[2]["intersection_spacing_m"] == pytest.approx(300)
    assert rows[3]["intersection_spacing_m"] == pytest.approx(300)
    assert rows[0]["intersection_density_400m"] == pytest.approx(3 / (math.pi * 0.4**2))
    assert rows[0]["activity_density_400m_log"] == pytest.approx(
        math.log1p(120 / (math.pi * 0.4**2))
    )
    assert rows[0]["activity_density_4km_log"] == pytest.approx(
        math.log1p(460 / (math.pi * 4**2))
    )
    fit_config = network.radar_speeds.fit
    speed_fit.build_activity_cells(
        con,
        origins_path=origins,
        jobs_path=jobs,
        network=network,
        table_name="_test_activity_cells",
    )
    con.register(
        "_test_density_targets",
        pa.table(
            {
                "segment": [0],
                "x": [x + 50],
                "y": [y],
                "gx": [(x + 50) // fit_config.spatial_index_cell_m],
                "gy": [y // fit_config.spatial_index_cell_m],
            }
        ),
    )
    speed_fit.build_activity_density_4km(
        con,
        targets_table="_test_density_targets",
        activity_table="_test_activity_cells",
        output_table="_test_activity_density",
        target_id="segment",
        radius_m=fit_config.activity_density_radii_m[1],
        spatial_cell_m=fit_config.spatial_index_cell_m,
    )
    assert con.execute(
        "SELECT activity_density_4km_log FROM _test_activity_density"
    ).fetchone()[0] == pytest.approx(rows[0]["activity_density_4km_log"])
    assert rows[3]["curvature"] == pytest.approx((math.pi / 2) / 0.2)
    matched = tmp_path / "matched.parquet"
    pq.write_table(
        pa.table({"segment": [1, 3], "mesure": [72, 60], "limite": [80, 50]}), matched
    )
    fit = speed_fit._build_fit_features(
        con, edges, nodes, origins, jobs, [matched], segments, network
    )
    tolerance = network.speed_features.comparison_tolerance
    assert speed_features.compare_matched(con, actual, fit, tolerance) == 2
    wrong = actual.set_column(
        actual.schema.get_field_index("mean_grade"),
        "mean_grade",
        pa.array([0.01, 0.02, 0.01, 0.01]),
    )
    with pytest.raises(ValueError, match="mismatch"):
        speed_features.compare_matched(con, wrong, fit, tolerance)

    root = tmp_path / "workspace"
    base = root / "data" / "base" / "network" / "2021" / "pilot"
    land = root / "data" / "interim" / "landgrid"
    out = root / "output"
    for path in (base, land, out):
        path.mkdir(parents=True)
    shutil.copyfile(edges, base / "edges.parquet")
    shutil.copyfile(nodes, base / "nodes.parquet")
    shutil.copyfile(edges, base / "car_costs.parquet")
    costs_path = base / "car_costs.parquet"
    if use_baseline:
        costs_path = root / "baseline" / "car_costs.parquet"
        costs_path.parent.mkdir()
        shutil.copyfile(edges, costs_path)
        _save_checkpoint(
            costs_path.parent / "car.json",
            _unfitted_cost_signature(base / "edges.parquet", network),
            costs_path,
        )
    shutil.copyfile(origins, land / "origins_2021_200m_composition.parquet")
    shutil.copyfile(jobs, land / "jobs_2021_200m.parquet")
    cfg = network.radar_speeds.model_copy(
        update={
            "files": network.radar_speeds.files[:1],
            "output_directory": "output",
            "report_path": "report.md",
            "log_directory": "logs",
        }
    )
    network = network.model_copy(
        update={
            "radar_speeds": cfg,
            "speed_features": network.speed_features.model_copy(
                update={"batch_segments": 2}
            ),
        }
    )
    matched_file = out / f"{cfg.files[0].source_id}_matched.parquet"
    shutil.copyfile(matched, matched_file)
    fit_file = out / "radar_fit_features_2021.parquet"
    pq.write_table(fit, fit_file)
    signature = {
        "edges": _file_signature(base / "edges.parquet"),
        "nodes": _file_signature(base / "nodes.parquet"),
        "costs": _file_signature(costs_path),
        "origins": _file_signature(land / "origins_2021_200m_composition.parquet"),
        "jobs": _file_signature(land / "jobs_2021_200m.parquet"),
        "matched": [_file_signature(matched_file)],
        "logic_sha256": hashlib.sha256(
            Path(speed_fit.__file__).read_bytes()
        ).hexdigest(),
        "fit_config": cfg.fit.model_dump(mode="json"),
        "car_config": network.car_speed.model_dump(mode="json"),
        "oneway_yes": list(network.oneway_yes),
        "oneway_reverse": list(network.oneway_reverse),
    }
    _save_checkpoint(out / "radar_fit_features_2021.json", signature, fit_file)
    report = root / "report.md"
    report.write_text("# Existing report\n", encoding="utf-8")
    monkeypatch.setattr(speed_features, "load_network_config", lambda _: network)
    monkeypatch.setattr(
        speed_features,
        "load_pilot_config",
        lambda _: SimpleNamespace(
            years=(2021,),
            department="33",
            paths={"base": "data/base", "interim": "data/interim"},
        ),
    )
    def load_segments(_connection, _edges, actual_costs, _network):
        assert actual_costs == costs_path
        return segments, None

    monkeypatch.setattr(speed_features.radar_speeds, "load_segments", load_segments)
    args = [
        "--state", "2021", "--pilot-config", str(root / "config" / "pilot.yaml"),
        "--workers", "2",
    ]
    if use_baseline:
        with pytest.raises(ValueError, match="radar fit features.*stale"):
            speed_features.main(args)
        args += ["--baseline-costs", str(costs_path.relative_to(root))]
    assert speed_features.main(args) == 0
    result = pq.read_table(out / "edge_features_2021.parquet")
    assert result.num_rows == 8
    assert len(set(result["edge_key"].to_pylist())) == 8
    reference = {row["segment"]: row for row in actual.to_pylist()}
    for row in result.to_pylist():
        expected = reference[int(row["edge_key"].split(":")[1])]
        for column in speed_features._FEATURES:
            assert row[column] == expected[column]
    assert "activity_density_400m" in result.column_names
    assert result["untagged"].to_pylist() == [True] * 8
    assert "<50" in report.read_text(encoding="utf-8")
    part = out / "edge_features_2021_parts" / "000000000000.parquet"
    modified = part.stat().st_mtime_ns
    fit_modified = fit_file.stat().st_mtime_ns
    assert speed_features.main([*args, "--compare-existing"]) == 0
    assert part.stat().st_mtime_ns == modified
    assert fit_file.stat().st_mtime_ns == fit_modified
    assert report.read_text(encoding="utf-8").count("## All car-edge features") == 1
    if use_baseline:
        with costs_path.open("ab") as stream:
            stream.write(b"changed")
        with pytest.raises(ValueError, match="unfitted baseline costs.*stale"):
            speed_features.main(args)


def test_dual_carriageway_uses_opposite_oneway_segment(tmp_path):
    con = duckdb.connect()
    con.execute("LOAD spatial")
    x, y = 4100100, 3000100
    lines = [
        LineString([(x, y), (x + 100, y)]),
        LineString([(x + 100, y + 10), (x, y + 10)]),
        LineString([(x, y + 100), (x + 100, y + 100)]),
    ]
    segments = pa.table(
        {
            "segment": [0, 1, 2],
            "way_id": [1, 2, 3],
            "segment_index": [0, 0, 0],
            "from_node_id": [0, 2, 4],
            "to_node_id": [1, 3, 5],
            "length_m": [100.0] * 3,
            "highway": ["residential"] * 3,
            "is_urban": [False] * 3,
            "lanes": ["2", None, None],
            "oneway": ["yes"] * 3,
            "abs_mean_grade": [0.0] * 3,
            "model_limit_kmh": [50.0] * 3,
            "geometry_wkb": shapely.to_wkb(lines).tolist(),
        }
    )
    edges, nodes = tmp_path / "edges.parquet", tmp_path / "nodes.parquet"
    pq.write_table(
        pa.table(
            {"mode": ["car"] * 6, "to_node_id": list(range(6)), "to_degree": [2] * 6}
        ),
        edges,
    )
    pq.write_table(
        pa.table({"node_id": list(range(6)), "x": [x] * 6, "y": [y] * 6}),
        nodes,
    )
    cell = (y // 200) * 100000 + (x // 200)
    origins, jobs = tmp_path / "origins.parquet", tmp_path / "jobs.parquet"
    pq.write_table(pa.table({"cell_id": [cell], "ind": [10]}), origins)
    pq.write_table(pa.table({"cell_id": [cell], "jobs": [5]}), jobs)
    result = speed_features.compute_batch(
        con,
        edges,
        nodes,
        origins,
        jobs,
        segments,
        load_network_config("config/network.yaml"),
        tmp_path / "targets.parquet",
    )
    assert result["dual_carriageway"].to_pylist() == [True, True, False]
    assert result["lanes_missing"].to_pylist() == [0.0, 1.0, 1.0]
