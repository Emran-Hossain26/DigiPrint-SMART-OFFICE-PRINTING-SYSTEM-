"""Watcher service to capture files from a 'Print to PDF' printer for Ctrl+P support."""

import time
import shutil
import threading
from pathlib import Path
from typing import Callable

class PrintWatcher:
    def __init__(self, watch_dir: Path, upload_callback: Callable[[Path], None], logger: any):
        self.watch_dir = watch_dir
        self.upload_callback = upload_callback
        self.logger = logger
        self.running = False
        self._thread = None

        # Ensure watch directory exists
        self.watch_dir.mkdir(parents=True, exist_ok=True)

    def start(self):
        if self.running:
            return
        self.running = True
        self._thread = threading.Thread(target=self._run, name="PrintWatcher", daemon=True)
        self._thread.start()
        self.logger.info(f"PrintWatcher started on {self.watch_dir}")

    def stop(self):
        self.running = False
        if self._thread:
            self._thread.join(timeout=2)

    def _run(self):
        while self.running:
            try:
                # Look for .pdf files in the watch directory
                # (Users can set a "Microsoft Print to PDF" printer to auto-save here)
                for file_path in self.watch_dir.glob("*.pdf"):
                    if not self.running:
                        break

                    # Wait a bit to ensure the file is fully written/unlocked
                    time.sleep(0.5)

                    try:
                        # Try to move it to a processing area to 'claim' it
                        proc_path = file_path.parent / f"proc_{file_path.name}"
                        file_path.rename(proc_path)

                        self.logger.info(f"Detected new print job: {file_path.name}")
                        self.upload_callback(proc_path)

                        # Cleanup will be handled by the server temp reaper,
                        # but we can remove our proc file now
                        if proc_path.exists():
                            proc_path.unlink()

                    except (PermissionError, OSError):
                        # File might still be in use by the printer driver
                        continue

            except Exception as e:
                self.logger.error(f"Error in PrintWatcher loop: {e}")

            time.sleep(1)
