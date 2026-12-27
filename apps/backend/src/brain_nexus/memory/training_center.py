"""The Intelligence and Training Center of one brand (Mission 45, addendum part 3; PROPOSED): one overview, one page of feedback.

Nothing is stored here and nothing is estimated: every figure is counted now from the store the page behind it shows, by the same rule
where that page has one (``library.STATES``, ``context_views.stored``, ``feedback_learning.insights``). A figure nobody recorded is
None ("not reported"), never zero.

``overview``: what is known, what waits for a person, when sources were last read, what the last pieces were given, what people said.
``feedback``: every judgement of a person about a piece, a reference, a piece of knowledge or an instruction, and where it led.

A read-only account of a client sees figures of its brand and its own words; how the agents are instructed and what is learned stays
with the team, as on the pages these figures come from.
"""

from __future__ import annotations

import re
from typing import Any

from sqlalchemy import text

from brain_nexus.core.authz import Principal, is_client
from brain_nexus.core.clients import row
from brain_nexus.memory import feedback_learning as FL
from brain_nexus.memory.library import STATES
from brain_nexus.memory.withdrawals import piece_title

ABOUT = ("piece", "reference", "knowledge", "instruction")
PER_STORE = 200
_HERE = "e.tenant_id = :t AND e.level = 'client' AND (e.brand_id IS NULL OR e.brand_id = :b)"
SAID = {"change_request": "Change asked for", "rejection": "Refused", "approval_note": "Note of an approval", "wish": "Wish", "correction": "Correction",
        "example": "Example", "mistake": "Mistake found", "rating": "Rating", "approved": "Approved", "refused": "Refused", "instruction": "Better instruction"}
# the state of a learning proposal in one word for the page; the Learning Center holds the rest
PROPOSAL = {"PROPOSED": "waiting", "EVALUATED": "waiting", "APPROVED": "waiting", "ACTIVE": "applied"}


def _one(conn: Any, sql: str, a: dict[str, Any]) -> dict[str, Any]:
    return row(conn.execute(text(sql), a).mappings().one())


