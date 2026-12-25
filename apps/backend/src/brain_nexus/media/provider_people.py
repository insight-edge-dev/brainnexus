"""Which avatars and voices a client may use (Mission 44, operator OP-11, beyond RC4; sandbox, pre-T00). Read-only.

Three separate things are joined for the two settings pages: what the provider offers (the lists a person read into
``presenter_catalog`` and ``provider_accounts``), what the owner recorded as allowed use (the consent registries) and what
the Super Admin opened for this client (``client_may`` in a provider selection). Choosing never replaces the consent: the
request path checks it again before anything is sent. A client sees only what it may choose, and never the consent's
reference, its other brands or anything about the account.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date, datetime, timezone
from typing import Any

from brain_nexus.media import presenter_catalog as pc
from brain_nexus.media import provider_accounts as pa
from brain_nexus.media import provider_pipeline as pp
from brain_nexus.media import voice_tasks as vo
from brain_nexus.media.presenter_recommend import ECONOMY, PREMIUM, recommend
from brain_nexus.media.studio_minors import labelled

USES = ("short_presenter", "presenter_segment")


def _sources() -> tuple[list[dict[str, Any]], dict[str, Any], dict[str, Any], pa.AccountFacts | None, bool | None]:
    """(avatar list, avatar consents, voice consents, account facts, whether the avatar list is HeyGen's whole list); a
    missing or damaged file is an empty one."""
    from brain_nexus.media.render import presenter_video as pv

    try:
        cache = pc.load_cache() or {}
    except pc.CatalogError:
        cache = {}
    try:
        avatars: Mapping[str, Any] = pv._consents()
    except (ValueError, OSError):
        avatars = {}
    sec = cache.get("avatars") or {}
    return sec.get("items") or [], dict(avatars), dict(vo.load_consents_safe()), pa.load(), sec.get("complete")


def unknown(o: pp.PipelineOverride) -> list[str]:
    """The avatars, and the voices opened to the client, that neither the last reading nor a consent record knows."""
    may = o.client_may or {}
    faces = {x for x in (o.avatar, *may.get("avatar", ())) if x}
    sounds = {*may.get("voice_en", ()), *may.get("voice_hi", ())}
    if not faces and not sounds:
        return []
    looks, avatars, voices, facts, _complete = _sources()
    known = {x["avatar_id"] for x in looks} | set(avatars)
    heard = {v.voice_id for v in _read_voices(facts)} | set(voices) | {v for c in avatars.values() for v in c.voice_ids}
    return sorted(faces - known) + sorted(sounds - heard)


def _read_voices(facts: pa.AccountFacts | None) -> list[pa.VoiceFacts]:
    return list({v.voice_id: v for v in facts.elevenlabs.voices.values()}.values()) if facts and facts.elevenlabs else []


def _face(a: dict[str, Any], consents: Mapping[str, Any], brand: str | None, sel: pp.ProviderPipeline) -> dict[str, Any]:
    states = [pc.consent_state(a["avatar_id"], [], consents, brand or "", u, date.today()) for u in USES]
    best = next((s for s in states if s["status"] == "IN_FORCE"), states[0])
    eng = a.get("supported_api_engines") or ()
    return {"avatar_id": a["avatar_id"], "name": a.get("name") or "", "tags": a.get("tags") or [], "gender": a.get("gender"),
            "orientation": a.get("preferred_orientation"),
            "engines": [n for n, e in (("avatar_6", PREMIUM), ("avatar_3", ECONOMY)) if e in eng],
            "preview_image_url": a.get("preview_image_url"), "preview_video_url": a.get("preview_video_url"),
            "consent": {"status": best["status"], "expires_on": best["expires_on"]},
            "client_may_choose": a["avatar_id"] in sel.client_may.get("avatar", ()) and not labelled(a), "in_use": sel.avatar == a["avatar_id"]}


def _voices(consents: Mapping[str, Any], facts: pa.AccountFacts | None, brand: str | None, sel: pp.ProviderPipeline
            ) -> list[dict[str, Any]]:
    read = {v.voice_id: v for v in _read_voices(facts)}
    said: dict[str, list[str]] = {}
    for lang, v in (facts.elevenlabs.voices.items() if facts and facts.elevenlabs else ()):
        if len(lang) == 2:
            said.setdefault(v.voice_id, []).append(lang)
    may = {lang: sel.client_may.get(f"voice_{lang}", ()) for lang in ("en", "hi")}
    out = []
    for vid in sorted({*read, *consents, *(x for v in may.values() for x in v)}):
        f, c = read.get(vid), consents.get(vid)
        langs = sorted({*(c.languages if c else ()), *said.get(vid, ())})
        why = [vo.consent_problem(vid, brand_id=brand or "", language=lang, use=u, consents=consents)
               for lang in (langs or ["en"]) for u in ("short_narration", "narration", "presenter_audio")]
        note = None
        if f is not None and f.ends_at_unix:
            note = f"Its owner ends the voice on {datetime.fromtimestamp(f.ends_at_unix, timezone.utc):%Y-%m-%d}."
        elif f is not None and f.shared:
            note = "From the Voice Library: its owner can withdraw it" + (
                f" with {f.notice_days} days' notice." if f.notice_days is not None else ".")
        out.append({"voice_id": vid, "name": f.name if f else "", "languages": langs, "preview_url": f.preview_url if f else None,
                    "consent": {"status": "IN_FORCE" if None in why else str(why[0]).split(":")[0],
                                "expires_on": c.expires_on.isoformat() if c else None},
                    "client_may_choose": {lang: vid in may[lang] for lang in may},
                    "in_use_for": sorted(k for k, v in sel.voices.items() if v == vid), "note": note})
    return out


def for_admin(db: Any, *, tenant_id: str, brand_id: str | None, q: str | None, avatar_3: bool, limit: int, offset: int
              ) -> dict[str, Any]:
    looks, avatars, voices, facts, complete = _sources()
    sel, _problem = pp.resolve_safe(brand_id or "", tenant_id=tenant_id, db=db)
    best = recommend(looks, complete=complete)
    known = {x["avatar_id"] for x in looks}
    # an avatar with a consent that the list does not hold (a private one, or no list yet) stays visible
    looks = [*({"avatar_id": x} for x in sorted(set(avatars) - known)), *looks]
    words = (q or "").lower().split()
    hits = [a for a in looks if (not avatar_3 or ECONOMY in (a.get("supported_api_engines") or ())) and all(
        w in f"{a.get('name') or ''} {' '.join(a.get('tags') or ())} {a['avatar_id']}".lower() for w in words)]
    return {"tenant_id": tenant_id, "brand_id": brand_id, "accounts_read_at": facts.read_at if facts else None,
            "presenters": [_face(a, avatars, brand_id, sel) for a in hits[offset:offset + limit]], "total_presenters": len(hits),
            "voices": _voices(voices, facts, brand_id, sel),
            "recommended": [{k: x[k] for k in ("avatar_id", "name", "avatar_3", "business_evidence", "indian_evidence")}
                            for x in best["items"]],
            "notes": best["notes"] if known else ["The avatar list has not been read yet. A person runs "
                                                  "./dev.sh activate-benchmark --read-accounts."]}


def for_client(store: Any, p: Any, *, tenant_id: str | None, brand_id: str | None) -> dict[str, Any]:
    t, b = store._scope(p, tenant_id, brand_id)
    looks, avatars, voices, facts, _complete = _sources()
    sel, _problem = pp.resolve_safe(b or "", tenant_id=t, db=store.db)
    may = set(sel.client_may.get("avatar", ()))
    rows = {a["avatar_id"]: a for a in looks if a["avatar_id"] in may}
    faces = [_face(rows.get(x, {"avatar_id": x}), avatars, b, sel) for x in sel.client_may.get("avatar", ())
             if not labelled(rows.get(x, {}))]
    sounds = [v for v in _voices(voices, facts, b, sel) if any(v["client_may_choose"].values())]
    return {"tenant_id": t, "brand_id": b, "accounts_read_at": None, "presenters": faces, "total_presenters": len(faces),
            "voices": sounds, "recommended": [], "notes": []}


__all__ = ["for_admin", "for_client", "unknown"]
