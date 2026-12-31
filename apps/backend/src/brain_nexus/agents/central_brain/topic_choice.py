"""Mission 43 (operator OP-08, OP-09, OP-15; beyond RC4; sandbox, pre-T00): the topic of a production run chosen from
stored knowledge, deterministically and with every reason recorded.

Opt-in per run (``topic_source = "knowledge"``); by default the requested topic is used exactly as before.

* Candidates are the titles of HUMAN-APPROVED knowledge the brand may read: shared and client items through the
  authorization-first composer (retrieved for the requested topic as theme) and the brand's own approved knowledge. An
  unreviewed or quarantined text never becomes a topic; a competitor's title is never used as the brand's topic (it
  still counts as demand).
* Score = weighted mean of the components that have data: relevance to the theme, freshness, demand (the opportunity
  score of its topics in the brand's category insights), novelty against the brand's history, fit with the ACTIVE,
  human-approved Learning Center strategy and (Mission 44) the real, approved numbers of earlier pieces about the same
  thing. A component without data is ``None`` and does not count; synthetic numbers are never scored.
* Demand also comes from signals about the same thing that two sources support and a person approved (Mission 45), until
  they run out.
* What a person planned and another one approved (Mission 45, ``memory.brand_planning``): an event that is near, a search word,
  and a season, count for the topics they name. An entry nobody approved, and a subject without one, change nothing.
* ``effect`` says what the choice would have been without the brand's learning, its measured results, these signals or plans.
* Excluded, with the reason: a topic the brand already planned (same words, or a near duplicate), a topic an approved
  strategy avoids, and a title the pipeline's cover cannot hold.
* No model decides here, and no learning changes itself: a strategy counts only after its human approval and activation.
"""

from __future__ import annotations

import hashlib
import re
import textwrap
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text

from brain_nexus.agents.central_brain import research_history, trade_calls, wording
from brain_nexus.core import content_strategy
from brain_nexus.core.clients import ClientError
from brain_nexus.memory import active_learning, brand_planning, category_insights, enrichment, revocation, search, semantic
from brain_nexus.memory.brand_memory import IN_FORCE
from brain_nexus.memory.category_knowledge import _LIVE, FRESHNESS_SCORE, KnowledgeComposer
from brain_nexus.memory.embeddings import SyntheticHashingEmbedder, cosine_distance
from brain_nexus.publishing.calendar import topic_key
from brain_nexus.scenarios.runner import SCENARIOS

VERSION = "m45-topic-choice-v3"
WEIGHTS = {"relevance": 0.3, "freshness": 0.1, "demand": 0.25, "novelty": 0.15, "strategy": 0.2, "performance": 0.2, "calendar": 0.2, "search_words": 0.1}
LEARNED = ("strategy", "performance")
PLANNED = ("calendar", "search_words")
HISTORY_LIMIT = 300
SAME_TOPIC_OVERLAP = 0.75  # share of the shorter topic's words found in the other one
SAME_SUBJECT_OVERLAP = 0.25  # share of words, beyond what every measured piece shares, that makes results comparable
PURPOSE = "topic_selection"
AVOIDED = "an approved strategy avoids this topic"
_PART = re.compile(r"\s*\((?:part \d+|\d{4}-\d{2}-\d{2})\)\s*$", re.I)


def clean_topic(title: str | None) -> str:
    return re.sub(r"\s+", " ", _PART.sub("", title or "")).strip(" .:-")


_PLACE = re.compile(r"(?:^|:\s*|,\s*)(?:page \d+|sheet \S+|rows \d+ to \d+|\d+(?::\d\d){1,2} to \d+(?::\d\d){1,2})\s*$", re.I)
_FILE_NAME = re.compile(r"\S*_\S*|.+\.(?:pdf|docx?|pptx?|xlsx?|csv|txt|md|html?|jpe?g|png|webp|srt|vtt)|(?:img|dsc|scan|doc)[-\d]+", re.I)
FILE_NAME = "only the name of a file or of a page in it; give the note a title in words to use it as a subject"


def subject_of(title: str | None) -> tuple[str, str | None]:
    """The subject a note offers, and why it offers none. The page or the rows of a file are where a text stands, not what it is
    about: the title a person gave the file counts for all of its pages, the mere name of the file for none."""
    topic, part = clean_topic(title), False
    while (m := _PLACE.search(topic)) is not None and (m.start() or m[0].lower().startswith("page")):
        topic, part = clean_topic(topic[: m.start()]), True
    named = not topic or bool(_FILE_NAME.fullmatch(topic)) or (part and " " not in topic and topic == topic.lower() and re.search(r"[-\d]", topic) is not None)
    return (topic or clean_topic(title), FILE_NAME) if named else (topic, None)


