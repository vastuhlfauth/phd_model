import hashlib
import json
import shutil

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from landgrid.jobs import national_choice
from landgrid.jobs.agriculture import _allocation_config
from landgrid.jobs.allocate import _public_config
from landgrid.jobs.controls import load_jobs_config
from landgrid.jobs.national_choice import (
    _dedupe_control_tables,
    aggregate_core_scores,
    build_national_allocation_targets,
)


def test_aggregate_core_scores_counts_each_commune_once():
    area_parts = [
        {
            "department": "01",
            "year": 2021,
            "parts": [
                {
                    "commune": "01001",
                    "group": "BE",
                    "method": "premises",
                    "absolute_error": 10.0,
                    "jobs": 100.0,
                }
            ],
        },
        {
            "department": "02",
            "year": 2021,
            "parts": [
                {
                    "commune": "02001",
                    "group": "BE",
                    "method": "premises",
                    "absolute_error": 20.0,
                    "jobs": 300.0,
                }
            ],
        },
    ]

    scores = aggregate_core_scores(area_parts)

    assert scores == {2021: {"BE": {"premises": 0.0375}}}


def test_aggregate_core_scores_rejects_duplicate_commune_parts():
    item = {
        "department": "01",
        "year": 2021,
        "parts": [
            {
                "commune": "01001",
                "group": "BE",
                "method": "premises",
                "absolute_error": 10.0,
                "jobs": 100.0,
            },
            {
                "commune": "01001",
                "group": "BE",
                "method": "premises",
                "absolute_error": 10.0,
                "jobs": 100.0,
            },
        ],
    }

    with pytest.raises(ValueError, match="duplicate core commune"):
        aggregate_core_scores([item])


def test_aggregate_core_scores_rejects_parts_owned_by_another_department():
    item = {
        "department": "01",
        "year": 2021,
        "parts": [
            {
                "commune": "02001",
                "group": "BE",
                "method": "premises",
                "absolute_error": 10.0,
                "jobs": 100.0,
            }
        ],
    }

    with pytest.raises(ValueError, match="not owned by"):
        aggregate_core_scores([item])


def test_dedupe_controls_preserves_epci_totals_once():
    import duckdb

    connection = duckdb.connect()
    try:
        connection.execute("""
            CREATE TABLE area_commune_controls AS
            SELECT * FROM (VALUES
                ('01001', 'E1', 'group', 'BE', 30.0),
                ('01002', 'E1', 'group', 'BE', 70.0),
                ('01001', 'E1', 'group', 'BE', 30.0),
                ('01002', 'E1', 'group', 'BE', 70.0)
            ) AS c(commune, epci, classification, sector, jobs)
        """)
        connection.execute("""
            CREATE TABLE area_epci_controls AS
            SELECT * FROM (VALUES
                ('E1', 'group', 'BE', 100.0),
                ('E1', 'group', 'BE', 100.0)
            ) AS c(epci, classification, sector, jobs)
        """)

        _dedupe_control_tables(connection, 1e-9)

        assert connection.sql(
            "SELECT count(*) FROM national_commune_controls"
        ).fetchone()[0] == 2
        assert connection.sql(
            "SELECT sum(jobs) FROM national_commune_controls"
        ).fetchone()[0] == 100
        assert connection.sql(
            "SELECT count(*) FROM national_epci_controls"
        ).fetchone()[0] == 1
    finally:
        connection.close()


def test_dedupe_controls_fails_on_disagreeing_area_copies():
    import duckdb

    connection = duckdb.connect()
    try:
        connection.execute("""
            CREATE TABLE area_commune_controls AS
            SELECT * FROM (VALUES
                ('01001', 'E1', 'group', 'BE', 30.0),
                ('01001', 'E1', 'group', 'BE', 31.0)
            ) AS c(commune, epci, classification, sector, jobs)
        """)
        connection.execute("""
            CREATE TABLE area_epci_controls AS
            SELECT * FROM (VALUES ('E1', 'group', 'BE', 30.0))
            AS c(epci, classification, sector, jobs)
        """)

        with pytest.raises(ValueError, match="disagree"):
            _dedupe_control_tables(connection, 1e-9)
    finally:
        connection.close()


def test_national_targets_apply_each_selected_key_once_per_core_commune(
    tmp_path, monkeypatch
):
    root = tmp_path
    config_dir = root / "config"
    config_dir.mkdir()
    for name in ("jobs.yaml", "jobs_public.yaml", "jobs_agriculture.yaml"):
        shutil.copyfile("config/" + name, config_dir / name)
    config = load_jobs_config(config_dir / "jobs.yaml")
    public = _public_config(root, config)
    agriculture = _allocation_config(root)
    area = root / "data" / "areas" / "d01"
    output_dir = area / config.report.output_directory
    output_dir.mkdir(parents=True)
    categories = {
        "market": (config.market.groups, "market", config.market.scores_pattern),
        "public": (public.groups, "osm", public.scores_pattern),
        "agriculture": (["AZ"], "equal_land", agriculture.scores_pattern),
    }
    selected = {}
    score_files = {}
    for groups, method, _ in categories.values():
        selected.update(dict.fromkeys(groups, method))
    for year in sorted(config.premises.vintages):
        for category, (groups, method, pattern) in categories.items():
            path = output_dir / pattern.format(year=year)
            path.write_text(json.dumps({
                "_national_core_parts": [
                    {
                        "commune": "01001",
                        "epci": "E1",
                        "group": group,
                        "method": method,
                        "absolute_error": 0.0,
                        "jobs": 10.0,
                        "predicted_jobs": 10.0,
                    }
                    for group in groups
                ]
            }), encoding="utf-8")
            relative = str(path.relative_to(area))
            score_files.setdefault(category, {})[relative] = hashlib.sha256(
                path.read_bytes()
            ).hexdigest()

        control_dir = root / config.report.national_directory
        control_dir.mkdir(parents=True, exist_ok=True)
        pq.write_table(pa.table({
            "commune": ["01001"] * len(config.job_groups),
            "epci": ["E1"] * len(config.job_groups),
            "classification": ["group"] * len(config.job_groups),
            "sector": list(config.job_groups),
            "jobs": [10.0] * len(config.job_groups),
        }), control_dir / config.report.commune_pattern.format(year=year))
        pq.write_table(pa.table({
            "epci": ["E1"] * len(config.job_groups),
            "classification": ["group"] * len(config.job_groups),
            "sector": list(config.job_groups),
            "jobs": [10.0] * len(config.job_groups),
        }), control_dir / config.report.epci_pattern.format(year=year))

    choice_path = root / config.report.national_directory / config.market.choice_file
    choice_path.parent.mkdir(parents=True, exist_ok=True)
    choice_path.write_text(json.dumps({
        "chosen_methods": selected,
        "area_score_files": {"d01": score_files},
    }), encoding="utf-8")
    monkeypatch.setattr(national_choice, "metropolitan_departments", lambda: ["01"])

    outputs = build_national_allocation_targets(root)

    assert len(outputs) == 2
    for path in outputs:
        connection = duckdb.connect()
        try:
            rows = connection.execute(
                f"SELECT commune, sector, jobs FROM read_parquet('{path.as_posix()}') "
                "ORDER BY sector"
            ).fetchall()
            assert rows == [
                ("01001", group, 10.0) for group in sorted(config.job_groups)
            ]
        finally:
            connection.close()
