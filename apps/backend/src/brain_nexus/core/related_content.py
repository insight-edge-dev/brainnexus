"""Related content (Mission 45, T08): which piece leads to which other piece, as stored records that people decide.

The planner proposes: a Short leads to the long video about the same subject, that to an article, that to a post. It compares
only what is stored (the approved knowledge both pieces are written from, and the words of their subjects) and says why. A person
accepts, removes or adds a relation. An accepted relation gives a piece its link, and only while the other piece is really
public: a piece that is planned, private, taken down or a practice run is never linked.
"""

from __future__ import annotations

import re
import uuid
from typing import Any

from sqlalchemy import Connection, text
from sqlalchemy.exc import IntegrityError

from brain_nexus.core.authz import Principal
from brain_nexus.core.content_items import FORMAT_LABELS, ContentError
from brain_nexus.core.piece_store import PieceStore, approvals_of, uid
from brain_nexus.publishing import made_public

KINDS = {"long_version": "The full video", "article": "The article", "post": "The post", "next_part": "The next part",
         "background": "Background"}
LINE = {"long_version": {"en": "Watch the full video: {}", "hi": "पूरा वीडियो देखें: {}"},
        "article": {"en": "Read the article: {}", "hi": "लेख पढ़ें: {}"},
        "post": {"en": "See the post: {}", "hi": "पोस्ट देखें: {}"},
        "next_part": {"en": "Next part: {}", "hi": "अगला भाग: {}"},
        "background": {"en": "More on this: {}", "hi": "इस विषय पर और: {}"}}
# a piece leads to the next deeper or following form of the same subject
RANK = {"shorts": 0, "longform": 1, "article": 2, "whatsapp": 3, "static": 3, "carousel": 3}
LEADS = {1: "long_version", 2: "article", 3: "post"}
_VIDEO = re.compile(r"^[A-Za-z0-9_-]{11}$")
_SMALL = frozenset("a an and are as at before beginner beginners by do does for from have how in is it of on or the their this to"
                   " what when why with you your को का की के में और है से पर क्या कैसे".split())
MAX_COMPARED = 200


def url_of(platform: str, ref: str | None) -> str | None:
    if not ref:
        return None
    if ref.startswith("https://"):
        return ref
    return f"https://www.youtube.com/watch?v={ref}" if platform == "youtube" and _VIDEO.match(ref) else None


def public_places(conn: Connection, tenant: str, brand: str, content_id: str) -> list[dict[str, Any]]:
    """Where the piece can be seen by everybody now: a confirmed publication that is not private and that nobody reported as
    taken down in a correction. A practice run is no publication."""
    ids = approvals_of(conn, tenant, brand, content_id)
    rows = conn.execute(text(
        "SELECT job_id, platform, account_id, platform_ref, updated_at, coalesce(receipt->>'privacy_status', 'public') = 'private' AS private FROM publication_jobs j WHERE tenant_id = :t AND brand_id = :b"
        " AND approval_id = ANY(CAST(:a AS uuid[])) AND state = 'PUBLISHED' AND NOT synthetic AND platform_ref IS NOT NULL AND"
        " receipt IS NOT NULL AND NOT EXISTS (SELECT 1 FROM"
        " content_correction_items i WHERE i.tenant_id = j.tenant_id AND i.kind = 'published' AND i.ref = j.job_id::text AND"
        " i.todo = 'take_down' AND i.state = 'done') ORDER BY updated_at DESC"), {"t": tenant, "b": brand, "a": ids}).mappings().all() \
        if ids else []
    shown = made_public.confirmed(conn, tenant, [(brand, r["job_id"]) for r in rows if r["private"]])
    return [{"job_id": str(r["job_id"]), "platform": r["platform"], "account_id": r["account_id"], "url": url_of(r["platform"], r["platform_ref"]),
             "published_at": shown[str(r["job_id"])]["public_at"] if r["private"] else r["updated_at"]}
            for r in rows if not r["private"] or str(r["job_id"]) in shown]


def _relations(conn: Connection, tenant: str, brand: str, content_id: str) -> list[dict[str, Any]]:
    return [dict(r) for r in conn.execute(text(
        "SELECT relation_id, from_content, to_content, kind, state, source, reason, created_by, created_at, decided_by, decided_at"
        " FROM content_relations WHERE tenant_id = :t AND brand_id = :b AND (from_content = :c OR to_content = :c)"
        " ORDER BY state, created_at DESC LIMIT 200"), {"t": tenant, "b": brand, "c": content_id}).mappings()]


