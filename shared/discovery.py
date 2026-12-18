"""LAN auto-discovery so Clients never need to guess the Host's IP address or port.

Host: a tiny UDP responder (port DISCOVERY_PORT). Client: broadcast a probe, collect replies.
Only *finding* is automatic: the user always confirms which Host to use (a stranger on the LAN must not be able
to make a Client send its saved password to a different machine).
"""

from __future__ import annotations

import ipaddress
import json
import socket
import threading
import time
from typing import Any, Callable

from shared.constants import APP_NAME, DISCOVERY_PORT

MAGIC = b"DIGIPRINT-DISCOVER-1"


class DiscoveryResponder:
    """Answers discovery probes with this Host's name, TCP port and version."""

    def __init__(self, info_fn: Callable[[], dict[str, Any]], bind: tuple[str, int] = ("", DISCOVERY_PORT)) -> None:
        self._info_fn = info_fn
        self._bind = bind
        self._stop = threading.Event()
        self._sock: socket.socket | None = None
        self._thread: threading.Thread | None = None
        self.port = bind[1]

    def start(self) -> bool:
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind(self._bind)
            sock.settimeout(0.5)
        except OSError:
            return False
        self._sock = sock
        self.port = sock.getsockname()[1]
        self._thread = threading.Thread(target=self._loop, name="DigiPrintDiscovery", daemon=True)
        self._thread.start()
        return True

    def _loop(self) -> None:
        assert self._sock is not None
        while not self._stop.is_set():
            try:
                data, addr = self._sock.recvfrom(256)
            except socket.timeout:
                continue
            except OSError:
                return
            if data.strip() != MAGIC:
                continue
            try:
                reply = {"app": APP_NAME, **self._info_fn()}
                self._sock.sendto(json.dumps(reply).encode("utf-8"), addr)
            except Exception:
                pass

    def stop(self) -> None:
        self._stop.set()
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass


def _broadcast_targets(port: int) -> list[tuple[str, int]]:
    targets = {("255.255.255.255", port)}
    try:
        from shared.network_utils import list_lan_ipv4_candidates

        for c in list_lan_ipv4_candidates():
            net = ipaddress.ip_network(f"{c.ip}/{c.netmask}", strict=False)
            targets.add((str(net.broadcast_address), port))
    except Exception:
        pass
    return sorted(targets)


def discover_hosts(
    timeout: float = 1.6,
    targets: list[tuple[str, int]] | None = None,
) -> list[dict[str, Any]]:
    """Broadcast a probe and return [{name, ip, port, version}] for every DigiPrint Host that answers."""
    found: dict[tuple[str, int], dict[str, Any]] = {}
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.settimeout(0.3)
        for t in targets if targets is not None else _broadcast_targets(DISCOVERY_PORT):
            try:
                sock.sendto(MAGIC, t)
            except OSError:
                continue
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                data, addr = sock.recvfrom(2048)
            except socket.timeout:
                continue
            except OSError:
                break
            try:
                msg = json.loads(data.decode("utf-8"))
                if msg.get("app") != APP_NAME:
                    continue
                port = int(msg["port"])
                found[(addr[0], port)] = {
                    "name": str(msg.get("name", ""))[:64],
                    "ip": addr[0],
                    "port": port,
                    "version": str(msg.get("version", ""))[:16],
                }
            except (ValueError, KeyError, TypeError):
                continue
    finally:
        sock.close()
    return list(found.values())
