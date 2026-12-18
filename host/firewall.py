"""Idempotent Windows Firewall rules for DigiPrint-Host.

Two inbound rules, for ALL network profiles (Domain, Private and Public) but only from the LOCAL SUBNET:
  * DigiPrint-Host            TCP <port>   the web/print service
  * DigiPrint-Host-Discovery  UDP 50500    lets Clients find the Host automatically

Office networks are very often classified as "Public" by Windows. A rule limited to Private/Domain makes every
Client time out, so the rule must cover Public too; restricting it to the local subnet keeps it safe.
"""

from __future__ import annotations

import base64
import re
import subprocess
import sys
from typing import Any

from shared.constants import DISCOVERY_PORT, FIREWALL_RULE_NAME
from shared.security import is_admin

DISCOVERY_RULE_NAME = f"{FIREWALL_RULE_NAME}-Discovery"
_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _run_netsh(args: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["netsh", "advfirewall", "firewall", *args],
        capture_output=True,
        text=True,
        timeout=15,
        creationflags=_CREATE_NO_WINDOW,
    )


def rule_commands(port: int) -> list[list[str]]:
    """netsh argument lists that (re)create both rules. Pure function, easy to test."""
    port = int(port)
    common = ["dir=in", "action=allow", "profile=any", "remoteip=localsubnet", "enable=yes"]
    return [
        ["delete", "rule", f"name={FIREWALL_RULE_NAME}"],
        ["delete", "rule", f"name={DISCOVERY_RULE_NAME}"],
        ["add", "rule", f"name={FIREWALL_RULE_NAME}", "protocol=TCP", f"localport={port}", *common],
        ["add", "rule", f"name={DISCOVERY_RULE_NAME}", "protocol=UDP", f"localport={int(DISCOVERY_PORT)}", *common],
    ]


def parse_rule(output: str) -> dict[str, str]:
    """Parse `netsh advfirewall firewall show rule` text into a lowercase key -> value map."""
    fields: dict[str, str] = {}
    for line in output.splitlines():
        m = re.match(r"^\s*([A-Za-z ]+?):\s+(.*\S)\s*$", line)
        if m:
            fields.setdefault(m.group(1).strip().lower(), m.group(2).strip())
    return fields


def evaluate_rule(output: str, port: int) -> dict[str, Any]:
    """Decide whether a TCP rule really lets LAN Clients in, whatever the network profile is."""
    f = parse_rule(output)
    profiles = f.get("profiles", "").lower()
    profile_ok = "any" in profiles or "all" in profiles or ("public" in profiles and "private" in profiles)
    port_ok = str(int(port)) in [p.strip() for p in f.get("localport", "").split(",")]
    enabled = f.get("enabled", "").lower() == "yes"
    allow = f.get("action", "").lower() == "allow"
    return {
        "port_matches": port_ok,
        "profile_ok": profile_ok,
        "enabled": enabled and allow,
        "profiles": f.get("profiles", ""),
        "remote_ip": f.get("remoteip", ""),
    }


def get_firewall_status(port: int) -> dict[str, Any]:
    """Inspect the DigiPrint-Host firewall rule. `ok` is True only if Clients can really connect."""
    try:
        proc = _run_netsh(["show", "rule", f"name={FIREWALL_RULE_NAME}"])
        if proc.returncode != 0:
            return {
                "exists": False, "ok": False, "port_matches": False, "profile_ok": False,
                "rule_name": FIREWALL_RULE_NAME, "detail": "Firewall rule not found.",
            }
        verdict = evaluate_rule(proc.stdout, port)
        ok = verdict["port_matches"] and verdict["profile_ok"] and verdict["enabled"]
        return {
            "exists": True,
            "ok": ok,
            "port_matches": verdict["port_matches"],
            "profile_ok": verdict["profile_ok"],
            "profiles": verdict["profiles"],
            "rule_name": FIREWALL_RULE_NAME,
            "detail": proc.stdout.strip(),
        }
    except Exception as exc:
        return {
            "exists": False, "ok": False, "port_matches": False, "profile_ok": False,
            "rule_name": FIREWALL_RULE_NAME, "detail": str(exc),
        }


def ensure_firewall_rule(port: int) -> tuple[bool, str]:
    """Create/update both inbound rules (needs Administrator)."""
    if not is_admin():
        return False, "Administrator privileges are required to update Windows Firewall rules."
    try:
        failures = []
        for args in rule_commands(port):
            proc = _run_netsh(args)
            if args[0] == "add" and proc.returncode != 0:
                failures.append(proc.stderr.strip() or proc.stdout.strip() or "netsh failed")
        if failures:
            return False, "Failed to add firewall rule: " + "; ".join(failures)
        return True, (
            f"Firewall rule '{FIREWALL_RULE_NAME}' enabled for TCP port {int(port)} "
            "(all network profiles, local subnet only)."
        )
    except Exception as exc:
        return False, f"Firewall error: {exc}"


def _elevated_script(port: int) -> str:
    lines = []
    for args in rule_commands(port):
        quoted = " ".join(f'"{a}"' if " " in a else a for a in args)
        lines.append(f"netsh advfirewall firewall {quoted} | Out-Null")
    return "\n".join(lines)


def ensure_firewall_rule_elevated(port: int) -> tuple[bool, str]:
    """Same as ensure_firewall_rule, but asks Windows for Administrator rights (UAC prompt) when needed.

    Used by the Host panel's "Apply Rule" button, so a normal-user Host can still repair its firewall.
    """
    if is_admin():
        return ensure_firewall_rule(port)
    if sys.platform != "win32":
        return False, "Windows only."
    try:
        encoded = base64.b64encode(_elevated_script(port).encode("utf-16-le")).decode()
        outer = (
            "Start-Process powershell -Verb RunAs -Wait -WindowStyle Hidden "
            f"-ArgumentList '-NoProfile','-ExecutionPolicy','Bypass','-EncodedCommand','{encoded}'"
        )
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", outer],
            capture_output=True, text=True, timeout=120, creationflags=_CREATE_NO_WINDOW,
        )
        status = get_firewall_status(port)
        if status.get("ok"):
            return True, "Firewall rule applied (all network profiles, local subnet only)."
        if proc.returncode != 0 or "canceled" in (proc.stderr or "").lower():
            return False, "Windows did not grant Administrator permission. Click Apply Rule again and choose Yes."
        return False, "The rule could not be verified after applying it. Run DigiPrint Host as Administrator."
    except Exception as exc:
        return False, f"Firewall error: {exc}"


def remove_firewall_rule() -> tuple[bool, str]:
    """Remove both DigiPrint firewall rules if present."""
    if not is_admin():
        return False, "Administrator privileges required."
    try:
        ok = True
        for name in (FIREWALL_RULE_NAME, DISCOVERY_RULE_NAME):
            proc = _run_netsh(["delete", "rule", f"name={name}"])
            ok = ok and proc.returncode == 0
        return ok, f"Removed firewall rules '{FIREWALL_RULE_NAME}'." if ok else "Some rules were not found."
    except Exception as exc:
        return False, str(exc)
