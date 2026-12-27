"""From the visits and results of published pieces to a learning proposal (Mission 45; PROPOSED, beyond RC4).

A fixed rule reads what the registered journeys counted (``conversion_events``) and says which piece stands out. It never
writes or applies anything by itself: a person turns a finding into a proposal, and the Learning Center does the rest
(evaluation, approval by a second person, activation, the way back). Views are no part of it.

* What a website reported, what a person recorded and what was only practice are three groups. They are never added up, and
  neither are two platforms. A finding from practice says so and counts as practice wherever it is used.
* Too few pieces, visits or results: the group says what is missing and names no piece.
* A piece stands out when its share of visits with a result is higher than that of all other pieces of its group by more than
  chance (one-sided exact test, the level divided by the number of pieces that were looked at).
* The pieces differ in more than their topic. The words are "seen together", never "because of"; a planned comparison
  (experiments) is the way to know more.
"""

from __future__ import annotations

from math import comb
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.core.authz import Principal, is_client
from brain_nexus.core.clients import ClientError

TARGET = "results:topics"
MIN_PIECES, MIN_VISITS, MIN_RESULTS, CHANCE = 5, 100, 5, 0.05  # provisional: people may set others
HOW = {"reported": "reported by the website", "by_hand": "recorded by a person", "practice": "practice, not real"}
MOST_TOPICS = 12


def by_chance(results: int, visits: int, other_results: int, other_visits: int) -> float:
    """How often a piece would get at least so many of all results if every visit were the same (Fisher's exact test)."""
    n, k = visits + other_visits, results + other_results
    return sum(comb(visits, i) * comb(other_visits, k - i) for i in range(results, min(k, visits) + 1)) / comb(n, k)


def _pieces(conn: Connection, tenant: str, brand: str) -> list[dict[str, Any]]:
    """Visits and results per published piece and kind of evidence; a result that was taken back does not count."""
    return [dict(r) for r in conn.execute(text(
        "SELECT e.job_id::text AS job_id, j.platform, CASE WHEN e.synthetic THEN 'practice' WHEN e.recorded_via = 'person' THEN 'by_hand' ELSE"
        " 'reported' END AS how, count(*) FILTER (WHERE e.kind = 'click') AS visits, count(*) FILTER (WHERE e.kind = 'conversion' AND NOT"
        " EXISTS (SELECT 1 FROM conversion_events x WHERE x.reverses = e.event_id)) AS results, max(r.run_id) AS run_id, max(r.topic) AS topic"
        " FROM conversion_events e JOIN publication_jobs j ON j.job_id = e.job_id LEFT JOIN LATERAL (SELECT b.execution_id::text AS run_id,"
        " coalesce(b.result->'state'->>'selected_topic', b.objective->>'topic') AS topic FROM brain_executions b WHERE b.tenant_id = :t AND"
        " b.brand_id = :b AND b.objective->>'kind' = 'production_run_b9c' AND b.result->'state'->>'approval_id' = j.approval_id::text"
        " ORDER BY b.created_at DESC LIMIT 1) r ON true WHERE e.tenant_id = :t AND e.brand_id = :b GROUP BY 1, 2, 3 ORDER BY 2, 3, 1"),
        {"t": tenant, "b": brand}).mappings()]


