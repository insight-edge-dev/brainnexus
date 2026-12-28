"""Provider selection kept in the database (Mission 43, operator OP-11, beyond RC4; migration 0049; sandbox, pre-T00).

The Super Admin's version of ``provider_pipeline``'s registry: the same selections and the same precedence (platform
default < client < brand < language / content type / length < automation), but audited, versioned and editable without a
file or a restart. Where both exist, the database wins. A selection chooses; it authorizes nothing: a paid request
still needs its activation, budget, consent and the gateway's own decision.
"""

from __future__ import annotations

import json
import uuid
from contextlib import nullcontext
from dataclasses import dataclass
from types import SimpleNamespace
from typing import Any

from pydantic import ValidationError
from sqlalchemy import Connection, text

from brain_nexus.config.settings import Settings
from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import (ClientError, claim, operator_tenant, require_client_admin, require_platform_admin,
                                      row, target_tenant)
from brain_nexus.core.taxonomy import audit_event, uuid_or_422
from brain_nexus.infra.db import Database
from brain_nexus.connectors.adapters.heygen_studio import CAPABILITIES
from brain_nexus.media import provider_pipeline as pp

SCOPE = ("tenant_id", "brand_id", "account_id", "automation_id")  # account_id: one channel (migration 0055)
WHEN = ("language", "content_type", "min_seconds", "max_seconds")
COLS = ("rule_id, name, tenant_id, brand_id, account_id, automation_id, language, content_type, min_seconds, max_seconds, selection,"
        " status, version, reason, updated_by, created_at, updated_at")
LEVELS = ("platform", "client", "brand", "rule", "channel", "automation")


def level(r: dict[str, Any]) -> str:
    if r["automation_id"]:
        return "automation"
    if r["account_id"]:
        return "channel"
    if any(r[k] is not None for k in WHEN):
        return "rule"
    return "brand" if r["brand_id"] else "client" if r["tenant_id"] else "platform"


def layers(conn: Connection, *, tenant_id: str, brand_id: str, automation_id: str | None, language: str | None,
           content_type: str | None, seconds: float | None, account_id: str | None = None) -> list[tuple[str, pp.PipelineOverride]]:
    """The database selections that apply to one piece, weakest first (row-level security hides other clients')."""
    rows = [dict(r) for r in conn.execute(text(
        f"SELECT {COLS} FROM provider_selection_rules WHERE status='active' AND (tenant_id IS NULL OR tenant_id=:t)"
        " AND (brand_id IS NULL OR brand_id=:b) AND (automation_id IS NULL OR automation_id=:a)"
        " AND (account_id IS NULL OR account_id=:c) LIMIT 2000"),
        {"t": tenant_id, "b": brand_id, "a": automation_id or "", "c": account_id or ""}).mappings()]
    hit = []
    for r in rows:
        w = {k: r[k] for k in WHEN if r[k] is not None}
        if w and not pp.PipelineWhen(**w).matches(client=tenant_id, brand=brand_id, language=language,
                                                  content_type=content_type, seconds=seconds):
            continue
        weight = len(w) + (r["tenant_id"] is not None) + (r["brand_id"] is not None) + (r["account_id"] is not None)
        hit.append((LEVELS.index(level(r)), weight, r["updated_at"], r))
    hit.sort(key=lambda x: x[:3])
    return [(f"db:{level(r)}:{r['name']}", pp.PipelineOverride.model_validate(r["selection"])) for *_x, r in hit]


