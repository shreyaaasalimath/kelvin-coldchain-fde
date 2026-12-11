# Integration contracts (REAL vs SIMULATED)

| System | Direction | Protocol / auth | Status |
|---|---|---|---|
| Logger cloud (Northwind) | in | REST, Bearer API key, cursor pagination, 429 + Retry-After | **Simulated** (`mock_enterprise`) |
| SFTP CSV drop (Meridian) | in | files in a watched folder; °F, local time + offset; late/duplicate files | **Simulated** (folder on disk) |
| Ingestion webhook | in | `POST /api/v1/ingest/readings`, HMAC-SHA256 `X-Signature` over the raw body | **Real** Kelvin endpoint |
| ERP SOAP (Northwind) | out | SOAP 1.1 XML, `SetBatchStatus`/`GetBatchStatus`, idempotency key in header | **Simulated** |
| OrderHub REST (Meridian) | out | REST, `Idempotency-Key` header; lots `hold`/`release` | **Simulated** |
| QMS deviations (Northwind) | out | OAuth2 client credentials → Bearer; `Idempotency-Key` | **Simulated** |
| Jira-style issues (Meridian) | out | REST `/rest/api/2/issue` | **Simulated** |
| Teams / Slack | out | incoming webhooks | **Simulated** |
| Anthropic / OpenAI / Ollama | out | HTTPS APIs | **Implemented, untested against real endpoints** (no credentials) |

## Canonical actions → system mapping
| Kelvin action | ERP SOAP | OrderHub | QMS | Jira |
|---|---|---|---|---|
| set_batch_status QUALITY_HOLD | `Status=QUALITY_HOLD` | `POST lots/{lot}/hold {reason_code: quality}` | — | — |
| set_batch_status UNRESTRICTED | `Status=UNRESTRICTED` | `POST lots/{lot}/release` | — | — |
| set_batch_status BLOCKED | `Status=BLOCKED` | `POST lots/{lot}/hold {reason_code: destroy}` | — | — |
| create_deviation | — | — | `POST /qms/api/deviations` | `POST issue` (type Deviation) |

## Failure semantics
- 429/5xx/timeouts → `TransientError` → retry with exponential backoff and jitter (max 6 attempts) → DLQ.
- Other 4xx → `PermanentError` → DLQ immediately (retrying would not help).
- Circuit breaker per tenant+adapter (5 failures/60 s → open 30 s → half-open probe).
- Every message carries `tenant:case:target:suffix` as its idempotency key; the mock (like well-behaved real APIs) returns the original result for a repeated key.
- Reconciliation (`POST /api/v1/integrations/reconcile`, also hourly) compares Kelvin's expected batch status with ERP reality.

## Fault injection (demo)
```bash
curl -XPOST localhost:9100/_control/faults -H 'content-type: application/json' -d '{"target":"erp","down":true}'
curl -XPOST localhost:9100/_control/faults -d '{"target":"erp","clear":true}' -H 'content-type: application/json'
curl -XPOST localhost:9100/_control/erp_override -H 'content-type: application/json' -d '{"tenant":"northwind","batch_no":"NO-B2601","status":"UNRESTRICTED"}'
```
