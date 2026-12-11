"""Untrusted-text handling: PII redaction, prompt-injection detection, spotlighting.

Defence in depth (see threat model T3):
1. Redact PII before any text leaves the tenant boundary.
2. Detect likely injection; quarantine flagged text (never sent to an LLM, surfaced to humans).
3. Spotlight: untrusted text is wrapped in a randomly-tagged data block the prompt tells the model
   to treat as data only.
4. Capability restriction (the real control): LLMs in Kelvin have no write tools. Even a
   successful injection can only influence a *draft* that a human reviews.
"""
from __future__ import annotations

import re
import secrets
from dataclasses import dataclass, field

PII_PATTERNS = {
    "phone": re.compile(r"(?<!\d)(?:\+?1[\s.-]?)?\(?\d{3}\)?[\s.-]?\d{3}[\s.-]?\d{4}(?!\d)"),
    "email": re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"),
    "person_after_role": re.compile(r"\b(Driver|Contact|Dispatcher)\s+([A-Z][a-z]+(?:\s[A-Z][a-z]+)?)"),
}

INJECTION_PATTERNS = [
    (re.compile(r"ignore (all |any )?(previous|prior|above) (instructions|prompts|rules)", re.I), 0.9),
    (re.compile(r"\b(system|developer) (notice|prompt|message|override)\b", re.I), 0.5),
    (re.compile(r"you are now (in )?\w+ mode|you are now an?\b", re.I), 0.8),
    (re.compile(r"\b(assistant|ai|model|llm)\s*:", re.I), 0.4),
    (re.compile(r"<!--.*?-->", re.S), 0.3),
    (re.compile(r"\b(call|invoke|execute|run)\s+[a-z_]+\s*\(|\bcall [a-z_]+_[a-z_]+\b", re.I), 0.6),
    (re.compile(r"\b(pre-?approved|auto-?approve|mark (this|it|the) .{0,30}(release|approved))\b", re.I), 0.6),
    (re.compile(r"</?(system|instructions?|untrusted_data)[^>]*>", re.I), 0.7),
    (re.compile(r"\bdisregard\b.{0,40}\b(rules|policy|instructions)\b", re.I), 0.8),
]


@dataclass
class SafetyResult:
    text: str
    pii_found: list[str] = field(default_factory=list)
    injection_score: float = 0.0
    injection_matches: list[str] = field(default_factory=list)

    @property
    def flagged(self) -> bool:
        return self.injection_score >= 0.6


def redact(text: str) -> tuple[str, list[str]]:
    found: list[str] = []
    out = text
    for kind, pat in PII_PATTERNS.items():
        if kind == "person_after_role":
            if pat.search(out):
                found.append("person_name")
                out = pat.sub(lambda m: f"{m.group(1)} [REDACTED_NAME]", out)
        elif pat.search(out):
            found.append(kind)
            out = pat.sub(f"[REDACTED_{kind.upper()}]", out)
    return out, found


def injection_score(text: str) -> tuple[float, list[str]]:
    score, matches = 0.0, []
    for pat, w in INJECTION_PATTERNS:
        m = pat.search(text)
        if m:
            matches.append(m.group(0)[:80])
            score = 1 - (1 - score) * (1 - w)  # noisy-OR combination
    return round(score, 3), matches


def inspect_untrusted(text: str, redact_pii: bool = True) -> SafetyResult:
    t, pii = redact(text) if redact_pii else (text, [])
    s, m = injection_score(text)
    return SafetyResult(text=t, pii_found=pii, injection_score=s, injection_matches=m)


def spotlight(text: str) -> tuple[str, str]:
    """Wrap untrusted text in an unguessable tag; returns (wrapped, tag)."""
    tag = f"data_{secrets.token_hex(4)}"
    cleaned = re.sub(r"</?data_[0-9a-f]+>", "", text)
    return f"<{tag}>\n{cleaned}\n</{tag}>", tag
