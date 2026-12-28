"""What an independent AI review means, and whether a routine piece may go on without an individual person (Mission 47, PROPOSED ADR-0080).

Three verdicts on one exact piece (hash of its words and files), each by another role and run than the makers and than each other: review,
second check, compliance. PASS only when every mandatory check passed; a doubt, a failure, a missing answer is HOLD. The records are append-only
and the database holds the rules (migration 0129). The agents are in ``agents.central_brain.ai_review``.

``routine_release`` is the single answer. It is yes only while the matching part of the amendment is in force (``core.amendments``; without it the checks
are made and a person confirms), and only for a real piece with three real, current, passing verdicts on exactly this hash, in a
brand for which a named person switched routine operation on, after a person ended the first trial of exactly this place, and when nothing about
it is regulated, open in its passport, taken over or for two people to decide. It never replaces a decision the specification gives to a person:
it writes no approval, and publishing asks for its own authorization as before (``approval_decision.publish_authorization``).

Nothing in this program hears a voice: level, length and timing are measured, and whether a name or a figure is said right only a person hears. The
specification asks for that by hand (V501 delivery rules, D47-03, C029), so a spoken routine piece waits until one person has listened to exactly these files
(``ai_piece_listenings``). That is all it needs from a person: it is no approval, and a person who approved the piece has listened already.

``rehearsal``: a piece of a simulated run may go on to its simulated scheduling, so that the whole way can be tried. It counts for nothing else.
"""

from __future__ import annotations

import json
import os
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import ClientError, ClientStore, require_client_admin, require_whole_brand, row, target_tenant
from brain_nexus.core.commercial.common import words
from brain_nexus.core.separation import is_same_person, is_self_decision

KINDS = ("REVIEW", "VERIFY", "COMPLIANCE")
MODES = ("OFF", "REVIEW", "ROUTINE")
VERDICT_DAYS = 30  # after that the piece is checked again; no person has to do anything
# (role, capability) of each check. None of them is a step of a workflow that makes content; the database refuses one that is.
ROLES = {"REVIEW": ("A52", "O52"), "VERIFY": ("A44", "C042"), "COMPLIANCE": ("A42", "C037")}
TITLES = {"REVIEW": "Review", "VERIFY": "Second check", "COMPLIANCE": "Rules"}
REQUIRED = {"REVIEW": ("piece_unchanged", "whole_text_read", "no_hidden_orders", "language", "quality", "sources_named", "model_answer"),
            "VERIFY": ("independent", "evidence_unchanged", "sources_in_force", "trail_matches", "model_answer"),
            "COMPLIANCE": ("built_in_rules", "policy_in_force", "policy_claims", "required_notice", "no_regulated_claim", "model_answer")}
OPTIONAL = frozenset({"required_notice"})  # may be "not needed"; everything else has to pass
SIMULATION = frozenset({"STAND_IN_REVIEW", "SAMPLE_PIECE", "FIRST_ON_THIS_ROUTE", "PERSON_CONFIRMS"})  # what follows from being simulated, and nothing else
STATEMENT = {
    "OFF": "The AI review is off for this brand. A person decides about every piece, as before.",
    "REVIEW": "AI agents check every finished piece of this brand. A person still decides about every piece. I know that each check costs money.",
    "ROUTINE": ("AI agents check every finished piece of this brand. A routine piece that passes goes on to its scheduling without an individual person. "
                "Regulated or doubtful content, the first piece in a new place and publishing itself still wait for a person. A spoken piece waits until one person has listened to it. I can end this at any time.")}
