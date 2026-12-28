"""Countries, licences and trading signals through the application (PROPOSED ADR-0081, migration 0130; throwaway database): one page and one
confirmation for a country, drafts count for nothing, who may do what, a signal from its first word to its recall, and that nothing opens without the
acceptance of the amendment. Invented people, countries, licences and prices; nothing is posted."""

from __future__ import annotations

import secrets
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from sqlalchemy import text

from brain_nexus.core import amendments, finance_records
from brain_nexus.core import financial_eligibility as E
from brain_nexus.core import market_data as M
from brain_nexus.core import trading_signals as TS
from brain_nexus.core.clients import operator_tenant
from brain_nexus.core.human_session import AGENT_MARKERS
from brain_nexus.scenarios import inprocess
from brain_nexus.tests.conftest import B1, B3, T1, T2
from brain_nexus.tests.m44_support import drop_m44_rows
from brain_nexus.tests.test_m47_signal_values import NOTICE, TEXTS

URL = "/sandbox/v1/finance"
OP = "the platform"
WHO = {"owner": (["platform_admin"], OP, None), "platform_reviewer": (["financial_reviewer"], OP, None), "robot": (["platform_admin"], OP, None), "writer": (["brand_editor"], T1, B1), "reviewer": (["financial_reviewer"], T1, B1),
       "writes_and_reviews": (["brand_editor", "financial_reviewer"], T1, B1), "boss": (["tenant_admin"], T1, None), "biller": (["billing_approver"], T1, None), "other_writer": (["brand_editor"], T2, B3),
       "other_boss": (["tenant_admin"], T2, None)}
TODAY = datetime.now(timezone.utc).date()
SOURCE = {"title": "Example authority, rules", "url": "https://example.org/rules", "looked_on": TODAY.isoformat()}
COUNTRY = {"languages": ["en", "hi"], "kinds": {"trading_signal": "policy", "market_analysis": "policy"}, "asset_classes": ["commodities"], "licences_needed": "A registration as research analyst.",
           "disclosures": "The approved risk notice.", "reaches_viewers_elsewhere": "no", "limited_audience": "no", "sources": [SOURCE]}
ADVISER = {"name": "Example Adviser", "qualification": "as stated by the adviser", "confirmation": "Letter of this week, confirms the rules written here."}
LICENCE = {"country": "AA", "holder": "Example Research Ltd", "what": "Research analyst", "number": "R-1", "authority": "Example authority", "register_url": "https://example.org/register", "kinds": ["trading_signal"], "asset_classes": ["commodities"]}
END = (TODAY + timedelta(days=200)).isoformat()


@pytest.fixture
def x(db, settings, admin_engine, monkeypatch):
    for k in AGENT_MARKERS:
        monkeypatch.delenv(k, raising=False)
    drop_m44_rows(admin_engine)
    tok = {k: secrets.token_urlsafe(32) for k in WHO}
    http = inprocess.build_client(settings, db, {tok[k]: {"actor_id": f"{k}@bn.test", "roles": roles, "tenant_id": operator_tenant() if t == OP else t, "brand_id": b, "property_id": None, "human": k != "robot"}
                                                 for k, (roles, t, b) in WHO.items()})

    def call(k, method, path, body=None, status=None, **params):
        r = http.request(method, URL + path, headers={"Authorization": f"Bearer {tok[k]}"}, params=params, **({"json": body} if body is not None else {}))
        want = status or (201 if method == "POST" and path.partition("/check")[1] == "" and not path.endswith(("/approve", "/correct", "/recall")) else 200)
        assert r.status_code == want, (r.status_code, r.text[:1500])
        return r.json()

    def country(cc="AA", k="owner", status=201, value=None, **kw):
        return call(k, "POST", f"/countries/{cc}", {"value": {**COUNTRY, **(value or {})}, "confirm": True, "full_name": "Olga Owner", "adviser": ADVISER, "ends_on": END, **kw}, status)

    yield SimpleNamespace(call=call, country=country, http=http)
    drop_m44_rows(admin_engine)


