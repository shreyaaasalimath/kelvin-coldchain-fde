# 106 technical interview questions — answered from the actual implementation

File references point to where you can show the code.

## A. Architecture & trade-offs
1. **Why Postgres as a queue instead of Kafka/Celery/Temporal?** Enqueueing must be atomic with the domain write (a decision without its ERP message is a bug). A jobs/outbox table in the same transaction gives that for free; volume is tiny. Revisit at >500 jobs/s or when long-running sagas appear (ADR-0001, `workflow/queue.py`).
2. **How does SKIP LOCKED help?** Workers `SELECT … FOR UPDATE SKIP LOCKED` so concurrent pollers grab disjoint rows without blocking; a crashed worker's lease expires and the job is re-leased (`test_expired_lease_is_recovered`).
3. **Delivery semantics?** At-least-once. Handlers are idempotent (unique constraints, idempotency keys, ON CONFLICT), so effects are exactly-once.
4. **Why a transactional outbox?** To avoid dual writes: commit the decision and the messages together, deliver asynchronously, retry safely (`integrations/outbox.py`).
5. **Why SSE, not WebSockets?** One-way updates, proxy friendly, auto-reconnect (ADR-0007).
6. **Why is the disposition deterministic?** Regulated decision: it must be reproducible and explainable to inspectors. The LLM only drafts (ADR-0002).
7. **Simplest thing that works?** One Postgres, one Redis, an API and a worker. Kubernetes only where the customer standard requires it (ADR-0009).
8. **What runs where?** API: reads, decisions, AI drafts. Worker: polling, CSV scans, assessment, outbox, reconciliation (`worker.py`).
9. **How is the case lifecycle modelled?** An explicit state machine (`domain/schemas.CaseStatus`, diagram in architecture.md); decided states are immutable.
10. **Optimistic vs pessimistic locking?** Both: decisions require the client's `version` (409 if stale), and assessment locks the case row `FOR UPDATE`.
11. **Why pure functions in `domain/`?** No I/O and no clock → fast unit tests, reproducibility, easy reasoning (`test_deterministic`).
12. **How is "now" handled for tests and replay?** `services.now()` with `set_clock()` override.
13. **How does API versioning work?** `/api/v1` prefix; an OpenAPI snapshot contract test blocks removed operations or new required parameters.
14. **Where would you split services first?** Ingestion (bursty, I/O heavy) from the API, then the outbox deliverer per integration.
15. **What did you deliberately not build?** Multi-agent orchestration, GraphRAG, a vector DB: no requirement justified them.

## B. Domain engine
16. **What is MKT and why time-weighted?** Mean kinetic temperature (Haynes) weights warm periods exponentially (Arrhenius). Readings are weighted by interval length because sampling can be irregular (`thermal.mean_kinetic_temperature`).
17. **Why does activation energy matter?** Higher ΔH raises MKT for the same trace; the customer changed it mid-pilot and a test proves the outcome changes (`test_rule_change_activation_energy_changes_outcome`).
18. **How are excursions detected?** Contiguous out-of-range runs per logger; each sample counts one interval of exposure (conservative) attributed to its band (`detect_segments`).
19. **How are multiple loggers combined?** Overlapping segments form one event. Exposure per band is the worst-case non-discounted logger, which is conservative.
20. **What is the cumulative budget ledger?** Append-only minutes per batch and band across legs, committed only when a decision is taken (`budget_ledger`, `commit_ledger`).
21. **Why commit the ledger at decision time, not assessment time?** Re-assessments would double-count. The unique (case, band) constraint also prevents it.
22. **Reason-code precedence?** Absolute limit/budget exceeded → REJECT; missing data/gaps/disagreement/MKT → QUARANTINE; counted within budget → RELEASE_WITH_DEVIATION; else RELEASE.
23. **When is a data gap fatal?** Only when no other logger covers the window (`_uncovered`).
24. **Why can't ML discount freeze readings?** Safety asymmetry: absolute-limit readings are never discounted, whatever the model says (`test_freeze_rejects_even_if_ml_says_artifact`).
25. **How does auto-release work?** Only if the tenant flag is on, the recommendation is RELEASE_WITH_DEVIATION, total minutes ≤ limit, minimum ML confidence ≥ threshold, and there are no other reasons (`test_auto_release_policy`).

