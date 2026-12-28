"""How a channel develops (Mission 45, C101, C103, G46-02, G46-15), over the API and the throwaway database: figures a person entered and another one
approved, invitations to a channel, and the limits without which nothing goes out by itself. Everything runs against the stand-ins; nothing is posted."""

from __future__ import annotations

import uuid
from datetime import date, timedelta

import pytest
from sqlalchemy import text

from brain_nexus.publishing import channel_growth, day_limit
from brain_nexus.publishing import destinations as D
from brain_nexus.publishing.day_limit import AUDIENCE, NO_LIMIT
from brain_nexus.publishing.platform_rules import UNKNOWN
from brain_nexus.publishing.registries.store import RegistryStore
from brain_nexus.tests import test_m44_manual_release as R
from brain_nexus.tests import test_m44_youtube_from_approved as Y
from brain_nexus.tests import test_m45_format_settings as F
from brain_nexus.tests import test_m45_posting_times as G
from brain_nexus.tests.conftest import T1
from brain_nexus.tests.m44_support import forget_rules, record_rules
from brain_nexus.tests.test_analytics_api import obs
from brain_nexus.tests.test_m44_manual_release import clean, who  # noqa: F401 (fixtures)
from brain_nexus.tests.test_m44_manual_release import env as release_env  # noqa: F401 (fixture)
from brain_nexus.tests.test_m44_youtube_from_approved import env, quick  # noqa: F401 (fixtures)
from brain_nexus.tests.test_m45_conversions import B, B2, H, entry, http, piece, waits_for_another  # noqa: F401 (fixture http)
from brain_nexus.tests.test_m45_next_steps import made, said, wrong

WA_PAGE = "https://whatsapp.com/channel/0029FixtureChannel"


@pytest.fixture(autouse=True)
def nothing_left(admin_engine):
    yield  # only what these tests wrote
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("DELETE FROM property_routes WHERE created_by='m45-auto'"))
        c.execute(text("DELETE FROM channel_format_settings"))
        c.execute(text("DELETE FROM channel_schedule_config WHERE updated_by='m45-gap'"))
        c.execute(text("DELETE FROM brain_executions WHERE actor_id = 'm45-steps'"))


def growth(http, name="ed"):  # noqa: F811
    r = http.get("/sandbox/v1/channel-growth", headers=H(name))
    assert r.status_code == 200, r.text
    return r.json()


def look(**kw):
    today = date.today()
    return {"what_was_seen": "unfollows and answers of the last two weeks", "seen_on": today.isoformat(), "until": (today + timedelta(days=14)).isoformat(), **kw}


def two_accounts(admin_engine):
    """An account of the own brand and one of another brand."""
    jobs = [piece(admin_engine, real=True, brand=b) for b in (B, B2)]
    with admin_engine.connect() as c:
        return [c.execute(text("SELECT account_id FROM publication_jobs WHERE job_id=:j"), {"j": j}).scalar_one() for j in jobs]


# ---- figures over time -----------------------------------------------------------------------------------------------------------
def fact(value, end, *, metric="followers", start="2026-12-01T00:00:00.000Z", synthetic=False, days=7.0, run="r"):
    return {"channel_id": "ch", "platform": "whatsapp", "metric": metric, "measure_class": "native", "unit": "count", "synthetic": synthetic,
            "window_days": days, "window_start_at": start, "window_end_at": end, "value": value, "run_id": run,
            "missing_reason": None if value is not None else "not shown for this channel"}


def test_a_figure_keeps_its_periods_and_an_unknown_one_is_never_zero():
    one, two, three = (f"2026-12-{d:02d}T00:00:00.000Z" for d in (8, 15, 22))
    s, = channel_growth.series([fact(140, two, run="new"), fact(999, two, run="old"), fact(120, one)])
    assert [(x["value"], x["run_id"]) for x in s["points"]] == [(120, "r"), (140, "new")] and s["change"] == 20  # the newest report speaks
    s, = channel_growth.series([fact(None, three), fact(140, two)])
    assert s["points"][-1]["value"] is None and s["points"][-1]["reason"] and s["change"] is None
    both = channel_growth.series([fact(140, two), fact(9000, two, synthetic=True)])
    assert [(x["practice"], x["points"][0]["value"]) for x in both] == [(False, 140), (True, 9000)]
    views = channel_growth.series([fact(10, two, metric="views"), fact(12, one, metric="views"), fact(40, two, metric="views", days=28.0)])
    assert [(x["days"], len(x["points"]), x["change"]) for x in views] == [(7, 2, None), (28, 1, None)]  # a week is not compared with a month


