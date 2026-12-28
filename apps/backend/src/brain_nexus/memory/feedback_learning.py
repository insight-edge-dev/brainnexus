"""From what people say about finished pieces to a learning proposal (Mission 45, addendum parts 16 to 18; PROPOSED).

Four steps, and a person stands between each of them and the next piece:

1. **Observation**: a stored change request, a rejection with a reason, a correction or a wish. Nothing is added to it.
2. **Candidate insight**: the usable sentences of these observations, the same wish counted together. Written rules only, no
   model, and it says how little it rests on: one person, one piece.
3. **Learning proposal**: a person turns it into the exact guidance of the next version (``propose``). It joins the guidance
   that is active for the same part, so an approval never loses what was approved before.
4. The Learning Center does the rest: evaluation, a second person approves, activation, and the way back.

Only then the next pieces of this one brand read it: as guidance of the brief and as wording of the fixed lines
(``brand_voice.said``). A sentence about approvals, checks, facts, money or publishing never becomes guidance, whoever wrote it.
"""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from typing import Any

from sqlalchemy import text

from brain_nexus.core.approval_subjects import content_ids
from brain_nexus.core.authz import Principal, is_client
from brain_nexus.core.clients import ClientError, require_whole_brand, row
from brain_nexus.core.taxonomy import audit_event
from brain_nexus.memory.active_learning import MAX_GUIDANCE

PARTS = {"title": "Title", "words": "Words", "picture": "Picture or video", "voice": "Voice", "captions": "Captions", "cta": "Call to action",
         "other": "The whole piece"}
_PART = (("title", r"\b(title|headline)s?\b"), ("captions", r"\b(captions?|subtitles?)\b"), ("cta", r"\b(call to action|cta|ending|closing)\b"),
         ("picture", r"\b(pictures?|images?|videos?|scenes?|photos?|colou?rs?|thumbnail|cover)\b"),
         ("voice", r"\b(voice|narrat\w+|speaker|pronunciation|music|sound)\b"),
         ("words", r"\b(words?|text|sentences?|tone|formal|friendly|calm|simple|short|long|term|say|write|call|wording|language)\b"))
_ASKS = r"\b(please|should|must|next time|use|avoid|make|keep|add|remove|drop|show|say|write|start|end|less|fewer|more|shorter|longer|never|always|prefer|instead|don't|do not)\b"
WORDING = 60  # up to this many characters a correction is a wording, above it a new text of one piece
FEW = 3  # below this many different pieces an insight says that it rests on little


def _key(part: str, sentence: str) -> str:
    return hashlib.sha256(f"{part}|{re.sub(r'[^a-z0-9\u0900-\u097f ]', '', sentence.lower()).strip()}".encode()).hexdigest()


def part_of(sentence: str) -> str:
    low = sentence.lower()
    return next((k for k, pat in _PART if re.search(pat, low)), "other")


