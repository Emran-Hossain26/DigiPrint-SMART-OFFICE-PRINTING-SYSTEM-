"""Create the DigiPrint virtual printer on the Client PC and watch its output folder.

The virtual printer uses the built-in "Microsoft Print to PDF" driver pointed at a
fixed local file port (C:\\ProgramData\\DigiPrint\\spool\\digiprint-spool.pdf).
When a user presses Ctrl+P in Word/Excel/Chrome and selects "DigiPrint", Windows
writes a PDF there; the client watcher then uploads it to the Host and opens the
preview UI.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Callable

_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

PRINTER_NAME = "DigiPrint"


def get_spool_dir() -> Path:
    program_data = os.environ.get("ProgramData") or r"C:\ProgramData"
    return Path(program_data) / "DigiPrint" / "spool"


def get_spool_pdf_path() -> Path:
    return get_spool_dir() / "digiprint-spool.pdf"


def _run_ps(script: str, timeout: int = 30) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script],
        capture_output=True,
        text=True,
        timeout=timeout,
        creationflags=_CREATE_NO_WINDOW,
    )


def register_virtual_printer() -> tuple[bool, str]:
    """Create the 'DigiPrint' printer queue in the Windows printer list."""
    if sys.platform != "win32":
        return False, "Virtual printer is only supported on Windows."

    spool_pdf = get_spool_pdf_path()
    spool_pdf.parent.mkdir(parents=True, exist_ok=True)
    # The port must be a path; the file itself is created on first print.
    port_name = str(spool_pdf)

    # Find the exact driver name installed on this Windows (may be localized).
    ps = f"""
$ErrorActionPreference = 'Stop'
$drv = Get-PrinterDriver -Name 'Microsoft Print to PDF' -ErrorAction SilentlyContinue
if (-not $drv) {{
    $drv = Get-PrinterDriver | Where-Object {{ $_.Name -match 'Print to PDF|PDF Writer' }} | Select-Object -First 1
}}
if (-not $drv) {{ Write-Error 'Microsoft Print to PDF driver not installed'; exit 2 }}

$existing = Get-Printer -Name '{PRINTER_NAME}' -ErrorAction SilentlyContinue
if ($existing) {{ Write-Output 'already-installed'; exit 0 }}

$port = Get-PrinterPort -Name '{port_name}' -ErrorAction SilentlyContinue
if (-not $port) {{ Add-PrinterPort -Name '{port_name}' }}

Add-Printer -Name '{PRINTER_NAME}' -DriverName $drv.Name -PortName '{port_name}'
Write-Output 'installed'
"""
    try:
        res = _run_ps(ps, timeout=45)
    except Exception as exc:
        return False, str(exc)

    if res.returncode == 0:
        return True, "DigiPrint virtual printer is ready in the printer list."

    # Second chance: driver name literally 'Microsoft PDF Writer' (some builds).
    ps2 = f"""
$ErrorActionPreference = 'Stop'
if (-not (Get-PrinterPort -Name '{port_name}' -ErrorAction SilentlyContinue)) {{
    Add-PrinterPort -Name '{port_name}'
}}
Add-Printer -Name '{PRINTER_NAME}' -DriverName 'Microsoft PDF Writer' -PortName '{port_name}'
"""
    try:
        res2 = _run_ps(ps2, timeout=45)
        if res2.returncode == 0:
            return True, "DigiPrint virtual printer is ready in the printer list."
        return False, (res.stderr.strip() or res2.stderr.strip() or "Failed to create virtual printer.")
    except Exception as exc:
        return False, str(exc)


def remove_virtual_printer() -> None:
    """Remove the DigiPrint virtual printer (used by the uninstaller)."""
    if sys.platform != "win32":
        return
    port_name = str(get_spool_pdf_path())
    try:
        _run_ps(
            f"""
Remove-Printer -Name '{PRINTER_NAME}' -ErrorAction SilentlyContinue
Remove-PrinterPort -Name '{port_name}' -ErrorAction SilentlyContinue
""",
            timeout=30,
        )
    except Exception:
        pass


class SpoolWatcher:
    """Watches spool dir for a fresh PDF from Ctrl+P → DigiPrint."""

    def __init__(self, on_file: Callable[[Path], None], spool_dir: Path | None = None) -> None:
        self.spool_dir = spool_dir or get_spool_dir()
        self.spool_pdf = (spool_dir / "digiprint-spool.pdf") if spool_dir else get_spool_pdf_path()
        self.on_file = on_file
        self._running = False
        self._thread: threading.Thread | None = None
        self._last_stamp: str = ""

    def start(self) -> None:
        self.spool_dir.mkdir(parents=True, exist_ok=True)
        self._running = True
        self._thread = threading.Thread(target=self._run, name="DigiPrintSpoolWatcher", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._running = False

    def _try_claim(self) -> Path | None:
        """If a complete spool PDF exists, move it aside and hand it to the callback."""
        if not self.spool_pdf.exists():
            return None
        try:
            st = self.spool_pdf.stat()
            if st.st_size < 500:
                return None
            stamp = f"{st.st_mtime}:{st.st_size}"
            if stamp == self._last_stamp:
                return None
            # Ensure writer has closed: try to open exclusive for write briefly.
            with open(self.spool_pdf, "rb+") as fh:
                fh.seek(0, os.SEEK_END)
            claimed = self.spool_dir / f"job-{int(time.time())}.pdf"
            shutil.move(str(self.spool_pdf), str(claimed))
            self._last_stamp = stamp
            return claimed
        except (PermissionError, OSError):
            return None

    def _run(self) -> None:
        while self._running:
            try:
                claimed = self._try_claim()
                if claimed is not None:
                    try:
                        self.on_file(claimed)
                    except Exception:
                        pass
            except Exception:
                pass
            time.sleep(1.5)
