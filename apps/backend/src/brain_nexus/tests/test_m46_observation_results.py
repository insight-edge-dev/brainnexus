"""Mission 46: what became of the approved observations: the time to the first request and to the approved piece, what came of it, and how
many led to a piece, by source. The observations, pieces, publications and figures are rows a test wrote; nothing was sent or published."""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import text

from brain_nexus.core import observation_results as OR
from brain_nexus.core.access_scope import READING, Reading
from brain_nexus.core.authz import DevTokenAuthenticator
from brain_nexus.tests import m45_content_support as S
from brain_nexus.tests.conftest import T1
from brain_nexus.tests.wire_rules import wire_errors

DAY = datetime(2026, 12, 20, 8, 0, tzinfo=UTC)
VIDEO = "m46seen0001"


def after(hours: float) -> datetime:
    return DAY + timedelta(hours=hours)


# ---- without a database --------------------------------------------------------------------------------------------------------------------
def test_a_time_that_was_not_measured_is_no_zero():
    assert OR.minutes(DAY, after(1.5)) == 90 and OR.minutes(DAY, DAY) == 0
    assert OR.minutes(None, DAY) is None and OR.minutes(DAY, None) is None and OR.minutes(after(1), DAY) is None
    assert OR.usual([None, 10, 30, None, 20]) == 20 and OR.usual([None]) is None and OR.usual([]) is None


def test_the_same_subject_is_one_until_it_ran_out():
    def found(hours, ends, items, title="New: Compounding", **kw):
        return {"topic": "compounding", "title": title, "source_items": items, "synthetic": False, "created_at": after(hours), "expires_at": after(ends), **kw}

    one, two = OR.episodes([found(200, 300, ["c"]), found(0, 48, ["a"]), found(24, 72, ["b"], synthetic=True)])
    assert (one["title"], one["confirmed_at"], one["ends"], one["items"], one["practice"]) == ("Compounding", DAY, after(72), {"a", "b"}, True)
    assert (two["confirmed_at"], two["items"], two["practice"]) == (after(200), {"c"}, False)


def test_a_brief_names_a_subject_only_where_it_speaks_about_it():
    said = [{"key": "trends", "content": {"topics": [{"topic": "a"}]}}, {"key": "opportunities", "content": {"items": [{"topic": "b"}]}},
            {"key": "competitor_moves", "content": [{"topics": [{"topic": "c"}]}]}, {"key": "data_gaps", "content": {"gaps": [{"topic": "d"}]}}]
    assert OR.names(said) == {"a", "b"} and OR.names(None) == set() and OR.names(["x", {"key": "trends", "content": None}]) == set()


# ---- over the API --------------------------------------------------------------------------------------------------------------------------
@pytest.fixture(scope="module")
def c(db, settings, tmp_path_factory, admin_engine):
    with S.app(db, settings, tmp_path_factory) as client:
        yield client
    with admin_engine.begin() as x:
        x.execute(text("SET LOCAL session_replication_role = replica"))
        for t in ("youtube_analytics_snapshots", "content_revisions", "knowledge_references", "client_content_requests"):
            x.execute(text(f"DELETE FROM {t} WHERE brand_id = :b"), {"b": S.A})
    S.wipe(admin_engine)


@pytest.fixture(autouse=True)
def nothing_before(c, admin_engine):
    """Every test begins with a brand without observations and pieces."""
    put(admin_engine, "UPDATE brain_executions SET objective = objective || '{\"test\": \"over\"}' WHERE brand_id = :b AND objective ->> 'kind' = 'production_run_b9c'", b=S.A)
    put(admin_engine, "UPDATE approvals SET decision = 'REJECTED' WHERE brand_id = :b AND author_id = 'agent:A06'", b=S.A)


def put(engine, sql: str, **a) -> None:
    with engine.begin() as x:
        x.execute(text("SET LOCAL session_replication_role = replica"))
        x.execute(text(sql), a)


