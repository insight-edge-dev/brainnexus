"""Mission 43 (operator OP-06, OP-08; beyond RC4; sandbox, pre-T00): deterministic enrichment of knowledge items.

Every rule here is code over the item's own text and the taxonomy catalogue: no model, no provider, no network.

* topics: the taxonomy vocabulary around the item's node (names and keywords of its lineage, subtree and siblings)
  found in the text, plus recurring key phrases of a non-synthetic text. Slugs use ``_`` (``topic_label`` renders them).
* entities: names, acronyms, percentages, money amounts and years with their counts. E-mail addresses, phone numbers
  and handles are never extracted.
* classification: content type and language by fixed rules, and which taxonomy nodes the text matches best. A text that
  matches nothing says so (``not_reported``); the item is never moved to another node.
* chunks: paragraph / sentence chunks (``embeddings.chunk``), embedded with the title.
* near duplicates: cosine distance of the item vectors AND word-shingle overlap must both be close. The older item stays
  the original; the newer one is kept (auditable) and left out of retrieval while its original is usable.
* source reliability: a mean over the components that have data. A component without data is ``not_reported`` and is
  left out of the mean; with no data at all the score is ``None``.

The embedder is the synthetic lexical one, so "semantic" here means lexical similarity of paraphrases, never the
judgement of a language model. Enrichment is evidence about untrusted text: it grants no trust and no approval.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from datetime import datetime
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.core.taxonomy import children_map, lineage, node_index, subtree
from brain_nexus.memory.embeddings import SyntheticHashingEmbedder, chunk, normalize, vec_literal

VERSION = "m43-enrich-v1"
NEAR_DISTANCE, NEAR_JACCARD = 0.12, 0.5
MAX_TOPICS, MAX_ENTITIES, MAX_CHUNKS = 12, 30, 200
ITEM_TABLE = {"shared": "shared_knowledge_items", "client": "client_intelligence_items"}
NOT_REPORTED = "not_reported"
_STOP = frozenset("""a about after all also an and any are as at be because been before being between both but by can
could did do does doing down during each few for from further had has have having he her here hers him his how i if in
into is it its itself just me more most my no nor not now of off on once only or other our out over own per same she
should so some such than that the their them then there these they this those through to too under until up use used
very was we were what when where which while who whom why will with would you your
का की के को में से है हैं और या यह वह ये वे इस उस एक पर भी ही तो तक ने नहीं कि जो जब तब कर करें करना करने करता करती करते किया
गया होता होती होते होने हो था थी थे अपने अपना अपनी लिए साथ कैसे क्या क्यों कौन कब कहाँ हर बहुत कुछ सब फिर बाद पहले""".split())
_HI = "\u0900-\u0963\u0966-\u097f"  # Mission 44: Devanagari letters and signs (its danda is punctuation)
_WORD = re.compile(rf"[a-z][a-z0-9'-]{{2,}}|[{_HI}]{{2,}}")
_NAME = re.compile(r"\b[A-Z][a-z]{2,}(?:\s+(?:of|and|for|the)\s+[A-Z][a-z]{2,}|\s+[A-Z][a-z]{2,}){1,3}\b")
_ACRONYM = re.compile(r"\b[A-Z][A-Z0-9]{1,6}\b")
_PERCENT = re.compile(r"(?<![\w.])\d{1,3}(?:\.\d+)?\s?%")
_MONEY = re.compile(r"(?:[$\u20ac\u00a3\u20b9]|\b(?:USD|EUR|GBP|INR)\s)\s?\d[\d,]*(?:\.\d+)?(?:\s?(?:million|billion|k|m|bn)\b)?")
_YEAR = re.compile(r"\b(?:19|20)\d{2}\b")
_TYPES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("how_to", re.compile(r"\b(how to|step[- ]by[- ]step|steps? to|guide to|checklist|tutorial)\b", re.I)),
    ("question", re.compile(r"(\?\s*$|^(what|why|when|which|who|can|should|is|are|does|do)\b.*\?|\bfaq\b)", re.I | re.M)),
    ("comparison", re.compile(r"\b(versus|vs\.?|compared (?:to|with)|myth|difference between)\b", re.I)),
    ("news", re.compile(r"\b(announce[sd]?|launch(?:es|ed)?|report(?:s|ed)? today|breaking|releases?d?)\b", re.I)),
    ("research", re.compile(r"\b(study|survey|researchers?|dataset|sample size|respondents)\b", re.I)),
    ("opinion", re.compile(r"\b(i think|in my opinion|we believe|editorial)\b", re.I)))


def slug(phrase: str) -> str:
    return re.sub(rf"[^a-z0-9{_HI}]+", "_", phrase.lower()).strip("_")[:60]


# ---- topics ---------------------------------------------------------------------------------------------------------
def vocabulary(index: Mapping[str, Mapping[str, Any]], node_id: str | None) -> dict[str, dict[str, Any]]:
    """``slug -> {phrase, nodes}`` for the node, its lineage, its subtree and its siblings (names and keywords)."""
    if not node_id or node_id not in index:
        return {}
    idx = dict(index)
    kids = children_map(idx)
    near = set(lineage(idx, node_id)) | set(subtree(idx, node_id, kids))
    parent = idx[node_id].get("parent_id")
    if parent:
        near |= set(kids.get(str(parent), ()))
    out: dict[str, dict[str, Any]] = {}
    for nid in sorted(near):
        n = idx.get(nid)
        if n is None:
            continue
        for phrase in [n["name"], *(n.get("keywords") or [])]:
            s = slug(str(phrase))
            if len(s) >= 3 and s not in _STOP:
                out.setdefault(s, {"phrase": normalize(str(phrase)), "nodes": set()})["nodes"].add(nid)
    return out


def suggest(index: Mapping[str, Mapping[str, Any]], allowed: Iterable[str], body: str, limit: int = 3) -> list[dict[str, Any]]:
    """Subject areas a text speaks about, by their names and keywords: at least two different ones, or the name itself twice. The
    nearest (deepest) area first when they are equal. A proposal for a person; nothing is assigned by it."""
    hay, out = normalize(body), []
    for nid in allowed:
        n = index.get(nid)
        if n is None or n.get("status") != "active":
            continue
        words = {normalize(str(w)) for w in [n["name"], *(n.get("keywords") or [])]}
        hits = sorted(w for w in words if len(w) >= 3 and w not in _STOP and _found(w, hay))
        if len(hits) > 1 or (hits and hits == [normalize(n["name"])] and hay.count(hits[0]) > 1):
            out.append((len(hits), len(lineage(dict(index), nid)), nid, hits))
    return [{"node_id": nid, "words": hits[:6]} for _, _, nid, hits in sorted(out, key=lambda x: (-x[0], -x[1], x[2]))[:limit]]


def _found(phrase: str, hay: str) -> bool:
    return bool(phrase) and re.search(rf"(?<![\w{_HI}]){re.escape(phrase)}(?:s|es)?(?![\w{_HI}])", hay) is not None


def key_phrases(title: str, content: str, limit: int = 5) -> list[str]:
    """Two-word phrases used at least twice, then title words that recur in the text (ties broken by the word)."""
    toks = [w.strip("'-") for w in _WORD.findall(f"{title}. {content}".lower())]
    pairs = Counter(f"{a} {b}" for a, b in zip(toks, toks[1:], strict=False)
                    if a not in _STOP and b not in _STOP and a != b)
    words = Counter(w for w in toks if w not in _STOP and len(w) > 3)
    in_title = {w for w in _WORD.findall(title.lower()) if w not in _STOP}
    out = [p for p, n in sorted(pairs.items(), key=lambda kv: (-kv[1], kv[0])) if n >= 2]
    out += [w for w, n in sorted(words.items(), key=lambda kv: (-kv[1], kv[0]))
            if n >= 3 and w in in_title and not any(w in p.split() for p in out)]
    return out[:limit]


def topics_of(title: str, content: str, vocab: Mapping[str, Mapping[str, Any]], *, phrases: bool = True) -> list[str]:
    hay = normalize(f"{title}\n{content}")
    hits = [(s, len(re.findall(rf"(?<![\w{_HI}]){re.escape(str(v['phrase']))}(?:s|es)?(?![\w{_HI}])", hay)))
            for s, v in vocab.items() if _found(str(v["phrase"]), hay)]
    out = [s for s, _ in sorted(hits, key=lambda kv: (-kv[1], kv[0]))]
    for p in key_phrases(title, content) if phrases else []:
        if (s := slug(p)) and s not in out:
            out.append(s)
    return out[:MAX_TOPICS]


# ---- entities and classification ------------------------------------------------------------------------------------
def entities_of(title: str, content: str) -> list[dict[str, Any]]:
    body = f"{title}.\n{content}"
    found: Counter[tuple[str, str]] = Counter()
    for kind, rx in (("name", _NAME), ("acronym", _ACRONYM), ("percentage", _PERCENT), ("money", _MONEY),
                     ("year", _YEAR)):
        for m in rx.finditer(body):
            value = re.sub(r"\s+", " ", m.group(0)).strip()
            if kind == "name" and value.split()[0].lower() in _STOP:
                value = value.split(" ", 1)[1]
                if " " not in value:
                    continue
            found[(kind, value)] += 1
    return [{"kind": k, "value": v[:120], "count": n}
            for (k, v), n in sorted(found.items(), key=lambda kv: (-kv[1], kv[0]))][:MAX_ENTITIES]


def language_of(body: str) -> str:
    if len(re.findall(r"[\u0900-\u097f]", body)) >= 10:
        return "hi"
    if len(re.findall(r"[\u0600-\u06ff]", body)) >= 10:
        return "ar"
    words = re.findall(r"[a-z']+", body.lower())
    if len(words) >= 8 and sum(w in _STOP for w in words) / len(words) >= 0.2:
        return "en"
    return NOT_REPORTED


def classify(title: str, content: str, vocab: Mapping[str, Mapping[str, Any]], topics: Sequence[str],
             node_id: str | None) -> dict[str, Any]:
    body = f"{title}\n{content}"
    votes: Counter[str] = Counter(n for t in topics if t in vocab for n in vocab[t]["nodes"])
    matched = [{"node_id": n, "matched_topics": c} for n, c in sorted(votes.items(), key=lambda kv: (-kv[1], kv[0]))][:5]
    return {"method": "taxonomy-keywords-v1", "content_type": next((k for k, rx in _TYPES if rx.search(body)), "general"),
            "language": language_of(body), "matched_nodes": matched,
            "node_match": NOT_REPORTED if not matched or node_id is None else (
                "assigned_node" if node_id in votes else "related_node"),
            "word_count": len(re.findall(r"\w+", body))}


# ---- near duplicates ------------------------------------------------------------------------------------------------
def shingles(body: str, n: int = 3) -> set[str]:
    toks = [t for t in normalize(body).split() if t not in _STOP]
    return {" ".join(toks[i:i + n]) for i in range(max(1, len(toks) - n + 1))} if toks else set()


def jaccard(a: str, b: str) -> float:
    x, y = shingles(a), shingles(b)
    return len(x & y) / len(x | y) if x and y else 0.0


def is_near_duplicate(distance: float, a: str, b: str) -> bool:
    return distance <= NEAR_DISTANCE and jaccard(a, b) >= NEAR_JACCARD


# ---- persistence ----------------------------------------------------------------------------------------------------
def apply(conn: Connection, *, level: str, tenant: str, item_id: str, node_id: str | None, title: str, content: str,
          synthetic: bool, embedder: SyntheticHashingEmbedder | None = None,
          index: Mapping[str, Mapping[str, Any]] | None = None, dedupe: bool = True,
          now: datetime | None = None) -> dict[str, Any]:
    """Enrich ONE stored item inside the caller's transaction (its scope and claims decide what may be written)."""
    table = ITEM_TABLE[level]
    emb = embedder or SyntheticHashingEmbedder()
    vocab = vocabulary(index if index is not None else node_index(conn), node_id)
    topics = topics_of(title, content, vocab, phrases=not synthetic)
    dup = None
    if dedupe:
        body = f"{title}\n{content}"
        near = conn.execute(text(
            f"SELECT i.item_id, i.title, i.content, i.semantic_duplicate_of, i.embedding <=> me.embedding AS distance"
            f" FROM {table} me JOIN {table} i ON i.tenant_id = me.tenant_id AND i.item_id <> me.item_id"
            " AND i.node_id IS NOT DISTINCT FROM me.node_id AND i.space_id = me.space_id AND i.dim = me.dim"
            " AND i.status = 'active' AND i.synthetic = me.synthetic"
            " AND (i.expires_at IS NULL OR i.expires_at > coalesce(CAST(:now AS timestamptz), now()))"
            " WHERE me.item_id = :i AND me.tenant_id = :t ORDER BY distance, i.item_id LIMIT 5"),
            {"i": item_id, "t": tenant, "now": now}).mappings().all()
        hit = next((r for r in near if is_near_duplicate(float(r["distance"]), body, f"{r['title']}\n{r['content']}")),
                   None)
        dup = str(hit["semantic_duplicate_of"] or hit["item_id"]) if hit is not None else None
        if dup == str(item_id):
            dup = None
    conn.execute(text(f"UPDATE {table} SET topics=:tp, entities=CAST(:en AS jsonb), classification=CAST(:cl AS jsonb),"
                      " enrichment_version=:v, semantic_duplicate_of=CAST(:d AS uuid) WHERE item_id=:i AND tenant_id=:t"),
                 {"tp": topics, "en": json.dumps(entities_of(title, content), ensure_ascii=False),
                  "cl": json.dumps(classify(title, content, vocab, topics, node_id), ensure_ascii=False), "v": VERSION,
                  "d": dup, "i": item_id, "t": tenant})
    pieces = chunk(content)[:MAX_CHUNKS]
    vectors = emb.embed([f"{title}\n{c}" for c in pieces]).vectors if pieces else []
    for seq, (piece, v) in enumerate(zip(pieces, vectors, strict=True)):
        conn.execute(text(
            "INSERT INTO knowledge_chunks (tenant_id, level, item_id, seq, content, content_sha256, embedding, space_id,"
            " dim, embedding_synthetic) VALUES (:t, :lv, :i, :s, :c, :h, CAST(:v AS vector), :sp, :dim, true)"
            " ON CONFLICT (level, item_id, space_id, seq) DO NOTHING"),
            {"t": tenant, "lv": level, "i": item_id, "s": seq, "c": piece,
             "h": hashlib.sha256(piece.encode("utf-8")).hexdigest(), "v": vec_literal(v, len(v)),
             "sp": emb.embedder_id, "dim": len(v)})
    return {"topics": topics, "chunks": len(pieces), "semantic_duplicate_of": dup}


