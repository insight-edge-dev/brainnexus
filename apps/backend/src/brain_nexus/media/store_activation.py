"""The managed media store of a server (Cloudinary): who connected it and for how much (Mission 47; migration 0126; PROPOSED ADR-0084).

Two things open it, and both are needed: the switch ``BN_CLOUDINARY_ENABLED=1`` of the server's form, and ONE record of a named person here.
The person states that the plan of the account costs nothing extra, and sets three limits (uploads, space, size of one file). It counts
until it is stopped or used up; an end date is possible and not asked for. That is why one person is enough: a plan that can charge money is not supported by this record; paid work keeps its own
rules (owner's cap, second person, reservation before the call).

* The record names the account by a digest. Other keys are another account and need a record of their own.
* The database counts the uploads of every client together, under a lock (``media_store_problems``).
* The Super Admin does it signed in, on the page Media storage (``connect``); the installer has the same as a command.
* ``stop`` ends every upload at once. It loses nothing: files that lie there stay readable and can still be deleted.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import ClientError, claim, operator_tenant, require_platform_admin, row
from brain_nexus.core.commercial.common import now_utc, words
from brain_nexus.core.redaction import secret_kinds
from brain_nexus.core.taxonomy import audit_event

MB, GB = 1_000_000, 1_000_000_000
MAX_DAYS = 366
WHY = {"STORE_NOT_ACTIVATED": "nobody switched the store on for this server yet",
       "STORE_OTHER_ACCOUNT": "the keys belong to another account than the one that was switched on",
       "STORE_STOPPED": "a person stopped new uploads",
       "STORE_ACTIVATION_ENDED": "the time that was set for the store is over",
       "STORE_FILE_TOO_LARGE": "the file is larger than the limit that was set",
       "STORE_UPLOADS_USED": "the number of uploads that was set is used up",
       "STORE_SPACE_USED": "the space that was set is used up"}


def problems(conn: Connection, account: str | None, *, nbytes: int = 0, write: bool) -> list[str]:
    """In any client's transaction. Reading and deleting ask only for the account; an upload asks for everything."""
    return list(conn.execute(text("SELECT media_store_problems(:a, :n, :w)"), {"a": account, "n": max(0, int(nbytes)), "w": write}).scalar_one())


def _clean(value: str, name: str, low: int, high: int) -> str:
    v = words(value, name, low, high)
    if secret_kinds(v):
        raise ClientError(422, "SECRET_REFUSED", "the text looks like a password or a key; do not write one here")
    return v


def activate(db: Any, settings: Any, *, account: str, uploads: int, total_gb: float, file_mb: int, days: int | None, no_extra_cost: bool,
             person_name: str, reason: str, actor_id: str, attestation: str) -> dict[str, Any]:
    person_name, reason = _clean(person_name, "name", 3, 120), _clean(reason, "reason", 5, 500)
    if not no_extra_cost:
        raise ClientError(422, "PLAN_MAY_CHARGE", "only an account whose plan costs nothing extra can be used here")
    if not (1 <= uploads <= 1_000_000 and 0.001 <= total_gb <= 10_000 and 1 <= file_mb <= 67 and (days is None or 1 <= days <= MAX_DAYS)):
        raise ClientError(422, "LIMITS_INVALID", "uploads 1 to 1,000,000, space up to 10,000 GB, one file up to 67 MB, an end after 1 to 366 days or none")
    with db.scoped(operator_tenant()) as conn:
        claim(conn, operator_tenant(), platform=True)
        seq = conn.execute(text(
            "INSERT INTO media_store_activations (tenant_id, kind, account_tag, no_extra_cost, max_uploads, max_total_bytes, max_file_bytes, expires_at, reason,"
            " person_name, actor_id, attestation) VALUES (:t, 'ACTIVATE', :a, true, :u, :b, :f, :e, :r, :n, :by, :how) RETURNING seq"),
            {"t": operator_tenant(), "a": account, "u": uploads, "b": int(total_gb * GB), "f": min(file_mb * MB, 67_108_864),
             "e": now_utc() + timedelta(days=days) if days else None, "r": reason, "n": person_name, "by": actor_id[:200], "how": attestation}).scalar_one()
        audit_event(conn, settings, tenant=operator_tenant(), actor=actor_id, event_type="media_store.activated", ref=f"media-store:{seq}",
                    detail={"account": account, "uploads": uploads, "total_bytes": int(total_gb * GB), "file_mb": file_mb, "days": days, "person_name": person_name})
        return _status(conn, account)


