"""Two people open real AI content on a server (PROPOSED ADR-0078, migration 0125; throwaway database): what each of them can do, everything that
refuses, what ends it, the ceilings, and the worker's own reading of the accounts. Invented people; no key, no provider, no order."""

from __future__ import annotations

import json
import secrets
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from brain_nexus.connectors import client_spend as cs
from brain_nexus.core import generation_activation as GA
from brain_nexus.core.clients import operator_tenant
from brain_nexus.media import account_reading as AR
from brain_nexus.media import provider_accounts as pa
from brain_nexus.tests.conftest import T1
from brain_nexus.tests.m44_support import cleared_build, drop_m44_rows
from brain_nexus.tests.m45_paid import PAGE, server_people
from brain_nexus.tests.test_m44_activate_benchmark import desk  # noqa: F401 - fixture

T = "generation_activations"


@pytest.fixture
def page(tmp_path, db, settings, admin_engine, monkeypatch):
    """A staging server with a confirmed price list of one invented model, and the page of the two people."""
    f = tmp_path / "prices.json"
    f.write_text(json.dumps({"schema_version": 1, "providers": {}, "routes": [], "rates": [
        {"provider_id": "openai", "model_id": "invented", "version": "1", "unit": "1k_tokens", "input_microcredits_per_unit": 1500,
         "output_microcredits_per_unit": 9000, "source": "OWNER_VERIFIED"},
        {"provider_id": "openai", "model_id": "unchecked", "version": "1", "unit": "1k_tokens", "input_microcredits_per_unit": 1,
         "output_microcredits_per_unit": 1, "source": "AI_DOCS_READ"}]}), encoding="utf-8")
    monkeypatch.setenv("BN_PROVIDER_CONFIG", str(f))
    monkeypatch.setenv("BN_CLIENT_SPENDING_ENABLED", "1")
    monkeypatch.setenv("BN_GENERATION_WORKER_ENABLED", "1")
    drop_m44_rows(admin_engine)
    x = server_people(monkeypatch, db, settings)
    monkeypatch.setenv("BN_ENV", "staging")
    monkeypatch.setattr("brain_nexus.agents.central_brain.production_b9c_handover.generation_ready", lambda: True)
    x.prices = f

    def shut() -> str | None:
        with db.scoped(T1) as conn:  # as a client's own work asks
            return cs.closed(None, settings, conn, GA.price_list())

    x.shut = shut
    yield x
    drop_m44_rows(admin_engine)


def change(admin_engine, sql: str, **kw) -> None:
    with admin_engine.begin() as c:  # what a test cannot wait for; no code of the application can do this
        c.execute(text("SET LOCAL session_replication_role = replica"))
        assert c.execute(text(sql), kw).rowcount