## C. Data & ingestion
26. **What is the data contract?** `CanonicalReading` (Pydantic): ref, logger, tz-aware timestamp → UTC, plausible temperature (-40..60 °C).
27. **What happens to bad rows?** Stored in `rejected_readings` with a reason. Never silently dropped.
28. **How do you handle °F and local time?** Per-tenant manifest: `temperature_unit`, `timestamp_mode`, `column_map`.
29. **How is dedupe done?** Unique (tenant, logger, ts) + `ON CONFLICT DO NOTHING`; identical CSV resends are skipped by file hash.
30. **What is the watermark?** `arrived_at + late_data_grace_minutes`. Before it, the case waits unless coverage is already complete (`assess_shipment`).
31. **What if data arrives after the decision?** The decision is not mutated; an `alert.post_decision_data` audit event and SSE event go to QA (`test_post_decision…`).
32. **How do you detect clock skew?** Readings outside the shipment window ± 2 h are rejected; small skews are tolerated (a documented limitation).
33. **How is logger-cloud pagination resumed?** Cursor per shipment, stored in `ingest_cursors` in the same transaction as the readings.
34. **How do you handle 429s?** Honour `Retry-After`; exponential backoff with jitter; give up after 6 attempts with a `SourceError` (job retried later).
35. **How fast is ingestion?** ~12.7k rows/s validated on the sandbox (bench), dominated by contract validation and Postgres inserts.

## D. Machine learning
36. **What problem does the classifier solve?** Distinguishing probe artifacts (door-open spikes) from real product exposure, which cuts false quarantines.
37. **Why gradient boosting?** Small tabular engineered features, strong out of the box, fast, gives importances; deep sequence models aren't justified (ADR-0003).
38. **Most important features?** Rise rate (0.61) and correlation with other loggers (0.28).
39. **Baselines?** Threshold-only (no discounting) and an agreement heuristic; plus logistic regression.
40. **Why is the operating point 0.9?** A missed real excursion is far worse than a false hold; at 0.9 the model discounts 4/643 real ones vs 8 at 0.5.
41. **How was training data made, and why is it different from the eval data?** Separate seed and harder generator settings (localised exposures, slow-decaying artifacts, single-logger shipments), to avoid testing on the training distribution.
42. **What regression did you find?** v1 trained on 5-minute data over-held 8 Meridian shipments (10-minute loggers). Fixed by defining physical constants in minutes and sampling 5/10/15-minute intervals.
43. **How do you monitor drift?** PSI per feature vs the stored training reference (`/ml/drift`); >0.25 = drift.
44. **How do you version models?** Version string in model metadata, stored on every case (`ml_model_version`), so decisions are traceable.
45. **What about the forecaster?** GBR on last-hour features (level, distance to limit, slope, curvature, std); MAE 9.9 min vs 22.3 for linear extrapolation.
46. **What happens with no model deployed?** The scorer is `None` → every out-of-range segment counts (fail-safe towards quarantine).
47. **Why might real-world performance differ?** Synthetic physics, uniform logger behaviour, no real labels. It needs customer-labelled history and shadow-mode evaluation.

