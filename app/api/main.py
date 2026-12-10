from __future__ import annotations

import logging
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.routes import router
from app.core import store
from app.core.config import get_settings
from app.core.errors import AppError
from app.core.logging import configure_logging, log, new_id, request_id_var
from app.providers.base import get_providers

import utils.transport
import utils.session
logger = logging.getLogger("api")


@asynccontextmanager
async def lifespan(_: FastAPI):
    configure_logging()
    with store.connect():
        pass
    log(logger, logging.INFO, "startup", mode=get_settings().execution_mode, llm_mode=get_settings().llm_mode)
    yield


app = FastAPI(
    title="Agentic AI Data Analyst API",
    version="0.1.0",
    description="LangGraph + Claude + MCP over governed datasets. All data access is policy-enforced.",
    lifespan=lifespan,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().cors_origins,
    allow_methods=["GET", "POST", "PUT"],
    allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
    expose_headers=["X-Request-ID"],
)


@app.middleware("http")
async def correlation(request: Request, call_next):
    rid = request.headers.get("X-Request-ID") or new_id("req")
    request_id_var.set(rid[:64])
    started = time.perf_counter()
    response = await call_next(request)
    response.headers["X-Request-ID"] = request_id_var.get()
    if request.url.path != "/health":
        log(
            logger,
            logging.INFO,
            "request",
            method=request.method,
            path=request.url.path,
            status=response.status_code,
            ms=int((time.perf_counter() - started) * 1000),
        )
    return response


def _error(status: int, code: str, message: str, details: dict | None = None) -> JSONResponse:
    return JSONResponse(
        status_code=status,
        content={
            "error": {"code": code, "message": message, "details": details or {}},
            "request_id": request_id_var.get(),
        },
    )


@app.exception_handler(AppError)
async def app_error(_: Request, exc: AppError) -> JSONResponse:
    if exc.code in ("permission_denied", "query_rejected"):
        log(logger, logging.WARNING, "blocked", code=exc.code, detail=exc.message)
    return _error(exc.status_code, exc.code, exc.message, exc.details)


@app.exception_handler(RequestValidationError)
async def validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
    errors = [{"loc": list(e["loc"]), "msg": e["msg"]} for e in exc.errors()]
    return _error(422, "validation_error", "Request validation failed", {"errors": errors})


@app.exception_handler(Exception)
async def unhandled(_: Request, exc: Exception) -> JSONResponse:
    log(logger, logging.ERROR, "unhandled", error=repr(exc))
    return _error(500, "internal_error", "Internal server error")


@app.get("/health", tags=["health"])
def health() -> dict:
    checks: dict[str, str] = {}
    try:
        tables = get_providers().catalog.list_tables()
        checks["catalog"] = f"ok ({len(tables)} datasets)"
    except AppError as e:
        checks["catalog"] = f"error: {e.message}"
    try:
        with store.connect() as c:
            c.execute("SELECT 1")
        checks["store"] = "ok"
    except Exception as e:  # noqa: BLE001
        checks["store"] = f"error: {type(e).__name__}"
    healthy = all(v.startswith("ok") for v in checks.values())
    return {
        "status": "ok" if healthy else "degraded",
        "mode": get_settings().execution_mode,
        "llm_mode": get_settings().llm_mode,
        "checks": checks,
    }


app.include_router(router)
