"""Mission 45: an order that was sent and whose answer never came. Throwaway database; every provider here is a stand-in in this
process, no network. The outcome becomes "unknown" after the stated time, the money stays reserved, nothing is ever sent again."""

from __future__ import annotations

import os
import secrets
import subprocess
import sys
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import text

import brain_nexus
from brain_nexus.connectors import lost_orders as lo
from brain_nexus.connectors import staging_usage as su
from brain_nexus.connectors.adapters.heygen_adapter import order_title
from brain_nexus.connectors.lost_orders import FoundOrder
from brain_nexus.connectors.provider_types import ChargeStatus, ErrorKind, ProviderError
from brain_nexus.core.contracts import Decision
from brain_nexus.core.guardian import alerts as AL
from brain_nexus.core.guardian.open_orders import OpenOrders
from brain_nexus.scenarios import inprocess
from brain_nexus.tests.conftest import B1, T1, T2, principal
from brain_nexus.tests.test_gateway_db import make_gw, req
from brain_nexus.tests.test_heygen_adapter import adapter as heygen
from brain_nexus.tests.test_heygen_adapter import config as heygen_config
from brain_nexus.tests.test_heygen_adapter import ok as answer
from brain_nexus.tests.test_heygen_adapter import vreq
from brain_nexus.tests import test_staging_usage_db as U
from brain_nexus.tests.test_staging_usage_db import BILLING, OWNER, RATE, FakeReal, limits, records  # noqa: F401 - a fixture among them

OP, G = "platform-operator", "/sandbox/v1/guardian"
P = principal
MODEL = "lost-model"  # an own one: the statistics of other tests count the orders of theirs


def gateway(*a, **kw):
    gw, ft = U.gateway(*a, **kw)
    gw.rates = {**gw.rates, ("openai", MODEL): RATE.model_copy(update={"model_id": MODEL})}
    return gw, ft


def oreq(**kw):
    return U.oreq(model_id=MODEL, **kw)


@pytest.fixture
def staging_auth(db, settings):
    owner = P(**OWNER)
    su.authorize(db, settings, owner, provider_id="openai", allowed_models=[MODEL], expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
                 evidence_ref="decision-record:test-only")
    yield owner
    su.revoke(db, settings, owner, provider_id="openai", reason="test teardown")


class Findable(FakeReal):
    """A stand-in that can be asked for an order."""

    def __init__(self, found=None, **kw):
        super().__init__(**kw)
        self.found, self.asked = found, []

    def find_order(self, key, *, operation, model_id, since):
        self.asked.append((key, operation, model_id))
        if isinstance(self.found, Exception):
            raise self.found
        return self.found


def order(admin_engine, key: str) -> dict:
    with admin_engine.connect() as c:
        return dict(c.execute(text(
            "SELECT o.request_id, o.state, o.error_kind, o.charge_status, o.attempts, o.cost_microcredits, o.provider_request_ref,"
            " r.state AS money, r.amount_microcredits AS amount FROM provider_requests o LEFT JOIN spend_reservations r"
            " ON r.reservation_id=o.reservation_id WHERE o.idempotency_key=:k"), {"k": key}).mappings().one())


def reserved(admin_engine) -> int:
    with admin_engine.connect() as c:
        return int(c.execute(text("SELECT coalesce(sum(reserved_microcredits), 0) FROM spend_accounts WHERE tenant_id=:t AND provider_id='openai'"
                                  " AND NOT synthetic"), {"t": T1}).scalar_one())


def age(admin_engine, key: str, seconds: int = 7200) -> None:
    """Only here: time passes. The last attempt was ``seconds`` ago."""
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("UPDATE provider_requests SET updated_at = clock_timestamp() - make_interval(secs => :s) WHERE idempotency_key=:k"),
                  {"s": seconds, "k": key})


def said(admin_engine, key: str, event: str) -> int:
    with admin_engine.connect() as c:
        return c.execute(text("SELECT count(*) FROM audit_log WHERE event->'envelope'->>'event_type'=:e AND"
                              " event->'envelope'->>'idempotency_key'=:k"), {"e": event, "k": key}).scalar_one()


