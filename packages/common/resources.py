"""Validated resource limits for national jobs and area workers."""

import ctypes
import errno
import os
import re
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
    budget_gb: int = Field(default=20, gt=0)
    stage_memory_gb: dict[str, int] = Field(default_factory=dict)
    retry_memory_gb: dict[str, int] = Field(default_factory=dict)

    def for_stage(self, stage: str | None) -> DuckDBLimits:
        """Return a stage's configured memory in GB and worker thread limit."""
        return DuckDBLimits(
            memory_gb=self.stage_memory_gb.get(stage, self.memory_gb)
            if stage is not None else self.memory_gb,
            threads=self.threads,
        )


class ResourceConfig(BaseModel):
    """Machine memory budget, spill path and execution profiles."""

    model_config = ConfigDict(extra="forbid")
    memory_budget_gb: int = Field(gt=0)
    temp_directory: list[str] = Field(min_length=1)
    national: DuckDBLimits
    runner: RunnerLimits

    def validate_workers(self, workers: int) -> None:
        """Validate workers and stage reservations against the runner budget."""
        if workers < 1:
            raise ValueError("workers must be positive")
        if self.runner.budget_gb > self.memory_budget_gb:
            raise ValueError("runner budget exceeds configured memory budget")
        if any(
            value <= 0 or value > self.runner.budget_gb
            for value in (self.runner.memory_gb, *self.runner.stage_memory_gb.values())
        ):
            raise ValueError(
                "stage memory must be positive and within the runner budget"
            )
        if any(
            memory > self.runner.budget_gb
            or memory <= self.runner.for_stage(stage).memory_gb
            for stage, memory in self.runner.retry_memory_gb.items()
        ):
            raise ValueError("retry memory must exceed stage memory and fit the budget")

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


def available_physical_memory_bytes() -> int:
    """Return currently available physical memory in bytes on Windows."""
    if os.name != "nt":
        raise RuntimeError("free physical memory check requires Windows")

    class MemoryStatus(ctypes.Structure):
        _fields_ = [
            ("length", ctypes.c_ulong),
            ("memory_load", ctypes.c_ulong),
            ("total_physical", ctypes.c_ulonglong),
            ("available_physical", ctypes.c_ulonglong),
            ("total_page_file", ctypes.c_ulonglong),
            ("available_page_file", ctypes.c_ulonglong),
            ("total_virtual", ctypes.c_ulonglong),
            ("available_virtual", ctypes.c_ulonglong),
            ("available_extended_virtual", ctypes.c_ulonglong),
        ]

    status = MemoryStatus()
    status.length = ctypes.sizeof(status)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
        raise ctypes.WinError()
    return int(status.available_physical)


@contextmanager
def national_resources(
    config: ResourceConfig,
    root: Path,
    *,
    lock_name: str = "national",
    headroom_gb: int | None = None,
) -> Generator[None, None, None]:
    """Reserve one national pass and clean its private DuckDB spill directory."""
    if not re.fullmatch(r"[A-Za-z0-9_-]+", lock_name):
        raise ValueError("invalid national lock name")
    if headroom_gb is not None and headroom_gb < 0:
        raise ValueError("headroom_gb must be non-negative")
    spill = config.spill_root(root)
    spill.mkdir(parents=True, exist_ok=True)
    with (spill / f"{lock_name}.lock").open("a+b") as lock:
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
            if headroom_gb is not None:
                free = available_physical_memory_bytes()
                required = (config.national.memory_gb + headroom_gb) * 1_000_000_000
                if free < required:
                    raise RuntimeError(
                        f"insufficient free physical memory: {free} bytes available, "
                        f"{required} bytes required"
                    )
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
