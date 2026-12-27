"""After a restore nothing that was waiting goes out twice (Mission 45; TR19-02, T081, TR11-04; migration 0112).

A restored database is older than the world: what it believes to be waiting may be published or paid already, and what was made after the
backup is not in it at all. So ``hold`` runs in the same transaction as the other steps of ``deploy_db.py post-restore``:

* every publication that is not closed becomes RECONCILE_REQUIRED and waits for a person;
* every account is held, because a post made after the backup is in no list here;
* every paid run that has not ended is held, and so are all orders with money of each client that may place any;
* an order that had not left yet counts as sent: its key is never used again, and ``lost_orders`` asks for its outcome;
* a message to a client's own system that waited is given up; the next one is about what changes from now on.

The publishing gate and the provider gateway ask here inside their own transaction, right before something leaves. It does not matter
who asks them: a person, a worker, a schedule or a workflow that Temporal still carries on. Where nobody has run ``post-restore``, both
refuse as well (``restore_state()``).

A named person compares each held item with the platform or the provider and releases it, or says that it is done already. A second call
of ``hold`` for the same restore changes nothing.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.core import audit
from brain_nexus.core.approval_decision import is_workload
from brain_nexus.core.authz import Principal, is_client
from brain_nexus.core.clients import ClientError
from brain_nexus.core.contracts import EventStatus
from brain_nexus.core.separation import is_same_person

OPEN, NOT_CHECKED, RESTORED = "RESTORE_CHECK_OPEN", "RESTORE_NOT_CHECKED", "RESTORED"
SAYS = {OPEN: "a backup was put back; a person first compares this with what really went out",
        NOT_CHECKED: "this database is a restored copy; the operator has to run post-restore first"}
CLOSED = "('PUBLISHED', 'FAILED_TERMINAL', 'CANCELLED', 'DENIED')"
ROLE = {"publication": "publisher", "account": "publisher", "paid_run": "billing_approver", "orders": "billing_approver"}
_OPEN = "NOT EXISTS (SELECT 1 FROM restore_hold_decisions d WHERE d.hold_id = h.hold_id)"


class NotReady(RuntimeError):
    """The hold cannot be set, so the restored database must not be used."""


# ---- set once, together with the restore (administrator's connection, one transaction of the caller) ---------------------------
def _add(kind: str, select: str) -> str:
    """One row for each item; what is still held from an earlier restore, or was found done then, stays as it is."""
    return (f"INSERT INTO restore_holds (tenant_id, brand_id, mark_id, kind, ref) SELECT x.tenant_id, x.brand_id, %(m)s, '{kind}', x.ref"
            f" FROM ({select}) x WHERE NOT EXISTS (SELECT 1 FROM restore_holds h LEFT JOIN restore_hold_decisions d ON d.hold_id = h.hold_id"
            f" WHERE h.tenant_id = x.tenant_id AND h.kind = '{kind}' AND h.ref = x.ref AND (d.hold_id IS NULL OR d.decision = 'done'))")


STEPS = (
    ("publications", _add("publication", f"SELECT tenant_id, brand_id, job_id::text AS ref FROM publication_jobs WHERE state NOT IN {CLOSED}")),
    ("", "INSERT INTO publication_job_events (tenant_id, brand_id, job_id, event, state, code, detail, actor_id)"
         " SELECT tenant_id, brand_id, job_id, 'held_after_restore', 'RECONCILE_REQUIRED', 'RESTORED', jsonb_build_object('was', state,"
         f" 'was_code', last_code), 'system:post-restore' FROM publication_jobs WHERE state NOT IN {CLOSED}"),
    ("", "UPDATE publication_jobs SET state='RECONCILE_REQUIRED', last_code='RESTORED', version=version+1, updated_at=now()"
         f" WHERE state NOT IN {CLOSED}"),
    ("accounts", _add("account", "SELECT tenant_id, brand_id, account_id AS ref FROM social_accounts WHERE status <> 'archived'")),
    ("paid_runs", _add("paid_run", "SELECT r.tenant_id, r.brand_id, r.execution_id::text AS ref FROM client_paid_runs r WHERE NOT EXISTS"
                                   " (SELECT 1 FROM client_paid_run_ends e WHERE e.execution_id = r.execution_id)")),
    ("clients_with_orders", _add("orders", "SELECT t.tenant_id, NULL::text AS brand_id, 'orders' AS ref FROM tenants t WHERE"
     " EXISTS (SELECT 1 FROM provider_requests o WHERE o.tenant_id = t.tenant_id AND NOT o.synthetic)"
     " OR EXISTS (SELECT 1 FROM spend_limits l WHERE l.tenant_id = t.tenant_id AND NOT l.synthetic)"
     " OR EXISTS (SELECT 1 FROM client_spend_approvals a WHERE a.tenant_id = t.tenant_id)"
     " OR EXISTS (SELECT 1 FROM client_paid_runs r WHERE r.tenant_id = t.tenant_id)"
     " OR EXISTS (SELECT 1 FROM development_authorizations g WHERE g.tenant_id = t.tenant_id)")),
    ("orders_not_answered", "UPDATE provider_requests SET state='SENT' WHERE state='PENDING' AND NOT synthetic"),
    ("messages_given_up", "UPDATE interface_messages SET state='given_up', last_code='RESTORED', ended_at=clock_timestamp() WHERE state='waiting'"),
    ("", "UPDATE interface_targets SET cursor_at=clock_timestamp(), cursor_id='' WHERE state='allowed'"),
)


def hold(cur: Any, *, again: bool = False) -> dict[str, Any]:
    """Hold everything that may have gone out since the backup. ``cur``: a DB-API cursor of the administrator inside the transaction that
    also ends the restored sessions. ``again``: another restore that left no trace in the database (a copy of the whole disk)."""
    cur.execute("SELECT to_regclass('restore_holds') IS NOT NULL, (SELECT rolsuper OR rolbypassrls FROM pg_roles WHERE rolname = current_user)")
    there, sees_all = cur.fetchone()
    if not there:
        raise NotReady("RESTORE_NEEDS_MIGRATION: the backup is older than migration 0112; migrate first, then run post-restore")
    if not sees_all:
        raise NotReady("RESTORE_NEEDS_ADMIN: this login does not see every client, so nothing was held")
    cur.execute("SELECT pg_advisory_xact_lock(hashtext('hold-after-restore'))")
    cur.execute("SELECT made_at FROM restore_marks WHERE kind='restored' AND xmin = written_in AND timeline ="
                " left(pg_walfile_name(pg_current_wal_lsn()), 8) ORDER BY made_at DESC LIMIT 1")
    before = cur.fetchone()
    counts: dict[str, int] = {}
    if before is None or again:
        cur.execute("INSERT INTO restore_marks (kind) VALUES ('restored') RETURNING mark_id")
        mark = cur.fetchone()[0]
        for name, sql in STEPS:
            cur.execute(sql, {"m": mark} if "%(m)s" in sql else None)
            if name:
                counts[name] = cur.rowcount
        cur.execute("SELECT restore_state()")
        if cur.fetchone()[0] != "known":
            raise NotReady("RESTORE_MARK: the mark of this restore does not fit; nothing was changed")
    cur.execute(f"SELECT h.tenant_id, count(*) FROM restore_holds h WHERE {_OPEN} GROUP BY 1 ORDER BY 1")
    return {"status": "HELD" if counts else "ALREADY_HELD", **({"since": before[0].isoformat()} if before and not counts else counts),
            "waiting": dict(cur.fetchall())}


# ---- the questions of the two gates -------------------------------------------------------------------------------------------
def _unknown(conn: Connection) -> bool:
    return conn.execute(text("SELECT restore_state()")).scalar_one() != "known"


def publish_refusal(conn: Connection, tenant: str, account_id: str | None, job_id: Any = None) -> str | None:
    """May something go out to this account, and this publication? ``None`` = yes."""
    if _unknown(conn):
        return NOT_CHECKED
    return OPEN if conn.execute(text(
        f"SELECT 1 FROM restore_holds h WHERE h.tenant_id=:t AND {_OPEN} AND (h.kind='account' AND h.ref=:a OR h.kind='publication' AND h.ref=:j)"
        " LIMIT 1"), {"t": tenant, "a": account_id or "", "j": str(job_id or "")}).first() else None


def job_held(conn: Connection, tenant: str, job_id: Any) -> bool:
    """Only a person decides about this publication; an automatic lookup leaves it alone."""
    return conn.execute(text(f"SELECT 1 FROM restore_holds h WHERE h.tenant_id=:t AND h.kind='publication' AND h.ref=:j AND {_OPEN} LIMIT 1"),
                        {"t": tenant, "j": str(job_id)}).first() is not None


def order_refusal(conn: Connection, tenant: str, run_id: str | None) -> str | None:
    """May an order with money leave for this client, and for this run? A run that is done already orders nothing more."""
    if _unknown(conn):
        return NOT_CHECKED
    return OPEN if conn.execute(text(
        "SELECT 1 FROM restore_holds h LEFT JOIN restore_hold_decisions d ON d.hold_id = h.hold_id WHERE h.tenant_id=:t AND"
        " (h.kind='orders' AND d.hold_id IS NULL OR h.kind='paid_run' AND h.ref=:r AND coalesce(d.decision, 'done') = 'done') LIMIT 1"),
        {"t": tenant, "r": run_id or ""}).first() else None


def decided(conn: Connection, p: Principal, tenant: str, kind: str, ref: str, decision: str, compared: str) -> int:
    """The decision of a person, for every open hold of this one item. The caller has checked who may do this."""
    return conn.execute(text(
        "INSERT INTO restore_hold_decisions (hold_id, tenant_id, brand_id, decision, compared, decided_by, human) SELECT h.hold_id, h.tenant_id,"
        f" h.brand_id, :d, :c, :by, :hu FROM restore_holds h WHERE h.tenant_id=:t AND h.kind=:k AND h.ref=:r AND {_OPEN} ON CONFLICT DO NOTHING"),
        {"d": decision, "c": compared.strip()[:500], "by": p.actor_id, "hu": bool(p.human), "t": tenant, "k": kind, "r": ref}).rowcount


# ---- the list for the person --------------------------------------------------------------------------------------------------
_LIST = f"""
SELECT h.hold_id, h.kind, h.ref, h.brand_id, h.held_at, b.name AS brand_name, d.decision, d.compared, d.decided_by, d.decided_at,
       coalesce(j.state, '') AS job_state, j.not_before, j.asset_sha256, j.attempts, coalesce(ja.platform, a.platform) AS platform,
       coalesce(ja.display_name, a.display_name) AS account_name, coalesce(ja.handle, a.handle) AS handle, r.started_by, r.created_at AS run_at,
       r.max_microcredits,
       CASE h.kind WHEN 'account' THEN (SELECT max(k.updated_at) FROM publication_jobs k WHERE k.tenant_id=h.tenant_id AND k.account_id=h.ref AND k.state='PUBLISHED')
                   WHEN 'orders' THEN (SELECT max(o.created_at) FROM provider_requests o WHERE o.tenant_id=h.tenant_id AND NOT o.synthetic AND o.created_at < h.held_at)
       END AS last_known
  FROM restore_holds h LEFT JOIN restore_hold_decisions d ON d.hold_id = h.hold_id LEFT JOIN brands b ON b.brand_id = h.brand_id
  LEFT JOIN publication_jobs j ON h.kind = 'publication' AND j.job_id::text = h.ref LEFT JOIN social_accounts ja ON ja.account_id = j.account_id
  LEFT JOIN social_accounts a ON h.kind = 'account' AND a.account_id = h.ref
  LEFT JOIN client_paid_runs r ON h.kind = 'paid_run' AND r.execution_id::text = h.ref
 WHERE h.tenant_id = :t AND (CAST(:h AS text) IS NULL OR h.hold_id::text = :h)
 ORDER BY d.decided_at DESC NULLS FIRST, CASE h.kind WHEN 'orders' THEN 0 WHEN 'account' THEN 1 WHEN 'paid_run' THEN 2 ELSE 3 END, h.held_at, h.ref
 LIMIT :n"""
MOST, EARLIER = 500, 50


def _iso(v: Any) -> str | None:
    return v.isoformat() if v is not None else None


class AfterRestore:
    def __init__(self, db: Any, settings: Any):
        self.db, self.settings = db, settings

    @staticmethod
    def _person(p: Principal) -> None:
        if is_client(p) or not p.human or is_workload(p):
            raise ClientError(403, "NOT_AUTHORIZED", "Only a person of the team sees what is held after a restore.")

    @staticmethod
    def _may(p: Principal, kind: str, brand: str | None) -> bool:
        if ROLE[kind] not in p.roles or p.scope.property_id is not None and kind != "publication":
            return False
        return p.scope.brand_id is None if ROLE[kind] == "billing_approver" else p.scope.brand_id in (None, brand)

    def _item(self, p: Principal, r: Any) -> dict[str, Any]:
        ended = r["decision"] is None and r["kind"] == "publication" and r["job_state"] in ("PUBLISHED", "FAILED_TERMINAL", "CANCELLED", "DENIED")
        return {"hold_id": str(r["hold_id"]), "kind": r["kind"], "ref": r["ref"], "brand_id": r["brand_id"], "brand_name": r["brand_name"],
                "platform": r["platform"], "account_name": r["account_name"], "handle": r["handle"], "planned_for": _iso(r["not_before"]),
                "file": r["asset_sha256"], "attempts": r["attempts"], "started_by": r["started_by"], "started_at": _iso(r["run_at"]),
                "most_micro_usd": r["max_microcredits"], "last_known_at": _iso(r["last_known"]), "held_at": _iso(r["held_at"]),
                "state": "settled" if ended else {"release": "released", "done": "done"}.get(r["decision"] or "", "waiting"),
                "compared": r["compared"], "decided_by": r["decided_by"], "decided_at": _iso(r["decided_at"]),
                "you_may_decide": r["decision"] is None and not ended and self._may(p, r["kind"], r["brand_id"])}

    def _rows(self, conn: Connection, tenant: str, hold: str | None = None) -> list[Any]:
        return list(conn.execute(text(_LIST), {"t": tenant, "h": hold, "n": MOST + EARLIER}).mappings())

    def view(self, p: Principal) -> dict[str, Any]:
        self._person(p)
        with self.db.scoped(p.scope.tenant_id, p.scope.brand_id) as conn:
            checked = not _unknown(conn)
            items = [self._item(p, r) for r in self._rows(conn, p.scope.tenant_id)]
        waiting = [x for x in items if x["state"] == "waiting"]
        return {"checked": checked, "waiting": waiting[:MOST], "more": len(waiting) > MOST, "earlier": [x for x in items if x["state"] != "waiting"][:EARLIER]}

    def decide(self, p: Principal, hold_id: str, engine: Any, *, decision: str, compared: str, platform_ref: str | None = None) -> dict[str, Any]:
        """``release``: it did not go out, or the lists agree. ``done``: it went out already, so it never goes again."""
        self._person(p)
        tenant = p.scope.tenant_id
        with self.db.scoped(tenant, p.scope.brand_id) as conn:
            row = next(iter(self._rows(conn, tenant, str(uuid.UUID(hold_id)))), None)
        if row is None:
            raise ClientError(404, "NOT_FOUND", "There is no such entry.")
        kind, item = row["kind"], self._item(p, row)
        if item["state"] != "waiting":
            raise ClientError(409, "ALREADY_DECIDED", "Somebody has decided this already.")
        if not self._may(p, kind, row["brand_id"]):
            raise ClientError(403, "NOT_AUTHORIZED", "A publisher decides about posts and accounts, a billing approver of the client about orders.")
        if decision == "done" and kind in ("account", "orders"):
            raise ClientError(422, "VALIDATION_FAILED", "An account or the orders of a client can only be released, after the comparison.")
        if kind == "publication":
            from brain_nexus.publishing.engine.service import EngineError

            try:  # the one way to settle a publication whose outcome is unknown; it writes the decision in its own transaction
                engine.resolve(p, row["ref"], published=decision == "done", platform_ref=platform_ref, reason=compared)
            except EngineError as e:
                raise ClientError(e.status, e.code, e.message, e.details) from None
        else:
            with self.db.scoped(tenant, row["brand_id"]) as conn:
                if kind == "paid_run" and is_same_person(conn, tenant, p, row["started_by"]):
                    raise ClientError(403, "SAME_PERSON", "You started this run. Another person has to compare it.")
                if not decided(conn, p, tenant, kind, row["ref"], decision, compared):
                    raise ClientError(409, "ALREADY_DECIDED", "Somebody has decided this already.")
                env = audit.audit_envelope(tenant_id=tenant, brand_id=row["brand_id"], property_id=None, actor_id=p.actor_id,
                                           event_type="restore.compared", task_id=hold_id, correlation_id=hold_id, idempotency_key=f"restore-hold:{hold_id}",
                                           payload_ref=f"restore_hold:{hold_id}", status=EventStatus.accepted)
                audit.append(conn, self.settings.audit_hmac_key, self.settings.audit_key_id, env,
                             {"kind": kind, "ref": row["ref"], "decision": decision, "compared": compared.strip()[:500]})
        with self.db.scoped(tenant, p.scope.brand_id) as conn:
            return self._item(p, self._rows(conn, tenant, hold_id)[0])


__all__ = ["AfterRestore", "NOT_CHECKED", "NotReady", "OPEN", "RESTORED", "SAYS", "decided", "hold", "job_held", "order_refusal", "publish_refusal"]