def fits(topic: str, pipeline: str) -> bool:
    """The covers' own limits: a Shorts cover holds three lines of 16 characters, a W10 headline 60 characters."""
    if pipeline == "shorts":
        return len(textwrap.wrap(topic, 16, break_long_words=False)) <= 3 and max(map(len, topic.split()), default=0) <= 16
    if pipeline in ("static", "carousel"):
        return len(topic) <= 44
    return len(topic) <= 120


# One word each way turns a subject into another one, however many words the two share.
OPPOSITES = {frozenset(x.split("/")) for x in (
    "long/short call/put calls/puts buy/sell buying/selling buyer/seller buyers/sellers bull/bear bullish/bearish rising/falling rise/fall up/down upward/downward"
    " before/after enter/exit entry/exit entering/exiting fixed/floating fixed/variable high/low higher/lower open/close opening/closing"
    " increase/decrease increasing/decreasing support/resistance profit/loss profits/losses morning/evening summer/winter indoor/outdoor hot/cold"
    " \u0932\u0902\u092c\u0940/\u091b\u094b\u091f\u0940 \u092a\u0939\u0932\u0947/\u092c\u093e\u0926 \u0916\u0930\u0940\u0926\u0928\u093e/\u092c\u0947\u091a\u0928\u093e").split()}
_TURNS = frozenset({"not", "never", "without"})
_WORD = re.compile(r"[a-z0-9\u0900-\u097f]+")
_FREE = re.compile(r"\b(\w+)[- ]free\b")  # "gluten-free"
_FIGURE = re.compile(r"\d+(?:[.,]\d+)*(?!\d)(?!\s+(?:\w+\s+)?(?:ways?|tips?|steps?|things|mistakes|rules|reasons|habits|facts|questions)\b)")  # "5 tips" only counts them
# Words that say how a subject is told, not what it is.
_TOLD = frozenset(
    "explained explain explains explaining simply simple beginner beginners guide introduction intro overview tips ways steps easy easily complete quick works work "
    "understand understanding learn learning meaning means what when which does know levels well make "
    "\u0915\u0948\u0938\u0947 \u0915\u0930\u0947\u0902 \u0915\u094d\u092f\u093e \u0939\u0948 \u0939\u0948\u0902 \u0906\u0938\u093e\u0928 \u0938\u0930\u0932 \u0924\u0930\u0940\u0915\u093e \u0924\u0930\u0940\u0915\u0947 \u0938\u092e\u091d\u0947\u0902 \u092e\u0924\u0932\u092c".split())
_ABOUT = re.compile(r"\b(?:for|in|on|at|of|from|to|between|about|near|after|before|during)\s+(?:(?:a|an|the|your|our|my)\s+)?$")


def _turned(a: str, b: str) -> bool:
    """The two say the opposite, or are about different figures."""
    a, b = a.lower(), b.lower()
    x, y = set(_WORD.findall(a)), set(_WORD.findall(b))
    only_a, only_b = x - y, y - x
    if (only_a | only_b) & _TURNS or any(o & only_a and o & only_b for o in OPPOSITES):
        return True
    return set(_FIGURE.findall(a)) != set(_FIGURE.findall(b)) or set(_FREE.findall(a)) != set(_FREE.findall(b))


def _stem(w: str) -> str:
    """"feeding" and "feed", "trades" and "trading" are one word here."""
    for end, least in (("ing", 4), ("ed", 4), ("es", 4), ("s", 3), ("e", 4)):
        if w.endswith(end) and len(w) - len(end) >= least and not w.endswith("ss"):
            cut = w[: -len(end)]
            return cut[:-1] if end in ("ing", "ed") and cut[-1] == cut[-2] and cut[-1] not in "ls" else cut  # setting: set, selling: sell
    return w


def _said_of(topic: str) -> dict[str, str]:
    """The words that carry the meaning, each with how it is written. Figures are compared by ``_turned``."""
    return {_stem(w): w for w in topic_key(topic).split() if w not in _TOLD and not w.isdigit()}


def subject_words(words: list[str]) -> list[str]:
    """The words that name the subject, without those that say how it is told; all of them when nothing else is left."""
    return [w for w in words if w not in _TOLD] or words


def _only_how(word: str, topic: str) -> bool:
    """One more word only says how ("with a knife", "daily"). A name, something traded, or what follows "for" or "in" is a subject."""
    m = re.search(rf"(?<!\w){re.escape(word)}(?!\w)", topic, re.I)
    if m is None or trade_calls.names_a_market(word) or _ABOUT.search(topic[: m.start()].lower()):
        return False
    return not (m.start() and m[0][0].isupper() and re.search(r"\s[a-z]{4,}", topic))


