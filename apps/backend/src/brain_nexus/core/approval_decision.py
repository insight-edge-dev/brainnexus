"""The single deterministic approval decision function (Mission 39 lane H; sandbox, pre-T00; migration 0033).

Every path that can make content approved or publishable goes through this module; no LLM, no agent, no heuristics.

* ``decide(conn, p, row, decision, ...)`` is the ONLY writer of a ``GO`` / ``REJECTED`` decision on ``approvals``
  (called by ``SandboxService._decide_approval``, the one HTTP decision endpoint). It records an individual,
  append-only sign-off (``approval_signoffs``) bound to the approval's asset hash AND content version, and flips the
  approval to ``GO`` only when the independent-approval requirement is satisfied.
* ``publish_authorization(conn, ...)`` is the ONLY "may this be scheduled / published" check: the publish gate
  (``publishing.gate``), the W14 scheduling preflight facts (``agents.central_brain.pipeline._approval_facts``) and
  therefore scheduled Temporal fires and background workers (which reach scheduling and publication only through
  those two paths) all call it.
* ``revise_content(conn, ...)`` records a content change: content version +1, every earlier sign-off is void (bound
  to the old hash/version) and a ``GO`` falls back to ``PENDING``: a new independent approval is required.
* ``check_signer`` is the shared eligibility rule, also used by Automation Studio version approval.

Requirement (``requirement``):
* policy = effective brand ``approval_policy`` -> client ``approval_policy`` -> ``single_independent``;
  ``single_independent`` needs 1 independent signer, ``dual_independent`` needs 2 DISTINCT humans. An automated run's
  plan (``approval.min_approvers``, 1..3) can raise the count, never lower it.
* financial review: required when the content is financial/regulated (``risk_class='regulated'``, an ``L4*`` level,
  or a ``REGULATED`` property) AND (the policy is ``dual_independent`` OR the client declares ``regulated: true``).
  Then at least one signer must sign in the ``financial`` capacity (role ``financial_reviewer``). Single-policy
  approvals of non-regulated clients keep the Mission 38 behaviour (one ``sandbox_approver``; still
  ``SANDBOX_SYNTHETIC``, never valid for the ``release_human`` gate).
* publication (Mission 45): ``needs_financial`` is the one question of an approval FOR PUBLICATION and of a release by hand.
  Regulated content without a financial sign-off stays ``PENDING`` until a financial reviewer signs, whatever the client's
  settings say. A rehearsal does not ask it. ``ask_financial`` opens an older approval again that lacks this sign-off.
* human: a ``dual_independent`` or financial sign-off needs ``principal.human``. Workload identities
  (``automation_runner`` / ``agent`` roles, ``automation-runner:``/``agent:`` actor ids) are refused everywhere.

Signer independence (``forbidden_keys``): never the author, never the human who requested the run (Central Brain
``brain_executions.actor_id``, automation run ``created_by``), and never a human who already holds a live sign-off on
this content version. "Human" is ``human_key``: the IdP user (``user:<uuid>``, from the session or the actor's
membership), else ``actor:<id>``; so two sessions, two roles or two actor ids of one IdP user are one human.
"""

from __future__ import annotations

import json
import os
import uuid
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.core.authz import Principal, is_client, property_in_scope
from brain_nexus.core.contracts import format_utc
from brain_nexus.core.separation import is_self_decision

POLICY_SIGNERS = {"single_independent": 1, "dual_independent": 2}
DEFAULT_POLICY = "single_independent"
CONTENT_ROLE = "sandbox_approver"
FINANCIAL_ROLE = "financial_reviewer"
PUBLICATION_KIND = "HUMAN_PUBLICATION"  # media.media_status reads it
DECIDER_ROLES = frozenset({CONTENT_ROLE, FINANCIAL_ROLE})
WORKLOAD_ROLES = frozenset({"automation_runner", "agent"})
WORKLOAD_PREFIXES = ("automation-runner:", "agent:", "runner:", "workload:", "system:")
DEFAULT_SIGNOFF_TTL_H = 72
MAX_SIGNOFF_TTL_H = 336

# Error codes (HTTP status, code). Messages never contain identifiers beyond the approval id.
WORKLOAD_REFUSED = (403, "WORKLOAD_IDENTITY_REFUSED")
HUMAN_REQUIRED = (403, "HUMAN_APPROVER_REQUIRED")
ROLE_REQUIRED = (403, "APPROVER_ROLE_REQUIRED")
SELF = (409, "SELF_APPROVAL")
DUPLICATE = (409, "DUPLICATE_APPROVER")
EXPIRED = (409, "APPROVAL_EXPIRED")
CONTENT_CHANGED = (409, "CONTENT_CHANGED")
NOT_FINISHED = (409, "CONTENT_NOT_FINISHED")
FINANCIAL_PENDING = (409, "FINANCIAL_REVIEW_REQUIRED")


NOT_PERSONAL = (403, "PERSONAL_ACCOUNT_REQUIRED")
PUBLICATION_OPEN = (409, "PUBLICATION_REVIEW_OPEN")
OTHER_PROPERTY = ((403, "SCOPE_DENIED"), "you work for one property, and this approval is not only about that property: somebody who works for"
                  " the whole brand decides about it")


class DecisionRefused(Exception):
    def __init__(self, status_code: tuple[int, str], message: str, details: dict[str, Any] | None = None):
        super().__init__(message)
        self.status, self.code = status_code
        self.message, self.details = message, details


def signoff_ttl() -> timedelta:
    raw = os.environ.get("BN_APPROVAL_SIGNOFF_TTL_HOURS", "")
    try:
        h = int(raw) if raw.strip() else DEFAULT_SIGNOFF_TTL_H
    except ValueError:
        h = DEFAULT_SIGNOFF_TTL_H
    return timedelta(hours=max(1, min(h, MAX_SIGNOFF_TTL_H)))


def _now() -> datetime:
    return datetime.now(timezone.utc)


def is_workload(p: Principal) -> bool:
    return bool(p.roles & WORKLOAD_ROLES) or p.actor_id.startswith(WORKLOAD_PREFIXES)


def _is_workload_id(actor_id: str | None) -> bool:
    return bool(actor_id) and actor_id.startswith(WORKLOAD_PREFIXES)


