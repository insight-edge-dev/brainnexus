"""Correction and recall after a publication (Mission 45, T08): a mistake, everything that depends on it, and what happened.

A person records what is wrong. In the same step

* every approval of the piece and of its native versions is void, its jobs that have not started and its schedules are cancelled;
* approved work of the same property that is not sent yet waits, and its approval is void: a person looks at each piece again and
  approves it. Closing the correction frees nothing. ``holds`` answers ``CORRECTION_OPEN`` to every use of an approval
  (``approval_decision.publish_authorization``) while a correction is open, and afterwards to one that is older than the mistake;
* everything that depends on the piece is listed: the places where it is public, a send whose result is not known, its other
  versions, the pieces that lead to it, and the pieces written from the same knowledge.

This system takes nothing down from a platform. A public place stays open in the list until a person writes when they saw it gone
or changed. A corrected version is an ordinary new version with the ordinary approval. Another person closes the correction, and
only when nothing is left to do: a reviewer who neither recorded the mistake nor planned or posted the piece.

The list is the durable outbox of the correction (blocker RL08): it is written in the same transaction as the stop, so a crash
leaves both or neither. ``catch_up`` goes over it again at any time and as often as wanted, after an outage too: a send whose
result was open then and is known now becomes a public place with its link, or is stopped if it never left. Nothing is counted
twice, and closing a correction runs it first.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import Connection, text
from sqlalchemy.exc import IntegrityError

from brain_nexus.core import approval_decision as AD
from brain_nexus.core import approval_subjects
from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import row
from brain_nexus.core.content_items import ContentError
from brain_nexus.core.piece_store import NATIVE_ID, TEAM, PieceStore, approvals_of, runs_of, uid

KINDS = {"wrong_fact": "A fact is wrong", "outdated": "It is out of date", "rights": "The rights to a file", "wrong_media": "The wrong picture or video",
         "link": "A wrong link", "disclosure": "A missing notice", "policy": "Against a platform rule", "other": "Something else"}
TODO = {"take_down": "Take it down on the platform", "change": "Change it or take it down on the platform", "remake": "Make a corrected version",
        "look": "Look whether it has the same mistake", "check": "Look at it again and approve it again", "none": "Nothing to do"}
OPEN = "CORRECTION_OPEN"
UNSENT = ("PENDING", "FAILED_RETRYABLE", "HELD")
UNKNOWN = ("DELIVERING", "RECONCILE_REQUIRED")
NEVER_LEFT = ("FAILED_TERMINAL", "CANCELLED", "DENIED")
SYSTEM = "system:corrections"
REVIEWERS = frozenset({"release_reviewer", "sandbox_approver"})
_COLS = ("correction_id, brand_id, property_id, content_id, content_version, kind, remedy, what_is_wrong, what_is_right, state,"
         " opened_by, opened_at, closed_by, closed_note, closed_at")
_ITEM = "item_id, kind, ref, label, platform, link, todo, state, done_by, done_at, note, observed_at, evidence"


def minutes(start: datetime, end: datetime | None) -> int | None:
    """Whole minutes; ``None``: it is not over, or nobody wrote down when it was."""
    return None if end is None else max(0, round((end - start).total_seconds() / 60))


# ---- questions other records ask ------------------------------------------------------------------------------------------
def open_for(conn: Connection, tenant: str, brand: str, content_id: str) -> dict[str, Any] | None:
    r = conn.execute(text(f"SELECT {_COLS} FROM content_corrections WHERE tenant_id = :t AND brand_id = :b AND content_id = :c AND"
                          " state = 'open'"), {"t": tenant, "b": brand, "c": content_id}).mappings().first()
    return dict(r) if r else None


def holds(conn: Connection, approval: dict[str, Any]) -> str | None:
    """``CORRECTION_OPEN`` while a mistake is being corrected on the property of this approval (a piece without a property: on
    the whole brand), and after that for every signature given before the mistake was recorded. The connection has the claim of
    the brand."""
    found = conn.execute(text(
        "SELECT 1 FROM content_corrections c WHERE c.tenant_id = :t AND c.brand_id = :b AND (c.property_id IS NULL OR CAST(:p AS text)"
        " IS NULL OR c.property_id = :p) AND (c.state = 'open' OR c.opened_at > coalesce((SELECT max(s.created_at) FROM approval_signoffs s"
        " WHERE s.tenant_id = :t AND s.approval_id = :a AND s.content_version = :v AND s.decision = 'approve'), '-infinity')) LIMIT 1"),
        {"t": approval["tenant_id"], "b": approval["brand_id"], "p": approval.get("property_id"),
         "a": uuid.UUID(str(approval["approval_id"])), "v": int(approval.get("content_version") or 1)}).first()
    return OPEN if found else None


def look_again(conn: Connection, tenant: str, approval_id: Any) -> str | None:
    """What a person has to look for before this piece is approved: the mistake that ended its approval, or the instructions it was
    written with that were taken back since (``prompt_recall``)."""
    from brain_nexus.core import prompt_recall

    wrong = conn.execute(text(
        "SELECT c.what_is_wrong FROM approvals a JOIN content_correction_items i ON i.tenant_id = a.tenant_id AND i.kind = 'waiting' AND"
        " i.ref = a.approval_id::text JOIN content_corrections c ON c.tenant_id = i.tenant_id AND c.correction_id = i.correction_id WHERE"
        " a.tenant_id = :t AND a.approval_id = CAST(:a AS uuid) AND a.decision = 'PENDING' AND a.invalidated_reason LIKE :o"
        " ORDER BY c.opened_at DESC LIMIT 1"), {"t": tenant, "a": str(approval_id), "o": f"{OPEN}:%"}).scalar() if approval_id else None
    return f"A mistake was found in another piece of the same place: \u201c{wrong[:300]}\u201d. Look whether this piece has it too." if wrong else prompt_recall.note(conn, tenant, approval_id)


# ---- what depends on a piece ------------------------------------------------------------------------------------------------
def _same_knowledge(conn: Connection, tenant: str, brand: str, cid: str) -> list[dict[str, Any]]:
    from brain_nexus.core.related_content import _pieces

    pieces = _pieces(conn, tenant, brand)
    me = next((x for x in pieces if x["content_id"] == cid), None)
    return [x for x in pieces if me and x["content_id"] != cid and not x["content_id"].startswith("nv-") and x["sources"] & me["sources"]]


class Corrections(PieceStore):
    def _items(self, conn: Connection, p: Principal, tid: str, brand: str, cid: str, remedy: str, reason: str) -> list[dict[str, Any]]:
        """Stop what can be stopped and name everything that depends on the piece."""
        out: list[dict[str, Any]] = []

        def add(kind: str, ref: str, label: str, todo: str, state: str = "open", **kw: Any) -> None:
            if all((x["kind"], x["ref"]) != (kind, ref) for x in out):
                out.append({"kind": kind, "ref": ref, "label": label[:300], "todo": todo, "state": state, "platform": None, "link": None, **kw})
        natives = [dict(r) for r in conn.execute(text(
            "SELECT DISTINCT ON (native_id) native_id, platform, format, body, withdrawn FROM native_versions WHERE tenant_id = :t AND"
            " brand_id = :b AND content_id = :c ORDER BY native_id, revision DESC"), {"t": tid, "b": brand, "c": cid}).mappings()]
        whole = [cid, *(f"nv-{n['native_id']}" for n in natives)]
        approvals = list(dict.fromkeys(a for c in whole for a in approvals_of(conn, tid, brand, c)))
        from brain_nexus.core.related_content import url_of

        jobs = [dict(r) for r in conn.execute(text(
            "SELECT job_id, platform, account_id, state, synthetic, platform_ref, receipt IS NOT NULL AS receipt FROM publication_jobs"
            " WHERE tenant_id = :t AND brand_id = :b AND approval_id = ANY(CAST(:a AS uuid[])) ORDER BY created_at FOR UPDATE"),
            {"t": tid, "b": brand, "a": approvals}).mappings()] if approvals else []
        name = {r["account_id"]: r["name"] for r in conn.execute(text(
            "SELECT account_id, coalesce(display_name, handle) AS name FROM social_accounts WHERE tenant_id = :t AND account_id ="
            " ANY(:a)"), {"t": tid, "a": [j["account_id"] for j in jobs]}).mappings()}
        for j in jobs:
            where = f"{j['platform'].capitalize()}, {name.get(j['account_id']) or 'channel'}"
            link = url_of(j["platform"], j["platform_ref"])
            if j["state"] == "PUBLISHED" and not j["synthetic"] and j["platform_ref"]:
                add("published", str(j["job_id"]), f"Public on {where}", "take_down" if remedy == "withdraw" else "change", platform=j["platform"], link=link)
            elif j["state"] in UNKNOWN and not j["synthetic"]:
                add("published", str(j["job_id"]), f"It is not known whether this arrived on {where}", "take_down", platform=j["platform"], link=link)
            elif j["state"] in UNSENT:
                self._cancel_job(conn, tid, str(j["job_id"]), p.actor_id, reason)
                add("job", str(j["job_id"]), f"Not sent to {where}", "none", "stopped", platform=j["platform"])
        for a in approvals:
            for i in conn.execute(text("UPDATE schedule_intents SET state = 'CANCELLED', cancel_reason = :r, updated_at = now() WHERE"
                                       " tenant_id = :t AND approval_id = :a AND state = 'PREPARED' RETURNING intent_id, platform"),
                                  {"r": f"{OPEN}: {reason}"[:300], "t": tid, "a": uuid.UUID(a)}).mappings().all():
                add("schedule", str(i["intent_id"]), "The planned time", "none", "stopped", platform=i["platform"])
            have = AD.load(conn, a, lock=True)
            if have and AD.void(conn, have, f"{OPEN}: {reason}"):
                add("approval", a, "The approval of this piece", "none", "stopped")
        if remedy == "correct":
            add("version", cid, "This piece", "remake")
        for n in natives:
            if not n["withdrawn"]:
                add("native", f"nv-{n['native_id']}", f"The version for {n['platform'].capitalize()}: {(n['body'] or {}).get('title') or n['format']}",
                    "remake" if remedy == "correct" else "look", platform=n["platform"])
        for i, week in conn.execute(text(  # an overview of a week names this piece with its link
                "SELECT native_id, body->>'week' FROM (SELECT DISTINCT ON (native_id) native_id, body, withdrawn FROM native_versions WHERE tenant_id = :t"
                " AND brand_id = :b AND format = 'roundup' ORDER BY native_id, revision DESC) x WHERE NOT withdrawn AND body->'entries' @>"
                " jsonb_build_array(jsonb_build_object('content_id', CAST(:c AS text)))"), {"t": tid, "b": brand, "c": cid}).all():
            add("related", f"nv-{i}", f"The overview of the week from {week} names this piece", "look")
        titles = {x["content_id"]: x["title"] for x in self._titles(conn, tid, brand)}
        for c in conn.execute(text("SELECT from_content FROM content_relations WHERE tenant_id = :t AND to_content = :c AND state = 'accepted'"),
                              {"t": tid, "c": cid}).scalars():
            add("related", c, f"Leads to this piece: {titles.get(c) or 'a piece'}", "look")
        for x in _same_knowledge(conn, tid, brand, cid)[:50]:
            add("related", x["content_id"], f"Written from the same knowledge: {x['title'] or 'a piece'}", "look")
        return out

    @staticmethod
    def _titles(conn: Connection, tid: str, brand: str) -> list[dict[str, Any]]:
        from brain_nexus.core.related_content import _pieces

        return _pieces(conn, tid, brand)

    def _cancel_job(self, conn: Connection, tid: str, job_id: str, actor: str, reason: str) -> None:
        self._job_state(conn, tid, job_id, actor, "CANCELLED", reason)

    def _job_state(self, conn: Connection, tid: str, job_id: str, actor: str, state: str, reason: str) -> None:
        """The engine's own step (state, event and audit), in this transaction. A held job is judged anew when it is due."""
        from brain_nexus.publishing.engine.registry import AdapterRegistry
        from brain_nexus.publishing.engine.service import PublishingEngine

        eng = PublishingEngine(self.db, self.settings, AdapterRegistry())
        eng._set(conn, eng._job(conn, tid, job_id), actor, state, OPEN, state.lower(), detail={"reason": reason[:500]})

    # ---- what people do ------------------------------------------------------------------------------------------------------
    def open(self, p: Principal, content_id: str, *, kind: str, remedy: str, wrong: str, right: str | None) -> dict[str, Any]:
        self.require(p, TEAM)
        native = NATIVE_ID.match(content_id)
        it = self.own(self.reads(p, self._parent(p, content_id) if native else content_id))
        cid = content_id if native else it.cid
        if remedy == "correct" and not (right or "").strip():
            raise ContentError(422, "RIGHT_VERSION_MISSING", "Write what is right, so that the corrected version can say it.")
        with self.db.scoped(it.tid, it.brand) as conn:
            newest = next(iter(runs_of(conn, it.tid, it.brand, it.cid)), None)
            prop = conn.execute(text("SELECT property_id FROM brain_executions WHERE tenant_id = :t AND execution_id = CAST(:e AS uuid)"),
                                {"t": it.tid, "e": newest["run_id"]}).scalar() if newest else None
            i = uuid.uuid4()
            try:
                with conn.begin_nested():
                    conn.execute(text(
                        "INSERT INTO content_corrections (correction_id, tenant_id, brand_id, property_id, content_id, content_version,"
                        " kind, remedy, what_is_wrong, what_is_right, opened_by) VALUES (:i, :t, :b, :p, :c, :v, :k, :r, :w, :ri, :by)"),
                        {"i": i, "t": it.tid, "b": it.brand, "p": prop, "c": cid, "v": it.version, "k": kind, "r": remedy,
                         "w": wrong.strip(), "ri": (right or "").strip() or None, "by": p.actor_id})
            except IntegrityError:
                raise ContentError(409, "CORRECTION_EXISTS", "A correction is open for this piece already.") from None
            items = self._items(conn, p, it.tid, it.brand, cid, remedy, wrong.strip())
            for x in items:
                conn.execute(text(
                    "INSERT INTO content_correction_items (item_id, correction_id, tenant_id, brand_id, kind, ref, label, platform, link,"
                    " todo, state) VALUES (:i, :c, :t, :b, :k, :r, :l, :p, :u, :d, :s)"),
                    {"i": uuid.uuid4(), "c": i, "t": it.tid, "b": it.brand, "k": x["kind"], "r": x["ref"], "l": x["label"],
                     "p": x["platform"], "u": x["link"], "d": x["todo"], "s": x["state"]})
            c = self._locked(conn, it.tid, str(i))
            held = self._hold_waiting(conn, it.tid, c, p.actor_id)
            self.audit(conn, p, it.tid, it.brand, "content.correction_opened", str(i),
                       {"content_id": cid, "kind": kind, "remedy": remedy, "stopped": sum(x["state"] == "stopped" for x in items),
                        "to_do": sum(x["state"] == "open" for x in items), "held": held})
            return self._one(conn, p, it.tid, str(i))

    def _hold_waiting(self, conn: Connection, tid: str, c: dict[str, Any], actor: str) -> int:
        """Everything of the same property that was approved before the mistake was recorded and is not sent: its approval is void, its
        jobs are held, and it is in the list. Safe to repeat: what is held already has no valid approval left."""
        rows = [dict(r) for r in conn.execute(text(
            "SELECT a.approval_id::text AS approval_id, a.subject_ref FROM approvals a WHERE a.tenant_id = :t AND a.brand_id = :b AND"
            " a.decision = 'GO' AND (CAST(:p AS text) IS NULL OR a.property_id IS NULL OR a.property_id = :p) AND"
            " coalesce((SELECT max(s.created_at) FROM approval_signoffs s WHERE s.tenant_id = a.tenant_id AND s.approval_id = a.approval_id"
            "  AND s.content_version = a.content_version AND s.decision = 'approve'), '-infinity') < :o AND"
            " (NOT EXISTS (SELECT 1 FROM publication_jobs j WHERE j.tenant_id = a.tenant_id AND j.approval_id = a.approval_id AND"
            "   j.state = 'PUBLISHED' AND NOT j.synthetic) OR EXISTS (SELECT 1 FROM publication_jobs j WHERE j.tenant_id = a.tenant_id AND"
            "   j.approval_id = a.approval_id AND j.state = ANY(:u)) OR EXISTS (SELECT 1 FROM schedule_intents i WHERE i.tenant_id ="
            "   a.tenant_id AND i.approval_id = a.approval_id AND i.state = 'PREPARED')) ORDER BY a.approval_id FOR UPDATE OF a"),
            {"t": tid, "b": c["brand_id"], "p": c["property_id"], "o": c["opened_at"], "u": list(UNSENT)}).mappings()]
        approval_subjects.groups(conn, tid, rows)
        held = 0
        for r in rows:
            if r["group"] == "working_step":  # a source or a report somebody confirmed is not a piece that is sent
                continue
            have = AD.load(conn, r["approval_id"], lock=True)
            if have is None or not AD.void(conn, have, f"{OPEN}: {c['what_is_wrong']}"):
                continue
            for j in conn.execute(text("SELECT job_id::text FROM publication_jobs WHERE tenant_id = :t AND approval_id = CAST(:a AS uuid) AND state ="
                                       " ANY(:u) FOR UPDATE"), {"t": tid, "a": r["approval_id"], "u": list(UNSENT)}).scalars().all():
                self._job_state(conn, tid, j, actor, "HELD", c["what_is_wrong"])
            conn.execute(text(
                "INSERT INTO content_correction_items (item_id, correction_id, tenant_id, brand_id, kind, ref, label, todo, state) VALUES"
                " (:i, :c, :t, :b, 'waiting', :r, :l, 'check', 'stopped') ON CONFLICT (correction_id, kind, ref) DO NOTHING"),
                {"i": uuid.uuid4(), "c": c["correction_id"], "t": tid, "b": c["brand_id"], "r": r["approval_id"], "l": r["display_title"]})
            held += 1
        return held

    @staticmethod
    def _waiting(conn: Connection, tid: str, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """The held pieces as they are now. "Approved again" is read from the approval, never ticked."""
        refs = {x["ref"]: x["label"] for x in items if x["kind"] == "waiting"}
        rows = [dict(r) for r in conn.execute(text(
            "SELECT approval_id::text AS approval_id, subject_ref, decision FROM approvals WHERE tenant_id = :t AND approval_id ="
            " ANY(CAST(:a AS uuid[]))"), {"t": tid, "a": list(refs)}).mappings()] if refs else []
        approval_subjects.groups(conn, tid, rows)
        state = {"PENDING": "waiting", "GO": "approved_again"}
        return sorted(({"approval_id": r["approval_id"], "title": refs[r["approval_id"]], "content_id": r["about"]["content_id"],
                        "native": r["subject_ref"].startswith("native:"), "state": state.get(r["decision"], "refused")} for r in rows),
                      key=lambda x: (x["state"] != "waiting", x["title"]))

    def _parent(self, p: Principal, native_id: str) -> str:
        """The piece a native version belongs to, in the reader's own client."""
        m = NATIVE_ID.match(native_id)
        for tid, brand in self.center.scopes(p, None):
            with self.db.scoped(tid) as conn:
                brands = [brand] if brand else [b for b in self.center._names(conn, tid, None)[1]]
            for b in brands:
                with self.db.scoped(tid, b) as conn:
                    if m and (c := conn.execute(text("SELECT content_id FROM native_versions WHERE tenant_id = :t AND native_id = :n LIMIT 1"),
                                                {"t": tid, "n": uuid.UUID(m.group(1))}).scalar()):
                        return str(c)
        raise ContentError(404, "NOT_FOUND", "this version was not found")

    def done(self, p: Principal, correction_id: str, item_id: str, *, note: str, observed_at: datetime | None, evidence: str | None = None, needed: bool = True
             ) -> dict[str, Any]:
        """A person says what they did or saw. For a public place: when they saw it gone or changed."""
        self.require(p, TEAM)
        proof = (evidence or "").strip()
        tid, brand = self._where(p, correction_id)
        with self.db.scoped(tid, brand) as conn:
            c = self._locked(conn, tid, correction_id)
            if c["state"] != "open":
                raise ContentError(409, "CORRECTION_CLOSED", "This correction is closed.")
            x = conn.execute(text(f"SELECT {_ITEM} FROM content_correction_items WHERE tenant_id = :t AND correction_id = :c AND item_id ="
                                  " :i FOR UPDATE"), {"t": tid, "c": c["correction_id"], "i": uid(item_id)}).mappings().first()
            if x is None:
                raise ContentError(404, "NOT_FOUND", "this point is not in the list")
            if x["state"] != "open":
                raise ContentError(409, "ALREADY_DONE", "This point is settled already.")
            if x["kind"] == "published" and not needed:
                raise ContentError(422, "PUBLIC_PLACE_STAYS", "A public place cannot be skipped. Take it down or change it, then write when you saw it.")
            if x["kind"] == "published":
                now = datetime.now(timezone.utc)
                if observed_at is None or observed_at.tzinfo is None:
                    raise ContentError(422, "OBSERVATION_MISSING", "Write when you saw on the platform that it is gone or changed.")
                # the page gives whole minutes, and the clock of a person is not the one of the database
                if observed_at > now + timedelta(minutes=5) or observed_at < c["opened_at"] - timedelta(minutes=2):
                    raise ContentError(422, "OBSERVATION_TIME", "The time must be after the mistake was recorded and not in the future.")
                if len(proof) < 3:
                    raise ContentError(422, "EVIDENCE_MISSING", "Write where the proof is kept, for example the name of a screenshot or a link.")
                if proof.upper().startswith("MOCK-") or "SYNTHETIC" in proof.upper():
                    raise ContentError(422, "EVIDENCE_MISSING", "A sample is no proof. Name what you really kept.")
            if needed and x["kind"] in ("version", "native") and x["todo"] == "remake":
                self._remade(conn, tid, c, x["ref"])
            conn.execute(text("UPDATE content_correction_items SET state = :s, done_by = :by, done_at = clock_timestamp(), note = :n,"
                              " observed_at = :o, evidence = :e WHERE tenant_id = :t AND item_id = :i"),
                         {"s": "done" if needed else "not_needed", "by": p.actor_id, "n": note.strip(), "t": tid, "i": x["item_id"],
                          "o": observed_at if x["kind"] == "published" else None, "e": proof[:500] if x["kind"] == "published" else None})
            self.audit(conn, p, tid, brand, "content.correction_item", correction_id,
                       {"kind": x["kind"], "ref": x["ref"], "done": needed, "observed_at": observed_at.isoformat() if observed_at else None})
            return self._one(conn, p, tid, correction_id)

    @staticmethod
    def _remade(conn: Connection, tid: str, c: dict[str, Any], ref: str) -> None:
        """"Corrected" is a fact, not a tick: a newer version exists and people approved it after the mistake was recorded."""
        ids = approvals_of(conn, tid, c["brand_id"], ref)
        ok = conn.execute(text(
            "SELECT 1 FROM approval_signoffs s JOIN approvals a ON a.tenant_id = s.tenant_id AND a.approval_id = s.approval_id AND"
            " a.content_version = s.content_version WHERE s.tenant_id = :t AND s.approval_id = ANY(CAST(:a AS uuid[])) AND s.decision ="
            " 'approve' AND a.decision = 'GO' AND s.created_at > :o LIMIT 1"), {"t": tid, "a": ids, "o": c["opened_at"]}).first() if ids else None
        if ok is None:
            raise ContentError(409, "NOT_CORRECTED_YET", "The corrected version is not approved yet. Make it and let another person approve it.")

    def _not_the_closer(self, conn: Connection, p: Principal, tid: str, c: dict[str, Any]) -> tuple[int, str, str] | None:
        """The independent person of a recall: a reviewer who neither recorded the mistake nor planned or posted the piece."""
        if not p.roles & REVIEWERS:
            return 403, "FORBIDDEN", "A reviewer closes the correction."
        me = {self.key(conn, tid, p), f"actor:{p.actor_id}"}
        if me & {AD.human_key(conn, tid, c["opened_by"]), f"actor:{c['opened_by']}"}:
            return 409, "SECOND_PERSON", "Another person closes it."
        acted: set[str | None] = set()
        for by, asked, placed in conn.execute(text(
                "SELECT j.created_by, m.requester_key, m.placer_key FROM content_correction_items i JOIN publication_jobs j ON j.tenant_id = i.tenant_id"
                " AND j.job_id::text = i.ref LEFT JOIN manual_releases m ON m.tenant_id = j.tenant_id AND m.job_id = j.job_id WHERE i.tenant_id = :t"
                " AND i.correction_id = :c AND i.kind = 'published'"), {"t": tid, "c": c["correction_id"]}):
            acted |= {f"actor:{by}", AD.human_key(conn, tid, by), asked, placed}
        return (409, "SECOND_PERSON", "You planned or posted this piece. Another reviewer closes it.") if me & acted else None

    def close(self, p: Principal, correction_id: str, note: str) -> dict[str, Any]:
        self.require(p, TEAM)
        tid, brand = self._where(p, correction_id)
        with self.db.scoped(tid, brand) as conn:
            c = self._locked(conn, tid, correction_id)
            if c["state"] != "open":
                raise ContentError(409, "CORRECTION_CLOSED", "This correction is closed.")
            if (no := self._not_the_closer(conn, p, tid, c)) is not None:
                raise ContentError(*no)
            self._catch_up(conn, tid, c)
            self._hold_waiting(conn, tid, c, SYSTEM)
            left = conn.execute(text("SELECT count(*) FROM content_correction_items WHERE tenant_id = :t AND correction_id = :c AND state ="
                                     " 'open'"), {"t": tid, "c": c["correction_id"]}).scalar_one()
            if left:
                raise ContentError(409, "NOT_FINISHED", f"{left} point{' is' if left == 1 else 's are'} still open.")
            conn.execute(text("UPDATE content_corrections SET state = 'closed', closed_by = :by, closed_note = :n, closed_at ="
                              " clock_timestamp() WHERE tenant_id = :t AND correction_id = :c"),
                         {"by": p.actor_id, "n": note.strip(), "t": tid, "c": c["correction_id"]})
            self.audit(conn, p, tid, brand, "content.correction_closed", correction_id, {"content_id": c["content_id"]})
            return self._one(conn, p, tid, correction_id)

    # ---- the outbox --------------------------------------------------------------------------------------------------------------
    def catch_up(self, tenant: str, brand: str) -> dict[str, int]:
        """Bring the open corrections of a brand up to what the publication jobs say now. Safe to repeat and to interrupt."""
        done = {"corrections": 0, "stopped": 0, "found": 0, "held": 0}
        with self.db.scoped(tenant, brand) as conn:
            for c in conn.execute(text(f"SELECT {_COLS} FROM content_corrections WHERE tenant_id = :t AND brand_id = :b AND state = 'open' ORDER BY"
                                       " opened_at FOR UPDATE"), {"t": tenant, "b": brand}).mappings().all():
                done["corrections"] += 1
                stopped, found = self._catch_up(conn, tenant, dict(c))
                done["stopped"] += stopped
                done["found"] += found
                done["held"] += self._hold_waiting(conn, tenant, dict(c), SYSTEM)
        return done

    def _catch_up(self, conn: Connection, tid: str, c: dict[str, Any]) -> tuple[int, int]:
        natives = [f"nv-{n}" for n in conn.execute(text("SELECT DISTINCT native_id FROM native_versions WHERE tenant_id = :t AND brand_id = :b AND"
                                                         " content_id = :c"), {"t": tid, "b": c["brand_id"], "c": c["content_id"]}).scalars()]
        approvals = [a for x in (c["content_id"], *natives) for a in approvals_of(conn, tid, c["brand_id"], x)]
        if not approvals:
            return 0, 0
        stopped = found = 0
        for j in conn.execute(text(
                "SELECT j.job_id, j.state, j.platform, j.platform_ref, i.item_id, i.state AS item FROM publication_jobs j LEFT JOIN content_correction_items i"
                " ON i.tenant_id = j.tenant_id AND i.correction_id = :c AND i.kind = 'published' AND i.ref = j.job_id::text WHERE j.tenant_id = :t AND"
                " j.brand_id = :b AND NOT j.synthetic AND j.approval_id = ANY(CAST(:a AS uuid[])) AND j.created_at < :o ORDER BY j.created_at FOR UPDATE OF j"),
                {"c": c["correction_id"], "t": tid, "b": c["brand_id"], "a": approvals, "o": c["opened_at"]}).mappings().all():
            if j["item"] == "open" and j["state"] in (*UNSENT, *NEVER_LEFT):
                if j["state"] in UNSENT:  # the send came back without a delivery: the wrong version must not start again
                    self._cancel_job(conn, tid, str(j["job_id"]), SYSTEM, c["what_is_wrong"])
                conn.execute(text("UPDATE content_correction_items SET state = 'not_needed', done_by = :by, done_at = clock_timestamp(), note = :n WHERE"
                                  " tenant_id = :t AND item_id = :i"), {"by": SYSTEM, "n": "It never arrived on the platform and will not be sent.", "t": tid, "i": j["item_id"]})
                stopped += 1
            elif j["item"] is None and j["state"] == "PUBLISHED" and j["platform_ref"]:
                from brain_nexus.core.related_content import url_of

                found += conn.execute(text(
                    "INSERT INTO content_correction_items (item_id, correction_id, tenant_id, brand_id, kind, ref, label, platform, link, todo, state) VALUES"
                    " (:i, :c, :t, :b, 'published', :r, :l, :p, :u, :d, 'open') ON CONFLICT (correction_id, kind, ref) DO NOTHING"),
                    {"i": uuid.uuid4(), "c": c["correction_id"], "t": tid, "b": c["brand_id"], "r": str(j["job_id"]), "l": f"Public on {j['platform'].capitalize()}",
                     "p": j["platform"], "u": url_of(j["platform"], j["platform_ref"]), "d": "take_down" if c["remedy"] == "withdraw" else "change"}).rowcount
        return stopped, found

    def run(self) -> dict[str, int]:
        """One pass over every client, for a schedule. A brand that fails is counted and does not stop the others."""
        import logging

        out = {"brands": 0, "failed": 0, "stopped": 0, "found": 0, "held": 0}
        for t in self.center.clients.tenant_ids():
            with self.db.scoped(t) as conn:
                brands = conn.execute(text("SELECT brand_id FROM brands WHERE tenant_id = :t ORDER BY brand_id"), {"t": t}).scalars().all()
            for b in brands:
                out["brands"] += 1
                try:
                    got = self.catch_up(t, str(b))
                    for k in ("stopped", "found", "held"):
                        out[k] += got[k]
                except Exception:  # noqa: BLE001 - counted; the next pass tries again
                    out["failed"] += 1
                    logging.getLogger("brain_nexus.corrections").exception("catch up failed", extra={"event": "correction_catch_up_failed"})
        return out

    @staticmethod
    def _as_it_is_now(conn: Connection, tid: str, items: list[dict[str, Any]]) -> None:
        """A send whose result was open when the list was made: what is known about it today."""
        from brain_nexus.core.related_content import url_of

        open_ = {x["ref"]: x for x in items if x["kind"] == "published" and x["state"] == "open"}
        for j in conn.execute(text("SELECT job_id::text AS id, state, platform, platform_ref FROM publication_jobs WHERE tenant_id = :t AND job_id::text ="
                                   " ANY(:i) AND state = 'PUBLISHED' AND platform_ref IS NOT NULL"), {"t": tid, "i": list(open_)}).mappings() if open_ else []:
            x = open_[j["id"]]
            if not x["link"]:
                x["link"] = url_of(j["platform"], j["platform_ref"])
            if x["label"].startswith("It is not known"):
                x["label"] = f"Public on {j['platform'].capitalize()}"

    # ---- reading -----------------------------------------------------------------------------------------------------------------
    @staticmethod
    def _locked(conn: Connection, tid: str, correction_id: str) -> dict[str, Any]:
        r = conn.execute(text(f"SELECT {_COLS} FROM content_corrections WHERE tenant_id = :t AND correction_id = :c FOR UPDATE"),
                         {"t": tid, "c": uid(correction_id, "correction")}).mappings().first()
        if r is None:
            raise ContentError(404, "NOT_FOUND", "correction not found")
        return dict(r)

    def _where(self, p: Principal, correction_id: str, tenant_id: str | None = None) -> tuple[str, str]:
        """The client and brand of a correction the reader may see."""
        i = uid(correction_id, "correction")
        (tid, own), = self.center.scopes(p, tenant_id)
        with self.db.scoped(tid) as conn:
            brands = [own] if own else list(self.center._names(conn, tid, None)[1])
        for b in brands:
            with self.db.scoped(tid, b) as conn:
                r = conn.execute(text("SELECT property_id FROM content_corrections WHERE tenant_id = :t AND correction_id = :c"),
                                 {"t": tid, "c": i}).first()
            if r is not None and p.scope.property_id in (None, r[0]):
                return tid, b
        raise ContentError(404, "NOT_FOUND", "correction not found")

    def _one(self, conn: Connection, p: Principal, tid: str, correction_id: str) -> dict[str, Any]:
        r = conn.execute(text(f"SELECT {_COLS} FROM content_corrections WHERE tenant_id = :t AND correction_id = :c"),
                         {"t": tid, "c": uid(correction_id)}).mappings().one()
        items = [row(x) for x in conn.execute(text(f"SELECT {_ITEM} FROM content_correction_items WHERE tenant_id = :t AND correction_id"
                                                   " = :c ORDER BY state = 'open' DESC, kind, label"), {"t": tid, "c": r["correction_id"]}).mappings()]
        self._as_it_is_now(conn, tid, items)
        for x in items:
            x["item_id"], x["todo_label"] = str(x["item_id"]), TODO[x["todo"]]
        waiting = self._waiting(conn, tid, items)
        items = [x for x in items if x["kind"] != "waiting"]
        why = self.may(p, TEAM)
        left = sum(x["state"] == "open" for x in items)
        seen = [datetime.fromisoformat(str(x["observed_at"]).replace("Z", "+00:00")) for x in items if x["kind"] == "published" and x["state"] == "done"
                and x["observed_at"]]
        places = [x for x in items if x["kind"] == "published" and x["state"] != "not_needed"]
        off = max(seen) if places and all(x["state"] == "done" and x["observed_at"] for x in places) else None
        no = self._not_the_closer(conn, p, tid, dict(r)) if r["state"] == "open" and why is None else None
        return {**row(r), "correction_id": str(r["correction_id"]), "kind_label": KINDS[r["kind"]], "items": items, "open_items": left,
                "waiting": waiting, "times": {
                    "public_places": len(places), "seen_changed": len(seen), "minutes_public_after": minutes(r["opened_at"], off),
                    "minutes_until_closed": minutes(r["opened_at"], r["closed_at"])},
                "can_act": why is None and r["state"] == "open", "why_not": why,
                "close_blocked": None if r["state"] != "open" else why or (f"{left} point{' is' if left == 1 else 's are'} still open."
                                                                          if left else no[2] if no else None)}

    def get(self, p: Principal, correction_id: str, tenant_id: str | None = None) -> dict[str, Any]:
        tid, brand = self._where(p, correction_id, tenant_id)
        self.center._audit(p, "platform.content.viewed", {"client": tid, "correction_id": correction_id})
        with self.db.scoped(tid, brand) as conn:
            return self._one(conn, p, tid, correction_id)

    def list(self, p: Principal, *, content_id: str | None = None, brand_id: str | None = None, tenant_id: str | None = None) -> dict[str, Any]:
        theirs = None
        if content_id:
            it = self.reads(p, self._parent(p, content_id) if NATIVE_ID.match(content_id) else content_id, tenant_id)
            tid, brands, theirs = it.tid, [it.brand], it.not_theirs
        else:
            (tid, own), = self.center.scopes(p, tenant_id)
            with self.db.scoped(tid) as conn:
                brands = list(self.center._names(conn, tid, own or brand_id)[1])
            self.center._audit(p, "platform.content.viewed", {"client": tid, "part": "corrections"})
        out = []
        for b in brands:
            with self.db.scoped(tid, b) as conn:
                ids = conn.execute(text("SELECT correction_id FROM content_corrections WHERE tenant_id = :t AND brand_id = :b AND"
                                        " (CAST(:c AS text) IS NULL OR content_id = :c) AND (CAST(:p AS text) IS NULL OR property_id = :p)"
                                        " ORDER BY state DESC, opened_at DESC LIMIT 50"),
                                   {"t": tid, "b": b, "c": content_id, "p": p.scope.property_id}).scalars().all()
                out += [self._one(conn, p, tid, str(i)) for i in ids]
        why = self.may(p, TEAM) or theirs
        return {"items": out, "kinds": [{"key": k, "label": v} for k, v in KINDS.items()], "can_open": why is None, "why_not": why}


__all__ = ["Corrections", "KINDS", "OPEN", "TODO", "holds", "open_for"]
