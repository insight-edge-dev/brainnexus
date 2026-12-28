"""Mission 44 (D-09, D-15; operator-approved beyond RC4): search of stored knowledge by words, without a provider.

It finds an item when the question and the item share words, word forms, or words that mean the same thing in English and
Hindi. It does not understand meaning beyond that; ``memory.semantic`` does, when the owner has authorized it.

* ``tokens``: Unicode words with the Hindi vowel signs kept (``embeddings.normalize`` drops them, and stays as it is
  because stored hashes depend on it); nukta, chandrabindu and joiners are unified, so two spellings of a word match.
* Groups of words with one meaning are data: ``data/search_terms.json``, overridden per group by the platform's own rows
  (table ``search_terms``).
* ``Query.match``: the share of the question an item answers, each word weighted by how rare it is among the candidates.
  A word in the title counts a little more; a misspelt word counts in part, by shared letter triples.
* ``candidates``: which stored rows are worth scoring, found by PostgreSQL (trigram index when the extension is there).
"""

from __future__ import annotations

import json
import math
import re
import unicodedata
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.core.contracts import format_utc

VERSION = "m44-words-v1"
MODE = "words"
SPACE = "words-and-synonyms"
TERMS_FILE = Path(__file__).with_name("data") / "search_terms.json"
CANDIDATES = 150          # rows per level that are scored in Python
RELEVANT = 0.25           # an item below this answers too little of the question to be called a hit
TOUCHES = 0.05            # it names something of the question at all
GROUNDS = 0.5             # what an item without a fitting tag must answer before a piece is built on it: one shared word of two
                          # ("watering a plant", "water in the dough") is not enough
TITLE_BONUS, FUZZY_MIN, FUZZY_WORTH = 0.12, 0.5, 0.6
_DEVA = re.compile(r"[\u0900-\u097F]")
_WORD = re.compile(r"[^\W_]+(?:[\u0900-\u0963\u0971-\u097F]+[^\W_]*)*|[\u0900-\u0963\u0966-\u097F]+")
_FOLD = {0x093C: None, 0x200B: None, 0x200C: None, 0x200D: None, 0xFEFF: None, 0x0901: 0x0902}
STOP = frozenset("""a an and are about after all also am any as at be because been before being between but by can could did do
does doing for from get give had has have he her his how i if in into is it its just me more most my no not of on one or our
out should so some such than that the their them then there these they this those to too up us was we were what when where
which while who why will with would you your tell explain show please guide basics simple beginners content every lesson make
क्या कैसे क्यों कब कहां कौन किस किसे कितना कितने कितनी का के की को में से पर है हैं हो होता होती होते था थे थी और या यह ये वह वे इस उस
इन उन एक तो भी ही लिए लिये करें करना करते करता करती कर दें देना बताएं बताओ बारे अपने अपनी अपना आप मैं हम मुझे मेरा मेरे मेरी जब तक अगर
नहीं न सरल आसान तरीका तरीके जाता जाती जाते सकता सकते सकती चाहिए साथ बाद पहले""".split())
_STOP = frozenset()  # filled below, in folded form
_HI_ENDINGS = ("ियों", "ियां", "ाओं", "ाएं", "ुओं", "ओं", "एं", "ों", "ें", "ीं", "ां", "ी", "े", "ा", "ो", "ि", "ु", "ू")
_EN_ENDINGS = (("ies", "y"), ("sses", "ss"), ("ings", ""), ("ing", ""), ("ments", "ment"), ("es", ""), ("ed", ""), ("s", ""))


def fold(s: str) -> str:
    """The same change as SQL ``search_text``: compatibility form, lower case, one way of writing Hindi marks."""
    return unicodedata.normalize("NFKC", s or "").lower().translate(_FOLD)


_STOP = frozenset(fold(w) for w in STOP)


def tokens(s: str) -> list[str]:
    return _WORD.findall(fold(s))


def stem(w: str) -> str:
    if _DEVA.search(w):
        for e in _HI_ENDINGS:
            if w.endswith(e) and len(w) - len(e) >= 2:
                return w[:-len(e)]
        return w
    if len(w) > 3 and not any(c.isdigit() for c in w):
        for e, put in _EN_ENDINGS:
            if w.endswith(e) and len(w) - len(e) + len(put) >= 3 and not (e == "s" and w.endswith(("ss", "us", "is"))):
                w = w[:-len(e)] + put
                break
        if len(w) > 4 and w[-1] == w[-2] and w[-1] not in "ls":
            w = w[:-1]
        if len(w) > 4 and w.endswith("e"):
            w = w[:-1]
    return w


