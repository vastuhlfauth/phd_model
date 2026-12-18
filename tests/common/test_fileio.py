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


@pytest.mark.parametrize("operation", ["rename", "replace"])
def test_move_raises_after_attempts_and_ignores_other_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, operation: str,
) -> None:
    source = tmp_path / "a.tmp"
    source.write_text("x")
    sleeps: list[float] = []
    monkeypatch.setattr(fileio.time, "sleep", sleeps.append)

    def locked(self: Path, destination: Path) -> Path:
        raise PermissionError("locked")

    move = getattr(fileio, f"{operation}_with_retry")
    monkeypatch.setattr(Path, operation, locked)
    with pytest.raises(PermissionError):
        move(source, tmp_path / "a")
    assert len(sleeps) == 9 and max(sleeps) == 2.0

    def missing(self: Path, destination: Path) -> Path:
        raise FileNotFoundError("gone")

    sleeps.clear()
    monkeypatch.setattr(Path, operation, missing)
    with pytest.raises(FileNotFoundError):
        move(source, tmp_path / "a")
    assert sleeps == []


@pytest.mark.parametrize("directory", [False, True])
@pytest.mark.parametrize("operation", ["rename", "replace"])
def test_move_retries_for_files_and_directories(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    directory: bool, operation: str,
) -> None:
    source = tmp_path / "pending"
    target = tmp_path / "finished"
    if directory:
        source.mkdir()
        (source / "output").write_text("complete")
    else:
        source.write_text("complete")
    real = getattr(Path, operation)
    attempts = 0

    def flaky(self: Path, destination: Path) -> Path:
        nonlocal attempts
        attempts += 1
        if attempts < 3:
            raise PermissionError("locked")
        return real(self, destination)

    monkeypatch.setattr(Path, operation, flaky)
    monkeypatch.setattr(fileio.time, "sleep", lambda delay: None)
    move = getattr(fileio, f"{operation}_with_retry")
    move(source, target)
    assert attempts == 3
    assert (target / "output" if directory else target).read_text() == "complete"
