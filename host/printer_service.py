"""Windows printer queue discovery, spooler health check, SumatraPDF CLI, and Dry-Run."""

from __future__ import annotations

import logging
import shutil
import subprocess
import sys
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from shared.constants import PRINT_COMMAND_TIMEOUT_SECONDS

log = logging.getLogger("digiprint.printer")
_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

# Windows winspool PRINTER_STATUS_* bitmask constants
_STATUS_FLAGS: list[tuple[int, str, str]] = [
    (0x00000080, "Offline", "Offline"),
    (0x00000010, "Paper Out", "Paper Out"),
    (0x00000008, "Paper Jam", "Jam"),
    (0x00400000, "Cover Open", "Cover Open"),
    (0x00000002, "Error", "Error"),
    (0x00000001, "Paused", "Paused"),
    (0x00000020, "Manual Feed", "Manual Feed"),
    (0x00000040, "Paper Problem", "Paper Problem"),
    (0x00020000, "Toner/Ink Low", "Low Ink"),
    (0x00040000, "No Toner/Ink", "No Ink"),
]

_BLOCKING_STATES = {"Offline", "Paper Out", "Jam", "Cover Open", "Error", "Paused"}


class PrintExecutionError(RuntimeError):
    """Raised when printing or spooler handoff fails."""


@dataclass(frozen=True)
class PrintDispatchResult:
    """Result returned by PrinterService.print_pdf."""

    queue_name: str
    copies: int
    collate: bool
    dry_run: bool
    dry_run_file: str | None = None
    message: str = ""


def find_sumatra_exe() -> Path | None:
    """Locate bundled SumatraPDF.exe or system PATH fallback."""
    candidates: list[Path] = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / "host" / "bin" / "SumatraPDF.exe")
        candidates.append(Path(meipass) / "bin" / "SumatraPDF.exe")

    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        candidates.append(exe_dir / "host" / "bin" / "SumatraPDF.exe")
        candidates.append(exe_dir / "bin" / "SumatraPDF.exe")

    here = Path(__file__).resolve().parent
    candidates.append(here / "bin" / "SumatraPDF.exe")

    for candidate in candidates:
        if candidate.exists() and candidate.is_file():
            return candidate

    on_path = shutil.which("SumatraPDF.exe")
    return Path(on_path) if on_path else None


def list_windows_printers() -> list[dict[str, Any]]:
    """Enumerate local and connected Windows printers via win32print."""
    try:
        import win32print  # type: ignore[import-untyped]

        flags = win32print.PRINTER_ENUM_LOCAL | win32print.PRINTER_ENUM_CONNECTIONS
        raw = win32print.EnumPrinters(flags, None, 2)
        printers: list[dict[str, Any]] = []
        for item in raw:
            name = str(item.get("pPrinterName") or "")
            if not name:
                continue
            status_code = int(item.get("Status") or 0)
            jobs = int(item.get("cJobs") or 0)
            parsed = interpret_printer_status(status_code, jobs)
            printers.append(
                {
                    "name": name,
                    "port": str(item.get("pPortName") or ""),
                    "driver": str(item.get("pDriverName") or ""),
                    "is_ready": parsed["is_ready"],
                    "state": parsed["state"],
                    "jobs_pending": jobs,
                    "flags": parsed["flags"],
                }
            )
        printers.sort(key=lambda p: p["name"].lower())
        return printers
    except Exception:
        return []


def interpret_printer_status(status_code: int, jobs_pending: int = 0) -> dict[str, Any]:
    """Decode Windows winspool printer status bitmask into readable state flags."""
    active_flags: list[str] = []
    primary_state = "Ready"
    for bit, _label, short_state in _STATUS_FLAGS:
        if status_code & bit:
            active_flags.append(short_state)
            if primary_state == "Ready":
                primary_state = short_state

    if jobs_pending > 0 and primary_state == "Ready":
        active_flags.append(f"{jobs_pending} Jobs Pending")

    is_ready = primary_state not in _BLOCKING_STATES
    return {
        "state": primary_state,
        "is_ready": is_ready,
        "jobs_pending": jobs_pending,
        "flags": active_flags or ["Ready"],
    }


def get_printer_status(printer_name: str) -> dict[str, Any]:
    """Query live status of a specific Windows printer queue."""
    if not printer_name:
        return {
            "printer_name": "",
            "exists": False,
            "is_ready": False,
            "state": "Not Configured",
            "jobs_pending": 0,
            "flags": ["Not Configured"],
        }

    try:
        import win32print  # type: ignore[import-untyped]

        handle = win32print.OpenPrinter(printer_name)
        try:
            info = win32print.GetPrinter(handle, 2)
        finally:
            win32print.ClosePrinter(handle)

        status_code = int(info.get("Status") or 0)
        jobs = int(info.get("cJobs") or 0)
        # Check WORK_OFFLINE attribute bit (0x00000400) as well
        attributes = int(info.get("Attributes") or 0)
        if attributes & 0x00000400:
            status_code |= 0x00000080

        parsed = interpret_printer_status(status_code, jobs)
        return {
            "printer_name": printer_name,
            "exists": True,
            **parsed,
        }
    except Exception as exc:
        return {
            "printer_name": printer_name,
            "exists": False,
            "is_ready": False,
            "state": "Offline",
            "jobs_pending": 0,
            "flags": [f"Queue unavailable: {exc}"],
        }