def next_step(conn: Connection, tenant: str, brand: str, content_id: str) -> dict[str, Any]:
    """The link of a piece: ``{to, kind, link, label}``. The first accepted relation whose target is public; else the first
    accepted one without a link (nothing is linked before it can be opened)."""
    first = None
    ours = {r["kind"]: r for r in _relations(conn, tenant, brand, content_id) if r["from_content"] == content_id and r["state"] == "accepted"}
    for kind in KINDS:
        if (r := ours.get(kind)) is None:
            continue
        link = next((x["url"] for x in public_places(conn, tenant, brand, r["to_content"]) if x["url"]), None)
        got = {"to": r["to_content"], "kind": kind, "link": link,
               "label": KINDS[kind] + (f": {link}" if link else ", not public yet, so there is no link")}
        if link:
            return got
        first = first or got
    return first or {"to": None, "kind": None, "link": None, "label": "None"}


def link_line(kind: str | None, link: str | None, language: str | None) -> str | None:
    if not kind or not link:
        return None
    words = LINE[kind]
    return words.get(language or "en", words["en"]).format(link)


def approved_link(conn: Connection, tenant: str, approval_id: Any) -> dict[str, Any]:
    """``{link_line}`` of a piece: the link of the passport its approval is about, exactly as it was approved."""
    from brain_nexus.core.content_passport import bound

    version = conn.execute(text("SELECT content_version FROM approvals WHERE tenant_id = :t AND approval_id = :a"),
                           {"t": tenant, "a": uuid.UUID(str(approval_id))}).scalar()
    have = bound(conn, tenant, approval_id, int(version or 1)) if version else None
    cta = next((c for c in (have or {}).get("components") or [] if c["key"] == "cta"), None)
    return {"link_line": (cta or {}).get("detail", {}).get("line")}


def broken(conn: Connection, tenant: str, brand: str, content_id: str) -> str | None:
    """A plain sentence when the piece leads to one that is being corrected."""
    n = conn.execute(text(
        "SELECT count(*) FROM content_relations r JOIN content_corrections c ON c.tenant_id = r.tenant_id AND c.content_id ="
        " r.to_content AND c.state = 'open' WHERE r.tenant_id = :t AND r.brand_id = :b AND r.from_content = :c AND r.state ="
        " 'accepted'"), {"t": tenant, "b": brand, "c": content_id}).scalar_one()
    return "It leads to a piece that is being corrected." if n else None


# ---- the planner -------------------------------------------------------------------------------------------------------
def _tokens(s: str) -> set[str]:
    return {w[:-1] if w.endswith("s") and len(w) > 4 else w for w in re.findall(r"[^\W_]+", s.lower()) if len(w) > 2 and w not in _SMALL}


def _pieces(conn: Connection, tenant: str, brand: str) -> list[dict[str, Any]]:
    """The newest version of the brand's pieces with what the planner compares."""
    from brain_nexus.core.content_passport import content_id_of

    out: dict[str, dict[str, Any]] = {}
    for r in conn.execute(text(
            "SELECT execution_id, idempotency_key, objective->>'pipeline' AS format, objective->>'language' AS language,"
            " coalesce(result->'state'->>'title', objective->>'topic', '') AS title, coalesce(result->'state'->>'selected_topic',"
            " objective->>'topic', '') AS topic, result->'state'->'script'->'sources' AS sources, result->'state'->>'approval_id' AS"
            " approval_id FROM brain_executions WHERE tenant_id = :t AND brand_id = :b AND objective->>'kind' = 'production_run_b9c'"
            " AND NOT (objective ? 'test') AND result->'state'->>'approval_id' IS NOT NULL ORDER BY created_at DESC LIMIT :n"),
            {"t": tenant, "b": brand, "n": MAX_COMPARED}).mappings():
        cid = content_id_of(conn, tenant, dict(r))
        if cid not in out:
            out[cid] = {"content_id": cid, "format": r["format"], "language": r["language"] or "en", "title": r["title"],
                        "tokens": _tokens(f"{r['title']} {r['topic']}"), "sources": {str(x) for x in r["sources"] or []}}
    for r in conn.execute(text(
            "SELECT DISTINCT ON (native_id) native_id, content_id, format, body, withdrawn FROM native_versions WHERE tenant_id = :t"
            " AND brand_id = :b ORDER BY native_id, revision DESC"), {"t": tenant, "b": brand}).mappings():
        base = out.get(r["content_id"])
        if base and not r["withdrawn"]:
            title = str((r["body"] or {}).get("title") or base["title"])
            out[f"nv-{r['native_id']}"] = {**base, "content_id": f"nv-{r['native_id']}", "format": r["format"], "title": title,
                                           "tokens": base["tokens"] | _tokens(title)}
    return list(out.values())