class Slow:
    """An order whose answer is still out: it runs in a thread until ``answer`` lets the provider reply."""

    def __init__(self, gw, fake, r):
        self.gate, self.r = fake.gate, r
        self.pool = ThreadPoolExecutor(1)
        self.job = self.pool.submit(gw.execute, P(), P().scope, r)
        for _ in range(200):
            if fake.calls:
                return
            threading.Event().wait(0.05)
        raise AssertionError("the order was never sent")

    def answer(self):
        self.gate.set()
        out = self.job.result(30)
        self.pool.shutdown()
        return out


@pytest.fixture
def lost(db, settings, admin_engine, limits, staging_auth):  # noqa: F811
    """Make an order whose outcome is unknown. Everything that a test leaves open is settled afterwards."""
    keys: list[str] = []
    waiting: list[Slow] = []

    def make(fake):
        limits()
        fake.gate = threading.Event()
        gw, _ = gateway(db, settings, fake)
        r = oreq()
        keys.append(r.idempotency_key)
        s = Slow(gw, fake, r)
        waiting.append(s)
        return gw, r, s
    make.keys = keys
    yield make
    for s in waiting:
        s.gate.set()
        s.job.exception(30)
    gw, _ = gateway(db, settings, FakeReal())
    for k in keys:
        gw.reconcile(P(), k, actual_cost_microcredits=None, evidence_ref="test teardown", actor=P(**BILLING))


# ---- the program is killed in between ------------------------------------------------------------------------------------------
CHILD = r"""
import sys, time
from datetime import datetime
from brain_nexus.config.settings import TEST_DB_NAME, load_settings
from brain_nexus.connectors import gateway_policy as gp
from brain_nexus.connectors.provider_gateway import ProviderGateway
from brain_nexus.connectors.provider_types import ContentPart, Message, Operation, ProviderRequest, RateSnapshot
from brain_nexus.core.authz import Principal
from brain_nexus.core.contracts import Scope
from brain_nexus.infra.db import Database

class Hangs:
    provider_id, synthetic, supported_operations = "openai", False, frozenset({Operation.TEXT})
    def execute(self, request, *, timeout_s, cancel):
        print("SENT", flush=True)
        time.sleep(120)
    def health(self):
        return {}

tenant, brand, key = sys.argv[1:4]
s = load_settings()
gw = ProviderGateway(Database(s.app_dsn()), s, environ={"BN_ENV": "dev", "BN_PROVIDER_REAL_ENABLED": "1"},
                     gateway_settings=gp.GatewaySettings(registry_decision_overrides={"openai": "APPROVED"}),
                     rates={("openai", "lost-model"): RateSnapshot(provider_id="openai", model_id="lost-model", version="t1", unit="token",
                            input_microcredits_per_unit=1, output_microcredits_per_unit=2, source="OWNER_VERIFIED")})
gw.register_adapter_factory("openai", Hangs, supported_operations=frozenset({Operation.TEXT}))
p = Principal(actor_id="actor-a1", roles=frozenset({"publisher"}), human=False, scope=Scope(tenant_id=tenant, brand_id=brand, property_id=None))
out = gw.execute(p, p.scope, ProviderRequest(idempotency_key=key, correlation_id="corr-" + key, tenant_id=tenant, brand_id=brand, provider_id="openai",
    model_id="lost-model", operation=Operation.TEXT, max_output_units=50, run_id="run-killed",
    messages=(Message(role="user", parts=(ContentPart(kind="text", text="hello world"),), trusted=False),)))
print("ENDED", out.reason, flush=True)
"""


