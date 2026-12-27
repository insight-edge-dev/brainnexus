"""Mission 45 (T07): figures of Google from files and, with stand-ins for everything, over the connector (throwaway database, no
network). The files below are made up in the form Google exports."""

from __future__ import annotations

import base64
import io
import json
import zipfile
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from brain_nexus.connectors import egress as eg
from brain_nexus.connectors.provider_gateway import DEFAULT_REGISTRY, ProviderSpec
from brain_nexus.connectors.search_sources import SOURCES, SourceProblem, clean_subject, own_page, read_export
from brain_nexus.connectors.source_connectors import CONNECTORS
from brain_nexus.core.content_items import ContentError
from brain_nexus.core.search_figures import SearchFigures, Ways
from brain_nexus.tests import m45_content_support as S
from brain_nexus.tests.conftest import T1
from brain_nexus.tests.m44_support import forget_connectors, record_connector

SITE, DAY = "https://www.example.com/", date(2026, 12, 20)
QUERIES = b"Top queries,Clicks,Impressions,CTR,Position\nposition size,12,340,3.53%,4.2\nrisk per trade,,90,,8.1\n"


@pytest.fixture(scope="module")
def c(db, settings, tmp_path_factory, admin_engine):
    S.wipe(admin_engine)
    with S.app(db, settings, tmp_path_factory) as client:
        yield client
    S.wipe(admin_engine)


@pytest.fixture(autouse=True)
def clean(admin_engine):
    yield
    S.wipe(admin_engine)


# ---- reading files ------------------------------------------------------------------------------------------------------------
def test_files_are_read_as_google_gives_them():
    q = read_export("google_search_console", "Queries.csv", QUERIES, SITE, DAY)
    assert [r.subject["query"] for r in q.rows] == ["position size", "risk per trade"]
    assert q.rows[0].figures["clicks"] == 12 and q.rows[1].figures["clicks"] is None  # not given is not zero
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("Queries.csv", QUERIES)
        z.writestr("Dates.csv", b"Date,Clicks,Impressions,CTR,Position\n2026-12-18,3,40,7.5%,5\n")
    assert len(read_export("google_search_console", "x.zip", b.getvalue(), SITE, DAY).rows) == 3
    rep = {"lighthouseVersion": "12.0.0", "fetchTime": "2026-12-19T10:00:00.000Z", "finalDisplayedUrl": SITE + "a", "categories": {"performance": {"score": 0.91}, "seo": {"score": None}},
           "audits": {"largest-contentful-paint": {"numericValue": 1834.4}}}
    (r,) = read_export("google_pagespeed", "r.json", json.dumps(rep).encode(), SITE, DAY).rows
    assert r.figures["performance"] == 91 and r.figures["seo"] is None and r.figures["largest_paint_ms"] == 1834
    t = read_export("google_trends", "t.csv", b"Category: All categories\n\nWeek,forex: (India)\n2026-12-06,57\n2026-12-13,<1\n", "IN", DAY)
    assert [x.figures["interest"] for x in t.rows][0] == 57 and t.rows[1].figures.get("below_one")


@pytest.mark.parametrize(("source", "name", "data", "code"), [
    ("google_search_console", "a.csv", b"Suchanfrage,Klicks\nx,1\n", "COLUMNS_UNKNOWN"),
    ("google_search_console", "a.csv", b"", "FILE_EMPTY"),
    ("google_search_console", "a.csv", b"Date,Clicks,Impressions\n2026-12-24,1,2\n", "DATE_WRONG"),
    ("google_pagespeed", "a.json", b"{}", "NO_LIGHTHOUSE_REPORT"),
    ("google_pagespeed", "a.json", json.dumps({"lighthouseVersion": "1", "categories": {}, "finalUrl": "https://other.example/"}).encode(), "NOT_OWN_PAGE"),
    ("google_search_console", "a.zip", b"PK\x03\x04broken", "FILE_NOT_READABLE")])
def test_a_wrong_file_is_refused_with_its_reason(source, name, data, code):
    with pytest.raises(SourceProblem) as e:
        read_export(source, name, data, SITE, DAY)
    assert e.value.code == code


