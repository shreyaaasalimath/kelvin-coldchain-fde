"""Outbox delivery, failures, DLQ/replay, breaker, reconciliation, late data, crash recovery, rule changes."""
import asyncio
import hashlib
import hmac
import json
from datetime import timedelta

from sqlalchemy import select

from kelvin.db import admin_session, tenant_session
from kelvin.integrations import outbox
from kelvin.integrations.breaker import Breaker
from kelvin.models import Case, Job, OutboxMessage, Shipment
from kelvin.services import now, set_clock
from kelvin.tenancy.manifest import get_manifest
from kelvin.workflow import assessment, queue
from kelvin.workflow.decisions import decide, reconcile
from tests.conftest import mock_client, token


def deliver(tenant):
    return asyncio.run(outbox.deliver_due(lambda: tenant_session(tenant), tenant, client=mock_client()))


def decide_one(tenant, rec="RELEASE_WITH_DEVIATION", user="qa@test"):
    m = get_manifest(tenant)
    with tenant_session(tenant) as s:
        c = s.execute(select(Case).where(Case.status == "PENDING_QA", Case.recommendation == rec)).scalars().first()
        decide(s, m, c.id, user, rec, "test decision", c.version)
        return c.id, c.batch_no


def test_happy_path_writes_to_three_systems(mock_state):
    cid, batch = decide_one("northwind")
    deliver("northwind")
    deliver("northwind")
    with tenant_session("northwind") as s:
        assert s.get(Case, cid).status == "CLOSED"
    assert mock_state["erp"]["northwind"][batch] == "UNRESTRICTED"
    assert any(d["batch_no"] == batch for d in mock_state["deviations"])
    assert any(batch in json.dumps(c["body"]) for c in mock_state["chat"])


def test_meridian_uses_different_adapters(mock_state):
    cid, batch = decide_one("meridian", rec="REJECT")
    deliver("meridian")
    assert mock_state["lots"]["meridian"][batch] == "destroy"  # OrderHub schema mapping BLOCKED→hold/destroy
    assert any(i["tenant"] == "meridian" for i in mock_state["issues"])  # Jira instead of QMS


def test_erp_outage_retries_dead_letters_then_replays(mock_state):
    Breaker("northwind:erp_soap").reset()
    mock_state["faults"]["erp"] = {"down": True}
    cid, batch = decide_one("northwind")
    with tenant_session("northwind") as s:
        erp_msg = s.execute(select(OutboxMessage).where(
            OutboxMessage.case_id == cid, OutboxMessage.target == "erp",
            OutboxMessage.idempotency_key.like("%decision%"))).scalar_one()
    for _ in range(8):  # force due + deliver until attempts exhausted
        with tenant_session("northwind") as s:
            s.execute(OutboxMessage.__table__.update().where(OutboxMessage.id == erp_msg.id).values(next_attempt_at=now()))
        Breaker("northwind:erp_soap").reset()
        deliver("northwind")
    with tenant_session("northwind") as s:
        msg = s.get(OutboxMessage, erp_msg.id)
        assert msg.status == "dead" and msg.attempts >= 6
        assert s.get(Case, cid).status == "ACTION_FAILED"
    mock_state["faults"].clear()
    with tenant_session("northwind") as s:
        outbox.replay(s, "northwind", erp_msg.id, "ops@test")
    deliver("northwind")
    with tenant_session("northwind") as s:
        assert s.get(OutboxMessage, erp_msg.id).status == "sent"
        assert s.get(Case, cid).status == "CLOSED"
    assert mock_state["erp"]["northwind"][batch] == "UNRESTRICTED"


def test_circuit_breaker_opens_and_skips_calls(mock_state):
    br = Breaker("meridian:slack", threshold=5)
    br.reset()
    mock_state["faults"]["slack"] = {"down": True}
    for _ in range(5):
        br.failure()
    assert br.state() == "open"
    decide_one("meridian")
    before = mock_state["calls"]["slack"]
    stats = deliver("meridian")
    assert stats["skipped_open_circuit"] >= 1 and mock_state["calls"]["slack"] == before
    br.reset()


def test_permanent_error_dead_letters_immediately(mock_state):
    mock_state["faults"]["qms"] = {"down": True, "status": 422}
    cid, _ = decide_one("northwind")
    deliver("northwind")
    with tenant_session("northwind") as s:
        q = s.execute(select(OutboxMessage).where(OutboxMessage.case_id == cid, OutboxMessage.target == "quality")).scalar_one()
        assert q.status == "dead" and q.attempts == 1


