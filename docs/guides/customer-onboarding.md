# Customer onboarding guide (FDE playbook)

Onboarding a new customer is configuration plus, at most, one adapter. Meridian (simulated) needed a CSV-drop source, an OrderHub ERP adapter and a Jira adapter, all registered by name. **No core code changed.**

## Week 0 — discovery checklist
- Lanes, products, legs per batch, logger vendor(s), sampling interval, units, timestamp format.
- Who may disposition (roles), and does QA accept auto-release of anything? (Northwind: no; Meridian: minor only.)
- Systems of record: ERP batch status, quality records, chat; their auth and change windows.
- Data residency / LLM policy (cloud allowed? redaction? on-prem only?).
- Success criteria, written down before building (see engagement doc).

## Day 1–3 — configure
1. Copy `tenants/northwind.yaml` → `tenants/<slug>.yaml`. Set `ingestion` (source adapter, unit, `timestamp_mode`, `column_map`, `sample_interval_minutes`, `max_gap_minutes`, `late_data_grace_minutes`).
2. Set `rules` (auto-release policy, MKT rule, artifact threshold) and `actions` (adapter per target, enable/disable).
3. Set `llm.allowed_providers` (local is always appended as the last fallback), `redact_pii`, `daily_budget_usd`; and `features`.
4. Startup validates the manifest with Pydantic. A typo fails fast.

## Day 3–5 — connect & dry-run
- New source or target system? Implement one class in `kelvin/ingestion/adapters.py` or `kelvin/integrations/adapters.py`, register it in `SOURCES`/`ADAPTERS`, and add a contract test against a mock of the customer's documented API.
- Load master data (products, batches) and a historical export; run `python -m kelvin.seed --tenant <slug>`.
- Upload stability documents → AI extraction → **a QA approver who did not request the extraction approves** (four-eyes is enforced).
- Replay history: `python -m kelvin.worker --drain`; check `/api/v1/dashboard` data-quality rejects and review a sample of rejected rows with the customer.

## Go-live gate (per tenant)
- `python -m evals.run_evals` with the customer's labelled historical decisions as gold → `evals/gate.py` must pass: **0 unsafe releases**, ≥95% agreement, unnecessary holds ≤50% of threshold-only.
- The Meridian v1 model regression was caught exactly here (see evaluation report).
- Security review: threat model walkthrough, RLS test evidence, pen-test scope agreed.

## Roles & first-week training
| Role | Can | Training |
|---|---|---|
| qa_approver | decide cases, approve profiles | 45-min session: evidence screen, override justification, what grey (artifact) segments mean |
| logistics_analyst | read cases, live view | 20 min |
| auditor | read audit log, verify chain | 20 min |
| tenant_admin | flags, DLQ replay, reconciliation | 30 min + runbook |

## Handover
Runbook, learning guide, dashboards, alert routing to the customer's on-call, and a 30-day hypercare period with weekly eval reports.
