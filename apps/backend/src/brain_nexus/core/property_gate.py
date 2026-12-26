"""May this work start for this property? One answer for every caller (Mission 45, task T16; migration 0067; sandbox).

A property has a switch per function: ``research``, ``content``, ``publishing``, ``analytics``, ``seo``, ``website``, ``cta``.
Work of a function starts only where the property is active and the switch is on. Nothing recorded means off.

* ``require`` is called by everything that starts work: automation runs (when queued and again when they start), the Central
  Brain's workflows, the production run, research collection, analytics imports and the publishing gate.
* Work that names a property is judged by that property. Work of the whole brand (its research, one content plan) needs one
  active property with the switch on, and goes on under that property. Sending something out is never brand-wide work:
  ``every=True`` then asks for the switch on every active property.
* ``route_refusal`` judges the exact way out (platform, account, format): a registered route decides by its mode. A
  property that existed before routes were registered (``carried_over``) and has none for that account goes on as before.
* ``destination_refusal`` answers whether a property may send people to an address (for the publishing gate and CTAs).

The switch is read inside the caller's transaction, right before the work, so that switching off also stops what waits.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import text

FUNCTIONS = ("research", "content", "publishing", "analytics", "seo", "website", "cta")
WORDS = {"research": "Research", "content": "Content production", "publishing": "Publishing", "analytics": "Analytics",
         "seo": "Search optimisation", "website": "Website", "cta": "Calls to action"}
ALL_ON = json.dumps({f: True for f in FUNCTIONS})  # for the synthetic brands of the demo and the scenarios
SWITCH_OFF, NOT_ACTIVE, NO_PROPERTY = "PROPERTY_SWITCH_OFF", "PROPERTY_NOT_ACTIVE", "PROPERTY_NOT_FOUND"
CODES = frozenset({SWITCH_OFF, NOT_ACTIVE, NO_PROPERTY})
# what a workflow of the Central Brain does; the others keep the platform itself in order and are no work of a property
WORKFLOW_FUNCTION = {
    "portfolio": "content", "schedule": "publishing", "think_tank": "content", "standard_pipeline": "content",
    "article": "website", "analytics": "analytics", "research": "research", "manual_evidence": "research",
    "calendar_entry_id": "content"}
B6F_FUNCTION = {"W13": "seo", "W15": "cta"}
HOLD, DENY = "HOLD", "DENY"


@dataclass(frozen=True)
class Answer:
    allowed: bool
    code: str | None = None
    message: str | None = None
    property_id: str | None = None  # the property the work goes on under

    @property
    def details(self) -> dict[str, Any]:
        return {"property_id": self.property_id}


class PropertyRefused(Exception):
    status = 409

    def __init__(self, a: Answer):
        super().__init__(a.message)
        self.code, self.message, self.details = str(a.code), str(a.message), a.details


def check(conn: Any, tenant_id: str, brand_id: str, function: str, property_id: str | None = None, *, every: bool = False,
          rehearsal: bool = False) -> Answer:
    """``rehearsal``: a test with mock providers may also run for a property that nobody has activated yet (a draft)."""
    if function not in FUNCTIONS:
        raise ValueError(f"unknown function {function!r}")
    rows = [dict(r) for r in conn.execute(text(
        "SELECT property_id, coalesce(name, slug) AS name, status, switches->>:f = 'true' AS is_on FROM properties"
        " WHERE tenant_id=:t AND brand_id=:b AND status <> 'archived' ORDER BY property_id"),
        {"f": function, "t": tenant_id, "b": brand_id}).mappings()]
    if property_id is not None:
        rows = [r for r in rows if r["property_id"] == property_id]
    if not rows:
        return Answer(False, NO_PROPERTY, "this brand has no property to work for", property_id)
    active = [r for r in rows if r["status"] == "active"]
    if not active:
        if rehearsal and (r := next((r for r in rows if r["status"] in ("draft", "requested")), None)):
            return Answer(True, property_id=r["property_id"])
        r = rows[0]
        return Answer(False, NOT_ACTIVE, f"“{r['name']}” is not active: a person activates it first", r["property_id"])
    ready = [r for r in active if r["is_on"]]
    if not ready or (every and len(ready) < len(active)):
        r = next(r for r in active if not r["is_on"])
        return Answer(False, SWITCH_OFF, f"{WORDS[function]} is switched off for “{r['name']}”", r["property_id"])
    return Answer(True, property_id=ready[0]["property_id"])


def require(conn: Any, tenant_id: str, brand_id: str, function: str, property_id: str | None = None, *, every: bool = False,
            rehearsal: bool = False) -> str:
    """The property the work goes on under, or ``PropertyRefused``."""
    a = check(conn, tenant_id, brand_id, function, property_id, every=every, rehearsal=rehearsal)
    if not a.allowed:
        raise PropertyRefused(a)
    return str(a.property_id)


def function_of(req: Any) -> str | None:
    """What a request to the Central Brain is work for; ``None`` for the workflows that are no work of a property."""
    if req.b6f is not None:
        return B6F_FUNCTION.get(req.b6f.workflow)
    for field, function in WORKFLOW_FUNCTION.items():
        if getattr(req, field, None) is not None:
            return function
    return "content" if req.platform in ("whatsapp", "youtube") else None


def route_refusal(conn: Any, tenant_id: str, property_id: str, *, platform: str, account_id: str | None, fmt: str,
                  automatic: bool, action: str = "publish") -> tuple[str, str] | None:
    """(HOLD | DENY, code) when the registered way out says no."""
    rows = conn.execute(text(
        "SELECT r.mode, r.format, p.carried_over FROM properties p LEFT JOIN property_routes r ON r.property_id = p.property_id"
        " AND r.platform = :pl AND r.account_id = :a AND r.action = :ac WHERE p.tenant_id = :t AND p.property_id = :p"),
        {"t": tenant_id, "p": property_id, "pl": platform, "a": account_id, "ac": action}).mappings().all()
    known = [r for r in rows if r["mode"] is not None]
    if not known:
        return None if rows and rows[0]["carried_over"] else (DENY, "ROUTE_NOT_REGISTERED")
    route = next((r for r in known if r["format"] == fmt), None)
    if route is None:
        return DENY, "ROUTE_NOT_REGISTERED"
    if route["mode"] == "off":
        return DENY, "ROUTE_OFF"
    return (HOLD, "ROUTE_MANUAL_ONLY") if automatic and route["mode"] != "automatic" else None


def _place(url: str) -> tuple[str, str] | None:
    u = urlsplit(url.strip())
    if u.scheme != "https" or not u.hostname or u.username or u.password or u.port not in (None, 443):
        return None
    return u.hostname.lower().rstrip("."), (u.path or "/").rstrip("/") or "/"


def destination_refusal(conn: Any, tenant_id: str, property_id: str, url: str) -> str | None:
    """``None``: the address is an approved destination of this property, or lies below one on the same host."""
    want = _place(url)
    if want is None or "/../" in want[1] + "/" or "%2e" in want[1].lower():
        return "DESTINATION_INVALID"
    for ok in conn.execute(text("SELECT url FROM property_destinations WHERE tenant_id=:t AND property_id=:p AND"
                                " state='approved'"), {"t": tenant_id, "p": property_id}).scalars():
        have = _place(ok)
        if have and have[0] == want[0] and (have[1] == "/" or want[1] == have[1] or want[1].startswith(have[1] + "/")):
            return None
    return "DESTINATION_NOT_APPROVED"


__all__ = ["ALL_ON", "Answer", "CODES", "DENY", "FUNCTIONS", "HOLD", "PropertyRefused", "WORDS", "check", "destination_refusal",
           "function_of", "require", "route_refusal"]
