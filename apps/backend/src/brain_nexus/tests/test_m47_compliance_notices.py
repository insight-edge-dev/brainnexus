"""Mission 47 (PROPOSED ADR-0084): versions of the notices that must stand on a piece. Throwaway database.

A notice goes draft, approved by a named person, in force, replaced; for everybody or for one brand, in English and Hindi. It counts for every
program at once and ends with a withdrawal or its date, also for a finished piece that is not published yet. A draft is never handed out.
Every name here is invented; nothing is approved outside this test."""

from __future__ import annotations

import uuid
from dataclasses import asdict

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from brain_nexus.agents.central_brain import production_script
from brain_nexus.app import create_app
from brain_nexus.core import compliance_notices as CN
from brain_nexus.core.authz import DevTokenAuthenticator, Principal
from brain_nexus.core.clients import ClientError, operator_tenant
from brain_nexus.core.contracts import Scope
from brain_nexus.media import media_status as MS
from brain_nexus.media.creative import language as lang
from brain_nexus.media.creative import produce as P
from brain_nexus.media.creative import render as R
from brain_nexus.tests import m41ld_support as S
from brain_nexus.tests import m45_content_support as CS
from brain_nexus.tests.m44_copy import HINDI
from brain_nexus.tests.test_m41_lc_produce import _ctx
from brain_nexus.tests.test_m44_draft_wording import NOTICE, _hindi
from brain_nexus.tests.test_m44_media_quality import _brief, _ids, _pictures, _report

URL = "/sandbox/v1/platform/notices"
SAID = {"person_name": "Example Reviewer", "qualification": "an example of a qualification", "reason": "both sentences say the same"}
FIRST = lang._wording()["hi"][NOTICE]["text"]
KEY = lang.notice_sha256("financial", "hi", FIRST)
APPROVED = lang.Notice("financial", "hi", FIRST, 1, KEY)
NEW = "यह केवल सीखने के लिए है। यह वित्तीय सलाह नहीं है।"


def who(*roles: str, tenant: str | None = None, brand: str | None = None, human: bool = True, actor: str = "m47-person") -> Principal:
    return Principal(actor_id=actor, scope=Scope(tenant_id=tenant or operator_tenant(), brand_id=brand, property_id=None), roles=frozenset(roles), human=human)


BOSS, OTHER = who("platform_admin"), who("financial_reviewer", actor="m47-second")


def _forget(admin_engine) -> None:
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("DELETE FROM compliance_notices"))
        c.execute(text("INSERT INTO tenants (tenant_id, name) SELECT :t, 'operator' WHERE NOT EXISTS (SELECT 1 FROM tenants WHERE tenant_id=:t)"),
                  {"t": operator_tenant()})
    lang.fresh()


@pytest.fixture
def clean(admin_engine, db):
    _forget(admin_engine)
    CN.install(db)
    yield
    _forget(admin_engine)
    lang.set_source(None)


@pytest.fixture
def brand(admin_engine):
    t = f"m47n{uuid.uuid4().hex[:8]}"
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO tenants (tenant_id, name) VALUES (:t, :t)"), {"t": t})
        for b in ("one", "two"):
            c.execute(text("INSERT INTO brands (brand_id, tenant_id, name) VALUES (:b, :t, 'One')"), {"b": f"{t}-{b}", "t": t})
    return t, f"{t}-one"


def versions(db, tenant=None, brand=None) -> dict[str, dict]:
    return {v["notice_sha256"]: v for c in CN.view(db, BOSS, tenant, brand)["categories"] for s in c["sides"] for v in s["versions"]}


def decide(db, settings, decision="approved", p=BOSS, key=KEY, place=(None, None), **kw):
    now = versions(db, *place).get(key)
    body = {**SAID, "notice_sha256": key, "decision": decision, "days": 365 if decision == "approved" else None,
            "after": now["decision"]["event_id"] if now and now["decision"] else None, **kw}
    CN.decide(db, settings, p, tenant=place[0], brand=place[1], **body)


