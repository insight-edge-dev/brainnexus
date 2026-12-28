"""Mission 41 lane H: owner toggles (RC4 QA501-Q03-03, task T15), acceptance tests (sandbox, pre-T00).

Throwaway database only (``./dev.sh test backend``); fake transports (the mock provider adapter with a scripted fault,
a counting sandbox delivery); synthetic clients, brands and reviewer principals created by this module. Nothing calls
a real provider or platform.

Proves: the four states (requested / approved / staged / live) stay distinct where they differ; OFF is a human,
audited, idempotent action that cancels the scope's queued automation runs, pauses its schedules, cancels its
publication jobs that have not started and releases its unused spend reservations, with the evidence recorded; work
in flight is refused at its next gate (provider gateway attempt, delivery gateway, run start) with no further
provider or publish call; OFF deletes nothing; ON resumes nothing and makes nothing live; unauthorized actors are
refused and nothing is recorded for them; another client is never affected and cannot read or write the toggles.
"""

from __future__ import annotations

import hashlib
import json
import secrets
import uuid
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.connectors.mock_adapter import MockAdapter
from brain_nexus.connectors.provider_gateway import ProviderGateway
from brain_nexus.connectors.provider_types import (ContentPart, ErrorKind, Message, Operation, ProviderError,
                                                    ProviderRequest)
from brain_nexus.core import owner_toggles as OT
from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import ClientError
from brain_nexus.core.contracts import Decision, PublishRequest, Route, Scope
from brain_nexus.core.owner_toggle_service import OwnerToggles
from brain_nexus.media.cloudinary_ops import DbGovernor
from brain_nexus.publishing.gate import PublishGate
from brain_nexus.scenarios import inprocess
from brain_nexus.tests.wire_rules import wire_errors
from brain_nexus.workflows.automation.store import AutomationStore

OP = "platform-operator"
SFX = secrets.token_hex(3)
CA, CB = f"m41lh-a-{SFX}", f"m41lh-b-{SFX}"
G = f"m41lh-g-{SFX}"  # gate-level client (gateway, publish gate, Cloudinary governor), created directly
GB, GP = f"{G}-one", f"{G}-prop"
T = "/sandbox/v1/owner-toggles"
AU = "/sandbox/v1/automations"
TOK: dict[str, str] = {}
TABLE: dict[str, dict] = {}


def _add(key: str, spec: dict) -> None:
    t = secrets.token_urlsafe(32)
    TOK[key], TABLE[t] = t, spec


_add("padmin", {"actor_id": f"m41lh-{SFX}-padmin", "roles": ["platform_admin"], "tenant_id": OP, "human": True})
_add("pbot", {"actor_id": f"m41lh-{SFX}-pbot", "roles": ["platform_admin"], "tenant_id": OP})  # machine principal
for _c in (CA, CB):
    _add(f"{_c}:admin", {"actor_id": f"{_c}-admin", "roles": ["tenant_admin"], "tenant_id": _c, "human": True})
    _add(f"{_c}:viewer", {"actor_id": f"{_c}-viewer", "roles": ["client_viewer"], "tenant_id": _c, "human": True})
    for _b in ("one", "two"):
        _add(f"{_c}-{_b}:author", {"actor_id": f"{_c}-{_b}-author", "roles": ["brand_editor", "publisher"],
                                   "tenant_id": _c, "brand_id": f"{_c}-{_b}", "human": True})
        _add(f"{_c}-{_b}:approver", {"actor_id": f"{_c}-{_b}-approver", "roles": ["sandbox_approver"],
                                     "tenant_id": _c, "brand_id": f"{_c}-{_b}", "human": True})


def H(key: str, *, idem: str | None = None) -> dict[str, str]:
    h = {"Authorization": f"Bearer {TOK[key]}"}
    if idem is not None:
        h["Idempotency-Key"] = idem
    return h


def P(key: str) -> Principal:
    s = TABLE[TOK[key]]
    return Principal(actor_id=s["actor_id"], roles=frozenset(s["roles"]),
                     scope=Scope(tenant_id=s["tenant_id"], brand_id=s.get("brand_id"), property_id=None),
                     human=bool(s.get("human")))


def _ok(r, code: int = 200):
    assert r.status_code == code, f"{r.status_code} {r.text[:800]}"
    body = r.json()
    assert wire_errors(body) == [], wire_errors(body)[:3]
    return body