def human_key(conn: Connection, tenant_id: str, actor_id: str | None, user_id: str | None = None) -> str | None:
    """One human = one key: the IdP user when known (session, the actor's membership, or for an account of the platform the list
    of the platform), else the actor id."""
    if user_id:
        return f"user:{user_id}"
    if not actor_id:
        return None
    uid = sign_ins(conn, tenant_id, {actor_id}).get(actor_id)
    return f"user:{uid}" if uid else f"actor:{actor_id}"


_LIST = ("SELECT coalesce(jsonb_object_agg(actor_id, user_id), '{{}}') AS found FROM (SELECT DISTINCT ON (actor_id) actor_id, user_id"
         " FROM tenant_memberships WHERE tenant_id = :{t} AND actor_id = ANY(:i){more} ORDER BY actor_id, created_at) m")
_TEAM = _LIST.format(t="t", more="")
_SCOPE = ("tenant_id", "brand_id", "platform_admin")
# One statement, two lists: each is protected by the scope of the transaction, so the scope moves to the platform's organization after
# the team list was read and back after the platform's. Every step reads the row of the step before it, which fixes their order.
_BOTH = (f"WITH team AS MATERIALIZED ({_TEAM}),"
         f" was AS MATERIALIZED (SELECT found, {', '.join(f"coalesce(current_setting('app.{k}', true), '') AS {k}" for k in _SCOPE)} FROM team),"
         " there AS MATERIALIZED (SELECT was.*, set_config('app.tenant_id', :op, true) AS s1, set_config('app.brand_id', '', true) AS s2,"
         " set_config('app.platform_admin', '', true) AS s3 FROM was),"
         " ours AS MATERIALIZED (SELECT there.*, o.found AS platform FROM there CROSS JOIN LATERAL ("
         + _LIST.format(t="op", more=" AND there.s1 IS NOT NULL AND there.s2 IS NOT NULL AND there.s3 IS NOT NULL") + ") o)"
         f" SELECT platform || found, {', '.join(f"set_config('app.{k}', ours.{k}, true)" for k in _SCOPE)} FROM ours")


def sign_ins(conn: Connection, tenant_id: str, actors: Iterable[str]) -> dict[str, str]:
    """The person (sign-in) behind each of these accounts, as far as the team list of the client or the platform's own list knows
    it. A platform administrator works for a client without standing in its team list; with an account there as well they are still
    one person (Mission 46). One question to the database, which leaves the scope of the transaction as it was."""
    from brain_nexus.core.clients import operator_tenant

    op, ids = operator_tenant(), sorted({a for a in actors if a})
    if tenant_id == op:
        return dict(conn.execute(text(_TEAM), {"t": op, "i": ids}).scalar_one())
    return dict(conn.execute(text(_BOTH), {"t": tenant_id, "op": op, "i": ids}).scalar_one())


# ---- requirement ----------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Requirement:
    policy: str
    policy_source: str
    min_signers: int
    financial_required: bool
    human_required: bool
    regulated_content: bool
    client_regulated: bool
    run_min_approvers: int | None = None

    def view(self) -> dict[str, Any]:
        return {"policy": self.policy, "policy_source": self.policy_source, "min_signers": self.min_signers,
                "financial_review_required": self.financial_required, "human_required": self.human_required,
                "regulated_content": self.regulated_content, "client_regulated": self.client_regulated,
                "run_min_approvers": self.run_min_approvers}


def _settings(v: Any) -> dict[str, Any]:
    if isinstance(v, dict):
        return v
    if isinstance(v, str):
        try:
            out = json.loads(v)
            return out if isinstance(out, dict) else {}
        except ValueError:
            return {}
    return {}


def effective_policy(conn: Connection, tenant_id: str, brand_id: str | None) -> tuple[str, str, bool]:
    """(policy, source, client_regulated) from the brand, then the client, then the default."""
    client = _settings(conn.execute(text("SELECT settings FROM tenants WHERE tenant_id=:t"), {"t": tenant_id}).scalar())
    brand: dict[str, Any] = {}
    if brand_id:
        brand = _settings(conn.execute(text("SELECT settings FROM brands WHERE brand_id=:b AND tenant_id=:t"),
                                       {"b": brand_id, "t": tenant_id}).scalar())
    regulated = client.get("regulated") is True
    for src, d in (("brand", brand), ("client", client)):
        v = d.get("approval_policy")
        if v in POLICY_SIGNERS:
            return v, src, regulated
    return DEFAULT_POLICY, "default", regulated


def _run_for(conn: Connection, tenant_id: str, approval_id: str) -> dict[str, Any] | None:
    from brain_nexus.core import takeover as TK

    return TK.automated_run_for_approval(conn, tenant_id, approval_id)


def requirement(conn: Connection, row: dict[str, Any], *, regulated_slugs: frozenset[str] = frozenset(),
                run: dict[str, Any] | None = None) -> Requirement:
    policy, src, client_regulated = effective_policy(conn, row["tenant_id"], row.get("brand_id"))
    n = POLICY_SIGNERS[policy]
    run_min = None
    if run is not None:
        appr = (((run.get("detail") or {}).get("plan") or {}).get("approval") or {})
        try:
            run_min = int(appr.get("min_approvers")) if appr.get("min_approvers") is not None else None
        except (TypeError, ValueError):
            run_min = None
        if run_min is not None:
            n = max(n, min(run_min, 3))
    regulated = (row.get("risk_class") == "regulated" or str(row.get("level") or "").startswith("L4"))
    own_rule = False
    if row.get("property_id"):
        pr = conn.execute(text("SELECT slug, risk_class, carried_over FROM properties WHERE property_id=:p"),
                          {"p": row["property_id"]}).first()
        regulated = regulated or (pr is not None and (pr[1] == "REGULATED" or pr[0] in regulated_slugs))
        own_rule = pr is not None and pr[1] == "REGULATED" and not pr[2]
    elif regulated and row.get("brand_id"):  # Mission 47: about the whole brand, so it may go out under any property: the strictest of them counts
        own_rule = bool(conn.execute(text("SELECT EXISTS (SELECT 1 FROM properties WHERE tenant_id=:t AND brand_id=:b AND risk_class='REGULATED'"
                                          " AND NOT carried_over)"), {"t": row["tenant_id"], "b": row["brand_id"]}).scalar())
    financial = regulated and (policy == "dual_independent" or client_regulated)
    if own_rule:  # Mission 45: regulated topics of a property set up in the product need two people, one of them qualified
        n, financial = max(n, 2), True
    return Requirement(policy=policy, policy_source=src, min_signers=n, financial_required=financial,
                       human_required=policy == "dual_independent" or financial or n > 1,
                       regulated_content=regulated, client_regulated=client_regulated, run_min_approvers=run_min)


