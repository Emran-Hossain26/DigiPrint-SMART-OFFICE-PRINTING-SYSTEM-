"""3-layer document to normalized PDF converter."""

from __future__ import annotations

import html
import io
import os
import shutil
import subprocess
import threading
import uuid
import winreg
from pathlib import Path
from typing import Any

import pymupdf as fitz  # PyMuPDF
import psutil
from PIL import Image, ImageOps, ImageSequence

from shared.constants import (
    COM_CONVERSION_TIMEOUT_SECONDS,
    EDGE_CONVERSION_TIMEOUT_SECONDS,
    IMAGE_EXTENSIONS,
    OFFICE_EXCEL_EXTENSIONS,
    OFFICE_EXTENSIONS,
    OFFICE_PPT_EXTENSIONS,
    OFFICE_WORD_EXTENSIONS,
    PDF_EXTENSIONS,
    WEB_TEXT_EXTENSIONS,
)

_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class ConversionError(RuntimeError):
    """Raised when a document cannot be converted to PDF."""


def find_libreoffice_exe() -> str | None:
    """Locate LibreOffice soffice.exe if installed."""
    for exe_name in ("soffice.exe", "soffice"):
        found = shutil.which(exe_name)
        if found:
            return found

    candidates = (
        Path(r"C:\Program Files\LibreOffice\program\soffice.exe"),
        Path(r"C:\Program Files (x86)\LibreOffice\program\soffice.exe"),
    )
    for path in candidates:
        if path.exists():
            return str(path)
    return None


def find_edge_exe() -> str | None:
    """Locate Microsoft Edge executable (msedge.exe) on Windows."""
    found = shutil.which("msedge.exe") or shutil.which("msedge")
    if found:
        return found

    candidates = (
        Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
        Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"),
    )
    for path in candidates:
        if path.exists():
            return str(path)

    for root in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        try:
            with winreg.OpenKey(
                root,
                r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\msedge.exe",
            ) as key:
                val, _ = winreg.QueryValueEx(key, "")
                if val and Path(val).exists():
                    return str(val)
        except OSError:
            continue
    return None


def _has_office_progid(prog_id: str) -> bool:
    try:
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, prog_id):
            return True
    except OSError:
        return False


def get_converter_capabilities() -> dict[str, Any]:
    """Report available document conversion backends for Host diagnostics."""
    return {
        "pymupdf": True,
        "ms_word_com": _has_office_progid("Word.Application"),
        "ms_excel_com": _has_office_progid("Excel.Application"),
        "ms_ppt_com": _has_office_progid("PowerPoint.Application"),
        "libreoffice_path": find_libreoffice_exe(),
        "edge_path": find_edge_exe(),
    }


def _snapshot_process_pids(image_name: str) -> set[int]:
    target = image_name.lower()
    pids: set[int] = set()
    for proc in psutil.process_iter(["pid", "name"]):
        try:
            if (proc.info.get("name") or "").lower() == target:
                pids.add(int(proc.info["pid"]))
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    return pids


def _kill_pid_safely(pid: int | None) -> None:
    if not pid:
        return
    try:
        proc = psutil.Process(pid)
        proc.kill()
        proc.wait(timeout=3)
    except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.TimeoutExpired):
        pass


def _find_window_pid_by_caption(caption: str) -> int | None:
    try:
        import win32gui  # type: ignore[import-untyped]
        import win32process  # type: ignore[import-untyped]

        found_pid: int | None = None

        def _enum_cb(hwnd: int, _ctx: Any) -> bool:
            nonlocal found_pid
            title = win32gui.GetWindowText(hwnd)
            if caption in title:
                _, pid = win32process.GetWindowThreadProcessId(hwnd)
                found_pid = int(pid)
                return False
            return True

        win32gui.EnumWindows(_enum_cb, None)
        return found_pid
    except Exception:
        return None


def _convert_pdf(src_path: Path, out_pdf_path: Path) -> None:
    """Validate and normalize an existing PDF file."""
    try:
        with fitz.open(src_path) as doc:
            if doc.needs_pass:
                raise ConversionError(
                    "This PDF is password-protected. Please unlock it before printing."
                )
            if doc.page_count < 1:
                raise ConversionError("The PDF file contains no pages.")
            doc.save(out_pdf_path, garbage=1, deflate=True)
    except ConversionError:
        raise
    except Exception as exc:
        raise ConversionError(f"Invalid or corrupted PDF file: {exc}") from exc


