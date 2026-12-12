"""FastAPI application: middleware (request id, metrics, rate limiting, security headers), health, routers."""
from __future__ import annotations

import logging
import time
import uuid

import structlog
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, PlainTextResponse
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from sqlalchemy import text

from kelvin.api.routers import admin, ai, cases, core
from kelvin.cache import rate_limited, redis_client
from kelvin.config import get_settings
from kelvin.db import app_engine
from kelvin.observability.logging import configure_logging
from kelvin.observability.metrics import HTTP_LATENCY
from kelvin.observability.tracing import setup_tracing

configure_logging()
logging.getLogger("httpx").setLevel(logging.WARNING)
log = structlog.get_logger()

app = FastAPI(title="Kelvin API", version="1.0.0", docs_url="/api/docs", openapi_url="/api/openapi.json",
              description="Cold-chain excursion disposition platform. All customer data in this deployment is SIMULATED.")
app.add_middleware(CORSMiddleware, allow_origins=get_settings().cors_origins, allow_methods=["*"],
                   allow_headers=["Authorization", "Content-Type", "Idempotency-Key", "Accept"], allow_credentials=False)
setup_tracing(app)


@app.middleware("http")
async def request_context(request: Request, call_next):
    rid = request.headers.get("X-Request-ID") or uuid.uuid4().hex[:16]
    structlog.contextvars.bind_contextvars(request_id=rid, path=request.url.path)
    client = request.client.host if request.client else "unknown"
    if request.url.path.startswith("/api/v1") and rate_limited(f"ip:{client}", get_settings().rate_limit_per_minute):
        return JSONResponse({"detail": "rate limit exceeded"}, status_code=429, headers={"Retry-After": "60"})
    t0 = time.perf_counter()
    status = 500
    try:
        resp = await call_next(request)
        status = resp.status_code
    finally:
        route = request.scope.get("route")
        HTTP_LATENCY.labels(getattr(route, "path", "unmatched"), request.method, str(status)).observe(time.perf_counter() - t0)
        structlog.contextvars.clear_contextvars()
    resp.headers.update({"X-Request-ID": rid, "X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY",
                         "Referrer-Policy": "no-referrer", "Cache-Control": "no-store"})
    return resp


@app.get("/health/live", tags=["ops"])
def live():
    return {"status": "ok"}


@app.get("/health/ready", tags=["ops"])
def ready():
    checks = {}
    try:
        with app_engine().connect() as c:
            c.execute(text("SELECT 1"))
        checks["postgres"] = "ok"
    except Exception as e:  # noqa: BLE001
        checks["postgres"] = f"fail: {type(e).__name__}"
    try:
        redis_client().ping()
        checks["redis"] = "ok"
    except Exception as e:  # noqa: BLE001
        checks["redis"] = f"degraded: {type(e).__name__}"  # Redis is not required for correctness
    ok = checks["postgres"] == "ok"
    return JSONResponse({"status": "ready" if ok else "not_ready", "checks": checks}, status_code=200 if ok else 503)


@app.get("/metrics", include_in_schema=False)
def metrics():
    return PlainTextResponse(generate_latest(), media_type=CONTENT_TYPE_LATEST)


for r in (core.router, cases.router, ai.router, admin.router):
    app.include_router(r, prefix="/api/v1")
