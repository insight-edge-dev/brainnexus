"""Registered pages, journeys and sources, and conversions that count once (Mission 45), over the API and the database.

The pieces are rows in the throwaway database: one "delivered" by the stand-in, one written as if a person had posted it. The
key of the source is made here; no website exists and nothing leaves the process.
"""

from __future__ import annotations

import json
import secrets
import time
import uuid
from datetime import date, datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.app import create_app
from brain_nexus.core.authz import DevTokenAuthenticator
from brain_nexus.publishing import destinations as D
from brain_nexus.publishing.conversions import signature
from brain_nexus.tests.conftest import T1, TOKEN_TABLE
from brain_nexus.tests.m44_support import drop_m45_conversions

B, B2 = "brand-m45-conv", "brand-m45-conv-2"
NAMES = {"ed": (["brand_editor", "publisher"], B, True), "ap": (["sandbox_approver"], B, True), "bot": (["brand_editor"], B, False),
         "client": (["client_viewer"], B, True), "ed2": (["brand_editor", "publisher"], B2, True), "ap2": (["sandbox_approver"], B2, True)}
TOKENS = {n: secrets.token_urlsafe(32) for n in NAMES}
TABLE = {**TOKEN_TABLE, **{TOKENS[n]: {"actor_id": f"actor-m45c-{n}", "roles": r, "tenant_id": T1, "brand_id": b, "human": h}
                           for n, (r, b, h) in NAMES.items()}}
PAGE, KEY_REF, KEY = "https://shop.example/course", "BN_CALLBACK_KEY_M45_TEST", "k" * 40
NOW = lambda: datetime.now(timezone.utc)  # noqa: E731


def H(name):
    return {"Authorization": f"Bearer {TOKENS[name]}", "Idempotency-Key": f"m45c-{uuid.uuid4()}"}


@pytest.fixture(scope="module")
def http(db, settings, admin_engine):
    with admin_engine.begin() as c:
        for b in (B, B2):
            c.execute(text("INSERT INTO brands VALUES (:b, :t, 'Brand M45 conversions') ON CONFLICT DO NOTHING"), {"b": b, "t": T1})
    mp = pytest.MonkeyPatch()
    mp.setenv(KEY_REF, KEY)
    yield TestClient(create_app(settings=settings, db=db, authn=DevTokenAuthenticator(TABLE)), raise_server_exceptions=False)
    mp.undo()
    drop_m45_conversions(admin_engine)


def entry(http, registry, subject, value=None, *, brand="", approve=True, action="RECORD", code=201):
    r = http.post(f"/sandbox/v1/registries/{registry}/entries", headers=H("ed" + brand),
                  json={"subject_key": subject, "action": action, "value": value or {}})
    assert r.status_code == code, r.text
    if code != 201 or action == "REVOKE" or not approve:
        return r.json()
    ok = http.post(f"/sandbox/v1/registries/{registry}/entries/{r.json()['entry_id']}/review", headers=H("ap" + brand), json={"decision": "approve"})
    assert ok.status_code == 201 and ok.json()["status"] == "ACTIVE", ok.text
    return ok.json()


def waits_for_another(http, path, entry_id):
    """Mission 46: every answer that shows a waiting entry says who may check it: the approver, not the one who wrote it."""
    def find(x):
        if isinstance(x, dict):
            return x if x.get("entry_id") == entry_id else next((f for v in x.values() if (f := find(v))), None)
        return next((f for v in x if (f := find(v))), None) if isinstance(x, list) else None

    got = {n: find(http.get(f"/sandbox/v1/{path}", headers=H(n)).json()) for n in ("ed", "ap")}
    assert {n: (g["may_decide"], g["why_not"]) for n, g in got.items()} == {"ed": (False, "ROLE"), "ap": (True, None)}


