"""Unit tests for the deterministic engine (no DB)."""
from datetime import UTC, datetime, timedelta

import pytest

from kelvin.domain.disposition import AssessmentInput, assess
from kelvin.domain.schemas import Band, Point, Recommendation, StabilityProfileData
from kelvin.domain.thermal import detect_segments, f_to_c, find_gaps, mean_kinetic_temperature
from kelvin.tenancy.manifest import RulesConfig

T0 = datetime(2026, 9, 1, tzinfo=UTC)
STEP = timedelta(minutes=5)
PROF = StabilityProfileData(storage_min_c=2, storage_max_c=8, reject_below_c=0, reject_above_c=25,
                            bands=[Band(name="LOW_0_2", min_c=0, max_c=2, max_cumulative_minutes=60),
                                   Band(name="HIGH_8_25", min_c=8, max_c=25, max_cumulative_minutes=120)])


def series(temps, start=T0):
    return [Point(ts=start + i * STEP, temp_c=t) for i, t in enumerate(temps)]


def inp(series_by_logger, prior=None, rules=None, n=None):
    n = n or max(len(v) for v in series_by_logger.values())
    return AssessmentInput("SH1", "B1", T0, T0 + (n - 1) * STEP, list(series_by_logger), series_by_logger, PROF,
                           prior or {}, STEP, timedelta(minutes=20), rules or RulesConfig())


def test_f_to_c():
    assert f_to_c(32) == 0 and round(f_to_c(46.4), 6) == 8


def test_mkt_constant_temperature_equals_temperature():
    assert abs(mean_kinetic_temperature(series([5.0] * 50)) - 5.0) < 1e-6


def test_mkt_weighted_above_arithmetic_mean():
    pts = series([2.0] * 50 + [12.0] * 50)
    assert mean_kinetic_temperature(pts) > 7.0  # MKT penalises warm periods more than arithmetic mean (7.0)


def test_detect_segments_band_minutes():
    segs = detect_segments("L1", series([5, 5, 9, 10, 9, 5, 5]), PROF, STEP)
    assert len(segs) == 1 and segs[0].minutes == 15 and segs[0].band_minutes == {"HIGH_8_25": 15}


def test_gaps():
    pts = series([5] * 3) + series([5] * 3, start=T0 + timedelta(hours=2))
    assert len(find_gaps(pts, T0, T0 + timedelta(hours=2, minutes=10), timedelta(minutes=20))) == 1


def test_clean_shipment_release():
    a = assess(inp({"L1": series([5] * 40), "L2": series([5.2] * 40)}))
    assert a.recommendation == Recommendation.RELEASE


def test_within_budget_release_with_deviation():
    a = assess(inp({"L1": series([5] * 10 + [10] * 4 + [5] * 10), "L2": series([5] * 10 + [10] * 4 + [5] * 10)}))
    assert a.recommendation == Recommendation.RELEASE_WITH_DEVIATION
    assert a.counted_band_minutes == {"HIGH_8_25": 20}


def test_cumulative_budget_across_legs_rejects():
    a = assess(inp({"L1": series([5] * 10 + [10] * 4 + [5] * 10)}, prior={"HIGH_8_25": 110}))
    assert a.recommendation == Recommendation.REJECT and "STABILITY_BUDGET_EXCEEDED" in a.reason_codes


def test_freeze_rejects_even_if_ml_says_artifact():
    def ml(segs, s):
        for x in segs:
            x.artifact_probability = 0.99
    a = assess(inp({"L1": series([5] * 10 + [-1] * 2 + [5] * 10), "L2": series([5] * 22)}), ml)
    assert a.recommendation == Recommendation.REJECT and "ABSOLUTE_LIMIT_BREACH" in a.reason_codes


def test_artifact_discounted_by_ml_releases():
    def ml(segs, s):
        for x in segs:
            x.artifact_probability = 0.97
    a = assess(inp({"L1": series([5] * 10 + [14] + [5] * 10), "L2": series([5] * 21)}), ml)
    assert a.recommendation == Recommendation.RELEASE
    assert "ALL_EXCURSIONS_ATTRIBUTED_TO_SENSOR_ARTIFACT" in a.reason_codes


def test_uncertain_ml_with_disagreeing_loggers_quarantines():
    def ml(segs, s):
        for x in segs:
            x.artifact_probability = 0.6
    a = assess(inp({"L1": series([5] * 10 + [12] * 2 + [5] * 10), "L2": series([5] * 22)}), ml)
    assert a.recommendation == Recommendation.QUARANTINE_INVESTIGATE and "LOGGER_DISAGREEMENT" in a.reason_codes


def test_missing_logger_quarantines():
    i = inp({"L1": series([5] * 20)})
    i.expected_loggers = ["L1", "L2"]
    i.series["L2"] = []
    assert assess(i).recommendation == Recommendation.QUARANTINE_INVESTIGATE


def test_uncovered_gap_quarantines_but_covered_gap_does_not():
    full = series([5] * 60)
    holey = full[:10] + full[30:]
    assert "DATA_GAP" in assess(inp({"L1": holey, "L2": holey}, n=60)).reason_codes
    assert "DATA_GAP" not in assess(inp({"L1": holey, "L2": full}, n=60)).reason_codes


def test_no_profile_quarantines():
    i = inp({"L1": series([5] * 5)})
    i.profile = None
    assert assess(i).reason_codes == ["NO_APPROVED_STABILITY_PROFILE"]


@pytest.mark.parametrize("auto,max_min,conf,expected", [(True, 30, 0.9, True), (False, 30, 0.9, False),
                                                       (True, 10, 0.9, False), (True, 30, 0.999, False)])
def test_auto_release_policy(auto, max_min, conf, expected):
    def ml(segs, s):
        for x in segs:
            x.artifact_probability = 0.02  # confident real excursion → confidence 0.98
    rules = RulesConfig(auto_release_minor=auto, auto_release_max_minutes=max_min, auto_release_min_ml_confidence=conf)
    a = assess(inp({"L1": series([5] * 10 + [9] * 4 + [5] * 10), "L2": series([5] * 10 + [9] * 4 + [5] * 10)}, rules=rules), ml)
    assert a.auto_release_eligible is expected


def test_mkt_rule_quarantines_when_enabled():
    warm = series([7.9] * 30 + [8.5] * 1 + [7.9] * 30)
    hot = series([9.5] * 61)  # MKT > 8 → out of range
    a = assess(inp({"L1": hot}, prior={}, rules=RulesConfig(require_mkt_within_range=True)), None)
    assert "MKT_OUT_OF_RANGE" in a.reason_codes
    assert "MKT_OUT_OF_RANGE" not in assess(inp({"L1": warm})).reason_codes


def test_deterministic():
    i = inp({"L1": series([5] * 10 + [11] * 3 + [5] * 10)})
    assert assess(i).to_dict() == assess(i).to_dict()