def same_topic(a: str, b: str) -> bool:
    """The same subject in other words: nothing that carries the meaning differs. The words may stand in any order (the calendar takes
    them once), and one side may have a single word more that only says how. Two different names, figures or directions are two
    subjects, and so is everything in doubt: a similar piece can be refused by a person, one that was never made cannot."""
    if topic_key(a) == topic_key(b):
        return True
    x, y = _said_of(a), _said_of(b)
    if min(len(x), len(y)) < 2 or _turned(a, b):
        return False
    more_a, more_b = x.keys() - y.keys(), y.keys() - x.keys()
    if not more_a and not more_b:
        return True
    if (more_a and more_b) or len(more_a | more_b) > 1 or min(len(x), len(y)) < 3:
        return False
    side, topic = (x, a) if more_a else (y, b)
    return _only_how(side[next(iter(more_a | more_b))], topic)


def alike(a: str, b: str) -> bool:
    """Many of the same words: no reason to stop, but a person should see it."""
    x, y = set(topic_key(a).split()), set(topic_key(b).split())
    return min(len(x), len(y)) >= 2 and len(x & y) / min(len(x), len(y)) >= SAME_TOPIC_OVERLAP


class Subjects:
    """Many subjects, and which of them is the same as a given one (``same_topic``). Only those are compared that share one of its two
    rarest words, because two subjects are never the same when they differ in more than one: a queue may hold thousands (Mission 48)."""

    def __init__(self, topics: Any = ()):
        self._keys: dict[str, str] = {}
        self._words: dict[str, list[str]] = {}
        for t in topics:
            self.add(t)

    def add(self, topic: str) -> None:
        if topic and topic_key(topic) not in self._keys:
            self._keys[topic_key(topic)] = topic
            for w in _said_of(topic):
                self._words.setdefault(w, []).append(topic)

    def same_as(self, topic: str) -> str | None:
        if (found := self._keys.get(topic_key(topic))) is not None:
            return found
        rare = sorted((self._words.get(w, []) for w in _said_of(topic)), key=len)[:2]
        return next((t for near in rare for t in near if same_topic(t, topic)), None)


def _none_left(ranked: list[dict[str, Any]]) -> str:
    """Why no subject could be taken from the approved notes, and what a person can do."""
    n = sum(str(c["excluded"]).startswith("already planned") for c in ranked)
    if not n:
        return "no approved knowledge item qualifies as a topic"
    do = "add notes about new subjects, or give the automation a list of subjects"
    if n == len(ranked):
        return f"no new subject is left, every subject of the approved notes is already planned or was made before; {do}"
    other = next(c for c in ranked if not str(c["excluded"]).startswith("already planned"))
    return f"{n} of {len(ranked)} subjects of the approved notes are already planned or were made before, and the others do not fit ({other['excluded']}); {do}"


def held_back(conn: Any, tenant: str) -> int:
    """Approved notes this brand could use if somebody had said whether AI may read them. ``conn`` is in the scope of the brand."""
    return int(conn.execute(text(
        f"SELECT count(*) FROM client_intelligence_items i WHERE {_LIVE} AND i.review_state='approved' AND i.purpose='facts' AND i.trust <> 'low'"
        " AND i.ai_use='unknown'"), {"t": tenant, "now": datetime.now(timezone.utc)}).scalar_one())


def waits_for_answer(n: int) -> str:
    return (f"{n} approved {'note is' if n == 1 else 'notes are'} held back because nobody has said whether AI may read {'it' if n == 1 else 'them'};"
            ' answer "May AI read it?" under Knowledge Sources')


def also_waiting(db: Any, tenant: str, brand: str) -> str:
    """What a run that found no approved fact adds to its reason: the notes nobody has answered for (TR15-01)."""
    with db.scoped(tenant, brand) as conn:
        n = held_back(conn, tenant)
    return f"; {waits_for_answer(n)}" if n else ""


def subjects_left(db: Any, tenant: str, brand: str, pipeline: str, listed: list[str], language: str | None = None) -> dict[str, Any]:
    """What an automation can still make: the subjects of its list, or of the approved notes of this client and brand, that are not planned
    or made yet on its channel. Counted for the page; which one a run takes is decided by ``choose`` when it starts."""
    with db.scoped(tenant, brand) as conn:
        if listed:
            past = Subjects(planned_on(conn, tenant, brand, pipeline) if pipeline in SCENARIOS else [])
            return {"source": "list", "left": sum(1 for t in listed if past.same_as(t) is None), "held_back": 0}
        waiting = held_back(conn, tenant)
    return {"source": "notes", "left": len(open_titles(db, tenant, brand, pipeline, language)), "held_back": waiting}


