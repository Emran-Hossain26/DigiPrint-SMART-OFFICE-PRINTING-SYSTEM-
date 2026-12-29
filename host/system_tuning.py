"""Host workstation readiness: power settings (Sleep / USB selective suspend) and Bangla font checks."""

from __future__ import annotations

import re
import subprocess
from typing import Any

from shared.constants import OFFICE_EXTENSIONS, WEB_TEXT_EXTENSIONS
from shared.security import is_admin

_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

# Windows power setting GUIDs (USB subgroup / USB selective suspend setting).
_USB_SUBGROUP = "2a737441-1930-4402-8d77-b2bebba308a3"
_USB_SUSPEND_SETTING = "48e6b7a6-50f5-4782-a5d4-53bb8f07e226"

REQUIRED_FONTS: tuple[str, ...] = ("SutonnyMJ", "Nikosh", "Kalpurush", "SolaimanLipi", "Siyam Rupali", "AdorshoLipi", "Mukti")

_HEX_RE = re.compile(r"0x[0-9a-fA-F]{8}")


def _run_powercfg(args: list[str]) -> tuple[int, str]:
    """Run powercfg and return (exit code, combined output)."""
    try:
        proc = subprocess.run(
            ["powercfg", *args],
            capture_output=True,
            text=True,
            timeout=20,
            creationflags=_CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return 1, type(exc).__name__
    return proc.returncode, (proc.stdout or "") + (proc.stderr or "")


def parse_ac_value(query_output: str) -> int | None:
    """Return the AC power setting index from `powercfg /query` output (language independent).

    The output ends with the AC value followed by the DC value, both as 0x%08x.
    """
    values = _HEX_RE.findall(query_output or "")
    if len(values) < 2:
        return None
    return int(values[-2], 16)


def get_power_status() -> dict[str, Any]:
    """Read current AC sleep / hibernate timeouts and USB selective suspend state."""
    rc1, out1 = _run_powercfg(["/query", "SCHEME_CURRENT", "SUB_SLEEP", "STANDBYIDLE"])
    rc2, out2 = _run_powercfg(["/query", "SCHEME_CURRENT", "SUB_SLEEP", "HIBERNATEIDLE"])
    rc3, out3 = _run_powercfg(["/query", "SCHEME_CURRENT", _USB_SUBGROUP, _USB_SUSPEND_SETTING])

    sleep_s = parse_ac_value(out1) if rc1 == 0 else None
    hib_s = parse_ac_value(out2) if rc2 == 0 else None
    usb = parse_ac_value(out3) if rc3 == 0 else None

    sleep_never = sleep_s == 0
    hibernate_never = hib_s in (0, None) if rc2 == 0 else None
    usb_disabled = (usb == 0) if usb is not None else None
    known = sleep_s is not None and usb is not None
    all_ok = bool(known and sleep_never and usb_disabled and hibernate_never is not False)

    return {
        "sleep_never": sleep_never if sleep_s is not None else None,
        "sleep_minutes": None if sleep_s is None else sleep_s // 60,
        "hibernate_never": hibernate_never,
        "usb_suspend_disabled": usb_disabled,
        "all_ok": all_ok,
        "readable": known,
    }


def apply_power_fixes() -> dict[str, Any]:
    """Set Sleep = Never and USB selective suspend = Disabled on the active plan (plugged in).

    Requires Administrator rights. Never raises; returns {ok, message, status}.
    """
    if not is_admin():
        return {
            "ok": False,
            "message": "Administrator rights required. Right-click DigiPrint-Host and choose Run as administrator.",
            "status": get_power_status(),
        }

    steps = [
        ["/change", "standby-timeout-ac", "0"],
        ["/change", "hibernate-timeout-ac", "0"],
        ["/setacvalueindex", "SCHEME_CURRENT", _USB_SUBGROUP, _USB_SUSPEND_SETTING, "0"],
        ["/setactive", "SCHEME_CURRENT"],
    ]
    failed = 0
    for args in steps:
        rc, _out = _run_powercfg(args)
        if rc != 0:
            failed += 1

    status = get_power_status()
    if failed == 0 and status["all_ok"]:
        message = "Power settings fixed: Sleep = Never and USB Selective Suspend = Disabled."
        ok = True
    elif failed == 0:
        message = "Commands ran, but Windows still reports different values (a power policy may override them)."
        ok = False
    else:
        message = f"{failed} power setting step(s) failed. Check that a power plan is active and Group Policy allows changes."
        ok = False
    return {"ok": ok, "message": message, "status": status}


# ---------------- Fonts ----------------


def _installed_font_names() -> set[str]:
    """Lower-cased names of installed fonts from the machine and current-user font registry."""
    names: set[str] = set()
    try:
        import winreg
    except ImportError:  # non-Windows (tests on other platforms)
        return names

    for hive, path in (
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts"),
        (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts"),
    ):
        try:
            with winreg.OpenKey(hive, path) as key:
                index = 0
                while True:
                    try:
                        value_name, _data, _type = winreg.EnumValue(key, index)
                    except OSError:
                        break
                    names.add(re.sub(r"\s*\((TrueType|OpenType|All res)\)\s*$", "", value_name, flags=re.I).lower())
                    index += 1
        except OSError:
            continue
    return names


def get_font_status(required: tuple[str, ...] = REQUIRED_FONTS) -> dict[str, Any]:
    """Report which of the required Bangla fonts are installed on the Host."""
    installed = _installed_font_names()
    fonts = []
    for name in required:
        # Check for exact or partial matches (e.g. "Nikosh" in "Nikosh Light")
        found = any(name.lower() in item.lower() for item in installed)
        fonts.append({"name": name, "installed": found})

    return {
        "fonts": fonts,
        "missing": [f["name"] for f in fonts if not f["installed"]],
        "readable": bool(installed),
    }


def build_font_notice(ext: str, missing_fonts: list[str] | None = None) -> dict[str, str] | None:
    """User-facing note for files rendered with the Host's own fonts (Office, HTML, text)."""
    ext = (ext or "").lower()
    if ext not in OFFICE_EXTENSIONS and ext not in WEB_TEXT_EXTENSIONS:
        return None
    if ext == ".csv":
        return None

    message = (
        "This file was rendered on the Host PC using the Host's fonts. "
        "If your document uses a font the Host does not have, the layout may change. "
        "For exact fonts, save it as PDF on your PC and upload the PDF."
    )
    missing = [m for m in (missing_fonts or []) if m]
    if missing:
        return {
            "level": "warn",
            "message": f"{message} Not installed on the Host: {', '.join(missing)}.",
        }
    return {"level": "info", "message": message}
