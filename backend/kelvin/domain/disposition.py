"""Deterministic disposition engine (ADR-0002).

assess() is a pure function of its inputs. Given the same readings, approved stability profile,
prior ledger, ML scores and tenant rules it always returns the same recommendation, so every
decision can be reproduced for an inspector.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from kelvin.domain.schemas import Point, Recommendation, Segment, StabilityProfileData
from kelvin.domain.thermal import detect_segments, find_gaps, mean_kinetic_temperature, merge_overlapping
from kelvin.tenancy.manifest import RulesConfig

# score_artifacts: Callable[[list[Segment], dict[str, list[Point]]], None] — sets Segment.artifact_probability


@dataclass
class AssessmentInput:
    shipment_ref: str
    batch_no: str
    departed_at: datetime
    arrived_at: datetime
    expected_loggers: list[str]
    series: dict[str, list[Point]]  # logger_id -> points (°C, UTC)
    profile: StabilityProfileData | None
    prior_band_minutes: dict[str, float]  # cumulative consumption from earlier legs (ledger)
    sample_interval: timedelta
    max_gap: timedelta
    rules: RulesConfig


@dataclass
class Assessment:
    recommendation: Recommendation
    reason_codes: list[str]
    events: list[dict] = field(default_factory=list)
    counted_band_minutes: dict[str, float] = field(default_factory=dict)
    cumulative_after: dict[str, float] = field(default_factory=dict)
    budget_remaining: dict[str, float] = field(default_factory=dict)
    mkt_c: float | None = None
    gaps: list[dict] = field(default_factory=list)
    auto_release_eligible: bool = False
    ml_min_confidence: float | None = None
    segments: list[Segment] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "recommendation": self.recommendation.value,
            "reason_codes": self.reason_codes,
            "events": self.events,
            "counted_band_minutes": self.counted_band_minutes,
            "cumulative_after": self.cumulative_after,
            "budget_remaining": self.budget_remaining,
            "mkt_c": None if self.mkt_c is None else round(self.mkt_c, 3),
            "gaps": self.gaps,
            "auto_release_eligible": self.auto_release_eligible,
            "ml_min_confidence": self.ml_min_confidence,
            "segments": [s.model_dump(mode="json") for s in self.segments],
        }


def assess(inp: AssessmentInput, score_artifacts=None) -> Assessment:
    reasons: list[str] = []
    if inp.profile is None:
        return Assessment(Recommendation.QUARANTINE_INVESTIGATE, ["NO_APPROVED_STABILITY_PROFILE"])
    prof = inp.profile

    # --- evidence completeness -------------------------------------------------------------
    gaps: list[dict] = []
    missing = [lg for lg in inp.expected_loggers if not inp.series.get(lg)]
    if missing:
        reasons.append("MISSING_LOGGER_DATA")
    for lg, pts in inp.series.items():
        for a, b in find_gaps(pts, inp.departed_at, inp.arrived_at, inp.max_gap):
            gaps.append({"logger_id": lg, "start": a.isoformat(), "end": b.isoformat(),
                         "minutes": round((b - a).total_seconds() / 60, 1)})
    # A gap only blocks a decision if *no* logger covers that window.
    if gaps and _uncovered(gaps, inp.series, inp.max_gap):
        reasons.append("DATA_GAP")

    # --- excursion segments + ML artifact scoring -------------------------------------------
    segs: list[Segment] = []
    for lg, pts in inp.series.items():
        in_window = [p for p in pts if inp.departed_at <= p.ts <= inp.arrived_at]
        segs.extend(detect_segments(lg, in_window, prof, inp.sample_interval))
    if segs and score_artifacts is not None:
        score_artifacts(segs, inp.series)
    thr = inp.rules.artifact_discount_threshold
    confidences: list[float] = []
    for s in segs:
        p = s.artifact_probability
        if p is not None:
            confidences.append(max(p, 1 - p))
            s.discounted = p >= thr
        # Freeze/absolute-limit readings are never discounted by ML: safety asymmetry.
        if any(k.startswith("REJECT") for k in s.band_minutes):
            s.discounted = False

    # --- events: overlapping segments across loggers -----------------------------------------
    counted: dict[str, float] = {}
    events = []
    n_loggers = max(1, len([lg for lg in inp.series if inp.series[lg]]))
    for start, end, members in merge_overlapping(segs):
        kept = [m for m in members if not m.discounted]
        disagreement = len(members) < n_loggers and any(
            m.artifact_probability is not None and 0.3 < m.artifact_probability < thr for m in members)
        ev_minutes: dict[str, float] = {}
        for m in kept:  # worst-case logger per band (conservative)
            for band, mins in m.band_minutes.items():
                ev_minutes[band] = max(ev_minutes.get(band, 0.0), mins)
        for band, mins in ev_minutes.items():
            counted[band] = counted.get(band, 0.0) + mins
        if disagreement:
            reasons.append("LOGGER_DISAGREEMENT")
        events.append({
            "start": start.isoformat(), "end": end.isoformat(),
            "loggers": [m.logger_id for m in members],
            "counted": bool(kept), "band_minutes": ev_minutes,
            "peak_c": max(m.peak_c for m in members), "trough_c": min(m.trough_c for m in members),
            "artifact_probabilities": {m.logger_id: m.artifact_probability for m in members},
        })

    # --- budget ledger -----------------------------------------------------------------------
    cumulative = dict(inp.prior_band_minutes)
    for band, mins in counted.items():
        cumulative[band] = cumulative.get(band, 0.0) + mins
    remaining = {b.name: round(b.max_cumulative_minutes - cumulative.get(b.name, 0.0), 1) for b in prof.bands}

    # --- MKT over the whole leg (all loggers pooled, de-duplicated by timestamp via median) ---
    pooled = _median_series(inp.series, inp.departed_at, inp.arrived_at)
    mkt = mean_kinetic_temperature(pooled, prof.activation_energy_kj_mol)

    # --- rules (order = severity) -------------------------------------------------------------
    if any(k.startswith("REJECT") for k in counted):
        reasons.append("ABSOLUTE_LIMIT_BREACH")
    if any(v < 0 for v in remaining.values()):
        reasons.append("STABILITY_BUDGET_EXCEEDED")
    if inp.rules.require_mkt_within_range and mkt is not None and not (prof.storage_min_c <= mkt <= prof.storage_max_c):
        reasons.append("MKT_OUT_OF_RANGE")

    reasons = list(dict.fromkeys(reasons))
    if {"ABSOLUTE_LIMIT_BREACH", "STABILITY_BUDGET_EXCEEDED"} & set(reasons):
        rec = Recommendation.REJECT
    elif {"MISSING_LOGGER_DATA", "DATA_GAP", "LOGGER_DISAGREEMENT", "MKT_OUT_OF_RANGE"} & set(reasons):
        rec = Recommendation.QUARANTINE_INVESTIGATE
    elif counted:
        rec = Recommendation.RELEASE_WITH_DEVIATION
        reasons.append("EXCURSION_WITHIN_BUDGET")
    else:
        rec = Recommendation.RELEASE
        if segs:
            reasons.append("ALL_EXCURSIONS_ATTRIBUTED_TO_SENSOR_ARTIFACT")

    total_counted = sum(counted.values())
    min_conf = min(confidences) if confidences else None
    eligible = (
        inp.rules.auto_release_minor
        and rec == Recommendation.RELEASE_WITH_DEVIATION
        and total_counted <= inp.rules.auto_release_max_minutes
        and min_conf is not None
        and min_conf >= inp.rules.auto_release_min_ml_confidence
        and reasons == ["EXCURSION_WITHIN_BUDGET"]
    )
    return Assessment(rec, reasons, events, counted, cumulative, remaining, mkt, gaps, eligible, min_conf, segs)


def _uncovered(gaps: list[dict], series: dict[str, list[Point]], max_gap: timedelta) -> bool:
    for g in gaps:
        a, b = datetime.fromisoformat(g["start"]), datetime.fromisoformat(g["end"])
        covered = False
        for lg, pts in series.items():
            if lg == g["logger_id"]:
                continue
            inside = sorted(p.ts for p in pts if a <= p.ts <= b)
            edges = [a, *inside, b]
            if inside and all(y - x <= max_gap for x, y in zip(edges, edges[1:])):
                covered = True
                break
        if not covered:
            return True
    return False


def _median_series(series: dict[str, list[Point]], start: datetime, end: datetime) -> list[Point]:
    buckets: dict[datetime, list[float]] = {}
    for pts in series.values():
        for p in pts:
            if start <= p.ts <= end:
                buckets.setdefault(p.ts.replace(second=0, microsecond=0), []).append(p.temp_c)
    out = []
    for ts in sorted(buckets):
        vals = sorted(buckets[ts])
        out.append(Point(ts=ts, temp_c=vals[len(vals) // 2]))
    return out
