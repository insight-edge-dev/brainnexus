"""An approved prompt version for a share of the pieces of ONE brand (Mission 45, O54/A54/T072; PROPOSED).

* The **share** is stated when the trial starts and never changes. A release that has a trial is not used for anything else.
* The **group** of a piece is worked out from the trial and the piece, by this code and again by the database, before its first
  call. Nobody picks it and it never changes; a new version of the same piece stays in the group.
* Both groups are **recorded** with the version and the model.
* It can be **stopped** at any time: from the next call on the version before is used again, for every piece.
* It is **held by itself** (TR06-04) as soon as the result is "worse": more than chance explains, with enough decided pieces in both
  groups. The record keeps the figures it rests on. Only a person resumes or stops it; after that it is held again only when as many
  new pieces as the rule asks for were decided and the result is still worse.
* The **result** is worked out from what people decided about the pieces. It is only a proposal: another person accepts it, and
  only then the version is used for all pieces of the brand.

Practice pieces (no model wrote them) run through the same steps and never carry a proposal.
"""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from statistics import NormalDist
from typing import Any

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError

from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import ClientError, is_platform_admin, require_whole_brand, row
from brain_nexus.core.separation import is_same_person
from brain_nexus.core.taxonomy import audit_event, uuid_or_422
from brain_nexus.memory.learning_center import APPROVER_ROLES

FEWEST = 10  # decided pieces per group before anything is said
CERTAINTY = 0.95
SHARE = (5, 50)
HOLDER = "system:prompt-trial"  # who holds; the database lets only the system hold and only people do the rest
_ROOT = re.compile(r"content-(?:regen|edit):(?:pr|ar)-([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}):")


def arm(trial_id: str, piece_id: str, share: int) -> str:
    """The same rule as the trigger of ``prompt_trial_pieces``."""
    return "new" if int(hashlib.sha256(f"{trial_id}:{piece_id}".encode()).hexdigest()[:7], 16) % 100 < share else "before"


def piece_of(conn: Any, run_id: str) -> str | None:
    """The first run of the piece this run belongs to; None: not a stored run, so there is nothing to assign."""
    try:
        rid = str(uuid.UUID(str(run_id)))
    except ValueError:
        return None
    key = conn.execute(text("SELECT idempotency_key FROM brain_executions WHERE execution_id = CAST(:e AS uuid)"), {"e": rid}).scalar()
    if key is None:
        return None
    m = _ROOT.search(key)
    return m[1] if m else rid


def states(conn: Any, execution_ids: list[str]) -> dict[str, dict[str, Any]]:
    """The trial of each release that has one: ``running`` | ``held`` | ``stopped`` | ``proposed`` | ``accepted`` | ``declined``."""
    if not execution_ids:
        return {}
    rows = conn.execute(text("SELECT t.trial_id, t.execution_id, t.share_percent, (SELECT array_agg(v.kind ORDER BY v.created_at) FROM prompt_trial_events v WHERE"
                             " v.trial_id = t.trial_id) AS kinds FROM prompt_trials t WHERE t.execution_id = ANY(CAST(:e AS uuid[]))"), {"e": execution_ids}).mappings()
    return {str(r["execution_id"]): {"trial_id": str(r["trial_id"]), "share": r["share_percent"], "state": _state(r["kinds"])} for r in rows}


def _state(kinds: list[str] | None) -> str:
    """``kinds`` in the order they were written."""
    return "running" if not kinds or kinds[-1] == "resumed" else kinds[-1]


def assign(conn: Any, tenant: str, brand: str, trial: dict[str, Any], piece: str, versions: dict[str, str], model: str | None, rules: str,
           settings: Any = None) -> str | None:
    """Record the group of the piece before its first call; None: the trial ended or was held in this moment."""
    got = conn.execute(text("SELECT arm FROM prompt_trial_pieces WHERE trial_id = CAST(:t AS uuid) AND piece_id = CAST(:p AS uuid)"),
                       {"t": trial["trial_id"], "p": piece}).scalar()
    if got:
        return got
    if hold_if_worse(conn, settings, tenant, brand, trial["trial_id"], rules):
        return None
    a = arm(trial["trial_id"], piece, trial["share"])
    try:
        with conn.begin_nested():
            conn.execute(text("INSERT INTO prompt_trial_pieces (trial_id, piece_id, tenant_id, brand_id, arm, version_id, model_id) VALUES (CAST(:i AS uuid),"
                              " CAST(:p AS uuid), :t, :b, :a, :v, :m) ON CONFLICT (trial_id, piece_id) DO NOTHING"),
                         {"i": trial["trial_id"], "p": piece, "t": tenant, "b": brand, "a": a, "v": versions[a], "m": model})
    except IntegrityError:
        return None
    return a


