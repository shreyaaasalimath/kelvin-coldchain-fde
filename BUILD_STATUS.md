# BUILD_STATUS

Resume point for future sessions. Last updated 2026-12-10.

## Environment facts (build sandbox)
- Python 3.13, Node 22, Postgres 16 (local cluster), Redis 7: used for real in all tests and benchmarks.
- Docker Hub and releases.hashicorp.com were allowed on 2026-12-10 → images built, full Compose stack run, Terraform 1.17.3 installed (checksum verified). The Debian package mirror stays blocked (see setup guide sandbox note).
- No LLM API keys → hosted-provider code paths are untested against real endpoints; all results use the deterministic local provider.
- Headless screenshots: system Chrome driven by Playwright (`scripts/screenshots.py`).

## Slices
| # | Slice | Status |
|---|---|---|
| 0 | Research, engagement, architecture docs | done |
| 1 | Tenancy, synthetic data, ingestion, domain engine, assessment, cases API | done |
| 2 | Decisions, outbox, 6 connectors, mock enterprise, reconciliation | done |
| 3 | ML: artifact classifier (v2), forecaster, drift | done (v1 regression documented) |
| 4 | AI: providers/router, extraction, narrative, injection defence, retrieval, copilot, MCP | done |
| 5 | Frontend (10 pages, SSE, approvals) | done; production build passes |
| 6 | Observability, infra (Compose/Terraform/k8s), CI, evals, benchmarks, load test | done (infra unexecuted) |
| 7 | Docs, interview prep, learning guide, skill matrix | done |
| 8 | Session 2: per-request flag overrides, Next 16 upgrade, browser E2E in CI | done |
| 9 | Session 3: Docker build + Compose run, Terraform validate/test, Trivy scans, hardening | done |

## Verification record (final)
| Check | Result |
|---|---|
| `pytest` (real Postgres + Redis) | **73 passed**, no warnings (58 in the clean-copy run of 2026-12-06; flag, regression and config-safety tests added 2026-12-10 to 12-12) |
| Browser E2E (`pytest e2e`, Playwright + Chrome) | **7 passed** against the running stack (2 added 2026-12-12: live stream authenticates by header; API rejects tokens in URLs) |
| `ruff`, `bandit -ll`, `mypy`, `alembic check`, frontend `eslint` (Next.js rules) | clean (mypy added as a CI gate 2026-12-11 after fixing 31 type errors, two of which were real edge-case bugs) |
| `pip-audit` | no known vulnerabilities (after FastAPI 0.165.2 / Starlette 1.10.0 upgrade) |
| `npm audit --omit=dev` | **0 vulnerabilities** after upgrading to Next 16.5.1 / React 19.3.1 |
| `tsc --noEmit`, `next build` | pass (main tree and clean copy) |
| Eval harness + gate | PASS; clean-copy rerun reproduces every number exactly (after fixing retrieval tie-break nondeterminism) |
| Benchmarks / load test | `docs/reports/bench_results.json` |
| Docker Compose (from empty volumes) | all services healthy; 2 workers; evals identical in containers; 5/5 E2E against containers |
| Terraform | init, fmt, validate, `terraform test` (3 runs, mocked providers) pass; no `apply` |
| Trivy | IaC 0 high/critical (1 annotated accepted risk); web image 0; API image 9 Debian OS packages, patched by `apt-get upgrade` in a normal build (mirror blocked here) |
| GitHub Actions (first runs on GitHub, 2026-12-11) | all 6 jobs green: backend (lint, bandit, pip-audit, 60 tests, eval gate), frontend, infra (Terraform validate/test + Trivy config), e2e (5 browser tests), images (both images built incl. `apt-get upgrade`, Trivy: 0 fixable high/critical) |
| Screenshots | `docs/screenshots/` (01–11) from the running app |

## How to resume
```
su postgres -c "psql -f infra/db/bootstrap.sql"; cd backend; alembic upgrade head
python scripts/generate_data.py && python -m kelvin.ml.train && python -m kelvin.seed --reset
(cd .. && uvicorn mock_enterprise.app:app --port 9100 &) ; python -m kelvin.worker --drain ; python -m evals.run_evals
```

## Known issues
- Untested: hosted LLMs, `terraform apply` to real AWS, k8s apply.
- Shipments with no confirmed arrival appear on the Live page as in transit (correct per TMS data, but can confuse demos).