def open_titles(db: Any, tenant: str, brand: str, pipeline: str, language: str | None = None) -> list[str]:
    """The subjects of the approved, readable notes of this client and brand that nobody planned or made yet (from at most 2,000 notes)."""
    with db.scoped(tenant, brand) as conn:
        past = planned_on(conn, tenant, brand, pipeline) if pipeline in SCENARIOS else []
        titles = list(conn.execute(text(
            f"SELECT i.title FROM client_intelligence_items i WHERE {_LIVE} AND i.review_state='approved' AND i.purpose='facts' AND i.trust <> 'low'"
            " AND i.ai_use='allowed' LIMIT 1000"), {"t": tenant, "now": datetime.now(timezone.utc)}).scalars())
        titles += conn.execute(text(  # what the brand itself knows (``_brand_rows``)
            "SELECT m.title FROM memory_items m WHERE m.tenant_id=:t AND m.brand_id=:b AND m.kind='knowledge' AND m.trust='trusted' AND m.status='active'"
            f" AND NOT EXISTS (SELECT 1 FROM memory_items n WHERE n.supersedes = m.item_id AND n.kind = m.kind) AND {revocation.item_not_tombstoned('m')}"
            f" AND {IN_FORCE} LIMIT 1000"), {"t": tenant, "b": brand}).scalars()
    known = Subjects((*past, *history(db, tenant, brand)))
    open_: dict[str, str] = {}
    for topic, no in map(subject_of, titles):
        if no is None and len(topic) >= 3 and fits(topic, pipeline) and (not language or wording.matches(topic, language)) \
                and known.same_as(topic) is None:
            open_[topic_key(topic)] = topic
    return list(open_.values())


def next_open(subjects: list[str], first: int, planned: list[str]) -> tuple[int, list[dict[str, str]]]:
    """Mission 45 (T015): the place of the next subject of a list, from ``first`` on, that is not (nearly) planned already, and what was
    passed over. When everything on the list is planned, it stays with ``first``: that run is held and says why."""
    passed: list[dict[str, str]] = []
    for i in range(len(subjects)):
        at = (first + i) % len(subjects)
        clash = next((t for t in planned if same_topic(t, subjects[at])), None)
        if clash is None:
            return at, passed
        passed.append({"topic": subjects[at], "planned": clash})
    return first % len(subjects), passed


def planned_on(conn: Any, tenant: str, brand: str, pipeline: str) -> list[str]:
    """The subjects with an active entry on the channel a piece of this kind goes to."""
    spec = SCENARIOS[pipeline]
    return list(conn.execute(text("SELECT topic FROM content_calendar_entries WHERE tenant_id=:t AND brand_id=:b AND channel_id=:c AND NOT test_run"
                                  " AND status NOT IN ('CANCELLED','DISCARDED') ORDER BY created_at DESC"),
                             {"t": tenant, "b": brand, "c": f"{brand}-{spec.platform}-{spec.channel_no}"}).scalars())


def history(db: Any, tenant: str, brand: str, exclude_run: str | None = None) -> list[str]:
    """Topics this brand planned (calendar) or chose (production runs), newest first."""
    with db.scoped(tenant, brand) as conn:
        rows = [r[0] for r in conn.execute(text(
            "SELECT topic FROM content_calendar_entries WHERE tenant_id=:t AND brand_id=:b AND status <> 'CANCELLED'"
            " AND NOT test_run ORDER BY created_at DESC LIMIT :l"), {"t": tenant, "b": brand, "l": HISTORY_LIMIT})]
        rows += [r[0] for r in conn.execute(text(
            "SELECT result->'state'->>'selected_topic' FROM brain_executions WHERE tenant_id=:t AND brand_id=:b AND"
            " objective->>'kind' = 'production_run_b9c' AND result->'state'->>'selected_topic' IS NOT NULL"
            " AND NOT (objective ? 'test') AND (CAST(:x AS uuid) IS NULL OR execution_id <> CAST(:x AS uuid)) ORDER BY created_at DESC LIMIT :l"),
            {"t": tenant, "b": brand, "x": exclude_run, "l": HISTORY_LIMIT})]
    return list(dict.fromkeys(t for t in rows if t))


def _language(db: Any, tenant: str, brand: str, run_id: str | None) -> str | None:
    if run_id is None:
        return None
    with db.scoped(tenant, brand) as conn:
        return conn.execute(text("SELECT objective->>'language' FROM brain_executions WHERE execution_id=CAST(:e AS uuid)"
                                 " AND tenant_id=:t AND brand_id=:b"), {"e": run_id, "t": tenant, "b": brand}).scalar()


def active_strategy(db: Any, tenant: str, brand: str, language: str | None = None) -> dict[str, Any] | None:
    """The brand's ACTIVE strategies (human-approved versions; a payload that fails its hash is ignored)."""
    return active_learning.active(db, tenant, brand, language)


