"""The parts a piece of content is made of, per platform and format (Mission 45, TR12-01; read only).

A part is an ability of the registry (C001 to C129), so its owner is always a registered role. This file adds what the registry does not
say: the formats the part belongs to, and which figure of a platform says something about it. Where no platform reports one, the reason
stands here: a part without a figure is never shown with a zero. A figure belongs to the whole piece; it does not prove what one part did.
Only figures the application really reads count, taken from the code that reads them (``READ``); on a platform that is not in use there are none.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any, NamedTuple

from brain_nexus.publishing.channel_growth import WANTED
from brain_nexus.publishing.youtube.analytics import SOURCE_METRICS

EVERY = "every"
FORMATS: dict[str, tuple[str, str]] = {  # key: platform, name
    "short": ("YouTube", "Short"), "long": ("YouTube", "Long video"), "live": ("YouTube", "Live stream"), "community": ("YouTube", "Community post"),
    "yt_channel": ("YouTube", "Channel page"),
    "article": ("Google / Search", "Article or page"),
    "reel": ("Instagram", "Reel"), "ig_carousel": ("Instagram", "Carousel"), "ig_post": ("Instagram", "Post"), "story": ("Instagram", "Story"),
    "ig_profile": ("Instagram", "Profile"),
    "fb_post": ("Facebook", "Post"), "fb_reel": ("Facebook", "Reel or video"), "fb_page": ("Facebook", "Page"),
    "update": ("WhatsApp Channels", "Channel update"), "digest": ("WhatsApp Channels", "Digest"), "poll": ("WhatsApp Channels", "Poll"),
    "wa_channel": ("WhatsApp Channels", "Channel page"),
    "tg_post": ("Telegram", "Post"), "tg_channel": ("Telegram", "Channel page"),
    "x_post": ("X", "Post"), "x_thread": ("X", "Thread"),
    "landing": ("Own Website / First-party", "Landing page"),
}
VIDEO = "short long live reel fb_reel"
WITH_PICTURE = "short long reel ig_carousel ig_post story fb_post fb_reel update digest article x_post landing"

BEFORE = "It works before a piece exists. No platform reports a figure for it."
CHECK = "It passes or it does not. No platform reports a figure for it."
ALONE = "No platform reports a figure for this part alone. What people check and correct counts."
MEASURES = "It measures or reports itself and has no figure of its own."
INSIDE = "Work inside the application, not a part of a piece."
NOT_READ = "This platform is not in use here, so none of its figures is read."
ONLY_REPORT = "Figures of this platform may only stand in a report. None is used to judge a part."
NOT_HERE = "This platform reports no figure that fits this part."
OFF = {"Instagram": NOT_READ, "Facebook": NOT_READ, "X": NOT_READ, "Telegram": ONLY_REPORT}

LABELS = {
    "views": "Views", "estimated_minutes_watched": "Minutes watched", "average_view_duration_seconds": "Average time watched",
    "audience_watch_ratio": "How many still watch at each second", "subscribers_gained": "New subscribers", "subscribers_lost": "Lost subscribers",
    "likes": "Likes", "comments": "Comments", "shares": "Shares", "thumbnail_impressions": "How often the cover was shown",
    "thumbnail_impressions_ctr": "How many clicked on the cover", "followers": "Followers", "new_followers": "New followers", "unfollows": "People who left",
    "reach": "People reached", "reactions": "Reactions", "forwards": "Forwards", "poll_votes": "Votes in a poll", "clicks": "Clicks in the search",
    "impressions": "How often it was shown in the search", "ctr": "How many clicked in the search", "position": "Place in the search",
    "click": "Visits through a link of the piece", "conversion": "Orders, sign-ups and other results of the link"}
LINK = ("click", "conversion")  # counted by the page a piece links to, not by the platform (memory.experiments.EVENTS)
READ: dict[str, frozenset[str]] = {
    "YouTube": frozenset({m for ms in SOURCE_METRICS.values() for m in ms} | {"audience_watch_ratio", *LINK}),  # viewing.ASKS
    "WhatsApp Channels": frozenset({*WANTED["whatsapp"], *LINK}),
    "Google / Search": frozenset({"clicks", "impressions", "ctr", "position"}),  # connectors.search_sources
    "Own Website / First-party": frozenset(LINK)}

# ability | formats | figures, or =REASON
_TABLE = f"""
C001 C002 C003 C004 C005 C006 C007 C008 C009 C010 C011 C012 C013 C014 C015 C016 C017 C018 | every | =BEFORE
C019 | every | =CHECK
C020 | every | average_view_duration_seconds audience_watch_ratio
C021 | {VIDEO} x_thread article | average_view_duration_seconds audience_watch_ratio estimated_minutes_watched
C022 | {VIDEO} | =ALONE
C023 C024 | {WITH_PICTURE} | =ALONE
C025 | short long reel fb_reel | thumbnail_impressions impressions thumbnail_impressions_ctr ctr
C026 | every | =ALONE
C027 | every | thumbnail_impressions impressions reach
C028 | {VIDEO} | average_view_duration_seconds audience_watch_ratio
C029 | {VIDEO} | =ALONE
C030 | {VIDEO} story | =CHECK
C031 | {VIDEO} | =CHECK
C032 | every | =ALONE
C033 C034 C035 C037 C038 C039 | every | =CHECK
C036 | every | reach views
C040 | every | reach views
C041 | every | =CHECK
C042 | every | =ALONE
C043 | every | click followers subscribers_gained
C044 | every | click
C045 C046 C047 | every | =CHECK
C048 C049 C050 | every | =MEASURES
C051 | short | views average_view_duration_seconds audience_watch_ratio
C052 | long | views estimated_minutes_watched average_view_duration_seconds
C053 | live | views estimated_minutes_watched
C054 | community | likes comments shares
C055 | short long live | thumbnail_impressions impressions thumbnail_impressions_ctr ctr
C056 | long live | thumbnail_impressions impressions thumbnail_impressions_ctr ctr
C057 | short long live | click
C058 | long | =ALONE
C059 | short long yt_channel | views estimated_minutes_watched
C060 | long yt_channel | click
C061 | yt_channel | subscribers_gained subscribers_lost
C062 | short long live community | =MEASURES
C063 | short long live | =CHECK
C064 | article | impressions clicks position
C065 | article | clicks click
C066 | article | thumbnail_impressions impressions thumbnail_impressions_ctr ctr
C067 C068 C069 C071 C074 | article | =CHECK
C070 | article | clicks click
C072 C073 | article | thumbnail_impressions impressions clicks click
C075 | article | thumbnail_impressions impressions clicks click
C076 | article | thumbnail_impressions impressions clicks click
C077 | article | =ALONE
C078 | article | clicks click
C079 | article | =MEASURES
C080 | reel | views
C081 | reel | =ALONE
C082 | ig_carousel | =ALONE
C083 | ig_post | views
C084 | story | views
C085 | reel ig_carousel ig_post | =ALONE
C086 | ig_profile | followers
C087 | reel ig_carousel ig_post | =CHECK
C088 | reel ig_carousel ig_post story | =MEASURES
C089 | fb_post | views
C090 | fb_reel | views
C091 C092 | fb_page | followers
C093 | fb_post fb_reel | =ALONE
C094 | fb_post fb_reel fb_page | =MEASURES
C095 | wa_channel | followers subscribers_gained new_followers unfollows
C096 | digest | reach views reactions
C097 | update | reach views reactions
C098 | poll | poll_votes
C099 | digest | reach views reactions
C100 | wa_channel | new_followers
C101 | update digest wa_channel | forwards new_followers
C102 | update digest poll | =CHECK
C103 | update digest poll wa_channel | =MEASURES
C104 C105 C110 | tg_channel | followers
C106 C107 C111 | tg_post | views
C108 | tg_post | =CHECK
C109 | tg_post tg_channel | =CHECK
C112 C113 C115 C116 C117 | x_post | views
C114 | x_thread | views
C118 | x_post x_thread | =CHECK
C119 | x_post x_thread | =MEASURES
C120 | landing | click conversion
C121 | landing | click conversion
C122 C123 | landing | click
C124 | landing | =BEFORE
C125 | landing | conversion
C126 C127 C129 | landing | =MEASURES
C128 | landing | conversion
"""


class Part(NamedTuple):
    formats: tuple[str, ...]
    figures: tuple[str, ...]
    gap: str | None


def _read() -> dict[str, Part]:
    reasons = {"BEFORE": BEFORE, "CHECK": CHECK, "ALONE": ALONE, "MEASURES": MEASURES}
    out: dict[str, Part] = {}
    for line in _TABLE.strip().splitlines():
        ids, formats, figures = (x.strip() for x in line.split("|"))
        for i in ids.split():
            if i in out:
                raise ValueError(f"{i} stands twice in the table of the parts")
            out[i] = (Part(tuple(formats.split()), (), reasons[figures[1:]]) if figures.startswith("=") else
                      Part(tuple(formats.split()), tuple(figures.split()), None))
    return out


PARTS = _read()
CHECKERS = ("A09", "A16", "A22", "A42", "A43", "A44", "A52")  # the roles whose work is to check the work of others


def formats(ability: str) -> list[str]:
    part = PARTS.get(ability)
    return [f for f in FORMATS if part is not None and (f in part.formats or EVERY in part.formats)]


def figures(ability: str) -> list[dict[str, Any]]:
    """Per platform of the part: the figures the application reads there, or the reason why there is none. Never both, never neither."""
    part = PARTS.get(ability)
    if part is None:
        return [{"platform": None, "names": [], "gap": INSIDE}]
    out = []
    for p in dict.fromkeys(FORMATS[f][0] for f in formats(ability)):
        names = [LABELS[m] for m in part.figures if m in READ.get(p, ())]
        out.append({"platform": p, "names": names, "gap": None if names else part.gap or OFF.get(p) or NOT_HERE})
    return out


def checkers(waited_for_by: Iterable[str]) -> list[str]:
    """The checking roles that wait for the results of the owner, as the registry says; empty: only people check the finished piece."""
    return sorted(set(waited_for_by) & set(CHECKERS))


__all__ = ["CHECKERS", "EVERY", "FORMATS", "LABELS", "PARTS", "READ", "Part", "checkers", "figures", "formats"]
