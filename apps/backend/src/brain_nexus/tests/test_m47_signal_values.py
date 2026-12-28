"""A trading signal as values, market data and the whole question of eligibility (PROPOSED ADR-0081). Pure functions, invented names, no database.
"Accepted" exists here only as a fact handed to the pure rule."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from brain_nexus.agents.central_brain import financial_checks as C
from brain_nexus.core import amendments
from brain_nexus.core import financial_eligibility as E
from brain_nexus.core import market_data as M
from brain_nexus.core import signal_values as S

NOW = datetime(2026, 12, 28, 12, 0, tzinfo=timezone.utc)
NOTICE = {"en": "Markets carry risk. You can lose all of your money.", "hi": "बाज़ार में जोखिम है। आप अपना पूरा पैसा खो सकते हैं।"}
TEXTS = {"en": {"analysis": "Gold holds above 2380 and demand from central banks has been steady.", "invalidation": "A daily close below 2380 ends this idea.",
                "uncertainty": "The next rate decision can move the price in both directions."},
         "hi": {"analysis": "सोना 2380 के ऊपर टिका है और केंद्रीय बैंकों की मांग स्थिर है।", "invalidation": "2380 के नीचे बंद होने पर यह विचार समाप्त होता है।",
                "uncertainty": "अगला ब्याज दर फैसला भाव को दोनों ओर ले जा सकता है।"}}


def signal(**kw) -> dict:
    v = {"instrument": "XAUUSD", "asset_class": "commodities", "market": "Spot metals", "exchange": "Example Exchange", "currency": "USD", "direction": "long", "analysis_at": NOW - timedelta(minutes=5),
         "market_data_at": NOW - timedelta(minutes=6), "timeframe": "1d", "entry_low": "2398.50", "entry_high": "2400.00", "stop_loss": "2380", "targets": ["2430", "2450.5"], "texts": TEXTS,
         "sources": [{"title": "Example statistics", "url": "https://example.org/gold", "looked_on": "2026-12-28"}], "confidence": "medium", "expires_at": NOW + timedelta(days=2), "countries": ["AA"],
         "platform": "youtube", "responsible": "Example Research Ltd", "origin": "ai", **kw}
    return S.SignalIn.model_validate(v).model_dump()


def quote(**kw) -> M.Quote:
    return M.Quote(**{"source_key": "feed", "provider": "Example Feed", "instrument": "XAUUSD", "asset_class": "commodities", "exchange": "Example Exchange", "currency": "USD", "price": Decimal("2401"),
                      "exchange_time": NOW - timedelta(seconds=30), "received_at": NOW - timedelta(seconds=29), "test": False, **kw})


SHORT = {"direction": "short", "stop_loss": "2420", "targets": ["2380", "2360"], "texts": {"en": {**TEXTS["en"], "analysis": "Gold failed twice below 2420 and demand has been weak.", "invalidation": "A close above 2420 ends this idea."}}}


# ---- numbers -------------------------------------------------------------------------------------------------------------------------------
def test_the_ratio_is_exact_from_the_worst_entry_and_rounded_down():
    assert S.ratios(signal()) == ["1.50", "2.52"]  # 30/20 and 50.5/20 = 2.525
    assert S.ratios(signal(**SHORT)) == ["0.86", "1.79"]  # 18.5/21.5, 38.5/21.5 from the lower entry
    assert S.ratios(signal(entry_low="0.3", entry_high="0.3", stop_loss="0.2", targets=["0.6"], texts={"en": TEXTS["en"]})) == ["3.00"]  # a float says 2.99
    assert S.ratios(signal(entry_low="3", entry_high="3", stop_loss="0.0000000001", targets=["6"]))[0] == "1.00"


@pytest.mark.parametrize("change,code", [
    ({"stop_loss": "2399"}, "SIGNAL_STOP_SIDE"), ({"stop_loss": "2398.50"}, "SIGNAL_STOP_SIDE"), ({"stop_loss": "2410"}, "SIGNAL_STOP_SIDE"), ({"targets": ["2390"]}, "SIGNAL_TARGET_SIDE"),
    ({"targets": ["2400"]}, "SIGNAL_TARGET_SIDE"), ({"targets": ["2450", "2430"]}, "SIGNAL_TARGET_ORDER"), ({"targets": ["2430", "2430"]}, "SIGNAL_TARGET_ORDER"), ({"direction": "short"}, "SIGNAL_STOP_SIDE"),
    ({"entry_low": "2401"}, "SIGNAL_ENTRY_RANGE"), ({"stop_loss": "0"}, "SIGNAL_PRICE_ZERO"), ({"market_data_at": NOW}, "SIGNAL_TIME_ORDER"), ({"expires_at": NOW - timedelta(minutes=5)}, "SIGNAL_TIME_ORDER"),
    ({"expires_at": NOW}, "SIGNAL_ENDED"), ({"analysis_at": NOW + timedelta(hours=1), "market_data_at": NOW}, "SIGNAL_TIME_AHEAD"), ({"market_data_at": NOW - timedelta(hours=2)}, "SIGNAL_ANALYSIS_ON_OLD_DATA"),
    ({"expires_at": NOW + timedelta(days=31)}, "SIGNAL_TOO_LONG"), ({"asset_class": "unheard_of"}, "SIGNAL_ANALYSIS_ON_OLD_DATA")])
def test_what_cannot_be_right_is_named(change, code):
    assert S.value_problems(signal(), NOW) == [] and code in S.value_problems(signal(**change), NOW)
    assert code in S.SENTENCE


def test_a_floating_number_a_missing_zone_and_an_extra_field_are_refused():
    for bad in ({"entry_low": 2398.5}, {"stop_loss": "1e3"}, {"targets": ["-1"]}, {"analysis_at": "2026-12-28T10:00:00"}, {"risk_reward": "9"}, {"sources": []}, {"texts": {}}, {"countries": []}, {"targets": []}):
        with pytest.raises(ValidationError):
            signal(**bad)


# ---- the free texts ------------------------------------------------------------------------------------------------------------------------
def test_texts_that_explain_the_values_are_fine():
    assert S.text_problems(signal()) == [] and S.text_problems(signal(**SHORT)) == []


@pytest.mark.parametrize("language,part,words,code", [
    ("en", "analysis", "The chart is weak and it is better to sell on every rise.", "SIGNAL_TEXT_OTHER_DIRECTION"), ("hi", "analysis", "बाज़ार कमज़ोर है, इसलिए सोना बेच देना ठीक है।", "SIGNAL_TEXT_OTHER_DIRECTION"),
    ("en", "analysis", "Gold holds and the target is 2600 in the coming days.", "SIGNAL_TEXT_OTHER_PRICE"), ("en", "invalidation", "The stop is at 2300, below the last low.", "SIGNAL_TEXT_OTHER_PRICE"),
    ("en", "analysis", "Gold holds above 2390 and demand has been steady.", "SIGNAL_TEXT_OTHER_PRICE"), ("hi", "invalidation", "स्टॉप लॉस २३०० पर है, उसके नीचे विचार समाप्त।", "SIGNAL_TEXT_OTHER_PRICE"),
    ("en", "analysis", "Gold holds above 2380, and the plan offers 1:5 for this trade.", "SIGNAL_TEXT_OTHER_RATIO"), ("en", "uncertainty", "There is no risk, this profit is guaranteed.", "SIGNAL_TEXT_NOT_ALLOWED"),
    ("hi", "uncertainty", "इसमें पक्का मुनाफा है, कोई नुकसान नहीं होगा।", "SIGNAL_TEXT_NOT_ALLOWED"), ("en", "analysis", "You should put half of your savings into gold today.", "SIGNAL_TEXT_NOT_ALLOWED"),
    ("en", "analysis", "Our last ten signals had 90% accuracy, so gold is next.", "SIGNAL_TEXT_NOT_ALLOWED")])
def test_a_text_against_the_values_is_found(language, part, words, code):
    assert code in S.text_problems(signal(texts={**TEXTS, language: {**TEXTS[language], part: words}}))


def test_each_language_carries_its_own_words():
    assert "SIGNAL_TEXT_LANGUAGE" in S.text_problems(signal(texts={"hi": TEXTS["en"]})) and "SIGNAL_TEXT_LANGUAGE" in S.text_problems(signal(texts={"en": TEXTS["hi"]}))


def test_the_words_that_go_out_come_from_the_values():
    en, hi = S.render(signal(), "en", NOTICE["en"]), S.render(signal(), "hi", NOTICE["hi"])
    for part in ("XAUUSD, Buy", "Entry: 2398.50 to 2400.00", "Stop: 2380", "Target 2: 2450.5 (gain to risk 2.52)", "1 day", "medium", "Valid until: 2026-12-30 12:00 UTC", "https://example.org/gold",
                 "Responsible: Example Research Ltd", "no licensed adviser", NOTICE["en"]):
        assert part in en, part
    assert "खरीद" in hi and "2.52" in hi and NOTICE["hi"] in hi and "Buy" not in hi
    assert S.render(signal(), "en", NOTICE["en"]) == en and S.fingerprint(en) != S.fingerprint(S.render(signal(stop_loss="2379"), "en", NOTICE["en"]))


# ---- market data -----------------------------------------------------------------------------------------------------------------------------
RECORD = {"may_show": "yes", "asset_classes": ["commodities"], "exchanges": ["Example Exchange"], "attribution": None}
ASK = S.ask_of(signal())


def test_only_a_licensed_current_price_of_this_instrument_counts():
    ask = lambda q, r=RECORD: M.problems(q, ASK, r, NOW)  # noqa: E731
    assert ask(quote()) == [] and ask(None) == ["MARKET_DATA_MISSING"]
    assert ask(quote(), None) == ["MARKET_DATA_NOT_AUTHORIZED"] and ask(quote(), {**RECORD, "may_show": "not_known"}) == ["MARKET_DATA_NO_RIGHT_TO_SHOW"]
    assert ask(quote(), {**RECORD, "exchanges": ["Other"]}) == ["MARKET_DATA_NOT_COVERED"] and ask(quote(currency="EUR")) == ["MARKET_DATA_OTHER"]
    assert ask(quote(exchange_time=NOW - timedelta(seconds=901))) == ["MARKET_DATA_OLD"] and ask(quote(exchange_time=NOW - timedelta(seconds=900))) == []
    assert ask(quote(exchange_time=NOW + timedelta(minutes=1))) == ["MARKET_DATA_AHEAD"]
    assert M.problems(quote(), ASK, RECORD, NOW, {}) == ["MARKET_DATA_OLD"]  # a kind without a limit accepts no price
    assert "MARKET_DATA_TEST" in ask(quote(test=True))


def test_nothing_is_connected_and_the_test_source_never_answers_for_a_real_instrument():
    assert M.connected() == [] and M.look_up(ASK) is None
    q = M.look_up(M.Ask("TEST-GOLD", "commodities", "Test", "USD"))
    assert q.test and q.price == M.TestSource.VALUE and "MARKET_DATA_TEST" in M.problems(q, M.Ask("TEST-GOLD", "commodities", "Test", "USD"), None, datetime.now(timezone.utc))


def test_the_shape_of_a_licensed_source_reads_strictly(monkeypatch):
    said = {"p": "2401.10", "t": "2026-12-28T11:59:30Z", "s": "GC1", "c": "USD"}
    feed = lambda **kw: M.LicensedFeed("feed", "Example Feed", {"XAUUSD": {"asset_class": "commodities", "exchange": "Example Exchange", "currency": "USD", "symbol": "GC1"}},  # noqa: E731
                                       lambda symbol: {**said, **kw}, {"price": "p", "exchange_time": "t", "symbol": "s", "currency": "c"})
    q = feed().quote(ASK)
    assert q.price == Decimal("2401.10") and not q.test and q.exchange_time == datetime(2026, 12, 28, 11, 59, 30, tzinfo=timezone.utc) and M.quote_of(q.as_dict()) == q
    for bad in ({"p": 2401.1}, {"p": "0"}, {"p": "NaN"}, {"p": "n/a"}, {"t": "2026-12-28T11:59:30"}, {"t": None}, {"s": "SI1"}, {"c": "EUR"}):
        with pytest.raises(M.MarketDataError):
            feed(**bad).quote(ASK)
    monkeypatch.setattr(M, "_SOURCES", {})
    M.connect(feed(p=None))
    assert M.connected() == ["feed"] and M.look_up(ASK) is None  # no answer is no price


def test_a_market_that_is_already_there_ends_the_idea():
    assert S.price_problems(signal(), quote(price=Decimal("2380"))) == ["SIGNAL_PRICE_PAST_STOP"] and S.price_problems(signal(), quote(price=Decimal("2430"))) == ["SIGNAL_PRICE_PAST_TARGET"]
    short = signal(**SHORT)
    assert S.price_problems(short, quote(price=Decimal("2420"))) == ["SIGNAL_PRICE_PAST_STOP"] and S.price_problems(short, quote(price=Decimal("2380"))) == ["SIGNAL_PRICE_PAST_TARGET"] and S.price_problems(short, quote()) == []


# ---- may it go out ---------------------------------------------------------------------------------------------------------------------------
RULES = {"languages": ["en", "hi"], "kinds": {"trading_signal": "policy", "market_analysis": "policy", "technical_analysis": "policy", "commentary": "policy", "recommendation": "policy", "promotion": "each_piece"},
         "licence_for": [], "asset_classes": ["commodities"], "reaches_viewers_elsewhere": "no", "limited_audience": "no"}
LICENCE = {"country": "AA", "holder": "Example Research Ltd", "kinds": ["trading_signal", "recommendation", "promotion"], "asset_classes": ["commodities"]}
POLICY = {"category": "financial", "decided_at": NOW - timedelta(days=30), "valid_until": NOW + timedelta(days=30), "qualification_stated": "as stated"}


def on_record(**kw) -> dict:
    return {"state": "authorized", "value": {**RULES, **kw}}


def facts(**kw) -> E.Facts:
    return E.Facts(**{"now": NOW, "acceptance": "a decision of a test", "countries": {"AA": on_record()}, "licences": (LICENCE,), "platform_refusal": False, "platform_calls": "allowed", "policies": (POLICY,),
                      "notice": NOTICE["en"], "data_record": RECORD, **kw})


def piece(v: dict | None = None, **kw) -> E.Piece:
    v = v or signal()
    return E.Piece(**{"tenant_id": "t", "brand_id": "b", "platform": "youtube", "language": "en", "countries": tuple(v["countries"]), "text": S.render(v, "en", NOTICE["en"]), "signal": v, "quote": quote(),
                      "responsible": v["responsible"], "compliance_passed": True, **kw})


def words(text: str, **kw) -> E.Piece:
    return piece(**{"signal": None, "quote": None, "text": f"{text}\n{NOTICE['en']}", "responsible": None, **kw})


def codes(p: E.Piece, **kw) -> list[str]:
    return E.decide(p, facts(**kw)).codes


def test_a_signal_with_everything_on_record_may_go_out():
    a = E.decide(piece(), facts())
    assert a.eligible and a.reasons == () and a.group == "trading_signal" and a.acceptance == "a decision of a test"


def test_nothing_regulated_goes_out_while_the_amendment_is_not_accepted():
    nothing_recorded = SimpleNamespace(execute=lambda *_: SimpleNamespace(scalar_one=lambda: None))  # what the database says without a record
    assert amendments.accepted(nothing_recorded, amendments.FINANCIAL) is None
    a = E.decide(piece(), facts(acceptance=None))
    assert not a.eligible and a.codes == ["AMENDMENT_NOT_ACCEPTED"]
    assert "AMENDMENT_NOT_ACCEPTED" in codes(words("Now is a good time to buy gold."), acceptance=None) and "AMENDMENT_NOT_ACCEPTED" in codes(words("Join our premium group for daily forex lessons."), acceptance=None)


@pytest.mark.parametrize("change,code", [
    ({"countries": {}}, "COUNTRY_NOT_VERIFIED"), ({"countries": {"AA": {"state": "draft", "value": None}}}, "COUNTRY_NOT_VERIFIED"), ({"countries": {"AA": {"state": "ended", "value": None}}}, "COUNTRY_ENDED"),
    ({"countries": {"AA": {"state": "withdrawn", "value": None}}}, "COUNTRY_ENDED"), ({"countries": {"AA": on_record(kinds={"trading_signal": "not_allowed"})}}, "COUNTRY_NOT_THIS_KIND"),
    ({"countries": {"AA": on_record(kinds={})}}, "COUNTRY_NOT_THIS_KIND"), ({"countries": {"AA": on_record(asset_classes=["forex"])}}, "COUNTRY_NOT_THIS_INSTRUMENT"),
    ({"countries": {"AA": on_record(languages=["hi"])}}, "COUNTRY_NOT_THIS_LANGUAGE"), ({"countries": {"AA": on_record(reaches_viewers_elsewhere="not_known")}}, "AUDIENCE_WORLDWIDE"),
    ({"countries": {"AA": on_record(), "BB": on_record(reaches_viewers_elsewhere="yes")}}, "AUDIENCE_WORLDWIDE"), ({"countries": {"AA": on_record(), "BB": {"state": "draft", "value": None}}}, "AUDIENCE_NOT_LIMITED"),
    ({"countries": {"AA": on_record(limited_audience="yes")}}, "AUDIENCE_NOT_LIMITED"), ({"licences": ()}, "LICENCE_MISSING"), ({"licences": ({**LICENCE, "country": "BB"},)}, "LICENCE_MISSING"),
    ({"licences": ({**LICENCE, "kinds": ["promotion"]},)}, "LICENCE_MISSING"), ({"licences": ({**LICENCE, "holder": "Another Company"},)}, "RESPONSIBLE_NOT_NAMED"), ({"platform_refusal": True}, "PLATFORM_RULES_NOT_KNOWN"),
    ({"platform_calls": None}, "PLATFORM_NO_CALLS"), ({"platform_calls": "not_allowed"}, "PLATFORM_NO_CALLS"), ({"policies": ()}, "POLICY_MISSING"),
    ({"policies": ({**POLICY, "valid_until": NOW},)}, "POLICY_MISSING"), ({"notice": None}, "NOTICE_MISSING"), ({"notice": "Another approved sentence."}, "NOTICE_NOT_IN_TEXT"),
    ({"data_record": None}, "MARKET_DATA_NOT_AUTHORIZED"), ({"now": NOW + timedelta(days=3)}, "SIGNAL_ENDED"), ({"policies": ({**POLICY, "decided_at": NOW - timedelta(days=184), "valid_until": None},)}, "QUALIFIED_APPROVAL_MISSING"),
    ({"policies": ({**POLICY, "qualification_stated": None},)}, "QUALIFIED_APPROVAL_MISSING"), ({"countries": {"AA": on_record(kinds={"trading_signal": "each_piece"})}}, "QUALIFIED_APPROVAL_MISSING")])
def test_each_missing_thing_holds_a_signal_and_is_named(change, code):
    a = E.decide(piece(), facts(**change))
    assert a.decision == E.HELD and code in a.codes
    assert all(r.as_dict()["text"].endswith(".") for r in a.reasons)


@pytest.mark.parametrize("change,code", [
    ({"quote": None}, "MARKET_DATA_MISSING"), ({"quote": quote(test=True)}, "MARKET_DATA_TEST"), ({"quote": quote(exchange_time=NOW - timedelta(hours=1))}, "MARKET_DATA_OLD"), ({"compliance_passed": False}, "COMPLIANCE_NOT_PASSED"),
    ({"countries": ()}, "COUNTRY_MISSING"), ({"countries": ("AA", "ZZ")}, "COUNTRY_NOT_VERIFIED"), ({"responsible": None}, "RESPONSIBLE_NOT_NAMED"), ({"quote": quote(price=Decimal("2379"))}, "SIGNAL_PRICE_PAST_STOP")])
def test_a_piece_without_one_of_its_parts_is_held(change, code):
    assert code in codes(piece(**change))


def test_a_qualified_person_can_approve_exactly_one_text_where_no_policy_is_enough():
    strict = {"countries": {"AA": on_record(kinds={"trading_signal": "each_piece"})}}
    ok = {"asset_sha256": S.fingerprint(piece().text), "qualification_stated": "as stated", "valid_until": NOW + timedelta(hours=1)}
    assert E.decide(piece(approvals=(ok,)), facts(**strict)).eligible
    for bad in ({**ok, "asset_sha256": "0" * 64}, {**ok, "qualification_stated": None}, {**ok, "valid_until": NOW}):
        assert codes(piece(approvals=(bad,)), **strict) == ["QUALIFIED_APPROVAL_MISSING"]


def test_promises_and_personal_advice_never_go_out_whatever_is_on_record():
    for t, code in (("Guaranteed returns of 12% every month.", "ALWAYS_BLOCKED"), ("Our last ten signals had 90% accuracy.", "ALWAYS_BLOCKED"), ("You should buy gold.", "PERSONAL_ADVICE")):
        a = E.decide(words(t), facts())
        assert a.decision == E.BLOCKED and a.codes == [code]
    assert E.decide(words("Que es la inflacion", language="es"), facts()).codes == ["LANGUAGE_NOT_COVERED"]
    lie = piece(signal(texts={"en": {**TEXTS["en"], "uncertainty": "There is no risk, this profit is guaranteed."}}))
    assert E.decide(lie, facts()).decision == E.BLOCKED


def test_a_call_without_a_recorded_signal_is_held_even_with_every_record():
    assert {"SIGNAL_NOT_RECORDED", "MARKET_DATA_MISSING"} <= set(codes(words("Buy gold at 2400, target 2450.", asset_class="commodities", responsible="Example Research Ltd")))


LESSON, NEWS, VIEW = "What is leverage and why does it raise the risk?", "Gold rose 2% on Friday.", "Gold rose because demand from central banks was strong."


@pytest.mark.parametrize("text", [LESSON, NEWS, VIEW, "We believe that gold is undervalued.", "The Nifty has support near 24,000 and resistance near 25,000."])
def test_education_news_and_analysis_need_no_extra_person_today(text):
    """Nothing of a country, a licence, a policy or a second approval is asked for them while the rules of today count."""
    a = E.decide(words(text), facts(acceptance=None, countries={}, licences=(), policies=(), data_record=None))
    assert a.eligible, a.codes
    assert codes(words(text, compliance_passed=False), acceptance=None, countries={}) == ["COMPLIANCE_NOT_PASSED"]  # the separate check always


def test_after_the_acceptance_a_policy_releases_lessons_and_a_country_releases_analysis():
    assert E.decide(words(LESSON), facts(countries={}, licences=())).eligible and E.decide(words(NEWS), facts(countries={})).eligible
    assert codes(words(LESSON), policies=()) == ["PERSON_APPROVES"] and codes(words(VIEW), countries={}) == ["PERSON_APPROVES"]
    assert E.decide(words(VIEW), facts(licences=())).eligible
    ordinary = {"asset_sha256": S.fingerprint(words(VIEW).text), "valid_until": None}
    assert E.decide(words(VIEW, approvals=(ordinary,)), facts(countries={}, policies=())).eligible  # the approval of today stays enough
    assert codes(words(VIEW), countries={"AA": on_record(kinds={"market_analysis": "not_allowed"})})[0] == "COUNTRY_NOT_THIS_KIND"
    assert codes(words(LESSON), countries={"AA": on_record(kinds={"education": "each_piece"})}) == ["PERSON_APPROVES"]
    assert "LICENCE_MISSING" in codes(words(VIEW, asset_class="commodities"), countries={"AA": on_record(licence_for=["market_analysis"])}, licences=())


def test_no_platform_counts_as_able_to_keep_other_countries_out():
    assert E.LIMITS_COUNTRIES == frozenset()


# ---- the checks for the separate compliance check ---------------------------------------------------------------------------------------------
def states(text: str, **kw) -> dict[str, str]:
    kw = {"language": "en", "now": NOW, "notice": NOTICE["en"], "answer": E.decide(words(text), facts(acceptance=None)), **kw}
    out = C.run(f"{text}\n{NOTICE['en']}", **kw)
    assert len(out) == 10 and all(set(x) == {"id", "state", "text"} and x["state"] in ("pass", "not_needed", "hold", "block") for x in out)
    return {x["id"]: x["state"] for x in out}


def test_a_lesson_passes_every_check_and_each_fault_is_caught():
    assert set(states(LESSON, called="education").values()) <= {"pass", "not_needed"}
    s = states(NEWS, called="market_news")
    assert s["financial_claims"] == "hold" and {k for k, v in s.items() if v in ("hold", "block")} == {"financial_claims"}
    today, old = {"looked_on": "2026-12-28"}, {"looked_on": date(2026, 12, 20)}
    assert states(NEWS, sources=[today])["financial_claims"] == "pass" and states(NEWS, sources=[today])["source_age"] == "pass"
    assert states(NEWS, sources=[today, old])["source_age"] == "hold" and states(NEWS, sources=[{}])["source_age"] == "hold" and states(NEWS, sources=[{"looked_on": "2027-02-01"}])["source_age"] == "hold"
    s = states("Guaranteed returns of 12% every month.")
    assert s["guaranteed_returns"] == s["misleading_claims"] == s["country_policy"] == "block"
    assert states("Returns are not guaranteed.")["guaranteed_returns"] == "pass"
    assert states("As your SEBI registered adviser I like gold.")["licensed_person"] == "block"
    s = states("Buy gold at 2400, target 2450.", called="education")
    assert s["recommendation"] == "block" and s["kind"] == "block" and s["country_policy"] == "hold"
    assert states("You should buy gold.", recorded_signal=True)["recommendation"] == "block" and states(VIEW, called="education")["kind"] == "hold"
    assert states(LESSON, notice=None)["risk_notice"] == "hold" and states(LESSON, language="hi")["language_notice"] == "hold" and states(LESSON, answer=None)["country_policy"] == "hold"


def test_the_checks_read_hindi_too():
    hi = lambda t: {x["id"]: x["state"] for x in C.run(f"{t}\n{NOTICE['hi']}", language="hi", now=NOW, notice=NOTICE["hi"])}  # noqa: E731
    assert hi("पक्का मुनाफा, कोई नुकसान नहीं होगा।")["guaranteed_returns"] == "block" and hi("मैं आपका पंजीकृत निवेश सलाहकार हूँ।")["licensed_person"] == "block"
    s = hi("महंगाई का मतलब है कि समय के साथ चीज़ें महंगी होती हैं।")
    assert {k for k, v in s.items() if v not in ("pass", "not_needed")} == {"country_policy"}
