from __future__ import annotations

import io
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import yaml
from landgrid.jobs.controls import (
    _all_null_identity_communes,
    _noise,
    _read_epci_members,
    _read_passage,
    _resolve_control_geography,
    _scope_observations,
    aggregate_epci,
    build_controls,
    load_jobs_config,
    map_commune_codes,
    na38_to_group,
    register_control_views,
)


def test_merged_commune_maps_to_successor() -> None:
    assert map_commune_codes(["33409"], {"33409": "33008"}) == {"33409": "33008"}


def test_na38_maps_to_approved_twelve_groups() -> None:
    mapping = {
        "AZ": "AZ",
        "BE": "BE",
        "BZ": "BE",
        "FZ": "FZ",
        "GU": "GU",
        "OQ": "OQ",
    }
    assert na38_to_group("BZ", mapping) == "BE"
    with pytest.raises(ValueError, match="unknown NA38 code"):
        na38_to_group("ZZ", mapping)


def test_epci_aggregate_keeps_member_outside_department() -> None:
    connection = duckdb.connect()
    connection.execute("""
        CREATE TABLE commune_jobs (
            commune VARCHAR,
            epci VARCHAR,
            jobs DOUBLE
        )
    """)
    connection.execute("""
        INSERT INTO commune_jobs VALUES
            ('33001', 'EPCI-A', 40),
            ('24001', 'EPCI-A', 60)
    """)

    result = aggregate_epci(connection, "commune_jobs")

    assert result == [("EPCI-A", 100.0)]


def test_control_mappings_load_in_bulk() -> None:
    from landgrid.jobs.controls import _register_config

    con = duckdb.connect()

    class BulkOnly:
        def __getattr__(self, name: str):
            return getattr(con, name)

        def executemany(self, *_args, **_kwargs):
            pytest.fail("control mappings must not use row-by-row insertion")

    _register_config(
        BulkOnly(), load_jobs_config(), {"old": "new"}, {"new": "epci"}
    )
    assert con.sql("SELECT * FROM passage").fetchall() == [("old", "new")]
    assert con.sql("SELECT * FROM members").fetchall() == [("new", "epci")]


def test_register_control_views_scopes_national_controls_to_area(
    tmp_path: Path,
) -> None:
    area_commune = tmp_path / "area_commune.parquet"
    area_epci = tmp_path / "area_epci.parquet"
    national_commune = tmp_path / "national_commune.parquet"
    national_epci = tmp_path / "national_epci.parquet"
    national_targets = tmp_path / "national_targets.parquet"
    pq.write_table(pa.table({
        "commune": ["01001"],
        "epci": ["E1"],
        "classification": ["group"],
        "sector": ["BE"],
        "jobs": [100.0],
    }), area_commune)
    pq.write_table(pa.table({
        "epci": ["E1"],
        "classification": ["group"],
        "sector": ["BE"],
        "jobs": [100.0],
    }), area_epci)
    pq.write_table(pa.table({
        "commune": ["01001", "01002", "02001"],
        "epci": ["E1", "E1", "E2"],
        "classification": ["group"] * 3,
        "sector": ["BE"] * 3,
        "jobs": [60.0, 40.0, 80.0],
    }), national_commune)
    pq.write_table(pa.table({
        "epci": ["E1", "E2"],
        "classification": ["group", "group"],
        "sector": ["BE", "BE"],
        "jobs": [100.0, 80.0],
    }), national_epci)
    pq.write_table(pa.table({
        "commune": ["01001", "02001"],
        "epci": ["E1", "E2"],
        "sector": ["BE", "BE"],
        "method": ["market", "market"],
        "jobs": [60.0, 80.0],
    }), national_targets)
    connection = duckdb.connect()
    try:
        register_control_views(
            connection,
            area_commune,
            area_epci,
            national_commune_path=national_commune,
            national_epci_path=national_epci,
            national_targets_path=national_targets,
            core_department="01",
        )
        assert connection.sql(
            "SELECT commune, jobs FROM commune_controls ORDER BY commune"
        ).fetchall() == [("01001", 60.0)]
        assert connection.sql(
            "SELECT commune FROM area_national_commune_controls ORDER BY commune"
        ).fetchall() == [("01001",), ("01002",)]
        assert connection.sql(
            "SELECT commune FROM local_allocation_targets"
        ).fetchall() == [("01001",)]
        assert connection.sql("SELECT * FROM controls").fetchall() == [
            ("E1", "BE", 100.0)
        ]
    finally:
        connection.close()