def test_a_program_killed_after_sending_leaves_an_unknown_outcome_and_the_money_reserved(db, settings, admin_engine, lost, limits):  # noqa: F811
    limits()
    before, key = reserved(admin_engine), f"idem-{uuid.uuid4()}"
    lost.keys.append(key)
    env = {**os.environ, "PYTHONPATH": str(Path(brain_nexus.__file__).parents[1])}
    child = subprocess.Popen([sys.executable, "-c", CHILD, T1, B1, key], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        line = child.stdout.readline().strip()
    finally:
        child.kill()  # no clean end: SIGKILL, on Windows TerminateProcess
        _, err = child.communicate(timeout=30)
    assert line == "SENT", err[-1500:]

    o = order(admin_engine, key)
    assert (o["state"], o["attempts"]) == ("SENT", 1) and o["amount"] > 0
    assert reserved(admin_engine) == before + o["amount"]
    gw, _ = gateway(db, settings, again := FakeReal())
    assert lo.lose(gw, T1, B1, o["request_id"]) is False  # just sent: its program may still be waiting
    age(admin_engine, key)
    assert lo.lose_all(gw, T1) == 1

    o = order(admin_engine, key)
    assert (o["state"], o["error_kind"], o["charge_status"], o["money"]) == ("UNCERTAIN", lo.LOST, "UNKNOWN", "UNCERTAIN")
    assert reserved(admin_engine) == before + o["amount"]
    out = gw.execute(P(), P().scope, oreq(idempotency_key=key))  # the same work asked for again
    assert (out.decision, out.reason, again.calls) == (Decision.HOLD, "UNCERTAIN", 0)
    assert lo.lose_all(gw, T1) == 0 and said(admin_engine, key, "provider.uncertain") == 1


def test_the_wait_is_never_shorter_than_the_program_itself_would_wait(monkeypatch):
    monkeypatch.delenv(lo.LIMIT_ENV, raising=False)
    assert (lo.limit_s(), lo.waited_enough(10), lo.waited_enough(1200), lo.waited_enough(None)) == (900, 900, 2400, 3600)
    monkeypatch.setenv(lo.LIMIT_ENV, "5")  # too short is not possible
    assert lo.limit_s() == 900
    monkeypatch.setenv(lo.LIMIT_ENV, "not a number")
    assert lo.limit_s() == 900


# ---- two at once ----------------------------------------------------------------------------------------------------------------
def test_two_workers_at_once_give_an_order_up_once(db, settings, admin_engine, lost):
    gw, r, _ = lost(FakeReal())
    age(admin_engine, r.idempotency_key)
    rid, start = order(admin_engine, r.idempotency_key)["request_id"], threading.Barrier(2)

    def worker():
        mine, _ = gateway(db, settings, FakeReal())
        start.wait(10)
        return lo.lose(mine, T1, B1, rid)
    with ThreadPoolExecutor(2) as pool:
        assert sorted(f.result(30) for f in [pool.submit(worker), pool.submit(worker)]) == [False, True]
    assert [x["kind"] for x in records(admin_engine, r.idempotency_key)] == ["RESERVED", "UNCERTAIN"]
    assert said(admin_engine, r.idempotency_key, "provider.uncertain") == 1


def test_the_answer_and_the_giving_up_at_the_same_time_count_the_money_once(db, settings, admin_engine, lost):
    for _ in range(4):
        before = reserved(admin_engine)
        gw, r, slow = lost(FakeReal())
        age(admin_engine, r.idempotency_key)
        rid = order(admin_engine, r.idempotency_key)["request_id"]
        with ThreadPoolExecutor(1) as pool:
            other = pool.submit(lo.lose, gateway(db, settings, FakeReal())[0], T1, B1, rid)
            out = slow.answer()
            other.result(30)
        o = order(admin_engine, r.idempotency_key)
        assert (out.decision, out.response.output_text) == (Decision.ALLOW, "fake")
        assert o["state"] in ("SUCCEEDED", "RECONCILED") and (o["money"], o["cost_microcredits"]) == ("SETTLED", 20)
        assert reserved(admin_engine) == before


# ---- the answer comes after all -------------------------------------------------------------------------------------------------
def test_a_late_answer_is_used_and_paid_once_and_is_there_for_whoever_asks_again(admin_engine, lost):
    before = reserved(admin_engine)
    gw, r, slow = lost(fake := FakeReal())
    age(admin_engine, r.idempotency_key)
    assert lo.lose_all(gw, T1) == 1
    out = slow.answer()
    assert (out.decision, out.reason, out.response.output_text) == (Decision.ALLOW, "SUCCEEDED", "fake")
    o = order(admin_engine, r.idempotency_key)
    assert (o["state"], o["charge_status"], o["money"], o["cost_microcredits"]) == ("RECONCILED", "CONFIRMED", "SETTLED", 20)
    assert reserved(admin_engine) == before
    again = gw.execute(P(), P().scope, r)
    assert (again.reason, again.response.output_text, fake.calls) == ("DUPLICATE_SUCCEEDED", "fake", 1)


def test_a_late_refusal_gives_the_money_back(admin_engine, lost):
    before = reserved(admin_engine)
    gw, r, slow = lost(fake := FakeReal(script=[ProviderError(ErrorKind.INVALID_REQUEST, "refused", charge=ChargeStatus.NONE)]))
    age(admin_engine, r.idempotency_key)
    assert lo.lose_all(gw, T1) == 1
    assert slow.answer().decision is not Decision.ALLOW
    o = order(admin_engine, r.idempotency_key)
    assert (o["state"], o["charge_status"], o["money"]) == ("RECONCILED", "NONE", "RELEASED")
    assert reserved(admin_engine) == before and fake.calls == 1


def test_what_a_person_settled_stays_when_the_answer_comes_later(admin_engine, lost):
    gw, r, slow = lost(FakeReal())
    age(admin_engine, r.idempotency_key)
    assert lo.lose_all(gw, T1) == 1
    assert gw.reconcile(P(), r.idempotency_key, actual_cost_microcredits=7, evidence_ref="invoice line 7", actor=P(**BILLING)).reason == "RECONCILED"
    assert slow.answer().response.output_text == "fake"  # the work is not thrown away
    o = order(admin_engine, r.idempotency_key)
    assert (o["state"], o["money"], o["cost_microcredits"]) == ("RECONCILED", "SETTLED", 7)
    assert said(admin_engine, r.idempotency_key, "provider.late_answer") == 1


# ---- the provider is asked ------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("found,result,state,money,cost", [
    (FoundOrder("not_charged", "ref-1"), "SETTLED", "RECONCILED", "RELEASED", 0),
    (FoundOrder("completed", "ref-1", 10, 5), "SETTLED", "RECONCILED", "SETTLED", 20),
    (FoundOrder("completed", "ref-1"), "PRICE_UNKNOWN", "UNCERTAIN", "UNCERTAIN", None),
    (FoundOrder("open", "ref-1"), "OPEN", "UNCERTAIN", "UNCERTAIN", None),
    (FoundOrder("unknown"), "UNKNOWN", "UNCERTAIN", "UNCERTAIN", None),
    (ProviderError(ErrorKind.READ_TIMEOUT, "no answer"), "NO_ANSWER", "UNCERTAIN", "UNCERTAIN", None),
])
def test_only_what_the_provider_states_for_certain_settles_an_order(admin_engine, lost, found, result, state, money, cost):
    gw, r, _ = lost(fake := Findable(found))
    age(admin_engine, r.idempotency_key)
    assert lo.ask_all(gw, T1) == {}  # not given up yet: nobody is asked
    assert lo.lose_all(gw, T1) == 1
    assert lo.ask_all(gw, T1) == {result: 1}
    assert fake.asked == [(r.idempotency_key, "text", MODEL)] and fake.calls == 1
    o = order(admin_engine, r.idempotency_key)
    assert (o["state"], o["money"]) == (state, money) and (cost is None or o["cost_microcredits"] == cost)
    if result == "PRICE_UNKNOWN":  # it was made, and its number helps the person
        assert (o["charge_status"], o["provider_request_ref"]) == ("CONFIRMED", "ref-1")