def _words(s: str) -> set[str]:
    return set(topic_key(s.replace("_", " ")).split())


def _strategy_fit(strategy: dict[str, Any] | None, topic: str, slugs: list[str]) -> tuple[float | None, bool]:
    if strategy is None:
        return None, False
    plan = strategy.get("content_strategy")
    if plan and content_strategy.avoided(plan, topic):
        return 0.0, True
    words = _words(topic) | {w for s in slugs for w in _words(s)}
    if any((w := _words(a)) and w <= words for a in strategy["avoid"]):
        return 0.0, True
    top = max(strategy["mix"].values(), default=0.0)
    share = max((v for k, v in strategy["mix"].items() if (w := _words(k)) and w <= words), default=0.0)
    if plan and (hit := content_strategy.pillar_of(plan["payload"], topic, slugs)):
        share = max(share, hit["share"] / 100)
    named = any((w := _words(a)) and w <= words for a in strategy["reinforce"])
    return (1.0 if named else round(share / top, 4) if top else 0.0), False


def _performance(pieces: list[dict[str, Any]], topic: str, slugs: list[str], topics_of: dict[str, list[str]]
                 ) -> tuple[float | None, list[dict[str, Any]]]:
    """The mean score of the measured pieces about the same thing, weighted by how much they share. What every
    measured piece has in common (the niche itself) tells nothing about this topic and is left out."""
    scored = [(p, _words(p["topic"]) | {w for x in topics_of.get(p["item_ref"] or "", []) for w in _words(x)})
              for p in pieces if p["score"] is not None]
    if not scored:
        return None, []
    common = set.intersection(*(f for _, f in scored)) if len(scored) > 1 else set()
    mine = (_words(topic) | {w for x in slugs for w in _words(x)}) - common
    near = []
    for p, f in scored:
        f = f - common
        share = len(mine & f) / min(len(mine), len(f)) if mine and f else 0.0
        if share >= SAME_SUBJECT_OVERLAP:
            near.append((share, p))
    if not near:
        return None, []
    return round(sum(w * p["score"] for w, p in near) / sum(w for w, _ in near), 4), [p for _, p in near]


def _brand_rows(memory: Any, p: Any, brand: str) -> list[dict[str, Any]]:
    try:
        rows = memory.knowledge(p, brand, ("knowledge",), limit=1000)  # without a limit the oldest twelve only: a new note would never be a subject
    except Exception:  # noqa: BLE001 - no readable brand knowledge = no brand candidates
        return []
    return [{"item_ref": str(r["item_id"]), "item_id": str(r["item_id"]), "level": "brand", "title": r.get("title"),
             "content": str(r.get("content") or ""), "topics": list(r.get("tags") or []), "freshness": "unknown",
             "provenance": {"source_label": r.get("source_ref"), "source_kind": "memory_items",
                            "permission_basis": "brand_owned"}, "synthetic": True} for r in rows]


def _competitor_items(db: Any, tenant: str, brand: str, refs: list[str]) -> set[str]:
    """Which of ``refs`` came from a source registered as a competitor."""
    from brain_nexus.core.clients import operator_tenant

    out: set[str] = set()
    for level, scope in (("shared", (operator_tenant(), None)), ("client", (tenant, brand))):
        ids = [r.rsplit(":", 1)[-1] for r in refs if r.startswith(f"kn:{level}:")]
        if not ids:
            continue
        with db.scoped(*scope) as conn:
            out |= {f"kn:{level}:{r[0]}" for r in conn.execute(text(
                f"SELECT i.item_id FROM {enrichment.ITEM_TABLE[level]} i JOIN knowledge_sources s ON s.source_id ="
                " i.source_id AND s.tenant_id = i.tenant_id WHERE i.item_id = ANY(CAST(:ids AS uuid[])) AND"
                " s.competitor_label IS NOT NULL"), {"ids": ids})}
    return out


def _signals_about(signals: list[dict[str, Any]], topic: str, slugs: list[str]) -> list[dict[str, Any]]:
    """The approved signals that name this topic: most words of the shorter one are in the other, and at least two of them
    (or all, when the signal is a single word)."""
    mine = _words(topic) | {w for s in slugs for w in _words(s)}
    out = []
    for s in signals:
        theirs = _words(s["topic"])
        both = len(theirs & mine)
        if theirs and both / len(theirs) >= SAME_TOPIC_OVERLAP and both >= min(2, len(theirs)):
            out.append(s)
    return out


def _planned(plans: list[dict[str, Any]]) -> dict[str, float | None]:
    """An event that is near speaks for the topic, whatever its season; a subject out of season has the lower value."""
    dated = [x["counts"] for x in plans if x["kind"] != "word" and x["counts"] is not None]
    return {"calendar": max(dated, default=None), "search_words": 1.0 if any(x["kind"] == "word" for x in plans) else None}


