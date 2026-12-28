"""One piece from its claims to its results (Mission 45): claim, source, piece, version, publication, figures, follow-up. Read-only.

Nothing is stored for this view. Each step is read from the record that already exists: ``knowledge_references`` (what a run
really used), ``brand_claims`` with their decisions, the production runs, their approvals and passports, the publications, the
newest figures of the platform, what the link of the piece brought, and the relations to other pieces. A step without a record is named as missing.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.core.authz import Principal, is_client
from brain_nexus.core.clients import row
from brain_nexus.core.content_items import ContentError
from brain_nexus.core.piece_store import Piece, PieceStore, approvals_of
from brain_nexus.core.related_content import around
from brain_nexus.memory.claims import state as claim_state
from brain_nexus.memory.experiments import METRICS

CLAIM_NOW = {"in_use": "Approved", "waiting_for_review": "Waits for a second person", "waiting_for_second_review": "Waits for a second confirmation",
             "challenged": "Doubted, left out until this is settled", "expired": "Its end date has passed", "rejected": "Refused", "withdrawn": "Withdrawn"}
STEPS = ("claims", "sources", "versions", "publications", "figures", "follow_ups")
HOW = {"reported": "reported by the page of the link", "by_hand": "entered by a person", "practice": "practice"}


class ClaimPath(PieceStore):
    def view(self, p: Principal, content_id: str, tenant_id: str | None = None) -> dict[str, Any]:
        if is_client(p):
            raise ContentError(403, "FORBIDDEN", "only the team of the brand sees what a piece was made from")
        it = self.reads(p, content_id, tenant_id)
        with self.db.scoped(it.tid, it.brand) as conn:
            versions = self._versions(conn, it)
            known = self._knowledge(conn, it)
            related = around(conn, it.tid, it.brand, it.cid)
            places = self._publications(conn, it, {v["approval_id"]: v["version"] for v in versions if v["approval_id"]})
        claims = [k for k in known if k["claim"]]
        done = [x for x in places if x["state"] == "PUBLISHED"]
        real = [x for x in done if not x["practice"]]
        missing = {"claims": None if claims else "No claim that two people stand behind was used in this piece.",
                   "sources": None if known else "No run of this piece recorded what it was made from.",
                   "versions": None if any(v["execution_id"] for v in versions) else "No production run is recorded for this piece.",
                   "publications": None if real else "Only a practice run went through. Nothing was published." if done else "It was prepared, but it is not published." if places else "It is not published, and nothing was prepared.",
                   "figures": None if any(x["figures"] or x["link_results"] for x in places) else
                   "No figures were read for this publication yet." if real else "Figures exist only after a publication.",
                   "follow_ups": None if any(r["direction"] == "to" for r in related) else "No piece is chosen that follows this one."}
        return {"content_id": it.cid, "brand_id": it.brand, "claims": claims, "other_knowledge": [{k: v for k, v in x.items() if k != "claim"} for x in known if not x["claim"]],
                "versions": versions, "publications": places,
                "follow_ups": [{**{k: r[k] for k in ("direction", "kind_label", "state", "reason")}, **{k: r["piece"][k] for k in ("content_id", "title", "format_label", "link")}}
                               for r in related], "missing": [{"step": s, "text": missing[s]} for s in STEPS if missing[s]]}

    def _versions(self, conn: Connection, it: Piece) -> list[dict[str, Any]]:
        """Every version with its run, what was decided about it, and the passport that decision was about."""
        found = {str(r["execution_id"]): r for r in conn.execute(text(
            "SELECT e.execution_id, e.created_at AS made_at, a.approval_id, a.decision, a.approver_id AS decided_by, a.decided_at, p.version AS passport_version FROM"
            " brain_executions e LEFT JOIN approvals a ON a.approval_id::text = e.result -> 'state' ->> 'approval_id' AND a.tenant_id = e.tenant_id LEFT JOIN"
            " content_passport_approvals b ON b.approval_id = a.approval_id AND b.content_version = a.content_version AND b.tenant_id = a.tenant_id LEFT JOIN"
            " content_passports p ON p.passport_id = b.passport_id AND p.tenant_id = b.tenant_id WHERE e.tenant_id = :t AND e.brand_id = :b AND e.execution_id ="
            " ANY(CAST(:e AS uuid[]))"), {"t": it.tid, "b": it.brand, "e": [r for r in it.runs if r]}).mappings()}
        out = []
        for n, run_id in enumerate(it.runs, 1):
            r = row(found[run_id]) if run_id in found else {}
            out.append({"version": n, "execution_id": run_id or None, "approval_id": str(r["approval_id"]) if r.get("approval_id") else None,
                        **{k: r.get(k) for k in ("made_at", "decision", "decided_by", "decided_at", "passport_version")}})
        return out

    def _knowledge(self, conn: Connection, it: Piece) -> list[dict[str, Any]]:
        """What the runs of this piece really used, once per entry, with the versions that used it."""
        number = {r: n for n, r in enumerate(it.runs, 1) if r}
        if not number:
            return []
        rows = conn.execute(text(
            "SELECT item_id, level, (array_agg(title ORDER BY created_at DESC) FILTER (WHERE btrim(title) <> ''))[1] AS title,"
            " (array_agg(source_label ORDER BY created_at DESC) FILTER (WHERE btrim(source_label) <> ''))[1] AS source,"
            " bool_or(usage = 'cited') AS cited, bool_or(synthetic) AS practice, array_agg(DISTINCT execution_id::text) AS runs FROM knowledge_references"
            " WHERE tenant_id = :t AND brand_id = :b AND execution_id = ANY(CAST(:e AS uuid[])) AND usage IN ('provided', 'cited') GROUP BY item_id, level"
            " ORDER BY 5 DESC, 3 LIMIT 100"), {"t": it.tid, "b": it.brand, "e": list(number)}).mappings().all()
        found = {f"research_item:{r['item_id']}": ", ".join(x for x in (r["name"], r["url"]) if x) for r in conn.execute(text(  # where it was read, not its number
            "SELECT i.item_id, i.url, s.name FROM research_items i LEFT JOIN research_sources s ON s.source_id = i.source_id AND s.tenant_id = i.tenant_id"
            " WHERE i.tenant_id = :t AND i.brand_id = :b AND 'research_item:' || i.item_id::text = ANY(:r)"),
            {"t": it.tid, "b": it.brand, "r": [r["source"] for r in rows if r["source"]]}).mappings()}
        claims = self._claims(conn, it, [r["item_id"] for r in rows if r["level"] == "brand"])
        return [{"title": r["title"] or "Entry without a title", "level": r["level"], "source": found.get(r["source"]) or r["source"], "cited": r["cited"], "practice": r["practice"],
                 "versions": sorted(number[x] for x in r["runs"]), "claim": claims.get(r["item_id"]) if r["level"] == "brand" else None} for r in rows]

    def _claims(self, conn: Connection, it: Piece, chunks: list[str]) -> dict[str, dict[str, Any]]:
        now, out = datetime.now(timezone.utc), {}
        for c in conn.execute(text("SELECT * FROM brand_claims WHERE tenant_id = :t AND brand_id = :b AND chunk_id::text = ANY(:c)"),
                              {"t": it.tid, "b": it.brand, "c": chunks}).mappings():
            said = [dict(d) for d in conn.execute(text("SELECT decision, actor_id, decided_at FROM brand_claim_decisions WHERE claim_id = :i ORDER BY decided_at,"
                                                       " decision_id"), {"i": c["claim_id"]}).mappings()]
            s = claim_state(c["kind"], said, c["expires_at"], now)
            out[str(c["chunk_id"])] = {
                "claim_id": str(c["claim_id"]), "statement": c["statement"], "kind": c["kind"], "state": s, "state_text": CLAIM_NOW[s],
                "sources": [{"title": x["title"], "url": x.get("url"), "quote": x["quote"]} for x in c["sources"]], "calculated": c["calculation"] is not None,
                "entered_by": c["submitted_by"], "confirmed_by": [d["actor_id"] for d in said if d["decision"] in ("supported", "expert_confirmed")]}
        return out

    def _publications(self, conn: Connection, it: Piece, version_of: dict[str, int]) -> list[dict[str, Any]]:
        rows = conn.execute(text(
            "SELECT j.job_id, j.approval_id, j.platform, j.state, j.platform_ref, j.synthetic, m.placement_url, m.placed_by, (SELECT min(e.created_at) FROM"
            " publication_job_events e WHERE e.job_id = j.job_id AND e.state = 'PUBLISHED') AS published_at, coalesce(j.asset_sha256 = a.asset_sha256, false) AS exact"
            " FROM publication_jobs j LEFT JOIN approvals a ON a.approval_id = j.approval_id AND a.tenant_id = j.tenant_id LEFT JOIN manual_releases m ON m.job_id ="
            " j.job_id AND m.tenant_id = j.tenant_id AND m.outcome = 'PUBLISHED' WHERE j.tenant_id = :t AND j.brand_id = :b AND j.approval_id = ANY(CAST(:a AS uuid[]))"
            " ORDER BY j.created_at DESC LIMIT 50"), {"t": it.tid, "b": it.brand, "a": approvals_of(conn, it.tid, it.brand, it.cid)}).mappings().all()
        return [{"job_id": str(r["job_id"]), "platform": r["platform"], "version": version_of.get(str(r["approval_id"])), "state": r["state"], "practice": r["synthetic"],
                 "exact": r["exact"], "published_at": row(r)["published_at"], "platform_ref": r["platform_ref"],
                 "address": r["placement_url"], "placed_by": r["placed_by"], "figures": self._figures(conn, it, r), "link_results": self._link(conn, it, r["job_id"])}
                for r in rows]

    def _figures(self, conn: Connection, it: Piece, job: Any) -> dict[str, Any] | None:
        """The newest reading of the platform for this very video, of the same kind (practice or real) as the publication."""
        if job["platform"] != "youtube" or not job["platform_ref"]:
            return None
        s = conn.execute(text(
            "SELECT period_start, period_end, metrics, synthetic, created_at FROM youtube_analytics_snapshots WHERE tenant_id = :t AND brand_id = :b AND level = 'video'"
            " AND video_id = :v AND synthetic = :syn ORDER BY period_end DESC, period_start, revision DESC LIMIT 1"),
            {"t": it.tid, "b": it.brand, "v": job["platform_ref"], "syn": job["synthetic"]}).mappings().first()
        if s is None:
            return None
        return {"from_day": s["period_start"].isoformat(), "to_day": s["period_end"].isoformat(), "read_at": row(s)["created_at"], "practice": s["synthetic"],
                "values": [{"label": label, "value": float(s["metrics"][k])} for k, label in METRICS.items() if s["metrics"].get(k) is not None]}

    def _link(self, conn: Connection, it: Piece, job_id: uuid.UUID) -> list[dict[str, Any]]:
        """Clicks and results of the link of this publication; what was taken back later is not counted."""
        rows = conn.execute(text(
            "SELECT CASE WHEN e.synthetic THEN 'practice' WHEN e.recorded_via = 'person' THEN 'by_hand' ELSE 'reported' END AS how, count(*) FILTER (WHERE e.kind ="
            " 'click') AS clicks, count(*) FILTER (WHERE e.kind = 'conversion') AS results, max(e.occurred_at) AS last_at FROM counted_visits e WHERE e.tenant_id = :t"
            " AND e.brand_id = :b AND e.job_id = :j AND e.kind <> 'reversal' AND NOT EXISTS (SELECT 1 FROM counted_visits x WHERE x.takes_back = e.event_id) GROUP BY 1"
            " ORDER BY 1"), {"t": it.tid, "b": it.brand, "j": job_id}).mappings()
        return [{**{k: v for k, v in row(r).items() if k != "how"}, "how": r["how"], "how_text": HOW[r["how"]]} for r in rows]


__all__ = ["ClaimPath"]
