"""PDF pre-processor that bakes page ranges, orientation, paper size, margins, and scaling."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pymupdf as fitz  # PyMuPDF

from shared.constants import (
    MARGIN_PRESETS_MM,
    MM_TO_PT,
    PAPER_SIZES_PT,
    PAPER_SIZE_ALIASES,
)


@dataclass(frozen=True)
class PrintBakeOptions:
    """Normalized print layout options."""

    paper_size: str = "A4"
    page_range: str = "all"
    odd_even: str = "all"
    orientation: str = "auto"
    margin_mode: str = "normal"
    margin_mm: float = 12.7
    scale_mode: str = "fit"


@dataclass(frozen=True)
class BakeResult:
    """Metadata produced after baking a print-ready PDF."""

    output_pdf_path: Path
    selected_pages: list[int]
    output_page_count: int
    paper_size: str
    margin_mm: float


def normalize_paper_size(paper_size: str | None) -> str:
    """Normalize paper size labels into canonical key."""
    raw = (paper_size or "A4").strip()
    key = PAPER_SIZE_ALIASES.get(raw.lower())
    if key:
        return key
    if raw in PAPER_SIZES_PT or raw == "Match Original":
        return raw
    raise ValueError(f"Unsupported paper size: {paper_size}")


def resolve_margin_mm(margin_mode: str | None, custom_mm: float | None = None) -> float:
    """Resolve effective margin in millimeters."""
    mode = (margin_mode or "normal").strip().lower()
    if mode in MARGIN_PRESETS_MM:
        return MARGIN_PRESETS_MM[mode]
    if mode == "custom":
        val = float(custom_mm if custom_mm is not None else 0.0)
        if val < 0 or val > 60:
            raise ValueError("Custom margin must be between 0 mm and 60 mm.")
        return val
    raise ValueError(f"Unsupported margin mode: {margin_mode}")


def parse_page_range(
    range_expr: str | None,
    total_pages: int,
    odd_even: str = "all",
) -> list[int]:
    """Parse 1-based page range expressions (e.g. '1-3, 5') and filter odd/even."""
    if total_pages < 1:
        raise ValueError("Document has no pages.")

    expr = (range_expr or "all").strip().lower()
    if expr in ("", "all"):
        pages = list(range(1, total_pages + 1))
    else:
        seen: set[int] = set()
        pages = []
        for token in expr.split(","):
            part = token.strip()
            if not part:
                raise ValueError(f"Invalid empty token in page range: '{range_expr}'")
            if "-" in part:
                bounds = part.split("-")
                if len(bounds) != 2 or not bounds[0].strip().isdigit() or not bounds[1].strip().isdigit():
                    raise ValueError(f"Invalid range segment: '{part}'")
                start = int(bounds[0].strip())
                end = int(bounds[1].strip())
                if start > end:
                    raise ValueError(f"Start page cannot exceed end page in '{part}'.")
                if start < 1 or end > total_pages:
                    raise ValueError(
                        f"Page range '{part}' is out of bounds (1-{total_pages})."
                    )
                for p in range(start, end + 1):
                    if p not in seen:
                        seen.add(p)
                        pages.append(p)
            else:
                if not part.isdigit():
                    raise ValueError(f"Invalid page number: '{part}'")
                p = int(part)
                if p < 1 or p > total_pages:
                    raise ValueError(f"Page {p} is out of bounds (1-{total_pages}).")
                if p not in seen:
                    seen.add(p)
                    pages.append(p)

    parity = (odd_even or "all").strip().lower()
    if parity == "odd":
        pages = [p for p in pages if p % 2 == 1]
    elif parity == "even":
        pages = [p for p in pages if p % 2 == 0]
    elif parity != "all":
        raise ValueError(f"Invalid odd/even filter: {odd_even}")

    if not pages:
        raise ValueError("No pages match the selected page range and odd/even filter.")
    return pages


def _resolve_target_dimensions(
    paper_size: str,
    src_rect: fitz.Rect,
    orientation: str,
) -> tuple[float, float]:
    if paper_size == "Match Original":
        base_w, base_h = float(src_rect.width), float(src_rect.height)
    else:
        base_w, base_h = PAPER_SIZES_PT[paper_size]

    orient = (orientation or "auto").strip().lower()
    if orient == "auto":
        is_src_landscape = src_rect.width > src_rect.height
        return (
            (max(base_w, base_h), min(base_w, base_h))
            if is_src_landscape
            else (min(base_w, base_h), max(base_w, base_h))
        )
    if orient == "portrait":
        return min(base_w, base_h), max(base_w, base_h)
    if orient == "landscape":
        return max(base_w, base_h), min(base_w, base_h)
    raise ValueError(f"Unsupported orientation: {orientation}")


def bake_print_pdf(
    source_pdf_path: str | Path,
    output_pdf_path: str | Path,
    options: PrintBakeOptions | None = None,
) -> BakeResult:
    """Bake page range, paper size, orientation, margins, and scaling into output_pdf_path."""
    opts = options or PrintBakeOptions()
    src_path = Path(source_pdf_path)
    out_path = Path(output_pdf_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    paper_size = normalize_paper_size(opts.paper_size)
    margin_mm = resolve_margin_mm(opts.margin_mode, opts.margin_mm)
    margin_pt = margin_mm * MM_TO_PT
    scale_mode = (opts.scale_mode or "fit").strip().lower()
    if scale_mode not in ("fit", "actual"):
        raise ValueError(f"Unsupported scale mode: {opts.scale_mode}")

    with fitz.open(src_path) as src_doc:
        selected_pages = parse_page_range(
            opts.page_range,
            src_doc.page_count,
            odd_even=opts.odd_even,
        )

        out_doc = fitz.open()
        try:
            for page_num in selected_pages:
                src_idx = page_num - 1
                src_page = src_doc.load_page(src_idx)
                src_rect = src_page.rect

                target_w, target_h = _resolve_target_dimensions(
                    paper_size, src_rect, opts.orientation
                )
                if margin_pt * 2.0 >= min(target_w, target_h) - 10.0:
                    raise ValueError("Selected margin is too large for this paper size.")

                printable_rect = fitz.Rect(
                    margin_pt,
                    margin_pt,
                    target_w - margin_pt,
                    target_h - margin_pt,
                )
                new_page = out_doc.new_page(width=target_w, height=target_h)

                if scale_mode == "fit":
                    new_page.show_pdf_page(
                        printable_rect,
                        src_doc,
                        src_idx,
                        keep_proportion=True,
                    )
                else:
                    # Actual Size (100%): place 1:1 centered inside printable_rect and clip overflow
                    pw = printable_rect.width
                    ph = printable_rect.height
                    sw = float(src_rect.width)
                    sh = float(src_rect.height)

                    draw_w = min(sw, pw)
                    draw_h = min(sh, ph)

                    tx0 = printable_rect.x0 + (pw - draw_w) / 2.0
                    ty0 = printable_rect.y0 + (ph - draw_h) / 2.0
                    target_rect = fitz.Rect(tx0, ty0, tx0 + draw_w, ty0 + draw_h)

                    sx0 = src_rect.x0 + (sw - draw_w) / 2.0
                    sy0 = src_rect.y0 + (sh - draw_h) / 2.0
                    clip_rect = fitz.Rect(sx0, sy0, sx0 + draw_w, sy0 + draw_h)

                    new_page.show_pdf_page(
                        target_rect,
                        src_doc,
                        src_idx,
                        keep_proportion=False,
                        clip=clip_rect,
                    )

            out_doc.save(out_path, deflate=True)
        finally:
            out_doc.close()

    return BakeResult(
        output_pdf_path=out_path,
        selected_pages=selected_pages,
        output_page_count=len(selected_pages),
        paper_size=paper_size,
        margin_mm=margin_mm,
    )
