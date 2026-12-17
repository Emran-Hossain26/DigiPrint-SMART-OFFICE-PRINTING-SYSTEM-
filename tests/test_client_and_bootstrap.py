"""Tests for Client DPAPI config store, 3-step connection tester, and one-time auth bootstrap."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from client.config_store import ClientConfig, ClientConfigStore
from client.connection_tester import run_connection_test
from host.server import HostAppContext, create_app


def test_client_config_store_dpapi_no_plaintext(tmp_path: Path) -> None:
    pytest.importorskip("win32crypt")
    store = ClientConfigStore(data_dir=tmp_path / "client_cfg")
    assert store.exists() is False

    secret = "HRClientPass!2026"
    store.save(
        ClientConfig(
            host="192.168.100.3",
            port=5050,
            username="hrprint",
            password=secret,
            client_name="Rina",
        )
    )
    assert store.exists() is True

    raw_text = store.config_path.read_text(encoding="utf-8")
    assert secret not in raw_text
    assert "encrypted_password" in raw_text

    loaded = store.load()
    assert loaded.host == "192.168.100.3"
    assert loaded.port == 5050
    assert loaded.username == "hrprint"
    assert loaded.password == secret
    assert loaded.client_name == "Rina"


def test_connection_tester_3_steps() -> None:
    def _mock_live(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/health":
            return httpx.Response(200, json={"app": "DigiPrint", "status": "ok"})
        if request.url.path == "/api/auth/login":
            body = json.loads(request.content.decode("utf-8"))
            if body.get("password") != "goodpass":
                return httpx.Response(401, json={"detail": "Invalid username or password."})
            return httpx.Response(200, json={"token": "tok123", "username": "hrprint", "client_name": "Rina"})
        if request.url.path == "/api/test":
            return httpx.Response(
                200,
                json={
                    "app": "DigiPrint",
                    "reachable": True,
                    "auth_ok": True,
                    "printer": {"is_ready": True, "headline": "Epson L3210 Ready"},
                },
            )
        return httpx.Response(404)

    res_ok = run_connection_test(
        "192.168.100.3",
        5050,
        "hrprint",
        "goodpass",
        "Rina",
        transport=httpx.MockTransport(_mock_live),
    )
    assert res_ok["live"] is True
    assert res_ok["badge"] == "GREEN / LIVE"
    assert res_ok["steps"]["reachable"]["ok"] is True
    assert res_ok["steps"]["auth"]["ok"] is True
    assert res_ok["steps"]["printer"]["ok"] is True

    res_bad_auth = run_connection_test(
        "192.168.100.3",
        5050,
        "hrprint",
        "wrongpass",
        "Rina",
        transport=httpx.MockTransport(_mock_live),
    )
    assert res_bad_auth["live"] is False
    assert res_bad_auth["badge"] == "RED / OFFLINE"
    assert res_bad_auth["steps"]["reachable"]["ok"] is True
    assert res_bad_auth["steps"]["auth"]["ok"] is False


def test_one_time_bootstrap_exchange(tmp_path: Path) -> None:
    ctx = HostAppContext(data_dir=tmp_path / "host_data", enable_reaper=False)
    ctx.config_mgr.set_credentials("hrprint", "EmranPass99")
    app = create_app(ctx)

    with TestClient(app) as client:
        login = client.post(
            "/api/auth/login",
            json={"username": "hrprint", "password": "EmranPass99", "client_name": "Rina"},
        )
        token = login.json()["token"]

        boot = client.post("/api/auth/bootstrap", headers={"Authorization": f"Bearer {token}"})
        assert boot.status_code == 200
        code = boot.json()["code"]

        ex1 = client.post("/api/auth/exchange", json={"code": code})
        assert ex1.status_code == 200
        assert ex1.json()["token"] == token

        # One-time code cannot be reused
        ex2 = client.post("/api/auth/exchange", json={"code": code})
        assert ex2.status_code == 401
