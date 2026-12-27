"""Mission 45: figures of Telegram stay in the report. They never reach a recommendation, a comparison of pieces or the
context of an AI step; the figures of the other platforms do."""

from __future__ import annotations

from contextlib import contextmanager
from types import SimpleNamespace
from typing import Any

from brain_nexus.agents.central_brain import analytics_pipeline as ap
from brain_nexus.agents.central_brain import skills_optimization as so
from brain_nexus.agents.central_brain.production_b9c import _Ctx
from brain_nexus.agents.central_brain.skills_analytics import beyond_reporting
from brain_nexus.memory import active_learning

FROM, TO = "2026-12-01T00:00:00.000Z", "2026-12-08T00:00:00.000Z"


def fact(platform: str, value: float) -> dict[str, Any]:
    return {"fact_id": f"{platform}-{value}", "platform": platform, "metric": "views", "value": value, "usable": True,
            "synthetic": False, "evidence_class": "recorded", "window_start_at": FROM, "window_end_at": TO}


def source(*facts: dict[str, Any]) -> dict[str, Any]:
    return ap.source_fact(
        {"execution_id": "e1", "spec_workflow_id": "W16", "status": "AWAITING_APPROVAL", "actor_id": "user:analyst",
         "result": {"facts": list(facts), "verdict": "SUFFICIENT", "payload_sha256": "a" * 64}},
        "e1", {"decision": "GO", "approver_id": "user:reviewer", "asset_sha256": "a" * 64})


def test_the_name_of_the_platform_is_read_without_regard_to_case_and_spaces():
    rows = [fact("telegram", 1), fact(" Telegram ", 2), fact("youtube", 3), {"metric": "views"}]
    assert beyond_reporting(rows) == rows[2:]


def test_a_figure_of_one_region_is_shown_and_never_speaks_for_the_channel():
    whole, part = fact("whatsapp", 100), {**fact("whatsapp", 40), "region": "IN"}
    assert beyond_reporting([whole, part]) == [whole]
    said = so.source_refusals(so.SourceRef(**source(part)), "user:analyst")
    assert len(said) == 1 and "single region" in said[0]


def test_a_recommendation_sees_only_the_figures_that_may_leave_the_report():
    mixed = source(fact("telegram", 900), fact("whatsapp", 100))
    assert [f["platform"] for f in mixed["facts"]] == ["whatsapp"]
    only = so.SourceRef(**source(fact("telegram", 900)))
    said = so.source_refusals(only, "user:analyst")
    assert len(said) == 1 and "insufficient evidence" in said[0] and "Telegram" in said[0]


class Rows:
    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self.rows = rows

    @contextmanager
    def scoped(self, *_: Any):
        yield self

    def execute(self, *_: Any) -> Rows:
        return self

    def mappings(self) -> Rows:
        return self

    def all(self) -> list[dict[str, Any]]:
        return self.rows


def test_earlier_pieces_are_compared_without_the_figures_of_telegram():
    def piece(n: int, *facts: dict[str, Any]) -> dict[str, Any]:
        return {"run_id": f"r{n}", "report_id": f"w{n}", "topic": f"Topic {n}", "pipeline": "social", "item_ref": None,
                "window_end_at": TO, "facts": list(facts)}

    got = active_learning.measured(Rows([piece(1, fact("youtube", 100), fact("telegram", 9000)),
                                         piece(2, fact("youtube", 200)), piece(3, fact("telegram", 5000))]), "t", "b")
    assert [(p["run_id"], p["metrics"], p["score"]) for p in got["pieces"]] == [
        ("r1", {"views": 100.0}, 0.5), ("r2", {"views": 200.0}, 1.0)]


def advance(*platforms: str) -> tuple[dict[str, Any], dict[str, Any]]:
    """Stage 18 with recorded figures: what it stores for the AI step, and what it sends to the report."""
    sent: dict[str, Any] = {}

    def post(_path: str, _who: Any, body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        sent.update(body)
        return 202, {"execution_id": "w16", "status": "COMPLETED", "verdict": "SUFFICIENT"}

    def recorded(p: str) -> Any:
        row = {"platform": p, "metric": f"{p}_views", "value": 5.0, "window_start_at": FROM, "window_end_at": TO, "synthetic": False}
        return SimpleNamespace(model_dump=lambda mode: dict(row))

    me = SimpleNamespace(st={"channel": "c"}, adv=SimpleNamespace(observations=[recorded(p) for p in platforms]), who="who",
                         api=SimpleNamespace(post=post, ok=lambda code, body, want: body),
                         runner=SimpleNamespace(brand_id="b", _art=lambda *_: None))
    _Ctx.s_performance(me, SimpleNamespace(evidence={}, reason=""))  # type: ignore[arg-type]
    return me.st["w16"], sent


def test_the_ai_step_of_a_production_run_gets_no_figure_of_telegram_but_the_report_does():
    stored, sent = advance("telegram", "youtube")
    assert [m["name"] for m in stored["metrics"]] == ["youtube_views"]
    assert [o["platform"] for o in sent["observations"]] == ["telegram", "youtube"]
    assert advance("telegram")[0]["metrics"] == []  # nothing left: the AI step is not asked at all