def overview(db: Any, settings: Any, p: Principal, tenant: str, brand: str) -> dict[str, Any]:
    from brain_nexus.agents.central_brain.context_views import stored

    team, a = not is_client(p), {"t": tenant, "b": brand}
    with db.scoped(tenant, brand) as conn:
        docs = _one(conn, "SELECT " + ", ".join(f"count(*) FILTER (WHERE {sql}) AS {k}" for k, sql in STATES.items() if k != "deleted")
                    + f", count(*) FILTER (WHERE {STATES['in_use']} AND e.purpose <> 'guide' AND e.ai_use = 'unknown') AS ai_undecided"  # 0116: held back from AI
                      f", max(e.updated_at) AS changed_at FROM knowledge_entries e WHERE {_HERE}", a)
        work = _one(conn, "SELECT count(*) FILTER (WHERE j.finished_at IS NULL) AS running, max(j.finished_at) AS last_finished_at FROM knowledge_feed_jobs j"
                          " JOIN knowledge_entries e ON e.entry_id = j.entry_id AND e.tenant_id = j.tenant_id WHERE " + _HERE, a)
        sources = _one(conn, "SELECT count(*) FILTER (WHERE status = 'active') AS active, count(*) FILTER (WHERE status = 'paused') AS paused,"
                             " count(*) FILTER (WHERE status = 'active' AND schedule_error IS NOT NULL) AS failing, max(last_collected_at) AS last_read_at"
                             " FROM knowledge_sources WHERE tenant_id = :t AND level = 'client'", a)
        allowed = conn.execute(text("SELECT EXISTS (SELECT 1 FROM brand_knowledge_grants WHERE tenant_id = :t AND brand_id = :b AND status = 'active')"), a).scalar_one()
        pieces = [row(r) for r in conn.execute(text(
            f"SELECT x.execution_id, {piece_title('x')}, max(k.created_at) AS used_at,"
            " count(DISTINCT k.item_ref) FILTER (WHERE k.usage IN ('provided', 'cited')) AS given, count(DISTINCT k.item_ref) FILTER (WHERE k.usage = 'cited') AS named"
            " FROM knowledge_references k JOIN brain_executions x ON x.execution_id = k.execution_id WHERE k.tenant_id = :t AND k.brand_id = :b"
            " GROUP BY x.execution_id, x.objective ORDER BY used_at DESC, x.execution_id LIMIT 5"), a).mappings()]
        asked = _one(conn, "SELECT count(*) AS n, max(created_at) AS last_at FROM knowledge_tries WHERE tenant_id = :t AND brand_id = :b"
                           " AND created_at > now() - interval '30 days'", a)
        references = _one(conn, "SELECT count(*) FILTER (WHERE verdict = 'approved') AS approved, count(*) FILTER (WHERE verdict = 'pending') AS waiting"
                                " FROM creative_references WHERE tenant_id = :t AND brand_id = :b AND archived_at IS NULL", a)
        memory_waiting = conn.execute(text(
            "SELECT count(*) FROM memory_chunks c WHERE c.brand_id = :b AND c.trust <> 'trusted' AND (c.expires_at IS NULL OR c.expires_at > now()) AND NOT EXISTS"
            " (SELECT 1 FROM memory_chunk_reviews r WHERE r.chunk_id = c.chunk_id) AND NOT EXISTS (SELECT 1 FROM memory_revocations v WHERE v.chunk_id = c.chunk_id)"),
            a).scalar_one() if team else None
        learning = {k: int(n) for k, n in conn.execute(text(
            "SELECT status, count(*) FROM learning_proposals WHERE tenant_id = :t AND brand_id = :b GROUP BY status"), a).all()} if team else None
        drafts = conn.execute(text(
            "SELECT count(DISTINCT d.draft_id) FROM prompt_drafts d WHERE d.tenant_id = :t AND d.brand_id = :b AND NOT EXISTS (SELECT 1 FROM prompt_draft_events e"
            " WHERE e.draft_id = d.draft_id AND e.kind IN ('sent', 'set_aside'))"), a).scalar_one() if team else None
    said = feedback(db, p, tenant, brand, limit=1)
    waiting = None if learning is None else sum(n for k, n in learning.items() if PROPOSAL.get(k) == "waiting")
    return {"tenant_id": tenant, "brand_id": brand, "team": team, "documents": docs, "work": work, "sources": sources, "client_knowledge_allowed": bool(allowed),
            "known": stored(db, settings, tenant, brand) if team else None, "last_pieces": pieces, "questions_30_days": asked, "references": references,
            "memory_waiting": memory_waiting, "instruction_drafts": drafts,
            "learning": None if learning is None else {"waiting": waiting, "applied": learning.get("ACTIVE", 0)},
            "feedback": {"total": said["total"], "open": said["open"], "more": said["more"]}}


def _led(state: str, text_: str, to: str | None = None, ref: str | None = None) -> dict[str, Any]:
    """state: open (a person has to decide), waiting (a decision runs), applied, closed, counted."""
    return {"state": state, "text": text_, "to": to, "ref": ref}


