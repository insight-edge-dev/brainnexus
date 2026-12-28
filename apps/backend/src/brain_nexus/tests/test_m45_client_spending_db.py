"""Mission 45 (PROPOSED ADR-0076): a client's own money for real AI content, from the approval to the finished piece. Throwaway
database, stand-in providers in this process: no key, no provider, no spend."""

from __future__ import annotations

import threading
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from brain_nexus.connectors import client_spend as cs
from brain_nexus.connectors.provider_types import ChargeStatus, ErrorKind, Operation, ProviderError
from brain_nexus.media import client_spending as CS
from brain_nexus.media import generation as gen
from brain_nexus.tests.m45_paid import NAMES, URL, paid_client, server_people
from brain_nexus.tests.test_m41_le_benchmark_live_db import (  # noqa: F401 - fixtures
    _no_network, calls, fakes, live_gw, people, rows, scope)
from brain_nexus.tests.test_m44_activate_benchmark import desk  # noqa: F401 - fixture
from brain_nexus.tests.test_m44_generation_worker_db import client, needs_renderer, real_media, stage  # noqa: F401 - fixture
from brain_nexus.tests.test_m44_real_benchmark_db import owner  # noqa: F401 - fixture


@pytest.fixture
def paid(client, monkeypatch, db, settings):  # noqa: F811
    return lambda tag: paid_client(client, monkeypatch, db, settings, tag)


def ledger(admin_engine, tenant):
    return rows(admin_engine, "SELECT provider_id, kind, count(*) FROM client_spend_ledger WHERE tenant_id=:t GROUP BY 1, 2"
                              " ORDER BY 1, 2", t=tenant)


def shut(x):
    gw = CS.ClientSpending(x.svc).gateway()
    with x.svc.db.scoped(x.tn) as conn:
        return cs.closed(None, x.svc.settings, conn, gw.provider_config_sha256)


def change(admin_engine, sql, **kw):
    with admin_engine.begin() as c:  # what a test cannot wait for; no code of the application can do this
        c.execute(text("SET LOCAL session_replication_role = replica"))
        assert c.execute(text(sql), kw).rowcount


# ---- who reads an amount -------------------------------------------------------------------------------------------------------
def test_only_who_approves_spending_reads_the_approvals_and_only_who_starts_reads_the_sum(paid, monkeypatch):
    """Everybody here is signed in for the client. Nobody reads what a supplier takes of a piece."""
    from dataclasses import replace

    x = paid("eyes")
    x.allow()
    body = x.piece()
    authn, tool = x.svc.authn, x.offer(body)
    known = authn.authenticate
    monkeypatch.setattr(authn, "authenticate", lambda a: replace(known(a), session_id="signed-in"))
    assert tool["by_provider"] and tool["max_microcredits"]
    mine = x.offer(body)
    assert mine["by_provider"] == [] and (mine["max_microcredits"], mine["max_usd"], mine["possible"]) == (tool["max_microcredits"], tool["max_usd"], True)
    looks = x.offer(body, k="approver")  # may decide about the piece, not start it
    assert not looks["possible"] and "PAID_START_NOT_ALLOWED" in x.missing(looks)
    assert looks["max_microcredits"] is looks["max_usd"] is None and looks["by_provider"] == []
    boss = x.see()
    assert boss["may_approve"] and boss["budgets"][0]["max_microcredits"] == 1_000_000 and boss["in_force"] is None
    for k in ("maker", "second", "brand_boss"):
        o = x.see(k)
        assert o["in_force"] == {"budget": True, "standing": 0} and not o["may_approve"] and o["open"]
        assert o["budgets"] == o["standing"] == o["runs"] == [] and o["owner_limits"] is None


