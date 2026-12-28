"""What became of the approved observations of a brand (Mission 46, abilities C002 and C006). Read only; nothing is stored for it.

For each observation: how long it took to the first request or brief, how long to the approved piece, which pieces came of it and what
they achieved. Every link is one the work itself wrote when it began, never a guess from a similar title:

* a run that was started from an observation names it (``objective.from_signal``), and an update of a day names all it joins;
* a run whose subject is the title of an entry taken over from research names that entry (``objective.from_entry``);
* a run whose subject was chosen from stored knowledge keeps the approved signals that spoke for the chosen subject;
* a run keeps which approved entry its subject or its words name (``knowledge_references``). One that was only given to the writer
  does not count: every piece about a similar subject gets it.

A piece without such a record is counted as "not recorded". What was not measured is null and never zero. Nothing here changes how often
a source is read or what a subject needs: a person decides that and sees these figures beside it.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime
from statistics import median
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.agents.central_brain import research_history, signal_piece
from brain_nexus.core.access_scope import READING
from brain_nexus.core.approval_subjects import content_ids
from brain_nexus.core.authz import Principal
from brain_nexus.core.claim_path import ClaimPath
from brain_nexus.core.clients import row
from brain_nexus.core.content_passport import content_id_of
from brain_nexus.core.piece_store import Piece
from brain_nexus.sandbox.intelligence_analysis import GENERATOR

SHOWN = 100  # the newest observations; the counts say when there are more
WHY = {"nothing": "No piece came of it, so there is nothing to measure.", "in_work": "Its piece is not approved yet.", "refused": "Its piece was refused.",
       "taken_back": "The approval of its piece was taken back.", "unpublished": "Nothing of it was published, so there are no figures.",
       "practice": "Only a practice run went through. Nothing was published.", "unread": "It is published, but no figures were read yet."}

_RUNS = text(
    "SELECT e.execution_id, e.idempotency_key, e.created_at, coalesce(e.result -> 'state' ->> 'title', e.objective ->> 'topic') AS title, e.objective -> 'from_signal' AS made_of,"
    " e.objective -> 'from_entry' ->> 'chunk_id' AS begun_with,"
    " jsonb_path_query_first(e.result, '$.stages[*] ? (@.key == \"topic_selection\").evidence.topic_choice.selected.signals') AS chosen_by, a.decision,"
    " a.decided_at, (SELECT array_agg(DISTINCT k.item_id) FROM knowledge_references k WHERE k.tenant_id = e.tenant_id AND k.brand_id = e.brand_id AND"
    "  k.execution_id = e.execution_id AND k.usage = 'cited' AND k.item_id = ANY(:c)) AS cites FROM brain_executions e LEFT JOIN approvals a ON"
    " a.tenant_id = e.tenant_id AND a.approval_id::text = e.result -> 'state' ->> 'approval_id' WHERE e.tenant_id = :t AND e.brand_id = :b AND"
    " (CAST(:p AS text) IS NULL OR e.property_id = :p) AND e.objective ->> 'kind' = 'production_run_b9c' AND NOT (e.objective ? 'test') AND"
    " (e.objective ? 'from_signal' OR e.objective -> 'from_entry' ->> 'chunk_id' = ANY(:c) OR e.execution_id IN (SELECT k.execution_id FROM knowledge_references k WHERE k.tenant_id = :t AND k.brand_id = :b AND"
    "  (k.purpose = 'approved_signal' AND k.item_id = ANY(:r) OR k.usage = 'cited' AND k.item_id = ANY(:c)))) ORDER BY e.created_at")
_DAYS = text(  # the updates of a day: the newest state of each, and when it began
    "SELECT DISTINCT ON (n.native_id) n.content_id, n.body -> 'news' AS news, n.body ->> 'day' AS day, min(n.created_at) OVER (PARTITION BY n.native_id) AS created_at,"
    " a.decision, a.decided_at FROM native_versions n LEFT JOIN LATERAL (SELECT decision, decided_at FROM approvals x WHERE x.tenant_id = n.tenant_id AND"
    " x.brand_id = n.brand_id AND x.subject_ref LIKE 'native:' || n.native_id::text || ':%' ORDER BY x.created_at DESC LIMIT 1) a ON true WHERE n.tenant_id = :t AND"
    " n.brand_id = :b AND n.format = 'digest' AND (CAST(:p AS text) IS NULL OR n.property_id = :p) ORDER BY n.native_id, n.revision DESC")
_ENTRIES = text(  # research a person took over, once another person approved it
    "SELECT i.item_id::text AS item_id, i.title, i.knowledge_chunk_id::text AS chunk, i.synthetic, i.source_id::text AS source_id, coalesce(s.name, 'Entered by hand') AS source,"
    " v.created_at AS confirmed_at FROM research_items i JOIN LATERAL (SELECT r.decision, r.created_at FROM memory_chunk_reviews r WHERE r.tenant_id = i.tenant_id AND"
    " r.brand_id = i.brand_id AND r.chunk_id = i.knowledge_chunk_id ORDER BY r.created_at DESC, r.review_id DESC LIMIT 1) v ON v.decision = 'APPROVED' LEFT JOIN"
    " research_sources s ON s.tenant_id = i.tenant_id AND s.brand_id = i.brand_id AND s.source_id = i.source_id WHERE i.tenant_id = :t AND i.brand_id = :b AND"
    " i.revoked_at IS NULL ORDER BY v.created_at DESC LIMIT 500")
_FOUND = text(
    "SELECT metadata ->> 'topic' AS topic, title, source_items, synthetic, created_at, expires_at FROM trend_signals WHERE tenant_id = :t AND brand_id = :b AND"
    " metadata ->> 'generator' = :g ORDER BY created_at DESC LIMIT 2000")
_BRIEFS = text(
    "SELECT generated_at, sections FROM intelligence_briefs WHERE tenant_id = :t AND brand_id = :b AND generated_at >= :s AND status <> 'archived' ORDER BY generated_at LIMIT 400")
_BEHIND = text(
    "SELECT i.item_id::text AS item_id, i.knowledge_chunk_id::text AS chunk, s.name FROM research_items i LEFT JOIN research_sources s ON s.tenant_id = i.tenant_id AND"
    " s.brand_id = i.brand_id AND s.source_id = i.source_id WHERE i.tenant_id = :t AND i.brand_id = :b AND i.revoked_at IS NULL AND i.item_id::text = ANY(:i)")
_SOURCES = text(  # the first reading brings old entries along, so only later ones say how fast a source is read
    "WITH x AS (SELECT source_id, published_at, collected_at, min(collected_at) OVER (PARTITION BY source_id) AS first FROM research_items WHERE tenant_id = :t AND"
    " brand_id = :b AND source_id::text = ANY(:s)) SELECT s.source_id::text AS source_id, s.fetch_interval_minutes, s.collector, (SELECT round(extract(epoch FROM"
    " percentile_cont(0.5) WITHIN GROUP (ORDER BY x.collected_at - x.published_at)) / 60)::int FROM x WHERE x.source_id = s.source_id AND x.collected_at > x.first +"
    " interval '1 minute' AND x.collected_at >= x.published_at) AS read_after FROM research_sources s WHERE s.tenant_id = :t AND s.brand_id = :b AND s.source_id::text = ANY(:s)")
_APPROVED = text(
    "SELECT a.approval_id::text FROM brain_executions e JOIN approvals a ON a.tenant_id = e.tenant_id AND a.approval_id::text = e.result -> 'state' ->> 'approval_id' AND"
    " a.decision = 'GO' WHERE e.tenant_id = :t AND e.brand_id = :b AND (CAST(:p AS text) IS NULL OR e.property_id = :p) AND e.objective ->> 'kind' ="
    " 'production_run_b9c' AND NOT (e.objective ? 'test')")


_ENTRY = text(
    "SELECT i.item_id::text AS item_id, c.chunk_id::text AS chunk_id FROM research_items i JOIN memory_chunks c ON c.tenant_id = i.tenant_id AND c.brand_id = i.brand_id AND"
    " c.chunk_id = i.knowledge_chunk_id AND (c.expires_at IS NULL OR c.expires_at > now()) WHERE i.tenant_id = :t AND i.brand_id = :b AND i.revoked_at IS NULL AND"
    " lower(btrim(regexp_replace(i.title, '\\s+', ' ', 'g'))) = :w AND (SELECT r.decision FROM memory_chunk_reviews r WHERE r.chunk_id = c.chunk_id ORDER BY"
    " r.created_at DESC, r.review_id DESC LIMIT 1) = 'APPROVED' AND NOT EXISTS (SELECT 1 FROM memory_revocations v WHERE v.chunk_id = c.chunk_id) ORDER BY i.created_at"
    " DESC, i.item_id LIMIT 1")


def entry_of(conn: Connection, tenant: str, brand: str, topic: str) -> dict[str, str] | None:
    """The approved entry from research whose title is exactly this subject; None for every other subject."""
    r = conn.execute(_ENTRY, {"t": tenant, "b": brand, "w": " ".join(topic.split()).lower()}).mappings().first()
    return dict(r) if r else None


def minutes(a: datetime | None, b: datetime | None) -> int | None:
    return None if a is None or b is None or b < a else round((b - a).total_seconds() / 60)


def usual(values: Iterable[int | None]) -> int | None:
    v = [x for x in values if x is not None]
    return round(median(v)) if v else None


def episodes(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Each analysis writes its subjects anew. The same subject again before it ran out is the same one; after that it is a new one."""
    out: list[dict[str, Any]] = []
    open_: dict[str, dict[str, Any]] = {}
    for r in sorted(rows, key=lambda r: r["created_at"]):
        e = open_.get(r["topic"])
        if e is None or e["ends"] is None or r["created_at"] > e["ends"]:
            e = open_[r["topic"]] = {"topic": r["topic"], "title": r["title"].partition(": ")[2] or r["title"], "confirmed_at": r["created_at"], "items": set(), "practice": False}
            out.append(e)
        e["ends"] = r["expires_at"]
        e["items"] |= {str(x) for x in r["source_items"] or []}
        e["practice"] |= bool(r["synthetic"])
    return out


