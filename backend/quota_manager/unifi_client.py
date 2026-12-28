"""UniFi Network local Integration API client."""

from __future__ import annotations

import json
import ssl
import urllib.request
from typing import Any

from .security import SecretStr


class UniFiClient:
    def __init__(self, host: str, port: int, site: str, api_key: str | SecretStr, verify_ssl: bool) -> None:
        self.host = host
        self.port = port
        self.site = site
        self._api_key = SecretStr(api_key)
        self.verify_ssl = verify_ssl
        self.ssl_ctx = None if verify_ssl else ssl._create_unverified_context()

    @property
    def api_key(self) -> SecretStr:
        return self._api_key

    @api_key.setter
    def api_key(self, value: str | SecretStr) -> None:
        self._api_key = SecretStr(value)

    def _base_url(self) -> str:
        return f"https://{self.host}:{self.port}"

    def _request(self, method: str, path: str, body: dict[str, Any] | None = None) -> Any:
        if not self._api_key:
            raise RuntimeError("UNIFI_API_KEY ist nicht gesetzt.")
        data = json.dumps(body).encode("utf-8") if body is not None else None
        headers = {
            "X-API-KEY": self._api_key.reveal(),
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        req = urllib.request.Request(
            f"{self._base_url()}{path}",
            data=data,
            headers=headers,
            method=method,
        )
        with urllib.request.urlopen(req, context=self.ssl_ctx, timeout=10) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return json.loads(raw) if raw else {}

    def list_clients(self) -> list[dict[str, Any]]:
        ap_map: dict[str, str] = {}
        try:
            dev_res = self._request("GET", f"/proxy/network/api/s/{self.site}/stat/device")
            for d in dev_res.get("data", []) if isinstance(dev_res, dict) else []:
                d_mac = (d.get("mac") or "").lower()
                if d_mac:
                    ap_map[d_mac] = d.get("name") or d.get("model") or d_mac
        except Exception:
            pass

        # Enrich names with UniFi v2 fingerprint display_name / model_name
        v2_map: dict[str, dict[str, Any]] = {}
        try:
            v2_res = self._request("GET", f"/proxy/network/v2/api/site/{self.site}/clients/active")
            if isinstance(v2_res, list):
                for item in v2_res:
                    mac = (item.get("mac") or "").lower()
                    if mac:
                        v2_map[mac] = item
        except Exception:
            pass

        sta_res = self._request("GET", f"/proxy/network/api/s/{self.site}/stat/sta")
        sta = sta_res.get("data", []) if isinstance(sta_res, dict) else []
        by_mac: dict[str, dict[str, Any]] = {}
        for c in sta:
            mac = (c.get("mac") or "").lower()
            if not mac:
                continue
            ap_mac = (c.get("ap_mac") or "").lower()
            v2 = v2_map.get(mac, {})
            display = (
                c.get("name")
                or v2.get("display_name")
                or c.get("hostname")
                or v2.get("model_name")
                or mac
            )
            by_mac[mac] = {
                "mac": mac,
                "name": c.get("name") or "",
                "hostname": c.get("hostname") or "",
                "model_name": v2.get("model_name") or "",
                "display_name": display,
                "ip": c.get("ip") or "",
                "essid": c.get("essid") or ("LAN" if c.get("is_wired") else ""),
                "ap_name": ap_map.get(ap_mac, "") or v2.get("last_uplink_name") or "",
                "is_wired": bool(c.get("is_wired")),
                "online": True,
                "blocked": bool(c.get("blocked")),
                "rx_bytes": int(c.get("rx_bytes") or 0),
                "tx_bytes": int(c.get("tx_bytes") or 0),
                "uptime": int(c.get("uptime") or 0),
            }

        # Include offline/known UniFi clients for autocomplete
        try:
            users_res = self._request("GET", f"/proxy/network/api/s/{self.site}/rest/user")
            users = users_res.get("data", []) if isinstance(users_res, dict) else []
            for u in users:
                mac = (u.get("mac") or "").lower()
                if not mac or mac in by_mac:
                    continue
                by_mac[mac] = {
                    "mac": mac,
                    "name": u.get("name") or "",
                    "hostname": u.get("hostname") or "",
                    "model_name": "",
                    "display_name": u.get("name") or u.get("hostname") or mac,
                    "ip": u.get("last_ip") or u.get("fixed_ip") or "",
                    "essid": "LAN" if u.get("is_wired") else "",
                    "ap_name": "",
                    "is_wired": bool(u.get("is_wired")),
                    "online": False,
                    "blocked": bool(u.get("blocked")),
                    "rx_bytes": 0,
                    "tx_bytes": 0,
                    "uptime": 0,
                }
        except Exception:
            pass

        clients = list(by_mac.values())
        clients.sort(key=lambda x: (0 if x["online"] else 1, x["display_name"].lower()))
        return clients

    def set_client_blocked(self, mac: str, blocked: bool) -> Any:
        cmd = "block-sta" if blocked else "unblock-sta"
        return self._request(
            "POST",
            f"/proxy/network/api/s/{self.site}/cmd/stamgr",
            {"cmd": cmd, "mac": mac.lower()},
        )