def _err(r, status: int, code: str):
    assert (r.status_code, r.json().get("error_code")) == (status, code), r.text[:800]


def _idem() -> str:
    return f"m41lh-{uuid.uuid4()}"


def _toggle(c, key: str, *, kind: str, scope_key: str = "*", requested: str, brand: str | None = None,
            tenant: str | None = None, reason: str = "Lane H owner toggle test", idem: str | None = None):
    body = {"scope_kind": kind, "scope_key": scope_key, "requested": requested, "reason": reason}
    if brand is not None:
        body["brand_id"] = brand
    if tenant is not None:
        body["tenant_id"] = tenant
    return c.post(T, headers=H(key, idem=idem or _idem()), json=body)


def _scope(status: dict, kind: str, key: str, brand: str | None = None) -> dict:
    hits = [s for s in status["scopes"] if (s["scope"]["kind"], s["scope"]["scope_key"], s["scope"]["brand_id"])
            == (kind, key, brand)]
    assert len(hits) == 1, (kind, key, brand, [s["scope"] for s in status["scopes"]])
    return hits[0]


def _q(admin_engine, sql: str, **kw):
    with admin_engine.connect() as a:
        return a.execute(text(sql), kw).all()


def _counts(admin_engine, tid: str) -> dict[str, int]:
    with admin_engine.connect() as a:
        return {t: a.execute(text(f"SELECT count(*) FROM {t} WHERE tenant_id=:t"), {"t": tid}).scalar_one()
                for t in ("automation_runs", "automation_schedules", "publication_jobs", "publication_job_events",
                          "spend_ledger", "owner_toggle_events", "audit_log")}


def drop_toggle_rows(engine, tenants: list[str]) -> None:
    """Test hygiene for the shared throwaway database: the 0045 downgrade refuses while toggle events exist (nothing
    is deleted by design), so this module removes its own clients' events when it ends (superuser, the append-only
    triggers bypassed for this one transaction)."""
    with engine.begin() as a:
        a.execute(text("SET LOCAL session_replication_role = replica"))
        a.execute(text("DELETE FROM owner_toggle_events WHERE tenant_id = ANY(:t)"), {"t": tenants})


# ---- fixtures ----------------------------------------------------------------------------------------------------
@pytest.fixture(scope="module")
def c(db, settings, tmp_path_factory, admin_engine):
    mp = pytest.MonkeyPatch()
    mp.setenv("BN_PRODUCTION_RUNS_DIR", str(tmp_path_factory.mktemp("m41lh-runs")))
    mp.setenv("BN_MEDIA_STORE_DIR", str(tmp_path_factory.mktemp("m41lh-media")))
    mp.setenv("BN_PROVIDER_CONFIG", str(tmp_path_factory.mktemp("m41lh-cfg") / "absent.json"))
    mp.setenv("BN_AUTOMATION_TEMPORAL_SYNC", "0")  # schedules stay DB-only (no Temporal call from this module)
    try:
        with inprocess.build_client(settings, db, TABLE) as client:
            yield client
    finally:
        mp.undo()
        drop_toggle_rows(admin_engine, [CA, CB])


def _store(c) -> AutomationStore:
    svc = c.app.state.sandbox
    return AutomationStore(svc.db, svc.settings)


def _automation(c, cid: str, brand: str, acct: str) -> dict:
    a = _ok(c.post(AU, headers=H(f"{cid}-{brand}:author"), json={
        "brand_id": f"{cid}-{brand}", "name": f"M41 LH {brand}", "template_id": "whatsapp_educational",
        "settings": {"account_ids": [acct]}}), 201)
    aid = a["automation_id"]
    assert _ok(c.post(f"{AU}/{aid}/versions/1/validate", headers=H(f"{cid}-{brand}:author")))["valid"]
    ap = _ok(c.post(f"{AU}/{aid}/versions/1/approve", headers=H(f"{cid}-{brand}:approver"),
                    json={"note": "independent review (synthetic Lane H reviewer)"}))
    a = _ok(c.post(f"{AU}/{aid}/status", headers=H(f"{cid}-{brand}:author"),
                   json={"status": "active", "expected_version": ap["version"]}))
    s = _ok(c.post(f"{AU}/{aid}/schedules", headers=H(f"{cid}-{brand}:author"), json={
        "kind": "daily", "spec": {"times": ["03:00"]}, "timezone": "UTC", "account_id": acct,
        "missed_policy": "skip"}), 201)
    return {"automation_id": aid, "schedule_id": s["schedule_id"], "account_id": acct}


