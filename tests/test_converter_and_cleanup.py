"""Tests for document conversion, cleanup reaper, and printer dry-run service."""

from __future__ import annotations

import os
import time
from pathlib import Path

import pymupdf as fitz
from PIL import Image

from host.cleanup import TempReaper, wipe_directory_contents
from host.converter import convert_to_pdf
from host.printer_service import PrinterService, interpret_printer_status


def test_convert_image_and_multipage_tiff(tmp_path: Path) -> None:
    # PNG with RGBA transparency
    png_path = tmp_path / "logo.png"
    img = Image.new("RGBA", (300, 200), (255, 0, 0, 128))
    img.save(png_path)

    out_png_pdf = convert_to_pdf(png_path, tmp_path / "out_png.pdf")
    with fitz.open(out_png_pdf) as doc:
        assert doc.page_count == 1

    # Multi-page TIFF
    tiff_path = tmp_path / "scan.tif"
    f1 = Image.new("RGB", (400, 600), (255, 255, 255))
    f2 = Image.new("RGB", (400, 600), (200, 200, 200))
    f1.save(tiff_path, save_all=True, append_images=[f2])

    out_tiff_pdf = convert_to_pdf(tiff_path, tmp_path / "out_tiff.pdf")
    with fitz.open(out_tiff_pdf) as doc:
        assert doc.page_count == 2


def test_convert_utf8_bangla_txt(tmp_path: Path) -> None:
    txt_path = tmp_path / "notice.txt"
    txt_path.write_text("DigiPrint Test\nঅফিস নোটিশ: প্রিন্ট টেস্ট", encoding="utf-8")
    out_pdf = convert_to_pdf(txt_path, tmp_path / "out_txt.pdf")
    with fitz.open(out_pdf) as doc:
        assert doc.page_count >= 1


def test_temp_reaper_and_wipe(tmp_path: Path) -> None:
    temp_dir = tmp_path / "temp"
    old_job = temp_dir / "old_job"
    fresh_job = temp_dir / "fresh_job"
    old_job.mkdir(parents=True)
    fresh_job.mkdir(parents=True)
    (old_job / "doc.pdf").write_bytes(b"%PDF-1.4")
    (fresh_job / "doc.pdf").write_bytes(b"%PDF-1.4")

    now = time.time()
    os.utime(old_job, (now - 700, now - 700))
    os.utime(fresh_job, (now - 10, now - 10))

    reaper = TempReaper(temp_dir, max_age_seconds=600)
    removed = reaper.reap_once(now=now)
    assert removed == 1
    assert not old_job.exists()
    assert fresh_job.exists()

    wipe_directory_contents(temp_dir)
    assert list(temp_dir.iterdir()) == []


def test_printer_service_dry_run_and_sumatra_args(tmp_path: Path) -> None:
    baked = tmp_path / "baked.pdf"
    doc = fitz.open()
    doc.new_page(width=595, height=842)
    doc.save(baked)
    doc.close()

    svc = PrinterService(dry_run_dir=tmp_path / "dry_run")
    res = svc.print_pdf(
        baked,
        "Epson_L3210_BW",
        copies=3,
        collate=False,
        dry_run=True,
        job_id="abc123",
    )
    assert res.dry_run is True
    assert res.dry_run_file is not None
    assert Path(res.dry_run_file).exists()

    args = svc.build_sumatra_args(
        Path("SumatraPDF.exe"),
        "Epson_L3210_Color",
        baked,
        copies=2,
        collate=True,
    )
    assert args == [
        "SumatraPDF.exe",
        "-silent",
        "-print-to",
        "Epson_L3210_Color",
        "-print-settings",
        "2x,collate,noscale",
        str(baked),
    ]

    status_ready = interpret_printer_status(0, jobs_pending=0)
    assert status_ready["is_ready"] is True
    assert status_ready["state"] == "Ready"

    status_paper_out = interpret_printer_status(0x00000010, jobs_pending=1)
    assert status_paper_out["is_ready"] is False
    assert status_paper_out["state"] == "Paper Out"
