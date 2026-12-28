"""The update of a day (Mission 45, C096; the length of its life and its form are PROPOSED): several approved news items of one day in one
WhatsApp text, each word for word as it was approved, with the day it was seen and the places it was seen at.

A post of its own like the overview of a week (``core.own_posts``): numbered revisions, own passport, own approval, posted by a person.
Nothing is written by a model. What joins is what ``signal_piece`` allows for a single update: seen at two places, approved by a second
person, still true, no practice, no personal details, no call to buy or sell. An item is told once: neither twice in one update nor again
in a later one. A day without such an item makes nothing. When an item runs out, or its approval is taken back, the update may not go out.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.agents.central_brain import signal_piece
from brain_nexus.core.content_items import ContentError

FORMAT = "digest"
MAX_ITEMS = 10
GOOD_FOR = timedelta(days=1)  # the day after is the last one it can go out
WORDS = {"en": {"head": "News of {}", "seen": "Seen on {} at {}", "pages": "Useful pages"},
         "hi": {"head": "समाचार, {}", "seen": "{} को देखा गया: {}", "pages": "उपयोगी पृष्ठ"}}
_WHY = {"no_actionable_signals": "It reads like a call to buy or sell.", "no_guaranteed_outcomes": "It promises a result.",
        "no_regulated_cta": "It asks people to act in a financial matter.", "finance_disclaimer_required": "The notice for financial subjects is missing."}
KEPT = ("run_id", "signal_id", "topic", "claim", "seen_by", "observed_at", "expires_at", "day")


def zone(conn: Connection, tenant: str, brand: str) -> Any:
    """The time zone in which the day of this brand is counted: that of its WhatsApp channel, otherwise UTC."""
    from brain_nexus.publishing.day_limit import zone_of

    return zone_of(conn.execute(text("SELECT timezone FROM social_accounts WHERE tenant_id = :t AND brand_id = :b AND platform = 'whatsapp' AND status NOT IN"
                                     " ('disabled', 'archived') ORDER BY created_at, account_id LIMIT 1"), {"t": tenant, "b": brand}).scalar())


def today(conn: Connection, tenant: str, brand: str) -> date:
    return datetime.now(zone(conn, tenant, brand)).date()


def ref(x: dict[str, Any]) -> tuple[str, str]:
    return str(x["run_id"]), str(x["signal_id"])


def _plain(s: str) -> str:
    return " ".join(s.split()).casefold()


def same(a: dict[str, Any], b: dict[str, Any]) -> bool:
    """The same news, also when it was entered a second time."""
    return ref(a) == ref(b) or _plain(a["claim"]) == _plain(b["claim"])


def approved(conn: Connection, tenant: str, brand: str) -> list[dict[str, Any]]:
    """The news a person approved for this brand, newest first. A call to buy or sell is not even shown."""
    from brain_nexus.agents.central_brain.research_history import approved_in
    from brain_nexus.memory import revocation

    out: list[dict[str, Any]] = []
    for run in approved_in(conn, tenant, brand, "W03"):
        found = [s for s in signal_piece.of_run(run) if s["make"] == "update" and s["code"] != "SIGNAL_TRADE_CALL"]
        if found and revocation.approval_block(conn, brand, run["approval_id"]) is None:
            out += found
    return out


def day_of(s: dict[str, Any], tz: Any) -> date:
    return datetime.fromisoformat(s["observed_at"].replace("Z", "+00:00")).astimezone(tz).date()


def told(conn: Connection, tenant: str, brand: str, but: Any = None) -> list[tuple[str, dict[str, Any]]]:
    """What the other updates told already: (day, item)."""
    rows = conn.execute(text("SELECT DISTINCT ON (native_id) native_id, body, withdrawn FROM native_versions WHERE tenant_id = :t AND brand_id = :b AND format = :f"
                             " ORDER BY native_id, revision DESC"), {"t": tenant, "b": brand, "f": FORMAT}).mappings().all()
    return [(r["body"]["day"], e) for r in rows if not r["withdrawn"] and str(r["native_id"]) != str(but) for e in r["body"]["news"]]


def _shown(day: str, language: str = "en") -> str:
    d = date.fromisoformat(day)
    return f"{d.day} {d:%B %Y}" if language == "en" else f"{d:%d.%m.%Y}"


def offered(conn: Connection, tenant: str, brand: str, *, but: Any = None) -> list[dict[str, Any]]:
    """The approved news of the days an update can still be made for, each subject once with its newest entry, and the reason when it
    cannot join."""
    tz = zone(conn, tenant, brand)
    first = datetime.now(tz).date() - GOOD_FOR
    before = told(conn, tenant, brand, but)
    out: list[dict[str, Any]] = []
    for s in approved(conn, tenant, brand):
        if (day := day_of(s, tz)) < first or any(same(s, x) or _plain(s["topic"]) == _plain(x["topic"]) and x["day"] == day.isoformat() for x in out):
            continue
        earlier = next((d for d, e in before if same(e, s)), None)
        try:
            signal_piece.usable(s, signal_piece.now_z())
            why = None if earlier is None else f"The update of {_shown(earlier)} told this already."
        except signal_piece.SignalRefused as e:
            why = e.message
        out.append({**{k: s[k] for k in KEPT if k != "day"}, "claim": "" if s["code"] == "SIGNAL_PERSONAL" else s["claim"], "day": day.isoformat(), "language": signal_piece.language(s), "why_not": why,
                    "personal": s["code"] == "SIGNAL_PERSONAL"})
    return out


def compose(b: dict[str, Any]) -> str:
    t, tongue = WORDS[b["language"]], b["language"]
    items = [f"• *{e['topic']}*\n{e['claim']}\n{t['seen'].format(_shown(e['day'], tongue), ', '.join(e['seen_by']))}" for e in b["news"]]
    rows = [f"*{t['head'].format(_shown(b['day'], tongue))}*", b.get("intro"), *items, f"*{t['pages']}*" if b["pages"] else None,
            *[f"• {p['purpose']}\n{p['url']}" for p in b["pages"]], b.get("closing"), *b["notices"]]
    return "\n\n".join(str(x) for x in rows if x)


def body(conn: Connection, tenant: str, brand: str, day: str, *, picks: list[dict[str, Any]], intro: str | None, closing: str | None, pages: list[str],
         useful: list[dict[str, Any]], most_pages: int, but: Any = None) -> dict[str, Any]:
    """The parts and the text of the update. Without ``picks`` all news of the day joins."""
    from brain_nexus.agents.central_brain.compliance import FINANCE_DISCLAIMER
    from brain_nexus.agents.central_brain.intent import classify
    from brain_nexus.core.own_posts import regulated

    d, now = date.fromisoformat(day), today(conn, tenant, brand)
    if d > now:
        raise ContentError(422, "DAY_NOT_STARTED", "This day has not started yet.")
    if d < now - GOOD_FOR:
        raise ContentError(422, "DAY_IS_OVER", "An update is made for today or for yesterday. What is older is no news of the day.")
    here = [x for x in offered(conn, tenant, brand, but=but) if x["day"] == day]
    if picks:
        by, wanted = {ref(x): x for x in here}, [ref(x) for x in picks]
        if len(set(wanted)) < len(wanted):
            raise ContentError(422, "NEWS_TWICE", "An item is in the update once.")
        if any(w not in by for w in wanted):
            raise ContentError(409, "NEWS_NOT_APPROVED", "Only approved news of this day belongs into the update.")
        chosen = [by[w] for w in wanted]
        if (no := next((x for x in chosen if x["why_not"]), None)) is not None:
            raise ContentError(409, "NEWS_CANNOT_JOIN", f"“{no['topic']}”: {no['why_not']}" if not no["personal"] else str(no["why_not"]))
    else:
        chosen = [x for x in here if not x["why_not"]]
    if not chosen:
        raise ContentError(409, "NO_NEWS_THAT_DAY", f"No approved news of {_shown(day)} can be told, so no update was made." + (f" {here[0]['why_not']}" if here else ""))
    if len(chosen) > MAX_ITEMS:
        raise ContentError(422, "TOO_MANY", f"An update has at most {MAX_ITEMS} items. Choose the most useful ones.")
    if len({x["language"] for x in chosen}) > 1:
        raise ContentError(422, "ONE_LANGUAGE", "All items of an update are in the same language. Choose those of one language.")
    tongue = chosen[0]["language"]
    may = {x["url"]: x for x in useful if not x["languages"] or tongue in x["languages"]}
    if any(u not in may for u in pages) or len(set(pages)) > most_pages:
        raise ContentError(409, "PAGE_NOT_ALLOWED", f"An update leads to at most {most_pages} approved pages for texts in its language.")
    money = regulated(conn, tenant, brand) or any(classify(f"{x['topic']} {x['claim']}").domain.startswith("finance") for x in chosen)
    b: dict[str, Any] = {
        "day": day, "language": tongue, "intro": (intro or "").strip() or None, "closing": (closing or "").strip() or None,
        "news": [{k: x[k] for k in KEPT} for x in chosen], "pages": [{"url": u, "purpose": may[u]["purpose"]} for u in dict.fromkeys(pages)],
        "notices": [FINANCE_DISCLAIMER] if money else [], "ai": None, "files": {}, "link": None}
    return {**b, "text": compose(b)}


def stopped(conn: Connection, tenant: str, brand: str, b: dict[str, Any]) -> tuple[str, bool] | None:
    """Why this update may not go out now, and whether an approval was taken back (otherwise its time is over)."""
    now, have = signal_piece.now_z(), {ref(s): s for s in approved(conn, tenant, brand)}
    for e in b["news"]:
        s = have.get(ref(e))
        # an answer about AI that is missing or changed later stops new updates; one a person has already made stays (``core.ai_use``)
        if s is None or s["code"] and s["code"] not in signal_piece.AI_MAY_NOT.values() or s["claim"] != e["claim"]:
            return f"The approval of “{e['topic']}” does not count any more.", True
        if s["expires_at"] <= now:
            return f"“{e['topic']}” ran out on {signal_piece.day(s['expires_at'])}.", False
    if today(conn, tenant, brand) > date.fromisoformat(b["day"]) + GOOD_FOR:
        return f"The update of {_shown(b['day'])} is no news any more.", False
    return None


def checks(conn: Connection, tenant: str, n: dict[str, Any], bad: list[str], refused_links: list[str], gone: tuple[str, bool] | None) -> list[dict[str, Any]]:
    from brain_nexus.agents.central_brain.compliance import content_policy
    from brain_nexus.core.content_passport import check

    b, before = n["body"], told(conn, tenant, n["brand_id"], n["native_id"])
    twice = [f"The update of {_shown(day)} told “{e['topic']}” already. Take it out." for day, x in before for e in b["news"] if same(e, x)]
    alone = {r["start"] for r in signal_piece.requests(conn, tenant, b["news"]) if r["state"] in ("SUBMITTED", "ACCEPTED")}
    known = [f"An update of its own was asked for “{e['topic']}”, too. Should both tell it?" for e in b["news"] if signal_piece.key(e, 0)[:-1] in alone]
    wrong = [_WHY.get(f.rule, f.detail) for f in content_policy(b["text"], financial=bool(b["notices"]), max_chars=10_000) if f.severity == "BLOCK"]
    end = signal_piece.day(min(e["expires_at"] for e in b["news"]))
    look = [f"It is true until {end}. Is every item still news for your readers?",
            *([f"Open the {len(b['pages'])} link(s) once: does each show the right page?"] if b["pages"] else [])]
    stop = [f"{gone[0]} Make a new update from what is true now."] if gone else refused_links
    return [
        check("facts", "open", "A person wrote words that were not compared with approved knowledge.") if b.get("intro") or b.get("closing") else check(
            "facts", "pass", "Every statement stands word for word as it was approved, with its day and its sources."),
        check("words", "fail", *twice) if twice else check("words", "open", *known) if known else check("words", "pass", "Nothing is told twice."),
        check("picture", "pass", "This post is text only."), check("technical", "pass", "No file is needed."),
        check("platform", "fail", *bad) if bad else check("platform", "pass", "The words keep to the known limits."),
        check("rules", "fail", *wrong) if wrong else check("rules", "pass", "No call to buy or sell and no promise was found, and the notices are there."),
        check("delivery", "fail", *stop) if stop else check("delivery", "open", *look)]


__all__ = ["FORMAT", "MAX_ITEMS", "body", "checks", "compose", "offered", "stopped", "today"]