def forbidden_keys(conn: Connection, row: dict[str, Any], run: dict[str, Any] | None) -> set[str]:
    """Human keys that can never sign this approval: its author and the human(s) who requested it."""
    tid = row["tenant_id"]
    ids: set[str] = set()
    if row.get("author_id"):
        ids.add(row["author_id"])
    subject = row.get("subject_ref") or ""
    if subject.startswith("brain:"):
        exec_id = subject.split(":", 2)[1] if subject.count(":") >= 1 else ""
        try:
            req = conn.execute(text("SELECT actor_id FROM brain_executions WHERE execution_id=:e"),
                               {"e": uuid.UUID(exec_id)}).scalar()
        except ValueError:
            req = None
        if req:
            ids.add(req)
    if run is not None and run.get("created_by"):
        ids.add(run["created_by"])
    # Mission 44: a worker carries out an accepted production run; the person who asked for it is still its requester
    ids |= {str(a) for a in conn.execute(text(
        "SELECT actor_id FROM brain_executions WHERE tenant_id=:t AND objective->>'kind'='production_run_b9c'"
        " AND result->'state'->>'approval_id'=:a"), {"t": tid, "a": str(row["approval_id"])}).scalars() if a}
    if subject.startswith("native:") and row.get("brand_id"):  # everybody who wrote a revision of this version
        from brain_nexus.core.content_passport import brand_claim

        with brand_claim(conn, row["brand_id"]):
            ids |= {str(a) for a in conn.execute(text("SELECT created_by FROM native_versions WHERE tenant_id = :t AND native_id::text = :n"),
                                                 {"t": tid, "n": subject.split(":")[1]}).scalars()}
    from brain_nexus.core import piece_control  # Mission 45: whoever held or edited the piece never decides about it

    ids |= piece_control.makers(conn, tid, str(row["approval_id"]))
    keys = {k for k in (human_key(conn, tid, a) for a in ids) if k}
    return keys | {f"actor:{a}" for a in ids}


# ---- state ----------------------------------------------------------------------------------------------------
@dataclass
class State:
    requirement: Requirement
    signers: list[dict[str, Any]] = field(default_factory=list)
    satisfied: bool = False
    missing: list[str] = field(default_factory=list)
    legacy: bool = False
    for_publication: bool = False  # open and signed for publication: the rehearsal alone would have been complete

    def view(self) -> dict[str, Any]:
        return {**self.requirement.view(), "collected": len(self.signers),
                "financial_collected": any(s["capacity"] == "financial" for s in self.signers),
                "signers": [{"approver_id": s["approver_actor_id"], "capacity": s["capacity"],
                             "signed_at": format_utc(s["created_at"])  # Mission 39 lane J: ms-Z UTC
                             if isinstance(s.get("created_at"), datetime) else s.get("created_at")}
                            for s in self.signers],
                "satisfied": self.satisfied, "missing": self.missing, "legacy_single_record": self.legacy,
                "publication_missing": ["the sign-off of a financial reviewer"] if needs_financial(self) else []}


def needs_financial(st: State) -> bool:
    """Regulated content that no financial reviewer signed: it is neither approved for publication nor released."""
    return st.requirement.regulated_content and not any(s["capacity"] == "financial" for s in st.signers)


def _for_publication(req: Requirement) -> Requirement:
    return replace(req, financial_required=True, human_required=True) if req.regulated_content else req


def _waits(row: dict[str, Any], st: State) -> bool:
    """Everybody a rehearsal needs has signed and the approval is still open: it was signed for publication and the financial
    review is missing. (A rehearsal would have ended with that signature.)"""
    return row.get("decision") == "PENDING" and bool(st.signers) and st.satisfied and needs_financial(st)


_SIGNOFF_COLS = ("signoff_id, approver_actor_id, approver_user_id, human_key, approver_human, roles, capacity,"
                 " decision, asset_sha256, content_version, created_at, expires_at")


def _signoffs(conn: Connection, row: dict[str, Any]) -> list[dict[str, Any]]:
    return [dict(r) for r in conn.execute(text(
        f"SELECT {_SIGNOFF_COLS} FROM approval_signoffs WHERE tenant_id=:t AND approval_id=:a"
        f" ORDER BY created_at, signoff_id"), {"t": row["tenant_id"], "a": uuid.UUID(str(row["approval_id"]))}
    ).mappings()]


def state(conn: Connection, row: dict[str, Any], *, at: datetime | None = None,
          regulated_slugs: frozenset[str] = frozenset(), run: dict[str, Any] | None = None,
          _req: Requirement | None = None) -> State:
    """Which valid sign-offs this approval holds now (or ``at``) and whether they satisfy the requirement."""
    tid, aid = row["tenant_id"], str(row["approval_id"])
    if run is None:
        run = _run_for(conn, tid, aid)
    req = _req or requirement(conn, row, regulated_slugs=regulated_slugs, run=run)
    banned = forbidden_keys(conn, row, run)
    all_rows = _signoffs(conn, row)
    version = int(row.get("content_version") or 1)
    current = [s for s in all_rows if s["decision"] == "approve" and s["content_version"] == version
               and s["asset_sha256"] == row.get("asset_sha256")]
    if at is None:
        at = _now()
    seen: dict[str, dict[str, Any]] = {}
    for s in current:
        if s["expires_at"] <= at or s["human_key"] in banned or _is_workload_id(s["approver_actor_id"]):
            continue
        if req.human_required and not s["approver_human"]:
            continue
        prev = seen.get(s["human_key"])
        if prev is None or (s["capacity"] == "financial" and prev["capacity"] != "financial"):
            seen[s["human_key"]] = s
    signers = list(seen.values())
    legacy = False
    if not all_rows and row.get("decision") == "GO" and row.get("approver_id"):
        # Rows decided before 0033 hold no sign-off records: their recorded approver is one sign-off on the
        # row's current hash (it can never satisfy a dual or financial requirement by itself).
        key = human_key(conn, tid, row["approver_id"])
        if key and key not in banned and not _is_workload_id(row["approver_id"]) and (
                row.get("approver_human") or not req.human_required):
            signers = [{"approver_actor_id": row["approver_id"], "human_key": key, "capacity": "content",
                        "approver_human": bool(row.get("approver_human")), "created_at": row.get("created_at")}]
            legacy = True
    missing: list[str] = []
    if len(signers) < req.min_signers:
        more = req.min_signers - len(signers)
        missing.append(f"{more} more independent approver{'' if more == 1 else 's'}")
    if req.financial_required and not any(s["capacity"] == "financial" for s in signers):
        missing.append("a financial_reviewer sign-off")
    st = State(requirement=req, signers=signers, satisfied=not missing, missing=missing, legacy=legacy)
    if _req is None and _waits(row, st):  # a reader is told what the open approval really waits for
        return replace(state(conn, row, at=at, run=run, _req=_for_publication(req)), for_publication=True)
    return st


