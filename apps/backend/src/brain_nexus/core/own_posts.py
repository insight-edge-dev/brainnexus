"""Posts of their own (Mission 45, C099, C098 and C096): the overview of a week, a question to the audience and the update of a day
(its rules: ``core.day_digest``).

None is a version of one piece, so both are ``native_versions`` without a source run (migration 0093), with the same numbered
revisions, passport and approval as every other version. Nothing is written by a model.

The overview joins pieces that are published, confirmed and still public, with their links and a line each. It is looked at again
whenever it is approved or used: when one of its pieces is taken down, corrected or leads elsewhere, the approval no longer holds.
The question is written by a person. It never asks for personal data; what only a person can judge (neutral words, whether the
channel offers polls) stays open until the approver confirms it. A person posts it by hand and the answers are never invented here.
"""

from __future__ import annotations

import json
import re
import uuid
from collections.abc import Iterable
from datetime import date, datetime, timedelta, timezone
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.agents.central_brain import signal_piece
from brain_nexus.core import day_digest
from brain_nexus.core.authz import Principal, property_in_scope
from brain_nexus.core.content_items import ContentError
from brain_nexus.core.piece_store import NATIVE_ID, PieceStore, approvals_of, runs_of, uid
from brain_nexus.publishing.platforms.formats import LIMIT

MAX_ENTRIES, MAX_LOOKED_AT = 10, 80
EARLIER = 4  # overviews of the last weeks that are compared for repetition
LANGUAGES = {"en": "English", "hi": "Hindi"}
WORDS = {"en": {"week": "This week: {}", "more": "Also worth a look", "pages": "Useful pages"}, "hi": {"week": "इस सप्ताह: {}", "more": "यह भी देखें", "pages": "उपयोगी पृष्ठ"}}
# The length of a good question is a rule of this application (PROPOSED). A verified limit of the platform that is lower counts instead.
MAX_QUESTION, MAX_ANSWER, ANSWERS = 150, 80, (2, 12)
MAX_PAGES, GOOD_FOR = 3, 7  # useful pages of an overview; days after its week in which it can still go out
ASK = {"en": "Which of these would you like to hear more about?", "hi": "इनमें से किस विषय पर आप और जानना चाहेंगे?"}
LOOK = {"whatsapp": "Look in WhatsApp whether this channel offers polls. The application cannot ask WhatsApp.",
        "youtube": "Look in YouTube whether this channel may create a post with a poll. Not every channel can, and the application cannot ask YouTube."}
NO_ROOM = "A poll has no place for the notice and the line about AI of this piece. Approve it only when question and answers need neither."

_MINE = (r"(?:full |real |legal )?name|phone|mobile|(?:phone|mobile|whatsapp|telephone|account|card) number|e-?mail|address|birthday|date of birth|age|password|"
         r"pin|otp|aadhaar|pan card|passport|salary|income|earnings?|savings?|wealth|debts?|loans?|(?:bank|account) (?:balance|size|details)|portfolio (?:size|value)|"
         r"caste|religion|faith|nationality|ethnicity|politics|political \w+|health|illness|disease|diagnosis|medication|weight|pregnan\w+|disability|"
         r"sexual\w*(?: orientation)?|marital status|marriage")
_MINE_HI = "नाम|फ़ोन|फोन|मोबाइल|नंबर|ईमेल|पता|जन्म|उम्र|आयु|पासवर्ड|आधार|वेतन|आय|कमाई|बचत|कर्ज|क़र्ज|जाति|धर्म|राजनीति|बीमारी|स्वास्थ्य|वजन|शादी"
_ABOUT_YOU = re.compile(
    rf"\b(?:your|ur)\s+(?:\w+\s+){{0,2}}?(?:{_MINE})\b|\bhow old are you\b|\bwhere do you live\b|\bwho (?:do|did|will) you vote\b|\bwhich (?:political )?party\b"
    r"|\bhow much (?:money )?(?:do|did|have) you (?:earn|make|own|owe|have|lose|lost|saved?|invest(?:ed)?|weigh)\b"
    r"|\bare you (?:married|single|divorced|pregnant|ill|sick|disabled|gay|religious|hindu|muslim|christian|sikh|jewish)\b"
    r"|\bdo you have (?:a |any )?(?:disease|debts?|loans?|savings)\b"
    rf"|(?:आपका|आपकी|आपके|तुम्हारा|तुम्हारी)\s+(?:\S+\s+){{0,2}}?(?:{_MINE_HI})", re.IGNORECASE)
_SENSITIVE = re.compile(rf"\b(?:{_MINE}|vote|party)\b|(?:{_MINE_HI}|वोट)", re.IGNORECASE)
_PUSHES = re.compile(r"\b(?:do|does|is|are|would|wo|should)n['’]?t (?:you|it|this|we|they)\b|\bdo you not\b|\bobviously\b|\bsurely\b|\bof course\b|\bclearly\b"
                     r"|\beveryone knows\b|\bdo you (?:also )?agree\b|\bright\?$|क्या आप सहमत", re.IGNORECASE)


def own(n: dict[str, Any]) -> bool:
    return n["source_run_id"] is None


