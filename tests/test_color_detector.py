"""Unit tests for smart color detection and dynamic range recalculation."""

from __future__ import annotations

from pathlib import Path

import pymupdf as fitz

from host.color_detector import analyze_pdf_color, evaluate_color_for_selection


def _create_test_pdf(path: Path) -> Path:
    doc = fitz.open()
    # Page 1: pure grayscale text & gray box
    p1 = doc.new_page(width=595, height=842)
    p1.insert_text((72, 100), "Page 1 - Pure Black and White HR Notice", fontsize=14, color=(0, 0, 0))
    p1.draw_rect(fitz.Rect(72, 140, 250, 200), color=(0.3, 0.3, 0.3), fill=(0.85, 0.85, 0.85))

    # Page 2: mostly B&W with a small blue signature/stamp (>= 500 px)
    p2 = doc.new_page(width=595, height=842)
    p2.insert_text((72, 100), "Page 2 - Contract with blue stamp", fontsize=14, color=(0, 0, 0))
    p2.draw_rect(fitz.Rect(400, 680, 460, 720), color=(0.0, 0.2, 0.9), fill=(0.05, 0.3, 0.95))

    # Page 3: near-gray noise within delta <= 18 threshold (must stay B&W)
    p3 = doc.new_page(width=595, height=842)
    p3.draw_rect(fitz.Rect(100, 100, 300, 300), color=(0.5, 0.51, 0.49), fill=(0.52, 0.50, 0.51))

    # Page 4: pure grayscale
    p4 = doc.new_page(width=595, height=842)
    p4.insert_text((72, 100), "Page 4 - Plain text page", fontsize=12, color=(0.1, 0.1, 0.1))

    # Page 5: red company logo
    p5 = doc.new_page(width=595, height=842)
    p5.draw_circle(fitz.Point(150, 150), 30, color=(0.9, 0.1, 0.1), fill=(0.9, 0.1, 0.1))

    # Page 6: pure grayscale
    p6 = doc.new_page(width=595, height=842)
    p6.insert_text((72, 100), "Page 6 - Appendix", fontsize=12, color=(0, 0, 0))

    doc.save(path)
    doc.close()
    return path


def test_color_detection_and_stamp_sensitivity(tmp_path: Path) -> None:
    pdf_path = _create_test_pdf(tmp_path / "sample.pdf")
    result = analyze_pdf_color(pdf_path)

    assert result["total_pages"] == 6
    assert result["is_color_doc"] is True
    assert result["color_pages"] == [2, 5]
    assert result["bw_pages"] == [1, 3, 4, 6]
    assert result["recommended_mode"] == "color"
    assert "2 of 6 pages" in result["summary"]


def test_pure_grayscale_pdf(tmp_path: Path) -> None:
    pdf_path = tmp_path / "bw_only.pdf"
    doc = fitz.open()
    for i in range(3):
        page = doc.new_page(width=595, height=842)
        page.insert_text((72, 100), f"Grayscale page {i + 1}", color=(0, 0, 0))
    doc.save(pdf_path)
    doc.close()

    result = analyze_pdf_color(pdf_path)
    assert result["is_color_doc"] is False
    assert result["color_pages"] == []
    assert result["bw_pages"] == [1, 2, 3]
    assert result["recommended_mode"] == "bw"


def test_dynamic_range_recalculation_and_ink_tip() -> None:
    color_pages = [2, 5]

    # Excluding color pages switches Auto -> B&W
    eval_bw = evaluate_color_for_selection(color_pages, [1, 3, 4, 6], requested_mode="auto")
    assert eval_bw["auto_target"] == "bw"
    assert eval_bw["effective_color_mode"] == "bw"
    assert eval_bw["color_decision_source"] == "auto-bw"
    assert eval_bw["ink_saving_tip"] == ""

    # Including 1 color page across >= 4 selected pages triggers ink-saving tip
    eval_tip = evaluate_color_for_selection(color_pages, [1, 2, 3, 4], requested_mode="auto")
    assert eval_tip["auto_target"] == "color"
    assert eval_tip["effective_color_mode"] == "color"
    assert eval_tip["color_decision_source"] == "auto-color"
    assert "Only Page 2 has color" in eval_tip["ink_saving_tip"]

    # Manual override B&W
    eval_manual = evaluate_color_for_selection(color_pages, [1, 2, 3, 4, 5], requested_mode="bw")
    assert eval_manual["effective_color_mode"] == "bw"
    assert eval_manual["color_decision_source"] == "manual-bw"
