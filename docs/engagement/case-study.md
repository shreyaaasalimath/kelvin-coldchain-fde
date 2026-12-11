# Case study — Northwind Biologics pilot (SIMULATED)

> **Entirely simulated.** No real customer, deployment or outcome. Engineering numbers are measured on synthetic data; business outcomes are not measured.

**Situation.** Excursion disposition took a median of 4.5 days (simulated baseline) of manual logger downloads, spreadsheets and email threads. The cumulative time out of range across legs was tracked by hand.

**What was built.** Kelvin ingests logger data (REST pages and late CSV drops), waits for late data with an event-time watermark, filters sensor artifacts with an ML model, applies the approved stability budget across all legs, recommends a disposition, and writes the signed decision back to ERP, QMS and Teams.

**Key decisions.** LLMs only for extraction and drafts, never for the decision (QA's non-negotiable). No auto-release for Northwind; Meridian got a narrow auto-release policy behind a feature flag. Postgres outbox instead of a message broker (IT did not want to run another cluster).

**Measured on synthetic golden data.** 0 unsafe releases; 100% agreement with gold on both tenants after the v2 retrain; ~14–15 percentage points fewer shipments routed to QA than threshold-only rules; p95 API latency 34 ms at 40 req/s.

**What went wrong.** The first model, trained on 5-minute data, over-held 8 Meridian shipments (10-minute loggers). The per-tenant eval gate caught it before go-live. Fixed by retraining across sampling intervals; the gate is now in CI.

**What we'd measure in a real pilot.** Arrival-to-disposition time, QA hours per case, override rate, write-offs avoided, reconciliation mismatches.
