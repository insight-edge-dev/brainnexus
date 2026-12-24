"""Provider selection kept in the database (Mission 43, operator OP-11, beyond RC4; migration 0049; sandbox, pre-T00).

The Super Admin's version of ``provider_pipeline``'s registry: the same selections and the same precedence (platform
default < client < brand < language / content type / length < automation), but audited, versioned and editable without a
file or a restart. Where both exist, the database wins. A selection chooses; it authorizes nothing: a paid request
still needs its activation, budget, consent and the gateway's own decision.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from typing import Any

from pydantic import ValidationError
from sqlalchemy import Connection, text

from brain_nexus.config.settings import Settings
from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import ClientError, claim, operator_tenant, require_platform_admin, row
from brain_nexus.core.taxonomy import audit_event, uuid_or_422
from brain_nexus.infra.db import Database
from brain_nexus.media import provider_pipeline as pp

SCOPE = ("tenant_id", "brand_id", "automation_id")
WHEN = ("language", "content_type", "min_seconds", "max_seconds")
COLS = ("rule_id, name, tenant_id, brand_id, automation_id, language, content_type, min_seconds, max_seconds, selection,"
        " status, version, reason, updated_by, created_at, updated_at")
LEVELS = ("platform", "client", "brand", "rule", "automation")


def level(r: dict[str, Any]) -> str:
    if r["automation_id"]:
        return "automation"
    if any(r[k] is not None for k in WHEN):
        return "rule"
    return "brand" if r["brand_id"] else "client" if r["tenant_id"] else "platform"


def layers(conn: Connection, *, tenant_id: str, brand_id: str, automation_id: str | None, language: str | None,
           content_type: str | None, seconds: float | None) -> list[tuple[str, pp.PipelineOverride]]:
    """The database selections that apply to one piece, weakest first (row-level security hides other clients')."""
    rows = [dict(r) for r in conn.execute(text(
        f"SELECT {COLS} FROM provider_selection_rules WHERE status='active' AND (tenant_id IS NULL OR tenant_id=:t)"
        " AND (brand_id IS NULL OR brand_id=:b) AND (automation_id IS NULL OR automation_id=:a) LIMIT 2000"),
        {"t": tenant_id, "b": brand_id, "a": automation_id or ""}).mappings()]
    hit = []
    for r in rows:
        w = {k: r[k] for k in WHEN if r[k] is not None}
        if w and not pp.PipelineWhen(**w).matches(client=tenant_id, brand=brand_id, language=language,
                                                  content_type=content_type, seconds=seconds):
            continue
        weight = len(w) + (r["tenant_id"] is not None) + (r["brand_id"] is not None)
        hit.append((LEVELS.index(level(r)), weight, r["updated_at"], r))
    hit.sort(key=lambda x: x[:3])
    return [(f"db:{level(r)}:{r['name']}", pp.PipelineOverride.model_validate(r["selection"])) for *_x, r in hit]


@dataclass
class ProviderSelections:
    db: Database
    settings: Settings

    # ---- reading -----------------------------------------------------------------------------------------------
    def resolve(self, tenant_id: str, brand_id: str, automation_id: str | None = None, *, language: str | None = None,
                content_type: str | None = None, seconds: float | None = None) -> tuple[pp.ProviderPipeline, str | None]:
        return pp.resolve_safe(brand_id, automation_id, tenant_id=tenant_id, language=language,
                               content_type=content_type, seconds=seconds, db=self.db)

    def list(self, p: Principal, *, tenant_id: str | None = None, include_retired: bool = False) -> dict[str, Any]:
        require_platform_admin(p)
        with self.db.scoped(operator_tenant()) as conn:
            claim(conn, operator_tenant(), platform=True)
            rows = [row(r) for r in conn.execute(text(
                f"SELECT {COLS} FROM provider_selection_rules WHERE (:r OR status='active')"
                " AND (CAST(:t AS text) IS NULL OR tenant_id=:t OR tenant_id IS NULL)"
                " ORDER BY status, tenant_id NULLS FIRST, brand_id NULLS FIRST, created_at LIMIT 2000"),
                {"r": include_retired, "t": tenant_id}).mappings()]
        return {"items": [{**r, "level": level(r)} for r in rows], "levels": list(LEVELS),
                "choices": {"text": ["openai", "mock"], "narration": ["elevenlabs", "openai", "mock", "none"],
                            "presenter": ["heygen", "mock", "none"],
                            "presenter_audio": ["provider_tts", "external_audio_lipsync", "assembly"]}}

    def history(self, p: Principal, rule_id: str) -> dict[str, Any]:
        require_platform_admin(p)
        rid = uuid_or_422(rule_id, "rule_id")
        with self.db.scoped(operator_tenant()) as conn:
            claim(conn, operator_tenant(), platform=True)
            rows = [row(r) for r in conn.execute(text(
                "SELECT version, record, recorded_at FROM provider_selection_versions WHERE rule_id=CAST(:r AS uuid)"
                " ORDER BY version DESC LIMIT 200"), {"r": rid}).mappings()]
        if not rows:
            raise ClientError(404, "NOT_FOUND", "selection not found")
        return {"rule_id": rid, "items": rows}

    # ---- writing -----------------------------------------------------------------------------------------------
    @staticmethod
    def _check(selection: dict[str, Any], when: dict[str, Any]) -> dict[str, Any]:
        try:
            o = pp.PipelineOverride.model_validate(selection)
            if when:
                pp.PipelineWhen(**when)
            out = o.model_dump(mode="json", exclude_none=True)
            if not out.get("voices"):
                out.pop("voices", None)
            if not out:
                raise ValueError("choose at least one provider")
            pp.ProviderPipeline(voices=o.voices)
        except (ValidationError, ValueError) as e:
            msg = e.errors()[0]["msg"] if isinstance(e, ValidationError) else str(e)
            raise ClientError(422, "SELECTION_INVALID", str(msg)[:300]) from None
        return out

    def _coherent(self, conn: Connection, r: dict[str, Any]) -> None:
        """The selection as this scope would resolve it; an impossible combination is refused when it is written."""
        found = layers(conn, tenant_id=r["tenant_id"] or "", brand_id=r["brand_id"] or "",
                       automation_id=r["automation_id"], language=r["language"], content_type=r["content_type"],
                       seconds=r["min_seconds"] or r["max_seconds"])
        try:
            pp.merge([("default", pp.load_registry().default), *found])
        except ValueError as e:
            raise ClientError(422, "SELECTION_INCOHERENT", str(getattr(e, "errors", lambda: [{"msg": e}])()[0]["msg"]
                                                              )[:300]) from None

    def create(self, p: Principal, *, name: str, selection: dict[str, Any], reason: str, **scope: Any) -> dict[str, Any]:
        require_platform_admin(p)
        vals = {k: scope.get(k) for k in (*SCOPE, *WHEN)}
        sel = self._check(selection, {k: vals[k] for k in WHEN if vals[k] is not None})
        if vals["brand_id"] and not vals["tenant_id"] or vals["automation_id"] and not vals["brand_id"]:
            raise ClientError(422, "SCOPE_INCOMPLETE", "a brand needs its client, an automation needs its brand")
        rid = str(uuid.uuid4())
        with self.db.scoped(operator_tenant()) as conn:
            if vals["tenant_id"]:  # read the client's own brand list under the client's claim
                claim(conn, vals["tenant_id"])
                if conn.execute(text("SELECT 1 FROM tenants WHERE tenant_id=:t"), {"t": vals["tenant_id"]}).first() is None:
                    raise ClientError(404, "CLIENT_NOT_FOUND", "client not found")
            claim(conn, vals["tenant_id"] or operator_tenant(), platform=True)
            conn.execute(text(
                f"INSERT INTO provider_selection_rules (rule_id, name, {', '.join((*SCOPE, *WHEN))}, selection, reason,"
                f" updated_by) VALUES (CAST(:rid AS uuid), :name, {', '.join(':' + k for k in (*SCOPE, *WHEN))},"
                " CAST(:sel AS jsonb), :reason, :who)"),
                {"rid": rid, "name": name, "sel": json.dumps(sel), "reason": reason, "who": p.actor_id, **vals})
            return self._finish(conn, p, rid, "provider_selection.created", vals)

    def update(self, p: Principal, rule_id: str, *, expected_version: int, reason: str,
               selection: dict[str, Any] | None = None, name: str | None = None, retire: bool = False) -> dict[str, Any]:
        require_platform_admin(p)
        rid = uuid_or_422(rule_id, "rule_id")
        with self.db.scoped(operator_tenant()) as conn:
            claim(conn, operator_tenant(), platform=True)
            q = f"SELECT {COLS} FROM provider_selection_rules WHERE rule_id=CAST(:r AS uuid)"
            if (found := conn.execute(text(q), {"r": rid}).mappings().first()) is None:
                raise ClientError(404, "NOT_FOUND", "selection not found")
            claim(conn, found["tenant_id"] or operator_tenant(), platform=True)  # the lock needs the row's own claim
            r = conn.execute(text(q + " FOR UPDATE"), {"r": rid}).mappings().one()
            if r["status"] == "retired":
                raise ClientError(409, "SELECTION_RETIRED", "a retired selection does not change; create a new one")
            if r["version"] != expected_version:
                raise ClientError(409, "VERSION_CONFLICT", "the selection changed since you opened it",
                                  {"current_version": r["version"]})
            sel = r["selection"] if selection is None else self._check(selection, {})
            conn.execute(text("UPDATE provider_selection_rules SET name=:n, selection=CAST(:s AS jsonb), status=:st,"
                              " reason=:re, updated_by=:w WHERE rule_id=CAST(:r AS uuid)"),
                         {"n": name or r["name"], "s": json.dumps(sel), "st": "retired" if retire else "active",
                          "re": reason, "w": p.actor_id, "r": rid})
            return self._finish(conn, p, rid, "provider_selection.retired" if retire else "provider_selection.updated",
                                dict(r))

    def _finish(self, conn: Connection, p: Principal, rid: str, event: str, scope: dict[str, Any]) -> dict[str, Any]:
        r = row(conn.execute(text(f"SELECT {COLS} FROM provider_selection_rules WHERE rule_id=CAST(:r AS uuid)"),
                             {"r": rid}).mappings().one())
        self._coherent(conn, r)
        detail = {"rule_id": rid, "version": r["version"], "name": r["name"], "selection": r["selection"],
                  "reason": r["reason"], **{k: scope.get(k) for k in SCOPE}}
        claim(conn, operator_tenant(), platform=True)
        audit_event(conn, self.settings, tenant=operator_tenant(), actor=p.actor_id, event_type=event, ref=rid,
                    detail=detail)
        return {**r, "level": level(r)}


__all__ = ["ProviderSelections", "layers", "level", "LEVELS"]
