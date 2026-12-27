"""Claims two people stand behind (Mission 45; RC4 claim intake, review and challenge; UI 13).

A person enters one statement with at least two independent sources, the words of each source, and for a figure the
calculation. Code checks what code can check: the sources come from different publishers, every number of the statement is
in the words of a source or is the result of the calculation, a figure is not taken from another place than the statement names, and the
calculation is done again. Another person reads it
against the sources; a regulated statement needs a second confirmation by a third person, a country and an end date.

The statement lives as a brand memory chunk (``source_ref`` ``claim:<id>``), so the Central Brain finds it like all other
knowledge of the brand and only an approved one supports a statement in a piece. A **doubt** takes effect at once: the
claim is left out and the pieces made with it wait, until another person upholds it or it is withdrawn.
"""

from __future__ import annotations

import ast
import json
import operator
import re
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal, DivisionByZero, InvalidOperation
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import Connection, text

from brain_nexus.core.authz import Principal, is_client
from brain_nexus.core.clients import ClientError, row
from brain_nexus.core.place_names import other_place
from brain_nexus.core.redaction import secret_kinds
from brain_nexus.core.separation import SELF_APPROVAL, is_same_person, own_accounts
from brain_nexus.core.taxonomy import audit_event
from brain_nexus.memory import revocation, withdrawals
from brain_nexus.memory.embeddings import sha256
from brain_nexus.memory.intelligence import EDITOR_ROLE, MemoryIntelligence

CHECKS = ("sources_opened", "words_support_it", "figures_correct")
MAX_REGULATED_DAYS = 366
_NUMBER = re.compile(r"(?<![\w.])\d[\d,]*(?:\.\d+)?")
_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv}


def numbers(s: str) -> set[Decimal]:
    return {Decimal(x.replace(",", "")) for x in _NUMBER.findall(s)}


def calculate(expression: str) -> Decimal:
    """The four basic operations and brackets, on written numbers only."""
    def go(n: ast.AST) -> Decimal:
        if isinstance(n, ast.Expression):
            return go(n.body)
        if isinstance(n, ast.Constant) and type(n.value) in (int, float):
            return Decimal(str(n.value))
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.USub):
            return -go(n.operand)
        if isinstance(n, ast.BinOp) and type(n.op) in _OPS:
            return _OPS[type(n.op)](go(n.left), go(n.right))
        raise ValueError
    try:
        return go(ast.parse(expression.replace(",", "").strip(), mode="eval"))
    except (ValueError, SyntaxError, DivisionByZero, InvalidOperation, ZeroDivisionError, RecursionError):
        raise ClientError(422, "CALCULATION_UNREADABLE", "write the calculation with numbers, + - * / and brackets only") from None


def publisher(source: dict[str, Any]) -> str:
    """Who stands behind a source: the site of its address, else its name."""
    host = (urlsplit(source.get("url") or "").hostname or "").lower().removeprefix("www.")
    return host or re.sub(r"\W+", " ", source["title"].lower()).strip()


def check(body: dict[str, Any], now: datetime) -> None:
    """What code can check before a person reads it. Raises with the reason in plain words."""
    said, sources, calc = body["statement"], body["sources"], body.get("calculation")
    if len({publisher(s) for s in sources}) < 2:
        raise ClientError(422, "SOURCES_NOT_INDEPENDENT", "name at least two sources from different publishers")
    kinds = sorted({k for t in (said, *(s["quote"] for s in sources)) for k in secret_kinds(t)})
    if kinds:
        raise ClientError(422, "SECRET_REFUSED", "the text looks like it contains a credential; it was not stored", {"kinds": kinds})
    from brain_nexus.sandbox.intelligence_collect import instruction_like_text

    if any(instruction_like_text(t) for t in (said, *(s["quote"] for s in sources))):
        raise ClientError(422, "INSTRUCTION_LIKE", "the text reads like an instruction to the AI, not like a statement; it was not stored")
    known = set().union(*(numbers(s["quote"]) for s in sources))
    if calc:
        given = Decimal(str(calc["result"]))
        exact = calculate(calc["expression"])
        if abs(exact - given) > Decimal(1).scaleb(given.as_tuple().exponent) / 2:
            raise ClientError(422, "CALCULATION_WRONG", f"the calculation gives {exact.normalize():f}, not {given.normalize():f}")
        loose = numbers(calc["expression"]) - known - {Decimal(100), Decimal(12), Decimal(1), Decimal(365)}
        if loose:
            raise ClientError(422, "NUMBER_WITHOUT_SOURCE", "no source mentions these numbers of the calculation: "
                              + ", ".join(f"{n:f}" for n in sorted(loose)))
        known.add(given)
    missing = numbers(said) - known
    if missing:
        raise ClientError(422, "NUMBER_WITHOUT_SOURCE", "no source mentions these numbers, and the calculation does not give them: "
                          + ", ".join(f"{n:f}" for n in sorted(missing)))
    if numbers(said) and (other := other_place(said, [f"{s['title']}. {s['quote']}" for s in sources])):
        raise ClientError(422, "PLACE_WITHOUT_SOURCE", f"the statement gives a figure for {', '.join(other[0])}, but the sources speak about "
                          f"{', '.join(other[1])}")
    if body["kind"] == "number" and not numbers(said):
        raise ClientError(422, "NO_NUMBER", "a figure needs a number in the statement")
    end = body.get("expires_at")
    if end is not None and end <= now:
        raise ClientError(422, "VALIDATION_FAILED", "the end date must be in the future")
    if body["kind"] == "regulated":
        if not body.get("jurisdiction") or end is None:
            raise ClientError(422, "BOUNDS_REQUIRED", "a regulated statement needs the country it holds for and an end date")
        if end > now + timedelta(days=MAX_REGULATED_DAYS):
            raise ClientError(422, "BOUNDS_REQUIRED", "a regulated statement is checked again after one year at the latest")