def test_duplicate_delivery_is_idempotent_downstream(mock_state):
    cid, batch = decide_one("northwind")
    deliver("northwind")
    n = len(mock_state["deviations"])
    with tenant_session("northwind") as s:  # simulate a worker crash after send but before marking sent
        s.execute(OutboxMessage.__table__.update().where(OutboxMessage.case_id == cid).values(status="pending", next_attempt_at=now()))
    deliver("northwind")
    assert len(mock_state["deviations"]) == n


def test_reconciliation_detects_manual_erp_change(mock_state):
    cid, batch = decide_one("northwind", rec="REJECT")
    deliver("northwind")
    mock_state["erp"]["northwind"][batch] = "UNRESTRICTED"  # someone released it in SAP directly
    with tenant_session("northwind") as s:
        res = asyncio.run(reconcile(s, get_manifest("northwind"), client=mock_client()))
    assert any(mm["batch_no"] == batch and mm["actual"] == "UNRESTRICTED" for mm in res["mismatches"])


def test_late_data_watermark_and_reassessment(api):
    """A new shipment arrives; data arrives after arrival via webhook; case waits for watermark, then assesses."""
    m = get_manifest("northwind")
    t_arr = now() - timedelta(minutes=30)
    with tenant_session("northwind") as s:
        s.add(Shipment(tenant_id="northwind", shipment_ref="LATE-1", batch_no="NO-B2600", leg_no=9, origin="A",
                       destination="B", carrier="C", departed_at=t_arr - timedelta(hours=2), arrived_at=t_arr,
                       expected_loggers=["LG-X1"], notes=""))
    first = [{"shipment_ref": "LATE-1", "logger_id": "LG-X1", "timestamp": (t_arr - timedelta(hours=2) + i * timedelta(minutes=5)).isoformat(),
              "temperature": 5.0} for i in range(12)]  # only first hour
    with tenant_session("northwind") as s:
        assessment.ingest_rows(s, m, first, "test")
        c = assessment.assess_shipment(s, m, "LATE-1")
        assert c.status == "AWAITING_DATA" and c.reason_codes == ["WAITING_FOR_LATE_DATA"]
    # late upload covering the rest arrives through the signed webhook (with an excursion in it)
    rest = [{"shipment_ref": "LATE-1", "logger_id": "LG-X1", "timestamp": (t_arr - timedelta(hours=1) + i * timedelta(minutes=5)).isoformat(),
             "temperature": [5, 5, 6.5, 8.2, 9.6, 10.4, 10.1, 9.0, 7.4, 6.0, 5.2, 5, 5][i]} for i in range(13)]  # realistic thermal ramp
    raw = json.dumps({"readings": rest}).encode()
    sig = hmac.new(b"dev-webhook-secret", raw, hashlib.sha256).hexdigest()
    r = api.post("/api/v1/ingest/readings", content=raw, headers={"X-Kelvin-Tenant": "northwind", "X-Signature": sig})
    assert r.status_code == 200 and r.json()["inserted"] == 13
    with tenant_session("northwind") as s:
        c = assessment.assess_shipment(s, m, "LATE-1")
        assert c.status == "PENDING_QA" and c.recommendation == "RELEASE_WITH_DEVIATION"


def test_post_decision_late_data_raises_alert_not_mutation():
    m = get_manifest("northwind")
    cid, batch = decide_one("northwind")
    with tenant_session("northwind") as s:
        c = s.get(Case, cid)
        sh = s.execute(select(Shipment).where(Shipment.shipment_ref == c.shipment_ref)).scalar_one()
        lg = sh.expected_loggers[0]
        rows = [{"shipment_ref": sh.shipment_ref, "logger_id": lg, "timestamp": (sh.departed_at + timedelta(minutes=2 + 5 * i)).isoformat(),
                 "temperature": -3.0} for i in range(4)]  # late freeze readings
        assessment.ingest_rows(s, m, rows, "late")
        before = c.decision
        assessment.assess_shipment(s, m, sh.shipment_ref)
        assert s.get(Case, cid).decision == before
    with tenant_session("northwind") as s:
        from kelvin.models import AuditEvent
        assert s.execute(select(AuditEvent).where(AuditEvent.entity_id == cid, AuditEvent.action == "alert.post_decision_data")).first()


