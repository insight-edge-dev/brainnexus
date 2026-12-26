"""Record of an incident: scope, stopped work, repair, and closing by a second person (Mission 45; sandbox, pre-T00).

open -> repaired -> closed. Whoever opened or repaired it cannot close it (checked here and by the database). ``freeze`` stops
the work of the scope through ``core.work_control``, the one switch of the application. Only ``release`` lets it go on, before
or after the closing, with its own reason: a closed incident never starts work by itself, and it never changes a publication
or its receipt. A repair that did not hold is refused and the incident is open again. Nothing is ever deleted.

Who: a platform administrator, a person. A client's staff see the incidents of their client.
"""

from __future__ import annotations

import importlib
import json
import uuid
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.core.approval_decision import human_key
from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import ClientError, ClientStore, is_platform_admin, operator_tenant, row
from brain_nexus.core.redaction import redact

PLATFORM_LEVELS, CLIENT_LEVELS = ("global", "platform", "provider"), ("tenant", "brand")
PLATFORMS = ("youtube", "whatsapp", "facebook", "instagram", "linkedin", "x", "telegram")


def _switch() -> Any:
    try:
        return importlib.import_module("brain_nexus.core.work_control")
    except ModuleNotFoundError:
        raise ClientError(503, "STOP_NOT_AVAILABLE", "this version of the application cannot stop work from an incident yet") from None


