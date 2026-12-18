"""3-step LAN connection tester: Reachable -> Auth -> Printer Ready."""

from __future__ import annotations

import socket
import subprocess
import sys
from typing import Any

import httpx

from shared.discovery import discover_hosts


def _ping(host: str) -> bool:
    """One quick ICMP echo; True if the PC answers (it is on the network even if a port is blocked)."""
    try:
        flags = ["-n", "1", "-w", "900"] if sys.platform == "win32" else ["-c", "1", "-W", "1"]
        return subprocess.run(
            ["ping", *flags, host], capture_output=True, timeout=5,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ).returncode == 0
    except Exception:
        return False


def explain_unreachable(host: str, port: int, kind: str) -> str:
    """Plain-language reason + the exact next step. kind: 'timeout' | 'refused' | 'dns'."""
    if kind == "dns":
        return f"Cannot find '{host}' on the network. Check the name or IP address, or use 'Find Host automatically'."
    if kind == "refused":
        text = (
            f"The Host PC is reachable, but DigiPrint Host is not running on port {port}. "
            "Start DigiPrint Host on that PC (look for the tray icon) or use the port shown in its Host panel."
        )
    elif _ping(host):
        text = (
            f"The Host PC answers, but Windows Firewall on it is blocking port {port}. "
            "On the Host PC open DigiPrint Host, press 'Apply Rule' next to Firewall Rule, and choose Yes."
        )
    else:
        text = (
            f"Cannot reach {host}. Check that the Host PC is switched on, that the IP address is right "
            "(use 'Find Host automatically'), and that both PCs are on the same network."
        )
    try:
        others = [h for h in discover_hosts(1.2) if not (h["ip"] == host and h["port"] == port)]
        if others:
            h = others[0]
            text += f" A DigiPrint Host was found at {h['ip']}:{h['port']}: use that address."
    except Exception:
        pass
    return text


def run_connection_test(
    host: str,
    port: int,
    username: str,
    password: str,
    client_name: str = "",
    *,
    timeout: float = 5.0,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Run sequential Reachable -> Auth -> Printer Ready checks against Host."""
    clean_host = (host or "").strip()
    if not clean_host:
        return {
            "live": False,
            "badge": "RED / OFFLINE",
            "steps": {
                "reachable": {"ok": False, "detail": "Host IP / Hostname is empty."},
                "auth": {"ok": False, "detail": "Skipped"},
                "printer": {"ok": False, "detail": "Skipped"},
            },
            "error_message": "Please enter the Host PC IP address or Hostname (e.g. HR1).",
        }

    base_url = f"http://{clean_host}:{int(port)}"
    steps: dict[str, dict[str, Any]] = {
        "reachable": {"ok": False, "detail": "Pending"},
        "auth": {"ok": False, "detail": "Pending"},
        "printer": {"ok": False, "detail": "Pending"},
    }

    try:
        with httpx.Client(base_url=base_url, timeout=timeout, transport=transport) as client:
            # Step 1: Reachable (/api/health)
            try:
                health_resp = client.get("/api/health")
                if health_resp.status_code != 200 or health_resp.json().get("app") != "DigiPrint":
                    steps["reachable"] = {
                        "ok": False,
                        "detail": f"Unexpected response ({health_resp.status_code}) on {clean_host}:{port}",
                    }
                    return {
                        "live": False,
                        "badge": "RED / OFFLINE",
                        "steps": steps,
                        "error_message": "Target responded, but it is not DigiPrint-Host.",
                    }
                steps["reachable"] = {"ok": True, "detail": f"Connected to {clean_host}:{port}"}
            except httpx.ConnectTimeout:
                msg_t = explain_unreachable(clean_host, int(port), "timeout")
                steps["reachable"] = {"ok": False, "detail": "No answer (timed out)"}
                return {"live": False, "badge": "RED / OFFLINE", "steps": steps, "error_message": msg_t}
            except httpx.ConnectError as exc:
                msg = str(exc).lower()
                kind = "dns" if ("getaddrinfo" in msg or "name or service" in msg or "not known" in msg) else (
                    "refused" if ("refused" in msg or "10061" in msg) else "timeout")
                hint = explain_unreachable(clean_host, int(port), kind)
                steps["reachable"] = {"ok": False, "detail": {"dns": "Name not found", "refused": "Host app not running"}.get(kind, "No answer")}
                return {
                    "live": False,
                    "badge": "RED / OFFLINE",
                    "steps": steps,
                    "error_message": hint,
                }
            except Exception as exc:
                steps["reachable"] = {"ok": False, "detail": str(exc)}
                return {
                    "live": False,
                    "badge": "RED / OFFLINE",
                    "steps": steps,
                    "error_message": f"Network error: {exc}",
                }

            # Step 2: Authentication (/api/auth/login)
            login_resp = client.post(
                "/api/auth/login",
                json={
                    "username": username.strip(),
                    "password": password,
                    "client_name": client_name.strip() or socket.gethostname(),
                },
            )
            if login_resp.status_code == 429:
                detail = login_resp.json().get("detail", "IP locked due to failed attempts.")
                steps["auth"] = {"ok": False, "detail": detail}
                return {
                    "live": False,
                    "badge": "RED / OFFLINE",
                    "steps": steps,
                    "error_message": detail,
                }
            if login_resp.status_code != 200:
                detail = login_resp.json().get("detail", "Invalid Username/Password")
                steps["auth"] = {"ok": False, "detail": detail}
                return {
                    "live": False,
                    "badge": "RED / OFFLINE",
                    "steps": steps,
                    "error_message": detail,
                }

            token = login_resp.json()["token"]
            steps["auth"] = {"ok": True, "detail": f"Authenticated as '{username.strip()}'"}

            # Step 3: Printer Ready (/api/test)
            test_resp = client.get(
                "/api/test",
                headers={"Authorization": f"Bearer {token}"},
            )
            if test_resp.status_code != 200:
                steps["printer"] = {"ok": False, "detail": "Unable to query printer status."}
                return {
                    "live": False,
                    "badge": "RED / OFFLINE",
                    "steps": steps,
                    "error_message": "Failed to read Host printer status.",
                }

            printer = test_resp.json().get("printer") or {}
            headline = str(printer.get("headline") or "Printer")
            is_ready = bool(printer.get("is_ready", False))

            if not is_ready:
                steps["printer"] = {"ok": False, "detail": headline}
                return {
                    "live": False,
                    "badge": "RED / OFFLINE",
                    "steps": steps,
                    "printer": printer,
                    "error_message": f"Host reachable & Auth OK, but {headline}",
                }

            steps["printer"] = {"ok": True, "detail": headline}
            return {
                "live": True,
                "badge": "GREEN / LIVE",
                "steps": steps,
                "printer": printer,
                "error_message": "",
            }
    except Exception as exc:
        return {
            "live": False,
            "badge": "RED / OFFLINE",
            "steps": steps,
            "error_message": f"Connection test failed: {exc}",
        }