def state(kind: str, decisions: list[dict[str, Any]], expires_at: datetime | None, now: datetime) -> str:
    """Where a claim stands. ``decisions`` oldest first."""
    names = [d["decision"] for d in decisions]
    for end in ("withdrawn", "rejected"):
        if end in names:
            return end
    if next((n for n in reversed(names) if n in ("challenged", "upheld")), None) == "challenged":
        return "challenged"
    if expires_at is not None and expires_at <= now:
        return "expired"
    if "supported" not in names:
        return "waiting_for_review"
    return "waiting_for_second_review" if kind == "regulated" and "expert_confirmed" not in names else "in_use"


def options(now_state: str, p: Principal, author: str, decisions: list[dict[str, Any]], own: frozenset[str] | None = None) -> list[str]:
    """What this person may do with the claim now (the same rules as ``decide``; the database checks them once more).
    ``own``: the accounts among the author and the deciders that are this person."""
    own = frozenset({p.actor_id}) if own is None else own
    if not p.human or is_client(p) or now_state in ("withdrawn", "rejected"):
        return []
    who = {d["decision"]: d["actor_id"] for d in decisions}
    mine, editor = author in own, EDITOR_ROLE in p.roles
    out = []
    if editor and not mine:
        if now_state == "waiting_for_review":
            out += ["supported", "rejected"]
        if now_state == "waiting_for_second_review" and who.get("supported") not in own:
            out += ["expert_confirmed", "rejected"]
        if now_state == "challenged" and who.get("challenged") not in own:
            out.append("upheld")
    if now_state == "in_use":
        out.append("challenged")
    if editor and now_state not in ("waiting_for_review", "waiting_for_second_review"):
        out.append("withdrawn")
    return out


