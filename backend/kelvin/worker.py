"""Worker process: periodic scheduler + job execution + outbox delivery.

    python -m kelvin.worker            # run forever
    python -m kelvin.worker --drain    # process until no ready jobs remain (tests, replays, CI)

Horizontal scaling: run N workers; SKIP LOCKED leasing prevents double processing, and per-tenant
periodic jobs use dedupe keys so N schedulers do not multiply work.
"""
from __future__ import annotations

import argparse
import asyncio
import os
import socket
import time
from datetime import timedelta

import structlog
from sqlalchemy.exc import OperationalError

from kelvin.db import admin_session
from kelvin.observability.logging import configure_logging
from kelvin.observability.metrics import JOB_LATENCY, JOBS
from kelvin.services import now
from kelvin.tenancy.manifest import all_manifests
from kelvin.workflow import queue
from kelvin.workflow.handlers import HANDLERS

log = structlog.get_logger()
WORKER_ID = f"{socket.gethostname()}:{os.getpid()}"
PERIODIC = {"poll_logger_cloud": 30, "scan_drop_dir": 30, "deliver_outbox": 5, "reconcile": 3600}


def schedule_periodic() -> None:
    with admin_session() as s:
        for slug, m in all_manifests().items():
            kinds = ["deliver_outbox", "reconcile"]
            kinds.append("poll_logger_cloud" if m.ingestion.source == "logger_cloud" else "scan_drop_dir")
            for k in kinds:
                bucket = int(time.time() // PERIODIC[k])
                queue.enqueue(s, slug, k, {}, dedupe_key=f"periodic:{k}:{bucket}")


async def run_job(job) -> None:
    m = all_manifests()[job.tenant_id]
    t0 = time.perf_counter()
    try:
        result = await HANDLERS[job.kind](m, job.payload)
        with admin_session() as s:
            queue.complete(s, job.id)
        JOBS.labels(job.kind, "ok").inc()
        log.info("job_done", kind=job.kind, tenant=job.tenant_id, job_id=job.id, result=result)
    except Exception as e:  # noqa: BLE001 — failure is recorded and retried, never crashes the worker
        with admin_session() as s:
            j = s.get(type(job), job.id)
            if j is not None:  # the row can be gone (e.g. tenant offboarded mid-run); nothing left to retry
                queue.fail(s, j, f"{type(e).__name__}: {e}")
        JOBS.labels(job.kind, "error").inc()
        log.error("job_failed", kind=job.kind, tenant=job.tenant_id, job_id=job.id, error=str(e))
    finally:
        JOB_LATENCY.labels(job.kind).observe(time.perf_counter() - t0)


async def tick(batch: int = 20, kinds: list[str] | None = None) -> int:
    with admin_session() as s:
        jobs = queue.lease(s, WORKER_ID, batch, kinds)
        s.expunge_all()
    # jobs of different tenants/kinds run concurrently; same-shipment jobs are deduped upstream
    await asyncio.gather(*(run_job(j) for j in jobs))
    return len(jobs)


async def drain(max_rounds: int = 200, kinds: list[str] | None = None, schedule: bool = True) -> int:
    if schedule:
        schedule_periodic()
    total = 0
    for _ in range(max_rounds):
        n = await tick(50, kinds)
        total += n
        if n == 0:
            with admin_session() as s:
                from sqlalchemy import func, select

                from kelvin.models import Job
                pending = s.execute(select(func.count()).select_from(Job).where(
                    Job.status == "queued", Job.run_after <= now() + timedelta(seconds=3))).scalar()
            if not pending:
                break
            await asyncio.sleep(1)
    return total


async def main_loop() -> None:
    # Jobs, outbox and assessment metrics live in this process, so expose them for Prometheus.
    port = int(os.environ.get("KELVIN_WORKER_METRICS_PORT", "9101"))
    if port:
        from prometheus_client import start_http_server
        start_http_server(port)
    log.info("worker_start", worker=WORKER_ID, metrics_port=port)
    last_sched = 0.0
    backoff = 1.0
    while True:
        try:
            if time.time() - last_sched > 5:
                schedule_periodic()
                last_sched = time.time()
            n = await tick()
            backoff = 1.0
            await asyncio.sleep(0.2 if n else 1.0)
        except OperationalError as e:  # DB down: back off, keep process alive, reconnect via pool_pre_ping
            log.error("db_unavailable", error=str(e)[:200], retry_in_s=backoff)
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, 30)


if __name__ == "__main__":
    configure_logging()
    ap = argparse.ArgumentParser()
    ap.add_argument("--drain", action="store_true")
    args = ap.parse_args()
    if args.drain:
        print({"jobs": asyncio.run(drain())})
    else:
        asyncio.run(main_loop())