def names(sections: Any) -> set[str]:
    """The subjects a brief speaks about."""
    out: set[str] = set()
    for s in sections or []:
        c = s.get("content") if isinstance(s, dict) else None
        if isinstance(c, dict) and s.get("key") in ("trends", "opportunities"):
            out |= {str(x["topic"]) for x in [*(c.get("topics") or []), *(c.get("items") or [])] if isinstance(x, dict) and x.get("topic")}
    return out


class ObservationResults:
    def __init__(self, db: Any, settings: Any):
        self.db, self.paths = db, ClaimPath(db, settings)

    def view(self, p: Principal, tenant: str, brand: str) -> dict[str, Any]:
        reading, prop = READING.get(), p.scope.property_id
        limited = prop is not None or (reading is not None and brand not in reading.brands)
        a = {"t": tenant, "b": brand}
        with self.db.scoped(tenant, brand) as conn:
            seen = [*self._entered(conn, tenant, brand), *self._taken_over(conn, a), *self._found(conn, a)]
            seen.sort(key=lambda x: x["confirmed_at"].timestamp() if x["confirmed_at"] else 0.0, reverse=True)
            pieces = self._pieces(conn, a, prop, seen)
            if not limited:  # a request belongs to the whole brand
                by = {signal_piece.key(x["sig"], 0)[:-1]: x for x in seen if x["sig"]}
                for r in self._requests(conn, tenant, list(by)):
                    by[r["start"]]["steps"].append(r["first_at"])
            linked = {c["content_id"] for c in pieces}
            done = {c for c in content_ids(conn, tenant, list(conn.execute(_APPROVED, {**a, "p": prop}).scalars())).values()}
            self._results(conn, a, [c for c in pieces if c["state"] == "approved"])
            items = [self._one(x) for x in seen]
            sources = self._sources(conn, a, seen, items)
        return {"brand_id": brand, "limited": limited, "items": items[:SHOWN], "more": max(0, len(items) - SHOWN), "sources": sources, "pieces_not_recorded": len(done - linked)}

    # ---- the observations ------------------------------------------------------------------------------------------------------
    @staticmethod
    def _new(how: str, ref: str, topic: str, seen_by: list[str], at: datetime | None, practice: bool, **kw: Any) -> dict[str, Any]:
        return {"how": how, "ref": ref, "topic": topic, "seen_by": seen_by, "confirmed_at": at, "practice": practice, "steps": [], "pieces": {}, "sig": None, "chunks": set(), "ends": None,
                "places": [(None, s) for s in seen_by], **kw}

    def _entered(self, conn: Connection, tenant: str, brand: str) -> list[dict[str, Any]]:
        out = []
        for r in research_history.approved_in(conn, tenant, brand, "W03"):
            for s in signal_piece.of_run(r):
                if s["code"] != "SIGNAL_TRADE_CALL":
                    topic = "An entry with personal details" if s["code"] == "SIGNAL_PERSONAL" else s["topic"]
                    out.append(self._new("entered", signal_piece.item_ref(s), topic, s["seen_by"], r["decided_at"], s["practice"], sig=s))
        return out

    def _taken_over(self, conn: Connection, a: dict[str, Any]) -> list[dict[str, Any]]:
        return [self._new("taken_over", f"entry:{r['item_id']}", r["title"] or "Entry without a title", [r["source"]], r["confirmed_at"], r["synthetic"], chunks={r["chunk"]},
                          places=[(r["source_id"], r["source"])]) for r in conn.execute(_ENTRIES, a).mappings()]

    def _found(self, conn: Connection, a: dict[str, Any]) -> list[dict[str, Any]]:
        """The subjects the analysis found and confirmed by its own rule; no person approved them, so the counts per source leave them out."""
        found = episodes([dict(r) for r in conn.execute(_FOUND, {**a, "g": GENERATOR}).mappings()])
        if not found:
            return []
        behind = {r["item_id"]: r for r in conn.execute(_BEHIND, {**a, "i": sorted(set().union(*(e["items"] for e in found)))}).mappings()}
        briefs = [(r["generated_at"], names(r["sections"])) for r in conn.execute(_BRIEFS, {**a, "s": min(e["confirmed_at"] for e in found)}).mappings()]
        out = []
        for e in found:
            rows = [behind[i] for i in e["items"] if i in behind]
            brief = next((at for at, said in briefs if at >= e["confirmed_at"] and (e["ends"] is None or at <= e["ends"]) and e["topic"] in said), None)
            out.append(self._new("found", f"found:{e['topic']}:{e['confirmed_at']:%Y%m%d%H%M%S}", e["title"], sorted({r["name"] for r in rows if r["name"]}), e["confirmed_at"], e["practice"],
                                 chunks={r["chunk"] for r in rows if r["chunk"]}, steps=[brief] if brief else [], ends=e["ends"], places=[]))
        return out

    # ---- what came of them -----------------------------------------------------------------------------------------------------
    @staticmethod
    def _requests(conn: Connection, tenant: str, starts: list[str]) -> list[Any]:
        return conn.execute(text(
            "SELECT * FROM (SELECT left(idempotency_key, length(idempotency_key) - strpos(reverse(idempotency_key), ':') + 1) AS start, min(created_at) AS first_at"
            " FROM client_content_requests WHERE tenant_id = :t AND idempotency_key LIKE 'signal:%' GROUP BY 1) q WHERE start = ANY(:s)"), {"t": tenant, "s": starts}).mappings().all() if starts else []

    def _pieces(self, conn: Connection, a: dict[str, Any], prop: str | None, seen: list[dict[str, Any]]) -> list[dict[str, Any]]:
        sig = {(x["sig"]["run_id"], x["sig"]["signal_id"]): x for x in seen if x["sig"]}
        subject = {(x["sig"]["run_id"], x["sig"]["topic"].strip().lower()): x for x in seen if x["sig"]}
        chunk: dict[str, list[dict[str, Any]]] = {}
        for x in seen:
            for c in x["chunks"]:
                chunk.setdefault(c, []).append(x)
        all_: dict[str, dict[str, Any]] = {}

        def add(cid: str, title: str | None, r: Any, to: list[dict[str, Any]]) -> None:
            c = all_.setdefault(cid, {"content_id": cid, "title": title or "Piece without a title", "state": "in_work", "approved_at": None, "said": [], "results": [], "why": None})
            c["title"] = title or c["title"]
            c["said"].append((r["decision"], r["decided_at"]))
            for x in to:
                x["steps"].append(r["created_at"])
                x["pieces"][cid] = c

        for r in conn.execute(_RUNS, {**a, "p": prop, "c": sorted(chunk), "r": sorted({k[0] for k in sig})}).mappings():
            m = r["made_of"] or {}
            to = [x for x in (sig.get((str(m.get("run_id")), str(m.get("signal_id")))), *(subject.get((str(s.get("run_id")), str(s.get("topic")).strip().lower())) for s in r["chosen_by"] or [])) if x]
            to += [x for c in {*(r["cites"] or []), r["begun_with"]} for x in chunk.get(c, []) if x["confirmed_at"] <= r["created_at"] and (x["ends"] is None or r["created_at"] <= x["ends"])]
            if to:
                add(content_id_of(conn, a["t"], dict(r)), r["title"], r, to)
        for r in conn.execute(_DAYS, {**a, "p": prop}).mappings():
            if to := [x for e in r["news"] or [] if (x := sig.get((str(e.get("run_id")), str(e.get("signal_id")))))]:
                add(r["content_id"], f"Update of the day, {r['day']}", r, to)
        for c in all_.values():
            said = c.pop("said")
            if any(d == "GO" for d, _ in said):
                c["state"], c["approved_at"] = "approved", min((at for d, at in said if d == "GO" and at), default=None)
            elif said[-1][0] in ("REJECTED", "REVOKED"):
                c["state"] = {"REJECTED": "refused", "REVOKED": "taken_back"}[said[-1][0]]
        return list(all_.values())

    def _results(self, conn: Connection, a: dict[str, Any], pieces: list[dict[str, Any]]) -> None:
        out = conn.execute(text("SELECT DISTINCT approval_id::text FROM publication_jobs WHERE tenant_id = :t AND brand_id = :b AND state = 'PUBLISHED' AND approval_id IS NOT NULL"), a).scalars()
        published = set(content_ids(conn, a["t"], list(out)).values())
        for c in pieces:
            jobs = [j for j in self.paths._publications(conn, Piece(a["t"], a["b"], c["content_id"], 0, (), {}), {}) if j["state"] == "PUBLISHED"] if c["content_id"] in published else []
            real = [j for j in jobs if not j["practice"]]
            for j in real:
                c["results"] += [{"label": v["label"], "value": v["value"], "platform": j["platform"]} for v in (j["figures"] or {}).get("values", [])]
                got = [x for x in j["link_results"] if x["how"] != "practice"]
                if got:
                    c["results"] += [{"label": k, "value": float(sum(x[f] for x in got)), "platform": j["platform"]} for k, f in (("Clicks on its link", "clicks"), ("Results of its link", "results"))]
            c["why"] = None if c["results"] else WHY["unread" if real else "practice" if jobs else "unpublished"]

    @staticmethod
    def _one(x: dict[str, Any]) -> dict[str, Any]:
        pieces = list(x["pieces"].values())
        done = [c for c in pieces if c["state"] == "approved"]
        times = [m for c in done if (m := minutes(x["confirmed_at"], c["approved_at"])) is not None]
        return {**{k: x[k] for k in ("how", "ref", "topic", "seen_by", "practice")}, "confirmed_at": row({"v": x["confirmed_at"]})["v"],
                "first_step_minutes": min((m for s in x["steps"] if (m := minutes(x["confirmed_at"], s)) is not None), default=None), "begun": bool(x["steps"]),
                "piece_minutes": min(times, default=None), "why_no_piece": None if done else WHY[pieces[-1]["state"] if pieces else "nothing"],
                "pieces": [{**c, "approved_at": row({"v": c["approved_at"]})["v"], "why": c["why"] if c["state"] == "approved" else WHY[c["state"]]} for c in pieces]}

    @staticmethod
    def _sources(conn: Connection, a: dict[str, Any], seen: list[dict[str, Any]], items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        by: dict[tuple[Any, str, bool], list[dict[str, Any]]] = {}
        for x, i in zip(seen, items, strict=True):
            for sid, name in x["places"]:
                by.setdefault((sid, name, x["practice"]), []).append(i)
        kept = {r["source_id"]: r for r in conn.execute(_SOURCES, {**a, "s": sorted({k[0] for k in by if k[0]})}).mappings()}
        out = []
        for (sid, name, practice), of in by.items():
            s = kept.get(sid)
            auto = s is not None and s["collector"] != "manual"
            out.append({"source": name, "practice": practice, "approved": len(of), "with_piece": sum(i["why_no_piece"] is None for i in of),
                        "usual_step_minutes": usual(i["first_step_minutes"] for i in of), "usual_piece_minutes": usual(i["piece_minutes"] for i in of),
                        "read_every_minutes": s["fetch_interval_minutes"] if auto else None, "read_after_minutes": s["read_after"] if auto else None})
        return sorted(out, key=lambda s: (s["practice"], -s["with_piece"], -s["approved"], s["source"]))


__all__ = ["SHOWN", "ObservationResults", "entry_of", "episodes", "minutes", "names", "usual"]
