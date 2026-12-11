"""Declarative per-customer configuration (ADR-0008).

A tenant manifest captures everything that differs between customers so the core
platform is reused without forks: source system, units, time handling, business
rules, write-back adapters, LLM policy and feature flags.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field, field_validator

from kelvin.config import get_settings


class IngestionConfig(BaseModel):
    source: Literal["logger_cloud", "csv_drop"]
    temperature_unit: Literal["C", "F"]
    timestamp_mode: Literal["utc", "local_with_offset"]
    sample_interval_minutes: int = Field(gt=0, le=60)
    max_gap_minutes: int = Field(gt=0)
    late_data_grace_minutes: int = Field(ge=0)
    options: dict = Field(default_factory=dict)


class RulesConfig(BaseModel):
    auto_release_minor: bool = False
    auto_release_max_minutes: int = 0
    auto_release_min_ml_confidence: float = Field(1.0, ge=0, le=1)
    require_mkt_within_range: bool = True
    artifact_discount_threshold: float = Field(0.9, ge=0.5, le=1)


class ActionTarget(BaseModel):
    adapter: str
    enabled: bool = True


class ActionsConfig(BaseModel):
    erp: ActionTarget
    quality: ActionTarget
    notify: ActionTarget


class LLMPolicy(BaseModel):
    allowed_providers: list[Literal["anthropic", "openai", "ollama", "local"]]
    redact_pii: bool = True
    daily_budget_usd: float = 0.0

    @field_validator("allowed_providers")
    @classmethod
    def local_last(cls, v: list[str]) -> list[str]:
        # The deterministic local provider is the guaranteed fallback and must be last.
        v = [p for p in v if p != "local"] + ["local"]
        return v


class TenantManifest(BaseModel):
    slug: str = Field(pattern=r"^[a-z][a-z0-9-]{1,30}$")
    name: str
    timezone: str
    ingestion: IngestionConfig
    rules: RulesConfig
    actions: ActionsConfig
    llm: LLMPolicy
    features: dict[str, bool] = Field(default_factory=dict)

    def flag(self, name: str) -> bool:
        return bool(self.features.get(name, False))


def load_manifest(path: Path) -> TenantManifest:
    return TenantManifest.model_validate(yaml.safe_load(path.read_text()))


@lru_cache
def all_manifests() -> dict[str, TenantManifest]:
    d = get_settings().tenants_dir
    out = {}
    for p in sorted(d.glob("*.yaml")):
        m = load_manifest(p)
        out[m.slug] = m
    return out


def get_manifest(slug: str) -> TenantManifest:
    try:
        return all_manifests()[slug]
    except KeyError as e:
        raise KeyError(f"unknown tenant {slug!r}") from e
