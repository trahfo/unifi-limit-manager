"""Date/time helpers and device/rule normalization utilities."""

from __future__ import annotations

import re
import unicodedata
import uuid
from datetime import datetime, timedelta
from typing import Any

RESERVED_SLUGS = frozenset({
    "api",
    "up",
    "status",
    "assets",
    "static",
    "favicon",
    "health",
    "index",
    "admin",
})

_UMLAUT_MAP = str.maketrans({
    "ä": "ae",
    "ö": "oe",
    "ü": "ue",
    "ß": "ss",
    "Ä": "ae",
    "Ö": "oe",
    "Ü": "ue",
})


def slugify(value: str, fallback: str = "gruppe") -> str:
    """Convert a group name into a clean, URL-safe lowercase slug."""
    raw = (value or "").strip().translate(_UMLAUT_MAP)
    ascii_text = unicodedata.normalize("NFKD", raw).encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_text.lower()).strip("-")
    if not slug:
        slug = fallback
    if slug in RESERVED_SLUGS:
        slug = f"{slug}-gruppe"
    return slug


def unique_slug(value: str, existing_slugs: set[str], fallback: str = "gruppe") -> str:
    """Return a unique URL-safe slug that does not collide with existing_slugs."""
    base = slugify(value, fallback=fallback)
    if base not in existing_slugs:
        return base
    counter = 2
    while f"{base}-{counter}" in existing_slugs:
        counter += 1
    return f"{base}-{counter}"


def now_local() -> datetime:
    return datetime.now().astimezone()


def now_iso() -> str:
    return now_local().isoformat(timespec="seconds")


def compute_last_reset_boundary(reset_time_str: str, ref: datetime) -> datetime:
    try:
        hh, mm = (int(p) for p in reset_time_str.strip().split(":", 1))
        hh = max(0, min(23, hh))
        mm = max(0, min(59, mm))
    except Exception:
        hh, mm = 5, 0
    candidate = ref.replace(hour=hh, minute=mm, second=0, microsecond=0)
    if candidate > ref:
        candidate -= timedelta(days=1)
    return candidate


def next_reset_time(reset_time_str: str, ref: datetime) -> datetime:
    return compute_last_reset_boundary(reset_time_str, ref) + timedelta(days=1)


def looks_like_mac(val: str) -> bool:
    cleaned = val.strip().lower().replace(":", "").replace("-", "")
    return len(cleaned) == 12 and all(ch in "0123456789abcdef" for ch in cleaned)


def device_key(device: dict[str, Any]) -> str:
    mac = (device.get("mac") or "").strip().lower()
    if mac:
        return mac
    return (device.get("device_name") or "").strip().lower()


def make_device(device_name: str, mac: str = "") -> dict[str, Any]:
    name_clean = device_name.strip()
    mac_clean = mac.strip().lower()
    if not mac_clean and looks_like_mac(name_clean):
        mac_clean = name_clean.lower()
    return {
        "device_name": name_clean,
        "mac": mac_clean,
        "used_bytes_today": 0,
        "last_rx_bytes": None,
        "last_tx_bytes": None,
        "last_seen_ip": "",
        "last_seen_essid": "",
        "online": False,
        "is_blocked": False,
        "last_updated": None,
    }


def migrate_rule(rule: dict[str, Any]) -> dict[str, Any]:
    """Migrate legacy single-device rule format to group-based format."""
    if "devices" in rule and isinstance(rule["devices"], list):
        rule = dict(rule)
        rule.setdefault(
            "name",
            rule.get("device_name")
            or (rule["devices"][0]["device_name"] if rule["devices"] else "Gruppe"),
        )
        normalized_devices = []
        for raw_d in rule["devices"]:
            d = dict(raw_d)
            d["mac"] = (d.get("mac") or "").strip().lower()
            d.setdefault("used_bytes_today", 0)
            d.setdefault("last_rx_bytes", None)
            d.setdefault("last_tx_bytes", None)
            d.setdefault("last_seen_ip", "")
            d.setdefault("last_seen_essid", "")
            d.setdefault("online", False)
            d.setdefault("is_blocked", False)
            d.setdefault("last_updated", None)
            normalized_devices.append(d)
        rule["devices"] = normalized_devices
        return rule

    name = rule.get("device_name") or "Gerät"
    dev = {
        "device_name": name,
        "mac": (rule.get("mac") or "").strip().lower(),
        "used_bytes_today": int(rule.get("used_bytes_today", 0)),
        "last_rx_bytes": rule.get("last_rx_bytes"),
        "last_tx_bytes": rule.get("last_tx_bytes"),
        "last_seen_ip": rule.get("last_seen_ip", ""),
        "last_seen_essid": rule.get("last_seen_essid", ""),
        "online": bool(rule.get("online", False)),
        "is_blocked": bool(rule.get("is_blocked", False)),
        "last_updated": rule.get("last_updated"),
    }
    reset_time = rule.get("reset_time", "05:00")
    return {
        "id": rule.get("id") or str(uuid.uuid4()),
        "name": name,
        "daily_limit_mb": float(rule.get("daily_limit_mb", 500)),
        "bonus_mb": float(rule.get("bonus_mb", 0)),
        "reset_time": reset_time,
        "enabled": bool(rule.get("enabled", True)),
        "last_reset_boundary": rule.get("last_reset_boundary")
        or compute_last_reset_boundary(reset_time, now_local()).isoformat(timespec="seconds"),
        "devices": [dev],
    }