# ---- signer eligibility ---------------------------------------------------------------------------------------
def is_decider(p: Principal) -> bool:
    """May this account decide about pieces at all (Mission 45)? For what a page offers; every decision is checked again,
    and nobody decides about a piece of their own."""
    return bool(p.roles & DECIDER_ROLES) and not is_client(p) and not is_workload(p)


def _forbidden_all(conn: Connection, tenant: str, rows: list[dict[str, Any]], runs: list[uuid.UUID] | None = None,
                   users: dict[str, str] | None = None) -> dict[str, set[str]]:
    """``forbidden_keys`` for many approvals of one client, reading each source once: a page asks for all of its approvals,
    and the stored results of the runs are large. ``runs``: the runs of these approvals, when the page has read them already.
    ``users``: further accounts whose sign-in the caller needs (the keys); it is filled in with all that were looked up."""
    ids: dict[str, set[str]] = {str(r["approval_id"]): {r["author_id"]} if r.get("author_id") else set() for r in rows}
    asked: dict[uuid.UUID, list[str]] = {}
    for r in rows:
        subject = r.get("subject_ref") or ""
        if subject.startswith("brain:"):
            try:
                asked.setdefault(uuid.UUID(subject.split(":", 2)[1]), []).append(str(r["approval_id"]))
            except ValueError:
                pass
    for e, actor in conn.execute(text("SELECT execution_id, actor_id FROM brain_executions WHERE execution_id = ANY(:e)"),
                                 {"e": list(asked)}):
        for a in asked[e]:
            ids[a] |= {actor} if actor else set()
    q = {"t": tenant, "a": list(ids), "runs": runs}
    for a, actor in conn.execute(text(
            "SELECT detail->'result'->'waiting_for'->>'approval_id', created_by FROM automation_runs WHERE tenant_id=:t"
            " AND detail->'result'->'waiting_for'->>'approval_id' = ANY(:a)"), q):
        ids[a] |= {actor} if actor else set()
    piece: dict[str, str] = {}  # production run -> its approval
    for e, actor, kind, makers, a in conn.execute(text(
            "WITH x AS MATERIALIZED (SELECT execution_id, actor_id, objective->>'kind' AS kind,"
            " objective->'manual_edit'->'makers' AS makers, result->'state'->>'approval_id' AS a FROM brain_executions"
            " WHERE tenant_id=:t AND (objective->>'kind'='production_run_b9c' OR objective ? 'manual_edit' OR execution_id IN"
            " (SELECT production_run_id FROM piece_takeovers WHERE tenant_id=:t))"
            " AND (CAST(:runs AS uuid[]) IS NULL OR execution_id = ANY(CAST(:runs AS uuid[])))) SELECT * FROM x WHERE a = ANY(:a)"), q):
        piece[str(e)] = a
        ids[a] |= {actor} if actor and kind == "production_run_b9c" else set()
        ids[a] |= {str(x) for x in (json.loads(makers) if isinstance(makers, str) else makers) or []}
    for a, e, actor, to in conn.execute(text(
            "SELECT DISTINCT p.approval_id::text, p.production_run_id::text, e.actor, e.to_actor FROM piece_takeovers p JOIN"
            " piece_control_events e ON e.tenant_id = p.tenant_id AND e.content_id = p.content_id WHERE p.tenant_id=:t AND"
            " e.event IN ('taken', 'edited', 'reassigned')"), {"t": tenant}):
        for k in {a, piece.get(e)} & ids.keys():
            ids[k] |= {x for x in (actor, to) if x}
    versions: dict[str, dict[str, list[str]]] = {}  # brand -> version of a platform -> its approvals
    for r in rows:
        if (r.get("subject_ref") or "").startswith("native:") and r.get("brand_id"):
            versions.setdefault(r["brand_id"], {}).setdefault(r["subject_ref"].split(":")[1], []).append(str(r["approval_id"]))
    for brand, of in versions.items():  # everybody who wrote a revision
        from brain_nexus.core.content_passport import brand_claim

        with brand_claim(conn, brand):
            for n, actor in conn.execute(text("SELECT DISTINCT native_id::text, created_by FROM native_versions WHERE tenant_id=:t AND"
                                              " native_id::text = ANY(:n)"), {"t": tenant, "n": list(of)}):
                for a in of[n]:
                    ids[a] |= {actor} if actor else set()
    users = {} if users is None else users
    users |= sign_ins(conn, tenant, set(users).union(*ids.values()))
    return {a: {f"actor:{x}" for x in who} | {f"user:{users[x]}" for x in who if users.get(x)} for a, who in ids.items()}