# ---- a piece -----------------------------------------------------------------------------------------------------------------
@needs_renderer
def test_an_allowed_client_gets_a_real_piece_and_its_money_is_counted(paid, admin_engine):
    x = paid("ok")
    body = x.piece()
    no = x.offer(body)
    assert x.missing(no) == {"CLIENT_BUDGET_MISSING"} and not no["possible"]
    assert "Super Admin or the client's billing approver" in no["missing"][0]["who"]
    x.allow()
    o = x.offer(body)
    assert o["possible"] and o["by_provider"] == [{"provider_id": "openai", "max_microcredits": o["max_microcredits"],
                                                   "max_usd": o["max_usd"]}]
    key = uuid.uuid4().hex
    v = x.pay(body, key=key)
    assert (v["run_status"], v["synthetic"], v["real_spend_authorized"]) == ("QUEUED", False, True) and not x.fake.calls
    # the same request again is the same run, and its money is set aside once
    assert x.pay(body, key=key, status=200, max_microcredits=o["max_microcredits"])["run_id"] == v["run_id"]
    b = x.see()["budgets"][0]
    assert (b["held_microcredits"], b["spent_microcredits"], b["state"]) == (o["max_microcredits"], 0, "in_force")
    x.work(v["run_id"])
    done = x.get_run(v["run_id"])
    assert real_media(done)["status"] == "COMPLETE", real_media(done)
    assert x.fake.calls == {"openai": 2} and ledger(admin_engine, x.tn) == [("openai", "reserve", 2), ("openai", "settle", 2)]
    b = x.see()["budgets"][0]
    assert b["held_microcredits"] == 0 and 0 < b["spent_microcredits"] <= o["max_microcredits"]
    assert b["left_microcredits"] == 1_000_000 - b["spent_microcredits"]
    assert done["cost_estimate"]["real_spent_microcredits"] == b["spent_microcredits"] == done["activity"]["budget"]["real_spent_microcredits"]
    assert done["cost_estimate"]["real_spend_authorized"] and not done["cost_estimate"]["synthetic"] and not done["activity"]["synthetic"]
    run = x.see()["runs"][0]
    assert (run["origin"], run["started_by"], run["execution_id"]) == ("PERSON", f"maker-{x.tn}", v["run_id"]) and run["ended_at"]
    # the client's budget and nothing else paid: no staging record, no development authorization
    assert rows(admin_engine, "SELECT count(*) FROM development_ledger WHERE tenant_id=:t", t=x.tn) == [(0,)]
    kinds = {r[0] for r in rows(admin_engine, "SELECT event->'envelope'->>'event_type' FROM audit_log WHERE tenant_id=:t", t=x.tn)}
    assert "client_spending.allowed" in kinds


# ---- who may, and with what ---------------------------------------------------------------------------------------------------
def test_who_may_allow_and_who_may_start(paid):
    x = paid("who")
    for k in ("maker", "reader", "brand_boss"):
        assert x.allow(k=k, status=403)["error_code"] == "CLIENT_APPROVER_REQUIRED"
        assert not x.see(k)["may_approve"]
    x.allow()
    o = x.offer(x.piece(), "reader")
    assert x.missing(o) == {"PAID_START_NOT_ALLOWED"}
    x.codes["reader"] = CS.new_code(x.svc.db, x.tn, f"reader-{x.tn}", "Rita Reader")[0]
    assert x.pay(k="reader", status=409)["error_code"] == "CLIENT_RUN_NOT_POSSIBLE"
    seq = x.see()["budgets"][0]["seq"]
    assert x.call("maker", "POST", f"{URL}/{seq}/end", {"reason": "not mine"}, 403)["error_code"] == "CLIENT_APPROVER_REQUIRED"
    assert x.call("boss", "POST", f"{URL}/{seq}/end", {"reason": "enough"})["state"] == "ended"
    assert x.call("boss", "POST", f"{URL}/{seq}/end", {"reason": "again"}, 409)["error_code"] == "CLIENT_APPROVAL_REPLACED"
    assert x.missing(x.offer(x.piece())) == {"CLIENT_BUDGET_ENDED"}
    assert not x.fake.calls


