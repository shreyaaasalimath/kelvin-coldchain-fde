# Competitive landscape & opportunity-gap analysis

## Method

1. **Breadth (verified metadata):** 47 GitHub search queries via the GitHub REST API across 30+ categories (agents, RAG/GraphRAG, evals, observability, HITL, guardrails, integration platforms, durable workflows, billing/recon, freight audit, SLA credits, cold chain, MKT calculators, GxP). Result: **458 unique non-archived repositories** with stars, last-push date, license and language — see [`repository-landscape.md`](repository-landscape.md) (generated, reproducible with `python research_data/build_landscape.py`).
2. **Depth (README reads):** 26 repositories whose descriptions were closest to candidate problem statements were read at README level and keyword-checked for capabilities. Deeper code review was **not** performed; capability notes below say “README claims” for that reason.
3. **Commercial / market evidence:** vendor pages and public reports (Loop, nShift, DOT OIG, ATRI) — used only to establish that a problem is real and paid for.

### Labels used in this document
- **Verified** — observed directly in API metadata or a README we read.
- **Assumption** — reasonable belief not directly checked.
- **Hypothesis** — something this project bets on and tries to demonstrate.

## Headline finding (verified)

Every enterprise-operations domain we examined already had several small (0–25 star) portfolio repos created in 2026 that describe the same pattern: *LLM extracts terms from a document → deterministic code computes → a human approves*. Examples:

| Domain considered | Closest repos (README read) | Overlap |
|---|---|---|
| Revenue leakage / quote-to-cash recon | natehsu4517/qtc-reconciliation, rohan-s-atl/recona, ProjectUA-org/RevRec, pavanpolaki2122/REVENUE_LEAKAGE_DETECTION | contract-vs-billing reconciliation |
| Freight invoice / accessorial audit | danielmchristian/dcmai-freight-recovery (Claude extraction, deterministic money math, HITL, RLS multi-tenant), derekwden-droid/freight_audit, nextgenaiautomations16-alt/loadaudit-ai, PerryLink/dsh-freight-audit | very high |
| Vendor SLA service-credit recovery | abdulm5/refund-shark (“models read; code decides”, quoted clauses, claim drafts), valentinarodrigues/contract-compliance-monitor (LLM SLA parsing + IsolationForest) | very high |
| Cold-chain excursion disposition | Frostash030612/PharmaColdOps (release/quarantine/retest/scrap recommendations, WHO/GDP/ICH framing), Santhosh-zeta/ColdGuard (kinetic-Bayesian potency), Muedi-M/ColdTrace (RF model, sensor drift), ORTEGAsergio98/frigil (autonomous incident agent, human disposition), Hafeez-ahamad/FrostOps (policy-bounded autonomy, MCP) | high on the core idea |

**Conclusion (verified for the sample, not the whole internet):** a domain-level “nobody has done this” claim is not available in any of these spaces. Differentiation has to come from *depth and deployability*, and we say so plainly rather than overclaiming.

Commercial context (verified from vendor pages): AI-native freight audit is a funded commercial category (Loop markets automated audit of ~99% of invoices); cold-chain monitoring vendors (Sensitech, Controlant, etc. — assumption: we did not review their pages) sell logger platforms. Kelvin is positioned as *what an FDE builds on top of a customer's existing stack*, not as a competitor to these vendors.

## Gap analysis for the selected domain (cold-chain excursion disposition)

Capabilities checked against the five closest cold-chain repos (README-level, keyword + skim):

