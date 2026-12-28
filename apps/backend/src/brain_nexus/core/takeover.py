"""Manual takeover fence per brand (Mission 38 central; sandbox, pre-T00; QA501-Q01-02, G46-11; PROPOSED).

A human takes manual control of a brand's automated operations. Deterministic code decides every effect:

* **take**: the brand's fence increments (``brand_takeovers.fence``) and ``active`` is set, under a row lock. In the
  same transaction every approval an automated run of the brand is waiting on is **revoked** (the existing
  ``REVOKED`` path, which the approval decision endpoint already refuses) and the brand's queued / awaiting automated
  runs are **held** with ``TAKEOVER_FENCED``. Audited (``automation.takeover.started``).
* **while active**: no automated run can be queued for the brand (``TAKEOVER_ACTIVE``); Temporal fires are skipped
  with that recorded reason. Human actions stay gated exactly as before (independent approval, publish block).
* **stale effects**: every automated run records the fence it was queued under (``detail.takeover_fence``). A run
  whose fence is no longer current when it starts or finishes (a stale worker that was mid-run during the takeover)
  is held and the approval it requested is revoked; an approval decision on an automated run with a stale fence is
  refused (``APPROVAL_FENCED``). The take and the finish serialize on the brand's fence row (``FOR UPDATE`` vs
  ``FOR SHARE``), so exactly one of them observes the other: no automated effect survives a takeover.
* **who**: people of the whole brand. Somebody limited to one property takes over single runs of their own property only.
* **release** (hand back): ``active`` ends; the fence does **not** go back, so anything queued before the takeover
  stays invalid. Automation resumes only for runs queued after the release. Audited (``automation.takeover.released``).
"""

from __future__ import annotations

import json
import uuid
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.core.authz import Principal, is_client
from brain_nexus.core.clients import ClientError, is_platform_admin, require_whole_brand

TAKEOVER_ROLES = frozenset({"tenant_admin", "brand_editor", "publisher"})
FENCED = "TAKEOVER_FENCED"
ACTIVE = "TAKEOVER_ACTIVE"


def ensure_row(conn: Connection, tid: str, brand: str) -> None:
    """The fence row exists before any automated run of the brand does (so take/finish always serialize on it)."""
    conn.execute(text("INSERT INTO brand_takeovers (tenant_id, brand_id) VALUES (:t, :b) ON CONFLICT DO NOTHING"),
                 {"t": tid, "b": brand})


def state(conn: Connection, tid: str, brand: str, *, lock: str | None = None) -> dict[str, Any]:
    """Current fence and whether a takeover is active. ``lock``: None, ``share`` or ``update``."""
    sql = "SELECT * FROM brand_takeovers WHERE tenant_id=:t AND brand_id=:b"
    if lock == "share":
        sql += " FOR SHARE"
    elif lock == "update":
        sql += " FOR UPDATE"
    r = conn.execute(text(sql), {"t": tid, "b": brand}).mappings().first()
    return dict(r) if r else {"tenant_id": tid, "brand_id": brand, "fence": 0, "active": False, "version": 0}


def run_fence(run: dict[str, Any]) -> int:
    return int((run.get("detail") or {}).get("takeover_fence") or 0)


def is_stale(conn: Connection, tid: str, brand: str, run: dict[str, Any], *, lock: str | None = None) -> bool:
    st = state(conn, tid, brand, lock=lock)
    return bool(st["active"]) or run_fence(run) != int(st["fence"]) or in_own_hands(conn, run, lock=lock)


def in_own_hands(conn: Connection, run: dict[str, Any], *, lock: str | None = None) -> bool:
    """Mission 45: a person took this one run over. Read again from the row: it can happen while a worker is busy with it."""
    if not run.get("run_id"):
        return False
    return bool(conn.execute(text("SELECT detail ? 'own_hands' FROM automation_runs WHERE run_id = CAST(:r AS uuid)" + (" FOR SHARE" if lock == "share" else "")),
                             {"r": str(run["run_id"])}).scalar())


def waiting_approval_id(detail: dict[str, Any] | None) -> str | None:
    w = ((detail or {}).get("result") or {}).get("waiting_for")
    aid = w.get("approval_id") if isinstance(w, dict) else None
    try:
        return str(uuid.UUID(str(aid))) if aid else None
    except ValueError:
        return None


def revoke_pending(conn: Connection, approval_id: str | None, actor: str, why: str) -> bool:
    if not approval_id:
        return False
    return conn.execute(text(
        "UPDATE approvals SET decision='REVOKED', revoked_by=:a, revoked_reason=:r, revoked_at=now()"
        " WHERE approval_id=:i AND decision='PENDING' RETURNING approval_id"),
        {"a": actor, "r": why[:500], "i": uuid.UUID(approval_id)}).first() is not None