## E. LLM engineering & AI safety
48. **Where is the LLM used?** Stability-profile extraction, narrative drafts, copilot answers. Never the decision.
49. **How do you prevent hallucinated numbers in extraction?** Each value needs a verbatim quote that exists in the document *and* contains the number; otherwise the field abstains (`extraction.grounded`); 0/9 corrupted values accepted.
50. **How do you validate structured output?** Parse JSON → Pydantic models → profile-level consistency checks (inverted ranges, reject limits).
51. **What does "abstain" mean operationally?** The draft profile is incomplete, approval is blocked (422), and a human fixes the source.
52. **How is the narrative checked?** Each sentence must cite known evidence IDs, and every number must appear in the cited evidence (`check_grounded`); 5/5 test hallucinations caught.
53. **Layers against prompt injection?** PII redaction, pattern detector (noisy-OR score), spotlighting with a random tag, and above all capability restriction: no LLM write tools.
54. **Detector weaknesses?** Recall 0.82; it misses paraphrase and leetspeak. That's why it isn't the primary control.
55. **How does routing work?** Tenant `allowed_providers` order → skip unconfigured → breaker per provider → timeout → next; local is always last (`router.run`).
56. **What if the budget is exhausted?** Paid providers are removed from the chain for the day (`test_budget_exhaustion…`).
57. **Caching?** Redis key = hash(tenant, task, prompt version, rendered prompt); 24 h TTL; hits are logged as `cache_hit`.
58. **Prompt versioning?** Markdown prompt files with front-matter `version` + changelog; the version is stored per LLM call.
59. **Context window management?** Bounded inputs: top-k retrieved chunks truncated to 900 chars, evidence summarised into compact JSON items, 1,500 max output tokens.
60. **Streaming?** `/ask` streams SSE tokens; Anthropic SSE parsing implemented; non-streaming providers are chunked.
61. **Confidence estimation?** Extraction: per-field accept/abstain. ML: calibrated probabilities (Brier 0.008). Auto-release uses the minimum confidence.
62. **PII handling?** Regex redaction (phones, emails, names after role words) before any LLM call; findings stored as flags.
63. **Why an MCP server, and why read-only?** It lets a user's assistant query cases and SOPs; approvals need four-eyes and an audit trail in the app, so no write tools are exposed.
64. **How would you evaluate a hosted LLM?** Same harness: swap provider via env, compare extraction precision/recall, abstention, cost per complete profile, latency.

## F. Retrieval
65. **Chunking strategy?** Section-aware: split on markdown headings, pack paragraphs to ~700 chars, keep section titles and char offsets for citations.
66. **Why LSA embeddings?** Offline/on-prem constraint; the `Embedder` interface allows model embeddings later (ADR-0004).
67. **How is fusion done?** Reciprocal rank fusion (k=60) of BM25 and dense rankings, plus a small section-title rerank bonus.
68. **Query rewriting?** Synonym expansion + splitting compound questions on "and"/"?".
69. **Permission-aware retrieval?** Documents carry `allowed_roles`; filtering happens before anything reaches a prompt or the user (0 leaks in eval).
70. **Results?** Hybrid best MRR (0.729), dense best recall@3 (0.917) on 12 queries; small sample, treat as directional.

## G. Integrations & reliability
71. **Transient vs permanent errors?** 429/5xx/timeouts retry; other 4xx dead-letter immediately (`test_permanent_error…`).
72. **Backoff policy?** 2^attempts seconds × jitter (0.8–1.2), capped at 300 s, max 6 attempts.
73. **Circuit breaker design?** State in Redis (shared across workers and the UI); 5 failures/60 s → open 30 s → half-open probe.
74. **How do you prevent duplicate ERP updates?** Idempotency key `tenant:case:target:suffix`, sent in headers/SOAP header; the downstream returns the original result (`test_duplicate_delivery…`).
75. **What is reconciliation?** Compare Kelvin's expected batch status with what the ERP reports; mismatches are audited (`test_reconciliation…`).
76. **SOAP specifics?** Envelope building with escaping; `defusedxml` parsing; faults → 4xx/5xx mapping.
77. **OAuth2 client credentials?** Token cached until expiry−30 s; 401 → drop token and treat as transient.
78. **Schema mapping example?** OrderHub has lot holds with reason codes, not statuses; `STATUS_MAP` translates.
79. **DLQ replay safety?** Replay resets attempts and the breaker, keeps the same idempotency key, and is audited.
80. **What if Redis is down?** Breakers fall back to in-process state, rate limiting fails open, cache misses, SSE reconnects; no business state is lost.
81. **What if Postgres is down?** Readiness → 503; the worker backs off exponentially; pool pre-ping reconnects.
82. **What is async concurrency bounded by?** Semaphore(8) per delivery batch, to respect customer rate limits.