def stems(s: str) -> list[str]:
    """Word stems in their order; stop words stay in place as ``None``-like blanks so phrases do not join across them."""
    return [stem(t) for t in tokens(s)]


def _triples(w: str) -> set[str]:
    p = f"  {w} "
    return {p[i:i + 3] for i in range(len(p) - 2)}


# ---- words with one meaning -----------------------------------------------------------------------------------------
@lru_cache(maxsize=1)
def default_groups() -> tuple[dict[str, Any], ...]:
    data = json.loads(TERMS_FILE.read_text(encoding="utf-8"))
    return tuple({"key": g["key"], "en": tuple(g["en"]), "hi": tuple(g["hi"])} for g in data["groups"])


def groups(conn: Connection | None = None) -> list[dict[str, Any]]:
    """The groups in force: those of the file, each replaced or removed by the platform's own row for the same key."""
    out = {g["key"]: {**g, "source": "file"} for g in default_groups()}
    if conn is not None:
        for r in conn.execute(text("SELECT key, en, hi, active FROM search_terms ORDER BY key")).mappings():
            if r["active"]:
                out[r["key"]] = {"key": r["key"], "en": tuple(r["en"]), "hi": tuple(r["hi"]), "source": "platform"}
            else:
                out.pop(r["key"], None)
    return list(out.values())


@dataclass(frozen=True)
class Terms:
    """Phrases (as stem sequences) and the group each belongs to; longer phrases are looked at first."""

    phrases: dict[tuple[str, ...], frozenset[str]]
    surface: dict[str, tuple[str, ...]]
    longest: int

    @staticmethod
    def of(rows: Iterable[Mapping[str, Any]]) -> Terms:
        phrases: dict[tuple[str, ...], set[str]] = {}
        surface: dict[str, tuple[str, ...]] = {}
        for g in rows:
            words = [*g["en"], *g["hi"]]
            surface[g["key"]] = tuple(words)
            for w in words:
                if seq := tuple(stems(w)):
                    phrases.setdefault(seq, set()).add(g["key"])
        return Terms({k: frozenset(v) for k, v in phrases.items()}, surface, max(map(len, phrases), default=0))

    def read(self, seq: Sequence[str], raw: Sequence[str]) -> tuple[set[str], list[str]]:
        """The groups named in a text, and the words outside of them (without stop words)."""
        found: set[str] = set()
        rest: list[str] = []
        i = 0
        while i < len(seq):
            for n in range(min(self.longest, len(seq) - i), 0, -1):
                hit = self.phrases.get(tuple(seq[i:i + n]))
                if hit and not (n == 1 and raw[i] in _STOP):
                    found |= hit
                    i += n
                    break
            else:
                if raw[i] not in _STOP and (len(raw[i]) > 1 or raw[i].isdigit()):
                    rest.append(seq[i])
                i += 1
        return found, rest


@lru_cache(maxsize=1)
def default_terms() -> Terms:
    return Terms.of(default_groups())


def terms_in_force(conn: Connection | None = None) -> Terms:
    if conn is None:
        return default_terms()
    rows = groups(conn)
    return default_terms() if all(g["source"] == "file" for g in rows) and len(rows) == len(default_groups()) \
        else Terms.of(rows)


