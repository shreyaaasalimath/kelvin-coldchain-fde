"""MCP tool surface + OpenAPI contract snapshot."""
import asyncio
import json
from pathlib import Path

SNAP = Path(__file__).resolve().parents[2] / "docs" / "architecture" / "openapi.json"


def test_mcp_tools_are_read_only_and_work():
    from kelvin import mcp_server
    tools = asyncio.run(mcp_server.server.list_tools())
    names = {t.name for t in tools}
    assert names == {"list_open_cases", "get_case_evidence", "search_documents", "get_batch_budget"}
    assert not any(w in n for n in names for w in ("approve", "decide", "update", "delete", "write"))
    cases = mcp_server.list_open_cases(3)
    assert cases and get_case_evidence_ok(mcp_server, cases[0]["case_id"])


def get_case_evidence_ok(mod, cid):
    ev = mod.get_case_evidence(cid)
    return ev["case_id"] == cid and "reasons" in ev


def test_openapi_contract_has_not_drifted(api):
    """Breaking API changes must be deliberate: regenerate the snapshot with `make openapi` and review the diff."""
    live = api.get("/api/openapi.json").json()
    if not SNAP.exists():
        SNAP.write_text(json.dumps(live, indent=1, sort_keys=True))
    snap = json.loads(SNAP.read_text())
    live_ops = {(p, m) for p, v in live["paths"].items() for m in v}
    snap_ops = {(p, m) for p, v in snap["paths"].items() for m in v}
    assert snap_ops <= live_ops, f"removed operations: {snap_ops - live_ops}"
    for (p, m) in snap_ops:
        req_snap = {x["name"] for x in snap["paths"][p][m].get("parameters", []) if x.get("required")}
        req_live = {x["name"] for x in live["paths"][p][m].get("parameters", []) if x.get("required")}
        assert req_live <= req_snap, f"new required params on {m.upper()} {p}: {req_live - req_snap}"
