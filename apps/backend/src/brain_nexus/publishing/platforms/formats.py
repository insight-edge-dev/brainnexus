"""Per-platform content format validation (Final mission fm-5-connectors; sandbox, pre-T00).

Every numeric limit below is taken from an official public page (URL + access date in ``LIMITS``). Where no
official limit could be verified, the value is ``None`` and the check reports ``LIMIT_PENDING`` (a warning, never
an invented number). Validation is deterministic and offline; it never calls a platform.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from brain_nexus.publishing.platforms.descriptors import ACCESSED, require_enabled

Severity = Literal["error", "warning"]
Verdict = Literal["VALID", "VALID_WITH_PENDING_LIMITS", "INVALID"]

YT_VIDEOS = "https://developers.google.com/youtube/v3/docs/videos"
YT_INSERT = "https://developers.google.com/youtube/v3/docs/videos/insert"
YT_SHORTS = "https://support.google.com/youtube/answer/10059070"
YT_THUMB = "https://support.google.com/youtube/answer/72431"
SHORT_S = 180
YT_POSTS = "https://support.google.com/youtube/answer/7124474"
WA_FAQ = "https://faq.whatsapp.com/"
# Mission 48: read on 31 December 2026 (Bot API 10.5, Graph API v27.0)
TG_API, TG_READ = "https://core.telegram.org/bots/api", "2026-12-31"
FB_PHOTOS = "https://developers.facebook.com/docs/graph-api/reference/page/photos"
FB_REELS = "https://developers.facebook.com/docs/video-api/guides/reels-publishing"
FB_FEED = "https://developers.facebook.com/docs/graph-api/reference/page/feed"


class Limit(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    platform: str
    field: str
    value: int | None  # None = PENDING (no official value verified)
    unit: str
    source_url: str
    accessed: str = ACCESSED
    status: Literal["VERIFIED", "PENDING"]
    note: str = ""


def _v(platform: str, f: str, value: int, unit: str, url: str, note: str = "", accessed: str = ACCESSED) -> Limit:
    return Limit(platform=platform, field=f, value=value, unit=unit, source_url=url, status="VERIFIED", note=note, accessed=accessed)


def _p(platform: str, f: str, unit: str, note: str, url: str = WA_FAQ, accessed: str = ACCESSED) -> Limit:
    return Limit(platform=platform, field=f, value=None, unit=unit, source_url=url, status="PENDING", note=note, accessed=accessed)


LIMITS: tuple[Limit, ...] = (
    _v("youtube", "title", 100, "characters", YT_VIDEOS, "any valid UTF-8 except < and >"),
    _v("youtube", "description", 5000, "characters", YT_VIDEOS, "any valid UTF-8 except < and >"),
    _v("youtube", "tags_total", 500, "characters", YT_VIDEOS,
       "separators count; a tag with spaces adds 2 for quotes; tags over 100 characters are dropped"),
    _v("youtube", "tag", 100, "characters", YT_VIDEOS, "longer tags are silently dropped by the platform"),
    _v("youtube", "short_duration", 180, "seconds", YT_SHORTS, "Shorts up to 3 minutes"),
    _v("youtube", "file_size", 256 * 1024 ** 3, "bytes", YT_INSERT, "256 GiB"),
    _v("youtube", "poll_options", 4, "options", YT_POSTS, "text poll in a post; a post with a poll carries no further text", "2026-12-28"),
    _v("youtube", "poll_option", 65, "characters", YT_POSTS, "one answer of a text poll", "2026-12-28"),
    _p("whatsapp", "text", "characters", "no official WhatsApp Channels update length limit could be verified "
       "(official FAQ not retrievable); PENDING verification by the channel admin"),
    _p("whatsapp", "poll_options", "options", "official poll option limit for Channels not verified; PENDING"),
    _v("telegram", "text", 4096, "characters", TG_API + "#sendmessage", "1 to 4096 after the entities are read", TG_READ),
    _v("telegram", "caption", 1024, "characters", TG_API + "#sendphoto", "the words of a photo, a video or an album", TG_READ),
    _v("telegram", "photo_size", 10 * 1000 * 1000, "bytes", TG_API + "#sendphoto", "at most 10 MB", TG_READ),
    _v("telegram", "photo_sides", 10000, "pixels", TG_API + "#sendphoto", "width and height together", TG_READ),
    _v("telegram", "photo_ratio", 20, "times", TG_API + "#sendphoto", "the longer side by the shorter one", TG_READ),
    _v("telegram", "video_size", 50 * 1000 * 1000, "bytes", TG_API + "#sendvideo", "MPEG4 files of at most 50 MB", TG_READ),
    _v("telegram", "album", 10, "files", TG_API + "#sendmediagroup", "2 to 10 items", TG_READ),
    _p("facebook", "text", "characters", "the official pages name no length for the message of a Page post", FB_FEED, TG_READ),
    _v("facebook", "photo_size", 10 * 1000 * 1000, "bytes", FB_PHOTOS, "at most 10 MB", TG_READ),
    _p("facebook", "album", "files", "the official pages name no number of photos for one post", FB_PHOTOS, TG_READ),
    _v("facebook", "reel_shortest", 3, "seconds", FB_REELS, "a reel has 3 to 90 seconds", TG_READ),
    _v("facebook", "reel_longest", 90, "seconds", FB_REELS, "a reel has 3 to 90 seconds", TG_READ),
    _v("facebook", "reel_width", 540, "pixels", FB_REELS, "at least 540 x 960", TG_READ),
    _v("facebook", "reel_height", 960, "pixels", FB_REELS, "at least 540 x 960", TG_READ),
    _v("facebook", "reels_in_24_hours", 30, "posts", FB_REELS, "made with the interface, in 24 hours", TG_READ),
)
LIMIT = {(x.platform, x.field): x for x in LIMITS}
YT_PRIVACY = ("public", "unlisted", "private")
YT_MIME = re.compile(r"^(video/[a-z0-9.+-]+|application/octet-stream)$")
WA_MEDIA = ("none", "image", "album", "video", "document", "audio", "poll")  # sandbox work-order kinds; support PENDING


class Issue(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    code: str
    field: str
    severity: Severity
    message: str
    source_url: str | None = None


class FormatResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    platform: str
    verdict: Verdict
    issues: tuple[Issue, ...]


class YouTubeMetadata(BaseModel):
    model_config = ConfigDict(extra="forbid")
    format: Literal["short_video", "long_video"]
    title: str = Field(max_length=2000)
    description: str = Field(default="", max_length=50000)
    tags: list[str] = Field(default_factory=list, max_length=500)
    category_id: str | None = Field(default=None, pattern=r"^[0-9]{1,4}$")
    privacy_status: Literal["public", "unlisted", "private"] = "private"
    publish_at: datetime | None = None
    self_declared_made_for_kids: bool | None = None
    # Mission 39 lane YT: status.containsSyntheticMedia (video resource docs + revision history 2024-10-30, accessed
    # 2026-12-22): the channel owner's disclosure of realistic altered or synthetic content. The engine requires an
    # explicit decision before upload (policy), the format check only warns.
    contains_synthetic_media: bool | None = None
    # Mission 45: paidProductPlacementDetails.hasPaidProductPlacement. A person decides; without a decision nothing is sent
    # about it. ``language``: the language of the words and the voice (snippet.defaultLanguage, defaultAudioLanguage)
    paid_promotion: bool | None = None
    language: str | None = Field(default=None, pattern=r"^[a-z]{2,3}(-[A-Za-z0-9]{2,8})*$")
    thumbnail_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    thumbnail_mime: Literal["image/jpeg", "image/png"] | None = None
    # Mission 43: a caption track (SRT or WebVTT file in the media store), added with captions.insert after the upload
    captions_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    captions_language: str | None = Field(default=None, pattern=r"^[a-z]{2,3}(-[A-Za-z0-9]{2,8})*$")
    captions_name: str = Field(default="", max_length=150)
    # facts of the files. In a publication job the YouTube adapter measures them (Mission 44); a typed value is dropped there
    duration_seconds: float | None = Field(default=None, gt=0, le=86400 * 2)
    file_size_bytes: int | None = Field(default=None, gt=0)
    mime_type: str | None = Field(default=None, max_length=100)
    width: int | None = Field(default=None, gt=0)
    height: int | None = Field(default=None, gt=0)
    thumbnail_width: int | None = Field(default=None, gt=0)
    thumbnail_height: int | None = Field(default=None, gt=0)
    # Mission 44: the video of an approved piece. The job's own hash is then the hash of the approval (words and files)
    media_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")


class WhatsAppUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(default="", max_length=20000)
    media_type: Literal["none", "image", "album", "video", "document", "audio", "poll"] = "none"
    media_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    # Mission 45: the pictures of a carousel in their order; only with media_type "album"
    media_sha256s: list[Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]] = Field(default_factory=list, max_length=20)
    poll_question: str | None = Field(default=None, max_length=2000)
    poll_options: list[str] = Field(default_factory=list, max_length=100)


class ChannelFile(BaseModel):
    """What the file itself says; measured, never typed."""

    model_config = ConfigDict(extra="forbid")
    mime_type: str = Field(max_length=100)
    file_size_bytes: int = Field(gt=0)
    width: int | None = Field(default=None, gt=0)
    height: int | None = Field(default=None, gt=0)
    duration_seconds: float | None = Field(default=None, gt=0)


class ChannelPost(BaseModel):
    """One post for a Telegram channel or a Facebook Page (Mission 48): exact words, exact files, and what a person decided about it."""

    model_config = ConfigDict(extra="forbid")
    text: str = Field(default="", max_length=60000)
    media_type: Literal["none", "image", "album", "video"] = "none"
    media_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    media_sha256s: list[Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]] = Field(default_factory=list, max_length=20)
    measured: list[ChannelFile] = Field(default_factory=list, max_length=20)  # in the order of the files
    paid_promotion: bool | None = None
    contains_synthetic_media: bool | None = None  # Facebook: ``is_ai_generated`` of a reel
    privacy_status: Literal["private", "public"] | None = None  # Facebook: ``private`` is a post that is not published on the Page

    @property
    def files(self) -> list[str]:
        return list(self.media_sha256s) or ([self.media_sha256] if self.media_sha256 else [])


CHANNEL_PICTURES = ("image/jpeg", "image/png")  # what our own pictures are; both platforms take them


def units(text: str) -> int:
    """The length as Telegram counts positions in a text (UTF-16): never shorter than the number of characters."""
    return len(text.encode("utf-16-le")) // 2


def channel_format(platform: str, m: ChannelPost) -> str:
    """The name of this post in our own list of formats; for a video its shape and length decide, as everywhere here. Facebook takes videos only as reels."""
    if m.media_type != "video":
        return {"none": "text_post", "image": "static_post", "album": "carousel"}[m.media_type]
    f = m.measured[0] if m.measured else None
    return "short_video" if platform == "facebook" or f and f.width and f.height and f.duration_seconds and f.width <= f.height and f.duration_seconds <= SHORT_S else "long_video"


def channel_file_issues(platform: str, m: ChannelPost) -> list[Issue]:
    """What the files themselves say; asked when the job is made and again for the bytes that are sent."""
    out: list[Issue] = []
    top = lambda f: LIMIT[(platform, f)]

    def err(code: str, msg: str, url: str | None = None) -> None:
        out.append(Issue(code=code, field="measured", severity="error", message=msg, source_url=url))

    if len(m.measured) != len(m.files):
        err("FILE_NOT_MEASURED", "the kind and size of a file could not be read")
        return out
    for f in m.measured:
        if m.media_type in ("image", "album"):
            if f.mime_type not in CHANNEL_PICTURES:
                err("MIME_NOT_ACCEPTED", "a picture is a JPEG or a PNG file")
            if f.file_size_bytes > top("photo_size").value:  # type: ignore[operator]
                err("TOO_LARGE", "a picture has at most 10 MB", top("photo_size").source_url)
            if platform == "telegram":
                if not f.width or not f.height:
                    err("FILE_NOT_MEASURED", "the size of the picture could not be read")
                elif f.width + f.height > top("photo_sides").value or max(f.width, f.height) > 20 * min(f.width, f.height):  # type: ignore[operator]
                    err("PICTURE_SHAPE", "width and height together are at most 10000 pixels, and one side is at most 20 times the other", top("photo_sides").source_url)
        elif m.media_type == "video":
            if f.mime_type != "video/mp4":
                err("MIME_NOT_ACCEPTED", "a video is an MP4 file")
            if not f.width or not f.height or not f.duration_seconds:
                err("FILE_NOT_MEASURED", "the length and size of the video could not be read")
            elif platform == "telegram" and f.file_size_bytes > top("video_size").value:  # type: ignore[operator]
                err("TOO_LARGE", "a bot can send a video of at most 50 MB", top("video_size").source_url)
            elif platform == "facebook":
                if not 3 <= f.duration_seconds <= 90:
                    err("REEL_LENGTH", f"a reel has 3 to 90 seconds; this video has {f.duration_seconds:g}. Longer videos are not posted from here", FB_REELS)
                if abs(f.width / f.height - 9 / 16) > 0.02 or f.width < 540 or f.height < 960:
                    err("REEL_SHAPE", f"a reel is upright 9:16 with at least 540 x 960 pixels; this video is {f.width} x {f.height}", FB_REELS)
    return out


def validate_channel_post(platform: str, m: ChannelPost) -> FormatResult:
    require_enabled(platform)
    out: list[Issue] = []

    def err(code: str, f: str, msg: str, url: str | None = None, sev: Severity = "error") -> None:
        out.append(Issue(code=code, field=f, severity=sev, message=msg, source_url=url))

    one = m.media_type in ("image", "video")
    if one != (m.media_sha256 is not None) or (m.media_type == "album") != bool(m.media_sha256s):
        err("MEDIA_HASH_REQUIRED", "media_sha256", "the post names exactly the files of its kind")
    if m.media_type == "album" and (len(m.media_sha256s) < 2 or len(set(m.media_sha256s)) != len(m.media_sha256s)):
        err("ALBUM_FILES", "media_sha256s", "an album names two or more different pictures in order")
    if m.media_type == "none" and not m.text.strip():
        err("REQUIRED", "text", "a post needs words or a file")
    if m.paid_promotion is None:
        err("PAID_PROMOTION_UNDECLARED", "paid_promotion", "decide whether the post contains paid promotion")
    if platform == "telegram":
        limit = LIMIT[("telegram", "text" if m.media_type == "none" else "caption")]
        if units(m.text) > limit.value:  # type: ignore[operator]
            err("TOO_LONG", "text", f"the text has {units(m.text)} characters; with {'a file' if m.media_type != 'none' else 'no file'} Telegram takes {limit.value}."
                " Nothing is shortened here: make a shorter version for Telegram", limit.source_url)
        if m.media_type == "album" and len(m.media_sha256s) > 10:
            err("TOO_MANY_FILES", "media_sha256s", "an album in Telegram has at most 10 pictures", LIMIT[("telegram", "album")].source_url)
        if m.privacy_status is not None or m.contains_synthetic_media is not None:
            err("NOT_ON_THIS_PLATFORM", "privacy_status", "Telegram has no such setting for a post of a bot")
    else:
        if m.privacy_status is None:
            err("REQUIRED", "privacy_status", "decide whether the post is published on the Page or stays unpublished")
        if m.media_type == "video" and m.contains_synthetic_media is None:
            err("SYNTHETIC_MEDIA_UNDECLARED", "contains_synthetic_media", "decide whether the reel is marked as made with AI", FB_REELS)
        if m.media_type != "video" and m.contains_synthetic_media is not None:
            err("NOT_ON_THIS_PLATFORM", "contains_synthetic_media", "Facebook takes this mark for reels only")
        err("LIMIT_PENDING", "text", LIMIT[("facebook", "text")].note, FB_FEED, "warning")
        if m.media_type == "album":
            err("LIMIT_PENDING", "media_sha256s", LIMIT[("facebook", "album")].note, FB_PHOTOS, "warning")
    return _verdict(platform, [*out, *channel_file_issues(platform, m)])


def _verdict(platform: str, issues: list[Issue]) -> FormatResult:
    v: Verdict = "INVALID" if any(i.severity == "error" for i in issues) else (
        "VALID_WITH_PENDING_LIMITS" if any(i.code == "LIMIT_PENDING" for i in issues) else "VALID")
    return FormatResult(platform=platform, verdict=v, issues=tuple(issues))


def _tags_len(tags: list[str]) -> int:
    n = sum(len(t) + (2 if " " in t else 0) for t in tags)
    return n + max(0, len(tags) - 1)


def validate_youtube(m: YouTubeMetadata, *, now: datetime | None = None) -> FormatResult:
    require_enabled("youtube")
    out: list[Issue] = []

    def err(code: str, f: str, msg: str, url: str | None = YT_VIDEOS, sev: Severity = "error") -> None:
        out.append(Issue(code=code, field=f, severity=sev, message=msg, source_url=url))

    if not m.title.strip():
        err("REQUIRED", "title", "a title is required")
    if len(m.title) > LIMIT[("youtube", "title")].value:  # type: ignore[operator]
        err("TOO_LONG", "title", f"title is {len(m.title)} characters (max 100)")
    if len(m.description) > LIMIT[("youtube", "description")].value:  # type: ignore[operator]
        err("TOO_LONG", "description", f"description is {len(m.description)} characters (max 5000)")
    for f, val in (("title", m.title), ("description", m.description)):
        if "<" in val or ">" in val:
            err("FORBIDDEN_CHARACTER", f, "< and > are not allowed")
    if _tags_len(m.tags) > 500:
        err("TOO_LONG", "tags", f"tags total {_tags_len(m.tags)} characters (max 500, separators included)")
    seen: set[str] = set()
    for t in m.tags:
        if len(t) > 100:
            err("TAG_DROPPED", "tags", f"tag over 100 characters would be dropped: {t[:20]!r}...", sev="warning")
        if t.lower() in seen:
            err("TAG_DUPLICATE", "tags", f"duplicate tag {t!r} would be dropped", sev="warning")
        seen.add(t.lower())
    if m.publish_at is not None:
        if m.privacy_status != "private":
            err("PUBLISH_AT_NEEDS_PRIVATE", "publish_at", "a scheduled publish time requires privacy_status private")
        at = m.publish_at if m.publish_at.tzinfo else m.publish_at.replace(tzinfo=timezone.utc)
        if at <= (now or datetime.now(timezone.utc)):
            err("PUBLISH_AT_IN_PAST", "publish_at", "a past publish time would publish immediately; refused")
    if m.self_declared_made_for_kids is None:
        err("AUDIENCE_UNDECLARED", "self_declared_made_for_kids",
            "the made-for-kids declaration must be decided by the channel owner before upload")
    if m.contains_synthetic_media is None:
        err("SYNTHETIC_MEDIA_UNDECLARED", "contains_synthetic_media", "the altered/synthetic content disclosure "
            "(status.containsSyntheticMedia) is not decided yet; the publishing engine requires it", sev="warning")
    if (m.thumbnail_sha256 is None) != (m.thumbnail_mime is None):
        err("THUMBNAIL_INCOMPLETE", "thumbnail_sha256", "a thumbnail needs both its hash and its MIME type",
            "https://developers.google.com/youtube/v3/docs/thumbnails/set")
    if (m.captions_sha256 is None) != (m.captions_language is None):
        err("CAPTIONS_INCOMPLETE", "captions_sha256", "a caption track needs both its file hash and its language",
            "https://developers.google.com/youtube/v3/docs/captions/insert")
    return _verdict("youtube", [*out, *youtube_file_issues(m)])


def is_short(m: YouTubeMetadata) -> bool:
    """YouTube decides by the file, not by a field: square or vertical and at most 3 minutes is a Short."""
    if m.width and m.height and m.duration_seconds:
        return m.width <= m.height and m.duration_seconds <= SHORT_S
    return m.format == "short_video"


def youtube_file_issues(m: YouTubeMetadata) -> list[Issue]:
    """What the facts about the files say (asked when the job is made and again for the bytes that are sent)."""
    out: list[Issue] = []

    def err(code: str, f: str, msg: str, url: str | None = YT_VIDEOS, sev: Severity = "error") -> None:
        out.append(Issue(code=code, field=f, severity=sev, message=msg, source_url=url))

    shape = m.width / m.height if m.width and m.height else None
    if m.format == "short_video":
        if m.duration_seconds is None:
            err("DURATION_UNKNOWN", "duration_seconds", "a Short needs a known duration", YT_SHORTS)
        elif m.duration_seconds > SHORT_S:
            err("TOO_LONG", "duration_seconds", f"a Short is at most 180 s (got {m.duration_seconds:g})", YT_SHORTS)
        if shape is not None and shape > 1:
            err("SHORT_NOT_VERTICAL", "width", f"a Short is square or vertical (the file is {m.width}x{m.height})", YT_SHORTS)
    elif shape is not None and is_short(m):
        err("WILL_BE_A_SHORT", "format", "YouTube shows a square or vertical video of at most 3 minutes as a Short", YT_SHORTS,
            "warning")
    if m.file_size_bytes is not None and m.file_size_bytes > 256 * 1024 ** 3:
        err("TOO_LARGE", "file_size_bytes", "file exceeds 256 GiB", YT_INSERT)
    if m.mime_type is not None and not YT_MIME.match(m.mime_type):
        err("MIME_NOT_ACCEPTED", "mime_type", "videos.insert accepts video/* or application/octet-stream", YT_INSERT)
    if shape is not None and is_short(m) and m.thumbnail_sha256 is None:
        err("COVER_MISSING", "thumbnail_sha256", "this Short has no 9:16 cover: YouTube picks a frame", YT_THUMB, "warning")
    if m.thumbnail_width and m.thumbnail_height:
        want, name = (9 / 16, "9:16") if is_short(m) else (16 / 9, "16:9")
        if abs(m.thumbnail_width / m.thumbnail_height - want) > 0.02:
            err("COVER_SHAPE", "thumbnail_sha256", f"the cover is {m.thumbnail_width}x{m.thumbnail_height}, not {name}",
                YT_THUMB, "warning")
        if m.thumbnail_width < 640:
            err("COVER_SMALL", "thumbnail_sha256", "the cover is less than 640 pixels wide", YT_THUMB, "warning")
    return out


def validate_whatsapp(u: WhatsAppUpdate) -> FormatResult:
    require_enabled("whatsapp")
    out: list[Issue] = []
    if not u.text.strip() and u.media_type in ("none", "poll") and not u.poll_question:
        out.append(Issue(code="REQUIRED", field="text", severity="error", message="an update needs text or media"))
    if u.media_type in ("image", "video", "document", "audio") and not u.media_sha256:
        out.append(Issue(code="MEDIA_HASH_REQUIRED", field="media_sha256", severity="error",
                         message="a media update references the exact asset hash"))
    if (u.media_type == "album") != bool(u.media_sha256s) or (u.media_type == "album" and (
            u.media_sha256 or len(set(u.media_sha256s)) != len(u.media_sha256s) or len(u.media_sha256s) < 2)):
        out.append(Issue(code="ALBUM_FILES", field="media_sha256s", severity="error",
                         message="an album names two or more different pictures in order; nothing else names several files"))
    if u.media_type == "poll":
        if not (u.poll_question or "").strip():
            out.append(Issue(code="REQUIRED", field="poll_question", severity="error", message="a poll needs a question"))
        if len(u.poll_options) < 2:
            out.append(Issue(code="POLL_OPTIONS", field="poll_options", severity="error",
                             message="a poll needs at least two options"))
        if len({o.strip().lower() for o in u.poll_options}) != len(u.poll_options):
            out.append(Issue(code="POLL_DUPLICATE_OPTION", field="poll_options", severity="error",
                             message="poll options must be distinct"))
        out.append(Issue(code="LIMIT_PENDING", field="poll_options", severity="warning",
                         message=LIMIT[("whatsapp", "poll_options")].note, source_url=WA_FAQ))
    elif u.poll_options or u.poll_question:
        out.append(Issue(code="POLL_FIELDS_WITHOUT_POLL", field="poll_options", severity="error",
                         message="poll fields are only allowed when media_type is poll"))
    out.append(Issue(code="LIMIT_PENDING", field="text", severity="warning",
                     message=LIMIT[("whatsapp", "text")].note, source_url=WA_FAQ))
    return _verdict("whatsapp", out)


__all__ = ["LIMITS", "Limit", "Issue", "FormatResult", "YouTubeMetadata", "WhatsAppUpdate", "validate_youtube",
           "validate_whatsapp", "is_short", "youtube_file_issues", "ChannelFile", "ChannelPost", "channel_file_issues", "channel_format",
           "units", "validate_channel_post"]
