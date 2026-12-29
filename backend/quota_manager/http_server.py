"""HTTP request handler with cookie-based auth and static asset serving."""

from __future__ import annotations

import ipaddress
import json
import mimetypes
import time
import urllib.parse
from email.utils import formatdate
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from .auth import AuthService
from .config import DEFAULT_STATS_DAYS, DEFAULT_TRUSTED_PROXIES, SESSION_COOKIE_NAME
from .manager import QuotaManager


MAX_REQUEST_BODY_BYTES = 1024 * 1024


def _compile_trusted_proxies(
    trusted_proxies: tuple[str, ...] | list[str],
) -> tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...]:
    networks: list[ipaddress.IPv4Network | ipaddress.IPv6Network] = []
    for entry in trusted_proxies:
        cleaned = (entry or "").strip()
        if not cleaned:
            continue
        try:
            networks.append(ipaddress.ip_network(cleaned, strict=False))
        except ValueError:
            continue
    return tuple(networks)


class QuotaRequestHandler(BaseHTTPRequestHandler):
    manager: QuotaManager
    auth: AuthService
    static_dir: Path
    trusted_proxy_networks: tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...] = _compile_trusted_proxies(
        DEFAULT_TRUSTED_PROXIES
    )

    def log_message(self, format: str, *args: Any) -> None:
        pass

    def _send_security_headers(self) -> None:
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "same-origin")
        self.send_header("Content-Security-Policy", "frame-ancestors 'self'")

    def _send_json(self, status: int, data: Any, extra_headers: list[tuple[str, str]] | None = None) -> None:
        raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self._send_security_headers()
        for k, v in extra_headers or []:
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(raw)

    def _read_json(self) -> dict[str, Any]:
        raw_length = self.headers.get("Content-Length", "0").strip()
        try:
            length = int(raw_length or "0")
        except ValueError as exc:
            raise ValueError("Ungültige Content-Length.") from exc
        if length <= 0:
            return {}
        if length > MAX_REQUEST_BODY_BYTES:
            raise ValueError("Anfrage-Body zu groß.")
        raw = self.rfile.read(length).decode("utf-8")
        if not raw.strip():
            return {}
        parsed = json.loads(raw)
        if not isinstance(parsed, dict):
            raise ValueError("JSON-Objekt erwartet.")
        return parsed

    def _get_session_token(self) -> str | None:
        cookie_hdrs = self.headers.get_all("Cookie") or []
        for cookie_hdr in cookie_hdrs:
            for part in cookie_hdr.split(";"):
                name, sep, value = part.strip().partition("=")
                if not sep:
                    continue
                if name.strip() == SESSION_COOKIE_NAME:
                    cleaned = value.strip()
                    if len(cleaned) >= 2 and cleaned[0] == '"' and cleaned[-1] == '"':
                        cleaned = cleaned[1:-1]
                    return cleaned or None
        return None

    def _build_session_cookie(self, token: str, max_age: int) -> str:
        expires = (
            formatdate(time.time() + max_age, usegmt=True)
            if max_age > 0
            else "Thu, 01 Jan 1970 00:00:00 GMT"
        )
        parts = [
            f"{SESSION_COOKIE_NAME}={token}",
            "Path=/",
            "HttpOnly",
            "SameSite=Lax",
            f"Max-Age={max_age}",
            f"Expires={expires}",
        ]
        if self._is_trusted_proxy():
            proto = (self.headers.get("X-Forwarded-Proto") or "").split(",")[0].strip().lower()
            if proto == "https":
                parts.append("Secure")
        return "; ".join(parts)

    def _is_trusted_proxy(self) -> bool:
        if not self.client_address:
            return False
        raw_ip = str(self.client_address[0]).strip()
        try:
            addr = ipaddress.ip_address(raw_ip)
        except ValueError:
            return False
        return any(addr in net for net in self.trusted_proxy_networks)

    def _require_user(self) -> dict[str, Any] | None:
        user = self.auth.authenticate(self._get_session_token())
        if not user:
            self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "Nicht angemeldet."})
            return None
        return user

    def _client_ip(self) -> str:
        peer_ip = self.client_address[0] if self.client_address else "local"
        if self._is_trusted_proxy():
            forwarded = (self.headers.get("X-Forwarded-For") or "").split(",")[0].strip()
            if forwarded:
                return forwarded
        return peer_ip

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        if path == "/up":
            self._send_json(HTTPStatus.OK, {"status": "ok"})
            return

        if path == "/api/auth/me":
            user = self.auth.authenticate(self._get_session_token())
            if user:
                self._send_json(HTTPStatus.OK, {"authenticated": True, "user": user})
            else:
                self._send_json(HTTPStatus.OK, {"authenticated": False})
            return

        if path.startswith("/api/"):
            user = self._require_user()
            if not user:
                return
            if path == "/api/auth/sessions":
                sessions = self.auth.list_sessions(user["id"], current_token=self._get_session_token())
                self._send_json(HTTPStatus.OK, {"sessions": sessions})
                return
            if path == "/api/state":
                self._send_json(HTTPStatus.OK, self.manager.get_state())
                return
            if path == "/api/clients":
                self._send_json(HTTPStatus.OK, {"clients": self.manager.get_clients()})
                return
            parts = path.split("/")
            if len(parts) == 5 and parts[1] == "api" and parts[2] == "rules" and parts[4] == "stats":
                rule_id = urllib.parse.unquote(parts[3])
                qs = urllib.parse.parse_qs(parsed.query)
                try:
                    days = int((qs.get("days") or [str(DEFAULT_STATS_DAYS)])[0])
                except ValueError:
                    days = DEFAULT_STATS_DAYS
                try:
                    self._send_json(HTTPStatus.OK, self.manager.get_rule_daily_stats(rule_id, days=days))
                except KeyError as exc:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": str(exc)})
                return
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Endpoint nicht gefunden"})
            return

        self._serve_static(path)

    def do_POST(self) -> None:
        path = urllib.parse.urlparse(self.path).path
        try:
            body = self._read_json()

            if path == "/api/auth/login":
                try:
                    token, user = self.auth.login(
                        email=str(body.get("email") or ""),
                        password=str(body.get("password") or ""),
                        client_ip=self._client_ip(),
                        user_agent=self.headers.get("User-Agent") or "",
                    )
                except PermissionError as exc:
                    self._send_json(HTTPStatus.TOO_MANY_REQUESTS, {"error": str(exc)})
                    return
                except ValueError as exc:
                    self._send_json(HTTPStatus.UNAUTHORIZED, {"error": str(exc)})
                    return
                cookie_val = self._build_session_cookie(token, self.auth.session_ttl_seconds)
                self._send_json(
                    HTTPStatus.OK,
                    {"authenticated": True, "user": user},
                    extra_headers=[("Set-Cookie", cookie_val)],
                )
                return

            if path == "/api/auth/logout":
                self.auth.logout(self._get_session_token())
                cookie_val = self._build_session_cookie("", 0)
                self._send_json(
                    HTTPStatus.OK,
                    {"authenticated": False},
                    extra_headers=[("Set-Cookie", cookie_val)],
                )
                return

            user = self._require_user()
            if not user:
                return

            if path == "/api/auth/email":
                updated = self.auth.change_email(
                    user_id=user["id"],
                    current_password=str(body.get("current_password") or ""),
                    new_email=str(body.get("new_email") or ""),
                )
                self._send_json(HTTPStatus.OK, {"ok": True, "user": updated})
                return

            if path == "/api/auth/password":
                updated = self.auth.change_password(
                    user_id=user["id"],
                    current_password=str(body.get("current_password") or ""),
                    new_password=str(body.get("new_password") or ""),
                    current_token=self._get_session_token(),
                )
                self._send_json(HTTPStatus.OK, {"ok": True, "user": updated})
                return

            if path == "/api/poll":
                self._send_json(HTTPStatus.OK, self.manager.trigger_poll())
                return
            if path == "/api/settings":
                self._send_json(HTTPStatus.OK, self.manager.update_settings(body))
                return
            if path == "/api/rules":
                self._send_json(HTTPStatus.CREATED, self.manager.create_rule(body))
                return

            parts = path.split("/")
            if len(parts) == 5 and parts[1] == "api" and parts[2] == "rules":
                rule_id, action = urllib.parse.unquote(parts[3]), parts[4]
                if action == "bonus":
                    self._send_json(HTTPStatus.OK, self.manager.add_bonus(rule_id, body))
                    return
                if action == "reset":
                    self._send_json(HTTPStatus.OK, self.manager.reset_rule(rule_id))
                    return
                if action == "devices":
                    self._send_json(HTTPStatus.OK, self.manager.add_device(rule_id, body))
                    return
                if action == "remove-device":
                    self._send_json(HTTPStatus.OK, self.manager.remove_device(rule_id, body))
                    return
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Endpoint nicht gefunden"})
        except KeyError as exc:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": str(exc)})
        except Exception as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})

    def do_PUT(self) -> None:
        path = urllib.parse.urlparse(self.path).path
        if not self._require_user():
            return
        try:
            body = self._read_json()
            parts = path.split("/")
            if len(parts) == 4 and parts[1] == "api" and parts[2] == "rules" and parts[3]:
                rule_id = urllib.parse.unquote(parts[3])
                self._send_json(HTTPStatus.OK, self.manager.update_rule(rule_id, body))
                return
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Endpoint nicht gefunden"})
        except KeyError as exc:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": str(exc)})
        except Exception as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})

    def do_DELETE(self) -> None:
        path = urllib.parse.urlparse(self.path).path
        user = self._require_user()
        if not user:
            return
        try:
            parts = path.split("/")
            if len(parts) == 5 and parts[1] == "api" and parts[2] == "auth" and parts[3] == "sessions" and parts[4]:
                try:
                    session_id = int(parts[4])
                except ValueError:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Ungültige Session-ID."})
                    return
                if not self.auth.revoke_session(user["id"], session_id):
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "Session nicht gefunden."})
                    return
                self._send_json(HTTPStatus.OK, {"ok": True})
                return
            if len(parts) == 4 and parts[1] == "api" and parts[2] == "rules" and parts[3]:
                rule_id = urllib.parse.unquote(parts[3])
                self._send_json(HTTPStatus.OK, self.manager.delete_rule(rule_id))
                return
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Endpoint nicht gefunden"})
        except KeyError as exc:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": str(exc)})
        except Exception as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})

    def _serve_static(self, req_path: str) -> None:
        if not self.static_dir.exists():
            self._send_json(
                HTTPStatus.SERVICE_UNAVAILABLE,
                {"error": "Frontend noch nicht gebaut (frontend/dist fehlt)."},
            )
            return
        clean = req_path.lstrip("/")
        if clean == "" or clean == "index.html":
            target = self.static_dir / "index.html"
        else:
            candidate = (self.static_dir / clean).resolve()
            if candidate.is_relative_to(self.static_dir.resolve()) and candidate.is_file():
                target = candidate
            else:
                target = self.static_dir / "index.html"

        ctype, _ = mimetypes.guess_type(str(target))
        content = target.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", ctype or "application/octet-stream")
        self.send_header("Content-Length", str(len(content)))
        self._send_security_headers()
        self.end_headers()
        self.wfile.write(content)


def create_server(
    host: str,
    port: int,
    manager: QuotaManager,
    auth: AuthService,
    static_dir: Path,
    trusted_proxies: tuple[str, ...] | list[str] = DEFAULT_TRUSTED_PROXIES,
) -> ThreadingHTTPServer:
    handler_cls = type(
        "BoundQuotaRequestHandler",
        (QuotaRequestHandler,),
        {
            "manager": manager,
            "auth": auth,
            "static_dir": Path(static_dir),
            "trusted_proxy_networks": _compile_trusted_proxies(trusted_proxies),
        },
    )
    return ThreadingHTTPServer((host, port), handler_cls)