def test_the_code_belongs_to_one_person_and_ends(paid, admin_engine):
    x = paid("code")
    assert x.allow(code=None, status=409)["error_code"] == "START_CODE_REQUIRED"
    assert x.allow(code="AAAA-BBBB-CCCC", status=409)["error_code"] == "START_CODE_INVALID"
    assert x.allow(code=x.codes["maker"], status=409)["error_code"] == "START_CODE_INVALID"
    assert x.allow(full_name="Somebody Else", status=409)["error_code"] == "START_CODE_INVALID"
    x.allow()
    assert x.pay(code=None, status=409)["error_code"] == "START_CODE_REQUIRED"
    assert x.pay(code=x.codes["second"], status=409)["error_code"] == "START_CODE_INVALID"
    change(admin_engine, "UPDATE paid_start_codes SET created_at = now() - interval '9 hours', expires_at = now() - interval '1 minute'"
                         " WHERE actor_id = :a", a=f"maker-{x.tn}")
    assert x.pay(status=409)["error_code"] == "START_CODE_INVALID"
    stored = rows(admin_engine, "SELECT code_sha256 FROM paid_start_codes WHERE tenant_id=:t", t=x.tn)
    assert all(x.codes["boss"].replace("-", "") not in r[0] for r in stored)


def test_what_is_refused_when_an_approval_is_written(paid):
    x = paid("lim")
    assert x.allow(most=10_000_001, status=422)["error_code"] == "CLIENT_LIMIT_INVALID"  # the owner's ceiling
    assert x.allow(most=100, run=200, status=422)["error_code"] == "CLIENT_LIMIT_INVALID"
    assert x.allow(full_name="Bela", status=422)["error_code"] == "FULL_NAME_REQUIRED"
    assert x.allow(days=3661, status=422) and x.allow(provider="mock", status=422)
    assert x.standing(str(uuid.uuid4()), status=404)["error_code"] == "NOT_FOUND"
    assert x.see()["budgets"] == []


def test_another_client_cannot_use_or_see_it(paid):
    a, b = paid("ca"), paid("cb")  # the fixture of the second client removes every code there was
    for k in ("boss", "maker"):
        a.codes[k] = CS.new_code(a.svc.db, a.tn, f"{k}-{a.tn}", NAMES[k])[0]
    a.allow()
    assert b.missing(b.offer(b.piece())) == {"CLIENT_BUDGET_MISSING"} and b.see()["budgets"] == []
    assert a.call("boss", "GET", f"{URL}?tenant_id={b.tn}", status=403)["error_code"] == "SCOPE_DENIED"
    assert a.call("maker", "POST", f"{URL}/offer", {**a.piece(), "brand_id": b.b}, 403)["error_code"] == "SCOPE_DENIED"
    v = a.pay()
    with b.svc.db.scoped(b.tn, b.b) as conn:
        assert cs.paid_run(conn, v["run_id"]) is None
    seq = a.see()["budgets"][0]["seq"]
    assert b.call("boss", "POST", f"{URL}/{seq}/end", {"reason": "not mine"}, 404)["error_code"] == "NOT_FOUND"


# ---- where ----------------------------------------------------------------------------------------------------------------------
def test_it_is_off_by_default_and_closed_for_an_ai_session(paid, monkeypatch):
    x = paid("off")
    x.allow()
    v = x.pay()
    monkeypatch.setenv("CLAUDECODE", "1")
    assert x.missing(x.offer(x.piece())) == {"AGENT_OR_CI_SESSION"}
    assert x.pay(status=409)["error_code"] == "AGENT_OR_CI_SESSION" == x.allow(status=409)["error_code"]
    x.work(v["run_id"])  # a worker that an AI session started orders nothing, whatever a person confirmed before
    done = x.get_run(v["run_id"])
    assert done["run_status"] == "COMPLETED_WITH_HOLDS" and "AGENT_OR_CI_SESSION" in done["ai"]["real_gate_refusals"][0]["code"]
    monkeypatch.delenv("CLAUDECODE")
    monkeypatch.delenv("BN_CLIENT_SPENDING_ENABLED")
    assert x.missing(x.offer(x.piece())) == {"CLIENT_SPENDING_OFF"} and not x.see()["open"]
    monkeypatch.setenv("BN_CLIENT_SPENDING_ENABLED", "1")
    monkeypatch.setenv("BN_ENV", "production")  # a server that nobody opened
    assert shut(x) == "ACTIVATION_MISSING"
    assert not x.fake.calls