def _queue_run(c, cid: str, brand: str, aid: str) -> dict:
    run, created = _store(c).start_run(P(f"{cid}-{brand}:author"), cid, aid, {"trigger": "manual"}, _idem(), None)
    assert created and run["status"] == "queued", run
    return run


def _pending_job(admin_engine, cid: str, brand: str, acct: str) -> str:
    jid = uuid.uuid4()
    sha = lambda s: hashlib.sha256(s.encode()).hexdigest()  # noqa: E731
    with admin_engine.begin() as a:
        a.execute(text(
            "INSERT INTO publication_jobs (job_id, tenant_id, brand_id, platform, account_id, idempotency_key,"
            " billable_key, request_sha256, asset_sha256, content_version, format, content, state, automated,"
            " synthetic, created_by) VALUES (:j, :t, :b, 'whatsapp', :a, :k, :bk, :rs, :as, 1, 'whatsapp_text',"
            " CAST(:ct AS jsonb), 'PENDING', false, true, 'm41lh-test')"),
            {"j": jid, "t": cid, "b": f"{cid}-{brand}", "a": acct, "k": f"m41lh-job-{jid}", "bk": sha(f"bk{jid}"),
             "rs": sha(f"rs{jid}"), "as": sha(f"as{jid}"), "ct": json.dumps({"text": "synthetic Lane H job"})})
    return str(jid)


@pytest.fixture(scope="module")
def world(c):
    out: dict = {}
    for cid in (CA, CB):
        r = _ok(c.post("/sandbox/v1/platform/clients", headers=H("padmin"), json={
            "tenant_id": cid, "display_name": f"M41 LH {cid} (synthetic)",
            "brands": [{"brand_id": f"{cid}-one", "name": "One"}, {"brand_id": f"{cid}-two", "name": "Two"}]}), 201)
        _ok(c.post(f"/sandbox/v1/platform/clients/{cid}/status", headers=H("padmin"),
                   json={"status": "active", "reason": "Lane H onboarding", "expected_version": r["version"]}))
        for b in ("one", "two"):
            acc = _ok(c.post("/sandbox/v1/accounts", headers=H(f"{cid}:admin"), json={
                "brand_id": f"{cid}-{b}", "platform": "whatsapp", "handle": f"{cid}-{b}-wa",
                "display_name": f"{cid}-{b}-wa", "timezone": "UTC", "approved_formats": ["whatsapp_text"],
                "credential_ref": f"vault://bn/{cid}-{b}/wa"}), 201)
            out[(cid, b)] = _automation(c, cid, b, acc["account_id"])
    return out


@pytest.fixture(scope="module")
def gclient(admin_engine):
    """A client created directly (tenant, brand, standard property) for the gate-level tests."""
    with admin_engine.begin() as a:
        a.execute(text("INSERT INTO tenants (tenant_id, name) VALUES (:t, 'M41 LH gate client')"), {"t": G})
        a.execute(text("INSERT INTO brands (brand_id, tenant_id, name) VALUES (:b, :t, 'M41 LH gate brand')"),
                  {"b": GB, "t": G})
        a.execute(text("INSERT INTO properties (property_id, tenant_id, brand_id, slug, risk_class)"
                       " VALUES (:p, :t, :b, 'm41lh-prop', 'STANDARD')"), {"p": GP, "t": G, "b": GB})
    yield G
    drop_toggle_rows(admin_engine, [G])


def _slot() -> datetime:
    return datetime.now(timezone.utc).replace(hour=3, minute=0, second=0, microsecond=0)


def _gadmin() -> Principal:
    return Principal(actor_id=f"{G}-admin", roles=frozenset({"tenant_admin"}),
                     scope=Scope(tenant_id=G, brand_id=None, property_id=None), human=True)