def test_only_own_addresses():
    s = SOURCES["google_search_console"]
    assert clean_subject(s, "https://www.example.com") == SITE
    for bad in ("http://127.0.0.1/", "https://127.0.0.1/", "javascript:alert(1)", "example"):
        with pytest.raises(SourceProblem):
            clean_subject(s, bad)
    with pytest.raises(SourceProblem):
        own_page(SITE, "https://www.example.com.evil.example/")


def test_every_connector_ships_switched_off():
    assert {k for k in CONNECTORS if k.startswith("google_")} == set(SOURCES)
    assert all(CONNECTORS[k].entitlement == "UNKNOWN_PENDING_OWNER" and k not in DEFAULT_REGISTRY for k in SOURCES)
    assert not any(k.startswith("google_") for k in eg.load_policies(eg.DEFAULT_CONFIG))


# ---- the manual way over the API ---------------------------------------------------------------------------------------------------
REG = {"brand_id": S.A, "source": "google_search_console", "subject": SITE, "rights": "own_site", "rights_note": "The client owns this domain."}


def source(v, key="google_search_console"):
    return next(s for s in v["sources"] if s["key"] == key)


def upload(c, who, i, data=QUERIES, on="2026-12-20", **kw):
    return S.call(c, who, f"search-figures/{i}/files", {"filename": "Queries.csv", "exported_on": on, "content_base64": base64.b64encode(data).decode()}, **kw)


def test_upload_show_remove_and_withdraw(c, db):
    v = S.call(c, "maker", "search-figures", brand_id=S.A)
    assert len(v["sources"]) == 6 and all(any(not n["ok"] for n in s["needs"]) for s in v["sources"]) and not source(v)["connections"]
    (x,) = source(S.call(c, "maker", "search-figures", REG))["connections"]
    assert x["state"] == "registered" and x["rows"] == 0 and x["confirm_blocked"] == "Another person confirms it."
    S.call(c, "maker", "search-figures", REG, code=409, error="ALREADY_CONNECTED")
    i = x["connection_id"]
    (x,) = source(upload(c, "maker", i))["connections"]
    assert x["rows"] == 2 and x["runs"][0]["rows_new"] == 2 and not x["runs"][0]["synthetic"]
    upload(c, "editor", i, code=409, error="FILE_KNOWN")
    upload(c, "maker", i, on=(datetime.now(timezone.utc).date() + timedelta(days=9)).isoformat(), data=QUERIES + b"x,1,1,1%,1\n", code=422, error="DATE_WRONG")
    rows = S.call(c, "viewer", f"search-figures/{i}")["rows"]
    assert rows[0]["figures"]["clicks"] == 12 and rows[1]["figures"]["clicks"] is None and rows[0]["from_file"] == "Queries.csv" and not rows[0]["practice"]
    # nobody asks Google: refused with what is missing, first for the second person, then for the switches
    S.call(c, "maker", f"search-figures/{i}/requests", {}, code=409, error="RIGHT_NOT_CONFIRMED")
    S.call(c, "maker", f"search-figures/{i}/decision", {"confirm": True, "note": "my own word"}, code=409, error="SECOND_PERSON")
    S.call(c, "editor", f"search-figures/{i}/decision", {"confirm": True, "note": "Checked the domain."})
    S.call(c, "maker", f"search-figures/{i}/requests", {}, code=409, error="CONNECTOR_OFF")
    # a wrong file goes with its rows, the line about it stays
    (x,) = source(S.call(c, "maker", f"search-figures/{i}/files/{x['runs'][0]['run_id']}/remove", {}))["connections"]
    assert x["rows"] == 0 and x["runs"][0]["deleted_at"]
    upload(c, "maker", i)
    assert not source(S.call(c, "editor", f"search-figures/{i}/decision", {"confirm": False, "note": "The domain was sold."}))["connections"]
    with db.scoped(T1, S.A) as conn:
        assert conn.execute(text("SELECT count(*) FROM search_observations")).scalar() == 0
    upload(c, "maker", i, data=QUERIES + b"y,1,1,1%,1\n", code=409, error="RIGHT_WITHDRAWN")