def _why(a: dict[str, Any], b: dict[str, Any]) -> tuple[float, str] | None:
    """How well two pieces belong together, and why in words; ``None``: not well enough to propose."""
    both, words = a["sources"] & b["sources"], a["tokens"] & b["tokens"]
    near = len(words) / max(1, min(len(a["tokens"]), len(b["tokens"])))
    if a["language"] != b["language"] or not (near >= 0.6 and len(words) >= 2 or both and near >= 0.3):
        return None
    said = ([f"both use {len(both)} of the same approved knowledge entries"] if both else []) + (
        [f"both are about {', '.join(sorted(words)[:4])}"] if words else [])
    text_ = " and ".join(said)
    return near + len(both) / max(1, min(len(a["sources"]) or 1, len(b["sources"]) or 1)), text_[0].upper() + text_[1:] + "."


def propose(conn: Connection, tenant: str, brand: str, content_id: str, actor: str) -> int:
    """Store the planner's proposals for one piece, both ways. A relation somebody removed is not proposed again."""
    pieces = _pieces(conn, tenant, brand)
    me = next((x for x in pieces if x["content_id"] == content_id), None)
    if me is None:
        return 0
    best: dict[tuple[str, str], tuple[float, str, str]] = {}
    for other in pieces:
        if other["content_id"] == content_id or (why := _why(me, other)) is None:
            continue
        a, b = sorted((me, other), key=lambda x: RANK.get(x["format"], 9))
        if RANK.get(a["format"], 9) >= RANK.get(b["format"], 9) or b["format"] not in RANK:
            continue
        key = (a["content_id"], LEADS[RANK[b["format"]]])
        if key not in best or why[0] > best[key][0]:
            best[key] = (why[0], b["content_id"], why[1])
    made = 0
    for (src, kind), (_, dst, reason) in best.items():
        made += conn.execute(text(
            "INSERT INTO content_relations (relation_id, tenant_id, brand_id, from_content, to_content, kind, source, reason,"
            " created_by) SELECT :i, :t, :b, :f, :o, :k, 'planner', :r, :by WHERE NOT EXISTS (SELECT 1 FROM content_relations WHERE"
            " tenant_id = :t AND from_content = :f AND kind = :k AND (to_content = :o OR state = 'accepted'))"
            " ON CONFLICT DO NOTHING"),
            {"i": uuid.uuid4(), "t": tenant, "b": brand, "f": src, "o": dst, "k": kind, "r": reason[:500], "by": actor[:200]}).rowcount
    return made


