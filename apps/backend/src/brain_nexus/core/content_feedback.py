"""What people say about a finished piece (Mission 45, owner's addendum part 16; PROPOSED beyond RC4).

One entry holds what one person says at one time: scores by dimension, whether they would use it, a written correction (what stands
there, what it should say), a wish, or that the piece is a good or a bad example. It is tied to exactly this version of the piece and
keeps how that version was made: each step with its agent, instruction version, provider and model, and the knowledge it used.

An entry changes nothing: not the piece, not its approval, not the brand's memory. It is evidence. ``signals`` hands it, together
with the approvals, rejections and change requests people already gave elsewhere, to whoever makes proposals for the brand; such a
proposal has its own approval. Everything stays inside its brand. Different from the blind ratings of ``quality_calibration``: those
set the limits of the gate, these say what to do better.
"""

from __future__ import annotations

import json
import uuid
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.core import content_passport as CP
from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import row
from brain_nexus.core.content_items import FORMAT_LABELS, ContentError
from brain_nexus.core.piece_store import TEAM, Piece, PieceStore, approvals_of

DIMENSIONS = {"overall": "Overall", "relevance": "Fits the topic and the audience's question", "facts": "Facts are right", "creative": "Idea and creativity",
              "brand": "Fits the brand", "picture": "Picture", "voice": "Voice", "audience": "Right for the audience"}
PARTS = {"title": "Title", "words": "Words", "picture": "Picture or video", "voice": "Voice", "captions": "Captions", "cta": "Call to action", "other": "Something else"}
ENOUGH = 5  # below this many people an average is shown, but nothing is concluded from it
_COLS = ("feedback_id, content_id, content_version, piece_sha256, run_id, content_type, scores, verdict, correct_part, correct_wrong, correct_right, wish, example,"
         " example_why, made_by, sources, practice, given_by, given_key, created_at")


def how_made(result: dict[str, Any]) -> list[dict[str, Any]]:
    """The steps of a production run that wrote or made something, from their own records. A missing fact stays missing."""
    from brain_nexus.agents.central_brain.production_b9c_ai import ATTRIBUTION

    out = []
    for s in result.get("stages") or []:
        p = s.get("provenance") if isinstance(s, dict) else None
        if not isinstance(p, dict) or not (p.get("template") or p.get("kind") in ("real", "mock")):
            continue
        v = p.get("prompt_version") or {}
        out.append({"step": s.get("key"), "name": s.get("name"), "agent": ATTRIBUTION["role_id"], "workflow": ATTRIBUTION["workflow_id"],
                    "instruction": p.get("template"), "instruction_sha256": p.get("template_sha256"),
                    "prompt_version": v.get("version_id") if isinstance(v, dict) else str(v), "prompt_sha256": p.get("prompt_sha256"),
                    "provider": p.get("provider_id"), "model": p.get("model_id"), "kind": p.get("kind")})
    return out


def _entry(r: Any) -> dict[str, Any]:
    d = {k: v for k, v in dict(r).items() if k != "given_key"}
    return {**row(d), "feedback_id": str(r["feedback_id"]), "run_id": str(r["run_id"]) if r["run_id"] else None,
            "scores": r["scores"], "made_by": r["made_by"], "sources": r["sources"]}