# ---- the two people --------------------------------------------------------------------------------------------------------------
def test_nothing_opens_without_both_and_every_wrong_half_is_refused(page):
    no = lambda r, code: r["error_code"] == code  # noqa: E731
    v = page.see()
    assert v["server"] and not v["open"] and v["may_approve"] and not v["may_confirm"] and not v["may_end"]
    assert page.missing() == {"ACTIVATION_MISSING"} and page.shut() == "ACTIVATION_MISSING"
    assert [(r["model"], r["usd_in"], r["usd_out"], r["page"]) for r in v["prices"]] == [("invented", "0.0015", "0.009", GA.PAGES["openai"])]
    assert all(m["who"] for m in v["missing"])
    # the Super Admin's half
    assert no(page.approve("reviewer", 403), "PLATFORM_ADMIN_REQUIRED") and no(page.confirm(status=404), "NOT_FOUND")
    assert no(page.approve(status=422, accept=False), "CONFIRMATION_REQUIRED") and no(page.approve(status=422, full_name="Olga"), "FULL_NAME_REQUIRED")
    assert no(page.approve(status=422, openai=61_000_000), "ACTIVATION_LIMIT_INVALID")  # one provider above all together
    page.approve(status=422, openai=500_000_001, total=600_000_000)
    page.approve(status=422, total=1_500_000_001)
    page.approve(status=422, days=3661)
    assert no(page.approve(status=409, config_sha256="a" * 64), "ACTIVATION_PRICES_CHANGED")
    assert page.missing() == {"ACTIVATION_MISSING"}
    v = page.approve()
    assert not v["open"] and v["in_force"] is None and v["waiting"]["approved_by"] == "Olga Owner"
    assert page.missing() == {"ACTIVATION_NOT_CONFIRMED"} and page.shut() == "ACTIVATION_NOT_CONFIRMED"
    # the reviewer's half
    assert no(page.confirm("owner", 403), "ACTIVATION_REVIEWER_REQUIRED") and no(page.confirm("admin", 403), "ACTIVATION_REVIEWER_REQUIRED")
    assert no(page.confirm("robot", 403), "PLATFORM_ONLY")
    assert no(page.confirm(status=422, checks=["prices", "stop"]), "ACTIVATION_CHECKS_REQUIRED") and no(page.confirm(status=422, accept=False), "CONFIRMATION_REQUIRED")
    assert no(page.confirm(status=409, full_name="olga   OWNER"), "ACTIVATION_SAME_PERSON")
    assert page.shut() == "ACTIVATION_NOT_CONFIRMED"
    v = page.confirm()
    assert v["you"] == "reviewer" and v["open"] and v["in_force"]["confirmed_by"] == "Rita Reviewer" and not v["may_approve"] and page.shut() is None
    assert no(page.confirm(status=409, approval_seq=v["in_force"]["seq"]), "ACTIVATION_NOT_OPEN")
    # either of them ends it, and what was ended is not confirmed again
    assert no(page.end("reviewer", reason="token sk-" + "a1B2" * 12, status=422), "SECRET_REFUSED")
    v = page.end("reviewer", reason="the prices look wrong")
    assert not v["open"] and v["ended"]["reason"] == "the prices look wrong" and page.missing() == {"ACTIVATION_ENDED"} and page.shut() == "ACTIVATION_ENDED"
    page.approve()
    seq = page.see()["waiting"]["seq"]
    page.end("admin")
    assert no(page.confirm(status=409, approval_seq=seq), "ACTIVATION_NOT_OPEN")
    page.open()
    assert page.shut() is None


def test_nobody_of_a_client_sees_it_and_the_reviewer_sees_nothing_of_a_client(page, db, settings, monkeypatch):
    from brain_nexus.scenarios import inprocess

    roles = {"boss": "billing_approver", "own_reviewer": "financial_reviewer", "own_admin": "tenant_admin", "maker": "publisher"}
    tok = {k: secrets.token_urlsafe(32) for k in roles}
    with monkeypatch.context() as m:
        m.setenv("BN_ENV", "test")
        http = inprocess.build_client(settings, db, {tok[k]: {"actor_id": k, "roles": [r], "tenant_id": T1, "brand_id": None, "property_id": None,
                                                              "human": True} for k, r in roles.items()})
    for k in roles:
        for method, path, body in (("GET", "", None), ("POST", "/end", {"reason": "not mine"})):
            r = http.request(method, PAGE + path, headers={"Authorization": f"Bearer {tok[k]}"}, **({"json": body} if body else {}))
            assert r.status_code == 403 and r.json()["error_code"] == "PLATFORM_ONLY", (k, r.text)
    for path in ("/sandbox/v1/client-spending", "/sandbox/v1/platform/clients", f"/sandbox/v1/clients/{T1}"):
        r = page.http.get(path, params={"tenant_id": T1}, headers=page.head("reviewer"))
        assert r.status_code in (403, 404) and "error_code" in r.json(), (path, r.text[:300])
    assert set(page.see("reviewer")) == set(page.see())  # the same page: two people, prices, sums of the installation


def test_one_account_under_two_roles_and_an_ai_session_open_nothing(page, db, settings, admin_engine, monkeypatch):
    page.approve()
    seq = page.see()["waiting"]["seq"]
    change(admin_engine, f"UPDATE {T} SET actor_id = 'Reviewer@bn.test' WHERE seq=:s", s=seq)  # the reviewer's own account approved
    v = page.see("reviewer")
    assert not v["may_confirm"] and "yourself" in v["why_not"] and page.confirm(status=409)["error_code"] == "ACTIVATION_SAME_PERSON"
    change(admin_engine, f"UPDATE {T} SET actor_id = 'owner@bn.test' WHERE seq=:s", s=seq)
    monkeypatch.setenv("CLAUDECODE", "1")
    assert page.confirm(status=409)["error_code"] == "AGENT_OR_CI_SESSION" == page.approve(status=409)["error_code"]
    page.end()  # stopping is always possible
    monkeypatch.delenv("CLAUDECODE")
    monkeypatch.setenv("BN_ENV", "dev")
    assert not page.see()["server"] and page.approve(status=409)["error_code"] == "ACTIVATION_NOT_A_SERVER"


