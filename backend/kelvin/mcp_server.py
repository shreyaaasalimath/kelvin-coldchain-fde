"""MCP server exposing READ-ONLY Kelvin tools to MCP clients (e.g. a QA user's desktop assistant).

    KELVIN_MCP_TENANT=northwind KELVIN_MCP_ROLES=qa_approver python -m kelvin.mcp_server   # stdio

Security: the tenant and roles are fixed by the server operator via environment (one server per
user/tenant), never by the client. No tool can change state — decisions stay in the Kelvin UI where
four-eyes, version checks and audit apply. Tool outputs contain untrusted carrier text only after the
injection filter has withheld flagged notes.
"""
from __future__ import annotations

import os

from mcp.server.mcpserver import MCPServer
from sqlalchemy import select

from kelvin.db import tenant_session
from kelvin.models import Case, Shipment
from kelvin.retrieval.index import search
from kelvin.workflow.assessment import prior_ledger

TENANT = os.environ.get("KELVIN_MCP_TENANT", "northwind")
ROLES = os.environ.get("KELVIN_MCP_ROLES", "qa_approver").split(",")
server = MCPServer("kelvin", instructions="Read-only access to cold-chain excursion cases, evidence and SOPs.")


@server.tool(description="List open excursion cases awaiting QA, highest value at risk first.")
def list_open_cases(limit: int = 10) -> list[dict]:
    with tenant_session(TENANT) as s:
        rows = s.execute(select(Case).where(Case.status.in_(["PENDING_QA", "NEEDS_INVESTIGATION"]))
                         .order_by(Case.value_at_risk_usd.desc()).limit(min(limit, 50))).scalars()
        return [{"case_id": c.id, "shipment_ref": c.shipment_ref, "batch_no": c.batch_no, "status": c.status,
                 "recommendation": c.recommendation, "reasons": c.reason_codes} for c in rows]


@server.tool(description="Evidence summary for one case: events, counted minutes, remaining budget, MKT, reasons.")
def get_case_evidence(case_id: str) -> dict:
    with tenant_session(TENANT) as s:
        c = s.get(Case, case_id)
        if c is None:
            return {"error": "not found"}
        sh = s.execute(select(Shipment).where(Shipment.shipment_ref == c.shipment_ref)).scalar_one()
        a = c.assessment or {}
        return {"case_id": c.id, "recommendation": c.recommendation, "reasons": c.reason_codes,
                "events": a.get("events", []), "counted_band_minutes": a.get("counted_band_minutes"),
                "budget_remaining": a.get("budget_remaining"), "mkt_c": a.get("mkt_c"),
                "route": f"{sh.origin} -> {sh.destination}", "carrier_note_withheld": bool((sh.notes_flags or {}).get("injection"))}


@server.tool(description="Search SOPs and stability documents the configured role may read. Returns cited chunks.")
def search_documents(query: str, k: int = 4) -> list[dict]:
    with tenant_session(TENANT) as s:
        return [{"title": h["title"], "section": h["section"], "text": h["text"][:800]} for h in search(s, TENANT, query, ROLES, k=min(k, 8))]


@server.tool(description="Cumulative stability-budget consumption for a batch across all legs (minutes per band).")
def get_batch_budget(batch_no: str) -> dict:
    with tenant_session(TENANT) as s:
        return {"batch_no": batch_no, "consumed_minutes": prior_ledger(s, batch_no, None)}


if __name__ == "__main__":
    server.run("stdio")
