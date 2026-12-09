from __future__ import annotations

from fastapi import Depends, Header

from app.core.errors import AuthenticationFailed, PermissionDenied
from app.security import policies
from app.security.auth import verify_token
from app.security.policies import Principal


def current_principal(authorization: str | None = Header(default=None)) -> Principal:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise AuthenticationFailed("Missing bearer token")
    return verify_token(authorization.split(" ", 1)[1].strip())


def require_admin(principal: Principal = Depends(current_principal)) -> Principal:
    if principal.role != "admin":
        raise PermissionDenied("Admin role required")
    return principal


def require(capability: str):
    def check(principal: Principal = Depends(current_principal)) -> Principal:
        if not getattr(policies.policy(principal.role), capability):
            raise PermissionDenied(f"Role '{principal.role}' lacks capability '{capability}'")
        return principal

    return check
