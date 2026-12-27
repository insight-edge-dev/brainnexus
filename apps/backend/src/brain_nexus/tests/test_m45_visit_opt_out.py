"""One visit asks not to be measured (Mission 45, C126; migration 0098): from then on it is in no figure and no list, and nothing new of it is
accepted. Over the API and the throwaway database; no website exists."""

from __future__ import annotations

import re
from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

import brain_nexus
from brain_nexus.infra import bootstrap
from brain_nexus.memory import result_learning
from brain_nexus.tests.conftest import T1
from brain_nexus.tests.m44_support import drop_m44_rows
from brain_nexus.tests.test_m40r_migration_0040 import _alembic
from brain_nexus.tests.test_m45_conversions import (  # noqa: F401 (fixtures http, ready)
    B, B2, H, KEY_REF, NOW, PAGE, entry, event, http, journey, piece, ready, report, send, totals, visit)

EVENTS, REV = "/sandbox/v1/conversions/events", "0098_visit_opt_outs"


def stop(v, j="course-real", **kw):
    return event(j, v, kind="opt_out", at=NOW(), **kw)


def both(http, v, j="course-real"):  # noqa: F811
    sale = event(j, v, kind="conversion", at=NOW() - timedelta(seconds=30))
    for e in (event(j, v), sale):
        assert send(http, e).json()["counted"] is True
    return sale


def test_the_visit_leaves_every_figure_and_nothing_new_of_it_is_accepted(http, ready, admin_engine):  # noqa: F811
    before, v = report(http), visit()
    sale = both(http, v)
    assert [e["kind"] for e in report(http)["events"] if e["visit"] == v] == ["conversion", "click"]
    no = stop(v)
    assert send(http, no).json() | {"event_id": ""} == {"event_id": "", "kind": "opt_out", "counted": False, "duplicate": False, "practice": False, "origin": "known"}
    now = report(http)
    assert now["totals"] == before["totals"] and now["opted_out"] == before["opted_out"] + 1
    assert not [e for e in now["events"] if e["visit"] == v]
    assert send(http, no).json()["duplicate"] is True and send(http, stop(v)).json()["duplicate"] is True and report(http)["opted_out"] == now["opted_out"]
    for late in (event(v=v, kind="conversion"), event(v=v), event(v=v, kind="reversal", at=NOW(), reverses=sale["event_id"])):
        r = send(http, late)
        assert (r.status_code, r.json()["error_code"]) == (409, "VISIT_OPTED_OUT"), r.text
    assert send(http, {**event(), "event_id": no["event_id"]}).json()["error_code"] == "EVENT_CONFLICT"  # one key is one report
    with admin_engine.connect() as c:  # what came before stays recorded: the history is append-only, and nothing reads it
        assert c.execute(text("SELECT count(*) FROM visit_events WHERE visit = :v"), {"v": v}).scalar() == 2
        assert c.execute(text("SELECT count(*) FROM counted_visits WHERE visit = :v"), {"v": v}).scalar() == 0


def test_a_visit_can_say_no_before_anything_was_counted(http, ready):  # noqa: F811
    v, before = visit(), totals(http)
    assert send(http, stop(v)).status_code == 200
    assert send(http, event(v=v)).json()["error_code"] == "VISIT_OPTED_OUT" and totals(http) == before


def test_what_the_pieces_and_the_learning_read_leaves_the_visit_out(http, ready, db):  # noqa: F811
    def seen():
        with db.scoped(T1, B) as conn:
            return {p["job_id"]: (p["visits"], p["results"]) for p in result_learning._pieces(conn, T1, B) if p["how"] == "reported"}.get(ready["course-real"], (0, 0))

    v, (clicks, results) = visit(), seen()
    both(http, v)
    assert seen() == (clicks + 1, results + 1)
    send(http, stop(v))
    assert seen() == (clicks, results)


def test_every_reader_asks_the_view_and_only_the_store_reads_the_table():
    """A new reader of ``visit_events`` would count visits that said no: this names it."""
    root, found = Path(brain_nexus.__file__).parent, {}
    for f in root.rglob("*.py"):
        if "tests" in f.parts:
            continue
        code = re.sub(r"\"\s*\n\s*f?\"", "", f.read_text(encoding="utf-8"))  # a statement is written over several lines
        if n := len(re.findall(r"\b(?:FROM|JOIN)\s+visit_events\b", code, re.I)):
            found[f.relative_to(root).as_posix()] = n
    assert found == {"publishing/conversions.py": 2}  # is this key known; what does this visit have already


@pytest.mark.parametrize(("change", "code"), [
    ({"visit": None}, "EVENT_INVALID"), ({"journey": None}, "EVENT_INVALID"), ({"reverses": "e-1"}, "EVENT_INVALID"), ({"visit": "447911123456"}, "EVENT_INVALID"),
    ({"journey": "nobody-knows"}, "JOURNEY_NOT_REGISTERED"), ({"occurred_at": (NOW() + timedelta(hours=1)).isoformat()}, "EVENT_TIME"), ({"person": "x"}, "EVENT_INVALID")])
def test_every_refusal(http, ready, change, code):  # noqa: F811
    r = send(http, {**stop(visit()), **change})
    assert r.status_code >= 400 and r.json()["error_code"] == code, r.text


