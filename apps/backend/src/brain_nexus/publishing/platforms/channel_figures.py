"""Figures of a Telegram channel or a Facebook Page, exactly as the platform gives them (Mission 48; PROPOSED). Migration 0137, ``channel_readings``.

* Telegram tells a bot one number: how many people are in the channel (``getChatMemberCount``). It gives nothing about a single post.
* Facebook gives the figures of a post (``/{post}/insights``) when the permission to read them was given; those of reels are not read yet.

Every reading is stored with its time and never changed. What the platform did not give is ``null`` with the reason, never a zero. As for YouTube, figures
are read only while "analytics" is on for the property of the account. Nothing here changes a piece or a plan.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from typing import Any

from sqlalchemy import text

from brain_nexus.core import property_gate
from brain_nexus.core.authz import Principal
from brain_nexus.core.contracts import format_utc
from brain_nexus.publishing.platforms.channel_store import ChannelError

READERS = frozenset({"publisher", "brand_editor"})
POSTS = 25  # the newest posts of a Page, one request each
SOURCE = {"telegram": "telegram_bot_api", "facebook": "facebook_graph_api"}
_LOG = logging.getLogger(__name__)


@dataclass
class ChannelFigures:
    adapter: Any  # telegram.adapter.TelegramAdapter | facebook.adapter.FacebookAdapter

    @property
    def store(self) -> Any:
        return self.adapter.store

    def view(self, p: Principal, account_id: str) -> dict[str, Any]:
        """The newest reading of the channel and of each post. Asks nobody outside."""
        tenant = p.scope.tenant_id
        with self.store.db.scoped(tenant) as conn:
            self.store.account(conn, tenant, account_id, p)
            rows = conn.execute(text("SELECT DISTINCT ON (r.level, r.post_ref) r.level, r.post_ref, r.job_id, r.metrics, r.not_reported, r.synthetic, r.read_at FROM"
                                     " channel_readings r WHERE r.tenant_id=:t AND r.account_id=:a ORDER BY r.level, r.post_ref, r.read_at DESC"),
                                {"t": tenant, "a": account_id}).mappings().all()
        return {"account_id": account_id, "platform": self.adapter.platform, "items": [
            {"level": r["level"], "post_url": self.adapter.url(r["post_ref"]) if r["post_ref"] else None, "job_id": str(r["job_id"]) if r["job_id"] else None,
             "figures": r["metrics"], "not_reported": r["not_reported"], "synthetic": r["synthetic"], "read_at": format_utc(r["read_at"])}
            for r in sorted(rows, key=lambda r: r["read_at"], reverse=True)]}

    def fetch(self, p: Principal, account_id: str) -> dict[str, Any]:
        """Ask the platform now and store what it says."""
        tenant = p.scope.tenant_id
        with self.store.db.scoped(tenant) as conn:
            acct = self.store.account(conn, tenant, account_id, p)
            if not p.roles & READERS:
                raise ChannelError(403, "FORBIDDEN", f"one of the roles {sorted(READERS)} is required")
            may = property_gate.check(conn, tenant, acct["brand_id"], "analytics", acct["property_id"])
            if not may.allowed:
                raise ChannelError(409, str(may.code), str(may.message))
        self.store.open_or_refused(tenant)
        with self.store.db.scoped(tenant) as conn:
            jobs = conn.execute(text(
                "SELECT j.job_id, j.platform_ref, s.kind FROM publication_jobs j JOIN channel_sends s ON s.tenant_id=j.tenant_id AND s.job_id=j.job_id AND s.state='SENT'"
                " WHERE j.tenant_id=:t AND j.account_id=:a AND j.state='PUBLISHED' AND s.synthetic=:syn ORDER BY s.sent_at DESC LIMIT :n"),
                {"t": tenant, "a": account_id, "syn": self.store.transport.synthetic, "n": POSTS}).all() if hasattr(self.adapter, "post_figures") else []
        c = self.store.token(tenant, account_id)[1]
        found = [("post", ref, job, *self.adapter.post_figures(tenant, account_id, ref, kind)) for job, ref, kind in jobs]
        if hasattr(self.adapter, "figures"):
            figures, why, c = self.adapter.figures(tenant, account_id)
            found.append(("channel", None, None, figures, why))
        with self.store.db.scoped(tenant, acct["brand_id"]) as conn:
            for level, ref, job, figures, why in found:
                conn.execute(text("INSERT INTO channel_readings (tenant_id, brand_id, account_id, connection_id, platform, level, job_id, post_ref, metrics, not_reported,"
                                  " source, synthetic, read_by) VALUES (:t, :b, :a, :c, :p, :l, :j, :r, CAST(:m AS jsonb), CAST(:w AS jsonb), :s, :syn, :u)"),
                             {"t": tenant, "b": acct["brand_id"], "a": account_id, "c": c["connection_id"], "p": self.adapter.platform, "l": level, "j": job, "r": ref,
                              "m": json.dumps(figures), "w": json.dumps(why), "s": SOURCE[self.adapter.platform], "syn": self.store.transport.synthetic, "u": p.actor_id})
        return self.view(p, account_id)


def read_due(services: Any, *, limit: int = 500) -> dict[str, int]:
    """One pass of the publisher worker over every really connected channel of the platforms that are switched on (for ``engine.due``)."""
    from brain_nexus.workflows.publication import machine_principal

    out = {"read": 0, "not_read": 0}
    on = {x: ChannelFigures(getattr(services, f"{x}_adapter")) for x in SOURCE if services.live is not None and services.live.on(x)}
    if not on:
        return out
    with services.engine.db.engine.begin() as conn:
        rows = list(conn.execute(text("SELECT * FROM channel_connections_to_read(:l)"), {"l": limit}).all())
    for tenant, brand, account in rows:
        try:
            with services.engine.db.scoped(tenant) as conn:
                platform = conn.execute(text("SELECT platform FROM social_accounts WHERE tenant_id=:t AND account_id=:a"), {"t": tenant, "a": account}).scalar()
            if platform not in on:
                continue
            on[platform].fetch(machine_principal(tenant, brand), account)
            out["read"] += 1
        except ChannelError as e:  # e.g. "analytics" is off for the property, or a person has to connect the account again
            out["not_read"] += 1
            _LOG.info("channel figures not read", extra={"event": "channel_figures", "code": e.code})
        except Exception as e:  # noqa: BLE001 - one channel never stops the others
            out["not_read"] += 1
            _LOG.warning("channel figures", extra={"event": "channel_figures", "code": type(e).__name__})
    return out


__all__ = ["ChannelFigures", "read_due"]