def stop(db: Any, settings: Any, *, person_name: str, reason: str, actor_id: str, attestation: str) -> dict[str, Any]:
    person_name, reason = _clean(person_name, "name", 3, 120), _clean(reason, "reason", 5, 500)
    with db.scoped(operator_tenant()) as conn:
        claim(conn, operator_tenant(), platform=True)
        seq = conn.execute(text("INSERT INTO media_store_activations (tenant_id, kind, reason, person_name, actor_id, attestation) VALUES (:t, 'STOP', :r, :n,"
                                " :by, :how) RETURNING seq"), {"t": operator_tenant(), "r": reason, "n": person_name, "by": actor_id[:200], "how": attestation}).scalar_one()
        audit_event(conn, settings, tenant=operator_tenant(), actor=actor_id, event_type="media_store.stopped", ref=f"media-store:{seq}",
                    detail={"person_name": person_name, "reason": reason})
        return _status(conn, None)


def status(db: Any, account: str | None) -> dict[str, Any]:
    """``account``: the digest of the keys this program holds (None: it holds none)."""
    with db.scoped(operator_tenant()) as conn:
        claim(conn, operator_tenant())
        return _status(conn, account)


def _status(conn: Connection, account: str | None) -> dict[str, Any]:
    last = conn.execute(text("SELECT kind, max_uploads, max_total_bytes, max_file_bytes, expires_at, reason, person_name, attestation, created_at FROM"
                             " media_store_activations WHERE tenant_id=:t ORDER BY seq DESC LIMIT 1"), {"t": operator_tenant()}).mappings().first()
    given = conn.execute(text("SELECT max_uploads, max_total_bytes, max_file_bytes, expires_at, person_name, created_at FROM media_store_activations WHERE"
                              " tenant_id=:t AND kind='ACTIVATE' ORDER BY seq DESC LIMIT 1"), {"t": operator_tenant()}).mappings().first()
    used = conn.execute(text("SELECT uploads, stored FROM media_store_used()")).one()
    codes = problems(conn, account, write=True)
    return {"open": not codes, "problems": [{"code": c, "text": WHY.get(c, c)} for c in codes], "last_decision": row(last) if last else None,
            "limits": row(given) if given else None, "uploads_used": int(used.uploads), "bytes_stored": int(used.stored)}


def here() -> tuple[bool, str | None]:
    """Is the store switched on in this program, and the digest of the account whose keys it holds."""
    import os

    from brain_nexus.media import cloudinary_store as cs

    if not cs.on_server():
        return False, None
    given = cs.CloudinaryCredentials.given(os.environ)
    return True, cs.account_tag(cs.CloudinaryCredentials.of(given)) if any(given.values()) else None


def view(db: Any, p: Principal) -> dict[str, Any]:
    require_platform_admin(p)
    on, account = here()
    s = status(db, account)
    return {**s, "switched_on": on, "keys_present": account is not None, "open": on and account is not None and s["open"]}


def connect(db: Any, settings: Any, p: Principal, *, uploads: int, total_gb: float, file_mb: int, no_extra_cost: bool, reason: str) -> dict[str, Any]:
    """The Super Admin, signed in: from now on every finished piece is stored there by itself."""
    require_platform_admin(p)
    on, account = here()
    if not on or account is None:
        raise ClientError(409, "STORE_SWITCHED_OFF", "the media store is switched off on this server; whoever runs the server sets that in the form" if not on else
                          "the keys of the media store are missing; a Super Admin enters them on the page Guardian, Providers")
    activate(db, settings, account=account, uploads=uploads, total_gb=total_gb, file_mb=file_mb, days=None, no_extra_cost=no_extra_cost, person_name=p.actor_id[:120],
             reason=reason, actor_id=p.actor_id, attestation="SIGNED_IN")
    return view(db, p)


def disconnect(db: Any, settings: Any, p: Principal, *, reason: str) -> dict[str, Any]:
    require_platform_admin(p)
    stop(db, settings, person_name=p.actor_id[:120], reason=reason, actor_id=p.actor_id, attestation="SIGNED_IN")
    return view(db, p)


__all__ = ["GB", "MB", "WHY", "activate", "connect", "disconnect", "here", "problems", "status", "stop", "view"]