def regulated(conn: Connection, tenant: str, brand: str) -> bool:
    """The brand works on regulated subjects: a property says so, or one of its approvals did."""
    return bool(conn.execute(text(
        "SELECT EXISTS (SELECT 1 FROM properties WHERE tenant_id = :t AND brand_id = :b AND risk_class = 'REGULATED') OR EXISTS (SELECT 1"
        " FROM approvals WHERE tenant_id = :t AND brand_id = :b AND (risk_class = 'regulated' OR level LIKE 'L4%'))"), {"t": tenant, "b": brand}).scalar())


# ---- the question ----------------------------------------------------------------------------------------------------------
def asks_personal(question: str, answers: list[str]) -> list[str]:
    """Why this asks somebody about themselves."""
    hit = next((m for x in (question, *answers) if (m := _ABOUT_YOU.search(x))), None)
    return [f"It asks for something personal (“{hit.group(0)}”). Ask about topics, never about the person."] if hit else []


def rules_of(platform: str) -> dict[str, int]:
    """The rules for a question on this platform: our own, and never more than its verified limits."""
    def most(field: str, ours: int) -> int:
        lim = LIMIT.get((platform, field))
        return min(ours, lim.value) if lim and lim.value else ours
    return {"question": MAX_QUESTION, "answer": most("poll_option", MAX_ANSWER), "least": ANSWERS[0], "most": most("poll_options", ANSWERS[1])}


def poll_problems(body: dict[str, Any], platform: str = "whatsapp") -> list[str]:
    r = rules_of(platform)
    q, answers = str(body.get("poll_question") or "").strip(), [str(x).strip() for x in body.get("poll_options") or []]
    out = []
    if not q:
        out.append("The question is missing.")
    elif not q.endswith("?"):
        out.append("End the question with a question mark.")
    if len(q) > r["question"] or q.count("?") > 1:
        out.append(f"Ask one short question of at most {r['question']} characters.")
    if not r["least"] <= len(answers) <= r["most"]:
        out.append(f"Give {r['least']} to {r['most']} answers.")
    if platform == "youtube" and body.get("poll_multiple"):
        out.append("On YouTube people choose one answer. Take the choice of several answers out.")
    if len({x.casefold() for x in answers}) < len(answers) or not all(answers):
        out.append("Every answer must be different and not empty.")
    if any(len(x) > r["answer"] for x in answers):
        out.append(f"An answer has at most {r['answer']} characters.")
    if m := _PUSHES.search(q):
        out.append(f"The question already gives its answer (“{m.group(0)}”). Ask it so that every answer is equally welcome.")
    return out + asks_personal(q, answers)


def draft(headings: list[str], language: str | None, platform: str = "whatsapp") -> tuple[str, list[str]]:
    """The poll made from a piece: a fixed neutral question about what people want to hear next, and the points of the piece as answers."""
    answers: dict[str, str] = {}
    for h in headings:
        if h.strip():
            answers.setdefault(h.strip().casefold(), h.strip())
    return ASK.get(language or "en", ASK["en"]), list(answers.values())[:rules_of(platform)["most"]]


def _poll_checks(body: dict[str, Any], platform: str) -> list[dict[str, Any]]:
    from brain_nexus.core.content_passport import check

    said = " ".join([str(body.get("poll_question") or ""), *(body.get("poll_options") or [])])
    look = ["Read it aloud: is it neutral, and does everybody find an answer?"]
    if m := next((x for a in body.get("poll_options") or [] if (x := _PUSHES.search(a))), None):
        look.append(f"“{m.group(0)}” can push people towards an answer.")
    if m := _SENSITIVE.search(said):
        look.append(f"It mentions “{m.group(0)}”. Make sure that nobody has to say anything personal.")
    bad = poll_problems(body, platform)
    personal = asks_personal(str(body.get("poll_question") or ""), list(body.get("poll_options") or []))
    end = body.get("poll_ends_on")
    late = bool(end) and date.fromisoformat(end) < datetime.now(timezone.utc).date()
    return [
        check("facts", "open", "It contains a number. Make sure that it is right.") if re.search(r"\d", said) else check(
            "facts", "pass", "It asks and states nothing."),
        check("words", "open", *look),
        check("picture", "pass", "A question has no picture."), check("technical", "pass", "No file is needed."),
        check("platform", "fail", *(b for b in bad if b not in personal)) if len(bad) > len(personal) else check("platform", "pass", "It is one short question with different answers."),
        check("rules", "fail", *personal) if personal else check("rules", "pass", "It asks for nothing personal."),
        check("delivery", "fail", "The last day of the question is over.") if late else check(
            "delivery", "open", LOOK[platform])]


# ---- the overview ----------------------------------------------------------------------------------------------------------
def _with_versions(conn: Connection, tenant: str, brand: str, content_id: str) -> list[str]:
    natives = conn.execute(text("SELECT DISTINCT native_id FROM native_versions WHERE tenant_id = :t AND brand_id = :b AND content_id = :c AND"
                                " source_run_id IS NOT NULL"), {"t": tenant, "b": brand, "c": content_id}).scalars().all()
    return [content_id, *(f"nv-{n}" for n in natives)]


def places(conn: Connection, tenant: str, brand: str, content_id: str) -> list[dict[str, Any]]:
    """Where the piece or one of its versions can be opened by everybody now, oldest first."""
    from brain_nexus.core.related_content import public_places

    found = [x for c in _with_versions(conn, tenant, brand, content_id) for x in public_places(conn, tenant, brand, c)]
    return sorted((x for x in found if x["url"]), key=lambda x: str(x["published_at"]))


