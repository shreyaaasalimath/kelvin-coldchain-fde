"""Auth, dashboard, shipments, live view, ingestion webhook, server-sent events."""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import json

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from sse_starlette.sse import EventSourceResponse

from kelvin.api.auth import DEV_USERS, Principal, current_principal, issue_token, require
from kelvin.api.deps import db
from kelvin.cache import redis_client
from kelvin.config import get_settings
from kelvin.db import tenant_session
from kelvin.ml.models import predict_time_to_breach
from kelvin.models import Case, LLMCall, OutboxMessage, Reading, RejectedReading, Shipment
from kelvin.services import now
from kelvin.tenancy.manifest import get_manifest
from kelvin.workflow.assessment import ingest_rows, load_series

router = APIRouter()


class LoginIn(BaseModel):
    username: str


@router.post("/auth/dev-login", tags=["auth"])
def dev_login(body: LoginIn):
    """Local development only. Production uses the customer's OIDC IdP (see docs/guides/security-threat-model.md)."""
    if not get_settings().allow_dev_login:
        raise HTTPException(404)
    u = DEV_USERS.get(body.username)
    if not u:
        raise HTTPException(401, "unknown demo user")
    tenant, roles, name = u
    return {"access_token": issue_token(body.username, tenant, roles, name), "token_type": "bearer",
            "user": {"sub": body.username, "tenant": tenant, "roles": roles, "name": name}}


@router.get("/auth/dev-users", tags=["auth"])
def dev_users():
    if not get_settings().allow_dev_login:
        raise HTTPException(404)
    return [{"username": k, "tenant": v[0], "roles": v[1], "name": v[2]} for k, v in DEV_USERS.items()]


@router.get("/me", tags=["auth"])
def me(p: Principal = Depends(current_principal), s: Session = Depends(db)):
    m = p.manifest
    return {"sub": p.sub, "name": p.name, "tenant": p.tenant, "tenant_name": m.name, "roles": p.roles,
            "features": m.features}