def values(**kw) -> dict:
    now = datetime.now(timezone.utc)
    return {"instrument": "XAUUSD", "asset_class": "commodities", "market": "Spot metals", "exchange": "Example Exchange", "currency": "USD", "direction": "long", "analysis_at": (now - timedelta(seconds=30)).isoformat(),
            "market_data_at": (now - timedelta(seconds=60)).isoformat(), "timeframe": "1d", "entry_low": "2398.50", "entry_high": "2400.00", "stop_loss": "2380", "targets": ["2430", "2450.5"], "texts": TEXTS, "sources": [SOURCE],
            "confidence": "medium", "expires_at": (now + timedelta(days=2)).isoformat(), "countries": ["AA"], "platform": "youtube", "responsible": "Example Research Ltd", "origin": "ai", **kw}


def codes(s) -> set[str]:
    return {r["code"] for r in s["reasons"]}


@pytest.fixture
def everything(x, monkeypatch):
    """Every record is there, as facts of this throwaway database or of the seams of the other parts. ``price``: what the invented source says."""
    now = datetime.now(timezone.utc)
    price = {"p": "2401", "age": 5}
    feed = M.LicensedFeed("feed", "Example Feed", {"XAUUSD": {"asset_class": "commodities", "exchange": "Example Exchange", "currency": "USD", "symbol": "GC"}},
                          lambda s: {"p": price["p"], "t": (datetime.now(timezone.utc) - timedelta(seconds=price["age"])).isoformat(), "s": s}, {"price": "p", "exchange_time": "t", "symbol": "s"})
    monkeypatch.setattr(M, "_SOURCES", {"feed": feed})
    x.country()
    x.call("owner", "POST", "/sources/feed", {"value": {"provider": "Example Feed", "licence": "Contract 1", "may_show": "yes", "asset_classes": ["commodities"], "exchanges": ["Example Exchange"], "attribution": "Prices: Example Feed"},
                                              "confirm": True, "full_name": "Olga Owner"})
    x.call("boss", "POST", "/licences", {"value": LICENCE, "confirm": True, "full_name": "Bela Boss"})
    state = {"acceptance": "a decision of this test", "compliance": True}
    monkeypatch.setattr(amendments, "accepted", lambda conn, part: state["acceptance"])
    monkeypatch.setattr(E, "notice", lambda conn, t, b, lang: NOTICE[lang])
    monkeypatch.setattr(E, "policies", lambda *a: ({"category": "financial", "decided_at": now, "valid_until": None, "qualification_stated": "as stated"},))
    monkeypatch.setattr(E, "_platform", lambda *a: (False, "allowed"))
    monkeypatch.setattr(TS, "_compliance", lambda *a: state["compliance"])
    x.price, x.state = price, state
    return x


# ---- records -------------------------------------------------------------------------------------------------------------------------------
def test_a_country_is_not_verified_until_one_person_confirmed_one_complete_page(x, db):
    assert x.call("owner", "GET", "/records/jurisdiction")["items"] == []
    s = x.call("owner", "POST", "/countries/AA", {"value": {}, "confirm": False})["items"][0]  # a draft may be empty, and counts for nothing
    assert s["state"] == "draft" and s["in_force"] is None and s["newest"]["decision"] is None
    r = x.country(status=409, value={"sources": [], "licences_needed": ""}, adviser=None, ends_on=None)
    assert r["error_code"] == "RECORD_INCOMPLETE" and r["details"]["missing"] == ["an official source", "which licence or registration is needed", "the written confirmation of the adviser", "an end date"]
    assert x.country(status=422, full_name="Olga")["error_code"] == "FULL_NAME_REQUIRED"
    assert x.country(status=422, ends_on=(TODAY - timedelta(days=1)).isoformat())["error_code"] == "VALIDATION_FAILED"
    x.country("AAA", status=422)
    s = x.country()["items"][0]
    assert s["state"] == "authorized" and s["in_force"]["version"] == 2 and s["in_force"]["decision"]["person_name"] == "Olga Owner" and s["in_force"]["decision"]["adviser_confirmation"].startswith("Letter")
    s = x.call("platform_reviewer", "POST", "/countries/AA", {"value": {**COUNTRY, "languages": ["en"]}, "confirm": False})["items"][0]
    assert s["state"] == "authorized" and s["newest"]["version"] == 3 and s["in_force"]["version"] == 2  # a later draft changes nothing
    with db.scoped(T1, B1) as conn:  # inside a client's own connection, whose scope comes back
        assert finance_records.countries(conn)["AA"]["value"]["languages"] == ["en", "hi"]
        assert conn.execute(text("SELECT current_setting('app.tenant_id') || '|' || current_setting('app.brand_id')")).scalar_one() == f"{T1}|{B1}"
    s = x.call("owner", "POST", "/withdraw", {"kind": "jurisdiction", "record_id": s["in_force"]["record_id"], "reason": "the law changed", "full_name": "Olga Owner"})["items"][0]
    assert s["state"] == "withdrawn" and s["in_force"] is None and [v["version"] for v in s["versions"]] == [3, 2, 1]
    assert x.country("BB", ends_on=(TODAY + timedelta(days=5)).isoformat())["items"][1]["in_force"]["ends_soon"] is True  # a reminder, no stop


