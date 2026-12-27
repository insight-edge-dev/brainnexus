"""Mission 45: workflows, agents, abilities and tools with their dependencies are read from what really runs, never typed in."""

from __future__ import annotations

from contextlib import contextmanager
from types import SimpleNamespace

from brain_nexus.agents.central_brain import execution_audit, work_registry
from brain_nexus.agents.central_brain.service import default_registry
from brain_nexus.core import engine_results
from brain_nexus.sandbox.work_registry_router import WorkRegistry


class Rows:
    """Answers the three questions of the view with stored-looking rows."""

    def __init__(self, use=(), runs=(), refused=()):
        self.answers = {id(work_registry.USE): use, id(work_registry.RUNS): runs, id(work_registry.REFUSED): refused}
        self.asked: list[tuple] = []

    @contextmanager
    def scoped(self, *scope):
        self.asked.append(scope)
        yield SimpleNamespace(execute=lambda q, args: SimpleNamespace(mappings=lambda: iter(self.answers[id(q)])))


def test_the_whole_registry_is_shown_with_the_state_the_planner_reaches():
    reg, db = default_registry(), Rows()
    v = WorkRegistry(**work_registry.view(db, reg, "t", "b"))
    assert (len(v.workflows), len(v.agents), len(v.abilities)) == (len(reg.workflows), len(reg.agents), len(reg.capabilities)) and db.asked == [("t", "b")]
    found = execution_audit.audit(reg)
    for kind, items in (("workflows", v.workflows), ("agents", v.agents), ("capabilities", v.abilities)):
        for x in items:
            assert x.state == work_registry.STATE[found[kind][x.id]["state"]][0] and x.runs == 0 and x.last_at is None
    assert any(x.state == "works" for x in v.abilities) and any(x.state != "works" for x in v.abilities)  # nothing is made to look finished


def test_dependencies_hold_in_both_directions_and_no_tool_is_used_without_being_allowed():
    v = WorkRegistry(**work_registry.view(Rows(), default_registry(), "t", "b"))
    by = {a.id: a for a in v.agents}
    for a in v.agents:
        assert all(a.id in by[d].waited_for_by for d in a.waits_for) and all(a.id in by[d].waits_for for d in a.waited_for_by)
    for x in v.abilities:
        assert set(x.tools) <= set(by[x.agent_id].tools) and (x.versions or x.state != "works")
    assert {t.name for t in v.tools} == {t for a in v.agents for t in a.tools}


def test_use_is_counted_from_stored_runs_and_a_refused_tool_is_named():
    at, later = "2026-12-27T01:00:00.000Z", "2026-12-27T02:00:00.000Z"
    db = Rows(use=[{"role_id": "A14", "capability_id": "C018", "runs": 2, "last_at": at}, {"role_id": "A14", "capability_id": "C096", "runs": 1, "last_at": later}],
              runs=[{"id": "W09", "runs": 3, "last_at": later}], refused=[{"execution_id": "e1", "workflow_id": "W09", "message": "tool 'x' is not in the step allowlist", "at": at}])
    v = WorkRegistry(**work_registry.view(db, default_registry(), "t", "b"))
    a = next(x for x in v.agents if x.id == "A14")
    assert (a.runs, a.last_at) == (3, later) and next(x for x in v.workflows if x.id == "W09").runs == 3 and v.refused_tools[0].execution_id == "e1"


def order(**kw):
    return {"provider_id": "one", "model_id": "m", "operation": "speech", "practice": False, "orders": 12, "delivered": 11, "failed": 1, "unclear": 0, "usual_ms": 900,
            "charged_microcredits": 1100, "charged_orders": 11, "pieces": 11, "approved": 8, "sent_back": 2, "rejected": 1, "first_at": "a", "last_at": "b", **kw}


def test_two_engines_are_compared_only_on_real_orders_of_the_same_work_with_enough_reviewed_pieces():
    a, b, c = engine_results.lines([order(), order(provider_id="two", approved=10, sent_back=0, rejected=0), order(provider_id="two", operation="image")])
    assert (a["comparable"], b["comparable"], c["comparable"]) == (True, True, False) and a["reviewed"] == 11 and a["charged_per_order_microcredits"] == 100
    assert "no proof" in a["note"] and "nothing to compare" in c["note"]
    few, many = engine_results.lines([order(approved=1, sent_back=0, rejected=0), order(provider_id="two")])
    assert not few["comparable"] and not many["comparable"] and "this one has 1" in few["note"]


def test_a_practice_order_is_no_result_of_an_engine_and_shows_no_price():
    p, real = engine_results.lines([order(practice=True, provider_id="mock"), order(charged_microcredits=None, charged_orders=0)])
    assert not p["comparable"] and p["charged_microcredits"] is None and p["charged_per_order_microcredits"] is None
    assert not real["comparable"] and real["charged_per_order_microcredits"] is None  # nothing confirmed is not the same as free
