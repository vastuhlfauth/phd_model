from __future__ import annotations

import io
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

import duckdb
import pytest
from landgrid.jobs.controls import (
    _read_epci_members,
    _read_passage,
    aggregate_epci,
    map_commune_codes,
    na38_to_group,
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


def _workbook_archive(
    path: Path, sheet: str, rows: list[list[str]]
) -> None:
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
        worksheet_rows.append(
            f'<row r="{row_number}">{"".join(cells)}</row>'
        )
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
    tmp_path: Path, year: int,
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
