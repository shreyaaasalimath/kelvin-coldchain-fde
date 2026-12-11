"""Feature engineering for excursion segments (artifact vs true product excursion).

Physical intuition encoded as features:
- A real excursion moves the *product*, so all loggers in the load tend to move together and the
  rise is damped by thermal mass (slow rise rate).
- A door-open / probe artifact affects one logger, rises and falls within a sample or two, and is
  uncorrelated with the other loggers.
"""
from __future__ import annotations

from datetime import timedelta
from statistics import median

import numpy as np

from kelvin.domain.schemas import Point, Segment, StabilityProfileData

FEATURES = ["duration_min", "peak_excess_c", "rise_rate_c_per_min", "fall_rate_c_per_min",
            "other_logger_agreement", "other_logger_max_shift_c", "corr_with_others", "n_loggers"]


def _excess(t: float, prof_lo: float, prof_hi: float) -> float:
    return max(t - prof_hi, prof_lo - t, 0.0)


def segment_features(seg: Segment, series: dict[str, list[Point]], storage_min: float, storage_max: float,
                     step: timedelta) -> dict[str, float]:
    own = sorted(series[seg.logger_id], key=lambda p: p.ts)
    idx = [i for i, p in enumerate(own) if seg.start <= p.ts < seg.end]
    if not idx:
        return {f: 0.0 for f in FEATURES}
    i0, i1 = idx[0], idx[-1]
    step_min = step.total_seconds() / 60
    before = own[i0 - 1].temp_c if i0 > 0 else own[i0].temp_c
    after = own[i1 + 1].temp_c if i1 + 1 < len(own) else own[i1].temp_c
    peak_i = max(idx, key=lambda i: _excess(own[i].temp_c, storage_min, storage_max))
    peak = own[peak_i].temp_c
    rise = abs(peak - before) / (max(1, peak_i - i0 + 1) * step_min)
    fall = abs(peak - after) / (max(1, i1 - peak_i + 1) * step_min)

    w0, w1 = seg.start - 6 * step, seg.end + 6 * step
    others = [lg for lg in series if lg != seg.logger_id and series[lg]]
    agree, shifts = 0, []
    own_win = [p.temp_c for p in own if w0 <= p.ts <= w1]
    corrs = []
    for lg in others:
        pts = [p for p in series[lg] if w0 <= p.ts <= w1]
        if not pts:
            continue
        inwin = [p.temp_c for p in pts if seg.start - step <= p.ts <= seg.end + step]
        base = median([p.temp_c for p in pts])
        if any(t > storage_max or t < storage_min for t in inwin):
            agree += 1
        shifts.append(max((abs(t - base) for t in inwin), default=0.0))
        n = min(len(own_win), len(pts))
        if n >= 4:
            a, b = np.array(own_win[:n]), np.array([p.temp_c for p in pts][:n])
            if a.std() > 1e-6 and b.std() > 1e-6:
                corrs.append(float(np.corrcoef(a, b)[0, 1]))
    return {
        "duration_min": seg.minutes,
        "peak_excess_c": _excess(peak, storage_min, storage_max),
        "rise_rate_c_per_min": rise,
        "fall_rate_c_per_min": fall,
        "other_logger_agreement": agree / len(others) if others else 1.0,
        "other_logger_max_shift_c": max(shifts) if shifts else 0.0,
        "corr_with_others": float(np.mean(corrs)) if corrs else 0.0,
        "n_loggers": float(len(others) + 1),
    }


def featurize(segs: list[Segment], series: dict[str, list[Point]], profile: StabilityProfileData,
              step: timedelta) -> np.ndarray:
    rows = []
    for s in segs:
        f = segment_features(s, series, profile.storage_min_c, profile.storage_max_c, step)
        s.features = {k: round(v, 4) for k, v in f.items()}
        rows.append([f[k] for k in FEATURES])
    return np.array(rows, dtype=float)