def test_who_may_write_what(x, monkeypatch):
    for k in ("writer", "reviewer", "boss", "other_boss"):
        assert x.country(k=k, status=403)["error_code"] == "PLATFORM_ONLY" and x.call(k, "GET", "/records/market_data", status=403)["error_code"] == "PLATFORM_ONLY"
    assert x.country(k="robot", status=403)["error_code"] in ("PLATFORM_ONLY", "PERSON_REQUIRED")
    body = {"value": LICENCE, "confirm": True, "full_name": "Bela Boss"}
    assert x.call("writer", "POST", "/licences", body, 403)["error_code"] == "CLIENT_ADMIN_REQUIRED" and x.call("owner", "POST", "/licences", body, 422)["error_code"] == "CLIENT_REQUIRED"
    assert x.call("other_boss", "POST", "/licences", {**body, "tenant_id": T1}, 403)["error_code"] == "SCOPE_DENIED"
    assert x.call("boss", "POST", "/licences", body)["items"][0]["state"] == "authorized" and x.call("owner", "GET", "/records/licence", tenant_id=T1)["items"][0]["subject_key"] == "AA:R-1"
    assert x.call("other_boss", "GET", "/records/licence")["items"] == []
    assert x.call("boss", "POST", "/licences", {**body, "value": {**LICENCE, "what": "token sk-" + "a1B2" * 12}}, 422)
    monkeypatch.setenv("CLAUDECODE", "1")
    assert x.country(status=409)["error_code"] == "AGENT_OR_CI_SESSION"
    x.call("owner", "POST", "/countries/AA", {"value": COUNTRY, "confirm": False})  # a draft is no approval


def test_a_new_kind_of_instrument_and_a_new_country_are_data(x, everything):
    assert "carbon" not in x.call("writer", "GET", "/signals")["asset_classes"]
    x.call("owner", "POST", "/instruments/carbon", {"value": {"name": "Emission rights", "fresh_seconds": 600}, "confirm": True, "full_name": "Olga Owner"})
    assert "carbon" in x.call("writer", "GET", "/signals")["asset_classes"]
    x.country("ZZ", value={"asset_classes": ["carbon"]})
    s = x.call("writer", "POST", "/signals", {"signal": values(asset_class="carbon", countries=["ZZ"])})
    assert "COUNTRY_NOT_THIS_INSTRUMENT" not in codes(s) and "COUNTRY_NOT_VERIFIED" not in codes(s) and "LICENCE_MISSING" in codes(s)
    kind = x.call("owner", "GET", "/records/asset_class")["items"][0]["in_force"]["record_id"]
    x.call("owner", "POST", "/withdraw", {"kind": "asset_class", "record_id": kind, "reason": "not used any more", "full_name": "Olga Owner"})
    assert "carbon" not in x.call("writer", "GET", "/signals")["asset_classes"]


# ---- signals ---------------------------------------------------------------------------------------------------------------------------------
def test_today_every_signal_is_held_and_says_why(x):
    """With nothing but the program: no acceptance, no country, no licence, no licensed price."""
    s = x.call("writer", "POST", "/signals", {"signal": values()})
    assert s["state"] == "held" and s["risk_reward"] == ["1.50", "2.52"] and s["price"] is None
    assert {"AMENDMENT_NOT_ACCEPTED", "COUNTRY_NOT_VERIFIED", "LICENCE_MISSING", "MARKET_DATA_MISSING", "COMPLIANCE_NOT_PASSED", "POLICY_MISSING", "PLATFORM_RULES_NOT_KNOWN", "NOTICE_MISSING"} <= codes(s)
    assert next(r for r in s["reasons"] if r["code"] == "COUNTRY_NOT_VERIFIED")["country"] == "AA" and "Example Feed" not in str(s)
    t = x.call("writer", "POST", "/signals", {"signal": values(instrument="TEST-GOLD", exchange="Test", entry_low="99", entry_high="101", stop_loss="90", targets=["120"], texts={"en": {
        "analysis": "An invented example for trying the page.", "invalidation": "A close below 90 ends this idea.", "uncertainty": "Everything in this example is invented."}})})
    assert t["state"] == "held" and t["price"]["test"] and "MARKET_DATA_TEST" in codes(t)


