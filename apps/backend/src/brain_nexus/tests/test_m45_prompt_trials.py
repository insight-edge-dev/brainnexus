"""Mission 45: an approved prompt version is tried with a stated share of the pieces of one brand, the group of a piece is worked out
and never changes, and the result is only a proposal. And a version is bound to the exact model it was tested with.

Decisions of people and the texts of models are made up here; ``provider`` in a stored context stands in for a real model."""

from __future__ import annotations

import json
import secrets
import uuid
from types import SimpleNamespace

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.agents.central_brain import prompt_models as pm
from brain_nexus.agents.central_brain import prompt_release as pr
from brain_nexus.agents.central_brain import prompt_trials as pt
from brain_nexus.agents.central_brain.intelligence import claims_tasks  # noqa: F401  (registers its rules)
from brain_nexus.agents.central_brain.intelligence import script_task as sc
from brain_nexus.agents.central_brain.intelligence.base import run_brain_task
from brain_nexus.agents.central_brain.model_tasks import TaskBinding
from brain_nexus.scenarios import inprocess
from brain_nexus.tests.conftest import T1, T2
from brain_nexus.tests.test_m41_content_api import _wire
from brain_nexus.tests.test_m44_script import FACTS, GOOD, Model
from brain_nexus.tests.test_prompt_api import PR, TABLE, _body, _idem

B, OTHER = "brand-m45tr", "brand-m45tr-2"
KEYS = {n: secrets.token_urlsafe(32) for n in ("ann", "ben", "sam", "eve", "view")}
WHO = {"ann": (T1, B, ["publisher", "sandbox_approver"]), "ben": (T1, B, ["sandbox_approver"]), "sam": (T1, OTHER, ["publisher", "sandbox_approver"]),
       "eve": (T2, "brand-b1", ["publisher", "sandbox_approver"]), "view": (T1, B, ["client_viewer"])}
MINE = {KEYS[n]: {"actor_id": f"m45tr-{n}", "tenant_id": t, "brand_id": b, "roles": r, "human": True} for n, (t, b, r) in WHO.items()}
KEYS["root"] = secrets.token_urlsafe(32)
MINE[KEYS["root"]] = {"actor_id": "m45tr-root", "tenant_id": "platform-operator", "roles": ["platform_admin"], "human": True}
SAID = "Close every part with one question for the viewer."
TASK, ROLE, CAP = "brain_script_writing", "A15", "C021"
TR = "/sandbox/v1/prompts/trials"


