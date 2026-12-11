"""Pure, deterministic thermal calculations. No I/O, no clock — trivially testable and reproducible."""
from __future__ import annotations

import math
from collections.abc import Sequence
from datetime import datetime, timedelta

from kelvin.domain.schemas import Point, Segment, StabilityProfileData

R_KJ = 0.0083144626  # gas constant, kJ/(mol*K)


def f_to_c(f: float) -> float:
    return (f - 32.0) * 5.0 / 9.0


def mean_kinetic_temperature(points: Sequence[Point], activation_energy_kj_mol: float = 83.144) -> float | None:
    """Time-weighted MKT (Haynes). Each reading is weighted by the interval until the next reading.

    MKT = (ΔH/R) / -ln( Σ w_i·exp(-ΔH/(R·T_i)) / Σ w_i ), T in Kelvin.
    """
    if len(points) < 2:
        return None
    pts = sorted(points, key=lambda p: p.ts)
    k = activation_energy_kj_mol / R_KJ
    num = 0.0
    wsum = 0.0
    for a, b in zip(pts, pts[1:]):
        w = (b.ts - a.ts).total_seconds()
        if w <= 0:
            continue
        num += w * math.exp(-k / (a.temp_c + 273.15))
        wsum += w
    if wsum == 0:
        return None
    return k / -math.log(num / wsum) - 273.15


def find_gaps(points: Sequence[Point], start: datetime, end: datetime, max_gap: timedelta) -> list[tuple[datetime, datetime]]:
    """Gaps larger than max_gap within [start, end], including leading/trailing gaps."""
    ts = [p.ts for p in sorted(points, key=lambda p: p.ts) if start <= p.ts <= end]
    edges = [start, *ts, end]
    return [(a, b) for a, b in zip(edges, edges[1:]) if b - a > max_gap]


def detect_segments(
    logger_id: str,
    points: Sequence[Point],
    profile: StabilityProfileData,
    sample_interval: timedelta,
) -> list[Segment]:
    """Contiguous out-of-range runs. Each out-of-range sample represents one sample interval of exposure
    (conservative: exposure is attributed to the sample's band for the whole interval)."""
    pts = sorted(points, key=lambda p: p.ts)
    segs: list[Segment] = []
    cur: list[Point] = []

    def close() -> None:
        if not cur:
            return
        minutes = len(cur) * sample_interval.total_seconds() / 60.0
        temps = [p.temp_c for p in cur]
        high = max(temps) > profile.storage_max_c
        band_minutes: dict[str, float] = {}
        per = sample_interval.total_seconds() / 60.0
        for p in cur:
            b = profile.band_for(p.temp_c)
            name = b.name if b else ("REJECT_LOW" if p.temp_c < profile.reject_below_c or p.temp_c < profile.storage_min_c
                                     else "REJECT_HIGH")
            band_minutes[name] = band_minutes.get(name, 0.0) + per
        segs.append(Segment(logger_id=logger_id, start=cur[0].ts, end=cur[-1].ts + sample_interval,
                            minutes=minutes, peak_c=max(temps), trough_c=min(temps),
                            direction="high" if high else "low", band_minutes=band_minutes))
        cur.clear()

    prev_ts: datetime | None = None
    for p in pts:
        out = p.temp_c < profile.storage_min_c or p.temp_c > profile.storage_max_c
        contiguous = prev_ts is None or (p.ts - prev_ts) <= sample_interval * 1.5
        if out and contiguous:
            cur.append(p)
        elif out:
            close()
            cur.append(p)
        else:
            close()
        prev_ts = p.ts
    close()
    return segs


def merge_overlapping(segments: list[Segment]) -> list[tuple[datetime, datetime, list[Segment]]]:
    """Group segments from different loggers that overlap in time (same physical event)."""
    groups: list[tuple[datetime, datetime, list[Segment]]] = []
    for s in sorted(segments, key=lambda s: s.start):
        if groups and s.start <= groups[-1][1]:
            st, en, members = groups[-1]
            groups[-1] = (st, max(en, s.end), [*members, s])
        else:
            groups.append((s.start, s.end, [s]))
    return groups