def notice(engine, topic: str, *, places=("town-page", "local-paper"), at: datetime | None = DAY, synthetic=False, claim="The town market opens a new hall.") -> dict:
    """An observation two places confirmed and a second person approved at ``at``."""
    run = S.approved_news(engine)
    end = "2099-01-01T00:00:00.000Z"
    x = {"signal_id": "s:1", "source_id": places[0], "kind": "news_event", "topic": topic, "claim": claim, "observed_at": "2026-12-18T00:00:00.000Z", "expires_at": end,
         "synthetic": synthetic, "status": "CANDIDATE", "evidence": [{"evidence_ref": "e", "source_id": p, "stance": "supports"} for p in places[1:]]}
    o = {"signal_id": "s:1", "topic": topic, "expires_at": end, "synthetic": synthetic, "score": 0.9, "source_refs": []}
    put(engine, "UPDATE brain_executions SET objective = CAST(:o AS jsonb), result = CAST(:r AS jsonb) WHERE execution_id = CAST(:e AS uuid)", e=run,
        o=json.dumps({"research": {"workflow": "W03"}}),
        r=json.dumps({"sources": [{"source_id": p, "synthetic": synthetic, "ai_use": "allowed"} for p in places], "candidates": [x], "opportunities": [o]}))
    put(engine, "UPDATE approvals SET decided_at = :a WHERE approval_id = (SELECT approval_id FROM brain_executions WHERE execution_id = CAST(:e AS uuid))", a=at, e=run)
    return {"run_id": run, "signal_id": "s:1", "topic": topic, "make": "update", "expires_at": end}


def piece(engine, n: dict | None, began: float, approved: float | None = None, *, prop: str = S.PROP, decision="GO", **kw) -> dict:
    """A piece that was started from the observation, and what was decided about it."""
    p = S.finished(engine, prop=prop, **kw)
    put(engine, "UPDATE brain_executions SET created_at = :a, objective = objective || CAST(:o AS jsonb) WHERE execution_id = :e", a=after(began), e=p["run"],
        o=json.dumps({"from_signal": n} if n else {}))
    if approved is not None:
        put(engine, "UPDATE approvals SET decision = :d, approver_human = true, approver_id = 'm45c-approver', decided_at = :w WHERE approval_id = CAST(:a AS uuid)",
            d=decision, w=after(approved), a=p["approval"])
    return p


def look(c, who="maker", **kw) -> dict:
    v = S.call(c, who, "research/observations", **{"brand_id": S.A, **kw})
    assert wire_errors(v) == []
    return v


def of(v: dict, topic: str) -> dict:
    (x,) = [x for x in v["items"] if x["topic"] == topic]
    return x


def test_from_the_approval_to_the_request_the_piece_and_its_figures(c, admin_engine):
    n = notice(admin_engine, "A new market hall")
    x = of(look(c), "A new market hall")
    assert (x["how"], x["seen_by"], x["begun"], x["first_step_minutes"], x["piece_minutes"], x["pieces"]) == ("entered", ["local-paper", "town-page"], False, None, None, [])
    assert x["why_no_piece"] == OR.WHY["nothing"] and x["confirmed_at"].startswith("2026-12-20T08:00")

    put(admin_engine, "INSERT INTO client_content_requests (request_id, tenant_id, brand_id, topic, format, state, requested_by, requested_human, idempotency_key, request_sha256,"
                      " created_at) VALUES (:i, :t, :b, 'A new market hall', 'whatsapp', 'SUBMITTED', 'm45c-maker', true, :k, :h, :a)",
        i=uuid.uuid4(), t=T1, b=S.A, k=f"signal:{n['run_id']}:s:1:1", h="0" * 64, a=after(2))
    x = of(look(c), "A new market hall")
    assert (x["begun"], x["first_step_minutes"], x["piece_minutes"], x["why_no_piece"]) == (True, 120, None, OR.WHY["nothing"])

    p = piece(admin_engine, n, 3, pipeline="shorts")
    x = of(look(c), "A new market hall")
    assert (x["first_step_minutes"], x["piece_minutes"], x["why_no_piece"], [q["state"] for q in x["pieces"]]) == (120, None, OR.WHY["in_work"], ["in_work"])
    put(admin_engine, "UPDATE approvals SET decision = 'GO', approver_human = true, approver_id = 'm45c-approver', decided_at = :w WHERE approval_id = CAST(:a AS uuid)", w=after(5), a=p["approval"])
    x = of(look(c), "A new market hall")
    (q,) = x["pieces"]
    assert (x["piece_minutes"], x["why_no_piece"], q["content_id"], q["state"], q["results"], q["why"]) == (300, None, p["id"], "approved", [], OR.WHY["unpublished"])

    S.job(admin_engine, p, ref="m46seen0002", synthetic=True)
    assert of(look(c), "A new market hall")["pieces"][0]["why"] == OR.WHY["practice"]
    S.job(admin_engine, p, ref=VIDEO)
    assert of(look(c), "A new market hall")["pieces"][0]["why"] == OR.WHY["unread"]
    put(admin_engine, "INSERT INTO youtube_analytics_snapshots (snapshot_id, tenant_id, brand_id, connection_id, youtube_channel_id, level, video_id, source, period_start,"
                      " period_end, metrics, availability, content_sha256, synthetic, created_by, revision) VALUES (:i, :t, :b, :k, :ch, 'video', :v, 'analytics_api',"
                      " '2026-12-21', '2026-12-24', '{\"views\": 120}', '{}', :h, false, 'm45c', 1)",
        i=uuid.uuid4(), t=T1, b=S.A, k=uuid.UUID(int=7), ch="UC" + "m" * 22, v=VIDEO, h=hashlib.sha256(b"m46").hexdigest())
    q = of(look(c), "A new market hall")["pieces"][0]
    assert q["why"] is None and [(r["value"], r["platform"]) for r in q["results"]] == [(120.0, "youtube")]


