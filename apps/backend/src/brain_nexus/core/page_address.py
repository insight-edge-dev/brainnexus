"""Which page does an address name? One answer for every place that compares addresses of pages (Mission 45, G46-10).

An approval holds for exactly the page a person looked at. So everything in an address that can name another page counts: the path, and
every parameter behind the question mark except a fixed list that only says where a reader came from (``COUNTERS``, with it the tags of our
own measured links). A parameter nobody knows counts, and the page then needs an approval of its own.

Other spellings are the same page only where that is certain: capitals in the host, the usual port, a last slash, the order of parameters
with different names, and the short, mobile and Shorts addresses of one YouTube video. Everything else is a page of its own.
"""

from __future__ import annotations

import re
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

COUNTERS = re.compile(r"utm_\w+|gclid|fbclid|msclkid|igshid|mc_[ce]id", re.ASCII)
YOUTUBE = frozenset({"youtube.com", "www.youtube.com", "m.youtube.com"})
_SHARED = frozenset({"si", "feature"})  # YouTube's own share button adds them; they name the way of sharing, not the video
_VIDEO = re.compile(r"[A-Za-z0-9_-]{11}", re.ASCII)
_VIDEO_PATH = re.compile(r"/(?:shorts|live)/([A-Za-z0-9_-]{11})", re.ASCII)
_USUAL = {"https": 443, "http": 80}


def norm(url: str) -> str:
    """One spelling for the same page. An address nobody can read stays as it is and matches nothing."""
    try:
        s = urlsplit(url if "://" in url else f"https://{url}")
        host, port = (s.hostname or "").lower().rstrip("."), s.port
        asked = parse_qsl(s.query, keep_blank_values=True, errors="surrogateescape")
    except ValueError:
        return url
    scheme, path = s.scheme.lower(), s.path.rstrip("/")
    usual, known = port in (None, _USUAL.get(scheme)), not s.username and not s.password
    asked = [(k, v) for k, v in asked if not COUNTERS.fullmatch(k.lower())]
    if usual and known and (host in YOUTUBE or host == "youtu.be"):
        asked = [(k, v) for k, v in asked if k not in _SHARED]
        short = _VIDEO.fullmatch(path[1:]) if host == "youtu.be" else None
        video = short[0] if short else m[1] if host in YOUTUBE and (m := _VIDEO_PATH.fullmatch(path)) else None
        if video and not any(k == "v" for k, _ in asked):  # with a second video in the address nobody knows which one plays
            host, path, asked = "www.youtube.com", "/watch", [("v", video), *asked]
        elif host in YOUTUBE:
            host = "www.youtube.com"
    where = f"{s.username}@{host}" if s.username else host  # "https://known.example@other.example" is not known.example
    try:  # values of one name keep their order
        query = urlencode(sorted(asked, key=lambda x: x[0]), errors="surrogateescape")
    except ValueError:
        return url
    # a mark such as "#/item/2" or "#!item" is how some websites name a page
    return urlunsplit((scheme, where if usual else f"{where}:{port}", path, query, s.fragment if s.fragment.startswith(("/", "!")) else ""))


def bare(url: str) -> str:
    """With or without ``www.``: for what is only said about a page. An approval never rests on it."""
    return norm(url).replace("://www.", "://", 1)


def public(url: str) -> str | None:
    """The page of an address that people can be sent to: https, a host, the usual port, nobody's name in it and no way back in the path."""
    try:
        s = urlsplit(url.strip())
        good = s.scheme == "https" and bool(s.hostname) and not s.username and not s.password and s.port in (None, 443)
    except ValueError:
        return None
    way = s.path.lower().replace("%2e", ".") + "/"
    return norm(url.strip()) if good and "/../" not in way and "/./" not in way else None


def covers(url: str) -> str:
    """What an approval of this address holds for, in words for the page that lists it. Older approvals are read the same way."""
    s = urlsplit(norm(url))
    if s.hostname == "www.youtube.com":
        asked = dict(parse_qsl(s.query))
        if s.path == "/watch":
            return ("This video only. Another video needs its own approval." if asked.get("v") else
                    "This address names no video, so no link to a video counts by it. Propose the address of each video.")
        if s.path == "/playlist" and not asked.get("list"):
            return "This address names no playlist, so no link to a playlist counts by it. Propose the address of the playlist."
    return "This page only. A page below it, or another address behind the question mark, needs its own approval."


__all__ = ["COUNTERS", "bare", "covers", "norm", "public"]
