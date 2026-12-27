"""Which registered pages one visit opens (Mission 45, C127; migration 0100): only under a consent that covers it, only plain registered addresses,
only within one visit, shown as sums. Over the API and the throwaway database; no website exists."""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

import brain_nexus
from brain_nexus.infra import bootstrap
from brain_nexus.publishing import page_path
from brain_nexus.tests.conftest import T1
from brain_nexus.tests.m44_support import drop_m44_rows
from brain_nexus.tests.test_m40r_migration_0040 import _alembic
from brain_nexus.tests.test_m45_conversions import (  # noqa: F401 (fixtures http, ready)
    B, B2, H, KEY_REF, NOW, PAGE, entry, event, http, journey, piece, ready, report, send, totals, visit)

REV, LESSON, PRICES = "0100_visit_pages", "https://shop.example/lesson", "https://shop.example/prices"
J = "course-path"


@pytest.fixture(scope="module")
def path(http, ready, admin_engine):  # noqa: F811
    """The journey whose consent covers the pages of a visit; the other journeys of the brand have a consent without it."""
    for p in (LESSON, PRICES, "https://other.example/page"):
        entry(http, "destination", p, {"regulated": False})
    entry(http, "consent", "website-pages", {"basis": "consent banner", "purpose": "measuring results and pages", "pages": True})
    entry(http, "journey", J, journey(piece(admin_engine, real=True), consent="website-pages"))
    entry(http, "journey", "practice-path", journey(piece(admin_engine, real=False), consent="website-pages"))


def page(v, url, step, j=J, at=None, **kw):
    return event(j, v, kind="page", at=at or NOW(), page=url, step=step, **kw)


def clicked(http, j=J, **kw):  # noqa: F811
    v = visit()
    assert send(http, event(j, v, **kw)).json()["counted"] is True
    return v


def paths(http, j=J):  # noqa: F811
    return next(x for x in report(http)["journeys"] if x["journey"] == j)["paths"]


def test_pages_are_shown_as_sums_from_five_visits_and_never_as_the_way_of_one(http, path):  # noqa: F811
    before = totals(http)
    for i in range(5):
        v = clicked(http)
        assert send(http, page(v, PAGE, 1)).json() | {"event_id": ""} == {
            "event_id": "", "kind": "page", "counted": True, "duplicate": False, "practice": False, "origin": "known"}
        for url, step in ((LESSON, 2), (LESSON, 3), (PRICES, 4)) if i < 4 else ((LESSON, 2),):  # loaded again is one step
            assert send(http, page(v, url, step)).status_code == 200
    (got,) = paths(http)
    assert got == {"how": "reported", "visits": 5, "pages": [{"page": LESSON, "visits": 5}], "moves": [{"came_from": PAGE, "page": LESSON, "visits": 5}], "rare": 1}
    assert send(http, page(v, PRICES, 3)).status_code == 200  # the fifth visit goes there too
    (got,) = paths(http)
    assert got["pages"] == [{"page": LESSON, "visits": 5}, {"page": PRICES, "visits": 5}] and got["rare"] == 0
    assert {"came_from": LESSON, "page": PRICES, "visits": 5} in got["moves"]
    after = totals(http)
    assert after["reported"] == (before["reported"][0] + 5, *before["reported"][1:])  # a page is no click and no result
    assert "page" not in {e["kind"] for e in report(http)["events"]} and paths(http, "course-real") == []


def test_what_is_kept_is_coarse(http, path, admin_engine):  # noqa: F811
    v = clicked(http)
    assert send(http, page(v, LESSON + "/", 1)).status_code == 200
    with admin_engine.connect() as c:
        r = c.execute(text("SELECT * FROM visit_pages WHERE visit = :v"), {"v": v}).mappings().one()
    assert r["page"] == LESSON and (r["opened_hour"].minute, r["opened_hour"].second) == (0, 0)
    assert not {"created_at", "occurred_at", "evidence_ref"} & set(r)  # no exact time anywhere
    assert page_path.hour(datetime(2027, 1, 2, 5, 40, tzinfo=timezone(timedelta(hours=5, minutes=30)))) == datetime(2027, 1, 2, 0, tzinfo=timezone.utc)