def h(who: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {KEYS[who]}", **_idem()}


@pytest.fixture(scope="module")
def client(db, settings, admin_engine):
    with admin_engine.begin() as c:
        for b in (B, OTHER):
            c.execute(text("INSERT INTO brands (brand_id, tenant_id, name) VALUES (:b, :t, :b) ON CONFLICT DO NOTHING"), {"b": b, "t": T1})
    with inprocess.build_client(settings, db, {**TABLE, **MINE}) as c:
        yield c


def release(c, said=SAID, *, approve=True) -> dict:
    r = c.post(f"{PR}/optimizations", headers=h("ann"), json=_body(target_role_id=ROLE, target_capability_id=CAP, brand_id=B, changes=[
        {"section": "task_guidance", "operation": "add", "defect_id": "D1", "text": said, "rationale": "drafts stay abstract"}]))
    assert r.status_code == 202 and r.json()["status"] == "AWAITING_APPROVAL", r.text
    return approved(c, r.json()) if approve else r.json()


def approved(c, out: dict) -> dict:
    a = next(i for i in c.get("/sandbox/v1/approvals", headers=h("ben"), params={"order": "newest", "limit": 100}).json()["items"] if i["approval_id"] == out["approval_id"])
    r = c.post(f"/sandbox/v1/approvals/{out['approval_id']}/decision", headers=h("ben"), json={"decision": "approve", "asset_hash": a["asset_hash"], "note": "trial test"})
    assert r.status_code == 200, r.text
    return out


def piece(eng, *, key: str | None = None, brand: str = B) -> str:
    """A stored run, as a production run stores itself before its first call."""
    e = str(uuid.uuid4())
    with eng.begin() as c:
        c.execute(text("INSERT INTO brain_executions (execution_id, tenant_id, brand_id, actor_id, correlation_id, idempotency_key, request_sha256, temporal_workflow_id,"
                       " status, objective, result) VALUES (CAST(:e AS uuid), :t, :b, 'm45tr', :e, :k, :h, :w, 'RUNNING', CAST(:o AS jsonb), '{}')"),
                  {"e": e, "t": T1, "b": brand, "k": key or f"m45tr:{e}", "h": "a" * 64, "w": f"central-brain-{e}", "o": json.dumps({"topic": f"Piece {e[:4]}"})})
    return e


def call(c, run: str, brand: str = B) -> tuple[dict | None, str]:
    """One model task of this run; the model only writes down what it was sent."""
    svc, m = c.app.state.sandbox, Model(GOOD)
    rt = SimpleNamespace(binding=TaskBinding(tenant_id=T1, brand_id=brand, workflow_id="W12", step_id="s", run_id=run, correlation_id="r", provider_id="openai",
                                             mode="provider", prompts=pr.of_gateway(svc.brain.gateway, svc.brain.registry)),
                         handle=m, step=SimpleNamespace(role_id=ROLE, capability_id="C096"))
    res = run_brain_task(sc.SCRIPT_WRITING, {"topic": "Loss limits for beginners", "format": "faceless_short", "language": "en", "knowledge": FACTS}, rt)
    return res.record.prompt_version, str([x.parts[0].text for x in m.asked[0].messages])


def start(c, out: dict, share: int = 50, who: str = "ann", code: int = 201) -> dict:
    r = c.post(TR, headers=h(who), json={"brand_id": WHO[who][1], "execution_id": out["execution_id"], "share": share, "reason": "see it with real pieces first"})
    assert r.status_code == code, r.text
    return r.json()


def act(c, trial: dict, what: str, who: str = "ann", code: int = 200, **more) -> dict:
    r = c.post(f"{TR}/{trial['trial_id']}/{what}", headers=h(who), json={"brand_id": WHO[who][1], "note": "as agreed", **more})
    assert r.status_code == code, r.text
    return r.json()


def seen(c, trial: dict, who: str = "ann") -> dict:
    got = c.get(TR, headers=h(who), params={"brand_id": WHO[who][1]}).json()
    _wire(got)  # what the page may show
    return next(x for x in got["items"] if x["trial_id"] == trial["trial_id"])


def decided(eng, run: str, version: str, ok: bool, *, real: bool = True) -> None:
    """A model wrote the piece with ``version`` ("" = the fixed rules) and a person decided about it."""
    a = str(uuid.uuid4())
    with eng.begin() as c:
        c.execute(text("INSERT INTO approvals (approval_id, tenant_id, brand_id, subject_ref, asset_sha256, author_id, risk_class, level, decision, source, synthetic)"
                       " SELECT CAST(:a AS uuid), tenant_id, brand_id, :s, :h, 'agent', risk_class, level, 'PENDING', source, synthetic FROM approvals WHERE brand_id = :b LIMIT 1"),
                  {"a": a, "s": f"piece:{run}", "h": "b" * 64, "b": B})
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("UPDATE approvals SET decision = :d, approver_id = 'm45tr-ben', decided_at = now() WHERE approval_id = CAST(:a AS uuid)"), {"a": a, "d": "GO" if ok else "REJECTED"})
        c.execute(text("UPDATE brain_executions SET approval_id = CAST(:a AS uuid) WHERE execution_id = CAST(:e AS uuid)"), {"a": a, "e": run})
        c.execute(text("INSERT INTO run_contexts (context_id, tenant_id, brand_id, execution_id, step_id, role_id, capability_id, body, body_sha256) VALUES (:i, :t, :b,"
                       " CAST(:e AS uuid), 'stage-script', :r, :c, CAST(:j AS jsonb), :h)"),
                  {"i": uuid.uuid4(), "t": T1, "b": B, "e": run, "r": ROLE, "c": CAP, "h": secrets.token_hex(32),
                   "j": json.dumps({"prompt": {"release": version or None, "answered_by": "provider" if real else "mock_adapter"}})})


