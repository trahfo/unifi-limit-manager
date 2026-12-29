"""Core quota monitoring, polling, blocking, and rule management service."""

from __future__ import annotations

import threading
import uuid
from datetime import date, datetime, timedelta
from typing import Any

from .config import AppConfig, DEFAULT_STATS_DAYS, MAX_EVENTS, MB
from .database import Database
from .security import (
    SecretStr,
    parse_bool,
    validate_finite_float,
    validate_poll_interval,
    validate_port,
    validate_reset_time,
)
from .time_utils import (
    compute_last_reset_boundary,
    device_key,
    make_device,
    next_reset_time,
    now_iso,
    now_local,
    slugify,
    unique_slug,
)
from .unifi_client import UniFiClient


class QuotaManager:
    def __init__(self, db: Database, unifi: UniFiClient, config: AppConfig) -> None:
        self.db = db
        self.unifi = unifi
        self.config = config
        self.lock = threading.RLock()

        self._env_api_key = SecretStr(unifi.api_key)
        self._env_host = unifi.host
        self._env_port = unifi.port
        self._env_site = unifi.site
        self._persisted_api_key = SecretStr("")

        self.state = self.db.load_or_initialize_state(
            state_file=config.state_file,
            default_state_factory=self._default_state,
            default_dry_run=config.dry_run,
            default_interval=config.poll_interval_seconds,
        )
        self._apply_persisted_unifi_config()
        self.cached_clients: list[dict[str, Any]] = []
        self.wake_event = threading.Event()
        self.stop_event = threading.Event()
        self.thread = threading.Thread(target=self._loop, daemon=True)

    def _apply_persisted_unifi_config(self) -> None:
        with self.lock:
            saved_key = SecretStr(self.db.get_meta("unifi_api_key", "") or "")
            self._persisted_api_key = saved_key
            self.unifi.api_key = saved_key if saved_key else self._env_api_key

            saved_host = self.db.get_meta("unifi_host")
            if saved_host:
                self.unifi.host = saved_host
            saved_port = self.db.get_meta("unifi_port")
            if saved_port:
                try:
                    self.unifi.port = max(1, min(65535, int(saved_port)))
                except ValueError:
                    pass
            saved_site = self.db.get_meta("unifi_site")
            if saved_site:
                self.unifi.site = saved_site

    def _default_state(self) -> dict[str, Any]:
        return {
            "settings": {
                "dry_run": self.config.dry_run,
                "poll_interval_seconds": self.config.poll_interval_seconds,
            },
            "rules": [],
            "status": {
                "last_poll_at": None,
                "unifi_connected": False,
                "unifi_error": None,
                "next_poll_at": None,
            },
            "events": [
                {
                    "ts": now_iso(),
                    "level": "info",
                    "message": "UniFi Limit Manager gestartet. Bitte erste Gruppe anlegen.",
                }
            ],
        }

    def _save_state_unlocked(self) -> None:
        self.db.save_state(
            self.state,
            default_dry_run=self.config.dry_run,
            default_interval=self.config.poll_interval_seconds,
        )

    def _add_event_unlocked(self, level: str, message: str) -> None:
        ts = now_iso()
        self.db.add_event(ts, level, message)
        events = self.state.setdefault("events", [])
        events.insert(0, {"ts": ts, "level": level, "message": message})
        del events[MAX_EVENTS:]

    def start(self) -> None:
        self.thread.start()

    def stop(self) -> None:
        self.stop_event.set()
        self.wake_event.set()
        if self.thread.is_alive() and threading.current_thread() is not self.thread:
            self.thread.join(timeout=5.0)

    def trigger_poll(self) -> dict[str, Any]:
        self.poll_once()
        return self.get_state()

    def _loop(self) -> None:
        self.poll_once()
        while not self.stop_event.is_set():
            with self.lock:
                interval = max(30, int(self.state["settings"].get("poll_interval_seconds", 300)))
                next_poll_at = self.state["status"].get("next_poll_at")
                if next_poll_at:
                    try:
                        wait_seconds = (datetime.fromisoformat(next_poll_at) - now_local()).total_seconds()
                    except Exception:
                        wait_seconds = float(interval)
                else:
                    wait_seconds = float(interval)
                    self.state["status"]["next_poll_at"] = (now_local() + timedelta(seconds=interval)).isoformat(timespec="seconds")
                    self._save_state_unlocked()
                wait_seconds = max(1.0, min(float(interval), wait_seconds))
            triggered = self.wake_event.wait(timeout=wait_seconds)
            self.wake_event.clear()
            if self.stop_event.is_set():
                break
            if not triggered:
                self.poll_once()

    def _match_client(self, device: dict[str, Any], clients: list[dict[str, Any]]) -> dict[str, Any] | None:
        online_clients = [c for c in clients if c.get("online")]
        dev_mac = (device.get("mac") or "").strip().lower()
        dev_name = (device.get("device_name") or "").strip().lower()
        if dev_mac:
            norm_mac = dev_mac.replace(":", "").replace("-", "")
            for c in online_clients:
                if c["mac"] == dev_mac or c["mac"].replace(":", "") == norm_mac:
                    return c
        if dev_name:
            norm_name = dev_name.replace(":", "").replace("-", "")
            for c in online_clients:
                if (
                    c["name"].lower() == dev_name
                    or c["hostname"].lower() == dev_name
                    or c["mac"].replace(":", "") == norm_name
                ):
                    return c
            for c in online_clients:
                if dev_name in c["display_name"].lower():
                    return c
        return None

    def _enforce_device_block_unlocked(
        self,
        rule_name: str,
        device: dict[str, Any],
        should_block: bool,
        reason: str,
    ) -> None:
        dry_run = bool(self.state["settings"].get("dry_run", True))
        mac = (device.get("mac") or "").strip().lower()
        dev_name = device.get("device_name") or mac

        if should_block and not device.get("is_blocked"):
            if dry_run:
                device["is_blocked"] = True
                self._add_event_unlocked("warn", f"[Test-Modus] {dev_name} (Gruppe „{rule_name}“) würde gesperrt werden ({reason}).")
            elif mac:
                try:
                    self.unifi.set_client_blocked(mac, True)
                    device["is_blocked"] = True
                    self._add_event_unlocked("warn", f"{dev_name} (Gruppe „{rule_name}“) wurde gesperrt ({reason}).")
                except Exception as exc:
                    self._add_event_unlocked("error", f"Sperre für {dev_name} fehlgeschlagen: {exc}")
        elif not should_block and device.get("is_blocked"):
            if dry_run:
                device["is_blocked"] = False
                self._add_event_unlocked("info", f"[Test-Modus] {dev_name} (Gruppe „{rule_name}“) würde entsperrt werden ({reason}).")
            elif mac:
                try:
                    self.unifi.set_client_blocked(mac, False)
                    device["is_blocked"] = False
                    self._add_event_unlocked("info", f"{dev_name} (Gruppe „{rule_name}“) wurde entsperrt ({reason}).")
                except Exception as exc:
                    self._add_event_unlocked("error", f"Entsperren für {dev_name} fehlgeschlagen: {exc}")

    def _evaluate_rule_unlocked(self, rule: dict[str, Any]) -> None:
        limit_bytes = int((float(rule.get("daily_limit_mb", 500)) + float(rule.get("bonus_mb", 0))) * MB)
        total_used = sum(int(d.get("used_bytes_today", 0)) for d in rule.get("devices", []))
        rule_name = rule.get("name", "Gruppe")

        if not rule.get("enabled", True):
            for dev in rule.get("devices", []):
                if dev.get("is_blocked"):
                    self._enforce_device_block_unlocked(rule_name, dev, False, "Gruppe deaktiviert")
            return

        if total_used >= limit_bytes:
            reason = f"{total_used / MB:.1f} MB / {limit_bytes / MB:.0f} MB erreicht"
            for dev in rule.get("devices", []):
                if not dev.get("is_blocked"):
                    self._enforce_device_block_unlocked(rule_name, dev, True, reason)
        else:
            reason = f"Unter Limit ({total_used / MB:.1f} MB / {limit_bytes / MB:.0f} MB)"
            for dev in rule.get("devices", []):
                if dev.get("is_blocked"):
                    self._enforce_device_block_unlocked(rule_name, dev, False, reason)

    def poll_once(self) -> None:
        ref = now_local()
        self.db.prune_expired_sessions(ref.isoformat(timespec="seconds"))
        clients: list[dict[str, Any]] = []
        fetch_error: str | None = None
        try:
            clients = self.unifi.list_clients()
        except Exception as exc:
            fetch_error = str(exc)

        with self.lock:
            self.state["status"]["last_poll_at"] = ref.isoformat(timespec="seconds")
            interval = max(30, int(self.state["settings"].get("poll_interval_seconds", 300)))
            self.state["status"]["next_poll_at"] = (ref + timedelta(seconds=interval)).isoformat(timespec="seconds")

            if fetch_error is not None:
                self.state["status"]["unifi_connected"] = False
                self.state["status"]["unifi_error"] = fetch_error
                self._add_event_unlocked("error", f"UniFi-Abfrage fehlgeschlagen: {fetch_error}")
                self._save_state_unlocked()
                self.wake_event.set()
                return

            self.cached_clients = clients
            self.state["status"]["unifi_connected"] = True
            self.state["status"]["unifi_error"] = None

            for rule in self.state["rules"]:
                boundary = compute_last_reset_boundary(rule.get("reset_time", "05:00"), ref).isoformat(timespec="seconds")
                if rule.get("last_reset_boundary") != boundary:
                    old_date = (rule.get("last_reset_boundary") or boundary)[:10]
                    self.db.sync_daily_usage(rule, old_date)
                    rule["bonus_mb"] = 0
                    rule["last_reset_boundary"] = boundary
                    for dev in rule.get("devices", []):
                        dev["used_bytes_today"] = 0
                        self._enforce_device_block_unlocked(
                            rule.get("name", "Gruppe"),
                            dev,
                            False,
                            f"Tages-Reset {rule.get('reset_time', '05:00')}",
                        )
                    self._add_event_unlocked("info", f"Tages-Reset für Gruppe „{rule.get('name')}“ durchgeführt (Zähler & Bonus auf 0).")

                for dev in rule.get("devices", []):
                    client = self._match_client(dev, clients)
                    if client:
                        dev["online"] = True
                        dev["mac"] = client["mac"]
                        dev["last_seen_ip"] = client["ip"]
                        dev["last_seen_essid"] = client["essid"]
                        rx = client["rx_bytes"]
                        tx = client["tx_bytes"]
                        last_rx = dev.get("last_rx_bytes")
                        last_tx = dev.get("last_tx_bytes")
                        if last_rx is None or last_tx is None:
                            dev["last_rx_bytes"] = rx
                            dev["last_tx_bytes"] = tx
                        else:
                            if rx >= last_rx and tx >= last_tx:
                                delta = (rx - last_rx) + (tx - last_tx)
                            else:
                                delta = rx + tx
                                self._add_event_unlocked("info", f"Reconnect erkannt bei {dev.get('device_name')} — Sitzungszähler wird fortgezählt.")
                            dev["used_bytes_today"] = int(dev.get("used_bytes_today", 0)) + delta
                            dev["last_rx_bytes"] = rx
                            dev["last_tx_bytes"] = tx
                        dev["last_updated"] = ref.isoformat(timespec="seconds")
                    else:
                        dev["online"] = False

                self.db.sync_daily_usage(rule, boundary[:10])
                self._evaluate_rule_unlocked(rule)

            self._save_state_unlocked()
            self.wake_event.set()

    def _get_rule_daily_stats_unlocked(self, rule: dict[str, Any], days: int = DEFAULT_STATS_DAYS) -> dict[str, Any]:
        days = max(1, min(90, int(days)))
        current_date_str = (rule.get("last_reset_boundary") or now_iso())[:10]
        try:
            end_date = date.fromisoformat(current_date_str)
        except ValueError:
            end_date = now_local().date()
            current_date_str = end_date.isoformat()
        start_date = end_date - timedelta(days=days - 1)

        devices_map: dict[str, dict[str, str]] = {}
        for dev in rule.get("devices", []):
            key = device_key(dev)
            if not key:
                continue
            devices_map[key] = {
                "device_key": key,
                "device_name": (dev.get("device_name") or key).strip(),
                "mac": (dev.get("mac") or "").strip().lower(),
            }

        rows = self.db.query_daily_usage(rule["id"], start_date.isoformat(), end_date.isoformat())
        by_date: dict[str, dict[str, int]] = {}
        for r in rows:
            u_date = r["usage_date"]
            d_key = r["device_key"]
            used_b = max(0, int(r["used_bytes"] or 0))
            by_date.setdefault(u_date, {})[d_key] = used_b
            if d_key not in devices_map:
                devices_map[d_key] = {
                    "device_key": d_key,
                    "device_name": r["device_name"] or d_key,
                    "mac": r["mac"] or "",
                }

        today_bucket = by_date.setdefault(current_date_str, {})
        for dev in rule.get("devices", []):
            d_key = device_key(dev)
            if not d_key:
                continue
            live_b = max(0, int(dev.get("used_bytes_today", 0)))
            today_bucket[d_key] = max(today_bucket.get(d_key, 0), live_b)

        devices_meta = list(devices_map.values())
        series: list[dict[str, Any]] = []
        for offset in range(days):
            d_str = (start_date + timedelta(days=offset)).isoformat()
            bucket = by_date.get(d_str, {})
            by_dev_mb = {
                dm["device_key"]: round(bucket.get(dm["device_key"], 0) / MB, 2)
                for dm in devices_meta
            }
            total_b = sum(bucket.values())
            series.append(
                {
                    "date": d_str,
                    "total_mb": round(total_b / MB, 2),
                    "by_device": by_dev_mb,
                }
            )

        return {
            "rule_id": rule["id"],
            "days": days,
            "daily_limit_mb": float(rule.get("daily_limit_mb", 500)),
            "devices": devices_meta,
            "series": series,
        }

    def get_rule_daily_stats(self, rule_id: str, days: int = DEFAULT_STATS_DAYS) -> dict[str, Any]:
        with self.lock:
            rule = self._find_rule_unlocked(rule_id)
            return self._get_rule_daily_stats_unlocked(rule, days=days)

    def _enrich_rule(self, rule: dict[str, Any], ref: datetime) -> dict[str, Any]:
        devices_out = []
        total_used_bytes = 0
        any_online = False
        any_blocked = False
        for d in rule.get("devices", []):
            used_b = int(d.get("used_bytes_today", 0))
            total_used_bytes += used_b
            if d.get("online"):
                any_online = True
            if d.get("is_blocked"):
                any_blocked = True
            do = dict(d)
            do["used_mb"] = round(used_b / MB, 2)
            devices_out.append(do)

        daily_mb = float(rule.get("daily_limit_mb", 500))
        bonus_mb = float(rule.get("bonus_mb", 0))
        effective_mb = max(0.0, daily_mb + bonus_mb)
        used_mb = total_used_bytes / MB
        remaining_mb = max(0.0, effective_mb - used_mb)
        percent = (used_mb / effective_mb * 100.0) if effective_mb > 0 else 100.0

        return {
            "id": rule["id"],
            "name": rule.get("name", "Gruppe"),
            "slug": rule.get("slug") or slugify(rule.get("name", "Gruppe")),
            "daily_limit_mb": daily_mb,
            "bonus_mb": bonus_mb,
            "reset_time": rule.get("reset_time", "05:00"),
            "enabled": bool(rule.get("enabled", True)),
            "used_bytes_today": total_used_bytes,
            "used_mb": round(used_mb, 2),
            "effective_limit_mb": round(effective_mb, 2),
            "remaining_mb": round(remaining_mb, 2),
            "percent_used": round(min(percent, 999.0), 1),
            "online": any_online,
            "online_count": sum(1 for d in devices_out if d.get("online")),
            "device_count": len(devices_out),
            "is_blocked": any_blocked,
            "blocked_count": sum(1 for d in devices_out if d.get("is_blocked")),
            "last_reset_boundary": rule.get("last_reset_boundary"),
            "next_reset_at": next_reset_time(rule.get("reset_time", "05:00"), ref).isoformat(timespec="seconds"),
            "devices": devices_out,
            "daily_stats": self._get_rule_daily_stats_unlocked(rule, days=DEFAULT_STATS_DAYS),
        }

    def get_state(self) -> dict[str, Any]:
        ref = now_local()
        with self.lock:
            raw_key = self.unifi.api_key.reveal() if isinstance(self.unifi.api_key, SecretStr) else (self.unifi.api_key or "")
            api_key_source = "saved" if self._persisted_api_key else ("env" if self._env_api_key else "none")
            api_key_hint = f"••••{raw_key[-4:]}" if len(raw_key) >= 4 else ("••••" if raw_key else "")
            return {
                "settings": dict(self.state["settings"]),
                "status": dict(self.state["status"]),
                "unifi_host": f"{self.unifi.host}:{self.unifi.port}",
                "unifi_host_raw": self.unifi.host,
                "unifi_port": self.unifi.port,
                "unifi_site": self.unifi.site,
                "api_key_set": bool(raw_key),
                "api_key_source": api_key_source,
                "api_key_hint": api_key_hint,
                "rules": [self._enrich_rule(r, ref) for r in self.state["rules"]],
                "events": list(self.state.get("events", [])),
            }

    def get_clients(self) -> list[dict[str, Any]]:
        try:
            clients = self.unifi.list_clients()
            with self.lock:
                self.cached_clients = clients
            return clients
        except Exception:
            with self.lock:
                return list(self.cached_clients)

    def create_rule(self, payload: dict[str, Any]) -> dict[str, Any]:
        group_name = str(payload.get("name") or payload.get("device_name") or "").strip()
        raw_devices = payload.get("devices")
        devices: list[dict[str, Any]] = []
        if isinstance(raw_devices, list):
            for item in raw_devices:
                if isinstance(item, dict) and str(item.get("device_name", "")).strip():
                    devices.append(make_device(str(item["device_name"]), str(item.get("mac", ""))))
                elif isinstance(item, str) and item.strip():
                    devices.append(make_device(item))
        elif payload.get("device_name"):
            devices.append(make_device(str(payload["device_name"]), str(payload.get("mac", ""))))

        if not group_name:
            if devices:
                group_name = devices[0]["device_name"]
            else:
                raise ValueError("Gruppenname darf nicht leer sein.")
        if not devices:
            raise ValueError("Mindestens ein Gerät muss zur Gruppe hinzugefügt werden.")

        limit_mb = validate_finite_float(payload.get("daily_limit_mb", 500), field="daily_limit_mb", minimum=1.0)
        bonus_mb = validate_finite_float(payload.get("bonus_mb", 0), field="bonus_mb", minimum=0.0)
        reset_time = validate_reset_time(payload.get("reset_time", "05:00"))
        enabled = bool(payload.get("enabled", True))
        ref = now_local()

        rule = {
            "id": str(uuid.uuid4()),
            "name": group_name,
            "slug": "",
            "daily_limit_mb": limit_mb,
            "bonus_mb": bonus_mb,
            "reset_time": reset_time,
            "enabled": enabled,
            "last_reset_boundary": compute_last_reset_boundary(reset_time, ref).isoformat(timespec="seconds"),
            "devices": devices,
        }
        with self.lock:
            raw_slug = str(payload.get("slug") or "").strip() or group_name
            rule["slug"] = self._generate_unique_slug_unlocked(raw_slug)
            self.state["rules"].append(rule)
            dev_names = ", ".join(d["device_name"] for d in devices)
            self._add_event_unlocked("info", f"Gruppe angelegt: „{group_name}“ (/{rule['slug']}, {dev_names}) — {limit_mb:.0f} MB/Tag, Reset {reset_time}.")
            self._save_state_unlocked()
        self.poll_once()
        return self.get_state()

    def update_rule(self, rule_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        with self.lock:
            rule = self._find_rule_unlocked(rule_id)
            if "name" in payload:
                name = str(payload["name"]).strip()
                if not name:
                    raise ValueError("Gruppenname darf nicht leer sein.")
                rule["name"] = name
            if "slug" in payload:
                raw_slug = str(payload.get("slug") or "").strip()
                slug_source = raw_slug if raw_slug else rule["name"]
                rule["slug"] = self._generate_unique_slug_unlocked(slug_source, exclude_rule_id=rule["id"])
            elif not (rule.get("slug") or "").strip():
                rule["slug"] = self._generate_unique_slug_unlocked(rule["name"], exclude_rule_id=rule["id"])
            if "daily_limit_mb" in payload:
                rule["daily_limit_mb"] = validate_finite_float(
                    payload["daily_limit_mb"], field="daily_limit_mb", minimum=1.0
                )
            if "bonus_mb" in payload:
                rule["bonus_mb"] = validate_finite_float(
                    payload["bonus_mb"], field="bonus_mb", minimum=0.0
                )
            if "reset_time" in payload:
                rule["reset_time"] = validate_reset_time(payload["reset_time"])
            if "enabled" in payload:
                rule["enabled"] = bool(payload["enabled"])

            self._evaluate_rule_unlocked(rule)
            self._add_event_unlocked("info", f"Gruppe aktualisiert: „{rule['name']}“ ({rule['daily_limit_mb']:.0f} MB + {rule.get('bonus_mb', 0):.0f} MB Bonus, Reset {rule['reset_time']}).")
            self._save_state_unlocked()
        return self.get_state()

    def add_device(self, rule_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        dev_name = str(payload.get("device_name", "")).strip()
        mac = str(payload.get("mac", "")).strip().lower()
        if not dev_name:
            raise ValueError("Gerätename darf nicht leer sein.")
        with self.lock:
            rule = self._find_rule_unlocked(rule_id)
            for existing in rule["devices"]:
                if (mac and existing.get("mac") == mac) or existing["device_name"].lower() == dev_name.lower():
                    raise ValueError(f"„{dev_name}“ ist bereits in dieser Gruppe.")
            rule["devices"].append(make_device(dev_name, mac))
            self._add_event_unlocked("info", f"Gerät „{dev_name}“ zur Gruppe „{rule['name']}“ hinzugefügt.")
            self._save_state_unlocked()
        self.poll_once()
        return self.get_state()

    def remove_device(self, rule_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        mac = str(payload.get("mac", "")).strip().lower()
        dev_name = str(payload.get("device_name", "")).strip().lower()
        with self.lock:
            rule = self._find_rule_unlocked(rule_id)
            target = None
            for d in rule["devices"]:
                if (mac and d.get("mac") == mac) or (dev_name and d["device_name"].lower() == dev_name):
                    target = d
                    break
            if not target:
                raise KeyError("Gerät nicht in der Gruppe gefunden.")
            if target.get("is_blocked"):
                self._enforce_device_block_unlocked(rule["name"], target, False, "Aus Gruppe entfernt")
            rule["devices"] = [d for d in rule["devices"] if d is not target]
            self._add_event_unlocked("info", f"Gerät „{target['device_name']}“ aus Gruppe „{rule['name']}“ entfernt.")
            self._save_state_unlocked()
        return self.get_state()

    def add_bonus(self, rule_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        with self.lock:
            rule = self._find_rule_unlocked(rule_id)
            if "add_mb" in payload:
                add_mb = validate_finite_float(payload["add_mb"], field="add_mb", minimum=-1_000_000_000.0)
                rule["bonus_mb"] = max(0.0, float(rule.get("bonus_mb", 0)) + add_mb)
                msg = f"{add_mb:+.0f} MB Bonus für Gruppe „{rule['name']}“ (gesamt Bonus: {rule['bonus_mb']:.0f} MB)."
            elif "set_mb" in payload:
                set_mb = validate_finite_float(payload["set_mb"], field="set_mb", minimum=0.0)
                rule["bonus_mb"] = set_mb
                msg = f"Bonus für Gruppe „{rule['name']}“ auf {rule['bonus_mb']:.0f} MB gesetzt."
            else:
                raise ValueError("add_mb oder set_mb erforderlich.")

            self._add_event_unlocked("info", msg)
            self._evaluate_rule_unlocked(rule)
            self._save_state_unlocked()
        return self.get_state()

    def reset_rule(self, rule_id: str) -> dict[str, Any]:
        ref = now_local()
        with self.lock:
            rule = self._find_rule_unlocked(rule_id)
            rule["bonus_mb"] = 0
            rule["last_reset_boundary"] = compute_last_reset_boundary(rule.get("reset_time", "05:00"), ref).isoformat(timespec="seconds")
            for dev in rule.get("devices", []):
                dev["used_bytes_today"] = 0
                self._enforce_device_block_unlocked(rule["name"], dev, False, "Manueller Reset")
            self.db.sync_daily_usage(rule, rule["last_reset_boundary"][:10])
            self._add_event_unlocked("info", f"Manueller Reset für Gruppe „{rule['name']}“ (Verbrauch & Bonus auf 0).")
            self._save_state_unlocked()
        return self.get_state()

    def delete_rule(self, rule_id: str) -> dict[str, Any]:
        with self.lock:
            rule = self._find_rule_unlocked(rule_id)
            for dev in rule.get("devices", []):
                if dev.get("is_blocked"):
                    self._enforce_device_block_unlocked(rule["name"], dev, False, "Gruppe gelöscht")
            self.state["rules"] = [r for r in self.state["rules"] if r["id"] != rule_id]
            self._add_event_unlocked("info", f"Gruppe gelöscht: „{rule['name']}“.")
            self._save_state_unlocked()
        return self.get_state()

    def update_settings(self, payload: dict[str, Any]) -> dict[str, Any]:
        unifi_changed = False
        with self.lock:
            if "dry_run" in payload:
                self.state["settings"]["dry_run"] = parse_bool(payload["dry_run"], False)
                mode = "Test-Modus (keine echte Sperre)" if self.state["settings"]["dry_run"] else "Live-Modus (sperrt echte Geräte in UniFi)"
                self._add_event_unlocked("info", f"Modus geändert: {mode}.")
            if "poll_interval_seconds" in payload:
                interval = validate_poll_interval(payload["poll_interval_seconds"])
                self.state["settings"]["poll_interval_seconds"] = interval
                self.state["status"]["next_poll_at"] = (now_local() + timedelta(seconds=interval)).isoformat(timespec="seconds")
                self._add_event_unlocked("info", f"Prüfintervall auf {interval}s geändert.")
                self.wake_event.set()
            if "unifi_api_key" in payload:
                key = SecretStr(str(payload["unifi_api_key"] or "").strip())
                self.db.set_meta("unifi_api_key", key.reveal())
                self._persisted_api_key = key
                self.unifi.api_key = key if key else self._env_api_key
                self._add_event_unlocked(
                    "info",
                    "UniFi API-Key gespeichert." if key else "UniFi API-Key zurückgesetzt.",
                )
                unifi_changed = True
            if "unifi_host" in payload:
                host = str(payload["unifi_host"] or "").strip() or self._env_host
                self.db.set_meta("unifi_host", host)
                self.unifi.host = host
                unifi_changed = True
            if "unifi_port" in payload:
                port = validate_port(payload["unifi_port"], field="unifi_port")
                self.db.set_meta("unifi_port", str(port))
                self.unifi.port = port
                unifi_changed = True
            if "unifi_site" in payload:
                site = str(payload["unifi_site"] or "").strip() or self._env_site
                self.db.set_meta("unifi_site", site)
                self.unifi.site = site
                unifi_changed = True
            self._save_state_unlocked()
        if unifi_changed:
            self.poll_once()
        return self.get_state()

    def _generate_unique_slug_unlocked(self, base: str, exclude_rule_id: str | None = None) -> str:
        existing = {
            (r.get("slug") or "").strip().lower()
            for r in self.state["rules"]
            if r.get("id") != exclude_rule_id and (r.get("slug") or "").strip()
        }
        return unique_slug(base, existing)

    def get_public_rule_status(self, slug: str) -> dict[str, Any] | None:
        """Return minimal read-only quota status for a group identified by its URL slug."""
        normalized = (slug or "").strip().lower()
        if not normalized:
            return None
        ref = now_local()
        with self.lock:
            target = None
            for rule in self.state["rules"]:
                rule_slug = (rule.get("slug") or slugify(rule.get("name", "Gruppe"))).strip().lower()
                if rule_slug == normalized:
                    target = rule
                    break
            if target is None:
                return None

            devices = target.get("devices", [])
            total_used_bytes = sum(int(d.get("used_bytes_today", 0)) for d in devices)
            daily_mb = float(target.get("daily_limit_mb", 500))
            bonus_mb = float(target.get("bonus_mb", 0))
            effective_mb = max(0.0, daily_mb + bonus_mb)
            used_mb = total_used_bytes / MB
            remaining_mb = max(0.0, effective_mb - used_mb)
            percent = (used_mb / effective_mb * 100.0) if effective_mb > 0 else 100.0
            reset_time = target.get("reset_time", "05:00")
            return {
                "slug": (target.get("slug") or slugify(target.get("name", "Gruppe"))).strip().lower(),
                "name": target.get("name", "Gruppe"),
                "enabled": bool(target.get("enabled", True)),
                "is_blocked": any(bool(d.get("is_blocked")) for d in devices),
                "daily_limit_mb": daily_mb,
                "bonus_mb": bonus_mb,
                "effective_limit_mb": round(effective_mb, 2),
                "used_mb": round(used_mb, 2),
                "remaining_mb": round(remaining_mb, 2),
                "percent_used": round(min(percent, 999.0), 1),
                "reset_time": reset_time,
                "next_reset_at": next_reset_time(reset_time, ref).isoformat(timespec="seconds"),
                "device_count": len(devices),
                "online_count": sum(1 for d in devices if d.get("online")),
                "last_poll_at": self.state["status"].get("last_poll_at"),
                "dry_run": bool(self.state["settings"].get("dry_run", True)),
            }

    def _find_rule_unlocked(self, rule_id: str) -> dict[str, Any]:
        for r in self.state["rules"]:
            if r["id"] == rule_id:
                return r
        raise KeyError(f"Gruppe {rule_id} nicht gefunden.")