def _pieces(conn: Any, a: dict[str, Any], team: bool) -> list[dict[str, Any]]:
    seen = FL.observations(conn, a["t"], a["b"], PER_STORE)
    found, left = FL.insights(seen)
    of = {e["id"]: i for i in found for e in i["evidence"]}
    why = {x["id"]: x["why"] for x in left}
    aside = {k for k, d in conn.execute(text("SELECT DISTINCT ON (insight_key) insight_key, decision FROM learning_insight_decisions WHERE tenant_id = :t AND"
                                             " brand_id = :b ORDER BY insight_key, decided_at DESC"), a).all() if d == "set_aside"}
    used = {str(k): (str(i), s) for i, s, src in conn.execute(text(
        "SELECT proposal_id, status, payload -> 'source' FROM learning_proposals WHERE tenant_id = :t AND brand_id = :b AND payload -> 'source' ->> 'kind' ="
        " 'feedback' ORDER BY proposed_at"), a).all() for k in (src or {}).get("insights") or []}
    # a request for changes led to the next version of the same piece, when one was made after it
    after: dict[str, list[tuple[Any, int]]] = {}
    for c, v, at in conn.execute(text("SELECT content_id, source_version, created_at FROM content_revisions WHERE tenant_id = :t AND brand_id = :b AND new_run_id IS NOT"
                                      " NULL ORDER BY created_at LIMIT 2000"), a).all():
        after.setdefault(c, []).append((at, v + 1))
    out = []
    for o in seen:
        i = of.get(o["id"])
        if i and i["key"] in used:
            pid, status = used[i["key"]]
            state = PROPOSAL.get(status, "closed")
            led = _led(state, {"applied": "A learning proposal from it is in use: the next pieces follow it.", "waiting": "A learning proposal was made from it and waits for a decision.",
                               "closed": "A learning proposal was made from it and is not in use."}[state], "proposal", pid)
        elif i and i["key"] in aside:
            led = _led("closed", "Set aside by a person: it is not learned.", "proposal")
        elif o["kind"] == "change_request" and (new := [v for _, v in after.get(o["piece"], []) if v > (o["version"] or 0)]):
            led = _led("applied", f"Version {new[0]} of the piece was made after it." + (" It could also hold for the next pieces." if i else ""), "piece", o["piece"])
        elif i:
            led = _led("open", "Nobody decided yet whether it holds for the next pieces.", "proposal")
        elif o["kind"] == "change_request":
            led = _led("open", "No new version of the piece yet.", "piece", o["piece"])
        else:
            led = _led("closed", why.get(o["id"]) or "It is about this one piece: people read it, nothing is learned from it by itself.", "piece", o["piece"])
        if not team and led["to"] == "proposal":  # what is learned is decided inside the team
            led = _led(led["state"], {"applied": "The next pieces follow it.", "open": "Kept for the team.", "waiting": "The team is looking at it."}.get(
                led["state"], "It is about this piece."), "piece", o["piece"])
        out.append({"id": f"said:{o['id']}", "about": "piece", "kind": o["kind"], "said": o["said"], "by": o["by"], "at": o["at"], "practice": o["practice"],
                    "subject": o["piece"], "version": o["version"], "ref": o["piece"], "led_to": led})
    for r in conn.execute(text("SELECT feedback_id, content_id, content_version, scores, verdict, practice, given_by, created_at FROM content_feedback WHERE tenant_id = :t"
                               " AND brand_id = :b AND (scores <> '{}'::jsonb OR verdict IS NOT NULL) ORDER BY created_at DESC LIMIT :n"), a).mappings():
        s = [float(x) for x in (r["scores"] or {}).values()]
        words = [f"{sum(s) / len(s):.1f} of 5 on average, {len(s)} question{'' if len(s) == 1 else 's'}"] if s else []
        words += [{"use": "would use it", "do_not_use": "would not use it"}[r["verdict"]]] if r["verdict"] else []
        out.append({"id": f"rated:{r['feedback_id']}", "about": "piece", "kind": "rating", "said": "; ".join(words), "by": r["given_by"], "at": row(r)["created_at"],
                    "practice": bool(r["practice"]), "subject": r["content_id"], "version": r["content_version"], "ref": r["content_id"],
                    "led_to": _led("counted", "Counted in the averages of this brand.", "averages")})
    for r in conn.execute(text("SELECT rating_id, content_id, use_it, note, rater_id, created_at FROM quality_ratings WHERE tenant_id = :t AND brand_id = :b"
                               " ORDER BY created_at DESC LIMIT :n"), a).mappings():
        out.append({"id": f"judged:{r['rating_id']}", "about": "piece", "kind": "rating", "said": r["note"] or ("Would use it." if r["use_it"] else "Would not use it."),
                    "by": r["rater_id"], "at": row(r)["created_at"], "practice": False, "subject": r["content_id"], "version": None, "ref": r["content_id"],
                    "led_to": _led("counted", "Compared with what the automatic check said.", "quality")})
    for r in conn.execute(text("SELECT rating_id, report_id, publish, note, rater, created_at FROM creative_ratings WHERE tenant_id = :t AND brand_id = :b"
                               " ORDER BY created_at DESC LIMIT :n"), a).mappings():
        out.append({"id": f"picture:{r['rating_id']}", "about": "piece", "kind": "rating", "said": r["note"] or ("Would publish it." if r["publish"] else "Would not publish it."),
                    "by": r["rater"], "at": row(r)["created_at"], "practice": False, "subject": None, "version": None, "ref": r["report_id"],
                    "led_to": _led("counted", "Compared with what the automatic check said.", "ratings")})
    for r in conn.execute(text("SELECT content_id, content_version, what_is_wrong, state, closed_note, opened_by, opened_at FROM content_corrections"
                               " WHERE tenant_id = :t AND brand_id = :b ORDER BY opened_at DESC LIMIT :n"), a).mappings():
        done = r["state"] == "closed"
        out.append({"id": f"mistake:{r['content_id']}:{r['content_version']}:{row(r)['opened_at']}", "about": "piece", "kind": "mistake", "said": r["what_is_wrong"], "by": r["opened_by"],
                    "at": row(r)["opened_at"], "practice": False, "subject": r["content_id"], "version": r["content_version"], "ref": r["content_id"],
                    "led_to": _led("applied" if done else "open", f"Settled: {r['closed_note']}" if done else "The piece is held until the mistake is settled.", "correction")})
    ids = sorted({x["ref"][3:] for x in out if re.fullmatch(r"(pr|ar)-[0-9a-f-]{36}", x["ref"] or "")})  # the topic a piece was ordered with
    titles = {k: v for k, v in conn.execute(text(
        "SELECT execution_id::text, left(coalesce(objective ->> 'topic', objective ->> 'title', objective ->> 'goal'), 200) FROM brain_executions WHERE tenant_id = :t"
        " AND brand_id = :b AND execution_id = ANY(CAST(:i AS uuid[]))"), {**a, "i": ids}).all()} if ids else {}
    return [{**x, "subject": titles.get((x["ref"] or "")[3:])} for x in out]


