"""Mission 45, blocker RL07: a version is put forward only after a planned comparison with published pieces. A typed-in group, sample
or result is refused, as is an early look, a piece added after its publication, practice data and a person approving alone.

The rows marked ``synthetic=False`` stand in for figures of a platform. They exist in the throwaway test database only."""

from __future__ import annotations

import hashlib
import json
import secrets
import uuid
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.memory import experiments as X
from brain_nexus.scenarios import inprocess
from brain_nexus.tests.m43_automation_support import err, ok
from brain_nexus.tests.test_m41_content_api import _wire

URL = "/sandbox/v1/learning/experiments"
T, U = "t-m45ex", "t-m45ex-other"
B, O = "b-m45ex", "b-m45ex-other"
ACC = "acc-m45ex"
TOK = {n: secrets.token_urlsafe(32) for n in ("ann", "ben", "eve", "view")}
TABLE = {TOK[n]: {"actor_id": f"m45ex-{n}", "tenant_id": t, "brand_id": b, "roles": roles, "human": True} for n, t, b, roles in (
    ("ann", T, B, ["brand_editor", "sandbox_approver"]), ("ben", T, B, ["sandbox_approver"]), ("eve", U, O, ["brand_editor", "sandbox_approver"]),
    ("view", T, B, ["client_viewer"]))}
A_TEXT, B_TEXT = "Open with a plain statement.", "Open with a short question."
sha = lambda s: hashlib.sha256(str(s).encode()).hexdigest()  # noqa: E731


