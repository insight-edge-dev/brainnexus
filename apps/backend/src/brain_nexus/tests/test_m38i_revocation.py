"""M38 lane I: revocations/tombstones survive replay, restore and re-ingestion; revocation propagates to derived
artefacts (QA501-Q07-03, QA501-Q02-04, QA501-Q07-06, T088). DB-backed: run via ./dev.sh test backend.

Uses its own brands (brand-a5-rev in tenant-a, brand-b5-rev in tenant-b) so holds and tombstones never touch other
modules. A "restore" is simulated by an admin session with ``session_replication_role = replica`` (append-only
triggers off, as pg_restore of an older dump would never have had the rows) deleting the revocation rows and putting
the approval back to GO: exactly the state a backup taken before the revocation brings back."""

from __future__ import annotations

import json
import secrets
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.app import create_app
from brain_nexus.core.authz import AuthError, DevTokenAuthenticator
from brain_nexus.core.contracts import PublishRequest, Route, Scope
from brain_nexus.core.policy import PolicyStore
from brain_nexus.memory import revocation as rv
from brain_nexus.memory.brand_memory import BrandMemory
from brain_nexus.memory.intelligence import MemoryIntelligence
from brain_nexus.publishing.gate import PublishGate
from brain_nexus.tests.conftest import T1, T2, TOKEN_TABLE, principal

BA, BB = "brand-a5-rev", "brand-b5-rev"
PA_REG, PA_STD = "prop-a5-reg", "prop-a5-std"
ED = principal(actor="rev-editor-1", roles=("brand_editor",), brand=BA, prop=None, human=True)
ED2 = principal(actor="rev-editor-2", roles=("brand_editor",), brand=BA, prop=None, human=True)
BOT = principal(actor="rev-agent", roles=("brand_editor",), brand=BA, prop=None, human=False)
ED_B = principal(actor="rev-editor-b", roles=("brand_editor",), tenant=T2, brand=BB, prop=None, human=True)
APPR = secrets.token_urlsafe(32)
TABLE = {**TOKEN_TABLE,
         APPR: {"actor_id": "rev-approver", "roles": ["sandbox_approver"], "tenant_id": T1, "brand_id": BA}}


@pytest.fixture(scope="module", autouse=True)
def brands(admin_engine):
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO brands VALUES (:a, :t1, 'Brand A5 (revocation tests)'),"
                       " (:b, :t2, 'Brand B5 (revocation tests)') ON CONFLICT DO NOTHING"),
                  {"a": BA, "b": BB, "t1": T1, "t2": T2})
        c.execute(text("INSERT INTO properties VALUES (:r, :t, :b, 'rev-regulated', 'REGULATED'),"
                       " (:s, :t, :b, 'rev-standard', 'STANDARD') ON CONFLICT DO NOTHING"),
                  {"r": PA_REG, "s": PA_STD, "t": T1, "b": BA})


@pytest.fixture(scope="module")
def mi(db, settings):
    return MemoryIntelligence(db, settings)


@pytest.fixture
def ledger(tmp_path, settings, monkeypatch):
    path = tmp_path / "ledger" / "tombstones.jsonl"
    monkeypatch.setenv(rv.LEDGER_ENV, str(path))
    led = rv.TombstoneLedger.from_settings(settings)
    assert led is not None and led.path == path
    return led


def u(s: str) -> str:
    return f"{s} {uuid.uuid4().hex[:10]}"


def ingest(mi, content: str, p=ED, **kw):
    kw.setdefault("source_kind", "brand_document")
    kw.setdefault("source_ref", f"doc:{uuid.uuid4().hex[:8]}")
    return mi.ingest(p, p.scope.brand_id, content, origin="human", **kw)


def hit(mi, p, query, cid) -> bool:
    return any(h["chunk_id"] == str(cid) for h in mi.search(p, p.scope.brand_id, query, k=50))