def piece(admin_engine, *, real, words=f"Read more: {PAGE}?utm_source=whatsapp", brand=B, state="PUBLISHED") -> str:
    acc, job = f"m45c-{uuid.uuid4().hex[:8]}", uuid.uuid4()
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("INSERT INTO social_accounts (account_id, tenant_id, brand_id, platform, handle, display_name, created_by) VALUES"
                       " (:a, :t, :b, 'whatsapp', :a, :a, 'test')"), {"a": acc, "t": T1, "b": brand})
        c.execute(text(
            "INSERT INTO publication_jobs (job_id, tenant_id, brand_id, platform, account_id, idempotency_key, billable_key, request_sha256,"
            " asset_sha256, content_version, format, content, state, platform_ref, receipt, automated, synthetic, created_by) VALUES (:j, :t, :b,"
            " 'whatsapp', :a, :k, :h, :h, :h, 1, 'channel_update', CAST(:c AS jsonb), :s, 'ref', CAST(:r AS jsonb), false, :syn, 'test')"),
            {"j": job, "t": T1, "b": brand, "a": acc, "k": f"m45c-{job}", "h": uuid.uuid4().hex * 2, "c": json.dumps({"text": words}),
             "s": state, "r": json.dumps({"synthetic": not real}), "syn": not real})
        c.execute(text("INSERT INTO publication_job_events (tenant_id, brand_id, job_id, event, state, actor_id, created_at) VALUES (:t, :b,"
                       " :j, 'published', :s, 'test', now() - interval '2 days')"), {"t": T1, "b": brand, "j": job, "s": state})
    return str(job)


@pytest.fixture(scope="module")
def ready(http, admin_engine):
    """One approved page, consent and source, and a journey from a real and one from a practice piece."""
    entry(http, "destination", PAGE, {"regulated": False})
    entry(http, "consent", "website-visitors", {"basis": "consent banner", "purpose": "measuring results"})
    entry(http, "callback_source", "shop-site", {"provider": "own-website", "provider_account": "shop.example", "destination": PAGE, "key_ref": KEY_REF})
    out = {}
    for name, real in (("course-real", True), ("course-practice", False)):
        out[name] = piece(admin_engine, real=real)
        entry(http, "journey", name, journey(out[name]))
    return out


def journey(job, **change):
    return {"name": "Course page", "job_id": job, "destination": PAGE, "source": "shop-site", "consent": "website-visitors",
            "expires_on": (date.today() + timedelta(days=30)).isoformat(), **change}


def visit() -> str:
    return "v" + uuid.uuid4().hex[:12]


def send(http, body, *, source="shop-site", key=KEY, ts=None, brand=B, sig=None, raw=None):
    raw = raw if raw is not None else json.dumps(body).encode()
    ts = str(ts or int(time.time()))
    return http.post(f"/sandbox/v1/webhooks/conversions/{T1}/{brand}/{source}", content=raw,
                     headers={"x-bn-timestamp": ts, "x-bn-signature": sig or signature(raw, ts, key)})


def event(j="course-real", v=None, kind="click", at=None, reverses=None, **kw):
    return {"event_id": f"e-{uuid.uuid4().hex}", "journey": j, "visit": v or visit(), "kind": kind,
            "occurred_at": (at or NOW() - timedelta(minutes=1)).isoformat(), "reverses": reverses, **kw}


def lost(**kw):
    """A result of which the source knows no piece."""
    return {**event(kind="conversion"), "journey": None, "visit": None, **kw}


def report(http, name="ed"):
    r = http.get("/sandbox/v1/conversions", headers=H(name))
    assert r.status_code == 200, r.text
    return r.json()


def totals(http):
    return {x["how"]: (x["clicks"], x["conversions"], x["taken_back"]) for x in report(http)["totals"]}


# ---- counting --------------------------------------------------------------------------------------------------------
def test_one_visit_counts_once_and_a_reversal_takes_back(http, ready):
    before, v = totals(http)["reported"], visit()
    click, sale = event(v=v), event(v=v, kind="conversion", at=NOW() - timedelta(seconds=30))
    assert send(http, sale).json()["error_code"] == "ORDER"  # no result without its click
    assert send(http, click).json() | {"event_id": ""} == {"event_id": "", "kind": "click", "counted": True, "duplicate": False, "practice": False, "origin": "known"}
    assert send(http, sale).json()["counted"] is True
    again = send(http, sale)
    assert again.status_code == 200 and (again.json()["counted"], again.json()["duplicate"]) == (False, True)
    assert send(http, {**sale, "occurred_at": NOW().isoformat()}).json()["error_code"] == "EVENT_CONFLICT"
    assert send(http, event(v=v, kind="conversion")).json()["error_code"] == "ALREADY_COUNTED"  # another key, the same visit
    c, k, back = before
    assert totals(http)["reported"] == (c + 1, k + 1, back)
    assert send(http, event(v=v, kind="reversal", at=NOW(), reverses="e-other")).json()["error_code"] == "ORDER"
    undo = event(v=v, kind="reversal", at=NOW(), reverses=sale["event_id"])
    assert send(http, undo).json()["counted"] is True and send(http, undo).json()["duplicate"] is True
    assert totals(http)["reported"] == (c + 1, k, back + 1)


