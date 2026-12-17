"""Unit tests for PDF range parsing and page baking (A4/Legal/margins/scaling)."""

from __future__ import annotations

from pathlib import Path

import pymupdf as fitz
import pytest

from host.pdf_processor import PrintBakeOptions, bake_print_pdf, parse_page_range


def _make_source_pdf(path: Path, count: int = 5) -> Path:
    doc = fitz.open()
    for idx in range(count):
        # Mix portrait and landscape pages
        if idx == 2:
            p = doc.new_page(width=792, height=612)
        else:
            p = doc.new_page(width=612, height=792)
        p.insert_text((72, 100), f"Source Page {idx + 1}", fontsize=16)
    doc.save(path)
    doc.close()
    return path


def test_parse_page_range_and_odd_even() -> None:
    assert parse_page_range("all", 5) == [1, 2, 3, 4, 5]
    assert parse_page_range("1-3, 5", 5) == [1, 2, 3, 5]
    assert parse_page_range("1-5", 5, odd_even="odd") == [1, 3, 5]
    assert parse_page_range("1-5", 5, odd_even="even") == [2, 4]

    with pytest.raises(ValueError):
        parse_page_range("1-9", 5)
    with pytest.raises(ValueError):
        parse_page_range("4-2", 5)
    with pytest.raises(ValueError):
        parse_page_range("2", 5, odd_even="odd")


def test_bake_a4_legal_margins_and_orientation(tmp_path: Path) -> None:
    src = _make_source_pdf(tmp_path / "src.pdf", count=5)

    # A4 portrait with custom range & odd filter
    out_a4 = tmp_path / "out_a4.pdf"
    res_a4 = bake_print_pdf(
        src,
        out_a4,
        PrintBakeOptions(
            paper_size="A4",
            page_range="1-4",
            odd_even="odd",
            orientation="portrait",
            margin_mode="narrow",
            scale_mode="fit",
        ),
    )
    assert res_a4.selected_pages == [1, 3]
    assert res_a4.output_page_count == 2
    assert res_a4.margin_mm == pytest.approx(6.35)

    with fitz.open(out_a4) as doc:
        assert doc.page_count == 2
        for page in doc:
            assert page.rect.width == pytest.approx(595.0, abs=0.5)
            assert page.rect.height == pytest.approx(842.0, abs=0.5)

    # Legal landscape with actual 100% scale & custom margin
    out_legal = tmp_path / "out_legal.pdf"
    res_legal = bake_print_pdf(
        src,
        out_legal,
        PrintBakeOptions(
            paper_size="Legal",
            page_range="2, 5",
            orientation="landscape",
            margin_mode="custom",
            margin_mm=10.0,
            scale_mode="actual",
        ),
    )
    assert res_legal.selected_pages == [2, 5]
    with fitz.open(out_legal) as doc:
        assert doc.page_count == 2
        for page in doc:
            assert page.rect.width == pytest.approx(1008.0, abs=0.5)
            assert page.rect.height == pytest.approx(612.0, abs=0.5)
