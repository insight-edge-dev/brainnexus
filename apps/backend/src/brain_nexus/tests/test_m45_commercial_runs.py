"""Mission 45: the runs that look at money and separation read the records of the client instead of typed figures. W27 its credits, W29 the lines
of real orders, W31 its plan, payments and documents, W32 its separation. Throwaway database, everything synthetic, no provider is asked."""

from __future__ import annotations

import json
import re
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from brain_nexus.app import create_app
from brain_nexus.connectors.provider_types import ErrorKind, ProviderError
from brain_nexus.core import limit_refusals
from brain_nexus.core.authz import DevTokenAuthenticator, Principal
from brain_nexus.core.clients import ClientError, ClientStore
from brain_nexus.core.commercial import commercial_records as cr
from brain_nexus.core.commercial import invoices, wallet
from brain_nexus.core.commercial import work_credits as wc
from brain_nexus.core.commercial.payments import Payments, StandInGateway
from brain_nexus.core.contracts import Scope, format_utc
from brain_nexus.tests import test_gateway_db as gwt
from brain_nexus.tests.conftest import B1, T1, TOKEN_TABLE, TOKENS
from brain_nexus.tests.test_m45_client_ledger import api, head, record  # noqa: F401
from brain_nexus.tests.test_m45_commercial_db import A, BOSS, B, M, CachedReal, _issued, fresh, world  # noqa: F401
from brain_nexus.tests.test_m45_work_credits import ONE, end, hold, priced  # noqa: F401
from brain_nexus.tests.test_staging_usage_db import gateway, limits, oreq, staging_auth  # noqa: F401
from brain_nexus.tests.wire_rules import wire_errors

W27, W31, W32 = "/sandbox/v1/continuity/checks", "/sandbox/v1/subscriptions/runs", "/sandbox/v1/tenancy/runs"


def post(api, path: str, body: dict | None = None, who: str = "f", status: int = 202) -> dict:  # noqa: F811
    r = api.post(path, headers=head(who), json={"from_records": True} if body is None else body)
    assert r.status_code == status, r.text
    assert status != 202 or not wire_errors(r.json()), wire_errors(r.json())
    return r.json()


def states(got: dict) -> dict[str, str]:
    return {c["what"]: c["state"] for c in got["recorded"]}


def plan(db, settings) -> dict[str, str]:
    return states(cr.read_w31(db, settings, A, ONE))


# ---- W27 ------------------------------------------------------------------------------------------------------------------------
def test_the_guardian_reads_how_long_the_credits_of_the_client_last(db, api, fresh, priced):  # noqa: F811
    def credits(who: str = "f") -> dict:
        return post(api, W27, who=who)["report"]["billing"]

    first = credits()
    assert first["client_credits"]["status"] == "GREEN" and first["client_credits"]["days_left"] is None and first["synthetic_wallet"] is None
    assert str(100 * M) not in json.dumps(first)  # a person of one brand reads no total of the client
    hold(db, wc.Work("order:m45r-a", "picture", 48))
    end(db, "order:m45r-a", 48)  # 96 of 100 on the first day
    low = credits()
    assert low["client_credits"]["status"] == "LOW" and low["client_credits"]["days_left"] < 1 and low["alerts"] == first["alerts"] + 1
    fresh.act(BOSS, A, {"action": "suspend", "reason": "a test of the stop", "expected_version": fresh.view(BOSS, A)["subscription"]["version"]})
    stopped = credits()["client_credits"]
    assert stopped["status"] == "STOPPED" and "suspended" in stopped["why"]
    assert credits("k")["client_credits"] is None  # the other client has neither a subscription nor credits


