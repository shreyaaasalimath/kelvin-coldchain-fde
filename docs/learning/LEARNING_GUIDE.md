# Learning guide — understand, rebuild and teach Kelvin

**How to use this guide:** read §0 first, then each module in order. For each one: read the analogy, open the file, run the listed command, then do the exercise *without* looking at the solution in the code. Budget about 2 weeks at 1–2 h/day.

## 0. The whole system in one story
A shipment of vials travels in a refrigerated truck with 2–3 thermometers ("loggers"). When it arrives, Kelvin collects the thermometer readings (they may trickle in late), works out whether the vials got too warm or cold, adds that to everything those vials experienced on earlier trucks (the "budget"), and recommends: release, release with a note, investigate, or destroy. A QA person signs. Kelvin then tells the warehouse system, the quality system and the team chat, and keeps trying until they all confirm.

Run it: `make data train seed`, then `make mock`, `make worker`, `make api`, `make web`. Sign in as `dana.qa@northwind`, open the most valuable REJECT case, and read every panel.

---

## 1. Tenant manifests — `kelvin/tenancy/manifest.py`, `tenants/*.yaml`
1. **What:** one YAML file per customer describing everything that differs between customers.
2. **Why:** FDE work means adapting one product to many customers without forking it.
3. **Internals:** Pydantic models validate the YAML at startup; `local` is forced to be the last LLM provider.
4. **Talks to:** every module asks `get_manifest(slug)` for units, rules, adapters and LLM policy.
5. **Failure:** invalid YAML → process refuses to start (fail fast). Unknown tenant in a token → 403.
6. **Debug:** `python -c "from kelvin.tenancy.manifest import all_manifests; print(all_manifests()['meridian'])"`.
7. **Modify:** add a field (e.g. `rules.max_legs`) to the model and the YAML, then use it in `disposition.py`.
8. **Interview line:** "Customer differences are data, not code. Meridian needed config plus two adapters, zero core changes."
*Analogy:* a restaurant franchise. Same kitchen and recipes; each location's manual says which supplier, which currency, what's on the menu.

## 2. Ingestion & data contracts — `kelvin/ingestion/*`, `workflow/assessment.ingest_rows`
1. **What:** pull or receive readings, map them to one canonical shape, reject bad rows with a reason, store them without duplicates.
2. **Why:** every customer's data is messy in a different way.
3. **Internals:** adapters yield raw rows → `apply_column_map` → `normalise()` (unit conversion, tz → UTC, plausibility) → window check against the shipment → `INSERT … ON CONFLICT DO NOTHING` → debounced `assess_shipment` job.
4. **Talks to:** logger cloud (HTTP), drop folder (files), webhook (API); writes `readings`, `rejected_readings`, `ingest_cursors`, `jobs`.
5. **Failure:** 429/5xx → retry with backoff; bad rows → rejected table; crash mid-page → cursor not advanced, so the page is re-read and deduped.
6. **Debug:** `SELECT reason, count(*) FROM rejected_readings GROUP BY 1;`
7. **Modify:** add a third source, e.g. an MQTT/IoT stream → new adapter class registered in `SOURCES`.
8. **Interview line:** "Bad data is never dropped silently. It's quarantined with a reason the customer can act on."
*Analogy:* a post office sorting room. Every letter gets the same envelope format; damaged letters go in a labelled bin, not the trash.

## 3. Deterministic engine — `kelvin/domain/*`
1. **What:** pure functions: segment detection, MKT, gaps, the budget, the recommendation.
2. **Why:** reproducible, explainable, cheap to test, inspector-friendly.
3. **Internals:** `detect_segments` (contiguous out-of-range runs) → `merge_overlapping` across loggers → worst-case non-discounted minutes per band → add prior ledger → rules in severity order → reason codes.
4. **Talks to:** called by `workflow/assessment.py` and by the eval harness. No I/O.
5. **Failure:** no profile → QUARANTINE with `NO_APPROVED_STABILITY_PROFILE`; never guesses.
6. **Debug:** write a 10-line test in `tests/test_domain.py` with a hand-made series.
7. **Modify:** add a rule, "more than N excursion events per leg → investigate", with a test first.
8. **Interview line:** "The engine is a pure function of inputs I can replay. That's what makes the AI parts safe to add."
*Analogy:* a referee with a rulebook. Cameras (ML) can help decide whether something was a foul, but the rulebook decides the penalty.

