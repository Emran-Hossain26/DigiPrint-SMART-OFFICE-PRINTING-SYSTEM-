"""Integration tests for FastAPI Host Server: auth, lockout, upload, preview, isolation, print, and redaction."""

from __future__ import annotations

import time
from pathlib import Path

import pymupdf as fitz
from fastapi.testclient import TestClient

from host.server import HostAppContext, create_app
from shared.constants import REDACTED_FILENAME


def _make_sample_pdf_bytes() -> bytes:
    doc = fitz.open()
    p1 = doc.new_page(width=595, height=842)
    p1.insert_text((72, 100), "Page 1 Grayscale", color=(0, 0, 0))
    p2 = doc.new_page(width=595, height=842)
    p2.draw_rect(fitz.Rect(100, 100, 220, 220), color=(0.9, 0.1, 0.1), fill=(0.9, 0.1, 0.1))
    p3 = doc.new_page(width=595, height=842)
    p3.insert_text((72, 100), "Page 3 Grayscale", color=(0, 0, 0))
    p4 = doc.new_page(width=595, height=842)
    p4.insert_text((72, 100), "Page 4 Grayscale", color=(0, 0, 0))
    data = doc.tobytes()
    doc.close()
    return data


def test_health_auth_lockout_and_ui_routes(tmp_path: Path) -> None:
    ctx = HostAppContext(data_dir=tmp_path / "host_data", enable_reaper=False)
    ctx.config_mgr.set_credentials("hrprint", "EmranPass99")
    ctx.config_mgr.update(dry_run=True, color_queue="Epson_Color", bw_queue="Epson_BW")

    app = create_app(ctx)
    with TestClient(app) as client:
        # Minimal public health check
        health = client.get("/api/health")
        assert health.status_code == 200
        assert health.json() == {"app": "DigiPrint", "status": "ok"}

        # Protected endpoints reject unauthenticated access
        assert client.get("/api/test").status_code == 401

        # HTML UIs serve cleanly
        assert client.get("/").status_code == 200
        assert "DigiPrint" in client.get("/").text
        assert "DIGISHEBA BD" in client.get("/").text
        assert client.get("/host").status_code == 200
        assert "DigiPrint — Host Console" in client.get("/host").text

        # 5 failed logins trigger HTTP 429 lockout
        for _ in range(4):
            r = client.post("/api/auth/login", json={"username": "hrprint", "password": "wrong"})
            assert r.status_code == 401
        r_lock = client.post("/api/auth/login", json={"username": "hrprint", "password": "wrong"})
        assert r_lock.status_code == 429

        # Even valid password is blocked during lockout
        r_blocked = client.post("/api/auth/login", json={"username": "hrprint", "password": "EmranPass99"})
        assert r_blocked.status_code == 429


def test_upload_preview_isolation_print_and_redaction(tmp_path: Path) -> None:
    ctx = HostAppContext(data_dir=tmp_path / "host_data", enable_reaper=False)
    ctx.config_mgr.set_credentials("hrprint", "EmranPass99")
    ctx.config_mgr.update(dry_run=True, color_queue="Epson_Color", bw_queue="Epson_BW")

    app = create_app(ctx)
    with TestClient(app) as client:
        login_a = client.post(
            "/api/auth/login",
            json={"username": "hrprint", "password": "EmranPass99", "client_name": "Rina"},
        )
        assert login_a.status_code == 200
        token_a = login_a.json()["token"]
        headers_a = {"Authorization": f"Bearer {token_a}"}

        login_b = client.post(
            "/api/auth/login",
            json={"username": "hrprint", "password": "EmranPass99", "client_name": "Hasan"},
        )
        token_b = login_b.json()["token"]
        headers_b = {"Authorization": f"Bearer {token_b}"}

        # Connection test check
        test_resp = client.get("/api/test", headers=headers_a)
        assert test_resp.status_code == 200
        assert test_resp.json()["auth_ok"] is True

        # Upload PDF with confidential filename
        secret_filename = "Confidential_Termination_Notice_2026.pdf"
        pdf_bytes = _make_sample_pdf_bytes()
        up_resp = client.post(
            "/api/upload",
            headers=headers_a,
            files={"file": (secret_filename, pdf_bytes, "application/pdf")},
        )
        assert up_resp.status_code == 200
        up_data = up_resp.json()
        job_id = up_data["job_id"]
        assert up_data["analysis"]["total_pages"] == 4
        assert up_data["analysis"]["color_pages"] == [2]

        # Job isolation: User B cannot view, preview, or print User A's job
        assert client.get(f"/api/jobs/{job_id}", headers=headers_b).status_code == 403
        assert client.get(f"/api/jobs/{job_id}/preview/1", headers=headers_b).status_code == 403
        assert client.post(f"/api/jobs/{job_id}/print", headers=headers_b, json={}).status_code == 403

        # User A fetches preview PNG
        prev_resp = client.get(f"/api/jobs/{job_id}/preview/2", headers=headers_a)
        assert prev_resp.status_code == 200
        assert prev_resp.headers["content-type"] == "image/png"
        assert prev_resp.content[:8] == b"\x89PNG\r\n\x1a\n"

        # Print pages 1, 3, 4 (excluding page 2) with Auto -> must resolve to auto-bw
        print_resp = client.post(
            f"/api/jobs/{job_id}/print",
            headers=headers_a,
            json={
                "paper_size": "A4",
                "color_mode": "auto",
                "copies": 2,
                "collate": True,
                "page_range": "1, 3-4",
                "odd_even": "all",
                "orientation": "auto",
                "margin_mode": "narrow",
                "scale_mode": "fit",
            },
        )
        assert print_resp.status_code == 200
        pdata = print_resp.json()
        assert pdata["effective_color_mode"] == "bw"
        assert pdata["color_decision_source"] == "auto-bw"
        assert pdata["queue_name"] == "Epson_BW"
        assert pdata["total_sheets"] == 6
        assert pdata["dry_run"] is True

        # Verify CSV & App logs never contain original filename
        csv_text = ctx.print_logger.csv_path.read_text(encoding="utf-8")
        app_text = ctx.app_logger.log_path.read_text(encoding="utf-8")
        assert secret_filename not in csv_text
        assert "Termination_Notice" not in csv_text
        assert REDACTED_FILENAME in csv_text
        assert secret_filename not in app_text
        assert "Termination_Notice" not in app_text

        # Verify dry-run artifact was produced
        dry_files = list(ctx.config_mgr.dry_run_dir.glob("dryrun_*.pdf"))
        assert len(dry_files) == 1

        # Host state API works on loopback
        host_state = client.get("/api/host/state")
        assert host_state.status_code == 200
        assert host_state.json()["recent_prints"][0]["filename"] == REDACTED_FILENAME