def _when(v: Any) -> datetime:
    return v if isinstance(v, datetime) else datetime.fromisoformat(str(v).replace("Z", "+00:00"))


def published(conn: Connection, tenant: str, brand: str, only: list[str] | None = None) -> dict[str, dict[str, Any]]:
    """``{content_id: piece}`` of the pieces everybody can open now, with the words the overview uses and the day it came out in
    the time zone of its channel. ``only``: just these pieces."""
    from brain_nexus.core import approval_subjects, corrections
    from brain_nexus.core import content_passport as CP
    from brain_nexus.core.native_versions import _source, of_subject
    from brain_nexus.publishing.day_limit import zone_of

    ids = None if only is None else [uuid.UUID(a) for i in only for c in _with_versions(conn, tenant, brand, i) for a in approvals_of(conn, tenant, brand, c)]
    rows = conn.execute(text(
        "SELECT a.approval_id::text AS a, a.subject_ref, a.risk_class, a.level, max(j.updated_at) AS at FROM publication_jobs j JOIN approvals a ON"
        " a.tenant_id = j.tenant_id AND a.approval_id = j.approval_id WHERE j.tenant_id = :t AND j.brand_id = :b AND j.state = 'PUBLISHED' AND NOT"
        " j.synthetic AND j.platform_ref IS NOT NULL AND j.receipt IS NOT NULL AND (CAST(:ids AS uuid[]) IS NULL OR a.approval_id = ANY(CAST(:ids AS uuid[]))) GROUP BY 1, 2, 3, 4 ORDER BY 5 DESC LIMIT :n"),
        {"t": tenant, "b": brand, "n": MAX_LOOKED_AT, "ids": ids}).mappings().all()
    belongs = approval_subjects.content_ids(conn, tenant, [r["a"] for r in rows])
    zones = {a: z for a, z in conn.execute(text("SELECT account_id, timezone FROM social_accounts WHERE tenant_id = :t"), {"t": tenant}).all()}
    out: dict[str, dict[str, Any]] = {}
    for r in rows:
        cid = belongs.get(r["a"])
        if cid is None or cid in out or only is not None and cid not in only:
            continue
        spots = places(conn, tenant, brand, cid)
        n = of_subject(conn, tenant, r["subject_ref"]) if str(r["subject_ref"] or "").startswith("native:") else None
        run = CP.run_of_id(conn, tenant, n["source_run_id"]) if n else CP.run_of_approval(conn, tenant, r["a"])
        if not spots or run is None:
            continue
        try:
            w = _source(conn, tenant, run)
        except ContentError:
            continue  # it has no words that could be said about it
        if w["sample"]:
            continue
        first = spots[0]
        out[cid] = {"content_id": cid, "title": w["title"], "line": w["key_message"] or w["hook"] or w["title"], "link": first["url"],
                    "platform": first["platform"], "language": w["language"], "notice": w["notice"], "ai": w["ai"],
                    "day": _when(first["published_at"]).astimezone(zone_of(zones.get(first["account_id"]))).date(),
                    "regulated": r["risk_class"] == "regulated" or str(r["level"] or "").startswith("L4"),
                    "correction": corrections.open_for(conn, tenant, brand, cid) is not None}
    return out


def useful_pages(conn: Connection, tenant: str, brand: str) -> list[dict[str, Any]]:
    """The approved pages of the brand a WhatsApp text may lead to, with what each is for. A page for regulated subjects is not offered."""
    from brain_nexus.publishing import destinations

    return [{"url": x["url"], "purpose": x["purpose"], "languages": x["languages"]} for _, x in sorted(destinations.active(conn, tenant, brand).items())
            if x["purpose"] and not x["regulated"] and (not x["platforms"] or "whatsapp" in x["platforms"])]


def _links_refused(conn: Connection, tenant: str, brand: str, said: str, language: str) -> list[str]:
    """Why the links of these words may not be posted, by the rules the planning of a post uses."""
    from brain_nexus.publishing import destinations

    urls = destinations.links(said)
    if no := destinations.unregistered(conn, tenant, brand, urls):
        return ["A post links only to registered pages. Register and approve first: " + ", ".join(u[:120] for u in no) + "."]
    if bad := destinations.misplaced(conn, tenant, brand, "whatsapp", urls, language):
        return [bad[:1].upper() + bad[1:] + "."]
    return [destinations.NO_LINKS_TEXT[:1].upper() + destinations.NO_LINKS_TEXT[1:] + "."] if destinations.no_links(conn, tenant, brand, "whatsapp", urls) else []


def _span(week: date, language: str) -> str:
    end = week + timedelta(days=6)
    return f"{week.day} {week:%B} – {end.day} {end:%B %Y}" if language == "en" else f"{week:%d.%m.} – {end:%d.%m.%Y}"


def compose(body: dict[str, Any]) -> str:
    """The text of the overview from its parts. Nothing is shortened: what is too long is a person's choice of fewer pieces."""
    t, week = WORDS[body["language"]], date.fromisoformat(body["week"])

    def block(kind: str) -> list[str]:
        return [f"• *{e['title']}*\n{e['line']}\n{e['link']}" for e in body["entries"] if e["kind"] == kind]
    more = block("resource")
    rows = [f"*{t['week'].format(_span(week, body['language']))}*", body.get("intro"), *block("week"), f"*{t['more']}*" if more else None,
            *more, f"*{t['pages']}*" if body.get("pages") else None, *[f"• {p['purpose']}\n{p['url']}" for p in body.get("pages") or []], body.get("closing"), *body["notices"], body.get("ai")]
    return "\n\n".join(str(x) for x in rows if x)


