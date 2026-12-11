"""Documents, stability profiles (AI extraction + human approval), retrieval, copilot (streaming), LLM usage."""
from __future__ import annotations

import hashlib
import json

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from sse_starlette.sse import EventSourceResponse

from kelvin.ai import router as llm_router
from kelvin.ai.extraction import extract_profile
from kelvin.ai.safety import inspect_untrusted
from kelvin.api.auth import Principal, require
from kelvin.api.deps import db
from kelvin.models import Document, LLMCall, StabilityProfile
from kelvin.retrieval.index import index_document, search
from kelvin.services import audit, now
from kelvin.workflow.queue import enqueue

router = APIRouter(tags=["ai"])


class DocIn(BaseModel):
    title: str = Field(max_length=300)
    kind: str = Field(pattern="^(sop|stability|deviation)$")
    sku: str | None = None
    text: str = Field(max_length=200_000)
    allowed_roles: list[str] = []


@router.get("/documents")
def documents(p: Principal = Depends(require("case:read")), s: Session = Depends(db)):
    rows = s.execute(select(Document).order_by(Document.created_at.desc())).scalars()
    return [{"id": d.id, "title": d.title, "kind": d.kind, "sku": d.sku, "allowed_roles": d.allowed_roles,
             "flags": d.flags, "created_at": d.created_at, "chars": len(d.text)}
            for d in rows if not d.allowed_roles or set(d.allowed_roles) & set(p.roles)]


@router.post("/documents")
def add_document(body: DocIn, p: Principal = Depends(require("document:write")), s: Session = Depends(db)):
    safety = inspect_untrusted(body.text, redact_pii=False)
    h = hashlib.sha256(body.text.encode()).hexdigest()
    doc = Document(tenant_id=p.tenant, title=body.title, kind=body.kind, sku=body.sku, allowed_roles=body.allowed_roles,
                   text=body.text, content_hash=h,
                   flags={"injection": safety.flagged, "injection_matches": safety.injection_matches})
    s.add(doc)
    s.flush()
    n = 0 if safety.flagged else index_document(s, doc)  # flagged documents are not retrievable
    audit(s, p.tenant, p.sub, "document.added", "document", doc.id, {"title": doc.title, "flagged": safety.flagged})
    return {"id": doc.id, "chunks": n, "flags": doc.flags}


@router.post("/documents/{doc_id}/extract-profile")
async def extract(doc_id: str, p: Principal = Depends(require("document:write")), s: Session = Depends(db)):
    doc = s.get(Document, doc_id)
    if doc is None or doc.kind != "stability" or not doc.sku:
        raise HTTPException(404, "stability document with sku required")
    res = await extract_profile(s, p.manifest, doc.text)
    ver = (s.execute(select(func.max(StabilityProfile.version)).where(StabilityProfile.sku == doc.sku)).scalar() or 0) + 1
    sp = StabilityProfile(tenant_id=p.tenant, sku=doc.sku, version=ver, status="draft",
                          data=res.profile.model_dump() if res.profile else {}, source_document_id=doc.id,
                          extraction=res.to_dict(), created_by=f"ai:{res.provider} for {p.sub}")
    s.add(sp)
    s.flush()
    audit(s, p.tenant, p.sub, "profile.draft_created", "stability_profile", sp.id, res.to_dict())
    return {"profile_id": sp.id, "version": ver, "complete": res.profile is not None, **res.to_dict()}


@router.get("/stability-profiles")
def profiles(p: Principal = Depends(require("case:read")), s: Session = Depends(db)):
    return [{"id": x.id, "sku": x.sku, "version": x.version, "status": x.status, "data": x.data,
             "extraction": x.extraction, "created_by": x.created_by, "approved_by": x.approved_by, "approved_at": x.approved_at}
            for x in s.execute(select(StabilityProfile).order_by(StabilityProfile.sku, StabilityProfile.version.desc())).scalars()]


