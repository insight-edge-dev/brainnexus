"""Every link of a publication leads to a registered page (Mission 45; G46-10).

A page counts when a person recorded it in the destination registry and another person approved it
(``publishing.registries``), or approved it as a destination of one of the brand's properties (``property_destinations``,
launch page): nobody approves the same page twice. A property set up in the launch page sends people only to its own
approved destinations. The gate asks here: a text that links to anything else is not published. Tracking tags of a
link (``utm_…``) do not matter; everything else does.
"""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from sqlalchemy import Connection, text

from brain_nexus.core import property_gate

NOT_REGISTERED = "DESTINATION_NOT_REGISTERED"
NO_LINKS = "LINKS_NOT_ALLOWED"
NO_LINKS_TEXT = "the approved link rule of this platform says that a text has no link: leave the link out, or use another platform"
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


def _registry(conn: Connection, tenant: str, brand: str) -> dict[str, dict[str, Any] | None]:
    """What the destination registry says about each page; ``None``: recorded there, but not approved now. The newest entry
    of a page decides, so a revocation counts at once."""
    before = conn.execute(text("SELECT current_setting('app.brand_id', true)")).scalar() or ""
    conn.execute(text("SELECT set_config('app.brand_id', :b, true)"), {"b": brand})
    rows = conn.execute(text(
        "SELECT e.entry_id, e.subject_key, e.action, e.value, r.decision FROM registry_entries e LEFT JOIN registry_reviews r"
        " ON r.entry_id = e.entry_id WHERE e.tenant_id=:t AND e.brand_id=:b AND e.registry='destination' AND NOT e.synthetic"
        " ORDER BY e.created_at DESC, e.entry_id DESC"), {"t": tenant, "b": brand}).mappings().all()
    conn.execute(text("SELECT set_config('app.brand_id', :b, true)"), {"b": before})
    out: dict[str, dict[str, Any] | None] = {}
    for r in rows:
        good = r["action"] == "RECORD" and r["decision"] == "APPROVED"
        out.setdefault(norm(r["subject_key"]), {"url": r["subject_key"], "entry_id": str(r["entry_id"]),
                                                "regulated": bool((r["value"] or {}).get("regulated")),
                                                "purpose": (r["value"] or {}).get("purpose")} if good else None)
    return out


def active(conn: Connection, tenant: str, brand: str) -> dict[str, dict[str, Any]]:
    """The approved pages of a brand by their one spelling: {page: {"url", "entry_id", "regulated", "purpose"}}. A page approved for
    one of its properties counts too (without an entry and without a purpose), unless the registry took that page back."""
    out = _registry(conn, tenant, brand)
    for url in conn.execute(text("SELECT url FROM property_destinations WHERE tenant_id=:t AND brand_id=:b AND state='approved'"),
                            {"t": tenant, "b": brand}).scalars():
        out.setdefault(norm(url), {"url": url, "entry_id": None, "regulated": False, "purpose": None})
    return {page: x for page, x in out.items() if x is not None}


def unregistered(conn: Connection, tenant: str, brand: str, urls: list[str] | tuple[str, ...],
                 property_id: str | None = None) -> list[str]:
    """The links that may not be published. With a property that was set up in the launch page, only its own approved
    destinations count; one that worked before (``carried_over``) uses the pages of the brand."""
    if not urls:
        return []
    own = property_id is not None and conn.execute(text(
        "SELECT NOT carried_over FROM properties WHERE tenant_id=:t AND property_id=:p"), {"t": tenant, "p": property_id}).scalar()
    if not own:
        known = active(conn, tenant, brand)
        return [u for u in urls if norm(u) not in known]
    taken_back = {page for page, x in _registry(conn, tenant, brand).items() if x is None}
    return [u for u in urls if norm(u) in taken_back
            or property_gate.destination_refusal(conn, tenant, str(property_id), norm(u)) is not None]


def no_links(conn: Connection, tenant: str, brand: str, platform: str, urls: list[str] | tuple[str, ...]) -> bool:
    """The brand's approved link rule says that this platform takes no links (T049). Only another approved rule lifts it: one
    person who revokes the entry does not."""
    if not urls:
        return False
    before = conn.execute(text("SELECT current_setting('app.brand_id', true)")).scalar() or ""
    conn.execute(text("SELECT set_config('app.brand_id', :b, true)"), {"b": brand})
    allowed = conn.execute(text(
        "SELECT e.value->>'links_allowed' FROM registry_entries e JOIN registry_reviews r ON r.entry_id = e.entry_id AND"
        " r.decision='APPROVED' WHERE e.tenant_id=:t AND e.brand_id=:b AND e.registry='link_rule' AND e.subject_key=:p AND"
        " e.action='RECORD' AND NOT e.synthetic ORDER BY e.created_at DESC, e.entry_id DESC LIMIT 1"),
        {"t": tenant, "b": brand, "p": platform}).scalar()
    conn.execute(text("SELECT set_config('app.brand_id', :b, true)"), {"b": before})
    return allowed == "false"


def sentence(urls: list[str]) -> str:
    return ("the text links to a page that is not registered for this brand: " + ", ".join(u[:120] for u in urls[:3])
            + ". Record it under Destination verification or as a destination of the property; another person approves it")


__all__ = ["NOT_REGISTERED", "NO_LINKS", "NO_LINKS_TEXT", "active", "links", "no_links", "norm", "sentence", "unregistered"]