def test_a_region_is_a_line_of_its_own():
    one, two = "2026-12-08T00:00:00.000Z", "2026-12-15T00:00:00.000Z"
    got = {s["region"]: s for s in channel_growth.series([
        fact(500, two), fact(450, one), {**fact(200, two), "region": "IN"}, {**fact(180, one), "region": "IN"}, {**fact(None, two), "region": "AE"}])}
    assert set(got) == {None, "IN", "AE"} and (got[None]["change"], got["IN"]["change"], got["AE"]["change"]) == (50, 20, None)
    assert got[None]["points"][-1]["value"] == 500 and got["AE"]["points"][-1]["reason"]  # not 500 minus 200


def test_a_figure_of_a_region_needs_the_same_approval_and_leaves_the_rest_unknown(http):  # noqa: F811
    ch, week = f"{B}-whatsapp-2", {"window_start_at": "2026-12-01T00:00:00.000Z", "window_end_at": "2026-12-08T00:00:00.000Z"}

    def ask(**kw):
        return http.post("/sandbox/v1/analytics/metrics", headers=H("ed"), json={
            **week, "observations": [obs(f"r-{uuid.uuid4().hex[:8]}", v, channel_id=ch, metric="followers", **{**kw, "region": r}) for r, v in (("IN", 200), ("IN-MH", 90), ("AE", None))]})

    for bad in ("India", "in", "IN-", "", "91"):
        r = http.post("/sandbox/v1/analytics/metrics", headers=H("ed"), json={**week, "observations": [obs(f"r-{uuid.uuid4().hex[:8]}", 1, channel_id=ch, region=bad)]})
        assert r.status_code == 422, (bad, r.text)
    r = ask()
    assert r.status_code == 202, r.text
    assert not r.json()["report"]["conflicts"]  # three regions are no contradiction
    of = lambda: next(x for x in growth(http)["channels"] if x["channel_id"] == ch)  # noqa: E731
    assert of()["series"] == []
    waiting = next(a for a in http.get("/sandbox/v1/approvals", headers=H("ap")).json()["items"] if a["approval_id"] == r.json()["approval_id"])
    ok = http.post(f"/sandbox/v1/approvals/{waiting['approval_id']}/decision", headers=H("ap"), json={"decision": "approve", "asset_hash": waiting["asset_hash"], "note": "checked"})
    assert ok.status_code == 200, ok.text
    assert {s["region"]: s["points"][0]["value"] for s in of()["series"]} == {"IN": 200, "IN-MH": 90, "AE": None}
    assert "followers" in of()["unknown"]  # how many the whole channel has is still not known
    assert not any(x["series"] for x in growth(http, "ed2")["channels"])


