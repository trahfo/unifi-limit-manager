"""Isolated tests for quota_manager.time_utils."""

from __future__ import annotations

import sys
import unittest
from datetime import datetime
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from quota_manager.time_utils import (  # noqa: E402
    compute_last_reset_boundary,
    device_key,
    looks_like_mac,
    make_device,
    migrate_rule,
    next_reset_time,
)


class TimeUtilsTests(unittest.TestCase):
    def test_compute_last_reset_boundary_before_and_after_hour(self) -> None:
        after = datetime(2026, 12, 26, 10, 30, 0).astimezone()
        b_after = compute_last_reset_boundary("05:00", after)
        self.assertEqual(b_after.date().isoformat(), "2026-12-26")
        self.assertEqual((b_after.hour, b_after.minute), (5, 0))

        before = datetime(2026, 12, 26, 3, 15, 0).astimezone()
        b_before = compute_last_reset_boundary("05:00", before)
        self.assertEqual(b_before.date().isoformat(), "2026-12-25")
        self.assertEqual((b_before.hour, b_before.minute), (5, 0))

        next_r = next_reset_time("05:00", before)
        self.assertEqual(next_r.date().isoformat(), "2026-12-26")

    def test_compute_last_reset_boundary_invalid_falls_back_to_0500(self) -> None:
        ref = datetime(2026, 12, 26, 12, 0, 0).astimezone()
        b = compute_last_reset_boundary("invalid", ref)
        self.assertEqual((b.hour, b.minute), (5, 0))

    def test_looks_like_mac_and_device_key(self) -> None:
        self.assertTrue(looks_like_mac("AA:BB:CC:DD:EE:FF"))
        self.assertTrue(looks_like_mac("aa-bb-cc-dd-ee-ff"))
        self.assertTrue(looks_like_mac("aabbccddeeff"))
        self.assertFalse(looks_like_mac("Rosis-MBP"))

        self.assertEqual(device_key({"mac": "AA:BB:CC:DD:EE:FF", "device_name": "Phone"}), "aa:bb:cc:dd:ee:ff")
        self.assertEqual(device_key({"mac": "", "device_name": "MyDevice"}), "mydevice")

    def test_make_device_infers_mac_from_name(self) -> None:
        dev = make_device("B6:66:EF:60:FD:31")
        self.assertEqual(dev["mac"], "b6:66:ef:60:fd:31")
        self.assertEqual(dev["used_bytes_today"], 0)
        self.assertFalse(dev["online"])

    def test_migrate_rule_legacy_single_device(self) -> None:
        legacy = {
            "id": "r1",
            "device_name": "OldMac",
            "mac": "AA:5E:60:E8:AB:9B",
            "daily_limit_mb": 400,
            "bonus_mb": 20,
            "used_bytes_today": 12345,
            "reset_time": "06:00",
            "enabled": True,
        }
        migrated = migrate_rule(legacy)
        self.assertEqual(migrated["name"], "OldMac")
        self.assertEqual(len(migrated["devices"]), 1)
        self.assertEqual(migrated["devices"][0]["mac"], "aa:5e:60:e8:ab:9b")
        self.assertEqual(migrated["devices"][0]["used_bytes_today"], 12345)


if __name__ == "__main__":
    unittest.main()
