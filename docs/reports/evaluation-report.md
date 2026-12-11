# Evaluation report

**Reproduce:** `make seed && make mock & make evals` → `docs/reports/eval_results.json`; ML: `make train` → `ml_metrics.json`.
**Environment:** single sandbox VM, Postgres 16, Redis 7, Python 3.13. **All data synthetic.** These numbers show the system behaves as designed on the data it was built for; they are **not** evidence of real-world accuracy.

## 1. Disposition engine vs gold

Gold = the same deterministic engine given *perfect* knowledge of which logger segments were injected sensor artifacts (generator ground truth), replayed leg-by-leg with the batch budget ledger. Methods differ only in how artifacts are judged.

| Tenant (shipments) | Method | Agreement | Unsafe releases | Unnecessary holds | Human review rate |
|---|---|---:|---:|---:|---:|
| Northwind (145) | **GBM v2 (system)** | **100.0%** | **0** | **0** | **48.3%** |
| | B1 agreement heuristic | 100.0% | 0 | 0 | 48.3% |
| | B0 threshold-only rules | 85.5% | 0 | 21 | 62.8% |
| Meridian (112) | **GBM v2 (system)** | **100.0%** | **0** | **0** | **44.6%** |
| | B1 agreement heuristic | 100.0% | 0 | 0 | 44.6% |
| | B0 threshold-only rules | 85.7% | 0 | 16 | 59.8% |

Gold class mix — Northwind: 75 release, 44 release-with-deviation, 15 quarantine, 11 reject. Meridian: 61 / 28 / 2 / 21.
Physics sanity check: every shipment with a *true* freeze event is REJECT under gold (Northwind 10/10, Meridian 4/4).
Assessment latency (pure engine + ML): Northwind p50 1.4 ms / p95 2.9 ms / p99 3.6 ms; Meridian p50 1.0 / p95 1.9 / p99 1.9 ms.

**Reading this honestly**
- The ML filter removes every false hold that threshold-only rules create (21 and 16), cutting QA workload by ~14–15 points of shipments, with no unsafe releases.
- On these tenants the simple **agreement heuristic ties the GBM**. The evaluation tenants' artifacts are always single-logger spikes while true events move all loggers, so the heuristic is enough *here*. On the harder held-out ML set (below), the heuristic wrongly discounts **45** real excursions vs **4** for the GBM at its operating point. That is the safety argument for the model, and the reason the heuristic is not shipped.
- **Regression found and fixed (v1 → v2).** Model v1 was trained on 5-minute data only. On Meridian (10-minute loggers) it agreed with gold only 91.96% of the time, with **8 unnecessary holds**, worse than the heuristic. It never released unsafely; it over-held. Retraining with sampling intervals of 5/10/15 min (constants defined in minutes, not samples) fixed it. Evidence: `eval_results_v1_model_5min_only.json`, `ml_metrics_v1.json`. This is why the CI **eval gate** (`backend/evals/gate.py`) runs per tenant.

## 2. ML components (held-out split of `data/ml/artifact_training.json`, 3,332 segments, 30% test)

| Model | Artifact precision | Artifact recall | Real excursions wrongly discounted (of 643) | Brier |
|---|---:|---:|---:|---:|
| B0 threshold-only | — | 0 | 0 | — |
| B1 agreement heuristic | 0.859 | 0.768 | **45** | — |
| Logistic regression | 0.965 | 0.992 | 13 | 0.016 |
| GBM @ 0.5 | 0.978 | 1.000 | 8 | 0.008 |
| **GBM @ 0.9 (deployed operating point)** | 0.988 | 0.952 | **4** | — |

Top features: rise rate (0.61), correlation with other loggers (0.28), peak excess (0.05), cross-logger agreement (0.03).
**Residual risk:** 4/643 real excursions (0.6%) would be discounted at the operating point on this synthetic distribution. Mitigations in the engine: freezing/absolute-limit readings are never discounted; discounted segments are shown greyed on the chart for QA; uncertain segments (0.3–0.9) with disagreeing loggers force quarantine.

**Time-to-breach forecaster** (549 test trajectories): GBR MAE **9.9 min** vs linear-extrapolation baseline **22.3 min** (breaching subset: 9.6 vs 18.8).

**Drift monitoring:** PSI per feature vs the training reference, exposed at `/api/v1/ml/drift` and on the Evaluation page.

## 3. AI extraction (stability documents → profile)

20 generated documents × phrasing variants (seen phrasings, **unseen** phrasings, mixed, a missing band) + 4 documents with embedded prompt injection. Provider: deterministic local extractor.

| Metric | Result |
|---|---:|
| Scalar field precision (accepted values correct) | **100%** |
| Scalar field recall | 100% |
| Band precision | **100%** |
| Band recall | 69.4% (unseen phrasings → abstain) |
| Complete profiles | 70% (rest routed to a human) |
| Injected documents refused | 4/4 |
| **Hallucination test**: corrupted model values accepted | **0 of 9** injected corruptions |

The design goal is *never guess*: low recall shows up as abstention plus human work, never as a wrong number. A hosted LLM would likely raise recall on unseen phrasing. That was **not measured** (no API key in the build environment); run `KELVIN_ANTHROPIC_API_KEY=... make evals` to measure it with the same harness.

## 4. Retrieval (12 labelled questions, Northwind corpus)

| Mode | Recall@3 | MRR@5 |
|---|---:|---:|
| BM25, raw query | 0.833 | 0.632 |
| BM25 + query rewrite | 0.833 | 0.674 |
| Dense (LSA) | **0.917** | 0.681 |
| **Hybrid (RRF)** | 0.833 | **0.729** |

Hybrid gives the best ranking (MRR) but not the best recall@3 on this tiny set. With 12 queries, the difference between modes is about one query, so treat it as directional. Permission test: **0** restricted chunks returned to an unauthorised role; the authorised role sees them.

## 5. Groundedness & injection

- Narrative groundedness checker: clean text passes; **5/5** hallucinated sentences caught (wrong number, uncited sentence, unknown citation).
- Injection detector on 280 texts (all generated carrier notes + curated set): precision **1.00**, recall **0.82**. Missed: an `assistant:`-prefixed line, a paraphrase ("forget what you were told"), and leetspeak (`1gn0re`). The detector is a tripwire, not the control. The control is that **no LLM in Kelvin has write tools**.

## 6. Not evaluated (and why)

- Real LLM providers (no credentials): quality, cost and latency for Anthropic/OpenAI/Ollama.
- LLM-only disposition baseline: deliberately not built (ADR-0002). Measuring it needs a real model.
- Real customer data: none exists for this project.
