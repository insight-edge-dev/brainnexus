"""Migration 0130 (countries, licences, market data, trading signals; throwaway database): down and up again, nothing recorded is deleted on the way
down, and the rules the database keeps by itself. Invented names."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.infra import bootstrap
from brain_nexus.tests.conftest import B1, B3, T1, T2
from brain_nexus.tests.m44_support import drop_m44_rows
from brain_nexus.tests.test_m40r_migration_0040 import _alembic

REV, PARENT = "0130_financial_publishing", "0125_generation_activation"
TABLES = ("finance_records", "finance_record_events", "trading_signals", "trading_signal_events")
NOW = datetime.now(timezone.utc)


@pytest.fixture(autouse=True)
def empty(admin_engine):
    drop_m44_rows(admin_engine)
    yield
    drop_m44_rows(admin_engine)


def record(c, kind="jurisdiction", key="AA", version=1, tenant=T1):
    rid = uuid.uuid4()
    c.execute(text("INSERT INTO finance_records (record_id, tenant_id, kind, subject_key, version, value, value_sha256, written_by, written_key) VALUES (:i, :t, :k, :s, :n, '{}', :h, 'w', 'actor:w')"),
              {"i": rid, "t": tenant, "k": kind, "s": key, "n": version, "h": "a" * 64})
    return rid


def decision(c, rid, event="authorized", tenant=T1, **kw):
    v = {"h": "a" * 64, "an": "Example Adviser", "aq": "as stated", "ac": "letter of the first day", "u": NOW + timedelta(days=30), "w": None if event == "authorized" else "no longer right", **kw}
    c.execute(text("INSERT INTO finance_record_events (tenant_id, record_id, event, value_sha256, person_name, person_role, adviser_name, adviser_qualification, adviser_confirmation, valid_until, reason, actor_id,"
                   " actor_key) VALUES (:t, :i, :e, :h, 'Test Person', 'platform_admin', :an, :aq, :ac, :u, :w, 'p', 'actor:p')"), {"t": tenant, "i": rid, "e": event, **v})


def signal(c, sid=None, version=1, tenant=T1, brand=B1, **kw):
    sid = sid or uuid.uuid4()
    v = {"direction": "long", "analysis_at": NOW - timedelta(minutes=2), "market_data_at": NOW - timedelta(minutes=3), "entry_low": 99, "entry_high": 100, "stop_loss": 95, "targets": [110, 120], "rr": ["2.00", "4.00"],
         "expires_at": NOW + timedelta(days=1), **kw}
    c.execute(text("INSERT INTO trading_signals (signal_id, version, tenant_id, brand_id, instrument, asset_class, market, exchange, currency, direction, analysis_at, market_data_at, timeframe, entry_low, entry_high,"
                   " stop_loss, targets, risk_reward, texts, sources, confidence, expires_at, countries, platform, origin, content_sha256, written_by, written_key) VALUES (:i, :n, :t, :b, 'X', 'forex', 'm', 'e', 'USD',"
                   " :direction, :analysis_at, :market_data_at, '1d', :entry_low, :entry_high, :stop_loss, CAST(:targets AS numeric[]), :rr, '{}', '[{}]', 'low', :expires_at, ARRAY['AA'], 'youtube', 'person', :h, 'w', 'actor:w')"),
              {"i": sid, "n": version, "t": tenant, "b": brand, "h": "b" * 64, **v})
    return sid


def step(c, sid, event, version=1, tenant=T1, brand=B1, actor="p", **kw):
    v = {"codes": [], "quote": None, "assets": [], "acceptance": None, "receipt": None, "person": None, "q": None, "until": None, "reason": None, **kw}
    c.execute(text("INSERT INTO trading_signal_events (signal_id, version, tenant_id, brand_id, event, codes, quote, assets, acceptance, receipt, person_name, qualification_stated, valid_until, reason, actor_id, actor_key)"
                   " VALUES (:s, :n, :t, :b, :e, CAST(:codes AS text[]), CAST(:quote AS jsonb), CAST(:assets AS text[]), :acceptance, :receipt, :person, :q, :until, :reason, :a, :k)"),
              {**v, "quote": json.dumps(v["quote"]) if v["quote"] else None, "s": sid, "n": version, "t": tenant, "b": brand, "e": event, "a": actor, "k": f"actor:{actor}"})


def refused(engine, fn, said: str) -> None:
    with engine.connect() as c, c.begin() as tx:
        with pytest.raises(DBAPIError) as e:
            fn(c)
        assert said in str(e.value), str(e.value)[:600]
        tx.rollback()


def test_down_and_up_again(settings, admin_engine):
    try:
        _alembic("downgrade", PARENT)
        with admin_engine.connect() as c:
            assert all(c.execute(text("SELECT to_regclass(:t)"), {"t": t}).scalar() is None for t in TABLES)
            assert c.execute(text("SELECT count(*) FROM pg_proc WHERE proname LIKE 'trading_signal%' OR proname LIKE 'finance_record%' OR proname = 'signal_targets_fit'")).scalar_one() == 0
            assert c.execute(text("SELECT count(*) FROM privacy_rules WHERE table_name = ANY(:t)"), {"t": list(TABLES)}).scalar_one() == 0
        _alembic("upgrade", REV)
        with admin_engine.connect() as c:
            for t in TABLES:
                assert c.execute(text("SELECT relrowsecurity AND relforcerowsecurity FROM pg_class WHERE relname = :t"), {"t": t}).scalar(), t
                assert c.execute(text("SELECT count(*) FROM privacy_rules WHERE table_name = :t"), {"t": t}).scalar_one() == 1
                assert c.execute(text(f"SELECT count(*) FROM {t}")).scalar_one() == 0  # nothing is seeded, no country is described
    finally:
        bootstrap.migrate(settings)


@pytest.mark.parametrize("what", [record, signal])
def test_a_record_stops_the_way_down(settings, admin_engine, what):
    with admin_engine.begin() as c:
        what(c)
    try:
        with pytest.raises(Exception, match="FINANCIAL_RECORDS_PRESENT"):  # noqa: B017 - alembic's own error type
            _alembic("downgrade", PARENT)
        with admin_engine.connect() as c:
            assert c.execute(text("SELECT (SELECT count(*) FROM finance_records) + (SELECT count(*) FROM trading_signals)")).scalar_one() == 1
    finally:
        drop_m44_rows(admin_engine)
        bootstrap.migrate(settings)


def test_the_database_keeps_the_rules_of_a_record(admin_engine):
    with admin_engine.begin() as c:
        a = record(c)
        b = record(c, version=2)
        licence = record(c, "licence", "AA:1")
        decision(c, licence, an=None, aq=None, ac=None, u=None)  # an end is needed for a country only
    refused(admin_engine, lambda c: record(c, version=4), "FINANCE_VERSION")
    refused(admin_engine, lambda c: record(c, key="Aa"), "finance_records_country")
    refused(admin_engine, lambda c: decision(c, a), "FINANCE_NOT_OPEN")  # an old version
    for gap in ({"an": None}, {"aq": None}, {"ac": None}, {"u": None}):
        refused(admin_engine, lambda c, gap=gap: decision(c, b, **gap), "FINANCE_ADVISER")
    refused(admin_engine, lambda c: decision(c, b, h="c" * 64), "FINANCE_OTHER_VALUES")
    refused(admin_engine, lambda c: decision(c, b, u=NOW - timedelta(days=1)), "finance_record_events_end")
    refused(admin_engine, lambda c: decision(c, b, "withdrawn"), "FINANCE_NOT_OPEN")
    with admin_engine.begin() as c:
        decision(c, b)
    refused(admin_engine, lambda c: decision(c, b), "FINANCE_NOT_OPEN")
    refused(admin_engine, lambda c: decision(c, b, "withdrawn", w=None), "finance_record_events_why")
    for sql in ("UPDATE finance_records SET value = '{\"a\": 1}'", "DELETE FROM finance_record_events", "TRUNCATE finance_record_events"):
        refused(admin_engine, lambda c, sql=sql: c.execute(text(sql)), "append-only")


@pytest.mark.parametrize("change,said", [
    ({"stop_loss": 99}, "trading_signals_stop"), ({"stop_loss": 101}, "trading_signals_stop"), ({"direction": "short"}, "trading_signals_stop"), ({"targets": [100, 120]}, "trading_signals_targets"),
    ({"targets": [120, 110]}, "trading_signals_targets"), ({"entry_low": 101}, "trading_signals"), ({"rr": ["2.00"]}, "trading_signals_ratios"), ({"expires_at": NOW - timedelta(hours=1)}, "trading_signals_times"),
    ({"market_data_at": NOW}, "trading_signals_times"), ({"brand": B3}, "SIGNAL_BRAND"), ({"version": 2}, "SIGNAL_VERSION")])
def test_the_database_refuses_values_that_cannot_be_right(admin_engine, change, said):
    refused(admin_engine, lambda c: signal(c, **change), said)


def test_the_database_keeps_the_order_of_the_steps(admin_engine):
    real, trial = {"test": False, "price": "101"}, {"test": True, "price": "100"}
    with admin_engine.begin() as c:
        sid = signal(c)
        signal(c, direction="short", stop_loss=105, targets=[90, 80])
    for event, kw in (("eligible", {"acceptance": "x"}), ("published", {"acceptance": "x", "receipt": "r"}), ("held", {"codes": ["A"]}), ("approved", {"person": "Test Person", "q": "abc", "until": NOW, "assets": ["a"]})):
        refused(admin_engine, lambda c, event=event, kw=kw: step(c, sid, event, **kw), "SIGNAL_STEP")
    refused(admin_engine, lambda c: step(c, sid, "expired"), "SIGNAL_STEP")
    with admin_engine.begin() as c:
        step(c, sid, "checked", quote=trial, assets=["a"])
    refused(admin_engine, lambda c: step(c, sid, "eligible", acceptance="x"), "SIGNAL_TEST_DATA")
    refused(admin_engine, lambda c: step(c, sid, "held"), "trading_signal_events_held")
    ok = {"person": "Test Person", "q": "as stated", "until": NOW + timedelta(hours=1), "assets": ["a"]}
    refused(admin_engine, lambda c: step(c, sid, "approved", actor="w", **ok), "SIGNAL_SAME_PERSON")
    refused(admin_engine, lambda c: step(c, sid, "approved", **{**ok, "q": None}), "trading_signal_events_approved")
    with admin_engine.begin() as c:
        step(c, sid, "approved", **ok)
        step(c, sid, "checked", quote=real, assets=["a"])
    refused(admin_engine, lambda c: step(c, sid, "eligible"), "trading_signal_events_accepted")  # nothing opens without the acceptance
    with admin_engine.begin() as c:
        step(c, sid, "eligible", acceptance="x")
    refused(admin_engine, lambda c: step(c, sid, "published", acceptance="x"), "trading_signal_events_receipt")
    refused(admin_engine, lambda c: step(c, sid, "published", receipt="r"), "trading_signal_events_accepted")
    refused(admin_engine, lambda c: signal(c, sid, 2), "SIGNAL_VERSION")
    refused(admin_engine, lambda c: step(c, sid, "corrected"), "trading_signal_events_why")
    with admin_engine.begin() as c:
        step(c, sid, "published", acceptance="x", receipt="r")
        step(c, sid, "corrected", reason="a wrong stop")
        signal(c, sid, 2)
        step(c, sid, "recalled", version=2, reason="no longer right")
    refused(admin_engine, lambda c: step(c, sid, "checked"), "SIGNAL_NOT_CURRENT")
    refused(admin_engine, lambda c: step(c, sid, "checked", version=2), "SIGNAL_STEP")
    refused(admin_engine, lambda c: c.execute(text("UPDATE trading_signals SET stop_loss = 1")), "append-only")


def test_one_client_never_sees_the_records_of_another(admin_engine, db):
    with admin_engine.begin() as c:
        record(c, "licence", "AA:1")
        sid = signal(c)
        step(c, sid, "checked")
    for tenant, brand, want in ((T1, B1, [1, 1, 1]), (T2, B3, [0, 0, 0]), (T1, "brand-a2", [1, 0, 0]), (T1, None, None)):
        with db.scoped(tenant, brand) as c:
            got = [c.execute(text(f"SELECT count(*) FROM {t}")).scalar_one() for t in ("finance_records", "trading_signals", "trading_signal_events")]
        assert want is None or got == want, (tenant, brand, got)
    with pytest.raises(DBAPIError), db.scoped(T2, B3) as c:
        signal(c)
