"""Isolated tests for quota_manager.unifi_client."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path
from unittest import mock

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from quota_manager.unifi_client import UniFiClient  # noqa: E402


class FakeResponse:
    def __init__(self, payload):
        self._raw = json.dumps(payload).encode("utf-8")

    def read(self):
        return self._raw

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class UniFiClientTests(unittest.TestCase):
    def test_missing_api_key_raises(self) -> None:
        client = UniFiClient("192.168.1.1", 443, "default", "", False)
        with self.assertRaises(RuntimeError):
            client.list_clients()

    def test_list_clients_merges_endpoints_and_sorts_online_first(self) -> None:
        client = UniFiClient("192.168.1.1", 443, "default", "secret-key", False)

        def fake_urlopen(req, context=None, timeout=10):
            url = req.full_url
            if url.endswith("/stat/device"):
                return FakeResponse({"data": [{"mac": "11:22:33:44:55:66", "name": "U6 Pro EG"}]})
            if url.endswith("/clients/active"):
                return FakeResponse([{"mac": "aa:bb:cc:00:00:01", "display_name": "Apple iPhone 11", "model_name": "iPhone 11"}])
            if url.endswith("/stat/sta"):
                return FakeResponse({
                    "data": [{
                        "mac": "AA:BB:CC:00:00:01",
                        "ap_mac": "11:22:33:44:55:66",
                        "ip": "192.168.1.50",
                        "essid": "SOHU_kids",
                        "rx_bytes": 1000,
                        "tx_bytes": 2000,
                        "uptime": 3600,
                    }]
                })
            if url.endswith("/rest/user"):
                return FakeResponse({
                    "data": [
                        {"mac": "aa:bb:cc:00:00:01", "name": "IgnoredDuplicate"},
                        {"mac": "bb:bb:bb:00:00:02", "name": "AlphaOffline", "last_ip": "192.168.1.99"},
                    ]
                })
            raise AssertionError(f"Unexpected URL: {url}")

        with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
            clients = client.list_clients()

        self.assertEqual(len(clients), 2)
        self.assertTrue(clients[0]["online"])
        self.assertEqual(clients[0]["display_name"], "Apple iPhone 11")
        self.assertEqual(clients[0]["ap_name"], "U6 Pro EG")
        self.assertEqual(clients[0]["rx_bytes"], 1000)
        self.assertEqual(clients[0]["tx_bytes"], 2000)

        self.assertFalse(clients[1]["online"])
        self.assertEqual(clients[1]["display_name"], "AlphaOffline")
        self.assertEqual(clients[1]["ip"], "192.168.1.99")

    def test_set_client_blocked_sends_expected_command(self) -> None:
        client = UniFiClient("192.168.1.1", 443, "default", "secret-key", False)
        captured = []

        def fake_urlopen(req, context=None, timeout=10):
            captured.append((req.method, req.full_url, json.loads(req.data.decode("utf-8"))))
            return FakeResponse({"meta": {"rc": "ok"}})

        with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
            client.set_client_blocked("AA:BB:CC:00:00:01", True)
            client.set_client_blocked("AA:BB:CC:00:00:01", False)

        self.assertEqual(captured[0][2], {"cmd": "block-sta", "mac": "aa:bb:cc:00:00:01"})
        self.assertEqual(captured[1][2], {"cmd": "unblock-sta", "mac": "aa:bb:cc:00:00:01"})


if __name__ == "__main__":
    unittest.main()