LISTENED = "I listened to this piece from start to end. Names, figures and special terms are said clearly and correctly."
WHY = {
    "NOT_REVIEWED": "No AI review of exactly this piece exists.", "PIECE_CHANGED": "The piece changed after it was checked.",
    "PERSON_REFUSED": "A person refused this piece.", "REVIEWED_AGAIN": "A newer review of this piece exists.",
    "ROUTINE_OFF": "Nobody switched routine operation on for this brand.", "PERSON_CONFIRMS": "The AI checks are done. Until the change of the specification is in force, a person still confirms each piece.",
    "ROUTINE_ENDED": "The time for routine operation of this brand is over.",
    "STAND_IN_REVIEW": "The checks were made by a simulated model. That is no real review.", "SAMPLE_PIECE": "The piece comes from a practice run.",
    "REGULATED": "The piece makes a regulated claim or belongs to a regulated subject. A qualified person decides.",
    "FINANCIAL_BY_PERSON": "The piece is about money. A person confirms each one until the change of the rules for financial content is in force as well.",
    "FIRST_ON_THIS_ROUTE": "No person has finished the first trial for exactly this place yet.", "TWO_PEOPLE_DECIDE": "This brand asks for more than one person, or for a named one.",
    "TAKEN_OVER": "A person took this piece or brand over.", "PASSPORT_OPEN": "A question about facts, rights or files of the piece is still open.",
    "NOBODY_LISTENED": "The piece speaks, and nobody has listened to it yet. Level, length and timing were measured; whether names and figures are said right, only a person hears.",
    "WEBSITE_OFF": "Publishing on a website is switched off, so an article never goes on by itself. A person decides about it.",
    "NO_APPROVAL_RECORD": "There is no decision record for this piece."}
for _k in KINDS:
    WHY |= {f"{_k}_MISSING": f"{TITLES[_k]}: missing.", f"{_k}_HOLD": f"{TITLES[_k]}: something is open. A person looks at it.",
            f"{_k}_BLOCK": f"{TITLES[_k]}: the piece breaks a rule.", f"{_k}_ENDED": f"{TITLES[_k]}: the result is too old."}


def why(code: str) -> str:
    return WHY.get(code, "Something is missing. A person looks at it.")


@dataclass(frozen=True)
class RoutineAnswer:
    """The first five fields are what an upload on a standing authorization asks for (``publishing.routine_verdict.Verdict``)."""
    passed: bool
    code: str
    verdict_id: str | None = None
    asset_sha256: str | None = None
    expires_at: datetime | None = None
    codes: tuple[str, ...] = ()
    rehearsal: bool = False
    allowed_by: str | None = None
    setting_seq: int | None = None

    @property
    def reasons(self) -> list[str]:
        return [why(c) for c in self.codes]


# ---- the setting of a brand ------------------------------------------------------------------------------------------------------------
def setting(conn: Connection, tenant_id: str, brand_id: str) -> dict[str, Any] | None:
    r = conn.execute(text("SELECT * FROM ai_review_settings WHERE tenant_id = :t AND brand_id = :b ORDER BY seq DESC LIMIT 1"),
                     {"t": tenant_id, "b": brand_id}).mappings().first()
    return dict(r) if r else None


def mode(conn: Connection, tenant_id: str, brand_id: str) -> str:
    """OFF without a row. Routine operation that is over leaves the checks on: a person decides again."""
    s = setting(conn, tenant_id, brand_id)
    return "OFF" if s is None else "REVIEW" if s["mode"] == "ROUTINE" and s["valid_until"] and s["valid_until"] <= datetime.now(timezone.utc) else s["mode"]


def requests_of(conn: Connection, tenant_id: str, brand_id: str) -> int:
    """How many requests to a language model the agents need for one piece of this brand.
    ``ClientSpending.highest`` sets the money for them aside before a real run starts."""
    return 0 if mode(conn, tenant_id, brand_id) == "OFF" else len(KINDS)


# ---- the verdict -----------------------------------------------------------------------------------------------------------------------
def check(cid: str, state: str, said: str) -> dict[str, str]:
    """``state``: pass, not_needed, hold or block."""
    return {"id": cid, "state": state, "text": said[:400]}


def judge(kind: str, checks: list[dict[str, str]]) -> str:
    """The verdict from fixed rules. No model takes part: a check that is missing, doubled or unknown is a HOLD."""
    states = [c["state"] for c in checks]
    if "block" in states:
        return "BLOCK"
    got = {c["id"]: c["state"] for c in checks}
    fine = all(got.get(k) == "pass" or (got.get(k) == "not_needed" and k in OPTIONAL) for k in REQUIRED[kind])
    return "PASS" if fine and len(got) == len(checks) and all(s in ("pass", "not_needed") for s in states) else "HOLD"


