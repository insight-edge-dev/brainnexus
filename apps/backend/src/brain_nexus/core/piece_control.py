"""One piece of content in the hands of one named person (Mission 45, T15; QA501-Q01-02; sandbox, pre-T00). Migration 0068.

take        the piece gets a fence number and a holder. The automation finishes the step it is in and waits; a decision that
            was made or open before is void (the same words and files need a new independent decision); nobody else edits,
            approves, retries or regenerates it. A second takeover is refused with the name of the holder.
edit        the holder writes a new version of the title, the text that goes out with the piece and the call to action. The
            earlier version stays as it was. The finished files are the same bytes: words spoken or drawn in them do not
            change. The words are checked again by the rules (policy of the platform and of the brand, language, length); a
            hard finding refuses the edit. The new version waits for a decision of its own, bound to exactly these words and files.
reassign    to another person of the team, or by the client's administrator to anybody of the team.
evidence    the holder adds what the words rest on: a source, with its address and a note. It stands in the history and on the card
            of the decision, for the reviewer to read; nothing is taken over from it.
hand back   the holder (or the client's administrator) says what was seen and whether it goes on or is stopped. The automation
            goes on only from there, and not while an order to a provider for this piece has no known
            outcome (the same work could be paid twice); an edited piece goes to an independent reviewer. Whoever held or edited a piece never
            decides about it (``approval_decision.forbidden_keys``).

Every write names the fence the person saw; a change of hands makes the fence higher, so an old page can do nothing.
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import shutil
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.core import takeover as TK
from brain_nexus.core.authz import Principal, is_client
from brain_nexus.core.clients import ClientError, ClientStore, is_client_person, is_platform_admin, row
from brain_nexus.core.contracts import format_utc
from brain_nexus.core.work_control import PAUSED, TAKEN_OVER, stop
from brain_nexus.core.work_people import names, people, person

EDITED, STOPPED = "PIECE_EDITED", "PIECE_STOPPED"
KIND = "manual_edit"
UNCLEAR, EVIDENCE_MAX = "OUTCOME_UNCLEAR", 20
TITLE_MAX, CTA_MAX = 100, 200
GONE_OUT = ("DELIVERING", "PUBLISHED", "RECONCILE_REQUIRED")
_DROP = ("delegation", "pass", "approval_id", "payload_sha256", "w16", "schedule", "presenter_pipeline", "spend_baseline",
         "image_request")
_NUMBER = re.compile(r"\d+(?:[.,]\d+)*")
_COLS = ("tenant_id, brand_id, content_id, fence, active, holder, taken_by, reason, taken_at, production_run_id,"
         " automation_run_id, approval_id, disposition, released_by, released_at, release_note")


# ---- what the rest of the system asks ----------------------------------------------------------------------------------
def held_by(conn: Connection, tenant: str, *, approval_id: Any = None, automation_run_id: Any = None) -> str | None:
    """The person who holds the piece this decision or automation run belongs to."""
    if approval_id is not None:
        return conn.execute(text(
            "SELECT holder FROM piece_takeovers p WHERE p.tenant_id=:t AND p.active AND (p.approval_id = :a OR EXISTS ("
            " SELECT 1 FROM brain_executions e WHERE e.execution_id = p.production_run_id AND"
            " e.result->'state'->>'approval_id' = CAST(:a AS text)))"), {"t": tenant, "a": uuid.UUID(str(approval_id))}).scalar()
    return conn.execute(text("SELECT holder FROM piece_takeovers WHERE tenant_id=:t AND active AND automation_run_id=:r"),
                        {"t": tenant, "r": uuid.UUID(str(automation_run_id))}).scalar()


def require_free(conn: Connection, tenant: str, *, approval_id: Any = None, automation_run_id: Any = None) -> None:
    holder = held_by(conn, tenant, approval_id=approval_id, automation_run_id=automation_run_id)
    if holder is not None:
        raise ClientError(409, TAKEN_OVER, f"{names(conn, tenant).get(holder, holder)} has taken over this piece; nothing"
                          " is decided or started until it is handed back", {"holder": holder})


def newer_version(db: Any, tenant: str, brand: str, automation_run_id: Any) -> bool:
    """Did a person edit what this automation run made, or have a new version of it made? Then that version is the piece.
    Asked in the scope of the brand: without it the database shows none of its pieces."""
    with db.scoped(tenant, brand) as conn:
        return bool(conn.execute(text(
            "SELECT EXISTS (SELECT 1 FROM brain_executions e JOIN content_revisions v ON v.tenant_id=e.tenant_id AND"
            " v.source_run_id=e.execution_id WHERE e.tenant_id=:t AND e.idempotency_key='production-b9c:automation:' ||"
            " CAST(:r AS text) AND v.new_run_id IS NOT NULL)"), {"t": tenant, "r": str(automation_run_id)}).scalar())


def unclear_orders(conn: Connection, tenant: str, brand: str, runs: list[str]) -> dict[str, Any] | None:
    """Orders of these runs that went out and whose outcome nobody knows. Until a person has settled such an order with the
    provider's bill, the same work could be ordered and paid a second time. The transaction carries the brand."""
    r = conn.execute(text(
        "SELECT count(*) AS n, min(o.updated_at) AS since, array_agg(DISTINCT o.provider_id) AS providers, bool_or(o.state='UNCERTAIN') AS"
        " settle FROM provider_requests o WHERE o.tenant_id=:t AND o.state IN ('SENT', 'UNCERTAIN') AND (split_part(o.idempotency_key,"
        " ':', 1) = ANY(:r) OR o.idempotency_key IN (SELECT l.request_key FROM provider_request_links l WHERE l.tenant_id=:t AND"
        " l.brand_id=:b AND l.execution_id = ANY(:r)))"), {"t": tenant, "b": brand, "r": runs}).mappings().one() if runs else None
    if r is None or not r["n"]:
        return None
    many = r["n"] > 1
    return {"count": int(r["n"]), "since": row(r)["since"], "providers": sorted(r["providers"]),
            "text": f"{r['n']} order{'s' if many else ''} to an outside service for this piece {'have' if many else 'has'} no known outcome"
                    " yet. " + ("A person has to settle it with the bill of the service first" if r["settle"] else "The answer is still missing")
                    + "; otherwise the same work could be paid twice. The piece can be stopped."}