def observations(conn: Any, tenant: str, brand: str, limit: int = 200) -> list[dict[str, Any]]:
    """What people said about pieces of this brand, newest first."""
    a = {"t": tenant, "b": brand, "n": limit}
    out = [{"id": str(r["revision_id"]), "kind": "change_request", "piece": r["content_id"], "version": r["source_version"], "said": r["feedback"],
            "by": r["requested_by"], "practice": bool(r["synthetic"]), "at": row(r)["created_at"]} for r in conn.execute(text(
                "SELECT revision_id, content_id, source_version, feedback, requested_by, synthetic, created_at FROM content_revisions WHERE tenant_id = :t"
                " AND brand_id = :b AND feedback IS NOT NULL ORDER BY created_at DESC LIMIT :n"), a).mappings()]
    # a request for changes is stored as a rejection too: it was said once, so it counts once
    notes = conn.execute(text(
                "SELECT s.signoff_id, s.approval_id, s.decision, s.note, s.approver_actor_id, s.content_version, s.synthetic, s.created_at, a.subject_ref FROM"
                " approval_signoffs s JOIN approvals a ON a.tenant_id = s.tenant_id AND a.approval_id = s.approval_id WHERE s.tenant_id = :t AND"
                " a.brand_id = :b AND length(btrim(coalesce(s.note, ''))) > 2 AND NOT (s.decision = 'reject' AND EXISTS (SELECT 1 FROM content_revisions c WHERE"
                " c.tenant_id = s.tenant_id AND c.brand_id = a.brand_id AND c.approval_id = s.approval_id AND c.kind = 'revision_requested'))"
                " ORDER BY s.created_at DESC LIMIT :n"), a).mappings().all()
    piece = content_ids(conn, tenant, [str(r["approval_id"]) for r in notes])
    out += [{"id": str(r["signoff_id"]), "kind": "rejection" if r["decision"] == "reject" else "approval_note",
             "piece": piece.get(str(r["approval_id"])) or str(r["subject_ref"] or r["approval_id"]), "version": r["content_version"], "said": r["note"],
             "by": r["approver_actor_id"], "practice": bool(r["synthetic"]), "at": row(r)["created_at"]} for r in notes]
    if conn.execute(text("SELECT to_regclass('content_feedback')")).scalar() is not None:  # the judgements people give on the page of a piece
        for r in conn.execute(text("SELECT feedback_id, content_id, content_version, wish, correct_wrong, correct_right, example, example_why, practice, given_by,"
                                   " created_at FROM content_feedback WHERE tenant_id = :t AND brand_id = :b ORDER BY created_at DESC LIMIT :n"), a).mappings():
            out += [{"id": f"{r['feedback_id']}:{kind}", "kind": kind, "piece": r["content_id"], "version": r["content_version"], "said": said,
                     "by": r["given_by"], "practice": bool(r["practice"]), "at": row(r)["created_at"]} for kind, said in judged(dict(r))]
    # what the team said about the work of an agent in one run, when it was like the bad example (TR08-04)
    for r in conn.execute(text("SELECT v.evaluation_id, v.note, v.practice, v.given_by, v.given_at, coalesce((SELECT c.content_id FROM content_revisions c WHERE"
                               " c.new_run_id = v.execution_id LIMIT 1), 'pr-' || v.execution_id) AS piece FROM role_evaluations v WHERE v.tenant_id = :t AND v.brand_id = :b"
                               " AND v.execution_id IS NOT NULL AND v.outcome = 'like_bad' ORDER BY v.seq DESC LIMIT :n"), a).mappings():
        out.append({"id": str(r["evaluation_id"]), "kind": "wish", "piece": r["piece"], "version": None, "said": r["note"], "by": r["given_by"],
                    "practice": bool(r["practice"]), "at": row(r)["given_at"]})
    return sorted(out, key=lambda x: str(x["at"]), reverse=True)[:limit]


def judged(r: dict[str, Any]) -> list[tuple[str, str]]:
    """(kind, words) of one judgement. A short correction is a rule of wording for the next pieces; a long one and an example
    are about this one piece: people see them, nothing is learned from them by itself."""
    out = [("wish", r["wish"])] if r.get("wish") else []
    if right := (r.get("correct_right") or "").strip():
        wrong = (r.get("correct_wrong") or "").strip()
        short = wrong and max(len(wrong), len(right)) <= WORDING and not re.search(r"['\".!?\n]", wrong + right)
        out.append(("correction", f"Say '{right}' instead of '{wrong}'." if short else f"It should say: {right}"))
    if r.get("example"):
        out.append(("example", f"A {r['example']} example: {r['example_why']}"))
    return out


