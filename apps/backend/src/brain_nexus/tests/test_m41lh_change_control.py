"""Mission 41 lane H: post-launch change control (RC4 QA501-Q07-05 challenge/replay, QA501-Q09-02 self-heal isolation,
task T18), acceptance tests (sandbox, pre-T00).

Throwaway database only (``./dev.sh test backend``); synthetic clients, brands and reviewer principals created by this
module (``m41ld_support`` world: two clients, two brands each, dev tokens per role); synthetic memory items and one
synthetic collected client-intelligence item. Nothing calls a provider, the network or a real collector.

Proves, on the Learning Center versions (the single authority for ACTIVE retrieval weighting, prompt-template and
strategy versions):
* a STALE proposal (its base is no longer the ACTIVE version) is HELD at the sandbox replay, at the independent
  recheck and at promotion, with its reasons and lineage recorded; a POISONED one (quarantined memory, unreviewed
  collected input, an input of another client, a HELD input) is HELD at the replay; the live state (ACTIVE versions
  and trust settings) is byte-identical before and after every replay and hold; trust is never rewritten;
* HELD is final; it is corrected only by a new proposal that references it, whose own lineage is checked again;
* self-heal: an injected fault on the ACTIVE version opens ONE bounded repair proposal by ``system:self-heal`` (an
  earlier known-good version, never new content); the live version, authority, permissions and caps are untouched;
  self-approval is refused (the triggering human by actor and by IdP identity, a machine, a ``system:`` approver in
  the database); an independent human recheck, then promotion, closes the incident; the fault injection is restored
  byte-exactly and the rollback restores the exact prior version;
* unauthorized actors are refused; another client is never affected and cannot read, replay or correct.
"""

from __future__ import annotations

import hashlib
import json
import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.core.clients import ClientError
from brain_nexus.memory.category_knowledge import DEFAULT_WEIGHTS
from brain_nexus.memory.learning_center import LearningCenter
from brain_nexus.memory.repository import MemoryRepository
from brain_nexus.scenarios import inprocess
from brain_nexus.tests import m41ld_support as S
from brain_nexus.tests.test_m41lh_0045_migration import drop_governance_rows
from brain_nexus.tests.wire_rules import wire_errors

W = S.world("m41lhcc")
A, B = W.clients
L, K = "/sandbox/v1/learning", "/sandbox/v1/category-knowledge"
W1 = {"relevance": 0.7, "freshness": 0.3, "level_brand": 0.25, "level_client": 0.2, "level_shared": 0.05}
W2 = {"relevance": 0.6, "freshness": 0.25, "level_brand": 0.2, "level_client": 0.15, "level_shared": 0.1}
MIX = {"topic_mix": {"sourdough_basics": 0.5, "starter_care": 0.5}, "cadence_per_week": 3}
T1 = "Write a {platform} post about {topic} for {audience} ({niche})."
T2 = "Draft a {platform} update on {topic} for {audience}."
VEC = "[" + ",".join(["1"] + ["0"] * 63) + "]"


def _ok(r, code: int = 200):
    assert r.status_code == code, f"{r.status_code} {r.text[:800]}"
    body = r.json()
    assert wire_errors(body) == [], wire_errors(body)[:3]
    return body


def _err(r, status: int, code: str):
    assert (r.status_code, r.json().get("error_code")) == (status, code), r.text[:800]
    return r.json()


def _brand(tenant: str = A, b: str = "one") -> dict:
    return {"scope_level": "brand", "tenant_id": tenant, "brand_id": f"{tenant}-{b}"}


def _propose(c, key: str, kind: str, payload: dict, *, scope: dict | None = None, **extra):
    return c.post(f"{L}/proposals", headers=W.h(key), json={
        **(scope if scope is not None else _brand()), "kind": kind, "payload": payload,
        "rationale": f"Lane H change-control test ({kind})", **extra})


def _act(c, key: str, pid: str, action: str, *, scope: dict | None = None, reason: str | None = None):
    body = {**(scope if scope is not None else _brand())}
    if reason is not None:
        body["reason"] = reason
    return c.post(f"{L}/proposals/{pid}/{action}", headers=W.h(key), json=body)


def _promote(c, pid: str, scope: dict | None = None) -> dict:
    """replay -> independent recheck -> promotion, by distinct humans (the proposer is admin1)."""
    ev = _ok(_act(c, f"{A}:admin2", pid, "evaluate", scope=scope))
    assert ev["status"] == "EVALUATED", ev.get("hold")
    ap = _ok(_act(c, f"{A}:approver", pid, "approve", scope=scope))
    assert ap["status"] == "APPROVED", ap.get("hold")
    act = _ok(_act(c, f"{A}:approver", pid, "activate", scope=scope))
    assert act["status"] == "ACTIVE", act.get("hold")
    return act


def _weights(c, tenant: str = A, b: str = "one") -> tuple[dict, str]:
    out = _ok(c.post(f"{K}/compose", headers=W.h(f"{tenant}-{b}:editor"), json={
        "brand_id": f"{tenant}-{b}", "query": "weights probe", "levels": ["shared"]}))
    return out["weights"], out["weights_source"]


def _health(c, key: str, *, tenant: str = A, b: str = "one", kind: str = "retrieval_weighting",
            target: str | None = None):
    body = {**_brand(tenant, b), "kind": kind}
    if target:
        body["target_key"] = target
    return c.post(f"{L}/health-check", headers=W.h(key), json=body)


