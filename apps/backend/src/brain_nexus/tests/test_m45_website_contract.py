"""The contract for the website builder (Mission 45; G46-09, D47-13; PROPOSED): one approved page as a whole with its digest and its version, a
receipt, a repeat that never doubles, a look that decides, and the way back. Everything runs against the stand-in in memory; no website is
reached and none is named: the running application refuses the website."""

from __future__ import annotations

import json
import uuid
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from brain_nexus.config.settings import PlatformPolicy
from brain_nexus.core.authz import Principal
from brain_nexus.core.contracts import Scope
from brain_nexus.core.property_gate import FUNCTIONS
from brain_nexus.publishing.engine.contracts import REAL_SEND_REFUSED
from brain_nexus.publishing.engine.factory import build_services
from brain_nexus.publishing.engine.registry import AdapterRegistry
from brain_nexus.publishing.engine.service import EngineError
from brain_nexus.publishing.platforms.descriptors import PlatformDenied
from brain_nexus.publishing.website import adapter as A
from brain_nexus.publishing.website import contract as C
from brain_nexus.publishing.website.stand_in import StandInBuilder
from brain_nexus.tests.conftest import T1, T2
from brain_nexus.tests.test_m45_conversions import H, http  # noqa: F401 (fixture http)

B, PROP, SITE, ORIGIN = "brand-m45web", "prop-m45web", "m45web-site", "https://pages.example"
T2_SITE, T2_ORIGIN = "m45web-site-2", "https://other-pages.example"
OFFER, STATES = f"{ORIGIN}/course", "state, attempts, last_code"


def who(name="publisher", *roles, tenant=T1, brand=B, **kw):
    return Principal(**{"actor_id": f"m45web-{name}", "roles": frozenset(roles or ("publisher",)), "human": True, "user_id": str(uuid.uuid5(uuid.NAMESPACE_URL, name)),
                        "session_id": "s", "scope": Scope(tenant_id=tenant, brand_id=brand, property_id=None), **kw})


def page(**kw) -> dict:
    return {"site": SITE, "path": f"/guide/{uuid.uuid4().hex[:8]}", "expected_version": 0, "language": "en",
            "search": {"title": "How to begin to save", "description": "Three small steps for the first month.", "index": True},
            "blocks": [{"kind": "heading", "text": "How to begin to save"}, {"kind": "paragraph", "text": "Half of the people we asked begin with a small amount."},
                       {"kind": "list", "items": ["Choose a day", "Choose an amount"]}, {"kind": "paragraph", "text": f"The course is here: {OFFER}"}],
            "claims": [{"text": "Half of the people we asked begin with a small amount", "source_ref": "library:made-up-survey", "checked_on": "2026-12-01"}],
            "links": [{"url": OFFER, "purpose": "call_to_action"}], "needs": [{"ref": "licence:made-up", "until": None}], **kw}


def sha(p: dict) -> str:
    got, wrong = C.read(p)
    assert got is not None, wrong
    return C.digest(got)


# ---- the page and its digest -------------------------------------------------------------------------------------------------------------
def test_one_page_has_one_digest_and_every_change_makes_another():
    p = page(path="/guide")
    assert sha(p) == sha(json.loads(json.dumps(p, sort_keys=True)))
    changes = [{"path": "/guide-2"}, {"site": "another"}, {"expected_version": 1}, {"language": "hi"}, {"search": {**p["search"], "index": False}},
               {"search": {**p["search"], "title": "Another title"}}, {"blocks": [*p["blocks"][:2], p["blocks"][3], p["blocks"][2]]},
               {"claims": []}, {"claims": [{**p["claims"][0], "source_ref": "library:another"}]}, {"links": [{"url": OFFER, "purpose": "further_reading"}]},
               {"needs": []}]
    assert len({sha(p), *(sha({**p, **x}) for x in changes)}) == len(changes) + 1


HEAD = {"kind": "heading", "text": "A page"}


