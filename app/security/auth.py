"""Minimal demo authentication: three users (one per role) with passwords from the environment
and HMAC-signed, expiring bearer tokens. Replace with OIDC/Cognito in production."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time

from app.core.config import get_settings
from app.core.errors import AuthenticationFailed
from app.security.policies import Principal


def _users() -> dict[str, tuple[str, str]]:
    s = get_settings()
    return {
        "alice.admin": ("admin", s.demo_admin_password.get_secret_value()),
        "ana.analyst": ("analyst", s.demo_analyst_password.get_secret_value()),
        "victor.viewer": ("viewer", s.demo_viewer_password.get_secret_value()),
    }


def demo_users() -> list[dict]:
    return [{"user_id": u, "role": r} for u, (r, _) in _users().items()]


def _sign(payload: bytes) -> str:
    key = get_settings().auth_secret.get_secret_value().encode()
    return base64.urlsafe_b64encode(hmac.new(key, payload, hashlib.sha256).digest()).decode().rstrip("=")


def issue_token(principal: Principal) -> str:
    body = {
        "sub": principal.user_id,
        "role": principal.role,
        "exp": int(time.time()) + get_settings().token_ttl_seconds,
    }
    payload = base64.urlsafe_b64encode(json.dumps(body).encode()).decode().rstrip("=")
    return f"{payload}.{_sign(payload.encode())}"


def login(username: str, password: str) -> tuple[Principal, str]:
    user = _users().get(username)
    if not user or not hmac.compare_digest(user[1], password):
        raise AuthenticationFailed("Invalid username or password")
    principal = Principal(user_id=username, role=user[0])  # type: ignore[arg-type]
    return principal, issue_token(principal)


def verify_token(token: str) -> Principal:
    try:
        payload, sig = token.split(".", 1)
        if not hmac.compare_digest(sig, _sign(payload.encode())):
            raise ValueError("bad signature")
        body = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        if body["exp"] < time.time():
            raise ValueError("expired")
        if body["sub"] not in _users() or _users()[body["sub"]][0] != body["role"]:
            raise ValueError("unknown user")
        return Principal(user_id=body["sub"], role=body["role"])
    except Exception as e:
        raise AuthenticationFailed("Invalid or expired token") from e