def difference(ok_new: int, n_new: int, ok_before: int, n_before: int) -> tuple[float, float]:
    """The interval of the difference of two shares (Agresti and Caffo: one success and one failure added to each group)."""
    a, b = (ok_new + 1) / (n_new + 2), (ok_before + 1) / (n_before + 2)
    half = NormalDist().inv_cdf(0.5 + CERTAINTY / 2) * (a * (1 - a) / (n_new + 2) + b * (1 - b) / (n_before + 2)) ** 0.5
    return a - b - half, a - b + half


def judge(new: dict[str, int], before: dict[str, int]) -> dict[str, Any]:
    """What the decisions of people carry. ``decided`` and ``as_written`` count real pieces only."""
    out = {"needed": FEWEST, "low": None, "high": None}
    if min(new["decided"], before["decided"]) < FEWEST:
        return {**out, "state": "collecting", "may_be_proposed": False,
                "text": f"Nothing can be said yet: people have to decide about at least {FEWEST} real pieces in each group ({new['decided']} and {before['decided']} so far)."}
    low, high = difference(new["as_written"], new["decided"], before["as_written"], before["decided"])
    out |= {"low": round(low, 3), "high": round(high, 3)}
    if high < 0:
        return {**out, "state": "worse", "may_be_proposed": False, "text": "Pieces with the new version were approved as written less often. It cannot be proposed for all pieces."}
    if low > 0:
        return {**out, "state": "better", "may_be_proposed": True, "text": "Pieces with the new version were approved as written more often, by more than chance explains."}
    return {**out, "state": "no_difference", "may_be_proposed": True, "text": "No difference that chance could not explain. The new version is not shown to be better, and not shown to be worse."}


def load(conn: Any, trial_id: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """The trial and what happened to it, in order; nobody else changes it until this transaction ends."""
    i = uuid_or_422(trial_id, "trial_id")
    conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('prompt-trial:' || :i))"), {"i": str(i)})
    r = conn.execute(text("SELECT * FROM prompt_trials WHERE trial_id = :i"), {"i": i}).mappings().first()
    if r is None:
        raise ClientError(404, "NOT_FOUND", "trial not found")
    ev = conn.execute(text("SELECT kind, note, detail, actor_id, created_at FROM prompt_trial_events WHERE trial_id = :i ORDER BY created_at"), {"i": i}).mappings()
    return row(r), [row(e) for e in ev]


def groups_of(conn: Any, t: dict[str, Any], rules: str) -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]]]:
    """Each piece with what people decided about its first version, and whether its group's version really answered.
    ``rules``: the version id of the fixed rules, which a run records as ""."""
    rows = conn.execute(text(
        "SELECT g.piece_id, g.arm, g.version_id, g.model_id, g.assigned_at, e.status, a.decision,"
        " coalesce(e.result -> 'state' ->> 'selected_topic', e.objective ->> 'topic', left(e.objective ->> 'objective', 200)) AS topic,"
        " EXISTS (SELECT 1 FROM content_revisions r WHERE r.source_run_id = g.piece_id) AS changed,"
        " (SELECT array_agg(DISTINCT coalesce(c.body -> 'prompt' ->> 'release', '')) FROM run_contexts c WHERE c.execution_id = g.piece_id AND c.role_id = :r AND"
        " c.capability_id = :c) AS used, (SELECT bool_and(c.body -> 'prompt' ->> 'answered_by' = 'provider') FROM run_contexts c WHERE c.execution_id = g.piece_id"
        " AND c.role_id = :r AND c.capability_id = :c) AS real FROM prompt_trial_pieces g JOIN brain_executions e ON e.execution_id = g.piece_id LEFT JOIN approvals"
        " a ON a.approval_id = e.approval_id WHERE g.trial_id = CAST(:i AS uuid) ORDER BY g.assigned_at DESC"),
        {"i": str(t["trial_id"]), "r": t["role_id"], "c": t["capability_id"]}).mappings().all()
    groups = {k: {"pieces": 0, "practice": 0, "mixed": 0, "decided": 0, "as_written": 0, "version_id": None} for k in ("new", "before")}
    out = []
    for r in rows:
        g = groups[r["arm"]]
        g["pieces"] += 1
        g["version_id"] = r["version_id"]
        mixed = bool(r["used"]) and set(r["used"]) != {"" if r["version_id"] == rules else r["version_id"]}  # stopped or taken back on the way
        decided = r["decision"] in ("GO", "REJECTED", "REVOKED") or r["changed"]
        written = r["decision"] == "GO" and not r["changed"]
        g["practice"] += not r["real"]
        g["mixed"] += mixed
        if r["real"] and not mixed and decided:
            g["decided"] += 1
            g["as_written"] += written
        out.append({"execution_id": str(r["piece_id"]), "arm": r["arm"], "version_id": r["version_id"], "model_id": r["model_id"], "topic": r["topic"],
                    "at": row(r)["assigned_at"], "practice": not r["real"], "mixed": mixed,
                    "decision": "changed" if r["changed"] else {"GO": "approved", "REJECTED": "refused", "REVOKED": "taken_back"}.get(r["decision"] or "", "open")})
    return groups, out


