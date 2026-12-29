"""Isolated tests for quota_manager.auth."""

from __future__ import annotations

import sys
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from quota_manager.auth import AuthService, PasswordHasher  # noqa: E402
from quota_manager.database import Database  # noqa: E402
from quota_manager.time_utils import now_local  # noqa: E402


class AuthTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.tmp.name) / "quota.db")
        # Faster scrypt parameters only inside unit tests
        self.hasher = PasswordHasher(n=1024, r=8, p=1)
        self.auth = AuthService(self.db, hasher=self.hasher, max_failed_attempts=3, lockout_window_seconds=60)

    def tearDown(self) -> None:
        self.db.close()
        self.tmp.cleanup()

    def test_password_hasher_round_trip_and_tamper_rejection(self) -> None:
        h1 = self.hasher.hash("Geheim123!")
        h2 = self.hasher.hash("Geheim123!")
        self.assertNotEqual(h1, h2)
        self.assertTrue(self.hasher.verify("Geheim123!", h1))
        self.assertFalse(self.hasher.verify("Falsch123!", h1))
        self.assertFalse(self.hasher.verify("Geheim123!", h1[:-2] + "00"))
        self.assertFalse(self.hasher.verify("Geheim123!", "invalid-format"))

    def test_ensure_default_user_generated_and_idempotent(self) -> None:
        user, generated = self.auth.ensure_default_user("admin@example.com")
        self.assertIsNotNone(user)
        self.assertIsNotNone(generated)
        assert user is not None and generated is not None
        self.assertEqual(user["email"], "admin@example.com")
        self.assertTrue(user["must_change_password"])

        # Second call does not overwrite or generate another password
        user2, generated2 = self.auth.ensure_default_user("admin@example.com", "OtherPass123!")
        self.assertIsNone(generated2)
        self.assertEqual(user2["email"], "admin@example.com")

        # Original generated password still logs in
        token, logged_in = self.auth.login("admin@example.com", generated, client_ip="127.0.0.1")
        self.assertTrue(token)
        self.assertEqual(logged_in["email"], "admin@example.com")

    def test_ensure_default_user_with_explicit_password(self) -> None:
        user, generated = self.auth.ensure_default_user("admin@example.com", "StartPass123!")
        self.assertIsNone(generated)
        assert user is not None
        self.assertFalse(user["must_change_password"])

    def test_login_logout_and_expired_session(self) -> None:
        self.auth.ensure_default_user("admin@example.com", "StartPass123!")
        token, user = self.auth.login("ADMIN@example.com", "StartPass123!", client_ip="10.0.0.1")
        self.assertEqual(self.auth.authenticate(token)["email"], user["email"])

        self.auth.logout(token)
        self.assertIsNone(self.auth.authenticate(token))
        self.assertIsNone(self.auth.authenticate("nonexistent-token"))

        # Insert an already-expired session directly
        past = (now_local() - timedelta(minutes=5)).isoformat(timespec="seconds")
        import hashlib
        self.db.create_session(hashlib.sha256(b"expired-tok").hexdigest(), user["id"], past, past)
        self.assertIsNone(self.auth.authenticate("expired-tok"))

    def test_change_password_clears_flag_and_revokes_other_sessions(self) -> None:
        user, generated = self.auth.ensure_default_user("admin@example.com")
        assert user is not None and generated is not None
        tok1, _ = self.auth.login("admin@example.com", generated, client_ip="1.1.1.1")
        tok2, _ = self.auth.login("admin@example.com", generated, client_ip="2.2.2.2")

        with self.assertRaises(ValueError):
            self.auth.change_password(user["id"], "wrong", "NewStrongPass1!", current_token=tok1)
        with self.assertRaises(ValueError):
            self.auth.change_password(user["id"], generated, "short", current_token=tok1)
        with self.assertRaises(ValueError):
            self.auth.change_password(user["id"], generated, "NoDigitsHere!", current_token=tok1)
        with self.assertRaises(ValueError):
            self.auth.change_password(user["id"], generated, "NoSpecial123", current_token=tok1)

        updated = self.auth.change_password(user["id"], generated, "NewStrongPass1!", current_token=tok1)
        self.assertFalse(updated["must_change_password"])
        self.assertIsNotNone(self.auth.authenticate(tok1))
        self.assertIsNone(self.auth.authenticate(tok2))

        with self.assertRaises(ValueError):
            self.auth.login("admin@example.com", generated, client_ip="1.1.1.1")
        tok3, _ = self.auth.login("admin@example.com", "NewStrongPass1!", client_ip="1.1.1.1")
        self.assertIsNotNone(self.auth.authenticate(tok3))

    def test_rate_limiting_after_repeated_failures(self) -> None:
        self.auth.ensure_default_user("admin@example.com", "StartPass123!")
        for _ in range(3):
            with self.assertRaises(ValueError):
                self.auth.login("admin@example.com", "wrong", client_ip="9.9.9.9")
        with self.assertRaises(PermissionError):
            self.auth.login("admin@example.com", "StartPass123!", client_ip="9.9.9.9")
        # Different client IP is unaffected
        tok, _ = self.auth.login("admin@example.com", "StartPass123!", client_ip="8.8.8.8")
        self.assertTrue(tok)


if __name__ == "__main__":
    unittest.main()
