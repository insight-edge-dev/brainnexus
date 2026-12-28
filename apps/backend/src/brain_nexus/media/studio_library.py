"""What a client may use of the providers' avatars and voices, and what it keeps (Avatar & Voice Studio, beyond RC4).

Four things per client, each isolated by row-level security (migration 0055): favourites, collections the Super Admin
assigned, documented rights (own avatars and voices, or the right to a provider's) and what was really used before.

Every entry answers two different questions:

* ``selectable``: may this client choose it at all? Only what is not offered to the client, or no longer exists, is not.
* ``needed_for_real``: what is still missing before a real, paid piece may use it (plan, rights, verified engine). A simulated
  run needs none of it, so these never stop a choice or a test.
"""

from __future__ import annotations

import json
import re
import uuid
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import (ClientError, claim, is_platform_admin, operator_tenant, require_client_admin,
                                      require_platform_admin, row, target_tenant)
from brain_nexus.core.separation import own_accounts, verdict
from brain_nexus.core.taxonomy import audit_both, audit_event, uuid_or_422
from brain_nexus.media import provider_accounts as pa
from brain_nexus.media import studio_minors as minors
from brain_nexus.media import video_tasks as vt
from brain_nexus.media import voice_ends as ve
from brain_nexus.media import voice_tasks as vo
from brain_nexus.media.studio_catalogue import WORDS, list_states
from brain_nexus.memory import revocation, withdrawals

ENGINE_NAME = {"heygen-avatar-6": "avatar_6", "avatar_iii": "avatar_3"}  # the engines our pipeline uses
LICENSED = ("stock", "provider_library")
AVATAR_USES = ("presenter_segment", "long_form_intro", "short_presenter")
VOICE_USES = ("narration", "short_narration", "presenter_audio")
SAY = {
    minors.CODE: minors.SAY,
    "NOT_OFFERED_TO_THIS_CLIENT": "It is in no collection that this client may use.",
    "NO_LONGER_AVAILABLE": "The provider no longer lists it.",
    "WITHDRAWN": "Its owner has withdrawn it.",
    "NOT_READY": "The provider has not finished preparing it.",
    "RIGHTS_NOT_RECORDED": "No documented right to use it is recorded for this brand.",
    "RIGHTS_EXPIRED": "The recorded right to use it has expired.",
    "RIGHTS_NOT_FOR_THIS_USE": "The recorded right does not cover this brand, language or use.",
    "PLAN_NOT_READ": "The provider account has not been read yet, so the plan is not known.",
    "PLAN_READ_TOO_OLD": "The provider account was read more than 7 days ago.",
    "PAID_PLAN_REQUIRED": "Commercial use needs a paid plan at the provider.",
    "NOT_IN_THIS_PLAN": "The provider offers this voice only on other plans.",
    "NO_SUPPORTED_ENGINE": "It works with no presenter engine that this product uses.",
    "VOICE_ENDED": "The provider announced the end of this voice, and that day has passed.",
    "SIMULATED_ONLY": "A placeholder for tests. It never appears in a real piece.",
}


def needs(code: str) -> dict[str, str]:
    return {"code": code, "message": SAY[code]}


# ---- what applies to one client and brand -----------------------------------------------------------------------------
@dataclass
class Standing:
    """Everything the two questions depend on, read once per answer."""

    tenant_id: str
    brand_id: str | None
    all_open: bool                                    # a Super Admin chooses from everything
    offered: set[tuple[str, str, str]]
    collections: dict[tuple[str, str, str], list[str]]
    rights: list[dict[str, Any]]
    favourites: set[tuple[str, str, str]]
    avatars: Mapping[str, vt.AvatarConsent]           # rights in force: the owner's files and the approved records
    voices: Mapping[str, vo.VoiceConsent]
    facts: pa.AccountFacts | None
    today: date


def consents_of(rows: Iterable[Mapping[str, Any]]) -> tuple[dict[str, vt.AvatarConsent], dict[str, vo.VoiceConsent]]:
    """Approved records of one client in the shape every request path already checks."""
    faces: dict[str, vt.AvatarConsent] = {}
    sounds: dict[str, vo.VoiceConsent] = {}
    for r in rows:
        if r["status"] != "APPROVED":
            continue
        base = {"consent_ref": r["consent_ref"], "recorded_by": r["decided_by"], "brands": tuple(r["brands"]),
                "expires_on": r["expires_on"], "allowed_uses": tuple(r["uses"])}
        try:
            if r["kind"] == "avatar":
                faces[r["person_id"]] = vt.AvatarConsent(avatar_id=r["person_id"], subject="stock" if r["subject"] in LICENSED
                                                         else r["subject"], voice_ids=tuple(r["voice_ids"]), **base)
            else:
                sounds[r["person_id"]] = vo.VoiceConsent(voice_id=r["person_id"], languages=tuple(r["languages"]),
                                                         subject="provider_library" if r["subject"] in LICENSED
                                                         else r["subject"], **base)
        except ValueError:  # a record that does not fit is no consent
            continue
    return faces, sounds