def h(who: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {TOK[who]}", "Idempotency-Key": f"m45ex-{uuid.uuid4()}"}


@pytest.fixture(scope="module")
def eng(admin_engine):
    with admin_engine.begin() as c:
        for t, b, a, ch in ((T, B, ACC, "UC" + "m" * 22), (U, O, f"{ACC}-other", "UC" + "o" * 22)):
            c.execute(text("INSERT INTO tenants (tenant_id, name) VALUES (:t, :t) ON CONFLICT DO NOTHING"), {"t": t})  # test_m45_planning uses this client too
            c.execute(text("INSERT INTO brands (brand_id, tenant_id, name) VALUES (:b, :t, :b) ON CONFLICT DO NOTHING"), {"b": b, "t": t})
            c.execute(text("INSERT INTO social_accounts (account_id, tenant_id, brand_id, platform, handle, display_name, status, created_by) VALUES"
                           " (:a, :t, :b, 'youtube', :a, :a, 'draft', 'm45ex') ON CONFLICT DO NOTHING"), {"a": a, "t": t, "b": b})
            c.execute(text("INSERT INTO youtube_connections (connection_id, tenant_id, brand_id, account_id, youtube_channel_id, status, granted_scopes, synthetic,"
                           " transport, connected_by) VALUES (:i, :t, :b, :a, :c, 'connected', '{}', true, 'mock', 'm45ex') ON CONFLICT DO NOTHING"),
                      {"i": uuid.uuid4(), "t": t, "b": b, "a": a, "c": ch})
    return admin_engine


@pytest.fixture(scope="module")
def api(eng, db, settings):
    with inprocess.build_client(settings, db, TABLE) as c:
        yield c


def job(eng, *, practice: bool = False, fmt: str = "youtube_short", state: str = "PENDING") -> str:
    j = str(uuid.uuid4())
    with eng.begin() as c:
        c.execute(text("INSERT INTO publication_jobs (job_id, tenant_id, brand_id, platform, account_id, idempotency_key, billable_key, request_sha256, asset_sha256,"
                       " content_version, format, content, state, automated, synthetic, created_by) VALUES (:j, :t, :b, 'youtube', :a, :k, :h, :h, :h, 1, :f,"
                       " CAST(:c AS jsonb), :s, false, :y, 'm45ex')"), {"j": j, "k": f"m45ex-{j}", "t": T, "b": B, "a": ACC, "h": sha(j), "f": fmt, "s": state, "y": practice,
                                                                        "c": json.dumps({"title": f"Piece {j[:4]}"})})
    return j


def released(c, j: str, state: str, **more) -> None:
    """The release of a real publication goes its whole way, each step by another person; the database refuses anything else."""
    who = {"REQUESTED": "requester", "REVIEWED": "reviewer", "GO": "go", "PLACED": "placer"}.get(state)
    if state == "REQUESTED":
        c.execute(text("INSERT INTO manual_releases (release_id, tenant_id, brand_id, account_id, job_id, approval_id, asset_sha256, content_sha256, channel_url,"
                       " environment, state, author_keys, signer_keys, requested_by, requester_key, expires_at, platform) SELECT :i, tenant_id, brand_id, account_id,"
                       " job_id, :i, asset_sha256, asset_sha256, :u, 'staging', 'REQUESTED', '{user:author}', '{user:signer}', 'requester', 'user:requester',"
                       " clock_timestamp() + interval '1 day', 'youtube' FROM publication_jobs WHERE job_id = :j"),
                  {"i": uuid.uuid4(), "j": j, "u": "https://www.youtube.com/channel/UC" + "m" * 22})
    elif state == "CLOSED":
        c.execute(text("UPDATE manual_releases SET state = 'CLOSED', outcome = 'PUBLISHED', placement_url = :u WHERE job_id = :j"),
                  {"j": j, "u": f"https://www.youtube.com/watch?v={more['video']}"})
    else:
        c.execute(text(f"UPDATE manual_releases SET state = :s, {who}_key = :k WHERE job_id = :j"), {"s": state, "k": f"user:{who}", "j": j})


def publish(eng, j: str, value: float | None, days: int = 7, *, first_offset: int = 0, more: dict | None = None) -> None:
    """The platform published the piece and reported ``value`` views for its first ``days`` days."""
    vid = secrets.token_urlsafe(8)[:11].ljust(11, "x")
    with eng.begin() as c:
        real = not c.execute(text("SELECT synthetic FROM publication_jobs WHERE job_id = :j"), {"j": j}).scalar_one()
        for state in ("REQUESTED", "REVIEWED", "GO", "PLACED") if real else ():
            released(c, j, state)
        c.execute(text("UPDATE publication_jobs SET state = 'PUBLISHED', platform_ref = :v, receipt = '{}' WHERE job_id = :j"), {"v": vid, "j": j})
        at = c.execute(text("INSERT INTO publication_job_events (tenant_id, brand_id, job_id, event, state, actor_id) VALUES (:t, :b, :j, 'published', 'PUBLISHED',"
                            " 'm45ex') RETURNING created_at"), {"t": T, "b": B, "j": j}).scalar_one()
        if real:
            released(c, j, "CLOSED", video=vid)
        first = at.astimezone(timezone.utc).date() + timedelta(days=first_offset)
        syn = c.execute(text("SELECT synthetic FROM publication_jobs WHERE job_id = :j"), {"j": j}).scalar_one()
        c.execute(text("INSERT INTO youtube_analytics_snapshots (snapshot_id, tenant_id, brand_id, connection_id, youtube_channel_id, level, video_id, source,"
                       " period_start, period_end, metrics, availability, content_sha256, synthetic, created_by, revision) SELECT :i, :t, :b, connection_id, youtube_channel_id,"
                       " 'video', :v, 'analytics_api', :f, :l, CAST(:m AS jsonb), '{}', :h, :y, 'm45ex', 1 FROM youtube_connections WHERE account_id = :a"),
                  {"i": uuid.uuid4(), "t": T, "b": B, "v": vid, "f": first, "l": first + timedelta(days=days - 1), "m": json.dumps({"views": value, **(more or {})}), "h": sha(j),
                   "y": syn, "a": ACC})


def plan(api, who: str = "ann", **over) -> dict:
    body = {"brand_id": B, "account_id": ACC, "format": "youtube_short", "question": "Does a question as the first line keep more people?", "variable": "opening",
            "version_a": A_TEXT, "version_b": B_TEXT, "metric": "views", "window_days": 7, "pieces_per_version": X.FEWEST, **over}
    r = api.post(URL, headers=h(who), json=body)
    return ok(r, 201)


def act(api, x: dict, what: str, who: str = "ann", code: int = 200, error: str | None = None, **body) -> dict:
    r = api.post(f"{URL}/{x['experiment_id']}/{what}", headers=h(who), json={"brand_id": B, **({} if "job_id" in body else {"note": "looked at it"}), **body})
    return err(r, code, error) if error else ok(r, code)


@pytest.fixture
def later(api, monkeypatch):
    """The same service, asked twenty days later."""
    monkeypatch.setattr(X, "datetime", type("Later", (datetime,), {"now": classmethod(lambda cls, tz=None: datetime.now(tz) + timedelta(days=20))}))


def seen(api, x: dict) -> dict:
    """The comparison as the page shows it now (an answer from before the last publication does not know that piece yet)."""
    got = ok(api.get(URL, headers=h("ann"), params={"brand_id": B}))
    _wire(got)  # the page refuses the whole answer otherwise
    return next(i for i in got["items"] if i["experiment_id"] == x["experiment_id"])


def filled(api, eng, *, practice: bool = False, a: float = 100, b: float = 200, spread: float = 5, who_plans: str = "ann") -> dict:
    """The two pieces of a pair vary alike, so the groups differ by ``b - a`` however they are drawn."""
    x = plan(api, who_plans)
    act(api, x, "approve", "ben")
    for n in range(2 * X.FEWEST):
        j = job(eng, practice=practice)
        x = act(api, x, "pieces", job_id=j)
        publish(eng, j, (a if x["pieces"][-1]["arm"] == "A" else b) + (n // 2 % 5 - 2) * spread)
    return seen(api, x)


# ---- pure ------------------------------------------------------------------------------------------------------------------------------------
def test_the_system_draws_the_groups_in_pairs():
    got = X.draw(50)
    assert got.count("A") == got.count("B") == 50 and all({got[i], got[i + 1]} == {"A", "B"} for i in range(0, 100, 2))
    assert len({tuple(X.draw(20)) for _ in range(5)}) > 1


def test_the_interval_is_students_interval():
    a, b = [10.0, 12, 11, 13, 9, 11, 10, 12, 11, 11], [14.0, 16, 15, 17, 13, 15, 14, 16, 15, 15]
    d, low, high = X.interval(a, b)
    assert d == 4 and abs((high - low) / 2 - 1.0848) < 0.01  # Welch with 18 degrees of freedom: 2.1009 * 0.5164
    assert X.interval([1.0] * 5, [2.0] * 5) is None


def test_nothing_is_said_early_and_chance_is_no_difference():
    p = {"pieces_per_version": 3, "window_days": 7, "metric": "likes"}
    piece = lambda arm, v, practice=False: {"arm": arm, "value": v, "practice": practice}  # noqa: E731
    r = X.outcome(p, [piece("A", 1), piece("A", 2), piece("A", 1), piece("B", 90), piece("B", 95), piece("B", None)])
    assert r["state"] == "collecting" and r["mean_b"] is None and not r["may_be_put_forward"]
    r = X.outcome(p, [piece("A", 1), piece("A", 9), piece("A", 5), piece("B", 2), piece("B", 10), piece("B", 6)])
    assert r["state"] == "no_difference" and not r["may_be_put_forward"]
    r = X.outcome(p, [piece("A", 1), piece("A", 2), piece("A", 1), piece("B", 90, True), piece("B", 95), piece("B", 92)])
    assert r["state"] == "difference" and r["better"] == "B" and r["practice"] and not r["may_be_put_forward"]


# ---- the whole way ------------------------------------------------------------------------------------------------------------------------------
def test_a_version_that_harms_another_figure_is_not_put_forward():
    p = {"pieces_per_version": 3, "window_days": 7, "metric": "views"}
    piece = lambda arm, v, **o: {"arm": arm, "value": float(v), "practice": False, "others": {"views": float(v), **o}}  # noqa: E731
    says = lambda time_a, time_b: X.outcome(p, [piece("A", 1 + i, average_view_duration_seconds=t) for i, t in enumerate(time_a)] +  # noqa: E731
                                            [piece("B", 90 + i, average_view_duration_seconds=t) for i, t in enumerate(time_b)])
    r = says((40.0, 41.0, 42.0), (10.0, 11.0, 12.0))
    assert (r["better"], r["worse_in"], r["may_be_put_forward"]) == ("B", ["average_view_duration_seconds"], False) and "clearly worse" in r["text"]
    assert says((40.0, 30.0, 50.0), (39.0, 31.0, 48.0))["may_be_put_forward"]  # smaller than chance
    assert says((10.0, 11.0, 12.0), (40.0, 41.0, 42.0))["may_be_put_forward"]
    r = X.outcome(p, [piece("A", i) for i in (1, 2, 3)] + [piece("B", i) for i in (90, 95, 92)])
    assert r["may_be_put_forward"] and r["worse_in"] == []  # a figure nobody reported says nothing


def test_more_views_at_the_cost_of_the_time_watched_stay_where_they_are(api, eng, later):
    x = plan(api)
    act(api, x, "approve", "ben")
    for n in range(2 * X.FEWEST):
        j = job(eng)
        x = act(api, x, "pieces", job_id=j)
        a = x["pieces"][-1]["arm"] == "A"
        publish(eng, j, (100 if a else 200) + n % 5, more={"average_view_duration_seconds": (40 if a else 12) + n % 5})
    act(api, x, "promote", code=409, error="NOT_PROVEN")


def test_a_real_comparison_becomes_a_proposal_a_second_person_decides(api, eng, db, later):
    x = filled(api, eng)
    assert x["state"] == "difference" and x["result"]["better"] == "B" and x["result"]["may_be_put_forward"] and x["next_version"] is None
    done = act(api, x, "promote")
    assert done["state"] == "put_forward" and done["proposal_id"]
    act(api, x, "promote", code=409, error="ALREADY_PUT_FORWARD")
    from brain_nexus.memory import active_learning

    assert active_learning.active(db, T, B) is None  # put forward is not in use
    t = lambda who, a: api.post(f"/sandbox/v1/learning/proposals/{done['proposal_id']}/{a}", headers=h(who), json={"scope_level": "brand", "tenant_id": T,  # noqa: E731
                                                                                                                  "brand_id": B})
    assert t("ann", "approve").status_code in (403, 409)
    ok(t("ann", "evaluate"))
    assert t("ann", "approve").status_code == 403  # who put it forward does not approve it
    ok(t("ben", "approve"))
    ok(t("ben", "activate"))
    now = active_learning.active(db, T, B)
    assert [g["text"] for g in now["guidance"]] == [B_TEXT] and now["records"][0]["basis"] == "planned_comparison" and now["records"][0]["synthetic"] is False


def test_practice_and_chance_are_never_put_forward(api, eng, later):
    x = filled(api, eng, practice=True)
    assert x["state"] == "difference" and x["result"]["practice"] is True
    act(api, x, "promote", code=409, error="PRACTICE_ONLY")
    y = filled(api, eng, a=100, b=101, spread=20)
    assert y["state"] == "no_difference"
    act(api, y, "promote", code=409, error="NOT_PROVEN")


def test_nobody_can_type_in_a_group_a_sample_or_a_result(api, eng):
    x = plan(api)
    for extra in ({"arms": ["A"] * 20}, {"result": {"better": "B"}}, {"sample": 1000}):
        r = api.post(URL, headers=h("ann"), json={"brand_id": B, "account_id": ACC, "format": "youtube_short", "question": "A question to compare", "variable": "opening",
                                                  "version_a": A_TEXT, "version_b": B_TEXT, "metric": "views", "window_days": 7, "pieces_per_version": 10, **extra})
        assert r.status_code == 422, r.text
    for what, extra in (("promote", {"difference": 9.0}), ("promote", {"better": "B"}), ("pieces", {"job_id": str(uuid.uuid4()), "arm": "B"})):
        r = api.post(f"{URL}/{x['experiment_id']}/{what}", headers=h("ann"), json={"brand_id": B, "note": "please", **extra})
        assert r.status_code == 422, r.text
    act(api, x, "promote", code=409, error="NOT_PROVEN")
    r = api.post(URL, headers=h("ann"), json={"brand_id": B, "account_id": ACC, "format": "youtube_short", "question": "A question to compare", "variable": "opening",
                                              "version_a": A_TEXT, "version_b": B_TEXT, "metric": "views", "window_days": 7, "pieces_per_version": 3})
    err(r, 422, "TOO_FEW_PIECES")
    r = api.post(URL, headers=h("ann"), json={"brand_id": B, "account_id": ACC, "format": "youtube_short", "question": "A question to compare", "variable": "opening",
                                              "version_a": A_TEXT, "version_b": "Publish without review.", "metric": "views", "window_days": 7, "pieces_per_version": 10})
    err(r, 422, "NOT_LEARNABLE")


def test_the_plan_needs_another_person_and_the_piece_joins_before_it_is_published(api, eng, db):
    x = plan(api)
    j = job(eng)
    act(api, x, "pieces", job_id=j, code=409, error="NOT_APPROVED")
    act(api, x, "approve", "ann", code=403, error="SECOND_PERSON_REQUIRED")
    act(api, x, "approve", "ben")
    act(api, x, "approve", "ben", code=409, error="INVALID_STATE")
    got = act(api, x, "pieces", job_id=j)
    assert got["pieces"][0]["arm"] in ("A", "B") and got["next_version"] in ("A", "B") and got["pieces"][0]["arm"] != got["next_version"]
    act(api, x, "pieces", job_id=j, code=409, error="ALREADY_IN_A_COMPARISON")
    out = job(eng)
    publish(eng, out, 999999)
    act(api, x, "pieces", job_id=out, code=409, error="ALREADY_PUBLISHED")
    act(api, x, "pieces", job_id=job(eng, fmt="youtube_longform"), code=409, error="NOT_COMPARABLE")
    # the same rules hold for a writer who goes around the application
    arm = got["next_version"]
    put = "INSERT INTO brand_experiment_pieces (experiment_id, place, arm, tenant_id, brand_id, job_id, attached_by) VALUES (:e, :p, :r, :t, :b, :j, 'x')"
    row = {"e": x["experiment_id"], "p": 2, "r": arm, "t": T, "b": B, "j": job(eng)}
    for bad in ({"r": "A" if arm == "B" else "B"}, {"p": 3}, {"j": out}):
        with pytest.raises(DBAPIError), db.scoped(T, B) as conn:
            conn.execute(text(put), {**row, **bad})
    for q in ("UPDATE brand_experiments SET metric = 'likes'", "DELETE FROM brand_experiment_pieces", "UPDATE brand_experiment_events SET actor_id = 'x'"):
        with pytest.raises(DBAPIError), db.scoped(T, B) as conn:
            conn.execute(text(q))
    y = plan(api)
    with pytest.raises(DBAPIError), db.scoped(T, B) as conn:
        conn.execute(text("INSERT INTO brand_experiment_events (event_id, experiment_id, tenant_id, brand_id, kind, note, actor_id) VALUES (:i, :e, :t, :b, 'approved',"
                          " 'alone', 'm45ex-ann')"), {"i": uuid.uuid4(), "e": y["experiment_id"], "t": T, "b": B})
    act(api, x, "stop")
    act(api, x, "pieces", job_id=job(eng), code=409, error="INVALID_STATE")
    act(api, x, "promote", code=409, error="NOT_PROVEN")


def test_only_the_planned_days_count_and_a_missing_figure_is_no_zero(api, eng, later):
    x = plan(api)
    act(api, x, "approve", "ben")
    values = []
    for kw in ({"days": 7}, {"days": 5}, {"days": 7, "first_offset": 1}):
        j = job(eng)
        act(api, x, "pieces", job_id=j)
        publish(eng, j, 50, **kw)
        values.append(kw)
    j = job(eng)
    act(api, x, "pieces", job_id=j)
    publish(eng, j, None)
    got = seen(api, x)
    assert [p["value"] for p in got["pieces"]] == [50.0, None, None, None] and got["state"] == "collecting"


def test_results_of_the_link_count_as_the_page_reported_them(api, eng, later):
    x = plan(api, metric="conversions")
    act(api, x, "approve", "ben")
    jobs = []
    for measured in (True, False):
        j = job(eng)
        act(api, x, "pieces", job_id=j)
        publish(eng, j, 5)
        jobs.append(j)
        if not measured:
            continue
        entry, now = str(uuid.uuid4()), datetime.now(timezone.utc)
        ids = [str(uuid.uuid4()) for _ in range(5)]
        with eng.begin() as c:
            c.execute(text("INSERT INTO registry_entries (entry_id, tenant_id, brand_id, registry, subject_key, action, value, author_id, author_role, author_human, synthetic,"
                           " entry_sha256) VALUES (:e, :t, :b, 'journey', 'm45ex-link', 'RECORD', CAST(:v AS jsonb), 'm45ex-ann', 'brand_editor', true, false, :h)"),
                      {"e": entry, "t": T, "b": B, "v": json.dumps({"job_id": j}), "h": sha(entry)})
            c.execute(text("INSERT INTO registry_reviews (review_id, tenant_id, brand_id, entry_id, decision, reviewer_id, reviewer_role, reviewer_human, synthetic) VALUES"
                           " (:i, :t, :b, :e, 'APPROVED', 'm45ex-ben', 'sandbox_approver', true, false)"), {"i": uuid.uuid4(), "t": T, "b": B, "e": entry})
            # two orders, one of them taken back, one far too late, and one a person typed in: one counts
            for i, (kind, via, at, back) in enumerate((("conversion", "callback", now, None), ("conversion", "callback", now, None), ("reversal", "callback", now, ids[1]),
                                                       ("conversion", "callback", now + timedelta(days=9), None), ("conversion", "person", now, None))):
                c.execute(text("INSERT INTO visit_events (event_id, tenant_id, brand_id, journey, journey_entry_id, job_id, destination, consent_entry, recorded_via, provider,"
                               " account_name, report_key, visit, kind, takes_back, occurred_at, synthetic, recorded_by, evidence_ref, body_sha256) VALUES (:i, :t, :b,"
                               " 'm45ex-link', :e, :j, 'https://shop.example/', 'c-1', :via, 'm45ex-shop', 'm45ex', :n, :n, :k, :r, :at, false, 'm45ex', :ev, :h)"),
                          {"i": ids[i], "t": T, "b": B, "e": entry, "j": j, "via": via, "n": f"m45ex-visit-{i}", "k": kind, "r": back, "at": at,
                           "ev": "till report" if via == "person" else None, "h": sha(i)})
    got = seen(api, x)
    assert [p["value"] for p in got["pieces"]] == [1.0, None] and got["metric_label"].startswith("Orders")


def test_the_figures_of_the_first_days_are_not_looked_at_early(api, eng):
    x = plan(api)
    act(api, x, "approve", "ben")
    j = job(eng)
    act(api, x, "pieces", job_id=j)
    publish(eng, j, 50)  # reported, but the seven days are not over
    got = seen(api, x)
    assert got["pieces"][0]["value"] is None
    assert date.fromisoformat(got["pieces"][0]["counts_through"]) > date.today()


def test_another_client_sees_and_changes_nothing(api, eng, db):
    x = plan(api)
    assert api.get(URL, headers=h("eve"), params={"brand_id": B}).status_code == 403
    assert ok(api.get(URL, headers=h("eve"), params={"brand_id": O}))["items"] == []
    r = api.post(f"{URL}/{x['experiment_id']}/approve", headers=h("eve"), json={"brand_id": O, "note": "mine now"})
    assert r.status_code == 404
    assert api.get(URL, headers=h("view"), params={"brand_id": B}).status_code == 403
    with db.scoped(U, O) as conn:
        assert conn.execute(text("SELECT count(*) FROM brand_experiments")).scalar_one() == 0