# ---- the answer ------------------------------------------------------------------------------------------------------------------------
def routine_release(conn: Connection, *, tenant_id: str, brand_id: str, property_id: str | None, approval_id: Any, asset_sha256: str, platform: str,
                    now: datetime | None = None, regulated_slugs: frozenset[str] = frozenset(), content_sha256: str | None = None, fmt: str | None = None,
                    category_id: Any = None) -> RoutineAnswer:
    """``conn`` is scoped to the client and brand. ``content_sha256``, ``fmt`` and ``category_id`` belong to the job of an upload: the checks were made on
    the piece itself, so what the job adds is checked by the upload. Any doubt is a no with every reason."""
    from brain_nexus.core import approval_decision as AD
    from brain_nexus.core import content_passport, piece_control
    from brain_nexus.core import takeover as TK

    at, codes = now or datetime.now(timezone.utc), []
    a = AD.load(conn, approval_id)
    if a is None or (a["tenant_id"], a["brand_id"], a["property_id"]) != (tenant_id, brand_id, property_id):
        return RoutineAnswer(False, "NO_APPROVAL_RECORD", codes=("NO_APPROVAL_RECORD",))
    if a["asset_sha256"] != asset_sha256:
        codes.append("PIECE_CHANGED")
    c = conn.execute(text("SELECT * FROM ai_review_cases WHERE tenant_id = :t AND brand_id = :b AND approval_id = :a AND asset_sha256 = :h ORDER BY seq DESC LIMIT 1"),
                     {"t": tenant_id, "b": brand_id, "a": a["approval_id"], "h": asset_sha256}).mappings().first()
    if c is None:
        return RoutineAnswer(False, codes[0] if codes else "NOT_REVIEWED", codes=(*codes, "NOT_REVIEWED"))
    codes += list(conn.execute(text("SELECT ai_routine_problems(:c, :p)"), {"c": c["case_id"], "p": platform}).scalar_one())
    run = TK.automated_run_for_approval(conn, tenant_id, str(a["approval_id"]))
    req = AD.requirement(conn, a, regulated_slugs=regulated_slugs, run=run)
    if req.regulated_content or req.financial_required:
        codes.append("REGULATED")
    if platform == "website":
        codes.append("WEBSITE_OFF")
    if req.min_signers > 1 or req.human_required:
        codes.append("TWO_PEOPLE_DECIDE")
    if piece_control.held_by(conn, tenant_id, approval_id=str(a["approval_id"])) is not None or (run is not None and TK.is_stale(conn, tenant_id, brand_id, run)):
        codes.append("TAKEN_OVER")
    if not c["piece_synthetic"]:
        with content_passport.brand_claim(conn, brand_id):
            made = content_passport.run_of_id(conn, tenant_id, c["production_run_id"])
            live = content_passport.of_run(conn, tenant_id, made, regulated=regulated_slugs) if made else None
        still = [] if live is None else live.open()
        sound = [x for x in still if x["key"] == "picture" and x["reasons"] == [content_passport.LISTEN]]  # nothing but the voice is open
        if live is None or live.failed() or live.ended or len(still) > len(sound):
            codes.append("PASSPORT_OPEN")
        if sound and heard(conn, tenant_id, a["approval_id"], asset_sha256) is None:
            codes.append("NOBODY_LISTENED")
        if live is not None and live.platform != platform:
            codes.append("FIRST_ON_THIS_ROUTE")
    s = setting(conn, tenant_id, brand_id)
    ends = conn.execute(text("SELECT min(valid_until) FROM ai_verdicts WHERE case_id = :c"), {"c": c["case_id"]}).scalar()
    ends = min((x for x in (ends, s and s["valid_until"]) if x), default=None)
    if ends is not None and ends <= at and not any(x.endswith("_ENDED") for x in codes):
        codes.append("ROUTINE_ENDED")
    codes = list(dict.fromkeys(codes))
    more = {"asset_sha256": asset_sha256, "expires_at": ends, "verdict_id": str(c["case_id"]), "allowed_by": s and s["person_name"], "setting_seq": s and s["seq"]}
    if not codes:
        return RoutineAnswer(True, "PASSED", **more)
    rehearsal = bool(c["piece_synthetic"]) and set(codes) <= SIMULATION
    return RoutineAnswer(False, next((x for x in codes if x not in SIMULATION), codes[0]), codes=tuple(codes), rehearsal=rehearsal, **more)


