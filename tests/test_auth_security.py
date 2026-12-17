"""Security tests for scrypt hashing, DPAPI, no plaintext config, and rate limiting."""

from __future__ import annotations

from pathlib import Path

import pytest

from host.config import HostConfigManager
from shared.security import (
    AuthRateLimiter,
    dpapi_decrypt_machine,
    dpapi_encrypt_machine,
    hash_password,
    verify_password,
)


def test_scrypt_hashing_and_no_plaintext_on_disk(tmp_path: Path) -> None:
    secret = "DigiPrintSecret!2026"
    hashed = hash_password(secret)
    assert hashed["algorithm"] == "scrypt"
    assert verify_password(secret, hashed) is True
    assert verify_password("WrongPassword", hashed) is False

    mgr = HostConfigManager(data_dir=tmp_path / "host_data")
    mgr.set_credentials("hr_admin", secret)
    assert mgr.verify_credentials("hr_admin", secret) is True
    assert mgr.verify_credentials("hr_admin", "badpass") is False

    raw_json = mgr.config_path.read_text(encoding="utf-8")
    assert secret not in raw_json
    assert '"password":' not in raw_json


def test_auth_rate_limiter_5_failures_lockout() -> None:
    fake_now = [1000.0]
    limiter = AuthRateLimiter(max_failures=5, lockout_seconds=300, clock=lambda: fake_now[0])
    ip = "192.168.1.45"

    for idx in range(4):
        locked, _ = limiter.record_failure(ip)
        assert locked is False, f"Attempt {idx + 1} should not lock yet"

    locked, remaining = limiter.record_failure(ip)
    assert locked is True
    assert remaining == 300

    is_locked, rem = limiter.is_locked(ip)
    assert is_locked is True
    assert rem == 300

    # Advance 299s -> still locked
    fake_now[0] += 299.0
    is_locked, _ = limiter.is_locked(ip)
    assert is_locked is True

    # Advance past 300s -> unlocked
    fake_now[0] += 2.0
    is_locked, _ = limiter.is_locked(ip)
    assert is_locked is False

    # Success clears failure count
    limiter.record_failure(ip)
    limiter.record_success(ip)
    assert limiter.is_locked(ip) == (False, 0)


def test_windows_dpapi_machine_roundtrip() -> None:
    pytest.importorskip("win32crypt")
    secret = "PrinterPass#HR1"
    encrypted = dpapi_encrypt_machine(secret)
    assert encrypted != secret
    assert secret not in encrypted
    assert dpapi_decrypt_machine(encrypted) == secret

