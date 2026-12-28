"""Withdrawn knowledge: the pieces made from it wait, and an independent person can release them (Mission 45, UI 15).

Sources and brand memory already did this (``memory.revocation``). The same rule now holds for an entry of the client or
the shared level and for a brand's access to the client level: every brand whose work **used** the entry (a step was given
it or cited it; an entry that was only looked at does not count) gets a tombstone, and ``revocation.sweep_conn`` holds the
runs, their approvals and what was built on them. All of it happens in the transaction of the withdrawal.

An entry can be put back by another administrator than the one who withdrew it: it is active again, waits for a new review
and releases the pieces it held. Within one brand another editor can release the pieces alone (``revocation.reinstate``).
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.core import ai_use
from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import (
    ClientError,
    claim,
    operator_tenant,
    require_client_admin,
    require_platform_admin,
    row,
)
from brain_nexus.core.separation import SELF_APPROVAL, is_same_person, own_accounts
from brain_nexus.core.taxonomy import audit_both, audit_event, uuid_or_422
from brain_nexus.memory import revocation

TABLE = {"client": "client_intelligence_items", "shared": "shared_knowledge_items"}
EVENTS = {"memory.revoked": "A document or note of the brand", "approval.revoked": "An approval",
          "presenter.consent_revoked": "The consent of a presenter", "client_knowledge.withdrawn": "Knowledge of the client",
          "shared_knowledge.withdrawn": "Shared knowledge", "client_access.withdrawn": "Access to the client's knowledge",
          "claim.challenged": "A claim somebody doubts", "studio.right_revoked": "The right to an avatar or a voice"}


def _tenants(conn: Connection, level: str, tenant: str) -> list[str]:
    if level == "client":
        return [tenant]
    claim(conn, operator_tenant(), platform=True)
    return [str(r[0]) for r in conn.execute(text("SELECT * FROM platform_client_ids(:o)"), {"o": operator_tenant()})]


def hold_item(conn: Connection, settings: Any, *, level: str, item_id: str, tenant: str, actor_id: str,
              reason: str) -> tuple[list[dict[str, Any]], int]:
    """Tombstones and holds for one withdrawn entry, in every brand that used it. Returns the ledger entries (to publish
    after the commit) and how many things now wait. The claim is left at the scope the caller started with."""
    entries: list[dict[str, Any]] = []
    held = 0
    for t in _tenants(conn, level, tenant):
        claim(conn, t)
        for (b,) in conn.execute(text("SELECT brand_id FROM brands WHERE tenant_id = :t ORDER BY brand_id"), {"t": t}).all():
            claim(conn, t, b)
            if conn.execute(text("SELECT 1 FROM knowledge_references WHERE brand_id = :b AND item_id = :i AND level = :l LIMIT 1"),
                            {"b": b, "i": item_id, "l": level}).first() is None:
                continue
            e = revocation.record(conn, tenant_id=t, brand_id=b, kind="knowledge_item", subject_id=item_id, content_sha256=None,
                                  source_event=f"{level}_knowledge.withdrawn", reason=reason, actor_id=actor_id)
            n = len(revocation.sweep_conn(conn, t, b, [e]))
            audit_event(conn, settings, tenant=t, brand=b, actor=actor_id, event_type="knowledge.pieces_held", ref=item_id,
                        detail={"item_id": item_id, "level": level, "holds": n, "tombstone_id": e["tombstone_id"]})
            entries.append(e)
            held += n
    claim(conn, tenant, platform=level == "shared")
    return entries, held


def take_back_copies(conn: Connection, settings: Any, *, tenant: str, item_ids: Iterable[str]) -> list[dict[str, Any]]:
    """A client withdrew or deleted texts it had shared: their anonymised copies end for every client, with the pieces made from them. Other
    clients read these records, so they name neither the client nor its person or reason. Returns the ledger entries."""
    entries: list[dict[str, Any]] = []
    op, why = operator_tenant(), "the client that shared this text took it back"
    for copy in [x for i in item_ids for x in ai_use.copies_of(conn, tenant, "item_id", i)]:
        claim(conn, op, platform=True)
        if conn.execute(text("UPDATE shared_knowledge_items SET status = 'revoked', revoked_by = :a, revoked_at = now(), revoke_reason = :r WHERE"
                             " item_id = :i AND status <> 'revoked' RETURNING item_id"), {"a": ai_use.CLIENT_SAID, "r": why, "i": copy}).first():
            audit_event(conn, settings, tenant=op, actor=ai_use.CLIENT_SAID, event_type="platform.knowledge.shared_revoked", ref=copy,
                        detail={"item_id": copy, "reason": why})
            entries += hold_item(conn, settings, level="shared", item_id=copy, tenant=op, actor_id=ai_use.CLIENT_SAID, reason=why)[0]
        claim(conn, tenant)
    return entries


def end_copies(conn: Connection, settings: Any, *, tenant: str, item_ids: Iterable[str] | None = None) -> list[dict[str, Any]]:
    """These texts of the client are deleted for good (without ``item_ids``: every text, because the client is): their shared copies end for
    everybody, lose their words and the pointer to the client. What stays is that something existed, when and why it ended, and the hash of its
    words. Pieces made from a copy stay as they are and wait. Returns the ledger entries."""
    if item_ids is None:
        item_ids = conn.execute(text("SELECT DISTINCT CAST(client_item_id AS text) FROM knowledge_promotions WHERE tenant_id = :t AND status = 'approved'"),
                                {"t": tenant}).scalars().all()
    ids = [str(i) for i in item_ids]
    copies = [x for i in ids for x in ai_use.copies_of(conn, tenant, "item_id", i)]
    if not copies:
        return []
    entries, op = take_back_copies(conn, settings, tenant=tenant, item_ids=ids), operator_tenant()
    for t in _tenants(conn, "shared", op):  # the title stands with every piece that used the copy
        claim(conn, t)
        for (b,) in conn.execute(text("SELECT brand_id FROM brands WHERE tenant_id = :t ORDER BY brand_id"), {"t": t}).all():
            claim(conn, t, b)
            conn.execute(text("UPDATE knowledge_references r SET title = '(deleted)' WHERE r.brand_id = :b AND r.level = 'shared' AND r.item_id = ANY(:i) AND"
                              " r.title <> '(deleted)' AND EXISTS (SELECT 1 FROM revocation_tombstones t WHERE t.brand_id = r.brand_id AND t.subject_kind ="
                              " 'knowledge_item' AND t.subject_id = r.item_id)"), {"b": b, "i": copies})
    claim(conn, op, platform=True)
    # the row gets a hash of its own, so that the same words can be shared again; the hash of the words moves to where a source is named
    conn.execute(text("UPDATE shared_knowledge_items SET title = '(deleted)', content = '(deleted)', external_ref = 'sha256:' || content_sha256, content_sha256 ="
                      " encode(sha256(convert_to(item_id::text, 'UTF8')), 'hex'), topics = '{}', entities = '[]', classification = NULL, promotion_id = NULL WHERE"
                      " item_id = ANY(CAST(:i AS uuid[])) AND source_kind = 'promotion' AND status = 'revoked' AND promotion_id IS NOT NULL"), {"i": copies})
    conn.execute(text("UPDATE knowledge_chunks SET content = '(deleted)' WHERE tenant_id = :o AND level = 'shared' AND item_id = ANY(CAST(:i AS uuid[]))"),
                 {"o": op, "i": copies})
    claim(conn, tenant)
    return entries


def take_out_words(conn: Connection, *, tenant: str, item_ids: Iterable[str]) -> None:
    """The client deleted these texts for good (their rows say so): the anonymised wording leaves what it had offered of them, too. Who offered,
    agreed and decided, when, and the hash stay; an offer that still waited ends."""
    claim(conn, tenant, platform=True)  # a decided offer is changed under the claim of the platform (0043); its guard allows only this (0121)
    conn.execute(text("UPDATE knowledge_promotions SET title = '(deleted)', content = '(deleted)', status = CASE WHEN status IN ('proposed', 'consented')"
                      " THEN 'withdrawn' ELSE status END WHERE tenant_id = :t AND client_item_id = ANY(CAST(:i AS uuid[]))"),
                 {"t": tenant, "i": [str(i) for i in item_ids]})
    claim(conn, tenant)


def hold_grant(conn: Connection, settings: Any, *, tenant: str, brand: str, grant_id: str, actor_id: str,
               reason: str) -> tuple[list[dict[str, Any]], int]:
    """The same for a brand's access to the client level: what it made from entries it may no longer read."""
    claim(conn, tenant, brand)
    e = revocation.record(conn, tenant_id=tenant, brand_id=brand, kind="knowledge_grant", subject_id=grant_id,
                          content_sha256=None, source_event="client_access.withdrawn", reason=reason, actor_id=actor_id)
    n = len(revocation.sweep_conn(conn, tenant, brand, [e]))
    audit_event(conn, settings, tenant=tenant, brand=brand, actor=actor_id, event_type="knowledge.pieces_held", ref=grant_id,
                detail={"grant_id": grant_id, "holds": n, "tombstone_id": e["tombstone_id"]})
    claim(conn, tenant)
    return [e], n


