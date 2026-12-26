"""Mission 43 (OP-12): the closed node catalogue of the visual editor, its new nodes and the version comparison (pure)."""

from __future__ import annotations

import copy

import pytest

from brain_nexus.workflows.automation import definition as D
from brain_nexus.workflows.automation.after_run import MAX_CHAIN

OTHER = "11111111-1111-4111-8111-111111111111"
RULE = {"name": "weekend hold", "when": {"weekdays": [5, 6]}, "then": {"hold": True}}


def short(**settings):
    return D.template_definition("youtube_short", **settings)


def add(d, kind, after, config=None, nid=None):
    nid = nid or kind
    d["nodes"].append({"id": nid, "type": kind, "config": config or {}})
    d["edges"].append({"from": next(n["id"] for n in d["nodes"] if n["type"] == after), "to": nid})
    return d


def codes(d):
    return {i["code"] for i in D.validate(d)["issues"]}


def plan(d):
    v = D.validate(d)
    assert v["valid"], v["issues"]
    return D.compile_plan(d, v)


def test_every_catalogue_node_has_a_binding_and_says_what_it_does():
    view = {n["type"]: n for n in D.catalog_view()}
    assert set(D.EXECUTES) == set(D.CATALOG) == set(view)
    for n in view.values():
        assert n["execution"] and n["executes"].endswith(".") and n["when"] in ("create", "run", "after", "approved", "later")
        assert all(n["type"] in view[t]["accepts"] for t in n["feeds"])  # one contract, read from both ends
    assert not any(k in t for t in view for k in ("code", "http", "shell", "webhook"))


def test_the_new_nodes_compile_to_the_policies_the_run_really_uses():
    d = short()
    trig, first = d["nodes"][0]["id"], d["nodes"][1]["id"]
    d["nodes"].append({"id": "branch", "type": "conditional_branch", "config": {"rules": [RULE]}})
    d["edges"] = [e for e in d["edges"] if e["from"] != trig] + [{"from": trig, "to": "branch"}, {"from": "branch", "to": first}]
    add(d, "error_handling", "quality_assurance", {"max_attempts": 3, "backoff_seconds": 60})
    add(d, "brand_memory_storage", "quality_assurance")
    add(d, "sub_workflow", "quality_assurance", {"automation_id": OTHER})
    p = plan(d)
    assert p["routing_rules"][0]["name"] == "weekend hold" and p["routing_rules"][0]["then"]["hold"] is True
    assert p["failure_policy"] == {"max_attempts": 3, "backoff_seconds": 60, "on_exhausted": "count"}
    assert [(a["type"], a.get("automation_id"), a.get("topic")) for a in p["after_run"]] == [
        ("brand_memory_storage", None, None), ("sub_workflow", OTHER, "same")]
    assert "after_run" not in plan(short()) and "failure_policy" not in plan(short())


def test_a_policy_has_one_home_and_nodes_are_limited():
    d = add(short(failure_policy={"max_attempts": 3}), "error_handling", "quality_assurance")
    assert codes(d) == {"DEFINED_TWICE"}
    d = short()
    for i in range(2):
        add(d, "error_handling", "quality_assurance", nid=f"err_{i}")
    assert codes(d) == {"NODE_LIMIT"}
    d = short()
    for i in range(2):
        add(d, "sub_workflow", "quality_assurance", {"automation_id": OTHER}, nid=f"sub_{i}")
    assert codes(d) == {"SUB_WORKFLOW_REPEATED"}
    assert "NODE_CONFIG_INVALID" in codes(add(short(), "error_handling", "quality_assurance", {"max_attempts": 9}))
    assert "NODE_CONFIG_INVALID" in codes(add(short(), "sub_workflow", "quality_assurance", {"automation_id": "../x"}))
    assert MAX_CHAIN == 3