# ---- the rules, without a database -----------------------------------------------------------------------------------------------------
def test_the_share_is_kept_and_the_group_of_a_piece_never_changes():
    trial, pieces = str(uuid.uuid4()), [str(uuid.uuid4()) for _ in range(4000)]
    got = [pt.arm(trial, p, 20) for p in pieces]
    assert 0.17 < got.count("new") / len(got) < 0.23 and got == [pt.arm(trial, p, 20) for p in pieces]
    assert got != [pt.arm(str(uuid.uuid4()), p, 20) for p in pieces]  # another trial draws anew


def test_nothing_is_said_from_few_pieces_and_a_worse_version_cannot_be_proposed():
    g = lambda ok, n: {"decided": n, "as_written": ok}  # noqa: E731
    assert pt.judge(g(9, 9), g(0, 9)) | {"text": ""} == {"needed": 10, "low": None, "high": None, "state": "collecting", "may_be_proposed": False, "text": ""}
    assert (pt.judge(g(19, 20), g(6, 20))["state"], pt.judge(g(19, 20), g(6, 20))["may_be_proposed"]) == ("better", True)
    assert (pt.judge(g(6, 20), g(19, 20))["state"], pt.judge(g(6, 20), g(19, 20))["may_be_proposed"]) == ("worse", False)
    r = pt.judge(g(8, 12), g(7, 12))
    assert r["state"] == "no_difference" and "not shown to be better" in r["text"] and r["low"] < 0 < r["high"]


# ---- the whole way ---------------------------------------------------------------------------------------------------------------------
def test_a_trial_from_the_start_to_the_accepted_proposal(client, admin_engine, db):
    out = release(client, approve=False)
    t = start(client, out)
    first = piece(admin_engine)
    assert SAID not in call(client, first)[1] and seen(client, t)["pieces"] == []  # not approved yet: nothing is tried
    approved(client, out)
    runs = [piece(admin_engine) for _ in range(60)]
    used = {}
    for r in runs[:24]:
        version, sent = call(client, r)
        arm = pt.arm(t["trial_id"], r, 50)
        assert (SAID in sent) is (arm == "new"), arm
        assert version == ({"version_id": out["version_id"], "sha256": out["prompt_sha256"], "release": out["execution_id"], "sent": True, "trial": t["trial_id"]}
                           if arm == "new" else None)
        used[r] = arm
    assert set(used.values()) == {"new", "before"}
    now = seen(client, t)
    assert {x["execution_id"]: x["arm"] for x in now["pieces"]} == used and now["new"]["version_id"] == out["version_id"]
    assert now["before"]["version_id"] not in (None, out["version_id"]) and now["result"]["state"] == "collecting" and not now["can_propose"]
    r = next(iter(used))  # asked again, and in the next version of the same piece: the same group
    assert (SAID in call(client, r)[1]) is (used[r] == "new")
    again = piece(admin_engine, key=f"content-regen:pr-{r}:v1")
    assert (SAID in call(client, again)[1]) is (used[r] == "new") and len(seen(client, t)["pieces"]) == len(used)
    # another brand of the same client, and a call outside a piece, never get it
    assert SAID not in call(client, piece(admin_engine, brand=OTHER), OTHER)[1] and SAID not in call(client, str(uuid.uuid4()))[1]
    targets = client.get(f"{PR}/targets", headers=h("ann"), params={"brand_id": B}).json()["items"]
    assert next(x for x in targets if x["capability_id"] == CAP)["active_version_id"] is None
    reg = client.get(f"{PR}/registry", headers=h("ann"), params={"brand_id": B, "role_id": ROLE, "capability_id": CAP}).json()
    assert reg["releases"][0]["trial"] == "running" and reg["active"]["source"] != "release"
    # people decide: the new version is approved as written more often
    for r in runs[24:]:
        used[r] = "new" if SAID in call(client, r)[1] else "before"
    for n, (r, arm) in enumerate(used.items()):
        decided(admin_engine, r, out["version_id"] if arm == "new" else "", arm == "new" or n % 4 == 0)
    now = seen(client, t)
    assert now["result"]["state"] == "better" and now["new"]["decided"] >= pt.FEWEST and not now["can_propose"]  # only after it was stopped
    act(client, t, "propose", code=409)
    act(client, t, "stop")
    late = piece(admin_engine)
    assert SAID not in call(client, late)[1] and SAID not in call(client, next(r for r, a in used.items() if a == "new"))[1]  # stopped: from the next call on
    assert late not in {x["execution_id"] for x in seen(client, t)["pieces"]}
    act(client, t, "decision", who="ben", code=409, accept=True)  # nothing was proposed
    assert act(client, t, "propose")["state"] == "proposed" and SAID not in call(client, piece(admin_engine))[1]  # a proposal changes nothing
    assert act(client, t, "decision", code=403, accept=True)["error_code"] == "SECOND_PERSON"
    act(client, t, "decision", who="view", code=403, accept=True)
    done = act(client, t, "decision", who="ben", accept=True)
    assert done["state"] == "accepted" and [e["kind"] for e in done["events"]] == ["stopped", "proposed", "accepted"]
    assert SAID in call(client, piece(admin_engine))[1]  # now for every piece
    client.post(f"{PR}/releases/{out['execution_id']}/rollback", headers=h("ben"), json={"reason": "end of the test"})
    assert SAID not in call(client, piece(admin_engine))[1]


