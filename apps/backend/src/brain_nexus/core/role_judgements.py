"""What a named person says about each of the 65 roles (Mission 45, TR08-04). Migration 0102.

The two examples of a role come from ``agents.central_brain.role_examples``. A person who made neither the role nor the examples reads
them and says whether the good one is right, whether the bad one is wrong and whether the role does what it should. A human platform
administrator records that, with the person's name and the place where their own words are kept.

* **Empty until a person speaks.** Nothing here writes a judgement by itself, and nobody may call one independent that is not.
* A judgement counts for exactly the wording it was given for. Rows are append-only and audited; a new one names the one before it.
* **It switches nothing on.** No role starts, no approval is given and no gate is passed by it. It can only take away: examples a person
  does not agree with are no longer shown to a model.
* What the team says about the daily work of a role is feedback, not a judgement: ``core.role_evaluations``.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

from sqlalchemy import Connection, text
from sqlalchemy.exc import IntegrityError

from brain_nexus.agents.central_brain.role_examples import EXAMPLES, INVENTED, digest
from brain_nexus.config.settings import Settings
from brain_nexus.core.authz import Principal
from brain_nexus.core.client_read import is_reader
from brain_nexus.core.clients import ClientError, claim, is_platform_admin, operator_tenant, require_platform_admin, row
from brain_nexus.core.redaction import secret_kinds
from brain_nexus.core.taxonomy import audit_event
from brain_nexus.infra.db import Database

VERDICTS = {"fits": "The role does what it should", "with_changes": "The role fits after a change", "does_not_fit": "The role does not fit"}
COLS = ("judgement_id, role_id, example_sha256, good_is_right, bad_is_wrong, verdict, finding, person_name, evidence_ref, recorded_by, replaces,"
        " recorded_at")
FOR_THE_TEAM = ("verdict", "good_is_right", "bad_is_wrong", "recorded_at")  # who said it and what exactly: for the platform only


def _rows(conn: Connection, role_id: str | None = None) -> list[dict[str, Any]]:
    q = f"SELECT {COLS} FROM role_judgements WHERE tenant_id = :t" + (" AND role_id = :r" if role_id else "") + " ORDER BY seq DESC"
    return [row(r) for r in conn.execute(text(q), {"t": operator_tenant(), "r": role_id}).mappings()]


def view(db: Database, p: Principal, tenant: str | None = None, brand: str | None = None) -> dict[str, Any]:
    """Both examples of every role, and what a person said about them. ``judged`` counts only judgements about the present wording."""
    from brain_nexus.core import role_evaluations

    platform = is_platform_admin(p) or is_reader(p)  # only a platform administrator gets the reading view of a client
    given = role_evaluations.of_roles(db, tenant, brand)
    with db.scoped(operator_tenant()) as conn:
        claim(conn, operator_tenant())
        rows = _rows(conn)
    roles = []
    for role_id, (good, bad) in EXAMPLES.items():
        sha = digest(role_id)
        said = [{**{k: v if platform or k in FOR_THE_TEAM else None for k, v in r.items() if k not in ("role_id", "example_sha256")},
                 "verdict_text": VERDICTS[r["verdict"]], "same_wording": r["example_sha256"] == sha} for r in rows if r["role_id"] == role_id]
        roles.append({"role_id": role_id, "example_sha256": sha, "good": good._asdict(), "bad": bad._asdict(),
                      "judgement": said[0] if said else None, "earlier": said[1:], **role_evaluations.summary(given.get(role_id, []), sha, platform)})
    return {"note": INVENTED, "roles": roles, "judged": sum(1 for r in roles if r["judgement"] and r["judgement"]["same_wording"]),
            "may_record": platform and p.human, "may_evaluate": role_evaluations.scopes(p),
            "verdicts": [{"key": k, "label": v} for k, v in VERDICTS.items()]}


_STEP: ContextVar[dict[str, frozenset[str]] | None] = ContextVar("role_judgements_of_this_step", default=None)


@contextmanager
def one_step() -> Iterator[None]:
    """One step of a run asks once and hands the answer on: its record and its model then speak of the same judgements. The next step
    asks again, because a judgement may have been recorded in another program meanwhile."""
    token = _STEP.set({})
    try:
        yield
    finally:
        _STEP.reset(token)


def withheld(db: Database) -> frozenset[str]:
    """Roles whose examples a person did not agree with, in their present wording: no model reads them until they are written anew."""
    step = _STEP.get()
    if step is None:
        return _withheld(db)
    if "withheld" not in step:
        step["withheld"] = _withheld(db)
    return step["withheld"]


def _withheld(db: Database) -> frozenset[str]:
    with db.scoped(operator_tenant()) as conn:
        rows = conn.execute(text("SELECT DISTINCT ON (role_id) role_id, example_sha256, good_is_right AND bad_is_wrong AS agreed FROM role_judgements WHERE"
                                 " tenant_id = :t ORDER BY role_id, seq DESC"), {"t": operator_tenant()}).mappings()
        return frozenset(r["role_id"] for r in rows if not r["agreed"] and r["role_id"] in EXAMPLES and r["example_sha256"] == digest(r["role_id"]))


def record(db: Database, settings: Settings, p: Principal, role_id: str, *, example_sha256: str, good_is_right: bool, bad_is_wrong: bool, verdict: str,
           finding: str, person_name: str, evidence_ref: str, independent: bool, replaces: str | None) -> None:
    require_platform_admin(p)
    if role_id not in EXAMPLES:
        raise ClientError(404, "NOT_FOUND", "there is no such role")
    if example_sha256 != digest(role_id):
        raise ClientError(409, "WORDING_CHANGED", "the examples of this role changed; the person has to read them again")
    finding, person_name, evidence_ref = (" ".join(x.split()) for x in (finding, person_name, evidence_ref))
    if len(finding) < 10 or len(person_name) < 3 or len(evidence_ref) < 5:
        raise ClientError(422, "VALIDATION_FAILED", "a name, a finding and the place of the person's own words are needed")
    if not independent:
        raise ClientError(422, "NOT_INDEPENDENT", "only somebody who made neither the role nor its examples can judge them")
    if verdict == "fits" and not (good_is_right and bad_is_wrong):
        raise ClientError(422, "VERDICT_UNCLEAR", "a role whose examples the person does not agree with cannot fit without a change")
    if any(secret_kinds(x) for x in (finding, person_name, evidence_ref)):
        raise ClientError(422, "SECRET_REFUSED", "the text looks like a password or a key; do not write one here")
    new = str(uuid.uuid4())
    try:
        with db.scoped(operator_tenant()) as conn:
            claim(conn, operator_tenant(), platform=True)
            now = _rows(conn, role_id)
            if (now[0]["judgement_id"] if now else None) != replaces:
                raise ClientError(409, "VERSION_CONFLICT", "someone recorded a judgement since you opened this page")
            conn.execute(text(
                "INSERT INTO role_judgements (judgement_id, tenant_id, role_id, example_sha256, good_is_right, bad_is_wrong, verdict, finding, person_name,"
                " evidence_ref, independent, recorded_by, replaces) VALUES (CAST(:i AS uuid), :t, :r, :s, :g, :b, :v, :f, :n, :e, true, :by, CAST(:o AS uuid))"),
                {"i": new, "t": operator_tenant(), "r": role_id, "s": example_sha256, "g": good_is_right, "b": bad_is_wrong, "v": verdict, "f": finding,
                 "n": person_name, "e": evidence_ref, "by": p.actor_id, "o": replaces})
            audit_event(conn, settings, tenant=operator_tenant(), actor=p.actor_id, event_type="role_judgement.recorded", ref=new,
                        detail={"role_id": role_id, "example_sha256": example_sha256, "verdict": verdict, "replaces": replaces, "effect": "NONE"})
    except IntegrityError as e:  # two people in the same moment: the unique index lets one through
        raise ClientError(409, "VERSION_CONFLICT", "someone recorded a judgement since you opened this page") from e


__all__ = ["VERDICTS", "one_step", "record", "view", "withheld"]
