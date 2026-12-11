"""Onboard tenants from manifests + synthetic customer exports.

    python -m kelvin.seed [--tenant northwind] [--reset]

Steps per tenant (the same steps an FDE runs when onboarding a real customer):
1. register tenant (owner role)               4. ingest documents + index chunks
2. load master data: products, batches        5. extract stability profiles (AI) → approve (bootstrap QA)
3. load shipments from TMS export (+ inspect untrusted notes)
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select, text

from kelvin.ai.extraction import extract_profile
from kelvin.ai.safety import inspect_untrusted
from kelvin.config import get_settings
from kelvin.db import admin_session, tenant_session
from kelvin.models import Batch, Document, Product, Shipment, StabilityProfile, Tenant
from kelvin.retrieval.index import index_document
from kelvin.services import audit, now
from kelvin.tenancy.manifest import TenantManifest, all_manifests


def reset_db() -> None:
    with admin_session() as s:
        s.execute(text("TRUNCATE tenants, products, stability_profiles, batches, shipments, readings, rejected_readings, "
                       "ingest_cursors, cases, budget_ledger, documents, chunks, jobs, outbox, audit_events, llm_calls, "
                       "idempotency_keys, feature_flag_overrides CASCADE"))


def onboard(m: TenantManifest, data_dir: Path) -> dict:
    d = data_dir / m.slug
    with admin_session() as s:
        if not s.get(Tenant, m.slug):
            s.add(Tenant(slug=m.slug, name=m.name))
    report: dict[str, Any] = {"tenant": m.slug}
    with tenant_session(m.slug) as s:
        for p in json.loads((d / "products.json").read_text()):
            if not s.execute(select(Product).where(Product.sku == p["sku"])).scalar_one_or_none():
                s.add(Product(tenant_id=m.slug, sku=p["sku"], name=p["name"], storage_min_c=p["lo"], storage_max_c=p["hi"]))
        for b in json.loads((d / "batches.json").read_text()):
            if not s.execute(select(Batch).where(Batch.batch_no == b["batch_no"])).scalar_one_or_none():
                s.add(Batch(tenant_id=m.slug, **b))
        flagged = 0
        for sh in json.loads((d / "shipments.json").read_text()):
            if s.execute(select(Shipment).where(Shipment.shipment_ref == sh["shipment_ref"])).scalar_one_or_none():
                continue
            safety = inspect_untrusted(sh["notes"] or "", m.llm.redact_pii)
            flags = {"injection": safety.flagged, "injection_score": safety.injection_score, "pii": safety.pii_found}
            flagged += safety.flagged
            s.add(Shipment(tenant_id=m.slug, shipment_ref=sh["shipment_ref"], batch_no=sh["batch_no"], leg_no=sh["leg_no"],
                           origin=sh["origin"], destination=sh["destination"], carrier=sh["carrier"],
                           departed_at=datetime.fromisoformat(sh["departed_at"]),
                           arrived_at=datetime.fromisoformat(sh["arrived_at"]) if sh["arrived_at"] else None,
                           expected_loggers=sh["expected_loggers"], notes=sh["notes"], notes_flags=flags))
        report["notes_flagged_injection"] = flagged
        n_chunks = 0
        for f in sorted((d / "documents").glob("*.md")):
            body = f.read_text()
            h = hashlib.sha256(body.encode()).hexdigest()
            if s.execute(select(Document).where(Document.content_hash == h)).scalar_one_or_none():
                continue
            kind = "stability" if f.name.startswith("stability_") else "sop"
            sku = f.stem.removeprefix("stability_") if kind == "stability" else None
            roles = ["tenant_admin"] if "restricted" in f.name else []
            doc = Document(tenant_id=m.slug, title=f.stem, kind=kind, sku=sku, allowed_roles=roles, text=body, content_hash=h)
            s.add(doc)
            s.flush()
            n_chunks += index_document(s, doc)
        report["chunks"] = n_chunks
    # AI extraction → draft profile → bootstrap approval (recorded as such in the audit log)
    profiles = []
    with tenant_session(m.slug) as s:
        for doc in s.execute(select(Document).where(Document.kind == "stability")).scalars():
            if s.execute(select(StabilityProfile).where(StabilityProfile.sku == doc.sku)).first():
                continue
            res = asyncio.run(extract_profile(s, m, doc.text))
            ok = res.profile is not None
            data = res.profile.model_dump() if res.profile is not None else {}
            sp = StabilityProfile(tenant_id=m.slug, sku=doc.sku, version=1, status="approved" if ok else "draft",
                                  data=data, source_document_id=doc.id,
                                  extraction=res.to_dict(), created_by=f"ai:{res.provider}",
                                  approved_by="bootstrap-qa (onboarding)" if ok else None, approved_at=now() if ok else None)
            s.add(sp)
            s.flush()
            audit(s, m.slug, "bootstrap-qa (onboarding)", "profile.approved" if ok else "profile.draft_created",
                  "stability_profile", sp.id, {"sku": doc.sku, "abstained": res.abstained, "rejected": res.rejected})
            profiles.append({"sku": doc.sku, "approved": ok, "abstained": res.abstained})
    report["profiles"] = profiles
    # stage customer drop files (Meridian SFTP) into the drop dir the adapter watches
    if m.ingestion.source == "csv_drop":
        src, dst = d / "sftp", get_settings().drop_dir / m.slug
        dst.mkdir(parents=True, exist_ok=True)
        for f in src.glob("*.csv"):
            shutil.copy(f, dst / f.name)
        report["drop_files"] = len(list(dst.glob("*.csv")))
    return report


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tenant")
    ap.add_argument("--reset", action="store_true")
    a = ap.parse_args()
    if a.reset:
        reset_db()
    data_dir = get_settings().data_dir
    for slug, m in all_manifests().items():
        if a.tenant and slug != a.tenant:
            continue
        print(json.dumps(onboard(m, data_dir)))


if __name__ == "__main__":
    main()