def in_force(db: Any, tenant: str, brand: str | None) -> tuple[dict[str, vt.AvatarConsent], dict[str, vo.VoiceConsent]]:
    """The owner's registries plus this client's approved records; the owner's own entry wins. A consent that was withdrawn for
    this brand counts for nobody, whatever a record or a registry says (also after a backup was put back). Every path that asks for
    a consent asks here."""
    with db.scoped(tenant, brand or None) as conn:
        return in_force_in(conn, tenant, brand)


def in_force_in(conn: Connection, tenant: str, brand: str | None) -> tuple[dict[str, vt.AvatarConsent], dict[str, vo.VoiceConsent]]:
    """``in_force`` inside an open transaction of this client. The withdrawals stand behind the wall of the brand, so the brand is
    named for that one question and the transaction goes on as before."""
    from brain_nexus.media.render import presenter_video as pv

    faces, sounds = consents_of(_rights(conn, tenant))
    gone: set[str] = set()
    if brand:
        name = text("SELECT set_config('app.brand_id', :b, true)")
        was = conn.execute(text("SELECT current_setting('app.brand_id', true)")).scalar() or ""
        conn.execute(name, {"b": brand})
        gone = {t["subject_id"] for t in revocation.active(conn, brand, kind="presenter_consent")}
        conn.execute(name, {"b": was})
    return ({k: v for k, v in {**faces, **pv.load_consents_safe("heygen", None)}.items() if k not in gone},
            {k: v for k, v in {**sounds, **vo.load_consents_safe()}.items() if k not in gone})


def _rights(conn: Connection, tenant: str) -> list[dict[str, Any]]:
    return [dict(r) for r in conn.execute(text(
        "SELECT * FROM studio_rights WHERE tenant_id=:t ORDER BY created_at DESC LIMIT 2000"), {"t": tenant}).mappings()]


def _allowed(rows: Iterable[Mapping[str, Any]], brand: str, kind: str, person: str) -> bool:
    """Does an approved record or the owner's registry allow this avatar or voice for the brand today?"""
    from brain_nexus.media.render import presenter_video as pv

    today = date.today()
    own = (pv.load_consents_safe("heygen", None) if kind == "avatar" else vo.load_consents_safe()).get(person)
    ended = getattr(own, "revoked_on", None)
    return own is not None and brand in own.brands and own.expires_on >= today and not (ended and ended <= today) or any(
        x["status"] == "APPROVED" and (x["kind"], x["person_id"]) == (kind, person) and brand in x["brands"] and x["expires_on"] >= today for x in rows)


def without_right(conn: Connection, tenant: str, brand: str, right_id: str) -> set[str]:
    """The avatar or voice of a withdrawn record that nothing else allows for this brand: what was made with it is held
    (``revocation.sweep_conn``). Empty while another record or the owner's registry still allows it."""
    rows = _rights(conn, tenant)
    r = next((x for x in rows if str(x["right_id"]) == right_id), None)
    return set() if r is None or _allowed(rows, brand, r["kind"], r["person_id"]) else {r["person_id"]}


def withdrawn_in(db: Any, tenant: str, brand: str, sha256: str) -> str | None:
    """The avatar or voice in a stored clip or narration whose consent was withdrawn for this brand; None: nobody's was."""
    with db.scoped(tenant, brand) as conn:
        people = {(k, r[k]) for r in conn.execute(text(
            "SELECT avatar_id AS avatar, voice_id AS voice FROM video_jobs WHERE tenant_id=:t AND brand_id=:b AND asset_sha256=:s AND NOT synthetic"),
            {"t": tenant, "b": brand, "s": sha256}).mappings() for k in ("avatar", "voice")}
        people |= {("voice", v) for v in vo.VoiceCache().voices_of(tenant, brand, sha256)}
        if not people:
            return None
        rows = _rights(conn, tenant)
        gone = {t["subject_id"] for t in revocation.active(conn, brand, kind="presenter_consent")}
    ended = {(r["kind"], r["person_id"]) for r in rows if r["status"] == "REVOKED" and brand in r["brands"]}
    return next((p for k, p in sorted(people) if p in gone or (k, p) in ended and not _allowed(rows, brand, k, p)), None)


def offered(conn: Connection, tenant: str) -> dict[tuple[str, str, str], list[str]]:
    """(provider, kind, id) -> the names of the active collections that offer it to this client."""
    out: dict[tuple[str, str, str], list[str]] = {}
    for r in conn.execute(text(
            "SELECT i.provider_id, i.kind, i.person_id, c.name FROM studio_collection_clients a JOIN studio_collections c"
            " ON c.collection_id = a.collection_id AND c.status = 'active' JOIN studio_collection_items i ON"
            " i.collection_id = c.collection_id WHERE a.tenant_id=:t ORDER BY c.name LIMIT 20000"), {"t": tenant}):
        out.setdefault((r[0], r[1], r[2]), []).append(r[3])
    return out


def open_ids(conn: Connection, tenant: str) -> dict[str, set[str]]:
    """The avatar and voice ids a client may choose besides those named in ``client_may``: its collections and its own
    records that are approved and in force."""
    out: dict[str, set[str]] = {"avatar": set(), "voice": set()}
    for (_p, kind, pid) in offered(conn, tenant):
        out[kind].add(pid)
    for r in _rights(conn, tenant):
        if r["status"] == "APPROVED" and r["expires_on"] >= date.today():
            out[r["kind"]].add(r["person_id"])
    return out