def test_who_may_not(c):
    i = source(S.call(c, "maker", "search-figures", REG))["connections"][0]["connection_id"]
    for who in ("viewer", "bot"):
        S.call(c, who, "search-figures", {**REG, "subject": "https://b.example.com/"}, code=403)
        upload(c, who, i, code=403)
    S.call(c, "padmin", f"search-figures/{i}/decision", {"confirm": True, "note": "as the platform"}, code=403)
    for who in ("neighbour", "stranger"):
        S.call(c, who, f"search-figures/{i}", code=404)
        upload(c, who, i, code=404)
        S.call(c, who, "search-figures", brand_id=S.A, code=404)


# ---- the connector with stand-ins ---------------------------------------------------------------------------------------------------
class Answers:
    """Stands in for the network. It never reaches Google."""

    def __init__(self, *answers):
        self.answers, self.calls = list(answers), []

    def request(self, **kw):
        self.calls.append(kw)
        a = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        status, body = a if isinstance(a, tuple) else (200, a)
        return eg.RawResponse(status, {"content-type": "application/json"}, json.dumps(body).encode())


class Vault:
    def resolve(self, ref):
        assert ref.startswith("vault://connectors/google_")
        return "stand-in-access"


def ways(transport, *, killed=lambda _k: False, allowed=True):
    pol = {"google_search_console": eg.ConnectorEgressPolicy.from_dict("google_search_console", {
        "hosts": ["www.googleapis.com"] if allowed else [], "methods": ["POST"]})}
    reg = {k: ProviderSpec(k, "real", "APPROVED", None, None) for k in SOURCES}
    return Ways(registry=reg, resolver=Vault(), fetcher=lambda _db: eg.EgressFetcher(
        pol, transport=transport, resolver=lambda h, p: ["93.184.216.34"], enabled=True, kill_switch=killed))


ONE = {"responseAggregationType": "byPage", "rows": [{"keys": ["risk", SITE + "a"], "clicks": 2, "impressions": 9, "ctr": 0.22, "position": 3.1}]}
ASK = {"pages": [], "terms": [], "country": "IN", "language": "en"}


@pytest.fixture
def person():
    table = {S.TOK[k]: {"brand_id": None, "property_id": None, "human": True, **v} for k, v in S.SPECS.items()}
    return lambda who: S.Accounts(table).authenticate(f"Bearer {S.TOK[who]}")


@pytest.fixture
def ready(c, admin_engine):
    record_connector(admin_engine, "google_search_console")
    i = source(S.call(c, "maker", "search-figures", {**REG, "daily_quota": 30}))["connections"][0]["connection_id"]
    S.call(c, "editor", f"search-figures/{i}/decision", {"confirm": True, "note": "Checked the domain."})
    yield i
    forget_connectors(admin_engine)


def one(v):
    return next(x for s in v["sources"] for x in s["connections"])


def test_a_request_reads_day_by_day_and_marks_the_stand_in(db, settings, ready, person):
    t = Answers(ONE)
    x = one(SearchFigures(db, settings, ways(t)).fetch(person("maker"), ready, **ASK))
    assert len(t.calls) == 28 and x["used_today"] == 28 and x["rows"] == 28 and x["failures"] == 0
    assert x["runs"][0]["outcome"] == "RECEIVED" and x["runs"][0]["synthetic"] is True  # never shown as Google's own word
    assert x["cursor_day"] == (datetime.now(timezone.utc).date() - timedelta(days=3)).isoformat()
    assert all("stand-in-access" not in c["path"] for c in t.calls) and t.calls[0]["method"] == "POST"
    with pytest.raises(ContentError) as e:
        SearchFigures(db, settings, ways(t)).fetch(person("maker"), ready, **ASK)
    assert e.value.code == "STILL_FRESH" and len(t.calls) == 28


@pytest.mark.parametrize(("answer", "code"), [((403, {}), "ACCESS_REFUSED"), ((429, {}), "RATE_LIMITED"), ((500, {}), "SOURCE_FAILED"),
                                              ({"something": "else"}, "ANSWER_NOT_READABLE")])