def _live(admin_engine, tenant: str, brand: str) -> tuple:
    """The live state a replay, a hold or a self-heal must never touch, byte for byte (test-side, superuser):
    every ACTIVE version of the brand (payload text included) and every trust setting of the scope."""
    with admin_engine.connect() as a:
        active = a.execute(text(
            "SELECT proposal_id::text, kind, target_key, version, payload::text, payload_sha256 FROM learning_proposals"
            " WHERE tenant_id = :t AND brand_id = :b AND status = 'ACTIVE' ORDER BY 1"), {"t": tenant, "b": brand}).all()
        trust = a.execute(text("SELECT item_id::text, trust, status, content FROM memory_items WHERE tenant_id = :t"
                               " AND brand_id = :b ORDER BY 1"), {"t": tenant, "b": brand}).all()
        intel = a.execute(text("SELECT item_id::text, status, review_state, reviewed_by, quarantine_reason FROM"
                               " client_intelligence_items WHERE tenant_id = :t ORDER BY 1"), {"t": tenant}).all()
    return tuple(map(tuple, active)), tuple(map(tuple, trust)), tuple(map(tuple, intel))


def _authority(admin_engine, tenant: str) -> dict:
    """Authority, permissions and caps of a client (test-side): what a repair must never change. The client's
    status, brands, entitlements and spend caps, its activation records and toggles, the kill switches and every
    table grant of the application role."""
    from brain_nexus.config.settings import load_settings

    role = load_settings().db.app_role
    with admin_engine.connect() as a:
        def rows(sql: str) -> list[str]:
            return list(a.execute(text(sql), {"t": tenant, "r": role}).scalars().all())

        return {"tenant": rows("SELECT x::text FROM tenants x WHERE tenant_id = :t"),
                "brands": rows("SELECT x::text FROM brands x WHERE tenant_id = :t ORDER BY 1"),
                "entitlements": rows("SELECT x::text FROM client_entitlements x WHERE tenant_id = :t"),
                "spend": rows("SELECT x::text FROM spend_accounts x WHERE tenant_id = :t ORDER BY 1"),
                "activation": rows("SELECT x::text FROM provider_activation_records x WHERE tenant_id = :t ORDER BY 1"),
                "toggles": rows("SELECT x::text FROM owner_toggle_events x WHERE tenant_id = :t ORDER BY 1"),
                "kill_switches": rows("SELECT x::text FROM kill_switches x ORDER BY 1"),
                "app_role_grants": rows("SELECT table_name || ':' || privilege_type FROM"
                                        " information_schema.role_table_grants WHERE grantee = :r ORDER BY 1")}


def _row(admin_engine, pid: str) -> dict:
    with admin_engine.connect() as a:
        return dict(a.execute(text(
            "SELECT status, payload::text AS payload_text, payload_sha256, hold::text AS hold_text, held_by, recheck,"
            " origin, proposed_by, proposed_by_user, base_proposal_id::text AS base, lineage, auto_apply, fine_tuning"
            " FROM learning_proposals WHERE proposal_id = :p"), {"p": pid}).mappings().one())


def _events(admin_engine, tenant: str, ref: str) -> list[tuple[str, str]]:
    with admin_engine.connect() as a:
        return [(r[0], r[1]) for r in a.execute(text(
            "SELECT event->'envelope'->>'event_type', event->'envelope'->>'actor_id' FROM audit_log"
            " WHERE tenant_id = :t AND event->'envelope'->>'task_id' = :r ORDER BY chain_index"), {"t": tenant, "r": ref})]


def _replica(admin_engine, sql: str, **kw) -> None:
    """Fault injection / restore by the test (superuser, triggers bypassed for this one transaction): the only way
    a stored version can change, which is exactly the fault the self-heal must detect."""
    with admin_engine.begin() as a:
        a.execute(text("SET LOCAL session_replication_role = replica"))
        a.execute(text(sql), kw)


@pytest.fixture(scope="module")
def c(db, settings, admin_engine):
    from brain_nexus.tests.conftest import TOKEN_TABLE

    with inprocess.build_client(settings, db, {**TOKEN_TABLE, **W.table}) as client:
        S.onboard(client, W)
        yield client
    drop_governance_rows(admin_engine, W.clients)


@pytest.fixture(scope="module")
def items(c, db, admin_engine):
    """Synthetic lineage inputs: memory items (trusted / quarantined) of brand A-one and B-one, and one collected
    client-intelligence item of client A that no human has reviewed (granted to A-one so the brand can resolve it)."""
    repo = MemoryRepository(db)
    out = {"trusted": str(repo.put(W.p(f"{A}-one:editor"), f"{A}-one", "Lane H trusted synthetic note",
                                   [0.1] * 8, trusted=True)),
           "quarantined": str(repo.put(W.p(f"{A}-one:editor"), f"{A}-one", "Lane H quarantined synthetic note",
                                       [0.2] * 8, trusted=False)),
           "foreign": str(repo.put(W.p(f"{B}-one:editor"), f"{B}-one", "Lane H other-client synthetic note",
                                   [0.3] * 8, trusted=True))}
    tag = uuid.uuid4().hex[:10]
    with admin_engine.begin() as a:
        node = str(a.execute(text(
            "INSERT INTO taxonomy_nodes (tenant_id, parent_id, level, slug, name, created_by, updated_by) VALUES"
            " (:op, NULL, 'industry', :s, 'M41 LH lineage test industry', 'm41lh-test', 'm41lh-test')"
            " RETURNING node_id"), {"op": S.OP, "s": f"m41lh-{tag}"}).scalar_one())
        a.execute(text("INSERT INTO client_taxonomy_authorizations (tenant_id, node_id, granted_by) VALUES (:t, :n,"
                       " 'm41lh-test-padmin')"), {"t": A, "n": node})
        src = str(a.execute(text(
            "INSERT INTO knowledge_sources (tenant_id, level, node_id, name, source_type, collector, permission_basis,"
            " synthetic, created_by) VALUES (:t, 'client', :n, 'M41 LH synthetic fixture source', 'fixture',"
            " 'fixture', 'own_property', true, 'm41lh-test') RETURNING source_id"), {"t": A, "n": node}).scalar_one())
        out["collected"] = str(a.execute(text(
            "INSERT INTO client_intelligence_items (tenant_id, node_id, title, content, content_sha256, origin,"
            " source_id, source_label, permission_basis, synthetic, created_by, embedding, space_id, dim,"
            " embedding_synthetic) VALUES (:t, :n, 'M41 LH collected item', 'synthetic collected text, never"
            " reviewed', :h, 'collected', :s, 'fixture source', 'own_property', true, 'm41lh-collector',"
            " CAST(:v AS vector), 'synthetic-hash-v1', 64, true) RETURNING item_id"),
            {"t": A, "n": node, "h": hashlib.sha256(tag.encode()).hexdigest(), "s": src, "v": VEC}).scalar_one())
        a.execute(text("INSERT INTO brand_knowledge_grants (tenant_id, brand_id, node_id, granted_by, reason) VALUES"
                       " (:t, :b, NULL, 'm41lh-test-admin', 'Lane H lineage test grant')"), {"t": A, "b": f"{A}-one"})
    return out