def test_practice_pieces_and_pieces_that_changed_on_the_way_carry_nothing(client, admin_engine):
    out = release(client, "Name one everyday example in every part.")
    t = start(client, out)
    for _ in range(30):
        r = piece(admin_engine)
        call(client, r)
        arm = pt.arm(t["trial_id"], r, 50)
        decided(admin_engine, r, out["version_id"] if arm == "new" else "", arm == "new", real=False)
    mixed = next(p for p in iter(lambda: piece(admin_engine), None) if pt.arm(t["trial_id"], p, 50) == "new")
    call(client, mixed)
    decided(admin_engine, mixed, "", True)
    now = seen(client, t)
    assert (now["new"]["decided"], now["before"]["decided"], now["new"]["mixed"]) == (0, 0, 1) and now["result"]["state"] == "collecting"
    act(client, t, "stop")
    assert act(client, t, "propose", code=409)["error_code"] == "RESULT_DOES_NOT_CARRY"
    assert start(client, out, code=409)["error_code"] == "TRIED_ALREADY"


def tried(c, eng, trial: dict, group: str, n: int) -> list[str]:
    """``n`` new pieces of this group that went through their first call."""
    out = []
    while len(out) < n:
        r = piece(eng)
        if pt.arm(trial["trial_id"], r, trial["share"]) == group:
            call(c, r)
            out.append(r)
    return out


def refuse(c, eng, run: str, version: str) -> None:
    """A person refuses the piece in the application itself."""
    decided(eng, run, version, False)
    with eng.begin() as conn:
        conn.execute(text("SET LOCAL session_replication_role = replica"))
        a, h_ = conn.execute(text("UPDATE approvals SET decision = 'PENDING', approver_id = NULL, decided_at = NULL WHERE approval_id = (SELECT approval_id FROM brain_executions"
                                  " WHERE execution_id = CAST(:e AS uuid)) RETURNING approval_id, asset_sha256"), {"e": run}).one()
    r = c.post(f"/sandbox/v1/approvals/{a}/decision", headers=h("ben"), json={"decision": "reject", "asset_hash": h_, "note": "not good enough"})
    assert r.status_code == 200 and r.json()["decision"] == "REJECTED", r.text


def open_points(c, who: str = "root", url: str = "platform/priorities") -> list[dict]:
    r = c.get(f"/sandbox/v1/{url}", headers=h(who))
    assert r.status_code == 200, r.text
    return [x for x in r.json()["items"] if x["kind"] == "trial" and x["brand_id"] in (B, OTHER)]