# ---- 1. four distinct states; ON never makes anything live --------------------------------------------------------
def test_four_states_stay_distinct_and_on_never_makes_live(c, world):
    st = _ok(c.get(T, headers=H(f"{CA}:admin")))
    assert st["tenant_id"] == CA and st["env"]["real_execution_enabled"] is False
    oa = _scope(st, "provider", "openai")
    assert (oa["requested"]["state"], oa["approved"]["state"], oa["staged"]["state"], oa["live"]["state"]) == \
        ("NOT_RECORDED", "NOT_APPROVED", "NOT_STAGED", "OFF")
    assert {"REAL_EXECUTION_DISABLED", "OWNER_VERIFICATION_PENDING", "HUMAN_GO_MISSING"} <= \
        set(oa["live"]["real_blocked_by"]) and oa["live"]["sandbox_work"] == "NOT_APPLICABLE"
    assert oa["staged"]["staged_limits"] == "not reported"  # missing data is "not reported", never zero
    # requested ON, approval missing, live OFF: ON is recorded and changes nothing else
    on = _ok(_toggle(c, f"{CA}:admin", kind="provider", scope_key="openai", requested="ON"), 201)
    assert (on["requested"], on["scope"], on["created"]) == ("ON", "client provider text and picture service", True)
    oa = _scope(_ok(c.get(T, headers=H(f"{CA}:admin"))), "provider", "openai")
    assert (oa["requested"]["state"], oa["requested"]["effective"], oa["approved"]["state"], oa["live"]["state"]) == \
        ("ON", "ON", "NOT_APPROVED", "OFF") and oa["live"]["real_admitted"] is False
    assert OT.OFF_CODE not in oa["live"]["real_blocked_by"]
    # an approved automation and a planning-scope platform: approved, staged and live are three different answers
    st = _ok(c.get(T, headers=H(f"{CA}:admin")))
    au = _scope(st, "automation", world[(CA, "one")]["automation_id"], f"{CA}-one")
    assert (au["requested"]["state"], au["approved"]["state"], au["staged"]["state"], au["live"]["state"]) == \
        ("NOT_RECORDED", "APPROVED", "SCHEDULED", "SANDBOX_ONLY")
    assert au["approved"]["approved_by"] == f"{CA}-one-approver" and au["live"]["real_admitted"] is False
    wa = _scope(st, "platform", "whatsapp")
    assert (wa["approved"]["state"], wa["staged"]["state"], wa["live"]["state"]) == \
        ("APPROVED_FOR_PLANNING", "SANDBOX_DELIVERY_ONLY", "SANDBOX_ONLY")
    assert wa["live"]["real_blocked_by"] == ["LIVE_PUBLISHING_OFF"] and wa["staged"]["canary"] == "not reported"
    ig = _scope(st, "platform", "instagram")
    assert (ig["approved"]["state"], ig["live"]["state"]) == ("NOT_APPROVED", "OFF")


# ---- 2. unauthorized actors -------------------------------------------------------------------------------------
def test_unauthorized_actors_are_refused_and_nothing_is_recorded(c, world, admin_engine):
    before = _counts(admin_engine, CA)["owner_toggle_events"]
    _err(_toggle(c, f"{CA}:viewer", kind="all", requested="OFF"), 403, "FORBIDDEN")  # client principal: refused first
    _err(_toggle(c, f"{CA}-one:author", kind="all", requested="OFF"), 403, "CLIENT_ADMIN_REQUIRED")
    _err(_toggle(c, f"{CA}-one:approver", kind="all", requested="OFF"), 403, "CLIENT_ADMIN_REQUIRED")
    _err(_toggle(c, "pbot", kind="all", requested="OFF", tenant=CA), 403, "SCOPE_DENIED")  # not a human admin
    _err(_toggle(c, f"{CB}:admin", kind="all", requested="OFF", tenant=CA), 403, "SCOPE_DENIED")  # other client
    _err(c.post(T, headers=H(f"{CA}:admin"), json={"scope_kind": "all", "requested": "OFF", "reason": "no key"}),
         400, "IDEMPOTENCY_KEY_REQUIRED")
    # a toggle carries no cap and cannot raise one: the field does not exist
    r = c.post(T, headers=H(f"{CA}:admin", idem=_idem()), json={"scope_kind": "provider", "scope_key": "mock",
                                                                "requested": "ON", "reason": "raise my cap",
                                                                "max_microcredits": 10 ** 9})
    assert r.status_code == 422, r.text
    _err(_toggle(c, f"{CA}:admin", kind="provider", scope_key="not-a-provider", requested="OFF"), 422,
         "VALIDATION_FAILED")
    _err(_toggle(c, f"{CA}:admin", kind="automation", scope_key=world[(CB, "one")]["automation_id"],
                 requested="OFF"), 404, "NOT_FOUND")  # another client's automation does not exist here
    _err(_toggle(c, f"{CA}:admin", kind="all", brand=f"{CB}-one", requested="OFF"), 404, "NOT_FOUND")
    # reads: client viewers, machine principals and other clients are refused
    _err(c.get(T, headers=H(f"{CA}:viewer")), 403, "FORBIDDEN")
    _err(c.get(T, headers=H("pbot"), params={"tenant_id": CA}), 403, "FORBIDDEN")
    _err(c.get(T, headers=H(f"{CB}:admin"), params={"tenant_id": CA}), 403, "SCOPE_DENIED")
    _err(c.get(T, headers=H(f"{CA}-one:author"), params={"brand_id": f"{CA}-two"}), 403, "SCOPE_DENIED")
    assert _counts(admin_engine, CA)["owner_toggle_events"] == before
    # the platform admin may act for the client (it names it); the client's own brand-scoped staff read its brand
    mine = _ok(c.get(T, headers=H(f"{CA}-one:author")))
    assert mine["brand_id"] == f"{CA}-one" and all(s["scope"]["brand_id"] in (None, f"{CA}-one")
                                                   for s in mine["scopes"])
    assert _ok(c.get(T, headers=H("padmin"), params={"tenant_id": CA}))["tenant_id"] == CA


