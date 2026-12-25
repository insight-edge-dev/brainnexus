"""Three stock presenters for business and finance pieces (Mission 44, operator OP-11, beyond RC4). Offline and pure.

Works on the cached HeyGen list only and on nothing but HeyGen's own words: the look's tags and its name. It never looks
at a face, and a first name is not taken as a statement about where somebody comes from. When no tag and no name says
"Indian" (or "South Asian"), the answer says so instead of guessing. The owner decides from the previews; a
recommendation is no consent.

``by_given_name`` is a separate list for looking at pictures: looks whose given name is common in India. That is a filter on
a word and says nothing about the person; every place that shows it says so.

A candidate must work with Avatar 6 (premium). Looks that also work with Avatar 3 come first, because the comparison clip
then shows the same person. Same list, same answer.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any

BUSINESS = ("business", "professional", "corporate", "finance", "financial", "office", "suit", "blazer", "formal",
            "executive", "news", "anchor", "consultant", "advisor", "manager", "ceo", "meeting", "conference")
UNFIT = ("kid", "kids", "child", "children", "baby", "teen", "teenager", "cartoon", "anime", "animated", "gym", "fitness",
         "sport", "sports", "beach", "swimwear", "party", "costume", "chef", "doctor", "nurse", "santa", "halloween",
         "christmas", "pajamas")
INDIAN = ("indian", "india", "south asian")
GIVEN_NAMES = frozenset("""aarav aarti aditi aditya aisha amit ananya anika anita anjali anya arjun deepak dev devika divya
gaurav imran isha ishaan kabir karan kavita kavya kiran lakshmi leela manish maya meera mira mohan neha nikhil nisha pooja
priya rahul raj rajesh rani ravi riya rohan rohit sameer samir sanjay shreya sunil sunita suresh swati tara uma vidya
vihaan vijay vikram vivek zara zoya""".split())
GIVEN_NAME_NOTE = ("Given name common in India: a filter on the name only. HeyGen does not state where a presenter is from, so "
                   "please judge from the picture.")
PREMIUM, ECONOMY = "heygen-avatar-6", "avatar_iii"


def _said(a: Mapping[str, Any], words: Sequence[str]) -> list[str]:
    """Where HeyGen itself uses one of the words: ``tag "Business"`` or ``name "Business Anna"``."""
    out = []
    for kind, value in [*(("tag", t) for t in a.get("tags") or ()), ("name", a.get("name") or "")]:
        text = f" {re.sub(r'[^a-z0-9]+', ' ', value.lower()).strip()} "
        # "American Indian" / "West Indian" state something else
        if words is INDIAN:
            text = re.sub(r" (american|west|red|native) indian ", " ", text)
        if any(f" {w} " in text for w in words):
            out.append(f'{kind} "{value}"')
    return out


def by_given_name(avatars: Sequence[Mapping[str, Any]], *, per_name: int = 4) -> list[Mapping[str, Any]]:
    """Avatar 6 looks with a picture and one of ``GIVEN_NAMES``: business words first, then Avatar 3 support."""
    names: dict[str, list[Mapping[str, Any]]] = {}
    for a in avatars:
        first = (str(a.get("name") or "").lower().split() or [""])[0]
        if first in GIVEN_NAMES and PREMIUM in (a.get("supported_api_engines") or ()) and a.get("preview_image_url") and \
                a.get("status") in (None, "completed") and not _said(a, UNFIT):
            names.setdefault(first, []).append(a)
    return [a for n in sorted(names) for a in sorted(names[n], key=lambda a: (
        not _said(a, BUSINESS), " front" not in f" {str(a['name']).lower()} ", ECONOMY not in a["supported_api_engines"],
        str(a["name"]).lower(), a["avatar_id"]))[:per_name]]


def recommend(avatars: Sequence[Mapping[str, Any]], *, count: int = 3, complete: bool | None = True) -> dict[str, Any]:
    """``complete``: whether ``avatars`` is HeyGen's whole list (``None``: not recorded)."""
    found = []
    for a in avatars:
        engines = a.get("supported_api_engines") or ()
        if PREMIUM not in engines or a.get("status") not in (None, "completed") or _said(a, UNFIT):
            continue
        work = _said(a, BUSINESS)
        if not work:
            continue
        found.append((a, work, _said(a, INDIAN), ECONOMY in engines))
    found.sort(key=lambda x: (not x[3], not x[2], not (x[0].get("preview_image_url") or x[0].get("preview_video_url")),
                              -len(x[1]), str(x[0].get("name")).lower(), x[0]["avatar_id"]))
    items, people = [], set()
    # an Indian presenter first when HeyGen states one, also when only Avatar 6 supports it
    for a, work, indian, both in sorted(found, key=lambda x: not x[2]):
        person = a.get("group_id") or a["avatar_id"]
        if person in people or len(items) >= count:
            continue
        people.add(person)
        items.append({"avatar_id": a["avatar_id"], "name": a.get("name") or "", "business_evidence": work[:4],
                      "indian_evidence": indian[:4], "avatar_3": both, "gender": a.get("gender"),
                      "orientation": a.get("preferred_orientation"), "preview_image_url": a.get("preview_image_url"),
                      "preview_video_url": a.get("preview_video_url")})
    notes = [] if complete or not avatars else [
        f"Chosen from the {len(avatars):,} looks that were read. " + (
            "HeyGen has more, so a better one may be missing." if complete is False else
            "Whether HeyGen has more was not recorded; read the accounts again.")]
    if avatars and not any(a.get("tags") for a in avatars):
        notes.append("HeyGen gives no tags for these looks, so only their names could be used.")
    if not any(x[2] for x in found):
        notes.append("No professional look in the list is described as Indian by HeyGen's own tags or names, so none is "
                     "claimed. Please look at the previews.")
    if len(items) < count:
        notes.append(f"Only {len(items)} looks work with Avatar 6 and are described as business or professional.")
    if items and not all(x["avatar_3"] for x in items):
        notes.append("A look without Avatar 3 needs a second look for the Avatar 3 comparison.")
    return {"items": items, "considered": len(avatars), "suitable": len(found), "notes": notes}


__all__ = ["GIVEN_NAME_NOTE", "by_given_name", "recommend"]
