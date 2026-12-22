import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from landgrid.jobs import national_keys
from landgrid.jobs.controls import load_jobs_config


def _raw_rows() -> list[tuple[str, str, str, str, float]]:
    rows = []
    for i in range(6):
        commune, epci = f"C{i}", f"E{i // 2}"
        for group in ("AZ", "BE", "FZ"):
            rows.extend(
                [
                    (commune, epci, group, "_observed", float(10 + 5 * i)),
                    (commune, epci, group, "individuals", float(1 + i)),
                    (commune, epci, group, "all premises", float(2 + i)),
                    (commune, epci, group, "all_footprint", float(2 + i)),
                    (commune, epci, group, "_coded_all", float(2 + i)),
                    (commune, epci, group, "market", float(2 + i)),
                ]
            )
        rows.append((commune, epci, "FZ", "_feature_fz", float(i)))
        for kind in national_keys._LAND_KINDS:
            rows.append((commune, epci, "AZ", f"_feature_{kind}", float(i + 1)))
    return rows


def test_population_passage_uses_other_vintages_and_control_units(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config = load_jobs_config()

    def workbook(_path, _sheet, _range, query):
        columns = query.split(" FROM")[0].removeprefix("SELECT ").split(", ")
        records = [
            {2021: "old", 2022: "old", 2023: "new", 2024: "new", 2026: "new"},
            {2021: "split", 2022: "split", 2023: "left", 2024: "left", 2026: "left"},
            {2021: "split", 2022: "split", 2023: "right", 2024: "right", 2026: "right"},
            {2021: "merged", 2022: None, 2023: "new", 2024: "new", 2026: "new"},
            {2021: "69123", 2022: "69123", 2023: "69123", 2024: "69123", 2026: "69123"},
        ]
        return [
            tuple(row.get(int(col.removeprefix("CODGEO_"))) for col in columns)
            for row in records
        ]

    monkeypatch.setattr(national_keys, "_read_workbook", workbook)
    passage = national_keys._population_passage(
        Path("unused"),
        config,
        2023,
        2024,
        {"new": "E", "left": "E", "right": "E", "69123": "L"},
        {"E", "L"},
        {"69381": "69123", "75101": "75056", "13201": "13055"},
    )
    assert passage["merged"] == passage["old"] == "new"
    assert passage["left"] == passage["right"] == passage["split"] == "split"
    assert passage["69381"] == "69123"
    assert passage["75101"] == "75056"
    assert passage["13201"] == "13055"


def test_shared_population_geography_maps_residences_and_centres(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    config = load_jobs_config()
    origins = SimpleNamespace(
        report=SimpleNamespace(
            output_directory="inputs", metadata_pattern="metadata_{vintage}.json"
        ),
        downscale=SimpleNamespace(cell_resolution_m=200),
        cog_arrondissements={"75101": "75056"},
    )
    (tmp_path / "inputs").mkdir()
    (tmp_path / "inputs" / "metadata_2022.json").write_text(
        '{"cog":{"source_year":2021}}', encoding="utf-8"
    )
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "areas.yaml").write_text(
        "population_centre_max_distance_m: 200\n", encoding="utf-8"
    )
    monkeypatch.setattr(national_keys, "load_origins_config", lambda _: origins)
    monkeypatch.setattr(national_keys, "load_manifest", lambda _: [])
    monkeypatch.setattr(national_keys, "_source_path", lambda _, name: Path(name))
    monkeypatch.setattr(
        national_keys, "_read_epci_members", lambda *_: {"60694": "E", "75056": "P"}
    )
    passage = {"60694": "60054", "75101": "75056", "75056": "75056"}
    monkeypatch.setattr(national_keys, "_population_passage", lambda *_: passage)
    centre_calls = []

    def centres(con, contours, resolution, mapping, *, max_distance_m):
        centre_calls.append((resolution, mapping, max_distance_m))
        con.execute("CREATE TABLE centres AS SELECT 2 AS cell_id, '60054' AS commune")

    monkeypatch.setattr(national_keys, "_centres", centres)
    with duckdb.connect() as con:
        con.execute("""
            CREATE TABLE origins AS SELECT * FROM (VALUES (1, 10.0), (2, 5.0))
                t(cell_id, ind);
            CREATE TABLE residences AS
                SELECT 1 AS cell_id, '75101' AS idcom, 1.0 AS main_residences;
            CREATE TABLE members AS SELECT * FROM (
                VALUES ('60054', 'E'), ('75056', 'P')
            )
                t(commune, epci)
        """)
        national_keys._stage_population_geography(con, tmp_path, config, 2021)
        assert con.sql(
            "SELECT cell_id,commune,individuals FROM population_all ORDER BY cell_id"
        ).fetchall() == [(1, "75056", 10.0), (2, "60054", 5.0)]
        assert centre_calls == [(200, passage, 200)]
        assert con.sql(
            "SELECT commune FROM passage WHERE native='60694'"
        ).fetchone() == ("60054",)


def test_section_7_1_fits_and_normalizes_whole_epcis() -> None:
    config = load_jobs_config()
    config.job_groups = {g: config.job_groups[g] for g in ("AZ", "BE", "FZ")}
    with duckdb.connect() as con:
        con.execute("""
            CREATE TABLE raw_keys(
                commune VARCHAR,epci VARCHAR,sector VARCHAR,method VARCHAR,weight DOUBLE
            )
        """)
        # Commune fragments from separate areas are combined before any fit.
        rows = _raw_rows()
        con.executemany("INSERT INTO raw_keys VALUES (?,?,?,?,?)", rows[::2])
        con.executemany("INSERT INTO raw_keys VALUES (?,?,?,?,?)", rows[1::2])
        fits = national_keys.fit_national_keys(con)
        assert set(fits["construction_fitted"]["heldout"]) == {"E0", "E1", "E2"}
        for cv in (True, False):
            national_keys.materialize_fitted_weights(con, fits, cross_validate=cv)
            national_keys.allocate_national_candidates(con, config)
            assert (
                con.sql("""
                SELECT max(abs(p.jobs-o.jobs)) FROM (
                    SELECT epci,sector,method,sum(jobs) jobs
                    FROM national_predictions GROUP BY ALL
                ) p JOIN (
                    SELECT epci,sector,sum(weight) jobs FROM raw_keys
                    WHERE method='_observed' GROUP BY ALL
                ) o USING(epci,sector)
            """).fetchone()[0]
                < 1e-9
            )


def test_candidates_reject_unobserved_split_successor_keys() -> None:
    config = load_jobs_config()
    config.job_groups = {"BE": config.job_groups["BE"]}
    with duckdb.connect() as con:
        con.execute("""
            CREATE TABLE raw_keys AS SELECT * FROM (VALUES
                ('60054','E','BE','_observed',100.0),
                ('60054','E','BE','individuals',1.0),
                ('60054','E','BE','all premises',1.0),
                ('60694','E','BE','all premises',1.0)
            ) t(commune,epci,sector,method,weight);
            CREATE TABLE fitted_keys AS SELECT * FROM raw_keys WHERE false
        """)
        with pytest.raises(ValueError, match="unobserved"):
            national_keys.allocate_national_candidates(con, config)


def test_cached_split_keys_reaggregate_without_losing_epci_jobs(tmp_path: Path) -> None:
    config = load_jobs_config()
    config.job_groups = {"BE": config.job_groups["BE"]}
    members = tmp_path / "members.parquet"
    pq.write_table(pa.table({
        "commune": ["60054", "60694"],
        "control_commune": ["60054", "60054"], "epci": ["E", "E"],
    }), members)
    with duckdb.connect() as con:
        con.execute("""
            CREATE TABLE cached AS SELECT * FROM (VALUES
                ('60054','E','BE','_observed',100.0),
                ('60054','E','BE','individuals',1.0),
                ('60054','E','BE','all premises',1.0),
                ('60694','E','BE','all premises',3.0)
            ) t(commune,epci,sector,method,weight)
        """)
        national_keys._remap_cached_control_keys(con, "cached", members)
        con.execute("""
            CREATE TABLE raw_keys AS SELECT * FROM remapped_core_keys;
            CREATE TABLE fitted_keys AS SELECT * FROM raw_keys WHERE false
        """)
        national_keys.allocate_national_candidates(con, config)
        assert con.sql("""
            SELECT min(jobs),max(jobs) FROM national_predictions
        """).fetchone() == (100.0, 100.0)
        assert con.sql("""
            SELECT weight FROM raw_keys WHERE method='all premises'
        """).fetchone() == (4.0,)


def test_large_control_communes_require_a_premises_key() -> None:
    config = load_jobs_config()
    with duckdb.connect() as con:
        con.execute("""
            CREATE TABLE raw_keys AS SELECT * FROM (VALUES
                ('75056','E','BE','_observed',500.0),
                ('75056','E','BE','all premises',0.0)
            ) t(commune,epci,sector,method,weight)
        """)
        with pytest.raises(ValueError, match="75056"):
            national_keys._check_premises_coverage(con, config, "raw_keys")
        con.execute("UPDATE raw_keys SET weight=1 WHERE method='all premises'")
        national_keys._check_premises_coverage(con, config, "raw_keys")


def test_core_export_does_not_fit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = load_jobs_config()
    monkeypatch.setattr(national_keys, "load_jobs_config", lambda _: config)
    monkeypatch.setattr(
        national_keys, "load_pilot_config", lambda _: SimpleNamespace(department="75")
    )
    monkeypatch.setattr(
        national_keys,
        "fit_farm_weights",
        lambda *_: pytest.fail("area export must never fit"),
    )
    source = tmp_path / "source"
    source.write_text("fixture")

    def stage(con, *_):
        con.execute("""
            CREATE TABLE cell_keys AS SELECT 1 cell_id,'75056' commune,'E1' epci,
                'FZ' sector,'all premises' AS method,2.0 weight;
            CREATE TABLE commune_controls_input AS
                SELECT '75056' commune,'E1' epci,'FZ' sector,
                       'group' classification,100.0 jobs
        """)
        return [source]

    monkeypatch.setattr(national_keys, "stage_cell_keys", stage)
    output = national_keys.export_core_keys(2021, tmp_path)
    with duckdb.connect() as con:
        assert con.execute(
            "SELECT method,weight FROM read_parquet(?) ORDER BY method",
            [str(output)],
        ).fetchall() == [("_observed", 100.0), ("all premises", 2.0)]
    before = output.stat().st_mtime_ns
    monkeypatch.setattr(
        national_keys,
        "stage_cell_keys",
        lambda *_: pytest.fail("completed raw export must not be recomputed"),
    )
    assert national_keys.export_core_keys(2021, tmp_path) == output
    assert output.stat().st_mtime_ns == before


def test_area_uses_persisted_full_coefficients_and_checks_provenance(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config = load_jobs_config()
    monkeypatch.setattr(national_keys, "load_jobs_config", lambda _: config)
    monkeypatch.setattr(
        national_keys, "load_pilot_config", lambda _: SimpleNamespace(department="75")
    )
    monkeypatch.setattr(national_keys, "_stage_config_signature", lambda *_: {})
    monkeypatch.setattr(
        national_keys,
        "fit_farm_weights",
        lambda *_: pytest.fail("allocation must never fit"),
    )
    (tmp_path / "data" / "raw").mkdir(parents=True)
    directory = tmp_path / config.report.output_directory
    directory.mkdir(parents=True)
    raw = directory / config.report.national_inputs_pattern.format(year=2021)
    raw.write_bytes(b"raw evidence")
    raw.with_suffix(".json").write_text(
        json.dumps(
            {
                "version": 1,
                "inputs": {},
                "output": national_keys._signatures([raw], tmp_path),
            }
        )
    )
    target_dir = tmp_path / config.report.national_directory
    target_dir.mkdir(parents=True)
    candidates = target_dir / config.report.national_candidates_pattern.format(
        year=2021
    )
    targets = target_dir / config.report.allocation_targets_pattern.format(year=2021)
    table = pa.table(
        {
            "commune": ["75056"],
            "epci": ["E1"],
            "sector": ["FZ"],
            "method": ["construction_fitted"],
            "key_method": ["construction_fitted"],
            "jobs": [100.0],
        }
    )
    pq.write_table(table, candidates)
    pq.write_table(table, targets)
    choice = {
        "national_fit_version": 1,
        "chosen_methods": {"FZ": "construction_fitted"},
        "raw_core_inputs": {
            str(raw.relative_to(tmp_path)): hashlib.sha256(raw.read_bytes()).hexdigest()
        },
        "candidate_sha256": {
            str(candidates.relative_to(tmp_path)): hashlib.sha256(
                candidates.read_bytes()
            ).hexdigest()
        },
        "fitted_coefficients": {
            "2021": {
                "construction_fitted": {
                    "sector": "FZ",
                    "features": ["_feature_fz", "individuals"],
                    "full": [1.0, 0.0],
                    "heldout": {"E1": [0.0, 1.0]},
                }
            }
        },
    }
    choice_path = directory / config.market.choice_file
    choice_path.write_text(json.dumps(choice))

    def stage(con, *_):
        con.execute("""
            CREATE TABLE cell_keys AS SELECT * FROM (VALUES
                (1,'75056','E1','FZ','_feature_fz',1.0),
                (2,'75056','E1','FZ','_feature_fz',3.0),
                (1,'75056','E1','FZ','individuals',3.0),
                (2,'75056','E1','FZ','individuals',1.0)
            ) t(cell_id,commune,epci,sector,method,weight)
        """)
        return []

    monkeypatch.setattr(national_keys, "stage_cell_keys", stage)
    output = national_keys.allocate_area_keys(
        tmp_path, 2021, ["FZ"], "market", target_dir
    )
    with duckdb.connect() as con:
        assert con.execute(
            "SELECT cell_id,jobs FROM read_parquet(?) ORDER BY cell_id", [str(output)]
        ).fetchall() == [(1, 25.0), (2, 75.0)]
    from landgrid.jobs import outputs

    monkeypatch.setattr(outputs, "_stage_config_signature", lambda *_: {})
    outputs._check_allocation_checkpoint(
        tmp_path,
        config,
        "market",
        2021,
        directory / config.market.checkpoint_pattern.format(year=2021),
        output,
        choice_path,
        {"FZ": "construction_fitted"},
    )
    monkeypatch.setattr(
        national_keys,
        "stage_cell_keys",
        lambda *_: pytest.fail("unchanged allocation must reuse its checkpoint"),
    )
    assert (
        national_keys.allocate_area_keys(tmp_path, 2021, ["FZ"], "market", target_dir)
        == output
    )
    raw.write_bytes(b"changed evidence")
    with pytest.raises(ValueError, match="stale raw core keys"):
        national_keys.allocate_area_keys(tmp_path, 2021, ["FZ"], "market", target_dir)


def test_national_choice_report_targets_and_complete_epcis(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from common import areas

    config = load_jobs_config()
    monkeypatch.setattr(national_keys, "load_jobs_config", lambda _: config)
    monkeypatch.setattr(areas, "metropolitan_departments", lambda: ["01", "02"])
    monkeypatch.setattr(areas, "resolve_area", lambda name, _: name)
    monkeypatch.setattr(areas, "area_root", lambda name, root: root / name)
    monkeypatch.setattr(
        national_keys,
        "_public_config",
        lambda *_: SimpleNamespace(groups=list(config.public_sites.amenity)),
    )
    pilot_choice = tmp_path / config.report.output_directory / config.market.choice_file
    pilot_choice.parent.mkdir(parents=True)
    pilot_choice.write_text(
        json.dumps({"chosen_methods": {g: "individuals" for g in config.job_groups}})
    )
    pilot_bytes = pilot_choice.read_bytes()
    choice = tmp_path / config.report.national_directory / config.market.choice_file
    rows = []
    for i in range(6):
        commune, epci = f"{1 + i % 2:02d}{i:03d}", f"E{i // 2}"
        for group in config.job_groups:
            rows.extend(
                (commune, epci, group, method, float(10 + i))
                for method in (
                    "_observed",
                    "individuals",
                    "all premises",
                    "all_footprint",
                    "_coded_all",
                    "market",
                    "ff_group",
                    "osm",
                    "osm_ff",
                )
            )
        rows.append((commune, epci, "FZ", "_feature_fz", float(i + 1)))
        rows.extend(
            (commune, epci, "AZ", f"_feature_{kind}", float(i + 1))
            for kind in national_keys._LAND_KINDS
        )
    schema = ["commune", "epci", "sector", "method", "weight"]
    for year in config.premises.vintages:
        for department in ("01", "02"):
            area = tmp_path / f"d{department}"
            path = (
                area
                / config.report.output_directory
                / config.report.national_inputs_pattern.format(year=year)
            )
            path.parent.mkdir(parents=True, exist_ok=True)
            pq.write_table(
                pa.Table.from_pylist(
                    [
                        dict(zip(schema, row, strict=True))
                        for row in rows
                        if row[0].startswith(department)
                    ]
                ),
                path,
            )
            path.with_suffix(".json").write_text(
                json.dumps(
                    {
                        "version": 1,
                        "inputs": {},
                        "output": national_keys._signatures([path], area),
                    }
                )
            )
        directory = tmp_path / config.report.national_directory
        directory.mkdir(parents=True, exist_ok=True)
        with duckdb.connect() as con:
            con.register(
                "observed",
                pa.Table.from_pylist(
                    [
                        {
                            "commune": r[0],
                            "epci": r[1],
                            "sector": r[2],
                            "classification": "group",
                            "jobs": r[4],
                        }
                        for r in rows
                        if r[3] == "_observed"
                    ]
                ),
            )
            national_keys._write_table(
                con,
                "observed",
                directory / config.report.commune_pattern.format(year=year),
            )
            con.execute("""
                CREATE TABLE totals AS SELECT epci,sector,classification,
                    sum(jobs) jobs FROM observed GROUP BY ALL
            """)
            national_keys._write_table(
                con,
                "totals",
                directory / config.report.epci_pattern.format(year=year),
            )
    original_replace = national_keys.replace_with_retry

    def publish(source, target):
        if target == choice:
            assert (tmp_path / config.report.national_choice_report).is_file()
        original_replace(source, target)

    monkeypatch.setattr(national_keys, "replace_with_retry", publish)
    national_keys.build_raw_choice(tmp_path)
    assert pilot_choice.read_bytes() == pilot_bytes
    payload = json.loads(choice.read_text())
    assert set(payload["chosen_methods"]) == set(config.job_groups)
    assert set(
        payload["fitted_coefficients"]["2021"]["construction_fitted"]["heldout"]
    ) == {"E0", "E1", "E2"}
    targets = national_keys.write_raw_targets(tmp_path)
    with duckdb.connect() as con:
        assert con.execute(
            "SELECT count(*) FROM read_parquet(?)", [str(targets[0])]
        ).fetchone()[0] == 6 * len(config.job_groups)
    candidates = (
        tmp_path
        / config.report.national_directory
        / config.report.national_candidates_pattern.format(year=2021)
    )
    original_candidates = pq.read_table(candidates)
    selected_rows = original_candidates.to_pylist()
    selected_rows = [
        r
        for r in selected_rows
        if not (
            r["commune"] == "01000"
            and r["method"] == payload["chosen_methods"][r["sector"]]
        )
    ]
    pq.write_table(pa.Table.from_pylist(selected_rows), candidates)
    payload["candidate_sha256"][str(candidates.relative_to(tmp_path))] = hashlib.sha256(
        candidates.read_bytes()
    ).hexdigest()
    choice.write_text(json.dumps(payload))
    with pytest.raises(ValueError, match="commune coverage"):
        national_keys.write_raw_targets(tmp_path)
    candidates.write_bytes(b"changed")
    with pytest.raises(ValueError, match="candidate predictions changed"):
        national_keys.write_raw_targets(tmp_path)
    area = tmp_path / "d01"
    raw = (
        area
        / config.report.output_directory
        / config.report.national_inputs_pattern.format(year=2021)
    )
    changed_rows = pq.read_table(raw).to_pylist()
    next(r for r in changed_rows if r["method"] == "_observed")["weight"] += 1
    pq.write_table(pa.Table.from_pylist(changed_rows), raw)
    raw.with_suffix(".json").write_text(
        json.dumps(
            {
                "version": 1,
                "inputs": {},
                "output": national_keys._signatures([raw], area),
            }
        )
    )
    with pytest.raises(ValueError, match="observations differ from controls"):
        national_keys.build_raw_choice(tmp_path)
