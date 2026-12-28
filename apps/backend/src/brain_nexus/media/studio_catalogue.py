"""The avatars and voices the providers offer, kept in the database (Avatar & Voice Studio, beyond RC4; migration 0055).

Everything stored here is what the provider itself states. ``styles``, ``clothing`` and ``backgrounds`` are words found in
the provider's own name and tags and nothing else (``WORDS``); nobody's origin, nationality or religion is derived, stored
or offered as a filter, and no picture is analysed. An entry that disappears is marked unavailable, never deleted.

The lists come from the files a person already read (``import_files``: no request) or from a reading that a human Super
Admin starts while the switch is on (``Reader.sync``). A reading that stops, comes back empty or much shorter than the known
list changes nothing about the entries it did not see; it goes on later from the page it had reached. Neither provider
documents a "changed since" filter, so a reading is always the whole list, stored page by page. Development mode only. Previews reach the browser through our own
route: the provider's signed address never leaves the server, and a run-out address is read again for that one entry.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import threading
import uuid
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, NamedTuple

from sqlalchemy import Connection, text

from brain_nexus.config.environment import REPO_ROOT, ROOT_ENV_FILE, parse_env_file
from brain_nexus.connectors import catalogue_client as cc
from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import ClientError, claim, operator_tenant, require_platform_admin, row
from brain_nexus.core.guardian import plans
from brain_nexus.core.taxonomy import audit_event
from brain_nexus.media.video_tasks import MOCK_AVATAR, MOCK_VOICE

log = logging.getLogger(__name__)
ID = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
KIND = {"heygen": "avatar", "elevenlabs": "voice"}   # what is read from whom
STALE = timedelta(minutes=30)                        # a reading nobody finished
OLD = timedelta(days=7)                              # a list is called old after this
GO_ON = timedelta(hours=24)                          # how long a stopped reading can go on from its page
PARTS = {"avatar": ("image", "video"), "voice": ("audio",), "library_voice": ("audio",)}
MAX_CACHE = 600 * 1024 * 1024
COLS = ("provider_id", "kind", "person_id", "name", "group_id", "person_type", "gender", "orientation", "status", "engines",
        "tags", "styles", "clothing", "backgrounds", "languages", "accents", "facts", "restricted", "preview_image_url",
        "preview_video_url", "preview_audio_url")
# plain words a provider uses in names and tags -> the filter they belong to
WORDS: dict[str, dict[str, tuple[str, ...]]] = {
    "styles": {"professional": ("professional", "executive", "corporate"), "business": ("business", "meeting", "conference"),
               "business casual": ("business casual", "smart casual"), "casual": ("casual",), "formal": ("formal",),
               "news": ("news", "anchor", "newsroom"), "teaching": ("teacher", "teaching", "lecture", "professor"),
               "medical": ("doctor", "nurse", "medical"), "fitness": ("fitness", "workout", "yoga"),
               "lifestyle": ("lifestyle", "vlog", "ugc"), "standing": ("standing",), "sitting": ("sitting", "seated"),
               "walking": ("walking",), "front view": ("front",), "side view": ("side",),
               "close-up": ("closeup", "close up", "headshot")},
    "clothing": {"suit": ("suit", "tuxedo"), "blazer": ("blazer",), "shirt": ("shirt",), "t-shirt": ("t shirt", "tshirt", "tee"),
                 "blouse": ("blouse",), "dress": ("dress",), "sweater": ("sweater", "jumper", "pullover"),
                 "cardigan": ("cardigan",), "hoodie": ("hoodie",), "jacket": ("jacket",), "coat": ("coat",),
                 "vest": ("vest", "waistcoat"), "polo": ("polo",), "turtleneck": ("turtleneck",), "tie": ("tie",),
                 "lab coat": ("lab coat",), "uniform": ("uniform", "scrubs"), "jeans": ("jeans", "denim")},
    "backgrounds": {"office": ("office", "workspace", "boardroom"), "indoor": ("indoor", "indoors"),
                    "outdoor": ("outdoor", "outdoors", "outside"), "studio": ("studio",), "home": ("home", "living room"),
                    "sofa": ("sofa", "couch"), "desk": ("desk",), "kitchen": ("kitchen",), "classroom": ("classroom",),
                    "library": ("library", "bookshelf"), "cafe": ("cafe", "coffee shop"), "gym": ("gym",),
                    "street": ("street", "city"), "nature": ("garden", "park", "forest", "beach"), "car": ("car",),
                    "plain": ("white background", "plain background", "green screen")},
}


def words_of(name: str, tags: Iterable[str]) -> dict[str, list[str]]:
    said = "|".join(f" {re.sub(r'[^a-z0-9]+', ' ', x.lower()).strip()} " for x in (name, *tags))
    return {k: sorted(v for v, forms in group.items() if any(f" {w} " in said for w in forms))
            for k, group in WORDS.items()}


def _short(v: Any, n: int = 64) -> str | None:
    if not isinstance(v, (str, int)) or isinstance(v, bool):
        return None
    s = " ".join(str(v).split())
    return s if 0 < len(s) <= n and s.isprintable() else None


def _texts(v: Any, n: int = 60, most: int = 40) -> list[str]:
    return list(dict.fromkeys(x for t in (v if isinstance(v, (list, tuple)) else ()) if (x := _short(t, n))))[:most]


def _whole(v: Any) -> int | None:
    return v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else None


def _number(v: Any) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v < 1000 else None


def _url(provider: str, v: Any) -> str | None:
    return v if cc.preview_allowed(provider, v) else None


def avatar_row(r: Mapping[str, Any], *, restricted: bool | None = None) -> dict[str, Any] | None:
    """One HeyGen look, from the list (``id``) or from our file (``avatar_id``). ``None``: it has no usable id."""
    pid = r.get("id") or r.get("avatar_id")
    if not isinstance(pid, str) or not ID.match(pid):
        return None
    name, tags = _short(r.get("name"), 200) or "", _texts(r.get("tags"))
    facts = {k: v for k, v in (("default_voice_id", _short(r.get("default_voice_id"), 128)),) if v}
    # "status" (training) is documented for private looks only, but the public list carries it too: where the list says whose
    # looks they are, the caller passes it
    return {"provider_id": "heygen", "kind": "avatar", "person_id": pid, "name": name, "group_id": _short(r.get("group_id"), 128),
            "person_type": _short(r.get("avatar_type")), "gender": (_short(r.get("gender")) or "").lower() or None,
            "orientation": _short(r.get("preferred_orientation")), "status": _short(r.get("status")),
            "engines": _texts(r.get("supported_api_engines"), 64, 10), "tags": tags, **words_of(name, tags), "languages": [],
            "accents": [], "facts": facts, "restricted": bool(r.get("status")) if restricted is None else restricted,
            "preview_image_url": _url("heygen", r.get("preview_image_url")),
            "preview_video_url": _url("heygen", r.get("preview_video_url")), "preview_audio_url": None}


def voice_row(r: Mapping[str, Any]) -> dict[str, Any] | None:
    """One ElevenLabs voice as ``GET /v2/voices`` or ``/v1/voices/{id}`` sends it."""
    pid = r.get("voice_id")
    if not isinstance(pid, str) or not ID.match(pid):
        return None
    raw = r.get("labels") if isinstance(r.get("labels"), dict) else {}
    labels = {str(k)[:40]: s for k, v in list(raw.items())[:20] if (s := _short(v, 100))}
    sharing = r.get("sharing") if isinstance(r.get("sharing"), dict) else {}
    langs = [{k: s for k in ("language", "accent", "locale", "model_id") if (s := _short(x.get(k)))}
             for x in r.get("verified_languages") or () if isinstance(x, dict)][:100]
    category = _short(r.get("category"))
    named = [x.get("language") for x in langs] + [labels.get("language")]
    facts = {"labels": labels, "description": _short(r.get("description"), 500), "verified_languages": langs,
             "tiers": _texts(r.get("available_for_tiers")), "models": _texts(r.get("high_quality_base_model_ids")),
             "shared": bool(sharing), "notice_days": _whole(sharing.get("notice_period")),
             "ends_at_unix": _whole(sharing.get("disable_at_unix")), "rate": _number(sharing.get("rate")),
             "free_plan_allowed": sharing.get("free_users_allowed") if isinstance(sharing.get("free_users_allowed"), bool)
             else None, "legacy": r.get("is_legacy") is True}
    return {"provider_id": "elevenlabs", "kind": "voice", "person_id": pid, "name": _short(r.get("name"), 200) or "",
            "group_id": None, "person_type": category, "gender": labels.get("gender", "").lower() or None, "orientation": None,
            "status": None, "engines": [], "tags": sorted({v for k, v in labels.items() if k not in ("language", "gender")}),
            "styles": [x for k in ("use_case", "descriptive", "description", "age") if (x := labels.get(k))], "clothing": [],
            "backgrounds": [], "languages": sorted({x[:2].lower() for x in named if x and re.match(r"^[A-Za-z]{2}(\b|-|_)", x)}),
            "accents": sorted({x for x in [labels.get("accent"), *(y.get("accent") for y in langs)] if x}),
            "facts": {k: v for k, v in facts.items() if v not in (None, [], {})},
            # a clone or a private professional voice is somebody's own: only the Super Admin sees it until rights are recorded
            "restricted": category in ("cloned", "generated") or category == "professional" and not sharing,
            "preview_image_url": None, "preview_video_url": None, "preview_audio_url": _url("elevenlabs", r.get("preview_url"))}


def library_row(r: Mapping[str, Any]) -> dict[str, Any] | None:
    """One entry of ``GET /v1/shared-voices``."""
    vid, owner = r.get("voice_id"), r.get("public_owner_id")
    if not all(isinstance(x, str) and ID.match(x) for x in (vid, owner)):
        return None
    facts = {"use_case": _short(r.get("use_case")), "descriptive": _short(r.get("descriptive")), "age": _short(r.get("age")),
             "description": _short(r.get("description"), 500), "locale": _short(r.get("locale")), "rate": _number(r.get("rate")),
             "fiat_rate": _number(r.get("fiat_rate")), "notice_days": _whole(r.get("notice_period")),
             "free_plan_allowed": r["free_users_allowed"] if isinstance(r.get("free_users_allowed"), bool) else None,
             "in_account": r.get("is_added_by_user") is True or None, "cannot_add": _short(r.get("add_blocked_reason"), 300)}
    return {"voice_id": vid, "public_owner_id": owner, "name": _short(r.get("name"), 200) or "",
            "gender": (_short(r.get("gender")) or "").lower() or None, "language": _short(r.get("language")),
            "accent": _short(r.get("accent")), "category": _short(r.get("category")),
            "facts": {k: v for k, v in facts.items() if v is not None},
            "preview_audio_url": _url("elevenlabs", r.get("preview_url"))}


def _library_view(r: Mapping[str, Any]) -> dict[str, Any]:
    f = dict(r["facts"] or {})
    mine = bool(r["mine"] or f.get("in_account"))
    note = {"code": "IN_ACCOUNT_LIST", "message": "This voice is in the account: choose it in the voice list."} if mine else \
        {"code": "NOT_IN_ACCOUNT", "message": "This voice must be added to the ElevenLabs account first. That changes the account "
                                              "and is a separate step for a person."}
    notes = [note] + ([{"code": "CANNOT_BE_ADDED", "message": f["cannot_add"]}] if f.get("cannot_add") else [])
    if (f.get("rate") or 1) > 1:
        notes.append({"code": "OWN_RATE", "message": f"Its owner set an own rate: it uses {f['rate']:g} times the credits."})
    return {"voice_id": r["voice_id"], "name": r["name"], "gender": r["gender"], "language": r["language"], "accent": r["accent"],
            "category": r["category"], **{k: f.get(k) for k in ("use_case", "descriptive", "age", "description", "locale",
                                                                "rate", "notice_days", "free_plan_allowed")},
            "in_account": mine, "selectable": False, "can_be_added": not mine and not f.get("cannot_add"), "blocked_by": notes,
            "has_preview": bool(r["preview_audio_url"]), "read_at": r["read_at"]}


ADD_WORDS = "ADD THIS VOICE TO THE ACCOUNT"
MOCK = ({"provider_id": "mock", "kind": "avatar", "person_id": MOCK_AVATAR, "name": "Simulated presenter (placeholder)",
         "tags": ["simulated"], "facts": {"synthetic": True}},
        {"provider_id": "mock", "kind": "voice", "person_id": MOCK_VOICE, "name": "Simulated voice (test tone)",
         "tags": ["simulated"], "languages": ["en", "hi"], "facts": {"synthetic": True}})


# ---- writing -----------------------------------------------------------------------------------------------------------
def upsert(conn: Connection, rows: Iterable[Mapping[str, Any]], *, source: str, seen_at: datetime) -> tuple[int, int]:
    """(added, updated). A row read later than ``seen_at`` keeps its values. Needs the platform claim."""
    new = old = 0
    blank: dict[str, Any] = {**{k: None for k in COLS}, **{k: [] for k in ("engines", "tags", "styles", "clothing",
                                                                         "backgrounds", "languages", "accents")},
                             "facts": {}, "restricted": False, "name": ""}
    todo = [{**blank, **r} for r in rows]
    types = {**{k: "text" for k in COLS}, "facts": "jsonb", "restricted": "boolean", **{
        k: "text[]" for k in ("engines", "tags", "styles", "clothing", "backgrounds", "languages", "accents")}}
    sql = text(
        f"INSERT INTO provider_people ({', '.join(COLS)}, tenant_id, source, last_seen_at, previews_read_at)"
        f" SELECT {', '.join('x.' + k for k in COLS)}, :op, :src, :at, :at FROM jsonb_to_recordset(CAST(:rows AS jsonb))"
        f" AS x({', '.join(f'{k} {t}' for k, t in types.items())})"
        " ON CONFLICT (provider_id, kind, person_id) DO UPDATE SET "
        + ", ".join(f"{k} = excluded.{k}" for k in COLS[3:]) +
        ", source = excluded.source, last_seen_at = excluded.last_seen_at, previews_read_at = excluded.previews_read_at,"
        " available = true, gone_at = NULL WHERE provider_people.last_seen_at <= excluded.last_seen_at"
        " RETURNING (xmax = 0) AS added")
    for i in range(0, len(todo), 500):
        got = conn.execute(sql, {"op": operator_tenant(), "src": source, "at": seen_at,
                                 "rows": json.dumps(todo[i:i + 500])}).scalars().all()
        new += sum(1 for x in got if x)
        old += sum(1 for x in got if not x)
    return new, old


def mark_gone(conn: Connection, provider: str, kind: str, before: datetime) -> int:
    """After a complete reading: what the provider no longer lists cannot be chosen any more; the row stays."""
    return conn.execute(text(
        "UPDATE provider_people SET available = false, gone_at = clock_timestamp() WHERE provider_id=:p AND kind=:k AND"
        " available AND last_seen_at < :at"), {"p": provider, "k": kind, "at": before}).rowcount


def believable(seen: int, known: int) -> str | None:
    """Why a list that was read to its end is still no proof that the others are gone (``None``: it is)."""
    return "EMPTY_LIST" if not seen else "LIST_MUCH_SHORTER" if known >= 20 and 2 * seen < known else None


def store_models(conn: Connection, models: Iterable[Any], at: datetime) -> int:
    """The account's own model list (``GET /v1/models``). One it no longer names stays, but cannot be chosen."""
    rows = [{"model_id": m.model_id, "name": m.name, "description": m.description, "speaks": m.can_do_text_to_speech,
             "languages": list(m.languages)[:200], "max_characters": m.maximum_text_length_per_request,
             "credits_per_character": m.character_cost_multiplier, "needs_access": m.needs_access} for m in models]
    newest = conn.execute(text("SELECT max(read_at) FROM provider_speech_models")).scalar()
    if not rows or newest is not None and newest > at:
        return 0  # an empty answer is no statement about the known models, an older one neither
    cols = list(rows[0])
    conn.execute(text(
        f"INSERT INTO provider_speech_models (tenant_id, provider_id, {', '.join(cols)}, read_at) SELECT :op, 'elevenlabs',"
        f" {', '.join('x.' + c for c in cols)}, :at FROM jsonb_to_recordset(CAST(:rows AS jsonb)) AS x(model_id text, name text,"
        " description text, speaks boolean, languages text[], max_characters integer, credits_per_character numeric,"
        " needs_access boolean) ON CONFLICT (provider_id, model_id) DO UPDATE SET "
        + ", ".join(f"{c} = excluded.{c}" for c in cols[1:]) + ", read_at = excluded.read_at, available = true"),
        {"op": operator_tenant(), "at": at, "rows": json.dumps(rows)})
    conn.execute(text("UPDATE provider_speech_models SET available=false WHERE available AND read_at < :at"), {"at": at})
    return len(rows)


