"""Zero-dependency password hashing and session authentication service."""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import threading
import time
from datetime import datetime, timedelta
from typing import Any

from .config import SESSION_TTL_SECONDS
from .database import Database
from .security import SecretStr
from .time_utils import now_iso, now_local

MIN_PASSWORD_LENGTH = 8
DEFAULT_PBKDF2_ITERATIONS = 600_000
MAX_USER_AGENT_LENGTH = 256
_EMAIL_RE = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _reveal_secret(value: str | SecretStr | None) -> str:
    if isinstance(value, SecretStr):
        return value.reveal()
    return value or ""


class PasswordHasher:
    """Zero-dependency password hasher using PBKDF2-SHA256 by default (low RAM), with scrypt verification support."""

    def __init__(
        self,
        algorithm: str | None = None,
        iterations: int = DEFAULT_PBKDF2_ITERATIONS,
        n: int | None = None,
        r: int = 8,
        p: int = 1,
        dklen: int = 32,
    ) -> None:
        if algorithm is None:
            self.algorithm = "scrypt" if n is not None else "pbkdf2_sha256"
        else:
            self.algorithm = algorithm
        if self.algorithm not in ("pbkdf2_sha256", "scrypt"):
            raise ValueError(f"Unbekannter Hash-Algorithmus: {self.algorithm}")
        self.iterations = iterations
        self.n = n if n is not None else 16384
        self.r = r
        self.p = p
        self.dklen = dklen

    def hash(self, password: str | SecretStr) -> str:
        raw_pw = _reveal_secret(password).encode("utf-8")
        salt = secrets.token_bytes(16)
        if self.algorithm == "scrypt":
            derived = hashlib.scrypt(
                raw_pw,
                salt=salt,
                n=self.n,
                r=self.r,
                p=self.p,
                dklen=self.dklen,
            )
            return f"scrypt${self.n}${self.r}${self.p}${salt.hex()}${derived.hex()}"
        derived = hashlib.pbkdf2_hmac(
            "sha256",
            raw_pw,
            salt,
            self.iterations,
            dklen=self.dklen,
        )
        return f"pbkdf2_sha256${self.iterations}${salt.hex()}${derived.hex()}"

    def verify(self, password: str | SecretStr, encoded: str) -> bool:
        try:
            raw_pw = _reveal_secret(password).encode("utf-8")
            parts = encoded.split("$")
            algo = parts[0]
            if algo == "pbkdf2_sha256" and len(parts) == 4:
                iterations = int(parts[1])
                salt = bytes.fromhex(parts[2])
                expected = bytes.fromhex(parts[3])
                if iterations <= 0 or not expected:
                    return False
                derived = hashlib.pbkdf2_hmac(
                    "sha256",
                    raw_pw,
                    salt,
                    iterations,
                    dklen=len(expected),
                )
                return hmac.compare_digest(derived, expected)
            if algo == "scrypt" and len(parts) == 6:
                n, r, p = int(parts[1]), int(parts[2]), int(parts[3])
                salt = bytes.fromhex(parts[4])
                expected = bytes.fromhex(parts[5])
                if n <= 1 or r <= 0 or p <= 0 or not expected:
                    return False
                derived = hashlib.scrypt(
                    raw_pw,
                    salt=salt,
                    n=n,
                    r=r,
                    p=p,
                    dklen=len(expected),
                )
                return hmac.compare_digest(derived, expected)
            return False
        except Exception:
            return False


