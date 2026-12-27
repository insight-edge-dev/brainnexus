"""May the words or the file of a text leave in a client's data export? (V4C24; ``core.commercial.privacy``.)

The one place of this rule: the library, collected texts, research and what was taken from research into the memory all ask here.
What is the client's own always goes out complete. What belongs to somebody else goes out only with a licence that holds today: it is
stated, another person approved the text, the licence was not changed after that, and its date has not passed. Everything else is
named with its source and the reason, without its words. To decide otherwise, change the two lists.
"""

from __future__ import annotations

OWN = ("own_property", "client_supplied")
LICENSED = ("licensed", "open_license")  # ``public_api_terms`` is in neither: the terms of a service allow to read, not to hand on


def why_not(basis: str | None, *, approved: bool = False, over: bool = False, changed: bool = False) -> str | None:
    """Why it stays here; None = the client gets it. ``over``: its date has passed or it was withdrawn; ``changed``: the licence was changed after the approval."""
    if basis in OWN:
        return None
    if not basis:
        return "nobody stated a licence for it"
    if basis not in LICENSED:
        return "material of somebody else without a licence to hand it on"
    if over:
        return "material of somebody else; its date has passed or it was withdrawn"
    if not approved:
        return "material of somebody else; another person has not approved it"
    return "material of somebody else; its licence was changed after the approval, another person must approve it again" if changed else None


__all__ = ["LICENSED", "OWN", "why_not"]