def test_nothing_opens_without_the_acceptance_even_with_every_record(everything):
    x = everything
    x.state["acceptance"] = None
    s = x.call("writer", "POST", "/signals", {"signal": values()})
    assert s["state"] == "held" and codes(s) == {"AMENDMENT_NOT_ACCEPTED"}


def test_a_signal_from_its_first_word_to_its_recall(everything, db):
    x = everything
    s = x.call("writer", "POST", "/signals", {"signal": values()})
    assert s["state"] == "eligible" and s["reasons"] == [] and s["price"]["test"] is False and "Prices: Example Feed" in s["words"][0]["text"] and s["may_approve"] is False
    sid, sha = s["signal_id"], s["words"][0]["sha256"]
    ask = lambda h=sha, platform="youtube", b=B1, t=T1: _gate(db, t, b, platform, h)  # noqa: E731
    assert ask() is None and ask("0" * 64) is None and ask(platform="x") == TS.HELD and ask(t=T2, b=B3) is None
    # everything is asked again right before the send
    for change in ({"p": "2379"}, {"p": "2401", "age": 4000}, {"p": None, "age": 5}):
        x.price.update(change)
        assert ask() == TS.HELD, change
    x.price.update(p="2401", age=5)
    x.state["compliance"] = False
    assert ask() == TS.HELD
    x.state.update(compliance=True, acceptance=None)
    assert ask() == TS.HELD
    x.state["acceptance"] = "a decision of this test"
    rec = x.call("owner", "GET", "/records/jurisdiction")["items"][0]["in_force"]["record_id"]
    with db.scoped(T1, B1) as conn:
        TS.mark_published(conn, signal_id=sid, version=1, asset_sha256=sha, receipt="post 1", actor_id="engine")
        with pytest.raises(ValueError):
            TS.mark_published(conn, signal_id=sid, version=1, asset_sha256="0" * 64, receipt="post 2", actor_id="engine")
    s = x.call("writer", "GET", "/signals")["items"][0]
    assert s["state"] == "published" and s["history"][-1]["receipt"] == "post 1" and not s["may_check"]
    x.call("owner", "POST", "/withdraw", {"kind": "jurisdiction", "record_id": rec, "reason": "the law changed", "full_name": "Olga Owner"})
    assert ask() == TS.HELD
    # a correction ends the old words at once; the new ones are asked again
    s = x.call("writer", "POST", f"/signals/{sid}/correct", {"version": 1, "signal": values(stop_loss="2379"), "reason": "the stop was wrong"})
    assert s["version"] == 2 and s["state"] == "held" and codes(s) >= {"COUNTRY_ENDED", "AUDIENCE_WORLDWIDE", "AUDIENCE_NOT_LIMITED"} and ask() == TS.OVER
    assert x.call("writer", "POST", f"/signals/{sid}/recall", {"version": 1, "reason": "too late"}, 409)["error_code"] == "SIGNAL_NOT_CURRENT"
    s = x.call("reviewer", "POST", f"/signals/{sid}/recall", {"version": 2, "reason": "no longer right"})
    assert s["state"] == "recalled" and not s["may_correct"] and _gate(db, T1, B1, "youtube", s["words"][0]["sha256"]) == TS.OVER
    assert x.call("writer", "POST", f"/signals/{sid}/check", {"version": 2}, 409)["error_code"] == "SIGNAL_STEP"


def _gate(db, tenant, brand, platform, sha):
    with db.scoped(tenant, brand) as conn:
        return TS.publish_refusal(conn, tenant, brand, platform, sha)


