"""Mission 43 (OP-08, OP-09, OP-15): stored knowledge chooses the topic of a later production run, and the brief and
script of that run rest on it.

Throwaway database, mock AI, one synthetic bakery client. A run without approved knowledge HOLDs; each approved record
changes the next run's topic, its brief's key points and its script's claim ids; the choice and its candidates are
recorded as knowledge references; a used topic is not chosen again; an ACTIVE human-approved strategy steers the next
choice, a proposed one does not.
"""

from __future__ import annotations

import json
import uuid

import pytest
from sqlalchemy import text

from brain_nexus.agents.central_brain import topic_choice as TC
from brain_nexus.agents.central_brain.production_b9c import ProductionRunCreate
from brain_nexus.memory.brand_memory import BrandMemory
from brain_nexus.memory.intelligence import MemoryIntelligence
from brain_nexus.scenarios import inprocess
from brain_nexus.tests import m41ld_support as S
from brain_nexus.tests.conftest import principal

W = S.world("m43tc", 1)
(A,) = W.clients
BR, PROP = f"{A}-one", f"{A}-one-std"
P, C = "/sandbox/v1/platform", "/sandbox/v1/clients"
THEME = "sourdough bread baking"
STARTER = ("Feed the sourdough starter", "Feed a sourdough starter with equal weights of flour and water; a regularly "
           "fed starter keeps the sourdough bread culture active for baking.")
HYDRATION = ("Bread dough hydration", "Hydration of sourdough bread dough is the weight of water divided by the weight "
             "of flour; a wetter dough bakes a more open crumb.")
STEAM = ("Steam for a crisp crust", "Steam in the oven during the first minutes of baking keeps the sourdough bread "
         "surface soft, so the loaf rises before the crust sets.")


def _ok(r, code: int = 200):
    assert r.status_code == code, r.text
    return r.json()


@pytest.fixture(scope="module")
def c(db, settings, admin_engine, tmp_path_factory):
    from brain_nexus.tests.conftest import TOKEN_TABLE

    mp = pytest.MonkeyPatch()
    mp.setenv("BN_PRODUCTION_RUNS_DIR", str(tmp_path_factory.mktemp("m43tc-runs")))
    mp.setenv("BN_MEDIA_STORE_DIR", str(tmp_path_factory.mktemp("m43tc-media")))
    mp.setenv("BN_PROVIDER_CONFIG", str(tmp_path_factory.mktemp("m43tc-cfg") / "absent.json"))
    with inprocess.build_client(settings, db, {**TOKEN_TABLE, **W.table}) as client:
        S.onboard(client, W)
        node = S.seed(client, W)[S.SOURDOUGH]["node_id"]
        _ok(client.post(f"{P}/clients/{A}/taxonomy", headers=W.h("padmin1"), json={"node_id": node}), 201)
        _ok(client.put(f"{C}/{A}/brands/{BR}/niches", headers=W.h(f"{A}:admin1"),
                       json={"node_ids": [node], "primary_node_id": node}))
        _ok(client.post(f"{C}/{A}/brands/{BR}/knowledge-grants", headers=W.h(f"{A}:admin1"),
                        json={"node_id": node, "reason": "the brand may use the client's own notes"}), 201)
        with admin_engine.begin() as conn:
            conn.execute(text("INSERT INTO properties VALUES (:p, :t, :b, :s, 'STANDARD')"),
                         {"p": PROP, "t": A, "b": BR, "s": f"{PROP}-standard"})
        client.node = node
        yield client
    mp.undo()


def note(c, title: str, content: str, *, approve: bool = True, ai: str | None = "allowed") -> str:
    iid = _ok(c.post(f"{C}/{A}/client-intelligence", headers=W.h(f"{A}:admin1"), json={"ai_use": ai,
        "title": title, "content": content, "node_id": c.node, "source_label": "bakery notes (synthetic)",
        "synthetic": True}), 201)["item_id"]
    if approve:
        _ok(c.post(f"{C}/{A}/client-intelligence/{iid}/review", headers=W.h(f"{A}:admin2"),
                   json={"decision": "approve", "note": "checked"}))
    return f"kn:client:{iid}"


def produce(c, **body):
    r = c.post("/sandbox/v1/production/runs", headers=W.h(f"{BR}:editor", idem=True), json={
        "brand_id": BR, "property_id": PROP, "pipeline": "shorts", "topic": THEME, "topic_source": "knowledge", **body})
    v = _ok(r, 202)
    return v, {s["key"]: s for s in v["stages"]}


