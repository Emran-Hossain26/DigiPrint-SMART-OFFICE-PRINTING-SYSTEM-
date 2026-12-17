"""Smart per-page and document-level Color vs B&W detector using PyMuPDF + NumPy."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pymupdf as fitz  # PyMuPDF
import numpy as np

from shared.constants import (
    COLOR_DELTA_THRESHOLD,
    COLOR_MAX_SIDE_PX,
    COLOR_PIXEL_COUNT_THRESHOLD,
    COLOR_PIXEL_RATIO_THRESHOLD,
    COLOR_RENDER_DPI,
)


def _format_page_list(pages: list[int], max_items: int = 8) -> str:
    if not pages:
        return ""
    if len(pages) <= max_items:
        return ", ".join(str(p) for p in pages)
    head = ", ".join(str(p) for p in pages[:max_items])
    return f"{head}, +{len(pages) - max_items} more"


def evaluate_color_for_selection(
    color_pages: list[int],
    selected_pages: list[int],
    requested_mode: str = "auto",
) -> dict[str, Any]:
    """Resolve effective color mode, decision source, and ink-saving tip for a page selection."""
    color_set = set(color_pages)
    selected_color_pages = [p for p in selected_pages if p in color_set]
    auto_target = "color" if selected_color_pages else "bw"

    mode = (requested_mode or "auto").strip().lower()
    if mode not in ("auto", "color", "bw"):
        mode = "auto"

    if mode == "auto":
        effective = auto_target
        source = f"auto-{effective}"
    elif mode == "color":
        effective = "color"
        source = "manual-color"
    else:
        effective = "bw"
        source = "manual-bw"

    ink_saving_tip = ""
    if len(selected_pages) >= 4 and 1 <= len(selected_color_pages) <= 2:
        page_label = (
            f"Page {selected_color_pages[0]}"
            if len(selected_color_pages) == 1
            else f"Pages {', '.join(str(p) for p in selected_color_pages)}"
        )
        ink_saving_tip = (
            f"Only {page_label} has color — switch to B&W to save color ink if color isn't needed."
        )

    return {
        "requested_mode": mode,
        "auto_target": auto_target,
        "effective_color_mode": effective,
        "color_decision_source": source,
        "selected_color_pages": selected_color_pages,
        "ink_saving_tip": ink_saving_tip,
    }


def analyze_pdf_color(
    pdf_path: str | Path,
    *,
    delta_threshold: int = COLOR_DELTA_THRESHOLD,
    ratio_threshold: float = COLOR_PIXEL_RATIO_THRESHOLD,
    count_threshold: int = COLOR_PIXEL_COUNT_THRESHOLD,
) -> dict[str, Any]:
    """Analyze every PDF page in-memory for chromatic content without persisting pixel buffers."""
    path = Path(pdf_path)
    color_pages: list[int] = []
    bw_pages: list[int] = []
    page_details: list[dict[str, Any]] = []

    with fitz.open(path) as doc:
        total_pages = doc.page_count
        for idx in range(total_pages):
            page_num = idx + 1
            page = doc.load_page(idx)
            rect = page.rect

            base_scale = COLOR_RENDER_DPI / 72.0
            longest_pt = max(float(rect.width), float(rect.height), 1.0)
            scale = min(base_scale, COLOR_MAX_SIDE_PX / longest_pt)
            scale = max(scale, 0.05)

            pix = page.get_pixmap(
                matrix=fitz.Matrix(scale, scale),
                colorspace=fitz.csRGB,
                alpha=False,
            )

            rgb = np.frombuffer(pix.samples, dtype=np.uint8).reshape(
                pix.height, pix.width, 3
            ).astype(np.int16)

            r_ch = rgb[:, :, 0]
            g_ch = rgb[:, :, 1]
            b_ch = rgb[:, :, 2]
            delta = np.maximum(
                np.maximum(np.abs(r_ch - g_ch), np.abs(g_ch - b_ch)),
                np.abs(r_ch - b_ch),
            )

            color_pixels = int(np.count_nonzero(delta > delta_threshold))
            total_pixels = max(1, pix.width * pix.height)
            color_ratio = color_pixels / total_pixels
            is_color = (color_ratio >= ratio_threshold) or (
                color_pixels >= count_threshold
            )

            if is_color:
                color_pages.append(page_num)
            else:
                bw_pages.append(page_num)

            page_details.append(
                {
                    "page": page_num,
                    "width_pt": round(float(rect.width), 2),
                    "height_pt": round(float(rect.height), 2),
                    "orientation": "landscape" if rect.width > rect.height else "portrait",
                    "is_color": is_color,
                    "color_pixel_count": color_pixels,
                    "color_pixel_ratio": round(color_ratio, 6),
                }
            )

    is_color_doc = len(color_pages) > 0
    recommended_mode = "color" if is_color_doc else "bw"
    if is_color_doc:
        summary = (
            f"Color detected on {len(color_pages)} of {total_pages} pages "
            f"(Pages {_format_page_list(color_pages)})"
        )
    else:
        summary = f"All {total_pages} pages are Black & White (Grayscale)"

    return {
        "total_pages": total_pages,
        "is_color_doc": is_color_doc,
        "color_pages": color_pages,
        "bw_pages": bw_pages,
        "recommended_mode": recommended_mode,
        "summary": summary,
        "pages": page_details,
    }