def test_expired_lease_is_recovered():
    with admin_session() as s:
        j = queue.enqueue(s, "northwind", "deliver_outbox", {})
        jid = j.id
    with admin_session() as s:
        leased = queue.lease(s, "worker-A", 50, ["deliver_outbox"])
        assert jid in {x.id for x in leased}
    set_clock(now() + timedelta(minutes=5))  # worker-A died; lease expired
    try:
        with admin_session() as s:
            again = queue.lease(s, "worker-B", 50, ["deliver_outbox"])
            got = next(x for x in again if x.id == jid)
            assert got.locked_by == "worker-B" and got.attempts == 2
    finally:
        set_clock(None)
    with admin_session() as s:
        s.get(Job, jid).status = "done"


def test_rule_change_activation_energy_changes_outcome():
    """Simulated customer change (engagement doc week 3): product-specific Ea makes MKT rule bite."""
    from kelvin.domain.disposition import AssessmentInput, assess
    from kelvin.domain.schemas import Band, Point, StabilityProfileData
    from kelvin.tenancy.manifest import RulesConfig
    t0 = now()
    pts = [Point(ts=t0 + i * timedelta(minutes=5), temp_c=7.0 if i % 10 else 14.0) for i in range(200)]
    base = dict(storage_min_c=2, storage_max_c=8, reject_below_c=0, reject_above_c=25,
                bands=[Band(name="HIGH_8_25", min_c=8, max_c=25, max_cumulative_minutes=10_000)])
    def run(ea):
        return assess(AssessmentInput("X", "B", t0, pts[-1].ts, ["L"], {"L": pts}, StabilityProfileData(**base, activation_energy_kj_mol=ea),
                                      {}, timedelta(minutes=5), timedelta(minutes=20), RulesConfig(require_mkt_within_range=True)))
    assert "MKT_OUT_OF_RANGE" not in run(60.0).reason_codes
    assert "MKT_OUT_OF_RANGE" in run(150.0).reason_codes  # same data, product-specific Ea


def test_api_reconcile_requires_admin(api):
    assert api.post("/api/v1/integrations/reconcile", headers=token(api, "dana.qa@northwind")).status_code == 403


def test_worker_survives_job_row_deleted_mid_run(monkeypatch):
    """Regression: if a failing job's row is gone (e.g. tenant offboarded), the worker records nothing and keeps going."""
    from kelvin import worker

    async def boom(m, payload):
        with admin_session() as s:
            s.delete(s.get(Job, job_id))
        raise RuntimeError("handler failed after its job row was removed")

    monkeypatch.setitem(worker.HANDLERS, "test_vanish", boom)
    with admin_session() as s:
        job = Job(tenant_id="northwind", kind="test_vanish", payload={}, status="running", attempts=1)
        s.add(job)
        s.flush()
        job_id = job.id
        s.expunge(job)
    asyncio.run(worker.run_job(job))  # must not raise
    with admin_session() as s:
        assert s.get(Job, job_id) is None


def test_dispatch_requires_a_decision():
    """Regression: dispatching an undecided case is a programming error with a clear message, not a KeyError."""
    m = get_manifest("northwind")
    with tenant_session("northwind") as s:
        c = s.execute(select(Case).where(Case.decision.is_(None))).scalars().first()
        assert c is not None
        try:
            outbox.dispatch_decision(s, m, c, None)  # type: ignore[arg-type]
        except ValueError as e:
            assert "no decision" in str(e)
        else:
            raise AssertionError("expected ValueError")
        s.rollback()


def test_api_reconcile_reports_unreachable_erp_as_502(api, monkeypatch):
    """Regression: an unreachable ERP produced an unhandled 500; it is an upstream failure, so 502 with a clear message."""
    import httpx

    from kelvin.api.routers import admin as admin_router

    async def unreachable(sess, m, client=None):
        raise httpx.ConnectError("All connection attempts failed")

    monkeypatch.setattr(admin_router, "reconcile", unreachable)
    r = api.post("/api/v1/integrations/reconcile", headers=token(api, "marcus.admin@northwind"))
    assert r.status_code == 502 and "ERP unreachable" in r.json()["detail"]
