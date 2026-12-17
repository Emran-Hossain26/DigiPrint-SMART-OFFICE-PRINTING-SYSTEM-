"""3-step LAN connection tester: Reachable -> Auth -> Printer Ready."""

from __future__ import annotations

import socket
from typing import Any

import httpx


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
                steps["reachable"] = {"ok": False, "detail": "Connection timed out"}
                return {
                    "live": False,
                    "badge": "RED / OFFLINE",
                    "steps": steps,
                    "error_message": "Port blocked by firewall or Host PC unreachable on LAN.",
                }
            except httpx.ConnectError as exc:
                msg = str(exc).lower()
                hint = (
                    "Wrong IP/Hostname (DNS lookup failed)."
                    if ("getaddrinfo" in msg or "name or service" in msg)
                    else "Host app stopped or port blocked by Windows Firewall."
                )
                steps["reachable"] = {"ok": False, "detail": hint}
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
