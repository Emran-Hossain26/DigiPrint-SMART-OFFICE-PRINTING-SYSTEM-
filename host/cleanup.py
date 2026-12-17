"""Zero-retention temp file cleanup: immediate post-print delete, orphan reaper, startup wipe."""

from __future__ import annotations

import shutil
import threading
import time
from pathlib import Path

from shared.constants import (
    ORPHAN_REAPER_AGE_SECONDS,
    ORPHAN_REAPER_INTERVAL_SECONDS,
    POST_PRINT_CLEANUP_DELAY_SECONDS,
)


def wipe_directory_contents(directory: str | Path) -> int:
    """Delete all files and subdirectories inside directory without removing directory itself."""
    target = Path(directory)
    if not target.exists():
        target.mkdir(parents=True, exist_ok=True)
        return 0

    removed = 0
    for child in list(target.iterdir()):
        try:
            if child.is_dir():
                shutil.rmtree(child, ignore_errors=True)
            else:
                child.unlink(missing_ok=True)
            removed += 1
        except OSError:
            continue
    return removed


def delete_job_dir(job_dir: str | Path) -> None:
    """Delete a job's temporary directory cleanly."""
    path = Path(job_dir)
    if path.exists():
        shutil.rmtree(path, ignore_errors=True)


def schedule_job_cleanup(
    job_dir: str | Path,
    delay_seconds: float = POST_PRINT_CLEANUP_DELAY_SECONDS,
) -> threading.Timer:
    """Schedule job temp directory deletion 2-5 seconds after print spool handoff."""
    target = Path(job_dir)
    timer = threading.Timer(max(0.1, delay_seconds), delete_job_dir, args=(target,))
    timer.daemon = True
    timer.start()
    return timer


class TempReaper:
    """Background daemon thread that deletes abandoned temp jobs older than 10 minutes."""

    def __init__(
        self,
        temp_dir: str | Path,
        *,
        max_age_seconds: int = ORPHAN_REAPER_AGE_SECONDS,
        interval_seconds: int = ORPHAN_REAPER_INTERVAL_SECONDS,
    ) -> None:
        self.temp_dir = Path(temp_dir)
        self.max_age_seconds = max_age_seconds
        self.interval_seconds = interval_seconds
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self.temp_dir.mkdir(parents=True, exist_ok=True)
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._run_loop, name="TempReaper", daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2)

    def reap_once(self, now: float | None = None) -> int:
        """Delete entries in temp_dir whose mtime exceeds max_age_seconds."""
        if not self.temp_dir.exists():
            return 0
        current = now if now is not None else time.time()
        removed = 0
        for entry in list(self.temp_dir.iterdir()):
            try:
                mtime = entry.stat().st_mtime
                if (current - mtime) >= self.max_age_seconds:
                    if entry.is_dir():
                        shutil.rmtree(entry, ignore_errors=True)
                    else:
                        entry.unlink(missing_ok=True)
                    removed += 1
            except OSError:
                continue
        return removed

    def _run_loop(self) -> None:
        while not self._stop_event.wait(timeout=self.interval_seconds):
            self.reap_once()