def heard(conn: Connection, tenant_id: str, approval_id: Any, asset_sha256: str) -> dict[str, Any] | None:
    """The person who listened to exactly these files: recorded alone, or confirmed with the approval of the piece."""
    r = conn.execute(text(
        "SELECT * FROM (SELECT l.person_name, l.created_at FROM ai_piece_listenings l WHERE l.tenant_id = :t AND l.approval_id = :a AND l.asset_sha256 = :h UNION ALL"
        " SELECT NULL, s.created_at FROM content_passport_approvals s JOIN approvals a ON a.approval_id = s.approval_id AND a.tenant_id = s.tenant_id"
        " AND s.content_version = coalesce(a.content_version, 1) WHERE a.tenant_id = :t AND a.approval_id = :a AND a.asset_sha256 = :h AND a.decision = 'GO'"
        " AND s.confirmed ? 'picture') x LIMIT 1"), {"t": tenant_id, "a": uuid.UUID(str(approval_id)), "h": asset_sha256}).mappings().first()
    return dict(r) if r else None


def compliance_passed(conn: Connection, *, tenant_id: str, brand_id: str, asset_sha256: str) -> bool:
    """Did the compliance agent look at exactly this, with a real model, find nothing, and is that still current? A piece that waits for the qualified person has
    not passed: what that person decided is a record of its own."""
    r = conn.execute(text("SELECT v.verdict = 'PASS' AND NOT v.synthetic AND v.valid_until > clock_timestamp() FROM ai_review_cases c LEFT JOIN ai_verdicts v ON v.case_id = c.case_id"
                          " AND v.kind = 'COMPLIANCE' WHERE c.tenant_id = :t AND c.brand_id = :b AND c.asset_sha256 = :h ORDER BY c.seq DESC LIMIT 1"),
                     {"t": tenant_id, "b": brand_id, "h": asset_sha256}).scalar()
    return r is True


def let_on(conn: Connection, answer: RoutineAnswer, *, tenant_id: str, brand_id: str, approval_id: Any, platform: str) -> dict[str, Any]:
    """Record that this piece went on. The database asks every question once more."""
    if not (answer.passed or answer.rehearsal):
        raise ValueError("this piece waits for a person")
    r = conn.execute(text(
        "INSERT INTO ai_routine_releases (release_id, case_id, tenant_id, brand_id, approval_id, asset_sha256, platform, setting_seq, rehearsal, allowed_by, valid_until)"
        " VALUES (:i, CAST(:c AS uuid), :t, :b, :a, :h, :p, :s, :r, :w, :u) ON CONFLICT (case_id) DO NOTHING RETURNING *"),
        {"i": uuid.uuid4(), "c": answer.verdict_id, "t": tenant_id, "b": brand_id, "a": uuid.UUID(str(approval_id)), "h": answer.asset_sha256, "p": platform,
         "s": answer.setting_seq, "r": answer.rehearsal, "w": answer.allowed_by, "u": answer.expires_at}).mappings().first()
    return dict(r or conn.execute(text("SELECT * FROM ai_routine_releases WHERE case_id = CAST(:c AS uuid)"), {"c": answer.verdict_id}).mappings().one())


