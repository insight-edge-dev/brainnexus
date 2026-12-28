"""W02 historical backfill and W03 live signal monitoring over the sandbox API (Batch 4 lane E; DB-backed;
brand-res02, inserted here).

An editor submits manual-export / synthetic sources and records (W02) -> six executable steps -> one PENDING approval;
the requester cannot approve it, an independent approver can. Unauthorized, scraping, paid or real connectors are
refused (real adapters never run) and a run with no admissible source is HELD and routed to W04. W03 queues verified
opportunities pending a human; a replayed signal is deduplicated across runs. Another brand or tenant and a client
principal are denied; the Idempotency-Key replays the stored result and refuses a different body. Nothing is
published. Responses follow the console wire contract (snake_case keys, RFC 3339 ``*_at``).
"""

from __future__ import annotations

import secrets
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from brain_nexus.agents.central_brain import skills_research as sr
from brain_nexus.app import create_app
from brain_nexus.core.authz import DevTokenAuthenticator
from brain_nexus.tests.conftest import T1, T2, TOKEN_TABLE, TOKENS
from brain_nexus.tests.wire_rules import wire_errors

B = "brand-res02"
ED, APPR, BOTH, CLIENT, OTHER = (secrets.token_urlsafe(32) for _ in range(5))
TABLE = {
    **TOKEN_TABLE,
    ED: {"actor_id": "actor-res-editor", "roles": ["brand_editor"], "tenant_id": T1, "brand_id": B},
    APPR: {"actor_id": "actor-res-approver", "roles": ["sandbox_approver"], "tenant_id": T1, "brand_id": B},
    BOTH: {"actor_id": "actor-res-both", "roles": ["brand_editor", "sandbox_approver"], "tenant_id": T1,
           "brand_id": B},
    CLIENT: {"actor_id": "actor-res-client", "roles": ["client_viewer"], "tenant_id": T1, "brand_id": B},
    OTHER: {"actor_id": "actor-res-other", "roles": ["brand_editor"], "tenant_id": T2, "brand_id": None},
}
H, H_APP, H_BOTH, H_CL, H_OT = ({"Authorization": f"Bearer {t}"} for t in (ED, APPR, BOTH, CLIENT, OTHER))
H1 = {"Authorization": f"Bearer {TOKENS['publisher']}"}  # T1 / brand-a1
RES = "/sandbox/v1/research"
D0, D1 = "2025-01-01T00:00:00.000Z", "2026-12-01T00:00:00.000Z"


def _idem() -> dict[str, str]:
    return {"Idempotency-Key": f"idem-{uuid.uuid4()}"}


@pytest.fixture(scope="module")
def client(db, settings, admin_engine):
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO brands VALUES (:b, :t, 'Brand RES02 (research tests)') ON CONFLICT DO NOTHING"),
                  {"b": B, "t": T1})
    return TestClient(create_app(settings=settings, db=db, authn=DevTokenAuthenticator(TABLE)))


def src(sid="s-man", connector="manual_import", method="export", authorization="owner_export", **over):
    base = {"source_id": sid, "category": "search_demand", "connector_id": connector, "method": method,
            "authorization": authorization, "authorization_ref": "owner-export:2026-12", "ai_use": "allowed"}
    base.update(over)
    return base


def rec(rid, i=0, sid="s-man", value=50.0):
    y, m = 2025 + i // 12, 1 + i % 12
    y2, m2 = (y, m + 1) if m < 12 else (y + 1, 1)
    return {"record_id": rid, "source_id": sid, "kind": "demand", "metric": "search_interest", "value": value,
            "unit": "index", "period_start_at": f"{y}-{m:02d}-01T00:00:00.000Z",
            "period_end_at": f"{y2}-{m2:02d}-01T00:00:00.000Z", "observed_at": "2026-12-10T00:00:00.000Z",
            "basis": "period_native", "evidence_ref": f"export:{rid}", "synthetic": False}


def _backfill(client, headers=H, key=None, **body):
    payload = {"demand_window_start_at": D0, "demand_window_end_at": D1, "sources": [src()], **body}
    return client.post(f"{RES}/backfills", headers={**headers, **(key or _idem())}, json=payload)


def sig(sid, source="s-man", evidence_source="s-news"):
    return {"signal_id": sid, "source_id": source, "kind": "search_spike", "topic": f"topic {sid}",
            "claim": f"interest in {sid} rose this week", "observed_at": "2026-12-18T00:00:00.000Z",
            "expires_at": "2099-01-01T00:00:00.000Z", "risk": "low", "urgency": "medium",
            "evidence": [{"evidence_ref": f"ev:{sid}", "source_id": evidence_source, "stance": "supports"}]}


