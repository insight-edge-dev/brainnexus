"""HeyGen avatar / voice catalog cache for Content Studio selection (home lane B, 2026-12-21, sandbox, pre-T00).

The catalog is fetched ONLY by a human running ``./dev.sh heygen catalog avatars|voices|wallet`` (free, read-only
HeyGen calls guarded by ``human_guard``). This module validates the response shapes and writes them into the
git-ignored ``.local/heygen_catalog.json``; the backend serves that file read-only. The backend never calls HeyGen
to build the catalog and never reads the API key.

Selection is never permission: every avatar is shown with its consent state for the requested brand and use, and an
avatar without a matching in-force, human-recorded consent is ``selectable: false`` with the blocking reason
(the submission path re-checks consent anyway -- ``video_tasks.consent_problem``).

The mock catalog (``mock_catalog``) is a clearly labelled synthetic catalog for the mock provider: it lists only the
mock avatar/voice the mock adapter accepts, ``synthetic: true``, and never stands in for the real catalog.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
from collections.abc import Mapping
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from brain_nexus.media.video_tasks import MOCK_AVATAR, MOCK_VOICE, AvatarConsent, recorder_is_ai

SCHEMA = "bn.heygen_catalog.v1"
MAX_ITEMS = 20_000  # 400 pages of 50 looks (heygen_adapter.MAX_LOOK_PAGES)
MAX_VIEW = 500      # what one answer of the selection view carries
_ID = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
_LINK = re.compile(r"^https://([a-z0-9-]+\.)*heygen\.(ai|com)/[^\s\"'<>]*$")
_TOKEN = re.compile(r"^[A-Za-z0-9 _.:/()+-]{0,64}$")
AVATAR_FIELDS = ("avatar_id", "name", "avatar_type", "gender", "default_voice_id", "supported_api_engines",
                 "preferred_orientation", "status", "group_id", "tags", "preview_image_url", "preview_video_url")
VOICE_FIELDS = ("voice_id", "name", "language", "gender", "mode", "status", "locale")
USES = ("presenter_segment", "long_form_intro", "short_presenter")


class CatalogError(ValueError):
    pass


def catalog_path(environ: Mapping[str, str] | None = None) -> Path:
    from brain_nexus.config.environment import REPO_ROOT

    return Path((os.environ if environ is None else environ).get("BN_HEYGEN_CATALOG") or (REPO_ROOT / ".local" / "heygen_catalog.json"))


def _opt(v: Any, field: str) -> str | None:
    if v is None:
        return None
    if not isinstance(v, str) or not _TOKEN.match(v):
        raise CatalogError(f"{field}: unexpected value shape")
    return v


def _name(v: Any) -> str:
    if not isinstance(v, str):
        raise CatalogError("name must be a string")
    v = " ".join(v.split())[:200]
    if any(ord(c) < 32 for c in v):
        raise CatalogError("name has control characters")
    return v


def validate_avatar(row: Mapping[str, Any]) -> dict[str, Any]:
    if not isinstance(row, Mapping) or set(row) - set(AVATAR_FIELDS):
        raise CatalogError("avatar row has unexpected fields")
    aid = row.get("avatar_id")
    if not isinstance(aid, str) or not _ID.match(aid):
        raise CatalogError("avatar_id shape")
    dv = row.get("default_voice_id")
    if dv is not None and (not isinstance(dv, str) or not _ID.match(dv)):
        raise CatalogError("default_voice_id shape")
    eng = row.get("supported_api_engines") or ()
    if not isinstance(eng, (list, tuple)) or not all(isinstance(e, str) and _TOKEN.match(e) for e in eng):
        raise CatalogError("supported_api_engines shape")
    return {"avatar_id": aid, "name": _name(row.get("name") or ""),
            "avatar_type": _opt(row.get("avatar_type"), "type"),
            "gender": _opt(row.get("gender"), "gender"), "default_voice_id": dv,
            "supported_api_engines": list(eng)[:10],
            "preferred_orientation": _opt(row.get("preferred_orientation"), "orientation"),
            "status": _opt(row.get("status"), "status"), "group_id": _opt(row.get("group_id"), "group_id"),
            "tags": _tags(row.get("tags")), "preview_image_url": _link(row.get("preview_image_url")),
            "preview_video_url": _link(row.get("preview_video_url"))}


def _tags(v: Any) -> list[str]:
    """HeyGen's own words; one that is not short plain text is left out, the look stays."""
    clean = [" ".join(t.split()) for t in (v if isinstance(v, (list, tuple)) else ()) if isinstance(t, str)]
    return [t for t in clean if 0 < len(t) <= 60 and t.isprintable()][:40]


def _link(v: Any) -> str | None:
    if v is None:
        return None
    if not isinstance(v, str) or len(v) > 2000 or not _LINK.match(v):
        raise CatalogError("preview address shape")
    return v


def validate_voice(row: Mapping[str, Any]) -> dict[str, Any]:
    if not isinstance(row, Mapping) or set(row) - set(VOICE_FIELDS):
        raise CatalogError("voice row has unexpected fields")
    vid = row.get("voice_id")
    if not isinstance(vid, str) or not _ID.match(vid):
        raise CatalogError("voice_id shape")
    return {"voice_id": vid, "name": _name(row.get("name") or ""),
            **{k: _opt(row.get(k), k) for k in ("language", "gender", "mode", "status", "locale")}}