@pytest.mark.parametrize("bad", [
    {"path": "guide"}, {"path": "/Guide"}, {"path": "/a//b"}, {"path": "/a/"}, {"path": "/a/../b"}, {"path": "/a%2fb"}, {"path": "/a?x=1"}, {"path": ""},
    {"path": "//other.example/x"}, {"expected_version": -1}, {"expected_version": None}, {"site": ""}, {"language": "English"}, {"blocks": []},
    {"blocks": [{"kind": "paragraph", "text": "No heading"}], "claims": [], "links": []}, {"blocks": [{"kind": "script", "text": "x"}]},
    {"blocks": [HEAD, {"kind": "picture", "file": "abc", "alt": "A chart"}]}, {"blocks": [HEAD, {"kind": "picture", "file": "a" * 64, "alt": ""}]},
    {"links": []}, {"links": [{"url": OFFER, "purpose": "call_to_action"}] * 2}, {"links": [{"url": "http://pages.example/course", "purpose": "call_to_action"}]},
    {"claims": [{"text": "Nobody said this", "source_ref": "library:x", "checked_on": "2026-12-01"}]},
    {"claims": [{"text": "Half of the people", "source_ref": "", "checked_on": "2026-12-01"}]}, {"search": {"title": "x", "description": "y", "index": True}},
    {"html": "<script>"}])
def test_every_page_that_is_no_page_is_refused(bad):
    got, why = C.read(page(**bad))
    assert got is None and why


# ---- switched off --------------------------------------------------------------------------------------------------------------------------
def test_the_running_application_refuses_the_website_and_says_what_is_missing(http, admin_engine):  # noqa: F811
    r = http.get("/sandbox/v1/publishing/website-contract", headers=H("ed"))
    assert r.status_code == 200, r.text
    v = r.json()
    assert (v["on"], v["synthetic"], v["contract"]) == (False, True, C.CONTRACT) and len(v["missing"]) == 3 and "example" not in json.dumps(v)
    from brain_nexus.tests.test_m45_conversions import B as BRAND

    with admin_engine.begin() as c:
        site(c, "m45web-running", T1, BRAND, None, "https://running.example")
    r = http.post("/sandbox/v1/publishing/jobs", headers=H("ed") | {"Idempotency-Key": "m45web-running-1"}, json={
        "account_id": "m45web-running", "asset_sha256": "a" * 64, "format": C.FORMAT, "content": page()})
    assert r.status_code == 403 and r.json()["error_code"] == "WEBSITE_SCOPE_PENDING" and "real site" in r.json()["message"]


def test_only_a_stand_in_and_only_of_the_website_can_be_tried(db, settings):
    reg, real = AdapterRegistry(), StandInBuilder({}, synthetic=False)
    for platform, builder, code in (("website", real, "NOT_A_STAND_IN"), ("x", StandInBuilder({}), "PLATFORM_DISABLED"), ("myspace", StandInBuilder({}), "PLATFORM_DISABLED")):
        with pytest.raises(PlatformDenied) as e:
            reg.register_stand_in(platform, A.WebsiteAdapter(db, builder))
        assert e.value.code == code and reg.platforms() == []
    ad = A.WebsiteAdapter(db, StandInBuilder({}))
    reg.register_stand_in("website", ad)
    assert reg.resolve("website") is ad
    ad.builder.synthetic = False  # and it stays a stand-in for as long as it is used
    with pytest.raises(PlatformDenied) as e:
        reg.resolve("website")
    assert e.value.code == "WEBSITE_SCOPE_PENDING"
    with pytest.raises(ValueError):
        build_services(db, replace(settings, env="staging"), website=StandInBuilder({}))
    assert "website" not in build_services(db, settings).engine.registry.platforms()


@pytest.mark.parametrize(("handle", "origin"), [
    ("https://pages.example", "https://pages.example"), ("https://Pages.example/", "https://pages.example"), ("http://pages.example", None), ("pages.example", None),
    ("https://a:b@pages.example", None), ("https://pages.example:8443", None), ("https://pages.example/x", None), ("https://pages.example?x", None), ("", None), (None, None)])
def test_the_address_of_a_site_is_an_address_and_nothing_else(handle, origin):
    assert A.origin_of(handle) == origin