def _workbook_archive(path: Path, sheet: str, rows: list[list[str]]) -> None:
    """Create a small COG-shaped workbook with its machine header on row 6."""
    worksheet_rows = []
    for row_number, values in enumerate(rows, start=1):
        cells = []
        for index, value in enumerate(values, start=1):
            column = ""
            while index:
                index, remainder = divmod(index - 1, 26)
                column = chr(65 + remainder) + column
            cells.append(
                f'<c r="{column}{row_number}" t="inlineStr">'
                f"<is><t>{escape(value)}</t></is></c>"
            )
        worksheet_rows.append(f'<row r="{row_number}">{"".join(cells)}</row>')
    workbook = io.BytesIO()
    with zipfile.ZipFile(workbook, "w") as archive:
        archive.writestr(
            "[Content_Types].xml",
            '<Types xmlns="http://schemas.openxmlformats.org/package/'
            '2006/content-types"><Override PartName="/xl/workbook.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.'
            'spreadsheetml.sheet.main+xml"/><Override '
            'PartName="/xl/worksheets/sheet1.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.'
            'spreadsheetml.worksheet+xml"/></Types>',
        )
        archive.writestr(
            "xl/workbook.xml",
            '<workbook xmlns="http://schemas.openxmlformats.org/'
            'spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/'
            'officeDocument/2006/relationships"><sheets>'
            f'<sheet name="{sheet}" sheetId="1" r:id="rId1"/>'
            "</sheets></workbook>",
        )
        archive.writestr(
            "xl/_rels/workbook.xml.rels",
            '<Relationships xmlns="http://schemas.openxmlformats.org/'
            'package/2006/relationships"><Relationship Id="rId1" '
            'Type="http://schemas.openxmlformats.org/officeDocument/'
            '2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
            "</Relationships>",
        )
        archive.writestr(
            "xl/worksheets/sheet1.xml",
            '<worksheet xmlns="http://schemas.openxmlformats.org/'
            'spreadsheetml/2006/main"><sheetData>'
            + "".join(worksheet_rows)
            + "</sheetData></worksheet>",
        )
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("cog.xlsx", workbook.getvalue())


def test_section_7_2_epci_workbook_keeps_first_and_outside_member(
    tmp_path: Path,
) -> None:
    path = tmp_path / "epci.zip"
    _workbook_archive(
        path,
        "Composition_communale",
        [["COG title"]] * 5
        + [
            ["CODGEO", "LIBGEO", "EPCI", "LIBEPCI", "DEP", "REG"],
            ["33001", "Pilot", "EPCI-A", "Shared", "33", "75"],
            ["24001", "Outside", "EPCI-A", "Shared", "24", "75"],
            ["01001", "Other", "EPCI-B", "Other", "01", "84"],
        ],
    )

    assert _read_epci_members(path, "33") == {
        "33001": "EPCI-A",
        "24001": "EPCI-A",
    }


@pytest.mark.parametrize("year", [2021, 2023])
def test_section_7_2_passage_workbook_uses_headers_and_communes(
    tmp_path: Path,
    year: int,
) -> None:
    path = tmp_path / "passage.zip"
    _workbook_archive(
        path,
        "COM",
        [["COG title"]] * 5
        + [
            ["NIVGEO", f"CODGEO_{year}", "LIBGEO", "CODGEO_2026"],
            ["COM", "33409", "Former", "33008"],
            ["COM", "01001", "Unchanged", "01001"],
            ["ARM", "13201", "Arrondissement", "13201"],
        ],
    )

    assert _read_passage(path, year) == {
        "33409": "33008",
        "01001": "01001",
    }