def _references(conn: Any, a: dict[str, Any]) -> list[dict[str, Any]]:
    used = {k: int(n) for k, n in conn.execute(text(
        "SELECT x, count(*) FROM creative_briefs, jsonb_array_elements_text(coalesce(brief->'guide'->'refs', '[]'::jsonb)) x WHERE tenant_id = :t AND brand_id = :b"
        " AND jsonb_typeof(brief->'guide') = 'object' GROUP BY x"), a).all()}
    out = []
    for r in conn.execute(text("SELECT reference_id, title, verdict, verdict_reason, decided_by, decided_at, archived_at FROM creative_references WHERE tenant_id = :t AND"
                               " brand_id = :b AND verdict <> 'pending' ORDER BY decided_at DESC LIMIT :n"), a).mappings():
        n, good = used.get(str(r["reference_id"]), 0), r["verdict"] == "approved"
        led = (_led("closed", "Kept as an example of what the brand does not want." if not good else "It was put away later.", "reference") if not good or r["archived_at"]
               else _led("applied", f"Guided {n} brief{'' if n == 1 else 's'}.", "reference") if n else _led("waiting", "Approved, and not used in a brief yet.", "reference"))
        out.append({"id": f"reference:{r['reference_id']}", "about": "reference", "kind": "approved" if good else "refused", "said": r["verdict_reason"], "by": r["decided_by"],
                    "at": row(r)["decided_at"], "practice": False, "subject": r["title"], "version": None, "ref": str(r["reference_id"]), "led_to": led})
    return out


