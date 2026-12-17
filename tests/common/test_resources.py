import sys
from pathlib import Path

import pytest
from common import national
from common.duckdb_io import open_connection
from common.resources import load_resources, national_resources, resource_environment
from landgrid.origins.job import open_restricted_connection

ROOT = Path(__file__).resolve().parents[2]


def test_resource_defaults_and_worker_budget() -> None:
    config = load_resources(ROOT / "config" / "resources.yaml")
    assert config.runner.workers == 3
    assert config.runner.memory_gb == 6 and config.runner.threads == 3
    assert config.national.memory_gb == 12 and config.national.threads == 4
    config.validate_workers(5)
    with pytest.raises(ValueError, match="memory"):
        config.validate_workers(6)


def test_duckdb_connection_honors_environment(tmp_path: Path, monkeypatch) -> None:
    config = load_resources(ROOT / "config" / "resources.yaml")
    env = resource_environment(config.runner, tmp_path)
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    with open_connection() as con:
        threads, memory, temp = con.execute(
            "SELECT current_setting('threads'), current_setting('memory_limit'), "
            "current_setting('temp_directory')"
        ).fetchone()
    assert threads == 3
    assert memory == "5.5 GiB"
    assert Path(temp) == tmp_path


def test_origins_does_not_override_runner_spill_directory(
    tmp_path, monkeypatch
) -> None:
    config = load_resources(ROOT / "config" / "resources.yaml")
    for key, value in resource_environment(config.runner, tmp_path).items():
        monkeypatch.setenv(key, value)
    con, temporary = open_restricted_connection(tmp_path)
    try:
        actual = con.execute("SELECT current_setting('temp_directory')").fetchone()[0]
        assert Path(actual) == tmp_path
    finally:
        con.close()
        temporary.cleanup()


def test_incomplete_duckdb_environment_is_rejected(monkeypatch) -> None:
    monkeypatch.setenv("PHD_DUCKDB_THREADS", "3")
    monkeypatch.delenv("PHD_DUCKDB_MEMORY_GB", raising=False)
    monkeypatch.delenv("PHD_DUCKDB_TEMP_DIRECTORY", raising=False)
    with pytest.raises(ValueError, match="incomplete"):
        open_connection()


def test_runner_rejects_excess_workers_before_running(tmp_path: Path, capsys) -> None:
    config = tmp_path / "config"
    config.mkdir()
    (config / "resources.yaml").write_text(
        (ROOT / "config" / "resources.yaml").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    assert national.main([
        "run", "--repo-root", str(tmp_path), "--areas", "d75",
        "--stages", "origins", "--workers", "6",
    ]) == 2
    assert "memory" in capsys.readouterr().err.lower()


def test_runner_passes_limits_to_subprocess(tmp_path: Path) -> None:
    config = tmp_path / "config"
    config.mkdir()
    (config / "resources.yaml").write_text(
        (ROOT / "config" / "resources.yaml").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    log = tmp_path / "stage.log"
    command = [
        sys.executable, "-c",
        "import os; from common.duckdb_io import open_connection; "
        "c=open_connection(); print(c.execute("
        "\"select current_setting('threads'), current_setting('memory_limit'), "
        "current_setting('temp_directory')\").fetchone())",
    ]
    assert national._run_command(command, tmp_path, log) == 0
    assert "5.5 GiB" in log.read_text(encoding="utf-8")
    assert not list((tmp_path / "data" / "interim" / "_duckdb_temp").iterdir())


def test_national_resources_are_exclusive_and_cleaned(tmp_path: Path) -> None:
    config = load_resources(ROOT / "config" / "resources.yaml")
    with national_resources(config, tmp_path):
        with open_connection() as con:
            threads = con.execute("SELECT current_setting('threads')").fetchone()[0]
        assert threads == 4
        with pytest.raises(RuntimeError, match="another national"):
            with national_resources(config, tmp_path):
                pass
    assert not list(config.spill_root(tmp_path).glob("national_*"))
