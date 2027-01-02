"""Every place a property could go out: its own column per platform, also where the platform is off (Mission 46, QA501-Q03-04; sandbox).

``FORMATS_OF`` is the one list of what each platform knows. A format belongs to a platform or it does not; a way out is registered only for
a format of its platform (``refusal``), and only a format that something here can send is switched on:

* ``sent``: a sender takes exactly this format.
* ``as_formats``: it goes out inside another format of the platform, for example a picture inside a channel update.
* neither: nothing here can send it. It is listed so that nobody thinks it was forgotten.

A platform that is off (``platforms.descriptors``) keeps its places in the map, with the reason. Nothing can be switched on there, no sender
can be registered and the publish gate refuses it. Being found by a search engine is a kind of its own: a page is found, not posted.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.publishing.platforms.descriptors import CLOSED_CODE, DESCRIPTORS, PlatformDenied, require_enabled

PLATFORMS = ("whatsapp", "youtube", "google_seo", "x", "instagram", "telegram", "facebook")
KIND = {p: "search" if p == "google_seo" else "posting" for p in PLATFORMS}


@dataclass(frozen=True)
class Format:
    key: str
    label: str
    sent: bool = False
    as_formats: tuple[str, ...] = ()

    @property
    def possible(self) -> bool:
        return self.sent or bool(self.as_formats)


_UPDATE = ("channel_update",)
FORMATS_OF: dict[str, tuple[Format, ...]] = {
    "whatsapp": (Format("channel_update", "Channel update", sent=True), Format("whatsapp_text", "Text", as_formats=_UPDATE),
                 Format("whatsapp_image", "Picture with text", as_formats=_UPDATE), Format("whatsapp_carousel", "Several pictures", as_formats=_UPDATE),
                 Format("short_video", "Video", as_formats=_UPDATE), Format("poll", "Poll", as_formats=_UPDATE),
                 Format("document", "Document", as_formats=_UPDATE)),
    "youtube": (Format("short_video", "Short", sent=True), Format("long_video", "Long video", sent=True),
                Format("youtube_short", "Short, as a plan names it", as_formats=("short_video",)), Format("youtube_longform", "Long video, as a plan names it", as_formats=("long_video",)),
                Format("presenter_video", "Video with a presenter", as_formats=("short_video", "long_video")),
                Format("community", "Community post"), Format("live", "Live stream")),
    "google_seo": (Format("article", "Page that is found by searching"),),
    "x": (Format("text_post", "Text post"), Format("static_post", "Post with a picture"), Format("short_video", "Video"), Format("thread", "Thread"),
          Format("poll", "Poll"), Format("live", "Live stream")),
    "instagram": (Format("static_post", "Picture post"), Format("static_graphic", "Graphic"), Format("carousel", "Several pictures"),
                  Format("short_video", "Reel"), Format("story", "Story"), Format("live", "Live stream")),
    "telegram": (Format("text_post", "Text post", sent=True), Format("static_post", "Post with a picture", sent=True), Format("carousel", "Several pictures", sent=True),
                 Format("short_video", "Short video", sent=True), Format("long_video", "Long video", sent=True), Format("poll", "Poll"), Format("document", "Document")),
    "facebook": (Format("text_post", "Text post", sent=True), Format("static_post", "Post with a picture", sent=True), Format("carousel", "Several pictures", sent=True),
                 Format("short_video", "Reel", sent=True), Format("long_video", "Long video"), Format("story", "Story"), Format("live", "Live stream")),
}
FORMATS: tuple[str, ...] = tuple(dict.fromkeys(f.key for p in PLATFORMS for f in FORMATS_OF[p]))


def format_of(platform: str, key: str) -> Format | None:
    return next((f for f in FORMATS_OF.get(platform, ()) if f.key == key), None)


def off_code(platform: str, conn: Connection | None = None, tenant: str | None = None) -> tuple[str, str] | None:
    """Why this platform is off, or ``None``. With ``conn`` also when a Super Admin closed it (``publishing.platforms.switches``)."""
    try:
        require_enabled(platform, conn, tenant)
    except PlatformDenied as e:
        return e.code, e.message
    return None


def same_way(platform: str, key: str) -> list[str]:
    """The formats that end in the same posts of an account: one account serves one property for all of them."""
    f = format_of(platform, key)
    ends = {key, *(f.as_formats if f else ())}
    return sorted(ends | {x.key for x in FORMATS_OF.get(platform, ()) if ends & set(x.as_formats)})


def refusal(platform: str, fmt: str, action: str, on: bool) -> tuple[int, str, str] | None:
    """(status, code, sentence) when this way out cannot be registered, or cannot be switched on. Asked before anything about the account."""
    if platform not in FORMATS_OF:
        return 422, "PLATFORM_UNKNOWN", "this platform has no place in the map"
    f = format_of(platform, fmt)
    if action == "publish" and f is None:
        return 422, "FORMAT_NOT_OF_PLATFORM", f"{DESCRIPTORS[platform].label} has no such format"
    if not on:
        return None
    if (off := off_code(platform)):
        return 409, off[0], f"{DESCRIPTORS[platform].label} is switched off for this installation, so nothing can be switched on there"
    if f is not None and not f.possible:
        return 409, "NO_SENDER", f"nothing here can send the format “{f.label}” yet"
    return None


_ROUTES = """
SELECT r.property_id, r.platform, r.account_id, coalesce(a.display_name, r.account_id) AS account_name, r.format, r.action, r.mode,
       r.evidence_state FROM property_routes r LEFT JOIN social_accounts a ON a.tenant_id = r.tenant_id AND a.account_id = r.account_id
 WHERE r.tenant_id = :t AND r.property_id = ANY(:p) ORDER BY r.platform, account_name, r.format, r.action"""
_ACCOUNTS = """
SELECT property_id, platform, count(*) AS n FROM social_accounts WHERE tenant_id = :t AND property_id = ANY(:p) AND status <> 'archived'
 GROUP BY property_id, platform"""


def _state(off: bool, accounts: int, modes: set[str]) -> str:
    if off:
        return "PLATFORM_OFF"
    if not accounts:
        return "NO_ACCOUNT"
    return "AUTOMATIC" if "automatic" in modes else "MANUAL" if "manual" in modes else "OFF"


def view(conn: Connection, tenant: str, properties: list[dict[str, Any]]) -> dict[str, Any]:
    """The whole map: one cell for each of these properties and each platform. ``properties``: what the reader may see."""
    ids = [p["property_id"] for p in properties]
    routes = [dict(r) for r in conn.execute(text(_ROUTES), {"t": tenant, "p": ids}).mappings()]
    bound = {(r["property_id"], r["platform"]): r["n"] for r in conn.execute(text(_ACCOUNTS), {"t": tenant, "p": ids}).mappings()}
    off = {x: off_code(x, conn, tenant) for x in PLATFORMS}
    cells = []
    for p in properties:
        for platform in PLATFORMS:
            mine = [r for r in routes if (r["property_id"], r["platform"]) == (p["property_id"], platform)]
            accounts = max(bound.get((p["property_id"], platform), 0), len({r["account_id"] for r in mine if r["account_id"]}))
            ways = [r for r in mine if r["action"] == "publish"]
            cells.append({"property_id": p["property_id"], "platform": platform, "accounts": accounts,
                          "state": _state(off[platform] is not None, accounts, {r["mode"] for r in ways}),
                          "ways": [{k: r[k] for k in ("account_id", "account_name", "format", "mode", "evidence_state")} for r in ways]})
    return {
        "tenant_id": tenant,
        "properties": [{k: p[k] for k in ("property_id", "brand_id", "brand_name", "name", "kind", "status")} for p in properties],
        "platforms": [{"platform": p, "label": DESCRIPTORS[p].label, "kind": KIND[p], "on": off[p] is None, "planned": DESCRIPTORS[p].planning_channel_count,
                       "why_off": None if off[p] is None else off[p][1] if off[p][0] == CLOSED_CODE else "Not part of the agreed scope. It stays listed and nothing can go out there.",
                       "formats": [{"key": f.key, "label": f.label, "possible": f.possible and off[p] is None, "sent": f.sent, "goes_out_as": list(f.as_formats)}
                                   for f in FORMATS_OF[p]]} for p in PLATFORMS],
        "cells": cells}


__all__ = ["FORMATS", "FORMATS_OF", "Format", "KIND", "PLATFORMS", "format_of", "off_code", "refusal", "same_way", "view"]