def test_without_the_worker_nothing_is_started(paid, monkeypatch):
    x = paid("wrk")
    x.allow()
    monkeypatch.delenv("BN_GENERATION_WORKER_ENABLED")
    monkeypatch.setattr("brain_nexus.agents.central_brain.production_b9c_handover._workers_polling", _nobody)
    assert x.missing(x.offer(x.piece())) == {"GENERATION_WORKER_REQUIRED"}
    assert x.pay(status=409)["error_code"] == "CLIENT_RUN_NOT_POSSIBLE"


async def _nobody(_real=False):
    return False


# ---- how much -------------------------------------------------------------------------------------------------------------------
def test_expired_used_up_changed_and_a_figure_that_moved(paid, admin_engine):
    x = paid("end")
    most = x.offer(x.piece())["max_microcredits"]
    x.allow(most=most)
    assert x.pay(max_microcredits=most - 1, status=409)["error_code"] == "CLIENT_FIGURE_CHANGED"
    assert x.pay(confirm=False, status=409)["error_code"] == "CONFIRM_SPEND_REQUIRED"
    first = x.pay()
    assert x.missing(x.offer(x.piece())) == {"CLIENT_BUDGET_USED_UP"}  # the first run still needs it
    change(admin_engine, "UPDATE client_spend_approvals SET created_at = now() - interval '40 days', expires_at = now() -"
                         " interval '1 day' WHERE tenant_id=:t", t=x.tn)
    assert x.missing(x.offer(x.piece())) == {"CLIENT_BUDGET_EXPIRED"} and x.see()["budgets"][0]["state"] == "expired"
    x.work(first["run_id"])  # confirmed while it was in force; it ended before the first order
    v = x.get_run(first["run_id"])
    assert v["run_status"] == "COMPLETED_WITH_HOLDS" and v["ai"]["real_gate_refusals"][0]["code"] == "CLIENT_BUDGET_EXPIRED"
    x.allow(most=2 * most, run=most - 1)
    assert x.missing(x.offer(x.piece())) == {"CLIENT_RUN_ABOVE_BUDGET"}
    x.allow(most=2 * most)
    assert x.offer(x.piece())["possible"]
    change(admin_engine, "UPDATE client_spend_approvals SET config_sha256 = repeat('0', 64) WHERE tenant_id=:t", t=x.tn)
    assert x.missing(x.offer(x.piece())) == {"CLIENT_PRICES_CHANGED"} and x.see()["budgets"][0]["state"] == "prices_changed"
    assert not x.fake.calls and v["real_spend_authorized"]


def test_two_starts_at_once_never_share_the_same_money(paid, admin_engine):
    x = paid("two")
    most = x.offer(x.piece())["max_microcredits"]
    x.allow(most=most)
    bodies, got = [x.piece(), x.piece(topic="Keeping losses small")], []
    gate = threading.Barrier(2)

    def go(body, k):
        gate.wait()
        r = x.http.post(f"{URL}/runs", headers={"Authorization": x.http_head(k), "Idempotency-Key": uuid.uuid4().hex},
                        json={**body, "confirm": True, "max_microcredits": most, "code": x.codes[k]})
        got.append((r.status_code, r.json().get("run_status") or r.json()["error_code"]))

    ts = [threading.Thread(target=go, args=a) for a in zip(bodies, ("maker", "second"), strict=True)]
    [t.start() for t in ts]
    [t.join(60) for t in ts]
    assert sum(1 for g in got if g == (202, "QUEUED")) == 1, got  # the other is refused, or held before anything is ordered
    assert {g[1] for g in got} <= {"QUEUED", "COMPLETED_WITH_HOLDS", "CLIENT_RUN_NOT_POSSIBLE"}, got
    assert rows(admin_engine, "SELECT count(*) FROM client_paid_runs WHERE tenant_id=:t", t=x.tn) == [(1,)]


