"""Synthetic acceptance tests for sections 7.5 and 7.6."""

from pathlib import Path

import duckdb
import pytest
from landgrid.destinations import (
    _report_state,
    build_tables,
    load_config,
    run_checkpointed_build,
    run_social_build,
)

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def inputs(tmp_path: Path) -> tuple[duckdb.DuckDBPyConnection, dict[str, Path]]:
    con = duckdb.connect()
    con.execute("LOAD spatial")
    con.execute(
        "CREATE TABLE department_boundary AS SELECT "
        "ST_GeomFromText('POLYGON ((0 0, 200 0, 200 200, 0 200, 0 0))') geom"
    )
    config = load_config(ROOT / "config" / "destinations.yaml")
    paths = {}
    queries = {
        "jobs_200": "SELECT * FROM (VALUES (0, 0.5), (1, 1.0), (2, 1.5),"
        " (5, 0.0), (10, 0.0)) t(cell_id, jobs)",
        "jobs_1000": "SELECT * FROM (VALUES (0, 1.0), (1, 0.5), (2, 1.5))"
        " t(cell_id, jobs)",
        "origins_200": "SELECT * FROM (VALUES (0, 49.0), (1, 50.0),"
        " (2, 20.0), (2, 31.0), (5, 1.0), (10, 1.0)) t(cell_id, ind)",
        "origins_1000": "SELECT * FROM (VALUES (0, 200.0), (1, 201.0),"
        " (2, 199.0)) t(cell_id, individuals)",
    }
    for resolution in (200, 1000):
        for kind, column, names in (
            ("services", "group", config.service_groups),
            ("nature", "class", config.nature_classes),
        ):
            con.execute(
                f"CREATE TABLE fixture_{kind}_{resolution} "
                f"(year INTEGER, scenario VARCHAR, cell_id BIGINT, "
                f'"{column}" VARCHAR, '
                f"{'count' if kind == 'services' else 'access_points'} BIGINT)"
            )
            con.executemany(
                f"INSERT INTO fixture_{kind}_{resolution} "
                "VALUES (2021, 'baseline', 0, ?, 1)",
                [(name,) for name in names],
            )
            queries[f"{kind}_{resolution}"] = (
                f"SELECT * FROM fixture_{kind}_{resolution}"
            )
    for name, query in queries.items():
        path = tmp_path / f"{name}.parquet"
        con.execute(f"COPY ({query}) TO ? (FORMAT PARQUET)", [str(path)])
        paths[name] = path
    return con, paths


def test_bits_thresholds_population_and_centres(inputs):
    con, paths = inputs
    config = load_config(ROOT / "config" / "destinations.yaml")
    build_tables(con, 2021, config, paths)
    bits = config.bit_names()
    assert bits == ["jobs", *config.service_groups, *config.nature_classes, "social"]
    assert len(bits) == 23
    rows = {
        (res, cell): (flags, inside)
        for res, cell, flags, inside in con.execute(
            "SELECT res, cell_id, flags, inside_core FROM destination_cells"
        ).fetchall()
    }
    assert rows[200, 0] == (sum(1 << bit for bit in range(1, 22)), True)
    assert rows[200, 1] == (1, False)
    assert rows[200, 2] == (1 | (1 << 22), False)
    assert rows[1000, 0][0] == sum(1 << bit for bit in range(22))
    assert rows[1000, 1][0] == 1 << 22
    assert rows[1000, 2][0] == 1
    assert (
        con.execute("SELECT population FROM social_200 WHERE cell_id = 2").fetchone()[0]
        == 51
    )
    assert con.execute("SELECT count(*) FROM social_200").fetchone()[0] == 5


def test_social_build_needs_only_origins_and_matches_destination_tables(
    inputs, tmp_path
):
    con, paths = inputs
    config = load_config(ROOT / "config" / "destinations.yaml")
    social_paths = {res: tmp_path / f"social_{res}.parquet" for res in (200, 1000)}
    origins = {key: value for key, value in paths.items() if key.startswith("origins")}
    run_social_build(con, 2021, config, origins, social_paths)
    build_tables(con, 2021, config, paths)
    for res, output in social_paths.items():
        assert con.execute(
            f"SELECT * FROM social_{res} EXCEPT ALL SELECT * FROM read_parquet(?)",
            [str(output)],
        ).fetchall() == []
        assert con.execute(
            f"SELECT * FROM read_parquet(?) EXCEPT ALL SELECT * FROM social_{res}",
            [str(output)],
        ).fetchall() == []


