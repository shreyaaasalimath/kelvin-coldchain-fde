# Pitches, resume bullets, profile text

> Rule for every sentence below: it describes a **portfolio project with simulated customers**. Never present the engagement as paid work or the customers as real.

## 30-second elevator pitch
"I built Kelvin, a platform that helps pharma quality teams decide whether a shipment that got too warm or froze is still safe to use. The hard part isn't the AI. It's messy enterprise reality: logger data arrives late, sensors disagree, and the decision has to be written into SAP-style ERP and quality systems with a full audit trail. I used an LLM only where it's safe, to read stability documents and draft reports, kept the decision deterministic with a human signing it, and deployed the same code for two simulated customers with completely different systems."

## 2-minute recruiter version
Add to the above: why it matters (a held batch of biologics can be worth millions, and both mistakes are costly: releasing damaged product is a patient-safety issue, destroying good product is pure waste); what you did (researched FDE postings, scanned 458 GitHub repos and found close portfolio overlaps, so you chose to differentiate on depth and deployability); what was measured (0 unsafe releases and 100% agreement with gold on synthetic data, ~15 points fewer shipments needing QA than rule-only systems, p95 34 ms API latency, 60 automated tests); and the story (the eval gate caught a model that failed on the second customer's 10-minute loggers, and you fixed it before "go-live").

## 5-minute technical walkthrough (outline)
1. Problem + constraints (30 s): late data, multiple loggers, cumulative budget, regulated decision.
2. Architecture (60 s): Postgres + Redis + API + worker; why no Kafka/Temporal (ADR-0001).
3. Decision path (90 s): watermark → segments → GBM artifact scores → budget ledger → reason codes → human → outbox.
4. AI safety (60 s): quote-grounded extraction (0/9 corrupted values accepted), groundedness checker, injection layers, LLM has no write tools.
5. Multi-tenant (30 s): manifests + adapters; RLS.
6. Evaluation (30 s): baselines, the v1→v2 regression, CI gate.

## 10-minute customer demo script
1. Dashboard (Dana, QA): open cases, value on hold, human-review rate. "Every number here comes from your data, simulated today."
2. Cases → the highest-value REJECT: the freeze. Show the chart, `ABSOLUTE_LIMIT_BREACH`, and that release is blocked by SOP.
3. A RELEASE_WITH_DEVIATION case with a grey artifact segment: explain the door-open spike, the probability, the remaining budget across legs.
4. Click "Draft with AI": point at the citations and the grounded badge. "It explains; it never decides."
5. Sign the decision → watch the write-back actions turn **sent** (ERP, QMS, Teams).
6. Integrations: inject an ERP outage (`/_control/faults`), decide another case, show retries → DLQ → replay → reconciliation.
7. Knowledge: ask "what happens if the product freezes?" → streamed, cited answer. Show that the restricted SOP is invisible to QA.
8. Live: in-transit shipment flagged AT RISK by the forecaster before it crosses 8 °C.
9. Sign in as Meridian: same product, °F CSVs, Jira and Slack, auto-release policy, on-prem LLM. "No fork."
10. Close: success criteria table, pilot plan, what we'd measure.

## 30-minute system design presentation (structure)
Requirements & SLOs → data model → ingestion & event time → decision engine → ML lifecycle → LLM layer & safety → integrations & failure handling → multi-tenancy & security → deployment (ECS vs on-prem k8s) → observability → scaling to 100 tenants → trade-offs and what you'd change. Use `docs/architecture/architecture.md` diagrams; keep a backup slide on each ADR.

## Resume bullets (truthful)
- Built **Kelvin**, a multi-tenant cold-chain excursion-disposition platform (FastAPI, PostgreSQL RLS, Redis, Next.js/TypeScript) that combines a deterministic rules engine, a gradient-boosting sensor-artifact classifier and quote-grounded LLM extraction, with a human sign-off on every release; 0 unsafe releases and 100% agreement with ground truth on 257 synthetic shipments.
- Designed an evaluation harness with golden datasets, baselines and a CI gate, which **caught a model regression on a second simulated customer's 10-minute loggers** (92% → 100% agreement after retraining across sampling intervals); classifier wrongly discounts 4/643 real excursions vs 45 for a heuristic baseline.
- Implemented 8 enterprise connectors (SOAP, OAuth2 REST, webhooks, SFTP CSV) with a transactional outbox, idempotency keys, exponential backoff, circuit breakers, a dead-letter queue and ERP reconciliation; async delivery was 9.8× faster than sequential under injected latency.
- Hardened LLM features against hallucination and prompt injection (quote grounding rejected 9/9 corrupted values; groundedness checker; PII redaction; read-only MCP server; models have no write tools); fixed dependency CVEs found by pip-audit and npm audit.
- Shipped Terraform (ECS Fargate, RDS, ElastiCache, ALB with auto-rollback), on-prem Kubernetes manifests, GitHub Actions CI and Prometheus SLO alerts; API sustained 40 req/s at 34 ms p95 under load testing with 60 automated tests and browser end-to-end tests against real Postgres and Redis.

## LinkedIn project description
**Kelvin: cold-chain excursion disposition (portfolio project, simulated customers).** When biologics go out of temperature range in transit, quality teams spend days deciding whether batches are safe. I built an end-to-end platform that ingests late, conflicting logger data, filters sensor artifacts with ML, applies cumulative stability budgets across every leg, and writes human-signed decisions back to ERP and quality systems. LLMs read stability documents and draft reports, but never make the decision. The same code was configured for two fictional customers with different systems, rules and AI policies. Python · FastAPI · PostgreSQL RLS · scikit-learn · Next.js · Terraform · MCP.

## GitHub repository description (≤350 chars)
Multi-tenant cold-chain temperature-excursion disposition platform: late-data watermarking, ML sensor-artifact filtering, cumulative stability budgets, quote-grounded LLM extraction, human-in-the-loop decisions, idempotent ERP/QMS write-back. FastAPI · Postgres RLS · Next.js · Terraform · MCP. All customer data simulated.
