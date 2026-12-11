"""Model provider abstraction.

Remote providers (Anthropic, OpenAI, Ollama) receive the rendered prompt. The deterministic
LocalProvider receives the task name + structured variables and produces output with rules/templates;
it is the guaranteed fallback and the default for tests, evals and air-gapped tenants.

Prices are USD per 1M tokens, configurable; used for cost tracking only (no billing).
"""
from __future__ import annotations

import json
import re
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

import httpx

from kelvin.config import get_settings

PRICES = {"anthropic": (3.0, 15.0), "openai": (0.4, 1.6), "ollama": (0.0, 0.0), "local": (0.0, 0.0)}


@dataclass
class Completion:
    text: str
    input_tokens: int
    output_tokens: int
    model: str


class ProviderUnavailable(Exception):
    pass


class Provider:
    name = "base"

    def available(self) -> bool:
        return True

    async def complete(self, task: str, prompt: str, variables: dict, json_mode: bool) -> Completion:  # pragma: no cover
        raise NotImplementedError

    async def stream(self, task: str, prompt: str, variables: dict) -> AsyncIterator[str]:
        c = await self.complete(task, prompt, variables, False)
        for tok in re.findall(r"\S+\s*", c.text):
            yield tok

    def cost(self, c: Completion) -> float:
        pin, pout = PRICES[self.name]
        return round((c.input_tokens * pin + c.output_tokens * pout) / 1_000_000, 6)


class AnthropicProvider(Provider):
    name = "anthropic"
    URL = "https://api.anthropic.com/v1/messages"

    def available(self) -> bool:
        return bool(get_settings().anthropic_api_key)

    def _req(self, prompt: str, stream: bool) -> dict:
        s = get_settings()
        return {"model": s.anthropic_model, "max_tokens": 1500, "stream": stream,
                "messages": [{"role": "user", "content": prompt}]}

    def _headers(self) -> dict:
        return {"x-api-key": get_settings().anthropic_api_key or "", "anthropic-version": "2023-06-01",
                "content-type": "application/json"}

    async def complete(self, task, prompt, variables, json_mode) -> Completion:
        async with httpx.AsyncClient(timeout=get_settings().llm_timeout_s) as c:
            r = await c.post(self.URL, headers=self._headers(), json=self._req(prompt, False))
        if r.status_code >= 400:
            raise ProviderUnavailable(f"anthropic {r.status_code}: {r.text[:200]}")
        j = r.json()
        text = "".join(b.get("text", "") for b in j["content"] if b.get("type") == "text")
        return Completion(text, j["usage"]["input_tokens"], j["usage"]["output_tokens"], j["model"])

    async def stream(self, task, prompt, variables) -> AsyncIterator[str]:
        async with httpx.AsyncClient(timeout=get_settings().llm_timeout_s) as c:
            async with c.stream("POST", self.URL, headers=self._headers(), json=self._req(prompt, True)) as r:
                if r.status_code >= 400:
                    raise ProviderUnavailable(f"anthropic {r.status_code}")
                async for line in r.aiter_lines():
                    if line.startswith("data: "):
                        ev = json.loads(line[6:])
                        if ev.get("type") == "content_block_delta":
                            yield ev["delta"].get("text", "")


class OpenAIProvider(Provider):
    name = "openai"

    def available(self) -> bool:
        return bool(get_settings().openai_api_key)

    async def complete(self, task, prompt, variables, json_mode) -> Completion:
        s = get_settings()
        body: dict[str, Any] = {"model": s.openai_model, "messages": [{"role": "user", "content": prompt}]}
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        async with httpx.AsyncClient(timeout=s.llm_timeout_s) as c:
            r = await c.post("https://api.openai.com/v1/chat/completions", json=body,
                             headers={"Authorization": f"Bearer {s.openai_api_key}"})
        if r.status_code >= 400:
            raise ProviderUnavailable(f"openai {r.status_code}: {r.text[:200]}")
        j = r.json()
        return Completion(j["choices"][0]["message"]["content"], j["usage"]["prompt_tokens"],
                          j["usage"]["completion_tokens"], j["model"])


class OllamaProvider(Provider):
    """On-prem models (Meridian). Availability is probed at call time."""
    name = "ollama"

    async def complete(self, task, prompt, variables, json_mode) -> Completion:
        s = get_settings()
        body = {"model": s.ollama_model, "messages": [{"role": "user", "content": prompt}], "stream": False}
        if json_mode:
            body["format"] = "json"
        try:
            async with httpx.AsyncClient(timeout=s.llm_timeout_s) as c:
                r = await c.post(f"{s.ollama_url}/api/chat", json=body)
        except httpx.TransportError as e:
            raise ProviderUnavailable(f"ollama unreachable: {e}") from e
        if r.status_code >= 400:
            raise ProviderUnavailable(f"ollama {r.status_code}")
        j = r.json()
        return Completion(j["message"]["content"], j.get("prompt_eval_count", 0), j.get("eval_count", 0), s.ollama_model)


# ----------------------------------------------------------------------------- deterministic local
NUM = r"(-?\d+(?:\.\d+)?)"
BAND_PATTERNS = [
    re.compile(rf"between {NUM}\s*°\s*C and {NUM}\s*°\s*C shall not exceed {NUM} minutes", re.I),
    re.compile(rf"to {NUM}\s*[–-]\s*{NUM}\s*°\s*C are permitted for a maximum cumulative duration of {NUM} hours", re.I),
    re.compile(rf"from {NUM}\s*°\s*C up to {NUM}\s*°\s*C for no more than {NUM} minutes", re.I),
]