def restore_before_revocation(admin_engine, *, chunk_ids=(), approval_ids=(), item_tombstones=(), keep_tombstones=False):
    """Simulate restoring a backup that predates the revocation (see module docstring)."""
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        for cid in chunk_ids:
            if not keep_tombstones:
                c.execute(text("DELETE FROM derived_artifact_holds WHERE tombstone_id IN (SELECT tombstone_id FROM"
                               " revocation_tombstones WHERE subject_id=:s)"), {"s": str(cid)})
                c.execute(text("DELETE FROM revocation_reinstatements WHERE tombstone_id IN (SELECT tombstone_id FROM"
                               " revocation_tombstones WHERE subject_id=:s)"), {"s": str(cid)})
                c.execute(text("DELETE FROM revocation_tombstones WHERE subject_id=:s"), {"s": str(cid)})
            c.execute(text("DELETE FROM memory_revocations WHERE chunk_id=:c"), {"c": cid})
        for aid in approval_ids:
            c.execute(text("DELETE FROM derived_artifact_holds WHERE tombstone_id IN (SELECT tombstone_id FROM"
                           " revocation_tombstones WHERE subject_id=:s)"), {"s": str(aid)})
            c.execute(text("DELETE FROM revocation_tombstones WHERE subject_id=:s"), {"s": str(aid)})
            c.execute(text("UPDATE approvals SET decision='GO', revoked_by=NULL, revoked_reason=NULL, revoked_at=NULL,"
                           " revoked_by_policy=NULL WHERE approval_id=:a"), {"a": aid})
        for iid, retraction_id in item_tombstones:
            c.execute(text("DELETE FROM derived_artifact_holds WHERE tombstone_id IN (SELECT tombstone_id FROM"
                           " revocation_tombstones WHERE subject_id=:s)"), {"s": str(iid)})
            c.execute(text("DELETE FROM revocation_tombstones WHERE subject_id=:s"), {"s": str(iid)})
            c.execute(text("DELETE FROM memory_items WHERE item_id=:r"), {"r": retraction_id})


def execution(admin_engine, brand: str, context: dict, *, approval: bool = False) -> tuple[str, str | None]:
    eid, aid = uuid.uuid4(), uuid.uuid4() if approval else None
    with admin_engine.begin() as c:
        c.execute(text(
            "INSERT INTO brain_executions (execution_id, tenant_id, brand_id, actor_id, correlation_id, idempotency_key,"
            " request_sha256, temporal_workflow_id, spec_workflow_id, status, objective, context, approval_id)"
            " VALUES (:e, :t, :b, 'rev-requester', 'corr-rev', :k, :h, :w, 'W06', 'AWAITING_APPROVAL',"
            " CAST('{}' AS jsonb), CAST(:ctx AS jsonb), :a)"),
            {"e": eid, "t": T1 if brand == BA else T2, "b": brand, "k": f"rev-{eid}", "h": "0" * 64,
             "w": f"central-brain-{eid}", "ctx": json.dumps(context), "a": aid})
        if aid is not None:
            c.execute(text(
                "INSERT INTO approvals (approval_id, tenant_id, brand_id, property_id, subject_ref, asset_sha256,"
                " author_id, approver_human, risk_class, level, decision, source, synthetic) VALUES (:a, :t, :b, NULL,"
                " :s, :h, 'agent:A15', false, 'standard', 'L2', 'PENDING', 'SANDBOX', true)"),
                {"a": aid, "t": T1, "b": brand, "s": f"brain:{eid}:draft", "h": "c" * 64})
    return str(eid), (str(aid) if aid else None)


def next_version(db) -> tuple[int, str | None]:
    with db.scoped(T1, BA) as c:
        ver = c.execute(text("SELECT coalesce(max(version), 0), (array_agg(policy_sha256 ORDER BY version DESC))[1]"
                             " FROM policy_versions WHERE brand_id=:b"), {"b": BA}).one()
    return int(ver[0]) + 1, ver[1]


def memory_context(chunk_id, normalized_sha256: str) -> dict:
    return {"memory_evidence": {"items": [{"chunk_id": str(chunk_id), "normalized_sha256": normalized_sha256,
                                           "usage": "claim_support"}]},
            "claim_points": [{"item_id": f"mem:{chunk_id}", "source_ref": f"memory_chunk:{chunk_id}#sha256=ab"}]}


