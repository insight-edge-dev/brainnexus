"""Mission 44 (operator OP-11; PROPOSED ADR-0072, DB): the development testing mode, above all what it refuses.

Throwaway database, in-process fake adapters (no SDK, no socket, no key, no spend). Every test starts without development
records and marks its own client as internal through the admin connection, as a migration or a seed does.
"""

from __future__ import annotations

import json
import re
import secrets
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.connectors import activation_b91 as act
from brain_nexus.connectors import development_mode as dev
from brain_nexus.connectors import staging_usage as su
from brain_nexus.connectors.provider_types import ChargeStatus, ErrorKind, ProviderError
from brain_nexus.core.contracts import Decision
from brain_nexus.media import provider_accounts as pa
from brain_nexus.media import provider_tasks as pt
from brain_nexus.tests.conftest import principal
from brain_nexus.tests.m44_support import DEVELOPMENT, drop_m44_rows
from brain_nexus.tests.test_m41_le_benchmark_live_db import (  # noqa: F401 - fixtures
    ENV_ON, MODELS, PROVIDERS, SHA, _in, _no_network, activate, calls, fakes, live_gw, operator, people, rows, scope)

ONE = 40_000  # one fake picture
EVIDENCE = "decision:m44-development-test"


@pytest.fixture(autouse=True)
def _clean(admin_engine):
    drop_m44_rows(admin_engine)
    yield
    drop_m44_rows(admin_engine)


def mark(admin_engine, tn: str) -> None:
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO internal_test_clients (tenant_id, marked_by) VALUES (:t, 'test')"), {"t": tn})


def limits(total=500_000, **kw) -> dict[str, int]:
    return {"total": total, "per_request": min(50_000, total), "per_run": total, "daily": total, "requests": 20, **kw}


def allow(db, settings, tn: str, *, lim=None, provs=PROVIDERS, op=None, environ=ENV_ON, days=1, facts=None, owner=None):
    w = people(tn)
    return dev.authorize(db, settings, owner or w["owner"], w["h_owner"], environ=environ,
                         operator_actor_id=op or w["op_id"], operator_name="Opal Operator",
                         limits={p: (lim or limits()) for p in provs}, models={p: [MODELS[p]] for p in provs},
                         config_sha256={p: SHA for p in provs}, expires_at=_in(days=days), evidence_ref=EVIDENCE, facts=facts)


def order(gw, op, *, run="run-1", key=None):
    t = pt.prepare_image(pt.ImageTask(task_id=key or f"m44-{uuid.uuid4().hex[:12]}", brief="Calm abstract teal shapes, no text.",
                                      width=1024, height=1024, quality="low", purpose="feed_visual"),
                         tenant_id=op.scope.tenant_id, brand_id=op.scope.brand_id, correlation_id="corr-m44-dev",
                         provider_id="openai", run_id=run)
    return gw.execute(op, op.scope, t.request)


def stops(admin_engine) -> list[str]:
    return [r[0] for r in rows(admin_engine, "SELECT code FROM development_shutdowns ORDER BY seq")]


@pytest.fixture
def ready(db, settings, admin_engine, scope):  # noqa: F811
    def make(tag="dev", *, lim=None, adapters=None, **kw):
        tn, b = scope(tag)
        mark(admin_engine, tn)
        allow(db, settings, tn, lim=lim, **kw)
        ad = adapters or fakes()
        return SimpleNamespace(tn=tn, b=b, ad=ad, gw=live_gw(db, settings, ad), op=operator(tn, b))
    return make


# ---- what works ------------------------------------------------------------------------------------------------------
def test_one_owner_decision_is_enough_and_everything_is_recorded(db, settings, admin_engine, ready):
    x = ready()
    out = order(x.gw, x.op)
    assert out.reason == "SUCCEEDED", (out.reason, out.error)
    st = dev.status(db, settings, x.tn, environ=ENV_ON)
    img = next(p for p in st["providers"] if p["provider_id"] == "openai")
    assert (st["mode"], st["ready"], st["stopped"], st["counts_as_gate_evidence"]) == ("development", True, None, False)
    assert (img["spent_microcredits"], img["reserved_microcredits"], img["remaining_microcredits"], img["requests_used"]) == (
        ONE, 0, 500_000 - ONE, 1)
    assert st["label"] == "development test, not approved for publication" and st["rate_verification"].endswith("PENDING")
    events = {r[0] for r in rows(admin_engine, "SELECT event->'envelope'->>'event_type' FROM audit_log WHERE tenant_id=:t", t=x.tn)}
    assert "development_testing.authorized" in events
    # the owner may be the operator; no billing approver and no GO exist
    assert rows(admin_engine, "SELECT 1 FROM provider_activation_records WHERE tenant_id=:t AND kind <> 'REVOKE'", t=x.tn) == []
    w = people(x.tn)
    allow(db, settings, x.tn, op=w["owner"].actor_id)
    me = principal(actor=w["owner"].actor_id, roles=("account_owner", "publisher"), tenant=x.tn, brand=x.b, prop=None, human=True)
    assert order(x.gw, me).reason == "SUCCEEDED"
    assert order(x.gw, x.op).reason == "DEVELOPMENT_PERSON_REQUIRED"  # the earlier operator is no longer the named one


