"""The official rules of each platform (Mission 46, G46-01): a look has a day, a digest and a conclusion in our own words, two people stand
behind it, and nothing goes out for real while it is missing, too old or changed. Nothing is posted; no page is fetched."""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from urllib.parse import urlsplit

import pytest
from sqlalchemy import text

from brain_nexus.publishing import platform_rules as P
from brain_nexus.publishing.platforms.descriptors import DESCRIPTORS
from brain_nexus.publishing.registries.store import RegistryError, validate
from brain_nexus.tests import test_m44_manual_release as R
from brain_nexus.tests.conftest import T1
from brain_nexus.tests.m44_support import forget_rules, looked, record_rules
from brain_nexus.tests.test_m44_manual_release import clean, env, refused, shown, upto, who  # noqa: F401 (fixtures clean and env)
from brain_nexus.tests.test_m45_conversions import B, B2, H, entry, http  # noqa: F401 (fixture http)
from brain_nexus.tests.test_m45_next_steps import wrong

CONTENT = "whatsapp:content"


# ---- what our AI saw -------------------------------------------------------------------------------------------------------------
def test_the_dated_record_covers_every_platform_and_never_names_a_day_without_a_look():
    seen = P.seen()
    assert set(seen) == {(p, t) for p in P.HOSTS for t in P.TOPICS} and set(P.HOSTS) <= set(DESCRIPTORS)
    for (platform, _), s in seen.items():
        assert urlsplit(s["source_url"]).scheme == "https" and urlsplit(s["source_url"]).hostname in P.HOSTS[platform]
        looked_at = [s["looked_on"], s["sha256"], s["follows"]]
        assert all(looked_at) or not any(looked_at), s["source_url"]  # a day only together with the page and what follows from it
        if s["looked_on"]:
            assert date(2026, 12, 1) <= date.fromisoformat(s["looked_on"]) <= datetime.now(timezone.utc).date() + timedelta(days=1)
            assert re.fullmatch(r"[0-9a-f]{64}", s["sha256"]) and 20 <= len(s["follows"]) <= 800
        assert s["read"] and s["looked_by"] == "Claude (AI)" and s["reviewed_by"] is None  # nobody has been named yet
    assert len({s["sha256"] for s in seen.values() if s["sha256"]}) == sum(1 for s in seen.values() if s["sha256"])


# ---- one look --------------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("bad", [
    {"source_url": "http://www.whatsapp.com/legal/x"}, {"source_url": "https://whatsapp.example/legal"}, {"source_url": "https://support.google.com/x"},
    {"source_url": None}, {"sha256": "a" * 63}, {"sha256": "A" * 64}, {"sha256": None},
    {"follows": "short"}, {"follows": "x" * 801}, {"follows": None}, {"looked_on": None}, {"looked_on": "yesterday"},
    {"looked_on": (date.today() + timedelta(days=5)).isoformat(), "until": None}, {"looked_on": (date.today() - timedelta(days=P.MAX_DAYS + 5)).isoformat(), "until": None},
    {"until": (date.today() + timedelta(days=P.MAX_DAYS + 1)).isoformat()}, {"until": (date.today() - timedelta(days=1)).isoformat()},
    {"applies_to": "x"}, {"text": "a copied rule"}])
def test_every_refusal_of_a_look(bad):
    with pytest.raises(RegistryError) as e:
        validate(P.REGISTRY, CONTENT, "RECORD", looked(**bad))
    assert (e.value.status, e.value.code) == (422, "VALIDATION_FAILED")


@pytest.mark.parametrize("platform", list(P.HOSTS))
def test_the_address_is_at_the_platform_itself_and_carries_no_name_or_password(platform):
    for host in P.HOSTS[platform]:
        assert validate(P.REGISTRY, f"{platform}:tools", "RECORD", looked(source_url=f"https://{host}/rules"))["source_url"]
        for bad in (f"https://user:word@{host}/rules", f"https://{host}:8443/rules", f"https://{host}.example/rules", f"http://{host}/rules"):
            with pytest.raises(RegistryError):
                validate(P.REGISTRY, f"{platform}:tools", "RECORD", looked(source_url=bad))


