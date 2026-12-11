"""Transactional outbox: actions are written in the same transaction as the decision, then
delivered asynchronously with retries, exponential backoff + jitter, circuit breaking and a DLQ."""
from __future__ import annotations

import asyncio
import random
from datetime import timedelta

import httpx
import structlog
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from kelvin.config import get_settings
from kelvin.domain.schemas import CaseStatus
from kelvin.integrations.adapters import ADAPTERS, PermanentError, TransientError
from kelvin.integrations.breaker import Breaker, CircuitOpen
from kelvin.models import Batch, Case, OutboxMessage
from kelvin.observability.metrics import OUTBOX
from kelvin.services import audit, now, publish
from kelvin.tenancy.manifest import TenantManifest

log = structlog.get_logger()

ERP_STATUS_FOR = {"RELEASE_WITH_DEVIATION": "UNRESTRICTED", "RELEASE": "UNRESTRICTED", "REJECT": "BLOCKED",
                  "QUARANTINE_INVESTIGATE": "QUALITY_HOLD"}


def enqueue_action(sess: Session, m: TenantManifest, case: Case | None, target: str, action: str, payload: dict,
                   key_suffix: str) -> OutboxMessage | None:
    tcfg = getattr(m.actions, target)
    if not tcfg.enabled:
        return None
    idem = f"{m.slug}:{case.id if case else 'none'}:{target}:{key_suffix}"
    existing = sess.execute(select(OutboxMessage).where(OutboxMessage.idempotency_key == idem)).scalar_one_or_none()
    if existing:
        return existing
    msg = OutboxMessage(tenant_id=m.slug, case_id=case.id if case else None, target=target, adapter=tcfg.adapter,
                        action=action, payload=payload, idempotency_key=idem, next_attempt_at=now())
    sess.add(msg)
    sess.flush()
    return msg


def dispatch_decision(sess: Session, m: TenantManifest, case: Case, batch: Batch) -> None:
    decision = case.decision
    if decision is None:
        raise ValueError(f"case {case.id} has no decision; nothing to dispatch")
    erp_status = ERP_STATUS_FOR[decision]
    a = case.assessment or {}
    minutes = round(sum(a.get("counted_band_minutes", {}).values()), 1)
    severity = "major" if decision == "REJECT" else "minor"
    enqueue_action(sess, m, case, "erp", "set_batch_status",
                   {"batch_no": batch.batch_no, "status": erp_status, "reason": f"Disposition {decision} case {case.id[:8]}"},
                   key_suffix=f"decision:{decision}")
    enqueue_action(sess, m, case, "quality", "create_deviation", {
        "title": f"Temperature excursion – batch {batch.batch_no} – shipment {case.shipment_ref}",
        "description": (f"Disposition: {decision} by {case.decided_by}. Counted excursion minutes: {minutes}. "
                        f"Reasons: {', '.join(case.reason_codes)}. Kelvin case {case.id}."),
        "severity": severity, "batch_no": batch.batch_no, "external_ref": case.id}, key_suffix="deviation")
    enqueue_action(sess, m, case, "notify", "post_message",
                   {"text": f"[Kelvin] Batch {batch.batch_no}: {decision} ({severity}) — shipment {case.shipment_ref}"},
                   key_suffix=f"notify:{decision}")
    batch.erp_status = erp_status