def nsha(admin_engine, cid) -> str:
    with admin_engine.connect() as c:
        return c.execute(text("SELECT normalized_sha256 FROM memory_chunks WHERE chunk_id=:c"),
                         {"c": cid}).scalar_one()


# ---- (a) retrieval + replay + re-ingestion ------------------------------------------------------------------------
def test_revocation_writes_a_tombstone_and_retrieval_never_serves_it(mi, ledger, admin_engine):
    content = u("Revocable harbour fact: tide tables are posted at nine.")
    cid = ingest(mi, content).chunk_ids[0]
    assert hit(mi, ED, "harbour tide tables posted", cid)
    assert mi.revoke(ED, BA, cid, "source withdrawn") is True
    assert not hit(mi, ED, "harbour tide tables posted", cid)
    with admin_engine.connect() as c:
        t = c.execute(text("SELECT subject_kind, content_sha256, generation, source_event, restored_from_ledger"
                           " FROM revocation_tombstones WHERE subject_id=:s"), {"s": str(cid)}).one()
    assert tuple(t) == ("memory_chunk", nsha(admin_engine, cid), 1, "memory.revoked", False)
    entries = ledger.entries()
    assert [e["subject_id"] for e in entries] == [str(cid)]
    assert "source withdrawn" not in ledger.path.read_text(encoding="utf-8")  # only a reason digest
    assert content not in ledger.path.read_text(encoding="utf-8")  # no content in the ledger


def test_replayed_revocation_is_idempotent_and_replayed_ingest_stays_revoked(mi, ledger, admin_engine):
    content = u("Replay fact: the ferry runs hourly on weekdays.")
    cid = ingest(mi, content).chunk_ids[0]
    assert mi.revoke(ED, BA, cid, "wrong schedule") is True
    assert mi.revoke(ED, BA, cid, "wrong schedule") is False  # replay of the revoke event: no second tombstone
    again = ingest(mi, content)  # replayed import / re-ingestion of the same content hash
    assert again.chunk_ids == [] and again.tombstoned and again.tombstoned[0]["reason"] == "TOMBSTONED"
    variant = ingest(mi, content.upper() + "  ")  # same normalized hash, different bytes
    assert variant.chunk_ids == [] and variant.tombstoned
    assert not hit(mi, ED, "ferry runs hourly weekdays", cid)
    with admin_engine.connect() as c:
        n = c.execute(text("SELECT count(*) FROM revocation_tombstones WHERE subject_id=:s"), {"s": str(cid)})
        assert n.scalar_one() == 1
        assert c.execute(text("SELECT count(*) FROM memory_chunks WHERE brand_id=:b AND normalized_sha256=:h"),
                         {"b": BA, "h": nsha(admin_engine, cid)}).scalar_one() == 1
    assert len(ledger.entries()) == 1


def test_reingest_stays_revoked_until_an_independent_human_reinstates(mi, ledger, db, settings):
    content = u("Reinstate fact: the lighthouse museum opens at ten.")
    cid = ingest(mi, content).chunk_ids[0]
    mi.revoke(ED, BA, cid, "unverified opening hours")
    tid = ledger.entries()[-1]["tombstone_id"]
    with pytest.raises(AuthError) as e:
        rv.reinstate(db, settings, ED, BA, tid, "I revoked it, I reinstate it", ledger)  # the revoker
    assert "SELF_APPROVAL" in e.value.message
    with pytest.raises(AuthError):
        rv.reinstate(db, settings, BOT, BA, tid, "agent says fine", ledger)  # not a human
    with pytest.raises(AuthError):
        rv.reinstate(db, settings, principal(actor="rev-viewer", roles=("publisher",), brand=BA, prop=None,
                                             human=True), BA, tid, "no editor role", ledger)
    assert ingest(mi, content).chunk_ids == []
    rv.reinstate(db, settings, ED2, BA, tid, "re-verified with the museum", ledger)
    with pytest.raises(AuthError):
        rv.reinstate(db, settings, ED2, BA, tid, "twice", ledger)
    fresh = ingest(mi, content, p=ED2)
    assert len(fresh.chunk_ids) == 1 and not fresh.tombstoned
    assert hit(mi, ED, "lighthouse museum opens ten", fresh.chunk_ids[0])
    assert not hit(mi, ED, "lighthouse museum opens ten", cid)  # the original revocation itself stays
    assert [e["type"] for e in ledger.entries()][-2:] == ["tombstone", "reinstatement"]


