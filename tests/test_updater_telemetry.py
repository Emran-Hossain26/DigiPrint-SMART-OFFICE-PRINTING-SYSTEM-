"""Public tests: telemetry/privacy switch and the signed-update verifier (no console code needed)."""
from __future__ import annotations

import base64
import hashlib

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from shared import telemetry, updater

PRIV = Ed25519PrivateKey.generate()
PUB = base64.b64encode(PRIV.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)).decode()
BLOB = b"MZ-fake-installer-bytes" * 1000
SHA = hashlib.sha256(BLOB).hexdigest()

def test_telemetry_payload_has_no_document_fields(tmp_path):
    p = telemetry.build_payload("client", telemetry.get_install_id(tmp_path), "1.2.3.4", "h:5050")
    assert set(p) == {"install_id", "role", "version", "pc_name", "lan_ip", "host_target", "os"}
    assert telemetry.get_install_id(tmp_path) == p["install_id"]  # stable


def test_telemetry_disabled_without_url(monkeypatch, tmp_path):
    monkeypatch.delenv("DIGIPRINT_CONSOLE_URL", raising=False)
    monkeypatch.setattr(telemetry, "load_console_settings", lambda: ("", ""))
    assert telemetry.start_heartbeat("host", tmp_path) is None
    assert telemetry.checkin_blocking("client", tmp_path) is False


def test_telemetry_opt_out_env(monkeypatch, tmp_path):
    monkeypatch.setenv("DIGIPRINT_TELEMETRY", "0")
    monkeypatch.setattr(telemetry, "load_console_settings", lambda: ("http://x", "k"))
    assert telemetry.start_heartbeat("host", tmp_path) is None


def test_send_once_swallows_errors():
    def boom(**_):
        raise OSError("down")

    assert telemetry.send_once({}, "http://x", "k", client_factory=boom) is False


def test_privacy_switch_default_on_and_persisted(monkeypatch, tmp_path):
    monkeypatch.delenv("DIGIPRINT_TELEMETRY", raising=False)
    monkeypatch.setenv("DIGIPRINT_PRIVACY_FILE", str(tmp_path / "p" / "privacy.json"))
    assert telemetry.telemetry_enabled() is True          # default ON
    telemetry.set_telemetry_enabled(False)
    assert telemetry.telemetry_enabled() is False
    monkeypatch.setattr(telemetry, "load_console_settings", lambda: ("http://x", "k"))
    assert telemetry.checkin_blocking("client", tmp_path) is False   # nothing sent while off
    telemetry.set_telemetry_enabled(True)
    assert telemetry.telemetry_enabled() is True
    monkeypatch.setenv("DIGIPRINT_TELEMETRY", "0")         # env hard-off wins
    assert telemetry.telemetry_enabled() is False


@pytest.fixture(autouse=True)
def _pubkey(monkeypatch):
    from shared import constants

    monkeypatch.setattr(constants, "UPDATE_PUBLIC_KEY", PUB)


def sign(role, ver, sha=SHA):
    return base64.b64encode(PRIV.sign(f"{role}|{ver}|{sha}".encode())).decode()


def test_signature_verify():
    assert updater.verify_release_signature("host", "1.1.0", SHA, sign("host", "1.1.0"))
    assert not updater.verify_release_signature("client", "1.1.0", SHA, sign("host", "1.1.0"))
    assert not updater.verify_release_signature("host", "1.1.0", "0" * 64, sign("host", "1.1.0"))
    assert not updater.verify_release_signature("host", "1.1.0", SHA, "")
    assert not updater.verify_release_signature("host", "1.1.0", SHA, "!!!notb64")


class _Resp:
    def __init__(self, data, status=200):
        self._d, self.status_code = data, status

    def iter_bytes(self, n):
        yield self._d

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class _Client:
    data = BLOB

    def __init__(self, **kw):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def stream(self, *a, **kw):
        return _Resp(self.data)


def _info(sig=None, sha=SHA):
    return {"version": "1.1.0", "sha256": sha, "size": len(BLOB), "signature": sig or sign("host", "1.1.0"),
            "download_url": "http://x/d", "key": "k"}


def test_download_ok_and_tamper_rejected(tmp_path):
    p = updater.download_release(_info(), "host", tmp_path, client_factory=_Client)
    assert p.read_bytes() == BLOB

    class Bad(_Client):
        data = b"evil"

    with pytest.raises(RuntimeError, match="checksum"):
        updater.download_release(_info(), "host", tmp_path, client_factory=Bad)
    assert not (tmp_path / "DigiPrint-host-Setup-1.1.0.exe").exists()
    # attacker controls console: serves own file + matching hash but cannot forge signature
    evil_sha = hashlib.sha256(b"evil").hexdigest()
    with pytest.raises(RuntimeError, match="signature"):
        updater.download_release(_info(sha=evil_sha), "host", tmp_path, client_factory=Bad)
    assert not (tmp_path / "DigiPrint-host-Setup-1.1.0.exe").exists()


def test_check_update_ignores_unsigned(monkeypatch):
    monkeypatch.setattr(updater, "load_console_settings", lambda: ("http://c", "k"))

    class C(_Client):
        def get(self, *a, **kw):
            class R:
                status_code = 200

                def json(s):
                    return {"available": True, "version": "1.1.0", "sha256": SHA, "signature": "forged", "download_path": "/d", "notes": ""}
            return R()

    assert updater.check_update("host", "1.0.0", client_factory=C) is None