def _without(c: dict[str, Any], without: tuple[str, ...]) -> float:
    """The score as it would be without some of what the brand knows; "signals" takes back what they did to the demand."""
    comp = {**c["components"], "demand": c["demand_without_signals"]} if "signals" in without else c["components"]
    return _score(comp, without)


def _score(comp: dict[str, float | None], without: tuple[str, ...] = ()) -> float:
    have = {k: v for k, v in comp.items() if v is not None and k not in without}
    return round(sum(WEIGHTS[k] * v for k, v in have.items()) / sum(WEIGHTS[k] for k in have), 4)


def _effect(ranked: list[dict[str, Any]], pick: dict[str, Any] | None, strategy: dict[str, Any] | None,
            results: dict[str, Any], min_score: float, pipeline: str) -> dict[str, Any]:
    """What the same knowledge would have given without the brand's learning, its measured results, or both."""
    def winner(without: tuple[str, ...]) -> str | None:
        ok = [(-_without(c, without), c["topic"], c["item_ref"]) for c in ranked if
              _without(c, without) >= min_score and fits(c["topic"], pipeline) and (
                  c["excluded"] is None or c["excluded"].startswith("score below")
                  or ("strategy" in without and c["excluded"] == AVOIDED))]
        return min(ok)[1] if ok else None

    chosen, plain = pick["topic"] if pick else None, winner(LEARNED)
    no_strategy, no_results = winner(("strategy",)), winner(("performance",))
    changed = chosen != plain
    no_signals = winner(("signals",))
    parts = []
    if strategy:
        parts.append(f"approved learning {'changed' if chosen != no_strategy else 'confirmed'} the topic"
                     + (f" (without it: '{no_strategy}')" if chosen != no_strategy else "")
                     + (" - it rests on synthetic numbers" if all(r["synthetic"] for r in strategy["records"]) else ""))
    if any(p["score"] is not None for p in results["pieces"]):
        parts.append(f"measured results {'changed' if chosen != no_results else 'did not change'} the topic"
                     + (f" (without them: '{no_results}')" if chosen != no_results else ""))
    if any(c["signals"] for c in ranked):
        parts.append(f"approved signals {'changed' if chosen != no_signals else 'did not change'} the topic"
                     + (f" (without them: '{no_signals}')" if chosen != no_signals else ""))
    no_plans = winner(PLANNED)
    if any(c.get("plans") for c in ranked):
        parts.append(f"the approved calendar and search words {'changed' if chosen != no_plans else 'did not change'} the topic"
                     + (f" (without them: '{no_plans}')" if chosen != no_plans else ""))
    return {"changed_by_plans": chosen != no_plans, "without_plans": no_plans, "changed": changed, "changed_by_signals": chosen != no_signals, "without_signals": no_signals, "without_learning_and_results": plain, "without_learning": no_strategy,
            "without_measured_results": no_results,
            "summary": "; ".join(parts) or "no approved learning and no comparable measured result exists for this brand yet"}


