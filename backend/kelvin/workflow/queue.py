"""Postgres-backed durable job queue (ADR-0001).

- enqueue() runs inside the caller's transaction → job exists iff the domain change committed.
- lease() uses FOR UPDATE SKIP LOCKED so many workers can poll concurrently without double-processing.
- A leased job whose worker dies is re-leased after lease_until passes (crash recovery).
- Handlers must be idempotent; at-least-once delivery is the contract.
"""
from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import and_, or_, select, update
from sqlalchemy.orm import Session

from kelvin.config import get_settings
from kelvin.models import Job
from kelvin.services import now

MAX_ATTEMPTS = 5


def enqueue(sess: Session, tenant: str, kind: str, payload: dict | None = None, *, dedupe_key: str | None = None,
            run_after: datetime | None = None) -> Job | None:
    if dedupe_key:
        existing = sess.execute(select(Job).where(Job.tenant_id == tenant, Job.dedupe_key == dedupe_key,
                                                  Job.status == "queued")).scalar_one_or_none()
        if existing:
            if run_after and run_after < existing.run_after:
                existing.run_after = run_after
            return None
    job = Job(tenant_id=tenant, kind=kind, payload=payload or {}, dedupe_key=dedupe_key, run_after=run_after or now())
    sess.add(job)
    sess.flush()
    return job


def lease(admin: Session, worker_id: str, limit: int = 10, kinds: list[str] | None = None) -> list[Job]:
    """Platform-level lease across tenants (runs as owner role; touches only the jobs table)."""
    t = now()
    q = (select(Job)
         .where(or_(and_(Job.status == "queued", Job.run_after <= t),
                    and_(Job.status == "running", Job.lease_until < t)))
         .order_by(Job.run_after)
         .limit(limit)
         .with_for_update(skip_locked=True))
    if kinds:
        q = q.where(Job.kind.in_(kinds))
    jobs = list(admin.execute(q).scalars())
    for j in jobs:
        j.status = "running"
        j.locked_by = worker_id
        j.attempts += 1
        j.lease_until = t + timedelta(seconds=get_settings().job_lease_seconds)
    admin.flush()
    return jobs


def complete(admin: Session, job_id: str) -> None:
    admin.execute(update(Job).where(Job.id == job_id).values(status="done", finished_at=now(), lease_until=None))


def fail(admin: Session, job: Job, error: str) -> None:
    if job.attempts >= MAX_ATTEMPTS:
        job.status = "dead"
    else:
        job.status = "queued"
        job.run_after = now() + timedelta(seconds=min(300, 2 ** job.attempts))
    job.last_error = error[:2000]
    job.lease_until = None
