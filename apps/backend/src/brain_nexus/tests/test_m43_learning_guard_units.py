"""Mission 43 (T18): the pure rules of shadow comparison, canary and drift detection."""

from __future__ import annotations

from brain_nexus.memory import learning_guard as G
from brain_nexus.memory.category_knowledge import DEFAULT_WEIGHTS

INVERTED = {"relevance": 0.05, "freshness": 1.0, "level_brand": 0.0, "level_client": 0.0, "level_shared": 1.0}
CASE = [{"id": "a", "level": "brand", "relevance": 0.9, "freshness": "stale", "gold": 3},
        {"id": "b", "level": "shared", "relevance": 0.1, "freshness": "fresh", "gold": 0}]


def test_rank_quality_and_comparison():
    good, bad = G.rank_quality(CASE, DEFAULT_WEIGHTS), G.rank_quality(CASE, INVERTED)
    assert good == 1.0 and bad < good
    assert G.compare([good] * 3, [bad] * 3)["verdict"] == "regression"
    assert G.compare([bad], [good]) == {"verdict": "no_regression", "cases": 1, "delta": round(good - bad, 6), "better": 1,
                                        "worse": 0, "equal": 0, "worst_case_delta": round(good - bad, 6)}
    assert G.compare([], [], min_cases=1)["verdict"] == "insufficient_data"
    assert G.template_quality("Write about {topic} for {audience} on {platform} in {niche}.") == 1.0
    assert G.template_quality("Write something about {topic}, please, dear writer.") < 1.0


def test_arms_are_stable_and_near_their_share():
    units = [f"q-{i}" for i in range(2000)]
    arms = [G.arm_of("c1", u, 20) for u in units]
    assert arms == [G.arm_of("c1", u, 20) for u in units]
    assert 0.16 < arms.count("canary") / 2000 < 0.24
    assert arms != [G.arm_of("c2", u, 20) for u in units]  # another canary draws other units


def test_canary_verdict_waits_for_both_arms():
    v = lambda b, c: G.canary_verdict({"baseline": b, "canary": c}, 3, 0.05)["verdict"]  # noqa: E731
    assert v([0.9] * 10, [0.1] * 2) == "insufficient_data"
    assert v([0.9] * 3, [0.84] * 3) == "regression"
    assert v([0.9] * 3, [0.86] * 3) == "no_regression"


def test_drift_reports_missing_data_and_real_shifts():
    assert G.drift([0.5] * 5, [0.9] * 50)["state"] == "insufficient_data"
    steady = [0.5 + 0.01 * (i % 5) for i in range(40)]
    assert G.drift(steady, steady)["state"] == "stable"
    moved = G.drift(steady, [x - 0.3 for x in steady])
    assert (moved["state"], moved["severity"], moved["method"]) == ("drift", "critical", "standardized_mean_shift")
    mix = G.drift(["brand"] * 30 + ["shared"] * 10, ["brand"] * 5 + ["shared"] * 35)
    assert (mix["severity"], mix["method"]) == ("critical", "population_stability_index")
    assert G.drift(["a", "b"] * 20, ["b", "a"] * 20)["severity"] is None
