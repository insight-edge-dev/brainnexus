"""The profile of a channel (Mission 45, C045): what it says about itself, where it links to, which account of the platform is meant,
who looks after it and who can get it back when access is lost. It also says what people get from the channel (its promise), how often it
posts, which series it keeps, and who is behind it (C061, C095).

One person writes a version, another one decides about it; the newest approved version counts. A link is one the brand has approved
as a page of its own. A person named here has to be an active member of the team who may work for the brand; whoever leaves is
shown as missing and nobody is put in their place. A promise that lures people with a gift, orders them to follow or guarantees a result is
refused. A work run may have drafted words for it: they are shown as a suggestion, and count only when a person writes them into a version
and another one approves it. Nothing here connects an account or sends anything to a platform.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.core.authz import NOT_YOUR_PROPERTY, Principal, account_in_scope, is_client, property_in_scope
from brain_nexus.core.clients import ClientError, ClientStore, is_platform_admin, row
from brain_nexus.core.guardian.destinations import Destinations
from brain_nexus.core.redaction import secret_kinds
from brain_nexus.core.work_people import WORK_ROLES, names, people

WRITE = frozenset({"tenant_admin", "publisher", "brand_editor"})
DECIDE = frozenset({"tenant_admin", "sandbox_approver"})
PARTS = ("looks_after", "recovery_owner", "recovery_second")
DRAFTED_BY = {"youtube": "C061", "whatsapp": "C095"}  # the step that suggests words for a channel of this platform
_COLS = ("version, description, promise, rhythm, series, behind_it, links, platform_identity, looks_after, recovery_owner, recovery_second, written_by, written_at, state,"
         " decided_by, decided_at, decision_note")


def lures(said: str) -> bool:
    """The same rules as for the drafted words: no gift for following, no order to follow, no guaranteed result, no false hurry."""
    from brain_nexus.agents.central_brain import skills_fm1_supporting as rules

    return any(x.search(said) for x in (rules.INCENTIVE, rules.FORCED, rules.MISLEADING_OUTCOME, rules.FAKE_URGENCY))


def draft(conn: Connection, tenant: str, brand: str, platform: str) -> dict[str, Any] | None:
    """The newest words a work run of this brand has suggested for a channel of this platform; a held suggestion is none."""
    if platform not in DRAFTED_BY:
        return None
    r = conn.execute(text(
        "SELECT e.payload->'supporting_run'->'output' AS said, e.execution_id::text AS run, e.created_at FROM brain_execution_events e JOIN"
        " brain_executions x ON x.execution_id=e.execution_id AND x.tenant_id=e.tenant_id WHERE e.tenant_id=:t AND x.brand_id=:b AND e.kind='routing'"
        " AND e.capability_id=:c AND e.payload->'supporting_run'->>'status'='NEEDS_REVIEW' ORDER BY e.event_id DESC LIMIT 1"),
        {"t": tenant, "b": brand, "c": DRAFTED_BY[platform]}).mappings().first()
    said = (r["said"] or {}) if r else {}
    if said.get("platform") != platform or not said.get("value_proposition"):
        return None
    return {"promise": said["value_proposition"], "rhythm": said.get("schedule_promise"), "series": [x["theme"] for x in said.get("series_candidates") or []],
            "names_who_is_behind_it": {"PRESENT": True, "MISSING": False}.get(said.get("ownership_disclosure")), "run": r["run"],
            "at": row({"at": r["created_at"]})["at"]}


class ChannelProfiles:
    def __init__(self, db: Any, settings: Any):
        self.db, self.settings, self.links = db, settings, Destinations(db)

    def _account(self, p: Principal, account_id: str) -> dict[str, Any]:
        if is_client(p):
            raise ClientError(403, "FORBIDDEN", "only people of the team see who looks after a channel")
        if is_platform_admin(p):
            raise ClientError(403, "FORBIDDEN", "the people of the client keep the profile of their channel")
        with self.db.scoped(p.scope.tenant_id) as conn:
            r = conn.execute(text("SELECT account_id, brand_id, property_id, platform, display_name, handle, status FROM social_accounts WHERE tenant_id=:t"
                                  " AND account_id=:a"), {"t": p.scope.tenant_id, "a": account_id}).mappings().first()
        if r is None or not account_in_scope(p, account_id) or p.scope.brand_id not in (None, r["brand_id"]):
            raise ClientError(404, "NOT_FOUND", "this channel was not found")
        return dict(r)

    @staticmethod
    def _why_not(p: Principal, roles: frozenset[str], what: str) -> str | None:
        return None if p.human and p.roles & roles else what

    @staticmethod
    def _elsewhere(p: Principal, a: dict[str, Any]) -> str | None:
        """Somebody limited to one property reads the profile of every channel of the brand and changes only those of that property."""
        return None if property_in_scope(p, a["property_id"]) else NOT_YOUR_PROPERTY[0].upper() + NOT_YOUR_PROPERTY[1:] + "."

    def view(self, p: Principal, account_id: str) -> dict[str, Any]:
        a = self._account(p, account_id)
        t, brand = p.scope.tenant_id, a["brand_id"]
        pages = [{"url": x["url"], "state": x["state"]} for x in self.links.list(t, brand)]
        with self.db.scoped(t, brand) as conn:
            called = names(conn, t)
            team = {x["actor_id"]: x["name"] for x in people(conn, t, brand, WORK_ROLES)}
            rows = [self._shape(row(r), called, team) for r in conn.execute(text(
                f"SELECT {_COLS} FROM channel_profiles WHERE tenant_id=:t AND account_id=:a ORDER BY version DESC LIMIT 20"),
                {"t": t, "a": account_id}).mappings()]
            real = conn.execute(text("SELECT youtube_channel_id, channel_title FROM youtube_connections WHERE tenant_id=:t AND account_id=:a"
                                     " AND status <> 'revoked' AND NOT synthetic UNION ALL SELECT external_id, title FROM channel_connections WHERE tenant_id=:t"
                                     " AND account_id=:a AND status <> 'revoked' AND NOT synthetic"), {"t": t, "a": account_id}).first()
            drafted = draft(conn, t, brand, a["platform"])
        now = next((x for x in rows if x["state"] == "approved"), None)
        asked = next((x for x in rows if x["state"] == "proposed"), None)
        write = self._why_not(p, WRITE, "An administrator, editor or publisher of the client writes the profile.") or self._elsewhere(p, a)
        decide = self._why_not(p, DECIDE, "An administrator or approver of the client decides about it.") or self._elsewhere(p, a) or (
            "Nothing waits for a decision." if asked is None else "Somebody else has to decide about what you wrote."
            if asked["written_by"] == p.actor_id else None)
        return {"account_id": account_id, "name": a["display_name"], "platform": a["platform"], "handle": a["handle"], "brand_id": brand,
                "current": now, "proposed": asked, "earlier": [x for x in rows if x["state"] in ("refused", "replaced")],
                "version": rows[0]["version"] if rows else 0, "people": [{"actor_id": k, "name": v} for k, v in team.items()], "pages": pages,
                "draft": drafted, "connected_as": {"identity": real[0], "title": real[1]} if real else None,
                "identity_fits": None if real is None or now is None or not now["platform_identity"] else now["platform_identity"] == real[0],
                "actions": {"write": {"allowed": write is None, "reason": write}, "decide": {"allowed": decide is None, "reason": decide}}}

    @staticmethod
    def _shape(r: dict[str, Any], called: dict[str, str], team: dict[str, str]) -> dict[str, Any]:
        return {**r, "links": list(r["links"]), "series": list(r["series"]), "written_by_name": called.get(r["written_by"], r["written_by"]),
                "decided_by_name": called.get(r["decided_by"], r["decided_by"]) if r["decided_by"] else None,
                "people": [{"part": k, "actor_id": r[k], "name": called.get(r[k], r[k]), "active": r[k] in team} for k in PARTS]}

    def write(self, p: Principal, account_id: str, *, expected_version: int, description: str, links: list[str], platform_identity: str | None,
              looks_after: str, recovery_owner: str, recovery_second: str, promise: str | None = None, rhythm: str | None = None,
              series: list[str] | None = None, behind_it: str | None = None) -> dict[str, Any]:
        a = self._account(p, account_id)
        if (no := self._why_not(p, WRITE, "an administrator, editor or publisher of the client writes the profile")) is not None:
            raise ClientError(403, "FORBIDDEN", no)
        if (no := self._elsewhere(p, a)) is not None:
            raise ClientError(403, "SCOPE_DENIED", no)
        if a["status"] == "archived":
            raise ClientError(409, "ACCOUNT_ARCHIVED", "this channel is archived")
        t, brand, ident = p.scope.tenant_id, a["brand_id"], (platform_identity or "").strip() or None
        if recovery_owner == recovery_second:
            raise ClientError(422, "TWO_PEOPLE_NEEDED", "name two different people who can get the channel back")
        said = {"promise": promise, "rhythm": rhythm, "behind_it": behind_it}
        said = {k: " ".join((v or "").split()) or None for k, v in said.items()}
        named = list(dict.fromkeys(" ".join(x.split()) for x in series or []))
        if any(secret_kinds(x) for x in (description, ident or "", *links, *named, *(v or "" for v in said.values()))):
            raise ClientError(422, "SECRET_REFUSED", "a profile never holds a password or a key")
        if short := [k for k, n in (("promise", 10), ("rhythm", 3), ("behind_it", 3)) if said[k] and len(said[k]) < n]:
            raise ClientError(422, "VALIDATION_FAILED", "say it in a few more words", {"parts": short})
        if any(not x for x in named) or len({x.casefold() for x in named}) != len(named):
            raise ClientError(422, "VALIDATION_FAILED", "every series has a name of its own", {"parts": ["series"]})
        bad = [k for k, v in {"description": description, **said, "series": " / ".join(named)}.items() if v and lures(v)]
        if bad:
            raise ClientError(422, "PROMISE_NOT_ALLOWED", "a channel does not lure with gifts, order people to follow, guarantee a result or hurry"
                              " them", {"parts": bad})
        links = list(dict.fromkeys(x.strip() for x in links))
        known = set(self.links.approved(t, brand)) if links else set()
        if unknown := [x for x in links if x not in known]:
            raise ClientError(409, "LINK_NOT_APPROVED", "a profile links only to pages the brand has approved", {"links": unknown})
        with self.db.scoped(t, brand) as conn:
            self._lock(conn, t, account_id)
            team = {x["actor_id"] for x in people(conn, t, brand, WORK_ROLES)}
            if gone := [k for k, v in zip(PARTS, (looks_after, recovery_owner, recovery_second), strict=True) if v not in team]:
                raise ClientError(409, "PERSON_NOT_AVAILABLE", "a named person is not an active member of the team of this brand", {"parts": gone})
            last = conn.execute(text("SELECT coalesce(max(version), 0), bool_or(state='proposed') FROM channel_profiles WHERE tenant_id=:t AND"
                                     " account_id=:a"), {"t": t, "a": account_id}).one()
            if last[0] != expected_version:
                raise ClientError(409, "VERSION_CONFLICT", "somebody changed this in the meantime; look at it again")
            if last[1]:
                raise ClientError(409, "DECISION_OPEN", "the version before still waits for a decision")
            conn.execute(text(
                "INSERT INTO channel_profiles (tenant_id, brand_id, account_id, version, description, promise, rhythm, series, behind_it, links, platform_identity, looks_after,"
                " recovery_owner, recovery_second, written_by) VALUES (:t, :b, :a, :v, :d, :promise, :rhythm, :series, :behind_it, :l, :i, :o,"
                " :r, :s, :u)"),
                {"t": t, "b": brand, "a": account_id, "v": expected_version + 1, "d": description.strip(), "l": links, "i": ident,
                 "o": looks_after, "r": recovery_owner, "s": recovery_second, "u": p.actor_id, "series": named, **said})
            self._audit(conn, p, brand, "channel.profile.written", account_id, version=expected_version + 1)
        return self.view(p, account_id)

    def decide(self, p: Principal, account_id: str, *, version: int, approve: bool, note: str | None) -> dict[str, Any]:
        a = self._account(p, account_id)
        if (no := self._why_not(p, DECIDE, "an administrator or approver of the client decides about it")) is not None:
            raise ClientError(403, "FORBIDDEN", no)
        if (no := self._elsewhere(p, a)) is not None:
            raise ClientError(403, "SCOPE_DENIED", no)
        said = (note or "").strip() or None
        if not approve and len(said or "") < 5:
            raise ClientError(422, "VALIDATION_FAILED", "say in a few words why (at least 5 characters)")
        t, brand = p.scope.tenant_id, a["brand_id"]
        known = set(self.links.approved(t, brand))
        with self.db.scoped(t, brand) as conn:
            self._lock(conn, t, account_id)
            r = conn.execute(text(f"SELECT profile_id, {_COLS} FROM channel_profiles WHERE tenant_id=:t AND account_id=:a AND state='proposed'"),
                             {"t": t, "a": account_id}).mappings().first()
            if r is None or r["version"] != version:
                raise ClientError(409, "VERSION_CONFLICT", "this version no longer waits for a decision; look at it again")
            if self._same_person(conn, t, p, r["written_by"]):
                raise ClientError(409, "SELF_APPROVAL", "somebody else has to decide about what you wrote")
            if approve:
                team = {x["actor_id"] for x in people(conn, t, brand, WORK_ROLES)}
                if any(r[k] not in team for k in PARTS):
                    raise ClientError(409, "PERSON_NOT_AVAILABLE", "a named person has left the team since this was written")
                if any(x not in known for x in r["links"]):
                    raise ClientError(409, "LINK_NOT_APPROVED", "a link is no longer approved")
                conn.execute(text("UPDATE channel_profiles SET state='replaced' WHERE tenant_id=:t AND account_id=:a AND state='approved'"),
                             {"t": t, "a": account_id})
            conn.execute(text("UPDATE channel_profiles SET state=:s, decided_by=:u, decided_at=clock_timestamp(), decision_note=:n WHERE"
                              " profile_id=:i"), {"s": "approved" if approve else "refused", "u": p.actor_id, "n": said, "i": r["profile_id"]})
            if approve:  # the person who has the next step with the figures of this channel
                conn.execute(text("UPDATE social_accounts SET owner_actor_id=:o, version=version+1, updated_at=now() WHERE tenant_id=:t AND"
                                  " account_id=:a AND owner_actor_id IS DISTINCT FROM :o"), {"o": r["looks_after"], "t": t, "a": account_id})
            self._audit(conn, p, brand, f"channel.profile.{'approved' if approve else 'refused'}", account_id, version=version)
        return self.view(p, account_id)

    @staticmethod
    def _lock(conn: Connection, tenant: str, account_id: str) -> None:
        conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('channel-profile:' || :t || ':' || :a))"), {"t": tenant, "a": account_id})

    @staticmethod
    def _same_person(conn: Connection, tenant: str, p: Principal, writer: str) -> bool:
        """One person with two accounts is one person."""
        from brain_nexus.core.approval_decision import human_key

        return writer == p.actor_id or human_key(conn, tenant, p.actor_id, getattr(p, "user_id", None)) == human_key(conn, tenant, writer, None)

    def _audit(self, conn: Connection, p: Principal, brand: str, action: str, account_id: str, **detail: Any) -> None:
        ClientStore(self.db, self.settings)._audit(conn, p.scope.tenant_id, p.actor_id, action, account_id, detail, brand=brand)


__all__ = ["ChannelProfiles", "draft", "lures"]