@dataclass
class Claims:
    db: Any
    settings: Any

    def _memory(self) -> MemoryIntelligence:
        return MemoryIntelligence(self.db, self.settings)

    def submit(self, p: Principal, brand_id: str, body: dict[str, Any]) -> dict[str, Any]:
        if not p.human or is_client(p):
            raise ClientError(403, "HUMAN_REQUIRED", "a claim is entered by a person of the team")
        now = datetime.now(timezone.utc)
        said = re.sub(r"\s+", " ", body["statement"]).strip()
        body = {**body, "statement": said}
        check(body, now)
        cid, end = uuid.uuid4(), body.get("expires_at")
        topic = body.get("topic")
        tags: tuple[str, ...] = ("claim",)
        if topic:
            from brain_nexus.scenarios.inprocess import memory_tags

            tags += tuple(memory_tags(topic))
        res = self._memory().ingest(p, brand_id, said, source_kind="manual", source_ref=f"claim:{cid}", origin="human",
                                    domain="general" if body["kind"] == "fact" else "financial", require_review=True, tags=tags,
                                    ttl_s=int((end - now).total_seconds()) or 1 if end else None)
        if res.tombstoned:
            raise ClientError(409, "WITHDRAWN_BEFORE", "this statement was withdrawn before; somebody else must release it first")
        with self.db.scoped(p.scope.tenant_id, brand_id) as conn:
            if res.chunk_ids:
                chunk = res.chunk_ids[0]
            else:  # the same words are stored already: only a claim that never got its record is taken up again
                chunk = uuid.UUID(res.duplicates[0]["duplicate_of"])
                ref, author = conn.execute(text("SELECT source_ref, actor_id FROM memory_chunks WHERE chunk_id = :c"), {"c": chunk}).one()
                if (not ref.startswith("claim:") or author != p.actor_id or conn.execute(text(
                        "SELECT 1 FROM brand_claims WHERE chunk_id = :c"), {"c": chunk}).first() is not None):
                    raise ClientError(409, "ALREADY_KNOWN", "the brand already knows this statement")
                cid = uuid.UUID(ref.split(":", 1)[1])
            conn.execute(text(
                "INSERT INTO brand_claims (claim_id, tenant_id, brand_id, statement, statement_sha256, kind, topic, jurisdiction,"
                " sources, calculation, expires_at, chunk_id, submitted_by) VALUES (:i, :t, :b, :s, :h, :k, :to, :j,"
                " CAST(:so AS jsonb), CAST(:ca AS jsonb), :e, :c, :a)"),
                {"i": cid, "t": p.scope.tenant_id, "b": brand_id, "s": said, "h": sha256(said), "k": body["kind"], "to": topic,
                 "j": body.get("jurisdiction"), "so": json.dumps(body["sources"], default=str),
                 "ca": json.dumps(body["calculation"], default=str) if body.get("calculation") else None, "e": end, "c": chunk,
                 "a": p.actor_id})
            audit_event(conn, self.settings, tenant=p.scope.tenant_id, brand=brand_id, actor=p.actor_id,
                        event_type="claim.submitted", ref=str(cid), detail={"claim_id": str(cid), "kind": body["kind"],
                                                                            "sources": len(body["sources"]), "chunk_id": str(chunk)})
            return self._read(conn, p, brand_id, cid)

    def decide(self, p: Principal, brand_id: str, claim_id: uuid.UUID, decision: str, note: str,
               checked: list[str]) -> dict[str, Any]:
        entries: list[dict[str, Any]] = []
        with self.db.scoped(p.scope.tenant_id, brand_id) as conn:
            c = self._read(conn, p, brand_id, claim_id)
            if decision not in c["options"]:
                raise self._refusal(c, p, decision, own_accounts(conn, p.scope.tenant_id, p, [c["submitted_by"], *(d["actor_id"] for d in c["decisions"])]))
            step_before = {"expert_confirmed": "supported", "rejected": "supported", "upheld": "challenged"}.get(decision)
            others = [d["actor_id"] for d in c["decisions"] if d["decision"] == step_before]
            if decision in ("supported", "expert_confirmed", "rejected", "upheld") and is_same_person(
                    conn, p.scope.tenant_id, p, c["submitted_by"], *others):  # also under a second account of the same sign-in
                raise ClientError(403, SELF_APPROVAL, "this step needs another person, not another account of the same one")
            if decision in ("supported", "expert_confirmed") and set(checked) != set(CHECKS):
                raise ClientError(422, "CHECKS_REQUIRED", "confirm that you opened the sources, that their words support the statement and"
                                  " that the figures are correct")
            conn.execute(text(
                "INSERT INTO brand_claim_decisions (decision_id, claim_id, tenant_id, brand_id, decision, actor_id, note, checked)"
                " VALUES (:i, :c, :t, :b, :d, :a, :n, CAST(:k AS jsonb))"),
                {"i": uuid.uuid4(), "c": claim_id, "t": p.scope.tenant_id, "b": brand_id, "d": decision, "a": p.actor_id,
                 "n": note.strip(), "k": json.dumps(sorted(checked))})
            chunk = uuid.UUID(c["chunk_id"])
            held = 0
            if decision == "rejected" or decision == ("expert_confirmed" if c["kind"] == "regulated" else "supported"):
                self._memory().review_in(conn, p, brand_id, chunk, "REJECTED" if decision == "rejected" else "APPROVED", note)
            elif decision == "challenged":
                entries.append(revocation.record(
                    conn, tenant_id=p.scope.tenant_id, brand_id=brand_id, kind="claim_challenge", subject_id=str(chunk),
                    content_sha256=None, source_event="claim.challenged", reason=note, actor_id=p.actor_id))
                held = len(revocation.sweep_conn(conn, p.scope.tenant_id, brand_id, entries))
            elif decision == "upheld":
                entries += [revocation.lift(conn, self.settings, tenant_id=p.scope.tenant_id, brand_id=brand_id, tombstone=t,
                                            actor_id=p.actor_id, note=note)
                            for t in revocation.active(conn, brand_id, kind="claim_challenge", subject_id=str(chunk))]
            elif decision == "withdrawn":
                entries += self._memory().revoke_in(conn, p, brand_id, chunk, note)[1]
            audit_event(conn, self.settings, tenant=p.scope.tenant_id, brand=brand_id, actor=p.actor_id,
                        event_type=f"claim.{decision}", ref=str(claim_id), detail={"claim_id": str(claim_id), "holds": held})
            out = self._read(conn, p, brand_id, claim_id)
        withdrawals.publish(self.settings, entries)
        return out

    @staticmethod
    def _refusal(c: dict[str, Any], p: Principal, decision: str, own: frozenset[str]) -> ClientError:
        if not p.human or is_client(p):
            return ClientError(403, "HUMAN_REQUIRED", "a claim is decided by a person of the team")
        if decision != "challenged" and EDITOR_ROLE not in p.roles:
            return ClientError(403, "FORBIDDEN", "deciding about a claim needs the brand editor role")
        if decision in ("supported", "expert_confirmed", "rejected", "upheld") and c["submitted_by"] in own:
            return ClientError(403, SELF_APPROVAL, "the author of a claim cannot decide about it")
        before = {"expert_confirmed": "supported", "upheld": "challenged",
                  **({"rejected": "supported"} if c["state"] == "waiting_for_second_review" else {})}.get(decision)
        if before and any(d["decision"] == before and d["actor_id"] in own for d in c["decisions"]):
            return ClientError(403, SELF_APPROVAL, "this step needs another person than the one before")
        return ClientError(409, "INVALID_STATE", "this is not possible in the present state of the claim")

    def _read(self, conn: Connection, p: Principal, brand_id: str, claim_id: uuid.UUID) -> dict[str, Any]:
        found = self._rows(conn, p, brand_id, "AND c.claim_id = :i", {"i": claim_id})
        if not found:
            raise ClientError(404, "NOT_FOUND", "claim not found")
        return found[0]

    def _rows(self, conn: Connection, p: Principal, brand_id: str, where: str, params: dict[str, Any]) -> list[dict[str, Any]]:
        now = datetime.now(timezone.utc)
        out = []
        for c in conn.execute(text(
                "SELECT c.*, (SELECT count(DISTINCT k.execution_id) FROM knowledge_references k WHERE k.brand_id = c.brand_id AND"
                " k.item_id = c.chunk_id::text AND k.usage IN ('provided', 'cited')) AS used_by,"
                " (SELECT count(DISTINCT h.artifact_id) FROM derived_artifact_holds h JOIN revocation_tombstones t ON t.tombstone_id ="
                " h.tombstone_id WHERE h.brand_id = c.brand_id AND h.artifact_kind = 'brain_execution' AND t.subject_id = c.chunk_id::text"
                " AND NOT EXISTS (SELECT 1 FROM revocation_reinstatements r WHERE r.tombstone_id = t.tombstone_id)) AS waiting"
                f" FROM brand_claims c WHERE c.brand_id = :b {where} ORDER BY c.submitted_at DESC, c.claim_id LIMIT 200"),
                {"b": brand_id, **params}).mappings().all():
            ds = [row(d) for d in conn.execute(text(
                "SELECT decision, actor_id, note, checked, decided_at FROM brand_claim_decisions WHERE claim_id = :i"
                " ORDER BY decided_at, decision_id"), {"i": c["claim_id"]}).mappings()]
            s = state(c["kind"], ds, c["expires_at"], now)
            out.append({**{k: v for k, v in row(c).items() if k not in ("tenant_id", "statement_sha256")}, "state": s,
                        "decisions": ds})
        own = own_accounts(conn, p.scope.tenant_id, p, {x for c in out for x in (c["submitted_by"], *(d["actor_id"] for d in c["decisions"]))})
        return [{**c, "options": options(c["state"], p, c["submitted_by"], c["decisions"], own)} for c in out]

    def list(self, p: Principal, brand_id: str) -> list[dict[str, Any]]:
        with self.db.scoped(p.scope.tenant_id, brand_id) as conn:
            return self._rows(conn, p, brand_id, "", {})


__all__ = ["CHECKS", "Claims", "calculate", "check", "numbers", "options", "publisher", "state"]