@router.get("/dashboard", tags=["dashboard"])
def dashboard(p: Principal = Depends(require("case:read")), s: Session = Depends(db)):
    by_status: dict[str, int] = {r[0]: r[1] for r in s.execute(select(Case.status, func.count()).group_by(Case.status))}
    by_rec: dict[str, int] = {r[0]: r[1] for r in s.execute(select(Case.recommendation, func.count()).where(Case.recommendation.isnot(None))
                            .group_by(Case.recommendation))}
    open_statuses = ["PENDING_QA", "NEEDS_INVESTIGATION", "AWAITING_DATA"]
    value_held = s.execute(select(func.coalesce(func.sum(Case.value_at_risk_usd), 0))
                           .where(Case.status.in_(["PENDING_QA", "NEEDS_INVESTIGATION"]))).scalar()
    decided = list(s.execute(select(Case.assessed_at, Case.decided_at, Case.recommendation, Case.decision)
                             .where(Case.decided_at.isnot(None), Case.decided_by.notlike("policy:%"))))
    overrides = sum(1 for r in decided if r.recommendation != r.decision)
    lat = sorted((r.decided_at - r.assessed_at).total_seconds() / 60 for r in decided if r.assessed_at)
    dq_rejected = s.execute(select(func.count()).select_from(RejectedReading)).scalar() or 0
    readings = s.execute(select(func.count()).select_from(Reading)).scalar() or 0
    outbox: dict[str, int] = {r[0]: r[1] for r in s.execute(select(OutboxMessage.status, func.count()).group_by(OutboxMessage.status))}
    llm = s.execute(select(func.count(), func.coalesce(func.sum(LLMCall.cost_usd), 0))).one()
    auto = by_status.get("AUTO_RELEASED", 0) + (s.execute(select(func.count()).select_from(Case)
                                                           .where(Case.decided_by.like("policy:%"))).scalar() or 0)
    total = sum(by_status.values()) or 1
    return {
        "cases_by_status": by_status, "cases_by_recommendation": by_rec,
        "open_cases": sum(by_status.get(x, 0) for x in open_statuses), "value_on_hold_usd": round(float(value_held or 0), 2),
        "human_decisions": len(decided), "override_rate": round(overrides / len(decided), 3) if decided else None,
        "median_minutes_assessment_to_decision": round(lat[len(lat) // 2], 1) if lat else None,
        "auto_released": auto, "human_intervention_rate": round(1 - (by_status.get("CLOSED", 0) + auto) / total, 3),
        "data_quality": {"readings": readings, "rejected": dq_rejected,
                         "rejection_rate": round(dq_rejected / max(1, readings + dq_rejected), 5)},
        "outbox": outbox, "llm_calls": llm[0], "llm_cost_usd": round(float(llm[1]), 4),
    }


@router.get("/shipments", tags=["shipments"])
def shipments(q: str | None = None, limit: int = 50, offset: int = 0, p: Principal = Depends(require("case:read")),
              s: Session = Depends(db)):
    stmt = select(Shipment).order_by(Shipment.departed_at.desc())
    if q:
        stmt = stmt.where((Shipment.shipment_ref.ilike(f"%{q}%")) | (Shipment.batch_no.ilike(f"%{q}%")))
    rows = s.execute(stmt.limit(min(limit, 200)).offset(offset)).scalars()
    return [{"shipment_ref": r.shipment_ref, "batch_no": r.batch_no, "leg_no": r.leg_no, "origin": r.origin,
             "destination": r.destination, "carrier": r.carrier, "departed_at": r.departed_at, "arrived_at": r.arrived_at}
            for r in rows]


@router.get("/shipments/live", tags=["shipments"])
def live(p: Principal = Depends(require("case:read")), s: Session = Depends(db)):
    """In-transit shipments with ML time-to-breach forecast (tenant feature `live_forecast`)."""
    m = p.manifest
    if not m.flag("live_forecast"):
        return {"enabled": False, "shipments": []}
    out = []
    for sh in s.execute(select(Shipment).where(Shipment.arrived_at.is_(None))).scalars():
        series = load_series(s, sh.shipment_ref)
        lg = {k: v[-36:] for k, v in series.items()}
        worst = None
        for logger, pts in lg.items():
            if len(pts) < 3:
                continue
            f = predict_time_to_breach([x.temp_c for x in pts], m.ingestion.sample_interval_minutes, 8.0)
            f.update(logger_id=logger, last_c=pts[-1].temp_c, last_ts=pts[-1].ts)
            if worst is None or f["minutes"] < worst["minutes"]:
                worst = f
        out.append({"shipment_ref": sh.shipment_ref, "batch_no": sh.batch_no, "carrier": sh.carrier,
                    "destination": sh.destination, "forecast": worst,
                    "series": {k: [{"ts": x.ts, "t": x.temp_c} for x in v] for k, v in lg.items()},
                    "at_risk": bool(worst and worst["minutes"] < 60)})
    return {"enabled": True, "shipments": out}


@router.post("/ingest/readings", tags=["ingestion"])
async def ingest_webhook(request: Request, x_kelvin_tenant: str = Header(...), x_signature: str = Header(...)):
    """Push ingestion for logger vendors that support webhooks. HMAC-SHA256 over the raw body."""
    raw = await request.body()
    exp = hmac.new(get_settings().webhook_hmac_secret.encode(), raw, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(exp, x_signature):
        raise HTTPException(401, "bad signature")
    try:
        m = get_manifest(x_kelvin_tenant)
    except KeyError:
        raise HTTPException(404, "unknown tenant") from None
    rows = json.loads(raw)["readings"]
    if len(rows) > 10_000:
        raise HTTPException(413, "max 10k readings per request")
    with tenant_session(m.slug) as s:
        return ingest_rows(s, m, rows, "webhook")


@router.get("/stream", tags=["events"])
async def stream(request: Request, p: Principal = Depends(current_principal)):
    """Server-sent events of case/outbox updates for the caller's tenant only."""
    async def gen():
        ps = redis_client().pubsub()
        ps.subscribe(f"kelvin:{p.tenant}:events")
        try:
            yield {"event": "hello", "data": json.dumps({"tenant": p.tenant, "at": now().isoformat()})}
            while not await request.is_disconnected():
                msg = await asyncio.to_thread(ps.get_message, True, 1.0)
                if msg and msg["type"] == "message":
                    yield {"event": "update", "data": msg["data"]}
        finally:
            ps.close()
    return EventSourceResponse(gen(), ping=15)