# ---- the caps --------------------------------------------------------------------------------------------------------
def test_requests_at_the_same_moment_cannot_pass_a_cap(db, settings, admin_engine, ready):
    x = ready("race", lim=limits(3 * ONE + 10_000))
    gws = [live_gw(db, settings, x.ad) for _ in range(4)]
    gun = threading.Barrier(8)

    def one(i):
        gun.wait()
        return order(gws[i % 4], x.op, run=f"run-{i}")

    with ThreadPoolExecutor(8) as ex:
        outs = list(ex.map(one, range(8)))
    ok = [o for o in outs if o.reason == "SUCCEEDED"]
    booked = rows(admin_engine, "SELECT count(*) FROM development_ledger WHERE kind='reserve'")[0][0]
    assert len(ok) <= booked <= 3 and len(x.ad["openai"].calls) == len(ok)
    assert "CAP_REACHED" in stops(admin_engine)
    assert {o.reason for o in outs if o not in ok} <= {"DEVELOPMENT_PROVIDER_LIMIT", "DEVELOPMENT_DAY_LIMIT",
                                                      "DEVELOPMENT_STOPPED", "DEVELOPMENT_RUN_LIMIT"}
    with db.scoped(x.tn) as conn:
        assert dev.committed(conn, "openai") == len(ok) * ONE  # what was booked and not sent is free again


def test_renewing_restarting_or_another_client_never_resets_the_budget(db, settings, admin_engine, scope, ready):  # noqa: F811
    x = ready("renew", lim=limits(2 * ONE))
    assert [order(x.gw, x.op).reason for _ in range(2)] == ["SUCCEEDED"] * 2
    third = order(x.gw, x.op)
    assert third.decision is not Decision.ALLOW and third.reason.startswith("DEVELOPMENT_") and stops(admin_engine) == ["CAP_REACHED"]
    allow(db, settings, x.tn, lim=limits(2 * ONE))  # the owner types it again
    assert order(live_gw(db, settings, x.ad), x.op).reason in dev.CAP_CODES and len(x.ad["openai"].calls) == 2
    # nearly everything was used, by another client of this installation: the fixed cap is that of the installation
    tn2, b2 = scope("renew2")
    mark(admin_engine, tn2)
    seq = allow(db, settings, tn2, lim=limits(dev.PROVIDER_CAP))["openai"]
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO development_ledger (tenant_id, authorization_seq, reservation_id, provider_id, kind,"
                       " amount_microcredits, created_at) VALUES (:t, :s, gen_random_uuid(), 'openai', 'reserve', :a, now() - interval '3 days')"),
                  {"t": tn2, "s": seq, "a": dev.PROVIDER_CAP - 3 * ONE + 1})
    with db.scoped(x.tn) as conn:  # the sum is known to every test client, the rows of another one are not
        assert dev.committed(conn, "openai") > dev.PROVIDER_CAP - ONE
        assert conn.execute(text("SELECT count(*) FROM development_ledger WHERE tenant_id <> :t"), {"t": x.tn}).scalar() == 0
    out = order(live_gw(db, settings, x.ad), operator(tn2, b2))
    assert out.reason == "DEVELOPMENT_PROVIDER_LIMIT" and len(x.ad["openai"].calls) == 2


@pytest.mark.parametrize("lim,code", [
    (limits(per_request=ONE - 1), "DEVELOPMENT_REQUEST_LIMIT"), (limits(per_run=60_000), "DEVELOPMENT_RUN_LIMIT"),
    (limits(daily=60_000), "DEVELOPMENT_DAY_LIMIT"), (limits(requests=1), "DEVELOPMENT_REQUESTS_USED")])
def test_each_smaller_limit_holds(admin_engine, ready, lim, code):
    x = ready("small", lim=lim)
    first = order(x.gw, x.op)
    if code == "DEVELOPMENT_REQUEST_LIMIT":  # one order that is too dear is refused; the test goes on
        assert first.reason == code and stops(admin_engine) == [] and x.ad["openai"].calls == []
        return
    assert first.reason == "SUCCEEDED" and order(x.gw, x.op).reason == code
    assert stops(admin_engine) == ["CAP_REACHED"] and order(x.gw, x.op).reason == "DEVELOPMENT_STOPPED"