def hold_if_worse(conn: Any, settings: Any, tenant: str, brand: str, trial_id: str, rules: str) -> bool:
    """Hold a running trial whose new version is clearly worse (``judge``); True: it was held now."""
    t, ev = load(conn, trial_id)
    if _state([e["kind"] for e in ev]) != "running":
        return False
    groups, _ = groups_of(conn, t, rules)
    result = judge(groups["new"], groups["before"])
    if result["state"] != "worse":
        return False
    last = next((e["detail"] for e in reversed(ev) if e["kind"] == "held"), None)
    if last and groups["new"]["decided"] < last["new"]["decided"] + FEWEST:
        return False  # a person resumed it knowing these figures: it goes on until there are enough new ones
    note = "Held by the system: pieces with the new version were approved as written less often, by more than chance explains. New pieces work with the version before."
    detail = {**groups, "result": result, "share": t["share_percent"]}
    conn.execute(text("INSERT INTO prompt_trial_events (event_id, trial_id, tenant_id, brand_id, kind, note, detail, actor_id) VALUES (:i, CAST(:x AS uuid), :t, :b,"
                      " 'held', :n, CAST(:d AS jsonb), :a)"),
                 {"i": uuid.uuid4(), "x": str(t["trial_id"]), "t": tenant, "b": brand, "n": note, "d": json.dumps(detail), "a": HOLDER})
    if settings is not None:
        audit_event(conn, settings, tenant=tenant, brand=brand, actor=HOLDER, event_type="prompt.trial_held", ref=str(t["trial_id"]),
                    detail={k: {n: groups[k][n] for n in ("decided", "as_written")} for k in groups})
    return True


def after_decision(conn: Any, settings: Any, registry: Any, tenant: str, brand: str | None, approval_id: Any) -> None:
    """A person decided about a piece: when it belongs to a running trial, the figures are looked at at once."""
    from brain_nexus.agents.central_brain.skills_prompt import registered_prompt

    t = conn.execute(text("SELECT t.trial_id, t.role_id, t.capability_id FROM brain_executions e JOIN prompt_trial_pieces g ON g.piece_id = e.execution_id JOIN prompt_trials t"
                          " ON t.trial_id = g.trial_id WHERE e.approval_id = :a AND e.tenant_id = :t AND t.brand_id = :b ORDER BY g.assigned_at DESC LIMIT 1"),
                     {"a": approval_id, "t": tenant, "b": brand}).mappings().first()
    if t:
        hold_if_worse(conn, settings, tenant, str(brand), str(t["trial_id"]), registered_prompt(registry.snapshot, t["role_id"], t["capability_id"]).version_id)


