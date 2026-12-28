"""What a piece asks for, where a channel was found, and the details of a page or a figure (Mission 45, PROPOSED where it goes beyond RC4).

Entries of the brand's registries: one person records, another one approves, a withdrawal applies at once.

* ``next_step``: the purpose of a piece, what its reader can do next, the words that say it, and the registered page. "None" is a full
  answer: a piece that only informs asks for nothing. A regulated page needs the notice that stands beside the link.
* ``discovery``: one person looked for a channel at one place with these words on one day. Found or not found, and the place in that
  list. It is one look, never a rank of the channel, and nothing is concluded from it.
* ``audience``: one person looked at the figures and answers of a channel and says until when its audience is not tired of posts. Without
  such an entry in force nothing goes out there by itself (``publishing.day_limit``); taking it back holds at once.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Mapping
from datetime import date, datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import Connection, text

PURPOSES = {"none": "Informs only", "resource": "Offers something to read or use", "comparison": "Helps to compare",
            "inquiry": "Invites a question", "registration": "Invites to register", "follow": "Invites to follow one of our channels"}
WHERE = {"text": "In the text", "description": "In the description", "spoken": "Spoken or shown in the video"}
PLACES = {"whatsapp": frozenset({"text"}), "youtube": frozenset({"description", "spoken"})}
PIECE = re.compile(r"(pr|ar)-[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
CHANNEL_PAGES = {"whatsapp": (frozenset({"whatsapp.com", "www.whatsapp.com"}), "/channel/"),
                 "youtube": (frozenset({"youtube.com", "www.youtube.com"}), "/")}
AUDIENCE_DAYS = 31  # a look at the audience is no answer for longer
# following is voluntary: nothing is withheld from somebody who does not
FORCED = re.compile(r"\b(must|have to|need to|required to) (join|follow|subscribe)|\b(join|follow|subscribe) (to|and) (unlock|win|get paid)"
                    r"|\bonly (for )?(members|followers|subscribers)\b|जुड़ना (ज़रूरी|जरूरी|अनिवार्य)", re.IGNORECASE)
LANGUAGE = re.compile(r"[a-z]{2}")
PAGE_FORMS = frozenset({"payment", "sign_in", "personal_data"})  # ``core.guardian.page_content.FORMS``
LOCALE = re.compile(r"[a-z]{2}(-[A-Z]{2})?")
# words that press the reader or promise a result: no honest invitation needs them
PRESSING = re.compile(r"\b(guarantee[ds]?|risk[- ]?free|100 ?%|act now|hurry|last chance|don'?t miss|only today|before it'?s too late|limited time"
                      r"|get rich|double your|everyone is (joining|buying))\b|गारंटी|आखिरी मौका|जल्दी करें|जोखिम[- ]मुक्त", re.IGNORECASE)


def words(v: Mapping[str, Any], field: str, low: int, high: int, what: str, optional: bool = False) -> str | None:
    x = v.get(field)
    if optional and (x is None or x == ""):
        return None
    if not isinstance(x, str) or not low <= len(x.strip()) <= high:
        raise ValueError(f"{what}: {low} to {high} characters")
    return x.strip()


def _https(url: Any) -> bool:
    from brain_nexus.publishing.registries.store import _https as good

    return good(url)


def next_step(subject: str, v: Mapping[str, Any]) -> dict[str, Any]:
    if not PIECE.fullmatch(subject):
        raise ValueError("name the piece by its id")
    if v.get("purpose") not in PURPOSES:
        raise ValueError("choose the purpose of the piece")
    out: dict[str, Any] = {"purpose": v["purpose"], "need": words(v, "need", 5, 200, "what the reader needs")}
    rest = {k: x for k, x in v.items() if k not in ("purpose", "need") and x not in (None, "")}
    if v["purpose"] == "none":
        if rest:
            raise ValueError("a piece that only informs asks for nothing: leave the next step, the words and the page empty")
        return out
    out |= {"step": words(v, "step", 5, 200, "what the reader can do next"), "words": words(v, "words", 3, 200, "the words of the invitation"),
            "where": v.get("where"), "destination": v.get("destination") or None, "notice": words(v, "notice", 5, 300, "the notice beside the link", True)}
    if out["where"] not in WHERE:
        raise ValueError("choose where the invitation stands")
    if out["destination"] is not None and not _https(out["destination"]):
        raise ValueError("the page is an https address without credentials")
    if PRESSING.search(out["words"]) or PRESSING.search(out["step"]):
        raise ValueError("these words press the reader or promise a result; say plainly what the reader gets")
    if v["purpose"] == "follow":
        out["account_id"] = words(v, "account_id", 1, 120, "the channel the reader is invited to")
        if out["destination"] is None:
            raise ValueError("an invitation to a channel needs the page of the channel")
        if FORCED.search(out["words"]) or FORCED.search(out["step"]) or FORCED.search(out["need"]):
            raise ValueError("following is voluntary: say what the reader finds there, not what is withheld")
    elif v.get("account_id"):
        raise ValueError("a channel is named only when the piece invites to follow it")
    return out


def _run(conn: Connection, tenant: str, brand: str, piece: str) -> dict[str, Any] | None:
    """The newest production run of a piece."""
    kind, ref = piece.split("-", 1)
    if kind == "ar":
        r = conn.execute(text("SELECT detail->'result'->>'run_id' FROM automation_runs WHERE tenant_id=:t AND run_id=CAST(:r AS uuid)"),
                         {"t": tenant, "r": ref}).scalar()
        if r is None:
            return None
        ref = r
    row = conn.execute(text(
        "SELECT execution_id, objective->>'pipeline' AS format, objective->>'language' AS language FROM brain_executions WHERE tenant_id=:t AND"
        " brand_id=:b AND execution_id::text=:r AND objective->>'kind'='production_run_b9c'"), {"t": tenant, "b": brand, "r": ref}).mappings().first()
    return dict(row) if row else None


def platform_of(fmt: str | None) -> str:
    return "youtube" if fmt in ("shorts", "longform") else "whatsapp"


def step_refusal(conn: Connection, tenant: str, brand: str, subject: str, v: Mapping[str, Any]) -> tuple[str, str] | None:
    """Asked when it is recorded and again when it is approved."""
    from brain_nexus.publishing import destinations

    run = _run(conn, tenant, brand, subject)
    if run is None:
        return "PIECE_NOT_FOUND", "this piece does not exist for this brand"
    if v["purpose"] == "none":
        return None
    if run["format"] == "article":
        return "WEBSITE_OFF", "an article is not published: the website is switched off, so it has no next step yet"
    platform = platform_of(run["format"])
    if v["where"] not in PLACES[platform]:
        return "PLACE_NOT_POSSIBLE", f"{WHERE[v['where']].lower()} is not a place of a {'YouTube' if platform == 'youtube' else 'WhatsApp'} piece"
    if v["purpose"] == "follow":
        if (bad := account_refusal(conn, tenant, brand, v["account_id"])):
            return bad
        to = conn.execute(text("SELECT platform FROM social_accounts WHERE tenant_id=:t AND account_id=:a"), {"t": tenant, "a": v["account_id"]}).scalar()
        hosts, path = CHANNEL_PAGES.get(to, (frozenset(), "/"))
        u = urlsplit(v["destination"])
        if (u.hostname or "").lower() not in hosts or not u.path.startswith(path) or len(u.path) <= len(path):
            return "NOT_A_CHANNEL_PAGE", "this page is not the page of a channel on the platform of this account"
    if not v.get("destination"):
        return None
    if v["where"] == "spoken":
        return "PLACE_NOT_POSSIBLE", "a link cannot be spoken: put it in the description"
    if destinations.unregistered(conn, tenant, brand, [v["destination"]]):
        return destinations.NOT_REGISTERED, "the page is not registered and approved for this brand"
    if (bad := destinations.misplaced(conn, tenant, brand, platform, [v["destination"]], run["language"])):
        return destinations.WRONG_PLACE, bad
    if destinations.no_links(conn, tenant, brand, platform, [v["destination"]]):
        return destinations.NO_LINKS, destinations.NO_LINKS_TEXT
    page = destinations.active(conn, tenant, brand)[destinations.norm(v["destination"])]
    if page["regulated"] and not v.get("notice"):
        return "NOTICE_MISSING", "this is a regulated page: write the notice that stands beside the link"
    return None


# ---- where a channel was found ---------------------------------------------------------------------------------------------
def discovery_subject(account: Any, place: Any, said: Any, locale: Any) -> str:
    return "|".join(str(x or "").strip().lower() for x in (account, place, said, locale))


def discovery(subject: str, v: Mapping[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {"account_id": words(v, "account_id", 1, 120, "the account"), "place": words(v, "place", 3, 100, "where you looked"),
                           "words": words(v, "words", 1, 120, "the words you looked for"), "locale": v.get("locale"), "found": v.get("found"),
                           "position": v.get("position")}
    if not isinstance(out["locale"], str) or not LOCALE.fullmatch(out["locale"]):
        raise ValueError("language and country as en-IN or hi")
    if not isinstance(out["found"], bool):
        raise ValueError("say whether the channel was there")
    n = out["position"]
    if n is not None and (not out["found"] or isinstance(n, bool) or not isinstance(n, int) or not 1 <= n <= 1000):
        raise ValueError("the place in the list is a number from 1 to 1000, and only when the channel was there")
    try:
        day = date.fromisoformat(str(v.get("seen_on")))
    except ValueError:
        raise ValueError("give the day on which you looked (YYYY-MM-DD)") from None
    today = datetime.now(timezone.utc).date() + timedelta(days=1)  # the day may have begun already where the person is
    if not today - timedelta(days=31) <= day <= today:
        raise ValueError("the day you looked is within the last month")
    if subject != discovery_subject(out["account_id"], out["place"], out["words"], out["locale"]):
        raise ValueError("the entry does not belong to this channel, place, words and language")
    return {**out, "seen_on": day.isoformat()}


def account_refusal(conn: Connection, tenant: str, brand: str, account: str) -> tuple[str, str] | None:
    if conn.execute(text("SELECT 1 FROM social_accounts WHERE tenant_id=:t AND brand_id=:b AND account_id=:a AND status <> 'archived'"),
                    {"t": tenant, "b": brand, "a": account}).first() is None:
        return "ACCOUNT_NOT_FOUND", "this account does not exist for this brand"
    return None


# ---- is the audience tired of posts ------------------------------------------------------------------------------------------
def audience(subject: str, v: Mapping[str, Any]) -> dict[str, Any]:
    out = {"what_was_seen": words(v, "what_was_seen", 10, 300, "what you looked at")}
    try:
        seen, until = (date.fromisoformat(str(v.get(k))) for k in ("seen_on", "until"))
    except ValueError:
        raise ValueError("give the day you looked and the last day it counts (YYYY-MM-DD)") from None
    today = datetime.now(timezone.utc).date() + timedelta(days=1)
    if not today - timedelta(days=AUDIENCE_DAYS) <= seen <= today:
        raise ValueError("the day you looked is within the last month")
    if not seen < until <= seen + timedelta(days=AUDIENCE_DAYS):
        raise ValueError(f"it counts for at most {AUDIENCE_DAYS} days after the day you looked")
    return {**out, "seen_on": seen.isoformat(), "until": until.isoformat()}


# ---- details of a page and of a figure ---------------------------------------------------------------------------------------
def page_details(subject: str, v: Mapping[str, Any]) -> dict[str, Any]:
    """In which languages and on which platforms a page may stand (nothing said: everywhere), the notice that has to stand on it, what its
    forms may ask for, and the page that takes its place. Without a notice the page is registered, but no real piece leads to it."""
    out: dict[str, Any] = {}
    for field, known, what in (("languages", lambda x: LANGUAGE.fullmatch(x), "languages are two small letters each, for example en"),
                               ("platforms", lambda x: x in PLACES, "the platforms are whatsapp and youtube"),
                               ("forms", lambda x: x in PAGE_FORMS, "a form may ask for payment, sign_in or personal_data")):
        x = v.get(field)
        if not x:
            continue
        if not isinstance(x, list) or len(x) > 20 or not all(isinstance(i, str) and known(i) for i in x):
            raise ValueError(what)
        out[field] = sorted(set(x))
    if (notice := words(v, "notice", 10, 500, "the notice as it stands on the page", True)):
        out["notice"] = notice
    other = v.get("replacement")
    if other:
        from brain_nexus.publishing.destinations import norm

        if not _https(other) or norm(other) == norm(subject):
            raise ValueError("the replacement is another https address")
        out["replacement"] = other
    return out


def figure_details(unit: str, v: Mapping[str, Any]) -> dict[str, Any]:
    """The parts of a rate, how often the platform renews the figure, how it can be split, and the right it needs."""
    out = {k: words(v, k, 3, 200, what, True) for k, what in (
        ("numerator", "what is divided"), ("denominator", "what it is divided by"), ("refresh", "how often the platform renews it"),
        ("split_by", "how it can be split"), ("permission", "the right it needs"))}
    if (out["numerator"] is None) != (out["denominator"] is None):
        raise ValueError("a rate has both parts: what is divided and what it is divided by")
    if unit == "ratio" and out["denominator"] is None:
        raise ValueError("this figure is a rate: say what is divided and what it is divided by")
    if unit == "count" and out["denominator"] is not None:
        raise ValueError("this figure is a plain number and has no divisor")
    return {k: x for k, x in out.items() if x is not None}


__all__ = ["AUDIENCE_DAYS", "PLACES", "PRESSING", "PURPOSES", "WHERE", "account_refusal", "audience", "discovery", "discovery_subject", "figure_details", "next_step",
           "page_details", "platform_of", "step_refusal"]