def test_a_provider_that_is_switched_off_is_not_even_asked(admin_engine, lost, kill_switch):
    gw, r, _ = lost(fake := Findable(FoundOrder("not_charged")))
    age(admin_engine, r.idempotency_key)
    assert lo.lose_all(gw, T1) == 1
    with kill_switch("provider", "openai"):
        assert lo.ask_all(gw, T1) == {"NOT_ASKED": 1}
    assert fake.asked == [] and order(admin_engine, r.idempotency_key)["state"] == "UNCERTAIN"


def _film(key, **kw):
    return {"id": "v1", "title": order_title(heygen_config(), key), "status": "completed", "duration": 42.3,
            "created_at": datetime.now(timezone.utc).timestamp(), **kw}


@pytest.mark.parametrize("change,more,expected", [
    ({}, False, ("completed", "v1", 60)),
    ({"duration": None}, False, ("completed", "v1", None)),
    ({"status": "failed"}, False, ("not_charged", "v1", None)),
    ({"status": "processing"}, False, ("open", "v1", None)),
    ({"title": "another film"}, False, ("unknown", None, None)),
    ({"created_at": 1_000_000}, False, ("unknown", None, None)),  # an old film with the same name
    ({"created_at": None}, False, ("unknown", None, None)),
    ({}, True, ("unknown", None, None)),  # the list goes on: another film could have the same name
])
def test_heygen_finds_a_film_by_the_name_it_got_from_the_key(change, more, expected):
    key = vreq().idempotency_key
    page = {"data": [_film(key, **change)], "has_more": more, **({"next_token": "t"} if more else {})}
    a, t, _ = heygen({("GET", "/v3/videos?"): [answer(page)]})
    f = a.find_order(key, operation="video", model_id=vreq().model_id, since=datetime.now(timezone.utc) - timedelta(minutes=5))
    assert (f.state, f.ref, f.output_units) == expected
    assert {c["method"] for c in t.calls} == {"GET"}  # it only reads


