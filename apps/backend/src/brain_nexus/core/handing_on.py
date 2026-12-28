"""May the words or the file of a text leave in a client's data export? (V4C24; ``core.commercial.privacy``.)

The one place of this rule: the library, collected texts, research and what was taken from research into the memory all ask here.
What the client gave as its own always goes out complete. What belongs to somebody else goes out only with a licence that holds today:
it is stated, another person approved the text, neither the licence nor its date was changed after that, and the date has not passed.
A text that one person declared to be the client's own only later waits for another person too. Everything else is named with its
source and the reason, without its words. To decide otherwise, change the two lists.
"""

from __future__ import annotations

OWN = ("own_property", "client_supplied")
LICENSED = ("licensed", "open_license")  # ``public_api_terms`` is in neither: the terms of a service allow to read, not to hand on

CHANGED = ("what was stated about its licence was changed and nobody else has approved it since; when it was approved before the change, "
           "delete it, add it again with this licence and let another person approve it")


def why_not(basis: str | None, *, approved: bool = False, over: bool = False, changed: bool = False) -> str | None:
    """Why it stays here; None = the client gets it. ``over``: its date has passed or it was withdrawn; ``changed``: what was stated about
    the licence was changed, and nobody else approved the text since."""
    if basis in OWN:
        return CHANGED if changed else None
    if not basis:
        return "nobody stated a licence for it"
    if basis not in LICENSED:
        return "material of somebody else without a licence to hand it on"
    if over:
        return "material of somebody else; its date has passed or it was withdrawn"
    if not approved:
        return "material of somebody else; another person has not approved it"
    return CHANGED if changed else None


__all__ = ["LICENSED", "OWN", "why_not"]
