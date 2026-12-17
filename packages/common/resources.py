"""Validated resource limits for national jobs and area workers."""

import errno
import os
import tempfile
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field


class DuckDBLimits(BaseModel):
    """Per-process DuckDB memory in GB and maximum thread count."""

    model_config = ConfigDict(extra="forbid")
    memory_gb: int = Field(gt=0)
    threads: int = Field(gt=0)


class RunnerLimits(DuckDBLimits):
    """Area worker count and per-process DuckDB limits."""

    workers: int = Field(gt=0)


class ResourceConfig(BaseModel):
    """Machine memory budget, spill path and execution profiles."""

    model_config = ConfigDict(extra="forbid")
    memory_budget_gb: int = Field(gt=0)
    temp_directory: list[str] = Field(min_length=1)
    national: DuckDBLimits
    runner: RunnerLimits

    def validate_workers(self, workers: int) -> None:
        """Reject invalid worker counts and those exceeding the memory budget."""
        if workers < 1:
            raise ValueError("workers must be positive")
        if workers * self.runner.memory_gb > self.memory_budget_gb:
            raise ValueError(
                f"{workers} workers require {workers * self.runner.memory_gb} GB, "
                f"exceeding configured memory budget {self.memory_budget_gb} GB"
            )

    def spill_root(self, root: Path) -> Path:
        """Return the configured spill root under the workspace."""
        if any(part in ("", ".", "..") or "/" in part or "\\" in part
               for part in self.temp_directory):
            raise ValueError("temp_directory must contain relative path components")
        return root.joinpath(*self.temp_directory)


def load_resources(path: Path) -> ResourceConfig:
    """Read and validate the resource configuration."""
    config = ResourceConfig.model_validate(yaml.safe_load(path.read_text("utf-8")))
    config.validate_workers(config.runner.workers)
    if config.national.memory_gb > config.memory_budget_gb:
        raise ValueError("national DuckDB memory exceeds configured memory budget")
    config.spill_root(Path("."))
    return config


def resource_environment(limits: DuckDBLimits, directory: Path) -> dict[str, str]:
    """Return the environment passed to a bounded DuckDB process."""
    return {
        "PHD_DUCKDB_MEMORY_GB": str(limits.memory_gb),
        "PHD_DUCKDB_THREADS": str(limits.threads),
        "PHD_DUCKDB_TEMP_DIRECTORY": str(directory.resolve()),
    }


@contextmanager
def national_resources(
    config: ResourceConfig, root: Path
) -> Generator[None, None, None]:
    """Reserve one national pass and clean its private DuckDB spill directory."""
    spill = config.spill_root(root)
    spill.mkdir(parents=True, exist_ok=True)
    with (spill / "national.lock").open("a+b") as lock:
        if os.name == "nt":
            import msvcrt

            try:
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as error:
                if error.errno in (errno.EACCES, errno.EDEADLK):
                    raise RuntimeError("another national pass is running") from error
                raise
        else:
            import fcntl

            try:
                fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as error:
                raise RuntimeError("another national pass is running") from error
        try:
            with tempfile.TemporaryDirectory(
                prefix="national_", dir=spill
            ) as directory:
                settings = resource_environment(config.national, Path(directory))
                previous = {key: os.environ.get(key) for key in settings}
                os.environ.update(settings)
                try:
                    yield
                finally:
                    for key, value in previous.items():
                        if value is None:
                            os.environ.pop(key, None)
                        else:
                            os.environ[key] = value
        finally:
            if os.name == "nt":
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(lock.fileno(), fcntl.LOCK_UN)