## H. Security & multi-tenancy
83. **How is tenant isolation enforced?** The tenant comes only from the JWT; every query runs in a session with `app.tenant_id`; RLS policies on all tenant tables; the app role isn't the table owner.
84. **Why not FORCE RLS?** FORCE would also bind the owner role used for migrations and platform jobs; the app role is never the owner, so ENABLE is sufficient.
85. **How did you test RLS?** Raw SQL as `kelvin_app`: other tenants' rows are invisible, cross-tenant inserts are rejected, no tenant set → zero rows.
86. **Audit-log integrity?** SHA-256 hash chain per tenant with an advisory lock; app role lacks UPDATE/DELETE; tamper test.
87. **RBAC model?** Permission → roles map; dependencies `require("case:decide")`.
88. **Four-eyes?** The extraction requester can't approve the resulting profile.
89. **Webhook security?** HMAC-SHA256 over the raw body, constant-time compare, size cap.
90. **Prod safety rails?** App refuses to start in prod with the dev JWT secret or dev login enabled.
91. **Dependency vulnerabilities found?** Starlette 0.46 CVEs (via FastAPI 0.115) → upgraded; critical Next.js RCE → patched; PostCSS advisories in Next 15 → cleared by the Next 16 upgrade, verified with build and browser E2E.
92. **Secrets?** Env / Secrets Manager / k8s Secrets; ECS task pulls with a scoped IAM policy; OIDC for CI deploy.

## I. Scalability & performance
93. **Current measured performance?** 40 req/s with p95 34 ms (think-time bound); assessment p50 6 ms.
94. **What breaks first at 100 tenants?** `readings` table size and in-process retrieval indexes. Partition readings, move retrieval to pgvector, add read replicas.
95. **How do workers scale?** Horizontally; SKIP LOCKED; periodic jobs deduped by time-bucket keys.
96. **What about hot tenants?** Per-tenant rate limits and LLM budgets; you could shard workers by tenant.
97. **Why is the case-detail p99 130 ms?** Loads full series + ledger + audit; downsampling to ~400 points already applied; could cache per version.
98. **Async vs sync result?** 9.8× faster outbox delivery under 50 ms injected latency.

## J. DevOps & observability
99. **What's in CI?** ruff, bandit, pip-audit, data+train, pytest, an eval gate on a seeded stack, Terraform parse, frontend typecheck+build, image build + Trivy on main.
100. **Deployment and rollback?** ECS rolling deploy with circuit breaker + auto-rollback; immutable image tags; expand/contract migrations.
101. **Which SLOs and alerts?** API p95 < 300 ms; error rate < 0.5%; plus alerts for DLQ/open circuits, job failures, LLM fallback spikes, data-quality spikes, each linked to a runbook anchor.
102. **Tracing?** OpenTelemetry FastAPI instrumentation; trace IDs injected into JSON logs; OTLP export when configured.
103. **What would you add to observability?** Per-tenant SLO dashboards and synthetic transactions (decide a test case in staging every 5 minutes).

## K. Cost
104. **Estimated infra cost?** ~$140/month dev, ~$560/month prod (incl. ~$60 VPC endpoints) on AWS (estimates; verify with the calculator).
105. **LLM cost control?** Per-tenant daily budget, cache, local fallback, bounded tokens; cost per call tracked in `llm_calls`.
106. **Cheapest path for Meridian?** On-prem k8s + Ollama: no per-token cost, no egress; trade-off is lower model quality, so the eval gate decides whether extraction can be trusted.

## L. Running it for real (added after containerising)
107. **What broke when you first ran Docker Compose?** Five things, all invisible to unit tests: non-root containers couldn't write to root-owned bind mounts; training wrote reports to a path missing from the image; worker and mock containers inherited the API's HTTP health check; Grafana provisioning was mounted in the wrong directory; worker metrics were never scraped. Each is now fixed and covered by the Compose verification.
108. **How do you test Terraform without an AWS account?** `terraform test` with mocked providers plans the whole graph per environment and asserts the security posture. It caught an apostrophe in a security-group description that AWS rejects, which `validate` misses.
109. **How did you get the image scanner to green?** Removed tools the runtime never uses (pip in the API image, npm/yarn/corepack in the web image), upgraded OS packages, and gated CI on fixable high/critical findings.
110. **Why bake models into the image?** So production can never start without them, and the model version is tied to an immutable image tag (rollback = previous tag).
