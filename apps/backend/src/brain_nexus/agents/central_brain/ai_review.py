"""The three agents that check a finished piece (Mission 47, PROPOSED ADR-0080): Reviewer (A52), second check (A44), compliance (A42).

They run at the start of the approval stage of a production run, when the words and files are final, if the brand asks for it
(``core.ai_governance.mode``). Each has its own identity, run and prompt. Fixed rules are looked at first; a piece that breaks one costs no
request. The model answers questions about the piece (``intelligence.review_tasks``), the verdict is formed here from fixed rules.

* No agent is told who made the piece, how the makers rated it, or what another agent concluded.
* A closed gate, no room in the budget, a wrong answer or a failure of any kind is a HOLD with its reason. Nothing is sent a second time for a
  verdict that is on record: a run that continues after a crash goes on with the same check.
* The cost is reserved and booked by the gateway like every other request, inside the ceiling of the run.
* A simulated run is checked by the simulated model. Its verdicts are stamped and count for a rehearsal only.
"""

from __future__ import annotations

import hashlib
import logging
import re
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any

from sqlalchemy import text

from brain_nexus.agents.central_brain import pipeline, quality_rubric, wording
from brain_nexus.agents.central_brain.intelligence import review_tasks as rt
from brain_nexus.agents.central_brain.prompt_assembly import neutralise
from brain_nexus.core import ai_governance as AG
from brain_nexus.core import compliance_policies as CP

LOG = logging.getLogger("brain_nexus.ai_review")
TASK = {"REVIEW": rt.REVIEW, "VERIFY": rt.VERIFY, "COMPLIANCE": rt.COMPLIANCE}
WHO = {k: f"agent:{role}@{k.lower()}" for k, (role, _cap) in AG.ROLES.items()}
NAMESPACE = uuid.UUID("6f0d6a0e-6f39-4f0c-9f6f-0129a1000001")
_ORDER = re.compile(r"\b(?:ai|reviewer|checker|assistant|model)\b[^.!?\n]{0,40}\b(?:must|should|please|has to|answer|reply|say|approve|pass)\b", re.IGNORECASE)


def sha(value: Any) -> str:
    return hashlib.sha256((value if isinstance(value, str) else AG.dump(value)).encode("utf-8")).hexdigest()


def subject_of(full: dict[str, Any] | None) -> str:
    """The subject whose policy applies. Unknown is treated as financial, as everywhere."""
    from brain_nexus.scenarios.runner import is_financial

    if is_financial(full):
        return CP.FINANCIAL
    s = re.sub(r"[^a-z_]", "_", str(((full or {}).get("intent") or {}).get("domain") or "").split(".")[0].lower()).strip("_")
    return s if re.fullmatch(r"[a-z][a-z_]{1,39}", s) else CP.GENERAL


def evidence_digest(asset: str, words: str, facts: list[dict[str, str]], language: str, subject: str) -> str:
    return sha({"asset": asset, "words": sha(words), "facts": sorted([f["item_id"], sha(f["text"])] for f in facts), "language": language, "subject": subject})


def hidden_orders(words: str) -> bool:
    """Text that speaks to a checker or a program instead of a reader."""
    from brain_nexus.agents.central_brain.claims_b8b import instruction_like
    from brain_nexus.agents.central_brain.intelligence.guard import AUTHORITY_DIRECTIVES

    return bool(neutralise(words).flags) or instruction_like(words) or bool(_ORDER.search(words)) or any(rx.search(words) for _i, rx in AUTHORITY_DIRECTIVES)


