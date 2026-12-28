"""Content requests: a client's people ask for a piece of content, its editors answer (Mission 43; migration 0048).

A request is SUBMITTED, then ACCEPTED (its run exists), DECLINED (with the reason) or CANCELLED by the person who asked;
an answered request never changes again (database guard). An editor accepts it in one of two ways: one ordinary
production run, or one run of an automation of the same brand. Both start with the editor's own credentials, so every
existing gate applies (client lifecycle, scope, budget, provider gateway, independent approval), and what happens next is
read from the content item itself (``pr-<production run>`` or ``ar-<automation run>``): no second lifecycle is kept here.

Starting takes a while and happens outside a transaction, so an acceptance first marks the request (``accept_via``).
While the mark is fresh nobody can accept it in the other way, decline or cancel it. A run that was started but never
recorded (a crash) is found by its idempotency key and taken up.

Scope: the client's own people, inside their membership's brand. Client viewers read only, as everywhere. A platform
administrator reads every client's requests (audited) and answers none.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from collections.abc import Callable
from datetime import date, datetime, timedelta, timezone
from typing import Any

from sqlalchemy import text

from brain_nexus.agents.central_brain import signal_piece
from brain_nexus.core import property_gate
from brain_nexus.core.authz import Principal, is_client
from brain_nexus.core.clients import BRAND_REQUIRED, is_platform_admin
from brain_nexus.core.content_items import FORMAT_LABELS, REGEN_ROLES, ContentCenter, ContentError
from brain_nexus.core.contracts import format_utc

STATES = ("SUBMITTED", "ACCEPTED", "DECLINED", "CANCELLED")
RUN_KEY = "content-request:"            # the production run's idempotency key: one run per request, ever
_STORED_RUN_KEY = "production-b9c:" + RUN_KEY
CLAIM_FOR = timedelta(minutes=10)
CLAIM = "interval '10 minutes'"         # after that, an acceptance that never finished no longer blocks the request
_SCOPE = "tenant_id = :t AND (CAST(:b AS text) IS NULL OR brand_id = :b)"


def _human(p: Principal) -> None:
    if not p.human:
        raise ContentError(403, "HUMAN_REQUIRED", "a content request is made and answered by a person")


# (principal, tenant_id, brand_id, automation_id, topic, language, format, idempotency key) -> automation run id. The run
# must carry that idempotency key in automation_runs (as it is, or as AutomationStore.queue_requested_run writes it:
# ``event:content_request:<brand>:<key>``), and the same key must return the same run.
StartAutomation = Callable[[Principal, str, str, str, str, "str | None", str, str], str]


def _content_id(kind: str, run_id: str) -> str:
    return f"{'pr' if kind == 'production' else 'ar'}-{run_id}"


class ContentRequests:
    def __init__(self, center: ContentCenter, start_automation: StartAutomation | None = None):
        self.center, self.db, self.start_automation = center, center.db, start_automation

    # ---- scope -------------------------------------------------------------------------------------------------
    @staticmethod
    def _member(p: Principal, what: str) -> None:
        if is_platform_admin(p):
            raise ContentError(403, "SCOPE_DENIED", f"a platform administrator reads content requests; only the "
                                                    f"client's own people {what} them")
        if is_client(p):
            raise ContentError(403, "FORBIDDEN", "client viewer accounts are read-only")
        _human(p)

    @staticmethod
    def _brand(p: Principal, brand_id: str | None) -> str | None:
        if p.scope.brand_id is not None and brand_id not in (None, p.scope.brand_id):
            raise ContentError(403, "SCOPE_DENIED", "brand is outside the authenticated scope")
        return brand_id or p.scope.brand_id

    def _row(self, conn: Any, p: Principal, request_id: str, *, tid: str | None = None, brand: str | None = None
             ) -> dict[str, Any]:
        """The request in the caller's own scope; ``tid`` and ``brand`` are a scope the caller was already granted."""
        try:
            rid = uuid.UUID(request_id)
        except ValueError:
            raise ContentError(404, "NOT_FOUND", "content request not found") from None
        r = conn.execute(text(f"SELECT * FROM client_content_requests WHERE {_SCOPE} AND request_id = :r"),
                         {"t": tid or p.scope.tenant_id, "b": brand if tid else p.scope.brand_id, "r": rid}
                         ).mappings().one_or_none()
        if r is None:
            raise ContentError(404, "NOT_FOUND", "content request not found")
        return dict(r)

    # ---- views -------------------------------------------------------------------------------------------------
    def _views(self, p: Principal, tid: str, client: str | None, brands: dict[str, str], rows: list[dict[str, Any]]
               ) -> list[dict[str, Any]]:
        rows = self._with_running(tid, rows)
        news = {r["request_id"]: self._signal(tid, r) for r in rows if signal_piece.of_key(r["idempotency_key"])}
        ids = [r["content_id"] for r in rows if r["content_id"]]
        items = self.center.summaries(p, tid, ids) if ids else {}
        own = not is_platform_admin(p) and not is_client(p) and p.human
        out = []
        for r in rows:
            it = items.get(r["content_id"] or "")
            starting = (r["state"] == "SUBMITTED" and r["accept_via"] is not None
                        and r["updated_at"] > datetime.now(timezone.utc) - CLAIM_FOR)
            open_ = own and r["state"] == "SUBMITTED" and not starting
            answers = open_ and bool(p.roles & REGEN_ROLES)
            came = r["request_id"] in news  # from an observation: accepted only while that one is approved and true
            holds = not came or bool((news[r["request_id"]] or {}).get("in_force"))
            out.append({
                "request_id": str(r["request_id"]), "tenant_id": tid,
                "client_name": client if is_platform_admin(p) else None, "brand_id": r["brand_id"],
                "brand_name": brands.get(r["brand_id"]), "topic": r["topic"], "details": r["details"],
                "format": r["format"], "format_label": FORMAT_LABELS[r["format"]],
                "wanted_by": r["wanted_by"].isoformat() if r["wanted_by"] else None,
                "language": r["language"], "state": r["state"], "starting": starting,
                "requested_by": r["requested_by"], "decided_by": r["decided_by"],
                "decided_at": format_utc(r["decided_at"]) if r["decided_at"] else None,
                "decision_note": r["decision_note"], "content_id": r["content_id"],
                "automation_run_id": str(r["automation_run_id"]) if r["automation_run_id"] else None,
                "content_status": it["status"] if it else None,
                "content_status_label": it["status_label"] if it else None,
                "content_status_reason": it["reason_text"] if it else None,
                "from_signal": news.get(r["request_id"]),
                "can_accept": answers and holds, "can_decline": answers,
                "can_cancel": open_ and r["requested_by"] == p.actor_id,
                "created_at": format_utc(r["created_at"]), "updated_at": format_utc(r["updated_at"])})
        return out

    def _with_running(self, tid: str, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Without a worker the acceptance is stored only when its piece is made: until then the piece already under way is named."""
        if not any(r["state"] == "SUBMITTED" and r["accept_via"] is not None for r in rows):
            return rows
        with self.db.scoped(tid) as conn:
            runs = {r["request_id"]: self._started(conn, tid, r["request_id"]) for r in rows
                    if r["state"] == "SUBMITTED" and r["accept_via"] is not None}
        return [{**r, "content_id": _content_id(*run)} if (run := runs.get(r["request_id"])) else r for r in rows]

    def _signal(self, tid: str, r: dict[str, Any]) -> dict[str, Any] | None:
        """The approved observation a request came from, and until when it holds."""
        ref = signal_piece.of_key(r["idempotency_key"])
        try:
            s = signal_piece.find(self.db, tid, r["brand_id"], ref) if ref else None
        except signal_piece.SignalRefused:
            return None  # its approval was taken back since
        return {"make": s["make"], "expires_at": s["expires_at"], "in_force": s["expires_at"] > signal_piece.now_z() and s["code"] not in signal_piece.AI_MAY_NOT.values()} if s else None

    def view(self, p: Principal, request_id: str) -> dict[str, Any]:
        tid = p.scope.tenant_id
        with self.db.scoped(tid) as conn:
            row = self._row(conn, p, request_id)
            name, brands = self.center._names(conn, tid, None)
        return self._views(p, tid, name, brands, [row])[0]

    def list(self, p: Principal, *, tenant_id: str | None = None, brand_id: str | None = None,
             state: str | None = None, limit: int = 25, offset: int = 0) -> dict[str, Any]:
        brand = self._brand(p, brand_id)
        strict = not is_platform_admin(p) or tenant_id is not None
        counts = {s: 0 for s in STATES}
        found: list[dict[str, Any]] = []
        names: dict[str, tuple[str, dict[str, str]]] = {}
        for tid, _ in self.center.scopes(p, tenant_id, all_clients=True):
            with self.db.scoped(tid) as conn:
                name, brands = self.center._names(conn, tid, brand, strict=strict)
                if brand is not None and brand not in brands:
                    continue
                names[tid] = (name, brands)
                a = {"t": tid, "b": brand, "s": state, "top": offset + limit}
                for s, n in conn.execute(text(f"SELECT state, count(*) FROM client_content_requests WHERE {_SCOPE}"
                                              " GROUP BY state"), a):
                    counts[s] += n
                found += [dict(r) for r in conn.execute(text(
                    f"SELECT * FROM client_content_requests WHERE {_SCOPE} AND (CAST(:s AS text) IS NULL OR state = :s)"
                    " ORDER BY created_at DESC, request_id DESC LIMIT :top"), a).mappings()]
        found.sort(key=lambda r: (r["created_at"], r["request_id"].int), reverse=True)
        shown = found[offset:offset + limit]
        views: dict[str, dict[str, Any]] = {}
        for tid in dict.fromkeys(r["tenant_id"] for r in shown):
            for v in self._views(p, tid, *names[tid], [r for r in shown if r["tenant_id"] == tid]):
                views[v["request_id"]] = v
        self.center._audit(p, "platform.content_requests.listed", {"client": tenant_id, "brand": brand_id,
                                                                   "returned": len(shown)})
        return {"items": [views[str(r["request_id"])] for r in shown],
                "total": counts[state] if state else sum(counts.values()), "limit": limit, "offset": offset,
                "state_counts": [{"state": s, "count": counts[s]} for s in STATES],
                "can_accept_with_automation": self.start_automation is not None,
                "can_submit": not is_platform_admin(p) and not is_client(p) and bool(p.human)}

    def lifecycle(self, p: Principal, request_id: str, *, tenant_id: str | None = None) -> dict[str, Any]:
        """The one lifecycle of a request: its content item's once there is one, else the waiting or closed request."""
        from brain_nexus.core.content_lifecycle import of_request

        (tid, brand), = self.center.scopes(p, tenant_id)
        with self.db.scoped(tid) as conn:
            row = self._row(conn, p, request_id, tid=tid, brand=brand)
        row = self._with_running(tid, [row])[0]
        if row["content_id"]:
            return {**self.center.lifecycle(p, row["content_id"], tenant_id=tid if is_platform_admin(p) else None),
                    "item_id": f"rq-{row['request_id']}", "request_id": str(row["request_id"])}
        self.center._audit(p, "platform.content.viewed", {"client": tid, "request_id": str(row["request_id"])})
        return {**of_request(row, format_utc(row["created_at"]), format_utc(row["decided_at"]) if row["decided_at"]
                             else None), "item_id": f"rq-{row['request_id']}", "content_id": None,
                "request_id": str(row["request_id"]), "tenant_id": tid, "version": None, "versions_count": 0}

    # ---- ask ---------------------------------------------------------------------------------------------------
    def submit(self, p: Principal, *, brand_id: str | None, topic: str, details: str | None, fmt: str,
               wanted_by: date | None, idem: str, language: str | None = None, from_signal: bool = False) -> tuple[bool, dict[str, Any]]:
        self._member(p, "submit")
        if idem.startswith(signal_piece.KEY) and not from_signal:
            raise ContentError(422, "VALIDATION_FAILED", "this key is kept for requests made from an approved observation")
        brand, tid = self._brand(p, brand_id), p.scope.tenant_id
        if brand is None:
            raise ContentError(422, BRAND_REQUIRED, "brand_id is required (scope is tenant-wide)")
        if wanted_by is not None and wanted_by < datetime.now(timezone.utc).date():
            raise ContentError(422, "VALIDATION_FAILED", "wanted_by is in the past")
        sha = hashlib.sha256(json.dumps([p.actor_id, brand, topic, details, fmt, str(wanted_by), language],
                                        ensure_ascii=False).encode()).hexdigest()
        with self.db.scoped(tid) as conn:
            self.center._names(conn, tid, brand)  # another client's brand is not found
            new = conn.execute(text(
                "INSERT INTO client_content_requests (request_id, tenant_id, brand_id, topic, details, format, wanted_by,"
                " language, requested_by, requested_human, idempotency_key, request_sha256) VALUES (:r, :t, :b, :topic,"
                " :details, :f, :w, :lang, :by, :h, :k, :sha) ON CONFLICT (tenant_id, idempotency_key) DO NOTHING RETURNING request_id"),
                {"r": uuid.uuid4(), "t": tid, "b": brand, "topic": topic, "details": details, "f": fmt,
                 "w": wanted_by, "lang": language, "by": p.actor_id[:200], "h": bool(p.human), "k": idem, "sha": sha}).scalar()
            if new is None:
                old = conn.execute(text("SELECT request_id, request_sha256 FROM client_content_requests"
                                        " WHERE tenant_id = :t AND idempotency_key = :k"), {"t": tid, "k": idem}).one()
                if old.request_sha256 != sha:
                    raise ContentError(409, "IDEMPOTENCY_CONFLICT", "this key was used for another content request")
                rid = old.request_id
            else:
                rid = new
        return new is not None, self.view(p, str(rid))

    def ask_from_signal(self, p: Principal, *, brand_id: str, ref: signal_piece.SignalRef, fmt: str) -> tuple[bool, dict[str, Any]]:
        """A request made from an approved observation (C012, C097). One is open or answered with a piece per observation: asking
        again shows it; after a declined or withdrawn one a new one can be sent."""
        self._member(p, "submit")
        brand, tid = self._brand(p, brand_id), p.scope.tenant_id
        assert brand is not None
        try:
            s = signal_piece.find(self.db, tid, brand, ref)
            signal_piece.usable(s, signal_piece.now_z())
        except signal_piece.SignalRefused as e:
            raise ContentError(404 if e.code == "SIGNAL_NOT_FOUND" else 409, e.code, e.message) from None
        with self.db.scoped(tid) as conn:
            had = signal_piece.requests(conn, tid, [s])
        n = len(had)
        if had and had[-1]["state"] in ("SUBMITTED", "ACCEPTED"):
            return False, self.view(p, str(had[-1]["request_id"]))
        return self.submit(p, brand_id=brand, topic=s["topic"], details=signal_piece.brief(s), fmt="whatsapp" if s["make"] == "update" else fmt,
                           wanted_by=None, idem=signal_piece.key(s, n + 1), language=signal_piece.language(s), from_signal=True)

    def submit_from_system(self, tid: str, brand: str, *, system: str, prefix: str, idem: str, most_open: int, topic: str, details: str | None, fmt: str,
                           wanted_by: date | None, language: str | None) -> tuple[bool, str]:
        """The wish of another system of the client (its key was checked before; core/commercial/client_interface.py). It waits for an editor
        like any other wish. ``prefix`` belongs to one key: its wishes are counted, found and repeated only there."""
        if wanted_by is not None and wanted_by < datetime.now(timezone.utc).date():
            raise ContentError(422, "VALIDATION_FAILED", "wanted_by is in the past")
        by = f"{system[:150]} (another system)"
        sha = hashlib.sha256(json.dumps([prefix, brand, topic, details, fmt, str(wanted_by), language], ensure_ascii=False).encode()).hexdigest()
        with self.db.scoped(tid) as conn:
            conn.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"), {"k": f"content-wish:{tid}:{prefix}"})
            self.center._names(conn, tid, brand)
            old = conn.execute(text("SELECT request_id, request_sha256 FROM client_content_requests WHERE tenant_id = :t AND idempotency_key = :k"),
                               {"t": tid, "k": prefix + idem}).first()
            if old is not None:
                if old.request_sha256 != sha:
                    raise ContentError(409, "IDEMPOTENCY_CONFLICT", "this key was used for another content request")
                return False, str(old.request_id)
            if conn.execute(text("SELECT count(*) FROM client_content_requests WHERE tenant_id = :t AND state = 'SUBMITTED' AND starts_with(idempotency_key, :p)"),
                            {"t": tid, "p": prefix}).scalar_one() >= most_open:
                raise ContentError(409, "TOO_MANY_OPEN", f"{most_open} wishes of this system wait for an answer already")
            rid = uuid.uuid4()
            conn.execute(text(
                "INSERT INTO client_content_requests (request_id, tenant_id, brand_id, topic, details, format, wanted_by, language, requested_by, requested_human,"
                " idempotency_key, request_sha256) VALUES (:r, :t, :b, :topic, :details, :f, :w, :lang, :by, false, :k, :sha)"),
                {"r": rid, "t": tid, "b": brand, "topic": topic, "details": details, "f": fmt, "w": wanted_by, "lang": language, "by": by, "k": prefix + idem, "sha": sha})
        return True, str(rid)

    # ---- answer ------------------------------------------------------------------------------------------------
    def _started(self, conn: Any, tid: str, request_id: Any) -> tuple[str, str] | None:
        """The run a request already started, also when recording it on the request was interrupted."""
        v = conn.execute(text("SELECT execution_id FROM brain_executions WHERE tenant_id = :t AND idempotency_key = :k"),
                         {"t": tid, "k": f"{_STORED_RUN_KEY}{request_id}"}).scalar()
        if v:
            return "production", str(v)
        v = conn.execute(text("SELECT run_id FROM automation_runs WHERE tenant_id = :t AND idempotency_key IN"
                              " (CAST(:k AS text), 'event:content_request:' || brand_id || ':' || CAST(:k AS text))"),
                         {"t": tid, "k": f"{RUN_KEY}{request_id}"}).scalar()
        return ("automation", str(v)) if v else None

    def _claim(self, p: Principal, row: dict[str, Any], via: str) -> None:
        with self.db.scoped(p.scope.tenant_id) as conn:
            mine = conn.execute(text(
                "UPDATE client_content_requests SET accept_via = :v, updated_at = clock_timestamp() WHERE tenant_id = :t"
                " AND request_id = :r AND state = 'SUBMITTED' AND (accept_via IS NULL OR accept_via = :v"
                f" OR updated_at < clock_timestamp() - {CLAIM})"),
                {"v": via, "t": p.scope.tenant_id, "r": row["request_id"]}).rowcount
        if mine != 1:
            raise ContentError(409, "REQUEST_IN_PRODUCTION", "somebody else is answering this request")

    def _release(self, p: Principal, row: dict[str, Any], via: str) -> None:
        with self.db.scoped(p.scope.tenant_id) as conn:
            conn.execute(text("UPDATE client_content_requests SET accept_via = NULL, updated_at = clock_timestamp()"
                              " WHERE tenant_id = :t AND request_id = :r AND state = 'SUBMITTED' AND accept_via = :v"),
                         {"v": via, "t": p.scope.tenant_id, "r": row["request_id"]})

    def _close(self, p: Principal, row: dict[str, Any], state: str, *, note: str | None = None,
               run: tuple[str, str] | None = None) -> None:
        kind, run_id = run or (None, None)
        with self.db.scoped(p.scope.tenant_id) as conn:
            done = conn.execute(text(
                "UPDATE client_content_requests SET state = :s, decided_by = :by, decided_human = :h,"
                " decided_at = clock_timestamp(), decision_note = :n, production_run_id = :prod,"
                " automation_run_id = :auto, content_id = :c, updated_at = clock_timestamp() WHERE tenant_id = :t"
                " AND request_id = :r AND state = 'SUBMITTED' AND (:s = 'ACCEPTED' OR accept_via IS NULL"
                f" OR updated_at < clock_timestamp() - {CLAIM})"),
                {"s": state, "by": p.actor_id[:200], "h": bool(p.human), "n": note,
                 "prod": run_id if kind == "production" else None, "auto": run_id if kind == "automation" else None,
                 "c": _content_id(*run) if run else None, "t": p.scope.tenant_id, "r": row["request_id"]}).rowcount
        if done != 1:
            raise ContentError(409, "REQUEST_ANSWERED", "the content request was answered in the meantime")

    def _open(self, p: Principal, request_id: str) -> tuple[dict[str, Any], tuple[str, str] | None]:
        with self.db.scoped(p.scope.tenant_id) as conn:
            row = self._row(conn, p, request_id)
            # the property an automation of this brand would produce for (workflows.automation.store)
            row["property_id"] = p.scope.property_id or property_gate.check(
                conn, p.scope.tenant_id, row["brand_id"], "content").property_id
            return row, self._started(conn, p.scope.tenant_id, row["request_id"])

    def _editor(self, p: Principal) -> None:
        self._member(p, "answer")
        if not p.roles & REGEN_ROLES:
            raise ContentError(403, "FORBIDDEN", "a publisher or brand editor answers content requests")

    def _automation(self, p: Principal, row: dict[str, Any], automation_id: str) -> Callable[[str], str]:
        start = self.start_automation
        if start is None:
            raise ContentError(409, "AUTOMATION_START_UNAVAILABLE", "this server cannot accept a request with an "
                                                                    "automation; accept it as one production run")
        with self.db.scoped(p.scope.tenant_id) as conn:
            if conn.execute(text("SELECT 1 FROM automations WHERE tenant_id = :t AND brand_id = :b"
                                 " AND automation_id = CAST(:a AS uuid)"),
                            {"t": p.scope.tenant_id, "b": row["brand_id"], "a": automation_id}).first() is None:
                raise ContentError(404, "AUTOMATION_NOT_FOUND", "the brand of this request has no such automation")
        return lambda key: str(uuid.UUID(str(start(p, p.scope.tenant_id, row["brand_id"], automation_id, row["topic"],
                                                   row["language"], row["format"], key))))

    def _holds(self, p: Principal, row: dict[str, Any], ref: signal_piece.SignalRef, automation_id: str | None) -> None:
        """What the request reports is still approved and true; an update is made alone, because an automation does not know its news."""
        try:
            s = signal_piece.for_run(self.db, p.scope.tenant_id, row["brand_id"], ref)
        except signal_piece.SignalRefused as e:
            raise ContentError(409, e.code, e.message) from None
        if automation_id is not None and s["make"] == "update":
            raise ContentError(409, "SIGNAL_ALONE", "An automation does not know this news. Accept it as one production.")

    def waiting(self, p: Principal, request_id: str) -> dict[str, Any]:
        """The request as an editor may still accept it; refuses when it is answered or already in production."""
        self._editor(p)
        row, run = self._open(p, request_id)
        if row["state"] != "SUBMITTED":
            raise ContentError(409, "REQUEST_ANSWERED", f"the content request is already {row['state'].lower()}")
        if run is not None:
            raise ContentError(409, "REQUEST_IN_PRODUCTION", "production has already started for this request")
        return row

    def accept(self, p: Principal, request_id: str, start: Callable[[dict[str, Any], str], str],
               automation_id: str | None = None) -> dict[str, Any]:
        """``start(request, idempotency key)`` starts one production run and returns its id. With ``automation_id`` the
        request becomes one run of that automation instead."""
        self._editor(p)
        row, run = self._open(p, request_id)
        if row["state"] == "ACCEPTED":
            return self.view(p, request_id)
        if row["state"] != "SUBMITTED":
            raise ContentError(409, "REQUEST_ANSWERED", f"the content request is already {row['state'].lower()}")
        if run is None:
            if (ref := signal_piece.of_key(row["idempotency_key"])) is not None:
                self._holds(p, row, ref, automation_id)
            kind, via, go = "production", "production", lambda key: start(row, key)
            if automation_id is not None:
                kind, via, go = "automation", f"automation:{automation_id}", self._automation(p, row, automation_id)
            self._claim(p, row, via)
            try:
                run = kind, go(f"{RUN_KEY}{row['request_id']}")
            except Exception:
                self._release(p, row, via)  # refused: the request can be answered in another way
                raise
        self._close(p, row, "ACCEPTED", run=run)
        return self.view(p, request_id)

    def _end(self, p: Principal, request_id: str, state: str, note: str | None, *, own: bool = False) -> dict[str, Any]:
        row, run = self._open(p, request_id)
        if own and row["requested_by"] != p.actor_id:
            raise ContentError(403, "NOT_REQUESTER", "only the person who asked cancels a content request")
        if row["state"] == state:
            return self.view(p, request_id)
        if row["state"] != "SUBMITTED":
            raise ContentError(409, "REQUEST_ANSWERED", f"the content request is already {row['state'].lower()}")
        if run is not None:
            raise ContentError(409, "REQUEST_IN_PRODUCTION", "production has already started for this request")
        self._close(p, row, state, note=note)
        return self.view(p, request_id)

    def decline(self, p: Principal, request_id: str, reason: str) -> dict[str, Any]:
        self._editor(p)
        return self._end(p, request_id, "DECLINED", reason)

    def cancel(self, p: Principal, request_id: str) -> dict[str, Any]:
        self._member(p, "cancel")
        return self._end(p, request_id, "CANCELLED", None, own=True)


__all__ = ["RUN_KEY", "STATES", "ContentRequests", "StartAutomation"]