# ---- restore ------------------------------------------------------------------------------------------------------
def test_restore_predating_the_revocation_is_reconciled_from_the_ledger(mi, ledger, db, settings, admin_engine):
    content = u("Restore fact: the night market closes at midnight.")
    cid = ingest(mi, content).chunk_ids[0]
    mi.revoke(ED, BA, cid, "closing time changed")
    tid = ledger.entries()[-1]["tombstone_id"]
    restore_before_revocation(admin_engine, chunk_ids=[cid])
    assert hit(mi, ED, "night market closes midnight", cid)  # the threat: an old backup resurrects the chunk
    rep = rv.reconcile_after_restore(db, settings, ledger)
    assert rep.tombstones_reapplied >= 1 and rep.chunk_revocations_reapplied >= 1
    assert not hit(mi, ED, "night market closes midnight", cid)  # the tombstone wins again
    with admin_engine.connect() as c:
        row = c.execute(text("SELECT tombstone_id, restored_from_ledger FROM revocation_tombstones"
                             " WHERE subject_id=:s"), {"s": str(cid)}).one()
        assert str(row[0]) == tid and row[1] is True  # same id as before the disaster
        assert c.execute(text("SELECT reason FROM memory_revocations WHERE chunk_id=:c"),
                         {"c": cid}).scalar_one() == "tombstone re-applied after restore"
        audit_rows = c.execute(text("SELECT count(*) FROM audit_log WHERE tenant_id=:t AND"
                                    " event->'envelope'->>'event_type' = 'revocation.reconciled_after_restore'"),
                               {"t": T1}).scalar_one()
    assert audit_rows >= 1
    assert ingest(mi, content).chunk_ids == []  # and re-ingestion after the restore stays revoked
    rep2 = rv.reconcile_after_restore(db, settings, ledger)  # idempotent
    assert rep2.tombstones_reapplied == 0 and rep2.chunk_revocations_reapplied == 0


def test_restored_chunk_without_its_revocation_row_is_still_excluded_by_the_tombstone(mi, admin_engine):
    cid = ingest(mi, u("Partial restore fact: the bridge toll is two coins.")).chunk_ids[0]
    mi.revoke(ED, BA, cid, "toll abolished")
    restore_before_revocation(admin_engine, chunk_ids=[cid], keep_tombstones=True)  # only memory_revocations lost
    assert not hit(mi, ED, "bridge toll two coins", cid)
    assert mi.duplicates(ED, BA, "Partial restore fact: the bridge toll is two coins.")["exact"] == []


