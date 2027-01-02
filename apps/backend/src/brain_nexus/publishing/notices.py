"""Who has to do something now for a publication to go on (Mission 48, PROPOSED ADR-0088; beyond RC4).

Every real publication passes through several people, one after another, and a GO ends after a few hours. Until now nobody was told that it was their
turn. Each function writes one line into the notifications of the client, in the transaction of the step it tells about, and once for each step.

It informs and decides nothing: no right comes from it, nothing waits for it to be read, and like every notification it stays in the application (no
e-mail, no message to a phone). It names the piece and the role that is asked, never a person.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from datetime import datetime
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.core.notifications import notify
from brain_nexus.publishing import routine, routine_verdict

NAME = {"youtube": "YouTube", "whatsapp": "WhatsApp", "telegram": "Telegram", "facebook": "Facebook"}
SUBJECT = "content"  # the piece; planning is done on its page, a release in the workspace under Publishing
WHERE = "in Workspace, Publishing"


def _piece(conn: Connection, tenant: str, approval_id: Any) -> tuple[str, str | None]:
    """(title, its page)"""
    from brain_nexus.core.approval_subjects import content_ids

    ref = conn.execute(text("SELECT subject_ref FROM approvals WHERE tenant_id=:t AND approval_id=:a"), {"t": tenant, "a": uuid.UUID(str(approval_id))}).scalar()
    return routine.subject({"subject_ref": ref})[:120], content_ids(conn, tenant, [str(approval_id)]).get(str(approval_id))


def _at(conn: Connection, tenant: str, account: str, at: datetime) -> str:
    from brain_nexus.publishing.day_limit import zone_of

    zone = zone_of(conn.execute(text("SELECT timezone FROM social_accounts WHERE tenant_id=:t AND account_id=:a"), {"t": tenant, "a": account}).scalar())
    return f"{at.astimezone(zone):%d %b %Y, %H:%M} ({zone.key})"


def _tell(conn: Connection, tenant: str, brand: str, approval_id: Any, kind: str, severity: str, title: str, detail: str, key: str) -> str | None:
    name, page = _piece(conn, tenant, approval_id)
    return notify(conn, tenant, kind, severity, f"{title}: {name}", detail, SUBJECT if page else None, page, brand, dedup_key=key)


def approved(conn: Connection, approval: Mapping[str, Any]) -> str | None:
    """A person approved this piece for publication: a publisher plans it. Nothing is said when the worker plans it by itself, or when the piece belongs
    to no platform of today."""
    from brain_nexus.core.content_passport import brand_claim

    if approval["brand_id"] is None:
        return None
    with brand_claim(conn, approval["brand_id"]):
        return _approved(conn, approval)


def _approved(conn: Connection, approval: Mapping[str, Any]) -> str | None:
    t, a = approval["tenant_id"], str(approval["approval_id"])
    platform = conn.execute(text(
        "SELECT c.platform FROM brain_executions r JOIN content_calendar_entries c ON c.tenant_id=r.tenant_id AND c.entry_id::text = r.result->'state'->'entry'->>'entry_id'"
        " WHERE r.tenant_id=:t AND r.brand_id=:b AND r.objective->>'kind'='production_run_b9c' AND r.result->'state'->>'approval_id'=:a ORDER BY r.created_at DESC LIMIT 1"),
        {"t": t, "b": approval["brand_id"], "a": a}).scalar()
    if platform not in NAME:
        return None
    permissions = [dict(g) for g in conn.execute(text(
        "SELECT g.* FROM upload_authorizations g WHERE g.tenant_id=:t AND g.brand_id=:b AND g.platform=:pl AND g.property_id=:p AND (g.expires_at IS NULL OR"
        " g.expires_at > clock_timestamp()) AND NOT EXISTS (SELECT 1 FROM upload_authorization_ends x WHERE x.authorization_id=g.authorization_id)"),
        {"t": t, "b": approval["brand_id"], "pl": platform, "p": approval["property_id"]}).mappings()]
    if platform != "whatsapp" and any(str(x["approval_id"]) == a for g in permissions for x in routine.pieces(conn, g, limit=500, approved_only=True)):
        return None  # the worker takes it in its next round, and says so if it cannot (``not_planned``)
    handed = platform == "whatsapp" and permissions and routine_verdict.accepted(conn, routine.PART) is not None
    how = ('a publisher takes it over under Workspace, Publishing, "Ready to post on WhatsApp", or plans it on the page of the piece' if handed
           else f'a publisher plans it on the page of the piece, "Plan for {NAME[platform]}"')
    return _to_plan(conn, approval, platform, f"Next: {how}. Nothing is published until people release it.")


def _to_plan(conn: Connection, approval: Mapping[str, Any], platform: str, detail: str) -> str | None:
    return _tell(conn, approval["tenant_id"], approval["brand_id"], approval["approval_id"], "publication_to_plan", "info", f"Approved for {NAME[platform]}, not planned yet", detail,
                 f"to-plan:{approval['approval_id']}:{approval.get('content_version') or 1}")


def not_planned(conn: Connection, tenant: str, approval_id: Any, platform: str, why: str) -> str | None:
    """The worker could not plan an approved piece, for example because the standing permission names another format."""
    row = conn.execute(text("SELECT approval_id, tenant_id, brand_id, content_version FROM approvals WHERE tenant_id=:t AND approval_id=:a"),
                       {"t": tenant, "a": uuid.UUID(str(approval_id))}).mappings().one()
    return _to_plan(conn, row, platform, f'The application could not plan it by itself: {why.strip()} If that does not pass, a publisher plans it on the page of the piece, "Plan for {NAME[platform]}".')


def planned(conn: Connection, job: Mapping[str, Any]) -> str | None:
    """The worker planned an approved video: somebody has to ask for its release in time."""
    return _tell(conn, job["tenant_id"], job["brand_id"], job["approval_id"], "publication_needs_release", "warning", f"Planned for {NAME[job['platform']]}, needs its release",
                 f"Planned for {_at(conn, job['tenant_id'], job['account_id'], job['not_before'])}. Next: a publisher who did not make it asks for the release {WHERE}."
                 " A release reviewer and a release approver then decide. Without them it stays here.", f"needs-release:{job['job_id']}")


def release(conn: Connection, job: Mapping[str, Any], r: Mapping[str, Any]) -> str | None:
    """A step of a release is done and the next person is asked. ``r``: the release as it is now."""
    t, where, by_app = job["tenant_id"], NAME[job["platform"]], r["way"] == "application"
    until = _at(conn, t, job["account_id"], r["expires_at"])
    said = {
        "REQUESTED": ("release_needs_review", "warning", f"{where}: a release waits for its independent review", f"Next: a release reviewer who had no part in this piece looks at it {WHERE}. The request ends {until}."),
        "REVIEWED": ("release_needs_go", "warning", f"{where}: a release waits for the GO", f"Next: a release approver, another person than the reviewer, decides {WHERE}. The request ends {until}."),
        "GO": ("release_will_be_sent", "info", f"{where}: released for upload", f"The application uploads it at its planned time. The GO ends {until}.") if by_app else
              ("release_post_now", "warning", f"{where}: released, to be posted by hand", f"Next: the publisher opens the work order {WHERE}, posts it and records its link. The GO ends {until}."),
    }.get(r["state"])
    if said is None:
        return None
    kind, severity, title, detail = said
    return _tell(conn, t, job["brand_id"], job["approval_id"], kind, severity, title, detail, f"release:{r['release_id']}:{r['state']}")


__all__ = ["SUBJECT", "approved", "not_planned", "planned", "release"]
