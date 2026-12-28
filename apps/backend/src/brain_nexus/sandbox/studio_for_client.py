"""Mission 45: what the studio's answers tell somebody who is signed in for a client.

Who presents, which engine and why stay. What a supplier takes for it, where that price comes from, how much is left on the platform's
own account and which company it is do not: that is for the platform (``core.clients.sees_supplier_costs`` says the same for the content page).
The whole amount stays for the person of the client who may approve that spending; ``/client-spending/offer`` asks for the confirmation.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import is_client_person
from brain_nexus.core.service_names import plain
from brain_nexus.media.client_spending import ClientSpending

WHY = "which engines the platform uses and what they cost is kept by the platform team"
_BY_A_PERSON = "chosen by a person: "  # what follows was written by somebody and stays as it is
_SAID: tuple[tuple[re.Pattern[str], str], ...] = tuple((re.compile(a), b) for a, b in (
    (r"costs up to \d+ microcredits, \d+ are left", "is over the limit given for this piece"),
    (r"costs more than is left for this piece", "is over the limit given for this piece"),
    (r"up to \d+ microcredits, \d+ left for this piece", "over the limit given for this piece"),
    (r"needs \d+ credits, \d+ are left", "cannot be used for a piece of this length now"),
    (r"the owner has not verified a price for it", "is not open for real generation yet"),
    (r"economy quality: the cheap(?:er presenter|est model) first", "economy quality"),
    (r"fast, at (?:half|a quarter of|a third of) the price", "fast"),
    (r"\bEleven (?=v\d)", "voice model "),
))


def outside(p: Principal) -> bool:
    """Signed in for a client. A platform administrator who looks at one client is not: that view has no session of the client."""
    return is_client_person(p)


def said(x: Any) -> Any:
    if isinstance(x, Mapping):
        return {k: said(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [said(v) for v in x]
    if not isinstance(x, str) or " " not in x or x.startswith(_BY_A_PERSON):  # an id or a code stays: the page sends it back
        return x
    for old, new in _SAID:
        x = old.sub(new, x)
    return plain(x)


def _person(c: Mapping[str, Any] | None) -> dict[str, Any] | None:
    return c and {**c, **{k: said(c[k]) for k in ("reasons", "needed_for_real", "warning") if k in c}}


def proposal(plan: Mapping[str, Any]) -> dict[str, Any]:
    """Who presents and speaks, and why: also for a choice that was stored earlier with other words."""
    out = {**plan, **{k: said(plan[k]) for k in ("engine", "model", "notes", "needed_for_real") if k in plan},
           **{k: _person(plan[k]) for k in ("avatar", "voice") if k in plan},
           "passed_over": [{**x, "reason": said(x["reason"])} for x in plan["passed_over"]],
           "candidates": {k: [_person(c) for c in v] for k, v in plan["candidates"].items()}}
    if out.get("engine"):
        out["engine"]["provider_id"] = None
    return out


def selection(s: Mapping[str, Any]) -> dict[str, Any]:
    return {**s, "result": proposal(s["result"])}


def estimate(p: Principal, e: Mapping[str, Any]) -> dict[str, Any]:
    """What the piece is made of, and whether it stays within the limit that was given; no price, and the whole amount only for who may
    approve spending for the client."""
    total = {} if ClientSpending.may_approve(p) else dict.fromkeys(
        ("expected_microcredits", "highest_microcredits", "expected_usd", "highest_usd", "complete"))
    return {**e, "lines": [{**x, "engine": x["engine"] and plain(x["engine"]), "provider_id": None, "price": None, "expected_microcredits": None,
                            "highest_microcredits": None, "reasons": said(x["reasons"])} for x in e["lines"]],
            **total, "not_known": [], "not_confirmed": [], "credits": None, "assumed": said(e["assumed"]),
            "needed_for_real": said(e["needed_for_real"]), "amounts_visible": False}


__all__ = ["WHY", "estimate", "outside", "proposal", "said", "selection"]