def _signals(client, headers=H, **body):
    payload = {"sources": [src(), src("s-news", category="news")], **body}
    return client.post(f"{RES}/signals", headers={**headers, **_idem()}, json=payload)


def _decide(client, approval_id: str, headers, decision="approve"):
    a = next(i for i in client.get("/sandbox/v1/approvals", headers=headers).json()["items"]
             if i["approval_id"] == approval_id)
    return client.post(f"/sandbox/v1/approvals/{approval_id}/decision", headers={**headers, **_idem()},
                       json={"decision": decision, "asset_hash": a["asset_hash"], "note": "research test"})


def test_w02_backfill_needs_an_independent_human(client):
    tag = uuid.uuid4().hex[:6]
    r = _backfill(client, headers=H_BOTH, records=[rec(f"r{tag}{i}", i, value=40.0 + i) for i in range(4)])
    assert r.status_code == 202, r.text
    out = r.json()
    assert wire_errors(out) == []
    assert out["status"] == "AWAITING_APPROVAL" and out["spec_workflow_id"] == "W02", out
    assert out["evidence_status"] == "RECORDED" and out["published"] is False and out["day1_hold"] is False
    assert out["report"]["baselines"][0]["status"] == "BASELINE"
    assert _decide(client, out["approval_id"], H_BOTH).json()["error_code"] == "SELF_APPROVAL"
    assert _decide(client, out["approval_id"], H_APP).status_code == 200
    listed = client.get(f"{RES}/runs", headers=H, params={"workflow": "W02"}).json()
    assert wire_errors(listed) == []
    row = next(i for i in listed["items"] if i["execution_id"] == out["execution_id"])
    assert row["approval_decision"] == "GO" and row["published"] is False


def test_w02_unauthorized_scraping_paid_and_real_sources_are_held_and_routed_to_w04(client):
    before = sr.GATEWAY.real_adapter_constructions
    out = _backfill(client, sources=[src("none", authorization="none"), src("scr", method="scrape"),
                                     src("paid", paid=True),
                                     src("real", connector="search_trends_api", method="api",
                                         authorization="platform_entitlement")]).json()
    assert out["status"] == "HELD" and out["failure_code"] == "SOURCE_NOT_AUTHORIZED", out
    assert out["route_to"] == "W04" and out["approval_id"] is None
    assert set(out["route_to_w04"]) == {"none", "scr", "paid", "real"}
    codes = {s["source_id"]: s["code"] for s in out["report"]["sources"]}
    assert codes["scr"] == "METHOD_FORBIDDEN" and codes["paid"] == "PAID_CONNECTOR_NOT_ASSUMED"
    assert codes["real"] == "PROVIDER_NOT_APPROVED"
    assert sr.GATEWAY.real_adapter_constructions == before == 0  # a real adapter is never built


def test_w03_queue_pending_and_cross_run_replay(client):
    tag = uuid.uuid4().hex[:8]
    out = _signals(client, signals=[sig(f"v-{tag}")]).json()
    assert wire_errors(out) == []
    assert out["status"] == "AWAITING_APPROVAL" and out["spec_workflow_id"] == "W03" and out["queued"] == 1, out
    q = out["report"]["queue"][0]
    assert q["dispatch"] == "NOT_DISPATCHED" and q["requires_human_approval"] is True
    again = _signals(client, signals=[sig(f"v-{tag}")]).json()
    assert again["status"] == "HELD" and again["failure_code"] == "SIGNAL_ENTERED_BEFORE", again  # deduplicated
    pending = _signals(client, signals=[sig(f"p-{tag}", evidence_source="unknown")]).json()
    assert pending["status"] == "HELD" and pending["failure_code"] == "PENDING_EVIDENCE"


def test_w03_what_still_waits_blocks_and_says_where_what_was_refused_can_be_entered_again(client):
    tag = uuid.uuid4().hex[:8]

    def enter(n, **over):  # the same announcement, each time under its own number as the page sends it
        return _signals(client, signals=[{**sig(f"{tag}-{n}"), "topic": f"Rye week {tag}", "claim": f"The guild holds rye week {tag} in May",
                                          "evidence": [{"evidence_ref": f"notice {tag}", "source_id": "s-news", "stance": "supports"}], **over}]).json()

    first = enter(1)
    assert first["status"] == "AWAITING_APPROVAL", first
    held = enter(2)
    assert (held["status"], held["failure_code"], held["route_to"], held["approval_id"]) == ("HELD", "SIGNAL_ENTERED_BEFORE", None, None), held
    said = held["failure_message"]
    assert f"Rye week {tag}" in said and "waits for the decision of a second person" in said and 'under Approvals as "Observed demand (1)"' in said, said
    listed = next(i for i in client.get("/sandbox/v1/approvals", headers=H_APP).json()["items"] if i["approval_id"] == first["approval_id"])
    assert listed["display_title"] == "Observed demand (1)"  # the title the message names is the one the page shows
    # refused: the same words, and even the same number, are a new entry that needs its own decision
    assert _decide(client, first["approval_id"], H_APP, "reject").status_code == 200
    second = enter(1)
    assert second["status"] == "AWAITING_APPROVAL" and second["queued"] == 1 and second["approval_id"] != first["approval_id"], second
    assert enter(3)["failure_code"] == "SIGNAL_ENTERED_BEFORE"  # the new one waits now
    # approved: it counts once, and the message says so
    assert _decide(client, second["approval_id"], H_APP).status_code == 200
    done = enter(4)
    assert (done["failure_code"], done["approval_id"]) == ("SIGNAL_ENTERED_BEFORE", None) and "is approved already" in done["failure_message"], done