## 4. Machine learning — `kelvin/ml/*`
1. **What:** an artifact classifier (GBM), a time-to-breach forecaster (GBR), drift (PSI).
2. **Why:** thresholds can't tell a door-open spike from a real warming. The forecaster gives early warning in transit.
3. **Internals:** features per segment (rise/fall rate, agreement and correlation with other loggers, peak excess, duration). Trained on synthetic labelled traces; 30% held out; baselines compared; metadata includes the reference features for PSI.
4. **Talks to:** `make_artifact_scorer()` sets `artifact_probability` on segments inside `assess()`.
5. **Failure:** no model file → scorer `None` → nothing discounted (safe). Drift → PSI > 0.25 on the Evaluation page.
6. **Debug:** `python -m kelvin.ml.train` prints all metrics; look at `true_excursions_wrongly_discounted`.
7. **Modify:** add a feature (e.g. time of day, or position-in-pallet metadata); retrain; check the eval gate.
8. **Interview line:** "I chose the operating point for the cost asymmetry, and the gate caught a sampling-rate regression."
*Analogy:* a smoke detector that learned to ignore toast but never ignores fire.

## 5. AI layer — `kelvin/ai/*`
1. **What:** provider abstraction, router, versioned prompts, extraction, narrative, safety.
2. **Why:** documents vary in wording; QA wants a first-draft report. Both must be trustworthy.
3. **Internals:** `router.run` renders the prompt, checks the cache, walks the tenant's provider chain with breaker and timeout, and logs cost/latency to `llm_calls`. Extraction parses JSON → Pydantic → quote grounding → abstain. Narrative → `check_grounded`.
4. **Talks to:** Redis (cache, breaker), Postgres (`llm_calls`), retrieval (SOP excerpts).
5. **Failure:** provider down → next provider → local; bad output → abstain; injected text → withheld.
6. **Debug:** `SELECT purpose, provider, status, count(*) FROM llm_calls GROUP BY 1,2,3;`
7. **Modify:** add a new task (e.g. "summarise carrier reply email") with a new prompt file, a local implementation and a grounding check.
8. **Interview line:** "The model never has write tools; every output is a draft validated by code and a human."
*Analogy:* a junior analyst who must footnote every number with a page reference. If they can't, they leave the cell blank.

## 6. Retrieval — `kelvin/retrieval/index.py`
1. **What:** hybrid search over SOPs and stability docs with permissions and citations.
2. **Why:** grounding for the copilot and the narrative.
3. **Internals:** section-aware chunks → BM25 + LSA vectors → reciprocal-rank fusion → ACL filter → small rerank; the index is rebuilt when the corpus version changes.
4. **Talks to:** `chunks`, `documents`; used by narrative and `/ask`.
5. **Failure:** empty corpus → no sources → "I can't answer from the documents you have access to."
6. **Debug:** `POST /api/v1/search {"query": "...", "mode": "keyword"}` vs `"hybrid"`.
7. **Modify:** swap LSA for pgvector + a real embedding model behind the same interface; rerun the retrieval eval.
8. **Interview line:** "Permissions are enforced before retrieval results can reach a prompt."
*Analogy:* a librarian who only shows you shelves your badge opens.

## 7. Workflow, queue & worker — `kelvin/workflow/*`, `kelvin/worker.py`
1. **What:** durable jobs in Postgres, the case state machine, periodic scheduling.
2. **Why:** atomic with business writes; survives crashes; no extra infrastructure.
3. **Internals:** `enqueue` (dedupe key) → `lease` (`FOR UPDATE SKIP LOCKED`, lease timeout) → handler → `complete`/`fail` (backoff, dead after 5).
4. **Talks to:** every handler in `handlers.py`.
5. **Failure:** worker dies → lease expires → re-leased; DB down → exponential back-off loop.
6. **Debug:** `SELECT kind, status, count(*), max(last_error) FROM jobs GROUP BY 1,2;`
7. **Modify:** add a nightly job that exports KPIs to Parquet.
8. **Interview line:** "At-least-once delivery plus idempotent handlers gives exactly-once effects."
*Analogy:* a ticket rail in a kitchen. Cooks grab tickets; if a cook walks out, the ticket goes back on the rail after a timeout.

## 8. Integrations & outbox — `kelvin/integrations/*`, `mock_enterprise/app.py`
1. **What:** adapters for ERP/QMS/Jira/chat; outbox delivery; breaker; DLQ; reconciliation.
2. **Why:** write-back is where enterprise projects fail.
3. **Internals:** decision txn writes outbox rows → `deliver_due` sends concurrently (semaphore 8) → sent / retry / dead → case status recomputed.
4. **Talks to:** the mock enterprise service over HTTP; Redis for breaker state.
5. **Failure:** transient → backoff; permanent → DLQ; open circuit → skipped; replay after fix.
6. **Debug:** `curl localhost:9100/_control/state`; the Integrations page.
7. **Modify:** add a ServiceNow incident adapter for REJECT decisions.
8. **Interview line:** "Every message has an idempotency key, so retries can't create duplicate deviations."
*Analogy:* registered mail with tracking numbers. Resending the same tracking number never delivers twice.