# ---- W31 ------------------------------------------------------------------------------------------------------------------------
def test_the_plan_run_reads_the_records_and_takes_no_typed_figure(db, api, priced):  # noqa: F811
    hold(db, wc.Work("order:m45r-b", "picture", 1))
    out = post(api, W31)
    assert (out["status"], out["evidence_status"], out["from_records"], out["applied"]) == ("AWAITING_APPROVAL", "NOT_GREEN", True, False), out
    one, two, three = out["steps"]
    assert any(x.startswith("subscription: it works until") for x in one["checks"]) and one["findings"] == [] and one["status"] == "SANDBOX_CALCULATED"
    assert any("no real payment provider is chosen" in x for x in two["findings"])
    assert any("wait to be issued" in x for x in three["findings"])
    listed = next(i for i in api.get(W31, headers=head("f")).json()["items"] if i["execution_id"] == out["execution_id"])
    assert listed["from_records"] and listed["steps"][0]["checks"] == one["checks"]
    for bad in ({"from_records": True, "webhooks": []}, {"from_records": True, "recorded": []},
                {"recorded": [{"step": 1, "what": "x", "state": "GOOD", "text": "y"}]}):
        assert post(api, W31, bad, status=422)["error_code"] == "VALIDATION_FAILED"
    # a client without a subscription: nothing is known, nothing is called good
    other = post(api, W31, who="k")
    assert "the client has no subscription" in json.dumps(other["steps"][0]["findings"]) and A not in json.dumps(other)


def test_a_refusal_at_a_limit_is_counted_and_nothing_else_of_it_stays(db, settings, priced, admin_engine):  # noqa: F811
    def said() -> str:
        return next(c["text"] for c in cr.read_w31(db, settings, A, ONE)["recorded"] if c["what"] == "refused at a limit")

    def limit(n: int | None) -> int | None:
        with admin_engine.begin() as c:
            old = c.execute(text("SELECT max_brands FROM client_entitlements WHERE tenant_id=:t"), {"t": A}).scalar_one()
            c.execute(text("SET LOCAL session_replication_role = replica"))
            c.execute(text("UPDATE client_entitlements SET max_brands=:n WHERE tenant_id=:t"), {"t": A, "n": n})
        return old

    store, brand = ClientStore(db, settings), f"m45r-{uuid.uuid4().hex[:8]}"
    assert said().startswith("nothing was refused")
    before = limit(0)
    try:
        for _ in range(2):
            with pytest.raises(ClientError) as e:
                store.add_brand(BOSS, A, {"brand_id": brand, "name": "One too many"})
            assert (e.value.code, e.value.details) == ("LIMIT_EXCEEDED", {"max_brands": 0})
        with pytest.raises(ClientError):  # any other refusal is not counted
            store.brand(BOSS, A, brand)
        assert said().endswith("was reached: brands 2 times")
        limit_refusals.note(db, settings, A, ONE, BOSS.actor_id, "max_accounts")
        assert said().endswith("was reached: accounts 1 times, brands 2 times")  # each limit of its own
        with db.scoped(B) as conn:  # and each client of its own
            assert limit_refusals.counted(conn, B, datetime.now(timezone.utc) - timedelta(days=1)) == {}
        with admin_engine.connect() as c:
            assert c.execute(text("SELECT count(*) FROM brands WHERE brand_id=:b"), {"b": brand}).scalar_one() == 0
            got = c.execute(text("SELECT event->'envelope'->>'actor_id', event->'envelope'->>'status', event->'detail' FROM audit_log WHERE tenant_id=:t AND"
                                 " event->'envelope'->>'event_type'='plan.limit_refused' AND event->'detail'->>'limit'='max_brands' ORDER BY chain_index DESC LIMIT 1"), {"t": A}).one()
        assert tuple(got) == (BOSS.actor_id, "rejected", {"limit": "max_brands"})
        assert plan(db, settings)["refused at a limit"] == "GOOD"
    finally:
        limit(before)
    # the other two limits stand behind the same guard, around their transaction and not inside it
    for path, name in (("publishing/accounts.py", "max_accounts"), ("workflows/automation/store.py", "max_automations")):
        assert re.search(rf'with limit_refusals\.noted\([^)]*"{name}"\), self\.db\.scoped\(', (Path(cr.__file__).parents[2] / path).read_text(encoding="utf-8")), path


def test_work_after_a_stop_is_urgent(db, settings, api, fresh, priced, admin_engine):  # noqa: F811
    hold(db, wc.Work("order:m45r-c", "picture", 1))
    fresh.act(BOSS, A, {"action": "suspend", "reason": "a test of the stop", "expected_version": fresh.view(BOSS, A)["subscription"]["version"]})
    assert (plan(db, settings)["subscription"], plan(db, settings)["work after a stop"]) == ("PROBLEM", "GOOD")
    record(admin_engine, "UPDATE credit_reservations SET created_at = now() + interval '2 minutes' WHERE tenant_id=:t")
    out = post(api, W31)
    assert (out["status"], out["failure_code"], out["approval_id"]) == ("HELD", "P0_OPEN", None) and "did not work" in out["failure_message"]


