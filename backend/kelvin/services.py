"""Cross-cutting services: clock, audit hash chain, event publishing."""
from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime

import structlog
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from kelvin.models import AuditEvent

log = structlog.get_logger()
_clock_override: datetime | None = None


def now() -> datetime:
    return _clock_override or datetime.now(UTC)


def set_clock(dt: datetime | None) -> None:
    """Test/replay hook: freeze 'now'."""
    global _clock_override
    _clock_override = dt


def audit(sess: Session, tenant: str, actor: str, action: str, entity: str, entity_id: str, data: dict | None = None) -> AuditEvent:
    """Append a hash-chained audit event. A per-tenant advisory lock serialises the chain."""
    sess.execute(text("SELECT pg_advisory_xact_lock(hashtext(:k))"), {"k": f"audit:{tenant}"})
    prev = sess.execute(
        select(AuditEvent.hash).where(AuditEvent.tenant_id == tenant).order_by(AuditEvent.id.desc()).limit(1)
    ).scalar() or "GENESIS"
    data = data or {}
    at = now()
    body = json.dumps({"prev": prev, "tenant": tenant, "actor": actor, "action": action, "entity": entity,
                       "entity_id": entity_id, "data": data, "at": at.isoformat()}, sort_keys=True, default=str)
    ev = AuditEvent(tenant_id=tenant, actor=actor, action=action, entity=entity, entity_id=entity_id,
                    data=json.loads(json.dumps(data, default=str)), prev_hash=prev,
                    hash=hashlib.sha256(body.encode()).hexdigest(), at=at)
    sess.add(ev)
    sess.flush()
    return ev


def verify_audit_chain(events: list[AuditEvent]) -> tuple[bool, int | None]:
    """Recompute the chain; returns (ok, first_bad_id)."""
    prev = "GENESIS"
    for ev in events:
        body = json.dumps({"prev": prev, "tenant": ev.tenant_id, "actor": ev.actor, "action": ev.action,
                           "entity": ev.entity, "entity_id": ev.entity_id, "data": ev.data,
                           "at": ev.at.isoformat()}, sort_keys=True, default=str)
        if ev.prev_hash != prev or hashlib.sha256(body.encode()).hexdigest() != ev.hash:
            return False, ev.id
        prev = ev.hash
    return True, None


def publish(tenant: str, event: dict) -> None:
    """Best-effort fan-out to SSE subscribers. Redis loss must never break business flow (ADR-0006)."""
    try:
        from kelvin.cache import redis_client
        redis_client().publish(f"kelvin:{tenant}:events", json.dumps({**event, "schema": "v1", "at": now().isoformat()}, default=str))
    except Exception as e:  # noqa: BLE001
        log.warning("publish_failed", tenant=tenant, error=str(e))
