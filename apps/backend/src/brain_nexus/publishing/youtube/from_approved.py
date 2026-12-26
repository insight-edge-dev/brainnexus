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
OFF. A release for YouTube, when it is decided on (gap 2 of ``M44_PUBLISHING_GAPS.md``), must ask ``refusal`` again.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import Connection, text

from brain_nexus.agents.central_brain.production_script import description
from brain_nexus.connectors import development_mode as dev
from brain_nexus.core.authz import Principal
from brain_nexus.media import media_status, rights_records
from brain_nexus.media.creative.language import label
from brain_nexus.publishing.engine.service import EngineError, PublishingEngine
from brain_nexus.publishing.platforms import formats
from brain_nexus.publishing.whatsapp import from_approved as piece_of
from brain_nexus.publishing.youtube import files

FORMATS = ("short_video", "long_video")
EXTRA = {"thumbnail_sha256": ("COVER", "cover"), "captions_sha256": ("CAPTIONS", "caption file")}


class Decisions(BaseModel):
    """What the person decides. Everything else about the job is read from the records."""

    model_config = ConfigDict(extra="forbid")
    self_declared_made_for_kids: bool
    contains_synthetic_media: bool
    privacy_status: str = "private"
    publish_at: datetime | None = None
    category_id: str | None = None
    thumbnail_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    captions_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")


def words(p: dict[str, Any]) -> dict[str, Any]:
    """Every word of the job, made from the approved script. Chapter names count only when the script contains them; the first
    chapter is named by the plain label for an introduction otherwise."""
    s, marks = p["script"], p["chapters"]
    if any(t not in p["text"] for _, t in marks[1:]):
        marks = []
    elif marks and marks[0][1] not in p["text"]:
        marks = [(marks[0][0], label(str(s.get("language") or "en"), "intro")), *marks[1:]]
    return {"title": s["title"], "description": description(s, marks), "tags": [], "captions_name": ""}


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
    real = row is not None and row["approver_kind"] == media_status.PUBLICATION_KIND
    if not video and not real:
        return None  # a rehearsal with a file of its own: the approval of that hash is checked by the engine and the gate
    if row is None:
        return "APPROVAL_REQUIRED", "The job names the file of a piece but not its approval."
    p = piece_of.piece(conn, tenant, brand, approval_id)
    if p is None:
        return "SAMPLE_WORDS", "The words of this piece are sample text. Only words written for a real piece can be posted."
    if row["decision"] != "GO" or asset_sha != row["asset_sha256"] or asset_sha != p["sha256"]:
        return "CONTENT_CHANGED", "This is not the approved version of the piece. It must be approved again."
    if p["files"] != [video]:
        return ("CONTENT_CHANGED", "The video is not the finished file that was approved.") if len(p["files"]) == 1 else (
            "NOT_ONE_FILE", f"This piece has {len(p['files'])} finished files. One YouTube video is one file.")
    if any((content.get(k) or type(v)()) != v for k, v in words(p).items()) or (
            extra.get("captions_sha256") and content.get("captions_language") != (p["script"].get("language") or "en")):
        return "CONTENT_CHANGED", "The words of the job are not the approved words of the piece."
    if not content.get("width") or not content.get("duration_seconds"):
        return "FILE_NOT_MEASURED", "The length and size of the video could not be read from its file."
    for key, sha in (("media_sha256", str(video)), *extra.items()):
        code, name = EXTRA.get(key, ("VIDEO", "video"))
        st = media_status.of(conn, tenant, brand, [sha], run_id=None if key == "thumbnail_sha256" else p["run_id"])[sha]
        if st["release"] != "APPROVED_FOR_PUBLICATION" and (real or not st["rehearsed"]):
            return st["code"] or f"{code}_NOT_APPROVED", f"The {name}: {st['reason'] or media_status.WAITING}"
        if real and "youtube" not in rights_records.effective(conn, tenant, brand, sha)["uses"]:
            return "RIGHTS_NOT_CLEARED", f"The rights of the {name} are not cleared for YouTube."
    return None


def plan(engine: PublishingEngine, p: Principal, *, approval_id: str, account_id: str, idempotency_key: str,
         decisions: dict[str, Any], expect: tuple[str, str] | None = None, not_before: datetime | None = None
         ) -> tuple[bool, dict[str, Any]]:
    """``(created, job)``. ``expect``: the approved hash and the format the caller believes in, when it names them."""
    try:
        d = Decisions.model_validate(decisions)
    except ValidationError as e:
        raise EngineError(422, "DECISION_MISSING", "Decide whether the video is made for kids and whether it contains altered or "
                          "synthetic content. Words and facts about the files are not typed.",
                          {"fields": [".".join(str(x) for x in i["loc"]) for i in e.errors()[:10]]}) from None

    def check(conn: Connection, eng: PublishingEngine, tenant: str, brand: str, row: dict[str, Any]) -> dict[str, Any]:
        return piece_of.approved(conn, eng, tenant, brand, row, "YouTube video")

    got, row, version = piece_of.read(engine, p, approval_id=approval_id, account_id=account_id, platform="youtube",
                                      idempotency_key=idempotency_key, channel="YouTube", check=check)
    if expect and expect[0] != got["sha256"]:
        raise EngineError(409, "CONTENT_CHANGED", "This is not the version that was approved. Open the piece again.")
    content = {**d.model_dump(mode="json", exclude_none=True), **words(got), "format": "long_video", "media_sha256": got["files"][0],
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
    return engine.submit(p, idempotency_key=idempotency_key, account_id=account_id, asset_sha256=got["sha256"],
                         fmt=content["format"], content=content, content_version=version, not_before=not_before,
                         approval_id=str(row["approval_id"]))


__all__ = ["Decisions", "FORMATS", "plan", "refusal", "words"]