def written(db, settings, wording, p=BOSS, place=(None, None), category="financial", language="hi"):
    return CN.write(db, settings, p, tenant=place[0], brand=place[1], category=category, language=language, wording=wording, reason="a better sentence")


def asked(db, category="financial", language="hi", place=(None, None)) -> CN.NoticeInForce:
    with db.scoped(place[0] or operator_tenant(), place[1]) as conn:
        return CN.notice_in_force(conn, *place, category, language)


# ---- without a database -----------------------------------------------------------------------------------------------------------
def test_the_software_brings_proposals_and_none_counts_as_approved(monkeypatch):
    monkeypatch.setattr(lang, "_SOURCE", [None])
    lang.fresh()
    texts = lang.first_texts()
    assert {(c, k) for c, k, _t in texts} == {(c, k) for c in CN.CATEGORIES for k in CN.ALWAYS}
    for category, language, words in texts:
        assert lang.matches(words, language) and not lang.prohibited(words) and len(words) <= CN.LONGEST
        if language == "hi":
            assert lang.approved("hi", lang.built_in()[category]) is None and lang.draft("hi", lang.built_in()[category]) == words
    assert "approved_by" not in str(lang._wording())

    def broken(*_a):
        raise RuntimeError("no database")

    lang.set_source(broken)
    assert lang.approved("hi", NOTICE) is None and lang.approved("en", NOTICE) == NOTICE  # no answer opens nothing
    lang.fresh()


@pytest.mark.parametrize("env", ["staging", "production"])
def test_a_server_draws_with_an_approved_notice_and_refuses_a_missing_one(monkeypatch, env):
    monkeypatch.setenv("BN_ENV", env)
    b = _hindi()
    with lang.given([APPROVED]):
        assert P.draft_wording(b) == []
    with lang.given([]), pytest.raises(P.CreativeProductionError) as e:
        P.draft_wording(b)
    assert e.value.code == "WORDING_NOT_APPROVED"
    monkeypatch.setattr(lang, "_wording", lambda: {"hi": {}})
    with lang.given([]), pytest.raises(P.CreativeProductionError) as e:
        P.draft_wording(b)
    assert (e.value.code, e.value.details) == ("WORDING_MISSING", {"sentences": [NOTICE]})


def test_the_text_under_a_hindi_piece_has_the_approved_words_and_the_english_sentence():
    with lang.given([]):
        assert {production_script.notice_in(x, "t", "b") for x in ("hi", "en", None)} == {NOTICE}
    with lang.given([APPROVED]):
        assert production_script.notice_in("hi", "t", "b").splitlines() == [FIRST, NOTICE] and production_script.notice_in("en", "t", "b") == NOTICE


@pytest.mark.skipif(not R.available(), reason="Node.js with Playwright/Chromium is needed")
def test_a_media_worker_without_a_database_draws_with_the_notice_that_came_with_its_job(tmp_path, monkeypatch):
    from brain_nexus.media import media_job_exec as X

    monkeypatch.setattr(lang, "_SOURCE", [None])
    ctx, b = _ctx(tmp_path), _hindi()
    media = _pictures(ctx, b, as_provider=True)
    job = {"brief": b.model_dump(mode="json"), "provider_media": sorted({i.asset_sha256 for i in media})}
    internal = {"provider_inputs": [i.model_dump(mode="json") for i in media], "require_real": True}
    monkeypatch.setenv("BN_ENV", "staging")
    with pytest.raises(X.JobFailure, match="WORDING_NOT_APPROVED"):
        X._creative(ctx, job, internal)
    mine = lang.Notice("financial", "hi", NEW, 2, "f" * 64)  # words written on the page, not those of the software
    out, _ = X._creative(ctx, job, {**internal, "notices": [asdict(mine)]})
    assert (out["draft_wording"], out["notices_used"]) == ([], [asdict(mine)]) and NEW in str(out["pages"])
    with lang.given([mine]):
        rep = _report(b, out)
    bad = _ids(rep.blocking_defects)
    assert "C-WORDING" not in bad | {c.check_id for c in rep.awaiting_decision} and not [x for x in bad if x.startswith("C-DISCLAIMER")]