# ---- what ends it by itself --------------------------------------------------------------------------------------------------------
def test_date_prices_safeguards_and_another_server_each_close_it(page, admin_engine, monkeypatch):
    page.open()
    good = page.prices.read_bytes()
    page.prices.write_bytes(good + b" ")
    assert page.shut() == "ACTIVATION_PRICES_CHANGED" and page.missing() == {"ACTIVATION_PRICES_CHANGED"}
    page.prices.write_bytes(good)
    assert page.shut() is None  # the same list again: what the two people looked at
    with monkeypatch.context() as m:
        m.setattr(GA, "SAFEGUARDS", GA.SAFEGUARDS + 1)  # a release that changed the rules about money
        assert page.shut() == "ACTIVATION_SAFEGUARDS_CHANGED"
    assert page.shut() is None  # any other release: nobody is asked again
    with monkeypatch.context() as m:
        m.setenv("BN_ENV", "production")
        assert page.shut() == "ACTIVATION_MISSING"
        m.setenv("BN_ENV", "a-typo")
        assert page.shut() == "ACTIVATION_MISSING"
    change(admin_engine, f"UPDATE {T} SET created_at = now() - interval '60 days', expires_at = now() - interval '1 minute'")
    assert page.shut() == "ACTIVATION_EXPIRED" and page.see()["in_force"] is None


def test_an_approval_that_waits_does_not_interrupt_the_one_in_force(page):
    page.open(total=50_000_000)
    v = page.approve(total=70_000_000)
    assert v["open"] and v["in_force"]["total_microcredits"] == 50_000_000 and v["waiting"]["total_microcredits"] == 70_000_000
    old = v["waiting"]["seq"]
    page.approve(total=80_000_000)
    assert page.confirm(status=409, approval_seq=old)["error_code"] == "ACTIVATION_NOT_OPEN"  # only the newest one
    assert page.confirm()["in_force"]["total_microcredits"] == 80_000_000 and page.shut() is None


def test_production_also_needs_one_release_that_passed_both_checks(page, admin_engine, monkeypatch):
    monkeypatch.setenv("BN_ENV", "production")
    page.open()
    assert page.shut() == "ACTIVATION_RELEASE_NOT_PASSED" and page.missing() == {"ACTIVATION_RELEASE_NOT_PASSED"}
    with cleared_build(admin_engine, T1, "b", [("p", "youtube")]):
        assert page.shut() is None
        change(admin_engine, "UPDATE release_decisions SET decision = 'HOLD' WHERE gate = 'T47'")
        assert page.shut() == "ACTIVATION_RELEASE_NOT_PASSED"
    assert page.shut() == "ACTIVATION_RELEASE_NOT_PASSED"


# ---- the ceilings ---------------------------------------------------------------------------------------------------------------------
def _wall(admin_engine, server: str, provider: str | None, amount: int) -> list[str]:
    with admin_engine.connect() as c, c.begin() as tx:
        c.execute(text("SELECT set_config('app.generation_server', :s, true), set_config('app.development_total', 'on', true)"), {"s": server})
        out = c.execute(text("SELECT client_spend_wall(:p, :a, true)"), {"p": provider, "a": amount}).scalar_one()
        tx.rollback()
    return out


def test_the_ceilings_of_the_two_people_hold_on_a_server_and_the_old_ones_on_a_computer(page, db, settings, admin_engine, monkeypatch):
    here = f"staging|{GA.SAFEGUARDS}|{GA.price_list()}|{operator_tenant()}"
    assert _wall(admin_engine, here, None, 1) == ["ACTIVATION_MISSING"]  # a server nobody opened orders nothing at all
    page.open()
    ask = lambda p, a, s=here: _wall(admin_engine, s, p, a)  # noqa: E731
    assert ask("openai", 30_000_000) == [] and ask("openai", 30_000_001) == ["OWNER_PROVIDER_LIMIT"]
    assert ask("elevenlabs", 20_000_001) == ["OWNER_PROVIDER_LIMIT"] == ask("heygen", 25_000_001)
    assert ask(None, 60_000_000) == [] and ask(None, 60_000_001) == ["OWNER_TOTAL_LIMIT"]
    assert ask(None, 1, here.replace(operator_tenant(), T1)) == ["ACTIVATION_MISSING"]  # an approval counts from the platform only
    # a development computer, also with this record in its database: USD 10 and USD 40 as before
    assert ask("openai", 10_000_000, "") == [] and ask("openai", 10_000_001, "") == ["OWNER_PROVIDER_LIMIT"]
    assert ask(None, 40_000_000, "") == [] and ask(None, 40_000_001, "") == ["OWNER_TOTAL_LIMIT"]
    with db.scoped(T1) as conn:
        assert cs.ceilings(conn, settings, GA.price_list()) == {"openai": 30_000_000, "elevenlabs": 20_000_000, "heygen": 25_000_000, "total": 60_000_000}
    monkeypatch.setenv("BN_ENV", "test")
    with db.scoped(T1) as conn:
        assert cs.ceilings(conn, settings, None) == {"openai": 10_000_000, "elevenlabs": 10_000_000, "heygen": 10_000_000, "total": 40_000_000}


