"""The owner decision register (Mission 44; beyond RC4; sandbox, pre-T00). Migration 0052.

``owner_decisions.json`` lists what the owner has to decide, prepared by AI in plain words; the 29 open RC4 placements keep
their ids in ``refs``. A named human platform administrator records a decision with a note. Rows are append-only and
audited. **A recorded decision has no effect of its own:** it activates no provider, spends nothing, approves no content and
passes no gate; whoever carries it out still uses the guarded way for it. The development test is listed but cannot be
decided here: the owner types it in a terminal.

``inherited_decisions.json`` (Mission 45, V4C30) lists every decision taken over from the earlier parts of the specification by its
number only: the repository is public, the text stands in the private specification. A person is named and a decision recorded in the
same register. Nobody is named in advance: without a row it says so. ``fixed``: the specification itself settled it.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from functools import cache
from pathlib import Path
from typing import Any

from sqlalchemy import Connection, text
from sqlalchemy.exc import IntegrityError

from brain_nexus.config.settings import Settings
from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import ClientError, claim, operator_tenant, require_platform_admin, row
from brain_nexus.core.redaction import secret_kinds
from brain_nexus.core.taxonomy import audit_event
from brain_nexus.infra.db import Database

FILE = Path(__file__).with_name("owner_decisions.json")
INHERITED = Path(__file__).with_name("inherited_decisions.json")
WORDING = ("title", "question", "recommendation", "effect", "where", "refs")
OUTCOMES = ("recommendation", "other", "later")
COLS = "decision_id, item_id, item_sha256, outcome, note, person_name, decided_by, replaces, decided_at"


@cache
def register() -> dict[str, Any]:
    d = json.loads(FILE.read_text(encoding="utf-8"))
    for i in d["items"]:
        i["item_sha256"] = hashlib.sha256(json.dumps({k: i[k] for k in WORDING}, sort_keys=True, ensure_ascii=False)
                                          .encode()).hexdigest()
    return d


@cache
def inherited() -> dict[str, dict[str, Any]]:
    """By number, in the order of the specification."""
    d = json.loads(INHERITED.read_text(encoding="utf-8"))
    return {i["id"]: {"item_id": i["id"], "set": i["set"], "fixed": i["fixed"], "role": d["role"], "title": i["id"], "refs": ["V4C30", "T49"],
                      "recordable": not i["fixed"], "item_sha256": hashlib.sha256(json.dumps(i, sort_keys=True).encode()).hexdigest()}
            for i in d["items"]}


def item(item_id: str) -> dict[str, Any]:
    for i in (*register()["items"], *inherited().values()):
        if i["item_id"] == item_id:
            return i
    raise ClientError(404, "NOT_FOUND", "this decision is not on the list")


class OwnerDecisions:
    def __init__(self, db: Database, settings: Settings) -> None:
        self.db, self.settings = db, settings

    @staticmethod
    def _rows(conn: Connection, item_id: str | None = None) -> list[dict[str, Any]]:
        q = f"SELECT {COLS} FROM owner_decisions WHERE tenant_id=:t" + (" AND item_id=:i" if item_id else "")
        return [row(r) for r in conn.execute(text(q + " ORDER BY seq DESC"),
                                             {"t": operator_tenant(), "i": item_id}).mappings()]

    @staticmethod
    def _view(i: dict[str, Any], rows: list[dict[str, Any]]) -> dict[str, Any]:
        mine = [{**{k: r[k] for k in r if k not in ("item_id", "item_sha256")},
                 "same_wording": r["item_sha256"] == i["item_sha256"]} for r in rows if r["item_id"] == i["item_id"]]
        return {**i, "decision": mine[0] if mine else None, "earlier": mine[1:]}

    def list(self, p: Principal) -> dict[str, Any]:
        require_platform_admin(p)
        with self.db.scoped(operator_tenant()) as conn:
            claim(conn, operator_tenant(), platform=True)
            rows = self._rows(conn)
        items = [self._view(i, rows) for i in register()["items"]]
        # "Decide later" is recorded, but the question stays open. So does what is typed in a terminal only: no decision of it comes here.
        done = sum(1 for i in items if i["decision"] and i["decision"]["outcome"] != "later")
        return {"groups": register()["groups"], "items": items, "open": len(items) - done, "decided": done}

    @staticmethod
    def _taken_over(i: dict[str, Any], rows: list[dict[str, Any]]) -> dict[str, Any]:
        """Who answers for it and since when: "later" names a person and decides nothing yet."""
        v = OwnerDecisions._view(i, rows)
        d = v["decision"]
        decided = d is not None and d["outcome"] != "later"
        return {**{k: v[k] for k in ("item_id", "set", "role", "item_sha256", "decision", "earlier", "recordable")},
                "state": "fixed" if i["fixed"] else "decided" if decided else "open",
                "owner_name": d["person_name"] if d else None, "named_at": d["decided_at"] if d else None,
                "decided_at": d["decided_at"] if d and decided else None}

    def list_inherited(self, p: Principal) -> dict[str, Any]:
        require_platform_admin(p)
        with self.db.scoped(operator_tenant()) as conn:
            claim(conn, operator_tenant(), platform=True)
            rows = self._rows(conn)
        items = [self._taken_over(i, rows) for i in inherited().values()]
        return {"items": items, "total": len(items), "open": sum(i["state"] == "open" for i in items),
                "not_named": sum(i["state"] == "open" and i["owner_name"] is None for i in items)}

    def record(self, p: Principal, item_id: str, *, outcome: str, note: str, person_name: str, item_sha256: str,
               replaces: str | None) -> dict[str, Any]:
        require_platform_admin(p)
        i = item(item_id)
        if not i["recordable"]:
            raise ClientError(409, "DECIDED_ELSEWHERE", "the specification settled this one" if i.get("fixed") else
                              "this decision is typed in a terminal and cannot be given here")
        if i["item_sha256"] != item_sha256:
            raise ClientError(409, "WORDING_CHANGED", "the text of this question changed; read it again before deciding")
        note, person_name = " ".join(note.split()), " ".join(person_name.split())
        if len(note) < 3 or len(person_name) < 3:
            raise ClientError(422, "VALIDATION_FAILED", "a name and a note of at least 3 characters are needed")
        if secret_kinds(note) or secret_kinds(person_name):
            raise ClientError(422, "SECRET_REFUSED", "the text looks like a password or a key; do not write one here")
        new = str(uuid.uuid4())
        try:
            with self.db.scoped(operator_tenant()) as conn:
                claim(conn, operator_tenant(), platform=True)
                now = self._rows(conn, item_id)
                if (now[0]["decision_id"] if now else None) != replaces:
                    raise ClientError(409, "VERSION_CONFLICT", "someone recorded a decision since you opened this page")
                conn.execute(text(
                    "INSERT INTO owner_decisions (decision_id, tenant_id, item_id, item_sha256, outcome, note, person_name,"
                    " decided_by, replaces) VALUES (CAST(:d AS uuid), :t, :i, :s, :o, :n, :pn, :by, CAST(:r AS uuid))"),
                    {"d": new, "t": operator_tenant(), "i": item_id, "s": item_sha256, "o": outcome, "n": note,
                     "pn": person_name, "by": p.actor_id, "r": replaces})
                audit_event(conn, self.settings, tenant=operator_tenant(), actor=p.actor_id,
                            event_type="owner_decision.recorded", ref=new,
                            detail={"item_id": item_id, "item_sha256": item_sha256, "outcome": outcome,
                                    "refs": i["refs"], "replaces": replaces, "effect": "NONE"})
                rows = self._rows(conn, item_id)
                return self._taken_over(i, rows) if item_id in inherited() else self._view(i, rows)
        except IntegrityError as e:  # two people in the same moment: the unique index lets one through
            raise ClientError(409, "VERSION_CONFLICT", "someone recorded a decision since you opened this page") from e


__all__ = ["OUTCOMES", "OwnerDecisions", "inherited", "item", "register"]
