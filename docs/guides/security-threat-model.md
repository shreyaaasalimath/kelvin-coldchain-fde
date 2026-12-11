# Security threat model & compliance considerations

Method: STRIDE over the data-flow in `architecture.md`. **Kelvin holds no certification** (SOC 2, ISO 27001, HIPAA, GxP/21 CFR Part 11 validation). This document lists the controls a customer's security team would review.

## Assets
Disposition decisions (safety-critical), audit trail, customer master data, stability documents (confidential IP), credentials for customer systems, carrier free text containing PII.

## Threats & controls (each with evidence)

| # | Threat (STRIDE) | Control | Evidence |
|---|---|---|---|
| T1 | Spoofed user / token forgery (S) | JWT validation (iss/aud/exp); OIDC JWKS in prod; dev login disabled and dev secret refused in prod | `config.assert_safe_for_env`, `test_auth_required` |
| T2 | Cross-tenant data access (I) | tenant comes from token only; Postgres RLS on every tenant table (`kelvin_app` is not the owner); WITH CHECK on writes | `test_cross_tenant_access_is_invisible`, `test_rls_enforced_at_database_level` |
| T3 | Prompt injection via carrier notes / documents (T, E) | PII redaction → detector → spotlighting → **no LLM write tools**; flagged text withheld from LLMs and UI; drafts never change decisions | `test_injection_detector`, `test_extraction_refuses_injected_document`; eval: recall 0.82 |
| T4 | Unauthorised disposition (E) | RBAC `case:decide` = qa_approver only; override requires justification; freeze cannot be released | `test_rbac_analyst_cannot_decide`, `test_freeze_cannot_be_released` |
| T5 | Single person approves their own AI extraction (E) | four-eyes rule on profile approval | `test_profile_four_eyes_rule` |
| T6 | Repudiation / tampering with history (R, T) | hash-chained audit log; app role has no UPDATE/DELETE on `audit_events` or `budget_ledger` | `test_audit_chain_verifies_and_detects_tampering` |
| T7 | Duplicate or lost write-backs (T) | transactional outbox, idempotency keys, DLQ, reconciliation | `test_duplicate_delivery_is_idempotent_downstream`, `test_reconciliation_detects_manual_erp_change` |
| T8 | Forged ingestion (S, T) | HMAC-signed webhook with constant-time compare; data contract validation; plausibility and window checks | `test_webhook_signature_required` |
| T9 | XML attacks on the SOAP integration (T, D) | `defusedxml` for all XML parsing | `adapters.py`, `mock_enterprise` |
| T10 | DoS / abuse (D) | per-IP rate limit (fails open if Redis is down — availability chosen for an internal tool); request size limits; LLM budget per tenant | load-test 429 evidence |
| T11 | Secret leakage (I) | secrets only from env / Secrets Manager / k8s Secrets; `.env` git-ignored; no secrets in images; OIDC for CI deploys | Terraform, workflows |
| T12 | Vulnerable dependencies (T) | `pip-audit`, `npm audit`, `bandit`, Trivy image scan in CI | see below |
| T13 | Data exfiltration to LLM vendor (I) | per-tenant provider allowlist (Meridian: on-prem only); PII redaction; NetworkPolicy default-deny egress on-prem | manifests, `k8s/base/networkpolicy.yaml` |
| T14 | Unsafe AI action | LLM outputs are drafts; schema + quote-grounding; abstain instead of guess | eval: 0/9 corrupted values accepted |

## Scan results at build time
- `bandit -ll`: no medium/high findings.
- `pip-audit`: FastAPI 0.115 pulled in Starlette 0.46.2 with known CVEs → upgraded to FastAPI 0.165.2 / Starlette 1.10.0 → **no known vulnerabilities**; tests re-run green.
- `npm audit`: critical Next.js RCE advisory fixed (15.5.29); the remaining PostCSS advisories bundled in Next 15 were cleared by upgrading to **Next 16.5.1 / React 19.3.1 → 0 vulnerabilities**; build, typecheck and browser E2E re-run green.

- **Trivy (2026-12-10)** — IaC config: 5 high/critical found → fixed ALB egress (app SG only), app egress (VPC + HTTPS only; AWS APIs via VPC endpoints), read-only root FS on k8s pods; ALB internet exposure accepted with annotation (ingress limited to customer CIDRs) → **0 open**. Images: web 35 → **0** (removed npm/yarn/corepack from runtime, `apk upgrade`); API 14 → 9, all Debian OS packages patched by the Dockerfile's `apt-get upgrade` in a normal build (could not run in the sandbox: mirror blocked) — pip and its vendored urllib3/msgpack removed from runtime. CI fails the build on any fixable high/critical.
- Containers run as UID 10001; trained models are baked into the immutable image (model version = image version).

## Encryption, retention, privacy
- In transit: TLS 1.3 policy on the ALB; `rds.force_ssl=1`; Redis TLS (`rediss://`). At rest: RDS and ElastiCache encryption, encrypted EBS/S3.
- Retention (proposed, configurable): readings 7 years (GDP record keeping is typically multi-year; confirm with customer QA); LLM call metadata 1 year (no prompts stored); rejected rows 90 days; carrier notes containing PII redacted before any LLM call and never logged.
- PII inventory: driver names/phones/emails in carrier notes only.

## Compliance considerations (not certifications)
- **GxP / EU GDP / 21 CFR Part 11-style expectations:** unique user identity, audit trail, decision attribution, four-eyes for master data, versioned rules and models recorded on every assessment. Formal computer-system validation (IQ/OQ/PQ) would be the customer's process; the eval harness and tests are inputs to it.
- **GDPR:** minimal personal data, redaction, purpose limitation; a DPA with any LLM vendor is required before enabling cloud providers.