def test_the_database_itself_refuses_more(db, settings, admin_engine, ready):
    x = ready("check")
    good = {"p": "openai", "mx": 1_000_000, "x": "7 days", "r": "account_owner", "h": True, "a": "TTY_TYPED_PHRASE", "b": None}
    for bad in ({"mx": 10_000_001}, {"x": "8 days"}, {"r": "billing_approver"}, {"h": False}, {"a": "API"},
                {"p": "cloudinary", "mx": 1, "b": 10}, {"p": "cloudinary", "mx": 0, "b": 2_000_000_001}):
        v = {**good, **bad}
        with pytest.raises(DBAPIError), db.scoped(x.tn) as conn:
            conn.execute(text(
                "INSERT INTO development_authorizations (authorization_id, tenant_id, provider_id, kind, environment, actor_id,"
                " human_name, human_role, human, attestation, operator_actor_id, operator_name, allowed_models, config_sha256,"
                " rate_verification, max_microcredits, per_request_max_microcredits, per_run_max_microcredits,"
                " daily_max_microcredits, max_requests, max_bytes, evidence_ref, expires_at) VALUES (gen_random_uuid(), :t, :p,"
                " 'AUTHORIZE', 'development', 'o', 'Olga Owner', :r, :h, :a, 'o', 'Olga Owner', '{m}', :c,"
                " 'OWNER_VERIFIED_INDEPENDENT_PENDING', :mx, :mx, :mx, :mx, 5, :b, 'e', now() + CAST(:x AS interval))"),
                {**v, "t": x.tn, "c": SHA})
    # the application can neither write the ledger itself, nor change or delete a record, nor mark a client
    for sql in ("INSERT INTO development_ledger (tenant_id, authorization_seq, reservation_id, provider_id, kind,"
                " amount_microcredits) SELECT tenant_id, seq, gen_random_uuid(), 'openai', 'release', 0 FROM development_authorizations LIMIT 1",
                "SELECT * FROM development_orders()", "UPDATE development_authorizations SET max_microcredits = 1", "DELETE FROM development_shutdowns",
                "INSERT INTO internal_test_clients (tenant_id, marked_by) VALUES (:t, 'me')"):
        with pytest.raises(DBAPIError), db.scoped(x.tn) as conn:
            conn.execute(text(sql), {"t": x.tn} if ":t" in sql else {})
    with pytest.raises(act.ActivationError, match="LIMIT_ABOVE_PROPOSAL"):
        allow(db, settings, x.tn, lim=limits(dev.PROVIDER_CAP + 1))
    assert dev.PROVIDER_CAP == 10_000_000 and dev.TOTAL_CAP == 40_000_000


# ---- who, where ------------------------------------------------------------------------------------------------------
def test_a_real_client_is_refused_and_a_test_client_that_becomes_real_stops(db, settings, admin_engine, scope, ready):  # noqa: F811
    tn, b = scope("real")
    with pytest.raises(act.ActivationError, match="DEVELOPMENT_CLIENT_NOT_INTERNAL"):
        allow(db, settings, tn)
    x = ready("grown")
    assert order(x.gw, x.op).reason == "SUCCEEDED"
    with admin_engine.begin() as c:  # client money arrives: no longer a test client, whatever the mark says
        cols = dict(c.execute(text("SELECT column_name, data_type FROM information_schema.columns WHERE table_name ="
                                   " 'client_entitlements' AND is_nullable='NO' AND column_default IS NULL")).all())
        vals = {k: x.tn if k == "tenant_id" else 1 if t in ("bigint", "integer") else str(uuid.uuid4()) if t == "uuid" else
                _in(days=1) if t.startswith("timestamp") else "test" for k, t in cols.items()}
        vals["credit_allocation_microcredits"] = 1
        c.execute(text(f"INSERT INTO client_entitlements ({', '.join(vals)}) VALUES ({', '.join(':' + k for k in vals)})"), vals)
    assert order(x.gw, x.op).reason == "DEVELOPMENT_CLIENT_NOT_INTERNAL" and len(x.ad["openai"].calls) == 1


def test_a_schedule_an_event_or_another_person_starts_nothing(admin_engine, ready):
    x = ready("auto")
    bot = operator(x.tn, x.b, human=False)
    timer = principal(actor="system:scheduler", roles=("publisher", "brand_editor"), tenant=x.tn, brand=x.b, prop=None, human=False)
    other = principal(actor=f"colleague-{x.tn}", roles=("publisher",), tenant=x.tn, brand=x.b, prop=None, human=True)
    assert [order(x.gw, p).reason for p in (bot, timer, other)] == ["DEVELOPMENT_PERSON_REQUIRED"] * 3
    assert x.ad["openai"].calls == [] and stops(admin_engine) == []