def standing(db: Any, p: Principal, tenant: str, brand: str | None) -> Standing:
    from brain_nexus.media import provider_pipeline as pp

    sel, _why = pp.resolve_safe(brand or "", tenant_id=tenant, db=db)
    with db.scoped(tenant, brand or None) as conn:
        col, rights = offered(conn, tenant), _rights(conn, tenant)
        fav = {tuple(r) for r in conn.execute(text("SELECT provider_id, kind, person_id FROM studio_favourites WHERE"
                                                   " tenant_id=:t"), {"t": tenant})}
    may = {*col, *(("heygen", "avatar", x) for x in (*sel.client_may.get("avatar", ()), sel.avatar) if x),
           *(("elevenlabs", "voice", x) for x in sel.voices.values()),  # what is in force for the client is open to it
           *(("elevenlabs", "voice", x) for k in ("voice_en", "voice_hi") for x in sel.client_may.get(k, ())),
           *((r["provider_id"], r["kind"], r["person_id"]) for r in rights
             if r["status"] == "APPROVED" and r["expires_on"] >= date.today())}  # as in ``open_ids``
    faces, sounds = in_force(db, tenant, brand)
    return Standing(tenant, brand, is_platform_admin(p), may, col, rights, fav, faces, sounds, pa.load(), date.today())


def rights_state(st: Standing, x: Mapping[str, Any], *, language: str | None = None, use: str | None = None) -> dict[str, Any]:
    """The documented right to this avatar or voice for the brand: in force, or why not."""
    pid = x["person_id"]
    if x["provider_id"] == "mock":
        return {"status": "NOT_NEEDED", "expires_on": None}
    if x["kind"] == "avatar":
        c: Any = st.avatars.get(pid)
        fits = c is not None and (use or c.allowed_uses[0]) in c.allowed_uses
    else:
        c = st.voices.get(pid)
        fits = c is not None and (use or c.allowed_uses[0]) in c.allowed_uses and (not language or language in c.languages) \
            and not (c.revoked_on and c.revoked_on <= st.today)
    if c is None or vt.recorder_is_ai(c.recorded_by):
        old = next((r for r in st.rights if (r["kind"], r["person_id"]) == (x["kind"], pid)), None)
        return {"status": {"REQUESTED": "REQUESTED", "REJECTED": "REJECTED", "REVOKED": "REVOKED"}.get(
            (old or {}).get("status", ""), "NOT_RECORDED"), "expires_on": None}
    if c.expires_on < st.today:
        return {"status": "EXPIRED", "expires_on": c.expires_on}
    if st.brand_id is not None and st.brand_id not in c.brands or not fits:
        return {"status": "NOT_COVERED", "expires_on": c.expires_on}
    return {"status": "IN_FORCE", "expires_on": c.expires_on}


def judge(st: Standing, x: Mapping[str, Any], *, language: str | None = None, use: str | None = None) -> dict[str, Any]:
    """``selectable`` with its reasons, and what a real piece would still need."""
    key = (x["provider_id"], x["kind"], x["person_id"])
    f, blocked, real = x.get("facts") or {}, [], []
    ends = f.get("ends_at_unix")
    if minors.labelled(x):  # first, and for everybody: no collection, right or role opens it
        blocked.append(needs(minors.CODE))
    if not x.get("available", True):
        blocked.append(needs("NO_LONGER_AVAILABLE"))
    if ends is not None and ends <= datetime.now(timezone.utc).timestamp():
        blocked.append(needs("WITHDRAWN"))
    if x.get("status") in ("processing", "failed"):
        blocked.append(needs("NOT_READY"))
    if not st.all_open and key not in st.offered and x["provider_id"] != "mock":
        blocked.append(needs("NOT_OFFERED_TO_THIS_CLIENT"))
    right = rights_state(st, x, language=language, use=use)
    if x["provider_id"] == "mock":
        real.append(needs("SIMULATED_ONLY"))
    else:
        if right["status"] != "IN_FORCE":
            real.append(needs({"EXPIRED": "RIGHTS_EXPIRED", "NOT_COVERED": "RIGHTS_NOT_FOR_THIS_USE"}.get(
                right["status"], "RIGHTS_NOT_RECORDED")))
        for code, prov, _msg in pa.problems(st.facts, (x["provider_id"],)):
            real.append(needs({"ACCOUNT_NOT_READ": "PLAN_NOT_READ", "PLAN_NOT_KNOWN": "PLAN_NOT_READ",
                               "ACCOUNT_READ_TOO_OLD": "PLAN_READ_TOO_OLD"}.get(code, "PAID_PLAN_REQUIRED")))
        plan = st.facts.elevenlabs.plan if st.facts and st.facts.elevenlabs else None
        if x["provider_id"] == "elevenlabs" and plan and f.get("tiers") and plan not in f["tiers"] and \
                x.get("person_type") != "premade":
            real.append(needs("NOT_IN_THIS_PLAN"))
        if ve.over(voice_end(x)):
            real.append(needs("VOICE_ENDED"))
        if x["kind"] == "avatar" and not engines(x):
            real.append(needs("NO_SUPPORTED_ENGINE"))
    return {"selectable": not blocked, "blocked_by": blocked, "needed_for_real": list({n["code"]: n for n in real}.values()),
            "rights": right, "collections": st.collections.get(key, []), "favourite": key in st.favourites}


