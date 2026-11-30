"""Atomic file replacement with bounded retries for Windows file locks."""

from __future__ import annotations

import logging
from pathlib import Path
import time

logger = logging.getLogger(__name__)

# Seven replacement attempts, with at most 2.55 seconds of scheduled waiting.
_RETRY_DELAYS_S = (0.05, 0.1, 0.2, 0.4, 0.8, 1.0)
_RETRYABLE_WINDOWS_ERRORS = {5, 32, 33}  # Access denied, sharing/lock violation.


def replace_with_retry(source: Path, destination: Path) -> None:
    """Replace a closed temporary file without deleting/truncating the target.

    Only the rename is retried, never acquisition, serialisation or CSV append.
    Persistent denial still raises with the original error type and Windows
    error code. The last valid target and temporary replacement remain intact
    if all attempts fail. This cannot bypass filesystem permissions.
    """
    for attempt in range(len(_RETRY_DELAYS_S) + 1):
        try:
            source.replace(destination)
            return
        except OSError as error:
            if getattr(error, "winerror", None) not in _RETRYABLE_WINDOWS_ERRORS:
                raise
            if attempt == len(_RETRY_DELAYS_S):
                error.strerror = (
                    (error.strerror or "File replacement denied")
                    + " Atomic replacement is still blocked after 7 attempts. "
                    "Close applications holding this file and check its permissions. "
                    "For scans, use a local folder outside OneDrive and sync after completion."
                )
                raise
            if attempt == 0:
                logger.warning(
                    "File replacement temporarily blocked (Windows error %s); retrying %s",
                    error.winerror, destination,
                )
            time.sleep(_RETRY_DELAYS_S[attempt])
