# FDE skill matrix — requirement → evidence

Requirements come from the 7 primary job postings in [`docs/research/job-market.md`](docs/research/job-market.md) (weights in brackets) plus the brief's technical areas.
Status: **tested** (code + automated test/eval that exercises it) · **implemented** (code runs, verified manually or by a script, no dedicated test) · **simulated** (works against mock systems/data) · **planned** · **n/a**.
Coverage is claimed only where code exists; a mention in docs does not count.

| Requirement (weight) | Project feature | Implementation | Test / evidence | Status | Talking point |
|---|---|---|---|---|---|
| Customer-embedded delivery, discovery→prod (10) | simulated 16-stage engagement, success criteria up front | `docs/engagement/*` | n/a (documentation) | simulated | "QA vetoed auto-release; I made it a per-tenant flag instead of arguing" |
| Production Python full-stack (10) | FastAPI + workers + Next.js | `backend/kelvin`, `frontend/` | 60 pytest, `next build`, typecheck | tested | typed, layered: pure domain → workflow → API |
| TypeScript/React frontend (10) | 10-page app, SSE, role-based nav | `frontend/app/(app)/*` | build, screenshots, 5 Playwright E2E (`e2e/test_e2e.py`) | tested | evidence-first case screen |
| LLM apps: RAG, tools, structured output (9) | extraction w/ schema+quotes, narrative, copilot | `ai/extraction.py`, `ai/narrative.py`, `retrieval/index.py` | `test_ai.py`, evals §3–5 | tested | "LLM drafts, code decides" |
| Model routing / fallback / provider abstraction | per-tenant chain, breaker, budget, cache | `ai/router.py`, `ai/providers.py` | `test_router_falls_back…`, `test_budget_exhaustion…` | tested (real providers untested) | Meridian on-prem only via config |
| Prompt versioning | versioned prompt files w/ changelog; version stored per call | `ai/prompts/*.md`, `llm_calls.prompt_version` | router stores version | implemented | |
| Streaming responses | SSE copilot + live updates | `routers/ai.py:/ask`, `/stream` | manual + screenshot 06 | implemented | |
| Hallucination mitigation / abstention | quote grounding, groundedness checker | `extraction.grounded`, `narrative.check_grounded` | 0/9 corrupted accepted, 5/5 caught | tested | |
| Prompt-injection defence (sec) | redact → detect → spotlight → no write tools | `ai/safety.py` | `test_injection_detector`, eval recall 0.82 | tested | detection is a tripwire; capability restriction is the control |
| MCP | read-only MCP server (4 tools) | `kelvin/mcp_server.py` | `test_mcp_tools_are_read_only_and_work` | tested | why read-only: approvals need four-eyes + audit |
| Agent-to-agent interop | — | — | — | n/a (no multi-agent need; ADR-0002) | resisting agent sprawl is a design choice |
| Multi-agent coordination | — | — | — | n/a | |
| Evaluation of AI systems (7) | golden sets, baselines, CI gate | `evals/run_evals.py`, `evals/gate.py` | eval_results.json, gate PASS | tested | the gate caught the v1 model regression |
| Hybrid retrieval, rerank, query rewrite, citations, permission-aware | BM25 + LSA + RRF, ACL filter | `retrieval/index.py` | retrieval eval, `test_permission_aware_retrieval` | tested | honest: hybrid best MRR, not best recall@3 |
| GraphRAG / knowledge graph | — | — | — | n/a (corpus small, relations simple) | |
| OCR | — | — | — | planned | |
| Classical ML w/ baselines (classification) | GBM artifact classifier vs threshold + heuristic + LR | `ml/train.py`, `ml/features.py` | ml_metrics.json | tested | safety asymmetry → 0.9 operating point |
| Forecasting | time-to-breach GBR vs linear | `ml/models.py` | MAE 9.9 vs 22.3 | tested | |
| Drift detection / model monitoring | PSI per feature | `ml/models.py:psi`, `/ml/drift` | endpoint + UI | implemented | |
| Explainability | feature values + importances + reason codes | `features.py`, case UI | screenshot 04 | implemented | |
| Feedback-driven improvement | override rate captured; v1→v2 retrain | dashboard, eval reports | v1/v2 reports | implemented | active learning planned |
| Enterprise integrations / connectors (7) | 6 outbound + 2 inbound adapters, heterogeneous | `integrations/adapters.py`, `ingestion/adapters.py` | `test_integrations_workflow.py` | simulated | SOAP + OAuth2 + REST + webhooks + files |
| Schema mapping, reconciliation | OrderHub status mapping, ERP reconciliation | `OrderHubAdapter.STATUS_MAP`, `decisions.reconcile` | `test_meridian_uses_different_adapters`, `test_reconciliation…` | tested | |
| Idempotency, retries, DLQ, circuit breaker | outbox | `integrations/outbox.py`, `breaker.py` | 5 failure tests | tested | |
| Event-driven / queue / workers | Postgres SKIP LOCKED queue, outbox, pub/sub | `workflow/queue.py`, `worker.py` | `test_expired_lease_is_recovered` | tested | why not Kafka/Temporal (ADR-0001) |
| Late / out-of-order data | event-time watermark, post-decision alert | `workflow/assessment.py` | `test_late_data…`, `test_post_decision…` | tested | |
| Data contracts, quality, dedupe | Pydantic contract, rejected rows, ON CONFLICT | `ingestion/contracts.py` | `test_api_security`/bench duplicates | tested | |
| Schema evolution / migrations | Alembic 0001→0002 | `alembic/versions` | conftest migrates every run | tested | |
| Async programming | httpx async adapters, gather w/ semaphore | `outbox.deliver_due` | bench 9.8× | tested | |
| Caching, rate limiting | Redis cache + fixed window | `cache.py` | bench + load-test 429s | tested | fails open by choice |
| Security: authN/Z, RBAC, multi-tenancy, RLS (7) | JWT/OIDC, roles, RLS | `api/auth.py`, migration 0001 | RLS + RBAC tests | tested | defence in depth: app scope + RLS |
| Audit logging | hash chain, append-only grants | `services.audit` | tamper test | tested | |
| Secrets, threat model, dependency scanning | env/Secrets Manager; STRIDE; pip-audit/npm audit/bandit | `docs/guides/security-threat-model.md`, CI | scans run (Starlette CVE fixed) | implemented | |
| Observability: logs, metrics, tracing, SLOs, alerts (5) | structlog JSON, Prometheus, OTel, alert rules | `observability/*`, `infra/monitoring` | API + worker metrics scraped by Prometheus and Grafana dashboard provisioned (verified in Compose); alert rules load | tested | |
| Cost & latency tracking | `llm_calls`, dashboards, bench | `routers/ai.py:/llm/usage` | bench report | implemented | |
| Docker / Compose (5) | Dockerfiles, compose | `backend/Dockerfile`, `docker-compose.yml` | images built; full stack run healthy; E2E against containers; Trivy image scan | tested | |
| CI/CD | GitHub Actions: lint, scan, test, eval gate, build, Trivy; OIDC deploy | `.github/workflows` | not executed on GitHub | implemented | |
| IaC Terraform, AWS | VPC, ECS, RDS, Redis, ALB, secrets, autoscaling, rollback | `infra/terraform/aws` | `terraform validate` + `terraform test` (mocked providers, security assertions) + Trivy config | tested (not applied to AWS) | |
| Kubernetes (where justified) | Meridian overlay, HPA, NetworkPolicy | `infra/k8s` | Trivy config scan (read-only root FS, non-root) | implemented (not applied) | justified only by customer standard |
| Release mgmt across environments (3) | dev/staging/prod tfvars, gated prod deploy | `envs/*.tfvars`, `deploy.yml` | — | implemented | |
| Turning field work into product (6) | manifest + adapter registry | `tenancy/manifest.py` | two tenants run on one codebase | tested | Meridian = config + 2 adapters |
| Regulated-industry awareness (3) | GxP-style controls, no certification claims | threat model | — | implemented | |
| Large-scale data (2) | partitioning plan, ingestion 12.7k rows/s | bench report | bench | partially (plan) | |
| Load testing | locust | `bench/locustfile.py` | p95 34 ms @ 40 rps | tested | |

## Gaps & supplementary exercises
| Gap | Why it matters for FDE roles | Exercise |
|---|---|---|
| Real LLM evaluation | every AI-company FDE ships with real models | Get an API key, run `make evals` with Anthropic; compare extraction recall/cost to local; write a 1-page memo |
| Real cloud deploy | customers ask "have you deployed this?" | Apply `envs/dev.tfvars` in a personal AWS account for 2 hours, screenshot, destroy; log the cost |
| Multi-agent / agent frameworks | common in postings (LangGraph) | Build a LangGraph "investigation assistant" that only uses the MCP read tools; evaluate tool-call accuracy |
| Warehouse integration (Snowflake/Databricks) | appears in Hebbia/Databricks postings | Add a nightly export of cases/ledger to DuckDB/Parquet and a dbt model for QA KPIs |
| Live coding fluency | interview loops | Re-implement `detect_segments` and `mean_kinetic_temperature` from scratch in 30 minutes |