@pytest.mark.skipif(not R.available(), reason="Node.js with Playwright/Chromium is needed")
def test_a_named_source_in_a_hindi_piece_is_no_missing_wording(tmp_path):
    ctx = _ctx(tmp_path)
    b = _brief("carousel", "SIP की समझ", "whatsapp", units=4, language="hi", copy_override=HINDI.model_copy(update={"sources": ("Example Institute Report",)}))
    assert [d.text for d in b.disclaimers if d.kind == "source"] == ["स्रोत: Example Institute Report."]
    with lang.given([APPROVED]):
        res = P.produce_brief(ctx, b, provider_inputs=_pictures(ctx, b, as_provider=True), require_real=True)
        rep = _report(b, res)
    assert "C-WORDING" not in _ids(rep.blocking_defects), [c.detail for c in rep.blocking_defects]


# ---- versions and decisions ---------------------------------------------------------------------------------------------------------
def test_a_notice_goes_from_draft_to_in_force_to_replaced(db, settings, admin_engine, clean):
    assert asked(db) == CN.NoticeInForce("financial", "hi", reason="NOTICE_NOT_APPROVED", detail=CN.WHY["NOTICE_NOT_APPROVED"])
    assert asked(db, "finance", "en").reason == "NOTICE_NOT_APPROVED" and asked(db, "poetry").reason == "NOTICE_CATEGORY_UNKNOWN"
    assert CN.view(db, OTHER)["missing"] == 10
    decide(db, settings, p=OTHER)
    n = asked(db, "finance", "hi-IN")
    assert (n.text, n.version, n.sha256, n.scope, n.reason) == (FIRST, 1, KEY, "platform", None)
    assert (n.approved_by, n.approved_role, n.qualification_stated) == ("Example Reviewer", "financial_reviewer", SAID["qualification"]) and n.approved_at and n.valid_until
    assert lang.approved("hi", NOTICE) == FIRST and lang.used("hi", [NOTICE]) == [APPROVED]

    second = written(db, settings, NEW)
    assert asked(db).text == FIRST and versions(db)[second]["state"] == "draft"  # a draft changes nothing
    with pytest.raises(ClientError) as e:
        decide(db, settings, key=second)  # whoever wrote it does not approve it
    assert e.value.code == "SELF_APPROVAL_FORBIDDEN"
    decide(db, settings, key=second, p=OTHER, days=None)  # no end: until it is withdrawn or replaced
    n, all_ = asked(db), versions(db)
    assert n.valid_until is None
    assert (n.text, n.version) == (NEW, 2) and (all_[KEY]["state"], all_[second]["state"]) == ("replaced", "in_force") and lang.approved("hi", NOTICE) == NEW
    decide(db, settings, "withdrawn", key=second)
    assert asked(db).reason == "NOTICE_WITHDRAWN" and lang.approved("hi", NOTICE) is None  # the replaced one does not come back by itself
    decide(db, settings)  # it can be approved again
    assert asked(db).text == FIRST
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("UPDATE compliance_notices SET at = at - interval '9 days', valid_until = CASE WHEN valid_until IS NOT NULL THEN now() - interval '1 second' END"))
    lang.fresh()
    assert asked(db).reason == "NOTICE_ENDED" and lang.approved("hi", NOTICE) is None
    decide(db, settings, "refused")
    assert asked(db).reason == "NOTICE_REFUSED"
    with admin_engine.connect() as c:
        kinds = c.execute(text("SELECT count(*) FROM audit_log WHERE tenant_id=:t AND event->'envelope'->>'event_type' LIKE 'compliance_notice.%'"), {"t": operator_tenant()}).scalar()
    assert kinds >= 6