# ---- 3. OFF during scheduled work: queued work cancelled with evidence; ON resumes nothing -------------------------
def test_off_during_scheduled_work_cancels_queued_work_with_recorded_evidence(c, world, admin_engine):
    one, two = world[(CA, "one")], world[(CA, "two")]
    run1 = _queue_run(c, CA, "one", one["automation_id"])
    run2 = _queue_run(c, CA, "two", two["automation_id"])
    job1 = _pending_job(admin_engine, CA, "one", one["account_id"])
    job2 = _pending_job(admin_engine, CA, "two", two["account_id"])
    before = _counts(admin_engine, CA)
    idem = _idem()
    off = _ok(_toggle(c, f"{CA}:admin", kind="all", brand=f"{CA}-one", requested="OFF",
                      reason="owner pause of brand one (Lane H test)", idem=idem), 201)
    fx, eid = off["effects"], off["event_id"]
    assert (off["requested"], off["scope"], off["actor_id"]) == ("OFF", f"brand {CA}-one", f"{CA}-admin")
    assert fx["cancelled_runs"] == [str(run1["run_id"])] and fx["paused_schedules"] == [one["schedule_id"]]
    assert fx["cancelled_jobs"] == [job1] and fx["cancelled_runs_count"] == 1
    # the evidence is in the rows themselves (nothing deleted) and in the audit chain
    assert _q(admin_engine, "SELECT status, error_code FROM automation_runs WHERE run_id=:r", r=run1["run_id"]) == \
        [("cancelled", OT.OFF_CODE)]
    assert _q(admin_engine, "SELECT status, status_reason FROM automation_schedules WHERE schedule_id=:s",
              s=one["schedule_id"]) == [("paused", f"{OT.OFF_CODE}:{eid}")]
    assert _q(admin_engine, "SELECT state, last_code FROM publication_jobs WHERE job_id=:j", j=job1) == \
        [("CANCELLED", OT.OFF_CODE)]
    ev = _q(admin_engine, "SELECT event, code, detail->>'toggle' FROM publication_job_events WHERE job_id=:j", j=job1)
    assert ev == [("cancelled", OT.OFF_CODE, eid)]
    audits = {r[0] for r in _q(admin_engine, "SELECT event->'envelope'->>'event_type' FROM audit_log WHERE"
                                              " tenant_id=:t AND (event->'envelope'->>'task_id'=:e OR"
                                              " event->'envelope'->>'task_id'=:j)", t=CA, e=eid, j=job1)}
    assert {"owner_toggle.off", "automation.owner_toggle_off", "publication.cancelled"} <= audits
    # the other brand is untouched
    assert _q(admin_engine, "SELECT status FROM automation_runs WHERE run_id=:r", r=run2["run_id"]) == [("queued",)]
    assert _q(admin_engine, "SELECT status FROM automation_schedules WHERE schedule_id=:s",
              s=two["schedule_id"]) == [("active",)]
    assert _q(admin_engine, "SELECT state FROM publication_jobs WHERE job_id=:j", j=job2) == [("PENDING",)]
    # OFF deletes nothing: every count stays or grows
    after = _counts(admin_engine, CA)
    assert all(after[k] >= before[k] for k in before) and after["owner_toggle_events"] == before["owner_toggle_events"] + 1
    # new work in the scope is refused at every entry: a run, a resume, an activation; a fire records the skip
    with pytest.raises(ClientError) as e:
        _queue_run(c, CA, "one", one["automation_id"])
    assert e.value.code == OT.OFF_CODE
    ver = _q(admin_engine, "SELECT version FROM automation_schedules WHERE schedule_id=:s", s=one["schedule_id"])[0][0]
    with pytest.raises(ClientError) as e:
        _store(c).set_schedule_status(P(f"{CA}-one:author"), CA, one["schedule_id"], "active", ver)
    assert e.value.code == OT.OFF_CODE
    fired = _store(c).fire(CA, one["schedule_id"], _slot())
    assert (fired["outcome"], fired["reason"]) == ("skipped", "SCHEDULE_PAUSED") and fired["run_id"] is None
    # idempotent: the same request replays (no second effect); another request with that key is refused
    again = _ok(_toggle(c, f"{CA}:admin", kind="all", brand=f"{CA}-one", requested="OFF",
                        reason="owner pause of brand one (Lane H test)", idem=idem), 200)
    assert (again["event_id"], again["created"]) == (eid, False)
    _err(_toggle(c, f"{CA}:admin", kind="all", brand=f"{CA}-two", requested="OFF", idem=idem), 409,
         "IDEMPOTENCY_CONFLICT")
    st = _scope(_ok(c.get(T, headers=H(f"{CA}:admin"))), "brand", "*", f"{CA}-one")
    assert (st["requested"]["state"], st["live"]["state"]) == ("OFF", "OFF")
    assert OT.OFF_CODE in st["live"]["sandbox_blocked_by"] and st["approved"]["state"] == "ACTIVE"
    # ON resumes nothing: the paused schedule and the cancelled run stay as they are
    _ok(_toggle(c, f"{CA}:admin", kind="all", brand=f"{CA}-one", requested="ON", reason="owner resume (test)"), 201)
    assert _q(admin_engine, "SELECT status, status_reason FROM automation_schedules WHERE schedule_id=:s",
              s=one["schedule_id"]) == [("paused", f"{OT.OFF_CODE}:{eid}")]
    assert _q(admin_engine, "SELECT status FROM automation_runs WHERE run_id=:r", r=run1["run_id"]) == \
        [("cancelled",)]
    # ... a human resumes it explicitly (allowed once no OFF applies), and new runs queue again
    out = _store(c).set_schedule_status(P(f"{CA}-one:author"), CA, one["schedule_id"], "active", ver)
    assert out["status"] == "active" and out["status_reason"] is None
    assert _queue_run(c, CA, "one", one["automation_id"])["status"] == "queued"


