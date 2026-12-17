"""Tests for the dual queue setup (Color + Grayscale) for any Host printer, with PowerShell fully mocked."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

import host.queue_setup as qs
from host.server import HostAppContext, create_app

_PRINTERS = [
    {"name": "EPSON L3210 Series", "driver": "EPSON L3210 Series", "port": "USB001"},
    {"name": "HP LaserJet Pro", "driver": "HP Universal Printing PCL 6", "port": "IP_192.168.1.20"},
    {"name": "Microsoft Print to PDF", "driver": "Microsoft Print To PDF", "port": "PORTPROMPT:"},
    {"name": "Microsoft XPS Document Writer", "driver": "Microsoft XPS Document Writer v4", "port": "PORTPROMPT:"},
    {"name": "EPSON_L3210_Series_BW", "driver": "EPSON L3210 Series", "port": "USB001"},
]


def test_derive_names_are_safe_and_generic() -> None:
    assert qs.derive_queue_names("HP LaserJet Pro") == ("HP_LaserJet_Pro_Color", "HP_LaserJet_Pro_BW")
    color, bw = qs.derive_queue_names('Bad\\Name, "x"')
    assert all(ch not in color + bw for ch in '\\,"')


def test_candidates_include_any_physical_printer_but_not_virtual_or_generated() -> None:
    names = [c["name"] for c in qs.find_source_candidates(_PRINTERS)]
    assert names == ["EPSON L3210 Series", "HP LaserJet Pro"]

    by_name = {c["name"]: c for c in qs.get_queue_setup_state(_PRINTERS)["sources"]}
    epson = by_name["EPSON L3210 Series"]
    assert epson["color_name"] == "EPSON_L3210_Series_Color"
    assert epson["bw_exists"] is True and epson["color_exists"] is False
    assert by_name["HP LaserJet Pro"]["port"] == "IP_192.168.1.20"


def test_setup_requires_admin(monkeypatch) -> None:
    monkeypatch.setattr(qs, "is_admin", lambda: False)
    ran: list[dict[str, str]] = []
    result = qs.setup_dual_queues("EPSON L3210 Series", run_ps=lambda env: (ran.append(env) or (0, "")), list_printers=lambda: _PRINTERS)
    assert result["ok"] is False
    assert "Administrator" in result["message"]
    assert ran == []


def test_setup_creates_both_queues_with_driver_and_port(monkeypatch) -> None:
    monkeypatch.setattr(qs, "is_admin", lambda: True)
    calls: list[dict[str, str]] = []

    def fake_ps(env: dict[str, str]) -> tuple[int, str]:
        calls.append(env)
        want_color = env["DP_COLOR"] == "1"
        return 0, f"CREATED:1\nCOLOR:{'True' if want_color else 'False'}\n"

    result = qs.setup_dual_queues("EPSON L3210 Series", run_ps=fake_ps, list_printers=lambda: _PRINTERS)
    assert result["ok"] is True and result["verified"] is True
    assert result["color_queue"] == "EPSON_L3210_Series_Color"
    assert result["bw_queue"] == "EPSON_L3210_Series_BW"
    assert [c["DP_NAME"] for c in calls] == ["EPSON_L3210_Series_Color", "EPSON_L3210_Series_BW"]
    assert all(c["DP_DRIVER"] == "EPSON L3210 Series" and c["DP_PORT"] == "USB001" for c in calls)

    # Works for any printer, not only Epson
    calls.clear()
    hp = qs.setup_dual_queues("HP LaserJet Pro", run_ps=fake_ps, list_printers=lambda: _PRINTERS)
    assert hp["ok"] is True
    assert [c["DP_NAME"] for c in calls] == ["HP_LaserJet_Pro_Color", "HP_LaserJet_Pro_BW"]
    assert calls[0]["DP_DRIVER"] == "HP Universal Printing PCL 6"
    assert [c["DP_COLOR"] for c in calls] == ["1", "0"]


def test_setup_warns_when_driver_ignores_grayscale(monkeypatch) -> None:
    monkeypatch.setattr(qs, "is_admin", lambda: True)
    result = qs.setup_dual_queues(
        "EPSON L3210 Series",
        run_ps=lambda env: (0, "CREATED:0\nCOLOR:True\n"),  # driver stays on Color even for the BW queue
        list_printers=lambda: _PRINTERS,
    )
    assert result["ok"] is True
    assert result["verified"] is False
    assert "Printing Preferences" in result["message"]


def test_setup_failure_and_unknown_source(monkeypatch) -> None:
    monkeypatch.setattr(qs, "is_admin", lambda: True)
    bad = qs.setup_dual_queues("EPSON L3210 Series", run_ps=lambda env: (1, "spooler stopped"), list_printers=lambda: _PRINTERS)
    assert bad["ok"] is False and bad["color_queue"] is None

    missing = qs.setup_dual_queues("Nope", run_ps=lambda env: (0, ""), list_printers=lambda: _PRINTERS)
    assert missing["ok"] is False
    assert "not found" in missing["message"]


def test_queue_setup_endpoint_saves_mapping(tmp_path: Path, monkeypatch) -> None:
    import host.server as server_mod

    monkeypatch.setattr(qs, "is_admin", lambda: True)
    monkeypatch.setattr(server_mod, "setup_dual_queues", lambda src: qs.setup_dual_queues(
        src,
        run_ps=lambda env: (0, f"CREATED:1\nCOLOR:{'True' if env['DP_COLOR'] == '1' else 'False'}\n"),
        list_printers=lambda: _PRINTERS,
    ))
    ctx = HostAppContext(data_dir=tmp_path / "host_data", enable_reaper=False)
    app = create_app(ctx)
    with TestClient(app) as client:
        resp = client.post("/api/host/queue-setup", json={"source_printer": "EPSON L3210 Series"})
        assert resp.status_code == 200 and resp.json()["ok"] is True
        cfg = ctx.config_mgr.get()
        assert cfg.color_queue == "EPSON_L3210_Series_Color"
        assert cfg.bw_queue == "EPSON_L3210_Series_BW"
        assert "queue_setup" in client.get("/api/host/state").json()
