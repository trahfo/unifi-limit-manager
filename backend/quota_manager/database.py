"""SQLite persistence layer for settings, groups, usage history, events, and auth."""

from __future__ import annotations

import json
import os
import sqlite3
import threading
from pathlib import Path
from typing import Any, Callable

from .config import MAX_EVENTS
from .time_utils import compute_last_reset_boundary, device_key, migrate_rule, now_iso, now_local, unique_slug


class Database:
    """Thread-safe SQLite repository with schema migration and backup-preserving JSON import."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.conn.execute("PRAGMA journal_mode = WAL")
        try:
            os.chmod(self.db_path, 0o600)
        except OSError:
            pass
        self._init_schema()

    def _init_schema(self) -> None:
        with self.lock, self.conn:
            self.conn.execute(
                """
                CREATE TABLE IF NOT EXISTS schema_migrations (
                    version INTEGER PRIMARY KEY,
                    name TEXT NOT NULL,
                    applied_at TEXT NOT NULL
                )
                """
            )
            applied = {
                int(row["version"])
                for row in self.conn.execute("SELECT version FROM schema_migrations").fetchall()
            }
            migrations: list[tuple[int, str, Callable[[sqlite3.Connection], None]]] = [
                (1, "001_initial_schema", self._migration_001_initial_schema),
                (2, "002_session_metadata", self._migration_002_session_metadata),
                (3, "003_group_slug", self._migration_003_group_slug),
            ]
            for version, name, fn in migrations:
                if version in applied:
                    continue
                fn(self.conn)
                self.conn.execute(
                    "INSERT INTO schema_migrations (version, name, applied_at) VALUES (?, ?, ?)",
                    (version, name, now_iso()),
                )

    @staticmethod
    def _migration_001_initial_schema(conn: sqlite3.Connection) -> None:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS meta (
                key TEXT PRIMARY KEY,
                value TEXT
            );

            CREATE TABLE IF NOT EXISTS groups (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                daily_limit_mb REAL NOT NULL,
                bonus_mb REAL NOT NULL DEFAULT 0,
                reset_time TEXT NOT NULL DEFAULT '05:00',
                enabled INTEGER NOT NULL DEFAULT 1,
                last_reset_boundary TEXT NOT NULL,
                position INTEGER NOT NULL DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS group_devices (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                group_id TEXT NOT NULL REFERENCES groups(id) ON DELETE CASCADE,
                device_name TEXT NOT NULL,
                mac TEXT NOT NULL DEFAULT '',
                used_bytes_today INTEGER NOT NULL DEFAULT 0,
                last_rx_bytes INTEGER,
                last_tx_bytes INTEGER,
                last_seen_ip TEXT NOT NULL DEFAULT '',
                last_seen_essid TEXT NOT NULL DEFAULT '',
                online INTEGER NOT NULL DEFAULT 0,
                is_blocked INTEGER NOT NULL DEFAULT 0,
                last_updated TEXT
            );

            CREATE TABLE IF NOT EXISTS daily_device_usage (
                usage_date TEXT NOT NULL,
                group_id TEXT NOT NULL REFERENCES groups(id) ON DELETE CASCADE,
                device_key TEXT NOT NULL,
                device_name TEXT NOT NULL,
                mac TEXT NOT NULL DEFAULT '',
                used_bytes INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (usage_date, group_id, device_key)
            );

            CREATE TABLE IF NOT EXISTS events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts TEXT NOT NULL,
                level TEXT NOT NULL,
                message TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                email TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                must_change_password INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS sessions (
                token_hash TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL
            );
            """
        )

    @staticmethod
    def _migration_002_session_metadata(conn: sqlite3.Connection) -> None:
        cols = {
            row[1]
            for row in conn.execute("PRAGMA table_info(sessions)").fetchall()
        }
        if "ip_address" not in cols:
            conn.execute("ALTER TABLE sessions ADD COLUMN ip_address TEXT NOT NULL DEFAULT ''")
        if "user_agent" not in cols:
            conn.execute("ALTER TABLE sessions ADD COLUMN user_agent TEXT NOT NULL DEFAULT ''")

    @staticmethod
    def _migration_003_group_slug(conn: sqlite3.Connection) -> None:
        cols = {
            row[1]
            for row in conn.execute("PRAGMA table_info(groups)").fetchall()
        }
        if "slug" not in cols:
            conn.execute("ALTER TABLE groups ADD COLUMN slug TEXT NOT NULL DEFAULT ''")
        rows = conn.execute(
            "SELECT id, name, slug FROM groups ORDER BY position ASC, rowid ASC"
        ).fetchall()
        used_slugs: set[str] = set()
        for row in rows:
            candidate = (row["slug"] or "").strip() or row["name"] or "gruppe"
            slug = unique_slug(candidate, used_slugs)
            used_slugs.add(slug)
            if slug != row["slug"]:
                conn.execute("UPDATE groups SET slug = ? WHERE id = ?", (slug, row["id"]))
        conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_groups_slug ON groups(slug)")

    def get_schema_version(self) -> int:
        with self.lock:
            row = self.conn.execute("SELECT COALESCE(MAX(version), 0) AS ver FROM schema_migrations").fetchone()
            return int(row["ver"]) if row else 0

    def close(self) -> None:
        with self.lock:
            try:
                self.conn.close()
            except Exception:
                pass

    # --- Meta ---

    def get_meta(self, key: str, default: str | None = None) -> str | None:
        with self.lock:
            row = self.conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
            if row is None or row["value"] is None:
                return default
            return str(row["value"])

    def set_meta(self, key: str, value: str | None) -> None:
        with self.lock, self.conn:
            self._set_meta_tx(key, value)

    def _set_meta_tx(self, key: str, value: str | None) -> None:
        self.conn.execute(
            "INSERT INTO meta (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )

    # --- Quota state ---

    def load_or_initialize_state(
        self,
        state_file: Path | None,
        default_state_factory: Callable[[], dict[str, Any]],
        default_dry_run: bool,
        default_interval: int,
    ) -> dict[str, Any]:
        with self.lock:
            if not self.get_meta("initialized"):
                seed_state: dict[str, Any] | None = None
                if state_file is not None and state_file.exists():
                    try:
                        data = json.loads(state_file.read_text(encoding="utf-8"))
                        if isinstance(data, dict) and "rules" in data and "settings" in data:
                            data["rules"] = [migrate_rule(r) for r in data["rules"]]
                            data.setdefault(
                                "status",
                                {
                                    "last_poll_at": None,
                                    "unifi_connected": False,
                                    "unifi_error": None,
                                    "next_poll_at": None,
                                },
                            )
                            data.setdefault("events", [])
                            seed_state = data
                    except Exception:
                        seed_state = None
                if seed_state is None:
                    seed_state = default_state_factory()

                with self.conn:
                    self._persist_state_tx(seed_state, default_dry_run, default_interval)
                    events = list(seed_state.get("events", []))
                    for ev in reversed(events[-MAX_EVENTS:]):
                        self.conn.execute(
                            "INSERT INTO events (ts, level, message) VALUES (?, ?, ?)",
                            (
                                str(ev.get("ts") or now_iso()),
                                str(ev.get("level") or "info"),
                                str(ev.get("message") or ""),
                            ),
                        )
                    for rule in seed_state.get("rules", []):
                        usage_date = (rule.get("last_reset_boundary") or now_iso())[:10]
                        self._sync_daily_usage_tx(rule, usage_date)
                    self._set_meta_tx("initialized", "1")

            return self._read_state_tx(default_dry_run, default_interval)

    def _read_state_tx(self, default_dry_run: bool, default_interval: int) -> dict[str, Any]:
        dry_run_raw = self.get_meta("dry_run", "1" if default_dry_run else "0")
        interval_raw = self.get_meta("poll_interval_seconds", str(default_interval))
        try:
            interval = max(30, int(float(interval_raw or default_interval)))
        except ValueError:
            interval = default_interval

        unifi_connected_raw = self.get_meta("unifi_connected", "0")
        status = {
            "last_poll_at": self.get_meta("last_poll_at"),
            "unifi_connected": unifi_connected_raw in ("1", "true", "True"),
            "unifi_error": self.get_meta("unifi_error"),
            "next_poll_at": self.get_meta("next_poll_at"),
        }

        group_rows = self.conn.execute(
            "SELECT * FROM groups ORDER BY position ASC, rowid ASC"
        ).fetchall()
        rules: list[dict[str, Any]] = []
        for gr in group_rows:
            dev_rows = self.conn.execute(
                "SELECT * FROM group_devices WHERE group_id = ? ORDER BY id ASC",
                (gr["id"],),
            ).fetchall()
            devices = [
                {
                    "device_name": dr["device_name"],
                    "mac": dr["mac"] or "",
                    "used_bytes_today": int(dr["used_bytes_today"] or 0),
                    "last_rx_bytes": dr["last_rx_bytes"],
                    "last_tx_bytes": dr["last_tx_bytes"],
                    "last_seen_ip": dr["last_seen_ip"] or "",
                    "last_seen_essid": dr["last_seen_essid"] or "",
                    "online": bool(dr["online"]),
                    "is_blocked": bool(dr["is_blocked"]),
                    "last_updated": dr["last_updated"],
                }
                for dr in dev_rows
            ]
            rules.append(
                {
                    "id": gr["id"],
                    "name": gr["name"],
                    "slug": (gr["slug"] or "").strip().lower(),
                    "daily_limit_mb": float(gr["daily_limit_mb"]),
                    "bonus_mb": float(gr["bonus_mb"] or 0),
                    "reset_time": gr["reset_time"] or "05:00",
                    "enabled": bool(gr["enabled"]),
                    "last_reset_boundary": gr["last_reset_boundary"],
                    "devices": devices,
                }
            )

        ev_rows = self.conn.execute(
            "SELECT ts, level, message FROM events ORDER BY id DESC LIMIT ?",
            (MAX_EVENTS,),
        ).fetchall()
        events = [
            {"ts": er["ts"], "level": er["level"], "message": er["message"]}
            for er in ev_rows
        ]

        return {
            "settings": {
                "dry_run": dry_run_raw in ("1", "true", "True"),
                "poll_interval_seconds": interval,
            },
            "rules": rules,
            "status": status,
            "events": events,
        }

    def save_state(self, state: dict[str, Any], default_dry_run: bool = True, default_interval: int = 300) -> None:
        with self.lock, self.conn:
            self._persist_state_tx(state, default_dry_run, default_interval)

    def _persist_state_tx(
        self,
        target: dict[str, Any],
        default_dry_run: bool,
        default_interval: int,
    ) -> None:
        settings = target.get("settings", {})
        status = target.get("status", {})
        self._set_meta_tx("dry_run", "1" if settings.get("dry_run", default_dry_run) else "0")
        self._set_meta_tx(
            "poll_interval_seconds",
            str(max(30, int(settings.get("poll_interval_seconds", default_interval)))),
        )
        self._set_meta_tx("last_poll_at", status.get("last_poll_at"))
        self._set_meta_tx("next_poll_at", status.get("next_poll_at"))
        self._set_meta_tx("unifi_connected", "1" if status.get("unifi_connected") else "0")
        self._set_meta_tx("unifi_error", status.get("unifi_error"))

        rules = target.get("rules", [])
        keep_ids = {r["id"] for r in rules}
        existing_ids = {row["id"] for row in self.conn.execute("SELECT id FROM groups").fetchall()}
        # Only delete removed groups so ON DELETE CASCADE preserves daily_device_usage for active groups.
        for obsolete_id in existing_ids - keep_ids:
            self.conn.execute("DELETE FROM groups WHERE id = ?", (obsolete_id,))

        used_slugs: set[str] = set()
        for idx, rule in enumerate(rules):
            reset_time = rule.get("reset_time", "05:00")
            slug_candidate = (rule.get("slug") or "").strip() or rule.get("name", "Gruppe")
            slug = unique_slug(slug_candidate, used_slugs)
            used_slugs.add(slug)
            rule["slug"] = slug
            self.conn.execute(
                """
                INSERT INTO groups (id, name, slug, daily_limit_mb, bonus_mb, reset_time, enabled, last_reset_boundary, position)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    name = excluded.name,
                    slug = excluded.slug,
                    daily_limit_mb = excluded.daily_limit_mb,
                    bonus_mb = excluded.bonus_mb,
                    reset_time = excluded.reset_time,
                    enabled = excluded.enabled,
                    last_reset_boundary = excluded.last_reset_boundary,
                    position = excluded.position
                """,
                (
                    rule["id"],
                    rule.get("name", "Gruppe"),
                    slug,
                    float(rule.get("daily_limit_mb", 500)),
                    float(rule.get("bonus_mb", 0)),
                    reset_time,
                    1 if rule.get("enabled", True) else 0,
                    rule.get("last_reset_boundary")
                    or compute_last_reset_boundary(reset_time, now_local()).isoformat(timespec="seconds"),
                    idx,
                ),
            )
            self.conn.execute("DELETE FROM group_devices WHERE group_id = ?", (rule["id"],))
            for dev in rule.get("devices", []):
                self.conn.execute(
                    """
                    INSERT INTO group_devices (
                        group_id, device_name, mac, used_bytes_today,
                        last_rx_bytes, last_tx_bytes, last_seen_ip, last_seen_essid,
                        online, is_blocked, last_updated
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        rule["id"],
                        dev.get("device_name", ""),
                        (dev.get("mac") or "").strip().lower(),
                        int(dev.get("used_bytes_today", 0)),
                        dev.get("last_rx_bytes"),
                        dev.get("last_tx_bytes"),
                        dev.get("last_seen_ip") or "",
                        dev.get("last_seen_essid") or "",
                        1 if dev.get("online") else 0,
                        1 if dev.get("is_blocked") else 0,
                        dev.get("last_updated"),
                    ),
                )

    def sync_daily_usage(self, rule: dict[str, Any], usage_date: str) -> None:
        with self.lock, self.conn:
            self._sync_daily_usage_tx(rule, usage_date)

    def _sync_daily_usage_tx(self, rule: dict[str, Any], usage_date: str) -> None:
        group_id = rule["id"]
        for dev in rule.get("devices", []):
            dev_name = (dev.get("device_name") or "").strip()
            mac = (dev.get("mac") or "").strip().lower()
            dev_key = device_key(dev)
            if not dev_key:
                continue
            used_bytes = max(0, int(dev.get("used_bytes_today", 0)))

            # Merge an earlier name-keyed row once the device MAC is discovered.
            name_key = dev_name.lower()
            if mac and name_key and name_key != dev_key:
                old_row = self.conn.execute(
                    "SELECT used_bytes FROM daily_device_usage WHERE usage_date = ? AND group_id = ? AND device_key = ?",
                    (usage_date, group_id, name_key),
                ).fetchone()
                if old_row is not None:
                    used_bytes = max(used_bytes, int(old_row["used_bytes"] or 0))
                    self.conn.execute(
                        "DELETE FROM daily_device_usage WHERE usage_date = ? AND group_id = ? AND device_key = ?",
                        (usage_date, group_id, name_key),
                    )

            self.conn.execute(
                """
                INSERT INTO daily_device_usage (usage_date, group_id, device_key, device_name, mac, used_bytes)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(usage_date, group_id, device_key) DO UPDATE SET
                    device_name = excluded.device_name,
                    mac = excluded.mac,
                    used_bytes = excluded.used_bytes
                """,
                (usage_date, group_id, dev_key, dev_name or dev_key, mac, used_bytes),
            )

    def query_daily_usage(self, group_id: str, start_date_iso: str, end_date_iso: str) -> list[sqlite3.Row]:
        with self.lock:
            return self.conn.execute(
                """
                SELECT usage_date, device_key, device_name, mac, used_bytes
                FROM daily_device_usage
                WHERE group_id = ? AND usage_date >= ? AND usage_date <= ?
                ORDER BY usage_date ASC
                """,
                (group_id, start_date_iso, end_date_iso),
            ).fetchall()

    def add_event(self, ts: str, level: str, message: str) -> None:
        with self.lock, self.conn:
            self.conn.execute(
                "INSERT INTO events (ts, level, message) VALUES (?, ?, ?)",
                (ts, level, message),
            )
            self.conn.execute(
                "DELETE FROM events WHERE id NOT IN ("
                "SELECT id FROM events ORDER BY id DESC LIMIT ?"
                ")",
                (MAX_EVENTS,),
            )

    # --- Users & Sessions ---

    def count_users(self) -> int:
        with self.lock:
            row = self.conn.execute("SELECT COUNT(*) AS cnt FROM users").fetchone()
            return int(row["cnt"]) if row else 0

    def create_user(
        self,
        email: str,
        password_hash: str,
        must_change_password: bool,
        ts: str,
    ) -> dict[str, Any]:
        norm_email = email.strip().lower()
        with self.lock, self.conn:
            cur = self.conn.execute(
                """
                INSERT INTO users (email, password_hash, must_change_password, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (norm_email, password_hash, 1 if must_change_password else 0, ts, ts),
            )
            user_id = int(cur.lastrowid)
        return {
            "id": user_id,
            "email": norm_email,
            "password_hash": password_hash,
            "must_change_password": bool(must_change_password),
            "created_at": ts,
            "updated_at": ts,
        }

    def get_user_by_email(self, email: str) -> dict[str, Any] | None:
        with self.lock:
            row = self.conn.execute(
                "SELECT * FROM users WHERE email = ?",
                (email.strip().lower(),),
            ).fetchone()
            return self._row_to_user(row)

    def get_user_by_id(self, user_id: int) -> dict[str, Any] | None:
        with self.lock:
            row = self.conn.execute("SELECT * FROM users WHERE id = ?", (int(user_id),)).fetchone()
            return self._row_to_user(row)

    def update_user_password(
        self,
        user_id: int,
        password_hash: str,
        must_change_password: bool,
        ts: str,
    ) -> None:
        with self.lock, self.conn:
            self.conn.execute(
                """
                UPDATE users
                SET password_hash = ?, must_change_password = ?, updated_at = ?
                WHERE id = ?
                """,
                (password_hash, 1 if must_change_password else 0, ts, int(user_id)),
            )

    def update_user_email(self, user_id: int, email: str, ts: str) -> None:
        norm_email = email.strip().lower()
        with self.lock, self.conn:
            self.conn.execute(
                """
                UPDATE users
                SET email = ?, updated_at = ?
                WHERE id = ?
                """,
                (norm_email, ts, int(user_id)),
            )

    def create_session(
        self,
        token_hash: str,
        user_id: int,
        created_at: str,
        expires_at: str,
        ip_address: str = "",
        user_agent: str = "",
    ) -> None:
        with self.lock, self.conn:
            self.conn.execute(
                """
                INSERT INTO sessions (token_hash, user_id, created_at, expires_at, ip_address, user_agent)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (token_hash, int(user_id), created_at, expires_at, ip_address, user_agent),
            )

    def list_user_sessions(self, user_id: int) -> list[dict[str, Any]]:
        with self.lock:
            rows = self.conn.execute(
                """
                SELECT rowid AS id, token_hash, created_at, expires_at, ip_address, user_agent
                FROM sessions
                WHERE user_id = ?
                ORDER BY created_at DESC, rowid DESC
                """,
                (int(user_id),),
            ).fetchall()
            return [
                {
                    "id": int(r["id"]),
                    "token_hash": r["token_hash"],
                    "created_at": r["created_at"],
                    "expires_at": r["expires_at"],
                    "ip_address": r["ip_address"] or "",
                    "user_agent": r["user_agent"] or "",
                }
                for r in rows
            ]

    def delete_user_session(self, user_id: int, session_id: int) -> bool:
        with self.lock, self.conn:
            cur = self.conn.execute(
                "DELETE FROM sessions WHERE user_id = ? AND rowid = ?",
                (int(user_id), int(session_id)),
            )
            return cur.rowcount > 0

    def get_session_with_user(self, token_hash: str) -> dict[str, Any] | None:
        with self.lock:
            row = self.conn.execute(
                """
                SELECT s.token_hash, s.expires_at, u.id, u.email, u.must_change_password, u.created_at, u.updated_at
                FROM sessions s
                JOIN users u ON u.id = s.user_id
                WHERE s.token_hash = ?
                """,
                (token_hash,),
            ).fetchone()
            if row is None:
                return None
            return {
                "token_hash": row["token_hash"],
                "expires_at": row["expires_at"],
                "user": {
                    "id": int(row["id"]),
                    "email": row["email"],
                    "must_change_password": bool(row["must_change_password"]),
                },
            }

    def delete_session(self, token_hash: str) -> None:
        with self.lock, self.conn:
            self.conn.execute("DELETE FROM sessions WHERE token_hash = ?", (token_hash,))

    def delete_other_sessions(self, user_id: int, keep_token_hash: str | None) -> None:
        with self.lock, self.conn:
            if keep_token_hash:
                self.conn.execute(
                    "DELETE FROM sessions WHERE user_id = ? AND token_hash != ?",
                    (int(user_id), keep_token_hash),
                )
            else:
                self.conn.execute("DELETE FROM sessions WHERE user_id = ?", (int(user_id),))

    def prune_expired_sessions(self, now_iso_str: str) -> int:
        with self.lock, self.conn:
            cur = self.conn.execute("DELETE FROM sessions WHERE expires_at <= ?", (now_iso_str,))
            return int(cur.rowcount or 0)

    @staticmethod
    def _row_to_user(row: sqlite3.Row | None) -> dict[str, Any] | None:
        if row is None:
            return None
        return {
            "id": int(row["id"]),
            "email": row["email"],
            "password_hash": row["password_hash"],
            "must_change_password": bool(row["must_change_password"]),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }
