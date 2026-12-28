"""When the readers of a channel come (Mission 45, C040): worked out from counted visits only, and used by a proposed plan. The visits are rows in the
throwaway database, written as if a website had reported them; no website exists."""

from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from brain_nexus.publishing import active_times as A
from brain_nexus.tests.conftest import B2 as CAL_BRAND
from brain_nexus.tests.conftest import P_B2, T1
from brain_nexus.tests.test_calendar_pipeline import BASE, WA3, _approve, _entry, _full, _idem, client  # noqa: F401 (fixture client)
from brain_nexus.tests.test_calendar_pipeline import H as CAL_H
from brain_nexus.tests.test_calendar_pipeline import H_WHOLE
from brain_nexus.tests.test_m45_conversions import B, B2, H, http, piece  # noqa: F401 (fixture http)

JOBS = [f"job-{i}" for i in range(3)]


def came(hour: int, n: int, *, days: int = 16, jobs=JOBS) -> list[A.Visit]:
    """``n`` visits in this hour (UTC), spread over days and pieces."""
    return [(datetime(2026, 12, 1 + (i + hour) % days, hour, (7 * i) % 60, tzinfo=timezone.utc), jobs[(i + hour) % len(jobs)]) for i in range(n)]


def quiet_day() -> list[A.Visit]:
    return [v for h in range(24) for v in came(h, 2)]


# ---- the rule ------------------------------------------------------------------------------------------------------------------
def test_too_few_figures_say_so_and_name_no_time():
    none = A.look([], "UTC")
    assert (none["state"], none["times"], none["visits"]) == ("too_few", [], 0) and "60 visits (there are 0)" in none["text"]
    for few, word in ((came(9, 59), "visits"), (came(9, 90, days=13), "days with visits"), (came(9, 90, jobs=JOBS[:2]), "published pieces with visits")):
        got = A.look(few, "UTC")
        assert got["state"] == "too_few" and got["times"] == [] and word in got["text"], got


def test_a_time_stands_out_on_the_clock_of_the_channel():
    found = A.look(quiet_day() + came(14, 30) + came(15, 20), "Asia/Kolkata")
    assert found["state"] == "known" and [(t["start"], t["end"]) for t in found["times"]] == [("19:00", "22:00")]
    assert A.look(quiet_day() + came(14, 30), "UTC")["times"] == [{"start": "14:00", "end": "15:00", "visits": 32, "hours": 1}]
    over = A.look(quiet_day() + came(23, 30) + came(0, 30), "UTC")["times"]
    assert [(t["start"], t["end"], t["hours"]) for t in over] == [("23:00", "01:00", 2)]  # over midnight it is one time


def test_no_time_is_named_when_none_stands_out():
    even = A.look([v for h in range(24) for v in came(h, 5)], "UTC")
    assert (even["state"], even["times"]) == ("none", []) and "no time of the day stands out" in even["text"]
    one_day = [(datetime(2026, 12, 3, 14, i % 60, tzinfo=timezone.utc), JOBS[i % 3]) for i in range(40)]
    assert A.look(quiet_day() + one_day, "UTC")["state"] == "none"  # one busy day is no habit
    assert A.look(quiet_day() + came(14, 40, jobs=JOBS[:1]), "UTC")["state"] == "none"  # nor is one busy piece


def config(**kw):
    return {"slots": ["09:00", "18:00"], "source": "default", "posts_per_week": 7, "quiet_from": None, "quiet_to": None, "timezone": "UTC", **kw}


def test_what_a_person_saved_is_never_replaced():
    known, few = A.look(quiet_day() + came(14, 30), "UTC"), A.look([], "UTC")
    assert A.slots_for(config(), known)[0] == ["14:00"]
    assert A.slots_for(config(posts_per_week=14), known)[0] == ["09:00", "14:00"]
    slots, why = A.slots_for(config(source="configured"), known)
    assert slots == ["09:00", "18:00"] and "none of them" in why
    assert A.slots_for(config(source="configured", slots=["09:00", "14:30"]), known)[0] == ["14:30"]  # the saved minute stays
    assert A.slots_for(config(quiet_from="13:00", quiet_to="16:00"), known)[0] == ["09:00", "18:00"]
    for c in (config(), config(source="configured")):
        slots, why = A.slots_for(c, few)
        assert slots == ["09:00", "18:00"] and "Too few figures" in why


# ---- the stored visits -----------------------------------------------------------------------------------------------------------
def visits(admin_engine, jobs, n, *, brand=B, hour=14, via="callback", synthetic=False, kind="click", back=0):
    today = datetime.now(timezone.utc).replace(hour=hour, minute=5, second=0, microsecond=0)
    names = [f"m45at-{uuid.uuid4().hex}" for _ in range(n)]
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text(
            "INSERT INTO visit_events (event_id, tenant_id, brand_id, journey, journey_entry_id, job_id, destination, consent_entry, recorded_via, provider, account_name,"
            " report_key, visit, kind, occurred_at, synthetic, recorded_by, evidence_ref, body_sha256) VALUES (gen_random_uuid(), :t, :b, 'm45at-link', gen_random_uuid(),"
            " CAST(:j AS uuid), 'https://shop.example/', 'c-1', :via, 'own-website', 'shop.example', :v, :v, :k, :at, :syn, 'm45at', :ev, :h)"),
            [{"t": T1, "b": brand, "j": jobs[i % len(jobs)], "via": via, "v": v, "k": kind, "at": today - timedelta(days=1 + back + i % 16), "syn": synthetic,
              "ev": "letter" if via == "person" else None, "h": uuid.uuid4().hex * 2} for i, v in enumerate(names)])
    return names


@pytest.fixture(autouse=True)
def no_visits_left(admin_engine):
    yield
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("DELETE FROM visit_opt_outs WHERE visit LIKE 'm45at-%'"))
        c.execute(text("DELETE FROM visit_events WHERE visit LIKE 'm45at-%'"))


def times(http, name="ed", platform="whatsapp", code=200, **params):  # noqa: F811
    r = http.get(f"{BASE}/active-times", headers=H(name), params=params)
    assert r.status_code == code, r.text
    return r.json() if code != 200 else next(x for x in r.json()["items"] if x["platform"] == platform)


def test_only_counted_visits_of_the_own_brand_are_used(http, admin_engine):  # noqa: F811
    jobs = [piece(admin_engine, real=True) for _ in range(3)]
    before = times(http)
    assert before["state"] == "too_few" and before["times"] == [] and before["since_days"] == A.WINDOW_DAYS
    visits(admin_engine, jobs, 80, synthetic=True)  # practice
    visits(admin_engine, jobs, 80, via="person")  # somebody typed the time in
    visits(admin_engine, jobs, 80, back=A.WINDOW_DAYS)  # too long ago
    visits(admin_engine, [piece(admin_engine, real=True, brand=B2)], 80, brand=B2)
    gone = visits(admin_engine, jobs, 80)
    assert times(http)["state"] == "known" and times(http)["visits"] == before["visits"] + 80
    with admin_engine.begin() as c:  # those readers want no measuring any more
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("INSERT INTO visit_opt_outs (opt_out_id, tenant_id, brand_id, journey, visit, recorded_via, provider, account_name, report_key, occurred_at,"
                       " recorded_by, body_sha256) SELECT gen_random_uuid(), tenant_id, brand_id, journey, visit, 'callback', provider, account_name, visit, now(), 'm45at',"
                       " body_sha256 FROM visit_events WHERE visit = ANY(:v)"), {"v": gone})
    after = times(http)
    assert (after["state"], after["visits"], after["times"]) == ("too_few", before["visits"], [])
    assert times(http, platform="youtube")["visits"] == 0  # a visit from WhatsApp says nothing about YouTube
    times(http, "ed2", code=403, brand_id=B)


# ---- the plan ---------------------------------------------------------------------------------------------------------------------
def plan(client, channel, start):  # noqa: F811
    r = client.post(f"{BASE}/plan", headers={**CAL_H, **_idem()}, json={"brand_id": CAL_BRAND, "property_id": P_B2, "start_date": start.isoformat(), "horizon_days": 3,
                                                                       "channel_ids": [channel], "research_inputs": []})
    assert r.status_code == 202, r.text
    v = r.json()
    assert v["status"] == "AWAITING_APPROVAL" and v["entry_ids"], v.get("failure")
    return v["approval_id"], _full(client, v["execution_id"]), [_entry(client, e)["entry"] for e in v["entry_ids"]]


def test_a_proposed_plan_uses_the_times_and_says_where_they_come_from(client, admin_engine):  # noqa: F811
    start = date.today() + timedelta(days=60)
    with admin_engine.begin() as c:  # nobody has saved times for this channel (another file saves some)
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("DELETE FROM channel_schedule_config WHERE tenant_id=:t AND channel_id=:c"), {"t": T1, "c": WA3})
    usual = next(c for c in client.get(f"{BASE}/config", headers=CAL_H, params={"brand_id": CAL_BRAND}).json()["items"] if c["channel_id"] == WA3)
    first, full, entries = plan(client, WA3, start)
    assert {e["slot_local"] for e in entries} <= set(usual["slots"]) and "Too few figures to say when readers come" in str(full["result"])
    _approve(client, first, "reject")  # its subjects are free again
    hour = next(h for h in range(6, 20) if f"{h:02d}" not in {s[:2] for s in usual["slots"]})
    at = datetime.now(timezone.utc).replace(hour=0, minute=0)
    from zoneinfo import ZoneInfo

    utc = next(h for h in range(24) if at.replace(hour=h, minute=5).astimezone(ZoneInfo(usual["timezone"])).hour == hour)
    visits(admin_engine, [piece(admin_engine, real=True, brand=CAL_BRAND) for _ in range(3)], 90, brand=CAL_BRAND, hour=utc)
    second, full, entries = plan(client, WA3, start + timedelta(days=10))
    assert {e["slot_local"][:2] for e in entries} == {f"{hour:02d}"} and f"Times of {WA3}: " in str(full["result"])
    assert {e["status"] for e in entries} == {"PROPOSED"}  # a person still decides
    _approve(client, second, "reject")
    # what a person saves is never replaced: the saved time in the busy hour is taken with its own minute, and one that fits no figure stays
    for days, slots, used in ((14, [f"{hour:02d}:40", "21:10"], f"{hour:02d}:40"), (18, ["21:10"], "21:10")):
        r = client.put(f"{BASE}/config/{WA3}", headers=H_WHOLE, json={"timezone": usual["timezone"], "posts_per_week": usual["posts_per_week"], "slots": slots})
        assert r.status_code == 200, r.text
        approval, _, entries = plan(client, WA3, start + timedelta(days=days))
        assert {e["slot_local"] for e in entries} == {used}
        _approve(client, approval, "reject")
