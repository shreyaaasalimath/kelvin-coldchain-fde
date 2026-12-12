"""Integrations operations, audit, evaluations, ops metrics, tenant configuration."""
from __future__ import annotations

import json

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from kelvin.api.auth import Principal, require
from kelvin.api.deps import db
from kelvin.config import REPO_ROOT, get_settings
from kelvin.integrations import outbox
from kelvin.integrations.adapters import PermanentError, TransientError
from kelvin.integrations.breaker import Breaker
from kelvin.ml.models import drift_report
from kelvin.models import AuditEvent, Case, FeatureFlagOverride, Job, OutboxMessage
from kelvin.services import audit, verify_audit_chain
from kelvin.workflow.decisions import reconcile

router = APIRouter(tags=["operations"])


@router.get("/integrations")
async def integrations(p: Principal = Depends(require("case:read")), s: Session = Depends(db)):
    m = p.manifest
    counts: dict[str, dict[str, int]] = {}
    for adapter, status, n in s.execute(select(OutboxMessage.adapter, OutboxMessage.status, func.count())
                                        .group_by(OutboxMessage.adapter, OutboxMessage.status)):
        counts.setdefault(adapter, {})[status] = n
    reach = "unknown"
    try:
        async with httpx.AsyncClient(timeout=2) as c:
            reach = "ok" if (await c.get(f"{get_settings().mock_url}/health")).status_code == 200 else "error"
    except httpx.HTTPError:
        reach = "unreachable"
    targets = []
    for target in ("erp", "quality", "notify"):
        t = getattr(m.actions, target)
        targets.append({"target": target, "adapter": t.adapter, "enabled": t.enabled, "mode": "simulated (mock_enterprise)",
                        "circuit": Breaker(f"{p.tenant}:{t.adapter}").state(), "outbox": counts.get(t.adapter, {})})
    jobs: dict[str, int] = {r[0]: r[1] for r in s.execute(select(Job.status, func.count()).group_by(Job.status))}
    return {"source": {"adapter": m.ingestion.source, "unit": m.ingestion.temperature_unit,
                       "timestamps": m.ingestion.timestamp_mode, "mode": "simulated (mock_enterprise / drop folder)"},
            "targets": targets, "mock_enterprise": reach, "jobs": jobs,
            "llm": {"allowed_providers": m.llm.allowed_providers, "redact_pii": m.llm.redact_pii,
                    "llm_circuits": {n: Breaker(f"llm:{n}").state() for n in m.llm.allowed_providers}}}


@router.get("/outbox")
def list_outbox(status: str = "dead", p: Principal = Depends(require("case:read")), s: Session = Depends(db)):
    return [{"id": o.id, "case_id": o.case_id, "adapter": o.adapter, "action": o.action, "status": o.status,
             "attempts": o.attempts, "last_error": o.last_error, "created_at": o.created_at, "payload": o.payload}
            for o in s.execute(select(OutboxMessage).where(OutboxMessage.status == status)
                               .order_by(OutboxMessage.created_at.desc()).limit(200)).scalars()]


@router.post("/outbox/{oid}/replay")
def replay(oid: str, p: Principal = Depends(require("integration:operate")), s: Session = Depends(db)):
    try:
        msg = outbox.replay(s, p.tenant, oid, p.sub)
    except ValueError as e:
        raise HTTPException(409, str(e)) from None
    return {"id": msg.id, "status": msg.status}


@router.post("/integrations/reconcile")
async def run_reconcile(p: Principal = Depends(require("integration:operate")), s: Session = Depends(db)):
    try:
        return await reconcile(s, p.manifest)
    except (httpx.HTTPError, TransientError, PermanentError) as e:
        raise HTTPException(502, f"ERP unreachable or returned an error; reconciliation not run ({type(e).__name__})") from None


@router.get("/audit")
def audit_log(entity_id: str | None = None, limit: int = 100, p: Principal = Depends(require("audit:read")),
              s: Session = Depends(db)):
    stmt = select(AuditEvent).order_by(AuditEvent.id.desc()).limit(min(limit, 500))
    if entity_id:
        stmt = stmt.where(AuditEvent.entity_id == entity_id)
    return [{"id": e.id, "at": e.at, "actor": e.actor, "action": e.action, "entity": e.entity, "entity_id": e.entity_id,
             "data": e.data, "hash": e.hash[:12]} for e in s.execute(stmt).scalars()]


@router.get("/audit/verify")
def audit_verify(p: Principal = Depends(require("audit:read")), s: Session = Depends(db)):
    events = list(s.execute(select(AuditEvent).order_by(AuditEvent.id)).scalars())
    ok, bad = verify_audit_chain(events)
    return {"events": len(events), "chain_valid": ok, "first_invalid_id": bad}


@router.get("/evals")
def evals(p: Principal = Depends(require("case:read"))):
    rep = REPO_ROOT / "docs" / "reports"
    out = {}
    for name in ("eval_results.json", "ml_metrics.json", "bench_results.json"):
        f = rep / name
        out[name.removesuffix(".json")] = json.loads(f.read_text()) if f.exists() else None
    return out


@router.get("/ml/drift")
def drift(p: Principal = Depends(require("case:read")), s: Session = Depends(db)):
    rows = []
    for (a,) in s.execute(select(Case.assessment).where(Case.assessment.isnot(None)).order_by(Case.updated_at.desc()).limit(500)):
        rows += [seg["features"] for seg in a.get("segments", []) if seg.get("features")]
    return drift_report(rows)


@router.get("/config")
def config(p: Principal = Depends(require("case:read")), s: Session = Depends(db)):
    m = p.manifest
    overrides = {o.flag: o.enabled for o in s.execute(select(FeatureFlagOverride)).scalars()}
    return {"manifest": m.model_dump(), "flag_overrides": overrides}


class FlagIn(BaseModel):
    flag: str
    enabled: bool


@router.put("/config/flags")
def set_flag(body: FlagIn, p: Principal = Depends(require("config:write")), s: Session = Depends(db)):
    if body.flag not in p.manifest.features:
        raise HTTPException(422, f"unknown flag {body.flag}")
    row = s.get(FeatureFlagOverride, (p.tenant, body.flag))
    if row:
        row.enabled, row.updated_by = body.enabled, p.sub
    else:
        s.add(FeatureFlagOverride(tenant_id=p.tenant, flag=body.flag, enabled=body.enabled, updated_by=p.sub))
    p.flag_overrides[body.flag] = body.enabled  # this request; other requests/processes read the DB row
    audit(s, p.tenant, p.sub, "config.flag_changed", "tenant", p.tenant, body.model_dump())
    return {"flag": body.flag, "enabled": body.enabled}
