"""Hybrid, permission-aware retrieval over tenant documents (ADR-0004).

Pipeline: query rewrite → BM25 + dense (TF-IDF→SVD "LSA") → reciprocal-rank fusion → permission
filter → lightweight rerank → top-k with source attribution (doc, section, char offsets).

Indexing is incremental at document granularity: chunks are written when a document is added; the
in-memory index for a tenant is rebuilt lazily when the tenant's corpus version changes.
"""
from __future__ import annotations

import hashlib
import re
import threading
from dataclasses import dataclass

import numpy as np
from rank_bm25 import BM25Okapi
from sklearn.decomposition import TruncatedSVD
from sklearn.feature_extraction.text import TfidfVectorizer
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from kelvin.models import Chunk, Document

TOKEN = re.compile(r"[a-z0-9]+(?:\.[0-9]+)?")
SYNONYMS = {"freeze": ["freezing", "frozen", "below"], "budget": ["cumulative", "allowance"],
            "gap": ["gaps", "coverage"], "release": ["disposition", "approver"], "excursion": ["out-of-range", "exposure"],
            "mkt": ["kinetic"], "hold": ["quarantine", "quality"]}


def tokenize(t: str) -> list[str]:
    return TOKEN.findall(t.lower())


def chunk_markdown(text: str, max_chars: int = 700) -> list[dict]:
    """Section-aware chunking: split on headings, then pack paragraphs up to max_chars."""
    chunks, section, pos = [], "Document", 0
    for block in re.split(r"(?m)^(?=#{1,3} )", text):
        if not block.strip():
            pos += len(block)
            continue
        first = block.splitlines()[0]
        if first.startswith("#"):
            section = first.lstrip("# ").strip()
        buf, start = "", pos
        for para in re.split(r"\n\s*\n", block):
            if buf and len(buf) + len(para) > max_chars:
                chunks.append({"section": section, "text": buf.strip(), "start": start, "end": start + len(buf)})
                start += len(buf)
                buf = ""
            buf += para + "\n\n"
        if buf.strip():
            chunks.append({"section": section, "text": buf.strip(), "start": start, "end": start + len(buf)})
        pos += len(block)
    return chunks


def index_document(sess: Session, doc: Document) -> int:
    sess.query(Chunk).filter(Chunk.document_id == doc.id).delete()
    parts = chunk_markdown(doc.text)
    for i, c in enumerate(parts):
        sess.add(Chunk(tenant_id=doc.tenant_id, document_id=doc.id, idx=i, section=c["section"], text=c["text"],
                       start_char=c["start"], end_char=c["end"]))
    sess.flush()
    return len(parts)


@dataclass
class TenantIndex:
    version: str
    rows: list[dict]
    bm25: BM25Okapi
    vec: TfidfVectorizer
    svd: TruncatedSVD | None
    dense: np.ndarray


_cache: dict[str, TenantIndex] = {}
_lock = threading.Lock()


def _corpus_version(sess: Session, tenant: str) -> str:
    n, mx = sess.execute(select(func.count(Chunk.id), func.max(Document.created_at)).join(Document, Document.id == Chunk.document_id)
                         .where(Chunk.tenant_id == tenant)).one()
    return hashlib.sha1(f"{n}|{mx}".encode(), usedforsecurity=False).hexdigest()


def _build(sess: Session, tenant: str, version: str) -> TenantIndex | None:
    rows = [{"chunk_id": c.id, "document_id": d.id, "title": d.title, "kind": d.kind, "allowed_roles": d.allowed_roles,
             "section": c.section, "text": c.text, "start": c.start_char, "end": c.end_char}
            for c, d in sess.execute(select(Chunk, Document).join(Document, Document.id == Chunk.document_id)
                                     .where(Chunk.tenant_id == tenant).order_by(Document.title, Chunk.idx))]  # deterministic tie-breaking
    if not rows:
        return None
    texts = [f"{r['title']} {r['section']} {r['text']}" for r in rows]
    bm25 = BM25Okapi([tokenize(t) for t in texts])
    vec = TfidfVectorizer(token_pattern=r"[a-z0-9]+", ngram_range=(1, 2), sublinear_tf=True, min_df=1)
    X = vec.fit_transform([t.lower() for t in texts])
    k = min(64, X.shape[0] - 1, X.shape[1] - 1)
    if k >= 2:
        svd = TruncatedSVD(n_components=k, random_state=0)
        dense = svd.fit_transform(X)
    else:
        svd, dense = None, X.toarray()
    dense = dense / (np.linalg.norm(dense, axis=1, keepdims=True) + 1e-9)
    return TenantIndex(version, rows, bm25, vec, svd, dense)


def get_index(sess: Session, tenant: str) -> TenantIndex | None:
    v = _corpus_version(sess, tenant)
    with _lock:
        idx = _cache.get(tenant)
        if idx is None or idx.version != v:
            idx = _build(sess, tenant, v)
            if idx:
                _cache[tenant] = idx
        return idx


def rewrite_query(q: str) -> list[str]:
    """Query rewriting + decomposition: synonym expansion and splitting compound questions."""
    parts = [p.strip() for p in re.split(r"\?|\band\b|;", q) if len(p.strip()) > 3] or [q]
    out = []
    for p in parts:
        toks = tokenize(p)
        extra = [s for t in toks for s in SYNONYMS.get(t, [])]
        out.append(" ".join(toks + extra))
    return out


def _allowed(row: dict, roles: list[str]) -> bool:
    return not row["allowed_roles"] or bool(set(row["allowed_roles"]) & set(roles))


def search(sess: Session, tenant: str, query: str, roles: list[str], k: int = 5, mode: str = "hybrid",
           kinds: list[str] | None = None) -> list[dict]:
    idx = get_index(sess, tenant)
    if idx is None:
        return []
    n = len(idx.rows)
    fused = np.zeros(n)
    for sub in rewrite_query(query) if mode != "keyword_raw" else [query]:
        toks = tokenize(sub)
        if mode in ("hybrid", "keyword", "keyword_raw"):
            bm = idx.bm25.get_scores(toks)
            for rank, i in enumerate(np.argsort(-bm)[:50]):
                if bm[i] > 0:
                    fused[i] += 1 / (60 + rank)
        if mode in ("hybrid", "dense"):
            qv = idx.vec.transform([sub.lower()])
            qd = idx.svd.transform(qv) if idx.svd is not None else qv.toarray()
            qd = qd / (np.linalg.norm(qd) + 1e-9)
            sims = idx.dense @ qd.ravel()
            for rank, i in enumerate(np.argsort(-sims)[:50]):
                if sims[i] > 0.05:
                    fused[i] += 1 / (60 + rank)
    qtok = set(tokenize(query))
    results = []
    for i in np.argsort(-fused):
        if fused[i] <= 0:
            break
        r = idx.rows[i]
        if not _allowed(r, roles) or (kinds and r["kind"] not in kinds):
            continue  # permission-aware: filtered BEFORE anything reaches a prompt or the user
        rerank = fused[i] + 0.002 * len(qtok & set(tokenize(r["section"])))
        results.append({**{x: r[x] for x in ("chunk_id", "document_id", "title", "kind", "section", "text", "start", "end")},
                        "score": round(float(rerank), 5)})
        if len(results) >= k * 3:
            break
    results.sort(key=lambda x: -x["score"])
    return results[:k]
