"""API, RBAC, multi-tenant isolation (app + RLS), HITL decisions, idempotency, audit chain."""
import json
import uuid

import pytest
from sqlalchemy import create_engine, text

from kelvin.config import get_settings
from tests.conftest import token


def first_case(api, h, status="PENDING_QA", rec=None):
    q = f"/api/v1/cases?status={status}&limit=200" + (f"&recommendation={rec}" if rec else "")
    items = api.get(q, headers=h).json()["items"]
    assert items, f"no {status}/{rec} cases"
    return items[0]


def test_auth_required(api):
    assert api.get("/api/v1/cases").status_code == 401
    assert api.get("/api/v1/cases", headers={"Authorization": "Bearer forged.token.value"}).status_code == 401


def test_rbac_analyst_cannot_decide(api):
    h = token(api, "priya.ops@northwind")
    c = first_case(api, h)
    r = api.post(f"/api/v1/cases/{c['id']}/decision", headers=h, json={"decision": "REJECT", "comment": "x", "version": c["version"]})
    assert r.status_code == 403


def test_cross_tenant_access_is_invisible(api):
    nw, md = token(api, "dana.qa@northwind"), token(api, "sam.qa@meridian")
    mcase = first_case(api, md, status="PENDING_QA")
    assert api.get(f"/api/v1/cases/{mcase['id']}", headers=nw).status_code == 404  # RLS hides it entirely
    ids_nw = {c["id"] for c in api.get("/api/v1/cases?limit=200", headers=nw).json()["items"]}
    assert mcase["id"] not in ids_nw


def test_rls_enforced_at_database_level():
    eng = create_engine(get_settings().database_url)  # kelvin_app role
    try:
        with eng.begin() as c:
            c.execute(text("SELECT set_config('app.tenant_id', 'northwind', true)"))
            tenants = {r[0] for r in c.execute(text("SELECT DISTINCT tenant_id FROM cases"))}
            assert tenants == {"northwind"}
            with pytest.raises(Exception):  # WITH CHECK blocks writing rows for another tenant
                c.execute(text("INSERT INTO audit_events (tenant_id, actor, action, entity, entity_id, data, prev_hash, hash, at) "
                               "VALUES ('meridian','x','x','x','x','{}','x','x', now())"))
        with eng.begin() as c:  # no tenant set → nothing visible
            assert c.execute(text("SELECT count(*) FROM cases")).scalar() == 0
        with eng.begin() as c:  # audit log is append-only for the app role
            c.execute(text("SELECT set_config('app.tenant_id', 'northwind', true)"))
            with pytest.raises(Exception):
                c.execute(text("DELETE FROM audit_events"))
    finally:
        eng.dispose()


def test_decision_flow_conflict_override_and_idempotency(api, mock_state):
    h = token(api, "dana.qa@northwind")
    c = first_case(api, h, rec="RELEASE_WITH_DEVIATION")
    url = f"/api/v1/cases/{c['id']}/decision"
    # stale version → 409
    assert api.post(url, headers=h, json={"decision": "RELEASE_WITH_DEVIATION", "comment": "", "version": c["version"] - 1}).status_code == 409
    # override without justification → 422
    assert api.post(url, headers=h, json={"decision": "REJECT", "comment": "no", "version": c["version"]}).status_code == 422
    key = str(uuid.uuid4())
    body = {"decision": "RELEASE_WITH_DEVIATION", "comment": "evidence reviewed", "version": c["version"]}
    r1 = api.post(url, headers={**h, "Idempotency-Key": key}, json=body)
    r2 = api.post(url, headers={**h, "Idempotency-Key": key}, json=body)  # network retry
    assert r1.status_code == 200 and r2.status_code == 200 and r1.json() == r2.json()
    assert api.post(url, headers={**h, "Idempotency-Key": key}, json={**body, "comment": "changed"}).status_code == 422
    detail = api.get(f"/api/v1/cases/{c['id']}", headers=h).json()
    assert detail["status"] == "ACTIONS_DISPATCHED"
    targets = sorted(a["target"] for a in detail["actions"] if "decision" in a["action"] or a["target"] != "erp" or True)
    assert {"erp", "quality", "notify"} <= set(targets)
    assert sum(1 for a in detail["actions"] if a["target"] == "quality") == 1  # no duplicate deviation from retry


def test_freeze_cannot_be_released(api):
    h = token(api, "dana.qa@northwind")
    items = api.get("/api/v1/cases?status=PENDING_QA&recommendation=REJECT&limit=200", headers=h).json()["items"]
    c = next(x for x in items if "ABSOLUTE_LIMIT_BREACH" in x["reason_codes"])
    r = api.post(f"/api/v1/cases/{c['id']}/decision", headers=h,
                 json={"decision": "RELEASE_WITH_DEVIATION", "comment": "I think it is fine really", "version": c["version"]})
    assert r.status_code == 422 and "SOP-QA-014" in r.text


def test_audit_chain_verifies_and_detects_tampering(api):
    h = token(api, "alex.audit@northwind")
    assert api.get("/api/v1/audit/verify", headers=h).json()["chain_valid"] is True
    eng = create_engine(get_settings().admin_database_url)
    try:
        with eng.begin() as c:
            first_id, original = c.execute(text("SELECT id, data FROM audit_events WHERE tenant_id='northwind' "
                                                "ORDER BY id LIMIT 1")).one()
            c.execute(text("UPDATE audit_events SET data = '{\"tampered\": true}' WHERE id = :i"), {"i": first_id})
        v = api.get("/api/v1/audit/verify", headers=h).json()
        assert v["chain_valid"] is False and v["first_invalid_id"] is not None
    finally:  # restore so later tests see an intact chain
        with eng.begin() as c:
            c.execute(text("UPDATE audit_events SET data = CAST(:d AS jsonb) WHERE id = :i"),
                      {"d": json.dumps(original), "i": first_id})
        eng.dispose()
    assert api.get("/api/v1/audit/verify", headers=h).json()["chain_valid"] is True


def test_profile_four_eyes_rule(api):
    admin = token(api, "marcus.admin@northwind")  # tenant_admin + qa_approver
    docs = api.get("/api/v1/documents", headers=admin).json()
    d = next(x for x in docs if x["kind"] == "stability")
    draft = api.post(f"/api/v1/documents/{d['id']}/extract-profile", headers=admin).json()
    assert draft["complete"] is True
    assert api.post(f"/api/v1/stability-profiles/{draft['profile_id']}/approve", headers=admin).status_code == 403
    r = api.post(f"/api/v1/stability-profiles/{draft['profile_id']}/approve", headers=token(api, "dana.qa@northwind"))
    assert r.status_code == 200


def test_webhook_signature_required(api):
    r = api.post("/api/v1/ingest/readings", content=b'{"readings": []}',
                 headers={"X-Kelvin-Tenant": "northwind", "X-Signature": "bad"})
    assert r.status_code == 401


def test_security_headers_and_health(api):
    r = api.get("/health/ready")
    assert r.status_code == 200 and r.headers["X-Content-Type-Options"] == "nosniff"
