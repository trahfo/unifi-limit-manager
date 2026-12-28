"""Isolated tests for quota_manager.database."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from quota_manager.config import MAX_EVENTS, MB  # noqa: E402
from quota_manager.database import Database  # noqa: E402


class DatabaseTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.db_path = self.dir / "quota.db"
        self.state_file = self.dir / "state.json"
        self.db = Database(self.db_path)

    def tearDown(self) -> None:
        self.db.close()
        self.tmp.cleanup()

    def test_migration_from_state_json_preserves_order_and_seeds_usage(self) -> None:
        legacy = {
            "settings": {"dry_run": False, "poll_interval_seconds": 180},
            "rules": [
                {
                    "id": "rule-1",
                    "name": "Kids",
                    "daily_limit_mb": 750.0,
                    "bonus_mb": 50.0,
                    "reset_time": "05:00",
                    "enabled": True,
                    "last_reset_boundary": "2026-12-26T05:00:00+01:00",
                    "devices": [
                        {"device_name": "Laptop", "mac": "aa:bb:cc:dd:ee:01", "used_bytes_today": 250 * MB},
                        {"device_name": "Phone", "mac": "aa:bb:cc:dd:ee:02", "used_bytes_today": 100 * MB},
                    ],
                }
            ],
            "status": {"last_poll_at": "2026-12-26T12:00:00+01:00", "unifi_connected": True, "unifi_error": None, "next_poll_at": None},
            "events": [
                {"ts": "2026-12-26T12:00:00+01:00", "level": "info", "message": "Neuestes"},
                {"ts": "2026-12-26T10:00:00+01:00", "level": "info", "message": "Älteres"},
            ],
        }
        self.state_file.write_text(json.dumps(legacy), encoding="utf-8")

        loaded = self.db.load_or_initialize_state(self.state_file, lambda: {}, True, 300)
        self.assertFalse(loaded["settings"]["dry_run"])
        self.assertEqual(loaded["settings"]["poll_interval_seconds"], 180)
        self.assertEqual(loaded["events"][0]["message"], "Neuestes")
        self.assertEqual(loaded["events"][1]["message"], "Älteres")

        rows = self.db.query_daily_usage("rule-1", "2026-12-26", "2026-12-26")
        self.assertEqual(len(rows), 2)
        self.assertTrue(self.state_file.exists())

    def test_save_state_preserves_daily_usage_for_active_groups(self) -> None:
        state = {
            "settings": {"dry_run": True, "poll_interval_seconds": 300},
            "status": {"last_poll_at": None, "unifi_connected": False, "unifi_error": None, "next_poll_at": None},
            "rules": [
                {
                    "id": "g1",
                    "name": "G1",
                    "daily_limit_mb": 500,
                    "bonus_mb": 0,
                    "reset_time": "05:00",
                    "enabled": True,
                    "last_reset_boundary": "2026-12-26T05:00:00+01:00",
                    "devices": [{"device_name": "Dev", "mac": "aa:00:00:00:00:01", "used_bytes_today": 50 * MB}],
                }
            ],
            "events": [],
        }
        self.db.save_state(state)
        self.db.sync_daily_usage(state["rules"][0], "2026-12-25")

        # Update group name and save again — historical row must remain
        state["rules"][0]["name"] = "G1-Updated"
        self.db.save_state(state)
        rows = self.db.query_daily_usage("g1", "2026-12-25", "2026-12-25")
        self.assertEqual(len(rows), 1)
        self.assertEqual(int(rows[0]["used_bytes"]), 50 * MB)

    def test_sync_daily_usage_merges_name_key_into_mac_key(self) -> None:
        state = {
            "settings": {"dry_run": True, "poll_interval_seconds": 300},
            "status": {"last_poll_at": None, "unifi_connected": False, "unifi_error": None, "next_poll_at": None},
            "rules": [
                {
                    "id": "g1",
                    "name": "G1",
                    "daily_limit_mb": 500,
                    "bonus_mb": 0,
                    "reset_time": "05:00",
                    "enabled": True,
                    "last_reset_boundary": "2026-12-26T05:00:00+01:00",
                    "devices": [{"device_name": "iPhone", "mac": "", "used_bytes_today": 80 * MB}],
                }
            ],
            "events": [],
        }
        self.db.save_state(state)
        self.db.sync_daily_usage(state["rules"][0], "2026-12-26")

        # Later MAC is discovered with 100 MB
        state["rules"][0]["devices"][0]["mac"] = "bb:bb:bb:bb:bb:01"
        state["rules"][0]["devices"][0]["used_bytes_today"] = 100 * MB
        self.db.sync_daily_usage(state["rules"][0], "2026-12-26")

        rows = self.db.query_daily_usage("g1", "2026-12-26", "2026-12-26")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["device_key"], "bb:bb:bb:bb:bb:01")
        self.assertEqual(int(rows[0]["used_bytes"]), 100 * MB)

    def test_events_are_capped_at_max_events(self) -> None:
        for i in range(MAX_EVENTS + 15):
            self.db.add_event(f"2026-12-26T12:00:{i % 60:02d}+01:00", "info", f"msg-{i}")
        loaded = self.db.load_or_initialize_state(None, lambda: {"settings": {}, "status": {}, "rules": [], "events": []}, True, 300)
        self.assertEqual(len(loaded["events"]), MAX_EVENTS)
        self.assertEqual(loaded["events"][0]["message"], f"msg-{MAX_EVENTS + 14}")

    def test_user_and_session_crud(self) -> None:
        self.assertEqual(self.db.count_users(), 0)
        u = self.db.create_user("Fam@Sommerhuber.name", "hash1", True, "2026-12-26T10:00:00+01:00")
        self.assertEqual(u["email"], "fam@sommerhuber.name")
        self.assertEqual(self.db.count_users(), 1)

        fetched = self.db.get_user_by_email("fam@sommerhuber.name")
        self.assertIsNotNone(fetched)
        assert fetched is not None
        self.assertTrue(fetched["must_change_password"])

        self.db.create_session("tok-a", u["id"], "2026-12-26T10:00:00+01:00", "2027-01-26T10:00:00+01:00")
        self.db.create_session("tok-b", u["id"], "2026-12-26T10:00:00+01:00", "2027-01-26T10:00:00+01:00")
        self.assertIsNotNone(self.db.get_session_with_user("tok-a"))

        self.db.delete_other_sessions(u["id"], "tok-a")
        self.assertIsNotNone(self.db.get_session_with_user("tok-a"))
        self.assertIsNone(self.db.get_session_with_user("tok-b"))

        self.db.delete_session("tok-a")
        self.assertIsNone(self.db.get_session_with_user("tok-a"))

    def test_existing_pre_auth_db_upgrade_adds_users_and_sessions(self) -> None:
        legacy_db_path = self.dir / "legacy.db"
        import sqlite3

        conn = sqlite3.connect(str(legacy_db_path))
        with conn:
            conn.executescript(
                """
                CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);
                CREATE TABLE groups (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    daily_limit_mb REAL NOT NULL,
                    bonus_mb REAL NOT NULL DEFAULT 0,
                    reset_time TEXT NOT NULL DEFAULT '05:00',
                    enabled INTEGER NOT NULL DEFAULT 1,
                    last_reset_boundary TEXT NOT NULL,
                    position INTEGER NOT NULL DEFAULT 0
                );
                CREATE TABLE group_devices (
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
                CREATE TABLE daily_device_usage (
                    usage_date TEXT NOT NULL,
                    group_id TEXT NOT NULL REFERENCES groups(id) ON DELETE CASCADE,
                    device_key TEXT NOT NULL,
                    device_name TEXT NOT NULL,
                    mac TEXT NOT NULL DEFAULT '',
                    used_bytes INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY (usage_date, group_id, device_key)
                );
                CREATE TABLE events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts TEXT NOT NULL,
                    level TEXT NOT NULL,
                    message TEXT NOT NULL
                );
                INSERT INTO meta (key, value) VALUES ('initialized', '1');
                INSERT INTO groups (id, name, daily_limit_mb, bonus_mb, reset_time, enabled, last_reset_boundary, position)
                VALUES ('existing-g', 'Existing', 500, 0, '05:00', 1, '2026-12-26T05:00:00+01:00', 0);
                """
            )
        conn.close()

        upgraded_db = Database(legacy_db_path)
        try:
            self.assertEqual(upgraded_db.count_users(), 0)
            loaded = upgraded_db.load_or_initialize_state(None, lambda: {}, True, 300)
            self.assertEqual(len(loaded["rules"]), 1)
            self.assertEqual(loaded["rules"][0]["id"], "existing-g")
            u = upgraded_db.create_user("fam@sommerhuber.name", "scrypt$1024$8$1$00$00", True, "2026-12-26T12:00:00+01:00")
            self.assertEqual(u["email"], "fam@sommerhuber.name")
            self.assertEqual(upgraded_db.count_users(), 1)
        finally:
            upgraded_db.close()


if __name__ == "__main__":
    unittest.main()
