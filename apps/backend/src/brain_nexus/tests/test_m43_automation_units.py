"""Mission 43 (OP-12): routing rules, failure policy and the mandatory controls of an automation (pure)."""

from __future__ import annotations

import copy
from datetime import datetime, timezone

import pytest

from brain_nexus.workflows.automation import definition as D
from brain_nexus.workflows.automation import events as EV
from brain_nexus.workflows.automation import routing as R

AT = datetime(2026, 12, 28, 3, 0, tzinfo=timezone.utc)  # a Monday


def codes(defn) -> set[str]:
    return {i["code"] for i in D.validate(defn)["issues"]}


def rule(name="rule", when=None, then=None) -> dict:
    return {"name": name, "when": {"trigger": "manual"} if when is None else when,
            "then": {"hold": True} if then is None else then}


def test_an_unconfigured_definition_compiles_exactly_as_before():
    d = D.template_definition("youtube_short")
    plan = D.compile_plan(d, D.validate(d))
    assert not {"topic_selection", "routing_rules", "failure_policy", "event", "routing"} & set(plan)


def test_configured_options_reach_the_plan():
    d = D.template_definition("youtube_short", trigger="event_trigger", topic_source="knowledge",
                              routing_rules=[rule()], failure_policy={"max_attempts": 3, "backoff_seconds": 10})
    d["nodes"][0]["config"] = {"event": "content_request"}
    next(n for n in d["nodes"] if n["type"] == "opportunity_scoring")["config"] = {"min_score": 0.4}
    v = D.validate(d)
    assert v["valid"], v["issues"]
    plan = D.compile_plan(d, v)
    assert plan["topic_selection"] == {"source": "knowledge", "on_no_topic": "hold", "min_score": 0.4}
    assert plan["event"] == "content_request" and plan["failure_policy"]["max_attempts"] == 3


@pytest.mark.parametrize("gone", D.MANDATORY)
def test_a_mandatory_control_cannot_be_removed(gone):
    """Removing the node and joining its neighbours, as an editor would, never validates (every template)."""
    for tid in D.TEMPLATES:
        d = copy.deepcopy(D.template_definition(tid))
        ids = {n["id"] for n in d["nodes"] if D.work_of(n["type"]) == gone}  # quality_review does the same work
        for i in ids:
            before = [e["from"] for e in d["edges"] if e["to"] == i]
            after = [e["to"] for e in d["edges"] if e["from"] == i]
            d["edges"] = [e for e in d["edges"] if i not in (e["from"], e["to"])] + \
                [{"from": a, "to": b} for a in before for b in after]
        d["nodes"] = [n for n in d["nodes"] if n["id"] not in ids]
        assert codes(d) & {"MANDATORY_CONTROL_MISSING", "CONTROL_BYPASSED", "APPROVAL_GATE_MISSING"}, (tid, gone)
        with pytest.raises(ValueError):
            D.compile_plan(d, D.validate(d))


def test_no_setting_can_name_a_control_budget_or_publication_switch():
    for extra in ({"skip_approval": True}, {"publish_live": True}, {"approval_requirements": {"min_approvers": 0}},
                  {"routing_rules": [rule(then={"skip": "human_approval"})]},
                  {"routing_rules": [rule(then={"provider": "openai"})]}, {"failure_policy": {"max_attempts": 9}}):
        assert "SCHEMA_INVALID" in codes(D.template_definition("static_graphic", **extra)), extra


def test_rules_are_checked():
    bad = (rule(when={}), rule(then={}), rule(then={"content_format": "podcast"}), rule(when={"weekdays": [9]}),
           rule(when={"weekdays": [1], "timezone": "Mars/Base"}), rule(then={"content_format": "youtube_short"}))
    for r in bad:
        defn = D.template_definition("whatsapp_educational", routing_rules=[r])
        assert codes(defn) == {"ROUTING_RULE_INVALID"}, r
    assert "ROUTING_RULE_INVALID" in codes(D.template_definition("carousel", routing_rules=[rule(), rule()]))
    ok = rule(when={"weekdays": [0], "timezone": "Asia/Kolkata"}, then={"content_format": "static_graphic"})
    assert not codes(D.template_definition("carousel", routing_rules=[ok]))


def test_first_matching_rule_wins_and_says_why():
    rules = [rule("friday", {"weekdays": [4]}, {"hold": True}),
             rule("third", {"every_nth_run": 3, "trigger": "schedule"}, {"content_format": "carousel"}),
             rule("asked", {"event": "content_request", "requested_format": "static_graphic"},
                  {"content_format": "static_graphic"})]
    ask = lambda **kw: R.decide(rules, **{"trigger": "schedule", "event": None, "at": AT, "run_number": 1,  # noqa: E731
                                          "requested_format": None, **kw})
    assert ask() is None
    assert ask(run_number=6)["rule"] == "third"
    assert ask(at=AT.replace(day=25), run_number=3)["rule"] == "friday"  # the first match wins
    got = ask(trigger="event", event="content_request", requested_format="static_graphic")
    assert got == {"rule": "asked", "then": {"content_format": "static_graphic", "hold": False},
                   "why": ["event is content_request", "requested format static_graphic"]}
    late = [rule("local", {"weekdays": [0], "timezone": "Pacific/Auckland"})]
    sunday = datetime(2026, 12, 27, 20, 0, tzinfo=timezone.utc)  # already Monday in Auckland
    assert R.decide(late, trigger="schedule", event=None, at=sunday, run_number=1, requested_format=None)["rule"] == "local"


def test_retry_delay_is_bounded_and_doubles():
    run = lambda n, **pol: {"attempt": n, "detail": {"plan": {"failure_policy": pol} if pol else {}}}  # noqa: E731
    assert EV.retry_delay(run(1)) is None  # default: one attempt, as before
    assert [EV.retry_delay(run(n, max_attempts=3, backoff_seconds=10)) for n in (1, 2, 3)] == [10, 20, None]
    assert EV.retry_delay(run(2, max_attempts=3, backoff_seconds=1800)) == 1800
