"""Mission 45 (TR13-06): the look back 7 and 30 days after a confirmed publication.

The publications are practice deliveries of the stand-in in the throwaway database, set back in time; no figure is a real one.
"""

from __future__ import annotations

import json
import secrets
import uuid
from dataclasses import replace
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.app import create_app
from brain_nexus.core.authz import DevTokenAuthenticator
from brain_nexus.core.clients import ClientError
from brain_nexus.core.contracts import Scope
from brain_nexus.infra import bootstrap
from brain_nexus.publishing import look_back as LB
from brain_nexus.publishing.youtube.performance import ENOUGH, METRICS
from brain_nexus.tests import test_m44_manual_release as R
from brain_nexus.tests.conftest import T1
from brain_nexus.tests.m44_support import drop_m44_rows
from brain_nexus.tests.test_m40r_migration_0040 import _alembic
from brain_nexus.tests.test_m44_manual_release import clean, who  # noqa: F401 (fixtures)
from brain_nexus.tests.test_m44_manual_release import env as release_env  # noqa: F401 (fixture)
from brain_nexus.tests.test_m44_youtube_from_approved import env, quick  # noqa: F401 (fixtures)
from brain_nexus.tests.test_m45_brand_places import runs
from brain_nexus.tests.test_m45_piece_performance import channel  # noqa: F401 (fixture)

ASHA, URL = "m45lb-asha", "/sandbox/v1/analytics/look-back"
SAID = {"finding": "It was watched longer than the pieces before it.", "next_step": "compare", "next_text": "Plan a comparison of two openings.", "person": ASHA}


@pytest.fixture
def back(channel, env, db, settings, admin_engine):  # noqa: F811
    """The look back of the channel, a person of the team, and nothing left behind."""
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO client_team_members (tenant_id, actor_id, display_name, roles, brand_id, created_by, updated_by) VALUES (:t, :p, 'Asha',"
                       " ARRAY['brand_editor'], :b, 'm45lb', 'm45lb')"), {"t": T1, "p": ASHA, "b": R.B})
    of = LB.LookBack(db, settings, env["s"].youtube_analytics)
    fetch = channel["mock"]

    def figures(job: str, days: int, **rows) -> None:
        x = item(of.view(who("publisher"), T1, R.B), job, days)
        fetch.analytics_rows = rows
        env["s"].youtube_analytics.ingest(who("publisher"), channel["account"], start=date.fromisoformat(x["period_start"]), end=date.fromisoformat(x["period_end"]),
                                          video_id=x["video_id"])

    yield {"of": of, "add": channel["add"], "figures": figures, "account": channel["account"]}
    with admin_engine.begin() as c:  # neither is ever deleted by the application; these were made up for the test
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("DELETE FROM published_reviews WHERE brand_id=:b"), {"b": R.B})
        c.execute(text("DELETE FROM client_team_members WHERE tenant_id=:t AND actor_id=:p"), {"t": T1, "p": ASHA})


def item(view: dict, job: str, days: int) -> dict:
    return next(x for x in view["items"] if (x["job_id"], x["days"]) == (job, days))


def write(back, job: str, days: int = 7, version: int = 0, p=None, **over) -> dict:
    return back["of"].write(p or who("publisher"), T1, R.B, job_id=job, days=days, expected_version=version,
                            **{**SAID, "do_by": date.today() + timedelta(days=5), **over})


def refused(code: str, fn, *a, **kw) -> None:
    with pytest.raises(ClientError) as e:
        fn(*a, **kw)
    assert e.value.code == code, e.value.message


# ---- pure ----------------------------------------------------------------------------------------------------------------
def piece(at: str, views: float | None, *, state: str = "measured", fmt: str = "short_video") -> dict:
    return {"published_at": at, "format": fmt, "state": state, "metrics": {**dict.fromkeys(METRICS), "views": views}, "synthetic": False, "results": []}


