"""Create Desktop and Windows Explorer 'Send to' shortcuts for DigiPrint Client."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from shared.constants import APP_NAME


def _get_client_target_and_args() -> tuple[str, str, str]:
    """Return (target_exe, arguments, working_dir) for shortcuts."""
    if getattr(sys, "frozen", False):
        exe = Path(sys.executable).resolve()
        return str(exe), "", str(exe.parent)

    client_main = Path(__file__).resolve().parent / "main.py"
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    interp = pythonw if pythonw.exists() else Path(sys.executable)
    return str(interp), f'"{client_main}"', str(client_main.parent.parent)


def _generate_ico_file(icon_dir: Path) -> Path | None:
    """Create the DigiPrint brand (green plate, PC + USB + printer) .ico file for Windows shortcuts."""
    try:
        from shared.branding import render_brand_icon

        icon_dir.mkdir(parents=True, exist_ok=True)
        ico_path = icon_dir / "digiprint.ico"
        img = render_brand_icon(256, stroke=1.4)
        img.save(ico_path, format="ICO", sizes=[(256, 256), (64, 64), (32, 32), (16, 16)])
        return ico_path
    except Exception:
        return None


def _create_shortcut_file(
    lnk_path: Path,
    target: str,
    arguments: str,
    working_dir: str,
    icon_path: Path | None,
    description: str,
) -> None:
    import pythoncom  # type: ignore[import-untyped]
    import win32com.client  # type: ignore[import-untyped]

    lnk_path.parent.mkdir(parents=True, exist_ok=True)
    pythoncom.CoInitialize()
    try:
        shell = win32com.client.Dispatch("WScript.Shell")
        shortcut = shell.CreateShortcut(str(lnk_path))
        shortcut.TargetPath = target
        if arguments:
            shortcut.Arguments = arguments
        shortcut.WorkingDirectory = working_dir
        shortcut.Description = description
        if icon_path and icon_path.exists():
            shortcut.IconLocation = f"{icon_path},0"
        shortcut.Save()
    finally:
        pythoncom.CoUninitialize()


def install_client_shortcuts(icon_dir: Path) -> list[str]:
    """Create Desktop shortcut and Explorer 'Send to' shortcut."""
    target, args, workdir = _get_client_target_and_args()
    ico_path = _generate_ico_file(icon_dir)
    created: list[str] = []

    # 1. Desktop shortcut (Public Desktop when writable/admin, else User Desktop)
    public_desktop = Path(os.environ.get("PUBLIC", r"C:\Users\Public")) / "Desktop"
    user_desktop = Path.home() / "Desktop"
    desktop_dir = public_desktop if os.access(public_desktop, os.W_OK) else user_desktop
    desktop_lnk = desktop_dir / f"{APP_NAME}.lnk"
    _create_shortcut_file(
        desktop_lnk,
        target,
        args,
        workdir,
        ico_path,
        "Drop or open a document to print via DigiPrint",
    )
    created.append(str(desktop_lnk))

    # 2. Explorer 'Send to' shortcut (current user SendTo)
    appdata = os.environ.get("APPDATA")
    if appdata:
        sendto_lnk = Path(appdata) / "Microsoft" / "Windows" / "SendTo" / f"{APP_NAME}.lnk"
        _create_shortcut_file(
            sendto_lnk,
            target,
            args,
            workdir,
            ico_path,
            "Send file to DigiPrint Smart Office Printing System",
        )
        created.append(str(sendto_lnk))

    return created