def test_a_clearly_worse_version_is_held_by_itself_and_a_person_decides_how_it_goes_on(client, admin_engine, db):
    said = "Repeat the title at the end of every part."
    out = release(client, said)
    t = start(client, out)
    v = out["version_id"]
    new, before = tried(client, admin_engine, t, "new", pt.FEWEST), tried(client, admin_engine, t, "before", pt.FEWEST)
    open_ = tried(client, admin_engine, t, "new", 1)[0]
    for r in before:
        decided(admin_engine, r, "", True)
    for r in new[:-1]:
        decided(admin_engine, r, v, False)
    tried(client, admin_engine, t, "new", 1)  # the next piece looks at the figures: too few pieces, however bad they are
    now = seen(client, t)
    assert (now["state"], now["result"]["state"], now["new"]["decided"]) == ("running", "collecting", pt.FEWEST - 1) and not now["can_resume"]
    act(client, t, "resume", code=409)
    assert open_points(client) == []
    refuse(client, admin_engine, new[-1], v)  # the last decision that was missing
    now = seen(client, t)
    assert (now["state"], now["result"]["state"], now["can_stop"], now["can_resume"], now["can_propose"]) == ("held", "worse", True, True, False)
    assert [(e["kind"], e["by"]) for e in now["events"]] == [("held", pt.HOLDER)] and "less often" in now["events"][0]["note"]
    with db.scoped(T1, B) as c:
        d = c.execute(text("SELECT detail FROM prompt_trial_events WHERE trial_id = CAST(:i AS uuid)"), {"i": t["trial_id"]}).scalar_one()
        assert (d["new"]["decided"], d["new"]["as_written"], d["before"]["as_written"], d["result"]["state"]) == (pt.FEWEST, 0, pt.FEWEST, "worse") and d["result"]["high"] < 0
        assert c.execute(text("SELECT count(*) FROM audit_log WHERE tenant_id = :t AND event::text LIKE '%prompt.trial_held%' AND event::text LIKE :i"),
                         {"t": T1, "i": f"%{t['trial_id']}%"}).scalar_one() == 1
    # an open point of the platform, above everything else; never in the list of the client, and closed to the client's people
    point, = open_points(client)
    assert (point["brand_id"], point["state"], point["owner"]) == (B, "open", None) and "Script of a real piece" in point["title"] and "since 20" in point["goal"]
    whole = client.get("/sandbox/v1/platform/priorities", headers=h("root")).json()
    assert whole["items"][0]["kind"] == "trial" and whole["incomplete"] == sum(1 for x in whole["items"] if x["gaps"] and x["kind"] != "trial")
    assert open_points(client, "ann", "content-strategy/priorities") == []
    assert client.get("/sandbox/v1/platform/priorities", headers=h("ann")).status_code == 403
    # every piece works with the version before now, and no new piece is taken in
    late = next(p for p in iter(lambda: piece(admin_engine), None) if pt.arm(t["trial_id"], p, 50) == "new")
    assert said not in call(client, late)[1] and said not in call(client, open_)[1] and late not in {x["execution_id"] for x in seen(client, t)["pieces"]}
    reg = client.get(f"{PR}/registry", headers=h("ann"), params={"brand_id": B, "role_id": ROLE, "capability_id": CAP}).json()
    assert next(x for x in reg["releases"] if x["execution_id"] == out["execution_id"])["trial"] == "held"
    # no other version starts its trial meanwhile, and nothing is proposed from it
    other = release(client, "Say every name in full once.", approve=False)
    assert start(client, other, code=409)["error_code"] == "TRIAL_RUNNING"
    act(client, t, "propose", code=409)
    for who, code in (("view", 403), ("sam", 404), ("eve", 404)):
        act(client, t, "resume", who=who, code=code)
    # the database: the system never lets it go on or decides, a person never writes a hold, and a hold needs its figures
    put = "INSERT INTO prompt_trial_events (event_id, trial_id, tenant_id, brand_id, kind, note, detail, actor_id) VALUES (gen_random_uuid(), CAST(:i AS uuid), :t, :b, :k, 'by hand', CAST(:d AS jsonb), :a)"
    figures = json.dumps(d)
    for kind, actor, detail, why in (("resumed", pt.HOLDER, "{}", "only a person"), ("stopped", "agent:A15", "{}", "only a person"), ("held", "m45tr-ann", figures, "only a person"),
                                     ("held", pt.HOLDER, "{}", "the figures it rests on"), ("held", pt.HOLDER, figures, "only a running trial")):
        with pytest.raises(DBAPIError, match=why), db.scoped(T1, B) as c:
            c.execute(text(put), {"i": t["trial_id"], "t": T1, "b": B, "k": kind, "d": detail, "a": actor})
    with pytest.raises(DBAPIError, match="is held"), db.scoped(T1, B) as c:
        c.execute(text("INSERT INTO prompt_trial_pieces (trial_id, piece_id, tenant_id, brand_id, arm, version_id) VALUES (CAST(:t AS uuid), CAST(:p AS uuid), :c, :b, 'new', 'v')"),
                  {"t": t["trial_id"], "p": late, "c": T1, "b": B})
    # a person knows the figures and lets it go on: the same figures do not hold it again, as many new ones do
    assert act(client, t, "resume")["state"] == "running" and said in call(client, late)[1]
    assert open_points(client) == []
    more = tried(client, admin_engine, t, "new", pt.FEWEST)
    for r in more[:-1]:
        decided(admin_engine, r, v, False)
    tried(client, admin_engine, t, "new", 1)
    assert seen(client, t)["state"] == "running"
    decided(admin_engine, more[-1], v, False)
    last = next(p for p in iter(lambda: piece(admin_engine), None) if pt.arm(t["trial_id"], p, 50) == "new")
    assert said not in call(client, last)[1]  # held by the call for the next piece, before this piece got the version
    now = seen(client, t)
    assert now["state"] == "held" and [e["kind"] for e in now["events"]] == ["held", "resumed", "held"] and len(open_points(client)) == 1
    done = act(client, t, "stop")
    assert open_points(client) == []
    assert (done["state"], done["can_propose"], done["can_resume"]) == ("stopped", False, False)
    act(client, t, "resume", code=409)
    assert act(client, t, "propose", code=409)["error_code"] == "RESULT_DOES_NOT_CARRY"
    client.post(f"{PR}/releases/{out['execution_id']}/rollback", headers=h("ben"), json={"reason": "end of the test"})