@pytest.mark.parametrize("subject", ["whatsapp", "whatsapp:prices", "facebook:content", "website:content", "myspace:tools", ":content"])
def test_only_known_platforms_and_topics(subject):
    with pytest.raises(RegistryError):
        validate(P.REGISTRY, subject, "RECORD", looked())


def test_a_look_counts_for_one_quarter_when_no_earlier_day_is_named():
    today = date.today()
    got = validate(P.REGISTRY, CONTENT, "RECORD", looked(until=None, applies_to="India, business channels"))
    assert got["until"] == (today + timedelta(days=P.MAX_DAYS)).isoformat() and got["applies_to"] == "India, business channels"
    assert "applies_to" not in validate(P.REGISTRY, CONTENT, "RECORD", looked())


# ---- what the looks mean together ------------------------------------------------------------------------------------------------------
def row(hours_ago, *, decision="APPROVED", action="RECORD", over=False, **kw):
    at = datetime.now(timezone.utc) - timedelta(hours=hours_ago)
    return {"action": action, "decision": decision, "over": over, "reviewed_at": at if decision else None, "value": looked(**kw)}


def test_the_newest_look_decides():
    assert P.state([]) == P.UNKNOWN
    assert P.state([row(1)]) is None
    for newer in (row(0, decision=None), row(0, decision="REJECTED"), row(0, action="REVOKE", decision=None)):
        assert P.state([newer, row(1)]) == P.UNKNOWN  # an older look does not speak for a newer one
    assert P.state([row(1, over=True)]) == P.TOO_OLD


def test_a_changed_conclusion_asks_for_a_new_approval_and_the_same_one_does_not():
    piece = datetime.now(timezone.utc) - timedelta(hours=5)
    old, other = row(9), "Another conclusion, also made up."
    assert P.state([row(1, follows=other), old], piece) == P.CHANGED
    assert P.state([row(1, source_url="https://faq.whatsapp.com/1"), old], piece) == P.CHANGED
    assert P.state([row(1, applies_to="Only in one region"), old], piece) == P.CHANGED
    assert P.state([row(1, sha256="b" * 64), old], piece) is None  # the page looks different, a person read it: nothing new follows
    assert P.state([row(7, follows=other), old], piece) is None  # the piece was approved under the new conclusion
    assert P.state([row(1, follows=other)], piece) is None  # there was nothing before it could differ from
    assert P.state([row(1, follows=other), row(3, decision="REJECTED"), old], piece) == P.CHANGED


# ---- two people, over the API ------------------------------------------------------------------------------------------------------------
def shows(http, name="ed", subject=CONTENT):  # noqa: F811
    r = http.get("/sandbox/v1/platform-rules", headers=H(name))
    assert r.status_code == 200, r.text
    return next(x for x in r.json()["items"] if x["subject_key"] == subject)


def test_one_person_records_another_one_approves_and_taking_back_holds_at_once(http):  # noqa: F811
    r = http.get("/sandbox/v1/platform-rules", headers=H("ed")).json()
    assert (len(r["items"]), r["max_days"], r["brand_id"]) == (len(P.HOSTS) * len(P.TOPICS), P.MAX_DAYS, B)
    assert {x["platform"] for x in r["items"] if x["in_use"]} == {"whatsapp", "youtube"}
    x = shows(http)
    assert x["seen"]["looked_by"] == "Claude (AI)" and x["seen"]["reviewed_by"] is None
    assert (x["record"], x["hold"]) == (None, P.UNKNOWN)  # what our AI saw does not count
    e = entry(http, P.REGISTRY, CONTENT, looked(), approve=False)
    assert (shows(http)["record"]["status"], shows(http)["hold"]) == ("PENDING_REVIEW", P.UNKNOWN)
    own = http.post(f"/sandbox/v1/registries/{P.REGISTRY}/entries/{e['entry_id']}/review", headers=H("ed"), json={"decision": "approve"})
    assert own.status_code == 403, own.text
    entry(http, P.REGISTRY, CONTENT, looked())
    x = shows(http)
    assert (x["record"]["status"], x["hold"], x["why"]) == ("ACTIVE", None, None) and x["record"]["reviewed_by"] and x["record"]["value"]["follows"]
    assert shows(http, subject="whatsapp:tools")["hold"] == P.UNKNOWN  # each topic stands for itself
    assert (shows(http, "ed2")["record"], shows(http, "ed2")["hold"]) == (None, P.UNKNOWN)  # and each brand
    assert http.get(f"/sandbox/v1/platform-rules?brand_id={B2}", headers=H("ed")).status_code == 403
    entry(http, P.REGISTRY, CONTENT, action="REVOKE")
    assert (shows(http)["record"], shows(http)["hold"]) == (None, P.UNKNOWN)
    wrong(http, P.REGISTRY, CONTENT, looked(sha256="nothing"), "VALIDATION_FAILED")