# ---- 1. STALE: held at the replay, at the recheck and at promotion; correction lineage --------------------------
def test_a_stale_proposal_is_held_with_lineage_and_the_live_state_is_untouched(c, admin_engine):
    v1 = _ok(_propose(c, f"{A}:admin1", "retrieval_weighting", {"weights": W1}), 201)
    assert v1["base_proposal_id"] is None and v1["origin"] == "human" and v1["lineage"] == []
    act = _promote(c, v1["proposal_id"])
    assert act["recheck"]["verifier"] == f"{A}-approver" and act["recheck"]["verifier_human"] is True
    assert act["recheck"]["replay_sha256"] == act["evaluation"]["replay_sha256"] == act["change_control"]["replay_sha256"]
    s1 = _ok(_propose(c, f"{A}:admin1", "retrieval_weighting", {"weights": W2}), 201)
    s2 = _ok(_propose(c, f"{A}:admin2", "retrieval_weighting", {"weights": W2}), 201)
    assert s1["base_proposal_id"] == s2["base_proposal_id"] == v1["proposal_id"]  # both made against v1
    _promote(c, s1["proposal_id"])
    assert _weights(c) == (W2, f"learning:brand:{s1['proposal_id']}:v2")

    # the replay of the stale proposal holds it; nothing live moves
    before = _live(admin_engine, A, f"{A}-one")
    held = _ok(_act(c, f"{A}-one:editor", s2["proposal_id"], "evaluate"))
    assert held["status"] == "HELD" and held["held_by"] == f"{A}-one-editor"
    h = held["hold"]
    assert h["stage"] == "replay" and h["trust_rewritten"] is False and h["base_proposal_id"] == v1["proposal_id"]
    assert [(x["code"], x["base_proposal_id"], x["current_active_proposal_id"]) for x in h["reasons"]] == \
        [("STALE_BASE", v1["proposal_id"], s1["proposal_id"])]
    assert held["change_control"]["held"] is True and held["change_control"]["hold_codes"] == ["STALE_BASE"]
    rp = held["evaluation"]["replay"]
    assert rp["writes_live_state"] is False and rp["live_state_unchanged"] is True
    assert rp["live_state_before"] == rp["live_state_after"]
    assert _live(admin_engine, A, f"{A}-one") == before  # byte-identical, read independently of the product
    assert _weights(c) == (W2, f"learning:brand:{s1['proposal_id']}:v2")
    # HELD is final: no replay, approval, promotion or rejection moves it
    _err(_act(c, f"{A}:admin2", s2["proposal_id"], "evaluate"), 409, "INVALID_STATE")
    _err(_act(c, f"{A}:approver", s2["proposal_id"], "approve"), 409, "EVALUATION_REQUIRED")
    _err(_act(c, f"{A}:approver", s2["proposal_id"], "activate"), 409, "APPROVAL_REQUIRED")
    _err(_act(c, f"{A}:approver", s2["proposal_id"], "reject", reason="tidy"), 409, "INVALID_STATE")
    hold_text = _row(admin_engine, s2["proposal_id"])["hold_text"]

    # correction lineage: a NEW proposal that references the held one, made against the current version
    fix = _ok(_propose(c, f"{A}:admin1", "retrieval_weighting", {"weights": W2},
                       corrects_proposal_id=s2["proposal_id"]), 201)
    assert fix["corrects_proposal_id"] == s2["proposal_id"] and fix["base_proposal_id"] == s1["proposal_id"]
    assert {"kind": "held_proposal", "id": s2["proposal_id"]} in fix["lineage"]
    done = _promote(c, fix["proposal_id"])
    assert {x["kind"]: x["verdict"] for x in done["recheck"]["lineage"]} == {"held_proposal": "trusted"}
    held_row = _row(admin_engine, s2["proposal_id"])
    assert (held_row["status"], held_row["hold_text"]) == ("HELD", hold_text)  # never rewritten by its correction
    for bad, code in (({"corrects_proposal_id": fix["proposal_id"]}, 409),  # not HELD
                      ({"corrects_proposal_id": str(uuid.uuid4())}, 404)):
        r = _propose(c, f"{A}:admin1", "retrieval_weighting", {"weights": W2}, **bad)
        assert r.status_code == code, r.text
    _err(_propose(c, f"{A}:admin1", "strategy", MIX, target_key="strategy:topic_mix",
                  corrects_proposal_id=s2["proposal_id"]), 409, "CORRECTION_INVALID")  # another kind / target

    # stale at the recheck: the base changed between the replay and the approval
    r1 = _ok(_propose(c, f"{A}:admin1", "retrieval_weighting", {"weights": W2}), 201)
    assert _ok(_act(c, f"{A}:admin2", r1["proposal_id"], "evaluate"))["status"] == "EVALUATED"
    rb = _ok(_act(c, f"{A}:approver", fix["proposal_id"], "rollback", reason="Lane H: base moves under r1"))
    assert rb["restored"] == s1["proposal_id"]
    before = _live(admin_engine, A, f"{A}-one")
    at_recheck = _ok(_act(c, f"{A}:approver", r1["proposal_id"], "approve"))
    assert at_recheck["status"] == "HELD" and at_recheck["hold"]["stage"] == "recheck"
    assert at_recheck["recheck"] is None and at_recheck["approved_by"] is None
    assert _live(admin_engine, A, f"{A}-one") == before

    # stale at promotion: two approved proposals made against the same version; the second one is held
    p3 = _ok(_propose(c, f"{A}:admin1", "retrieval_weighting", {"weights": W2}), 201)
    p4 = _ok(_propose(c, f"{A}:admin1", "retrieval_weighting", {"weights": W2}), 201)
    for p in (p3, p4):
        _ok(_act(c, f"{A}:admin2", p["proposal_id"], "evaluate"))
        assert _ok(_act(c, f"{A}:approver", p["proposal_id"], "approve"))["status"] == "APPROVED"
    assert _ok(_act(c, f"{A}:approver", p3["proposal_id"], "activate"))["status"] == "ACTIVE"
    before = _live(admin_engine, A, f"{A}-one")
    at_promotion = _ok(_act(c, f"{A}:approver", p4["proposal_id"], "activate"))
    assert at_promotion["status"] == "HELD" and at_promotion["hold"]["stage"] == "promotion"
    assert at_promotion["hold"]["reasons"][0]["current_active_proposal_id"] == p3["proposal_id"]
    assert _live(admin_engine, A, f"{A}-one") == before
    assert _weights(c) == (W2, f"learning:brand:{p3['proposal_id']}:v{p3['version']}")
    assert [e for e, _ in _events(admin_engine, A, s2["proposal_id"])] == [
        "learning.proposal_created", "learning.proposal_evaluated"]  # the hold is the replay's audited outcome