def test_a_version_that_is_not_clearly_worse_stays_on_trial(client, admin_engine):
    said = "Use short words in every part."
    out = release(client, said)
    t = start(client, out)
    for n, r in enumerate(tried(client, admin_engine, t, "new", pt.FEWEST)):
        decided(admin_engine, r, out["version_id"], n >= 3)
    for n, r in enumerate(tried(client, admin_engine, t, "before", pt.FEWEST)):
        decided(admin_engine, r, "", n >= 1)
    late = next(p for p in iter(lambda: piece(admin_engine), None) if pt.arm(t["trial_id"], p, 50) == "new")
    assert said in call(client, late)[1]
    now = seen(client, t)
    assert (now["state"], now["result"]["state"], now["events"]) == ("running", "no_difference", [])
    assert (now["new"]["as_written"], now["before"]["as_written"]) == (pt.FEWEST - 3, pt.FEWEST - 1)
    act(client, t, "stop")
    client.post(f"{PR}/releases/{out['execution_id']}/rollback", headers=h("ben"), json={"reason": "end of the test"})


def test_only_one_trial_at_a_time_and_only_of_the_own_brand(client, admin_engine, db):
    one, two = release(client, "Say the unit of every figure."), release(client, "Name the source of every figure.")
    t = start(client, one, share=5)
    assert start(client, two, code=409)["error_code"] == "TRIAL_RUNNING"
    start(client, two, share=60, code=422)
    assert start(client, two, who="sam", code=404) and start(client, two, who="view", code=403) and start(client, two, who="eve", code=404)
    act(client, t, "stop", who="sam", code=404)
    act(client, t, "stop", who="eve", code=404)
    assert client.get(TR, headers=h("eve"), params={"brand_id": B}).status_code in (403, 404)
    # the database keeps the rules for every writer
    p = piece(admin_engine)
    wrong = "before" if pt.arm(t["trial_id"], p, 5) == "new" else "new"
    put = "INSERT INTO prompt_trial_pieces (trial_id, piece_id, tenant_id, brand_id, arm, version_id) VALUES (CAST(:t AS uuid), CAST(:p AS uuid), :c, :b, :a, 'v')"
    with pytest.raises(DBAPIError, match="worked out, not chosen"), db.scoped(T1, B) as c:
        c.execute(text(put), {"t": t["trial_id"], "p": p, "c": T1, "b": B, "a": wrong})
    for q in ("UPDATE prompt_trials SET share_percent = 50", "DELETE FROM prompt_trial_pieces", "UPDATE prompt_trial_events SET actor_id = 'x'"):
        with pytest.raises(DBAPIError), db.scoped(T1, B) as c:
            c.execute(text(q)) if "events" not in q else (act(client, t, "stop"), c.execute(text(q)))
    with pytest.raises(DBAPIError, match="has ended"), db.scoped(T1, B) as c:
        c.execute(text(put), {"t": t["trial_id"], "p": p, "c": T1, "b": B, "a": pt.arm(t["trial_id"], p, 5)})
    for x in (one, two):
        client.post(f"{PR}/releases/{x['execution_id']}/rollback", headers=h("ben"), json={"reason": "end of the test"})