def test_research_denies_other_brand_other_tenant_client_and_non_writer(client):
    body = {"demand_window_start_at": D0, "demand_window_end_at": D1, "sources": [src()], "brand_id": B}
    r = client.post(f"{RES}/backfills", headers={**H1, **_idem()}, json=body)  # brand-a1 principal
    assert r.status_code == 403 and r.json()["error_code"] == "SCOPE_DENIED"
    assert client.get(f"{RES}/runs", headers=H1, params={"brand_id": B}).status_code == 403
    assert client.post(f"{RES}/backfills", headers={**H_OT, **_idem()}, json=body).status_code == 404  # other tenant
    for path in ("runs", "connectors"):
        assert client.get(f"{RES}/{path}", headers=H_CL).status_code == 403  # client principal
    r = client.post(f"{RES}/backfills", headers={**H_CL, **_idem()}, json=body)
    assert r.status_code == 403
    r = client.post(f"{RES}/backfills", headers={**H_APP, **_idem()}, json=body)  # approver cannot submit
    assert r.status_code == 403 and r.json()["error_code"] == "FORBIDDEN"


def test_research_idempotency_and_validation(client):
    key = _idem()
    recs = [rec(f"i-{uuid.uuid4().hex[:6]}")]
    a = _backfill(client, key=key, records=recs)
    b = _backfill(client, key=key, records=recs)
    assert a.status_code == b.status_code == 202 and a.json()["execution_id"] == b.json()["execution_id"]
    c = _backfill(client, key=key, records=[])
    assert c.status_code == 409 and c.json()["error_code"] == "IDEMPOTENCY_CONFLICT"
    bad = _backfill(client, records=[{**rec("bad"), "value": None}])  # missing value without a reason
    assert bad.status_code == 422 and bad.json()["error_code"] == "VALIDATION_FAILED"
    assert client.post(f"{RES}/backfills", headers=H, json={"demand_window_start_at": D0, "demand_window_end_at": D1,
                                                             "sources": [src()]}).status_code == 400


def test_connector_registry_lists_names_only_and_real_disabled(client):
    out = client.get(f"{RES}/connectors", headers=H).json()
    assert wire_errors(out) == [] and out["real_adapters_enabled"] is False
    real = [r for r in out["items"] if r["kind"] == "real"]
    assert real and not any(r["admitted_now"] for r in real)


@pytest.mark.parametrize("variant,capability,step", [
    ("weekly_trend_synthesis", "C003", 6), ("monthly_theme_synthesis", "C004", 6), ("emerging_signals", "C006", 1),
    ("unanswered_questions", "C009", 3), ("predictive_hypotheses", "C007", 4)])
def test_a_research_run_can_name_a_format_variant(client, variant, capability, step):
    """Mission 43: these variants were implemented, but no request could name them."""
    tag = uuid.uuid4().hex[:6]
    r = (_backfill(client, variant=variant, records=[rec(f"m{tag}{i}", i, value=40.0 + i) for i in range(4)])
         if step == 6 else _signals(client, variant=variant, signals=[sig(f"m-{tag}")]))
    assert r.status_code == 202, r.text
    out = r.json()
    assert out["status"] in ("AWAITING_APPROVAL", "HELD") and out["published"] is False, out
    x = client.get(f"/sandbox/v1/brain/executions/{out['execution_id']}", headers=H).json()
    assert next(s for s in x["plan"]["steps"] if s["workflow_step_index"] == step)["capability_id"] == capability
    done = {s["step_id"]: s["status"] for s in x["steps"]}
    assert "FAILED" not in done.values() and len(done) >= step, x["steps"]


def test_a_research_variant_belongs_to_one_workflow(client):
    assert _backfill(client, variant="emerging_signals").status_code == 422
    assert _signals(client, variant="weekly_trend_synthesis", signals=[sig("wrong")]).status_code == 422