def _overview_checks(conn: Connection, tenant: str, n: dict[str, Any], bad: list[str]) -> tuple[list[dict[str, Any]], dict[str, str | None]]:
    """The checks, and where each piece can be opened now (part of what is approved)."""
    from brain_nexus.core.content_passport import check

    b, brand = n["body"], n["brand_id"]
    now = published(conn, tenant, brand, [e["content_id"] for e in b["entries"]])
    links = {e["content_id"]: (now.get(e["content_id"]) or {}).get("link") for e in b["entries"]}
    gone = [f"“{e['title']}” is not public any more. Take it out." if e["content_id"] not in now else
            f"A correction is open for “{e['title']}”." if now[e["content_id"]]["correction"] else f"“{e['title']}” has another link now."
            for e in b["entries"] if e["content_id"] not in now or now[e["content_id"]]["correction"] or links[e["content_id"]] != e["link"]]
    lines = [e["line"].casefold() for e in b["entries"]]
    same = ["Two pieces have the same line. Say what is different."] if len(set(lines)) < len(lines) else []
    if any(len({e[k].casefold() for e in b["entries"]}) < len(lines) for k in ("title", "link")):
        same.append("Two pieces have the same title or the same address. Keep one of them.")
    if date.fromisoformat(b["week"]) + timedelta(days=6 + GOOD_FOR) < datetime.now(timezone.utc).date():
        gone.append("The week of this overview is over for too long. Make one for a newer week.")
    gone += _links_refused(conn, tenant, brand, b["text"], b["language"])
    before = conn.execute(text(
        "SELECT DISTINCT ON (native_id) body, withdrawn FROM native_versions WHERE tenant_id = :t AND brand_id = :b AND format = 'roundup' AND"
        " native_id <> :n AND body->>'week' < :w AND body->>'week' >= :f ORDER BY native_id, revision DESC"),
        {"t": tenant, "b": brand, "n": n["native_id"], "w": b["week"], "f": (date.fromisoformat(b["week"]) - timedelta(weeks=EARLIER)).isoformat()}
        ).mappings().all()
    old = [e for r in before if not r["withdrawn"] for e in r["body"]["entries"]]
    again = [f"“{e['title']}” with the same line was in an earlier overview. Write what is new." for e in b["entries"]
             if any(o["content_id"] == e["content_id"] and o["line"].casefold() == e["line"].casefold() for o in old)]
    known = [f"“{e['title']}” was in an earlier overview already." for e in b["entries"]
             if any(o["content_id"] == e["content_id"] and o["line"].casefold() != e["line"].casefold() for o in old)]
    written = [x for x in (b.get("intro"), b.get("closing"), *(e["line"] for e in b["entries"] if e["by_person"])) if x]
    lost = [x for x in b["notices"] if x not in b["text"]]
    return [
        check("facts", "open", "A person wrote words that were not compared with approved knowledge.") if written else check(
            "facts", "pass", "Every line comes from a published piece."),
        check("words", "fail", *same, *again) if same or again else check("words", "open", *known) if known else check(
            "words", "pass", "Nothing is said twice."),
        check("picture", "pass", "This post is text only."), check("technical", "pass", "No file is needed."),
        check("platform", "fail", *bad) if bad else check("platform", "pass", "The words keep to the known limits."),
        check("rules", "fail", "A required notice is missing.") if lost else check("rules", "pass", "The notices of the pieces are there."),
        check("delivery", "fail", *gone) if gone else check(
            "delivery", "open", f"Every piece is recorded as public. Open the {len(links) + len(b.get('pages') or [])} link(s) once: does each show the right piece?")], links