def _convert_image(src_path: Path, out_pdf_path: Path) -> None:
    """Convert single or multi-page images (with EXIF orientation) to PDF."""
    try:
        with Image.open(src_path) as img:
            dpi_info = img.info.get("dpi")
            dpi_x = float(dpi_info[0]) if isinstance(dpi_info, tuple) and len(dpi_info) >= 2 and dpi_info[0] else 150.0
            dpi_y = float(dpi_info[1]) if isinstance(dpi_info, tuple) and len(dpi_info) >= 2 and dpi_info[1] else 150.0
            dpi_x = max(72.0, min(300.0, dpi_x))
            dpi_y = max(72.0, min(300.0, dpi_y))

            out_doc = fitz.open()
            try:
                for frame in ImageSequence.Iterator(img):
                    oriented = ImageOps.exif_transpose(frame)
                    if oriented.mode in ("RGBA", "LA") or (
                        oriented.mode == "P" and "transparency" in oriented.info
                    ):
                        rgba = oriented.convert("RGBA")
                        canvas = Image.new("RGB", rgba.size, (255, 255, 255))
                        canvas.paste(rgba, mask=rgba.split()[3])
                        rgb = canvas
                    elif oriented.mode != "RGB":
                        rgb = oriented.convert("RGB")
                    else:
                        rgb = oriented

                    w_pt = max(72.0, rgb.width * 72.0 / dpi_x)
                    h_pt = max(72.0, rgb.height * 72.0 / dpi_y)
                    buf = io.BytesIO()
                    rgb.save(buf, format="PNG")
                    page = out_doc.new_page(width=w_pt, height=h_pt)
                    page.insert_image(fitz.Rect(0, 0, w_pt, h_pt), stream=buf.getvalue())

                if out_doc.page_count < 1:
                    raise ConversionError("Image file produced zero pages.")
                out_doc.save(out_pdf_path, deflate=True)
            finally:
                out_doc.close()
    except ConversionError:
        raise
    except Exception as exc:
        raise ConversionError(f"Failed to convert image to PDF: {exc}") from exc


def _convert_office_via_com(src_path: Path, out_pdf_path: Path, ext: str) -> None:
    """Convert Office document via isolated MS Office DispatchEx with PID-safe timeout."""
    import pythoncom  # type: ignore[import-untyped]
    import win32com.client  # type: ignore[import-untyped]
    import win32process  # type: ignore[import-untyped]

    if ext in OFFICE_WORD_EXTENSIONS:
        prog_id = "Word.Application"
        exe_name = "WINWORD.EXE"
    elif ext in OFFICE_EXCEL_EXTENSIONS:
        prog_id = "Excel.Application"
        exe_name = "EXCEL.EXE"
    elif ext in OFFICE_PPT_EXTENSIONS:
        prog_id = "PowerPoint.Application"
        exe_name = "POWERPNT.EXE"
    else:
        raise ConversionError(f"Unsupported Office extension: {ext}")

    before_pids = _snapshot_process_pids(exe_name)
    spawned_pid: list[int | None] = [None]
    worker_error: list[BaseException | None] = [None]
    unique_tag = f"DigiPrint_{uuid.uuid4().hex[:8]}"

    def _com_worker() -> None:
        app = None
        doc = None
        pythoncom.CoInitialize()
        try:
            app = win32com.client.DispatchEx(prog_id)

            if ext in OFFICE_WORD_EXTENSIONS:
                app.Visible = False
                app.DisplayAlerts = 0  # wdAlertsNone
                try:
                    app.Caption = unique_tag
                    spawned_pid[0] = _find_window_pid_by_caption(unique_tag)
                except Exception:
                    pass
                if spawned_pid[0] is None:
                    diff = _snapshot_process_pids(exe_name) - before_pids
                    if len(diff) == 1:
                        spawned_pid[0] = next(iter(diff))

                doc = app.Documents.Open(
                    str(src_path.resolve()),
                    ReadOnly=True,
                    AddToRecentFiles=False,
                    ConfirmConversions=False,
                )
                doc.ExportAsFixedFormat(
                    OutputFileName=str(out_pdf_path.resolve()),
                    ExportFormat=17,  # wdExportFormatPDF
                )

            elif ext in OFFICE_EXCEL_EXTENSIONS:
                app.Visible = False
                app.DisplayAlerts = False
                try:
                    _, pid = win32process.GetWindowThreadProcessId(int(app.Hwnd))
                    spawned_pid[0] = int(pid)
                except Exception:
                    diff = _snapshot_process_pids(exe_name) - before_pids
                    if len(diff) == 1:
                        spawned_pid[0] = next(iter(diff))

                doc = app.Workbooks.Open(
                    str(src_path.resolve()),
                    ReadOnly=True,
                    UpdateLinks=0,
                    AddToMru=False,
                )
                doc.ExportAsFixedFormat(
                    Type=0,  # xlTypePDF
                    Filename=str(out_pdf_path.resolve()),
                    Quality=0,
                    IncludeDocProperties=False,
                    IgnorePrintAreas=False,
                )

            elif ext in OFFICE_PPT_EXTENSIONS:
                try:
                    app.DisplayAlerts = 1  # ppAlertsNone
                except Exception:
                    pass
                diff = _snapshot_process_pids(exe_name) - before_pids
                if len(diff) == 1:
                    spawned_pid[0] = next(iter(diff))

                doc = app.Presentations.Open(
                    str(src_path.resolve()),
                    ReadOnly=True,
                    Untitled=False,
                    WithWindow=False,
                )
                doc.SaveAs(str(out_pdf_path.resolve()), 32)  # ppSaveAsPDF
        except BaseException as exc:
            worker_error[0] = exc
        finally:
            if doc is not None:
                try:
                    if ext in OFFICE_WORD_EXTENSIONS:
                        doc.Close(SaveChanges=0)
                    elif ext in OFFICE_EXCEL_EXTENSIONS:
                        doc.Close(SaveChanges=False)
                    else:
                        doc.Close()
                except Exception:
                    pass
            if app is not None:
                try:
                    if ext in OFFICE_WORD_EXTENSIONS:
                        app.Quit(SaveChanges=0)
                    else:
                        app.Quit()
                except Exception:
                    pass
            pythoncom.CoUninitialize()

    thread = threading.Thread(target=_com_worker, daemon=True)
    thread.start()
    thread.join(timeout=COM_CONVERSION_TIMEOUT_SECONDS)

    if thread.is_alive():
        target_pid = spawned_pid[0]
        if target_pid is None:
            diff = _snapshot_process_pids(exe_name) - before_pids
            if len(diff) == 1:
                target_pid = next(iter(diff))
        # Safety guard: NEVER kill pre-existing user Office PIDs
        if target_pid and target_pid not in before_pids:
            _kill_pid_safely(target_pid)
        raise ConversionError(
            f"Microsoft Office timed out after {COM_CONVERSION_TIMEOUT_SECONDS}s while converting {ext}."
        )

    if worker_error[0] is not None:
        raise ConversionError(f"Microsoft Office COM conversion failed: {worker_error[0]}")
    if not out_pdf_path.exists() or out_pdf_path.stat().st_size == 0:
        raise ConversionError("Microsoft Office did not produce a valid PDF output.")


