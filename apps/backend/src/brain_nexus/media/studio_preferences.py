"""Preferences of the Avatar & Voice Studio with where each one comes from (beyond RC4).

One inheritance for every setting: platform < client < brand < channel < automation < the single request; at one level a
client's own choice comes after the Super Admin's. This is ``provider_pipeline`` with its database records
(``provider_selection_rules``, ``client_provider_choices``) and no second system: this module only adds the origin of each
value and a way to change one level at a time. ``null`` clears a setting there, so the inherited value counts again.

The first platform preferences are data (``config/studio_initial_preferences.json``), stored when a Super Admin imports the
lists and no platform preference exists yet. The voices in ``.env`` are only used while nothing else names one, and are
shown as that.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlalchemy import text

from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import ClientError, claim, is_platform_admin, operator_tenant, require_platform_admin
from brain_nexus.media import provider_pipeline as pp
from brain_nexus.media import provider_selection as ps
from brain_nexus.media.studio_library import Library

LEVELS = ("platform", "client", "brand", "channel", "automation")
KEYS = ("mode", "avatar", "voice_en", "voice_hi", "speech_model", "presenter_engine", "narration", "presenter",
        "presenter_audio", "script", "pictures", "broll", "motion", "quality", "pace", "delivery")
LABEL = {"mode": "Selection", "avatar": "Presenter", "voice_en": "English voice", "voice_hi": "Hindi voice",
         "speech_model": "Speech model", "presenter_engine": "Presenter engine", "narration": "Narration by",
         "presenter": "Presenter video by", "presenter_audio": "How the presenter speaks", "script": "Script by",
         "pictures": "Pictures by", "broll": "Background scenes",
         "motion": "Motion graphics", "quality": "Quality", "pace": "Pace of the voice", "delivery": "Delivery"}
CHOICES = pp.OPTIONS  # every option the page offers can be stored, and can be opened to a client
INITIAL = Path(__file__).resolve().parents[3] / "config" / "studio_initial_preferences.json"


def level_of(tenant: str | None, brand: str | None, account: str | None, automation: str | None) -> str:
    return "automation" if automation else "channel" if account else "brand" if brand else "client" if tenant else "platform"


def _where(name: str) -> tuple[str, str]:
    """(level, who set it) of a layer name of ``provider_pipeline``."""
    kind, _, rest = name.partition(":")
    if kind == "db":
        return rest.partition(":")[0], "super_admin"
    if kind == "client-choice":
        return rest.partition(":")[0], "workflow_step" if rest.endswith(":steps") else "client"
    if kind == "request":
        return "request", "request"
    return ("platform" if kind == "default" else kind), "settings_file"


@dataclass
class Preferences:
    db: Any
    settings: Any

    @property
    def library(self) -> Library:
        return Library(self.db, self.settings)

    def _at(self, p: Principal, tenant_id: str | None, brand_id: str | None, account_id: str | None, automation_id: str | None
            ) -> tuple[str | None, str | None]:
        """The checked place: only a Super Admin has the platform level."""
        if (account_id or automation_id) and not (brand_id or p.scope.brand_id):
            raise ClientError(422, "SCOPE_INCOMPLETE", "a channel and an automation need their brand")
        if is_platform_admin(p) and tenant_id is None:
            if brand_id:
                raise ClientError(422, "SCOPE_INCOMPLETE", "a brand needs its client")
            return None, None
        t, b = self.library.scope(p, tenant_id, brand_id)
        with self.db.scoped(t, b) as conn:
            if account_id:
                ps.check_channel(conn, t, b, account_id)
            if automation_id and conn.execute(text(
                    "SELECT 1 FROM automations WHERE CAST(automation_id AS text)=:a AND tenant_id=:t AND brand_id=:b"),
                    {"a": automation_id, "t": t, "b": b}).first() is None:
                raise ClientError(404, "AUTOMATION_NOT_FOUND", "automation not found for this brand")
        return t, b

    # -- reading --
    def get(self, p: Principal, *, tenant_id: str | None = None, brand_id: str | None = None, account_id: str | None = None,
            automation_id: str | None = None, **when: Any) -> dict[str, Any]:
        t, b = self._at(p, tenant_id, brand_id, account_id, automation_id)
        admin, here = is_platform_admin(p), level_of(t, b, account_id, automation_id)
        full, _adm = pp.collect(b or "", automation_id, tenant_id=t or operator_tenant(), db=self.db, account_id=account_id,
                                **when)
        try:
            now, problem = pp.merge(full), None
        except ValueError:
            now, problem = pp.merge(_adm), "SELECTION_INCOHERENT"
        seen, names = pp.trace(full), self._names(p, t, b, full)
        may = {}
        if not admin and t:
            with self.db.scoped(t, b) as conn:
                may = ps.open_options(conn, t, pp.in_reach(now.client_may, now.avatar, now.voices))
        env = _env_voices()
        out = []
        for k in KEYS:
            used = ps.in_use(now, k)
            chain = [(*_where(n), v) for n, v in seen.get(k, ())]
            mine = [x for x in chain if x[0] == here and (x[1] == "super_admin") == admin]
            below = [x for x in chain if x[0] != here or x not in mine]
            if chain and used == chain[-1][2]:
                level, by = chain[-1][0], chain[-1][1]
            elif used is None and env.get(k):  # nothing names one: the start value of this installation
                used, level, by = env[k], "installation", ".env"
            else:
                level, by = "built_in", "product"
            inherited = below[-1][2] if below else env.get(k) or getattr(pp.ProviderPipeline(), k, None)
            opts = list(CHOICES.get(k, ()))
            out.append({"key": k, "label": LABEL[k], "value": used, "value_name": names.get((k == "avatar", used)),
                        "level": level, "set_by": by, "set_here": mine[-1][2] if mine else None,
                        "inherited": inherited, "inherited_name": names.get((k == "avatar", inherited)),
                        "options": opts if admin else [o for o in may.get(k, ()) if k in CHOICES],
                        "may_change": admin and k in KEYS or not admin and bool(may.get(k)) and self._may_write(p, t),
                        "fallback": by == ".env"})
        return {"tenant_id": t, "brand_id": b, "account_id": account_id, "automation_id": automation_id, "level": here,
                "problem": problem, "version": self._version(p, t, b, account_id, automation_id), "settings": out,
                "levels": [*LEVELS, "request"],
                "client_may": {k: list(v) for k, v in now.client_may.items()} if admin else {}}

    @staticmethod
    def _may_write(p: Principal, tenant: str | None) -> bool:
        from brain_nexus.core.clients import require_client_admin

        try:
            require_client_admin(p, tenant or "")
        except ClientError:
            return False
        return True

    def _names(self, p: Principal, t: str | None, b: str | None, full: Any) -> dict[tuple[bool, str | None], str]:
        ids = {(k == "avatar", v) for k, rows in pp.trace(full).items() if k in pp.PEOPLE for _n, v in rows} | {
            (False, v) for v in _env_voices().values()}
        if not ids:
            return {}
        with self.db.scoped(t or operator_tenant(), b) as conn:
            claim(conn, t or operator_tenant(), b, platform=is_platform_admin(p))
            return {(r[0] == "avatar", r[1]): r[2] for r in conn.execute(text(
                "SELECT kind, person_id, name FROM provider_people WHERE person_id = ANY(:i)"), {"i": [x for _k, x in ids]})}

    def _version(self, p: Principal, t: str | None, b: str | None, c: str | None, a: str | None) -> int:
        if is_platform_admin(p):
            r = self._rule(t, b, c, a)
        else:
            with self.db.scoped(t, b) as conn:
                r = ps.ClientChoices.stored(conn, t or "", b, c, a)
        return int(r["version"]) if r else 0

    def _rule(self, t: str | None, b: str | None, c: str | None, a: str | None) -> dict[str, Any] | None:
        """The Super Admin's record of exactly this level, without conditions on language, content type or length."""
        with self.db.scoped(operator_tenant()) as conn:
            claim(conn, operator_tenant(), platform=True)
            r = conn.execute(text(
                "SELECT * FROM provider_selection_rules WHERE status='active' AND tenant_id IS NOT DISTINCT FROM :t AND brand_id"
                " IS NOT DISTINCT FROM :b AND account_id IS NOT DISTINCT FROM :c AND automation_id IS NOT DISTINCT FROM :a AND"
                " language IS NULL AND content_type IS NULL AND min_seconds IS NULL AND max_seconds IS NULL"),
                {"t": t, "b": b, "c": c, "a": a}).mappings().first()
        return dict(r) if r else None

    # -- writing --
    def put(self, p: Principal, *, changes: Mapping[str, str | None], expected_version: int, reason: str,
            tenant_id: str | None = None, brand_id: str | None = None, account_id: str | None = None,
            automation_id: str | None = None, client_may: Mapping[str, list[str]] | None = None) -> dict[str, Any]:
        """Change one level. ``null``: use the inherited value again."""
        t, b = self._at(p, tenant_id, brand_id, account_id, automation_id)
        at = {"tenant_id": tenant_id, "brand_id": b, "account_id": account_id, "automation_id": automation_id}
        if unknown := sorted(set(changes) - set(KEYS)):
            raise ClientError(422, "SETTING_UNKNOWN", "there is no such setting", {"settings": unknown})
        if is_platform_admin(p):
            self._put_rule(p, t, b, account_id, automation_id, changes, client_may, expected_version, reason)
        else:
            if client_may is not None:
                raise ClientError(403, "PLATFORM_ADMIN_REQUIRED", "a client cannot open settings for itself")
            store = ps.ClientChoices(self.db, self.settings)
            with self.db.scoped(t, b) as conn:
                r = store.stored(conn, t or "", b, account_id, automation_id)
            store.put(p, tenant_id=t, brand_id=b, account_id=account_id, automation_id=automation_id,
                      choice={**dict(r["choice"] if r else {}), **changes}, expected_version=expected_version)
        return self.get(p, **at)

    def _put_rule(self, p: Principal, t: str | None, b: str | None, c: str | None, a: str | None,
                  changes: Mapping[str, str | None], client_may: Mapping[str, list[str]] | None, expected: int, reason: str
                  ) -> None:
        store, r = ps.ProviderSelections(self.db, self.settings), self._rule(t, b, c, a)
        if (r["version"] if r else 0) != expected:
            raise ClientError(409, "VERSION_CONFLICT", "the settings changed since you opened them",
                              {"current_version": r["version"] if r else 0})
        sel = dict(r["selection"]) if r else {}
        voices = dict(sel.pop("voices", {}))
        for k, v in changes.items():
            box, key = (voices, k[6:]) if k.startswith("voice_") else (sel, k)
            box.pop(key, None) if v is None else box.update({key: v})
        if voices:
            sel["voices"] = voices
        if client_may is not None:
            sel["client_may"] = {k: list(v) for k, v in client_may.items() if v}
        if not sel and not r:
            return
        if not sel:
            store.update(p, str(r["rule_id"]), expected_version=expected, reason=reason, retire=True)
        elif r:
            store.update(p, str(r["rule_id"]), expected_version=expected, reason=reason, selection=sel)
        else:
            store.create(p, name=f"Studio {level_of(t, b, c, a)} preferences", selection=sel, reason=reason, tenant_id=t,
                         brand_id=b, account_id=c, automation_id=a)

    def first_start(self, p: Principal) -> bool:
        """Store the first platform preferences once. An existing platform preference is never touched."""
        require_platform_admin(p)
        if self._rule(None, None, None, None) is not None:
            return False
        with self.db.scoped(operator_tenant()) as conn:  # also not when somebody retired them on purpose
            claim(conn, operator_tenant(), platform=True)
            if conn.execute(text("SELECT 1 FROM provider_selection_rules WHERE tenant_id IS NULL LIMIT 1")).first():
                return False
        sel = {k: v for k, v in json.loads(INITIAL.read_text(encoding="utf-8")).items() if not k.startswith("_")}
        ps.ProviderSelections(self.db, self.settings).create(
            p, name="Studio platform preferences", selection=sel,
            reason="first platform preferences of the Avatar and Voice Studio; editable")
        return True


def _env_voices() -> dict[str, str]:
    """The voices and the model of the provider settings (``.env``): a start value, shown as such."""
    from brain_nexus.media.voice_tasks import _config

    cfg = _config()
    if cfg is None:
        return {}
    return {**{f"voice_{k}": v for k, v in cfg.voice_ids.items() if k in ("en", "hi")}, "speech_model": cfg.model_id}


__all__ = ["KEYS", "LABEL", "LEVELS", "Preferences", "level_of"]
