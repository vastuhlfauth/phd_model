import hashlib
import json
import os
import shutil
from pathlib import Path
from types import SimpleNamespace

import duckdb
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from landgrid.jobs import allocate
from landgrid.jobs.allocate import (
    _build_typeact_imputations,
    allocate_keys,
    split_population,
)
from landgrid.jobs.controls import (
    JobsStage,
    _file_signatures,
    _jobs_config_signature,
    _stage_config_signature,
    load_jobs_config,
)


def test_market_and_premises_signatures_ignore_public_tags() -> None:
    config = load_jobs_config()
    before_premises = _jobs_config_signature(config, "premises")
    before_market = _jobs_config_signature(config, "market")
    config.public_sites.amenity["OZ"].append("synthetic")
    assert _jobs_config_signature(config, "premises") == before_premises
    assert _jobs_config_signature(config, "market") == before_market
    config.premises.footprint_max_distance_m += 1
    assert _jobs_config_signature(config, "premises") != before_premises
    assert _jobs_config_signature(config, "market") == before_market
    config.market.typeact_min_premises += 1
    assert _jobs_config_signature(config, "market") != before_market


def test_scoped_config_tracks_only_consumed_other_settings(tmp_path: Path) -> None:
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    for name in ("origins.yaml", "pilot.yaml", "sources.yaml"):
        shutil.copyfile(Path("config") / name, config_dir / name)
    config = load_jobs_config()
    baseline = _stage_config_signature(tmp_path, config, "premises", 2021)
    pilot = config_dir / "pilot.yaml"
    pilot.write_text(pilot.read_text(encoding="utf-8").replace(
        "halo_km: 50", "halo_km: 99"
    ), encoding="utf-8")
    assert _stage_config_signature(tmp_path, config, "premises", 2021) == baseline
    pilot.write_text(pilot.read_text(encoding="utf-8").replace(
        'department: "33"', 'department: "34"'
    ), encoding="utf-8")
    assert _stage_config_signature(tmp_path, config, "premises", 2021) != baseline


def test_public_and_agriculture_config_scopes(tmp_path: Path) -> None:
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    for name in (
        "origins.yaml", "pilot.yaml", "sources.yaml",
        "jobs_public.yaml", "jobs_agriculture.yaml",
    ):
        shutil.copyfile(Path("config") / name, config_dir / name)
    config = load_jobs_config()
    stages: tuple[JobsStage, ...] = (
        "public_sites", "public", "farm_land", "agriculture"
    )
    before = {
        stage: _stage_config_signature(tmp_path, config, stage, 2021)
        for stage in stages
    }
    config.market.typeact_min_premises += 1
    config.construction.population_threshold += 1
    config.market.output_pattern = "unrelated_{year}.parquet"
    assert {
        stage: _stage_config_signature(tmp_path, config, stage, 2021)
        for stage in stages
    } == before

    config.public_sites.levels_max -= 1
    assert _stage_config_signature(tmp_path, config, "public_sites", 2021) != (
        before["public_sites"]
    )
    for stage in ("public", "farm_land", "agriculture"):
        assert _stage_config_signature(tmp_path, config, stage, 2021) == before[stage]
    config.agriculture.farmyard_tag = "changed"
    assert _stage_config_signature(tmp_path, config, "farm_land", 2021) != (
        before["farm_land"]
    )
    assert _stage_config_signature(tmp_path, config, "public", 2021) == before["public"]
    assert _stage_config_signature(tmp_path, config, "agriculture", 2021) == (
        before["agriculture"]
    )
    public_settings = config_dir / "jobs_public.yaml"
    public_settings.write_text(public_settings.read_text().replace(
        "minimum_class_communes: 10", "minimum_class_communes: 11"
    ))
    assert _stage_config_signature(tmp_path, config, "public", 2021) != before["public"]
    assert _stage_config_signature(tmp_path, config, "agriculture", 2021) == (
        before["agriculture"]
    )
    config.report.conservation_relative_tolerance *= 2
    assert _stage_config_signature(tmp_path, config, "agriculture", 2021) != (
        before["agriculture"]
    )


def test_choice_uses_two_year_mean_and_applies_by_group() -> None:
    scores = {
        "BE": {
            "market": [0.1, 0.5], "typeact": [0.2, 0.2],
            "typeact_footprint": [0.1, 0.1], "all_footprint": [0.4, 0.4],
            "all premises": [0.3, 0.3], "individuals": [0.5, 0.5],
        },
        "FZ": {
            "market": [0.1, 0.1], "typeact": [0.3, 0.3],
            "typeact_footprint": [0.2, 0.2], "all_footprint": [0.4, 0.4],
            "all premises": [0.5, 0.5], "individuals": [0.6, 0.6],
        },
    }
    payload = allocate._choice_payload(scores)
    assert payload["chosen_methods"] == {"BE": "typeact_footprint", "FZ": "market"}
    assert payload["margin_to_next"]["BE"] == pytest.approx(0.1)
    con = duckdb.connect()
    con.execute("""
        CREATE TABLE allocated AS SELECT * FROM (VALUES
          ('market', 'BE', 1, 100.0), ('typeact_footprint', 'BE', 2, 100.0),
          ('market', 'FZ', 1, 50.0), ('typeact_footprint', 'FZ', 2, 50.0)
        ) t(method, sector, cell_id, jobs)
    """)
    allocate._apply_choices(con, ["BE", "FZ"], payload["chosen_methods"])
    assert con.sql(
        "SELECT sector, cell_id, jobs FROM chosen_allocated ORDER BY sector"
    ).fetchall() == [("BE", 2, 100), ("FZ", 1, 50)]


def test_construction_choice_replaces_only_fz_and_applies_its_key() -> None:
    config = load_jobs_config()
    annual_scores = []
    for year in (2021, 2023):
        scores = {
            group: {
                method: (0.1 if method == "typeact_footprint" else 0.3)
                for method in allocate.CHOICE_METHODS
            }
            for group in config.market.groups
        }
        scores["FZ"].update({
            "construction_threshold": 0.2,
            "construction_sites": 0.01,
            "construction_fitted": 0.15,
        })
        annual_scores.append(scores)

    choice = allocate._market_choice_payload(
        annual_scores, config.market.groups
    )
    assert choice["chosen_methods"]["FZ"] == "construction_sites"
    assert choice["chosen_methods"]["BE"] == "typeact_footprint"
    assert choice["dissimilarity"]["FZ"]["construction_sites"] == [0.01, 0.01]

    con = duckdb.connect()
    con.execute("""
        CREATE TABLE allocated AS SELECT * FROM (VALUES
          ('typeact_footprint', 'E1', 'BE', 1, 'A', 100.0),
          ('market', 'E1', 'FZ', 2, 'B', 50.0)
        ) t(method, epci, sector, cell_id, commune, jobs);
        CREATE TABLE construction_selected_allocated AS SELECT * FROM (VALUES
          ('construction_sites', 'E1', 'FZ', 3, 'C', 50.0)
        ) t(method, epci, sector, cell_id, commune, jobs)
    """)
    allocate._apply_choices(
        con,
        ["BE", "FZ"],
        {
            "BE": choice["chosen_methods"]["BE"],
            "FZ": choice["chosen_methods"]["FZ"],
        },
        include_construction=True,
    )
    assert con.sql("""
        SELECT sector, cell_id, jobs FROM chosen_allocated ORDER BY sector
    """).fetchall() == [("BE", 1, 100.0), ("FZ", 3, 50.0)]


def test_public_choice_uses_two_year_mean_for_each_group() -> None:
    methods = ("osm", "osm_ff", "ff_group", "all premises", "individuals")
    groups = ("OZ", "PZ", "QA", "QB")
    scores = {
        group: {
            method: ([0.1, 0.3] if method == methods[index] else [0.4, 0.4])
            for method in methods
        }
        for index, group in enumerate(groups)
    }
    payload = allocate._choice_payload(scores, methods)
    assert payload["chosen_methods"] == dict(zip(groups, methods, strict=False))
    assert all(
        value == pytest.approx(0.2) for value in payload["margin_to_next"].values()
    )


