"""What people do with the topic queue of a brand (Mission 48, B-18; PROPOSED beyond RC4; sandbox, pre-T00).

* Everybody of the team who sees the brand reads the queue; a client does not.
* Who edits automations adds subjects, orders them, takes them out, puts one back whose run made nothing, and sets when the program looks for new ones.
* **Another person** approves or refuses, by the rule of the automations: a person who may approve, of this client and brand, who neither proposed the
  subject nor asked the program for it. Many can be decided in one go, but only those named one by one; there is no "approve all".
* Somebody limited to one property works on the subjects of that property.

Nothing here starts a run, orders work or publishes.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.core.authz import Principal, is_client, property_in_scope, sees_brand, why_not_property
from brain_nexus.core.clients import ClientError, row, target_tenant
from brain_nexus.core.separation import own_accounts, verdict
from brain_nexus.core.taxonomy import audit_event, uuid_or_422
from brain_nexus.workflows.automation import topic_queue as TQ
from brain_nexus.workflows.automation import topic_refill
from brain_nexus.workflows.automation.store import APPROVER_ROLES, AutomationStore

STATES = ("proposed", "approved", "scheduled", "used", "rejected", "withdrawn", "expired")
MOST_DECIDED, MOST_SHOWN = 100, 200
_SELECT = ("SELECT q.*, a.name AS automation_name, r.automation_id AS run_automation_id, r.status AS run_status, r.error_code AS run_reason, r.detail->'result'->>'content_id' AS content_id FROM topic_queue q"
           " LEFT JOIN automations a ON a.tenant_id=q.tenant_id AND a.automation_id=q.automation_id"
           " LEFT JOIN automation_runs r ON r.tenant_id=q.tenant_id AND r.run_id=q.run_id WHERE q.tenant_id=:t AND q.brand_id=:b")
_SHOWN = ("topic_id", "subject", "language", "pipeline", "state", "state_note", "priority", "use_by", "source", "reason", "refs", "property_id", "automation_id", "automation_name",
          "proposed_by", "asked_by", "proposed_at", "decided_by", "decided_at", "decision_note", "run_id", "run_automation_id", "run_status", "run_reason", "content_id", "taken_at", "used_at", "tries")
_STOPPED = ("held", "failed", "cancelled", "skipped")  # a run that makes nothing more of its subject by itself
SAYS_NO = {"OWN_WORK": "You proposed this subject or asked for it. Another person decides about it.",
           "ROLE": "Approving needs a person of this client who may approve.", "NOT_OPEN": "This subject was decided already."}


class TopicDesk:
    def __init__(self, store: AutomationStore):
        self.store, self.db, self.settings = store, store.db, store.settings

    # ---- who may what ----------------------------------------------------------------------------------------------------------------
    def _reader(self, p: Principal, tenant_id: str | None, brand: str) -> str:
        tid = target_tenant(p, tenant_id)
        if is_client(p):
            raise ClientError(403, "FORBIDDEN", "only the team of the platform plans here")
        if not sees_brand(p, brand):
            raise ClientError(403, "SCOPE_DENIED", "brand is outside the authenticated scope")
        return tid

    def _writer(self, p: Principal, tenant_id: str | None, brand: str) -> str:
        tid = self._reader(p, tenant_id, brand)
        self.store._author(p, tid, brand)
        return tid

    @staticmethod
    def _signer(p: Principal, tid: str, brand: str) -> bool:
        from brain_nexus.core import approval_decision as AD

        if is_client(p) or p.scope.tenant_id != tid or p.scope.brand_id not in (None, brand) or not sees_brand(p, brand):
            return False
        try:
            AD.check_signer(p, human_required=True, roles=APPROVER_ROLES)
        except AD.DecisionRefused:
            return False
        return True

    def _may_write(self, p: Principal, tid: str, brand: str) -> bool:
        try:
            self.store._author(p, tid, brand)
        except ClientError:
            return False
        return True

    @staticmethod
    def _why_not(p: Principal, r: dict[str, Any], signer: bool, mine: Any) -> str | None:
        """Why this person may not decide about the subject (None: may): the page and the decision ask the same."""
        if r["state"] != "proposed":
            return "NOT_OPEN"
        if not signer:
            return "ROLE"
        if why_not_property(p, r["property_id"]) is not None:
            return "PROPERTY"
        return "OWN_WORK" if {r["proposed_by"], r["asked_by"]} & set(mine) else None

    @staticmethod
    def _mine(conn: Connection, tid: str, p: Principal, rows: Sequence[dict[str, Any]]) -> frozenset[str]:
        return own_accounts(conn, tid, p, {x for r in rows for x in (r["proposed_by"], r["asked_by"]) if x and not x.startswith("system:")})

    # ---- reading ----------------------------------------------------------------------------------------------------------------------
    def _shown(self, p: Principal, r: dict[str, Any], signer: bool, writer: bool, mine: Any) -> dict[str, Any]:
        why = self._why_not(p, r, signer, mine)
        ours = writer and property_in_scope(p, r["property_id"])
        said = why_not_property(p, r["property_id"]) if why == "PROPERTY" else SAYS_NO.get(why or "")
        return {**{k: r[k] for k in _SHOWN}, "source_label": TQ.SOURCES[r["source"]], **verdict(why), "why_not_text": said,
                "may_withdraw": ours and (r["state"] in ("proposed", "approved") or (r["state"] == "scheduled" and r["run_status"] in _STOPPED)),
                "may_put_back": ours and r["state"] in ("scheduled", "used") and r["run_id"] is not None and r["run_status"] in _STOPPED,
                "may_order": ours and r["state"] in ("proposed", "approved")}

    def view(self, p: Principal, brand: str, tenant_id: str | None = None, *, states: Sequence[str] = (), automation_id: str | None = None, q: str | None = None,
             limit: int = 50, offset: int = 0) -> dict[str, Any]:
        tid = self._reader(p, tenant_id, brand)
        where, args = "", {"t": tid, "b": brand, "n": max(1, min(limit, MOST_SHOWN)), "o": max(0, offset)}
        if automation_id:  # what this automation may take: its own subjects and those for any automation
            args["a"] = uuid_or_422(automation_id, "automation_id")
            where += " AND (q.automation_id=:a OR q.automation_id IS NULL)"
        if q and q.strip():
            args["q"] = "%" + "".join("\\" + ch if ch in "\\%_" else ch for ch in q.strip()[:100]) + "%"
            where += " AND q.subject ILIKE :q"
        of = where
        if states:
            args["s"] = list(states)
            of += " AND q.state = ANY(:s)"
        with self.db.scoped(tid, brand) as conn:
            counts = dict(conn.execute(text(f"SELECT q.state, count(*) FROM topic_queue q WHERE q.tenant_id=:t AND q.brand_id=:b{where} GROUP BY q.state"), args).all())
            rows = [row(r) for r in conn.execute(text(
                f"{_SELECT}{of} ORDER BY array_position(ARRAY['proposed','approved','scheduled','used','rejected','withdrawn','expired'], q.state),"
                " CASE WHEN q.state IN ('proposed','approved') THEN q.priority END, CASE WHEN q.state IN ('proposed','approved') THEN q.position END,"
                " q.updated_at DESC, q.topic_id LIMIT :n OFFSET :o"), args).mappings()]
            signer, writer, mine = self._signer(p, tid, brand), self._may_write(p, tid, brand), self._mine(conn, tid, p, rows)
            return {"tenant_id": tid, "brand_id": brand, "items": [self._shown(p, r, signer, writer, mine) for r in rows],
                    "total": sum(counts[s] for s in counts if not states or s in states), "limit": args["n"], "offset": args["o"],
                    "counts": {s: int(counts.get(s, 0)) for s in STATES}, "can_add": writer, "can_decide": signer,
                    "automations": self._automations(conn, p, tid, brand, writer)}

    def _automations(self, conn: Connection, p: Principal, tid: str, brand: str, writer: bool) -> list[dict[str, Any]]:
        """The automations of the brand that take subjects from the queue: how many are left for each and when the program looks for new ones."""
        out = []
        for a in conn.execute(text("SELECT a.*, v.definition FROM automations a JOIN automation_versions v ON v.automation_id=a.automation_id AND"
                                   " v.version=coalesce(a.approved_version, a.latest_version) WHERE a.tenant_id=:t AND a.brand_id=:b AND a.status <> 'archived'"
                                   " AND (v.definition->'settings'->>'topic_source' = 'queue' OR jsonb_array_length(coalesce(v.definition->'settings'->'topic_rotation', '[]'::jsonb)) > 0)"
                                   " ORDER BY a.name, a.automation_id LIMIT 200"), {"t": tid, "b": brand}).mappings().all():
            left = topic_refill.left(conn, tid, brand, str(a["automation_id"]), a["definition"])
            if left is None:
                continue
            may = writer and self.store._not_theirs(conn, p, tid, self.store._named(conn, row(a))) is None
            out.append({"automation_id": str(a["automation_id"]), "name": a["name"], "status": a["status"], "source": left["source"], "left": left["left"],
                        "suggested": left["suggested"], "level": a["topic_level"], "level_to": a["topic_level_to"], "level_by": a["topic_level_by"], "may_set": may})
        return out

    def _rows(self, conn: Connection, tid: str, brand: str, ids: Sequence[Any]) -> dict[str, dict[str, Any]]:
        """These subjects, locked, so that two people never decide about one at the same moment."""
        conn.execute(text("SELECT topic_id FROM topic_queue WHERE tenant_id=:t AND brand_id=:b AND topic_id = ANY(:i) ORDER BY topic_id FOR UPDATE"),
                     {"t": tid, "b": brand, "i": list(ids)}).all()
        return {str(r["topic_id"]): row(r) for r in conn.execute(text(f"{_SELECT} AND q.topic_id = ANY(:i)"), {"t": tid, "b": brand, "i": list(ids)}).mappings()}

    def _one(self, conn: Connection, p: Principal, tid: str, brand: str, topic_id: str, *, write: bool = False) -> dict[str, Any]:
        r = self._rows(conn, tid, brand, [uuid_or_422(topic_id, "topic_id")]).get(str(uuid.UUID(topic_id)))
        if r is None:
            raise ClientError(404, "NOT_FOUND", "subject not found")
        if write and (why := why_not_property(p, r["property_id"])) is not None:
            raise ClientError(403, "SCOPE_DENIED", why)
        return r

    def _answer(self, conn: Connection, p: Principal, tid: str, brand: str, topic_id: str) -> dict[str, Any]:
        r = self._one(conn, p, tid, brand, topic_id)
        return self._shown(p, r, self._signer(p, tid, brand), self._may_write(p, tid, brand), self._mine(conn, tid, p, [r]))

    # ---- adding and deciding -----------------------------------------------------------------------------------------------------------
    def add(self, p: Principal, b: dict[str, Any]) -> dict[str, Any]:
        brand = b["brand_id"]
        tid = self._writer(p, b.get("tenant_id"), brand)
        prop = b.get("property_id") or p.scope.property_id
        if (why := why_not_property(p, prop)) is not None:
            raise ClientError(403, "SCOPE_DENIED", why)
        if b.get("automation_id"):
            with self.db.scoped(tid, brand) as conn:
                a = self.store._automation(conn, tid, b["automation_id"])
                self.store._scoped_check(p, a)
                self.store._own_property(conn, p, tid, self.store._named(conn, a))
        refs = [{"ref": f"kn:client:{x}" if ":" not in x else x} for x in b.get("references") or []]
        return TQ.propose(self.db, tid, brand, b["subjects"], "person", refs, by=p.actor_id, automation_id=b.get("automation_id"), property_id=prop,
                          pipeline=b.get("pipeline"), language=b.get("language"), reason=b.get("reason"), settings=self.settings)

    def decide(self, p: Principal, b: dict[str, Any]) -> dict[str, Any]:
        """Approve or refuse the subjects named. Each is judged alone; when none could be decided, the first reason is the answer."""
        brand, what, note = b["brand_id"], b["decision"], (b.get("note") or "").strip()
        ids = list(dict.fromkeys(str(uuid_or_422(x, "topic_ids")) for x in b["topic_ids"]))
        if not 1 <= len(ids) <= MOST_DECIDED:
            raise ClientError(422, "VALIDATION_FAILED", f"name 1 to {MOST_DECIDED} subjects")
        tid = self._reader(p, b.get("tenant_id"), brand)
        if not self._signer(p, tid, brand):
            raise ClientError(403, "APPROVER_REQUIRED", SAYS_NO["ROLE"])
        if what == "rejected" and len(note) < 3:
            raise ClientError(422, "VALIDATION_FAILED", "say in a few words why the subject is refused")
        done: list[str] = []
        refused: list[dict[str, Any]] = []
        with self.db.scoped(tid, brand) as conn:
            rows, there = self._rows(conn, tid, brand, ids), TQ.There(conn, tid, brand)
            mine = self._mine(conn, tid, p, list(rows.values()))
            for i in ids:
                if (no := self._no(conn, p, tid, brand, rows.get(i), what, mine, there)) is not None:
                    refused.append({"topic_id": i, "subject": (rows.get(i) or {}).get("subject"), **no})
                    continue
                conn.execute(text("UPDATE topic_queue SET state=:s, decided_by=:u, decided_at=clock_timestamp(), decision_note=:n WHERE topic_id=CAST(:i AS uuid)"),
                             {"s": what, "u": p.actor_id, "n": note[:500] or None, "i": i})
                done.append(i)
            if done:
                self._audit(conn, p, tid, brand, f"topics.{what}", done[0], {"topic_ids": done, "note": note[:500], "refused": len(refused)})
        if not done:
            raise ClientError({"NOT_FOUND": 404, "OWN_WORK": 403, "SCOPE_DENIED": 403}.get(refused[0]["code"], 409),
                              "SELF_APPROVAL" if refused[0]["code"] == "OWN_WORK" else refused[0]["code"], refused[0]["why"], {"refused": refused})
        return {"decision": what, "done": done, "refused": refused}

    def _no(self, conn: Connection, p: Principal, tid: str, brand: str, r: dict[str, Any] | None, what: str, mine: Any, there: TQ.There) -> dict[str, str] | None:
        if r is None:
            return {"code": "NOT_FOUND", "why": "This subject is not in the queue of this brand."}
        why = self._why_not(p, r, True, mine)
        if why == "PROPERTY":
            return {"code": "SCOPE_DENIED", "why": str(why_not_property(p, r["property_id"]))}
        if why is not None:
            return {"code": {"NOT_OPEN": "DECIDED_ALREADY"}.get(why, why), "why": SAYS_NO[why]}
        if what != "approved":
            return None
        if r["use_by"] and conn.execute(text("SELECT CAST(:d AS date) < current_date"), {"d": r["use_by"]}).scalar():
            return {"code": "OUT_OF_DATE", "why": "The last day for this subject is over."}
        if (old := there.planned(r["pipeline"]).same_as(r["subject"])) is not None:
            return {"code": "ALREADY_PLANNED", "why": f"\u201c{old}\u201d is planned already or was made before."}
        if TQ.unusable(conn, tid, brand, r["refs"]):  # it may have changed since the subject was proposed
            return {"code": "SOURCE_NOT_USABLE", "why": "A note this subject rests on is no longer approved, readable for AI or valid."}
        return None

    # ---- keeping the line --------------------------------------------------------------------------------------------------------------
    def withdraw(self, p: Principal, topic_id: str, b: dict[str, Any]) -> dict[str, Any]:
        """Take a subject out: one that waits, or one whose run stopped. A list of an automation does not bring it back."""
        brand, note = b["brand_id"], b["note"].strip()
        tid = self._writer(p, b.get("tenant_id"), brand)
        with self.db.scoped(tid, brand) as conn:
            r = self._one(conn, p, tid, brand, topic_id, write=True)
            if not (r["state"] in ("proposed", "approved") or (r["state"] == "scheduled" and r["run_status"] in _STOPPED)):
                raise ClientError(409, "NOT_OPEN", "A run is making a piece of this subject. Cancel the run first." if r["state"] == "scheduled" else "This subject is not waiting any more.")
            conn.execute(text("UPDATE topic_queue SET state='withdrawn', state_note=:n WHERE topic_id=CAST(:i AS uuid)"), {"i": r["topic_id"], "n": note[:500]})
            self._audit(conn, p, tid, brand, "topics.withdrawn", r["topic_id"], {"note": note[:500], "was": r["state"]})
            return self._answer(conn, p, tid, brand, topic_id)

    def put_back(self, p: Principal, topic_id: str, b: dict[str, Any]) -> dict[str, Any]:
        """The subject of a run that stopped waits again, with its approval, at the end of the line. Not while a piece about it is planned."""
        brand = b["brand_id"]
        tid = self._writer(p, b.get("tenant_id"), brand)
        with self.db.scoped(tid, brand) as conn:
            r = self._one(conn, p, tid, brand, topic_id, write=True)
            if r["state"] not in ("scheduled", "used") or r["run_id"] is None or r["run_status"] not in _STOPPED:
                raise ClientError(409, "NOT_OPEN", "Only the subject of a run that stopped can wait again.")
            if (old := TQ.There(conn, tid, brand).planned(r["pipeline"]).same_as(r["subject"])) is not None:
                raise ClientError(409, "ALREADY_PLANNED", f"\u201c{old}\u201d is still planned. Cancel or finish that piece first.")
            conn.execute(text("UPDATE topic_queue SET state='approved', run_id=NULL, tries=0, position=nextval('topic_queue_position')*1024, state_note='put back by a person'"
                              " WHERE topic_id=CAST(:i AS uuid)"), {"i": r["topic_id"]})
            self._audit(conn, p, tid, brand, "topics.put_back", r["topic_id"], {"run_id": r["run_id"]})
            return self._answer(conn, p, tid, brand, topic_id)

    def order(self, p: Principal, topic_id: str, b: dict[str, Any]) -> dict[str, Any]:
        """``priority`` 1 (first) to 3 (last), or ``move`` within the same priority: first, up, down, last."""
        brand, move = b["brand_id"], b.get("move")
        tid = self._writer(p, b.get("tenant_id"), brand)
        with self.db.scoped(tid, brand) as conn:
            conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('topics-order:' || :b))"), {"b": brand})
            r = self._one(conn, p, tid, brand, topic_id, write=True)
            if r["state"] not in ("proposed", "approved"):
                raise ClientError(409, "NOT_OPEN", "This subject is not waiting any more.")
            if b.get("priority"):
                conn.execute(text("UPDATE topic_queue SET priority=:p WHERE topic_id=CAST(:i AS uuid)"), {"p": b["priority"], "i": r["topic_id"]})
            if move:
                args = {"t": tid, "b": brand, "s": r["state"], "p": b.get("priority") or r["priority"], "at": r["position"], "i": r["topic_id"],
                        "a": uuid_or_422(b["automation_id"], "automation_id") if b.get("automation_id") else None, "props": p.scope.property_id}
                near = ("FROM topic_queue WHERE tenant_id=:t AND brand_id=:b AND state=:s AND priority=:p AND topic_id <> CAST(:i AS uuid)"
                        " AND (CAST(:a AS uuid) IS NULL OR automation_id=:a OR automation_id IS NULL) AND (CAST(:props AS text) IS NULL OR property_id=:props)")
                if move in ("first", "last"):
                    end = conn.execute(text(f"SELECT {'min' if move == 'first' else 'max'}(position) {near}"), args).scalar()
                    if end is not None:
                        conn.execute(text("UPDATE topic_queue SET position=:n WHERE topic_id=CAST(:i AS uuid)"), {"n": end + (-1024 if move == "first" else 1024), "i": r["topic_id"]})
                else:
                    other = conn.execute(text(f"SELECT topic_id, position {near} AND position {'<' if move == 'up' else '>'} :at ORDER BY position {'DESC' if move == 'up' else ''}"
                                              " LIMIT 1 FOR UPDATE"), args).first()
                    if other is not None:
                        for i, at in ((other[0], r["position"]), (uuid.UUID(r["topic_id"]), other[1])):
                            conn.execute(text("UPDATE topic_queue SET position=:n WHERE topic_id=:i"), {"n": at, "i": i})
            self._audit(conn, p, tid, brand, "topics.ordered", r["topic_id"], {"priority": b.get("priority"), "move": move})
            return self._answer(conn, p, tid, brand, topic_id)

    # ---- the program looks for new ones ------------------------------------------------------------------------------------------------
    def _own_automation(self, conn: Connection, p: Principal, tid: str, brand: str, aid: str) -> dict[str, Any]:
        a = self.store._automation(conn, tid, aid, lock=True)
        if a["brand_id"] != brand:
            raise ClientError(404, "NOT_FOUND", "automation not found")
        self.store._own_property(conn, p, tid, self.store._named(conn, a))
        return a

    def set_level(self, p: Principal, aid: str, b: dict[str, Any]) -> dict[str, Any]:
        """Below ``level`` approved subjects the program looks for new ones, up to ``level_to``. No level: it never looks by itself."""
        brand, level, to = b["brand_id"], b.get("level"), b.get("level_to")
        tid = self._writer(p, b.get("tenant_id"), brand)
        if (level is None) != (to is None) or (level is not None and not (1 <= level <= 500 and level <= to <= 1000)):
            raise ClientError(422, "VALIDATION_FAILED", "say below how many subjects the program looks and up to how many, or neither")
        with self.db.scoped(tid, brand) as conn:
            a = self._own_automation(conn, p, tid, brand, aid)
            conn.execute(text("UPDATE automations SET topic_level=:l, topic_level_to=:n, topic_level_by=:u, updated_at=now() WHERE automation_id=CAST(:a AS uuid)"),
                         {"l": level, "n": to, "u": p.actor_id if level is not None else None, "a": a["automation_id"]})
            self._audit(conn, p, tid, brand, "topics.level_set", a["automation_id"], {"level": level, "level_to": to})
            found = next((x for x in self._automations(conn, p, tid, brand, True) if x["automation_id"] == a["automation_id"]), None)
        if found is None:
            raise ClientError(409, "NO_TOPIC_QUEUE", "This automation does not take its subjects from the topic queue.")
        return found

    def refill(self, p: Principal, aid: str, b: dict[str, Any]) -> dict[str, Any]:
        """A person wants suggestions now. They wait like all others, and not for the person who asked."""
        brand = b["brand_id"]
        tid = self._writer(p, b.get("tenant_id"), brand)
        with self.db.scoped(tid, brand) as conn:
            self._own_automation(conn, p, tid, brand, aid)
        return topic_refill.refill(self.db, self.settings, tid, brand, aid, asked_by=p.actor_id)

    def _audit(self, conn: Connection, p: Principal, tid: str, brand: str, event: str, ref: str, detail: dict[str, Any]) -> None:
        audit_event(conn, self.settings, tenant=tid, actor=p.actor_id, event_type=event, ref=ref, brand=brand, detail=detail)


__all__ = ["MOST_DECIDED", "STATES", "TopicDesk"]
