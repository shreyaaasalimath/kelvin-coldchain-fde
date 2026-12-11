"""Cases: list/search, detail with evidence, human decision, re-assessment, narrative draft."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from kelvin.ai.narrative import draft_narrative
from kelvin.api.auth import Principal, require
from kelvin.api.deps import db, idempotent_replay, idempotent_store
from kelvin.domain.schemas import CaseStatus
from kelvin.models import AuditEvent, Batch, BudgetLedgerEntry, Case, OutboxMessage, Shipment, StabilityProfile
from kelvin.workflow import assessment
from kelvin.workflow.decisions import DecisionError, decide

router = APIRouter(tags=["cases"])


def case_summary(c: Case) -> dict:
    return {"id": c.id, "shipment_ref": c.shipment_ref, "batch_no": c.batch_no, "status": c.status,
            "recommendation": c.recommendation, "reason_codes": c.reason_codes, "decision": c.decision,
            "decided_by": c.decided_by, "assessed_at": c.assessed_at, "value_at_risk_usd": c.value_at_risk_usd,
            "version": c.version, "updated_at": c.updated_at}


@router.get("/cases")
def list_cases(status: str | None = None, recommendation: str | None = None, q: str | None = None,
               limit: int = 50, offset: int = 0, p: Principal = Depends(require("case:read")), s: Session = Depends(db)):
    stmt = select(Case)
    if status:
        stmt = stmt.where(Case.status.in_(status.split(",")))
    if recommendation:
        stmt = stmt.where(Case.recommendation == recommendation)
    if q:
        stmt = stmt.where((Case.shipment_ref.ilike(f"%{q}%")) | (Case.batch_no.ilike(f"%{q}%")))
    total = s.execute(select(func.count()).select_from(stmt.subquery())).scalar()
    rows = s.execute(stmt.order_by(Case.value_at_risk_usd.desc(), Case.updated_at.desc())
                     .limit(min(limit, 200)).offset(offset)).scalars()
    return {"total": total, "items": [case_summary(c) for c in rows]}


def _downsample(points, every: int):
    return points[::every] if every > 1 else points


@router.get("/cases/{case_id}")
def get_case(case_id: str, p: Principal = Depends(require("case:read")), s: Session = Depends(db)):
    c = s.get(Case, case_id)
    if c is None:
        raise HTTPException(404, "case not found")
    sh = s.execute(select(Shipment).where(Shipment.shipment_ref == c.shipment_ref)).scalar_one()
    batch = s.execute(select(Batch).where(Batch.batch_no == c.batch_no)).scalar_one()
    series = assessment.load_series(s, c.shipment_ref)
    n = max(len(v) for v in series.values()) if series else 0
    every = max(1, n // 400)
    legs = [{"shipment_ref": x.shipment_ref, "leg_no": x.leg_no, "origin": x.origin, "destination": x.destination,
             "departed_at": x.departed_at, "arrived_at": x.arrived_at}
            for x in s.execute(select(Shipment).where(Shipment.batch_no == c.batch_no).order_by(Shipment.leg_no)).scalars()]
    ledger = [{"band": e.band, "minutes": e.minutes, "shipment_ref": e.shipment_ref, "at": e.at}
              for e in s.execute(select(BudgetLedgerEntry).where(BudgetLedgerEntry.batch_no == c.batch_no)).scalars()]
    prof = s.get(StabilityProfile, c.profile_id) if c.profile_id else None
    history = [{"at": e.at, "actor": e.actor, "action": e.action, "data": e.data} for e in
               s.execute(select(AuditEvent).where(AuditEvent.entity_id == c.id).order_by(AuditEvent.id)).scalars()]
    actions = [{"id": o.id, "target": o.target, "adapter": o.adapter, "action": o.action, "status": o.status,
                "attempts": o.attempts, "last_error": o.last_error, "response": o.response}
               for o in s.execute(select(OutboxMessage).where(OutboxMessage.case_id == c.id)).scalars()]
    notes_flags = sh.notes_flags or {}
    return {
        **case_summary(c), "assessment": c.assessment, "decision_comment": c.decision_comment,
        "decided_at": c.decided_at, "narrative": c.narrative, "watermark_at": c.watermark_at,
        "ml_model_version": c.ml_model_version,
        "shipment": {"shipment_ref": sh.shipment_ref, "leg_no": sh.leg_no, "origin": sh.origin, "destination": sh.destination,
                     "carrier": sh.carrier, "departed_at": sh.departed_at, "arrived_at": sh.arrived_at,
                     "expected_loggers": sh.expected_loggers,
                     # untrusted note is shown to humans only when not flagged; flagged text is withheld from UI too
                     "notes": None if notes_flags.get("injection") else sh.notes, "notes_flags": notes_flags},
        "batch": {"batch_no": batch.batch_no, "sku": batch.sku, "quantity": batch.quantity, "erp_status": batch.erp_status},
        "profile": {"id": prof.id, "version": prof.version, "data": prof.data, "approved_by": prof.approved_by} if prof else None,
        "series": {lg: [{"ts": x.ts, "t": x.temp_c} for x in _downsample(v, every)] for lg, v in series.items()},
        "legs": legs, "ledger": ledger, "history": history, "actions": actions,
        "can_decide": "qa_approver" in p.roles and c.status in (CaseStatus.PENDING_QA, CaseStatus.NEEDS_INVESTIGATION),
    }


class DecisionIn(BaseModel):
    decision: str
    comment: str = Field("", max_length=2000)
    version: int


@router.post("/cases/{case_id}/decision")
def post_decision(case_id: str, body: DecisionIn, idempotency_key: str | None = Header(None),
                  p: Principal = Depends(require("case:decide")), s: Session = Depends(db)):
    payload = {"case_id": case_id, **body.model_dump()}
    if (prior := idempotent_replay(s, p.tenant, idempotency_key, payload)) is not None:
        return prior
    try:
        c = decide(s, p.manifest, case_id, p.sub, body.decision, body.comment, body.version)
    except DecisionError as e:
        raise HTTPException(e.code, str(e)) from None
    resp = case_summary(c)
    resp = {k: (v.isoformat() if hasattr(v, "isoformat") else v) for k, v in resp.items()}
    idempotent_store(s, p.tenant, idempotency_key, payload, resp)
    return resp


@router.post("/cases/{case_id}/reassess")
def reassess(case_id: str, p: Principal = Depends(require("case:decide")), s: Session = Depends(db)):
    c = s.get(Case, case_id)
    if c is None:
        raise HTTPException(404)
    c = assessment.assess_shipment(s, p.manifest, c.shipment_ref, actor=p.sub)
    return case_summary(c)


@router.post("/cases/{case_id}/narrative")
async def narrative(case_id: str, p: Principal = Depends(require("case:read")), s: Session = Depends(db)):
    if not p.manifest.flag("narrative_drafts"):
        raise HTTPException(403, "feature narrative_drafts disabled for tenant")
    c = s.get(Case, case_id)
    if c is None or not c.assessment:
        raise HTTPException(404, "case not assessed")
    sh = s.execute(select(Shipment).where(Shipment.shipment_ref == c.shipment_ref)).scalar_one()
    n = await draft_narrative(s, p.manifest, c, sh, p.roles)
    c.narrative = n
    return n