| Capability | PharmaColdOps | ColdGuard | ColdTrace | frigil | FrostOps | **Kelvin (this project)** |
|---|---|---|---|---|---|---|
| Disposition recommendation w/ human sign-off | ✔ | ✔ (use/investigate/discard) | partial | ✔ | ✔ | ✔ |
| MKT / kinetic modelling | ✔ | ✔ | — | — | — | ✔ (MKT + cumulative stability budget) |
| **Cumulative stability budget across multi-leg chain of custody** | README unclear | — | — | — | — | ✔ (ledger per batch across legs) |
| **Late / out-of-order logger data with event-time watermark** | — | — | partial (README mentions late) | ✔ keyword | ✔ keyword | ✔ (case stays open until watermark passes; re-assessment on late data) |
| **Sensor-artifact vs true-excursion ML with measured baseline** | — | Bayesian | RF (drift) | — | — | ✔ (GBM vs threshold baseline, reported) |
| Write-back to ERP + QMS + chat via idempotent outbox, DLQ, circuit breaker | QMS keyword | — | — | simulated ticket | — | ✔ (3 heterogeneous mock systems with documented contracts) |
| Prompt-injection defence on untrusted shipment notes | — | — | ✔ keyword | ✔ keyword | — | ✔ (spotlighting + detector + no write tools for LLM; tested) |
| **Same core deployed for 2 customers via declarative tenant manifests** (different schemas, units, time zones, connectors, model policy) | — | — | — | — | — | ✔ (hypothesis: this is the main differentiator) |
| Per-tenant go-live eval gate | — | — | — | — | — | ✔ |
| Postgres RLS tenant isolation tested | — | — | — | — | — | ✔ |

Columns for other repos reflect only what their READMEs state; absence means “not seen in README”, not “not implemented”.

## Representative repositories by category (curated; full list in landscape)

| Repo | Problem / users | Strengths (README) | Limitations / missing (vs. our need) | License | Last push |
|---|---|---|---|---|---|
| getlago/lago | usage-based billing | mature metering API | billing system, not audit | AGPL-3.0 | 2026-12-05 |
| OpenRefine/OpenRefine | messy-data cleanup | reconciliation services | no AI decisioning | BSD-3 | 2026-12-05 |
| TwiN/gatus | status page + monitoring | alerting | monitoring only | Apache-2.0 | 2026-12-02 |
| Justin0504/Aegis | runtime policy for agents, HITL approvals, audit trail | governance layer | horizontal, no domain | MIT | 2026-10-31 |
| fastagent-sh/fastagent | durable TS agents w/ HITL | durable execution | framework only | MIT | 2026-12-04 |
| midday-ai/midday | invoicing + file reconciliation | polished product | SMB finance, not ops | AGPL-3.0 | 2026-06-13 |
| zelti/mkt | MKT as Postgres aggregate | correct formula | calculator only | GPL-3.0 | 2017-11-10 |
| Frostash030612/PharmaColdOps | excursion disposition | GDP/ICH grounding, docker demo | single-tenant (README), no write-back integrations seen | none | 2026-10-24 |
| Santhosh-zeta/ColdGuard | vaccine potency estimation | kinetic-Bayesian model, CI | no enterprise integration | MIT | 2026-12-05 |
| Hafeez-ahamad/FrostOps | reefer fleet SOP autonomy | policy-bounded autonomy, MCP | fleet ops, not QA disposition | none | 2026-10-31 |
| danielmchristian/dcmai-freight-recovery | broker accessorial recovery | strongest pattern match; RLS, evidence packs | different domain | private/none | — |
| abdulm5/refund-shark | SLA service-credit recovery | rigorous “quote every field” extraction | different domain | none | 2026-11 |
| amitshekhariitbhu/forward-deployed-engineer-roadmap | FDE learning | popular roadmap (1.2k★) | not a project | Apache-2.0 | 2026-12-05 |

No code from any of these repositories was copied. Dependencies are standard OSS libraries listed in `backend/requirements.txt` and `frontend/package.json`.

## Hypotheses this project tests

- **H1:** A deterministic disposition engine fed by an ML artifact filter produces fewer false quarantines than threshold-only rules, without increasing missed true excursions. *(measured in `docs/reports/evaluation-report.md`)*
- **H2:** Hybrid BM25 + dense retrieval beats keyword-only retrieval on the SOP/stability corpus. *(measured)*
- **H3:** Onboarding a second customer with different schemas/units/connectors needs configuration + one adapter, not a fork. *(demonstrated: tenant B manifest + adapter; diff size reported)*