# ---- 4. a run queued before an OFF is refused at its start (next gate) ------------------------------------------
def test_a_run_that_raced_the_off_is_cancelled_at_its_start_and_never_executes(c, world, admin_engine):
    one = world[(CA, "one")]
    run = _queue_run(c, CA, "one", one["automation_id"])
    # simulate an OFF that committed after this run was queued (its cancellation did not see the run): the event is
    # written directly, exactly as the service would record it
    eid = uuid.uuid4()
    with admin_engine.begin() as a:
        a.execute(text(
            "INSERT INTO owner_toggle_events (event_id, tenant_id, brand_id, scope_kind, scope_key, requested, reason,"
            " actor_id, actor_human, idempotency_key, request_sha256) VALUES (:e, :t, :b, 'automation', :a, 'OFF',"
            " 'raced OFF (test)', :ac, true, :k, :sha)"),
            {"e": eid, "t": CA, "b": f"{CA}-one", "a": one["automation_id"], "ac": f"{CA}-admin",
             "k": f"m41lh-race-{eid}", "sha": "0" * 64})
    calls: list = []

    def executor(p, plan, run_row):
        calls.append(run_row)
        return {"run_status": "AWAITING_APPROVAL", "run_id": None}

    out = _store(c).execute(P(f"{CA}-one:author"), CA, str(run["run_id"]), executor)
    assert (out["status"], out["error_code"]) == ("cancelled", OT.OFF_CODE) and calls == []
    assert {r[0] for r in _q(admin_engine, "SELECT event->'detail'->>'toggle' FROM audit_log WHERE tenant_id=:t AND"
                                           " event->'envelope'->>'event_type'='automation.run_cancelled' AND"
                                           " event->'envelope'->>'task_id'=:r", t=CA, r=str(run["run_id"]))} == \
        {str(eid)}
    _ok(_toggle(c, f"{CA}:admin", kind="automation", scope_key=one["automation_id"], requested="ON",
                reason="restore after the race test"), 201)


