"""The official rules of each platform: who looked, on which day, and what follows from them for us (Mission 46, G46-01; PROPOSED).

Two topics per platform: what may be posted, and how posts may be made and sent. Two records, kept apart:

* ``platforms/platform_rules_seen.json``: what our AI saw on the pages, with the day and the digest of the page. It is a preparation
  and never counts. A page nobody could read has no day.
* The brand's registry ``platform_rules``: a person of the client records a look (address, day, digest, what follows in own words) and
  another person approves it. Only this counts. The newest entry decides; taking it back holds at once.

A real release by hand and a send of the system itself need both topics of the platform: approved, not older than ``MAX_DAYS`` days
(or than the earlier last day the record names), and not changed after the piece was approved. A rehearsal that starts by hand is not
asked: it publishes nothing. The same gate asks what stands on the pages the piece leads to (``core.guardian.page_content``): one gate
for everything a real release needs besides the approval. The permission of the real account is a separate matter (``property_routes``) and is not replaced by this.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Mapping
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import Connection, text

from brain_nexus.core.contracts import PublishRequest, format_utc
from brain_nexus.core.guardian import page_content
from brain_nexus.publishing import day_limit
from brain_nexus.publishing.registries.growth import words

REGISTRY = "platform_rules"
MAX_DAYS = 90  # PROPOSED: a look counts for one quarter
TOPICS = {"content": "What may be posted", "tools": "How posts may be made and sent"}
_META = frozenset({"transparency.meta.com", "developers.facebook.com"})
HOSTS: dict[str, frozenset[str]] = {  # the rules are read at the platform itself, never at a third place
    "whatsapp": frozenset({"www.whatsapp.com", "faq.whatsapp.com", "business.whatsapp.com"}) | _META,
    "youtube": frozenset({"support.google.com", "developers.google.com", "www.youtube.com", "policies.google.com"}),
    "x": frozenset({"x.com", "help.x.com", "docs.x.com", "developer.x.com"}),
    "instagram": frozenset({"www.instagram.com", "help.instagram.com", "about.instagram.com"}) | _META,
    "facebook": frozenset({"www.facebook.com"}) | _META,
    "telegram": frozenset({"telegram.org", "core.telegram.org"}),
    "google_seo": frozenset({"developers.google.com", "support.google.com"}),
}
UNKNOWN, TOO_OLD, CHANGED = "PLATFORM_RULES_UNKNOWN", "PLATFORM_RULES_TOO_OLD", "PLATFORM_RULES_CHANGED"
SENTENCE = {UNKNOWN: "nobody has recorded and approved what the official rules of this platform ask for, so nothing goes out for real",
            TOO_OLD: "the last look at the official rules of this platform is too old; somebody has to read them again first",
            CHANGED: "what the official rules of this platform ask for changed after this piece was approved; it has to be approved again"}
REAL_SENTENCE = {**SENTENCE, **page_content.SENTENCE}
CALLS = ("allowed", "not_allowed")
SHA = re.compile(r"[0-9a-f]{64}")


def value(subject: str, v: Mapping[str, Any]) -> dict[str, Any]:
    """One look at one page. Raises ``ValueError`` with the sentence for the person who fills it in."""
    platform, _, topic = subject.partition(":")
    if platform not in HOSTS or topic not in TOPICS:
        raise ValueError("name the platform and the topic, for example youtube:content")
    url = v.get("source_url")
    try:
        u = urlsplit(url if isinstance(url, str) and len(url) <= 500 else "")
        good = u.scheme == "https" and u.hostname in HOSTS[platform] and not u.username and not u.password and u.port in (None, 443)
    except ValueError:
        good = False
    if not good:
        raise ValueError(f"give the https address of the rule page at the platform itself ({', '.join(sorted(HOSTS[platform]))})")
    try:
        day = date.fromisoformat(str(v.get("looked_on")))
        until = date.fromisoformat(str(v["until"])) if v.get("until") else day + timedelta(days=MAX_DAYS)
    except ValueError:
        raise ValueError("give the day somebody read the page (YYYY-MM-DD)") from None
    today = datetime.now(timezone.utc).date() + timedelta(days=1)  # the day may have begun already where the person is
    if not today - timedelta(days=MAX_DAYS) <= day <= today:
        raise ValueError(f"the day of the look is within the last {MAX_DAYS} days and not in the future")
    if not day <= until <= day + timedelta(days=MAX_DAYS):
        raise ValueError(f"a look counts for at most {MAX_DAYS} days")
    if not isinstance(v.get("sha256"), str) or not SHA.fullmatch(v["sha256"]):
        raise ValueError("give the fingerprint of the page as it was read (64 characters)")
    out = {"source_url": url, "looked_on": day.isoformat(), "until": until.isoformat(), "sha256": v["sha256"],
           "follows": words(v, "follows", 20, 800, "what follows for us, in own words")}
    if (scope := words(v, "applies_to", 3, 200, "for which region, account or content it counts", True)):
        out["applies_to"] = scope
    if (calls := v.get("trading_calls")) is not None:  # Mission 47: absent means that nobody knows, and then none goes out
        if topic != "content" or calls not in CALLS:
            raise ValueError("say for what may be posted whether trading signals are allowed or not allowed")
        out["trading_calls"] = calls
    return out


@lru_cache(maxsize=1)
def seen() -> dict[tuple[str, str], dict[str, Any]]:
    """What our AI saw: a preparation for the person who reads the page, never a record that counts."""
    raw = json.loads((Path(__file__).parent / "platforms" / "platform_rules_seen.json").read_text(encoding="utf-8"))
    return {(s["platform"], s["topic"]): s for s in raw["seen"]}


def entries(conn: Connection, tenant: str, brand: str, platforms: list[str]) -> dict[tuple[str, str], list[dict[str, Any]]]:
    """Every recorded look of these platforms, the newest first."""
    before = conn.execute(text("SELECT current_setting('app.brand_id', true)")).scalar() or ""
    conn.execute(text("SELECT set_config('app.brand_id', :b, true)"), {"b": brand})
    rows = conn.execute(text(
        "SELECT e.entry_id, e.subject_key, e.action, e.value, e.author_id, e.created_at, r.decision, r.reviewer_id, r.created_at AS reviewed_at,"
        " (e.value->>'until')::date < current_date AS over FROM registry_entries e LEFT JOIN registry_reviews r ON r.entry_id=e.entry_id"
        " WHERE e.tenant_id=:t AND e.brand_id=:b AND e.registry='platform_rules' AND e.subject_key = ANY(:k) AND NOT e.synthetic"
        " ORDER BY e.created_at DESC, e.entry_id DESC"),
        {"t": tenant, "b": brand, "k": [f"{p}:{t}" for p in platforms for t in TOPICS]}).mappings().all()
    conn.execute(text("SELECT set_config('app.brand_id', :b, true)"), {"b": before})
    out: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for r in rows:
        platform, _, topic = r["subject_key"].partition(":")
        out.setdefault((platform, topic), []).append(dict(r))
    return out


def _counts(e: Mapping[str, Any]) -> bool:
    return e["action"] == "RECORD" and e["decision"] == "APPROVED"


def state(found: list[dict[str, Any]], approved_at: datetime | None = None) -> str | None:
    """``None``: the rules are known. Otherwise the code of what is missing. ``found``: the looks of one topic, the newest first."""
    if not found or not _counts(found[0]):
        return UNKNOWN  # also while a newer look waits for the second person: two looks may say different things
    now = found[0]
    if now["over"]:
        return TOO_OLD
    if approved_at is not None and now["reviewed_at"] > approved_at:
        at_that_time = next((e for e in found[1:] if _counts(e) and e["reviewed_at"] <= approved_at), None)
        said = ("source_url", "follows", "applies_to", "trading_calls")
        if at_that_time and any(at_that_time["value"].get(k) != now["value"].get(k) for k in said):
            return CHANGED  # a new day with the same conclusions changes nothing for an approved piece
    return None


def _approved_at(conn: Connection, tenant: str, approval: Any) -> datetime | None:
    if not approval:
        return None
    return conn.execute(text("SELECT max(created_at) FROM approval_signoffs WHERE tenant_id=:t AND approval_id=CAST(:a AS uuid) AND"
                             " decision='approve'"), {"t": tenant, "a": str(approval)}).scalar()


def refusal(conn: Connection, tenant: str, brand: str, platform: str, approval: Any = None) -> str | None:
    """Why nothing may go out on this platform for real, or ``None``."""
    if platform not in HOSTS:
        return UNKNOWN
    found, at = entries(conn, tenant, brand, [platform]), _approved_at(conn, tenant, approval)
    codes = [c for t in TOPICS if (c := state(found.get((platform, t), []), at))]
    return next((c for c in (UNKNOWN, TOO_OLD, CHANGED) if c in codes), None)


def release_refusal(conn: Connection, tenant: str, brand: str, platform: str, approval: Any, links: Iterable[str]) -> str | None:
    """Why this piece may not go out for real: the rules of the platform, then the pages it leads to. ``REAL_SENTENCE`` says it."""
    return refusal(conn, tenant, brand, platform, approval) or page_content.refusal(conn, tenant, brand, links)


def automatic_refusal(conn: Connection, req: PublishRequest) -> str | None:
    """Asked for every send of the system itself on a way out registered as automatic, like ``day_limit.unknown``."""
    s, r = req.route.scope, req.route
    if r.format not in day_limit.automatic_formats(conn, s.tenant_id, r.account_id):
        return None
    return release_refusal(conn, s.tenant_id, s.brand_id or "", r.platform, req.approval_id, req.destinations)


def view(db: Any, tenant: str, brand: str) -> dict[str, Any]:
    """Every platform and topic: what our AI saw, what the people of the client recorded, and whether it counts today."""
    from brain_nexus.publishing.platforms.descriptors import DESCRIPTORS

    with db.scoped(tenant, brand) as conn:
        found = entries(conn, tenant, brand, list(HOSTS))
    items = []
    for platform in HOSTS:
        for topic, label in TOPICS.items():
            rows, look = found.get((platform, topic), []), seen().get((platform, topic))
            now, code = (rows[0] if rows else None), state(rows)
            record = None
            if now is not None and now["action"] == "RECORD":
                record = {"entry_id": str(now["entry_id"]), "status": {"APPROVED": "ACTIVE", "REJECTED": "REJECTED"}.get(now["decision"] or "", "PENDING_REVIEW"),
                          "value": dict(now["value"]), "recorded_by": now["author_id"], "recorded_at": format_utc(now["created_at"]),
                          "reviewed_by": now["reviewer_id"], "reviewed_at": format_utc(now["reviewed_at"]) if now["reviewed_at"] else None}
            items.append({"platform": platform, "platform_label": DESCRIPTORS[platform].label, "in_use": DESCRIPTORS[platform].state == "ENABLED_PLANNING",
                          "topic": topic, "topic_label": label, "subject_key": f"{platform}:{topic}", "hosts": sorted(HOSTS[platform]),
                          "seen": look, "record": record, "hold": code, "why": SENTENCE[code] if code else None})
    return {"brand_id": brand, "max_days": MAX_DAYS, "items": items}


__all__ = ["CHANGED", "HOSTS", "MAX_DAYS", "REAL_SENTENCE", "REGISTRY", "SENTENCE", "TOO_OLD", "TOPICS", "UNKNOWN", "automatic_refusal", "entries", "refusal", "release_refusal", "seen", "state",
           "value", "view"]
