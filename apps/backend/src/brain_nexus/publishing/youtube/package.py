"""What a YouTube job would send, in words and files, and the package for an upload by hand (Mission 45; PROPOSED).

Read-only. ``shown`` is made from the content of the job itself, for the preview before a job exists as for the package of one:
nobody retypes anything. Unless a released work order is open for this job, every sheet says that nothing may be uploaded.
"""

from __future__ import annotations

import io
import json
import re
import zipfile
from typing import Any

from sqlalchemy import Connection
from sqlalchemy import text as sql

CHANNEL_ID = re.compile(r"UC[A-Za-z0-9_-]{22}")
EXTENSION = {"video/mp4": "mp4", "video/quicktime": "mov", "video/webm": "webm", "image/jpeg": "jpg", "image/png": "png",
             "application/x-subrip": "srt", "text/vtt": "vtt"}
FILES = (("media_sha256", "video"), ("thumbnail_sha256", "cover"), ("captions_sha256", "captions"))
LANGUAGE = {"en": "English", "hi": "Hindi"}
VISIBILITY = {"private": "Private: only people of the channel see it", "unlisted": "Unlisted: everybody with the link sees it",
              "public": "Public: everybody sees it"}
STOP = "DO NOT UPLOAD. This package is for checking only."
CLOSED = {"open": False, "release": None, "reasons": [
    {"code": "LIVE_PUBLISHING_OFF", "message": "Real uploads are switched off in this version."}]}


def channel_id(conn: Connection, tenant: str, account_id: str) -> str | None:
    """The channel this account stands for, when it is known for certain: from a real connection, else from the ID the
    administrator gave the account. A connection to the stand-in for Google proves nothing."""
    r = conn.execute(sql("SELECT youtube_channel_id FROM youtube_connections WHERE tenant_id=:t AND account_id=:a AND NOT synthetic"
                         " ORDER BY connected_at DESC LIMIT 1"), {"t": tenant, "a": account_id}).scalar()
    handle = r or conn.execute(sql("SELECT handle FROM social_accounts WHERE tenant_id=:t AND account_id=:a"),
                               {"t": tenant, "a": account_id}).scalar()
    return str(handle) if handle and CHANNEL_ID.fullmatch(str(handle)) else None


def _yes(v: Any, yes: str, no: str) -> str:
    return yes if v is True else no if v is False else "Not decided"


def settings(c: dict[str, Any]) -> list[dict[str, str]]:
    """Every setting of the video, as a person sets and checks it in YouTube Studio."""
    lang = str(c.get("language") or "")
    rows = [("Visibility", VISIBILITY[c.get("privacy_status") or "private"]),
            ("Made for kids", _yes(c.get("self_declared_made_for_kids"), "Yes, made for kids", "No, not made for kids")),
            ("Altered or synthetic content", _yes(c.get("contains_synthetic_media"), "Yes", "No")),
            ("Paid promotion", _yes(c.get("paid_promotion"), "Yes, contains paid promotion", "No paid promotion")),
            ("Language", LANGUAGE.get(lang, lang) or "Not set"), ("Category", c.get("category_id") or "Not set"),
            ("Tags", ", ".join(c.get("tags") or []) or "None"), ("Notify subscribers", "No")]
    if c.get("publish_at"):
        rows.insert(1, ("YouTube makes it public at", str(c["publish_at"])))
    return [{"label": a, "value": str(b)} for a, b in rows]


def shown(conn: Connection, tenant: str, brand: str, account_id: str, c: dict[str, Any], asset_sha256: str | None = None
          ) -> dict[str, Any]:
    names = {k: c.get(k) or (asset_sha256 if k == "media_sha256" else None) for k, _ in FILES}
    lib = {r["sha256"]: r for r in conn.execute(sql(
        "SELECT sha256, mime_type AS mime, byte_size AS bytes, width, height, duration_ms FROM media_assets WHERE tenant_id=:t"
        " AND brand_id=:b AND sha256 = ANY(:s)"), {"t": tenant, "b": brand, "s": [x for x in names.values() if x]}).mappings()}
    acct = conn.execute(sql("SELECT display_name, handle FROM social_accounts WHERE tenant_id=:t AND account_id=:a"),
                        {"t": tenant, "a": account_id}).mappings().first() or {}
    out = []
    for key, role in FILES:
        if (sha := names[key]):
            m = lib.get(sha) or {}
            out.append({"role": role, "name": f"{role}-{sha[:12]}.{EXTENSION.get(m.get('mime') or '', 'bin')}", "sha256": sha,
                        "mime": m.get("mime"), "bytes": m.get("bytes"), "width": m.get("width"), "height": m.get("height"),
                        "seconds": m["duration_ms"] / 1000 if m.get("duration_ms") else None, "in_library": bool(m)})
    return {"channel_name": acct.get("display_name") or acct.get("handle"), "channel_id": channel_id(conn, tenant, account_id),
            "format": c.get("format") or "long_video", "title": c.get("title", ""), "description": c.get("description", ""),
            "files": out, "settings": settings(c)}