def test_practice_and_hand_records_stay_apart(http, ready):
    before = totals(http)
    assert send(http, event("course-practice")).json()["practice"] is True
    body = {"journey": "course-real", "visit": visit(), "kind": "click", "occurred_at": (NOW() - timedelta(hours=1)).isoformat(),
            "evidence_ref": "shop export, week 52"}
    r = http.post("/sandbox/v1/conversions/events", headers=H("ed"), json=body)
    assert r.status_code == 200 and r.json()["counted"] is True, r.text
    assert http.post("/sandbox/v1/conversions/events", headers=H("ed"), json=body).json()["duplicate"] is True
    mixed = send(http, event(v=body["visit"], kind="conversion", at=NOW()))
    assert mixed.json()["error_code"] == "MIXED_SOURCES"
    after = totals(http)
    assert after["reported"] == before["reported"] and after["practice"][0] == before["practice"][0] + 1
    assert after["by_hand"][0] == before["by_hand"][0] + 1
    got = report(http)
    by = {j["journey"]: j["practice"] for j in got["journeys"]}
    assert "forecast" not in got and (by["course-real"], by["course-practice"]) == (False, True)
    assert KEY not in json.dumps(got) and got["sources"][0]["key_present"] is True


# ---- the attribution report reads what is stored (W17) ---------------------------------------------------------------
def test_the_attribution_report_reads_the_stored_results_itself(http, ready, admin_engine, monkeypatch):
    from brain_nexus.publishing import stored_results as SR

    entry(http, "journey", "report-real", journey(piece(admin_engine, real=True)))
    entry(http, "journey", "report-practice", journey(piece(admin_engine, real=False)))
    ago = lambda s: NOW() - timedelta(seconds=s)  # noqa: E731
    kept, undone, tried = visit(), visit(), visit()
    for v, j in ((kept, "report-real"), (undone, "report-real"), (tried, "report-practice")):
        sale = event(j, v, kind="conversion", at=ago(30))
        assert send(http, event(j, v)).json()["counted"] and send(http, sale).json()["counted"]
        if v == undone:
            assert send(http, event(j, v, kind="reversal", at=ago(10), reverses=sale["event_id"])).json()["counted"]
    by_hand = {"journey": "report-real", "visit": visit(), "kind": "click", "occurred_at": ago(3600).isoformat(), "evidence_ref": "shop export, week 52"}
    assert http.post("/sandbox/v1/conversions/events", headers=H("ed"), json=by_hand).json()["counted"]

    ms = lambda d: (NOW() + timedelta(days=d)).strftime("%Y-%m-%dT00:00:00.000Z")  # noqa: E731
    url, ask = "/sandbox/v1/analytics/attribution", {"window_start_at": ms(-3), "window_end_at": ms(1), "from_records": True}

    def run(name="ed", code=202, **over):
        r = http.post(url, headers=H(name), json={**ask, **over})
        assert r.status_code == code, r.text
        return r.json()

    def funnels(out):
        return {(f["link_tag"], f["evidence_class"]): f["counts"] for f in out["report"]["funnels"] if f["link_tag"].startswith("report-")}

    got = run()
    assert (got["status"], got["from_records"], got["applied"]) == ("AWAITING_APPROVAL", True, False), got
    n = lambda c, o: {"click": c, "qualified_visit": 0, "verified_outcome": o}  # noqa: E731
    want = {("report-real", "recorded"): n(2, 1), ("report-real", "manual"): n(1, 0), ("report-practice", "synthetic"): n(1, 1)}
    assert funnels(got) == want  # signed, by hand and practice stay apart, and what was taken back is no result
    mine = {c["link_tag"]: c["confidence"] for c in got["report"]["attribution"] if c["link_tag"].startswith("report-")}
    assert mine == {"report-real": "low", "report-practice": "none_synthetic"}
    assert kept not in json.dumps(got) and tried not in json.dumps(got)  # the report knows the journey, never the visit
    assert funnels(run()) == want  # a second report of the same time is neither empty nor counts anything twice

    typed = {"event_id": "x1", "kind": "click", "occurred_at": ms(0), "source": "manual_evidence", "evidence_ref": "typed", "consent": "granted"}
    assert run(events=[typed], code=422)["error_code"] == "VALIDATION_FAILED"
    assert run(from_records=False, events=[{**typed, "source": "signed_report"}], code=422)["error_code"] == "VALIDATION_FAILED"
    assert run(window_start_at="2026-13-41T00:00:00.000Z", code=422)["error_code"] == "VALIDATION_FAILED"
    assert run("ap", 403)["error_code"] == "FORBIDDEN" and run("ed2", 403, brand_id=B)["error_code"] == "SCOPE_DENIED"
    other = run("ed2")  # the other brand has nothing stored: said, not invented
    assert other["status"] == "HELD" and "report-" not in json.dumps(other["report"] or {})
    monkeypatch.setattr(SR, "MOST", 2)
    assert run(code=422)["error_code"] == "PERIOD_TOO_LARGE"


