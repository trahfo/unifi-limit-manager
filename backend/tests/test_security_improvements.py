"""Tests for security, migration, healthcheck, session metadata, and low-RAM hashing improvements."""

from __future__ import annotations

import http.cookiejar
import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from datetime import timedelta
from pathlib import Path
from unittest import mock

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from quota_manager.auth import AuthService, PasswordHasher  # noqa: E402
from quota_manager.config import AppConfig, DEFAULT_TRUSTED_PROXIES  # noqa: E402
from quota_manager.database import Database  # noqa: E402
from quota_manager.http_server import create_server  # noqa: E402
from quota_manager.manager import QuotaManager  # noqa: E402
from quota_manager.security import (  # noqa: E402
    SecretStr,
    parse_bool,
    validate_email,
    validate_finite_float,
    validate_poll_interval,
    validate_port,
    validate_reset_time,
)
from quota_manager.time_utils import now_local  # noqa: E402


class DummyUniFi:
    host = "192.168.1.1"
    port = 443
    site = "default"
    api_key = SecretStr("")

    def list_clients(self):
        return []

    def set_client_blocked(self, mac: str, blocked: bool):
        return {}


class SecurityAndMigrationsTests(unittest.TestCase):
    def test_secret_str_masks_and_rejects_json(self) -> None:
        secret = SecretStr("super-secret-api-key")
        self.assertEqual(repr(secret), "SecretStr('***')")
        self.assertEqual(str(secret), "***")
        self.assertTrue(bool(secret))
        self.assertEqual(secret.reveal(), "super-secret-api-key")
        self.assertEqual(secret, "super-secret-api-key")
        self.assertEqual(secret, SecretStr("super-secret-api-key"))
        self.assertNotEqual(secret, "wrong")
        self.assertFalse(bool(SecretStr("")))
        with self.assertRaises(TypeError):
            json.dumps({"key": secret})

    def test_validation_helpers(self) -> None:
        self.assertTrue(parse_bool("yes"))
        self.assertFalse(parse_bool("0", True))
        self.assertEqual(validate_port(99999), 65535)
        self.assertEqual(validate_port(0), 1)
        self.assertEqual(validate_poll_interval(5), 30)
        self.assertEqual(validate_poll_interval(9999), 3600)
        self.assertEqual(validate_email("  Fam@Sommerhuber.Name "), "fam@sommerhuber.name")
        with self.assertRaises(ValueError):
            validate_email("not-an-email")
        self.assertEqual(validate_reset_time("07:30"), "07:30")
        with self.assertRaises(ValueError):
            validate_reset_time("25:99")
        self.assertEqual(validate_finite_float("12.5", field="x", minimum=1.0), 12.5)
        with self.assertRaises(ValueError):
            validate_finite_float(float("nan"), field="x")

    def test_trusted_proxies_from_env(self) -> None:
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(AppConfig.from_env().trusted_proxies, DEFAULT_TRUSTED_PROXIES)
        with mock.patch.dict(os.environ, {"TRUSTED_PROXIES": "10.0.0.1, 172.30.32.0/23"}, clear=True):
            self.assertEqual(AppConfig.from_env().trusted_proxies, ("10.0.0.1", "172.30.32.0/23"))

    def test_default_hasher_uses_pbkdf2_and_verifies_legacy_scrypt(self) -> None:
        default_hasher = PasswordHasher()
        self.assertEqual(default_hasher.algorithm, "pbkdf2_sha256")
        self.assertEqual(default_hasher.iterations, 600_000)

        fast_pbkdf2 = PasswordHasher(iterations=10_000)
        encoded = fast_pbkdf2.hash("PiFriendlyPass!")
        self.assertTrue(encoded.startswith("pbkdf2_sha256$10000$"))
        self.assertTrue(fast_pbkdf2.verify("PiFriendlyPass!", encoded))
        self.assertFalse(fast_pbkdf2.verify("Wrong!", encoded))

        legacy_scrypt = PasswordHasher(n=1024, r=8, p=1)
        scrypt_hash = legacy_scrypt.hash("LegacyPass!")
        self.assertTrue(scrypt_hash.startswith("scrypt$"))
        self.assertTrue(default_hasher.verify("LegacyPass!", scrypt_hash))
        self.assertFalse(default_hasher.verify("Wrong!", scrypt_hash))

    def test_schema_migrations_and_periodic_session_pruning(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "quota.db")
            try:
                self.assertEqual(db.get_schema_version(), 2)
                auth = AuthService(db, hasher=PasswordHasher(iterations=1_000))
                user, _ = auth.ensure_default_user("fam@sommerhuber.name", "StartPass123!")
                assert user is not None

                past = (now_local() - timedelta(minutes=10)).isoformat(timespec="seconds")
                future = (now_local() + timedelta(hours=1)).isoformat(timespec="seconds")
                db.create_session("expired-hash", user["id"], past, past, "1.2.3.4", "OldBrowser")
                db.create_session("active-hash", user["id"], past, future, "5.6.7.8", "NewBrowser")

                cfg = AppConfig(data_dir=Path(tmp), static_dir=Path(tmp) / "static")
                mgr = QuotaManager(db, DummyUniFi(), cfg)
                mgr.poll_once()

                self.assertIsNone(db.get_session_with_user("expired-hash"))
                self.assertIsNotNone(db.get_session_with_user("active-hash"))
            finally:
                db.close()

    def test_up_healthcheck_security_headers_sessions_and_untrusted_proxy(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            static_dir = Path(tmp) / "static"
            static_dir.mkdir(parents=True, exist_ok=True)
            (static_dir / "index.html").write_text("<h1>OK</h1>", encoding="utf-8")

            cfg = AppConfig(data_dir=Path(tmp), static_dir=static_dir)
            db = Database(cfg.db_file)
            auth = AuthService(db, hasher=PasswordHasher(iterations=1_000))
            auth.ensure_default_user("fam@sommerhuber.name", "StartPass123!")
            mgr = QuotaManager(db, DummyUniFi(), cfg)
            # Configure trusted_proxies excluding 127.0.0.1 to simulate untrusted LAN client
            server = create_server("127.0.0.1", 0, mgr, auth, static_dir, trusted_proxies=("172.30.32.2",))
            port = server.server_address[1]
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()

            jar = http.cookiejar.CookieJar()
            opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))

            def req(method: str, path: str, body: dict | None = None, headers: dict[str, str] | None = None):
                data = json.dumps(body).encode("utf-8") if body is not None else None
                hdrs = {"Content-Type": "application/json"}
                if headers:
                    hdrs.update(headers)
                r = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data, headers=hdrs, method=method)
                try:
                    with opener.open(r, timeout=5) as resp:
                        raw = resp.read().decode("utf-8")
                        return resp.status, raw, resp.headers
                except urllib.error.HTTPError as err:
                    raw = err.read().decode("utf-8")
                    err.close()
                    return err.code, raw, err.headers

            try:
                # 1. Unauthenticated /up returns 200 with security headers
                code, raw, hdrs = req("GET", "/up")
                self.assertEqual(code, 200)
                self.assertEqual(json.loads(raw), {"status": "ok"})
                self.assertEqual(hdrs.get("X-Content-Type-Options"), "nosniff")
                self.assertEqual(hdrs.get("Referrer-Policy"), "same-origin")
                self.assertEqual(hdrs.get("Content-Security-Policy"), "frame-ancestors 'self'")

                # 2. Static asset also has security headers
                code, _, hdrs = req("GET", "/")
                self.assertEqual(code, 200)
                self.assertEqual(hdrs.get("X-Content-Type-Options"), "nosniff")
                self.assertEqual(hdrs.get("Content-Security-Policy"), "frame-ancestors 'self'")

                # 3. Untrusted proxy headers are ignored (no Secure cookie, spoofed IP ignored)
                code, _, hdrs = req(
                    "POST",
                    "/api/auth/login",
                    {"email": "fam@sommerhuber.name", "password": "StartPass123!"},
                    headers={
                        "X-Forwarded-Proto": "https",
                        "X-Forwarded-For": "203.0.113.99",
                        "User-Agent": "UnitTestBrowser/1.0",
                    },
                )
                self.assertEqual(code, 200)
                self.assertNotIn("Secure", hdrs.get("Set-Cookie", ""))

                # 4. Session metadata stored with direct socket IP (not spoofed XFF)
                code, raw, _ = req("GET", "/api/auth/sessions")
                self.assertEqual(code, 200)
                sessions = json.loads(raw)["sessions"]
                self.assertEqual(len(sessions), 1)
                self.assertEqual(sessions[0]["ip_address"], "127.0.0.1")
                self.assertEqual(sessions[0]["user_agent"], "UnitTestBrowser/1.0")
                self.assertTrue(sessions[0]["is_current"])

                # 5. Revoke session by ID logs out that session
                sess_id = sessions[0]["id"]
                code, _, _ = req("DELETE", f"/api/auth/sessions/{sess_id}")
                self.assertEqual(code, 200)
                code, _, _ = req("GET", "/api/auth/sessions")
                self.assertEqual(code, 401)
            finally:
                server.shutdown()
                server.server_close()
                mgr.stop()
                db.close()


if __name__ == "__main__":
    unittest.main()