# ---- what the shared rules of a version ask -----------------------------------------------------------------------------------
def live(conn: Connection, tenant: str, n: dict[str, Any]) -> Any:
    """The passport of one revision of such a post."""
    from brain_nexus.core import content_passport as CP
    from brain_nexus.core import corrections
    from brain_nexus.core.native_versions import FORMATS, problems, profile

    f, b = FORMATS[(n["platform"], n["format"])], n["body"]
    cid = f"nv-{n['native_id']}"
    dest = {"platform": f.platform, "format": f.key, "account_id": None, "channel_id": None}
    gone = None
    if f.key == day_digest.FORMAT:
        settings, _ = profile(conn, tenant, n["brand_id"], n["property_id"], f.platform, f.key)
        gone, links = day_digest.stopped(conn, tenant, n["brand_id"], b), {}
        checks = day_digest.checks(conn, tenant, n, problems(f, b, settings), _links_refused(conn, tenant, n["brand_id"], b["text"], b["language"]), gone)
        words, summary = {"text": b["text"], "day": b["day"]}, f"{len(b['text'].split())} words"
    elif f.key == "poll":
        checks, links = _poll_checks(b, f.platform), {}
        words = {k: b.get(k) for k in ("poll_question", "poll_options", "poll_multiple", "poll_ends_on", "purpose")}
        summary = str(b["poll_question"])
    else:
        settings, _ = profile(conn, tenant, n["brand_id"], n["property_id"], f.platform, f.key)
        checks, links = _overview_checks(conn, tenant, n, problems(f, b, settings))
        words, summary = {"text": b["text"], "week": b["week"]}, f"{len(b['text'].split())} words"
    news = b.get("news") or []
    said = [{k: e[k] for k in ("run_id", "signal_id", "claim", "seen_by", "observed_at", "expires_at")} for e in news]
    leads = links or {p["url"]: p["purpose"] for p in b.get("pages") or [] if news}
    parts = [CP.component("words", words, summary, real=True, language=b["language"]), CP.component("title", None, "None"),
             CP.component("description", None, "None"), CP.component("metadata", None, "None"),
             CP.component("media", None, "None", files=[]), CP.component("thumbnail", None, "None", files=[]),
             CP.component("captions", None, "None", files=[]),
             CP.component("sources", [e["content_id"] for e in b.get("entries") or []] or sorted({x for e in news for x in e["seen_by"]}) or None,
                          f"{len(links)} published piece(s)" if links else f"{len(news)} approved news item(s)" if news else "Written by a person"),
             CP.component("claims", said or None, f"{len(said)} approved statement(s)" if said else "None"), CP.component("rights", None, "No file, so no rights are needed", files=[]),
             CP.component("ai_disclosure", b.get("ai"), b.get("ai") or "No AI wrote it"),
             CP.component("cta", leads or None, f"{len(leads)} link(s)" if leads else "None"), CP.component("destination", dest, f.label, **dest)]
    if n["withdrawn"]:
        checks = [*checks[:-1], CP.check("delivery", "fail", "This post was withdrawn.")]
    elif corrections.open_for(conn, tenant, n["brand_id"], cid):
        checks = [*checks[:-1], CP.check("delivery", "fail", "A correction is open for this post.")]
    return CP.Live(cid, f.platform, f.key, n["brand_id"], n["property_id"], None, parts, checks, ended=gone[0] if gone else None,
                   ended_code=signal_piece.TAKEN_BACK if gone and gone[1] else CP.ENDED)


def origin(n: dict[str, Any]) -> str:
    """Lines an AI wrote for the published pieces stay AI-made; a question is a person's own words."""
    return "REAL_AI_GENERATED" if n["body"].get("ai") else "UPLOADED"


def for_job(n: dict[str, Any], sha: str) -> dict[str, Any]:
    """``native_versions.publishable`` of such a post."""
    import hashlib

    words = str(n["body"].get("text") or "")
    h = hashlib.sha256(words.encode("utf-8")).hexdigest()
    return {"run_id": None, "text": words, "text_sha256": h, "post_text": words, "post_sha256": h, "link_line": None, "files": [], "sha256": sha,
            "text_only": True, "script": {"language": n["body"]["language"]}, "chapters": [], "real_words": True, "by_hand": n["format"] == "poll",
            "native": {"platform": n["platform"], "format": n["format"], "title": "", "description": "", "tags": [], "piece_approval": None}}


# ---- what people do --------------------------------------------------------------------------------------------------------------
def _monday(week: str) -> date:
    d = date.fromisoformat(week)
    if d.weekday() != 0:
        raise ContentError(422, "NOT_A_WEEK", "A week starts on a Monday.")
    if d > datetime.now(timezone.utc).date() + timedelta(days=1):
        raise ContentError(422, "WEEK_NOT_STARTED", "This week has not started yet, so nothing was published in it.")
    return d


FOR_THE_BRAND = "A question to the audience and the news of a day belong to the whole brand. Somebody who works for the whole brand makes and changes them."
FOR_ANOTHER = "This overview joins pieces that do not belong to your property. Somebody who works for the whole brand makes and changes it."


def properties_of(conn: Connection, tenant: str, brand: str, ids: Iterable[str]) -> dict[str, frozenset[str | None]]:
    """The properties of the runs of each of these pieces; ``None`` among them: the whole brand."""
    runs = {i: [r["run_id"] for r in runs_of(conn, tenant, brand, i)] for i in set(ids)}
    of = {r: prop for r, prop in conn.execute(text("SELECT execution_id::text, property_id FROM brain_executions WHERE tenant_id = :t AND execution_id = ANY(:r)"),
                                              {"t": tenant, "r": [uuid.UUID(r) for x in runs.values() for r in x]}).all()}
    return {i: frozenset({of.get(r) for r in x} or {None}) for i, x in runs.items()}


def of_others(conn: Connection, p: Principal, tenant: str, brand: str, ids: Iterable[str]) -> set[str]:
    """Those of these pieces that do not belong to the property this person is limited to; for people of the whole brand none."""
    if property_in_scope(p, None):
        return set()
    return {i for i, props in properties_of(conn, tenant, brand, ids).items() if not all(property_in_scope(p, x) for x in props)}


def not_yours(p: Principal, others: set[str], fmt: str, ids: Iterable[str]) -> str | None:
    """Why somebody limited to a property may not make or change this post: every piece in it has to belong to that property."""
    if property_in_scope(p, None):
        return None
    if fmt != "roundup":
        return FOR_THE_BRAND
    return FOR_ANOTHER if others & set(ids) else None