def _runs(versions: list[Any]) -> list[str]:
    return sorted({str(v.prun["execution_id"]) for v in versions if v.prun})


def makers(conn: Connection, tenant: str, approval_id: str) -> set[str]:
    """Everybody who held or edited the piece of this approval, or made the version that was edited."""
    a = {"t": tenant, "a": approval_id}
    found = {x for r in conn.execute(text(
        "SELECT e.actor, e.to_actor FROM piece_control_events e WHERE e.tenant_id=:t AND e.event IN ('taken', 'edited',"
        " 'reassigned') AND e.content_id IN (SELECT p.content_id FROM piece_takeovers p WHERE p.tenant_id=:t AND"
        " (p.approval_id::text = :a OR EXISTS (SELECT 1 FROM brain_executions x WHERE x.execution_id = p.production_run_id"
        " AND x.result->'state'->>'approval_id' = :a)))"), a) for x in r if x}
    for r in conn.execute(text("SELECT objective->'manual_edit'->'makers' FROM brain_executions WHERE tenant_id=:t AND"
                               " objective ? 'manual_edit' AND result->'state'->>'approval_id' = :a"), a).scalars():
        found |= {str(x) for x in (json.loads(r) if isinstance(r, str) else r) or []}
    return found


def after_decision(db: Any, settings: Any, tenant: str, approval_id: str) -> None:
    """An edited version ends with its decision: a person plans when it goes out. Never raises."""
    try:
        with db.scoped(tenant) as conn:
            r = conn.execute(text(
                "SELECT e.execution_id, a.decision FROM brain_executions e JOIN approvals a ON a.approval_id::text ="
                " e.result->'state'->>'approval_id' WHERE e.tenant_id=:t AND e.objective ? 'manual_edit' AND"
                " e.status='RUNNING' AND a.approval_id=:a AND a.decision IN ('GO', 'REJECTED')"),
                {"t": tenant, "a": uuid.UUID(str(approval_id))}).first()
            if r is not None:
                go = r[1] == "GO"
                _close(conn, _store(db, settings), str(r[0]), ok=go, run_status="COMPLETED" if go else "REJECTED",
                       reason="approved by an independent person; a person plans when it goes out" if go else
                       "APPROVAL_REJECTED: the independent approver did not approve")
    except Exception:  # noqa: BLE001 - the decision stands and is what every reader of this piece looks at
        return


def _store(db: Any, settings: Any) -> Any:
    from brain_nexus.agents.central_brain.store import BrainStore

    return BrainStore(db, settings)


def _json(v: Any) -> Any:
    return json.loads(v) if isinstance(v, str) else v


def _close(conn: Connection, store: Any, run_id: str, *, ok: bool, run_status: str, reason: str) -> bool:
    """End a production run at its approval stage. False when it has ended already."""
    r = store._locked(conn, run_id)
    if r["status"] not in ("PLANNED", "RUNNING"):
        return False
    res = _json(r["result"]) or {}
    now = format_utc(datetime.now(timezone.utc))
    for s in res.get("stages") or []:
        if s.get("index") == 16 or not ok and s.get("status") in ("PENDING", "WAITING"):
            s.update(status="PASS" if ok else "HELD", reason=reason[:600], finished_at=now, error=None if ok else s.get("error"))
    res.update(run_status=run_status, waiting_for=None)
    new = "PREPARED" if ok else "HELD"
    conn.execute(text("UPDATE brain_executions SET status=:s, result=CAST(:r AS jsonb), updated_at=now() WHERE execution_id=:e"),
                 {"s": new, "r": json.dumps(res, default=str), "e": r["execution_id"]})
    store._event(conn, r, "transition", {"reason": reason[:500]}, from_status=r["status"], to_status=new)
    return True


# ---- the check of a person's words ------------------------------------------------------------------------------------
def check(new: str, before: str, *, financial: bool, language: str | None, platform: str, limit: int,
          rules: list[dict[str, Any]]) -> tuple[list[str], list[str]]:
    """(why these words are refused, what the reviewer should look at). Deterministic; no model is asked."""
    from brain_nexus.agents.central_brain import wording
    from brain_nexus.agents.central_brain.compliance import brand_policy_findings
    from brain_nexus.core.redaction import secret_kinds
    from brain_nexus.media.creative.language import prohibited
    from brain_nexus.scenarios.claims_adapter import policy_findings

    found = [*policy_findings(new, financial=financial), *(f.as_dict() for f in brand_policy_findings(new, rules, platform))]
    stops = [f"The rules refuse this: {f['detail']}." for f in found if f["severity"] == "BLOCK"]
    notes = [f"{f['detail'][:1].upper()}{f['detail'][1:]}." for f in found if f["severity"] == "HOLD"]
    if not stops and (bad := prohibited(new)):
        stops.append(f"The rules refuse these words: {', '.join(bad)}.")
    if secret_kinds(new):
        stops.append("The text looks like it contains a password or a key.")
    if not wording.matches(new, language):
        stops.append(f"The text is not in {'Hindi' if language == 'hi' else 'English'}, the language of this piece.")
    if len(new) > limit:
        stops.append(f"The words are too long: {len(new)} characters, at most {limit} are possible.")
    figures = [n for n in dict.fromkeys(_NUMBER.findall(new)) if n not in set(_NUMBER.findall(before))]
    if figures:
        notes.append("New figures that were not in the earlier version and have no source: " + ", ".join(figures[:12]) + ".")
    return stops, notes