def publish(settings: Any, entries: Iterable[dict[str, Any]]) -> None:
    revocation.publish(revocation.TombstoneLedger.from_settings(settings), entries)


def restore_item(db: Any, settings: Any, p: Principal, level: str, tenant_id: str, item_id: str, reason: str) -> dict[str, Any]:
    """Another administrator puts a withdrawn entry back. It must be reviewed again before it supports a statement."""
    if level == "shared":
        require_platform_admin(p)
        tenant_id = operator_tenant()
    else:
        require_client_admin(p, tenant_id)
    iid = uuid_or_422(item_id, "item_id")
    if len(reason.strip()) < 3:
        raise ClientError(422, "VALIDATION_FAILED", "a reason (3-500 characters) is required")
    entries: list[dict[str, Any]] = []
    with db.scoped(tenant_id) as conn:
        claim(conn, tenant_id, platform=level == "shared")
        cur = conn.execute(text(f"SELECT * FROM {TABLE[level]} WHERE item_id = :i AND tenant_id = :t FOR UPDATE"),
                           {"i": iid, "t": tenant_id}).mappings().first()
        if cur is None:
            raise ClientError(404, "NOT_FOUND", "no withdrawn entry with this id")
        if cur["entry_id"] is not None or cur["content"] == "(deleted)":
            raise ClientError(409, "DELETED_FOR_GOOD", "the entry was deleted with its text; add the file again")
        if cur["status"] != "revoked" or cur["quarantine_decision"] is not None:
            raise ClientError(409, "INVALID_STATE", "only a withdrawn entry can be put back")
        if cur["revoked_by"] is None:
            raise ClientError(409, "WITHDRAWER_UNKNOWN", "it was not recorded who withdrew this entry; add it again instead")
        if is_same_person(conn, tenant_id, p, cur["revoked_by"]):
            raise ClientError(403, SELF_APPROVAL, "the person who withdrew an entry cannot put it back")
        if cur.get("promotion_id") is not None:
            raise ClientError(409, "CONSENT_NEEDED", "a client shared this entry; it can only come back with a new consent of that client")
        conn.execute(text(f"UPDATE {TABLE[level]} SET status = 'active', review_state = 'unreviewed', reviewed_by = NULL,"
                          " reviewed_at = NULL, revoked_by = NULL, revoked_at = NULL, revoke_reason = NULL WHERE item_id = :i"),
                     {"i": iid})
        for t in _tenants(conn, level, tenant_id):
            claim(conn, t)
            for (b,) in conn.execute(text("SELECT brand_id FROM brands WHERE tenant_id = :t"), {"t": t}).all():
                claim(conn, t, b)
                for x in revocation.active(conn, b, kind="knowledge_item", subject_id=iid):
                    entries.append(revocation.lift(conn, settings, tenant_id=t, brand_id=b, tombstone=x, actor_id=p.actor_id, note=reason))
        claim(conn, tenant_id, platform=level == "shared")
        detail = {"item_id": iid, "reason": reason[:500], "brands_released": len(entries)}
        if level == "shared":
            audit_event(conn, settings, tenant=tenant_id, actor=p.actor_id, ref=iid,
                        event_type="platform.knowledge.shared_restored", detail=detail)
        else:
            audit_both(conn, settings, p, tenant_id, "client.knowledge.item_restored", iid, detail)
    publish(settings, entries)
    return {"item_id": iid, "status": "active", "review_state": "unreviewed", "brands_released": len(entries)}


