"""Dual-mode entry point for DigiPrint-Client (Admin Setup UI vs Normal Daily Launcher)."""

from __future__ import annotations

import argparse
import ctypes
import html
import socket
import sys
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any

import httpx
import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

from client.config_store import ClientConfig, ClientConfigStore
from client.connection_tester import run_connection_test
from client.shortcuts import install_client_shortcuts
from shared.constants import DEFAULT_PORT
from shared.desktop_shell import (
    ensure_stdio_for_noconsole,
    launch_edge_app_window,
    open_webview_window,
)
from shared.network_utils import find_free_port
from shared.security import is_admin


def _resolve_setup_html_path() -> Path:
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidate = Path(meipass) / "client" / "ui" / "setup_panel.html"
        if candidate.exists():
            return candidate
    if getattr(sys, "frozen", False):
        candidate = Path(sys.executable).resolve().parent / "client" / "ui" / "setup_panel.html"
        if candidate.exists():
            return candidate
    return Path(__file__).resolve().parent / "ui" / "setup_panel.html"


def _relaunch_elevated_setup() -> bool:
    """Request UAC elevation for --setup when running without Admin rights."""
    try:
        if getattr(sys, "frozen", False):
            exe = str(Path(sys.executable).resolve())
            params = "--setup --no-elevate"
        else:
            exe = sys.executable
            script = str(Path(__file__).resolve())
            params = f'"{script}" --setup --no-elevate'

        rc = ctypes.windll.shell32.ShellExecuteW(None, "runas", exe, params, None, 1)
        return int(rc) > 32
    except Exception:
        return False


class SetupPayload(BaseModel):
    host: str
    port: int = DEFAULT_PORT
    username: str
    password: str
    client_name: str = ""


def _build_setup_server(store: ClientConfigStore) -> FastAPI:
    setup_html_path = _resolve_setup_html_path()
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @app.get("/", response_class=HTMLResponse)
    def serve_setup() -> HTMLResponse:
        return HTMLResponse(setup_html_path.read_text(encoding="utf-8"))

    @app.get("/api/setup/defaults")
    def setup_defaults() -> dict[str, Any]:
        defaults = store.load_public_defaults()
        defaults["is_admin"] = is_admin()
        return defaults

    @app.get("/api/setup/discover")
    def setup_discover() -> dict[str, Any]:
        from shared.discovery import discover_hosts

        return {"hosts": discover_hosts(1.8)}

    @app.get("/api/setup/telemetry")
    def get_telemetry() -> dict[str, bool]:
        from shared import telemetry

        return {"enabled": telemetry.telemetry_enabled()}

    @app.post("/api/setup/telemetry")
    def set_telemetry(payload: dict[str, Any]) -> dict[str, bool]:
        from shared import telemetry

        telemetry.set_telemetry_enabled(bool(payload.get("enabled", True)))
        return {"enabled": telemetry.telemetry_enabled()}

    @app.post("/api/setup/test")
    def setup_test(payload: SetupPayload) -> dict[str, Any]:
        return run_connection_test(
            payload.host,
            payload.port,
            payload.username,
            payload.password,
            payload.client_name,
        )

    @app.post("/api/setup/save")
    def setup_save(payload: SetupPayload) -> dict[str, Any]:
        if not payload.host.strip() or not payload.username.strip() or not payload.password:
            raise HTTPException(
                status_code=400,
                detail="Host, Username, and Password are required before saving.",
            )
        cfg = ClientConfig(
            host=payload.host.strip(),
            port=int(payload.port or DEFAULT_PORT),
            username=payload.username.strip(),
            password=payload.password,
            client_name=payload.client_name.strip() or socket.gethostname(),
        )
        try:
            config_file = store.save(cfg)
            shortcuts = install_client_shortcuts(store.data_dir)
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"Failed to save setup: {exc}") from exc

        # Register the DigiPrint virtual printer so Ctrl+P -> DigiPrint works
        try:
            from client.virtual_printer import register_virtual_printer

            vp_ok, vp_msg = register_virtual_printer()
        except Exception as exc:  # noqa: BLE001
            vp_ok, vp_msg = False, str(exc)

        return {
            "saved": True,
            "config_path": str(config_file),
            "shortcuts": shortcuts,
            "virtual_printer_ok": vp_ok,
            "virtual_printer_message": vp_msg,
        }

    return app


def _wait_loopback_ready(port: int, timeout: float = 5.0) -> None:
    deadline = time.monotonic() + timeout
    url = f"http://127.0.0.1:{port}/api/setup/defaults"
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=0.5) as resp:
                if resp.status == 200:
                    return
        except Exception:
            time.sleep(0.1)