def choose(db: Any, settings: Any, p: Any, tenant: str, brand: str, theme: str, pipeline: str, *,
           memory: Any = None, run_id: str | None = None, min_score: float = 0.0,
           now: datetime | None = None, language: str | None = None, known: Any = (), most: int = 15) -> dict[str, Any]:
    """The ranked candidates and the selected one (``selected`` is None when nothing qualifies, with the reason).

    Mission 48, for the topic queue: ``known`` are further subjects that count as planned, ``most`` how many candidates come back."""
    now = now or datetime.now(timezone.utc)
    # Mission 44: a Hindi run takes its topic from Hindi knowledge, any other one from knowledge in its theme's language
    language = language or _language(db, tenant, brand, run_id) or ("hi" if wording.matches(theme, "hi") and wording.share(theme) else "en")
    found = KnowledgeComposer(db, settings).compose(p, tenant, brand, theme, k=30, levels=("shared", "client"))
    items = [{**it, "freshness": it["provenance"]["freshness"]} for it in found["items"] if it["claim_support"]]
    own = _brand_rows(memory, p, brand) if memory is not None else []
    near = semantic.look(db, settings, p, brand, theme, levels=("brand",)) if own else semantic.off("NOT_INDEXED")
    asked = search.Query.of(theme)
    for it, m in zip(own, asked.rate(own), strict=True):  # how much of the theme the brand's own items answer
        it["relevance"] = semantic.blend(m.relevance, near.closeness("brand_item", it["item_id"],
                                                                     semantic.item_text(it["title"], it["content"])))
    items += own
    items = [it for it in items if wording.matches(clean_topic(it.get("title")), language)]
    rivals = _competitor_items(db, tenant, brand, [it["item_ref"] for it in items])
    try:
        ins = category_insights.insights(db, p, tenant_id=tenant, brand_id=brand, now=now, for_ai=True)
        demand = {o["topic"]: float(o["score"]) for o in ins["opportunities"]["opportunities"]}
        rising = {t["topic"] for t in ins["trends"]["topics"] if t["direction"] in ("rising", "new")}
    except ClientError:
        demand, rising = {}, set()
    past, strategy = history(db, tenant, brand, run_id), active_strategy(db, tenant, brand, language)
    if pipeline in SCENARIOS:  # everything planned on this channel, however long ago: the calendar would hold a piece about it
        with db.scoped(tenant, brand) as conn:
            past = list(dict.fromkeys((*past, *planned_on(conn, tenant, brand, pipeline))))
    there = Subjects((*past, *known))
    results = active_learning.measured(db, tenant, brand, exclude_run=run_id)
    signals = research_history.wanted_now(research_history.approved_runs(db, tenant, brand, "W03"),
                                          now.isoformat(timespec="milliseconds").replace("+00:00", "Z"))
    plans = brand_planning.approved(db, tenant, brand, language)
    topics_of = {it["item_ref"]: [str(x) for x in it.get("topics") or []] for it in items}
    emb = SyntheticHashingEmbedder()
    past_vec = [(t, emb.vector(t)) for t in past]
    out: dict[str, dict[str, Any]] = {}
    for it in items:
        topic, no_subject = subject_of(it.get("title"))
        if len(topic) < 3 or topic_key(topic) in out:
            continue
        slugs = [str(s) for s in it.get("topics") or []]
        clash = there.same_as(topic)
        nearest = min((cosine_distance(emb.vector(topic), v) for _, v in past_vec), default=None)
        fit, avoided = _strategy_fit(strategy, topic, slugs)
        reached, pieces = _performance(results["pieces"], topic, slugs, topics_of)
        want = max((demand[s] for s in slugs if s in demand), default=None)
        if want is not None and rising & set(slugs):
            want = min(1.0, want + 0.1)
        about, plain_want = _signals_about(signals, topic, slugs), want
        if about:
            want = max([s["score"] for s in about] + ([want] if want is not None else []))
        rel = it["relevance"]
        comp = {"relevance": round(max(0.0, min(1.0, float(rel))), 4), "freshness": FRESHNESS_SCORE[it["freshness"]]
                if it["freshness"] != "unknown" else None, "demand": round(want, 4) if want is not None else None,
                "novelty": None if nearest is None else round(max(0.0, min(1.0, nearest)), 4), "strategy": fit,
                "performance": reached, **_planned(planned := brand_planning.for_topic(plans, topic, tuple(slugs), now.date()))}
        score = _score(comp)
        why = ("a competitor's title is never the brand's topic" if it["item_ref"] in rivals else no_subject if no_subject else
               f"already planned: '{clash}'" if clash else AVOIDED if avoided else
               f"too long for the {pipeline} cover" if not fits(topic, pipeline) else
               f"score below {min_score}" if score < min_score else None)
        out[topic_key(topic)] = {"topic": topic, "item_ref": it["item_ref"], "item_id": it["item_id"],
                                 "level": it["level"], "score": score, "components": comp, "excluded": why,
                                 "plans": planned[:5], "signals": about[:5], "demand_without_signals": round(plain_want, 4) if plain_want is not None else None,
                                 "measured_pieces": [{k: x[k] for k in ("run_id", "report_id", "topic", "metrics", "score")}
                                                     for x in pieces[:5]], "topics": slugs[:12], "provenance": it["provenance"],
                                 "synthetic": bool(it.get("synthetic", True)),
                                 "distance": round(1.0 - comp["relevance"], 4), "freshness": it["freshness"]}
    ranked = sorted(out.values(), key=lambda c: (c["excluded"] is not None, -c["score"], c["topic"], c["item_ref"]))
    pick = next((c for c in ranked if c["excluded"] is None), None)
    effect = _effect(ranked, pick, strategy, results, min_score, pipeline)
    waiting = 0
    if pick is None:
        with db.scoped(tenant, brand) as conn:
            waiting = held_back(conn, tenant)
    reason = (f"'{pick['topic']}' scored {pick['score']} from {pick['level']} knowledge "
              f"({', '.join(f'{k} {v}' for k, v in pick['components'].items() if v is not None)})"
              + (f"; {effect['summary']}" if strategy or results["pieces"] or signals or plans else "") if pick else
              "; ".join(([waits_for_answer(waiting)] if waiting else []) + (
                  [_none_left(ranked)] if ranked else [] if waiting else ["the brand may read no approved knowledge for this theme"])))
    return {"version": VERSION, "search": found["search"], "theme": theme, "language": language, "selected": pick, "reason": reason, "candidates": ranked[:most],
            "candidates_total": len(ranked), "history_considered": len(past), "weights": WEIGHTS,
            "strategy_source": strategy["source"] if strategy else None,
            "learning_used": [{**{k: r[k] for k in ("ref", "target_key", "uses", "basis", "basis_label", "synthetic")},
                               "source_kind": r.get("source_kind", "learning_proposals")}
                              for r in strategy["records"]] if strategy else [],
            "results_used": [{k: x[k] for k in ("run_id", "report_id", "topic", "metrics", "score")}
                             for x in results["pieces"][:10]],
            "signals_used": list({s["run_id"] + s["topic"]: s for c in ranked for s in c["signals"]}.values())[:10],
            "plans_used": list({x["ref"]: x for c in ranked for x in c["plans"]}.values())[:10],
            "synthetic_numbers_ignored": results["synthetic_numbers_ignored"],
            "effect": effect,
            "query_sha256": hashlib.sha256(theme.encode("utf-8")).hexdigest(),
            "method": "deterministic scoring of approved knowledge (no model)"}