def test_public_keys_and_chosen_allocations_conserve_epci_totals() -> None:
    con = duckdb.connect()
    con.execute("""
        CREATE TABLE controls AS SELECT * FROM (VALUES
          ('E1', 'OZ', 100.0), ('E1', 'PZ', 50.0),
          ('E2', 'QA', 75.0), ('E2', 'QB', 25.0)
        ) t(epci, sector, jobs)
    """)
    con.execute("""
        CREATE TABLE public_sites AS SELECT * FROM (VALUES
          (1, 'A', 'E1', 'OZ', 3.0, 1.0),
          (2, 'B', 'E1', 'OZ', 1.0, 3.0),
          (1, 'A', 'E1', 'PZ', 1.0, 0.0),
          (3, 'C', 'E2', 'QA', 1.0, 0.0),
          (3, 'C', 'E2', 'QB', 1.0, 0.0)
        ) t(cell_id, commune, epci, job_group, osm_surface, ff_surface)
    """)
    con.execute("""
        CREATE TABLE premises AS SELECT * FROM (VALUES
          (1, 'A', 'E1', 'OZ', 1.0), (2, 'B', 'E1', 'OZ', 9.0),
          (1, 'A', 'E1', 'PZ', 1.0), (3, 'C', 'E2', 'QA', 1.0),
          (3, 'C', 'E2', 'QB', 1.0)
        ) t(cell_id, commune, epci, job_group, weight)
    """)
    con.execute("""
        CREATE TABLE premises_all AS SELECT * FROM (VALUES
          (1, 'A', 'E1', 1.0), (2, 'B', 'E1', 3.0),
          (3, 'C', 'E2', 1.0)
        ) t(cell_id, commune, epci, weight)
    """)
    con.execute("""
        CREATE TABLE population AS SELECT * FROM (VALUES
          (1, 'A', 'E1', 1.0), (2, 'B', 'E1', 1.0),
          (3, 'C', 'E2', 1.0)
        ) t(cell_id, commune, epci, individuals)
    """)
    groups = ["OZ", "PZ", "QA", "QB"]
    allocate.allocate_public_keys(con, groups, 1e-9)
    assert con.sql("""
        SELECT method, sum(jobs) FROM allocated
        WHERE epci='E1' AND sector='OZ' AND commune='A'
        GROUP BY method ORDER BY method
    """).fetchall() == [
        ("all premises", 25.0),
        ("ff_group", 10.0),
        ("individuals", 50.0),
        ("osm", 75.0),
        ("osm_ff", 50.0),
    ]
    allocate._apply_choices(
        con,
        groups,
        {
            "OZ": "osm_ff",
            "PZ": "ff_group",
            "QA": "individuals",
            "QB": "osm",
        },
    )
    assert con.sql("""
        SELECT epci, sector, sum(jobs) FROM chosen_allocated
        GROUP BY epci, sector ORDER BY epci, sector
    """).fetchall() == [
        ("E1", "OZ", 100),
        ("E1", "PZ", 50),
        ("E2", "QA", 75),
        ("E2", "QB", 25),
    ]


def test_public_positive_control_without_key_fails() -> None:
    con = duckdb.connect()
    con.execute("CREATE TABLE controls AS SELECT 'E' epci, 'OZ' sector, 1.0 jobs")
    con.execute("""
        CREATE TABLE public_sites(cell_id BIGINT, commune VARCHAR, epci VARCHAR,
                                  job_group VARCHAR, osm_surface DOUBLE,
                                  ff_surface DOUBLE)
    """)
    con.execute("""
        CREATE TABLE premises(cell_id BIGINT, commune VARCHAR, epci VARCHAR,
                              job_group VARCHAR, weight DOUBLE)
    """)
    con.execute("""
        CREATE TABLE premises_all(cell_id BIGINT, commune VARCHAR, epci VARCHAR,
                                  weight DOUBLE)
    """)
    con.execute("""
        CREATE TABLE population(cell_id BIGINT, commune VARCHAR, epci VARCHAR,
                               individuals DOUBLE)
    """)
    con.execute("INSERT INTO premises_all VALUES (1, 'A', 'E', 1.0)")
    with pytest.raises(ValueError, match="no allocation key.*individuals"):
        allocate.allocate_public_keys(con, ["OZ"], 1e-9)


def test_public_fallback_hierarchy_is_scored_and_reported() -> None:
    con = duckdb.connect()
    con.execute("""
        CREATE TABLE controls AS SELECT * FROM (VALUES
            ('E1', 'OZ', 100.0), ('E2', 'OZ', 200.0),
            ('E3', 'OZ', 300.0), ('E4', 'OZ', 400.0),
            ('E5', 'OZ', 500.0)
        ) t(epci, sector, jobs)
    """)
    con.execute("""
        CREATE TABLE public_sites AS SELECT * FROM (VALUES
            (1, 'A', 'E1', 'OZ', 1.0, 0.0),
            (2, 'B', 'E2', 'OZ', 0.0, 1.0),
            (3, 'C', 'E3', 'OZ', 1.0, 0.0)
        ) t(cell_id, commune, epci, job_group, osm_surface, ff_surface)
    """)
    con.execute("""
        CREATE TABLE premises AS SELECT * FROM (VALUES
            (1, 'A', 'E1', 'OZ', 1.0),
            (6, 'F', 'E2', 'OZ', 1.0)
        ) t(cell_id, commune, epci, job_group, weight)
    """)
    con.execute("""
        CREATE TABLE premises_all AS SELECT * FROM (VALUES
            (1, 'A', 'E1', 1.0), (6, 'F', 'E2', 1.0),
            (3, 'C', 'E3', 1.0), (4, 'D', 'E4', 1.0)
        ) t(cell_id, commune, epci, weight)
    """)
    con.execute("""
        CREATE TABLE population AS SELECT * FROM (VALUES
            (1, 'A', 'E1', 1.0), (2, 'B', 'E2', 1.0),
            (3, 'C', 'E3', 1.0), (4, 'D', 'E4', 1.0),
            (5, 'E', 'E5', 1.0)
        ) t(cell_id, commune, epci, individuals)
    """)
    allocate.allocate_public_keys(con, ["OZ"], 1e-9)
    fallback = {
        (epci, method): level for epci, method, level in con.sql("""
            SELECT epci, method, fallback FROM allocation_fallbacks
            WHERE method IN ('osm', 'osm_ff', 'ff_group', 'all premises')
        """).fetchall()
    }
    assert fallback[("E2", "osm")] == "ff_group"
    assert fallback[("E2", "osm_ff")] == "uncovered_ff"
    assert fallback[("E3", "ff_group")] == "osm"
    assert fallback[("E3", "osm_ff")] == "osm"
    assert fallback[("E4", "osm_ff")] == "all premises"
    assert fallback[("E5", "osm")] == "individuals"
    assert fallback[("E5", "all premises")] == "individuals"
    assert con.sql("""
        SELECT method, commune FROM allocated WHERE epci='E2'
          AND method IN ('osm', 'osm_ff') ORDER BY method
    """).fetchall() == [("osm", "F"), ("osm_ff", "B")]
    assert con.sql("""
        SELECT count(*) FROM (
            SELECT method, epci, sector, sum(jobs) jobs FROM allocated GROUP BY ALL
        ) a JOIN controls c USING (epci, sector)
        WHERE abs(a.jobs - c.jobs) > 1e-9
    """).fetchone()[0] == 0
    con.execute("""
        CREATE TABLE commune_controls AS SELECT * FROM (VALUES
            ('A', 'group', 'OZ', 100.0), ('B', 'group', 'OZ', 200.0),
            ('F', 'group', 'OZ', 0.0), ('C', 'group', 'OZ', 300.0),
            ('D', 'group', 'OZ', 400.0), ('E', 'group', 'OZ', 500.0)
        ) t(commune, classification, sector, jobs)
    """)
    scores = allocate._market_scores(con, allocate.PUBLIC_METHODS)
    assert scores["OZ"]["osm"] == pytest.approx(200 / 1500)
    settings = allocate._public_config(Path(".").resolve(), load_jobs_config())
    report = allocate._public_report(con, load_jobs_config(), settings, 2021)
    assert "| 2021 | OZ | osm | ff_group | 200.00 |" in report
    assert "| 2021 | OZ | osm_ff | uncovered_ff | 200.00 |" in report
    assert "| 2021 | OZ | ff_group | osm | 300.00 |" in report
    assert "| 2021 | OZ | osm | individuals | 500.00 |" in report


def test_public_cli_dispatches_comparison_choice_and_allocation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = load_jobs_config()
    directory = tmp_path / "config"
    directory.mkdir()
    shutil.copyfile(Path("config") / "jobs_public.yaml", directory / "jobs_public.yaml")
    monkeypatch.setattr(allocate, "load_jobs_config", lambda _: config)
    calls = []

    def build(
        year: int, groups: list[str], root: Path, *, use_choice: bool,
        national_controls: Path | None = None,
    ) -> Path:
        calls.append((year, groups, root, use_choice))
        return root

    monkeypatch.setattr(allocate, "build_public", build)
    monkeypatch.setattr(allocate, "build_public_choice", lambda root: root)
    groups = "OZ,PZ,QA,QB"
    for extra in (["--ignore-choice"], []):
        assert allocate.main(
            ["--root", str(tmp_path), "--year", "2021", "--groups", groups, *extra]
        ) == 0
    assert [call[3] for call in calls] == [False, True]
    assert allocate.main(["--root", str(tmp_path), "--choose", "--groups", groups]) == 0


