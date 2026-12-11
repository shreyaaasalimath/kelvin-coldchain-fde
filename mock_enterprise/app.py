"""Mock enterprise systems (SIMULATED) with documented contracts and injectable failures.

Run: uvicorn mock_enterprise.app:app --port 9100
Systems: logger cloud REST, SAP-style SOAP ERP, OrderHub REST ERP, Veeva-style QMS (OAuth2),
Jira-style issues, Teams/Slack webhooks. Control plane under /_control for fault injection.
Contracts: docs/guides/integrations.md
"""
from __future__ import annotations

import asyncio
import json
import os
import random
import secrets
import time
from collections import defaultdict
from pathlib import Path

from defusedxml import ElementTree as ET
from fastapi import FastAPI, Header, HTTPException, Request, Response
from fastapi.responses import JSONResponse

DATA = Path(os.environ.get("KELVIN_DATA_DIR", Path(__file__).resolve().parents[1] / "data"))
LOGGER_KEY = os.environ.get("MOCK_LOGGER_API_KEY", "dev-logger-key")
app = FastAPI(title="Kelvin mock enterprise systems (SIMULATED)")

STATE: dict = {}


def reset_state() -> None:
    STATE.clear()
    STATE.update({
        "faults": {},  # target -> {"error_rate": float, "down": bool, "latency_ms": int, "status": int}
        "erp": defaultdict(dict),  # tenant -> batch -> status
        "erp_docs": {},  # idempotency key -> document number
        "lots": defaultdict(dict),  # tenant -> lot -> hold reason | None
        "idem": {},  # (system, key) -> response
        "deviations": [], "issues": [], "chat": [], "tokens": {}, "calls": defaultdict(int),
        "rate": defaultdict(list),
    })


reset_state()
_readings: dict[str, list[dict]] | None = None


def readings() -> dict[str, list[dict]]:
    global _readings
    if _readings is None:
        _readings = defaultdict(list)
        p = DATA / "northwind" / "logger_cloud.jsonl"
        if p.exists():
            for line in p.read_text().splitlines():
                r = json.loads(line)
                _readings[r["shipment"]].append(r)
    return _readings


async def maybe_fault(target: str) -> None:
    STATE["calls"][target] += 1
    f = STATE["faults"].get(target)
    if not f:
        return
    if f.get("latency_ms"):
        await asyncio.sleep(f["latency_ms"] / 1000)
    if f.get("down") or random.random() < f.get("error_rate", 0):
        raise HTTPException(f.get("status", 503), f"{target} injected fault")


# ---------------------------------------------------------------- logger cloud (REST, paginated)
@app.get("/loggercloud/v1/shipments/{ref}/readings")
async def logger_readings(ref: str, cursor: str = "", limit: int = 500, authorization: str = Header("")):
    if authorization != f"Bearer {LOGGER_KEY}":
        raise HTTPException(401, "invalid api key")
    now = time.time()
    win = [t for t in STATE["rate"]["logger"] if now - t < 60]
    STATE["rate"]["logger"] = win + [now]
    if len(win) >= int(os.environ.get("MOCK_LOGGER_RPM", "600")):
        return JSONResponse({"error": "rate limited"}, status_code=429, headers={"Retry-After": "1"})
    await maybe_fault("logger_cloud")
    items = readings().get(ref, [])
    start = int(cursor or 0)
    limit = max(1, min(limit, 1000))
    page = items[start:start + limit]
    nxt = start + limit if start + limit < len(items) else None
    return {"items": page, "next_cursor": str(nxt) if nxt is not None else None, "total": len(items)}


# ---------------------------------------------------------------- SAP-style SOAP ERP
def soap(body: str) -> Response:
    return Response(f'<?xml version="1.0"?><soap:Envelope xmlns:soap="http://schemas.xmlsoap.org/soap/envelope/">'
                    f'<soap:Body>{body}</soap:Body></soap:Envelope>', media_type="text/xml")


@app.post("/erp/soap")
async def erp_soap(request: Request, x_tenant: str = Header(...), soapaction: str = Header("")):
    await maybe_fault("erp")
    try:
        root = ET.fromstring(await request.body())
    except Exception:
        return Response(soap("<soap:Fault><faultcode>Client</faultcode><faultstring>malformed XML</faultstring></soap:Fault>").body,
                        status_code=400, media_type="text/xml")
    batch = (root.findtext(".//Batch") or "").strip()
    if soapaction == "GetBatchStatus":
        status = STATE["erp"][x_tenant].get(batch, "UNRESTRICTED")
        return soap(f"<GetBatchStatusResponse><Batch>{batch}</Batch><Status>{status}</Status></GetBatchStatusResponse>")
    status = root.findtext(".//Status")
    idem = root.findtext(".//IdempotencyKey") or ""
    if status not in {"UNRESTRICTED", "QUALITY_HOLD", "BLOCKED"} or not batch:
        return Response(soap("<soap:Fault><faultcode>Client</faultcode><faultstring>invalid status</faultstring></soap:Fault>").body,
                        status_code=400, media_type="text/xml")
    if idem in STATE["erp_docs"]:
        doc = STATE["erp_docs"][idem]
    else:
        STATE["erp"][x_tenant][batch] = status
        doc = f"49{random.randint(10000000, 99999999)}"
        STATE["erp_docs"][idem] = doc
    return soap(f"<SetBatchStatusResponse><DocumentNumber>{doc}</DocumentNumber></SetBatchStatusResponse>")