# ---- who may report --------------------------------------------------------------------------------------------------
def test_only_a_fresh_exact_signature_of_a_registered_source_counts(http, ready):
    e, raw, old = event(), None, int(time.time()) - 900
    raw = json.dumps(e).encode()
    for kw, status, code in (({"key": "x" * 40}, 401, "CALLBACK_NOT_ACCEPTED"), ({"source": "nobody"}, 401, "CALLBACK_NOT_ACCEPTED"),
                             ({"brand": B2}, 401, "CALLBACK_NOT_ACCEPTED"), ({"sig": "zz"}, 401, "CALLBACK_NOT_ACCEPTED"),
                             ({"sig": signature(raw + b" ", str(int(time.time())), KEY)}, 401, "CALLBACK_NOT_ACCEPTED"),
                             ({"ts": old}, 401, "CALLBACK_TOO_OLD")):
        r = send(http, e, raw=raw, **kw)
        assert (r.status_code, r.json()["error_code"]) == (status, code), kw
    assert send(http, None, raw=b"x" * 5000).status_code == 413
    assert send(http, None, raw=b"not json").json()["error_code"] == "EVENT_INVALID"
    assert send(http, {**e, "email": "a@example.com"}).json()["error_code"] == "EVENT_INVALID"  # nothing about a person fits in


def test_without_its_key_the_server_accepts_nothing(http, ready, monkeypatch):
    for value in ("", "short"):
        monkeypatch.setenv(KEY_REF, value)
        r = send(http, event(), key=value or "x")
        assert (r.status_code, r.json()["error_code"]) == (503, "CALLBACK_KEY_NOT_CONFIGURED")
        assert report(http)["sources"][0]["key_present"] is False


