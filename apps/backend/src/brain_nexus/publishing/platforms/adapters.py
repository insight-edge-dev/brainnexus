"""Publication request preparation and disabled platform adapters (Final mission fm-5-connectors; pre-T00).

``prepare_*`` builds the exact request a permitted publication *would* need and returns it with ``sent: False``.
Nothing here owns an HTTP client. The adapters' ``send`` always refuses: live publishing is OFF (AGENTS.md; T47/T50/
T51 pending) and for WhatsApp Channels no official publishing API is documented, so the path is a manual admin work
order (RC4 C102 "Manual work order and receipt"). ``MockPlatformAdapter`` exists for tests only and returns
``synthetic: True`` receipts.
"""

from __future__ import annotations

import uuid
from datetime import timezone
from typing import Any

from brain_nexus.core.contracts import format_utc

from brain_nexus.publishing.platforms.descriptors import require_enabled
from brain_nexus.publishing.platforms.formats import WhatsAppUpdate, YouTubeMetadata

YT_UPLOAD_URI = "https://youtube.googleapis.com/upload/youtube/v3/videos"


def prepare_youtube(meta: YouTubeMetadata, *, asset_sha256: str, channel_id: str) -> dict[str, Any]:
    require_enabled("youtube")
    # snake_case mirror of the Data API v3 fields (privacyStatus, publishAt, selfDeclaredMadeForKids, categoryId):
    # the wire contract is snake_case everywhere; the (disabled) adapter maps names 1:1 when it is ever enabled.
    status: dict[str, Any] = {"privacy_status": meta.privacy_status}
    if meta.publish_at is not None:
        at = meta.publish_at if meta.publish_at.tzinfo else meta.publish_at.replace(tzinfo=timezone.utc)
        status["publish_at"] = format_utc(at)
    if meta.self_declared_made_for_kids is not None:
        status["self_declared_made_for_kids"] = meta.self_declared_made_for_kids
    if meta.contains_synthetic_media is not None:
        status["contains_synthetic_media"] = meta.contains_synthetic_media
    snippet: dict[str, Any] = {"title": meta.title, "description": meta.description, "tags": list(meta.tags)}
    if meta.category_id:
        snippet["category_id"] = meta.category_id
    return {"method": "videos.insert", "http_method": "POST", "uri": YT_UPLOAD_URI,
            "query": {"part": "snippet,status", "upload_type": "resumable"}, "field_names": "snake_case_mirror",
            "body": {"snippet": snippet, "status": status},
            "media": {"asset_sha256": asset_sha256, "mime_type": meta.mime_type or "video/*"},
            "channel_id": channel_id, "auth": "oauth:youtube.upload (vault reference; unresolved)",
            "sent": False, "send_state": "NOT_SENT_LIVE_OFF"}


def prepare_whatsapp_manual(u: WhatsAppUpdate, *, asset_sha256: str, channel_id: str, channel_label: str) -> dict:
    require_enabled("whatsapp")
    steps = ["Open the WhatsApp Channel as a channel admin (account held privately; never in this system).",
             f"Select channel {channel_label!r} and confirm it is the intended target.",
             "Paste the approved text exactly; attach only the listed pictures, in this order (hashes must match)."
             if u.media_type == "album" else
             "Paste the approved text exactly; attach only the referenced asset (hash must match)."
             if u.media_type not in ("none", "poll") else "Paste the approved text exactly.",
             "Post only after the publish gate allows it (live publishing is OFF: do not post now).",
             "Record the placement receipt (update link and time) in this application."]
    if u.media_type == "poll":
        steps.insert(3, "Create the poll with the exact question and options listed.")
    return {"method": "manual_admin_work_order", "channel_id": channel_id, "channel_label": channel_label,
            "content": {"text": u.text, "media_type": u.media_type, "media_sha256": u.media_sha256,
                        **({"media_sha256s": list(u.media_sha256s)} if u.media_sha256s else {}), "poll_question": u.poll_question, "poll_options": list(u.poll_options)},
            "asset_sha256": asset_sha256, "checklist": steps, "sent": False, "send_state": "NOT_SENT_LIVE_OFF"}


class AdapterRefused(RuntimeError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code, self.message = code, message


class DisabledYouTubeAdapter:
    name = "youtube_data_api"
    enabled = False

    def send(self, prepared: dict) -> dict:
        raise AdapterRefused("LIVE_PUBLISHING_OFF", "YouTube adapter disabled: live publishing OFF; nothing sent")


class DisabledWhatsAppChannelsAdapter:
    name = "whatsapp_channels"
    enabled = False

    def send(self, prepared: dict) -> dict:
        raise AdapterRefused("NO_OFFICIAL_CHANNELS_API",
                             "no official WhatsApp Channels publishing API is documented; manual admin path only")


class DisabledChannelAdapter:
    """Telegram and Facebook (Mission 48): they are sent to by ``channel_adapter`` behind the one gateway, never from here."""

    enabled = False

    def __init__(self, platform: str) -> None:
        self.name = f"{platform}_channels"

    def send(self, prepared: dict) -> dict:
        raise AdapterRefused("LIVE_PUBLISHING_OFF", "nothing is sent from here; nothing was sent")


class MockPlatformAdapter:
    """Tests only: records the prepared request in memory and returns a synthetic receipt."""

    name = "mock"
    enabled = True

    def __init__(self) -> None:
        self.sent: list[dict] = []

    def send(self, prepared: dict) -> dict:
        self.sent.append(prepared)
        return {"delivery_ref": f"mock-{uuid.uuid4()}", "synthetic": True, "source": "SYNTHETIC"}


def adapter_for(platform: str):
    require_enabled(platform)
    if platform in ("telegram", "facebook"):
        return DisabledChannelAdapter(platform)
    return DisabledYouTubeAdapter() if platform == "youtube" else DisabledWhatsAppChannelsAdapter()


__all__ = ["prepare_youtube", "prepare_whatsapp_manual", "DisabledChannelAdapter", "DisabledYouTubeAdapter", "DisabledWhatsAppChannelsAdapter",
           "MockPlatformAdapter", "AdapterRefused", "adapter_for"]
