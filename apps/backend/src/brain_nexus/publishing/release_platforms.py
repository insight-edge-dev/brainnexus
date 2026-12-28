"""What differs between the platforms of a release by hand (Mission 44 WhatsApp, Mission 45 YouTube; PROPOSED).

``manual_release`` keeps the steps, the people and the record. A path here answers for its platform: which channel link
counts, whether this exact item may go out, which link proves the post, and which package the person gets. None sends.
"""

from __future__ import annotations

import re
from typing import Any, Protocol

from sqlalchemy import Connection, text

from brain_nexus.media import media_status, rights_records
from brain_nexus.publishing.whatsapp import from_approved
from brain_nexus.publishing.whatsapp import package as WP
from brain_nexus.publishing.youtube import from_approved as yt_approved
from brain_nexus.publishing.youtube import package as YP


class ReleaseError(Exception):
    def __init__(self, status: int, code: str, message: str, details: dict[str, Any] | None = None):
        super().__init__(message)
        self.status, self.code, self.message, self.details = status, code, message, details


class ReleasePath(Protocol):
    platform: str

    def channel(self, conn: Connection, job: dict[str, Any], url: str) -> str: ...
    def check(self, conn: Connection, job: dict[str, Any], way: str = "by_hand") -> None: ...
    def placement(self, conn: Connection, r: dict[str, Any], url: str, visibility: str | None
                  ) -> tuple[str, str, dict[str, Any]]: ...
    def ledger(self, conn: Connection, ctx: Any, state: str, code: str, detail: dict[str, Any], ref: str | None = None) -> None: ...
    def package(self, engine: Any, p: Any, job_id: str, release: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]: ...


