"""Regression tests for 'Clients time out connecting to the Host' (firewall profile + discovery + clear messages)."""
from __future__ import annotations

import base64

import httpx

from client import connection_tester as ct
from host import firewall as fw
from shared import discovery

PRIVATE_ONLY = """Rule Name:                            DigiPrint-Host
Enabled:                              Yes
Direction:                            In
Profiles:                             Domain,Private
Protocol:                             TCP
LocalPort:                            5050
RemoteIP:                             Any
Action:                               Allow
"""
ANY_PROFILE = PRIVATE_ONLY.replace("Domain,Private", "Domain,Private,Public").replace("RemoteIP:                             Any", "RemoteIP:                             LocalSubnet")


def test_old_private_only_rule_is_detected_as_broken():
    v = fw.evaluate_rule(PRIVATE_ONLY, 5050)
    assert v["port_matches"] and v["enabled"] and v["profile_ok"] is False  # this was the real-world bug


def test_all_profile_rule_is_ok_and_port_must_match():
    assert fw.evaluate_rule(ANY_PROFILE, 5050)["profile_ok"] is True
    assert fw.evaluate_rule(ANY_PROFILE.replace("Domain,Private,Public", "Any"), 5050)["profile_ok"] is True
    assert fw.evaluate_rule(ANY_PROFILE, 5051)["port_matches"] is False
    assert fw.evaluate_rule(ANY_PROFILE.replace("Yes", "No", 1), 5050)["enabled"] is False


def test_rule_commands_cover_public_but_only_local_subnet():
    cmds = fw.rule_commands(5050)
    add = [c for c in cmds if c[0] == "add"]
    assert len(add) == 2
    for c in add:
        assert "profile=any" in c and "remoteip=localsubnet" in c and "dir=in" in c
    assert any("protocol=TCP" in c and "localport=5050" in c for c in add)
    assert any("protocol=UDP" in c and "localport=50500" in c for c in add)


def test_elevated_script_is_well_formed():
    script = fw._elevated_script(5050)
    assert script.count("netsh advfirewall firewall") == 4 and "localport=5050" in script
    base64.b64encode(script.encode("utf-16-le"))  # encodable for -EncodedCommand


def test_status_ok_flag(monkeypatch):
    class P:
        returncode = 0
        stdout = ANY_PROFILE
        stderr = ""

    monkeypatch.setattr(fw, "_run_netsh", lambda a: P())
    assert fw.get_firewall_status(5050)["ok"] is True
    P.stdout = PRIVATE_ONLY
    s = fw.get_firewall_status(5050)
    assert s["exists"] and s["ok"] is False and s["profile_ok"] is False


def test_discovery_roundtrip_on_loopback():
    r = discovery.DiscoveryResponder(lambda: {"name": "HR1", "port": 5050, "version": "1.0.1"}, bind=("127.0.0.1", 0))
    assert r.start()
    try:
        hosts = discovery.discover_hosts(0.8, targets=[("127.0.0.1", r.port)])
        assert hosts == [{"name": "HR1", "ip": "127.0.0.1", "port": 5050, "version": "1.0.1"}]
    finally:
        r.stop()


def test_discovery_ignores_garbage_and_finds_nothing_when_no_host():
    assert discovery.discover_hosts(0.4, targets=[("127.0.0.1", 9)]) == []


def _timeout_transport():
    def handler(request):
        raise httpx.ConnectTimeout("timed out", request=request)

    return httpx.MockTransport(handler)


def test_timeout_with_ping_ok_blames_firewall_with_exact_fix(monkeypatch):
    monkeypatch.setattr(ct, "_ping", lambda h: True)
    monkeypatch.setattr(ct, "discover_hosts", lambda t=1.2: [])
    out = ct.run_connection_test("192.168.100.33", 5050, "u", "p", transport=_timeout_transport())
    assert out["live"] is False
    assert "Windows Firewall" in out["error_message"] and "Apply Rule" in out["error_message"]


def test_timeout_with_no_ping_says_unreachable_and_suggests_find(monkeypatch):
    monkeypatch.setattr(ct, "_ping", lambda h: False)
    monkeypatch.setattr(ct, "discover_hosts", lambda t=1.2: [{"name": "HR1", "ip": "192.168.100.3", "port": 5050, "version": "1"}])
    msg = ct.run_connection_test("192.168.100.99", 5050, "u", "p", transport=_timeout_transport())["error_message"]
    assert "Cannot reach" in msg and "192.168.100.3:5050" in msg