def test_the_notice_of_a_brand_comes_first_and_only_for_that_brand(db, settings, clean, brand):
    t, b = brand
    decide(db, settings)
    own = written(db, settings, NEW, place=brand)
    assert asked(db, place=brand).text == FIRST
    decide(db, settings, key=own, p=OTHER, place=brand)
    n = asked(db, place=brand)
    assert (n.text, n.scope, n.version, n.sha256) == (NEW, "brand", 1, own)
    assert asked(db, place=(t, f"{t}-two")).text == FIRST and asked(db).text == FIRST and own not in versions(db)
    with lang.for_brand(t, b):
        assert lang.approved("hi", NOTICE) == NEW
    assert lang.approved("hi", NOTICE) == FIRST
    with db.scoped("another-client") as conn:
        assert CN.notice_in_force(conn, t, b, "financial", "hi").text == FIRST  # another client's scope never sees it
    decide(db, settings, "withdrawn", key=own, place=brand)
    assert asked(db, place=brand).text == FIRST  # then the one for everybody holds again
    for place, code in (((t, None), "VALIDATION_FAILED"), ((t, "nobody"), "NOT_FOUND")):
        with pytest.raises(ClientError) as e:
            written(db, settings, NEW, place=place)
        assert e.value.code == code


def test_a_further_language_starts_with_its_first_version(db, settings, clean):
    tamil = "பொதுத் தகவல் மற்றும் கல்விக்கு மட்டும்."
    assert asked(db, "general", "ta").reason == "NOTICE_NOT_WRITTEN" and asked(db, "general", "xx").reason == "NOTICE_CATEGORY_UNKNOWN"
    assert [s["language"] for s in CN.view(db, OTHER)["categories"][0]["sides"]] == ["en", "hi"]
    for words, language in (("Only for general information.", "ta"), (tamil, "te"), (tamil, "es")):
        with pytest.raises(ClientError) as e:
            written(db, settings, words, category="general", language=language)
        assert e.value.code == "NOTICE_WRONG_LANGUAGE"
    key = written(db, settings, tamil, category="general", language="ta")
    v = CN.view(db, OTHER)
    assert v["missing"] == 15 and {len(c["sides"]) for c in v["categories"]} == {3} and asked(db, "general", "ta").reason == "NOTICE_NOT_APPROVED"
    decide(db, settings, key=key, p=OTHER)
    assert asked(db, "education", "ta").text == tamil and asked(db, "general", "hi").reason == "NOTICE_NOT_APPROVED"
    assert [n.language for n in CN.in_force(db)] == ["ta"]
    assert written(db, settings, "Sólo para información general y educación.", category="general", language="es")


def test_an_english_version_stands_on_the_piece_and_the_fixed_sentence_stays_in_the_text(db, settings, clean):
    words = "For learning only. This is not financial advice, and you can lose money."
    decide(db, settings, key=written(db, settings, words, language="en"), p=OTHER)
    assert lang.shown("en", NOTICE) == words and asked(db, language="en").version == 2
    assert production_script.notice_in("en", None, None).splitlines() == [words, NOTICE]


def test_who_may_work_on_it_and_what_is_refused(db, settings, clean):
    for p in (who("financial_reviewer", tenant="another-client"), who("sandbox_approver"), who("tenant_admin"), who("platform_admin", human=False),
              who("financial_reviewer", brand="b"), who("financial_reviewer", "client_viewer")):
        for ask in (lambda p=p: CN.view(db, p), lambda p=p: decide(db, settings, p=p), lambda p=p: written(db, settings, NEW, p=p)):
            with pytest.raises(ClientError) as e:
                ask()
            assert e.value.status == 403
    for kw, code in (({"key": "a" * 64}, "WORDING_CHANGED"), ({"after": str(uuid.uuid4())}, "VERSION_CONFLICT"), ({"days": 731}, "VALIDATION_FAILED"),
                     ({"decision": "withdrawn"}, "NOTHING_TO_WITHDRAW"), ({"decision": "refused", "days": 5}, "VALIDATION_FAILED"),
                     ({"qualification": "x"}, "VALIDATION_FAILED")):
        with pytest.raises(ClientError) as e:
            decide(db, settings, **kw)
        assert e.value.code == code, kw
    for words, code in (("This is English.", "NOTICE_WRONG_LANGUAGE"), (NEW + " 12", "NOTICE_TEXT_REFUSED"), (NEW + " <b>", "NOTICE_TEXT_REFUSED"),
                        ("पैसा दोगुना होगा।", "NOTICE_TEXT_REFUSED"), (FIRST, "NOTICE_ALREADY_THERE"), ("क" * 201, "VALIDATION_FAILED")):
        with pytest.raises(ClientError) as e:
            written(db, settings, words)
        assert e.value.code == code, words
    assert CN.in_force(db) == []


def test_a_finished_piece_is_held_as_soon_as_its_notice_is_withdrawn(db, settings, admin_engine, clean, tmp_path_factory):
    with CS.app(db, settings, tmp_path_factory) as c:
        piece = CS.finished(admin_engine, "Position size in three steps")
        CS.change(admin_engine, piece, notices_used=[KEY])

        def code():
            with db.scoped(CS.T1, CS.A) as conn:
                state = conn.execute(text("SELECT result->'state' FROM brain_executions WHERE execution_id=:e"), {"e": piece["run"]}).scalar()
                return MS.of_approval(conn, CS.T1, CS.A, piece["approval"])["code"], CN.is_draft(conn, state)

        try:
            assert code() == (MS.DRAFT, True)  # nobody approved these words
            CS.approve(c, "approver", piece, code=409)
            decide(db, settings)
            assert code() == (None, False)
            decide(db, settings, "withdrawn")
            assert code() == (MS.DRAFT, True)
            CS.change(admin_engine, piece, notices_used=[])
            assert code() == (None, False)
        finally:
            CS.wipe(admin_engine)


# ---- the page's API ---------------------------------------------------------------------------------------------------------------
def test_the_api_shows_both_languages_and_records_versions_and_decisions(db, settings, admin_engine, clean):
    w = S.world("m47word")
    c = TestClient(create_app(settings=settings, db=db, authn=DevTokenAuthenticator(w.table)))
    S.onboard(c, w)
    _forget(admin_engine)

    def of(v, key):
        return next(x for cat in v["categories"] for s in cat["sides"] for x in s["versions"] if x["notice_sha256"] == key)

    v = c.get(URL, headers=w.h("padmin1")).json()
    assert [s["language_name"] for s in v["categories"][0]["sides"]] == ["English", "Hindi"] and of(v, KEY)["state"] == "draft" and v["missing"] == 10
    body = {**SAID, "decision": "approved", "days": 90, "after": None}
    new = {"category": "general", "language": "en", "text": "For general learning only.", "reason": "shorter than before"}
    for other in [k for k in w.tok if not k.startswith("padmin")]:
        assert c.get(URL, headers=w.h(other)).status_code == 403 and c.post(URL, headers=w.h(other), json=new).status_code == 403, other
        assert c.post(f"{URL}/{KEY}/decision", headers=w.h(other), json=body).status_code == 403, other
    assert c.get(URL).status_code == 401
    done = c.post(f"{URL}/{KEY}/decision", headers=w.h("padmin1"), json=body)
    assert done.status_code == 201, done.text
    assert of(done.json(), KEY)["state"] == "in_force" and lang.approved("hi", NOTICE) == FIRST
    assert c.post(f"{URL}/{KEY}/decision", headers=w.h("padmin1"), json=body).json()["error_code"] == "VERSION_CONFLICT"
    place = {"tenant_id": w.clients[0], "brand_id": f"{w.clients[0]}-one"}
    made = c.post(URL, headers=w.h("padmin1"), json={**new, **place})
    assert made.status_code == 201, made.text
    key = lang.notice_sha256("general", "en", new["text"], *place.values())
    assert (of(made.json(), key)["for_brand"], of(made.json(), key)["state"]) == (place["brand_id"], "draft")
    assert c.post(f"{URL}/{key}/decision", headers=w.h("padmin1"), json={**body, **place}).json()["error_code"] == "SELF_APPROVAL_FORBIDDEN"
    assert c.post(f"{URL}/{key}/decision", headers=w.h("padmin2"), json={**body, **place}).status_code == 201
    assert c.get(URL, headers=w.h("padmin1"), params={"tenant_id": place["tenant_id"]}).status_code == 422