def steps(p: dict[str, Any], *, link: str | None, may_post: bool) -> list[str]:
    where = p["channel_name"] or "the channel"
    if not may_post:
        return ["Watch the whole video and read the title and the description. Compare them with what was approved.",
                f"Check that {where} is the right channel, and look at every setting below.",
                "Do not upload anything. Report what is wrong, or ask for the release of this video."]
    has = {f["role"]: f["name"] for f in p["files"]}
    out = [f"Open YouTube Studio with the channel {where}. Its link must be {link}.",
           f"Choose Create, Upload videos, and select only the file {has.get('video', 'of this package')}.",
           "Copy the title and the description from this package. Do not type or change anything."]
    if "cover" in has:
        out.append(f"Set the cover {has['cover']}. For a Short, set it after YouTube has finished processing the video.")
    if "captions" in has:
        out.append(f"Add the caption file {has['captions']}.")
    return out + ["Set every setting exactly as listed below. Switch off the notification of subscribers.",
                  "Set the visibility to Private and save. Never choose Public or a schedule.",
                  "Wait until the processing is finished. Look at picture, sound, cover and settings. If anything is wrong, delete"
                  " the video and choose \"Not uploaded\" in this application.",
                  "Upload once. If YouTube shows an error, look at the list of videos before you do anything else.",
                  "Copy the link of the video and record it in this application with the time."]


def load(engine: Any, p: Any, job_id: str, *, release: dict[str, Any] = CLOSED) -> tuple[dict[str, Any], dict[str, Any]]:
    """(package, job) for a person who may see this job. ``release``: whether a work order is open for it."""
    from brain_nexus.connectors import development_mode as dev
    from brain_nexus.publishing.engine.service import EngineError, _sha

    job, t = engine.get(p, job_id), p.scope.tenant_id
    if job["platform"] != "youtube":
        raise EngineError(409, "NOT_A_YOUTUBE_JOB", "this publication job is not a YouTube job")
    with engine.db.scoped(t, job["brand_id"]) as conn:
        out = shown(conn, t, job["brand_id"], job["account_id"], job["content"], job["asset_sha256"])
        test = dev.publication_blocked(conn, t, job["brand_id"], job["asset_sha256"], job["approval_id"])
    rel = release.get("release") or {}
    may_post = bool(release["open"]) and rel.get("state") == "PLACED"
    notes = [] if may_post else [STOP, *(r["message"] for r in release["reasons"])]
    if test:
        notes.append("This is development test material. It is never published.")
    return {**out, "job_id": str(job["job_id"]), "channel_url": rel.get("channel_url"), "asset_sha256": job["asset_sha256"],
            "content_sha256": _sha(job["content"]), "approval_id": job["approval_id"] and str(job["approval_id"]),
            "may_post": may_post, "notes": notes, "test_material": test,
            "steps": steps(out, link=rel.get("channel_url"), may_post=may_post)}, {**job, "tenant_id": t}


def sheet(p: dict[str, Any]) -> str:
    head = "YOUTUBE VIDEO: INSTRUCTIONS FOR THE PERSON WHO UPLOADS"
    lines = [head, "=" * len(head), "", *p["notes"], *([""] if p["notes"] else []),
             f"Channel: {p['channel_name'] or 'not reported'}", f"Channel link: {p['channel_url'] or 'not released yet'}",
             "Title: title.txt", "Description: description.txt", *(f"{f['role'].capitalize()}: {f['name']}" for f in p["files"]),
             "", "Settings", *(f"- {s['label']}: {s['value']}" for s in p["settings"]),
             "", "Steps", *(f"{n}. {s}" for n, s in enumerate(p["steps"], 1)), "", "Fingerprints (for the reviewers)",
             f"Job: {p['job_id']}", f"Approved version: {p['asset_sha256']}", f"Whole job: {p['content_sha256']}",
             *(f"{f['role'].capitalize()}: {f['sha256']}" for f in p["files"]), ""]
    return "\n".join(lines)


def archive(p: dict[str, Any], data: dict[str, bytes]) -> bytes:
    """One ZIP: instructions, exact words, files (``data`` by hash) and facts. Same package, same bytes. The video itself is
    already compressed."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for name, b, how in (("1-instructions.txt", sheet(p).encode("utf-8"), zipfile.ZIP_DEFLATED),
                             ("title.txt", p["title"].encode("utf-8"), zipfile.ZIP_DEFLATED),
                             ("description.txt", p["description"].encode("utf-8"), zipfile.ZIP_DEFLATED),
                             *((f["name"], data[f["sha256"]], zipfile.ZIP_STORED) for f in p["files"]),
                             ("package.json", json.dumps(p, ensure_ascii=False, indent=2, sort_keys=True).encode("utf-8"),
                              zipfile.ZIP_DEFLATED)):
            info = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
            info.compress_type = how
            z.writestr(info, b)
    return out.getvalue()


__all__ = ["archive", "channel_id", "load", "settings", "sheet", "shown", "steps", "STOP"]