def test_the_starting_figures_are_only_what_was_there_before():
    x = piece("2030-01-10T08:00:00.000Z", 50)
    others = [piece("2030-01-01T08:00:00.000Z", 10), piece("2030-01-02T08:00:00.000Z", 30), piece("2030-01-03T08:00:00.000Z", None),
              piece("2030-01-11T08:00:00.000Z", 999), piece("2030-01-04T08:00:00.000Z", 999, fmt="long_video"),
              piece("2030-01-05T08:00:00.000Z", 999, state="not_fetched"), x]
    b = LB.starting_figures(x, others)
    assert (b["pieces"], b["metrics"]["views"], b["metrics"]["likes"]) == (3, 20, None)
    assert LB.starting_figures(x, [x]) == {"pieces": 0, "metrics": dict.fromkeys(METRICS)}


def test_the_limits_are_never_empty_and_promise_nothing():
    x = {**piece("2030-01-10T08:00:00.000Z", 50), "baseline": {"pieces": 0, "metrics": {}}}
    said = LB.limits_of(x)
    assert said[-1] == LB.NOT_WHY and any("no starting figures" in s for s in said) and any("Not reported is not zero" in s for s in said)
    assert LB.limits_of({**x, "synthetic": True})[0].startswith("This was a practice publication")
    full = {**x, "metrics": dict.fromkeys(METRICS, 1.0), "baseline": {"pieces": ENOUGH, "metrics": {}}, "results": [{"how": "reported", "visits": 3, "results": 1}]}
    assert LB.limits_of(full) == [LB.NOT_WHY]
    for bad in ("This is guaranteed to work", "It will surely grow", "a 100% success", "It always works"):
        assert LB.PROMISE.search(bad), bad
    assert not LB.PROMISE.search("It was watched longer. We will try the same opening again.")


def test_room_for_more_is_measured_and_never_assumed():
    c = {"finished": 4, "hours_per_piece": 0.5, "waiting": 0, "late": 0}
    assert LB.room(c) == "room"
    assert LB.room({**c, "waiting": 1}) == LB.room({**c, "late": 1}) == "full"
    assert LB.room({**c, "finished": 0}) == LB.room({**c, "hours_per_piece": None}) == LB.room({**c, "finished": 0, "waiting": 3}) == "not_measured"


# ---- stored publications ----------------------------------------------------------------------------------------------------
def test_without_a_publication_there_is_nothing_to_look_back_at(back, db, settings, env, admin_engine):  # noqa: F811
    other = f"brand-m45lb-{uuid.uuid4().hex[:8]}"
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO brands VALUES (:b, :t, 'Brand M45 look back (tests)')"), {"b": other, "t": T1})
    v = back["of"].view(who("publisher"), T1, other)
    assert (v["items"], v["waiting"], v["practice"]) == ([], 0, False)
    refused("NOT_FOUND", write, back, str(uuid.uuid4()))


