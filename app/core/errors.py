from __future__ import annotations


class AppError(Exception):
    """Base error with a stable machine-readable code and an HTTP status."""

    code = "internal_error"
    status_code = 500

    def __init__(self, message: str, *, details: dict | None = None):
        super().__init__(message)
        self.message = message
        self.details = details or {}

    def to_dict(self) -> dict:
        return {"code": self.code, "message": self.message, "details": self.details}


class ValidationFailed(AppError):
    code = "validation_error"
    status_code = 422


class AuthenticationFailed(AppError):
    code = "authentication_failed"
    status_code = 401


class PermissionDenied(AppError):
    code = "permission_denied"
    status_code = 403


class NotFound(AppError):
    code = "not_found"
    status_code = 404


class QueryRejected(AppError):
    code = "query_rejected"
    status_code = 400


class ToolTimeout(AppError):
    code = "timeout"
    status_code = 504


class BudgetExceeded(AppError):
    code = "budget_exceeded"
    status_code = 429


class ProviderError(AppError):
    code = "provider_error"
    status_code = 502
