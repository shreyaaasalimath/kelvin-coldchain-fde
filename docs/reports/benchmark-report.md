# Performance benchmark report

**Reproduce:** `make bench` (writes `bench_results.json`), load test: `locust -f backend/bench/locustfile.py --headless -u 25 -r 5 -t 40s --host http://localhost:8000`.
**Environment:** one sandbox VM running Postgres 16, Redis 7, API (2 uvicorn workers), worker and load generator together, so results include contention. No containers.

| Benchmark | Result | Notes |
|---|---|---|
| API load (25 users, 40 s) | **40 req/s, 0 failures; p50 14 ms, p95 34 ms, p99 110 ms** | Throughput is bounded by the simulated users' think time (0.2–1 s), not by server saturation. Max capacity was not measured. |
| — `/cases` list | p50 10 / p95 20 / p99 54 ms | |
| — `/cases/{id}` (evidence, series, ledger, audit) | p50 18 / p95 37 / p99 130 ms | heaviest read |
| Rate limiting | with the default 300 req/min/IP, 1,029 of 1,629 requests from one generator IP got 429 | limiter works; capacity run used a raised limit |
| Shipment assessment (DB + ML) | p50 6.1 ms, p95 15.8 ms; p99 647 ms | p99 = cold model load on first call (lru-cached afterwards) |
| Ingestion | ~12.7k rows/s validated (20k rows; 6,724 in-window inserted, rest rejected by window check); full re-delivery ~14.8k rows/s with 6,724 duplicates detected | `INSERT … ON CONFLICT DO NOTHING` dedupe |
| Outbox: sequential vs async (concurrency 8) | **4.81 s vs 0.49 s (9.8×)** for 60 messages | 50 ms per call latency **injected** (simulated network) |
| LLM cache: miss vs hit | **253.8 ms vs 0.5 ms** p50 | provider latency **simulated** at 250 ms; a hit also costs $0 |

## Interpretation for a customer conversation
- Pilot volume (Northwind ≈ 1,500 shipments/yr) is several orders of magnitude below these numbers. The scaling risk is integrations (ERP rate limits), not compute.
- Async delivery matters because the ERP and QMS are slow. Concurrency is capped (semaphore 8) to respect customer rate limits.
- Caching LLM output matters only for repeated prompts (narrative regeneration, common copilot questions).

## Scaling to 100 tenants (plan, not measured)
Stateless API behind the ALB with CPU autoscaling. Workers scale horizontally (SKIP LOCKED). Postgres: partition `readings` by tenant/month, add read replicas for dashboards, and consider moving `readings` to TimescaleDB past ~1B rows. The in-process retrieval index moves to pgvector. Per-tenant rate limits and LLM budgets already exist.
