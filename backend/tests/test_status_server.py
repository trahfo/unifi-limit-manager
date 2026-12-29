"""Tests for group slugs, DB migration 003, rate limiter, and read-only status server."""

from __future__ import annotations

import json
import sqlite3
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from quota_manager.config import AppConfig, MB  # noqa: E402
from quota_manager.database import Database  # noqa: E402
from quota_manager.manager import QuotaManager  # noqa: E402
from quota_manager.status_server import RateLimiter, create_status_server  # noqa: E402
from quota_manager.time_utils import slugify, unique_slug  # noqa: E402


class FakeUniFiClient:
    def __init__(self):
        self.host = "192.168.1.1"
        self.port = 443
        self.site = "default"
        self.api_key = "test-key"

    def list_clients(self):
        return [{
            "mac": "aa:bb:cc:dd:ee:01",
            "name": "Vitus iPad",
            "hostname": "vitus-ipad",
            "model_name": "iPad",
            "display_name": "Vitus iPad",
            "ip": "10.10.20.15",
            "essid": "SOHU kids",
            "ap_name": "AP",
            "is_wired": False,
            "online": True,
            "blocked": False,
            "rx_bytes": 100 * MB,
            "tx_bytes": 50 * MB,
            "uptime": 1200,
        }]

    def set_client_blocked(self, mac: str, blocked: bool):
        return {"meta": {"rc": "ok"}}


class SlugUtilsTests(unittest.TestCase):
    def test_slugify_basic_and_umlauts(self) -> None:
        self.assertEqual(slugify("Vitus"), "vitus")
        self.assertEqual(slugify("Jörg & Bärbel!"), "joerg-baerbel")
        self.assertEqual(slugify("Große Gruppe"), "grosse-gruppe")
        self.assertEqual(slugify("   "), "gruppe")
        self.assertEqual(slugify("api"), "api-gruppe")
        self.assertEqual(slugify("status"), "status-gruppe")

    def test_unique_slug_appends_counter(self) -> None:
        existing = {"vitus", "vitus-2"}
        self.assertEqual(unique_slug("Vitus", existing), "vitus-3")