def test_the_counts_of_a_source_keep_practice_apart_and_name_pieces_without_a_record(c, admin_engine):
    a, b, _, d = (notice(admin_engine, t) for t in ("First", "Second", "Third", "Fourth"))
    e = notice(admin_engine, "Practice", synthetic=True)
    piece(admin_engine, a, 1, 2)
    piece(admin_engine, b, 3, 6)
    piece(admin_engine, d, 1, 2, decision="REJECTED")
    piece(admin_engine, e, 1, 2)
    piece(admin_engine, None, 1, 2)  # approved, and nobody recorded where its subject came from
    v = look(c)
    s = {(x["source"], x["practice"]): x for x in v["sources"]}
    assert set(s) == {(p, y) for p in ("town-page", "local-paper") for y in (False, True)}
    x = s[("town-page", False)]
    assert (x["approved"], x["with_piece"], x["usual_step_minutes"], x["usual_piece_minutes"], x["read_every_minutes"], x["read_after_minutes"]) == (4, 2, 60, 240, None, None)
    assert (s[("town-page", True)]["approved"], s[("town-page", True)]["with_piece"]) == (1, 1)
    assert v["pieces_not_recorded"] == 1 and v["more"] == 0
    assert of(v, "Fourth")["why_no_piece"] == OR.WHY["refused"] and of(v, "Third")["why_no_piece"] == OR.WHY["nothing"]


def test_a_new_version_is_the_same_piece_and_a_missing_time_is_said(c, admin_engine):
    n, old = notice(admin_engine, "Corrected later"), notice(admin_engine, "Approved before times were kept", at=None)
    one, two = piece(admin_engine, n, 1, 2, decision="REJECTED"), piece(admin_engine, n, 3, 4)
    put(admin_engine, "INSERT INTO content_revisions (revision_id, tenant_id, brand_id, content_id, kind, source_run_id, source_version, new_run_id, requested_by,"
                      " requested_human) VALUES (:i, :t, :b, :c, 'regeneration', :o, 1, :n, 'm45c-maker', true)", i=uuid.uuid4(), t=T1, b=S.A, c=one["id"], o=one["run"], n=two["run"])
    piece(admin_engine, old, 1, 2)
    v = look(c)
    x, y = of(v, "Corrected later"), of(v, "Approved before times were kept")
    assert [(q["content_id"], q["state"]) for q in x["pieces"]] == [(one["id"], "approved")] and (x["first_step_minutes"], x["piece_minutes"]) == (60, 240)
    assert (y["confirmed_at"], y["begun"], y["first_step_minutes"], y["piece_minutes"], y["why_no_piece"]) == (None, True, None, None, None)
    assert v["items"][-1] == y and v["pieces_not_recorded"] == 0