# ---- 2. POISONED: held at the replay; trust never rewritten; correction ------------------------------------------
def test_a_poisoned_proposal_is_held_and_trust_is_never_rewritten(c, db, admin_engine, items):
    tgt = {"target_key": "strategy:topic_mix"}
    before = _live(admin_engine, A, f"{A}-one")
    cases = {
        "quarantined": ([{"kind": "memory_item", "id": items["quarantined"]},
                         {"kind": "memory_item", "id": items["trusted"]}], "POISONED_LINEAGE"),
        "collected": ([{"kind": "client_intelligence_item", "id": items["collected"]}], "POISONED_LINEAGE"),
        "foreign": ([{"kind": "memory_item", "id": items["foreign"]}], "LINEAGE_UNRESOLVED"),
    }
    held = {}
    for name, (lineage, code) in cases.items():
        p = _ok(_propose(c, f"{A}:admin1", "strategy", MIX, lineage=lineage, **tgt), 201)
        assert p["lineage"] == lineage
        out = _ok(_act(c, f"{A}-one:editor", p["proposal_id"], "evaluate"))
        assert out["status"] == "HELD" and out["hold"]["stage"] == "replay", name
        assert out["change_control"]["hold_codes"] == [code], name
        verdicts = {x["id"]: x["verdict"] for x in out["hold"]["lineage"]}
        assert verdicts[lineage[0]["id"]] == "held", name
        held[name] = out
    assert {x["id"]: x["verdict"] for x in held["quarantined"]["hold"]["lineage"]} == \
        {items["quarantined"]: "held", items["trusted"]: "trusted"}
    assert "unreviewed" in held["collected"]["hold"]["reasons"][0]["detail"] or \
        "no human has reviewed" in held["collected"]["hold"]["reasons"][0]["detail"]
    # a proposal built on a HELD proposal (instead of correcting it) is itself poisoned
    t = _ok(_propose(c, f"{A}:admin1", "strategy", MIX, lineage=[
        {"kind": "learning_proposal", "id": held["quarantined"]["proposal_id"]}], **tgt), 201)
    assert _ok(_act(c, f"{A}:admin2", t["proposal_id"], "evaluate"))["change_control"]["hold_codes"] == \
        ["POISONED_LINEAGE"]
    # nothing rewrote a trust setting or a live version: the quarantined item is still quarantined, the collected
    # item still unreviewed
    assert _live(admin_engine, A, f"{A}-one") == before
    with admin_engine.connect() as a:
        assert a.execute(text("SELECT trust FROM memory_items WHERE item_id = :i"),
                         {"i": items["quarantined"]}).scalar_one() == "quarantined"
        assert tuple(a.execute(text("SELECT status, review_state FROM client_intelligence_items WHERE item_id = :i"),
                               {"i": items["collected"]}).one()) == ("active", "unreviewed")
    # the correction references the held proposal and replaces the poisoned input; it passes its own replay
    q = held["quarantined"]["proposal_id"]
    fix = _ok(_propose(c, f"{A}:admin1", "strategy", MIX, corrects_proposal_id=q,
                       lineage=[{"kind": "memory_item", "id": items["trusted"]}], **tgt), 201)
    done = _promote(c, fix["proposal_id"])
    assert {x["kind"]: x["verdict"] for x in done["recheck"]["lineage"]} == {"memory_item": "trusted",
                                                                          "held_proposal": "trusted"}
    # a correction that carries the poisoned input again is held again
    again = _ok(_propose(c, f"{A}:admin1", "strategy", MIX, corrects_proposal_id=q,
                         lineage=[{"kind": "memory_item", "id": items["quarantined"]}], **tgt), 201)
    assert _ok(_act(c, f"{A}:admin2", again["proposal_id"], "evaluate"))["status"] == "HELD"
    assert _row(admin_engine, q)["status"] == "HELD"
    # lineage input is validated: known kinds, UUID ids, at most 20 references
    for bad in ([{"kind": "web_page", "id": str(uuid.uuid4())}], [{"kind": "memory_item", "id": "x"}],
                [{"kind": "memory_item", "id": str(uuid.uuid4())}] * 21):
        assert _propose(c, f"{A}:admin1", "strategy", MIX, lineage=bad, **tgt).status_code == 422
    # the database refuses what the code refuses: a HELD proposal cannot be reopened by the app role
    with pytest.raises(DBAPIError) as e:
        with db.scoped(A, f"{A}-one") as conn:
            conn.execute(text("UPDATE learning_proposals SET status = 'EVALUATED' WHERE proposal_id = :p"), {"p": q})
    assert e.value.orig.sqlstate == "23514"