def automated_run_for_approval(conn: Connection, tid: str, approval_id: str) -> dict[str, Any] | None:
    r = conn.execute(text(
        "SELECT * FROM automation_runs WHERE tenant_id=:t"
        " AND detail->'result'->'waiting_for'->>'approval_id' = :a LIMIT 1"), {"t": tid, "a": approval_id}
    ).mappings().first()
    return dict(r) if r else None


def _authorize(p: Principal, tid: str, brand: str) -> None:
    if is_client(p) or not p.human:
        raise ClientError(403, "FORBIDDEN", "only a human internal operator can take over or hand back automation")
    if p.scope.tenant_id != tid or p.scope.brand_id not in (None, brand):
        raise ClientError(403, "SCOPE_DENIED", "brand is outside the authenticated scope")
    if not p.roles & TAKEOVER_ROLES:
        raise ClientError(403, "FORBIDDEN", f"one of the roles {sorted(TAKEOVER_ROLES)} is required")


def view(st: dict[str, Any]) -> dict[str, Any]:
    from brain_nexus.core.clients import _iso

    return {"tenant_id": st["tenant_id"], "brand_id": st["brand_id"], "fence": int(st["fence"]),
            "active": bool(st["active"]), "taken_by": st.get("taken_by"), "reason": st.get("reason"),
            "taken_at": _iso(st.get("taken_at")), "released_by": st.get("released_by"),
            "released_at": _iso(st.get("released_at")), "version": int(st.get("version") or 0)}