def record_choice(db: Any, tenant: str, brand: str, execution_id: str, choice: dict[str, Any]) -> int:
    """The chosen item is ``cited``, the other scored candidates ``provided`` (append-only knowledge references)."""
    from brain_nexus.agents.central_brain import category_knowledge as ck

    rows = []
    for c in choice["candidates"]:
        prov = c["provenance"]
        rows.append({"step_id": "topic_selection", "usage": "cited" if c is choice["selected"] else "provided",
                     "purpose": PURPOSE, "level": c["level"], "item_ref": c["item_ref"], "item_id": c["item_id"],
                     "title": c["topic"], "node_id": prov.get("node_id"), "node_path": prov.get("node_path"),
                     "source_label": prov.get("source_label"), "source_kind": prov.get("source_kind"),
                     "permission_basis": prov.get("permission_basis"), "freshness": c["freshness"],
                     "claim_support": True, "synthetic": c["synthetic"], "score": c["score"],
                     "distance": c["distance"], "query_sha256": choice["query_sha256"]})
    # Mission 44: the learning records and the measured pieces that took part in the choice, as references of the run
    for r in choice.get("learning_used") or []:
        rows.append({"step_id": "topic_selection", "usage": "provided", "purpose": "active_learning", "level": "brand",
                     "item_ref": r["ref"], "item_id": r["ref"].split(":")[2], "title": f"approved {'' if r['target_key'] == 'content strategy' else 'learning '}{r['target_key']}",
                     "source_label": r["basis_label"][:200], "source_kind": r.get("source_kind", "learning_proposals"),
                     "permission_basis": "brand_owned", "claim_support": False, "synthetic": r["synthetic"],
                     "query_sha256": choice["query_sha256"]})
    for x in choice.get("results_used") or []:
        rows.append({"step_id": "topic_selection", "usage": "provided", "purpose": "measured_results", "level": "brand",
                     "item_ref": f"report:{x['report_id']}:{x['run_id']}", "item_id": x["report_id"], "title": x["topic"],
                     "source_label": "approved metric report (recorded observations)", "source_kind": "metric_report",
                     "permission_basis": "brand_owned", "claim_support": False, "synthetic": False, "score": x["score"],
                     "query_sha256": choice["query_sha256"]})
    # Mission 45: the approved signals that took part in it
    for s in choice.get("signals_used") or []:
        rows.append({"step_id": "topic_selection", "usage": "provided", "purpose": "approved_signal", "level": "brand",
                     "item_ref": f"signal:{s['run_id']}:{hashlib.sha256(s['topic'].encode()).hexdigest()[:12]}", "item_id": s["run_id"], "title": s["topic"],
                     "source_label": "approved research signal", "source_kind": "research_signal", "permission_basis": "brand_owned",
                     "claim_support": False, "synthetic": False, "score": s["score"], "query_sha256": choice["query_sha256"]})
    for x in choice.get("plans_used") or []:
        rows.append({"step_id": "topic_selection", "usage": "provided", "purpose": "approved_plan", "level": "brand", "item_ref": x["ref"], "item_id": x["entry_id"],
                     "title": x["says"][:300], "source_label": f"approved {brand_planning.KINDS[x['kind']].lower()}: {x['source']}"[:200], "source_kind": "brand_planning",
                     "permission_basis": "brand_owned", "claim_support": False, "synthetic": False, "score": x["counts"], "query_sha256": choice["query_sha256"]})
    return ck.record(db, tenant, brand, execution_id, rows)


__all__ = ["VERSION", "WEIGHTS", "Subjects", "active_strategy", "choose", "clean_topic", "fits", "history", "open_titles", "record_choice",
           "same_topic", "alike"]