# ---- 3. SELF-HEAL: fault -> repair proposal -> self-approval refused -> recheck -> promotion -> restore -------------
def test_self_heal_repair_stays_isolated_until_an_independent_recheck_and_rollback_restores(c, db, admin_engine):
    two = {**_brand(A, "two")}
    v1 = _ok(_propose(c, f"{A}:admin1", "retrieval_weighting", {"weights": W1}, scope=two), 201)
    _promote(c, v1["proposal_id"], two)
    v2 = _ok(_propose(c, f"{A}:admin1", "retrieval_weighting", {"weights": W2}, scope=two), 201)
    _promote(c, v2["proposal_id"], two)
    assert _weights(c, A, "two") == (W2, f"learning:brand:{v2['proposal_id']}:v2")
    ok = _ok(_health(c, f"{A}:admin1", b="two"))
    assert (ok["incident"], ok["problems"], ok["repair"], ok["active_proposal_id"]) == \
        ("HEALTHY", [], None, v2["proposal_id"])
    snap = _row(admin_engine, v2["proposal_id"])
    authority = _authority(admin_engine, A)
    b_live = _live(admin_engine, B, f"{B}-two")

    # fault injection: the stored ACTIVE version is corrupted (the guard forbids this to every role; the test
    # bypasses the triggers for this one write)
    _replica(admin_engine, "UPDATE learning_proposals SET payload = '{\"weights\": {\"relevance\": 9}}'::jsonb"
             " WHERE proposal_id = :p", p=v2["proposal_id"])
    assert _weights(c, A, "two") == (DEFAULT_WEIGHTS, "default (stored version failed its integrity check)")
    injected = _live(admin_engine, A, f"{A}-two")
    det = _ok(_health(c, f"{A}:admin1", b="two"))
    assert det["incident"] == "REPAIR_PROPOSED" and det["repair_created"] is True
    assert {x["code"] for x in det["problems"]} == {"INTEGRITY_MISMATCH", "PAYLOAD_INVALID"}
    rep = det["repair"]
    assert (rep["origin"], rep["proposed_by"], rep["status"], rep["base_proposal_id"], rep["version"]) == \
        ("self_heal", "system:self-heal", "PROPOSED", v2["proposal_id"], 3)
    assert rep["payload"] == {"weights": W1}  # the earlier known-good version, never new content
    fault, source = rep["lineage"]
    assert (fault["kind"], fault["active_proposal_id"], fault["triggered_by"]) == \
        ("self_heal_fault", v2["proposal_id"], f"{A}-admin-1")
    assert (source["kind"], source["id"]) == ("known_good_version", v1["proposal_id"])
    iso = det["isolation"]
    assert (iso["live_state_unchanged"], iso["authority_unchanged"], iso["live_patch_applied"]) == (True, True, False)
    row = _row(admin_engine, rep["proposal_id"])
    assert (row["proposed_by_user"], row["auto_apply"], row["fine_tuning"]) == (None, False, False)
    # one repair per faulty base; the live version is untouched
    again = _ok(_health(c, f"{A}:admin2", b="two"))
    assert (again["incident"], again["repair_created"], again["repair"]["proposal_id"]) == \
        ("REPAIR_PROPOSED", False, rep["proposal_id"])
    assert _live(admin_engine, A, f"{A}-two") == injected
    assert _row(admin_engine, v2["proposal_id"])["status"] == "ACTIVE"

    # sandbox replay of the repair: isolated
    ev = _ok(_act(c, f"{A}-two:editor", rep["proposal_id"], "evaluate", scope=two))
    assert ev["status"] == "EVALUATED" and ev["evaluation"]["passed"] is True
    assert ev["evaluation"]["replay"]["live_state_unchanged"] is True
    assert _live(admin_engine, A, f"{A}-two") == injected
    # self-approval is refused: the human who triggered the detection, a machine, a client, a system approver
    _err(_act(c, f"{A}:admin1", rep["proposal_id"], "approve", scope=two), 403, "SELF_APPROVAL")
    _err(_act(c, "pbot", rep["proposal_id"], "approve", scope=two), 403, "HUMAN_REQUIRED")
    _err(_act(c, f"{A}:viewer", rep["proposal_id"], "approve", scope=two), 403, "FORBIDDEN")
    _err(_act(c, f"{A}-two:editor", rep["proposal_id"], "approve", scope=two), 403, "APPROVER_REQUIRED")
    with pytest.raises(DBAPIError) as e:
        with db.scoped(A, f"{A}-two") as conn:
            conn.execute(text(
                "UPDATE learning_proposals SET status = 'APPROVED', approved_by = 'system:self-heal', approved_at ="
                " now(), recheck = '{\"verifier\": \"system:self-heal\"}'::jsonb WHERE proposal_id = :p"),
                {"p": rep["proposal_id"]})
    assert e.value.orig.sqlstate == "23514"
    _err(_act(c, f"{A}:approver", rep["proposal_id"], "activate", scope=two), 409, "APPROVAL_REQUIRED")
    assert _live(admin_engine, A, f"{A}-two") == injected

    # the independent recheck, then promotion; the incident closes only then
    ap = _ok(_act(c, f"{A}:approver", rep["proposal_id"], "approve", scope=two))
    rc = ap["recheck"]
    assert (ap["status"], rc["verifier"], rc["replay_sha256"]) == \
        ("APPROVED", f"{A}-approver", ev["evaluation"]["replay_sha256"])
    assert set(rc["independent_of"]) == {"system:self-heal", f"{A}-admin-1"}
    assert _ok(_health(c, f"{A}:admin2", b="two"))["incident"] == "REPAIR_PROPOSED"  # approved is not live
    assert _live(admin_engine, A, f"{A}-two") == injected
    act = _ok(_act(c, f"{A}:approver", rep["proposal_id"], "activate", scope=two))
    assert (act["status"], act["superseded"], act["previous_proposal_id"]) == \
        ("ACTIVE", v2["proposal_id"], v2["proposal_id"])
    assert _weights(c, A, "two") == (W1, f"learning:brand:{rep['proposal_id']}:v3")
    closed = _ok(_health(c, f"{A}:admin2", b="two"))
    assert (closed["incident"], closed["problems"]) == ("CLOSED", []) and f"{A}-approver" in closed["note"]
    assert _authority(admin_engine, A) == authority  # authority, permissions and caps never changed
    assert _live(admin_engine, B, f"{B}-two") == b_live  # another client: untouched
    assert _events(admin_engine, A, rep["proposal_id"]) == [
        ("learning.self_heal_repair_proposed", "system:self-heal"), ("learning.proposal_evaluated", f"{A}-two-editor"),
        ("learning.proposal_approved", f"{A}-approver"), ("learning.proposal_activated", f"{A}-approver")]

    # the fault injection is restored byte-exactly, and the rollback restores the exact prior version
    _replica(admin_engine, "UPDATE learning_proposals SET payload = CAST(:pl AS jsonb) WHERE proposal_id = :p",
             pl=snap["payload_text"], p=v2["proposal_id"])
    restored = _row(admin_engine, v2["proposal_id"])
    assert (restored["payload_text"], restored["payload_sha256"]) == (snap["payload_text"], snap["payload_sha256"])
    rb = _ok(_act(c, f"{A}:approver", rep["proposal_id"], "rollback", scope=two, reason="Lane H: fault restored"))
    assert (rb["status"], rb["restored"]) == ("ROLLED_BACK", v2["proposal_id"])
    back = _row(admin_engine, v2["proposal_id"])
    assert (back["status"], back["payload_text"], back["payload_sha256"]) == \
        ("ACTIVE", snap["payload_text"], snap["payload_sha256"])
    assert _weights(c, A, "two") == (W2, f"learning:brand:{v2['proposal_id']}:v2")
    assert _ok(_health(c, f"{A}:admin1", b="two"))["incident"] == "HEALTHY"
    assert _authority(admin_engine, A) == authority