def voice_end(x: Mapping[str, Any]) -> ve.End | None:
    if x["kind"] != "voice":
        return None
    return ve.end_of(x["provider_id"], x.get("person_type"), (x.get("facts") or {}).get("ends_at_unix"),
                     seen_at=x.get("last_seen_at"))


def engines(x: Mapping[str, Any]) -> list[str]:
    return [ENGINE_NAME[e] for e in ENGINE_NAME if e in (x.get("engines") or ())]


def person_view(st: Standing, x: Mapping[str, Any], *, language: str | None = None) -> dict[str, Any]:
    """One entry for a page. No provider address: ``previews`` says which of our own preview routes have a file."""
    f = x.get("facts") or {}
    out = {k: x.get(k) for k in ("provider_id", "kind", "person_id", "name", "group_id", "gender", "orientation")}
    out |= {k: list(x.get(k) or ()) for k in ("tags", "styles", "clothing", "backgrounds", "languages", "accents")}
    out |= {"type": x.get("person_type"), "engines": engines(x), "provider_engines": list(x.get("engines") or ()),
            "available": bool(x.get("available", True)), "own": bool(x.get("restricted")), "last_seen_at": x.get("last_seen_at"),
            "previews": [n for n in ("image", "video", "audio") if x.get(f"preview_{n}_url")]}
    if x["kind"] == "voice":
        end = voice_end(x)
        out["voice"] = {"characteristics": f.get("labels") or {}, "description": f.get("description"),
                        "verified_languages": f.get("verified_languages") or [], "tiers": f.get("tiers") or [],
                        "models": f.get("models") or [], "from_voice_library": bool(f.get("shared")),
                        "notice_days": f.get("notice_days"), "free_plan_allowed": f.get("free_plan_allowed"),
                        "ends_on": end.on if end else None, "note": end.note if end else _voice_note(f)}
    return {**out, **judge(st, x, language=language)}


def _voice_note(f: Mapping[str, Any]) -> str | None:
    if f.get("shared"):
        return "From the Voice Library: its owner can withdraw it" + (
            f" with {f['notice_days']} days' notice." if f.get("notice_days") is not None else ".")
    return None


# ---- reading the catalogue ---------------------------------------------------------------------------------------------
SORTS = {"name": "lower(name), person_id", "newest": "first_seen_at DESC, lower(name), person_id",
         "group": "group_id NULLS LAST, lower(name), person_id"}
ARRAYS = {"style": "styles", "clothing": "clothing", "background": "backgrounds", "language": "languages",
          "accent": "accents", "tag": "tags"}