def client_layers(conn: Connection, tenant_id: str, brand_id: str, may: dict[str, tuple[str, ...]], *,
                  account_id: str | None = None, automation_id: str | None = None,
                  steps: pp.PipelineOverride | None = None) -> list[tuple[str, pp.PipelineOverride]]:
    """The client's own choices (all its brands, one brand, one channel, one automation, the steps of a workflow), cut down
    to what it may choose NOW: an option the Super Admin took away stops counting at once, without touching the record."""
    found = [(choice_level(r), dict(r["choice"])) for r in conn.execute(text(
        "SELECT brand_id, account_id, automation_id, choice FROM client_provider_choices WHERE tenant_id=:t AND"
        " (brand_id IS NULL OR brand_id=:b) AND (account_id IS NULL OR account_id=:c) AND (automation_id IS NULL OR"
        " automation_id=:a) ORDER BY brand_id NULLS FIRST, automation_id NULLS FIRST, account_id NULLS FIRST"),
        {"t": tenant_id, "b": brand_id, "c": account_id or "", "a": automation_id or ""}).mappings()]
    if steps is not None:
        found.append(("automation:steps", choice_of(steps)))
    if not found:
        return []
    may = open_options(conn, tenant_id, may)
    return [(f"client-choice:{lvl}", _override(use)) for lvl, c in found if (use := {
        k: v for k, v in c.items() if v in may.get(k, ())})]


def choice_level(r: Any) -> str:
    return "automation" if r["automation_id"] else "channel" if r["account_id"] else "brand" if r["brand_id"] else "client"


def choice_of(o: pp.PipelineOverride) -> dict[str, str]:
    return {**{k: v for k in pp.FIELDS if (v := getattr(o, k)) is not None}, **{f"voice_{k}": v for k, v in o.voices.items()}}


def open_options(conn: Connection, tenant_id: str, may: dict[str, tuple[str, ...]]) -> dict[str, tuple[str, ...]]:
    """What a client may choose: ``may`` (the settings opened in a selection and the people in force, ``pp.in_reach``), the
    people of its collections, its own recorded ones and the simulated ones, and always whether the choice is manual or
    automatic. The same people as ``studio_library.judge`` calls selectable, so both pages say the same."""
    from brain_nexus.media.studio_library import open_ids

    ids = open_ids(conn, tenant_id)
    for kind, pid in conn.execute(text("SELECT kind, person_id FROM provider_people WHERE provider_id='mock' AND available")):
        ids[kind].add(pid)
    out = {**may, "mode": pp.OPTIONS["mode"]}
    for k in pp.PEOPLE:
        out[k] = tuple(dict.fromkeys((*may.get(k, ()), *sorted(ids["avatar" if k == "avatar" else "voice"]))))
    return {k: v for k, v in out.items() if v}


def _override(choice: dict[str, str]) -> pp.PipelineOverride:
    voices = {k[6:]: v for k, v in choice.items() if k.startswith("voice_")}
    return pp.PipelineOverride.model_validate({**{k: v for k, v in choice.items() if not k.startswith("voice_")},
                                               "voices": voices})


def check_channel(conn: Connection, tenant_id: str, brand_id: str | None, account_id: str) -> None:
    if conn.execute(text("SELECT 1 FROM social_accounts WHERE account_id=:a AND tenant_id=:t AND brand_id=:b"),
                    {"a": account_id, "t": tenant_id, "b": brand_id}).first() is None:
        raise ClientError(404, "CHANNEL_NOT_FOUND", "channel not found for this brand")


def in_use(sel: pp.ProviderPipeline, key: str) -> str | None:
    return sel.voices.get(key[6:]) if key.startswith("voice_") else getattr(sel, key)