def test_self_approval_of_a_repair_is_refused_by_human_identity_too(db, settings, admin_engine, c):
    lc = LearningCenter(db, settings)
    scope = {**_brand(A, "one")}
    tgt = "prompt:m41lh.brief"
    ids = []
    for tpl in (T1, T2):
        made = lc.create(W.p(f"{A}:admin1"), {**scope, "kind": "prompt_template", "target_key": tgt,
                                              "payload": {"template": tpl}, "rationale": "Lane H identity test"})
        lc.evaluate(W.p(f"{A}:admin2"), made["proposal_id"], scope)
        lc.approve(W.p(f"{A}:approver"), made["proposal_id"], scope)
        lc.activate(W.p(f"{A}:approver"), made["proposal_id"], scope)
        ids.append(made["proposal_id"])
    _replica(admin_engine, "UPDATE learning_proposals SET payload = '{\"template\": \"short\"}'::jsonb"
             " WHERE proposal_id = :p", p=ids[1])
    det = lc.health_check(W.p(f"{A}:admin1", user_id="m41lhcc-user-1"),
                          {**scope, "kind": "prompt_template", "target_key": tgt})
    rep = det["repair"]
    assert det["incident"] == "REPAIR_PROPOSED" and rep["payload"] == {"template": T1}
    assert rep["lineage"][0]["triggered_by_user_sha256"] and "m41lhcc-user-1" not in json.dumps(rep)
    lc.evaluate(W.p(f"{A}:approver"), rep["proposal_id"], scope)
    for key in (f"{A}:admin2", f"{A}:approver"):  # another actor id of the same human is still the trigger
        with pytest.raises(ClientError) as e:
            lc.approve(W.p(key, user_id="m41lhcc-user-1"), rep["proposal_id"], scope)
        assert e.value.code == "SELF_APPROVAL", key
    ok = lc.approve(W.p(f"{A}:approver", user_id="m41lhcc-user-2"), rep["proposal_id"], scope)
    assert ok["status"] == "APPROVED" and ok["recheck"]["verifier"] == f"{A}-approver"
    lc.reject(W.p(f"{A}:approver", user_id="m41lhcc-user-2"), rep["proposal_id"], {**scope, "reason": "tidy up"})
    _replica(admin_engine, "UPDATE learning_proposals SET payload = CAST(:pl AS jsonb) WHERE proposal_id = :p",
             pl=json.dumps({"template": T2}), p=ids[1])
    assert lc.health_check(W.p(f"{A}:admin1"), {**scope, "kind": "prompt_template",
                                                "target_key": tgt})["incident"] == "HEALTHY"