# ---- a release by hand ---------------------------------------------------------------------------------------------------------------------
def test_no_release_is_asked_for_while_the_rules_are_missing_or_too_old(env, admin_engine):  # noqa: F811
    job, _ = R.item(env, admin_engine)
    past = {"looked_on": (date.today() - timedelta(days=80)).isoformat(), "until": (date.today() - timedelta(days=2)).isoformat()}
    for kw, code in (({"decision": None}, P.UNKNOWN), ({"decision": "REJECTED"}, P.UNKNOWN), (past, P.TOO_OLD)):
        newer = record_rules(admin_engine, T1, R.B, "whatsapp", topics=("tools",), **kw)
        try:
            e = refused(env["rel"].request, code, who("publisher"), job, channel_url=R.CHANNEL, reason="first controlled post")
            assert e.status == 409 and str(e) == P.SENTENCE[code] and R.releases(admin_engine) == 0
        finally:
            forget_rules(admin_engine, newer)
    assert R.request(env, job)  # and with known rules it goes on


def test_the_rules_are_asked_again_at_every_step_and_by_the_gate_itself(env, admin_engine, monkeypatch):  # noqa: F811
    job, _ = R.item(env, admin_engine)
    rid, rel = upto(env, job, "GO"), env["rel"]
    with admin_engine.begin() as c:  # the piece was approved one hour ago
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("UPDATE approval_signoffs SET created_at = now() - interval '1 hour' WHERE approval_id = (SELECT approval_id FROM publication_jobs WHERE job_id=:j)"), {"j": job})
    before = record_rules(admin_engine, T1, R.B, "whatsapp", topics=("content",), minutes_ago=120)
    newer = record_rules(admin_engine, T1, R.B, "whatsapp", topics=("content",), follows="Another conclusion, also made up.")
    ask = lambda: rel.place(who("publisher"), rid, **shown(rel, job), reason="posting now")  # noqa: E731
    try:
        assert str(refused(ask, P.CHANGED)) == P.SENTENCE[P.CHANGED]
        real, asked = P.refusal, []

        def first_not(*a):
            asked.append(1)
            return None if len(asked) == 1 else real(*a)  # the release did not see it: the gate still does

        monkeypatch.setattr(P, "refusal", first_not)
        assert str(refused(ask, P.CHANGED)) == P.SENTENCE[P.CHANGED] and len(asked) == 2
        with admin_engine.connect() as c:
            assert c.execute(text("SELECT count(*) FROM publish_records WHERE idempotency_key=:k"), {"k": f"release:{rid}"}).scalar_one() == 0
    finally:
        monkeypatch.undo()
        forget_rules(admin_engine, [*before, *newer])
    assert ask()["state"] == "PLACED"


def test_a_platform_without_a_rule_page_is_never_known(db):
    with db.scoped(T1, R.B) as conn:
        assert P.refusal(conn, T1, R.B, "facebook") == P.refusal(conn, T1, R.B, "website") == P.UNKNOWN
        assert P.refusal(conn, T1, "another-brand", "whatsapp") == P.UNKNOWN
