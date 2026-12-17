"""Shared desktop window launcher (pywebview WebView2 with Edge --app fallback)."""

from __future__ import annotations

import subprocess
import webbrowser
from pathlib import Path
from typing import Callable

from host.converter import find_edge_exe


_WEBVIEW2_GUID = "{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"


def webview2_available() -> bool:
    """True when the Microsoft Edge WebView2 runtime is installed.

    Without it pywebview silently falls back to the ancient MSHTML (Internet Explorer) engine,
    which cannot render the modern DigiPrint UI. In that case we use an Edge --app window instead.
    """
    import sys

    if sys.platform != "win32":
        return False
    import winreg

    for root, sub in (
        (winreg.HKEY_LOCAL_MACHINE, rf"SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{_WEBVIEW2_GUID}"),
        (winreg.HKEY_LOCAL_MACHINE, rf"SOFTWARE\Microsoft\EdgeUpdate\Clients\{_WEBVIEW2_GUID}"),
        (winreg.HKEY_CURRENT_USER, rf"Software\Microsoft\EdgeUpdate\Clients\{_WEBVIEW2_GUID}"),
    ):
        try:
            with winreg.OpenKey(root, sub) as k:
                if winreg.QueryValueEx(k, "pv")[0] not in ("", "0.0.0.0"):
                    return True
        except OSError:
            continue
    return False


def launch_edge_app_window(url: str, width: int = 1160, height: int = 780) -> subprocess.Popen[bytes] | None:
    """Open URL in Microsoft Edge --app mode (own profile, so the process lives as long as the window)."""
    import os
    import tempfile

    edge = find_edge_exe()
    if edge:
        profile = os.path.join(tempfile.gettempdir(), "DigiPrint-EdgeApp")
        try:
            return subprocess.Popen(
                [edge, f"--app={url}", f"--user-data-dir={profile}", f"--window-size={width},{height}",
                 "--no-first-run", "--no-default-browser-check", "--disable-extensions"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except OSError:
            pass
    webbrowser.open(url)
    return None


def create_tray_icon_image(color_hex: str = "#178a47") -> object:
    """Generate the 64x64 DigiPrint tray icon; the plate color shows status (green LIVE, red STOPPED)."""
    from shared.branding import hex_to_rgb, render_brand_icon

    return render_brand_icon(64, plate=hex_to_rgb(color_hex), stroke=1.7)


def ensure_stdio_for_noconsole() -> None:
    """Prevent crashes in PyInstaller --noconsole mode when sys.stdout/stderr are None."""
    import os
    import sys

    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")


def open_webview_window(
    title: str,
    url: str,
    *,
    width: int = 1180,
    height: int = 780,
    hidden: bool = False,
    on_closing_hide: bool = False,
    on_loaded: Callable[[object], None] | None = None,
    js_api: object | None = None,
) -> bool:
    """Open URL in pywebview; returns False if pywebview/WebView2 fails to start."""
    if not webview2_available():
        return False
    try:
        import webview  # type: ignore[import-untyped]

        window = webview.create_window(
            title=title,
            url=url,
            width=width,
            height=height,
            min_size=(820, 600),
            hidden=hidden,
            js_api=js_api,
            background_color="#050814",
        )

        if on_closing_hide:
            state = {"allow_close": False}
            window._dp_allow_close = state  # type: ignore[attr-defined]

            def _on_closing() -> bool:
                if state["allow_close"]:
                    return True
                window.hide()
                return False

            window.events.closing += _on_closing

        if on_loaded is not None:
            window.events.loaded += lambda: on_loaded(window)

        webview.start(gui="edgechromium")
        return True
    except Exception:
        return False