def test_broken_nesting_fails(inputs, tmp_path: Path):
    con, paths = inputs
    con.execute(
        'UPDATE fixture_services_1000 SET count = 2 WHERE "group" = ?',
        [load_config(ROOT / "config" / "destinations.yaml").service_groups[0]],
    )
    con.execute(
        "COPY fixture_services_1000 TO ? (FORMAT PARQUET)",
        [str(paths["services_1000"])],
    )
    with pytest.raises(ValueError, match="nesting"):
        build_tables(
            con, 2021, load_config(ROOT / "config" / "destinations.yaml"), paths
        )


def test_incompatible_grid_ids_fail(inputs):
    con, paths = inputs
    con.execute(
        "COPY (SELECT 123456 cell_id, 200.0 individuals) TO ? (FORMAT PARQUET)",
        [str(paths["origins_1000"])],
    )
    with pytest.raises(ValueError, match="origins grid nesting"):
        build_tables(
            con, 2021, load_config(ROOT / "config" / "destinations.yaml"), paths
        )


def test_fractional_service_count_fails(inputs):
    con, paths = inputs
    con.execute(
        'COPY (SELECT year, scenario, cell_id, "group", count::DOUBLE / 2 AS count '
        "FROM fixture_services_200) TO ? (FORMAT PARQUET)",
        [str(paths["services_200"])],
    )
    with pytest.raises(ValueError, match="invalid cell ids or counts"):
        build_tables(
            con, 2021, load_config(ROOT / "config" / "destinations.yaml"), paths
        )


def test_input_change_invalidates_checkpoint(inputs, tmp_path: Path):
    con, paths = inputs
    config_path = ROOT / "config" / "destinations.yaml"
    config = load_config(config_path)
    output = tmp_path / "output.parquet"
    marker = tmp_path / "checkpoint.json"
    assert not run_checkpointed_build(
        con, 2021, config, config_path, paths, output, marker
    )
    assert run_checkpointed_build(con, 2021, config, config_path, paths, output, marker)
    con.execute(
        "COPY (SELECT 0 cell_id, 2.0 jobs UNION ALL "
        "SELECT 1, 1.0 UNION ALL SELECT 2, 1.5 UNION ALL "
        "SELECT 5, 0.0 UNION ALL SELECT 10, 0.0) "
        "TO ? (FORMAT PARQUET)",
        [str(paths["jobs_200"])],
    )
    assert not run_checkpointed_build(
        con, 2021, config, config_path, paths, output, marker
    )
    assert (
        con.execute(
            "SELECT flags & 1 FROM read_parquet(?) WHERE res = 200 AND cell_id = 0",
            [str(output)],
        ).fetchone()[0]
        == 1
    )


def test_report_uses_all_residents_and_jobs(inputs, tmp_path: Path):
    con, paths = inputs
    config_path = ROOT / "config" / "destinations.yaml"
    config = load_config(config_path)
    output = tmp_path / "output.parquet"
    socials = {res: tmp_path / f"social_{res}.parquet" for res in (200, 1000)}
    run_checkpointed_build(
        con,
        2021,
        config,
        config_path,
        paths,
        output,
        tmp_path / "marker.json",
        social_paths=socials,
    )
    rows = _report_state(con, config, 2021, paths, output, socials)
    halo = next(
        row for row in rows if row["res"] == 200 and row["area"] == "Halo (inclusive)"
    )
    assert halo["jobs"] == pytest.approx((3, 2, 2.5 / 3))
    assert halo["social"] == pytest.approx((5, 1, 51 / 152))
    inside = next(row for row in rows if row["res"] == 200 and row["area"] == "Core")
    assert inside["jobs"] == pytest.approx((1, 0, 0))