@pytest.mark.parametrize(("change", "code"), [
    ({"visit": "98765432101"}, "EVENT_INVALID"), ({"visit": "a@b.example"}, "EVENT_INVALID"), ({"kind": "purchase"}, "EVENT_INVALID"),
    ({"reverses": "e-1"}, "EVENT_INVALID"), ({"journey": "unknown-one"}, "JOURNEY_NOT_REGISTERED"),
    ({"occurred_at": (datetime.now(timezone.utc) - timedelta(days=5)).isoformat()}, "EVENT_TIME"),
    ({"occurred_at": (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()}, "EVENT_TIME")])
def test_an_event_that_does_not_fit_is_refused(http, ready, change, code):
    before = totals(http)
    assert send(http, {**event(), **change}).json()["error_code"] == code and totals(http) == before


def test_people_record_and_clients_and_programs_do_not(http, ready):
    body = {"journey": "course-real", "visit": visit(), "kind": "click", "occurred_at": NOW().isoformat(), "evidence_ref": "shop export"}
    for name in ("bot", "client", "ap"):
        assert http.post("/sandbox/v1/conversions/events", headers=H(name), json=body).status_code == 403, name
    assert http.get("/sandbox/v1/conversions", headers=H("client")).status_code == 403
    for ref in ("mail of a@example.com", "caller 9876543210"):
        r = http.post("/sandbox/v1/conversions/events", headers=H("ed"), json={**body, "evidence_ref": ref})
        assert r.json()["error_code"] == "PERSONAL_DATA"


def test_another_brand_sees_and_counts_nothing(http, ready, db):
    assert report(http, "ed2")["journeys"] == [] and all(x["clicks"] == 0 for x in report(http, "ed2")["totals"])
    assert http.get(f"/sandbox/v1/conversions?brand_id={B}", headers=H("ed2")).status_code == 403
    body = {"journey": "course-real", "visit": visit(), "kind": "click", "occurred_at": NOW().isoformat(), "evidence_ref": "shop export"}
    assert http.post("/sandbox/v1/conversions/events", headers=H("ed2"), json=body).json()["error_code"] == "JOURNEY_NOT_REGISTERED"
    # one account at a provider belongs to one brand of the installation
    entry(http, "destination", PAGE, {"regulated": False}, brand="2")
    r = entry(http, "callback_source", "stolen", {"provider": "own-website", "provider_account": "shop.example", "destination": PAGE,
                                                 "key_ref": KEY_REF}, brand="2", code=409)
    assert r["error_code"] == "ACCOUNT_OF_ANOTHER_BRAND"
    with db.scoped(T1, B2) as conn:
        assert conn.execute(text("SELECT count(*) FROM visit_events")).scalar() == 0
        assert conn.execute(text("SELECT count(*) FROM measured_accounts WHERE account_name='shop.example'")).scalar() == 0


def test_the_database_itself_keeps_events(http, ready, db, admin_engine):
    send(http, event())
    send(http, lost())
    for sql in ("UPDATE visit_events SET kind='click'", "DELETE FROM visit_events", "UPDATE unknown_results SET reported_as=NULL",
                "DELETE FROM unknown_results"):
        with pytest.raises(DBAPIError), db.scoped(T1, B) as conn:
            conn.execute(text(sql))
        with pytest.raises(DBAPIError), admin_engine.begin() as c:
            c.execute(text(sql))


# ---- registering -----------------------------------------------------------------------------------------------------
def test_a_journey_needs_all_its_parts(http, ready, admin_engine):
    job = ready["course-real"]
    for change, code in (({"job_id": str(uuid.uuid4())}, "PIECE_NOT_FOUND"), ({"job_id": piece(admin_engine, real=True, state="HELD")}, "PIECE_NOT_PUBLISHED"),
                         ({"job_id": piece(admin_engine, real=True, words="No link")}, "LINK_NOT_IN_PIECE"),
                         ({"job_id": piece(admin_engine, real=True, brand=B2)}, "PIECE_NOT_FOUND"),
                         ({"destination": "https://shop.example/other"}, "DESTINATION_NOT_REGISTERED"), ({"consent": "nobody"}, "CONSENT_MISSING"),
                         ({"source": "nobody"}, "SOURCE_NOT_REGISTERED"), ({"expires_on": "2026-01-01"}, "JOURNEY_EXPIRED")):
        assert entry(http, "journey", "course-new", journey(job, **change), code=409)["error_code"] == code, change
    for bad in ({"expires_on": "soon"}, {"extra": 1}, {"job_id": "x"}, {"name": ""}):
        assert entry(http, "journey", "course-new", journey(job, **bad), code=422)["error_code"] == "VALIDATION_FAILED"
    for ref in ("AWS_SECRET", "BN_CALLBACK_KEY_", KEY):  # the name of a key of this kind, never another one and never the key
        v = {"provider": "own-website", "provider_account": "x", "destination": PAGE, "key_ref": ref}
        assert entry(http, "callback_source", "other", v, code=422)["error_code"] == "VALIDATION_FAILED"
    waiting = entry(http, "journey", "course-waiting", journey(job), approve=False)
    assert waiting["status"] == "PENDING_REVIEW" and send(http, event("course-waiting")).json()["error_code"] == "JOURNEY_NOT_REGISTERED"
    own = http.post(f"/sandbox/v1/registries/journey/entries/{waiting['entry_id']}/review", headers=H("ed"), json={"decision": "approve"})
    assert own.status_code == 403


def test_what_is_withdrawn_stops_the_count_at_once_and_history_stays(http, ready, admin_engine):
    job = piece(admin_engine, real=True)
    entry(http, "journey", "course-short", journey(job, source=None))
    body = {"journey": "course-short", "visit": visit(), "kind": "click", "occurred_at": NOW().isoformat(), "evidence_ref": "shop export"}
    assert http.post("/sandbox/v1/conversions/events", headers=H("ed"), json=body).json()["counted"] is True
    assert send(http, event("course-short")).json()["error_code"] == "SOURCE_OF_ANOTHER_JOURNEY"
    entry(http, "consent", "website-visitors", action="REVOKE")
    try:
        assert send(http, event()).json()["error_code"] == "CONSENT_MISSING"
        assert "consent" in next(j for j in report(http)["journeys"] if j["journey"] == "course-real")["stopped"]
    finally:
        entry(http, "consent", "website-visitors", {"basis": "consent banner", "purpose": "measuring results"})
    entry(http, "journey", "course-short", action="REVOKE")
    assert http.post("/sandbox/v1/conversions/events", headers=H("ed"), json={**body, "visit": visit()}).json()["error_code"] == "JOURNEY_NOT_REGISTERED"
    gone = next(j for j in report(http)["journeys"] if j["journey"] == "course-short")
    assert gone["stopped"] and gone["figures"][0]["clicks"] == 1


def test_the_choices_are_the_published_pieces_with_registered_links(http, ready, admin_engine):
    unlinked = piece(admin_engine, real=True, words="See https://unknown.example/page")
    got = http.get("/sandbox/v1/conversions/choices", headers=H("ed")).json()
    ids = {p["job_id"]: p for p in got["pieces"]}
    assert ids[ready["course-real"]]["destinations"] == [PAGE] and ids[ready["course-practice"]]["practice"] is True and unlinked not in ids
    assert got["consents"] == ["website-visitors"] and {"source": "shop-site", "destination": PAGE} in got["sources"]


# ---- after the end of a journey only a reversal ----------------------------------------------------------------------
@pytest.mark.parametrize("ended", ["consent", "journey", "callback_source", "expired"])
def test_after_the_end_only_a_counted_result_is_taken_back(http, ready, admin_engine, ended):
    name, src = f"late-{ended.replace('_', '-')}", f"site-{ended.replace('_', '-')}"
    page = {"provider": "own-website", "provider_account": f"{src}.example", "destination": PAGE, "key_ref": KEY_REF}
    entry(http, "callback_source", src, page)
    entry(http, "callback_source", f"{src}-b", {**page, "provider_account": f"{src}-b.example"})
    job = piece(admin_engine, real=True)
    entry(http, "journey", name, journey(job, source=src))
    v, w = visit(), visit()
    sale, sale2 = event(name, v, "conversion", NOW()), event(name, w, "conversion", NOW())
    for e in (event(name, v), event(name, w), sale, sale2):
        assert send(http, e, source=src).json()["counted"] is True
    if ended == "expired":  # the last day passed
        with admin_engine.begin() as c:
            c.execute(text("SET LOCAL session_replication_role = replica"))
            c.execute(text("UPDATE registry_entries SET value = value || '{\"expires_on\": \"2026-01-01\"}' WHERE subject_key=:n"), {"n": name})
    else:
        entry(http, ended, {"consent": "website-visitors", "journey": name, "callback_source": src}[ended], action="REVOKE")
    try:
        before = totals(http)["reported"]
        known = event(name, v, "click")  # a new event of a known visit, a new visit, and a new result: all refused
        for e in (known, event(name), event(name, visit(), "conversion")):
            assert send(http, e, source=src).status_code in (404, 409), e
        for bad, code in ((event(name, visit(), "reversal", NOW(), sale["event_id"]), "ORDER"), (event(name, v, "reversal", NOW(), "e-none"), "ORDER"),
                          (event("course-real", v, "reversal", NOW(), sale["event_id"]), "ORDER")):
            assert send(http, bad, source=src).json()["error_code"] == code
        undo = event(name, v, "reversal", NOW(), sale["event_id"])
        assert send(http, undo, source=src, key="x" * 40).status_code == 401  # the signature is still needed
        assert send(http, {**undo, "event_id": "e-b"}, source=f"{src}-b").json()["error_code"] == "SOURCE_OF_ANOTHER_JOURNEY"
        first, again = send(http, undo, source=src).json(), send(http, undo, source=src).json()
        assert (first["counted"], again["counted"], again["duplicate"]) == (True, False, True)
        assert send(http, {**undo, "event_id": "e-c"}, source=src).json()["error_code"] == "ALREADY_COUNTED"
        c_, k, back = before
        assert totals(http)["reported"] == (c_, k - 1, back + 1)  # it can only lower a figure, once
    finally:
        if ended == "consent":
            entry(http, "consent", "website-visitors", {"basis": "consent banner", "purpose": "measuring results"})


def test_a_source_that_was_never_approved_takes_nothing_back(http, ready):
    entry(http, "callback_source", "never-approved", {"provider": "own-website", "provider_account": "never.example", "destination": PAGE, "key_ref": KEY_REF},
          approve=False)
    r = send(http, event("course-real", visit(), "reversal", NOW(), "e-1"), source="never-approved")
    assert (r.status_code, r.json()["error_code"]) == (401, "CALLBACK_NOT_ACCEPTED")


def test_a_publication_whose_receipt_ran_out_counts_nothing_new(http, ready, admin_engine):
    job = piece(admin_engine, real=True)
    entry(http, "journey", "receipt-end", journey(job))
    assert send(http, event("receipt-end")).json()["counted"] is True
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("UPDATE publication_jobs SET receipt = receipt || '{\"expires_at\": \"2026-01-01T00:00:00Z\"}' WHERE job_id=:j"), {"j": job})
    assert send(http, event("receipt-end")).json()["error_code"] == "RECEIPT_EXPIRED"