def test_control_geography_unites_same_epci_splits_and_maps_current_codes() -> None:
    resolved = _resolve_control_geography(
        [
            ("15141", "15031"),
            ("15141", "15035"),
            ("15141", "15047"),
            ("15141", "15141"),
            ("15141", "15171"),
            ("01001", "01001"),
        ],
        {
            "15031": "E1", "15035": "E1", "15047": "E1",
            "15141": "E1", "15171": "E1", "01001": "E2",
        },
        {"E1", "E2"},
    )

    assert resolved.source_to_control["15141"] == "15141"
    assert {
        resolved.member_to_control[member]
        for member in ("15031", "15035", "15047", "15141", "15171")
    } == {"15141"}
    assert {
        resolved.source_to_control[member]
        for member in ("15031", "15035", "15047", "15171")
    } == {"15141"}
    assert resolved.control_epcis["15141"] == "E1"
    assert resolved.member_to_control["01001"] == "01001"
    assert "pre_split_union" in {item["rule"] for item in resolved.rules}
    assert "current_cog_2026_identity" in {
        item["rule"] for item in resolved.rules
    }


def test_control_geography_marks_cross_epci_splits_for_key_weighting() -> None:
    resolved = _resolve_control_geography(
        [("60054", "60054"), ("60054", "60694")],
        {"60054": "E1", "60694": "E2"},
        {"E1", "E2"},
    )
    assert resolved.source_to_control["60054"] == "60054"
    rules = {item["rule"] for item in resolved.rules}
    assert "key_weighted_epci_split" in rules
    assert resolved.source_to_control["60694"] == "60694"


def test_passage_uses_same_epci_control_unit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "landgrid.jobs.controls._read_workbook",
        lambda *_: [("15141", "15141"), ("15141", "15031")],
    )
    assert _read_passage(
        Path("unused"), 2022, selected_communes={"15141", "15031"},
        epci_by_commune={"15141": "E1", "15031": "E1"},
    ) == {"15141": "15141", "15031": "15141"}