def test_only_the_source_of_the_visit_or_a_person_with_the_role_says_it(http, ready):  # noqa: F811
    entry(http, "callback_source", "other-site", {"provider": "own-website", "provider_account": "other.example", "destination": PAGE, "key_ref": KEY_REF})
    v = visit()
    both(http, v)
    assert send(http, stop(v), sig="0" * 64).status_code == 401
    assert send(http, stop(v), source="other-site").json()["error_code"] == "SOURCE_OF_ANOTHER_JOURNEY"
    body = {"journey": "course-real", "visit": v, "kind": "opt_out", "occurred_at": NOW().isoformat(), "evidence_ref": "letter of 27 December"}
    for who in ("client", "bot"):
        assert http.post(EVENTS, headers=H(who), json=body).status_code == 403
    assert http.post(EVENTS, headers=H("ed"), json={**body, "evidence_ref": "a@b.example"}).json()["error_code"] == "PERSONAL_DATA"
    assert http.post(EVENTS, headers=H("ed"), json={**body, "visit": visit()}).json()["error_code"] == "ORDER"  # a mistyped code is no visit
    before = totals(http)["reported"]
    r = http.post(EVENTS, headers=H("ed"), json=body)
    assert r.status_code == 200 and (r.json()["kind"], r.json()["counted"]) == ("opt_out", False), r.text
    assert totals(http)["reported"] == (before[0] - 1, before[1] - 1, before[2])
    assert http.post(EVENTS, headers=H("ed"), json=body).json()["duplicate"] is True


def test_it_is_never_too_late_to_say_no(http, admin_engine, ready):  # noqa: F811
    entry(http, "callback_source", "short-site", {"provider": "own-website", "provider_account": "short.example", "destination": PAGE, "key_ref": KEY_REF})
    entry(http, "journey", "short-lived", journey(piece(admin_engine, real=True), source="short-site"))
    v = visit()
    for e in (event("short-lived", v), event("short-lived", v, kind="conversion", at=NOW())):
        assert send(http, e, source="short-site").json()["counted"] is True
    entry(http, "journey", "short-lived", action="REVOKE")
    entry(http, "callback_source", "short-site", action="REVOKE")
    before = totals(http)["reported"]
    assert send(http, event("short-lived"), source="short-site").json()["error_code"] == "SOURCE_ENDED"
    assert send(http, stop(v, "short-lived"), source="short-site").status_code == 200
    assert totals(http)["reported"] == (before[0] - 1, before[1] - 1, before[2])


def test_another_brand_is_untouched_and_sees_nothing(http, ready, db):  # noqa: F811
    v = visit()
    both(http, v)
    before = totals(http)
    # the same journey name and the same code in another brand: its word does not count here
    with db.scoped(T1, B2) as conn:
        conn.execute(text("INSERT INTO visit_opt_outs (opt_out_id, tenant_id, brand_id, journey, visit, recorded_via, provider, account_name, report_key, occurred_at,"
                          " recorded_by, body_sha256) VALUES (gen_random_uuid(), :t, :b, 'course-real', :v, 'callback', 'p', 'a2', 'k-other', now(), 'x', repeat('0', 64))"),
                     {"t": T1, "b": B2, "v": v})
        assert conn.execute(text("SELECT count(*) FROM counted_visits")).scalar() == 0  # the view keeps the walls of its tables
        assert conn.execute(text("SELECT count(*) FROM visit_opt_outs WHERE brand_id = :b"), {"b": B}).scalar() == 0
    assert totals(http) == before
    with pytest.raises(DBAPIError), db.scoped(T1, B2) as conn:
        conn.execute(text("DELETE FROM visit_opt_outs WHERE visit = :v"), {"v": v})


def test_the_migration_refuses_to_count_the_visits_again(settings, admin_engine):
    drop_m44_rows(admin_engine)
    try:
        with admin_engine.begin() as c:
            c.execute(text("SET LOCAL session_replication_role = replica"))
            c.execute(text("INSERT INTO visit_opt_outs (opt_out_id, tenant_id, brand_id, journey, visit, recorded_via, provider, account_name, report_key, occurred_at,"
                           " recorded_by, body_sha256) VALUES (gen_random_uuid(), 't', 'b', 'course', 'visit-one', 'callback', 'p', 'a', 'k', now(), 'x', repeat('0', 64))"))
        with pytest.raises(DBAPIError, match="VISIT_OPT_OUTS_PRESENT"):
            _alembic("downgrade", f"{REV}-1")
        with admin_engine.connect() as c:
            assert c.execute(text("SELECT relrowsecurity AND relforcerowsecurity FROM pg_class WHERE relname = 'visit_opt_outs'")).scalar()
            assert "security_invoker=true" in str(c.execute(text("SELECT reloptions FROM pg_class WHERE relname = 'counted_visits'")).scalar())
            assert c.execute(text("SELECT rule FROM privacy_rules WHERE table_name = 'visit_opt_outs'")).scalar() == "ERASE"
        drop_m44_rows(admin_engine)
        _alembic("downgrade", f"{REV}-1")
        with admin_engine.connect() as c:
            assert c.execute(text("SELECT to_regclass('visit_opt_outs'), to_regclass('counted_visits')")).one() == (None, None)
            assert c.execute(text("SELECT count(*) FROM privacy_rules WHERE table_name = 'visit_opt_outs'")).scalar() == 0
        _alembic("upgrade", REV)
    finally:
        drop_m44_rows(admin_engine)
        bootstrap.migrate(settings)
