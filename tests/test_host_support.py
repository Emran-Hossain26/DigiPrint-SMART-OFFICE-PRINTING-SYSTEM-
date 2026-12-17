from __future__ import annotations

import time
from pathlib import Path

from fastapi.testclient import TestClient

from host.server import HostAppContext, create_app
from shared import telemetry, updater


def test_feedback_forwarded_with_install_id(tmp_path, monkeypatch):
    posted: list = []
    monkeypatch.setattr(telemetry, "load_console_settings", lambda: ("http://console", "key"))
    import httpx

    class Cl:
        def __init__(self, **kw): pass
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def post(self, url, json=None, headers=None):
            posted.append((url, json, headers))
            class R:
                status_code = 200
            return R()

    monkeypatch.setattr(httpx, "Client", Cl)
    # support module bound httpx.Client as default arg at import time -> patch the default too
    import host.support as sup
    ctx = HostAppContext(data_dir=tmp_path / "hd", enable_reaper=False)
    app = create_app(ctx)
    with TestClient(app) as c:
        r = c.post("/api/support/feedback", json={"kind": "bug", "message": "it crashed"})
        assert r.status_code == 200
        url, body, hdr = posted[-1]
        assert url == "http://console/api/v1/feedback" and hdr["X-Registration-Key"] == "key"
        assert body["message"] == "it crashed" and len(body["install_id"]) >= 16 and body["role"] == "host"
        assert "filename" not in str(body).lower()
        r = c.post("/api/support/register", json={"name": "A", "email": "a@x.com", "newsletter": True})
        assert r.status_code == 200 and posted[-1][1]["newsletter"] is True
        assert c.post("/api/support/feedback", json={"kind": "nope"}).status_code == 422


def test_support_not_configured(tmp_path, monkeypatch):
    monkeypatch.setattr(telemetry, "load_console_settings", lambda: ("", ""))
    ctx = HostAppContext(data_dir=tmp_path / "hd", enable_reaper=False)
    with TestClient(create_app(ctx)) as c:
        assert c.get("/api/support/config").json()["enabled"] is False
        assert c.post("/api/support/feedback", json={"kind": "feedback", "message": "x"}).status_code == 503
        u = c.get("/api/support/update").json()
        assert u["available"] is False


def test_update_install_flow(tmp_path, monkeypatch):
    info = {"version": "9.9.9", "notes": "n", "mandatory": False, "sha256": "x", "signature": "y",
            "download_url": "u", "key": "k", "size": 1}
    monkeypatch.setattr(updater, "check_update", lambda role, cur: info)
    launched = []
    monkeypatch.setattr(updater, "download_release", lambda i, role, **kw: tmp_path / "Setup.exe")
    monkeypatch.setattr(updater, "launch_installer", lambda p: launched.append(p) or True)
    import host.support as sup
    monkeypatch.setattr(sup.time, "sleep", lambda s: None)
    exits = []
    monkeypatch.setattr(sup.os, "_exit", lambda code: exits.append(code))
    ctx = HostAppContext(data_dir=tmp_path / "hd", enable_reaper=False)
    with TestClient(create_app(ctx)) as c:
        assert c.post("/api/support/update/install").status_code == 409  # nothing checked yet
        u = c.get("/api/support/update", params={"force": "true"}).json()
        assert u["available"] and u["version"] == "9.9.9"
        assert c.post("/api/support/update/install").status_code == 200
        for _ in range(50):
            if exits:
                break
            time.sleep(0.05)
    assert launched and exits == [0]


def test_update_failure_reported(tmp_path, monkeypatch):
    info = {"version": "9.9.9", "notes": "", "sha256": "x", "signature": "y", "download_url": "u", "key": "k"}
    monkeypatch.setattr(updater, "check_update", lambda role, cur: info)

    def boom(*a, **k):
        raise RuntimeError("Update signature is not valid. Update refused.")

    monkeypatch.setattr(updater, "download_release", boom)
    ctx = HostAppContext(data_dir=tmp_path / "hd", enable_reaper=False)
    with TestClient(create_app(ctx)) as c:
        c.get("/api/support/update", params={"force": "true"})
        c.post("/api/support/update/install")
        for _ in range(50):
            u = c.get("/api/support/update").json()
            if u["stage"] == "error":
                break
            time.sleep(0.05)
        assert u["stage"] == "error" and "signature" in u["error"]


def test_host_telemetry_toggle_endpoint(tmp_path, monkeypatch):
    monkeypatch.delenv("DIGIPRINT_TELEMETRY", raising=False)
    monkeypatch.setenv("DIGIPRINT_PRIVACY_FILE", str(tmp_path / "privacy.json"))
    ctx = HostAppContext(data_dir=tmp_path / "hd", enable_reaper=False)
    with TestClient(create_app(ctx)) as c:
        assert c.get("/api/support/telemetry").json() == {"enabled": True}
        assert c.post("/api/support/telemetry", json={"enabled": False}).json() == {"enabled": False}
        assert c.get("/api/support/telemetry").json() == {"enabled": False}
        assert c.post("/api/support/telemetry", json={"enabled": True}).json() == {"enabled": True}