def _controls_fixture(root: Path) -> None:
    """Create both census formats; section 7.2 includes a full shared EPCI."""
    config_dir = root / "config"
    config_dir.mkdir()
    config = yaml.safe_load(Path("config/jobs.yaml").read_text(encoding="utf-8"))
    config["reference_na5_department_totals"] = {2021: 20.0, 2023: 20.0}
    (config_dir / "jobs.yaml").write_text(yaml.safe_dump(config), encoding="utf-8")
    (config_dir / "pilot.yaml").write_text(
        Path("config/pilot.yaml").read_text(encoding="utf-8"), encoding="utf-8"
    )
    source_dir = root / "data" / "raw" / "synthetic"
    source_dir.mkdir(parents=True)
    _workbook_archive(
        source_dir / "epci.zip",
        "Composition_communale",
        [["Title"]] * 5
        + [
            ["CODGEO", "LIBGEO", "EPCI", "LIBEPCI", "DEP", "REG"],
            ["33008", "Merged", "A", "Shared", "33", "75"],
            ["33002", "Zero jobs", "A", "Shared", "33", "75"],
            ["33010", "Former commune", "A", "Shared", "33", "75"],
            ["33011", "Successor", "A", "Shared", "33", "75"],
            ["33012", "Recent creation", "A", "Shared", "33", "75"],
            ["24001", "Outside", "A", "Shared", "24", "75"],
            ["01001", "Other", "B", "Other", "01", "84"],
        ],
    )
    _workbook_archive(
        source_dir / "passage.zip",
        "COM",
        [["Title"]] * 5
        + [
            ["NIVGEO", "CODGEO_2021", "CODGEO_2023", "CODGEO_2026"],
            ["COM", "33409", "33409", "33008"],
            ["COM", "33008", "33008", "33008"],
            ["COM", "33002", "33002", "33002"],
            ["COM", "33010", "33010", "33010"],
            ["COM", "33010", "33011", "33011"],
            ["COM", "", "33011", "33011"],
            ["COM", "24001", "24001", "24001"],
            ["COM", "01001", "01001", "01001"],
        ],
    )
    # All other NA38 observations are explicitly zero, not missing data.
    values = {
        "33409": {"CA": 10.0, "JA": 5.0, "MA": 2.0},
        "33008": {"QB": 3.00445},
        "33002": {},
        "33010": {},
        "33011": {},
        "33012": {},
        "24001": {"BZ": 4.0},
        "01001": {"AZ": 100000.0},
    }
    codes = {
        code: group
        for group, members in config["job_groups"].items()
        for code in members
    }
    observed_na38 = (
        "AZ",
        "BZ",
        "CA",
        "CB",
        "CC",
        "CD",
        "CE",
        "CF",
        "CG",
        "CH",
        "CI",
        "CJ",
        "CK",
        "CL",
        "CM",
        "DZ",
        "EZ",
        "FZ",
        "GZ",
        "HZ",
        "IZ",
        "JA",
        "JB",
        "JC",
        "KZ",
        "LZ",
        "MA",
        "MB",
        "MC",
        "NZ",
        "OZ",
        "PZ",
        "QA",
        "QB",
        "RZ",
        "SZ",
        "TZ",
        "UZ",
    )
    sources = [
        ("cog-epci-2026", "epci.zip"),
        ("cog-passage-annuelle-2026", "passage.zip"),
    ]
    for year in (2021, 2023):
        for classification in ("na38", "na5"):
            records = []
            for commune, observations in values.items():
                if year == 2021 and commune == "33011":
                    continue
                totals = (
                    {code: observations.get(code, 0.0) for code in observed_na38}
                    if classification == "na38"
                    else {
                        na5: sum(
                            value
                            for code, value in observations.items()
                            if codes[code] in groups
                        )
                        for na5, groups in config["na5"].items()
                    }
                )
                for sector, jobs in totals.items():
                    if year == 2021:
                        for sex in ("1", "2"):
                            for status in ("1", "2"):
                                records.append(
                                    {
                                        "NIVGEO": "COM",
                                        "CODGEO": commune,
                                        classification.upper(): sector,
                                        "SEXE": sex,
                                        (
                                            "STATR"
                                            if classification == "na38"
                                            else "CS3_29"
                                        ): status,
                                        "NB": jobs / 4,
                                    }
                                )
                    else:
                        records.append(
                            {
                                "GEO_OBJECT": "COM",
                                "GEO": commune,
                                "TIME_PERIOD": f"{year}-01-01",
                                "FREQ": "A",
                                "RP_MEASURE": "NBEMP",
                                "SEX": "_T",
                                "EMPSTA_ENQ": "1",
                                "EMP_ACTIVITY": sector,
                                (
                                    "EMPFORM" if classification == "na38" else "PCS"
                                ): "_T",
                                "OBS_VALUE": jobs,
                            }
                        )
            if year == 2021:
                import csv

                text = io.StringIO()
                writer = csv.DictWriter(
                    text, fieldnames=list(records[0]), delimiter=";"
                )
                writer.writeheader()
                writer.writerows(records)
                member = config["census"][year][f"{classification}_member"]
                filename = f"{year}_{classification}.zip"
                with zipfile.ZipFile(source_dir / filename, "w") as archive:
                    archive.writestr(member, text.getvalue().encode("cp1252"))
            else:
                # These overlap the totals but must never be added to them.
                for dimension, value in (
                    ("GEO_OBJECT", "ARM"),
                    ("SEX", "1"),
                    ("EMPSTA_ENQ", "2"),
                    ("TIME_PERIOD", "2022-01-01"),
                    ("FREQ", "M"),
                ):
                    record = records[0].copy()
                    record.update({dimension: value, "OBS_VALUE": 999999.0})
                    records.append(record)
                filename = f"{year}_{classification}.parquet"
                pq.write_table(pa.Table.from_pylist(records), source_dir / filename)
            sources.append(
                (config["census"][year][f"{classification}_source"], filename)
            )
    (config_dir / "sources.yaml").write_text(
        yaml.safe_dump(
            {
                "sources": [
                    {
                        "id": source_id,
                        "source": "census",
                        "provider": "Synthetic",
                        "vintage": "synthetic",
                        "access": "manual",
                        "local_path": f"data/raw/synthetic/{filename}",
                    }
                    for source_id, filename in sources
                ]
            }
        ),
        encoding="utf-8",
    )


