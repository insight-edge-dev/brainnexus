"""Mission 43: execution graphs are built from stored rows only (pure; no database)."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta, timezone

import pytest

from brain_nexus.agents.central_brain.production_b9c import STAGES
from brain_nexus.workflows import execution_graph as eg
from brain_nexus.workflows.automation.definition import CATALOG

T0 = datetime(2026, 12, 25, 1, 0, tzinfo=timezone.utc)
KEYS = [k for _, k, _ in STAGES]
SHA = "a" * 64


def at(m: float) -> str:
    return eg.iso(T0 + timedelta(minutes=m))


def stage(key: str, status: str = "PASS", **kw) -> dict:
    i = KEYS.index(key)
    return {"index": i + 1, "key": key, "name": key, "status": status, "started_at": at(i), "finished_at": at(i + 0.5),
            **kw}


def run(stages: list[dict], status: str = "RUNNING", run_status: str | None = "RUNNING", **res) -> dict:
    return {"execution_id": uuid.uuid4(), "tenant_id": "t", "brand_id": "b", "status": status, "created_at": T0,
            "updated_at": T0, "objective": {"kind": "production_run_b9c"}, "plan": {}, "steps": [],
            "result": {"run_status": run_status, "stages": stages, "state": {}, **res}}


def states(g: eg.Graph) -> dict[str, str]:
    return {n.id: n.state for n in g.nodes}


def test_every_stage_and_every_automation_node_type_has_a_plain_description():
    assert set(eg.STAGE_INFO) == set(KEYS)
    assert {s for v in eg.NODE_STAGES.values() for s in v} <= set(KEYS)
    unmapped = {t for t in CATALOG if not t.endswith("_trigger")} - set(eg.NODE_STAGES) - {"authorized_publication"} - set(
        eg.OWN_RECORD) - set(eg.STUDIO_STEPS)
    assert not unmapped, f"automation steps without an execution mapping: {sorted(unmapped)}"


def test_only_the_first_unfinished_step_of_a_moving_run_is_running():
    s = states(eg.production_graph(run([stage(k) for k in KEYS[:3]])))
    assert [s[k] for k in KEYS[:3]] == ["completed"] * 3
    assert s[KEYS[3]] == "running" and list(s.values()).count("running") == 1
    assert {s[k] for k in KEYS[4:]} <= {"queued", "waiting_dependency"}


def test_a_run_that_stopped_shows_what_never_started_and_nothing_running():
    g = eg.production_graph(run([stage("research"), stage("opportunity_discovery", "HELD", reason="no approved source")],
                                "HELD", "HELD"))
    s = states(g)
    assert s["opportunity_discovery"] == "held" and s["topic_selection"] == "not_started"
    assert "running" not in s.values()
    assert g.by_id()["opportunity_discovery"].reason == "no approved source"
    assert g.by_id()["topic_selection"].started_at is None


def test_waiting_for_a_person_is_not_shown_as_work_in_progress():
    aid = str(uuid.uuid4())
    row = run([stage(k) for k in KEYS[:KEYS.index("approval")]] + [stage("approval", "WAITING", finished_at=None)],
              run_status="AWAITING_APPROVAL", waiting_for={"kind": "approval", "approval_id": aid})
    s = states(eg.production_graph(row, approvals={aid: {"approval_id": aid, "decision": "PENDING"}}))
    assert s["approval"] == "waiting_approval" and s["scheduling"] == "waiting_dependency"
    assert "running" not in s.values()
    assert eg.brain_state(row) == "waiting_approval"


def test_a_cancelled_run_marks_the_open_steps_cancelled():
    s = states(eg.production_graph(run([stage("research")]), cancelled=True))
    assert s["research"] == "completed" and s["evaluation"] == "cancelled"


def test_a_clients_graph_has_no_internal_information():
    secret = {"provenance": {"provider_id": "openai", "model_id": "model-x", "origin": "real_provider"},
              "cost": {"real_requests": 1, "real_spent_microcredits": 9}, "reason": "internal reason 4711",
              "evidence": {"supplier_note": "internal note", "plan_steps": [{"role_id": "R01", "capability_id": "C1"}]},
              "error": {"code": "INTERNAL_CODE_X", "recovery": "ask ops"}, "media": [{"asset_sha256": SHA}]}
    row = run([stage("research"), stage("script_generation", "HELD", **secret)], "HELD", "HELD")
    job = {"job_id": uuid.uuid4(), "job_type": "video_render", "state": "RUNNING", "worker_identity": "w@host"}
    g = eg.production_graph(row, jobs=[job], client=True)
    text = json.dumps([[n.brief(), n.detail] for n in g.nodes], default=str)
    for word in ("internal", "openai", "model-x", "R01", "INTERNAL_CODE_X", "w@host", "ask ops"):
        assert word not in text, word
    n = g.by_id()["script_generation"]
    assert n.state == "held" and n.assets == 1 and n.detail["provider"] == {"mode": "real"}
    ops = eg.production_graph(row, jobs=[job])
    assert "m-" + str(job["job_id"]) in ops.by_id() and eg.origin(ops) == "real_provider" == eg.origin(g)


def test_private_fields_and_secret_like_text_never_reach_the_inspector():
    f = eg.facts({"system_prompt": "x", "api_key": "sk-123", "score": 91, "ok": True, "empty": None,
                  "items": [{"a": 1}, {"a": 2}], "words": ["a", "b"]})
    assert f == [{"name": "score", "value": "91"}, {"name": "ok", "value": "yes"},
                 {"name": "items", "value": "2 entries"}, {"name": "words", "value": "a, b"}]


@pytest.mark.parametrize("state,attempts,want", [("QUEUED", 0, "queued"), ("RUNNING", 1, "running"),
                                                 ("RUNNING", 2, "retrying"), ("SUCCEEDED", 1, "completed"),
                                                 ("FAILED", 3, "failed"), ("CANCELLED", 0, "cancelled")])
def test_media_worker_jobs_are_parallel_steps_with_their_own_state(state, attempts, want):
    j = {"job_id": uuid.uuid4(), "job_type": "audio_voiceover", "state": state, "activity_attempts": attempts,
         "output_assets": [SHA], "created_at": T0, "started_at": T0, "finished_at": None}
    g = eg.production_graph(run([stage("research")]), jobs=[j])
    n = g.by_id()[f"m-{j['job_id']}"]
    assert n.state == want and n.assets == 1 and (n.id, "voiceover") in g.edges


@pytest.mark.parametrize("state,want", [("PENDING", "queued"), ("DELIVERING", "running"), ("PUBLISHED", "completed"),
                                        ("FAILED_RETRYABLE", "retrying"), ("FAILED_TERMINAL", "failed"),
                                        ("RECONCILE_REQUIRED", "held"), ("DENIED", "held"), ("HELD", "held"),
                                        ("CANCELLED", "cancelled")])
def test_every_publication_state_is_mapped(state, want):
    n = eg.publication_node([{"platform": "youtube", "account_id": "a", "state": state, "synthetic": True}], False)
    assert n.state == want and "synthetic" in n.detail["facts"][0]["value"]


def definition() -> dict:
    ids = ["schedule_trigger", "research", "central_brain", "script_generation", "human_approval",
           "authorized_publication"]
    return {"nodes": [{"id": i, "type": i, "position": {"x": 1, "y": 2}} for i in ids],
            "edges": [{"from": a, "to": b} for a, b in zip(ids, ids[1:])]}


def auto(status: str, **kw) -> dict:
    return {"run_id": uuid.uuid4(), "status": status, "trigger": "schedule", "attempt": 1, "created_at": T0,
            "started_at": T0, "finished_at": None, "error_code": None, "scheduled_for": T0, **kw}


def test_an_automation_run_shows_its_own_steps_with_the_states_of_the_production():
    prod = eg.production_graph(run([stage(k) for k in KEYS[:2]]))
    g = eg.automation_graph(auto("running"), definition(), prod)
    s = states(g)
    assert s == {"schedule_trigger": "completed", "research": "completed", "central_brain": "running",
                 "script_generation": "waiting_dependency", "human_approval": "waiting_dependency",
                 "authorized_publication": "waiting_dependency"}
    ev = {(e["source"], e["target"]): e["state"] for e in g.edge_views()}
    assert ev[("research", "central_brain")] == "active" and ev[("schedule_trigger", "research")] == "taken"
    assert ev[("central_brain", "script_generation")] == "idle"
    assert g.by_id()["research"].position == {"x": 1, "y": 2}


def test_a_stage_that_no_step_names_is_shown_on_the_step_before_it():
    busy = states(eg.automation_graph(auto("running"), definition(), eg.production_graph(run([stage("research")]))))
    assert busy["research"] == "running" and busy["central_brain"] != "running"
    failed = eg.production_graph(run([stage(k) for k in KEYS[:KEYS.index("evaluation")]]
                                     + [stage("evaluation", "FAILED", reason="score below the limit")], "FAILED", "FAILED"))
    n = eg.automation_graph(auto("failed"), definition(), failed).by_id()
    assert n["script_generation"].state == "failed" and n["script_generation"].reason == "score below the limit"
    late = eg.production_graph(run([stage(k) for k in KEYS[:KEYS.index("scheduling")]]))
    assert states(eg.automation_graph(auto("running"), definition(), late))["human_approval"] == "completed"


def test_the_studio_steps_show_the_stored_choice_or_that_a_person_has_to_choose():
    d = definition()
    d["nodes"] += [{"id": t, "type": t} for t in eg.STUDIO_STEPS]
    face = {"name": "Mira", "provider_id": "heygen", "reasons": ["made for portrait pictures"],
            "needed_for_real": [{"code": "RIGHTS_NOT_RECORDED", "message": "No documented right."}]}
    pick = {"mode": "automatic", "status": "CHOSEN", "simulated": True, "created_at": T0, "result": {
        "avatar": face, "voice": None, "candidates": {"avatar": [face], "voice": [face]}, "engine": {"engine": "avatar_6"},
        "passed_over": [{"kind": "avatar", "name": "Leo", "reason": "Not offered."}]}}
    n = eg.automation_graph(auto("running", studio=pick), d, None).by_id()
    a = n["select_avatar"]
    assert (a.state, a.sub, n["select_voice"].state) == ("completed", "Mira", "completed")  # simulated: proposals never stop it
    assert a.detail["decision"]["restrictions"] == ["Needed for real generation: No documented right."] and a.reason is None
    assert a.detail["decision"]["rejected"][0]["reason"] == "Leo: Not offered." and "simulated one stands in" in n["select_voice"].reason
    n = eg.automation_graph(auto("running", studio={**pick, "simulated": False}), d, None).by_id()
    assert n["select_voice"].state == "held" and "A person picks" in n["select_voice"].reason
    n = eg.automation_graph(auto("running"), d, None).by_id()
    assert {n[t].state for t in eg.STUDIO_STEPS} == {"waiting_dependency"}


def test_steps_outside_the_production_show_what_was_recorded_with_the_run():
    child = str(uuid.uuid4())
    d = definition()
    d["nodes"] += [{"id": i, "type": t} for i, t in (("br", "conditional_branch"), ("er", "error_handling"),
                                                     ("mem", "brand_memory_storage"), ("sub", "sub_workflow"))]
    detail = {"plan": {"routing": {"rule": "Weekend carousel", "then": {"content_format": "carousel", "hold": False},
                                   "why": ["weekday"]}, "failure_policy": {"max_attempts": 3}},
              "after_run": [{"node": "mem", "type": "brand_memory_storage", "status": "stored", "trust": "quarantined"},
                            {"node": "sub", "type": "sub_workflow", "status": "queued", "run_id": child}]}
    n = eg.automation_graph(auto("succeeded", detail=detail, finished_at=T0), d, None).by_id()
    assert [n[k].state for k in ("br", "er", "mem", "sub")] == ["completed", "skipped", "completed", "completed"]
    assert n["br"].sub == "Weekend carousel" and n["sub"].child == {"kind": "automation", "id": child}
    detail["after_run"][1] = {"node": "sub", "type": "sub_workflow", "status": "refused", "reason": "SUB_WORKFLOW_CYCLE"}
    n = eg.automation_graph(auto("succeeded", detail=detail), d, None).by_id()
    assert n["sub"].state == "held" and n["sub"].reason == "SUB_WORKFLOW_CYCLE" and n["sub"].child is None
    n = eg.automation_graph(auto("succeeded", detail=detail), d, None, client=True).by_id()
    assert n["sub"].reason == "Nothing was stored or started."
    waiting = eg.automation_graph(auto("running", detail={"plan": {}}), d, None).by_id()
    assert waiting["mem"].state == "waiting_dependency" and waiting["br"].sub == "no rule matched"
    assert eg.automation_graph(auto("failed", detail=detail), d, None).by_id()["er"].sub == "another attempt follows"


def test_a_refused_automation_says_why_on_its_first_step():
    g = eg.automation_graph(auto("held", error_code="CLIENT_SPEND_LIMIT_EXCEEDED"), definition(), None,
                            explain={"CLIENT_SPEND_LIMIT_EXCEEDED": "The monthly budget is used up."}, client=True)
    n = g.by_id()["research"]
    assert n.state == "held" and n.reason == "The monthly budget is used up."
    assert g.by_id()["script_generation"].state == "not_started"


def test_a_later_attempt_is_shown_as_a_retry():
    prod = eg.production_graph(run([stage("research")]))
    assert "retrying" in states(eg.automation_graph(auto("running", attempt=2), definition(), prod)).values()


def brain_row(**kw) -> dict:
    steps = [{"step_id": f"s{i}", "role_id": "R", "capability_id": "C", "action": f"do {i}", "disposition": "EXECUTE",
              "depends_on": [f"s{i - 1}"] if i else []} for i in range(3)]
    return {"execution_id": uuid.uuid4(), "status": "RUNNING", "objective": {}, "created_at": T0, "updated_at": T0,
            "plan": {"steps": steps}, "steps": [{"step_id": "s0", "status": "PREPARED", "attempt": 1}],
            "context": {"items": [{"key": "brand", "status": "FOUND", "source": "db:brands", "trust": "SYSTEM",
                                   "ref_ids": ["m-1"]}], "missing": ["analytics"]}, **kw}


def test_a_central_brain_execution_shows_its_agents_and_the_sources_it_used():
    g = eg.brain_graph(brain_row())
    assert states(g) == {"context": "completed", "s0": "completed", "s1": "running", "s2": "waiting_dependency"}
    assert g.by_id()["context"].detail["sources"][0]["references"] == ["m-1"]
    assert ("context", "s0") in g.edges


def test_policy_blocked_steps_are_held_and_unreached_ones_skipped():
    row = brain_row(status="PREPARED")
    row["plan"]["steps"][1]["disposition"], row["plan"]["steps"][2]["disposition"] = "BLOCKED_BY_POLICY", "NOT_REACHED"
    assert [states(eg.brain_graph(row))[k] for k in ("s1", "s2")] == ["held", "skipped"]
    said = " ".join(n.reason or "" for n in eg.brain_graph(row).nodes)
    assert "switched off" in said and "sandbox" not in said


def test_a_page_reads_what_a_person_has_to_do_and_the_subject_of_the_order():
    row = run([stage(k) for k in KEYS[:KEYS.index("approval")]] + [stage(
        "approval", "WAITING", reason="AWAITING_INDEPENDENT_APPROVAL: decides via POST /sandbox/v1/approvals/x/decision")])
    g = eg.production_graph(row)
    assert g.by_id()["approval"].reason == "Another person has to decide in Approvals. Whoever asked for the piece cannot approve it."
    assert not any("POST" in str(e) for e in g.ordered_timeline())
    assert eg.named("Topic: Rye bread\n\nExplain how long it rests.") == "Rye bread" and eg.named("Explain rye") == "Explain rye"
    assert eg.named(None) is None and eg.named("  ") is None


def test_replay_entries_are_in_time_order_and_the_revision_follows_the_state():
    g = eg.production_graph(run([stage(k) for k in KEYS[:4]]))
    times = [e["at"] for e in g.ordered_timeline()]
    assert times == sorted(times) and len(times) == 8
    same = eg.revision("running", g)
    assert same == eg.revision("running", g)
    g.nodes[0].state = "failed"
    assert eg.revision("running", g) != same


def test_a_scheduled_run_is_not_busy_because_no_performance_record_exists():
    d = definition()
    d["nodes"].insert(5, {"id": "scheduling_preparation", "type": "scheduling_preparation", "position": {"x": 1, "y": 2}})
    rows = [stage(k) for k in KEYS[:17]] + [stage("performance", "WAITING", finished_at=None, reason="no observations")]
    s = states(eg.automation_graph(auto("succeeded"), d, eg.production_graph(run(rows, run_status="AWAITING_EVIDENCE"))))
    assert s["scheduling_preparation"] == "completed" and s["authorized_publication"] == "held"
    assert "running" not in s.values()
    rows[-1] = stage("performance", "FAILED", reason="the metrics import failed")
    s = states(eg.automation_graph(auto("succeeded"), d, eg.production_graph(run(rows, "FAILED", "FAILED"))))
    assert s["scheduling_preparation"] == "failed"  # a failure stays visible


def test_a_time_stored_in_an_older_form_reaches_the_page_in_the_one_form_it_accepts():
    """The older version of an edited piece holds times with an offset; its run could not be opened at all."""
    old = "2026-12-27T00:49:15.371263+00:00"
    stages = [stage(k) for k in KEYS[:15]] + [stage(k, "HELD", started_at=None, finished_at=old, reason="PIECE_EDITED: replaced") for k in KEYS[15:]]
    g = eg.production_graph(run(stages, status="HELD", run_status="REJECTED"))
    n = g.by_id()["approval"]
    assert (n.finished_at, n.brief()["started_at"]) == ("2026-12-27T00:49:15.371Z", None)
    times = [t for x in g.nodes for t in (x.started_at, x.finished_at) if t] + [e["at"] for e in g.ordered_timeline()]
    assert old[:10] in times[-1] and all(len(t) == 24 and t.endswith("Z") for t in times)
    assert (eg.iso(None), eg.iso("not a time"), eg.iso("2026-12-27T06:19:15+05:30")) == (None, None, "2026-12-27T00:49:15.000Z")
