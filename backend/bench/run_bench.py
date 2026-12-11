"""Benchmarks (reproducible on a laptop). Results → docs/reports/bench_results.json.

    python -m bench.run_bench          # needs Postgres, Redis, mock_enterprise on :9100, seeded DB

Where a comparison needs external latency (remote LLM, network to ERP) we INJECT a fixed simulated
latency and label it as such; we do not claim numbers for real providers we could not call.
"""
from __future__ import annotations

import asyncio
import json
import statistics
import time
from datetime import timedelta
from pathlib import Path

import httpx
from sqlalchemy import select

from kelvin.ai import providers, router
from kelvin.config import get_settings
from kelvin.db import tenant_session
from kelvin.integrations import outbox
from kelvin.models import Case, Shipment
from kelvin.services import now
from kelvin.tenancy.manifest import get_manifest
from kelvin.workflow import assessment

OUT = Path(__file__).resolve().parents[2] / "docs" / "reports" / "bench_results.json"


def pct(xs, q):
    xs = sorted(xs)
    return round(xs[min(len(xs) - 1, int(q * len(xs)))], 2)


class SimulatedRemote(providers.LocalProvider):
    """Local outputs + a fixed 250 ms delay standing in for a hosted model round-trip (SIMULATED)."""
    name = "anthropic"

    def available(self):
        return True

    async def complete(self, task, prompt, variables, json_mode):
        await asyncio.sleep(0.25)
        return await super().complete(task, prompt, variables, json_mode)


def bench_cache() -> dict:
    m = get_manifest("northwind")
    providers.PROVIDERS["anthropic"] = SimulatedRemote()
    router.PROVIDERS["anthropic"] = providers.PROVIDERS["anthropic"]
    miss, hit = [], []
    try:
        with tenant_session("northwind") as s:
            for i in range(20):
                v = {"question": f"freezing rule disposition {i}", "sources": "[S1] Freezing requires rejection disposition.",
                     "sources_struct": [{"text": "Freezing requires rejection disposition."}]}
                t0 = time.perf_counter()
                asyncio.run(router.run(s, m, "copilot_answer", v))
                miss.append((time.perf_counter() - t0) * 1000)
                t0 = time.perf_counter()
                r = asyncio.run(router.run(s, m, "copilot_answer", v))
                hit.append((time.perf_counter() - t0) * 1000)
                assert r.cached
            s.rollback()
    finally:
        providers.PROVIDERS["anthropic"] = providers.AnthropicProvider()
        router.PROVIDERS["anthropic"] = providers.PROVIDERS["anthropic"]
    return {"label": "LLM response cache (provider latency SIMULATED at 250 ms)", "n": 20,
            "uncached_p50_ms": pct(miss, .5), "cached_p50_ms": pct(hit, .5),
            "speedup_x": round(statistics.median(miss) / max(0.01, statistics.median(hit)), 1), "cost_saved_per_hit": "100% of call cost"}


async def _deliver_all(tenant, concurrent: bool):
    if concurrent:
        return await outbox.deliver_due(lambda: tenant_session(tenant), tenant, limit=500)
    # sequential baseline: one message per call
    n = 0
    while True:
        st = await outbox.deliver_due(lambda: tenant_session(tenant), tenant, limit=1)
        if not st["sent"] and not st["retry"] and not st["dead"]:
            return n
        n += st["sent"]


def bench_outbox() -> dict:
    """Sync (sequential) vs async (concurrency 8) delivery of 60 messages with 50 ms SIMULATED network latency."""
    base = get_settings().mock_url
    httpx.post(f"{base}/_control/faults", json={"target": "teams", "latency_ms": 50})
    m = get_manifest("northwind")
    res = {}
    try:
        for mode in ("sequential", "async_concurrent"):
            with tenant_session("northwind") as s:
                c = s.execute(select(Case)).scalars().first()
                for i in range(60):
                    outbox.enqueue_action(s, m, c, "notify", "post_message", {"text": f"bench {mode} {i}"}, key_suffix=f"bench:{mode}:{i}:{time.time()}")
            t0 = time.perf_counter()
            asyncio.run(_deliver_all("northwind", mode != "sequential"))
            res[mode + "_s"] = round(time.perf_counter() - t0, 2)
    finally:
        httpx.post(f"{base}/_control/faults", json={"target": "teams", "clear": True})
    res["speedup_x"] = round(res["sequential_s"] / res["async_concurrent_s"], 1)
    res["label"] = "60 Teams notifications, 50 ms injected latency per call (SIMULATED network)"
    return res


def bench_ingest() -> dict:
    m = get_manifest("northwind")
    with tenant_session("northwind") as s:
        sh = s.execute(select(Shipment)).scalars().first()
        rows = [{"shipment_ref": sh.shipment_ref, "logger_id": f"BENCH-{j}", "timestamp": (sh.departed_at + timedelta(seconds=30 * i)).isoformat(),
                 "temperature": 5.0} for j in range(4) for i in range(5000)]
        t0 = time.perf_counter()
        r = assessment.ingest_rows(s, m, rows, "bench")
        dt = time.perf_counter() - t0
        t0 = time.perf_counter()
        r2 = assessment.ingest_rows(s, m, rows, "bench")  # full duplicate re-delivery
        dt2 = time.perf_counter() - t0
        s.rollback()
    return {"rows": len(rows), "inserted": r["inserted"], "rows_per_s": int(len(rows) / dt),
            "duplicate_redelivery_rows_per_s": int(len(rows) / dt2), "duplicates_detected": r2["duplicates"]}


def bench_assess() -> dict:
    m = get_manifest("northwind")
    lat = []
    with tenant_session("northwind") as s:
        refs = [r for (r,) in s.execute(select(Shipment.shipment_ref).where(Shipment.arrived_at.isnot(None)).limit(60))]
        for ref in refs:
            t0 = time.perf_counter()
            assessment.assess_shipment(s, m, ref)
            lat.append((time.perf_counter() - t0) * 1000)
        s.rollback()
    return {"label": "assess_shipment end-to-end incl. DB reads + ML scoring", "n": len(lat),
            "p50_ms": pct(lat, .5), "p95_ms": pct(lat, .95), "p99_ms": pct(lat, .99)}


def main():
    res = {"generated_at": now().isoformat(timespec="seconds"),
           "environment": "single sandbox VM; Postgres 16 + Redis 7 local; Python 3.13; no containers",
           "llm_cache": bench_cache(), "outbox_sync_vs_async": bench_outbox(), "ingestion": bench_ingest(),
           "assessment": bench_assess()}
    prev = json.loads(OUT.read_text()) if OUT.exists() else {}
    res["api_load_test"] = prev.get("api_load_test")
    OUT.write_text(json.dumps(res, indent=2))
    print(json.dumps(res, indent=2))


if __name__ == "__main__":
    main()
