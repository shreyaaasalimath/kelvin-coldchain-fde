# Architecture Decision Records

Format per ADR: context · decision · alternatives · trade-offs · scalability · security · operational complexity · cost · revisit when.

## ADR-0001 Postgres job queue + transactional outbox instead of Kafka / RabbitMQ / Celery / Temporal
- **Context:** ~1.5k–20k shipments/yr per tenant; a handful of jobs per shipment. Domain writes and enqueues must be atomic (a decision must never commit without its ERP message).
- **Decision:** `jobs` and `outbox` tables in Postgres; workers lease with `FOR UPDATE SKIP LOCKED` and a lease timeout.
- **Alternatives:** Celery+Redis (no atomic enqueue with domain txn; needs dual-write fix anyway), Kafka (operationally heavy for <1 msg/s), Temporal (excellent durable execution, but a cluster to run and learn; customer IT would have to operate it), RabbitMQ (same dual-write problem).
- **Trade-offs:** polling latency (≤1 s), DB load from polling; no fan-out streaming semantics.
- **Scalability:** comfortably thousands of jobs/min on one Postgres; partition by tenant or move to Kafka beyond that.
- **Security:** one fewer system to secure; queue data covered by RLS.
- **Ops:** zero extra infra. **Cost:** none.
- **Revisit when:** >500 jobs/s sustained, or workflows need long-running timers/sagas across many services (→ Temporal).

## ADR-0002 LLM for extraction and narrative only; decisions are deterministic
- **Context:** GxP-style decisions must be reproducible and explainable to inspectors.
- **Decision:** LLM output is always a *draft* validated by schema + quote-grounding and approved by a human. Disposition = pure function of (readings, approved profile, ledger, tenant policy, ML scores).
- **Alternatives:** LLM-as-judge for disposition (non-deterministic, hard to validate); rules only, with humans transcribing stability docs (slow, error-prone).
- **Trade-offs:** less “magic”; extraction needs a human approval step per profile version.
- **Revisit when:** never for the decision itself; extraction auto-approval could be considered after a long clean track record.

## ADR-0003 Gradient boosting for artifact classification, linear baseline kept
- Tabular, small, engineered features; GBM is strong, fast, explainable via feature importance. Deep sequence models unjustified at this data size. Threshold-only and agreement heuristic baselines reported. Conservative operating point (discount an excursion only if P(artifact) ≥ 0.9) because a missed true excursion is far worse than a false quarantine.
- **Revisit when:** real labelled data > ~50k segments or raw high-frequency traces justify sequence models.

## ADR-0004 Hybrid retrieval (BM25 + LSA dense) with in-process index; no vector DB
- Corpus is SOPs + stability reports per tenant (hundreds to low thousands of chunks). An in-process index rebuilt incrementally per document is simplest. Dense embeddings via TF-IDF+SVD (LSA) because the sandbox and Meridian's on-prem environment have no access to hosted embedding APIs; the `Embedder` interface supports OpenAI/Ollama embeddings.
- **Alternatives:** pgvector (preferred next step), Qdrant/Weaviate (extra service).
- **Revisit when:** >50k chunks per tenant or semantic quality insufficient → pgvector + model embeddings.

## ADR-0005 Shared schema multi-tenancy with Postgres RLS
- **Alternatives:** DB-per-tenant (strongest isolation, highest ops cost), schema-per-tenant (migration fan-out).
- **Decision:** shared tables + `tenant_id` + RLS enforced with a non-superuser app role and `SET LOCAL app.tenant_id` per transaction, plus app-level scoping (defence in depth). Tested by cross-tenant tests.
- **Revisit when:** a customer contractually requires physical isolation → deploy a dedicated stack from the same images (Meridian's on-prem deployment is already this).

## ADR-0006 Redis for cache, rate limiting, breaker state and pub/sub (not as a queue)
- Ephemeral data only; loss of Redis degrades (no cache, SSE reconnect) but loses no business state.

## ADR-0007 SSE instead of WebSockets
- One-way server→browser updates; SSE works through ALBs/proxies, auto-reconnects, simpler auth. **Revisit** if collaborative two-way features appear.

## ADR-0008 Declarative tenant manifests + adapter registry
- Customer differences (units, tz, columns, connectors, rules, model policy, flags) live in `tenants/<slug>.yaml`, validated by Pydantic at startup. New source system = new adapter class registered by name. **Revisit** when manifests need per-site overrides at scale (→ config service).

## ADR-0009 Kubernetes only for the on-prem customer
- Northwind runs on ECS Fargate (managed, cheaper to operate for a small team). Meridian's IT standard is Kubernetes, so a kustomize overlay exists. No Kubernetes for local dev.
