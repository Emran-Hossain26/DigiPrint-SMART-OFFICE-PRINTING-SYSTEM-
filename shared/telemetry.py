"""Install registration + heartbeat to the DigiSheba BD creator console.

Only basic device facts are sent (see installer/EULA.txt): install id, role, version,
PC name, LAN IP, Windows version and (clients only) the Host address. Never documents,
file names or print content. Every failure is silent: the apps never depend on the console.

Console address resolution (first match wins):
  1. env DIGIPRINT_CONSOLE_URL / DIGIPRINT_CONSOLE_KEY
  2. console.json next to the executable   {"url": "...", "key": "..."}
  3. shared.constants.CONSOLE_URL / CONSOLE_KEY
Disabled when no URL is known, or env DIGIPRINT_TELEMETRY=0.
"""

from __future__ import annotations

import json
import os
import platform
import socket
import sys
import threading
import uuid
from pathlib import Path
from typing import Any, Callable

import httpx

from shared import constants

HEARTBEAT_SECONDS = 600
APP_VERSION = getattr(constants, "APP_VERSION", "1.0.0")


def _app_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def privacy_file() -> Path:
    """Machine-wide privacy choice shared by Host and Client (written by the installer or the apps)."""
    override = os.environ.get("DIGIPRINT_PRIVACY_FILE")
    if override:
        return Path(override)
    return Path(os.environ.get("ProgramData") or r"C:\ProgramData") / "DigiPrint" / "privacy.json"


def telemetry_enabled() -> bool:
    """Default ON. Off only when the user switched it off (installer checkbox or in-app toggle) or env override."""
    if os.environ.get("DIGIPRINT_TELEMETRY", "1") == "0":
        return False
    try:
        return bool(json.loads(privacy_file().read_text(encoding="utf-8")).get("share_usage", True))
    except (OSError, ValueError, AttributeError):
        return True


def set_telemetry_enabled(enabled: bool) -> None:
    path = privacy_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"share_usage": bool(enabled)}), encoding="utf-8")


def load_console_settings() -> tuple[str, str]:
    url = os.environ.get("DIGIPRINT_CONSOLE_URL", "").strip()
    key = os.environ.get("DIGIPRINT_CONSOLE_KEY", "").strip()
    if not url:
        try:
            data = json.loads((_app_dir() / "console.json").read_text(encoding="utf-8"))
            url = str(data.get("url", "")).strip()
            key = key or str(data.get("key", "")).strip()
        except (OSError, ValueError):
            pass
    url = url or getattr(constants, "CONSOLE_URL", "")
    key = key or getattr(constants, "CONSOLE_KEY", "")
    return url.rstrip("/"), key


def get_install_id(data_dir: Path) -> str:
    """Stable random id per installation (no hardware fingerprinting)."""
    path = Path(data_dir) / "install_id.txt"
    try:
        value = path.read_text(encoding="utf-8").strip()
        if len(value) >= 16:
            return value
    except OSError:
        pass
    value = uuid.uuid4().hex
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(value, encoding="utf-8")
    except OSError:
        pass
    return value


def build_payload(role: str, install_id: str, lan_ip: str = "", host_target: str = "") -> dict[str, Any]:
    return {
        "install_id": install_id,
        "role": role,
        "version": APP_VERSION,
        "pc_name": socket.gethostname(),
        "lan_ip": lan_ip,
        "host_target": host_target,
        "os": f"{platform.system()} {platform.release()} ({platform.version()})",
    }


def send_once(
    payload: dict[str, Any],
    url: str,
    key: str,
    client_factory: Callable[..., Any] = httpx.Client,
) -> bool:
    try:
        with client_factory(timeout=6.0) as client:
            resp = client.post(f"{url}/api/v1/checkin", json=payload, headers={"X-Registration-Key": key})
        return resp.status_code == 200
    except Exception:
        return False


def start_heartbeat(
    role: str,
    data_dir: Path,
    lan_ip_fn: Callable[[], str] | None = None,
    host_target_fn: Callable[[], str] | None = None,
) -> threading.Thread | None:
    """Fire-and-forget background heartbeat. Returns None when disabled."""
    if os.environ.get("DIGIPRINT_TELEMETRY", "1") == "0":
        return None  # hard off via environment; the in-app switch only pauses the loop
    url, key = load_console_settings()
    if not url:
        return None
    install_id = get_install_id(data_dir)
    stop = threading.Event()

    def _loop() -> None:
        while not stop.is_set():
            try:
                if not telemetry_enabled():
                    stop.wait(60)
                    continue
                payload = build_payload(
                    role,
                    install_id,
                    lan_ip_fn() if lan_ip_fn else "",
                    host_target_fn() if host_target_fn else "",
                )
                send_once(payload, url, key)
            except Exception:
                pass
            stop.wait(HEARTBEAT_SECONDS)

    thread = threading.Thread(target=_loop, name="DigiPrintCheckin", daemon=True)
    thread.start()
    return thread


def checkin_blocking(role: str, data_dir: Path, lan_ip: str = "", host_target: str = "") -> bool:
    """One short check-in for short-lived processes (the Client launcher)."""
    if not telemetry_enabled():
        return False
    url, key = load_console_settings()
    if not url:
        return False
    try:
        return send_once(build_payload(role, get_install_id(data_dir), lan_ip, host_target), url, key)
    except Exception:
        return False