# ---- one page through the engine and the gate ----------------------------------------------------------------------------------------------------
def site(c, account, tenant, brand, prop, origin, *, required=True):
    c.execute(text("INSERT INTO social_accounts (account_id, tenant_id, brand_id, property_id, platform, handle, display_name, status, approval_required, created_by)"
                   " VALUES (:a, :t, :b, :p, 'website', :h, 'Our pages', 'draft', :r, 'test') ON CONFLICT DO NOTHING"),
              {"a": account, "t": tenant, "b": brand, "p": prop, "h": origin, "r": required})


def on_the_list(c, tenant, brand, prop, url):
    """A second person approved this very page."""
    c.execute(text("INSERT INTO property_destinations (tenant_id, brand_id, property_id, url, label, purpose, state, proposed_by, decided_by, decided_at)"
                   " VALUES (:t, :b, :p, :u, 'A page', 'website', 'approved', 'one', 'two', now()) ON CONFLICT DO NOTHING"), {"t": tenant, "b": brand, "p": prop, "u": url})


@pytest.fixture(scope="module")
def web(db, settings, admin_engine):
    on = json.dumps({f: True for f in FUNCTIONS})
    with admin_engine.begin() as c:
        for t, b, p, a, o in ((T1, B, PROP, SITE, ORIGIN), (T2, "brand-m45web-2", "prop-m45web-2", T2_SITE, T2_ORIGIN)):
            c.execute(text("INSERT INTO brands VALUES (:b, :t, 'Brand M45 pages') ON CONFLICT DO NOTHING"), {"b": b, "t": t})
            c.execute(text("INSERT INTO properties (property_id, tenant_id, brand_id, slug, risk_class, status, switches, carried_over) VALUES (:p, :t, :b, :p, 'STANDARD',"
                           " 'active', CAST(:s AS jsonb), false) ON CONFLICT DO NOTHING"), {"p": p, "t": t, "b": b, "s": on})
            site(c, a, t, b, p, o)
            on_the_list(c, t, b, p, o)
            on_the_list(c, t, b, p, f"{o}/course")
            c.execute(text("INSERT INTO property_routes (tenant_id, brand_id, property_id, platform, account_id, format, action, mode, evidence_state, evidence_ref,"
                           " evidence_by, evidence_at, created_by, updated_by) VALUES (:t, :b, :p, 'website', :a, :f, 'publish', 'manual', 'verified', 'made up', 'two',"
                           " now(), 'one', 'one') ON CONFLICT DO NOTHING"), {"t": t, "b": b, "p": p, "a": a, "f": C.FORMAT})
        c.execute(text("INSERT INTO guardian_destination_checks (tenant_id, brand_id, url, result, code, stand_in, checked_by) VALUES (:t, :b, :u, 'healthy', 'OK', true, 'test')"),
                  {"t": T1, "b": B, "u": OFFER})
    builder = StandInBuilder({ORIGIN: T1, T2_ORIGIN: T2})
    scope = replace(settings, platforms=PlatformPolicy(in_planning_scope=frozenset({"whatsapp", "youtube", "website"})))
    yield build_services(db, scope, website=builder).engine, builder


@pytest.fixture(autouse=True)
def calm(request):
    yield
    if "web" in request.fixturenames:
        b = request.getfixturevalue("web")[1]
        b.next.clear(), b.wrong.clear()


def approval(admin_engine, digest, *, kind="SANDBOX_SYNTHETIC", decision="GO", tenant=T1, brand=B, prop=PROP, approver="m45web-second"):
    aid = uuid.uuid4()
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO approvals (approval_id, tenant_id, brand_id, property_id, subject_ref, asset_sha256, author_id, approver_id, approver_role,"
                       " approver_human, approver_kind, risk_class, level, decision, source, synthetic) VALUES (:a, :t, :b, :p, :s, :h, 'm45web-author', :ap,"
                       " 'sandbox_approver', true, :k, 'standard', 'sandbox_review', :d, 'SYNTHETIC', true)"),
                  {"a": aid, "t": tenant, "b": brand, "p": prop, "s": f"page:{aid}", "h": digest, "ap": approver, "k": kind, "d": decision})
        c.execute(text("INSERT INTO approval_signoffs (signoff_id, tenant_id, brand_id, approval_id, approver_actor_id, approver_user_id, human_key, approver_human,"
                       " roles, capacity, decision, asset_sha256, content_version, policy, expires_at) VALUES (:i, :t, :b, :a, :ac, :u, :k, true, ARRAY['sandbox_approver'],"
                       " 'content', 'approve', :h, 1, 'single_independent', now() + interval '1 day')"),
                  {"i": uuid.uuid4(), "t": tenant, "b": brand, "a": aid, "ac": approver, "u": (u := str(uuid.uuid4())), "k": f"user:{u}", "h": digest})
    return str(aid)


def submit(engine, p, digest, aid, *, account=SITE, by=None):
    t, b, prop, origin = (T1, B, PROP, ORIGIN) if account == SITE else (T2, "brand-m45web-2", "prop-m45web-2", T2_ORIGIN)
    with engine.db.scoped(t, b) as c:  # each page is approved by its own address
        on_the_list(c, t, b, prop, origin + p["path"])
    return engine.submit(by or who(), idempotency_key=f"k-{uuid.uuid4()}", account_id=account, asset_sha256=digest, fmt=C.FORMAT, content=p, approval_id=aid)[1]["job_id"]


def job(web, admin_engine, p=None, **kw):
    p = p or page()
    return submit(web[0], p, sha(p), approval(admin_engine, sha(p), **kw)), p


def refused(code, fn, *a, **kw):
    with pytest.raises(EngineError) as e:
        fn(*a, **kw)
    assert e.value.code == code, (e.value.code, e.value.message, e.value.details)
    return e.value


def live(web, path):
    return web[1].look(T1, ORIGIN, path)


def test_an_approved_page_is_handed_over_looked_at_and_published_once(web, admin_engine):
    engine, builder = web
    j, p = job(web, admin_engine)
    assert live(web, p["path"]).status == 404 and engine.get(who(), j)["state"] == "PENDING"  # planning changes nothing
    n = builder.changes
    out = engine.execute(who(), j)
    r = out["receipt"]
    assert out["state"] == "PUBLISHED" and out["synthetic"] is True and r["verified"] == "PAGE_LOOKED_AT", out
    assert (r["synthetic"], r["version"], r["digest"], r["address"], r["contract"], r["before_version"]) == (True, 1, sha(p), ORIGIN + p["path"], C.CONTRACT, 0)
    assert engine.execute(who(), j)["receipt"] == r and builder.changes == n + 1  # asked again: the same receipt
    two = page(path=p["path"], expected_version=1, claims=[])
    j2, _ = job(web, admin_engine, two)
    assert engine.execute(who(), j2)["receipt"]["version"] == 2 and live(web, p["path"]).digest == sha(two)


def test_the_same_page_is_never_planned_twice(web, admin_engine):
    _, p = job(web, admin_engine)
    refused("DUPLICATE_PUBLICATION", submit, web[0], p, sha(p), approval(admin_engine, sha(p)))


def test_what_is_refused_when_the_page_is_planned(web, admin_engine):
    engine, p = web[0], page()
    good = approval(admin_engine, sha(p))
    refused("APPROVAL_REQUIRED", submit, engine, p, sha(p), None)
    refused("NOT_THE_APPROVED_PAGE", submit, engine, {**p, "claims": []}, sha(p), good)
    refused("FORMAT_INVALID", submit, engine, {**p, "path": "/A"}, sha(p), good)
    for bad, code in (({"site": T2_SITE}, "OTHER_SITE"), ({"needs": [{"ref": "licence:over", "until": (date.today() - timedelta(days=2)).isoformat()}]}, "NEEDED_THING_RAN_OUT"),
                      ({"blocks": [{"kind": "heading", "text": "A page"}, {"kind": "picture", "file": "c" * 64, "alt": "A chart"}], "claims": [], "links": []}, "FILE_NOT_KNOWN")):
        q = page(**bad)
        refused(code, submit, engine, q, sha(q), approval(admin_engine, sha(q)))
    q = page(blocks=[{"kind": "heading", "text": "A page"}, {"kind": "paragraph", "text": "Look at https://elsewhere.example/x"}], claims=[],
             links=[{"url": "https://elsewhere.example/x", "purpose": "further_reading"}])
    refused("DESTINATION_NOT_REGISTERED", submit, engine, q, sha(q), approval(admin_engine, sha(q)))
    refused("FORBIDDEN", submit, engine, p, sha(p), good, by=who("reader", "sandbox_approver"))
    refused("FORMAT_NOT_SUPPORTED", engine.submit, who(), idempotency_key="k" * 9, account_id=SITE, asset_sha256=sha(p), fmt="article", content=p, approval_id=good)