def test_heygen_two_films_with_the_name_or_another_kind_of_order_prove_nothing():
    key, since = vreq().idempotency_key, datetime.now(timezone.utc) - timedelta(minutes=5)
    a, t, _ = heygen({("GET", "/v3/videos?"): [answer({"data": [_film(key), _film(key, id="v2")], "has_more": False})]})
    assert a.find_order(key, operation="video", model_id=vreq().model_id, since=since) == FoundOrder("unknown")
    n = len(t.calls)
    assert a.find_order(key, operation="speech", model_id="x", since=since) == FoundOrder("unknown") and len(t.calls) == n


# ---- a person decides, and an alert names it -------------------------------------------------------------------------------------
TOK = {n: secrets.token_urlsafe(32) for n in ("admin", "biller", "publisher", "viewer", "other")}
TABLE = {
    TOK["admin"]: {"actor_id": "m45l-admin", "roles": ["platform_admin"], "tenant_id": OP, "human": True},
    TOK["biller"]: {"actor_id": "billing-human-1", "roles": ["billing_approver"], "tenant_id": T1, "human": True},
    TOK["publisher"]: {"actor_id": "actor-a1", "roles": ["publisher"], "tenant_id": T1, "human": True},
    TOK["viewer"]: {"actor_id": "m45l-viewer", "roles": ["client_viewer"], "tenant_id": T1, "brand_id": B1, "human": True},
    TOK["other"]: {"actor_id": "m45l-other", "roles": ["billing_approver"], "tenant_id": T2, "human": True},
}