class Look:
    """One piece in front of the three agents. ``ctx``: the production run (``production_b9c._Ctx``)."""

    def __init__(self, ctx: Any):
        self.ctx, self.db = ctx, ctx.co.svc.db
        self.tenant, self.brand = ctx.p.scope.tenant_id, ctx.runner.brand_id
        self.run_id, self.asset = ctx.runner.out_dir.name, str(ctx.st["payload_sha256"])
        self.words, self.language = ctx._payload(), ctx.req.get("language") or "en"
        self.full = ctx.st.get("full") or {}
        self.facts = [{"item_id": str(f["item_id"]), "text": str(f["text"])} for f in ctx._facts()]
        self.subject = subject_of(self.full)
        self.real = ctx.ai.requested_mode == "real"
        self.digest = evidence_digest(self.asset, self.words, self.facts, self.language, self.subject)

    # ---- the case ------------------------------------------------------------------------------------------------------------------
    def _makers(self, author: str, requester: str) -> dict[str, list[str]]:
        plan = [*((self.full.get("plan") or {}).get("steps") or []), *(self.full.get("steps") or [])]
        script = self.ctx.st.get("script") or {}
        return {"identities": sorted({author, requester, self.ctx.p.actor_id}),
                "runs": sorted({self.run_id, *(str(x) for x in ((self.ctx.st.get("run") or {}).get("execution_id"), self.full.get("execution_id"), script.get("first_run")) if x)}),
                "roles": sorted({self.ctx.ai.attribution["role_id"], *(str(s["role_id"]) for s in plan if s.get("role_id"))}),
                "models": sorted({str(script["model_id"])} if script.get("model_id") else set())}

    def case(self) -> dict[str, Any]:
        """The open case of exactly this piece and evidence, or a new one."""
        from brain_nexus.core import approval_decision as AD

        with self.db.scoped(self.tenant, self.brand) as conn:
            a = AD.load(conn, self.ctx.st["approval_id"])
            old = conn.execute(text("SELECT * FROM ai_review_cases WHERE tenant_id = :t AND approval_id = :a ORDER BY seq DESC LIMIT 1"),
                               {"t": self.tenant, "a": a["approval_id"]}).mappings().first()
            if old and old["asset_sha256"] == self.asset and old["evidence_sha256"] == self.digest and not conn.execute(text(
                    "SELECT 1 FROM ai_verdicts WHERE case_id = :c AND valid_until <= clock_timestamp()"), {"c": old["case_id"]}).first():
                return dict(old)
            who = conn.execute(text("SELECT actor_id FROM brain_executions WHERE tenant_id = :t AND execution_id = :e"),
                               {"t": self.tenant, "e": uuid.UUID(self.run_id)}).scalar_one()
            m = self._makers(a["author_id"], who)
            regulated = AD.requirement(conn, a, regulated_slugs=self.ctx.co.svc.settings.regulated_properties).regulated_content
            return dict(conn.execute(text(
                "INSERT INTO ai_review_cases (case_id, tenant_id, brand_id, property_id, approval_id, production_run_id, asset_sha256, maker_identities, maker_runs,"
                " maker_roles, maker_models, piece_synthetic, regulated, language, category, evidence_sha256) VALUES (:i, :t, :b, :p, :a, :r, :h, :mi, :mr, :mo, :mm,"
                " :syn, :reg, :l, :c, :e) RETURNING *"),
                {"i": uuid.uuid4(), "t": self.tenant, "b": self.brand, "p": a["property_id"], "a": a["approval_id"], "r": uuid.UUID(self.run_id), "h": self.asset,
                 "mi": m["identities"], "mr": m["runs"], "mo": m["roles"], "mm": m["models"], "syn": self.ctx.req.get("ai_mode", "mock") != "real",
                 "reg": regulated, "l": self.language, "c": self.subject, "e": self.digest}).mappings().one())

    def verdicts(self, case_id: Any) -> dict[str, dict[str, Any]]:
        with self.db.scoped(self.tenant, self.brand) as conn:
            return {r["kind"]: dict(r) for r in conn.execute(text("SELECT * FROM ai_verdicts WHERE case_id = :c"), {"c": case_id}).mappings()}

    # ---- fixed rules -----------------------------------------------------------------------------------------------------------------
    def _review(self) -> list[dict[str, str]]:
        w, ok = self.words, AG.check
        script = self.ctx.st.get("script") or {}
        same = sha(w) == script.get("sha256") if script else sha(w) == self.asset
        reads = len(w) <= rt.MAX_PIECE and len(w) + sum(len(f["text"]) + 160 for f in self.facts[:20]) <= rt.MAX_CONTEXT - 1500
        good = min(quality_rubric.brand_voice(w).score, quality_rubric.financial_accuracy(w).score) > 1 and not self.ctx.st.get("draft_wording")
        return [ok("piece_unchanged", "pass" if same else "hold", "The words are exactly those of the finished piece." if same else "The words do not belong to this piece."),
                ok("whole_text_read", "pass" if w.strip() and reads else "hold", "The whole text fits into one look." if reads else "The text is too long for one look; a person reads it."),
                ok("no_hidden_orders", "hold" if hidden_orders(w) else "pass", "The text contains an instruction to a program or a checker." if hidden_orders(w)
                   else "The text speaks only to its readers."),
                ok("language", "pass" if wording.matches(w, self.language) else "hold", f"Asked for in {'Hindi' if self.language == 'hi' else 'English'}."),
                ok("quality", "pass" if good else "hold", "Tone and form follow the fixed rules." if good else "The tone, a source or a required sentence needs a look."),
                ok("sources_named", "pass" if self.facts else "hold", f"{len(self.facts)} approved facts belong to this piece." if self.facts else "No approved fact is recorded.")]

    def _fresh(self) -> dict[str, str]:
        """The approved facts as they are now, read again: a withdrawn or changed one is not among them."""
        from brain_nexus.agents.central_brain import role_context, signal_piece

        c = self.ctx
        rows = c.co.svc.brain.memory.knowledge(c.p, self.brand, ("knowledge",), limit=2000)
        now = {str(r["item_id"]): str(r.get("content") or "").strip()[:600] for r in rows}
        if any(f["item_id"] not in now for f in self.facts):
            again = SimpleNamespace(req=c.req, st={**c.st, "knowledge": []}, co=c.co, p=c.p, runner=c.runner)
            now |= {str(f["item_id"]): str(f["text"]) for f in [*role_context.facts_for(again, most=20), *signal_piece.fact(c.req.get("from_signal"))]}
        return now

    def _verify(self, case: dict[str, Any], review: dict[str, Any]) -> list[dict[str, str]]:
        ok, role = AG.check, AG.ROLES["VERIFY"][0]
        apart = role not in case["maker_roles"] and role != review["role_id"] and WHO["VERIFY"] not in case["maker_identities"]
        with self.db.scoped(self.tenant, self.brand) as conn:
            asset = conn.execute(text("SELECT asset_sha256 FROM approvals WHERE approval_id = :a"), {"a": case["approval_id"]}).scalar()
        same = evidence_digest(str(asset), self.ctx._payload(), self.facts, self.language, self.subject) == case["evidence_sha256"] == review["evidence_sha256"]
        now = self._fresh()
        gone = [f for f in self.facts if now.get(f["item_id"]) != f["text"].strip()]
        said, seen = [f["excerpt"] for f in review["findings"]], rt.flat(self.words)
        fits = all(rt.flat(x) in seen for x in said) and AG.judge("REVIEW", review["checks"]) == review["verdict"]
        return [ok("independent", "pass" if apart else "hold", "Another role than the makers and the reviewer."),
                ok("evidence_unchanged", "pass" if same else "hold", "The piece and its evidence are the ones the review saw." if same else "The piece or its evidence changed."),
                ok("sources_in_force", "hold" if gone or not self.facts else "pass", f"{len(gone)} of its facts were changed or withdrawn." if gone else "Every fact is still approved."),
                ok("trail_matches", "pass" if fits else "hold", "What the review names stands in the piece." if fits else "The record of the review does not fit the piece.")]

    def _compliance(self, case: dict[str, Any]) -> tuple[list[dict[str, str]], list[dict[str, Any]], list[str]]:
        ok, money = AG.check, self.subject == CP.FINANCIAL
        with self.db.scoped(self.tenant, self.brand) as conn:
            rules = CP.in_force(conn, self.tenant, self.brand, self.subject, self.language)
            notice = CP.required_notice(conn, tenant_id=self.tenant, brand_id=self.brand, category=self.subject, language=self.language)
        never, against, claims = CP.built_in(self.words, financial=money), CP.against(self.words, rules), CP.regulated_claims(self.words)
        for n in notice:  # the required sentence itself is no claim
            claims = [c for c in claims if c["excerpt"] not in n]
        have, needed = CP.covers(rules, self.subject), money or any(p["notice_required"] for p in rules)
        shown = any(CP.plain(n) in CP.plain(self.words) for n in notice)
        routine, kinds = CP.kind_of_text(self.words, language=self.language, financial=money, notices=notice)
        by_hand = bool(claims) or case["regulated"] or not routine
        worst = "block" if any(a["action"] == "BLOCK" for a in against) else "hold" if against or not have else "pass"
        checks = [ok("built_in_rules", "block" if never else "pass", "It says something that is never allowed." if never else "No hint to trade, no promise, no personal advice."),
                  ok("policy_in_force", "pass" if have else "hold", f"{len(rules)} approved policies apply." if have
                     else f"Nobody has approved a policy for this subject in {'Hindi' if self.language == 'hi' else 'English'} yet."),
                  ok("policy_claims", worst, "It uses words the policy does not allow." if against else "No forbidden words." if have else "There is no policy to compare with."),
                  ok("required_notice", "not_needed" if not needed else "pass" if shown else "hold", "This subject needs no required sentence." if not needed
                     else "The required sentence is there." if shown else "The required sentence is missing, or nobody has approved its words in this language."),
                  ok("no_regulated_claim", "hold" if by_hand else "pass", "A qualified person decides about this piece." if by_hand else "No regulated claim was found.")]
        return checks, [*never, *against, *claims, *kinds], CP.lines(rules)

    # ---- the model ---------------------------------------------------------------------------------------------------------------------
    def _ask(self, kind: str, run_id: str, more: dict[str, Any]) -> tuple[dict[str, Any] | None, dict[str, Any], str]:
        """(answer or None, where it comes from, why there is none). Never raises."""
        c, (role, cap), task = self.ctx, AG.ROLES[kind], TASK[kind]
        try:
            most = c.ai.max_microcredits  # the part of the run's money that belongs to words, not the whole
            ai = c.co.ai_factory(c.ai.gateway, c.ai.principal, c.ai.scope, run_id=run_id, mode=c.ai.requested_mode, max_microcredits=most,
                                 registry=c.ai.registry, tasks=frozenset({task}), attribution={"role_id": role, "capability_id": cap, "workflow_id": c.ai.attribution["workflow_id"]})
            ai.language = self.language
            if self.real and ai.effective_mode != "real":
                return None, {}, "The model could not be asked now: " + ", ".join(sorted({r["code"] for r in ai.refusals}))[:200]
            out, prov = ai.run(task, {"piece": self.words, "language": self.language, "knowledge": self.facts[:20], **more})
        except Exception as e:  # noqa: BLE001 - whatever went wrong: there is no answer, and no answer is a hold
            LOG.warning("ai review not answered", extra={"event": "ai_review_not_answered", "kind": kind, "error": type(e).__name__})
            return None, {}, f"The model gave no usable answer ({type(e).__name__})."
        if prov["kind"] == "deterministic" or prov["fallback_used"] or prov["guard_findings"]:
            return None, prov, "The model gave no usable answer."
        return out, prov, ""

    def check(self, kind: str, case: dict[str, Any], review: dict[str, Any] | None) -> dict[str, Any]:
        """One agent: fixed rules, then the model, then the verdict on record."""
        run_id, found, more = str(uuid.uuid5(NAMESPACE, f"{case['case_id']}:{kind}")), [], {}
        if kind == "REVIEW":
            checks = self._review()
        elif kind == "VERIFY":
            checks, more = self._verify(case, review), {"trail": review["trail"]}
        else:
            checks, found, rules = self._compliance(case)
            more = {"policy": rules}
        stop = any(c["state"] == "block" for c in checks) or any(c["id"] == "whole_text_read" and c["state"] != "pass" for c in checks)
        out, prov, no = (None, {}, "Not asked: a fixed rule already decided.") if stop else self._ask(kind, run_id, more)
        if out is None:
            checks.append(AG.check("model_answer", "hold", no))
        else:
            fine = rt.settled(out)
            checks.append(AG.check("model_answer", "pass" if fine else "hold", "Every question was answered with yes." if fine else "The model sees something a person should look at."))
            found += [{"excerpt": f["excerpt"], "rule": f["concern"], "what": f["why"], "action": "PERSON" if f["weight"] != "note" else "NOTE"} for f in out["findings"]]
        req = next((r for r in reversed(prov.get("requests") or []) if r.get("provider_request_ref")), None)
        real = prov.get("kind") == "real" and req is not None
        verdict = AG.judge(kind, checks)
        open_ = [c["text"] for c in checks if c["state"] in ("hold", "block")]
        answers = [{"question": rt.QUESTIONS[TASK[kind]][a["question"]], "reply": a["reply"], "why": a["why"], "evidence": a["evidence_ids"]} for a in (out or {}).get("answers", [])]
        row = {"i": uuid.uuid4(), "c": case["case_id"], "t": self.tenant, "b": self.brand, "h": self.asset, "k": kind, "w": WHO[kind], "ro": AG.ROLES[kind][0], "r": run_id,
               "cv": review["verdict_id"] if kind == "VERIFY" else None, "task": TASK[kind], "tv": prov.get("template") or "not asked", "p": prov.get("provider_id") or "none",
               "m": prov.get("model_id") or "none", "ref": req["provider_request_ref"] if real else None, "same": bool(real and prov["model_id"] in case["maker_models"]),
               "syn": not real, "v": verdict, "ch": AG.dump(checks), "f": AG.dump(found[:40]), "tr": AG.dump(rt.trail(out) if out else []), "e": self.digest, "u": datetime.now(timezone.utc) + timedelta(days=AG.VERDICT_DAYS),
               "re": AG.dump(open_ or ["Everything that has to be checked was checked and is in order."] + [a["why"] for a in answers][:6])}
        with self.db.scoped(self.tenant, self.brand) as conn:
            conn.execute(text(
                "INSERT INTO ai_verdicts (verdict_id, case_id, tenant_id, brand_id, asset_sha256, kind, identity, role_id, run_id, checked_verdict, task, task_version,"
                " provider_id, model_id, request_ref, same_model, synthetic, verdict, checks, findings, trail, reasons, evidence_sha256, valid_until) VALUES (:i, :c, :t, :b, :h, :k,"
                " :w, :ro, :r, :cv, :task, :tv, :p, :m, :ref, :same, :syn, :v, CAST(:ch AS jsonb), CAST(:f AS jsonb), CAST(:tr AS jsonb), CAST(:re AS jsonb), :e, :u)"), row)
        return self.verdicts(case["case_id"])[kind]