def validate_wallet(row: Mapping[str, Any]) -> dict[str, Any]:
    if not isinstance(row, Mapping) or set(row) - {"billing_type", "remaining_balance", "currency", "plan"}:
        raise CatalogError("wallet has unexpected fields")
    bal = row.get("remaining_balance")
    if bal is not None and (isinstance(bal, bool) or not isinstance(bal, (int, float)) or bal < 0):
        raise CatalogError("remaining_balance shape")
    return {"billing_type": _opt(row.get("billing_type"), "billing_type"), "remaining_balance": bal,
            "currency": _opt(row.get("currency"), "currency"), "plan": _opt(row.get("plan"), "plan")}


def keep_valid(kind: str, rows: list[Any]) -> tuple[list[dict[str, Any]], int]:
    """(usable rows, how many were skipped): one malformed or repeated row never costs the whole list."""
    fn, key = {"avatars": (validate_avatar, "avatar_id"), "voices": (validate_voice, "voice_id")}[kind]
    out: dict[str, dict[str, Any]] = {}
    for r in rows:
        try:
            v = fn(r)
        except CatalogError:
            continue
        if len(out) < MAX_ITEMS:
            out.setdefault(v[key], v)
    return list(out.values()), len(rows) - len(out)


def validate_rows(kind: str, rows: list[Mapping[str, Any]]) -> list[dict[str, Any]]:
    if kind not in ("avatars", "voices", "wallet"):
        raise CatalogError("unknown catalog kind")
    if not isinstance(rows, list) or len(rows) > MAX_ITEMS:
        raise CatalogError(f"catalog must be a list of at most {MAX_ITEMS} rows")
    fn = {"avatars": validate_avatar, "voices": validate_voice, "wallet": validate_wallet}[kind]
    out = [fn(r) for r in rows]
    key = {"avatars": "avatar_id", "voices": "voice_id"}.get(kind)
    if key and len({r[key] for r in out}) != len(out):
        raise CatalogError("duplicate ids in the catalog")
    if kind == "wallet" and len(out) != 1:
        raise CatalogError("wallet is exactly one row")
    return out


def load_cache(path: Path | None = None) -> dict[str, Any] | None:
    """The validated cache, ``None`` when absent. Raises ``CatalogError`` for an invalid file (fail closed)."""
    p = path or catalog_path()
    if not p.is_file():
        return None
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise CatalogError("catalog cache is not readable JSON") from e
    if not isinstance(raw, dict) or raw.get("schema") != SCHEMA or raw.get("synthetic") is not False:
        raise CatalogError("catalog cache schema mismatch")
    out: dict[str, Any] = {"schema": SCHEMA, "provider_id": "heygen", "synthetic": False}
    for kind in ("avatars", "voices", "wallet"):
        sec = raw.get(kind)
        if sec is None:
            continue
        if not isinstance(sec, dict) or not isinstance(sec.get("fetched_at"), str):
            raise CatalogError(f"{kind} section shape")
        out[kind] = {"fetched_at": sec["fetched_at"][:40], "scope": _opt(sec.get("scope"), "scope"),
                     "complete": sec["complete"] if isinstance(sec.get("complete"), bool) else None,
                     "items": validate_rows(kind, sec.get("items"))}
    return out


def write_cache(kind: str, rows: list[Mapping[str, Any]], *, scope: str | None, path: Path | None = None,
                now: datetime | None = None, complete: bool | None = None) -> dict[str, Any]:
    """Validate ``rows`` and merge them into the git-ignored cache (atomic replace). Called only by the human-run
    ``heygen catalog`` command after a real read; returns a summary without the items. An avatar list that was not read to
    its end (or came back empty, or with less than half of what was known) never replaces a longer one: its rows are laid
    over the stored list, which keeps its own date."""
    items = validate_rows(kind, rows)
    p = path or catalog_path()
    try:
        cur = load_cache(p) or {}
    except CatalogError:
        cur = {}  # an invalid cache is replaced, never merged
    body = {"schema": SCHEMA, "provider_id": "heygen", "synthetic": False,
            "source": "heygen-api (human-run ./dev.sh heygen catalog)"}
    for k in ("avatars", "voices", "wallet"):
        if k in cur:
            body[k] = cur[k]
    stamp = (now or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")
    body[kind] = {"fetched_at": stamp, "scope": scope, "items": items}
    if complete is not None:  # whether HeyGen has more than this list
        body[kind]["complete"] = complete
    old = cur.get(kind) if kind == "avatars" else None
    kept = 0
    if old and old["scope"] == scope and len(old["items"]) > len(items) and (
            complete is False or complete and 2 * len(items) < len(old["items"])):
        new = {r["avatar_id"]: r for r in items}
        kept = sum(1 for r in old["items"] if r["avatar_id"] not in new)
        merged = [new.pop(r["avatar_id"], r) for r in old["items"]] + list(new.values())
        body[kind] = {**old, "items": merged[:MAX_ITEMS]}
        stamp = old["fetched_at"]
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=p.parent, prefix=".catalog-", suffix=".json")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(body, f, indent=2)
        f.write("\n")
    os.replace(tmp, p)
    return {"kind": kind, "count": len(items), "fetched_at": stamp, "cached_to": p.name,
            **({"kept_from_earlier": kept} if kept else {})}


