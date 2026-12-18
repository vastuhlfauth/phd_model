"""Atomic file replacement that survives brief Windows file locks."""

import logging
import time
from pathlib import Path
from typing import Literal

logger = logging.getLogger(__name__)


def replace_with_retry(
    temporary: Path,
    destination: Path,
    *,
    attempts: int = 10,
    first_delay_s: float = 0.1,
    max_delay_s: float = 2.0,
) -> None:
    """Move ``temporary`` onto ``destination``, retrying only on PermissionError.

    Antivirus or indexing can lock a new file for a moment on Windows. The delay
    doubles from ``first_delay_s`` up to ``max_delay_s`` (seconds); the last
    PermissionError is raised unchanged.
    """
    _move_with_retry(
        temporary, destination, "replace", attempts, first_delay_s, max_delay_s,
    )


def rename_with_retry(
    temporary: Path,
    destination: Path,
    *,
    attempts: int = 10,
    first_delay_s: float = 0.1,
    max_delay_s: float = 2.0,
) -> None:
    """Rename a file or directory, retrying only brief permission failures."""
    _move_with_retry(
        temporary, destination, "rename", attempts, first_delay_s, max_delay_s,
    )


def _move_with_retry(
    temporary: Path,
    destination: Path,
    operation: Literal["rename", "replace"],
    attempts: int,
    first_delay_s: float,
    max_delay_s: float,
) -> None:
    if attempts < 1:
        raise ValueError("attempts must be at least 1")
    delay = first_delay_s
    for attempt in range(1, attempts + 1):
        try:
            if operation == "replace":
                Path(temporary).replace(destination)
            else:
                Path(temporary).rename(destination)
            return
        except PermissionError:
            if attempt == attempts:
                raise
            logger.warning(
                "%s locked; retrying %s (%d/%d)",
                destination, operation, attempt, attempts,
            )
            time.sleep(delay)
            delay = min(delay * 2, max_delay_s)
