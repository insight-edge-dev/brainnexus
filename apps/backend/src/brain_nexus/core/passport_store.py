"""What people see and do with the passport of a piece (Mission 45, T08): ``content_passport`` holds the rules."""

from __future__ import annotations

from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.core import approval_decision as AD
from brain_nexus.core import content_passport as CP
from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import row
from brain_nexus.core.content_items import ContentError
from brain_nexus.core.piece_store import Piece, PieceStore, approvals_of


class Passports(PieceStore):
    def _regulated(self) -> frozenset[str]:
        return self.settings.regulated_properties

    def view(self, p: Principal, content_id: str, tenant_id: str | None = None) -> dict[str, Any]:
        it = self.reads(p, content_id, tenant_id)
        with self.db.scoped(it.tid, it.brand) as conn:
            return self._view(conn, p, it)

    def _now(self, conn: Connection, it: Piece) -> tuple[dict[str, Any] | None, dict[str, Any] | None, CP.Live | None]:
        """(approval, the passport it is about, what the piece consists of now)."""
        run = CP.run_of_id(conn, it.tid, it.runs[-1]) if it.runs[-1] else None
        state = (run["result"] or {}).get("state") or {} if run else {}
        if run is None or not state.get("approval_id"):
            return None, None, None
        a = AD.load(conn, state["approval_id"])
        have = CP.bound(conn, it.tid, a["approval_id"], int(a["content_version"] or 1)) if a else None
        return a, have, CP.of_run(conn, it.tid, run, bound=have, regulated=self._regulated())

    def _view(self, conn: Connection, p: Principal, it: Piece) -> dict[str, Any]:
        a, have, live = self._now(conn, it)
        kept = CP.history(conn, it.tid, it.cid)
        last = kept[0] if kept else None
        changed = [CP.LABELS[k] for k in CP.differences(have or last, live)] if live else []
        why = self.may(p) or it.not_theirs
        places = [dict(r) for r in conn.execute(text(
            "SELECT j.job_id, j.platform, j.state, j.platform_ref, j.synthetic, j.receipt IS NOT NULL AS has_receipt, j.updated_at,"
            # COV-02: a receipt proves something about this piece only when its job carried exactly the approved hash for the same property
            " coalesce(j.asset_sha256 = a.asset_sha256 AND j.property_id IS NOT DISTINCT FROM a.property_id, false) AS exact FROM publication_jobs j"
            " LEFT JOIN approvals a ON a.approval_id = j.approval_id AND a.tenant_id = j.tenant_id AND a.brand_id = j.brand_id WHERE"
            " j.tenant_id = :t AND j.brand_id = :b AND j.approval_id = ANY(CAST(:a AS uuid[])) ORDER BY j.created_at DESC LIMIT 50"),
            {"t": it.tid, "b": it.brand, "a": approvals_of(conn, it.tid, it.brand, it.cid)}).mappings()]
        stop = AD.publish_authorization(conn, a, a["asset_sha256"], regulated_slugs=self._regulated()) if a else None
        return {
            "content_id": it.cid, "finished": live is not None, "passport_sha256": live.sha256 if live else None,
            "recorded_version": last["version"] if last else None, "is_recorded": bool(live and last and last["passport_sha256"] == live.sha256),
            "changed": changed, "components": live.components if live else [], "checks": live.checks if live else [],
            "offers": live.offers if live else [],
            "approval": None if a is None else {
                "approval_id": str(a["approval_id"]), "decision": a["decision"], "for_publication": a["approver_kind"] == "HUMAN_PUBLICATION",
                "passport_version": have["version"] if have else None,
                # what the page says in one sentence about the approval
                "state": ("open" if a["decision"] == "PENDING" else "rejected" if a["decision"] in ("REJECTED", "REVOKED") else
                          "changed" if have and live and have["passport_sha256"] != live.sha256 else "covers" if have else "older"),
                "confirmed": [CP.CHECKS[k] for k in (have or {}).get("confirmed") or [] if k in CP.CHECKS],
                "stopped_by": stop if a["decision"] == "GO" else None, "voided_because": a["invalidated_reason"] if a["decision"] == "PENDING" else None},
            "history": [{"version": k["version"], "passport_sha256": k["passport_sha256"], "changed": [CP.LABELS.get(x, x) for x in k["changed"]],
                         "recorded_by": k["recorded_by"], "created_at": row(k)["created_at"]} for k in kept],
            "publications": [{"job_id": str(r["job_id"]), "platform": r["platform"], "state": r["state"], "practice": r["synthetic"],
                              "platform_ref": r["platform_ref"], "has_receipt": r["has_receipt"], "exact": r["exact"], "at": row(r)["updated_at"]} for r in places],
            "can_record": why is None and live is not None, "why_not": why or (None if live else "This piece is not finished yet.")}

    def record(self, p: Principal, content_id: str, passport_sha256: str) -> dict[str, Any]:
        """Record the piece as it is now. When it is not the approved piece any more, the signatures of the old one are void. A link that
        can be used since the approval is taken in with this new version."""
        it = self.acts(p, content_id)
        with self.db.scoped(it.tid, it.brand) as conn:
            a, have, live = self._now(conn, it)
            if live is None or a is None:
                raise ContentError(409, "NOT_FINISHED", "This piece is not finished yet.")
            if live.sha256 != passport_sha256:
                raise ContentError(409, "CONTENT_CHANGED", "The piece changed since you opened it. Look at it again.", {"passport_sha256": live.sha256})
            if live.offers:
                run = CP.run_of_id(conn, it.tid, it.runs[-1])
                assert run is not None
                live = CP.of_run(conn, it.tid, run, regulated=self._regulated())
            made, new = CP.record(conn, it.tid, live, p.actor_id)
            row_ = AD.load(conn, a["approval_id"], lock=True)
            voided = bool(have and row_ and have["passport_sha256"] != live.sha256 and AD.void(
                conn, row_, f"PASSPORT_CHANGED: version {made['version']} changed " + ", ".join(CP.LABELS[k] for k in CP.differences(have, live))))
            if not new and not voided:
                raise ContentError(409, "NOTHING_CHANGED", f"Version {made['version']} is exactly this piece.")
            from brain_nexus.core.related_content import propose

            propose(conn, it.tid, it.brand, it.cid, p.actor_id)
            self.audit(conn, p, it.tid, it.brand, "content.passport_recorded", it.cid,
                       {"version": made["version"], "passport_sha256": made["passport_sha256"], "approval_void": voided})
            return self._view(conn, p, it)


__all__ = ["Passports"]
