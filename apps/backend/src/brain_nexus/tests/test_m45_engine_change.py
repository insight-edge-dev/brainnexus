"""Mission 45, CA44-V4C27: a cheaper engine that people judged as good becomes the setting of the brand only when a second person
approves it, only while everything stands as it was measured, and an administrator takes it back. No provider is called."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text

from brain_nexus.core import engine_change as EC
from brain_nexus.core.engine_results import ENOUGH
from brain_nexus.media import provider_pipeline as pp
from brain_nexus.tests import m45_content_support as CS
from brain_nexus.tests.m44_support import drop_file_leftovers, drop_m44_rows
from brain_nexus.tests.test_m43_provider_selection import drop_selections
from brain_nexus.tests.test_m45_guardian_db import H, _token, c, no, ok, people, two_clients  # noqa: F401

A, B = "m45ea", "m45eb"
people(A, B)
RUNS, ENGINES = "/sandbox/v1/monitoring/runs", "/sandbox/v1/work-registry/engines"
SELECT = "/sandbox/v1/platform/provider-selections"
OPEN = {"narration": "elevenlabs", "client_may": {"narration": ["elevenlabs", "openai"], "quality": ["economy", "premium"]}}


def ordered(admin_engine, tenant: str, provider: str, cost: int, approved: int, refused: int = 0, *, practice: bool = False,
            operation: str = "speech", model: str = "m1", seconds: int | None = None, person: bool = True) -> None:
    """Pieces whose voice (picture, clip) this engine made, with what people decided about each. Written as records, nothing goes out."""
    for n in range(approved + refused):
        p = CS.finished(admin_engine, f"{provider} {n}", brand=f"{tenant}-one", tenant=tenant, prop=None, real=False)
        with admin_engine.begin() as a:
            a.execute(text("SET LOCAL session_replication_role = replica"))
            a.execute(text("UPDATE approvals SET decision=:d, approver_id='m45e-reader', approver_human=:h WHERE approval_id=CAST(:a AS uuid)"),
                      {"d": "GO" if n < approved else "REJECTED", "a": p["approval"], "h": person})
            a.execute(text("INSERT INTO provider_requests (tenant_id, brand_id, provider_id, operation, model_id, idempotency_key, correlation_id, state,"
                           " charge_status, attempts, synthetic, cost_microcredits, output_units) VALUES (:t, :b, :p, :o, :i, :k, :c, 'SUCCEEDED', 'CONFIRMED', 1, :s, :m, :u)"),
                      {"t": tenant, "b": f"{tenant}-one", "p": provider, "k": f"m45e-{uuid.uuid4()}", "c": f"prod-{str(p['run'])[:8]}", "s": practice, "m": cost,
                       "o": operation, "i": model, "u": seconds})


@pytest.fixture(scope="module")
def world(c, db, admin_engine, tmp_path_factory):  # noqa: F811
    mp = pytest.MonkeyPatch()
    mp.setenv("BN_PROVIDER_PIPELINES", str(tmp_path_factory.mktemp("m45e") / "absent.json"))
    two_clients(c, A, B)
    ordered(admin_engine, A, "elevenlabs", 900, ENOUGH)
    yield {t: select(c, t, OPEN) for t in (A, B)}
    mp.undo()
    with admin_engine.begin() as a:
        a.execute(text("SET LOCAL session_replication_role = replica"))
        a.execute(text("DELETE FROM provider_requests WHERE idempotency_key LIKE 'm45e-%'"))
        a.execute(text("DELETE FROM approvals WHERE approver_id = 'm45e-reader'"))
        a.execute(text("DELETE FROM media_assets WHERE tenant_id IN (:a, :b)"), {"a": A, "b": B})
        drop_file_leftovers(a)
        a.execute(text("DELETE FROM brain_executions WHERE idempotency_key LIKE 'm45c-%' AND tenant_id IN (:a, :b)"), {"a": A, "b": B})
    drop_m44_rows(admin_engine)
    drop_selections(admin_engine)


def select(c, tenant, selection):  # noqa: F811
    return ok(c.post(SELECT, headers=H("one"), json={"name": f"Voice {tenant}", "selection": selection, "reason": "test choice", "tenant_id": tenant}), 201)


def page(c, tenant=A, who="author"):  # noqa: F811
    return ok(c.get(ENGINES, headers=H(f"{tenant}:{who}"), params={"brand_id": f"{tenant}-one"}))


def ask(c, tenant=A):  # noqa: F811
    return ok(c.post(RUNS, headers=H(f"{tenant}:author"), json={"from_records": True}), 202)


def decide(c, db, out, who="approver", decision="approve", tenant=A):  # noqa: F811
    with db.scoped(tenant) as conn:
        sha = conn.execute(text("SELECT asset_sha256 FROM approvals WHERE approval_id=:a"), {"a": uuid.UUID(out["approval_id"])}).scalar_one()
    return c.post(f"/sandbox/v1/approvals/{out['approval_id']}/decision", headers=H(f"{tenant}:{who}"), json={"decision": decision, "asset_hash": sha, "note": "looked at the figures"})


def voice(db, tenant=A):
    return pp.resolve_safe(f"{tenant}-one", tenant_id=tenant, db=db)[0].narration


def stored(c, db, out, tenant=A):  # noqa: F811
    """What a monitoring run kept about the comparison, read from its own record: the state of each and its sentence."""
    with db.scoped(tenant) as conn:
        res = conn.execute(text("SELECT result FROM brain_executions WHERE execution_id = CAST(:e AS uuid)"), {"e": out["execution_id"]}).scalar_one()
    kept = [r for s in res["steps"] for r in s["rows"] if "comparison_id" in r]
    shown = next(x for x in ok(c.get(RUNS, headers=H(f"{tenant}:author")))["items"] if x["execution_id"] == out["execution_id"])["steps"][2]["compared"]
    assert len(shown) == len(kept) and not any(n in " ".join(shown).lower() for n in ("openai", "elevenlabs", "heygen"))  # a client reads what a service does
    return {r["state"]: r["text"] for r in kept}


def orders(db, tenant=A):
    with db.scoped(tenant) as conn:
        return conn.execute(text("SELECT count(*) FROM provider_requests WHERE tenant_id=:t"), {"t": tenant}).scalar_one()


def test_too_little_or_worse_is_never_proposed_and_practice_never_counts(c, world, admin_engine, db):  # noqa: F811
    first = ask(c)
    assert page(c)["options"] == [] and first["engine_change"] is None and list(stored(c, db, first)) == ["nothing_to_compare"]
    ordered(admin_engine, A, "openai", 300, ENOUGH, practice=True)
    assert list(stored(c, db, ask(c))) == ["nothing_to_compare"]  # practice is no second engine
    assert page(c)["options"] == []
    ordered(admin_engine, A, "openai", 300, ENOUGH - 2)
    assert page(c)["options"] == []  # two decisions are missing
    few = ask(c)
    assert few["engine_change"] is None and f"about {ENOUGH - 2} and {ENOUGH} pieces" in stored(c, db, few)["not_enough_runs"]
    ordered(admin_engine, A, "openai", 300, 0, 2)
    x, = page(c)["options"]
    assert (x["state"], x["saving_pct"], x["approved_before_pct"], x["approved_after_pct"]) == ("fewer_approved", 67, 100, 80)
    worse = ask(c)
    assert worse["engine_change"] is None and voice(db) == "elevenlabs" and "approved 80 percent of 10 pieces, before 100 percent of 10" in stored(c, db, worse)["fewer_approved"]
    assert list(stored(c, db, few)) == ["not_enough_runs"]  # an older record says what was known on its day
    ordered(admin_engine, A, "elevenlabs", 900, 0, 5)  # the engine in force is not better any more
    assert page(c)["options"][0]["state"] == "ready" and page(c, B)["options"] == []


def test_the_change_needs_a_second_person_and_goes_back(c, world, db):  # noqa: F811
    before, out = orders(db), ask(c)
    assert out["status"] == "AWAITING_APPROVAL" and out["applied"] is False
    assert "from elevenlabs to openai" in out["engine_change"] and out["engine_change"] in out["payload"] and "nothing else is applied" in out["payload"]
    assert voice(db) == "elevenlabs"  # a proposal changes nothing
    assert decide(c, db, out, who="author").status_code == 403 and voice(db) == "elevenlabs"
    refused = ask(c)
    ok(decide(c, db, refused, decision="reject"))
    assert voice(db) == "elevenlabs" and page(c)["changes"][0]["applied"] is False
    ok(decide(c, db, out))
    assert voice(db) == "openai" and voice(db, B) == "elevenlabs"
    done = page(c)["changes"][0]
    assert done["applied"] and done["can_go_back"] and done["execution_id"] == out["execution_id"]
    listed = {x["execution_id"]: x["applied"] for x in ok(c.get(RUNS, headers=H(f"{A}:author")))["items"]}
    assert listed[out["execution_id"]] is True and listed[refused["execution_id"]] is False
    body = {"brand_id": f"{A}-one", "execution_id": out["execution_id"], "reason": "The voice sounds different."}
    no(c.post(f"{ENGINES}/back", headers=H(f"{A}:author"), json=body), 403, "CLIENT_ADMIN_REQUIRED")
    no(c.post(f"{ENGINES}/back", headers=H(f"{B}:admin"), json=body), 403, "SCOPE_DENIED")
    back = ok(c.post(f"{ENGINES}/back", headers=H(f"{A}:admin"), json=body))["changes"][0]
    assert voice(db) == "elevenlabs" and back["taken_back"]["by"] == f"{A}-admin" and back["can_go_back"] is False
    no(c.post(f"{ENGINES}/back", headers=H(f"{A}:admin"), json=body), 409, "NOTHING_TO_TAKE_BACK")
    assert orders(db) == before  # no provider was asked for anything


def test_an_approval_counts_only_for_what_was_measured(c, world, db, admin_engine):  # noqa: F811
    first, second, third = ask(c), ask(c), ask(c)
    rule = world[A]
    url = f"{SELECT}/{rule['rule_id']}"
    closed = {"narration": "elevenlabs", "client_may": {"quality": ["economy", "premium"]}}
    ok(c.patch(url, headers=H("one"), json={"expected_version": 1, "reason": "not for this client", "selection": closed}))
    assert page(c)["options"][0]["state"] == "not_open"
    ok(decide(c, db, first))
    assert voice(db) == "elevenlabs" and "no longer open" in page(c)["changes"][0]["why"]
    ok(c.patch(url, headers=H("one"), json={"expected_version": 2, "reason": "open again", "selection": OPEN}))
    ordered(admin_engine, A, "openai", 300, 0, 9)  # people did not like it
    ok(decide(c, db, second))
    assert voice(db) == "elevenlabs" and "figures no longer" in page(c)["changes"][0]["why"]
    ok(c.put("/sandbox/v1/provider-options", headers=H(f"{A}:admin"), params={"brand_id": f"{A}-one"},
             json={"choice": {"narration": "openai", "quality": "economy"}, "expected_version": page_version(c)}))
    ok(decide(c, db, third))
    assert "openai is in use" in page(c)["changes"][0]["why"] and pp.resolve_safe(f"{A}-one", tenant_id=A, db=db)[0].quality == "economy"


def test_a_change_that_people_judge_worse_proposes_to_go_back_and_a_person_does_it(c, world, db, admin_engine):  # noqa: F811
    ok(c.put("/sandbox/v1/provider-options", headers=H(f"{A}:admin"), params={"brand_id": f"{A}-one"},
             json={"choice": {"narration": "elevenlabs"}, "expected_version": page_version(c)}))
    ordered(admin_engine, A, "elevenlabs", 900, 0, 30)  # the engine in use got worse: the other one is as good again
    out = ask(c)
    assert "ready" in stored(c, db, out)
    ok(decide(c, db, out))
    assert voice(db) == "openai"
    now = page(c)["changes"][0]["since"]
    assert (now["state"], now["reviewed"]) == ("not_enough_runs", 0)  # what was made before the change does not judge it
    ordered(admin_engine, A, "openai", 300, 1, ENOUGH - 2)
    assert page(c)["changes"][0]["since"]["state"] == "not_enough_runs" and "worse_since_the_change" not in stored(c, db, ask(c))
    ordered(admin_engine, A, "openai", 300, 0, 1)
    now = page(c)["changes"][0]["since"]
    assert (now["state"], now["reviewed"], now["approved_pct"]) == ("fewer_approved", ENOUGH, 10) and now["approved_before_pct"] > 10
    advice, before = ask(c), orders(db)
    said = stored(c, db, advice)["worse_since_the_change"]
    assert f"10 percent of {ENOUGH} pieces" in said and "An administrator of the client decides" in advice["payload"] and advice["engine_change"] is None
    with db.scoped(A) as conn:
        steps = conn.execute(text("SELECT result->'steps' FROM brain_executions WHERE execution_id = CAST(:e AS uuid)"), {"e": advice["execution_id"]}).scalar_one()
    assert [r["decision"] for r in steps[2]["rows"] if "decision" in r] == ["REVERT_PROPOSED"]
    ok(decide(c, db, advice))
    assert voice(db) == "openai"  # to accept the record switches nothing
    ok(c.post(f"{ENGINES}/back", headers=H(f"{A}:admin"), json={"brand_id": f"{A}-one", "execution_id": out["execution_id"], "reason": "Fewer pieces were approved."}))
    assert voice(db) == "elevenlabs" and page(c)["changes"][0]["since"] is None and "worse_since_the_change" not in stored(c, db, ask(c))
    last = ask(c)  # over all its pieces the engine looks as good, but it failed here: it is not proposed a second time
    assert last["engine_change"] is None and "tried_and_worse" in stored(c, db, last) and page(c)["options"][0]["state"] == "tried_and_worse"
    assert orders(db) == before  # and no provider was asked


def page_version(c) -> int:  # noqa: F811
    return ok(c.get("/sandbox/v1/provider-options", headers=H(f"{A}:admin"), params={"brand_id": f"{A}-one"}))["version"]


def test_typed_figures_never_change_a_setting(c, world, db):  # noqa: F811
    typed = {"candidates": [{"candidate_id": "engine:narration:elevenlabs>openai", "baseline_units": 9.0, "candidate_units": 1.0,
                             "independent_regression": "PASS", "regression_run_by": "somebody", "proposed_by": "me"}]}
    out = ok(c.post(RUNS, headers=H(f"{B}:author"), json=typed), 202)
    assert out["engine_change"] is None
    ok(decide(c, db, out, tenant=B))
    assert voice(db, B) == "elevenlabs" and page(c, B)["changes"] == []


def test_a_name_that_is_no_setting_is_no_change():
    row = {"decision": "PROMOTION_PROPOSED", "estimated_saving_ratio": 0.5}
    say = lambda cid: EC.proposed({"from_records": True}, [{"capability_id": "V4C27", "rows": [{**row, "candidate_id": cid}]}])  # noqa: E731
    assert say("engine:budget:a>b") is None and say("cache-1") is None and say("engine:narration:a>") is None
    assert say("engine:narration:a>b")["saving_pct"] == 50
    assert say("engine:pictures:openai_image>elevenlabs_image")["text"].startswith("Approving this changes the engine of the pictures of this brand from OpenAI pictures to ElevenLabs pictures")
    assert "per second" in say("engine:broll:video_1>elevenlabs_clip")["text"]


# ---- pictures and moving scenes (V4C27) -----------------------------------------------------------------------------------
P1, P2 = "m45ep", "m45eq"
people(P1, P2)
_token(f"{P1}:machine", actor_id=f"{P1}-machine", roles=["sandbox_approver"], tenant_id=P1, brand_id=f"{P1}-one", human=False)
SHOW = {"broll": "video_1", "client_may": {"pictures": ["openai_image", "elevenlabs_image"], "broll": ["video_1", "elevenlabs_clip"]}}


@pytest.fixture(scope="module")
def shown(c, db, admin_engine, tmp_path_factory):  # noqa: F811
    mp = pytest.MonkeyPatch()
    mp.setenv("BN_PROVIDER_PIPELINES", str(tmp_path_factory.mktemp("m45p") / "absent.json"))
    two_clients(c, P1, P2)
    yield {t: select(c, t, SHOW) for t in (P1, P2)}
    mp.undo()
    with admin_engine.begin() as a:
        a.execute(text("SET LOCAL session_replication_role = replica"))
        a.execute(text("DELETE FROM provider_requests WHERE idempotency_key LIKE 'm45e-%'"))
        a.execute(text("DELETE FROM approvals WHERE approver_id = 'm45e-reader'"))
        a.execute(text("DELETE FROM media_assets WHERE tenant_id IN (:a, :b)"), {"a": P1, "b": P2})
        drop_file_leftovers(a)
        a.execute(text("DELETE FROM brain_executions WHERE idempotency_key LIKE 'm45c-%' AND tenant_id IN (:a, :b)"), {"a": P1, "b": P2})
    drop_m44_rows(admin_engine)
    drop_selections(admin_engine)


def setting(db, key, tenant=P1):
    return getattr(pp.resolve_safe(f"{tenant}-one", tenant_id=tenant, db=db)[0], key)


def rule_version(c, shown) -> int:  # noqa: F811
    return next(x["version"] for x in ok(c.get(SELECT, headers=H("one"), params={"tenant_id": P1}))["items"] if x["rule_id"] == shown[P1]["rule_id"])


def test_a_brand_changes_the_engine_of_its_pictures_and_takes_it_back(c, shown, admin_engine, db):  # noqa: F811
    ordered(admin_engine, P1, "openai", 75_000, ENOUGH, operation="image")
    ordered(admin_engine, P1, "elevenlabs", 30_000, ENOUGH - 1, operation="image")
    ordered(admin_engine, P1, "elevenlabs", 30_000, 1, operation="image", person=False)  # what no person decided is no judgement
    assert page(c, P1)["options"] == [] and ask(c, P1)["engine_change"] is None  # one decision is missing
    ordered(admin_engine, P1, "elevenlabs", 30_000, 1, operation="image")
    x, = page(c, P1)["options"]
    assert (x["setting"], x["from_value"], x["to_value"], x["state"], x["per"], x["saving_pct"]) == (
        "pictures", "openai_image", "elevenlabs_image", "ready", "order", 60)
    assert page(c, P2)["options"] == []  # another client sees and changes nothing
    before, out = orders(db, P1), ask(c, P1)
    assert "from OpenAI pictures to ElevenLabs pictures" in out["engine_change"] and setting(db, "pictures") == "openai_image"
    assert decide(c, db, out, who="author", tenant=P1).status_code == 403 and setting(db, "pictures") == "openai_image"
    alone = ask(c, P1)
    ok(decide(c, db, alone, who="machine", tenant=P1))  # an account without a person may accept a record, never change a setting
    assert setting(db, "pictures") == "openai_image" and "only a person" in page(c, P1)["changes"][0]["why"]
    ok(decide(c, db, out, tenant=P1))
    assert setting(db, "pictures") == "elevenlabs_image" and setting(db, "broll") == "video_1"
    assert setting(db, "pictures", P2) == "openai_image"
    done = page(c, P1)["changes"][0]
    assert done["applied"] and done["setting"] == "pictures" and "to ElevenLabs pictures" in done["why"]
    body = {"brand_id": f"{P1}-one", "execution_id": out["execution_id"], "reason": "The pictures look too much alike."}
    no(c.post(f"{ENGINES}/back", headers=H(f"{P1}:author"), json=body), 403, "CLIENT_ADMIN_REQUIRED")
    ok(c.post(f"{ENGINES}/back", headers=H(f"{P1}:admin"), json=body))
    assert setting(db, "pictures") == "openai_image" and orders(db, P1) == before  # and no provider was asked


def test_going_back_brings_the_old_engine_also_when_the_usual_one_changed_since(c, shown, admin_engine, db):  # noqa: F811
    url = f"{SELECT}/{shown[P1]['rule_id']}"

    def usual(**kw) -> None:
        ok(c.patch(url, headers=H("one"), json={"expected_version": rule_version(c, shown), "reason": "another usual engine", "selection": {**SHOW, **kw}}))

    out = ask(c, P1)
    ok(decide(c, db, out, tenant=P1))
    body = {"brand_id": f"{P1}-one", "execution_id": out["execution_id"], "reason": "The pictures look too much alike."}
    assert setting(db, "pictures") == "elevenlabs_image"
    usual(pictures="elevenlabs_image", client_may={**SHOW["client_may"], "pictures": ["elevenlabs_image"]})
    no(c.post(f"{ENGINES}/back", headers=H(f"{P1}:admin"), json=body), 409, "OLD_ENGINE_NOT_OPEN")
    assert page(c, P1)["changes"][0]["taken_back"] is None  # what did not happen is not recorded
    usual(pictures="elevenlabs_image")
    ok(c.post(f"{ENGINES}/back", headers=H(f"{P1}:admin"), json=body))
    assert setting(db, "pictures") == "openai_image" and page(c, P1)["changes"][0]["taken_back"]["reason"] == body["reason"]
    usual()
    ok(c.put("/sandbox/v1/provider-options", headers=H(f"{P1}:admin"), params={"brand_id": f"{P1}-one"}, json={
        "choice": {}, "expected_version": ok(c.get("/sandbox/v1/provider-options", headers=H(f"{P1}:admin"), params={"brand_id": f"{P1}-one"}))["version"]}))


def test_a_later_change_of_something_else_does_not_hide_a_worse_engine(monkeypatch):
    from types import SimpleNamespace

    def one(setting, frm, to, eid):
        return {"setting": setting, "from_value": frm, "to_value": to, "execution_id": eid, "applied": True, "taken_back": None, "at": None}

    sel = SimpleNamespace(narration="openai", pictures="elevenlabs_image", broll="video_1", quality="premium")
    monkeypatch.setattr(EC, "_selection", lambda *_a: (sel, {}))
    monkeypatch.setattr(EC, "options", lambda *_a: [])
    monkeypatch.setattr(EC, "_since", lambda _c, _t, _b, _s, x: {"state": "fewer_approved" if x["setting"] == "narration" else "as_good",
                                                               "approved_pct": 10, "reviewed": 10, "approved_before_pct": 90, "reviewed_before": 10})
    monkeypatch.setattr(EC, "history", lambda *_a: [one("pictures", "openai_image", "elevenlabs_image", "3"), one("narration", "elevenlabs", "openai", "2"),
                                                    one("narration", "heygen", "elevenlabs", "1")])
    assert [x["can_go_back"] for x in EC.view(None, "t", "b")["changes"]] == [True, True, False]
    assert EC._back_advice(None, "t", "b")["comparison_id"] == "engine-back:narration:openai>elevenlabs"


def test_scenes_are_compared_by_the_second_and_a_presenter_is_no_scene(c, shown, admin_engine, db):  # noqa: F811
    film = {"operation": "video"}
    # 5 seconds for 100000 are dearer than 10 seconds for 120000, although the order is cheaper
    ordered(admin_engine, P1, "heygen", 100_000, ENOUGH, model="heygen-video-1", seconds=5, **film)
    ordered(admin_engine, P1, "heygen", 5_000, ENOUGH, model="heygen-avatar-6", seconds=50, **film)  # the presenter
    ordered(admin_engine, P1, "elevenlabs", 120_000, ENOUGH, model="bytedance-seedance-v2.5", seconds=10, **film)
    for who, charged in (("admin", (20_000, 12_000)), ("author", (None, None))):  # an editor reads how much less it is, and no amount of a supplier
        x = next(x for x in page(c, P1, who)["options"] if x["setting"] == "broll")
        assert (x["from_value"], x["to_value"], x["per"], x["charged_before_microcredits"], x["charged_after_microcredits"], x["saving_pct"],
                x["reviewed_before"]) == ("video_1", "elevenlabs_clip", "second", *charged, 40, ENOUGH)
    with db.scoped(P1, f"{P1}-one") as conn:
        (cid,) = [x["id"] for x in EC.options(conn, P1, f"{P1}-one") if x["setting"] == "broll"]
    assert cid == "engine:broll:video_1>elevenlabs_clip"
    # the larger saving (pictures) goes first; one change at a time. With the pictures closed the scenes are next
    only = {**SHOW, "client_may": {"broll": ["video_1", "elevenlabs_clip"]}}
    ok(c.patch(f"{SELECT}/{shown[P1]['rule_id']}", headers=H("one"), json={"expected_version": rule_version(c, shown), "reason": "scenes only", "selection": only}))
    out = ask(c, P1)
    assert "from HeyGen scenes to ElevenLabs scenes" in out["engine_change"] and "per second" in out["engine_change"]
    ok(decide(c, db, out, tenant=P1))
    assert setting(db, "broll") == "elevenlabs_clip"
    ok(c.post(f"{ENGINES}/back", headers=H(f"{P1}:admin"), json={"brand_id": f"{P1}-one", "execution_id": out["execution_id"], "reason": "Back to the usual scenes."}))
    assert setting(db, "broll") == "video_1"


def test_automatic_scenes_are_heygens_and_a_clip_of_unknown_length_is_not_compared():
    from types import SimpleNamespace

    sel = lambda **kw: SimpleNamespace(**{"broll": "auto", "quality": "premium", **kw})  # noqa: E731
    assert EC._engine_now(sel(), "broll") == "video_1" and EC._engine_now(sel(quality="economy"), "broll") == "picture"
    assert EC._engine_now(sel(broll="elevenlabs_clip"), "broll") == "elevenlabs_clip"
    row = {"approved": 10, "rejected": 0, "sent_back": 0, "charged_orders": 10, "charged_microcredits": 1000, "charged_seconds": 50}
    cheap = {**row, "charged_microcredits": 500}
    assert EC._judge("broll", row, cheap, "elevenlabs_clip", "auto", True)["id"] == "engine:broll:auto>elevenlabs_clip"
    assert EC._judge("broll", row, {**cheap, "charged_seconds": None}, "elevenlabs_clip", "auto", True) is None
