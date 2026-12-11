"""Job handlers. Each runs inside a tenant-scoped session and must be idempotent."""
from __future__ import annotations

import asyncio
import hashlib
from collections.abc import Callable

import structlog
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from kelvin.db import tenant_session
from kelvin.ingestion.adapters import CsvDropSource, LoggerCloudSource
from kelvin.integrations import outbox
from kelvin.models import Case, IngestCursor, Shipment
from kelvin.services import now
from kelvin.tenancy.manifest import TenantManifest
from kelvin.workflow import assessment, decisions

log = structlog.get_logger()


def _set_cursor(sess, tenant: str, key: str, value: str) -> None:
    sess.execute(insert(IngestCursor).values(tenant_id=tenant, source_key=key, cursor=value, updated_at=now())
                 .on_conflict_do_update(index_elements=["tenant_id", "source_key"], set_={"cursor": value, "updated_at": now()}))


async def poll_logger_cloud(m: TenantManifest, payload: dict) -> dict:
    """Incremental pull per open shipment; cursor committed with the data it covers (exactly-once effect)."""
    with tenant_session(m.slug) as sess:
        refs = payload.get("shipment_refs") or [
            r for (r,) in sess.execute(select(Shipment.shipment_ref).outerjoin(Case, Case.shipment_ref == Shipment.shipment_ref)
                                       .where((Case.id.is_(None)) | (Case.status == "AWAITING_DATA")))]
        cursors = {c.source_key: c.cursor for c in sess.execute(select(IngestCursor)).scalars()}
    src = LoggerCloudSource(m)
    totals = {"shipments": 0, "inserted": 0, "rejected": 0}
    for ref in refs:
        async for batch in src.fetch(ref, cursors.get(f"logger_cloud:{ref}")):
            with tenant_session(m.slug) as sess:
                r = assessment.ingest_rows(sess, m, batch.rows, "logger_cloud")
                _set_cursor(sess, m.slug, batch.source_key, batch.cursor)
            totals["inserted"] += r["inserted"]
            totals["rejected"] += r["rejected"]
        totals["shipments"] += 1
    return totals


async def scan_drop_dir(m: TenantManifest, payload: dict) -> dict:
    src = CsvDropSource(m)
    with tenant_session(m.slug) as sess:
        seen = {c.source_key[4:] for c in sess.execute(select(IngestCursor).where(IngestCursor.source_key.like("csv:%"))).scalars()}
    files = src.pending_files(seen)
    totals = {"files": 0, "inserted": 0, "duplicates": 0, "rejected": 0}
    for path, h in files:
        with tenant_session(m.slug) as sess:
            r = assessment.ingest_rows(sess, m, src.read(path), f"csv:{path.name}"[:32])
            _set_cursor(sess, m.slug, f"csv:{h}", path.name)
        totals["files"] += 1
        for k in ("inserted", "duplicates", "rejected"):
            totals[k] += r[k]
    return totals


async def assess(m: TenantManifest, payload: dict) -> dict:
    with tenant_session(m.slug) as sess:
        c = assessment.assess_shipment(sess, m, payload["shipment_ref"])
        return {"case_id": c.id, "status": c.status, "recommendation": c.recommendation}


async def deliver(m: TenantManifest, payload: dict) -> dict:
    return await outbox.deliver_due(lambda: tenant_session(m.slug), m.slug)


async def reconcile(m: TenantManifest, payload: dict) -> dict:
    with tenant_session(m.slug) as sess:
        return await decisions.reconcile(sess, m)


async def reassess_open(m: TenantManifest, payload: dict) -> dict:
    """Business-rule change: re-run undecided cases against current profile/manifest."""
    from kelvin.workflow.queue import enqueue
    n = 0
    with tenant_session(m.slug) as sess:
        for (ref,) in sess.execute(select(Case.shipment_ref).where(Case.status.in_(
                ["PENDING_QA", "NEEDS_INVESTIGATION", "AWAITING_DATA", "ASSESSED"]))):
            enqueue(sess, m.slug, "assess_shipment", {"shipment_ref": ref}, dedupe_key=f"assess:{ref}")
            n += 1
    return {"requeued": n}


HANDLERS: dict[str, Callable] = {
    "poll_logger_cloud": poll_logger_cloud, "scan_drop_dir": scan_drop_dir, "assess_shipment": assess,
    "deliver_outbox": deliver, "reconcile": reconcile, "reassess_open": reassess_open,
}


def file_hash(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def run_sync(coro):
    return asyncio.get_event_loop().run_until_complete(coro)