async def deliver_due(sess_factory, tenant: str, limit: int = 50, client: httpx.AsyncClient | None = None) -> dict:
    """Deliver pending messages for one tenant. sess_factory: () -> context manager yielding tenant Session."""
    stats = {"sent": 0, "retry": 0, "dead": 0, "skipped_open_circuit": 0}
    with sess_factory() as sess:
        msgs = list(sess.execute(select(OutboxMessage).where(OutboxMessage.status == "pending",
                                                             OutboxMessage.next_attempt_at <= now())
                                 .order_by(OutboxMessage.created_at).limit(limit)).scalars())
        snapshot = [(x.id, x.adapter, x.action, dict(x.payload), x.idempotency_key) for x in msgs]
    if not snapshot:
        return stats
    own = client is None
    client = client or httpx.AsyncClient(timeout=10)
    sem = asyncio.Semaphore(8)

    async def one(mid, adapter_name, action, payload, idem):
        br = Breaker(f"{tenant}:{adapter_name}")
        async with sem:
            try:
                br.before_call()
                res = await ADAPTERS[adapter_name](tenant, client).send(action, payload, idem)
                br.success()
                return mid, "sent", res, None
            except CircuitOpen as e:
                return mid, "open", None, str(e)
            except PermanentError as e:
                return mid, "permanent", None, str(e)
            except (TransientError, httpx.TransportError) as e:
                br.failure()
                return mid, "transient", None, f"{type(e).__name__}: {e}"

    try:
        results = await asyncio.gather(*(one(*s) for s in snapshot))
    finally:
        if own:
            await client.aclose()

    max_attempts = get_settings().outbox_max_attempts
    with sess_factory() as sess:
        for mid, outcome, res, err in results:
            msg = sess.get(OutboxMessage, mid)
            if outcome == "open":
                stats["skipped_open_circuit"] += 1
                msg.next_attempt_at = now() + timedelta(seconds=15)
                continue
            msg.attempts += 1
            if outcome == "sent":
                msg.status, msg.response, msg.sent_at, msg.last_error = "sent", res, now(), None
                stats["sent"] += 1
            elif outcome == "permanent" or msg.attempts >= max_attempts:
                msg.status, msg.last_error = "dead", err
                stats["dead"] += 1
                audit(sess, tenant, "system", "outbox.dead_lettered", "outbox", msg.id, {"error": err, "adapter": msg.adapter})
                publish(tenant, {"type": "outbox.dead", "outbox_id": msg.id, "case_id": msg.case_id})
            else:
                backoff = min(300, 2 ** msg.attempts) * random.uniform(0.8, 1.2)
                msg.next_attempt_at, msg.last_error = now() + timedelta(seconds=backoff), err
                stats["retry"] += 1
            OUTBOX.labels(tenant, msg.adapter, outcome).inc()
        sess.flush()
        _update_case_statuses(sess, {r[0] for r in results}, tenant)
    return stats


def _update_case_statuses(sess: Session, msg_ids: set[str], tenant: str) -> None:
    case_ids = {c for (c,) in sess.execute(select(OutboxMessage.case_id).where(OutboxMessage.id.in_(msg_ids))) if c}
    for cid in case_ids:
        case = sess.get(Case, cid)
        if case is None or case.status not in (CaseStatus.ACTIONS_DISPATCHED, CaseStatus.ACTION_FAILED):
            continue
        counts: dict[str, int] = {r[0]: r[1] for r in sess.execute(
            select(OutboxMessage.status, func.count()).where(OutboxMessage.case_id == cid).group_by(OutboxMessage.status))}
        new = (CaseStatus.ACTION_FAILED if counts.get("dead") else
               CaseStatus.CLOSED if not counts.get("pending") else CaseStatus.ACTIONS_DISPATCHED)
        if new != case.status:
            case.status = new
            case.version += 1
            audit(sess, tenant, "system", f"case.{new.lower()}", "case", cid, {})
            publish(tenant, {"type": "case.updated", "case_id": cid, "status": new})


def replay(sess: Session, tenant: str, outbox_id: str, actor: str) -> OutboxMessage:
    msg = sess.get(OutboxMessage, outbox_id)
    if msg is None or msg.status != "dead":
        raise ValueError("only dead-lettered messages can be replayed")
    msg.status, msg.attempts, msg.next_attempt_at = "pending", 0, now()
    if msg.case_id:
        case = sess.get(Case, msg.case_id)
        if case and case.status == CaseStatus.ACTION_FAILED:
            case.status = CaseStatus.ACTIONS_DISPATCHED
    Breaker(f"{tenant}:{msg.adapter}").reset()
    audit(sess, tenant, actor, "outbox.replayed", "outbox", msg.id, {})
    return msg