def enrich_missing(conn: Connection, *, level: str, tenant: str, limit: int = 100) -> int:
    """Enrich the items stored before this revision (or by a path that did not). Idempotent and bounded."""
    rows = conn.execute(text(
        f"SELECT item_id, node_id, title, content, synthetic FROM {ITEM_TABLE[level]} WHERE tenant_id=:t AND"
        " enrichment_version IS NULL ORDER BY created_at, item_id LIMIT :l FOR UPDATE SKIP LOCKED"),
        {"t": tenant, "l": max(1, min(limit, 500))}).mappings().all()
    index = node_index(conn) if rows else {}
    for r in rows:
        apply(conn, level=level, tenant=tenant, item_id=str(r["item_id"]),
              node_id=str(r["node_id"]) if r["node_id"] else None, title=r["title"], content=r["content"],
              synthetic=bool(r["synthetic"]), index=index, dedupe=False)
    return len(rows)


# ---- source reliability ---------------------------------------------------------------------------------------------
RELIABILITY_WEIGHTS = {"run_success": 0.3, "review_approval": 0.4, "clean_content": 0.2, "originality": 0.1}


def reliability(*, completed: int, failed: int, approved: int, rejected: int, quarantined: int, stored: int,
                near_duplicates: int) -> dict[str, Any]:
    """Explainable source reliability in [0, 1]. ``None`` components had no data and do not count."""
    def ratio(good: int, total: int) -> float | None:
        return round(good / total, 4) if total else None

    comp = {"run_success": ratio(completed, completed + failed), "review_approval": ratio(approved, approved + rejected),
            "clean_content": ratio(stored - quarantined, stored), "originality": ratio(stored - near_duplicates, stored)}
    have = {k: v for k, v in comp.items() if v is not None}
    weight = sum(RELIABILITY_WEIGHTS[k] for k in have)
    score = round(sum(RELIABILITY_WEIGHTS[k] * v for k, v in have.items()) / weight, 4) if have else None
    return {"score": score, "components": comp, "weights": RELIABILITY_WEIGHTS,
            "missing": sorted(k for k, v in comp.items() if v is None),
            "basis": "independent reviews included" if comp["review_approval"] is not None
            else "no review decision yet: review_approval is not reported"}


def latest(values: Iterable[datetime | None]) -> datetime | None:
    return max((v for v in values if v is not None), default=None)


__all__ = ["ITEM_TABLE", "NEAR_DISTANCE", "NEAR_JACCARD", "NOT_REPORTED", "VERSION", "apply", "classify",
           "enrich_missing", "entities_of", "is_near_duplicate", "jaccard", "key_phrases", "language_of", "latest",
           "reliability", "slug", "topics_of", "vocabulary"]
