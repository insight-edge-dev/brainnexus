"""Which platform is open, for the installation and for each client (Mission 47, PROPOSED ADR-0087). Migration 0134, append-only versions.

Only a Super Admin opens or closes one, with a reason; the record names the person and the time and goes into the audit chain. A platform is open
for a client when it is open for the installation and for that client. Without a record the confirmed scope counts: the platforms that have a
connection are open, every other one is closed. One without a connection cannot be opened at all, because nothing could be sent there.
Mission 48: Telegram and Facebook have a connection and are closed for the installation until a Super Admin opens them (``CLOSED_AS_SHIPPED``).

``closed`` is read with the caller's own transaction at every gate (``descriptors.require_enabled``), never kept: closing stops the next request,
also between two parts of a running upload, without a restart. A piece that waited goes on when the platform is open again. A person can still
disconnect a channel of a closed platform.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import ClientError, ClientStore, claim, operator_tenant, require_platform_admin
from brain_nexus.core.redaction import redact
from brain_nexus.infra.db import Database
from brain_nexus.publishing.platforms.descriptors import CLOSED, DESCRIPTORS, ENABLED, ConnectorDescriptor

INSTALLATION, CLIENT = "installation", "client"
# what has to be there before one of the others can be opened; shown as it is (looked up on 28 December 2026)
NEEDS = {
    "instagram": "A connection to Instagram. It needs a professional account linked to a Facebook Page, an app at Meta and Meta's approval of that app.",
    "facebook": "An app at Meta with Meta's approval for posting on Pages, and a person who may post on the Page.",
    "telegram": "A bot that a person makes in Telegram and adds to the channel as an administrator who may post.",
    "x": "A connection to X. It needs a developer account at X, and X charges for it.",
    "google_seo": "The website: pages that are found by searching go out there.",
    "website": "The real website, the program that builds it and its key."}

CLOSED_AS_SHIPPED = frozenset({"telegram", "facebook"})  # built, and closed until somebody opens them for this installation


def _rows(conn: Connection, tenant: str | None, platform: str | None = None) -> dict[tuple[str, str], dict[str, Any]]:
    """The newest version of each place this transaction may read: (level, platform) -> row."""
    return {(r["level"], r["platform"]): dict(r) for r in conn.execute(text(
        "SELECT DISTINCT ON (level, platform) level, platform, version, open, reason, set_by, created_at FROM platform_switches"
        " WHERE (level = 'installation' OR (level = 'client' AND tenant_id = :t)) AND (CAST(:p AS text) IS NULL OR platform = :p)"
        " ORDER BY level, platform, version DESC"), {"t": tenant, "p": platform}).mappings()}


def _open(rows: Mapping[tuple[str, str], Mapping[str, Any]], level: str, platform: str) -> bool:
    r = rows.get((level, platform))
    return platform in ENABLED and (not (level == INSTALLATION and platform in CLOSED_AS_SHIPPED) if r is None else bool(r["open"]))


def closed(conn: Connection, tenant: str, platform: str) -> str | None:
    """Why this platform is closed for this client now, in words a client may read. ``None``: no switch closes it."""
    rows = _rows(conn, tenant, platform)
    if platform not in ENABLED or (_open(rows, INSTALLATION, platform) and _open(rows, CLIENT, platform)):
        return None  # what is not built is refused by its own descriptor
    return f"{DESCRIPTORS[platform].label} is closed at the moment. Nothing goes out there until it is opened again."


def states(conn: Connection, tenant: str) -> dict[str, ConnectorDescriptor]:
    """Every platform as it is for this client now: a closed one has the state ``CLOSED``."""
    rows = _rows(conn, tenant)
    return {p: d if d.state != "ENABLED_PLANNING" or (_open(rows, INSTALLATION, p) and _open(rows, CLIENT, p)) else
            d.model_copy(update={"state": CLOSED, "reason": closed(conn, tenant, p)}) for p, d in DESCRIPTORS.items()}


@dataclass
class PlatformSwitches:
    db: Database
    settings: Any

    def read(self, p: Principal, tenant_id: str | None) -> dict[str, Any]:
        """For the Super Admin: every platform with its two switches, who set them and why. ``tenant_id``: also those of this client, and
        the look at the client is recorded before it is answered (as with every page of a client)."""
        require_platform_admin(p)
        if tenant_id:
            with self.db.scoped(tenant_id) as conn:
                self._client(conn, tenant_id)
            store = ClientStore(self.db, self.settings)
            store.ensure_operator()
            store._audit_platform_read(p, "platform.client_page.read", {"client": tenant_id, "brand": None, "path": "/platforms/switches"})
        return self._view(tenant_id)

    def _view(self, tenant_id: str | None) -> dict[str, Any]:
        with self.db.scoped(tenant_id or operator_tenant()) as conn:
            rows = _rows(conn, tenant_id)
            history = [dict(r) for r in conn.execute(text(
                "SELECT level, platform, version, open, reason, set_by, created_at FROM platform_switches WHERE level='installation' OR"
                " (level='client' AND tenant_id=:t) ORDER BY created_at DESC LIMIT 50"), {"t": tenant_id}).mappings()]

        def one(level: str, platform: str) -> dict[str, Any]:
            r = rows.get((level, platform))
            return {"open": _open(rows, level, platform), "version": r["version"] if r else 0,
                    **{k: r[k] if r else None for k in ("reason", "set_by", "created_at")}}

        return {"tenant_id": tenant_id, "history": history, "items": [
            {"platform": k, "label": d.label, "can_open": k in ENABLED, "needs": NEEDS.get(k), INSTALLATION: one(INSTALLATION, k),
             CLIENT: one(CLIENT, k) if tenant_id else None,
             "open": _open(rows, INSTALLATION, k) and (not tenant_id or _open(rows, CLIENT, k))} for k, d in DESCRIPTORS.items()]}

    def set(self, p: Principal, platform: str, *, tenant_id: str | None, open_: bool, reason: str, expected_version: int) -> dict[str, Any]:
        require_platform_admin(p)
        if platform not in DESCRIPTORS:
            raise ClientError(404, "NOT_FOUND", "there is no such platform")
        if open_ and platform not in ENABLED:
            raise ClientError(409, "PLATFORM_NOT_CONNECTED", f"{DESCRIPTORS[platform].label} cannot be opened yet. Missing: {NEEDS[platform]}")
        if len(reason := reason.strip()) < 5:
            raise ClientError(422, "VALIDATION_FAILED", "say in a few words why")
        if redact(reason) != reason:
            raise ClientError(422, "SECRET_REFUSED", "the reason looks like it contains a key or a password")
        level = CLIENT if tenant_id else INSTALLATION
        tenant = tenant_id or operator_tenant()
        store = ClientStore(self.db, self.settings)
        if not tenant_id:
            store.ensure_operator()
        with self.db.scoped(tenant) as conn:
            claim(conn, tenant, platform=True)
            if tenant_id:
                self._client(conn, tenant_id)
            conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('platform-switch:' || :k))"), {"k": f"{level}:{tenant}:{platform}"})
            rows = _rows(conn, tenant, platform)
            now = rows.get((level, platform))
            version = now["version"] if now else 0
            if version != expected_version:
                raise ClientError(409, "VERSION_CONFLICT", "somebody else changed this meanwhile: look at it again", {"version": version})
            if _open(rows, level, platform) == open_:
                raise ClientError(409, "NOTHING_CHANGED", "it is open already" if open_ else "it is closed already")
            conn.execute(text("INSERT INTO platform_switches (tenant_id, level, platform, version, open, reason, set_by, set_by_user, session_id)"
                              " VALUES (:t, :l, :p, :v, :o, :r, :by, :u, :s)"),
                         {"t": tenant, "l": level, "p": platform, "v": version + 1, "o": open_, "r": reason, "by": p.actor_id, "u": p.user_id,
                          "s": p.session_id})
            store._audit_both(conn, p, tenant, f"platform.{'opened' if open_ else 'closed'}",
                              {"platform": platform, "level": level, "version": version + 1, "reason": reason})
        return self._view(tenant_id)

    @staticmethod
    def _client(conn: Connection, tenant_id: str) -> None:
        if conn.execute(text("SELECT 1 FROM tenants WHERE tenant_id=:t"), {"t": tenant_id}).first() is None:
            raise ClientError(404, "NOT_FOUND", "client not found")


__all__ = ["CLIENT", "CLOSED_AS_SHIPPED", "INSTALLATION", "NEEDS", "PlatformSwitches", "closed", "states"]
