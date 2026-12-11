# Data & integration assessment (simulated)

> SIMULATED customer data. Findings describe the synthetic generator's deliberately injected defects, modelled on common cold-chain data problems.

| Source | Format | Defects found | Handling in Kelvin |
|---|---|---|---|
| Logger cloud (Northwind) | JSON pages, °C, UTC | 429 rate limits; transient 500s; pages re-delivered (duplicates) | cursor-based incremental poll, retry w/ backoff, unique (tenant, logger, ts) upsert |
| SFTP CSV (Meridian) | CSV, °F, local time + offset | files up to 24 h late; duplicate files; out-of-order rows; malformed rows (`N/A`, blank temps); a logger with +17 min clock skew | data contract validation → `rejected_readings` with reason; event-time watermark; skew detection against shipment departure/arrival bounds |
| Shipment manifests (TMS) | CSV | missing arrival time on some legs; carrier notes free text with driver phone numbers and occasionally adversarial text | arrival-missing → case stays `AWAITING_DATA`; PII redaction; injection detector |
| Stability reports | text documents | inconsistent phrasing across products; some missing a band | LLM/local extraction with quote-grounding; missing → abstain → QA |
| ERP batch status | SOAP (NW) / REST (MD) | state can be changed manually by humans outside Kelvin | nightly reconciliation job flags drift |

Data contracts live in `backend/kelvin/ingestion/contracts.py`; per-tenant column/unit/time-zone mapping lives in `tenants/*.yaml`.
