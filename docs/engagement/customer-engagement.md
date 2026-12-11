# Simulated customer engagement

> **SIMULATED.** Northwind Biologics and Meridian Specialty Pharmacy are fictional. All people, systems, numbers, interviews and outcomes in this document are invented for a portfolio exercise and are not professional experience.

## Customer 1 — Northwind Biologics (simulated)

Mid-size monoclonal-antibody manufacturer. Two fill/finish sites (Raleigh NC, Cork IE), one 3PL distribution centre, ~40 lanes, ~1,500 temperature-controlled shipments/year, all 2–8 °C.

**Existing infrastructure (simulated):** SAP ECC-style ERP exposing a SOAP interface for batch status (legacy, owned by a separate IT team, change window weekly); Veeva-style QMS with an OAuth2 REST API; logger cloud from the logger vendor (REST, paginated, rate-limited to 60 req/min); Microsoft Teams; AWS account managed by central IT with strict egress controls.

**Current process (from discovery):** When a shipment arrives the receiving clerk downloads the USB logger, emails a PDF to QA. A QA specialist opens the stability report (Word/PDF in SharePoint), adds up time out of range by hand in Excel, checks earlier legs of the same batch in email threads, then opens a QMS deviation and asks ERP support to change batch status. Median arrival-to-disposition time reported by QA: 4.5 working days (simulated). Batches sit in quarantine meanwhile.

### Stakeholder interviews (simulated, condensed)

| Stakeholder | Wants | Fears | Conflict |
|---|---|---|---|
| Dana Okafor, Head of QA | Faster disposition; every decision traceable for inspectors | An AI “deciding” product release | Will not accept auto-release of anything |
| Priya Raman, Director Supply Chain | Batches out of quarantine faster; fewer write-offs | QA bottleneck | Wants auto-release of trivial excursions → conflicts with QA |
| Marcus Lee, IT Integration Lead | No direct DB access to SAP; change through approved interface only | Another fragile point-to-point integration | Only SOAP; weekly change window |
| Helena Brandt, InfoSec | No PHI/PII to external LLMs; vendor risk review | Prompt injection; data residency | Restricts LLM use to redacted data, US region |
| Tom Alvarez, Finance | Measurable write-off reduction | Paying for another platform | Budget for pilot only |

**Resolution of the main conflict:** auto-release is a per-tenant feature flag, **off** for Northwind. Instead the system produces a complete pre-assessed evidence pack so QA approval takes minutes, not days. (Meridian, below, turns the flag on for narrowly defined minor excursions.)

### Requirements (business)
1. Every arrived shipment assessed within 15 minutes of logger data becoming complete.
2. Cumulative time-out-of-range tracked per batch across all legs.
3. QA approves or rejects every non-trivial disposition; decision written back to ERP and QMS without re-keying.
4. Full audit trail; no decision without cited evidence.
5. No unredacted personal data leaves the tenant boundary.

### Success criteria — defined before implementation

| Metric | Baseline (simulated) | Pilot target | How measured in this repo |
|---|---|---|---|
| Arrival→recommendation latency | 4.5 days | < 15 min after watermark | `case.assessed_at - watermark_at` (measured in e2e/bench) |
| Missed true excursions (false release) | unknown | **0** on golden set | eval harness, gold labels |
| False quarantine rate (artifact treated as real) | high (manual) | ≤ 50% of threshold-only baseline | eval harness |
| Disposition agreement with gold | — | ≥ 95% | eval harness |
| ERP/QMS write-back success (incl. retries) | manual | ≥ 99.5%, 0 duplicates | outbox metrics + idempotency tests |
| Extraction field accuracy (stability profiles) | manual | ≥ 95% or abstain | eval harness |

Business metrics (write-offs avoided, QA hours) are **simulated projections** and never mixed with measured engineering results.

## Customer 2 — Meridian Specialty Pharmacy Network (simulated)

Regional distributor of specialty drugs to 60 pharmacies. Different everything:

| Dimension | Northwind | Meridian |
|---|---|---|
| Logger data | Logger cloud REST, JSON, °C, UTC | SFTP CSV drops, °F, local time with offset, files arrive up to 24 h late, duplicates |
| ERP | SOAP batch status (SAP-like) | REST “OrderHub” lot holds |
| Quality system | QMS deviations (OAuth2) | Jira-style tickets |
| Chat | Teams | Slack |
| Business rules | No auto-release; MKT check on | Auto-release excursions < 20 min within budget if ML confidence ≥ 0.95 |
| LLM policy | Cloud LLM allowed (redacted) | On-prem only (Ollama) → falls back to deterministic local provider |
| Deployment | AWS (ECS Fargate, Terraform) | On-prem Kubernetes (kustomize overlay) |

## Lifecycle (16 stages) and artefacts in this repo

| # | Stage | What happened (simulated) | Artefact |
|---|---|---|---|
| 1 | Discovery | Mapped current process & pain | this doc |
| 2 | Stakeholder interviews | Table above | this doc |
| 3 | Business requirements | 5 requirements + success criteria | this doc |
| 4 | Infrastructure assessment | SOAP-only ERP, egress limits | `docs/architecture/architecture.md` §Constraints |
| 5 | Data & integration assessment | Late USB data, multi-logger disagreement, unit/tz chaos | `docs/engagement/data-assessment.md` |
| 6 | Feasibility | LLM only for extraction/narrative; decisions deterministic | ADR-0002 |
| 7 | Proof of concept | Offline replay of 60 days of synthetic history | `backend/evals/run_evals.py` (replays the synthetic history through the pipeline), eval report |
| 8 | Architecture proposal | Diagrams + ADRs | `docs/architecture/` |
| 9 | Security & compliance review | Threat model, RLS, redaction | `docs/guides/security-threat-model.md` |
| 10 | Pilot | Tenant `northwind` on synthetic data | `tenants/northwind.yaml` |
| 11 | Production deployment | Compose locally; Terraform AWS (unapplied) | `infra/` |
| 12 | User onboarding | Role guide | `docs/guides/customer-onboarding.md` |
| 13 | Monitoring & incident response | Metrics, alerts, runbook | `infra/monitoring/`, `docs/guides/incident-runbook.md` |
| 14 | Feedback collection | QA overrides stored and reported | `case.decision != case.recommendation` metric |
| 15 | Continuous improvement | Changed business rule mid-pilot (see below) | `tests/test_rule_change.py` |
| 16 | Handover | Runbooks, learning guide | `docs/learning/` |

**Changing requirement (simulated, week 3):** Northwind QA decided the MKT check should use the product-specific activation energy from the stability report rather than the 83.144 kJ/mol default. Implemented as a stability-profile field with fallback; covered by a test showing re-assessment changes the outcome for an affected case.