@pytest.mark.parametrize("kind", ["brand_memory_storage", "sub_workflow", "error_handling", "conditional_branch"])
def test_no_new_node_stands_in_for_a_mandatory_control(kind):
    """Replacing a gate by a new node, or leading delivery around the gates through it, is refused."""
    cfg = {"sub_workflow": {"automation_id": OTHER}, "conditional_branch": {"rules": [RULE]}}.get(kind, {})
    for gate in D.MANDATORY:
        d = short()
        n = next(x for x in d["nodes"] if x["type"] == gate)
        n["type"], n["config"] = kind, cfg
        assert "MANDATORY_CONTROL_MISSING" in codes(d), gate
    d = short()
    prep = next(n["id"] for n in d["nodes"] if n["type"] == "scheduling_preparation")
    d["nodes"].append({"id": "bypass", "type": kind, "config": cfg})
    src = "quality_assurance" if kind != "conditional_branch" else "schedule_trigger"
    d["edges"] = [e for e in d["edges"] if e["to"] != prep] + [
        {"from": next(n["id"] for n in d["nodes"] if n["type"] == src), "to": "bypass"}, {"from": "bypass", "to": prep}]
    assert {"INCOMPATIBLE_CONNECTION", "CONTROL_BYPASSED"} <= codes(d)


def test_removing_the_budget_or_the_publication_hold_is_not_possible():
    d = short()
    d["settings"]["budget_microcredits"] = 0
    assert "BUDGET_BELOW_CEILING" in codes(d)
    d = short()
    d["settings"]["live"] = True
    assert codes(d) == {"SCHEMA_INVALID"}
    d = short()
    next(n for n in d["nodes"] if n["type"] == "authorized_publication")["config"] = {"held": False}
    assert "NODE_CONFIG_INVALID" in codes(d)
    assert plan(short())["publication"] == "PREPARED_HELD"


def test_a_loop_is_refused_and_points_to_the_bounded_one():
    d = short()
    d["edges"].append({"from": d["nodes"][-1]["id"], "to": d["nodes"][1]["id"]})
    issue = next(i for i in D.validate(d)["issues"] if i["code"] == "CYCLE")
    assert "error-handling node" in issue["message"]


def test_diff_names_nodes_connections_and_settings_and_keeps_layout_apart():
    a = short(topic_hint="bread basics")
    b = copy.deepcopy(a)
    assert D.diff(a, b)["identical"] is True
    b["nodes"][3]["position"] = {"x": 1.0, "y": 2.0}
    b["nodes"][2]["group"] = "planning"
    moved = D.diff(a, b)
    assert moved["identical"] is True and sorted(moved["layout_changed"]) == sorted([a["nodes"][2]["id"], a["nodes"][3]["id"]])
    assert D.compile_plan(a, D.validate(a))["steps"] == D.compile_plan(b, D.validate(b))["steps"]  # layout runs nothing
    script = next(n for n in b["nodes"] if n["type"] == "script_generation")
    script["config"] = {"max_words": 90}
    add(b, "error_handling", "quality_assurance", {"max_attempts": 2})
    b["settings"]["language"] = "hi"
    del b["settings"]["topic_hint"]
    x = D.diff(a, b)
    assert not x["identical"]
    assert [n["id"] for n in x["nodes"]["added"]] == ["error_handling"] and x["nodes"]["removed"] == []
    assert x["nodes"]["changed"] == [{"id": script["id"], "type": "script_generation", "changes": [
        {"field": "config.max_words", "kind": "added", "from": None, "to": 90}]}]
    assert [e["to"] for e in x["edges"]["added"]] == ["error_handling"]
    assert [(s["field"], s["kind"]) for s in x["settings"]] == [("language", "added"), ("topic_hint", "removed")]
    back = D.diff(b, a)
    assert [n["id"] for n in back["nodes"]["removed"]] == ["error_handling"]


@pytest.mark.parametrize("tid", sorted(D.TEMPLATES))
def test_every_template_is_valid_as_delivered(tid):
    p = plan(D.template_definition(tid))
    assert p["ai_mode"] == "mock" and p["publication"] == "PREPARED_HELD"
