"""News needs knowledge of its own (Mission 45, TR04-06).

A brand's notes count for an ordinary piece when they share a tag with the order, also when that tag is only the category. For
something that just happened this is not enough: general notes of the category say nothing about it, and a piece made of them would
speak about something else under the name of the news. So when the subject is an approved breaking observation of the brand,

* only a note that answers the subject itself counts, however long the subject is and whoever started the piece;
* knowledge of the industry may stand beside such a note, but is none by itself;
* a piece made from the observation (``from_signal``) also has the statement that was approved with it.

Without any of them the piece is held and says so, like every subject without knowledge.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import text

from brain_nexus.agents.central_brain import brand_voice, signal_piece
from brain_nexus.agents.central_brain.contracts import ContextItem, ContextStatus, Trust
from brain_nexus.memory import search

KEY = "breaking_subject"
# an approval that was taken back makes it no ordinary subject again
_SEEN = text(
    "SELECT DISTINCT o ->> 'topic' FROM brain_executions e JOIN approvals a ON a.tenant_id = e.tenant_id AND a.approval_id = e.approval_id"
    " AND a.decision IN ('GO', 'REVOKED') CROSS JOIN LATERAL jsonb_array_elements(e.result -> 'opportunities') o WHERE e.tenant_id = :t"
    " AND e.brand_id = :b AND e.spec_workflow_id = 'W03' AND jsonb_typeof(e.result -> 'opportunities') = 'array'"
    " AND o ->> 'stream' = 'breaking_trends'")


def look(db: Any, tenant: str, brand: str, topic: str | None, correlation_id: str | None = None) -> ContextItem | None:
    """The mark of a piece about breaking news of this brand; None for every other subject."""
    from brain_nexus.publishing.calendar import topic_key

    if not topic:
        return None
    with db.scoped(tenant, brand) as conn:
        want = topic_key(topic)
        if not any(topic_key(t[:120]) == want for t in conn.execute(_SEEN, {"t": tenant, "b": brand}).scalars() if t):
            return None
        sig = brand_voice._run_of(conn, brand, correlation_id).get("from_signal")
    return ContextItem(key=KEY, status=ContextStatus.AVAILABLE, value={"topic": topic, "approved_news": _news(sig)},
                       source="db:brain_executions (approved observation)", trust=Trust.SYSTEM)


def _news(sig: dict[str, Any] | None) -> list[dict[str, Any]]:
    return [{"item_id": f["item_id"], "kind": "knowledge", "title": str((sig or {})["topic"])[:120], "tags": [], "content": f["text"],
             "source_ref": f["source_ref"], "version": 1} for f in signal_piece.fact(sig)]


def answers(rows: list[dict[str, Any]], topic: str) -> list[dict[str, Any]]:
    return [r for r, m in search.ranked(rows, topic) if m.relevance >= search.GROUNDS]


def own_evidence(evidence: dict[str, Any], topic: str) -> dict[str, Any]:
    """The brand's memory without the approved passages that say nothing about the news."""
    proof = [i for i in evidence["items"] if i.get("usage") == "claim_support"]
    fit = {id(i) for i in answers(proof, topic)}
    out = {str(i["chunk_id"]) for i in proof if id(i) not in fit}
    return {**evidence, "items": [i for i in evidence["items"] if str(i["chunk_id"]) not in out],
            "claim_support_ids": [c for c in evidence.get("claim_support_ids") or [] if str(c) not in out]}


def nothing_known(ctx: Any) -> bool:
    """News without one note about it: knowledge of the industry does not stand in for it."""
    tk = ctx.get("topic_knowledge")
    return ctx.get(KEY) is not None and not (tk is not None and tk.value)


__all__ = ["KEY", "answers", "look", "nothing_known", "own_evidence"]
