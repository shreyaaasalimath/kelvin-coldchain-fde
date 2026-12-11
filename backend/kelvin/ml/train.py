"""Train and evaluate the ML components with honest baselines.

    python -m kelvin.ml.train            # writes backend/models/*.joblib + *.json + reports/ml_metrics.json

Artifact classifier: trained on data/ml/artifact_training.json (separate seed + generator settings
from the evaluation tenants). Reported against two baselines:
  B0 "threshold-only": every out-of-range segment is a real excursion (what a rules-only system does)
  B1 "agreement heuristic": artifact iff no other logger is out of range during the segment
Forecaster: GradientBoostingRegressor vs linear extrapolation on simulated reefer-failure curves.
"""
from __future__ import annotations

import json
import random
from datetime import UTC, datetime, timedelta

import joblib
import numpy as np
from sklearn.ensemble import GradientBoostingClassifier, GradientBoostingRegressor
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import brier_score_loss, f1_score, mean_absolute_error, precision_score, recall_score
from sklearn.model_selection import train_test_split
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from kelvin.config import get_settings
from kelvin.domain.schemas import Band, Point, StabilityProfileData
from kelvin.domain.thermal import detect_segments
from kelvin.ml.features import FEATURES, featurize
from kelvin.ml.models import ARTIFACT_MODEL, FORECAST_MODEL, forecast_features, linear_time_to_breach

TRAIN_PROFILE = StabilityProfileData(storage_min_c=2, storage_max_c=8, reject_below_c=0, reject_above_c=40,
                                     bands=[Band(name="LOW", min_c=0, max_c=2, max_cumulative_minutes=1e9),
                                            Band(name="HIGH", min_c=8, max_c=40, max_cumulative_minutes=1e9)])
VERSION = "2026.12.06-2"


def build_segment_dataset(rows: list[dict]) -> tuple[np.ndarray, np.ndarray]:
    X, y = [], []
    t0 = datetime(2026, 1, 1, tzinfo=UTC)
    for r in rows:
        step = timedelta(minutes=r["step_minutes"])
        series = {f"L{i}": [Point(ts=t0 + k * step, temp_c=v) for k, v in enumerate(tr)] for i, tr in enumerate(r["traces"])}
        segs = []
        for lg, pts in series.items():
            segs.extend(detect_segments(lg, pts, TRAIN_PROFILE, step))
        if not segs:
            continue
        feats = featurize(segs, series, TRAIN_PROFILE, step)
        for s, f in zip(segs, feats):
            # label: in artifact rows, out-of-range segments are artifacts; in true rows they are real
            X.append(f)
            y.append(r["label_artifact"])
    return np.array(X), np.array(y)


def eval_cls(y, p, thr=0.5) -> dict:
    pred = (p >= thr).astype(int)
    tp_true = int(((y == 0) & (pred == 0)).sum())
    missed_true = int(((y == 0) & (pred == 1)).sum())  # real excursion discounted as artifact = dangerous
    return {"precision_artifact": round(precision_score(y, pred, zero_division=0), 4),
            "recall_artifact": round(recall_score(y, pred, zero_division=0), 4),
            "f1_artifact": round(f1_score(y, pred, zero_division=0), 4),
            "true_excursions_wrongly_discounted": missed_true, "true_excursions_kept": tp_true,
            "n": int(len(y))}