def test_a_payment_that_waits_gives_nothing_and_a_document_follows_its_payment(db, settings, fresh, admin_engine):  # noqa: F811
    _book, d = _issued(db, settings, fresh)
    pay = Payments(db, settings, StandInGateway("k" * 40))
    pay.ask(BOSS, A, d["invoice_id"])
    pay.simulate(BOSS, A, d["invoice_id"], "payment.pending")
    got = plan(db, settings)
    assert (got["credits before payment"], got["messages about payments"], got["paid documents"]) == ("GOOD", "GOOD", "GOOD")
    assert got["documents"] == "GOOD" and got["taxes"] == "PROBLEM"  # nobody decided a rate
    with db.scoped(A) as conn:
        wallet.give(conn, A, M, f"addon:{d['invoice_id']}", "m45c-boss", "add_on", "given too early")
    assert plan(db, settings)["credits before payment"] == "URGENT"
    pay.simulate(BOSS, A, d["invoice_id"], "payment.succeeded")
    got = plan(db, settings)
    assert (got["credits before payment"], got["paid documents"], got["subscription"]) == ("GOOD", "GOOD", "GOOD")
    record(admin_engine, "UPDATE payment_intents SET state='cancelled' WHERE tenant_id=:t")
    assert plan(db, settings)["paid documents"] == "URGENT"
    record(admin_engine, "UPDATE client_invoices SET net_paisa = net_paisa + 1 WHERE tenant_id=:t")
    assert plan(db, settings)["documents"] == "URGENT"
    assert invoices.Invoices(db, settings).list(BOSS, B)["items"] == []


# ---- W32 ------------------------------------------------------------------------------------------------------------------------
def test_the_separation_run_asks_for_records_of_others_and_names_nobody(db, settings, api, priced, admin_engine):  # noqa: F811
    out = post(api, W32)
    assert (out["status"], out["from_records"]) == ("AWAITING_APPROVAL", True), out
    two = out["steps"][1]
    assert any("none can be read" in x for x in two["checks"]) and any("signed in" in x for x in two["checks"])
    assert any(x.startswith("what a deletion erases: it is decided") for x in out["steps"][2]["checks"])
    assert B not in json.dumps(out) and T1 not in json.dumps(out)
    for bad in ({"from_records": True, "probes": []}, {}):  # typed facts beside it; and without it the configuration is needed
        assert post(api, W32, bad, status=422)["error_code"] == "VALIDATION_FAILED"
    # somebody whose access was taken away is still signed in
    actor = f"m45r-{uuid.uuid4().hex[:8]}"
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("INSERT INTO client_team_members (tenant_id, actor_id, display_name, roles, status, created_by, updated_by) VALUES (:t, :a,"
                       " 'Somebody', ARRAY['brand_editor'], 'disabled', 'x', 'x')"), {"t": A, "a": actor})
        c.execute(text("INSERT INTO auth_sessions (session_id, token_sha256, tenant_id, actor_id, roles, human, auth_method, created_at, last_seen_at,"
                       " idle_timeout_s, absolute_expires_at) VALUES (:s, :h, :t, :a, ARRAY['brand_editor'], true, 'dev_token', now(), now(), 600,"
                       " now() + interval '1 hour')"), {"s": uuid.uuid4().hex[:24], "h": uuid.uuid4().hex * 2, "t": A, "a": actor})
    try:
        bad = post(api, W32)
        assert (bad["status"], bad["failure_code"]) == ("HELD", "P0_OPEN") and actor not in json.dumps(bad)
    finally:
        for table in ("auth_sessions", "client_team_members"):
            record(admin_engine, f"DELETE FROM {table} WHERE tenant_id=:t AND actor_id=:a", a=actor)
    assert states(cr.read_w32(db, settings, A, ONE))["people without access any more"] == "GOOD"


# ---- W29 ------------------------------------------------------------------------------------------------------------------------
WHOLE = f"m45r-{uuid.uuid4().hex}"  # the same publisher with the whole brand: the use of a brand is not asked by somebody of one property