def _convert_office_via_libreoffice(src_path: Path, out_pdf_path: Path) -> None:
    """Convert Office document via LibreOffice headless fallback."""
    soffice = find_libreoffice_exe()
    if not soffice:
        raise ConversionError(
            "Neither Microsoft Office nor LibreOffice is installed on Host PC."
        )

    out_dir = out_pdf_path.parent
    lo_profile = out_dir / f"lo_profile_{uuid.uuid4().hex[:8]}"
    lo_profile.mkdir(parents=True, exist_ok=True)
    profile_uri = lo_profile.resolve().as_uri()

    try:
        proc = subprocess.run(
            [
                soffice,
                f"-env:UserInstallation={profile_uri}",
                "--headless",
                "--norestore",
                "--nolockcheck",
                "--convert-to",
                "pdf",
                "--outdir",
                str(out_dir.resolve()),
                str(src_path.resolve()),
            ],
            capture_output=True,
            text=True,
            timeout=COM_CONVERSION_TIMEOUT_SECONDS,
            creationflags=_CREATE_NO_WINDOW,
        )
        if proc.returncode != 0:
            detail = proc.stderr.strip() or proc.stdout.strip() or "unknown error"
            raise ConversionError(f"LibreOffice conversion failed: {detail}")

        generated_pdf = out_dir / f"{src_path.stem}.pdf"
        if not generated_pdf.exists():
            raise ConversionError("LibreOffice produced no PDF file.")
        if generated_pdf.resolve() != out_pdf_path.resolve():
            generated_pdf.replace(out_pdf_path)
    except subprocess.TimeoutExpired as exc:
        raise ConversionError("LibreOffice headless conversion timed out.") from exc
    finally:
        shutil.rmtree(lo_profile, ignore_errors=True)


def _wrap_text_as_html(src_path: Path, html_path: Path) -> None:
    """Render UTF-8/Bangla-safe HTML wrapper for plain text files."""
    raw_bytes = src_path.read_bytes()
    text: str | None = None
    for enc in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            text = raw_bytes.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        text = raw_bytes.decode("utf-8", errors="replace")

    escaped = html.escape(text)
    html_doc = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<style>
  @page {{ size: A4; margin: 14mm; }}
  body {{
    font-family: "Segoe UI", "Nirmala UI", "Noto Sans Bengali", "Kalpurush", "Nikosh", "SutonnyMJ", "Siyam Rupali", "AdorshoLipi", "Mukti", Consolas, monospace;
    font-size: 11pt;
    line-height: 1.5;
    color: #111;
    white-space: pre-wrap;
    word-wrap: break-word;
    margin: 0;
  }}