class OwnPosts(PieceStore):
    def view(self, p: Principal, brand_id: str | None, tenant_id: str | None = None) -> dict[str, Any]:
        tid, brand = self.brand(p, brand_id, tenant_id)
        with self.db.scoped(tid, brand) as conn:
            return self._view(conn, p, tid, brand)

    def _view(self, conn: Connection, p: Principal, tid: str, brand: str) -> dict[str, Any]:
        from brain_nexus.core.native_versions import FORMATS, NativeVersions, latest
        from brain_nexus.publishing.platforms.descriptors import DESCRIPTORS

        ids = conn.execute(text("SELECT native_id FROM native_versions WHERE tenant_id = :t AND brand_id = :b AND source_run_id IS NULL GROUP BY 1"
                                " ORDER BY max(created_at) DESC LIMIT 50"), {"t": tid, "b": brand}).scalars().all()
        posts = []
        for i in ids:
            n = latest(conn, tid, i)
            assert n is not None
            b = n["body"]
            posts.append({**NativeVersions(self.db, self.settings)._one(conn, p, tid, n), "content_id": n["content_id"], "week": b.get("week"),
                          "intro": b.get("intro"), "closing": b.get("closing"), "purpose": b.get("purpose"), "poll_multiple": bool(b.get("poll_multiple")),
                          "poll_ends_on": b.get("poll_ends_on"), "pages": b.get("pages") or [],
                          "day": b.get("day"), "news": b.get("news") or [],
                          "entries": [{k: e[k] for k in ("content_id", "title", "line", "link", "kind", "by_person")} for e in b.get("entries") or []]})
        why = self.may(p)
        found = published(conn, tid, brand)
        others = of_others(conn, p, tid, brand, [*found, *(e["content_id"] for x in posts for e in x["entries"])])
        for x in posts:
            x["not_yours"] = not_yours(p, others, x["format"], [e["content_id"] for e in x["entries"]])
        return {"brand_id": brand, "posts": posts, "languages": [{"key": k, "label": v} for k, v in LANGUAGES.items()],
                "pieces": [{"content_id": x["content_id"], "title": x["title"], "line": x["line"], "link": x["link"], "platform": x["platform"],
                            "language": x["language"], "day": x["day"].isoformat(), "blocked": "It does not belong to your property." if x["content_id"] in others
                            else "A correction is open for it." if x["correction"] else None}
                           for x in sorted(found.values(), key=lambda x: x["day"], reverse=True)],
                "pages": useful_pages(conn, tid, brand), "most_pages": MAX_PAGES,
                "news": day_digest.offered(conn, tid, brand), "today": day_digest.today(conn, tid, brand).isoformat(),
                "poll_places": [{"platform": d.platform, "label": d.label, "available": (on := (d.platform, "poll") in FORMATS),
                                 "reason": None if on else "Questions are not made for this platform.", "several": on and d.platform != "youtube",
                                 "rules": rules_of(d.platform) if on else None} for d in DESCRIPTORS.values()],
                "can_change": why is None, "why_not": why, "brand_only": not_yours(p, others, "poll", ())}

    @staticmethod
    def _only_theirs(conn: Connection, p: Principal, tid: str, brand: str, fmt: str, ids: list[str]) -> None:
        if (why := not_yours(p, of_others(conn, p, tid, brand, ids), fmt, ids)) is not None:
            raise ContentError(403, "SCOPE_DENIED", why)

    # ---- the overview
    def _week_body(self, conn: Connection, tid: str, brand: str, week: str, picks: list[dict[str, Any]], intro: str | None,
                   closing: str | None, pages: list[str]) -> dict[str, Any]:
        first = _monday(week)
        ids = [x["content_id"] for x in picks]
        if len(set(ids)) < len(ids):
            raise ContentError(422, "PIECE_TWICE", "A piece is in the overview once.")
        found = published(conn, tid, brand, ids)
        if any(i not in found for i in ids):
            raise ContentError(409, "NOT_PUBLIC", "Only pieces that are published and still public belong into the overview.")
        if any(found[i]["correction"] for i in ids):
            raise ContentError(409, "CORRECTION_OPEN", "A correction is open for one of these pieces.")
        entries = []
        for x in picks:
            c = found[x["content_id"]]
            if c["day"] > first + timedelta(days=6):
                raise ContentError(422, "LATER_THAN_THE_WEEK", f"“{c['title']}” came out after this week.")
            line = (x.get("line") or "").strip() or c["line"]
            entries.append({"content_id": c["content_id"], "title": c["title"], "line": line, "link": c["link"],
                            "kind": "week" if c["day"] >= first else "resource", "by_person": line != c["line"]})
        if all(e["kind"] != "week" for e in entries):
            raise ContentError(409, "NOTHING_THIS_WEEK", "None of these pieces came out in this week.")
        language = {found[i]["language"] for i in ids}
        if len(language) > 1 or not language <= set(LANGUAGES):
            raise ContentError(422, "ONE_LANGUAGE", "All pieces of an overview are in the same language.")
        tongue = language.pop()
        may = {x["url"]: x for x in useful_pages(conn, tid, brand) if not x["languages"] or tongue in x["languages"]}
        if any(u not in may for u in pages) or len(set(pages)) > MAX_PAGES:
            raise ContentError(409, "PAGE_NOT_ALLOWED", f"An overview leads to at most {MAX_PAGES} approved pages for texts in its language.")
        body: dict[str, Any] = {"week": first.isoformat(), "language": tongue, "intro": (intro or "").strip() or None,
                                "closing": (closing or "").strip() or None, "entries": sorted(entries, key=lambda e: e["kind"] != "week"),
                                "notices": list(dict.fromkeys(found[i]["notice"] for i in ids if found[i]["notice"])),
                                "ai": next((found[i]["ai"] for i in ids if found[i]["ai"]), None), "files": {}, "link": None,
                                "pages": [{"url": u, "purpose": may[u]["purpose"]} for u in dict.fromkeys(pages)]}
        return {**body, "text": compose(body)}

    def overview(self, p: Principal, brand_id: str, *, week: str, picks: list[dict[str, Any]], intro: str | None, closing: str | None,
                 pages: list[str]) -> dict[str, Any]:
        self.require(p)
        tid, brand = self.brand(p, brand_id)
        with self.db.scoped(tid, brand) as conn:
            self._only_theirs(conn, p, tid, brand, "roundup", [x["content_id"] for x in picks])
            conn.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"), {"k": f"overview:{tid}:{brand}"})
            body = self._week_body(conn, tid, brand, week, picks, intro, closing, pages)
            for r in conn.execute(text("SELECT DISTINCT ON (native_id) body, withdrawn FROM native_versions WHERE tenant_id = :t AND brand_id = :b AND"
                                       " format = 'roundup' ORDER BY native_id, revision DESC"), {"t": tid, "b": brand}).mappings().all():
                if not r["withdrawn"] and (r["body"]["week"], r["body"]["language"]) == (body["week"], body["language"]):
                    raise ContentError(409, "VERSION_EXISTS", "There is an overview of this week already. Change it below.")
            self._store(conn, p, tid, brand, uuid.uuid4(), 1, "whatsapp", "roundup", body)
            return self._view(conn, p, tid, brand)

    # ---- the update of a day
    def _day_body(self, conn: Connection, tid: str, brand: str, day: str, d: dict[str, Any], but: Any = None) -> dict[str, Any]:
        return day_digest.body(conn, tid, brand, day, **d, useful=useful_pages(conn, tid, brand), most_pages=MAX_PAGES, but=but)

    def digest(self, p: Principal, brand_id: str, day: str, d: dict[str, Any]) -> dict[str, Any]:
        self.require(p)
        tid, brand = self.brand(p, brand_id)
        with self.db.scoped(tid, brand) as conn:
            self._only_theirs(conn, p, tid, brand, day_digest.FORMAT, [])
            conn.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"), {"k": f"digest:{tid}:{brand}"})
            have = conn.execute(text("SELECT DISTINCT ON (native_id) body, withdrawn FROM native_versions WHERE tenant_id = :t AND brand_id = :b AND format = :f"
                                     " ORDER BY native_id, revision DESC"), {"t": tid, "b": brand, "f": day_digest.FORMAT}).mappings().all()
            body = self._day_body(conn, tid, brand, day, d)
            if any(not r["withdrawn"] and (r["body"]["day"], r["body"]["language"]) == (day, body["language"]) for r in have):  # one a day: no flooding
                raise ContentError(409, "VERSION_EXISTS", "There is an update of this day already. Change it below.")
            self._store(conn, p, tid, brand, uuid.uuid4(), 1, "whatsapp", day_digest.FORMAT, body)
            return self._view(conn, p, tid, brand)

    # ---- the question
    @staticmethod
    def _poll_body(d: dict[str, Any], platform: str) -> dict[str, Any]:
        body = {"poll_question": d["question"].strip(), "poll_options": [x.strip() for x in d["answers"]], "poll_multiple": bool(d["multiple"]),
                "poll_ends_on": d["ends_on"], "purpose": d["purpose"].strip(), "language": d["language"], "files": {}, "link": None}
        if bad := poll_problems(body, platform):
            raise ContentError(422, "DOES_NOT_FIT", " ".join(bad))
        if d["ends_on"] and date.fromisoformat(d["ends_on"]) < datetime.now(timezone.utc).date():
            raise ContentError(422, "DAY_IS_OVER", "The last day is over already.")
        return body

    def question(self, p: Principal, brand_id: str, platform: str, d: dict[str, Any]) -> dict[str, Any]:
        self.require(p)
        tid, brand = self.brand(p, brand_id)
        body = self._poll_body(d, platform)
        with self.db.scoped(tid, brand) as conn:
            self._only_theirs(conn, p, tid, brand, "poll", [])
            self._store(conn, p, tid, brand, uuid.uuid4(), 1, platform, "poll", body)
            return self._view(conn, p, tid, brand)

    # ---- all
    def _store(self, conn: Connection, p: Principal, tid: str, brand: str, native_id: uuid.UUID, revision: int, platform: str, fmt: str, body: dict[str, Any],
               *, withdrawn: bool = False, note: str | None = None) -> None:
        from brain_nexus.core.content_passport import digest
        from brain_nexus.core.native_versions import profile

        _, ref = profile(conn, tid, brand, None, platform, fmt)
        conn.execute(text(
            "INSERT INTO native_versions (native_id, revision, tenant_id, brand_id, content_id, content_version, platform, format, body,"
            " body_sha256, profile_ref, withdrawn, note, created_by) VALUES (:n, :r, :t, :b, :c, 1, :pf, :f, CAST(:bo AS jsonb), :bs, :ref,"
            " :w, :no, :by)"), {"n": native_id, "r": revision, "t": tid, "b": brand, "c": f"nv-{native_id}", "pf": platform, "f": fmt,
                                "bo": json.dumps(body, ensure_ascii=False), "bs": digest(body), "ref": ref, "w": withdrawn, "no": note, "by": p.actor_id})
        self.audit(conn, p, tid, brand, "content.own_post", f"nv-{native_id}", {"format": fmt, "revision": revision, "withdrawn": withdrawn})

    def _have(self, conn: Connection, p: Principal, tid: str, brand: str, native_id: str, revision: int, new: Iterable[str] = ()) -> dict[str, Any]:
        from brain_nexus.core.native_versions import latest

        m = NATIVE_ID.match(native_id)
        i = uid(m.group(1) if m else "", "post")
        conn.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"), {"k": f"own-post:{i}"})
        n = latest(conn, tid, i)
        if n is None or n["brand_id"] != brand or not own(n):
            raise ContentError(404, "NOT_FOUND", "this post was not found")
        self._only_theirs(conn, p, tid, brand, n["format"], [*(e["content_id"] for e in n["body"].get("entries") or []), *new])
        if n["revision"] != revision or n["withdrawn"]:
            raise ContentError(409, "VERSION_CHANGED", "Somebody changed this post. Open it again.")
        return n

    def change(self, p: Principal, brand_id: str, native_id: str, revision: int, *, overview: dict[str, Any] | None = None,
               question: dict[str, Any] | None = None, digest: dict[str, Any] | None = None) -> dict[str, Any]:
        """A new revision. An approval of the one before ends."""
        from brain_nexus.core.native_versions import end_approvals

        self.require(p)
        tid, brand = self.brand(p, brand_id)
        with self.db.scoped(tid, brand) as conn:
            n = self._have(conn, p, tid, brand, native_id, revision, [x["content_id"] for x in (overview or {}).get("picks", ())])
            if {"poll": question, "roundup": overview, day_digest.FORMAT: digest}[n["format"]] is None:
                raise ContentError(422, "VALIDATION_FAILED", "This is another kind of post.")
            if digest is not None:  # two people at the same time: an item is told once
                conn.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"), {"k": f"digest:{tid}:{brand}"})
                body = self._day_body(conn, tid, brand, n["body"]["day"], digest, n["native_id"])
            else:
                body = self._poll_body(question, n["platform"]) if question else self._week_body(conn, tid, brand, n["body"]["week"], **(overview or {}))
            if body == n["body"]:
                raise ContentError(409, "NOTHING_CHANGED", "Nothing changed.")
            end_approvals(conn, tid, n, "CONTENT_CHANGED: a new revision of this post was written")
            self._store(conn, p, tid, brand, n["native_id"], revision + 1, n["platform"], n["format"], body)
            return self._view(conn, p, tid, brand)

    def withdraw(self, p: Principal, brand_id: str, native_id: str, revision: int, note: str) -> dict[str, Any]:
        from brain_nexus.core.native_versions import end_approvals

        self.require(p)
        tid, brand = self.brand(p, brand_id)
        with self.db.scoped(tid, brand) as conn:
            n = self._have(conn, p, tid, brand, native_id, revision)
            end_approvals(conn, tid, n, f"WITHDRAWN: {note}")
            self._store(conn, p, tid, brand, n["native_id"], revision + 1, n["platform"], n["format"], n["body"], withdrawn=True, note=note.strip())
            return self._view(conn, p, tid, brand)

    def ask(self, p: Principal, brand_id: str, native_id: str, revision: int) -> dict[str, Any]:
        """Ask another person to approve exactly this revision. When the brand works on regulated subjects, so is its post."""
        from brain_nexus.core.content_passport import digest
        from brain_nexus.core.native_versions import subject

        self.require(p)
        tid, brand = self.brand(p, brand_id)
        with self.db.scoped(tid, brand) as conn:
            n = self._have(conn, p, tid, brand, native_id, revision)
            strict = regulated(conn, tid, brand)
            made = conn.execute(text(
                "INSERT INTO approvals (approval_id, tenant_id, brand_id, subject_ref, asset_sha256, author_id, risk_class, level, decision, source,"
                " synthetic) VALUES (:a, :t, :b, :s, :h, :by, :r, :l, 'PENDING', 'SYNTHETIC', true) ON CONFLICT DO NOTHING"),
                {"a": uuid.uuid5(uuid.NAMESPACE_URL, f"bn:{tid}:{subject(n)}"), "t": tid, "b": brand, "s": subject(n), "h": digest({"body": n["body"]}),
                 "by": n["created_by"], "r": "regulated" if strict else "standard", "l": "L4_qualified_human" if strict else "sandbox_review"}).rowcount
            if not made:
                raise ContentError(409, "ALREADY_ASKED", "An approval was asked for already.")
            self.audit(conn, p, tid, brand, "content.native_approval_asked", native_id, {"revision": revision})
            return self._view(conn, p, tid, brand)


__all__ = ["OwnPosts", "asks_personal", "compose", "draft", "for_job", "live", "origin", "own", "poll_problems", "published", "regulated", "useful_pages"]
