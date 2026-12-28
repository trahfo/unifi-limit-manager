"""End-to-end HTTP API and cookie-auth integration tests."""

from __future__ import annotations

import http.cookiejar
import json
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

from quota_manager.auth import AuthService, PasswordHasher  # noqa: E402
from quota_manager.config import AppConfig, MB  # noqa: E402
from quota_manager.database import Database  # noqa: E402
from quota_manager.http_server import create_server  # noqa: E402
from quota_manager.manager import QuotaManager  # noqa: E402


class FakeUniFiClient:
    def __init__(self):
        self.host = "192.168.1.1"
        self.port = 443
        self.site = "default"
        self.api_key = ""

    def list_clients(self):
        if not self.api_key:
            raise RuntimeError("UNIFI_API_KEY ist nicht gesetzt.")
        return [{
            "mac": "dd:dd:dd:dd:dd:01",
            "name": "TV",
            "hostname": "TV",
            "model_name": "TV",
            "display_name": "TV",
            "ip": "192.168.1.20",
            "essid": "Home",
            "ap_name": "AP",
            "is_wired": False,
            "online": True,
            "blocked": False,
            "rx_bytes": 5 * MB,
            "tx_bytes": 5 * MB,
            "uptime": 500,
        }]

    def set_client_blocked(self, mac: str, blocked: bool):
        return {"meta": {"rc": "ok"}}


class HttpApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.config = AppConfig(
            data_dir=Path(self.tmp.name),
            static_dir=Path(self.tmp.name) / "static",
            dry_run=True,
            poll_interval_seconds=300,
        )
        self.config.static_dir.mkdir(parents=True, exist_ok=True)
        (self.config.static_dir / "index.html").write_text("<h1>OK</h1>", encoding="utf-8")

        self.db = Database(self.config.db_file)
        self.auth = AuthService(self.db, hasher=PasswordHasher(n=1024, r=8, p=1))
        self.auth.ensure_default_user("fam@sommerhuber.name", "InitialPass123!")
        self.mgr = QuotaManager(self.db, FakeUniFiClient(), self.config)
        self.server = create_server("127.0.0.1", 0, self.mgr, self.auth, self.config.static_dir)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.mgr.stop()
        self.db.close()
        self.tmp.cleanup()

    def _req(
        self,
        method: str,
        path: str,
        body: dict | None = None,
        extra_headers: dict[str, str] | None = None,
        raw_body: bytes | None = None,
    ):
        if raw_body is not None:
            data = raw_body
        elif body is not None:
            data = json.dumps(body).encode("utf-8")
        else:
            data = None
        headers = {"Content-Type": "application/json"}
        if extra_headers:
            headers.update(extra_headers)
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}",
            data=data,
            headers=headers,
            method=method,
        )
        try:
            with self.opener.open(req, timeout=5) as resp:
                raw = resp.read().decode("utf-8")
                return resp.status, json.loads(raw), resp.headers
        except urllib.error.HTTPError as err:
            try:
                raw = err.read().decode("utf-8")
                return err.code, json.loads(raw), err.headers
            finally:
                err.close()

    def test_auth_flow_and_protected_endpoints(self) -> None:
        # Unauthenticated checks
        code, me, _ = self._req("GET", "/api/auth/me")
        self.assertEqual(code, 200)
        self.assertFalse(me["authenticated"])

        for method, path, payload in [
            ("GET", "/api/state", None),
            ("POST", "/api/poll", {}),
            ("POST", "/api/settings", {"dry_run": False}),
        ]:
            code, _, _ = self._req(method, path, payload)
            self.assertEqual(code, 401, f"{method} {path} should require auth")

        # Wrong password -> 401
        code, _, _ = self._req("POST", "/api/auth/login", {"email": "fam@sommerhuber.name", "password": "wrong"})
        self.assertEqual(code, 401)

        # Valid login sets HttpOnly, SameSite=Lax cookie
        code, data, hdrs = self._req("POST", "/api/auth/login", {"email": "fam@sommerhuber.name", "password": "InitialPass123!"})
        self.assertEqual(code, 200)
        self.assertTrue(data["authenticated"])
        set_cookie = hdrs.get("Set-Cookie", "")
        self.assertIn("HttpOnly", set_cookie)
        self.assertIn("SameSite=Lax", set_cookie)
        self.assertIn("Max-Age=10368000", set_cookie)
        self.assertIn("Expires=", set_cookie)
        self.assertNotIn("Secure", set_cookie)

        # Protected API calls work
        code, st, _ = self._req("POST", "/api/settings", {"unifi_api_key": "http-secret-5555", "dry_run": False, "poll_interval_seconds": 60})
        self.assertEqual(code, 200)
        self.assertFalse(st["settings"]["dry_run"])
        self.assertTrue(st["api_key_set"])
        self.assertNotIn("http-secret-5555", json.dumps(st))

        code, st, _ = self._req("POST", "/api/settings", {"dry_run": True})
        self.assertEqual(code, 200)
        self.assertTrue(st["settings"]["dry_run"])

        code, st, _ = self._req("POST", "/api/rules", {
            "name": "Wohnzimmer",
            "daily_limit_mb": 300,
            "reset_time": "05:00",
            "devices": [{"device_name": "TV", "mac": "dd:dd:dd:dd:dd:01"}],
        })
        self.assertEqual(code, 201)
        rule_id = next(r["id"] for r in st["rules"] if r["name"] == "Wohnzimmer")

        for days_val in (7, 14, 30):
            code, stats, _ = self._req("GET", f"/api/rules/{rule_id}/stats?days={days_val}")
            self.assertEqual(code, 200)
            self.assertEqual(stats["days"], days_val)
            self.assertEqual(len(stats["series"]), days_val)

        # Invalid days falls back to default 30
        code, stats, _ = self._req("GET", f"/api/rules/{rule_id}/stats?days=invalid")
        self.assertEqual(code, 200)
        self.assertEqual(stats["days"], 30)

        code, _, _ = self._req("PUT", f"/api/rules/{rule_id}", {"daily_limit_mb": 600})
        self.assertEqual(code, 200)
        code, _, _ = self._req("PUT", f"/api/rules/{rule_id}/extra", {"daily_limit_mb": 600})
        self.assertEqual(code, 404)
        code, _, _ = self._req("DELETE", f"/api/rules/{rule_id}/extra")
        self.assertEqual(code, 404)
        code, _, _ = self._req("DELETE", f"/api/rules/{rule_id}")
        self.assertEqual(code, 200)

        # Password change
        code, pw_res, _ = self._req("POST", "/api/auth/password", {
            "current_password": "InitialPass123!",
            "new_password": "UpdatedPass456!",
        })
        self.assertEqual(code, 200)
        self.assertTrue(pw_res["ok"])

        # Logout clears session
        code, _, _ = self._req("POST", "/api/auth/logout", {})
        self.assertEqual(code, 200)
        code, _, _ = self._req("GET", "/api/state")
        self.assertEqual(code, 401)

        # Old password fails, new password succeeds
        code, _, _ = self._req("POST", "/api/auth/login", {"email": "fam@sommerhuber.name", "password": "InitialPass123!"})
        self.assertEqual(code, 401)
        code, data, _ = self._req("POST", "/api/auth/login", {"email": "fam@sommerhuber.name", "password": "UpdatedPass456!"})
        self.assertEqual(code, 200)
        self.assertTrue(data["authenticated"])

    def test_cookie_edge_cases_forwarded_proto_and_invalid_json(self) -> None:
        # Login behind HTTPS reverse proxy sets Secure cookie
        code, _, hdrs = self._req(
            "POST",
            "/api/auth/login",
            {"email": "fam@sommerhuber.name", "password": "InitialPass123!"},
            extra_headers={"X-Forwarded-Proto": "https, http"},
        )
        self.assertEqual(code, 200)
        set_cookie = hdrs.get("Set-Cookie", "")
        self.assertIn("Secure", set_cookie)
        self.assertIn("HttpOnly", set_cookie)
        self.assertIn("SameSite=Lax", set_cookie)

        session_cookie = next(c for c in self.jar if c.name == "qm_session")
        token = session_cookie.value
        self.jar.clear()

        # Unrelated malformed/bracketed cookie before qm_session must not break session parsing
        raw_req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/api/auth/me",
            headers={"Cookie": f"bad[key]=1; malformed_flag; qm_session=\"{token}\""},
            method="GET",
        )
        with urllib.request.urlopen(raw_req, timeout=5) as resp:
            me = json.loads(resp.read().decode("utf-8"))
        self.assertTrue(me["authenticated"])

        # Empty or mismatched cookie name does not authenticate
        raw_req_bad = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/api/auth/me",
            headers={"Cookie": f"other_qm_session={token}; qm_session="},
            method="GET",
        )
        with urllib.request.urlopen(raw_req_bad, timeout=5) as resp:
            me_bad = json.loads(resp.read().decode("utf-8"))
        self.assertFalse(me_bad["authenticated"])

        # Invalid JSON and non-object JSON return 400 cleanly
        code, err_body, _ = self._req(
            "POST",
            "/api/auth/login",
            raw_body=b"{invalid-json",
        )
        self.assertEqual(code, 400)
        self.assertIn("error", err_body)

        code, err_body, _ = self._req(
            "POST",
            "/api/auth/login",
            raw_body=b'["not-an-object"]',
        )
        self.assertEqual(code, 400)
        self.assertIn("error", err_body)


if __name__ == "__main__":
    unittest.main()