def test_seven_and_thirty_days_from_the_publication_with_starting_figures(back):
    before, job, young = back["add"](40), back["add"](10), back["add"](3)
    v = back["of"].view(who("publisher"), T1, R.B)
    assert [item(v, job, d)["step"] for d in LB.DAYS] == ["figures_missing", "not_yet"]
    assert [item(v, before, d)["step"] for d in LB.DAYS] == ["figures_missing"] * 2 and item(v, young, 7)["step"] == "not_yet"
    x = item(v, job, 7)
    assert (date.fromisoformat(x["due_on"]) - date.fromisoformat(x["published_at"][:10])).days == 7 and x["synthetic"] and v["practice"]
    refused("FIGURES_MISSING", write, back, job)
    refused("TOO_EARLY", write, back, job, 30)
    back["figures"](before, 7, views=100)
    back["figures"](job, 7, views=140, averageViewDuration=12)
    x = item(back["of"].view(who("publisher"), T1, R.B), job, 7)
    assert (x["step"], x["metrics"]["views"], x["baseline"]["pieces"], x["baseline"]["metrics"]["views"]) == ("to_write", 140, 1, 100)
    assert x["metrics"]["likes"] is None and x["results"] == [] and any("1 earlier piece;" in s for s in x["limits"])

    x = item(write(back, job), job, 7)
    r = x["review"]
    assert x["step"] == "written" and (r["version"], r["person_name"], r["next_label"]) == (1, "Asha", LB.NEXT["compare"])
    assert r["figures"]["metrics"]["views"] == 140 and r["figures"]["baseline"]["metrics"]["views"] == 100 and r["limits"][0].startswith("This was a practice")
    refused("VERSION_CONFLICT", write, back, job)
    back["figures"](job, 7, views=90)  # the platform corrected its figure later: what was written keeps the figure it was about
    x = item(write(back, job, version=1, finding="The figure was corrected by the platform; it is below the ones before."), job, 7)
    assert (x["review"]["version"], x["review"]["figures"]["metrics"]["views"], x["earlier"][0]["figures"]["metrics"]["views"]) == (2, 90, 140)


def test_a_platform_without_figures_says_so_and_counts_visits_of_these_days_only(back, admin_engine):
    job, inside, outside = back["add"](10), uuid.uuid4(), uuid.uuid4()
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("UPDATE publication_jobs SET platform = 'whatsapp' WHERE job_id = CAST(:j AS uuid)"), {"j": job})
        for e, visit, days in ((inside, "visitone1", 8), (outside, "visittwo2", 1)):
            c.execute(text("INSERT INTO visit_events (event_id, tenant_id, brand_id, journey, journey_entry_id, job_id, destination, consent_entry, recorded_via, provider,"
                           " account_name, report_key, visit, kind, occurred_at, synthetic, recorded_by, body_sha256) VALUES (:e, :t, :b, 'look-back', gen_random_uuid(),"
                           " CAST(:j AS uuid), 'https://a.example', 'consent', 'callback', 'own-website', 'a.example', :v, :v, 'click', now() - make_interval(days => :d), true,"
                           " 'test', :h)"), {"e": e, "t": T1, "b": R.B, "j": job, "v": visit, "d": days, "h": uuid.uuid4().hex * 2})
    try:
        x = item(back["of"].view(who("publisher"), T1, R.B), job, 7)
        assert (x["step"], x["state"], x["results"]) == ("to_write", "no_platform_figures", [{"how": "practice", "visits": 1, "results": 0}])
        assert LB.NO_PLATFORM in x["limits"] and set(x["metrics"].values()) == {None}
        assert item(write(back, job), job, 7)["review"]["figures"]["state"] == "no_platform_figures"
    finally:
        with admin_engine.begin() as c:
            c.execute(text("SET LOCAL session_replication_role = replica"))
            c.execute(text("DELETE FROM visit_events WHERE event_id = ANY(:e)"), {"e": [inside, outside]})


def test_what_cannot_be_written(back):
    job = back["add"](10)
    back["figures"](job, 7, views=5)
    refused("PROMISE_REFUSED", write, back, job, finding="The next one is guaranteed to do better.")
    refused("PERSON_NOT_AVAILABLE", write, back, job, person="nobody")
    refused("VALIDATION_FAILED", write, back, job, do_by=date.today() - timedelta(days=3))
    refused("FORBIDDEN", write, back, job, p=who("approver"))
    assert item(back["of"].view(who("publisher"), T1, R.B), job, 7)["review"] is None and not back["of"].view(who("approver"), T1, R.B)["may_write"]