def properties_of(conn: Connection, tenant: str, approvals: Iterable[Any]) -> dict[str, tuple[str | None, frozenset[str | None]]]:
    """Mission 46: the brand and the properties each of these approvals is about; ``None`` among them: the whole brand. An approval that
    names no property belongs to that of its piece: of its production run, of the piece a version for a platform was made from, or of
    all pieces an overview joins."""
    from brain_nexus.core.content_passport import brand_claim
    from brain_nexus.core.own_posts import properties_of as pieces

    out: dict[str, tuple[str | None, frozenset[str | None]]] = {}
    of: dict[str, set[str | None]] = {}  # approval without a property -> the properties of its piece
    brands: dict[str, dict[str, tuple[str, str]]] = {}
    for r in conn.execute(text("SELECT approval_id::text AS id, brand_id, property_id, subject_ref FROM approvals WHERE tenant_id=:t AND"
                               " approval_id = ANY(:a)"), {"t": tenant, "a": [uuid.UUID(str(a)) for a in approvals]}).mappings():
        out[r["id"]] = (r["brand_id"], frozenset({r["property_id"]}))
        if r["property_id"] is None and r["brand_id"] is not None:
            kind, ref = ((r["subject_ref"] or "") + ":").split(":")[:2]
            brands.setdefault(r["brand_id"], {})[r["id"]] = (kind, ref)
            of[r["id"]] = set()
    for brand, asked in brands.items():
        with brand_claim(conn, brand):
            run_of = {a: ref for a, (kind, ref) in asked.items() if kind == "brain"}
            for a, source, prop, fmt, body in conn.execute(text(
                    "SELECT a.approval_id::text, n.source_run_id::text, n.property_id, n.format, n.body FROM native_versions n JOIN approvals a ON"
                    " a.tenant_id = n.tenant_id AND a.subject_ref = 'native:' || n.native_id || ':' || n.revision WHERE n.tenant_id=:t AND"
                    " a.approval_id::text = ANY(:a)"), {"t": tenant, "a": list(asked)}).all():
                if source is not None:
                    run_of[a] = source
                    of[a] |= {prop} if prop else set()
                elif fmt == "roundup":  # a question to the audience and the update of a day stay with the whole brand
                    of[a] |= set().union(*pieces(conn, tenant, brand, [e["content_id"] for e in body.get("entries") or []]).values())
            for e, prop, a in conn.execute(text(
                    "SELECT execution_id::text, property_id, CASE WHEN objective->>'kind'='production_run_b9c' THEN result->'state'->>'approval_id' END"
                    " FROM brain_executions WHERE tenant_id=:t AND property_id IS NOT NULL AND (execution_id::text = ANY(:e) OR"
                    " (objective->>'kind'='production_run_b9c' AND result->'state'->>'approval_id' = ANY(:a)))"),
                    {"t": tenant, "e": list(run_of.values()), "a": list(asked)}).all():
                for k in {a, *(x for x, run in run_of.items() if run == e)} & asked.keys():
                    of[k].add(prop)
        for a in asked:
            out[a] = (brand, frozenset(of[a] or {None}))
    return out


def of_others(conn: Connection, p: Principal, tenant: str, approvals: Iterable[Any]) -> set[str]:
    """Mission 46: those of these approvals that somebody limited to one property may not decide: they are about the whole brand or
    about another property. For people of the whole brand: none."""
    if property_in_scope(p, None):
        return set()
    return {a for a, (_, props) in properties_of(conn, tenant, approvals).items() if not all(property_in_scope(p, x) for x in props)}


def _only_theirs(conn: Connection, p: Principal, row: dict[str, Any]) -> None:
    if of_others(conn, p, row["tenant_id"], [row["approval_id"]]):
        raise DecisionRefused(*OTHER_PROPERTY)


def taken_over(conn: Connection, tenant: str) -> set[str]:
    """The approvals of pieces that a person has taken over: nobody decides about them until they are handed back."""
    return {a for a in conn.execute(text(
        "SELECT coalesce(e.result->'state'->>'approval_id', '') FROM piece_takeovers p JOIN brain_executions e ON"
        " e.execution_id = p.production_run_id WHERE p.tenant_id=:t AND p.active UNION SELECT approval_id::text FROM"
        " piece_takeovers WHERE tenant_id=:t AND active AND approval_id IS NOT NULL"), {"t": tenant}).scalars()}


def open_approvals(conn: Connection, p: Principal, tenant: str, brand: str | None) -> list[str]:
    """Mission 46: every approval of the client (or brand) that waits for a decision and can get one, whatever a page shows of them. Not
    in it: an expired one, a trading signal and a piece somebody has taken over. A request of a piece whose work stopped is in it: it can
    still be decided. Somebody limited to one property counts what their list shows."""
    held = taken_over(conn, tenant)
    return [a for a in conn.execute(text(
        "SELECT approval_id::text FROM approvals WHERE tenant_id=:t AND decision='PENDING' AND (expires_at IS NULL OR expires_at > :n)"
        " AND coalesce(subject_ref, '') NOT ILIKE '%signal%' AND (CAST(:b AS text) IS NULL OR brand_id=:b)"
        " AND (CAST(:p AS text) IS NULL OR property_id IS NULL OR property_id=:p)"),
        {"t": tenant, "n": _now(), "b": brand, "p": p.scope.property_id}).scalars() if a not in held]


def why_not_all(conn: Connection, p: Principal, tenant: str, rows: list[dict[str, Any]],
                runs: list[uuid.UUID] | None = None) -> dict[str, str | None]:
    """Why this account cannot decide about each of these open approvals, or None: the checks of ``decide`` about the
    person, before they try (Mission 45). ROLE: the account may decide nothing. OTHER_PROPERTY: they are limited to one property and
    it is not only about that one (``of_others``). OWN_WORK: they made or asked for it.
    TAKEN_OVER: a person works on the piece. SIGNED: they signed this version and another person is needed.
    The decision itself stays with ``decide``."""
    if not is_decider(p):
        return {str(r["approval_id"]): "ROLE" for r in rows}
    if not rows:
        return {}
    held = taken_over(conn, tenant)
    users = {p.actor_id: ""}
    banned = _forbidden_all(conn, tenant, rows, runs, users)
    mine = getattr(p, "user_id", None) or users[p.actor_id]
    me = f"user:{mine}" if mine else f"actor:{p.actor_id}"
    signed = {(str(a), int(v)) for a, v in conn.execute(text(
        "SELECT approval_id, content_version FROM approval_signoffs WHERE tenant_id=:t AND human_key=:m AND expires_at > :n AND"
        " approval_id = ANY(:a)"), {"t": tenant, "m": me, "n": _now(), "a": [uuid.UUID(str(r["approval_id"])) for r in rows]})}
    others = of_others(conn, p, tenant, [r["approval_id"] for r in rows])
    out: dict[str, str | None] = {}
    for r in rows:
        a = str(r["approval_id"])
        out[a] = ("TAKEN_OVER" if a in held else
                  "OWN_WORK" if is_self_decision(r.get("author_id"), p.actor_id) or {me, f"actor:{p.actor_id}"} & banned[a] else
                  "OTHER_PROPERTY" if a in others else
                  "SIGNED" if (a, int(r.get("content_version") or 1)) in signed else None)
    return out