def test_restore_never_resurrects_a_revoked_approval(db, settings, admin_engine, ledger):
    gate = PublishGate(db, settings)
    pub = principal(actor="rev-publisher", roles=("publisher",), brand=BA, prop=PA_REG)
    asset = "e" * 64
    aid = uuid.uuid4()
    with admin_engine.begin() as c:
        c.execute(text(
            "INSERT INTO approvals (approval_id, tenant_id, brand_id, property_id, subject_ref, asset_sha256, author_id,"
            " approver_id, approver_role, approver_human, risk_class, level, decision, source, synthetic, expires_at)"
            " VALUES (:a, :t, :b, :p, 'asset', :h, 'rev-author', 'rev-release-human', 'release_human', true,"
            " 'regulated', 'L4_human', 'GO', 'PRIVATE_ACTUAL', false, :x)"),
            {"a": aid, "t": T1, "b": BA, "p": PA_REG, "h": asset, "x": datetime.now(timezone.utc) + timedelta(hours=2)})

    def reason():
        """The publish gate's regulated-approval decision, evaluated without writing a publish record (other modules
        assert that no publish record exists at all)."""
        req = PublishRequest(
            route=Route(scope=Scope(tenant_id=T1, brand_id=BA, property_id=PA_REG), platform="youtube",
                        account_id="acct-rev", format="post"),
            asset_sha256=asset, idempotency_key=f"rev-{uuid.uuid4()}", config_generation=1, mode="sandbox",
            author_id="rev-author", approval_id=aid, evidence=())
        with db.scoped(T1, BA) as conn:
            return gate._approval_reason(conn, pub, req)

    assert reason() is None  # baseline: a valid GO approval passes the gate's approval check
    version, parent = next_version(db)
    store = PolicyStore(db, settings)
    out = store.apply(T1, BA, policy_id=uuid.uuid4(), version=version, parent_sha256=parent,
                      policy_sha256=secrets.token_hex(32),
                      change_kind="manual_review", summary="rev test", rules=[], change={}, execution_id=None,
                      actor="agent:A41", revoke=[{"approval_id": str(aid), "asset_sha256": asset, "reasons": ["x"]}],
                      flagged=[], correlation_id="corr-rev-policy")
    assert out["revoked"] == [str(aid)]
    assert reason() == "APPROVAL_REVOKED"
    assert [e["subject_kind"] for e in ledger.entries()] == ["approval"]

    restore_before_revocation(admin_engine, approval_ids=[aid])  # row is GO again, tombstone gone
    assert reason() is None  # the threat: the old backup's GO would pass again
    rep = rv.reconcile_after_restore(db, settings, ledger)
    assert rep.approvals_rerevoked == 1
    assert reason() == "APPROVAL_REVOKED"
    with admin_engine.connect() as c:
        assert c.execute(text("SELECT decision FROM approvals WHERE approval_id=:a"),
                         {"a": aid}).scalar_one() == "REVOKED"
    # partial restore: approval row back to GO but tombstone kept -> the gate still holds
    with admin_engine.begin() as c:
        c.execute(text("UPDATE approvals SET decision='GO' WHERE approval_id=:a"), {"a": aid})
    assert reason() == "APPROVAL_REVOKED"
    with pytest.raises(AuthError):  # approvals are never reinstated: fresh approval needed
        rv.reinstate(db, settings, ED2, BA, ledger.entries()[0]["tombstone_id"], "please", ledger)


def test_tampered_or_reordered_ledger_fails_closed(mi, ledger, db, settings):
    for i in range(2):
        cid = ingest(mi, u(f"Ledger fact {i}: the pier lamp is green.")).chunk_ids[0]
        mi.revoke(ED, BA, cid, "lamp colour wrong")
    lines = ledger.path.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2
    ledger.path.write_text("\n".join([lines[1], lines[0]]) + "\n", encoding="utf-8")
    with pytest.raises(rv.LedgerError):
        rv.reconcile_after_restore(db, settings, ledger)
    rec = json.loads(lines[1])
    rec["entry"]["subject_id"] = str(uuid.uuid4())
    ledger.path.write_text("\n".join([lines[0], json.dumps(rec)]) + "\n", encoding="utf-8")
    with pytest.raises(rv.LedgerError):
        ledger.entries()
    forged = rv.TombstoneLedger(ledger.path, b"k" * 32, settings.audit_key_id)
    ledger.path.write_text(lines[0] + "\n", encoding="utf-8")
    with pytest.raises(rv.LedgerError):
        forged.entries()


def test_ledger_gaps_and_sync(mi, ledger, db, admin_engine):
    cid = ingest(mi, u("Sync fact: the canal lock opens twice daily.")).chunk_ids[0]
    led_off = None
    assert rv.publish(led_off, [{"type": "tombstone"}]) == 0
    mi.revoke(ED, BA, cid, "lock schedule wrong")
    entries = ledger.entries()
    assert rv.ledger_gaps(entries, [entries[0]["tombstone_id"]]) == []
    assert rv.ledger_gaps(entries, [])[0]["tombstone_id"] == entries[0]["tombstone_id"]
    ledger.path.unlink()  # crash between commit and ledger write
    assert rv.sync_ledger(db, ledger, T1, BA) >= 1
    assert entries[0]["tombstone_id"] in {e["tombstone_id"] for e in ledger.entries()}
    assert rv.sync_ledger(db, ledger, T1, BA) == 0  # idempotent