def run_setup_mode(store: ClientConfigStore, *, allow_elevate: bool = True) -> int:
    """Launch Setup & Connection Test window (Run as Admin)."""
    if allow_elevate and not is_admin():
        if _relaunch_elevated_setup():
            return 0

    port = find_free_port(preferred_port=18900, host="127.0.0.1")
    app = _build_setup_server(store)
    uv_srv = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", access_log=False)
    )
    thread = threading.Thread(target=uv_srv.run, daemon=True)
    thread.start()
    _wait_loopback_ready(port)

    url = f"http://127.0.0.1:{port}/"
    opened = open_webview_window("DigiPrint — Client Setup", url, width=1000, height=700)
    if not opened:
        proc = launch_edge_app_window(url, 1000, 700)
        if proc:
            proc.wait()
        else:
            time.sleep(1.0)

    uv_srv.should_exit = True
    thread.join(timeout=2)
    return 0


def _show_error_window(title: str, detail: str) -> None:
    """Show clean enterprise error page with Re-run Setup (Admin) option."""
    port = find_free_port(preferred_port=18950, host="127.0.0.1")
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    safe_detail = html.escape(detail)

    @app.get("/", response_class=HTMLResponse)
    def error_page() -> HTMLResponse:
        return HTMLResponse(
            f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>{html.escape(title)}</title>
<style>
body {{ margin:0; font-family:"Segoe UI","Noto Sans Bengali","Nirmala UI",sans-serif; background:#090b10; color:#eceff4;
display:grid; place-items:center; min-height:100vh; padding:20px; }}
.card {{ max-width:480px; width:100%; background:rgba(17,21,30,0.88); border:1px solid rgba(255,255,255,0.10);
border-radius:14px; padding:24px; box-shadow:0 24px 48px rgba(0,0,0,0.55); }}
.brand {{ font-size:11px; letter-spacing:0.12em; text-transform:uppercase; color:#94a3b8; margin-bottom:10px; }}
h2 {{ margin:0 0 8px; color:#f87171; font-size:18px; font-weight:600; }}
p {{ margin:0 0 18px; color:#cbd5e1; font-size:13.5px; line-height:1.5; }}
.row {{ display:flex; gap:10px; }}
button {{ flex:1; padding:10px 12px; border-radius:9px; border:1px solid rgba(255,255,255,0.12);
background:#161b26; color:#eceff4; font-weight:600; cursor:pointer; }}
.pri {{ background:#2563eb; border-color:#3b82f6; color:#fff; }}
</style></head>
<body><div class="card">
<div class="brand">DigiPrint · SMART OFFICE PRINTING SYSTEM</div>
<h2>{html.escape(title)}</h2>
<p>{safe_detail}</p>
<div class="row">
<button onclick="fetch('/api/action/setup',{{method:'POST'}}).then(()=>window.close())">Re-run Setup (Admin)</button>
<button class="pri" onclick="window.close()">Close</button>
</div></div></body></html>"""
        )

    @app.post("/api/action/setup")
    def trigger_setup() -> dict[str, str]:
        _relaunch_elevated_setup()
        return {"status": "launched"}

    uv_srv = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", access_log=False)
    )
    thread = threading.Thread(target=uv_srv.run, daemon=True)
    thread.start()
    time.sleep(0.35)
    url = f"http://127.0.0.1:{port}/"
    if not open_webview_window(title, url, width=540, height=340):
        launch_edge_app_window(url)
        time.sleep(5)
    uv_srv.should_exit = True


def run_daily_launcher(store: ClientConfigStore, file_path_arg: str | None = None) -> int:
    """Normal-privilege daily launcher: authenticates silently, uploads file if given, opens Print UI."""
    # Ensure the virtual printer exists (in case setup was skipped or it was deleted)
    try:
        from client.virtual_printer import register_virtual_printer

        register_virtual_printer()
    except Exception:
        pass

    try:
        cfg = store.load()
    except Exception as exc:
        _show_error_window("DigiPrint — Not Configured", str(exc))
        return 1

    try:
        with httpx.Client(base_url=cfg.base_url, timeout=30.0) as client:
            login_resp = client.post(
                "/api/auth/login",
                json={
                    "username": cfg.username,
                    "password": cfg.password,
                    "client_name": cfg.client_name or socket.gethostname(),
                },
            )
            if login_resp.status_code != 200:
                detail = login_resp.json().get("detail", "Authentication failed.")
                _show_error_window("DigiPrint — Login Failed", detail)
                return 1

            token = login_resp.json()["token"]
            auth_headers = {"Authorization": f"Bearer {token}"}

            job_id: str | None = None
            if file_path_arg:
                src = Path(file_path_arg)
                if not src.exists() or not src.is_file():
                    _show_error_window("File Not Found", f"Cannot access file: {src}")
                    return 1
                with src.open("rb") as fp:
                    up_resp = client.post(
                        "/api/upload",
                        headers=auth_headers,
                        files={"file": (src.name, fp, "application/octet-stream")},
                        data={"client_name": cfg.client_name or socket.gethostname()},
                        timeout=90.0,
                    )
                if up_resp.status_code != 200:
                    detail = up_resp.json().get("detail", "Upload or conversion failed.")
                    _show_error_window("DigiPrint — Upload Failed", detail)
                    return 1
                job_id = up_resp.json()["job_id"]

            boot_resp = client.post("/api/auth/bootstrap", headers=auth_headers)
            if boot_resp.status_code != 200:
                _show_error_window("Session Error", "Could not initialize secure WebView session.")
                return 1
            code = boot_resp.json()["code"]
    except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
        from client.connection_tester import explain_unreachable

        low = str(exc).lower()
        kind = "refused" if ("refused" in low or "10061" in low) else ("dns" if "getaddrinfo" in low else "timeout")
        _show_error_window("DigiPrint — Host Offline", explain_unreachable(cfg.host, cfg.port, kind))
        return 1
    except Exception as exc:
        _show_error_window("DigiPrint — Error", str(exc))
        return 1

    target_url = f"{cfg.base_url}/?bootstrap={code}"
    if job_id:
        target_url += f"&job_id={job_id}"

    opened = open_webview_window("DigiPrint — Smart Office Printing System", target_url, width=1160, height=780)
    if not opened:
        proc = launch_edge_app_window(target_url)
        if proc:
            proc.wait()
    return 0


def _offer_update() -> bool:
    """Ask to install a newer signed Client. Returns True when an installer was launched (caller must exit)."""
    import ctypes

    from shared import updater

    info = updater.check_update("client")
    if not info:
        return False
    mandatory = bool(info.get("mandatory"))
    notes = (info.get("notes") or "").strip()
    text = f"DigiPrint {info['version']} is available.\n\n{notes}\n\n"
    text += "This update is required. Install now?" if mandatory else "Update now? DigiPrint will restart automatically."
    MB_YESNO, MB_OK, MB_ICON_INFO = 0x4, 0x0, 0x40
    ans = ctypes.windll.user32.MessageBoxW(0, text, "DigiPrint Update", MB_YESNO | MB_ICON_INFO)
    if ans != 6:  # IDYES
        return mandatory  # mandatory + declined => do not continue with the old version
    try:
        path = updater.download_release(info, "client")
        if updater.launch_installer(path):
            return True
        raise RuntimeError("Windows did not start the installer.")
    except Exception as exc:  # noqa: BLE001
        ctypes.windll.user32.MessageBoxW(0, f"Update failed: {exc}", "DigiPrint Update", MB_OK | 0x10)
        return mandatory


def run_spool_watcher(store: ClientConfigStore) -> int:
    """Run background watcher for Ctrl+P -> DigiPrint (Microsoft Print to PDF spool)."""
    from client.virtual_printer import SpoolWatcher

    def _on_spool_file(path: Path) -> None:
        # Hand the captured PDF to the standard print flow (opens preview UI)
        run_daily_launcher(store, file_path_arg=str(path))

    watcher = SpoolWatcher(_on_spool_file)
    watcher.start()
    try:
        while True:
            time.sleep(2)
    except KeyboardInterrupt:
        watcher.stop()
    return 0


def main() -> int:
    ensure_stdio_for_noconsole()
    parser = argparse.ArgumentParser(description="DigiPrint-Client")
    parser.add_argument("--setup", action="store_true", help="Open Admin Setup & Connection Test UI.")
    parser.add_argument("--no-elevate", action="store_true", help="Skip automatic UAC elevation prompt.")
    parser.add_argument("--watch", action="store_true", help="Run background virtual printer watcher.")
    parser.add_argument("files", nargs="*", help="Optional document path dropped onto shortcut or via SendTo.")
    args = parser.parse_args()

    store = ClientConfigStore()
    if args.watch:
        return run_spool_watcher(store)
    if not args.setup:
        try:
            if _offer_update():
                return 0
        except Exception:
            pass
    try:
        from shared import telemetry
        from shared.network_utils import pick_primary_lan_ip

        target = ""
        if store.exists():
            _cfg = store.load()
            target = f"{_cfg.host}:{_cfg.port}"
        telemetry.checkin_blocking("client", store.data_dir, pick_primary_lan_ip(), target)
    except Exception:
        pass
    if args.setup or not store.exists():
        return run_setup_mode(store, allow_elevate=not args.no_elevate)

    first_file = args.files[0] if args.files else None
    return run_daily_launcher(store, file_path_arg=first_file)


if __name__ == "__main__":
    raise SystemExit(main())