def test_a_subject_the_signals_chose_is_counted_and_one_that_only_stood_beside_it_is_not(c, admin_engine):
    won, lost = notice(admin_engine, "Rye bread"), notice(admin_engine, "Wheat bread")
    p = piece(admin_engine, None, 1, 2)
    put(admin_engine, "UPDATE brain_executions SET result = jsonb_set(result, '{stages}', (SELECT jsonb_agg(CASE WHEN s ->> 'key' = 'topic_selection' THEN s || CAST(:v AS jsonb)"
                      " ELSE s END) FROM jsonb_array_elements(result -> 'stages') s)) WHERE execution_id = :e", e=p["run"],
        v=json.dumps({"evidence": {"topic_choice": {"selected": {"topic": "Rye bread", "signals": [{"topic": "Rye bread", "run_id": won["run_id"]}]}}}}))
    for n in (won, lost):
        put(admin_engine, "INSERT INTO knowledge_references (tenant_id, brand_id, execution_id, step_id, usage, purpose, level, item_ref, item_id, claim_support, synthetic,"
                          " composer_version) VALUES (:t, :b, :e, 'topic_selection', 'provided', 'approved_signal', 'brand', :r, :i, false, false, 'v1')",
            t=T1, b=S.A, e=p["run"], r=f"signal:{n['run_id']}:x", i=n["run_id"])
    v = look(c)
    assert [q["content_id"] for q in of(v, "Rye bread")["pieces"]] == [p["id"]] and of(v, "Rye bread")["piece_minutes"] == 120
    assert of(v, "Wheat bread")["pieces"] == [] and v["pieces_not_recorded"] == 0


def test_an_approval_that_was_taken_back_and_personal_details_are_not_shown(c, admin_engine):
    n = notice(admin_engine, "No longer approved")
    put(admin_engine, "UPDATE approvals SET decision = 'REVOKED' WHERE approval_id = (SELECT approval_id FROM brain_executions WHERE execution_id = CAST(:e AS uuid))", e=n["run_id"])
    notice(admin_engine, "Asked by maria@example.org", claim="Write to maria@example.org")
    notice(admin_engine, "Buy gold now", claim="BUY XAUUSD @ 2400")
    v = look(c)
    assert [x["topic"] for x in v["items"]] == ["An entry with personal details"] and "maria" not in json.dumps(v)


def test_nobody_sees_more_than_their_right(c, db, settings, admin_engine):
    n = notice(admin_engine, "A hall for everybody")
    mine, other = piece(admin_engine, n, 2, 3), piece(admin_engine, n, 1, 2, prop=S.PROP2, title="Only for the other page")
    whole = of(look(c), "A hall for everybody")
    assert {q["content_id"] for q in whole["pieces"]} == {mine["id"], other["id"]} and whole["first_step_minutes"] == 60 and look(c)["limited"] is False
    assert of(look(c, "padmin", tenant_id=T1), "A hall for everybody")["pieces"] == whole["pieces"]  # a Super Admin reads the same

    v = look(c, "mate")  # limited to one property: neither the piece of the other one nor its time
    x = of(v, "A hall for everybody")
    assert v["limited"] is True and [q["content_id"] for q in x["pieces"]] == [mine["id"]] and (x["first_step_minutes"], x["piece_minutes"]) == (120, 180)
    assert other["id"] not in json.dumps(v) and "Only for the other page" not in json.dumps(v)

    p = DevTokenAuthenticator({S.TOK["maker"]: {"brand_id": None, "property_id": None, "human": True, **S.SPECS["maker"]}}).authenticate(f"Bearer {S.TOK['maker']}")
    tok = READING.set(Reading(frozenset(), frozenset({S.PROP}), frozenset({S.A})))  # the same through a grant for one property
    try:
        v = OR.ObservationResults(db, settings).view(p, T1, S.A)
    finally:
        READING.reset(tok)
    assert v["limited"] is True and other["id"] not in json.dumps(v) and "Only for the other page" not in json.dumps(v)

    for who in ("neighbour", "stranger"):
        S.call(c, who, "research/observations", code=403, error="SCOPE_DENIED", brand_id=S.A)
    assert S.call(c, "neighbour", "research/observations", brand_id=S.B2)["items"] == []
    assert c.get("/sandbox/v1/research/observations", headers={"Authorization": f"Bearer {S.TOK['viewer']}"}, params={"brand_id": S.A}).status_code == 403