class WhatsAppPath:
    platform = "whatsapp"
    CHANNEL = re.compile(r"https://(?:www\.)?whatsapp\.com/channel/[A-Za-z0-9]{10,64}")

    def __init__(self, adapter: Any):
        self.adapter = adapter

    def channel(self, conn: Connection, job: dict[str, Any], url: str) -> str:
        if not self.CHANNEL.fullmatch(url):
            raise ReleaseError(422, "CHANNEL_URL_INVALID", "give the link of the channel: https://whatsapp.com/channel/…")
        return url

    def check(self, conn: Connection, job: dict[str, Any], way: str = "by_hand") -> None:
        if (k := self.adapter.store.killed(conn, job["tenant_id"], job["account_id"])):
            raise ReleaseError(409, "ACCOUNT_KILL_SWITCH", f"a kill switch is on ({k})")
        self._material(conn, job)
        self._source(conn, job)

    @staticmethod
    def _material(conn: Connection, job: dict[str, Any]) -> None:
        """The exact text, or files the library knows as real. Never the sandbox's own or test material."""
        c, sha = job["content"], job["asset_sha256"]
        files, words = WP.files_of(c, sha), WP.text_sha(c.get("text", ""))
        if c.get("media_type") == "poll":
            raise ReleaseError(409, "ASSET_HASH_MISMATCH", "no approval covers the question and options of a poll")
        if (not files and sha != words) or files not in ([], [sha]):
            # a production piece: its approval covers the words and every file, in the order of the piece
            if (bad := from_approved.refusal(conn, job["tenant_id"], job["brand_id"], job["approval_id"], words, files)):
                code = "ASSET_HASH_MISMATCH" if bad[0] == "SAMPLE_WORDS" and not files else bad[0]
                raise ReleaseError(409, code, bad[1])
        for sha in files:
            got = media_status.of(conn, job["tenant_id"], job["brand_id"], [sha])[sha]
            if got["development_test"]:
                raise ReleaseError(409, "DEVELOPMENT_TEST_OUTPUT", "a development test file is never published")
            own = conn.execute(text("SELECT synthetic FROM media_assets WHERE tenant_id=:t AND brand_id=:b AND sha256=:s"),
                               {"t": job["tenant_id"], "b": job["brand_id"], "s": sha}).scalars().all()
            if got["origin"] in ("TEST_FIXTURE", "UNKNOWN") or not own or any(own):
                raise ReleaseError(409, "SYNTHETIC_ITEM", "this file is sandbox material or not in the media library")
            rights = rights_records.effective(conn, job["tenant_id"], job["brand_id"], sha)
            if "whatsapp" not in rights["uses"]:
                raise ReleaseError(409, "RIGHTS_NOT_CLEARED", "the rights of this file are not cleared for WhatsApp",
                                   {"reasons": rights["reasons"]})

    @staticmethod
    def _source(conn: Connection, job: dict[str, Any]) -> None:
        """The run that wrote the text must have used a real provider and no practice answer. The words of a real production
        run are those of its script; the simulated draft it was opened with is no part of them."""
        p = from_approved.piece(conn, job["tenant_id"], job["brand_id"], job["approval_id"])
        if p is not None and p["sha256"] == job["asset_sha256"]:
            return
        rows = conn.execute(text(
            "SELECT jsonb_path_exists(result, '$.**.answer_source ? (@ == \"provider\")') AS made,"
            " jsonb_path_exists(result, '$.**.answer_source ? (@ like_regex \"^mock\")') AS mock FROM brain_executions"
            " WHERE tenant_id=:t AND brand_id=:b AND (approval_id = CAST(:a AS uuid) OR result->'state'->>'approval_id' ="
            " CAST(:a AS text) OR result->'state'->'w16'->>'approval_id' = CAST(:a AS text))"),
            {"t": job["tenant_id"], "b": job["brand_id"], "a": str(job["approval_id"])}).all()
        if not rows or not any(r[0] for r in rows) or any(r[1] for r in rows):
            raise ReleaseError(409, "SYNTHETIC_ITEM", "the text of this update was not written by a real provider run")

    def placement(self, conn: Connection, r: dict[str, Any], url: str, visibility: str | None) -> tuple[str, str, dict[str, Any]]:
        if not re.fullmatch(re.escape(r["channel_url"]) + r"/[0-9]{1,12}", url):
            raise ReleaseError(422, "PLACEMENT_URL_INVALID", "give the link of the update itself: it starts with the link"
                               " of the released channel and ends with a number")
        return url, url, {"delivery_ref": f"whatsapp-manual:{url}", "verified": "LINK_OF_RELEASED_CHANNEL"}

    def ledger(self, conn: Connection, ctx: Any, state: str, code: str, detail: dict[str, Any], ref: str | None = None) -> None:
        self.adapter._ledger(conn, ctx, path="manual", state=state, code=code, message_id=ref, detail=detail, synthetic=False)

    def package(self, engine: Any, p: Any, job_id: str, release: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
        return WP.load(engine, self.adapter, p, job_id, release=release)


class YouTubePath:
    """A person uploads the released video as private in YouTube Studio and records its link. The link is checked by its
    form and against everything recorded before; that the video is on the channel is the word of the person who posted."""

    platform = "youtube"
    CHANNEL = re.compile(r"https://(?:(?:www|m)\.)?youtube\.com/channel/(UC[A-Za-z0-9_-]{22})/?"
                         r"|https://studio\.youtube\.com/channel/(UC[A-Za-z0-9_-]{22})(?:/[a-z/]*)?")
    TAIL = r"(?:[?&#][A-Za-z0-9_=&.%-]*)?"
    VIDEO = re.compile(r"https://(?:(?:www|m)\.)?youtube\.com/(?:watch\?v=|shorts/)([A-Za-z0-9_-]{11})" + TAIL
                       + r"|https://youtu\.be/([A-Za-z0-9_-]{11})" + TAIL
                       + r"|https://studio\.youtube\.com/video/([A-Za-z0-9_-]{11})(?:/[a-z]*)?")

    def channel(self, conn: Connection, job: dict[str, Any], url: str) -> str:
        if (m := self.CHANNEL.fullmatch(url)) is None:
            raise ReleaseError(422, "CHANNEL_URL_INVALID", "give the link of the channel with its ID:"
                               " https://www.youtube.com/channel/UC… (YouTube Studio, Settings, Channel, Advanced settings)")
        cid = m[1] or m[2]
        known = YP.channel_id(conn, job["tenant_id"], job["account_id"])
        if known is not None and known != cid:
            raise ReleaseError(409, "OTHER_CHANNEL", "this is not the channel of the account of this video")
        return f"https://www.youtube.com/channel/{cid}"

    def check(self, conn: Connection, job: dict[str, Any], way: str = "by_hand") -> None:
        """``way`` application (Mission 47): the visibility is a part of the release itself; the first upload of a place stays private
        (``live_upload``). The time is always the one planned here, never one YouTube keeps."""
        c = job["content"]
        if (bad := yt_approved.refusal(conn, job["tenant_id"], job["brand_id"], job["approval_id"], job["asset_sha256"], c)):
            raise ReleaseError(409, *bad)
        if not c.get("media_sha256"):
            raise ReleaseError(409, "APPROVAL_REQUIRED", "the job names no approved video")
        if way == "application" and c.get("publish_at"):
            raise ReleaseError(409, "TIME_AT_YOUTUBE", "plan the time here, not a time at which YouTube makes the video public")
        if way == "by_hand" and (c.get("privacy_status", "private") != "private" or c.get("publish_at")):
            raise ReleaseError(409, "NOT_PRIVATE", "only a video that is uploaded as private can be released; plan it again as"
                               " private and without a time at which YouTube makes it public")
        if not isinstance(c.get("paid_promotion"), bool):
            raise ReleaseError(409, "DECISION_MISSING", "nobody has decided whether the video contains paid promotion; plan it"
                               " again")

    def placement(self, conn: Connection, r: dict[str, Any], url: str, visibility: str | None) -> tuple[str, str, dict[str, Any]]:
        m = self.VIDEO.fullmatch(url)
        if m is None or not (vid := m[1] or m[2] or m[3]):
            raise ReleaseError(422, "PLACEMENT_URL_INVALID", "give the link of the video itself, for example"
                               " https://youtu.be/… or the address of its page in YouTube Studio")
        if visibility != "private":
            raise ReleaseError(409, "NOT_PRIVATE", "the release is for a private upload: set the video to private in YouTube"
                               " Studio, then record it")
        used = conn.execute(text(
            "SELECT bool_or(syn) FROM (SELECT synthetic OR coalesce(receipt->>'synthetic', '') = 'true' AS syn FROM"
            " publication_jobs WHERE tenant_id=:t AND platform='youtube' AND (platform_ref=:v OR receipt->>'video_id'=:v)"
            " UNION ALL SELECT true FROM youtube_upload_sessions WHERE tenant_id=:t AND video_id=:v) x"),
            {"t": r["tenant_id"], "v": vid}).scalar()
        if used is not None:
            raise ReleaseError(409, *(("STAND_IN_RECEIPT", "this link comes from a practice delivery, not from YouTube") if used
                                      else ("LINK_ALREADY_USED", "this video is already recorded for another job")))
        link = f"https://www.youtube.com/watch?v={vid}"
        return link, vid, {"delivery_ref": f"youtube-manual:{vid}", "video_id": vid, "url": link, "privacy_status": "private",
                           "channel_id": r["channel_url"].rsplit("/", 1)[-1], "verified": "FORM_OF_THE_LINK"}

    def ledger(self, conn: Connection, ctx: Any, state: str, code: str, detail: dict[str, Any], ref: str | None = None) -> None:
        return None  # the events of the job and the decisions of the release are the record

    def package(self, engine: Any, p: Any, job_id: str, release: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
        return YP.load(engine, p, job_id, release=release)


__all__ = ["ReleaseError", "ReleasePath", "WhatsAppPath", "YouTubePath"]