def test_another_qualified_person_approves_exactly_the_words_that_were_shown(everything):
    x = everything
    x.country(value={"kinds": {"trading_signal": "each_piece"}})
    s = x.call("writes_and_reviews", "POST", "/signals", {"signal": values()})
    assert s["state"] == "held" and codes(s) == {"QUALIFIED_APPROVAL_MISSING"} and not s["may_approve"]
    path, body = f"/signals/{s['signal_id']}/approve", {"version": 1, "full_name": "Rita Reviewer", "qualification_stated": "as stated", "words_sha256": [w["sha256"] for w in s["words"]]}
    assert x.call("writes_and_reviews", "POST", path, body, 409)["error_code"] == "SIGNAL_SAME_PERSON"
    for k in ("writer", "boss", "owner"):
        assert x.call(k, "POST", path, body, 403)["error_code"] == "FORBIDDEN"
    assert x.call("reviewer", "POST", path, {**body, "words_sha256": ["0" * 64]}, 409)["error_code"] == "SIGNAL_OTHER_WORDS"
    assert x.call("reviewer", "GET", "/signals")["items"][0]["may_approve"]
    x.call("reviewer", "POST", path, body)
    assert x.call("writer", "POST", f"/signals/{s['signal_id']}/check", {"version": 1})["state"] == "eligible"


def test_an_ended_signal_is_over_and_the_record_says_so(everything, admin_engine, db):
    x = everything
    s = x.call("writer", "POST", "/signals", {"signal": values()})
    with admin_engine.begin() as c:  # what a test cannot wait for; no code of the application can do this
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("UPDATE trading_signals SET analysis_at = now() - interval '3 days', market_data_at = now() - interval '3 days', expires_at = now() - interval '1 minute' WHERE signal_id = :s"), {"s": s["signal_id"]})
    assert x.call("writer", "GET", "/signals")["items"][0]["state"] == "expired" and _gate(db, T1, B1, "youtube", s["words"][0]["sha256"]) == TS.OVER
    s = x.call("writer", "POST", f"/signals/{s['signal_id']}/check", {"version": 1})
    assert s["state"] == "expired" and [h["event"] for h in s["history"]][-1] == "expired" and s["may_correct"] and not s["may_check"]


def test_wrong_values_are_refused_before_anything_is_stored_and_clients_stay_apart(x):
    for bad in ({"stop_loss": "2410"}, {"targets": ["2390"]}, {"asset_class": "unheard_of"}, {"expires_at": datetime.now(timezone.utc).isoformat()}):
        assert x.call("writer", "POST", "/signals", {"signal": values(**bad)}, 422)["error_code"] == "SIGNAL_WRONG"
    x.call("writer", "POST", "/signals", {"signal": {**values(), "risk_reward": ["9"]}}, 422)
    assert x.call("writer", "GET", "/signals")["items"] == []
    s = x.call("writer", "POST", "/signals", {"signal": values()})
    assert x.call("other_writer", "GET", "/signals")["items"] == [] and x.call("other_writer", "POST", f"/signals/{s['signal_id']}/check", {"version": 1}, 404)["error_code"] == "NOT_FOUND"
    x.call("other_writer", "GET", "/signals", status=403, tenant_id=T1)
    for k in ("biller", "reviewer", "owner"):
        assert x.call(k, "POST", "/signals", {"signal": values()}, 403)["error_code"] == "FORBIDDEN"
    seen = x.call("owner", "GET", "/signals", tenant_id=T1, brand_id=B1)
    assert len(seen["items"]) == 1 and not seen["may_write"] and not any(seen["items"][0][k] for k in ("may_check", "may_approve", "may_correct", "may_recall"))


def test_a_text_can_be_tried_and_nothing_is_stored(x, admin_engine):
    r = x.call("writer", "POST", "/check-text", {"text": "Buy gold at 2400, target 2450.", "language": "en", "called": "education"}, 200)
    assert r["group"] == "trading_signal" and r["decision"] == "HELD" and {c["id"]: c["state"] for c in r["checks"]}["kind"] == "block"
    assert x.call("writer", "POST", "/check-text", {"text": "पक्का मुनाफा, कोई नुकसान नहीं होगा।", "language": "hi"}, 200)["decision"] == "BLOCKED"
    r = x.call("writer", "POST", "/check-text", {"text": "What is inflation?", "language": "en"}, 200)
    assert r["group"] == "education" and {y["code"] for y in r["reasons"]} == {"PLATFORM_RULES_NOT_KNOWN", "COMPLIANCE_NOT_PASSED"}
    with admin_engine.connect() as c:
        assert c.execute(text("SELECT count(*) FROM trading_signals")).scalar_one() == 0