def is_personal(p: Principal) -> bool:
    """A person signed in with an account of their own: only they approve for a publication (Mission 44)."""
    return p.human and not is_workload(p) and bool(getattr(p, "user_id", None))


def why_not_publish(p: Principal, why_not: str | None) -> str | None:
    """Why this account cannot approve for a publication: what ``why_not_all`` said, else NO_ACCOUNT, when nobody is signed in with
    an account of their own. They may still refuse it, or approve it in the rehearsal."""
    return why_not or (None if is_personal(p) else "NO_ACCOUNT")


def check_signer(p: Principal, *, human_required: bool, roles: frozenset[str] = DECIDER_ROLES) -> None:
    """Shared rule for every human approval: never a client, never a workload, the right role, human if required."""
    if is_client(p):
        raise DecisionRefused((403, "FORBIDDEN"), "client principals have no approval powers")
    if is_workload(p):
        raise DecisionRefused(WORKLOAD_REFUSED, "a workload / runner identity can never approve")
    if not p.roles & roles:
        raise DecisionRefused(ROLE_REQUIRED, f"one of the roles {sorted(roles)} is required")
    if human_required and not p.human:
        raise DecisionRefused(HUMAN_REQUIRED, "this approval policy needs a human approver")


@dataclass(frozen=True)
class Outcome:
    decision: str  # "GO" | "REJECTED" | "PENDING"
    capacity: str
    signoff_id: str
    state: State


def unfinished_stage(conn: Connection, tenant_id: str, approval_id: str) -> str | None:
    """Mission 43: the stage a running production run is still working on before its approval stage, or None. Nobody
    approves a video that is not rendered yet; rejecting is always possible."""
    stages = conn.execute(text(
        "SELECT result->'stages' FROM brain_executions WHERE tenant_id=:t AND status='RUNNING'"
        " AND objective->>'kind'='production_run_b9c' AND result->'state'->>'approval_id'=:a"
        " ORDER BY created_at DESC LIMIT 1"),
        {"t": tenant_id, "a": approval_id}).scalar()
    if isinstance(stages, str):
        stages = json.loads(stages)
    return next((str(s.get("name") or s.get("key")) for s in stages or [] if int(s.get("index") or 0) < 16
                 and s.get("status") not in ("PASS", "HELD", "BLOCKED", "FAILED", "NOT_APPLICABLE")), None)


def _publication_allowed(conn: Connection, p: Principal, row: dict[str, Any]) -> None:
    """Mission 44: an approval for publication is a person's own act on real, finished, approved material. A test fixture, a
    development test, draft wording and media of unknown origin are refused here and again by the publish gate; without
    ``for_publication`` a decision is a rehearsal."""
    from brain_nexus.core.content_passport import brand_claim
    from brain_nexus.media import media_status

    if not is_personal(p):
        raise DecisionRefused(NOT_PERSONAL, "an approval for publication needs a person signed in with an account of their own")
    # the files belong to the approval's brand; the caller has checked that this person may decide there, and a person of the
    # whole client works without a brand in the transaction, where row security shows no file at all
    with brand_claim(conn, row.get("brand_id")):
        why = media_status.problem(conn, row["tenant_id"], row.get("brand_id"), row["approval_id"])
    if why is not None:
        raise DecisionRefused((409, why[0]), why[1])


def decide(conn: Connection, p: Principal, row: dict[str, Any], decision: str, *, asset_hash: str,
           content_version: int | None = None, note: str | None = None,
           regulated_slugs: frozenset[str] = frozenset(), now: datetime | None = None,
           for_publication: bool = False, passport_sha256: str | None = None, confirmed_checks: list[str] | None = None) -> Outcome:
    """Record one sign-off and (if satisfied) the approval's final decision. The caller holds ``FOR UPDATE`` on the
    approval row and has already applied the scope, revocation, takeover and legacy self-decision checks.

    Mission 45: a signature under a finished piece is about its passport (``content_passport``). ``passport_sha256``: the
    passport the person looked at; ``confirmed_checks``: the open checks they confirm for a publication."""
    from brain_nexus.core import content_passport

    now = now or _now()
    tid, aid = row["tenant_id"], str(row["approval_id"])
    if row.get("expires_at") is not None and row["expires_at"] <= now:
        raise DecisionRefused(EXPIRED, "this approval request expired; the content needs a new review")
    if row.get("asset_sha256") != asset_hash:
        raise DecisionRefused((409, "ASSET_HASH_MISMATCH"), "asset_hash does not match the approval asset")
    version = int(row.get("content_version") or 1)
    if content_version is not None and content_version != version:
        raise DecisionRefused(CONTENT_CHANGED, "the content changed since it was reviewed; review the new version",
                              {"content_version": version})
    if decision != "reject" and (stage := unfinished_stage(conn, tid, aid)):
        raise DecisionRefused(NOT_FINISHED, "the media of this content is not finished; approve it when it can be seen", {"stage": stage})
    run = _run_for(conn, tid, aid)
    req = requirement(conn, row, regulated_slugs=regulated_slugs, run=run)
    check_signer(p, human_required=req.human_required)
    me = human_key(conn, tid, p.actor_id, getattr(p, "user_id", None))
    banned = forbidden_keys(conn, row, run)
    if me in banned or f"actor:{p.actor_id}" in banned or is_self_decision(row.get("author_id"), p.actor_id):
        raise DecisionRefused(SELF, "the author or requester of a submission can never approve or reject it (R16-02)")
    _only_theirs(conn, p, row)  # Mission 46
    st = state(conn, row, at=now, run=run, _req=req)
    live_mine = [s for s in _signoffs(conn, row) if s["content_version"] == version and s["human_key"] == me
                 and s["expires_at"] > now]
    if live_mine:
        raise DecisionRefused(DUPLICATE, "this human already signed this content version (one human counts once,"
                                         " whatever the session, role or actor id)")
    if for_publication and decision != "reject":
        _publication_allowed(conn, p, row)
        req = _for_publication(req)
    elif decision != "reject" and _waits(row, st):
        raise DecisionRefused(PUBLICATION_OPEN, "this piece was signed for publication and waits for a financial reviewer; approve it"
                                                " for publication too, or reject it")
    live = content_passport.before_decision(conn, row, for_publication=for_publication, expected=passport_sha256,
                                            confirmed=confirmed_checks or [], regulated=regulated_slugs) if decision != "reject" else None
    fin_have = any(s["capacity"] == "financial" for s in st.signers)
    if FINANCIAL_ROLE in p.roles and (req.financial_required and not fin_have or CONTENT_ROLE not in p.roles):
        capacity = "financial"
    else:
        capacity = "content"  # a content sign-off under a financial requirement keeps the approval PENDING
    expires = now + signoff_ttl()
    if row.get("expires_at") is not None:
        expires = min(expires, row["expires_at"])
    sid = uuid.uuid4()
    conn.execute(text(
        "INSERT INTO approval_signoffs (signoff_id, tenant_id, brand_id, approval_id, approver_actor_id,"
        " approver_user_id, human_key, session_id, approver_human, roles, capacity, decision, asset_sha256,"
        " content_version, policy, note, synthetic, created_at, expires_at) VALUES (:s, :t, :b, :a, :ap, :u, :hk,"
        " :sid, :h, :r, :c, :d, :sha, :v, :pol, :n, true, :now, :exp)"),
        {"s": sid, "t": tid, "b": row.get("brand_id"), "a": uuid.UUID(aid), "ap": p.actor_id,
         "u": getattr(p, "user_id", None), "hk": me,
         # Mission 39 lane J: the cookie session's opaque handle (None for bearer/dev tokens); never the token
         "sid": (getattr(p, "session_id", None) or None), "h": p.human, "r": sorted(p.roles), "c": capacity,
         "d": decision, "sha": asset_hash, "v": version, "pol": req.policy, "n": (note or None) and note[:1000],
         "now": now, "exp": expires})
    if live is not None:
        content_passport.seal(conn, row, live, p.actor_id, confirmed_checks or [])
    if decision == "reject":
        final = "REJECTED"
        st = state(conn, row, at=now, run=run, _req=req)
    else:
        st = state(conn, row, at=now, run=run, _req=req)
        final = "GO" if st.satisfied else "PENDING"
    if final != "PENDING":
        conn.execute(text(
            "UPDATE approvals SET decision=:d, approver_id=:ap, approver_role=:role, approver_human=:h,"
            " approver_kind=:k, decision_note=:n WHERE approval_id=:a AND decision='PENDING'"),
            {"d": final, "k": PUBLICATION_KIND if for_publication and final == "GO" else "SANDBOX_SYNTHETIC",
             "ap": p.actor_id, "role": CONTENT_ROLE if CONTENT_ROLE in p.roles else FINANCIAL_ROLE,
             "h": p.human, "n": note, "a": uuid.UUID(aid)})
        if for_publication and final == "GO":  # Mission 48: tell whoever plans it
            from brain_nexus.publishing import notices

            notices.approved(conn, row)
    return Outcome(decision=final, capacity=capacity, signoff_id=str(sid), state=st)