# ---- what waits in one brand ------------------------------------------------------------------------------------------
_NAME = {
    "memory_chunk": "SELECT left(content, 160) FROM memory_chunks WHERE chunk_id::text = :s",
    "claim_challenge": "SELECT left(content, 160) FROM memory_chunks WHERE chunk_id::text = :s",
    "memory_item": "SELECT title FROM memory_items WHERE item_id::text = :s",
    "knowledge_item": "SELECT title FROM knowledge_references WHERE brand_id = :b AND item_id = :s ORDER BY created_at DESC LIMIT 1",
    "approval": "SELECT subject_ref FROM approvals WHERE approval_id::text = :s",
    "presenter_consent": "SELECT display_name FROM studio_rights WHERE 'right:' || right_id::text = :s"}


def listing(db: Any, p: Principal, brand_id: str, *, limit: int = 100) -> list[dict[str, Any]]:
    """What was withdrawn in this brand, newest first, with the pieces that wait because of it."""
    with db.scoped(p.scope.tenant_id, brand_id) as conn:
        rows = [row(r) for r in conn.execute(text(
            "SELECT t.tombstone_id, t.subject_kind, t.subject_id, t.source_event, t.actor_id, t.created_at,"
            " r.reviewer_id AS released_by, r.created_at AS released_at FROM revocation_tombstones t"
            " LEFT JOIN revocation_reinstatements r ON r.tombstone_id = t.tombstone_id WHERE t.brand_id = :b"
            " ORDER BY t.created_at DESC, t.tombstone_id LIMIT :n"), {"b": brand_id, "n": max(1, min(limit, 200))}).mappings()]
        mine = own_accounts(conn, p.scope.tenant_id, p, {r["actor_id"] for r in rows})
        for r in rows:
            q = _NAME.get(r["subject_kind"])
            r["title"] = conn.execute(text(q), {"b": brand_id, "s": r["subject_id"]} if ":b" in q
                                      else {"s": r["subject_id"]}).scalar() if q else None
            r["what"] = EVENTS.get(r["source_event"], "Knowledge of the brand")
            r["pieces"] = [row(x) for x in conn.execute(text(
                f"SELECT e.execution_id, {piece_title('e')},"
                " e.status, e.created_at FROM derived_artifact_holds h JOIN brain_executions e ON e.execution_id::text = h.artifact_id"
                " WHERE h.tombstone_id = CAST(:i AS uuid) AND h.artifact_kind = 'brain_execution' ORDER BY e.created_at DESC LIMIT 50"),
                {"i": r["tombstone_id"]}).mappings()]
            r["approvals_waiting"] = conn.execute(text(
                "SELECT count(*) FROM derived_artifact_holds WHERE tombstone_id = CAST(:i AS uuid) AND artifact_kind = 'approval'"),
                {"i": r["tombstone_id"]}).scalar_one()
            r["can_release"] = (r["released_by"] is None and r["subject_kind"] in revocation.REINSTATABLE - {"claim_challenge"}
                                and not r["subject_id"].startswith(revocation.RIGHT)
                                and p.human and "brand_editor" in p.roles and r["actor_id"] not in mine)
    return rows


def piece_title(x: str) -> str:
    """SQL: how a list names a run (``x``: its table). An order from the studio has only its text: the first line is its subject."""
    return (f"left(coalesce({x}.objective ->> 'topic', {x}.objective ->> 'title', {x}.objective ->> 'goal',"
            f" nullif(regexp_replace(split_part({x}.objective ->> 'objective', chr(10), 1), '^Topic: *', ''), '')), 200) AS title")


def not_a_doubt(db: Any, p: Principal, brand_id: str, tombstone_id: Any) -> None:
    """A doubt about a claim is answered at the claim itself, where the answer is recorded."""
    with db.scoped(p.scope.tenant_id, brand_id) as conn:
        if conn.execute(text("SELECT 1 FROM revocation_tombstones WHERE tombstone_id = :i AND brand_id = :b AND subject_kind ="
                             " 'claim_challenge'"), {"i": tombstone_id, "b": brand_id}).first() is not None:
            raise ClientError(409, "ANSWER_THE_CLAIM", "somebody doubts this claim; answer it on the page of the claims")


__all__ = ["EVENTS", "end_copies", "hold_grant", "hold_item", "listing", "not_a_doubt", "publish", "restore_item", "take_back_copies", "take_out_words"]
