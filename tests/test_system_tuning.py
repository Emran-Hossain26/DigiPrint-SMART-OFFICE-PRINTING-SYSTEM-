"""Tests for Host power auto-fix and Bangla font readiness / upload notices."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

import host.system_tuning as st
from host.server import HostAppContext, create_app

_QUERY_TEMPLATE = """Power Scheme GUID: 381b4222-f694-41f0-9685-ff5bb260df2e  (Balanced)
  Subgroup GUID: 238c9fa8-0aad-41ed-83f4-97be242c8f20  (Sleep)
    Power Setting GUID: 29f6c1db-86da-48c5-9fdb-f2b67b1f44da  (Sleep after)
      Minimum Possible Setting: 0x00000000
      Maximum Possible Setting: 0xffffffff
      Possible Settings increment: 0x00000001
      Possible Settings units: Seconds
    Current AC Power Setting Index: 0x{ac:08x}
    Current DC Power Setting Index: 0x{dc:08x}
"""


def _query(ac: int, dc: int = 900) -> str:
    return _QUERY_TEMPLATE.format(ac=ac, dc=dc)


def test_parse_ac_value_reads_ac_not_dc() -> None:
    assert st.parse_ac_value(_query(ac=0, dc=900)) == 0
    assert st.parse_ac_value(_query(ac=1800, dc=0)) == 1800
    assert st.parse_ac_value("no numbers here") is None


def test_power_status_reports_fixed_and_unfixed(monkeypatch) -> None:
    def fake_run(args: list[str]) -> tuple[int, str]:
        if "STANDBYIDLE" in args:
            return 0, _query(1800)
        if "HIBERNATEIDLE" in args:
            return 0, _query(0)
        return 0, _query(1)  # USB selective suspend enabled

    monkeypatch.setattr(st, "_run_powercfg", fake_run)
    status = st.get_power_status()
    assert status["sleep_never"] is False
    assert status["sleep_minutes"] == 30
    assert status["usb_suspend_disabled"] is False
    assert status["all_ok"] is False

    monkeypatch.setattr(st, "_run_powercfg", lambda args: (0, _query(0)))
    assert st.get_power_status()["all_ok"] is True


def test_apply_power_fixes_requires_admin(monkeypatch) -> None:
    calls: list[list[str]] = []
    monkeypatch.setattr(st, "is_admin", lambda: False)
    monkeypatch.setattr(st, "_run_powercfg", lambda args: (calls.append(args) or (0, _query(0))))
    result = st.apply_power_fixes()
    assert result["ok"] is False
    assert "Administrator" in result["message"]
    assert not any(a and a[0] in ("/change", "/setacvalueindex", "/setactive") for a in calls)


def test_apply_power_fixes_runs_expected_commands(monkeypatch) -> None:
    calls: list[list[str]] = []

    def fake_run(args: list[str]) -> tuple[int, str]:
        calls.append(args)
        return 0, _query(0)

    monkeypatch.setattr(st, "is_admin", lambda: True)
    monkeypatch.setattr(st, "_run_powercfg", fake_run)
    result = st.apply_power_fixes()
    assert result["ok"] is True
    assert ["/change", "standby-timeout-ac", "0"] in calls
    assert ["/change", "hibernate-timeout-ac", "0"] in calls
    assert any(a[0] == "/setacvalueindex" and a[-1] == "0" for a in calls)
    assert ["/setactive", "SCHEME_CURRENT"] in calls


def test_apply_power_fixes_reports_failed_steps(monkeypatch) -> None:
    monkeypatch.setattr(st, "is_admin", lambda: True)
    monkeypatch.setattr(st, "_run_powercfg", lambda args: (1, "denied"))
    result = st.apply_power_fixes()
    assert result["ok"] is False
    assert "failed" in result["message"]


def test_font_status_and_notice(monkeypatch) -> None:
    monkeypatch.setattr(st, "_installed_font_names", lambda: {"kalpurush", "arial", "nikosh bold"})
    fs = st.get_font_status()
    by_name = {f["name"]: f["installed"] for f in fs["fonts"]}
    assert by_name["Kalpurush"] is True
    assert by_name["Nikosh"] is True
    assert by_name["SutonnyMJ"] is False
    assert "SutonnyMJ" in fs["missing"]

    # PDF and images carry/skip fonts: no notice. Office/HTML/text: notice.
    assert st.build_font_notice(".pdf") is None
    assert st.build_font_notice(".png") is None
    assert st.build_font_notice(".csv") is None
    info = st.build_font_notice(".docx", [])
    assert info is not None and info["level"] == "info" and "PDF" in info["message"]
    warn = st.build_font_notice(".xlsx", ["SutonnyMJ"])
    assert warn is not None and warn["level"] == "warn" and "SutonnyMJ" in warn["message"]


def test_host_state_and_power_fix_endpoint(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(st, "_run_powercfg", lambda args: (0, _query(0)))
    monkeypatch.setattr(st, "is_admin", lambda: True)
    monkeypatch.setattr(st, "_installed_font_names", lambda: {"kalpurush"})
    # server.py imported these names directly, patch them there too
    import host.server as server_mod

    monkeypatch.setattr(server_mod, "get_power_status", st.get_power_status)
    monkeypatch.setattr(server_mod, "apply_power_fixes", st.apply_power_fixes)

    ctx = HostAppContext(data_dir=tmp_path / "host_data", enable_reaper=False)
    app = create_app(ctx)
    with TestClient(app) as client:
        state = client.get("/api/host/state").json()
        assert state["power"]["all_ok"] is True
        assert {f["name"] for f in state["font_status"]["fonts"]} >= {"Kalpurush", "SutonnyMJ"}

        fixed = client.post("/api/host/power-fix")
        assert fixed.status_code == 200
        assert fixed.json()["ok"] is True
