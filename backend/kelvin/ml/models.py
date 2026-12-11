"""Model registry (files + metadata), artifact scorer, forecaster and drift (PSI)."""
from __future__ import annotations

import json
from datetime import timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any

import joblib
import numpy as np

from kelvin.config import get_settings
from kelvin.domain.schemas import Point, Segment, StabilityProfileData
from kelvin.ml.features import FEATURES, featurize

ARTIFACT_MODEL = "artifact_classifier"
FORECAST_MODEL = "breach_forecaster"


def model_path(name: str, models_dir: Path | None = None) -> Path:
    return (models_dir or get_settings().models_dir) / f"{name}.joblib"


@lru_cache
def load(name: str) -> tuple[Any, dict] | None:
    p = model_path(name)
    meta_p = p.with_suffix(".json")
    if not p.exists() or not meta_p.exists():
        return None
    return joblib.load(p), json.loads(meta_p.read_text())


def make_artifact_scorer(profile: StabilityProfileData, step: timedelta):
    """Returns a scorer for disposition.assess, or None when no model is deployed.
    With no model every out-of-range segment counts (fail-safe toward quarantine)."""
    loaded = load(ARTIFACT_MODEL)
    if loaded is None:
        return None
    model, meta = loaded

    def score(segs: list[Segment], series: dict[str, list[Point]]) -> None:
        X = featurize(segs, series, profile, step)
        if len(X) == 0:
            return
        probs = model.predict_proba(X)[:, 1]
        for s, p in zip(segs, probs):
            s.artifact_probability = round(float(p), 4)

    score.model_version = meta["version"]  # type: ignore[attr-defined]
    return score


def forecast_features(temps: list[float], step_min: float, limit_hi: float) -> list[float]:
    t = np.array(temps[-12:], dtype=float)
    x = np.arange(len(t)) * step_min
    slope = float(np.polyfit(x, t, 1)[0]) if len(t) >= 3 else 0.0
    curv = float(np.polyfit(x, t, 2)[0]) if len(t) >= 4 else 0.0
    return [float(t[-1]), limit_hi - float(t[-1]), slope, curv, float(t.std())]


def linear_time_to_breach(temps: list[float], step_min: float, limit_hi: float, horizon: float = 240) -> float:
    """Baseline: straight-line extrapolation of the last hour."""
    t = np.array(temps[-12:], dtype=float)
    if len(t) < 3:
        return horizon
    slope = float(np.polyfit(np.arange(len(t)) * step_min, t, 1)[0])
    if t[-1] >= limit_hi:
        return 0.0
    if slope <= 1e-4:
        return horizon
    return float(min(horizon, (limit_hi - t[-1]) / slope))


def predict_time_to_breach(temps: list[float], step_min: float, limit_hi: float) -> dict:
    loaded = load(FORECAST_MODEL)
    base = linear_time_to_breach(temps, step_min, limit_hi)
    if temps and temps[-1] >= limit_hi:  # already breached: the model was never trained above the limit
        return {"minutes": 0.0, "method": "observed_breach", "linear_baseline_minutes": 0.0}
    if loaded is None or len(temps) < 6:
        return {"minutes": round(base, 1), "method": "linear_baseline"}
    model, meta = loaded
    pred = float(model.predict(np.array([forecast_features(temps, step_min, limit_hi)]))[0])
    return {"minutes": round(max(0.0, min(240.0, pred)), 1), "method": f"gbr:{meta['version']}",
            "linear_baseline_minutes": round(base, 1)}


def psi(reference: np.ndarray, current: np.ndarray, bins: int = 10) -> float:
    """Population Stability Index. <0.1 stable, 0.1–0.25 moderate shift, >0.25 significant drift."""
    if len(reference) == 0 or len(current) == 0:
        return 0.0
    edges = np.unique(np.quantile(reference, np.linspace(0, 1, bins + 1)))
    if len(edges) < 3:
        return 0.0
    edges[0], edges[-1] = -np.inf, np.inf
    r = np.histogram(reference, edges)[0] / len(reference)
    c = np.histogram(current, edges)[0] / len(current)
    r, c = np.clip(r, 1e-4, None), np.clip(c, 1e-4, None)
    return float(np.sum((c - r) * np.log(c / r)))


def drift_report(current_rows: list[dict]) -> dict:
    loaded = load(ARTIFACT_MODEL)
    if loaded is None or not current_rows:
        return {"status": "no_model_or_data", "features": {}}
    _, meta = loaded
    ref = meta.get("reference_features", {})
    out = {}
    for f in FEATURES:
        cur = np.array([r[f] for r in current_rows if f in r], dtype=float)
        out[f] = round(psi(np.array(ref.get(f, []), dtype=float), cur), 4)
    worst = max(out.values()) if out else 0.0
    return {"status": "drift" if worst > 0.25 else "watch" if worst > 0.1 else "stable",
            "features": out, "n_current": len(current_rows), "model_version": meta["version"]}