# ---- brand memory retraction --------------------------------------------------------------------------------------
def test_retracted_knowledge_survives_restore_and_cannot_be_readded(db, settings, admin_engine, ledger):
    mem = BrandMemory(db, ledger)
    content = u("Brand fact: our studio was founded in the harbour district.")
    iid = mem.add_knowledge(ED, BA, kind="knowledge", title="Founding", content=content, source_ref="doc:found",
                            tags=("rev-founding",))
    assert [str(r["item_id"]) for r in mem.knowledge(ED, BA, ("knowledge",), ("rev-founding",))] == [str(iid)]
    rid = mem.retract_knowledge(ED, BA, item_id=iid, reason="founding year disputed", source_ref="policy:rev")
    assert rid is not None and mem.knowledge(ED, BA, ("knowledge",), ("rev-founding",)) == []
    with pytest.raises(rv.TombstoneRefused):  # replayed write / manual re-add of the same content
        mem.add_knowledge(ED2, BA, kind="knowledge", title="Founding", content=content, source_ref="doc:again",
                          tags=("rev-founding",))
    # restore that lost the retraction version but kept the tombstone table -> still excluded
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("DELETE FROM memory_items WHERE item_id=:r"), {"r": rid})
    assert mem.knowledge(ED, BA, ("knowledge",), ("rev-founding",)) == []
    # full restore (both lost) -> resurrected until the ledger is reconciled
    restore_before_revocation(admin_engine, item_tombstones=[(iid, rid)])
    assert len(mem.knowledge(ED, BA, ("knowledge",), ("rev-founding",))) == 1
    rv.reconcile_after_restore(db, settings, ledger)
    assert mem.knowledge(ED, BA, ("knowledge",), ("rev-founding",)) == []


# ---- (b) derived artefacts ----------------------------------------------------------------------------------------
def test_derived_package_and_its_approval_are_held_after_a_source_revocation(mi, db, settings, admin_engine):
    cid = ingest(mi, u("Derived fact: the old quay is closed for repairs.")).chunk_ids[0]
    eid, aid = execution(admin_engine, BA, memory_context(cid, nsha(admin_engine, cid)), approval=True)
    other, other_aid = execution(admin_engine, BA, {"memory_evidence": {"items": []}}, approval=True)
    with db.scoped(T1, BA) as c:
        assert rv.approval_block(c, BA, aid) is None
    mi.revoke(ED, BA, cid, "quay reopened")
    with db.scoped(T1, BA) as c:
        hs = rv.holds(c, BA, artifact_kind="brain_execution", artifact_id=eid)
        assert len(hs) == 1 and hs[0]["matched_ref"] in {str(cid), nsha(admin_engine, cid)}
        ah = rv.holds(c, BA, artifact_kind="approval", artifact_id=aid)
        assert len(ah) == 1 and ah[0]["via"] == "propagated"
        emb = rv.holds(c, BA, artifact_kind="memory_embedding")
        assert any(h["matched_ref"] == str(cid) for h in emb)  # the revoked chunk's embedding
        assert rv.approval_block(c, BA, aid) == "DERIVED_FROM_REVOKED"
        assert rv.approval_block(c, BA, other_aid) is None  # an unrelated package is not held
        assert rv.holds(c, BA, artifact_id=other) == []
        with pytest.raises(rv.TombstoneRefused):
            rv.assert_reusable(c, BA, "brain_execution", eid)  # not reused for a new run
        rv.assert_reusable(c, BA, "brain_execution", other)
    assert rv.sweep(db, T1, BA) == []  # idempotent
    client = TestClient(create_app(settings=settings, db=db, authn=DevTokenAuthenticator(TABLE)))
    r = client.post(f"/sandbox/v1/approvals/{aid}/decision",
                    headers={"Authorization": f"Bearer {APPR}", "Idempotency-Key": f"idem-{uuid.uuid4()}"},
                    json={"decision": "approve", "asset_hash": "c" * 64, "note": "rev test"})
    assert r.status_code == 409 and r.json()["error_code"] == "DERIVED_FROM_REVOKED", r.text
    with admin_engine.connect() as c:
        assert c.execute(text("SELECT decision FROM approvals WHERE approval_id=:a"),
                         {"a": uuid.UUID(aid)}).scalar_one() == "PENDING"