def test_the_page_and_the_site_are_places_the_client_approved(web, admin_engine):
    engine = web[0]
    j, p = job(web, admin_engine)

    def held(code, change, undo, **kw):
        with admin_engine.begin() as c:
            c.execute(text(change), kw)
        try:
            out = engine.execute(who(), j)
            assert (out["state"], out["last_code"], out["attempts"]) == ("HELD", code, 0) and live(web, p["path"]).status == 404, out
        finally:
            with admin_engine.begin() as c:
                c.execute(text(undo), kw)

    # the start page of the site stays approved, and a page of the same place with a question: neither is this page
    held("PAGE_NOT_APPROVED", "UPDATE property_destinations SET url=url || '?v=1' WHERE url=:u", "UPDATE property_destinations SET url=:u WHERE url=:u || '?v=1'", u=ORIGIN + p["path"])
    held("SITE_ADDRESS_MISSING", "UPDATE social_accounts SET handle='our pages' WHERE account_id=:a", "UPDATE social_accounts SET handle='https://pages.example' WHERE account_id=:a", a=SITE)
    held("PROPERTY_SWITCH_OFF", "UPDATE properties SET switches = switches || '{\"website\": false}' WHERE property_id=:p",
         "UPDATE properties SET switches = switches || '{\"website\": true}' WHERE property_id=:p", p=PROP)
    assert engine.execute(who(), j)["state"] == "PUBLISHED"


def test_a_site_that_moved_is_another_site(web, admin_engine):
    engine = web[0]
    j, p = job(web, admin_engine)
    moved = "https://pages.example.org"
    with admin_engine.begin() as c:
        c.execute(text("UPDATE social_accounts SET handle=:h WHERE account_id=:a"), {"h": moved, "a": SITE})
        c.execute(text("INSERT INTO property_destinations (tenant_id, brand_id, property_id, url, label, purpose, state, proposed_by, decided_by, decided_at)"
                       " VALUES (:t, :b, :p, :u, 'Moved', 'website', 'approved', 'one', 'two', now())"), {"t": T1, "b": B, "p": PROP, "u": moved + p["path"]})
    try:
        assert engine.execute(who(), j)["last_code"] == "DESTINATION_CHANGED"
    finally:
        with admin_engine.begin() as c:
            c.execute(text("UPDATE social_accounts SET handle=:h WHERE account_id=:a"), {"h": ORIGIN, "a": SITE})
            c.execute(text("DELETE FROM property_destinations WHERE url=:u"), {"u": moved + p["path"]})


def test_the_same_approvals_and_holds_as_every_other_place(web, admin_engine, kill_switch):
    engine, builder = web
    n = builder.changes
    for kw, code in (({"kind": "HUMAN_PUBLICATION"}, "WAITS_FOR_RELEASE"), ({"decision": "REJECTED"}, "APPROVAL_NOT_GO"), ({"approver": "m45web-author"}, "SELF_APPROVAL")):
        j, _ = job(web, admin_engine, **kw)
        out = engine.execute(who(), j)
        assert out["last_code"] == code and out["state"] != "PUBLISHED", out
    for level, key in (("platform", "website"), ("brand", B)):
        j, _ = job(web, admin_engine)
        with kill_switch(level, key):
            out = engine.execute(who(), j)
        assert out["last_code"] == "KILL_SWITCH" and out["state"] != "PUBLISHED", out
    j, _ = job(web, admin_engine)
    with admin_engine.begin() as c:
        c.execute(text("UPDATE property_routes SET mode='off' WHERE account_id=:a"), {"a": SITE})
    try:
        out = engine.execute(who(), j)
        assert out["last_code"] == "ROUTE_OFF" and out["state"] != "PUBLISHED", out
    finally:
        with admin_engine.begin() as c:
            c.execute(text("UPDATE property_routes SET mode='manual' WHERE account_id=:a"), {"a": SITE})
    assert builder.changes == n


