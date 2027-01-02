"""A question about the company, answered in the words of approved statements only (Mission 48; PROPOSED ADR-0089).

No model writes here: the answer is the list of statements that fit, each with its source, its words and its days. What is waiting, refused, withdrawn, too old, or not open for AI
is never part of it. A question that names a year is answered with that year alone. Without evidence the answer is "hold", and the question becomes a gap that somebody can close."""

from __future__ import annotations

from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.core.authz import Principal, is_client
from brain_nexus.core.clients import ClientError, row
from brain_nexus.core.redaction import secret_kinds
from brain_nexus.core.taxonomy import brand_principal, uuid_or_422
from brain_nexus.intelligence import rules as R
from brain_nexus.intelligence.profiles import Research

NO_EVIDENCE = "NO_APPROVED_EVIDENCE"


def gap(conn: Connection, tenant: str, brand: str, question: str, why: str, by: str) -> str:
    """The same question asked again counts, it does not become a second gap."""
    return str(conn.execute(text(
        "INSERT INTO ci_gaps AS g (tenant_id, brand_id, question, question_key, why, created_by) VALUES (:t, :b, :q, :k, :w, :a) ON CONFLICT (tenant_id, brand_id, question_key) DO UPDATE SET"
        " times = g.times + 1, why = EXCLUDED.why, updated_at = now(), state = CASE WHEN g.state = 'answered' THEN 'open' ELSE g.state END RETURNING gap_id"),
        {"t": tenant, "b": brand, "q": question[:500], "k": R.sha(question), "w": why[:300], "a": by}).scalar_one())


class Questions(Research):
    def ask(self, p: Principal, tenant: str, brand: str, question: str, *, k: int = 8, keep_gap: bool = True) -> dict[str, Any]:
        from brain_nexus.memory import search
        from brain_nexus.memory.find import find_knowledge

        self.reader(p, tenant, brand)
        q = " ".join(question.split())[:500]
        if len(q) < 3:
            raise ClientError(422, "VALIDATION_FAILED", "ask a question")
        if secret_kinds(q):
            raise ClientError(422, "SECRET_REFUSED", "the question looks like it contains a credential")
        named = R.days_in(q)
        found = find_knowledge(self.db, self.settings, brand_principal(p, tenant, brand), tenant, brand, q, k=30, levels=("client",), char_budget=60_000, clock=self.clock, approved_only=True)
        near = {it["item_id"]: it for it in found["items"] if it["relevance"] >= search.GROUNDS}
        with self.scope(tenant, brand) as conn:
            rows = {str(r["item_id"]): row(r) for r in conn.execute(text(
                "SELECT f.item_id, f.fact_id, f.kind, f.statement, f.quote, f.event_from, f.event_to, f.event_confidence, f.subject, f.confidence, f.synthetic, f.good_until,"
                " cardinality(f.also_in) + 1 AS places, d.url, d.title AS page_title, d.published_at, d.published_confidence, d.collected_at, s.name AS source, s.category"
                " FROM ci_facts f JOIN ci_documents d USING (document_id) JOIN ci_sources s ON s.source_id=f.source_id WHERE f.item_id = ANY(CAST(:i AS uuid[])) AND f.state='approved'"
                " AND f.stale_since IS NULL AND (f.good_until IS NULL OR f.good_until > now()) AND s.state IN ('approved', 'paused')"), {"i": list(near)}).mappings()}
            out, other = [], 0
            for iid, it in sorted(near.items(), key=lambda x: -x[1]["relevance"]):
                if (f := rows.get(iid)) is None:
                    continue
                if named and not (f["event_from"] and str(f["event_from"]) <= named[1].isoformat() and str(f["event_to"]) >= named[0].isoformat()):
                    other += 1  # it fits, but it happened at another time or nobody knows when
                    continue
                out.append({**{k2: v for k2, v in f.items() if k2 != "item_id"}, "found_by": it["found_by"], "relevance": it["relevance"], "why": it["why"]})
            out = out[:k]
            why = None if out else f"approved statements fit, but none about {named[0]} to {named[1]}" if other else "no approved statement answers this"
            gid = None
            if out:
                conn.execute(text("UPDATE ci_gaps SET state='answered', updated_at=now(), closed_by=:a WHERE question_key=:k AND state='open'"), {"a": p.actor_id, "k": R.sha(q)})
            elif keep_gap:
                gid = gap(conn, tenant, brand, q, why or "", p.actor_id)
        return {"question": q, "answered": bool(out), "hold": None if out else NO_EVIDENCE, "why": why, "statements": out, "at_another_time": other,
                "period": {"from": named[0].isoformat(), "to": named[1].isoformat()} if named else None, "gap_id": gid}

    def gaps(self, p: Principal, tenant: str, brand: str, state: str | None = "open", limit: int = 100) -> dict[str, Any]:
        self.reader(p, tenant, brand)
        with self.scope(tenant, brand) as conn:
            rows = [row(r) for r in conn.execute(text("SELECT gap_id, question, why, times, state, created_by, closed_by, created_at, updated_at FROM ci_gaps WHERE (CAST(:s AS text) IS NULL OR"
                                                      " state=:s) ORDER BY times DESC, updated_at DESC LIMIT :n"), {"s": state, "n": limit}).mappings()]
        try:
            brand_principal(p, tenant, brand)
            asks = not is_client(p)
        except ClientError:
            asks = False  # an administrator of the platform reads the lists; the answers belong to people of the brand
        return {"gaps": rows, "may_ask": asks, "may_change": self.may_write(p, tenant, brand)}

    def dismiss(self, p: Principal, tenant: str, brand: str, gap_id: str) -> dict[str, Any]:
        self.writer(p, tenant, brand)
        gid = uuid_or_422(gap_id, "gap_id")
        with self.scope(tenant, brand) as conn:
            if not conn.execute(text("UPDATE ci_gaps SET state='dismissed', closed_by=:a, updated_at=now() WHERE gap_id=:g AND state='open'"), {"a": p.actor_id, "g": gid}).rowcount:
                raise ClientError(409, "INVALID_STATE", "this question is not open")
            self.audit(conn, p, tenant, brand, "gap_dismissed", gid, {"gap_id": gid})
        return {"gap_id": gid, "state": "dismissed"}


__all__ = ["NO_EVIDENCE", "Questions", "gap"]
