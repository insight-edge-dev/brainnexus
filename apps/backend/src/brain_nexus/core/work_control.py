"""Stop and resume work (Mission 45, T15/T44; sandbox, pre-T00). Migration 0068.

A platform administrator stops all clients, one client, one brand, one platform or one provider, with a reason, and ends
the stop again. The stop is the switch every worker already reads (``kill_switches``); the application role cannot write
that table, a trigger of ``work_pauses`` does. What a stop of all, a client or a brand means:

* nothing new starts: ``ClientStore.require_executable`` (every start of work) and the start of a production run refuse
  with ``WORK_PAUSED``; a schedule records its slot as skipped, it is not made up for later;
* a run in progress finishes the step it is in and waits (``run_stop``, asked before every step). A step the stop reached
  into is run again afterwards under the same keys, so nothing is ordered twice;
* no provider request and no publication leaves (the gateway and the publish gate read the same switch).

``resume`` ends the stop, ``after_resume`` hands what waited back to the workers. A stop that belongs to an incident
(``ref``) is ended only by the incident.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import Connection, text
from sqlalchemy.exc import IntegrityError

from brain_nexus.core.authz import Principal

PAUSED = "WORK_PAUSED"
TAKEN_OVER = "PIECE_TAKEN_OVER"
STOP_STAGES = ("paused", "taken_over")  # ``waiting_for.stage`` of a production run a person stopped
LEVELS = ("global", "tenant", "brand", "platform", "provider")
WHAT = {"global": "All work of all clients", "tenant": "All work of this client", "brand": "All work of this brand"}
COLS = ("pause_id, tenant_id, level, key, brand_id, reason, client_message, ref, paused_by, paused_at, resumed_by,"
        " resumed_at, resume_reason")
HAND_OVER_LIMIT = 200


# ---- what every worker asks -------------------------------------------------------------------------------------------
def stop(conn: Connection, tenant: str, brand: str | None = None) -> dict[str, Any] | None:
    """The widest stop in force for this client (and brand; without one: the brand of the transaction), or None."""
    level = conn.execute(text(
        "SELECT level FROM kill_switches WHERE enabled = false AND ((level='global' AND key='*') OR"
        " (level='tenant' AND key=:t) OR (level='brand' AND key=coalesce(:b, current_setting('app.brand_id', true))))"
        " ORDER BY array_position(ARRAY['global','tenant','brand'], level) LIMIT 1"), {"t": tenant, "b": brand}).scalar()
    return None if level is None else {
        "stage": "paused", "code": PAUSED, "level": level,
        "message": f"{WHAT[level]} is stopped by a platform administrator. It goes on when the stop ends."}


def require_running(conn: Connection, tenant: str, brand: str | None = None) -> None:
    from brain_nexus.core.clients import ClientError

    if (no := stop(conn, tenant, brand)) is not None:
        raise ClientError(409, no["code"], no["message"], {"level": no["level"]})


def run_stop(conn: Connection, tenant: str, brand: str, run_id: str) -> dict[str, Any] | None:
    """Why a production run starts no further step now: a stop, or a person who has taken over this piece."""
    if (no := stop(conn, tenant, brand)) is not None:
        return no
    held = conn.execute(text("SELECT holder FROM piece_takeovers WHERE tenant_id=:t AND production_run_id=:r AND active"),
                        {"t": tenant, "r": uuid.UUID(str(run_id))}).scalar()
    return None if held is None else {
        "stage": "taken_over", "code": TAKEN_OVER, "holder": held,
        "message": "A person has taken over this piece. The automation waits until it is handed back."}


# ---- stop and resume ----------------------------------------------------------------------------------------------------
class _Claim:
    """Another row-security claim inside the caller's transaction; the caller's own comes back at the end."""

    def __init__(self, conn: Connection):
        self.conn = conn

    def __enter__(self) -> None:
        self.before = self.conn.execute(text(
            "SELECT coalesce(current_setting('app.tenant_id', true), ''), coalesce(current_setting('app.brand_id', true), ''),"
            " coalesce(current_setting('app.platform_admin', true), '')")).one()

    def __exit__(self, kind: Any, *_: Any) -> None:
        if kind is None:  # after an error the transaction is over
            self.conn.execute(text("SELECT set_config('app.tenant_id', :t, true), set_config('app.brand_id', :b, true),"
                                   " set_config('app.platform_admin', :p, true)"), dict(zip("tbp", self.before, strict=True)))


def _reason(reason: str) -> str:
    from brain_nexus.core.clients import ClientError
    from brain_nexus.core.redaction import secret_kinds

    out = " ".join((reason or "").split())
    if not 5 <= len(out) <= 500:
        raise ClientError(422, "VALIDATION_FAILED", "a reason of 5 to 500 characters is required")
    if secret_kinds(out):
        raise ClientError(422, "SECRET_REFUSED", "the reason looks like it contains a credential")
    return out


def _store(settings: Any) -> Any:
    from brain_nexus.config.settings import load_settings
    from brain_nexus.core.clients import ClientStore

    return ClientStore(None, settings or load_settings())  # type: ignore[arg-type]  # only its audit writer is used


def pause(conn: Connection, principal: Principal, *, level: str, key: str, reason: str, tenant_id: str | None = None,
          ref: str | None = None, client_message: str | None = None, settings: Any = None) -> str:
    """Stop work; returns the id of the stop. In the caller's transaction."""
    from brain_nexus.core.clients import ClientError, ClientStore, claim, operator_tenant, require_platform_admin

    require_platform_admin(principal)
    why, said = _reason(reason), " ".join((client_message or "").split()) or None
    if level not in LEVELS or not key or (level == "global") != (key == "*"):
        raise ClientError(422, "VALIDATION_FAILED", "unknown target of a stop")
    if said is not None and not 3 <= len(said) <= 300:
        raise ClientError(422, "VALIDATION_FAILED", "the message for the client has 3 to 300 characters")
    owner = key if level == "tenant" else tenant_id if level == "brand" else operator_tenant()
    if not owner or level == "tenant" and tenant_id not in (None, key):
        raise ClientError(422, "VALIDATION_FAILED", "the client is required for the stop of a brand")
    if level in ("tenant", "brand") and owner == operator_tenant():
        raise ClientError(422, "VALIDATION_FAILED", "the platform operator is not a client")
    with _Claim(conn):
        claim(conn, owner, platform=True)
        if owner == operator_tenant():
            ClientStore.ensure_operator_in(conn)
        found = conn.execute(text("SELECT 1 FROM tenants WHERE tenant_id=:t"), {"t": owner}).first() if level != "brand" else \
            conn.execute(text("SELECT 1 FROM brands WHERE tenant_id=:t AND brand_id=:b"), {"t": owner, "b": key}).first()
        if found is None:
            raise ClientError(404, "NOT_FOUND", "client not found" if level != "brand" else "brand not found")
        try:
            with conn.begin_nested():
                pid = str(conn.execute(text(
                    "INSERT INTO work_pauses (tenant_id, level, key, brand_id, reason, client_message, ref, paused_by)"
                    " VALUES (:t, :l, :k, :b, :r, :m, :ref, :by) RETURNING pause_id"),
                    {"t": owner, "l": level, "k": key, "b": key if level == "brand" else None, "r": why, "m": said, "ref": ref,
                     "by": principal.actor_id}).scalar_one())
        except IntegrityError as e:
            on_server = "STOPPED_ON_THE_SERVER" in str(e.orig)
            raise ClientError(409, "ALREADY_STOPPED", "this was stopped on the server; only the server can start it again"
                              if on_server else "this is stopped already", {"on_the_server": on_server}) from None
        _store(settings)._audit_both(conn, principal, owner, "work.stopped",
                                     {"pause_id": pid, "level": level, "key": key, "reason": why, "ref": ref})
    return pid