@pytest.mark.parametrize("year", [2021, 2023])
def test_section_7_2_controls_preserve_scoped_totals_and_zero_groups(
    tmp_path: Path,
    year: int,
) -> None:
    _controls_fixture(tmp_path)

    summary = build_controls(year, tmp_path)

    assert summary["totals"]["na38"] == pytest.approx(24.00445, rel=1e-9)
    assert summary["totals"]["groups"] == pytest.approx(24.00445, rel=1e-9)
    assert summary["totals"]["na5"] == pytest.approx(24.00445, rel=1e-9)
    assert summary["totals"]["consistent_within_tolerance"]
    assert summary["department_na5"]["matches_reference"]
    assert summary["outside_scope_commune_count"] == 1
    assert summary["unmapped_commune_count"] == 0
    assert {
        item["rule"] for item in summary["commune_mapping_rules"]
    } == {"pre_split_union", "current_cog_2026_identity"}
    assert summary["code_compatibility"]["same_na38_codes"]
    assert summary["code_compatibility"]["same_group_codes"]
    assert summary["epci_group_cells_below_50"] == 12
    with duckdb.connect() as connection:
        output = tmp_path / summary["outputs"][0]
        rows = connection.execute(
            "SELECT commune, sector, jobs FROM read_parquet(?) "
            "WHERE classification = 'group' ORDER BY commune, sector",
            [str(output)],
        ).fetchall()
        assert len(rows) == 60
        assert sum(value for commune, sector, value in rows) == pytest.approx(24.00445)
        assert all(jobs == 0 for commune, sector, jobs in rows if commune == "33002")
        assert next(
            jobs
            for commune, sector, jobs in rows
            if commune == "33008" and sector == "JZ-NZ"
        ) == pytest.approx(7.0)
        member_path = tmp_path / summary["outputs"][2]
        assert connection.execute(
            "SELECT commune, control_commune FROM read_parquet(?) "
            "WHERE commune IN ('33010', '33011') ORDER BY commune",
            [str(member_path)],
        ).fetchall() == [("33010", "33010"), ("33011", "33010")]
        epci_rows = connection.execute(
            "SELECT sector, jobs FROM read_parquet(?) WHERE classification = 'group'",
            [str(tmp_path / summary["outputs"][1])],
        ).fetchall()
        assert len(epci_rows) == 12
        for sector, jobs in epci_rows:
            assert jobs == pytest.approx(
                sum(value for _, group, value in rows if group == sector),
                rel=1e-9,
            )
    assert summary["noise_by_commune_jobs_size"]["under_50"]["commune_count"] == 5
    assert summary["noise_by_commune_jobs_size"]["under_50"]["below_5_share"] == (
        pytest.approx(58 / 60)
    )


def test_section_7_2_unknown_activity_is_an_error_not_lost_jobs(tmp_path: Path) -> None:
    _controls_fixture(tmp_path)
    path = tmp_path / "data" / "raw" / "synthetic" / "2023_na38.parquet"
    table = pq.read_table(path)
    records = table.to_pylist()
    records[0].update({"EMP_ACTIVITY": "ZZ"})
    pq.write_table(pa.Table.from_pylist(records), path)

    with pytest.raises(ValueError, match="unknown NA38"):
        build_controls(2023, tmp_path)


def test_section_7_2_null_pilot_observation_is_not_zero(tmp_path: Path) -> None:
    _controls_fixture(tmp_path)
    path = tmp_path / "data" / "raw" / "synthetic" / "2023_na38.parquet"
    records = pq.read_table(path).to_pylist()
    records[0].update({"OBS_VALUE": None})
    pq.write_table(pa.Table.from_pylist(records), path)

    with pytest.raises(ValueError, match="missing or invalid"):
        build_controls(2023, tmp_path)


def test_all_null_current_split_successor_is_excluded_from_controls() -> None:
    with duckdb.connect() as connection:
        connection.execute("""
            CREATE TABLE raw (
                commune VARCHAR,
                sector VARCHAR,
                jobs DOUBLE
            )
        """)
        connection.execute("""
            INSERT INTO raw VALUES
                ('60054', 'A', 12.0),
                ('60694', 'A', NULL),
                ('60694', 'B', NULL)
        """)
        connection.execute("""
            CREATE TABLE passage AS
            SELECT * FROM (VALUES
                ('60054', '60054'),
                ('60694', '60054')
            ) AS t(native, commune)
        """)
        connection.execute("""
            CREATE TABLE members AS
            SELECT * FROM (VALUES ('60054', 'EPCI')) AS t(commune, epci)
        """)

        empty = _all_null_identity_communes(connection, "raw", {"60694"})
        _scope_observations(connection, "raw", "scoped", empty)

        assert empty == {"60694"}
        assert connection.sql(
            "SELECT commune, epci, sector, jobs FROM scoped"
        ).fetchall() == [("60054", "EPCI", "A", 12.0)]
        connection.execute("""
            INSERT INTO raw VALUES
                ('60695', 'A', 3.0),
                ('60695', 'B', NULL)
        """)
        connection.execute(
            "INSERT INTO passage VALUES ('60695', '60054')"
        )
        assert _all_null_identity_communes(
            connection, "raw", {"60694", "60695"}
        ) == {"60694"}
        with pytest.raises(ValueError, match="missing or invalid"):
            _scope_observations(
                connection, "raw", "scoped_partial", {"60694"}
            )