# ---- the answer of the builder ----------------------------------------------------------------------------------------------------------------
def due(admin_engine, j):
    with admin_engine.begin() as c:
        c.execute(text("UPDATE publication_jobs SET next_attempt_at=NULL WHERE job_id=CAST(:j AS uuid)"), {"j": j})


@pytest.mark.parametrize("fault", ["busy", "silent_before", "silent_after"])
def test_whatever_happens_on_the_way_there_is_one_page(web, admin_engine, fault):
    engine, builder = web
    j, p = job(web, admin_engine)
    n = builder.changes
    builder.next.append(fault)
    out = engine.execute(who(), j)
    if fault == "busy":
        assert (out["state"], out["last_code"]) == ("FAILED_RETRYABLE", "BUILDER_BUSY")
    else:
        assert (out["state"], out["last_code"]) == ("RECONCILE_REQUIRED", A.SILENT)
        refused("RECONCILIATION_REQUIRED", engine.execute, who(), j)  # nothing is sent again before somebody looked
        builder.next.append("silent_find")
        assert engine.reconcile(who(), j)["state"] == "RECONCILE_REQUIRED"  # still no answer: still unknown
        out = engine.reconcile(who(), j)
        assert out["state"] == ("PUBLISHED" if fault == "silent_after" else "FAILED_RETRYABLE"), out
    if out["state"] != "PUBLISHED":
        due(admin_engine, j)
        out = engine.execute(who(), j)
    assert out["state"] == "PUBLISHED" and builder.changes == n + 1 and live(web, p["path"]).version == 1


def test_a_draft_of_the_builder_is_not_published(web, admin_engine):
    engine, builder = web
    j, p = job(web, admin_engine)
    builder.next.append("draft")
    out = engine.execute(who(), j)
    assert (out["state"], out["last_code"]) == ("RECONCILE_REQUIRED", A.DRAFT) and live(web, p["path"]).status == 404
    assert A.DRAFT in engine.reconcile(who(), j)["last_code"]
    refused("NOT_PUBLISHED", A.take_back, engine, who(), j, "not wanted")
    builder.release(ORIGIN, A.WebsiteAdapter.key(j), C.read(p)[0])
    assert engine.reconcile(who(), j)["state"] == "PUBLISHED"


def test_a_page_somebody_changed_is_never_covered_up(web, admin_engine):
    engine, builder = web
    j, p = job(web, admin_engine)
    builder.edited(ORIGIN, p["path"])
    out = engine.execute(who(), j)
    assert (out["state"], out["last_code"]) == ("FAILED_TERMINAL", "PAGE_CHANGED_SINCE") and live(web, p["path"]).digest == "e" * 64


@pytest.mark.parametrize(("wrong", "code"), [
    ({"status": 500}, "PAGE_NOT_THERE"), ({"address": f"{ORIGIN}/elsewhere"}, "OTHER_ADDRESS"), ({"version": 9}, "OTHER_VERSION"), ({"digest": "d" * 64}, "OTHER_CONTENT"),
    ({"title": "Another"}, "SEARCH_DATA_DIFFERS"), ({"index": False}, "SEARCH_DATA_DIFFERS"), ({"links": (f"{ORIGIN}/buy",)}, "LINKS_DIFFER"), ({"files": ("f" * 64,)}, "PICTURES_DIFFER"),
    ({"shown_at": (1440,)}, "NOT_SHOWN_AT_EVERY_WIDTH"), ({"draft_public": True}, "DRAFT_IS_PUBLIC")])
def test_the_receipt_says_it_and_the_look_decides(web, admin_engine, wrong, code):
    engine, builder = web
    j, _ = job(web, admin_engine)
    n = builder.changes
    builder.wrong.update(wrong)
    out = engine.execute(who(), j)
    assert (out["state"], out["last_code"]) == ("RECONCILE_REQUIRED", code), out
    builder.wrong.clear()
    assert engine.reconcile(who(), j)["state"] == "PUBLISHED" and builder.changes == n + 1