@pytest.mark.parametrize("server,most,ok", [("", 10_000_000, True), ("", 10_000_001, False), ("here", 30_000_000, True), ("here", 30_000_001, False),
                                            ("closed", 1_000, False)])
def test_the_database_holds_a_budget_to_the_same_ceilings(page, admin_engine, server, most, ok):
    if server == "here":
        page.open()
    claim = f"staging|{GA.SAFEGUARDS}|{GA.price_list()}|{operator_tenant()}" if server else ""
    with admin_engine.connect() as c, c.begin() as tx:
        c.execute(text("SELECT set_config('app.generation_server', :s, true)"), {"s": claim})
        sql = text("INSERT INTO client_spend_approvals (tenant_id, provider_id, kind, period, max_microcredits, per_run_max_microcredits, config_sha256,"
                   " actor_id, human_name, human_role, human, attestation, reason, expires_at) VALUES (:t, 'openai', 'APPROVE', 'month', :m, 1000, :c,"
                   " 'a', 'Test Person', 'billing_approver', true, 'SIGNED_IN', 'test', now() + interval '30 days')")
        if ok:
            c.execute(sql, {"t": T1, "m": most, "c": "a" * 64})
        else:
            with pytest.raises(Exception, match="client_spend_approvals_ceiling"):
                c.execute(sql, {"t": T1, "m": most, "c": "a" * 64})
        tx.rollback()


# ---- what no code can record -------------------------------------------------------------------------------------------------------------
def test_the_database_itself_refuses_a_wrong_or_changed_record(page, db, admin_engine):
    page.approve()
    with admin_engine.connect() as c:
        a = dict(c.execute(text(f"SELECT * FROM {T}")).mappings().one())
    same = {k: a[k] for k in ("tenant_id", "environment", "openai_microcredits", "elevenlabs_microcredits", "heygen_microcredits", "total_microcredits",
                              "config_sha256", "safeguards", "expires_at", "statement")}
    ok = {**same, "kind": "REVIEW_CONFIRM", "approval_seq": a["seq"], "checks": '[{"id": "prices"}]', "actor_id": "r", "human_name": "Rita Reviewer",
          "human_role": "financial_reviewer"}
    approve = {**same, "kind": "OWNER_APPROVE", "actor_id": "o", "human_name": "Olga Owner", "human_role": "platform_admin"}
    for row, bad, why in (
            (ok, {"actor_id": "OWNER@bn.test"}, "ACTIVATION_SAME_PERSON"), (ok, {"human_name": " olga  owner"}, "ACTIVATION_SAME_PERSON"),
            (ok, {"total_microcredits": 61_000_000}, "ACTIVATION_OTHER_VALUES"), (ok, {"expires_at": a["expires_at"] + timedelta(days=1)}, "ACTIVATION_OTHER_VALUES"),
            (ok, {"safeguards": 99}, "ACTIVATION_OTHER_VALUES"), (ok, {"environment": "production"}, "ACTIVATION_OTHER_VALUES"),
            (ok, {"approval_seq": a["seq"] + 1000}, "ACTIVATION_NOT_OPEN|foreign key"), (ok, {"checks": "[]"}, "_checked"), (ok, {"human_role": "platform_admin"}, "_who"),
            (approve, {"human_role": "financial_reviewer"}, "_who"), (approve, {"openai_microcredits": 500_000_001, "total_microcredits": 600_000_000}, "_values"),
            (approve, {"total_microcredits": 1_500_000_001}, "_values"), (approve, {"total_microcredits": 1_000_000}, "_values"),
            (approve, {"expires_at": datetime.now(timezone.utc) - timedelta(days=1)}, "_values"), (ok, {"expires_at": None}, "ACTIVATION_OTHER_VALUES"), (approve, {"config_sha256": None}, "_values")):
        r = {**row, **bad}
        with admin_engine.connect() as c, c.begin(), pytest.raises(Exception, match=why):
            c.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": operator_tenant()})
            c.execute(text(f"INSERT INTO {T} ({', '.join(r)}) VALUES ({', '.join('CAST(:checks AS jsonb)' if k == 'checks' else ':' + k for k in r)})"), r)
    for sql in (f"UPDATE {T} SET total_microcredits = 1", f"DELETE FROM {T}", f"TRUNCATE {T}"):
        with admin_engine.connect() as c, c.begin(), pytest.raises(Exception, match="append|forbid|not allowed|immutable"):
            c.execute(text(sql))
        with pytest.raises(Exception, match="permission denied"), db.scoped(operator_tenant()) as c:
            c.execute(text(sql))
    for f in ("generation_activation_now()", "client_spend_wall('openai', 1, true)"):
        with pytest.raises(Exception, match="permission denied"), db.scoped(operator_tenant()) as c:
            c.execute(text(f"SELECT * FROM {f}"))
    with db.scoped(T1) as c:  # a client reads whether it is open, never who opened it
        assert c.execute(text(f"SELECT count(*) FROM {T}")).scalar_one() == 0