def H(who: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {TOK[who]}", "Idempotency-Key": f"m45l-{uuid.uuid4()}"}


@pytest.fixture(scope="module")
def c(db, settings):
    with inprocess.build_client(settings, db, TABLE) as client:
        yield client


def alerts(db, request_id) -> list[dict]:
    with db.scoped(OP) as conn:
        return [a for a in AL.rows(conn, OP, "open") if a["source"] == "open_order" and a["subject_id"] == str(request_id)]


def test_an_alert_names_the_order_until_a_billing_approver_settles_it_with_evidence(c, db, settings, admin_engine, lost):
    before = reserved(admin_engine)
    gw, r, _ = lost(FakeReal())
    age(admin_engine, r.idempotency_key)
    checks = OpenOrders(db, settings, gateway=lambda: gw)
    done = checks.check()
    assert done["given_up"] == 1 and done["waiting"] >= 1
    rid = str(order(admin_engine, r.idempotency_key)["request_id"])
    a, = alerts(db, rid)
    assert "OpenAI" in a["title"] and "Tenant A" in str(a) and "reserved" in str(a)
    checks.check()
    assert len(alerts(db, rid)) == 1  # the same fact is one alert

    seen = {w: c.get(f"{G}/open-orders", headers=H(w)) for w in TOK}
    assert {w: x.status_code for w, x in seen.items()} == {"admin": 200, "biller": 200, "publisher": 403, "viewer": 403, "other": 200}
    mine = {w: [i for i in seen[w].json()["items"] if i["request_id"] == rid] for w in ("admin", "biller", "other")}
    assert (mine["admin"][0]["you_may_settle"], mine["biller"][0]["you_may_settle"], mine["other"]) == (False, True, [])
    assert mine["biller"][0]["reserved_micro_usd"] == reserved(admin_engine) - before

    def settle(who, **kw):
        x = c.post(f"{G}/open-orders/{rid}/settle", headers=H(who), json={"tenant_id": T1, "charged_usd": "0.000007", "evidence": "invoice line 7", **kw})
        return x.status_code, x.json().get("error_code")
    # administrators are kept apart from those who approve money
    assert settle("admin")[0] == settle("publisher")[0] == settle("viewer")[0] == settle("other")[0] == 403
    assert settle("other", tenant_id=T2)[0] == 404
    assert settle("biller", evidence="sk-" + "Zz9" * 10)[0] == 422
    assert {settle("biller", charged_usd=x)[0] for x in ("0", "-1", "NaN", "0.0000001", "much")} == {422}
    o = order(admin_engine, r.idempotency_key)
    assert (o["state"], reserved(admin_engine)) == ("UNCERTAIN", before + o["amount"]) and len(alerts(db, rid)) == 1
    assert settle("biller") == (200, None)
    o = order(admin_engine, r.idempotency_key)
    assert (o["state"], o["money"], o["cost_microcredits"], reserved(admin_engine)) == ("RECONCILED", "SETTLED", 7, before)
    assert alerts(db, rid) == [] and settle("biller") == (409, "NOT_UNCERTAIN")


def test_who_asked_for_the_order_does_not_settle_it_and_nothing_charged_frees_the_amount(c, db, settings, admin_engine, limits, staging_auth, lost):  # noqa: F811
    limits(approved_by="billing-human-2")
    before, fake = reserved(admin_engine), FakeReal(gate=threading.Event())
    gw, _ = gateway(db, settings, fake)
    r, me = oreq(), P(actor="billing-human-1", human=True)
    lost.keys.append(r.idempotency_key)
    with ThreadPoolExecutor(1) as pool:
        job = pool.submit(gw.execute, me, me.scope, r)
        while not fake.calls and not job.done():
            threading.Event().wait(0.05)
        age(admin_engine, r.idempotency_key)
        assert lo.lose_all(gw, T1) == 1
        body = {"tenant_id": T1, "charged_usd": None, "evidence": "the account shows nothing"}
        rid = order(admin_engine, r.idempotency_key)["request_id"]
        x = c.post(f"{G}/open-orders/{rid}/settle", headers=H("biller"), json=body)
        assert (x.status_code, x.json()["error_code"]) == (403, "SELF_APPROVAL")
        done = gw.reconcile(P(), r.idempotency_key, actual_cost_microcredits=None, evidence_ref=body["evidence"], actor=P(actor="billing-human-2", roles=("billing_approver",), human=True))
        assert done.reason == "RECONCILED" and reserved(admin_engine) == before
        fake.gate.set()
        job.result(30)


def test_a_practice_order_ends_by_itself_because_nobody_charges_it(db, settings, admin_engine):
    gw, _ = make_gw(db, settings)
    r = req()
    assert gw.execute(P(), P().scope, r).decision is Decision.ALLOW
    with admin_engine.begin() as c:  # as if its program had stopped before the answer
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("UPDATE spend_accounts SET reserved_microcredits = reserved_microcredits + x.amount_microcredits FROM spend_reservations x"
                       " JOIN provider_requests o ON o.reservation_id=x.reservation_id WHERE o.idempotency_key=:k AND"
                       " spend_accounts.tenant_id=x.tenant_id AND spend_accounts.provider_id=x.provider_id AND spend_accounts.synthetic"),
                  {"k": r.idempotency_key})
        c.execute(text("UPDATE spend_reservations SET state='RESERVED' WHERE reservation_id=(SELECT reservation_id FROM provider_requests"
                       " WHERE idempotency_key=:k)"), {"k": r.idempotency_key})
        c.execute(text("UPDATE provider_requests SET state='SENT', updated_at=clock_timestamp() - interval '2 hours' WHERE idempotency_key=:k"),
                  {"k": r.idempotency_key})
    assert lo.lose_all(gw, T1) == 1
    o = order(admin_engine, r.idempotency_key)
    assert (o["state"], o["charge_status"], o["money"]) == ("RECONCILED", "NONE", "RELEASED")
    assert all(i["request_id"] != str(o["request_id"]) for i in OpenOrders(db, settings).read()["items"])