def look(pieces: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """One answer per platform and kind of evidence. Pure: the same figures give the same answer."""
    out = []
    for platform, how in sorted({(p["platform"], p["how"]) for p in pieces}, key=lambda x: (x[0], list(HOW).index(x[1]))):
        own = [p for p in pieces if (p["platform"], p["how"]) == (platform, how) and p["visits"]]
        visits, results = sum(p["visits"] for p in own), sum(p["results"] for p in own)
        g: dict[str, Any] = {"platform": platform, "how": how, "pieces": len(own), "visits": visits, "results": results, "findings": []}
        missing = [f"{need} {what} (there are {have})" for need, what, have in (
            (MIN_PIECES, "published pieces with visits", len(own)), (MIN_VISITS, "visits", visits), (MIN_RESULTS, "results", results)) if have < need]
        if missing:
            out.append({**g, "state": "too_few", "text": "Too little to say anything. It takes at least " + ", ".join(missing) + "."})
            continue
        for p in own:
            rest_v, rest_r = visits - p["visits"], results - p["results"]
            if p["results"] < MIN_RESULTS or not p["run_id"] or not p["topic"] or not rest_v:
                continue
            if p["results"] * rest_v > rest_r * p["visits"] and by_chance(p["results"], p["visits"], rest_r, rest_v) <= CHANCE / len(own):
                g["findings"].append({
                    "job_id": p["job_id"], "run_id": p["run_id"], "topic": p["topic"][:120].strip(), "visits": p["visits"], "results": p["results"],
                    "text": f"{p['results']} of {p['visits']} visits from this piece led to a result, {rest_r} of {rest_v} from the other"
                            f" {len(own) - 1} pieces. This was seen together; it does not show that the topic is the reason."})
        n = len(g["findings"])
        out.append({**g, "state": "found" if n else "no_difference", "text": f"{n} of {len(own)} pieces stand{'s' if n == 1 else ''} out." if n else
                    "No piece stands out by more than chance. Nothing is suggested."})
    return out


class ResultLearning:
    def __init__(self, center: Any):
        self.center, self.db = center, center.db

    def _scope(self, p: Principal, brand_id: str) -> tuple[str, str]:
        if is_client(p):
            raise ClientError(403, "FORBIDDEN", "the Learning Center is internal")
        return self.center._scope(p, "brand", None, brand_id)

    @staticmethod
    def _proposed(conn: Connection, tenant: str, brand: str) -> dict[str, dict[str, str]]:
        return {r["run"]: {"proposal_id": str(r["proposal_id"]), "status": r["status"]} for r in conn.execute(text(
            "SELECT payload->'source'->>'execution_id' AS run, proposal_id, status FROM learning_proposals WHERE tenant_id = :t AND"
            " brand_id = :b AND kind = 'strategy' AND payload->'source'->>'kind' = 'results' ORDER BY proposed_at"),
            {"t": tenant, "b": brand}).mappings()}

    def view(self, p: Principal, brand_id: str) -> dict[str, Any]:
        tenant, brand = self._scope(p, brand_id)
        with self.db.scoped(tenant, brand) as conn:
            groups, had = look(_pieces(conn, tenant, brand)), self._proposed(conn, tenant, brand)
        for g in groups:
            for f in g["findings"]:
                f["proposal"] = had.get(f["run_id"])
        return {"brand_id": brand, "groups": groups, "applied_by_itself": False,
                "rule": f"A piece is named when at least {MIN_PIECES} pieces with {MIN_VISITS} visits and {MIN_RESULTS} results were counted"
                        " and its share of visits with a result is higher than chance explains. A person proposes, another one approves."}

    def propose(self, p: Principal, *, brand_id: str, job_id: str, how: str, note: str | None = None) -> tuple[dict[str, Any], bool]:
        """One finding as a proposal: topics like this one come first. It joins the topics that are in use from earlier results."""
        from brain_nexus.agents.central_brain.brand_voice import screen

        tenant, brand = self._scope(p, brand_id)
        with self.db.scoped(tenant, brand) as conn:
            groups = look(_pieces(conn, tenant, brand))
            active = conn.execute(text("SELECT proposal_id::text, payload FROM learning_proposals WHERE tenant_id = :t AND brand_id = :b AND"
                                       " scope_level = 'brand' AND kind = 'strategy' AND target_key = :k AND status = 'ACTIVE'"),
                                  {"t": tenant, "b": brand, "k": TARGET}).first()
        g, f = next(((g, f) for g in groups for f in g["findings"] if (f["job_id"], g["how"]) == (job_id, how)), (None, None))
        if g is None or f is None:
            raise ClientError(409, "NO_FINDING", "the figures do not name this piece now; look at them again")
        kept, _no = screen("proposal", f["topic"])
        if not kept:
            raise ClientError(422, "NOT_LEARNABLE", "the topic of this piece cannot be used as guidance")
        have = list(((active[1] or {}).get("topic_preferences") or {}).get("reinforce") or []) if active else []
        if f["topic"].lower() in {h.lower() for h in have}:
            raise ClientError(409, "ALREADY_ACTIVE", "topics like this one already come first")
        if len(have) >= MOST_TOPICS:
            raise ClientError(409, "TOO_MUCH_GUIDANCE", f"{MOST_TOPICS} topics from results are in use; take one version back first")
        source = {"kind": "results", "execution_id": f["run_id"], "workflow": "journeys", "job_id": job_id, "platform": g["platform"], "how": how,
                  "pieces": g["pieces"], "visits": f["visits"], "results": f["results"], "all_visits": g["visits"], "all_results": g["results"],
                  "evidence_synthetic_only": how == "practice", "adds": f["topic"], "builds_on": active[0] if active else None}
        why = f"{HOW[how].capitalize()}: {f['text']}" + (f" {note.strip()}" if (note or "").strip() else "")
        return self.center._create(p, {
            "scope_level": "brand", "tenant_id": tenant, "brand_id": brand, "kind": "strategy", "target_key": TARGET, "rationale": why[:2000],
            "payload": {"topic_mix": {"other": 1.0}, "topic_preferences": {"reinforce": [*have, f["topic"]]}}}, source)


__all__ = ["CHANCE", "MIN_PIECES", "MIN_RESULTS", "MIN_VISITS", "ResultLearning", "TARGET", "by_chance", "look"]
