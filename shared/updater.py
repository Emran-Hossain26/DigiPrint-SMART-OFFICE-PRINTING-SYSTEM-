"""Secure self-update: check the creator console, download, verify (SHA-256 + Ed25519), run installer.

An installer is only run if its SHA-256 matches AND the creator's signature over
"<role>|<version>|<sha256>" verifies with the public key built into the app. A hacked console
or network attacker therefore cannot push code to customer PCs.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import os
import sys
import tempfile
from pathlib import Path
from typing import Any, Callable

import httpx

from shared import constants
from shared.telemetry import APP_VERSION, load_console_settings

SILENT_ARGS = "/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /CLOSEAPPLICATIONS /RESTARTAPPLICATIONS /UPDATE=1"


def verify_release_signature(role: str, version: str, sha256: str, signature_b64: str, public_key_b64: str | None = None) -> bool:
    try:
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

        pub = Ed25519PublicKey.from_public_bytes(base64.b64decode(public_key_b64 or constants.UPDATE_PUBLIC_KEY))
        pub.verify(base64.b64decode(signature_b64), f"{role}|{version}|{sha256}".encode())
        return True
    except (InvalidSignature, ValueError, binascii.Error, TypeError, ImportError):
        return False


def check_update(role: str, current_version: str = APP_VERSION, client_factory: Callable[..., Any] = httpx.Client) -> dict[str, Any] | None:
    """Return update info dict if a newer, correctly signed release exists; else None."""
    url, key = load_console_settings()
    if not url or os.environ.get("DIGIPRINT_UPDATES", "1") == "0":
        return None
    try:
        with client_factory(timeout=8.0) as c:
            r = c.get(f"{url}/api/v1/update", params={"role": role, "version": current_version}, headers={"X-Registration-Key": key})
        if r.status_code != 200:
            return None
        info = r.json()
        if not info.get("available"):
            return None
        if not verify_release_signature(role, info["version"], info["sha256"], info.get("signature", "")):
            return None  # never even offer an update we could not verify
        info["download_url"] = url + info["download_path"]
        info["key"] = key
        return info
    except Exception:
        return None


def download_release(info: dict[str, Any], role: str, dest_dir: Path | None = None,
                     client_factory: Callable[..., Any] = httpx.Client,
                     progress: Callable[[int, int], None] | None = None) -> Path:
    """Download and verify. Raises RuntimeError on any problem; the bad file is deleted."""
    dest_dir = Path(dest_dir or Path(tempfile.gettempdir()) / "DigiPrint-Update")
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / f"DigiPrint-{role}-Setup-{info['version']}.exe"
    h = hashlib.sha256()
    done = 0
    try:
        with client_factory(timeout=60.0) as c, c.stream("GET", info["download_url"], headers={"X-Registration-Key": info["key"]}) as r:
            if r.status_code != 200:
                raise RuntimeError(f"Download failed (HTTP {r.status_code}).")
            with dest.open("wb") as out:
                for chunk in r.iter_bytes(1 << 20):
                    h.update(chunk)
                    out.write(chunk)
                    done += len(chunk)
                    if progress:
                        progress(done, int(info.get("size") or 0))
        if h.hexdigest() != info["sha256"]:
            raise RuntimeError("Downloaded file is corrupt (checksum mismatch).")
        if not verify_release_signature(role, info["version"], h.hexdigest(), info.get("signature", "")):
            raise RuntimeError("Update signature is not valid. Update refused.")
        return dest
    except Exception as exc:
        dest.unlink(missing_ok=True)
        if isinstance(exc, RuntimeError):
            raise
        raise RuntimeError(f"Download failed: {exc}") from exc


def launch_installer(path: Path) -> bool:
    """Run the verified installer silently with admin rights (UAC prompt if needed). Caller must then exit."""
    if sys.platform != "win32":
        return False
    import ctypes

    rc = ctypes.windll.shell32.ShellExecuteW(None, "runas", str(path), SILENT_ARGS, None, 0)
    return rc > 32
