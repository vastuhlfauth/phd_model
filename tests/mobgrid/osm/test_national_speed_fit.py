import json
from datetime import time
from pathlib import Path

import duckdb
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import shapely
from mobgrid.osm import national_radar_area, national_radar_prepare, national_speed_fit
from mobgrid.osm.config import load_network_config
from mobgrid.osm.costs import _save_checkpoint, _unfitted_cost_signature
from mobgrid.osm.national_speed_fit import (
    aggregate_national_targets,
    assemble_cross_owner_features,
    assign_measurement_owners,
    fit_national_features,
    match_owned_measurements,
    prepare_radar_csv,
    render_report,
    summarize_owned_matches,
    write_activity_subset,
)

ROOT = Path(__file__).parents[3]


def test_stale_stage_rebuilds_and_recovers_from_failed_build(tmp_path, caplog):
    output = tmp_path / "avatar.parquet"
    old = {"input": "old"}
    new = {"input": "new"}
    national_radar_prepare._stage(output, old, lambda: output.write_text("old"))

    def fail():
        output.write_text("partial")
        raise RuntimeError("interrupted")

    with pytest.raises(RuntimeError, match="interrupted"):
        national_radar_prepare._stage(output, new, fail)
    assert output.read_text() == "old"
    national_radar_prepare._stage(output, new, lambda: output.write_text("new"))
    assert output.read_text() == "new"
    assert "old" in caplog.text and "new" in caplog.text
    national_radar_prepare._stage(
        output, new, lambda: pytest.fail("valid checkpoint should be reused")
    )


def test_discover_area_radar_inputs_uses_national_assembly(tmp_path: Path) -> None:
    from common.areas import resolve_area

    network = load_network_config(ROOT / "config" / "network.yaml")
    spec = resolve_area("d25", tmp_path, halo_km=50)
    paths = national_radar_area.discover_area_inputs(
        tmp_path, spec, state=2023, base_path=Path("data") / "base",
        radar_output=Path(network.radar_speeds.output_directory),
    )
    assert paths["edges"] == (
        tmp_path / "data" / "areas" / "d25" / "data" / "base" / "network"
        / "2023" / "national" / "edges.parquet"
    )
    assert paths["origins"] == (
        tmp_path / "data" / "base" / "national" / "2023" / "origins_200m.parquet"
    )
    assert paths["jobs"].name == "jobs_200m.parquet"
    assert paths["owners"].name == "owners.parquet"
    assert paths["output"].name == "d25"


@pytest.mark.parametrize("complete", [True, False])
def test_discover_fit_inputs_checks_all_areas_and_stale_features(
    tmp_path: Path, complete: bool,
) -> None:
    from mobgrid.osm.costs import _file_signature

    owners = tmp_path / "owners.parquet"
    pq.write_table(pa.table({"point_id": [1]}), owners)
    origins = tmp_path / "origins.parquet"
    jobs = tmp_path / "jobs.parquet"
    pq.write_table(pa.table({"department": ["25", "33"]}), origins)
    pq.write_table(pa.table({
        "department": ["25", "33"] if complete else ["25"],
    }), jobs)
    network = load_network_config(ROOT / "config" / "network.yaml")
    for department, measurements in (("25", [60.0]), ("33", [])):
        area = tmp_path / f"d{department}"
        area.mkdir()
        matches = area / "matches.parquet"
        pq.write_table(pa.table({
            "segment": pa.array([1] * len(measurements), type=pa.int64()),
            "mesure": pa.array(measurements, type=pa.float64()),
        }), matches)
        signature = {
            "department": department, "state": 2021,
            "network": network.model_dump(mode="json"),
            "inputs": [_file_signature(owners)] * 5
            + [_file_signature(origins), _file_signature(jobs)],
        }
        _save_checkpoint(matches.with_suffix(".checkpoint.json"), signature, matches)
        if measurements:
            features = area / "features.parquet"
            pq.write_table(pa.table({"edge_key": ["a"]}), features)
            _save_checkpoint(
                features.with_suffix(".checkpoint.json"),
                {**signature, "matches": _file_signature(matches)}, features,
            )
    with duckdb.connect() as connection:
        if not complete:
            with pytest.raises(ValueError, match="department coverage"):
                national_speed_fit.discover_fit_inputs(
                    connection, tmp_path, owners=owners, state=2021, network=network,
                    departments=("25", "33"),
                )
            return
        features, matches = national_speed_fit.discover_fit_inputs(
            connection, tmp_path, owners=owners, state=2021, network=network,
            departments=("25", "33"),
        )
        assert list(features) == ["25"]
        assert len(matches) == 2
        (tmp_path / "d25" / "features.parquet").write_bytes(b"changed")
        with pytest.raises(ValueError, match="stale"):
            national_speed_fit.discover_fit_inputs(
                connection, tmp_path, owners=owners, state=2021, network=network,
                departments=("25", "33"),
            )