def consent_state(avatar_id: str, voice_ids: list[str], consents: Mapping[str, AvatarConsent], brand_id: str,
                  use: str, today: date) -> dict[str, Any]:
    c = consents.get(avatar_id)
    if c is None:
        return {"status": "MISSING", "reason": "AVATAR_CONSENT_MISSING: no owner-recorded consent for this avatar",
                "allowed_uses": [], "voice_ids": [], "expires_on": None}
    base = {"allowed_uses": list(c.allowed_uses), "voice_ids": list(c.voice_ids),
            "expires_on": c.expires_on.isoformat()}
    if recorder_is_ai(c.recorded_by):
        return {**base, "status": "RECORDER_INVALID", "reason": "AVATAR_CONSENT_RECORDER: not a named human"}
    if c.expires_on < today:
        return {**base, "status": "EXPIRED", "reason": "AVATAR_CONSENT_EXPIRED"}
    if brand_id not in c.brands:
        return {**base, "status": "BRAND_NOT_COVERED", "reason": "AVATAR_CONSENT_BRAND: brand not covered"}
    if use not in c.allowed_uses:
        return {**base, "status": "USE_NOT_COVERED", "reason": f"AVATAR_USE_NOT_COVERED: {use} not in the consent"}
    return {**base, "status": "IN_FORCE", "reason": None}


def catalog_view(cache: dict[str, Any] | None, consents: Mapping[str, AvatarConsent], *, brand_id: str, use: str,
                 today: date | None = None, state: str | None = None, error: str | None = None) -> dict[str, Any]:
    """Selection view of the cached real catalog with per-avatar consent state (never selectable without it)."""
    if use not in USES:
        raise CatalogError("unknown use")
    today = today or date.today()
    if cache is None:
        return {"source": "heygen", "state": state or "UNAVAILABLE", "synthetic": False, "use": use,
                "avatars": [], "voices": [], "wallet": None, "fetched_at": None,
                "note": error or "no cached catalog: a human runs ./dev.sh heygen catalog avatars|voices "
                                 "(free read-only HeyGen calls); nothing is fetched by the backend"}
    voices = (cache.get("voices") or {}).get("items") or []
    avatars = []
    for a in (cache.get("avatars") or {}).get("items") or []:
        cs = consent_state(a["avatar_id"], [], consents, brand_id, use, today)
        approved = cs["voice_ids"] if cs["status"] == "IN_FORCE" else []
        if cs["status"] == "MISSING" and len(avatars) >= MAX_VIEW:
            continue
        avatars.append({**a, "consent": cs, "selectable": cs["status"] == "IN_FORCE", "approved_voice_ids": approved,
                        "blocked_reason": cs["reason"]})
    total = len((cache.get("avatars") or {}).get("items") or [])
    wallet = ((cache.get("wallet") or {}).get("items") or [None])[0]
    fetched = {k: (cache.get(k) or {}).get("fetched_at") for k in ("avatars", "voices", "wallet")}
    return {"source": "heygen", "state": "CACHED", "synthetic": False, "use": use, "avatars": avatars,
            "voices": voices, "wallet": wallet, "fetched_at": fetched,
            "note": "cached by a human-run read; selection still requires an in-force consent naming this use"
                    + (f"; {len(avatars)} of {total} avatars are shown, every one with a consent among them"
                       if len(avatars) < total else "")}


def mock_catalog(*, use: str) -> dict[str, Any]:
    if use not in USES:
        raise CatalogError("unknown use")
    a = {"avatar_id": MOCK_AVATAR, "name": "Mock presenter (synthetic placeholder)", "avatar_type": "mock",
         "gender": None, "default_voice_id": MOCK_VOICE, "supported_api_engines": [], "preferred_orientation": None,
         "status": "MOCK", "consent": {"status": "NOT_REQUIRED_MOCK", "reason": None, "allowed_uses": list(USES),
                                       "voice_ids": [MOCK_VOICE], "expires_on": None},
         "selectable": True, "approved_voice_ids": [MOCK_VOICE], "blocked_reason": None}
    v = {"voice_id": MOCK_VOICE, "name": "Mock voice (synthetic tone)", "language": "en", "gender": None,
         "mode": "mock", "status": "MOCK", "locale": None}
    return {"source": "mock", "state": "MOCK", "synthetic": True, "use": use, "avatars": [a], "voices": [v],
            "wallet": None, "fetched_at": None,
            "note": "MOCK CATALOG (synthetic): the mock provider's placeholder avatar/voice only; not HeyGen data"}


__all__ = ["CatalogError", "catalog_path", "catalog_view", "consent_state", "keep_valid", "load_cache", "mock_catalog",
           "validate_rows", "write_cache", "SCHEMA"]
