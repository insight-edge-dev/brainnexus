"""Mission 46: a platform administrator starts the run of the usage meter (W29) for one named brand of one named client.

/usage is a page of the platform, so nobody else can start it there. The run, its stored-size basis and its approval stay with the
client, both audit chains say who started it, another person decides, and what the suppliers cost stays with the platform."""

from __future__ import annotations

import re
import secrets
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import text

from brain_nexus.agents.central_brain.usage_pipeline import CONFIRMS, measured, share_said
from brain_nexus.media import media_jobs as mj
from brain_nexus.media.rights import Provenance
from brain_nexus.media.store import LocalAssetStore
from brain_nexus.scenarios import inprocess
from brain_nexus.tests import m41ld_support as S
from brain_nexus.tests.m46_second_account import one_person
from brain_nexus.tests.test_m41_lb_cloudinary_store import png

W = S.world("m46us")
ONE, TWO = W.clients
B, B2 = f"{ONE}-one", f"{ONE}-two"
W.tok["whole"] = secrets.token_urlsafe(32)
W.table[W.tok["whole"]] = {"actor_id": f"{ONE}-whole", "roles": ["brand_editor"], "tenant_id": ONE, "human": True}
RUNS, U = "/sandbox/v1/platform/usage/runs", "/sandbox/v1/usage"
MONTH = {"period_start": "2026-10-10T00:00:00.000Z", "period_end": "2026-10-11T00:00:00.000Z"}
BOSS = W.spec("padmin1")["actor_id"]


@pytest.fixture(scope="module")
def c(db, settings, tmp_path_factory):
    from brain_nexus.tests.conftest import TOKEN_TABLE

    with inprocess.build_client(settings, db, {**TOKEN_TABLE, **W.table}) as client:
        S.onboard(client, W)
        store = LocalAssetStore(tmp_path_factory.mktemp("m46us"))
        for brand, w in ((B, 60), (B2, 20)):  # a synthetic picture of each brand, kept and registered the way an upload is
            sha = store.put(ONE, brand, png(f"{brand}-{uuid.uuid4()}", w, w), Provenance(source="synthetic", license_status="SYNTHETIC", synthetic=True),
                            label="stored size").sha256
            mj.register_outputs(db, store, ONE, brand, [sha], actor_id="m46us", actor_human=True, roles=None)
        rate = {"rate_card_id": "rc-m46us", "provider_id": "mock-m46us", "meter": "units", "unit": "unit", "version": 1, "rate_per_unit": "2", "currency": "INR",
                "effective_from": "2026-10-01T00:00:00.000Z", "source": "SYNTHETIC", "source_ref": "fixture", "synthetic": True}
        line = {"provider_id": "mock-m46us", "line_id": "units", "meter": "units", "unit": "unit", "quantity": "50", "outcome": "SUCCEEDED", "task_id": "t-46",
                "source": "SYNTHETIC", "synthetic": True, "occurred_at": "2026-10-10T10:00:00.000Z"}
        for path, body, who in (("rate-cards", rate, f"{B}:editor"), ("records", {**line, "request_id": "own"}, f"{B}:editor"),
                                ("records", {**line, "request_id": "shared"}, "whole")):
            r = client.post(f"{U}/{path}", headers=W.h(who, idem=True), json=body)
            assert r.status_code == 201, r.text
        yield client


def start(c, who: str = "padmin1", **over):
    return c.post(RUNS, headers=W.h(who, idem=True), json={"tenant_id": ONE, "brand_id": B, **MONTH, "basis_from": "stored_size", **over})


def no(r) -> tuple[int, str]:
    return r.status_code, r.json().get("error_code")


def decide(c, aid: str, who: str, decision: str = "approve"):
    a = next(i for i in c.get("/sandbox/v1/approvals", headers=W.h(who)).json()["items"] if i["approval_id"] == aid)
    return c.post(f"/sandbox/v1/approvals/{aid}/decision", headers=W.h(who, idem=True), json={"decision": decision, "asset_hash": a["asset_hash"], "note": "usage"})


def without_costs(c, eid: str, who: str) -> None:
    x = next(i for i in c.get(f"{U}/runs", headers=W.h(who), params={"brand_id": B}).json()["items"] if i["execution_id"] == eid)
    assert (x["total_inr"], x["known_total_inr"], x["shares"], x["allocation_decision"]) == (None, None, [], "ALLOCATED"), who
    for path in (f"/sandbox/v1/brain/executions/{eid}", "/sandbox/v1/approvals"):
        r = c.get(path, headers=W.h(who))
        assert r.status_code == 200 and not re.findall(r" INR(?! conversion)|_inr|rate_per_unit", r.text), (who, path)  # "rate and INR conversion" is the name of a step