@pytest.mark.parametrize("env", ["staging", "production", "test", None, "nonsense"])
def test_only_on_a_development_installation(db, settings, admin_engine, ready, env):
    environ = {k: v for k, v in {**ENV_ON, "BN_ENV": env}.items() if v is not None}
    assert dev.environment_problem(environ, settings) is not None
    x = ready("where")
    with pytest.raises(act.ActivationError, match="DEVELOPMENT_ENVIRONMENT_REQUIRED"):
        allow(db, settings, x.tn, environ=environ)
    x.gw._environ = environ  # an authorization that exists opens nothing elsewhere
    x.gw._env = lambda: environ
    out = order(x.gw, x.op)
    assert out.decision is not Decision.ALLOW and x.ad["openai"].calls == [] and not out.reason.startswith("DEVELOPMENT")
    assert dev.status(db, settings, x.tn, environ=environ)["available_here"] is False


def test_settings_of_a_deployment_or_a_remote_database_close_it(settings):
    ok = SimpleNamespace(env="dev", pg_host="127.0.0.1")
    assert dev.environment_problem(ENV_ON, ok) is None
    assert dev.environment_problem(ENV_ON, SimpleNamespace(env="production", pg_host="127.0.0.1"))
    assert dev.environment_problem(ENV_ON, SimpleNamespace(env="staging", pg_host="127.0.0.1"))
    assert dev.environment_problem(ENV_ON, SimpleNamespace(env="dev", pg_host="db.example.com"))


def test_only_the_owner_who_typed_it_authorizes(db, settings, admin_engine, scope):  # noqa: F811
    tn, _b = scope("who")
    mark(admin_engine, tn)
    w = people(tn)
    ask = dict(environ=ENV_ON, operator_actor_id=w["op_id"], operator_name="Opal Operator", limits={"openai": limits()},
               models={"openai": [MODELS["openai"]]}, config_sha256={"openai": SHA}, expires_at=_in(days=1),
               evidence_ref=EVIDENCE, facts=None)
    robot = principal(actor=w["owner"].actor_id, roles=("account_owner",), tenant=tn, brand=None, prop=None, human=False)
    for p, h in ((w["billing"], w["h_bill"]), (robot, w["h_owner"]),
                 (w["owner"], act.Human(w["owner"].actor_id, "Olga Owner", "account_owner", "API"))):
        with pytest.raises(act.ActivationError):
            dev.authorize(db, settings, p, h, **ask)
    with pytest.raises(act.ActivationError):
        dev.authorize(db, settings, w["owner"], w["h_owner"], **{**ask, "expires_at": _in(days=8)})
    assert rows(admin_engine, "SELECT 1 FROM development_authorizations") == []


# ---- the automatic shutdown ------------------------------------------------------------------------------------------
def again(db, settings, x) -> str:
    """After a stop nothing runs, and only a new decision of the owner opens it."""
    n = len(x.ad["openai"].calls)
    assert order(x.gw, x.op).reason == "DEVELOPMENT_STOPPED" and len(x.ad["openai"].calls) == n
    allow(db, settings, x.tn)
    return order(x.gw, x.op).reason


def test_an_unclear_charge_stops_and_is_never_retried(db, settings, admin_engine, ready):
    x = ready("unc", adapters=fakes(openai=[ProviderError(ErrorKind.READ_TIMEOUT, "no answer", charge=ChargeStatus.UNKNOWN)]))
    key = "m44-unclear"
    order(x.gw, x.op, key=key)
    assert stops(admin_engine) == ["UNCERTAIN_CHARGE"]
    st = dev.status(db, settings, x.tn, environ=ENV_ON)
    assert st["stopped"]["code"] == "UNCERTAIN_CHARGE" and st["total_reserved_microcredits"] == ONE  # it stays counted
    assert again(db, settings, x) == "SUCCEEDED"
    order(x.gw, x.op, key=key)
    assert len(x.ad["openai"].calls) == 2  # the unclear order itself is not sent a second time


def test_three_failures_in_a_row_stop(db, settings, admin_engine, ready):
    bad = lambda: ProviderError(ErrorKind.INVALID_REQUEST, "refused", charge=ChargeStatus.NONE)  # noqa: E731
    x = ready("fail", adapters=fakes(openai=[bad(), bad(), None, bad(), bad(), bad()]))
    for _ in range(5):
        order(x.gw, x.op)
    assert stops(admin_engine) == []  # a success in between starts the count again
    order(x.gw, x.op)
    assert stops(admin_engine) == ["PROVIDER_FAILURES"] and again(db, settings, x) == "SUCCEEDED"


def test_a_cost_above_the_reserved_amount_stops(db, settings, admin_engine, ready):
    x = ready("cost", adapters=fakes(openai=[ProviderError(ErrorKind.READ_TIMEOUT, "no answer", charge=ChargeStatus.UNKNOWN)]))
    out = order(x.gw, x.op)
    key = rows(admin_engine, "SELECT idempotency_key FROM provider_requests WHERE request_id=:r", r=out.request_id)[0][0]
    allow(db, settings, x.tn)
    billing = principal(actor=f"billing-{x.tn}", roles=("billing_approver",), tenant=x.tn, brand=x.b, prop=None, human=True)
    assert x.gw.reconcile(x.op, key, actual_cost_microcredits=3 * ONE, evidence_ref="usage-export:m44-test",
                          actor=billing).reason == "RECONCILED"  # the invoice says more than was reserved
    assert stops(admin_engine) == ["UNCERTAIN_CHARGE", "COST_ABOVE_RESERVED"]
    with db.scoped(x.tn) as conn:
        assert dev.committed(conn, "openai") == 3 * ONE  # the real cost counts
    assert again(db, settings, x) == "SUCCEEDED"


