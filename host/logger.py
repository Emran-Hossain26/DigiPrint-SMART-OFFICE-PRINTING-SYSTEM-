"""Redacted CSV print logger and privacy-safe application logger."""

from __future__ import annotations

import csv
import logging
import re
import threading
from collections import deque
from dataclasses import dataclass
from datetime import datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Callable

from shared.constants import CSV_LOG_COLUMNS, REDACTED_FILENAME


def _sanitize_csv_field(value: object) -> str:
    """Strip newlines/control chars and guard against CSV formula injection."""
    text = str(value if value is not None else "")
    text = re.sub(r"[\r\n\t]+", " ", text).strip()
    if text and text[0] in ("=", "+", "-", "@"):
        text = "'" + text
    return text


def _sanitize_filename(filename: str | None) -> str:
    """Extract safe basename when filename logging is explicitly enabled."""
    if not filename:
        return REDACTED_FILENAME
    base = Path(filename).name
    return _sanitize_csv_field(base) or REDACTED_FILENAME


@dataclass(frozen=True)
class PrintLogEntry:
    """Structured record for a single print job event."""

    client_name: str
    client_ip: str
    file_ext: str
    paper_size: str
    effective_color_mode: str
    color_decision_source: str
    page_count: int
    copies: int
    total_sheets: int
    status: str
    original_filename: str | None = None
    timestamp: str | None = None


class RedactedPrintLogger:
    """CSV print logger that strictly redacts original filenames unless enabled."""

    def __init__(
        self,
        logs_dir: str | Path,
        log_filenames_getter: Callable[[], bool] | None = None,
    ) -> None:
        self.logs_dir = Path(logs_dir)
        self.logs_dir.mkdir(parents=True, exist_ok=True)
        self.csv_path = self.logs_dir / "print_log.csv"
        self._log_filenames_getter = log_filenames_getter or (lambda: False)
        self._lock = threading.Lock()
        self._ensure_header()

    def _ensure_header(self) -> None:
        with self._lock:
            if not self.csv_path.exists() or self.csv_path.stat().st_size == 0:
                with self.csv_path.open("w", newline="", encoding="utf-8") as fp:
                    writer = csv.writer(fp)
                    writer.writerow(CSV_LOG_COLUMNS)

    def _should_log_filenames(self) -> bool:
        try:
            return bool(self._log_filenames_getter())
        except Exception:
            return False

    def log_print(self, entry: PrintLogEntry) -> dict[str, str]:
        """Append a print job entry to print_log.csv, redacting filename when OFF."""
        self._ensure_header()
        ts = entry.timestamp or datetime.now().isoformat(timespec="seconds")
        allow_name = self._should_log_filenames()
        logged_filename = (
            _sanitize_filename(entry.original_filename)
            if allow_name
            else REDACTED_FILENAME
        )

        row = [
            _sanitize_csv_field(ts),
            _sanitize_csv_field(entry.client_name or "Unknown"),
            _sanitize_csv_field(entry.client_ip or "Unknown"),
            _sanitize_csv_field(entry.file_ext.lower() if entry.file_ext else ""),
            _sanitize_csv_field(entry.paper_size),
            _sanitize_csv_field(entry.effective_color_mode),
            _sanitize_csv_field(entry.color_decision_source),
            str(max(0, int(entry.page_count))),
            str(max(0, int(entry.copies))),
            str(max(0, int(entry.total_sheets))),
            _sanitize_csv_field(entry.status),
            logged_filename,
        ]

        with self._lock:
            with self.csv_path.open("a", newline="", encoding="utf-8") as fp:
                writer = csv.writer(fp)
                writer.writerow(row)

        return dict(zip(CSV_LOG_COLUMNS, row))

    def read_recent(self, limit: int = 200) -> list[dict[str, str]]:
        """Read recent print logs, enforcing [REDACTED] when filename logging is OFF."""
        if not self.csv_path.exists():
            return []
        allow_name = self._should_log_filenames()
        with self._lock:
            with self.csv_path.open("r", newline="", encoding="utf-8") as fp:
                reader = csv.DictReader(fp)
                rows = list(reader)

        recent = rows[-limit:] if limit > 0 else rows
        recent.reverse()
        if not allow_name:
            for row in recent:
                row["filename"] = REDACTED_FILENAME
        return recent


class PrivacyAppLogger:
    """Privacy-safe application logger (never writes filenames when logging is OFF)."""

    def __init__(
        self,
        logs_dir: str | Path,
        log_filenames_getter: Callable[[], bool] | None = None,
        max_memory_lines: int = 300,
    ) -> None:
        self.logs_dir = Path(logs_dir)
        self.logs_dir.mkdir(parents=True, exist_ok=True)
        self.log_path = self.logs_dir / "app.log"
        self._log_filenames_getter = log_filenames_getter or (lambda: False)
        self._lock = threading.Lock()
        self._recent: deque[str] = deque(maxlen=max_memory_lines)

        self._logger = logging.getLogger(f"digiprint.host.{id(self)}")
        self._logger.setLevel(logging.INFO)
        self._logger.propagate = False
        self._logger.handlers.clear()

        try:
            handler = RotatingFileHandler(
                self.log_path,
                maxBytes=2 * 1024 * 1024,
                backupCount=3,
                encoding="utf-8",
            )
        except (PermissionError, OSError):
            # Fallback to current dir if %LOCALAPPDATA% or %PROGRAMDATA% is locked
            self.log_path = Path("app.log")
            handler = RotatingFileHandler(
                self.log_path,
                maxBytes=2 * 1024 * 1024,
                backupCount=1,
                encoding="utf-8",
            )
        handler.setFormatter(
            logging.Formatter("%(asctime)s [%(levelname)s] %(message)s")
        )
        self._logger.addHandler(handler)

    def _format_safe_message(
        self,
        message: str,
        filename: str | None = None,
    ) -> str:
        if filename is not None:
            allow_name = False
            try:
                allow_name = bool(self._log_filenames_getter())
            except Exception:
                allow_name = False
            safe_name = _sanitize_filename(filename) if allow_name else REDACTED_FILENAME
            message = f"{message} | file={safe_name}"
        return message

    def info(self, message: str, *, filename: str | None = None) -> None:
        self._emit(logging.INFO, message, filename=filename)

    def warning(self, message: str, *, filename: str | None = None) -> None:
        self._emit(logging.WARNING, message, filename=filename)

    def error(self, message: str, *, filename: str | None = None) -> None:
        self._emit(logging.ERROR, message, filename=filename)

    def _emit(self, level: int, message: str, *, filename: str | None = None) -> None:
        safe = self._format_safe_message(message, filename=filename)
        ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        level_name = logging.getLevelName(level)
        with self._lock:
            self._logger.log(level, safe)
            self._recent.append(f"{ts} [{level_name}] {safe}")

    def get_recent_lines(self) -> list[str]:
        with self._lock:
            return list(self._recent)

    def close(self) -> None:
        for handler in list(self._logger.handlers):
            handler.close()
            self._logger.removeHandler(handler)