def test_only_approved_figures_of_the_own_brand_are_shown(http):  # noqa: F811
    ch = f"{B}-whatsapp-3"
    r = http.post("/sandbox/v1/analytics/metrics", headers=H("ed"), json={
        "window_start_at": "2026-12-01T00:00:00.000Z", "window_end_at": "2026-12-08T00:00:00.000Z",
        "observations": [obs(f"g-{uuid.uuid4().hex[:8]}", v, channel_id=ch, metric=m) for m, v in (("followers", 311), ("unfollows", 7), ("forwards", None))]})
    assert r.status_code == 202, r.text

    def of(name="ed"):
        return next((x for x in growth(http, name)["channels"] if x["channel_id"] == ch), None)

    assert of()["series"] == [] and "followers" in of()["unknown"]  # entered, but nobody approved it
    waiting = next(a for a in http.get("/sandbox/v1/approvals", headers=H("ap")).json()["items"] if a["approval_id"] == r.json()["approval_id"])
    ok = http.post(f"/sandbox/v1/approvals/{waiting['approval_id']}/decision", headers=H("ap"),
                   json={"decision": "approve", "asset_hash": waiting["asset_hash"], "note": "checked"})
    assert ok.status_code == 200, ok.text
    assert {s["metric"]: s["points"][0]["value"] for s in of()["series"]} == {"followers": 311, "unfollows": 7, "forwards": None}
    assert not {"followers", "unfollows"} & set(of()["unknown"]) and {"forwards", "reach", "poll_votes"} <= set(of()["unknown"])
    assert of("ed2") is None and not any(x["series"] for x in growth(http, "ed2")["channels"])
    assert http.get(f"/sandbox/v1/channel-growth?brand_id={B2}", headers=H("ed")).status_code == 403


# ---- an invitation to a channel ----------------------------------------------------------------------------------------------------
def test_an_invitation_is_voluntary_and_leads_to_the_page_of_an_own_channel(http, admin_engine):  # noqa: F811
    p, (acc, far) = made(admin_engine, fmt="shorts"), two_accounts(admin_engine)

    def ask(**kw):
        return said(**{"purpose": "follow", "step": "read a short tip every morning", "words": "Follow our channel for a daily tip",
                       "where": "description", "destination": WA_PAGE, "account_id": acc, **kw})

    for bad in ({"destination": None}, {"account_id": None}, {"words": "You must join to see the answer"}, {"step": "Join to unlock the full lesson"},
                {"need": "Only for members of the channel"}, {"purpose": "resource"}):
        wrong(http, "next_step", p, ask(**bad), "VALIDATION_FAILED")
    wrong(http, "next_step", p, ask(account_id=far), "ACCOUNT_NOT_FOUND")
    wrong(http, "next_step", p, ask(destination="https://shop.example/channel/x"), "NOT_A_CHANNEL_PAGE")
    wrong(http, "next_step", p, ask(destination="https://whatsapp.com/channel/"), "NOT_A_CHANNEL_PAGE")
    wrong(http, "next_step", p, ask(), D.NOT_REGISTERED)
    entry(http, "destination", WA_PAGE, {"regulated": False, "purpose": "our WhatsApp channel"})
    entry(http, "next_step", p, ask())
    got = next(x for x in growth(http)["invitations"] if x["content_id"] == p)
    assert (got["account_id"], got["destination"], got["status"], got["figures"]) == (acc, WA_PAGE, "ACTIVE", None)  # nothing measured is not zero


# ---- is the audience tired ------------------------------------------------------------------------------------------------------------
def test_every_refusal_of_a_look_at_the_audience(http, admin_engine):  # noqa: F811
    (acc, far), today = two_accounts(admin_engine), date.today()
    for bad in ({"what_was_seen": "fine"}, {"until": None}, {"until": today.isoformat()}, {"until": (today + timedelta(days=40)).isoformat()},
                {"seen_on": (today - timedelta(days=60)).isoformat()}, {"seen_on": (today + timedelta(days=5)).isoformat()}, {"tired": False}):
        wrong(http, "audience", acc, look(**bad), "VALIDATION_FAILED")
    wrong(http, "audience", far, look(), "ACCOUNT_NOT_FOUND")

    def mine():
        return next(x for x in growth(http)["accounts"] if x["account_id"] == acc)

    asked = entry(http, "audience", acc, look(), approve=False)
    waits_for_another(http, "channel-growth", asked["entry_id"])
    assert mine()["last_day"] is None and mine()["audience"]["status"] == "PENDING_REVIEW"  # one person alone is not enough
    entry(http, "audience", acc, look())
    assert mine()["last_day"] == look()["until"]
    entry(http, "audience", acc, action="REVOKE")
    assert mine()["last_day"] is None and mine()["audience"] is None and mine()["withdrawn"]["by"] == "actor-m45c-ed"