class Migration003Tests(unittest.TestCase):
    def test_backfills_unique_slugs_for_existing_groups(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "quota.db"
            conn = sqlite3.connect(str(db_path))
            conn.executescript(
                """
                CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, name TEXT NOT NULL, applied_at TEXT NOT NULL);
                INSERT INTO schema_migrations VALUES (1, '001_initial_schema', '2026-01-01T00:00:00');
                INSERT INTO schema_migrations VALUES (2, '002_session_metadata', '2026-01-01T00:00:00');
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
                    group_id TEXT NOT NULL,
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
                    group_id TEXT NOT NULL,
                    device_key TEXT NOT NULL,
                    device_name TEXT NOT NULL,
                    mac TEXT NOT NULL DEFAULT '',
                    used_bytes INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY (usage_date, group_id, device_key)
                );
                CREATE TABLE events (id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, level TEXT NOT NULL, message TEXT NOT NULL);
                CREATE TABLE users (id INTEGER PRIMARY KEY AUTOINCREMENT, email TEXT NOT NULL UNIQUE, password_hash TEXT NOT NULL, must_change_password INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
                CREATE TABLE sessions (token_hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL, created_at TEXT NOT NULL, expires_at TEXT NOT NULL, ip_address TEXT NOT NULL DEFAULT '', user_agent TEXT NOT NULL DEFAULT '');
                INSERT INTO meta VALUES ('initialized', '1');
                INSERT INTO groups VALUES ('g1', 'Vitus', 500, 0, '05:00', 1, '2026-01-01T05:00:00', 0);
                INSERT INTO groups VALUES ('g2', 'Vitus', 600, 0, '05:00', 1, '2026-01-01T05:00:00', 1);
                """
            )
            conn.commit()
            conn.close()

            db = Database(db_path)
            try:
                self.assertEqual(db.get_schema_version(), 3)
                state = db.load_or_initialize_state(Path(tmp) / "none.json", lambda: {}, True, 300)
                slugs = [r["slug"] for r in state["rules"]]
                self.assertEqual(slugs, ["vitus", "vitus-2"])
            finally:
                db.close()


class RateLimiterTests(unittest.TestCase):
    def test_sliding_window(self) -> None:
        limiter = RateLimiter(max_requests=2, window_seconds=10)
        self.assertEqual(limiter.allow("1.2.3.4", now=100.0)[0], True)
        self.assertEqual(limiter.allow("1.2.3.4", now=101.0)[0], True)
        allowed, retry_after = limiter.allow("1.2.3.4", now=102.0)
        self.assertFalse(allowed)
        self.assertGreaterEqual(retry_after, 1)
        # Other IP is unaffected
        self.assertTrue(limiter.allow("5.6.7.8", now=102.0)[0])
        # After window expires, allowed again
        self.assertTrue(limiter.allow("1.2.3.4", now=111.0)[0])


class StatusServerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.config = AppConfig(
            data_dir=Path(self.tmp.name),
            static_dir=Path(self.tmp.name) / "static",
            dry_run=False,
            poll_interval_seconds=300,
        )
        self.config.static_dir.mkdir(parents=True, exist_ok=True)
        (self.config.static_dir / "favicon.svg").write_text("<svg></svg>", encoding="utf-8")
        (self.config.static_dir / "icon-192.png").write_bytes(b"\x89PNG\r\n\x1a\n")
        (self.config.static_dir / "icon-512.png").write_bytes(b"\x89PNG\r\n\x1a\n")

        self.db = Database(self.config.db_file)
        self.mgr = QuotaManager(self.db, FakeUniFiClient(), self.config)
        self.mgr.create_rule({
            "name": "Vitus",
            "daily_limit_mb": 1000,
            "bonus_mb": 200,
            "reset_time": "05:00",
            "devices": [{"device_name": "Vitus iPad", "mac": "aa:bb:cc:dd:ee:01"}],
        })
        self.mgr.create_rule({
            "name": "Maja",
            "daily_limit_mb": 500,
            "devices": [{"device_name": "Maja Handy", "mac": "aa:bb:cc:dd:ee:02"}],
        })

        self.server = create_status_server(
            "127.0.0.1",
            0,
            self.mgr,
            self.config.static_dir,
            rate_limit_max=5,
            rate_limit_window_seconds=60,
            trusted_proxies=(),
        )
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.mgr.stop()
        self.db.close()
        self.tmp.cleanup()

    def _get(self, path: str, method: str = "GET", headers: dict[str, str] | None = None):
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}",
            headers=headers or {},
            method=method,
        )
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                return resp.status, resp.read().decode("utf-8", errors="replace"), resp.headers
        except urllib.error.HTTPError as err:
            try:
                return err.code, err.read().decode("utf-8", errors="replace"), err.headers
            finally:
                err.close()

    def test_status_page_and_api_minimal_no_leak(self) -> None:
        status, html_body, _ = self._get("/vitus")
        self.assertEqual(status, 200)
        self.assertIn("Vitus", html_body)
        self.assertIn("/vitus", html_body)
        self.assertNotIn("aa:bb:cc:dd:ee:01", html_body)
        self.assertNotIn("10.10.20.15", html_body)
        self.assertNotIn("Maja", html_body)

        status, json_body, _ = self._get("/api/status/vitus")
        self.assertEqual(status, 200)
        data = json.loads(json_body)
        self.assertEqual(data["slug"], "vitus")
        self.assertEqual(data["name"], "Vitus")
        self.assertEqual(data["daily_limit_mb"], 1000.0)
        self.assertEqual(data["bonus_mb"], 200.0)
        self.assertEqual(data["effective_limit_mb"], 1200.0)
        self.assertNotIn("devices", data)
        self.assertNotIn("id", data)

    def test_root_does_not_enumerate_groups(self) -> None:
        status, body, _ = self._get("/")
        self.assertEqual(status, 200)
        self.assertNotIn("Maja", body)
        self.assertNotIn("10.10.20.15", body)

    def test_unknown_slug_and_methods(self) -> None:
        status, _, _ = self._get("/unbekannt")
        self.assertEqual(status, 404)
        status, _, _ = self._get("/api/status/unbekannt")
        self.assertEqual(status, 404)
        status, _, _ = self._get("/api/state")
        self.assertEqual(status, 404)
        status, _, _ = self._get("/vitus", method="POST")
        self.assertEqual(status, 405)

    def test_rate_limit_enforced_and_up_exempt(self) -> None:
        for _ in range(5):
            status, _, _ = self._get("/api/status/vitus", headers={"X-Forwarded-For": "9.9.9.9"})
            self.assertEqual(status, 200)
        status, body, headers = self._get("/api/status/vitus", headers={"X-Forwarded-For": "8.8.8.8"})
        self.assertEqual(status, 429)
        self.assertIn("Retry-After", headers)
        self.assertIn("Zu viele Anfragen", body)

        status, up_body, _ = self._get("/up")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(up_body), {"status": "ok"})

    def test_pwa_manifest_service_worker_and_icons(self) -> None:
        status, html_body, _ = self._get("/vitus")
        self.assertEqual(status, 200)
        self.assertIn('/manifest/vitus.webmanifest', html_body)
        self.assertIn('notify-btn', html_body)
        self.assertIn('install-btn', html_body)

        status, manifest_body, headers = self._get("/manifest/vitus.webmanifest")
        self.assertEqual(status, 200)
        self.assertIn("application/manifest+json", headers.get("Content-Type", ""))
        manifest = json.loads(manifest_body)
        self.assertEqual(manifest["start_url"], "/vitus")
        self.assertEqual(manifest["display"], "standalone")
        self.assertTrue(any(icon["sizes"] == "192x192" for icon in manifest["icons"]))

        status, sw_body, sw_headers = self._get("/sw.js")
        self.assertEqual(status, 200)
        self.assertEqual(sw_headers.get("Service-Worker-Allowed"), "/")
        self.assertIn("notificationclick", sw_body)

        status, _, icon_headers = self._get("/icon-192.png")
        self.assertEqual(status, 200)
        self.assertEqual(icon_headers.get("Content-Type"), "image/png")


if __name__ == "__main__":
    unittest.main()
