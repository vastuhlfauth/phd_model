from pathlib import Path

import pytest
from common import fileio


def test_replace_retries_permission_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "a.tmp"
    source.write_text("new")
    target = tmp_path / "a"
    real = Path.replace
    calls = {"n": 0}
    sleeps: list[float] = []

    def flaky(self: Path, destination: Path) -> Path:
        calls["n"] += 1
        if calls["n"] < 4:
            raise PermissionError("locked")
        return real(self, destination)

    monkeypatch.setattr(Path, "replace", flaky)
    monkeypatch.setattr(fileio.time, "sleep", sleeps.append)
    fileio.replace_with_retry(source, target)

    assert target.read_text() == "new"
    assert sleeps == [0.1, 0.2, 0.4]


def test_replace_raises_after_attempts_and_ignores_other_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "a.tmp"
    source.write_text("x")
    sleeps: list[float] = []
    monkeypatch.setattr(fileio.time, "sleep", sleeps.append)

    def locked(self: Path, destination: Path) -> Path:
        raise PermissionError("locked")

    monkeypatch.setattr(Path, "replace", locked)
    with pytest.raises(PermissionError):
        fileio.replace_with_retry(source, tmp_path / "a")
    assert len(sleeps) == 9 and max(sleeps) == 2.0

    def missing(self: Path, destination: Path) -> Path:
        raise FileNotFoundError("gone")

    sleeps.clear()
    monkeypatch.setattr(Path, "replace", missing)
    with pytest.raises(FileNotFoundError):
        fileio.replace_with_retry(source, tmp_path / "a")
    assert sleeps == []