# ---------------------------------------------------------------- OrderHub REST ERP
def idem_get(system: str, key: str | None):
    return STATE["idem"].get((system, key)) if key else None


@app.post("/orderhub/api/lots/{lot}/{verb}")
async def orderhub_action(lot: str, verb: str, body: dict, x_tenant: str = Header(...), idempotency_key: str | None = Header(None)):
    await maybe_fault("erp")
    if (cached := idem_get("orderhub", idempotency_key)) is not None:
        return cached
    if verb not in ("hold", "release"):
        raise HTTPException(404)
    STATE["lots"][x_tenant][lot] = body.get("reason_code") if verb == "hold" else None
    resp = {"lot": lot, "hold": STATE["lots"][x_tenant][lot], "event_id": secrets.token_hex(6)}
    STATE["idem"][("orderhub", idempotency_key)] = resp
    return resp


@app.get("/orderhub/api/lots/{lot}")
async def orderhub_get(lot: str, x_tenant: str = Header(...)):
    return {"lot": lot, "hold": STATE["lots"][x_tenant].get(lot)}


# ---------------------------------------------------------------- QMS (OAuth2 client credentials)
@app.post("/qms/oauth/token")
async def qms_token(request: Request):
    form = await request.form()
    if form.get("grant_type") != "client_credentials" or form.get("client_secret") != "dev-qms-secret":
        raise HTTPException(401, "invalid_client")
    tok = secrets.token_urlsafe(24)
    STATE["tokens"][tok] = time.time() + 300
    return {"access_token": tok, "token_type": "Bearer", "expires_in": 300}


@app.post("/qms/api/deviations")
async def qms_create(body: dict, authorization: str = Header(""), idempotency_key: str | None = Header(None), x_tenant: str = Header(...)):
    tok = authorization.removeprefix("Bearer ")
    if STATE["tokens"].get(tok, 0) < time.time():
        raise HTTPException(401, "token expired")
    await maybe_fault("qms")
    if (cached := idem_get("qms", idempotency_key)) is not None:
        return cached
    for f in ("title", "severity", "batch_no"):
        if f not in body:
            raise HTTPException(422, f"missing {f}")
    rec = {"id": f"DEV-{len(STATE['deviations']) + 1:05d}", "tenant": x_tenant, **body}
    STATE["deviations"].append(rec)
    STATE["idem"][("qms", idempotency_key)] = rec
    return rec


# ---------------------------------------------------------------- Jira-style issues
@app.post("/jira/rest/api/2/issue")
async def jira_create(body: dict, idempotency_key: str | None = Header(None), x_tenant: str = Header(...)):
    await maybe_fault("jira")
    if (cached := idem_get("jira", idempotency_key)) is not None:
        return cached
    key = f"QA-{len(STATE['issues']) + 101}"
    STATE["issues"].append({"key": key, "tenant": x_tenant, **body})
    resp = {"id": str(len(STATE["issues"])), "key": key}
    STATE["idem"][("jira", idempotency_key)] = resp
    return resp


# ---------------------------------------------------------------- chat webhooks
@app.post("/chat/{kind}/{hook}")
async def chat(kind: str, hook: str, body: dict, idempotency_key: str | None = Header(None)):
    await maybe_fault(kind)
    if idempotency_key and idem_get(kind, idempotency_key) is not None:
        return {"ok": True, "duplicate": True}
    STATE["chat"].append({"kind": kind, "hook": hook, "body": body})
    STATE["idem"][(kind, idempotency_key)] = True
    return {"ok": True}


# ---------------------------------------------------------------- control plane
@app.post("/_control/faults")
async def set_fault(body: dict):
    """{"target": "erp", "down": true} | {"target": "qms", "error_rate": 0.5} | {"target": "erp", "clear": true}"""
    t = body.pop("target")
    if body.pop("clear", False):
        STATE["faults"].pop(t, None)
    else:
        STATE["faults"][t] = body
    return STATE["faults"]


@app.post("/_control/reset")
async def reset():
    reset_state()
    return {"ok": True}


@app.post("/_control/erp_override")
async def erp_override(body: dict):
    """Simulate a human changing batch status directly in the ERP (reconciliation scenario)."""
    STATE["erp"][body["tenant"]][body["batch_no"]] = body["status"]
    return {"ok": True}


@app.get("/_control/state")
async def state():
    return {"faults": STATE["faults"], "erp": STATE["erp"], "lots": STATE["lots"], "deviations": STATE["deviations"],
            "issues": STATE["issues"], "chat": STATE["chat"][-50:], "calls": STATE["calls"]}


@app.get("/health")
async def health():
    return {"ok": True}
