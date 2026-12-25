"""Looks that their provider labels as a minor (Mission 44, owner decision of 2026-12-25; sandbox, pre-T00).

Such a look is never used: not chosen, not proposed, not set as a preference and not ordered; a client does not see it. Only
the provider's own words decide: the label, the type and the tags of the look. Nothing is derived from a picture, and a
person's name says nothing ("Boyd", "Kidman" and "Cowboy" are not a label). One pattern serves Python and PostgreSQL.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from typing import Any

from sqlalchemy import text

CODE = "LABELLED_AS_MINOR"
SAY = "The provider labels this look as a minor; it cannot be used."

_AGE = "(?:[0-9]|1[0-7])"
_YOUNG = "(?:boys?|girls?)"
# over "| label | type | tag | tag |" in small letters with every other character as one space; @ is a word boundary
_PATTERN = "|".join((
    rf"@{_AGE} ?(?:years?|yrs?|yo|y o)(?: old)?(?= \|| (?:old|boy|girl|in|with|wearing|avatar)@)",
    rf"@age[ds]? {_AGE}@",
    r"@(?:child|children|kids?|teens?|teenagers?|teenaged?|preteens?|toddlers?|schoolboys?|schoolgirls?)@",
    r"@(?:baby|babies)@(?! (?:blue|pink)@)",  # a colour is not a person
    rf"@(?:little|young|small|school) {_YOUNG}@",
    rf"@(?:a|an|the|this) (?:[a-z0-9]+ ){{0,3}}{_YOUNG}@",  # "a selfie of a girl"
    rf"\| (?:[a-z]+ )?{_YOUNG}(?= (?:\||in |with |wearing |at |on |by |from |sitting |standing |holding |next ))",
))
PYTHON = re.compile(_PATTERN.replace("@", r"\b"))
POSTGRES = _PATTERN.replace("@", r"\y")
# True for a look the provider labels as a minor; needs the parameter ``minor`` = POSTGRES
SQL = ("(kind = 'avatar' AND regexp_replace(lower('| ' || coalesce(name, '') || ' | ' || coalesce(person_type, '') || ' | ' ||"
       " array_to_string(tags, ' | ') || ' |'), '[^a-z0-9|]+', ' ', 'g') ~ :minor)")


def is_minor(label: str | None, kind: str | None = None, tags: Iterable[str] = ()) -> bool:
    said = "| " + " | ".join(str(x or "") for x in (label, kind, *tags)) + " |"
    return PYTHON.search(re.sub(r"[^a-z0-9|]+", " ", said.lower())) is not None


def labelled(x: Mapping[str, Any]) -> bool:
    """For an entry of the catalogue, or one of the provider's list as it was read."""
    return x.get("kind", "avatar") == "avatar" and is_minor(x.get("name"), x.get("person_type") or x.get("avatar_type"),
                                                            x.get("tags") or ())


def among(db: Any, ids: Iterable[str | None]) -> set[str]:
    """Which of these looks the stored catalogue labels as a minor. Read as the platform: a client's scope must not hide
    one. An error is not caught: what cannot be checked is not ordered."""
    from brain_nexus.core.clients import operator_tenant
    from brain_nexus.media import presenter_catalog as pc
    from brain_nexus.media.provider_selection import claim

    wanted = {x for x in ids if x and x != "mock-avatar"}
    if not wanted:
        return set()
    with db.scoped(operator_tenant()) as conn:
        claim(conn, operator_tenant(), platform=True)
        found = dict(conn.execute(text(f"SELECT person_id, bool_or({SQL}) FROM provider_people WHERE kind = 'avatar'"
                                       " AND person_id = ANY(:i) GROUP BY 1"), {"i": sorted(wanted), "minor": POSTGRES}).all())
    bad = {k for k, minor in found.items() if minor}
    if rest := wanted - set(found):  # an older list that is only in the file
        try:
            rows = ((pc.load_cache() or {}).get("avatars") or {}).get("items") or ()
        except pc.CatalogError:
            rows = ()
        bad |= {a["avatar_id"] for a in rows if a.get("avatar_id") in rest and labelled(a)}
    return bad