# ---- the exact model ----------------------------------------------------------------------------------------------------------------------
def test_a_version_is_used_only_with_the_model_it_was_tested_with(client, admin_engine, monkeypatch):
    model = {"now": "writer-2026-05-01"}
    monkeypatch.setattr(pm, "configured", lambda tenant, brand, task: model["now"])
    line = "Give every part a short heading of its own."
    out = release(client, line)
    waits = lambda: next(x for x in client.get(f"{PR}/targets", headers=h("ann"), params={"brand_id": B}).json()["items"] if x["capability_id"] == CAP)["not_used_for"]  # noqa: E731
    assert line not in call(client, piece(admin_engine))[1] and waits()  # typed in by a person, never tested with a model name
    test = lambda who="ann": client.post(f"/sandbox/v1/prompts/versions/{out['execution_id']}/test", headers=h(who), json={"brand_id": WHO[who][1], "topic": "Loss limits"})  # noqa: E731
    assert test("view").status_code == 403 and test("sam").status_code == 404
    r = test()
    assert r.status_code == 200 and r.json()["test"]["passed"] and not r.json()["test"]["model_asked"], r.text
    assert {m["model_id"] for m in r.json()["test"]["models"]} == {"writer-2026-05-01"}
    assert line in call(client, piece(admin_engine))[1] and waits() == []
    model["now"] = "writer-2026-11-01"  # the route of the task was changed
    assert line not in call(client, piece(admin_engine))[1] and waits() == ["Script of a real piece"]
    reg = client.get(f"{PR}/registry", headers=h("ann"), params={"brand_id": B, "role_id": ROLE, "capability_id": CAP}).json()["releases"][0]
    assert reg["models"] == [{"task": "Script of a real piece", "model_now": "writer-2026-11-01", "tested_with": ["writer-2026-05-01"], "test_needed": True}]
    assert test().status_code == 200 and line in call(client, piece(admin_engine))[1]
    client.post(f"{PR}/releases/{out['execution_id']}/rollback", headers=h("ben"), json={"reason": "end of the test"})


def test_a_draft_tested_with_one_model_is_not_sent_after_the_model_changed(client, monkeypatch):
    model = {"now": "writer-2026-05-01"}
    monkeypatch.setattr(pm, "configured", lambda tenant, brand, task: model["now"])
    url = "/sandbox/v1/prompts/drafts"
    d = client.post(url, headers=h("ann"), json={"brand_id": B, "role_id": ROLE, "capability_id": CAP, "reason": "parts are hard to follow", "sections": {"task_guidance": [
        "Say first what the viewer learns.", "Use one sentence per step.", "Explain every technical word once.", "End with the one thing to remember."]}}).json()
    ok = client.post(f"{url}/{d['draft_id']}/test", headers=h("ann"), json={"brand_id": B, "topic": "Loss limits"})
    assert ok.status_code == 200 and ok.json()["test"]["passed"], ok.text
    model["now"] = "writer-2026-11-01"
    r = client.post(f"{url}/{d['draft_id']}/send", headers=h("ann"), json={"brand_id": B})
    assert (r.status_code, r.json()["error_code"]) == (409, "MODEL_CHANGED"), r.text
    client.post(f"{url}/{d['draft_id']}/test", headers=h("ann"), json={"brand_id": B, "topic": "Loss limits"})
    r = client.post(f"{url}/{d['draft_id']}/send", headers=h("ann"), json={"brand_id": B})
    assert r.status_code == 200 and r.json()["state"] == "sent", r.text
    with client.app.state.sandbox.db.scoped(T1, B) as c:
        assert pm.tested(c, r.json()["execution_id"]) == {TASK: ["writer-2026-11-01"]}