def test_every_step_is_in_the_audit_trail(page, db):
    page.open()
    page.end()
    with db.scoped(operator_tenant()) as c:
        kinds = [r[0] for r in c.execute(text("SELECT event->'envelope'->>'event_type' FROM audit_log WHERE tenant_id=:t ORDER BY chain_index DESC"
                                              " LIMIT 3"), {"t": operator_tenant()})]
    assert kinds == [f"generation_activation.{x}" for x in ("ended", "confirmed", "approved")]


# ---- the reviewer's sign-in ----------------------------------------------------------------------------------------------------------------
def test_an_invited_reviewer_of_the_platform_can_work_and_the_rule_for_clients_stays(page, db, admin_engine):
    from brain_nexus.core.authz import Principal
    from brain_nexus.core.clients import ClientError
    from brain_nexus.core.contracts import Scope
    from brain_nexus.core.team import overlay

    for tenant, opens in ((operator_tenant(), True), (T1, False)):
        actor = f"rita-{uuid.uuid4().hex[:6]}"
        with admin_engine.begin() as c:
            c.execute(text("INSERT INTO tenants (tenant_id, name) VALUES (:t, 'x') ON CONFLICT DO NOTHING"), {"t": tenant})
            c.execute(text("INSERT INTO client_team_members (tenant_id, actor_id, display_name, roles, status, access_mode, created_by, updated_by) VALUES"
                           " (:t, :a, 'Rita', ARRAY['financial_reviewer'], 'active', 'selected', 'test', 'test')"), {"t": tenant, "a": actor})
        p = Principal(actor_id=actor, roles=frozenset({"financial_reviewer", "tenant_admin"}), human=True,
                      scope=Scope(tenant_id=tenant, brand_id=None, property_id=None))
        if opens:
            assert overlay(db, p).roles == {"financial_reviewer"}  # the list still only takes away
        else:
            with pytest.raises(ClientError) as e:
                overlay(db, p)
            assert e.value.code == "ACCESS_NONE"
    # as the form on the page does it: only the Super Admin invites into the platform's own organization
    body = {"actor_id": f"reviewer-{uuid.uuid4().hex[:6]}", "display_name": "Rita Reviewer", "roles": ["financial_reviewer"], "brand_id": None,
            "email": "rita@bn.test"}
    for k, status in (("reviewer", 403), ("owner", 201)):
        r = page.http.post(f"/sandbox/v1/clients/{page.see()['organization']}/invitations", json=body, headers=page.head(k))
        assert r.status_code == status, r.text
    assert r.json()["token"] and r.json()["roles"] == ["financial_reviewer"]