def test_a_failure_is_a_failure_and_waits(db, settings, ready, person, answer, code):
    f = SearchFigures(db, settings, ways(Answers(answer)))
    x = one(f.fetch(person("maker"), ready, **ASK))
    assert x["last_outcome"] == code and x["rows"] == 0 and x["failures"] == 1 and x["not_before"] and x["cursor_day"] is None
    assert x["runs"][0]["rows_received"] is None  # not "0 rows"
    with pytest.raises(ContentError) as e:
        f.fetch(person("maker"), ready, **ASK)
    assert e.value.code == "WAIT"


def test_what_arrived_before_a_failure_is_kept_and_the_next_try_goes_on_there(db, settings, ready, person, admin_engine):
    x = one(SearchFigures(db, settings, ways(Answers(ONE, ONE, (500, {})))).fetch(person("maker"), ready, **ASK))
    first = datetime.now(timezone.utc).date() - timedelta(days=30)
    assert x["rows"] == 2 and x["cursor_day"] == (first + timedelta(days=1)).isoformat() and x["failures"] == 1
    with admin_engine.begin() as a:
        a.execute(text("UPDATE search_connectors SET not_before = NULL, used_on = NULL"))
    t = Answers(ONE)
    x = one(SearchFigures(db, settings, ways(t)).fetch(person("maker"), ready, **ASK))
    assert len(t.calls) == 26 and x["rows"] == 28 and x["failures"] == 0


def test_the_daily_limit_the_stop_and_the_list_of_addresses_hold(db, settings, ready, person, admin_engine):
    for w in (ways(Answers(ONE), killed=lambda _k: True), ways(Answers(ONE), allowed=False)):
        with pytest.raises(ContentError) as e:
            SearchFigures(db, settings, w).fetch(person("maker"), ready, **ASK)
        assert e.value.code == "CONNECTOR_OFF"
    with admin_engine.begin() as a:
        a.execute(text("UPDATE search_connectors SET used_on = CURRENT_DATE, used_today = 30"))
    with pytest.raises(ContentError) as e:
        SearchFigures(db, settings, ways(Answers(ONE))).fetch(person("maker"), ready, **ASK)
    assert e.value.code == "QUOTA_USED"


def test_without_an_approved_record_nothing_is_asked(db, settings, ready, person, admin_engine):
    today = datetime.now(timezone.utc).date()
    for back in ({"decision": None}, {"decision": "REFUSED"}, {"until": today - timedelta(days=1)}, {"may": ("send",)}, None):
        forget_connectors(admin_engine)
        if back is not None:
            record_connector(admin_engine, "google_search_console", **back)
        t = Answers(ONE)
        with pytest.raises(ContentError) as e:
            SearchFigures(db, settings, ways(t)).fetch(person("maker"), ready, **ASK)
        assert e.value.code == "CONNECTOR_OFF" and "An approved record says" in str(e.value) and not t.calls


# ---- the fetcher: requests with a body ----------------------------------------------------------------------------------------------
def test_a_body_goes_only_where_the_policy_allows_it():
    def f(transport, methods):
        return eg.EgressFetcher({"x": eg.ConnectorEgressPolicy.from_dict("x", {"hosts": ["a.example.org"], "methods": methods})}, transport=transport,
                                resolver=lambda h, p: ["93.184.216.34"], enabled=True)
    t = Answers({"ok": 1})
    with pytest.raises(eg.EgressRefused) as e:
        f(t, ["GET"]).fetch("x", "https://a.example.org/", method="POST", json_body={})
    assert e.value.code == "METHOD_REFUSED" and not t.calls
    f(t, ["POST"]).fetch("x", "https://a.example.org/", method="POST", json_body={"q": 1}, secret_headers={"Authorization": "Bearer s"})
    assert t.calls[0]["method"] == "POST" and json.loads(t.calls[0]["body"]) == {"q": 1}
    with pytest.raises(eg.EgressRefused) as e:
        f(t, ["POST"]).fetch("x", "https://a.example.org/", method="POST", json_body={}, secret_headers={"Authorization": "a\r\nHost: b"})
    assert e.value.code == "HEADER_INVALID"