def test_changed_prices_and_a_changed_account_stop(db, settings, admin_engine, ready):
    def facts(ago, *, balance=50.0, plan="creator"):
        return pa.AccountFacts(read_at=datetime.now(timezone.utc) - timedelta(minutes=ago),
                               heygen=pa.VideoAccount(billing="wallet", balance=balance),
                               elevenlabs=pa.SpeechAccount(plan=plan, status="active", voices={}))
    x = ready("conf", facts=facts(9))
    x.gw.provider_config_sha256 = "d" * 64
    assert order(x.gw, x.op).reason == "DEVELOPMENT_CONFIG_CHANGED" and stops(admin_engine) == ["CONFIG_CHANGED"]
    x.gw.provider_config_sha256 = SHA
    assert again(db, settings, x) == "SUCCEEDED"
    with db.scoped(x.tn) as conn:
        a = {p: dict(conn.execute(text("SELECT * FROM development_authorizations WHERE provider_id=:p ORDER BY seq LIMIT 1"),
                                  {"p": p}).mappings().one()) for p in ("elevenlabs", "heygen")}
        assert dev.account_problem(conn, a["heygen"], facts(1)) is None
        assert "balance" in dev.account_problem(conn, a["heygen"], facts(1, balance=40))
        assert "plan" in dev.account_problem(conn, a["elevenlabs"], facts(1, plan="free"))
        why = dev.problems(conn, a["elevenlabs"], config_sha256=SHA, model_ids=[MODELS["elevenlabs"]], actor_id=x.op.actor_id,
                           human=True, facts=facts(1, plan="free"))
    assert dev.stop_for([p["code"] for p in why]) == "ACCOUNT_MISMATCH"


def test_the_end_of_a_stage_a_person_and_an_expiry_end_it(db, settings, admin_engine, ready):
    x = ready("end")
    assert dev.finish(db, settings, x.op, environ=ENV_ON, detail="stage smoke") is True
    assert dev.finish(db, settings, x.op, environ=ENV_ON, detail="again") is False  # nothing is running any more
    assert again(db, settings, x) == "SUCCEEDED"
    dev.stop_now(db, settings, x.op, "STOPPED_BY_PERSON", detail="button")
    assert stops(admin_engine) == ["BENCHMARK_FINISHED", "STOPPED_BY_PERSON"] and again(db, settings, x) == "SUCCEEDED"
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("ALTER TABLE development_authorizations DROP CONSTRAINT development_authorizations_expiry"))
        c.execute(text("UPDATE development_authorizations SET expires_at = now() - interval '1 second'"))
    try:
        assert order(x.gw, x.op).reason == "DEVELOPMENT_EXPIRED"
    finally:
        with admin_engine.begin() as c:
            c.execute(text("ALTER TABLE development_authorizations ADD CONSTRAINT development_authorizations_expiry CHECK"
                           " (kind = 'REVOKE' OR coalesce(expires_at > created_at AND expires_at <= created_at +"
                           " interval '7 days', false)) NOT VALID"))


def test_kill_switch_shutdown_and_revoke_work_between_two_orders(db, settings, ready, kill_switch):
    x = ready("kill")
    assert order(x.gw, x.op).reason == "SUCCEEDED"
    with kill_switch("tenant", x.tn):
        assert order(x.gw, x.op).reason == "KILL_SWITCH"
    su.shutdown(db, settings, x.op, reason="m44 test")
    assert order(x.gw, x.op).reason == "STAGING_SHUTDOWN"
    su.resume(db, settings, people(x.tn)["owner"], reason="m44 test")
    assert order(x.gw, x.op).reason == "SUCCEEDED"
    dev.revoke(db, settings, x.op, reason="m44 test")
    assert order(x.gw, x.op).reason == "DEVELOPMENT_REVOKED" and len(x.ad["openai"].calls) == 2


def test_a_stop_while_an_order_waits_for_its_retry_prevents_the_retry(db, settings, admin_engine, ready):
    x = ready("retry", adapters=fakes(openai=[ProviderError(ErrorKind.SERVER_ERROR, "busy", charge=ChargeStatus.NONE)]))
    a = x.ad["openai"]
    run = a.execute

    def execute(r, **k):
        dev.stop_now(db, settings, x.op, "STOPPED_BY_PERSON", detail="during the order")
        return run(r, **k)

    a.execute = execute
    assert order(x.gw, x.op).decision is not Decision.ALLOW and len(a.calls) == 1
    with db.scoped(x.tn) as conn:
        assert dev.committed(conn, "openai") == 0


