"""Zero-dependency secret wrapper and centralized input validation helpers."""

from __future__ import annotations

import hmac
import math
import re
from typing import Any

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_RESET_TIME_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")


class SecretStr:
    """Immutable string wrapper that masks its value in repr(), str(), and rejects JSON serialization."""

    __slots__ = ("_value",)

    def __init__(self, value: str | "SecretStr" | None = "") -> None:
        if isinstance(value, SecretStr):
            self._value = value._value
        else:
            self._value = "" if value is None else str(value)

    def reveal(self) -> str:
        """Return the underlying plaintext secret explicitly."""
        return self._value

    def __repr__(self) -> str:
        return "SecretStr('***')"

    def __str__(self) -> str:
        return "***"

    def __bool__(self) -> bool:
        return bool(self._value)

    def __eq__(self, other: object) -> bool:
        if isinstance(other, SecretStr):
            return hmac.compare_digest(self._value.encode("utf-8"), other._value.encode("utf-8"))
        if isinstance(other, str):
            return hmac.compare_digest(self._value.encode("utf-8"), other.encode("utf-8"))
        return NotImplemented


def parse_bool(value: Any, default: bool = False) -> bool:
    """Parse boolean values from env vars, JSON payloads, or strings."""
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    return str(value).strip().lower() in ("1", "true", "yes")


def parse_int(value: str | None, default: int) -> int:
    if value is None or not str(value).strip():
        return default
    return int(str(value).strip())


def validate_port(value: Any, field: str = "port") -> int:
    try:
        port = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Ungültiger Port für {field}.") from exc
    return max(1, min(65535, port))


def validate_poll_interval(value: Any, min_seconds: int = 30, max_seconds: int = 3600) -> int:
    try:
        interval = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError("Ungültiges Prüfintervall.") from exc
    return max(min_seconds, min(max_seconds, interval))


def validate_email(value: str | None) -> str:
    norm = (value or "").strip().lower()
    if not norm or not _EMAIL_RE.match(norm):
        raise ValueError("Ungültige E-Mail-Adresse.")
    return norm


def validate_reset_time(value: Any, default: str = "05:00") -> str:
    raw = str(value if value is not None else default).strip() or default
    if not _RESET_TIME_RE.match(raw):
        raise ValueError("Ungültige Reset-Zeit (erwartet HH:MM).")
    return raw


def validate_finite_float(
    value: Any,
    *,
    field: str,
    minimum: float = 0.0,
) -> float:
    try:
        num = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Ungültiger Zahlenwert für {field}.") from exc
    if not math.isfinite(num):
        raise ValueError(f"Ungültiger Zahlenwert für {field}.")
    return max(minimum, num)
