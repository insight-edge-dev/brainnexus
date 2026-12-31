"""Native versions (Mission 45, T08): the same piece in the text, format and details of another allowed platform.

``FORMATS`` says what a format needs and which fields it has; the limits are the verified ones of ``publishing.platforms.formats``
(a limit nobody could verify is named as such, never invented). A brand, or one property of it, keeps its own settings per format
in ``delivery_profiles``: they can only be stricter than the platform. A version is made from the words of the finished piece by
fixed rules, without a model; people edit it, and every edit is a new revision. Each revision needs its own approval, bound to its
own passport (``nv-...``). Platforms that are off here stay off: they are listed with the reason and nothing is made for them.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from sqlalchemy import Connection, text

from brain_nexus.core import own_posts
from brain_nexus.core.authz import Principal, property_in_scope
from brain_nexus.core.clients import row
from brain_nexus.core.content_items import FORMAT_LABELS, ContentError
from brain_nexus.core.piece_store import NATIVE_ID, PieceStore, runs_of, uid
from brain_nexus.publishing.platforms import formats, hashtags
from brain_nexus.publishing.platforms.descriptors import DESCRIPTORS, ENABLED


@dataclass(frozen=True)
class Format:
    platform: str
    key: str
    label: str
    fields: tuple[str, ...]
    needs: str | None = None  # picture | video | vertical_video | wide_video | link
    note: str | None = None
    own: bool = False  # a post of its own, never offered for a piece (``core.own_posts``)


NO_API = "The platform offers no way to post this from here: a person posts it by hand."
FORMATS: dict[tuple[str, str], Format] = {(f.platform, f.key): f for f in (
    Format("whatsapp", "text", "WhatsApp update, text only", ("text",), note=NO_API),
    Format("whatsapp", "image", "WhatsApp update with a picture", ("text",), "picture", NO_API),
    Format("whatsapp", "video", "WhatsApp update with a video", ("text",), "video", NO_API),
    Format("whatsapp", "link", "WhatsApp update with a link", ("text",), "link", NO_API),
    Format("whatsapp", "poll", "WhatsApp poll", ("poll_question", "poll_options"), note=NO_API),
    Format("whatsapp", "roundup", "WhatsApp weekly overview", ("text",), note=NO_API, own=True),
    Format("whatsapp", "digest", "WhatsApp update of a day", ("text",), note=NO_API, own=True),
    Format("youtube", "short", "YouTube Short", ("title", "description", "tags"), "vertical_video"),
    Format("youtube", "long_video", "YouTube video", ("title", "description", "tags"), "wide_video"),
    Format("youtube", "community", "YouTube community post", ("text",), note=NO_API),
    Format("youtube", "poll", "YouTube community poll", ("poll_question", "poll_options"), note=NO_API),
    Format("telegram", "text", "Telegram post, text only", ("text",)),
    Format("telegram", "image", "Telegram post with a picture or an album", ("text",), "picture"),
    Format("telegram", "video", "Telegram post with a video", ("text",), "video"),
    Format("facebook", "text", "Facebook post, text only", ("text",)),
    Format("facebook", "image", "Facebook post with pictures", ("text",), "picture"),
    Format("facebook", "reel", "Facebook reel", ("text",), "vertical_video"))}
NEEDS = {"picture": "This piece has no finished picture.", "video": "This piece has no finished video.",
         "vertical_video": "This piece has no upright video of at most 3 minutes. From a long video one can be cut in the tab Languages & Shorts.", "wide_video": "This piece has no wide video.",
         "link": "The piece it leads to is not public yet, so there is no link."}


def format_label(fmt: str) -> str:
    return FORMAT_LABELS.get(fmt) or next((f.label for f in FORMATS.values() if f.key == fmt), fmt or "Piece")


class Settings(BaseModel):
    """What a brand sets for one format. Everything is optional; the platform's own limits always apply as well."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    max_title: int | None = Field(default=None, ge=10, le=100)
    max_text: int | None = Field(default=None, ge=50, le=5000)
    points: str = Field(default="full", pattern=r"^(full|headings)$")
    bold_title: bool = True
    footer: str | None = Field(default=None, max_length=300)
    tags: list[str] = Field(default_factory=list, max_length=15)

    @field_validator("tags")
    @classmethod
    def _tags(cls, v: list[str]) -> list[str]:
        v = hashtags.once(v)
        if any(len(t) > 100 or "<" in t or ">" in t for t in v):
            raise ValueError("a tag is at most 100 characters without < and >")
        return v