class PrinterService:
    """Thread-safe serial print worker supporting Dual Queues, SumatraPDF, and Dry-Run."""

    def __init__(self, dry_run_dir: str | Path) -> None:
        self.dry_run_dir = Path(dry_run_dir)
        self.dry_run_dir.mkdir(parents=True, exist_ok=True)
        self._print_lock = threading.Lock()

    def build_sumatra_args(
        self,
        sumatra_exe: Path,
        queue_name: str,
        pdf_path: Path,
        copies: int,
        collate: bool,
    ) -> list[str]:
        """Build exact SumatraPDF silent printing CLI argument list."""
        safe_copies = max(1, min(99, int(copies)))
        collate_flag = "collate" if collate else "nocollate"
        settings = f"{safe_copies}x,{collate_flag},noscale"
        return [
            str(sumatra_exe),
            "-silent",
            "-print-to",
            queue_name,
            "-print-settings",
            settings,
            str(pdf_path),
        ]

    def print_pdf(
        self,
        baked_pdf_path: str | Path,
        queue_name: str,
        *,
        copies: int = 1,
        collate: bool = True,
        dry_run: bool = False,
        job_id: str = "job",
    ) -> PrintDispatchResult:
        """Send a baked PDF serially to the target printer queue or Dry-Run output."""
        pdf_path = Path(baked_pdf_path)
        if not pdf_path.exists():
            raise PrintExecutionError("Baked PDF file missing before print dispatch.")

        safe_copies = max(1, min(99, int(copies)))

        with self._print_lock:
            if dry_run:
                self.dry_run_dir.mkdir(parents=True, exist_ok=True)
                out_copy = self.dry_run_dir / f"dryrun_{job_id}.pdf"
                shutil.copy2(pdf_path, out_copy)
                return PrintDispatchResult(
                    queue_name=queue_name or "DRY-RUN",
                    copies=safe_copies,
                    collate=collate,
                    dry_run=True,
                    dry_run_file=str(out_copy),
                    message=f"Dry-Run simulated print ({safe_copies}x) saved to {out_copy.name}",
                )

            if not queue_name:
                raise PrintExecutionError(
                    "Target printer queue is not configured on Host."
                )

            sumatra = find_sumatra_exe()
            if not sumatra:
                raise PrintExecutionError(
                    "SumatraPDF.exe not found in host/bin/SumatraPDF.exe."
                )

            installed = [p["name"] for p in list_windows_printers()]
            if installed and queue_name.strip().lower() not in {n.lower() for n in installed}:
                raise PrintExecutionError(
                    f"Printer '{queue_name}' is not installed on the Host PC, so nothing could be printed. "
                    f"Printers found on the Host: {', '.join(installed)}. "
                    "On the Host PC open DigiPrint Host and choose the correct Color / Black & White printer."
                )

            cmd = self.build_sumatra_args(
                sumatra, queue_name, pdf_path, safe_copies, collate
            )
            sumatra_problem = ""
            try:
                proc = subprocess.run(
                    cmd,
                    capture_output=True,
                    text=True,
                    timeout=PRINT_COMMAND_TIMEOUT_SECONDS,
                    creationflags=_CREATE_NO_WINDOW,
                )
                if proc.returncode != 0:
                    raw = (proc.stderr or "") + "\n" + (proc.stdout or "")
                    # SumatraPDF echoes its own "ParseFlags: ..." debug lines; they are noise, not the cause.
                    lines = [ln.strip() for ln in raw.splitlines() if ln.strip() and not ln.strip().startswith("ParseFlags:")]
                    sumatra_problem = f"exit code {proc.returncode}" + (f": {' '.join(lines)}" if lines else "")
            except subprocess.TimeoutExpired:
                sumatra_problem = f"timed out after {PRINT_COMMAND_TIMEOUT_SECONDS}s"

            if sumatra_problem:
                log.warning("SumatraPDF could not print to '%s' (%s); trying the Windows print engine.", queue_name, sumatra_problem)
                try:
                    from host.gdi_print import GdiPrintError, print_pdf_gdi

                    print_pdf_gdi(pdf_path, queue_name, copies=safe_copies, collate=collate)
                    log.info("Printed to '%s' with the Windows print engine.", queue_name)
                except GdiPrintError as gdi_exc:
                    raise PrintExecutionError(
                        f"Printing to '{queue_name}' failed. SumatraPDF: {sumatra_problem}. Windows print engine: {gdi_exc}. "
                        "Check that the printer is switched on, has paper, is not 'Offline' in Windows Devices and Printers, "
                        "and that this PC can print to it from Notepad."
                    ) from gdi_exc

            return PrintDispatchResult(
                queue_name=queue_name,
                copies=safe_copies,
                collate=collate,
                dry_run=False,
                message=f"Sent to {queue_name} ({safe_copies} copy/copies).",
            )

