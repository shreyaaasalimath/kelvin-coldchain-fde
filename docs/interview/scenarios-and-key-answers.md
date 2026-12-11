# Customer, behavioural & debugging scenarios + key answers

Answer frame for every scenario: **clarify → contain/decide → communicate → follow up**, and say which artefact in Kelvin supports you. Be explicit that the engagement is simulated.

## Key questions (prepared answers)
- **Why this problem?** It combines everything an FDE meets: fragmented systems, unreliable data, a regulated human decision and measurable money. I also checked GitHub and found that "LLM reads, code decides" projects already exist in several domains, so I competed on depth and deployability rather than novelty.
- **Why does it need AI?** Two parts genuinely do: reading stability documents written in varied prose, and separating sensor artifacts from real exposure. Thresholds alone created 21 and 16 unnecessary holds in the evals.
- **Why not just traditional software?** Most of it *is* traditional software, on purpose. The disposition is a deterministic function; AI sits only where rules can't scale (documents) or can't see patterns (sensor physics).
- **Hardest engineering challenge?** Event-time correctness: deciding *when* you have enough data (watermark + coverage), not double-counting budget across re-assessments (ledger commit at decision plus a unique constraint), and handling data that arrives after a decision.
- **How did you evaluate it?** Golden ground truth from the generator, an oracle using the same engine with perfect artifact knowledge, two baselines, safety metrics (unsafe releases) alongside accuracy, and a per-tenant CI gate. It caught a real regression.
- **How would you deploy into existing infrastructure?** Adapters per system behind a canonical action model; outbox for write-back; read-only first (shadow mode), then holds, then decisions. ECS for a cloud customer, kustomize on their cluster for on-prem.
- **Unreliable enterprise data?** Data contracts, a rejected-rows table reviewed with the customer, dedupe, plausibility and window checks, watermarks, and reconciliation against systems of record.
- **100 enterprise customers?** Manifests + adapter registry, RLS, per-tenant budgets and rate limits, partitioned readings, pgvector, autoscaled stateless API, horizontally scaled workers, per-tenant eval gates in CI.
- **AI-generated action is wrong?** AI can't act. A wrong *draft* is caught by grounding checks or the reviewer. A wrong *decision* is contained in the ERP, traced through the audit log (model and profile versions), corrected with a new profile version, and added to the golden set.
- **Production outage?** Follow the runbook: severity, containment, the integrations page, DLQ and replay, reconciliation, post-incident review.
- **Strict security requirements?** The Meridian setup: on-prem, no external LLM, NetworkPolicy default-deny, OIDC, RLS; plus physical isolation via a dedicated stack, if the contract requires it.
- **Measurable value?** Measured: ~15-point reduction in shipments needing QA vs rules, 0 unsafe releases, minutes not days to a recommendation. Simulated (to be measured in a pilot): QA hours, write-offs avoided, working capital.

## 30 scenarios
**Customer & stakeholder**
1. *QA head says "no AI decides anything."* Agree. Show that the decision is deterministic and signed by QA; AI only drafts. Turn auto-release off for them.
2. *Supply chain wants auto-release; QA refuses.* Make it a per-tenant flag with a narrow, measurable policy; pilot it at the customer that accepts it; report false-release risk from the evals.
3. *IT allows only SOAP with a weekly change window.* Build the adapter against their WSDL, batch-friendly; holds go via the outbox and wait for the window when needed; reconciliation catches drift.
4. *InfoSec bans sending data to external LLMs.* Switch the manifest to `[ollama, local]`; show NetworkPolicy and redaction; quantify the extraction recall trade-off with the eval harness.
5. *Customer asks for a feature that bypasses the audit trail ("just let admins edit decisions").* Decline. Offer a correcting deviation flow that is itself audited; explain the inspection risk.
6. *Executive wants an ROI number next week.* Give measured engineering numbers plus a clearly labelled simulated projection, and propose pilot metrics to replace the projection.
7. *Stakeholders disagree on success criteria.* Write them down pre-build (engagement doc), get sign-off, and track them on the dashboard.
8. *The logger vendor changes its CSV format mid-pilot.* Rejected-rows spike alert → update `column_map` → replay the files → add a contract test.
9. *Customer data turns out far messier than promised.* Show the data-quality report and agree on fixes upstream; don't silently clean.
10. *Customer wants a demo tomorrow, but the integration isn't ready.* Demo against the mock with labelled simulated systems; be explicit about what is real.
11. *A pilot user ignores recommendations (high override rate).* Review overrides together; either the model or profile is wrong (fix and add to gold) or training is needed.
12. *Customer asks "has this been validated for GxP?"* No. Explain which controls support their CSV process and that validation is theirs, not ours to claim.
13. *Sales over-promised OCR for scanned PDFs.* Reset expectations: it's on the roadmap with the same grounding gate; offer a manual upload path meanwhile.
14. *Two customers want conflicting product behaviour.* Solve it with configuration in the manifest, not a fork; push back if it would need tenant-specific `if`s in core code.
15. *Handover to the customer's team.* Runbook, learning guide, dashboards, alert routing, 30-day hypercare with weekly eval reports.

**Production debugging**
16. *Cases stuck in AWAITING_DATA.* Check the watermark and coverage; confirm the arrival time in the TMS; look at `late_data_grace_minutes`.
17. *ERP writes failing with 401.* The QMS/ERP secret was rotated → update Secrets Manager → replay the DLQ → reconcile.
18. *Duplicate deviations in the QMS.* Check idempotency-key propagation; check whether the downstream honours the key; the test suite covers Kelvin's side.
19. *Model suddenly discounts more segments.* PSI drift alert → compare feature distributions (a new logger type? a sampling change?) → shadow-retrain → eval gate.
20. *Latency p95 spiked after a release.* Check the slow-query log on case detail; the rollback is an immutable image tag; add the index or cache.
21. *A batch was released in the ERP but Kelvin says hold.* Reconciliation mismatch → contain in the ERP → find out who changed it (their audit) → process fix.
22. *Worker CPU at 100%, jobs piling up.* Scale workers horizontally (safe with SKIP LOCKED); check for a hot tenant flooding readings; apply per-tenant rate limits.
23. *LLM provider outage during an audit week.* Router falls back automatically; drafts degrade to the local provider; decisions unaffected; communicate proactively.
24. *Audit verification fails.* Treat it as SEV1: someone with owner DB access modified rows; preserve evidence and involve security.
25. *SSE "offline" for one customer.* Their proxy buffers `text/event-stream`; whitelist it or fall back to polling.

**Behavioural**
26. *Tell me about a mistake.* Shipping model v1 without testing the 10-minute sampling case. The gate caught it before go-live; I changed the training to physical units and made the gate per-tenant.
27. *A time you pushed back.* Refusing an LLM-decides architecture even though it would have demoed better.
28. *Ambiguity.* Picking a domain after finding overlaps everywhere. I wrote down evaluation criteria and chose on evidence, not novelty.
29. *Learning something fast.* Pharma stability budgets and MKT: I implemented the formula, then proved it with property tests (constant trace → MKT equals the temperature).
30. *Saying no to a customer.* The "edit decisions" request (scenario 5): offer an audited correction instead.
