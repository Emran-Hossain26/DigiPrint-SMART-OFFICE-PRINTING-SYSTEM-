"""Host configuration manager (no plaintext passwords, log_filenames=False default)."""

from __future__ import annotations

import hmac
import json
import os
import threading
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from shared.constants import DEFAULT_MAX_UPLOAD_MB, DEFAULT_PORT
from shared.network_utils import pick_primary_lan_ip
from shared.security import hash_password, verify_password


def get_default_host_data_dir() -> Path:
    """Return the default writable Host data directory."""
    override = os.environ.get("DIGIPRINT_HOST_DATA_DIR")
    if override:
        return Path(override)
    program_data = os.environ.get("LocalAppData") or os.environ.get("ProgramData") or r"C:\ProgramData"
    return Path(program_data) / "DigiPrint"


@dataclass
class HostConfig:
    """Serializable configuration for DigiPrint-Host."""

    host_ip: str = ""
    port: int = DEFAULT_PORT
    username: str = ""
    password_hash: dict[str, str] = field(default_factory=dict)
    color_queue: str = ""
    bw_queue: str = ""
    dry_run: bool = False
    autostart: bool = False
    log_filenames: bool = False  # Strictly OFF by default (HR privacy)
    max_upload_mb: int = DEFAULT_MAX_UPLOAD_MB
    session_secret: str = ""

    def to_public_dict(self) -> dict[str, Any]:
        """Return config dictionary without sensitive secret/hash fields."""
        return {
            "host_ip": self.host_ip,
            "port": self.port,
            "username": self.username,
            "has_credentials": bool(self.username and self.password_hash),
            "color_queue": self.color_queue,
            "bw_queue": self.bw_queue,
            "dry_run": self.dry_run,
            "autostart": self.autostart,
            "log_filenames": self.log_filenames,
            "max_upload_mb": self.max_upload_mb,
        }


class HostConfigManager:
    """Thread-safe JSON persistence for HostConfig."""

    def __init__(self, data_dir: str | Path | None = None) -> None:
        self.data_dir = Path(data_dir) if data_dir else get_default_host_data_dir()
        self.config_path = self.data_dir / "config.json"
        self.temp_dir = self.data_dir / "temp"
        self.logs_dir = self.data_dir / "logs"
        self.dry_run_dir = self.data_dir / "dry_run_output"
        self._lock = threading.RLock()
        self._config = self._load_or_init()

    def ensure_dirs(self) -> None:
        """Create required Host data subdirectories."""
        for directory in (self.data_dir, self.temp_dir, self.logs_dir, self.dry_run_dir):
            directory.mkdir(parents=True, exist_ok=True)

    def _load_or_init(self) -> HostConfig:
        self.ensure_dirs()
        if not self.config_path.exists():
            cfg = HostConfig(host_ip=pick_primary_lan_ip(), port=DEFAULT_PORT)
            self._write_locked(cfg)
            return cfg

        try:
            raw = json.loads(self.config_path.read_text(encoding="utf-8"))
        except Exception:
            raw = {}

        # Never preserve any accidentally injected plaintext password key
        raw.pop("password", None)
        cfg = HostConfig(
            host_ip=str(raw.get("host_ip") or pick_primary_lan_ip()),
            port=int(raw.get("port") or DEFAULT_PORT),
            username=str(raw.get("username") or ""),
            password_hash=dict(raw.get("password_hash") or {}),
            color_queue=str(raw.get("color_queue") or ""),
            bw_queue=str(raw.get("bw_queue") or ""),
            dry_run=bool(raw.get("dry_run", False)),
            autostart=bool(raw.get("autostart", False)),
            log_filenames=bool(raw.get("log_filenames", False)),
            max_upload_mb=int(raw.get("max_upload_mb") or DEFAULT_MAX_UPLOAD_MB),
            session_secret=str(raw.get("session_secret") or ""),
        )
        return cfg

    def _write_locked(self, cfg: HostConfig) -> None:
        self.ensure_dirs()
        payload = asdict(cfg)
        payload.pop("password", None)
        tmp_path = self.config_path.with_suffix(".json.tmp")
        tmp_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        tmp_path.replace(self.config_path)

    def get(self) -> HostConfig:
        """Return a copy of the current configuration."""
        with self._lock:
            return HostConfig(**asdict(self._config))

    def update(self, **kwargs: Any) -> HostConfig:
        """Update allowed configuration fields and persist to disk."""
        with self._lock:
            for key, value in kwargs.items():
                if key in ("password", "password_hash"):
                    continue
                if hasattr(self._config, key):
                    setattr(self._config, key, value)
            self._write_locked(self._config)
            return HostConfig(**asdict(self._config))

    def set_credentials(self, username: str, password: str) -> HostConfig:
        """Set username and scrypt-hashed password (no plaintext stored)."""
        clean_user = username.strip()
        if not clean_user:
            raise ValueError("Username cannot be empty.")
        pwd_hash = hash_password(password)
        with self._lock:
            self._config.username = clean_user
            self._config.password_hash = pwd_hash
            self._write_locked(self._config)
            return HostConfig(**asdict(self._config))

    def verify_credentials(self, username: str, password: str) -> bool:
        """Constant-time credential verification."""
        with self._lock:
            if not self._config.username or not self._config.password_hash:
                return False
            user_ok = hmac.compare_digest(
                username.strip().encode("utf-8"),
                self._config.username.encode("utf-8"),
            )
            pwd_ok = verify_password(password, self._config.password_hash)
            return user_ok and pwd_ok

    def has_credentials(self) -> bool:
        """Return True if host admin credentials have been configured."""
        with self._lock:
            return bool(self._config.username and self._config.password_hash)

