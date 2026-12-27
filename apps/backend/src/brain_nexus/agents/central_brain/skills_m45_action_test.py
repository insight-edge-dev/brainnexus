"""Which call to action brings more results on the client's own page (A39, C128, W18; Mission 45).

The comparison itself is planned, approved, drawn and measured in ``memory.experiments``. This step reads one such comparison
and says whether the better call to action may be put forward. It adds three questions a normal comparison does not ask:

* did exactly one thing differ, the call to action, and was every piece counted for the same number of days;
* is it a result (an order, a sign-up), reported by the page itself, and not only a click;
* did people leave because of it: the subscribers lost are read for the same pieces and days. When nobody measured them, the
  answer is "not measured" and nothing is put forward. A missing figure is never nought.

No model is asked, nothing is written and nothing is published. A person decides about the proposal afterwards.
"""

from __future__ import annotations

from typing import Literal

from brain_nexus.agents.central_brain.contracts import ResultStatus
from brain_nexus.agents.central_brain.registry import Implementation
from brain_nexus.agents.central_brain.skill_base import HandlerResult, SkillModel, StepRuntime

VARIABLE, METRIC, LEFT = "ending", "conversions", "subscribers_lost"


class ActionPiece(SkillModel):
    place: int
    arm: Literal["A", "B"]
    counted_days: int
    results: float | None = None  # reported by the page; None: not measured
    left: float | None = None  # subscribers lost in the same days; None: not measured
    practice: bool


class ActionTestInput(SkillModel):
    experiment_id: str
    variable: str
    metric: str
    window_days: int
    pieces_per_version: int
    pieces: tuple[ActionPiece, ...]


class ActionTestResult(SkillModel):
    experiment_id: str
    state: Literal["NOT_THIS_TEST", "COLLECTING", "NO_DIFFERENCE", "PEOPLE_LEAVE", "LEAVING_NOT_MEASURED", "PRACTICE_ONLY", "PROVEN"]
    better: Literal["A", "B"] | None = None
    difference: float | None = None
    low: float | None = None
    high: float | None = None
    shown: dict[str, int]  # pieces per version that joined, the record of who was shown what
    measured: dict[str, int]
    may_be_put_forward: bool = False
    text: str


def conversion_test(rt: StepRuntime, inp: ActionTestInput) -> HandlerResult:
    from brain_nexus.memory.experiments import interval

    rt.use_tool("experiment registry")
    n = inp.pieces_per_version
    arms = {k: [p for p in inp.pieces if p.arm == k] for k in ("A", "B")}
    got = {k: [p.results for p in v if p.results is not None] for k, v in arms.items()}
    base = {"experiment_id": inp.experiment_id, "shown": {k: len(v) for k, v in arms.items()}, "measured": {k: len(v) for k, v in got.items()}}

    def say(state: str, words: str, **more: object) -> HandlerResult:
        return HandlerResult(ResultStatus.COMPLETED, ActionTestResult(**base, state=state, text=words, **more), (), 1.0)

    if (inp.variable, inp.metric) != (VARIABLE, METRIC) or any(p.counted_days != inp.window_days for p in inp.pieces):
        return say("NOT_THIS_TEST", "Only the call to action may differ, results are counted and every piece has the same number of days.")
    if min(map(len, got.values())) < n:
        return say("COLLECTING", f"{len(got['A'])} and {len(got['B'])} of {n} pieces have results reported by the page. Nothing is said before all have.")
    rt.use_tool("analysis calculators")
    span = interval(got["A"], got["B"])
    if span is None or span[1] <= 0 <= span[2]:
        return say("NO_DIFFERENCE", "Neither call to action brought more results than chance explains.",
                   **({"difference": round(span[0], 4), "low": round(span[1], 4), "high": round(span[2], 4)} if span else {}))
    better: Literal["A", "B"] = "B" if span[0] > 0 else "A"
    found = {"better": better, "difference": round(span[0], 4), "low": round(span[1], 4), "high": round(span[2], 4)}
    left = {k: [p.left for p in v if p.left is not None] for k, v in arms.items()}
    if min(map(len, left.values())) < n:
        return say("LEAVING_NOT_MEASURED", f"Call to action {better} brought more results. How many people left because of it is not measured, so it is"
                                           " not put forward.", **found)
    gone = interval(left["A"], left["B"])
    if gone and (gone[1] > 0 if better == "B" else gone[2] < 0):
        return say("PEOPLE_LEAVE", f"Call to action {better} brought more results, but clearly more people left. It is not put forward.", **found)
    if any(p.practice for p in inp.pieces):
        return say("PRACTICE_ONLY", f"Call to action {better} did better in practice publications. That proves nothing about real readers.", **found)
    return say("PROVEN", f"Call to action {better} brought more results, and not more people left. A person decides whether it is used.",
               may_be_put_forward=True, **found)


_T = "test_m45_action_test::"
M45_ACTION_TEST: tuple[Implementation, ...] = (
    Implementation("A39", "C128", frozenset({"W18"}), ActionTestInput, ActionTestResult, frozenset({"experiment registry", "analysis calculators"}),
                   conversion_test, (_T + "test_only_a_difference_larger_than_chance_is_named", _T + "test_people_who_leave_stop_the_better_call_to_action",
                                     _T + "test_the_step_runs_in_the_engine_for_a_stored_comparison"), "1.0.0-sandbox", uses_provider=False),
)

__all__ = ["ActionPiece", "ActionTestInput", "ActionTestResult", "LEFT", "M45_ACTION_TEST", "METRIC", "VARIABLE", "conversion_test"]
