"""Domain value objects shared by the deterministic engine, AI extraction and API."""
from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, Field, model_validator


class Band(BaseModel):
    name: str
    min_c: float
    max_c: float
    max_cumulative_minutes: float = Field(ge=0)

    def contains(self, t: float) -> bool:
        return self.min_c <= t < self.max_c


class StabilityProfileData(BaseModel):
    """Product stability budget (SIMULATED values in this repo). All temperatures in °C."""
    storage_min_c: float
    storage_max_c: float
    bands: list[Band]  # allowed excursion bands outside storage range, each with a lifetime budget
    reject_below_c: float  # e.g. freezing destroys biologics
    reject_above_c: float
    activation_energy_kj_mol: float = 83.144  # ICH default for MKT when product-specific value absent
    citations: dict[str, str] = Field(default_factory=dict)  # field -> quoted source span

    @model_validator(mode="after")
    def check(self) -> StabilityProfileData:
        if self.storage_min_c >= self.storage_max_c:
            raise ValueError("storage range inverted")
        if self.reject_below_c > self.storage_min_c or self.reject_above_c < self.storage_max_c:
            raise ValueError("reject limits must lie outside storage range")
        for b in self.bands:
            if b.min_c >= b.max_c:
                raise ValueError(f"band {b.name} inverted")
        return self

    def band_for(self, t: float) -> Band | None:
        for b in self.bands:
            if b.contains(t):
                return b
        return None


class Recommendation(StrEnum):
    RELEASE = "RELEASE"
    RELEASE_WITH_DEVIATION = "RELEASE_WITH_DEVIATION"
    QUARANTINE_INVESTIGATE = "QUARANTINE_INVESTIGATE"
    REJECT = "REJECT"


class CaseStatus(StrEnum):
    AWAITING_DATA = "AWAITING_DATA"
    ASSESSED = "ASSESSED"
    NEEDS_INVESTIGATION = "NEEDS_INVESTIGATION"
    PENDING_QA = "PENDING_QA"
    AUTO_RELEASED = "AUTO_RELEASED"
    APPROVED = "APPROVED"
    ACTIONS_DISPATCHED = "ACTIONS_DISPATCHED"
    ACTION_FAILED = "ACTION_FAILED"
    CLOSED = "CLOSED"


DECIDED_STATUSES = {CaseStatus.APPROVED, CaseStatus.AUTO_RELEASED, CaseStatus.ACTIONS_DISPATCHED,
                    CaseStatus.ACTION_FAILED, CaseStatus.CLOSED}


class Point(BaseModel):
    ts: datetime
    temp_c: float


class Segment(BaseModel):
    """A contiguous run of readings outside the storage range (for one series)."""
    logger_id: str
    start: datetime
    end: datetime
    minutes: float
    peak_c: float
    trough_c: float
    direction: str  # "high" | "low"
    band_minutes: dict[str, float] = Field(default_factory=dict)
    artifact_probability: float | None = None
    discounted: bool = False
    features: dict[str, float] = Field(default_factory=dict)