@pytest.mark.parametrize(("change", "status", "code"), [
    ({"page": LESSON + "?mail=a"}, 422, "PAGE_ADDRESS"), ({"page": LESSON + "#x"}, 422, "PAGE_ADDRESS"), ({"page": "http://shop.example/lesson"}, 422, "PAGE_ADDRESS"),
    ({"page": "https://a@shop.example/lesson"}, 422, "PAGE_ADDRESS"), ({"page": "https://shop.example/not-registered"}, 409, "DESTINATION_NOT_REGISTERED"),
    ({"page": "https://other.example/page"}, 409, "PAGE_OF_ANOTHER_SITE"), ({"step": 21}, 409, "PATH_FULL"), ({"step": 0}, 409, "PATH_FULL"),
    ({"step": "1"}, 400, "EVENT_INVALID"), ({"step": True}, 400, "EVENT_INVALID"), ({"step": None}, 400, "EVENT_INVALID"), ({"page": None}, 400, "EVENT_INVALID"),
    ({"person": "x"}, 400, "EVENT_INVALID"), ({"journey": None}, 422, "EVENT_INVALID"), ({"visit": "447911123456"}, 422, "EVENT_INVALID"),
    ({"reverses": "e-1"}, 422, "EVENT_INVALID"), ({"journey": "nobody-knows"}, 404, "JOURNEY_NOT_REGISTERED")])
def test_every_refusal(http, path, change, status, code):  # noqa: F811
    r = send(http, {**page(clicked(http), LESSON, 1), **change})
    assert (r.status_code, r.json()["error_code"]) == (status, code), r.text


def test_only_under_a_consent_that_covers_it_and_only_after_the_click(http, path):  # noqa: F811
    assert send(http, page(clicked(http, "course-real"), LESSON, 1, j="course-real")).json()["error_code"] == "PATH_NOT_ALLOWED"
    assert send(http, page(visit(), LESSON, 1)).json()["error_code"] == "ORDER"  # nothing without its click
    old = clicked(http, at=NOW() - timedelta(hours=13))
    assert send(http, page(old, LESSON, 1)).json()["error_code"] == "VISIT_OVER"  # a code that lives longer would join two visits
    r = http.post("/sandbox/v1/registries/consent/entries", headers=H("ed"), json={
        "subject_key": "bad", "action": "RECORD", "value": {"basis": "banner", "purpose": "pages", "pages": "yes"}})
    assert (r.status_code, r.json()["error_code"]) == (422, "VALIDATION_FAILED")


def test_one_place_has_one_page_and_a_repeated_report_changes_nothing(http, path):  # noqa: F811
    v = clicked(http)
    first = page(v, LESSON, 1)
    assert send(http, first).json()["counted"] is True and send(http, first).json()["duplicate"] is True
    assert send(http, {**first, "page": PRICES}).json()["error_code"] == "EVENT_CONFLICT"
    assert send(http, page(v, PRICES, 1)).json()["error_code"] == "ALREADY_COUNTED"
    assert send(http, {**event(J), "event_id": first["event_id"]}).json()["error_code"] == "EVENT_CONFLICT"  # one key is one report


def test_only_the_website_of_the_journey_reports_pages(http, path):  # noqa: F811
    v = clicked(http)
    assert send(http, page(v, LESSON, 1), sig="0" * 64).status_code == 401
    entry(http, "callback_source", "path-site", {"provider": "own-website", "provider_account": "path.example", "destination": PAGE, "key_ref": KEY_REF})
    assert send(http, page(v, LESSON, 1), source="path-site").json()["error_code"] == "SOURCE_OF_ANOTHER_JOURNEY"
    body = {"journey": J, "visit": v, "kind": "page", "occurred_at": NOW().isoformat(), "evidence_ref": "a list of pages"}
    assert http.post("/sandbox/v1/conversions/events", headers=H("ed"), json=body).status_code == 422  # people record no pages


def test_a_visit_that_says_no_leaves_the_sums_and_gets_no_page_any_more(http, path):  # noqa: F811
    v = clicked(http)
    assert send(http, page(v, LESSON, 1)).status_code == 200
    before = paths(http)[0]["visits"]
    assert send(http, event(J, v, kind="opt_out", at=NOW())).status_code == 200
    assert paths(http)[0]["visits"] == before - 1
    assert send(http, page(v, PRICES, 2)).json()["error_code"] == "VISIT_OPTED_OUT"


def test_practice_stands_apart(http, path):  # noqa: F811
    v = clicked(http, "practice-path")
    assert send(http, page(v, LESSON, 1, j="practice-path")).json()["practice"] is True
    assert paths(http, "practice-path") == [{"how": "practice", "visits": 1, "pages": [], "moves": [], "rare": 1}]