def _sentence_with(doc: str, start: int, end: int) -> str:
    s = doc.rfind("\n", 0, start) + 1
    e = doc.find("\n", end)
    return doc[s:e if e != -1 else len(doc)].strip()


class LocalProvider(Provider):
    """Rule/template-based 'model'. Deterministic, free, offline. Lower recall on unseen phrasing,
    which is visible in eval reports (it abstains rather than guesses)."""
    name = "local"

    async def complete(self, task, prompt, variables, json_mode) -> Completion:
        fn = {"stability_extraction": self._extract, "case_narrative": self._narrative,
              "copilot_answer": self._answer}[task]
        text = fn(variables)
        return Completion(text, len(prompt) // 4, len(text) // 4, "local-rules-v1")

    def _extract(self, v: dict) -> str:
        doc = v["document_raw"]
        out: dict = {"bands": []}

        def field(pat: str, key: str, group: int = 1):
            m = re.search(pat, doc, re.I)
            out[key] = ({"value": float(m.group(group)), "quote": _sentence_with(doc, m.start(), m.end())}
                        if m else {"value": None, "quote": ""})
            return m

        m = re.search(rf"Store refrigerated at {NUM}\s*°\s*C to {NUM}\s*°\s*C", doc, re.I)
        if m:
            q = _sentence_with(doc, m.start(), m.end())
            out["storage_min_c"] = {"value": float(m.group(1)), "quote": q}
            out["storage_max_c"] = {"value": float(m.group(2)), "quote": q}
        else:
            out["storage_min_c"] = out["storage_max_c"] = {"value": None, "quote": ""}
        field(rf"exposure below {NUM}\s*°\s*C renders", "reject_below_c")
        field(rf"exposure above {NUM}\s*°\s*C renders", "reject_above_c")
        field(rf"activation energy of {NUM}\s*kJ/mol", "activation_energy_kj_mol")
        lo = out["storage_min_c"]["value"]
        for i, pat in enumerate(BAND_PATTERNS):
            for bm in pat.finditer(doc):
                a, b, d = float(bm.group(1)), float(bm.group(2)), float(bm.group(3))
                minutes = d * 60 if i == 1 else d
                side = "LOW" if lo is not None and b <= lo else "HIGH"
                out["bands"].append({"name": f"{side}_{int(a)}_{int(b)}", "min_c": a, "max_c": b,
                                     "max_cumulative_minutes": minutes, "quote": _sentence_with(doc, bm.start(), bm.end())})
        return json.dumps(out)

    def _narrative(self, v: dict) -> str:
        e = v["evidence_struct"]
        s = []
        s.append(f"Shipment {e['shipment_ref']} (leg {e['leg_no']}) carrying batch {e['batch_no']} travelled from "
                 f"{e['origin']} to {e['destination']} with {e['n_loggers']} temperature loggers [E1].")
        if e["events"]:
            ev = e["events"][0]
            low = any(k.startswith(("LOW", "REJECT_LOW")) for k in ev.get("band_minutes", {})) or ev["trough_c"] < 2
            extreme = f"minimum of {ev['trough_c']}" if low else f"peak of {ev['peak_c']}"
            s.append(f"{len(e['events'])} out-of-range event(s) were detected; the first began at {ev['start']} with a "
                     f"{extreme} °C [E2].")
        else:
            s.append("No readings outside the labelled storage range were counted [E2].")
        if e.get("discounted"):
            s.append(f"{e['discounted']} logger segment(s) were attributed to sensor artifacts by the ML model and not "
                     f"counted against the stability budget [E3].")
        fmt = lambda d: ", ".join(f"{k} {v} min" for k, v in d.items()) or "none"  # noqa: E731
        s.append(f"Counted exposure by band: {fmt(e['counted_band_minutes'])}; remaining budget: {fmt(e['budget_remaining'])} [E4].")
        if e.get("mkt_c") is not None:
            s.append(f"The mean kinetic temperature over the leg was {e['mkt_c']} °C [E5].")
        s.append(f"The engine recommendation is {e['recommendation']} based on {', '.join(e['reason_codes']) or 'no findings'} "
                 f"[E6][S1].")
        if e.get("note_flagged"):
            s.append("The carrier note was withheld because it contained instruction-like text and requires human review [E7].")
        return " ".join(s)

    def _answer(self, v: dict) -> str:
        q = set(re.findall(r"[a-z]{4,}", v["question"].lower()))
        scored = []
        for i, src in enumerate(v["sources_struct"], 1):
            for sent in re.split(r"(?<=[.!?])\s+", src["text"]):
                overlap = len(q & set(re.findall(r"[a-z]{4,}", sent.lower())))
                if overlap >= 2:
                    scored.append((overlap, i, sent.strip()))
        if not scored:
            return "I can't answer that from the documents you have access to."
        scored.sort(key=lambda x: -x[0])
        return " ".join(f"{sent} [S{i}]" for _, i, sent in scored[:3])


PROVIDERS: dict[str, Provider] = {p.name: p for p in [AnthropicProvider(), OpenAIProvider(), OllamaProvider(), LocalProvider()]}
