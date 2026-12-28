"""Mission 44 (OP-08, OP-15): stored knowledge is really used, for each client its own.

The real path, end to end, on a throwaway database with mock AI: an approved automation with topic source "knowledge" ->
the choice of the topic -> the script's input -> the stored references. Two synthetic clients of the same niche with the
same general notes and the same theme; each has one own approved item about it, one as brand knowledge and one as client
knowledge. Every reference is followed back to the stored row.
"""

from __future__ import annotations

import json

from sqlalchemy import text

from brain_nexus.memory import enrichment
from brain_nexus.tests import m43_automation_support as A
from brain_nexus.tests.test_m44_learning_effect import bakeries, c, script, stage  # noqa: F401 - fixture

W = bakeries("m44ku")
ONE, TWO = W.clients
THEME = "how long can bread dough rest in the cold"
OWN = {ONE: ("Cold dough rest of a day", "Rest the bread dough a full day in the cold and the crust turns deep brown."),
       TWO: ("Cold dough rest for rye", "A rye bread dough rests in the cold only until the surface shows small cracks.")}
NOT_REVIEWED = ("Cold dough rest secret", "How long bread dough can rest in the cold is a secret nobody has checked.")


def _client_note(c, cid: str, title: str, content: str, *, approve: bool) -> str:  # noqa: F811
    base = f"{A.C}/{cid}/client-intelligence"
    niches = A.ok(c.get(f"{A.C}/{cid}/brands/{cid}-one/niches", headers=W.h(f"{cid}:admin1")))["selections"]
    node = next(n["node_id"] for n in niches if n["is_primary"])
    iid = A.ok(c.post(base, headers=W.h(f"{cid}:admin1"), json={"ai_use": "allowed",
        "title": title, "content": content, "node_id": node, "source_label": "synthetic notes", "synthetic": True}), 201)["item_id"]
    if approve:
        A.ok(c.post(f"{base}/{iid}/review", headers=W.h(f"{cid}:admin2"), json={"decision": "approve", "note": "checked"}))
    return iid


def _resolve(db, cid: str, level: str, item_id: str):
    """The stored row a reference names, read as this client."""
    table = {"brand": "memory_items", "client": enrichment.ITEM_TABLE["client"]}[level]
    with db.scoped(cid, f"{cid}-one") as conn:
        return conn.execute(text(f"SELECT title, content FROM {table} WHERE item_id=CAST(:i AS uuid)"), {"i": item_id}).first()