def insights(rows: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    """The candidate insights, those most people and pieces stand behind first, and the sentences that cannot be learned."""
    from brain_nexus.agents.central_brain.brand_voice import screen

    found: dict[str, dict[str, Any]] = {}
    left: list[dict[str, str]] = []
    for r in rows:
        if r["kind"] == "example" or r["kind"] == "correction" and not r["said"].startswith("Say '"):
            continue
        kept, no = screen(r["kind"], r["said"])
        left += [{**x, "id": r["id"]} for x in no]
        for s in kept:
            if r["kind"] == "approval_note" and not re.search(_ASKS, s["text"].lower()):
                continue  # praise or a plain note asks for nothing
            part = part_of(s["text"])
            k = _key(part, s["text"])
            i = found.setdefault(k, {"key": k, "part": part, "part_label": PARTS[part], "text": s["text"][:300], "evidence": [], "pieces": set(), "people": set()})
            i["evidence"].append({x: r[x] for x in ("id", "kind", "piece", "version", "at", "practice")})
            i["pieces"].add(r["piece"])
            i["people"].add(r["by"])
    out = []
    for i in found.values():
        n, people = len(i["pieces"]), len(i["people"])
        out.append({**i, "evidence": i["evidence"][:20], "pieces": n, "people": people, "practice": all(e["practice"] for e in i["evidence"]),
                    "certainty": "several" if n >= FEW and people >= 2 else "little",
                    "certainty_text": f"{people} {'person' if people == 1 else 'people'} said this about {n} piece{'' if n == 1 else 's'}."
                                      + ("" if n >= FEW and people >= 2 else " That is little; decide whether it holds for the next pieces.")})
    return sorted(out, key=lambda x: (-x["pieces"], -x["people"], x["part"], x["text"])), left[:50]


def guidance_of(conn: Any, tenant: str, brand: str, target: str) -> tuple[list[str], str | None]:
    r = conn.execute(text("SELECT proposal_id, payload FROM learning_proposals WHERE tenant_id = :t AND brand_id = :b AND scope_level = 'brand' AND kind ="
                          " 'strategy' AND target_key = :k AND status = 'ACTIVE'"), {"t": tenant, "b": brand, "k": target}).mappings().first()
    return (list((r["payload"] or {}).get("brief_guidance") or []), str(r["proposal_id"])) if r else ([], None)


class FeedbackLearning:
    def __init__(self, center: Any):
        self.center, self.db, self.settings = center, center.db, center.settings

    def _scope(self, p: Principal, tenant_id: str | None, brand_id: str) -> tuple[str, str]:
        if is_client(p):
            raise ClientError(403, "FORBIDDEN", "the Learning Center is internal")
        return self.center._scope(p, "brand", tenant_id, brand_id)

    def view(self, p: Principal, *, brand_id: str, tenant_id: str | None = None) -> dict[str, Any]:
        tenant, brand = self._scope(p, tenant_id, brand_id)
        with self.db.scoped(tenant, brand) as conn:
            seen = observations(conn, tenant, brand)
            aside = {r["insight_key"]: r for r in conn.execute(text(
                "SELECT DISTINCT ON (insight_key) insight_key, decision, reason, decided_by, decided_at FROM learning_insight_decisions WHERE tenant_id = :t"
                " AND brand_id = :b ORDER BY insight_key, decided_at DESC"), {"t": tenant, "b": brand}).mappings()}
            used = {str(k): (str(i), s) for i, s, src in conn.execute(text(
                "SELECT proposal_id, status, payload -> 'source' FROM learning_proposals WHERE tenant_id = :t AND brand_id = :b AND payload -> 'source' ->>"
                " 'kind' = 'feedback' ORDER BY proposed_at"), {"t": tenant, "b": brand}).all() for k in (src or {}).get("insights") or []}
        found, left = insights(seen)
        for i in found:
            a, prop = aside.get(i["key"]), used.get(i["key"])
            i["proposal_id"], i["proposal_status"] = prop or (None, None)
            i["state"] = "proposed" if prop else "set_aside" if a and a["decision"] == "set_aside" else "open"
            i["set_aside"] = {"reason": a["reason"], "by": a["decided_by"], "at": row(a)["decided_at"]} if a and a["decision"] == "set_aside" else None
        return {"tenant_id": tenant, "brand_id": brand, "observations": [{k: v for k, v in o.items() if k != "by"} for o in seen[:100]],
                "observations_total": len(seen), "insights": found, "not_usable": left}

    def _one(self, conn: Any, tenant: str, brand: str, key: str) -> dict[str, Any]:
        i = next((x for x in insights(observations(conn, tenant, brand))[0] if x["key"] == key), None)
        if i is None:
            raise ClientError(404, "NOT_FOUND", "nobody said this about a piece of the brand")
        return i

    def propose(self, p: Principal, body: dict[str, Any]) -> dict[str, Any]:
        """The guidance a person wants tried, from one insight. ``text``: their own wording of it."""
        from brain_nexus.agents.central_brain.brand_voice import screen

        tenant, brand = self._scope(p, body.get("tenant_id"), body["brand_id"])
        with self.db.scoped(tenant, brand) as conn:
            i = self._one(conn, tenant, brand, body["insight_key"])
            target = f"feedback:{i['part']}"
            have, base = guidance_of(conn, tenant, brand, target)
        wording = " ".join(str(body.get("text") or i["text"]).split())
        kept, no = screen("proposal", wording)
        if no or not kept:
            raise ClientError(422, "NOT_LEARNABLE", (no[0]["why"] if no else "the sentence is too short") + "; write only how the next pieces should be made")
        if wording.lower() in {h.lower() for h in have}:
            raise ClientError(409, "ALREADY_ACTIVE", "the next pieces are already made with this guidance")
        if len(have) >= MAX_GUIDANCE:
            raise ClientError(409, "TOO_MUCH_GUIDANCE", f"{MAX_GUIDANCE} sentences of guidance are active for this part; roll one version back first")
        source = {"kind": "feedback", "insights": [i["key"]], "evidence": i["evidence"], "pieces": i["pieces"], "people": i["people"],
                  "evidence_synthetic_only": i["practice"], "adds": wording, "builds_on": base}
        why = (body.get("rationale") or "").strip() or f"People asked for this: {wording}"
        out, _ = self.center._create(p, {"scope_level": "brand", "tenant_id": tenant, "brand_id": brand, "kind": "strategy", "target_key": target,
                                         "payload": {"topic_mix": {"other": 1.0}, "brief_guidance": [*have, wording]},
                                         "rationale": f"{why[:1500]} ({i['certainty_text']})"}, source)
        return out

    def set_aside(self, p: Principal, body: dict[str, Any]) -> dict[str, Any]:
        tenant, brand = self._scope(p, body.get("tenant_id"), body["brand_id"])
        require_whole_brand(p)
        if not body["reason"].strip():
            raise ClientError(422, "VALIDATION_FAILED", "a reason is required")
        with self.center._tx(tenant, brand) as conn:
            i = self._one(conn, tenant, brand, body["insight_key"])
            conn.execute(text("INSERT INTO learning_insight_decisions (decision_id, tenant_id, brand_id, insight_key, decision, reason, decided_by) VALUES"
                              " (:i, :t, :b, :k, :d, :r, :a)"), {"i": uuid.uuid4(), "t": tenant, "b": brand, "k": i["key"], "d": body["decision"],
                                                                 "r": body["reason"].strip(), "a": p.actor_id})
            audit_event(conn, self.settings, tenant=tenant, brand=brand, actor=p.actor_id, event_type="learning.insight_decided", ref=i["key"][:32],
                        detail={"insight_key": i["key"], "decision": body["decision"]})
        return self.view(p, brand_id=brand, tenant_id=tenant)


def describe(source: dict[str, Any] | None) -> str | None:
    """One sentence for the pages about a version that came from feedback."""
    if not source or source.get("kind") != "feedback":
        return None
    n, m = source.get("pieces") or 0, source.get("people") or 0
    return f"From what {m} {'person' if m == 1 else 'people'} said about {n} piece{'' if n == 1 else 's'}: {json.dumps(source.get('adds'), ensure_ascii=False)}"


__all__ = ["FeedbackLearning", "PARTS", "describe", "guidance_of", "insights", "observations", "part_of"]
