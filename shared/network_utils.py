"""LAN IPv4 detection, free port selection, and Windows network profile checks."""

from __future__ import annotations

import ipaddress
import socket
import subprocess
from dataclasses import dataclass
from typing import Any

import psutil

from shared.constants import DEFAULT_PORT, PORT_SCAN_LIMIT

_VIRTUAL_ADAPTER_KEYWORDS = (
    "loopback",
    "virtual",
    "vbox",
    "virtualbox",
    "vmware",
    "hyper-v",
    "vethernet",
    "wsl",
    "docker",
    "tun",
    "tap",
    "wireguard",
    "openvpn",
    "tailscale",
    "zerotier",
    "nord",
    "proton",
    "hamachi",
    "isatap",
    "teredo",
    "bluetooth",
)


@dataclass(frozen=True)
class NetworkInterfaceCandidate:
    """Represents a physical LAN IPv4 candidate interface."""

    interface: str
    ip: str
    netmask: str | None
    is_up: bool
    is_private: bool
    is_primary_route: bool


def _is_virtual_adapter(name: str) -> bool:
    lowered = name.lower()
    return any(keyword in lowered for keyword in _VIRTUAL_ADAPTER_KEYWORDS)


def _is_usable_lan_ipv4(ip_str: str) -> tuple[bool, bool]:
    """Return (is_usable, is_rfc1918_private) for an IPv4 string."""
    try:
        ip_obj = ipaddress.IPv4Address(ip_str)
    except ipaddress.AddressValueError:
        return False, False

    if ip_obj.is_loopback or ip_obj.is_link_local or ip_obj.is_multicast or ip_obj.is_unspecified:
        return False, False

    # Exclude CGNAT 100.64.0.0/10 commonly used by Tailscale/CGNAT VPNs
    cgnat_net = ipaddress.IPv4Network("100.64.0.0/10")
    if ip_obj in cgnat_net:
        return False, False

    return True, ip_obj.is_private


def get_default_outbound_ip() -> str | None:
    """Detect the local IPv4 used for default outbound routing without sending packets."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.settimeout(0.5)
            sock.connect(("8.8.8.8", 80))
            ip = sock.getsockname()[0]
            usable, _ = _is_usable_lan_ipv4(ip)
            return ip if usable else None
    except OSError:
        return None


def list_lan_ipv4_candidates() -> list[NetworkInterfaceCandidate]:
    """Enumerate usable physical LAN IPv4 addresses sorted by best priority."""
    addrs = psutil.net_if_addrs()
    stats = psutil.net_if_stats()
    outbound_ip = get_default_outbound_ip()
    candidates: list[NetworkInterfaceCandidate] = []

    for iface_name, addr_list in addrs.items():
        if _is_virtual_adapter(iface_name):
            continue
        iface_stat = stats.get(iface_name)
        is_up = bool(iface_stat.isup) if iface_stat else True
        if not is_up:
            continue

        for addr in addr_list:
            if addr.family != socket.AF_INET:
                continue
            usable, is_private = _is_usable_lan_ipv4(addr.address)
            if not usable:
                continue
            candidates.append(
                NetworkInterfaceCandidate(
                    interface=iface_name,
                    ip=addr.address,
                    netmask=addr.netmask,
                    is_up=is_up,
                    is_private=is_private,
                    is_primary_route=(addr.address == outbound_ip),
                )
            )

    candidates.sort(
        key=lambda c: (
            not c.is_primary_route,
            not c.is_private,
            c.interface.lower(),
            c.ip,
        )
    )
    return candidates


def pick_primary_lan_ip() -> str:
    """Return the best LAN IPv4 address for the host, falling back cleanly."""
    candidates = list_lan_ipv4_candidates()
    if candidates:
        return candidates[0].ip
    outbound = get_default_outbound_ip()
    if outbound:
        return outbound
    return "127.0.0.1"


def is_port_available(port: int, host: str = "0.0.0.0") -> bool:
    """Check if a TCP port can be bound on the given host address."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind((host, port))
            return True
    except OSError:
        return False


def find_free_port(
    preferred_port: int = DEFAULT_PORT,
    host: str = "0.0.0.0",
    max_tries: int = PORT_SCAN_LIMIT,
) -> int:
    """Return preferred_port if free, otherwise the next available port."""
    for offset in range(max_tries):
        candidate = preferred_port + offset
        if candidate > 65535:
            break
        if is_port_available(candidate, host=host):
            return candidate
    raise RuntimeError(
        f"No free TCP port found starting from {preferred_port} within {max_tries} ports."
    )


def get_active_windows_network_profile() -> dict[str, Any]:
    """Check active Windows network profile (Public vs Private/Domain)."""
    try:
        proc = subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                "Get-NetConnectionProfile | Select-Object -Property Name,NetworkCategory | ConvertTo-Json -Compress",
            ],
            capture_output=True,
            text=True,
            timeout=5,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            return {"profiles": [], "has_public_profile": False, "error": proc.stderr.strip() or None}

        import json

        parsed = json.loads(proc.stdout.strip())
        items = parsed if isinstance(parsed, list) else [parsed]
        # NetworkCategory in PowerShell may be numeric (0=Public, 1=Private, 2=DomainAuthenticated) or string
        category_map = {0: "Public", 1: "Private", 2: "DomainAuthenticated"}
        normalized: list[dict[str, str]] = []
        has_public = False
        for item in items:
            raw_cat = item.get("NetworkCategory")
            if isinstance(raw_cat, int):
                cat = category_map.get(raw_cat, str(raw_cat))
            else:
                cat = str(raw_cat or "Unknown")
            if cat.lower() == "public":
                has_public = True
            normalized.append({"name": str(item.get("Name", "")), "category": cat})
        return {"profiles": normalized, "has_public_profile": has_public, "error": None}
    except Exception as exc:
        return {"profiles": [], "has_public_profile": False, "error": str(exc)}


def get_network_info() -> dict[str, Any]:
    """Return hostname, primary IP, and candidate interfaces."""
    candidates = list_lan_ipv4_candidates()
    return {
        "hostname": socket.gethostname(),
        "primary_ip": candidates[0].ip if candidates else pick_primary_lan_ip(),
        "candidates": [
            {
                "interface": c.interface,
                "ip": c.ip,
                "netmask": c.netmask,
                "is_primary_route": c.is_primary_route,
            }
            for c in candidates
        ],
    }