@dataclass
class ClientChoices:
    """The limited settings page of a client: it sees and changes only what the Super Admin allows."""

    db: Database
    settings: Settings

    def get(self, p: Principal, *, tenant_id: str | None, brand_id: str | None) -> dict[str, Any]:
        t, b = self._scope(p, tenant_id, brand_id)
        sel, problem = pp.resolve_safe(b or "", tenant_id=t, db=self.db)
        with self.db.scoped(t, b) as conn:
            r = self.stored(conn, t, b)
        may = sel.client_may
        return {"tenant_id": t, "brand_id": b, "problem": "SETTINGS_UNREADABLE" if problem else None,
                "settings": [{"key": k, "options": list(may[k]), "chosen": (r["choice"].get(k) if r else None),
                              "in_use": in_use(sel, k)} for k in (*pp.OPTIONS, *pp.PEOPLE) if k in may],
                "version": r["version"] if r else 0, "updated_by": r["updated_by"] if r else None,
                "updated_at": r["updated_at"] if r else None}

    @staticmethod
    def stored(conn: Connection, t: str, b: str | None, c: str | None = None, a: str | None = None, *, lock: bool = False
               ) -> Any:
        """The client's record of one level: all brands, a brand, a channel or an automation."""
        return conn.execute(text(
            "SELECT * FROM client_provider_choices WHERE tenant_id=:t AND brand_id IS NOT DISTINCT FROM :b AND"
            " account_id IS NOT DISTINCT FROM :c AND automation_id IS NOT DISTINCT FROM :a" + (" FOR UPDATE" if lock else "")),
            {"t": t, "b": b, "c": c, "a": a}).mappings().first()

    def put(self, p: Principal, *, tenant_id: str | None, brand_id: str | None, choice: dict[str, str | None],
            expected_version: int, account_id: str | None = None, automation_id: str | None = None) -> dict[str, Any]:
        t, b = self._scope(p, tenant_id, brand_id)
        require_client_admin(p, t)
        sel = pp.resolve_safe(b or "", automation_id, tenant_id=t, db=self.db, account_id=account_id)[0]
        with self.db.scoped(t, b) as conn:
            may = open_options(conn, t, pp.in_reach(sel.client_may, sel.avatar, sel.voices))
        new = {k: v for k, v in choice.items() if v is not None}
        bad = sorted(k for k, v in new.items() if v not in may.get(k, ()))
        if bad:
            raise ClientError(403, "OPTION_NOT_ALLOWED", "this option is not open to your organisation",
                              {"settings": bad})
        with self.db.scoped(t, b) as conn:
            r = self.stored(conn, t, b, account_id, automation_id, lock=True)
            if (r["version"] if r else 0) != expected_version:
                raise ClientError(409, "VERSION_CONFLICT", "the settings changed since you opened them",
                                  {"current_version": r["version"] if r else 0})
            self.write(conn, p.actor_id, t, b, r, new, account_id=account_id, automation_id=automation_id)
        return self.get(p, tenant_id=t, brand_id=b)

    def write(self, conn: Connection, actor: str, t: str, b: str | None, r: Any, new: dict[str, str], *,
              account_id: str | None = None, automation_id: str | None = None, why: dict[str, Any] | None = None) -> None:
        """Store ``new`` in the place of the locked record ``r`` (None: there is none yet). Who may do it and which options are
        open is checked before; here only that the options work together."""
        at = {"account_id": account_id, "automation_id": automation_id}
        cid = str(r["choice_id"]) if r else str(uuid.uuid4())
        conn.execute(text(
            "UPDATE client_provider_choices SET choice=CAST(:c AS jsonb), updated_by=:w WHERE choice_id=CAST(:i AS uuid)"
            if r else "INSERT INTO client_provider_choices (choice_id, tenant_id, brand_id, account_id, automation_id,"
                      " choice, updated_by) VALUES (CAST(:i AS uuid), :t, :b, :account_id, :automation_id,"
                      " CAST(:c AS jsonb), :w)"),
            {"i": cid, "c": json.dumps(new, sort_keys=True), "w": actor, "t": t, "b": b, **at})
        same = SimpleNamespace(scoped=lambda *_a: nullcontext(conn))  # reads what this transaction wrote
        now = pp.resolve_safe(b or "", automation_id, tenant_id=t, db=same, account_id=account_id)[0]
        if any(in_use(now, k) != v for k, v in new.items()):
            raise ClientError(422, "SELECTION_INCOHERENT", "these options do not work together")
        audit_event(conn, self.settings, tenant=t, actor=actor, event_type="provider_choice.updated", ref=cid,
                    detail={"brand_id": b, **at, "choice": new, "from_version": r["version"] if r else 0, **(why or {})})

    def _scope(self, p: Principal, tenant_id: str | None, brand_id: str | None) -> tuple[str, str | None]:
        t = target_tenant(p, tenant_id)
        if p.scope.brand_id is not None and brand_id not in (None, p.scope.brand_id):
            raise ClientError(403, "SCOPE_DENIED", "brand is outside the authenticated scope")
        b = p.scope.brand_id or brand_id
        if b is not None:
            with self.db.scoped(t, b) as conn:
                if conn.execute(text("SELECT 1 FROM brands WHERE brand_id=:b AND tenant_id=:t"),
                                {"b": b, "t": t}).first() is None:
                    raise ClientError(404, "NOT_FOUND", "brand not found")
        return t, b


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
                "choices": {"text": ["openai", "mock"], "narration": ["elevenlabs", "heygen", "openai", "mock", "none"],
                            "presenter": ["heygen", "mock", "none"],
                            "presenter_audio": ["provider_tts", "external_audio_lipsync", "assembly"],
                            **{k: list(pp.OPTIONS[k]) for k in ("script", "presenter_engine", "pictures", "broll", "motion", "quality")}},
                "client_options": {k: list(v) for k, v in pp.OPTIONS.items()},
                "capabilities": [dict(c) for c in CAPABILITIES]}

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
    def _not_listed(self, ids: list[str]) -> list[str]:
        if not ids:
            return []
        with self.db.scoped(operator_tenant()) as conn:
            claim(conn, operator_tenant(), platform=True)
            have = set(conn.execute(text("SELECT person_id FROM provider_people WHERE person_id = ANY(:i)"), {"i": ids}).scalars())
        return [x for x in ids if x not in have]

    def _check(self, selection: dict[str, Any], when: dict[str, Any]) -> dict[str, Any]:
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
        from brain_nexus.media import provider_people as who
        from brain_nexus.media import studio_minors as minors

        if unknown := self._not_listed(who.unknown(o)):  # a typing mistake would otherwise show up much later
            raise ClientError(422, "PERSON_UNKNOWN", "an avatar or voice is neither in the last reading of the provider "
                              "accounts nor on record with a consent", {"unknown": unknown[:20]})
        if bad := minors.among(self.db, (o.avatar, *(o.client_may or {}).get("avatar", ()))):
            raise ClientError(422, minors.CODE, minors.SAY, {"person_ids": sorted(bad)[:20]})
        return out

    def _coherent(self, conn: Connection, r: dict[str, Any]) -> None:
        """The selection as this scope would resolve it; an impossible combination is refused when it is written."""
        found = layers(conn, tenant_id=r["tenant_id"] or "", brand_id=r["brand_id"] or "",
                       automation_id=r["automation_id"], account_id=r["account_id"], language=r["language"],
                       content_type=r["content_type"],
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
        if vals["brand_id"] and not vals["tenant_id"] or not vals["brand_id"] and (vals["automation_id"] or
                                                                                   vals["account_id"]):
            raise ClientError(422, "SCOPE_INCOMPLETE", "a brand needs its client; an automation and a channel need their brand")
        rid = str(uuid.uuid4())
        with self.db.scoped(operator_tenant()) as conn:
            if vals["tenant_id"]:  # read the client's own brand list under the client's claim
                claim(conn, vals["tenant_id"])
                if conn.execute(text("SELECT 1 FROM tenants WHERE tenant_id=:t"), {"t": vals["tenant_id"]}).first() is None:
                    raise ClientError(404, "CLIENT_NOT_FOUND", "client not found")
                if vals["account_id"]:
                    check_channel(conn, vals["tenant_id"], vals["brand_id"], vals["account_id"])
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


__all__ = ["ClientChoices", "ProviderSelections", "choice_level", "choice_of", "client_layers", "in_use", "layers", "level",
           "LEVELS", "open_options"]
