"""Everything a person needs to decide one approval request (Mission 45, T15/UI 33; sandbox, pre-T00). Read only.

One card per request: what exactly is decided (version, hash, scope), the evidence with a state for each point, every option
with its effect side by side, a recommendation, what nobody knows, the risk, the owner and the time limit. Everything is read
from the stored records and derived by the rules below; no model is asked. The recommendation follows from the worst point:
something wrong, unknown or expired never leads to "approve". Looking at a card changes and sends nothing; the decision itself
is ``POST /approvals/{id}/decision`` with the hash and the version this card shows, and is refused when either has changed.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.core import approval_decision as AD
from brain_nexus.core import approval_subjects, piece_control, work_control
from brain_nexus.core.authz import Principal, is_client
from brain_nexus.core.clients import ClientError, is_platform_admin, operator_tenant, target_tenant
from brain_nexus.core.contracts import format_utc
from brain_nexus.core.work_people import NEEDED, names, open_for, people
from brain_nexus.core.work_people import able as can_decide

STATES = ("bad", "unknown", "warn", "ok")  # the first that is true of a point decides

_ON_PIECE = "Approve it on the page of the piece, where its checks stand."


def _point(key: str, label: str, state: str, detail: str, link: str | None = None) -> dict[str, Any]:
    return {"key": key, "label": label, "state": state, "detail": detail[:600], "link": link}


def worst(points: list[dict[str, Any]]) -> str:
    return next((s for s in STATES if any(p["state"] == s for p in points)), "unknown")


def recommend(*, open_: bool, wait: list[str], points: list[dict[str, Any]], piece: bool) -> dict[str, Any]:
    """The one rule for every request. ``wait``: why nobody should decide at this moment."""
    if not open_:
        return {"option": None, "headline": "This request is decided", "because": []}
    if wait:
        return {"option": "wait", "headline": "Do not decide now", "because": wait}
    state = worst(points)
    why = [f"{p['label']}: {p['detail']}" for p in points if p["state"] == state][:6]
    if state == "bad":
        return {"option": "request_revision" if piece else "reject",
                "headline": "Ask for a new version" if piece else "Do not approve this", "because": why}
    if state == "unknown":
        return {"option": "wait", "headline": "Find out first, then decide", "because": why}
    if state == "warn":
        return {"option": "look", "headline": "Look at these points yourself before you approve", "because": why}
    return {"option": "approve", "headline": "Nothing speaks against an approval",
            "because": ["Every point below was checked and is in order."]}


class DecisionCards:
    def __init__(self, db: Any, settings: Any):
        from brain_nexus.core.content_items import ContentCenter

        self.db, self.settings, self.center = db, settings, ContentCenter(db, settings)

    def card(self, p: Principal, approval_id: str, tenant_id: str | None = None) -> dict[str, Any]:
        if is_client(p):
            raise ClientError(403, "FORBIDDEN", "only people of the team see a request for a decision")
        tid = operator_tenant() if is_platform_admin(p) and tenant_id is None else target_tenant(p, tenant_id)
        try:
            aid = uuid.UUID(str(approval_id))
        except ValueError:
            raise ClientError(404, "NOT_FOUND", "this request was not found") from None
        now = datetime.now(timezone.utc)
        with self.db.scoped(tid, p.scope.brand_id) as conn:
            row = AD.load(conn, aid)
            if row is None or row["tenant_id"] != tid or p.scope.brand_id not in (None, row["brand_id"]) or (
                    p.scope.property_id is not None and row["property_id"] not in (None, p.scope.property_id)):
                raise ClientError(404, "NOT_FOUND", "this request was not found")
            item = {"approval_id": str(aid), "subject_ref": row["subject_ref"] or "", "title": row["subject_ref"] or ""}
            approval_subjects.groups(conn, tid, [item])
            words = approval_subjects.whole_text(conn, tid, str(aid))
            st = AD.state(conn, row, regulated_slugs=self.settings.regulated_properties)
            called = names(conn, tid)
            who = conn.execute(text(
                "SELECT (SELECT coalesce(display_name, name) FROM tenants WHERE tenant_id=:t), (SELECT name FROM brands WHERE"
                " tenant_id=:t AND brand_id=:b), (SELECT slug FROM properties WHERE property_id=:p)"),
                {"t": tid, "b": row["brand_id"], "p": row["property_id"]}).one()
            wait = self._wait(conn, tid, row, called)
            given = open_for(conn, tid, "approval", [str(aid)]).get(str(aid))
            why_revoked = conn.execute(text("SELECT revoked_reason FROM approvals WHERE approval_id=:a"), {"a": aid}).scalar()
            unfinished = AD.unfinished_stage(conn, tid, str(aid))
            banned = AD.forbidden_keys(conn, row, AD._run_for(conn, tid, str(aid)))
            me = AD.human_key(conn, tid, p.actor_id, getattr(p, "user_id", None))
            own = f"actor:{p.actor_id}" in banned or me in banned
            signed = me in {s["human_key"] for s in st.signers}
            planned = conn.execute(text(
                "SELECT result->'state'->'entry'->>'planned_date' FROM brain_executions WHERE tenant_id=:t AND"
                " objective->>'kind'='production_run_b9c' AND result->'state'->>'approval_id'=:a ORDER BY created_at DESC LIMIT 1"),
                {"t": tid, "a": str(aid)}).scalar()
            other = str(aid) in AD.of_others(conn, p, tid, [aid])
            able = [x for x in can_decide(conn, tid, row["brand_id"], people(conn, tid, row["brand_id"], NEEDED["approval"]), NEEDED["approval"], lambda: [aid])
                    if f"actor:{x['actor_id']}" not in banned
                    and x["actor_id"] not in {s["approver_actor_id"] for s in st.signers}
                    # when only the financial review is missing, nobody else can complete it
                    and (AD.FINANCIAL_ROLE in x["roles"] or not (st.requirement.financial_required and AD.needs_financial(st)
                                                                 and len(st.signers) >= st.requirement.min_signers))]
        cid = (item.get("about") or {}).get("content_id")
        channel = None if not str(row["subject_ref"] or "").startswith("native:") else f"/content/{cid}?tab=platforms" if cid else "/content/posts"
        if channel:  # a version for one channel has an approval of its own; the piece it comes from is another request
            cid = None
        piece = self.center.get(p, cid, tenant_id=tid if is_platform_admin(p) else None) if cid else None
        current = piece is None or piece["approval_id"] == str(aid)
        doing = {"label": piece["status_label"], "detail": piece["reason_text"]} if piece else None
        with self.db.scoped(tid, p.scope.brand_id) as conn:
            added = conn.execute(text(
                "SELECT actor, reason, detail FROM piece_control_events WHERE tenant_id=:t AND content_id=:c AND event='evidence_added'"
                " ORDER BY event_id DESC LIMIT 20"), {"t": tid, "c": cid}).mappings().all() if piece and current else []
            earlier = self._earlier(conn, tid, p, row, [v["approval_id"] for v in piece["versions"] if v["approval_id"]] if piece
                                    else [], called)
        if piece is not None and not current:
            n = next((v["version"] for v in piece["versions"] if v["approval_id"] == str(aid)), None)
            piece = self.center.get(p, cid, tenant_id=tid if is_platform_admin(p) else None, version=n) if n else None
        points = self._piece_points(piece, unfinished) if piece else self._other_points(words, channel)
        if added:
            points.append(self._added(added, called, f"/content/{cid}"))
        points += self._rules(row, st, now)
        expired = row["expires_at"] is not None and row["expires_at"] <= now
        open_ = row["decision"] == "PENDING" and not expired and current
        if unfinished:
            stopped = piece is not None and piece["status"] in ("held", "failed", "cancelled")
            wait = [*wait, f"The piece is {'not finished and the work on it stopped' if stopped else 'still being made'} ({unfinished.replace('_', ' ')})."]
        state = ("superseded" if not current else "expired" if expired and row["decision"] == "PENDING" else
                 {"PENDING": "open", "GO": "approved", "REJECTED": "rejected", "REVOKED": "withdrawn"}[row["decision"]])
        refusal = self._refusal(p, tid, row, state, own, wait, signed, other)
        return {
            "approval_id": str(aid), "tenant_id": tid, "title": item["display_title"], "group": item["group"],
            "content_id": cid, "text": None if cid or channel else words, "state": state, "state_reason": self._said(state, row, why_revoked, st),
            "requested_at": format_utc(row["created_at"]), "requested_by": self._name(called, row["author_id"]),
            "decided_by": self._name(called, row["approver_id"]) if row["approver_id"] else None, "note": row["decision_note"],
            "for_publication": row["approver_kind"] == AD.PUBLICATION_KIND,
            "bound_to": {"version": int(row["content_version"] or 1), "asset_hash": row["asset_sha256"], "client": who[0],
                         "brand": who[1] or row["brand_id"], "property": who[2] or row["property_id"],
                         "piece_version": piece["selected_version"] if piece else None,
                         "files": sum(1 for a in piece["assets"] if a["version"] == piece["selected_version"]) if piece else None,
                         "changed_since": format_utc(row["invalidated_at"]) if row["invalidated_at"] else None},
            "evidence": points, "worst": worst(points),
            "recommendation": recommend(open_=open_, wait=wait, points=points, piece=piece is not None),
            "options": self._options(piece, st, refusal, p, _ON_PIECE if channel else None) if row["decision"] == "PENDING" else [],
            "effect": self._effect(piece, planned), "uncertainty": self._uncertainty(piece, points),
            "risk": self._risk(row, st, points),
            "owner": {"assignment": given, "people": [{"actor_id": x["actor_id"], "name": x["name"]} for x in able]},
            "deadline": {"assigned": given["due_at"] if given else None, "planned_for": planned,
                         "expires_at": format_utc(row["expires_at"]) if row["expires_at"] else None},
            "signatures": {"needed": st.requirement.min_signers, "have": len(st.signers), "missing": [
                m.replace("a financial_reviewer sign-off", "the signature of a financial reviewer") for m in st.missing]},
            "earlier": earlier, "now": doing,
            "nothing_happened": "Looking at this page decides nothing and sends nothing."}

    # ---- parts ----------------------------------------------------------------------------------------------------------
    @staticmethod
    def _name(called: dict[str, str], actor: str | None) -> str:
        if not actor:
            return NOT_REPORTED
        return called.get(actor) or ("the automation" if actor.startswith(("agent:", "automation-runner:", "system:")) else actor)

    @classmethod
    def _earlier(cls, conn: Connection, tid: str, p: Principal, row: dict[str, Any], versions: list[str],
                 called: dict[str, str]) -> list[dict[str, Any]]:
        """What people decided before: about this piece first, then the last ones of the same brand. ``counts``: whether that
        decision is still the one in force."""
        own = sorted({str(row["approval_id"]), *versions})
        got = [dict(r) for r in conn.execute(text(
            "SELECT s.approval_id::text AS approval_id, a.subject_ref, s.decision, s.approver_actor_id, s.created_at, s.note,"
            " s.approval_id::text = ANY(:own) AS same_piece, a.decision = CASE s.decision WHEN 'approve' THEN 'GO' ELSE 'REJECTED' END"
            " AND s.content_version = a.content_version AND s.asset_sha256 = a.asset_sha256 AS counts FROM approval_signoffs s"
            " JOIN approvals a ON a.tenant_id=s.tenant_id AND a.approval_id=s.approval_id WHERE s.tenant_id=:t"
            " AND a.brand_id IS NOT DISTINCT FROM :b AND (CAST(:p AS text) IS NULL OR a.property_id IS NULL OR a.property_id=:p)"
            " ORDER BY 7 DESC, s.created_at DESC LIMIT 8"),
            {"t": tid, "b": row["brand_id"], "p": p.scope.property_id, "own": own}).mappings()]
        items = [{"approval_id": r["approval_id"], "subject_ref": r["subject_ref"] or ""} for r in got]
        approval_subjects.groups(conn, tid, items)
        return [{"approval_id": r["approval_id"], "title": i["display_title"], "same_piece": r["same_piece"],
                 "approved": r["decision"] == "approve", "counts": bool(r["counts"]), "by": cls._name(called, r["approver_actor_id"]),
                 "at": format_utc(r["created_at"]), "note": r["note"]} for r, i in zip(got, items, strict=True)]

    @staticmethod
    def _wait(conn: Connection, tid: str, row: dict[str, Any], called: dict[str, str]) -> list[str]:
        out = []
        if (no := work_control.stop(conn, tid, row["brand_id"])) is not None:
            out.append(no["message"])
        if (h := piece_control.held_by(conn, tid, approval_id=row["approval_id"])) is not None:
            out.append(f"{called.get(h, h)} has taken over this piece; it is decided after it was handed back.")
        return out

    @staticmethod
    def _said(state: str, row: dict[str, Any], why: str | None, st: AD.State) -> str:
        if state == "superseded":
            return "A newer version of this piece exists. Decide about that one."
        if state == "expired":
            return "The time for this decision is over. The content needs a new review."
        if state == "withdrawn":
            said = str(why or "")
            return "This request was withdrawn" + (f": {said.partition(': ')[2] or said}" if said else ".")
        if state == "open" and st.for_publication and AD.needs_financial(st):
            return "It is signed for publication by a content approver and waits for a financial reviewer: this content is regulated."
        if state == "open" and row["invalidated_at"]:
            return "An earlier decision about this content is no longer valid. It has to be decided again."
        return {"open": "This waits for an independent person.", "approved": "Approved: exactly this version and nothing else.",
                "rejected": "Rejected. Nothing of it goes out."}[state]

    @staticmethod
    def _piece_points(it: dict[str, Any], unfinished: str | None) -> list[dict[str, Any]]:
        q, ms, link = it["quality"], it["media_status"], f"/content/{it['content_id']}"
        out = []
        stops = [f["text"] for f in q["findings"] if f["level"] == "stops"] + [h["reason"] for h in q["holds"]]
        notes = [f["text"] for f in q["findings"] if f["level"] == "note"]
        if stops:
            out.append(_point("quality", "Quality check", "bad", "; ".join(stops[:3]), link))
        elif q["evaluation_status"] != "PASS":
            out.append(_point("quality", "Quality check", "unknown", "The quality check has not finished.", link))
        elif notes:
            out.append(_point("quality", "Quality check", "warn", "; ".join(notes[:3]), link))
        else:
            out.append(_point("quality", "Quality check", "ok", "No finding.", link))
        if q["package_complete"] is None:
            out.append(_point("complete", "Everything is there", "unknown", "Nothing records whether all parts exist.", link))
        else:
            gone = [*q["package_missing"], *q["package_failing"]]
            out.append(_point("complete", "Everything is there", "ok" if q["package_complete"] else "bad", "All parts of this format"
                              " exist." if q["package_complete"] else "Missing or wrong: " + ", ".join(
                                  x.replace("_", " ") for x in gone[:6]), link))
        refs = it["knowledge_references"]
        out.append(_point("sources", "Sources", "unknown", "It is not recorded which approved knowledge was used.", link) if refs is None
                   else _point("sources", "Sources", "ok" if refs else "warn", f"{refs} approved source(s) were used. Whether every"
                               " sentence follows from them is for the reviewer to read." if refs else
                               "No approved source was used.", link))
        if unfinished is None and ms is None:
            out.append(_point("files", "Files", "unknown", "No finished file is recorded.", link))
        elif ms is not None:
            words = {"TEST_FIXTURE": ("warn", "Test material. It can be rehearsed, never published."),
                     "UNKNOWN": ("unknown", "The records do not say how the files were made."),
                     "REAL_AI_GENERATED": ("ok", "Made by a real provider; the receipts are stored."),
                     "OWN_RENDER": ("ok", "Made by this system from approved data."), "UPLOADED": ("ok", "Uploaded by a person.")}
            out.append(_point("files", "Files", *words[ms["origin"]], link))
            if ms["development_test"]:
                out.append(_point("test", "Purpose", "warn", "A development test. It can never be published.", link))
        if it["selected_status"] == "failed":
            out.append(_point("made", "Production", "bad", it["selected_reason_text"], link))
        return out

    @classmethod
    def _added(cls, rows: list[Any], called: dict[str, str], link: str) -> dict[str, Any]:
        """What a person laid beside the piece. The system has not checked it: the reviewer reads it."""
        said = [f"{x['detail'].get('source')}{': ' + x['reason'] if x['reason'] else ''} (from {cls._name(called, x['actor'])})" for x in rows]
        more = f" and {len(said) - 3} more" if len(said) > 3 else ""
        return _point("added", "Evidence a person added", "warn", f"Not checked by the system, read it: {'; '.join(said[:3])}{more}.", link)

    @staticmethod
    def _other_points(words: str | None, channel: str | None) -> list[dict[str, Any]]:
        if channel:
            return [_point("words", "What is decided", "unknown", "A version for one channel. Its text and its checks are on the page of the"
                           " piece; look at them there.", channel)]
        return [_point("words", "What is decided", "warn" if words else "unknown", "Read the whole text on this page. No check of what it says is recorded here." if words else
                       "Only its name and fingerprint are recorded here. Open how it was made to see what it is.")]

    @staticmethod
    def _rules(row: dict[str, Any], st: AD.State, now: datetime) -> list[dict[str, Any]]:
        out = []
        if "signal" in str(row["subject_ref"] or "").lower():
            out.append(_point("signal", "Rule", "bad", "Buy and sell signals are never approved."))
        if row["expires_at"] is not None:
            left = row["expires_at"] - now
            h = int(left.total_seconds() // 3600)
            out.append(_point("time", "Time limit", "bad" if h < 0 else "warn" if h < 24 else "ok",
                              "The time for this decision is over." if h < 0 else f"{h} hours are left."))
        if st.requirement.regulated_content:
            out.append(_point("regulated", "Regulated topic", "warn", "Financial content: a person with the financial review role"
                              " signs as well." if st.requirement.financial_required else "Financial content: read the figures,"
                              " the notice and every promise yourself. For a publication a person with the financial review role"
                              " signs as well."))
        return out

    @staticmethod
    def _refusal(p: Principal, tid: str, row: dict[str, Any], state: str, own: bool, wait: list[str], signed: bool, other: bool
                 ) -> str | None:
        if state != "open":
            return "This request is not open."
        if p.scope.tenant_id != tid or is_platform_admin(p) and tid != operator_tenant():
            return "Only the client's own team decides."
        if not p.roles & AD.DECIDER_ROLES:
            return "Your role does not decide. An approver of the team does."
        if own:
            return "You asked for this, made it, edited it or held it. Another person decides."
        if other:
            return "You work for one property, and this is not only about that property: somebody who works for the whole brand decides about it."
        if signed:
            return "You have signed this version already. Another person has to sign as well."
        return wait[0] if wait else None

    @staticmethod
    def _options(it: dict[str, Any] | None, st: AD.State, refusal: str | None, p: Principal, elsewhere: str | None = None) -> list[dict[str, Any]]:
        more = st.requirement.min_signers - len(st.signers)
        needs = f" {more} independent people have to sign; yours is one of them." if more > 1 else ""
        out = []

        def add(key: str, label: str, effect: str, undo: str, why: str | None) -> None:
            out.append({"key": key, "label": label, "effect": effect, "undo": undo, "allowed": why is None, "reason": why})

        add("approve", "Approve in the rehearsal", "This exact version counts as approved for planning. It is not an approval for"
            " publication: nothing can go out with it." + needs, "A change of the content or a takeover makes it invalid.", refusal or elsewhere or (
                "It was signed for publication and waits for a financial reviewer." if st.for_publication else None))
        if it is not None:
            ms = it["media_status"]
            article = "Publishing on a website is switched off, so an article is approved in the rehearsal only." if it["format"] == "article" else None
            barred = refusal or article or ("Sign in with an account of your own for this." if not AD.is_personal(p) else None) or (
                (ms["reason"] if ms["code"] else None) if ms else "No finished file is recorded.")
            fin = " It counts when a financial reviewer has signed too." if AD.needs_financial(st) and AD.FINANCIAL_ROLE not in p.roles else ""
            add("approve_for_publication", "Approve for publication", "A person may then plan a post with exactly these words and"
                " files. Nothing is posted by the approval: live publishing is off and needs its own release." + needs + fin,
                "A change makes it invalid; a post that is out cannot be taken back by it.", barred)
            add("request_revision", "Ask for a new version", "This version is refused with your words, and the team makes a new"
                " one. A new version costs again what this one cost.", "Not reversible; the refused version stays readable.", refusal)
        add("reject", "Reject", "This version never goes out and the plan for it ends." if it else "What was asked for does not"
            " happen.", "Not reversible; it can be asked for again.", refusal)
        add("wait", "Leave it open", "Nothing happens. The piece waits and its planned day can pass." if it else
            "Nothing happens until somebody decides.", "You can decide later.", None)
        return out

    @staticmethod
    def _effect(it: dict[str, Any] | None, planned: str | None) -> str:
        if it is None:
            return "The approval lets the next step of this work start. It publishes and buys nothing."
        if it["format"] == "article":
            return "With an approval this article counts as finished, with exactly these words. It is not posted: publishing on a website is switched off."
        where = (it["destination"] or {}).get("label") or it["platform"] or "the channel"
        day = f" It is planned for {planned}." if planned else ""
        return f"With an approval this {it['format_label'] or 'piece'} can be planned for {where}.{day} Nothing is posted by it."

    @staticmethod
    def _uncertainty(it: dict[str, Any] | None, points: list[dict[str, Any]]) -> list[str]:
        out = [f"{p['label']}: {p['detail']}" for p in points if p["state"] == "unknown"]
        if it is not None:
            out.append("How many people it will reach or what it will bring: not reported. No verified figures of a platform exist"
                       " for this piece, so there is no forecast.")
            out.append("The score of the quality check is advice of a program, not proof.")
        return out

    @staticmethod
    def _risk(row: dict[str, Any], st: AD.State, points: list[dict[str, Any]]) -> dict[str, Any]:
        reg = st.requirement.regulated_content
        bad = any(x["state"] == "bad" for x in points)
        level = "high" if bad or reg and st.requirement.client_regulated else "medium" if reg or any(
            x["state"] in ("unknown", "warn") for x in points) else "low"
        why = (["Financial content is regulated."] if reg else []) + (["A check found something wrong."] if bad else []) + (
            ["Something about it is not known."] if any(x["state"] == "unknown" for x in points) else [])
        return {"level": level, "because": why or ["No check found anything." if level == "low" else
                                                   "There are points that a person has to look at."]}


__all__ = ["DecisionCards", "recommend", "worst"]