class AuthService:
    """Handles default account seeding, login rate limiting, sessions, and password updates."""

    def __init__(
        self,
        db: Database,
        hasher: PasswordHasher | None = None,
        session_ttl_seconds: int = SESSION_TTL_SECONDS,
        max_failed_attempts: int = 10,
        lockout_window_seconds: int = 300,
    ) -> None:
        self.db = db
        self.hasher = hasher or PasswordHasher()
        self.session_ttl_seconds = session_ttl_seconds
        self.max_failed_attempts = max_failed_attempts
        self.lockout_window_seconds = lockout_window_seconds
        self._rate_lock = threading.Lock()
        self._failed_attempts: dict[str, list[float]] = {}

    @staticmethod
    def _public_user(user: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": user["id"],
            "email": user["email"],
            "must_change_password": bool(user.get("must_change_password", False)),
        }

    def ensure_default_user(
        self,
        email: str,
        initial_password: str | SecretStr = "",
    ) -> tuple[dict[str, Any] | None, str | None]:
        if self.db.count_users() > 0:
            existing = self.db.get_user_by_email(email)
            return (self._public_user(existing), None) if existing else (None, None)

        norm_email = email.strip().lower()
        generated: str | None = None
        raw_initial = _reveal_secret(initial_password)
        if raw_initial:
            password = raw_initial
            must_change = False
        else:
            generated = secrets.token_urlsafe(9)
            password = generated
            must_change = True

        ts = now_iso()
        user = self.db.create_user(
            email=norm_email,
            password_hash=self.hasher.hash(password),
            must_change_password=must_change,
            ts=ts,
        )
        return self._public_user(user), generated

    def _check_rate_limit(self, key: str) -> None:
        now = time.monotonic()
        cutoff = now - self.lockout_window_seconds
        with self._rate_lock:
            attempts = [t for t in self._failed_attempts.get(key, []) if t > cutoff]
            if attempts:
                self._failed_attempts[key] = attempts
            else:
                self._failed_attempts.pop(key, None)
            if len(attempts) >= self.max_failed_attempts:
                raise PermissionError("Zu viele Fehlversuche. Bitte kurz warten.")

    def _record_failure(self, key: str) -> None:
        now = time.monotonic()
        cutoff = now - self.lockout_window_seconds
        with self._rate_lock:
            attempts = [t for t in self._failed_attempts.get(key, []) if t > cutoff]
            attempts.append(now)
            self._failed_attempts[key] = attempts

    def _clear_failures(self, key: str) -> None:
        with self._rate_lock:
            self._failed_attempts.pop(key, None)

    def prune_expired_sessions(self) -> int:
        return self.db.prune_expired_sessions(now_local().isoformat(timespec="seconds"))

    def login(
        self,
        email: str,
        password: str | SecretStr,
        client_ip: str = "",
        user_agent: str = "",
    ) -> tuple[str, dict[str, Any]]:
        rate_key = client_ip or "local"
        self._check_rate_limit(rate_key)

        norm_email = (email or "").strip().lower()
        raw_pw = _reveal_secret(password)
        user = self.db.get_user_by_email(norm_email) if norm_email else None
        if not user or not raw_pw or not self.hasher.verify(raw_pw, user["password_hash"]):
            self._record_failure(rate_key)
            raise ValueError("E-Mail oder Passwort ungültig.")

        self._clear_failures(rate_key)
        ref = now_local()
        self.db.prune_expired_sessions(ref.isoformat(timespec="seconds"))

        token = secrets.token_urlsafe(32)
        expires_at = (ref + timedelta(seconds=self.session_ttl_seconds)).isoformat(timespec="seconds")
        clean_ua = (user_agent or "").strip()[:MAX_USER_AGENT_LENGTH]
        self.db.create_session(
            token_hash=_hash_token(token),
            user_id=user["id"],
            created_at=ref.isoformat(timespec="seconds"),
            expires_at=expires_at,
            ip_address=(client_ip or "").strip()[:64],
            user_agent=clean_ua,
        )
        return token, self._public_user(user)

    def list_sessions(self, user_id: int, current_token: str | None = None) -> list[dict[str, Any]]:
        current_hash = _hash_token(current_token) if current_token else None
        now_str = now_local().isoformat(timespec="seconds")
        self.db.prune_expired_sessions(now_str)
        rows = self.db.list_user_sessions(user_id)
        return [
            {
                "id": r["id"],
                "created_at": r["created_at"],
                "expires_at": r["expires_at"],
                "ip_address": r["ip_address"],
                "user_agent": r["user_agent"],
                "is_current": bool(current_hash and r["token_hash"] == current_hash),
            }
            for r in rows
        ]

    def revoke_session(self, user_id: int, session_id: int) -> bool:
        return self.db.delete_user_session(user_id, session_id)

    def authenticate(self, token: str | None) -> dict[str, Any] | None:
        if not token:
            return None
        token_hash = _hash_token(token)
        record = self.db.get_session_with_user(token_hash)
        if not record:
            return None
        try:
            expires_at = datetime.fromisoformat(record["expires_at"])
        except ValueError:
            self.db.delete_session(token_hash)
            return None
        ref = now_local()
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=ref.tzinfo)
        if expires_at <= ref:
            self.db.delete_session(token_hash)
            return None
        return self._public_user(record["user"])

    def logout(self, token: str | None) -> None:
        if not token:
            return
        self.db.delete_session(_hash_token(token))

    def change_email(
        self,
        user_id: int,
        current_password: str | SecretStr,
        new_email: str,
    ) -> dict[str, Any]:
        user = self.db.get_user_by_id(user_id)
        if not user:
            raise KeyError("Benutzer nicht gefunden.")
        raw_current = _reveal_secret(current_password)
        if not raw_current or not self.hasher.verify(raw_current, user["password_hash"]):
            raise ValueError("Aktuelles Passwort ist falsch.")

        norm_email = (new_email or "").strip().lower()
        if not norm_email or len(norm_email) > 254 or not _EMAIL_RE.match(norm_email):
            raise ValueError("Bitte eine gültige E-Mail-Adresse eingeben.")
        if norm_email == user["email"].lower():
            raise ValueError("Die neue E-Mail-Adresse entspricht der aktuellen.")

        existing = self.db.get_user_by_email(norm_email)
        if existing and existing["id"] != user_id:
            raise ValueError("Diese E-Mail-Adresse wird bereits verwendet.")

        self.db.update_user_email(user_id=user_id, email=norm_email, ts=now_iso())
        updated = self.db.get_user_by_id(user_id)
        assert updated is not None
        return self._public_user(updated)

    def change_password(
        self,
        user_id: int,
        current_password: str | SecretStr,
        new_password: str | SecretStr,
        current_token: str | None = None,
    ) -> dict[str, Any]:
        user = self.db.get_user_by_id(user_id)
        if not user:
            raise KeyError("Benutzer nicht gefunden.")
        raw_current = _reveal_secret(current_password)
        raw_new = _reveal_secret(new_password)
        if not raw_current or not self.hasher.verify(raw_current, user["password_hash"]):
            raise ValueError("Aktuelles Passwort ist falsch.")
        if not raw_new or len(raw_new) < MIN_PASSWORD_LENGTH:
            raise ValueError(f"Neues Passwort muss mindestens {MIN_PASSWORD_LENGTH} Zeichen lang sein.")
        if not re.search(r"\d", raw_new):
            raise ValueError("Neues Passwort muss mindestens eine Zahl enthalten.")
        if not re.search(r"[^A-Za-z0-9\s]", raw_new):
            raise ValueError("Neues Passwort muss mindestens ein Sonderzeichen enthalten.")

        ts = now_iso()
        self.db.update_user_password(
            user_id=user_id,
            password_hash=self.hasher.hash(raw_new),
            must_change_password=False,
            ts=ts,
        )
        keep_hash = _hash_token(current_token) if current_token else None
        self.db.delete_other_sessions(user_id, keep_hash)
        updated = self.db.get_user_by_id(user_id)
        assert updated is not None
        return self._public_user(updated)
