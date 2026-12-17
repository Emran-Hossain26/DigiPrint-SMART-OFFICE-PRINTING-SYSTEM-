"""Machine-scoped DPAPI client configuration store in C:\\ProgramData\\DigiPrint."""

from __future__ import annotations

import json
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from shared.constants import DEFAULT_PORT
from shared.security import dpapi_decrypt_machine, dpapi_encrypt_machine, is_admin

_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def get_default_client_data_dir() -> Path:
    """Return C:\\ProgramData\\DigiPrint or override directory."""
    override = os.environ.get("DIGIPRINT_CLIENT_DATA_DIR")
    if override:
        return Path(override)
    program_data = os.environ.get("ProgramData") or r"C:\ProgramData"
    return Path(program_data) / "DigiPrint"


@dataclass
class ClientConfig:
    """Decrypted runtime client configuration."""

    host: str
    port: int
    username: str
    password: str
    client_name: str = ""

    @property
    def base_url(self) -> str:
        return f"http://{self.host.strip()}:{int(self.port)}"


def _apply_programdata_acls(config_dir: Path, config_file: Path) -> None:
    """Grant Administrators full control and standard Users read-only access."""
    if not is_admin():
        return
    try:
        # Remove inherited write perms and grant Users read-only, Administrators full
        subprocess.run(
            [
                "icacls",
                str(config_dir),
                "/grant",
                "BUILTIN\\Administrators:(OI)(CI)F",
                "/grant",
                "BUILTIN\\Users:(OI)(CI)RX",
            ],
            capture_output=True,
            text=True,
            timeout=8,
            creationflags=_CREATE_NO_WINDOW,
        )
        subprocess.run(
            [
                "icacls",
                str(config_file),
                "/inheritance:r",
                "/grant:r",
                "BUILTIN\\Administrators:F",
                "SYSTEM:F",
                "BUILTIN\\Users:R",
            ],
            capture_output=True,
            text=True,
            timeout=8,
            creationflags=_CREATE_NO_WINDOW,
        )
    except Exception:
        pass


class ClientConfigStore:
    """Persists Client config with DPAPI CRYPTPROTECT_LOCAL_MACHINE credential protection."""

    def __init__(self, data_dir: str | Path | None = None) -> None:
        self.data_dir = Path(data_dir) if data_dir else get_default_client_data_dir()
        self.config_path = self.data_dir / "config.json"

    def exists(self) -> bool:
        return self.config_path.exists() and self.config_path.is_file()

    def save(self, cfg: ClientConfig) -> Path:
        """Encrypt password with machine-scoped DPAPI and write config.json."""
        self.data_dir.mkdir(parents=True, exist_ok=True)
        encrypted_pwd = dpapi_encrypt_machine(cfg.password)
        payload: dict[str, Any] = {
            "host": cfg.host.strip(),
            "port": int(cfg.port or DEFAULT_PORT),
            "username": cfg.username.strip(),
            "encrypted_password": encrypted_pwd,
            "client_name": cfg.client_name.strip(),
        }
        tmp = self.config_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        tmp.replace(self.config_path)
        _apply_programdata_acls(self.data_dir, self.config_path)
        return self.config_path

    def load(self) -> ClientConfig:
        """Load config.json and decrypt DPAPI credential for normal-user launch."""
        if not self.exists():
            raise FileNotFoundError("Client configuration not found. Run Setup (Admin) first.")
        raw = json.loads(self.config_path.read_text(encoding="utf-8"))
        enc_pwd = str(raw.get("encrypted_password") or "")
        if not enc_pwd:
            raise ValueError("Stored credential missing in Client config.")
        password = dpapi_decrypt_machine(enc_pwd)
        return ClientConfig(
            host=str(raw.get("host") or "").strip(),
            port=int(raw.get("port") or DEFAULT_PORT),
            username=str(raw.get("username") or "").strip(),
            password=password,
            client_name=str(raw.get("client_name") or "").strip(),
        )

    def load_public_defaults(self) -> dict[str, Any]:
        """Load non-secret config fields for pre-filling the Setup UI."""
        if not self.exists():
            return {"host": "", "port": DEFAULT_PORT, "username": "", "client_name": ""}
        try:
            raw = json.loads(self.config_path.read_text(encoding="utf-8"))
            return {
                "host": str(raw.get("host") or ""),
                "port": int(raw.get("port") or DEFAULT_PORT),
                "username": str(raw.get("username") or ""),
                "client_name": str(raw.get("client_name") or ""),
            }
        except Exception:
            return {"host": "", "port": DEFAULT_PORT, "username": "", "client_name": ""}