def test_more_pieces_only_while_the_measured_work_leaves_room(back, admin_engine):
    """TR13-06: capacity before growth. The runs are made up; the view and the rule read them as they read real ones."""
    job = back["add"](10)
    back["figures"](job, 7, views=5)
    more = {"next_step": "more", "next_text": "Two more pieces with this opening."}
    c = back["of"].view(who("publisher"), T1, R.B)["capacity"]
    assert (c["state"], c["finished"], c["hours_per_piece"], c["hours"]) == ("not_measured", 0, None, LB.CAPACITY_HOURS)
    refused("CAPACITY_NOT_MEASURED", write, back, job, **more)
    try:
        runs(admin_engine, R.B, [("succeeded", 300, 299, 269), ("queued", 20, None, None)])
        c = back["of"].view(who("publisher"), T1, R.B)["capacity"]
        assert (c["state"], c["finished"], c["waiting"], c["hours_per_piece"]) == ("full", 1, 1, 0.5)
        refused("CAPACITY_FULL", write, back, job, **more)
        with admin_engine.begin() as conn:
            conn.execute(text("DELETE FROM automation_runs WHERE brand_id = :b AND status = 'queued'"), {"b": R.B})
        r = item(write(back, job, **more), job, 7)["review"]
        assert (r["next_step"], r["next_label"]) == ("more", LB.NEXT["more"])
        assert (r["figures"]["capacity"]["state"], r["figures"]["capacity"]["finished"]) == ("room", 1)  # kept as it stood
        runs(admin_engine, R.B, [("queued", 5, None, None)])
        refused("CAPACITY_FULL", write, back, job, version=1, **more)
        write(back, job, version=1, next_step="stop", next_text="Work off what waits first.")  # every other step stays free
    finally:
        with admin_engine.begin() as conn:
            conn.execute(text("DELETE FROM automation_runs WHERE brand_id = :b AND created_by = 'm45c'"), {"b": R.B})
            conn.execute(text("DELETE FROM automations WHERE brand_id = :b AND created_by = 'm45c'"), {"b": R.B})


def test_the_database_keeps_a_look_back_and_knows_its_publication(back, db):
    job = back["add"](10)
    back["figures"](job, 7, views=5)
    write(back, job)
    for sql in ("UPDATE published_reviews SET finding = 'something else' WHERE job_id = CAST(:j AS uuid)", "DELETE FROM published_reviews WHERE job_id = CAST(:j AS uuid)"):
        with pytest.raises(DBAPIError), db.scoped(T1, R.B) as c:
            c.execute(text(sql), {"j": job})
    with db.scoped(T1, "another-brand") as c:
        assert c.execute(text("SELECT count(*) FROM published_reviews")).scalar_one() == 0
    with pytest.raises(DBAPIError, match="confirmed publication"), db.scoped(T1, R.B) as c:  # practice is never kept as real
        c.execute(text("INSERT INTO published_reviews (tenant_id, brand_id, job_id, days, version, synthetic, figures, limits, finding, next_step, next_text, person, do_by,"
                       " written_by) SELECT tenant_id, brand_id, job_id, 30, 1, false, figures, limits, finding, next_step, next_text, person, do_by, written_by FROM"
                       " published_reviews WHERE job_id = CAST(:j AS uuid)"), {"j": job})


def test_somebody_limited_to_a_property_writes_only_about_its_pieces(back, admin_engine):
    mine, other = back["add"](10), back["add"](11)
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        for job, prop in ((mine, "prop-m45lb"), (other, "prop-m45lb-two")):
            c.execute(text("UPDATE publication_jobs SET property_id = :p WHERE job_id = CAST(:j AS uuid)"), {"p": prop, "j": job})
    for job in (mine, other):
        back["figures"](job, 7, views=5)
    p = who("publisher")
    mate = replace(p, scope=Scope(tenant_id=T1, brand_id=R.B, property_id="prop-m45lb"))
    seen = back["of"].view(mate, T1, R.B)  # both are read
    assert seen["may_write"] and item(seen, mine, 7)["not_yours"] is None and "does not belong to your property" in item(seen, other, 7)["not_yours"]
    refused("SCOPE_DENIED", write, back, other, p=mate)
    assert item(back["of"].view(p, T1, R.B), other, 7)["review"] is None
    assert item(write(back, mine, p=mate), mine, 7)["review"]["written_by"] == p.actor_id
    whole = replace(p, scope=Scope(tenant_id=T1, brand_id=R.B, property_id=None))
    assert all(x["not_yours"] is None for x in back["of"].view(whole, T1, R.B)["items"])
    write(back, other, p=whole)


