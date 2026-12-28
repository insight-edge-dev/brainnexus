"""The measured link of a real piece (Mission 45; PROPOSED, beyond RC4): which registered page its text leads to.

Fixed rules, no model. The words of a piece get the link before they are stored, so the approval covers it; another link later
is another version of the piece. The page comes from the destination registry (recorded by one person, approved by another):

1. a page whose purpose fits the topic of the piece, or else the newest page without a purpose;
2. never a regulated page: a person has to put that link in;
3. none where the brand's link rule for the platform says that links are not allowed, and none that makes the text too long.

The link carries tracking tags that name the platform and this piece, nothing about a reader. ``destinations.norm`` leaves such
tags out, so the page stays the registered one for the publish gate and for the journeys that are measured.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import urlencode, urlsplit, urlunsplit

from sqlalchemy import Connection

from brain_nexus.publishing import conversions, destinations

LABEL = {"en": "Read more:", "hi": "और पढ़ें:"}
WHERE = "Policy & Rights, Destination verification"
TEXT = {
    "ADDED": "The text leads to a registered page. The link names this piece, so its clicks can be counted.",
    "NO_PAGE": f"The text has no link: no page is registered for it. Record one under {WHERE}; another person approves it.",
    "ONLY_REGULATED": "The text has no link: the only fitting page is a regulated one. A person decides about it and edits the text.",
    "OTHER_PROPERTY": "The text has no link: no registered page belongs to this property. Add one to the destinations of the property; another"
                      " person approves it.",
    "OTHER_PLACE": "The text has no link: the registered pages were approved for other platforms or languages only.",
    "NOT_FITTING": f"The text has no link: no registered page fits this topic. Record one for it under {WHERE}, or one without a purpose.",
    "SWITCHED_OFF": f"The text has no link: this brand's link rule for the platform does not allow links. It is changed under Policy & Rights, Platform link rule.",
    "WEBSITE": "The text has no link: it is an article for the website, and publishing there is switched off.",
    "TOO_LONG": "The text has no link: with it, the text would be longer than the platform allows."}


def tagged(url: str, platform: str, piece: str) -> str:
    """The page with the name of this piece. Tags that were already there are replaced; everything else stays."""
    s = urlsplit(url)
    own = urlencode({"utm_source": platform, "utm_medium": "post", "utm_content": f"piece-{piece.replace('-', '')[:12]}"})
    kept = "&".join(x for x in s.query.split("&") if x and not x.lower().startswith("utm_"))
    return urlunsplit((s.scheme, s.netloc, s.path, f"{kept}&{own}" if kept else own, s.fragment))


def _page(conn: Connection, tenant: str, brand: str, topic: str, property_id: str | None, platform: str, language: str) -> tuple[str | None, str]:
    from brain_nexus.core.content_strategy import about

    pages = list(destinations.active(conn, tenant, brand).values())  # newest first
    if pages:  # what the publish gate would refuse for the property of this piece is no page for it
        no = destinations.unregistered(conn, tenant, brand, [p["url"] for p in pages], property_id)
        if not (pages := [p for p in pages if p["url"] not in no]):
            return None, "OTHER_PROPERTY"
        if not (pages := [p for p in pages if not destinations.misplaced(conn, tenant, brand, platform, [p["url"]], language)]):
            return None, "OTHER_PLACE"
    free = [p for p in pages if not p["regulated"]]
    if not free:
        return None, "ONLY_REGULATED" if pages else "NO_PAGE"
    fits = about([p["purpose"] for p in free if p["purpose"]], topic)
    page = next((p for p in free if p["purpose"] == fits), None)  # without a fit: a page for everything
    return (page["url"], "ADDED") if page else (None, "NOT_FITTING")


def choose(conn: Connection, tenant: str, brand: str, *, platform: str, topic: str, piece: str, language: str,
           property_id: str | None = None) -> dict[str, Any]:
    """``{"code", "text", "page", "line"}``; ``line`` is what the text gets, or None."""
    rule = conversions.current(conn, tenant, brand, "link_rule").get(platform)
    if rule is not None and not rule["value"].get("links_allowed"):
        return none("SWITCHED_OFF")
    page, code = _page(conn, tenant, brand, topic, property_id, platform, language)
    if page is None:
        return none(code)
    return {"code": code, "text": TEXT[code], "page": page, "line": f"{LABEL.get(language, LABEL['en'])} {tagged(page, platform, piece)}"}


def none(code: str) -> dict[str, Any]:
    return {"code": code, "text": TEXT[code], "page": None, "line": None}


__all__ = ["LABEL", "TEXT", "choose", "none", "tagged"]
