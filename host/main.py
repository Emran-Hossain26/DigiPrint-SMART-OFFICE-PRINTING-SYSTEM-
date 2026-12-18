"""Desktop entry point for DigiPrint-Host (Single-instance mutex, tray, WebView2, FastAPI)."""

from __future__ import annotations

import argparse
import threading
import time
import urllib.request
from typing import Any

import uvicorn

from host.cleanup import wipe_directory_contents
from host.firewall import ensure_firewall_rule, ensure_firewall_rule_elevated, get_firewall_status
from host.server import HostAppContext, create_app
from shared.constants import HOST_MUTEX_NAME
from shared.desktop_shell import (
    create_tray_icon_image,
    ensure_stdio_for_noconsole,
    launch_edge_app_window,
)
from shared.network_utils import find_free_port, pick_primary_lan_ip
from shared.security import is_admin

HOST_WINDOW_TITLE = "DigiPrint — Host Control Panel"


def _focus_existing_host_window() -> bool:
    """Bring an already-running Host Control Panel window to the foreground."""
    try:
        import win32con  # type: ignore[import-untyped]
        import win32gui  # type: ignore[import-untyped]

        found: list[int] = []

        def _enum_cb(hwnd: int, _ctx: Any) -> bool:
            if HOST_WINDOW_TITLE in win32gui.GetWindowText(hwnd):
                found.append(hwnd)
                return False
            return True

        win32gui.EnumWindows(_enum_cb, None)
        if not found:
            return False

        hwnd = found[0]
        win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
        win32gui.SetForegroundWindow(hwnd)
        return True
    except Exception:
        return False


def _acquire_single_instance_mutex() -> Any | None:
    """Acquire Windows named mutex. Returns handle if primary instance, else None."""
    try:
        import win32api  # type: ignore[import-untyped]
        import win32event  # type: ignore[import-untyped]
        import winerror  # type: ignore[import-untyped]

        mutex = win32event.CreateMutex(None, False, HOST_MUTEX_NAME)
        if win32api.GetLastError() == winerror.ERROR_ALREADY_EXISTS:
            win32api.CloseHandle(mutex)
            return None
        return mutex
    except Exception:
        return True


def _wait_for_server_ready(port: int, timeout_seconds: float = 8.0) -> bool:
    deadline = time.monotonic() + timeout_seconds
    url = f"http://127.0.0.1:{port}/api/health"
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=0.6) as resp:
                if resp.status == 200:
                    return True
        except Exception:
            time.sleep(0.15)
    return False


def _prepare_network_and_firewall(ctx: HostAppContext) -> int:
    """Auto-detect LAN IP, free port, and idempotently apply firewall when elevated."""
    cfg = ctx.config_mgr.get()
    detected_ip = pick_primary_lan_ip()
    selected_port = find_free_port(preferred_port=cfg.port or 5050)

    updates: dict[str, Any] = {}
    if not cfg.host_ip or cfg.host_ip == "127.0.0.1":
        updates["host_ip"] = detected_ip
    if selected_port != cfg.port:
        updates["port"] = selected_port
    if updates:
        ctx.config_mgr.update(**updates)

    if is_admin():
        ok, msg = ensure_firewall_rule(selected_port)
        (ctx.app_logger.info if ok else ctx.app_logger.warning)(msg)
    else:
        # Not elevated: if Clients could not connect (rule missing / Private-only), ask Windows for permission once.
        def _repair() -> None:
            try:
                if not get_firewall_status(selected_port).get("ok"):
                    ok2, msg2 = ensure_firewall_rule_elevated(selected_port)
                    (ctx.app_logger.info if ok2 else ctx.app_logger.warning)(msg2)
            except Exception:
                pass

        threading.Thread(target=_repair, name="DigiPrintFirewallRepair", daemon=True).start()

    return selected_port


