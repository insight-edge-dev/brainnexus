"""The short way for an urgent update (Mission 45, C097, PROPOSED): first among the approvals and on its channel, never after its last hour, and
with every check kept. Urgent is only a piece that reports approved news.

Everything runs on the throwaway database against the stand-ins; nothing is posted.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from brain_nexus.publishing import platform_rules as P
from brain_nexus.publishing import urgent as U
from brain_nexus.publishing.day_limit import TOO_SOON
from brain_nexus.publishing.engine.service import EngineError
from brain_nexus.tests import m45_content_support as S
from brain_nexus.tests import test_m44_manual_release as R
from brain_nexus.tests import test_m45_format_settings as F
from brain_nexus.tests.conftest import T1
from brain_nexus.tests.m44_support import forget_rules, record_rules
from brain_nexus.tests.test_m44_manual_release import clean, env, who  # noqa: F401 (fixtures)
from brain_nexus.tests.test_m45_posting_times import no_calendar_left, times  # noqa: F401 (fixture)


def hence(**kw) -> datetime:
    return datetime.now(timezone.utc) + timedelta(**kw)


def z(t: datetime) -> str:
    return t.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def news(admin_engine, job, until: datetime, *, make="update", test=False):
    """The piece of this job reports approved news that is true until then."""
    seen = S.approved_news(admin_engine, brand=R.B, mark="m44rel")
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        n = c.execute(text("UPDATE brain_executions e SET objective = e.objective || jsonb_build_object('from_signal', jsonb_build_object('make',"
                           " CAST(:m AS text), 'expires_at', CAST(:u AS text), 'run_id', CAST(:r AS text))) || CASE WHEN :x THEN '{\"test\": true}'::jsonb ELSE '{}'::jsonb END FROM publication_jobs j"
                           " WHERE j.job_id=CAST(:j AS uuid) AND (e.approval_id=j.approval_id OR"
                           " e.result->'state'->>'approval_id'=j.approval_id::text)"), {"m": make, "u": z(until), "x": test, "j": job, "r": seen}).rowcount
    assert n >= 1  # a piece may have been made in more than one run


def put(admin_engine, job, **cols):
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text(f"UPDATE publication_jobs SET {', '.join(f'{k}=:{k}' for k in cols)} WHERE job_id=CAST(:j AS uuid)"), {**cols, "j": job})


def fast_one(env, admin_engine, acc, **kw):  # noqa: F811
    """An approved update about news that waits on this channel; nobody released it yet."""
    job, sha = R.item(env, admin_engine, account=acc)
    news(admin_engine, job, **{"until": hence(hours=3), **kw})
    return job, sha


def two(env, admin_engine, acc=None):  # noqa: F811
    """An ordinary piece that people released, and then an urgent one on the same channel."""
    acc = acc or F.account(admin_engine)
    return acc, F.go(env, admin_engine, acc), fast_one(env, admin_engine, acc)


def released(env, item):  # noqa: F811
    return item[0], R.upto(env, item[0], "GO"), R.shown(env["rel"], item[0]), item[1]


def back(env, g):  # noqa: F811
    env["rel"].revoke(who("go"), g[1], reason="the urgent one goes first")


def out(env, g):  # noqa: F811
    assert F.place(env, g)["state"] == "PLACED"
    F.posted(env, g)


def test_the_urgent_one_goes_first_and_then_the_other(env, admin_engine):  # noqa: F811
    acc, plain, fast = two(env, admin_engine)
    assert "goes first" in str(R.refused(F.place, U.FIRST, env, plain))
    back(env, plain)
    before = R.releases(admin_engine)
    R.refused(R.request, U.FIRST, env, plain[0])  # nor does it take the one place of the installation again
    assert R.releases(admin_engine) == before
    out(env, released(env, fast))
    out(env, released(env, (plain[0], plain[3])))


def test_the_shortest_gap_holds_for_the_urgent_one_too(env, admin_engine):  # noqa: F811
    acc = F.account(admin_engine)
    times(admin_engine, acc, 60)
    out(env, F.go(env, admin_engine, acc))
    _, plain, fast = two(env, admin_engine, acc)
    R.refused(F.place, U.FIRST, env, plain)  # when the gap is over, the urgent one is the next
    back(env, plain)
    R.refused(F.place, TOO_SOON, env, released(env, fast))


def test_what_does_not_count_as_urgent(env, admin_engine):  # noqa: F811
    for change in ({"until": hence(minutes=-1)}, {"make": "answer"}, {"test": True}):
        acc = F.account(admin_engine)
        plain = F.go(env, admin_engine, acc)
        fast_one(env, admin_engine, acc, **change)
        out(env, plain)


def test_an_urgent_post_that_nobody_sends_does_not_close_the_channel(env, admin_engine):  # noqa: F811
    for cols in ({"created_at": hence(minutes=-121)}, {"state": "HELD", "last_code": "KILL_SWITCH"}, {"state": "CANCELLED"}, {"not_before": hence(hours=2)}):
        _, plain, fast = two(env, admin_engine)
        put(admin_engine, fast[0], **cols)
        out(env, plain)


def test_one_planned_within_the_gap_is_waited_for(env, admin_engine):  # noqa: F811
    acc, plain, fast = two(env, admin_engine)
    times(admin_engine, acc, 60)
    put(admin_engine, fast[0], not_before=hence(minutes=40))
    R.refused(F.place, U.FIRST, env, plain)  # sent now, it would push the urgent one behind the gap
    put(admin_engine, fast[0], not_before=hence(minutes=70))
    out(env, plain)


def test_another_channel_and_an_unapproved_one_do_not_hold(env, admin_engine):  # noqa: F811
    fast_one(env, admin_engine, F.account(admin_engine))
    out(env, F.go(env, admin_engine, F.account(admin_engine)))
    _, plain, fast = two(env, admin_engine)
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("UPDATE approvals SET decision='REVOKED' WHERE approval_id=(SELECT approval_id FROM publication_jobs WHERE job_id=CAST(:j AS uuid))"), {"j": fast[0]})
    out(env, plain)


def test_a_rehearsal_of_an_urgent_post_does_not_hold_a_real_one(env, admin_engine):  # noqa: F811
    _, plain, fast = two(env, admin_engine)
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("UPDATE approvals SET approver_kind='SANDBOX_SYNTHETIC' WHERE approval_id=(SELECT approval_id FROM publication_jobs WHERE job_id=CAST(:j AS uuid))"), {"j": fast[0]})
    out(env, plain)


def test_being_urgent_skips_no_rule_of_the_platform(env, admin_engine):  # noqa: F811
    """Nobody approved the rules, they were rejected, the look is too old, or they changed: the urgent post is held at every step."""
    job, _ = fast_one(env, admin_engine, F.account(admin_engine))
    past = {"looked_on": (date.today() - timedelta(days=80)).isoformat(), "until": (date.today() - timedelta(days=2)).isoformat()}
    known = record_rules(admin_engine, T1, R.B, "whatsapp", topics=("content",), minutes_ago=120)
    rid = None

    def held(code, **kw):
        newer = record_rules(admin_engine, T1, R.B, "whatsapp", topics=("content",), **kw)
        try:
            step = (lambda: R.request(env, job)) if rid is None else lambda: env["rel"].place(who("publisher"), rid, **R.shown(env["rel"], job), reason="posting now")
            assert str(R.refused(step, code)) == P.SENTENCE[code]
            with admin_engine.connect() as c:
                assert c.execute(text("SELECT state, attempts FROM publication_jobs WHERE job_id=CAST(:j AS uuid)"), {"j": job}).one() == ("PENDING", 0)
        finally:
            forget_rules(admin_engine, newer)

    try:
        for before_go in (True, False):
            held(P.UNKNOWN, decision=None)
            held(P.UNKNOWN, decision="REJECTED")
            held(P.TOO_OLD, **past)
            held(P.CHANGED, follows="Another conclusion, also made up.")
            if before_go:
                assert R.releases(admin_engine) == 0
                rid = R.upto(env, job, "GO")
    finally:
        forget_rules(admin_engine, known)
    assert env["rel"].place(who("publisher"), rid, **R.shown(env["rel"], job), reason="posting now")["state"] == "PLACED"


def test_being_urgent_opens_no_place_that_is_off(env, admin_engine):  # noqa: F811
    acc = F.account(admin_engine)
    g = released(env, fast_one(env, admin_engine, acc))
    try:
        with admin_engine.begin() as c:
            c.execute(text("INSERT INTO property_routes (tenant_id, brand_id, property_id, platform, account_id, format, action, mode, evidence_state,"
                           " created_by, updated_by) VALUES (:t, :b, :p, 'whatsapp', :a, 'channel_update', 'publish', 'off', 'none', 'm45-urgent',"
                           " 'm45-urgent')"), {"t": T1, "b": R.B, "p": R.PROP, "a": acc})
        R.refused(F.place, "ROUTE_OFF", env, g)
    finally:
        with admin_engine.begin() as c:
            c.execute(text("SET LOCAL session_replication_role = replica"))
            c.execute(text("DELETE FROM property_routes WHERE created_by='m45-urgent'"))
    out(env, g)


def test_no_time_after_the_last_hour(env, admin_engine):  # noqa: F811
    engine, (job, sha) = env["s"].engine, R.item(env, admin_engine)
    news(admin_engine, job, hence(hours=3))
    with pytest.raises(EngineError) as e:
        engine.move(who("publisher"), job, hence(hours=4))
    assert e.value.code == U.AFTER and "true until" in e.value.message
    assert engine.move(who("publisher"), job, hence(hours=2))["not_before"]
    j = engine.get(who("publisher"), job)
    with admin_engine.connect() as c:
        content, aid = c.execute(text("SELECT content, approval_id::text FROM publication_jobs WHERE job_id=CAST(:j AS uuid)"), {"j": job}).one()
    ask = {"account_id": j["account_id"], "asset_sha256": sha, "fmt": "channel_update", "content": content, "approval_id": aid}
    with pytest.raises(EngineError) as e:
        engine.prepare(who("publisher"), **ask, not_before=hence(hours=4))
    assert e.value.code == U.AFTER
    engine.prepare(who("publisher"), **ask, not_before=hence(hours=1))


@pytest.fixture(scope="module")
def c(db, settings, tmp_path_factory, admin_engine):
    S.wipe(admin_engine)
    with S.app(db, settings, tmp_path_factory) as client:
        yield client
    S.wipe(admin_engine)


def test_it_stands_first_among_the_approvals_that_wait(c, admin_engine):
    made = {n: S.finished(admin_engine, n) for n in ("First asked", "Ends late", "Ends soon", "Ran out")}
    other = S.finished(admin_engine, "Of the other client", brand=S.OTHER, prop="prop-m45c-o", tenant=S.T2)
    ends = {"Ends late": hence(hours=5), "Ends soon": hence(hours=1), "Ran out": hence(hours=-1)}
    with admin_engine.begin() as x:
        x.execute(text("SET LOCAL session_replication_role = replica"))
        for name, p in [*made.items(), ("Ends soon", other)]:
            if name in ends:
                x.execute(text("UPDATE brain_executions SET objective = objective || jsonb_build_object('from_signal', jsonb_build_object('make', 'update',"
                               " 'expires_at', CAST(:u AS text))) WHERE result->'state'->>'approval_id' = :a"), {"u": z(ends[name]), "a": p["approval"]})
    for order in ("oldest", "newest"):
        items = S.call(c, "approver", "approvals", decision="PENDING", order=order)["items"]
        assert [i["display_title"] for i in items][:2] == ["Ends soon", "Ends late"]
        until = {i["display_title"]: i["urgent_until"] for i in items}
        assert until["Ends soon"] == z(ends["Ends soon"]) and until["First asked"] is None
        assert until["Ran out"] == z(ends["Ran out"]) and "Of the other client" not in until  # said, but no longer first
    a = made["Ends soon"]
    S.call(c, "maker", f"approvals/{a['approval']}/decision", {"decision": "approve", "asset_hash": a["asset"]}, code=403)  # being urgent opens nothing


def test_a_version_for_one_platform_is_as_urgent_as_its_piece(c, admin_engine):
    p, news = S.finished(admin_engine, "Exchange closed", pipeline="shorts"), S.finished(admin_engine, "The report about it")
    end = z(hence(hours=2))
    with admin_engine.begin() as x:
        x.execute(text("SET LOCAL session_replication_role = replica"))
        x.execute(text("UPDATE brain_executions SET objective = objective || jsonb_build_object('from_signal', jsonb_build_object('make', 'update',"
                       " 'expires_at', CAST(:u AS text), 'run_id', CAST(:r AS text))) WHERE result->'state'->>'approval_id' = :a"),
                  {"u": end, "a": p["approval"], "r": str(news["run"])})
        x.execute(text("UPDATE brain_executions SET approval_id = CAST(:a AS uuid) WHERE execution_id = :e"), {"a": news["approval"], "e": news["run"]})
        x.execute(text("UPDATE approvals SET decision = 'GO', approver_id = 'm45c-approver', approver_human = true WHERE approval_id = CAST(:a AS uuid)"),
                  {"a": news["approval"]})  # a piece names the approved news it reports; without it nothing goes out
    path = f"content/items/{p['id']}/native"
    (n,) = S.call(c, "maker", path, {"platform": "whatsapp", "format": "video"})["versions"]
    a = S.call(c, "maker", f"{path}/{n['native_id']}/ask", {"revision": 1})["versions"][0]["approval"]
    until = {i["approval_id"]: i["urgent_until"] for i in S.call(c, "approver", "approvals", decision="PENDING", limit="100")["items"]}
    assert until[a["approval_id"]] == until[p["approval"]] == end
