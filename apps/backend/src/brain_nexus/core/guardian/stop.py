"""The questions the gates ask before work starts (Mission 45, T25/T26). ``None`` = go on; otherwise the code of the refusal.

Each is asked inside the caller's transaction under the client's own claim, and concerns only what depends on the trouble:
other links, other brands and other clients go on. (The provider gateway asks ``inventory.blocked`` itself.)
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import Connection

from brain_nexus.core.guardian import destinations as DE
from brain_nexus.core.guardian import endings as EN
from brain_nexus.core.guardian.inventory import RAN_OUT, blocked


def publish_refusal(conn: Connection, tenant: str, brand: str, platform: str, idempotency_key: str, asset_sha256: str) -> str | None:
    """Something this publication needs ran out, a right to a file in it ended, or a link in it does not work or was not checked
    lately."""
    contents = DE.content_of(conn, tenant, idempotency_key, asset_sha256)
    links = [u for c in contents for u in DE.links_in(c)]
    return (blocked(conn, tenant, brand, platform=platform, destinations=links)
            or EN.rights_refusal(conn, tenant, brand, contents, asset_sha256)
            or DE.refusal(conn, tenant, brand, links))


def work_refusal(conn: Connection, tenant: str, brand: str | None) -> str | None:
    """New automated work of a client or a brand."""
    return blocked(conn, tenant, brand)


SENTENCE: dict[str, Any] = {
    RAN_OUT: "a subscription, key or address this work depends on ran out; its renewal is not recorded",
    EN.RIGHTS: "the right to a file in this post ended",
    DE.UNHEALTHY: "a link in this post does not work", DE.UNCHECKED: "a link in this post was not checked in the last 24 hours"}

__all__ = ["SENTENCE", "publish_refusal", "work_refusal"]