def run_host(start_minimized: bool = False) -> int:
    """Start DigiPrint-Host server, tray icon, and desktop control panel."""
    ensure_stdio_for_noconsole()

    mutex_handle = _acquire_single_instance_mutex()
    if mutex_handle is None:
        _focus_existing_host_window()
        return 0

    ctx = HostAppContext()
    port = _prepare_network_and_firewall(ctx)
    app = create_app(ctx)

    uv_config = uvicorn.Config(
        app,
        host="0.0.0.0",
        port=port,
        log_level="warning",
        access_log=False,
    )
    uv_server = uvicorn.Server(uv_config)
    server_thread = threading.Thread(
        target=uv_server.run,
        name="DigiPrintUvicorn",
        daemon=True,
    )
    server_thread.start()
    _wait_for_server_ready(port)
    try:
        import socket as _socket

        from shared import telemetry as _tel
        from shared.discovery import DiscoveryResponder

        responder = DiscoveryResponder(
            lambda: {"name": _socket.gethostname(), "port": int(ctx.config_mgr.get().port), "version": _tel.APP_VERSION}
        )
        if not responder.start():
            ctx.app_logger.warning("Discovery port is busy; Clients must enter the Host IP manually.")
    except Exception:
        pass
    try:
        from shared import telemetry
        from shared.network_utils import pick_primary_lan_ip

        telemetry.start_heartbeat("host", ctx.config_mgr.data_dir, lan_ip_fn=pick_primary_lan_ip)
    except Exception:
        pass

    host_url = f"http://127.0.0.1:{port}/host"
    drop_url = f"http://127.0.0.1:{port}/"

    window_holder: dict[str, Any] = {"window": None, "tray": None}

    def _show_host_panel(_icon: Any = None, _item: Any = None) -> None:
        win = window_holder.get("window")
        if win is not None:
            try:
                win.show()
                win.restore()
                return
            except Exception:
                pass
        launch_edge_app_window(host_url)

    def _open_drop_ui(_icon: Any = None, _item: Any = None) -> None:
        launch_edge_app_window(drop_url)

    def _stop_and_quit(icon: Any = None, _item: Any = None) -> None:
        if icon is not None:
            try:
                icon.icon = create_tray_icon_image("#fb7185")
            except Exception:
                pass
        uv_server.should_exit = True
        win = window_holder.get("window")
        if win is not None:
            try:
                if hasattr(win, "_dp_allow_close"):
                    win._dp_allow_close["allow_close"] = True
                win.destroy()
            except Exception:
                pass
        if icon is not None:
            try:
                icon.stop()
            except Exception:
                pass

    import pystray  # type: ignore[import-untyped]

    tray_menu = pystray.Menu(
        pystray.MenuItem("Open Host Panel", _show_host_panel, default=True),
        pystray.MenuItem("Open Print Drop UI", _open_drop_ui),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Stop & Quit", _stop_and_quit),
    )
    tray_icon = pystray.Icon(
        "DigiPrintHost",
        create_tray_icon_image("#178a47"),
        f"DigiPrint Host (LIVE :{port})",
        tray_menu,
    )
    window_holder["tray"] = tray_icon

    # Start tray in background thread while pywebview runs on main thread
    tray_thread = threading.Thread(target=tray_icon.run, name="HostTray", daemon=True)
    tray_thread.start()

    try:
        import webview  # type: ignore[import-untyped]

        from shared.desktop_shell import webview2_available

        if not webview2_available():
            raise RuntimeError("WebView2 runtime missing; using Edge app window instead of MSHTML.")
        window = webview.create_window(
            title=HOST_WINDOW_TITLE,
            url=host_url,
            width=1160,
            height=780,
            min_size=(840, 620),
            hidden=start_minimized,
            background_color="#050814",
        )
        window_holder["window"] = window
        window._dp_allow_close = {"allow_close": False}  # type: ignore[attr-defined]

        def _on_closing() -> bool:
            if window._dp_allow_close["allow_close"]:  # type: ignore[attr-defined]
                return True
            window.hide()
            return False

        window.events.closing += _on_closing
        webview.start(gui="edgechromium")
    except Exception:
        # WebView2 fallback: open Edge --app window unless --tray, and keep tray alive
        if not start_minimized:
            launch_edge_app_window(host_url)
        while not uv_server.should_exit and server_thread.is_alive():
            time.sleep(0.5)
    finally:
        uv_server.should_exit = True
        server_thread.join(timeout=3)
        wipe_directory_contents(ctx.config_mgr.temp_dir)
        try:
            tray_icon.stop()
        except Exception:
            pass

    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="DigiPrint-Host Desktop Server")
    parser.add_argument(
        "--tray",
        action="store_true",
        help="Start minimized to the system tray.",
    )
    args = parser.parse_args()
    return run_host(start_minimized=args.tray)


if __name__ == "__main__":
    raise SystemExit(main())