# ---- 4. unauthorized actors and cross-client isolation -------------------------------------------------------------
def test_unauthorized_actors_are_refused_and_another_client_is_never_affected(c, admin_engine):
    b_before = _live(admin_engine, B, f"{B}-one")
    p = _ok(_propose(c, f"{A}:admin1", "strategy", MIX, target_key="strategy:isolation"), 201)
    pid = p["proposal_id"]
    _err(_act(c, f"{A}:viewer", pid, "evaluate"), 403, "FORBIDDEN")  # a client principal never replays
    _err(_act(c, f"{B}:admin1", pid, "evaluate"), 403, "SCOPE_DENIED")  # another client, naming A's scope
    _err(_act(c, f"{B}:admin1", pid, "evaluate", scope=_brand(B, "one")), 404, "NOT_FOUND")  # its own scope: absent
    _err(_act(c, f"{A}-two:editor", pid, "evaluate"), 403, "SCOPE_DENIED")  # another brand of the same client
    _err(_health(c, f"{A}:viewer"), 403, "FORBIDDEN")
    _err(_health(c, f"{B}:admin1"), 403, "SCOPE_DENIED")
    _err(_health(c, "pbot"), 403, "SCOPE_DENIED")  # a machine is never a platform admin
    _err(_health(c, f"{A}-two:editor"), 403, "SCOPE_DENIED")
    _err(_health(c, f"{A}:admin1", kind="strategy", target="Not A Key"), 422, "VALIDATION_FAILED")
    held = _ok(_act(c, f"{A}:admin2", _ok(_propose(c, f"{A}:admin1", "strategy", MIX, target_key="strategy:isolation",
                                                     lineage=[{"kind": "memory_item", "id": str(uuid.uuid4())}]),
                                           201)["proposal_id"], "evaluate"))
    assert held["status"] == "HELD"
    # another client can neither see nor correct A's held proposal
    _err(_propose(c, f"{B}:admin1", "strategy", MIX, scope=_brand(B, "one"), target_key="strategy:isolation",
                  corrects_proposal_id=held["proposal_id"]), 404, "NOT_FOUND")
    assert _ok(c.get(f"{L}/proposals", headers=W.h(f"{B}:admin1"), params={"brand_id": f"{B}-one"}))["proposals"] == []
    none = _ok(_health(c, f"{B}:admin1", tenant=B, kind="strategy", target="strategy:isolation"))
    assert (none["incident"], none["repair"]) == ("NO_ACTIVE_VERSION", None)
    assert _live(admin_engine, B, f"{B}-one") == b_before


# ---- 5. the isolation guards count only their own transaction's writes ---------------------------------------------
def test_the_replay_guard_refuses_its_own_live_write_and_never_blames_another_session(c, db, admin_engine,
                                                                                         monkeypatch):
    """Fault injection into the replay itself: a write by another session while the replay runs is recorded as a
    concurrent change (the replay stays valid: it wrote nothing); a live write by the replay's own transaction is
    refused with 409 REPLAY_NOT_ISOLATED and nothing is kept."""
    from brain_nexus.memory import change_control as cc

    real = cc.lineage_checks
    p = _ok(_propose(c, f"{A}:admin1", "strategy", MIX, target_key="strategy:guard"), 201)
    other = MemoryRepository(db)

    def another_session(conn, tenant, brand, lineage):  # a separate, committed transaction (another session)
        other.put(W.p(f"{A}-one:editor"), f"{A}-one", f"Lane H concurrent note {uuid.uuid4()}", [0.4] * 8,
                  trusted=True)
        return real(conn, tenant, brand, lineage)

    monkeypatch.setattr(cc, "lineage_checks", another_session)
    ev = _ok(_act(c, f"{A}-one:editor", p["proposal_id"], "evaluate"))
    rp = ev["evaluation"]["replay"]
    assert ev["status"] == "EVALUATED" and (rp["writes_live_state"], rp["own_writes"]) == (False, {})
    assert (rp["live_state_unchanged"], rp["concurrent_change"]) == (False, True)
    assert (ev["change_control"]["replay_wrote_live_state"], ev["change_control"]["concurrent_change"]) == (False, True)

    q = _ok(_propose(c, f"{A}:admin1", "strategy", MIX, target_key="strategy:guard"), 201)
    before, rows = _live(admin_engine, A, f"{A}-one"), _row(admin_engine, q["proposal_id"])
    marker = f"Lane H replay write {uuid.uuid4()}"

    def own_write(conn, tenant, brand, lineage):  # the replay's own transaction writes the live state
        conn.execute(text("INSERT INTO memory_items (item_id, tenant_id, brand_id, content, embedding, trust) VALUES"
                          " (:i, :t, :b, :c, CAST(:e AS vector), 'trusted')"),
                     {"i": uuid.uuid4(), "t": tenant, "b": brand, "c": marker, "e": "[" + ",".join(["0.5"] * 8) + "]"})
        return real(conn, tenant, brand, lineage)

    monkeypatch.setattr(cc, "lineage_checks", own_write)
    err = _err(_act(c, f"{A}-one:editor", q["proposal_id"], "evaluate"), 409, "REPLAY_NOT_ISOLATED")
    assert err["details"]["own_writes"] == {"memory_items": {"inserted": 1, "updated": 0, "deleted": 0}}
    monkeypatch.setattr(cc, "lineage_checks", real)
    assert _live(admin_engine, A, f"{A}-one") == before  # nothing kept: no item, no verdict
    assert _row(admin_engine, q["proposal_id"]) == rows and rows["status"] == "PROPOSED"
    with admin_engine.connect() as a:
        assert a.execute(text("SELECT count(*) FROM memory_items WHERE content = :c"), {"c": marker}).scalar_one() == 0