def set_group(db: Any, settings: Any, p: Any, key: str, en: Sequence[str], hi: Sequence[str], active: bool) -> dict[str, Any]:
    """The platform's own version of one group (new, changed, or switched off). It counts from the next search on."""
    from brain_nexus.core.clients import ClientError, claim, operator_tenant, require_platform_admin
    from brain_nexus.core.taxonomy import audit_event

    require_platform_admin(p)
    words = [[w for w in dict.fromkeys(re.sub(r"\s+", " ", x).strip() for x in side) if w] for side in (en, hi)]
    if not re.fullmatch(r"[a-z][a-z0-9_]{0,63}", key) or any(len(w) > 80 or not tokens(w) for side in words for w in side) \
            or any(len(side) > 40 for side in words) or (active and not any(words)):
        raise ClientError(422, "VALIDATION_FAILED", "a group needs a key like home_loan and at least one word; a word has at most 80"
                          " characters, a language at most 40 words")
    t = operator_tenant()
    with db.scoped(t) as conn:
        claim(conn, t, platform=True)
        conn.execute(text("INSERT INTO search_terms (key, tenant_id, en, hi, active, updated_by) VALUES (:k, :t, :en, :hi, :a, :w)"
                          " ON CONFLICT (key) DO UPDATE SET en=EXCLUDED.en, hi=EXCLUDED.hi, active=EXCLUDED.active,"
                          " version=search_terms.version+1, updated_by=EXCLUDED.updated_by, updated_at=now()"),
                     {"k": key, "t": t, "en": words[0], "hi": words[1], "a": active, "w": p.actor_id})
        audit_event(conn, settings, tenant=t, actor=p.actor_id, event_type="search_terms.changed", ref=f"search-terms:{key}",
                    detail={"key": key, "en": len(words[0]), "hi": len(words[1]), "active": active})
        return next((g for g in all_groups(conn) if g["key"] == key), {})


def all_groups(conn: Connection) -> list[dict[str, Any]]:
    """For the page: every group with where it comes from, those switched off included."""
    rows = {r["key"]: r for r in conn.execute(text("SELECT key, en, hi, active, version, updated_by, updated_at FROM search_terms"
                                                   )).mappings()}
    out = [{"key": g["key"], "en": list(g["en"]), "hi": list(g["hi"]), "active": True, "source": "file", "version": None,
            "updated_by": None, "updated_at": None} for g in default_groups() if g["key"] not in rows]
    out += [{"key": k, "en": list(r["en"]), "hi": list(r["hi"]), "active": r["active"], "source": "platform",
             "version": r["version"], "updated_by": r["updated_by"], "updated_at": format_utc(r["updated_at"])} for k, r in rows.items()]
    return sorted(out, key=lambda g: g["key"])


# ---- scoring ----------------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Doc:
    concepts: frozenset[str]
    words: frozenset[str]
    title: frozenset[str]

    def has(self, f: str) -> bool:
        return f[2:] in self.concepts if f.startswith("c:") else f in self.words


@dataclass(frozen=True)
class Match:
    relevance: float
    words: tuple[str, ...]  # what of the question was found, for the person who asks why

    @property
    def hit(self) -> bool:
        return self.relevance >= RELEVANT


@dataclass(frozen=True)
class Query:
    raw: str
    features: tuple[str, ...]
    names: dict[str, str]
    terms: Terms = field(repr=False)

    @staticmethod
    def of(q: str, terms: Terms | None = None) -> Query:
        terms = terms or default_terms()
        raw = tokens(q)
        seq = [stem(t) for t in raw]
        found, rest = terms.read(seq, raw)
        first = {s: t for t, s in reversed(list(zip(raw, seq, strict=True)))}
        names = {f"c:{c}": c.replace("_", " ") for c in sorted(found)} | {s: first[s] for s in dict.fromkeys(rest)}
        return Query(q, tuple(names), names, terms)

    def doc(self, title: str | None, content: str | None) -> Doc:
        out = []
        for part in (title or "", content or ""):
            raw = tokens(part)
            seq = [stem(t) for t in raw]
            c, _ = self.terms.read(seq, raw)
            out.append((c, {s for s, t in zip(seq, raw, strict=True) if t not in _STOP}))
        (tc, tw), (bc, bw) = out
        return Doc(frozenset(tc | bc), frozenset(tw | bw), frozenset({f"c:{c}" for c in tc} | tw))

    def _near(self, f: str, d: Doc) -> float:
        if f.startswith("c:") or len(f) < 4:
            return 0.0
        a = _triples(f)
        best = max((2 * len(a & b) / (len(a) + len(b)) for w in d.words if abs(len(w) - len(f)) <= 3
                    for b in (_triples(w),)), default=0.0)
        return FUZZY_WORTH * best if best >= FUZZY_MIN else 0.0

    def match(self, docs: Sequence[Doc]) -> list[Match]:
        n = len(docs)
        if not self.features:
            return [Match(0.0, ())] * n
        idf = {f: math.log(1 + (n + 1) / (0.5 + sum(d.has(f) for d in docs))) for f in self.features}
        total = sum(idf.values())
        out = []
        for d in docs:
            part = {f: 1.0 if d.has(f) else self._near(f, d) for f in self.features}
            got = sum(idf[f] * v for f, v in part.items())
            title = sum(idf[f] for f in self.features if f in d.title)
            rel = 0.0 if not got else min(1.0, (1 - TITLE_BONUS) * got / total + TITLE_BONUS * title / total)
            out.append(Match(round(rel, 6), tuple(self.names[f] for f, v in part.items() if v)))
        return out

    def rate(self, rows: Sequence[Mapping[str, Any]], title: str = "title", content: str = "content") -> list[Match]:
        return self.match([self.doc(r.get(title), r.get(content)) for r in rows])

    def patterns(self, limit: int = 60) -> list[str]:
        """LIKE patterns for the rows that can match: word stems, every spelling of a named group, and the first letters
        of longer words, which still find a word that is misspelt further on."""
        out: list[str] = []
        for f in self.features:
            if f.startswith("c:"):
                out += [fold(w) for w in self.terms.surface.get(f[2:], ())]
            else:
                out += [f] + ([f[:4]] if len(f) >= 6 else [])
        return [f"%{re.sub(r'([%_\\])', r'\\\1', w)}%" for w in dict.fromkeys(out) if w][:limit]