@router.post("/stability-profiles/{pid}/approve")
def approve_profile(pid: str, p: Principal = Depends(require("profile:approve")), s: Session = Depends(db)):
    sp = s.get(StabilityProfile, pid)
    if sp is None or sp.status != "draft":
        raise HTTPException(409, "only draft profiles can be approved")
    if not (sp.extraction or {}).get("complete"):
        raise HTTPException(422, "profile is incomplete (abstained/rejected fields); fix the source document first")
    if sp.created_by.endswith(p.sub):
        raise HTTPException(403, "four-eyes rule: the requester of an extraction cannot approve it")
    for old in s.execute(select(StabilityProfile).where(StabilityProfile.sku == sp.sku, StabilityProfile.status == "approved")).scalars():
        old.status = "retired"
    sp.status, sp.approved_by, sp.approved_at = "approved", p.sub, now()
    audit(s, p.tenant, p.sub, "profile.approved", "stability_profile", sp.id, {"sku": sp.sku, "version": sp.version})
    enqueue(s, p.tenant, "reassess_open", {}, dedupe_key=f"reassess_open:{sp.id}")  # rule change → re-run undecided cases
    return {"id": sp.id, "status": sp.status}


class SearchIn(BaseModel):
    query: str = Field(min_length=3, max_length=500)
    k: int = Field(5, ge=1, le=20)
    mode: str = Field("hybrid", pattern="^(hybrid|keyword|dense)$")


@router.post("/search")
def do_search(body: SearchIn, p: Principal = Depends(require("case:read")), s: Session = Depends(db)):
    return search(s, p.tenant, body.query, p.roles, body.k, body.mode)


class AskIn(BaseModel):
    question: str = Field(min_length=3, max_length=1000)


@router.post("/ask")
async def ask(body: AskIn, p: Principal = Depends(require("case:read")), s: Session = Depends(db)):
    """Grounded copilot answer, streamed as SSE: `sources` event, then `token` events, then `done`."""
    if not p.manifest.flag("copilot"):
        raise HTTPException(403, "copilot disabled for tenant")
    q = inspect_untrusted(body.question, p.manifest.llm.redact_pii)
    hits = search(s, p.tenant, q.text, p.roles, k=4)
    sources = [{"id": f"S{i}", "title": h["title"], "section": h["section"], "text": h["text"][:900]}
               for i, h in enumerate(hits, 1)]
    src_txt = "\n".join(f"[{x['id']}] ({x['title']} § {x['section']}) {x['text']}" for x in sources)
    tenant = p.tenant

    async def gen():
        yield {"event": "sources", "data": json.dumps(sources)}
        from kelvin.db import tenant_session
        with tenant_session(tenant) as s2:
            async for prov, chunk in llm_router.stream(s2, p.manifest, "copilot_answer",
                                                       {"question": q.text, "sources": src_txt, "sources_struct": sources}):
                yield {"event": "token", "data": json.dumps({"provider": prov, "text": chunk})}
        yield {"event": "done", "data": "{}"}
    return EventSourceResponse(gen())


@router.get("/llm/usage")
def llm_usage(p: Principal = Depends(require("case:read")), s: Session = Depends(db)):
    rows = s.execute(select(LLMCall.purpose, LLMCall.provider, LLMCall.status, func.count(), func.sum(LLMCall.cost_usd),
                            func.percentile_cont(0.5).within_group(LLMCall.latency_ms),
                            func.percentile_cont(0.95).within_group(LLMCall.latency_ms))
                     .group_by(LLMCall.purpose, LLMCall.provider, LLMCall.status)).all()
    return [{"purpose": r[0], "provider": r[1], "status": r[2], "calls": r[3], "cost_usd": round(float(r[4] or 0), 5),
             "p50_ms": round(float(r[5] or 0), 1), "p95_ms": round(float(r[6] or 0), 1)} for r in rows]