class PromptTrials:
    def __init__(self, db: Any, settings: Any, registry: Any):
        self.db, self.settings, self.registry = db, settings, registry

    # ---- reading ------------------------------------------------------------------------------------------------------------
    def list(self, p: Principal, tenant: str, brand: str) -> list[dict[str, Any]]:
        with self.db.scoped(tenant, brand) as conn:
            ids = conn.execute(text("SELECT trial_id FROM prompt_trials WHERE tenant_id = :t AND brand_id = :b ORDER BY created_at DESC LIMIT 50"),
                               {"t": tenant, "b": brand}).scalars().all()
            return [self._view(conn, p, str(i)) for i in ids]

    def _rules(self, t: dict[str, Any]) -> str:
        from brain_nexus.agents.central_brain.skills_prompt import registered_prompt

        return registered_prompt(self.registry.snapshot, t["role_id"], t["capability_id"]).version_id

    def _view(self, conn: Any, p: Principal, trial_id: str) -> dict[str, Any]:
        from brain_nexus.agents.central_brain import prompt_release as pr

        t, ev = load(conn, trial_id)
        now = _state([e["kind"] for e in ev])
        groups, pieces = groups_of(conn, t, self._rules(t))
        proposed = next((e for e in ev if e["kind"] == "proposed"), None)
        result = judge(groups["new"], groups["before"])
        return {"trial_id": str(t["trial_id"]), "execution_id": str(t["execution_id"]), "role_id": t["role_id"], "capability_id": t["capability_id"],
                "used_for": [pr.TITLES[k] for k in pr.tasks_of(t["role_id"], t["capability_id"])], "version_id": t["version_id"], "share": t["share_percent"],
                "reason": t["reason"], "started_by": t["created_by"], "started_at": t["created_at"], "state": now, "new": groups["new"], "before": groups["before"],
                "result": result, "pieces": pieces[:50],
                "events": [{"kind": e["kind"], "note": e["note"], "by": e["actor_id"], "at": e["created_at"]} for e in ev],
                "can_stop": now in ("running", "held"), "can_resume": now == "held", "can_propose": now == "stopped" and result["may_be_proposed"],
                "can_decide": now == "proposed" and proposed is not None and not is_same_person(conn, t["tenant_id"], p, proposed["actor_id"])}

    # ---- changing -----------------------------------------------------------------------------------------------------------
    def start(self, p: Principal, tenant: str, brand: str, execution_id: str, share: int, reason: str) -> dict[str, Any]:
        require_whole_brand(p)
        eid = str(uuid_or_422(execution_id, "execution_id"))
        if not SHARE[0] <= share <= SHARE[1]:
            raise ClientError(422, "VALIDATION_FAILED", f"the share is between {SHARE[0]} and {SHARE[1]} percent")
        with self.db.scoped(tenant, brand) as conn:
            r = conn.execute(text("SELECT e.result, a.decision, EXISTS (SELECT 1 FROM brain_execution_events x WHERE x.execution_id = e.execution_id AND x.kind ="
                                  " 'policy' AND x.payload ->> 'action' = :act) AS back FROM brain_executions e LEFT JOIN approvals a ON a.approval_id = e.approval_id"
                                  " WHERE e.execution_id = CAST(:e AS uuid) AND e.brand_id = :b AND e.spec_workflow_id = 'W21'"),
                             {"e": eid, "b": brand, "act": _rollback_action()}).mappings().first()
            res = (r or {}).get("result") or {}
            if r is None or res.get("kind") != "prompt_optimization":
                raise ClientError(404, "NOT_FOUND", "there is no such version of this brand")
            if r["back"] or r["decision"] not in ("PENDING", "GO"):
                raise ClientError(409, "NOT_APPROVED", "This version was refused or taken back. It cannot be tried.")
            role, cap = res["target_role_id"], res["target_capability_id"]
            conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('prompt-trials:' || :b || :r || :c))"), {"b": brand, "r": role, "c": cap})
            others = conn.execute(text("SELECT t.execution_id, (SELECT array_agg(v.kind ORDER BY v.created_at) FROM prompt_trial_events v WHERE v.trial_id = t.trial_id) AS kinds FROM"
                                       " prompt_trials t WHERE t.brand_id = :b AND t.role_id = :r AND t.capability_id = :c"), {"b": brand, "r": role, "c": cap}).all()
            if any(str(e) == eid for e, _ in others):
                raise ClientError(409, "TRIED_ALREADY", "This version had its trial. Write a new version for another one.")
            if any(_state(k) in ("running", "held", "proposed") for _, k in others):
                raise ClientError(409, "TRIAL_RUNNING", "Another version of this instruction is on trial. Stop it and decide first.")
            tid = str(uuid.uuid4())
            conn.execute(text("INSERT INTO prompt_trials (trial_id, tenant_id, brand_id, execution_id, role_id, capability_id, version_id, share_percent, reason,"
                              " created_by) VALUES (:i, :t, :b, CAST(:e AS uuid), :r, :c, :v, :s, :w, :a)"),
                         {"i": tid, "t": tenant, "b": brand, "e": eid, "r": role, "c": cap, "v": res["release"]["version_id"], "s": share, "w": reason.strip(),
                          "a": p.actor_id})
            self._audit(conn, p, tenant, brand, "prompt.trial_started", tid, {"execution_id": eid, "share": share})
            return self._view(conn, p, tid)

    def stop(self, p: Principal, tenant: str, brand: str, trial_id: str, note: str) -> dict[str, Any]:
        require_whole_brand(p)
        with self.db.scoped(tenant, brand) as conn:
            _, ev = load(conn, trial_id)
            if _state([e["kind"] for e in ev]) not in ("running", "held"):
                raise ClientError(409, "ENDED", "This trial has ended already.")
            return self._add(conn, p, tenant, brand, trial_id, "stopped", note, {})

    def resume(self, p: Principal, tenant: str, brand: str, trial_id: str, note: str) -> dict[str, Any]:
        """A person lets a held trial go on; the note says why although the figures are worse."""
        require_whole_brand(p)
        with self.db.scoped(tenant, brand) as conn:
            _, ev = load(conn, trial_id)
            if _state([e["kind"] for e in ev]) != "held":
                raise ClientError(409, "NOT_HELD", "This trial is not held.")
            return self._add(conn, p, tenant, brand, trial_id, "resumed", note, {})

    def propose(self, p: Principal, tenant: str, brand: str, trial_id: str, note: str) -> dict[str, Any]:
        require_whole_brand(p)
        with self.db.scoped(tenant, brand) as conn:
            v = self._view(conn, p, trial_id)
            if v["state"] != "stopped":
                raise ClientError(409, "NOT_STOPPED" if v["can_stop"] else "ENDED",
                                  "Stop the trial first." if v["can_stop"] else "This trial was proposed or decided already.")
            if not v["result"]["may_be_proposed"]:
                raise ClientError(409, "RESULT_DOES_NOT_CARRY", v["result"]["text"])
            return self._add(conn, p, tenant, brand, trial_id, "proposed", note, {k: v[k] for k in ("new", "before", "result", "share")})

    def decide(self, p: Principal, tenant: str, brand: str, trial_id: str, accept: bool, note: str) -> dict[str, Any]:
        if not (p.roles & APPROVER_ROLES or is_platform_admin(p)):
            raise ClientError(403, "FORBIDDEN", "deciding about a proposal needs a person who may approve")
        require_whole_brand(p)
        with self.db.scoped(tenant, brand) as conn:
            v = self._view(conn, p, trial_id)
            if v["state"] != "proposed":
                raise ClientError(409, "NO_PROPOSAL", "There is no open proposal for this trial.")
            if not v["can_decide"]:
                raise ClientError(403, "SECOND_PERSON", "Another person decides about your proposal.")
            if accept and conn.execute(text("SELECT 1 FROM brain_execution_events WHERE execution_id = CAST(:e AS uuid) AND kind = 'policy' AND payload ->>"
                                            " 'action' = :act"), {"e": v["execution_id"], "act": _rollback_action()}).first():
                raise ClientError(409, "NOT_APPROVED", "This version was taken back in the meantime. It cannot be used for all pieces.")
            return self._add(conn, p, tenant, brand, trial_id, "accepted" if accept else "declined", note, {})

    def _add(self, conn: Any, p: Principal, tenant: str, brand: str, trial_id: str, kind: str, note: str, detail: dict[str, Any]) -> dict[str, Any]:
        try:
            with conn.begin_nested():
                conn.execute(text("INSERT INTO prompt_trial_events (event_id, trial_id, tenant_id, brand_id, kind, note, detail, actor_id) VALUES (:i,"
                                  " CAST(:x AS uuid), :t, :b, :k, :n, CAST(:d AS jsonb), :a)"),
                             {"i": uuid.uuid4(), "x": trial_id, "t": tenant, "b": brand, "k": kind, "n": note.strip(), "d": json.dumps(detail), "a": p.actor_id})
        except DBAPIError as e:
            raise ClientError(409, "CHANGED_MEANWHILE", "This trial changed in the meantime. Open it again.") from e
        self._audit(conn, p, tenant, brand, f"prompt.trial_{kind}", trial_id, {})
        return self._view(conn, p, trial_id)

    def _audit(self, conn: Any, p: Principal, tenant: str, brand: str, event: str, ref: str, detail: dict[str, Any]) -> None:
        audit_event(conn, self.settings, tenant=tenant, brand=brand, actor=p.actor_id, event_type=event, ref=ref, detail=detail)


def _rollback_action() -> str:
    from brain_nexus.agents.central_brain.prompt_pipeline import ROLLBACK_ACTION

    return ROLLBACK_ACTION


__all__ = ["FEWEST", "HOLDER", "PromptTrials", "SHARE", "after_decision", "arm", "assign", "difference", "hold_if_worse", "judge", "piece_of", "states"]