# ---- 5. OFF during an in-flight provider request: the next attempt is refused, no further call -------------------
class _FakeTime:
    def __init__(self):
        self.t, self.on_sleep = 0.0, None

    def clock(self):
        return self.t

    def sleep(self, s):
        self.t += s
        if self.on_sleep:
            self.on_sleep()


def _gw_request() -> ProviderRequest:
    return ProviderRequest(idempotency_key=f"m41lh-{uuid.uuid4()}", correlation_id=f"corr-{uuid.uuid4()}",
                           tenant_id=G, brand_id=GB, provider_id="mock", operation=Operation.TEXT,
                           max_output_units=50, messages=(Message(role="user", parts=(
                               ContentPart(kind="text", text="hello world"),), trusted=False),))


def test_off_during_an_in_flight_provider_request_refuses_the_next_attempt(db, settings, admin_engine, gclient):
    ft = _FakeTime()
    gw = ProviderGateway(db, settings, mock_adapter=MockAdapter(script=[ProviderError(ErrorKind.SERVER_ERROR, "500")]),
                         clock=ft.clock, sleep=ft.sleep, rand=lambda: 0.5)
    caller = Principal(actor_id=f"{G}-worker", roles=frozenset({"publisher"}),
                       scope=Scope(tenant_id=G, brand_id=GB, property_id=None), human=False)
    # an open step reservation that no call has used yet (released by the OFF)
    held = gw.reserve(caller, caller.scope, "mock", 5, f"m41lh-res-{uuid.uuid4()}")
    assert held.decision is Decision.ALLOW
    toggles = OwnerToggles(db, settings)
    fx: dict = {}

    def owner_off():  # the owner switches the route OFF while the request is between attempts (in flight)
        fx.update(toggles.set(_gadmin(), {"scope_kind": "provider", "scope_key": "mock", "requested": "OFF",
                                          "reason": "owner stops the route (test)"}, _idem())["effects"])

    ft.on_sleep = owner_off
    r = _gw_request()
    out = gw.execute(caller, caller.scope, r)
    assert (out.reason, out.error.kind) == (OT.OFF_CODE, ErrorKind.PROVIDER_DISABLED)
    assert gw.mock_adapter.calls == 1 and gw.real_adapter_constructions == 0 and gw.real_calls == {}
    pr = _q(admin_engine, "SELECT state, attempts, reservation_id FROM provider_requests WHERE idempotency_key=:k",
            k=r.idempotency_key)
    assert pr[0][:2] == ("FAILED_NOT_CHARGED", 1)
    # the in-flight request kept its reservation until its own gate released it; the unused one was released by OFF
    assert _q(admin_engine, "SELECT state FROM spend_reservations WHERE reservation_id=:r", r=pr[0][2]) == \
        [("RELEASED",)]
    assert fx["released_reservations"] == [str(held.reservation_id)] and fx["released_microcredits"] > 0
    assert fx["in_flight_left_to_next_gate"]["sent_requests"] == 1
    assert [k for k, in _q(admin_engine, "SELECT kind FROM spend_ledger WHERE reservation_id=:r ORDER BY entry_id",
                            r=held.reservation_id)] == ["reserve", "release"]
    with pytest.raises(PermissionError):  # the released reservation can never be used
        gw.call_reserved(caller, held.reservation_id, "hello", 5)
    # a new request is refused before any reservation; still exactly one adapter call in total
    r2 = _gw_request()
    out2 = gw.execute(caller, caller.scope, r2)
    assert out2.reason == OT.OFF_CODE and gw.mock_adapter.calls == 1
    assert _q(admin_engine, "SELECT count(*) FROM spend_reservations WHERE idempotency_key LIKE :k",
              k=f"%{r2.idempotency_key}%") == [(0,)]