@dataclass
class Library:
    db: Any
    settings: Any

    # -- scope --
    def scope(self, p: Principal, tenant_id: str | None, brand_id: str | None) -> tuple[str, str | None]:
        """The client and brand a request is about, checked against the caller and the client's own brand list."""
        t = target_tenant(p, tenant_id)
        if p.scope.brand_id is not None and brand_id not in (None, p.scope.brand_id):
            raise ClientError(403, "SCOPE_DENIED", "brand is outside the authenticated scope")
        b = p.scope.brand_id or brand_id
        if b is not None or is_platform_admin(p):
            with self.db.scoped(t, b) as conn:
                q = "SELECT 1 FROM brands WHERE brand_id=:b AND tenant_id=:t" if b else "SELECT 1 FROM tenants WHERE tenant_id=:t"
                if conn.execute(text(q), {"b": b, "t": t}).first() is None:
                    raise ClientError(404, "NOT_FOUND", "brand not found" if b else "client not found")
        return t, b

    def _see(self, conn: Connection, p: Principal, tenant: str, brand: str | None) -> None:
        """A Super Admin also sees the account's own avatars and voices; anybody else only with an approved record."""
        claim(conn, tenant, brand, platform=is_platform_admin(p))

    def person(self, p: Principal, tenant: str, brand: str | None, kind: str, provider: str, pid: str) -> dict[str, Any]:
        with self.db.scoped(tenant, brand) as conn:
            self._see(conn, p, tenant, brand)
            r = conn.execute(text("SELECT * FROM provider_people WHERE provider_id=:p AND kind=:k AND person_id=:i"),
                             {"p": provider, "k": kind, "i": pid}).mappings().first()
        if r is None or minors.labelled(r) and not is_platform_admin(p):
            raise ClientError(404, "NOT_FOUND", "not in the catalogue")
        return dict(r)

    def browse(self, p: Principal, kind: str, *, tenant_id: str | None, brand_id: str | None, q: str | None = None,
               only: str | None = None, sort: str = "name", limit: int = 48, offset: int = 0, include_gone: bool = False,
               **f: Any) -> dict[str, Any]:
        """One page of the catalogue. ``only``: selectable | favourites | recent | <collection id>. A client sees the whole
        public catalogue with what is not open to it marked; it can ask for the selectable ones only."""
        t, b = self.scope(p, tenant_id, brand_id)
        st = standing(self.db, p, t, b)
        where, args = ["kind=:kind"], {"kind": kind, "lim": limit, "off": offset}
        if not include_gone:
            where.append("available")
        if kind == "avatar" and (only == "selectable" or not is_platform_admin(p)):  # only a Super Admin sees them, blocked
            where.append(f"NOT {minors.SQL}")
            args["minor"] = minors.POSTGRES
        for i, w in enumerate((q or "").split()[:8]):
            where.append(f"(name || ' ' || array_to_string(tags, ' ') || ' ' || person_id || ' ' || coalesce(facts->>'description',"
                         f" '')) ILIKE :q{i}")
            args[f"q{i}"] = "%" + re.sub(r"([\\%_])", r"\\\1", w) + "%"
        for k, col in ARRAYS.items():
            if f.get(k):
                where.append(f"{col} @> CAST(:{k} AS text[])")
                args[k] = [f[k]]
        for k, col in (("provider", "provider_id"), ("gender", "gender"), ("orientation", "orientation"),
                       ("type", "person_type"), ("group", "group_id")):
            if f.get(k):
                where.append(f"{col}=:{k}")
                args[k] = f[k]
        if f.get("engine"):
            where.append("engines && CAST(:engine AS text[])")
            args["engine"] = [e for e, n in ENGINE_NAME.items() if n == f["engine"]]
        order = SORTS.get(sort, SORTS["name"])
        if only:
            ids = self._only(p, st, kind, only)
            where.append("(provider_id || ':' || person_id) = ANY(:ids)")
            args["ids"] = ids
            if only == "recent":
                order = "array_position(CAST(:ids AS text[]), provider_id || ':' || person_id)"
        with self.db.scoped(t, b) as conn:
            self._see(conn, p, t, b)
            total = conn.execute(text(f"SELECT count(*) FROM provider_people WHERE {' AND '.join(where)}"), args).scalar() or 0
            rows = [dict(r) for r in conn.execute(text(
                f"SELECT * FROM provider_people WHERE {' AND '.join(where)} ORDER BY {order} LIMIT :lim OFFSET :off"),
                args).mappings()]
        lists = [{k: r[k] for k in ("provider_id", "read_at", "complete_read_at", "age_days", "stale")}
                 for r in list_states(self.db, kind)]
        return {"tenant_id": t, "brand_id": b, "kind": kind, "total": total, "limit": limit, "offset": offset, "lists": lists,
                "items": [person_view(st, r, language=f.get("language")) for r in rows]}

    def _only(self, p: Principal, st: Standing, kind: str, only: str) -> list[str]:
        if only == "favourites":
            return [f"{a}:{c}" for a, k, c in st.favourites if k == kind]
        if only == "recent":
            return [f"{r['provider_id']}:{r['person_id']}" for r in self.recent(p, st.tenant_id, st.brand_id, kind)]
        if only == "selectable":
            return [f"{a}:{c}" for a, k, c in st.offered if k == kind] + [f"mock:{vt.MOCK_AVATAR if kind == 'avatar' else vt.MOCK_VOICE}"]
        cid = uuid_or_422(only, "only")
        with self.db.scoped(st.tenant_id, st.brand_id) as conn:
            self._see(conn, p, st.tenant_id, st.brand_id)
            return [f"{r[0]}:{r[1]}" for r in conn.execute(text(
                "SELECT provider_id, person_id FROM studio_collection_items WHERE collection_id=CAST(:c AS uuid) AND kind=:k"),
                {"c": cid, "k": kind})]

    def filters(self, p: Principal, kind: str) -> dict[str, Any]:
        """The values the filters can take, with how many entries each has."""
        t = target_tenant(p, p.scope.tenant_id if not is_platform_admin(p) else operator_tenant())
        out: dict[str, list[dict[str, Any]]] = {}
        with self.db.scoped(t) as conn:
            self._see(conn, p, t, None)
            hide, args = ("", {"k": kind}) if is_platform_admin(p) else (f" AND NOT {minors.SQL}",
                                                                        {"k": kind, "minor": minors.POSTGRES})
            for name, col in (("style", "styles"), ("clothing", "clothing"), ("background", "backgrounds"),
                              ("language", "languages"), ("accent", "accents")):
                out[name] = [{"value": r[0], "count": r[1]} for r in conn.execute(text(
                    f"SELECT x, count(*) FROM provider_people, unnest({col}) AS x WHERE kind=:k AND available{hide} GROUP BY 1"
                    " ORDER BY 2 DESC, 1 LIMIT 100"), args)]
            for name, col in (("gender", "gender"), ("orientation", "orientation"), ("type", "person_type"),
                              ("provider", "provider_id")):
                out[name] = [{"value": r[0], "count": r[1]} for r in conn.execute(text(
                    f"SELECT {col}, count(*) FROM provider_people WHERE kind=:k AND available AND {col} IS NOT NULL{hide} GROUP BY 1"
                    " ORDER BY 2 DESC, 1 LIMIT 100"), args)]
            out["engine"] = [{"value": n, "count": conn.execute(text(
                f"SELECT count(*) FROM provider_people WHERE kind=:k AND available AND :e = ANY(engines){hide}"),
                {**args, "e": e}).scalar() or 0} for e, n in ENGINE_NAME.items()] if kind == "avatar" else []
        return {"kind": kind, "filters": {k: v for k, v in out.items() if v}, "sorts": list(SORTS),
                "source": "Styles, clothing and backgrounds are words from the provider's own names and tags. The gender label "
                          "is the provider's own as well. Nothing is derived from a picture or a person's name."
                if kind == "avatar" else "Accents and characteristics are the provider's own labels."}

    # -- what was really used --
    def recent(self, p: Principal, tenant: str, brand: str | None, kind: str, limit: int = 60) -> list[dict[str, Any]]:
        """From the records of real work: presenter clips that were ordered and choices stored with a run."""
        col = "avatar_id" if kind == "avatar" else "voice_id"
        with self.db.scoped(tenant, brand) as conn:
            return [dict(r) for r in conn.execute(text(
                "SELECT provider_id, person_id, max(at) AS last_used_at, count(*) AS times, bool_and(simulated) AS simulated FROM ("
                f" SELECT provider_id, {col} AS person_id, created_at AS at, provider_id = 'mock' AS simulated FROM video_jobs"
                f"  WHERE tenant_id=:t AND (CAST(:b AS text) IS NULL OR brand_id=:b)"
                f" UNION ALL SELECT {'avatar_provider' if kind == 'avatar' else 'voice_provider'}, {col}, created_at, simulated"
                f"  FROM studio_selections s WHERE tenant_id=:t AND (CAST(:b AS text) IS NULL OR brand_id=:b) AND {col} IS NOT NULL"
                "   AND execution_id IS NOT NULL AND ask->>'test' IS NULL) u WHERE person_id IS NOT NULL GROUP BY 1, 2 ORDER BY 3 DESC LIMIT :n"),
                {"t": tenant, "b": brand, "n": limit}).mappings()]

    # -- favourites --
    def favourite(self, p: Principal, *, tenant_id: str | None, kind: str, provider_id: str, person_id: str, on: bool
                  ) -> dict[str, Any]:
        t, b = self.scope(p, tenant_id, None)
        if not p.human:
            raise ClientError(403, "HUMAN_REQUIRED", "a person keeps the favourites")
        self.person(p, t, b, kind, provider_id, person_id)
        with self.db.scoped(t, b) as conn:
            a = {"t": t, "p": provider_id, "k": kind, "i": person_id, "w": p.actor_id}
            if on:
                conn.execute(text("INSERT INTO studio_favourites (tenant_id, provider_id, kind, person_id, added_by) VALUES"
                                  " (:t, :p, :k, :i, :w) ON CONFLICT DO NOTHING"), a)
            else:
                conn.execute(text("DELETE FROM studio_favourites WHERE tenant_id=:t AND provider_id=:p AND kind=:k AND"
                                  " person_id=:i"), a)
        return {"provider_id": provider_id, "kind": kind, "person_id": person_id, "favourite": on}

    # -- collections --
    def collections(self, p: Principal, *, tenant_id: str | None = None) -> list[dict[str, Any]]:
        """A Super Admin sees all of them; a client the active ones it was given."""
        admin = is_platform_admin(p)
        t = operator_tenant() if admin else target_tenant(p, tenant_id)
        with self.db.scoped(t) as conn:
            claim(conn, t, platform=admin)
            rows = [row(r) for r in conn.execute(text(
                "SELECT c.*, (SELECT count(*) FROM studio_collection_items i WHERE i.collection_id=c.collection_id AND"
                " i.kind='avatar') AS avatars, (SELECT count(*) FROM studio_collection_items i WHERE"
                " i.collection_id=c.collection_id AND i.kind='voice') AS voices, coalesce((SELECT array_agg(a.tenant_id ORDER BY"
                " a.tenant_id) FROM studio_collection_clients a WHERE a.collection_id=c.collection_id), '{}') AS clients"
                " FROM studio_collections c WHERE (:adm OR c.status='active') AND (CAST(:only AS text) IS NULL OR EXISTS (SELECT 1"
                " FROM studio_collection_clients a WHERE a.collection_id=c.collection_id AND a.tenant_id=:only))"
                " ORDER BY c.status, lower(c.name) LIMIT 500"), {"adm": admin, "only": tenant_id}).mappings()]
        keep = ("collection_id", "name", "description", "status", "version", "avatars", "voices", "updated_at")
        return [{**{k: r[k] for k in keep}, "clients": r["clients"] if admin else [t]} for r in rows]

    def save_collection(self, p: Principal, cid: str | None, *, name: str | None = None, description: str | None = None,
                        retire: bool | None = None, add: Sequence[Mapping[str, str]] = (),
                        remove: Sequence[Mapping[str, str]] = (), clients: Sequence[str] | None = None,
                        expected_version: int | None = None) -> dict[str, Any]:
        require_platform_admin(p)
        new = cid is None
        cid = str(uuid.uuid4()) if new else uuid_or_422(str(cid), "collection_id")
        op = operator_tenant()
        with self.db.scoped(op) as conn:
            for c in clients or ():
                claim(conn, c)
                if conn.execute(text("SELECT 1 FROM tenants WHERE tenant_id=:t"), {"t": c}).first() is None:
                    raise ClientError(404, "CLIENT_NOT_FOUND", f"client not found: {c}")
            claim(conn, op, platform=True)
            if new:
                conn.execute(text("INSERT INTO studio_collections (collection_id, tenant_id, name, description, updated_by) VALUES"
                                  " (CAST(:i AS uuid), :t, :n, :d, :w)"),
                             {"i": cid, "t": op, "n": name, "d": description or "", "w": p.actor_id})
            else:
                r = conn.execute(text("SELECT * FROM studio_collections WHERE collection_id=CAST(:i AS uuid) FOR UPDATE"),
                                 {"i": cid}).mappings().first()
                if r is None:
                    raise ClientError(404, "NOT_FOUND", "collection not found")
                if r["version"] != expected_version:
                    raise ClientError(409, "VERSION_CONFLICT", "the collection changed since you opened it",
                                      {"current_version": r["version"]})
                conn.execute(text("UPDATE studio_collections SET name=:n, description=:d, status=:s, version=version+1,"
                                  " updated_by=:w, updated_at=clock_timestamp() WHERE collection_id=CAST(:i AS uuid)"),
                             {"i": cid, "n": name or r["name"], "w": p.actor_id, "d": r["description"] if description is None
                              else description, "s": r["status"] if retire is None else "retired" if retire else "active"})
            if bad := minors.among(self.db, [x["person_id"] for x in add if x["kind"] == "avatar"]):
                raise ClientError(422, minors.CODE, minors.SAY, {"person_ids": sorted(bad)[:20]})
            for x in add:
                if conn.execute(text(
                        "INSERT INTO studio_collection_items (collection_id, tenant_id, provider_id, kind, person_id, added_by)"
                        " SELECT CAST(:c AS uuid), :t, provider_id, kind, person_id, :w FROM provider_people WHERE provider_id=:p"
                        " AND kind=:k AND person_id=:i ON CONFLICT (collection_id, provider_id, kind, person_id) DO UPDATE SET"
                        " added_by=studio_collection_items.added_by RETURNING 1"),
                        {"c": cid, "t": op, "w": p.actor_id, "p": x["provider_id"], "k": x["kind"], "i": x["person_id"]}
                        ).first() is None:
                    raise ClientError(422, "PERSON_UNKNOWN", "not in the catalogue", {"person_id": x["person_id"]})
            for x in remove:
                conn.execute(text("DELETE FROM studio_collection_items WHERE collection_id=CAST(:c AS uuid) AND provider_id=:p AND"
                                  " kind=:k AND person_id=:i"),
                             {"c": cid, "p": x["provider_id"], "k": x["kind"], "i": x["person_id"]})
            if clients is not None:
                conn.execute(text("DELETE FROM studio_collection_clients WHERE collection_id=CAST(:c AS uuid) AND NOT tenant_id ="
                                  " ANY(:l)"), {"c": cid, "l": list(clients)})
                for c in dict.fromkeys(clients):
                    conn.execute(text("INSERT INTO studio_collection_clients (collection_id, tenant_id, assigned_by) VALUES"
                                      " (CAST(:c AS uuid), :t, :w) ON CONFLICT DO NOTHING"), {"c": cid, "t": c, "w": p.actor_id})
            audit_event(conn, self.settings, tenant=op, actor=p.actor_id, ref=cid,
                        event_type="studio.collection_" + ("created" if new else "changed"),
                        detail={"name": name, "added": len(add), "removed": len(remove), "retire": retire,
                                "clients": list(clients) if clients is not None else None})
        return next(c for c in self.collections(p) if c["collection_id"] == cid)

    # -- documented rights (own avatars and voices, or the right to a provider's) --
    def rights(self, p: Principal, *, tenant_id: str | None) -> list[dict[str, Any]]:
        t, b = self.scope(p, tenant_id, None)
        with self.db.scoped(t, b) as conn:
            rows = [row(r) for r in _rights(conn, t) if b is None or b in r["brands"]]
            mine = own_accounts(conn, t, p, [r["requested_by"] for r in rows if self._why_not(p, r, ()) is None])
        admin = is_platform_admin(p) or p.scope.brand_id is None
        return [{**{k: v for k, v in r.items() if k not in ("tenant_id",)}, "consent_ref": r["consent_ref"] if admin else None,
                 "in_force": r["status"] == "APPROVED" and str(r["expires_on"])[:10] >= date.today().isoformat(),
                 **verdict(self._why_not(p, r, mine))} for r in rows]

    @staticmethod
    def _why_not(p: Principal, r: Mapping[str, Any], mine: Collection[str]) -> str | None:
        """Why this person may not approve the right (None: may): the list and the decision ask the same."""
        return ("NOT_OPEN" if r["status"] != "REQUESTED" else
                "ROLE" if not is_platform_admin(p) or not p.human or vt.recorder_is_ai(p.actor_id) else
                "OWN_WORK" if r["subject"] not in LICENSED and r["requested_by"] in mine else None)

    def request_right(self, p: Principal, *, tenant_id: str | None, body: Mapping[str, Any]) -> dict[str, Any]:
        t, _b = self.scope(p, tenant_id, None)
        require_client_admin(p, t)
        if not p.human or vt.recorder_is_ai(p.actor_id):
            raise ClientError(403, "HUMAN_REQUIRED", "a named person records a right")
        kind = body["kind"]
        uses, allowed = list(body["uses"]), AVATAR_USES if kind == "avatar" else VOICE_USES
        if not uses or set(uses) - set(allowed):
            raise ClientError(422, "USES_INVALID", "choose at least one of the listed uses", {"uses": list(allowed)})
        if kind == "avatar" and not body["voice_ids"] or kind == "voice" and not body["languages"]:
            raise ClientError(422, "RIGHT_INCOMPLETE", "an avatar needs its approved voices, a voice its languages")
        if body["expires_on"] <= date.today():
            raise ClientError(422, "RIGHTS_EXPIRED", "the end of the right is in the past")
        rid = str(uuid.uuid4())
        with self.db.scoped(t) as conn:
            known = {r[0] for r in conn.execute(text("SELECT brand_id FROM brands WHERE tenant_id=:t"), {"t": t})}
            if set(body["brands"]) - known or not body["brands"]:
                raise ClientError(422, "BRAND_UNKNOWN", "name brands of this client")
            conn.execute(text(
                "INSERT INTO studio_rights (right_id, tenant_id, provider_id, kind, person_id, display_name, custom, subject,"
                " consent_ref, brands, languages, uses, voice_ids, expires_on, requested_by) VALUES (CAST(:i AS uuid), :t,"
                " :provider_id, :kind, :person_id, :display_name, :custom, :subject, :consent_ref, :brands, :languages, :uses,"
                " :voice_ids, :expires_on, :w)"),
                {"i": rid, "t": t, "w": p.actor_id, **{k: body[k] for k in (
                    "provider_id", "kind", "person_id", "display_name", "custom", "subject", "consent_ref", "expires_on")},
                 **{k: list(body[k]) for k in ("brands", "languages", "uses", "voice_ids")}})
            audit_both(conn, self.settings, p, t, "studio.right_requested", rid,
                       {"kind": kind, "person_id": body["person_id"], "subject": body["subject"], "brands": list(body["brands"]),
                        "expires_on": body["expires_on"].isoformat()})
        return next(r for r in self.rights(p, tenant_id=tenant_id) if r["right_id"] == rid)

    def decide_right(self, p: Principal, right_id: str, *, tenant_id: str | None, decision: str, note: str) -> dict[str, Any]:
        """APPROVED and REJECTED by a human Super Admin; REVOKED also by the client's own administrator, at once."""
        t, _b = self.scope(p, tenant_id, None)
        rid = uuid_or_422(right_id, "right_id")
        if decision == "REVOKED":
            require_client_admin(p, t)
        else:
            require_platform_admin(p)
        if not p.human or vt.recorder_is_ai(p.actor_id):
            raise ClientError(403, "HUMAN_REQUIRED", "a named person decides about a right")
        with self.db.scoped(t) as conn:
            claim(conn, t, platform=is_platform_admin(p))
            r = conn.execute(text("SELECT * FROM studio_rights WHERE right_id=CAST(:i AS uuid) AND tenant_id=:t FOR UPDATE"),
                             {"i": rid, "t": t}).mappings().first()
            if r is None:
                raise ClientError(404, "NOT_FOUND", "right not found")
            if r["status"] != ("APPROVED" if decision == "REVOKED" else "REQUESTED"):
                raise ClientError(409, "ALREADY_DECIDED", f"this right is {r['status'].lower()}")
            if decision == "APPROVED" and self._why_not(p, r, own_accounts(conn, t, p, [r["requested_by"]])):
                raise ClientError(403, "SECOND_PERSON_REQUIRED", "the likeness or voice of a person needs a second person's "
                                  "approval")
            conn.execute(text("UPDATE studio_rights SET status=:s, decided_by=:w, decided_at=clock_timestamp(), decision_note=:n"
                              " WHERE right_id=CAST(:i AS uuid)"), {"s": decision, "w": p.actor_id, "n": note, "i": rid})
            audit_both(conn, self.settings, p, t, f"studio.right_{decision.lower()}", rid,
                       {"kind": r["kind"], "person_id": r["person_id"], "note": note})
            gone = self._keep_withdrawn(conn, t, r, p.actor_id, note) if decision == "REVOKED" else []
        withdrawals.publish(self.settings, gone)
        return next(x for x in self.rights(p, tenant_id=tenant_id) if x["right_id"] == rid)

    @staticmethod
    def _keep_withdrawn(conn: Connection, tenant: str, right: Mapping[str, Any], actor: str, note: str) -> list[dict[str, Any]]:
        """The withdrawal in the ledger outside the database: a backup from before it does not bring the right back. Finished pieces
        with this face or voice are held, so that nobody approves or publishes them any more."""
        out = []
        for (b,) in conn.execute(text("SELECT brand_id FROM brands WHERE tenant_id=:t AND brand_id = ANY(:b) ORDER BY brand_id"),
                                 {"t": tenant, "b": list(right["brands"])}).all():
            claim(conn, tenant, b)
            out.append(revocation.record(conn, tenant_id=tenant, brand_id=b, kind="presenter_consent",
                                         subject_id=f"{revocation.RIGHT}{right['right_id']}", content_sha256=None,
                                         source_event="studio.right_revoked", reason=note, actor_id=actor))
            revocation.sweep_conn(conn, tenant, b, out[-1:])
        return out


def dumps(v: Any) -> str:
    return json.dumps(v, sort_keys=True, default=str)


__all__ = ["Library", "SAY", "Standing", "WORDS", "consents_of", "dumps", "engines", "in_force", "judge", "offered", "open_ids",
           "person_view", "standing"]
