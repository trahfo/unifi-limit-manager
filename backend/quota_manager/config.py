"""Application configuration and shared constants."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from .security import SecretStr, parse_bool, parse_int

MB = 1024 * 1024
MAX_EVENTS = 100
SESSION_COOKIE_NAME = "qm_session"
SESSION_TTL_SECONDS = 120 * 24 * 3600
DEFAULT_STATS_DAYS = 30
DEFAULT_ADMIN_EMAIL = "admin@example.com"
DEFAULT_TRUSTED_PROXIES = ("127.0.0.1", "::1", "172.30.32.2")


def _parse_trusted_proxies(value: str | None) -> tuple[str, ...]:
    if value is None or not value.strip():
        return DEFAULT_TRUSTED_PROXIES
    items = tuple(p.strip() for p in value.split(",") if p.strip())
    return items or DEFAULT_TRUSTED_PROXIES


@dataclass
class AppConfig:
    unifi_host: str = "192.168.1.1"
    unifi_port: int = 443
    unifi_site: str = "default"
    unifi_api_key: SecretStr = field(default_factory=SecretStr)
    unifi_verify_ssl: bool = False
    poll_interval_seconds: int = 300
    dry_run: bool = True
    listen_port: int = 8099
    status_port: int = 8098
    status_rate_limit_max: int = 30
    status_rate_limit_window_seconds: int = 60
    data_dir: Path = Path(__file__).resolve().parent.parent.parent / "data"
    static_dir: Path = Path(__file__).resolve().parent.parent.parent / "frontend" / "dist"
    default_admin_email: str = DEFAULT_ADMIN_EMAIL
    default_admin_password: SecretStr = field(default_factory=SecretStr)
    trusted_proxies: tuple[str, ...] = DEFAULT_TRUSTED_PROXIES

    @property
    def db_file(self) -> Path:
        return self.data_dir / "quota.db"

    @property
    def state_file(self) -> Path:
        return self.data_dir / "state.json"

    @classmethod
    def from_env(cls) -> "AppConfig":
        base_dir = Path(__file__).resolve().parent.parent.parent
        data_dir_raw = (os.environ.get("DATA_DIR") or "").strip()
        static_dir_raw = (os.environ.get("STATIC_DIR") or "").strip()
        return cls(
            unifi_host=os.environ.get("UNIFI_HOST", "192.168.1.1").strip() or "192.168.1.1",
            unifi_port=parse_int(os.environ.get("UNIFI_PORT"), 443),
            unifi_site=os.environ.get("UNIFI_SITE", "default").strip() or "default",
            unifi_api_key=SecretStr(os.environ.get("UNIFI_API_KEY", "").strip()),
            unifi_verify_ssl=parse_bool(os.environ.get("UNIFI_VERIFY_SSL"), False),
            poll_interval_seconds=max(30, parse_int(os.environ.get("POLL_INTERVAL_SECONDS"), 300)),
            dry_run=parse_bool(os.environ.get("DRY_RUN"), True),
            listen_port=parse_int(os.environ.get("PORT"), 8099),
            status_port=max(0, parse_int(os.environ.get("STATUS_PORT"), 8098)),
            status_rate_limit_max=max(1, parse_int(os.environ.get("STATUS_RATE_LIMIT_MAX"), 30)),
            status_rate_limit_window_seconds=max(1, parse_int(os.environ.get("STATUS_RATE_LIMIT_WINDOW_SECONDS"), 60)),
            data_dir=Path(data_dir_raw) if data_dir_raw else (base_dir / "data"),
            static_dir=Path(static_dir_raw) if static_dir_raw else (base_dir / "frontend" / "dist"),
            default_admin_email=(os.environ.get("ADMIN_EMAIL", DEFAULT_ADMIN_EMAIL).strip() or DEFAULT_ADMIN_EMAIL).lower(),
            default_admin_password=SecretStr(os.environ.get("ADMIN_PASSWORD", "").strip()),
            trusted_proxies=_parse_trusted_proxies(os.environ.get("TRUSTED_PROXIES")),
        )