def test_package_built_on_a_revoked_approval_is_held(db, settings, admin_engine):
    eid, aid = execution(admin_engine, BA, {"step": "draft"}, approval=True)
    child, _ = execution(admin_engine, BA, {"inputs": {"via_approval_id": aid}})
    revoker, _ = execution(admin_engine, BA, {"revoke_approvals": [{"approval_id": aid}]})  # the W26-style run
    store = PolicyStore(db, settings)
    version, parent = next_version(db)
    store.apply(T1, BA, policy_id=uuid.uuid4(), version=version, parent_sha256=parent,
                policy_sha256=secrets.token_hex(32), change_kind="manual_review", summary="rev held", rules=[],
                change={}, execution_id=revoker, actor="agent:A41", revoke=[{"approval_id": aid, "reasons": ["y"]}],
                flagged=[], correlation_id="corr-rev-held")
    with db.scoped(T1, BA) as c:
        assert rv.approval_block(c, BA, aid) == "APPROVAL_REVOKED"
        assert len(rv.holds(c, BA, artifact_kind="brain_execution", artifact_id=child)) == 1
        assert rv.holds(c, BA, artifact_kind="brain_execution", artifact_id=revoker) == []  # records, not derived


def test_presenter_consent_revocation_holds_scripts_that_use_the_avatar(db, settings, admin_engine):
    avatar = f"avatar_rev_{uuid.uuid4().hex[:8]}"
    eid, _ = execution(admin_engine, BA, {"presenter": {"avatar_id": avatar, "script_sha256": "d" * 64}})
    with pytest.raises(AuthError):
        rv.revoke_presenter_consent(db, settings, BOT, BA, avatar, "consent withdrawn")
    out = rv.revoke_presenter_consent(db, settings, ED, BA, avatar, "consent withdrawn")
    assert [h["artifact_id"] for h in out["holds"]] == [eid]
    assert rv.presenter_consent_revoked(db, T1, BA, avatar) is True
    assert rv.presenter_consent_revoked(db, T1, BA, "some_other_avatar") is False


def test_references_extracts_embedded_ids_deterministically():
    a, h = str(uuid.uuid4()), "f" * 64
    refs = rv.references({"x": [f"mem:{a}", {"y": f"memory_chunk:{a}#sha256={h}"}], "z": "plain text"})
    assert a in refs and h in refs and "plain text" in refs
    assert rv.references({"deep": [[[[f"brain:{a}:draft"]]]]}) >= {a}


# ---- (c) tenant isolation -----------------------------------------------------------------------------------------
def test_tombstones_and_holds_are_tenant_and_brand_isolated(mi, db, admin_engine):
    content = u("Isolation fact: the river ferry costs one coin.")
    ca = ingest(mi, content).chunk_ids[0]
    mi.revoke(ED, BA, ca, "isolation test")
    cb = ingest(mi, content, p=ED_B)  # same content hash in another tenant: unaffected
    assert len(cb.chunk_ids) == 1 and not cb.tombstoned
    assert hit(mi, ED_B, "river ferry costs one coin", cb.chunk_ids[0])
    with db.scoped(T2, BB) as c:
        assert c.execute(text("SELECT count(*) FROM revocation_tombstones")).scalar_one() == 0
        assert c.execute(text("SELECT count(*) FROM derived_artifact_holds")).scalar_one() == 0
        assert rv.active(c, BA) == []  # naming the other brand does not help: RLS hides it
    with db.scoped(T2, BA) as c:  # tenant claim of B with tenant A's brand id
        assert c.execute(text("SELECT count(*) FROM revocation_tombstones")).scalar_one() == 0
    with pytest.raises(DBAPIError):  # cannot write a tombstone into another tenant
        with db.scoped(T2, BB) as c:
            rv.record(c, tenant_id=T1, brand_id=BA, kind="memory_chunk", subject_id=str(ca), content_sha256=None,
                      source_event="x", reason="x", actor_id="x")


