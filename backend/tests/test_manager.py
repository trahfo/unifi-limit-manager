"""Isolated tests for quota_manager.manager."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from quota_manager.config import AppConfig, MB  # noqa: E402
from quota_manager.database import Database  # noqa: E402
from quota_manager.manager import QuotaManager  # noqa: E402


class FakeUniFiClient:
    def __init__(self, host="192.168.1.1", port=443, site="default", api_key=""):
        self.host = host
        self.port = port
        self.site = site
        self.api_key = api_key
        self.clients: list[dict] = []
        self.block_calls: list[tuple[str, bool]] = []
        self.poll_count = 0

    def list_clients(self):
        self.poll_count += 1
        if not self.api_key:
            raise RuntimeError("UNIFI_API_KEY ist nicht gesetzt.")
        return [dict(c) for c in self.clients]

    def set_client_blocked(self, mac: str, blocked: bool):
        self.block_calls.append((mac.lower(), blocked))
        return {"meta": {"rc": "ok"}}


def make_client(mac: str, name: str, rx: int, tx: int):
    return {
        "mac": mac.lower(),
        "name": name,
        "hostname": name,
        "model_name": name,
        "display_name": name,
        "ip": "192.168.1.10",
        "essid": "Home",
        "ap_name": "AP",
        "is_wired": False,
        "online": True,
        "blocked": False,
        "rx_bytes": rx,
        "tx_bytes": tx,
        "uptime": 1000,
    }


class QuotaManagerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.config = AppConfig(data_dir=Path(self.tmp.name), dry_run=True, poll_interval_seconds=300)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_api_key_and_dry_run_persist_across_restart_and_mask_secret(self) -> None:
        secret = "super-secret-unifi-key-9876"
        db1 = Database(self.config.db_file)
        fake1 = FakeUniFiClient(api_key="")
        fake1.clients = [make_client("aa:bb:cc:00:00:01", "MacBook", 10 * MB, 5 * MB)]
        mgr1 = QuotaManager(db1, fake1, self.config)
        try:
            st = mgr1.update_settings({
                "unifi_api_key": secret,
                "unifi_host": "10.0.0.1",
                "unifi_port": 8443,
                "unifi_site": "home",
                "dry_run": False,
            })
            self.assertEqual(fake1.poll_count, 1)
            self.assertTrue(st["status"]["unifi_connected"])
            self.assertFalse(st["settings"]["dry_run"])
            self.assertTrue(st["api_key_set"])
            self.assertEqual(st["api_key_source"], "saved")
            self.assertEqual(st["api_key_hint"], "••••9876")
            self.assertNotIn(secret, json.dumps(st))
        finally:
            mgr1.stop()
            db1.close()

        db2 = Database(self.config.db_file)
        fake2 = FakeUniFiClient(api_key="")
        mgr2 = QuotaManager(db2, fake2, self.config)
        try:
            self.assertEqual(fake2.api_key, secret)
            self.assertEqual(fake2.host, "10.0.0.1")
            self.assertEqual(fake2.port, 8443)
            self.assertEqual(fake2.site, "home")
            self.assertFalse(mgr2.get_state()["settings"]["dry_run"])

            st_clear = mgr2.update_settings({"unifi_api_key": ""})
            self.assertFalse(st_clear["api_key_set"])
            self.assertEqual(st_clear["api_key_source"], "none")
        finally:
            mgr2.stop()
            db2.close()

    def test_poll_interval_clamp_and_next_poll_sync(self) -> None:
        db = Database(self.config.db_file)
        mgr = QuotaManager(db, FakeUniFiClient(api_key="k1"), self.config)
        try:
            st = mgr.update_settings({"poll_interval_seconds": 120})
            self.assertEqual(st["settings"]["poll_interval_seconds"], 120)
            self.assertIsNotNone(st["status"]["next_poll_at"])

            st_min = mgr.update_settings({"poll_interval_seconds": 5})
            self.assertEqual(st_min["settings"]["poll_interval_seconds"], 30)
        finally:
            mgr.stop()
            db.close()

    def test_delta_reconnect_block_reset_and_30_day_stats(self) -> None:
        db = Database(self.config.db_file)
        fake = FakeUniFiClient(api_key="k1234")
        fake.clients = [
            make_client("aa:aa:aa:aa:aa:01", "Laptop", 100 * MB, 50 * MB),
            make_client("bb:bb:bb:bb:bb:02", "Phone", 20 * MB, 10 * MB),
        ]
        t0 = datetime(2026, 12, 25, 10, 0, 0).astimezone()
        t1 = datetime(2026, 12, 25, 10, 5, 0).astimezone()
        t2 = datetime(2026, 12, 25, 10, 10, 0).astimezone()
        t_next = datetime(2026, 12, 26, 6, 0, 0).astimezone()

        mgr = QuotaManager(db, fake, self.config)
        try:
            with mock.patch("quota_manager.manager.now_local", return_value=t0):
                mgr.update_settings({"dry_run": False})
                st = mgr.create_rule({
                    "name": "Gruppe A",
                    "daily_limit_mb": 200,
                    "reset_time": "05:00",
                    "devices": [
                        {"device_name": "Laptop", "mac": "aa:aa:aa:aa:aa:01"},
                        {"device_name": "Phone", "mac": "bb:bb:bb:bb:bb:02"},
                    ],
                })
                default_id = st["rules"][0]["id"]
                rule_id = st["rules"][-1]["id"]
            mgr.delete_rule(default_id)

            fake.clients = [
                make_client("aa:aa:aa:aa:aa:01", "Laptop", 200 * MB, 100 * MB),  # +150 MB
                make_client("bb:bb:bb:bb:bb:02", "Phone", 70 * MB, 40 * MB),     # +80 MB
            ]
            with mock.patch("quota_manager.manager.now_local", return_value=t1):
                mgr.poll_once()
            r1 = mgr.get_state()["rules"][0]
            self.assertEqual(r1["used_mb"], 230.0)
            self.assertTrue(r1["is_blocked"])
            self.assertEqual(len(r1["daily_stats"]["series"]), 30)

            # Reconnect on Laptop -> +20 MB
            fake.clients = [
                make_client("aa:aa:aa:aa:aa:01", "Laptop", 10 * MB, 10 * MB),
                make_client("bb:bb:bb:bb:bb:02", "Phone", 70 * MB, 40 * MB),
            ]
            with mock.patch("quota_manager.manager.now_local", return_value=t2):
                mgr.poll_once()

            # Next day reset
            fake.clients = [
                make_client("aa:aa:aa:aa:aa:01", "Laptop", 25 * MB, 25 * MB),  # +30 MB
                make_client("bb:bb:bb:bb:bb:02", "Phone", 70 * MB, 40 * MB),
            ]
            with mock.patch("quota_manager.manager.now_local", return_value=t_next):
                mgr.poll_once()

            for days_val in (7, 14, 30):
                stats = mgr.get_rule_daily_stats(rule_id, days=days_val)
                self.assertEqual(stats["days"], days_val)
                self.assertEqual(len(stats["series"]), days_val)
            by_date = {d["date"]: d for d in stats["series"]}
            self.assertEqual(by_date["2026-12-25"]["total_mb"], 250.0)
            self.assertEqual(by_date["2026-12-25"]["by_device"]["aa:aa:aa:aa:aa:01"], 170.0)
            self.assertEqual(by_date["2026-12-25"]["by_device"]["bb:bb:bb:bb:bb:02"], 80.0)
            self.assertEqual(by_date["2026-12-26"]["total_mb"], 30.0)
            self.assertFalse(mgr.get_state()["rules"][0]["is_blocked"])
        finally:
            mgr.stop()
            db.close()

    def test_group_crud_persists_across_restart(self) -> None:
        db1 = Database(self.config.db_file)
        mgr1 = QuotaManager(db1, FakeUniFiClient(api_key="abc"), self.config)
        try:
            st = mgr1.create_rule({
                "name": "TestGruppe",
                "daily_limit_mb": 400,
                "reset_time": "06:30",
                "devices": [{"device_name": "iPad", "mac": "cc:cc:cc:cc:cc:01"}],
            })
            rule_id = next(r["id"] for r in st["rules"] if r["name"] == "TestGruppe")
            mgr1.update_rule(rule_id, {"name": "Neu", "daily_limit_mb": 900, "enabled": False})
            mgr1.add_device(rule_id, {"device_name": "Switch", "mac": "cc:cc:cc:cc:cc:02"})
            mgr1.add_bonus(rule_id, {"add_mb": 100})
        finally:
            mgr1.stop()
            db1.close()

        db2 = Database(self.config.db_file)
        mgr2 = QuotaManager(db2, FakeUniFiClient(api_key="abc"), self.config)
        try:
            r = next(x for x in mgr2.get_state()["rules"] if x["id"] == rule_id)
            self.assertEqual(r["name"], "Neu")
            self.assertEqual(r["daily_limit_mb"], 900.0)
            self.assertEqual(r["bonus_mb"], 100.0)
            self.assertFalse(r["enabled"])
            self.assertEqual(len(r["devices"]), 2)
            mgr2.remove_device(rule_id, {"mac": "cc:cc:cc:cc:cc:02"})
            mgr2.delete_rule(rule_id)
            self.assertFalse(any(x["id"] == rule_id for x in mgr2.get_state()["rules"]))
        finally:
            mgr2.stop()
            db2.close()


if __name__ == "__main__":
    unittest.main()
