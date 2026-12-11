"""Deviation-report narrative drafts with a groundedness check.

Groundedness rules (automated):
- every sentence carries ≥1 citation marker that refers to an existing evidence/SOP item;
- every number in a sentence appears in the evidence JSON or SOP text it cites.
Drafts failing the check are returned with `grounded=false` and per-sentence reasons; the UI shows
them as unverified and the evaluation harness counts them as hallucinations.
"""
from __future__ import annotations

import json
import re

from sqlalchemy.orm import Session

from kelvin.ai import router
from kelvin.ai.safety import inspect_untrusted, spotlight
from kelvin.models import Case, Shipment
from kelvin.observability.metrics import INJECTIONS_BLOCKED
from kelvin.retrieval.index import search
from kelvin.tenancy.manifest import TenantManifest

CITE = re.compile(r"\[(E|S)(\d+)\]")
NUMBER = re.compile(r"(?<![\w-])-?\d+(?:\.\d+)?")


def build_evidence(case: Case, sh: Shipment) -> tuple[dict[str, str], dict]:
    a = case.assessment or {}
    segs = a.get("segments", [])
    struct = {
        "shipment_ref": sh.shipment_ref, "leg_no": sh.leg_no, "batch_no": case.batch_no, "origin": sh.origin,
        "destination": sh.destination, "n_loggers": len(sh.expected_loggers), "events": a.get("events", []),
        "discounted": sum(1 for s in segs if s.get("discounted")), "counted_band_minutes": a.get("counted_band_minutes", {}),
        "budget_remaining": a.get("budget_remaining", {}), "mkt_c": a.get("mkt_c"),
        "recommendation": case.recommendation, "reason_codes": case.reason_codes,
        "note_flagged": bool((sh.notes_flags or {}).get("injection")),
    }
    items = {
        "E1": json.dumps({k: struct[k] for k in ("shipment_ref", "leg_no", "batch_no", "origin", "destination", "n_loggers")}),
        "E2": json.dumps(struct["events"]),
        "E3": json.dumps({"discounted_segments": struct["discounted"],
                          "artifact_probabilities": [s.get("artifact_probability") for s in segs]}),
        "E4": json.dumps({"counted_band_minutes": struct["counted_band_minutes"], "budget_remaining": struct["budget_remaining"]}),
        "E5": json.dumps({"mkt_c": struct["mkt_c"]}),
        "E6": json.dumps({"recommendation": struct["recommendation"], "reason_codes": struct["reason_codes"]}),
        "E7": json.dumps({"note_flagged": struct["note_flagged"]}),
    }
    return items, struct


def check_grounded(text: str, evidence: dict[str, str], sops: dict[str, str]) -> tuple[bool, list[dict]]:
    sentences = [s.strip() for s in re.split(r"(?<=[.!?\]])\s+(?=[A-Z])", text) if s.strip()]
    issues = []
    for s in sentences:
        cites = CITE.findall(s)
        if not cites:
            issues.append({"sentence": s, "reason": "no citation"})
            continue
        src = ""
        for kind, n in cites:
            key = f"{kind}{n}"
            pool = evidence if kind == "E" else sops
            if key not in pool:
                issues.append({"sentence": s, "reason": f"unknown citation {key}"})
            src += pool.get(key, "")
        body = CITE.sub("", s)
        src_nums = {float(x) for x in NUMBER.findall(src)}
        for num in NUMBER.findall(body):
            v = float(num)
            if v not in src_nums and not any(abs(v - x) < 0.051 for x in src_nums):
                # dates/times are allowed if the literal string occurs in the source
                if num not in src:
                    issues.append({"sentence": s, "reason": f"number {num} not in cited evidence"})
    return (not issues), issues


async def draft_narrative(sess: Session, m: TenantManifest, case: Case, sh: Shipment, roles: list[str]) -> dict:
    evidence, struct = build_evidence(case, sh)
    hits = search(sess, m.slug, "temperature excursion cumulative budget disposition freezing data gaps", roles, k=3, kinds=["sop"])
    sops = {f"S{i}": h["text"] for i, h in enumerate(hits, 1)}
    note = sh.notes or ""
    safety = inspect_untrusted(note, m.llm.redact_pii)
    if safety.flagged:
        INJECTIONS_BLOCKED.labels(m.slug, "carrier_note").inc()
        note_txt = "[withheld: flagged for human review]"
    else:
        note_txt = safety.text
    wrapped, tag = spotlight(note_txt)
    res = await router.run(sess, m, "case_narrative", {
        "evidence": "\n".join(f"[{k}] {v}" for k, v in evidence.items()),
        "sops": "\n".join(f"[{k}] {v}" for k, v in sops.items()), "note": wrapped, "tag": tag,
        "evidence_struct": struct})
    ok, issues = check_grounded(res.completion.text, evidence, sops)
    return {"text": res.completion.text, "grounded": ok, "issues": issues, "provider": res.provider,
            "prompt_version": res.prompt_version, "cached": res.cached, "cost_usd": res.cost_usd,
            "citations": {**evidence, **{k: v[:400] for k, v in sops.items()}},
            "note_flagged": safety.flagged, "pii_redacted": safety.pii_found}