def _newest(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The last scores of each person for each version: who scores again corrects the own word and does not count twice."""
    out: dict[tuple[str, int, str], dict[str, Any]] = {}
    for r in sorted((x for x in rows if x["scores"]), key=lambda x: x["created_at"]):
        out[(r["content_id"], r["content_version"], r["given_key"])] = r
    return list(out.values())


def averages(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    last = _newest(rows)
    out = []
    for k, label in DIMENSIONS.items():
        got = [int(r["scores"][k]) for r in last if k in r["scores"]]
        out.append({"key": k, "label": label, "mean": round(sum(got) / len(got), 1) if got else None, "ratings": len(got), "enough": len(got) >= ENOUGH})
    return out


def _load(conn: Connection, tenant: str, brand: str, content_id: str | None = None, limit: int = 500) -> list[dict[str, Any]]:
    return [dict(r) for r in conn.execute(text(
        f"SELECT {_COLS} FROM content_feedback WHERE tenant_id = :t AND brand_id = :b AND (CAST(:c AS text) IS NULL OR content_id = :c)"
        " ORDER BY created_at DESC LIMIT :n"), {"t": tenant, "b": brand, "c": content_id, "n": limit}).mappings()]


def signals(conn: Connection, tenant: str, brand: str, *, limit: int = 200) -> list[dict[str, Any]]:
    """Everything people said about the pieces of the brand, newest first, for proposals. ``kind``: feedback, approval, change_request.
    Practice pieces are marked: they say nothing about real ones. The connection has the claim of the brand."""
    a = {"t": tenant, "b": brand, "n": limit}
    out = [{"kind": "feedback", "id": x["feedback_id"], **{k: x[k] for k in (
        "content_id", "content_version", "content_type", "scores", "verdict", "correct_part", "correct_wrong", "correct_right", "wish", "example",
        "example_why", "made_by", "sources", "practice", "created_at")}} for x in map(_entry, _load(conn, tenant, brand, limit=limit))]
    for r in conn.execute(text(
            "SELECT s.signoff_id, s.approval_id, s.decision, s.note, s.content_version, s.synthetic, s.created_at, a.subject_ref FROM approval_signoffs s JOIN"
            " approvals a ON a.tenant_id = s.tenant_id AND a.approval_id = s.approval_id WHERE s.tenant_id = :t AND a.brand_id = :b ORDER BY s.created_at"
            " DESC LIMIT :n"), a).mappings():
        out.append({"kind": "approval", "id": str(r["signoff_id"]), "approval_id": str(r["approval_id"]), "content_version": r["content_version"],
                    "verdict": r["decision"], "wish": r["note"], "practice": r["synthetic"], "created_at": row(r)["created_at"]})
    for r in conn.execute(text(
            "SELECT revision_id, content_id, source_version, feedback, synthetic, created_at FROM content_revisions WHERE tenant_id = :t AND brand_id = :b AND"
            " feedback IS NOT NULL ORDER BY created_at DESC LIMIT :n"), a).mappings():
        out.append({"kind": "change_request", "id": str(r["revision_id"]), "content_id": r["content_id"], "content_version": r["source_version"],
                    "wish": r["feedback"], "practice": r["synthetic"], "created_at": row(r)["created_at"]})
    return sorted(out, key=lambda x: str(x["created_at"]), reverse=True)[:limit]


class ContentFeedback(PieceStore):
    def _run(self, conn: Connection, it: Piece, version: int | None = None) -> tuple[int, dict[str, Any]]:
        n = version or it.version
        if not 1 <= n <= len(it.runs):
            raise ContentError(404, "NOT_FOUND", "this version was not found")
        run = CP.run_of_id(conn, it.tid, it.runs[n - 1]) if it.runs[n - 1] else None
        if run is None or not ((run["result"] or {}).get("state") or {}).get("approval_id"):
            raise ContentError(409, "NOT_FINISHED_YET", "This version is not finished, so there is nothing to judge yet.")
        return n, run

    def view(self, p: Principal, content_id: str, tenant_id: str | None = None) -> dict[str, Any]:
        it = self.reads(p, content_id, tenant_id)
        with self.db.scoped(it.tid, it.brand) as conn:
            return self._view(conn, p, it)

    def _view(self, conn: Connection, p: Principal, it: Piece) -> dict[str, Any]:
        why = self.may(p, TEAM) or it.not_theirs
        rows = _load(conn, it.tid, it.brand, it.cid, 200)
        made, sha = [], None
        try:
            n, run = self._run(conn, it)
            made, sha = how_made(run["result"] or {}), CP.judged(run)["key"]
        except ContentError as e:
            n, why = it.version, why or e.message
        words = [{"decision": r["decision"], "note": r["note"], "at": row(r)["created_at"]} for r in conn.execute(text(
            "SELECT decision, note, created_at FROM approval_signoffs WHERE tenant_id = :t AND approval_id = ANY(CAST(:a AS uuid[])) ORDER BY created_at"
            " DESC LIMIT 50"), {"t": it.tid, "a": approvals_of(conn, it.tid, it.brand, it.cid)}).mappings()]
        wishes = [{"decision": "change", "note": r["feedback"], "at": row(r)["created_at"]} for r in conn.execute(text(
            "SELECT feedback, created_at FROM content_revisions WHERE tenant_id = :t AND content_id = :c AND feedback IS NOT NULL ORDER BY created_at DESC"
            " LIMIT 50"), {"t": it.tid, "c": it.cid}).mappings()]
        return {"content_id": it.cid, "version": n, "piece_sha256": sha,
                "dimensions": [{"key": k, "label": v} for k, v in DIMENSIONS.items()], "parts": [{"key": k, "label": v} for k, v in PARTS.items()],
                "averages": averages([r for r in rows if r["content_version"] == n]), "entries": [_entry(r) for r in rows],
                "decisions": sorted([*words, *wishes], key=lambda x: str(x["at"]), reverse=True), "made_by": made,
                "can_give": why is None, "why_not": why}

    def give(self, p: Principal, content_id: str, *, version: int, piece_sha256: str, scores: dict[str, int], verdict: str | None, correct_part: str | None,
             correct_wrong: str | None, correct_right: str | None, wish: str | None, example: str | None, example_why: str | None) -> dict[str, Any]:
        it = self.acts(p, content_id, TEAM)
        if unknown := [k for k in scores if k not in DIMENSIONS]:
            raise ContentError(422, "VALIDATION_FAILED", f"{unknown[0]} is not one of the points")
        if any(not 1 <= v <= 5 for v in scores.values()):
            raise ContentError(422, "VALIDATION_FAILED", "A score is between 1 and 5.")
        if not (scores or verdict or correct_part or correct_wrong or correct_right or wish or example):
            raise ContentError(422, "NOTHING_SAID", "Give a score, a correction, a wish or an example.")
        if bool(correct_part) != bool(correct_right):
            raise ContentError(422, "CORRECTION_INCOMPLETE", "A correction names the part and says what is right.")
        if bool(example) != bool(example_why):
            raise ContentError(422, "EXAMPLE_WITHOUT_REASON", "Say why this is a good or a bad example.")
        with self.db.scoped(it.tid, it.brand) as conn:
            n, run = self._run(conn, it, version)
            seen = CP.judged(run)
            if seen["key"] != piece_sha256:
                raise ContentError(409, "CONTENT_CHANGED", "The piece changed since you opened it. Look at it again.")
            made, live = how_made(run["result"] or {}), CP.of_run(conn, it.tid, run, regulated=frozenset())
            used = next(c["detail"].get("memory_ids") or [] for c in live.components if c["key"] == "sources")
            i = uuid.uuid4()
            conn.execute(text(
                "INSERT INTO content_feedback (feedback_id, tenant_id, brand_id, content_id, content_version, piece_sha256, run_id, content_type, scores,"
                " verdict, correct_part, correct_wrong, correct_right, wish, example, example_why, made_by, sources, practice, given_by, given_key) VALUES"
                " (:i, :t, :b, :c, :v, :h, :r, :ty, CAST(:s AS jsonb), :ve, :cp, :cw, :cr, :w, :e, :ew, CAST(:m AS jsonb), CAST(:so AS jsonb), :pr, :by, :k)"),
                {"i": i, "t": it.tid, "b": it.brand, "c": it.cid, "v": n, "h": piece_sha256, "r": run["execution_id"], "ty": live.format, "s": json.dumps(scores),
                 "ve": verdict, "cp": correct_part, "cw": correct_wrong or None, "cr": correct_right or None, "w": wish or None, "e": example,
                 "ew": example_why or None, "m": json.dumps(made), "so": json.dumps(used), "pr": not seen["real"], "by": p.actor_id,
                 "k": self.key(conn, it.tid, p) or p.actor_id})
            self.audit(conn, p, it.tid, it.brand, "content.feedback_given", str(i), {
                "content_id": it.cid, "version": n, "scores": scores, "verdict": verdict, "correction": correct_part, "example": example})
            return self._view(conn, p, it)

    # ---- the whole brand ---------------------------------------------------------------------------------------------------------
    def brand_view(self, p: Principal, brand_id: str | None, tenant_id: str | None = None) -> dict[str, Any]:
        """What the feedback of the brand says together: by point, and by the instruction version that made the pieces."""
        tid, brand = self.brand(p, brand_id, tenant_id)
        with self.db.scoped(tid, brand) as conn:
            rows = _load(conn, tid, brand)
        real = [r for r in rows if not r["practice"]]
        by: dict[tuple[str, str], list[dict[str, Any]]] = {}
        for r in _newest(real):
            for m in r["made_by"]:
                if m.get("instruction"):
                    by.setdefault((str(m.get("name") or m["step"]), str(m.get("prompt_version") or m["instruction"])), []).append(r)
        made = []
        for (name, version), got in by.items():
            o = [int(r["scores"]["overall"]) for r in got if "overall" in r["scores"]]
            made.append({"step": name, "instruction": version, "ratings": len(o), "overall": round(sum(o) / len(o), 1) if o else None, "enough": len(o) >= ENOUGH})
        return {"brand_id": brand, "entries": len(real), "practice": len(rows) - len(real), "averages": averages(real),
                "by_instruction": sorted(made, key=lambda x: (x["step"], x["instruction"])),
                "corrections": [{"content_id": r["content_id"], "part": PARTS[r["correct_part"]], "wrong": r["correct_wrong"], "right": r["correct_right"],
                                 "at": row(r)["created_at"]} for r in real if r["correct_right"]][:50],
                "wishes": [{"content_id": r["content_id"], "wish": r["wish"], "at": row(r)["created_at"]} for r in real if r["wish"]][:50],
                "examples": [{"content_id": r["content_id"], "content_type": FORMAT_LABELS.get(r["content_type"], r["content_type"]), "label": r["example"],
                              "why": r["example_why"], "at": row(r)["created_at"]} for r in real if r["example"]][:50]}


__all__ = ["DIMENSIONS", "ENOUGH", "PARTS", "ContentFeedback", "averages", "how_made", "signals"]
