"""The avatars and voices the providers offer, kept in the database (Avatar & Voice Studio, beyond RC4; migration 0055).

Everything stored here is what the provider itself states. ``styles``, ``clothing`` and ``backgrounds`` are words found in
the provider's own name and tags and nothing else (``WORDS``); nobody's origin, nationality or religion is derived, stored
or offered as a filter, and no picture is analysed. An entry that disappears is marked unavailable, never deleted.

The lists come from the files a person already read (``import_files``: no request) or from a reading that a human Super
Admin starts while the switch is on (``Reader.sync``). Development mode only. Previews reach the browser through our own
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
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.config.environment import REPO_ROOT, ROOT_ENV_FILE, parse_env_file
from brain_nexus.connectors import catalogue_client as cc
from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import ClientError, claim, operator_tenant, require_platform_admin, row
from brain_nexus.core.taxonomy import audit_event
from brain_nexus.media.video_tasks import MOCK_AVATAR, MOCK_VOICE

log = logging.getLogger(__name__)
ID = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
KIND = {"heygen": "avatar", "elevenlabs": "voice"}   # what is read from whom
STALE = timedelta(minutes=30)                        # a reading nobody finished
PARTS = {"avatar": ("image", "video"), "voice": ("audio",)}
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


def _url(provider: str, v: Any) -> str | None:
    return v if cc.preview_allowed(provider, v) else None


def avatar_row(r: Mapping[str, Any], *, restricted: bool | None = None) -> dict[str, Any] | None:
    """One HeyGen look, from the list (``id``) or from our file (``avatar_id``). ``None``: it has no usable id."""
    pid = r.get("id") or r.get("avatar_id")
    if not isinstance(pid, str) or not ID.match(pid):
        return None
    name, tags = _short(r.get("name"), 200) or "", _texts(r.get("tags"))
    facts = {k: v for k, v in (("default_voice_id", _short(r.get("default_voice_id"), 128)),) if v}
    # "status" (training) is documented for private looks only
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
             "ends_at_unix": _whole(sharing.get("disable_at_unix")),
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


def _when(v: Any) -> datetime:
    try:
        d = v if isinstance(v, datetime) else datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except ValueError:
        return datetime(2000, 1, 1, tzinfo=timezone.utc)
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


# ---- the service -------------------------------------------------------------------------------------------------------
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
        """No request: the avatar list and account reading of ``activate-benchmark --read-accounts``."""
        from brain_nexus.media import presenter_catalog as pc
        from brain_nexus.media import provider_accounts as pa

        require_platform_admin(p)
        try:
            cache = pc.load_cache() or {}
        except pc.CatalogError as e:
            raise ClientError(422, "FILE_NOT_READABLE", f"the stored avatar list cannot be used: {e}") from None
        facts, out = pa.load(), []
        with self.db.scoped(operator_tenant()) as conn:
            claim(conn, operator_tenant(), platform=True)
            upsert(conn, MOCK, source="built_in", seen_at=datetime.now(timezone.utc))
            if sec := cache.get("avatars"):
                at = _when(sec["fetched_at"])
                own = sec.get("scope") not in ("public", None)
                rows = [x for r in sec["items"] if (x := avatar_row(r, restricted=own or None))]
                n = upsert(conn, rows, source="file", seen_at=at)
                gone = mark_gone(conn, "heygen", "avatar", at) if sec.get("complete") and not own else 0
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
                                                     "ends_at_unix": v.ends_at_unix, "tiers": list(v.tiers),
                                                     "languages_from": "our settings, not the provider"}.items() if x is not None},
                         "restricted": v.category in ("cloned", "generated"),
                         "preview_audio_url": _url("elevenlabs", v.preview_url)}
                        for v in {x.voice_id: x for x in facts.elevenlabs.voices.values()}.values()]
                out.append(("elevenlabs", "voice", len(rows), *upsert(conn, rows, source="file", seen_at=facts.read_at), 0,
                            False, facts.read_at))
            for prov, kind, n, added, updated, gone, complete, at in out:
                conn.execute(text(
                    "INSERT INTO provider_people_syncs (sync_id, tenant_id, provider_id, kind, source, status, rows_read, added,"
                    " updated, gone, complete, started_by, started_at, finished_at) VALUES (CAST(:i AS uuid), :t, :p, :k, 'file',"
                    " 'DONE', :n, :a, :u, :g, :c, :w, :at, clock_timestamp())"),
                    {"i": str(uuid.uuid4()), "t": operator_tenant(), "p": prov, "k": kind, "n": n, "a": added, "u": updated,
                     "g": gone, "c": complete, "w": p.actor_id, "at": at})
            audit_event(conn, self.settings, tenant=operator_tenant(), actor=p.actor_id, ref="provider-catalogue",
                        event_type="studio.lists_imported", detail={f"{x[0]}_{x[1]}": x[2] for x in out})
        return self.status()

    # -- reading the provider --
    def sync(self, p: Principal, provider: str, *, wait: bool = False) -> dict[str, Any]:
        """Start one reading of a provider's whole list; it goes on in the background and reports in ``status``."""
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
            conn.execute(text(
                "INSERT INTO provider_people_syncs (sync_id, tenant_id, provider_id, kind, source, status, started_by)"
                " VALUES (CAST(:i AS uuid), :t, :p, :k, 'provider', 'RUNNING', :w)"),
                {"i": sid, "t": operator_tenant(), "p": provider, "k": KIND[provider], "w": p.actor_id})
            audit_event(conn, self.settings, tenant=operator_tenant(), actor=p.actor_id, ref=sid,
                        event_type="studio.reading_started", detail={"provider": provider})
        if wait:
            self._read(client, provider, sid, p.actor_id)
        else:
            threading.Thread(target=self._read, args=(client, provider, sid, p.actor_id), daemon=True,
                             name=f"studio-read-{provider}").start()
        return self.status()

    def _read(self, client: cc.CatalogueClient, provider: str, sid: str, actor: str) -> None:
        start, n, new, old, code, complete, gone = datetime.now(timezone.utc), 0, 0, 0, None, False, 0
        try:
            # HeyGen's list also holds the account's own looks; those carry a training status and stay with the Super Admin
            for rows, last in client.pages(stop=lambda: not self.switch()["on"]):
                got = [x for r in rows if (x := avatar_row(r) if provider == "heygen" else voice_row(r))]
                with self.db.scoped(operator_tenant()) as conn:
                    claim(conn, operator_tenant(), platform=True)
                    a, u = upsert(conn, got, source="provider", seen_at=datetime.now(timezone.utc))
                    n, new, old, complete = n + len(got), new + a, old + u, last
                    conn.execute(text("UPDATE provider_people_syncs SET rows_read=:n, added=:a, updated=:u,"
                                      " beat_at=clock_timestamp() WHERE sync_id=CAST(:i AS uuid)"),
                                 {"n": n, "a": new, "u": old, "i": sid})
            if not complete:
                code = "SWITCHED_OFF" if not self.switch()["on"] else "LIST_GOES_ON"
        except cc.CatalogueError as e:
            code = e.code
        except Exception as e:  # noqa: BLE001 - the reading ends with its reason in the record
            log.warning("studio reading failed: %s", type(e).__name__)
            code = "INTERNAL_ERROR"
        with self.db.scoped(operator_tenant()) as conn:
            claim(conn, operator_tenant(), platform=True)
            if complete and n:
                gone = mark_gone(conn, provider, KIND[provider], start)
            conn.execute(text("UPDATE provider_people_syncs SET status=:s, error_code=:e, complete=:c, gone=:g,"
                              " finished_at=clock_timestamp() WHERE sync_id=CAST(:i AS uuid)"),
                         {"s": "DONE" if code is None else "PARTIAL" if n else "FAILED", "e": code, "c": complete, "g": gone,
                          "i": sid})
            audit_event(conn, self.settings, tenant=operator_tenant(), actor=actor, ref=sid, ok=code is None,
                        event_type="studio.reading_finished", detail={"provider": provider, "rows": n, "gone": gone,
                                                                      "code": code})

    def status(self) -> dict[str, Any]:
        with self.db.scoped(operator_tenant()) as conn:
            claim(conn, operator_tenant(), platform=True)
            lists = [dict(r) for r in conn.execute(text(
                "SELECT provider_id, kind, count(*) AS total, count(*) FILTER (WHERE available) AS available,"
                " max(last_seen_at) AS read_at FROM provider_people WHERE provider_id <> 'mock' GROUP BY 1, 2 ORDER BY 1, 2"
            )).mappings()]
            runs = [row(r) for r in conn.execute(text(
                "SELECT sync_id, provider_id, kind, source, status, rows_read, added, updated, gone, complete, error_code,"
                " started_by, started_at, finished_at FROM provider_people_syncs ORDER BY started_at DESC LIMIT 20")).mappings()]
        return {"switch": self.switch(), "lists": lists, "readings": runs}

    # -- previews --
    def preview(self, person: Mapping[str, Any], part: str, *, actor: str) -> tuple[bytes, str]:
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
            return data, mime
        raise ClientError(502, "PREVIEW_EXPIRED", "the provider's preview address does not work")

    def _refresh(self, person: Mapping[str, Any], actor: str) -> dict[str, Any]:
        prov, pid = person["provider_id"], person["person_id"]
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


def _cached(file: Path) -> tuple[bytes, str] | None:
    try:
        data = file.read_bytes()
    except OSError:
        return None
    mime = cc.sniff(data)
    return (data, mime) if mime else None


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


__all__ = ["KIND", "PARTS", "Reader", "WORDS", "avatar_row", "mark_gone", "upsert", "voice_row", "words_of"]
