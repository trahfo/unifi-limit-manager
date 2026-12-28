"""Isolated tests for quota_manager.config."""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path
from unittest import mock

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from quota_manager.config import AppConfig, DEFAULT_ADMIN_EMAIL, SESSION_TTL_SECONDS  # noqa: E402


class ConfigTests(unittest.TestCase):
    def test_from_env_defaults(self) -> None:
        with mock.patch.dict(os.environ, {}, clear=True):
            cfg = AppConfig.from_env()

        base_dir = Path(__file__).resolve().parent.parent.parent
        self.assertEqual(cfg.unifi_host, "192.168.1.1")
        self.assertEqual(cfg.unifi_port, 443)
        self.assertEqual(cfg.unifi_site, "default")
        self.assertEqual(cfg.unifi_api_key, "")
        self.assertFalse(cfg.unifi_verify_ssl)
        self.assertEqual(cfg.poll_interval_seconds, 300)
        self.assertTrue(cfg.dry_run)
        self.assertEqual(cfg.listen_port, 8099)
        self.assertEqual(cfg.data_dir, base_dir / "data")
        self.assertEqual(cfg.static_dir, base_dir / "frontend" / "dist")
        self.assertEqual(cfg.db_file, base_dir / "data" / "quota.db")
        self.assertEqual(cfg.state_file, base_dir / "data" / "state.json")
        self.assertEqual(cfg.default_admin_email, DEFAULT_ADMIN_EMAIL)
        self.assertEqual(cfg.default_admin_password, "")
        self.assertEqual(SESSION_TTL_SECONDS, 120 * 24 * 3600)

    def test_from_env_overrides_and_clamps(self) -> None:
        env = {
            "UNIFI_HOST": " 10.10.0.1 ",
            "UNIFI_PORT": "8443",
            "UNIFI_SITE": " home ",
            "UNIFI_API_KEY": " secret-key ",
            "UNIFI_VERIFY_SSL": "true",
            "POLL_INTERVAL_SECONDS": "10",
            "DRY_RUN": "false",
            "PORT": "9090",
            "DATA_DIR": "/tmp/qm-data",
            "STATIC_DIR": "/tmp/qm-static",
            "ADMIN_EMAIL": " Fam@Sommerhuber.Name ",
            "ADMIN_PASSWORD": " MyInitialPass! ",
        }
        with mock.patch.dict(os.environ, env, clear=True):
            cfg = AppConfig.from_env()

        self.assertEqual(cfg.unifi_host, "10.10.0.1")
        self.assertEqual(cfg.unifi_port, 8443)
        self.assertEqual(cfg.unifi_site, "home")
        self.assertEqual(cfg.unifi_api_key, "secret-key")
        self.assertTrue(cfg.unifi_verify_ssl)
        self.assertEqual(cfg.poll_interval_seconds, 30)
        self.assertFalse(cfg.dry_run)
        self.assertEqual(cfg.listen_port, 9090)
        self.assertEqual(cfg.data_dir, Path("/tmp/qm-data"))
        self.assertEqual(cfg.static_dir, Path("/tmp/qm-static"))
        self.assertEqual(cfg.db_file, Path("/tmp/qm-data/quota.db"))
        self.assertEqual(cfg.state_file, Path("/tmp/qm-data/state.json"))
        self.assertEqual(cfg.default_admin_email, "fam@sommerhuber.name")
        self.assertEqual(cfg.default_admin_password, "MyInitialPass!")

    def test_from_env_empty_strings_fallback_to_defaults(self) -> None:
        env = {
            "UNIFI_HOST": "   ",
            "UNIFI_PORT": "",
            "UNIFI_SITE": "",
            "UNIFI_VERIFY_SSL": "yes",
            "POLL_INTERVAL_SECONDS": "   ",
            "DRY_RUN": "0",
            "PORT": "",
            "DATA_DIR": "",
            "STATIC_DIR": " ",
            "ADMIN_EMAIL": "  ",
        }
        with mock.patch.dict(os.environ, env, clear=True):
            cfg = AppConfig.from_env()

        base_dir = Path(__file__).resolve().parent.parent.parent
        self.assertEqual(cfg.unifi_host, "192.168.1.1")
        self.assertEqual(cfg.unifi_port, 443)
        self.assertEqual(cfg.unifi_site, "default")
        self.assertTrue(cfg.unifi_verify_ssl)
        self.assertEqual(cfg.poll_interval_seconds, 300)
        self.assertFalse(cfg.dry_run)
        self.assertEqual(cfg.listen_port, 8099)
        self.assertEqual(cfg.data_dir, base_dir / "data")
        self.assertEqual(cfg.static_dir, base_dir / "frontend" / "dist")
        self.assertEqual(cfg.default_admin_email, DEFAULT_ADMIN_EMAIL)


if __name__ == "__main__":
    unittest.main()