# ---- when something breaks -------------------------------------------------------------------------------------------------------
@needs_renderer
def test_a_crash_after_an_order_buys_nothing_twice(paid, admin_engine, monkeypatch):
    x = paid("die")
    x.allow()
    rid = x.pay()["run_id"]
    link, n = gen.link, []

    def stops(*a, **kw):  # the picture is answered, stored and linked; then the process ends
        out = link(*a, **kw)
        if a[3].asset_sha256 and not n:
            n.append(1)
            raise KeyboardInterrupt
        return out

    with monkeypatch.context() as m:
        m.setattr(gen, "link", stops)
        with pytest.raises(KeyboardInterrupt):
            x.work(rid)
    first = [r.idempotency_key for _p, r in x.fake.seen]
    x.work(rid)
    assert real_media(x.get_run(rid))["status"] == "COMPLETE"
    assert len(first) == 2 and [r.idempotency_key for _p, r in x.fake.seen] == first
    assert ledger(admin_engine, x.tn) == [("openai", "reserve", 2), ("openai", "settle", 2)]


@needs_renderer
def test_an_unclear_charge_stops_the_client_until_it_is_settled(paid, admin_engine):
    x = paid("unc")
    x.allow()
    rid = x.pay()["run_id"]

    def unclear(_prov, r, _n):
        if r.operation is Operation.IMAGE:
            raise ProviderError(ErrorKind.READ_TIMEOUT, "no answer", charge=ChargeStatus.UNKNOWN)

    x.fake.rule = unclear
    x.work(rid)
    x.fake.rule = None
    assert stage(x.get_run(rid), 14)["reason"].startswith("REAL_ASSET_MISSING")
    assert ("openai", "uncertain", 1) in ledger(admin_engine, x.tn)
    assert x.missing(x.offer(x.piece())) == {"CLIENT_CHARGE_UNCLEAR"} and x.see()["budgets"][0]["unclear_microcredits"] > 0
    x.work(rid)
    assert x.fake.calls == {"openai": 2}


def test_the_public_order_route_never_uses_a_paid_run(paid):
    """Only the worker that carries the run out is bound to its money; a request that names the run is not."""
    x = paid("pub")
    x.allow()
    rid = x.pay()["run_id"]
    r = x.http.post("/sandbox/v1/production/runs", headers={"Authorization": x.http_head("maker"), "Idempotency-Key": uuid.uuid4().hex},
                    json={**x.piece(), "ai_mode": "real", "ai_scope": "script", "max_microcredits": 200_000})
    assert r.status_code == 202 and not (r.json()["real_spend_authorized"])
    x.work(r.json()["run_id"])  # an ordinary real run: neither a development authorization nor staging records are there
    assert x.get_run(r.json()["run_id"])["run_status"] == "COMPLETED_WITH_HOLDS" and not x.fake.calls
    assert x.get_run(rid)["run_status"] == "QUEUED"


def test_the_approval_ends_by_itself(paid):
    x = paid("ttl")
    b = x.allow(days=2)
    left = datetime.fromisoformat(b["expires_at"].replace("Z", "+00:00")) - datetime.now(timezone.utc)
    assert timedelta(days=1, hours=23) < left < timedelta(days=2) and b["human_name"] == NAMES["boss"]


def as_server(monkeypatch):
    """``BN_ENV=staging`` for everything about money and people. The test has no workflow server with certificates and no separate core worker:
    only the hand-over to them stays that of a test."""
    from brain_nexus.config import settings as cfg
    from brain_nexus.workflows import worker

    here, workers = cfg.load_runtime_config(), cfg.load_worker_config()
    for m in (cfg, worker):
        monkeypatch.setattr(m, "load_runtime_config", lambda sources=None: here)
    monkeypatch.setattr(cfg, "load_worker_config", lambda *a, **k: workers)
    monkeypatch.setenv("BN_ENV", "staging")