def list_states(db: Any, kind: str | None = None) -> list[dict[str, Any]]:
    """How old each list is. For everybody: a client sees the age, not who read it."""
    with db.scoped(operator_tenant()) as conn:
        claim(conn, operator_tenant(), platform=True)
        rows = [dict(r) for r in conn.execute(text(
            """SELECT p.provider_id, p.kind, count(*) AS total, count(*) FILTER (WHERE p.available) AS available,
                 max(p.last_seen_at) AS read_at,
                 (SELECT max(coalesce(s.chain_started_at, s.started_at)) FROM provider_people_syncs s WHERE s.provider_id=p.provider_id
                   AND s.kind=p.kind AND s.complete AND s.status='DONE') AS complete_read_at
               FROM provider_people p WHERE p.provider_id <> 'mock' AND (CAST(:k AS text) IS NULL OR p.kind=:k)
               GROUP BY 1, 2 ORDER BY 1, 2"""), {"k": kind}).mappings()]
        last = {(r["provider_id"], r["kind"]): dict(r) for r in conn.execute(text(
            "SELECT DISTINCT ON (provider_id, kind) provider_id, kind, status, error_code, started_at, next_page IS NOT NULL AND"
            " finished_at > clock_timestamp() - :g AS can_go_on FROM provider_people_syncs WHERE source='provider' ORDER BY"
            " provider_id, kind, started_at DESC"), {"g": GO_ON}).mappings()}
    now = datetime.now(timezone.utc)
    for r in rows:
        at = r["complete_read_at"] or r["read_at"]
        t = last.get((r["provider_id"], r["kind"]))
        r["age_days"] = max(0, (now - at).days)
        r["stale"] = now - at > OLD
        r["last_try"] = {k: t[k] for k in ("status", "error_code", "started_at", "can_go_on")} if t else None
    return rows