def test_the_consent_ends_it_at_once(http, path, admin_engine):  # noqa: F811
    entry(http, "consent", "short-consent", {"basis": "banner", "purpose": "pages", "pages": True})
    entry(http, "journey", "short-path", journey(piece(admin_engine, real=True), consent="short-consent"))
    v = clicked(http, "short-path")
    assert send(http, page(v, LESSON, 1, j="short-path")).status_code == 200
    entry(http, "consent", "short-consent", action="REVOKE")
    assert send(http, page(v, PRICES, 2, j="short-path")).json()["error_code"] == "CONSENT_MISSING"


def test_another_brand_sees_nothing_and_the_table_keeps_its_rows(http, path, db):  # noqa: F811
    assert send(http, page(clicked(http), LESSON, 1)).status_code == 200
    with db.scoped(T1, B2) as conn:
        assert conn.execute(text("SELECT (SELECT count(*) FROM visit_pages) + (SELECT count(*) FROM counted_pages)")).scalar() == 0
    assert all(j["paths"] == [] for j in report(http, "ed2")["journeys"])
    for sql in ("DELETE FROM visit_pages", "UPDATE visit_pages SET step = 20"):
        with pytest.raises(DBAPIError), db.scoped(T1, B) as conn:
            conn.execute(text(sql))
    for column, value in (("page", "'https://shop.example/x?mail=a'"), ("opened_hour", "'2027-01-02T05:40Z'"), ("step", "21")):
        with pytest.raises(DBAPIError, match="check constraint"), db.scoped(T1, B) as conn:
            cols = [c for c in conn.execute(text("SELECT column_name FROM information_schema.columns WHERE table_name = 'visit_pages'")).scalars()]
            new = {"page_event_id": "gen_random_uuid()", "report_key": "'k-check'", "visit": "'v-check-visit'", column: value}
            conn.execute(text(f"INSERT INTO visit_pages ({', '.join(cols)}) SELECT {', '.join(new.get(c, c) for c in cols)} FROM visit_pages LIMIT 1"))


def test_every_reader_asks_the_view():
    root, found = Path(brain_nexus.__file__).parent, {}
    for f in root.rglob("*.py"):
        if "tests" not in f.parts and (n := len(re.findall(r"\b(?:FROM|JOIN)\s+visit_pages\b", re.sub(r"\"\s*\n\s*f?\"", "", f.read_text(encoding="utf-8")), re.I))):
            found[f.relative_to(root).as_posix()] = n
    assert found == {"publishing/conversions.py": 1, "publishing/page_path.py": 1}  # is this key known; which places has this visit


def test_the_migration_refuses_to_lose_pages_and_goes_both_ways(settings, admin_engine):
    drop_m44_rows(admin_engine)
    try:
        with admin_engine.begin() as c:
            c.execute(text("SET LOCAL session_replication_role = replica"))
            c.execute(text("INSERT INTO visit_pages (page_event_id, tenant_id, brand_id, journey, journey_entry_id, visit, step, landing, page, opened_hour, consent_entry,"
                           " synthetic, provider, account_name, report_key, recorded_by, body_sha256) VALUES (gen_random_uuid(), 't', 'b', 'course', gen_random_uuid(),"
                           " 'visit-one', 1, :p, :p, '2027-01-02T05:00Z', 'c', false, 'p', 'a', 'k', 'x', repeat('0', 64))"), {"p": PAGE})
        with pytest.raises(DBAPIError, match="VISIT_PAGES_PRESENT"):
            _alembic("downgrade", f"{REV}-1")
        with admin_engine.connect() as c:
            assert c.execute(text("SELECT relrowsecurity AND relforcerowsecurity FROM pg_class WHERE relname = 'visit_pages'")).scalar()
            assert "security_invoker=true" in str(c.execute(text("SELECT reloptions FROM pg_class WHERE relname = 'counted_pages'")).scalar())
            assert c.execute(text("SELECT rule FROM privacy_rules WHERE table_name = 'visit_pages'")).scalar() == "ERASE"
        drop_m44_rows(admin_engine)
        _alembic("downgrade", f"{REV}-1")
        with admin_engine.connect() as c:
            assert c.execute(text("SELECT to_regclass('visit_pages'), to_regclass('counted_pages')")).one() == (None, None)
        _alembic("upgrade", REV)
    finally:
        drop_m44_rows(admin_engine)
        bootstrap.migrate(settings)