# ---- the accounts are read by the worker ----------------------------------------------------------------------------------------------------
class _Speech:
    configured = True

    def __init__(self, asked: list[str]):
        self.asked = asked

    def _get(self, what, answer):
        self.asked.append(what)
        return answer

    def subscription(self):
        from brain_nexus.connectors.adapters.elevenlabs_adapter import Plan

        return self._get("plan", Plan("creator", "active", 1_000, 100_000, None))

    def account_voices(self):
        return self._get("voices", (["v_account", "v_mine"], True))

    def list_models(self):
        from brain_nexus.connectors.adapters.elevenlabs_adapter import models_of
        from brain_nexus.tests.test_m44_accounts import MODELS

        return self._get("models", models_of(MODELS))

    def get_voice(self, vid):
        from types import SimpleNamespace

        return self._get(vid, SimpleNamespace(voice_id=vid, name=vid, category="professional", shared=False, notice_days=None, ends_at_unix=None,
                                              tiers=(), preview_url=None, rate=None))


class _Video:
    configured = True

    def __init__(self, asked: list[str]):
        self.asked = asked

    def read_avatar_looks(self, **_kw):
        self.asked.append("looks")
        return [], 0, None

    def wallet(self):
        from types import SimpleNamespace

        self.asked.append("wallet")
        return SimpleNamespace(billing_type="wallet", plan=None, remaining_balance=25.0, currency="usd")

    def price_estimate(self, *_a):
        raise AssertionError("the worker asks no price: that is a POST")


def test_the_worker_reads_the_accounts_only_while_it_is_open(page, desk, db, settings, admin_engine, monkeypatch):  # noqa: F811
    monkeypatch.setenv("BN_PROVIDER_CONFIG", str(page.prices))  # ``desk`` points to files of its own
    import os

    env, f = os.environ, pa.path_of(os.environ)
    f.unlink()
    monkeypatch.setenv("ELEVENLABS_VOICE_ID_EN", "v_mine")
    asked: list[str] = []
    make = lambda _cfg, _env: (_Speech(asked), _Video(asked))  # noqa: E731
    assert not AR.due(db, settings, env)  # nobody opened it
    page.open()
    assert AR.due(db, settings, env)
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    assert not AR.due(db, settings, env)  # never in an AI or CI session
    monkeypatch.delenv("GITHUB_ACTIONS")
    done = AR.read_for_server(db, settings, env, make)
    assert not done.facts.not_read and set(asked) == {"plan", "voices", "models", "v_mine", "v_account", "looks", "wallet"}
    facts = pa.load(f)
    assert facts.elevenlabs.voices["en"].voice_id == "v_mine" and pa.problems(facts, ["elevenlabs", "heygen"], voice_ids=["v_mine", "v_account"]) == []
    with admin_engine.connect() as c:  # in the studio, by the worker and not in the name of a person
        assert c.execute(text("SELECT count(*) FROM provider_people WHERE provider_id='elevenlabs' AND person_id IN ('v_mine', 'v_account')")).scalar_one() == 2
        assert c.execute(text("SELECT DISTINCT started_by FROM provider_people_syncs ORDER BY 1")).scalars().all()[-1] == AR.ACTOR
    now = datetime.now(timezone.utc)
    assert not AR.due(db, settings, env) and AR.due(db, settings, env, now + timedelta(hours=25)) and not AR.due(db, settings, env, now + timedelta(hours=23))
    with monkeypatch.context() as m:
        m.setattr(AR, "chosen_voices", lambda _db: ["v_new"])
        assert AR.due(db, settings, env)  # a voice that was put into a collection since
    page.end()
    assert not AR.due(db, settings, env, now + timedelta(hours=25))
    change(admin_engine, "DELETE FROM provider_people WHERE person_id IN ('v_mine', 'v_account')")


def test_the_loop_runs_on_a_server_only_and_survives_a_provider_that_does_not_answer(page, desk, db, settings, monkeypatch):  # noqa: F811
    import os

    monkeypatch.setenv("BN_PROVIDER_CONFIG", str(page.prices))
    pa.path_of(os.environ).unlink()
    page.open()
    tried, stop = [], threading.Event()

    def broken(_cfg, _env):
        tried.append(1)
        raise OSError("no way out")

    t = AR.start_loop(db, settings, os.environ, stop, broken, look_s=0.05)
    for _ in range(100):
        if tried:
            break
        time.sleep(0.05)
    time.sleep(0.3)
    assert t is not None and t.is_alive() and len(tried) == 1  # not again within the hour
    stop.set()
    t.join(5)
    monkeypatch.setenv("BN_ENV", "dev")
    assert AR.start_loop(db, settings, os.environ, stop, broken) is None  # there a person reads
