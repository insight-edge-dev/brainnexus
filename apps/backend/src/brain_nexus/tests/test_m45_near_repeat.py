"""An update that says nearly the same as an earlier one on its channel waits for a person (Mission 45, G46-14; PROPOSED threshold).

Everything runs on the throwaway database against the stand-ins; nothing is posted.
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text

from brain_nexus.publishing import near_repeat as N
from brain_nexus.publishing import day_limit, platform_rules
from brain_nexus.publishing.engine.service import EngineError
from brain_nexus.tests import test_m39_wa_api as WA
from brain_nexus.tests import test_m44_manual_release as R
from brain_nexus.tests import test_m45_format_settings as F
from brain_nexus.tests.conftest import T1, T2
from brain_nexus.core.contracts import Scope
from brain_nexus.tests.test_m39_wa_api import env as wa_env  # noqa: F401 (fixture)
from brain_nexus.tests.test_m44_manual_release import clean, env, http, who  # noqa: F401 (fixtures)

FIRST = "Three ways to begin saving this month: choose one day, choose a small amount, and leave it alone until the year is over."
AGAIN = "Three ways to start saving this month: choose one day, choose a small amount and leave it alone until the year is over!"
OTHER = "Our reading room opens on Friday at ten. Bring a friend, a pencil and the questions you never dared to ask."


@pytest.mark.parametrize(("a", "b", "held"), [
    (FIRST, AGAIN, True), (FIRST, OTHER, False), (FIRST, FIRST + " https://pages.example/x?utm_source=whatsapp", True), (FIRST.upper(), AGAIN, True),
    (FIRST, "Good morning everybody. " * 12 + FIRST, True),  # the whole earlier post stands inside a longer one
    (FIRST, "A small amount of time is over, this day of the year. " + OTHER, False),  # the same common words, in no order
    ("Gold closed at 61,240 today, silver at 72,100.", "Gold closed at 59,880 today, silver at 70,450.", False),  # the numbers of another day
    ("बचत शुरू करने के तीन तरीके: एक दिन चुनें, छोटी राशि चुनें और साल भर न छुएं।", "बचत शुरू करने के तीन तरीके: एक दिन चुनें, एक छोटी राशि चुनें और साल भर न छुएं", True),
    ("बचत शुरू करने के तीन तरीके: एक दिन चुनें।", "शुक्रवार को दस बजे हमारा वाचनालय खुलता है, सब आइए।", False),
    ("Hello all", "Hello all", True), ("Hello all", "Hello you", False), ("🎉🎉", "🎉🎉", False), ("", FIRST, False)])
def test_what_says_nearly_the_same(a, b, held):
    assert (N.share(N.words(a), N.words(b)) >= N.ENOUGH) is held and N.share(N.words(a), N.words(b)) == N.share(N.words(b), N.words(a))


def out(env, item):  # noqa: F811
    """This piece goes out by hand, with all its people."""
    g = (item[0], R.upto(env, item[0], "GO"), R.shown(env["rel"], item[0]), item[1])
    assert F.place(env, g)["state"] == "PLACED"
    F.posted(env, g)


def item(env, admin_engine, acc, words, **kw):  # noqa: F811
    return R.item(env, admin_engine, account=acc, words=words, **kw)


def alike(env, job, name="publisher"):  # noqa: F811
    return env["rel"].status(who(name), job)["alike"]


def yes(env, job, name="reviewer", *, like=None, p=None, reason="it was asked for again"):  # noqa: F811
    seen = alike(env, job)
    return N.confirm(env["s"].engine, p or who(name), job, like=[x["job_id"] for x in seen["posts"]] if like is None else like, reason=reason)


def test_it_waits_for_a_person_who_saw_both(env, admin_engine):  # noqa: F811
    acc = F.account(admin_engine)
    first = item(env, admin_engine, acc, FIRST)
    assert alike(env, first[0]) is None
    out(env, first)
    second = item(env, admin_engine, acc, AGAIN)
    seen = alike(env, second[0])
    assert seen["confirmed"] is None and seen["text"] == AGAIN and [(x["job_id"], x["text"], x["sure"]) for x in seen["posts"]] == [(first[0], FIRST, True)]
    assert seen["posts"][0]["went_out_at"].endswith("Z") and N.ENOUGH <= seen["posts"][0]["share"] <= 1
    before = R.releases(admin_engine)
    e = R.refused(R.request, N.NEAR, env, second[0])
    assert e.status == 409 and str(e) == N.SENTENCE[N.NEAR] and R.releases(admin_engine) == before
    got = yes(env, second[0])
    assert got["confirmed"]["by"] == "m44rel-reviewer" and got["confirmed"]["reason"] == "it was asked for again"
    assert yes(env, second[0], "second")["confirmed"] == got["confirmed"]  # said once is enough
    out(env, second)


def test_only_the_same_channel_and_only_what_may_have_gone_out(env, admin_engine):  # noqa: F811
    acc = F.account(admin_engine)
    out(env, item(env, admin_engine, F.account(admin_engine), FIRST))
    waiting = item(env, admin_engine, acc, FIRST)
    second = item(env, admin_engine, acc, AGAIN)
    assert alike(env, second[0]) is None  # the other one stands on another channel, or only waits
    rid = R.upto(env, waiting[0], "PLACED")  # a person holds its work order: it may be out already
    assert [x["sure"] for x in alike(env, second[0])["posts"]] == [False]
    env["rel"].not_placed(who("publisher"), rid, reason="not posted")
    assert alike(env, second[0]) is None
    out(env, second)
    assert alike(env, item(env, admin_engine, acc, OTHER)[0]) is None


def test_a_similar_post_since_then_asks_again(env, admin_engine):  # noqa: F811
    acc = F.account(admin_engine)
    first, third = item(env, admin_engine, acc, FIRST), item(env, admin_engine, acc, AGAIN + " Yes")
    out(env, first)
    yes(env, third[0])
    second = item(env, admin_engine, acc, AGAIN)
    yes(env, second[0])
    out(env, second)
    assert alike(env, third[0])["confirmed"] is None  # nobody has seen the second one beside it
    R.refused(R.request, N.NEAR, env, third[0])
    R.refused(yes, "LOOK_AGAIN", env, third[0], like=[first[0]])
    yes(env, third[0])
    out(env, third)


def test_who_may_say_it_and_when(env, admin_engine):  # noqa: F811
    acc = F.account(admin_engine)
    second = item(env, admin_engine, acc, AGAIN)
    R.refused(N.confirm, "NOTHING_ALIKE", env["s"].engine, who("reviewer"), second[0], like=["x"], reason="why")
    out(env, item(env, admin_engine, acc, FIRST))
    R.refused(yes, "SAME_PERSON", env, second[0], "publisher")  # planned it
    for p in (who("go"), who("reviewer", human=False), who("reviewer", user_id=None), who("reviewer", "client_viewer")):
        with pytest.raises(EngineError) as e:
            yes(env, second[0], p=p)
        assert e.value.status == 403
    for p in (who("reviewer", scope=Scope(tenant_id=T2, brand_id=None, property_id=None)), who("reviewer", scope=Scope(tenant_id=T1, brand_id="another", property_id=None))):
        R.refused(yes, "NOT_FOUND", env, second[0], p=p)
    yes(env, second[0])
    out(env, second)
    R.refused(N.confirm, "JOB_NOT_WAITING", env["s"].engine, who("reviewer"), second[0], like=["x"], reason="why")


def test_the_gate_asks_for_itself(env, admin_engine, monkeypatch):  # noqa: F811
    acc = F.account(admin_engine)
    second = item(env, admin_engine, acc, AGAIN)
    rid, seen = R.upto(env, second[0], "GO"), R.shown(env["rel"], second[0])
    earlier = item(env, admin_engine, acc, FIRST)
    with admin_engine.begin() as c:  # it went out in the meantime
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("UPDATE publication_jobs SET state='RECONCILE_REQUIRED', synthetic=false WHERE job_id=CAST(:j AS uuid)"), {"j": earlier[0]})
    ask = lambda: env["rel"].place(who("publisher"), rid, **seen, reason="posting now")  # noqa: E731
    R.refused(ask, N.NEAR)
    real, asked = N.refusal, []

    def not_first(*a, **kw):
        asked.append(1)
        return None if len(asked) == 1 else real(*a, **kw)  # the release did not see it: the gate still does

    monkeypatch.setattr(N, "refusal", not_first)
    assert str(R.refused(ask, N.NEAR)) == N.SENTENCE[N.NEAR] and len(asked) == 2
    yes(env, second[0])
    assert ask()["state"] == "PLACED"


def test_nothing_similar_goes_out_by_itself(wa_env, admin_engine, monkeypatch):  # noqa: F811
    c, services, acc = wa_env["client"], wa_env["services"], WA._wa_account(admin_engine, f"m45near-{uuid.uuid4().hex[:8]}")
    monkeypatch.setattr(day_limit, "unknown", lambda *a: None)  # both have their own tests
    monkeypatch.setattr(platform_rules, "automatic_refusal", lambda *a: None)

    def job(words):
        r = WA._submit(c, acc, sha=wa_env["assets"].add(uuid.uuid4().bytes), content=WA._content(words))
        return r.json()["job_id"]

    def send(j):
        got = WA._exec(c, j).json()
        return got["state"], got["last_code"], got["attempts"]

    first, second, third = (job(w) for w in (FIRST, AGAIN, AGAIN + " Yes"))
    assert send(first)[:2] == send(second)[:2] == ("RECONCILE_REQUIRED", "MANUAL_WORK_ORDER_ISSUED")  # a rehearsal by hand publishes nothing and is not asked
    with admin_engine.begin() as x:
        x.execute(text("INSERT INTO property_routes (tenant_id, brand_id, property_id, platform, account_id, format, action, mode, evidence_state, evidence_ref, evidence_by,"
                       " evidence_at, created_by, updated_by) VALUES (:t, :b, :p, 'whatsapp', :a, 'channel_update', 'publish', 'automatic', 'verified', 'test', 'other', now(),"
                       " 'm45-near', 'm45-near')"), {"t": T1, "b": WA.B, "p": WA.P_STD, "a": acc})
    try:
        assert send(third) == ("HELD", N.NEAR, 0)
        person = who("reviewer", scope=Scope(tenant_id=T1, brand_id=WA.B, property_id=None))
        seen = services.release.status(person, third)["alike"]
        assert {x["job_id"] for x in seen["posts"]} == {first, second} and not any(x["sure"] for x in seen["posts"])
        N.confirm(services.engine, person, third, like=[x["job_id"] for x in seen["posts"]], reason="the third part of a row")
        assert send(third)[:2] == ("RECONCILE_REQUIRED", "MANUAL_WORK_ORDER_ISSUED")
    finally:
        with admin_engine.begin() as x:
            x.execute(text("SET LOCAL session_replication_role = replica"))
            x.execute(text("DELETE FROM property_routes WHERE created_by='m45-near'"))


def test_over_http_the_page_sees_both_and_only_a_signed_in_person_says_yes(env, http, admin_engine):  # noqa: F811
    acc = F.account(admin_engine)
    out(env, item(env, admin_engine, acc, FIRST))
    job, _ = item(env, admin_engine, acc, AGAIN)
    seen = http.get(f"{WA.W}/jobs/{job}/release", headers=WA.H_PUB).json()["alike"]
    assert seen["posts"][0]["text"] == FIRST and seen["confirmed"] is None
    url, body = f"{WA.W}/jobs/{job}/alike", {"like": [seen["posts"][0]["job_id"]], "reason": "asked for again"}
    r = http.post(url, headers=WA.H_PUB, json=body)  # this token is no signed-in person
    assert (r.status_code, r.json()["error_code"]) == (403, "SIGNED_IN_PERSON_REQUIRED")
    assert http.post(url, headers=WA.H_CL, json=body).status_code == 403 and http.post(url, json=body).status_code == 401
    assert http.post(url, headers=WA.H_PUB, json={**body, "like": []}).status_code == 422
    assert alike(env, job)["confirmed"] is None
