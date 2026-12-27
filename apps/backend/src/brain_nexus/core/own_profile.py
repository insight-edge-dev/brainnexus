"""The profile a person sees and edits of the own account (Mission 45, UI criterion 02; PROPOSED beyond RC4).

The name that other people of the client read is ``client_team_members.display_name``. Its owner may change it, nobody else
through this module; every record keeps pointing to ``actor_id``, so a new name rewrites no history. A name that another
person of the client carries is refused: nobody can look like a colleague. Roles, brands and status are not touched here.
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.config.settings import Settings
from brain_nexus.core.authz import Principal, is_client
from brain_nexus.core.clients import ClientError, ClientStore
from brain_nexus.infra.db import Database

NO_LIST = "Your account is not in the team list of a client, so no name is kept for it."


def clean_name(value: str) -> str:
    """One line of visible characters; what could hide or turn the text around is refused."""
    name = " ".join(value.split())
    if not name or len(name) > 80 or any(unicodedata.category(c).startswith("C") for c in name):
        raise ClientError(422, "NAME_INVALID", "Write a name of 1 to 80 visible characters.")
    return name


@dataclass
class OwnProfile:
    db: Database
    settings: Settings

    @staticmethod
    def _member(conn: Connection, p: Principal, lock: bool = False) -> Any:
        return conn.execute(text("SELECT display_name, version, status FROM client_team_members WHERE tenant_id=:t AND"
                                 " actor_id=:a" + (" FOR UPDATE" if lock else "")),
                            {"t": p.scope.tenant_id, "a": p.actor_id}).mappings().first()

    @staticmethod
    def _refusal(p: Principal, member: Any) -> str | None:
        if not p.human:
            return "Only a person has a name here."
        if is_client(p):
            return "This access reads only. An administrator of your client can change the name."
        if member is None:
            return NO_LIST
        return None if member["status"] == "active" else "This account is not active."

    def _view(self, conn: Connection, p: Principal) -> dict[str, Any]:
        member = self._member(conn, p)
        t, b = p.scope.tenant_id, p.scope.brand_id
        brands = conn.execute(text("SELECT brand_id, name FROM brands WHERE tenant_id=:t AND (CAST(:b AS text) IS NULL OR"
                                   " brand_id=:b) ORDER BY name LIMIT 200"), {"t": t, "b": b}).mappings()
        client = conn.execute(text("SELECT coalesce(display_name, name) FROM tenants WHERE tenant_id=:t"), {"t": t}).scalar()
        why = self._refusal(p, member)
        return {"actor_id": p.actor_id, "display_name": member and member["display_name"],
                "version": member and member["version"], "client_name": client, "every_brand": b is None,
                "brands": [dict(r) for r in brands], "may_rename": why is None, "reason": why}

    def read(self, p: Principal) -> dict[str, Any]:
        with self.db.scoped(p.scope.tenant_id) as conn:
            return self._view(conn, p)

    def rename(self, p: Principal, name: str, expected_version: int) -> dict[str, Any]:
        new, t = clean_name(name), p.scope.tenant_id
        with self.db.scoped(t) as conn:
            conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('team:' || :t))"), {"t": t})  # as every change of a team
            member = self._member(conn, p, lock=True)
            if why := self._refusal(p, member):
                raise ClientError(403, "NAME_NOT_EDITABLE", why)
            if member["version"] != expected_version:
                raise ClientError(409, "VERSION_CONFLICT", "The entry changed since you opened the page. Load it again.",
                                  {"version": member["version"]})
            taken = conn.execute(text("SELECT 1 FROM client_team_members WHERE tenant_id=:t AND actor_id<>:a AND"
                                      " lower(display_name)=lower(:n)"), {"t": t, "a": p.actor_id, "n": new}).first()
            if taken:
                raise ClientError(409, "NAME_TAKEN", "Another person of your client has this name. Add something that tells you apart.")
            if new != member["display_name"]:
                conn.execute(text("UPDATE client_team_members SET display_name=:n, version=version+1, updated_by=:a,"
                                  " updated_at=now() WHERE tenant_id=:t AND actor_id=:a"), {"n": new, "t": t, "a": p.actor_id})
                ClientStore(self.db, self.settings)._audit_both(conn, p, t, "team.member_renamed_self", {"member": p.actor_id})
            return self._view(conn, p)


__all__ = ["OwnProfile", "clean_name"]