class TakeoverStore:
    def __init__(self, db: Any, audit_fn: Any):
        self.db = db
        self._audit = audit_fn  # (conn, tenant, brand, actor, event, ref, detail)

    def get(self, p: Principal, tid: str, brand: str) -> dict[str, Any]:
        # Mission 45: a platform administrator may see who has control; taking over stays with the client (``_authorize``)
        if not is_platform_admin(p) and (p.scope.tenant_id != tid or p.scope.brand_id not in (None, brand)):
            raise ClientError(403, "SCOPE_DENIED", "brand is outside the authenticated scope")
        with self.db.scoped(tid) as conn:
            self._brand(conn, tid, brand)
            return view(state(conn, tid, brand))

    @staticmethod
    def _brand(conn: Connection, tid: str, brand: str) -> None:
        if conn.execute(text("SELECT 1 FROM brands WHERE tenant_id=:t AND brand_id=:b"),
                        {"t": tid, "b": brand}).first() is None:
            raise ClientError(404, "NOT_FOUND", "brand not found")

    def take(self, p: Principal, tid: str, brand: str, reason: str) -> dict[str, Any]:
        _authorize(p, tid, brand)
        require_whole_brand(p)
        reason = (reason or "").strip()
        if not 1 <= len(reason) <= 500:
            raise ClientError(422, "VALIDATION_FAILED", "a reason (1..500 characters) is required")
        with self.db.scoped(tid) as conn:
            self._brand(conn, tid, brand)
            ensure_row(conn, tid, brand)
            cur = state(conn, tid, brand, lock="update")
            if cur["active"]:
                raise ClientError(409, "TAKEOVER_ALREADY_ACTIVE", "a manual takeover of this brand is already active",
                                  {"fence": int(cur["fence"]), "taken_by": cur["taken_by"]})
            fence = int(cur["fence"]) + 1
            conn.execute(text(
                "UPDATE brand_takeovers SET fence=:f, active=true, taken_by=:a, reason=:r, taken_at=now(),"
                " released_by=NULL, released_at=NULL, version=version+1, updated_at=now()"
                " WHERE tenant_id=:t AND brand_id=:b"), {"f": fence, "a": p.actor_id, "r": reason, "t": tid, "b": brand})
            revoked, held = [], []
            for r in conn.execute(text(
                    "SELECT run_id, status, detail FROM automation_runs WHERE tenant_id=:t AND brand_id=:b"
                    " AND status IN ('queued','awaiting_approval') FOR UPDATE"), {"t": tid, "b": brand}).mappings():
                aid = waiting_approval_id(r["detail"])
                if revoke_pending(conn, aid, p.actor_id, f"manual takeover (fence {fence}): {reason}"):
                    revoked.append(aid)
                conn.execute(text(
                    "UPDATE automation_runs SET status='held', error_code=:e, finished_at=coalesce(finished_at, now()),"
                    " detail = detail || CAST(:d AS jsonb) WHERE run_id=:r"),
                    {"e": FENCED, "r": r["run_id"],
                     "d": json.dumps({"takeover": {"fence": fence, "from": r["status"], "by": p.actor_id}})})
                held.append(str(r["run_id"]))
            self._audit(conn, tid, brand, p.actor_id, "automation.takeover.started", f"{tid}/{brand}",
                        {"fence": fence, "reason": reason, "runs_held": held, "approvals_revoked": revoked})
            out = view(state(conn, tid, brand))
        return {**out, "runs_held": held, "approvals_revoked": revoked}

    def take_run(self, p: Principal, tid: str, run_id: str, reason: str) -> dict[str, Any]:
        """One run only (Mission 45, build task T06): the automation and its other runs go on. Its open approval request is
        withdrawn; a run under way ends its step and is then held, so nothing of it goes further by itself. The person works on
        the piece from here. Handing back is a retry of the run: a new attempt, the old one stays as it is."""
        reason = (reason or "").strip()
        if not 1 <= len(reason) <= 500:
            raise ClientError(422, "VALIDATION_FAILED", "a reason (1..500 characters) is required")
        try:
            rid = uuid.UUID(run_id)
        except ValueError:
            raise ClientError(404, "NOT_FOUND", "run not found") from None
        with self.db.scoped(tid) as conn:
            r = conn.execute(text("SELECT run_id, brand_id, status, detail FROM automation_runs WHERE tenant_id=:t AND run_id=:r FOR UPDATE"),
                             {"t": tid, "r": rid}).mappings().first()
            if r is None:
                raise ClientError(404, "NOT_FOUND", "run not found")
            _authorize(p, tid, r["brand_id"])
            if "own_hands" in (r["detail"] or {}):
                raise ClientError(409, "TAKEOVER_ALREADY_ACTIVE", "a person already took this run over", {"taken_by": r["detail"]["own_hands"].get("by")})
            if r["status"] not in ("queued", "running", "awaiting_approval"):
                raise ClientError(409, "RUN_FINISHED", f"the run is {r['status']}")
            aid = waiting_approval_id(r["detail"])
            revoked = revoke_pending(conn, aid, p.actor_id, f"a person took this run over: {reason}")
            now_held = r["status"] != "running"
            conn.execute(text("UPDATE automation_runs SET detail = detail || jsonb_build_object('own_hands', jsonb_build_object('by', CAST(:a AS text), 'reason',"
                              " CAST(:w AS text), 'from', CAST(:s AS text), 'at', to_jsonb(now()))), status = CASE WHEN :h THEN 'held' ELSE status END, error_code ="
                              " CASE WHEN :h THEN :e ELSE error_code END, finished_at = CASE WHEN :h THEN coalesce(finished_at, now()) ELSE finished_at END WHERE run_id=:r"),
                         {"a": p.actor_id, "w": reason, "s": r["status"], "h": now_held, "e": FENCED, "r": rid})
            self._audit(conn, tid, r["brand_id"], p.actor_id, "automation.run_taken_over", str(rid),
                        {"from": r["status"], "reason": reason, "approval_withdrawn": aid if revoked else None})
        return {"run_id": str(rid), "status": "held" if now_held else "running", "approval_withdrawn": revoked,
                "message": "The run stopped here; the piece is yours." if now_held else "The step under way ends first; then the run stops and the piece is yours."}

    def release(self, p: Principal, tid: str, brand: str, expected_fence: int) -> dict[str, Any]:
        _authorize(p, tid, brand)
        require_whole_brand(p)
        with self.db.scoped(tid) as conn:
            self._brand(conn, tid, brand)
            cur = state(conn, tid, brand, lock="update")
            if not cur["active"]:
                raise ClientError(409, "TAKEOVER_NOT_ACTIVE", "no manual takeover of this brand is active")
            if int(cur["fence"]) != int(expected_fence):
                raise ClientError(409, "FENCE_CONFLICT", "the takeover changed since it was read",
                                  {"fence": int(cur["fence"])})
            conn.execute(text(
                "UPDATE brand_takeovers SET active=false, released_by=:a, released_at=now(), version=version+1,"
                " updated_at=now() WHERE tenant_id=:t AND brand_id=:b"), {"a": p.actor_id, "t": tid, "b": brand})
            self._audit(conn, tid, brand, p.actor_id, "automation.takeover.released", f"{tid}/{brand}",
                        {"fence": int(cur["fence"]), "taken_by": cur["taken_by"]})
            return view(state(conn, tid, brand))


__all__ = ["TakeoverStore", "in_own_hands", "ensure_row", "state", "is_stale", "run_fence", "waiting_approval_id",
           "revoke_pending", "automated_run_for_approval", "view", "FENCED", "ACTIVE", "TAKEOVER_ROLES"]
