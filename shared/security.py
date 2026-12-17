"""Security helpers: scrypt password hashing, tokens, DPAPI, UAC check, and IP lockout."""

from __future__ import annotations

import base64
import ctypes
import hashlib
import hmac
import secrets
import threading
import time
from typing import Any

from shared.constants import AUTH_LOCKOUT_SECONDS, MAX_AUTH_FAILURES, MIN_PASSWORD_LENGTH

CRYPTPROTECT_LOCAL_MACHINE = 0x04
CRYPTPROTECT_UI_FORBIDDEN = 0x01


def hash_password(password: str) -> dict[str, str]:
    """Hash a password with scrypt and a 16-byte random salt."""
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError(f"Password must be at least {MIN_PASSWORD_LENGTH} characters.")
    salt = secrets.token_bytes(16)
    derived = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=16384,
        r=8,
        p=1,
        dklen=32,
    )
    return {
        "algorithm": "scrypt",
        "n": "16384",
        "r": "8",
        "p": "1",
        "salt": salt.hex(),
        "hash": derived.hex(),
    }


def verify_password(password: str, stored: dict[str, Any] | None) -> bool:
    """Verify a plaintext password against a stored scrypt hash dictionary."""
    if not stored or stored.get("algorithm") != "scrypt":
        return False
    try:
        salt = bytes.fromhex(str(stored["salt"]))
        expected = bytes.fromhex(str(stored["hash"]))
        n = int(stored.get("n", 16384))
        r = int(stored.get("r", 8))
        p = int(stored.get("p", 1))
    except (KeyError, ValueError, TypeError):
        return False

    derived = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=n,
        r=r,
        p=p,
        dklen=len(expected),
    )
    return hmac.compare_digest(derived, expected)


def generate_token(nbytes: int = 32) -> str:
    """Generate a cryptographically random URL-safe token."""
    return secrets.token_urlsafe(nbytes)


def dpapi_encrypt_machine(plaintext: str) -> str:
    """Encrypt text using Windows DPAPI CRYPTPROTECT_LOCAL_MACHINE scope."""
    import win32crypt  # type: ignore[import-untyped]

    raw = plaintext.encode("utf-8")
    encrypted_bytes = win32crypt.CryptProtectData(
        raw,
        "DigiPrint",
        None,
        None,
        None,
        CRYPTPROTECT_LOCAL_MACHINE | CRYPTPROTECT_UI_FORBIDDEN,
    )
    return base64.b64encode(encrypted_bytes).decode("ascii")


def dpapi_decrypt_machine(ciphertext_b64: str) -> str:
    """Decrypt base64 ciphertext encrypted with dpapi_encrypt_machine."""
    import win32crypt  # type: ignore[import-untyped]

    encrypted_bytes = base64.b64decode(ciphertext_b64.encode("ascii"))
    _, decrypted_bytes = win32crypt.CryptUnprotectData(
        encrypted_bytes,
        None,
        None,
        None,
        CRYPTPROTECT_UI_FORBIDDEN,
    )
    return decrypted_bytes.decode("utf-8")


def is_admin() -> bool:
    """Return True if the current process runs with Windows Administrator privileges."""
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


class AuthRateLimiter:
    """Thread-safe IP-based brute-force rate limiter (5 failures -> 5-min lockout)."""

    def __init__(
        self,
        max_failures: int = MAX_AUTH_FAILURES,
        lockout_seconds: int = AUTH_LOCKOUT_SECONDS,
        clock: Any = None,
    ) -> None:
        self._max_failures = max_failures
        self._lockout_seconds = lockout_seconds
        self._clock = clock or time.monotonic
        self._lock = threading.Lock()
        # ip -> {"failures": int, "locked_until": float}
        self._records: dict[str, dict[str, float | int]] = {}

    def is_locked(self, client_ip: str) -> tuple[bool, int]:
        """Return (locked, remaining_seconds) for client_ip."""
        now = float(self._clock())
        with self._lock:
            entry = self._records.get(client_ip)
            if not entry:
                return False, 0
            locked_until = float(entry.get("locked_until", 0.0))
            if locked_until > now:
                remaining = int(max(1, round(locked_until - now)))
                return True, remaining
            if locked_until > 0.0:
                # Lockout expired; reset counter
                self._records.pop(client_ip, None)
            return False, 0

    def record_failure(self, client_ip: str) -> tuple[bool, int]:
        """Record a failed attempt. Returns (now_locked, remaining_seconds)."""
        now = float(self._clock())
        with self._lock:
            entry = self._records.get(client_ip)
            if not entry:
                entry = {"failures": 0, "locked_until": 0.0}
                self._records[client_ip] = entry

            # If previously expired, clear first
            locked_until = float(entry.get("locked_until", 0.0))
            if 0.0 < locked_until <= now:
                entry["failures"] = 0
                entry["locked_until"] = 0.0

            failures = int(entry["failures"]) + 1
            entry["failures"] = failures
            if failures >= self._max_failures:
                entry["locked_until"] = now + self._lockout_seconds
                return True, self._lockout_seconds
            return False, 0

    def record_success(self, client_ip: str) -> None:
        """Clear failure history after a successful authentication."""
        with self._lock:
            self._records.pop(client_ip, None)

