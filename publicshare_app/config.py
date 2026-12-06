"""Configuration management and path helpers for PublicShare."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
import json
from pathlib import Path
import secrets
import sys
import threading
from typing import Any


DEFAULT_ALLOWED_EXTENSIONS = [
    "pdf",
    "doc",
    "docx",
    "xls",
    "xlsx",
    "ppt",
    "pptx",
    "txt",
    "md",
    "csv",
    "json",
    "jpg",
    "jpeg",
    "png",
    "gif",
    "webp",
    "svg",
    "mp4",
    "webm",
    "mov",
    "mp3",
    "wav",
    "zip",
    "rar",
    "7z",
]

DEFAULT_BLOCKED_EXTENSIONS = [
    "exe",
    "bat",
    "cmd",
    "ps1",
    "vbs",
    "msi",
    "scr",
    "com",
    "pif",
    "reg",
]

MAX_UPLOAD_PRESETS_MB = {
    "100 MB": 100,
    "500 MB": 500,
    "1 GB": 1024,
    "Unlimited": 0,
}


def resource_path(relative_path: str) -> Path:
    """Resolve resource paths for both source execution and PyInstaller onefile."""
    base = getattr(sys, "_MEIPASS", None)
    if base:
        return Path(base) / relative_path
    return Path(__file__).resolve().parent.parent / relative_path


def default_shared_dir() -> Path:
    """Return D:\\PublicShare when D: exists, otherwise ~/PublicShare."""
    d_drive = Path("D:/")
    if d_drive.exists():
        return Path("D:/PublicShare")
    return Path.home() / "PublicShare"


def default_config_path() -> Path:
    """Return persistent user config file location."""
    return Path.home() / ".publicshare" / "config.json"


@dataclass
class AppConfig:
    """Runtime and persisted configuration for PublicShare."""

    shared_dir: str = field(default_factory=lambda: str(default_shared_dir()))
    uploads_subdir: str = "Uploads"
    port: int = 5000
    pin: str = ""
    max_upload_mb: int = 500  # 0 = Unlimited
    filter_mode: str = "blocklist"  # "all" | "blocklist" | "allowlist"
    allowed_extensions: list[str] = field(
        default_factory=lambda: list(DEFAULT_ALLOWED_EXTENSIONS)
    )
    blocked_extensions: list[str] = field(
        default_factory=lambda: list(DEFAULT_BLOCKED_EXTENSIONS)
    )
    session_timeout_minutes: int = 15
    auto_open_browser: bool = True
    preferred_ip: str = ""
    secret_key: str = field(default_factory=lambda: secrets.token_hex(32))

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "AppConfig":
        """Build AppConfig safely from a JSON dict."""
        defaults = cls()
        allowed = data.get("allowed_extensions", defaults.allowed_extensions)
        blocked = data.get("blocked_extensions", defaults.blocked_extensions)
        return cls(
            shared_dir=str(data.get("shared_dir") or defaults.shared_dir),
            uploads_subdir=str(data.get("uploads_subdir") or defaults.uploads_subdir),
            port=int(data.get("port") or defaults.port),
            pin=str(data.get("pin") or ""),
            max_upload_mb=int(
                defaults.max_upload_mb
                if data.get("max_upload_mb") is None
                else data.get("max_upload_mb")
            ),
            filter_mode=str(data.get("filter_mode") or defaults.filter_mode),
            allowed_extensions=[
                str(e).lower().lstrip(".") for e in allowed if str(e).strip()
            ],
            blocked_extensions=[
                str(e).lower().lstrip(".") for e in blocked if str(e).strip()
            ],
            session_timeout_minutes=max(
                1, int(data.get("session_timeout_minutes") or defaults.session_timeout_minutes)
            ),
            auto_open_browser=bool(
                defaults.auto_open_browser
                if data.get("auto_open_browser") is None
                else data.get("auto_open_browser")
            ),
            preferred_ip=str(data.get("preferred_ip") or ""),
        )

    def to_public_dict(self) -> dict[str, Any]:
        """Return settings safe to expose to the UI (excludes raw PIN & secret_key)."""
        return {
            "shared_dir": self.shared_dir,
            "uploads_subdir": self.uploads_subdir,
            "port": self.port,
            "pin_enabled": bool(self.pin),
            "max_upload_mb": self.max_upload_mb,
            "filter_mode": self.filter_mode,
            "allowed_extensions": list(self.allowed_extensions),
            "blocked_extensions": list(self.blocked_extensions),
            "session_timeout_minutes": self.session_timeout_minutes,
            "auto_open_browser": self.auto_open_browser,
            "preferred_ip": self.preferred_ip,
        }

    def to_persisted_dict(self) -> dict[str, Any]:
        """Return dict to persist to disk (omitting ephemeral session secret_key)."""
        data = asdict(self)
        data.pop("secret_key", None)
        return data


class ConfigStore:
    """Thread-safe configuration store with optional JSON persistence."""

    def __init__(self, config_path: Path | None = None, initial: AppConfig | None = None):
        self._lock = threading.RLock()
        self._config_path = config_path
        if initial is not None:
            self._config = initial
        elif config_path is not None and config_path.exists():
            self._config = self._load_from_disk(config_path)
        else:
            self._config = AppConfig()

    @staticmethod
    def _load_from_disk(path: Path) -> AppConfig:
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                return AppConfig.from_dict(raw)
        except (OSError, ValueError, TypeError):
            pass
        return AppConfig()

    def get(self) -> AppConfig:
        """Return a snapshot copy of the current configuration."""
        with self._lock:
            return AppConfig(
                shared_dir=self._config.shared_dir,
                uploads_subdir=self._config.uploads_subdir,
                port=self._config.port,
                pin=self._config.pin,
                max_upload_mb=self._config.max_upload_mb,
                filter_mode=self._config.filter_mode,
                allowed_extensions=list(self._config.allowed_extensions),
                blocked_extensions=list(self._config.blocked_extensions),
                session_timeout_minutes=self._config.session_timeout_minutes,
                auto_open_browser=self._config.auto_open_browser,
                preferred_ip=self._config.preferred_ip,
                secret_key=self._config.secret_key,
            )

    def update(self, **kwargs: Any) -> AppConfig:
        """Update allowed configuration fields and persist if configured."""
        with self._lock:
            if "shared_dir" in kwargs and kwargs["shared_dir"]:
                self._config.shared_dir = str(Path(kwargs["shared_dir"]).expanduser())
            if "uploads_subdir" in kwargs and kwargs["uploads_subdir"]:
                self._config.uploads_subdir = str(kwargs["uploads_subdir"]).strip() or "Uploads"
            if "port" in kwargs and kwargs["port"] is not None:
                port = int(kwargs["port"])
                if not (1 <= port <= 65535):
                    raise ValueError("Port must be between 1 and 65535.")
                self._config.port = port
            if "pin" in kwargs and kwargs["pin"] is not None:
                self._config.pin = str(kwargs["pin"]).strip()
            if "max_upload_mb" in kwargs and kwargs["max_upload_mb"] is not None:
                self._config.max_upload_mb = max(0, int(kwargs["max_upload_mb"]))
            if "filter_mode" in kwargs and kwargs["filter_mode"] in (
                "all",
                "blocklist",
                "allowlist",
            ):
                self._config.filter_mode = kwargs["filter_mode"]
            if "allowed_extensions" in kwargs and kwargs["allowed_extensions"] is not None:
                self._config.allowed_extensions = [
                    str(e).lower().lstrip(".").strip()
                    for e in kwargs["allowed_extensions"]
                    if str(e).strip()
                ]
            if "blocked_extensions" in kwargs and kwargs["blocked_extensions"] is not None:
                self._config.blocked_extensions = [
                    str(e).lower().lstrip(".").strip()
                    for e in kwargs["blocked_extensions"]
                    if str(e).strip()
                ]
            if "session_timeout_minutes" in kwargs and kwargs["session_timeout_minutes"] is not None:
                self._config.session_timeout_minutes = max(
                    1, int(kwargs["session_timeout_minutes"])
                )
            if "auto_open_browser" in kwargs and kwargs["auto_open_browser"] is not None:
                self._config.auto_open_browser = bool(kwargs["auto_open_browser"])
            if "preferred_ip" in kwargs and kwargs["preferred_ip"] is not None:
                self._config.preferred_ip = str(kwargs["preferred_ip"]).strip()

            self._save_to_disk()
            return self.get()

    def _save_to_disk(self) -> None:
        if self._config_path is None:
            return
        try:
            self._config_path.parent.mkdir(parents=True, exist_ok=True)
            self._config_path.write_text(
                json.dumps(self._config.to_persisted_dict(), indent=2),
                encoding="utf-8",
            )
        except OSError:
            pass

    def ensure_shared_directories(self) -> tuple[Path, Path]:
        """Create shared_dir and its Uploads subdirectory if needed."""
        cfg = self.get()
        root = Path(cfg.shared_dir)
        root.mkdir(parents=True, exist_ok=True)
        uploads = root / cfg.uploads_subdir
        uploads.mkdir(parents=True, exist_ok=True)
        return root, uploads
