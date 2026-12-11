# API reference

Interactive OpenAPI docs: `http://localhost:8000/api/docs`. Machine-readable snapshot: `docs/architecture/openapi.json` (contract-tested; regenerate with `make openapi`). Base path `/api/v1`; all endpoints except `/auth/*` and the HMAC webhook require `Authorization: Bearer <JWT>`.

| Method & path | Permission | Purpose |
|---|---|---|
| POST `/auth/dev-login` | — (dev only) | demo users → JWT |
| GET `/me` | any | identity, tenant, roles, features |
| GET `/dashboard` | case:read | KPIs incl. human-review rate, override rate, data quality, outbox, LLM cost |
| GET `/cases?status=&recommendation=&q=&limit=&offset=` | case:read | search/filter cases |
| GET `/cases/{id}` | case:read | evidence: series, events, ML scores, budget ledger, legs, actions, audit history |
| POST `/cases/{id}/decision` | case:decide | body `{decision, comment, version}`; headers `Idempotency-Key`; 409 on stale version; 422 on missing override justification or forbidden release |
| POST `/cases/{id}/reassess` | case:decide | re-run assessment (undecided cases only mutate) |
| POST `/cases/{id}/narrative` | case:read | AI draft with citations + groundedness result |
| GET `/shipments`, `/shipments/live` | case:read | shipments; in-transit forecast |
| POST `/ingest/readings` | HMAC | push ingestion (≤10k rows) |
| GET `/stream` | any | SSE: `case.updated`, `case.decided`, `outbox.dead`, alerts |
| GET/POST `/documents`, POST `/documents/{id}/extract-profile` | read / document:write | knowledge + AI extraction → draft profile |
| GET `/stability-profiles`, POST `/stability-profiles/{id}/approve` | read / profile:approve | four-eyes approval → re-assessment of open cases |
| POST `/search`, POST `/ask` (SSE) | case:read | hybrid permission-aware retrieval; streamed grounded answers |
| GET `/integrations`, `/outbox?status=dead`; POST `/outbox/{id}/replay`, `/integrations/reconcile` | read / integration:operate | operations |
| GET `/audit`, `/audit/verify` | audit:read | audit trail + hash-chain verification |
| GET `/evals`, `/ml/drift`, `/llm/usage` | case:read | evaluation, drift, cost/latency |
| GET `/config`, PUT `/config/flags` | read / config:write | tenant manifest + feature flags |
| GET `/health/live`, `/health/ready`, `/metrics` | — | probes, Prometheus |

Versioning: breaking changes go to `/api/v2` and run side by side; the contract test blocks accidental removals or new required parameters in v1.