# ---- publication / scheduling authorization -------------------------------------------------------------------
PLACE_MISSING = "PROPERTY_NOT_CHOSEN"
PLACE_TEXT = ("This post is about the whole brand and goes out under the property of its channel. This channel is not given to exactly one property:"
              " choose it in the workspace under Accounts.")


def under(conn: Connection, row: dict[str, Any], property_id: str, asset_hash: str | None, *, regulated_slugs: frozenset[str] = frozenset(),
          now: datetime | None = None) -> tuple[dict[str, Any], str | None]:
    """An approval about the whole brand, used for a channel of this property (Mission 47): it keeps every rule of its own, and those of the property
    come on top. ``(the approval under that property, why it does not authorize now)``. An approval of one property is never used for another."""
    if row.get("property_id") not in (None, property_id):
        return row, "APPROVAL_OF_OTHER_PROPERTY"
    why = publish_authorization(conn, row, asset_hash, regulated_slugs=regulated_slugs, now=now)
    if why or row.get("property_id"):
        return row, why
    row = {**row, "property_id": property_id}
    return row, publish_authorization(conn, row, asset_hash, regulated_slugs=regulated_slugs, now=now)


def publish_authorization(conn: Connection, row: dict[str, Any] | None, asset_hash: str | None, *,
                          regulated_slugs: frozenset[str] = frozenset(), now: datetime | None = None) -> str | None:
    """``None`` when this approval authorizes scheduling/publishing ``asset_hash`` now; else the refusal code."""
    if row is None:
        return "APPROVAL_NOT_FOUND"
    free = False
    if row.get("decision") != "GO":
        from brain_nexus.publishing import routine

        # Mission 47: while part 4 of the amendment is in force, a standing authorization can take the place of this approval
        free = row.get("decision") == "PENDING" and routine.covered(conn, row["approval_id"], row.get("asset_sha256"))
        if not free:
            return "APPROVAL_NOT_GO"
    if asset_hash is not None and row.get("asset_sha256") != asset_hash:
        return "ASSET_HASH_MISMATCH"
    now = now or _now()
    if row.get("expires_at") is not None and row["expires_at"] <= now:
        return "APPROVAL_EXPIRED"
    tid, aid = row["tenant_id"], str(row["approval_id"])
    run = _run_for(conn, tid, aid)
    if run is not None:
        from brain_nexus.core import takeover as TK

        if TK.is_stale(conn, tid, run["brand_id"], run):
            return "APPROVAL_FENCED"
    from brain_nexus.core import piece_control

    if piece_control.held_by(conn, tid, approval_id=aid) is not None:
        return "PIECE_TAKEN_OVER"  # Mission 45
    # Sign-off expiry bounds the time to reach GO; once GO, evaluate as of the completing sign-off.
    version = int(row.get("content_version") or 1)
    times = [s["created_at"] for s in _signoffs(conn, row) if s["decision"] == "approve"
             and s["content_version"] == version]
    st = state(conn, row, at=max(times) if times else now, regulated_slugs=regulated_slugs, run=run)
    if not st.satisfied and not free:
        return "INDEPENDENT_APPROVAL_INCOMPLETE"
    from brain_nexus.core import content_passport

    # Mission 45: exactly the approved passport, and no correction open on this property
    return content_passport.stopped(conn, row, regulated_slugs)


def load(conn: Connection, approval_id: Any, *, lock: bool = False) -> dict[str, Any] | None:
    try:
        aid = uuid.UUID(str(approval_id))
    except ValueError:
        return None
    r = conn.execute(text(
        "SELECT approval_id, tenant_id, brand_id, property_id, subject_ref, asset_sha256, author_id, approver_id,"
        " approver_role, approver_human, risk_class, level, decision, source, synthetic, expires_at, created_at,"
        " approver_kind, decision_note, content_version, invalidated_at, invalidated_reason FROM approvals"
        " WHERE approval_id=:a" + (" FOR UPDATE" if lock else "")), {"a": aid}).mappings().first()
    return dict(r) if r else None


