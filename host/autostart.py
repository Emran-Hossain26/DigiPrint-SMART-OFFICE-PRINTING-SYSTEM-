"""Windows interactive desktop auto-start helper (NOT a Session 0 service)."""

from __future__ import annotations

import subprocess
import sys
import winreg
from pathlib import Path

from shared.constants import AUTOSTART_TASK_NAME

_RUN_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def get_host_launch_command() -> str:
    """Build the command string used to launch DigiPrint-Host on user logon."""
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}" --tray'
    host_main = Path(__file__).resolve().parent / "main.py"
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    interp = pythonw if pythonw.exists() else Path(sys.executable)
    return f'"{interp}" "{host_main}" --tray'


def is_autostart_enabled() -> bool:
    """Return True if HKCU Run key or logon scheduled task is configured."""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_REG_PATH, 0, winreg.KEY_READ) as key:
            winreg.QueryValueEx(key, AUTOSTART_TASK_NAME)
            return True
    except FileNotFoundError:
        pass
    except OSError:
        pass

    try:
        proc = subprocess.run(
            ["schtasks", "/Query", "/TN", AUTOSTART_TASK_NAME],
            capture_output=True,
            text=True,
            timeout=5,
            creationflags=_CREATE_NO_WINDOW,
        )
        return proc.returncode == 0
    except Exception:
        return False


def set_autostart(enabled: bool, command: str | None = None) -> tuple[bool, str]:
    """Enable or disable interactive desktop logon autostart via HKCU Run key."""
    cmd = command or get_host_launch_command()
    if enabled:
        try:
            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                _RUN_REG_PATH,
                0,
                winreg.KEY_SET_VALUE,
            ) as key:
                winreg.SetValueEx(key, AUTOSTART_TASK_NAME, 0, winreg.REG_SZ, cmd)
            return True, "Auto-start on Windows desktop logon enabled."
        except OSError as exc:
            return False, f"Failed to enable auto-start: {exc}"
    else:
        removed_any = False
        try:
            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                _RUN_REG_PATH,
                0,
                winreg.KEY_SET_VALUE,
            ) as key:
                winreg.DeleteValue(key, AUTOSTART_TASK_NAME)
                removed_any = True
        except FileNotFoundError:
            pass
        except OSError as exc:
            return False, f"Failed to disable auto-start: {exc}"

        # Also clean up scheduled task if one existed
        try:
            subprocess.run(
                ["schtasks", "/Delete", "/TN", AUTOSTART_TASK_NAME, "/F"],
                capture_output=True,
                text=True,
                timeout=5,
                creationflags=_CREATE_NO_WINDOW,
            )
        except Exception:
            pass

        msg = "Auto-start disabled." if removed_any else "Auto-start was already disabled."
        return True, msg