</style>
</head>
<body>{escaped}</body>
</html>
"""
    html_path.write_text(html_doc, encoding="utf-8")


def _convert_text_fallback_pymupdf(src_path: Path, out_pdf_path: Path) -> None:
    """Fallback plain-text to A4 PDF using PyMuPDF if Edge is unavailable."""
    raw_bytes = src_path.read_bytes()
    text = raw_bytes.decode("utf-8-sig", errors="replace")
    doc = fitz.open()
    try:
        margin = 36.0
        page_w, page_h = 595.0, 842.0
        rect = fitz.Rect(margin, margin, page_w - margin, page_h - margin)
        lines = text.splitlines() or [""]
        chunk: list[str] = []
        max_lines_per_page = 52
        for line in lines:
            chunk.append(line)
            if len(chunk) >= max_lines_per_page:
                page = doc.new_page(width=page_w, height=page_h)
                page.insert_textbox(rect, "\n".join(chunk), fontsize=10, fontname="helv")
                chunk.clear()
        if chunk or doc.page_count == 0:
            page = doc.new_page(width=page_w, height=page_h)
            page.insert_textbox(rect, "\n".join(chunk), fontsize=10, fontname="helv")
        doc.save(out_pdf_path, deflate=True)
    finally:
        doc.close()


def _convert_web_via_edge(src_path: Path, out_pdf_path: Path, ext: str) -> None:
    """Convert HTML/MHTML/SVG/TXT to PDF using Microsoft Edge Headless."""
    edge_exe = find_edge_exe()
    tmp_html: Path | None = None
    target_input = src_path

    if ext == ".txt":
        tmp_html = out_pdf_path.parent / f"{uuid.uuid4().hex}.html"
        _wrap_text_as_html(src_path, tmp_html)
        target_input = tmp_html
        if not edge_exe:
            try:
                _convert_text_fallback_pymupdf(src_path, out_pdf_path)
                return
            finally:
                if tmp_html and tmp_html.exists():
                    tmp_html.unlink(missing_ok=True)

    if not edge_exe:
        if tmp_html and tmp_html.exists():
            tmp_html.unlink(missing_ok=True)
        raise ConversionError("Microsoft Edge was not found for web/HTML/SVG conversion.")

    edge_profile = out_pdf_path.parent / f"edge_profile_{uuid.uuid4().hex[:8]}"
    edge_profile.mkdir(parents=True, exist_ok=True)

    try:
        proc = subprocess.run(
            [
                edge_exe,
                "--headless",
                "--disable-gpu",
                "--no-first-run",
                f"--user-data-dir={edge_profile.resolve()}",
                "--no-pdf-header-footer",
                f"--print-to-pdf={out_pdf_path.resolve()}",
                target_input.resolve().as_uri(),
            ],
            capture_output=True,
            text=True,
            timeout=EDGE_CONVERSION_TIMEOUT_SECONDS,
            creationflags=_CREATE_NO_WINDOW,
        )
        if proc.returncode != 0 or not out_pdf_path.exists() or out_pdf_path.stat().st_size == 0:
            err = proc.stderr.strip() or proc.stdout.strip() or "Edge did not produce PDF"
            raise ConversionError(f"Edge headless conversion failed: {err}")
    except subprocess.TimeoutExpired as exc:
        raise ConversionError("Microsoft Edge headless conversion timed out.") from exc
    finally:
        if tmp_html and tmp_html.exists():
            tmp_html.unlink(missing_ok=True)
        shutil.rmtree(edge_profile, ignore_errors=True)


def convert_to_pdf(src_path: str | Path, out_pdf_path: str | Path) -> Path:
    """Normalize any supported file into a clean PDF at out_pdf_path."""
    src = Path(src_path)
    out_pdf = Path(out_pdf_path)
    out_pdf.parent.mkdir(parents=True, exist_ok=True)

    if not src.exists():
        raise ConversionError("Source file not found for conversion.")

    ext = src.suffix.lower()
    if ext in PDF_EXTENSIONS:
        _convert_pdf(src, out_pdf)
    elif ext in IMAGE_EXTENSIONS:
        _convert_image(src, out_pdf)
    elif ext in OFFICE_EXTENSIONS:
        com_err: Exception | None = None
        try:
            _convert_office_via_com(src, out_pdf, ext)
        except Exception as exc:
            com_err = exc
            try:
                _convert_office_via_libreoffice(src, out_pdf)
            except Exception as lo_exc:
                raise ConversionError(
                    f"Office conversion failed. MS Office error: {com_err}; LibreOffice fallback error: {lo_exc}"
                ) from lo_exc
    elif ext in WEB_TEXT_EXTENSIONS:
        _convert_web_via_edge(src, out_pdf, ext)
    else:
        raise ConversionError(f"Unsupported file format: {ext or '(no extension)'}")

    return out_pdf