def test_over_the_interface_only_the_team_of_the_brand(back, db, settings, env):  # noqa: F811
    job = back["add"](10)
    back["figures"](job, 7, views=5)
    tok = {k: secrets.token_urlsafe(32) for k in ("editor", "client", "far")}
    table = {tok[k]: {"actor_id": f"m45lb-{k}", "roles": [r], "tenant_id": T1, "brand_id": b, "human": True} for k, r, b in (
        ("editor", "brand_editor", R.B), ("client", "client_viewer", R.B), ("far", "brand_editor", "brand-other"))}
    app = create_app(settings=settings, db=db, authn=DevTokenAuthenticator(table))
    app.state.publishing_services = env["s"]
    c = TestClient(app)
    head = lambda k: {"Authorization": f"Bearer {tok[k]}", "Idempotency-Key": uuid.uuid4().hex}  # noqa: E731
    got = c.get(URL, headers=head("editor"), params={"brand_id": R.B})
    assert got.status_code == 200 and item(got.json(), job, 7)["step"] == "to_write", got.text
    for k in ("client", "far"):
        assert c.get(URL, headers=head(k), params={"brand_id": R.B}).status_code == 403
    body = {"brand_id": R.B, "job_id": job, "days": 7, "expected_version": 0, **SAID, "do_by": (date.today() + timedelta(days=5)).isoformat()}
    assert c.post(URL, headers=head("client"), json=body).status_code == 403
    assert c.post(URL, headers=head("editor"), json={**body, "days": 14}).status_code == 422
    got = c.post(URL, headers=head("editor"), json=body)
    assert got.status_code == 201 and item(got.json(), job, 7)["review"]["written_by"] == "m45lb-editor", got.text


# ---- migration 0095 ----------------------------------------------------------------------------------------------------------
def test_0095_round_trip_and_refusal(settings, admin_engine):
    drop_m44_rows(admin_engine)

    def there() -> tuple:
        with admin_engine.connect() as c:
            return (c.execute(text("SELECT count(*) FROM information_schema.columns WHERE table_name = 'published_reviews'")).scalar_one(),
                    c.execute(text("SELECT count(*) FROM pg_policies WHERE tablename = 'published_reviews' AND policyname NOT LIKE 'privacy_erase_%'")).scalar_one(),
                    c.execute(text("SELECT count(*) FROM pg_proc WHERE proname = 'published_review_rules'")).scalar_one())

    up = there()
    assert up[0] == 16 and up[1] >= 1 and up[2] == 1
    try:
        _alembic("downgrade", "0095_published_reviews-1")
        assert there() == (0, 0, 0)
        _alembic("upgrade", "0095_published_reviews")
        assert there() == up
        with admin_engine.begin() as c:
            c.execute(text("SET LOCAL session_replication_role = replica"))
            c.execute(text("INSERT INTO published_reviews (tenant_id, brand_id, job_id, days, version, synthetic, figures, limits, finding, next_step, next_text, person,"
                           " do_by, written_by) VALUES ('t-0095', 'b-0095', gen_random_uuid(), 7, 1, true, CAST(:f AS jsonb), ARRAY['practice'], 'made up for this test',"
                           " 'wait', 'nothing to do', 'x', current_date, 'x')"), {"f": json.dumps({})})
        with pytest.raises(DBAPIError, match="REVIEWS_PRESENT"):
            _alembic("downgrade", "0095_published_reviews-1")
    finally:
        drop_m44_rows(admin_engine)
        bootstrap.migrate(settings)