def evidence(db, run_id: str) -> tuple[list[dict], dict]:
    """The references recorded for a production run and the steps of the Central Brain execution it delegated to."""
    with db.scoped(A, BR) as conn:
        refs = [dict(r) for r in conn.execute(text(
            "SELECT * FROM knowledge_references WHERE execution_id=:e AND step_id='topic_selection'"),
            {"e": run_id}).mappings()]
        child = conn.execute(text(
            "SELECT e.steps, e.execution_id FROM brain_executions e WHERE e.objective->>'kind' IS DISTINCT FROM"
            " 'production_run_b9c' AND e.spec_workflow_id='W09' AND e.brand_id=:b ORDER BY e.created_at DESC LIMIT 1"), {"b": BR}).mappings().first()
        cited = [dict(r) for r in conn.execute(text(
            "SELECT step_id, capability_id, item_ref, usage FROM knowledge_references WHERE execution_id=:e"),
            {"e": child["execution_id"]}).mappings()] if child else []
    steps = {s["capability_id"]: s.get("output") for s in (child["steps"] if child else [])}
    return refs, {"steps": steps, "refs": cited}


def test_pure_topic_rules():
    assert TC.clean_topic("Feeding a starter (part 2)") == "Feeding a starter"
    assert TC.same_topic("Feeding a sourdough starter", "sourdough starter feeding")
    assert not TC.same_topic("Feeding a starter", "Steam in the oven")
    assert TC.fits("Bread dough hydration", "shorts")
    assert not TC.fits("An exhaustive explanation of every hydration level in bread", "shorts")


def test_a_requested_topic_keeps_its_objective_and_hash():
    """The new fields join a run's objective only when knowledge chooses the topic (older idempotency keys hold)."""
    body = ProductionRunCreate(brand_id=BR, pipeline="shorts")
    assert (body.topic_source, body.on_no_topic, body.min_topic_score) == ("requested", "hold", 0.0)


def test_stored_knowledge_changes_topic_brief_and_script_of_later_runs(c, db, settings):
    # 1. nothing approved: the run holds and plans nothing; an unreviewed record changes nothing
    pending = note(c, "Unreviewed sourdough rumour", "Sourdough bread baking needs no water at all.", approve=False)
    v0, st0 = produce(c)
    assert st0["topic_selection"]["status"] == "HELD", st0["topic_selection"]
    assert "NO_KNOWLEDGE_TOPIC" in st0["topic_selection"]["reason"] and v0["run_status"] == "COMPLETED_WITH_HOLDS"
    assert st0["agent_delegation"]["status"] == "HELD" and evidence(db, v0["run_id"])[1]["steps"] == {}
    assert "FAILED" not in {s["status"] for s in v0["stages"]}, v0["stages"]

    # the brand's own reviewed memory (the run's memory stage requires some)
    MemoryIntelligence(db, settings).ingest(
        principal(actor="m43tc-editor", roles=("brand_editor",), tenant=A, brand=BR, prop=None, human=True), BR,
        "Our bakery brand explains sourdough bread baking step by step for beginners.", source_kind="brand_document",
        source_ref="doc:m43tc-0", origin="human", domain="brand", tags=("sourdough", "bread", "baking"))

    # 2. one approved record: it is the topic, and the brief and script cite it
    first = note(c, *STARTER)
    v1, st1 = produce(c)
    assert st1["topic_selection"]["status"] == "PASS", st1["topic_selection"]
    assert (v1["topic"], v1["requested_topic"], v1["topic_source"]) == (STARTER[0], THEME, "knowledge")
    refs1, child1 = evidence(db, v1["run_id"])
    assert [(r["item_ref"], r["usage"], r["purpose"], r["level"]) for r in refs1] == \
        [(first, "cited", "topic_selection", "client")]
    # the unreviewed record is context at most: no step was given it, none cites it
    assert {r["usage"] for r in child1["refs"] if r["item_ref"] == pending} <= {"context"}
    assert pending not in json.dumps(child1["steps"])
    assert st1["agent_delegation"]["status"] == "PASS", st1["agent_delegation"]

    # 3. a second approved record: the used topic is excluded, the new one is chosen
    second = note(c, *HYDRATION)
    v2, st2 = produce(c)
    assert v2["topic"] == HYDRATION[0], st2["topic_selection"]
    refs2, child2 = evidence(db, v2["run_id"])
    assert {r["item_ref"]: r["usage"] for r in refs2} == {second: "cited", first: "provided"}
    ex = {x["item_ref"]: x["excluded"] for x in st2["topic_selection"]["evidence"]["candidates"]}
    assert ex[second] is None and ex[first].startswith("already planned"), ex
    assert st2["agent_delegation"]["status"] == "PASS", st2["agent_delegation"]

    # the stored records changed the brief and the script, not only the title
    def brief_and_script(child):
        by_step = {}
        for r in child["refs"]:
            if r["usage"] == "cited":
                by_step.setdefault(r["capability_id"], set()).add(r["item_ref"])
        return {k: v for k, v in by_step.items() if k}

    s1, s2 = brief_and_script(child1), brief_and_script(child2)
    print("cited per capability", s1, s2)
    assert any(first in refs for refs in s1.values()), child1["refs"]
    assert any(second in refs for refs in s2.values()), child2["refs"]
    assert not any(second in refs for refs in s1.values())
    assert second in json.dumps(child2["steps"]) and second not in json.dumps(child1["steps"])
    assert HYDRATION[1].split(";")[0] in json.dumps(child2["steps"])
    assert HYDRATION[1].split(";")[0] not in json.dumps(child1["steps"])

    # "why this topic" explains the production run itself
    why = _ok(c.get(f"/sandbox/v1/category-knowledge/executions/{v2['run_id']}/why", headers=W.h(f"{BR}:editor"),
                    params={"brand_id": BR}))
    # Mission 45: the run also records what its later steps were given and cited, so the choice of the topic is read on its own
    chosen = [r["item_ref"] for r in why["references"] if r["step_id"] == "topic_selection" and r["usage"] == "cited"]
    assert why["topic"] == HYDRATION[0] and chosen == [second], why
    assert why["counts"]["cited"] == sum(1 for r in why["references"] if r["usage"] == "cited"), why


