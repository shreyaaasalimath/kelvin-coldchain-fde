# ❄ Kelvin — cold-chain excursion disposition, deployed like an FDE would

[![ci](https://github.com/shreyaaasalimath/kelvin-coldchain-fde/actions/workflows/ci.yml/badge.svg)](https://github.com/shreyaaasalimath/kelvin-coldchain-fde/actions/workflows/ci.yml)

**When a temperature-sensitive biologic warms up or freezes in transit, someone has to decide whether the batch is still safe.** Today that decision takes days: logger files arrive late, multiple loggers disagree, the time-out-of-range "budget" is cumulative across every leg of the batch's journey, and the answer has to be written back into ERP and quality systems by hand.

Kelvin turns that into minutes with a design that inspectors can audit:

- **Deterministic decisions, AI where it helps.** An LLM extracts stability budgets from documents (quote-grounded, abstains instead of guessing) and drafts deviation narratives (every sentence cited and checked). A gradient-boosting model separates sensor artifacts from real excursions. The *disposition* itself is a pure, reproducible function, and a **qualified human signs every release**.
- **Built for messy enterprise data.** Event-time watermarks for late USB logger uploads, multi-logger fusion, gap coverage, unit and time-zone normalisation, data contracts with a rejected-rows table, and a cumulative budget ledger per batch across legs.
- **Built to be deployed at more than one customer.** The same core runs two simulated customers with different schemas, units, source systems, ERP and quality tools, business rules, LLM policies and infrastructure, driven by declarative tenant manifests and adapters, not forks.

> **Portfolio project. All customers, people, products and data are SIMULATED.** Engineering results below are measured on synthetic data; business impact is not measured.

![Case detail](docs/screenshots/04-case-with-ai-draft.png)

## What it does (end to end)
1. **Ingest** logger readings from a paginated REST logger cloud (Northwind) or late, duplicated, °F/local-time CSV drops (Meridian), plus a signed push webhook.
2. **Wait for late data** (event-time watermark), then **assess**: detect excursions, score each logger segment with the artifact classifier, apply the approved stability profile and the batch's cumulative budget ledger, compute MKT, and produce a recommendation with reason codes.
3. **Safe actions run automatically** (precautionary ERP quality hold); **release or reject needs a QA approver** (RBAC, optimistic locking, override justification, idempotent submission).
4. **Write back** through a transactional outbox to SOAP ERP / REST ERP, QMS (OAuth2) / Jira, and Teams / Slack, with retries, circuit breakers, a dead-letter queue with replay, and ERP reconciliation.
5. **Explain**: evidence chart, ML probabilities, budget remaining, grounded AI narrative, permission-aware SOP copilot (streamed), hash-chained audit trail, and an MCP server with read-only tools.

## Measured results (synthetic data — see [evaluation report](docs/reports/evaluation-report.md))
| | Result |
|---|---|
| Unsafe releases vs gold (257 shipments, 2 tenants) | **0** |
| Agreement with gold | **100%** both tenants (v2 model); v1 regression on the 10-minute-logger tenant caught by the eval gate and fixed |
| Shipments needing QA vs threshold-only rules | **48% vs 63%** (Northwind), **45% vs 60%** (Meridian) |
| Real excursions wrongly discounted (held-out ML set) | GBM **4/643** vs agreement heuristic 45/643 |
| Hallucinated extraction values accepted | **0/9** (quote grounding) |
| Time-to-breach forecast MAE | **9.9 min** vs 22.3 min linear baseline |
| API under load (25 users) | 40 req/s, **p95 34 ms**, 0 errors |
| Tests | **73 passed** against real Postgres + Redis, **7 browser E2E** passed; CI eval gate PASS; 0 known dependency vulnerabilities |

## Architecture
```mermaid
flowchart LR
  LC[Logger cloud REST] & SFTP[(CSV drops)] & WH[Signed webhook] --> W
  W[Worker: Postgres job queue, watermark, assessment, outbox] --> PG[(Postgres + RLS)]
  API[FastAPI] --> PG
  WEB[Next.js] -- REST + SSE --> API
  W -- idempotent outbox --> ERP[SOAP ERP / OrderHub] & QMS[QMS / Jira] & CHAT[Teams / Slack]
  W & API --> R{LLM router} --> A[Anthropic] & O[OpenAI] & OL[Ollama] & L[Local deterministic]
  MCP[MCP server, read-only] --> PG
```
Details: [architecture](docs/architecture/architecture.md) · [ADRs](docs/architecture/adr/README.md) · [API](docs/guides/api.md) · [integrations](docs/guides/integrations.md)

## Quick start (verified path, no Docker)
```bash
psql -U postgres -f infra/db/bootstrap.sql
python -m venv .venv && . .venv/bin/activate && pip install -r backend/requirements-dev.txt
make data train seed
make mock & make worker & make api &      # :9100, worker, :8000
make web                                  # http://localhost:3000 → sign in as dana.qa@northwind
make test evals gate bench
make e2e                                  # browser tests against the running stack
```
Or the whole stack in containers: `docker compose up --build` (verified: all services healthy, E2E passing). AWS (Terraform/ECS) and on-prem Kubernetes: [setup & deployment](docs/guides/setup-and-deployment.md). Terraform is validated and plan-tested with mocked providers but has not been applied to a real AWS account.

## Two customers, one codebase
| | Northwind Biologics (sim.) | Meridian Specialty Pharmacy (sim.) |
|---|---|---|
| Source | Logger cloud REST, °C, UTC, 5-min | SFTP CSV, °F, local time, 10-min, files up to 24 h late |
| ERP / quality / chat | SAP-style SOAP / QMS OAuth2 / Teams | OrderHub REST / Jira / Slack |
| Rules | no auto-release; MKT rule on | auto-release minor (<20 min, ML ≥0.95) |
| LLM policy | cloud allowed, PII redacted, $25/day budget | on-prem only (Ollama) → local |
| Deployment | AWS ECS Fargate (Terraform) | on-prem Kubernetes (kustomize) |
All of it lives in [`tenants/*.yaml`](tenants/) plus registered adapters.

## What is real vs simulated
Real: all code paths shown above, Postgres RLS, Redis, the ML training/evaluation pipeline, the API, the UI, tests, benchmarks. **Simulated**: customers, data, enterprise systems (`mock_enterprise` with documented contracts and fault injection), business impact. **Verified**: Docker images and the Compose stack, Terraform validate + plan tests, Trivy scans. **Implemented but unverified**: hosted LLM calls, `terraform apply` to AWS, Kubernetes apply.

## Docs
[Job-market research](docs/research/job-market.md) · [Competitive analysis](docs/research/competitive-analysis.md) (458 repos) · [Problem selection](docs/research/problem-selection.md) · [Customer engagement (sim.)](docs/engagement/customer-engagement.md) · [Case study (sim.)](docs/engagement/case-study.md) · [Threat model](docs/guides/security-threat-model.md) · [Runbook](docs/guides/incident-runbook.md) · [Onboarding](docs/guides/customer-onboarding.md) · [Benchmarks](docs/reports/benchmark-report.md) · [Cost](docs/reports/cost-analysis.md) · [Roadmap & limitations](docs/roadmap-and-limitations.md) · [Learning guide](docs/learning/LEARNING_GUIDE.md) · [Interview prep](docs/interview/) · [FDE skill matrix](FDE_SKILL_MATRIX.md) · [Build status](BUILD_STATUS.md)

MIT licensed · see [CONTRIBUTING](CONTRIBUTING.md)
