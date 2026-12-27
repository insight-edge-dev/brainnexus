"""The content package of one WhatsApp job, with the operator's instructions (Mission 44; PROPOSED, beyond RC4).

Read-only. WhatsApp Channels have no publishing API, so a person posts by hand and needs exactly the approved text and file.
The package is made from the job itself; nobody retypes anything. Unless a released work order is open for this job, the
package says on every sheet that nothing may be posted.
"""

from __future__ import annotations

import hashlib
import io
import json
import zipfile
from typing import Any

from sqlalchemy import text as sql

EXTENSION = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp", "video/mp4": "mp4", "audio/mpeg": "mp3",
             "application/pdf": "pdf"}
CLOSED = {"open": False, "release": None, "reasons": [
    {"code": "LIVE_PUBLISHING_OFF", "message": "Real posts are switched off in this version."}]}
STOP = "DO NOT POST. This package is for checking only."


def text_sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def files_of(content: dict[str, Any], asset_sha256: str) -> list[str]:
    """The files of an update in the order in which they are posted. The one file of a job may be its own hash."""
    kind = content.get("media_type", "none")
    if kind in ("none", "poll"):
        return []
    return list(content.get("media_sha256s") or []) if kind == "album" else [content.get("media_sha256") or asset_sha256]


def steps(*, channel: str, link: str | None, files: list[dict[str, Any]], poll: bool, may_post: bool) -> list[str]:
    if not may_post:
        return ["Read the text and look at the file. Compare them with what was approved.",
                f"Check that {channel} is the right channel." if channel else "Ask which channel this update is for.",
                "Do not post anything. Report what is wrong, or ask for the release of this update."]
    out = ["Open WhatsApp as an administrator of the channel.",
           f"Open the channel {channel}. Its link must be {link}.",
           "Copy the text from this package. Do not type it, shorten it or add anything."]
    if len(files) == 1:
        out.append(f"Attach only the file {files[0]['name']} from this package.")
    elif files:
        out.append(f"Attach the {len(files)} pictures of this package together, in the order of their numbers: "
                   + ", ".join(f["name"] for f in files) + ". The text belongs to the first picture.")
    elif not poll:
        out.append("Attach nothing: this update is text only.")
    if poll:
        out.append("Create the poll with exactly the question and options of this package.")
    return out + ["Look at the preview: text, file and channel. If anything differs, stop and choose \"Not posted\" in this"
                  " application.", "Post once. If WhatsApp shows an error, look at the channel before you do anything else. Never post"
                  " a second time.", "Copy the link of the new update and record it in this application with the time."]


def build(job: dict[str, Any], account: dict[str, Any], *, content_sha256: str, media: dict[str, dict[str, Any]],
          release: dict[str, Any], test_material: bool) -> dict[str, Any]:
    """``media``: what the library knows about each file, by hash."""
    c = job["content"]
    kind, shas = c.get("media_type", "none"), files_of(c, job["asset_sha256"])
    files = [{"name": (f"{n:02d}-" if len(shas) > 1 else "") + f"update-{sha[:12]}."
              + EXTENSION.get(media.get(sha, {}).get("mime") or "", "bin"), "sha256": sha, "mime": media.get(sha, {}).get("mime"),
              "bytes": media.get(sha, {}).get("bytes"), "in_library": sha in media} for n, sha in enumerate(shas, 1)]
    rel = release.get("release") or {}
    may_post = bool(release["open"]) and rel.get("state") == "PLACED"
    channel = account.get("display_name") or account.get("handle") or ""
    notes = [] if may_post else [STOP, *(r["message"] for r in release["reasons"])]
    if test_material:
        notes.append("This is development test material. It is never published.")
    return {"job_id": str(job["job_id"]), "channel_name": channel or None, "channel_url": rel.get("channel_url"),
            "text": c.get("text", ""), "characters": len(c.get("text", "")), "text_sha256": text_sha(c.get("text", "")),
            "poll_question": c.get("poll_question"), "poll_options": list(c.get("poll_options") or []), 
            "files": files, "file": files[0] if len(files) == 1 else None, "asset_sha256": job["asset_sha256"], "content_sha256": content_sha256, "approval_id": job["approval_id"] and
            str(job["approval_id"]), "may_post": may_post, "notes": notes, "test_material": test_material,
            "steps": steps(channel=channel, link=rel.get("channel_url"), files=files, poll=kind == "poll", may_post=may_post)}


def load(engine: Any, adapter: Any, p: Any, job_id: str, *, release: dict[str, Any] = CLOSED
         ) -> tuple[dict[str, Any], dict[str, Any]]:
    """(package, job) for a person who may see this job. ``release``: whether a work order is open for it."""
    from brain_nexus.connectors import development_mode as dev
    from brain_nexus.publishing.engine.service import EngineError, _sha

    job = engine.get(p, job_id)
    if job["platform"] != "whatsapp":
        raise EngineError(409, "NOT_A_WHATSAPP_JOB", "this publication job is not a WhatsApp job")
    t = p.scope.tenant_id
    with engine.db.scoped(t, job["brand_id"]) as conn:
        acct = adapter.store.social_account(conn, t, job["account_id"], p)
        m = conn.execute(sql("SELECT sha256, mime_type AS mime, byte_size AS bytes FROM media_assets WHERE tenant_id=:t AND"
                             " brand_id=:b AND sha256 = ANY(:s)"),
                         {"t": t, "b": job["brand_id"], "s": files_of(job["content"], job["asset_sha256"])}).mappings().all()
        test = dev.publication_blocked(conn, t, job["brand_id"], job["asset_sha256"], job["approval_id"])
    return build(job, acct, content_sha256=_sha(job["content"]), media={x["sha256"]: dict(x) for x in m}, release=release,
                 test_material=test), {**job, "tenant_id": t}


def sheet(p: dict[str, Any]) -> str:
    """The operator's instructions as plain text."""
    head = "WHATSAPP UPDATE: INSTRUCTIONS FOR THE CHANNEL ADMINISTRATOR"
    lines = [head, "=" * len(head), "", *p["notes"], *([""] if p["notes"] else []),
             f"Channel: {p['channel_name'] or 'not reported'}", f"Channel link: {p['channel_url'] or 'not released yet'}",
             f"Text: text.txt ({p['characters']} characters)"]
    lines += [f"File: {f['name']}" for f in p["files"]]
    if p["poll_question"]:
        lines += [f"Poll question: {p['poll_question']}", *(f"  - {o}" for o in p["poll_options"])]
    lines += ["", "Steps", *(f"{n}. {s}" for n, s in enumerate(p["steps"], 1)), "", "Fingerprints (for the reviewers)",
              f"Job: {p['job_id']}", f"Approved version: {p['asset_sha256']}", f"Whole update: {p['content_sha256']}",
              f"Text: {p['text_sha256']}", ""]
    return "\n".join(lines)


def archive(p: dict[str, Any], data: dict[str, bytes]) -> bytes:
    """One ZIP: the instructions, the exact text, the files (``data`` by hash) and the facts. Same package, same bytes."""
    files: list[tuple[str, bytes]] = [("1-instructions.txt", sheet(p).encode("utf-8")), ("text.txt", p["text"].encode("utf-8"))]
    files += [(f["name"], data[f["sha256"]]) for f in p["files"]]
    files.append(("package.json", json.dumps(p, ensure_ascii=False, indent=2, sort_keys=True).encode("utf-8")))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name, b in files:
            info = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, b)
    return out.getvalue()


__all__ = ["build", "files_of", "load", "sheet", "archive", "steps", "text_sha", "STOP"]
