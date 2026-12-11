# Incident response runbook & troubleshooting

Severity: **SEV1** a wrong disposition was written to the ERP, or data crossed tenants. **SEV2** write-backs failing or cases not being assessed. **SEV3** degraded latency, LLM fallback, dashboard issues.
First 15 minutes: acknowledge → open an incident channel → capture `X-Request-ID`/case IDs → check `/health/ready`, Grafana "Kelvin overview", `/api/v1/integrations`.

## <a name="integration-failures"></a>Integration failures (OutboxDeadLetters / circuit open)
1. Integrations page → which adapter, which circuit is open, `last_error` in the DLQ.
2. 5xx/timeouts → customer system down: confirm with their IT and wait. The breaker protects their system; messages keep retrying until they reach the DLQ.
3. 4xx → mapping or auth problem (e.g. QMS secret rotated): fix config or adapter, then **Replay** from the DLQ (admin). Replays are idempotent.
4. Afterwards, run **reconciliation** to confirm the ERP matches Kelvin.

## <a name="worker-failures"></a>Cases not assessed / jobs failing
- `SELECT kind, status, count(*), max(last_error) FROM jobs GROUP BY 1,2;`
- Dead jobs: fix the cause, then `UPDATE jobs SET status='queued', attempts=0 WHERE id=...`.
- Worker crashed mid-job: no action needed. The lease expires (60 s) and another worker re-runs the job (handlers are idempotent).

## <a name="llm-provider-outage"></a>LLM provider outage (LLMFallbackSpike)
Decisions are unaffected (deterministic). Narratives and extraction fall back to the next provider, then to local. If drafts are degraded, tell users that drafts are advisory. Check the breaker state on the Integrations page.

## <a name="data-quality"></a>Data-quality reject spike
`SELECT reason, count(*) FROM rejected_readings WHERE at > now()-interval '1 hour' GROUP BY 1;` Typical causes: a vendor changed the CSV header (update `column_map`), a time-zone change, or a logger clock reset.

## <a name="api-latency"></a><a name="api-errors"></a>API latency or errors
Check DB connections (`pg_stat_activity`) and slow queries (Performance Insights). Redis down → the API stays up (cache and rate limit degrade, SSE reconnects). Postgres down → readiness fails, the ALB stops routing, and workers back off and reconnect.

## SEV1: wrong disposition reached the ERP
1. Ask the tenant admin to place the batch on hold **directly in the ERP** (fastest containment).
2. Find the case in the audit log: who decided, model and profile versions, evidence.
3. If caused by a rule/profile error: retire the profile (approve a corrected version), and `reassess_open` re-runs undecided cases. Decided cases are not mutated; create a correcting deviation.
4. Post-incident review within 5 days; add a regression case to the golden set.

## SEV1: suspected cross-tenant exposure
Revoke tokens (rotate the JWT secret / IdP session), preserve logs, run the RLS tests against prod read replicas, and notify the customer's security contact per contract.

## Troubleshooting quick reference
| Symptom | Likely cause | Fix |
|---|---|---|
| Case stuck `AWAITING_DATA` | logger data incomplete, watermark not passed, or arrival not confirmed | wait for the watermark; check `late_data_grace_minutes`; confirm the TMS arrival |
| `NO_APPROVED_STABILITY_PROFILE` | extraction abstained or never approved | Knowledge page → extract → approval by another approver |
| 409 on decision | someone else changed the case | reload and re-review |
| Copilot "can't answer" | no permitted source matched | add/approve the SOP; check `allowed_roles` |
| UI shows "offline" badge | SSE blocked by a proxy | allow `text/event-stream`; the page still works with refresh |