# ---- links -----------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(("words", "found"), [
    ("See https://Shop.example/a/?utm_source=x&b=1.", ["https://shop.example/a?b=1"]), ("(www.shop.in/)", ["https://www.shop.in"]),
    ("visit shop.in, or a.co.in/x", ["https://shop.in", "https://a.co.in/x"]), ("write to a@example.com", []), ("stocks.In the end, Rs.500, e.g. this", []),
    ("http://shop.com", ["http://shop.com"]), ("https://example.com@evil.example/a", ["https://example.com@evil.example/a"]), ("no link", [])])
def test_every_link_of_a_text_is_found(words, found):
    assert [D.norm(x) for x in D.links({"text": [words], "n": 3})] == found


def test_only_the_registered_page_itself_is_known(http, ready, db):
    with db.scoped(T1) as conn:  # also without the brand in the claim, as the engine calls it
        ask = [PAGE, PAGE + "/?utm_medium=x", PAGE + "?id=2", "https://shop.example", "http://shop.example/course", "https://shop.example@evil.example/course"]
        assert D.unregistered(conn, T1, B, ask) == ask[2:]
        assert D.unregistered(conn, T1, "brand-nobody", [PAGE]) == [PAGE]


# ---- what an entry is used by ------------------------------------------------------------------------------------------
def test_an_entry_says_what_uses_it_and_only_for_its_own_brand(http, ready, admin_engine):
    page = "https://shop.example/used-by"
    entry(http, "destination", page, {"regulated": False})
    entry(http, "destination", page, {"regulated": False}, brand="2")

    def used(registry, subject, brand=""):
        r = http.get(f"/sandbox/v1/registries/{registry}/entries", headers=H("ed" + brand), params={"subject_key": subject})
        assert r.status_code == 200, r.text
        return [x["used_by"] for x in r.json()["items"]]

    none = {"published": 0, "waiting": 0, "journeys": 0, "sources": 0}
    assert used("destination", page) == [none]
    words = f"Read more: {page}/?utm_source=x"
    real = piece(admin_engine, real=True, words=words)
    piece(admin_engine, real=False, words=words)  # practice: no publication
    piece(admin_engine, real=True, words=words, state="PENDING")
    piece(admin_engine, real=True, words=words, state="CANCELLED")
    entry(http, "journey", "used-by-journey", journey(real, destination=page, source=None))
    assert used("destination", page) == [{"published": 1, "waiting": 1, "journeys": 1, "sources": 0}]
    assert used("destination", page, "2") == [none]
    assert used("callback_source", "shop-site")[0]["journeys"] >= 2 and used("consent", "website-visitors")[0]["journeys"] >= 3
    entry(http, "destination", page, action="REVOKE")
    assert used("destination", page) == [{"published": 1, "waiting": 1, "journeys": 1, "sources": 0}, None]  # only the current entry
    assert used("journey", "used-by-journey") == [None]
