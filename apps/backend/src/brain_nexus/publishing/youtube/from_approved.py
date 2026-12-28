"""From a piece a person approved for publication to its YouTube job (Mission 44; PROPOSED, beyond RC4).

The approval covers the words of the script and the finished files with one hash (``production_script.piece_sha``). The job
keeps that hash and names the video in ``media_sha256``; title and description are made from the approved script. A person
only adds what must be decided: made for kids, altered or synthetic content, visibility, category, cover, caption track.

``refusal`` is the proof that a job sends exactly the approved words and files. The engine asks it when a job is made and,
with everything else, right before each request of a delivery. For a piece, and for every approval for publication, it also
asks for the cover and the captions what it asks for the video: test material, approval and, for a publication, the rights for
YouTube. The approval's hash itself names the video. The captions must be a file of the approved run, the cover a file of an
approved piece of the brand, stored before the decision (``media_status``).

Making the job publishes nothing: a job with an approval for publication waits (``WAITS_FOR_RELEASE``) and live publishing is
OFF. The release by hand (``manual_release``, closed by default) asks ``refusal`` again at every step.

Mission 45: ``preview`` shows exactly what a job would hold, with a fingerprint; ``plan`` makes the job only while that is still
true. Paid promotion is a decision of the person: YouTube no longer reads silence as "no".
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import Connection, text

from brain_nexus.agents.central_brain.production_script import description
from brain_nexus.connectors import development_mode as dev
from brain_nexus.core.authz import Principal, is_client
from brain_nexus.media import media_status, rights_records
from brain_nexus.media.creative.language import label
from brain_nexus.publishing.engine.service import EngineError, PublishingEngine, _sha
from brain_nexus.publishing import routine
from brain_nexus.publishing.platforms import formats
from brain_nexus.publishing.whatsapp import from_approved as piece_of
from brain_nexus.publishing.youtube import files

FORMATS = ("short_video", "long_video")
SUBTITLES = ("application/x-subrip", "text/vtt")
WARNING = {  # what a warning of the format check means for the person
    "COVER_MISSING": "No cover is chosen. YouTube then picks a frame of the video.",
    "COVER_SHAPE": "The cover does not have the shape of the video. YouTube may cut it.",
    "COVER_SMALL": "The cover is small. YouTube recommends at least 640 pixels width.",
    "WILL_BE_A_SHORT": "YouTube shows this video as a Short."}
EXTRA = {"thumbnail_sha256": ("COVER", "cover"), "captions_sha256": ("CAPTIONS", "caption file")}


class Decisions(BaseModel):
    """What the person decides. Everything else about the job is read from the records."""

    model_config = ConfigDict(extra="forbid")
    self_declared_made_for_kids: bool
    contains_synthetic_media: bool
    paid_promotion: bool
    privacy_status: str = "private"
    publish_at: datetime | None = None
    category_id: str | None = None
    thumbnail_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    captions_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")


def words(p: dict[str, Any]) -> dict[str, Any]:
    """Every word of the job, made from the approved script. Chapter names count only when the script contains them; the first
    chapter is named by the plain label for an introduction otherwise."""
    if p.get("native"):  # its own approved words for YouTube
        return {k: p["native"][k] for k in ("title", "description", "tags")} | {"captions_name": ""}
    s, marks = p["script"], p["chapters"]
    if any(t not in p["text"] for _, t in marks[1:]):
        marks = []
    elif marks and marks[0][1] not in p["text"]:
        marks = [(marks[0][0], label(str(s.get("language") or "en"), "intro")), *marks[1:]]
    link = p.get("link_line")  # Mission 45: the link of the approved passport (``related_content``)
    return {"title": s["title"], "description": description(s, marks) + (f"\n\n{link}" if link else ""), "tags": [], "captions_name": ""}


def refusal(conn: Connection, tenant: str, brand: str, approval_id: Any, asset_sha: str, content: dict[str, Any]
            ) -> tuple[str, str] | None:
    """Why this job may not send its words or one of its files: (code, sentence for a person); ``None``: it may."""
    video = content.get("media_sha256")
    extra = {k: str(content[k]) for k in EXTRA if content.get(k)}
    for sha in [x for x in (video, *extra.values()) if x]:  # the gate asks this for the job's own hash
        if dev.is_test_output(conn, tenant, brand, sha):
            return dev.OUTPUT_CODE, "One of the files is a development test. Such files are never published."
    row = conn.execute(text("SELECT asset_sha256, approver_kind, decision FROM approvals WHERE approval_id=:a AND tenant_id=:t"
                            " AND brand_id=:b"), {"a": approval_id, "t": tenant, "b": brand}).mappings().first()
    free = row is not None and row["decision"] == "PENDING" and routine.covered(conn, approval_id, asset_sha)  # Mission 47
    real = free or row is not None and row["approver_kind"] == media_status.PUBLICATION_KIND
    if not video and not real:
        return None  # a rehearsal with a file of its own: the approval of that hash is checked by the engine and the gate
    if row is None:
        return "APPROVAL_REQUIRED", "The job names the file of a piece but not its approval."
    p = piece_of.piece(conn, tenant, brand, approval_id)
    if p is None:
        return "SAMPLE_WORDS", "The words of this piece are sample text. Only words written for a real piece can be posted."
    lang = p["script"].get("language") or "en"
    if (row["decision"] != "GO" and not free) or asset_sha != row["asset_sha256"] or asset_sha != p["sha256"]:
        return "CONTENT_CHANGED", "This is not the approved version of the piece. It must be approved again."
    if p["files"] != [video]:
        return ("CONTENT_CHANGED", "The video is not the finished file that was approved.") if len(p["files"]) == 1 else (
            "NOT_ONE_FILE", f"This piece has {len(p['files'])} finished files. One YouTube video is one file.")
    if any((content.get(k) or type(v)()) != v for k, v in words(p).items()) or content.get("language") not in (None, lang) or (
            extra.get("captions_sha256") and content.get("captions_language") != lang):
        return "CONTENT_CHANGED", "The words of the job are not the approved words of the piece."
    if not content.get("width") or not content.get("duration_seconds"):
        return "FILE_NOT_MEASURED", "The length and size of the video could not be read from its file."
    native = media_status.of_approval(conn, tenant, brand, approval_id) if p.get("native") else None
    if p.get("native") and p["native"]["platform"] != "youtube":
        return "OTHER_PLATFORM", "This version was made for another platform than YouTube."
    for key, sha in (("media_sha256", str(video)), *extra.items()):
        code, name = EXTRA.get(key, ("VIDEO", "video"))
        st = native if native and key != "thumbnail_sha256" else media_status.of(
            conn, tenant, brand, [sha], run_id=None if key == "thumbnail_sha256" else p["run_id"])[sha]
        if free and key != "thumbnail_sha256" and st["code"] is None:
            pass  # its own files: only the decision of a person is missing, and an authorization takes its place
        elif st["release"] != "APPROVED_FOR_PUBLICATION" and (real or not st["rehearsed"]):
            return st["code"] or f"{code}_NOT_APPROVED", f"The {name}: {st['reason'] or media_status.WAITING}"
        if real and "youtube" not in rights_records.effective(conn, tenant, brand, sha)["uses"]:
            return "RIGHTS_NOT_CLEARED", f"The rights of the {name} are not cleared for YouTube."
    return None


def _ready(engine: PublishingEngine, p: Principal, *, approval_id: str, account_id: str, idempotency_key: str,
           decisions: dict[str, Any], expect: tuple[str, str] | None = None, by_routine: bool = False) -> tuple[dict[str, Any], dict[str, Any], int]:
    """``(content, approval, earlier jobs)`` of the job these decisions make; every refusal happens here."""
    try:
        d = Decisions.model_validate(decisions)
    except ValidationError as e:
        raise EngineError(422, "DECISION_MISSING", "Decide whether the video is made for kids, whether it contains altered or "
                          "synthetic content and whether it contains paid promotion. Words and facts about the files are not typed.",
                          {"fields": [".".join(str(x) for x in i["loc"]) for i in e.errors()[:10]]}) from None

    def check(conn: Connection, eng: PublishingEngine, tenant: str, brand: str, row: dict[str, Any]) -> dict[str, Any]:
        return piece_of.approved(conn, eng, tenant, brand, row, one_file="YouTube video")

    got, row, again = piece_of.read(engine, p, approval_id=approval_id, account_id=account_id, platform="youtube",
                                      idempotency_key=idempotency_key, channel="YouTube", check=check, routine_piece=by_routine)
    if expect and expect[0] != got["sha256"]:
        raise EngineError(409, "CONTENT_CHANGED", "This is not the version that was approved. Open the piece again.")
    content = {**d.model_dump(mode="json", exclude_none=True), **words(got), "format": "long_video", "media_sha256": got["files"][0],
               "language": got["script"].get("language") or "en",
               **({"captions_language": got["script"].get("language") or "en"} if d.captions_sha256 else {})}
    content = engine.adapter("youtube").measured(p.scope.tenant_id, row["brand_id"], content, got["sha256"])  # type: ignore[attr-defined]
    if not all(content.get(k) for k in files.VIDEO):
        raise EngineError(409, "FILE_NOT_MEASURED", "The finished file is not a video whose length and size can be read.")
    try:
        content["format"] = "short_video" if formats.is_short(formats.YouTubeMetadata.model_validate(content)) else "long_video"
    except ValidationError:
        raise EngineError(422, "DECISION_MISSING", "One of the decisions is not possible on YouTube.") from None
    if expect and expect[1] != content["format"]:
        raise EngineError(409, "WRONG_FORMAT", "YouTube shows this file as a Short." if content["format"] == "short_video"
                          else "This file is too long or too wide for a Short.")
    return content, row, again


def plan(engine: PublishingEngine, p: Principal, *, approval_id: str, account_id: str, idempotency_key: str,
         decisions: dict[str, Any], expect: tuple[str, str] | None = None, not_before: datetime | None = None,
         seen: str | None = None, by_routine: bool = False, only_format: str | None = None) -> tuple[bool, dict[str, Any]]:
    """``(created, job)``. ``expect``: the approved hash and the format the caller believes in, when it names them. ``seen``:
    the fingerprint of the preview the person agreed to. ``by_routine``: the worker plans a piece that a standing authorization
    covers (``publishing.routine``), and only in the format it names."""
    content, row, again = _ready(engine, p, approval_id=approval_id, account_id=account_id, idempotency_key=idempotency_key,
                                   decisions=decisions, expect=expect, by_routine=by_routine)
    if only_format is not None and content["format"] != only_format:
        raise EngineError(409, "WRONG_FORMAT", "The standing authorization names another format.")
    if seen is not None and seen != _sha(content):
        raise EngineError(409, "PREVIEW_CHANGED", "This is no longer what the preview showed. Look at the preview again.")
    return piece_of.submit(engine, p, row, idempotency_key=idempotency_key, account_id=account_id, asset_sha256=row["asset_sha256"],
                           fmt=content["format"], content=content, not_before=not_before, again=again)


def preview(engine: PublishingEngine, p: Principal, *, approval_id: str, account_id: str, decisions: dict[str, Any],
            not_before: datetime | None = None) -> dict[str, Any]:
    """Exactly what a job with these decisions would send, or the same refusal. Makes nothing."""
    from brain_nexus.publishing.youtube import package

    content, row, _ = _ready(engine, p, approval_id=approval_id, account_id=account_id, idempotency_key="", decisions=decisions)
    checked = engine.prepare(p, account_id=account_id, asset_sha256=row["asset_sha256"], fmt=content["format"], content=content,
                             not_before=not_before, approval_id=str(row["approval_id"]))
    with engine.db.scoped(p.scope.tenant_id, row["brand_id"]) as conn:
        shown = package.shown(conn, p.scope.tenant_id, row["brand_id"], account_id, checked.content)
    return {**shown, "approval_id": str(row["approval_id"]), "account_id": account_id, "asset_sha256": row["asset_sha256"],
            "content_sha256": _sha(content), "planned_at": checked.not_before,
            "warnings": [WARNING.get(i.code, i.message) for i in checked.issues if i.severity == "warning"]}


def choices(engine: PublishingEngine, p: Principal, approval_id: str) -> dict[str, Any]:
    """The covers and caption files a person can choose for this piece: only files that ``refusal`` would accept."""
    t = p.scope.tenant_id
    with engine.db.scoped(t) as conn:
        row = conn.execute(text("SELECT brand_id FROM approvals WHERE tenant_id=:t AND approval_id::text=:a"),
                           {"t": t, "a": approval_id}).first()
        if is_client(p) or row is None or p.scope.brand_id not in (None, row[0]):
            raise EngineError(404, "APPROVAL_NOT_FOUND", "This piece was not found.")
        brand = row[0]
        conn.execute(text("SELECT set_config('app.brand_id', :b, true)"), {"b": brand})
        got = piece_of.piece(conn, t, brand, approval_id)
        if got is None:
            return {"language": None, "covers": [], "captions": []}
        rows = conn.execute(text(
            "SELECT DISTINCT ON (m.sha256) m.sha256, m.mime_type, m.width, m.height, e.execution_id::text = :r AS own,"
            " e.result #>> '{state,script,title}' AS title, e.created_at FROM brain_executions e"
            " JOIN approvals a ON a.tenant_id=e.tenant_id AND a.brand_id=e.brand_id AND a.approval_id::text ="
            "  e.result->'state'->>'approval_id' AND a.approver_kind=:k AND a.decision='GO'"
            " CROSS JOIN LATERAL (SELECT jsonb_path_query(e.result, '$.stages[*].media[*].asset_sha256') #>> '{}' AS sha"
            "  UNION SELECT jsonb_path_query(e.result, '$.state.package.files[*].sha256') #>> '{}') f"
            " JOIN media_assets m ON m.tenant_id=e.tenant_id AND m.brand_id=e.brand_id AND m.sha256=f.sha"
            " WHERE e.tenant_id=:t AND e.brand_id=:b AND e.objective->>'kind'='production_run_b9c'"
            " AND (m.mime_type = ANY(:img) OR (e.execution_id::text = :r AND m.mime_type = ANY(:sub)))"
            " ORDER BY m.sha256, (e.execution_id::text = :r) DESC, e.created_at DESC"),
            {"r": got["run_id"], "k": media_status.PUBLICATION_KIND, "t": t, "b": brand, "img": list(files.COVER_MIME),
             "sub": list(SUBTITLES)}).mappings().all()
        rows = sorted(rows, key=lambda r: (not r["own"], -r["created_at"].timestamp()))[:200]
        ok = media_status.of(conn, t, brand, [r["sha256"] for r in rows])
        good = [r for r in rows if ok[r["sha256"]]["release"] == "APPROVED_FOR_PUBLICATION"
                and "youtube" in rights_records.effective(conn, t, brand, r["sha256"])["uses"]][:40]
    return {"language": got["script"].get("language") or "en",
            "covers": [{"sha256": r["sha256"], "width": r["width"], "height": r["height"], "title": r["title"],
                        "of_this_piece": r["own"]} for r in good if r["mime_type"] in files.COVER_MIME],
            "captions": [{"sha256": r["sha256"], "mime_type": r["mime_type"]} for r in good if r["mime_type"] in SUBTITLES]}


__all__ = ["Decisions", "FORMATS", "choices", "plan", "preview", "refusal", "words"]