def test_only_an_active_human_approved_strategy_steers_the_choice(c, db, settings):
    note(c, *STEAM)
    note(c, "Shaping a round loaf", "Shape sourdough bread dough into a tight round loaf before the final rise so it "
         "holds its form while baking.")
    p = principal(actor="m43tc-reader", roles=("brand_editor",), tenant=A, brand=BR, prop=None, human=True)
    pick = lambda: TC.choose(db, settings, p, A, BR, THEME, "shorts")  # noqa: E731
    base = pick()
    winner = base["selected"]["topic"]
    assert winner in (STEAM[0], "Shaping a round loaf") and base["strategy_source"] is None
    scope = {"scope_level": "brand", "tenant_id": A, "brand_id": BR}
    avoid = "steam" if winner == STEAM[0] else "shaping"
    pid = _ok(c.post("/sandbox/v1/learning/proposals", headers=W.h(f"{A}:admin1"), json={
        **scope, "kind": "strategy", "target_key": "strategy:topic_preferences", "payload": {"topic_mix": {"bread": 1.0}, "topic_preferences": {"avoid": [avoid]}},
        "rationale": f"M43 strategy {uuid.uuid4().hex[:6]}"}), 201)["proposal_id"]
    act = lambda a: _ok(c.post(f"/sandbox/v1/learning/proposals/{pid}/{a}", headers=W.h(f"{A}:approver"),  # noqa: E731
                               json=scope))
    act("evaluate")
    act("approve")
    assert pick()["selected"]["topic"] == winner  # approved is not active: learning never applies itself
    act("activate")
    after = pick()
    assert after["selected"]["topic"] != winner and pid in after["strategy_source"][0]
    assert next(x for x in after["candidates"] if x["topic"] == winner)["excluded"] == \
        "an approved strategy avoids this topic"
    _ok(c.post(f"/sandbox/v1/learning/proposals/{pid}/rollback", headers=W.h(f"{A}:approver"),
               json={**scope, "reason": "M43 test: back"}))
    assert pick()["selected"]["topic"] == winner