def _when(v: Any) -> datetime:
    try:
        d = v if isinstance(v, datetime) else datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except ValueError:
        return datetime(2000, 1, 1, tzinfo=timezone.utc)
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


# ---- the service -------------------------------------------------------------------------------------------------------
class Preview(NamedTuple):
    data: bytes
    mime: str
    stored_at: datetime | None = None  # from our own store, read then; None: read from the provider just now


@dataclass
class Reader:
    """Import, switch, reading and previews. ``environ`` and ``transport`` are replaced in tests."""

    db: Any
    settings: Any
    environ: Mapping[str, str] | None = None
    transport: Any = None
    root: Path | None = None

    def _env(self) -> Mapping[str, str]:
        return os.environ if self.environ is None else self.environ

    # -- the switch --
    def not_possible(self) -> str | None:
        """Why this installation may not read a provider at all, whatever the switch says."""
        from brain_nexus.connectors.development_mode import environment_problem

        if environment_problem(self._env(), self.settings):
            return "Only a local development installation reads the providers' lists. Staging and production keep it off."
        return None

    def keys(self) -> dict[str, str]:
        """The two reading keys, for this one use: the process's own, else the root .env. They are not put anywhere else."""
        env = self._env()
        file = parse_env_file((self.root or REPO_ROOT) / ROOT_ENV_FILE) if self.environ is None or self.root else {}
        return {n: v for n in cc.KEY_NAME.values() if (v := env.get(n) or file.get(n))}

    def switch(self) -> dict[str, Any]:
        with self.db.scoped(operator_tenant()) as conn:
            claim(conn, operator_tenant(), platform=True)
            r = conn.execute(text("SELECT enabled, reason, changed_by, changed_at FROM provider_catalogue_switch"
                                  " ORDER BY seq DESC LIMIT 1")).mappings().first()
        why = self.not_possible()
        return {"on": bool(r and r["enabled"]) and why is None, "changed_by": r["changed_by"] if r else None,
                "changed_at": r["changed_at"] if r else None, "reason": r["reason"] if r else None,
                "not_possible_here": why}

    def set_switch(self, p: Principal, on: bool, reason: str) -> dict[str, Any]:
        require_platform_admin(p)
        if on and (why := self.not_possible()):
            raise ClientError(409, "NOT_AVAILABLE_HERE", why)
        with self.db.scoped(operator_tenant()) as conn:
            claim(conn, operator_tenant(), platform=True)
            conn.execute(text("INSERT INTO provider_catalogue_switch (tenant_id, enabled, reason, changed_by) VALUES"
                              " (:t, :e, :r, :w)"), {"t": operator_tenant(), "e": on, "r": reason, "w": p.actor_id})
            audit_event(conn, self.settings, tenant=operator_tenant(), actor=p.actor_id, ref="provider-catalogue",
                        event_type="studio.reading_switched_" + ("on" if on else "off"), detail={"reason": reason})
        return self.switch()

    def _open(self, provider: str) -> cc.CatalogueClient:
        s = self.switch()
        if not s["on"]:
            raise ClientError(409, "READING_IS_OFF", s["not_possible_here"] or "Reading from the providers is switched off. "
                              "A Super Admin can switch it on in the Avatar & Voice Studio.")
        c = cc.CatalogueClient(provider, self.keys(), transport=self.transport)
        if not c.configured:
            raise ClientError(409, "KEY_NOT_CONFIGURED", f"{cc.KEY_NAME[provider]} is not set on this installation")
        return c

    # -- the lists a person already read --
    def import_files(self, p: Principal) -> dict[str, Any]:
        """No request: the avatar list and account reading of ``activate-benchmark --read-accounts``, which calls this too."""
        require_platform_admin(p)
        return self.take_in(p.actor_id)

    def take_in(self, actor_id: str) -> dict[str, Any]:
        """The two files into the library. On a server the generation worker calls it after its own reading."""
        from brain_nexus.media import presenter_catalog as pc
        from brain_nexus.media import provider_accounts as pa

        try:
            cache = pc.load_cache(pc.catalog_path(self._env())) or {}
        except pc.CatalogError as e:
            raise ClientError(422, "FILE_NOT_READABLE", f"the stored avatar list cannot be used: {e}") from None
        facts, out = pa.load(pa.path_of(self._env())), []
        with self.db.scoped(operator_tenant()) as conn:
            claim(conn, operator_tenant(), platform=True)
            upsert(conn, MOCK, source="built_in", seen_at=datetime.now(timezone.utc))
            if sec := cache.get("avatars"):
                at = _when(sec["fetched_at"])
                own = sec.get("scope") not in ("public", None)
                rows = [x for r in sec["items"] if (x := avatar_row(r, restricted=own))]
                n = upsert(conn, rows, source="file", seen_at=at)
                known = conn.execute(text("SELECT count(*) FROM provider_people WHERE provider_id='heygen' AND kind='avatar' AND"
                                          " available")).scalar_one()
                whole = sec.get("complete") and not own and believable(len(rows), known) is None
                gone = mark_gone(conn, "heygen", "avatar", at) if whole else 0
                out.append(("heygen", "avatar", len(rows), *n, gone, sec.get("complete"), at))
            if sec := cache.get("voices"):
                at = _when(sec["fetched_at"])
                rows = [{"provider_id": "heygen", "kind": "voice", "person_id": r["voice_id"], "name": r["name"],
                         "person_type": r["mode"], "gender": (r["gender"] or "").lower() or None, "status": r["status"],
                         "languages": [LANGUAGE[k]] if (k := (r["language"] or "").lower()) in LANGUAGE else [],
                         "facts": {k: r[k] for k in ("language", "locale") if r[k]},
                         "restricted": sec.get("scope") not in ("public", None)} for r in sec["items"]]
                out.append(("heygen", "voice", len(rows), *upsert(conn, rows, source="file", seen_at=at), 0,
                            sec.get("complete"), at))
            if facts and facts.elevenlabs and facts.elevenlabs.voices:
                asked: dict[str, list[str]] = {}
                for lang, v in facts.elevenlabs.voices.items():
                    asked.setdefault(v.voice_id, []).extend([lang] if len(lang) == 2 else [])
                rows = [{"provider_id": "elevenlabs", "kind": "voice", "person_id": v.voice_id, "name": v.name,
                         "person_type": v.category, "languages": sorted(asked[v.voice_id]),
                         "facts": {k: x for k, x in {"shared": v.shared, "notice_days": v.notice_days,
                                                     "ends_at_unix": v.ends_at_unix, "tiers": list(v.tiers), "rate": v.rate,
                                                     "languages_from": "our settings, not the provider"}.items() if x is not None},
                         "restricted": v.category in ("cloned", "generated"),
                         "preview_audio_url": _url("elevenlabs", v.preview_url)}
                        for v in {x.voice_id: x for x in facts.elevenlabs.voices.values()}.values()]
                out.append(("elevenlabs", "voice", len(rows), *upsert(conn, rows, source="file", seen_at=facts.read_at), 0,
                            False, facts.read_at))
            store_models(conn, facts.models if facts else (), facts.read_at if facts else datetime.now(timezone.utc))
            for prov, kind, n, added, updated, gone, complete, at in out:
                conn.execute(text(
                    "INSERT INTO provider_people_syncs (sync_id, tenant_id, provider_id, kind, source, status, rows_read, added,"
                    " updated, gone, complete, started_by, started_at, finished_at) VALUES (CAST(:i AS uuid), :t, :p, :k, 'file',"
                    " 'DONE', :n, :a, :u, :g, :c, :w, :at, clock_timestamp())"),
                    {"i": str(uuid.uuid4()), "t": operator_tenant(), "p": prov, "k": kind, "n": n, "a": added, "u": updated,
                     "g": gone, "c": complete, "w": actor_id, "at": at})
            audit_event(conn, self.settings, tenant=operator_tenant(), actor=actor_id, ref="provider-catalogue",
                        event_type="studio.lists_imported", detail={f"{x[0]}_{x[1]}": x[2] for x in out})
        return self.status()

    # -- reading the provider --
    def sync(self, p: Principal, provider: str, *, wait: bool = False, from_start: bool = False) -> dict[str, Any]:
        """Start one reading of a provider's whole list; it goes on in the background and reports in ``status``. A reading that
        stopped within the last day goes on where it was, unless ``from_start``."""
        require_platform_admin(p)
        client = self._open(provider)
        sid = str(uuid.uuid4())
        with self.db.scoped(operator_tenant()) as conn:
            claim(conn, operator_tenant(), platform=True)
            conn.execute(text("UPDATE provider_people_syncs SET status='FAILED', error_code='NOT_FINISHED',"
                              " finished_at=clock_timestamp() WHERE status='RUNNING' AND beat_at < clock_timestamp() - :s"),
                         {"s": STALE})
            if conn.execute(text("SELECT 1 FROM provider_people_syncs WHERE status='RUNNING' AND provider_id=:p"),
                            {"p": provider}).first():
                raise ClientError(409, "ALREADY_READING", "this list is being read right now")
            old = conn.execute(text(
                "SELECT next_page, chain_started_at, finished_at > clock_timestamp() - :g AS fresh FROM provider_people_syncs"
                " WHERE provider_id=:p AND source='provider' ORDER BY started_at DESC LIMIT 1"),
                {"p": provider, "g": GO_ON}).mappings().first()
            token = old["next_page"] if old and old["fresh"] and not from_start else None
            start = old["chain_started_at"] if token else datetime.now(timezone.utc)  # type: ignore[index]
            conn.execute(text(
                "INSERT INTO provider_people_syncs (sync_id, tenant_id, provider_id, kind, source, status, started_by, next_page,"
                " chain_started_at) VALUES (CAST(:i AS uuid), :t, :p, :k, 'provider', 'RUNNING', :w, :n, :c)"),
                {"i": sid, "t": operator_tenant(), "p": provider, "k": KIND[provider], "w": p.actor_id, "n": token, "c": start})
            audit_event(conn, self.settings, tenant=operator_tenant(), actor=p.actor_id, ref=sid,
                        event_type="studio.reading_started", detail={"provider": provider, "goes_on": token is not None})
        args = (client, provider, sid, p.actor_id, start, token)
        if wait:
            self._read(*args)
        else:
            threading.Thread(target=self._read, args=args, daemon=True, name=f"studio-read-{provider}").start()
        return self.status()

    def _read(self, client: cc.CatalogueClient, provider: str, sid: str, actor: str, start: datetime, token: str | None
              ) -> None:
        n, new, old, pages, code, complete, gone, kind = 0, 0, 0, 0, None, False, 0, KIND[provider]
        again = token is not None  # a page of an earlier reading: the provider may not know it any more
        with self.db.scoped(operator_tenant()) as conn:
            claim(conn, operator_tenant(), platform=True)
            known = conn.execute(text("SELECT count(*) FROM provider_people WHERE provider_id=:p AND kind=:k AND available"),
                                 {"p": provider, "k": kind}).scalar_one()
        try:
            while True:
                try:
                    # HeyGen's list also holds the account's own looks. A look known as public stays public; a new one with a
                    # status stays with the Super Admin until a list of public looks names it
                    for rows, last, token in client.pages(stop=lambda: not self.switch()["on"], token=token):
                        got = [x for r in rows if (x := avatar_row(r) if provider == "heygen" else voice_row(r))]
                        with self.db.scoped(operator_tenant()) as conn:
                            claim(conn, operator_tenant(), platform=True)
                            if provider == "heygen":
                                public = set(conn.execute(text(
                                    "SELECT person_id FROM provider_people WHERE provider_id='heygen' AND kind='avatar' AND NOT"
                                    " restricted AND person_id = ANY(:i)"), {"i": [x["person_id"] for x in got]}).scalars())
                                got = [{**x, "restricted": x["restricted"] and x["person_id"] not in public} for x in got]
                            a, u = upsert(conn, got, source="provider", seen_at=datetime.now(timezone.utc))
                            n, new, old, pages, complete, again = n + len(got), new + a, old + u, pages + 1, last, False
                            conn.execute(text("UPDATE provider_people_syncs SET rows_read=:n, added=:a, updated=:u, pages=:g,"
                                              " next_page=:t, chain_started_at=:c, beat_at=clock_timestamp() WHERE"
                                              " sync_id=CAST(:i AS uuid)"),
                                         {"n": n, "a": new, "u": old, "g": pages, "t": token, "c": start, "i": sid})
                    break
                except cc.CatalogueError as e:
                    if not again or e.code != "PROVIDER_ERROR" or (e.http_status or 500) >= 500:
                        raise
                    again, token, start = False, None, datetime.now(timezone.utc)  # refused: from the first page
            if not complete:
                code = "SWITCHED_OFF" if not self.switch()["on"] else "LIST_GOES_ON"
        except cc.CatalogueError as e:
            code = e.code
        except Exception as e:  # noqa: BLE001 - the reading ends with its reason in the record
            log.warning("studio reading failed: %s", type(e).__name__)
            code = "INTERNAL_ERROR"
        extra = self._account_lists(client, actor) if provider == "elevenlabs" and code not in ("SWITCHED_OFF",) else None
        with self.db.scoped(operator_tenant()) as conn:
            claim(conn, operator_tenant(), platform=True)
            if complete:
                seen = conn.execute(text("SELECT count(*) FROM provider_people WHERE provider_id=:p AND kind=:k AND last_seen_at"
                                         " >= :c"), {"p": provider, "k": kind, "c": start}).scalar_one()
                # an answer that suddenly lacks (nearly) everybody is no proof that they are gone
                code = believable(seen, known)
                complete = code is None
                if complete:
                    gone = mark_gone(conn, provider, kind, start)
            code = code or extra
            conn.execute(text("UPDATE provider_people_syncs SET status=:s, error_code=:e, complete=:c, gone=:g,"
                              " finished_at=clock_timestamp() WHERE sync_id=CAST(:i AS uuid)"),
                         {"s": "DONE" if complete else "PARTIAL" if n else "FAILED", "e": code, "c": complete, "g": gone,
                          "i": sid})
            audit_event(conn, self.settings, tenant=operator_tenant(), actor=actor, ref=sid, ok=code is None,
                        event_type="studio.reading_finished", detail={"provider": provider, "rows": n, "gone": gone,
                                                                      "code": code})

    def _account_lists(self, client: cc.CatalogueClient, actor: str) -> str | None:
        """The speech models and the credits, after the voices. The code of what could not be read; the old values stay."""
        code = None
        try:
            models = client.models()
            with self.db.scoped(operator_tenant()) as conn:
                claim(conn, operator_tenant(), platform=True)
                if not store_models(conn, models, datetime.now(timezone.utc)):
                    code = "MODELS_NOT_READ"
        except cc.CatalogueError:
            code = "MODELS_NOT_READ"
        try:
            known = self._store_credits(client, actor)
        except cc.CatalogueError:
            known = False
        return code if known else "CREDITS_NOT_READ"

    def _store_credits(self, client: cc.CatalogueClient, actor: str) -> bool:
        """Ask for the credits of the account and keep the answer. False: the answer does not name them."""
        at, plan = datetime.now(timezone.utc), client.plan()  # the moment before the question: later use is counted by us
        with self.db.scoped(operator_tenant()) as conn:
            claim(conn, operator_tenant(), platform=True)
            plans.seen(conn, "elevenlabs", plan.plan, actor)  # Mission 45 (V4C08): another plan makes its orders wait
        if plan.used is None or plan.allowed is None:
            return False
        with self.db.scoped(operator_tenant()) as conn:
            claim(conn, operator_tenant(), platform=True)
            conn.execute(text(
                "INSERT INTO provider_credit_readings (tenant_id, provider_id, plan, status, used, allowed, resets_at, read_by,"
                " read_at) VALUES (:t, 'elevenlabs', :p, :s, :u, :a, to_timestamp(:r), :w, :at)"),
                {"t": operator_tenant(), "p": plan.plan, "s": plan.status, "u": plan.used, "a": plan.allowed,
                 "r": plan.resets_at_unix, "w": actor[:200], "at": at})
        return True

    def read_credits(self, p: Principal) -> dict[str, Any]:
        """One free question about the credits of the ElevenLabs account, asked by a named platform administrator and never by
        a program. Without an answer the earlier reading stays as it was, with its own time."""
        require_platform_admin(p)
        client = self._open("elevenlabs")

        def said(ok: bool, code: str | None) -> None:
            with self.db.scoped(operator_tenant()) as conn:
                claim(conn, operator_tenant(), platform=True)
                audit_event(conn, self.settings, tenant=operator_tenant(), actor=p.actor_id, ref="elevenlabs-credits", ok=ok,
                            event_type="studio.credits_read", detail={"provider": "elevenlabs", "code": code})

        try:
            if not self._store_credits(client, p.actor_id):
                raise cc.CatalogueError("ANSWER_NOT_READABLE", "the provider's answer does not name the credits")
        except cc.CatalogueError as e:
            said(False, e.code)
            raise ClientError(502, "BALANCE_NOT_READ", f"The balance was not read: {e.message}. What was read before stays.",
                              {"reason": e.code}) from None
        said(True, None)
        return self.status()

    # -- the public Voice Library --
    def library_voices(self, p: Principal, *, page: int = 0, limit: int = 30, **wish: Any) -> dict[str, Any]:
        """One page of ElevenLabs' public Voice Library. Without the switch or an answer: what was seen before, said so."""
        require_platform_admin(p)
        problem, n, more = None, None, False
        try:
            rows, more, n = self._open("elevenlabs").shared_voices(page=page, page_size=limit, **wish)
            at = datetime.now(timezone.utc)
            seen = [x for r in rows if (x := library_row(r))]
            with self.db.scoped(operator_tenant()) as conn:
                claim(conn, operator_tenant(), platform=True)
                for x in seen:
                    conn.execute(text(
                        "INSERT INTO provider_library_voices (tenant_id, provider_id, voice_id, public_owner_id, name, gender,"
                        " language, accent, category, facts, preview_audio_url, read_at) VALUES (:t, 'elevenlabs', :voice_id,"
                        " :public_owner_id, :name, :gender, :language, :accent, :category, CAST(:facts AS jsonb),"
                        " :preview_audio_url, :at) ON CONFLICT (provider_id, voice_id) DO UPDATE SET public_owner_id="
                        "excluded.public_owner_id, name=excluded.name, gender=excluded.gender, language=excluded.language,"
                        " accent=excluded.accent, category=excluded.category, facts=excluded.facts,"
                        " preview_audio_url=excluded.preview_audio_url, read_at=excluded.read_at"),
                        {**x, "facts": json.dumps(x["facts"]), "t": operator_tenant(), "at": at})
                audit_event(conn, self.settings, tenant=operator_tenant(), actor=p.actor_id, ref="voice-library",
                            event_type="studio.voice_library_read", detail={"page": page, "rows": len(seen)})
            ids = [x["voice_id"] for x in seen]
            sql, args = "voice_id = ANY(:ids)", {"ids": ids}
        except (cc.CatalogueError, ClientError) as e:
            if isinstance(e, ClientError) and e.code not in ("READING_IS_OFF", "KEY_NOT_CONFIGURED"):
                raise
            problem, ids = {"code": e.code, "message": e.message}, None
            args = {k: wish.get(k) for k in ("gender", "language", "accent", "category")}
            args["q"] = f"%{wish['search'].lower()}%" if wish.get("search") else None
            sql = "(CAST(:q AS text) IS NULL OR lower(name) LIKE :q)" + "".join(
                f" AND (CAST(:{k} AS text) IS NULL OR {k}=:{k})" for k in ("gender", "language", "accent", "category"))
        with self.db.scoped(operator_tenant()) as conn:
            claim(conn, operator_tenant(), platform=True)
            found = conn.execute(text(
                "SELECT v.*, EXISTS (SELECT 1 FROM provider_people p WHERE p.provider_id='elevenlabs' AND p.kind='voice' AND"
                f" p.person_id=v.voice_id AND p.available) AS mine, count(*) OVER () AS total FROM provider_library_voices v WHERE"
                f" {sql} ORDER BY lower(name), voice_id LIMIT :n OFFSET :o"),
                {**args, "n": limit, "o": 0 if ids is not None else page * limit}).mappings().all()
        if ids is not None:
            found = sorted(found, key=lambda r: ids.index(r["voice_id"]))
        else:
            n = found[0]["total"] if found else 0
            more = (page + 1) * limit < n
        return {"items": [_library_view(r) for r in found], "page": page, "limit": limit, "total": n, "more": more,
                "source": "provider" if ids is not None else "stored", "problem": problem}

    def library_voice(self, voice_id: str) -> dict[str, Any]:
        with self.db.scoped(operator_tenant()) as conn:
            claim(conn, operator_tenant(), platform=True)
            r = conn.execute(text("SELECT * FROM provider_library_voices WHERE provider_id='elevenlabs' AND voice_id=:v"),
                             {"v": voice_id}).mappings().first()
        if r is None:
            raise ClientError(404, "NOT_FOUND", "search the Voice Library for this voice first")
        return dict(r)

    def library_preview(self, p: Principal, voice_id: str) -> Preview:
        require_platform_admin(p)
        r = self.library_voice(voice_id)
        return self.preview({"provider_id": "elevenlabs", "kind": "library_voice", "person_id": voice_id, "restricted": False,
                             "preview_audio_url": r["preview_audio_url"]}, "audio", actor=p.actor_id)

    def add_library_voice(self, p: Principal, voice_id: str, *, name: str, confirm: str) -> dict[str, Any]:
        """Add one public voice to the provider account: a change of the account, so a person confirms it in words."""
        from brain_nexus.connectors import library_voice_add as lva

        require_platform_admin(p)
        if not p.human:
            raise ClientError(403, "HUMAN_REQUIRED", "only a person can add a voice to the provider account")
        if confirm != ADD_WORDS:
            raise ClientError(422, "CONFIRMATION_REQUIRED", f"type exactly: {ADD_WORDS}")
        client, r = self._open("elevenlabs"), self.library_voice(voice_id)

        def said(event: str, ok: bool, detail: dict[str, Any]) -> None:
            with self.db.scoped(operator_tenant()) as conn:
                claim(conn, operator_tenant(), platform=True)
                audit_event(conn, self.settings, tenant=operator_tenant(), actor=p.actor_id, ref=voice_id[:100], ok=ok,
                            event_type=event, detail=detail)

        said("studio.voice_add_started", True, {"provider": "elevenlabs"})
        try:
            new = lva.add(self.keys(), owner_id=r["public_owner_id"], voice_id=voice_id, new_name=name, transport=self.transport)
        except cc.CatalogueError as e:
            said("studio.voice_add_failed", False, {"code": e.code})
            raise ClientError(502, e.code, e.message) from None
        said("studio.voice_added", True, {"voice_id": new})
        try:
            got = voice_row(client.one(new))
        except cc.CatalogueError:
            got = None
        if got:
            with self.db.scoped(operator_tenant()) as conn:
                claim(conn, operator_tenant(), platform=True)
                upsert(conn, [got], source="provider", seen_at=datetime.now(timezone.utc))
        return {"voice_id": new, "in_voice_list": got is not None}

    def status(self) -> dict[str, Any]:
        with self.db.scoped(operator_tenant()) as conn:
            claim(conn, operator_tenant(), platform=True)
            runs = [row(r) for r in conn.execute(text(
                "SELECT sync_id, provider_id, kind, source, status, rows_read, pages, added, updated, gone, complete, error_code,"
                " started_by, started_at, finished_at FROM provider_people_syncs ORDER BY started_at DESC LIMIT 20")).mappings()]
        return {"switch": self.switch(), "lists": list_states(self.db), "readings": runs, "credits": self.credits()}

    def credits(self) -> dict[str, Any] | None:
        """The speech credits of the account (Super Admin): the last reading, less what our own requests took since."""
        from brain_nexus.connectors import speech_credits as sc
        from brain_nexus.media import provider_accounts as pa

        with self.db.scoped(operator_tenant()) as conn:
            b = sc.balance(conn, pa.load(pa.path_of(self._env())))
        return b.view() if b else None

    # -- previews --
    def preview(self, person: Mapping[str, Any], part: str, *, actor: str) -> Preview:
        """The bytes of one preview. ``person`` is a row the caller is allowed to see. A file seen before is served from the
        local cache, also while reading is off; a run-out address is read again for this one entry."""
        if part not in PARTS[person["kind"]]:
            raise ClientError(404, "NO_PREVIEW", "there is no such preview")
        if person["provider_id"] not in KIND:
            raise ClientError(404, "NO_PREVIEW", "the simulated presenter and voice have no preview")
        col = f"preview_{part}_url"
        file = self._cache_file(person, part)
        if (hit := _cached(file)) is not None:
            return hit
        url = person.get(col)
        self._open(person["provider_id"])  # the switch is asked for the file host too
        for turn in (0, 1):
            if not url and turn == 0:
                url = self._refresh(person, actor).get(col)
            if not url:
                raise ClientError(404, "NO_PREVIEW", "the provider offers no such preview")
            try:
                data, mime = cc.fetch_preview(person["provider_id"], part, url, transport=self.transport)
            except cc.CatalogueError as e:
                if e.code == "PREVIEW_EXPIRED" and turn == 0:
                    url = self._refresh(person, actor).get(col)
                    continue
                raise ClientError(502, e.code, e.message) from None
            _keep(file, data)
            return Preview(data, mime)
        raise ClientError(502, "PREVIEW_EXPIRED", "the provider's preview address does not work")

    def _refresh(self, person: Mapping[str, Any], actor: str) -> dict[str, Any]:
        prov, pid = person["provider_id"], person["person_id"]
        if person["kind"] == "library_voice":
            raise ClientError(502, "PREVIEW_EXPIRED", "the preview address ran out; search the Voice Library again")
        try:
            raw = self._open(prov).one(pid)
        except cc.CatalogueError as e:
            raise ClientError(404 if e.code == "NOT_FOUND" else 502, e.code, e.message) from None
        new = avatar_row(raw, restricted=person["restricted"]) if prov == "heygen" else voice_row(raw)
        if new is None:
            raise ClientError(502, "ANSWER_NOT_READABLE", "the provider's answer is not the documented one")
        with self.db.scoped(operator_tenant()) as conn:
            claim(conn, operator_tenant(), platform=True)
            upsert(conn, [new], source="provider", seen_at=datetime.now(timezone.utc))
            audit_event(conn, self.settings, tenant=operator_tenant(), actor=actor, ref=pid[:100],
                        event_type="studio.preview_refreshed", detail={"provider": prov})
        return new

    def _cache_file(self, person: Mapping[str, Any], part: str) -> Path:
        root = Path(self._env().get("BN_STUDIO_PREVIEW_CACHE") or REPO_ROOT / ".local" / "studio_previews")
        name = hashlib.sha256(f"{person['provider_id']}|{person['kind']}|{person['person_id']}|{part}".encode()).hexdigest()
        return root / name[:2] / name