def relevance(match: Match, letters: float = 0.0) -> float:
    """What an item answers. Without any shared word only the old hashing vector is left, which counts for little."""
    return match.relevance if match.relevance > 0 else round(0.25 * max(0.0, min(1.0, letters)), 6)


def best_passage(query: Query, content: str, most: int) -> str:
    """The part of a long text that answers most of the question."""
    if len(content) <= most:
        return content
    from brain_nexus.memory.embeddings import chunk

    parts = chunk(content, most) or [content[:most]]
    found = query.match([query.doc(None, x) for x in parts])
    return parts[max(range(len(parts)), key=lambda i: (found[i].relevance, -i))]


def ranked(rows: Sequence[dict[str, Any]], q: str, terms: Terms | None = None, *, only_hits: bool = False
           ) -> list[tuple[dict[str, Any], Match]]:
    """``rows`` with their match, best first; rows that match equally keep the order they came in."""
    pairs = list(zip(rows, Query.of(q, terms).rate(rows), strict=True))
    pairs.sort(key=lambda p: -p[1].relevance)
    return [p for p in pairs if p[1].hit] if only_hits else pairs


# ---- candidates in the database -----------------------------------------------------------------------------------------
_TEXT = {"shared_knowledge_items": ("item_id", "i.title || ' ' || i.content"),
         "client_intelligence_items": ("item_id", "i.title || ' ' || i.content"),
         "memory_chunks": ("chunk_id", "i.content"),
         "memory_items": ("item_id", "coalesce(i.title, '') || ' ' || i.content")}


def candidates(conn: Connection, table: str, query: Query, where: str, params: Mapping[str, Any],
               limit: int = CANDIDATES, alias: str = "i") -> list[str]:
    """Ids of the rows (``alias``) that hold words of the question, those with most of them first. ``where`` is the
    caller's own scope: authorization comes before search."""
    pats = query.patterns()
    if not pats:
        return []
    key, body = _TEXT[table]
    body = body.replace("i.", f"{alias}.")
    return [str(r[0]) for r in conn.execute(text(
        f"SELECT {alias}.{key}, (SELECT count(*) FROM unnest(CAST(:pats AS text[])) p WHERE search_text({body}) LIKE p) AS hits"
        f" FROM {table} {alias} WHERE {where} AND search_text({body}) LIKE ANY(CAST(:pats AS text[]))"
        f" ORDER BY hits DESC, {alias}.{key} LIMIT :lim"), {**params, "pats": pats, "lim": limit})]


__all__ = ["CANDIDATES", "Doc", "GROUNDS", "MODE", "Match", "Query", "RELEVANT", "SPACE", "TOUCHES", "Terms", "VERSION", "all_groups", "best_passage", "candidates",
           "default_groups", "default_terms", "fold", "groups", "ranked", "relevance", "set_group", "stem", "stems", "terms_in_force", "tokens"]