def test_national_commune_targets_match_one_direct_epci_allocation(
    tmp_path: Path,
) -> None:
    targets_path = tmp_path / "targets.parquet"
    pq.write_table(pa.Table.from_pylist([
        {
            "commune": "33001", "epci": "E1", "sector": "BE",
            "method": "market", "jobs": 20.0,
        },
        {
            "commune": "24001", "epci": "E1", "sector": "BE",
            "method": "market", "jobs": 40.0,
        },
    ]), targets_path)
    direct = [
        (1, "33001", 10.0),
        (2, "33001", 20.0),
        (3, "24001", 30.0),
    ]
    area_results = []
    for department in ("33", "24"):
        connection = duckdb.connect()
        connection.execute(
            "CREATE TABLE chosen_methods(sector VARCHAR, method VARCHAR)"
        )
        connection.execute("INSERT INTO chosen_methods VALUES ('BE', 'market')")
        connection.execute("""
            CREATE TABLE chosen_allocated(
                method VARCHAR, epci VARCHAR, sector VARCHAR,
                cell_id BIGINT, commune VARCHAR, jobs DOUBLE
            )
        """)
        connection.executemany(
            "INSERT INTO chosen_allocated VALUES ('market', 'E1', 'BE', ?, ?, ?)",
            direct,
        )

        allocate._reallocate_chosen_by_commune_targets(
            connection, targets_path, department, 1e-9
        )
        area_results.extend(connection.execute(
            "SELECT cell_id, jobs FROM chosen_allocated ORDER BY cell_id"
        ).fetchall())
        connection.close()

    assert area_results == pytest.approx([(1, 20 / 3), (2, 40 / 3), (3, 40)])
    assert sum(jobs for _, jobs in area_results) == pytest.approx(60)