def described(conn: Connection, tenant: str, brand: str, content_id: str, known: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """The relations of a piece that nobody removed, each with the other piece in words and its public address."""
    from brain_nexus.core.native_versions import format_label

    out = []
    for r in _relations(conn, tenant, brand, content_id):
        if r["state"] == "removed":
            continue
        to = r["from_content"] == content_id
        i = r["to_content"] if to else r["from_content"]
        x, link = known.get(i) or {}, next((y["url"] for y in public_places(conn, tenant, brand, i) if y["url"]), None)
        out.append({"relation_id": str(r["relation_id"]), "direction": "to" if to else "from", "kind": r["kind"], "kind_label": KINDS[r["kind"]],
                    "state": r["state"], "source": r["source"], "reason": r["reason"], "decided_by": r["decided_by"],
                    "piece": {"content_id": i, "title": x.get("title") or "A piece that is not in the list any more",
                              "format_label": format_label(x.get("format") or ""), "public": link is not None, "link": link}})
    return out


def around(conn: Connection, tenant: str, brand: str, content_id: str) -> list[dict[str, Any]]:
    return described(conn, tenant, brand, content_id, {x["content_id"]: x for x in _pieces(conn, tenant, brand)})


# ---- what people do ------------------------------------------------------------------------------------------------------
class RelatedContent(PieceStore):
    def view(self, p: Principal, content_id: str, tenant_id: str | None = None) -> dict[str, Any]:
        it = self.reads(p, content_id, tenant_id)
        with self.db.scoped(it.tid, it.brand) as conn:
            return self._view(conn, p, it.tid, it.brand, it.cid)

    def _view(self, conn: Connection, p: Principal, tid: str, brand: str, cid: str) -> dict[str, Any]:
        from brain_nexus.core.native_versions import format_label

        known = {x["content_id"]: x for x in _pieces(conn, tid, brand)}
        why = self.may(p)
        step = next_step(conn, tid, brand, cid)
        return {"content_id": cid, "link": {k: step[k] for k in ("to", "link", "label")},
                "relations": described(conn, tid, brand, cid, known),
                "choices": [{"content_id": x["content_id"], "title": x["title"], "format_label": format_label(x["format"])}
                            for x in known.values() if x["content_id"] != cid][:100],
                "can_change": why is None, "why_not": why}

    def propose(self, p: Principal, content_id: str) -> dict[str, Any]:
        it = self.acts(p, content_id)
        with self.db.scoped(it.tid, it.brand) as conn:
            made = propose(conn, it.tid, it.brand, it.cid, p.actor_id)
            if made:
                self.audit(conn, p, it.tid, it.brand, "content.relations_proposed", it.cid, {"content_id": it.cid, "proposed": made})
            return self._view(conn, p, it.tid, it.brand, it.cid)

    def add(self, p: Principal, content_id: str, to_content: str, kind: str, reason: str) -> dict[str, Any]:
        """A relation a person makes is accepted at once; it takes the place of the accepted one of its kind."""
        it = self.acts(p, content_id)
        if to_content == it.cid:
            raise ContentError(422, "SAME_PIECE", "A piece cannot lead to itself.")
        with self.db.scoped(it.tid, it.brand) as conn:
            if all(x["content_id"] != to_content for x in _pieces(conn, it.tid, it.brand)):
                raise ContentError(404, "NOT_FOUND", "The other piece was not found in this brand.")
            self._make_room(conn, p, it.tid, it.cid, kind, to_content)
            try:
                with conn.begin_nested():
                    conn.execute(text(
                        "INSERT INTO content_relations (relation_id, tenant_id, brand_id, from_content, to_content, kind, state,"
                        " source, reason, created_by, decided_by, decided_at) VALUES (:i, :t, :b, :f, :o, :k, 'accepted', 'person',"
                        " :r, :by, :by, clock_timestamp())"),
                        {"i": uuid.uuid4(), "t": it.tid, "b": it.brand, "f": it.cid, "o": to_content, "k": kind, "r": reason.strip(),
                         "by": p.actor_id})
            except IntegrityError:
                raise ContentError(409, "ALREADY_RELATED", "This relation exists already.") from None
            self.audit(conn, p, it.tid, it.brand, "content.relation_added", it.cid, {"to": to_content, "kind": kind})
            return self._view(conn, p, it.tid, it.brand, it.cid)

    @staticmethod
    def _make_room(conn: Connection, p: Principal, tid: str, from_content: str, kind: str, to_content: str) -> None:
        """The accepted relation of this kind, and an open proposal of the same one, end here."""
        conn.execute(text(
            "UPDATE content_relations SET state = 'removed', decided_by = :by, decided_at = clock_timestamp() WHERE tenant_id = :t AND"
            " from_content = :f AND kind = :k AND (state = 'accepted' AND to_content <> :o OR state = 'proposed' AND to_content = :o)"),
            {"t": tid, "f": from_content, "k": kind, "o": to_content, "by": p.actor_id})

    def decide(self, p: Principal, content_id: str, relation_id: str, accept: bool) -> dict[str, Any]:
        it = self.acts(p, content_id)
        with self.db.scoped(it.tid, it.brand) as conn:
            r = conn.execute(text(
                "SELECT relation_id, from_content, to_content, kind, state FROM content_relations WHERE tenant_id = :t AND"
                " relation_id = :i AND (from_content = :c OR to_content = :c) FOR UPDATE"),
                {"t": it.tid, "i": uid(relation_id, "relation"), "c": it.cid}).mappings().first()
            if r is None or r["state"] == "removed":
                raise ContentError(404, "NOT_FOUND", "relation not found")
            if accept and r["state"] == "accepted":
                raise ContentError(409, "ALREADY_ACCEPTED", "This relation is accepted already.")
            if accept:
                conn.execute(text(
                    "UPDATE content_relations SET state = 'removed', decided_by = :by, decided_at = clock_timestamp() WHERE tenant_id = :t"
                    " AND from_content = :f AND kind = :k AND state = 'accepted'"),
                    {"t": it.tid, "f": r["from_content"], "k": r["kind"], "by": p.actor_id})
            conn.execute(text("UPDATE content_relations SET state = :s, decided_by = :by, decided_at = clock_timestamp() WHERE tenant_id"
                              " = :t AND relation_id = :i"), {"s": "accepted" if accept else "removed", "by": p.actor_id, "t": it.tid,
                                                              "i": r["relation_id"]})
            self.audit(conn, p, it.tid, it.brand, "content.relation_accepted" if accept else "content.relation_removed", it.cid,
                       {"from": r["from_content"], "to": r["to_content"], "kind": r["kind"]})
            return self._view(conn, p, it.tid, it.brand, it.cid)


__all__ = ["FORMAT_LABELS", "KINDS", "RelatedContent", "approved_link", "broken", "link_line", "next_step", "propose", "public_places",
           "url_of"]