def went_on(conn: Connection, a: dict[str, Any] | None, *, regulated_slugs: frozenset[str] = frozenset()) -> dict[str, Any] | None:
    """The routine release of exactly this piece, if it still holds now. Only the preparation of a schedule asks this, never publishing."""
    if a is None or not a.get("brand_id") or not a.get("asset_sha256"):
        return None
    r = conn.execute(text("SELECT * FROM ai_routine_releases WHERE tenant_id = :t AND approval_id = :a AND asset_sha256 = :h AND valid_until > clock_timestamp()"
                          " ORDER BY seq DESC LIMIT 1"), {"t": a["tenant_id"], "a": a["approval_id"], "h": a["asset_sha256"]}).mappings().first()
    if r is None:
        return None
    now = routine_release(conn, tenant_id=a["tenant_id"], brand_id=a["brand_id"], property_id=a["property_id"], approval_id=a["approval_id"],
                          asset_sha256=a["asset_sha256"], platform=r["platform"], regulated_slugs=regulated_slugs)
    return dict(r) if now.passed or (r["rehearsal"] and now.rehearsal) else None


# ---- people ----------------------------------------------------------------------------------------------------------------------------
@dataclass
class AiGovernance:
    db: Any
    settings: Any
    store: ClientStore = field(init=False)

    def __post_init__(self) -> None:
        self.store = ClientStore(self.db, self.settings)

    @staticmethod
    def _brand(conn: Connection, tid: str, brand: str) -> None:
        if conn.execute(text("SELECT 1 FROM brands WHERE tenant_id = :t AND brand_id = :b"), {"t": tid, "b": brand}).first() is None:
            raise ClientError(404, "NOT_FOUND", "brand not found")

    @staticmethod
    def _may_set(p: Principal, tid: str) -> bool:
        try:
            require_client_admin(p, tid)
            require_whole_brand(p)
        except ClientError:
            return False
        return True

    def view(self, p: Principal, tenant_id: str | None, brand: str) -> dict[str, Any]:
        tid = target_tenant(p, tenant_id)
        if p.scope.brand_id not in (None, brand):
            raise ClientError(403, "SCOPE_DENIED", "brand is outside the authenticated scope")
        with self.db.scoped(tid, brand) as conn:
            self._brand(conn, tid, brand)
            s, now = setting(conn, tid, brand), mode(conn, tid, brand)
        last = {"mode": s["mode"], "person_name": s["person_name"], "since": s["created_at"], "until": s["valid_until"]} if s else None
        return {"brand_id": brand, "mode": now, "ended": bool(s and s["mode"] == "ROUTINE" and now != "ROUTINE"), "last": last, "may_change": self._may_set(p, tid),
                "statements": {k.lower(): v for k, v in STATEMENT.items()}}

    def set_mode(self, p: Principal, tenant_id: str | None, brand: str, *, mode: str, person_name: str, accept: bool, days: int | None) -> dict[str, Any]:
        from brain_nexus.connectors.activation_b91 import valid_full_name
        from brain_nexus.core import approval_decision as AD
        from brain_nexus.core import generation_activation as ga
        from brain_nexus.core.human_session import is_agent_session

        tid = target_tenant(p, tenant_id)
        require_client_admin(p, tid)
        require_whole_brand(p)
        if AD.is_workload(p):
            raise ClientError(403, "WORKLOAD_IDENTITY_REFUSED", "only a person switches this")
        if mode != "OFF" and ga.server(self.settings) is not None and is_agent_session(os.environ):
            raise ClientError(409, "AGENT_OR_CI_SESSION", "the program was started by an AI or test session, in which nobody approves anything")
        if not accept:
            raise ClientError(422, "CONFIRMATION_REQUIRED", "read the sentence and confirm it")
        if not valid_full_name(person_name):
            raise ClientError(422, "FULL_NAME_REQUIRED", "give your first and last name")
        if days is not None and mode != "ROUTINE":
            raise ClientError(422, "VALIDATION_FAILED", "only routine operation can have an end")
        with self.db.scoped(tid, brand) as conn:
            self._brand(conn, tid, brand)
            conn.execute(text("INSERT INTO ai_review_settings (tenant_id, brand_id, mode, statement, person_name, actor_id, valid_until)"
                              " VALUES (:t, :b, :m, :s, :n, :a, :u)"),
                         {"t": tid, "b": brand, "m": mode, "s": STATEMENT[mode], "n": words(person_name, "name", 3, 120), "a": p.actor_id,
                          "u": datetime.now(timezone.utc) + timedelta(days=days) if days else None})
            self.store._audit(conn, tid, p.actor_id, "ai_review.mode_set", brand, {"mode": mode, "days": days}, brand=brand)
        return self.view(p, tenant_id, brand)

    def listened(self, p: Principal, tenant_id: str | None, run_id: str, *, asset_sha256: str, person_name: str, accept: bool) -> dict[str, Any]:
        """One person listened to a spoken piece that waits for nothing else. No approval: the piece can still be refused."""
        from brain_nexus.connectors.activation_b91 import valid_full_name
        from brain_nexus.core import approval_decision as AD
        from brain_nexus.core import generation_activation as ga
        from brain_nexus.core.human_session import is_agent_session

        if AD.is_workload(p) or not p.human:
            raise ClientError(403, "WORKLOAD_IDENTITY_REFUSED", "only a person can listen")
        if not p.roles & AD.DECIDER_ROLES:
            raise ClientError(403, "FORBIDDEN", "somebody who approves pieces listens")
        if ga.server(self.settings) is not None and is_agent_session(os.environ):
            raise ClientError(409, "AGENT_OR_CI_SESSION", "the program was started by an AI or test session, in which nobody listens to anything")
        if not accept:
            raise ClientError(422, "CONFIRMATION_REQUIRED", "read the sentence and confirm it")
        if not valid_full_name(person_name):
            raise ClientError(422, "FULL_NAME_REQUIRED", "give your first and last name")
        tid, ask = target_tenant(p, tenant_id), self.of_run(p, tenant_id, run_id)["listening"]
        if ask["asset_sha256"] is not None and ask["asset_sha256"] != asset_sha256:
            raise ClientError(409, "CONTENT_CHANGED", "this is not the piece you listened to")
        if not ask["needed"]:
            raise ClientError(409, "LISTENING_NOT_NEEDED", "this piece does not wait for somebody to listen to it")
        with self.db.scoped(tid, p.scope.brand_id) as conn:
            c = conn.execute(text("SELECT brand_id, approval_id, maker_identities FROM ai_review_cases WHERE tenant_id = :t AND production_run_id = :r ORDER BY seq DESC LIMIT 1"),
                             {"t": tid, "r": uuid.UUID(run_id)}).mappings().one()
            if is_same_person(conn, tid, p, *c["maker_identities"]):
                raise ClientError(409, "SELF_APPROVAL", "you made this piece: somebody else listens to it")
            conn.execute(text("INSERT INTO ai_piece_listenings (tenant_id, brand_id, approval_id, asset_sha256, statement, person_name, actor_id)"
                              " VALUES (:t, :b, :a, :h, :s, :n, :w) ON CONFLICT (approval_id, asset_sha256) DO NOTHING"),
                         {"t": tid, "b": c["brand_id"], "a": c["approval_id"], "h": asset_sha256, "s": LISTENED, "n": words(person_name, "name", 3, 120), "w": p.actor_id})
            self.store._audit(conn, tid, p.actor_id, "ai_review.listened", run_id, {"asset_sha256": asset_sha256}, brand=c["brand_id"])
        return {"approval_id": str(c["approval_id"]), "tenant_id": tid}

    def of_run(self, p: Principal, tenant_id: str | None, run_id: str) -> dict[str, Any]:
        """Who made the piece, who checked it, what was found. Somebody of a client sees no supplier and no model."""
        from brain_nexus.core import approval_decision as AD
        from brain_nexus.core.clients import sees_supplier_costs

        tid, inside = target_tenant(p, tenant_id), sees_supplier_costs(p)
        try:
            rid = uuid.UUID(run_id)
        except ValueError:
            raise ClientError(404, "NOT_FOUND", "piece not found") from None
        with self.db.scoped(tid, p.scope.brand_id) as conn:
            e = conn.execute(text("SELECT brand_id, property_id, objective->>'pipeline' AS pipeline FROM brain_executions WHERE tenant_id = :t AND execution_id = :r"),
                             {"t": tid, "r": rid}).mappings().first()
            if e is None or p.scope.brand_id not in (None, e["brand_id"]) or p.scope.property_id not in (None, e["property_id"]):
                raise ClientError(404, "NOT_FOUND", "piece not found")
            cases = [dict(r) for r in conn.execute(text("SELECT * FROM ai_review_cases WHERE tenant_id = :t AND production_run_id = :r ORDER BY seq DESC LIMIT 20"),
                                                   {"t": tid, "r": rid}).mappings()]
            now = mode(conn, tid, e["brand_id"])
            if not cases:
                return {"run_id": run_id, "mode": now, "checked": False, "simulated": False, "goes_on": "person", "why": [], "makers": [], "checks": [], "earlier": 0,
                        "publishing": PUBLISHING, "listening": {"needed": False, "may": False, "statement": LISTENED, "asset_sha256": None, "heard": False, "person_name": None, "at": None}}
            c = cases[0]
            got = {r["kind"]: dict(r) for r in conn.execute(text("SELECT * FROM ai_verdicts WHERE case_id = :c"), {"c": c["case_id"]}).mappings()}
            let = conn.execute(text("SELECT rehearsal FROM ai_routine_releases WHERE case_id = :c"), {"c": c["case_id"]}).scalar()
            from brain_nexus.core.content_items import PIECE_PLATFORM

            ans = routine_release(conn, tenant_id=tid, brand_id=e["brand_id"], property_id=c["property_id"], approval_id=c["approval_id"],
                                  asset_sha256=c["asset_sha256"], platform=str(PIECE_PLATFORM.get(e["pipeline"]) or "unknown"),
                                  regulated_slugs=self.settings.regulated_properties)
            ear = heard(conn, tid, c["approval_id"], c["asset_sha256"])
        checks = []
        for k in KINDS:
            v = got.get(k)
            checks.append({"kind": k, "title": TITLES[k], "role_id": ROLES[k][0], "result": v["verdict"] if v else "MISSING", "simulated": bool(v and v["synthetic"]),
                           "at": v and v["created_at"], "until": v and v["valid_until"], "reasons": v["reasons"] if v else [WHY[f"{k}_MISSING"]],
                           "found": v["findings"] if v else [], "checks": v["checks"] if v else [],
                           "model": f"{v['provider_id']}, {v['model_id']}" if v and inside else None, "same_model_as_maker": v["same_model"] if v and inside else None})
        return {"run_id": run_id, "mode": now, "checked": True, "simulated": any(x["simulated"] for x in checks),
                "goes_on": "routine" if let is False and ans.passed else "rehearsal" if let and ans.rehearsal else "person", "why": ans.reasons,
                "makers": [{"role_id": r} for r in c["maker_roles"]], "checks": checks, "earlier": len(cases) - 1, "publishing": PUBLISHING,
                # asked for only when nothing else is open: a piece that a person approves anyway is listened to with that approval
                "listening": {"needed": ans.codes == ("NOBODY_LISTENED",), "may": bool(p.human and p.roles & AD.DECIDER_ROLES and not any(is_self_decision(m, p.actor_id) for m in c["maker_identities"])),
                              "statement": LISTENED, "asset_sha256": c["asset_sha256"], "heard": ear is not None, "person_name": ear and ear["person_name"], "at": ear and ear["created_at"]}}


PUBLISHING = "This is not an approval for publishing. Publishing needs its own approval by a person."


def dump(v: Any) -> str:
    return json.dumps(v, ensure_ascii=False, default=str)


__all__ = ["AiGovernance", "KINDS", "REQUIRED", "ROLES", "RoutineAnswer", "SIMULATION", "STATEMENT", "check", "compliance_passed", "dump", "heard", "judge", "let_on", "mode", "routine_release",
           "row", "setting", "went_on", "why"]