def test_notes_nobody_answered_for_are_named_and_the_name_of_a_page_is_no_subject(c, db, settings):
    p = principal(actor="m43tc-reader", roles=("brand_editor",), tenant=A, brand=BR, prop=None, human=True)
    pick = lambda: TC.choose(db, settings, p, A, BR, "croissant lamination", "shorts")  # noqa: E731
    left = lambda: TC.subjects_left(db, A, BR, "shorts", [])  # noqa: E731
    note(c, "croissant-sheet: Page 1", "Croissant lamination keeps the butter cold between the folds of the dough.")
    before = left()
    waits = note(c, "Croissant lamination", "Croissant lamination folds cold butter into the dough in three turns.", ai=None)
    got = pick()
    assert got["selected"] is None and got["reason"].startswith("1 approved note is held back because nobody has said whether AI may read it"), got["reason"]
    assert [x["excluded"] for x in got["candidates"] if x["topic"] == "croissant-sheet"] == [TC.FILE_NAME]
    assert left() == {**before, "held_back": 1} and before["source"] == "notes"
    assert TC.also_waiting(db, A, BR).startswith("; 1 approved note is held back")  # a run without any fact says it too
    _ok(c.post(f"{C}/{A}/library/ai-use", headers=W.h(f"{A}:admin1"), json={
        "items": [{"kind": "note", "id": waits.rsplit(":", 1)[-1], "brand_id": None}], "answer": "allowed", "note": "the bakery wrote it"}))
    assert pick()["selected"]["topic"] == "Croissant lamination"
    assert left() == {**before, "left": before["left"] + 1} and TC.also_waiting(db, A, BR) == ""
    BrandMemory(db).add_knowledge(p, BR, kind="knowledge", title="Brioche proofing", content="Brioche proofs slowly because its dough is rich in butter.",
                                  source_ref="test:m45-own-note")
    assert left()["left"] == before["left"] + 2  # what the brand itself knows gives subjects too
    assert TC.subjects_left(db, A, BR, "shorts", ["Croissant lamination", STARTER[0]])["left"] == 1  # the second one was made already


def test_the_list_and_the_message_of_a_held_run_say_its_reason(c, db, settings, admin_engine):
    from brain_nexus.core.client_insights import ClientInsights
    from brain_nexus.workflows.automation.store import AutomationStore

    made, held, own = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    stages = [{"key": "research", "status": "PASS", "reason": "done"}, {"key": "topic_selection", "status": "HELD", "reason": "NO_KNOWLEDGE_TOPIC: no new subject is left; nothing was planned"},
              {"key": "agent_delegation", "status": "HELD", "reason": "a later one"}]
    with admin_engine.begin() as x:
        x.execute(text("SET LOCAL session_replication_role = replica"))
        x.execute(text("INSERT INTO brain_executions (execution_id, tenant_id, brand_id, actor_id, correlation_id, idempotency_key, request_sha256, temporal_workflow_id,"
                       " spec_workflow_id, status, objective, result) VALUES (:e, :t, :b, 'agent:run', 'c', :k, :h, :k, 'W12', 'HELD', '{}', CAST(:r AS jsonb))"),
                  {"e": made, "t": A, "b": BR, "k": f"m43tc-{made}", "h": "0" * 64, "r": json.dumps({"stages": stages})})
        for rid, code in ((held, None), (own, "SCHEDULING_HELD")):
            x.execute(text("INSERT INTO automation_runs (run_id, tenant_id, brand_id, automation_id, automation_version, trigger, idempotency_key, status, error_code, detail,"
                           " created_by) VALUES (:i, :t, :b, :a, 1, 'schedule', :k, 'held', :c, CAST(:d AS jsonb), 'm43tc')"),
                      {"i": rid, "t": A, "b": BR, "a": uuid.uuid4(), "k": f"m43tc-{rid}", "c": code, "d": json.dumps({"result": {"run_id": str(made)}})})
            x.execute(text("INSERT INTO client_notifications (notification_id, tenant_id, brand_id, kind, severity, title, detail, subject_type, subject_id, dedup_key) VALUES"
                           " (:n, :t, :b, 'automation.run_held', 'warning', 'Automation run held for review', 'attempt 1', 'automation_run', :i, :k)"),
                      {"n": uuid.uuid4(), "t": A, "b": BR, "i": str(rid), "k": f"m43tc:{rid}"})
    try:
        p = principal(actor="m43tc-reader", roles=("tenant_admin",), tenant=A, brand=None, prop=None, human=True)
        rows = {r["run_id"]: r for r in AutomationStore(db, settings).runs(p, A)["items"]}
        assert (rows[str(held)]["error_code"], rows[str(held)]["detail"]["error"]) == ("NO_KNOWLEDGE_TOPIC", "no new subject is left; nothing was planned")
        assert rows[str(own)]["error_code"] == "SCHEDULING_HELD" and "error" not in rows[str(own)]["detail"]
        said = {n["subject_id"]: n["detail"] for n in ClientInsights(db, settings).notifications(p, A)["items"]}
        assert said[str(held)] == "No new subject is left; nothing was planned" and said[str(own)] == "attempt 1"
    finally:
        with admin_engine.begin() as x:
            x.execute(text("SET LOCAL session_replication_role = replica"))
            for t, k in (("client_notifications", "dedup_key"), ("automation_runs", "idempotency_key"), ("brain_executions", "idempotency_key")):
                x.execute(text(f"DELETE FROM {t} WHERE tenant_id = :t AND {k} LIKE 'm43tc%'"), {"t": A})