def test_the_builder_itself_keeps_the_contract(web):
    b = web[1]
    p = C.read(page())[0]
    h = C.HandOver(contract=C.CONTRACT, key="page:one", correlation_id="c", tenant_id=T1, brand_id=B, property_id=PROP, origin=ORIGIN, digest=C.digest(p), approval_id="a", page=p)
    first, n = b.hand_over(h), b.changes
    assert b.hand_over(h) == first and b.changes == n and first.synthetic is True
    q = C.read(page())[0]
    for change, code in (({"page": q, "digest": C.digest(q)}, "OTHER_PAGE_SAME_KEY"), ({"digest": "a" * 64}, "DIGEST_WRONG"), ({"contract": "0"}, "CONTRACT_NOT_KNOWN"),
                         ({"tenant_id": T2}, "SITE_NOT_KNOWN"), ({"origin": T2_ORIGIN}, "SITE_NOT_KNOWN"), ({"key": "page:two"}, "PAGE_CHANGED_SINCE")):
        with pytest.raises(C.BuilderRefused) as e:
            b.hand_over(h.model_copy(update=change))
        assert e.value.code == code
    assert b.changes == n
    with pytest.raises(C.BuilderRefused):
        b.look(T2, ORIGIN, p.path)


def test_a_real_builder_is_never_reached(web, admin_engine):
    engine, builder = web
    ad, n = engine.adapter("website"), builder.changes
    j, _ = job(web, admin_engine)
    with engine.db.scoped(T1, B) as conn:
        ctx = engine._ctx(engine._job(conn, T1, j), "x", 1)
    builder.synthetic = False
    try:
        assert ad.deliver(ctx).code == REAL_SEND_REFUSED
        refused("WEBSITE_SCOPE_PENDING", engine.execute, who(), j)
        refused("WEBSITE_SCOPE_PENDING", A.take_back, engine, who(), j, "why")
    finally:
        builder.synthetic = True
    assert builder.changes == n


# ---- take back ----------------------------------------------------------------------------------------------------------------------------------------
def published(web, admin_engine, p=None):
    j, p = job(web, admin_engine, p)
    assert web[0].execute(who(), j)["state"] == "PUBLISHED"
    return j, p


def test_taking_back_puts_the_version_from_before_there_and_happens_once(web, admin_engine):
    engine, builder = web
    j, p = published(web, admin_engine)
    j2, _ = published(web, admin_engine, page(path=p["path"], expected_version=1, claims=[]))
    out = A.take_back(engine, who(), j2, "a wrong figure")
    assert (out["state"], out["code"], out["receipt"]["synthetic"], out["receipt"]["digest"]) == ("TAKEN_BACK", None, True, sha(p))
    assert (live(web, p["path"]).version, live(web, p["path"]).digest) == (3, sha(p))
    n = builder.changes
    assert A.take_back(engine, who("second"), j2, "once more")["receipt"] == out["receipt"] and builder.changes == n
    told = [e["event"] for e in engine.history(who(), j2)]
    assert told[-2:] == [A.ASKED, A.BACK] and engine.get(who(), j2)["state"] == "PUBLISHED"  # that it was published stays true
    # the first page has been changed since (it stands there as version 3), so its own job cannot take it away
    out = A.take_back(engine, who(), j, "all of it")
    assert (out["state"], out["code"]) == ("NOT_CONFIRMED", "PAGE_CHANGED_SINCE") and builder.changes == n and "covered up" in out["message"]


def test_a_new_page_goes_away_again(web, admin_engine):
    j, p = published(web, admin_engine)
    assert A.take_back(web[0], who(), j, "not wanted")["state"] == "TAKEN_BACK" and live(web, p["path"]).status == 410


@pytest.mark.parametrize(("fault", "code"), [("busy", "BUILDER_BUSY"), ("silent_before", A.SILENT), ("silent_after", A.SILENT)])
def test_a_take_back_without_an_answer_is_never_called_done(web, admin_engine, fault, code):
    engine, builder = web
    j, p = published(web, admin_engine)
    n = builder.changes
    builder.next.append(fault)
    out = A.take_back(engine, who(), j, "a wrong figure")
    assert (out["state"], out["code"], out["receipt"]) == ("NOT_CONFIRMED", code, None)
    assert A.take_back(engine, who(), j, "a wrong figure")["state"] == "TAKEN_BACK" and builder.changes == n + 1 and live(web, p["path"]).status == 410