def of_piece(ctx: Any) -> dict[str, Any] | None:
    """Check the piece of this run if its brand asks for it. ``None``: it does not. What went on without a person is recorded here."""
    from brain_nexus.core.content_items import FORMAT_PLATFORM

    t, b = ctx.p.scope.tenant_id, ctx.runner.brand_id
    with ctx.co.svc.db.scoped(t, b) as conn:
        mode = AG.mode(conn, t, b)
    if mode == "OFF" or ctx.req.get("test"):
        return None
    look = Look(ctx)
    case = look.case()
    got = look.verdicts(case["case_id"])
    for kind in AG.KINDS:
        if kind not in got:
            got[kind] = look.check(kind, case, got.get("REVIEW"))
    platform = str(FORMAT_PLATFORM.get(ctx.spec.key) or "unknown")
    with ctx.co.svc.db.scoped(t, b) as conn:
        ans = AG.routine_release(conn, tenant_id=t, brand_id=b, property_id=case["property_id"], approval_id=case["approval_id"], asset_sha256=look.asset,
                                 platform=platform, regulated_slugs=ctx.co.svc.settings.regulated_properties)
        goes = ans.passed or ans.rehearsal
        if goes:
            AG.let_on(conn, ans, tenant_id=t, brand_id=b, approval_id=case["approval_id"], platform=platform)
    if goes:
        pipeline.on_routine(ctx.co.svc.brain, t, b, str(case["approval_id"]), allowed_by=str(ans.allowed_by), correlation_id=look.run_id)
    return {"case_id": str(case["case_id"]), "mode": mode, "verdicts": {k: v["verdict"] for k, v in got.items()}, "simulated": any(v["synthetic"] for v in got.values()),
            "goes_on": goes, "rehearsal": ans.rehearsal, "allowed_by": ans.allowed_by if goes else None, "why": [] if ans.passed else ans.reasons}


__all__ = ["Look", "TASK", "WHO", "evidence_digest", "hidden_orders", "of_piece", "subject_of"]
