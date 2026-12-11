# Problem discovery & selection

## Candidate problems (10)

Scores 1–5 (5 best). “Originality” reflects the competitive scan in `competitive-analysis.md`; none scores 5 because close portfolio repos exist for every candidate we checked.

| # | Problem | Orig. | Demand | Impact | Depth | FDE cov. | Integr. cmplx | Data avail. | Deploy feas. | Demo | Interview | Solo feas. | **Total /55** |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | **Cold-chain temperature-excursion disposition (pharma/biologics)** | 3 | 4 | 5 | 5 | 5 | 5 | 3 | 4 | 5 | 5 | 4 | **48** |
| 2 | Vendor SLA service-credit recovery | 2 | 4 | 3 | 4 | 5 | 5 | 4 | 5 | 4 | 4 | 5 | 45 |
| 3 | Freight accessorial (detention/lumper) audit | 2 | 5 | 4 | 4 | 5 | 4 | 3 | 4 | 4 | 4 | 4 | 43 |
| 4 | Quote-to-cash revenue leakage | 2 | 4 | 4 | 3 | 4 | 4 | 4 | 5 | 3 | 4 | 5 | 42 |
| 5 | Supplier volume-rebate claim recovery | 4 | 3 | 4 | 3 | 4 | 4 | 2 | 4 | 3 | 3 | 4 | 38 |
| 6 | Field-service warranty cost recovery from component suppliers | 4 | 3 | 4 | 4 | 4 | 4 | 2 | 3 | 3 | 4 | 3 | 38 |
| 7 | Clinical-trial site invoice vs. protocol budget reconciliation | 4 | 3 | 3 | 4 | 4 | 4 | 2 | 3 | 3 | 3 | 3 | 36 |
| 8 | Utility/telecom bill audit for multi-site enterprises | 3 | 3 | 3 | 3 | 4 | 3 | 3 | 4 | 3 | 3 | 4 | 36 |
| 9 | Software licence true-up vs. entitlement reconciliation | 3 | 4 | 3 | 3 | 4 | 4 | 3 | 4 | 3 | 3 | 4 | 38 |
| 10 | Insurance subrogation opportunity detection | 4 | 3 | 4 | 4 | 3 | 3 | 1 | 3 | 3 | 3 | 3 | 34 |

## Why #1 wins (evidence-based reasoning)

- **AI is necessary but must be bounded.** Stability data lives in unstructured documents (extraction needs an LLM); sensor traces need ML to separate probe artifacts from real product exposure; but the disposition itself must be deterministic and signed by a qualified person. This is exactly the “traditional software + AI + deterministic workflow + human” mix the brief asks for.
- **Real operational mess.** Logger data arrives late (USB loggers are read on arrival), multiple loggers per shipment disagree, clocks drift, units and time zones differ per customer, and an excursion's significance depends on the *cumulative* history of the batch across legs.
- **Heterogeneous systems.** Logger cloud API, ERP batch status (legacy SOAP/XML in many sites), QMS deviation records, TMS file drops, chat.
- **Measurable outcomes.** Product written off unnecessarily, time from arrival to disposition, deviation backlog, missed-excursion rate.
- **Interview value.** Safety-critical HITL, event-time processing, ML baselines, and a strong multi-tenant story.

Risks accepted: (1) domain correctness — every product stability figure in this repo is **simulated** and must never be used for real decisions; (2) close portfolio overlaps exist (PharmaColdOps, ColdGuard) — we differentiate on multi-leg budget ledger, late-data handling, integrations and multi-tenant deployability, and we state the overlap openly.
