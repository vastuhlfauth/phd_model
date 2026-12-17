"""Atomic file replacement that survives brief Windows file locks."""

import logging
import time
from pathlib import Path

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
    if attempts < 1:
        raise ValueError("attempts must be at least 1")
    delay = first_delay_s
    for attempt in range(1, attempts + 1):
        try:
            Path(temporary).replace(destination)
            return
        except PermissionError:
            if attempt == attempts:
                raise
            logger.warning(
                "%s locked; retrying replace (%d/%d)", destination, attempt, attempts
            )
            time.sleep(delay)
            delay = min(delay * 2, max_delay_s)