def automatic(admin_engine, acc):
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO property_routes (tenant_id, brand_id, property_id, platform, account_id, format, action, mode, evidence_state, evidence_ref,"
                       " evidence_by, evidence_at, created_by, updated_by) VALUES (:t, :b, :p, 'youtube', :a, 'short_video', 'publish', 'automatic', 'verified', 'test',"
                       " 'other', now(), 'm45-auto', 'm45-auto')"), {"t": T1, "b": R.B, "p": R.PROP, "a": acc})


def test_nothing_goes_out_by_itself_while_a_limit_or_the_audience_is_unknown(env, admin_engine, db):  # noqa: F811
    acc, engine = Y.channel(env, admin_engine, connect=True), env["s"].engine
    automatic(admin_engine, acc)
    job = Y.rehearsal(env, admin_engine, acc)[0]["job_id"]
    sent = env["mock"].inserted

    def held(code):
        out = engine.execute(who("publisher"), job)
        assert (out["state"], out["last_code"], out["attempts"]) == ("HELD", code, 0) and env["mock"].inserted == sent, out

    held(NO_LIMIT)
    F.limit(env, acc, 5, "short_video")
    held(NO_LIMIT)  # the gap and the quiet hours are still unknown
    G.times(admin_engine, acc, 0, platform="youtube")
    held(AUDIENCE)
    store, checker = RegistryStore(db), who("approver", "sandbox_approver")
    e = store.record(who("publisher"), R.B, "audience", acc, look())
    held(AUDIENCE)
    store.review(checker, R.B, e["entry_id"], "APPROVED")
    store.revoke(who("publisher"), R.B, "audience", acc, "many people left after the last posts")
    held(AUDIENCE)  # taking it back needs no second person
    store.review(checker, R.B, store.record(who("publisher"), R.B, "audience", acc, look())["entry_id"], "APPROVED")
    newer = record_rules(admin_engine, T1, R.B, "youtube", topics=("tools",), decision=None)
    held(UNKNOWN)  # Mission 46: somebody read the official rules again, and nobody has checked that look yet
    forget_rules(admin_engine, newer)
    assert engine.execute(who("publisher"), job)["state"] == "PUBLISHED" and env["mock"].inserted == sent + 1


def test_the_gate_itself_holds_and_an_old_look_runs_out(env, admin_engine, db, monkeypatch):  # noqa: F811
    acc, engine = Y.channel(env, admin_engine, connect=True), env["s"].engine
    automatic(admin_engine, acc)
    job = Y.rehearsal(env, admin_engine, acc)[0]["job_id"]
    real, asked, sent = day_limit.unknown, [], env["mock"].inserted

    def first_not(conn, req):
        asked.append(1)
        return None if len(asked) == 1 else real(conn, req)  # the engine did not see it: the gate still does

    monkeypatch.setattr(day_limit, "unknown", first_not)
    out = engine.execute(who("publisher"), job)
    assert (out["state"], out["last_code"]) == ("HELD", NO_LIMIT) and env["mock"].inserted == sent and len(asked) == 2
    store = RegistryStore(db)
    e = store.record(who("publisher"), R.B, "audience", acc, look())
    store.review(who("approver", "sandbox_approver"), R.B, e["entry_id"], "APPROVED")
    with db.scoped(T1, R.B) as conn:
        assert day_limit.missing(conn, T1, R.B, acc, "youtube", "short_video") == ["TIMES", "DAY"]
        assert day_limit.audience_until(conn, T1, "another-brand", acc) is None
    with admin_engine.begin() as c:  # its last day was yesterday
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("UPDATE registry_entries SET value = value || jsonb_build_object('until', (current_date - 1)::text) WHERE entry_id=:e"), {"e": e["entry_id"]})
    with db.scoped(T1, R.B) as conn:
        assert day_limit.audience_until(conn, T1, R.B, acc) is None


def test_a_way_out_that_is_not_automatic_is_not_asked(env, admin_engine):  # noqa: F811
    acc = Y.channel(env, admin_engine, connect=True)
    assert env["s"].engine.execute(who("publisher"), Y.rehearsal(env, admin_engine, acc)[0]["job_id"])["state"] == "PUBLISHED"