def test_area_inputs_match_owned_points_and_build_features(tmp_path: Path) -> None:
    x, y = 4100100, 3000100
    owners = tmp_path / "owners.parquet"
    pq.write_table(pa.table({
        "source_id": ["a", "a", "a"], "point_id": [1, 2, 3],
        "department": ["25", "25", "33"], "x": [x + 50, x + 500, x + 60],
        "y": [y, y, y], "year": [2021] * 3, "mesure": [70, 70, 0],
        "limite": [80] * 3,
    }), owners)
    edges = tmp_path / "edges.parquet"
    line = shapely.LineString([(x, y), (x + 100, y)])
    pq.write_table(pa.table({
        "edge_key": ["1:0:car:f", "1:0:car:r"], "way_id": [1, 1],
        "highway": ["unclassified"] * 2, "length_m": [100.0] * 2,
        "geometry_wkb": [shapely.to_wkb(line), shapely.to_wkb(shapely.reverse(line))],
        "is_forward": [True, False], "from_node_id": [1, 2], "to_node_id": [2, 1],
        "to_degree": [3, 3], "lanes": [None, None], "oneway": ["no", "no"],
        "motorroad": [False, False], "mean_grade": [0.01, -0.01],
        "maxspeed_kmh": [80.0, 80.0], "speed_context": ["rural", "rural"],
        "signal_count": [0, 0], "stop_count": [0, 0], "give_way_count": [0, 0],
        "crossing_count": [0, 0], "mini_roundabout_count": [0, 0],
        "mode": ["car", "car"],
    }), edges)
    nodes = tmp_path / "nodes.parquet"
    pq.write_table(pa.table({"node_id": [1, 2], "x": [x, x + 100], "y": [y, y]}), nodes)
    origins = tmp_path / "origins.parquet"
    jobs = tmp_path / "jobs.parquet"
    cell = (y // 200) * 100000 + (x // 200)
    pq.write_table(pa.table({
        "cell_id": [cell], "ind": [100], "department": ["25"],
    }), origins)
    pq.write_table(pa.table({
        "cell_id": [cell], "jobs": [20], "department": ["25"],
    }), jobs)
    costs = tmp_path / "car_costs.parquet"
    pq.write_table(pa.table({
        "edge_key": ["1:0:car:f", "1:0:car:r"], "is_urban": [False, False],
    }), costs)
    network = load_network_config(ROOT / "config" / "network.yaml")
    _save_checkpoint(
        tmp_path / "car.json", _unfitted_cost_signature(edges, network), costs
    )
    with duckdb.connect() as con:
        con.execute("LOAD spatial")
        matches, features = national_radar_area.prepare_area(
            con, department="25", state=2021, owners=owners, edges=edges, nodes=nodes,
            costs=costs, origins=origins, jobs=jobs, output=tmp_path / "area",
            network=network,
        )
        assert features is not None
        stamp = features.stat().st_mtime_ns
        national_radar_area.prepare_area(
            con, department="25", state=2021, owners=owners, edges=edges, nodes=nodes,
            costs=costs, origins=origins, jobs=jobs, output=tmp_path / "area",
            network=network,
        )
        assert features.stat().st_mtime_ns == stamp
        match_stamp = matches.stat().st_mtime_ns
        pq.write_table(pa.table({
            "cell_id": [cell], "ind": [101], "department": ["25"],
        }), origins)
        national_radar_area.prepare_area(
            con, department="25", state=2021, owners=owners, edges=edges, nodes=nodes,
            costs=costs, origins=origins, jobs=jobs, output=tmp_path / "area",
            network=network,
        )
        assert matches.stat().st_mtime_ns == match_stamp
        assert features.stat().st_mtime_ns != stamp
        empty_matches, empty_features = national_radar_area.prepare_area(
            con, department="39", state=2021, owners=owners, edges=edges, nodes=nodes,
            costs=costs, origins=origins, jobs=jobs, output=tmp_path / "empty",
            network=network,
        )
        assert empty_features is None
        assert pq.read_table(empty_matches).num_rows == 0
        zero_matches, zero_features = national_radar_area.prepare_area(
            con, department="33", state=2021, owners=owners, edges=edges, nodes=nodes,
            costs=costs, origins=origins, jobs=jobs, output=tmp_path / "zero",
            network=network,
        )
        assert zero_features is None
        assert pq.read_table(zero_matches)["edge_key"].to_pylist() == ["1:0:car:f"]
        automatic_matches, automatic_features = national_radar_area.prepare_area(
            con, department="25", state=2021, owners=owners, edges=edges, nodes=nodes,
            costs=None, origins=origins, jobs=jobs, output=tmp_path / "d25",
            network=network,
        )
        assert (tmp_path / "d25" / "unfitted" / "car.json").is_file()
        assert automatic_matches.is_file()
        assert automatic_features is not None
        discovered, matched = national_speed_fit.discover_fit_inputs(
            con, tmp_path, owners=owners, state=2021, network=network,
            departments=("25",),
        )
        assert discovered == {"25": automatic_features}
        assert matched == [automatic_matches]
        stamp = automatic_features.stat().st_mtime_ns
        national_radar_area.prepare_area(
            con, department="25", state=2021, owners=owners, edges=edges, nodes=nodes,
            costs=None, origins=origins, jobs=jobs, output=tmp_path / "d25",
            network=network,
        )
        assert automatic_features.stat().st_mtime_ns == stamp
    assert pq.read_table(matches)["point_id"].to_pylist() == [1, 2]
    assert pq.read_table(matches)["edge_key"].to_pylist() == ["1:0:car:f", None]
    assert pq.read_table(features)["edge_key"].to_pylist() == ["1:0:car:f"]


def test_prepare_national_inputs_resumes_and_preserves_owners(tmp_path: Path) -> None:
    contours = tmp_path / "communes.geojson"
    contours.write_text(json.dumps({
        "type": "FeatureCollection",
        "features": [
            {"type": "Feature", "properties": {"departement": department},
             "geometry": shapely.geometry.mapping(shapely.box(west, 44, west + 1, 45))}
            for department, west in (("25", 0), ("33", 1))
        ],
    }), encoding="utf-8")
    csv = tmp_path / "radar.csv"
    csv.write_text(
        "date;position;mesure;limite\n"
        "2021-01-04 10:00;44.5 0.5;60;80\n"
        "2021-01-04 10:00;44.5 1.5;70;80\n"
        "2021-01-04 08:00;44.5 1.5;70;80\n",
        encoding="utf-8",
    )
    output = tmp_path / "prepared"
    kwargs = {
        "contours": contours,
        "sources": [("fixture", csv, ";")],
        "output": output,
        "departments": ("25", "33"),
        "periods": ((time(7), time(9, 30)),),
    }
    with duckdb.connect() as con:
        con.execute("LOAD spatial")
        owners = national_radar_prepare.prepare_inputs(con, **kwargs)
        first_signature = owners.stat().st_mtime_ns
        assert national_radar_prepare.prepare_inputs(con, **kwargs) == owners
        assert owners.stat().st_mtime_ns == first_signature
    result = pq.read_table(owners).sort_by("point_id")
    assert result["point_id"].to_pylist() == [1, 2]
    assert result["department"].to_pylist() == ["25", "33"]
    csv.write_text(csv.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    with duckdb.connect() as con:
        con.execute("LOAD spatial")
        assert national_radar_prepare.prepare_inputs(con, **kwargs) == owners
    assert pq.read_table(owners).sort_by("point_id").equals(result)


def test_radar_stage_rebuilds_stale_pending_output(tmp_path: Path) -> None:
    output = tmp_path / "stage.parquet"
    signature = {"input": "fixture"}

    def interrupted() -> None:
        output.write_bytes(b"partial")
        raise RuntimeError("interrupted")

    with pytest.raises(RuntimeError, match="interrupted"):
        national_radar_prepare._stage(output, signature, interrupted)
    national_radar_prepare._stage(
        output, {"input": "changed"}, lambda: output.write_bytes(b"ok")
    )
    assert output.read_bytes() == b"ok"


def test_prepare_radar_csv_streams_pilot_filters_and_stable_ids(tmp_path: Path) -> None:
    csv = tmp_path / "radar.csv"
    csv.write_text(
        "date;position;mesure;limite\n"
        "2021-01-04 08:00;48.0 2.0;50;80\n"
        "2021-01-04 10:00;48.0 2.0;60;80\n"
        "2021-01-04 10:01;48.0 2.0;70;80\n"
        "2021-01-04 10:02;null 2.0;70;80\n",
        encoding="utf-8",
    )
    output = tmp_path / "points.parquet"
    with duckdb.connect() as con:
        con.execute("LOAD spatial")
        prepare_radar_csv(
            con, csv, output, source_id="fixture", delimiter=";",
            periods=((time(7), time(9, 30)),),
            bounds=(1.0, 47.0, 3.0, 49.0),
        )
    points = pq.read_table(output).sort_by("point_id")
    assert points["point_id"].to_pylist() == [2, 3]
    assert points["source_id"].to_pylist() == ["fixture", "fixture"]
    assert points["mesure"].to_pylist() == [60, 70]
    assert points["x"][0].as_py() > 0
    assert points["y"][0].as_py() > 0


def test_point_ownership_and_halo_matching(tmp_path: Path) -> None:
    points = tmp_path / "points.parquet"
    cores = tmp_path / "cores.parquet"
    owned = tmp_path / "owned.parquet"
    pq.write_table(pa.table({
        "source_id": ["a", "a", "a", "a"], "point_id": [1, 2, 3, 4],
        "x": [9.5, 10.5, 10.0, 30.0], "y": [5.0] * 4,
        "year": [2021] * 4, "mesure": [70] * 4, "limite": [80] * 4,
    }), points)
    pq.write_table(pa.table({
        "department": ["25", "39"],
        "geometry_wkb": [
            shapely.to_wkb(shapely.box(0, 0, 10, 10)),
            shapely.to_wkb(shapely.box(10, 0, 20, 10)),
        ],
    }), cores)
    with duckdb.connect() as con:
        con.execute("LOAD spatial")
        counts = assign_measurement_owners(con, points, cores, owned)
    assert counts == {"owned": 3, "outside": 1}
    assigned = pq.read_table(owned).sort_by("point_id")
    assert assigned["department"].to_pylist() == ["25", "39", "25", None]

    segments = pa.table({
        "segment": [42], "edge_keys": [["way:0:forward"]],
        "highway": ["primary"],
    })
    geometries = shapely.from_wkt(["LINESTRING (10.4 4, 10.4 6)"])
    owned_25 = assigned.filter(pa.array([True, False, True, False]))
    matched = match_owned_measurements(
        owned_25, segments, geometries, department="25", distance_m=1.0,
        prefer_if_nearest=("residential",), preferred_classes=("primary",),
    )
    assert matched["segment"].to_pylist() == [42, 42]
    assert matched["edge_key"].to_pylist() == ["way:0:forward"] * 2
    assert matched["point_id"].to_pylist() == [1, 3]


def test_unmatched_owned_point_is_retained_for_reconciliation() -> None:
    points = pa.table({
        "source_id": ["a"], "point_id": [1], "department": ["25"],
        "x": [0.0], "y": [0.0], "year": [2021], "mesure": [70], "limite": [80],
    })
    segments = pa.table({
        "segment": [8], "edge_keys": [["way:0:forward"]], "highway": ["primary"],
    })
    result = match_owned_measurements(
        points, segments, shapely.from_wkt(["LINESTRING (5 5, 6 6)"]),
        department="25", distance_m=1.0,
        prefer_if_nearest=(), preferred_classes=(),
    )
    assert result["point_id"].to_pylist() == [1]
    assert result["segment"].to_pylist() == [None]
    assert result["edge_key"].to_pylist() == [None]
    with pytest.raises(ValueError, match="without edge keys"):
        match_owned_measurements(
            points, segments.set_column(1, "edge_keys", pa.array([[]])),
            shapely.from_wkt(["LINESTRING (5 5, 6 6)"]),
            department="25", distance_m=1.0,
            prefer_if_nearest=(), preferred_classes=(),
        )


def test_match_reconciliation_detects_duplicate_owners(tmp_path: Path) -> None:
    path = tmp_path / "matches.parquet"
    owners = tmp_path / "owners.parquet"
    pq.write_table(pa.table({
        "source_id": ["a", "a"], "point_id": [1, 2],
        "department": ["25", "25"], "segment": [42, None],
        "edge_key": ["way:0:forward", None],
    }), path)
    pq.write_table(pa.table({
        "source_id": ["a", "a"], "point_id": [1, 2], "department": ["25", "25"],
    }), owners)
    with duckdb.connect() as con:
        rows = summarize_owned_matches(con, [path], owners)
        assert rows == [{"department": "25", "owned": 2, "matched": 1}]
        pq.write_table(pa.table({
            "source_id": ["a"], "point_id": [1], "department": ["39"],
            "segment": [1], "edge_key": ["way:0:forward"],
        }), tmp_path / "duplicate.parquet")
        with pytest.raises(ValueError, match="duplicate"):
            summarize_owned_matches(con, [path, tmp_path / "duplicate.parquet"], owners)
        pq.write_table(pa.table({
            "source_id": ["a", "a", "a"], "point_id": [1, 2, 3],
            "department": ["25", "25", "39"],
        }), owners)
        with pytest.raises(ValueError, match="missing"):
            summarize_owned_matches(con, [path], owners)


def test_targets_pool_observations_on_same_edge_across_owners(tmp_path: Path) -> None:
    path = tmp_path / "matches.parquet"
    pq.write_table(pa.table({
        "edge_key": ["edge-a", "edge-a", "edge-b", None],
        "mesure": [60, 80, 30, 50], "limite": [80, 80, 50, 50],
    }), path)
    with duckdb.connect() as con:
        targets = aggregate_national_targets(con, [path])
    assert targets.to_pylist() == [
        {"edge_key": "edge-a", "measurement_count": 2, "observed_kmh": 70.0,
         "recorded_limit_kmh": 80.0, "recorded_limit_share": 1.0},
        {"edge_key": "edge-b", "measurement_count": 1, "observed_kmh": 30.0,
         "recorded_limit_kmh": 50.0, "recorded_limit_share": 1.0},
    ]


def test_cross_owner_features_exclude_zero_national_target() -> None:
    fit = load_network_config(ROOT / "config" / "network.yaml").radar_speeds.fit
    table = _features(0, 2, "33")
    targets = pa.table({
        "edge_key": ["33:0", "33:1", "other"], "measurement_count": [1, 1, 1],
        "observed_kmh": [0.0, 72.0, 0.0], "recorded_limit_kmh": [80.0] * 3,
        "recorded_limit_share": [1.0] * 3,
    })
    with duckdb.connect() as con:
        result = assemble_cross_owner_features(
            con, {"33": table}, targets, fit,
            comparison_department="33", tolerance=1e-9,
        )
    assert result["33"]["edge_key"].to_pylist() == ["33:1"]


def test_gironde_membership_uses_matches_without_local_features() -> None:
    fit = load_network_config(ROOT / "config" / "network.yaml").radar_speeds.fit
    targets = pa.table({
        "edge_key": ["25:0"], "measurement_count": [3], "observed_kmh": [60.0],
        "recorded_limit_kmh": [80.0], "recorded_limit_share": [1.0],
    })
    with duckdb.connect() as con:
        result = assemble_cross_owner_features(
            con, {"25": _features(0, 1, "25")}, targets, fit,
            comparison_department="33", tolerance=1e-9,
            comparison_keys=pa.array(["25:0"]),
        )
    assert result["25"]["comparison_member"].to_pylist() == [True]


def test_cross_owner_features_pool_targets_once_and_keep_gironde() -> None:
    fit = load_network_config(ROOT / "config" / "network.yaml").radar_speeds.fit
    a = _features(0, 1, "same")
    b = _features(0, 1, "same").set_column(
        0, "segment", pa.array([42])
    )
    targets = pa.table({
        "edge_key": ["same:0"], "measurement_count": [2],
        "observed_kmh": [70.0], "recorded_limit_kmh": [50.0],
        "recorded_limit_share": [1.0],
    })
    with duckdb.connect() as con:
        result = assemble_cross_owner_features(
            con, {"25": a, "33": b}, targets, fit,
            comparison_department="33", tolerance=1e-9,
        )
    combined = pa.concat_tables(list(result.values()))
    assert len(combined) == 1
    assert combined["observed_kmh"].to_pylist() == [70.0]
    assert combined["speed_limit_class"].to_pylist() == ["50"]
    assert combined["comparison_member"].to_pylist() == [True]


def test_cross_owner_features_reject_inconsistent_predictors() -> None:
    fit = load_network_config(ROOT / "config" / "network.yaml").radar_speeds.fit
    a = _features(0, 1, "same")
    index = a.column_names.index("intersection_density_400m")
    b = a.set_column(index, "intersection_density_400m", pa.array([1.0]))
    targets = pa.table({
        "edge_key": ["same:0"], "measurement_count": [2],
        "observed_kmh": [70.0], "recorded_limit_kmh": [80.0],
        "recorded_limit_share": [1.0],
    })
    with duckdb.connect() as con:
        with pytest.raises(ValueError, match="cross-owner"):
            assemble_cross_owner_features(
                con, {"25": a, "33": b}, targets, fit,
                comparison_department="33", tolerance=1e-9,
            )


def test_shared_edges_score_gironde_and_refit_its_own_targets() -> None:
    network = load_network_config(ROOT / "config" / "network.yaml")
    fit = network.radar_speeds.fit.model_copy(update={"min_training_segments": 5})
    a = _features(0, 10, "same")
    b = a.set_column(a.column_names.index("observed_kmh"), "observed_kmh",
                     pa.array(np.full(10, 64.0)))
    targets = pa.table({
        "edge_key": a["edge_key"], "measurement_count": np.full(10, 2),
        "observed_kmh": np.full(10, 68.0), "recorded_limit_kmh": np.full(10, 80.0),
        "recorded_limit_share": np.ones(10),
    })
    with duckdb.connect() as con:
        areas = assemble_cross_owner_features(
            con, {"25": a, "33": b}, targets, fit,
            comparison_department="33", tolerance=1e-9,
        )
    result = fit_national_features(
        areas, fit, comparison_department="33", comparison_features=b,
    )
    assert result["gironde_oof"]["B70+"]["segments"] == 10
    assert result["gironde_model"]["groups"]["B70+"]["intercept"] == pytest.approx(
        np.log(64 / 80)
    )


def test_activity_subset_uses_n1_cells_across_department_boundary(
    tmp_path: Path,
) -> None:
    origins = tmp_path / "origins_200m.parquet"
    jobs = tmp_path / "jobs_200m.parquet"
    pq.write_table(pa.table({
        "department": ["25", "39", "39"],
        "cell_id": [0, 1, 4], "ind": [1.0, 2.0, 3.0],
    }), origins)
    pq.write_table(pa.table({
        "department": ["39", "39"], "cell_id": [1, 4], "jobs": [5.0, 6.0],
    }), jobs)
    with duckdb.connect() as connection:
        output_origins, output_jobs = write_activity_subset(
            connection, origins, jobs, tmp_path / "subset",
            bounds=(100.0, 100.0, 100.0, 100.0), radius_m=200,
            cell_resolution_m=200,
        )
    assert pq.read_table(output_origins)["cell_id"].to_pylist() == [0, 1]
    assert pq.read_table(output_jobs)["cell_id"].to_pylist() == [1]


def test_activity_subset_rejects_duplicate_cells_before_writing(tmp_path: Path) -> None:
    origins = tmp_path / "origins_200m.parquet"
    jobs = tmp_path / "jobs_200m.parquet"
    pq.write_table(pa.table({"cell_id": [0], "ind": [1.0]}), origins)
    pq.write_table(pa.table({"cell_id": [0, 0], "jobs": [1.0, 2.0]}), jobs)
    with duckdb.connect() as connection:
        with pytest.raises(ValueError, match="duplicated"):
            write_activity_subset(
                connection, origins, jobs, tmp_path / "subset",
                bounds=(100.0, 100.0, 100.0, 100.0), radius_m=200,
                cell_resolution_m=200,
            )
    assert not list((tmp_path / "subset").glob("*.parquet"))


def _features(first: int, count: int, department: str) -> pa.Table:
    limit = np.full(count, 80.0)
    return pa.table({
        "segment": np.arange(first, first + count),
        "edge_key": [f"{department}:{i}" for i in range(first, first + count)],
        "group_name": ["B"] * count,
        "observed_kmh": np.full(count, 72.0),
        "model_limit_kmh": limit,
        "recorded_limit_kmh": limit,
        "recorded_limit_share": np.ones(count),
        "measurement_count": np.ones(count),
        "tile_id": np.arange(count) % 5,
        "speed_limit_class": ["80-90"] * count,
        "model_speed_limit_class": ["80-90"] * count,
        "road_class": ["primary"] * count,
        "context": ["rural"] * count,
        "lanes_value": np.ones(count),
        "lanes_missing": np.zeros(count),
        "link_indicator": np.zeros(count),
        "one_way": np.zeros(count),
        "dual_carriageway": np.zeros(count),
        "intersection_spacing_m": np.ones(count),
        "intersection_density_400m": np.zeros(count),
        "activity_density_400m_log": np.zeros(count),
        "activity_density_4km_log": np.zeros(count),
        "curvature": np.zeros(count),
        "mean_grade": np.zeros(count),
    })


def test_national_fit_pools_local_segment_ids_and_scores_gironde_oof() -> None:
    network = load_network_config(ROOT / "config" / "network.yaml")
    fit = network.radar_speeds.fit.model_copy(update={"min_training_segments": 5})
    result = fit_national_features({
        "33": _features(0, 10, "33"),
        "25": _features(0, 10, "25"),
    }, fit, comparison_department=network.radar_speeds.department)

    assert result["model"]["groups"]["B70+"]["segments"] == 20
    assert result["gironde_model"]["groups"]["B70+"]["segments"] == 10
    score = result["gironde_oof"]["B70+"]
    assert score["segments"] == 10
    assert score["recorded_error_percent"] == pytest.approx(0.0, abs=1e-10)
    assert score["model_error_percent"] == pytest.approx(0.0, abs=1e-10)


def test_national_fit_rejects_duplicate_area_segments() -> None:
    fit = load_network_config(ROOT / "config" / "network.yaml").radar_speeds.fit
    table = pa.concat_tables([_features(0, 1, "33"), _features(0, 1, "33")])
    with pytest.raises(ValueError, match="duplicate"):
        fit_national_features({"33": table}, fit, comparison_department="33")


def test_national_fit_rejects_same_edge_from_two_areas() -> None:
    fit = load_network_config(ROOT / "config" / "network.yaml").radar_speeds.fit
    with pytest.raises(ValueError, match="duplicate national edge"):
        fit_national_features(
            {"33": _features(0, 1, "33"), "25": _features(0, 1, "33")},
            fit, comparison_department="33",
        )


def test_gironde_model_error_uses_applied_not_recorded_regime() -> None:
    network = load_network_config(ROOT / "config" / "network.yaml")
    fit = network.radar_speeds.fit.model_copy(update={"min_training_segments": 5})
    low = _features(0, 10, "33").set_column(
        5, "recorded_limit_kmh", pa.array(np.full(10, 50.0))
    ).set_column(3, "observed_kmh", pa.array(np.full(10, 45.0)))
    high = _features(10, 5, "33")
    result = fit_national_features(
        {"33": pa.concat_tables([low, high])}, fit, comparison_department="33"
    )
    assert result["gironde_oof"]["B50"]["segments"] == 10
    assert result["gironde_oof"]["B50"]["model_segments"] == 0
    assert result["gironde_oof"]["B70+"]["model_segments"] == 15
    assert result["gironde_oof"]["B70+"]["model_error_percent"] == pytest.approx(60.0)


def test_report_suppresses_small_counts_and_includes_refitted_gironde() -> None:
    network = load_network_config(ROOT / "config" / "network.yaml")
    result = fit_national_features(
        {"33": _features(0, 10, "33")}, network.radar_speeds.fit,
        comparison_department=network.radar_speeds.department,
    )
    result["match_counts"] = [{"department": "33", "owned": 10, "matched": 9}]
    report = render_report(result, None, threshold=50)
    assert "<50" in report
    assert "Gironde: factor_one" in report
    assert "factor_one" in report
    assert "| 33 | <50 | <50 | <50 |" in report


def test_executable_fit_reconciles_points_and_writes_report(tmp_path: Path) -> None:
    areas = {"25": _features(0, 10, "25"), "33": _features(0, 10, "33")}
    matches = []
    owners = []
    feature_args = []
    for department, table in areas.items():
        features_path = tmp_path / f"features_{department}.parquet"
        pq.write_table(table, features_path)
        feature_args.append(f"{department}={features_path}")
        match = pa.table({
            "source_id": [department] * 10, "point_id": list(range(10)),
            "department": [department] * 10, "edge_key": table["edge_key"],
            "segment": table["segment"], "mesure": [72] * 10, "limite": [80] * 10,
        })
        path = tmp_path / f"matches_{department}.parquet"
        pq.write_table(match, path)
        matches.append(path)
        owners.append(match.select(["source_id", "point_id", "department"]))
    owner_path = tmp_path / "owners.parquet"
    pq.write_table(pa.concat_tables(owners), owner_path)
    model = tmp_path / "model.json"
    report = tmp_path / "report.md"
    assert national_speed_fit.main([
        "--state", "2021", "--network-config", str(ROOT / "config" / "network.yaml"),
        "--features", *feature_args, "--matches", *(str(path) for path in matches),
        "--owners", str(owner_path), "--model", str(model), "--report", str(report),
        "--log-directory", str(tmp_path / "logs"),
    ]) == 0
    assert model.is_file()
    text = report.read_text(encoding="utf-8")
    assert "2021" in text
    assert "| 25 | <50 | <50 | 0 |" in text
    assert "Gironde" in text