def resume(conn: Connection, principal: Principal, pause_id: str, *, reason: str, ref: str | None = None,
           settings: Any = None) -> dict[str, Any]:
    """End a stop. In the caller's transaction; ``after_resume`` follows once it is committed."""
    from brain_nexus.core.clients import ClientError, ClientStore, claim, operator_tenant, require_platform_admin, row

    require_platform_admin(principal)
    why = _reason(reason)
    try:
        pid = uuid.UUID(str(pause_id))
    except ValueError:
        raise ClientError(404, "NOT_FOUND", "stop not found") from None
    with _Claim(conn):
        for owner in (operator_tenant(), *ClientStore.tenant_ids_in(conn)):
            claim(conn, owner, platform=True)
            r = conn.execute(text(f"SELECT {COLS} FROM work_pauses WHERE pause_id=:p AND tenant_id=:t FOR UPDATE"),
                             {"p": pid, "t": owner}).mappings().first()
            if r is not None:
                break
        else:
            raise ClientError(404, "NOT_FOUND", "stop not found")
        if r["resumed_at"] is not None:
            raise ClientError(409, "PAUSE_ENDED", "this stop has ended already")
        if (r["ref"] or None) != (ref or None):
            raise ClientError(409, "INCIDENT_HOLDS_THE_STOP", "this stop belongs to an incident; the incident ends it",
                              {"ref": r["ref"]})
        out = row(conn.execute(text(
            "UPDATE work_pauses SET resumed_by=:a, resumed_at=clock_timestamp(), resume_reason=:r WHERE pause_id=:p"
            f" RETURNING {COLS}"), {"a": principal.actor_id, "r": why, "p": pid}).mappings().one())
        _store(settings)._audit_both(conn, principal, owner, "work.resumed",
                                     {"pause_id": out["pause_id"], "level": out["level"], "key": out["key"], "reason": why})
    return out


