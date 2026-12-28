"""Is a part of the amendment of the specification in force? (Mission 47, PROPOSED ADR-0080; migration 0129)

``accepted(conn, part)`` is the only question. Ask it on the server, in the transaction of the action, each time. ``None`` means: the specification
as it is, a person decides as today. There is no other switch: no setting, no environment variable, nothing a test session can set.

A part is in force only while all of this is true:

1. the founder, signed in, said yes to it for exactly one document. The digest comes from the file the person read, never from this program;
2. the integration lead (L00) and the independent person (L06), signed in, each accepted exactly this decision about the same file. L06 is neither the
   founder nor L00 and took no part in design, code, tests or the text: the founder states it, L06 states it, and nobody recorded as builder of a
   release is taken. The founder may be L00;
3. a signed-in person confirmed the complete list of its evidence once. The server fills the list from the checks of the installed release and from
   records it already holds (``core.amendment_evidence``); only what no record holds is named by the person. An open piece keeps the part closed;
4. it was not withdrawn. A Super Admin and both reviewers withdraw one part or everything at once.

A new decision ends the one before it, with its reviews and evidence. A program that an AI or test session started records none of this
(``core.human_session``). Who the founder is cannot be found out here: a Super Admin says so in the own name, and the record keeps the sentence.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import Connection, text
from sqlalchemy.exc import DBAPIError

from brain_nexus.core import amendment_evidence as E
from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import ClientError, ClientStore, claim, is_client_person, is_platform_admin, operator_tenant, row

RELEASE_REVIEW, RELEASE_APPROVAL, BUDGETS, PUBLISHING, ROLES, FINANCIAL = 1, 2, 3, 4, 5, 6
PARTS = {RELEASE_REVIEW: "AI agents review each software release", RELEASE_APPROVAL: "Releases install under a release policy", BUDGETS: "Budgets and prices in the dashboard",
         PUBLISHING: "Routine content is published automatically", ROLES: "Roles stay valid until withdrawn", FINANCIAL: "Financial content by country"}
STATEMENTS = {
    "DECISION": ("I am the account owner and founder. I have read this file, with its risks, and I give my answer for each part. The person I name for the independent "
                 "review is not a founder and took no part in the design, the code, the tests or the text."),
    "L00": "I have read this file and the answers of the founder, and I give the result of my review as integration lead in my own name.",
    "L06": ("I am not the founder. I took no part in the design, the code, the tests or the text. I have read this file and the answers of the founder myself, "
            "and I give the result of my review in my own name."),
    "EVIDENCE": "I looked at this list of evidence. It is complete, and it shows what is written here.",
    "WITHDRAWN": "I withdraw this. From now on people decide again as the specification says."}
REFUSED = {"AMENDMENT_PART": "answer each part with yes or no; evidence is confirmed for an accepted part only",
           "AMENDMENT_EVIDENCE": "a piece of evidence is still open, so nobody can confirm the list yet",
           "AMENDMENT_NOT_INDEPENDENT": "the independent review needs another person: not the founder, not the integration lead, nobody who built this software",
           "AMENDMENT_OTHER_DOCUMENT": "this is another file than the one the founder decided about",
           "AMENDMENT_OTHER_DECISION": "the decision was replaced or withdrawn; load the page again",
           "AMENDMENT_NOT_YOUR_REVIEW": "this review belongs to another person"}


@dataclass(frozen=True)
class Acceptance:
    """What a caller keeps in its own record as the reason why no person was asked."""

    part: int
    decision_seq: int
    decision_sha256: str
    document_sha256: str
    since: datetime


def accepted(conn: Connection, part: int) -> Acceptance | None:
    """The acceptance of this part if it is in force now, else ``None`` = the specification as it is."""
    if part not in PARTS:
        raise ValueError(f"the amendment has no part {part}")
    a = conn.execute(text("SELECT amendment_accepted(:p)"), {"p": part}).scalar_one()
    return Acceptance(**{**a, "since": datetime.fromisoformat(a["since"])}) if a else None


class Amendments:
    def __init__(self, db: Any, settings: Any):
        self.db, self.store = db, ClientStore(db, settings)

    # ---- who ---------------------------------------------------------------------------------------------------------------------------
    @staticmethod
    def _ours(p: Principal) -> None:
        from brain_nexus.core.approval_decision import is_workload

        if not p.human or is_workload(p) or is_client_person(p) or p.scope.tenant_id != operator_tenant() or p.scope.brand_id is not None:
            raise ClientError(403, "PLATFORM_ONLY", "only signed-in people of the platform's own team see and decide this")

    @staticmethod
    def _said(name: str, accept: bool) -> str:
        from brain_nexus.connectors.activation_b91 import valid_full_name
        from brain_nexus.core.human_session import is_agent_session

        if is_agent_session(os.environ):
            raise ClientError(409, "AGENT_OR_CI_SESSION", "the program was started by an AI or test session, in which nobody accepts anything")
        if not accept:
            raise ClientError(422, "CONFIRMATION_REQUIRED", "read the sentence and confirm it")
        if not valid_full_name(name):
            raise ClientError(422, "FULL_NAME_REQUIRED", "give your first and last name")
        return " ".join(name.split())

    @staticmethod
    def _newest(conn: Connection) -> dict[str, Any] | None:
        r = conn.execute(text("SELECT * FROM amendment_acceptances WHERE tenant_id = :t AND kind = 'DECISION' ORDER BY seq DESC LIMIT 1"), {"t": operator_tenant()})
        d = r.mappings().first()
        return dict(d) if d else None

    @staticmethod
    def _one_of_us(p: Principal, d: dict[str, Any] | None) -> bool:
        return is_platform_admin(p) or (d is not None and p.actor_id in (d["l00_actor"], d["l06_actor"]))

    def _add(self, p: Principal, kind: str, name: str, said: str, **v: Any) -> None:
        from brain_nexus.core.approval_decision import human_key
        from brain_nexus.core.redaction import redact

        op = operator_tenant()
        if any(v.get(k) and redact(v[k]) != v[k] for k in ("remarks", "evidence")):
            raise ClientError(422, "SECRET_REFUSED", "the text looks like it contains a key or a password")
        self.store.ensure_operator()
        try:
            with self.db.scoped(op) as conn:
                claim(conn, op, platform=True)
                r = {"tenant_id": op, "kind": kind, "person_name": name, "actor_id": p.actor_id, "user_id": human_key(conn, op, p.actor_id, p.user_id),
                     "statement": STATEMENTS[said], "signed_in": True, "decision_sha256": "0" * 64, **v}
                if kind == "DECISION" and human_key(conn, op, v["l06_actor"]) in (r["user_id"], human_key(conn, op, v["l00_actor"])):
                    raise ClientError(409, "AMENDMENT_NOT_INDEPENDENT", REFUSED["AMENDMENT_NOT_INDEPENDENT"])  # one person with two accounts
                seq = conn.execute(text(f"INSERT INTO amendment_acceptances ({', '.join(r)}) VALUES ("
                                        + ", ".join(f"CAST(:{k} AS jsonb)" if k in ("parts", "evidence") else f":{k}" for k in r) + ") RETURNING seq"), r).scalar_one()
                self.store._audit(conn, op, p.actor_id, f"amendment.{kind.lower()}", str(seq), {
                    "name": name, **{k: v[k] for k in ("document_sha256", "review_role", "result", "part", "parts") if v.get(k) is not None}})
        except DBAPIError as e:
            told = str(getattr(e, "orig", e))
            for code, words in REFUSED.items():
                if code in told:
                    raise ClientError(409, code, words) from None
            if getattr(getattr(e, "orig", None), "sqlstate", None) == "23514":
                raise ClientError(409, "AMENDMENT_NOT_POSSIBLE", "the database refused these values") from None
            raise

    # ---- reading -----------------------------------------------------------------------------------------------------------------------
    def view(self, p: Principal) -> dict[str, Any]:
        self._ours(p)
        op = operator_tenant()
        with self.db.scoped(op) as conn:
            claim(conn, op, platform=True)
            shown = E.found(conn)
            rows = [dict(r) for r in conn.execute(text("SELECT * FROM amendment_acceptances WHERE tenant_id = :t ORDER BY seq DESC LIMIT 500"), {"t": op}).mappings()]
            now = {n: accepted(conn, n) for n in PARTS}
            people = [] if not is_platform_admin(p) else list(conn.execute(text(
                "SELECT DISTINCT actor_id FROM tenant_memberships WHERE tenant_id = :t AND active AND human AND brand_id IS NULL ORDER BY actor_id"), {"t": op}).scalars())
        d = next((r for r in rows if r["kind"] == "DECISION"), None)
        about = [r for r in rows if d and r["decision_seq"] == d["seq"]]
        gone = {r["part"] for r in about if r["kind"] == "WITHDRAWN"}
        reviews = {k: next((r for r in about if r["review_role"] == k), None) for k in ("L00", "L06")}
        open_ = d is not None and None not in gone
        waits = ["the decision of the founder"] if not open_ else [
            w for k, w in (("L00", "the review of the integration lead"), ("L06", "the review of the independent person")) if (reviews[k] or {}).get("result") != "ACCEPTED"]
        parts = []
        for n, title in PARTS.items():
            said = d["parts"].get(str(n)) if open_ else None
            done = next((r for r in reversed(about) if r["kind"] == "EVIDENCE" and r["part"] == n), None)
            pieces = [{**x, "at": None, "why": None, "by_person": False, **next(e for e in done["evidence"] if e["item"] == x["item"])} for x in shown[n]] if done else shown[n]
            open_pieces = len([x for x in pieces if x["reference"] is None])
            why = ([] if now[n] else ["withdrawn: it needs a new decision"] if n in gone else ["the founder said no: the specification stays as it is"] if said is False
                   else ["the decision of the founder"] if said is None else waits + ([] if done else [f"{open_pieces} of {len(pieces)} pieces of evidence" if open_pieces else "a person confirms the evidence once"]))
            parts.append({"part": n, "title": title, "in_force": now[n] is not None, "since": row(now[n].__dict__)["since"] if now[n] else None, "answer": said, "missing": why,
                          "evidence": pieces, "evidence_seen": self._seen(pieces), "evidence_confirmed_by": done and done["person_name"],
                          "evidence_confirmed_at": row(done)["created_at"] if done else None})
        ours = self._one_of_us(p, d)
        return {
            "parts": parts, "people": people, "statements": {k.lower(): v for k, v in STATEMENTS.items()},
            "decision": None if d is None else {
                **{k: row(d)[k] for k in ("seq", "document_sha256", "decision_sha256", "person_name", "created_at", "l00_actor", "l06_actor")},
                "withdrawn": None in gone, "reviews": [
                    {"role": k, "person_name": r and r["person_name"], "result": r and r["result"], "remarks": r and r["remarks"], "at": row(r)["created_at"] if r else None}
                    for k, r in reviews.items()]},
            "history": [{k: row(r)[k] for k in ("seq", "kind", "person_name", "created_at", "review_role", "result", "part", "remarks", "document_sha256", "parts")} for r in rows],
            "may_decide": is_platform_admin(p), "may_review": [k for k in ("L00", "L06") if open_ and d and d[f"{k.lower()}_actor"] == p.actor_id],
            "may_confirm_evidence": open_ and ours, "may_withdraw": open_ and ours}

    # ---- the people -------------------------------------------------------------------------------------------------------------------
    def decide(self, p: Principal, *, document_sha256: str, parts: dict[int, bool], l00_actor: str, l06_actor: str, person_name: str, accept: bool) -> dict[str, Any]:
        """The founder's decision. It ends the one before it; alone it opens nothing."""
        self._ours(p)
        if not is_platform_admin(p):
            raise ClientError(403, "PLATFORM_ADMIN_REQUIRED", "the founder decides this, signed in as Super Admin")
        self._add(p, "DECISION", self._said(person_name, accept), "DECISION", document_sha256=document_sha256, parts=json.dumps({str(k): v for k, v in parts.items()}, sort_keys=True),
                  l00_actor=l00_actor.strip(), l06_actor=l06_actor.strip())
        return self.view(p)

    def review(self, p: Principal, *, role: str, decision_seq: int, decision_sha256: str, document_sha256: str, result: str, remarks: str, person_name: str,
               accept: bool) -> dict[str, Any]:
        """The recorded review of the named person: exactly the decision that was shown, and the file that person read."""
        self._ours(p)
        self._add(p, "REVIEW", self._said(person_name, accept), role, review_role=role, decision_seq=decision_seq, decision_sha256=decision_sha256,
                  document_sha256=document_sha256, result=result, remarks=remarks.strip())
        return self.view(p)

    def _newest_for(self, p: Principal) -> dict[str, Any]:
        self._ours(p)
        with self.db.scoped(operator_tenant()) as conn:
            d = self._newest(conn)
        if not self._one_of_us(p, d):
            raise ClientError(403, "FORBIDDEN", "this is for a Super Admin and the two reviewers")
        if d is None:
            raise ClientError(409, "AMENDMENT_OTHER_DECISION", "the founder has not decided yet")
        return {"decision_seq": d["seq"], "decision_sha256": d["decision_sha256"], "document_sha256": d["document_sha256"]}

    @staticmethod
    def _seen(pieces: list[dict[str, Any]]) -> str:
        return E.digest([[x["item"], x["reference"], x["digest"]] for x in pieces])

    def confirm_evidence(self, p: Principal, *, part: int, seen: str, added: dict[str, str], person_name: str, accept: bool) -> dict[str, Any]:
        """One confirmation for the whole part. The server reads every piece again; ``added``: where a piece outside the software is, for pieces that stay open."""
        d, name = self._newest_for(p), self._said(person_name, accept)
        with self.db.scoped(operator_tenant()) as conn:
            claim(conn, operator_tenant(), platform=True)
            pieces = E.found(conn)[part]
        if self._seen(pieces) != seen:
            raise ClientError(409, "AMENDMENT_EVIDENCE_CHANGED", "the evidence changed since this page was opened; load it again")
        for x in pieces:
            if x["reference"] is None and x["by_person"] and len((added.get(x["item"]) or "").strip()) >= 3:
                x |= {"source": "person", "reference": added[x["item"]].strip()[:500], "digest": E.digest(added[x["item"]].strip())}
        if any(x["reference"] is None for x in pieces):
            raise ClientError(409, "AMENDMENT_EVIDENCE", REFUSED["AMENDMENT_EVIDENCE"])
        self._add(p, "EVIDENCE", name, "EVIDENCE", **d, part=part, evidence=json.dumps(
            [{"item": x["item"], "source": x["source"], "reference": x["reference"], "digest": x["digest"], "simulated": False} for x in pieces], ensure_ascii=False))
        return self.view(p)

    def withdraw(self, p: Principal, *, part: int | None, reason: str, person_name: str) -> dict[str, Any]:
        """At once. Possible in every session: it only takes away."""
        d = self._newest_for(p)
        self._add(p, "WITHDRAWN", " ".join(person_name.split()), "WITHDRAWN", **d, part=part, remarks=reason.strip())
        return self.view(p)


__all__ = ["Acceptance", "Amendments", "BUDGETS", "FINANCIAL", "PARTS", "PUBLISHING", "RELEASE_APPROVAL", "RELEASE_REVIEW", "ROLES", "STATEMENTS", "accepted"]