@needs_renderer
def test_a_worker_on_a_server_that_nobody_opened_orders_nothing(paid, admin_engine, monkeypatch):
    """Everything else is there: the switches, the keys, the client's budget and a piece a person confirmed. Only the two people are missing."""
    x = paid("nob")
    x.allow()
    v = x.pay()
    as_server(monkeypatch)
    x.work(v["run_id"])
    assert "ACTIVATION_MISSING" in x.get_run(v["run_id"])["ai"]["real_gate_refusals"][0]["code"]
    assert not x.fake.calls and ledger(admin_engine, x.tn) == []


@needs_renderer
def test_a_server_that_two_people_opened_makes_a_real_piece_and_stops_when_one_of_them_ends_it(paid, admin_engine, db, settings, monkeypatch):
    """The rules of a server, with stand-in providers: no terminal code, one person may allow a budget and start a piece within it."""
    x = paid("srv")
    page = server_people(monkeypatch, db, settings)
    as_server(monkeypatch)
    assert x.missing(x.offer(x.piece())) >= {"ACTIVATION_MISSING"}  # nobody opened this server
    assert x.allow(code=None, status=409)["error_code"] == "ACTIVATION_MISSING"
    page.approve()
    assert x.missing(x.offer(x.piece())) >= {"ACTIVATION_NOT_CONFIRMED"}  # the Super Admin alone
    assert x.allow(code=None, status=409)["error_code"] == "ACTIVATION_NOT_CONFIRMED"
    page.confirm()
    assert x.missing(x.offer(x.piece())) == {"CLIENT_BUDGET_MISSING"}  # open, and still nothing without a budget of this client
    # the ceilings are those of the two people, no longer those of a development computer
    assert x.see()["owner_limits"]["by_provider"] == {"openai": 30_000_000, "elevenlabs": 20_000_000, "heygen": 25_000_000}
    assert x.allow(most=30_000_001, run=1_000_000, code=None, status=422)["error_code"] == "CLIENT_LIMIT_INVALID"
    assert x.allow(most=25_000_000, run=1_000_000, code=None)["max_microcredits"] == 25_000_000
    o = x.offer(x.piece())
    assert o["possible"] and not o["code_needed"] and o["command"] is None, o["missing"]
    hindi = x.offer({**x.piece(), "topic": "Mutual funds and SIP basics", "language": "hi"})
    assert "WORDING_NOT_APPROVED" in x.missing(hindi)  # nobody approved the Hindi notice: said before anything is paid
    # whoever allowed the budget may also start: the highest cost of this piece is still confirmed, and still has to be the exact one
    change(admin_engine, "UPDATE client_spend_approvals SET actor_id = :a WHERE tenant_id=:t", a=f"maker-{x.tn}", t=x.tn)
    assert x.pay(max_microcredits=o["max_microcredits"] + 1, code=None, status=409)["error_code"] == "CLIENT_FIGURE_CHANGED"
    v, late = x.pay(code=None), x.pay(code=None)
    x.work(v["run_id"])
    assert real_media(x.get_run(v["run_id"]))["status"] == "COMPLETE" and x.fake.calls == {"openai": 2}
    assert ledger(admin_engine, x.tn) == [("openai", "reserve", 2), ("openai", "settle", 2)]
    page.end("reviewer")  # at once, also for a piece that a person already confirmed
    assert shut(x) == "ACTIVATION_ENDED" and x.missing(x.offer(x.piece())) >= {"ACTIVATION_ENDED"}
    x.work(late["run_id"])
    assert "ACTIVATION_ENDED" in x.get_run(late["run_id"])["ai"]["real_gate_refusals"][0]["code"] and x.fake.calls == {"openai": 2}