# ---- the other two modes ---------------------------------------------------------------------------------------------
def test_staging_is_unchanged_and_never_reached_from_here(db, settings, admin_engine, ready):
    x = ready("stag")
    with db.scoped(x.tn, x.b) as conn:  # a development authorization is no staging record
        assert act.billing_limit(conn, x.tn, "openai") is None
        assert {p["code"] for p in act.activation_problems(conn, x.tn, "openai", config_sha256=SHA, model_ids=[MODELS["openai"]])
                } >= {"OWNER_VERIFICATION_PENDING", "PROVIDER_APPROVAL_MISSING"}
        assert x.gw._approved_cap(conn, x.tn, "openai") in (None, 0)  # and it backs no step reservation
    w = people(x.tn)
    me = act.Human(w["owner"].actor_id, "Olga Owner", "billing_approver", "TTY_TYPED_PHRASE")
    both = principal(actor=w["owner"].actor_id, roles=("account_owner", "billing_approver"), tenant=x.tn, brand=None, prop=None,
                     human=True)
    act.owner_verify(db, settings, w["owner"], w["h_owner"], provider_id="openai", config_sha256=SHA,
                     models=[MODELS["openai"]], expires_at=_in(days=1), evidence_ref=EVIDENCE)
    act.provider_approve(db, settings, w["owner"], w["h_owner"], provider_id="openai", allowed_models=[MODELS["openai"]],
                         expires_at=_in(days=1), evidence_ref=EVIDENCE)
    with pytest.raises(act.ActivationError):  # staging: the approver is another person than the owner and the operator
        act.billing_approve(db, settings, both, me, provider_id="openai", operator_actor_id=w["op_id"],
                            operator_name="Opal Operator", max_microcredits=100_000, per_request_max_microcredits=50_000,
                            per_run_max_microcredits=100_000, daily_max_microcredits=100_000, expires_at=_in(days=1),
                            evidence_ref=EVIDENCE)
    activate(db, settings, x.tn, "openai")  # a real staging approval decides from now on, not the development one
    assert dev.status(db, settings, x.tn, environ=ENV_ON)["mode"] == "staging"
    assert order(x.gw, x.op).reason == "SUCCEEDED"
    assert rows(admin_engine, "SELECT 1 FROM development_ledger") == []


def test_test_material_cannot_be_published(db, settings, admin_engine, ready):
    from brain_nexus.core.contracts import PublishRequest, Route
    from brain_nexus.publishing.gate import PublishGate

    x = ready("pub")
    raw, made, clean = (secrets.token_hex(32) for _ in range(3))
    with admin_engine.begin() as c:
        for sha, src, syn, prov in ((raw, "provider_generated", False, {}), (made, "render", True, {"derived_from": [raw]}),
                                    (clean, "render", True, {})):
            c.execute(text(
                "INSERT INTO media_assets (asset_id, tenant_id, brand_id, sha256, backend, storage_key, byte_size, source,"
                " license_status, synthetic, provenance, rights_status, retention_days, expires_at, registered_by,"
                " registered_human) VALUES (gen_random_uuid(), :t, :b, :h, 'local', :h, 1, :s, :l, :y, CAST(:p AS jsonb),"
                " 'BLOCKED', 30, now() + interval '30 days', 'test', true)"), {
                "t": x.tn, "b": x.b, "h": sha, "s": src, "l": "SYNTHETIC" if syn else "PENDING", "y": syn, "p": json.dumps(prov)})
    prop = f"prop-{x.b}"
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO properties VALUES (:p, :t, :b, 'm44', 'STANDARD')"), {"p": prop, "t": x.tn, "b": x.b})
    p = principal(actor="publisher-x", roles=("publisher",), tenant=x.tn, brand=x.b, prop=prop, human=True)
    gate = PublishGate(db, settings)

    def publish(sha):
        return gate.publish(p, PublishRequest(route=Route(scope=p.scope, platform="youtube", account_id="acct-1", format="post"),
                                              asset_sha256=sha, idempotency_key=f"pub-{uuid.uuid4()}", config_generation=1,
                                              mode="sandbox", author_id="author-1"))

    for sha in (raw, made):
        assert (publish(sha).decision, publish(sha).reason) == (Decision.DENY, dev.OUTPUT_CODE)
    assert publish(clean).reason != dev.OUTPUT_CODE
    with db.scoped(x.tn, x.b) as conn:  # also when only the run is known (an approval names the run's text)
        conn.execute(text("INSERT INTO provider_request_links (tenant_id, brand_id, request_key, kind, provider_id, execution_id,"
                          " brief_id, need_id, role, ordered_by) VALUES (:t, :b, 'request-key-1', 'ORDERED', 'openai', 'run-9',"
                          " 'brief', 'need', 'artwork', 'me')"), {"t": x.tn, "b": x.b})
        assert dev.is_test_output(conn, x.tn, x.b, clean, ["run-9"]) and not dev.is_test_output(conn, x.tn, x.b, clean, ["run-8"])
    run, approval = uuid.uuid4(), uuid.uuid4()
    with admin_engine.begin() as c:  # the run is found by the approval, in each of the places where its id may stand
        c.execute(text(
            "INSERT INTO brain_executions (execution_id, tenant_id, brand_id, property_id, actor_id, correlation_id, idempotency_key,"
            " request_sha256, temporal_workflow_id, spec_workflow_id, status, objective, result) VALUES (:e, :t, :b, :p, 'agent:run',"
            " 'c', :k, :h, :k, 'W12', 'AWAITING_APPROVAL', '{}', CAST(:r AS jsonb))"),
            {"e": run, "t": x.tn, "b": x.b, "p": prop, "k": f"k-{run}", "h": "0" * 64,
             "r": json.dumps({"state": {"approval_id": str(approval)}})})
        c.execute(text("INSERT INTO provider_request_links (tenant_id, brand_id, request_key, kind, provider_id, execution_id,"
                       " brief_id, need_id, role, ordered_by) VALUES (:t, :b, 'request-key-2', 'ORDERED', 'openai', :e,"
                       " 'brief', 'need', 'artwork', 'me')"), {"t": x.tn, "b": x.b, "e": str(run)})
    with db.scoped(x.tn, x.b) as conn:
        assert dev.publication_blocked(conn, x.tn, x.b, clean, approval)
        assert not dev.publication_blocked(conn, x.tn, x.b, clean, uuid.uuid4())