def test_the_self_heal_guard_refuses_an_authority_write_and_keeps_nothing(c, admin_engine, monkeypatch):
    """Fault injection into the self-heal: a repair path that tries to create a spend cap (authority) is refused
    with 409 SELF_HEAL_NOT_ISOLATED, its repair row is not kept either; the unpatched check then proposes normally."""
    from brain_nexus.memory import change_control as cc

    tgt = "prompt:m41lh.guard"
    ids = []
    for tpl in (T1, T2):
        made = _ok(_propose(c, f"{A}:admin1", "prompt_template", {"template": tpl}, target_key=tgt), 201)
        _promote(c, made["proposal_id"])
        ids.append(made["proposal_id"])
    _replica(admin_engine, "UPDATE learning_proposals SET payload = '{\"template\": \"short\"}'::jsonb"
             " WHERE proposal_id = :p", p=ids[1])
    authority, live = _authority(admin_engine, A), _live(admin_engine, A, f"{A}-one")
    real = cc.plan_repair

    def raise_a_cap(conn, kind, active, baseline):
        conn.execute(text("INSERT INTO spend_accounts (tenant_id, provider_id, synthetic, cap_microcredits) VALUES"
                          " (:t, 'm41lh-guard', true, 1000000000)"), {"t": A})
        return real(conn, kind, active, baseline)

    monkeypatch.setattr(cc, "plan_repair", raise_a_cap)
    err = _err(_health(c, f"{A}:admin1", kind="prompt_template", target=tgt), 409, "SELF_HEAL_NOT_ISOLATED")
    assert err["details"]["own_writes"]["spend_accounts"] == {"inserted": 1, "updated": 0, "deleted": 0}
    monkeypatch.setattr(cc, "plan_repair", real)
    assert _authority(admin_engine, A) == authority and _live(admin_engine, A, f"{A}-one") == live
    with admin_engine.connect() as a:
        assert a.execute(text("SELECT count(*) FROM learning_proposals WHERE tenant_id = :t AND target_key = :k AND"
                              " origin = 'self_heal'"), {"t": A, "k": tgt}).scalar_one() == 0
    ok = _ok(_health(c, f"{A}:admin1", kind="prompt_template", target=tgt))
    iso = ok["isolation"]
    assert ok["incident"] == "REPAIR_PROPOSED" and ok["repair"]["payload"] == {"template": T1}
    assert iso["own_writes"] == {"learning_proposals": {"inserted": 1, "updated": 0, "deleted": 0}}
    assert (iso["live_state_unchanged"], iso["authority_unchanged"], iso["concurrent_change"]) == (True, True, False)
    _ok(_act(c, f"{A}:approver", ok["repair"]["proposal_id"], "reject", reason="Lane H guard test tidy-up"))
    _replica(admin_engine, "UPDATE learning_proposals SET payload = CAST(:pl AS jsonb) WHERE proposal_id = :p",
             pl=json.dumps({"template": T2}), p=ids[1])


def test_an_input_that_loses_its_trust_after_the_recheck_holds_the_promotion(c, db, admin_engine):
    """Poisoned after the recheck: the input is quarantined between the approval and the promotion; the promotion
    re-runs the lineage checks and HOLDS the proposal; nothing goes live and no trust setting is rewritten."""
    item = str(MemoryRepository(db).put(W.p(f"{A}-one:editor"), f"{A}-one", "Lane H late-poison synthetic note",
                                        [0.6] * 8, trusted=True))
    p = _ok(_propose(c, f"{A}:admin1", "strategy", MIX, target_key="strategy:late_poison",
                     lineage=[{"kind": "memory_item", "id": item}]), 201)
    assert _ok(_act(c, f"{A}:admin2", p["proposal_id"], "evaluate"))["status"] == "EVALUATED"
    ap = _ok(_act(c, f"{A}:approver", p["proposal_id"], "approve"))
    assert ap["status"] == "APPROVED" and ap["recheck"]["lineage"][0]["verdict"] == "trusted"
    # a security review quarantines the input after the recheck (test-side, as a superuser would)
    _replica(admin_engine, "UPDATE memory_items SET trust = 'quarantined' WHERE item_id = :i", i=item)
    before = _live(admin_engine, A, f"{A}-one")
    out = _ok(_act(c, f"{A}:approver", p["proposal_id"], "activate"))
    assert out["status"] == "HELD" and out["hold"]["stage"] == "promotion"
    assert out["change_control"]["hold_codes"] == ["POISONED_LINEAGE"]
    assert {x["id"]: x["verdict"] for x in out["hold"]["lineage"]} == {item: "held"}
    assert _live(admin_engine, A, f"{A}-one") == before
    with admin_engine.connect() as a:
        assert a.execute(text("SELECT trust FROM memory_items WHERE item_id = :i"), {"i": item}).scalar_one() == \
            "quarantined"


def test_taking_a_version_back_never_revives_one_that_was_built_on_withdrawn_knowledge(c, db, admin_engine):
    """QA501-Q07-03: v1 was built on a note, v2 replaced it, the note was withdrawn. Taking v2 back leaves the withdrawal standing
    and v1 out of use. The same with a note that still stands: v1 is in use again."""
    from brain_nexus.memory import revocation as rv
    from brain_nexus.memory.brand_memory import BrandMemory

    who, brand, mem = W.p(f"{A}-one:editor"), f"{A}-one", BrandMemory(db)
    for word, withdrawn in (("stands", False), ("withdrawn", True)):
        note = str(mem.add_knowledge(who, brand, kind="knowledge", title=f"Note that {word}", content=f"Rollback note {word} {uuid.uuid4().hex}",
                                     source_ref="doc:rollback", tags=("m45-rollback",)))
        target = f"strategy:rollback_{word}"
        one = _ok(_propose(c, f"{A}:admin1", "strategy", MIX, target_key=target, lineage=[{"kind": "memory_item", "id": note}]), 201)["proposal_id"]
        _promote(c, one)
        two = _ok(_propose(c, f"{A}:admin1", "strategy", {**MIX, "cadence_per_week": 4}, target_key=target), 201)["proposal_id"]
        _promote(c, two)
        if withdrawn:
            mem.retract_knowledge(who, brand, item_id=uuid.UUID(note), reason="it was wrong", source_ref="policy:test")
        with db.scoped(A, brand) as conn:
            stones = rv.active(conn, brand)
        back = _ok(_act(c, f"{A}:approver", two, "rollback", reason="not better"))
        assert back["status"] == "ROLLED_BACK" and back.get("restored") == (None if withdrawn else one)
        assert _row(admin_engine, one)["status"] == ("SUPERSEDED" if withdrawn else "ACTIVE")
        with db.scoped(A, brand) as conn:
            assert rv.active(conn, brand) == stones and bool([t for t in stones if t["subject_id"] == note]) is withdrawn
        assert (note in [str(r["item_id"]) for r in mem.knowledge(who, brand, ("knowledge",), ("m45-rollback",))]) is not withdrawn