def after_resume(db: Any, ended: dict[str, Any]) -> dict[str, int]:
    """After the commit: what waited goes back to the workers. Never raises; the scheduler's next pass takes what is left."""
    from brain_nexus.core.clients import ClientStore

    n = {"runs": 0, "decided": 0, "productions": 0}
    if ended["level"] not in ("global", "tenant", "brand"):
        return n
    tenants = ClientStore(db, None).tenant_ids() if ended["level"] == "global" else [ended["tenant_id"]]  # type: ignore[arg-type]
    for t in tenants:
        try:
            _hand_back(db, t, ended.get("brand_id"), n)
        except Exception:  # noqa: BLE001 - one client's trouble never keeps the others stopped
            continue
    return n


def _hand_back(db: Any, t: str, only: str | None, n: dict[str, int]) -> None:
    from brain_nexus.agents.central_brain import production_b9c_handover as HO
    from brain_nexus.workflows.automation import continuation
    from brain_nexus.workflows.automation.runs import start_run_workflow

    a = {"t": t, "b": only, "n": HAND_OVER_LIMIT, "e": PAUSED}
    with db.scoped(t) as conn:
        brands = [b for b in conn.execute(text("SELECT brand_id FROM brands WHERE tenant_id=:t AND (CAST(:b AS text) IS NULL"
                                               " OR brand_id=:b)"), a).scalars() if stop(conn, t, b) is None]
        a["bs"] = brands
        queued = [str(r) for r in conn.execute(text(
            "UPDATE automation_runs SET error_code=NULL WHERE run_id IN (SELECT run_id FROM automation_runs WHERE tenant_id=:t"
            " AND brand_id = ANY(:bs) AND status='queued' AND error_code=:e ORDER BY priority, created_at LIMIT :n)"
            " RETURNING run_id"), a).scalars()]
        # nothing waits for the stop any more: the workers' own look for queued runs finds these again as well
        made = [dict(r) for r in conn.execute(text(
            "UPDATE brain_executions SET result = jsonb_set(result, '{waiting_for}', 'null'::jsonb), updated_at=now()"
            " WHERE tenant_id=:t AND brand_id = ANY(:bs) AND status='RUNNING' AND objective->>'kind'='production_run_b9c'"
            " AND result->'waiting_for'->>'stage'='paused' RETURNING tenant_id, brand_id, execution_id, objective, result,"
            " status"), a).mappings()]
    n["runs"] += len(queued)
    n["productions"] += len(made)
    for r in queued:
        if start_run_workflow(t, r) is None:
            break  # Temporal is away: the scheduler's next pass takes the queued runs
    for r in made:
        if HO.waits_for_worker(r) and HO.hand_over(r) is None:
            break
    for r in continuation.decided(_Decided(db), t, HAND_OVER_LIMIT):
        n["decided"] += 1
        if start_run_workflow(t, r, resume=True) is None:
            break