# ---- the media store -------------------------------------------------------------------------------------------------
def test_uploads_need_the_person_and_stay_inside_the_storage_limit(db, settings, admin_engine, scope, monkeypatch):  # noqa: F811
    from brain_nexus.media import cloudinary_ops as co
    from brain_nexus.media import cloudinary_store as cs

    tn, b = scope("files")
    mark(admin_engine, tn)

    def gov(basis="OWNER_ATTESTED_FREE_PLAN"):
        s = cs.StoreSettings.model_validate({"environment": "test", "allowed_tenants": [tn], "cost_basis": basis})
        return s, co.DbGovernor(db, s, environ=ENV_ON, app_settings=settings)

    s, g = gov()

    def give(**kw):
        w = people(tn)
        dev.authorize(db, settings, w["owner"], w["h_owner"], environ=ENV_ON, operator_actor_id=w["op_id"],
                      operator_name="Opal Operator", limits={"cloudinary": {
                          "total": 0, "per_request": 0, "per_run": 0, "daily": 0, "requests": 2, "bytes": 1_000, **kw}},
                      models={"cloudinary": [cs.CAPABILITY]}, config_sha256={"cloudinary": s.config_sha256()},
                      expires_at=_in(days=1), evidence_ref=EVIDENCE, facts=None)

    def up(n, who=f"operator-{tn}", human=True, g=g):
        with dev.started_by(who, human):
            return g.begin_upload(tn, b, secrets.token_hex(32), n, False)

    give()
    with pytest.raises(cs.CloudinaryNotAuthorized, match="DEVELOPMENT_PERSON_REQUIRED"):
        g.begin_upload(tn, b, "a" * 64, 10, False)
    with pytest.raises(cs.CloudinaryNotAuthorized, match="DEVELOPMENT_PERSON_REQUIRED"):
        up(10, human=False)
    assert up(600)
    with pytest.raises(cs.CloudinaryNotAuthorized, match="DEVELOPMENT_STORAGE_LIMIT"):
        up(500)
    assert stops(admin_engine) == ["CAP_REACHED"]
    with pytest.raises(cs.CloudinaryNotAuthorized, match="DEVELOPMENT_STOPPED"):
        up(1)
    with db.scoped(tn) as conn:
        assert g.problems(conn, tn, "read", b) == []  # what was stored can still be looked at
    give(bytes=2_000)
    assert up(500) and up(500)
    with pytest.raises(cs.CloudinaryNotAuthorized, match="DEVELOPMENT_REQUESTS_USED"):
        up(10)
    with db.scoped(tn) as conn:
        assert dev.stored_bytes(conn) == 1_600  # renewing did not reset it


