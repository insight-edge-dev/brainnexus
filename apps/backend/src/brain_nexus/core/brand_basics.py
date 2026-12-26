"""What a brand still needs before its content can be its own (Mission 45, task T16; sandbox).

``BrandBasics.get`` reads what is really stored about a brand: who it speaks to, its subject, its look, its plan, who approves,
who presents it and when it works. Every point says ``set``, ``standard`` (nothing chosen, and what applies until then) or
``open`` (nothing happens for it yet). It reads only; nothing is started, and no point is ever filled by the program itself.

``look`` is the brand's own palette from its settings; the creative engine takes it for every new brief.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.config.settings import Settings
from brain_nexus.core import content_strategy
from brain_nexus.core.approval_decision import effective_policy
from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import LOOK_KEYS, ClientError, target_tenant
from brain_nexus.infra.db import Database

POLICY_TEXT = {"single_independent": "One other person approves each piece.", "dual_independent": "Two different people approve each piece."}


def palette_of(settings: Mapping[str, Any] | None) -> dict[str, str]:
    return {role: str((settings or {})[key]) for key, role in LOOK_KEYS.items() if (settings or {}).get(key)}


def look(conn: Connection, tenant: str, brand: str) -> dict[str, str]:
    """The brand's stored colours by role; empty when none were chosen."""
    return palette_of(conn.execute(text("SELECT settings FROM brands WHERE brand_id=:b AND tenant_id=:t"),
                                   {"b": brand, "t": tenant}).scalar())


def _short(s: Any, n: int = 140) -> str:
    v = " ".join(str(s).split())
    return v if len(v) <= n else v[:n - 1].rstrip() + "…"