def test_choice_file_requires_current_scores(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = load_jobs_config()
    monkeypatch.setattr(allocate, "load_jobs_config", lambda _: config)
    monkeypatch.setattr(
        allocate, "_stage_config_signature",
        lambda root, cfg, stage, year: {"jobs": _jobs_config_signature(cfg, stage)},
    )
    directory = tmp_path / config.report.output_directory
    directory.mkdir(parents=True)
    for year in (2021, 2023):
        scores = {
            group: {
                method: (0.1 if method == "typeact_footprint" else 0.3)
                for method in allocate.CHOICE_METHODS
            }
            for group in config.market.groups
        }
        scores["FZ"].update({
            "construction_threshold": 0.2,
            "construction_sites": 0.05,
            "construction_fitted": 0.15,
        })
        path = directory / config.market.scores_pattern.format(year=year)
        path.write_text(json.dumps(scores), encoding="utf-8")
        premises_summary = directory / config.premises.summary_pattern.format(year=year)
        premises_summary.write_text(json.dumps({
            "signature": {
                "version": 5, "inputs": {},
                "config": {"jobs": _jobs_config_signature(config, "premises")},
            },
            "outputs": {},
        }), encoding="utf-8")
        checkpoint = directory / config.market.checkpoint_pattern.format(year=year)
        checkpoint.write_text(json.dumps({
            "signature": {"version": 6,
                          "config": {"jobs": _jobs_config_signature(config, "market")},
                          "construction": config.construction.model_dump(mode="json"),
                          "inputs": _file_signatures([premises_summary], tmp_path)},
            "outputs": _file_signatures([path], tmp_path),
        }), encoding="utf-8")
    choice_path = allocate.build_choice(tmp_path)
    choice = json.loads(choice_path.read_text(encoding="utf-8"))
    assert choice["chosen_methods"] == {
        group: "typeact_footprint" for group in config.market.groups if group != "FZ"
    } | {"FZ": "construction_sites"}
    assert set(choice["dissimilarity"]["FZ"]) == (
        set(allocate.CHOICE_METHODS) | set(allocate.CONSTRUCTION_METHODS)
    )
    assert choice["margin_to_next"]["BE"] == pytest.approx(0.2)
    path.write_text("changed", encoding="utf-8")
    with pytest.raises(ValueError, match="stale"):
        allocate.build_choice(tmp_path)


def _empty_typeact_tables(con: duckdb.DuckDBPyConnection) -> None:
    con.execute("""
        CREATE TABLE premises_typeact(
            cell_id BIGINT, commune VARCHAR, epci VARCHAR, department VARCHAR,
            typeact VARCHAR, vacancy_proxy BOOLEAN, weight DOUBLE, premises BIGINT,
            footprint_weight DOUBLE
        )
    """)
    con.execute("""
        CREATE TABLE typeact_samples(
            scope VARCHAR, scope_code VARCHAR, typeact VARCHAR,
            job_group VARCHAR, premises BIGINT
        )
    """)


def _all_premises_from_groups(con: duckdb.DuckDBPyConnection) -> None:
    con.execute("""
        CREATE TABLE premises_all AS
        SELECT cell_id, commune, epci, sum(weight) AS weight,
               sum(footprint_weight) AS footprint_weight
        FROM premises GROUP BY ALL
    """)


def test_population_split_mapping_and_centre_fallback() -> None:
    con = duckdb.connect()
    con.execute("CREATE TABLE origins(cell_id BIGINT, ind DOUBLE)")
    con.execute("INSERT INTO origins VALUES (1, 100), (2, 20)")
    con.execute(
        "CREATE TABLE residences(cell_id BIGINT, idcom VARCHAR, main_residences DOUBLE)"
    )
    con.execute("INSERT INTO residences VALUES (1, 'old', 1), (1, 'B', 3)")
    con.execute("CREATE TABLE passage(native VARCHAR, commune VARCHAR)")
    con.execute("INSERT INTO passage VALUES ('old', 'A'), ('B', 'B')")
    con.execute("CREATE TABLE centres(cell_id BIGINT, commune VARCHAR)")
    con.execute("INSERT INTO centres VALUES (2, 'A')")
    split_population(con, 1e-9)
    assert con.sql(
        "SELECT cell_id, commune, individuals FROM population_all ORDER BY 1, 2"
    ).fetchall() == [(1, "A", 25), (1, "B", 75), (2, "A", 20)]
    assert con.sql("SELECT * FROM population_centre_fallback").fetchall() == [(2, 20)]


def test_population_unmapped_residences_are_an_error() -> None:
    con = duckdb.connect()
    con.execute("CREATE TABLE origins AS SELECT 1 AS cell_id, 10.0 AS ind")
    con.execute(
        "CREATE TABLE residences AS SELECT 1 AS cell_id, 'old' AS idcom, "
        "1.0 AS main_residences"
    )
    con.execute("CREATE TABLE passage(native VARCHAR, commune VARCHAR)")
    con.execute("CREATE TABLE centres(cell_id BIGINT, commune VARCHAR)")
    with pytest.raises(ValueError, match="unmapped"):
        split_population(con, 1e-9)


def test_centre_fallback_uses_2026_geometry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from landgrid.contours import contours_table

    calls = []

    def shared(connection: duckdb.DuckDBPyConnection, path: Path) -> str:
        calls.append(path)
        return contours_table(connection, path, tmp_path / "shared")

    monkeypatch.setattr(allocate, "contours_table", shared, raising=False)
    con = duckdb.connect()
    con.execute("LOAD spatial")
    cell = 10 * 100000 + 5
    lon, lat = con.sql("""
        SELECT ST_X(p), ST_Y(p) FROM (
            SELECT ST_Transform(ST_Point(1100, 2100), 'EPSG:3035', 'EPSG:4326', true) p
        )
    """).fetchone()
    coords = [
        [lon - 0.01, lat - 0.01], [lon + 0.01, lat - 0.01],
        [lon + 0.01, lat + 0.01], [lon - 0.01, lat + 0.01],
        [lon - 0.01, lat - 0.01],
    ]
    path = tmp_path / "contours.geojson"
    path.write_text(json.dumps({
        "type": "FeatureCollection", "features": [{
            "type": "Feature", "properties": {"code": "A"},
            "geometry": {"type": "Polygon", "coordinates": [coords]},
        }],
    }), encoding="utf-8")
    con.execute("CREATE TABLE origins(cell_id BIGINT, ind DOUBLE)")
    con.execute("INSERT INTO origins VALUES (?, 20)", [cell])
    con.execute(
        "CREATE TABLE residences(cell_id BIGINT, idcom VARCHAR, main_residences DOUBLE)"
    )
    allocate._centres(con, path, 200)
    assert calls == [path]
    assert con.sql("SELECT cell_id, commune FROM centres").fetchall() == [(cell, "A")]


def test_centre_fallback_maps_arrondissements_and_resolves_overlap(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with duckdb.connect() as con:
        con.execute("LOAD spatial")
        con.execute("""
            CREATE TABLE contours AS SELECT code,
                ST_Transform(ST_MakeEnvelope(1000, 2000, 1200, 2200),
                             'EPSG:3035', 'EPSG:4326', true) AS geom
            FROM (VALUES ('75101'), ('99999')) t(code)
        """)
        monkeypatch.setattr(allocate, "contours_table", lambda *_: "contours")
        con.execute("CREATE TABLE origins AS SELECT 1000005::BIGINT cell_id, 20 ind")
        con.execute("""
            CREATE TABLE residences(
                cell_id BIGINT, idcom VARCHAR, main_residences DOUBLE
            )
        """)
        allocate._centres(con, Path("unused"), 200, {"75101": "75056"})
        assert con.sql("SELECT * FROM centres").fetchall() == [(1000005, "75056")]


def test_coastal_centres_use_largest_cell_overlap_then_bounded_nearest(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with duckdb.connect() as con:
        con.execute("LOAD spatial")
        con.execute("""
            CREATE TABLE contours AS SELECT code,
                ST_Transform(ST_GeomFromText(wkt), 'EPSG:3035', 'EPSG:4326', true) geom
            FROM (VALUES
                ('A','POLYGON((1000 2000,1020 2000,1020 2200,1000 2200,1000 2000))'),
                ('B','POLYGON((1120 2000,1200 2000,1200 2200,1120 2200,1120 2000))'),
                ('C','POLYGON((1300 2000,1400 2000,1400 2200,1300 2200,1300 2000))')
            ) t(code,wkt)
        """)
        monkeypatch.setattr(allocate, "contours_table", lambda *_: "contours")
        con.execute("""
            CREATE TABLE origins AS SELECT cell_id,20.0 ind FROM
                (VALUES (1000005::BIGINT),(1000008::BIGINT),(1000011::BIGINT))
                t(cell_id);
            CREATE TABLE residences(cell_id BIGINT,idcom VARCHAR,main_residences DOUBLE)
        """)
        allocate._centres(con, Path("unused"), 200, max_distance_m=200)
        assert con.sql("SELECT * FROM centres ORDER BY cell_id").fetchall() == [
            (1000005, "B")
        ]
        # Cell 8 is 300 m from C, and cell 11 is farther: both must stay unmatched.
        assert con.sql("SELECT count(*) FROM centres").fetchone()[0] == 1
        assert con.sql("SELECT * FROM population_centre_counts").fetchone() == (
            0, 1, 0, 2
        )
        con.execute("CREATE TABLE passage(native VARCHAR,commune VARCHAR)")
        with pytest.raises(ValueError, match="must match exactly one commune"):
            split_population(con, 1e-9)


@pytest.mark.parametrize("west", [1250, 1300])
def test_coastal_nearest_within_200m_preserves_population(
    monkeypatch: pytest.MonkeyPatch, west: int,
) -> None:
    with duckdb.connect() as con:
        con.execute("LOAD spatial")
        con.execute("""
            CREATE TABLE contours AS SELECT 'A' code,
                ST_Transform(ST_MakeEnvelope(?,2000,1400,2200),
                             'EPSG:3035','EPSG:4326',true) geom
        """, [west])
        con.execute("""
            CREATE TABLE origins AS SELECT 1000005::BIGINT cell_id,20.0 ind;
            CREATE TABLE residences(
                cell_id BIGINT,idcom VARCHAR,main_residences DOUBLE
            );
            CREATE TABLE passage(native VARCHAR,commune VARCHAR)
        """)
        monkeypatch.setattr(allocate, "contours_table", lambda *_: "contours")
        allocate._centres(con, Path("unused"), 200, max_distance_m=200)
        split_population(con, 1e-9)
        assert con.sql("SELECT commune,individuals FROM population_all").fetchall() == [
            ("A", 20.0)
        ]
        assert con.sql(
            "SELECT centre_nearest FROM population_centre_counts"
        ).fetchone() == (1,)


def test_allocation_fallbacks_and_epci_totals() -> None:
    con = duckdb.connect()
    _empty_typeact_tables(con)
    con.execute("CREATE TABLE controls(epci VARCHAR, sector VARCHAR, jobs DOUBLE)")
    con.execute(
        "INSERT INTO controls VALUES ('E1','BE',100), ('E1','FZ',50),"
        " ('E2','BE',40), ('E2','FZ',20)"
    )
    con.execute(
        "CREATE TABLE premises(cell_id BIGINT, commune VARCHAR,"
        " epci VARCHAR, job_group VARCHAR, weight DOUBLE, public_weight DOUBLE,"
        " footprint_weight DOUBLE)"
    )
    con.execute(
        "INSERT INTO premises VALUES (1,'A','E1','BE',3,2,3), (2,'B','E1','BE',1,0,1)"
    )
    _all_premises_from_groups(con)
    con.execute("INSERT INTO premises_all VALUES (3, 'C', 'E1', 4, 8)")
    con.execute(
        "CREATE TABLE population(cell_id BIGINT, commune VARCHAR,"
        " epci VARCHAR, individuals DOUBLE)"
    )
    con.execute(
        "INSERT INTO population VALUES (1,'A','E1',10), (2,'B','E1',30),"
        " (3,'C','E2',20)"
    )
    allocate_keys(con, ["BE", "FZ"], 1e-9, 30)
    assert con.sql(
        "SELECT epci, sector, fallback FROM allocation_fallbacks "
        "WHERE method = 'market' ORDER BY epci, sector"
    ).fetchall() == [
        ("E1", "BE", "group"),
        ("E1", "FZ", "all premises"),
        ("E2", "BE", "individuals"),
        ("E2", "FZ", "individuals"),
    ]
    assert con.sql(
        "SELECT epci, sector, sum(jobs) FROM allocated "
        "WHERE method = 'market' GROUP BY ALL ORDER BY 1,2"
    ).fetchall() == [
        ("E1", "BE", 100),
        ("E1", "FZ", 50),
        ("E2", "BE", 40),
        ("E2", "FZ", 20),
    ]
    assert con.sql("""
        SELECT jobs FROM allocated
        WHERE method='all_footprint' AND epci='E1' AND sector='BE' AND commune='C'
    """).fetchone()[0] == pytest.approx(100 * 8 / 12)
    assert con.sql("""
        SELECT jobs FROM allocated
        WHERE method='all premises' AND epci='E1' AND sector='BE' AND commune='C'
    """).fetchone()[0] == pytest.approx(50)
    assert (
        con.sql(
            "SELECT count(*) FROM (SELECT method, epci, sector, sum(jobs) AS jobs "
            "FROM allocated GROUP BY ALL) a JOIN controls c USING (epci, sector) "
            "WHERE abs(a.jobs-c.jobs)>1e-9"
        ).fetchone()[0]
        == 0
    )


def test_allocation_product_preserves_commune_and_epci_attribution(
    tmp_path: Path,
) -> None:
    con = duckdb.connect()
    con.execute("""
        CREATE TABLE chosen_allocated AS SELECT * FROM (VALUES
            ('market', 'E1', 'BE', 12345, '33001', 40.0),
            ('market', 'E2', 'BE', 12345, '33002', 60.0)
        ) t(method, epci, sector, cell_id, commune, jobs)
    """)

    products = [
        tmp_path / "jobs_2021_200m_market.parquet",
        tmp_path / "jobs_2021_200m_public.parquet",
        tmp_path / "jobs_2021_200m_agriculture.parquet",
    ]
    for product in products:
        allocate.write_allocation_product(con, product)
        table = pq.read_table(product)
        assert table.column_names == ["cell_id", "commune", "epci", "sector", "jobs"]
        rows = table.to_pylist()
        assert rows == [
            {
                "cell_id": 12345,
                "commune": "33001",
                "epci": "E1",
                "sector": "BE",
                "jobs": 40.0,
            },
            {
                "cell_id": 12345,
                "commune": "33002",
                "epci": "E2",
                "sector": "BE",
                "jobs": 60.0,
            },
        ]
        assert con.execute("""
            SELECT epci, sum(jobs) FROM read_parquet(?)
            GROUP BY epci ORDER BY epci
        """, [str(product)]).fetchall() == [("E1", 40.0), ("E2", 60.0)]
        assert sum(row["jobs"] for row in rows) == 100.0


def test_fz_construction_comparison_variants_and_fallback() -> None:
    con = duckdb.connect()
    con.execute("""
        CREATE TABLE selected_controls AS SELECT * FROM (VALUES
            ('E1', 'FZ', 40.0), ('E2', 'FZ', 60.0)
        ) t(epci, sector, jobs);
        CREATE TABLE members AS SELECT * FROM (VALUES
            ('A', 'E1'), ('B', 'E1'), ('C', 'E2'), ('D', 'E2')
        ) t(commune, epci);
        CREATE TABLE premises_all AS SELECT * FROM (VALUES
            (1, 'A', 'E1', 10.0, 0.0)
        ) t(cell_id, commune, epci, weight, footprint_weight);
        CREATE TABLE population AS SELECT * FROM (VALUES
            (1, 'A', 'E1', 10.0), (2, 'B', 'E1', 30.0),
            (3, 'C', 'E2', 40.0), (4, 'D', 'E2', 20.0)
        ) t(cell_id, commune, epci, individuals);
        CREATE TABLE construction_dense_population AS SELECT * FROM (VALUES
            (3, 'C', 'E2', 40.0)
        ) t(cell_id, commune, epci, weight);
        CREATE TABLE construction_sites AS SELECT * FROM (VALUES
            (2, 'B', 5.0)
        ) t(cell_id, commune, area_m2);
        CREATE TABLE construction_fitted_key AS SELECT * FROM (VALUES
            ('E1', 2, 'B', 2.0)
        ) t(epci, cell_id, commune, weight);
        CREATE TABLE construction_features AS SELECT * FROM (VALUES
            ('E1', 1, 'A', 1.0, 10.0, 10.0),
            ('E1', 2, 'B', 2.0, 0.0, 30.0),
            ('E2', 3, 'C', 0.0, 0.0, 40.0),
            ('E2', 4, 'D', 1.0, 0.0, 20.0)
        ) t(epci, cell_id, commune, fz, premises, individuals);
        CREATE TABLE allocated AS SELECT * FROM (VALUES
            ('market', 'E1', 'FZ', 1, 'A', 40.0),
            ('market', 'E2', 'FZ', 4, 'D', 60.0)
        ) t(method, epci, sector, cell_id, commune, jobs);
        CREATE TABLE allocation_fallbacks AS SELECT * FROM (VALUES
            ('E1', 'FZ', 'market', 'group'),
            ('E2', 'FZ', 'market', 'group')
        ) t(epci, sector, method, fallback);
        CREATE TABLE commune_controls AS SELECT * FROM (VALUES
            ('A', 'E1', 'group', 'FZ', 20.0),
            ('B', 'E1', 'group', 'FZ', 20.0),
            ('C', 'E2', 'group', 'FZ', 30.0),
            ('D', 'E2', 'group', 'FZ', 30.0)
        ) t(commune, epci, classification, sector, jobs);
        CREATE TABLE size_classes AS SELECT 'all' AS name, 0.0 AS lo,
                                      NULL::DOUBLE AS hi;
    """)
    allocate.allocate_construction_keys(con, 1e-9)
    con.execute("""
        CREATE TABLE requested_groups AS SELECT 'FZ' AS sector
    """)
    con.execute("""
        CREATE OR REPLACE TABLE allocation_fallbacks AS
        SELECT e.epci, 'FZ' AS sector, m.method, 'group' AS fallback
        FROM (VALUES ('E1'), ('E2')) e(epci)
        CROSS JOIN UNNEST(?) AS m(method)
    """, [list(allocate.CHOICE_METHODS)])
    scores = allocate._market_scores(
        con, allocate.CHOICE_METHODS + allocate.CONSTRUCTION_METHODS
    )
    assert set(scores["FZ"]) == (
        set(allocate.CHOICE_METHODS) | set(allocate.CONSTRUCTION_METHODS)
    )
    assert scores["FZ"]["construction_sites"] == pytest.approx(0.3)
    assert scores["FZ"]["construction_fitted"] == pytest.approx(0.3)
    assert con.sql("""
        SELECT method, epci, fallback FROM construction_fallbacks
        ORDER BY method, epci
    """).fetchall() == [
        ("construction_fitted", "E1", "own"),
        ("construction_fitted", "E2", "individuals"),
        ("construction_sites", "E1", "own"),
        ("construction_sites", "E2", "individuals"),
        ("construction_threshold", "E1", "all premises"),
        ("construction_threshold", "E2", "own"),
    ]
    assert con.sql("""
        SELECT method, epci, sum(jobs) FROM construction_allocated
        GROUP BY method, epci ORDER BY method, epci
    """).fetchall() == [
        ("construction_fitted", "E1", 40.0),
        ("construction_fitted", "E2", 60.0),
        ("construction_sites", "E1", 40.0),
        ("construction_sites", "E2", 60.0),
        ("construction_threshold", "E1", 40.0),
        ("construction_threshold", "E2", 60.0),
    ]
    config = load_jobs_config()
    config.construction.minimum_class_communes = 1
    config.report.small_count_threshold = 50
    report = allocate._construction_report(
        con,
        config,
        {"E1": np.array([1.0, 2.0, 3.0]), "E2": np.array([0.5, 1.0, 2.0])},
        np.array([1.0, 2.0, 3.0]),
    )
    assert "construction_threshold" in report
    assert "construction_sites" in report
    assert "construction_fitted" in report
    assert "| construction_threshold | all premises | <50 |" in report
    assert "| construction_sites | individuals | 60.00 |" in report
    assert "Held-out fit min-max" in report
    assert "| all | construction_fitted | <50 |" in report
    _, full = allocate.materialize_fitted_key(con, cross_validate=False)
    expected_features = np.asarray(
        con.sql("""
            SELECT fz, premises, individuals
            FROM construction_features WHERE epci='E1' ORDER BY cell_id
        """).fetchall(),
        dtype=np.float64,
    )
    expected_key = expected_features @ full
    con.execute("DROP TABLE construction_fitted_key")
    allocate.materialize_fitted_key(con, cross_validate=True)
    allocate._select_construction_allocation(con, "construction_fitted", 1e-9)
    selected = con.sql("""
        SELECT cell_id, jobs FROM construction_selected_allocated
        WHERE epci='E1' ORDER BY cell_id
    """).fetchall()
    expected_jobs = 40 * expected_key / expected_key.sum()
    assert [row[1] for row in selected] == pytest.approx(expected_jobs.tolist())
    assert con.sql("""
        SELECT epci, sum(jobs) FROM construction_selected_allocated
        GROUP BY epci ORDER BY epci
    """).fetchall() == [("E1", 40.0), ("E2", 60.0)]


def test_positive_control_without_any_key_is_error() -> None:
    con = duckdb.connect()
    _empty_typeact_tables(con)
    con.execute("CREATE TABLE controls(epci VARCHAR, sector VARCHAR, jobs DOUBLE)")
    con.execute("INSERT INTO controls VALUES ('E', 'BE', 1)")
    con.execute(
        "CREATE TABLE premises(cell_id BIGINT, commune VARCHAR,"
        " epci VARCHAR, job_group VARCHAR, weight DOUBLE, public_weight DOUBLE,"
        " footprint_weight DOUBLE)"
    )
    con.execute(
        "CREATE TABLE population(cell_id BIGINT, commune VARCHAR,"
        " epci VARCHAR, individuals DOUBLE)"
    )
    _all_premises_from_groups(con)
    with pytest.raises(ValueError, match="no.*key"):
        allocate_keys(con, ["BE"], 1e-9, 30)


@pytest.mark.parametrize("scope", ["department", "national", "none"])
def test_typeact_split_falls_back_to_department_sample(scope: str) -> None:
    con = duckdb.connect()
    con.execute("""
        CREATE TABLE premises_typeact(
            cell_id BIGINT, commune VARCHAR, epci VARCHAR, department VARCHAR,
            typeact VARCHAR, vacancy_proxy BOOLEAN, weight DOUBLE, premises BIGINT,
            footprint_weight DOUBLE
        )
    """)
    con.execute("""
        INSERT INTO premises_typeact VALUES
            (1, '33001', 'E1', '33', 'BUR1', false, 9.0, 1, 9.0),
            (2, '33002', 'E1', '33', 'BUR1', true, 6.0, 1, 6.0)
    """)
    con.execute("""
        CREATE TABLE typeact_samples(
            scope VARCHAR, scope_code VARCHAR, typeact VARCHAR,
            job_group VARCHAR, premises BIGINT
        )
    """)
    con.execute("""
        INSERT INTO typeact_samples VALUES
            ('epci', 'E1', 'BUR1', 'BE', 1),
            ('department', '33', 'BUR1', 'BE', 20),
            ('department', '33', 'BUR1', 'FZ', 10)
    """)
    if scope != "department":
        con.execute("DELETE FROM typeact_samples WHERE scope='department'")
    if scope == "national":
        con.execute("""
            INSERT INTO typeact_samples VALUES
                ('national', 'national', 'BUR1', 'BE', 20),
                ('national', 'national', 'BUR1', 'FZ', 10)
        """)

    _build_typeact_imputations(con, 30)

    assert con.sql("""
        SELECT DISTINCT sample_scope FROM typeact_shares
    """).fetchall() == ([] if scope == "none" else [(scope,)])
    assert con.sql("""
        SELECT method, sector, sum(weight)
        FROM typeact_imputed_weights
        GROUP BY method, sector ORDER BY method, sector
    """).fetchall() == ([] if scope == "none" else [
        ("typeact", "BE", 10.0),
        ("typeact", "FZ", 5.0),
        ("typeact_footprint", "BE", 10.0),
        ("typeact_footprint", "FZ", 5.0),
        ("typeact_no_vacancy", "BE", 6.0),
        ("typeact_no_vacancy", "FZ", 3.0),
    ])


def test_typeact_variant_allocates_split_weight_to_each_group() -> None:
    con = duckdb.connect()
    con.execute("CREATE TABLE controls(epci VARCHAR, sector VARCHAR, jobs DOUBLE)")
    con.execute("INSERT INTO controls VALUES ('E1', 'BE', 100), ('E1', 'FZ', 100)")
    con.execute("""
        CREATE TABLE premises(
            cell_id BIGINT, commune VARCHAR, epci VARCHAR, job_group VARCHAR,
            weight DOUBLE, public_weight DOUBLE, footprint_weight DOUBLE
        )
    """)
    con.execute("""
        INSERT INTO premises VALUES
            (1, 'A', 'E1', 'BE', 3, 0, 3), (1, 'A', 'E1', 'FZ', 2, 0, 2)
    """)
    _all_premises_from_groups(con)
    con.execute("""
        CREATE TABLE premises_typeact(
            cell_id BIGINT, commune VARCHAR, epci VARCHAR, department VARCHAR,
            typeact VARCHAR, vacancy_proxy BOOLEAN, weight DOUBLE, premises BIGINT,
            footprint_weight DOUBLE
        )
    """)
    con.execute("""
        INSERT INTO premises_typeact VALUES
            (2, 'B', 'E1', '33', 'BUR1', false, 9, 1, 18)
    """)
    con.execute("""
        CREATE TABLE typeact_samples(
            scope VARCHAR, scope_code VARCHAR, typeact VARCHAR,
            job_group VARCHAR, premises BIGINT
        )
    """)
    con.execute("""
        INSERT INTO typeact_samples VALUES
            ('epci', 'E1', 'BUR1', 'BE', 1),
            ('department', '33', 'BUR1', 'BE', 20),
            ('department', '33', 'BUR1', 'FZ', 10)
    """)
    con.execute("""
        CREATE TABLE population(
            cell_id BIGINT, commune VARCHAR, epci VARCHAR, individuals DOUBLE
        )
    """)
    con.execute("""
        INSERT INTO population VALUES
            (1, 'A', 'E1', 10), (2, 'B', 'E1', 30)
    """)

    allocate_keys(con, ["BE", "FZ"], 1e-9, 30)

    rows = {
        (method, sector, commune): jobs
        for method, sector, commune, jobs in con.sql("""
            SELECT method, sector, commune, jobs FROM allocated
            WHERE method IN ('market', 'typeact', 'typeact_footprint') ORDER BY ALL
        """).fetchall()
    }
    assert rows[("market", "BE", "A")] == pytest.approx(100)
    assert rows[("market", "FZ", "A")] == pytest.approx(100)
    assert rows[("typeact", "BE", "A")] == pytest.approx(100 / 3)
    assert rows[("typeact", "BE", "B")] == pytest.approx(200 / 3)
    assert rows[("typeact", "FZ", "A")] == pytest.approx(40)
    assert rows[("typeact", "FZ", "B")] == pytest.approx(60)
    assert rows[("typeact_footprint", "BE", "B")] == pytest.approx(80)


def test_commune_validation_reports_exact_error_and_tolerance() -> None:
    con = duckdb.connect()
    con.execute("""
        CREATE TABLE commune_controls AS
        SELECT i::VARCHAR AS commune, 'E' AS epci, 'group' AS classification,
               'BE' AS sector, 100.0 AS jobs FROM range(180) t(i)
    """)
    con.execute("""
        CREATE TABLE allocated AS
        SELECT m.method, 'E' AS epci, 'BE' AS sector, i AS cell_id,
               i::VARCHAR AS commune,
               CASE WHEN i < 119 THEN 120.0
                    WHEN i = 119 THEN 0.0 ELSE 60.0 END AS jobs
        FROM range(180) t(i)
        CROSS JOIN (
            VALUES ('market'), ('typeact'), ('typeact_no_vacancy'),
                   ('all premises'), ('individuals')
        ) m(method)
    """)
    con.execute("CREATE TABLE requested_groups AS SELECT 'BE' AS sector")
    con.execute(
        "CREATE TABLE selected_controls AS "
        "SELECT 'E' AS epci, 'BE' AS sector, 18000.0 AS jobs"
    )
    con.execute("""
        CREATE TABLE population AS
        SELECT i AS cell_id, i::VARCHAR AS commune, 'E' AS epci, 1.0 AS individuals
        FROM range(180) t(i)
    """)
    con.execute("CREATE TABLE population_centre_fallback(cell_id BIGINT, ind DOUBLE)")
    con.execute(
        "CREATE TABLE allocation_fallbacks AS "
        "SELECT 'E' AS epci, 'BE' AS sector, method, 'group' AS fallback "
        "FROM (VALUES ('market'), ('typeact'), ('typeact_no_vacancy'), "
        "('all premises'), ('individuals')) methods(method)"
    )
    con.execute("""
        CREATE TABLE typeact_shares(
            cell_id BIGINT, job_group VARCHAR, premises BIGINT, weight DOUBLE,
            share DOUBLE, vacancy_proxy BOOLEAN
        )
    """)
    con.execute("""
        CREATE TABLE premises AS SELECT 'BE' AS job_group, 100 AS premises,
            100.0 AS weight, 30.0 AS public_weight, 60 AS public_premises
    """)
    report = allocate._validation_report(con, load_jobs_config(), ["BE"])
    assert "| BE | overall | market | 180 | 13.56% |" in report
    assert "| BE | 50_to_499 | market | 180 | 13.56% |" in report
    assert "| BE | market | 119 | 100.00 |" in report


def test_market_build_report_and_resume(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    config = load_jobs_config()
    monkeypatch.setattr(
        allocate,
        "_stage_config_signature",
        lambda root, cfg, stage, year: {"jobs": _jobs_config_signature(cfg, stage)},
    )
    directory = tmp_path / "data" / "interim" / "landgrid"
    directory.mkdir(parents=True)
    for name in ("jobs.yaml", "origins.yaml", "sources.yaml"):
        path = tmp_path / "config" / name
        path.parent.mkdir(exist_ok=True)
        path.write_text("test", encoding="utf-8")
    for name in ("contours.geojson", "passage.zip"):
        (tmp_path / name).write_bytes(b"synthetic")
    (directory / "osm_jobs_2022.parquet").write_bytes(b"synthetic OSM")

    def parquet(name: str, rows: list[dict]) -> Path:
        path = directory / name
        pq.write_table(pa.Table.from_pylist(rows), path)
        return path

    parquet(
        "origins_2021_200m.parquet",
        [{"cell_id": 1, "ind": 100.0}, {"cell_id": 2, "ind": 20.0}],
    )
    parquet(
        "ff_cell_communes_2022.parquet",
        [
            {"cell_id": 1, "idcom": "old", "main_residences": 1},
            {"cell_id": 1, "idcom": "B", "main_residences": 3},
        ],
    )
    (directory / "ff_cells_2022.json").write_text(
        json.dumps({"cog": {"source_year": 2022}}), encoding="utf-8"
    )
    premises = parquet(
        "jobs_ff_premises_2021.parquet",
        [
            {
                "cell_id": 1,
                "commune": "A",
                "job_group": "BE",
                "weight": 3.0,
                "footprint_weight": 3.0,
                "premises": 1,
                "public_weight": 1.0,
                "public_premises": 1,
            }
        ]
        + [
            {
                "cell_id": 1,
                "commune": "A",
                "job_group": group,
                "weight": 1.0,
                "footprint_weight": 1.0,
                "premises": 1,
                "public_weight": 0.0,
                "public_premises": 0,
            }
            for group in ("OZ", "PZ", "QA", "QB")
        ],
    )
    all_premises = parquet(
        "jobs_ff_premises_2021_all.parquet",
        [
            {
                "cell_id": 1,
                "commune": "A",
                "weight": 3.0,
                "footprint_weight": 3.0,
            }
        ],
    )
    typeact_path = directory / "jobs_ff_premises_2021_typeact.parquet"
    pq.write_table(
        pa.table(
            {
                "cell_id": pa.array([], type=pa.int64()),
                "commune": pa.array([], type=pa.string()),
                "epci": pa.array([], type=pa.string()),
                "department": pa.array([], type=pa.string()),
                "typeact": pa.array([], type=pa.string()),
                "vacancy_proxy": pa.array([], type=pa.bool_()),
                "weight": pa.array([], type=pa.float64()),
                "footprint_weight": pa.array([], type=pa.float64()),
                "premises": pa.array([], type=pa.int64()),
            }
        ),
        typeact_path,
    )
    typeact_samples_path = directory / "jobs_ff_premises_2021_typeact_samples.parquet"
    pq.write_table(
        pa.table(
            {
                "scope": pa.array([], type=pa.string()),
                "scope_code": pa.array([], type=pa.string()),
                "typeact": pa.array([], type=pa.string()),
                "job_group": pa.array([], type=pa.string()),
                "premises": pa.array([], type=pa.int64()),
            }
        ),
        typeact_samples_path,
    )
    premises_report = directory / "premises_report.md"
    premises_report.write_text("synthetic", encoding="utf-8")
    ff_source = tmp_path / "synthetic_ff_2021"
    ff_source.write_text("synthetic", encoding="utf-8")
    (directory / "jobs_ff_premises_2021_summary.json").write_text(
        json.dumps(
            {
                "signature": {
                    "version": 5,
                    "config": {"jobs": _jobs_config_signature(config, "premises")},
                    "inputs": _file_signatures([ff_source], tmp_path),
                },
                "outputs": _file_signatures(
                    [
                        premises,
                        all_premises,
                        typeact_path,
                        typeact_samples_path,
                        premises_report,
                    ],
                    tmp_path,
                ),
            }
        ),
        encoding="utf-8",
    )
    commune_rows = [
        {
            "commune": commune,
            "epci": "E",
            "classification": "group",
            "sector": sector,
            "jobs": 100.0 if commune == "A" else 0.0,
        }
        for commune in ("A", "B")
        for sector in config.job_groups
    ]
    commune_rows += [
        {
            "commune": commune,
            "epci": "E",
            "classification": "NA5",
            "sector": f"NA5:{sector}",
            "jobs": 100.0 if commune == "A" else 0.0,
        }
        for commune in ("A", "B")
        for sector in config.na5
    ]
    parquet("jobs_controls_2021_commune.parquet", commune_rows)
    parquet(
        "jobs_controls_2021_epci.parquet",
        [
            {"epci": "E", "classification": "group", "sector": sector, "jobs": 100.0}
            for sector in config.job_groups
        ],
    )
    monkeypatch.setattr(allocate, "load_jobs_config", lambda _: config)
    monkeypatch.setattr(
        allocate,
        "load_origins_config",
        lambda _: SimpleNamespace(
            cog_arrondissements={},
            report=SimpleNamespace(
                output_directory="data/interim/landgrid",
                ff_cell_communes_pattern="ff_cell_communes_{vintage}.parquet",
                metadata_pattern="ff_cells_{vintage}.json",
            ),
            downscale=SimpleNamespace(
                output_pattern="origins_{year}_200m.parquet", cell_resolution_m=200
            ),
        ),
    )
    monkeypatch.setattr(allocate, "load_manifest", lambda _: [])
    monkeypatch.setattr(
        allocate,
        "_source_path",
        lambda _, source: Path(
            "contours.geojson"
            if source == config.market.contours_source
            else "passage.zip"
        ),
    )
    def stage_population(
        con: duckdb.DuckDBPyConnection, root: Path, cfg: object, year: int,
    ) -> None:
        con.execute("""
            CREATE TABLE passage(native VARCHAR, commune VARCHAR);
            INSERT INTO passage VALUES ('old', 'A'), ('B', 'B')
        """)
        con.execute("CREATE TABLE centres(cell_id BIGINT, commune VARCHAR)")
        con.execute("INSERT INTO centres VALUES (2, 'A')")
        split_population(con, 1e-9)

    monkeypatch.setattr(
        "landgrid.jobs.national_keys._stage_population_geography", stage_population
    )
    monkeypatch.setattr(
        "landgrid.jobs.public_sites._stage_contours",
        lambda con, path: con.execute(
            "CREATE TABLE site_contours(commune VARCHAR, epci VARCHAR)"
        ),
    )

    def construction_sites(
        con: duckdb.DuckDBPyConnection,
        path: Path,
        resolution: int,
        tags: list[tuple[str, str]],
    ) -> None:
        con.execute(
            "CREATE TABLE construction_sites("
            "cell_id BIGINT, commune VARCHAR, area_m2 DOUBLE)"
        )

    def fitted_key(
        con: duckdb.DuckDBPyConnection, *, cross_validate: bool
    ) -> tuple[dict[str, np.ndarray], np.ndarray]:
        con.execute("""
            CREATE TABLE construction_fitted_key AS
            SELECT epci, cell_id, commune, individuals AS weight
            FROM construction_features
        """)
        coefficients = np.array([0.0, 0.0, 1.0])
        return {"E": coefficients}, coefficients

    monkeypatch.setattr(allocate, "stage_construction_sites", construction_sites)
    monkeypatch.setattr(allocate, "materialize_fitted_key", fitted_key)
    result = allocate.build_market(2021, config.market.groups, tmp_path)
    market_product = pq.read_table(result)
    assert market_product.column_names == [
        "cell_id", "commune", "epci", "sector", "jobs"
    ]
    rows = (
        duckdb.connect()
        .execute(
            "SELECT sector, sum(jobs) FROM read_parquet(?) GROUP BY sector",
            [str(result)],
        )
        .fetchall()
    )
    assert dict(rows) == dict.fromkeys(config.market.groups, 100.0)
    report = directory / "jobs_2021_market_validation.md"
    text = report.read_text(encoding="utf-8")
    assert "Centre fallback across the full origins grid: <50 cells" in text
    assert "NA5:GU" in text
    assert "Dissimilarity" in text
    assert "typeact_no_vacancy" in text
    assert "all premises" in text
    assert "FZ construction comparison" in text
    assert "Maximum EPCI control difference" in text
    mtime = result.stat().st_mtime_ns
    checkpoint = directory / config.market.checkpoint_pattern.format(year=2021)
    legacy = json.loads(checkpoint.read_text(encoding="utf-8"))
    legacy["outputs"].update(_file_signatures([report], tmp_path))
    checkpoint.write_text(json.dumps(legacy), encoding="utf-8")
    report.write_text("changed market report", encoding="utf-8")
    config.public_sites.amenity["OZ"].append("synthetic_change")
    assert allocate.build_market(2021, config.market.groups, tmp_path) == result
    assert result.stat().st_mtime_ns == mtime
    for old, new in (
        ("origins_2021_200m.parquet", "origins_2023_200m.parquet"),
        ("ff_cell_communes_2022.parquet", "ff_cell_communes_2024.parquet"),
        ("ff_cells_2022.json", "ff_cells_2024.json"),
        ("jobs_ff_premises_2021.parquet", "jobs_ff_premises_2023.parquet"),
        ("jobs_ff_premises_2021_all.parquet", "jobs_ff_premises_2023_all.parquet"),
        (
            "jobs_ff_premises_2021_typeact.parquet",
            "jobs_ff_premises_2023_typeact.parquet",
        ),
        (
            "jobs_ff_premises_2021_typeact_samples.parquet",
            "jobs_ff_premises_2023_typeact_samples.parquet",
        ),
        ("jobs_controls_2021_commune.parquet", "jobs_controls_2023_commune.parquet"),
        ("jobs_controls_2021_epci.parquet", "jobs_controls_2023_epci.parquet"),
    ):
        (directory / new).write_bytes((directory / old).read_bytes())
    (directory / "osm_jobs_2024.parquet").write_bytes(b"synthetic OSM")
    summary = json.loads(
        (directory / "jobs_ff_premises_2021_summary.json").read_text(encoding="utf-8")
    )
    ff_source_2023 = tmp_path / "synthetic_ff_2023"
    ff_source_2023.write_text("synthetic", encoding="utf-8")
    summary["signature"]["inputs"] = _file_signatures([ff_source_2023], tmp_path)
    summary["outputs"] = _file_signatures(
        [
            directory / name
            for name in (
                "jobs_ff_premises_2023.parquet",
                "jobs_ff_premises_2023_all.parquet",
                "jobs_ff_premises_2023_typeact.parquet",
                "jobs_ff_premises_2023_typeact_samples.parquet",
                "premises_report.md",
            )
        ],
        tmp_path,
    )
    (directory / "jobs_ff_premises_2023_summary.json").write_text(
        json.dumps(summary), encoding="utf-8"
    )
    output_2023 = directory / config.market.output_pattern.format(year=2023)
    output_2023.write_bytes(b"preserve allocation")
    choice_file = directory / config.market.choice_file
    choice_file.write_text('{"unchanged": true}\n', encoding="utf-8")
    allocate.build_market(2023, config.market.groups, tmp_path, use_choice=False)
    assert output_2023.read_bytes() == b"preserve allocation"
    assert choice_file.read_text(encoding="utf-8") == '{"unchanged": true}\n'
    score_2021 = directory / "jobs_2021_market_scores.json"
    score_2023 = directory / "jobs_2023_market_scores.json"
    choice_path = allocate.build_choice(tmp_path)
    choice = json.loads(choice_path.read_text(encoding="utf-8"))
    choice["chosen_methods"] = dict.fromkeys(config.market.groups, "individuals")
    choice_path.write_text(json.dumps(choice), encoding="utf-8")
    original_scores = [path.read_bytes() for path in (score_2021, score_2023)]
    market_scores = allocate._market_scores

    def rounded_scores(
        con: duckdb.DuckDBPyConnection,
        methods: tuple[str, ...] = allocate.CHOICE_METHODS,
    ) -> dict[str, dict[str, float]]:
        scores = market_scores(con, methods)
        if "BE" in scores:
            scores["BE"]["market"] += 1e-16
        return scores

    monkeypatch.setattr(allocate, "_market_scores", rounded_scores)
    allocate.build_market(2021, config.market.groups, tmp_path)
    allocate.build_market(2023, config.market.groups, tmp_path)
    market_checkpoint = json.loads(
        (directory / "jobs_2023_market_checkpoint.json").read_text(
            encoding="utf-8"
        )
    )
    market_provenance = market_checkpoint["choice_provenance"]
    assert market_provenance["methods_by_group"] == dict.fromkeys(
        config.market.groups, "individuals"
    )
    assert market_provenance["sha256"] == hashlib.sha256(
        choice_file.read_bytes()
    ).hexdigest()
    assert [path.read_bytes() for path in (score_2021, score_2023)] == original_scores
    assert duckdb.connect().execute(
        "SELECT sum(jobs) FROM read_parquet(?) WHERE sector='BE' AND cell_id=2",
        [str(result)],
    ).fetchone()[0] == pytest.approx(100 * 20 / 120)
    shutil.copyfile(
        Path("config") / "jobs_public.yaml", tmp_path / "config" / "jobs_public.yaml"
    )
    public = allocate._public_config(tmp_path, config)
    for year in (2021, 2023):
        sites = parquet(
            f"jobs_public_sites_{year}.parquet",
            [
                {
                    "cell_id": 1,
                    "commune": "A",
                    "job_group": group,
                    "osm_surface": 1.0,
                    "ff_surface": 2.0,
                }
                for group in public.groups
            ],
        )
        report_path = directory / f"jobs_public_sites_{year}_report.md"
        report_path.write_text("synthetic", encoding="utf-8")
        checkpoint = directory / f"jobs_public_sites_{year}_checkpoint.json"
        checkpoint.write_text(
            json.dumps(
                {
                    "signature": {
                        "version": 3,
                        "config": allocate._stage_config_signature(
                            tmp_path, config, "public_sites", year
                        ),
                        "inputs": {},
                    },
                    "outputs": _file_signatures([sites, report_path], tmp_path),
                }
            ),
            encoding="utf-8",
        )
        allocate.build_public(year, public.groups, tmp_path, use_choice=False)
    comparison_checkpoint = directory / "jobs_2021_public_checkpoint.json"
    original_checkpoint = comparison_checkpoint.read_text(encoding="utf-8")
    legacy = json.loads(original_checkpoint)
    legacy["signature"]["version"] = 1
    comparison_checkpoint.write_text(json.dumps(legacy), encoding="utf-8")
    with pytest.raises(ValueError, match="public comparison for 2021 is stale"):
        allocate.build_public_choice(tmp_path)
    comparison_checkpoint.write_text(original_checkpoint, encoding="utf-8")
    before_public = json.loads(choice_path.read_text(encoding="utf-8"))
    previous_public = {
        "OZ": "all premises", "PZ": "osm_ff", "QA": "osm_ff", "QB": "individuals"
    }
    before_public["chosen_methods"].update(previous_public)
    choice_path.write_text(json.dumps(before_public), encoding="utf-8")
    allocate.build_public_choice(tmp_path)
    updated = json.loads(choice_path.read_text(encoding="utf-8"))
    output_text = capsys.readouterr().out
    assert all(
        message in output_text for message in allocate._choice_change_messages(
            previous_public,
            {group: updated["chosen_methods"][group] for group in public.groups},
        )
    )
    assert all(
        updated["chosen_methods"][g] == "individuals" for g in config.market.groups
    )
    assert set(public.groups) <= updated["chosen_methods"].keys()
    legacy_choice = dict(updated)
    legacy_choice.pop("public_config_signatures")
    choice_path.write_text(json.dumps(legacy_choice), encoding="utf-8")
    with pytest.raises(ValueError, match="public choice is missing or invalid"):
        allocate.build_public(2021, public.groups, tmp_path)
    choice_path.write_text(json.dumps(updated), encoding="utf-8")
    public_scores = [
        (directory / f"jobs_{year}_public_scores.json").read_bytes()
        for year in (2021, 2023)
    ]
    for year in (2021, 2023):
        public_output = allocate.build_public(year, public.groups, tmp_path)
        totals = (
            duckdb.connect()
            .execute(
                "SELECT sector, sum(jobs) FROM read_parquet(?) GROUP BY sector",
                [str(public_output)],
            )
            .fetchall()
        )
        assert dict(totals) == dict.fromkeys(public.groups, 100.0)
        assert "NA5:OQ" in (directory / f"jobs_{year}_public_validation.md").read_text(
            encoding="utf-8"
        )
        public_checkpoint = json.loads(
            (directory / f"jobs_{year}_public_checkpoint.json").read_text(
                encoding="utf-8"
            )
        )
        assert public_checkpoint["choice_provenance"]["methods_by_group"] == {
            group: updated["chosen_methods"][group] for group in public.groups
        }
        assert public_checkpoint["choice_provenance"]["sha256"] == hashlib.sha256(
            choice_path.read_bytes()
        ).hexdigest()
    assert public_scores == [
        (directory / f"jobs_{year}_public_scores.json").read_bytes()
        for year in (2021, 2023)
    ]
    mtime = public_output.stat().st_mtime_ns
    report = directory / "jobs_2023_public_validation.md"
    checkpoint = directory / "jobs_2023_public_checkpoint.json"
    legacy = json.loads(checkpoint.read_text(encoding="utf-8"))
    legacy["outputs"].update(_file_signatures([report], tmp_path))
    checkpoint.write_text(json.dumps(legacy), encoding="utf-8")
    report.write_text("changed public report", encoding="utf-8")
    allocate.build_public(2023, public.groups, tmp_path)
    assert public_output.stat().st_mtime_ns == mtime
    config.market.typeact_min_premises += 1
    config.construction.population_threshold += 1
    allocate.build_public(2023, public.groups, tmp_path)
    assert public_output.stat().st_mtime_ns == mtime
    config.market.typeact_min_premises -= 1
    config.construction.population_threshold -= 1
    updated["chosen_methods"]["AZ"] = "fitted_land_individuals"
    choice_path.write_text(json.dumps(updated), encoding="utf-8")
    allocate.build_public(2023, public.groups, tmp_path)
    assert public_output.stat().st_mtime_ns == mtime
    allocate.build_market(2023, config.market.groups, tmp_path)
    public_score = directory / "jobs_2021_public_scores.json"
    public_score_stat = public_score.stat()
    public_score.write_bytes(public_scores[0] + b" ")
    with pytest.raises(ValueError, match="public choice scores changed"):
        allocate.build_public(2023, public.groups, tmp_path)
    public_score.write_bytes(public_scores[0])
    os.utime(
        public_score, ns=(public_score_stat.st_atime_ns, public_score_stat.st_mtime_ns)
    )
    score_2021.write_bytes(original_scores[0] + b" ")
    with pytest.raises(ValueError, match="scores changed"):
        allocate.build_market(2023, config.market.groups, tmp_path)
    score_2021.write_bytes(original_scores[0])
    original_ff = ff_source.read_bytes()
    ff_stat = ff_source.stat()
    ff_source.write_bytes(original_ff + b"changed")
    with pytest.raises(ValueError, match="stale"):
        allocate.build_public(2023, public.groups, tmp_path)
    with pytest.raises(ValueError, match="premises for 2021 changed"):
        allocate.build_market(2023, config.market.groups, tmp_path)
    ff_source.write_bytes(original_ff)
    os.utime(ff_source, ns=(ff_stat.st_atime_ns, ff_stat.st_mtime_ns))
    origin_2021 = directory / "origins_2021_200m.parquet"
    origin_2021.write_bytes(origin_2021.read_bytes() + b"changed")
    with pytest.raises(ValueError, match="validation inputs for 2021"):
        allocate.build_market(2023, config.market.groups, tmp_path)