def train_artifact(out_dir, data_dir) -> dict:
    rows = json.loads((data_dir / "ml" / "artifact_training.json").read_text())
    X, y = build_segment_dataset(rows)
    Xtr, Xte, ytr, yte = train_test_split(X, y, test_size=0.3, random_state=0, stratify=y)
    gbm = GradientBoostingClassifier(n_estimators=150, max_depth=3, learning_rate=0.08, random_state=0).fit(Xtr, ytr)
    lr = make_pipeline(StandardScaler(), LogisticRegression(max_iter=500)).fit(Xtr, ytr)
    p_gbm, p_lr = gbm.predict_proba(Xte)[:, 1], lr.predict_proba(Xte)[:, 1]
    agree_idx = FEATURES.index("other_logger_agreement")
    b1 = (Xte[:, agree_idx] == 0).astype(float)
    report = {
        "dataset": {"segments": int(len(y)), "artifact_share": round(float(y.mean()), 3), "test_size": int(len(yte))},
        "B0_threshold_only": eval_cls(yte, np.zeros(len(yte))),
        "B1_agreement_heuristic": eval_cls(yte, b1),
        "logistic_regression": {**eval_cls(yte, p_lr), "brier": round(brier_score_loss(yte, p_lr), 4)},
        "gbm@0.5": {**eval_cls(yte, p_gbm), "brier": round(brier_score_loss(yte, p_gbm), 4)},
        "gbm@0.9_operating_point": eval_cls(yte, p_gbm, 0.9),
        "feature_importance": dict(sorted(zip(FEATURES, map(lambda v: round(float(v), 4), gbm.feature_importances_)),
                                          key=lambda kv: -kv[1])),
    }
    final = GradientBoostingClassifier(n_estimators=150, max_depth=3, learning_rate=0.08, random_state=0).fit(X, y)
    joblib.dump(final, out_dir / f"{ARTIFACT_MODEL}.joblib")
    meta = {"version": VERSION, "features": FEATURES, "trained_on": "data/ml/artifact_training.json (synthetic)",
            "metrics": report, "reference_features": {f: [round(float(v), 4) for v in X[:, i]] for i, f in enumerate(FEATURES)}}
    (out_dir / f"{ARTIFACT_MODEL}.json").write_text(json.dumps(meta))
    return report


def simulate_breach_curves(rng: random.Random, n: int = 4000, step_min: float = 5.0):
    """Reefer degradation curves: some never breach (ambient below limit or slow lag)."""
    X, y, base = [], [], []
    for _ in range(n):
        t = rng.uniform(4, 6)
        amb = rng.uniform(5, 26)
        tau = rng.uniform(4, 30)
        fail_at = rng.randint(0, 10)
        traj = []
        for k in range(120):
            if k >= fail_at:
                t = t + (amb - t) / tau
            traj.append(t + rng.gauss(0, 0.07))
        first = next((k for k in range(120) if traj[k] >= 8), 120)
        obs_end = rng.randint(12, max(13, min(60, first - 1)))
        hist = traj[:obs_end]
        if hist[-1] >= 8:
            continue
        nxt = next((k for k in range(obs_end, 120) if traj[k] >= 8), None)
        target = 240.0 if nxt is None else min(240.0, (nxt - obs_end + 1) * step_min)
        X.append(forecast_features(hist, step_min, 8.0)); y.append(target)
        base.append(linear_time_to_breach(hist, step_min, 8.0))
    return np.array(X), np.array(y), np.array(base)


def train_forecaster(out_dir) -> dict:
    X, y, base = simulate_breach_curves(random.Random(11))
    Xtr, Xte, ytr, yte, _, bte = train_test_split(X, y, base, test_size=0.3, random_state=0)
    m = GradientBoostingRegressor(n_estimators=200, max_depth=3, random_state=0).fit(Xtr, ytr)
    pred = np.clip(m.predict(Xte), 0, 240)
    breach = yte < 240
    report = {"n_test": int(len(yte)),
              "linear_baseline_mae_min": round(mean_absolute_error(yte, bte), 2),
              "gbr_mae_min": round(mean_absolute_error(yte, pred), 2),
              "linear_baseline_mae_on_breaching": round(mean_absolute_error(yte[breach], bte[breach]), 2),
              "gbr_mae_on_breaching": round(mean_absolute_error(yte[breach], pred[breach]), 2)}
    joblib.dump(m, out_dir / f"{FORECAST_MODEL}.joblib")
    (out_dir / f"{FORECAST_MODEL}.json").write_text(json.dumps({"version": VERSION, "metrics": report}))
    return report


def main() -> None:
    s = get_settings()
    s.models_dir.mkdir(parents=True, exist_ok=True)
    report = {"artifact_classifier": train_artifact(s.models_dir, s.data_dir),
              "breach_forecaster": train_forecaster(s.models_dir), "version": VERSION}
    rep_dir = s.models_dir.parent.parent / "docs" / "reports"
    rep_dir.mkdir(parents=True, exist_ok=True)
    (rep_dir / "ml_metrics.json").write_text(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