class _Decided:
    def __init__(self, db: Any):
        self.db = db


# ---- the page -------------------------------------------------------------------------------------------------------------
_COUNTS = (
    "SELECT (SELECT count(*) FROM automation_runs WHERE {w} AND status='running')"
    " + (SELECT count(*) FROM brain_executions WHERE {w} AND status='RUNNING' AND objective->>'kind'='production_run_b9c' AND"
    " coalesce(idempotency_key, '') NOT LIKE 'production-b9c:automation:%' AND"
    " coalesce(result->'waiting_for', 'null'::jsonb) = 'null'::jsonb) AS running,"
    " (SELECT count(*) FROM automation_runs WHERE {w} AND status='queued')"
    " + (SELECT count(*) FROM brain_executions WHERE {w} AND objective->>'kind'='production_run_b9c' AND"
    " coalesce(idempotency_key, '') NOT LIKE 'production-b9c:automation:%' AND (status='PLANNED' OR status='RUNNING' AND"
    " result->'waiting_for'->>'stage'='paused')) AS waiting,"
    " (SELECT count(*) FROM automation_schedules WHERE {w} AND status='active') AS schedules,"
    " (SELECT count(*) FROM publication_jobs WHERE {w} AND state IN ('PENDING', 'DELIVERING')) AS publications")
KEYS = ("running", "waiting", "schedules", "publications")


