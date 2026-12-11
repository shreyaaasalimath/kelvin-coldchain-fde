"""Data contracts: the canonical shape every source must be mapped into, plus per-tenant
normalisation (units, time zones, column names). Rows that violate the contract are not
silently dropped — they are written to rejected_readings with a reason (data quality)."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

from pydantic import BaseModel, Field, ValidationError, field_validator

from kelvin.domain.thermal import f_to_c
from kelvin.tenancy.manifest import TenantManifest

PLAUSIBLE_C = (-40.0, 60.0)  # outside this a logger is broken, not reporting product temperature


class CanonicalReading(BaseModel):
    shipment_ref: str = Field(min_length=1, max_length=64)
    logger_id: str = Field(min_length=1, max_length=64)
    ts: datetime
    temp_c: float

    @field_validator("ts")
    @classmethod
    def tz_aware_utc(cls, v: datetime) -> datetime:
        if v.tzinfo is None:
            raise ValueError("timestamp must carry an offset")
        return v.astimezone(UTC)

    @field_validator("temp_c")
    @classmethod
    def plausible(cls, v: float) -> float:
        if not (PLAUSIBLE_C[0] <= v <= PLAUSIBLE_C[1]):
            raise ValueError(f"temperature {v} outside plausible sensor range")
        return round(v, 3)


class Rejected(BaseModel):
    raw: dict
    reason: str


def normalise(raw: dict, manifest: TenantManifest) -> CanonicalReading | Rejected:
    """Map a raw source row (already column-mapped to canonical keys) into the contract."""
    try:
        t = raw.get("temperature")
        if t is None or (isinstance(t, str) and not t.strip()):
            return Rejected(raw=raw, reason="missing temperature")
        temp = float(t)
        if manifest.ingestion.temperature_unit == "F":
            temp = f_to_c(temp)
        ts_raw = raw.get("timestamp")
        if not ts_raw:
            return Rejected(raw=raw, reason="missing timestamp")
        ts = datetime.fromisoformat(str(ts_raw).replace("Z", "+00:00"))
        return CanonicalReading(shipment_ref=str(raw.get("shipment_ref", "")),
                                logger_id=str(raw.get("logger_id", "")), ts=ts, temp_c=temp)
    except (ValueError, TypeError, ValidationError) as e:
        msg = str(e).splitlines()[0][:180]
        if isinstance(e, ValidationError):
            msg = "; ".join(f"{'.'.join(map(str, er['loc']))}: {er['msg']}" for er in e.errors())[:180]
        return Rejected(raw=raw, reason=msg)


def apply_column_map(row: dict, column_map: dict[str, str]) -> dict:
    return {column_map.get(k, k): v for k, v in row.items()}


def within_shipment_window(ts: datetime, departed: datetime, arrived: datetime | None,
                           slack: timedelta = timedelta(hours=2)) -> bool:
    """Readings far outside the shipment window indicate clock skew or a mis-assigned logger."""
    end = arrived or (departed + timedelta(days=10))
    return departed - slack <= ts <= end + slack
