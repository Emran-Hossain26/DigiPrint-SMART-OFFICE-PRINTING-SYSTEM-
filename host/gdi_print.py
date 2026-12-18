"""Fallback printing through Windows' own print system (GDI), used when SumatraPDF cannot print.

Network-shared printers (\\\\server\\printer), some drivers and locked-down PCs can make SumatraPDF fail with only
"exit code 1". This renders each page with PyMuPDF and sends it to the printer with the same API Notepad/Word use.
The chosen queue's own driver defaults apply, so the dual Color / Grayscale queues still behave correctly.
"""

from __future__ import annotations

from pathlib import Path


class GdiPrintError(RuntimeError):
    pass


def print_pdf_gdi(
    pdf_path: str | Path,
    printer_name: str,
    *,
    copies: int = 1,
    collate: bool = True,
    output_file: str | None = None,
    max_dpi: int = 300,
) -> int:
    """Print every page of `pdf_path`; returns the number of physical pages sent."""
    try:
        import fitz  # PyMuPDF
        import win32con
        import win32ui
        from PIL import Image, ImageWin
    except Exception as exc:  # pragma: no cover - missing optional modules
        raise GdiPrintError(f"Windows print modules unavailable: {exc}") from exc

    copies = max(1, min(99, int(copies)))
    try:
        doc = fitz.open(str(pdf_path))
    except Exception as exc:
        raise GdiPrintError(f"Cannot open the document: {exc}") from exc
    if doc.page_count == 0:
        raise GdiPrintError("The document has no pages.")

    dc = win32ui.CreateDC()
    try:
        dc.CreatePrinterDC(printer_name)
    except Exception as exc:
        raise GdiPrintError(f"Windows could not open printer '{printer_name}': {exc}") from exc

    sent = 0
    try:
        page_w = dc.GetDeviceCaps(win32con.HORZRES)
        page_h = dc.GetDeviceCaps(win32con.VERTRES)
        dpi_x = dc.GetDeviceCaps(win32con.LOGPIXELSX) or 300
        dpi = max(96, min(max_dpi, int(dpi_x)))

        order = (
            [i for _ in range(copies) for i in range(doc.page_count)]
            if collate
            else [i for i in range(doc.page_count) for _ in range(copies)]
        )

        dc.StartDoc("DigiPrint", output_file) if output_file else dc.StartDoc("DigiPrint")
        cache: dict[int, Image.Image] = {}
        for idx in order:
            if idx not in cache:
                pix = doc[idx].get_pixmap(dpi=dpi, alpha=False)
                img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
                if (img.width > img.height) != (page_w > page_h):
                    img = img.rotate(90, expand=True)  # landscape page on portrait paper (or the reverse)
                cache[idx] = img
            img = cache[idx]
            scale = min(page_w / img.width, page_h / img.height)
            w, h = int(img.width * scale), int(img.height * scale)
            x, y = (page_w - w) // 2, (page_h - h) // 2
            dc.StartPage()
            ImageWin.Dib(img).draw(dc.GetHandleOutput(), (x, y, x + w, y + h))
            dc.EndPage()
            sent += 1
        dc.EndDoc()
        return sent
    except GdiPrintError:
        raise
    except Exception as exc:
        try:
            dc.AbortDoc()
        except Exception:
            pass
        raise GdiPrintError(f"Windows printing failed: {exc}") from exc
    finally:
        try:
            dc.DeleteDC()
        except Exception:
            pass
        doc.close()