# ---- content revision -----------------------------------------------------------------------------------------
REVISER_ROLES = frozenset({"brand_editor", "publisher", "tenant_admin"})


def _signed(conn: Connection, row: dict[str, Any]) -> int:
    return conn.execute(text("SELECT count(*) FROM approval_signoffs WHERE tenant_id=:t AND approval_id=:a AND content_version=:v"),
                        {"t": row["tenant_id"], "a": uuid.UUID(str(row["approval_id"])), "v": int(row.get("content_version") or 1)}
                        ).scalar_one()


def _reopen(conn: Connection, row: dict[str, Any], asset_hash: str | None, reason: str, *, same_version: bool = False) -> None:
    conn.execute(text(
        "UPDATE approvals SET asset_sha256=:h, content_version=content_version+:n, decision='PENDING',"
        " approver_id=NULL, approver_role=NULL, approver_human=false, approver_kind=NULL, decision_note=NULL,"
        " invalidated_at=now(), invalidated_reason=:r WHERE approval_id=:a"),
        {"h": asset_hash, "n": 0 if same_version else 1, "r": reason[:500], "a": uuid.UUID(str(row["approval_id"]))})


def void(conn: Connection, row: dict[str, Any], reason: str) -> bool:
    """Mission 45: end every signature under a piece whose passport changed or that has a mistake. The approval keeps its id and
    is open again; ``False``: there was nothing to end. Only ever removes authority; the caller holds the row ``FOR UPDATE``."""
    if row["decision"] not in ("GO", "PENDING") or row["decision"] == "PENDING" and not _signed(conn, row):
        return False
    _reopen(conn, row, row.get("asset_sha256"), reason)
    return True


ASKER_ROLES = REVISER_ROLES | DECIDER_ROLES


def ask_financial(conn: Connection, p: Principal, row: dict[str, Any], *, expected_version: int, reason: str,
                  regulated_slugs: frozenset[str] = frozenset()) -> dict[str, Any]:
    """Open an approved piece again because its financial review is missing (it was approved before the approval asked for it, or
    in the rehearsal only). The piece stays as it is. Signatures for a publication still count while they last; those of a
    rehearsal end. Only ever removes authority: nothing is approved by it. The caller holds the row ``FOR UPDATE``."""
    from brain_nexus.core import content_passport

    if is_client(p) or is_workload(p) or not p.human or not p.roles & ASKER_ROLES:
        raise DecisionRefused((403, "FORBIDDEN"), "a person of the client's team who makes or approves content asks for this")
    _only_theirs(conn, p, row)
    with content_passport.brand_claim(conn, row.get("brand_id")):
        piece = str(row.get("subject_ref") or "").startswith("native:") or content_passport.run_of_approval(
            conn, row["tenant_id"], row["approval_id"]) is not None
    if not piece:
        raise DecisionRefused((409, "NOT_A_PIECE"), "only the approval of a finished piece can be opened for this review")
    version = int(row.get("content_version") or 1)
    if expected_version != version:
        raise DecisionRefused((409, "VERSION_CONFLICT"), "the approval's content changed since it was read", {"content_version": version})
    if row["decision"] != "GO":
        raise DecisionRefused((409, "NOT_APPROVED"), "only an approved piece is opened again; this one is not approved")
    if row.get("expires_at") is not None and row["expires_at"] <= _now():
        raise DecisionRefused(EXPIRED, "this approval request expired; the content needs a new review")
    times = [s["created_at"] for s in _signoffs(conn, row) if s["decision"] == "approve" and s["content_version"] == version]
    if not needs_financial(state(conn, row, at=max(times) if times else None, regulated_slugs=regulated_slugs)):
        raise DecisionRefused((409, "NOTHING_MISSING"), "no financial review is missing for this piece")
    keeps = row.get("approver_kind") == PUBLICATION_KIND
    _reopen(conn, row, row.get("asset_sha256"), f"FINANCIAL_REVIEW_ASKED: {reason}", same_version=keeps)
    return {"approval_id": str(row["approval_id"]), "decision": "PENDING", "previous_decision": "GO",
            "content_version": version if keeps else version + 1, "signatures_kept": keeps}


def revise_content(conn: Connection, p: Principal, row: dict[str, Any], *, new_hash: str, expected_version: int,
                   reason: str) -> dict[str, Any]:
    """Record a content change. Void every earlier sign-off (they stay bound to the old hash/version) and send a
    ``GO`` back to ``PENDING``: a new independent approval is required. Only ever removes authority."""
    if is_client(p) or not p.roles & REVISER_ROLES:
        raise DecisionRefused((403, "FORBIDDEN"), f"one of the roles {sorted(REVISER_ROLES)} is required")
    _only_theirs(conn, p, row)
    if row["decision"] in ("REVOKED", "REJECTED"):
        raise DecisionRefused((409, "APPROVAL_FINAL"), f"a {row['decision']} approval needs a new submission")
    version = int(row.get("content_version") or 1)
    if expected_version != version:
        raise DecisionRefused((409, "VERSION_CONFLICT"), "the approval's content changed since it was read",
                              {"content_version": version})
    if new_hash == row.get("asset_sha256"):
        raise DecisionRefused((409, "CONTENT_UNCHANGED"), "the revised content has the same hash")
    voided = _signed(conn, row)
    _reopen(conn, row, new_hash, f"CONTENT_CHANGED: {reason}")
    return {"approval_id": str(row["approval_id"]), "content_version": version + 1, "asset_hash": new_hash,
            "decision": "PENDING", "previous_decision": row["decision"], "voided_signoffs": int(voided),
            "previous_content_version": version}


__all__ = ["DecisionRefused", "Outcome", "Requirement", "State", "ask_financial", "check_signer", "decide", "effective_policy",
           "forbidden_keys", "human_key", "is_workload", "load", "needs_financial", "of_others", "properties_of", "publish_authorization", "requirement",
           "revise_content", "sign_ins", "signoff_ttl", "state", "void", "POLICY_SIGNERS", "FINANCIAL_ROLE", "CONTENT_ROLE"]