def test_the_run_stays_with_the_client_and_both_chains_say_who_started_it(c, db):
    r = start(c)
    assert r.status_code == 202, r.text
    out = r.json()
    assert (out["status"], out["allocation_decision"], out["allocation_basis_from"]) == ("AWAITING_APPROVAL", "ALLOCATED", "stored_size"), out
    assert Decimal(out["total_inr"]) == Decimal("200")  # the administrator of the platform sees what it cost, and the share of the named brand only
    assert [x["brand_id"] for x in out["shares"]] == [B] and 0 < Decimal(out["shares"][0]["share_inr"]) < 100 and B2 not in r.text
    eid = out["execution_id"]
    with db.scoped(ONE, B) as conn:
        assert tuple(conn.execute(text("SELECT tenant_id, brand_id, actor_id FROM brain_executions WHERE execution_id = CAST(:e AS uuid)"), {"e": eid}).one()) == (ONE, B, BOSS)
    for tenant in (ONE, S.OP):
        with db.scoped(tenant) as conn:
            said = conn.execute(text("SELECT event->'envelope'->>'actor_id', event::text FROM audit_log WHERE tenant_id = :t AND event->'envelope'->>'event_type'"
                                     " = 'usage.run.started_by_platform_administrator' AND event::text LIKE :e"), {"t": tenant, "e": f"%{eid}%"}).all()
        assert [a for a, _ in said] == [BOSS] and B in said[0][1] and ONE in said[0][1], tenant
    seen = c.get(f"{U}/runs", headers=W.h("padmin1"), params={"tenant_id": ONE, "brand_id": B}).json()["items"]
    assert next(x for x in seen if x["execution_id"] == eid)["total_inr"] == out["total_inr"]
    for who in (f"{ONE}:approver", f"{B}:editor"):
        without_costs(c, eid, who)
    # the approver of the client reads everything the decision is about before deciding, and that it is not about an amount
    asked = next(i for i in c.get("/sandbox/v1/approvals", headers=W.h(f"{ONE}:approver")).json()["items"] if i["approval_id"] == out["approval_id"])
    record = c.get(f"/sandbox/v1/brain/executions/{eid}", headers=W.h(f"{ONE}:approver")).json()["result"]["payload"]
    card = c.get(f"/sandbox/v1/work/decisions/{out['approval_id']}", headers=W.h(f"{ONE}:approver"))
    assert card.status_code == 200, card.text
    for text_ in (record, str(asked), str(card.json())):
        for said_ in (CONFIRMS, f"brand {B}", "Period: 2026-10-10", "to 2026-10-11", "Counted: units: ", "Shared by the stored size of each brand", " % of what the brands of the client use together; 1 other brand(s)"):
            assert said_ in text_, said_
        assert B2 not in text_ and " INR" not in text_
    assert decide(c, out["approval_id"], f"{ONE}:approver").status_code == 200  # another person, of the client


def test_what_was_counted_is_said_by_measure_and_source_and_a_gap_is_named():
    line = {"meter": "output_tokens", "unit": "token", "source": "PROVIDER_GATEWAY"}
    assert measured([{**line, "quantity": "1200"}, {**line, "quantity": "0.5"}, {**line, "quantity": None}, {**line, "meter": "images", "unit": "image", "source": "SYNTHETIC", "quantity": None}]) == [
        "images: no quantity known (made-up practice figures)", "output tokens: 1200.5 token, 1 of 3 line(s) without a quantity (recorded by the platform when the work was ordered)"]
    assert share_said("b", [{"brand_id": "a", "weight": "1"}, {"brand_id": "b", "weight": "2"}]).startswith("Brand b carries 66.67 % ")
    assert share_said("c", [{"brand_id": "a", "weight": "1"}]) is None and share_said("a", [{"brand_id": "a", "weight": "0"}]) is None and share_said("a", None) is None


def test_a_run_of_the_clients_own_editor_says_no_supplier_cost_either(c):
    r = c.post(f"{U}/runs", headers=W.h("whole", idem=True), json={"brand_id": B, **MONTH, "basis_from": "stored_size"})
    assert r.status_code == 202 and r.json()["total_inr"] is None and r.json()["shares"] == [], r.text
    without_costs(c, r.json()["execution_id"], f"{B}:editor")


def test_the_one_who_started_it_never_decides_also_not_with_an_account_in_the_team(c, admin_engine):
    aid = start(c).json()["approval_id"]
    assert c.post(f"/sandbox/v1/approvals/{aid}/decision", headers=W.h("padmin1", idem=True),
                  json={"decision": "approve", "asset_hash": "a" * 64}).status_code in (403, 404)
    with one_person(admin_engine, BOSS, ONE, W.spec(f"{ONE}:approver")["actor_id"]):
        for decision in ("approve", "reject"):
            assert no(decide(c, aid, f"{ONE}:approver", decision)) == (409, "SELF_APPROVAL")
    assert decide(c, aid, f"{ONE}:approver").status_code == 200


def test_nobody_else_starts_it_and_nothing_else_opens(c):
    assert no(start(c, tenant_id=TWO)) == (404, "NOT_FOUND")  # the brand belongs to another client
    assert no(start(c, brand_id=f"{TWO}-one")) == (404, "NOT_FOUND") and no(start(c, brand_id="nobody")) == (404, "NOT_FOUND")
    assert no(start(c, tenant_id="nobody")) == (404, "NOT_FOUND") and no(start(c, tenant_id=S.OP)) == (404, "NOT_FOUND")
    for who in (f"{B}:editor", f"{ONE}:admin1", f"{ONE}:approver", f"{TWO}-one:editor", "whole", "pbot", f"{B}:viewer"):
        assert start(c, who).status_code == 403, who
    assert c.post(RUNS, headers=W.h("padmin1", idem=True), json=MONTH).status_code == 422  # client and brand are always named
    # what was closed stays closed: the client's own route and the measured sizes of every brand
    q = {"tenant_id": ONE, "brand_id": B}
    assert no(c.post(f"{U}/runs", headers=W.h("padmin1", idem=True), params=q, json={"brand_id": B, **MONTH})) == (403, "CLIENT_READ_ONLY")
    assert no(c.get(f"{U}/basis/stored-size", headers=W.h("padmin1"), params=q)) == (403, "SCOPE_DENIED")


def test_the_same_start_twice_is_one_run(c):
    head, body = W.h("padmin1", idem=True), {"tenant_id": ONE, "brand_id": B, **MONTH}
    one, two = (c.post(RUNS, headers=head, json=body) for _ in range(2))
    assert one.status_code == two.status_code == 202 and one.json()["execution_id"] == two.json()["execution_id"]