def test_section_7_2_fractional_size_classes_have_no_gap() -> None:
    with duckdb.connect() as connection:
        connection.execute(
            "CREATE TABLE commune_groups AS SELECT * FROM "
            "(VALUES ('a', 49.5), ('b', 50.0), ('c', 0.0)) AS t(commune, jobs)"
        )
        noise = _noise(connection, load_jobs_config())

    assert noise["under_50"]["commune_count"] == 2
    assert noise["under_50"]["zero_share"] == pytest.approx(0.5)
    assert noise["under_50"]["below_5_share"] == pytest.approx(0.5)
    assert noise["50_to_499"]["commune_count"] == 1


def test_section_7_2_na5_sector_disagreement_is_reported(tmp_path: Path) -> None:
    _controls_fixture(tmp_path)
    path = tmp_path / "data" / "raw" / "synthetic" / "2023_na5.parquet"
    records = pq.read_table(path).to_pylist()
    # Keep the grand total unchanged but move one job to the wrong NA5 sector.
    records[0]["OBS_VALUE"] += 1
    records[1]["OBS_VALUE"] -= 1
    pq.write_table(pa.Table.from_pylist(records), path)

    summary = build_controls(2023, tmp_path)

    assert summary["totals"]["conserved"]
    assert summary["totals"]["na38"] == pytest.approx(summary["totals"]["na5"])
    assert not summary["totals"]["consistent_within_tolerance"]
    assert summary["na5_validation"]["commune"]["cells_outside_tolerance"] == 2
    assert summary["warnings"]


def test_section_7_2_checkpoint_skips_complete_but_not_changed_inputs(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    import landgrid.jobs.controls as controls

    _controls_fixture(tmp_path)
    first = build_controls(2023, tmp_path)
    assert "Read COG workbooks in" in caplog.text
    assert "Prepared census and code comparison in" in caplog.text
    assert "Scoped census observations in" in caplog.text
    assert "Aggregated and checked controls in" in caplog.text
    assert "Wrote control tables in" in caplog.text
    calls = []
    loader = controls._load_census

    def tracked_loader(*args, **kwargs):
        calls.append(True)
        return loader(*args, **kwargs)

    monkeypatch.setattr(controls, "_load_census", tracked_loader)
    assert build_controls(2023, tmp_path)["signature"] == first["signature"]
    assert not calls

    path = tmp_path / "data" / "raw" / "synthetic" / "2023_na38.parquet"
    records = pq.read_table(path).to_pylist()
    records[0]["OBS_VALUE"] += 1
    pq.write_table(pa.Table.from_pylist(records), path)

    rebuilt = build_controls(2023, tmp_path)

    assert calls
    assert rebuilt["signature"] != first["signature"]
    assert rebuilt["totals"]["na38"] == pytest.approx(25.00445)


def test_section_7_2_unrelated_splits_do_not_block_pilot_mapping(
    tmp_path: Path,
) -> None:
    path = tmp_path / "passage.zip"
    _workbook_archive(
        path,
        "COM",
        [["Title"]] * 5
        + [
            ["NIVGEO", "CODGEO_2021", "CODGEO_2026"],
            ["COM", "33409", "33008"],
            ["COM", "15141", "15101"],
            ["COM", "15141", "15102"],
        ],
    )

    assert _read_passage(path, 2021, selected_communes={"33008"}) == {
        "33409": "33008",
    }
    with pytest.raises(ValueError, match="ambiguous commune passage"):
        _read_passage(path, 2021, selected_communes={"15101"})