class Incidents:
    def __init__(self, db: Any, settings: Any):
        self.db, self.store = db, ClientStore(db, settings)

    @staticmethod
    def _person(p: Principal) -> None:
        if not is_platform_admin(p):
            raise ClientError(403, "PLATFORM_ADMIN_REQUIRED", "only a platform administrator, a person, handles incidents")

    @staticmethod
    def _plain(**v: str) -> None:
        for k, x in v.items():
            if redact(x) != x:
                raise ClientError(422, "SECRET_REFUSED", f"{k} looks like it contains a key or a password")

    def _event(self, conn: Connection, i: dict[str, Any], event: str, actor: str, **detail: Any) -> None:
        conn.execute(text("INSERT INTO guardian_incident_events (tenant_id, incident_id, event, detail, actor) VALUES (:t, :i, :e,"
                          " CAST(:d AS jsonb), :by)"), {"t": i["tenant_id"], "i": i["incident_id"], "e": event, "by": actor,
                                                       "d": json.dumps(detail, default=str)})
        self.store._audit(conn, i["tenant_id"], actor, f"guardian.incident_{event}", str(i["incident_id"]),
                          {"scope": f"{i['scope_level']}:{i['scope_key']}", "severity": i["severity"]})

    def _find(self, conn: Connection, tenant: str, incident_id: str, *, lock: bool = True) -> dict[str, Any]:
        r = conn.execute(text("SELECT * FROM guardian_incidents WHERE tenant_id=:t AND incident_id=:i" + (" FOR UPDATE" if lock else "")),
                         {"t": tenant, "i": uuid.UUID(incident_id)}).mappings().first()
        if r is None:
            raise ClientError(404, "NOT_FOUND", "incident not found")
        return dict(r)

    @staticmethod
    def _set(conn: Connection, i: dict[str, Any], **cols: Any) -> dict[str, Any]:
        sets = ", ".join(f"{k}=:{k}" if v != "NOW" else f"{k}=clock_timestamp()" for k, v in cols.items())
        return dict(conn.execute(text(f"UPDATE guardian_incidents SET {sets} WHERE incident_id=:i RETURNING *"),
                                 {**{k: v for k, v in cols.items() if v != "NOW"}, "i": i["incident_id"]}).mappings().one())

    # ---- actions -----------------------------------------------------------------------------------------------
    def open(self, p: Principal, body: dict[str, Any]) -> dict[str, Any]:
        self._person(p)
        self._plain(title=body["title"], what_happened=body["what_happened"])
        lv, key = body["scope_level"], (body.get("scope_key") or "").strip()
        t = body.get("tenant_id") if lv in CLIENT_LEVELS else operator_tenant()
        if lv in CLIENT_LEVELS and not t:
            raise ClientError(422, "VALIDATION_FAILED", "name the client")
        key = "*" if lv == "global" else t if lv == "tenant" else key
        if not key or (lv == "platform" and key not in PLATFORMS):
            raise ClientError(422, "VALIDATION_FAILED", "say what is concerned")
        if lv in CLIENT_LEVELS and t not in self.store.tenant_ids():
            raise ClientError(404, "NOT_FOUND", "client not found")
        self.store.ensure_operator()
        with self.db.scoped(t) as conn:
            if lv == "brand" and conn.execute(text("SELECT 1 FROM brands WHERE tenant_id=:t AND brand_id=:b"),
                                              {"t": t, "b": key}).first() is None:
                raise ClientError(404, "NOT_FOUND", "brand not found")
            alert = uuid.UUID(body["alert_id"]) if body.get("alert_id") else None
            if alert and conn.execute(text("SELECT 1 FROM guardian_alerts WHERE tenant_id=:t AND alert_id=:a"),
                                      {"t": t, "a": alert}).first() is None:
                raise ClientError(404, "NOT_FOUND", "alert not found")
            i = dict(conn.execute(text(
                "INSERT INTO guardian_incidents (tenant_id, brand_id, title, severity, what_happened, scope_level, scope_key, alert_id,"
                " opened_by, opened_key) VALUES (:t, :b, :ti, :s, :w, :l, :k, :a, :by, :hk) RETURNING *"),
                {"t": t, "b": key if lv == "brand" else None, "ti": body["title"].strip(), "s": body["severity"],
                 "w": body["what_happened"].strip(), "l": lv, "k": key, "a": alert, "by": p.actor_id,
                 "hk": human_key(conn, t, p.actor_id, p.user_id)}).mappings().one())
            self._event(conn, i, "opened", p.actor_id, what_happened=i["what_happened"])
        return self.view(i)

    def freeze(self, p: Principal, tenant: str, incident_id: str, reason: str) -> dict[str, Any]:
        """Stop the work of the scope. It stays stopped until ``release``."""
        self._person(p)
        self._plain(reason=reason)
        with self.db.scoped(tenant) as conn:
            i = self._find(conn, tenant, incident_id)
            if i["state"] == "closed":
                raise ClientError(409, "INCIDENT_CLOSED", "a closed incident does not change")
            if i["pause_ref"]:
                raise ClientError(409, "ALREADY_STOPPED", "this incident already stopped the work")
            pid = _switch().pause(conn, p, level=i["scope_level"], key=i["scope_key"], reason=reason, ref=self._ref(i),
                                  tenant_id=i["tenant_id"] if i["scope_level"] in CLIENT_LEVELS else None)
            i = self._set(conn, i, pause_ref=str(pid))
            self._event(conn, i, "work_stopped", p.actor_id, reason=reason, pause=str(pid))
        return self.view(i)

    @staticmethod
    def _ref(i: dict[str, Any]) -> str:
        return f"incident:{i['incident_id']}"

    def _resume(self, conn: Connection, p: Principal, i: dict[str, Any], reason: str) -> tuple[dict[str, Any], Any]:
        done = _switch().resume(conn, p, i["pause_ref"], reason=reason, ref=self._ref(i))
        before, i = i["pause_ref"], self._set(conn, i, pause_ref=None)
        self._event(conn, i, "work_released", p.actor_id, reason=reason, pause=before)
        return i, done

    def _after(self, done: Any) -> None:
        if done is not None and hasattr(_switch(), "after_resume"):
            _switch().after_resume(self.db, done)  # after the commit: what waited may start

    def release(self, p: Principal, tenant: str, incident_id: str, reason: str) -> dict[str, Any]:
        self._person(p)
        self._plain(reason=reason)
        with self.db.scoped(tenant) as conn:
            i = self._find(conn, tenant, incident_id)
            if not i["pause_ref"]:
                raise ClientError(409, "NOT_STOPPED", "this incident did not stop any work")
            i, done = self._resume(conn, p, i, reason)
        self._after(done)
        return self.view(i)

    def note(self, p: Principal, tenant: str, incident_id: str, note: str) -> dict[str, Any]:
        self._person(p)
        self._plain(note=note)
        with self.db.scoped(tenant) as conn:
            i = self._find(conn, tenant, incident_id)
            if i["state"] == "closed":
                raise ClientError(409, "INCIDENT_CLOSED", "a closed incident does not change")
            self._event(conn, i, "note", p.actor_id, note=note)
        return self.view(i)

    def repair(self, p: Principal, tenant: str, incident_id: str, repair: str, proof: str, cause: str) -> dict[str, Any]:
        self._person(p)
        self._plain(repair=repair, proof=proof)
        with self.db.scoped(tenant) as conn:
            i = self._find(conn, tenant, incident_id)
            if i["state"] != "open":
                raise ClientError(409, "WRONG_STATE", "only an open incident is reported as repaired")
            i = self._set(conn, i, state="repaired", repair=repair.strip(), repair_proof=proof.strip(), cause=cause, repaired_by=p.actor_id,
                          repaired_key=human_key(conn, tenant, p.actor_id, p.user_id), repaired_at="NOW")
            self._event(conn, i, "repaired", p.actor_id, repair=repair, proof=proof, cause=cause)
        return self.view(i)

    def _second(self, conn: Connection, p: Principal, i: dict[str, Any]) -> str:
        me = human_key(conn, i["tenant_id"], p.actor_id, p.user_id)
        if me in (i["opened_key"], i["repaired_key"]) or p.actor_id in (i["opened_by"], i["repaired_by"]):
            raise ClientError(403, "SECOND_PERSON_REQUIRED", "another person checks the repair: not the one who opened or repaired it")
        return me

    def refuse_repair(self, p: Principal, tenant: str, incident_id: str, reason: str) -> dict[str, Any]:
        """The check of the repair failed: the incident is open again."""
        self._person(p)
        self._plain(reason=reason)
        with self.db.scoped(tenant) as conn:
            i = self._find(conn, tenant, incident_id)
            if i["state"] != "repaired":
                raise ClientError(409, "WRONG_STATE", "there is no reported repair to check")
            self._second(conn, p, i)
            self._event(conn, i, "repair_refused", p.actor_id, reason=reason, repair=i["repair"], proof=i["repair_proof"],
                        repaired_by=i["repaired_by"])
            i = self._set(conn, i, state="open", repair=None, repair_proof=None, cause=None, repaired_by=None, repaired_key=None, repaired_at=None)
        return self.view(i)

    def close(self, p: Principal, tenant: str, incident_id: str, note: str) -> dict[str, Any]:
        """A second person checked the repair. Work this incident stopped stays stopped until ``release``."""
        self._person(p)
        self._plain(note=note)
        with self.db.scoped(tenant) as conn:
            i = self._find(conn, tenant, incident_id)
            if i["state"] != "repaired":
                raise ClientError(409, "WRONG_STATE", "an incident is closed after its repair")
            me = self._second(conn, p, i)
            i = self._set(conn, i, state="closed", close_note=note.strip(), closed_by=p.actor_id, closed_key=me, closed_at="NOW")
            self._event(conn, i, "closed", p.actor_id, note=note, work_stopped=bool(i["pause_ref"]))
        return self.view(i)

    # ---- reads -------------------------------------------------------------------------------------------------
    @staticmethod
    def view(i: dict[str, Any]) -> dict[str, Any]:
        return {**{k: v for k, v in row(i).items() if not k.endswith("_key") or k == "scope_key"}, "work_stopped": bool(i["pause_ref"])}

    def _named(self, conn: Connection, i: dict[str, Any]) -> dict[str, Any]:
        """The incident with the name of what it concerns, for a person to read."""
        q = {"tenant": "SELECT coalesce(display_name, name) FROM tenants WHERE tenant_id=:t",
             "brand": "SELECT name FROM brands WHERE tenant_id=:t AND brand_id=:k"}.get(i["scope_level"])
        return {**self.view(i), "scope_name": conn.execute(text(q), {"t": i["tenant_id"], "k": i["scope_key"]}).scalar() if q else None}

    def _scope(self, p: Principal, tenant_id: str | None) -> list[str]:
        if is_platform_admin(p):
            return [tenant_id] if tenant_id else list(dict.fromkeys([operator_tenant(), *self.store.tenant_ids()]))
        if tenant_id not in (None, p.scope.tenant_id):
            raise ClientError(403, "SCOPE_DENIED", "client is outside the authenticated scope")
        return [p.scope.tenant_id]

    def list(self, p: Principal, tenant_id: str | None = None, state: str = "all") -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for t in self._scope(p, tenant_id):
            with self.db.scoped(t) as conn:
                out += [self._named(conn, dict(r)) for r in conn.execute(text(
                    "SELECT * FROM guardian_incidents WHERE tenant_id=:t AND (:s = 'all' OR state=:s OR (:s = 'unfinished' AND state"
                    " <> 'closed')) ORDER BY opened_at DESC LIMIT 200"), {"t": t, "s": state}).mappings()]
        if p.scope.brand_id:
            out = [i for i in out if i["brand_id"] in (None, p.scope.brand_id)]
        return sorted(out, key=lambda i: i["opened_at"], reverse=True)[:200]

    def one(self, p: Principal, tenant_id: str | None, incident_id: str) -> dict[str, Any]:
        for t in self._scope(p, tenant_id):
            with self.db.scoped(t) as conn:
                try:
                    i = self._find(conn, t, incident_id, lock=False)
                except ClientError:
                    continue
                if p.scope.brand_id and i["brand_id"] not in (None, p.scope.brand_id):
                    continue
                ev = [row(e) for e in conn.execute(text("SELECT event, detail, actor, at FROM guardian_incident_events WHERE"
                                                        " tenant_id=:t AND incident_id=:i ORDER BY seq LIMIT 500"),
                                                   {"t": t, "i": i["incident_id"]}).mappings()]
                i = self._named(conn, i)
            return {**i, "events": ev}
        raise ClientError(404, "NOT_FOUND", "incident not found")


__all__ = ["Incidents"]