# ---- 6. OFF refuses delivery at the delivery gateway (no publish call) -----------------------------------------
class _CountingDelivery:
    def __init__(self):
        self.calls = 0

    def deliver(self, req: PublishRequest) -> dict:
        self.calls += 1
        return {"delivery_ref": f"sandbox-{uuid.uuid4()}", "synthetic": True, "source": "SYNTHETIC"}


def test_off_refuses_delivery_at_the_publish_gate(db, settings, gclient):
    gate, d = PublishGate(db, settings), _CountingDelivery()
    pub = Principal(actor_id=f"{G}-publisher", roles=frozenset({"publisher"}),
                    scope=Scope(tenant_id=G, brand_id=GB, property_id=GP), human=True)

    def publish():
        req = PublishRequest(route=Route(scope=pub.scope, platform="youtube", account_id="acct-m41lh", format="post"),
                             asset_sha256="f" * 64, idempotency_key=f"m41lh-pub-{uuid.uuid4()}",
                             config_generation=1, mode="sandbox", author_id=f"{G}-author")
        return gate.publish(pub, req, delivery=d)

    first = publish()
    assert first.decision is Decision.ALLOW and d.calls == 1  # control: the same request is delivered without OFF
    OwnerToggles(db, settings).set(_gadmin(), {"scope_kind": "platform", "scope_key": "youtube", "brand_id": GB,
                                               "requested": "OFF", "reason": "owner stops YouTube (test)"}, _idem())
    second = publish()
    assert (second.decision, second.reason) == (Decision.DENY, OT.OFF_CODE) and d.calls == 1


# ---- 7. the Cloudinary governor refuses under an owner OFF ------------------------------------------------------
def test_cloudinary_governor_lists_the_owner_off(db, settings, gclient):
    gov = DbGovernor(db, SimpleNamespace(config_sha256=lambda: "c" * 64, allowed_tenants=frozenset({G}), allows=lambda t: t == G,
                                      cost_basis="OWNER_ATTESTED_FREE_PLAN"))
    with db.scoped(G) as conn:
        assert OT.OFF_CODE not in gov.problems(conn, G, "write")
    OwnerToggles(db, settings).set(_gadmin(), {"scope_kind": "provider", "scope_key": "cloudinary",
                                               "requested": "OFF", "reason": "owner stops media uploads"}, _idem())
    with db.scoped(G) as conn:
        assert OT.OFF_CODE in gov.problems(conn, G, "write") and OT.OFF_CODE in gov.problems(conn, G, "read")


# ---- 8. cross-client isolation ---------------------------------------------------------------------------------
def test_cross_client_isolation(c, world, db, admin_engine):
    _ok(_toggle(c, f"{CA}:admin", kind="all", requested="OFF", reason="client A owner pause (isolation test)"), 201)
    try:
        # client B: nothing recorded, nothing refused
        st = _ok(c.get(T, headers=H(f"{CB}:admin")))
        assert st["events"] == [] and _scope(st, "client", "*")["requested"]["state"] == "NOT_RECORDED"
        assert _queue_run(c, CB, "one", world[(CB, "one")]["automation_id"])["status"] == "queued"
        with pytest.raises(ClientError) as e:
            _queue_run(c, CA, "two", world[(CA, "two")]["automation_id"])
        assert e.value.code == OT.OFF_CODE
        # forced RLS: client B's session sees none of client A's events and cannot write one for A
        with db.scoped(CB) as conn:
            assert conn.execute(text("SELECT count(*) FROM owner_toggle_events WHERE tenant_id=:t"),
                                {"t": CA}).scalar_one() == 0
            assert OT.off_ref(conn, CA, None, "all", "*") is None
        with pytest.raises(DBAPIError):
            with db.scoped(CB) as conn:
                conn.execute(text(
                    "INSERT INTO owner_toggle_events (event_id, tenant_id, scope_kind, scope_key, requested, reason,"
                    " actor_id, actor_human, idempotency_key, request_sha256) VALUES (gen_random_uuid(), :t, 'all',"
                    " '*', 'ON', 'cross-client write', 'x', true, 'm41lh-cross-1', :sha)"), {"t": CA, "sha": "0" * 64})
        with db.scoped(CA) as conn:
            assert OT.off_ref(conn, CA, None, "all", "*")["scope"] == "client"
    finally:
        _ok(_toggle(c, f"{CA}:admin", kind="all", requested="ON", reason="client A owner resume (test)"), 201)