def test_tombstone_tables_are_append_only_for_the_app_role(mi, db):
    cid = ingest(mi, u("Append fact: the clock tower chimes at noon.")).chunk_ids[0]
    mi.revoke(ED, BA, cid, "append-only test")
    for sql in ("UPDATE revocation_tombstones SET reason_sha256 = repeat('0', 64)",
                "DELETE FROM revocation_tombstones", "DELETE FROM derived_artifact_holds",
                "TRUNCATE revocation_reinstatements"):
        with pytest.raises(DBAPIError):
            with db.scoped(T1, BA) as c:
                c.execute(text(sql))


def test_restore_verify_reports_ledger_tombstones_missing_from_the_restored_copy(mi, ledger, settings):
    import importlib.util
    from pathlib import Path

    script = Path(__file__).resolve().parents[3] / "scripts" / "restore_verify.py"
    spec = importlib.util.spec_from_file_location("bn_restore_verify_m38i", script)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    cid = ingest(mi, u("Verify fact: the harbour crane lifts ten tonnes.")).chunk_ids[0]
    mi.revoke(ED, BA, cid, "crane rating wrong")
    tid = ledger.entries()[0]["tombstone_id"]
    env = {"BN_PROTO_AUDIT_HMAC_KEY": settings.audit_hmac_key.hex(), "BN_PROTO_AUDIT_KEY_ID": settings.audit_key_id}
    sec, problems = mod.tombstone_check(str(ledger.path), [], env)
    assert problems == [] and sec["verified"] and [g["tombstone_id"] for g in sec["tombstones_to_reapply"]] == [tid]
    sec, problems = mod.tombstone_check(str(ledger.path), [tid], env)
    assert problems == [] and sec["tombstones_to_reapply"] == []
    assert mod.tombstone_check(str(ledger.path), [], {})[1]  # unverifiable ledger fails
    bad = {**env, "BN_PROTO_AUDIT_HMAC_KEY": "00" * 32}
    assert mod.tombstone_check(str(ledger.path), [], bad)[1]  # forged / wrong key fails


def test_deploy_db_post_restore_reconciles_tombstones_and_fails_closed_on_a_bad_ledger(
        mi, ledger, settings, admin_engine, monkeypatch, capsys):
    import contextlib
    import dataclasses
    import importlib.util
    from pathlib import Path

    path = Path(__file__).resolve().parents[3] / "scripts" / "deploy_db.py"
    spec = importlib.util.spec_from_file_location("bn_deploy_db_m38i", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    staged = dataclasses.replace(settings, env="staging")
    monkeypatch.setattr(mod, "load_settings", lambda: staged)

    class _Cur:  # the session-revocation half is FM-7's (tested there); only the tombstone half runs here
        pass

    @contextlib.contextmanager
    def _admin(_s, _db):
        class _Conn:
            def cursor(self):
                return contextlib.nullcontext(_Cur())

            def transaction(self):
                return contextlib.nullcontext()
        yield _Conn()

    monkeypatch.setattr(mod.bootstrap, "_admin_conn", _admin)
    monkeypatch.setattr(mod.deploy_safety, "revoke_restored_sessions", lambda cur: {})
    monkeypatch.setattr(mod.after_restore, "hold", lambda cur, again: {"status": "HELD"})  # test_m45_after_restore
    cid = ingest(mi, u("Post-restore fact: the dock opens at six.")).chunk_ids[0]
    mi.revoke(ED, BA, cid, "dock hours wrong")
    restore_before_revocation(admin_engine, chunk_ids=[cid])
    assert hit(mi, ED, "dock opens six", cid)
    assert mod.main(["deploy_db.py", "post-restore", "--confirm-restored"]) == 0
    out = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert out["tombstones"]["status"] == "RECONCILED" and out["tombstones"]["tombstones_reapplied"] >= 1
    assert not hit(mi, ED, "dock opens six", cid)
    ledger.path.write_text(ledger.path.read_text(encoding="utf-8").replace('"seq": 1', '"seq": 7'), encoding="utf-8")
    assert mod.main(["deploy_db.py", "post-restore", "--confirm-restored"]) == 2
    out = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert out["tombstones"]["status"] == "LEDGER_INVALID"
