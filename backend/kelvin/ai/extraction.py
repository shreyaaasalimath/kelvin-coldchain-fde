"""Stability-document → StabilityProfileData draft, with hallucination controls.

A value is accepted only if (1) the model returned it, (2) the quote occurs verbatim in the document,
and (3) the number appears inside that quote. Anything else abstains and goes to a human.
The result is always a DRAFT profile; only a QA approver can make it usable for decisions.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from pydantic import ValidationError
from sqlalchemy.orm import Session

from kelvin.ai import router
from kelvin.ai.safety import inspect_untrusted, spotlight
from kelvin.domain.schemas import Band, StabilityProfileData
from kelvin.tenancy.manifest import TenantManifest

SCALARS = ["storage_min_c", "storage_max_c", "reject_below_c", "reject_above_c", "activation_energy_kj_mol"]
REQUIRED = {"storage_min_c", "storage_max_c", "reject_below_c", "reject_above_c"}


@dataclass
class ExtractionResult:
    profile: StabilityProfileData | None
    accepted: dict[str, object] = field(default_factory=dict)
    abstained: list[str] = field(default_factory=list)
    rejected: list[dict] = field(default_factory=list)  # hallucination-check failures
    provider: str = ""
    prompt_version: str = ""
    injection_flagged: bool = False

    def to_dict(self) -> dict:
        return {"accepted": self.accepted, "abstained": self.abstained, "rejected": self.rejected,
                "provider": self.provider, "prompt_version": self.prompt_version,
                "injection_flagged": self.injection_flagged, "complete": self.profile is not None}


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def grounded(doc: str, quote: str, *numbers: float) -> bool:
    if not quote or _norm(quote) not in _norm(doc):
        return False
    found = {float(x) for x in re.findall(r"-?\d+(?:\.\d+)?", quote)}
    return all(n in found or (n / 60) in found for n in numbers)  # minutes may be stated as hours


async def extract_profile(sess: Session, m: TenantManifest, document: str) -> ExtractionResult:
    safety = inspect_untrusted(document, redact_pii=m.llm.redact_pii)
    if safety.flagged:
        return ExtractionResult(None, abstained=SCALARS + ["bands"], injection_flagged=True,
                                rejected=[{"field": "*", "reason": f"document flagged: {safety.injection_matches}"}])
    wrapped, tag = spotlight(safety.text)
    res = await router.run(sess, m, "stability_extraction",
                           {"document": wrapped, "tag": tag, "document_raw": safety.text}, json_mode=True)
    out = ExtractionResult(None, provider=res.provider, prompt_version=res.prompt_version)
    try:
        raw = router.parse_json(res.completion.text)
    except ValueError as e:
        out.rejected.append({"field": "*", "reason": f"unparseable output: {e}"})
        out.abstained = SCALARS + ["bands"]
        return out
    citations: dict[str, str] = {}
    for k in SCALARS:
        f = raw.get(k) or {}
        val, quote = f.get("value"), f.get("quote", "")
        if val is None:
            out.abstained.append(k)
        elif grounded(safety.text, quote, float(val)):
            out.accepted[k] = float(val)
            citations[k] = quote
        else:
            out.rejected.append({"field": k, "value": val, "reason": "value not supported by verbatim quote"})
    bands = []
    for b in raw.get("bands") or []:
        try:
            band = Band(name=b["name"], min_c=b["min_c"], max_c=b["max_c"], max_cumulative_minutes=b["max_cumulative_minutes"])
        except (KeyError, ValidationError) as e:
            out.rejected.append({"field": "bands", "value": b, "reason": f"schema: {e}"})
            continue
        if grounded(safety.text, b.get("quote", ""), band.min_c, band.max_c, band.max_cumulative_minutes):
            bands.append(band)
            citations[f"band:{band.name}"] = b["quote"]
        else:
            out.rejected.append({"field": "bands", "value": b, "reason": "band not supported by verbatim quote"})
    out.accepted["bands"] = [b.model_dump() for b in bands]
    if REQUIRED <= set(out.accepted) and bands:
        try:
            out.profile = StabilityProfileData(**{k: out.accepted[k] for k in SCALARS if k in out.accepted},  # type: ignore[arg-type]
                                               bands=bands, citations=citations)
        except ValidationError as e:
            out.rejected.append({"field": "*", "reason": f"inconsistent profile: {e.errors()[0]['msg']}"})
    return out