class Body(BaseModel):
    """The words of a native version. The files are never typed: they are the finished files of the piece."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    title: str | None = Field(default=None, max_length=300)
    description: str | None = Field(default=None, max_length=10_000)
    text: str | None = Field(default=None, max_length=10_000)
    tags: list[str] = Field(default_factory=list, max_length=30)
    poll_question: str | None = Field(default=None, max_length=500)
    poll_options: list[str] = Field(default_factory=list, max_length=12)


# ---- the words -----------------------------------------------------------------------------------------------------------
def wrong_words(platform: str, w: dict[str, Any]) -> list[str]:
    """Why these words do not fit the platform, one sentence each. Only verified limits are applied."""
    out = []
    if said := next((x for f in ("title", "description", "text") if (x := hashtags.promise(str(w.get(f) or "")))), None):
        out.append(f"“{said[:120]}” says that a hashtag brings reach. No platform says so. Take the sentence out.")
    for f, name in (("title", "The title"), ("description", "The text under the video")):
        lim, v = formats.LIMIT.get((platform, f)), str(w.get(f) or "")
        if lim and lim.value and len(v) > lim.value:
            out.append(f"{name} has {len(v)} characters; at most {lim.value} are allowed.")
        if lim and ("<" in v or ">" in v):
            out.append(f"{name} contains < or >, which is not allowed.")
    if platform == "youtube" and "title" in w and not str(w.get("title") or "").strip() and not w.get("text"):
        out.append("The title is missing.")
    tags = w.get("tags") or []
    lim = formats.LIMIT.get((platform, "tags_total"))
    if tags and lim and lim.value and formats._tags_len(tags) > lim.value:
        out.append(f"The tags are longer than {lim.value} characters together.")
    if w.get("poll_options") is not None and w.get("poll_question") is not None:
        out += own_posts.poll_problems(w, platform)
    return out


def _shown(f: Format, body: dict[str, Any]) -> dict[str, Any]:
    return {k: body.get(k) for k in f.fields}


def most_text(f: Format) -> int | None:
    """The verified length of the words of this format, where the platform names one."""
    x = formats.LIMIT.get((f.platform, "text" if f.needs is None else "caption"))
    return x.value if x else None


def problems(f: Format, body: dict[str, Any], s: Settings) -> list[str]:
    out = wrong_words(f.platform, _shown(f, body))
    if f.platform == "telegram" and formats.units(body.get("text") or "") > (most := most_text(f) or 0):
        out.append(f"The text has {formats.units(body['text'])} characters; Telegram takes at most {most}" + (" under a picture or a video." if f.needs else "."))
    if "text" in f.fields and not body.get("text"):
        out.append("The text is missing.")
    if s.max_title and len(body.get("title") or "") > s.max_title:
        out.append(f"The title is longer than the {s.max_title} characters this brand allows.")
    long = body.get("text") if "text" in f.fields else body.get("description")
    if s.max_text and len(long or "") > s.max_text:
        out.append(f"The text is longer than the {s.max_text} characters this brand allows.")
    return out


def adapt(f: Format, src: dict[str, Any], s: Settings, link_line: str | None) -> dict[str, Any]:
    """The words of the piece in this format. When the text is too long the points become their headings; the notice and the line
    about AI are never shortened, and nothing is cut in the middle: a person then edits what is still too long."""
    points, title = src["points"], src["title"]
    most = min(x for x in (s.max_text, most_text(f), 5000) if x)

    def lines(full: bool) -> list[str]:
        return [f"• {p['heading']}: {p['text']}" if full and p.get("text") else f"• {p['heading']}" for p in points]

    def whole(full: bool, head: str | None) -> str:
        rows = [head, src["hook"], src["key_message"], "\n".join(lines(full)), src["closing"], link_line, s.footer, src["notice"], src["ai"]]
        return "\n\n".join(str(x) for x in rows if x)
    head = (f"*{title}*" if f.platform == "whatsapp" and s.bold_title else title) if "text" in f.fields else None
    if f.key == "short":  # the video itself says the points; under it stand what it is about and the notices
        rows = [src["key_message"] or src["hook"], "\n".join(lines(False)), s.footer, src["notice"], src["ai"]]
        return Body(title=title, description="\n\n".join(str(x) for x in rows if x), tags=s.tags).model_dump()
    full = s.points == "full" and len(whole(True, head)) <= most
    out: dict[str, Any] = {}
    if "text" in f.fields:
        out["text"] = whole(full, head)
    if "description" in f.fields:
        out |= {"title": title, "description": whole(full, None), "tags": s.tags}
    if "poll_question" in f.fields:
        out["poll_question"], out["poll_options"] = own_posts.draft([p["heading"] for p in points], src["language"], f.platform)
    return Body.model_validate(out).model_dump()


def _source(conn: Connection, tenant: str, run: dict[str, Any]) -> dict[str, Any]:
    """The words of the finished piece, by part. A practice run has no parts: its sample text is used and named as sample."""
    from brain_nexus.agents.central_brain.production_script import MADE_WITH_AI
    from brain_nexus.core.content_passport import _obj

    state = (_obj(run["result"]) or {}).get("state") or {}
    s = state.get("script") if isinstance(state.get("script"), dict) else None
    if s:
        language = str(s.get("language") or "en")
        return {"title": s["title"], "hook": s.get("hook"), "key_message": s.get("key_message"), "points": s.get("points") or [],
                "closing": s.get("closing"), "notice": s.get("notice"), "ai": MADE_WITH_AI.get(language, MADE_WITH_AI["en"]),
                "language": language, "sample": False}
    r = conn.execute(text("SELECT result->>'title' AS title, result->>'payload' AS body FROM brain_executions WHERE tenant_id = :t AND"
                          " execution_id::text = :e"), {"t": tenant, "e": str((state.get("run") or {}).get("execution_id") or "")}).mappings().first()
    if r is None or not r["body"]:
        raise ContentError(409, "NO_WORDS", "This piece has no words yet.")
    return {"title": state.get("title") or r["title"] or "Untitled", "hook": None, "key_message": r["body"][:8000], "points": [],
            "closing": None, "notice": None, "ai": None, "language": "en", "sample": True}


def _files(conn: Connection, tenant: str, brand: str, live: Any) -> dict[str, Any]:
    """The finished files of the piece by what they can be used for."""
    part = {c["key"]: c["detail"].get("files") or [] for c in live.components}
    got = {r["sha256"]: r for r in conn.execute(text(
        "SELECT DISTINCT ON (sha256) sha256, mime_type, width, height, duration_ms FROM media_assets WHERE tenant_id = :t AND brand_id = :b"
        " AND sha256 = ANY(:s)"), {"t": tenant, "b": brand, "s": part["media"]}).mappings()}
    video = [s for s in part["media"] if str((got.get(s) or {}).get("mime_type") or "").startswith("video/")]
    size = {s: (got[s]["width"] or 0, got[s]["height"] or 0, (got[s]["duration_ms"] or 0) / 1000) for s in video}
    return {"picture": [s for s in part["media"] if str((got.get(s) or {}).get("mime_type") or "").startswith("image/")] or part["thumbnail"],
            "video": video, "vertical_video": [s for s, (w, h, sec) in size.items() if 0 < w <= h and 0 < sec <= formats.SHORT_S],
            "wide_video": [s for s, (w, h, _) in size.items() if w > h], "thumbnail": part["thumbnail"], "captions": part["captions"]}


def _with_cut(conn: Connection, tenant: str, brand: str, content_id: str, run: dict[str, Any], files: dict[str, Any]) -> dict[str, Any]:
    """The same with the accepted Short that was cut out of this long film: its own upright video, still and captions (C051)."""
    from brain_nexus.core.content_passport import judged
    from brain_nexus.core.derived_versions import accepted_cut

    if files["vertical_video"] or not files["wide_video"] or not (cut := accepted_cut(conn, tenant, brand, content_id, judged(run)["key"])):
        return files
    return {**files, "vertical_video": [cut["video"]], "cut": {"thumbnail": [cut["poster"]], "captions": [cut["srt"], cut["vtt"]]}}


def _use(f: Format, files: dict[str, Any]) -> dict[str, list[str]]:
    """The files a version of this format carries."""
    main = files.get(f.needs or "") or [] if f.needs not in (None, "link") else []
    if f.needs == "vertical_video" and files.get("cut"):
        return {"media": main[:1], **files["cut"]}
    if f.needs in ("video", "vertical_video", "wide_video"):
        return {"media": main[:1], "thumbnail": files["thumbnail"] if f.platform == "youtube" else [],
                "captions": files["captions"] if f.platform == "youtube" else []}
    return {"media": main, "thumbnail": [], "captions": []}


# ---- records on an open connection --------------------------------------------------------------------------------------------
_COLS = ("native_id, revision, brand_id, property_id, content_id, content_version, source_run_id, source_sha256, platform, format, body,"
         " body_sha256, profile_ref, correction_id, withdrawn, note, created_by, created_at")


def profile(conn: Connection, tenant: str, brand: str, prop: str | None, platform: str, fmt: str) -> tuple[Settings, str]:
    """The settings that apply (the property's own, else the brand's, else none) and what they are called."""
    r = conn.execute(text(
        "SELECT property_id, version, settings FROM delivery_profiles WHERE tenant_id = :t AND brand_id = :b AND platform = :p AND format"
        " = :f AND (property_id IS NULL OR property_id = :pr) ORDER BY property_id NULLS LAST, version DESC LIMIT 1"),
        {"t": tenant, "b": brand, "p": platform, "f": fmt, "pr": prop}).mappings().first()
    if r is None:
        return Settings(), "platform"
    return Settings.model_validate(r["settings"]), f"{'property' if r['property_id'] else 'brand'}:v{r['version']}"


def latest(conn: Connection, tenant: str, native_id: Any, revision: int | None = None) -> dict[str, Any] | None:
    r = conn.execute(text(f"SELECT {_COLS} FROM native_versions WHERE tenant_id = :t AND native_id = :n AND (CAST(:r AS integer) IS NULL OR"
                          " revision = :r) ORDER BY revision DESC LIMIT 1"), {"t": tenant, "n": native_id, "r": revision}).mappings().first()
    return dict(r) if r else None


def related_note(link: str) -> str:
    return f"Under a Short a link cannot be clicked. Set its related video by hand: {link}"


def subject(n: dict[str, Any]) -> str:
    return f"native:{n['native_id']}:{n['revision']}"


def title_of(n: dict[str, Any]) -> str:
    """How a person calls this version: where it goes, then its title or its first words."""
    b = n["body"]
    words = b.get("title") or b.get("poll_question") or (b.get("text") or "").strip().split("\n", 1)[0].strip("* ") or "Untitled"
    return f"{FORMATS[(n['platform'], n['format'])].label}: {words}"


def of_subject(conn: Connection, tenant: str, ref: str) -> dict[str, Any] | None:
    _, i, rev = (ref.split(":") + ["", ""])[:3]
    try:
        return latest(conn, tenant, uuid.UUID(i), int(rev))
    except ValueError:
        return None


def passport_of(conn: Connection, tenant: str, ref: str, have: dict[str, Any] | None) -> Any:
    n = of_subject(conn, tenant, ref)
    return live(conn, tenant, n, have) if n else None


def live(conn: Connection, tenant: str, n: dict[str, Any], have: dict[str, Any] | None = None) -> Any:
    """The passport of one revision: its own words and details, the files and the proof of the piece it was made from."""
    from brain_nexus.core import content_passport as CP
    from brain_nexus.core import corrections
    from brain_nexus.media import rights_records

    if own_posts.own(n):
        return own_posts.live(conn, tenant, n)
    f, body, brand = FORMATS[(n["platform"], n["format"])], n["body"], n["brand_id"]
    run = CP.run_of_id(conn, tenant, n["source_run_id"])
    assert run is not None  # the foreign key keeps it
    piece = CP.of_run(conn, tenant, run)
    src = _source(conn, tenant, run)
    use = {k: body.get("files", {}).get(k) or [] for k in ("media", "thumbnail", "captions")}
    part = {c["key"]: c for c in piece.components}
    said = "\n".join(str(body.get(k) or "") for k in ("text", "description"))
    ai = src["ai"] if src["ai"] and src["ai"] in said else None
    link, by_hand = body.get("link"), body.get("related_by_hand")
    rights = {s: rights_records.effective(conn, tenant, brand, s) for s in [*use["media"], *use["thumbnail"]]}
    dest = {"platform": f.platform, "format": f.key, "account_id": None, "channel_id": None}
    words = {k: body.get(k) for k in ("text", "poll_question", "poll_options") if body.get(k)}
    files = {k: f"{len(v)} file{'' if len(v) == 1 else 's'}" if v else "None" for k, v in use.items()}
    parts = [
        CP.component("words", words or None, f"{len(str(body.get('text') or '').split())} words" if body.get("text") else
                     str(body.get("poll_question") or "The words are in the video"), real=not src["sample"], language=src["language"]),
        CP.component("title", body.get("title"), str(body.get("title") or "None")),
        CP.component("description", body.get("description"), f"{len(body['description'])} characters" if body.get("description") else "None"),
        CP.component("metadata", {"tags": body["tags"]} if body.get("tags") else None, ", ".join(body.get("tags") or []) or "None"),
        CP.component("media", use["media"] or None, files["media"], files=use["media"]),
        CP.component("thumbnail", use["thumbnail"] or None, files["thumbnail"], files=use["thumbnail"]),
        CP.component("captions", use["captions"] or None, files["captions"], files=use["captions"]), part["sources"], part["claims"],
        CP.component("rights", {s: [r["status"], r["uses"], sorted(str(x["decision_id"]) for x in r["sources"] if x["decision_id"])]
                                for s, r in rights.items()} or None, CP._rights(rights, f.platform),
                     files=[{"sha256": s, "status": r["status"], "uses": r["uses"], "expires_at": r["expires_at"]} for s, r in rights.items()]),
        CP.component("ai_disclosure", ai, ai or "The text has no note that it was made with AI"),
        CP.component("cta", {"link": link} if link else {"related": by_hand} if by_hand else None, link or (related_note(by_hand) if by_hand else "None"), link=link),
        CP.component("destination", dest, f.label, **dest)]
    out = CP.Live(f"nv-{n['native_id']}", f.platform, f.key, brand, n["property_id"], str(n["source_run_id"]), parts, ended=piece.ended, ended_code=piece.ended_code)
    was = {c["key"]: c for c in piece.checks}
    settings, _ = profile(conn, tenant, brand, n["property_id"], f.platform, f.key)
    made = adapt(f, src, settings, body.get("link_line"))
    edited = any(body.get(k) != made.get(k) for k in ("text", "description", "title", "poll_question", "poll_options"))
    newest = next(iter(runs_of(conn, tenant, brand, n["content_id"])), None)
    checks = []
    facts = was["facts"]
    checks.append(CP.check("facts", "open", "A person changed the words after they were compared with approved knowledge.", *(
        facts["reasons"] if facts["state"] != "pass" else [])) if edited and facts["state"] != "fail" else facts)
    checks.append(CP.check("words", "fail", "The words are sample text of a practice run.") if src["sample"] else CP.check(
        "words", "pass", "The words come from the finished piece."))
    silent_picture = f.needs == "picture" and was["picture"]["reasons"] == [CP.LISTEN]  # only the still is used: nothing to listen to
    checks.append(CP.check("picture", "pass", "This version is text only.") if not use["media"] else CP.check(
        "picture", "pass", "The automatic checks found nothing, and a picture has no voice.") if silent_picture else was["picture"])
    checks.append(CP.check("technical", "fail", NEEDS[f.needs]) if f.needs and f.needs != "link" and not use["media"] else CP.check(
        "technical", "pass", "Every file of this format is there.") if use["media"] else CP.check("technical", "pass", "No file is needed."))
    bad = problems(f, body, settings)
    checks.append(CP.check("platform", "fail", *bad) if bad else CP.check("platform", "pass", "The words keep to the known limits."))
    wrong = []
    if src["ai"] and not ai and "poll_question" not in f.fields:
        wrong.append("The text does not say that the piece was made with AI.")
    silent = f.key == "poll" and bool(src["notice"] or src["ai"])  # a poll has no place for a line of its own: a person decides
    if src["notice"] and src["notice"] not in said and not silent:
        wrong.append("The required notice is missing.")
    if blocked := [s for s, r in rights.items() if f.platform not in r["uses"]]:
        wrong.append(f"The rights of {len(blocked)} file(s) are not cleared for {f.platform.capitalize()}.")
    checks.append(CP.check("rules", "fail", *wrong) if wrong else CP.check("rules", "open", own_posts.NO_ROOM) if silent else CP.check(
        "rules", "pass", "The notices are there and the rights are cleared."))
    stop = ("This version was withdrawn." if n["withdrawn"] else piece.ended if piece.ended else "The piece has a newer version. Make this version again from it."
            if newest and newest["run_id"] != str(n["source_run_id"]) else "A correction is open for this piece." if corrections.open_for(
                conn, tenant, brand, n["content_id"]) or corrections.open_for(conn, tenant, brand, out.content_id) else None)
    again = None if stop else corrections.look_again(conn, tenant, conn.execute(text("SELECT approval_id FROM approvals WHERE tenant_id = :t AND subject_ref = :s"),
                                                                                 {"t": tenant, "s": subject(n)}).scalar())
    look = [x for x in (again, own_posts.LOOK[f.platform] if f.key == "poll" else None) if x]
    checks.append(CP.check("delivery", "fail", stop) if stop else CP.check("delivery", "open", *look) if look else CP.check("delivery", "pass", f.note or "Nothing is in the way."))
    out.checks = checks
    return out


def status(conn: Connection, tenant: str, brand: str, approval_id: Any) -> dict[str, Any] | None:
    """The media status of a native version for ``media_status.of_approval``; ``None``: the approval is not about one."""
    from brain_nexus.core.content_passport import digest, judged, run_of_id
    from brain_nexus.core.compliance_notices import is_draft
    from brain_nexus.media import media_status as MS
    from brain_nexus.media import output_class

    a = conn.execute(text(
        "SELECT subject_ref, asset_sha256, decision, approver_kind, approver_human, approver_id, (expires_at IS NULL OR expires_at > now())"
        " AS live, (SELECT max(s.created_at) FROM approval_signoffs s WHERE s.tenant_id = a.tenant_id AND s.approval_id = a.approval_id AND"
        " s.decision = 'approve' AND s.content_version = a.content_version) AS at FROM approvals a WHERE tenant_id = :t AND brand_id = :b AND"
        " approval_id = CAST(:a AS uuid) AND subject_ref LIKE 'native:%'"), {"t": tenant, "b": brand, "a": str(approval_id)}).mappings().first()
    n = of_subject(conn, tenant, a["subject_ref"]) if a else None
    if a is None or n is None:
        return None
    mine = {**a, "stored": None, "same_words": a["asset_sha256"] == digest({"body": n["body"]})}
    if own_posts.own(n):
        return MS.make(own_posts.origin(n), development_test=output_class.is_test_client(conn, tenant), approval=mine)  # type: ignore[arg-type]
    run = run_of_id(conn, tenant, n["source_run_id"])
    assert run is not None
    state = ((run["result"] or {}).get("state") or {}) if isinstance(run["result"], dict) else {}
    draft, real = is_draft(conn, state), judged(run)["real"]
    files = [s for v in (n["body"].get("files") or {}).values() for s in v]
    found = MS.of(conn, tenant, brand, files) if files else {}
    words = MS.make("REAL_AI_GENERATED" if real else "TEST_FIXTURE", development_test=output_class.is_test_client(conn, tenant), draft=draft,
                    approval=mine)
    return MS.overall([words, *(MS.make(x["origin"], development_test=x["development_test"], draft=draft, approval=mine)
                                for x in found.values())])


def publishable(conn: Connection, tenant: str, brand: str, approval_id: Any) -> dict[str, Any] | None:
    """A native version in the form a publication job is made from (``publishing.whatsapp.from_approved.piece``); ``None``: the approval
    is not about one. Its hash is the one its approval is bound to."""
    import hashlib

    from brain_nexus.core.content_passport import digest, judged, run_of_id

    ref = conn.execute(text("SELECT subject_ref FROM approvals WHERE tenant_id = :t AND brand_id = :b AND approval_id = CAST(:a AS uuid) AND"
                            " subject_ref LIKE 'native:%'"), {"t": tenant, "b": brand, "a": str(approval_id)}).scalar()
    n = of_subject(conn, tenant, ref) if ref else None
    if n is None:
        return None
    if own_posts.own(n):
        return own_posts.for_job(n, digest({"body": n["body"]}))
    run = run_of_id(conn, tenant, n["source_run_id"])
    assert run is not None  # the foreign key keeps it
    src, body = _source(conn, tenant, run), n["body"]
    files = [str(x) for x in (body.get("files") or {}).get("media") or []]
    words = str(body.get("text") or body.get("description") or "")
    sha = hashlib.sha256(words.encode("utf-8")).hexdigest()
    state = (run["result"] or {}).get("state") or {}
    return {"run_id": str(n["source_run_id"]), "text": words, "text_sha256": sha, "post_text": words, "post_sha256": sha, "link_line": None,
            "files": files, "sha256": digest({"body": body}), "text_only": not files, "script": {"language": src["language"]}, "chapters": [],
            "real_words": judged(run)["real"], "by_hand": n["format"] in ("poll", "community"),
            "native": {"platform": n["platform"], "format": n["format"], "title": body.get("title") or "", "description": body.get("description") or "",
                       "tags": body.get("tags") or [], "piece_approval": state.get("approval_id")}}


def end_approvals(conn: Connection, tenant: str, n: dict[str, Any], why: str) -> None:
    """The words an approval was about are gone: a waiting request ends, a given approval is void."""
    from brain_nexus.core import takeover

    for a in conn.execute(text("SELECT approval_id, decision FROM approvals WHERE tenant_id = :t AND subject_ref = :s FOR UPDATE"),
                          {"t": tenant, "s": subject(n)}).mappings().all():
        if a["decision"] == "GO":
            from brain_nexus.core import approval_decision as AD

            have = AD.load(conn, a["approval_id"], lock=True)
            assert have is not None
            AD.void(conn, have, why)
        if a["decision"] in ("GO", "PENDING"):
            takeover.revoke_pending(conn, str(a["approval_id"]), "system:native-version", why)


# ---- what people do ------------------------------------------------------------------------------------------------------------
class NativeVersions(PieceStore):
    def view(self, p: Principal, content_id: str, tenant_id: str | None = None) -> dict[str, Any]:
        it = self.reads(p, content_id, tenant_id)
        with self.db.scoped(it.tid, it.brand) as conn:
            return self._view(conn, p, it)

    def _run(self, conn: Connection, it: Any) -> dict[str, Any] | None:
        from brain_nexus.core.content_passport import run_of_id

        return run_of_id(conn, it.tid, it.runs[-1]) if it.runs[-1] else None

    def _view(self, conn: Connection, p: Principal, it: Any) -> dict[str, Any]:
        from brain_nexus.core import content_passport as CP
        from brain_nexus.core import related_content

        run = self._run(conn, it)
        piece = CP.of_run(conn, it.tid, run) if run else None
        files = _with_cut(conn, it.tid, it.brand, it.cid, run, _files(conn, it.tid, it.brand, piece)) if piece and run else {}
        link = related_content.next_step(conn, it.tid, it.brand, it.cid)["link"]
        why = self.may(p) or it.not_theirs
        out = []
        for i in conn.execute(text("SELECT DISTINCT native_id FROM native_versions WHERE tenant_id = :t AND brand_id = :b AND content_id = :c"),
                              {"t": it.tid, "b": it.brand, "c": it.cid}).scalars().all():
            n = latest(conn, it.tid, i)
            assert n is not None
            out.append(self._one(conn, p, it.tid, n))
        out.sort(key=lambda x: (x["withdrawn"], x["label"]))
        offered = []
        for f in (x for x in FORMATS.values() if not x.own):
            missing = ("This piece is not finished yet." if piece is None else NEEDS["link"] if f.needs == "link" and not link else
                       NEEDS[f.needs] if f.needs and f.needs != "link" and not files.get(f.needs) else None)
            s, ref = profile(conn, it.tid, it.brand, run["property_id"] if run else None, f.platform, f.key)
            offered.append({"platform": f.platform, "format": f.key, "label": f.label, "available": f.platform in ENABLED and missing is None,
                            "reason": None if f.platform in ENABLED and missing is None else missing or DESCRIPTORS[f.platform].reason,
                            "note": f.note, "settings": s.model_dump(), "settings_from": ref,
                            "limits": [{"field": x.field, "value": x.value, "unit": x.unit} for x in formats.LIMITS
                                       if x.platform == f.platform and x.field in (*f.fields, "tags_total", "short_duration")]})
        return {"content_id": it.cid, "versions": out, "formats": offered, "property_id": run["property_id"] if run else None,
                "off": [{"platform": d.platform, "label": d.label} for d in DESCRIPTORS.values() if d.platform not in ENABLED],
                "can_change": why is None, "why_not": why}

    def _one(self, conn: Connection, p: Principal, tid: str, n: dict[str, Any]) -> dict[str, Any]:
        from brain_nexus.core import content_passport as CP
        from brain_nexus.core.approval_decision import why_not_all, why_not_publish

        f = FORMATS[(n["platform"], n["format"])]
        a = conn.execute(text("SELECT approval_id, decision, approver_id, approver_kind, content_version, asset_sha256, author_id FROM approvals"
                              " WHERE tenant_id = :t AND subject_ref = :s"), {"t": tid, "s": subject(n)}).mappings().first()
        have = CP.bound(conn, tid, a["approval_id"], a["content_version"]) if a else None
        now = live(conn, tid, n, have)
        body = n["body"]
        row_of = {**a, "tenant_id": tid, "brand_id": n["brand_id"], "subject_ref": subject(n)} if a else {}
        why = None if a is None else "CLOSED" if a["decision"] != "PENDING" else why_not_all(conn, p, tid, [row_of])[str(a["approval_id"])]
        return {"native_id": f"nv-{n['native_id']}", "revision": n["revision"], "platform": f.platform, "format": f.key, "label": f.label,
                "body": Body(**{k: body[k] for k in Body.model_fields if k in body}).model_dump(), "fields": list(f.fields), "files": body.get("files") or {}, "language": body.get("language"),
                "link": body.get("link"), "note": related_note(body["related_by_hand"]) if body.get("related_by_hand") else f.note, "withdrawn": n["withdrawn"], "created_by": n["created_by"],
                "created_at": row(n)["created_at"], "settings_from": n["profile_ref"], "checks": now.checks, "passport_sha256": now.sha256,
                "changed_after_approval": bool(have and have["passport_sha256"] != now.sha256),
                "approval": {"approval_id": str(a["approval_id"]), "decision": a["decision"], "approver_id": a["approver_id"],
                             "for_publication": a["approver_kind"] == "HUMAN_PUBLICATION", "asset_hash": a["asset_sha256"],
                             "content_version": a["content_version"], "requested_by": a["author_id"],
                             "why_not": why, "why_not_publish": why_not_publish(p, why)} if a else None}

    def make(self, p: Principal, content_id: str, platform: str, fmt: str, language: str | None = None) -> dict[str, Any]:
        """``language``: another language than that of the piece; it needs an accepted translation of exactly this version."""
        it = self.acts(p, content_id)
        f = FORMATS.get((platform, fmt))
        if f is None or f.own or platform not in ENABLED:
            d = DESCRIPTORS.get(platform)
            raise ContentError(409, "PLATFORM_OFF", f"{d.label if d else platform} is switched off here. Nothing is made for it." if
                               platform not in ENABLED else "This format does not exist for the platform.")
        with self.db.scoped(it.tid, it.brand) as conn:
            run = self._run(conn, it)
            if run is None:
                raise ContentError(409, "NOT_FINISHED", "This piece is not finished yet.")
            words = self._translation(conn, it, run, language)
            for i in conn.execute(text("SELECT DISTINCT native_id FROM native_versions WHERE tenant_id = :t AND content_id = :c AND platform ="
                                       " :p AND format = :f"), {"t": it.tid, "c": it.cid, "p": platform, "f": fmt}).scalars().all():
                old = latest(conn, it.tid, i)
                if old and old["body"].get("language") != (language if words else None):
                    continue  # the same format in another language is a version of its own
                if old and not old["withdrawn"] and str(old["source_run_id"]) == str(run["execution_id"]):
                    raise ContentError(409, "VERSION_EXISTS", "This version exists already. Change it below.")
                if old:  # the same version, made again from the newest words
                    self._store(conn, p, it, run, f, native_id=old["native_id"], revision=old["revision"] + 1, words=words)
                    return self._view(conn, p, it)
            self._store(conn, p, it, run, f, native_id=uuid.uuid4(), revision=1, words=words)
            return self._view(conn, p, it)

    @staticmethod
    def _translation(conn: Connection, it: Any, run: dict[str, Any], language: str | None) -> dict[str, Any] | None:
        from brain_nexus.core import derived_versions as DV
        from brain_nexus.core.content_passport import judged

        src = _source(conn, it.tid, run)
        if language in (None, src["language"]):
            return None
        t = DV.accepted_translation(conn, it.tid, it.brand, it.cid, str(language), judged(run)["key"])
        if t is None:
            raise ContentError(409, "TRANSLATION_MISSING", "There is no accepted translation of this version in that language.")
        return DV.translated(src, t["body"]["words"], str(language))

    def _store(self, conn: Connection, p: Principal, it: Any, run: dict[str, Any], f: Format, *, native_id: uuid.UUID, revision: int,
               body: dict[str, Any] | None = None, withdrawn: bool = False, note: str | None = None,
               words: dict[str, Any] | None = None) -> None:
        """One revision. ``body``: what a person wrote; ``None``: made from the words of the piece, or from
        ``words``, its accepted translation."""
        from brain_nexus.core import content_passport as CP
        from brain_nexus.core import corrections, related_content

        piece = CP.of_run(conn, it.tid, run)
        s, ref = profile(conn, it.tid, it.brand, run["property_id"], f.platform, f.key)
        src = words or _source(conn, it.tid, run)
        step = related_content.next_step(conn, it.tid, it.brand, it.cid)
        line = related_content.link_line(step["kind"], step["link"], src["language"])
        use = _use(f, _with_cut(conn, it.tid, it.brand, it.cid, run, _files(conn, it.tid, it.brand, piece)))
        if body is None:
            if f.needs == "link" and not line:
                raise ContentError(409, "FORMAT_NOT_POSSIBLE", NEEDS["link"])
            if f.needs and f.needs != "link" and not use["media"]:
                raise ContentError(409, "FORMAT_NOT_POSSIBLE", NEEDS[f.needs])
            related = {"related_by_hand": step["link"]} if f.key == "short" and step["link"] else {}
            line = None if f.key == "short" else line  # no clickable link under a Short
            body = {**adapt(f, src, s, line), "link": step["link"] if line else None, "link_line": line, "files": use, **related, **({"language": words["language"]} if words else {})}
        c = corrections.open_for(conn, it.tid, it.brand, it.cid) or corrections.open_for(conn, it.tid, it.brand, f"nv-{native_id}")
        conn.execute(text(
            "INSERT INTO native_versions (native_id, revision, tenant_id, brand_id, property_id, content_id, content_version, source_run_id,"
            " source_sha256, platform, format, body, body_sha256, profile_ref, correction_id, withdrawn, note, created_by) VALUES (:n, :r, :t,"
            " :b, :pr, :c, :v, :run, :s, :p, :f, CAST(:bo AS jsonb), :bs, :ref, :co, :w, :no, :by)"),
            {"n": native_id, "r": revision, "t": it.tid, "b": it.brand, "pr": run["property_id"], "c": it.cid, "v": it.version,
             "run": run["execution_id"], "s": CP.piece_key(piece), "p": f.platform, "f": f.key, "bo": json.dumps(body, ensure_ascii=False),
             "bs": CP.digest(body), "ref": ref, "co": c["correction_id"] if c else None, "w": withdrawn, "no": note, "by": p.actor_id})
        self.audit(conn, p, it.tid, it.brand, "content.native_version", f"nv-{native_id}",
                   {"content_id": it.cid, "platform": f.platform, "format": f.key, "revision": revision, "withdrawn": withdrawn})

    def _have(self, conn: Connection, it: Any, native_id: str) -> dict[str, Any]:
        m = NATIVE_ID.match(native_id)
        n = latest(conn, it.tid, uid(m.group(1) if m else "", "version"))
        if n is None or n["content_id"] != it.cid:
            raise ContentError(404, "NOT_FOUND", "this version was not found")
        return n

    def edit(self, p: Principal, content_id: str, native_id: str, revision: int, body: dict[str, Any]) -> dict[str, Any]:
        it = self.acts(p, content_id)
        with self.db.scoped(it.tid, it.brand) as conn:
            n = self._have(conn, it, native_id)
            f = FORMATS[(n["platform"], n["format"])]
            if n["revision"] != revision:
                raise ContentError(409, "VERSION_CHANGED", "Somebody changed this version. Open it again.")
            if n["withdrawn"]:
                raise ContentError(409, "WITHDRAWN", "This version was withdrawn. Make it again.")
            new = {**n["body"], **{k: body[k] for k in f.fields if k in body}}
            new |= {k: hashtags.without_repeats(new[k]) for k in ("text", "description") if k in body and new.get(k)}
            new |= {"tags": hashtags.once(new["tags"])} if new.get("tags") else {}
            if new == n["body"]:
                raise ContentError(409, "NOTHING_CHANGED", "Nothing changed.")
            if bad := problems(f, new, profile(conn, it.tid, it.brand, n["property_id"], f.platform, f.key)[0]):
                raise ContentError(422, "DOES_NOT_FIT", " ".join(bad))
            if new.get("link_line") and all(new["link_line"] not in str(new.get(k) or "") for k in ("text", "description")):
                new |= {"link": None, "link_line": None}  # the person took the link out
            from brain_nexus.core.content_passport import run_of_id

            run = run_of_id(conn, it.tid, n["source_run_id"])
            assert run is not None
            end_approvals(conn, it.tid, n, "CONTENT_CHANGED: a new revision of this version was written")
            self._store(conn, p, it, run, f, native_id=n["native_id"], revision=revision + 1, body=new)
            return self._view(conn, p, it)

    def withdraw(self, p: Principal, content_id: str, native_id: str, revision: int, note: str) -> dict[str, Any]:
        it = self.acts(p, content_id)
        with self.db.scoped(it.tid, it.brand) as conn:
            n = self._have(conn, it, native_id)
            if n["revision"] != revision or n["withdrawn"]:
                raise ContentError(409, "VERSION_CHANGED", "Somebody changed this version. Open it again.")
            from brain_nexus.core.content_passport import run_of_id

            run = run_of_id(conn, it.tid, n["source_run_id"])
            assert run is not None
            end_approvals(conn, it.tid, n, f"WITHDRAWN: {note}")
            self._store(conn, p, it, run, FORMATS[(n["platform"], n["format"])], native_id=n["native_id"], revision=revision + 1,
                        body=n["body"], withdrawn=True, note=note.strip())
            return self._view(conn, p, it)

    def ask(self, p: Principal, content_id: str, native_id: str, revision: int) -> dict[str, Any]:
        """Ask for an approval of exactly this revision. Another person decides it with the ordinary decision."""
        from brain_nexus.core.content_passport import digest

        it = self.acts(p, content_id)
        with self.db.scoped(it.tid, it.brand) as conn:
            n = self._have(conn, it, native_id)
            if n["revision"] != revision or n["withdrawn"]:
                raise ContentError(409, "VERSION_CHANGED", "Somebody changed this version. Open it again.")
            made = conn.execute(text(
                "INSERT INTO approvals (approval_id, tenant_id, brand_id, property_id, subject_ref, asset_sha256, author_id, risk_class,"
                " level, decision, source, synthetic) SELECT :a, a.tenant_id, a.brand_id, a.property_id, :s, :h, :by, a.risk_class, a.level,"
                " 'PENDING', a.source, a.synthetic FROM approvals a JOIN brain_executions e ON e.tenant_id = a.tenant_id AND"
                " e.result->'state'->>'approval_id' = a.approval_id::text WHERE a.tenant_id = :t AND e.execution_id = :e ON CONFLICT DO NOTHING"),
                {"a": uuid.uuid5(uuid.NAMESPACE_URL, f"bn:{it.tid}:{subject(n)}"), "s": subject(n), "h": digest({"body": n["body"]}),
                 "by": n["created_by"], "t": it.tid, "e": n["source_run_id"]}).rowcount
            if not made:
                raise ContentError(409, "ALREADY_ASKED", "An approval was asked for already." if conn.execute(text(
                    "SELECT 1 FROM approvals WHERE tenant_id = :t AND subject_ref = :s"), {"t": it.tid, "s": subject(n)}).first() else
                    "The piece itself has no approval request yet.")
            self.audit(conn, p, it.tid, it.brand, "content.native_approval_asked", native_id, {"revision": revision})
            return self._view(conn, p, it)

    def set_profile(self, p: Principal, content_id: str, platform: str, fmt: str, settings: dict[str, Any], *, whole_brand: bool,
                    note: str | None) -> dict[str, Any]:
        """New settings for a format, for the property of this piece or for the whole brand. Versions made earlier stay as they are."""
        it = self.acts(p, content_id)
        if (platform, fmt) not in FORMATS or platform not in ENABLED:
            raise ContentError(409, "PLATFORM_OFF", "This platform is switched off here.")
        try:
            s = Settings.model_validate(settings)
        except ValidationError as e:
            raise ContentError(422, "VALIDATION_FAILED", "These settings are not possible: " + "; ".join(
                f"{'.'.join(str(x) for x in i['loc'])}: {i['msg']}" for i in e.errors()[:5])) from None
        with self.db.scoped(it.tid, it.brand) as conn:
            run = self._run(conn, it)
            prop = None if whole_brand else (run or {}).get("property_id")
            if not property_in_scope(p, prop):
                raise ContentError(403, "SCOPE_DENIED", "These settings do not belong to your property alone. Somebody who works for the whole brand changes them.")
            conn.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"), {"k": f"profile:{it.tid}:{it.brand}:{platform}:{fmt}"})
            version = conn.execute(text("SELECT coalesce(max(version), 0) + 1 FROM delivery_profiles WHERE tenant_id = :t AND brand_id = :b AND"
                                        " platform = :p AND format = :f AND property_id IS NOT DISTINCT FROM :pr"),
                                   {"t": it.tid, "b": it.brand, "p": platform, "f": fmt, "pr": prop}).scalar_one()
            conn.execute(text(
                "INSERT INTO delivery_profiles (profile_id, tenant_id, brand_id, property_id, platform, format, version, settings, note,"
                " created_by) VALUES (:i, :t, :b, :pr, :p, :f, :v, CAST(:s AS jsonb), :n, :by)"),
                {"i": uuid.uuid4(), "t": it.tid, "b": it.brand, "pr": prop, "p": platform, "f": fmt, "v": version,
                 "s": json.dumps(s.model_dump(), ensure_ascii=False), "n": note, "by": p.actor_id})
            self.audit(conn, p, it.tid, it.brand, "content.delivery_profile", f"{platform}/{fmt}", {"version": version, "property_id": prop})
            return self._view(conn, p, it)


__all__ = ["Body", "FORMATS", "NativeVersions", "Settings", "adapt", "end_approvals", "format_label", "live", "passport_of", "publishable", "wrong_words"]