# ---- the service --------------------------------------------------------------------------------------------------------
class PieceControl:
    def __init__(self, db: Any, settings: Any):
        from brain_nexus.core.content_items import ContentCenter

        self.db, self.settings, self.center = db, settings, ContentCenter(db, settings)

    # ---- reading ------------------------------------------------------------------------------------------------------
    def _piece(self, p: Principal, cid: str, tenant_id: str | None = None) -> tuple[Any, list[Any], dict[str, Any]]:
        d, _, versions, summary = self.center._resolve(p, tenant_id, cid)
        return d, versions, summary

    @staticmethod
    def _row(conn: Connection, tid: str, cid: str, *, lock: bool = False) -> dict[str, Any] | None:
        r = conn.execute(text(f"SELECT {_COLS} FROM piece_takeovers WHERE tenant_id=:t AND content_id=:c"
                              + (" FOR UPDATE" if lock else "")), {"t": tid, "c": cid}).mappings().first()
        return row(r) if r else None

    @staticmethod
    def _untakeable(versions: list[Any], ctx: dict[str, Any]) -> tuple[str, str] | None:
        cur = versions[-1]
        a, r = cur.arun, cur.prun
        if any(x["state"] in GONE_OUT and not x["synthetic"] for x in ctx["pubs"]):
            return "ALREADY_PUBLISHED", "This piece is on its way to the platform or published; it can no longer be changed here."
        if a is not None and a["trigger"] == "test":
            return "TEST_RUN", "This is a test run. It ends by itself."
        if a is not None and a["status"] == "cancelled":
            return "PIECE_ENDED", "This piece was cancelled."
        if r is None and (a is None or a["status"] not in ("queued", "running")):
            return "PIECE_ENDED", "Nothing was made for this piece. Start it again instead."
        if r is not None and (r["status"] == "FAILED" or r["run_status"] == "FAILED"):
            return "PIECE_ENDED", "Making this piece failed. Start it again instead."
        if ctx["approval"] is not None and ctx["approval"]["decision"] in ("REJECTED", "REVOKED"):
            return "PIECE_ENDED", "This version was refused or withdrawn. Make a new version instead."
        return None

    @staticmethod
    def _not_finished(cur: Any, ctx: dict[str, Any]) -> str | None:
        by = {s["index"]: s["status"] for s in ctx["stages"]}
        words_only = bool(((cur.prun or {}).get("objective") or {}).get("text_only"))  # it has no files, so none of them can be missing
        if cur.prun is None or not ctx["state"].get("approval_id") or by.get(14) not in (("PASS", "NOT_APPLICABLE") if words_only else ("PASS",)) or any(
                by.get(i) in ("PENDING", "RUNNING", "WAITING", "FAILED", None) for i in range(1, 16)):
            return "The piece is not finished yet. Its words can be changed when all its files are made and checked."
        return None

    def _words(self, d: Any, cur: Any, ctx: dict[str, Any]) -> dict[str, Any]:
        """The words that go out with this version, as three fields."""
        from brain_nexus.agents.central_brain.production_script import outgoing

        edited, script = ctx["state"].get("manual_edit"), ctx["state"].get("script")
        if isinstance(edited, dict):
            return {"title": edited["title"], "text": edited["post_text"], "call_to_action": edited.get("cta") or ""}
        if isinstance(script, dict):
            video = (cur.prun["objective"] or {}).get("pipeline") in ("shorts", "longform")
            return {"title": script["title"], "text": outgoing(script, self._chapters(ctx), video=video),
                    "call_to_action": script.get("cta") or ""}
        s = self.center._script(d.tid, ctx["state"]) or {}
        return {"title": s.get("title") or "", "text": s.get("caption") or s.get("text") or "", "call_to_action": ""}

    @staticmethod
    def _chapters(ctx: dict[str, Any]) -> list[tuple[int, str]]:
        return [(int(a), str(t)) for a, t in (ctx["state"].get("design") or {}).get("chapters") or []]

    def view(self, p: Principal, cid: str, tenant_id: str | None = None) -> dict[str, Any]:
        if is_client(p):
            raise ClientError(403, "FORBIDDEN", "only people of the team see who works on a piece")
        d, versions, s = self._piece(p, cid, tenant_id)
        cur = versions[-1]
        _, ctx = self.center._facts(d, cid, cur, len(versions))
        with self.db.scoped(d.tid, s["brand_id"]) as conn:
            t, called = self._row(conn, d.tid, cid), names(conn, d.tid)
            events = [{**row(e), "actor_name": called.get(e["actor"], e["actor"]),
                       "to_name": called.get(e["to_actor"], e["to_actor"])} for e in conn.execute(text(
                           "SELECT event, actor, to_actor, reason, detail, fence, at FROM piece_control_events WHERE tenant_id=:t"
                           " AND content_id=:c ORDER BY event_id DESC LIMIT 50"), {"t": d.tid, "c": cid}).mappings()]
            team = people(conn, d.tid, s["brand_id"], TK.TAKEOVER_ROLES)
            unclear = unclear_orders(conn, d.tid, s["brand_id"], _runs(versions))
        if unclear is not None and is_client_person(p):
            unclear["providers"] = None  # which services the platform uses is not for the people of a client
        active = bool(t and t["active"])
        mine = active and t["holder"] == p.actor_id
        boss = "tenant_admin" in p.roles
        own = not is_platform_admin(p) and p.scope.tenant_id == d.tid and p.scope.brand_id in (None, s["brand_id"]) and p.human \
            and bool(p.roles & TK.TAKEOVER_ROLES)
        role = None if own else "Only the client's own editors, publishers and administrators do this."
        role = role or self.center.not_theirs(p, d, versions)
        gone = self._untakeable(versions, ctx)
        busy = f"{called.get(t['holder'], t['holder'])} has it." if active else None
        why = {"take": role or (busy if active else gone[1] if gone else None),
               "edit": role or ("Take over the piece first." if not active else None if mine else busy)
               or self._not_finished(cur, ctx),
               "evidence": role or ("Take over the piece first." if not active else None if mine else busy),
               "reassign": role or ("Nobody has taken over this piece." if not active else None if mine or boss else busy),
               "hand_back": role or ("Nobody has taken over this piece." if not active else None if mine or boss else busy)}
        return {"content_id": cid, "tenant_id": d.tid, "brand_id": s["brand_id"], "active": active, "mine": mine,
                "fence": int(t["fence"]) if t else 0, "holder": t["holder"] if active else None,
                "holder_name": called.get(t["holder"], t["holder"]) if active else None,
                "reason": t["reason"] if active else None, "since": t["taken_at"] if active else None,
                "edited": active and self._edited(events), "version": len(versions),
                "words": self._words(d, cur, ctx) if cur.prun else None,
                "limits": {"title": TITLE_MAX, "call_to_action": CTA_MAX, "text": self._limit(s["format"])},
                "people": [{"actor_id": x["actor_id"], "name": x["name"]} for x in team if not active or x["actor_id"] != t["holder"]],
                "events": events, "unclear": unclear,
                "actions": {k: {"allowed": v is None, "reason": v} for k, v in why.items()}}

    @staticmethod
    def _edited(newest_first: list[dict[str, Any]]) -> bool:
        for e in newest_first:
            if e["event"] == "edited":
                return True
            if e["event"] == "taken":
                return False
        return False

    @staticmethod
    def _limit(fmt: str | None) -> int:
        from brain_nexus.agents.central_brain.production_package import _limits

        lim = _limits()
        return int(lim["youtube_description_max" if fmt in ("shorts", "longform") else "article_text_max" if fmt == "article"
                       else "whatsapp_text_max"])

    # ---- writing ------------------------------------------------------------------------------------------------------
    def _mine(self, p: Principal, cid: str, expected: int | None) -> tuple[Any, list[Any], dict[str, Any], dict[str, Any]]:
        d, versions, s = self._piece(p, cid)
        TK._authorize(p, d.tid, s["brand_id"])
        if (why := self.center.not_theirs(p, d, versions)) is not None:
            raise ClientError(403, "SCOPE_DENIED", why)
        if expected is not None and expected != len(versions):
            raise ClientError(409, "VERSION_CHANGED", f"the piece is now at version {len(versions)}; look at it again first",
                              {"version": len(versions)})
        _, ctx = self.center._facts(d, cid, versions[-1], len(versions))
        return d, versions, s, ctx

    @contextmanager
    def _locked(self, d: Any, brand: str, cid: str) -> Iterator[Connection]:
        with self.db.scoped(d.tid, brand) as conn:
            conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('piece:' || :t || ':' || :c))"), {"t": d.tid, "c": cid})
            yield conn

    def _held(self, conn: Connection, p: Principal, tid: str, cid: str, fence: int, *, boss: bool) -> dict[str, Any]:
        t = self._row(conn, tid, cid, lock=True)
        if t is None or not t["active"]:
            raise ClientError(409, "NOT_TAKEN_OVER", "nobody has taken over this piece")
        if int(t["fence"]) != fence:
            raise ClientError(409, "FENCE_CONFLICT", "the piece changed hands since this page was read", {"fence": int(t["fence"])})
        if t["holder"] != p.actor_id and not (boss and "tenant_admin" in p.roles):
            raise ClientError(403, "NOT_THE_HOLDER", f"{names(conn, tid).get(t['holder'], t['holder'])} has this piece")
        return t

    def _event(self, conn: Connection, p: Principal, tid: str, brand: str, cid: str, fence: int, event: str, *,
               to: str | None = None, reason: str | None = None, detail: dict[str, Any] | None = None) -> None:
        conn.execute(text(
            "INSERT INTO piece_control_events (tenant_id, brand_id, content_id, fence, event, actor, to_actor, reason, detail)"
            " VALUES (:t, :b, :c, :f, :e, :a, :to, :r, CAST(:d AS jsonb))"),
            {"t": tid, "b": brand, "c": cid, "f": fence, "e": event, "a": p.actor_id, "to": to, "r": reason,
             "d": json.dumps(detail or {}, default=str)})
        ClientStore(self.db, self.settings)._audit(conn, tid, p.actor_id, f"content.piece.{event}", cid,
                                                   {"fence": fence, "to": to, "reason": reason, **(detail or {})}, brand=brand)

    @staticmethod
    def _void(conn: Connection, tid: str, approval_id: Any, why: str) -> bool:
        """The open or given approval is about to be decided again: same words, same files, one version higher."""
        return conn.execute(text(
            "UPDATE approvals SET content_version=content_version+1, decision='PENDING', approver_id=NULL, approver_role=NULL,"
            " approver_human=false, approver_kind=NULL, decision_note=NULL, invalidated_at=now(), invalidated_reason=:r"
            " WHERE tenant_id=:t AND approval_id=:a AND decision IN ('PENDING', 'GO')"),
            {"t": tid, "a": approval_id, "r": why[:500]}).rowcount > 0

    def take(self, p: Principal, cid: str, *, reason: str, expected_version: int) -> dict[str, Any]:
        from brain_nexus.core.work_control import _reason

        why = _reason(reason)
        d, versions, s, ctx = self._mine(p, cid, expected_version)
        cur, brand = versions[-1], s["brand_id"]
        with self._locked(d, brand, cid) as conn:
            t = self._row(conn, d.tid, cid, lock=True)
            if t is not None and t["active"]:
                raise ClientError(409, "ALREADY_TAKEN_OVER", f"{names(conn, d.tid).get(t['holder'], t['holder'])} has already"
                                  " taken over this piece", {"holder": t["holder"], "since": t["taken_at"]})
            if (no := self._untakeable(versions, ctx)) is not None:
                raise ClientError(409, *no)
            aid = ctx["approval"]["approval_id"] if ctx["approval"] else None
            if aid is not None:
                conn.execute(text("SELECT 1 FROM approvals WHERE approval_id=:a FOR UPDATE"), {"a": aid})
                out = conn.execute(text("SELECT state FROM publication_jobs WHERE tenant_id=:t AND approval_id=:a AND NOT"
                                        " synthetic AND state = ANY(:s) LIMIT 1"),
                                   {"t": d.tid, "a": aid, "s": list(GONE_OUT)}).scalar()
                if out is not None:  # it left between the look and the lock
                    raise ClientError(409, "ALREADY_PUBLISHED", "this piece is on its way to the platform or published")
            fence = int(t["fence"]) + 1 if t else 1
            conn.execute(text(
                f"INSERT INTO piece_takeovers ({_COLS}) VALUES (:t, :b, :c, :f, true, :a, :a, :r, clock_timestamp(), :p, :ar,"
                " :ap, NULL, NULL, NULL, NULL) ON CONFLICT (tenant_id, content_id) DO UPDATE SET fence=:f, active=true,"
                " holder=:a, taken_by=:a, reason=:r, taken_at=clock_timestamp(), production_run_id=:p, automation_run_id=:ar,"
                " approval_id=:ap, disposition=NULL, released_by=NULL, released_at=NULL, release_note=NULL,"
                " updated_at=clock_timestamp()"),
                {"t": d.tid, "b": brand, "c": cid, "f": fence, "a": p.actor_id, "r": why,
                 "p": cur.prun["execution_id"] if cur.prun else None, "ar": cur.arun["run_id"] if cur.arun else None, "ap": aid})
            voided = aid is not None and self._void(conn, d.tid, aid, f"{TAKEN_OVER}: a person took over the piece")
            self._event(conn, p, d.tid, brand, cid, fence, "taken", reason=why, detail={
                "version": len(versions), "approval_id": str(aid) if aid else None, "decision_void": voided,
                "status_before": s["status"]})
        return self.view(p, cid)

    def reassign(self, p: Principal, cid: str, *, fence: int, to: str, reason: str) -> dict[str, Any]:
        from brain_nexus.core.work_control import _reason

        why = _reason(reason)
        d, _, s, _ = self._mine(p, cid, None)
        with self._locked(d, s["brand_id"], cid) as conn:
            t = self._held(conn, p, d.tid, cid, fence, boss=True)
            if to == t["holder"]:
                raise ClientError(409, "ALREADY_ASSIGNED", "this person has it already")
            person(conn, d.tid, s["brand_id"], TK.TAKEOVER_ROLES, to)
            conn.execute(text("UPDATE piece_takeovers SET fence=fence+1, holder=:h, updated_at=clock_timestamp()"
                              " WHERE tenant_id=:t AND content_id=:c"), {"h": to, "t": d.tid, "c": cid})
            self._event(conn, p, d.tid, s["brand_id"], cid, fence + 1, "reassigned", to=to, reason=why,
                        detail={"from": t["holder"]})
            from brain_nexus.core.notifications import notify

            notify(conn, d.tid, "content.piece.reassigned", "info", f"{names(conn, d.tid).get(to, to)} has a piece to work on",
                   str(s["title"])[:200], "content", cid, s["brand_id"], dedup_key=f"piece:{cid}:{fence + 1}")
        return self.view(p, cid)

    def add_evidence(self, p: Principal, cid: str, *, fence: int, source: str, url: str | None, note: str | None) -> dict[str, Any]:
        from brain_nexus.core.redaction import secret_kinds

        source, url, note = " ".join((source or "").split()), (url or "").strip() or None, (note or "").strip() or None
        if not 3 <= len(source) <= 200 or len(note or "") > 500:
            raise ClientError(422, "VALIDATION_FAILED", "name the source in 3 to 200 characters; a note has at most 500")
        if url is not None and not re.fullmatch(r"https://[^\s/@]+(/\S*)?", url[:501]):
            raise ClientError(422, "VALIDATION_FAILED", "an address starts with https:// and has no spaces and no sign-in in it")
        if any(secret_kinds(x or "") for x in (source, url, note)):
            raise ClientError(422, "SECRET_REFUSED", "this looks like a password or a key")
        d, versions, s, _ = self._mine(p, cid, None)
        with self._locked(d, s["brand_id"], cid) as conn:
            self._held(conn, p, d.tid, cid, fence, boss=False)
            if conn.execute(text("SELECT count(*) FROM piece_control_events WHERE tenant_id=:t AND content_id=:c AND event='evidence_added'"),
                            {"t": d.tid, "c": cid}).scalar() >= EVIDENCE_MAX:
                raise ClientError(409, "TOO_MANY", f"a piece takes at most {EVIDENCE_MAX} pieces of evidence")
            self._event(conn, p, d.tid, s["brand_id"], cid, fence, "evidence_added", reason=note,
                        detail={"source": source, "url": url, "version": len(versions)})
        return self.view(p, cid)

    # ---- the edit -------------------------------------------------------------------------------------------------------
    def edit(self, p: Principal, cid: str, *, fence: int, expected_version: int, title: str, post_text: str, cta: str,
             note: str | None) -> dict[str, Any]:
        from brain_nexus.workflows import step_slots

        title, post_text = " ".join((title or "").split()), (post_text or "").strip()
        cta = " ".join((cta or "").split())
        if not 3 <= len(title) <= TITLE_MAX or not post_text or len(cta) > CTA_MAX:
            raise ClientError(422, "VALIDATION_FAILED", f"a title of 3 to {TITLE_MAX} characters and a text are required; the"
                                                        f" call to action has at most {CTA_MAX} characters")
        d, versions, s, ctx = self._mine(p, cid, expected_version)
        cur, brand = versions[-1], s["brand_id"]
        with self._locked(d, brand, cid) as conn:  # say who has it before anything else is looked at
            self._held(conn, p, d.tid, cid, fence, boss=False)
        if (no := self._not_finished(cur, ctx)) is not None:
            raise ClientError(409, "PIECE_NOT_FINISHED", no)
        now = self._words(d, cur, ctx)
        if (title, post_text, cta) == (now["title"], now["text"], now["call_to_action"]):
            raise ClientError(409, "CONTENT_UNCHANGED", "nothing was changed")
        src = str(cur.prun["execution_id"])
        with step_slots.exclusive(self.db.engine.url, src) as alone:
            if not alone:
                raise ClientError(409, "RUN_BUSY", "the step that runs now is still being finished; try again in a moment")
            full = _store(self.db, self.settings).get(d.tid, brand, src)
            new_id, new = self._new_version(p, d, cur, ctx, full, brand, title, post_text, cta, note, now, len(versions))
            made = self._link_files(src, new_id, str((full["objective"] or {}).get("pipeline") or ""))
            try:
                with self._locked(d, brand, cid) as conn:
                    self._held(conn, p, d.tid, cid, fence, boss=False)
                    self._store_version(conn, p, d, versions, s, ctx, cid, full, new_id, new, note)
                    conn.execute(text("UPDATE piece_takeovers SET production_run_id=:r, approval_id=:a, updated_at="
                                      "clock_timestamp() WHERE tenant_id=:t AND content_id=:c"),
                                 {"r": uuid.UUID(new_id), "a": uuid.UUID(new["state"]["approval_id"]), "t": d.tid, "c": cid})
                    self._event(conn, p, d.tid, brand, cid, fence, "edited", reason=(note or "").strip()[:500] or None, detail={
                        "version": len(versions) + 1, "production_run_id": new_id, "approval_id": new["state"]["approval_id"],
                        "changed": [k for k, a, b in (("title", title, now["title"]), ("text", post_text, now["text"]),
                                                      ("call_to_action", cta, now["call_to_action"])) if a != b]})
            except BaseException:
                if made is not None:
                    shutil.rmtree(made, ignore_errors=True)  # only links of this version
                raise
        self._drop_plan(d.tid, brand, ctx, p, "a person edited the piece")
        return self.view(p, cid)

    def _new_version(self, p: Principal, d: Any, cur: Any, ctx: dict[str, Any], full: dict[str, Any], brand: str, title: str,
                     post_text: str, cta: str, note: str | None, before: dict[str, Any], n: int) -> tuple[str, dict[str, Any]]:
        """The result of the new version: the stages of the earlier one, with a check of the new words and an open decision."""
        from brain_nexus.agents.central_brain.compliance import FINANCE_DISCLAIMER
        from brain_nexus.agents.central_brain.production_package import build_package
        from brain_nexus.agents.central_brain.production_script import description, notice_in, piece_sha, search_view, text_of
        from brain_nexus.core.policy import PolicyStore
        from brain_nexus.media.creative.language import for_brand, used
        from brain_nexus.scenarios.runner import is_financial

        res, obj = copy.deepcopy(_json(full["result"])), full["objective"] or {}
        st = {k: v for k, v in (res.get("state") or {}).items() if k not in _DROP}
        script = st.get("script") if isinstance(st.get("script"), dict) else None
        gen = _store(self.db, self.settings).get(d.tid, brand, str((st.get("run") or {}).get("execution_id") or ""))
        financial = bool(script.get("notice")) if script else is_financial({"intent": (_json((gen or {}).get("normalized")) or {}).get("intent")})
        fmt, language = obj.get("pipeline"), (script or {}).get("language") or obj.get("language")
        notice = notice_in(language, d.tid, brand) if financial else None
        words = {"title": title, "post_text": post_text, "cta": cta, "notice": notice}
        with for_brand(d.tid, brand):
            shown = used(str(language or "en").split("-")[0], [FINANCE_DISCLAIMER]) if notice else []
        st["notices_used"] = sorted({*(st.get("notices_used") or []), *(n.sha256 for n in shown)})
        if notice and FINANCE_DISCLAIMER in post_text and all(x in post_text for x in notice.split("\n")):
            words["notice"] = None  # the person kept it inside the text
        out = text_of(words)
        video = fmt in ("shorts", "longform")
        whole = description({**words, "language": language or "en"}, []) if video else out
        rules = ((PolicyStore(self.db, self.settings).current(d.tid, brand) or {}).get("rules") or [])
        stops, notes = check(f"{title}\n\n{whole}" if video else whole,
                             "\n".join(before.values()) + (text_of(script) if script else ""), financial=financial,
                             language=str(language).split("-")[0] if language else None, platform="youtube" if video else "whatsapp",
                             limit=self._limit(fmt) + (len(title) + 2 if video else 0), rules=_json(rules) or [])
        if stops:
            raise ClientError(422, "WORDS_REFUSED", " ".join(stops)[:600], {"problems": stops})
        sha = hashlib.sha256(out.encode("utf-8")).hexdigest()
        files = sorted({str(x) for x in (st.get("design") or {}).get("main_sha256") or []} or {
            str(f["sha256"]) for f in (st.get("package") or {}).get("files") or [] if f.get("sha256")})
        rid, whom = str(uuid.uuid4()), p.actor_id
        bound = piece_sha(sha, files)
        aid = str(uuid.uuid5(uuid.NAMESPACE_URL, f"bn-production:piece:{d.tid}:{rid}:{bound}"))
        mark = {**words, "sha256": sha, "by": whom, "version": n + 1, "earlier_run_id": str(full["execution_id"])}
        st.update(title=title, manual_edit=mark, approval_id=aid, payload_sha256=bound)
        if script:
            st["script"] = {**script, **words, "notice": words["notice"], "sha256": sha, "edited_by": whom}
        if isinstance(st.get("package"), dict):
            st["package"] = self._package(st["package"], title, whole, self._limit(fmt), financial) if fmt != "article" else {
                **st["package"], **build_package("article", title=title, text=out, metadata=search_view({"key_message": post_text, **(script or {}), **words}),
                                                 financial=financial, text_only=True)}
        stages, stamp = [], format_utc(datetime.now(timezone.utc))
        for x in res.get("stages") or []:
            x = {**x, "cost": {}, "provenance": {k: v for k, v in (x.get("provenance") or {}).items()
                                                  if k not in ("reservation", "requests", "advisory_tasks")}}
            i = x["index"]
            if i == 6:
                x["reason"] = f"written by a person in version {n + 1}; the earlier words stay in version {n}"
            if i == 15:
                x.update(status="PASS", started_at=stamp, finished_at=stamp, duration_ms=0, artifacts=[], outputs=[], error=None,
                         provenance={"kind": "deterministic", "origin": "deterministic"},
                         reason="the new words were checked by the rules; a person still decides",
                         evidence={"manual_edit": {"by": whom, "note": note, "version": n + 1}, "design": {"notes": notes}})
            if i == 16:
                x.update(status="WAITING", started_at=stamp, finished_at=None, duration_ms=None, error=None, artifacts=[],
                         outputs=[], provenance={"kind": "deterministic", "origin": "human_decision"},
                         reason="another person of the team looks at the edited piece and approves or rejects exactly these words"
                                " and files", evidence={"approval_id": aid, "decision": "PENDING", "asset_hash": bound})
            if i > 16:
                x.update(status="NOT_APPLICABLE", reason="an article is not published: the website is switched off" if fmt == "article"
                         else "a person plans when an edited piece goes out", started_at=None,
                         finished_at=None, duration_ms=None, error=None, artifacts=[], outputs=[], evidence={},
                         provenance={"kind": "deterministic", "origin": "deterministic"})
            stages.append(x)
        res.update(run_status="AWAITING_APPROVAL", stages=stages, state=st, ai={},
                   waiting_for={"stage": "approval", "approval_id": aid, "asset_hash": bound})
        res.pop("invariants", None)
        return rid, res

    @staticmethod
    def _package(pkg: dict[str, Any], title: str, whole: str, limit: int, financial: bool) -> dict[str, Any]:
        items = []
        for i in pkg.get("items") or []:
            k = i.get("key")
            if k in ("message_text", "caption", "metadata_description"):
                i = {**i, "present": True, "ok": len(whole) <= limit, "detail": f"{len(whole)}/{limit} characters, written by a person"}
            elif k == "metadata_title":
                i = {**i, "present": True, "ok": True, "detail": f"{len(title)}/{TITLE_MAX} characters, written by a person"}
            elif k == "disclaimer":
                i = {**i, "present": financial, "ok": financial or not i.get("required")}
            items.append(i)
        missing = [i["key"] for i in items if i.get("required") and not i.get("present")]
        failing = [i["key"] for i in items if i.get("present") and not i.get("ok")]
        return {**pkg, "title": title[:200], "items": items, "missing": missing, "failing": [
            *failing, *(f for f in pkg.get("failing") or [] if f not in {i.get("key") for i in items})],
            "complete": not missing and not failing and pkg.get("complete", True)}

    @staticmethod
    def _link_files(src: str, new: str, pipeline: str) -> Path | None:
        """The new version shows the same finished files: links to them, a copy where the disk cannot link."""
        from brain_nexus.agents.central_brain.production_b9c import runs_dir

        if not re.fullmatch(r"[A-Za-z0-9_-]{1,40}", pipeline):
            return None
        here, there = runs_dir() / src / pipeline / "artifacts" / "media", runs_dir() / new
        if not here.is_dir():
            return None  # stored in the media library only
        to = there / pipeline / "artifacts" / "media"
        to.mkdir(parents=True, exist_ok=True)
        for f in here.iterdir():
            if f.is_file() and not f.is_symlink():
                try:
                    os.link(f, to / f.name)
                except OSError:
                    shutil.copy2(f, to / f.name)
        return there

    def _store_version(self, conn: Connection, p: Principal, d: Any, versions: list[Any], s: dict[str, Any], ctx: dict[str, Any],
                       cid: str, full: dict[str, Any], new_id: str, new: dict[str, Any], note: str | None) -> None:
        store, cur, brand = _store(self.db, self.settings), versions[-1], s["brand_id"]
        st, old = new["state"], ctx["approval"]
        old_obj = full["objective"] or {}
        earlier = (old_obj.get("manual_edit") or {}).get("makers") or []
        who = sorted({str(x) for x in (*earlier, full["actor_id"], old and old["author_id"], cur.arun and cur.arun["created_by"],
                                       p.actor_id) if x})
        obj = {**{k: v for k, v in old_obj.items() if k != "manual_edit"},
               "manual_edit": {"content_id": cid, "source_run_id": str(full["execution_id"]), "makers": who}}
        corr, key = str(uuid.uuid4()), f"content-edit:{cid}:v{len(versions) + 1}"
        conn.execute(text(
            "INSERT INTO brain_executions (execution_id, tenant_id, brand_id, property_id, actor_id, correlation_id,"
            " idempotency_key, request_sha256, temporal_workflow_id, status, objective, result) VALUES (:e, :t, :b, :p, :a, :c,"
            " :k, :h, :w, 'RUNNING', CAST(:o AS jsonb), CAST(:r AS jsonb))"),
            {"e": uuid.UUID(new_id), "t": d.tid, "b": brand, "p": full["property_id"], "a": p.actor_id, "c": corr, "k": key,
             "h": hashlib.sha256(json.dumps([key, st["payload_sha256"]]).encode()).hexdigest(), "w": f"central-brain-{new_id}",
             "o": json.dumps(obj, default=str), "r": json.dumps(new, default=str)})
        r = store._locked(conn, new_id)
        store._event(conn, r, "transition", {"reason": "a person edited the words of a finished piece"}, to_status="RUNNING")
        conn.execute(text(
            "INSERT INTO approvals (approval_id, tenant_id, brand_id, property_id, subject_ref, asset_sha256, author_id,"
            " risk_class, level, decision, source, synthetic) SELECT :a, tenant_id, brand_id, property_id, :s, :h, :u,"
            " risk_class, level, 'PENDING', source, synthetic FROM approvals WHERE approval_id=:o"),
            {"a": uuid.UUID(st["approval_id"]), "s": f"brain:{new_id}:{st['title']}"[:500], "h": st["payload_sha256"],
             "u": p.actor_id, "o": old["approval_id"]})
        self._withdraw(conn, d.tid, old["approval_id"], p, f"{EDITED}: version {len(versions) + 1} replaces this one")
        _close(conn, store, str(full["execution_id"]), ok=False, run_status="REJECTED",
               reason=f"{EDITED}: a person edited this piece; version {len(versions) + 1} replaces it")
        if cur.arun is not None:
            self._end_automation(conn, d.tid, cur.arun["run_id"], "held", EDITED, p.actor_id)
        conn.execute(text(
            "INSERT INTO content_revisions (revision_id, tenant_id, brand_id, property_id, content_id, kind, source_run_id,"
            " source_version, new_run_id, approval_id, feedback, requested_by, requested_human, synthetic) VALUES"
            " (gen_random_uuid(), :t, :b, :pr, :c, :k, :s, :sv, :n, :a, :f, :u, true, true)"),
            {"t": d.tid, "b": brand, "pr": full["property_id"], "c": cid, "k": KIND, "s": full["execution_id"],
             "sv": len(versions), "n": uuid.UUID(new_id), "a": uuid.UUID(st["approval_id"]),
             "f": (note or "").strip() or None, "u": p.actor_id[:200]})

    @staticmethod
    def _withdraw(conn: Connection, tid: str, approval_id: Any, p: Principal, why: str) -> None:
        conn.execute(text("UPDATE approvals SET decision='REVOKED', revoked_by=:u, revoked_reason=:r, revoked_at=now() WHERE"
                          " tenant_id=:t AND approval_id=:a AND decision IN ('PENDING', 'GO')"),
                     {"u": p.actor_id, "r": why[:500], "t": tid, "a": approval_id})

    @staticmethod
    def _end_automation(conn: Connection, tid: str, run_id: Any, status: str, code: str, by: str) -> None:
        n = conn.execute(text(
            "UPDATE automation_runs SET status=:s, error_code=:e, finished_at=coalesce(finished_at, now()), detail = detail ||"
            " CAST(:d AS jsonb) WHERE tenant_id=:t AND run_id=:r AND status IN ('queued', 'awaiting_approval', 'held')"),
            {"s": status, "e": code, "d": json.dumps({"piece": {"ended_by": by, "code": code}}), "t": tid, "r": run_id}).rowcount
        if n:
            conn.execute(text("UPDATE automation_schedule_fires SET run_status=:s, updated_at=now() WHERE tenant_id=:t AND"
                              " run_id=:r"), {"s": status, "t": tid, "r": run_id})

    def _drop_plan(self, tid: str, brand: str, ctx: dict[str, Any], p: Principal, why: str, *, entry: bool = False) -> None:
        """The prepared time of the earlier version is given up; its approval is gone, so it could not go out anyway."""
        from brain_nexus.publishing.calendar import CalendarError, CalendarStore

        cal, corr = CalendarStore(self.db, self.settings), str(uuid.uuid4())
        for fn, ref in ((cal.cancel_intent, (ctx["intent"] or {}).get("intent_id")),
                        (cal.cancel_entry, (ctx["state"].get("entry") or {}).get("entry_id") if entry else None)):
            if ref:
                try:
                    fn(tid, brand, str(ref), actor=p.actor_id, reason=why, correlation_id=corr)
                except CalendarError:
                    pass  # given up already

    # ---- hand back ------------------------------------------------------------------------------------------------------
    def hand_back(self, p: Principal, cid: str, *, fence: int, go_on: bool, note: str) -> dict[str, Any]:
        """``note``: what the person saw. Without an answer to that nothing goes back to the automation."""
        from brain_nexus.core.work_control import _reason
        from brain_nexus.workflows import step_slots

        said = _reason(note)
        d, versions, s, ctx = self._mine(p, cid, None)
        cur, brand = versions[-1], s["brand_id"]
        run = str(cur.prun["execution_id"]) if cur.prun else None
        if go_on:
            again = self._release(p, d, versions, s, ctx, cid, fence, said)
            self._start_again(d.tid, brand, again)
            return self.view(p, cid)
        with step_slots.exclusive(self.db.engine.url, run or cid) as alone:
            if not alone:
                raise ClientError(409, "RUN_BUSY", "the step that runs now is still being finished; try again in a moment")
            with self._locked(d, brand, cid) as conn:
                self._held(conn, p, d.tid, cid, fence, boss=True)
                if ctx["approval"]:
                    self._withdraw(conn, d.tid, ctx["approval"]["approval_id"], p, f"{STOPPED}: {said}")
                if run:
                    _close(conn, _store(self.db, self.settings), run, ok=False, run_status="REJECTED",
                           reason=f"{STOPPED}: a person stopped this piece: {said}")
                if cur.arun is not None:
                    self._end_automation(conn, d.tid, cur.arun["run_id"], "cancelled", STOPPED, p.actor_id)
                self._let_go(conn, p, d.tid, brand, cid, fence, "stop", said, len(versions))
        self._drop_plan(d.tid, brand, ctx, p, "a person stopped the piece", entry=True)
        return self.view(p, cid)

    def _let_go(self, conn: Connection, p: Principal, tid: str, brand: str, cid: str, fence: int, disposition: str, said: str,
                version: int) -> None:
        conn.execute(text(
            "UPDATE piece_takeovers SET fence=fence+1, active=false, disposition=:d, released_by=:a, released_at="
            "clock_timestamp(), release_note=:n, updated_at=clock_timestamp() WHERE tenant_id=:t AND content_id=:c"),
            {"d": disposition, "a": p.actor_id, "n": said, "t": tid, "c": cid})
        self._event(conn, p, tid, brand, cid, fence + 1, "handed_back", reason=said,
                    detail={"disposition": disposition, "version": version})

    def _release(self, p: Principal, d: Any, versions: list[Any], s: dict[str, Any], ctx: dict[str, Any], cid: str, fence: int,
                 said: str) -> dict[str, Any]:
        cur, brand = versions[-1], s["brand_id"]
        a = {"t": d.tid, "c": cid, "p": cur.prun["execution_id"] if cur.prun else None,
             "r": cur.arun["run_id"] if cur.arun else None}
        with self._locked(d, brand, cid) as conn:
            self._held(conn, p, d.tid, cid, fence, boss=True)
            if (open_ := unclear_orders(conn, d.tid, brand, _runs(versions))) is not None:
                raise ClientError(409, UNCLEAR, open_["text"], {"count": open_["count"], "since": open_["since"]})
            edited = self._edited([dict(e) for e in conn.execute(text(
                "SELECT event FROM piece_control_events WHERE tenant_id=:t AND content_id=:c ORDER BY event_id DESC LIMIT 50"),
                a).mappings()])
            self._let_go(conn, p, d.tid, brand, cid, fence, "review" if edited else "continue", said, len(versions))
            stopped = stop(conn, d.tid, brand) is not None
            made = conn.execute(text(
                "UPDATE brain_executions SET result = CASE WHEN :s THEN jsonb_set(result, '{waiting_for,stage}', '\"paused\"')"
                " ELSE jsonb_set(result, '{waiting_for}', 'null'::jsonb) END, updated_at=now() WHERE tenant_id=:t AND"
                " execution_id=:p AND status='RUNNING' AND result->'waiting_for'->>'stage'='taken_over'"
                " RETURNING tenant_id, brand_id, execution_id, objective, result, status"), {**a, "s": stopped}).mappings().first()
            queued = conn.execute(text(
                "UPDATE automation_runs SET error_code = CASE WHEN :s THEN :e END WHERE tenant_id=:t AND run_id=:r AND"
                " status='queued' AND error_code=:h RETURNING run_id"), {**a, "s": stopped, "e": PAUSED, "h": TAKEN_OVER}).scalar()
        return {} if stopped else {"run": dict(made) if made else None, "automation": str(queued) if queued else None}

    @staticmethod
    def _start_again(tid: str, brand: str, again: dict[str, Any]) -> None:
        """Hand what waited back to a worker. Temporal away: the scheduler's next pass takes it."""
        from brain_nexus.agents.central_brain import production_b9c_handover as HO
        from brain_nexus.workflows.automation.runs import start_run_workflow

        if again.get("automation"):
            start_run_workflow(tid, again["automation"])
        elif (r := again.get("run")) and HO.waits_for_worker(r):
            HO.hand_over(r)


__all__ = ["EDITED", "KIND", "PieceControl", "STOPPED", "after_decision", "check", "held_by", "makers", "require_free", "unclear_orders"]