@pytest.mark.parametrize("wrong", [{"status": 200}, {"version": 1}, {"digest": "d" * 64}])
def test_the_receipt_of_a_take_back_is_not_enough(web, admin_engine, wrong):
    j, _ = published(web, admin_engine)
    web[1].wrong.update(wrong)
    out = A.take_back(web[0], who(), j, "a wrong figure")
    assert out["state"] == "NOT_CONFIRMED" and out["receipt"]["synthetic"] is True
    web[1].wrong.clear()
    assert A.take_back(web[0], who(), j, "a wrong figure")["state"] == "TAKEN_BACK"


def test_who_takes_back_and_what(web, admin_engine):
    engine = web[0]
    j, _ = job(web, admin_engine)
    refused("NOT_PUBLISHED", A.take_back, engine, who(), j, "why")
    for p in (who("reader", "sandbox_approver"), who(human=False, user_id=None), who(user_id=None)):
        refused("HUMAN_PUBLISHER_REQUIRED", A.take_back, engine, p, j, "why")
    refused("NOT_FOUND", A.take_back, engine, who(brand="another-brand"), j, "why")
    refused("NOT_FOUND", A.take_back, engine, who(tenant=T2, brand=None), j, "why")
    refused("NOT_FOUND", A.take_back, engine, who(), "nothing", "why")
    with admin_engine.connect() as c:
        other = c.execute(text("SELECT job_id::text FROM publication_jobs WHERE tenant_id=:t AND platform<>'website' LIMIT 1"), {"t": T1}).scalar()
    if other:
        refused("NOT_A_PAGE", A.take_back, engine, who(brand=None), other, "why")


def test_two_clients_never_meet(web, admin_engine):
    engine = web[0]
    p = page(site=T2_SITE, links=[], claims=[], blocks=[{"kind": "heading", "text": "Our page"}])
    theirs = approval(admin_engine, sha(p), tenant=T2, brand="brand-m45web-2", prop="prop-m45web-2")
    refused("DESTINATION_NOT_FOUND", submit, engine, p, sha(p), theirs, account=T2_SITE)  # the first client does not know this site
    other = who("other", tenant=T2, brand="brand-m45web-2")
    j = submit(engine, p, sha(p), theirs, account=T2_SITE, by=other)
    refused("NOT_FOUND", engine.execute, who(), j)
    assert engine.execute(other, j)["receipt"]["address"] == T2_ORIGIN + p["path"]
    refused("NOT_FOUND", A.take_back, engine, who(), j, "why")
    q = page()  # an approval of the first client does not open the site of the other one
    mine = approval(admin_engine, sha(q | {"site": T2_SITE, "links": [], "claims": [], "blocks": p["blocks"]}))
    r = q | {"site": T2_SITE, "links": [], "claims": [], "blocks": p["blocks"]}
    k = submit(engine, r, sha(r), mine, account=T2_SITE, by=other)
    out = engine.execute(other, k)
    assert out["state"] != "PUBLISHED" and "NOT_FOUND" in out["last_code"], out


def test_an_account_given_to_another_property_between_the_checks_and_the_job_stops_the_submission(web, admin_engine, monkeypatch):
    """Mission 46: a job never stands under a property the account no longer has."""
    engine, p = web[0], page()
    ready = engine.prepare

    def moved(*a, **kw):
        out = ready(*a, **kw)
        with admin_engine.begin() as c:
            c.execute(text("UPDATE social_accounts SET property_id=NULL WHERE account_id=:a"), {"a": SITE})
        return out

    aid = approval(admin_engine, sha(p))
    monkeypatch.setattr(engine, "prepare", moved)
    try:
        refused("ACCOUNT_MOVED", submit, engine, p, sha(p), aid)
    finally:
        monkeypatch.undo()
        with admin_engine.begin() as c:
            c.execute(text("UPDATE social_accounts SET property_id=:p WHERE account_id=:a"), {"p": PROP, "a": SITE})
    assert engine.get(who(), submit(engine, p, sha(p), aid))["state"] == "PENDING"
