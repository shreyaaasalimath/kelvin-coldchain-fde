"""Ingestion persistence + shipment assessment (case state machine).

All functions take a tenant-scoped Session (RLS active) and are idempotent.
"""
from __future__ import annotations

from datetime import timedelta

import structlog
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from kelvin.domain.disposition import AssessmentInput, assess
from kelvin.domain.schemas import DECIDED_STATUSES, CaseStatus, Point, Recommendation, StabilityProfileData
from kelvin.ingestion.contracts import CanonicalReading, Rejected, normalise, within_shipment_window
from kelvin.integrations import outbox
from kelvin.ml.models import make_artifact_scorer
from kelvin.models import Batch, BudgetLedgerEntry, Case, Product, Reading, RejectedReading, Shipment, StabilityProfile
from kelvin.observability.metrics import CASES_ASSESSED, READINGS_INGESTED, READINGS_REJECTED
from kelvin.services import audit, now, publish
from kelvin.tenancy.manifest import TenantManifest
from kelvin.workflow.queue import enqueue

log = structlog.get_logger()


def ingest_rows(sess: Session, m: TenantManifest, rows: list[dict], source: str) -> dict:
    """Validate against the data contract, dedupe, persist, and schedule (debounced) re-assessment."""
    shipments = {s.shipment_ref: s for s in sess.execute(select(Shipment)).scalars()}
    good: list[dict] = []
    rejected = 0
    for raw in rows:
        r = normalise(raw, m)
        if isinstance(r, CanonicalReading):
            sh = shipments.get(r.shipment_ref)
            if sh is None:
                r = Rejected(raw=raw, reason="unknown shipment_ref")
            elif not within_shipment_window(r.ts, sh.departed_at, sh.arrived_at):
                r = Rejected(raw=raw, reason="timestamp outside shipment window (clock skew or wrong logger)")
        if isinstance(r, Rejected):
            rejected += 1
            sess.add(RejectedReading(tenant_id=m.slug, source=source, raw={k: str(v) for k, v in r.raw.items()}, reason=r.reason))
            continue
        good.append({"tenant_id": m.slug, "shipment_ref": r.shipment_ref, "logger_id": r.logger_id, "ts": r.ts,
                     "temp_c": r.temp_c, "source": source, "ingested_at": now()})
    inserted = 0
    for i in range(0, len(good), 2000):
        chunk = good[i:i + 2000]
        res = sess.execute(insert(Reading).values(chunk).on_conflict_do_nothing(constraint="uq_reading_logger_ts")
                           .returning(Reading.shipment_ref))
        refs = [x[0] for x in res]
        inserted += len(refs)
    touched = {g["shipment_ref"] for g in good}
    for ref in touched:
        enqueue(sess, m.slug, "assess_shipment", {"shipment_ref": ref}, dedupe_key=f"assess:{ref}",
                run_after=now() + timedelta(seconds=2))
    READINGS_INGESTED.labels(m.slug, source).inc(inserted)
    READINGS_REJECTED.labels(m.slug, source).inc(rejected)
    return {"received": len(rows), "inserted": inserted, "duplicates": len(good) - inserted, "rejected": rejected,
            "shipments": sorted(touched)}


def approved_profile(sess: Session, sku: str) -> StabilityProfile | None:
    return sess.execute(select(StabilityProfile).where(StabilityProfile.sku == sku, StabilityProfile.status == "approved")
                        .order_by(StabilityProfile.version.desc()).limit(1)).scalar_one_or_none()


def prior_ledger(sess: Session, batch_no: str, exclude_case: str | None) -> dict[str, float]:
    q = select(BudgetLedgerEntry.band, func.sum(BudgetLedgerEntry.minutes)).where(BudgetLedgerEntry.batch_no == batch_no)
    if exclude_case:
        q = q.where(BudgetLedgerEntry.case_id != exclude_case)
    return {b: float(v) for b, v in sess.execute(q.group_by(BudgetLedgerEntry.band))}


def load_series(sess: Session, shipment_ref: str) -> dict[str, list[Point]]:
    series: dict[str, list[Point]] = {}
    for lg, ts, t in sess.execute(select(Reading.logger_id, Reading.ts, Reading.temp_c)
                                  .where(Reading.shipment_ref == shipment_ref).order_by(Reading.ts)):
        series.setdefault(lg, []).append(Point(ts=ts, temp_c=t))
    return series


