"""Single-administrator session cookies.

The password hash and the session secret come from the server environment.
They are not read from ``ADMIN_TRACE_TOKEN`` and they are not sent to the
browser except as an HttpOnly session cookie. The CSRF token is a separate
value returned in JSON so the studio can keep it in memory.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from dataclasses import dataclass

ADMIN_COOKIE = "admin_session"
_DEFAULT_TTL = 8 * 60 * 60
_MIN_SECRET = 32
_MAX_SCRYPT_N = 2**15


class AuthNotConfigured(Exception):
    """Password hash or session secret is missing or too weak."""


class LoginLocked(Exception):
    """Too many failed attempts from this client."""


@dataclass
class Session:
    subject: str
    csrf: str
    expires_at: int
    token_id: str


@dataclass
class IssuedSession:
    token: str
    csrf: str
    expires_at: int


class LoginLimiter:
    """Failure counts live in this process.

    A restart clears them, and a second process does not see them. Logout
    revocation is also process-local: a restarted process will accept a
    cookie until its own expiry time.
    """

    def __init__(self, *, max_failures: int = 5, lock_seconds: int = 15 * 60) -> None:
        self.max_failures = max_failures
        self.lock_seconds = lock_seconds
        self.attempts: dict[str, tuple[int, float]] = {}

    def reset(self) -> None:
        self.attempts.clear()

    def check(self, host: str) -> None:
        failures, locked_until = self.attempts.get(host, (0, 0.0))
        if locked_until and time.monotonic() < locked_until:
            raise LoginLocked
        if locked_until and time.monotonic() >= locked_until:
            self.attempts.pop(host, None)

    def record_failure(self, host: str) -> None:
        now = time.monotonic()
        failures, locked_until = self.attempts.get(host, (0, 0.0))
        if locked_until and now >= locked_until:
            failures = 0
            locked_until = 0.0
        failures += 1
        if failures >= self.max_failures:
            locked_until = now + self.lock_seconds
        self.attempts[host] = (failures, locked_until)

    def record_success(self, host: str) -> None:
        self.attempts.pop(host, None)


login_limiter = LoginLimiter()
_revoked: set[str] = set()


def reset_auth_state() -> None:
    login_limiter.reset()
    _revoked.clear()


def hash_password(password: str, *, n: int = 2**14) -> str:
    """Return a scrypt hash. The default cost is for operator setup, not requests."""
    if n < 2 or n > _MAX_SCRYPT_N or (n & (n - 1)) != 0:
        raise ValueError("invalid_scrypt_cost")
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=n, r=8, p=1, dklen=32)
    return f"scrypt${n}$8$1${salt.hex()}${digest.hex()}"


def verify_password(password: str, encoded: str) -> bool:
    try:
        scheme, n_text, r_text, p_text, salt_hex, digest_hex = encoded.split("$")
        if scheme != "scrypt":
            return False
        n = int(n_text)
        if n < 2 or n > _MAX_SCRYPT_N or (n & (n - 1)) != 0:
            return False
        digest = hashlib.scrypt(
            password.encode("utf-8"),
            salt=bytes.fromhex(salt_hex),
            n=n,
            r=int(r_text),
            p=int(p_text),
            dklen=32,
        )
        return hmac.compare_digest(digest, bytes.fromhex(digest_hex))
    except (ValueError, TypeError):
        return False


def _secret() -> bytes:
    value = os.environ.get("ADMIN_SESSION_SECRET") or ""
    if len(value) < _MIN_SECRET:
        raise AuthNotConfigured
    return value.encode("utf-8")


def _password_hash() -> str:
    value = os.environ.get("ADMIN_PASSWORD_HASH") or ""
    if not value.startswith("scrypt$"):
        raise AuthNotConfigured
    return value


def auth_configured() -> bool:
    try:
        _secret()
        _password_hash()
    except AuthNotConfigured:
        return False
    return True


def credentials_match(username: str, password: str) -> bool:
    encoded = _password_hash()
    expected = os.environ.get("ADMIN_USERNAME") or "admin"
    password_ok = verify_password(password, encoded)
    user_ok = hmac.compare_digest(username.encode("utf-8"), expected.encode("utf-8"))
    return bool(password_ok and user_ok)


def session_ttl() -> int:
    raw = os.environ.get("ADMIN_SESSION_TTL_SECONDS") or str(_DEFAULT_TTL)
    try:
        ttl = int(raw)
    except ValueError:
        return _DEFAULT_TTL
    if ttl < 60:
        return 60
    if ttl > 24 * 60 * 60:
        return 24 * 60 * 60
    return ttl


def issue_session(*, ttl_seconds: int | None = None, now: int | None = None) -> IssuedSession:
    secret = _secret()
    issued_at = int(time.time() if now is None else now)
    ttl = session_ttl() if ttl_seconds is None else ttl_seconds
    csrf = secrets.token_urlsafe(32)
    token_id = secrets.token_hex(16)
    payload = {
        "sub": os.environ.get("ADMIN_USERNAME") or "admin",
        "iat": issued_at,
        "exp": issued_at + ttl,
        "csrf": csrf,
        "jti": token_id,
    }
    return IssuedSession(
        token=_sign(payload, secret),
        csrf=csrf,
        expires_at=payload["exp"],
    )


def read_token(token: str, *, now: int | None = None) -> Session | None:
    try:
        secret = _secret()
    except AuthNotConfigured:
        return None
    payload = _unsign(token, secret)
    if payload is None:
        return None
    expires_at = int(payload.get("exp") or 0)
    current = int(time.time() if now is None else now)
    if expires_at <= current:
        return None
    token_id = str(payload.get("jti") or "")
    if not token_id or token_id in _revoked:
        return None
    csrf = str(payload.get("csrf") or "")
    subject = str(payload.get("sub") or "")
    if not csrf or not subject:
        return None
    return Session(subject=subject, csrf=csrf, expires_at=expires_at, token_id=token_id)


def revoke_token(token: str) -> None:
    session = read_token(token)
    if session is not None:
        _revoked.add(session.token_id)


def csrf_matches(session: Session, header: str | None) -> bool:
    if not header:
        return False
    return hmac.compare_digest(session.csrf, header)


def cookie_secure(scheme: str) -> bool:
    configured = os.environ.get("ADMIN_COOKIE_SECURE")
    if configured is not None:
        return configured.lower() in {"1", "true", "yes"}
    return scheme == "https"


def cookie_samesite() -> str:
    value = (os.environ.get("ADMIN_COOKIE_SAMESITE") or "lax").lower()
    if value not in {"lax", "strict", "none"}:
        return "lax"
    if value == "none" and not cookie_secure("https"):
        return "lax"
    return value


def _sign(payload: dict, secret: bytes) -> str:
    body = _b64(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    signature = _b64(hmac.new(secret, body.encode("ascii"), hashlib.sha256).digest())
    return f"{body}.{signature}"


def _unsign(token: str, secret: bytes) -> dict | None:
    body, separator, signature = token.partition(".")
    if not separator or not body or not signature:
        return None
    expected = _b64(hmac.new(secret, body.encode("ascii"), hashlib.sha256).digest())
    if not hmac.compare_digest(expected, signature):
        return None
    try:
        return json.loads(_b64decode(body))
    except (ValueError, json.JSONDecodeError):
        return None


def _b64(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).decode("ascii").rstrip("=")


def _b64decode(value: str) -> bytes:
    padding = "=" * (-len(value) % 4)
    return base64.urlsafe_b64decode(value + padding)