def _knowledge(conn: Any, a: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    for r in conn.execute(text(
            "SELECT v.version_id, v.entry_id, v.version, v.review_state, v.review_note, v.reviewed_by, v.reviewed_at, v.status, e.title, e.status AS entry, e.synthetic,"
            " (SELECT count(DISTINCT k.execution_id) FROM knowledge_references k WHERE k.brand_id = :b AND k.entry_id = v.entry_id AND k.entry_version = v.version"
            " AND k.usage IN ('provided', 'cited')) AS pieces FROM knowledge_entry_versions v JOIN knowledge_entries e ON e.entry_id = v.entry_id AND e.tenant_id ="
            f" v.tenant_id WHERE {_HERE} AND v.review_state <> 'unreviewed' AND e.status <> 'deleted' ORDER BY v.reviewed_at DESC LIMIT :n"), a).mappings():
        n, good = int(r["pieces"]), r["review_state"] == "approved"
        if not good:
            led = _led("closed", "No agent reads this version.", "entry", str(r["entry_id"]))
        elif r["entry"] == "archived" or r["status"] == "old":
            led = _led("closed", "It was replaced or put away later." + (f" It was given to {n} piece{'' if n == 1 else 's'} before." if n else ""), "entry", str(r["entry_id"]))
        else:
            led = (_led("applied", f"Given to {n} piece{'' if n == 1 else 's'} of this brand.", "entry", str(r["entry_id"])) if n
                   else _led("waiting", "Approved, and not given to a piece yet.", "entry", str(r["entry_id"])))
        out.append({"id": f"entry:{r['version_id']}", "about": "knowledge", "kind": "approved" if good else "refused", "said": r["review_note"], "by": r["reviewed_by"],
                    "at": row(r)["reviewed_at"], "practice": bool(r["synthetic"]), "subject": r["title"], "version": r["version"], "ref": str(r["entry_id"]), "led_to": led})
    return out


def _instructions(conn: Any, a: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    for r in conn.execute(text(
            "SELECT DISTINCT ON (d.draft_id) d.draft_id, d.revision, d.role_id, d.reason, d.saved_by, d.saved_at, (SELECT e.kind FROM prompt_draft_events e WHERE"
            " e.draft_id = d.draft_id AND e.kind IN ('sent', 'set_aside') ORDER BY e.created_at DESC LIMIT 1) AS ended, EXISTS (SELECT 1 FROM prompt_draft_events e"
            " WHERE e.draft_id = d.draft_id AND e.revision = d.revision AND e.kind = 'tested') AS tested FROM prompt_drafts d WHERE d.tenant_id = :t AND d.brand_id = :b"
            " ORDER BY d.draft_id, d.revision DESC LIMIT :n"), a).mappings():
        led = (_led("waiting", "Sent to approval: Approvals shows the decision.", "approvals") if r["ended"] == "sent" else _led("closed", "Set aside.", "instruction") if r["ended"]
               else _led("open", "Tested, not sent to approval yet." if r["tested"] else "A draft, not tested yet.", "instruction"))
        out.append({"id": f"draft:{r['draft_id']}", "about": "instruction", "kind": "instruction", "said": r["reason"], "by": r["saved_by"], "at": row(r)["saved_at"],
                    "practice": False, "subject": r["role_id"], "version": r["revision"], "ref": r["role_id"], "led_to": led})
    return out


def feedback(db: Any, p: Principal, tenant: str, brand: str, *, about: str | None = None, state: str | None = None, limit: int = 50, offset: int = 0) -> dict[str, Any]:
    """Newest first. ``more``: one store holds more than is read here, so the totals are "at least"."""
    team, a = not is_client(p), {"t": tenant, "b": brand, "n": PER_STORE}
    with db.scoped(tenant, brand) as conn:
        parts = [_pieces(conn, a, team), _references(conn, a), _knowledge(conn, a), _instructions(conn, a) if team else []]
    rows = [r for part in parts for r in part if team or r["by"] == p.actor_id]
    counts = {k: sum(r["about"] == k for r in rows) for k in ABOUT if team or k != "instruction"}
    open_ = sum(r["led_to"]["state"] == "open" for r in rows)
    got = sorted((r for r in rows if about in (None, r["about"]) and state in (None, r["led_to"]["state"])), key=lambda r: (str(r["at"]), r["id"]), reverse=True)
    shown = [{**{k: v for k, v in r.items() if k != "by"}, "kind_text": SAID[r["kind"]], "yours": r["by"] == p.actor_id} for r in got[offset:offset + limit]]
    return {"tenant_id": tenant, "brand_id": brand, "team": team, "items": shown, "matching": len(got), "total": len(rows), "open": open_, "counts": counts,
            "more": any(len(part) >= PER_STORE for part in parts)}


__all__ = ["ABOUT", "feedback", "overview"]
