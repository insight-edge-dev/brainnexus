"""Every link of a publication leads to a registered page (Mission 45; official operation destination-enroll).

A page counts when a person recorded it in the destination registry and another person approved it
(``publishing.registries``). The gate asks here: a text that links to anything else is not published. Tracking tags of a
link (``utm_…``) do not matter; everything else does.
"""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from sqlalchemy import Connection, text

NOT_REGISTERED = "DESTINATION_NOT_REGISTERED"
_TAGS = re.compile(r"(?:utm_[a-z]+|gclid|fbclid)")
# what a platform turns into a link: an address with its scheme, "www.…", or a bare name such as example.com/page
_LINK = re.compile(r"(?:https?://|(?<![\w@.-])www\.)[^\s<>\"'“”]+"
                   r"|(?<![\w@./-])(?:[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?\.)+"
                   r"(?:com|org|net|info|biz|in|co|io|ai|app|me|shop|store|online|site|link|ly)(?![\w-])(?:/[^\s<>\"'“”]*)?", re.ASCII)


def norm(url: str) -> str:
    """One spelling for the same page. An address nobody can read stays as it is and matches nothing."""
    u = url if "://" in url else f"https://{url}"
    try:
        s = urlsplit(u)
        host, port = (s.hostname or "").lower(), s.port
    except ValueError:
        return url
    query = urlencode([(k, v) for k, v in parse_qsl(s.query, keep_blank_values=True) if not _TAGS.fullmatch(k.lower())])
    where = f"{s.username}@{host}" if s.username else host  # "https://known.example@other.example" is not known.example
    return urlunsplit((s.scheme.lower(), where + (f":{port}" if port not in (None, 443) else ""), s.path.rstrip("/"), query, ""))


def links(content: Any) -> list[str]:
    """Every link in the words of a job, each once, in reading order."""
    if isinstance(content, dict):
        found = [x for v in content.values() for x in links(v)]
    elif isinstance(content, (list, tuple)):
        found = [x for v in content for x in links(v)]
    else:
        found = [m.group().rstrip(".,;:!?)]}*_~।") for m in _LINK.finditer(content)] if isinstance(content, str) else []
    return list({norm(x): x for x in reversed(found)}.values())[::-1]


def active(conn: Connection, tenant: str, brand: str) -> dict[str, dict[str, Any]]:
    """The approved pages of a brand by their one spelling: {page: {"url", "entry_id", "regulated", "purpose"}}. The newest entry of a
    page decides, so a revocation counts at once."""
    before = conn.execute(text("SELECT current_setting('app.brand_id', true)")).scalar() or ""
    conn.execute(text("SELECT set_config('app.brand_id', :b, true)"), {"b": brand})
    rows = conn.execute(text(
        "SELECT e.entry_id, e.subject_key, e.action, e.value, r.decision FROM registry_entries e LEFT JOIN registry_reviews r"
        " ON r.entry_id = e.entry_id WHERE e.tenant_id=:t AND e.brand_id=:b AND e.registry='destination' AND NOT e.synthetic"
        " ORDER BY e.created_at DESC, e.entry_id DESC"), {"t": tenant, "b": brand}).mappings().all()
    conn.execute(text("SELECT set_config('app.brand_id', :b, true)"), {"b": before})
    out: dict[str, dict[str, Any]] = {}
    seen: set[str] = set()
    for r in rows:
        if (page := norm(r["subject_key"])) in seen:
            continue
        seen.add(page)
        if r["action"] == "RECORD" and r["decision"] == "APPROVED":
            out[page] = {"url": r["subject_key"], "entry_id": str(r["entry_id"]), "regulated": bool((r["value"] or {}).get("regulated")),
                         "purpose": (r["value"] or {}).get("purpose")}
    return out


def unregistered(conn: Connection, tenant: str, brand: str, urls: list[str] | tuple[str, ...]) -> list[str]:
    if not urls:
        return []
    known = active(conn, tenant, brand)
    return [u for u in urls if norm(u) not in known]


def sentence(urls: list[str]) -> str:
    return ("the text links to a page that is not registered for this brand: " + ", ".join(u[:120] for u in urls[:3])
            + ". Record it under Destination verification; another person approves it")


__all__ = ["NOT_REGISTERED", "active", "links", "norm", "sentence", "unregistered"]