class WorkStops:
    """Read and write the stops for the pages. Clients read their own; only the platform administrator writes."""

    def __init__(self, db: Any, settings: Any):
        self.db, self.settings = db, settings

    def _affected(self, conn: Connection, level: str, tenant: str | None, brand: str | None) -> dict[str, int]:
        from brain_nexus.core.clients import ClientStore, claim

        out = dict.fromkeys(KEYS, 0)
        for t in [tenant] if level != "global" else ClientStore.tenant_ids_in(conn):
            claim(conn, t, platform=True)
            w = "tenant_id=:t" + (" AND brand_id=:b" if brand else "")
            for k, v in conn.execute(text(_COUNTS.format(w=w)), {"t": t, "b": brand}).mappings().one().items():
                out[k] += int(v)
        return out

    def preview(self, p: Principal, level: str, tenant: str | None, brand: str | None) -> dict[str, Any]:
        from brain_nexus.core.clients import ClientError, operator_tenant, require_platform_admin

        require_platform_admin(p)
        if (level != "global" and not tenant) or (level == "brand" and not brand):
            raise ClientError(422, "VALIDATION_FAILED", "name the client (and the brand) of this stop")
        with self.db.scoped(operator_tenant()) as conn:
            return {"level": level, "tenant_id": tenant, "brand_id": brand,
                    "affected": self._affected(conn, level, tenant, brand if level == "brand" else None)}

    def list(self, p: Principal) -> dict[str, Any]:
        from brain_nexus.core.clients import ClientStore, claim, is_platform_admin, operator_tenant, row

        admin = is_platform_admin(p)
        found: list[dict[str, Any]] = []
        recent: list[dict[str, Any]] = []
        with self.db.scoped(p.scope.tenant_id, None if admin else p.scope.brand_id) as conn:
            for t in dict.fromkeys([operator_tenant(), *ClientStore.tenant_ids_in(conn)]) if admin else [p.scope.tenant_id]:
                claim(conn, t, None if admin else p.scope.brand_id, platform=admin)
                name = conn.execute(text("SELECT coalesce(display_name, name) FROM tenants WHERE tenant_id=:t"), {"t": t}).scalar()
                mine = "w.tenant_id=:t" if admin else "true"  # row security: the client's own and those of the installation
                rows = [row(r) for r in conn.execute(text(
                    f"SELECT {', '.join('w.' + c for c in COLS.split(', '))}, b.name AS brand_name FROM work_pauses w"
                    f" LEFT JOIN brands b USING (brand_id) WHERE {mine} AND"
                    " (w.resumed_at IS NULL OR w.resumed_at > now() - interval '30 days')"
                    " ORDER BY w.paused_at DESC LIMIT 50"), {"t": t}).mappings()]
                for r in rows:
                    r["client_name"] = None if r["level"] not in ("tenant", "brand") else name
                    (found if r["resumed_at"] is None else recent).append(r)
            if admin:
                for r in found:
                    r["affected"] = self._affected(conn, r["level"], r["tenant_id"], r["brand_id"]) \
                        if r["level"] in ("global", "tenant", "brand") else None
                known = {(r["level"], r["key"]) for r in found}
                server = [{"level": x[0], "key": x[1]} for x in conn.execute(text(
                    "SELECT level, key FROM kill_switches WHERE NOT enabled ORDER BY level, key")) if tuple(x) not in known]
            else:
                no = stop(conn, p.scope.tenant_id, p.scope.brand_id)
                server = [{"level": no["level"], "key": ""}] if no and not any(r["level"] == no["level"] for r in found) else []
        for r in (*found, *recent):
            r["may_end"] = admin and r["resumed_at"] is None and not str(r["ref"] or "").startswith("incident:")
            if not admin:  # why the platform stopped something, and who did it, is not for the client
                r.update(reason=None, paused_by=None, resumed_by=None, resume_reason=None, ref=None, affected=None)
        return {"active": found, "recent": sorted(recent, key=lambda r: r["resumed_at"], reverse=True)[:20] if admin else [],
                "on_the_server": server, "may_stop": admin}

    def begin(self, p: Principal, *, level: str, tenant_id: str | None, brand_id: str | None, reason: str,
              client_message: str | None, confirm: str) -> dict[str, Any]:
        from brain_nexus.core.clients import ClientError, operator_tenant, require_platform_admin

        require_platform_admin(p)
        key = {"global": "*", "tenant": tenant_id, "brand": brand_id}[level]
        if not key or (level == "brand" and not tenant_id):
            raise ClientError(422, "VALIDATION_FAILED", "name the client (and the brand) of this stop")
        if confirm != ("ALL" if level == "global" else key):
            raise ClientError(409, "CONFIRMATION_REQUIRED", "confirm exactly what is to be stopped")
        with self.db.scoped(operator_tenant()) as conn:
            pid = pause(conn, p, level=level, key=key, reason=reason, tenant_id=tenant_id if level != "global" else None,
                        client_message=client_message, settings=self.settings)
        return next(r for r in self.list(p)["active"] if r["pause_id"] == pid)

    def end(self, p: Principal, pause_id: str, reason: str) -> dict[str, Any]:
        from brain_nexus.core.clients import operator_tenant, require_platform_admin

        require_platform_admin(p)
        with self.db.scoped(operator_tenant()) as conn:
            ended = resume(conn, p, pause_id, reason=reason, settings=self.settings)
        return {"pause_id": ended["pause_id"], "resumed_at": ended["resumed_at"], "handed_back": after_resume(self.db, ended)}


__all__ = ["LEVELS", "PAUSED", "STOP_STAGES", "TAKEN_OVER", "WorkStops", "after_resume", "pause", "require_running", "resume",
           "run_stop", "stop"]
