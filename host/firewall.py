"""Idempotent Windows Firewall rule manager for DigiPrint-Host."""

from __future__ import annotations

import subprocess
from typing import Any

from shared.constants import FIREWALL_RULE_NAME
from shared.security import is_admin

_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _run_netsh(args: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["netsh", "advfirewall", "firewall", *args],
        capture_output=True,
        text=True,
        timeout=10,
        creationflags=_CREATE_NO_WINDOW,
    )


def get_firewall_status(port: int) -> dict[str, Any]:
    """Inspect whether the DigiPrint-Host firewall rule exists and matches port."""
    try:
        proc = _run_netsh(["show", "rule", f"name={FIREWALL_RULE_NAME}"])
        if proc.returncode != 0:
            return {
                "exists": False,
                "port_matches": False,
                "rule_name": FIREWALL_RULE_NAME,
                "detail": "Firewall rule not found.",
            }
        output = proc.stdout
        port_matches = f"LocalPort:                            {port}" in output or (
            str(port) in output
        )
        return {
            "exists": True,
            "port_matches": port_matches,
            "rule_name": FIREWALL_RULE_NAME,
            "detail": output.strip(),
        }
    except Exception as exc:
        return {
            "exists": False,
            "port_matches": False,
            "rule_name": FIREWALL_RULE_NAME,
            "detail": str(exc),
        }


def ensure_firewall_rule(port: int) -> tuple[bool, str]:
    """Idempotently create or update inbound TCP firewall rule on private/domain profiles."""
    if not is_admin():
        return (
            False,
            "Administrator privileges are required to update Windows Firewall rules.",
        )

    try:
        # Remove any stale rule with the same name so port changes stay idempotent
        _run_netsh(["delete", "rule", f"name={FIREWALL_RULE_NAME}"])
        add_proc = _run_netsh(
            [
                "add",
                "rule",
                f"name={FIREWALL_RULE_NAME}",
                "dir=in",
                "action=allow",
                "protocol=TCP",
                f"localport={int(port)}",
                "profile=private,domain",
                "enable=yes",
            ]
        )
        if add_proc.returncode == 0:
            return (
                True,
                f"Firewall rule '{FIREWALL_RULE_NAME}' enabled for TCP port {port} (Private/Domain).",
            )
        err = add_proc.stderr.strip() or add_proc.stdout.strip() or "netsh failed"
        return False, f"Failed to add firewall rule: {err}"
    except Exception as exc:
        return False, f"Firewall error: {exc}"


def remove_firewall_rule() -> tuple[bool, str]:
    """Remove the DigiPrint-Host firewall rule if present."""
    if not is_admin():
        return False, "Administrator privileges required."
    try:
        proc = _run_netsh(["delete", "rule", f"name={FIREWALL_RULE_NAME}"])
        if proc.returncode == 0:
            return True, f"Removed firewall rule '{FIREWALL_RULE_NAME}'."
        return False, proc.stderr.strip() or proc.stdout.strip()
    except Exception as exc:
        return False, str(exc)