## 9. API, auth, RLS — `kelvin/api/*`, `alembic/versions/0001_initial.py`
1. **What:** REST + SSE; JWT/OIDC; RBAC; tenant-scoped sessions.
2. **Why:** a security review will ask exactly these questions.
3. **Internals:** `current_principal` decodes the token → `require(permission)` → `db()` opens a session with `set_config('app.tenant_id')` → RLS policies filter every query.
4. **Talks to:** Postgres as `kelvin_app` (non-owner), Redis for rate limiting.
5. **Failure:** 401/403/404 (RLS hides other tenants' rows as "not found"), 409 stale version, 422 rule violations, 429 rate limit.
6. **Debug:** `/api/docs`; the `X-Request-ID` header correlates with logs.
7. **Modify:** add an `auditor` export endpoint (CSV of audit events) with permission `audit:read`.
8. **Interview line:** "Isolation holds even if application code forgets a WHERE clause."
*Analogy:* hotel key cards. The front desk checks you in (auth); the door lock itself (RLS) still refuses the wrong room.

## 10. Frontend — `frontend/`
1. **What:** Next.js app: dashboard, cases, evidence, approvals, knowledge, integrations, audit, evals, settings.
2. **Why:** QA must trust the evidence quickly.
3. **Internals:** client components call `lib/api.ts`; SSE over `fetch` (so the token goes in the `Authorization` header, never the URL); the decision form sends an `Idempotency-Key` and the case `version`.
4. **Talks to:** API only.
5. **Failure:** 401 → logout; SSE offline badge; errors shown inline.
6. **Debug:** browser network tab; `npm run typecheck`.
7. **Modify:** add a "compare legs" view showing budget consumption per leg as a stacked bar.
8. **Interview line:** "The UI shows *why*: chart regions, ML probabilities, remaining budget, citations."

## 11. Ops — `infra/`, `.github/workflows`, `observability/`
Know these by heart: the CI stages, the eval gate, the ECS circuit-breaker rollback, the alert → runbook mapping, and the SLOs (p95 < 300 ms, 99.5% non-5xx).

---

## Hands-on exercises
**Warm-up**
1. Re-implement `mean_kinetic_temperature` from the formula, then make `test_mkt_*` pass.
2. Add a `--seed` flag to `simulate_live` and stream a freeze event; watch `/live` and the resulting case.

**Debugging challenges** (break it, then find it with tests/logs)
3. Change `uq_reading_logger_ts` to include `ingested_at`. Which test fails, and what real-world bug does it represent?
4. Remove `exclude_case` in `prior_ledger`. Re-run `test_cumulative…` and the evals. Explain the double counting.
5. Set `artifact_discount_threshold: 0.5` for Meridian and run the evals. What happens to unsafe releases on the held-out ML set?
6. Inject `{"target":"qms","error_rate":0.5}` and decide 10 cases. Trace them through retries in `outbox` rows.

**Missing features**
7. Feature flags: read how per-request overrides work (`api/deps.db`, `Principal.manifest`), then add a percentage rollout (flag on for N% of users, hashed by user id) with a test.
8. A "carrier reply" email ingester that classifies replies (LLM) with a grounding check and the injection filter.
9. Active learning: when QA overrides a discounted segment, store a labelled example; add it to training.

**Architecture redesign**
10. Rewrite the outbox delivery on Temporal. What do you gain or lose? Write a one-page ADR.
11. Move `readings` to TimescaleDB hypertables; benchmark assessment latency at 10× data.

**Mock customer requests** (write the plan, then build it)
12. "Our third customer uses Sensitech-style XML exports by email." → new source adapter + contract test.
13. "We need decisions mirrored to Snowflake for BI." → nightly export job + data contract.
14. "Our auditors want an evidence PDF per decision." → generate it from case detail + audit hash.
15. "Pharmacists should approve only for their own site." → site-level ABAC on cases and documents.

## Teach-back checklist
You understand Kelvin when you can whiteboard, without notes: the case state machine, why the ledger commits at decision time, the provider fallback chain, the outbox failure paths, and how RLS is enforced. Then explain the v1 → v2 model story in two minutes.