def test_an_automation_writes_from_the_clients_own_approved_item_and_records_it(c, db, monkeypatch):  # noqa: F811
    from brain_nexus.agents.central_brain.service import CentralBrain

    given: dict[str, dict] = {}  # execution -> what the script step really received
    before = CentralBrain.build_inputs

    def watched(self, plan, step_id, *a, **kw):
        out = before(self, plan, step_id, *a, **kw)
        execution = a[3] if len(a) > 3 else kw.get("execution_id", "")
        if next(s for s in plan.steps if s.step_id == step_id).capability_id == "C021":
            given[str(execution)] = out
        return out

    monkeypatch.setattr(CentralBrain, "build_inputs", watched)
    ids = {ONE: A.ok(c.post("/sandbox/v1/knowledge/items", headers=W.h(f"{ONE}-one:editor"), json={
        "brand_id": f"{ONE}-one", "kind": "knowledge", "title": OWN[ONE][0], "content": OWN[ONE][1],
        "source_ref": "synthetic:m44ku", "topic": "bread dough"}), 201)["item_id"],
        TWO: _client_note(c, TWO, *OWN[TWO], approve=True)}
    waiting = _client_note(c, ONE, *NOT_REVIEWED, approve=False)
    level = {ONE: "brand", TWO: "client"}

    seen = {}
    for cid in W.clients:
        aid = A.automation(c, W, cid, "youtube_short", name=f"From own knowledge {cid}", topic_source="knowledge", topic_hint=THEME)
        run = A.ok(c.post(f"{A.AU}/{aid}/runs", headers=W.h(f"{cid}-one:editor", idem=True), json={"trigger": "manual"}), 202)
        assert run["status"] == "awaiting_approval", run["detail"]
        v = A.ok(c.get(f"/sandbox/v1/production/runs/{run['detail']['result']['run_id']}", headers=W.h(f"{cid}-one:editor")))
        eid, beats, _ = script(db, cid, v)
        with db.scoped(cid, f"{cid}-one") as conn:
            refs = [dict(r) for r in conn.execute(text(
                "SELECT execution_id::text AS e, step_id, capability_id, usage, level, item_ref, item_id, title FROM knowledge_references"
                " WHERE execution_id IN (CAST(:a AS uuid), CAST(:b AS uuid))"), {"a": v["run_id"], "b": eid}).mappings()]
            stored = [json.dumps(dict(r), default=str, ensure_ascii=False) for r in conn.execute(text(
                "SELECT objective, context, steps, result FROM brain_executions WHERE execution_id IN"
                " (CAST(:a AS uuid), CAST(:b AS uuid))"), {"a": v["run_id"], "b": eid}).mappings()]
        seen[cid] = {"v": v, "eid": eid, "beats": beats, "refs": refs, "stored": stored}

    for cid, other in ((ONE, TWO), (TWO, ONE)):
        s, (title, fact) = seen[cid], OWN[cid]
        # 1. the choice: this client's own approved item, by its id
        choice = stage(s["v"], "topic_selection")["evidence"]["topic_choice"]
        pick = choice["selected"]
        assert (s["v"]["topic"], pick["topic"], pick["item_id"], pick["level"]) == (title, title, ids[cid], level[cid]), choice["reason"]
        # 2. its text is in what the script step was given, under the same reference
        points = json.dumps(given[s["eid"]], default=str, ensure_ascii=False)
        assert fact in points and f'"{pick["item_ref"]}"' in points, points[:2000]
        # 3. the script says it and names the item as support
        assert any(pick["item_ref"] in b["support"] and fact.rstrip(".").lower() in b["text"].lower() for b in s["beats"]), s["beats"]
        # 4. the references of the choice and of the script lead to the stored row
        cited = [r for r in s["refs"] if r["usage"] == "cited" and r["item_ref"] == pick["item_ref"]]
        assert {(s["v"]["run_id"], "topic_selection", None), } <= {(r["e"], r["step_id"], r["capability_id"]) for r in cited}
        assert (s["eid"], "C021") in {(r["e"], r["capability_id"]) for r in cited}, cited
        assert {tuple(_resolve(db, cid, r["level"], r["item_id"])) for r in cited} == {(title, fact)}
        # 5. nothing of the other client: not chosen, not a candidate, not in a prompt, not in a record, not readable
        for blob in (*s["stored"], json.dumps(s["v"], ensure_ascii=False), points, json.dumps(s["refs"])):
            assert not [x for x in (ids[other], *OWN[other]) if x in blob]
        assert _resolve(db, cid, level[other], ids[other]) is None
        why = A.ok(c.get(f"/sandbox/v1/category-knowledge/executions/{s['eid']}/why", headers=W.h(f"{cid}-one:editor"),
                         params={"brand_id": f"{cid}-one"}))
        assert title in {r["title"] for r in why["references"] if r["usage"] == "cited"}
        assert c.get(f"/sandbox/v1/category-knowledge/executions/{seen[other]['eid']}/why", headers=W.h(f"{cid}-one:editor"),
                     params={"brand_id": f"{cid}-one"}).status_code == 404
    # an item nobody reviewed fits the theme too: it may stand in the context, marked as such, and goes no further
    s = seen[ONE]
    with db.scoped(ONE, f"{ONE}-one") as conn:
        steps, context = conn.execute(text("SELECT steps, context FROM brain_executions WHERE execution_id=CAST(:e AS uuid)"),
                                      {"e": s["eid"]}).one()
    held = [i for x in context["items"] if x["key"] == "category_knowledge" for i in x["value"]["items"] if waiting in i["item_ref"]]
    assert held and {i["usage"] for i in held} == {"context_only"}
    for blob in (json.dumps(steps), json.dumps(s["v"]), json.dumps(given[s["eid"]], default=str)):
        assert waiting not in blob and NOT_REVIEWED[0] not in blob and NOT_REVIEWED[1] not in blob
    assert {r["usage"] for r in s["refs"] if waiting in r["item_ref"]} <= {"context"}