@dataclass
class BrandBasics:
    db: Database
    settings: Settings

    def get(self, p: Principal, tenant_id: str | None, brand: str) -> dict[str, Any]:
        tid = target_tenant(p, tenant_id)
        if p.scope.brand_id not in (None, brand):
            raise ClientError(404, "NOT_FOUND", "brand not found")
        with self.db.scoped(tid, brand) as conn:
            b = conn.execute(text("SELECT name, status, settings FROM brands WHERE brand_id=:b AND tenant_id=:t"),
                             {"b": brand, "t": tid}).mappings().first()
            if b is None:
                raise ClientError(404, "NOT_FOUND", "brand not found")
            items = self._read(conn, tid, brand, b["settings"] or {})
        items += [self._logo(tid, brand), self._presenter(tid, brand)]
        return {"brand_id": brand, "name": b["name"], "items": items, "ready": sum(i["state"] == "set" for i in items)}

    def _read(self, conn: Connection, tid: str, brand: str, s: dict[str, Any]) -> list[dict[str, Any]]:
        q = {"t": tid, "b": brand}
        niche = conn.execute(text("SELECT n.name FROM brand_niche_selections x JOIN taxonomy_nodes n ON n.node_id = x.node_id WHERE"
                                  " x.tenant_id=:t AND x.brand_id=:b AND x.status='active' ORDER BY x.is_primary DESC, n.name"), q).scalars().all()
        plan = content_strategy.in_force(conn, tid, brand)
        waiting = conn.execute(text("SELECT status FROM content_strategies WHERE tenant_id=:t AND brand_id=:b AND status IN"
                                    " ('DRAFT','SUBMITTED')"), q).scalar()
        autos = dict(conn.execute(text("SELECT status, count(*) FROM automations WHERE tenant_id=:t AND brand_id=:b AND status <> 'archived'"
                                       " GROUP BY status"), q).all())
        times = conn.execute(text("SELECT count(*) FROM automation_schedules WHERE tenant_id=:t AND brand_id=:b AND status='active'"),
                             q).scalar_one()
        channels = conn.execute(text("SELECT platform, posts_per_week FROM channel_schedule_config WHERE tenant_id=:t AND brand_id=:b"
                                     " ORDER BY platform, channel_id"), q).all()
        policy, source, regulated = effective_policy(conn, tid, brand)
        voice = [x for x in (s.get("tone"), s.get("brand_voice")) if x]
        colours = palette_of(s)
        pillars = s.get("content_pillars") or []
        approves = POLICY_TEXT[policy] + (" Regulated topics also need a qualified reviewer." if regulated else "")

        def item(key: str, label: str, state: str, detail: str) -> dict[str, Any]:
            return {"key": key, "label": label, "state": state, "detail": detail}

        return [
            item("audience", "Who it speaks to", *(("set", _short(s["audience"])) if s.get("audience") else
                                                   ("open", "Say who the content is for."))),
            item("voice", "How it speaks", *(("set", _short(" · ".join(voice))) if voice else
                                             ("standard", "Until you choose, content is written in calm, plain words."))),
            item("niche", "Category and subject", *(("set", _short(", ".join(niche))) if niche else
                                                    ("open", "Choose the subject, so that research and knowledge fit the brand."))),
            item("pillars", "Main themes", *(("set", _short(", ".join(map(str, pillars)))) if pillars else
                                             ("open", "Name the themes this brand talks about."))),
            item("look", "Colours", *(("set", ", ".join(f"{role} {c}" for role, c in colours.items())) if colours else
                                      ("standard", "Until you choose, the neutral colours of the platform are used."))),
            item("strategy", "Content plan", *(("set", f"Version {plan['version']} is approved and in force.") if plan else
                                               ("open", {"DRAFT": "A draft exists. Send it to another person for approval.",
                                                         "SUBMITTED": "It waits for another person's approval."}.get(
                                                   waiting or "", "Write what the brand publishes and how often.")))),
            item("approval", "Who approves", "standard" if source == "default" else "set", approves),
            item("workflows", "Workflows", *(("set", f"{autos['active']} working" + (f", {autos['draft']} as a draft" if autos.get("draft") else "") + ".")
                                             if autos.get("active") else
                                             ("open", f"{sum(autos.values())} prepared, none is working." if autos else "No workflow is set up yet."))),
            item("schedule", "Dates and frequency", *(("set", " · ".join(
                [*([f"{times} running {'schedule' if times == 1 else 'schedules'}"] if times else []),
                 *(f"{ {'whatsapp': 'WhatsApp', 'youtube': 'YouTube'}[pl]}: {n} a week" for pl, n in channels)])) if times or channels else
                ("open", "Nothing is planned by date yet. Work starts only by hand."))),
        ]

    def _logo(self, tid: str, brand: str) -> dict[str, Any]:
        from brain_nexus.media.creative.references import logo_for

        if logo_for(self.db, tid, brand, datetime.now(timezone.utc).date()):
            return {"key": "logo", "label": "Logo", "state": "set", "detail": "An approved logo stands on new pieces."}
        return {"key": "logo", "label": "Logo", "state": "standard",
                "detail": "Until a logo is added and approved, the name of the brand is written on the pieces."}

    def _presenter(self, tid: str, brand: str) -> dict[str, Any]:
        from brain_nexus.media.provider_pipeline import resolve_safe

        sel, problem = resolve_safe(brand, tenant_id=tid, db=self.db)
        out = {"key": "presenter", "label": "Presenter and voice"}
        if problem:
            return {**out, "state": "open", "detail": "The choice could not be read. Open the page to check it."}
        chosen = [*(["a presenter"] if sel.avatar else []),
                  *([f"a voice for {len(sel.voices)} {'language' if len(sel.voices) == 1 else 'languages'}"] if sel.voices else [])]
        if chosen:
            return {**out, "state": "set", "detail": "Chosen: " + " and ".join(chosen) + "."}
        return {**out, "state": "standard", "detail": "Until you choose, no person appears and a standard voice speaks."}


__all__ = ["BrandBasics", "look", "palette_of"]