def usage(client: TestClient, since: datetime) -> dict:
    r = client.post("/sandbox/v1/usage/runs", headers={"Authorization": f"Bearer {WHOLE}", "Idempotency-Key": f"idem-{uuid.uuid4()}"},
                    json={"period_start": format_utc(since), "period_end": format_utc(datetime.now(timezone.utc) + timedelta(minutes=1))})
    assert r.status_code == 202, r.text
    assert not wire_errors(r.json())
    return r.json()


def test_the_lines_of_real_orders_are_metered_without_a_price_of_a_supplier(db, settings, admin_engine, limits, staging_auth):  # noqa: F811
    limits()
    since = datetime.now(timezone.utc).replace(microsecond=0)
    client = TestClient(create_app(settings=settings, db=db, authn=DevTokenAuthenticator(
        {**TOKEN_TABLE, WHOLE: {**TOKEN_TABLE[TOKENS["publisher"]], "property_id": None}})))
    fake = CachedReal()  # its input comes partly from the cache: one line more, and still one run without a doubt
    gw, _ = gateway(db, settings, fake)
    p, good, lost = gwt.P(), oreq(), oreq()
    assert gw.execute(p, p.scope, good).reason == "SUCCEEDED"
    fake.script = [ProviderError(ErrorKind.READ_TIMEOUT, "lost")]
    gw.execute(p, p.scope, lost)
    out = usage(client, since)
    assert (out["status"], out["problems"]) == ("AWAITING_APPROVAL", []), out
    assert out["unique_lines"] >= 4 and out["incomplete_lines"] == 1 and out["unknown_lines"] == out["unique_lines"]
    assert out["total_inr"] is None and out["client_credits_used_microcredits"] is None
    billing = Principal(actor_id="billing-human-1", roles=frozenset({"billing_approver"}), scope=Scope(tenant_id=T1, brand_id=None, property_id=None), human=True)
    assert gw.reconcile(billing, lost.idempotency_key, actual_cost_microcredits=33, evidence_ref="invoice line of this test").decision.value == "ALLOW"
    after = usage(client, since)
    assert (after["status"], after["incomplete_lines"], after["unique_lines"]) == ("AWAITING_APPROVAL", 0, out["unique_lines"])  # it takes the place of the old line
    with admin_engine.connect() as c:
        result = c.execute(text("SELECT result::text FROM brain_executions WHERE execution_id=CAST(:e AS uuid) AND brand_id=:b"),
                           {"e": after["execution_id"], "b": B1}).scalar_one()
    assert "PROVIDER_GATEWAY" in result and "cost_microcredits" not in result  # what the supplier took is only on the pages of the platform


def test_the_run_says_what_the_client_pays_with(db, api, priced):  # noqa: F811
    since = datetime.now(timezone.utc) - timedelta(minutes=5)
    hold(db, wc.Work("order:m45r-d", "picture", 3))
    end(db, "order:m45r-d", 2)
    body = {"period_start": format_utc(since), "period_end": format_utc(datetime.now(timezone.utc) + timedelta(minutes=5))}
    assert post(api, "/sandbox/v1/usage/runs", body)["client_credits_used_microcredits"] == 4 * M
    assert post(api, "/sandbox/v1/usage/runs", body, who="k")["client_credits_used_microcredits"] is None
    with db.scoped(A) as conn:
        assert wallet.used_by(conn, A, ONE, body["period_start"], body["period_end"]) == [{"work": wallet.PIECES["picture"], "count": 2, "microcredits": 4 * M}]


@pytest.mark.parametrize("what", sorted(cr.READ))
def test_a_run_of_the_records_changes_nothing(db, settings, priced, admin_engine, what):  # noqa: F811
    def seen() -> list:
        with admin_engine.connect() as c:
            return [c.execute(text(f"SELECT count(*) FROM {t} WHERE tenant_id=:t"), {"t": A}).scalar_one() for t in (
                "credit_ledger_entries", "credit_reservations", "client_invoices", "client_subscription_events", "privacy_requests", "payment_events")]

    before = seen()
    assert cr.READ[what](db, settings, A, ONE)["recorded"] and seen() == before