# ---- the dashboards and the shared gateway ---------------------------------------------------------------------------
def test_the_dashboards_show_it_and_can_stop_it(db, settings, admin_engine, ready, monkeypatch):
    from brain_nexus.core.clients import operator_tenant
    from brain_nexus.scenarios import inprocess
    from brain_nexus.tests.conftest import TOKEN_TABLE

    monkeypatch.setenv("BN_ENV", "dev")
    x = ready("dash")
    order(x.gw, x.op)
    mine, admin = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    who = {"tenant_id": x.tn, "brand_id": x.b, "property_id": None, "human": True}
    c = inprocess.build_client(settings, db, {**TOKEN_TABLE, mine: {"actor_id": x.op.actor_id, "roles": ["publisher"], **who},
                                              admin: {"actor_id": "pat", "roles": ["platform_admin"], **who, "tenant_id": operator_tenant(),
                                                      "brand_id": None}})
    h = lambda t: {"Authorization": f"Bearer {t}"}  # noqa: E731
    g, s = "/sandbox/v1/media/generations/test-mode", f"/sandbox/v1/platform/provider-selections/test-mode?tenant_id={x.tn}"
    v = c.get(g, headers=h(mine)).json()
    assert v["mode"] == "development" and v["total_spent_microcredits"] == ONE and v["total_limit_microcredits"] == 40_000_000
    a = c.get(s, headers=h(admin))
    ours, theirs = a.json()["providers"], v["providers"]
    assert a.status_code == 200 and [{**p, "provider_id": ""} for p in ours] == [{**p, "provider_id": ""} for p in theirs]
    assert {(o["provider_id"], t["provider_id"]) for o, t in zip(ours, theirs, strict=True)} == {
        ("openai", "text and picture service"), ("elevenlabs", "voice service"), ("heygen", "presenter service"), ("cloudinary", "media storage")}  # a client reads what each does
    assert c.get(s, headers=h(mine)).status_code in (403, 404)
    r = c.post(f"{g}/stop", headers=h(mine), json={"reason": "enough for today"})
    assert r.status_code == 200 and r.json()["stopped"]["code"] == "STOPPED_BY_PERSON" and not r.json()["ready"]
    assert order(x.gw, x.op).reason == "DEVELOPMENT_STOPPED"
    paths = [p for p in c.app.openapi()["paths"] if re.search("test-mode", p)]
    assert len(paths) == 4  # looking and stopping only: no route authorizes or resumes


def test_two_callers_with_one_key_get_one_reservation(db, settings, admin_engine):
    from brain_nexus.connectors.provider_gateway import ProviderGateway

    p = principal(actor="actor-a1")
    gws = [ProviderGateway(db, settings, worker_id=f"r{i}") for i in range(2)]
    for _ in range(5):
        gun, key = threading.Barrier(8), f"race-{uuid.uuid4()}"

        def one(i, gun=gun, key=key):
            gun.wait()
            return gws[i % 2].reserve(p, p.scope, "mock", 1, key)

        with ThreadPoolExecutor(8) as ex:
            outs = list(ex.map(one, range(8)))
        assert {o.decision for o in outs} == {Decision.ALLOW} and len({o.reservation_id for o in outs}) == 1
        assert sum(not o.duplicate for o in outs) == 1
        assert rows(admin_engine, "SELECT count(*) FROM spend_reservations WHERE idempotency_key=:k", k=key) == [(1,)]


def test_a_worker_orders_only_for_the_person_who_started_a_running_run(db, settings, scope):  # noqa: F811
    from brain_nexus.agents.central_brain.production_b9c import KIND
    from brain_nexus.agents.central_brain.store import BrainStore
    from brain_nexus.media import generation as gen

    tn, b = scope("start")
    st = BrainStore(db, settings)

    def run(*, mode="real", human=True, status="RUNNING", kind=KIND):
        row, _ = st.create(tenant_id=tn, brand_id=b, property_id=None, actor_id=f"operator-{tn}", correlation_id="corr-start",
                           idempotency_key=str(uuid.uuid4()), request_sha256="a" * 64, objective={"kind": kind, "ai_mode": mode})
        with db.scoped(tn, b) as conn:
            conn.execute(text("UPDATE brain_executions SET status=:s, result=CAST(:r AS jsonb) WHERE execution_id=:e"), {
                "s": status, "e": row["execution_id"], "r": '{"state": {"delegation": {"roles": ["publisher", "owner"]%s}}}' % (
                    ', "human": true' if human else "")})
        return str(row["execution_id"])

    who = gen.starter_of_run(db, settings, tn, b, run())
    assert (who.actor_id, who.human, set(who.roles)) == (f"operator-{tn}", True, {"publisher"})
    for bad in (dict(human=False), dict(mode="synthetic"), dict(status="CANCELLED")):
        with pytest.raises(gen.GenerationRefused, match="HUMAN_OPERATOR_REQUIRED"):
            gen.starter_of_run(db, settings, tn, b, run(**bad))
    for rid in (run(kind="other"), str(uuid.uuid4())):
        with pytest.raises(gen.GenerationRefused, match="NOT_FOUND"):
            gen.starter_of_run(db, settings, tn, b, rid)


def test_the_tables_of_the_mode_are_cleared_between_tests():
    assert set(DEVELOPMENT) == {"development_ledger", "development_shutdowns", "development_authorizations"}