def test_refused_and_dns_messages(monkeypatch):
    monkeypatch.setattr(ct, "discover_hosts", lambda t=1.2: [])
    assert "not running" in ct.explain_unreachable("h", 5050, "refused")
    assert "Cannot find" in ct.explain_unreachable("nohost", 5050, "dns")


def test_print_to_missing_printer_gives_clear_error(tmp_path, monkeypatch):
    import pytest

    from host import printer_service as ps

    pdf = tmp_path / "a.pdf"
    pdf.write_bytes(b"%PDF-1.4\n")
    svc = ps.PrinterService(tmp_path / "dry")
    monkeypatch.setattr(ps, "find_sumatra_exe", lambda: tmp_path / "Sumatra.exe")
    monkeypatch.setattr(ps, "list_windows_printers", lambda: [{"name": "Epson L3250"}])
    with pytest.raises(ps.PrintExecutionError) as e:
        svc.print_pdf(pdf, "HP_Color", dry_run=False)
    msg = str(e.value)
    assert "'HP_Color' is not installed" in msg and "Epson L3250" in msg and "ParseFlags" not in msg


def _failing_sumatra(tmp_path, monkeypatch, ps):
    import subprocess

    pdf = tmp_path / "a.pdf"
    pdf.write_bytes(b"%PDF-1.4\n")
    svc = ps.PrinterService(tmp_path / "dry")
    monkeypatch.setattr(ps, "find_sumatra_exe", lambda: tmp_path / "Sumatra.exe")
    monkeypatch.setattr(ps, "list_windows_printers", lambda: [{"name": "Epson"}])
    fake = subprocess.CompletedProcess([], 1, stdout="", stderr="ParseFlags: argName: '-silent', arg: 1\n")
    monkeypatch.setattr(ps.subprocess, "run", lambda *a, **k: fake)
    return svc, pdf


def test_sumatra_failure_falls_back_to_windows_print_engine(tmp_path, monkeypatch):
    from host import gdi_print, printer_service as ps

    svc, pdf = _failing_sumatra(tmp_path, monkeypatch, ps)
    seen = {}
    monkeypatch.setattr(gdi_print, "print_pdf_gdi", lambda p, q, **k: seen.update(q=q, **k) or 1)
    res = svc.print_pdf(pdf, "Epson", copies=2, dry_run=False)
    assert res.dry_run is False and seen["q"] == "Epson" and seen["copies"] == 2


def test_both_engines_failing_reports_both_without_noise(tmp_path, monkeypatch):
    import pytest

    from host import gdi_print, printer_service as ps

    svc, pdf = _failing_sumatra(tmp_path, monkeypatch, ps)

    def boom(*a, **k):
        raise gdi_print.GdiPrintError("Unable to open printer")

    monkeypatch.setattr(gdi_print, "print_pdf_gdi", boom)
    with pytest.raises(ps.PrintExecutionError) as e:
        svc.print_pdf(pdf, "Epson", dry_run=False)
    m = str(e.value)
    assert "ParseFlags" not in m and "exit code 1" in m and "Unable to open printer" in m and "Notepad" in m


def test_gdi_prints_every_page_and_copy_to_pdf_printer(tmp_path):
    import os
    import sys

    import pytest

    if sys.platform != "win32" or os.environ.get("CI"):
        pytest.skip("needs a real Windows printer driver; run locally")
    fitz = pytest.importorskip("fitz")
    from host.gdi_print import GdiPrintError, print_pdf_gdi
    from host.printer_service import list_windows_printers

    if not any(p["name"] == "Microsoft Print to PDF" for p in list_windows_printers()):
        pytest.skip("Microsoft Print to PDF not installed")
    d = fitz.open()
    for i in range(2):
        d.new_page(width=842 if i else 595, height=595 if i else 842).insert_text((50, 80), f"P{i}")
    src, out = tmp_path / "in.pdf", tmp_path / "out.pdf"
    d.save(src)
    assert print_pdf_gdi(src, "Microsoft Print to PDF", copies=2, output_file=str(out)) == 4
    import time
    for _ in range(20):
        if out.exists() and out.stat().st_size > 0:
            break
        time.sleep(0.3)
    assert fitz.open(out).page_count == 4
    with pytest.raises(GdiPrintError):
        print_pdf_gdi(src, "NoSuchPrinterXYZ")
