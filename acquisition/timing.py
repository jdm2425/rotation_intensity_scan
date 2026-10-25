"""Best-effort monotonic phase timings, separate from experimental data."""

from __future__ import annotations

from collections import defaultdict
from contextlib import contextmanager
import json
import logging
from pathlib import Path
import time
from typing import Iterator, TextIO

logger = logging.getLogger(__name__)


class ScanTimings:
    """Flush each phase to JSONL; nested phases overlap with their parents."""

    def __init__(self, path: Path) -> None:
        self._origin = time.monotonic()
        self.totals: dict[str, float] = defaultdict(float)
        self._file: TextIO | None = None
        try:
            self._file = path.open("x", encoding="utf-8")
        except OSError:
            logger.exception("Could not create scan timing diagnostics: %s", path)

    @property
    def enabled(self) -> bool:
        return self._file is not None

    @contextmanager
    def measure(self, phase: str, **context: object) -> Iterator[None]:
        started = time.monotonic()
        succeeded = False
        try:
            yield
            succeeded = True
        finally:
            elapsed = time.monotonic() - started
            self.totals[phase] += elapsed
            if self._file is not None:
                try:
                    self._file.write(json.dumps({
                        "phase": phase, "start_s": started - self._origin,
                        "elapsed_s": elapsed, "succeeded": succeeded, **context,
                    }, allow_nan=False) + "\n")
                    self._file.flush()
                except (OSError, ValueError, TypeError):
                    # Diagnostics must not mask a hardware failure or cleanup.
                    logger.exception("Scan timing diagnostics disabled after write failure")
                    self.close()

    def close(self) -> None:
        if self._file is not None:
            try:
                self._file.close()
            except OSError:
                logger.exception("Could not close scan timing diagnostics")
            finally:
                self._file = None
