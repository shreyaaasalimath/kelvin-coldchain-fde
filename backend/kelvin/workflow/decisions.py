"""Human-in-the-loop decision + reconciliation."""
from __future__ import annotations

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from kelvin.domain.schemas import CaseStatus, Recommendation
from kelvin.integrations import outbox
from kelvin.integrations.adapters import ADAPTERS
from kelvin.models import Batch, Case
from kelvin.observability.metrics import DECISIONS
from kelvin.services import audit, now, publish
from kelvin.tenancy.manifest import TenantManifest
from kelvin.workflow.assessment import commit_ledger

DECIDABLE = {CaseStatus.PENDING_QA, CaseStatus.NEEDS_INVESTIGATION}


class DecisionError(Exception):
    def __init__(self, code: int, msg: str):
        super().__init__(msg)
        self.code = code


def decide(sess: Session, m: TenantManifest, case_id: str, user: str, decision: str, comment: str,
           expected_version: int) -> Case:
    case = sess.execute(select(Case).where(Case.id == case_id).with_for_update()).scalar_one_or_none()
    if case is None:
        raise DecisionError(404, "case not found")
    if case.version != expected_version:
        raise DecisionError(409, f"case changed since you loaded it (version {case.version} != {expected_version}); reload")
    if case.status not in DECIDABLE:
        raise DecisionError(409, f"case in status {case.status} cannot be decided")
    try:
        rec = Recommendation(decision)
    except ValueError:
        raise DecisionError(422, f"invalid decision {decision}") from None
    if rec == Recommendation.RELEASE:
        raise DecisionError(422, "use RELEASE_WITH_DEVIATION for cases with an excursion record")
    override = rec.value != case.recommendation
    if override and len(comment.strip()) < 15:
        raise DecisionError(422, "overriding the recommendation requires a justification (≥15 characters)")
    if (rec == Recommendation.RELEASE_WITH_DEVIATION and "ABSOLUTE_LIMIT_BREACH" in case.reason_codes):
        raise DecisionError(422, "absolute limit breach (e.g. freezing) cannot be released per SOP-QA-014 §6")

    batch = sess.execute(select(Batch).where(Batch.batch_no == case.batch_no)).scalar_one()
    case.decision, case.decision_comment, case.decided_by, case.decided_at = rec.value, comment, user, now()
    case.status = CaseStatus.APPROVED
    if rec in (Recommendation.RELEASE_WITH_DEVIATION, Recommendation.REJECT):
        commit_ledger(sess, m.slug, case, (case.assessment or {}).get("counted_band_minutes", {}))
    if rec == Recommendation.QUARANTINE_INVESTIGATE:
        # stays on hold; open a quality record only
        outbox.enqueue_action(sess, m, case, "quality", "create_deviation", {
            "title": f"Investigation – batch {batch.batch_no} – shipment {case.shipment_ref}",
            "description": f"Quarantined pending investigation by {user}. Reasons: {', '.join(case.reason_codes)}. {comment}",
            "severity": "investigation", "batch_no": batch.batch_no, "external_ref": case.id}, key_suffix="investigation")
    else:
        outbox.dispatch_decision(sess, m, case, batch)
    case.status = CaseStatus.ACTIONS_DISPATCHED
    case.version += 1
    DECISIONS.labels(m.slug, rec.value, str(override).lower()).inc()
    audit(sess, m.slug, user, "case.decided", "case", case.id,
          {"decision": rec.value, "recommendation": case.recommendation, "override": override, "comment": comment})
    publish(m.slug, {"type": "case.decided", "case_id": case.id, "decision": rec.value})
    return case


async def reconcile(sess: Session, m: TenantManifest, client: httpx.AsyncClient | None = None) -> dict:
    """Compare Kelvin's expected batch status with the ERP's actual status (humans can change ERP directly)."""
    adapter_cls = ADAPTERS[m.actions.erp.adapter]
    batches = list(sess.execute(select(Batch).where(Batch.erp_status != "UNRESTRICTED")).scalars())
    own = client is None
    client = client or httpx.AsyncClient(timeout=10)
    mismatches = []
    try:
        ad = adapter_cls(m.slug, client)
        for b in batches:
            actual = await ad.read_status(b.batch_no)
            if actual != b.erp_status:
                mismatches.append({"batch_no": b.batch_no, "expected": b.erp_status, "actual": actual})
    finally:
        if own:
            await client.aclose()
    for mm in mismatches:
        audit(sess, m.slug, "system", "reconciliation.mismatch", "batch", str(mm["batch_no"]), mm)
    return {"checked": len(batches), "mismatches": mismatches}