def assess_shipment(sess: Session, m: TenantManifest, shipment_ref: str, actor: str = "system") -> Case:
    sh = sess.execute(select(Shipment).where(Shipment.shipment_ref == shipment_ref)).scalar_one()
    batch = sess.execute(select(Batch).where(Batch.batch_no == sh.batch_no)).scalar_one()
    case = sess.execute(select(Case).where(Case.shipment_ref == shipment_ref).with_for_update()).scalar_one_or_none()
    if case is None:
        case = Case(tenant_id=m.slug, shipment_ref=shipment_ref, batch_no=sh.batch_no, status=CaseStatus.AWAITING_DATA,
                    reason_codes=[])
        sess.add(case)
        sess.flush()
        audit(sess, m.slug, actor, "case.created", "case", case.id, {"shipment_ref": shipment_ref})

    ing = m.ingestion
    if sh.arrived_at is None:
        case.status, case.reason_codes = CaseStatus.AWAITING_DATA, ["ARRIVAL_NOT_CONFIRMED"]
        return case
    watermark = sh.arrived_at + timedelta(minutes=ing.late_data_grace_minutes)
    case.watermark_at = watermark
    series = load_series(sess, shipment_ref)
    complete_coverage = all(series.get(lg) and series[lg][-1].ts >= sh.arrived_at - timedelta(minutes=ing.max_gap_minutes)
                            for lg in sh.expected_loggers)
    decided = case.status in DECIDED_STATUSES
    if not decided and now() < watermark and not complete_coverage:
        # Event-time watermark: wait for late logger uploads before judging.
        case.status, case.reason_codes = CaseStatus.AWAITING_DATA, ["WAITING_FOR_LATE_DATA"]
        enqueue(sess, m.slug, "assess_shipment", {"shipment_ref": shipment_ref}, dedupe_key=f"assess:{shipment_ref}",
                run_after=watermark)
        return case

    prof_row = approved_profile(sess, batch.sku)
    profile = StabilityProfileData.model_validate(prof_row.data) if prof_row else None
    step = timedelta(minutes=ing.sample_interval_minutes)
    scorer = make_artifact_scorer(profile, step) if profile else None
    result = assess(AssessmentInput(
        shipment_ref=shipment_ref, batch_no=sh.batch_no, departed_at=sh.departed_at, arrived_at=sh.arrived_at,
        expected_loggers=list(sh.expected_loggers), series=series, profile=profile,
        prior_band_minutes=prior_ledger(sess, sh.batch_no, case.id), sample_interval=step,
        max_gap=timedelta(minutes=ing.max_gap_minutes), rules=m.rules), score_artifacts=scorer)
    data = result.to_dict()
    data["ml_model_version"] = getattr(scorer, "model_version", None)
    data["profile_version"] = prof_row.version if prof_row else None

    if decided:
        if data["recommendation"] != (case.assessment or {}).get("recommendation"):
            audit(sess, m.slug, actor, "alert.post_decision_data", "case", case.id,
                  {"new_recommendation": data["recommendation"], "decision": case.decision})
            publish(m.slug, {"type": "alert.post_decision_data", "case_id": case.id})
        return case

    case.assessment = data
    case.recommendation = result.recommendation.value
    case.reason_codes = result.reason_codes
    case.profile_id = prof_row.id if prof_row else None
    case.assessed_at = now()
    case.ml_model_version = data["ml_model_version"]
    case.value_at_risk_usd = round(batch.quantity * batch.unit_value_usd, 2)
    case.version += 1
    CASES_ASSESSED.labels(m.slug, result.recommendation.value).inc()

    if result.recommendation == Recommendation.RELEASE:
        case.status = CaseStatus.CLOSED  # clean shipment: nothing to change in ERP
    elif result.auto_release_eligible:
        case.status = CaseStatus.AUTO_RELEASED
        case.decision, case.decided_by, case.decided_at = Recommendation.RELEASE_WITH_DEVIATION.value, "policy:auto_release_minor", now()
        commit_ledger(sess, m.slug, case, result.counted_band_minutes)
        outbox.dispatch_decision(sess, m, case, batch)
        case.status = CaseStatus.ACTIONS_DISPATCHED
    else:
        if batch.erp_status != "QUALITY_HOLD":
            # Precautionary hold is a *safe-direction* action, so it is automated (SOP-QA-014 §2).
            outbox.enqueue_action(sess, m, case, "erp", "set_batch_status",
                                  {"batch_no": batch.batch_no, "status": "QUALITY_HOLD", "reason": f"Excursion review {case.id[:8]}"},
                                  key_suffix="hold")
            batch.erp_status = "QUALITY_HOLD"
        case.status = (CaseStatus.PENDING_QA if result.recommendation != Recommendation.QUARANTINE_INVESTIGATE
                       else CaseStatus.NEEDS_INVESTIGATION)
    audit(sess, m.slug, actor, "case.assessed", "case", case.id,
          {"recommendation": case.recommendation, "reasons": case.reason_codes, "status": case.status,
           "model": data["ml_model_version"], "profile_version": data["profile_version"]})
    publish(m.slug, {"type": "case.updated", "case_id": case.id, "status": case.status, "recommendation": case.recommendation})
    return case


def commit_ledger(sess: Session, tenant: str, case: Case, band_minutes: dict[str, float]) -> None:
    for band, mins in band_minutes.items():
        if mins <= 0:
            continue
        sess.execute(insert(BudgetLedgerEntry).values(tenant_id=tenant, batch_no=case.batch_no, band=band, minutes=mins,
                                                      case_id=case.id, shipment_ref=case.shipment_ref, at=now())
                     .on_conflict_do_nothing(constraint="uq_ledger_case_band"))


def product_for(sess: Session, sku: str) -> Product | None:
    return sess.execute(select(Product).where(Product.sku == sku)).scalar_one_or_none()
