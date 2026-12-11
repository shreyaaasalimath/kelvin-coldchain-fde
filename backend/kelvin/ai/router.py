"""LLM router: tenant policy → ordered provider chain with breaker, timeout, cache, budget and cost tracking."""
from __future__ import annotations

import asyncio
import hashlib
import json
import re
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path

import structlog
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from kelvin.ai.providers import PROVIDERS, Completion, ProviderUnavailable
from kelvin.cache import cache_get, cache_set
from kelvin.config import get_settings
from kelvin.integrations.breaker import Breaker, CircuitOpen
from kelvin.models import LLMCall
from kelvin.observability.metrics import LLM_COST, LLM_FALLBACKS, LLM_LATENCY
from kelvin.services import now
from kelvin.tenancy.manifest import TenantManifest

log = structlog.get_logger()
PROMPT_DIR = Path(__file__).parent / "prompts"


@dataclass
class Prompt:
    name: str
    version: str
    template: str


def load_prompt(name: str) -> Prompt:
    raw = (PROMPT_DIR / f"{name}.md").read_text()
    _, front, body = raw.split("---", 2)
    meta = dict(line.split(": ", 1) for line in front.strip().splitlines() if ": " in line)
    return Prompt(meta["name"], meta["version"], body.strip())


@dataclass
class RouterResult:
    completion: Completion
    provider: str
    prompt_version: str
    fallback_chain: list[str]
    cached: bool
    cost_usd: float
    latency_ms: float


class BudgetExceeded(Exception):
    pass


def spent_today(sess: Session, tenant: str) -> float:
    total = sess.execute(select(func.coalesce(func.sum(LLMCall.cost_usd), 0.0))
                         .where(LLMCall.tenant_id == tenant, LLMCall.at >= now() - timedelta(days=1))).scalar()
    return float(total or 0.0)


def chain_for(m: TenantManifest, sess: Session) -> list[str]:
    chain: list[str] = list(m.llm.allowed_providers)
    if m.llm.daily_budget_usd > 0 and spent_today(sess, m.slug) >= m.llm.daily_budget_usd:
        LLM_FALLBACKS.labels("paid", "budget").inc()
        chain = [p for p in chain if PROVIDERS[p].name in ("ollama", "local")]
    return chain


async def run(sess: Session, m: TenantManifest, task: str, variables: dict, *, json_mode: bool = False,
              use_cache: bool = True) -> RouterResult:
    prompt = load_prompt(task)
    rendered = prompt.template.format(**{k: v for k, v in variables.items() if not k.endswith("_struct") and not k.endswith("_raw")})
    key = "llm:" + hashlib.sha256(f"{m.slug}|{task}|{prompt.version}|{rendered}".encode()).hexdigest()
    if use_cache and (hit := cache_get(key)):
        c = Completion(**hit["completion"])
        sess.add(LLMCall(tenant_id=m.slug, purpose=task, provider=hit["provider"], model=c.model,
                         prompt_version=prompt.version, status="cache_hit", latency_ms=0.0))
        return RouterResult(c, hit["provider"], prompt.version, [], True, 0.0, 0.0)

    tried: list[str] = []
    for name in chain_for(m, sess):
        prov = PROVIDERS[name]
        if not prov.available():
            tried.append(f"{name}:unconfigured")
            continue
        br = Breaker(f"llm:{name}", threshold=3, cooldown_s=60)
        t0 = time.perf_counter()
        try:
            br.before_call()
            c = await asyncio.wait_for(prov.complete(task, rendered, variables, json_mode), get_settings().llm_timeout_s)
            br.success()
        except (TimeoutError, ProviderUnavailable, CircuitOpen) as e:
            if not isinstance(e, CircuitOpen):
                br.failure()
            reason = type(e).__name__
            LLM_FALLBACKS.labels(name, reason).inc()
            tried.append(f"{name}:{reason}")
            sess.add(LLMCall(tenant_id=m.slug, purpose=task, provider=name, model="-", prompt_version=prompt.version,
                             status="error", latency_ms=(time.perf_counter() - t0) * 1000))
            continue
        ms = (time.perf_counter() - t0) * 1000
        cost = prov.cost(c)
        LLM_LATENCY.labels(name, task).observe(ms / 1000)
        LLM_COST.labels(m.slug, name).inc(cost)
        sess.add(LLMCall(tenant_id=m.slug, purpose=task, provider=name, model=c.model, prompt_version=prompt.version,
                         input_tokens=c.input_tokens, output_tokens=c.output_tokens, cost_usd=cost, latency_ms=ms,
                         status="fallback" if tried else "ok", fallback_from=",".join(tried)[:64] or None))
        if use_cache:
            cache_set(key, {"completion": c.__dict__, "provider": name}, ttl_s=24 * 3600)
        return RouterResult(c, name, prompt.version, tried, False, cost, ms)
    raise RuntimeError(f"no provider succeeded: {tried}")  # unreachable: local always succeeds


async def stream(sess: Session, m: TenantManifest, task: str, variables: dict) -> AsyncIterator[tuple[str, str]]:
    """Yields (provider, text_chunk). Falls back to the next provider only if nothing was streamed yet."""
    prompt = load_prompt(task)
    rendered = prompt.template.format(**{k: v for k, v in variables.items() if not k.endswith("_struct")})
    for name in chain_for(m, sess):
        prov = PROVIDERS[name]
        if not prov.available():
            continue
        started = False
        try:
            async for chunk in prov.stream(task, rendered, variables):
                started = True
                yield name, chunk
            sess.add(LLMCall(tenant_id=m.slug, purpose=task, provider=name, model=name, prompt_version=prompt.version, status="ok"))
            return
        except ProviderUnavailable:
            if started:
                raise
            LLM_FALLBACKS.labels(name, "stream_unavailable").inc()


def parse_json(text: str) -> dict:
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise ValueError("no JSON object in model output")
    return json.loads(m.group(0))