LANGUAGE = {"english": "en", "hindi": "hi", "en": "en", "hi": "hi"}


def _cached(file: Path) -> Preview | None:
    try:
        data, at = file.read_bytes(), file.stat().st_mtime
    except OSError:
        return None
    mime = cc.sniff(data)
    return Preview(data, mime, datetime.fromtimestamp(at, timezone.utc)) if mime else None


def _keep(file: Path, data: bytes) -> None:
    """Best effort: a full disk only costs the cache. The oldest files go when it is larger than its limit."""
    try:
        file.parent.mkdir(parents=True, exist_ok=True)
        tmp = file.with_suffix(f".{uuid.uuid4().hex[:8]}")
        tmp.write_bytes(data)
        os.replace(tmp, file)
        if file.name[:1] == "0":  # looked at now and then, not at every file
            files = sorted((f for f in file.parent.parent.glob("*/*") if f.is_file()), key=lambda f: f.stat().st_mtime)
            size = sum(f.stat().st_size for f in files)
            for f in files:
                if size <= MAX_CACHE:
                    break
                size -= f.stat().st_size
                f.unlink(missing_ok=True)
    except OSError:
        log.info("studio preview cache not written")


__all__ = ["KIND", "OLD", "PARTS", "Preview", "Reader", "WORDS", "avatar_row", "list_states", "mark_gone", "store_models",
           "upsert", "voice_row", "words_of"]
