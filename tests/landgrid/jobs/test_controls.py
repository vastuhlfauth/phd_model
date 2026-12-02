from __future__ import annotations

import duckdb
import pytest
from landgrid.jobs.controls import (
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
